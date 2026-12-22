"""One spawned interpreter per build. Studio owns admission and the live job.

Only a named function and its inputs cross the spawn boundary. In particular
no server, registry, callbacks or locks travel with the request. Acknowledging
reports in order keeps cancellation and the first irreversible write ordered
even when several seasons report together.
"""
from __future__ import annotations

from contextlib import ExitStack
import multiprocessing
import pickle
import threading
import traceback
from types import SimpleNamespace

from .jobs import GenerationCancelled


class BuildTask:
    """A runner that can also be invoked directly by the route tests."""

    def __init__(self, function, *args, while_starting=None, **kwargs):
        from .custom_biomes import current
        self.biomes = current().specs
        self.function = function
        self.while_starting = while_starting
        self.args = args
        self.kwargs = kwargs

    def __call__(self, handle):
        return self.function(handle, *self.args, **self.kwargs)


class _Reporter:
    def __init__(self, pipe, signals, world_id, directory):
        self.registry = self
        self.completed = False
        self.pipe = pipe
        self.signals = signals
        self.world_id = world_id
        self.checkpoint = SimpleNamespace(world_dir=directory)
        self._lock = threading.Lock()

    def _report(self, action, *args, **kwargs):
        with self._lock:
            self.pipe.send((self.checkpoint.world_dir, action, args, kwargs))
            if self.pipe.recv():
                raise GenerationCancelled("Cancelled by the author")

    def world_moved(self, key, new_id, directory):
        self.checkpoint.world_dir = directory
        self._report("world_moved", key, new_id, directory)

    def log(self, line):
        self._report("log", line)

    def progress(self, fraction, label, estimate=None):
        from .allocator import relieve
        from .jobs import _machine_memory_cached
        try:
            progress = getattr(estimate, "__self__", None)
            if hasattr(progress, "remote_estimator"):
                reading = progress.remote_estimator()
            else:
                reading = estimate() if estimate else None
        except Exception:
            reading = None
        self._report("progress", fraction, label, reading)
        relieve(*_machine_memory_cached())

    def cancel(self):
        if self.signals[0]:
            raise GenerationCancelled("Cancelled by the author")

    def stop_requested(self):
        return bool(self.signals[0] or self.signals[1])

    def skip_atlas_requested(self):
        return bool(self.signals[1])

    def protect(self, note):
        self._report("protect", note)

    def update(self, **fields):
        self._report("update", **fields)

    def append_logs(self, lines):
        self._report("append_logs", lines)

    def complete(self, *args, **kwargs):
        self._report("complete", *args, **kwargs)
        self.completed = True

    def reserve_map(self, build):
        self.publication("reserve", build)

    def publication(self, event, *args):
        self._report("publication", event, *args)

    def publication_stopped(self):
        return bool(self.signals[2])

    def cancelled(self, error, *args, **kwargs):
        self._report("cancelled", GenerationCancelled(str(error)), *args, **kwargs)

    def fail(self, error, *args, **kwargs):
        if kwargs.get("log_traceback", True):
            self.append_logs(["[ERROR] " + "".join(traceback.format_exception(error))])
            kwargs["log_traceback"] = False
        try:
            pickle.loads(pickle.dumps(error))
        except Exception:
            error = RuntimeError(str(error))
        self._report("fail", error, *args, **kwargs)


def _prepare(revision):
    from .generation_performance import install_budget
    from .map_tile_pool import _leave_with_the_server
    from .power_throttling import keep_full_speed
    from .render_cache import adopt_app_revision
    _leave_with_the_server()
    install_budget()
    adopt_app_revision(revision)
    keep_full_speed()


def _stage(function, held, args):
    from .allocator import allocation_scope
    from .custom_biomes import world_biomes
    from .markets import world_goods
    with allocation_scope(), world_goods(held), world_biomes(held):
        return function(held, *args)


def rebuild_copy(function, folder, *args):
    """For a non-cancellable publication with a private simulation stage.

    Keep the session, revalidation and journal lock in Studio. Only the
    independent temporary world is built by this one-use worker.
    """
    from concurrent.futures import ProcessPoolExecutor
    from .render_cache import app_revision
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"),
                             initializer=_prepare, initargs=(app_revision(),)) as pool:
        return pool.submit(_stage, function, folder, args).result()


def _build(pipe, signals, runner, world_id, directory, held, revision, live):
    handle = _Reporter(pipe, signals, world_id, directory)
    from .memory_watch import go_first
    go_first()
    try:
        _prepare(revision)
        from .allocator import allocation_scope
        from .custom_biomes import installed, world_biomes
        from .markets import world_goods
        biomes = installed(runner.biomes) if runner.biomes else world_biomes(held)
        from .publication_work import map_first
        with allocation_scope(), world_goods(held), biomes, \
                map_first(live, lambda: handle.checkpoint.world_dir, reporter=handle):
            runner(handle)
    except GenerationCancelled as error:
        # A runner that did not catch its own cancel (one stopped before its
        # steps began) was cancelled, not failed: the page waiting on it goes
        # back to where the author was instead of showing a failed build.
        from .ui_text import Text
        handle.cancelled(error, Text("Cancelled."), "[cancelled] The run stopped before it began.")
    except BaseException as error:
        from .ui_text import Text
        handle.fail(error, Text("Failed: {error}", error=str(error or type(error).__name__)))
    finally:
        pipe.close()


def _refresh(handle, signals, publication):
    if publication.run:
        signals[2] = publication.run.stop.is_set()
    with handle.lock:
        job = handle.job() or {}
        signals[0] = bool(job.get("cancellable") and job.get("cancel_requested"))
        signals[1] = bool(job.get("skip_remaining_atlas"))


def _stoppable(handle):
    with handle.lock:
        return bool((handle.job() or {}).get("cancellable"))


def supervise(handle, runner, held, *, live=None, on_map=None):
    from .publication_work import SupervisedPublication
    publication = SupervisedPublication()
    try:
        _supervise(handle, runner, held, live, publication, on_map)
    finally:
        # A pipe failure, a cancelled task and a normal exit all drain
        # the child before any waiting Studio reader or retry can proceed.
        publication.close()


def _supervise(handle, runner, held, live, publication, on_map=None):
    from .memory_watch import KILLED, STOPPED, MemoryWatch
    from .render_cache import app_revision
    ctx = multiprocessing.get_context("spawn")
    # Frequent probes in numerical loops never wait for a pipe round trip.
    signals = ctx.RawArray("B", 3)
    _refresh(handle, signals, publication)
    parent, worker = ctx.Pipe()
    child = ctx.Process(target=_build, name="cartovox-build",
                        args=(worker, signals, runner, handle.world_id,
                              handle.checkpoint.world_dir, held, app_revision(), live))
    recipe = terminal = None
    watch, starved = MemoryWatch(), False
    with parent, worker, ExitStack() as startup:
        child.start()
        worker.close()
        try:
            # Run a named startup hook in warm Studio while the child
            # imports. It finishes before the first child report can be
            # acknowledged. Clean up even if the child exits abruptly.
            if runner.while_starting:
                startup.enter_context(runner.while_starting(handle, *runner.args, **runner.kwargs))
            while True:
                # A build writing into a saved world is past stopping: it
                # ends by itself, as Cancel leaves it.
                if terminal is None and watch.exhausted() and _stoppable(handle):
                    starved = True
                    child.terminate()
                    break
                if not parent.poll(0.05):
                    _refresh(handle, signals, publication)
                    continue
                try:
                    directory, action, args, kwargs = parent.recv()
                except (EOFError, ConnectionResetError):
                    break
                handle.checkpoint.world_dir = directory
                cancelled = False
                try:
                    if action in ("complete", "cancelled", "fail"):
                        terminal = (action, args, kwargs)
                    elif action == "publication":
                        event, *values = args
                        if event == "recipe":
                            recipe, = values
                        elif event == "reserve":
                            publication.reserve(*values)
                        elif event == "ready":
                            if not terminal or terminal[0] != "complete":
                                raise RuntimeError("No completed map to publish")
                            publication.ready(directory, *values)
                            if on_map:
                                on_map(directory, publication.build, recipe)
                            handle.complete(*terminal[1], **terminal[2], _publishing=True)
                        elif event == "product":
                            publication.product(*values)
                        elif event == "sealing":
                            publication.sealing()
                        elif event == "result":
                            publication.result, publication.error = values
                        else:
                            raise ValueError(event)
                    elif action == "progress":
                        fraction, label, reading = args
                        estimate = reading if callable(reading) else (lambda r=reading: r)
                        handle.progress(fraction, label, estimate if reading else None)
                    elif action == "world_moved":
                        handle.registry.world_moved(*args)
                    elif action in ("log", "protect", "update", "append_logs"):
                        getattr(handle, action)(*args, **kwargs)
                    else:
                        raise ValueError(action)
                except GenerationCancelled:
                    cancelled = True
                _refresh(handle, signals, publication)
                parent.send(cancelled)
        finally:
            parent.close()
            child.join()
            code = child.exitcode
            child.close()
    # A runner can report completion before its final file/context cleanup.
    # Keep the memory gate until all its processes and files are released.
    if publication.run:
        # Completion already reached Studio at handoff. A crash from
        # here on leaves a restartable journal, never a failed map.
        return
    if starved or (terminal is None and code == -9):
        raise MemoryError(STOPPED if starved else KILLED)
    if code or terminal is None:
        raise RuntimeError(f"Build worker exited without finishing (exit code {code})")
    action, args, kwargs = terminal
    getattr(handle, action)(*args, **kwargs)

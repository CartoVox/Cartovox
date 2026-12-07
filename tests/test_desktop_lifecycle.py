import logging
from pathlib import Path
import os
import threading

import pytest

from desktop.lifecycle import (
    AlreadyRunningError,
    DesktopSession,
    LOGGER_NAME,
    SingleInstanceLock,
    configure_logging,
)


class FakeServer:
    def __init__(self):
        self.server_address = ("127.0.0.1", 43125)
        self.serving = threading.Event()
        self.stopped = threading.Event()
        self.shutdown_calls = 0
        self.close_calls = 0

    def serve_forever(self, poll_interval=0.5):
        self.serving.set()
        self.stopped.wait(timeout=2)

    def shutdown(self):
        self.shutdown_calls += 1
        self.stopped.set()

    def server_close(self):
        self.close_calls += 1


def test_single_instance_lock_releases_for_next_process(tmp_path):
    path = tmp_path / "atlas.lock"
    first = SingleInstanceLock(path)
    second = SingleInstanceLock(path)

    first.acquire()
    with pytest.raises(AlreadyRunningError):
        second.acquire()

    first.release()
    second.acquire()
    second.release()


def test_desktop_session_owns_server_and_stops_idempotently(tmp_path):
    server = FakeServer()
    session = DesktopSession(
        app_data_dir=tmp_path,
        server_factory=lambda port, host: (server, server.server_address[1]),
        readiness_probe=lambda url: server.serving.is_set(),
        active_work_probe=lambda url: [{"world_id": "world_test"}],
        startup_timeout=1,
    )

    session.start()
    assert session.url == "http://127.0.0.1:43125"
    assert session.running
    assert session.log_path.exists()
    assert session.webview_storage_dir.is_dir()
    assert session.active_jobs() == [{"world_id": "world_test"}]

    session.stop()
    session.stop()
    assert not session.running
    assert server.shutdown_calls == 1
    assert server.close_calls == 1

    # A clean stop also releases the single-instance guard.
    with SingleInstanceLock(tmp_path / "cartovox.lock"):
        pass


def test_startup_failure_releases_single_instance_lock(tmp_path):
    def fail_factory(port, host):
        raise RuntimeError("no server")

    session = DesktopSession(
        app_data_dir=tmp_path,
        server_factory=fail_factory,
        readiness_probe=lambda url: False,
    )
    with pytest.raises(RuntimeError, match="no server"):
        session.start()

    with SingleInstanceLock(tmp_path / "cartovox.lock"):
        pass


def test_server_that_exits_during_startup_closes_without_shutdown(tmp_path):
    server = FakeServer()
    server.stopped.set()
    session = DesktopSession(
        app_data_dir=tmp_path,
        server_factory=lambda port, host: (server, server.server_address[1]),
        readiness_probe=lambda url: False,
        startup_timeout=0.2,
    )

    with pytest.raises(RuntimeError, match="stopped during startup"):
        session.start()

    assert server.shutdown_calls == 0
    assert server.close_calls == 1
    with SingleInstanceLock(tmp_path / "cartovox.lock"):
        pass


def test_frozen_session_keeps_matplotlib_cache_between_launches(
    tmp_path, monkeypatch
):
    server = FakeServer()
    monkeypatch.setattr("desktop.lifecycle.sys.frozen", True, raising=False)
    monkeypatch.delenv("MPLCONFIGDIR", raising=False)
    session = DesktopSession(
        app_data_dir=tmp_path,
        server_factory=lambda port, host: (server, server.server_address[1]),
        readiness_probe=lambda url: server.serving.is_set(),
        startup_timeout=1,
    )

    session.start()
    try:
        assert (tmp_path / "cache" / "matplotlib").is_dir()
        assert os.environ["MPLCONFIGDIR"] == str(
            tmp_path / "cache" / "matplotlib"
        )
    finally:
        session.stop()


def test_configure_logging_does_not_duplicate_same_file_handler(tmp_path):
    logger = logging.getLogger(LOGGER_NAME)
    original_handlers = list(logger.handlers)
    logger.handlers.clear()
    try:
        first = configure_logging(tmp_path)
        second = configure_logging(tmp_path)
        assert first == second
        assert len(logger.handlers) == 1
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.handlers[:] = original_handlers


def test_process_mode_serves_from_a_worker_and_stops_it(tmp_path, monkeypatch):
    import subprocess
    import sys
    import urllib.request

    from desktop.lifecycle import DATA_DIR_ENV, WORKER_ENV, worker_command

    monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path / "data"))
    monkeypatch.delenv(WORKER_ENV, raising=False)
    session = DesktopSession(app_data_dir=tmp_path, startup_timeout=60)
    assert session.server_mode == "process"
    assert worker_command()[0] == sys.executable

    session.start()
    try:
        assert session.running
        assert session.worker_pid not in (None, os.getpid())
        with urllib.request.urlopen(f"{session.url}/api/health", timeout=5) as response:
            assert response.status == 200
        assert session.server_log_path.exists()
        pid = session.worker_pid
    finally:
        session.stop()

    assert not session.running
    assert session.worker_pid is None
    # The worker is gone, not orphaned, and the lock is free again.
    if os.name != "nt":
        with pytest.raises((ProcessLookupError, PermissionError, OSError)):
            os.kill(pid, 0)
    with SingleInstanceLock(tmp_path / "cartovox.lock"):
        pass


def test_worker_shuts_down_when_the_lifeline_closes(tmp_path, monkeypatch):
    import subprocess
    import sys

    from desktop.lifecycle import DATA_DIR_ENV, WORKER_ENV, WORKER_LOG_DIR_ENV

    env = dict(os.environ, **{
        DATA_DIR_ENV: str(tmp_path / "data"), WORKER_ENV: "1",
        WORKER_LOG_DIR_ENV: str(tmp_path / "logs"),
    })
    process = subprocess.Popen(
        [sys.executable, "-m", "desktop.launcher"], env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=str(Path(__file__).resolve().parents[1]))
    try:
        line = process.stdout.readline().decode("utf-8")
        assert '"port"' in line
        process.stdin.close()
        assert process.wait(timeout=20) == 0
    finally:
        if process.poll() is None:
            process.kill()


def test_logger_stream_forwards_whole_lines_to_the_logger():
    from desktop.lifecycle import LoggerStream

    records = []

    class Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("cartovox.test.logger_stream")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(Sink())
    stream = LoggerStream(logger)
    print("[   0.1s] tectonics", file=stream)
    stream.write("partial ")
    stream.write("line\nsecond\n\n")
    assert records == ["[   0.1s] tectonics", "partial line", "second"]
    stream.close()
    assert not stream.writable() or stream.closed


def test_worker_keeps_serving_after_printing_more_than_a_pipe_holds(tmp_path):
    """The port line is all the window process reads; nothing else may block.

    Before the worker detached its stdout, a run that printed a few kilobytes
    of generation log blocked on Windows' 4 KB pipe and never finished.
    """
    import subprocess
    import sys

    from desktop.lifecycle import DATA_DIR_ENV

    script = """
import os, sys
sys.path.insert(0, %r)
from desktop.lifecycle import run_server_worker

class Server:
    server_address = ("127.0.0.1", 43125)
    def serve_forever(self, poll_interval=0.5):
        for i in range(4000):
            print("[%%6.1fs] generation step %%d %%s" %% (i / 10.0, i, "x" * 60), flush=True)
        print("LAST-LINE-PRINTED", flush=True)
    def shutdown(self):
        pass
    def server_close(self):
        pass

def create_server(port, host):
    print("STARTUP-IMPORT-PRINTED", flush=True)
    os.write(1, b"native startup output\\n")
    return Server(), port

raise SystemExit(run_server_worker(port=43125, log_dir=%r, server_factory=create_server))
""" % (str(Path(__file__).resolve().parents[1]), str(tmp_path / "logs"))
    process = subprocess.Popen(
        [sys.executable, "-c", script],
        env=dict(os.environ, **{DATA_DIR_ENV: str(tmp_path / "data")}),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL)
    try:
        line = process.stdout.readline().decode("utf-8")
        assert '"port"' in line
        # Deliberately never read stdout again: this is the window process.
        assert process.wait(timeout=30) == 0
    finally:
        if process.poll() is None:
            process.kill()
    log_text = (tmp_path / "logs" / "cartovox-server.log").read_text(
        encoding="utf-8")
    assert "STARTUP-IMPORT-PRINTED" in log_text
    assert "generation step 3999" in log_text
    assert "LAST-LINE-PRINTED" in log_text


def test_window_process_drains_whatever_the_worker_still_writes(tmp_path):
    """Even a worker that keeps using the pipe cannot fill it."""
    import sys
    import time

    marker = tmp_path / "printed-everything"
    script = """
import os, sys, time
os.write(1, b'{"port": 43126, "pid": %%d}\\n' %% os.getpid())
for i in range(3000):
    os.write(1, ("line %%d " %% i + "y" * 100 + "\\n").encode())
open(%r, "w").write("done")
while os.read(0, 4096):
    pass
""" % str(marker)
    session = DesktopSession(
        app_data_dir=tmp_path,
        server_mode="process",
        worker_command_override=[sys.executable, "-c", script],
        readiness_probe=lambda url: True,
        active_work_probe=lambda url: [],
        startup_timeout=20,
    )
    session.start()
    try:
        deadline = time.monotonic() + 15
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert marker.exists(), "the worker blocked on a pipe nobody was reading"
    finally:
        session.stop()


@pytest.mark.parametrize("startup_read_ahead", [True, False])
def test_default_server_factory_respects_the_desktop_startup_warming_policy(monkeypatch, startup_read_ahead):
    # A first launch has no Matplotlib font cache. Built inside a request it
    # held the import lock that /maps and /edits wait on, and a freshly
    # imported world's map never opened; the server starts that import itself.
    import studio
    from desktop import lifecycle

    calls = []
    monkeypatch.setattr(lifecycle, "_allow_speculative_startup_imports", lambda: startup_read_ahead)
    monkeypatch.setattr(studio, "create_server", lambda port, host: (FakeServer(), port))
    monkeypatch.setattr(studio, "warm_map_stack",
                        lambda delay=0.0: calls.append(("warm", delay)))
    # The World map's tile workers are enabled (none start until a world opens).
    monkeypatch.setattr(studio, "start_map_tile_pool", lambda: calls.append(("tiles",)))
    server, port = lifecycle._default_server_factory(43125, "127.0.0.1")
    assert isinstance(server, FakeServer) and port == 43125
    assert server.startup_read_ahead is startup_read_ahead
    assert calls == ([("warm", lifecycle.MAP_STACK_WARMUP_DELAY_SECONDS)] if startup_read_ahead else []) + [("tiles",)]
    assert 0 < lifecycle.MAP_STACK_WARMUP_DELAY_SECONDS <= 5


def test_map_stack_warmup_imports_what_maps_and_edits_need():
    import sys
    import studio

    thread = studio.warm_map_stack()
    assert thread.daemon
    thread.join(timeout=120)
    assert not thread.is_alive()
    assert {"world.map_catalog", "world.override", "world.render", "matplotlib"} <= set(sys.modules)


def test_windows_preload_imports_the_native_map_dependencies():
    from importlib import metadata
    import json
    import subprocess
    import sys
    from packaging.markers import default_environment
    from desktop.build.build_provenance import locked_versions

    raw = subprocess.check_output([sys.executable, "-c", """
import json, logging, sys
native_files = set()
def record_native_import(event, args):
    if event == 'import' and isinstance(args[1], str) and args[1].endswith(('.pyd', '.so')):
        native_files.add(args[1])
sys.addaudithook(record_native_import)
from desktop.lifecycle import _preload_windows_native_runtime
_preload_windows_native_runtime(logging.getLogger('cartovox.desktop'))
print(json.dumps({'modules': list(sys.modules), 'native_files': sorted(native_files)}))
"""], cwd=Path(__file__).resolve().parents[1], text=True, timeout=45)
    imports = json.loads(raw.strip().splitlines()[-1])
    assert {"numpy._core._multiarray_umath", "PIL._imaging", "PIL._imagingft", "PIL._webp",
            "matplotlib.ft2font", "matplotlib._image", "matplotlib._path",
            "matplotlib.backends._backend_agg"} <= set(imports["modules"])

    windows = dict(default_environment(), sys_platform="win32", os_name="nt",
                   platform_system="Windows", platform_machine="AMD64")
    loaded = {Path(file).resolve() for file in imports["native_files"]}
    missing = []
    for name in locked_versions(environment=windows):
        try:
            wheel = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            # A Mac run can inspect the shared wheels. The Windows run also
            # checks the platform-specific WinRT wheels in its environment.
            continue
        extensions = {wheel.locate_file(file).resolve() for file in wheel.files or ()
                      if file.suffix in {".pyd", ".so"} and not file.parts[0].startswith("..")}
        if extensions and not extensions & loaded:
            missing.append(name)
    assert not missing, f"Locked native wheel missing from Windows preload: {missing}"


def _announcing_worker(tmp_path, *, started_marker):
    """A stand-in worker that notes when it started, then says its port."""
    import sys

    script = """
import os, time
open(%r, "w").write(repr(time.monotonic()))
os.write(1, b'{"port": 43127, "pid": %%d}\\n' %% os.getpid())
while os.read(0, 4096):
    pass
""" % str(started_marker)
    return DesktopSession(
        app_data_dir=tmp_path,
        server_mode="process",
        worker_command_override=[sys.executable, "-c", script],
        readiness_probe=lambda url: True,
        active_work_probe=lambda url: [],
        startup_timeout=20,
    )


def test_prestart_spawns_the_worker_that_start_then_waits_for(tmp_path):
    """The launcher spawns the worker before the window toolkit is even
    imported (DesktopSession.prestart); start() takes that worker, it does
    not spawn a second."""
    import time

    marker = tmp_path / "worker-started"
    session = _announcing_worker(tmp_path, started_marker=marker)
    try:
        assert session.prestart() is True
        spawned = session.worker_pid
        assert spawned is not None
        # Spawned but not yet serving: not running, and no address yet.
        assert not session.running
        with pytest.raises(RuntimeError):
            session.url
        deadline = time.monotonic() + 15
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert marker.exists(), "the worker did not start before start() was called"
        session.start()
        assert session.running
        assert session.worker_pid == spawned
        assert session.url == "http://127.0.0.1:43127"
        # Asked again, nothing new is spawned.
        assert session.prestart() is True
        assert session.worker_pid == spawned
    finally:
        session.stop()
    assert session.worker_pid is None
    with SingleInstanceLock(tmp_path / "cartovox.lock"):
        pass


def test_start_replaces_a_prestarted_worker_that_died(tmp_path):
    import sys

    session = DesktopSession(
        app_data_dir=tmp_path,
        server_mode="process",
        worker_command_override=[sys.executable, "-c", "raise SystemExit(3)"],
        readiness_probe=lambda url: True,
        startup_timeout=5,
    )
    assert session.prestart() is True
    session._process.wait(timeout=10)
    # A worker that exits is spawned again and its exit reported, as before.
    with pytest.raises(RuntimeError, match="exited during startup"):
        session.start()
    assert session.worker_pid is None


def test_prestart_is_only_for_the_worker_process():
    session = DesktopSession(server_factory=lambda port, host: (FakeServer(), port))
    assert session.server_mode == "thread"
    assert session.prestart() is False
    assert session.worker_pid is None

"""The second, restartable part of a Studio build.

Only the products of the saved map are authoritative here. A process may
also have a warm simulation checkpoint to save. Losing it on quit costs
time on the next edit but cannot change which world we publish.
"""
from __future__ import annotations

from concurrent.futures import CancelledError, FIRST_COMPLETED, ThreadPoolExecutor, wait as futures_wait
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from graphlib import TopologicalSorter
from functools import lru_cache
import json
import logging
import os
import pickle
from pathlib import Path
import threading
import time
from typing import Callable


@dataclass(frozen=True)
class Product:
    name: str
    reads: tuple[str, ...]
    write: Callable[[], None]


def run_products(products, *, inputs=(), cancelled=lambda: False, completed=lambda _name: None,
                 workers=3, before=lambda: None):
    """``before`` runs in the worker ahead of each product. No worker waits on another worker. Reject typos and cycles before writing."""
    work = {p.name: p for p in products}
    if len(work) != len(products) or set(inputs).intersection(work):
        raise ValueError("Duplicate publication product")
    graph = TopologicalSorter()
    for product in products:
        missing = set(product.reads).difference(inputs, work)
        if missing:
            raise ValueError(f"Undeclared publication inputs: {sorted(missing)}")
        graph.add(product.name, *(name for name in product.reads if name in work))
    graph.prepare()
    # The climate and artwork worker allowance is thread-local. Inherit
    # it explicitly as well as the world's context-local biomes and goods.
    from .generation_performance import current_limit, foreground_cores, publication_lane, worker_limit
    limit = current_limit()
    workers = max(1, min(workers, limit, foreground_cores()))

    def invoke(write):
        before()
        with publication_lane(), worker_limit(limit):
            write()

    running = {}
    ready = []
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='publish') as pool:
        while graph.is_active():
            if cancelled():
                raise CancelledError()
            ready.extend(graph.get_ready())
            while ready and len(running) < workers:
                name = ready.pop(0)
                running[pool.submit(copy_context().run, invoke, work[name].write)] = name
            done, _ = futures_wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                future.result()
                name = running.pop(future)
                completed(name)
                graph.done(name)
    if cancelled():
        raise CancelledError()


def _check_inputs(root):
    """Inputs to saved-world checks, within one local publication only.

    The Library adds illustration indexes and a display policy. No
    scientific, market or military check reads those. Include everything
    else in that document, plus the actual files (including overrides and
    the separate lore) on either side of the handoff. A replacement, a
    missing input or a racing read must send us back through validation.
    """
    from .freshness import stat_stamp
    from .manifest import load_json
    from .publication import FILENAME
    from .publication_cache import json_digest
    from .edit_session import FILENAME as lease

    root = Path(root)
    try:
        path = root / 'world_summary.json'
        before = stat_stamp(path)
        summary = load_json(path)
        if before != stat_stamp(path) or not isinstance(summary, dict):
            return None
        illustrations = ('arms', 'flags', 'city_plans', 'lore_presentation')
        inputs = {k: v for k, v in summary.items() if k not in illustrations}
        files = {p.name: stat_stamp(p) for p in root.iterdir()
                 if p.suffix in ('.json', '.npz', '.geojson')
                 # A writer's file before it has its name is not one yet.
                 and not p.name.startswith('.tmp-')
                 # The writer heartbeat rotates every 30 seconds,
                 # even when no publication evidence has changed.
                 and p.name not in (FILENAME, lease, 'world.json', 'world_summary.json')}
        if any(len(stamp) != 4 for stamp in files.values()):
            return None
        return root.resolve(), files, json_digest(inputs)
    except (OSError, ValueError):
        return None


def packed_story(lore, stats):
    """The lore, and the summary less it, as they stand: packed once for
    the readers that price the markets and draw the arms."""
    return pickle.dumps((lore, {name: row for name, row in stats.items() if name != 'lore'}),
                        protocol=pickle.HIGHEST_PROTOCOL)


def draw_art(root, story, plan):
    """The arms, flags and city plans, as the summary records them: what a
    local rebuild's reader draws while the markets are priced. ``story`` is
    :func:`packed_story`, not saved yet, and read here as the saved files
    will give it back."""
    from . import flags, heraldry
    from .manifest import _json_text
    lore, stats = json.loads(_json_text(list(pickle.loads(story)), True))
    drawn = {'arms': heraldry.summary_rows(heraldry.write(root, lore=lore, summary=stats, seed=int(plan['seed']))),
             'flags': flags.write(root, lore)}
    if plan['cities']:
        drawn['city_plans'] = _city_plans(root, lore, stats, plan)
    return drawn


def draw_pages(root):
    """The Compendium and the handbooks, from the saved summary."""
    from .codex import build_codex_vault
    from .handbook import build_handbooks
    from .manifest import load_json
    stats = load_json(os.path.join(root, 'world_summary.json'))
    # The vault annotates field status in place, and the handbooks read the
    # saved lore, so they are written first.
    build_handbooks(root, stats['lore'], dict(stats))
    build_codex_vault(root, stats['lore'], dict(stats))


def _city_plans(root, lore, stats, plan, stop=None):
    from . import city_plans
    inputs = dict(names=stats['names'], cradles=stats.get('cradles', []),
                  secondary=stats.get('secondary_centres', []), towns=stats.get('towns', []),
                  realms=lore.get('realms', []))
    fields = city_plans.saved_city_fields(root, rivers=False)
    sites = city_plans.city_sites(**inputs, realm_grid=fields['realm'])
    # Use the town planner's own window and tributary halo instead
    # of reconstructing every river on the planet for a few seats.
    if sites:
        near = [(site['row'], site['col']) for site in sites]
        fields['river_reaches'] = city_plans.saved_drawn_rivers(root, fields, near=near)
    return city_plans.build_city_plans(root, **inputs, fields=fields, sites=sites,
                                       seed=int(plan['story_seed']), stop=stop)


class Library:
    """A local rebuild's library, drawn in its readers beside the build.

    Every file goes where the background publication would write it, after
    the commit point and before the map opens, so a build that then fails
    is put back with them (``Readers.close`` waits for the drawing first).
    A piece a reader could not draw is left to the background publication,
    which writes the whole library again after a restart in any case.
    """

    def __init__(self, root, readers, plan, story):
        self.root, self.readers = root, readers
        self.art = readers.submit('pictures', 'publication_work', 'draw_art', root, story, plan)
        self.pages = None

    def fold(self, stats):
        """The drawn rows and the presentation in ``stats``, before it is
        saved, as the background publication's summary product adds them.
        False when the art was not drawn."""
        from .lore_status import ensure_lore_field_status
        from .political_presentation import resolve_political_presentation
        try:
            drawn = self.art.result() if self.art is not None else None
        except Exception:  # noqa: BLE001 - the background publication draws it, or reports why not
            _log.info('The arms and city plans were left to the background', exc_info=True)
            drawn = None
        if drawn is None:
            self.art = None
            return False
        stats.update(drawn)
        resolve_political_presentation(self.root, ensure_lore_field_status(stats['lore']), stats)
        return True

    def bind(self):
        """Draw the pages, once the summary and the lore are saved."""
        if self.art is not None:
            self.pages = self.readers.submit('pictures', 'publication_work', 'draw_pages', self.root)

    def wait_for_pages(self):
        """Whether the pages are written. An error in drawing them is left
        to the background publication, which reports its own."""
        try:
            return self.pages is not None and (self.pages.result(), True)[1]
        except Exception:  # noqa: BLE001
            _log.info('The Compendium was left to the background', exc_info=True)
            return False


@dataclass
class LocalChecks:
    """Never serialized. A restart or a different world always checks afresh."""
    inputs: tuple | None
    report: dict
    #: The library this build drew before its map opened, or None.
    library: Library | None = None

    @classmethod
    def run(cls, root):
        from .scientific_validation import publication_checks
        return cls(_check_inputs(root), publication_checks(root))

    @classmethod
    def begin(cls, root, readers, ground):
        """Start the same checks in ``readers``; the call finishes them here.

        ``ground`` is the ground's half, read earlier. The markets are
        priced again on the lane that priced them, where the deposits and
        species they stand on have just been read.
        """
        from .population import held_references
        from .publication_readers import result_or
        from .scientific_validation import publication_story_check, publication_story_checks
        lanes = {'economy': 'goods', 'coupling': 'ground', 'routes': 'ground', 'metrics': 'ground',
                 'lore': 'ground', 'military': 'pictures'}
        held = dict.fromkeys(lanes, ())
        held['military'] = (held_references(),)
        jobs = {name: readers.submit(lanes[name], 'scientific_validation', 'publication_story_check',
                                     root, name, *more) for name, more in held.items()}
        # Every file they read is final, and the build holds the folder.
        inputs = _check_inputs(root)

        def finish():
            rows = {name: lambda name=name: result_or(
                        jobs[name], lambda: publication_story_check(root, name, *held[name]))
                    for name in jobs}
            early = result_or(ground, lambda: None)
            report = publication_story_checks(root, early, rows)
            # The deposits stay with the lane that placed them, so it keeps
            # them beside the finished world, as deposits.keep does here.
            readers.submit('goods', 'deposits', 'keep', root)
            return cls(inputs, report)
        return finish

    def reusable(self, root):
        return self.inputs is not None and self.inputs == _check_inputs(root)


class _Once:
    """A finished build's stage writer, let go once it has written.

    It holds the whole simulation, which otherwise stayed in memory beside
    the open map until the last handbook was written."""

    def __init__(self, write):
        self._write = write

    def __call__(self, root):
        write, self._write = self._write, None
        if write is None:
            return
        try:
            write(root)
        finally:
            del write
            import gc
            from .allocator import release_freed_blocks, trim_heap
            gc.collect()
            release_freed_blocks()
            trim_heap()


@dataclass
class _Session:
    root: str
    reporter: object = None
    build: str = ''
    checkpoint: Callable | None = None
    cleanup: Callable | None = None
    checked: LocalChecks | None = None


_session = ContextVar('studio_publication', default=None)
_lock = threading.RLock()
# Only one tail can retain a live simulation at a time. Its pool obeys the
# same worker limit as the build (one on a low-memory machine).
_queue = ThreadPoolExecutor(max_workers=1, thread_name_prefix='world-library')
_active = {}
_reserved = set()
_log = logging.getLogger(__name__)


def enabled(directory):
    session = _session.get()
    return session is not None and session.root == os.path.realpath(directory)


@contextmanager
def map_first(directory, relocated=None, *, reporter=None):
    """Only split live Studio builds, never a staging copy or a CLI export.

    The runner still owns the folder while it names and registers the world.
    Launch after this, even if the browser hasn't polled for completion yet.
    """
    if not directory:
        yield
        return
    session = _Session(os.path.realpath(directory), reporter)
    token = _session.set(session)
    try:
        yield
    finally:
        try:
            if session.build:
                root = relocated() if relocated else directory
                if reporter is None:
                    launch(root)
                else:
                    # The child keeps the simulation, stage writers and their
                    # cleanup callbacks. Nothing holding arrays is pickled.
                    try:
                        if reporter.completed:
                            run = _Run(session.build, checked=session.checked)
                            reporter.publication("ready", run.build, bool(session.checkpoint))
                            _publish(root, run, session.checkpoint, reporter=reporter)
                            reporter.publication("result", run.state, run.error)
                    finally:
                        if session.cleanup:
                            session.cleanup()
        finally:
            _session.reset(token)


def launch(directory):
    """A completed job may be polled before its runner returns."""
    session = _session.get()
    if session and session.build:
        with _lock:
            _reserved.discard(session.build)
            _start(os.path.realpath(directory), session.checkpoint, session.cleanup, checked=session.checked)
            session.build = ''
            session.checkpoint = session.cleanup = session.checked = None


def open_map(directory, plan, checkpoint, cleanup=None, *, checked=None):
    from . import publication
    session = _session.get()
    with _lock:
        reserve = session.reporter.reserve_map if session.reporter else None
        session.build = publication.map_ready(directory, plan, reserve=reserve)
        session.checkpoint = _Once(checkpoint) if checkpoint else None
        session.cleanup = cleanup
        session.checked = checked
        _reserved.add(session.build)


@dataclass
class _Run:
    build: str
    pending: list = field(default_factory=list)
    stop: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    state: str = 'writing'
    error: str = ''
    checked: LocalChecks | None = None
    #: Something the author opened waits for the library: stop giving way.
    wanted: threading.Event = field(default_factory=threading.Event)
    #: The arms, flags and city plans are drawn and the summary lists them.
    listed: threading.Event = field(default_factory=threading.Event)
    started: float = field(default_factory=time.monotonic)


#: A library resumed in Studio itself (after a quit or a crash) shares its
#: interpreter with the requests that paint the map. Each product waits
#: until they have been quiet this long; the whole run gives way no longer
#: than the limit, so an author who never pauses still gets the library.
QUIET_SECONDS = 3.0
QUIET_LIMIT_SECONDS = 180.0


def _give_way(run):
    from .server_activity import quiet_for
    deadline = run.started + QUIET_LIMIT_SECONDS
    while (quiet_for() < QUIET_SECONDS and time.monotonic() < deadline
           and not run.stop.is_set() and not run.wanted.is_set()):
        run.wanted.wait(0.25)


def _record(root):
    from .publication import FILENAME
    try:
        st = os.stat(os.path.join(root, FILENAME), follow_symlinks=False)
    except OSError:
        return None
    return _pending(root, (st.st_ino, st.st_size, st.st_mtime_ns))


@lru_cache(maxsize=64)
def _pending(root, stamp):
    from .publication import _read, is_handoff
    row = _read(Path(root))
    return row if is_handoff(row) else None


def writing(directory):
    """Whether this world's library is still to be written."""
    return _record(os.path.realpath(directory)) is not None


def _start(root, checkpoint=None, cleanup=None, *, retry=False, checked=None):
    """Under _lock. An interrupted tail starts from the durable map, not a pickle."""
    run = _active.get(root)
    if run and not run.done.is_set():
        return run
    record = _record(root)
    if not record or record['build_id'] in _reserved:
        return None
    if run and run.build == record['build_id'] and not retry:
        return run
    run = _register(root, record, checkpoint)
    run.checked = checked
    _queue.submit(_publish, root, run, checkpoint, cleanup)
    return run


def _register(root, record, checkpoint):
    pending = ['goods', 'arms', 'vault', 'books', 'checks']
    if record['remaining'].get('cities'):
        pending.insert(2, 'cities')
    if checkpoint:
        pending.append('checkpoint')
    run = _Run(record['build_id'], pending)
    _active[root] = run
    return run


def _ended(root, run):
    with _lock:
        if run.state == 'complete':
            _active.pop(root, None)
        run.done.set()
        run.listed.set()


def _finished(run, name):
    """One product written. Under _lock."""
    if name in run.pending:
        run.pending.remove(name)
    if name == 'summary':
        run.listed.set()


class SupervisedPublication:
    """Studio owns the folder leases, waiting readers and pause button.

    The child owns the actual writers. Only small status messages cross
    the pipe. Until join, even an abrupt exit cannot start a second writer.
    """
    def __init__(self):
        self.build = self.root = self.run = None
        self.result = 'failed'
        self.error = 'interrupted'
        self.leases = ExitStack()

    def reserve(self, build):
        with _lock:
            if self.build or build in _reserved:
                raise RuntimeError("Duplicate map handoff")
            self.build = build
            _reserved.add(build)

    def ready(self, directory, build, checkpoint):
        from .folder_access import reading
        self.root = os.path.realpath(directory)
        self.leases.enter_context(reading(self.root))
        with _lock:
            record = _record(self.root)
            if self.run or not record or build != self.build or record['build_id'] != build:
                raise RuntimeError("The prepared map changed before handoff")
            self.run = _register(self.root, record, checkpoint)

    def product(self, name):
        with _lock:
            _finished(self.run, name)

    def sealing(self):
        # The child's own moving() cannot drain Studio's HTTP readers.
        from .folder_access import moving
        self.leases.close()
        self.leases.enter_context(moving(self.root))

    def close(self):
        self.leases.close()
        with _lock:
            _reserved.discard(self.build)
            if self.run:
                self.run.state = self.result
                self.run.error = self.error
                _ended(self.root, self.run)
        if self.run and self.result == 'complete':
            from .kept_answers import keep_catalogue_when_quiet
            keep_catalogue_when_quiet(self.root)


def status(directory, action=None):
    from .progressive import status as with_refinement
    return with_refinement(directory, library_status(directory, action), action)


def library_status(directory, action=None):
    root = os.path.realpath(directory)
    with _lock:
        run = _start(root, retry=action == 'resume')
        if not run:
            return {'state': 'complete'}
        if action == 'pause' and run.state == 'writing':
            run.stop.set()
            run.state = 'stopping'
        progress = {'state': run.state, 'pending': list(run.pending)}
        if run.state == 'failed':
            progress['error'] = run.error
        return progress


def needed(path):
    """Leave the map, its numerical tools and inspection off the library queue."""
    suffix = path.split('/', 4)[4] if path.count('/') >= 4 else ''
    section, _, relative = suffix.partition('/')
    if section == 'file':
        from urllib.parse import unquote
        from .data_sheets import managed
        name = unquote(relative)
        if name.startswith('previews/'):
            # The pictures of the build itself. One asked for as the world was
            # saved held a connection of the page until the library was written.
            return False
        return not managed(name) and name not in {'world_data.npz', 'world_features.geojson',
                                                  'hydrology_graph.json', 'world_config.json'}
    return section in {
        'export', 'download', 'backup', 'codex', 'vault', 'arms', 'flags', 'plates',
        'town-plans', 'town-plan', 'town-services', 'manuscript', 'gazetteer', 'city-plans',
        'book-map', 'continent-atlas', 'player-atlas', 'region-atlas', 'plate-poster',
        'plate-preview', 'plate-zoom', 'generated-lore', 'lore-detail',
        'trade-flows', 'price-list', 'foodways', 'coinage', 'settlement-catalog',
        'settlement-context', 'tags', 'relations-graph', 'family-tree', 'omni-search',
        'checks', 'handbooks', 'markets', 'goods', 'worldbook',
        'realm-dashboard', 'atlas', 'author-pages', 'places', 'lore', 'economy',
    }


def listed(path):
    """Whether a needed path shows only the sheets the summary lists.
    The Atlas waited for the Compendium, the handbooks and the checks as
    well, after its own city plans were drawn."""
    suffix = path.split('/', 4)[4] if path.count('/') >= 4 else ''
    section, _, relative = suffix.partition('/')
    if section == 'file':
        return relative.partition('/')[0] in {'plates', 'city_plans'}
    return section in {'plates', 'plate-preview'}


def wait(directory, only_listed=False):
    """Consumers call before taking a folder lease: sealing needs the writer lease.

    ``only_listed`` waits for what :func:`listed` shows, not the whole library."""
    root = os.path.realpath(directory)
    with _lock:
        run = _start(root, retry=True)
    if run:
        run.wanted.set()
        if only_listed:
            run.listed.wait()
            with _lock:
                if not run.done.is_set():
                    return True
        run.done.wait()
        return run.state == 'complete'
    return True


def stop(directory):
    """End a library still being written, for a world about to be deleted. It
    is never started again here: a library that cannot be written (a full
    disk) must not keep the world from being deleted."""
    with _lock:
        run = _active.get(os.path.realpath(directory))
        if not run or run.done.is_set():
            return
        run.stop.set()
        if run.state == 'writing':
            run.state = 'stopping'
    run.done.wait()


def _publish(root, run, checkpoint, cleanup=None, *, reporter=None):
    from . import publication
    from .folder_access import reading
    from .custom_biomes import world_biomes
    from .markets import world_goods
    from .low_memory import saved_worker_policy
    from .names import installed_tongues
    from .tongues import specs_from_world_dir

    def cancelled():
        return reporter.publication_stopped() if reporter else run.stop.is_set()

    def completed(name):
        if reporter:
            reporter.publication("product", name)
            return
        with _lock:
            _finished(run, name)

    try:
        if reporter:
            # The map is on screen: its tiles and the page come first on a
            # computer with few cores. This process ends with the library.
            from .performance import give_way
            give_way()
        with reading(root):
            current = _record(root)
            if not current or current['build_id'] != run.build:
                raise CancelledError()
            if cancelled():
                raise CancelledError()
            with world_goods(root), world_biomes(root), saved_worker_policy(root), \
                    installed_tongues(specs_from_world_dir(root)):
                options = dict(checked=run.checked) if run.checked else {}
                if not reporter:
                    options['before'] = lambda: _give_way(run)
                checks = _products(root, current['remaining'], checkpoint, cancelled, completed, **options)
        # Never promote an old worker's output over a newer revision.
        if reporter:
            reporter.publication("sealing")
        if cancelled():
            raise CancelledError()
        publication.finish(root, validated=lambda: checks, continuation=run.build)
        from .deposits import keep
        try:
            keep(root)
        except (OSError, ValueError, TypeError):
            _log.warning('Could not retain deposits for %s', root)
    except CancelledError:
        run.state = 'paused'
    except Exception as exc:
        import errno
        # Send the UI a translatable reason, never local paths or a traceback.
        run.error = ('space' if isinstance(exc, OSError) and exc.errno == errno.ENOSPC
                     else 'access' if isinstance(exc, PermissionError)
                     else 'checks' if isinstance(exc, ValueError)
                     else 'write')
        _log.exception('Could not finish the library for %s', root)
        run.state = 'failed'
    else:
        run.state = 'complete'
    finally:
        # The stage compressor owns a temporary folder, including when
        # publication was paused before its first product could start.
        if cleanup:
            try:
                cleanup()
            except Exception:
                _log.exception('Could not release the stage checkpoint for %s', root)
        _ended(root, run)


def _products(root, plan, checkpoint, cancelled, completed, *, checked=None,
              before=lambda: None):
    from . import flags, heraldry, provinces
    from .codex import _write_lore, build_codex_vault
    from .lore_status import ensure_lore_field_status
    from .political_presentation import resolve_political_presentation
    from .generation_performance import publication_workers
    from .species_ranges import REQUIRED_FIELDS
    from .handbook import build_handbooks
    from .lore_override import get_lore_overrides
    from .manifest import atomic_write_json, load_json
    from .override import _reckon_goods
    from .scientific_validation import publication_checks

    summary_path = os.path.join(root, 'world_summary.json')
    stats = load_json(summary_path)
    lore, names = stats['lore'], stats['names']
    seed = int(plan['seed'])
    updates = {}
    reports = []
    # Drawn and folded into the saved summary before the map opened.
    library = checked.library if checked else None
    drawn = library is not None and library.art is not None
    bound, pages_lock = [], threading.Lock()

    def goods():
        # A local solve has already priced and validated these markets.
        # Journals from earlier releases still need the original pass.
        if plan.get('goods_ready'):
            return
        # Other workers read the initial snapshot. Don't mutate it under them.
        import copy
        fresh = copy.deepcopy(lore)
        _reckon_goods(root, fresh, dict(stats), provinces.read(root)['realms'], names,
                      get_lore_overrides(root), float(plan['radius']), plan.get('held_counts'))
        updates['lore'] = fresh

    def arms():
        if drawn:
            return
        updates['arms'] = heraldry.summary_rows(heraldry.write(root, lore=lore, summary=stats, seed=seed))
        updates['flags'] = flags.write(root, lore)

    def cities():
        if plan['cities'] and not drawn:
            updates['city_plans'] = _city_plans(root, lore, stats, plan, stop=cancelled)

    def summary():
        if drawn:
            return
        stats.update(updates)
        # Resolve compatibility before either writer changes the old
        # files it is based on. These two inputs are also what checks read.
        applied = ensure_lore_field_status(stats['lore'])
        resolve_political_presentation(root, applied, stats)
        _write_lore(os.path.join(root, 'world_lore.json'), applied)
        atomic_write_json(summary_path, stats)

    def vault():
        # The vault annotates field status in place. The handbook should
        # see the saved snapshot throughout its run.
        if pages_bound():
            return
        import copy
        snapshot = dict(stats, lore=copy.deepcopy(stats['lore']))
        build_codex_vault(root, snapshot['lore'], snapshot)

    def pages_bound():
        with pages_lock:
            if not bound:
                bound.append(drawn and library.wait_for_pages())
            return bound[0]

    def books():
        if pages_bound():
            return
        build_handbooks(root, stats['lore'], dict(stats))

    def checks():
        reports.append(checked.report if checked and checked.reusable(root) else publication_checks(root))

    products = [
        Product('cities', ('land', 'elevation', 'is_river', 'lake', 'flow_angle_rad', 'canopy', 'realm',
                           'hydrology_graph', 'radius_km', 'realms', 'names', 'towns', 'cradles',
                           'secondary_centres', 'story_seed'), cities),
        Product('goods', (*REQUIRED_FIELDS, 'bedrock_id', 'soil_id', 'resources', 'transport',
                          'realms', 'names', 'lore', 'provinces', 'radius_km', 'lore_overrides'), goods),
        Product('arms', ('lore', 'realms', 'seed', 'lore_overrides'), arms),
        Product('summary', ('goods', 'arms', 'cities'), summary),
        Product('vault', ('summary', 'names', 'cities', 'arms'), vault),
        Product('books', ('summary', 'names', 'realms', 'goods'), books),
        Product('checks', ('summary', 'ground', 'water', 'transport'), checks),
    ]
    if checkpoint is not None:
        products.insert(0, Product('checkpoint', ('ground', 'water', 'realms'), lambda: checkpoint(root)))
    inputs = {*REQUIRED_FIELDS, 'bedrock_id', 'soil_id', 'flow_angle_rad', 'realm', 'provinces',
              'hydrology_graph', 'radius_km', 'names', 'realms', 'lore', 'lore_overrides', 'towns',
              'cradles', 'secondary_centres', 'seed', 'story_seed', 'transport', 'resources',
              'ground', 'water'}
    # A validation reader can hold ~1600 bytes per cell, a city sheet
    # around 512 MiB. Use the existing admission policy on small machines.
    config = load_json(os.path.join(root, 'world_config.json'))
    cells = int(config.get('width', 0)) * int(config.get('height', 0))
    workers = publication_workers(max(512 * 1024**2, cells * 1600))
    run_products(products, inputs=inputs, cancelled=cancelled, completed=completed,
                 workers=min(3, workers), before=before)
    return reports[0]

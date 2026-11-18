"""Dated-state reads reused by input identity, with bounded mutable copies."""
from collections import OrderedDict
import os
from pathlib import Path
import threading

from .freshness import digest, input_stamp, stat_stamp
from .history_ground import HISTORY_INPUT_FILES
from .read_cache import ReadCache

STATES = ReadCache(64 * 1024 * 1024, max_entries=8)
VERIFIED = OrderedDict()
LOCK = threading.RLock()
INPUTS = (
    *HISTORY_INPUT_FILES,
    'historical_map.json', 'history_run.json',
    'history_eras.json', 'history_parcels.npz',
)


def state_at(world_dir, year=None, branch='canon', *, places=None, shared=False):
    """The world as it stood in ``year`` on ``branch``.

    Each caller gets its own copy of a kept state, free to change. With
    ``shared`` it is handed the kept one's places, routes and snapshot
    themselves, and only what the state's own readers write into (its
    realm names and grids, what it keeps, its metadata) is its own: for a
    caller that only reads the state, as a book's Checks do, where copying
    each year's history was a fifth of a run."""
    from .historical_state import HistoricalState, STATE_DIR, branch_id, scene_year
    try:
        dated, line = scene_year(year), branch_id(branch)
    except ValueError:
        return HistoricalState(world_dir, year, branch, places=places)
    root = os.path.realpath(world_dir)
    snapshots = tuple(sorted(f'{STATE_DIR}/{path.name}' for path in (Path(root) / STATE_DIR).glob('*.json')))
    key = (root, input_stamp(root, (*INPUTS, *snapshots)), dated, line,
           digest(places, default=str) if places is not None else None)
    cached = STATES.peek(key) if shared else STATES.get(key)
    if cached is not None:
        # Preserve the class interface while keeping every caller's edits private.
        result = HistoricalState.__new__(HistoricalState)
        result.__dict__.update(cached)
        if shared:
            result.__dict__.pop('_kept', None)
            for name in ('metadata', 'realm_names', '_grids'):
                result.__dict__[name] = dict(cached[name])
        return result
    result = HistoricalState(root, dated, line, places=places)
    if result.metadata['status'] != 'unavailable':
        # Large JSON snapshots can expand substantially when decoded. Keep
        # their verification marker, but do not retain an oversized state.
        snapshot = result.metadata.get('state_key')
        size = stat_stamp(Path(root) / STATE_DIR / f'{snapshot}.json') if snapshot else None
        if size is None or len(size) == 1 or size[0] * 12 <= STATES.max_bytes:
            STATES.put(key, result.__dict__)
    return result


def accepted_snapshot(path, key):
    from .historical_state import _json
    stamp = stat_stamp(path)
    identity = (os.path.realpath(path), key, stamp)
    snapshot = _json(path)
    with LOCK:
        verified = identity in VERIFIED
        if verified:
            VERIFIED.move_to_end(identity)
    if not verified:
        if digest(snapshot) != key:
            raise ValueError('The accepted historical snapshot is damaged; restore it from a project backup')
        if stat_stamp(path) == stamp:
            with LOCK:
                VERIFIED[identity] = True
                while len(VERIFIED) > 128:
                    VERIFIED.popitem(last=False)
    return snapshot

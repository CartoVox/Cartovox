"""Dated-state reads reused by input identity, with bounded mutable copies."""
from collections import OrderedDict
import os
from pathlib import Path
import threading

from .freshness import digest, input_stamp, stat_stamp
from .read_cache import ReadCache

STATES = ReadCache(64 * 1024 * 1024, max_entries=8)
VERIFIED = OrderedDict()
LOCK = threading.RLock()
INPUTS = (
    'world_data.npz', 'world_config.json', 'world_summary.json', 'world_lore.json',
    'world_features.geojson', 'historical_map.json', 'history_run.json',
    'history_eras.json', 'history_parcels.npz',
)


def state_at(world_dir, year=None, branch='canon', *, places=None):
    from .historical_state import HistoricalState, STATE_DIR, branch_id, scene_year
    try:
        dated, line = scene_year(year), branch_id(branch)
    except ValueError:
        return HistoricalState(world_dir, year, branch, places=places)
    root = os.path.realpath(world_dir)
    snapshots = tuple(sorted(f'{STATE_DIR}/{path.name}' for path in (Path(root) / STATE_DIR).glob('*.json')))
    key = (root, input_stamp(root, (*INPUTS, *snapshots)), dated, line,
           digest(places, default=str) if places is not None else None)
    cached = STATES.get(key)
    if cached is not None:
        # Preserve the class interface while keeping every caller's edits private.
        result = HistoricalState.__new__(HistoricalState)
        result.__dict__.update(cached)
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

"""Hand back what the server holds for reading saved worlds.

Opening a world fills the server's read caches: the climate explainer's
model, the hazard maps, the language map, the gazetteer's index, and once a
continent or region map is open, its whole-frame fields, its drawn tiles,
its names and peoples. Each cache is bounded, but together they kept well
over a gigabyte of a Full world for as long as CartoVox stayed open, and a
rebuild makes the ones it was opened with stale anyway. A tester had to
close and reopen the app before a region map would start: the memory check
read the caches as memory in use.

They are handed back:

* before a build that needs the memory gate (world/jobs.py);
* when a build or export finishes, and when the server has done no real work
  for a while (:class:`IdleRelease`);
* before a memory check decides whether work fits (:func:`room_for_work`),
  which also counts what the caches hold as memory the app can free.

The next read fills them again. Only caches of saved-world reads are
cleared. The process's identity caches (the code fingerprint, the
renderer's source hash) are read once per process on purpose and are left
alone.
"""

from __future__ import annotations

import functools
import gc
import sys
import threading
import time
from typing import Any, Callable, Optional, Tuple

#: Modules whose ``functools`` caches hold fields read from a saved world.
READ_MODULES = (
    "world.hazard_maps", "world.culture_maps", "world.koppen", "world.marine",
    "world.sea_ice", "world.vegetation_types", "world.species_ranges",
    "world.lake_facts", "world.hydrology_export", "world.biodiversity",
    "world.history_ground", "world.dynamic_map_paint", "world.divisions",
    "world.goods", "world.layer_reading", "world.realm_shapes", "world.satellite",
    "world.satellite_clouds", "world.uv_exposure", "world.weather_year",
    "world.impact_history",
    # The Earth surveys and relief pictures retained while choosing and reading a region.
    "world.earth_region_names", "studio_routes.earth",
)
#: Saved-world read caches kept as dictionaries: (module, cache, the lock the
#: module takes around it, or None).
DICT_CACHES = (
    ("world.candidate_shape", "_views", "_lock"),
    ("world.climate_explain", "_MODEL_CACHE", None),
    ("world.gazetteer", "_INDEX_CACHE", "_INDEX_LOCK"),
    ("world.continent_views", "_ARRAYS", "_LOCK"),
    ("world.continent_views", "_TILES", "_LOCK"),
    ("world.continent_views", "_RANGES", "_LOCK"),
    ("world.continent_gazetteer", "_CACHE", "_LOCK"),
    ("world.continent_peoples", "_CACHE", "_LOCK"),
    ("world.continent_catalog", "_BUNDLES", "_LOCK"),
    ("world.continents", "_ANALYSES", "_ANALYSES_LOCK"),
    ("world.region_views", "_PLANS", "_LOCK"),
    ("world.region_views", "_TILES", "_LOCK"),
    ("world.region_views", "_HAZARD_CACHE", "_LOCK"),
    ("world.region_peoples", "_CACHE", "_LOCK"),
    ("world.region_peoples", "_WORLD_READS", "_LOCK"),
    ("world.region_travel", "_GROUNDS", "_LOCK"),
    ("world.region_sheet", "_KEPT", "_LOCK"),
    ("world.region_drawing", "_CACHE", None),
    ("world.map_tiles", "_SOURCES", "_LOCK"),
    ("world.symbol_placement", "_SOURCES", "_LOCK"),
    ("world.frame_weather", "_KEPT", "_LOCK"),
    ("world.frame_weather", "_GEO", "_LOCK"),
    ("world.satellite_overlays", "_KEPT", "_LOCK"),
    ("world.satellite_clouds", "_PROJECTED", "_LOCK"),
    ("world.map_clips", "_COVERAGES", "_COVERAGE_LOCK"),
    ("world.coast_lab", "_CACHE", "_CACHE_LOCK"),
    ("world.climate_zones", "_SAVED_CACHE", "_SAVED_LOCK"),
    ("world.world_facts", "_CACHE", "_CACHE_LOCK"),
    ("world.world_meaning", "_CACHE", "_CACHE_LOCK"),
    ("world.search", "_PREVIEW_CACHE", "_PREVIEW_CACHE_LOCK"),
    ("world.lithology", "_BASE_CACHE", None),
    ("world.deposits", "_MEMORY", "_LOCK"),
    ("world.geosites", "_MEMORY", "_LOCK"),
    ("world.geosites", "_GROUND_MEMORY", "_LOCK"),
    ("world.geosite_maps", "_GROUND", "_LOCK"),
    ("world.hover_reading", "_FIELDS", None),
    ("world.battle_sim", "_FIELDS", None),
    ("world.quick_look", "_BEFORE_CACHE", "_CACHE_LOCK"),
    ("world.vector_map", "_REACH_CACHE", None),
    ("world.upsample", "_COURSES", "_COURSES_LOCK"),
    ("world.downscale", "_RECENT", None),
    ("world.cell_inspector", "_IRRIGATION_SOURCES", None),
    # The newest worlds' parsed summaries, shared between requests.
    ("world.manifest", "_documents", "_documents_lock"),
)
#: Read caches a module clears itself (module, how many bytes it holds, how
#: it is cleared): drawn pictures kept beside their copy on disk, saved cells.
OBJECT_CACHES = (
    ("world.render_cache", lambda module: module.MEMORY.total_bytes,
     lambda module: module.MEMORY.clear()),
    ("world.cell_data", lambda module: module.cache_info()["bytes"],
     lambda module: module.clear_cache()),
)
#: How long a release waits for a cache another thread is using; a busy
#: cache is left for the next release rather than holding a request up.
LOCK_WAIT_S = 0.5


def _caches():
    for name, attr, lock_name in DICT_CACHES:
        module = sys.modules.get(name)
        cache = getattr(module, attr, None) if module else None
        if isinstance(cache, dict):
            yield cache, getattr(module, lock_name, None) if lock_name else None


def _held(value: Any, depth: int = 0) -> int:
    """Bytes of arrays and encoded pictures under a cached value."""
    nbytes = getattr(value, "nbytes", None)
    if isinstance(nbytes, int):
        return nbytes if getattr(value, "base", None) is None else 0
    if isinstance(value, (bytes, bytearray)):
        return len(value)
    if depth >= 4:
        return 0
    if isinstance(value, dict):
        return sum(_held(item, depth + 1) for item in value.values())
    if isinstance(value, (list, tuple)):
        return sum(_held(item, depth + 1) for item in value)
    fields = getattr(value, "__dict__", None)
    if isinstance(fields, dict) and type(value).__module__.startswith("world"):
        return _held(fields, depth + 1)
    return 0


def _objects():
    for name, size, clear in OBJECT_CACHES:
        module = sys.modules.get(name)
        if module is not None:
            yield module, size, clear


def held_bytes() -> int:
    """What the read caches hold now, in arrays and pictures.

    A reading, never a failure: a cache changing under it counts as empty.
    """
    total = sum(int(size(module) or 0) for module, size, _clear in _objects())
    for cache, _lock in _caches():
        try:
            total += sum(_held(value) for value in list(cache.values()))
        except RuntimeError:  # changed size while read
            continue
    return int(total)


def release() -> int:
    """Clear the saved-world read caches this process has loaded and hand
    the memory back to the system; how many caches were cleared.

    Safe while requests are being answered: a read that was filling a cache
    stores its answer afterwards, and the next one fills it again.
    """
    cleared = 0
    for name in READ_MODULES:
        module = sys.modules.get(name)
        for value in list(vars(module).values()) if module else ():
            if (isinstance(value, functools._lru_cache_wrapper)
                    and value.cache_info().currsize):
                value.cache_clear()
                cleared += 1
    for cache, lock in _caches():
        if not cache:
            continue
        if lock is not None and not lock.acquire(timeout=LOCK_WAIT_S):
            continue
        try:
            cache.clear()
            cleared += 1
        finally:
            if lock is not None:
                lock.release()
    for module, size, clear in _objects():
        if size(module):
            clear(module)
            cleared += 1
    # Fields held in reference cycles go now, not at the collector's leisure.
    gc.collect()
    from .allocator import trim
    trim()
    return cleared


def room_for_work() -> Tuple[int, int]:
    """``(available, total)`` bytes for deciding whether work fits now.

    Hands back what the system allocator keeps freed first (cheap, and on
    macOS gigabytes after a build), then counts the read caches and the
    buffer cache's parked blocks as memory too: the work clears both before
    it starts (world/jobs.py), so they are memory the app can free, not
    memory in use. ``(0, 0)`` when the machine cannot be read.
    """
    from .allocator import parked_bytes, release_freed_blocks
    from .plate_memory import machine_memory
    release_freed_blocks()
    available, total = machine_memory()
    if available <= 0 or total <= 0:
        return int(available), int(total)
    try:
        # The World map's tile workers too: work that wants the memory
        # winds them down before it starts (world/map_tile_pool.py).
        from .map_tile_pool import held_bytes as map_worker_bytes
        spare = held_bytes() + parked_bytes() + map_worker_bytes()
    except Exception:  # noqa: BLE001 - a reading, never a failure
        spare = 0
    return int(min(total, available + spare)), int(total)


#: What a request path holds when it reads the map an author is looking at:
#: the World, continent and region maps' tiles, their label tiles and
#: cell readings (studio_routes/).
READING_PATHS = ("-tile", "/labels", "-labels", "/cell", "-cell")


def reading(path: str) -> bool:
    """Whether a request reads an open map (:data:`READING_PATHS`)."""
    route = path.split("?", 1)[0]
    return route.startswith("/api/worlds/") and any(
        route.endswith(marker) for marker in READING_PATHS)


class IdleRelease:
    """Release the read caches once the server has been quiet a while.

    Quiet means no request that did real work (one that took at least
    ``busy_s``: a status poll does not count) and no map reading (a tile,
    a label tile or a cell reading, however fast: :data:`READING_PATHS`),
    and no job running, for ``after_s``. Released once per quiet spell; the
    next real request starts a new one. A cached tile used not to count, so
    an author panning a continent map lost its catalogue and names after
    45 s and waited 5 to 13 s for them on the next new tile.
    """

    def __init__(self, busy: Callable[[], bool], *, after_s: float = 45.0,
                 busy_s: float = 0.25, poll_s: float = 5.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.busy = busy
        self.after_s = float(after_s)
        self.busy_s = float(busy_s)
        self.poll_s = float(poll_s)
        self.clock = clock
        self.last_work = clock()
        self.released = False
        self._thread: Optional[threading.Thread] = None

    def request_done(self, seconds: float, path: Optional[str] = None) -> None:
        """Called after each request with how long it took (and its path)."""
        if seconds >= self.busy_s or (path is not None and reading(path)):
            self.work_done()

    def work_done(self) -> None:
        self.last_work = self.clock()
        self.released = False

    def check(self) -> bool:
        """Release now if the server has been quiet long enough; whether it did."""
        if self.released or self.clock() - self.last_work < self.after_s:
            return False
        try:
            if self.busy():
                self.work_done()
                return False
            release()
        except Exception:  # noqa: BLE001 - a memory courtesy, never a failure
            pass
        self.released = True
        return True

    def start(self) -> "IdleRelease":
        def watch() -> None:
            while True:
                time.sleep(self.poll_s)
                self.check()

        self._thread = threading.Thread(target=watch, name="cartovox-idle-release",
                                        daemon=True)
        self._thread.start()
        return self

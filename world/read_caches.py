"""Hand back what the server holds for reading saved worlds before a build.

Opening a Full world fills the server's read caches: the climate explainer's
model, the hazard maps, the language map, the gazetteer's index -- about
200 MB for one world on the reference machine, and their limits keep up to
four worlds' worth. A build then simulates beside them, and a rebuild makes
the ones it was opened with stale anyway. A build starting in a process that
shares memory with them clears them first; the next read fills them again.

Only caches of saved-world reads are cleared. The process's identity caches
(the code fingerprint, the renderer's source hash) are read once per process
on purpose and are left alone.
"""

from __future__ import annotations

import functools
import sys

#: Modules whose ``functools`` caches hold fields read from a saved world.
READ_MODULES = (
    "world.hazard_maps", "world.culture_maps", "world.koppen", "world.marine",
    "world.sea_ice", "world.vegetation_types", "world.species_ranges",
    "world.lake_facts", "world.hydrology_export", "world.biodiversity",
    "world.history_ground", "world.dynamic_map_paint",
)
#: Saved-world read caches kept as plain dictionaries.
DICT_CACHES = (
    ("world.climate_explain", "_MODEL_CACHE"),
    ("world.gazetteer", "_INDEX_CACHE"),
)


def release() -> int:
    """Clear the saved-world read caches this process has loaded; how many.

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
    for name, attr in DICT_CACHES:
        cache = getattr(sys.modules.get(name), attr, None)
        if cache:
            cache.clear()
            cleared += 1
    from .allocator import release_freed_blocks
    release_freed_blocks()
    return cleared

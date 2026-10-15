"""Disk-aware, memory-bounded limits for author-supplied map sources."""

from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any, Dict


MIN_SOURCE_BYTES = 24 * 1024 * 1024
MAX_SOURCE_BYTES = 256 * 1024 * 1024
FREE_DISK_SHARE = 0.005
JSON_OVERHEAD_BYTES = 2 * 1024 * 1024
#: Guide layers a map may carry (world/import_guides.py GUIDE_KINDS).
GUIDE_LAYERS = 4
#: The map files a combined picture was made from (world/import_mosaic.py)
#: travel with it, together no larger than one source.
MOSAIC_SECTIONS = 1


def import_limit(root: str | Path) -> Dict[str, Any]:
    """Return a safe source limit tied to 0.5% of currently free disk.

    The floor retains the original 24 MB capability. The 256 MB ceiling
    bounds base64 and decoded-image memory even on multi-terabyte disks.
    """
    target = Path(root)
    target.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(target)
    proportional = int(usage.free * FREE_DISK_SHARE)
    source_bytes = max(MIN_SOURCE_BYTES, min(MAX_SOURCE_BYTES, proportional))
    # One main map plus up to four guide layers (world/import_guides.py),
    # and the sections a combined map was made from, each base64 in the
    # same JSON body.
    request_bytes = (int(math.ceil(source_bytes * 4.0 / 3.0))
                     * (1 + GUIDE_LAYERS + MOSAIC_SECTIONS)
                     + JSON_OVERHEAD_BYTES)
    return {
        "schema_version": 1,
        "source_bytes": source_bytes,
        "source_mb": round(source_bytes / (1024 * 1024)),
        "json_request_bytes": request_bytes,
        "free_disk_bytes": int(usage.free),
        "free_disk_share": FREE_DISK_SHARE,
        "minimum_source_bytes": MIN_SOURCE_BYTES,
        "maximum_source_bytes": MAX_SOURCE_BYTES,
        "reason": (
            "0.5% of free disk, bounded to 24-256 MB so image decoding "
            "cannot consume unbounded memory"
        ),
    }

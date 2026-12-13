"""Disk-aware, memory-bounded limits for author-supplied map sources."""

from __future__ import annotations

import math
import io
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict


MIN_SOURCE_BYTES = 24 * 1024 * 1024
MAX_SOURCE_BYTES = 256 * 1024 * 1024
# A full saved-world bundle plus its lossless terrain grids and NPZ headers.
MAX_REBUILD_SOURCE_BYTES = 1152 * 1024 * 1024
FREE_DISK_SHARE = 0.005
JSON_OVERHEAD_BYTES = 2 * 1024 * 1024
#: Guide layers a map may carry (world/import_guides.py GUIDE_KINDS).
GUIDE_LAYERS = 6
#: The map files a combined picture was made from (world/import_mosaic.py)
#: travel with it, together no larger than one source.
MOSAIC_SECTIONS = 1
#: A tracing draft (world/tracing_drafts.py) keeps the picture being traced
#: inside it, base64, beside the trace itself: its outlines, undo steps, the
#: auto-traced mask and painted corrections, which have this much room. The
#: draft was capped at 96 MB in all while the importer took 256 MB files, so
#: tracing any map over about 70 MB could never be kept as a draft.
TRACE_BYTES = 96 * 1024 * 1024
#: The largest tracing draft: the trace, plus the largest picture the
#: importer accepts as a data URL. The portable draft file has the same cap.
TRACING_DRAFT_BYTES = (TRACE_BYTES + 4 * math.ceil(MAX_SOURCE_BYTES / 3)
                       + JSON_OVERHEAD_BYTES)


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
    rebuild_bytes = max(source_bytes, min(MAX_REBUILD_SOURCE_BYTES, proportional))
    # One main map plus up to six guide layers (world/import_guides.py),
    # and the sections a combined map was made from, each base64 in the
    # same JSON body.
    request_bytes = (int(math.ceil(rebuild_bytes * 4.0 / 3.0))
                     + int(math.ceil(source_bytes * 4.0 / 3.0))
                     * (GUIDE_LAYERS + MOSAIC_SECTIONS)
                     + JSON_OVERHEAD_BYTES)
    return {
        "schema_version": 1,
        "source_bytes": source_bytes,
        "source_mb": round(source_bytes / (1024 * 1024)),
        "rebuild_source_bytes": rebuild_bytes,
        "rebuild_source_mb": round(rebuild_bytes / (1024 * 1024)),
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


def source_limit(report, filename, data):
    """The larger allowance belongs only to a marked CartoVox rebuild map.

    Read only bounded metadata here; the normal import path validates the
    numerical grid and the complete saved-world inventory before generation.
    Images, ordinary arrays and guide layers retain their existing limits.
    """
    limit = int(report['source_bytes'])
    if len(data) <= limit or Path(str(filename)).suffix.lower() != '.npz':
        return limit
    ceiling = int(report['rebuild_source_bytes'])
    if len(data) > ceiling:
        return ceiling
    from .terrain_snapshot import MAX_METADATA, read_metadata
    import numpy as np
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            metadata = archive.getinfo('cartovox_rebuild.npy')
            if metadata.file_size > MAX_METADATA + 65536:
                return limit
        with np.load(io.BytesIO(data), allow_pickle=False) as archive:
            return ceiling if read_metadata(archive) is not None else limit
    except (ValueError, KeyError, OSError, EOFError, zipfile.BadZipFile):
        return limit

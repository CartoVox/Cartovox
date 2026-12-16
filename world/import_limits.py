"""Disk-aware, memory-bounded limits for author-supplied map sources."""

from __future__ import annotations

import math
import io
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict

from .ui_text import Joined, Text


MIN_SOURCE_BYTES = 24 * 1024 * 1024
#: Maximum single-file streamed source size (2 GiB), subject to 0.5% of free disk.
MAX_SOURCE_BYTES = 2 * 1024 * 1024 * 1024
#: Maximum legacy base64-in-JSON source size (keeps single-body JSON bounded).
MAX_LEGACY_BASE64_SOURCE_BYTES = 256 * 1024 * 1024
# A full saved-world bundle plus its lossless terrain grids and NPZ headers.
MAX_REBUILD_SOURCE_BYTES = 3 * 1024 * 1024 * 1024
FREE_DISK_SHARE = 0.005
#: Default raw binary chunk size for streamed uploads (8 MiB).
CHUNK_BYTES = 8 * 1024 * 1024
#: Maximum upload folder quota share of free disk (2%, bounded 512 MiB .. 8 GiB).
UPLOAD_QUOTA_DISK_SHARE = 0.02
MIN_UPLOAD_QUOTA_BYTES = 512 * 1024 * 1024
MAX_UPLOAD_QUOTA_BYTES = 8 * 1024 * 1024 * 1024
JSON_OVERHEAD_BYTES = 2 * 1024 * 1024
#: Guide layers a map may carry (world/import_guides.py GUIDE_KINDS).
GUIDE_LAYERS = 6
#: The map files a combined picture was made from (world/import_mosaic.py)
#: travel with it, together no larger than one source.
MOSAIC_SECTIONS = 1
#: A tracing draft (world/tracing_drafts.py) keeps the trace itself (its
#: outlines, undo steps, detection marks and painted corrections) with this
#: much room. On-device drafts reference the uploaded image by upload_id;
#: portable .cartovox-trace.json files may still bundle the image as base64.
TRACE_BYTES = 96 * 1024 * 1024
#: The largest portable tracing draft file: the trace, plus the largest
#: picture the importer accepts as a data URL.
TRACING_DRAFT_BYTES = (TRACE_BYTES + 4 * math.ceil(MAX_SOURCE_BYTES / 3)
                       + JSON_OVERHEAD_BYTES)


def import_limit(root: str | Path) -> Dict[str, Any]:
    """Return a safe source limit tied to 0.5% of currently free disk.

    The floor retains the original 24 MB capability. Streamed chunked uploads
    write straight to disk and allow up to 2 GB (3 GB for marked CartoVox
    rebuild archives) when free disk space permits.
    """
    target = Path(root)
    target.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(target)
    proportional = int(usage.free * FREE_DISK_SHARE)
    source_bytes = max(MIN_SOURCE_BYTES, min(MAX_SOURCE_BYTES, proportional))
    rebuild_bytes = max(source_bytes, min(MAX_REBUILD_SOURCE_BYTES, proportional))
    legacy_source_bytes = min(source_bytes, MAX_LEGACY_BASE64_SOURCE_BYTES)
    quota_proportional = int(usage.free * UPLOAD_QUOTA_DISK_SHARE)
    quota_bytes = max(
        min(MIN_UPLOAD_QUOTA_BYTES, max(source_bytes * 2, MIN_SOURCE_BYTES * 2)),
        min(MAX_UPLOAD_QUOTA_BYTES, max(source_bytes * 2, quota_proportional)),
    )
    env_quota = os.environ.get("CARTOVOX_UPLOAD_QUOTA_BYTES", "").strip()
    if env_quota.isdigit() and int(env_quota) > 0:
        quota_bytes = int(env_quota)
    # Legacy JSON body bound for callers that still embed base64.
    request_bytes = (int(math.ceil(rebuild_bytes * 4.0 / 3.0))
                     + int(math.ceil(legacy_source_bytes * 4.0 / 3.0))
                     * (GUIDE_LAYERS + MOSAIC_SECTIONS)
                     + JSON_OVERHEAD_BYTES)
    return {
        "schema_version": 1,
        "source_bytes": source_bytes,
        "source_mb": round(source_bytes / (1024 * 1024)),
        "rebuild_source_bytes": rebuild_bytes,
        "rebuild_source_mb": round(rebuild_bytes / (1024 * 1024)),
        "json_request_bytes": request_bytes,
        "chunk_bytes": CHUNK_BYTES,
        "upload_quota_bytes": quota_bytes,
        "free_disk_bytes": int(usage.free),
        "free_disk_share": FREE_DISK_SHARE,
        "minimum_source_bytes": MIN_SOURCE_BYTES,
        "maximum_source_bytes": MAX_SOURCE_BYTES,
        "maximum_rebuild_source_bytes": MAX_REBUILD_SOURCE_BYTES,
        "reason": (
            "0.5% of free disk, bounded to 24 MB-2 GB for streamed uploads "
            "written directly to disk"
        ),
    }


#: Said after "{name} is larger than the current {limit} MB limit." when the
#: limit came from the free space on the worlds' drive (web/import-workshop.js
#: says the same sentences).
DISK_LIMIT_ADVICE = (
    "The limit is 0.5% of the free space on the drive that holds your worlds, "
    "which has {free} GB free. To import a bigger map, free some space on that "
    "drive, or move your worlds to a larger drive with Change save folder in "
    "App settings.")
#: Said instead when the limit is the largest file CartoVox takes at all.
LARGEST_LIMIT_ADVICE = (
    "That is the largest map file CartoVox takes. Save the map at a smaller "
    "size and try again.")


def limit_advice(report: Dict[str, Any], limit_bytes: int) -> Text:
    """Why ``limit_bytes`` is the limit, and what the author can do about it."""
    ceiling = max(int(report.get("maximum_source_bytes") or MAX_SOURCE_BYTES),
                  MAX_SOURCE_BYTES)
    if limit_bytes > MAX_SOURCE_BYTES:
        ceiling = MAX_REBUILD_SOURCE_BYTES
    if int(limit_bytes) >= ceiling:
        return Text(LARGEST_LIMIT_ADVICE)
    free_gb = int(report.get("free_disk_bytes") or 0) / 1024 ** 3
    return Text(DISK_LIMIT_ADVICE, free=f"{free_gb:.1f}")


def too_large_text(name: str, limit_bytes: int, report: Dict[str, Any]) -> Joined:
    """The refusal of a file over the limit: the limit, its reason, the way on."""
    return Joined([
        Text("{name} is larger than the current {limit} MB limit.",
             name=name, limit=round(int(limit_bytes) / (1024 * 1024))),
        limit_advice(report, limit_bytes),
    ])


def source_limit(report, filename, data):
    """The larger allowance belongs only to a marked CartoVox rebuild map.

    Accepts either raw ``bytes`` or a ``Path`` on disk (reading only bounded
    ZIP/NPY metadata without loading the whole file into memory).
    """
    limit = int(report['source_bytes'])
    is_path = isinstance(data, (str, os.PathLike))
    size = os.path.getsize(data) if is_path else len(data)
    if size <= limit or Path(str(filename)).suffix.lower() != '.npz':
        return limit
    ceiling = int(report['rebuild_source_bytes'])
    if size > ceiling:
        return ceiling
    from .terrain_snapshot import MAX_METADATA, read_metadata
    import numpy as np
    try:
        zf_src = data if is_path else io.BytesIO(data)
        with zipfile.ZipFile(zf_src) as archive:
            metadata = archive.getinfo('cartovox_rebuild.npy')
            if metadata.file_size > MAX_METADATA + 65536:
                return limit
        np_src = data if is_path else io.BytesIO(data)
        with np.load(np_src, allow_pickle=False) as archive:
            return ceiling if read_metadata(archive) is not None else limit
    except (ValueError, KeyError, OSError, EOFError, zipfile.BadZipFile):
        return limit

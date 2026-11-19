"""A browser shard builds each journey world once, then copies it.

Fifty journey files build a real Sketch world before they open it (a
continent, a nation, a region, a sculpt to undo). The library is reset
before every journey and the folder goes with it, so each of those
journeys -- and each of its layouts -- built the same seed into the same
folder again: the same seconds of simulation, over and over, for a world
none of them was testing the building of.

`build_world` here is a drop-in for `generate.build_world`. The first call
with a configuration builds for real and keeps a copy of the finished
folder outside the library; later calls with the same configuration and
the same destination copy it back. A copy of a deterministic build into
the folder it was built in is the build, byte for byte, so the journey
reads what it always read. It builds for real whenever the destination
already holds something (an author's brief saved beside the world feeds
the build) or `ATLAS_E2E_PREBUILT=0`.

Journeys that test building itself (Create, the job dock, a rebuild)
build through the app and never come here.
"""
from __future__ import annotations

import atexit
import copy
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

# Imported here, not in the function, so scripts/impact_selection.py sees
# that a journey building a world exercises the whole pipeline.
import generate

#: Where the finished folders wait, one per configuration. Set by the
#: browser harness to a directory of the session's own temporary root, so
#: the copies go when pytest's temporary directories do.
CACHE: Path | None = None
#: How many builds this process ran for real and copied (for the summary).
COUNTS = {"built": 0, "copied": 0}
#: What each real build returned (its statistics), handed back to a copy.
_RESULTS: dict[str, object] = {}


def _enabled() -> bool:
    return os.environ.get("ATLAS_E2E_PREBUILT", "1") != "0"


def _cache_root() -> Path:
    global CACHE
    if CACHE is None:
        # Outside the harness (a journey module imported on its own).
        CACHE = Path(tempfile.mkdtemp(prefix="cvx-e2e-prebuilt-"))
        atexit.register(shutil.rmtree, CACHE, True)
    CACHE.mkdir(parents=True, exist_ok=True)
    return CACHE


def _key(cfg, options: dict) -> str:
    """The configuration, destination and options, as one stable digest."""
    text = repr(cfg) + "\n" + repr(sorted(options.items()))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def _empty(folder: Path) -> bool:
    return not folder.exists() or not any(folder.iterdir())


def build_world(cfg, **options):
    """`generate.build_world`, built once per configuration in this process."""
    real_build = generate.build_world

    destination = Path(cfg.out_dir)
    callbacks = any(callable(value) for value in options.values())
    if not _enabled() or callbacks or not _empty(destination):
        return real_build(cfg, **options)
    key = _key(cfg, options)
    kept = _cache_root() / key
    if key in _RESULTS and (kept / ".complete").exists():
        if destination.exists():
            destination.rmdir()
        shutil.copytree(kept / "world", destination, symlinks=True)
        COUNTS["copied"] += 1
        return copy.deepcopy(_RESULTS[key])
    result = real_build(cfg, **options)
    staging = kept.with_name(kept.name + ".partial")
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(destination, staging / "world", symlinks=True)
    (staging / ".complete").write_text("", encoding="utf-8")
    shutil.rmtree(kept, ignore_errors=True)
    staging.rename(kept)
    _RESULTS[key] = copy.deepcopy(result)
    COUNTS["built"] += 1
    return result

"""Saved geosite source reads, settlement context and cache fingerprint."""

from __future__ import annotations

import hashlib
import os
from typing import Any, Dict, List

from world.geosite_specs import FINGERPRINT_FILES, RULES_VERSION, SCHEMA_VERSION
from world.manifest import load_json


def _settlements(world_dir: str) -> List[Dict[str, Any]]:
    from .deposits import _settlements as settlements
    return settlements(world_dir)


# ---------------------------------------------------------------------------
# The world's geosites, cached
# ---------------------------------------------------------------------------

def _read_json(path: str) -> Any:
    try:
        return load_json(path)
    except (OSError, ValueError):
        return None


def fingerprint(world_dir: str) -> str:
    parts: List[str] = [f"schema={SCHEMA_VERSION}", f"rules={RULES_VERSION}"]
    for name in FINGERPRINT_FILES:
        try:
            stat = os.stat(os.path.join(world_dir, name))
        except OSError:
            parts.append(f"{name}:missing")
        else:
            parts.append(f"{name}:{stat.st_size}:{stat.st_mtime_ns}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]

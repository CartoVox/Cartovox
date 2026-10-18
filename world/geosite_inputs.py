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


def _river_cells(world_dir: str, summary: Dict[str, Any]) -> Dict[int, str]:
    """The named river (``R<n>``) each channel cell runs in, by flat index,
    from the saved reach graph (world/lake_facts.py) and the names' feature
    order; empty for a world without them."""
    from .lake_facts import saved_facts
    from .river_courses import course_number
    try:
        ranks = saved_facts(world_dir).get("river_cells") or {}
    except (OSError, ValueError, TypeError):
        return {}
    names = (summary or {}).get("names") or {}
    order = (names.get("feature_order") or {}).get("rivers")
    named = names.get("rivers") or {}
    numbers: Dict[int, str] = {}
    out: Dict[int, str] = {}
    for cell, rank in ranks.items():
        if rank not in numbers:
            number = course_number(int(rank) - 1, order)
            numbers[rank] = f"R{number}" if number is not None else ""
        river = numbers[rank]
        if river and named.get(river):
            out[int(cell)] = river
    return out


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

"""The closer maps a Library card can open, read from the world's folders.

A continent is a numbered folder that holds its record. A region is a
folder whose id the region maps already accept, holding its own record.
Trash, caches and anything else under those folders are not maps. The
card needs only a kind, an id and a name, so a large record is not loaded.
"""

from __future__ import annotations

import json
import os
import re

_NAME = re.compile(r'"name"\s*:\s*"((?:[^"\\]|\\.){1,120})"')
_REGION = re.compile(r"^r[0-9a-f]{10}$")
_READ = 4096


def listed(world_dir: str, limit: int = 6) -> list:
    """Up to ``limit`` built continent and region maps, continents first."""
    found = []
    found.extend(_continents(world_dir, limit))
    if len(found) < limit:
        found.extend(_regions(world_dir, limit - len(found)))
    return found


def _continents(world_dir: str, limit: int) -> list:
    root = os.path.join(world_dir, "continents")
    if not os.path.isdir(root):
        return []
    numbers = sorted((name for name in os.listdir(root) if name.isdigit()), key=int)
    out = []
    for name in numbers:
        record = os.path.join(root, name, "continent.json")
        if not os.path.isfile(record):
            continue
        number = int(name)
        out.append({"kind": "continent", "id": str(number),
                    "name": _title(record, f"Continent {number}")})
        if len(out) >= limit:
            break
    return out


def _regions(world_dir: str, limit: int) -> list:
    root = os.path.join(world_dir, "regions")
    if not os.path.isdir(root):
        return []
    names = sorted(name for name in os.listdir(root) if _REGION.match(name))
    out = []
    for name in names:
        record = os.path.join(root, name, "region.json")
        if not os.path.isfile(record):
            continue
        out.append({"kind": "region", "id": name, "level": "standard",
                    "name": _title(record, "Region")})
        if len(out) >= limit:
            break
    return out


def _title(path: str, fallback: str) -> str:
    """The record's name from its opening, or ``fallback`` when it has none."""
    try:
        with open(path, encoding="utf-8") as handle:
            opening = handle.read(_READ)
    except OSError:
        return fallback
    found = _NAME.search(opening)
    if not found:
        return fallback
    try:
        title = json.loads(f'"{found.group(1)}"')
    except ValueError:
        return fallback
    title = str(title).strip()
    return title[:120] if title else fallback

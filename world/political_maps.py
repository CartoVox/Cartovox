"""Read-only map layers for a world's saved first and second divisions."""
from __future__ import annotations

import colorsys
import hashlib
import os

import numpy as np

from . import divisions, provinces


def regions(world_dir: str, view_id: str, land: np.ndarray) -> dict | None:
    """Pair saved ownership indices with current names, without re-dividing.

    Raster indices refer to the geometry's row order, not the order of names
    in applied lore. Keep that pairing when an author renames a division.
    """
    if view_id not in {"states", "counties"}:
        raise ValueError("political view must be states or counties")
    geometry = provinces.read(world_dir)
    if not geometry:
        return None
    summary = provinces._read(os.path.join(world_dir, "world_summary.json"), {}) or {}
    lore = provinces._read(os.path.join(world_dir, "world_lore.json"), {}) or {}
    settings = (provinces._read(os.path.join(world_dir, "lore_overrides.json"), {}) or {}).get("provinces") or {}
    lore["provinces"] = [dict(row) for row in geometry.get("provinces") or []]
    named = provinces.apply(lore, settings, summary.get("names") or {})
    rows = geometry.get("provinces") or []
    filename, field = provinces.RASTER, "province"
    if view_id == "counties":
        deeper = divisions.read(world_dir)
        rows = next((entry.get("divisions") or [] for entry in (deeper or {}).get("levels") or []
                     if entry.get("level") == 2), [])
        named = divisions.apply(rows, settings, summary.get("names") or {}, lore)
        filename, field = divisions.RASTER, "level2"
    try:
        with np.load(os.path.join(world_dir, filename), allow_pickle=False) as archive:
            grid = np.asarray(archive[field])
    except (OSError, ValueError, KeyError):
        return None
    land = np.asarray(land, dtype=bool)
    if (not rows or grid.shape != land.shape or grid.dtype.kind not in "iu"
            or np.any(grid < -1) or np.any(grid >= len(rows))):
        return None
    grid = np.where(land, grid, -1).astype(np.int32)
    present = set(int(value) for value in np.unique(grid[land]) if value >= 0)
    if not present:
        return None
    by_id = {row["id"]: row for row in named}
    categories = [{"key": "undivided", "label": "Undivided land",
                   "color": "#707869", "value": -1}]
    for index, source in enumerate(rows):
        if index not in present:
            continue
        row = by_id[source["id"]]
        parent = row.get("parent_name") if view_id == "counties" else row.get("realm_name")
        label = str(row["name"]) + (f" · {parent}" if parent else "")
        # Stable colours follow the division's id through renames and changes
        # to other realms, instead of shifting with its place in the key.
        hue = int.from_bytes(hashlib.blake2s(str(row["id"]).encode(), digest_size=4).digest(), "big") / 2**32
        rgb = colorsys.hls_to_rgb(hue, 0.62, 0.55)
        color = "#" + "".join(f"{round(value * 255):02x}" for value in rgb)
        categories.append({"key": str(row["id"]), "label": label,
                           "color": color, "value": index})
    return {"grid": grid, "categories": categories}

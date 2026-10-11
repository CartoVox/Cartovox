"""Saved political map layers and one-time completion of missing divisions."""
from __future__ import annotations

import colorsys
import copy
import hashlib
import os
import threading
import zipfile

import numpy as np

from . import divisions, provinces

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_ATTEMPTED: dict[str, object] = {}


def ensure_saved(world_dir: str) -> None:
    """Fill missing political data once; reuse existing generated divisions.

    Initial worlds and legacy worlds without a chosen depth get two levels.
    An explicit one-level hierarchy remains an author's choice. Empty realms
    or tiny territories can legitimately have nothing to subdivide.
    """
    root = os.path.realpath(world_dir)
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(root, threading.RLock())
    with lock:
        if not all(os.path.isfile(os.path.join(root, name)) for name in
                   ("world_data.npz", "world_summary.json", "world_lore.json")):
            return
        publication = provinces._read(os.path.join(root, "publication_state.json"), {}) or {}
        if publication.get("phase") in {"preparing", "writing"}:
            return  # the active build publishes its own matching divisions
        first = provinces.read(root)
        first_saved = first is not None and os.path.isfile(os.path.join(root, provinces.RASTER))
        deeper = divisions.read(root)
        deeper_saved = deeper is not None and os.path.isfile(os.path.join(root, divisions.RASTER))
        if first_saved and deeper_saved:
            return
        from .freshness import input_stamp
        watched = ("world_data.npz", "world_summary.json", "world_lore.json", "lore_overrides.json",
                   provinces.FILE, provinces.RASTER, divisions.FILE, divisions.RASTER)
        stamp = input_stamp(root, watched)
        if _ATTEMPTED.get(root) == stamp:
            return
        from .lore_override import get_lore_overrides
        settings = get_lore_overrides(root)["provinces"]
        if first_saved and (divisions.deepest(settings) <= 1 or not first.get("provinces")):
            _ATTEMPTED[root] = stamp
            return
        lore = provinces._read(os.path.join(root, "world_lore.json"), None)
        summary = provinces._read(os.path.join(root, "world_summary.json"), None)
        if not isinstance(lore, dict) or not isinstance(summary, dict):
            return  # never replace an unreadable saved document with defaults
        try:
            with np.load(os.path.join(root, "world_data.npz"), allow_pickle=False) as data:
                if not {"realm", "elevation"}.issubset(data.files):
                    return
                if data["realm"].ndim != 2 or data["realm"].shape != data["elevation"].shape:
                    return
                if not np.any(data["realm"] >= 0):
                    _ATTEMPTED[root] = stamp
                    return
        except (EOFError, OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile):
            return
        if not first_saved:
            first = provinces.geometry_for(root, lore, settings)
        if not first:
            _ATTEMPTED[root] = input_stamp(root, watched)
            return
        if not deeper_saved or not first_saved:
            divisions.geometry_for(root, settings, first)
        # Add the generated provinces to applied lore without starting again
        # from the immutable lore baseline. Existing names and prose survive.
        if not first_saved or (not lore.get("provinces") and first.get("provinces")):
            from .manifest import atomic_write_json
            lore["provinces"] = copy.deepcopy(first.get("provinces") or [])
            provinces.apply(lore, settings, summary.get("names") or {})
            atomic_write_json(os.path.join(root, "world_lore.json"), lore)
            if isinstance(summary.get("lore"), dict):
                summary["lore"]["provinces"] = copy.deepcopy(lore["provinces"])
                atomic_write_json(os.path.join(root, "world_summary.json"), summary)
        # Saved readers and exported political pages use these same divisions.
        from .codex import build_codex_vault
        from .handbook import build_handbooks
        build_codex_vault(root, lore, summary)
        build_handbooks(root, lore, summary)
        _ATTEMPTED[root] = input_stamp(root, watched)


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

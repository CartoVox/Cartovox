"""Saved closer-map sheets used by illustrated authoring tools."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .manifest import read_json
from .ui_text import Joined, Text


def subject(key: str) -> dict:
    match = re.fullmatch(r"continent:(\d{1,6})", key)
    if match:
        return {"kind": "continent", "number": int(match[1])}
    match = re.fullmatch(r"region:(r[0-9a-f]{10,40}):(standard|high|ultra)", key)
    if match:
        return {"kind": "region", "id": match[1], "level": match[2]}
    raise ValueError(Text("Map not found"))


def saved(world_dir: str) -> list:
    """Read built record headers without analysing the world or planning new tiles."""
    root = Path(world_dir).resolve()
    out = []
    for pattern in ("continents/*/continent.json", "regions/*/*/build.json"):
        for path in sorted(root.glob(pattern)):
            if not path.resolve().is_relative_to(root):
                continue
            parts = path.relative_to(root).parts
            key = (f"continent:{parts[1]}" if parts[0] == "continents" else
                   f"region:{parts[1]}:{parts[2]}")
            try:
                spec = subject(key)
            except ValueError:
                continue
            record = read_json(str(path), {}) or {}
            if record.get("status") not in ("generated", "partial"):
                continue
            if spec["kind"] == "continent":
                title = Text("Continent {number}", number=spec["number"])
            else:
                meta = read_json(str(path.parents[1] / "region.json"), {}) or {}
                title = Joined([meta.get("name") or parts[1], Text(parts[2].title())], " · ")
            out.append({"key": key, "title": title, "stamp": path.stat().st_mtime_ns // 1_000_000})
    return out


def open_sheet(world_dir: str, key: str):
    from .large_maps import subject_for
    return subject_for(world_dir, subject(key))


def pixels(sheet, shape, long_side=720):
    """Parent cell of each sheet pixel, plus the valid projection/edge mask."""
    frame = sheet.frame
    scale = long_side / max(frame.w, frame.h)
    width, height = max(1, round(frame.w * scale)), max(1, round(frame.h * scale))
    x = frame.x_min_km + (np.arange(width) + 0.5) * frame.cell_km * frame.w / width
    y = frame.y_max_km - (np.arange(height) + 0.5) * frame.cell_km * frame.h / height
    x, y = np.meshgrid(x, y)
    lat, lon = frame.inverse_km(x, y)
    valid = np.isfinite(lat) & np.isfinite(lon) & (np.abs(lat) <= 90)
    if getattr(frame, "sheet", None) and not frame.sheet.wraps:
        valid &= np.abs(lon) <= 180
        lon = np.clip(lon, -180, np.nextafter(180.0, 0))
    if getattr(sheet, "disc", None):
        from .disc_worlds import outside
        valid &= ~outside(x, y, sheet.disc)
    rows, cols = shape
    row = np.floor((90 - np.where(valid, lat, 0)) * rows / 180).astype(int).clip(0, rows - 1)
    col = np.floor((np.where(valid, lon, 0) + 180) * cols / 360).astype(int)
    if getattr(frame, "sheet", None) and not frame.sheet.wraps:
        col = col.clip(0, cols - 1)
    return row, col % cols, valid


def relief(world_dir: str, key: str):
    from PIL import Image
    from .continent_projections import _frame_picture
    picture, _ = _frame_picture(open_sheet(world_dir, key), "relief", None, 960)
    return Image.fromarray(picture)

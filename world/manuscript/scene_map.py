"""A map crop centred on a scene's place, saved as a figure the chapter can embed."""

from __future__ import annotations

import math
import os
import re
import unicodedata
import zlib
from typing import Any, Dict

from .. import gazetteer as gz
from .base import ManuscriptError
from .storage import _inside

FIGURES_DIR = os.path.join("renders", "manuscript", "figures")
SHEETS = ("01_relief.png", "00_relief.png", "02_biomes.png")
MIN_KM, MAX_KM, DEFAULT_KM = 50, 4000, 400


def figure_slug(name: Any, fallback: str) -> str:
    """A name as part of a figure's file name, which keeps to plain letters.
    A name with letters it cannot hold carries a mark of its own, so two
    chapters or places in Cyrillic never share one picture."""
    text = unicodedata.normalize("NFC", str(name or ""))
    slug = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower() or fallback
    if re.search(r"[^\W_a-zA-Z0-9]", text):
        slug += f"-{zlib.crc32(text.encode('utf-8')):08x}"
    return slug


def scene_map(world_dir: str, location: Any, km: Any = DEFAULT_KM, sheet: Any = "", *,
              file_name: str = "") -> Dict[str, Any]:
    """Crop the world's relief sheet around a gazetteer entry.

    ``file_name`` draws it again into a file it was saved under before
    (world/manuscript/figure_refresh.py), so a place renamed since keeps
    the path its chapters embed."""
    from PIL import Image, ImageDraw
    entry_id = str(location or "").strip()
    index = gz.build_gazetteer_index(world_dir)
    entry = next((row for row in index["entries"] if row["id"] == entry_id), None)
    if entry is None:
        raise KeyError(f"No place {entry_id!r} in this world")
    if entry.get("lat") is None or entry.get("lon") is None:
        raise ManuscriptError(f"{entry['name']} has no position on the map")
    try:
        span = float(km or DEFAULT_KM)
    except (TypeError, ValueError) as exc:
        raise ManuscriptError("The map size must be a number of kilometres") from exc
    span = max(MIN_KM, min(MAX_KM, span))
    root = os.path.realpath(world_dir)
    name = str(sheet or "").strip()
    candidates = [name] if re.fullmatch(r"[0-9]{2}_[a-z0-9_]+\.png", name) else list(SHEETS)
    from ..data_sheets import ensure
    ensure(root, candidates[0])
    source = next((os.path.join(root, c) for c in candidates if os.path.isfile(os.path.join(root, c))), None)
    if source is None:
        raise ManuscriptError("This world has no relief sheet to crop")
    world = gz._World(world_dir)
    radius = world.radius_km
    lat, lon = float(entry["lat"]), float(entry["lon"])
    with Image.open(source) as image:
        image = image.convert("RGB")
        width, height = image.size
        deg_lat = span / (2.0 * math.pi * radius / 360.0)
        deg_lon = deg_lat / max(0.2, math.cos(math.radians(lat)))
        x0 = (lon - deg_lon / 2.0 + 180.0) / 360.0 * width
        x1 = (lon + deg_lon / 2.0 + 180.0) / 360.0 * width
        y0 = (90.0 - (lat + deg_lat / 2.0)) / 180.0 * height
        y1 = (90.0 - (lat - deg_lat / 2.0)) / 180.0 * height
        # A small span on a coarse sheet still crops at least 16 pixels; the
        # crop is scaled up afterwards, so the place stays in the middle.
        half_w = max(8.0, (x1 - x0) / 2.0)
        half_h = max(8.0, (y1 - y0) / 2.0)
        cx0, cy0 = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        box = (int(max(0, cx0 - half_w)), int(max(0, cy0 - half_h)),
               int(min(width, cx0 + half_w)), int(min(height, cy0 + half_h)))
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            raise ManuscriptError("The map crop is too small at this sheet's resolution")
        crop = image.crop(box)
        scale = max(1, int(round(900 / max(crop.size))))
        if scale > 1:
            crop = crop.resize((crop.size[0] * scale, crop.size[1] * scale), Image.NEAREST)
        draw = ImageDraw.Draw(crop)
        cx = ((lon + 180.0) / 360.0 * width - box[0]) * scale
        cy = ((90.0 - lat) / 180.0 * height - box[1]) * scale
        r = max(4, min(crop.size) // 40)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 255, 255), width=3)
        draw.ellipse((cx - r + 2, cy - r + 2, cx + r - 2, cy + r - 2), outline=(20, 20, 20), width=1)
        folder = os.path.join(root, FIGURES_DIR)
        os.makedirs(folder, exist_ok=True)
        slug = figure_slug(entry["name"], "place")
        file_name = file_name or f"{slug}-{int(span)}km.png"
        target = os.path.realpath(os.path.join(folder, file_name))
        if not _inside(root, target):
            raise ManuscriptError("Figure path is outside the world")
        crop.save(target)
        size = list(crop.size)
    path = f"{FIGURES_DIR.replace(os.sep, '/')}/{file_name}"
    from .figure_refresh import remember
    remember(world_dir, path, {"kind": "scene", "location": entry["id"], "km": int(span), "sheet": name})
    return {"path": path, "caption": f"{entry['name']} and {int(span)} km around it",
            "entry": {"id": entry["id"], "name": entry["name"]}, "km": int(span), "size": size}

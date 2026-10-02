"""Greyscale pictures of a saved world: its heightmap, and any map in grey.

The heightmap is the saved elevation, sea floor and land alike, as a 16-bit
(or 8-bit) greyscale PNG on the simulation's own grid, equirectangular. The
lowest point is black and the highest white, linearly; the metres each grey
step stands for, the height of black and the grey of sea level are written
into the PNG's text chunks, so a terrain tool can read the scale back.
"""
from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Dict

import numpy as np
from PIL import Image, PngImagePlugin

BITS = (16, 8)
DEFAULT_BITS = 16


def heightmap_levels(elevation: np.ndarray, bits: int = DEFAULT_BITS):
    """Grey levels for an elevation grid, and the scale that reads them back.

    ``metres = low_m + level * metres_per_step``.
    """
    if bits not in BITS:
        raise ValueError("A heightmap is 16-bit or 8-bit.")
    elevation = np.asarray(elevation, dtype=np.float64)
    finite = np.isfinite(elevation)
    if not finite.any():
        raise ValueError("This world has no saved elevation.")
    low = float(elevation[finite].min())
    high = float(elevation[finite].max())
    top = (1 << bits) - 1
    step = (high - low) / top if high > low else 1.0
    filled = np.where(finite, elevation, low)
    levels = np.clip(np.rint((filled - low) / step), 0, top)
    levels = levels.astype(np.uint16 if bits == 16 else np.uint8)
    sea = int(np.clip(round((0.0 - low) / step), 0, top))
    scale = {
        "bits": int(bits), "low_m": low, "high_m": high,
        "metres_per_step": float(step), "sea_level_grey": sea,
        "width": int(elevation.shape[1]), "height": int(elevation.shape[0]),
        "projection": "equirectangular",
        "read_back": "metres = low_m + grey * metres_per_step",
    }
    return levels, scale


def heightmap_png(levels: np.ndarray, scale: Dict[str, Any]) -> Image.Image:
    """uint16 levels open as Pillow's I;16 (a 16-bit grey PNG), uint8 as L."""
    dtype = np.uint16 if scale["bits"] == 16 else np.uint8
    return Image.fromarray(np.ascontiguousarray(levels, dtype=dtype))


def heightmap_pnginfo(scale: Dict[str, Any], world_name: str = "") -> PngImagePlugin.PngInfo:
    info = PngImagePlugin.PngInfo()
    title = f"{world_name} heightmap".strip()
    info.add_text("Title", title or "Heightmap")
    info.add_text("Description", (
        f"Elevation, {scale['low_m']:.0f} m (black) to {scale['high_m']:.0f} m (white), "
        f"{scale['metres_per_step']:.4g} m per grey step; sea level is grey "
        f"{scale['sea_level_grey']}. Equirectangular, {scale['width']} x {scale['height']}."))
    info.add_text("Software", "CartoVox")
    info.add_text("cartovox:heightmap", json.dumps(scale, sort_keys=True))
    return info


def _world_name(world_dir: str) -> str:
    try:
        with open(os.path.join(world_dir, "world_summary.json"), encoding="utf-8") as stream:
            names = (json.load(stream).get("names") or {})
        return str(names.get("world") or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""


def export_heightmap(world_dir: str, bits: Any = DEFAULT_BITS) -> Dict[str, Any]:
    """Write ``exports/heightmap_<bits>bit.png`` and say what it holds."""
    try:
        bits = int(bits)
    except (TypeError, ValueError):
        raise ValueError("A heightmap is 16-bit or 8-bit.") from None
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved terrain to export.")
    with np.load(data_path, allow_pickle=False) as data:
        elevation = np.asarray(data["elevation"])
    levels, scale = heightmap_levels(elevation, bits)
    image = heightmap_png(levels, scale)
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory, f"heightmap_{bits}bit.png")
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    os.close(handle)
    try:
        image.save(temporary, format="PNG", pnginfo=heightmap_pnginfo(scale, _world_name(world_dir)))
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"path": target, "scale": scale, "bytes": os.path.getsize(target)}


def greyscale_copy(source_path: str, target_path: str) -> str:
    """The picture as plain luminance (ITU-R 601 luma), alpha and text kept."""
    with Image.open(source_path) as image:
        image.load()
        text = dict(getattr(image, "text", {}) or {})
        has_alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
        grey = image.convert("LA" if has_alpha else "L")
    info = PngImagePlugin.PngInfo()
    for key, value in text.items():
        info.add_text(str(key), str(value))
    info.add_text("Tone", "Greyscale (luminance)")
    os.makedirs(os.path.dirname(os.path.abspath(target_path)), exist_ok=True)
    grey.save(target_path, format="PNG", pnginfo=info)
    return target_path

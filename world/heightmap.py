"""Greyscale pictures of a saved world: its heightmap, and any map in grey.

The heightmap is the saved elevation, sea floor and land alike, as a 16-bit
(or 8-bit) greyscale PNG on the simulation's own grid, equirectangular. The
lowest point is black and the highest white, linearly; the metres each grey
step stands for, the height of black and the grey of sea level are written
into the PNG's text chunks, so a terrain tool can read the scale back. The
world's lakes and their levels are there too (world/held_lakes.py), for
CartoVox to hold when the picture is imported again.

Over an ice sheet it is the top of the ice (``world.ice_sheets``), the ground
as it is seen; ``ground="bed"`` asks for the rock under the ice instead.
"""
from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Dict

import numpy as np
from PIL import Image, PngImagePlugin
from . import held_lakes
from .windows_safe import replace_file

BITS = (16, 8)
DEFAULT_BITS = 16
#: What the heights are of: the ice sheets' surface, or the ground under them.
GROUNDS = ("surface", "bed")
DEFAULT_GROUND = "surface"


#: The projections a heightmap may be drawn in, as its PNG text names them:
#: a world's sheet, or a region map's own plane (world/region_views.py).
PROJECTION_NAMES = {"equirectangular": "Equirectangular", "laea": "Lambert azimuthal equal-area",
                    "flat_sheet": "A flat world's sheet, no projection",
                    "disc_plane": "A disc on its own plane, its hub in the middle",
                    "ring_sheet": "Unrolled ring floor", "torus_sheet": "Unrolled torus surface"}


def heightmap_levels(elevation: np.ndarray, bits: int = DEFAULT_BITS, span=None):
    """Grey levels for an elevation grid, and the scale that reads them back.

    ``metres = low_m + level * metres_per_step``. ``span`` is the black and
    the white in metres, for grids that share one scale; else the grid's own
    lowest and highest.
    """
    if bits not in BITS:
        raise ValueError("A heightmap is 16-bit or 8-bit.")
    elevation = np.asarray(elevation, dtype=np.float64)
    finite = np.isfinite(elevation)
    if not finite.any():
        raise ValueError("This world has no saved elevation.")
    low, high = ((float(elevation[finite].min()), float(elevation[finite].max()))
                 if span is None else (float(span[0]), float(span[1])))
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


def _disc_words(scale: Dict[str, Any]) -> str:
    if scale.get("projection") != "disc_plane":
        return ""
    sides = (" The front is the left half and the back the right half."
             if scale.get("faces") == 2 else "")
    return (f" The disc is {scale['diameter_km']:g} km across.{sides} "
            "Past the rim there is no ground: it is the lowest grey.")


def heightmap_pnginfo(scale: Dict[str, Any], world_name: str = "",
                      lakes: str = "") -> PngImagePlugin.PngInfo:
    """The PNG's text: what the greys mean, and the world's ``lakes``
    (world/held_lakes.py ``encode``) for an import to hold."""
    info = PngImagePlugin.PngInfo()
    title = f"{world_name} heightmap".strip()
    info.add_text("Title", title or "Heightmap")
    what = {"surface": "Elevation, ice sheets at their surface",
            "bed": "Elevation of the ground under the ice sheets"}.get(scale.get("ground"), "Elevation")
    info.add_text("Description", (
        f"{what}, {scale['low_m']:z.0f} m (black) to {scale['high_m']:z.0f} m (white), "
        f"{scale['metres_per_step']:.4g} m per grey step; sea level is grey "
        f"{scale['sea_level_grey']}. {PROJECTION_NAMES.get(scale.get('projection'), 'Equirectangular')}, "
        f"{scale['width']} x {scale['height']}"
        + (f", {scale['width_km']:g} x {scale['height_km']:g} km." if scale.get("width_km") else ".")
        + _disc_words(scale)))
    info.add_text("Software", "CartoVox")
    info.add_text("cartovox:heightmap", json.dumps(scale, sort_keys=True))
    if lakes:
        info.add_text(held_lakes.KEY, lakes)
    return info


def _world_name(world_dir: str) -> str:
    try:
        with open(os.path.join(world_dir, "world_summary.json"), encoding="utf-8") as stream:
            names = (json.load(stream).get("names") or {})
        return str(names.get("world") or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""


#: A heightmap has no side longer than this, in cells.
MAX_CELLS = 8192


def _disc_heightmap(world_dir: str, disc: Dict[str, Any], bits: int):
    """A disc world's levels and scale: the disc's own ground, never the
    globe it was simulated on (world/disc_worlds.py ``ground_heights``)."""
    from .disc_worlds import ground_heights
    elevation, facts = ground_heights(world_dir, disc, MAX_CELLS)
    levels, scale = heightmap_levels(elevation, bits)
    scale.update(facts)
    return levels, scale


def _saved_heightmap(world_dir: str, data_path: str, bits: int, ground: str):
    """A globe's or a sheet's levels and scale, from its saved elevation."""
    with np.load(data_path, allow_pickle=False) as data:
        elevation = np.asarray(data["elevation"])
        thickness = (np.asarray(data["ice_thickness_m"], dtype=float)
                     if "ice_thickness_m" in data.files else None)
        land = (np.asarray(data["land"], dtype=bool) if "land" in data.files
                else elevation > 0.0)
    if thickness is not None and not np.any(thickness > 0.0):
        thickness = None
    if ground == "surface" and thickness is not None:
        from .ice_sheets import ice_surface
        elevation = ice_surface(elevation, land, thickness)
    elif thickness is not None:
        # The rock under a sheet, pressed down by its weight.
        from .ice_sheets import ground_under_ice
        elevation = ground_under_ice(elevation, land, thickness)[0]
    levels, scale = heightmap_levels(elevation, bits)
    if thickness is not None:
        # Said only where there is an ice sheet to tell apart, so the
        # heightmap of a world without one reads as it always did.
        scale["ground"] = ground
    from .planar_grid import sheet_of
    sheet = sheet_of(world_dir)
    if sheet is not None:
        # A plane has kilometres, not longitude and latitude.
        scale["projection"] = ("torus_sheet" if sheet.torus else "ring_sheet" if sheet.wraps else "flat_sheet")
        scale["width_km"], scale["height_km"] = float(sheet.width_km), float(sheet.height_km)
    return levels, scale


def export_heightmap(world_dir: str, bits: Any = DEFAULT_BITS,
                     ground: Any = DEFAULT_GROUND) -> Dict[str, Any]:
    """Write ``exports/heightmap_<bits>bit.png`` (``..._bed.png`` for the
    ground under the ice) and say what it holds."""
    try:
        bits = int(bits)
    except (TypeError, ValueError):
        raise ValueError("A heightmap is 16-bit or 8-bit.") from None
    ground = str(ground or DEFAULT_GROUND)
    if ground not in GROUNDS:
        raise ValueError("A heightmap is of the ice surface or of the ground under the ice.")
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved terrain to export.")
    from .disc_worlds import disc_of
    disc = disc_of(world_dir)
    levels, scale = (_saved_heightmap(world_dir, data_path, bits, ground) if disc is None
                     else _disc_heightmap(world_dir, disc, bits))
    if disc is None:
        with np.load(data_path, allow_pickle=False) as data:
            water, fresh = held_lakes.saved_levels(data), held_lakes.saved_fresh(data)
    else:
        from .disc_worlds import ground_lakes
        water, fresh = ground_lakes(world_dir, disc, MAX_CELLS)
    lakes = held_lakes.encode(water, fresh) if water is not None else ""
    image = heightmap_png(levels, scale)
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    suffix = "_bed" if ground == "bed" else ""
    target = os.path.join(directory, f"heightmap_{bits}bit{suffix}.png")
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    os.close(handle)
    try:
        image.save(temporary, format="PNG", pnginfo=heightmap_pnginfo(scale, _world_name(world_dir), lakes))
        replace_file(temporary, target)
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

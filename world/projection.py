"""Map-projection exports for finished global rasters.

The simulation grid and canonical products remain equirectangular because that
representation preserves every model cell and wraps cleanly.  Exports can be
reprojected for readers and downstream tools without changing the simulation.
"""

from __future__ import annotations

import json
import math
import os
from types import SimpleNamespace
from typing import Dict, Iterable, Optional

import numpy as np
from PIL import Image


WEB_MERCATOR_MAX_LAT = math.degrees(math.atan(math.sinh(math.pi)))


def render_saved_precipitation(world_dir: str) -> str:
    """Build the current rainfall sheet from an existing world's saved fields."""
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(
            "world_data.npz is required to rebuild the rainfall map")

    from .render import render_precipitation_products
    from .sphere import Grid

    saved_config = {}
    config_path = os.path.join(world_dir, "world_config.json")
    if os.path.isfile(config_path):
        with open(config_path, "r", encoding="utf-8") as handle:
            saved_config = json.load(handle)
        if not isinstance(saved_config, dict):
            saved_config = {}

    with np.load(data_path, allow_pickle=False) as data:
        if not {"elevation", "land", "precip_annual"}.issubset(data.files):
            raise ValueError("saved world is missing rainfall fields")
        height, width = data["elevation"].shape
        land = np.asarray(data["land"], dtype=bool)
        rainfall = np.asarray(data["precip_annual"], dtype=float)
        if land.shape != (height, width) or rainfall.shape != (height, width):
            raise ValueError("saved rainfall fields do not match the world grid")

    grid = Grid(width, height, float(saved_config.get("radius_km", 6371.0)))
    return render_precipitation_products(grid, land, rainfall, world_dir)


def render_saved_projection_source(world_dir: str, source_key: str) -> str:
    """Rebuild a clean relief or biome sheet for a legacy saved world.

    Older worlds only stored the presentation raster, whose caption occupies
    the north-polar rows. Reprojecting that file would stretch the title across
    the Mercator cap. The saved numerical fields are authoritative, so this
    reconstructs the same uncaptioned map used by new generations.
    """
    if source_key not in {"relief", "biomes"}:
        raise ValueError(f"unsupported projection source: {source_key}")

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(
            "world_data.npz is required to rebuild a clean projection source")

    from .config import CONFIG, apply_dict_overrides
    from .render import render_biomes, render_relief
    from .sphere import Grid

    config_path = os.path.join(world_dir, "world_config.json")
    saved_config = {}
    if os.path.isfile(config_path):
        with open(config_path, encoding="utf-8") as handle:
            saved_config = json.load(handle)
    cfg = apply_dict_overrides(CONFIG, saved_config or {})
    summary = {}
    summary_path = os.path.join(world_dir, "world_summary.json")
    if os.path.isfile(summary_path):
        with open(summary_path, encoding="utf-8") as handle:
            summary = json.load(handle) or {}

    with np.load(data_path) as data:
        elevation = np.asarray(data["elevation"], dtype=float)
        land = np.asarray(data["land"], dtype=bool)
        hydro = SimpleNamespace(
            drainage_km2=np.asarray(data["drainage_km2"], dtype=float),
            is_river=np.asarray(data["is_river"], dtype=bool),
            lake=np.asarray(data["lake"], dtype=bool),
            salt_pan=np.asarray(data["salt_pan"], dtype=bool),
            lake_id=(np.asarray(data["lake_id"], dtype=np.int32)
                     if "lake_id" in data.files else None),
            lake_regime_id=(np.asarray(data["lake_regime_id"], dtype=np.int8)
                            if "lake_regime_id" in data.files else None),
            lake_depth_m=(np.asarray(data["lake_depth_m"], dtype=float)
                          if "lake_depth_m" in data.files else None),
            lake_outlet=(np.asarray(data["lake_outlet"], dtype=bool)
                         if "lake_outlet" in data.files else None),
            lake_nodes=list((summary.get("standing_water") or {}).get(
                "nodes") or []),
            names=summary.get("names") or {},
            land=land,
        )
        biome_id = (np.asarray(data["biome_id"], dtype=np.int64)
                    if source_key == "biomes" else None)
        canopy = (np.asarray(data["canopy"], dtype=float)
                  if source_key == "biomes" else None)

    grid = Grid(elevation.shape[1], elevation.shape[0],
                float(saved_config.get("radius_km", cfg.radius_km)))
    source_dir = os.path.join(world_dir, "projection_sources")
    os.makedirs(source_dir, exist_ok=True)
    filename = "01_relief.png" if source_key == "relief" else "02_biomes.png"
    output_path = os.path.join(source_dir, filename)
    if source_key == "relief":
        render_relief(grid, cfg, elevation, land, hydro, output_path,
                      names=hydro.names)
    else:
        render_biomes(
            grid, cfg, elevation, land, hydro, biome_id, canopy, output_path)
    return output_path


def mercator_y(latitude_deg: np.ndarray | float) -> np.ndarray:
    """Return spherical Mercator Y in radians for latitude in degrees."""
    lat = np.asarray(latitude_deg, dtype=np.float64)
    lat = np.clip(lat, -WEB_MERCATOR_MAX_LAT, WEB_MERCATOR_MAX_LAT)
    rad = np.deg2rad(lat)
    return np.log(np.tan(np.pi / 4.0 + rad / 2.0))


def inverse_mercator_latitude(y: np.ndarray | float) -> np.ndarray:
    """Return latitude in degrees for spherical Mercator Y in radians."""
    return np.rad2deg(np.arctan(np.sinh(np.asarray(y, dtype=np.float64))))


def reproject_equirectangular_image(
    image: Image.Image,
    *,
    width: Optional[int] = None,
    max_latitude: float = WEB_MERCATOR_MAX_LAT,
) -> Image.Image:
    """Reproject a north-up 2:1 global raster to spherical Mercator.

    The longitude axis is unchanged.  Latitude is sampled at output pixel
    centres through the inverse Mercator transform.  The default latitude cap
    is the standard Web Mercator limit, producing a square whole-world image.
    Pixels poleward of the cap are intentionally omitted because Mercator sends
    the poles to infinity.
    """
    src = image
    if src.width < 2 or src.height < 2:
        raise ValueError("source image must be at least 2 by 2 pixels")
    max_latitude = float(max_latitude)
    if not 1.0 <= max_latitude <= WEB_MERCATOR_MAX_LAT:
        raise ValueError(
            f"max_latitude must be between 1 and {WEB_MERCATOR_MAX_LAT:.6f} degrees")

    out_width = int(width or src.width)
    if out_width < 2:
        raise ValueError("output width must be at least 2 pixels")
    if src.width != out_width:
        src = src.resize((out_width, src.height), Image.Resampling.LANCZOS)

    ymax = float(mercator_y(max_latitude))
    out_height = max(2, int(round(out_width * ymax / math.pi)))
    row_y = ymax - (np.arange(out_height, dtype=np.float64) + 0.5) \
        * (2.0 * ymax / out_height)
    lat = inverse_mercator_latitude(row_y)

    # Equirectangular source rows are pixel-centred from +90 to -90 degrees.
    source_y = ((90.0 - lat) / 180.0) * src.height - 0.5
    y0 = np.floor(source_y).astype(np.int64)
    blend = source_y - y0
    y0 = np.clip(y0, 0, src.height - 1)
    y1 = np.clip(y0 + 1, 0, src.height - 1)

    arr = np.asarray(src)
    work = arr.astype(np.float32)
    if work.ndim == 2:
        out = work[y0] * (1.0 - blend[:, None]) + work[y1] * blend[:, None]
    else:
        alpha = blend[:, None, None]
        out = work[y0] * (1.0 - alpha) + work[y1] * alpha
    out = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    return Image.fromarray(out, mode=src.mode)


def export_mercator_image(
    source_path: str,
    output_path: str,
    *,
    width: Optional[int] = None,
    max_latitude: float = WEB_MERCATOR_MAX_LAT,
) -> Dict[str, object]:
    """Reproject one raster and return serialisable export metadata."""
    with Image.open(source_path) as source:
        projected = reproject_equirectangular_image(
            source, width=width, max_latitude=max_latitude)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        projected.save(output_path)
        return {
            "projection": "Web Mercator (spherical)",
            "source": os.path.basename(source_path),
            "file": output_path,
            "width": projected.width,
            "height": projected.height,
            "latitude_limit_deg": round(float(max_latitude), 6),
        }


def export_mercator_bundle(
    out_dir: str,
    *,
    filenames: Optional[Iterable[str]] = None,
) -> Dict[str, object]:
    """Write Mercator versions of the global author-facing raster products."""
    products = list(filenames or ("01_relief.png", "02_biomes.png"))

    target_dir = os.path.join(out_dir, "projections", "mercator")
    os.makedirs(target_dir, exist_ok=True)
    # This directory is a derived bundle. Remove only prior files produced by
    # this exporter so changing the product set cannot leave stale maps behind.
    for name in os.listdir(target_dir):
        if name.endswith("_mercator.png"):
            os.remove(os.path.join(target_dir, name))
    exported = []
    for relative in products:
        clean_source = os.path.join(out_dir, "projection_sources", relative)
        source = clean_source if os.path.isfile(clean_source) else os.path.join(out_dir, relative)
        if not os.path.isfile(source):
            continue
        stem = os.path.splitext(os.path.basename(relative))[0]
        target = os.path.join(target_dir, f"{stem}_mercator.png")
        metadata = export_mercator_image(source, target)
        metadata["file"] = os.path.relpath(target, out_dir)
        exported.append(metadata)
    return {
        "projection": "Web Mercator (spherical)",
        "latitude_limit_deg": round(WEB_MERCATOR_MAX_LAT, 6),
        "products": exported,
    }

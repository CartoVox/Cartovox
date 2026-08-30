"""Heightfield foundations for author-supplied worlds.

An import replaces generated relief and coastlines, then the normal climate,
hydrology, biome, settlement, naming, and lore pipeline runs on top.  Plates
remain available as a diagnostic overlay, but the provenance report explicitly
does not claim that they caused imported mountains or trenches.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
import shutil
from typing import Any

import numpy as np
from PIL import Image

from .manifest import atomic_write_json


@dataclass
class TerrainImport:
    elevation: np.ndarray
    land: np.ndarray
    report: dict[str, Any]
    local_source: str


def _resolve_source(cfg) -> str:
    path = os.path.expanduser(str(cfg.terrain_heightmap_path or "").strip())
    if not path:
        raise ValueError("terrain_heightmap_path is empty")
    if not os.path.isabs(path):
        in_world = os.path.join(cfg.out_dir, path)
        path = in_world if os.path.isfile(in_world) else os.path.abspath(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Heightfield not found: {path}")
    return os.path.realpath(path)


def _resize_float(field: np.ndarray, width: int, height: int) -> np.ndarray:
    if field.shape == (height, width):
        return np.asarray(field, dtype=np.float32)
    image = Image.fromarray(np.asarray(field, dtype=np.float32), mode="F")
    image = image.resize((width, height), Image.Resampling.BILINEAR)
    return np.asarray(image, dtype=np.float32)


def import_heightfield(cfg, grid, reference_elevation=None) -> TerrainImport:
    """Load, map, archive, and describe an author-supplied heightfield."""
    source = _resolve_source(cfg)
    extension = os.path.splitext(source)[1].lower()
    source_kind = "elevation-metres" if extension == ".npy" else "image-luminance"

    if extension == ".npy":
        raw = np.load(source, allow_pickle=False)
        if raw.ndim != 2 or not np.isfinite(raw).all():
            raise ValueError("A .npy heightfield must be a finite two-dimensional array")
        source_shape = tuple(int(v) for v in raw.shape)
        elevation = _resize_float(raw, grid.w, grid.h)
        land = elevation > float(cfg.sea_level_m)
        mapping = {
            "kind": "metres relative to configured sea level",
            "sea_level_m": float(cfg.sea_level_m),
        }
    else:
        try:
            with Image.open(source) as image:
                source_shape = (int(image.height), int(image.width))
                rgb_image = image.convert("RGB").resize(
                    (grid.w, grid.h), Image.Resampling.BILINEAR)
                rgb = np.asarray(rgb_image, dtype=np.float32) / 255.0
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not read heightfield image: {exc}") from exc

        requested_mode = str(cfg.terrain_image_mode or "auto").strip().lower()
        if requested_mode not in {
                "auto", "heightfield", "land-water", "colour-map"}:
            raise ValueError(
                "terrain_image_mode must be auto, heightfield, land-water, "
                "or colour-map")
        brightness = rgb.mean(axis=2)
        whiteness = ((rgb.max(axis=2) - rgb.min(axis=2)) < 0.13) & (brightness > 0.72)
        blue_water = (((rgb[:, :, 2] - rgb[:, :, 0]) > 0.12)
                      & ((rgb[:, :, 2] - rgb[:, :, 1]) > 0.02))
        detected = None
        if requested_mode == "auto":
            from .import_workshop import detect_kind
            detected = detect_kind({
                "kind": "image", "field": brightness, "rgb": rgb})
        colour_map = requested_mode == "colour-map" or (
            requested_mode == "auto" and detected
            and detected.get("kind") == "colour-map")
        categorical = colour_map or requested_mode == "land-water" or (
            requested_mode == "auto"
            and float(whiteness.mean()) > 0.03
            and float(blue_water.mean()) > 0.03)
        interpretation = None
        if colour_map:
            from .import_workshop import _colour_map_land
            categorical_land, interpretation = _colour_map_land(rgb)
            normalized = np.where(
                categorical_land, 0.72, 0.16).astype(np.float32)
            applied_mode = "colour-map"
        elif categorical:
            # Dark neutral border ink is intentionally land, not a trench. It
            # stays land when it touches the white interior, while isolated
            # labels or marks in the ocean do not become islands.
            near_white = grid.smooth(
                whiteness.astype(float), passes=3, weight=0.8) > 0.05
            categorical_land = (~blue_water) & (whiteness | near_white)
            normalized = np.where(categorical_land, 0.72, 0.16).astype(np.float32)
            applied_mode = "land-water"
        else:
            normalized = (rgb[:, :, 0] * 0.299 + rgb[:, :, 1] * 0.587
                          + rgb[:, :, 2] * 0.114).astype(np.float32)
            applied_mode = "heightfield"

        sea = float(cfg.terrain_sea_level_fraction)
        gamma = float(cfg.terrain_height_gamma)
        above = np.clip((normalized - sea) / max(1.0 - sea, 1e-6), 0.0, 1.0)
        below = np.clip((sea - normalized) / max(sea, 1e-6), 0.0, 1.0)
        land = categorical_land if categorical else normalized > sea
        if categorical and reference_elevation is not None:
            # A colour mask defines coastlines but has no slope to route water
            # across. Reuse the generated tectonic relief *inside* the supplied
            # masks, rescaled separately for land and sea, so rivers have real
            # gradients without moving the author's coastline.
            reference = np.asarray(reference_elevation, dtype=np.float64)
            if reference.shape != normalized.shape:
                reference = _resize_float(reference, grid.w, grid.h)

            def scaled(values, mask, reverse=False):
                sample = values[mask]
                lo, hi = (np.percentile(sample, [3, 97])
                          if sample.size else (float(values.min()), float(values.max())))
                unit = np.clip((values - lo) / max(float(hi - lo), 1e-6), 0.0, 1.0)
                return 1.0 - unit if reverse else unit

            land_shape = scaled(reference, land)
            ocean_shape = scaled(reference, ~land, reverse=True)
            elevation = np.where(
                land,
                30.0 + np.power(land_shape, gamma)
                * (float(cfg.terrain_land_max_m) - 30.0),
                -80.0 - np.power(ocean_shape, gamma)
                * (float(cfg.terrain_ocean_depth_m) - 80.0),
            ).astype(np.float32)
            relief_basis = (
                "author coastline mask with generated tectonic relief rescaled "
                "inside land and water")
        else:
            elevation = (np.power(above, gamma) * float(cfg.terrain_land_max_m)
                         - np.power(below, gamma) * float(cfg.terrain_ocean_depth_m))
            elevation = elevation.astype(np.float32)
            relief_basis = "author image luminance"
        mapping = {
            "kind": "image luminance mapped around a sea-level threshold",
            "requested_image_mode": requested_mode,
            "applied_image_mode": applied_mode,
            "sea_level_fraction": None if categorical else sea,
            "height_gamma": gamma,
            "maximum_land_elevation_m": float(cfg.terrain_land_max_m),
            "maximum_ocean_depth_m": float(cfg.terrain_ocean_depth_m),
            "relief_basis": relief_basis,
        }
        if detected:
            mapping["detected_image_kind"] = detected
        if interpretation:
            mapping["colour_map_interpretation"] = interpretation

    land_share = float(grid.cell_area_km2[land].sum() / grid.total_area_km2)
    if land_share < 0.005 or land_share > 0.995:
        raise ValueError(
            f"Imported heightfield produces {land_share:.1%} land; adjust the "
            "terrain sea-level fraction so both land and water remain")

    with open(source, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    local_name = f"source_heightfield{extension or '.png'}"
    local_path = os.path.realpath(os.path.join(cfg.out_dir, local_name))
    if source != local_path:
        os.makedirs(cfg.out_dir, exist_ok=True)
        temp_path = local_path + ".tmp"
        shutil.copyfile(source, temp_path)
        os.replace(temp_path, local_path)

    report = {
        "schema_version": 1,
        "kind": "author-supplied heightfield foundation",
        "source_file": local_name,
        "source_sha256": digest,
        "source_kind": source_kind,
        "source_height": source_shape[0],
        "source_width": source_shape[1],
        "simulation_height": int(grid.h),
        "simulation_width": int(grid.w),
        "mapping": mapping,
        "realized_land_fraction": round(land_share, 6),
        "minimum_elevation_m": round(float(elevation.min()), 2),
        "maximum_elevation_m": round(float(elevation.max()), 2),
        "downstream_layers": [
            "climate", "hydrology", "biomes", "settlements", "realms",
            "names", "lore", "cartography",
        ],
        "tectonic_scope": (
            "The author supplied the coastline mask; generated tectonic relief "
            "was rescaled within it."
            if report_mapping_uses_tectonics(mapping) else
            "The generated plate mosaic is a diagnostic overlay. It did not "
            "cause the imported terrain."),
    }
    atomic_write_json(os.path.join(cfg.out_dir, "terrain_import.json"), report)
    return TerrainImport(elevation, land.astype(bool), report, local_name)


def report_mapping_uses_tectonics(mapping: dict[str, Any]) -> bool:
    return str(mapping.get("relief_basis", "")).startswith("author coastline")

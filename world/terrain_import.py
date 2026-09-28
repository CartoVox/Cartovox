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
    #: Grid-sized leanings read from the map's colours (see map_intent), or
    #: None when the import carried no class raster.
    intent: dict[str, Any] | None = None
    #: Which cells came from the author's sheet, when their map covered part
    #: of the world rather than all of it. None means the whole planet.
    coverage: np.ndarray | None = None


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


def _with_reference_detail(elevation: np.ndarray, land: np.ndarray,
                           reference: np.ndarray, grid, *,
                           amplitude_m: float = 110.0,
                           valley_cells: int = 10) -> np.ndarray:
    """Lay the generated relief's valleys over an imported colour-map surface."""
    from .map_reading import _box_blur
    elevation = np.asarray(elevation, dtype=np.float32)
    if reference.shape != elevation.shape:
        reference = _resize_float(reference, elevation.shape[1], elevation.shape[0])
    detail = reference - _box_blur(reference, valley_cells)
    scale = float(np.std(detail[land])) if land.any() else 0.0
    if scale < 1e-6:
        return elevation
    detail = detail / scale
    with_height = np.clip(elevation, 0.0, None) / 1500.0
    added = detail * amplitude_m * (0.6 + with_height)
    return np.where(land, np.maximum(elevation + added, 5.0), elevation).astype(np.float32)


#: How far inland, in km, the coastal belt of borrowed relief peaks and how
#: wide it is; and how far from any coast counts as fully "interior".
COASTAL_BELT_PEAK_KM = 250.0
COASTAL_BELT_WIDTH_KM = 250.0
INTERIOR_REACH_KM = 1200.0
#: Away from the belt the borrowed relief keeps this share of its height, so
#: a placement steers where the ranges gather without flattening the rest.
PLACEMENT_FLOOR = 0.25
LOWLAND_SCALE = 0.35
RELIEF_PLACEMENTS = ("tectonic", "coastal", "interior", "lowland")


def coast_distance_cells(land: np.ndarray, limit: int) -> np.ndarray:
    """Cells from the nearest coast for every land cell, capped at ``limit``.

    Four-neighbour steps, wrapping east to west and not across the poles;
    water cells read 0. A plain flood from the shore, so it needs nothing
    beyond numpy.
    """
    land = np.asarray(land, dtype=bool)
    limit = max(1, int(limit))
    distance = np.where(land, limit, 0).astype(np.int32)
    water = ~land
    touching = (np.roll(water, 1, axis=1) | np.roll(water, -1, axis=1))
    touching[1:] |= water[:-1]
    touching[:-1] |= water[1:]
    frontier = land & touching
    step = 1
    while frontier.any() and step < limit:
        distance[frontier] = step
        grown = np.roll(frontier, 1, axis=1) | np.roll(frontier, -1, axis=1)
        grown[1:] |= frontier[:-1]
        grown[:-1] |= frontier[1:]
        frontier = grown & land & (distance == limit)
        step += 1
    return distance


def place_relief(land_shape: np.ndarray, land: np.ndarray, placement: str,
                 *, km_per_cell: float) -> tuple[np.ndarray, dict[str, Any]]:
    """Steer where the borrowed 0..1 land relief gathers; ``tectonic`` is a no-op."""
    placement = str(placement or "tectonic")
    if placement not in RELIEF_PLACEMENTS:
        raise ValueError(
            "terrain_relief_placement must be tectonic, coastal, interior "
            "or lowland")
    shape = np.asarray(land_shape, dtype=np.float64)
    land = np.asarray(land, dtype=bool)
    report: dict[str, Any] = {"placement": placement}
    if placement == "tectonic" or not land.any():
        return shape, report
    if placement == "lowland":
        out = np.where(land, shape * LOWLAND_SCALE, shape)
        report["scale"] = LOWLAND_SCALE
        return out, report
    km_per_cell = max(float(km_per_cell), 1e-6)
    reach_km = max(INTERIOR_REACH_KM,
                   COASTAL_BELT_PEAK_KM + 3.0 * COASTAL_BELT_WIDTH_KM)
    limit = int(np.ceil(reach_km / km_per_cell)) + 1
    distance_km = coast_distance_cells(land, limit).astype(np.float64) * km_per_cell
    if placement == "coastal":
        weight = np.exp(-((distance_km - COASTAL_BELT_PEAK_KM)
                          / COASTAL_BELT_WIDTH_KM) ** 2)
        report["belt_peak_km"] = COASTAL_BELT_PEAK_KM
        report["belt_width_km"] = COASTAL_BELT_WIDTH_KM
    else:
        weight = np.clip(distance_km / INTERIOR_REACH_KM, 0.0, 1.0)
        report["interior_reach_km"] = INTERIOR_REACH_KM
    steered = shape * (PLACEMENT_FLOOR + (1.0 - PLACEMENT_FLOOR) * weight)
    sample = steered[land]
    lo, hi = np.percentile(sample, [3, 97])
    steered = np.clip((steered - lo) / max(float(hi - lo), 1e-6), 0.0, 1.0)
    report["floor"] = PLACEMENT_FLOOR
    return np.where(land, steered, shape), report


def complete_terrain(elevation: np.ndarray, coverage: np.ndarray,
                     reference: np.ndarray) -> tuple[np.ndarray, dict]:
    """Match the imported boundary through an exterior transition belt.

    Author cells are exact constraints. Extend their height difference from
    the generated terrain outwards, fading smoothly to zero. Longitude wraps;
    the latitude edges do not connect. No averaging crosses a protected coast.
    """
    import cv2

    coverage = np.asarray(coverage, dtype=bool)
    if not coverage.any() or coverage.all():
        raise ValueError("World completion needs both imported and surrounding cells")
    rows, cols = np.nonzero(coverage)
    radius = max(3, min(round(min(coverage.shape) * 0.12),
                        round(min(np.ptp(rows) + 1, np.ptp(cols) + 1) * 0.25)))
    padded = np.pad(coverage, ((0, 0), (radius, radius)), mode="wrap")
    distance, labels = cv2.distanceTransformWithLabels(
        (~padded).astype(np.uint8), cv2.DIST_L2, 5,
        labelType=cv2.DIST_LABEL_PIXEL)
    delta = np.pad(np.asarray(elevation) - reference,
                   ((0, 0), (radius, radius)), mode="wrap")[padded]
    correction = delta[labels[:, radius:-radius] - 1]
    unit = np.clip(1 - distance[:, radius:-radius] / radius, 0, 1)
    weight = unit * unit * (3 - 2 * unit)
    combined = reference + correction * weight
    result = np.where(coverage, elevation, combined).astype(np.float32)
    return result, {"method": "exterior height matching", "width_cells": int(radius),
                    "protected_cells_unchanged": True}


#: A side of a picture carries no heights when its tones span less than this
#: (about eight of 256 grey levels), or when all but ``1 - FLAT_TONE_SHARE``
#: of it sits within ``FLAT_TONE_BAND`` of its own median: a fill, give or
#: take labels and rivers. A drawn range covering a few percent of the land
#: is heights, and must not be mistaken for a label and thrown away.
MIN_TONE_SPREAD = 0.03
FLAT_TONE_BAND = 0.01
FLAT_TONE_SHARE = 0.97
#: The band along the coast left out of that judgement, as a share of the
#: sheet's width: anti-aliasing, a feathered brush edge or a drawn shelf say
#: where the coast is, not how high or deep the ground beyond it stands.
SHORE_BAND_SHARE = 1.0 / 128.0
HEIGHT_SOURCES = ("auto", "picture", "generated")
#: What the simulation may do to imported ground (``cfg.terrain_ground``).
GROUND_CHOICES = ("reconstruct", "as_supplied")


def ground_as_supplied(cfg) -> bool:
    """Whether the author asked for their land and heights as they came in."""
    choice = str(getattr(cfg, "terrain_ground", "reconstruct") or "reconstruct")
    if choice not in GROUND_CHOICES:
        raise ValueError("terrain_ground must be reconstruct or as_supplied")
    return choice == "as_supplied"


def tone_evidence(field: np.ndarray, mask: np.ndarray) -> dict[str, Any]:
    """Whether the tones inside ``mask`` say anything about height."""
    values = np.asarray(field, dtype=np.float64)[np.asarray(mask, dtype=bool)]
    if values.size == 0:
        return {"one_flat_tone": True, "tone_spread": 0.0, "flat_share": 1.0}
    low, high = np.percentile(values, [2.0, 98.0])
    spread = float(high - low)
    share = float(np.mean(np.abs(values - np.median(values)) <= FLAT_TONE_BAND))
    return {"one_flat_tone": bool(spread < MIN_TONE_SPREAD or share >= FLAT_TONE_SHARE),
            "tone_spread": round(spread, 4), "flat_share": round(share, 4)}


def side_evidence(field: np.ndarray, land: np.ndarray,
                  within: np.ndarray | None = None) -> dict[str, dict[str, Any]]:
    """:func:`tone_evidence` for each side of the coast, away from the shore."""
    land = np.asarray(land, dtype=bool)
    band = max(2, int(round(land.shape[1] * SHORE_BAND_SHARE)))
    out: dict[str, dict[str, Any]] = {}
    for side, mask in (("land", land), ("sea", ~land)):
        if within is not None:
            mask = mask & np.asarray(within, dtype=bool)
        interior = mask & (coast_distance_cells(mask, band + 1) > band)
        # A coast of islets has no interior; judge the whole side then.
        out[side] = tone_evidence(field, interior if interior.sum() >= 64 else mask)
    return out


def side_sources(cfg, field: np.ndarray, land: np.ndarray,
                 within: np.ndarray | None = None) -> dict[str, dict[str, Any]]:
    """Where each side of the coastline takes its heights from, and why."""
    evidence = side_evidence(field, land, within)
    out: dict[str, dict[str, Any]] = {}
    for side, setting in (("land", getattr(cfg, "terrain_land_heights", "auto")),
                          ("sea", getattr(cfg, "terrain_sea_floor", "auto"))):
        choice = str(setting or "auto")
        if choice not in HEIGHT_SOURCES:
            raise ValueError(f"terrain_{'land_heights' if side == 'land' else 'sea_floor'} "
                             "must be auto, picture or generated")
        generated = choice == "generated" or (choice == "auto" and evidence[side]["one_flat_tone"])
        out[side] = {"source": "generated" if generated else "picture",
                     "setting": choice, **evidence[side]}
    return out


def borrowed_tone(cfg, grid, land: np.ndarray, reference_elevation
                  ) -> tuple[np.ndarray, dict[str, Any]]:
    """The generated relief as one 0..1 tone field inside the author's coast.

    Bright is high ground and bright water is shallow water, each side ranked
    on its own so the coastline cannot move; low shores and shallow shelves
    lead into it, and the land's relief gathers where the author asked.
    """
    reference = np.asarray(reference_elevation, dtype=np.float64)
    if reference.shape != land.shape:
        reference = _resize_float(reference, grid.w, grid.h)

    def scaled(values, mask, reverse=False):
        sample = values[mask]
        # Wide percentiles: the calibration reads this field by rank, so
        # clipping a twentieth of the land to one value at each end would
        # only tie its peaks to a single height.
        lo, hi = (np.percentile(sample, [0.2, 99.8])
                  if sample.size else (float(values.min()), float(values.max())))
        unit = np.clip((values - lo) / max(float(hi - lo), 1e-6), 0.0, 1.0)
        return 1.0 - unit if reverse else unit

    land_shape = scaled(reference, land)
    # Where that borrowed relief gathers is the author's to say: a
    # silhouette cannot, and the interview asks.
    land_shape, placement_report = place_relief(
        land_shape, land,
        str(getattr(cfg, "terrain_relief_placement", "tectonic")),
        km_per_cell=2.0 * np.pi * float(grid.radius_km) / float(grid.w))
    ocean_shape = scaled(reference, ~land, reverse=True)
    # A silhouette supplies no coastal heights. Build low shores and shallow
    # shelves before rising into the borrowed tectonic relief.
    shore_cells = max(2, int(round(grid.w / 180)))
    inland = np.clip(coast_distance_cells(land, shore_cells) / shore_cells, 0, 1)
    offshore = np.clip(coast_distance_cells(~land, shore_cells * 2) / (shore_cells * 2), 0, 1)
    land_shape *= inland * inland * (3 - 2 * inland)
    ocean_shape *= offshore * offshore * (3 - 2 * offshore)
    # One tone field for both sides of the shore, so the calibration reads a
    # mask exactly the way it reads a heightfield.
    tone = np.where(land, 0.5 + 0.5 * land_shape, 0.5 - 0.5 * ocean_shape)
    return tone, placement_report


def import_heightfield(cfg, grid, reference_elevation=None) -> TerrainImport:
    """Load, map, archive, and describe an author-supplied heightfield."""
    source = _resolve_source(cfg)
    as_supplied = ground_as_supplied(cfg)
    extension = os.path.splitext(source)[1].lower()
    source_kind = (
        "elevation-metres" if extension in (".npy", ".npz")
        else "image-luminance")
    coverage = None

    if extension in (".npy", ".npz"):
        loaded = np.load(source, allow_pickle=False)
        if isinstance(loaded, np.lib.npyio.NpzFile):
            if "elevation" not in loaded.files:
                raise ValueError("A completed .npz import needs an elevation grid")
            raw = loaded["elevation"]
            if "coverage" in loaded.files:
                coverage = _resize_float(
                    loaded["coverage"], grid.w, grid.h) >= 0.5
            loaded.close()
        else:
            raw = loaded
        if raw.ndim != 2 or not np.isfinite(raw).all():
            raise ValueError(
                "A numeric heightfield must be a finite two-dimensional array")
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
                rgba_image = image.convert("RGBA").resize(
                    (grid.w, grid.h), Image.Resampling.BILINEAR)
                rgba = np.asarray(rgba_image, dtype=np.float32) / 255.0
                rgb = rgba[..., :3]
                coverage = rgba[..., 3] >= 0.5
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not read heightfield image: {exc}") from exc

        requested_mode = str(cfg.terrain_image_mode or "auto").strip().lower()
        if requested_mode not in {
                "auto", "heightfield", "land-water", "colour-map",
                "transparent-mask", "hypsometric-map", "contour-map"}:
            raise ValueError(
                "terrain_image_mode must be auto, heightfield, land-water, "
                "colour-map, transparent-mask, hypsometric-map, or contour-map")
        brightness = rgb.mean(axis=2)
        whiteness = ((rgb.max(axis=2) - rgb.min(axis=2)) < 0.13) & (brightness > 0.72)
        blue_water = (((rgb[:, :, 2] - rgb[:, :, 0]) > 0.12)
                      & ((rgb[:, :, 2] - rgb[:, :, 1]) > 0.02))
        detected = None
        if requested_mode == "auto":
            from .import_workshop import detect_kind
            detected = detect_kind({
                "kind": "image", "field": brightness, "rgb": rgb,
                "alpha": coverage.astype(float)})
        detected_kind = detected.get("kind") if detected else ""
        colour_map = requested_mode in {
            "colour-map", "hypsometric-map", "contour-map"} or (
            requested_mode == "auto" and detected
            and detected_kind in {
                "colour-map", "hypsometric-map", "contour-map"})
        transparent_mask = requested_mode == "transparent-mask" or (
            requested_mode == "auto" and detected_kind == "transparent-mask")
        categorical = colour_map or transparent_mask \
            or requested_mode == "land-water" or detected_kind == "land-water" or (
            requested_mode == "auto"
            and float(whiteness.mean()) > 0.03
            and float(blue_water.mean()) > 0.03)
        interpretation = None
        height_sources = None
        if transparent_mask:
            categorical_land = coverage.copy()
            normalized = np.where(
                categorical_land, 0.72, 0.16).astype(np.float32)
            applied_mode = "transparent-mask"
            interpretation = {"method": "image transparency silhouette"}
        elif colour_map:
            from .import_workshop import _colour_map_land, _hypsometric_field
            categorical_land, interpretation = _colour_map_land(rgb)
            if requested_mode == "hypsometric-map" \
                    or detected_kind == "hypsometric-map":
                normalized = _hypsometric_field(
                    rgb, categorical_land).astype(np.float32)
                applied_mode = "hypsometric-map"
                categorical = False
            else:
                normalized = np.where(
                    categorical_land, 0.72, 0.16).astype(np.float32)
                applied_mode = ("contour-map" if requested_mode == "contour-map"
                                else "colour-map")
        elif categorical:
            from .import_workshop import _land_for_kind
            luminance = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
            if requested_mode == "land-water":
                # Prepared masks are explicit white land / blue water. Their
                # transparent placement margin must never be relearned as
                # the ocean palette, turning the real ocean into land.
                categorical_land = luminance > float(cfg.terrain_sea_level_fraction)
                interpretation = {"method": "explicit light-land mask"}
            else:
                categorical_land, interpretation = _land_for_kind(
                    {"rgb": rgb, "field": luminance}, "land-water",
                    float(cfg.terrain_sea_level_fraction), 0.22, (), auto_mask=True)
            normalized = np.where(categorical_land, 0.72, 0.16).astype(np.float32)
            applied_mode = "land-water"
        else:
            normalized = (rgb[:, :, 0] * 0.299 + rgb[:, :, 1] * 0.587
                          + rgb[:, :, 2] * 0.114).astype(np.float32)
            applied_mode = "heightfield"

        from .hypsometry import (HYPSOMETRIC_CEILING_SHARE, elevation_from_tone,
                                 water_tone)
        sea = float(cfg.terrain_sea_level_fraction)
        gamma = float(cfg.terrain_height_gamma)
        water_line = None
        if categorical or applied_mode == "hypsometric-map":
            # A colour reading already has a coastline; a threshold on the
            # ramp it produced would only be able to disagree with it.
            land = categorical_land
        else:
            if bool(getattr(cfg, "terrain_sea_level_auto", True)):
                sea, water_line = water_tone(normalized, stated=sea)
            land = normalized > sea
        summit_m = float(cfg.terrain_land_max_m)
        if applied_mode == "hypsometric-map":
            # A physical map's tints are shore-to-foothill; its summits are
            # the ranges it paints, which rise from their class below.
            summit_m *= HYPSOMETRIC_CEILING_SHARE
        if categorical and reference_elevation is not None:
            # A colour mask defines coastlines but has no slope to route water
            # across. Reuse the generated tectonic relief *inside* the supplied
            # masks, rescaled separately for land and sea, so rivers have real
            # gradients without moving the author's coastline.
            tone, placement_report = borrowed_tone(
                cfg, grid, land, reference_elevation)
            elevation, calibration = elevation_from_tone(
                tone, land, summit_m=summit_m,
                trench_m=float(cfg.terrain_ocean_depth_m), gamma=gamma,
                within=coverage,
                # Borrowed relief is not the author's heights: they drew a
                # coastline. Nothing here is owed the benefit of the doubt.
                correction="always")
            relief_basis = (
                "author coastline mask with generated tectonic relief rescaled "
                "inside land and water"
                + ("" if placement_report["placement"] == "tectonic"
                   else f", gathered {placement_report['placement']}"))
        else:
            if as_supplied and applied_mode == "heightfield":
                # The author's ramp, measured from the water line they
                # confirmed: no planet curve, nothing re-ranked.
                from .hypsometry import supplied_elevation
                elevation, calibration = supplied_elevation(
                    normalized, land, sea_level=sea, summit_m=summit_m,
                    trench_m=float(cfg.terrain_ocean_depth_m), gamma=gamma)
            else:
                elevation, calibration = elevation_from_tone(
                    normalized, land, summit_m=summit_m,
                    trench_m=float(cfg.terrain_ocean_depth_m), gamma=gamma,
                    within=coverage,
                    # A colour ramp read off a printed map is an approximation
                    # of somebody's tints, not their heights -- unless the
                    # author asked for exactly what they drew.
                    correction=("never" if as_supplied
                                else "always" if applied_mode == "hypsometric-map"
                                else "as needed"))
            relief_basis = "author image luminance"
            # A side of the picture that is one flat tone carries no heights:
            # land coloured in rather than shaded, or a sea left one blue.
            # Read as it stands it is one flat height -- "it made beautifully
            # sculpted ocean depths, but the land stayed flat". That side is
            # given the relief a mask gets instead; the other keeps the
            # picture's own shading.
            sources = (side_sources(cfg, normalized, land, coverage)
                       if not categorical else None)
            generated = [side for side, row in (sources or {}).items()
                         if row["source"] == "generated"]
            if generated and reference_elevation is not None:
                tone, placement_report = borrowed_tone(
                    cfg, grid, land, reference_elevation)
                borrowed, borrowed_calibration = elevation_from_tone(
                    tone, land, summit_m=summit_m,
                    trench_m=float(cfg.terrain_ocean_depth_m), gamma=gamma,
                    within=coverage, correction="always")
                for side in generated:
                    mask = land if side == "land" else ~land
                    elevation = np.where(mask, borrowed, elevation).astype(np.float32)
                    if side in borrowed_calibration:
                        calibration[side] = borrowed_calibration[side]
                if "land" in generated:
                    relief_basis = (
                        "author coastline with generated tectonic relief raised on "
                        "land" + (", and the sea floor shaped too" if "sea" in generated
                                  else ", sea depths read from the image"))
                    if placement_report["placement"] != "tectonic":
                        relief_basis += f", gathered {placement_report['placement']}"
                else:
                    relief_basis = ("author image luminance on land, sea floor "
                                    "shaped from generated tectonic relief")
            elif generated:
                for side in generated:
                    sources[side]["source"] = "picture"
                    sources[side]["note"] = "no generated relief was available to borrow"
            height_sources = sources
        mapping = {
            "kind": "image tone placed on a hypsometric curve by area rank",
            "requested_image_mode": requested_mode,
            "applied_image_mode": applied_mode,
            "sea_level_fraction": None if categorical else sea,
            "height_gamma": gamma,
            "maximum_land_elevation_m": float(cfg.terrain_land_max_m),
            "maximum_ocean_depth_m": float(cfg.terrain_ocean_depth_m),
            "relief_basis": relief_basis,
            "height_calibration": calibration,
        }
        if water_line is not None:
            mapping["water_line"] = water_line
        if categorical and reference_elevation is not None:
            mapping["relief_placement"] = placement_report
        if height_sources is not None:
            mapping["height_sources"] = height_sources
            if (height_sources["land"]["source"] == "generated"
                    and reference_elevation is not None):
                mapping["relief_placement"] = placement_report
        if detected:
            mapping["detected_image_kind"] = detected
        if interpretation:
            mapping["colour_map_interpretation"] = interpretation

    if bool(getattr(cfg, "terrain_complete_world", False)):
        if coverage is None or coverage.all():
            raise ValueError(
                "World completion needs a prepared import coverage mask")
        if reference_elevation is None:
            raise ValueError(
                "World completion needs generated reference terrain")
        reference = np.asarray(reference_elevation, dtype=np.float32)
        if reference.shape != elevation.shape:
            reference = _resize_float(reference, grid.w, grid.h)
        fill = str(getattr(cfg, "terrain_completion_fill", "generated"))
        if fill not in {"generated", "ocean"}:
            raise ValueError("World surroundings must be generated terrain or ocean")
        if fill == "ocean":
            magnitude = np.abs(reference)
            depth = np.clip(magnitude / max(float(np.percentile(magnitude, 97)), 1.0), 0, 1)
            reference = -80.0 - depth * (float(cfg.terrain_ocean_depth_m) - 80.0)
        elevation, transition = complete_terrain(elevation, coverage, reference)
        if fill == "ocean":
            elevation[~coverage] = np.clip(elevation[~coverage], -float(cfg.terrain_ocean_depth_m), -5.0)
        land = np.where(coverage, land, elevation > float(cfg.sea_level_m)).astype(bool)
        mapping["world_completion"] = {
            "enabled": True,
            "imported_canvas_share": round(float(coverage.mean()), 6),
            "outside_import": "generated tectonic terrain" if fill == "generated" else "ocean",
            "inside_import": "confirmed author terrain",
            "fill": fill,
            "transition": transition,
        }

    # The map's classes, when the import wrote them: painted ranges and ice
    # become relief here; the climate steer happens after the climate runs.
    intent = None
    map_reading_report = None
    from .map_intent import (apply_relief, intent_fields, load_sidecar,
                             resize_classes, sidecar_path)
    sidecar = load_sidecar(sidecar_path(source))
    if sidecar is not None:
        classes = resize_classes(sidecar["class_index"], grid.w, grid.h)
        intent = intent_fields(classes, land, grid, sidecar["class_ids"])
        flags = sidecar.get("flags") or {}
        # A biome guide's classes on this grid, for the biome stage to follow.
        intent["classes"] = classes
        intent["class_ids"] = list(sidecar["class_ids"])
        intent["follow_biomes"] = bool(flags.get("follow_biomes"))
        # Heights from a height guide are the author's: the colours steer the
        # climate but raise no range or ice, and no generated valleys are
        # laid over them. Basins are still drained so rivers reach the sea.
        keep_heights = bool(flags.get("keep_heights"))
        elevation = np.asarray(elevation, dtype=np.float32).copy()
        # Ground kept as supplied is not drained either: its hollows are the
        # author's, and hydrology fills them as lakes on a routing copy.
        land_borrowed = bool(
            (mapping.get("height_sources") or {}).get("land", {}).get("source") == "generated")
        if not categorical and reference_elevation is not None and not land_borrowed \
                and not keep_heights and not as_supplied:
            # A surface read from a map's colours is broad ramp and painted
            # range; it has no valleys, so water runs down its flanks in
            # parallel lines. The generated tectonic relief has the
            # dendritic detail erosion leaves: its fine part is laid over the
            # imported land, gently on lowland and more on highland, without
            # moving the coastline.
            elevation = _with_reference_detail(
                elevation, land, np.asarray(reference_elevation, dtype=np.float64), grid)
        range_height = float(getattr(cfg, "terrain_range_height_m", 2000.0))
        nothing = np.zeros(land.shape, dtype=bool)
        relief_report = None if as_supplied else apply_relief(
            elevation, land, nothing if keep_heights else intent["ridge"],
            nothing if keep_heights else intent["ice"], grid,
            seed=int(getattr(cfg, "seed", 1) or 1),
            lowland=None if keep_heights else intent["lowland"],
            lakes=intent.get("lakes"), within=coverage, drain=True,
            ridge_height_m=range_height)
        map_reading_report = {
            "classed_land_share": intent["classed_land_share"],
            "heights_kept": keep_heights or as_supplied,
            "biomes_followed": intent["follow_biomes"],
            "relief": relief_report,
            "range_height_m": range_height,
            "sidecar": os.path.basename(sidecar_path(source)),
        }

    land_share = float(grid.cell_area_km2[land].sum() / grid.total_area_km2)
    if not land.any() or land.all():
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
            "Generated tectonics fill cells outside the placed author map; "
            "inside its coverage, the confirmed coastline and terrain remain."
            if mapping.get("world_completion") else
            "The author supplied the coastline mask; generated tectonic relief "
            "was rescaled within it."
            if report_mapping_uses_tectonics(mapping) else
            "The generated plate mosaic is a diagnostic overlay. It did not "
            "cause the imported terrain."),
    }
    if map_reading_report is not None:
        report["map_reading"] = map_reading_report
    if as_supplied:
        # Only written when chosen, so a reconstructed import's report is
        # the one it always was.
        report["ground"] = {
            "choice": "as_supplied",
            "note": ("The imported land and heights are kept as supplied: no "
                     "planet height curve, generated valleys, raised ranges, "
                     "glacial or river wear inside the import."),
        }
    atomic_write_json(os.path.join(cfg.out_dir, "terrain_import.json"), report)
    return TerrainImport(elevation, land.astype(bool), report, local_name,
                         intent, coverage)


def report_mapping_uses_tectonics(mapping: dict[str, Any]) -> bool:
    return str(mapping.get("relief_basis", "")).startswith("author coastline")

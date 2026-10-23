"""A candidate card's climate, so a card can show the climates the author placed.

"A large desert in the center of the continent" was read, placed in the
World Brief and honoured by the build, and still never seen on Create: a
candidate card is the tectonic stage alone (:mod:`world.preview`), and a
placed climate is applied to a *solved* climate (``climate_zones.
apply_zones``). With nothing to apply it to, every card looked desert-less
and no check could say whether the desert was there.

A card's climate is the build's own model (:class:`world.climate.Climate`),
solved small: on a copy of the card's ground averaged down to
:data:`CARD_CLIMATE_WIDTH` cells around (a 240 x 120 card is solved at
120 x 60), with the Sketch tier's solver budgets
(``generation_quality.SKETCH_MINIMUMS``), its rain counted late
(:data:`CARD_COUNTED_STEPS`). A full-budget solve at the card's own size took
6.6 s a seed; this takes about half a second. The answer is
carried back onto the card's grid, temperatures corrected to the card's own
heights by the model's lapse rate, and then the placed climates are applied
to it by the same ``apply_zones`` the build calls, at the same seed. What a
zone holds is measured on the result (:func:`world.climate_zones.zone_shares`)
the same way the saved world is measured, so the check on the card and the
re-check of the built world ask one question.

Only a brief that places or avoids a climate in a place pays for this; every
other card is drawn exactly as before.
"""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any, Dict, Mapping, Optional, Sequence

import numpy as np

#: How many cells around the card's climate is solved at.
CARD_CLIMATE_WIDTH = 120

#: The steps at the end of the card's moisture solve that it counts rain
#: over: two whole cycles of the storm wander. From dry air the air over a
#: card's continents settles in some 130-160 steps, more than a card can pay
#: for, so the solve stops at the Sketch tier's 80 unsettled. Counted over the
#: model's usual last 36 it counted from step 44, before the moisture had
#: crossed the interiors: the land got 4% less rain than the settled solve,
#: its driest tenth 18% less. Counted over the last 12, for the same steps,
#: 2% and 10% (packet docs/scientific-evidence/card-climate-2026-10-16).
CARD_COUNTED_STEPS = 12

#: The fields a placed climate steers and its checks read, carried back
#: onto the card's grid.
_PRECIP_FIELDS = ("precip_annual", "precip_wettest", "precip_driest",
                  "precip_warm_season", "precip_cold_season",
                  "precip_cold_half", "precip_warm_half")
_TEMP_FIELDS = ("temp_annual", "temp_warmest", "temp_coldest")

#: What each placed climate is drawn as on a card: its biome's colour.
TINTS = {
    "desert": (234, 192, 112),
    "dry": (206, 190, 128),
    "wet": (64, 128, 70),
    "cold": (214, 222, 230),
    "warm": (214, 168, 104),
}
#: Desert is stippled as a map draws dunes, so it reads as sand beside the
#: relief's own tan uplands.
STIPPLE = {"desert": (192, 142, 72), "dry": (170, 152, 96)}
#: How strongly a placed climate is drawn at its core.
TINT_ALPHA = 0.85


def _edges(source: int, target: int) -> np.ndarray:
    return np.linspace(0, source, target + 1).round().astype(np.int64)


def downsample(field: np.ndarray, height: int, width: int) -> np.ndarray:
    """``field`` averaged into ``height`` x ``width`` blocks."""
    values = np.asarray(field, dtype=np.float64)
    rows = np.add.reduceat(values, _edges(values.shape[0], height)[:-1], axis=0)
    rows /= np.diff(_edges(values.shape[0], height))[:, None]
    cols = np.add.reduceat(rows, _edges(values.shape[1], width)[:-1], axis=1)
    return cols / np.diff(_edges(values.shape[1], width))[None, :]


def upsample(field: np.ndarray, height: int, width: int) -> np.ndarray:
    """``field`` read bilinearly at the centres of a finer grid.

    Longitude wraps; latitude is held at the first and last rows.
    """
    values = np.asarray(field, dtype=np.float64)
    small_h, small_w = values.shape
    y = (np.arange(height) + 0.5) * small_h / height - 0.5
    x = (np.arange(width) + 0.5) * small_w / width - 0.5
    y = np.clip(y, 0.0, small_h - 1.0)
    y0 = np.floor(y).astype(np.int64)
    y1 = np.minimum(y0 + 1, small_h - 1)
    fy = (y - y0)[:, None]
    x0 = np.floor(x).astype(np.int64)
    fx = (x - x0)[None, :]
    x0 %= small_w
    x1 = (x0 + 1) % small_w
    top = values[y0][:, x0] * (1 - fx) + values[y0][:, x1] * fx
    bottom = values[y1][:, x0] * (1 - fx) + values[y1][:, x1] * fx
    return top * (1 - fy) + bottom * fy


def solve(cfg, grid, elevation: np.ndarray, land: np.ndarray) -> SimpleNamespace:
    """The card's climate on its own grid, solved small (see the module)."""
    from .climate import Climate
    from .generation_quality import SKETCH_MINIMUMS
    from .sphere import Grid

    height, width = np.shape(elevation)
    small_w = max(8, min(CARD_CLIMATE_WIDTH, width))
    small_h = max(4, int(round(small_w * height / width)))
    small_cfg = dataclasses.replace(
        cfg, width=small_w, height=small_h,
        moisture_iterations=min(int(cfg.moisture_iterations),
                                SKETCH_MINIMUMS["moisture_iterations"]),
        current_iterations=min(int(cfg.current_iterations),
                               SKETCH_MINIMUMS["current_iterations"]))
    sea_km = None
    if (small_h, small_w) == (height, width):
        small_grid, small_elev = grid, np.asarray(elevation, dtype=np.float64)
        small_land = np.asarray(land, dtype=bool)
    else:
        small_grid = Grid(small_w, small_h, float(cfg.radius_km))
        small_elev = downsample(elevation, small_h, small_w)
        small_land = downsample(np.asarray(land, dtype=np.float64),
                                small_h, small_w) >= 0.5
        # Land is above the sea and sea below it, as on the card.
        small_elev = np.where(small_land, np.maximum(small_elev, 1.0),
                              np.minimum(small_elev, -1.0))
        # How far each block is from the sea, read on the card's own grid.
        # Measured between the blocks' centres a coastal block was a whole
        # block (330 km) inland, so the card's coasts were continental: its
        # winters ran 2-3 °C colder than the built world's in the same place
        # and a placed cold country promised five points more frost.
        from .sphere import jump_flood_distance
        sea_km = downsample(jump_flood_distance(grid, ~np.asarray(land, dtype=bool))[0],
                            small_h, small_w)
    # One season at a time: the search already runs cards side by side.
    from .generation_performance import worker_limit
    with worker_limit(1):
        solved = Climate(small_grid, small_cfg, small_elev, small_land,
                         sea_distance_km=sea_km,
                         counted_steps=CARD_COUNTED_STEPS).run()
    out = SimpleNamespace()
    out.illumination_mode = cfg.illumination_mode
    out.substellar_lat_deg = float(cfg.substellar_lat_deg)
    out.substellar_lon_deg = float(cfg.substellar_lon_deg)
    for name in _PRECIP_FIELDS:
        setattr(out, name, np.maximum(upsample(getattr(solved, name), height, width), 0.0))
    # Air cools with height: the card's own ground, not the block's mean.
    lapse = float(cfg.lapse_rate_c_per_km) * (
        np.maximum(np.asarray(elevation, dtype=np.float64), 0.0)
        - upsample(np.maximum(small_elev, 0.0), height, width)) / 1000.0
    for name in _TEMP_FIELDS:
        setattr(out, name, upsample(getattr(solved, name), height, width) - lapse)
    out.precip_warm_half_share = np.clip(
        upsample(solved.precip_warm_half_share, height, width), 0.0, 1.0)
    return out


def aridity(cfg, climate) -> np.ndarray:
    """Köppen's dryness, as the biome classification computes it."""
    from .biomes import koppen_offset
    threshold = np.maximum(20.0 * climate.temp_annual + koppen_offset(cfg, climate), 60.0)
    return climate.precip_annual / np.maximum(threshold, 1e-6)


def anchors_for(cfg, grid, land: np.ndarray, zones: Sequence[Mapping[str, Any]], *,
                seed: int, tectonic_intent: Optional[Mapping[str, Any]] = None,
                seam_shift_deg: float = 0.0):
    """Where the zones sit on this preview, resolved as the build resolves them.

    A card at the reference size is the reference itself, in its own frame;
    any other preview (Choose's sharper one) reads the reference and turns
    it by its own seam shift (``climate_zones.reference_anchors``).
    """
    from .climate_zones import (REFERENCE_GRID, reference_anchors, resolve_anchors,
                                rotate_anchors)
    if not zones:
        return None
    if (int(grid.w), int(grid.h)) == REFERENCE_GRID:
        return resolve_anchors(grid, land, zones)
    return rotate_anchors(reference_anchors(cfg, zones, seed=int(seed),
                                            tectonic_intent=tectonic_intent),
                          seam_shift_deg)


def card_zones(cfg, grid, elevation: np.ndarray, land: np.ndarray, *,
               seed: int, applied: Sequence[Mapping[str, Any]],
               measured: Sequence[Mapping[str, Any]],
               tectonic_intent: Optional[Mapping[str, Any]] = None,
               seam_shift_deg: float = 0.0) -> Dict[str, Any]:
    """The card's climate with the placed climates applied, and measured.

    ``applied`` are the brief's placed climates, steered into the climate
    by ``apply_zones`` as the build steers them; ``measured`` are every
    zone a check asks about (the applied ones and the places a rule says to
    avoid). Each is laid where the build lays it (:func:`anchors_for`).
    Returns ``metrics`` (one share per measured zone, keyed as the checks
    read them), ``tint`` (what to draw over the card, or None) and
    ``report`` (``apply_zones``'s own account, or None).
    """
    from .climate_zones import apply_zones, zone_fields, zone_shares
    land = np.asarray(land, dtype=bool)
    where = dict(seed=int(seed), tectonic_intent=tectonic_intent,
                 seam_shift_deg=seam_shift_deg)
    applied_at = anchors_for(cfg, grid, land, list(applied), **where)
    measured_at = anchors_for(cfg, grid, land, list(measured), **where)
    climate = solve(cfg, grid, elevation, land)
    report = apply_zones(climate, grid, land, list(applied), cfg=cfg, seed=int(seed),
                         anchors=applied_at, elevation=elevation)
    dryness = aridity(cfg, climate)
    metrics = zone_shares(grid, land, list(measured), seed=int(seed),
                          aridity=dryness, temp_annual=climate.temp_annual,
                          temp_coldest=climate.temp_coldest, anchors=measured_at)
    tint = None
    if applied:
        from .climate_zones import climate_holds
        cores = zone_fields(grid, land, list(applied), seed=int(seed),
                            anchors=applied_at)["confidence"]
        colour = np.zeros(land.shape + (3,))
        alpha = np.zeros(land.shape)
        rows, cols = np.indices(land.shape)
        dots = ((rows + 2 * cols) % 4 == 0) & (rows % 2 == 0)
        for zone, confidence in zip(applied, cores):
            holds = climate_holds(zone["climate"], aridity=dryness,
                                  temp_annual=climate.temp_annual,
                                  temp_coldest=climate.temp_coldest)
            strength = np.where(holds & land, confidence, 0.0) * TINT_ALPHA
            stronger = strength > alpha
            colour[stronger] = TINTS[zone["climate"]]
            stipple = STIPPLE.get(zone["climate"])
            if stipple is not None:
                colour[stronger & dots] = stipple
            alpha[stronger] = strength[stronger]
        tint = (colour, alpha) if alpha.any() else None
    return {"metrics": metrics, "tint": tint, "report": report}


def paint(image, tint: Optional[tuple]):
    """The card's picture with its placed climates drawn over the land."""
    if tint is None:
        return image
    from PIL import Image
    colour, alpha = tint
    pixels = np.asarray(image.convert("RGB"), dtype=np.float64)
    # Keep the relief's light and shade under the colour, around the zone's
    # own middle tone, so a lowland desert reads as sand and not as olive.
    light = pixels.mean(axis=-1, keepdims=True)
    middle = float(np.median(light[alpha > 0])) if (alpha > 0).any() else 1.0
    shade = np.clip(light / max(middle, 1.0), 0.72, 1.18)
    painted = pixels * (1.0 - alpha[..., None]) + colour * shade * alpha[..., None]
    return Image.fromarray(np.clip(painted, 0, 255).astype(np.uint8), mode="RGB")

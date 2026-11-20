"""Seasonal phytoplankton blooms and the risk of a toxic one.

Read from a saved world's solved seasons and annual ocean fields, like the
rest of the weather year (world/weather_year.py); nothing is written beside
the world. Research, sources and approximations:
docs/scientific-evidence/ice-blooms-craters-2026-11-06/README.md.

A bloom needs light and nutrients at once, and the sea's year keeps them
apart. A small nutrient-light model is run through the year, cell by cell:

* **Mixing.** Windy, cooling water mixes deep, as winter seas do; water
  warming toward its summer peak stratifies. The mixing depth runs from a
  shallow summer layer to a deep winter one.
* **Nutrients** are fed by that mixing (deep water entrained into the
  surface), by upwelling (the saved cool sea-surface anomaly) and by river
  mouths (the saved discharge, spread along the coast), and used up by the
  bloom itself.
* **Light** is the season's sun, dimmed under sea ice and in a deep mixed
  layer, where a cell spends too little time near the surface to grow
  (Sverdrup 1953's critical depth, read here as a simple ratio).
* **Growth** doubles about every 10 °C (Eppley 1972) and slows as the
  nutrients run low.

So a temperate sea blooms in spring when the water first stratifies under a
rising sun over the winter's nutrients, dims through summer once they are
spent, and may bloom again in autumn; upwelling coasts and river mouths stay
productive; the tropical open ocean, always stratified, stays poor.

A **toxic-bloom risk** is where a bloom meets warm, stratified, calm water
rich in nutrients, the conditions harmful algal blooms favour (Anderson et
al. 2002; Paerl and Huisman 2008). It is a risk index, never a species or a
toxin prediction.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List

import numpy as np

from .sea_ice_year import CYCLE_STEPS, _bracket

#: How many years the nutrients are run for before the last is kept.
SPINUP_YEARS = 3
#: The mixed layer's depth range, metres, and the depth below which light
#: limits growth (a fixed critical-depth ratio, an approximation).
MIXED_LAYER_M = (20.0, 250.0)
CRITICAL_DEPTH_M = 60.0
#: Eppley (1972): growth rises as exp(0.0633 T).
EPPLEY_PER_C = 0.0633
REFERENCE_C = 20.0
#: Nutrient supply per step from mixing, upwelling and river mouths, the
#: half-saturation of growth, and how much a full bloom uses per step.
MIX_SUPPLY = 0.25
UPWELLING_SUPPLY = 0.5
RIVER_SUPPLY = 0.35
HALF_SATURATION = 0.3
#: The cool sea-surface anomaly, °C, at which upwelling starts to feed the
#: surface, and the further cooling at which it feeds it fully.
UPWELLING_ONSET_C = 0.3
UPWELLING_FULL_C = 3.5
#: Wind stirs the surface less the warmer it is: a warm sea's thermocline
#: holds. Wind mixing fades from full at the first temperature to none at
#: the second, °C.
WIND_MIX_FADE_C = (15.0, 25.0)
UPTAKE = 0.5
#: Production at which the bloom index reads 1.
FULL_BLOOM = 0.6
#: Toxic-bloom risk: the warmth it starts and saturates at, °C, and the
#: wind above which the water is too stirred for it.
TOXIC_WARM_C = (16.0, 24.0)
CALM_WIND_MS = 12.0

#: Bloom events: the boxes the sea is searched in, degrees, the index a box
#: must reach, and how many events a year are kept.
EVENT_BOX_DEG = (10.0, 15.0)
EVENT_INDEX = 0.75
TOXIC_EVENT_RISK = 0.5
MAX_EVENTS = 40


def light(year, phase: float) -> np.ndarray:
    """The season's relative sunlight on the sea, 0 to 1."""
    from .orbit import solar_declination
    if year.orbit.get("illumination_mode") == "fixed":
        longitude = -180 + (np.arange(year.shape[1]) + .5) * 360 / year.shape[1]
        a = np.deg2rad(year.latitude_deg[:, None])
        b = np.deg2rad(year.orbit["substellar_lat_deg"])
        return np.maximum(0., np.sin(a) * np.sin(b) + np.cos(a) * np.cos(b) * np.cos(
            np.deg2rad(longitude - year.orbit["substellar_lon_deg"])))
    dec = solar_declination(year.obliquity_deg, phase)
    return np.maximum(0., np.cos(np.deg2rad(year.latitude_deg[:, None]) - dec)) + np.zeros(year.shape)


def _supplies(year):
    """Upwelling and river supply, 0 to 1, from the annual saved fields."""
    from .year_diagnostics import blur
    d = year.diagnostics
    # A cool anomaly of under a few tenths of a degree is the circulation's
    # noise, not water drawn up from below.
    cool = -np.nan_to_num(d.get("sst_anomaly", np.zeros(year.shape)))
    upwelling = np.clip((cool - UPWELLING_ONSET_C) / UPWELLING_FULL_C, 0.0, 1.0)
    runoff = np.nan_to_num(d.get("discharge_mean_m3s", np.zeros(year.shape)))
    rivers = np.clip(blur(np.log1p(np.maximum(runoff, 0.0)), 5) / 8.0, 0.0, 1.0)
    return upwelling, rivers


def cycle(year) -> Dict[str, Any]:
    """The year’s bloom, nutrient and risk indices at each seasonal step."""
    if year.blooms is not None:
        return year.blooms
    from .sea_ice_year import concentration
    from .weather_year import blended_field
    phases = [(k + 1) / CYCLE_STEPS for k in range(CYCLE_STEPS)]
    temperatures = np.stack([blended_field(year, "temperature", p) for p in phases])
    winds = np.stack([np.hypot(blended_field(year, "wind_u", p),
                               blended_field(year, "wind_v", p)) for p in phases])
    temperatures = np.nan_to_num(temperatures, nan=0.0)
    winds = np.nan_to_num(winds, nan=0.0)
    warmest = temperatures.max(axis=0)
    upwelling, rivers = _supplies(year)
    sea = ~year.land
    nutrients = np.full(year.shape, 0.5)
    bloom = np.zeros((CYCLE_STEPS,) + year.shape, dtype=np.float16)
    toxic = np.zeros_like(bloom)
    available = np.zeros_like(bloom)
    for year_index in range(SPINUP_YEARS):
        for k, phase in enumerate(phases):
            t, wind = temperatures[k], winds[k]
            stirred = np.clip(wind / 14.0, 0, 1) * np.clip(
                (WIND_MIX_FADE_C[1] - t) / (WIND_MIX_FADE_C[1] - WIND_MIX_FADE_C[0]), 0, 1)
            mix = np.clip(0.4 * stirred + 0.6 * np.clip((warmest - t) / 6.0, 0, 1), 0.0, 1.0)
            depth = MIXED_LAYER_M[0] + (MIXED_LAYER_M[1] - MIXED_LAYER_M[0]) * mix
            lit = light(year, phase) * (1.0 - 0.9 * concentration(year, phase))
            lit = lit * np.minimum(1.0, CRITICAL_DEPTH_M / depth)
            warm = np.where(t > year.freezing_onset_c,
                            np.exp(EPPLEY_PER_C * (t - REFERENCE_C)), 0.0)
            supply = np.clip(MIX_SUPPLY * mix + UPWELLING_SUPPLY * upwelling
                             + RIVER_SUPPLY * rivers, 0.0, 1.0)
            nutrients = nutrients + supply * (1.0 - nutrients)
            production = lit * np.minimum(warm, 1.6) * nutrients / (nutrients + HALF_SATURATION)
            # A bloom cannot use more than the water holds.
            production = np.minimum(production, nutrients / UPTAKE)
            nutrients = np.clip(nutrients - UPTAKE * production, 0.0, 1.0)
            if year_index == SPINUP_YEARS - 1:
                index = np.clip(production / FULL_BLOOM, 0.0, 1.0)
                warmth = np.clip((t - TOXIC_WARM_C[0]) / (TOXIC_WARM_C[1] - TOXIC_WARM_C[0]), 0, 1)
                calm = 1.0 - np.clip(wind / CALM_WIND_MS, 0.0, 1.0)
                rich = np.clip(0.25 + rivers + 0.5 * upwelling, 0.0, 1.0)
                risk = np.sqrt(index) * warmth * (1.0 - mix) * (0.5 + 0.5 * calm) * rich
                available[k] = np.where(sea, nutrients, 0.0)
                bloom[k] = np.where(sea, index, 0.0)
                toxic[k] = np.where(sea, np.clip(risk, 0.0, 1.0), 0.0)
    year.blooms = {"bloom": bloom, "toxic": toxic, "nutrients": available}
    return year.blooms


def _at(year, key: str, phase: float) -> np.ndarray:
    held = cycle(year)[key]
    low, high, weight = _bracket(phase)
    values = ((1.0 - weight) * held[low].astype(np.float32)
              + weight * held[high].astype(np.float32))
    return np.where(year.land, np.nan, values)


def bloom_index(year, phase: float) -> np.ndarray:
    return _at(year, "bloom", phase)


def nutrient_index(year, phase: float) -> np.ndarray:
    """Relative dissolved nutrients remaining after that step's uptake."""
    return _at(year, "nutrients", phase)


def toxic_risk(year, phase: float) -> np.ndarray:
    return _at(year, "toxic", phase)


def sample_blooms(year, clock, rng: np.random.Generator) -> List[Dict[str, Any]]:
    """This year's notable blooms: each a run of steps in which a patch of
    sea reaches the bloom index, centred on its peak. The weather seed
    nudges where the threshold falls and when each bloom starts, so years
    differ the way real ones do."""
    from .weather_events import _latlon_of
    held = cycle(year)
    bloom = held["bloom"].astype(np.float32)
    toxic = held["toxic"].astype(np.float32)
    height, width = year.shape
    box_rows = max(1, int(round(height * EVENT_BOX_DEG[0] / 180.0)))
    box_cols = max(1, int(round(width * EVENT_BOX_DEG[1] / 360.0)))
    step_days = clock.year_days / CYCLE_STEPS
    events = []
    for r0 in range(0, height, box_rows):
        for c0 in range(0, width, box_cols):
            block = bloom[:, r0:r0 + box_rows, c0:c0 + box_cols]
            sea = ~year.land[r0:r0 + box_rows, c0:c0 + box_cols]
            if sea.sum() < max(2, sea.size // 4):
                continue
            peak = np.where(sea, block, 0.0).reshape(CYCLE_STEPS, -1).max(axis=1)
            threshold = EVENT_INDEX + float(rng.normal(0.0, 0.05))
            on = peak >= threshold
            if not on.any():
                continue
            if on.all():
                runs = [(int(np.argmax(peak)), CYCLE_STEPS)]
            else:
                # Runs of steps above the threshold, round the year's end.
                start = int(np.argmin(on))
                runs, k = [], 0
                while k < CYCLE_STEPS:
                    i = (start + k) % CYCLE_STEPS
                    if on[i]:
                        length = 0
                        while length < CYCLE_STEPS and on[(i + length) % CYCLE_STEPS]:
                            length += 1
                        runs.append((i, length))
                        k += length
                    else:
                        k += 1
            for first, length in runs:
                steps = [(first + j) % CYCLE_STEPS for j in range(length)]
                best = max(steps, key=lambda s: peak[s])
                flat = int(np.argmax(np.where(sea, block[best], -1.0)))
                row, col = divmod(flat, sea.shape[1])
                lat, lon = _latlon_of(year, r0 + row, c0 + col)
                patch = np.where(sea, block[best], 0.0) >= 0.5 * peak[best]
                cell_deg = 180.0 / height
                radius = math.sqrt(max(1, int(patch.sum())) / math.pi) * cell_deg
                risk = float(np.where(sea, toxic[steps, r0:r0 + box_rows, c0:c0 + box_cols],
                                      0.0).max())
                day = (clock.day_for_phase(first / CYCLE_STEPS)
                       + rng.uniform(-0.3, 0.3) * step_days) % clock.year_days
                events.append({"kind": "bloom", "toxic": risk >= TOXIC_EVENT_RISK,
                               "start_day": round(day, 2), "days": round(length * step_days, 1),
                               "lat": round(lat, 2), "lon": round(lon, 2),
                               "radius_deg": round(min(radius, EVENT_BOX_DEG[0]), 2),
                               "peak": round(float(peak[best]), 2),
                               "toxic_risk": round(risk, 2),
                               "_score": float(peak[best]) * radius ** 2 * rng.uniform(0.7, 1.3)})
    # The strongest and widest, with a seeded hand in which of the many
    # equal ones a year shows.
    events.sort(key=lambda row: -row["_score"])
    for row in events:
        del row["_score"]
    return sorted(events[:MAX_EVENTS], key=lambda row: row["start_day"])

"""A world's impact history: the craters its sky has left, and what is left of them.

Read from a saved world; nothing here is written beside it or changes its
ground (the Sculptor's Crater tool can stamp one of these craters as an
ordinary edit). Research, sources and approximations:
docs/scientific-evidence/ice-blooms-craters-2026-11-06/README.md.

How many craters, and how big:

* **Production.** The size-frequency shape is Neukum's lunar production
  function (Neukum, Ivanov and Hartmann 2001, Table 1: an 11th-degree
  polynomial in log diameter, valid from 10 m to 300 km), and the rate
  through time his lunar chronology, N(1 km) = 5.44e-14 (exp(6.93 T) - 1)
  + 8.38e-4 T per square kilometre for T in billions of years: steady for
  the last three billion years, steeply heavier before. The Moon's numbers
  are moved to the world: craters on a heavier world are smaller for the
  same impactor (diameter as gravity to the -0.22, the gravity-regime
  pi-scaling of Schmidt and Housen 1987), and the flux is calibrated so an
  Earth-gravity world forms craters of 20 km and wider at Earth's measured
  rate (Grieve and Shoemaker 1994).
* **The air** breaks small impactors up before they reach the ground, so a
  thick atmosphere leaves few small craters: a smooth cut-off at a diameter
  that grows with the column of air over the ground, its pressure over its
  gravity (about 0.25 km on Earth, an approximation; Venus, with about a
  hundred times Earth's column, has almost no craters under a few km).
* **Erosion and burial** wear a crater down: its bowl lasts about its depth
  over the local denudation rate, which rises with rain, relief and the
  world's erosion strength; its ring structure lasts a few times longer
  (a dissected astrobleme such as Vredefort). Depth follows Pike's simple
  and complex crater laws as the Crater tool shapes them (world/craters.py).
* **The sea** hides and recycles its craters: a crater forms on the sea
  floor only where the water is shallow enough for the impactor to reach
  it (here, a crater wider than five times the water depth), and the ocean
  floor is subducted within a couple of hundred million years.

Each crater has a diameter, an age and a state: **fresh** (its bowl and
rim stand), **worn** (the bowl is filling, the rim is low) or **eroded**
(only the ring structure is left), and whether it lies under the sea. The
history is drawn from the world's own seed, so a world always has the same
one.
"""

from __future__ import annotations

import math
import os
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

HISTORY_VERSION = 2

#: Neukum, Ivanov and Hartmann (2001) lunar production function, Table 1:
#: log10 N(>D) = sum a_n (log10 D)^n, N per km^2, D in km.
NEUKUM_2001 = (-3.0876, -3.557528, 0.781027, 1.021521, -0.156012, -0.444058,
               0.019977, 0.086850, -0.005874, -0.006809, 8.25e-4, 5.54e-5)
#: Neukum's lunar chronology: N(1 km) per km^2 after T billion years.
CHRONOLOGY = (5.44e-14, 6.93, 8.38e-4)
#: The Moon's surface gravity, m/s^2, and the gravity-regime exponent of
#: crater diameter.
MOON_GRAVITY_MS2 = 1.62
GRAVITY_EXPONENT = -0.22
#: Earth's measured rate of craters 20 km and wider, per km^2 per year
#: (Grieve and Shoemaker 1994, 5.6 +/- 2.8 e-15), which the flux is
#: calibrated to at Earth's gravity (see FLUX_OVER_MOON below).
EARTH_RATE_20KM = 5.6e-15
EARTH_GRAVITY_MS2 = 9.80665
#: The atmosphere's cut-off diameter under one Earth column of air, km.
AIR_CUTOFF_KM = 0.25
#: The oldest a surface's record reaches, million years: the age of the
#: oldest continental crust on land, and of the oldest ocean floor at sea.
LAND_RECORD_MYR = 4000.0
SEA_FLOOR_RECORD_MYR = 180.0
#: Denudation, metres per million years: a floor, and how rain and relief
#: raise it (an approximation of global denudation rates of tens of metres
#: per million years, a few on old shields).
DENUDATION_FLOOR = 2.0
DENUDATION_WET = 40.0
#: Sediment burial at sea, metres per million years (pelagic rates are a
#: few to tens).
SEA_BURIAL = 10.0
#: How many bowl lifetimes the ring structure outlasts the bowl.
STRUCTURE_LIFETIMES = 3.0
#: A fresh crater has lived under this share of its bowl's lifetime.
FRESH_SHARE = 0.25
#: A crater forms on the sea floor only when wider than this many times the
#: water's depth (an approximation of the impactor reaching the floor).
SEA_FLOOR_DEPTH_RATIO = 5.0
#: The craters counted: from this diameter, km, in bins of this ratio, to
#: the largest the production function holds.
SMALLEST_KM = 1.0
BIN_RATIO = math.sqrt(2.0)
LARGEST_KM = 300.0
#: Each size class is sampled at most this many times; its count is the
#: drawn number all the same.
MAX_SAMPLED_PER_BIN = 1500
#: How many craters the history lists, largest first.
LISTED = 400

#: The size and age classes of the history's table.
SIZE_CLASSES = ((1.0, 10.0), (10.0, 100.0), (100.0, math.inf))
AGE_CLASSES_MYR = ((0.0, 10.0), (10.0, 100.0), (100.0, 1000.0), (1000.0, math.inf))

STATES = ("fresh", "worn", "eroded")


def lunar_cumulative(diameter_km) -> np.ndarray:
    """Neukum's N(>D) per km^2 for the reference lunar surface."""
    x = np.log10(np.asarray(diameter_km, dtype=float))
    total = np.zeros_like(x)
    for power, coefficient in enumerate(NEUKUM_2001):
        total = total + coefficient * x ** power
    return np.power(10.0, total)


def chronology(age_gyr) -> np.ndarray:
    """Neukum's N(1 km) per km^2 accumulated over ``age_gyr`` billion years."""
    a, b, c = CHRONOLOGY
    t = np.asarray(age_gyr, dtype=float)
    return a * (np.exp(b * t) - 1.0) + c * t


def size_scale(gravity_ms2: float) -> float:
    """How much smaller this world's craters are than the Moon's for the
    same impactor."""
    return (max(gravity_ms2, 0.1) / MOON_GRAVITY_MS2) ** GRAVITY_EXPONENT


def _flux_over_moon() -> float:
    """A planet's impact flux per area over the Moon's: the factor that
    gives an Earth-gravity world Grieve and Shoemaker's rate of craters of
    20 km and wider today."""
    moon_equivalent = 20.0 / size_scale(EARTH_GRAVITY_MS2)
    lunar_rate = (CHRONOLOGY[2] / 1e9 * float(lunar_cumulative(moon_equivalent))
                  / float(lunar_cumulative(1.0)))
    return EARTH_RATE_20KM / lunar_rate


def production(diameter_km, gravity_ms2: float) -> np.ndarray:
    """N(>D) per km^2 per unit of N(1 km) chronology, on this world."""
    moon_equivalent = np.asarray(diameter_km, dtype=float) / size_scale(gravity_ms2)
    moon_equivalent = np.clip(moon_equivalent, 0.01, LARGEST_KM)
    return FLUX_OVER_MOON * lunar_cumulative(moon_equivalent) / lunar_cumulative(1.0)


FLUX_OVER_MOON = _flux_over_moon()


def air_cutoff_km(pressure_bar: float, gravity_ms2: float) -> float:
    """The diameter below which the air stops most impactors."""
    column = max(pressure_bar, 0.0) * 9.80665 / max(gravity_ms2, 0.1)
    return AIR_CUTOFF_KM * column


def air_survival(diameter_km, cutoff_km: float) -> np.ndarray:
    if cutoff_km <= 0:
        return np.ones_like(np.asarray(diameter_km, dtype=float))
    return np.exp(-(cutoff_km / np.asarray(diameter_km, dtype=float)) ** 2)


def depth_m(diameter_km, gravity_ms2: float) -> np.ndarray:
    """A fresh crater's depth, metres: Pike's simple and complex laws as
    the Crater tool shapes them (world/craters.py)."""
    from .craters import (COMPLEX_DEPTH_POWER, MAX_IMPACT_DEPTH_M, SIMPLE_DEPTH,
                          transition_km)
    d = np.asarray(diameter_km, dtype=float)
    transition = transition_km(gravity_ms2)
    simple = SIMPLE_DEPTH * d * 1000.0
    complex_ = SIMPLE_DEPTH * transition * 1000.0 * np.power(
        np.maximum(d / transition, 1.0), COMPLEX_DEPTH_POWER)
    return np.minimum(np.where(d <= transition, simple, complex_), MAX_IMPACT_DEPTH_M)


def _relief(elevation: np.ndarray) -> np.ndarray:
    """Local relief, metres: the spread of heights over a cell's neighbours."""
    stack = [np.roll(elevation, shift, axis=1) for shift in (-1, 0, 1)]
    stack = np.stack(stack)
    up = np.concatenate([stack[:, :1], stack[:, :-1]], axis=1)
    down = np.concatenate([stack[:, 1:], stack[:, -1:]], axis=1)
    every = np.concatenate([stack, up, down])
    return every.max(axis=0) - every.min(axis=0)


def denudation(precip_mm, relief_m, erosion_strength: float) -> np.ndarray:
    """Metres a million years the ground wears down by."""
    wet = np.sqrt(np.clip(np.asarray(precip_mm, dtype=float) / 1000.0, 0.0, 3.0))
    rough = 0.3 + np.clip(np.asarray(relief_m, dtype=float) / 1000.0, 0.0, 2.0)
    return np.maximum(erosion_strength, 0.05) * (DENUDATION_FLOOR + DENUDATION_WET * wet * rough)


def _sample_ages(rng: np.random.Generator, lifetime_myr: np.ndarray) -> np.ndarray:
    """Ages, million years, each under its own lifetime, drawn from the
    chronology's rate (steady lately, heavier in the deep past)."""
    table_gyr = np.linspace(0.0, 4.5, 901)
    table_n = chronology(table_gyr)
    reach = np.interp(lifetime_myr / 1000.0, table_gyr, table_n)
    return 1000.0 * np.interp(rng.uniform(0.0, 1.0, lifetime_myr.size) * reach,
                              table_n, table_gyr)


def history_from(fields: Mapping[str, np.ndarray], *, seed: int, radius_km: float,
                 gravity_ms2: float, pressure_bar: float,
                 erosion_strength: float) -> Dict[str, Any]:
    """The impact history of a world's saved fields."""
    elevation = np.asarray(fields["elevation"], dtype=float)
    land = np.asarray(fields["land"], dtype=bool)
    height, width = land.shape
    precip = np.asarray(fields.get("precip_annual", np.full(land.shape, 700.0)), dtype=float)
    lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    area = ((radius_km ** 2) * (2 * math.pi / width) * (math.pi / height)
            * np.cos(np.deg2rad(lat)))[:, None] * np.ones((1, width))
    wear = np.where(land, denudation(precip, _relief(elevation), erosion_strength), SEA_BURIAL)
    water_km = np.where(land, 0.0, np.maximum(-elevation, 0.0) / 1000.0)
    record = np.where(land, LAND_RECORD_MYR, SEA_FLOOR_RECORD_MYR)
    cutoff = air_cutoff_km(pressure_bar, gravity_ms2)
    rng = np.random.default_rng([int(seed or 0) & 0xFFFFFFFF, 9137])

    edges = [SMALLEST_KM]
    while edges[-1] * BIN_RATIO <= LARGEST_KM * 1.0001:
        edges.append(edges[-1] * BIN_RATIO)
    craters: List[Dict[str, Any]] = []
    table = np.zeros((len(SIZE_CLASSES), len(AGE_CLASSES_MYR)), dtype=float)
    states = {name: 0.0 for name in STATES}
    total = sea_total = 0.0
    flat_area = area.ravel()
    for low, high in zip(edges[:-1], edges[1:]):
        middle = math.sqrt(low * high)
        share = float(production(low, gravity_ms2) - production(high, gravity_ms2))
        bowl = depth_m(middle, gravity_ms2) / wear
        lifetime = np.minimum(STRUCTURE_LIFETIMES * bowl, record)
        reaches = land | (middle >= SEA_FLOOR_DEPTH_RATIO * water_km)
        expected = (area * share * chronology(lifetime / 1000.0)
                    * float(air_survival(middle, cutoff)) * reaches)
        mean = float(expected.sum())
        if mean <= 0:
            continue
        count = int(rng.poisson(mean))
        if count == 0:
            continue
        drawn = min(count, MAX_SAMPLED_PER_BIN)
        weight = count / drawn
        flat = expected.ravel()
        cells = rng.choice(flat.size, size=drawn, p=flat / flat.sum())
        u = rng.uniform(0.0, 1.0, drawn)
        # Diameters within the bin follow the production's own slope there.
        ratio = float(production(low, gravity_ms2)) / max(float(production(high, gravity_ms2)), 1e-30)
        slope = max(math.log(ratio) / math.log(high / low), 0.5)
        diameters = low * np.power(1.0 - u * (1.0 - (high / low) ** -slope), -1.0 / slope)
        ages = _sample_ages(rng, lifetime.ravel()[cells])
        bowls = bowl.ravel()[cells]
        fresh_depth = depth_m(diameters, gravity_ms2)
        rows, cols = np.divmod(cells, width)
        for index in range(drawn):
            age = float(ages[index])
            state = ("fresh" if age < FRESH_SHARE * bowls[index]
                     else "worn" if age < bowls[index] else "eroded")
            states[state] += weight
            size_class = next(i for i, (a, b) in enumerate(SIZE_CLASSES) if a <= diameters[index] < b)
            age_class = next(i for i, (a, b) in enumerate(AGE_CLASSES_MYR) if a <= age < b)
            table[size_class, age_class] += weight
            at_sea = not bool(land[rows[index], cols[index]])
            total += weight
            sea_total += weight if at_sea else 0.0
            # A place within its cell, so neighbours do not stack.
            r = rows[index] + rng.uniform(0.0, 1.0)
            c = cols[index] + rng.uniform(0.0, 1.0)
            remaining = max(0., 1. - age / max(float(bowls[index]), 1e-12))
            # Relative optical scenario for exposed bright ejecta. The bowl
            # lifetime already reflects regional erosion and relief. Half of
            # the contrast fades by the end of the fresh morphology stage.
            contrast = 0. if at_sea else 2. ** (-age / max(FRESH_SHARE * float(bowls[index]), 1e-12))
            craters.append({
                "remaining_depth_m": round(float(fresh_depth[index]) * remaining, 2),
                "exposed_ejecta_contrast": round(contrast, 5),
                "lat": round(float(90.0 - r * 180.0 / height), 3),
                "lon": round(float(c * 360.0 / width - 180.0), 3),
                "diameter_km": round(float(diameters[index]), 2),
                "age_myr": round(age, 2 if age < 10 else 1 if age < 1000 else 0),
                "state": state, "sea": at_sea,
            })
    craters.sort(key=lambda row: -row["diameter_km"])
    craters = craters[:LISTED]
    for index, row in enumerate(craters):
        row["id"] = f"impact-{index + 1}"
    land_area = float(area[land].sum()) or 1.0
    return {
        "version": HISTORY_VERSION,
        "craters": craters,
        "counted_from_km": SMALLEST_KM,
        "total": int(round(total)),
        "under_sea": int(round(sea_total)),
        "per_million_km2_land": round(1e6 * (total - sea_total) / land_area, 2),
        "states": {name: int(round(value)) for name, value in states.items()},
        "table": {
            "sizes": [[a, None if math.isinf(b) else b] for a, b in SIZE_CLASSES],
            "ages_myr": [[a, None if math.isinf(b) else b] for a, b in AGE_CLASSES_MYR],
            "counts": [[int(round(v)) for v in row] for row in table],
        },
        "air_cutoff_km": round(cutoff, 3),
        "rate_20km_per_myr": round(float(production(20.0, gravity_ms2)) * CHRONOLOGY[2]
                                   / 1000.0 * float(area.sum()), 3),
        "planet": {"gravity_ms2": round(gravity_ms2, 3), "pressure_bar": round(pressure_bar, 3),
                   "erosion_strength": round(erosion_strength, 3)},
    }


@lru_cache(maxsize=4)
def _cached(path: str, stamp: tuple) -> Dict[str, Any]:
    world_dir = os.path.dirname(path)
    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}))
    with np.load(path, allow_pickle=False) as data:
        fields = {key: np.asarray(data[key]) for key in ("elevation", "land", "precip_annual")
                  if key in data.files}
    if "elevation" not in fields or "land" not in fields:
        raise LookupError("This world has no saved ground to read an impact history from")
    from .craters import world_gravity_ms2
    out = history_from(fields, seed=int(cfg.seed or 0), radius_km=float(cfg.radius_km),
                       gravity_ms2=world_gravity_ms2(world_dir),
                       pressure_bar=float(getattr(cfg, "surface_pressure_bar", 1.0)),
                       erosion_strength=float(getattr(cfg, "erosion_strength", 1.0)))
    out["simple_complex_km"] = round(_transition(world_dir), 2)
    return out


def _transition(world_dir: str) -> float:
    from .craters import transition_km, world_gravity_ms2
    return transition_km(world_gravity_ms2(world_dir))


def impact_history(world_dir: str) -> Dict[str, Any]:
    """The world's impact history, cached until its saved fields change."""
    path = os.path.realpath(os.path.join(world_dir, "world_data.npz"))
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")
    from .freshness import input_stamp
    stamp = input_stamp(os.path.dirname(path), ("world_data.npz", "world_config.json"))
    return _cached(path, stamp)


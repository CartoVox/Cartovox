"""Water held in the soil from one season to the next.

The climate is solved season by season in parallel, each season on its own,
so nothing it returns knows that a wet winter can carry a dry summer or that
a dry winter costs a monsoon nothing. This is the water balance Thornthwaite
and Mather (1955, Publications in Climatology 8:1) drew up for exactly that,
run after the climate on its seasonal samples in order: a bucket of soil
water per cell, filled by rain and snowmelt, drawn down by evaporation, and
cycled through the year until the annual cycle repeats.

* **Demand** is Thornthwaite's (1948, Geographical Review 38:55-94) potential
  evapotranspiration, from each season's temperature and the length of its
  day, with Willmott, Rowe and Mintz's (1985, J. Climatology 5:589-606) form
  above 26.5 °C. It is a temperature index and under-reads the hot desert's
  demand (where Penman reads more), one reason the biomes' dry line stays
  Köppen's (world/biomes.py).
* **Supply** is the season's rain plus the snow that melts in it, with the
  same rain-snow partition, degree-day melt and minimum climatological snow
  store as the hydrology (world/snow_cycle.py), so the snow that feeds the
  soil is the snow the rivers carry.
* **The bucket** holds a field capacity of :data:`FIELD_CAPACITY_MM` (the
  standard 150 mm of Manabe 1969 and of Thornthwaite and Mather's tables for
  moderately deep-rooted cover). The soil depth CartoVox estimates is read
  from the biomes this balance feeds, so it cannot set the capacity they are
  read from; every cell holds the standard bucket. Water beyond capacity is
  the season's surplus, the bucket's overflow; in a drying season the store
  falls as ``S exp(-(PET - P) / C)`` (Thornthwaite and Mather's accumulated
  potential water loss), and what evaporation could not take is the deficit.

Each season is run as :data:`STEPS_PER_SEASON` equal steps (months, for four
seasons). The year starts from the store it would return to if the bucket
never overflowed (:func:`_periodic_start`) and repeats until the store at its
end is within :data:`SETTLE_MM` of its start everywhere, which takes one or
two years. It runs on land cells only, vectorised: a small fraction of the
climate (docs/scientific-evidence/soil-water-2026-10-16).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Tuple

import numpy as np

MODEL_VERSION = 1
#: Plant-available water a soil holds at field capacity, mm.
FIELD_CAPACITY_MM = 150.0
#: Each season is run as this many equal steps: months, for four seasons.
STEPS_PER_SEASON = 3
#: The annual cycle has settled when no cell's end-of-year store moves more.
SETTLE_MM = 0.5
#: Years the cycle may take to settle; a few suffice.
MAX_YEARS = 20
#: Thornthwaite's monthly rate is for 30 days of 12 hours of daylight.
THORNTHWAITE_MONTH_DAYS = 30.0
#: Above this, Thornthwaite's power law is replaced by Willmott et al.'s.
THORNTHWAITE_HOT_C = 26.5
#: Willmott et al.'s quadratic peaks here; hotter air is read as this.
THORNTHWAITE_PEAK_C = 37.5


@dataclass(frozen=True)
class SoilWater:
    """One settled year of the soil-water balance, season by season.

    Held on land cells only: every seasonal array is ``(season, land cell)``
    in float32, in mm over the season (``storage_fraction`` is the season's
    mean store over field capacity), in the order of ``land``'s true cells;
    the readers below spread them onto the grid, zero at sea. ``years`` is
    how many cycles the year took to settle.
    """

    season_names: Tuple[str, ...]
    capacity_mm: float
    land: np.ndarray
    pet_mm: np.ndarray
    aet_mm: np.ndarray
    deficit_mm: np.ndarray
    surplus_mm: np.ndarray
    storage_fraction: np.ndarray
    warmest_season: np.ndarray
    coldest_season: np.ndarray
    years: int

    def on_grid(self, values, fill=0.0):
        """Land-cell values spread onto the grid."""
        out = np.full(self.land.shape, fill, dtype=float)
        out[self.land] = values
        return out

    def season(self, quantity, index):
        """One season's ``quantity`` (an attribute name) on the grid."""
        return self.on_grid(getattr(self, quantity)[index])

    @property
    def annual_pet_mm(self):
        return self.on_grid(self.pet_mm.sum(axis=0, dtype=float))

    @property
    def annual_aet_mm(self):
        return self.on_grid(self.aet_mm.sum(axis=0, dtype=float))

    @property
    def annual_deficit_mm(self):
        return self.on_grid(self.deficit_mm.sum(axis=0, dtype=float))

    @property
    def annual_surplus_mm(self):
        return self.on_grid(self.surplus_mm.sum(axis=0, dtype=float))

    def _at(self, values, season):
        return np.take_along_axis(values, season[None].astype(np.int64), axis=0)[0]

    @property
    def summer_deficit_share(self):
        """The share of the warmest season's demand its soil cannot meet."""
        pet = self._at(self.pet_mm, self.warmest_season).astype(float)
        deficit = self._at(self.deficit_mm, self.warmest_season)
        return self.on_grid(np.divide(deficit, pet, out=np.zeros_like(pet),
                                      where=pet > 1e-6))

    @property
    def winter_storage(self):
        """The coldest season's mean store, as a share of field capacity."""
        return self.on_grid(self._at(self.storage_fraction, self.coldest_season))

    @property
    def evaporative_fraction(self):
        """Actual over potential evapotranspiration for the year, 0 to 1.

        1 where the year has no demand at all, and at sea: nothing goes
        unmet."""
        pet = self.pet_mm.sum(axis=0, dtype=float)
        aet = self.aet_mm.sum(axis=0, dtype=float)
        return self.on_grid(np.divide(aet, pet, out=np.ones_like(pet), where=pet > 1e-6),
                            fill=1.0)


def daylight_factor(lat_deg, declination_deg):
    """Hours of daylight over 12, Thornthwaite's day-length correction.

    From the sunset hour angle at the season's declination: 0 in polar
    night, 2 in polar day."""
    lat = np.deg2rad(np.asarray(lat_deg, dtype=float))
    decl = np.deg2rad(float(declination_deg))
    cos_hour = np.clip(-np.tan(lat) * np.tan(decl), -1.0, 1.0)
    return 2.0 * np.arccos(cos_hour) / np.pi


def thornthwaite_pet(temperature, weights, daylight, season_days):
    """Potential evapotranspiration in each season, mm.

    ``temperature`` and ``daylight`` are ``(season, ...)``; ``weights`` the
    seasons' shares of the year and ``season_days`` their lengths in Earth
    days. The heat index sums twelve months; with fewer seasons each stands
    for its share of twelve.
    """
    t = np.maximum(np.asarray(temperature, dtype=float), 0.0)
    w = np.asarray(weights, dtype=float).reshape((-1,) + (1,) * (t.ndim - 1))
    heat = 12.0 * np.sum(w * (t / 5.0) ** 1.514, axis=0)
    exponent = (6.75e-7 * heat ** 3 - 7.71e-5 * heat ** 2
                + 1.792e-2 * heat + 0.49239)
    with np.errstate(divide="ignore", invalid="ignore"):
        cool = 16.0 * np.where(heat > 0.0, (10.0 * t / np.maximum(heat, 1e-9)), 0.0) ** exponent
    hot_t = np.minimum(t, THORNTHWAITE_PEAK_C)
    hot = -415.85 + 32.24 * hot_t - 0.43 * hot_t ** 2
    monthly = np.where(t >= THORNTHWAITE_HOT_C, hot, cool)
    monthly = np.where(t > 0.0, np.maximum(monthly, 0.0), 0.0)
    days = np.asarray(season_days, dtype=float).reshape(w.shape)
    return monthly * np.asarray(daylight, dtype=float) * days / THORNTHWAITE_MONTH_DAYS


def _periodic_start(water, capacity, steps):
    """The store the year would return to if the bucket never overflowed.

    Every step is affine in the store: a wetting step adds its water, a
    drying one multiplies by ``exp(water / C)``. Their composition over the
    year is ``S -> M S + B``, whose fixed point ``B / (1 - M)`` is where a
    soil that never fills settles; one that does fill is reset to capacity
    the first year it fills. Starting there, a year with a slow, near-balanced
    drawdown settles at once instead of after a century of cycles.
    """
    scale = np.ones_like(capacity)
    offset = np.zeros_like(capacity)
    for season in water:
        wet = season >= 0.0
        factor = np.where(wet, 1.0, np.exp(np.minimum(season, 0.0) / capacity)) ** steps
        added = np.where(wet, season * steps, 0.0)
        scale, offset = scale * factor, offset * factor + added
    with np.errstate(divide="ignore", invalid="ignore"):
        fixed = np.where(scale < 1.0 - 1e-9, offset / (1.0 - scale), capacity)
    return np.clip(np.where(np.isfinite(fixed), fixed, capacity), 0.0, capacity)


def bucket(liquid_mm, pet_mm, capacity_mm=FIELD_CAPACITY_MM, *,
           steps=STEPS_PER_SEASON, settle_mm=SETTLE_MM, max_years=MAX_YEARS):
    """Run the Thornthwaite-Mather bucket through the year until it repeats.

    ``liquid_mm`` and ``pet_mm`` are ``(season, cells...)`` depths over each
    season. Returns per-season ``(aet, deficit, surplus, mean storage)`` and
    the years it took.
    """
    liquid = np.maximum(np.asarray(liquid_mm, dtype=float), 0.0) / steps
    pet = np.maximum(np.asarray(pet_mm, dtype=float), 0.0) / steps
    capacity = np.broadcast_to(np.asarray(capacity_mm, dtype=float), liquid.shape[1:])
    capacity = np.maximum(capacity, 1e-6)
    seasons = liquid.shape[0]
    store = _periodic_start(liquid - pet, capacity, steps)
    aet = np.zeros_like(liquid)
    surplus = np.zeros_like(liquid)
    mean_store = np.zeros_like(liquid)
    years = 0
    # Per step a season grows the store by its water and decays it by the
    # drawdown, then spills what passes capacity: ``grown = S d + gain``,
    # ``S' = min(grown, C)``. Evaporation is what came in less what grew
    # (the demand itself when wetting), the spill the season's surplus.
    gain = np.maximum(liquid - pet, 0.0)
    decay = np.exp(np.minimum(liquid - pet, 0.0) / capacity)
    while True:
        years += 1
        start = store.copy()
        for index in range(seasons):
            spent = np.zeros_like(store)
            spilled = np.zeros_like(store)
            held = np.zeros_like(store)
            for _ in range(steps):
                grown = store * decay[index] + gain[index]
                after = np.minimum(grown, capacity)
                spent += liquid[index] + store - grown
                spilled += grown - after
                store = after
                held += store
            aet[index] = spent
            surplus[index] = spilled
            mean_store[index] = held / steps
        if np.max(np.abs(store - start), initial=0.0) <= settle_mm or years >= max_years:
            break
    deficit = np.maximum(pet * steps - aet, 0.0)
    return aet, deficit, surplus, mean_store / capacity, years


def _seasons(climate):
    """Names, rain rates (mm/year), temperatures and declinations by season.

    A climate without solved seasons (a synthetic one) is read as four
    seasons from its extremes: the coldest, the mean, the warmest and the
    mean again, with the cold and warm seasons' rain and the rest of the
    year's shared between the two between them, at no declination.
    """
    seasons = getattr(climate, "seasons", None)
    if seasons:
        names = tuple(seasons.keys())
        precip = np.stack([np.asarray(seasons[n]["precip_mm"], dtype=float) for n in names])
        temperature = np.stack([np.asarray(seasons[n]["temperature"], dtype=float)
                                for n in names])
        declination = [float(seasons[n].get("declination_deg", 0.0)) for n in names]
        return names, precip, temperature, declination
    annual = np.asarray(climate.precip_annual, dtype=float)
    cold = np.asarray(getattr(climate, "precip_cold_season", annual), dtype=float)
    warm = np.asarray(getattr(climate, "precip_warm_season", annual), dtype=float)
    between = np.maximum(2.0 * annual - 0.5 * (cold + warm), 0.0)
    t_ann = np.asarray(climate.temp_annual, dtype=float)
    temperature = np.stack([np.asarray(climate.temp_coldest, dtype=float), t_ann,
                            np.asarray(climate.temp_warmest, dtype=float), t_ann])
    return (SEASONS, np.stack([cold, between, warm, between]), temperature,
            [0.0] * len(SEASONS))


def season_inputs(grid, cfg, climate, land):
    """Each season's rain-and-melt and its evaporative demand on ``land``, mm in season.

    Arrays are ``(season, land cell)``; the season temperatures come back on
    the whole grid.
    """
    from .snow_cycle import minimum_snow_cycle
    names, precip, full_temperature, declination = _seasons(climate)
    precip, temperature = precip[:, land], full_temperature[:, land]
    weights = getattr(climate, "season_weights", None) if getattr(climate, "seasons", None) else None
    weights = np.asarray(weights if weights is not None
                         else np.full(len(names), 1.0 / len(names)), dtype=float)
    weights = weights / max(float(weights.sum()), 1e-9)
    durations = weights[:, None]
    # The hydrology's own partition and melt (world/hydrology.py), so the
    # soil is fed the snow the rivers carry.
    depth = np.maximum(precip, 0.0) * durations
    snow_fraction = np.clip((2.0 - temperature) / 6.0, 0.0, 1.0)
    snow = minimum_snow_cycle(
        depth * snow_fraction,
        np.maximum(temperature - float(cfg.snowmelt_base_temperature_c), 0.0)
        * float(cfg.snowmelt_factor_mm_c_day) * float(cfg.year_length_days) * durations)
    liquid = depth * (1.0 - snow_fraction) + snow.melt_mm
    # Demand runs on the clock: a season's length in Earth days.
    earth_days = float(cfg.year_length_days) * float(cfg.day_length_hours) / 24.0
    if getattr(cfg, "illumination_mode", "rotating") == "fixed":
        daylight = np.ones_like(temperature)
    else:
        lat = np.broadcast_to(grid.lat2d_deg, land.shape)[land]
        daylight = np.stack([daylight_factor(lat, value) for value in declination])
    pet = thornthwaite_pet(temperature, weights, daylight, earth_days * weights)
    return names, liquid, pet, full_temperature


def solve(grid, cfg, climate, land) -> SoilWater:
    """The settled soil-water year on ``land``."""
    land = np.asarray(land, dtype=bool)
    names, liquid, pet, temperature = season_inputs(grid, cfg, climate, land)
    aet, deficit, surplus, fraction, years = bucket(liquid, pet)
    compact = {key: np.asarray(value, dtype=np.float32) for key, value in (
        ("pet_mm", pet), ("aet_mm", aet), ("deficit_mm", deficit),
        ("surplus_mm", surplus), ("storage_fraction", fraction))}
    return SoilWater(season_names=names, capacity_mm=FIELD_CAPACITY_MM, land=land,
                     warmest_season=np.argmax(temperature, axis=0)[land].astype(np.int8),
                     coldest_season=np.argmin(temperature, axis=0)[land].astype(np.int8),
                     years=int(years), **compact)


# ---------------------------------------------------------------------------
# Saving the year
# ---------------------------------------------------------------------------
#: The year's totals, full resolution, whole millimetres.
ANNUAL_FIELDS = {
    "soil_water_pet_mm": "annual_pet_mm",
    "soil_water_aet_mm": "annual_aet_mm",
    "soil_water_deficit_mm": "annual_deficit_mm",
    "soil_water_surplus_mm": "annual_surplus_mm",
}
#: Each season's balance, at the seasonal frames' half resolution: whole
#: millimetres, and the store in 250ths of field capacity.
SEASONAL_QUANTITIES = {
    "aet_mm": "aet_mm", "deficit_mm": "deficit_mm",
    "surplus_mm": "surplus_mm", "storage": "storage_fraction",
}
STORAGE_STEPS = 250
VERSION_FIELD = "soil_water_model_version"
CAPACITY_FIELD = "soil_water_capacity_mm"
SEASONS = ("midwinter", "spring", "midsummer", "autumn")


def _whole_mm(values):
    return np.clip(np.rint(np.asarray(values, dtype=float)), 0, 65535).astype(np.uint16)


def export_fields(water: SoilWater) -> Dict[str, Any]:
    """The archive's soil-water fields."""
    from .grid_sampling import box_grid, compact_shape
    out: Dict[str, Any] = {
        VERSION_FIELD: np.asarray(MODEL_VERSION, dtype=np.int16),
        CAPACITY_FIELD: np.array([water.capacity_mm], dtype=np.float32),
    }
    for field, attribute in ANNUAL_FIELDS.items():
        out[field] = _whole_mm(getattr(water, attribute))
    # Land cells only: a coastal frame cell is its land's balance, not that
    # diluted by the sea beside it.
    frame = compact_shape(water.land.shape, 2)
    land_share = box_grid(water.land.astype(np.float32), frame)
    for index, name in enumerate(water.season_names):
        for suffix, attribute in SEASONAL_QUANTITIES.items():
            values = water.season(attribute, index)
            small = np.divide(box_grid(values, frame), land_share,
                              out=np.zeros(frame, dtype=np.float32), where=land_share > 0)
            if suffix == "storage":
                out[f"soil_water_{name}_storage"] = np.clip(
                    np.rint(small * STORAGE_STEPS), 0, STORAGE_STEPS).astype(np.uint8)
            else:
                out[f"soil_water_{name}_{suffix}"] = _whole_mm(small)
    return out


def seasonal_field_names():
    return tuple(f"soil_water_{season}_{suffix}"
                 for season in SEASONS for suffix in SEASONAL_QUANTITIES)


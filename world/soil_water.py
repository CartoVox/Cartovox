"""Water held in the soil from one season to the next.

The climate is solved season by season in parallel, each season on its own,
so nothing it returns knows that a wet winter can carry a dry summer or that
a dry winter costs a monsoon nothing. This is the water balance Thornthwaite
and Mather (1955, Publications in Climatology 8:1) drew up for exactly that,
run after the climate on its seasonal samples in order: a bucket of soil
water per cell, filled by rain and snowmelt, drawn down by evaporation, and
cycled through the year until the annual cycle repeats.

* **Demand** is Priestley and Taylor's (1972, Monthly Weather Review
  100:81-92) evaporation from a wet surface, ``alpha s / (s + gamma) Rn``
  with alpha 1.26, from each season's temperature and the net radiation of
  its sunlight (:func:`net_radiation`). The climate's land evaporation reads
  the same demand (``Climate._evaporative_demand``), so the soil and the air
  agree on what the air could take. Thornthwaite's (1948) temperature index,
  used before, read 4.4 mm a day over the rainforest, above the 3.6 mm
  measured over the Amazon (Shuttleworth 1988, Proc. R. Soc. Lond. B
  233:321-346), where a cloudy sky's net radiation sets the demand. The
  1.26 is open ground's; closed forest's coefficient is its own, lower in
  dry air (:func:`cover_alpha`), on the share of the ground the climate
  closes in forest (:func:`forest_share`). The climate's own reading stays
  open ground's.
* **Supply** is the season's rain plus the snow that melts in it, with the
  same rain-snow partition, degree-day melt and minimum climatological snow
  store as the hydrology (world/snow_cycle.py), so the snow that feeds the
  soil is the snow the rivers carry.
* **The bucket** holds a field capacity of :data:`FIELD_CAPACITY_MM` (the
  standard 150 mm of Manabe 1969 and of Thornthwaite and Mather's tables for
  moderately deep-rooted cover). The soil depth CartoVox estimates is read
  from the biomes this balance feeds, so it cannot set the capacity they are
  read from; every cell holds the standard bucket. Water beyond capacity
  overflows; in a drying season the store falls as ``S exp(-(PET - P) / C)``
  (Thornthwaite and Mather's accumulated potential water loss), and what
  evaporation could not take is the deficit.
* **Quick water.** A bucket that takes every drop until it is full
  evaporates too much: on the four Earth-like test worlds it ran off 24 to
  27% of the land's rain, where Earth's land runs off 35 to 40%. Three
  paths pass water on before the soil can hold it. Part of the water
  reaching the soil runs off as the store fills, the share ``(S / C)**2``
  (the HBV model's soil routine, Bergström 1976; saturated ground near the
  streams grows as the soil wets). Frozen ground, judged by the mean of
  this season's air and the season before's (the soil thaws after the
  air), sheds up to :data:`FROZEN_GROUND_FAST` of its water, the spring
  flood on frozen soil. And where the hydrology passes its ground
  (:func:`solve`'s ``infiltrability``), tight rock and steep slopes shed
  part of a heavy month's water before it soaks in; built-over ground sheds
  all of it to the drains; and glacier melt runs straight off.

The **surplus** is all the water the land passes on in a season: the quick
water and the bucket's overflow and saturated runoff. It is what feeds the
rivers (world/hydrology.py), which send a share of the soil's part through
the groundwater as baseflow. Interception (the canopy's share of the rain,
from the hydrology) evaporates first, within the season's demand, and is
counted in the actual evapotranspiration.

The **evaporation** goes back to the air: a build's final climate solve
returns to its moisture what this soil evaporated on its first solve, season
by season (:func:`climate_evaporation`), so the climate's land evaporation and
the soil's are one.

Each season is run as :data:`STEPS_PER_SEASON` equal steps (months, for four
seasons). The year starts from the store it would return to if the bucket
never overflowed (:func:`_periodic_start`) and repeats until the store at its
end is within :data:`SETTLE_MM` of its start, which takes a few years; each
cell keeps the year it settled in, so its water depends on its own ground
and climate alone and not on how slowly a soil elsewhere settles. It runs
on land cells only, vectorised: a small fraction of the climate
(docs/scientific-evidence/soil-water-2026-10-16,
docs/scientific-evidence/runoff-ratio-2026-10-16,
docs/scientific-evidence/land-evaporation-2026-10-16).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Dict, Tuple

import numpy as np

MODEL_VERSION = 3
#: Plant-available water a soil holds at field capacity, mm.
FIELD_CAPACITY_MM = 150.0
#: The most of a season's water frozen ground sheds, fully frozen at -9 °C
#: (the hydrology's frozen-ground constant); thawing starts at 1 °C.
FROZEN_GROUND_FAST = 0.86
#: The most of a heavy month's water tight or steep ground sheds before it
#: soaks in, below this infiltrability, from this month's water up.
TIGHT_GROUND_FAST = 0.3
TIGHT_GROUND_INFILTRABILITY = 0.2
HEAVY_MONTH_MM = 100.0
#: Each season is run as this many equal steps: months, for four seasons.
STEPS_PER_SEASON = 3
#: A cell's annual cycle has settled when its end-of-year store moves no more.
SETTLE_MM = 0.5
#: Years the cycle may take to settle; a few suffice.
MAX_YEARS = 20
#: Priestley and Taylor's coefficient: a wet surface evaporates 1.26 times
#: the equilibrium rate its net radiation alone would drive. That is open
#: water's and short, well-watered grass's and crops' (Priestley and Taylor
#: 1972), and it stays the demand of open ground.
PRIESTLEY_TAYLOR_ALPHA = 1.26
#: Closed forest evaporates less of its net radiation than a wet surface, even
#: on wet soil. Its canopy is rough and well mixed with the air above, so its
#: stomata, not the radiation, set what it transpires, and a tall canopy's
#: own boundary layer draws the vapour pressure deficit it closes them
#: against (McNaughton and Spriggs 1989). Eddy-covariance towers measure the
#: whole flux, interception included, so these are whole-forest coefficients
#: in humid air, by the forest the coldest season grows:
#: - tropical rainforest, 1.10: 1.03 ± 0.13 by the day at Reserva Ducke
#:   (Viswanadham et al. 1991), up to about 1.2 in the wet season at the LBA
#:   towers (Hasler and Avissar 2007); 1,120-1,300 mm a year at Manaus and
#:   Tapajós (Malhi et al. 2002; da Rocha et al. 2004, 2009);
#: - temperate broadleaf forest, 1.0: 0.95 of the equilibrium rate in summer
#:   (Baldocchi and Vogel 1996);
#: - boreal forest, 0.85: aspen 0.91 (Blanken et al. 1997), jack pine and
#:   black spruce 0.6-0.7 (Baldocchi and Vogel 1996; Baldocchi et al. 2000).
#: Only the rainforest's is taken. Its ground evaporated 1,435 mm a year deep
#: in the equatorial lowlands, above the Amazon's 1,100-1,300; at 1.10 it
#: evaporates 1,265. The temperate and boreal forests already run off more of
#: their rain than Zhang, Dawes & Walker's (2001, Water Resour. Res.
#: 37:701-708) forest curve (w = 2.0) at every aridity; their towers'
#: coefficients took them further from it and 13% of the rain off the land
#: poleward of 60°, which their own evaporation feeds, so in humid air they
#: keep open ground's (packet docs/scientific-evidence/v16-climate-2026-11-10).
FOREST_ALPHA_TROPICAL = 1.10
FOREST_ALPHA_TEMPERATE = PRIESTLEY_TAYLOR_ALPHA
FOREST_ALPHA_BOREAL = PRIESTLEY_TAYLOR_ALPHA
#: The forest's coefficient in the driest air, as a share of its humid-air
#: one. Stomata close as the air dries: the Amazon towers' dry-season
#: coefficient falls where the soil and the air dry (Santarém, Jarú: Hasler
#: and Avissar 2007), and at Ducke the hourly coefficient falls to 0.67 at
#: midday, when the air is driest (Viswanadham et al. 1991). The air's
#: humidity is the one the net radiation
#: reads from the season's rain (:data:`CLOUD_RAIN_MM`).
FOREST_DRY_AIR_SHARE = 0.78
#: The forest, by its coldest season: tropical from 10 to 17 °C up (the
#: biomes' tropical line, Köppen's 18 °C month), boreal from -3 to -8 °C down
#: (the biomes' boreal line).
FOREST_TROPICAL_COLDEST_C = (10.0, 17.0)
FOREST_BOREAL_COLDEST_C = (-3.0, -8.0)
#: How much of the ground is closed forest, from the climate the biomes read
#: (the soil cannot read the biomes it feeds): none on Köppen's steppe line
#: (wooded aridity 1, ``world/biomes.py``), closed at twice it; none where no
#: season reaches 6 °C, closed from 12 °C (the polar line's 10 °C month).
FOREST_ARIDITY = (1.0, 2.0)
FOREST_WARMEST_C = (6.0, 12.0)
#: Latent heat of vaporisation, J/kg: a joule per square metre over this
#: many is a millimetre of water.
LATENT_HEAT_J_KG = 2.45e6
#: FAO-56's reference surface (Allen et al. 1998, Irrigation and Drainage
#: Paper 56): green cover of albedo 0.23.
REFERENCE_ALBEDO = 0.23
#: Angstrom and Prescott: the sunlight reaching the ground is ``a + b n/N``
#: of the top of the atmosphere's, ``n/N`` the share of the day in sunshine.
ANGSTROM_A = 0.25
ANGSTROM_B = 0.5
STEFAN_BOLTZMANN = 5.670374419e-8
#: A season's rain as mm a year sets its cloud (0.1 to 0.7 of the sky, the
#: UV map's reading, world/uv_exposure.py) and its air's relative humidity
#: (0.3 over the dry, 0.8 over the wet), between these two rates.
CLOUD_RAIN_MM = (150.0, 2600.0)
CLOUD_SHARE = (0.1, 0.7)
HUMIDITY_SHARE = (0.3, 0.8)
#: Demand rises as the ground thaws, as the climate's land evaporation does.
THAW_C = (0.0, 5.0)
#: The extra rain a soil year is run under to read its evaporation's
#: response to rain (:func:`land_evaporation`).
RAIN_RESPONSE_STEP = 0.1

@dataclass(frozen=True)
class SoilWater:
    """One settled year of the soil-water balance, season by season.

    Held on land cells only: every seasonal array is ``(season, land cell)``
    in float32, in mm over the season (``storage_fraction`` is the season's
    mean store over field capacity), in the order of ``land``'s true cells;
    the readers below spread them onto the grid, zero at sea. ``surplus_mm``
    is all the water the land passes on, ``quick_mm`` the part of it that
    never entered the soil (frozen, tight or built-over ground, glacier
    melt). ``years`` is how many cycles the year took to settle.
    """

    season_names: Tuple[str, ...]
    capacity_mm: float
    land: np.ndarray
    pet_mm: np.ndarray
    aet_mm: np.ndarray
    deficit_mm: np.ndarray
    surplus_mm: np.ndarray
    quick_mm: np.ndarray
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


def _smoothstep(edge0, edge1, x):
    t = np.clip((np.asarray(x, dtype=float) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


#: Tetens's fit has a pole at -237.3 °C, past which it overflowed to
#: infinity; air colder than this holds no water to speak of.
SATURATION_FLOOR_C = -100.0


def saturation_vapour_pressure(t):
    """Tetens's saturation vapour pressure over water, kPa, at ``t`` °C."""
    t = np.maximum(t, SATURATION_FLOOR_C)
    return 0.6108 * np.exp(17.27 * t / (t + 237.3))


def equilibrium_share(t, surface_pressure_bar=1.0):
    """``s / (s + gamma)``: the share of the net radiation a wet surface
    would evaporate in equilibrium at ``t`` °C. The psychrometric constant
    scales with surface pressure, so a thin atmosphere evaporates faster."""
    gamma = 0.0665 * float(surface_pressure_bar)
    t = np.maximum(t, SATURATION_FLOOR_C)
    es = saturation_vapour_pressure(t)
    slope = 4098.0 * es / (t + 237.3) ** 2
    return slope / (slope + gamma)


def thaw(t):
    """0 on frozen ground, 1 once it has thawed."""
    return _smoothstep(*THAW_C, t)


def net_radiation(insolation, temperature, rain_mm):
    """A season's daily-mean net radiation at the ground, W/m2 (FAO-56).

    ``insolation`` is the daily-mean sunlight at the top of the atmosphere
    and ``rain_mm`` the season's rain as mm a year, which sets its cloud and
    the humidity of its air. Shortwave: Angstrom and Prescott's sunlight
    through the cloud, less the reference albedo. Longwave: FAO-56's net
    outgoing (eq. 39) from the air's temperature and vapour pressure and the
    cloud.
    """
    wet = _smoothstep(*CLOUD_RAIN_MM, rain_mm)
    sunshine = 1.0 - (CLOUD_SHARE[0] + (CLOUD_SHARE[1] - CLOUD_SHARE[0]) * wet)
    clear = ANGSTROM_A + ANGSTROM_B * sunshine
    shortwave = (1.0 - REFERENCE_ALBEDO) * clear * np.asarray(insolation, dtype=float)
    t = np.clip(np.asarray(temperature, dtype=float), -60.0, 60.0)
    vapour = (HUMIDITY_SHARE[0] + (HUMIDITY_SHARE[1] - HUMIDITY_SHARE[0]) * wet) \
        * saturation_vapour_pressure(t)
    longwave = (STEFAN_BOLTZMANN * (t + 273.15) ** 4
                * (0.34 - 0.14 * np.sqrt(vapour))
                * (1.35 * clear / (ANGSTROM_A + ANGSTROM_B) - 0.35))
    return shortwave - longwave


def priestley_taylor_pet(temperature, radiation, seconds, surface_pressure_bar=1.0):
    """Priestley-Taylor demand in mm over ``seconds`` of daily-mean net
    ``radiation`` (W/m2), on thawed ground; none where the ground loses heat."""
    t = np.clip(np.asarray(temperature, dtype=float), -30.0, 45.0)
    flux = (PRIESTLEY_TAYLOR_ALPHA * equilibrium_share(t, surface_pressure_bar)
            * np.maximum(np.asarray(radiation, dtype=float), 0.0))
    seconds = np.asarray(seconds, dtype=float).reshape(
        np.shape(seconds) + (1,) * (flux.ndim - np.ndim(seconds)))
    return thaw(t) * flux * seconds / LATENT_HEAT_J_KG


def season_insolation(grid, cfg, climate, declination, land):
    """Each season's daily-mean sunlight at the top of the atmosphere on
    ``land``, W/m2: the season's own declination and stellar flux, or a
    fixed-light world's star overhead its substellar point."""
    from .orbit import (annual_mean_stellar_flux, daily_mean_insolation,
                        fixed_orbital_state, fixed_stellar_insolation)
    seasons = getattr(climate, "seasons", None) or {}
    records = list(seasons.values()) if seasons else [{}] * len(declination)
    mean_flux = None
    # A disc whose rings are moved has its sunlight at its climate latitude
    # (world/disc_shape.py climate_lat_rad), as its climate read it.
    from .disc_shape import climate_lat_rad
    lat = np.broadcast_to(climate_lat_rad(grid.lat2d, cfg), land.shape)[land]
    lon = np.broadcast_to(grid.lon2d, land.shape)[land]
    out = []
    for record, decl in zip(records, declination):
        flux = record.get("stellar_flux_wm2") if isinstance(record, Mapping) else None
        if flux is None:
            if mean_flux is None:
                mean_flux = annual_mean_stellar_flux(fixed_orbital_state(
                    cfg, getattr(climate, "orbital_state", None)))
            flux = mean_flux
        if getattr(cfg, "illumination_mode", "rotating") == "fixed":
            out.append(fixed_stellar_insolation(
                lat, lon, cfg.substellar_lat_deg, cfg.substellar_lon_deg, float(flux)))
        else:
            sunlight = daily_mean_insolation(lat, np.deg2rad(float(decl)), float(flux))
            # Under rings, the shadow the climate read (world/planetary_system.py).
            shadow = getattr(climate, "ring_shadow", None)
            if shadow is not None:
                phase = record.get("orbital_phase", 0.0) if isinstance(record, Mapping) else 0.0
                factor = shadow.factor(np.deg2rad(float(decl)), float(phase))
                sunlight = sunlight * np.broadcast_to(factor, land.shape)[land]
            out.append(sunlight)
    return np.stack(out)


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


def _saturated_steps(water, demand, capacity):
    """One step of the saturated bucket, solved exactly: ``step(season, S0)``.

    Through a step the water ``w`` and the demand ``e`` arrive evenly, and
    each drop runs off with the share ``(S / C)**2`` of the store it meets.
    Where the water meets the demand, evaporation is the demand and the
    store follows ``dS/dt = (w - e) - w S**2 / C**2``: a tanh (or coth, from
    above) towards ``C sqrt(1 - e / w)``. Where it does not, the rain all
    evaporates or runs off and the soil gives up Thornthwaite and Mather's
    ``(e - w) S / C``: ``dS/dt = -(e - w) S / C - w S**2 / C**2``, a
    Bernoulli equation. Solved rather than stepped, the store cannot
    overshoot however heavy the month. Returns the store after the step,
    the evaporation and the runoff; they close on the step's water.
    """
    tiny = 1e-12
    wet = water > demand
    gain = np.maximum(water - demand, 0.0)
    fall = np.maximum(demand - water, 0.0) / capacity
    pull = water / capacity ** 2
    level = capacity * np.sqrt(gain / np.maximum(water, tiny))
    rate = np.sqrt(gain * water) / capacity
    small = fall < 1e-9
    safe_fall = np.where(small, 1.0, fall)
    grow = np.where(small, 1.0, np.expm1(safe_fall) / safe_fall)
    shrink = np.where(small, 1.0, -np.expm1(-safe_fall) / safe_fall)
    rise = np.exp(fall)

    # Each step computes, cell by cell, only the branch that cell takes: the
    # tanh rise or the coth fall of a wetting store, or the Bernoulli
    # drawdown of a drying one. A cell's value is the expression the whole
    # plane used to compute and then select with np.where, so every number
    # is the same; the cells gathered for a branch are contiguous, as the
    # planes were, so NumPy computes each one the same way.
    wet_cells = [np.flatnonzero(season) for season in wet]
    dry_cells = [np.flatnonzero(~season) for season in wet]
    cap = np.broadcast_to(capacity, water.shape[1:]).reshape(-1)
    # The steps read none of these: a big tile's soil year is held at its
    # peak memory, and each is a plane of every season.
    del wet, small, safe_fall

    def step(index, store):
        w = water[index]
        flat_store = store.reshape(-1)
        after = np.empty(flat_store.shape)
        ran_off = np.empty(flat_store.shape)
        wi, di = wet_cells[index], dry_cells[index]
        if wi.size:
            s = flat_store[wi]
            lev, r = level[index].reshape(-1)[wi], rate[index].reshape(-1)[wi]
            with np.errstate(divide="ignore", invalid="ignore"):
                ratio = s / np.maximum(lev, tiny)
                filled = np.empty(wi.shape)
                below = ratio < 1.0
                lo, hi = np.flatnonzero(below), np.flatnonzero(~below)
                filled[lo] = lev[lo] * np.tanh(
                    r[lo] + np.arctanh(np.minimum(ratio[lo], 1.0 - 1e-15)))
                filled[hi] = lev[hi] / np.tanh(
                    r[hi] + np.arctanh(np.minimum(1.0 / np.maximum(ratio[hi], tiny), 1.0 - 1e-15)))
            kept = np.clip(filled, 0.0, cap[wi])
            after[wi] = kept
            ran_off[wi] = gain[index].reshape(-1)[wi] - (kept - s)
        if di.size:
            s = flat_store[di]
            p = pull[index].reshape(-1)[di]
            shr = shrink[index].reshape(-1)[di]
            with np.errstate(divide="ignore", invalid="ignore"):
                drawn = s / (rise[index].reshape(-1)[di] + p * s * grow[index].reshape(-1)[di])
                held = p * s * shr
                given = fall[index].reshape(-1)[di] * np.where(
                    p > tiny, np.log1p(held) / np.where(p > tiny, p, 1.0), s * shr)
            kept = np.clip(drawn, 0.0, cap[di])
            after[di] = kept
            ran_off[di] = s - kept - given
        after = after.reshape(store.shape)
        ran_off = np.clip(ran_off.reshape(store.shape), 0.0, w)
        return after, w + store - after - ran_off, ran_off

    return step


def bucket(liquid_mm, pet_mm, capacity_mm=FIELD_CAPACITY_MM, *, saturated=True,
           steps=STEPS_PER_SEASON, settle_mm=SETTLE_MM, max_years=MAX_YEARS,
           cell_years=None):
    """Run the Thornthwaite-Mather bucket through the year until it repeats.

    ``liquid_mm`` and ``pet_mm`` are ``(season, cells...)`` depths over each
    season: the water reaching the soil and the demand on it. Returns
    per-season ``(aet, deficit, surplus, mean storage)`` and the years it
    took; the surplus is the saturated runoff and the overflow. Unless
    ``saturated`` is False (the plain bucket, which only overflows), the
    share ``(S / C)**2`` of the water reaching the soil runs off as saturated
    ground: the HBV model's soil routine (Bergström 1976) at its usual
    exponent, 2. Optional ``cell_years`` receives each cell's first settled
    year, so a caller retaining blocks can retain their own convergence
    counts rather than another block's slowest year.
    """
    liquid = np.maximum(np.asarray(liquid_mm, dtype=float), 0.0) / steps
    pet = np.maximum(np.asarray(pet_mm, dtype=float), 0.0) / steps
    capacity = np.broadcast_to(np.asarray(capacity_mm, dtype=float), liquid.shape[1:])
    capacity = np.maximum(capacity, 1e-6)
    seasons = liquid.shape[0]
    store = _periodic_start(liquid - pet, capacity, steps)
    if cell_years is not None:
        if cell_years.shape != store.shape:
            raise ValueError("Soil year counts must match the selected cells")
        cell_years.fill(0)
    aet = np.zeros_like(liquid)
    surplus = np.zeros_like(liquid)
    mean_store = np.zeros_like(liquid)
    years = 0
    # The plain bucket grows the store by the water demand leaves or decays
    # it by the drawdown, then spills what passes capacity:
    # ``grown = S d + gain``, ``S' = min(grown, C)``. Evaporation is what
    # came in less what grew (the demand itself when wetting), the spill the
    # season's surplus. The saturated bucket solves its step exactly
    # (:func:`_saturated_steps`), and its runoff is the surplus.
    if saturated:
        from . import hydro_kernel
        compiled = hydro_kernel.soil_bucket(liquid, pet, capacity, store, steps,
                                            settle_mm, max_years)
        if compiled is not None:
            aet, surplus, held, years_of = compiled
            if cell_years is not None:
                cell_years[...] = years_of
            years = max(1, int(years_of.max(initial=0)))
            deficit = np.maximum(pet * steps - aet, 0.0)
            return aet, deficit, surplus, held / steps / capacity, years
        stepper = _saturated_steps(liquid, pet, capacity)
    else:
        gain = np.maximum(liquid - pet, 0.0)
        decay = np.exp(np.minimum(liquid - pet, 0.0) / capacity)
    # Each cell keeps the year it settled in. Run on until the slowest cell
    # anywhere settled, a cell's water depended on every other: a local
    # rebuild that slowed one valley's soil gave the whole world's rivers
    # and canopy a few more years and moved them in the fifth figure, and no
    # atlas plate far from the edit was ever kept (world/stage_checkpoint.py
    # ``plate_reach_digest``).
    settled = np.zeros(store.shape, dtype=bool)
    kept_aet, kept_surplus, kept_store = aet.copy(), surplus.copy(), mean_store.copy()
    while True:
        years += 1
        start = store.copy()
        for index in range(seasons):
            spent = np.zeros_like(store)
            spilled = np.zeros_like(store)
            held = np.zeros_like(store)
            for _ in range(steps):
                if saturated:
                    after, evaporated, ran_off = stepper(index, store)
                    spent += evaporated
                    spilled += ran_off
                else:
                    grown = store * decay[index] + gain[index]
                    after = np.minimum(grown, capacity)
                    spent += liquid[index] + store - grown
                    spilled += grown - after
                store = after
                held += store
            aet[index] = spent
            surplus[index] = spilled
            mean_store[index] = held / steps
        now = ~settled & ((np.abs(store - start) <= settle_mm) | (years >= max_years))
        if cell_years is not None:
            cell_years[now] = years
        kept_aet[:, now] = aet[:, now]
        kept_surplus[:, now] = surplus[:, now]
        kept_store[:, now] = mean_store[:, now]
        settled |= now
        if settled.all():
            aet, surplus, mean_store = kept_aet, kept_surplus, kept_store
            break
        if saturated and years % 2 == 0:
            # Saturated runoff makes the year's map nonlinear, so the
            # periodic start is only near the repeating store. Aitken's
            # extrapolation over the last two years jumps to it (a near
            # balanced dry soil otherwise creeps for decades).
            step_one, step_two = start - previous, store - start
            bend = step_two - step_one
            safe = np.abs(bend) > 1e-9
            jump = np.where(safe, start - step_one * step_two / np.where(safe, bend, 1.0), store)
            store = np.clip(np.where(np.isfinite(jump), jump, store), 0.0, capacity)
        previous = start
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


def partition_snow(cfg, precip, temperature, weights):
    """Partition land precipitation once for both the rivers and the soil."""
    from .snow_cycle import minimum_snow_cycle

    durations = weights[:, None]
    depth = np.maximum(precip, 0.0) * durations
    snow_fraction = np.clip((2.0 - temperature) / 6.0, 0.0, 1.0)
    snowfall = depth * snow_fraction
    capacity = (np.maximum(temperature - float(cfg.snowmelt_base_temperature_c), 0.0)
                * float(cfg.snowmelt_factor_mm_c_day) * float(cfg.year_length_days) * durations)
    return depth * (1.0 - snow_fraction), minimum_snow_cycle(snowfall, capacity), snowfall, capacity


def _inputs(grid, cfg, climate, land, forest=None, rain_melt=None):
    """Season names and weights, rain, snowmelt and demand on ``land``, and
    the season temperatures on land and on the whole grid
    (:func:`season_inputs`). The demand is the cover's: ``forest``, the
    closed-forest share of each land cell, is :func:`forest_share`'s unless
    given."""
    names, precip, full_temperature, declination = _seasons(climate)
    precip, temperature = precip[:, land], full_temperature[:, land]
    weights = _season_weights(climate, names)
    if rain_melt is None:
        rain, snow, _, _ = partition_snow(cfg, precip, temperature, weights)
        melt = snow.melt_mm
    else:
        rain, melt = rain_melt
    # Demand runs on the clock: a season's length in seconds.
    seconds = (float(cfg.year_length_days) * float(cfg.day_length_hours) * 3600.0
               * weights)
    radiation = net_radiation(season_insolation(grid, cfg, climate, declination, land),
                              temperature, precip)
    pet = priestley_taylor_pet(temperature, radiation, seconds,
                               float(getattr(cfg, "surface_pressure_bar", 1.0)))
    if forest is None:
        forest = forest_share(cfg, climate, land)
    pet = pet * cover_alpha(forest, precip, temperature) / PRIESTLEY_TAYLOR_ALPHA
    return names, weights, rain, melt, pet, temperature, full_temperature


def _season_weights(climate, names):
    weights = getattr(climate, "season_weights", None) if getattr(climate, "seasons", None) else None
    weights = np.asarray(weights if weights is not None
                         else np.full(len(names), 1.0 / len(names)), dtype=float)
    return weights / max(float(weights.sum()), 1e-9)


def forest_share(cfg, climate, land):
    """How much of each ``land`` cell is closed forest, 0 to 1 (``FOREST_ARIDITY``).

    Read from the climate as the biomes read it: Köppen's ratio of the year's
    rain to its dry line (for evenly spread rain), scaled by ``forest_cover``
    as the biomes scale the moisture woodland sees, and a warmest season that
    grows trees.
    """
    names, precip, temperature, _declination = _seasons(climate)
    weights = _season_weights(climate, names)
    precip, temperature = precip[:, land], temperature[:, land]
    p_ann = np.tensordot(weights, precip, axes=(0, 0))
    t_ann = np.tensordot(weights, temperature, axes=(0, 0))
    # The dry line of evenly spread rain. Read with the biomes' seasonality
    # offset (``biomes.koppen_offset``, a step on the warm half-year's share),
    # a local rebuild's lowered hollow stood 9.8 m apart from a full
    # rebuild's: the two do not read the same share on every pass.
    offset = float(cfg.koppen_offset_even_mm)
    aridity = p_ann / np.maximum(20.0 * t_ann + offset, 60.0)
    wooded = aridity * float(getattr(cfg, "forest_cover", 1.0))
    return (_smoothstep(*FOREST_ARIDITY, wooded)
            * _smoothstep(*FOREST_WARMEST_C, temperature.max(axis=0)))


def cover_alpha(forest, precip, temperature):
    """Each season's Priestley-Taylor coefficient of the ground's cover.

    ``forest`` is the closed-forest share of each cell (:func:`forest_share`),
    ``precip`` the seasons' rain as mm a year and ``temperature`` their °C,
    ``(season, cell)``. Open ground keeps :data:`PRIESTLEY_TAYLOR_ALPHA`; the
    forest's share takes its forest's coefficient, lower in dry air.
    """
    coldest = np.asarray(temperature, dtype=float).min(axis=0)
    tropical = _smoothstep(*FOREST_TROPICAL_COLDEST_C, coldest)
    boreal = _smoothstep(*FOREST_BOREAL_COLDEST_C, coldest)
    humid = (FOREST_ALPHA_TEMPERATE
             + (FOREST_ALPHA_TROPICAL - FOREST_ALPHA_TEMPERATE) * tropical
             + (FOREST_ALPHA_BOREAL - FOREST_ALPHA_TEMPERATE) * boreal)
    air = _smoothstep(*CLOUD_RAIN_MM, precip)
    trees = humid * (FOREST_DRY_AIR_SHARE + (1.0 - FOREST_DRY_AIR_SHARE) * air)
    return PRIESTLEY_TAYLOR_ALPHA + (trees - PRIESTLEY_TAYLOR_ALPHA) * np.asarray(forest, dtype=float)


def season_inputs(grid, cfg, climate, land):
    """Each season's rain-and-melt and its evaporative demand on ``land``, mm in season.

    Arrays are ``(season, land cell)``; the season temperatures come back on
    the whole grid.
    """
    names, _weights, rain, melt, pet, _t, full_temperature = _inputs(grid, cfg, climate, land)
    return names, rain + melt, pet, full_temperature


def quick_share(temperature, weights, water_mm, infiltrability=None):
    """The share of each season's water that runs off before the soil holds it.

    ``temperature`` and ``water_mm`` are ``(season, cells)``. Ground is
    frozen by the mean of this season's air and the season before's, up to
    :data:`FROZEN_GROUND_FAST`: the soil thaws after the air, about half a
    season here. The air itself already runs weeks behind the sun
    (world/climate.py ``LAND_SEASON_LAG_DAYS``), so the colder of the two,
    as before, counted the lag twice: a frozen spring sample shed the whole
    summer's melt and rain; ground whose
    ``infiltrability`` is under :data:`TIGHT_GROUND_INFILTRABILITY` sheds up
    to :data:`TIGHT_GROUND_FAST` of a month of :data:`HEAVY_MONTH_MM` or more.
    """
    t = np.asarray(temperature, dtype=float)
    ground = 0.5 * (t + np.roll(t, 1, axis=0))
    frozen = FROZEN_GROUND_FAST * np.clip((1.0 - ground) / 10.0, 0.0, 1.0)
    if infiltrability is None:
        return frozen
    months = 12.0 * np.asarray(weights, dtype=float).reshape((-1,) + (1,) * (t.ndim - 1))
    heavy = np.clip(np.asarray(water_mm, dtype=float) / months / HEAVY_MONTH_MM, 0.0, 1.0)
    tight = np.clip(1.0 - np.asarray(infiltrability, dtype=float)
                    / TIGHT_GROUND_INFILTRABILITY, 0.0, 1.0)
    return 1.0 - (1.0 - frozen) * (1.0 - TIGHT_GROUND_FAST * tight * heavy)


def _bucket_on_cells(liquid, demand, land, readings):
    """Reuse independent soil years in fixed blocks of native cell ids.

    A changed coast must not shift every following land cell's block. Keys
    include the exact seasonal inputs; no edit-footprint assumption is made.
    The bucket already keeps each cell's first settled year independently.
    """
    import hashlib
    cells = np.flatnonzero(land)
    if not cells.size:
        return bucket(liquid, demand)
    blocks = cells // 512
    breaks = np.flatnonzero(np.diff(blocks)) + 1
    outputs = [np.empty_like(liquid) for _ in range(4)]
    years = 0
    missing = np.zeros(cells.size, dtype=bool)
    pending = []
    for start, stop in zip(np.r_[0, breaks], np.r_[breaks, cells.size]):
        water = np.ascontiguousarray(liquid[:, start:stop], dtype=float)
        need = np.ascontiguousarray(demand[:, start:stop], dtype=float)
        digest = hashlib.sha256(water.tobytes())
        digest.update(need.tobytes())
        key = (water.shape, digest.digest())
        held = readings.get(key)
        if held is None:
            pending.append((start, stop, key))
            missing[start:stop] = True
            continue
        for output, values in zip(outputs, held[:4]):
            output[:, start:stop] = values
        years = max(years, held[4])
    if pending:
        # One vectorised solve for all misses, including a cold cache.
        # Calling the iterative bucket separately for every small block
        # would turn saved array work into repeated Python-loop overhead.
        settled_in = np.zeros(np.count_nonzero(missing), dtype=np.int32)
        solved = bucket(liquid[:, missing], demand[:, missing], cell_years=settled_in)
        for output, values in zip(outputs, solved[:4]):
            output[:, missing] = values
        offset = 0
        for start, stop, key in pending:
            end = offset + stop - start
            block_years = int(settled_in[offset:end].max())
            readings.put(key, (*(value[:, offset:end] for value in solved[:4]), block_years))
            offset = end
        years = max(years, solved[4])
    return (*outputs, years)


def solve(grid, cfg, climate, land, *, infiltrability=None, interception=None,
          glacier_melt_mm=None, sealed=None, forest=None, bucket_readings=None,
          inputs=None) -> SoilWater:
    """The settled soil-water year on ``land``.

    The hydrology (world/hydrology.py) passes its ground, on the grid: the
    ``infiltrability`` of soil and rock (0 to 1), the canopy's
    ``interception`` share of rain, each season's ``glacier_melt_mm`` and the
    ``sealed`` built-over cells. Without them the soil has no canopy, tight
    ground or glaciers; frozen and saturated ground still shed water.
    ``forest`` is the closed-forest share of each cell, on the grid, which
    sets the cover's demand (:func:`cover_alpha`); :func:`forest_share` of
    ``climate`` unless given. The canopy's interception is part of that
    demand, as a tower's whole flux holds it: it evaporates first and the
    soil meets what demand it leaves. ``inputs`` is :func:`_inputs`' answer
    for this ``climate`` and ``land`` (no ``forest``), when the caller holds
    it already. ``bucket_readings`` is a bounded
    caller-owned cache for repeated solves; only exact seasonal bucket
    inputs are reusable, never an assumed unchanged geographical footprint.
    """
    from .allocator import release_freed_blocks
    land = np.asarray(land, dtype=bool)
    # ``inputs`` is :func:`_inputs`' own answer for this climate and land,
    # drawn by the caller for an earlier solve (world/hydrology.py,
    # PERF-S7c); only read below.
    names, weights, rain, melt, pet, temperature, full_temperature = (
        inputs if inputs is not None else _inputs(
            grid, cfg, climate, land, None if forest is None
            else np.asarray(forest, dtype=float)[land]))
    # The canopy's share of the rain evaporates first, within the demand.
    caught = (np.zeros_like(rain) if interception is None
              else np.minimum(rain * np.asarray(interception, dtype=float)[land], pet))
    water = rain - caught + melt
    share = quick_share(temperature, weights, water,
                        None if infiltrability is None
                        else np.asarray(infiltrability, dtype=float)[land])
    if sealed is not None:
        share = np.where(np.asarray(sealed, dtype=bool)[land], 1.0, share)
    quick = water * share
    soaked = water - quick
    # Held through the bucket's years they would only add to its peak.
    del rain, melt, temperature, water, share
    if glacier_melt_mm is not None:
        quick = quick + np.asarray(glacier_melt_mm, dtype=float)[:, land]
    aet, deficit, surplus, fraction, years = (
        bucket(soaked, pet - caught) if bucket_readings is None else
        _bucket_on_cells(soaked, pet - caught, land, bucket_readings))
    # The bucket's years are freed: handed back before the stores are packed
    # (world/allocator.py), so a tile's soil year peaks once, not twice.
    del soaked
    release_freed_blocks()
    compact = {key: np.asarray(value, dtype=np.float32) for key, value in (
        ("pet_mm", pet), ("aet_mm", aet + caught), ("deficit_mm", deficit),
        ("surplus_mm", surplus + quick), ("quick_mm", quick),
        ("storage_fraction", fraction))}
    return SoilWater(season_names=names, capacity_mm=FIELD_CAPACITY_MM, land=land,
                     warmest_season=np.argmax(full_temperature, axis=0)[land].astype(np.int8),
                     coldest_season=np.argmin(full_temperature, axis=0)[land].astype(np.int8),
                     years=int(years), **compact)


def canopy_interception(cfg, precip_annual, temp_annual):
    """The canopy's share of the rain it holds and evaporates, 0 to
    ``vegetation_interception_max``: the hydrology's potential vegetation,
    from the year's rain and warmth."""
    humid = np.clip(np.asarray(precip_annual, dtype=float) / 1500.0, 0.0, 1.0)
    warm = np.clip((np.asarray(temp_annual, dtype=float) + 5.0) / 28.0, 0.0, 1.0)
    potential_vegetation = humid * warm
    return float(cfg.vegetation_interception_max) * potential_vegetation


# ---------------------------------------------------------------------------
# The soil's evaporation, handed back to the climate
# ---------------------------------------------------------------------------
def land_evaporation(water: SoilWater, climate, wetter: SoilWater = None,
                     precip_scale=None) -> Dict[str, Any]:
    """What the land evaporates in each season by ``water``, for
    ``Climate.run(land_evaporation=...)``.

    The climate solves its seasons in parallel and cannot carry a soil from
    one to the next, so a build's final climate takes the soil year of its
    first (world/override.py). The final solve's rain is not the first's, so
    each season's evaporation is handed over as its first-order response to
    the rain: ``share`` of each step's rain (the soil's own response, from
    ``wetter``, the same year under :data:`RAIN_RESPONSE_STEP` more rain) and
    a steady ``flux_mm`` (mm a year at the season's rate) for the rest. On
    the first solve's rain the two give the soil's evaporation exactly. Wet
    ground evaporates what the sun allows however much more it rains (a
    small share, most of it steady); dry ground evaporates what rain it gets
    (all of it in the share), and its store's water in a dry season is
    steady. Without ``wetter`` the share is the season's evaporation over
    its rain. ``share`` is NaN off the soil's land, where the climate reads
    its own demand. ``precip_scale`` is the climate's rain calibration, raw
    solver units to mm a year (the climate's own unless given: a saved
    climate keeps it in its moisture provenance). ``rain_mm`` is the
    climate's annual rain, whose latent heat the later solve's pressure
    reads (``Climate._latent_low``), and ``season_rain_mm`` its rain by
    season, whose latent heat sets the monsoon trough
    (``Climate._monsoon_latent``).
    """
    weights = np.asarray(getattr(climate, "season_weights", None)
                         if getattr(climate, "season_weights", None) is not None
                         else np.full(len(water.season_names), 1.0), dtype=float)
    weights = weights / max(float(weights.sum()), 1e-9)
    scale = precip_scale if precip_scale is not None else getattr(climate, "precip_scale", None)
    seasons = {}
    for index, name in enumerate(water.season_names):
        weight = max(float(weights[index]), 1e-9)
        season = climate.seasons[name]
        # The rain the solve's steps make, before the saved rain's final
        # smoothing: the share is of that rain, so on the first solve's own
        # rain the hand-over is the soil's evaporation exactly.
        rain = (np.asarray(season["precip_raw"], dtype=float) * float(scale)
                if season.get("precip_raw") is not None and scale is not None
                else np.asarray(season["precip_mm"], dtype=float))
        rain = np.maximum(rain[water.land], 0.0) * weight
        aet = np.asarray(water.aet_mm[index], dtype=float)
        share = np.clip(np.divide(np.minimum(aet, rain), rain, out=np.zeros_like(rain),
                                  where=rain > 1e-9), 0.0, 1.0)
        if wetter is not None:
            # Per millimetre of the rain the soil was given (the saved rain).
            given = np.maximum(np.asarray(season["precip_mm"], dtype=float)[water.land],
                               0.0) * weight
            response = np.divide(
                np.asarray(wetter.aet_mm[index], dtype=float) - aet,
                RAIN_RESPONSE_STEP * given, out=np.zeros_like(rain), where=given > 1e-9)
            share = np.minimum(np.clip(response, 0.0, 1.0), share)
        seasons[name] = {
            "share": water.on_grid(share, fill=np.nan).astype(np.float32),
            "flux_mm": water.on_grid(np.maximum(aet - share * rain, 0.0)
                                     / weight).astype(np.float32),
        }
    return {"seasons": seasons, "precip_scale": float(1.0 if scale is None else scale),
            "rain_mm": np.asarray(climate.precip_annual, dtype=float),
            "season_rain_mm": {name: np.asarray(climate.seasons[name]["precip_mm"],
                                                dtype=np.float32)
                               for name in water.season_names}}


def _rained_on(climate, factor):
    """``climate``'s seasons with ``factor`` times the rain."""
    from types import SimpleNamespace
    return SimpleNamespace(
        seasons={name: {"precip_mm": np.asarray(season["precip_mm"], dtype=float) * factor,
                        "temperature": season["temperature"],
                        "declination_deg": season.get("declination_deg", 0.0),
                        "stellar_flux_wm2": season.get("stellar_flux_wm2")}
                 for name, season in climate.seasons.items()},
        season_weights=getattr(climate, "season_weights", None),
        orbital_state=getattr(climate, "orbital_state", None))


def climate_evaporation(grid, cfg, climate, land, precip_scale=None, *,
                        within=None) -> Dict[str, Any]:
    """The soil year on ``climate`` and what it evaporates each season
    (:func:`land_evaporation`).

    The canopy's interception is read from the climate as the hydrology
    reads it; the ground's tightness, glaciers and built cover are the
    hydrology's and are left out (they change what runs off far more than
    what evaporates). ``within`` restricts the independent soil years to a
    moisture window including its solver margin. The returned rain fields
    remain global for pressure/monsoon readings; evaporation outside the
    selected land is unspecified (NaN share, zero flux).
    """
    land = np.asarray(land, dtype=bool)
    if within is not None:
        within = np.asarray(within, dtype=bool)
        if within.shape != land.shape:
            raise ValueError("Soil evaporation window must match the land grid")
        land = land & within
    interception = canopy_interception(cfg, climate.precip_annual, climate.temp_annual)
    # The wetter year grows the same forest: its response is the soil's to
    # the rain, not the cover's.
    forest = np.zeros(np.shape(land))
    forest[land] = forest_share(cfg, climate, land)
    wetter_climate = _rained_on(climate, 1.0 + RAIN_RESPONSE_STEP)
    # The two years share nothing but their inputs, and each is a few dozen
    # whole-land array steps that release the interpreter, so the wetter one
    # runs beside the other: the hand-over sits between a build's two
    # climate solves, where nothing else runs.
    from .generation_performance import SidePool
    from .allocator import allocation_scope

    def wetter_year():
        with allocation_scope():
            return solve(grid, cfg, wetter_climate, land, interception=interception,
                         forest=forest)

    with SidePool(max_workers=1, thread_name_prefix="soil-year") as pool:
        wetter = pool.submit(wetter_year)
        water = solve(grid, cfg, climate, land, interception=interception, forest=forest)
        wetter = wetter.result()
    return land_evaporation(water, climate, wetter, precip_scale)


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


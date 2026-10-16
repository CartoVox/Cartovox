"""The ground under a star that never moves (Permanent day/night).

On a rotating world the ground readings come from the daily cycle
(`desert_ground.ground_day_night`): sunlight that rises and sets, a night
that chills the ground, frost and dew at dawn. A fixed-light world has no
day. Every place keeps one stellar elevation for ever, so this module says
what the ground does instead of running a cycle that does not exist:

* **One steady ground temperature.** With the star fixed, the soil neither
  stores heat by day nor gives it back at night, so the ground sits where its
  sunlight, the sky's longwave and the air balance (`steady_ground`). It
  moves only with the weather -- a clear sky against an overcast one -- and
  with whatever the saved climate's warmest and coldest air differ by.
  Its daily range is zero.
* **Three light bands.** The day side; a permanent twilight band where the
  star stands up to 6 degrees below the horizon (civil twilight, the band the
  scene reader already uses); and the night side.
* **Frost and dew from the balance, not from nights.** Where the ground
  stands colder than the air above it -- on the night side, in the twilight
  band, under a star too low to make up the sky's cooling -- water vapour
  settles on it and stays: dew above freezing, rime below. On the sunlit
  side the ground runs warmer than the air and there is no night to chill
  it, so there are no frost nights and no dew. Ground that stays below
  freezing out of the light is a cold trap: the vapour the winds carry across
  the terminator freezes out there and never melts (Leconte et al. 2013,
  A&A 554 A69; Yang et al. 2014, ApJL 796 L22, for the night-side water trap
  on tidally locked land planets).

Nothing here is written into the world; the cell inspector, the dossiers and
the travel planner compute it when asked. The evidence packet is
docs/scientific-evidence/fixed-light-cycles-2026-10-15/.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional, Sequence

import numpy as np

from .desert_ground import (FIXED_LIGHT_HOUR, OPEN_DRY_BIOMES, REFERENCE,
                            STEFAN_BOLTZMANN, GroundMaterial, dryness_from_aridity,
                            ground_atmosphere, material, underfoot_words)

#: How far below the horizon the star stands at the dark edge of the
#: twilight band (civil twilight; world/manuscript/scene_context.py).
TWILIGHT_DEPTH_DEG = 6.0
#: Share of the clear-sky sunlight an overcast sky lets through:
#: G/G_clear = 1 - 0.75 (N/8)^3.4 at N = 8 octas (Kasten & Czeplak 1980).
OVERCAST_SHORTWAVE = 0.25
#: How much of the clear sky's longwave window an overcast deck closes; low
#: cloud radiates nearly as a black body at its base.
OVERCAST_SKY_CLOSURE = 0.85
#: Ground that is not open and dry: vegetated or damp soil (albedo of grass
#: and forest 0.15-0.25; about 40% of the absorbed sunlight goes into
#: evaporation over moist vegetated land).
MOIST_GROUND = GroundMaterial(
    "moist", "Vegetated ground", 0.20, 0.96, 1500.0, 0.40, (0, 0, 0),
    "vegetated or damp ground")

BAND_NOTES = {
    "day": "the star never sets here",
    "twilight": "the star stands just below the horizon, in permanent twilight",
    "night": "the star never rises here",
}


def stellar_elevation_deg(lat_deg, lon_deg, substellar_lat_deg: float,
                          substellar_lon_deg: float) -> np.ndarray:
    """The star's fixed height above the horizon, degrees (negative below).

    Ninety degrees less the angle from the point under the star, which is
    also the great-circle arc, in degrees, to the terminator.
    """
    lat, lon = np.radians(lat_deg), np.radians(lon_deg)
    slat, slon = math.radians(substellar_lat_deg), math.radians(substellar_lon_deg)
    cosine = (np.sin(lat) * math.sin(slat)
              + np.cos(lat) * math.cos(slat) * np.cos(lon - slon))
    return np.degrees(np.arcsin(np.clip(cosine, -1.0, 1.0)))


def light_band(elevation_deg: float) -> str:
    """'day', 'twilight' or 'night', with scene_context's boundaries."""
    if elevation_deg > 1e-8:
        return "day"
    return "twilight" if elevation_deg >= -TWILIGHT_DEPTH_DEG else "night"


def air_mass(elevation_deg) -> np.ndarray:
    """Relative optical path of a beam at this elevation (Kasten & Young 1989).

    A fixed star low on the horizon shines through many atmospheres for ever;
    a rotating day only passes through that angle at dawn and dusk.
    """
    h = np.maximum(np.asarray(elevation_deg, dtype=float), 0.0)
    return 1.0 / (np.sin(np.radians(h)) + 0.50572 * (h + 6.07995) ** -1.6364)


def steady_ground(materials: Sequence[GroundMaterial], elevation_deg: Any,
                  air_c: Any, *, stellar_flux_wm2: Any, elevation_m: Any = 0.0,
                  dryness: Any = 1.0, surface_pressure_bar: Any = 1.0,
                  gravity_ms2: Any = 9.80665, overcast: bool = False) -> Dict[str, np.ndarray]:
    """Ground (skin) temperature under a star that never moves, per point.

    The steady surface energy balance of `ground_day_night`'s column with the
    storage term at zero: absorbed sunlight + sky longwave = emitted longwave
    + heat to the air, with the convective (sunlit) exchange where the ground
    is warmer than the air and the still, stable one where it is colder.
    The same atmosphere (`ground_atmosphere`) supplies transmission, sky
    emissivity and exchange; the beam's transmission is raised to the air
    mass of the fixed elevation. ``overcast`` reads the same place under a
    full deck of cloud.
    """
    count = len(materials)

    def points(value):
        return np.broadcast_to(np.asarray(value, dtype=float), (count,)).copy()

    albedo = np.array([m.albedo for m in materials], dtype=float)
    emissivity = np.array([m.emissivity for m in materials], dtype=float)
    evaporation = np.array([m.evaporation for m in materials], dtype=float)
    elevation = points(elevation_deg)
    air = points(air_c) + 273.15
    atmosphere = ground_atmosphere(points(air_c), points(elevation_m),
                                   np.clip(points(dryness), 0.0, 1.0),
                                   points(surface_pressure_bar), points(gravity_ms2))
    transmit = atmosphere["shortwave_transmissivity"] ** air_mass(elevation)
    sky = atmosphere["sky_emissivity"]
    if overcast:
        transmit = transmit * OVERCAST_SHORTWAVE
        sky = sky + (1.0 - sky) * OVERCAST_SKY_CLOSURE
    sun = np.maximum(np.sin(np.radians(elevation)), 0.0)
    absorbed = (1.0 - albedo) * (1.0 - evaporation) * points(stellar_flux_wm2) * transmit * sun
    back = emissivity * sky * STEFAN_BOLTZMANN * air ** 4
    convective = atmosphere["transfer_day_wm2k"]
    stable = atmosphere["transfer_night_wm2k"]

    def balance(skin):
        transfer = np.where(skin > air, convective, stable)
        return (absorbed + back - emissivity * STEFAN_BOLTZMANN * skin ** 4
                - transfer * (skin - air))

    # The balance falls monotonically with the skin temperature, so halving
    # a bracket from absolute zero to radiative balance under the full beam
    # finds the one root.
    lo = np.ones(count)
    hi = np.maximum((absorbed + back) / (emissivity * STEFAN_BOLTZMANN), air ** 4) ** 0.25 + 1.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        warmer = balance(mid) > 0.0
        lo = np.where(warmer, mid, lo)
        hi = np.where(warmer, hi, mid)
    skin = (lo + hi) / 2.0
    return {"ground_c": skin - 273.15, "air_c": air - 273.15,
            "absorbed_wm2": absorbed, **atmosphere}


def _celsius(value: float) -> float:
    """One decimal, and never a negative zero on the page."""
    return round(float(value), 1) + 0.0


def _flux_extremes(forcing) -> tuple[float, float]:
    """(warmest, coldest) stellar flux over the orbit; equal on a circle."""
    flux = np.asarray(forcing.flux(np.linspace(0.0, 1.0, 48, endpoint=False)), dtype=float)
    return float(flux.max()), float(flux.min())


def cell_reading(*, latitude_deg: float, longitude_deg: float,
                 substellar_lat_deg: float, substellar_lon_deg: float,
                 radius_km: float, land: bool, surface_id: int = 0,
                 biome_key: str = "", warmest_c: Optional[float] = None,
                 coldest_c: Optional[float] = None, elevation_m: float = 0.0,
                 aridity: Optional[float] = None, ice_fraction: Optional[float] = None,
                 forcing=None) -> Dict[str, Any]:
    """The light band, and on land the steady ground, frost and dew, of one place.

    ``forcing`` is the world's `ground_forcing.GroundForcing`; without it, or
    without the saved warmest and coldest air, the light band alone is read.
    """
    elevation = float(stellar_elevation_deg(latitude_deg, longitude_deg,
                                            substellar_lat_deg, substellar_lon_deg))
    band = light_band(elevation)
    reading: Dict[str, Any] = {
        "band": band,
        "stellar_elevation_deg": round(elevation, 2),
        "terminator_distance_km": round(math.radians(abs(elevation)) * radius_km),
        "twilight_band_km": round(math.radians(TWILIGHT_DEPTH_DEG) * radius_km),
        "note": BAND_NOTES[band],
    }
    if not land or warmest_c is None or coldest_c is None or forcing is None:
        return reading
    found = material(surface_id)
    ground = found or (REFERENCE if biome_key in OPEN_DRY_BIOMES else MOIST_GROUND)
    dryness = float(dryness_from_aridity(0.5 if aridity is None else aridity))
    hot_flux, cold_flux = _flux_extremes(forcing)
    common = dict(stellar_flux_wm2=[hot_flux, cold_flux], elevation_m=elevation_m,
                  dryness=dryness, surface_pressure_bar=forcing.surface_pressure_bar,
                  gravity_ms2=forcing.gravity_ms2)
    airs = [warmest_c, coldest_c]
    warm_clear, cold_clear = (float(v) for v in steady_ground(
        [ground] * 2, elevation, airs, **common)["ground_c"])
    warm_cloud, cold_cloud = (float(v) for v in steady_ground(
        [ground] * 2, elevation, airs, overcast=True, **common)["ground_c"])
    readings = [warm_clear, warm_cloud, cold_clear, cold_cloud]
    low, high = min(readings), max(readings)
    frost = "always" if high <= 0.0 else "never" if low > 0.0 else "with the weather"
    # Vapour settles where clear skies hold the ground below the air.
    settles = warm_clear < float(warmest_c)
    deposit = None if not settles else ("rime" if warm_clear <= 0.0 else "dew")
    cold_trap = band != "day" and frost == "always"
    if band == "day" and frost == "never" and not settles:
        frost_words = ("no frost and no dew: the ground stays warmer than the "
                       "air, and there is no night to chill it")
    elif frost == "always" and cold_trap:
        frost_words = ("permanent frost: a cold trap, where the vapour the winds "
                       "carry across the terminator freezes out and never melts")
    elif frost == "always":
        frost_words = "frozen ground even in the light: the low star cannot lift it above freezing"
    elif frost == "with the weather":
        frost_words = ("frost comes and goes with the weather, not with nights: "
                       "clear skies freeze the ground, cloud releases it")
    else:
        frost_words = "no frost: the ground stays above freezing"
    if deposit == "dew":
        frost_words += "; the ground stays colder than the air, so dew stands on it and never dries"
    elif deposit == "rime" and frost != "always":
        frost_words += "; rime gathers under clear skies"
    reading.update({
        "ground": ground.label,
        "ground_c": _celsius(warm_clear),
        "weather_range_c": [_celsius(low), _celsius(high)],
        "daily_range_c": 0.0,
        "air_c": [_celsius(coldest_c), _celsius(warmest_c)],
        "frost": frost,
        "deposit": deposit,
        "cold_trap": cold_trap,
        "frost_words": frost_words,
    })
    if cold_trap and ice_fraction is not None and ice_fraction > 0.0:
        reading["trapped_ice_fraction"] = round(float(ice_fraction), 3)
    return reading


def cell_ground(*, surface_id: int, biome_key: str, latitude_deg: float,
                longitude_deg: float, substellar_lat_deg: float,
                substellar_lon_deg: float, warmest_c: Optional[float],
                coldest_c: Optional[float], elevation_m: float,
                aridity: Optional[float], forcing) -> Optional[Dict[str, Any]]:
    """`desert_ground.cell_ground` for a fixed-light world: one steady ground.

    The rotating reading's midday and pre-dawn become one ground temperature
    under clear skies and one under cloud, for the saved warmest and coldest
    air. None where the ground is not open and dry, or the climate is missing.
    """
    found = material(surface_id)
    if found is None and biome_key not in OPEN_DRY_BIOMES:
        return None
    if warmest_c is None or coldest_c is None:
        return None
    ground = found or REFERENCE
    both = [ground, REFERENCE] if found is not None else [ground]
    elevation = float(stellar_elevation_deg(latitude_deg, longitude_deg,
                                            substellar_lat_deg, substellar_lon_deg))
    dryness = float(dryness_from_aridity(0.5 if aridity is None else aridity))
    hot_flux, cold_flux = _flux_extremes(forcing)
    rows = {}
    for name, air, flux in (("warmest", warmest_c, hot_flux), ("coldest", coldest_c, cold_flux)):
        common = dict(stellar_flux_wm2=flux, elevation_m=elevation_m, dryness=dryness,
                      surface_pressure_bar=forcing.surface_pressure_bar,
                      gravity_ms2=forcing.gravity_ms2)
        clear = steady_ground(both, elevation, air, **common)
        cloud = steady_ground(both, elevation, air, overcast=True, **common)
        rows[name] = {
            "clear_c": _celsius(clear["ground_c"][0]),
            "overcast_c": _celsius(cloud["ground_c"][0]),
            "daily_range_c": 0.0,
            "air_c": _celsius(air),
            "stellar_flux_wm2": flux,
        }
        if found is not None:
            rows[name]["ordinary_clear_c"] = _celsius(clear["ground_c"][1])
    return {
        "mode": "fixed",
        "surface": ground.key,
        "label": ground.label,
        "described": found is not None,
        "albedo": ground.albedo,
        "stellar_elevation_deg": round(elevation, 2),
        "warmest": rows["warmest"],
        "coldest": rows["coldest"],
        "underfoot": underfoot_words(rows["warmest"]["clear_c"], FIXED_LIGHT_HOUR),
        "forcing": forcing.evidence(),
        "note": ("Ground (skin) temperature under a star that never moves: one "
                 "steady balance of its sunlight, the sky and the air, with no "
                 "day or night, so no daily swing. It changes only with the "
                 "weather (clear or overcast) and between the saved warmest "
                 "and coldest air. The pressure response assumes dry-air "
                 "composition and a grey atmosphere."),
    }

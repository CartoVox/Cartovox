"""Let the seas boil away: the runaway greenhouse, built on request.

A planet that takes in more than about 1.1 times Earth's sunlight is past
the inner edge of the habitable zone: its oceans warm, the air fills with
water vapour, the vapour traps more heat than the planet can radiate, and
the seas boil into the sky, where sunlight splits the water and its
hydrogen escapes to space (Kasting 1988, Icarus 74:472; Kopparapu et al.
2013, ApJ 765:131). CartoVox has always kept the seas past that edge and
said so (world/celestial.py). With ``runaway_greenhouse`` on, a world past
the edge is built as a runaway greenhouse leaves it instead, at the stage
``runaway_greenhouse_stage`` names:

``moist``  a moist greenhouse: the seas are still there but drawing back,
           under hot, wet air (Kasting, Whitmire & Reynolds 1993, Icarus
           101:108: water is lost fast once the surface nears 340 K).
``steam``  just past the edge: the seas have boiled away and most of the
           steam has gone; a few bar of it are left, hot enough that no sea
           can stand.
``venus``  the full runaway, long after: the water lost to space and a
           crushing carbon-dioxide air, as on Venus (92 bar and 464 °C
           under 1.91 times Earth's sunlight; Seiff et al. 1985, Adv.
           Space Res. 5:3).

The edge is Kopparapu et al. (2014, ApJL 787:L29)'s runaway-greenhouse
limit, which rises with the planet's mass (heavier planets hold a thicker
column of vapour before it runs away) and with a cooler star (whose redder
light the air reflects less of). Their fits for 0.1, 1 and 5 Earth masses
are interpolated in the logarithm of the mass. An exomoon counts its host's
light, its eclipses and its tidal heat, and is past the edge at the tidal
heat the moon panel already names Io-like (world/exomoon.py).

Nothing here changes a config the author saved. The climate reads
:func:`climate_config` (the stage's air), the tectonics :func:`drains` and
:func:`sea_area_share` (where the seas went), the biomes
:func:`barren_ground` and the peoples :func:`peoples_mode`. With the switch
off, or short of the edge, every one of them hands back what it was given,
so every other world builds to the byte.
"""
from __future__ import annotations

from dataclasses import replace
import math
from typing import Any, Dict, Optional

import numpy as np

from .ui_text import Figure, Text

#: Kopparapu et al. (2014) Table 1, runaway greenhouse: the effective flux
#: S_eff = S + a T + b T^2 + c T^3 + d T^4, in Earth's sunlight, with
#: T = Teff - 5780 K, for planets of 0.1, 1 and 5 Earth masses.
RUNAWAY_FITS = (
    (0.1, (0.99, 1.209e-4, 1.404e-8, -7.418e-12, -1.713e-15)),
    (1.0, (1.107, 1.332e-4, 1.580e-8, -8.308e-12, -1.931e-15)),
    (5.0, (1.188, 1.433e-4, 1.707e-8, -8.968e-12, -2.084e-15)),
)
#: The star temperatures the fits were made for, K; a star outside them is
#: read at the nearest end.
FIT_TEFF_RANGE_K = (2600.0, 7200.0)
FIT_REFERENCE_TEFF_K = 5780.0

#: What each stage does to the planet.
#:
#: ``pressure_bar``     the surface pressure: added to the author's air, or,
#:                      for Venus, at least this much;
#: ``greenhouse_c``     warming added to the author's greenhouse, chosen so
#:                      the climate's own response (world/climate.py: the
#:                      starlight's fourth root, 5.5 °C per doubling of the
#:                      air and the greenhouse offset, about 14 °C on the
#:                      default Earth) reaches the stage's temperature;
#: ``contrast``         the share of the equator-to-pole difference and of
#:                      the seasons' swing the thick air leaves (Venus's
#:                      surface differs by a few kelvin from pole to
#:                      equator and from day to night);
#: ``sea_area_share``   the share of the sea's area still under water;
#: ``salt_share``       the share of the old sea floor, its lowest ground,
#:                      left as salt and evaporite flats.
#:
#: Moist: 0.27 bar of vapour (its saturation pressure at 340 K) and about
#: 67 °C at the edge, the moist-greenhouse temperature, with the seas drawn
#: back to half their area. Steam: 4 bar of leftover steam and about 230 °C
#: at the edge, past the 152 °C at which water boils under 5 bar, so no sea
#: can stand, its basins crusted with the salt the seas left. Venus: 92 bar
#: and 464 °C under Venus's own sunlight (433 °C at 1.3 times Earth's), the
#: old basins resurfaced by lava since but for the lowest salt flats.
STAGES: Dict[str, Dict[str, Any]] = {
    "moist": {"pressure_bar": 0.27, "greenhouse_c": 44.0, "contrast": 0.7,
              "sea_area_share": 0.5, "salt_share": 0.0},
    "steam": {"pressure_bar": 4.0, "greenhouse_c": 196.0, "contrast": 0.35,
              "sea_area_share": 0.0, "salt_share": 0.6},
    "venus": {"pressure_bar": 92.0, "greenhouse_c": 364.0, "contrast": 0.05,
              "sea_area_share": 0.0, "salt_share": 0.15},
}
STAGE_IDS = tuple(STAGES)

#: No plant grows where the warmest month averages more than this, °C:
#: the hottest deserts' shrubs stop near 50 °C leaf temperature.
LIFE_LIMIT_C = 50.0

#: Earth's mean surface temperature, K, which the climate scales by the
#: fourth root of the planet's sunlight (as world/create_setup_checks.py).
EARTH_MEAN_K = 288.0


def runaway_edge(star_temperature_k: float, planet_mass_earth: float) -> float:
    """The runaway-greenhouse limit, in Earth's sunlight, for a planet of
    ``planet_mass_earth`` round a star of ``star_temperature_k``."""
    t = min(max(float(star_temperature_k), FIT_TEFF_RANGE_K[0]), FIT_TEFF_RANGE_K[1])
    t -= FIT_REFERENCE_TEFF_K

    def fit(coefficients):
        s, a, b, c, d = coefficients
        return s + a * t + b * t ** 2 + c * t ** 3 + d * t ** 4

    mass = math.log10(min(max(float(planet_mass_earth), 0.1), 5.0))
    for (low_mass, low), (high_mass, high) in zip(RUNAWAY_FITS, RUNAWAY_FITS[1:]):
        lo, hi = math.log10(low_mass), math.log10(high_mass)
        if mass <= hi:
            share = (mass - lo) / (hi - lo)
            return fit(low) + (fit(high) - fit(low)) * share
    return fit(RUNAWAY_FITS[-1][1])


def _resolved(cfg):
    """``cfg`` with a moon's host and a locked spin in place, as the build
    resolves it (world/terrain_datum.py ``generation_config``)."""
    from .exomoon import resolve
    from .orbit import resolve_spin_orbit
    return resolve_spin_orbit(resolve(cfg))


def reading(cfg) -> Optional[Dict[str, Any]]:
    """How far past the edge ``cfg``'s planet is: its sunlight, the edge
    for its mass and star, and whether it is past. None where the question
    does not arise: a disc or flat world, or an imported map, whose seas
    are the author's."""
    if str(getattr(cfg, "world_shape", "globe") or "globe") != "globe":
        return None
    if str(getattr(cfg, "terrain_heightmap_path", "") or ""):
        return None
    from .exomoon import (HostLight, TIDAL_VENUS_WM2, enabled as is_exomoon,
                          moon_mass_earth)
    from .orbit import (REFERENCE_SOLAR_CONSTANT_WM2, annual_mean_stellar_flux,
                        fixed_orbital_state, star_temperature_k)
    cfg = _resolved(cfg)
    flux = annual_mean_stellar_flux(fixed_orbital_state(cfg))
    tidal = 0.0
    if is_exomoon(cfg):
        light = HostLight(cfg, np.zeros(1), np.zeros(1))
        flux = light.mean_flux(flux)
        tidal = float(light.tidal_heating_wm2)
    sunlight = flux / REFERENCE_SOLAR_CONSTANT_WM2
    mass = moon_mass_earth(cfg.radius_km, cfg.gravity)
    star_k = star_temperature_k(cfg.star_mass_solar, cfg.star_luminosity_solar)
    edge = runaway_edge(star_k, mass)
    return {"sunlight": float(sunlight), "edge": float(edge),
            "planet_mass_earth": float(mass), "star_temperature_k": float(star_k),
            "tidal_heating_wm2": tidal,
            "past": bool(sunlight > edge or tidal >= TIDAL_VENUS_WM2)}


def stage(cfg) -> Optional[str]:
    """The stage this world is built at, or None: the switch off, the world
    short of the edge, or not a world the switch applies to."""
    if not bool(getattr(cfg, "runaway_greenhouse", False)):
        return None
    found = reading(cfg)
    if found is None or not found["past"]:
        return None
    chosen = str(getattr(cfg, "runaway_greenhouse_stage", "steam") or "steam")
    return chosen if chosen in STAGES else "steam"


def drains(cfg) -> bool:
    """True when the seas are gone altogether (Steam and Venus)."""
    found = stage(cfg)
    return found is not None and STAGES[found]["sea_area_share"] <= 0.0


def sea_area_share(cfg) -> float:
    """The share of the sea's area still under water: 1.0 for any world the
    runaway has not reached."""
    found = stage(cfg)
    return 1.0 if found is None else float(STAGES[found]["sea_area_share"])


def climate_config(cfg):
    """The config the climate solves: the stage's air in place of the
    author's, ``cfg`` itself for any other world."""
    found = stage(cfg)
    if found is None:
        return cfg
    spec = STAGES[found]
    pressure = float(cfg.surface_pressure_bar)
    pressure = (max(pressure, spec["pressure_bar"]) if found == "venus"
                else pressure + spec["pressure_bar"])
    contrast = float(spec["contrast"])
    equator = float(cfg.equator_sst_c)
    return replace(
        cfg,
        surface_pressure_bar=pressure,
        atmospheric_greenhouse_c=float(cfg.atmospheric_greenhouse_c) + spec["greenhouse_c"],
        polar_sst_c=equator - (equator - float(cfg.polar_sst_c)) * contrast,
        land_thermal_damping=float(cfg.land_thermal_damping) * contrast,
        ocean_thermal_damping=float(cfg.ocean_thermal_damping) * contrast,
        # No ice survives, and none is asked for.
        target_ice_fraction=-1.0,
        ice_sheet_hold_c=0.0)


def estimated_mean_c(cfg) -> Optional[float]:
    """The global mean surface temperature the climate gives this world, °C,
    from its offsets alone (as world/create_setup_checks.py estimates it)."""
    found = reading(cfg)
    if found is None:
        return None
    air = climate_config(cfg)
    offsets = (5.5 * math.log2(max(float(air.surface_pressure_bar), 0.01))
               + float(air.atmospheric_greenhouse_c))
    return EARTH_MEAN_K * found["sunlight"] ** 0.25 - 273.15 + offsets


def barren_ground(cfg, biome_id, land, elevation, temp_warmest, water):
    """Biomes on a runaway world: the old sea floor's lowest ground salt and
    evaporite flats, and every other land cell too hot for any plant bare
    desert. ``biome_id`` itself for any other world."""
    found = stage(cfg)
    if found is None:
        return biome_id
    from .biomes import BIOME_INDEX
    out = np.asarray(biome_id).copy()
    ground = np.asarray(land, dtype=bool) & ~np.asarray(water, dtype=bool)
    out = np.where(ground & (np.asarray(temp_warmest) > LIFE_LIMIT_C),
                   BIOME_INDEX["hot_desert"], out)
    share = float(STAGES[found]["salt_share"])
    if share > 0.0 and ground.any():
        # The seas covered about what the author asked of them; the lowest
        # ground is the old sea floor's deepest, where the last water stood.
        old_sea = max(1.0 - float(getattr(cfg, "target_land_fraction", 0.3)), 0.0)
        heights = np.asarray(elevation, dtype=float)[ground]
        level = float(np.quantile(heights, min(old_sea * share, 1.0)))
        out = np.where(ground & (np.asarray(elevation) <= level),
                       BIOME_INDEX["salt_pan"], out)
    return out.astype(np.asarray(biome_id).dtype, copy=False)


def peoples_mode(cfg) -> str:
    """The Realms & settlements setting as the build reads it: on a runaway
    world no one could live, so generated towns become none, and only the
    places an author places stand."""
    mode = str(getattr(cfg, "civilisation", "full") or "full")
    if mode == "full" and stage(cfg) is not None:
        return "none"
    return mode


def _stage_note(chosen: str, **values: Any) -> Text:
    """What the stage left, in plain words."""
    if chosen == "moist":
        return Text("Its seas are boiling off slowly: they have drawn back to about half "
                    "their area under hot, wet air of {pressure} bar averaging about "
                    "{temperature} °C. It still rains, and rivers still run, but no one "
                    "could live in that heat.", **values)
    if chosen == "steam":
        return Text("Its seas have boiled away. Their beds are dry basins crusted with salt, "
                    "and a few bar of leftover steam ({pressure} bar of air in all) hold the "
                    "ground near {temperature} °C, far past the {boil} °C at which water "
                    "could stand: no rain, rivers or lakes, and no life.", **values)
    return Text("Its seas boiled away long ago and their water was lost to space. A "
                "crushing {pressure} bar of air holds the ground near {temperature} °C, "
                "day and night, pole to equator, as on Venus. The old sea floors are low "
                "plains with salt flats in their deepest basins: no rain, rivers or "
                "lakes, and no life.", **values)


def describe(cfg, measured_mean_c: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """What the switch did to this world, in plain words, for the Planet
    panel, the Setup checks and the world's summary. None with the switch
    off or where it does not apply. ``measured_mean_c``: a built world's own
    mean temperature, said in place of the estimate."""
    if not bool(getattr(cfg, "runaway_greenhouse", False)):
        return None
    found = reading(cfg)
    if found is None:
        return None
    sunlight, edge = Figure(found["sunlight"], ".2f"), Figure(found["edge"], ".2f")
    chosen = stage(cfg)
    if chosen is None:
        return {"applied": False, "stage": None, "sunlight": found["sunlight"],
                "edge": found["edge"],
                "note": Text("Let the seas boil away is on, but at {sunlight} times Earth's "
                             "sunlight this world is short of the runaway-greenhouse edge "
                             "({edge} times, for a planet of its mass round its star), so "
                             "its seas stay.", sunlight=sunlight, edge=edge)}
    from .climate import boiling_point_c
    air = climate_config(cfg)
    estimate = estimated_mean_c(cfg)
    mean = estimate if measured_mean_c is None else float(measured_mean_c)
    pressure = float(air.surface_pressure_bar)
    why = Text("At {sunlight} times Earth's sunlight this world is past the "
               "runaway-greenhouse edge ({edge} times, for a planet of its mass round its "
               "star): the warming seas filled the air with vapour, which trapped more heat "
               "than the planet could lose.", sunlight=sunlight, edge=edge)
    what = _stage_note(chosen, pressure=Figure(pressure, ".1f" if pressure < 10 else ",.0f"),
                       temperature=Figure(mean, ",.0f"),
                       boil=Figure(float(boiling_point_c(pressure)), ",.0f"))
    mode = str(getattr(cfg, "civilisation", "full") or "full")
    peoples = (Text("No one could live here, so the build places no peoples. To put places "
                    "down yourself, set Realms & settlements to Only the places I place.")
               if mode == "full" else
               Text("No one could live here: only the places you place stand.")
               if mode == "authored" else None)
    return {"applied": True, "stage": chosen, "sunlight": found["sunlight"],
            "edge": found["edge"], "surface_pressure_bar": round(pressure, 3),
            "estimated_mean_c": round(estimate, 1),
            "sea_area_share": STAGES[chosen]["sea_area_share"],
            "note": why, "outcome": what, "peoples": peoples}

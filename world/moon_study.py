"""Read-only orbital and forcing diagnostics for the saved Planetarium setup."""
from __future__ import annotations

from dataclasses import replace
import json
import math
from pathlib import Path

from .orbit import LUNAR_MASS_EARTH


def _forcing(moon, target_radius, target_mass, separation, flux, inclination):
    """Full-phase reflected flux and equilibrium tide at a specified distance."""
    if separation <= target_radius + moon["radius_km"]:
        return dict(name=moon["name"], tide_m=None, reflected_wm2=None)
    tide = (2 * target_radius * 1000 * moon["mass_lunar"] * LUNAR_MASS_EARTH / target_mass
            * (target_radius / separation) ** 3)
    tide *= 0.75 + 0.25 * abs(math.cos(math.radians(inclination)))
    reflected = flux * moon["albedo"] * (moon["radius_km"] / separation) ** 2
    return dict(name=moon["name"], tide_m=round(tide, 6), reflected_wm2=round(reflected, 8))


def read(world_dir):
    from . import exomoon
    from .disc_worlds import disc_of
    from .sky_observatory import _saved_sky, bodies, revision, screen

    stamp = revision(world_dir)
    cfg, setup = _saved_sky(world_dir)
    if cfg.world_shape == "flat" or disc_of(world_dir) is not None:
        raise ValueError("The orbital study needs a globe")
    _, _, moons, planet_mass, _, _ = bodies(cfg, setup, 0)
    flux = 1361 * cfg.star_luminosity_solar / cfg.orbital_distance_au ** 2
    world = screen(cfg, moons, planet_mass, extended=True) if moons else None
    forcing = [_forcing(moon, cfg.radius_km, planet_mass, moon["distance_km"], flux,
                        moon["inclination_deg"]) for moon in setup["moons"]]
    host = None
    if cfg.exomoon_enabled:
        saved = json.loads((Path(world_dir) / "world_config.json").read_text(encoding="utf-8"))
        orbit = exomoon._Orbit(saved)
        facts = exomoon.describe(saved)
        primary = dict(name="This world", mass_lunar=orbit.moon_mass / LUNAR_MASS_EARTH,
                       radius_km=orbit.radius_km, distance_km=orbit.distance_km,
                       inclination_deg=orbit.inclination_deg, node_deg=orbit.node_deg,
                       phase_deg=0, eccentricity=orbit.eccentricity)
        host_cfg = replace(cfg, radius_km=orbit.host_radius_km,
                           axial_tilt_deg=orbit.host_obliquity_deg,
                           orbital_distance_au=orbit.distance_au,
                           orbital_eccentricity=orbit.host_eccentricity,
                           star_mass_solar=orbit.star_mass, year_length_days=orbit.year_days,
                           day_length_hours=24)
        host = screen(host_cfg, [primary, *setup["host_moons"]], orbit.host_mass, extended=True)
        inner = orbit.distance_km * (1 - orbit.eccentricity)
        outer = orbit.distance_km * (1 + orbit.eccentricity)
        sibling_flux = 1361 * cfg.star_luminosity_solar / (orbit.distance_au * (1 - orbit.host_eccentricity)) ** 2
        host["forcing"] = [
            _forcing(moon, orbit.radius_km, orbit.moon_mass,
                     max(inner - moon["distance_km"], moon["distance_km"] - outer), sibling_flux, 0)
            for moon in setup["host_moons"]
        ]
        host["saved_climate"] = dict(
            **facts["insolation"], tidal_heating_wm2=facts["tidal_heating"]["climate_flux_wm2"])
    if stamp != revision(world_dir):
        raise ValueError("Sky inputs changed while reading; reopen the explorer")
    return dict(revision=stamp, world=world, host=host, forcing=forcing)

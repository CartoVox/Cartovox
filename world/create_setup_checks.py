"""Explain coupled Create settings without changing or vetoing author choices."""
from dataclasses import replace
import math

from .ui_text import Figure, Joined, Text

OCEAN_PROFILE = ("abyssal_floor_m", "oceanic_base_m", "slope_depth_m",
                 "shelf_depth_outer_m", "shelf_depth_inner_m")
MAGIC = {"n_themes", "power_radius_km", "leyline_max_km", "magic_source", "magic_cost", "draw_leylines"}
TIDAL = {"moon_mass_lunar", "moon_distance_km", "moon_orbital_period_days", "moon_inclination_deg",
         "tidal_amplification", "max_tidal_range_m"}
STARLIGHT = ("star_luminosity_solar", "orbital_distance_au", "stellar_irradiance_wm2")
HEAT = (*STARLIGHT, "atmospheric_greenhouse_c", "surface_pressure_bar")
#: Earth's mean surface temperature, K, which the climate's starlight offset
#: scales by the fourth root of the planet's sunlight (world/climate.py).
EARTH_MEAN_K = 288.0
#: Orbits this eccentric give one hot and one cold season whatever the tilt.
ECCENTRIC_SEASONS = 0.3
#: A year further than this factor from Kepler's for its orbit is named.
KEPLER_FACTOR = 3.0


def _figure(value):
    """A number as the checks say it: two significant figures, at most."""
    value = float(value)
    if value == 0 or not math.isfinite(value):
        return "0"
    digits = max(0, 1 - int(math.floor(math.log10(abs(value)))))
    return f"{round(value, digits):,.{digits}f}"


def _planet_checks(cfg, add):
    """Planet and orbit settings that leave a globe's climate honestly
    extreme (explained) or nonsensical (warned, with what to change). A
    Discord author's Universe Sandbox values wrecked the weather until they
    were set back to Earth's."""
    if getattr(cfg, "world_shape", "globe") != "globe":
        return
    from .climate import (WATER_CYCLE_BOIL_RAMP_C, WATER_CYCLE_COLD_C, boiling_point_c,
                          physical_temperature_c)
    from .exomoon import enabled as is_exomoon
    from .orbit import (EARTH_SOLAR_CONSTANT_WM2, REFERENCE_SOLAR_CONSTANT_WM2,
                        annual_mean_stellar_flux, fixed_orbital_state, kepler_year_earth_days,
                        resolve_spin_orbit)
    cfg = resolve_spin_orbit(cfg)
    irradiance = float(cfg.stellar_irradiance_wm2)
    luminosity, distance = float(cfg.star_luminosity_solar), float(cfg.orbital_distance_au)
    ratio = annual_mean_stellar_flux(fixed_orbital_state(cfg)) / REFERENCE_SOLAR_CONSTANT_WM2
    sunlight = _figure(ratio)
    # Stellar flux is the light at 1 AU from a one-Sun star; luminosity and
    # distance scale it again. Universe Sandbox shows the flux the planet
    # itself receives, which typed here counts the orbit twice.
    if (abs(irradiance / EARTH_SOLAR_CONSTANT_WM2 - 1.0) > 0.05
            and (abs(luminosity - 1.0) > 0.05 or abs(distance - 1.0) > 0.05)):
        add("starlight_counted_twice", Text(
            "Stellar flux is the starlight 1 AU from a one-Sun star; the star's luminosity and the "
            "orbit's distance then scale it, so this planet gets {sunlight} times Earth's sunlight. If "
            "you entered the flux your planet itself receives, set Stellar flux back to 1361 W/m² or "
            "set luminosity and distance to 1.", sunlight=sunlight), STARLIGHT)
    pressure = float(cfg.surface_pressure_bar)
    offsets = 5.5 * math.log2(max(pressure, 0.01)) + float(cfg.atmospheric_greenhouse_c)
    mean = float(physical_temperature_c(EARTH_MEAN_K * ratio ** 0.25 - 273.15 + offsets))
    boil = float(boiling_point_c(pressure))
    # The sunlight that would give a 15 °C mean under this air.
    mild = _figure(max((288.15 - offsets) / EARTH_MEAN_K, 0.01) ** 4)
    from . import runaway_greenhouse
    runaway = runaway_greenhouse.reading(cfg)
    boiled = runaway_greenhouse.stage(cfg)
    if not is_exomoon(cfg) and boiled is None and mean > boil - WATER_CYCLE_BOIL_RAMP_C:
        add("seas_boil", Text(
            "This planet would average about {temperature} °C, past the {boil} °C at which water boils "
            "under its air, so its seas boil away: almost no rain, rivers or lakes. For seas and weather "
            "like Earth's, bring its sunlight from {sunlight} to about {mild} times Earth's (luminosity, "
            "distance or Stellar flux) or lower the greenhouse warming.",
            temperature=f"{mean:,.0f}", boil=f"{boil:,.0f}", sunlight=sunlight, mild=mild), HEAT)
    elif not is_exomoon(cfg) and mean < WATER_CYCLE_COLD_C:
        add("frozen_world", Text(
            "This planet would average about {temperature} °C: frozen hard, with air too cold to carry "
            "water, so almost no rain or snow and no rivers. For seas and weather like Earth's, bring its "
            "sunlight from {sunlight} to about {mild} times Earth's (luminosity, distance or Stellar flux) "
            "or raise the greenhouse warming.",
            temperature=f"{mean:,.0f}", sunlight=sunlight, mild=mild), HEAT)
    _runaway_checks(cfg, add, runaway, boiled)
    eccentricity = float(cfg.orbital_eccentricity)
    if eccentricity >= ECCENTRIC_SEASONS:
        swing = ((1.0 + eccentricity) / max(1.0 - eccentricity, 1e-6)) ** 2
        add("eccentric_seasons", Text(
            "With an eccentricity of {eccentricity}, the planet gets {swing} times more starlight at its "
            "closest than at its farthest: one fierce summer and one deep winter a year for the whole "
            "planet, on top of the tilt's seasons. That is honest physics; lower the eccentricity for "
            "milder years.", eccentricity=_figure(eccentricity), swing=_figure(swing)),
            ("orbital_eccentricity",), "info")
    if is_exomoon(cfg) or str(cfg.spin_orbit_resonance or "none") != "none":
        return
    day_hours, year_days = float(cfg.day_length_hours), float(cfg.year_length_days)
    year_earth = year_days * day_hours / 24.0
    kepler = kepler_year_earth_days(distance, cfg.star_mass_solar)
    if max(year_earth / kepler, kepler / year_earth) > KEPLER_FACTOR:
        add("year_off_orbit", Text(
            "A planet {distance} AU from a star of {mass} Suns takes {kepler} Earth days to go round, but "
            "the year is set to {year} Earth days. The climate follows the year as set; to match the orbit, set the "
            "year to about {local} of its own days.",
            distance=_figure(distance), mass=_figure(cfg.star_mass_solar), kepler=_figure(kepler),
            year=_figure(year_earth), local=_figure(kepler * 24.0 / day_hours)),
            ("year_length_days", "orbital_distance_au", "star_mass_solar"), "info")


def _runaway_checks(cfg, add, runaway, boiled):
    """The runaway-greenhouse edge (world/runaway_greenhouse.py): past it, the
    seas a real planet would lose and the switch that lets them go; with the
    switch on, what the build makes of the world, or why it keeps the seas."""
    if runaway is None:
        return
    from . import runaway_greenhouse
    switch = ("runaway_greenhouse", "runaway_greenhouse_stage")
    if boiled is not None:
        told = runaway_greenhouse.describe(cfg)
        add("runaway_greenhouse", Joined((told["note"], told["outcome"])), switch, "info")
    elif runaway["past"] and not bool(getattr(cfg, "runaway_greenhouse", False)):
        add("runaway_edge", Text(
            "At {sunlight} times Earth's sunlight this planet is past the runaway-greenhouse edge "
            "({edge} times, for a planet of its mass round its star): a real one would lose its "
            "seas. CartoVox keeps them; turn on Let the seas boil away to build the world a "
            "runaway greenhouse leaves.",
            sunlight=Figure(runaway["sunlight"], ".2f"), edge=Figure(runaway["edge"], ".2f")),
            (*switch, *STARLIGHT), "info")
    elif bool(getattr(cfg, "runaway_greenhouse", False)):
        add("runaway_short", runaway_greenhouse.describe(cfg)["note"],
            (*STARLIGHT, *switch), "info")


def _checks(cfg, authored):
    rows = []

    def add(code, message, fields, level="warning"):
        rows.append(dict(code=code, message=message, fields=list(fields), level=level))

    if cfg.plate_speed_min > cfg.plate_speed_max:
        add("plate_motion_order", "Minimum plate motion exceeds the maximum. Review both motion rates.",
            ("plate_speed_min", "plate_speed_max"))
    depths = [getattr(cfg, key) for key in OCEAN_PROFILE]
    if any(a > b for a, b in zip(depths, depths[1:])):
        add("ocean_profile_order", "Ocean elevations are out of depth order. Review the abyssal floor, "
            "oceanic base, slope and shelves together.", OCEAN_PROFILE)
    if cfg.climate_samples_per_year not in (4, 8, 12):
        add("climate_sample_groups", "Climate sampling needs 4, 8 or 12 samples to form equal seasonal groups.",
            ("climate_samples_per_year",))
    if "terrain_sea_level_fraction" in authored and cfg.terrain_sea_level_auto:
        add("automatic_waterline", "The foundation water threshold is inactive while automatic waterline is on.",
            ("terrain_sea_level_auto", "terrain_sea_level_fraction"), "info")
    if "terrain_guide_strength" in authored and "guide" not in (cfg.terrain_land_heights, cfg.terrain_sea_floor):
        add("foundation_guide_mode", "Foundation guidance strength needs Guide mode for land heights or "
            "seafloor heights.", ("terrain_land_heights", "terrain_sea_floor", "terrain_guide_strength"), "info")
    if authored & MAGIC and not cfg.fantasy_enabled:
        add("fantasy_disabled", "Magic and leyline settings depend on the fantasy layer, which is off.",
            ("fantasy_enabled",), "info")
    if authored & TIDAL and not cfg.tides_enabled:
        add("tides_disabled", "Moon facts are retained, but tidal simulation is off.", ("tides_enabled",), "info")
    from .exomoon import HOST_SETTINGS, describe as describe_exomoon, derived_fields
    if authored & HOST_SETTINGS and not cfg.exomoon_enabled:
        add("exomoon_off", "Giant host settings are kept, but this world does not orbit a giant "
            "planet.", ("exomoon_enabled",), "info")
    if cfg.exomoon_enabled:
        # The host decides these (world/exomoon.py); what was typed is replaced.
        replaced = sorted(authored & (set(derived_fields(cfg)) - {"rotation_direction",
                                                                  "illumination_mode"}))
        if replaced:
            add("exomoon_sets", "The giant host sets the day, year, tilt and moon of a world "
                "that orbits it; the values typed for them are replaced.", replaced, "info")
        plausibility = describe_exomoon(cfg)["plausibility"]
        if not plausibility["plausible"]:
            add("exomoon_orbit", plausibility["note"], ("exomoon_distance_km",))
    _planet_checks(cfg, add)
    if "atlas_memory_guard" in authored and not cfg.atlas_memory_guard:
        add("atlas_memory_guard", "Atlas memory protection is off. Large output settings can exceed "
            "available memory.", ("atlas_memory_guard",))
    return rows


def review(cfg, authored=(), proposed=None):
    """Current effective settings plus the explicit pending Advanced changes.

    Proposed checks deliberately leave unapplied planet/brief suggestions out;
    the UI labels their scope. They are guidance, never a build refusal.
    """
    authored = set(authored)
    current = _checks(cfg, authored)
    changes = dict(proposed or {})
    after = _checks(replace(cfg, **changes), authored | changes.keys()) if changes else current
    after_codes = {row["code"] for row in after}
    rows = [dict(row, scope="current", resolved_by_suggestions=row["code"] not in after_codes)
            for row in current]
    current_codes = {row["code"] for row in current}
    rows.extend(dict(row, scope="proposed", resolved_by_suggestions=False)
                for row in after if row["code"] not in current_codes)
    return rows

"""Equilibrium and coastal-amplification tide model.

This is intentionally a climatological layer.  It derives the astronomical
tide-raising potential from the star, moon, planet size and surface gravity,
then estimates where shelves and funnel-shaped coasts amplify that signal.  It
does not step an hourly shallow-water equation, so the result is a typical
range and intertidal footprint rather than a tide table for a particular day.
"""

from __future__ import annotations

import math
import os

import numpy as np

from .calendar import is_moonless
from .config import rotation_sign
from .orbit import (AU_KM, EARTH_GRAVITY_MS2, EARTH_RADIUS_KM,
                    LUNAR_MASS_EARTH, SOLAR_MASS_EARTH,
                    fixed_orbital_state)
from .sphere import jump_flood_distance, smoothstep

#: Share of the equilibrium range times a closed basin's angular span that
#: its shores rise and fall (see `Tides._closed_basin_ranges`).
CLOSED_BASIN_SHARE = 0.5


def semidiurnal_period_hours(day_length_hours: float,
                             moon_orbital_period_days: float,
                             moon_mass_lunar: float,
                             spin="prograde") -> float:
    """Hours from one high tide to the next.

    With a moon, the moon's tide sets the rhythm: the ground turns a little
    more than once to face the moon again, because the moon has moved along
    its orbit meanwhile. A moonless world (a moon of no mass) has only its
    star's tide. ``day_length_hours`` is the local solar day — the day the
    calendar counts the year in, and Earth's 24 hours rather than its 23.93
    hour sidereal turn — so the star crosses the meridian once a day and its
    two bulges pass every half day, as Earth's solar tide does every 12 hours.
    A retrograde world turns against the moon's orbit, so the ground meets
    the moon a little *sooner* each turn and the two rates add instead of
    subtracting. ``spin`` is the world's config or a bare direction, read by
    ``config.rotation_sign``, so a planet turned over by a tilt past 90
    degrees counts as retrograde here too.
    """
    if is_moonless(moon_mass_lunar):
        return float(day_length_hours) / 2.0
    # Both in Earth days: the moon's period is set in the world's own local
    # days (the calendar and setting help read it so), each day_length_hours long.
    rotation_days = float(day_length_hours) / 24.0
    orbit_days = max(float(moon_orbital_period_days) * rotation_days, 1e-6)
    if rotation_sign(spin) < 0:
        relative_cycles_day = 1.0 / rotation_days + 1.0 / orbit_days
    else:
        relative_cycles_day = abs(1.0 / rotation_days - 1.0 / orbit_days)
    if relative_cycles_day < 1e-9:
        return float("inf")
    return 24.0 / (2.0 * relative_cycles_day)


def planet_mass_earth(cfg) -> float:
    """The planet's mass in Earth masses, from its gravity and radius."""
    radius_km = float(cfg.radius_km)
    return max(float(cfg.gravity) / EARTH_GRAVITY_MS2
               * (radius_km / EARTH_RADIUS_KM) ** 2, 1e-9)


def moon_equilibrium_range_m(radius_km: float, planet_mass: float, moon) -> float:
    """The equilibrium tide range one moon raises, in metres: R (m / M)
    (R / d)^3 from mean sea level, doubled to a range and projected by the
    orbit's inclination. Moons' ranges add: at springs every tide is in
    step, so the coast's forcing is their sum (``Tides.run``)."""
    distance = max(float(moon["distance_km"]), radius_km * 1.01)
    amplitude = (radius_km * 1000.0
                 * (float(moon["mass_lunar"]) * LUNAR_MASS_EARTH / planet_mass)
                 * (radius_km / distance) ** 3)
    amplitude *= 0.75 + 0.25 * abs(math.cos(math.radians(float(moon["inclination_deg"]))))
    return float(2.0 * amplitude)


def added_moons(cfg):
    """The moons added in the world's Sky setup (``sky_scenario.json``,
    world/sky_observatory.py), or none: a world without the file, or whose
    file cannot be read, has none."""
    out_dir = getattr(cfg, "out_dir", None)
    if not out_dir or not os.path.isfile(os.path.join(out_dir, "sky_scenario.json")):
        return []
    from .sky_observatory import load
    try:
        return list(load(out_dir)["moons"])
    except (OSError, ValueError):
        return []


def added_moon_month_local_days(cfg, moon) -> float:
    """An added moon's month in the world's own days: Kepler's law
    calibrated on Earth's Moon, as the sky draws it
    (world/sky_observatory.py ``bodies``)."""
    planet = (float(cfg.gravity) / EARTH_GRAVITY_MS2
              * (float(cfg.radius_km) / EARTH_RADIUS_KM) ** 2)
    return (27.3217 * (float(moon["distance_km"]) / 384400.) ** 1.5
            * math.sqrt((1 + LUNAR_MASS_EARTH)
                        / (planet + float(moon["mass_lunar"]) * LUNAR_MASS_EARTH))
            * 24 / float(cfg.day_length_hours))


class Tides:
    def __init__(self, grid, cfg, elevation, land, orbital_state=None, lake=None):
        self.g = grid
        self.cfg = cfg
        self.elev = np.asarray(elevation, dtype=np.float64)
        self.land = np.asarray(land, dtype=bool)
        self.ocean = ~self.land
        # Lakes lie on land (world/sea_basins.py); without them, a pond near
        # the coast took the ocean's tide as land does, and the coastal
        # funnel around it made it the most macrotidal water on the map.
        self.lake = (np.zeros_like(self.land) if lake is None
                     else np.asarray(lake, dtype=bool) & self.land)
        self.orbit = fixed_orbital_state(cfg, orbital_state)
        self.enabled = bool(getattr(cfg, "tides_enabled", True))
        # The moon of a giant: the host's static bulge is a fixed shape, and
        # only its eccentricity tide rises and falls (world/exomoon.py).
        from .exomoon import enabled as is_exomoon, tide_terms
        self.host = tide_terms(cfg) if is_exomoon(cfg) else None

    def _equilibrium_components(self):
        cfg = self.cfg
        radius_km = float(cfg.radius_km)
        planet_mass_earth = (
            float(cfg.gravity) / EARTH_GRAVITY_MS2
            * (radius_km / EARTH_RADIUS_KM) ** 2)
        planet_mass_earth = max(planet_mass_earth, 1e-9)

        moon_mass = self._moon_mass()
        moon_distance = max(float(getattr(cfg, "moon_distance_km", 384400.0)),
                            radius_km * 1.01)
        lunar_amplitude = (
            radius_km * 1000.0
            * (moon_mass * LUNAR_MASS_EARTH / planet_mass_earth)
            * (radius_km / moon_distance) ** 3)

        star_distance_km = self.orbit.semi_major_axis_au * AU_KM
        stellar_amplitude = (
            radius_km * 1000.0
            * (self.orbit.star_mass_solar * SOLAR_MASS_EARTH
               / planet_mass_earth)
            * (radius_km / star_distance_km) ** 3)

        # Each equilibrium amplitude is measured from mean sea level; a range
        # spans low to high tide. Inclined lunar orbits spread rather than erase
        # the forcing, so only a modest projection factor belongs here.
        inclination = np.deg2rad(float(getattr(
            cfg, "moon_inclination_deg", 5.1)))
        lunar_amplitude *= 0.75 + 0.25 * abs(np.cos(inclination))
        return float(2.0 * lunar_amplitude), float(2.0 * stellar_amplitude)

    def extra_moon_ranges(self):
        """The equilibrium range each extra moon of the world's sky raises
        (``sky_scenario.json``, world/sky_observatory.py), by name: the same
        tide-raising law as the dominant moon's, R (m / M) (R / d)^3, each
        doubled from mean sea level to a range and projected by its orbit's
        inclination. A world whose sky has no extra moons has none."""
        radius_km = float(self.cfg.radius_km)
        mass = planet_mass_earth(self.cfg)
        return {str(moon["name"]): moon_equilibrium_range_m(radius_km, mass, moon)
                for moon in added_moons(self.cfg)}

    def _leading_moon(self):
        """The mass and month (local days) of the moon whose tide sets the
        rhythm: the dominant moon's, unless a moon added in the sky raises a
        larger equilibrium tide than it does (or the dominant moon has no
        mass), when that moon's own. A host-locked moon's rhythm is its
        host's, and a world with no added moons keeps the dominant moon's."""
        cfg = self.cfg
        own = (self._moon_mass(), getattr(cfg, "moon_orbital_period_days", 27.3217))
        if self.host:
            return own, None
        moons = added_moons(cfg)
        if not moons:
            return own, None
        radius_km = float(cfg.radius_km)
        mass = planet_mass_earth(cfg)
        lead = max(moons, key=lambda moon: moon_equilibrium_range_m(radius_km, mass, moon))
        lunar_range, _ = self._equilibrium_components()
        if moon_equilibrium_range_m(radius_km, mass, lead) <= lunar_range:
            return own, None
        return ((float(lead["mass_lunar"]), added_moon_month_local_days(cfg, lead)),
                str(lead["name"]))

    def _moon_mass(self):
        return max(float(getattr(self.cfg, "moon_mass_lunar", 0.0)), 0.0)

    def _semidiurnal_period_hours(self):
        (moon_mass, moon_month), _name = self._leading_moon()
        if (getattr(self.cfg, "illumination_mode", "rotating") == "fixed"
                and is_moonless(moon_mass)):
            return None  # stationary stellar direction cannot cross a meridian
        return semidiurnal_period_hours(
            self.cfg.day_length_hours,
            moon_month,
            moon_mass,
            self.cfg)

    def _closed_basin_ranges(self, basins, equilibrium):
        """Each enclosed inland sea's own tide, indexed by basin label.

        Water cut off from the ocean cannot be filled and emptied by it; it
        only tilts under the tide-raising force, rising at one shore as it
        falls at the other. Across a basin spanning an angle ``L / R`` of the
        planet the equilibrium surface differs by about the equilibrium
        range times that angle, and a basin seldom lies along the tide's own
        direction, so half of it is kept -- a few centimetres in a Black Sea,
        as there. No shelf or funnel amplifies it: those are the ocean wave
        shoaling into a coast, and no ocean wave arrives. Label 0, the world
        ocean, is not a closed basin and reads 0 here.
        """
        from .analysis import span_km
        count = int(basins.max()) + 1 if basins.size else 0
        ranges = np.zeros(max(count, 1), dtype=np.float64)
        records = []
        radius = max(float(self.g.radius_km), 1e-9)
        area = self.g.cell_area_km2
        for label in range(1, count):
            cells = np.argwhere(basins == label)
            span = span_km(self.g, cells)
            ranges[label] = equilibrium * min(
                1.0, CLOSED_BASIN_SHARE * span / radius)
            records.append({
                "area_km2": float(area[cells[:, 0], cells[:, 1]].sum()),
                "span_km": float(span),
                "range_m": float(ranges[label]),
            })
        return ranges, records

    def run(self):
        g, cfg = self.g, self.cfg
        lunar_range, stellar_range = self._equilibrium_components()
        fixed_light = getattr(cfg, "illumination_mode", "rotating") == "fixed"
        static_stellar_range = stellar_range if fixed_light else 0.0
        if fixed_light:
            # A stationary stellar tide is a potential shape, not a periodic
            # rise/fall. This layer reports intertidal forcing only.
            stellar_range = 0.0
        host_range = self.host["periodic_range_m"] if self.host else 0.0
        # Extra moons the author placed in the sky raise tides of their own,
        # which come into step with the others at springs.
        extra = self.extra_moon_ranges()
        extra_range = float(sum(extra.values()))
        equilibrium = lunar_range + stellar_range + host_range + extra_range
        if not self.enabled:
            equilibrium = 0.0

        neighbours = g.neighbors8(self.land)
        coast_land = self.land & ~np.all(neighbours, axis=0)
        coast_ocean = self.ocean & np.any(neighbours, axis=0)
        shoreline = coast_land | coast_ocean
        distance, _ = jump_flood_distance(g, shoreline)

        # Only water the world ocean reaches rides the ocean's tide. An
        # enclosed inland sea has a small tide of its own (see
        # `_closed_basin_ranges`), and water too small to be a sea is a lake
        # with none. See world/sea_basins.py.
        from .sea_basins import sea_basins
        basins, _ = sea_basins(g, self.ocean)
        open_ocean = self.ocean & (basins == 0)

        # Broad shelves give the wave time to shoal; locally enclosed water is
        # a proxy for bays and tapering channels. Both fields are smooth at
        # hundreds of kilometres because the history grid cannot resolve a
        # harbour-scale fluid mesh honestly.
        shallow_ocean = open_ocean * smoothstep(-1800.0, -30.0, self.elev)
        shelf = g.smooth_km(shallow_ocean.astype(float), 360.0)
        local_land = g.smooth_km(self.land.astype(float), 520.0)
        # High amplification belongs to genuinely enclosed/tapering shores,
        # not every ordinary coast. Keeping the funnel response steep gives
        # open coasts modest ranges while still allowing Bay-of-Fundy-like
        # outliers to emerge from the map's own shape.
        funnel = smoothstep(0.42, 0.78, local_land)
        coastal = np.exp(-distance / 260.0)
        latitude_response = 0.72 + 0.28 * np.cos(g.lat2d) ** 2
        amplification = 0.70 + coastal * (
            1.25 * shelf + 7.2 * funnel ** 2.0)
        amplification *= latitude_response
        amplification *= max(float(getattr(cfg, "tidal_amplification", 1.0)), 0.0)

        max_range = max(float(getattr(cfg, "max_tidal_range_m", 18.0)), 0.0)
        tidal_range = equilibrium * amplification
        closed_basins = []
        if not np.array_equal(open_ocean, self.ocean) or self.lake.any():
            # Every cell takes the tide of the water nearest it: the ocean's,
            # an inland sea's own, or a lake's none -- a lake on the land
            # mask as much as enclosed water off it.
            closed, closed_basins = self._closed_basin_ranges(
                basins, equilibrium)
            water = self.ocean | self.lake
            labels = np.where(self.lake, -1, basins)
            _, nearest = jump_flood_distance(g, water, labels=labels)
            own = np.where(nearest > 0, closed[np.maximum(nearest, 0)], 0.0)
            tidal_range = np.where(nearest == 0, tidal_range,
                                   own * latitude_response)
        self.tidal_range_m = np.clip(
            tidal_range, 0.0, max_range).astype(np.float32)
        self.coastal_range_m = np.where(
            distance <= 320.0, self.tidal_range_m, 0.0).astype(np.float32)

        # Fractional cell coverage acknowledges that a climate cell contains a
        # shoreline below its centre elevation. First estimate which side of
        # the unresolved beach profile the cell centre occupies, then cap it by
        # an actual shore-band width. Without that geometric cap a 200 km
        # preview cell could become 100% tidal flat merely because its centre
        # happened to be near sea level.
        half_range = 0.5 * self.coastal_range_m
        coastal_relief_scale = max(8.0, np.pi * g.radius_km / g.h * 0.7)
        land_fraction = np.clip(
            (half_range + coastal_relief_scale - self.elev)
            / coastal_relief_scale, 0.0, 1.0)
        sea_fraction = np.clip(
            (self.elev + half_range + coastal_relief_scale)
            / coastal_relief_scale, 0.0, 1.0)
        land_fraction = land_fraction * land_fraction * (3.0 - 2.0 * land_fraction)
        sea_fraction = sea_fraction * sea_fraction * (3.0 - 2.0 * sea_fraction)
        beach_slope = 0.0015 + 0.0040 * (1.0 - np.clip(shelf, 0.0, 1.0))
        intertidal_width_km = np.clip(
            self.coastal_range_m / np.maximum(beach_slope * 1000.0, 1e-9),
            0.0, 20.0)
        cell_width_km = np.sqrt(np.maximum(g.cell_area_km2, 1e-9))
        # Half the unresolved band is assigned to the land shore cell and half
        # to the adjacent sea cell, avoiding double-counting its full width.
        shore_band_cap = np.clip(
            0.5 * intertidal_width_km / cell_width_km, 0.0, 0.65)
        self.intertidal_fraction = np.where(
            coast_land, land_fraction * shore_band_cap,
            np.where(coast_ocean, sea_fraction * shore_band_cap,
                     0.0)).astype(np.float32)
        # A narrow but real band should affect a coastal cell's biome even when
        # it occupies only a few tenths of a percent of a coarse global cell.
        self.intertidal = self.intertidal_fraction > 0.001
        self.macrotidal = shoreline & (self.coastal_range_m >= 4.0)

        coast_values = self.coastal_range_m[shoreline]
        if coast_values.size:
            median = float(np.median(coast_values))
            p95 = float(np.percentile(coast_values, 95))
            maximum = float(np.max(coast_values))
            macro_share = float(np.mean(coast_values >= 4.0))
        else:
            median = p95 = maximum = macro_share = 0.0
        spring = lunar_range + stellar_range
        neap = abs(lunar_range - stellar_range)
        if self.host:
            # The host's once-an-orbit tide falls in and out of step with
            # the star's twice-a-day one, as a moon's does on a planet.
            spring = host_range + stellar_range
            neap = abs(host_range - stellar_range)
        if extra:
            # Every tide in step at springs; at neaps as far out of step as
            # they can fall, the largest against all the rest.
            parts = [host_range if self.host else lunar_range, stellar_range, *extra.values()]
            spring = float(sum(parts))
            neap = max(2.0 * max(parts) - spring, 0.0)
        if not self.enabled:
            spring_to_neap = 0.0
        elif extra:
            spring_to_neap = float(spring / max(neap, 1e-9)) if neap > 0.0 else None
        elif self.host:
            spring_to_neap = (float(spring / max(neap, 1e-9))
                              if host_range > 0.0 else None)
        elif is_moonless(self._moon_mass()):
            # Springs and neaps are the moon's tide falling in and out of step
            # with the star's; with no moon the range is the same every day,
            # and there is no ratio to state.
            spring_to_neap = None
        else:
            spring_to_neap = float(spring / max(neap, 1e-9))
        self.stats = {
            "enabled": self.enabled,
            "model": "equilibrium tide with shelf and coastal-funnel amplification",
            "is_hourly_hydrodynamic_simulation": False,
            "illumination_mode": getattr(cfg, "illumination_mode", "rotating"),
            "static_stellar_equivalent_range_m": static_stellar_range,
            "fixed_illumination_scope": ("Stationary stellar potential excluded from periodic/intertidal range; lunar timing retains independently configured spin as an approximation." if fixed_light else None),
            "lunar_equilibrium_range_m": lunar_range if self.enabled else 0.0,
            "stellar_equilibrium_range_m": stellar_range if self.enabled else 0.0,
            "equilibrium_range_m": equilibrium,
            "semidiurnal_period_hours": self._semidiurnal_period_hours(),
            "spring_to_neap_range_ratio": spring_to_neap,
            "median_coastal_range_m": median,
            "p95_coastal_range_m": p95,
            "maximum_coastal_range_m": maximum,
            "macrotidal_coast_share": macro_share,
            "intertidal_area_km2": float(np.sum(
                g.cell_area_km2 * self.intertidal_fraction)),
            # Enclosed seas the ocean's tide cannot reach, each with its own.
            "inland_seas": closed_basins,
        }
        if extra:
            # Said only where the sky holds extra moons, so a world without
            # them records its tides as it always did.
            self.stats["extra_moon_equilibrium_range_m"] = {
                name: (value if self.enabled else 0.0) for name, value in extra.items()}
            _lead, name = self._leading_moon()
            if name is not None:
                # An added moon that outpulls the dominant one sets the
                # rhythm of high and low water.
                self.stats["semidiurnal_moon"] = name
        if self.host:
            self.stats.update({
                "host_static_bulge_m": self.host["static_range_m"],
                "host_equilibrium_range_m": host_range if self.enabled else 0.0,
                "host_tide_period_hours": self.host["period_hours"],
                "host_tide_scope": ("Host-locked moon: the host's static bulge is a "
                                    "fixed shape; only the eccentricity tide (6 e H, once "
                                    "an orbit) rises and falls. An approximation."),
            })
        return self

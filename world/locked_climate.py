"""A tidally locked world's climate: one face to its star for good.

A world in 1:1 spin-orbit resonance (world/orbit.py ``spin_orbit_fields``)
keeps its star fixed over one point of its surface. There is no day and
night to average: the day side is lit for ever, the night side never, and
everything the climate does is a response to that one standing pattern of
heating. This module is the reduced-order model of that response the
climate solver (world/climate.py) reads in place of its rotating-world
belts. It is analytic and parametrised fields on the world's grid, sized
by the planet's own atmosphere, rotation and ocean; it is not a general
circulation model. The physics, and the papers each piece follows, are
set out in
docs/scientific-evidence/tidal-lock-climate-2026-11-26/README.md.

* Temperature is radiative balance with the day's heat carried round by
  the air and the sea. Along each circle of latitude the air carries the
  absorbed sunlight downstream over a reach ``ell = U * tau_rad`` before it
  radiates it away (Cowan & Agol 2011, ApJ 729:54): a thick column holds
  its heat longer, so it carries more of it to the night and the day-night
  contrast falls (Koll & Abbot 2016, ApJ 825:99; Wordsworth 2015, ApJ
  806:180). The same reach shifts the warmest ground east of the
  substellar point. The sea carries a further share toward the terminator
  and into the night side (Hu & Yang 2014, PNAS 111:629). The thick deck of
  cloud over the substellar storm raises the day side's albedo (Yang,
  Cowan & Abbot 2013, ApJL 771:L45), less on a fast rotator, whose cloud
  is carried east (Yang et al. 2014, ApJL 787:L2).
* The air converges on the substellar point and rises there in one
  permanent storm, and returns aloft to the night side. Its heating raises
  a Matsuno-Gill pattern (Matsuno 1966; Gill 1980, QJRMS 106:447): a Kelvin
  low east along the equator and a pair of Rossby lows, cyclones, off the
  equator to the west, whose eddies pump the equatorial superrotating jet
  (Showman & Polvani 2011, ApJ 738:71). How much of that pattern a world
  has depends on how its equatorial deformation radius compares with its
  size: a slow rotator's waves span the planet and its flow runs straight
  from night to day (Merlis & Schneider 2010; Haqq-Misra et al. 2018).
* The return flow aloft carries a small share of the storm's water to the
  night side, where it falls as snow on the cold trap (Leconte et al. 2013,
  A&A 554:A69; Menou 2013).

The tilt of a locked world is taken to have been eroded by the same tides
that locked its spin (Heller, Leconte & Barnes 2011, A&A 528:A27): its
seasons come from the orbit's eccentricity alone, as its star's light
rises and falls with its distance.
"""
from __future__ import annotations

import math

import numpy as np

from .sphere import smoothstep

#: Gas constant of dry air, J/(kg K).
R_DRY_AIR = 287.0
#: Earth's surface gravity, m/s^2, against which a column's mass is read.
EARTH_GRAVITY = 9.81
#: Global-mean surface temperature of the calibrated Earth-like world, K,
#: under the reference starlight (``orbit.REFERENCE_SOLAR_CONSTANT_WM2``):
#: the level ``Climate`` restores on every world (its radiative offset).
REFERENCE_MEAN_K = 288.0
#: Earth's planetary albedo, which that calibrated level already contains;
#: the substellar cloud deck is read as a rise above it.
EARTH_ALBEDO = 0.30
#: The rise in albedo under a full substellar cloud deck on a slow rotator
#: over open sea (Yang, Cowan & Abbot 2013: planetary albedo near 0.5-0.6
#: against about 0.35 for the same world spinning freely).
CLOUD_ALBEDO_RISE = 0.24
#: The share of that rise a fast rotator loses as its cloud moves east of
#: the substellar point (Yang et al. 2014).
CLOUD_FAST_ROTATOR_LOSS = 0.6
#: How far downstream, in planetary radii, a one-bar column on an
#: Earth-sized, Earth-gravity world carries the day's heat before
#: radiating it away (``ell = U tau_rad``). It scales as the column's mass
#: and the inverse cube of its temperature (tau_rad = c_p p / (g sigma T^3)).
#: Set so a one-bar ocean world's night side averages some 55 K under its
#: day side and its antistellar sea about -45 °C, the range slab and
#: dynamic-ocean GCMs give (Yang, Cowan & Abbot 2013; Hu & Yang 2014), and
#: a dry one-bar land world's some 95 K (Koll & Abbot 2016; Leconte et al.
#: 2013).
ADVECTIVE_REACH_RADII = 1.2
#: The longest reach counted: past it the column is already uniform.
ADVECTIVE_REACH_MAX_RADII = 12.0
#: The poleward spread of the day's heat at a one-bar column, km, by the
#: eddies and the overturning; it widens as the square root of the reach
#: and with the world's ``heat_transport_passes`` (14 by default).
MERIDIONAL_REACH_KM = 1800.0
MERIDIONAL_REACH_LIMITS_KM = (250.0, 4500.0)
#: The share of the column's heat the sea carries on toward the terminator
#: on an all-ocean world (Hu & Yang 2014: ocean dynamics warm the night
#: side by 20-30 K and double the open water). Smaller seas carry less.
OCEAN_HEAT_SHARE = 0.45
#: The sea's own reach, planetary radii downstream along the equatorial jet
#: it is driven into, and the spread of its gyres, km.
OCEAN_REACH_RADII = 0.9
OCEAN_GYRE_KM = 2200.0
#: An open sea's surface cannot run much hotter than this, °C: evaporation
#: and deep convection carry the rest of the heat away, the tropical
#: thermostat (Pierrehumbert 1995, J. Atmos. Sci. 52:1784). A third of
#: every degree above it is kept.
SEA_THERMOSTAT_C = 30.0
SEA_THERMOSTAT_KEEP = 0.3
#: The coldest ground the model returns, K: starlight scattered round the
#: limb and the planet's own heat keep even an airless night above it.
NIGHT_FLOOR_K = 40.0
#: Buoyancy frequency, 1/s, and the troposphere's depth in scale heights,
#: for the first baroclinic gravity wave c = N H_trop / pi that sets the
#: equatorial deformation radius (c R / 2 Omega)^1/2.
BUOYANCY_FREQUENCY_S = 0.01
TROPOSPHERE_SCALE_HEIGHTS = 2.0
#: A world whose equatorial deformation radius is this share of its own
#: radius sits halfway between the slow rotator's direct day-night flow
#: and the fast rotator's Gill pattern and jet.
ROTATOR_DEFORMATION_SHARE = 0.6
#: How long the Kelvin and Rossby waves of the Gill pattern last before
#: friction and radiation damp them, days. The Kelvin wave runs east at c
#: over that time; the Rossby wave west at a third of it (Gill 1980).
GILL_DAMPING_DAYS = 1.5
#: The Gill pattern's depth against the day-night thermal low's.
GILL_PRESSURE_SHARE = 0.6
#: The share of the ground's day-night contrast the sea-level pressure
#: feels, and the shortest scale it varies on. Above the boundary layer the
#: air's temperature is nearly uniform, the weak temperature gradient a
#: slowly turning world holds (Pierrehumbert 1995; Merlis & Schneider
#: 2010), and over the night side an inversion parts the frozen ground from
#: the air above it (Joshi 2003): the low is the boundary layer's, smooth
#: over the planet, a few hPa per ten degrees as the Walker cell's is.
THERMAL_PRESSURE_SHARE = 0.4
PRESSURE_SCALE_RADII = 0.25
#: The jet's speed, against sqrt(R_d dT) of the day-night contrast
#: (Showman & Polvani 2011's jet runs at tens of m/s for contrasts of tens
#: of K), at the surface and at the level the moisture rides.
JET_GAIN = 0.15
JET_SURFACE_SHARE = 0.3
JET_CARRIER_SHARE = 0.55
#: The jet's half-width, degrees of latitude: the deformation radius,
#: within these bounds.
JET_WIDTH_LIMITS_DEG = (8.0, 30.0)
#: The substellar storm: deep convection within the first angle of the
#: point the warmest ground leans toward, fading to none at the second.
STORM_INNER_DEG = 45.0
STORM_OUTER_DEG = 75.0
#: The share of the warmest ground's eastward lean the storm follows, and
#: the furthest it leans, degrees.
STORM_LEAN_SHARE = 0.5
STORM_LEAN_MAX_DEG = 20.0
#: Ekman suction under the storm's permanent cyclone, m/s, which lifts cold
#: water to the surface as a hurricane's wake does (Price 1981, J. Phys.
#: Oceanogr. 11:153); a slow rotator's weaker swirl draws less.
SUBSTELLAR_UPWELLING_MS = 4.0e-6
SLOW_ROTATOR_UPWELLING_SHARE = 0.35
#: Under the storm the thermocline the suction lifts lies this share as
#: close under the surface as in the equatorial waveguide: the warm pool's
#: own heating keeps it deep, so a few degrees, not a cold tongue's six.
STORM_THERMOCLINE_SHARE = 0.5
#: The share of the storm's rain whose water the return flow carries aloft
#: to the night side, and where it falls: beyond the terminator, most of it
#: deep in the night (Leconte et al. 2013; night-side snowfall of a few
#: tenths of a millimetre a day against several under the storm).
RETURN_SNOW_SHARE = 0.05
RETURN_SNOW_MU = (-0.03, -0.4)
#: The storm's rain counted for that export starts this far into the day.
RETURN_SOURCE_MU = (0.05, 0.25)


def is_tidally_locked(cfg) -> bool:
    """True for a globe in 1:1 spin-orbit resonance under its fixed star.

    A moon is locked to its host instead (world/exomoon.py), a disc or a
    flat world has its own sun, and Permanent day/night chosen on its own,
    without the lock, keeps the approximate climate it always had.
    """
    return (str(getattr(cfg, "spin_orbit_resonance", "none") or "none") == "1:1"
            and getattr(cfg, "illumination_mode", "rotating") == "fixed"
            and not bool(getattr(cfg, "exomoon_enabled", False))
            and str(getattr(cfg, "world_shape", "globe") or "globe") == "globe")


def stellar_cosine(lat_rad, lon_rad, substellar_lat_deg, substellar_lon_deg):
    """The cosine of the star's zenith angle, negative on the night side:
    1 at the substellar point, -1 at the antistellar point."""
    slat, slon = np.deg2rad([substellar_lat_deg, substellar_lon_deg])
    return (np.sin(lat_rad) * np.sin(slat)
            + np.cos(lat_rad) * np.cos(slat) * np.cos(lon_rad - slon))


def lag_along_rows(grid, field, reach_km, direction, circle_km=None):
    """``field`` carried downstream along each circle of latitude.

    The steady balance of a field advected at U and relaxed to its source
    over tau, ``G + ell dG/ds = F`` with ``ell = U tau`` and ``s`` the
    distance along the row in ``direction`` (+1 east, -1 west): each
    row's Fourier mode k is kept by 1 / (1 + i k ell). The row's mean is
    untouched, so the heat is moved and none is made or lost. Near the
    poles a row is short and its modes are damped away, as a ring of air
    that circles the pole in hours mixes through. ``circle_km`` is each
    row's radius about the axis, km; the grid's own by default.
    """
    if reach_km <= 0.0:
        return np.array(field, dtype=float)
    width = grid.w
    if circle_km is None:
        circle_km = grid.radius_km * np.maximum(np.cos(grid.lat), 0.05)
    modes = np.fft.rfftfreq(width, d=1.0 / width)
    k = modes[None, :] / np.asarray(circle_km, dtype=float)[:, None]
    keep = 1.0 / (1.0 + 1j * float(direction) * k * float(reach_km))
    spectrum = np.fft.rfft(np.asarray(field, dtype=float), axis=1)
    return np.fft.irfft(spectrum * keep, n=width, axis=1)


def _area_mean(grid, field, where=None):
    area = grid.cell_area_km2
    if where is None:
        return float(np.average(field, weights=area))
    weights = area * where
    return float(np.sum(field * weights) / max(float(np.sum(weights)), 1e-12))


class LockedClimate:
    """The standing response of one tidally locked world to its star.

    Built once per climate run from the grid, the settings and the sea;
    every field it returns is a pure function of them, so two runs of the
    same world agree to the bit.
    """

    def __init__(self, grid, cfg, ocean, spin):
        self.g = grid
        self.cfg = cfg
        self.ocean = np.asarray(ocean, dtype=bool)
        self.spin = float(spin)
        self.substellar = (float(cfg.substellar_lat_deg), float(cfg.substellar_lon_deg))
        self.mu = stellar_cosine(grid.lat2d, grid.lon2d, *self.substellar)
        radius_m = float(grid.radius_km) * 1000.0
        gravity = max(float(cfg.gravity), 0.1)
        self.pressure_bar = float(cfg.surface_pressure_bar)
        self.column = self.pressure_bar * EARTH_GRAVITY / gravity
        self.ocean_share = _area_mean(grid, self.ocean.astype(float))
        self.wet = grid.smooth_km(self.ocean.astype(float), 1200.0)

        # Rotation: the equatorial deformation radius against the planet's.
        omega = 2.0 * math.pi / (float(cfg.day_length_hours) * 3600.0)
        mean_k = REFERENCE_MEAN_K
        scale_height_m = R_DRY_AIR * mean_k / gravity
        self.wave_speed_ms = (BUOYANCY_FREQUENCY_S * TROPOSPHERE_SCALE_HEIGHTS
                              * scale_height_m / math.pi)
        self.deformation_km = math.sqrt(
            self.wave_speed_ms * radius_m / (2.0 * omega)) / 1000.0
        ratio = self.deformation_km / (ROTATOR_DEFORMATION_SHARE * float(grid.radius_km))
        #: 1 for a fast rotator's Gill pattern and jet, toward 0 for a slow
        #: rotator's direct night-to-day flow.
        self.rotator = 1.0 / (1.0 + ratio * ratio)
        self.jet_width_deg = float(np.clip(
            math.degrees(self.deformation_km / float(grid.radius_km)),
            *JET_WIDTH_LIMITS_DEG))
        self.reach_km = None
        self.contrast_c = None

    def ring_transmission(self, spec):
        """The share of the star's light each cell keeps under the rings
        (world/planetary_system.py ``rings``): the star never moves, so
        their shadow is one band that never moves either. Rings in the
        plane of an equator the star stands over are edge-on to it and
        cast none. Made once."""
        found = getattr(self, "_ring_transmission", None)
        if found is None:
            from .planetary_system import ring_crossing, ring_normal, transmission
            slat, slon = np.deg2rad(self.substellar)
            star = np.array([math.cos(slat) * math.cos(slon),
                             math.cos(slat) * math.sin(slon), math.sin(slat)])
            radius, mu = ring_crossing(self.g.xyz, star, ring_normal(spec["tilt_deg"]))
            found = self._ring_transmission = transmission(radius, mu, spec)
        return found

    # ------------------------------------------------------------------
    # Heat transport
    # ------------------------------------------------------------------

    def advective_reach_km(self, mean_k):
        """``ell = U tau_rad``, km: a column's mass over its temperature
        cubed, against the one-bar Earth's."""
        radii = (ADVECTIVE_REACH_RADII * self.column
                 * (REFERENCE_MEAN_K / max(mean_k, 30.0)) ** 3)
        return float(self.g.radius_km) * min(radii, ADVECTIVE_REACH_MAX_RADII)

    def hot_spot_lean_deg(self, mean_k):
        """How far east of the substellar point the warmest ground lies,
        degrees in the spin's sense: the equator's first mode's phase."""
        return self.spin * math.degrees(math.atan(
            self.advective_reach_km(mean_k) / float(self.g.radius_km)))

    def cloud_albedo(self):
        """The planet's albedo under the substellar cloud deck: Earth's
        where the sky is no cloudier than Earth's, more under the storm, by
        the sea there is to feed it and less on a fast rotator."""
        cover = smoothstep(0.15, 0.75, self.mu) * (0.4 + 0.6 * self.wet)
        rise = CLOUD_ALBEDO_RISE * (1.0 - CLOUD_FAST_ROTATOR_LOSS * self.rotator)
        return EARTH_ALBEDO + rise * cover

    def temperature_c(self, sunlight, mean_k):
        """Sea-level surface temperature, °C, under ``sunlight`` (W/m2 at
        the top of the air, the fixed star's) with ``mean_k`` the planet's
        global-mean level, K, before the air and sea move any heat.

        Each cell's sigma T^4 is its absorbed sunlight carried downstream
        by the air (``lag_along_rows``), spread poleward, and partly carried
        on by the sea; the total absorbed is kept, so the planet's energy
        balance is the absorbed starlight's.
        """
        g = self.g
        sunlight = np.asarray(sunlight, dtype=float)
        mean_flux = max(_area_mean(g, sunlight), 1e-9)
        absorbed = sunlight / mean_flux * (1.0 - self.cloud_albedo()) / (1.0 - EARTH_ALBEDO)
        budget = _area_mean(g, absorbed)
        reach = self.advective_reach_km(mean_k)
        self.reach_km = reach
        # The ground is warmed by the sunlight it absorbs and by the air
        # above it; the air's share is the column's reach against the
        # planet's size, x / (1 + x), and the air's own heat is carried
        # downstream and spread poleward before it comes back down.
        ratio = reach / float(g.radius_km)
        air_share = ratio / (1.0 + ratio)
        air = lag_along_rows(g, absorbed, reach, self.spin)
        passes = max(float(getattr(self.cfg, "heat_transport_passes", 14)), 0.0)
        spread_km = float(np.clip(
            MERIDIONAL_REACH_KM * math.sqrt(ratio) * math.sqrt(passes / 14.0),
            *MERIDIONAL_REACH_LIMITS_KM))
        air = g.smooth_km(air, spread_km)
        heat = absorbed + air_share * (air - absorbed)
        if self.ocean_share > 0.0:
            # The sea's share: carried on east along the equatorial jet it
            # is driven into, and spread by its gyres, over open water only.
            sea_share = OCEAN_HEAT_SHARE * math.sqrt(self.ocean_share) * self.wet
            carried = lag_along_rows(g, heat, OCEAN_REACH_RADII * float(g.radius_km),
                                     self.spin)
            carried = g.smooth_km(carried * self.wet, OCEAN_GYRE_KM) / np.maximum(
                g.smooth_km(self.wet, OCEAN_GYRE_KM), 1e-6)
            heat = heat + sea_share * (carried - heat)
        # The total absorbed is the total radiated.
        heat = heat * (budget / max(_area_mean(g, heat), 1e-12))
        heat = np.maximum(heat, (NIGHT_FLOOR_K / mean_k) ** 4)
        t = mean_k * heat ** 0.25 - 273.15
        # The open sea's thermostat; land has none.
        hot = np.maximum(t - SEA_THERMOSTAT_C, 0.0) * self.wet
        return t - hot * (1.0 - SEA_THERMOSTAT_KEEP)

    def remember_contrast(self, temperature_c):
        """Keep the day-night contrast, K, that the winds and jet read."""
        day = (self.mu > 0.0).astype(float)
        self.contrast_c = max(
            _area_mean(self.g, temperature_c, day) - _area_mean(self.g, temperature_c, 1.0 - day),
            0.0)
        return self.contrast_c

    # ------------------------------------------------------------------
    # Circulation
    # ------------------------------------------------------------------

    def gill_pattern(self):
        """The Matsuno-Gill low-level pressure response to the day side's
        heating, peak -1: a Kelvin low trapped on the equator east of the
        heating, and Rossby lows straddling it to the west, deepest some
        1.2 deformation radii off the equator (Gill 1980's (1 + 2y^2)
        exp(-y^2/2))."""
        g = self.g
        slat, _ = self.substellar
        heating = np.maximum(stellar_cosine(np.zeros(1), g.lon, 0.0, self.substellar[1]), 0.0)
        heating = heating * math.cos(math.radians(slat))
        row = np.broadcast_to(heating[None, :], (g.h, g.w))
        damping_s = GILL_DAMPING_DAYS * 86400.0
        kelvin_km = self.wave_speed_ms * damping_s / 1000.0
        rossby_km = kelvin_km / 3.0
        # The waves travel the equator's length, whatever the row.
        equator = np.full(g.h, float(g.radius_km))
        kelvin = lag_along_rows(g, row, kelvin_km, self.spin, equator)
        rossby = lag_along_rows(g, row, rossby_km, -self.spin, equator)
        y = (g.lat2d - math.radians(slat)) * float(g.radius_km) / max(self.deformation_km, 1.0)
        trap = np.exp(-0.5 * y * y)
        pattern = -(kelvin * trap + rossby * (1.0 + 2.0 * y * y) * trap)
        return pattern / max(float(np.max(-pattern)), 1e-9)

    def pressure_hpa(self, temperature_c, gain, smoothing_km, gill):
        """The sea-level pressure departure, hPa per bar of air: the
        day-night thermal low the night's air flows into, and the Gill
        pattern's lows by how fast the world turns. ``gill`` is
        ``gill_pattern()``, made once per run."""
        g = self.g
        mean = _area_mean(g, temperature_c)
        smoothing_km = max(float(smoothing_km), PRESSURE_SCALE_RADII * float(g.radius_km))
        thermal = -gain * THERMAL_PRESSURE_SHARE * g.smooth_km(
            temperature_c - mean, smoothing_km)
        contrast = self.contrast_c if self.contrast_c is not None else 0.0
        return thermal + (GILL_PRESSURE_SHARE * THERMAL_PRESSURE_SHARE * self.rotator
                          * gain * contrast * gill)

    def balanced_share(self):
        """The share of the wind rotation turns along the isobars, by
        latitude: none on the equator, all of it beyond the equatorial
        deformation radius. Within it the Coriolis force cannot hold a
        flow against the day-night pressure gradient, and the damped air
        runs down it (Gill 1980), as it does everywhere on a slow rotator,
        whose deformation radius spans the planet."""
        g = self.g
        y = ((g.lat2d - math.radians(self.substellar[0])) * float(g.radius_km)
             / max(self.deformation_km, 1.0))
        return 1.0 - np.exp(-y * y)

    def jet_ms(self, max_wind_ms):
        """The superrotating jet's eastward wind, m/s, at its core level,
        by latitude: zero on a slow rotator, whose waves span the planet."""
        g = self.g
        contrast = self.contrast_c if self.contrast_c is not None else 0.0
        core = min(JET_GAIN * math.sqrt(R_DRY_AIR * contrast) * self.rotator,
                   0.8 * float(max_wind_ms))
        lat = g.lat2d_deg - self.substellar[0]
        return self.spin * core * np.exp(-(lat / self.jet_width_deg) ** 2)

    def storm(self, mean_k):
        """1 inside the substellar storm's deep convection, fading to 0:
        the locked world's inner tropics, centred where the warmest ground
        leans."""
        lean = float(np.clip(STORM_LEAN_SHARE * self.hot_spot_lean_deg(mean_k),
                             -STORM_LEAN_MAX_DEG, STORM_LEAN_MAX_DEG))
        centre = stellar_cosine(self.g.lat2d, self.g.lon2d, self.substellar[0],
                                self.substellar[1] + lean)
        return smoothstep(math.cos(math.radians(STORM_OUTER_DEG)),
                          math.cos(math.radians(STORM_INNER_DEG)), centre)

    def upwelling_ms(self, storm):
        """Ekman suction under the storm's cyclone, m/s."""
        share = SLOW_ROTATOR_UPWELLING_SHARE + (1.0 - SLOW_ROTATOR_UPWELLING_SHARE) * self.rotator
        return np.where(self.ocean, SUBSTELLAR_UPWELLING_MS * share * storm, 0.0)

    # ------------------------------------------------------------------
    # The night side's snow
    # ------------------------------------------------------------------

    def return_snow(self, rain, sources, storm, outside=None):
        """The season's rain with the return flow's share of the storm's
        water moved to the night side: ``RETURN_SNOW_SHARE`` of the rain
        under the storm falls instead beyond the terminator. Water is only
        moved, so the planet's rain, and each source tracer's, is kept.

        ``outside`` marks the cells a climate window keeps from the saved
        world (world/climate_window.py). Their rain already had its share
        moved; the storm's export is read back from it, and only the
        window's own cells change.
        """
        g = self.g
        area = g.cell_area_km2
        source = storm * smoothstep(*RETURN_SOURCE_MU, self.mu)
        export = RETURN_SNOW_SHARE * source
        night = smoothstep(*RETURN_SNOW_MU, self.mu)
        deposit = night / max(float(np.sum(night * area)), 1e-12)

        def moved(field):
            field = np.asarray(field, dtype=float)
            before = field
            if outside is not None:
                # Saved day-side rain had its export taken; the night's
                # deposit lies where no export is, so it is read back.
                before = np.where(outside, field / np.maximum(1.0 - export, 1e-12), field)
            carried = float(np.sum(before * export * area))
            after = before * (1.0 - export) + carried * deposit
            return after if outside is None else np.where(outside, field, after)

        return moved(rain), {key: moved(value) for key, value in sources.items()}

    # ------------------------------------------------------------------
    # The reading
    # ------------------------------------------------------------------

    def summary(self):
        """What the build solved, for the climate's diagnostics."""
        return {
            "model": "tidally locked reduced-order circulation",
            "advective_reach_km": None if self.reach_km is None else round(self.reach_km, 1),
            "day_night_contrast_c": None if self.contrast_c is None else round(self.contrast_c, 3),
            "equatorial_deformation_km": round(self.deformation_km, 1),
            "fast_rotator_share": round(self.rotator, 4),
        }

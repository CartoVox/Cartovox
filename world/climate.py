"""
Atmosphere and ocean.

The chain is deliberately causal, so changing the land changes the weather:

    orbit + tilt -> insolation -> surface temperature
                                     |
                                     v
    zonal pressure belts + thermal lows over land -> pressure field
                                     |
                       geostrophic + frictional balance
                                     v
                                  WINDS
                                     |
                    wind stress curl -> Sverdrup transport
                                     v
                            OCEAN CURRENTS -> SST anomalies
                                     |
                                     v
        semi-Lagrangian moisture transport, orographic + convergent
        + convective rainout -> PRECIPITATION

Everything is computed at four points in the orbit so the world has a real
seasonal cycle rather than an annual average.
"""

import numpy as np

from .orbit import (annual_mean_stellar_flux, daily_mean_insolation,
                    fixed_orbital_state, orbital_distance_au,
                    orbital_time_weights, REFERENCE_SOLAR_CONSTANT_WM2,
                    stellar_flux_wm2)
from .sphere import Grid, smoothstep

RHO_AIR = 1.22
RHO_SW = 1027.0
CD = 1.5e-3


def magnus_qsat(t_c):
    """Saturation humidity proxy, normalised to 1.0 at 30 C."""
    es = 6.112 * np.exp(17.62 * t_c / (243.12 + t_c))
    es30 = 6.112 * np.exp(17.62 * 30.0 / (243.12 + 30.0))
    return es / es30


def ocean_freezing_onset_c(salinity_ppt):
    """Compact seawater freezing onset used by climate and saved views."""
    return -0.054 * float(salinity_ppt) + 1.89


class Climate:
    def __init__(self, grid: Grid, cfg, elevation, land, orbital_state=None):
        self.g = grid
        self.cfg = cfg
        self.elev = elevation
        self.land = land
        self.ocean = ~land
        self.elev_km = np.maximum(elevation, 0.0) / 1000.0
        self.orbit = fixed_orbital_state(cfg, orbital_state)
        self.orbital_state = self.orbit.to_dict()
        self.air_density = RHO_AIR * float(cfg.surface_pressure_bar)

        omega = 2.0 * np.pi / (cfg.day_length_hours * 3600.0)
        self.f = 2.0 * omega * np.sin(grid.lat2d)
        # Beta plane parameter, used by the Sverdrup balance
        self.beta = 2.0 * omega * np.cos(grid.lat2d) / (grid.radius_km * 1000.0)

        # Distance to the sea drives continentality and moisture supply.
        from .sphere import jump_flood_distance
        self.dist_to_sea, _ = jump_flood_distance(grid, self.ocean)
        self.continentality = smoothstep(0.0, 1100.0, self.dist_to_sea)

        self.seasons = {}

    # ------------------------------------------------------------------
    # Insolation
    # ------------------------------------------------------------------

    def declination(self, phase):
        """Solar declination, radians. phase 0 = northern midwinter."""
        return -np.deg2rad(self.orbit.obliquity_deg) * np.cos(2.0 * np.pi * phase)

    def insolation(self, decl, phase=0.0):
        """Daily-mean top-of-atmosphere flux, W/m^2. Handles polar day/night."""
        return daily_mean_insolation(
            self.g.lat2d, decl, float(stellar_flux_wm2(self.orbit, phase)))

    # ------------------------------------------------------------------
    # Temperature
    # ------------------------------------------------------------------

    def _shape(self, q):
        """
        Absorbed-sunlight profile, smoothed hard to stand in for the meridional
        heat transport that keeps real poles far warmer than radiative
        equilibrium. The exponent sets how flat the mid-latitudes come out.
        """
        qn = np.clip(q / max(self._insol_ref, 1e-9), 0.0, 2.5)
        return self.g.smooth(qn ** self.cfg.temp_profile_exponent,
                             passes=self.cfg.heat_transport_passes, weight=0.55)

    def _to_temp(self, shape):
        cfg = self.cfg
        f = (shape - self._shape_lo) / max(self._shape_hi - self._shape_lo, 1e-9)
        return cfg.polar_sst_c + (cfg.equator_sst_c - cfg.polar_sst_c) * f

    def _precompute_annual(self):
        """
        Annual mean temperature, computed once, with no feedback iteration.

        An iterated ice-albedo feedback combined with a fixed temperature scale
        is bistable: the ice line runs away, the profile stops being monotone in
        latitude, and the calibration then anchors itself to the wrong cells --
        which inverts the whole map, equator colder than the mid-latitudes.
        Since the equator and pole temperatures are configuration inputs anyway,
        the stable formulation is to prescribe the profile shape and apply ice
        cooling once, bounded.
        """
        cfg, g = self.cfg, self.g
        phases = np.linspace(0.0, 1.0, 12, endpoint=False)
        orbital_weights = orbital_time_weights(self.orbit, phases)
        q_stack = np.stack([
            self.insolation(self.declination(p), p) for p in phases])
        q_ann = np.tensordot(orbital_weights, q_stack, axes=(0, 0))
        self.q_annual = q_ann
        self._insol_ref = float(q_ann.max())

        # The annual *level* comes from the annual mean insolation: over a year
        # the surface integrates the energy it receives, so a high-tilt pole
        # collecting more total sunlight than the equator really is the warm end
        # of that planet.
        shape = self._shape(q_ann)
        self._shape_lo = float(shape.min())
        self._shape_hi = float(shape.max())
        base = self._to_temp(shape)

        # The profile above intentionally calibrates its *shape* to the
        # configured equator/pole temperatures. Restore the energy level here:
        # luminosity and distance must not disappear merely because the shape
        # is normalised. At the legacy L=1, a=1, e=0 defaults this is exactly 0.
        flux_ratio = (annual_mean_stellar_flux(self.orbit)
                      / REFERENCE_SOLAR_CONSTANT_WM2)
        self.radiative_temperature_offset_c = float(
            288.0 * (flux_ratio ** 0.25 - 1.0))
        self.pressure_temperature_offset_c = float(
            5.5 * np.log2(max(float(cfg.surface_pressure_bar), 0.01)))
        self.greenhouse_temperature_offset_c = float(
            cfg.atmospheric_greenhouse_c)

        # Salt water freezes below fresh water. The linear term is a compact
        # approximation around Earthlike salinity, preserving the legacy
        # 0..-14 C transition at 35 ppt while shifting ocean ice appropriately.
        ocean_onset = ocean_freezing_onset_c(cfg.ocean_salinity_ppt)
        fixed_offset = (self.radiative_temperature_offset_c
                        + self.pressure_temperature_offset_c
                        + self.greenhouse_temperature_offset_c)
        pre_ice = (base + fixed_offset
                   - self.elev_km * cfg.lapse_rate_c_per_km)

        def ice_field(delta):
            land_ice = smoothstep(0.0, -14.0, pre_ice + delta)
            ocean_ice = smoothstep(ocean_onset, ocean_onset - 14.0,
                                   pre_ice + delta)
            return np.where(self.ocean, ocean_ice, land_ice)

        target = float(cfg.target_ice_fraction)
        self.ice_target_temperature_offset_c = 0.0
        if target >= 0.0:
            lo, hi = -200.0, 200.0
            area = g.cell_area_km2
            for _ in range(48):
                mid = (lo + hi) * 0.5
                cover = float(np.average(ice_field(mid), weights=area))
                if cover > target:
                    lo = mid  # too much ice: warm the target field
                else:
                    hi = mid
            self.ice_target_temperature_offset_c = (lo + hi) * 0.5

        self.ice_fraction = ice_field(self.ice_target_temperature_offset_c)
        self.realized_ice_fraction = float(np.average(
            self.ice_fraction, weights=g.cell_area_km2))
        self._annual_base = base
        self._annual_mean_raw = g.smooth(
            base - cfg.ice_albedo_cooling_c * self.ice_fraction
            + fixed_offset + self.ice_target_temperature_offset_c,
            passes=4, weight=0.4)

        # The seasonal *anomaly* is measured against the mean of the seasonal
        # fields, not against the level above. Those two are not equal -- the
        # response curve is non-linear, so the mean of the seasons differs from
        # the season of the mean -- and subtracting the wrong one leaves the
        # swing with a non-zero mean, which quietly biases every annual
        # temperature on the planet. Defining it this way makes the swing
        # average to zero by construction, so the annual mean is exactly the
        # level and the two definitions can never drift apart again.
        seasonal_stack = np.stack([
            self._to_temp(self._shape(
                self.insolation(self.declination(p), p)))
            for p in phases])
        self._seasonal_ref = np.tensordot(
            orbital_weights, seasonal_stack, axes=(0, 0))

    def base_temperature(self, decl, phase=0.0):
        """Surface temperature before ocean-current and wind corrections."""
        cfg = self.cfg
        seasonal = self._to_temp(self._shape(self.insolation(decl, phase)))
        # Bound the swing. When the annual profile is nearly flat -- which it is
        # on a high-tilt world, where every latitude ends up with a similar
        # yearly total -- the rescale onto [polar, equator] has an enormous gain,
        # and a season with no sunlight at all maps to hundreds of degrees below
        # zero. The rail only binds in extreme configurations.
        swing = np.clip(seasonal - self._seasonal_ref,
                        -self.cfg.max_seasonal_swing_c, self.cfg.max_seasonal_swing_c)

        # Thermal inertia. Water damps the seasonal signal hard; land follows
        # the sun far more closely, and the further from the sea the closer it
        # follows. Ice damps it too: in summer that energy goes into melting
        # rather than into raising the temperature, which is what stops polar
        # summers from running hotter than the tropics under 24-hour daylight.
        damp = np.where(
            self.ocean,
            cfg.ocean_thermal_damping,
            cfg.land_thermal_damping * (1.0 + cfg.continentality_gain * self.continentality),
        ) * (1.0 - 0.45 * self.ice_fraction)

        t = self._annual_mean_raw + swing * damp
        return t - self.elev_km * cfg.lapse_rate_c_per_km

    # ------------------------------------------------------------------
    # Winds
    # ------------------------------------------------------------------

    def pressure_field(self, temp, decl):
        """
        Sea-level pressure anomaly, hPa relative to 1013.

        Two ingredients: the fixed zonal cell structure (equatorial trough,
        subtropical ridge, subpolar trough, polar high) and thermal highs/lows
        driven by how far the surface departs from its own latitude's mean.
        The second term is what produces monsoons.
        """
        cfg, g = self.cfg, self.g
        lat = g.lat2d_deg

        # ITCZ follows the sun, and overshoots further over land because land
        # heats faster than sea.
        itcz = (np.rad2deg(decl) / max(self.orbit.obliquity_deg, 1e-6)
                * cfg.itcz_shift_deg)
        land_pull = g.smooth(self.land.astype(float), passes=10, weight=0.6)
        itcz_line = itcz * (1.0 + cfg.itcz_land_boost * land_pull)
        y = lat - itcz_line

        he, fe = cfg.hadley_edge_deg, cfg.ferrel_edge_deg
        p = (
            -11.0 * np.exp(-((y / 11.0) ** 2))                       # equatorial trough
            + 9.0 * np.exp(-(((np.abs(y) - he) / 13.0) ** 2))        # subtropical ridge
            - 10.0 * np.exp(-(((np.abs(lat) - fe) / 11.0) ** 2))     # subpolar trough
            + 7.0 * smoothstep(72.0, 90.0, np.abs(lat))              # polar high
        )

        # Thermal anomaly: warm surface -> low pressure. Strongest over land.
        # Smooth to a physical scale before differentiating. Sea-level pressure
        # is a large-scale field; sub-degree structure in the surface
        # temperature (from advected SST anomalies, say) has no business
        # steering the wind, and the divergence of the wind it produces would
        # swamp the real circulation.
        zonal_mean = temp.mean(axis=1, keepdims=True)
        anom = g.smooth_km(temp - zonal_mean, cfg.pressure_smoothing_km)
        weight = np.where(self.land, 1.0, 0.28) * smoothstep(78.0, 45.0, np.abs(lat))
        p = p - cfg.thermal_pressure_gain * anom * weight

        # These band amplitudes are hPa departures calibrated against a
        # one-bar atmosphere. A quarter-bar planet cannot sustain a ten-hPa
        # trough — its whole column is a quarter of the mass — so the
        # departures scale with the surface pressure they sit in. Without
        # this the anomalies stayed Earth-sized while `winds` divided by a
        # quarter of the air density, and a thin atmosphere produced winds
        # nearly four times Earth's. Exactly 1.0 at one bar, so no existing
        # world moves.
        p = p * float(cfg.surface_pressure_bar)

        return g.smooth(p, passes=6, weight=0.5)

    def winds(self, pressure):
        """Balance of pressure gradient, Coriolis and surface friction."""
        g = self.g
        # Pressure in Pa per km -> per m
        dpe, dpn = g.gradient(pressure * 100.0)
        dpe /= 1000.0
        dpn /= 1000.0

        # Coriolis cannot be inverted at the equator; floor it and hand the
        # low latitudes over to direct down-gradient flow instead.
        #
        # The floor has to be absolute as well as latitudinal. Scaling it with
        # the planet's own rotation keeps it at 7 degrees of latitude, which is
        # the right shape but no protection at all against a long day: halve
        # the rotation and every 1/f in this function doubles. Holding it at
        # the value a 48-hour day would give leaves Earth-like worlds exactly
        # as they were and stops a slow rotator amplifying itself.
        lat = g.lat2d_deg
        rotation_floor = 2.0 * (2.0 * np.pi / (self.cfg.day_length_hours * 3600.0)) \
            * np.sin(np.deg2rad(7.0))
        absolute_floor = 2.0 * (2.0 * np.pi / (48.0 * 3600.0)) * np.sin(np.deg2rad(7.0))
        f_floor = max(rotation_floor, absolute_floor)
        f_eff = np.where(np.abs(self.f) < f_floor, np.sign(lat + 1e-9) * f_floor, self.f)

        # Geostrophic: v = (z_hat x grad p) / (rho f)
        ug = -dpn / (self.air_density * f_eff)
        vg = dpe / (self.air_density * f_eff)

        # Ageostrophic (frictional) component points straight down-gradient.
        ua = -dpe / (self.air_density * 6.0e-5)
        va = -dpn / (self.air_density * 6.0e-5)

        # Friction is stronger over rough land, and the tropics are nearly
        # frictional/down-gradient because f vanishes there.
        k = np.where(self.land, 0.36, 0.22)
        k = np.clip(k + smoothstep(18.0, 4.0, np.abs(lat)) * 0.55, 0.0, 0.95)

        # Geostrophic balance assumes rotation dominates the flow. It does not
        # on a slow rotator: the Rossby number grows, the balance stops
        # applying, and air moves closer to straight down the pressure
        # gradient. The 1/f term above has no such limit — the floor scales
        # with the planet's own rotation, so it never protects against a long
        # day. A 760-hour rotator came out with mean winds of 17 m/s against
        # Earth-like 4.6, and *more* strongly zonal, which is backwards.
        #
        # Zero below 48 hours, so no Earth-like world moves at all.
        slow = smoothstep(48.0, 480.0, float(self.cfg.day_length_hours))
        k = np.clip(k + slow * 0.62, 0.0, 0.97)

        u = ug * (1.0 - k) + ua * k
        v = vg * (1.0 - k) + va * k

        speed = np.hypot(u, v)
        cap = self.cfg.max_wind_ms
        scale = np.where(speed > cap, cap / np.maximum(speed, 1e-9), 1.0)
        u, v = u * scale, v * scale

        u = g.smooth(u, passes=3, weight=0.5)
        v = g.smooth(v, passes=3, weight=0.5)
        return u, v

    # ------------------------------------------------------------------
    # Ocean currents
    # ------------------------------------------------------------------

    def ocean_currents(self, u_annual, v_annual):
        """
        Wind-driven surface circulation, as a streamfunction.

        Solves the elliptic problem  laplacian(psi) = curl(tau) / rho  over the
        water, holding psi = 0 along every coastline. Two things fall out of
        that boundary condition for free:

          * psi = 0 on the whole coast means the flow is *along* the shore, so
            currents never run into land;
          * each basin closes its own circulation, giving genuine gyres --
            anticyclonic in the subtropics of both hemispheres, since the wind
            stress curl flips sign across the equator and so does the sense of
            the resulting psi extremum.

        The earlier zonal-integration form of this produced banded east-west
        flow with no meridional return, which is the one thing a gyre must have.
        A latitude band with no meridional boundary anywhere (a circumpolar
        channel) simply has no closed contour available, and the wind drift
        term below turns it into a zonal jet on its own.
        """
        g, cfg = self.g, self.cfg
        spd = np.hypot(u_annual, v_annual)
        tau_e = self.air_density * CD * spd * u_annual
        tau_n = self.air_density * CD * spd * v_annual

        # curl_z(tau) = d(tau_n)/de - d(tau_e)/dn      [per metre]
        dte, _ = g.gradient(tau_n)
        _, dtn = g.gradient(tau_e)
        curl = (dte - dtn) / 1000.0
        forcing = np.where(self.ocean, curl / RHO_SW, 0.0)

        # Grid metric in metres, with dx floored: near the poles the cells get
        # arbitrarily narrow and an unfloored 1/dx^2 makes the solve blow up.
        dx = np.maximum(g.dlon_km, g.dlat_km * 0.25) * 1000.0
        dy = np.full_like(dx, g.dlat_km * 1000.0)
        ax, ay = 1.0 / dx**2, 1.0 / dy**2
        denom = 2.0 * (ax + ay)

        psi = np.zeros_like(forcing)
        wet = self.ocean
        # Gauss-Seidel-ish Jacobi sweeps with over-relaxation.
        for _ in range(cfg.current_iterations):
            e = g.roll_x(psi, -1); wst = g.roll_x(psi, 1)
            n = g.roll_y(psi, 1);  s = g.roll_y(psi, -1)
            upd = ((e + wst) * ax + (n + s) * ay - forcing) / denom
            psi = np.where(wet, psi + cfg.current_relaxation * (upd - psi), 0.0)

        # Jacobi with over-relaxation leaves a grid-scale checkerboard; smooth
        # it out before differentiating, or it shows up as hatching in the flow.
        psi = g.smooth(psi * wet, passes=5, weight=0.5) * wet
        self.stream_function = psi

        # u = -d(psi)/dy,  v = +d(psi)/dx  -> a psi maximum circulates clockwise
        dpe, dpn = g.gradient(psi)
        cu = -dpn / 1000.0
        cv = dpe / 1000.0

        # Direct wind drift. This is what drives the equatorial currents and,
        # where a latitude band circles the globe unobstructed, the circumpolar
        # current -- no special-casing required.
        drift = cfg.wind_drift_gain
        cu = cu + tau_e * drift
        cv = cv + tau_n * drift

        cu, cv = cu * wet, cv * wet
        mag = np.hypot(cu, cv)
        ref = float(np.percentile(mag[wet], 98)) if wet.any() else 1.0
        scale = 1.0 / max(ref, 1e-12)
        cu, cv = cu * scale, cv * scale

        cu = g.smooth(cu * wet, passes=2, weight=0.45) * wet
        cv = g.smooth(cv * wet, passes=2, weight=0.45) * wet

        # No flow through the coast: project out the component normal to land.
        landf = self.land.astype(float)
        ne, nn = g.gradient(g.smooth(landf, passes=3, weight=0.6))
        nmag = np.hypot(ne, nn)
        ne = np.where(nmag > 1e-12, ne / np.maximum(nmag, 1e-12), 0.0)
        nn = np.where(nmag > 1e-12, nn / np.maximum(nmag, 1e-12), 0.0)
        near_coast = smoothstep(300.0, 0.0, self._coast_distance())
        dot = cu * ne + cv * nn
        cu -= ne * dot * near_coast
        cv -= nn * dot * near_coast

        return cu * wet, cv * wet

    def _coast_distance(self):
        if not hasattr(self, "_cdist"):
            from .sphere import jump_flood_distance
            self._cdist, _ = jump_flood_distance(self.g, self.land)
        return self._cdist

    def current_sst_anomaly(self, cu, cv, t_ref):
        """
        Advect the zonal reference SST with the currents.

        This is where poleward western boundary currents warm high-latitude
        coasts and equatorward eastern boundary currents chill subtropical
        west-facing coasts -- the mechanism behind cold coastal deserts.
        """
        g, cfg = self.g, self.cfg
        t = t_ref.copy()
        dt = 2.4e5
        wet_f = self.ocean.astype(float)
        for _ in range(cfg.sst_advect_iterations):
            adv = self._semi_lagrangian(t, cu, cv, dt)
            # Land is a no-flux boundary. Letting a coastal cell trace back onto
            # land imports a land temperature into the sea and pins a spurious
            # hot or cold pixel against every shoreline.
            from_sea = self._semi_lagrangian(wet_f, cu, cv, dt)
            t = np.where(from_sea > 0.6, adv, t)
            t = np.where(self.ocean, t, t_ref)
            # Relax back toward the local radiative balance. Too weak a
            # restoring term lets a fast zonal jet smear one latitude's water
            # right around the planet and leaves hard banded streaks.
            t += (t_ref - t) * 0.10
            t = g.smooth(t, passes=2, weight=0.30)

        # Measure the anomaly against the zonal mean of the advected field, not
        # against the reference. What matters climatically is the east-west
        # contrast at a given latitude -- warm water carried poleward on one
        # side of a basin, cold water carried equatorward on the other. Compared
        # against a global reference instead, the anomaly is dominated by a
        # meridional signal that swamps the coastal contrast and bands the poles.
        wet = self.ocean
        wsum = np.where(wet, 1.0, 0.0).sum(axis=1, keepdims=True)
        zonal = np.where(wet, t, 0.0).sum(axis=1, keepdims=True) / np.maximum(wsum, 1.0)
        anom = np.where(wet, t - zonal, 0.0)
        anom = g.smooth(anom, passes=3, weight=0.35) * wet
        # Scale against the open ocean, not the shoreline: residual coastal
        # pixels would otherwise set the range and flatten the real signal.
        open_sea = wet & (self._coast_distance() > 200.0)
        ref_cells = anom[open_sea] if open_sea.any() else anom[wet]
        m = np.percentile(np.abs(ref_cells), 97) if ref_cells.size else 1.0
        return np.clip(anom / max(m, 1e-9) * cfg.current_sst_gain * 0.7,
                       -cfg.current_sst_gain, cfg.current_sst_gain)

    # ------------------------------------------------------------------
    # Transport helper
    # ------------------------------------------------------------------

    def _noise_field(self, offset):
        """Smooth large-scale random field on the sphere, for storm wander."""
        if not hasattr(self, "_noise"):
            from .sphere import Noise3D
            self._noise = Noise3D(self.cfg.seed + 5077)
        return self._noise.fbm(self.g.xyz, 3, 5.0, 2.0, 0.5, offset=offset)

    def _eddy_mix(self, field, strength, length_km):
        """
        Transient-eddy transport.

        A steady seasonal-mean wind field has closed circulations, so pure
        advection never carries ocean air deep into a continent -- interiors
        starve and the whole landmass turns to desert. On a real planet most of
        the inland and poleward moisture flux is done by travelling storms,
        which a mean field cannot represent. This is that flux: a wide-stencil
        mixing step with an atmospheric eddy diffusivity of order 2e6 m^2/s.
        """
        g = self.g
        cell_km = np.pi * g.radius_km / g.h
        k = max(1, int(round(length_km / cell_km)))

        # Applied at a single offset k, this stencil is a comb filter: its gain
        # is cos(k*w), which is exactly 1 for every wavelength that divides k.
        # Those survive untouched while everything else is smoothed away, and
        # the result is hard latitudinal striping across the whole planet at a
        # fixed wavelength. Cascading several offsets gives each scale a
        # different comb, so no wavelength escapes all of them.
        out = field
        offs = [o for o in (k, max(1, k // 2), max(1, k // 4), max(1, k // 8))]
        s = 1.0 - (1.0 - strength) ** (1.0 / len(offs))
        for o in offs:
            wide = (
                g.roll_x(out, o) + g.roll_x(out, -o)
                + g.roll_y(out, o) + g.roll_y(out, -o)
            ) * 0.25
            out = out * (1.0 - s) + wide * s
        return out

    def _semi_lagrangian(self, field, u, v, dt):
        """Trace back along the flow and interpolate. Wraps in longitude."""
        g = self.g
        h, w = g.h, g.w
        # Convert m/s * s into cell offsets
        dx = u * dt / (g.dlon_km * 1000.0)
        dy = -v * dt / (g.dlat_km * 1000.0)          # north is decreasing row
        dx = np.clip(dx, -w * 0.25, w * 0.25)
        dy = np.clip(dy, -h * 0.25, h * 0.25)

        jj, ii = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
        src_x = ii - dx
        src_y = np.clip(jj - dy, 0.0, h - 1.0)

        x0 = np.floor(src_x).astype(np.int64)
        y0 = np.floor(src_y).astype(np.int64)
        fx = src_x - x0
        fy = src_y - y0
        x0 %= w
        x1 = (x0 + 1) % w
        y0 = np.clip(y0, 0, h - 1)
        y1 = np.clip(y0 + 1, 0, h - 1)

        return (
            field[y0, x0] * (1 - fx) * (1 - fy)
            + field[y0, x1] * fx * (1 - fy)
            + field[y1, x0] * (1 - fx) * fy
            + field[y1, x1] * fx * fy
        )

    # ------------------------------------------------------------------
    # Precipitation
    # ------------------------------------------------------------------

    def precipitation(self, u, v, temp, sst):
        """
        Moisture is picked up over warm water, carried by the wind, and
        dropped where the air is forced to rise: over mountains (orographic),
        into convergence zones (the ITCZ and storm tracks), and by convection
        where it is hot and humid.
        """
        g, cfg = self.g, self.cfg
        q = np.zeros(self.elev.shape)
        precip = np.zeros(self.elev.shape)

        # Static forcing terms
        # Orographic uplift responds to the mountain barrier the airflow
        # actually sees, not to single-pixel roughness. Differencing the raw
        # terrain and then rectifying with max(...,0) turns that roughness into
        # speckled uplift, which the wind then smears into streaks.
        dhe, dhn = g.gradient(g.smooth(np.maximum(self.elev, 0.0), passes=3, weight=0.5))
        # Divergence is effectively a second derivative of the pressure field,
        # built from central differences twice over. That chain amplifies
        # small-scale noise, and because the wind field is steady the resulting
        # ripple is baked into the rainfall forcing on every one of the hundreds
        # of transport steps -- which is what banded the whole planet. Smooth it
        # to the scale the circulation is actually resolved at.
        div = g.smooth_km(g.divergence(u, v), cfg.divergence_smoothing_km)
        conv = np.maximum(-div, 0.0)
        conv_n = conv / max(np.percentile(conv, 99), 1e-12)

        # Descending air does not rain, full stop. This -- not heavy rainout --
        # is what makes the subtropical deserts: the Hadley cell's sinking limb
        # suppresses precipitation even where there is plenty of moisture about.
        subs = np.maximum(div, 0.0)
        subs_n = np.clip(subs / max(np.percentile(subs, 97), 1e-12), 0.0, 1.0)
        suppress = 1.0 - cfg.subsidence_suppression * subs_n

        qsat_sea = magnus_qsat(np.clip(sst, -2.0, 34.0))
        qsat_air = magnus_qsat(np.clip(temp, -30.0, 45.0))
        # Smoothed, so the sharp land/sea temperature step at every coastline
        # does not act like a wall that wrings the air out on the beach.
        qsat_cap = g.smooth(qsat_air, passes=10, weight=0.5) * 1.35
        convective = np.clip((temp - 16.0) / 14.0, 0.0, 1.6)

        # Storm-track wander.
        #
        # A seasonal-mean wind field is perfectly steady, so in the winter
        # westerlies every air parcel follows the same latitude line for the
        # whole run. The dry streak cast by one coastal peak then rides east
        # across an entire continent without ever spreading, and the map ends up
        # ruled with horizontal stripes. Real weather is made of individual
        # storms that wander a few degrees either side of the mean track, which
        # is what smears those streaks out. These slowly-varying perturbations
        # stand in for that wander.
        wander = []
        if cfg.storm_wander_ms > 0:
            for k in range(6):
                pe = self.g.smooth(
                    self._noise_field(41.0 + 13.0 * k), passes=6, weight=0.5)
                pn = self.g.smooth(
                    self._noise_field(97.0 + 13.0 * k), passes=6, weight=0.5)
                s = max(np.percentile(np.abs(pn), 90), 1e-9)
                wander.append((pe / s * cfg.storm_wander_ms,
                               pn / s * cfg.storm_wander_ms))

        dt = 3.0e4
        for it in range(cfg.moisture_iterations):
            if wander:
                du, dv = wander[it % len(wander)]
                q = self._semi_lagrangian(q, u + du, v + dv, dt)
            else:
                q = self._semi_lagrangian(q, u, v, dt)

            # Evaporation from the sea surface
            evap = cfg.evaporation_rate * np.maximum(qsat_sea - q, 0.0) * self.ocean
            q = q + evap

            # Uplift terms. Rain needs air to rise: over flat open ocean with
            # no convergence there is little forcing, so parcels keep their
            # moisture and carry it to the coast instead of dumping it at sea.
            upslope = np.maximum(u * dhe + v * dhn, 0.0) / 1000.0
            lift = (
                cfg.rainout_base
                + cfg.orographic_gain * upslope * 3.0e-3
                + cfg.convergence_gain * conv_n * 0.02
                + cfg.convective_gain * convective * 0.012
            ) * suppress
            # Backstop saturation, against the smoothed capacity. The ceiling is
            # generous because the moisture in transit sits in a deep column,
            # not in a thin film at the surface temperature.
            lift = lift + np.maximum(q - qsat_cap, 0.0) * 0.30

            p = np.minimum(q, q * np.clip(lift, 0.0, 0.9))
            q = q - p
            precip += p

            # Continental moisture recycling. A large share of what falls on
            # vegetated land transpires straight back into the passing air and
            # rains again further inland. Without this term every continental
            # interior turns to desert a few hundred km from the coast, which
            # is exactly what the first run produced.
            # Transpired moisture is returned to the *boundary layer*, which is
            # well mixed, so it is spread before it can rain again. Returning it
            # to the same cell makes recycling a point-wise positive feedback --
            # wetter cell, more moisture, wetter still -- and coupling that to
            # advection produces Turing-style banding right across every
            # continent at the scale of the mixing length.
            recycle = cfg.land_recycle * np.clip((temp - 2.0) / 22.0, 0.0, 1.0)
            returned = p * np.where(self.land, recycle, 0.0)
            q = q + g.smooth(returned, passes=3, weight=0.55)

            q = self._eddy_mix(q, cfg.eddy_mixing, cfg.eddy_length_km)
            q = g.smooth(q, passes=1, weight=0.10)

        return precip

    # ------------------------------------------------------------------
    # Driver
    # ------------------------------------------------------------------

    def run(self, progress=None):
        """
        `progress(f)`, if given, is called with a 0..1 fraction as the run
        proceeds. Moisture transport is minutes of work on a full-resolution
        grid, and it is the caller's only chance to say so.
        """
        cfg, g = self.cfg, self.g

        # Ten reported beats: four preliminary wind passes, the currents, the
        # four real seasons, and the closing statistics.
        def beat(n):
            if progress:
                progress(n / 10.0)

        self._precompute_annual()

        # Pass 1: temperature and winds without ocean currents, so we can build
        # the currents; pass 2 folds the resulting SST anomalies back in.
        phases = np.linspace(0.0, 1.0, 4, endpoint=False)
        season_weights = orbital_time_weights(self.orbit, phases)
        self.season_weights = np.asarray(season_weights, dtype=float)
        prelim_u, prelim_v = [], []
        for i, ph in enumerate(phases):
            decl = self.declination(ph)
            t = self.base_temperature(decl, ph)
            p = self.pressure_field(t, decl)
            uu, vv = self.winds(p)
            prelim_u.append(uu)
            prelim_v.append(vv)
            beat(i + 1)

        u_ann = np.tensordot(
            season_weights, np.stack(prelim_u), axes=(0, 0))
        v_ann = np.tensordot(
            season_weights, np.stack(prelim_v), axes=(0, 0))
        self.current_u, self.current_v = self.ocean_currents(u_ann, v_ann)

        t_ref = self._annual_mean_raw
        self.sst_anomaly = self.current_sst_anomaly(self.current_u, self.current_v, t_ref)
        beat(5)

        # Carry the SST signal inland on the wind, so maritime climates are
        # mild well past the shoreline and continental interiors are not.
        coastal_reach = smoothstep(900.0, 0.0, self.dist_to_sea)

        # Pass 2: the real seasons.
        #
        # Rainfall may be solved at more points around the orbit than there are
        # named seasons. The ITCZ crosses the tropics twice a year, and at one
        # sample per season its migration snaps between quadrants — monsoon
        # edges and rain shadows land on a coarser grid than the terrain that
        # causes them. Extra samples are aggregated back into the same four
        # named seasons, weighted by orbital residence time, so everything
        # downstream sees the contract it always saw.
        per_season = max(1, int(cfg.climate_samples_per_year) // len(cfg.seasons))
        self.samples_per_season = per_season
        sample_count = per_season * len(cfg.seasons)
        sample_phases = np.linspace(0.0, 1.0, sample_count, endpoint=False)
        # Centre each season's group on its own phase rather than starting
        # there, so "midwinter" straddles the solstice instead of trailing it.
        sample_phases = (sample_phases - (per_season // 2) / sample_count) % 1.0
        sample_weights = np.asarray(
            orbital_time_weights(self.orbit, sample_phases), dtype=float)

        for si, name in enumerate(cfg.seasons):
            group = range(si * per_season, (si + 1) * per_season)
            weights = np.array([sample_weights[i] for i in group], dtype=float)
            weights = weights / max(weights.sum(), 1e-12)
            rainfall = None
            middle = si * per_season + per_season // 2
            for offset, index in enumerate(group):
                ph = float(sample_phases[index])
                decl = self.declination(ph)
                t = self.base_temperature(decl, ph)
                t = t + self.sst_anomaly * np.where(
                    self.ocean, 1.0, coastal_reach * 0.75)
                t = g.smooth(t, passes=2, weight=0.4)
                p = self.pressure_field(t, decl)
                uu, vv = self.winds(p)
                # Land is 0, not NaN: `precipitation` clips this into
                # magnus_qsat, and a NaN there would propagate into the
                # evaporation term for every cell the wind touches.
                sst = np.where(self.ocean, t, 0.0)
                pr = self.precipitation(uu, vv, t, sst)
                rainfall = (pr * weights[offset] if rainfall is None
                            else rainfall + pr * weights[offset])
                # The season's reported state is its central sample, so the
                # published wind and temperature fields stay a real solved
                # moment rather than an average of three different ones.
                if index == middle:
                    self.seasons[name] = {
                        "declination_deg": float(np.rad2deg(decl)),
                        "orbital_distance_au": float(orbital_distance_au(
                            self.orbit, ph)),
                        "stellar_flux_wm2": float(stellar_flux_wm2(
                            self.orbit, ph)),
                        "temperature": t,
                        "pressure": p,
                        "wind_u": uu,
                        "wind_v": vv,
                    }
            self.seasons[name]["precip_raw"] = rainfall
            beat(6 + si)

        # Calibrate to a global mean rather than to a percentile: pinning the
        # planet's water budget is meaningful, pinning the 99th percentile just
        # ties the whole scale to whichever cell happens to be the wettest.
        raw_all = np.tensordot(
            season_weights,
            np.stack([s["precip_raw"] for s in self.seasons.values()]),
            axes=(0, 0))
        ref = float(np.average(raw_all, weights=g.cell_area_km2))
        scale = cfg.global_mean_precip_mm / max(ref, 1e-12)
        for s in self.seasons.values():
            # A light smoothing at the end: this is a climatological mean at
            # ~26 km per cell, which really is smooth at the two-to-three-cell
            # scale. It clears the last of the grid-scale ripple without
            # touching orographic contrasts, which run over tens of cells.
            s["precip_mm"] = g.smooth(s["precip_raw"] * scale, passes=3, weight=0.4)
        raw_all = g.smooth(raw_all, passes=3, weight=0.4)

        self.precip_annual = raw_all * scale

        # Temperature statistics come from twelve phases, not from the four
        # seasons used for rainfall. Averaging the four samples double-counts
        # the equinoxes and undersamples the solstices, which biases the annual
        # mean; the error is small at Earth-like tilt but grows without bound as
        # the tilt rises, and past ~54 deg it is large enough to hide the fact
        # that the poles have become the warm end of the planet. Temperature is
        # cheap to evaluate, so there is no reason to accept the bias.
        stack = []
        temp_phases = np.linspace(0.0, 1.0, 12, endpoint=False)
        for ph in temp_phases:
            t = self.base_temperature(self.declination(ph), ph)
            t = t + self.sst_anomaly * np.where(self.ocean, 1.0, coastal_reach * 0.75)
            stack.append(g.smooth(t, passes=2, weight=0.4))
        temps = np.stack(stack)
        temp_weights = orbital_time_weights(self.orbit, temp_phases)
        self.temp_annual = np.tensordot(temp_weights, temps, axes=(0, 0))
        self.temp_warmest = temps.max(axis=0)
        self.temp_coldest = temps.min(axis=0)
        precs = np.stack([s["precip_mm"] for s in self.seasons.values()])
        self.precip_wettest = precs.max(axis=0)
        self.precip_driest = precs.min(axis=0)

        # Rainfall in the locally warmest and coldest seasons. Which season the
        # rain arrives in matters as much as how much falls: summer-dry is a
        # Mediterranean climate, summer-wet at the same totals is a monsoon.
        # Indexed against the four *seasons*, not the twelve phases above -- the
        # two stacks have different lengths and rainfall only exists per season.
        season_temps = np.stack([s["temperature"] for s in self.seasons.values()])
        warm_idx = season_temps.argmax(axis=0)
        cold_idx = season_temps.argmin(axis=0)
        jj, ii = np.indices(warm_idx.shape)
        self.precip_warm_season = precs[warm_idx, jj, ii]
        self.precip_cold_season = precs[cold_idx, jj, ii]

        # Köppen's dry-climate threshold turns on which *half* of the year the
        # rain arrives in, not on how uneven the seasons are. With four seasons
        # a half-year is the two warmest or the two coldest, ranked per cell by
        # that cell's own temperature — so the hemispheres sort themselves out
        # and no calendar month has to be invented.
        #
        # Each season's `precip_mm` is an annualised rate, so its contribution
        # to the year is the rate times that season's orbital residence weight.
        # Summing the raw rates instead would misweight an eccentric orbit,
        # where the seasons are not of equal length.
        weighted = precs * self.season_weights[:, None, None]
        order = np.argsort(season_temps, axis=0)          # coldest -> warmest
        self.precip_cold_half = (weighted[order[0], jj, ii]
                                 + weighted[order[1], jj, ii])
        self.precip_warm_half = (weighted[order[2], jj, ii]
                                 + weighted[order[3], jj, ii])
        year = self.precip_cold_half + self.precip_warm_half
        self.precip_warm_half_share = self.precip_warm_half / np.maximum(year, 1e-9)
        self.wind_u_annual = np.tensordot(
            season_weights,
            np.stack([s["wind_u"] for s in self.seasons.values()]),
            axes=(0, 0))
        self.wind_v_annual = np.tensordot(
            season_weights,
            np.stack([s["wind_v"] for s in self.seasons.values()]),
            axes=(0, 0))
        beat(10)
        return self


# ---------------------------------------------------------------------------
# Saving the year
# ---------------------------------------------------------------------------
#: Seasonal climate is solved and rendered but was never saved, so nothing
#: downstream could scrub through the year. Kept at half resolution in
#: float16 because a scrubber is for reading the pattern — the cell inspector
#: still answers exact values from the full-resolution annual fields. Full
#: precision would have doubled the data bundle; this costs about a tenth.
#:
#: This lives beside the climate model rather than in the build script because
#: the re-simulation needs it too, and the version that lived only in
#: `generate.py` is exactly why a sculpt edit used to strip a world's seasonal
#: frames out and leave the Climate Lab scrubber with nothing to read.
SEASONAL_FRAME_FIELDS = ("temperature", "pressure", "wind_u", "wind_v",
                         "precip_raw")
SEASONAL_FRAME_DIVISOR = 2


def seasonal_frames(climate):
    """Per-season climate fields, halved and stored compactly."""
    out = {}
    divisor = SEASONAL_FRAME_DIVISOR
    for name, season in (getattr(climate, "seasons", None) or {}).items():
        for field in SEASONAL_FRAME_FIELDS:
            values = season.get(field)
            if values is None:
                continue
            values = np.asarray(values, dtype=np.float32)
            height, width = values.shape
            rows, columns = height // divisor, width // divisor
            if rows < 2 or columns < 2:
                small = values
            else:
                small = values[:rows * divisor, :columns * divisor].reshape(
                    rows, divisor, columns, divisor).mean(axis=(1, 3))
            out[f"season_{name}_{field}"] = small.astype(np.float16)
    return out

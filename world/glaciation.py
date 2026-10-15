"""Palaeoglacial terrain history at a global-map resolution.

The present climate supplies a reproducible cold-phase reconstruction. Ice
expands from persistent polar and alpine accumulation zones, flows down its own
surface, erodes where basal flux and relief are high, and deposits till around
retreat margins. The result modifies elevation before final hydrology runs.

Individual kettle ponds and shield lakes are usually smaller than one global
grid cell. They are therefore represented by an explicit sub-grid density
field rather than by pretending each is a resolved lake polygon. Larger carved
basins remain in the elevation field and can become ordinary routed lakes.
"""

from __future__ import annotations

import numpy as np

from .sphere import Noise3D, jump_flood_distance, smoothstep


_DY = np.array([-1, -1, 0, 1, 1, 1, 0, -1])
_DX = np.array([0, 1, 1, 1, 0, -1, -1, -1])


class Glaciation:
    """Derive a bounded glacial legacy and its terrain response."""

    def __init__(self, grid, cfg, elevation, land, climate, tectonics=None,
                 terrain_protection=None):
        self.terrain_protection = terrain_protection
        self.g = grid
        self.cfg = cfg
        self.original_elevation = np.asarray(elevation, dtype=float)
        self.land = np.asarray(land, dtype=bool)
        self.climate = climate
        self.tectonics = tectonics
        self.noise = Noise3D(int(cfg.seed) + 88091)

    def _empty(self):
        shape = self.land.shape
        self.intensity = np.zeros(shape, dtype=float)
        self.maximum_ice_thickness_m = np.zeros(shape, dtype=float)
        self.ice_flux = np.zeros(shape, dtype=float)
        self.erosion_m = np.zeros(shape, dtype=float)
        self.deposition_m = np.zeros(shape, dtype=float)
        self.lake_potential = np.zeros(shape, dtype=float)
        self.lake_density_per_10000_km2 = np.zeros(shape, dtype=float)
        self.elevation = self.original_elevation.copy()
        self.summary = {
            "enabled": False,
            "model": "bounded palaeoglacial flow and terrain response",
            "glaciated_land_share": 0.0,
            "strongly_scoured_land_share": 0.0,
            "estimated_subgrid_lakes": 0,
            "maximum_erosion_m": 0.0,
            "maximum_deposition_m": 0.0,
        }
        return self

    def _extent(self):
        cfg, g, L = self.cfg, self.g, self.land
        strength = float(np.clip(cfg.glacial_history_strength, 0.0, 2.0))
        cooling = float(cfg.glacial_max_cooling_c) * strength
        temp = np.asarray(self.climate.temp_annual, dtype=float)
        warmest = np.asarray(self.climate.temp_warmest, dtype=float)
        precip = np.asarray(self.climate.precip_annual, dtype=float)
        present_ice = np.asarray(
            getattr(self.climate, "ice_fraction", np.zeros(L.shape)),
            dtype=float)

        polar_gain = 0.70 + 0.30 * np.abs(np.sin(g.lat2d))
        cold_phase_temp = temp - cooling * polar_gain
        high_latitude = np.abs(g.lat2d_deg) >= 48.0
        mountain_seed = (
            L & (self.original_elevation > 1550.0)
            & (warmest - cooling < 4.0)
        )
        sheet_seed = L & high_latitude & (
            (present_ice > 0.16) | (cold_phase_temp < -7.0)
        )
        seeds = sheet_seed | mountain_seed
        distance = jump_flood_distance(g, seeds)[0]

        reach = float(cfg.glacial_sheet_reach_km) * np.clip(strength, 0.15, 1.6)
        expansion = smoothstep(reach, 0.0, distance)
        thermal_permission = smoothstep(10.0, -9.0, cold_phase_temp)
        accumulation_supply = smoothstep(90.0, 1250.0, precip)
        sheet = expansion * thermal_permission * (0.45 + 0.55 * accumulation_supply)

        alpine = (
            smoothstep(1200.0, 4300.0, self.original_elevation)
            * smoothstep(7.0, -5.0, warmest - cooling)
            * (0.40 + 0.60 * accumulation_supply)
        )
        intensity = np.clip(np.maximum(sheet, alpine), 0.0, 1.0)
        intensity = np.where(L, intensity, 0.0)

        interior = g.smooth(intensity, passes=3, weight=0.74)
        thickness = intensity * (240.0 + 2550.0 * interior ** 1.35)
        thickness = np.where(L, thickness, 0.0)

        self.cold_phase_temperature_c = cold_phase_temp
        self.accumulation_supply = accumulation_supply
        self.intensity = intensity
        self.maximum_ice_thickness_m = thickness

    def _flow(self):
        """Accumulate ice supply down the reconstructed ice surface."""
        g = self.g
        surface = self.original_elevation + self.maximum_ice_thickness_m
        neighbours = g.neighbors8(surface)
        step = np.empty((8,) + surface.shape, dtype=float)
        for k in range(8):
            step[k] = np.hypot(_DX[k] * g.dlon_km, _DY[k] * g.dlat_km)
        gradients = (surface[None, ...] - neighbours) / np.maximum(step, 1e-9)
        direction = np.argmax(gradients, axis=0).astype(np.int8)
        descending = gradients.max(axis=0) > 0.0

        h, w = surface.shape
        yy, xx = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
        dy = _DY[direction]
        dx = _DX[direction]
        ny = yy + dy
        nx = (xx + dx) % w
        pole = (ny < 0) | (ny >= h)
        ny = np.clip(ny, 0, h - 1)
        nx = np.where(pole, (nx + w // 2) % w, nx)
        downstream = (ny * w + nx).reshape(-1)

        source = (
            self.intensity * self.accumulation_supply
            * np.asarray(g.cell_area_km2, dtype=float)
        ).reshape(-1)
        flux = source.copy()
        active = (self.intensity > 0.015).reshape(-1)
        desc = descending.reshape(-1)
        order = np.argsort(surface.reshape(-1))[::-1]
        for index in order:
            if not active[index] or not desc[index]:
                continue
            target = downstream[index]
            if active[target]:
                flux[target] += flux[index] * 0.992

        equivalents = flux.reshape(h, w) / np.maximum(g.cell_area_km2, 1.0)
        logged = np.log1p(np.maximum(equivalents, 0.0))
        covered = self.intensity > 0.05
        scale = float(np.percentile(logged[covered], 97.0)) if covered.any() else 1.0
        self.ice_flux = np.where(
            covered, np.clip(logged / max(scale, 1e-6), 0.0, 1.0), 0.0)
        self.ice_flow_direction = direction

        # Dimensionless steepness of the ice surface, for till placement.
        self.ice_surface_slope = np.maximum(gradients.max(axis=0), 0.0) / 1000.0

    def _terrain_response(self):
        cfg, g, L = self.cfg, self.g, self.land
        elev = self.original_elevation
        neighbours = g.neighbors8(elev)
        relief = np.maximum(neighbours.max(axis=0) - neighbours.min(axis=0), 0.0)
        rugged = smoothstep(45.0, 950.0, relief)

        craton_field = getattr(self.tectonics, "craton_field", None)
        if isinstance(craton_field, np.ndarray) and craton_field.shape == L.shape:
            shield = smoothstep(80.0, 1100.0, craton_field)
        else:
            shield = np.zeros(L.shape, dtype=float)

        # Bedrock resistance changes erosion continuously. High-frequency
        # heterogeneity creates linked overdeepened basins only where actual
        # ice flux supplies the carving mechanism.
        resistance_noise = self.noise.fbm(
            g.xyz, octaves=4, freq=42.0, lacunarity=2.03, gain=0.50,
            offset=19.0)
        resistance = np.clip(0.92 - 0.18 * resistance_noise + 0.16 * shield,
                             0.62, 1.32)
        basin_noise = self.noise.fbm(
            g.xyz, octaves=3, freq=105.0, lacunarity=2.08, gain=0.48,
            offset=113.0)
        basin_structure = smoothstep(0.12, 0.72, basin_noise)

        basal_work = self.intensity * (0.22 + 0.78 * self.ice_flux)
        erosion_capacity = (
            basal_work * (0.22 + 0.78 * rugged) / resistance
        )
        broad_erosion = float(cfg.glacial_max_erosion_m) * erosion_capacity
        overdeepening = (
            float(cfg.glacial_max_erosion_m) * 0.42
            * basal_work * basin_structure * (0.45 + 0.55 * shield)
        )
        erosion = np.clip(
            broad_erosion + overdeepening,
            0.0, float(cfg.glacial_max_erosion_m) * 1.35)

        retreat_band = (
            smoothstep(0.04, 0.34, self.intensity)
            * smoothstep(0.72, 0.28, self.intensity)
        )
        low_gradient = smoothstep(0.035, 0.0015, self.ice_surface_slope)
        deposition_texture = np.clip(0.84 + 0.20 * resistance_noise, 0.65, 1.08)
        deposition = (
            float(cfg.glacial_max_deposition_m) * retreat_band
            * low_gradient * (0.30 + 0.70 * self.ice_flux)
            * deposition_texture
        )

        erosion = np.where(L, erosion, 0.0)
        deposition = np.where(L, deposition, 0.0)
        if self.terrain_protection is not None:
            erosion[self.terrain_protection.mask] = 0.0
            deposition[self.terrain_protection.mask] = 0.0
        # Glaciation should reshape inherited land, not silently change the
        # requested land fraction or make new islands in this bounded pass.
        # A hollow already below the datum is land only because the sea
        # cannot reach it (world/sea_basins.py); lifting it to the floor
        # would fill in the lake it holds, so it keeps its own depth.
        reshaped = elev - erosion + deposition
        modified = np.where(L, np.maximum(reshaped, 1.0), elev)
        hollow = L & (elev <= 0.0)
        if hollow.any():
            modified = np.where(hollow, reshaped, modified)

        lake_potential = np.clip(
            self.intensity * (0.22 + 0.78 * self.ice_flux)
            * (0.35 + 0.65 * shield)
            * smoothstep(0.02, 0.62, basin_noise)
            * float(cfg.glacial_lake_density),
            0.0, 1.0)
        # Counts include sub-kilometre tarns and kettle ponds. In the most
        # intensely scoured shield country this can legitimately reach several
        # thousand water bodies per 10,000 km2, as in post-glacial Canada and
        # Fennoscandia, even though only the largest are resolved as polygons.
        lake_density = np.where(
            L, 6000.0 * lake_potential ** 0.65, 0.0)

        self.erosion_m = erosion
        self.deposition_m = deposition
        self.lake_potential = lake_potential
        self.lake_density_per_10000_km2 = lake_density
        if self.terrain_protection is not None:
            self.terrain_protection.restore(modified)
        self.elevation = modified

    def _summarize(self):
        area = np.asarray(self.g.cell_area_km2, dtype=float)
        land_area = float(area[self.land].sum())
        self.summary = {
            "enabled": True,
            "model": "bounded palaeoglacial flow and terrain response",
            "cold_phase_cooling_c": round(
                float(self.cfg.glacial_max_cooling_c)
                * float(self.cfg.glacial_history_strength), 3),
            "glaciated_land_share": round(float(
                area[self.land & (self.intensity >= 0.12)].sum()
                / max(land_area, 1.0)), 5),
            "strongly_scoured_land_share": round(float(
                area[self.land & (self.erosion_m >= 60.0)].sum()
                / max(land_area, 1.0)), 5),
            "estimated_subgrid_lakes": int(round(float(
                (area * self.lake_density_per_10000_km2 / 10000.0).sum()))),
            "maximum_erosion_m": round(float(self.erosion_m.max()), 2),
            "maximum_deposition_m": round(float(self.deposition_m.max()), 2),
        }

    def run(self):
        if not bool(getattr(self.cfg, "glaciation_enabled", True)) \
                or float(getattr(self.cfg, "glacial_history_strength", 1.0)) <= 0.0:
            return self._empty()
        self._extent()
        self._flow()
        self._terrain_response()
        self._summarize()
        return self

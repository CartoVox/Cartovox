"""Palaeoglacial terrain history at a global-map resolution.

The present climate supplies a reproducible cold-phase reconstruction. Ice
expands from persistent polar and alpine accumulation zones, flows down its own
surface, erodes where basal flux and relief are high, and deposits till around
retreat margins. The sheets' weight pressed the ground down, and the ground
they left is still rising (world/ice_sheets.py ``rebound_owed``). The result
modifies elevation before final hydrology runs.

Individual kettle ponds and shield lakes are usually smaller than one global
grid cell. They are therefore represented by an explicit sub-grid density
field rather than by pretending each is a resolved lake polygon. Larger carved
basins remain in the elevation field and can become ordinary routed lakes.

Fjords are the one place the ice cuts below the sea. An outlet glacier that
carried the sheet's ice to the shore overdeepened its trough (Earth's run 500
to 1,300 m deep, behind a shallower sill at the mouth), and where that ice has
since gone the sea stands in it. Only a trough deep enough to drown a whole
cell is cut into the grid, and only where it opens to the ocean; every narrower
one is the sub-grid ``fjord_density`` a finer map draws.
"""

from __future__ import annotations

import numpy as np

from .ice_sheets import ICE_SHEET_COVER, rebound_owed
from .sphere import Noise3D, jump_flood_distance, smoothstep


#: How far inland from the shore an outlet glacier's trough is cut below the
#: sea (km). Earth's fjords reach 100-200 km in from their mouths.
FJORD_REACH_KM = 150.0
#: How deep below the datum a trough must be cut before the whole cell is sea.
#: Shallower troughs stay land at the grid's scale, carried by fjord_density.
FJORD_NOTCH_M = 250.0
#: The sill at a fjord's mouth stands at this share of the trough's depth, and
#: never shallower than FJORD_SILL_MIN_M below the sea.
FJORD_SILL_SHARE = 0.35
FJORD_SILL_MIN_M = 30.0


#: Alpine ice grows on ground above this height whose warmest season, in the
#: cold phase, stays below ALPINE_WARMEST_C.
ALPINE_FLOOR_M = 1200.0
ALPINE_WARMEST_C = 7.0
#: An ice sheet starts poleward of this latitude where the cold phase's mean
#: temperature is below SHEET_SEED_C.
SHEET_LATITUDE_DEG = 48.0
SHEET_SEED_C = -7.0
#: Ground the ice covered: its flow is traced and it wears the ground by it.
ICE_COVER_INTENSITY = 0.05


def ice_could_stand(grid, cfg, elevation, land, temp_annual, temp_warmest) -> np.ndarray:
    """Where the ice age's glaciers could start on ``elevation`` under these
    temperatures: alpine ice, or an ice sheet's seed (:meth:`Glaciation._extent`).
    A mountain glacier's seed is higher and colder than alpine ice."""
    land = np.asarray(land, dtype=bool)
    if (not bool(getattr(cfg, "glaciation_enabled", True))
            or float(getattr(cfg, "glacial_history_strength", 1.0)) <= 0.0):
        return np.zeros(land.shape, dtype=bool)
    strength = float(np.clip(cfg.glacial_history_strength, 0.0, 2.0))
    cooling = float(cfg.glacial_max_cooling_c) * strength
    polar_gain = 0.70 + 0.30 * np.abs(np.sin(grid.lat2d))
    alpine = ((np.asarray(elevation) > ALPINE_FLOOR_M)
              & (np.asarray(temp_warmest) - cooling < ALPINE_WARMEST_C))
    sheet = ((np.abs(grid.lat2d_deg) >= SHEET_LATITUDE_DEG)
             & (np.asarray(temp_annual) - cooling * polar_gain < SHEET_SEED_C))
    return land & (alpine | sheet)


_DY = np.array([-1, -1, 0, 1, 1, 1, 0, -1])
_DX = np.array([0, 1, 1, 1, 0, -1, -1, -1])


class Glaciation:
    """Derive a bounded glacial legacy and its terrain response."""

    def __init__(self, grid, cfg, elevation, land, climate, tectonics=None,
                 terrain_protection=None, held=None):
        self.terrain_protection = terrain_protection
        # Ground whose coast is the author's (an imported or drawn map, built
        # ground): the ice may wear it, but no fjord is cut into it.
        self.held = None if held is None else np.asarray(held, dtype=bool)
        self.g = grid
        self.cfg = cfg
        self.original_elevation = np.asarray(elevation, dtype=float)
        self.land = np.asarray(land, dtype=bool)
        self.climate = climate
        self.tectonics = tectonics
        self.noise = Noise3D(int(cfg.seed) + 88091)
        #: The ice flux's scale, when held rather than measured (``_flow``).
        self.held_flux_scale = None
        self.paired_masks = None

    def _empty(self):
        shape = self.land.shape
        self.intensity = np.zeros(shape, dtype=float)
        self.maximum_ice_thickness_m = np.zeros(shape, dtype=float)
        self.ice_flux = np.zeros(shape, dtype=float)
        self.erosion_m = np.zeros(shape, dtype=float)
        self.deposition_m = np.zeros(shape, dtype=float)
        self.rebound_m = np.zeros(shape, dtype=float)
        self.lake_potential = np.zeros(shape, dtype=float)
        self.lake_density_per_10000_km2 = np.zeros(shape, dtype=float)
        self.fjord_density = np.zeros(shape, dtype=float)
        self.fjord_sea = np.zeros(shape, dtype=bool)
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

    def _paired(self, name, masks, compute):
        """Share identical ice or coast geometry between two runs on one grid.

        A changed mountain seed need not move the sea or a single fjord.
        Keep each dependency separate and release it on the second read.
        """
        pair = self.paired_masks
        if pair is None:
            return compute()
        previous = pair.pop(name, None)
        if previous is not None:
            if all(np.array_equal(old, now) for old, now in zip(previous[0], masks)):
                return previous[1]
            return compute()
        result = compute()
        pair[name] = masks, result
        return result

    def _distance(self, name, sources):
        return self._paired(name, (sources,), lambda: jump_flood_distance(self.g, sources)[0])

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
        high_latitude = np.abs(g.lat2d_deg) >= SHEET_LATITUDE_DEG
        mountain_seed = (
            L & (self.original_elevation > 1550.0)
            & (warmest - cooling < 4.0)
        )
        sheet_seed = L & high_latitude & (
            (present_ice > 0.16) | (cold_phase_temp < SHEET_SEED_C)
        )
        seeds = sheet_seed | mountain_seed
        distance = self._distance("ice", seeds)

        reach = float(cfg.glacial_sheet_reach_km) * np.clip(strength, 0.15, 1.6)
        expansion = smoothstep(reach, 0.0, distance)
        thermal_permission = smoothstep(10.0, -9.0, cold_phase_temp)
        accumulation_supply = smoothstep(90.0, 1250.0, precip)
        sheet = expansion * thermal_permission * (0.45 + 0.55 * accumulation_supply)

        alpine = (
            smoothstep(ALPINE_FLOOR_M, 4300.0, self.original_elevation)
            * smoothstep(ALPINE_WARMEST_C, -5.0, warmest - cooling)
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
        # From the top of the ice down, over the cells that hand any on.
        order = np.argsort(surface.reshape(-1))[::-1]
        order = order[(active & desc & active[downstream])[order]]
        moved = flux.tolist()
        for index, target in zip(order.tolist(), downstream[order].tolist()):
            moved[target] += moved[index] * 0.992
        flux = np.asarray(moved, dtype=float)

        equivalents = flux.reshape(h, w) / np.maximum(g.cell_area_km2, 1.0)
        logged = np.log1p(np.maximum(equivalents, 0.0))
        covered = self.intensity > ICE_COVER_INTENSITY
        scale = float(np.percentile(logged[covered], 97.0)) if covered.any() else 1.0
        if self.held_flux_scale is not None:
            # A local rebuild's ice age wears the edit by the saved world's
            # flux scale, a percentile of the whole planet's ice
            # (world/local_rebuild.py glaciate_again).
            scale = float(self.held_flux_scale)
        self.flux_scale = scale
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
        # Both terms enter only multiplied by ice intensity or the retreat
        # band. Leave bare ground and open water out of all seven octaves.
        active = self.intensity > 0
        points = g.xyz[active]
        resistance_noise = np.zeros(L.shape)
        resistance_noise[active] = self.noise.fbm(
            points, octaves=4, freq=42.0, lacunarity=2.03, gain=0.50,
            offset=19.0)
        resistance = np.clip(0.92 - 0.18 * resistance_noise + 0.16 * shield,
                             0.62, 1.32)
        basin_noise = np.zeros(L.shape)
        basin_noise[active] = self.noise.fbm(
            points, octaves=3, freq=105.0, lacunarity=2.08, gain=0.48,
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
        # The glacial maximum's ice pressed its bed down, and the ground it
        # left has not finished rising (world/ice_sheets.py rebound_owed).
        # The author's held ground keeps its own heights.
        present_rise = getattr(self.climate, "ice_thickness_m", None)
        rebound = rebound_owed(self.maximum_ice_thickness_m,
                               0.0 if present_rise is None else present_rise)
        rebound = np.where(L, rebound, 0.0)
        if self.held is not None and self.held.shape == L.shape:
            rebound[self.held] = 0.0
        if self.terrain_protection is not None:
            erosion[self.terrain_protection.mask] = 0.0
            deposition[self.terrain_protection.mask] = 0.0
            rebound[self.terrain_protection.mask] = 0.0
        # Glaciation should reshape inherited land, not silently change the
        # requested land fraction or make new islands in this bounded pass.
        # A hollow already below the datum is land only because the sea
        # cannot reach it (world/sea_basins.py); lifting it to the floor
        # would fill in the lake it holds, so it keeps its own depth.
        reshaped = elev - erosion + deposition - rebound
        modified = np.where(L, np.maximum(reshaped, 1.0), elev)
        hollow = L & (elev <= 0.0)
        if hollow.any():
            modified = np.where(hollow, reshaped, modified)
        modified = self._fjords(modified, erosion, deposition)
        # A trough cut to the sea is all erosion (``_fjords``).
        rebound[self.fjord_sea] = 0.0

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
        self.rebound_m = rebound
        self.lake_potential = lake_potential
        self.lake_density_per_10000_km2 = lake_density
        if self.terrain_protection is not None:
            self.terrain_protection.restore(modified)
        self.elevation = modified

    def _fjords(self, modified, erosion, deposition):
        """Cut the outlet glaciers' troughs below the sea where the ice is gone.

        A trough's depth below the datum scales with the ice that flowed
        through it (``glacial_fjord_depth_m`` times the normalised flux), fades
        out FJORD_REACH_KM inland, needs high ground beside it to confine the
        ice and a cold-phase shore cold enough for the ice to have reached the
        sea, and is cut only where today's ice sheet no longer covers it: the
        land mask is the sea's reach over the ground (world/sea_basins.py), so
        a trough still full of ice is held at the land floor like the rest.
        A trough becomes sea only through its own cells to the ocean, never by
        joining a lake's hollow, and never where it would cut a landmass in
        two or drown an island whole. ``erosion`` and ``deposition`` are
        updated in place on the cells cut.
        """
        cfg, g, L = self.cfg, self.g, self.land
        shape = L.shape
        self.fjord_density = np.zeros(shape, dtype=float)
        self.fjord_sea = np.zeros(shape, dtype=bool)
        depth = float(getattr(cfg, "glacial_fjord_depth_m", 0.0))
        sea = ~L
        if depth <= 0.0 or not sea.any() or not self.ice_flux.any():
            return modified
        elev = self.original_elevation
        present_ice = np.asarray(
            getattr(self.climate, "ice_fraction", np.zeros(shape)), dtype=float)
        retreated = smoothstep(ICE_SHEET_COVER, 0.5 * ICE_SHEET_COVER, present_ice)
        # From the cell's edge, not its centre, so a shore cell is as near the
        # sea at every resolution.
        shore_km = np.maximum(
            self._distance("sea", sea) - 0.5 * float(g.dlat_km), 0.0)
        reach = smoothstep(FJORD_REACH_KM, 0.0, shore_km)
        ground = np.where(L, elev, 0.0)
        walls = np.maximum(ground, g.neighbors8(ground).max(axis=0))
        confined = 0.3 + 0.7 * smoothstep(150.0, 1200.0, walls)
        # The ice must have reached the sea: a tidewater glacier needs a cold
        # sea-level climate in the cold phase (Patagonia's calve today at a
        # mean of about 7 °C), however much ice the high ground above held.
        sea_level_cold = (self.cold_phase_temperature_c
                          + float(cfg.lapse_rate_c_per_km) * ground / 1000.0)
        tidewater = smoothstep(10.0, 4.0, sea_level_cold)
        trough = np.where(L, (
            depth * self.ice_flux * reach * retreated * confined * tidewater
            * smoothstep(0.05, 0.30, self.intensity)), 0.0)

        allowed = L.copy()
        if self.held is not None and self.held.shape == shape:
            allowed &= ~self.held
        if self.terrain_protection is not None:
            allowed &= ~self.terrain_protection.mask
        self.fjord_density = np.where(
            allowed, np.clip(trough / FJORD_NOTCH_M, 0.0, 1.0), 0.0)

        candidate = allowed & (elev > 0.0) & (trough >= FJORD_NOTCH_M)
        hollow = L & (elev <= 0.0)
        if hollow.any():
            candidate &= ~(g.neighbors8(hollow.astype(np.int8)).max(axis=0) > 0)
        # A fjord is cut between walls: land the ice did not cut on both sides
        # of the cell, along one of the four axes. A whole ice-front of deep
        # cells is a coast the grid moves back, not a fjord, and a peninsula
        # or an island the ice ran over is left standing.
        flanks = g.neighbors8((L & ~candidate).astype(np.int8)) > 0
        candidate &= np.any(flanks[:4] & flanks[4:], axis=0)
        if not candidate.any():
            return modified

        def connected():
            from .sea_basins import water_components
            labels, _ = water_components(g, sea | candidate)
            troughs = candidate & np.isin(labels, np.unique(labels[sea]))
            return self._keep_landmasses_whole(troughs)

        carved = self._paired("fjords", (sea, candidate), connected)
        if not carved.any():
            return modified

        # The sill: the mouth of a trough that runs on inland stands shallower
        # than the basin behind it. A trough one cell long is the whole fjord.
        at_sea = carved & (g.neighbors8(sea.astype(np.int8)).max(axis=0) > 0)
        inland = carved & ~at_sea
        mouth = at_sea & (g.neighbors8(inland.astype(np.int8)).max(axis=0) > 0)
        floor = -np.where(
            mouth, np.maximum(FJORD_SILL_SHARE * trough, FJORD_SILL_MIN_M), trough)
        modified = np.where(carved, np.minimum(modified, floor), modified)
        erosion[carved] = elev[carved] - modified[carved]
        deposition[carved] = 0.0
        self.fjord_density[carved] = 1.0
        self.fjord_sea = carved
        return modified

    def _keep_landmasses_whole(self, carved):
        """``carved`` without the troughs that would split a landmass or drown
        one whole (four-connected land, as analysis.label_components counts)."""
        g, L = self.g, self.land
        from .sea_basins import water_components
        before = _land_pieces(L)
        for _ in range(8):
            if not carved.any():
                return carved
            rest = L & ~carved
            after = _land_pieces(rest)
            # Removing cells cannot join two islands. Every surviving
            # piece has exactly one parent, so count its parent once,
            # without sorting a pair for every cell of the planet.
            parents = np.empty(int(after.max()) + 1, dtype=before.dtype)
            parents[after[rest]] = before[rest]
            pieces = np.bincount(parents, minlength=int(before.max()) + 1)
            split = np.flatnonzero(pieces > 1)
            drowned = np.flatnonzero(pieces == 0)
            if not split.size and not drowned.size:
                return carved
            troughs, _ = water_components(g, carved)
            culprits = set(np.unique(troughs[carved & np.isin(before, drowned)]))
            if split.size:
                # A trough that splits a landmass borders both of its parts;
                # failing one, every trough beside the split landmass goes.
                side = np.where(rest & np.isin(before, split), after, -1)
                near = g.neighbors8(side)
                beside = np.unique(troughs[carved & (near.max(axis=0) >= 0)])
                splitting = set()
                for label in beside:
                    parts = near[:, troughs == label]
                    if np.unique(parts[parts >= 0]).size > 1:
                        splitting.add(label)
                culprits |= splitting or set(beside)
            carved = carved & ~np.isin(troughs, sorted(culprits))
        return np.zeros_like(carved)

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
            "maximum_rebound_owed_m": round(float(self.rebound_m.max()), 2),
            "fjord_cells": int(self.fjord_sea.sum()),
            "fjord_area_km2": round(float(area[self.fjord_sea].sum()), 1),
            "deepest_fjord_m": round(float(
                -self.elevation[self.fjord_sea].min()) if self.fjord_sea.any()
                else 0.0, 1),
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


def _land_pieces(mask):
    """Four-connected pieces of ``mask``, longitude wrapping and the top and
    bottom rows edges (as analysis.label_components); ``-1`` off the mask."""
    mask = np.asarray(mask, dtype=bool)
    h, w = mask.shape
    index = np.arange(h * w, dtype=np.int64).reshape(h, w)
    pairs = [(index, np.roll(index, -1, axis=1)), (index[:-1], index[1:])]
    flat = mask.ravel()
    u = np.concatenate([a.ravel() for a, _ in pairs])
    v = np.concatenate([b.ravel() for _, b in pairs])
    keep = flat[u] & flat[v]
    u, v = u[keep], v[keep]
    parent = np.arange(h * w, dtype=np.int64)
    while u.size:
        pu, pv = parent[u], parent[v]
        differ = pu != pv
        if not differ.any():
            break
        u, v, pu, pv = u[differ], v[differ], pu[differ], pv[differ]
        np.minimum.at(parent, np.maximum(pu, pv), np.minimum(pu, pv))
        while True:
            jumped = parent[parent]
            if np.array_equal(jumped, parent):
                break
            parent = jumped
    out = np.full(h * w, -1, dtype=np.int64)
    roots = parent[flat]
    out[flat] = np.unique(roots, return_inverse=True)[1]
    return out.reshape(h, w)

"""Read the shipped observations on CartoVox's cell-centred Earth grid."""
import hashlib
import io
import json
from dataclasses import dataclass

import numpy as np

from .grid_sampling import box_grid
from .real_earth import _asset

BUNDLE = "observed-earth-025deg.npz"
MANIFEST = "observed-earth-025deg.json"

# Beck 2023 uses 30 codes. CartoVox also distinguishes tropical dry summer (As).
BECK_CODES = ("Af Am Aw BWh BWk BSh BSk Csa Csb Csc Cwa Cwb Cwc Cfa Cfb Cfc "
              "Dsa Dsb Dsc Dsd Dwa Dwb Dwc Dwd Dfa Dfb Dfc Dfd ET EF").split()
SEASON_MONTHS = {"midwinter": (11, 0, 1), "spring": (2, 3, 4),
                 "midsummer": (5, 6, 7), "autumn": (8, 9, 10)}
DAYS = np.array([31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])


def open_bundle(read=_asset):
    manifest = json.loads(read(MANIFEST))
    record = manifest["bundle"]
    raw = read(BUNDLE)
    if (record["name"] != BUNDLE or record["bytes"] != len(raw)
            or hashlib.sha256(raw).hexdigest() != record["sha256"]):
        raise ValueError("Observed Earth data failed its size or SHA-256 check.")
    if manifest["schema_version"] != 1:
        raise ValueError("Unsupported Observed Earth manifest version.")
    return np.load(io.BytesIO(raw), allow_pickle=False)


def koppen_classes(source):
    from .koppen import KOPPEN_INDEX
    lookup = np.array([-1, *(KOPPEN_INDEX[code] for code in BECK_CODES)], dtype=np.int16)
    return lookup[source]


def month_field(values, shape, missing, scale, offset):
    valid = values != missing
    if values.shape == shape:
        return np.where(valid, values.astype(np.float32) * scale + offset, np.nan)
    weight = box_grid(valid, shape)
    total = box_grid(np.where(valid, values, 0), shape)
    return np.divide(total, weight, out=np.full(shape, np.nan, np.float32),
                     where=weight > 0) * scale + offset


def _labels(values, shape):
    rows = ((np.arange(shape[0]) + .5) * values.shape[0] / shape[0]).astype(int)
    cols = ((np.arange(shape[1]) + .5) * values.shape[1] / shape[1]).astype(int)
    return values[np.ix_(rows, cols)]


@dataclass
class Observations:
    temperature: np.ndarray
    precipitation: np.ndarray
    koppen: np.ndarray
    cover: np.ndarray
    river_ids: np.ndarray
    downstream: np.ndarray
    lakes: np.ndarray
    levels: dict

    @classmethod
    def load(cls, shape, read=_asset):
        with open_bundle(read) as archive:
            def months(key, nodata, offset):
                packed = archive[key]
                return np.stack([month_field(m, shape, nodata, .1, offset) for m in packed])

            temperature = months("temp_min_monthly", -32768, -73.)
            temperature += months("temp_max_monthly", -32768, -73.)
            temperature *= .5
            rain = months("precip_monthly", 65535, 0.)
            downstream, ids = directed_channels(archive["river_vertices_millideg"],
                                                archive["river_offsets"], archive["river_line_ids"], shape)
            return cls(temperature, rain, koppen_classes(_labels(archive["koppen"], shape)),
                       _labels(archive["land_cover"], shape), ids, downstream,
                       _labels(archive["lakes"], shape), json.loads(str(archive["lake_levels"])))

    def apply_climate(self, climate):
        """Use the land normals wherever measured. Oceans retain the circulation solver."""
        t, p = self.temperature, self.precipitation
        measured_t = climate.land & np.isfinite(t).all(axis=0)
        measured_p = climate.land & np.isfinite(p).all(axis=0)

        def replace(current, values, mask):
            return np.where(mask, values, current)

        climate.temp_annual = replace(climate.temp_annual, np.average(t, axis=0, weights=DAYS), measured_t)
        climate.temp_warmest = replace(climate.temp_warmest, t.max(axis=0), measured_t)
        climate.temp_coldest = replace(climate.temp_coldest, t.min(axis=0), measured_t)
        climate.precip_annual = replace(climate.precip_annual, p.sum(axis=0, dtype=np.float64), measured_p)
        # Gauge totals do not identify a vapour source. Keep their origin
        # unresolved instead of assigning the simulated tracers to real rain.
        climate.precip_ocean_source_mm[measured_p] = 0.
        climate.precip_recycled_source_mm[measured_p] = 0.
        climate.precip_unresolved_source_mm[measured_p] = climate.precip_annual[measured_p]
        climate.moisture_unresolved_fraction[measured_p] = (climate.precip_annual[measured_p] > 0)
        totals = {key: climate._area_total(getattr(climate, attr)) for key, attr in
                  (("ocean", "precip_ocean_source_mm"), ("recycled", "precip_recycled_source_mm"),
                   ("unresolved", "precip_unresolved_source_mm"))}
        climate.moisture_provenance["source_share"] = {
            key: round(total / max(sum(totals.values()), 1e-12), 8) for key, total in totals.items()}
        climate.moisture_provenance["model_scope"] = (
            "The transport budget describes the simulated circulation. Observed land precipitation "
            "has unresolved vapour origin. Tracer attribution is retained over the remaining cells.")
        temperatures, rates = [], []
        for index, (name, season) in enumerate(climate.seasons.items()):
            months = list(SEASON_MONTHS[name])
            season["temperature"] = replace(season["temperature"],
                np.average(t[months], axis=0, weights=DAYS[months]), measured_t)
            rate = p[months].sum(axis=0, dtype=np.float64) / climate.season_weights[index]
            season["precip_mm"] = replace(season["precip_mm"], rate, measured_p)
            season["precip_raw"] = replace(season["precip_raw"], rate / climate.precip_scale, measured_p)
            temperatures.append(season["temperature"])
            rates.append(season["precip_mm"])
        rates = np.stack(rates)
        order = np.argsort(temperatures, axis=0)
        by_heat = np.take_along_axis(rates, order, axis=0)
        climate.precip_cold_season, climate.precip_warm_season = by_heat[[0, -1]]
        climate.precip_driest, climate.precip_wettest = rates.min(axis=0), rates.max(axis=0)
        amounts = np.take_along_axis(rates * climate.season_weights[:, None, None], order, axis=0)
        climate.precip_cold_half = amounts[:2].sum(axis=0)
        climate.precip_warm_half = amounts[2:].sum(axis=0)
        climate.precip_warm_half_share = climate.precip_warm_half / np.maximum(climate.precip_annual, 1e-9)

    def apply_cover(self, biome, canopy, land, lakes, temperature):
        """Translate IGBP cover to the existing biome and tree-canopy vocabulary."""
        from .biomes import BIOME_INDEX
        # IGBP 12 and 14 are cultivated cover. Represent the open cover without
        # placing modern human settlements or claiming a real agricultural history.
        keys = ("ocean", "taiga", "tropical_rain", "taiga", "temperate_forest",
                "temperate_forest", "semi_arid", "semi_arid", "savanna", "savanna",
                "temperate_grass", "marsh", "temperate_grass", "built_ground",
                "temperate_grass", "ice_cap", "hot_desert")
        cover = self.cover
        valid = (cover > 0) & (cover < len(keys)) & land & ~lakes
        ids = np.array([BIOME_INDEX[k] for k in keys])
        mapped = ids[np.minimum(cover, len(keys) - 1)]
        mapped[(cover == 16) & (temperature < 10.)] = BIOME_INDEX["cold_desert"]
        mapped[(cover == 7) & (temperature < 2.)] = BIOME_INDEX["tundra"]
        tree_share = np.array([0, .8, .9, .75, .75, .75, .15, .05, .45, .2,
                               .03, .12, .03, .02, .2, 0, 0])
        return np.where(valid, mapped, biome).astype(biome.dtype), np.where(
            valid, tree_share[np.minimum(cover, len(keys) - 1)], canopy)


def burn_water(grid, elevation, land, observed, lake_depth):
    """Condition the DEM before it is protected as supplied ground.

    Grade mapped channels with the same valley cutter used for a held river.
    Give each mapped lake a submerged bed and a rim at the bundled level.
    The standing-water solver uses those levels when routing overflow.
    """
    lake = observed.lakes != 0
    land = land | lake
    level_table = np.zeros(int(observed.lakes.max()) + 1)
    for index in np.unique(observed.lakes[lake]):
        level_table[index] = observed.levels[str(index)]
    levels = level_table[observed.lakes]
    ground = grade_channels(elevation, land, observed.downstream, lake, levels)
    # Rim and submerged floor remain distinct even on a one-cell lake.
    surface = np.where(lake, levels, -np.inf)
    rim = surface.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx or dy:
                adjacent = np.roll(surface, (dy, dx), axis=(0, 1))
                if dy > 0:
                    adjacent[0] = -np.inf
                elif dy < 0:
                    adjacent[-1] = -np.inf
                np.maximum(rim, adjacent, out=rim)
    ground = np.where(land & ~lake, np.maximum(ground, rim), ground)
    ground[lake] = np.minimum(ground[lake], levels[lake] - lake_depth)
    # One geographic anchor per polygon component. An island or a thin
    # strait can split one named lake into several bowls at Quick resolution.
    import cv2
    _, parts = cv2.connectedComponents(lake.astype(np.uint8), connectivity=8)
    cells = np.flatnonzero(lake)
    ordered = cells[np.lexsort((ground.flat[cells], parts.flat[cells]))]
    starts = ordered[np.r_[True, np.diff(parts.flat[ordered]) != 0]] if cells.size else []
    fills = []
    for cell in starts:
        r, c = divmod(int(cell), grid.w)
        fills.append({"lat": float(grid.lat_deg[r]), "lon": float(grid.lon_deg[c]),
                      "level_m": float(levels[r, c])})
    # A mapped lagoon can meet the open sea in a coarse coastal cell. Use the
    # same ocean boundary as the lake solver before erosion also reads it.
    from .settled_water import _sea_boundary
    routing_land, ground, _, _ = _sea_boundary(grid, ground, land)
    return ground, routing_land, fills


def directed_channels(vertices, offsets, ids, shape):
    """A D8 forest from ordered source polylines, retaining each river's identity."""
    from .drawn_rivers import river_cells
    h, w = shape
    # Revisiting a cell at coarse resolution collapses the intervening bend.
    # Rasterise one segment at a time so river_cells' deduplication across a
    # whole line cannot jump from a returning meander to a distant cell.
    receiver = np.full(h * w, -1, dtype=np.int32)
    names = np.zeros(h * w, dtype=np.uint16)
    for start, stop, name in zip(offsets, offsets[1:], ids):
        points = vertices[start:stop] * .001
        path, index = [], {}
        for a, b in zip(points, points[1:]):
            for row, col in river_cells((a, b), w, h):
                cell = row * w + col
                if cell in index:
                    while path[-1] != cell:
                        del index[path.pop()]
                else:
                    index[cell] = len(path)
                    path.append(cell)
        if path:
            names[path] = name
            receiver[path[:-1]] = path[1:]
    # A braided split rejoining within a pixel can close a loop between two
    # otherwise acyclic arcs. Cut one edge rather than send discharge in a cycle.
    done = np.zeros(receiver.size, bool)
    for start in np.flatnonzero(names):
        cell = int(start)
        walking = {}
        while cell >= 0 and not done[cell] and cell not in walking:
            walking[cell] = len(walking)
            cell = int(receiver[cell])
        if cell in walking:
            receiver[next(reversed(walking))] = -1
        done[list(walking)] = True
    return receiver.reshape(shape), names.reshape(shape)


def grade_channels(elevation, land, receiver, lake, levels):
    """Cut downstream over DEM sills, then fill pits up to a step above their outlet."""
    from .surface_flow import forest_layers
    shape = land.shape
    down = receiver.ravel().copy()
    ground = np.asarray(elevation, dtype=float).ravel().copy()
    # A lake fixes its level. Incoming and outgoing channel beds meet its
    # measured surface, independently of a submerged centreline's elevation.
    ground[lake.ravel()] = levels[lake].ravel()
    down[~land.ravel() | lake.ravel()] = -1
    outlet_height = np.where(land.ravel(), ground, 0.)
    bands = forest_layers(down)
    for band in bands:
        cells = band[down[band] >= 0]
        target = down[cells]
        dry = land.ravel()[target] & ~lake.ravel()[target]
        np.minimum.at(ground, target[dry], ground[cells[dry]] - .05)
    above_datum = land.ravel() & (np.asarray(elevation).ravel() >= 0.) & ~lake.ravel()
    ground[above_datum] = np.maximum(ground[above_datum], .05)
    # Keep the river above its receiving lake or sea, without levelling
    # the channel. Inland below-sea basins keep their own datum.
    for band in reversed(bands):
        cells = band[down[band] >= 0]
        target = down[cells]
        base = np.where(land.ravel()[target] & ~lake.ravel()[target],
                        ground[target], outlet_height[target])
        ground[cells] = np.maximum(ground[cells], base + .05)
    return ground.reshape(shape)

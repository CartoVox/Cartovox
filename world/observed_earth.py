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


def month_blend(phase, eccentricity, precession):
    """Calendar-month midpoints relative to the northern spring equinox (March 20)."""
    from .calendar import day_for_solar_longitude
    from .orbit import PHASE_ZERO_SOLAR_LONGITUDE_DEG
    days = DAYS.sum()
    day = (day_for_solar_longitude(PHASE_ZERO_SOLAR_LONGITUDE_DEG + 360. * phase,
                                   days, eccentricity, precession) + DAYS[:2].sum() + 19.) % days
    centres = np.cumsum(DAYS) - DAYS / 2
    next_index = np.searchsorted(centres, day, side="right") % 12
    previous = (next_index - 1) % 12
    fraction = ((day - centres[previous]) % days) / ((centres[next_index] - centres[previous]) % days)
    return previous, next_index, fraction


def _labels(values, shape):
    rows = ((np.arange(shape[0]) + .5) * values.shape[0] / shape[0]).astype(int)
    cols = ((np.arange(shape[1]) + .5) * values.shape[1] / shape[1]).astype(int)
    return values[np.ix_(rows, cols)]


def sample_shoreline(bits, x, y):
    """Sample measured water in projected tile pixels, with native cell centres at integers."""
    _, height, width = bits.shape
    cols = np.floor((np.nan_to_num(x) + .5) * 16).astype(np.int64) % (16 * width)
    rows = np.clip(np.floor((np.nan_to_num(y) + .5) * 16).astype(np.int64), 0, 16 * height - 1)
    offset = (rows % 16) * 16 + cols % 16
    word = bits[offset // 64, rows // 16, cols // 16]
    return ((word >> (offset % 64).astype(np.uint64)) & 1).astype(bool)


def subcell_grid(archive,prefix,shape):
    name=prefix+"lake_subcells"
    if name not in archive:
        return None
    source=archive[name]
    if source.shape[1:]==shape:
        return source
    h,w=shape
    sh,sw=source.shape[1:]
    result=np.zeros((4,h,w),np.uint64)
    ids=archive[prefix+"lake_shore_id"]
    target=_labels(ids,shape)
    for y in range(16):
        sy=((np.arange(h)*16+y+.5)*sh/h).astype(int)
        for x in range(16):
            sx=((np.arange(w)*16+x+.5)*sw/w).astype(int)
            bit=(sy[:,None]%16)*16+(sx[None,:]%16)
            r,c=sy[:,None]//16,sx[None,:]//16
            water=((source[bit//64,r,c]>>(bit%64).astype(np.uint64))&1)*(target==ids[r,c])
            result[y//4]|=water<<np.uint64((y%4)*16+x)
    return result


def area_classes(values, shape, missing):
    """Choose the class occupying the greatest spherical area in a model cell."""
    if values.shape == shape:
        return values
    source_rows = values.shape[0]
    latitude = 90 - (np.arange(source_rows) + .5) * 180 / source_rows
    area = np.cos(np.deg2rad(latitude)).astype(np.float32)[:, None]
    result = np.full(shape, missing, dtype=values.dtype)
    best = box_grid((values == missing) * area, shape)
    for code in np.unique(values):
        if code != missing:
            occupied = box_grid((values == code) * area, shape)
            result[occupied > best] = code
            np.maximum(best, occupied, out=best)
    return result


@dataclass
class Observations:
    temperature: np.ndarray
    precipitation: np.ndarray
    koppen: np.ndarray
    cover: np.ndarray
    river_ids: np.ndarray
    vertices: np.ndarray | None
    offsets: np.ndarray | None
    line_names: np.ndarray | None
    downstream: np.ndarray | None
    lakes: np.ndarray
    levels: dict
    sword: np.ndarray | None = None
    shore_ids: np.ndarray | None = None
    coverage: np.ndarray | None = None
    channels: np.ndarray | None = None
    marine: np.ndarray | None = None
    edges: np.ndarray | None = None
    branches: tuple | None = None
    lake_bits: np.ndarray | None = None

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
            lake_source = "quick_lakes" if shape == (360, 720) and "quick_lakes" in archive else "lakes"
            shore = "quick_" if shape == (360, 720) else ""
            return cls(temperature, rain, koppen_classes(area_classes(archive["koppen"], shape, 0)),
                       area_classes(archive["land_cover"], shape, 255), archive["rivers"],
                       archive.get("river_vertices_millideg"), archive.get("river_offsets"), archive.get("river_line_ids"),
                       None, _labels(archive[lake_source], shape), json.loads(str(archive["lake_levels"])),
                       archive.get("sword_flow" if shape == (720, 1440) else "quick_sword_flow")
                       if shape in ((720,1440),(360,720)) else None,
                       _labels(archive[shore+"lake_shore_id"],shape) if shore+"lake_shore_id" in archive else None,
                       _labels(archive[shore+"lake_sixteenths"],shape)/16 if shore+"lake_sixteenths" in archive else None,
                       lake_bits=subcell_grid(archive,shore,shape),
                       marine=archive.get(shore+"marine_channel") if shape in ((720,1440),(360,720)) else None,
                       edges=archive.get(shore+"sword_edges") if shape in ((720,1440),(360,720)) else None)

    def water_surface(self, ground, land):
        """Water head for terrain routing across surveyed lake beds."""
        lake = (self.lakes>0) & land
        levels = np.zeros(int(self.lakes.max())+1)
        for i in np.unique(self.lakes[lake]):
            levels[i] = self.levels[str(i)]
        return np.where(lake,levels[self.lakes],ground)

    def apply_climate(self, climate):
        """Use the land normals wherever measured. Oceans retain the circulation solver."""
        t, p = self.temperature, self.precipitation
        measured_t = climate.land & np.isfinite(t).all(axis=0)
        measured_p = climate.land & np.isfinite(p).all(axis=0)

        # The saved world carries the same monthly measurements used here.
        # A finite sentinel keeps archive validity checks and old readers simple.
        climate.observed_temp_monthly = np.where(measured_t, t, -9999.).astype(np.float32)
        climate.observed_precip_monthly = np.where(measured_p, p, -9999.).astype(np.float32)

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
    import cv2
    lake = observed.lakes != 0
    # ETOPO records bathymetry in large inland lakes. A part of that bed
    # outside the sampled shoreline cannot be an ocean outlet for the lake.
    _, wet_components = cv2.connectedComponents((~land | lake).astype(np.uint8))
    sea_areas = np.bincount(wet_components[~land], minlength=int(wet_components.max()) + 1)
    inland = np.zeros_like(sea_areas, dtype=bool)
    inland[np.unique(wet_components[lake])] = True
    inland[0] = False
    if sea_areas.max():
        inland[sea_areas.argmax()] = False
    land = land | lake | inland[wet_components]
    if observed.vertices is None:
        observed.downstream, observed.river_ids = raster_channels(observed.river_ids, elevation, land)
    else:
        observed.downstream, observed.river_ids = directed_channels(
            observed.vertices, observed.offsets, observed.line_names, land.shape, elevation, land)
    observed.channels = observed.river_ids != 0
    if getattr(observed, "sword", None) is not None:
        observed.downstream, observed.channels = surveyed_network(observed.sword, observed.downstream, observed.river_ids)
        # A mapped centreline crossing an estuary can start several cells
        # seaward of the ETOPO shoreline. Keep its connected watercourse up
        # to the final surveyed step. The receiving sea remains ocean.
        marine = getattr(observed, "marine", None)
        if marine is not None:
            from .observed_distributaries import marine_crossings
            marine = marine_crossings(marine,observed.downstream) & ~lake & observed.channels
            land = land & ~marine
            elevation = np.where(marine, np.minimum(-.05, elevation), elevation)
            observed.downstream[marine] = -1
        tidal = (observed.downstream >= 0) & ~land
        land = land | tidal
        elevation = np.where(tidal, .05, elevation)
    arms = None
    if getattr(observed, 'edges', None) is not None:
        from .observed_distributaries import select
        arms = select(observed.downstream, observed.channels, land, lake, observed.edges)
        observed.branches = arms
    level_table = np.zeros(int(observed.lakes.max()) + 1)
    for index in np.unique(observed.lakes[lake]):
        level_table[index] = observed.levels[str(index)]
    levels = level_table[observed.lakes]
    ground = grade_channels(elevation, land, observed.downstream, lake, levels, arms)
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
    # Regrade after the rim is set. A channel at the shore of a high
    # neighbouring lake can otherwise jump up onto that rim by kilometres.
    ground = grade_channels(ground, land, observed.downstream, lake, levels, arms)
    ground[lake] = np.minimum(ground[lake], levels[lake] - lake_depth)
    # One geographic anchor per polygon component. An island or a thin
    # strait can split one named lake into several bowls at Quick resolution.
    fills = []
    rows, cols = np.nonzero(lake)
    ids = observed.lakes[rows, cols]
    order = np.argsort(ids)
    for group in np.split(order, np.flatnonzero(np.diff(ids[order])) + 1):
        if not group.size:
            continue
        rr, cc = rows[group], cols[group]
        r0, c0 = rr.min(), cc.min()
        footprint = np.zeros((rr.max()-r0+1, cc.max()-c0+1), np.uint8)
        footprint[rr-r0, cc-c0] = 1
        _, components = cv2.connectedComponents(footprint, connectivity=8)
        parts = components[rr-r0, cc-c0]
        priority = np.lexsort((ground[rr, cc], parts))
        first = priority[np.r_[True, np.diff(parts[priority]) != 0]]
        for r, c in zip(rr[first], cc[first]):
            fills.append({"lat": float(grid.lat_deg[r]), "lon": float(grid.lon_deg[c]),
                          "level_m": float(levels[r, c])})
    # A mapped lagoon can meet the open sea in a coarse coastal cell. Use the
    # same ocean boundary as the lake solver before erosion also reads it.
    from .settled_water import _sea_boundary
    # A lagoon may have a bed below sea level and a surface at or above it.
    # Test for seawater crossing the surface, then restore the surveyed bed.
    routing_land, boundary, _, _ = _sea_boundary(grid, np.where(lake,levels,ground), land)
    ground = np.where(lake & routing_land,ground,boundary)
    return ground, routing_land, fills


def directed_channels(vertices, offsets, ids, shape, elevation, land):
    """Orient the vector network toward its outlets on ETOPO.

    Natural Earth segments can be digitised in either direction. Rasterise
    consecutive vertices as undirected edges, keeping nearby parallel rivers
    separate unless their actual lines meet within a cell. From each seaward
    outlet, minimise adverse bed rise first, then the distance to the outlet.
    """
    from collections import defaultdict
    from .drawn_rivers import river_cells
    h, w = shape
    edges = defaultdict(set)
    labels = np.zeros(h * w, dtype=np.uint16)
    for start, stop, name in zip(offsets, offsets[1:], ids):
        coords = vertices[start:stop] * .001
        for a, b in zip(coords, coords[1:]):
            cells = [r * w + c for r, c in river_cells((a, b), w, h)]
            labels[cells] = name
            for first, second in zip(cells, cells[1:]):
                edges[first].add(second)
                edges[second].add(first)

    return _orient_channels(edges, labels, elevation, land)


def raster_channels(river_ids, elevation, land):
    """Project adjacent source cells before reducing the grid, so narrow reaches survive Quick."""
    from collections import defaultdict
    sh, sw = river_ids.shape
    h, w = land.shape
    rows, cols = np.nonzero(river_ids)
    def project(r, c):
        return ((2 * r + 1) * h // (2 * sh)) * w + (2 * c + 1) * w // (2 * sw)

    edges = defaultdict(set)
    labels = np.zeros(h * w, dtype=river_ids.dtype)
    source = project(rows, cols)
    labels[source] = river_ids[rows, cols]
    # Each pair occurs once. Segments that meet on the source grid form a
    # junction. Nearby cells that contain no mapped river stay disconnected.
    for dy, dx in ((0, 1), (1, -1), (1, 0), (1, 1)):
        nr, nc = rows + dy, (cols + dx) % sw
        valid = (nr < sh) & (river_ids[np.minimum(sh - 1, nr), nc] > 0)
        for first, second in zip(source[valid], project(nr[valid], nc[valid])):
            if first != second:
                edges[first].add(second)
                edges[second].add(first)
    return _orient_channels(edges, labels, elevation, land)


def _orient_channels(edges, labels, elevation, land):
    import heapq
    h, w = land.shape
    # A connected inland sea below datum is a terminal basin. Only the
    # largest connected sea defines the coastal outlets of through rivers.
    import cv2
    _, seas = cv2.connectedComponents((~land).astype(np.uint8))
    counts = np.bincount(seas.ravel())
    ocean = seas == (1 + counts[1:].argmax()) if counts.size > 1 else ~land
    import_boundary = np.pad(ocean, ((0, 0), (1, 1)), mode="wrap").astype(np.uint8)
    coast = cv2.dilate(import_boundary, np.ones((3, 3), np.uint8))[:, 1:-1].ravel()
    bed = np.asarray(elevation).ravel()
    receiver = np.full(h * w, -1, dtype=np.int32)
    seen = set()
    for start in edges:
        if start in seen:
            continue
        component = [start]
        seen.add(start)
        for cell in component:
            for other in edges[cell]:
                if other not in seen:
                    component.append(other)
                    seen.add(other)
        ends = [c for c in component if len(edges[c]) == 1]
        mouths = [c for c in ends if coast[c]]
        if not mouths:
            candidates = [c for c in component if ocean.flat[c]]
            mouths = [min(candidates or ends or component, key=lambda c: (bed[c], c))]
        costs = {cell: 0. for cell in mouths}
        queue = [(0., cell) for cell in mouths]
        heapq.heapify(queue)
        while queue:
            cost, cell = heapq.heappop(queue)
            if cost > costs[cell]:
                continue
            for other in edges[cell]:
                # An ascent costs more than one level reach, while ties on
                # flat deltas move toward the nearer coastal outlet.
                adverse = max(0., min(4000., bed[cell]) - min(4000., bed[other]))
                new = cost + 1. + adverse * .2
                if new < costs.get(other, np.inf):
                    costs[other] = new
                    receiver[other] = cell
                    heapq.heappush(queue, (new, other))
    return receiver.reshape(land.shape), labels.reshape(land.shape)


def grade_channels(elevation, land, receiver, lake, levels, arms=None):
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
    bands = forest_layers(down,arms)
    second = np.full(down.size,-1,np.int32)
    if arms is not None:
        second[arms[0]] = arms[1]
    def edges(band):
        primary = band[down[band]>=0]
        fork = band[second[band]>=0]
        return np.r_[primary,fork],np.r_[down[primary],second[fork]]
    for band in bands:
        cells,target = edges(band)
        dry = land.ravel()[target] & ~lake.ravel()[target]
        np.minimum.at(ground, target[dry], ground[cells[dry]] - .05)
    above_datum = land.ravel() & (np.asarray(elevation).ravel() >= 0.) & ~lake.ravel()
    ground[above_datum] = np.maximum(ground[above_datum], .05)
    # Keep the river above its receiving lake or sea, without levelling
    # the channel. Inland below-sea basins keep their own datum.
    for band in reversed(bands):
        cells,target = edges(band)
        base = np.where(land.ravel()[target] & ~lake.ravel()[target],
                        ground[target], outlet_height[target])
        np.maximum.at(ground,cells,base+.05)
    return ground.reshape(shape)


def surveyed_network(codes, natural_down, natural_names):
    """Join SWORD to the Natural Earth linework in gaps and beyond its surveyed ends."""
    h, w = codes.shape
    steps = np.flatnonzero(codes.ravel() > 0)
    dy, dx = np.divmod(codes.ravel()[steps] - 1, 3)
    down = natural_down.ravel().copy()
    down[steps] = (steps//w + dy-1)*w + (steps%w + dx-1)%w
    # A Natural Earth continuation can turn upstream through the SWORD
    # segment that reaches it. Keep the surveyed end in that case.
    ends = np.flatnonzero((codes.ravel() == 0) & (down >= 0))
    for end in ends:
        cell, seen = int(end), set()
        while cell >= 0 and cell not in seen:
            seen.add(cell)
            cell = int(down[cell])
        if cell >= 0:
            down[end] = -1
    # At an intersection between surveys, never let an inferred direction
    # bring a SWORD reach back to itself. Remove just the inferred step.
    remove_cycles(down, codes.ravel() <= 0)
    return down.reshape(h,w), (codes >= 0) | (natural_names != 0)


def remove_cycles(down, adjustable):
    """Break only ambiguous links where two individually acyclic forests meet."""
    # Mark only components that have not already reached a known outlet.
    state = np.zeros(down.size, np.uint8)
    for start in np.flatnonzero(down >= 0):
        if state[start]:
            continue
        trail = []
        cell = int(start)
        while cell >= 0 and not state[cell]:
            state[cell] = 1
            trail.append(cell)
            cell = int(down[cell])
        if cell >= 0 and state[cell] == 1:
            cycle = trail[trail.index(cell):]
            candidates = [i for i in cycle if adjustable[i]]
            if not candidates:
                raise ValueError('Cycle inside surveyed river reaches')
            down[candidates[0]] = -1
        state[trail] = 2

"""Read the shipped observations on CartoVox's cell-centred Earth grid."""
import hashlib
import io
import json
from dataclasses import dataclass
from functools import lru_cache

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
#: IGBP land cover: classes 1-16 are surveyed ground, 15 permanent snow and ice.
IGBP_CLASSES = 17
IGBP_SNOW_AND_ICE = 15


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


@lru_cache(maxsize=1)
def _land_temperature():
    """The measured monthly means over land at the survey's own quarter
    degree, packed, and which cells were measured."""
    with open_bundle() as archive:
        low, high = archive["temp_min_monthly"], archive["temp_max_monthly"]
    measured = ((low != -32768) & (high != -32768)).all(axis=0)
    return ((low.astype(np.int32) + high) // 2).astype(np.int16), measured


@lru_cache(maxsize=256)
def _land_cell(lat, lon):
    _packed, measured = _land_temperature()
    rows, cols = measured.shape
    reach = int(12 * rows / 180)
    r0, c0 = int((90 - lat) * rows / 180), int((lon + 180) * cols / 360)
    r = np.clip(np.arange(r0 - reach, r0 + reach + 1), 0, rows - 1)
    wide = min(cols // 2, int(reach / max(np.cos(np.radians(lat)), .1)))
    c = np.arange(c0 - wide, c0 + wide + 1) % cols
    here = measured[np.ix_(r, c)]
    if not here.any():
        return None
    dy = (np.arange(-reach, reach + 1) * 180 / rows)[:, None]
    dx = (np.arange(-wide, wide + 1) * 360 / cols)[None, :] * np.cos(np.radians(lat))
    j, i = np.unravel_index(np.where(here, dy ** 2 + dx ** 2, np.inf).argmin(), here.shape)
    return int(r[j]), int(c[i])


def land_months(lat, lon):
    """Real Earth's twelve monthly mean temperatures at the measured land
    nearest a point; None where no land lies within about 1300 km."""
    cell = _land_cell(round(float(lat), 2), round((float(lon) + 180.) % 360. - 180., 2))
    if cell is None:
        return None
    packed, measured = _land_temperature()
    row, col = cell
    return {"lat": 90 - (row + .5) * 180 / measured.shape[0],
            "lon": (col + .5) * 360 / measured.shape[1] - 180,
            "temperature": packed[:, row, col].astype(float) * .1 - 73., "days": DAYS}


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
    #: Where the author's own climate moved the measured Köppen class
    #: (``apply_climate``); None when the climate is Earth's as measured.
    moved: np.ndarray | None = None
    moved_koppen: np.ndarray | None = None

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
                       _natural(area_classes(archive["land_cover"], shape, 255)), archive["rivers"],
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
        """Use the land normals wherever measured. Oceans retain the circulation solver.

        An author's own seasons or a warmer or colder planet are laid on the
        measured months. Where that changes a place's Köppen class, its class,
        ground cover and ice are worked out from the changed months instead of
        the survey's, which describes the climate it no longer has.
        """
        from . import author_seasons
        t, p = self.temperature, self.precipitation
        cfg = climate.cfg
        warmer = float(getattr(cfg, "atmospheric_greenhouse_c", 0.0))
        self.moved = self.moved_koppen = None
        if warmer or author_seasons.changed(cfg):
            from .flat_climate import koppen
            known = climate.land & np.isfinite(t).all(axis=0) & np.isfinite(p).all(axis=0)

            def classes(months, rain):
                return koppen(np.where(known, months, 0.), np.where(known, rain, 0.), known, cfg)[0]

            before = classes(t, p)
            p = author_seasons.held_rain(p, t, cfg, weights=DAYS)
            t = author_seasons.held_months(t, cfg, weights=DAYS, warmer_c=warmer)
            now = classes(t, p)
            self.moved = known & (now != before)
            self.moved_koppen = np.where(self.moved, now, self.koppen)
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
        # The land ice is surveyed too. The biomes draw IGBP's permanent snow
        # and ice as the ice cap (apply_cover); the simulated summers had put
        # the sheet's edge far inland, so the relief drew a bare ring round
        # Antarctica that the biome map covered with ice.
        surveyed = climate.land & (self.cover > 0) & (self.cover < IGBP_CLASSES)
        if surveyed.any():
            from .ice_sheets import ice_sheet_thickness
            climate.ice_fraction = np.where(
                surveyed, (self.cover == IGBP_SNOW_AND_ICE).astype(float), climate.ice_fraction)
            if self.moved is not None:
                from .climate import LAND_ICE_WARM_SEASON_C, smoothstep
                climate.ice_fraction = np.where(
                    self.moved, smoothstep(*LAND_ICE_WARM_SEASON_C, climate.temp_warmest),
                    climate.ice_fraction)
            climate.realized_ice_fraction = float(np.average(
                climate.ice_fraction, weights=np.broadcast_to(climate.g.cell_area_km2, climate.land.shape)))
            climate.ice_thickness_m = ice_sheet_thickness(
                climate.g, climate.cfg, climate.elev, climate.ice_fraction, climate.land)
            climate.surface_km = climate.elev_km + climate.ice_thickness_m / 1000.0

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
        if self.moved is not None:
            valid &= ~self.moved
        ids = np.array([BIOME_INDEX[k] for k in keys])
        mapped = ids[np.minimum(cover, len(keys) - 1)]
        mapped[(cover == 16) & (temperature < 10.)] = BIOME_INDEX["cold_desert"]
        mapped[(cover == 7) & (temperature < 2.)] = BIOME_INDEX["tundra"]
        tree_share = np.array([0, .8, .9, .75, .75, .75, .15, .05, .45, .2,
                               .03, .12, .03, .02, .2, 0, 0])
        return np.where(valid, mapped, biome).astype(biome.dtype), np.where(
            valid, tree_share[np.minimum(cover, len(keys) - 1)], canopy)


#: MODIS IGBP's urban and built-up class.
IGBP_URBAN = 13


def natural_cover(cover: np.ndarray, ground: np.ndarray) -> np.ndarray:
    """IGBP ``cover`` with each urban cell on ``ground`` given the most
    common natural class among its eight neighbours (the lowest class on a
    tie; longitude wraps), filled in from a city's edge to its middle. A
    city with no natural cover beside it on any side is open grassland."""
    cover = np.asarray(cover).copy()
    ground = np.asarray(ground, dtype=bool)
    todo = ground & (cover == IGBP_URBAN)
    natural = (cover > 0) & (cover < IGBP_CLASSES) & (cover != IGBP_URBAN)
    while todo.any():
        counts = np.zeros((IGBP_CLASSES,) + cover.shape, dtype=np.int16)
        for dy in (-1, 0, 1):
            rows = np.clip(np.arange(cover.shape[0]) + dy, 0, cover.shape[0] - 1)
            for dx in (-1, 0, 1):
                if dx == dy == 0:
                    continue
                c = np.roll(cover[rows], -dx, axis=1)
                ok = np.roll(natural[rows], -dx, axis=1)
                for k in np.unique(c[ok & todo]):
                    counts[k] += (ok & (c == k)).astype(np.int16)
        best = counts.argmax(axis=0)
        reached = todo & (counts.max(axis=0) > 0)
        if not reached.any():
            break
        cover[reached] = best[reached]
        natural |= reached
        todo &= ~reached
    cover[todo] = 10  # grassland
    return cover


def _natural(cover: np.ndarray) -> np.ndarray:
    """The surveyed cover with no city in it (``natural_cover``): Real
    Earth has no real cities, so urban cover is never saved as Built
    ground, an author's paving, nor named by the inspector (ZM1c)."""
    return natural_cover(cover, (cover > 0) & (cover < IGBP_CLASSES))


def burn_water(grid, elevation, land, observed, lake_depth):
    """Condition the DEM before it is protected as supplied ground.

    Grade mapped channels with the same valley cutter used for a held river.
    Give each mapped lake a submerged bed and a rim at the bundled level.
    The standing-water solver uses those levels when routing overflow.
    """
    import cv2
    lake = observed.lakes != 0
    # ETOPO includes the bed of large lakes outside their sampled shore.
    # Reclaim a basin only when the survey maps most of its wet cells as
    # lake. A lagoon touching the Black Sea must not claim the whole sea
    # just because this grid cannot resolve the Bosporus.
    count, wet_components = cv2.connectedComponents((~land | lake).astype(np.uint8))
    wet_cells = np.bincount(wet_components[~land], minlength=count)
    lake_cells = np.bincount(wet_components[~land & lake], minlength=count)
    lake_bed = (2 * lake_cells > wet_cells)[wet_components]
    land = land | lake | lake_bed
    # On a coarse grid a diagonal of negative cells can join a dry
    # depression (Qattara) to the sea. Trust surveyed ground only where
    # the detailed coast also finds no water anywhere in the cell.
    dry = np.zeros_like(land)
    if getattr(observed, "cover", None) is not None:
        from .earth_coast import bitmap, cell_land_share
        coast = bitmap()
        if coast is not None:
            dry = (~land & (elevation < 0) & (observed.cover > 0) & (observed.cover < IGBP_CLASSES)
                   & (cell_land_share(coast, *land.shape) == 1))
            land |= dry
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
            marine = marine_crossings(marine, observed.downstream) & ~lake & ~lake_bed & observed.channels
            dry &= ~marine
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
    surface = np.where(lake, levels, ground)
    surface[dry] = 0.0  # keep the measured divide for routing, not for the saved heights
    routing_land, boundary, _, _ = _sea_boundary(grid, surface, land)
    # Low dry ground beside the sea stays at the divide: left below the sea's
    # level, the erosion's routing has no barrier to hold the water back.
    from .surface_topology import neighbours
    beside_sea = (~routing_land.ravel()[neighbours(grid)]).any(axis=0).reshape(land.shape)
    ground = np.where((lake | (dry & ~beside_sea)) & routing_land, ground, boundary)
    return ground, routing_land, fills


def drain_mapped_rivers(grid, elevation, land, lake_depth, read=_asset):
    """Grade Earth's mapped rivers through the sills a coarse grid leaves.

    For Real Earth with simulated water (RD52). Averaged into build cells,
    the gorges that drain the Congo, the Amazon or the Sudd vanish and each
    basin became a closed bowl the lake solver filled: three quarters of a
    Quick build's lake area lay where no surveyed lake is. The mapped
    channels (Natural Earth centrelines joined to SWORD where surveyed) are
    cut downstream over each sill as Observed Earth cuts them.

    A cut through a real lake drained it, so each surveyed lake keeps a
    basin: a bowl ``lake_depth`` deep at its middle inside a rim at its level,
    as ``burn_water`` gives it. Shallow hollows with no surveyed water (the
    forest roof ETOPO reads over the Amazon) are filled to their spill.
    No water, level or coast is imposed: whether a basin fills is the
    simulation's (climate, inflow, evaporation).

    Against HydroLAKES, lake area where no surveyed lake is fell from 6.9
    to 1.4 million km2 at the Quick tier and from 10.4 to 1.4 at Full;
    Victoria, Tanganyika, Malawi and Winnipeg came back. Each lake now
    lives on its own water budget, so where the simulated climate is short
    of water (the Great Lakes below Superior) a lake is smaller than the
    real one instead of filled from a flooded basin round it. Dry land
    against ETOPO: r 0.9989 -> 0.9977 at Quick.
    """
    shape = land.shape
    with open_bundle(read) as archive:
        vertices = archive.get("river_vertices_millideg")
        if vertices is None:
            down, ids = raster_channels(archive["rivers"], elevation, land)
        else:
            down, ids = directed_channels(vertices, archive["river_offsets"], archive["river_line_ids"],
                                          shape, elevation, land)
        sword = archive.get("sword_flow" if shape == (720, 1440) else "quick_sword_flow")
        source = "quick_lakes" if shape == (360, 720) and "quick_lakes" in archive else "lakes"
        lakes = _labels(archive[source], shape)
        surveyed = json.loads(str(archive["lake_levels"]))
        shares = "quick_lake_sixteenths" if shape == (360, 720) else "lake_sixteenths"
        share = _labels(archive[shares], shape) / 16.0 if shares in archive else (lakes != 0) * 1.0
    wet = share > 0
    if sword is not None and sword.shape == shape:
        down, _ = surveyed_network(sword, down, ids)
    lake = (lakes != 0) & land
    # Each lake stands at its surveyed level or ETOPO's surface over it (the
    # median of its open-water cells), whichever is higher. A varzea lake surveyed at
    # 1 m in ground ETOPO reads at 30 m became a pit the simulation filled
    # past its shores; over Michigan or Ladoga ETOPO holds the lakebed.
    #
    # ETOPO is read only where a cell is mostly water: averaged over a cell
    # of mountains a small lake stood hundreds of metres too high and dammed
    # its river (the Mackenzie held Great Slave at 303 m, not 148).
    table = np.zeros(int(lakes.max()) + 1)
    for index, value in surveyed.items():
        if int(index) < table.size:
            table[int(index)] = float(value)
    open_water = lake & (share >= .5)
    lake_ids = lakes[open_water]
    order = np.argsort(lake_ids, kind="stable")
    heights = np.asarray(elevation, float)[open_water][order]
    starts = np.r_[0, np.flatnonzero(np.diff(lake_ids[order])) + 1]
    for start, stop in zip(starts, np.r_[starts[1:], lake_ids.size]):
        index = lake_ids[order][start]
        etopo = np.median(heights[start:stop])
        table[index] = max(etopo, table[index]) if str(index) in surveyed else etopo
    level = table[lakes]
    # A lake holds a basin only in the whole cells its surveyed water fills:
    # a valley lake an eighth of a cell wide was carved into every cell it
    # touched, and each filled whole (interior British Columbia stood at 51
    # thousand km2 of water for 10 thousand surveyed, in cell-shaped blobs).
    # A lake finer than the grid still sets its river's level and outlet, as
    # any lake does, but its cells lie flat at that level, with no bowl or
    # rim to hold standing water: land with the river through it.
    resolved = resolved_lake_cells(lakes, share, land)
    # A lake whose level is below the datum (Ladoga is surveyed at -10 m)
    # keeps ETOPO's basin cell by cell: carved to that level its graded
    # outlet opened it to the sea and the lake was levelled away.
    low = lake & (level < .05)
    level[low] = np.asarray(elevation, float)[low]
    ground = grade_channels(elevation, land, down, lake, level, lift=False)
    # A rim at the lake's level round it. Round a great lake every
    # neighbour rises to it, or Michigan and Winnipeg drained through shore
    # cells that average in ETOPO's lakebed. Round a small one a shore cell
    # holding surveyed water rises to it; a dry neighbour rises at most
    # RIM_LIFT_M: a build cell lower than a mountain lake is a valley,
    # and lifting it whole raised ground by hundreds of metres.
    # Lakes that touch are one water: a small lake beside Winnipeg drained
    # it through its own lower rim.
    import cv2
    _, groups = cv2.connectedComponents(lake.astype(np.uint8), connectivity=8)
    # Measured by surveyed water, not build cells, so a lake is great or
    # small the same at every resolution.
    rows = np.nonzero(lake)[0]
    cell_km2 = (2 * np.pi * 6371.0 / shape[1]) * (np.pi * 6371.0 / shape[0]) * np.cos(
        np.deg2rad(90.0 - (rows + .5) * 180.0 / shape[0]))
    area = np.zeros(int(groups.max()) + 1)
    np.add.at(area, groups[lake], cell_km2 * np.where(wet[lake], share[lake], 1.0))
    great = lake & (area[groups] >= GREAT_LAKE_KM2)

    def rim_of(cells):
        surface = np.where(cells, level, -np.inf)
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
        return rim

    small = rim_of(lake & resolved & ~great)
    small = np.where(wet, small, np.minimum(small, ground + RIM_LIFT_M))
    # Not across a river that only passes by: a rim on the main stem dammed
    # the Amazon behind its floodplain lakes. A river that enters a great
    # lake or leaves it holds the lake's level (the Red into Winnipeg, its
    # Nelson); a small lake rims no river at all (the Rideau leaves Big
    # Rideau Lake into the St Lawrence's cell, and Ontario stood at 136 m).
    flat = down.ravel()
    channel = (flat >= 0).reshape(shape)
    touching = np.zeros(lake.size, bool)
    touching[flat[lake.ravel() & (flat >= 0)]] = True
    entering = (flat >= 0) & lake.ravel()[np.maximum(flat, 0)]
    passing = ((flat >= 0) & ~touching & ~entering).reshape(shape)
    ground = np.where(land & ~lake & ~passing, np.maximum(ground, rim_of(great)), ground)
    ground = np.where(land & ~lake & ~channel, np.maximum(ground, small), ground)
    # A lake's outlet opens at its level: grade_channels starts each river
    # below a lake, so the St Clair stood 20 m over Huron and Huron spilled
    # out through Chicago instead. Never below a great lake it also borders.
    ground = ground.ravel()
    source = np.flatnonzero(lake.ravel() & ~low.ravel() & (flat >= 0))
    target = flat[source]
    open_ = land.ravel()[target] & ~lake.ravel()[target]
    # A line that leaves a lake and comes back within a few cells is its
    # shore, not its outlet: the Niagara's leaves Ontario, runs beside Erie
    # and re-enters, and cut to Ontario's level it drained Erie.
    step, own = target.copy(), lakes.ravel()[source]
    for _ in range(RETURN_CELLS):
        step = np.where(step >= 0, flat[np.maximum(step, 0)], -1)
        open_ &= ~((step >= 0) & (lakes.ravel()[np.maximum(step, 0)] == own))
    bordering = rim_of(great).ravel()[target[open_]]
    np.minimum.at(ground, target[open_], np.maximum(level.ravel()[source[open_]], bordering) - .05)
    ground = grade_channels(ground.reshape(shape), land, down, lake, level, lift=False)
    ground = _open_estuaries(grid, ground, land, lake, down)
    # Never down to the sea here: a coastal lagoon's bed would open the
    # coast (Observed Earth settles that with its own sea boundary), and a
    # bed at the datum was taken for sea-level ground (Ladoga vanished), so
    # a bed stops a metre above it.
    #
    # The bed is a bowl, ``lake_depth`` deep at its middle and shallow at
    # its shore: carved flat, a lake the simulated climate could not fill
    # whole was empty (Erie at the Full tier) rather than smaller.
    inner = cv2.distanceTransform(lake.astype(np.uint8), cv2.DIST_L2, 3)
    widest = np.zeros(table.size)
    np.maximum.at(widest, lakes[lake], inner[lake])
    bowl = np.maximum(inner[lake] / np.maximum(widest[lakes[lake]], 1.0), .1)
    bed = np.maximum(level[lake] - lake_depth * bowl, 1.0)
    floor = np.asarray(elevation, float)[lake]
    # A cell finer than the grid is the lake's shore at its level: lower,
    # it drained the whole cells beside it (Dubawnt stood empty).
    ground[lake] = np.where(resolved[lake], np.minimum(floor, bed), np.maximum(ground[lake], level[lake]))
    # Where two lakes' cells touch, the higher keeps its edge at its level:
    # Winnipeg drained through the carved beds of the small lakes round it.
    # Only a lake that holds water can drain another: in lake country every
    # cell of Michikamau touched some lake finer than the grid, and each was
    # raised to the level, leaving it no basin at all.
    step = np.zeros(shape, bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx or dy:
                other = np.roll(lakes, (dy, dx), axis=(0, 1))
                below = np.roll(np.where(lake & resolved, level, np.inf), (dy, dx), axis=(0, 1))
                if dy:
                    below[0 if dy > 0 else -1] = np.inf
                step |= lake & (other != 0) & (other != lakes) & (below < level - .5)
    ground = np.where(step, np.maximum(ground, level), ground)
    # A lake finer than the grid beside one that fills whole cells is that
    # lake's shore, at its level: graded to its own lower level, the small
    # lakes round Dubawnt and Michikamau drained them dry.
    shore = rim_of(lake & resolved)
    ground = np.where(lake & ~resolved & ~channel, np.maximum(ground, shore), ground)
    # The same holds on a lake's own outlet: where it runs into a lower lake
    # finer than the grid, that cell is the outlet at the lake's level, or
    # it drained the lake above it (Bratsk into the Ust-Ilim cell at 291 m,
    # Dubawnt into a pond at 188). A river that only passes is left alone.
    ground = _outlet_shore(ground, lakes, lake & resolved & ~low, lake & ~resolved & channel, level, flat)
    ground = _fill_canopy_pits(grid, ground, land, lake & resolved, lake & ~resolved)
    return np.where(land, ground, elevation).astype(np.asarray(elevation).dtype)


def _outlet_shore(ground, lakes, holding, fine, level, flat):
    """Raise each fine lake cell on a holding lake's outlet, beside its water, to that lake's level.

    ``holding`` marks lake cells that hold water, ``fine`` lake cells finer
    than the grid that a river runs through and ``flat`` the river network's
    next cell. A fine cell within RETURN_CELLS of a lake down its river and
    touching that lake's water stands at the lake's level less 5 cm, as any
    outlet opens.
    """
    shape = lakes.shape
    ids = lakes.ravel()
    start = np.flatnonzero((lakes != 0).ravel() & (flat >= 0))
    owner, step = ids[start], flat[start]
    cells, owners = [], []
    for _ in range(RETURN_CELLS):
        live = step >= 0
        owner, step = owner[live], step[live]
        hit = fine.ravel()[step] & (ids[step] != owner)
        cells.append(step[hit])
        owners.append(owner[hit])
        step = flat[step]
    cells, owners = np.concatenate(cells), np.concatenate(owners)
    if not cells.size:
        return ground
    rows, cols = np.divmod(cells, shape[1])
    beside = np.zeros(cells.size, bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx or dy:
                y = rows + dy
                inside = (y >= 0) & (y < shape[0])
                n = np.clip(y, 0, shape[0] - 1) * shape[1] + (cols + dx) % shape[1]
                beside |= inside & holding.ravel()[n] & (ids[n] == owners)
    table = np.zeros(int(ids.max()) + 1)
    table[ids[holding.ravel()]] = level.ravel()[holding.ravel()]
    out = ground.copy().ravel()
    np.maximum.at(out, cells[beside], table[owners[beside]] - .05)
    return out.reshape(shape)


def resolved_lake_cells(lakes, share, land):
    """The cells of each surveyed lake that a grid of this size can hold as water.

    A lake is given its cells in order of their surveyed water, most first,
    for as long as the water still to place fills at least half the next
    cell: a lake's painted area is its surveyed area rounded to whole cells,
    and a lake smaller than half a cell is finer than the grid and stays
    land, its river running through, as a coast is read at a cell's centre.
    A cell that is mostly water is kept whichever lakes share it. The rule scales with the grid, so a finer build resolves more and smaller
    lakes; lake country (the Shield, Finland) keeps the many lakes that fill
    its cells.
    """
    shape = lakes.shape
    rows = np.arange(shape[0])
    # Cell areas in a lake's own units are all that matter: shares of a cell
    # at each latitude, with no planet radius.
    weight = np.cos(np.deg2rad(90.0 - (rows + .5) * 180.0 / shape[0]))[:, None] * np.ones(shape)
    held = (lakes != 0) & land
    flat = np.flatnonzero(held)
    if not flat.size:
        return held
    ids = lakes.ravel()[flat]
    size = weight.ravel()[flat]
    water = np.where(share.ravel()[flat] > 0, share.ravel()[flat], 0.0) * size
    order = np.lexsort((flat, -water, ids))
    ids, flat, size, water = ids[order], flat[order], size[order], water[order]
    starts = np.r_[0, np.flatnonzero(np.diff(ids)) + 1]
    keep = np.zeros(flat.size, bool)
    for start, stop in zip(starts, np.r_[starts[1:], ids.size]):
        left = float(water[start:stop].sum())
        for k in range(start, stop):
            if left < .5 * size[k]:
                break
            keep[k] = True
            left -= size[k]
    out = np.zeros(lakes.size, bool)
    out[flat[keep]] = True
    # A cell mostly under water is water whichever lakes share it: lake
    # country's cells hold many lakes, none of which alone fills half.
    return out.reshape(shape) | (held & (share >= .5))


#: Touching surveyed lakes with this much surveyed water together (km2) lift every neighbour to their rim.
GREAT_LAKE_KM2 = 2000.0
#: A river leaving a lake and re-entering it within this many cells is shore, not outlet.
RETURN_CELLS = 8
#: Farthest a mapped river's inland end is carved on to the sea (km).
ESTUARY_KM = 300.0
#: Most a surveyed lake's rim lifts a neighbouring cell in simulated Earth (m), a small lake's.
RIM_LIFT_M = 25.0
#: Deepest hollow with no surveyed water that simulated Earth fills (m).
#: ETOPO reads the forest roof over the Amazon and the Congo: open
#: floodplain under it is a hollow 10-30 m deep, which the lake solver
#: filled into seas the size of France. Real closed basins (Tarim, Eyre,
#: Chad, the Aral) are hundreds of metres deep and keep their hollows.
CANOPY_PIT_M = 40.0


def _open_estuaries(grid, ground, land, lake, down):
    """Carve a mapped river that stops short of the grid's coast on to the sea.

    A centreline ends where its source map's coast is; averaged ETOPO puts
    the coast of a wide estuary further out, and the cells between stood as
    a dam (the St Lawrence ended at Quebec behind 290 m of averaged shore,
    holding Ontario at 136 m). Only ends within ESTUARY_KM of the sea: a
    river that ends far inland ends in its own basin (the Okavango)."""
    from .hydrography import priority_flood
    flat = down.ravel()
    fed = np.zeros(flat.size, bool)
    fed[flat[flat >= 0]] = True
    ends = np.flatnonzero(fed & (flat < 0) & land.ravel() & ~lake.ravel())
    if not ends.size:
        return ground
    _, parent = priority_flood(grid, ground, land)
    parent, sea, out = parent.ravel(), ~land.ravel(), ground.ravel().copy()
    longest = int(np.ceil(ESTUARY_KM / (np.pi * 6371.0 / land.shape[0])))
    for end in ends:
        path, cell = [], int(parent[end])
        while cell >= 0 and not sea[cell] and len(path) <= longest:
            path.append(cell)
            cell = int(parent[cell])
        if cell < 0 or not sea[cell] or len(path) > longest:
            continue
        cap = out[end]
        for cell in path:
            cap = max(cap - .05, .05)
            out[cell] = min(out[cell], cap)
    return out.reshape(land.shape)


def _fill_canopy_pits(grid, ground, land, lake, finer=None):
    """Fill shallow hollows to their spill height, round any surveyed lake in them.

    A hollow whose only surveyed water is finer than the grid (``finer``) is
    filled whatever its depth: the valley it averages into holds a river,
    not a cell of standing water.
    """
    import cv2
    from .hydrography import priority_flood
    filled, _ = priority_flood(grid, ground, land)
    depth = np.where(land, filled - ground, 0.0)
    hollow = depth > .01
    if not hollow.any():
        return ground
    count, labels = cv2.connectedComponents(hollow.astype(np.uint8), connectivity=8)
    # A surveyed lake's own carved bed does not count, and is kept: a
    # floodplain lake stays a lake in the hollow filled round it.
    dry = hollow & ~lake
    deepest = np.zeros(count)
    np.maximum.at(deepest, labels[dry], depth[dry])
    shallow = deepest <= CANOPY_PIT_M
    if finer is not None:
        fine = np.zeros(count, bool)
        fine[labels[hollow & finer]] = True
        held = np.zeros(count, bool)
        held[labels[hollow & lake]] = True
        shallow |= fine & ~held
    shallow[0] = False
    return np.where(shallow[labels] & dry, filled, ground)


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


def grade_channels(elevation, land, receiver, lake, levels, arms=None, lift=True):
    """Cut downstream over DEM sills, then fill pits up to a step above their
    outlet (``lift``; without it the channels are only cut)."""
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
    for band in (reversed(bands) if lift else ()):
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

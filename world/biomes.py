"""
Biome classification.

A Koeppen-style decision tree drives the top-level split (does water limit
life here, or does cold?), then temperature, seasonality and terrain refine it
into something a story can use. Seasonality matters as much as totals: 900 mm
spread evenly is temperate forest, the same 900 mm dumped in one season is
savanna.
"""

import numpy as np

from .sphere import smoothstep

# id, name, rgb, short description
BIOMES = [
    ("ocean",              "Open ocean",              (24, 52, 98)),
    ("shelf",              "Shelf sea",               (46, 96, 152)),
    ("reef",               "Warm reef shallows",      (74, 162, 174)),
    ("lake",               "Freshwater lake",         (78, 134, 190)),
    ("salt_pan",           "Salt pan",                (214, 209, 196)),
    ("ice_cap",            "Ice cap",                 (246, 249, 252)),
    ("polar_desert",       "Polar desert",            (206, 214, 222)),
    ("tundra",             "Tundra",                  (150, 158, 136)),
    ("alpine",             "Alpine zone",             (176, 172, 170)),
    ("taiga",              "Boreal forest",           (44, 86, 68)),
    ("cold_steppe",        "Cold steppe",             (158, 156, 112)),
    ("cold_desert",        "Cold desert",             (188, 172, 146)),
    ("temperate_forest",   "Temperate broadleaf forest", (78, 124, 60)),
    ("temperate_rain",     "Temperate rainforest",    (36, 100, 72)),
    ("temperate_grass",    "Temperate grassland",     (154, 172, 88)),
    ("mediterranean",      "Mediterranean woodland",  (132, 146, 74)),
    ("hot_desert",         "Subtropical desert",      (232, 202, 132)),
    ("semi_arid",          "Semi-arid scrub",         (196, 176, 104)),
    ("savanna",            "Tropical savanna",        (176, 172, 76)),
    ("monsoon_forest",     "Monsoon forest",          (96, 146, 62)),
    ("tropical_rain",      "Tropical rainforest",     (30, 104, 52)),
    ("wetland",            "Wetland / marsh",         (96, 132, 112)),
    ("mangrove",           "Mangrove coast",          (68, 118, 92)),
]

BIOME_INDEX = {b[0]: i for i, b in enumerate(BIOMES)}
BIOME_COLORS = np.array([b[2] for b in BIOMES], dtype=np.uint8)
BIOME_NAMES = [b[1] for b in BIOMES]


def smooth_biome_boundaries(grid, biome_id, mutable_land, passes=1):
    """Remove isolated categorical pixels without moving physical coastlines.

    This is deliberately not a blur. A cell changes only when at most one of
    its eight neighbours agrees and a plurality of at least three neighbours
    agrees on a single *land* biome. Oceans, lakes and salt pans therefore
    cannot eat small islands, while coherent narrow ecotones and mountain belts
    survive because their cells agree along the feature.
    """
    out = np.asarray(biome_id, dtype=np.int16).copy()
    mutable = np.asarray(mutable_land, dtype=bool)
    first_land = BIOME_INDEX["ice_cap"]
    for _ in range(max(0, int(passes))):
        neighbours = grid.neighbors8(out)
        agreement = (neighbours == out[None, :, :]).sum(axis=0)
        counts = np.stack([
            (neighbours == biome).sum(axis=0)
            for biome in range(first_land, len(BIOMES))
        ])
        winner_offset = np.argmax(counts, axis=0)
        winner_count = np.max(counts, axis=0)
        winner = winner_offset + first_land
        replace = mutable & (agreement <= 1) & (winner_count >= 3)
        if not replace.any():
            break
        out = np.where(replace, winner, out).astype(np.int16)
    return out


#: The two classes a small, isolated dry patch is folded out of.
DESERT_CLASSES = ("hot_desert", "cold_desert")
_RING = np.array([(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx])


def fold_small_deserts(grid, biome_id, mutable_land, steppe_for, min_area_km2):
    """Deserts too small to be a region become the dry country around them.

    Köppen's dry threshold is a knife edge, and an interior whose rainfall
    hovers near it comes out as a mosaic: county-sized patches of desert
    speckled through steppe and grassland, dozens to a continent. On a map
    of a world those are not deserts, they are the dry heart of the steppe.
    Each connected desert patch smaller than ``min_area_km2`` takes the
    plurality class of the land touching it, or its zone's steppe when
    nothing but water or desert touches it. Large deserts are untouched,
    and so are the physical fields this reads: the aridity index is exact
    everywhere, this is the classification's own scale of coherence.
    """
    from .analysis import label_components
    out = np.asarray(biome_id, dtype=np.int16).copy()
    if min_area_km2 <= 0.0:
        return out
    mutable = np.asarray(mutable_land, dtype=bool)
    desert = mutable & np.isin(out, [BIOME_INDEX[name] for name in DESERT_CLASSES])
    if not desert.any():
        return out
    labels, components = label_components(grid, desert)
    height, width = out.shape
    for component in components:
        if component["area_km2"] >= min_area_km2:
            continue
        cells = component["cells"]
        rows = cells[:, 0][:, None] + _RING[:, 0][None, :]
        cols = (cells[:, 1][:, None] + _RING[:, 1][None, :]) % width
        inside = (rows >= 0) & (rows < height)
        rows, cols = rows[inside], cols[inside]
        ring = (labels[rows, cols] != component["id"]) & mutable[rows, cols] & ~desert[rows, cols]
        around = out[rows[ring], cols[ring]]
        if around.size:
            winner = int(np.bincount(around).argmax())
        else:
            winner = int(np.bincount(steppe_for[cells[:, 0], cells[:, 1]]).argmax())
        out[cells[:, 0], cells[:, 1]] = winner
    return out


KOPPEN_WARM_HALF_SHARE = 0.70
KOPPEN_COLD_HALF_SHARE = 0.70


def koppen_offset(cfg, climate):
    """The seasonality term in Köppen's dry-climate threshold R = 20T + offset.

    Köppen asks a single question: does at least 70% of the year's rain fall in
    the warm half-year, at least 70% in the cold half-year, or neither? Warm-wet
    ground needs far more rain to escape being classed as dry, because it
    evaporates as it lands; cold-wet ground needs none of that allowance.

    The original implementation asked a different question and mapped the answer
    to the wrong constant:

        warm_biased = p_wet > 1.7 * p_dry                       # seasonality
        offset = where(warm_biased, 280, 140)
        offset = where(p_dry > 0.85 * p_wet, 0, offset)         # evenness -> 0

    The second test is true exactly when the driest season is within 15% of the
    wettest — the definition of an *even* distribution — yet it assigned the
    cold-season constant of 0. Evenly-watered ground therefore got the lowest
    possible threshold and came out systematically wetter than Köppen would
    have it, while genuinely cold-season-wet ground never got the 0 at all.
    Neither test looked at when the rain actually arrived, which is the only
    thing the rule is about.
    """
    share = getattr(climate, "precip_warm_half_share", None)
    if share is None:
        # A climate object from before the half-year split existed. Fall back
        # to "evenly distributed", the middle constant, rather than guessing.
        return np.full(np.shape(climate.precip_annual),
                       float(cfg.koppen_offset_even_mm))
    return np.where(
        share >= KOPPEN_WARM_HALF_SHARE, cfg.koppen_offset_summer_mm,
        np.where(share <= 1.0 - KOPPEN_COLD_HALF_SHARE,
                 cfg.koppen_offset_winter_mm, cfg.koppen_offset_even_mm))


#: The map-reading classes a biome guide can set, and how much each one
#: thickens (above 1) or thins (below 1) the canopy under it.
PAINTED_WOODLAND = {"forest": 3.0, "wetland": 1.2, "grassland": 0.45,
                    "desert": 0.2, "tundra": 0.35, "ice": 0.1}


def painted_woodland(classes, class_ids):
    """A woodland multiplier from a biome guide's classes (1 where it says
    nothing), so painted forest closes its canopy and painted desert opens it."""
    raster = np.asarray(classes)
    factor = np.ones(raster.shape, dtype=float)
    for index, name in enumerate(class_ids or ()):
        if name in PAINTED_WOODLAND:
            factor[raster == index] = PAINTED_WOODLAND[name]
    return factor


def follow_painted(out, mutable, classes, class_ids, *, t_ann, t_hot, t_cold,
                   p_ann, p_dry, summer_dry, cfg):
    """Biomes where a biome guide painted them.

    The class says what grows; the simulated climate says which kind: painted
    forest is taiga in the cold, rainforest or monsoon forest in the tropics,
    temperate rainforest, Mediterranean woodland or broadleaf forest between.
    Mountains, water and unclassed land are left to the simulation.
    """
    raster = np.asarray(classes)
    polar = t_hot < 10.0
    boreal = ~polar & (t_cold < -8.0)
    tropical = t_cold >= 17.0
    temperate = ~polar & ~boreal & ~tropical
    idx = BIOME_INDEX
    for index, name in enumerate(class_ids or ()):
        cells = mutable & (raster == index)
        if not cells.any():
            continue
        if name == "ice":
            chosen = np.full(out.shape, idx["ice_cap"])
        elif name == "tundra":
            chosen = np.where(p_ann < 150.0, idx["polar_desert"], idx["tundra"])
        elif name == "desert":
            chosen = np.where(t_ann < 12.0, idx["cold_desert"], idx["hot_desert"])
        elif name == "grassland":
            chosen = np.where(tropical, idx["savanna"],
                              np.where(polar | boreal, idx["cold_steppe"], idx["temperate_grass"]))
        elif name == "forest":
            tropical_forest = np.where(p_dry < cfg.tropical_wet_floor_mm,
                                       idx["monsoon_forest"], idx["tropical_rain"])
            temperate_forest = np.where(
                p_ann > cfg.temperate_rain_mm, idx["temperate_rain"],
                np.where(summer_dry & (t_hot > 19.0), idx["mediterranean"],
                         idx["temperate_forest"]))
            chosen = np.where(polar | boreal, idx["taiga"],
                              np.where(tropical, tropical_forest, temperate_forest))
        elif name == "wetland":
            chosen = np.full(out.shape, idx["wetland"])
        else:
            continue
        out = np.where(cells, chosen, out)
    return out


def classify(grid, cfg, elev, land, climate, hydro, woodland=None, painted=None):
    """Returns (biome_id_map, canopy_density, aridity_index).

    ``woodland`` is an optional per-cell multiplier on ``cfg.forest_cover``:
    where a region brief or a painted stroke asks for more forest (above 1)
    or a clearing (below 1).

    ``painted`` is a biome guide's class raster on this grid,
    ``{"classes": uint8 raster, "class_ids": [...]}``: its classes become the
    biomes (see follow_painted), after the simulation's own smoothing so a
    small painted desert is not folded away.
    """
    t_ann = climate.temp_annual
    t_hot = climate.temp_warmest
    t_cold = climate.temp_coldest
    p_ann = climate.precip_annual
    p_dry = climate.precip_driest
    p_wet = climate.precip_wettest

    b = np.full(elev.shape, BIOME_INDEX["ocean"], dtype=np.int16)

    # ---- water ---------------------------------------------------------
    sea = ~land
    shelf = sea & (elev > -cfg.shelf_sea_depth_m)
    reef = shelf & (elev > -cfg.reef_max_depth_m) & (climate.temp_annual > cfg.reef_min_temp_c)
    b[sea] = BIOME_INDEX["ocean"]
    b[shelf] = BIOME_INDEX["shelf"]
    b[reef] = BIOME_INDEX["reef"]

    # ---- how dry is it, really -----------------------------------------
    offset = koppen_offset(cfg, climate)
    threshold = 20.0 * t_ann + offset
    threshold = np.maximum(threshold, 60.0)
    aridity = p_ann / np.maximum(threshold, 1e-6)     # <0.5 desert, <1 steppe

    # How readily trees close in (``forest_cover``, and anything an author
    # painted): it scales the moisture woodland sees, never the desert test,
    # so a greener world keeps its deserts and at 1 nothing moves.
    wood = float(getattr(cfg, "forest_cover", 1.0))
    if woodland is not None:
        wood = wood * np.asarray(woodland, dtype=float)
    wooded_aridity = aridity * wood

    desert = aridity < 0.5
    steppe = (aridity >= 0.5) & (wooded_aridity < 1.0)

    seasonality = (p_wet - p_dry) / np.maximum(p_wet + p_dry, 1e-6)

    # ---- the tree ------------------------------------------------------
    polar = t_hot < 10.0
    boreal = ~polar & (t_cold < -8.0)
    tropical = t_cold >= 17.0
    temperate = ~polar & ~boreal & ~tropical

    L = land
    out = b

    # Polar
    ice = L & polar & (t_hot < -2.0)
    out = np.where(L & polar, BIOME_INDEX["tundra"], out)
    out = np.where(L & polar & desert, BIOME_INDEX["polar_desert"], out)
    out = np.where(ice, BIOME_INDEX["ice_cap"], out)

    # Boreal
    out = np.where(L & boreal, BIOME_INDEX["taiga"], out)
    out = np.where(L & boreal & steppe, BIOME_INDEX["cold_steppe"], out)
    out = np.where(L & boreal & desert, BIOME_INDEX["cold_desert"], out)

    # Which season the rain actually arrives in
    p_warm = climate.precip_warm_season
    p_cold = climate.precip_cold_season
    summer_dry = p_warm < 0.45 * p_cold          # true Mediterranean signature
    dry_season = 1.0 - p_dry / np.maximum(p_wet, 1e-6)

    # Temperate
    med = temperate & summer_dry & (t_hot > 19.0)
    wet_temp = temperate & (p_ann > cfg.temperate_rain_mm)
    out = np.where(L & temperate, BIOME_INDEX["temperate_forest"], out)
    out = np.where(L & wet_temp, BIOME_INDEX["temperate_rain"], out)
    out = np.where(L & med, BIOME_INDEX["mediterranean"], out)
    out = np.where(L & temperate & steppe, BIOME_INDEX["temperate_grass"], out)
    out = np.where(L & temperate & desert & (t_ann < 12.0), BIOME_INDEX["cold_desert"], out)
    out = np.where(L & temperate & desert & (t_ann >= 12.0), BIOME_INDEX["hot_desert"], out)

    # Tropical, following Koeppen's A-group split. The distinction is absolute,
    # not proportional: rainforest survives because even its driest season stays
    # above roughly 60 mm/month, however much falls in the wet season. A ratio
    # test instead classifies the entire equatorial belt as monsoon, because the
    # ITCZ crossing overhead twice a year always leaves a relative minimum.
    wet_floor = cfg.tropical_wet_floor_mm       # mm/yr rate ~ 60 mm/month
    out = np.where(L & tropical, BIOME_INDEX["tropical_rain"], out)
    out = np.where(L & tropical & (p_dry < wet_floor), BIOME_INDEX["monsoon_forest"], out)
    out = np.where(L & tropical & (p_dry < wet_floor) & (p_ann * wood < cfg.savanna_max_precip_mm),
                   BIOME_INDEX["savanna"], out)
    out = np.where(L & tropical & steppe, BIOME_INDEX["semi_arid"], out)
    out = np.where(L & tropical & desert, BIOME_INDEX["hot_desert"], out)

    # ---- terrain overrides ---------------------------------------------
    # Alpine: above the local tree line, which falls roughly linearly with
    # latitude (~4,300 m at the equator, ~1,000 m at 60°, sea level by ~78°).
    # It must fall gently: a steeper law drives the treeline underground in the
    # subpolar zone and mislabels every cold upland as alpine rock, which wipes
    # out tundra and taiga entirely.
    treeline_m = cfg.treeline_base_m - cfg.treeline_fall_m_per_deg * np.abs(grid.lat2d_deg)
    # Only meaningful where trees could grow at all; past that latitude the
    # polar branch above already has the right answer.
    alpine = L & (elev > treeline_m) & (treeline_m > 300.0)
    out = np.where(alpine, BIOME_INDEX["alpine"], out)
    out = np.where(alpine & (t_hot < 0.0), BIOME_INDEX["ice_cap"], out)

    # Wetlands: flat, wet, poorly drained ground near big rivers and deltas.
    slope = hydro.max_slope
    wetland_catchment = np.maximum(4000.0, grid.cell_area_km2 * 4.0)
    boggy = L & (slope < 0.0025) & (p_ann > 700.0) \
        & (hydro.drainage_km2 > wetland_catchment)
    out = np.where(boggy, BIOME_INDEX["wetland"], out)

    # Mangrove: tropical, genuinely intertidal, and essentially at sea level.
    # Older worlds without a tide layer retain the elevation fallback.
    tides = getattr(hydro, "tides", None)
    if tides is not None and tides.enabled:
        coastal = L & tides.intertidal & (tides.coastal_range_m >= 0.25)
    else:
        coastal = L & (elev < 12.0)
    mangrove = coastal & (t_cold > 16.0) & (p_ann > 900.0)
    out = np.where(mangrove, BIOME_INDEX["mangrove"], out)

    # Preserve the simulated thresholds, but remove one-cell categorical
    # artifacts before water receives its authoritative final labels.
    mutable_land = L & ~hydro.lake & ~hydro.salt_pan
    out = smooth_biome_boundaries(
        grid, out, mutable_land,
        passes=getattr(cfg, "biome_smoothing_passes", 1))
    # A desert is a region, not a county. Patches below the map's scale of
    # coherence fold into the steppe of their zone.
    steppe_for = np.where(
        tropical, BIOME_INDEX["semi_arid"],
        np.where(temperate, BIOME_INDEX["temperate_grass"],
                 np.where(boreal, BIOME_INDEX["cold_steppe"], BIOME_INDEX["tundra"]))
    ).astype(np.int16)
    out = fold_small_deserts(grid, out, mutable_land, steppe_for,
                             float(cfg.desert_min_area_km2))
    if painted is not None:
        out = follow_painted(
            out, mutable_land, painted["classes"], painted["class_ids"],
            t_ann=t_ann, t_hot=t_hot, t_cold=t_cold, p_ann=p_ann, p_dry=p_dry,
            summer_dry=summer_dry, cfg=cfg)

    # Standing water last, so it wins over whatever it sits in.
    out = np.where(hydro.lake, BIOME_INDEX["lake"], out)
    out = np.where(hydro.salt_pan, BIOME_INDEX["salt_pan"], out)

    # ---- canopy density -------------------------------------------------
    # How closed the forest is, 0 (bare) to 1 (full canopy). Drives how the
    # woodland actually reads on the ground rather than just its label.
    warmth = smoothstep(-6.0, 12.0, t_ann) * smoothstep(46.0, 30.0, t_hot)
    water = smoothstep(0.55, 1.9, wooded_aridity)
    steep = smoothstep(0.06, 0.012, slope)
    above_treeline = smoothstep(0.0, 700.0, treeline_m - elev)
    canopy = warmth * water * (0.55 + 0.45 * steep) * above_treeline
    canopy = np.where(L, np.clip(canopy, 0.0, 1.0), 0.0)
    canopy = grid.smooth(canopy, passes=2, weight=0.35) * L

    return out.astype(np.int16), canopy, aridity

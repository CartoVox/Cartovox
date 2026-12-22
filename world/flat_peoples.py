"""A flat world's peoples (docs/design/flat-worlds.md, P5a).

:func:`flat_civilisation` runs the globe's civilisation stages on a flat
world's plane end to end: where people settle and the founding hearths
(world/civilization.py), who can reach whom across the sea
(world/contact.py), the roads, realms, sea lanes and passes
(world/settlement.py), the places' growth along their roads
(world/settlement_population.py) and the names (world/names.py). It reads
the world's fields under the globe archive's names -- what
world/flat_world.py saves in ``world_data.npz`` with the ground
world/flat_ground.py adds -- so it runs from a build in progress or from a
saved world alike.

The stages are the globe's own: the geometry they measure with is the
grid's (world/planar_grid.py), through ``jump_flood_distance``, the planar
router (world/transport_routing.py ``router_for``) and the plane branches
in the settlement and contact code, so a flat world's distances are
straight and its east and west edges meet only on a torus.

The world build's orchestration (world/override.py ``generate_world``) is
not called: a flat build is its own (world/flat_world.py ``build``), which
calls this after its ground; world/flat_publish.py writes what it returns
into the world's files, with the lore (P5b). A rebuild holds the places
whose ground did not change and carries their numbers and names
(``before``). The impossible layer runs on the sheet when the world asks
for it (world/fantasy.py's plane branches). What the author drew and wrote
-- the realm roster, drawn cities and borders, the staged edits of towns,
realms, roads and walls -- is read as a globe's rebuild reads it
(world/flat_author.py), and the natural regions are named last
(world/flat_regions.py).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Callable, Dict, Mapping, Optional

import numpy as np

#: The fields :func:`flat_civilisation` reads (the globe archive's names
#: and the flat world's monthly climate).
REQUIRED_FIELDS = (
    "elevation", "land", "biome_id", "canopy", "aridity",
    "temp_annual", "precip_annual", "flat_temp_monthly", "flat_precip_monthly",
    "is_river", "lake", "drainage_km2", "discharge_mean_m3s", "discharge_min_m3s",
    "discharge_peak_m3s", "channel_regime_id", "lake_regime_id", "channel_receiver",
    "groundwater_storage_mm", "soil_fertility", "soil_rockiness", "soil_drainage",
    "soil_depth_m", "resource_development_potential", "farming_potential",
    "depth_to_water_m", "aquifer_thickness_m",
)
SECONDS_PER_YEAR = 365.25 * 86400.0


def missing_fields(fields: Mapping[str, Any]) -> list:
    """The fields of :data:`REQUIRED_FIELDS` ``fields`` lacks."""
    return [name for name in REQUIRED_FIELDS if name not in fields]


def _monthly_seasons(temp_monthly, precip_monthly):
    """The globe climate's ``seasons`` from the flat world's twelve months
    (world/flat_ground.py :data:`SEASON_MONTHS`)."""
    from .flat_ground import SEASON_MONTHS
    temp_monthly = np.asarray(temp_monthly, dtype=float)
    precip_monthly = np.asarray(precip_monthly, dtype=float)
    rains = {name: precip_monthly[list(months)].mean(axis=0) * 12.0
             for name, months in SEASON_MONTHS.items()}
    # A cell whose four seasons are all dry still needs a pattern for its
    # year's rain to be shared over (world/seasonal_rainfall.py refuses
    # otherwise); a long narrow sheet left whole rows like that, and its
    # build failed in the farming limits. Only those cells get an even
    # trace, as the archive's seasonal frames already do
    # (flat_world.seasonal_fields), so every other cell reads as before.
    dry = np.all([rain <= 0.0 for rain in rains.values()], axis=0)
    out = {}
    for name, months in SEASON_MONTHS.items():
        rain = np.where(dry, 1e-3, rains[name]) if np.any(dry) else rains[name]
        out[name] = {"temperature": temp_monthly[list(months)].mean(axis=0),
                     "precip_mm": rains[name], "precip_raw": rain}
    return out


def views(grid, fields: Mapping[str, Any]) -> SimpleNamespace:
    """The saved fields as the civilisation stages read their inputs:
    ``clim``, ``hyd``, ``surface``, ``resources`` and ``groundwater``."""
    from .terrain_metrics import maximum_descent

    def field(name, dtype=float):
        return np.asarray(fields[name], dtype=dtype)

    land = field("land", bool)
    elevation = field("elevation")
    shape = land.shape
    frames = _monthly_seasons(fields["flat_temp_monthly"], fields["flat_precip_monthly"])
    temps = np.stack([season["temperature"] for season in frames.values()])
    precs = np.stack([season["precip_mm"] for season in frames.values()])
    rows, cols = np.indices(shape)
    warm, cold = temps.argmax(axis=0), temps.argmin(axis=0)
    monthly = field("flat_temp_monthly")
    clim = SimpleNamespace(
        temp_annual=field("temp_annual"),
        temp_warmest=field("temp_warmest") if "temp_warmest" in fields else monthly.max(axis=0),
        temp_coldest=field("temp_coldest") if "temp_coldest" in fields else monthly.min(axis=0),
        precip_annual=field("precip_annual"),
        precip_wettest=precs.max(axis=0), precip_driest=precs.min(axis=0),
        precip_warm_season=precs[warm, rows, cols], precip_cold_season=precs[cold, rows, cols],
        seasons=frames, season_weights=np.full(len(frames), 1.0 / len(frames)),
        wind_u_annual=field("wind_u") if "wind_u" in fields else np.zeros(shape),
        wind_v_annual=field("wind_v") if "wind_v" in fields else np.zeros(shape))
    lake = field("lake", bool)
    slope = (field("terrain_slope_m_m") if "terrain_slope_m_m" in fields
             else maximum_descent(grid, elevation))
    hyd = SimpleNamespace(
        elev=elevation, land=land, max_slope=slope,
        is_river=field("is_river", bool) & land, lake=lake,
        salt_pan=np.zeros(shape, dtype=bool), water=lake.copy(),
        drainage_km2=field("drainage_km2"),
        discharge_mean_m3s=field("discharge_mean_m3s"),
        discharge_monthly_m3s=fields.get("flat_discharge_monthly_m3s"),
        discharge_m3yr=field("discharge_mean_m3s") * SECONDS_PER_YEAR,
        discharge_min_m3s=field("discharge_min_m3s"),
        discharge_peak_m3s=field("discharge_peak_m3s"),
        channel_regime_id=field("channel_regime_id", np.int8),
        lake_regime_id=field("lake_regime_id", np.int8),
        channel_downstream=field("channel_receiver", np.int64).reshape(-1),
        groundwater_storage_mm=field("groundwater_storage_mm"),
        tides=None, deltas=[], rivers=[], river_reaches=[])
    surface = SimpleNamespace(
        fertility=field("soil_fertility"), rockiness=field("soil_rockiness"),
        drainage=field("soil_drainage"), soil_depth_m=field("soil_depth_m"))
    # What a town's early market knew of the ground under it, as the flat
    # build reckoned it (world/flat_ground.py ``archive_fields``).
    resources = SimpleNamespace(
        development_potential=field("resource_development_potential"),
        prospectivity=(field("resource_prospectivity")
                       if "resource_prospectivity" in fields else None),
        early_primary_id=(field("flat_resource_early_primary_id", np.int16)
                          if "flat_resource_early_primary_id" in fields
                          else np.full(shape, -1, dtype=np.int16)),
        early_prospectivity=(field("flat_resource_early_prospectivity")
                             if "flat_resource_early_prospectivity" in fields
                             else np.zeros(shape)))
    groundwater = {"depth_to_water_m": field("depth_to_water_m"),
                   "saturated_thickness_m": field("aquifer_thickness_m")}
    # The plates' boundaries in the globe's classes, where the impossible
    # layer looks for volcanic ground (world/fantasy.py).
    tec = (SimpleNamespace(btype=field("boundary_type", np.int8))
           if "boundary_type" in fields else None)
    return SimpleNamespace(clim=clim, hyd=hyd, surface=surface, resources=resources,
                           groundwater=groundwater, tec=tec, land=land, elevation=elevation,
                           biome_id=field("biome_id", np.int16), canopy=field("canopy"),
                           aridity=field("aridity"), farming=field("farming_potential"))


def flat_civilisation(grid, fields: Mapping[str, Any], cfg,
                      log: Optional[Callable[[str], None]] = None,
                      before: Optional[Mapping[str, Any]] = None, *,
                      physiography: Optional[Dict[str, Any]] = None,
                      out_dir: Optional[str] = None) -> SimpleNamespace:
    """The civilisation stages on a flat world, end to end.

    ``grid`` is the world's plane (world/planar_grid.py), ``fields`` its
    fields under the globe archive's names (:data:`REQUIRED_FIELDS`) and
    ``cfg`` its settings. ``before`` is the world as it stood before a
    rebuild (world/flat_publish.py ``before``): its places are held where
    their ground did not change and keep their numbers and names, matched by
    straight distance on the sheet (world/name_continuity.py ``on_sheet``).
    Returns ``civ`` (the hearths, regional centres and towns), ``settle``
    (roads, realms, sea lanes, passes), ``contact``, ``names`` (the name
    forge's record), ``stats`` (what was named), ``sites`` (where each named
    thing stands), ``kept`` (what a rebuild carried, else None) and
    ``summary`` (:func:`summary`).

    ``physiography`` (world/flat_regions.py ``build``) is the world's natural
    regions: they are named last, in place, by the same forge. ``out_dir``
    is the world's folder, for what the author drew and wrote there (the
    realm roster, drawn cities, realms, roads and walls, the region
    renames); without it the peoples are the model's alone.
    """
    from . import flat_author
    from . import name_continuity as continuity
    from .civilization import Civilization
    from .contact import build_contact
    from .generation_policy import story_config
    from .settlement import Settlements
    from .settlement_population import grow_at_crossroads

    def say(text):
        if log is not None:
            log(text)

    missing = missing_fields(fields)
    if missing:
        raise ValueError(f"a flat world's peoples need {', '.join(missing)}")
    if not getattr(grid, "plane", False):
        raise ValueError("flat_civilisation runs on a flat world's plane")
    view = views(grid, fields)
    land, elevation = view.land, view.elevation
    story = story_config(cfg)
    names_before = (before or {}).get("names")
    continuing = continuity.applies(names_before, int(story.seed))
    radius = float(grid.radius_km)
    # What the author drew and wrote: the realm roster, drawn cities and
    # borders, and the staged edits (world/flat_author.py).
    author = flat_author.read(out_dir)
    from .dams import lay_dams, submerged
    works = lay_dams(grid, elevation, land, view.hyd, author.operations, view.clim)
    if works.dams and out_dir:
        submerged(works, out_dir)
    # A ring's strip outside its field is exposed to space (world/ringworld.py
    # ``airless``): nobody settles it, no road crosses it, no realm claims it.
    from .ringworld import airless
    space = airless(grid, cfg)
    with continuity.on_sheet(grid):
        placed = flat_author.anchors(grid, cfg, view, author, say)
        civ = Civilization(
            grid, cfg, elevation, land, view.clim, view.hyd, view.biome_id, view.canopy,
            view.aridity, surface=view.surface, resources=view.resources,
            groundwater=view.groundwater, farming=view.farming,
            flooded=works.mask, barred=space if space.any() else None, anchors=placed.anchors, adopt=placed.adopt,
            previous=continuity.previous_cells(names_before, grid) if continuing else None).run()
        edits = flat_author.shape_places(grid, cfg, civ, author, placed, out_dir, say)
        say(f"  {len(civ.cradles)} cradles, {len(civ.secondary)} secondary centres, "
            f"{len(civ.towns)} towns")
        # A settlement still the same place keeps its number, so what the
        # author keyed by id stays on it.
        order = continuity.keep_places(names_before, civ, grid, radius) if continuing else None
        if order:
            say(f"  settlements kept their numbers: {order['kept']} of {order['of']}")
        civ.contact = build_contact(grid, land, cfg, civ)
        fant = None
        if cfg.fantasy_enabled:
            # The impossible layer, before the roads, so blight can tax travel.
            from .fantasy import Fantasy
            fant = Fantasy(grid, story, elevation, land, view.clim, view.hyd, view.biome_id,
                           view.canopy, view.aridity, civ,
                           np.random.default_rng(int(story.seed) + 4242), tec=view.tec).run()
            say(f"  {len(fant.regions)} places of power")
        settle = Settlements(grid, cfg, elevation, land, view.hyd, view.biome_id, civ,
                             fantasy=fant, surface=view.surface,
                             drawn_realms=author.drawn_realms, zones=None)
        settle.reservoir_mask = works.mask
        if space.any():
            settle.barred_mask = space
        flat_author.configure(settle, author, grid)
        if continuing and settle.realm_id_powers:
            settle.previous_capitals = {
                int(new[1:]) - 1: old for new, old in (order or {}).get("pairs", {}).items()
                if new[:1] == "C" and old[:1] == "C"}
        if continuing:
            settle.previous_seats = (names_before.get("sites") or {}).get("realm_seats") or {}
            settle.previous_seat_rows = continuity.previous_grid_rows(names_before)
            previous_realm = (before or {}).get("realm")
            if previous_realm is not None and np.shape(previous_realm) == land.shape:
                settle.previous_realm = previous_realm
            settle.previous_hearths = continuity.fallen_hearths(
                names_before, (order or {}).get("pairs") or {}, len(civ.cradles))
        settle.run()
        if space.any() and getattr(settle, "realm", None) is not None:
            # No realm rules ground nobody can live on.
            settle.realm = np.where(space, -1, settle.realm).astype(settle.realm.dtype)
            if getattr(settle, "realm_growth_km", None) is not None:
                settle.realm_growth_km = np.where(space, -1.0, settle.realm_growth_km).astype(
                    np.asarray(settle.realm_growth_km).dtype)
        feature_edits = flat_author.finish(grid, land, settle, author, edits, say)
        from .dams import report_author_dams
        feature_edits["settlement"].extend(report_author_dams(works, author.operations))
        grown = grow_at_crossroads(grid, view.hyd, elevation, land, civ, settle,
                                   sites=getattr(civ, "_sites", None))
        realms = np.unique(np.asarray(settle.realm)[land])
        say(f"  {len(settle.roads)} roads, {len(getattr(settle, 'sea_lanes', []) or [])} sea lanes, "
            f"{int((realms >= 0).sum())} realms"
            + (f"; {grown} places grew at their crossroads" if grown else ""))
        named = name_peoples(grid, story, civ, settle, view, fields, fantasy=fant,
                             before=names_before if continuing else None, order=order, log=say,
                             physiography=physiography, out_dir=out_dir, roster=author.roster)
    result = SimpleNamespace(civ=civ, settle=settle, fant=fant, contact=civ.contact, dam_works=works,
                             physiography=physiography, feature_edits=feature_edits,
                             roster=author.roster, author=author,
                             names=named.names,
                             stats=named.stats, sites=named.sites, kept=named.kept,
                             story_seed=int(story.seed), views=view)
    result.summary = summary(grid, result)
    return result


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

def _components(grid, mask, min_area_km2):
    """Four-connected parts of ``mask`` largest first, as
    world/analysis.py ``label_components`` lists them, joining both pairs of
    edges on a torus (world/flat_world.py)."""
    from .analysis import label_components
    from .planar_grid import PlanarGrid
    mask = np.asarray(mask, dtype=bool)
    if grid.wraps:
        from .planar_grid import torus_parts
        return torus_parts(grid, mask, min_area_km2)
    h, w = mask.shape
    padded = np.zeros((h, w + 1), dtype=bool)
    padded[:, :w] = mask
    rows = label_components(PlanarGrid(w + 1, h, grid.cell_km, edge="sea"), padded,
                            min_area_km2=min_area_km2)[1]
    return [row for row in rows if (np.asarray(row["cells"])[:, 1] < w).all()]


def _middle(cells):
    """The cell of a part nearest its mean."""
    cells = np.asarray(cells)
    mean = cells.mean(axis=0)
    pick = cells[int(np.argmin(((cells - mean) ** 2).sum(axis=1)))]
    return int(pick[0]), int(pick[1])


def _frame(grid, row, col) -> Dict[str, float]:
    """A cell's middle in frame degrees, as the gazetteer reads a
    ``centroid`` or a river's ``mouth`` (world/planar_grid.py)."""
    return {"lat": round(float(grid.lat_deg[int(row)]), 4),
            "lon": round(float(grid.lon_deg[int(col)]), 4)}


def _extent_km(grid, cells) -> float:
    """How far a part runs, corner to corner of its cells, km."""
    cells = np.asarray(cells)
    rows = cells[:, 0].max() - cells[:, 0].min() + 1
    cols = cells[:, 1].max() - cells[:, 1].min() + 1
    return round(float(np.hypot(rows, cols)) * grid.cell_km, 1)


def measure(grid, view, fields) -> Dict[str, Any]:
    """What the name forge names on a flat world, in the shape
    ``worldbook.measure_only`` gives a globe's: landmasses, ranges, rivers
    (by their mouths, largest catchment first), lakes, deserts, open sea and
    the waters the coast encloses."""
    from worldbook import (DESERTS_NAMED, LAKES_NAMED, RANGES_NAMED, RIVERS_NAMED,
                           measure_water_bodies)
    from .biomes import BIOME_INDEX
    from .sphere import jump_flood_distance
    land, elevation = view.land, view.elevation
    out: Dict[str, Any] = {"landmasses": [], "mountain_ranges": [], "rivers": [],
                           "deserts": [], "lakes": []}
    spare = out["spare"] = {"mountain_ranges": [], "lakes": [], "deserts": []}
    for part in _components(grid, land, 8.0e3):
        row, col = part["middle"] if grid.wraps else _middle(part["cells"])
        out["landmasses"].append({"area_km2": part["area_km2"],
                                  "lat_range": [part["lat_min"], part["lat_max"]],
                                  "centroid_lat": part["centroid_lat"],
                                  "centroid_lon": part["centroid_lon"], "row": row, "col": col,
                                  "centroid": _frame(grid, row, col)})
    for place, part in enumerate(_components(grid, land & (elevation > 1800.0), 25000.0)):
        rows = out["mountain_ranges"] if place < RANGES_NAMED else spare["mountain_ranges"]
        cells = np.asarray(part["cells"])
        top = cells[int(np.argmax(elevation[cells[:, 0], cells[:, 1]]))]
        row, col = part["middle"] if grid.wraps else _middle(cells)
        rows.append({
            "area_km2": part["area_km2"], "centroid_lat": part["centroid_lat"],
            "centroid_lon": part["centroid_lon"], "row": row, "col": col,
            "centroid": _frame(grid, row, col), "length_km": (round(float(np.linalg.norm(part["span_cells"] + 1)) * grid.cell_km, 1)
                          if grid.wraps else _extent_km(grid, cells)),
            "max_elev_m": float(elevation[top[0], top[1]]),
            "summit": {"row": int(top[0]), "col": int(top[1])}})
    # A river is named at the middle of its trunk: from its mouth (a river
    # cell draining off the land or out of the rivers) up the largest
    # tributary.
    river = view.hyd.is_river.reshape(-1)
    down = view.hyd.channel_downstream
    drainage = view.hyd.drainage_km2.reshape(-1)
    mouths = [int(cell) for cell in np.flatnonzero(river)
              if down[cell] < 0 or not river[down[cell]]]
    mouths.sort(key=lambda cell: -drainage[cell])
    upstream: Dict[int, list] = {}
    for cell in np.flatnonzero(river):
        if down[cell] >= 0 and river[down[cell]]:
            upstream.setdefault(int(down[cell]), []).append(int(cell))
    discharge = np.asarray(view.hyd.discharge_mean_m3s, dtype=float).reshape(-1)
    lake = np.asarray(view.hyd.lake, dtype=bool).reshape(-1)
    flat_land = land.reshape(-1)
    # A river whose last cell touches the sea reaches it, whatever the
    # receiver its outlet cell records.
    sea = ~land & ~view.hyd.lake & np.asarray(getattr(grid, "inside", np.ones_like(land)), dtype=bool)
    by_sea = (sea | grid.roll_x(sea, 1) | grid.roll_x(sea, -1) | grid.roll_y(sea, 1)
              | grid.roll_y(sea, -1)).reshape(-1)
    for rank, mouth in enumerate(mouths[:RIVERS_NAMED], 1):
        trunk = [mouth]
        while trunk[-1] in upstream and len(trunk) < grid.w * grid.h:
            trunk.append(max(upstream[trunk[-1]], key=lambda cell: drainage[cell]))
        row, col = divmod(trunk[len(trunk) // 2], grid.w)
        cells = np.array([divmod(cell, grid.w) for cell in trunk])
        steps = np.abs(np.diff(cells, axis=0))
        if grid.wraps:
            steps = np.minimum(steps, np.array([grid.h, grid.w]) - steps)
        below = int(down[mouth])
        ends = ("lake" if below >= 0 and lake[below]
                else "sea" if by_sea[mouth] or (below >= 0 and not flat_land[below])
                else "closed basin")
        out["rivers"].append({
            "rank": rank, "basin_km2": float(drainage[mouth]), "row": row, "col": col,
            "length_km": round(float(np.hypot(steps[:, 0], steps[:, 1]).sum() + 1.0) * grid.cell_km, 1),
            "discharge_m3s": round(float(discharge[mouth]), 1), "ends_in": ends,
            "mouth": _frame(grid, *divmod(mouth, grid.w)),
            "source": _frame(grid, *divmod(trunk[-1], grid.w))})
    for place, part in enumerate(_components(grid, view.hyd.lake, 6000.0)):
        rows = out["lakes"] if place < LAKES_NAMED else spare["lakes"]
        row, col = part["middle"] if grid.wraps else _middle(part["cells"])
        rows.append({"area_km2": part["area_km2"], "centroid_lat": part["centroid_lat"],
                     "centroid_lon": part["centroid_lon"], "row": row, "col": col,
                     "centroid": _frame(grid, row, col),
                     "lake_id": int(row * grid.w + col)})
    desert = land & np.isin(view.biome_id, [BIOME_INDEX["hot_desert"], BIOME_INDEX["cold_desert"],
                                            BIOME_INDEX["polar_desert"]])
    for place, part in enumerate(_components(grid, desert, 60000.0)):
        rows = out["deserts"] if place < DESERTS_NAMED else spare["deserts"]
        row, col = part["middle"] if grid.wraps else _middle(part["cells"])
        rows.append({"area_km2": part["area_km2"],
                     "centroid_lat": part["centroid_lat"],
                     "centroid_lon": part["centroid_lon"], "row": row, "col": col,
                     "centroid": _frame(grid, row, col)})
    # Open sea: the points furthest from any shore, one per basin.
    inside = np.asarray(getattr(grid, "inside", np.ones_like(land)), dtype=bool)
    d_shore, _ = jump_flood_distance(grid, land)
    work = np.where(~land & inside, d_shore, -1.0)
    out["ocean_sites"] = []
    for _ in range(4):
        index = int(np.argmax(work))
        row, col = divmod(index, grid.w)
        if work[row, col] < 900.0:
            break
        out["ocean_sites"].append({"row": row, "col": col,
                                   "shore_distance_km": float(work[row, col])})
        east, north = grid.offsets_km(grid.x_km[col], grid.y_km[row])
        work = np.where(np.hypot(east, north) < 4200.0, -1.0, work)
    out["water_bodies"] = measure_water_bodies(grid, land, d_shore)
    return out


def name_peoples(grid, story_cfg, civ, settle, view, fields, *, fantasy=None, before=None,
                 order=None, log=None, physiography=None, out_dir=None,
                 roster=None) -> SimpleNamespace:
    """The name forge over a flat world's peoples and features: the world,
    its languages, realms, cities, peoples, the features :func:`measure`
    finds and the high ranges' summits.

    With ``before`` (the names and sites of the world as it stood, when
    they were drawn for this story seed) a feature still within its kind's
    reach keeps its number and every place still the same place keeps its
    generated name (world/name_continuity.py ``keep_features``, ``carry``),
    as a globe's rebuild does; ``order`` is :func:`name_continuity.keep_places`'s
    pairing of the settlements. Returns ``names``, ``stats`` (what was
    measured), ``sites`` and ``kept`` (the carry's record, or None).

    ``physiography`` (world/flat_regions.py) is named last, as a globe's
    natural regions are, so a region merged or split changes no other
    feature's draw. ``roster`` is the realm roster (``nation_brief.json``):
    each realm's chosen tongue names it, as on a globe.
    """
    from . import name_continuity as continuity
    from .names import NameForge

    def say(text):
        if log is not None:
            log(text)

    radius = float(grid.radius_km)
    stats = measure(grid, view, fields)
    # The realm roster's tongues and the languages the author chose for
    # nations (lore_overrides ``realm_tongues``, world/realm_tongues.py),
    # as a globe's forge reads them: a realm's name, people and places are
    # named in its tongue.
    from .lore_override import get_lore_overrides
    tongues = (get_lore_overrides(out_dir).get("realm_tongues") or {}) if out_dir else {}
    forge = NameForge(grid, story_cfg, civ, int(story_cfg.seed), nation_brief=roster,
                      realm_tongues=tongues)
    features = continuity.keep_features(before, stats, grid, radius) if before else None
    named = forge.name_world(stats, view.hyd, fantasy=fantasy, settle=settle)
    if getattr(settle, "capital_moves", None):
        named["capital_moves"] = dict(settle.capital_moves)
    if features and features["order"]:
        named["feature_order"] = features["order"]
    sites = continuity.current_sites(grid, stats, civ, named, fantasy, settle)
    kept = None
    if before:
        reserve, redraw = continuity.forge_hands(forge)
        kept = continuity.carry(
            before, named, sites, radius_km=radius,
            settlement_reach=continuity.settlement_reach_km(grid, radius, before),
            settlement_pairs=(order or {}).get("pairs") or {},
            feature_pairs=features["pairs"], redraw=redraw, reserve=reserve,
            spoken=continuity.carried_tongues(before, forge),
            retongued=continuity.retongued(before, forge),
            seat_moves=vars(settle).get("seat_successors"))
        held, total = sum(kept["carried"].values()), sum(kept["of"].values())
        say(f"  names kept where their places stayed: {held} of {total}")
        range_pairs = kept["pairs"].get("ranges") or {}
        old_peaks = (before.get("names") or {}).get("peaks") or {}
        reserve(old_peaks[old_id] for old_id in continuity.summit_pairs(range_pairs).values()
                if isinstance(old_peaks.get(old_id), str))
    named.update(forge.name_peaks(stats, named.get("ranges") or {}))
    if before and named.get("peaks"):
        continuity.carry_peaks(before, named, kept["pairs"].get("ranges") or {},
                               spoken=continuity.carried_tongues(before, forge),
                               retongued=continuity.retongued(before, forge))
    if physiography:
        from . import flat_regions
        count = flat_regions.name(forge, grid, physiography, named, out_dir=out_dir, before=before)
        say(f"  {count} natural regions named")
    return SimpleNamespace(names=named, stats=stats, sites=sites, kept=kept)


# ---------------------------------------------------------------------------
# What a reader keeps
# ---------------------------------------------------------------------------

def _place(grid, rec, tier, name):
    row, col = int(rec["row"]), int(rec["col"])
    return {
        "name": name, "tier": tier, "row": row, "col": col,
        "x_km": round(float(grid.x_km[col]), 1), "y_km": round(float(grid.y_km[row]), 1),
        "lat": rec.get("lat"), "lon": rec.get("lon"),
        "population": rec.get("population"), "kind": rec.get("kind"),
        "coast_distance_km": rec.get("coast_distance_km"),
    }


def summary(grid, result) -> Dict[str, Any]:
    """The peoples in brief: the places by tier (with their names and sheet
    km), and how many roads, sea lanes, realms and named features there are."""
    civ, settle, names = result.civ, result.settle, result.names or {}
    cities = names.get("cities") or {}
    from .nations import settlement_roles
    roles = settlement_roles(names)
    places = []
    for prefix, tier, rows in (("C", "capital", civ.cradles),
                               ("S", "regional centre", civ.secondary),
                               ("T", "town", getattr(civ, "towns", []) or [])):
        for index, rec in enumerate(rows, 1):
            name = cities.get(f"{prefix}{index}")
            role = tier
            key = f"{prefix if prefix == 'C' else prefix.lower()}{index}"
            if key in roles:
                role = roles[key].lower()
                name = cities.get(key) or name
            places.append(_place(grid, rec, role, name))
    realm = np.asarray(getattr(settle, "realm", np.full(grid.inside.shape, -1)))
    realms = [int(value) for value in np.unique(realm) if value >= 0]
    named = {bucket: len(names.get(bucket) or {})
             for bucket in ("realms", "rivers", "lakes", "ranges", "deserts", "oceans",
                            "continents", "languages")}
    return {
        "world_name": names.get("world"),
        "places": places,
        "counts": {
            "capitals": sum(p["tier"] == "capital" for p in places),
            "regional_centres": sum(p["tier"] == "regional centre" for p in places),
            "towns": sum(p["tier"] == "town" for p in places),
            "roads": len(getattr(settle, "roads", []) or []),
            "sea_lanes": len(getattr(settle, "sea_lanes", []) or []),
            "realms": len(realms),
            "realm_land_share": round(float((realm[result.views.land] >= 0).mean()), 4)
            if result.views.land.any() else 0.0,
        },
        "named": named,
    }

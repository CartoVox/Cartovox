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
not called: a flat build is its own (world/flat_world.py ``build``). The
hook that build needs is one call after its ground, documented in the
design note, section 10. Not here yet: the impossible layer (fantasy),
author-drawn realms, cities and roads, a rebuild's held places and name
continuity, the lore and the Compendium (P5b).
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
    out = {}
    for name, months in SEASON_MONTHS.items():
        rain = precip_monthly[list(months)].mean(axis=0) * 12.0
        out[name] = {"temperature": temp_monthly[list(months)].mean(axis=0),
                     "precip_mm": rain, "precip_raw": rain}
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
        seasons=frames, season_weights=np.full(len(frames), 1.0 / len(frames)))
    lake = field("lake", bool)
    slope = (field("terrain_slope_m_m") if "terrain_slope_m_m" in fields
             else maximum_descent(grid, elevation))
    hyd = SimpleNamespace(
        elev=elevation, land=land, max_slope=slope,
        is_river=field("is_river", bool) & land, lake=lake,
        salt_pan=np.zeros(shape, dtype=bool), water=lake.copy(),
        drainage_km2=field("drainage_km2"),
        discharge_mean_m3s=field("discharge_mean_m3s"),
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
    return SimpleNamespace(clim=clim, hyd=hyd, surface=surface, resources=resources,
                           groundwater=groundwater, land=land, elevation=elevation,
                           biome_id=field("biome_id", np.int16), canopy=field("canopy"),
                           aridity=field("aridity"), farming=field("farming_potential"))


def flat_civilisation(grid, fields: Mapping[str, Any], cfg,
                      log: Optional[Callable[[str], None]] = None) -> SimpleNamespace:
    """The civilisation stages on a flat world, end to end.

    ``grid`` is the world's plane (world/planar_grid.py), ``fields`` its
    fields under the globe archive's names (:data:`REQUIRED_FIELDS`) and
    ``cfg`` its settings. Returns ``civ`` (the hearths, regional centres and
    towns), ``settle`` (roads, realms, sea lanes, passes), ``contact``,
    ``names`` (the name forge's record), ``stats`` (what was named) and
    ``summary`` (:func:`summary`).
    """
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
    civ = Civilization(
        grid, cfg, elevation, land, view.clim, view.hyd, view.biome_id, view.canopy,
        view.aridity, surface=view.surface, resources=view.resources,
        groundwater=view.groundwater, farming=view.farming).run()
    say(f"  {len(civ.cradles)} cradles, {len(civ.secondary)} secondary centres, "
        f"{len(civ.towns)} towns")
    civ.contact = build_contact(grid, land, cfg, civ)
    settle = Settlements(grid, cfg, elevation, land, view.hyd, view.biome_id, civ,
                         fantasy=None, surface=view.surface, drawn_realms=[], zones=None)
    settle.run()
    grown = grow_at_crossroads(grid, view.hyd, elevation, land, civ, settle,
                               sites=getattr(civ, "_sites", None))
    realms = np.unique(np.asarray(settle.realm)[land])
    say(f"  {len(settle.roads)} roads, {len(getattr(settle, 'sea_lanes', []) or [])} sea lanes, "
        f"{int((realms >= 0).sum())} realms"
        + (f"; {grown} places grew at their crossroads" if grown else ""))
    story = story_config(cfg)
    names, stats = name_peoples(grid, story, civ, settle, view, fields)
    result = SimpleNamespace(civ=civ, settle=settle, contact=civ.contact, names=names,
                             stats=stats, views=view)
    result.summary = summary(grid, result)
    return result


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

def _components(grid, mask, min_area_km2):
    """Four-connected parts of ``mask`` largest first, as
    world/analysis.py ``label_components`` lists them, with the east and
    west edges joined only on a torus (world/flat_world.py)."""
    from .analysis import label_components
    from .planar_grid import PlanarGrid
    mask = np.asarray(mask, dtype=bool)
    if grid.wraps:
        return label_components(grid, mask, min_area_km2=min_area_km2)[1]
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


def measure(grid, view, fields) -> Dict[str, Any]:
    """What the name forge names on a flat world, in the shape
    ``worldbook.measure_only`` gives a globe's: landmasses, ranges, rivers
    (by their mouths, largest catchment first), lakes, deserts, open sea and
    the waters the coast encloses."""
    from worldbook import RIVERS_NAMED, measure_water_bodies
    from .biomes import BIOME_INDEX
    from .sphere import jump_flood_distance
    land, elevation = view.land, view.elevation
    out: Dict[str, Any] = {"landmasses": [], "mountain_ranges": [], "rivers": [],
                           "deserts": [], "lakes": []}
    for part in _components(grid, land, 8.0e3):
        row, col = _middle(part["cells"])
        out["landmasses"].append({"area_km2": part["area_km2"],
                                  "lat_range": [part["lat_min"], part["lat_max"]],
                                  "centroid_lat": part["centroid_lat"],
                                  "centroid_lon": part["centroid_lon"], "row": row, "col": col})
    for part in _components(grid, land & (elevation > 1800.0), 25000.0)[:40]:
        cells = np.asarray(part["cells"])
        top = cells[int(np.argmax(elevation[cells[:, 0], cells[:, 1]]))]
        row, col = _middle(cells)
        out["mountain_ranges"].append({
            "area_km2": part["area_km2"], "centroid_lat": part["centroid_lat"],
            "centroid_lon": part["centroid_lon"], "row": row, "col": col,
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
    for mouth in mouths[:RIVERS_NAMED]:
        trunk = [mouth]
        while trunk[-1] in upstream and len(trunk) < grid.w * grid.h:
            trunk.append(max(upstream[trunk[-1]], key=lambda cell: drainage[cell]))
        row, col = divmod(trunk[len(trunk) // 2], grid.w)
        out["rivers"].append({"basin_km2": float(drainage[mouth]), "row": row, "col": col})
    for part in _components(grid, view.hyd.lake, 6000.0)[:40]:
        row, col = _middle(part["cells"])
        out["lakes"].append({"area_km2": part["area_km2"], "centroid_lat": part["centroid_lat"],
                             "centroid_lon": part["centroid_lon"], "row": row, "col": col,
                             "lake_id": int(row * grid.w + col)})
    desert = land & np.isin(view.biome_id, [BIOME_INDEX["hot_desert"], BIOME_INDEX["cold_desert"],
                                            BIOME_INDEX["polar_desert"]])
    for part in _components(grid, desert, 60000.0)[:20]:
        row, col = _middle(part["cells"])
        out["deserts"].append({"area_km2": part["area_km2"],
                               "centroid_lat": part["centroid_lat"],
                               "centroid_lon": part["centroid_lon"], "row": row, "col": col})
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


def name_peoples(grid, story_cfg, civ, settle, view, fields):
    """The name forge over a flat world's peoples and features: the world,
    its languages, realms, cities, peoples and the features
    :func:`measure` finds. Returns (names, stats)."""
    from .names import NameForge
    stats = measure(grid, view, fields)
    forge = NameForge(grid, story_cfg, civ, int(story_cfg.seed))
    named = forge.name_world(stats, view.hyd, fantasy=None, settle=settle)
    return named, stats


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
    places = []
    for prefix, tier, rows in (("C", "capital", civ.cradles),
                               ("S", "regional centre", civ.secondary),
                               ("T", "town", getattr(civ, "towns", []) or [])):
        for index, rec in enumerate(rows, 1):
            places.append(_place(grid, rec, tier, cities.get(f"{prefix}{index}")))
    realm = np.asarray(getattr(settle, "realm", np.full(grid.inside.shape, -1)))
    realms = [int(value) for value in np.unique(realm) if value >= 0]
    named = {bucket: len(names.get(bucket) or {})
             for bucket in ("realms", "rivers", "lakes", "ranges", "deserts", "oceans",
                            "continents", "languages")}
    return {
        "world_name": names.get("world"),
        "places": places,
        "counts": {
            "capitals": len(civ.cradles), "regional_centres": len(civ.secondary),
            "towns": len(getattr(civ, "towns", []) or []),
            "roads": len(getattr(settle, "roads", []) or []),
            "sea_lanes": len(getattr(settle, "sea_lanes", []) or []),
            "realms": len(realms),
            "realm_land_share": round(float((realm[result.views.land] >= 0).mean()), 4)
            if result.views.land.any() else 0.0,
        },
        "named": named,
    }

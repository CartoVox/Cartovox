"""Saved-world environmental views requested by atlas testers.

Bathymetry, ages and insolation read physical fields/configuration. Seafloor
and dryland classes are explicitly interpreted at simulation-cell scale.
No view changes terrain, hydrology, species populations or canonical data.
"""
from __future__ import annotations

import json
import os

import numpy as np

from .dune_fields import DUNE_TYPES

BASE = ("elevation", "land")
ORBIT_FIELDS = {
    "orbital_obliquity_deg": "obliquity_deg",
    "orbital_eccentricity": "eccentricity",
    "orbital_precession_deg": "precession_deg",
    "orbital_distance_au": "semi_major_axis_au",
}


def _variant(key, label, field, unit, lo, hi, cmap, **mask):
    ramps = {
        "Blues": ("#f7fbff", "#6baed6", "#08306b"),
        "viridis": ("#440154", "#21918c", "#fde725"),
        "magma": ("#000004", "#b73779", "#fcfdbf"),
        "cividis": ("#00224e", "#7d7c78", "#fee838"),
        "inferno": ("#000004", "#bc3754", "#fcffa4"),
        "YlGnBu": ("#ffffd9", "#41b6c4", "#081d58"),
        "coolwarm": ("#3b4cc0", "#dddcdc", "#b40426"),
    }
    return dict(key=key, label=label, field=field, unit=unit,
                scalar=dict(vmin=lo, vmax=hi, cmap=cmap, **mask),
                gradient=ramps[cmap])


def _view(key, title, group, fields, description, evidence, limitation,
          variants=(), categories=(), required_files=(), tasks=None):
    primary = variants[0]["field"] if variants else key + "_class"
    spec = dict(output=f"__scaled_{key}.png", renderer="dynamic",
                required_fields=BASE + tuple(fields), primary_field=primary,
                dynamic_filter=True, computed="environment", recipe_version=2)
    if variants:
        spec.update(dynamic_mode="variants", variants=variants)
    if required_files:
        spec.update(required_files=required_files, cache_dependencies=required_files)
    row = dict(id=key, title=title, group=group, description=description,
               filename=f"__dynamic_{key}.png", inspectable=True,
               evidence=evidence, limitation=limitation, spec=spec,
               categories=categories)
    # The map library's question shortlist (world/map_catalog.py MAP_TASKS).
    if tasks:
        row["tasks"] = dict(tasks)
    return row


SEAFLOOR_CLASSES = (
    ("shelf", "Shallow shelf (≤ 200 m)", "#80c7bf"),
    ("slope", "Slope / intermediate-depth floor", "#4799b6"),
    ("rise", "Continental rise candidate", "#54759d"),
    ("abyssal", "Abyssal floor", "#293d6a"),
    ("ridge", "Oceanic ridge", "#cb8e65"),
    ("trench", "Hadal trench", "#201e40"),
    ("canyon", "Submarine canyon candidate", "#c99fd6"),
    ("fan", "Abyssal fan candidate", "#e3dc8c"),
)
DRYLAND_CLASSES = (
    ("dune", "Sand dune habitat potential", "#e7c878"),
    ("dry_lake", "Dry lake / salt pan", "#d9d4c9"),
    ("sabkha", "Coastal sabkha candidate", "#b4b2a0"),
    ("canyon", "Incised river corridor", "#915b40"),
    ("mesa", "Mesa candidate", "#c39463"),
    ("rift", "Rift valley candidate", "#987da6"),
)
DUNE_CLASSES = tuple((key, label, "#%02x%02x%02x" % colour)
                     for key, label, colour in DUNE_TYPES[1:])
VIEWS = (
    _view("bathymetry", "Ocean depth", "water_air", (),
          "Seabed depth below sea level, with continents left blank.", "deterministic_derivative",
          "Saved elevation below sea level; lakes and continental relief are excluded.",
          # The deep end is the world's own: 0 to 11,000 m left an ocean
          # 4-5 km deep in the pale first third of the ramp.
          (_variant("depth", "Seabed depth", "ocean_depth_m", "m below sea level", 0, None, "Blues", mask_land=True),),
          tasks={"terrain_water": "How deep the seas are"}),
    _view("seafloor", "Seafloor landforms", "water_air", ("continental_crust", "boundary_type"),
          "Shelf, slope, rise, abyssal floor, ridges, trenches and interpreted submarine canyons and fans.", "heuristic",
          "Shelf ≤ 200 m, intermediate floor 200–3000 m, abyssal floor ≥ 3000 m; margin relief and plate "
          "seams refine these grid-scale classes. Rise, canyon and fan candidates do not simulate sediment "
          "transport.",
          categories=SEAFLOOR_CLASSES),
    _view("ocean_crust_age", "Ocean crust ages", "terrain", ("geologic_crust_age_myr", "continental_crust"),
          "Saved deep-time ages of oceanic crust; continental crust is excluded even where submerged.", "simulated_field",
          "Requires saved deep-time crust ages. Submerged continental shelves are blank; ages are not inferred from depth.",
          (_variant("age", "Oceanic crust age", "ocean_age_myr", "million years", 0, 220, "viridis", mask_land=True),)),
    _view("rugosity", "Terrain & seabed roughness", "terrain", (),
          "Local elevation variation and slope across saved simulation cells.", "deterministic_derivative",
          "Grid-scale relief and slope, not measured surface-area rugosity or rock microtexture. Bedrock "
          "types remain in Geological survey.",
          (_variant("relief", "Local relief", "local_relief_m", "m across 3 × 3 cells", 0, 3000, "magma"),
           _variant("slope", "Surface slope", "surface_slope", "m / m", 0, .15, "cividis"))),
    _view("annual_insolation", "Annual sunlight", "climate", (),
          "Orbit-weighted annual sunlight at the top of the atmosphere, in W/m².", "deterministic_derivative",
          "Orbit-mean top-of-atmosphere flux: daily mean on rotating worlds, stationary stellar forcing on permanent day/night worlds. Clouds, terrain shadows and surface absorption are excluded.",
          # Over the world's own range: a fixed 0-600 W/m² drew an Earth-like
          # world's 170-420 as one even orange.
          (_variant("flux", "Mean annual solar flux", "annual_insolation_wm2", "W/m²", None, None, "inferno"),),
          required_files=("world_config.json",)),
    _view("doldrums", "Doldrums potential", "water_air", ("wind_u", "wind_v"),
          "Weak annual winds in the tropical belt; seasonal ITCZ position is available in Weather year.", "proxy",
          "Weak annual-mean tropical winds may conceal strong opposing seasonal winds. This is not a forecast of calm sailing weather.",
          (_variant("calms", "Tropical calm potential", "tropical_calms", "relative index", 0, 1, "YlGnBu", mask_land=True),)),
    _view("dryland_landforms", "Drylands, canyons & mesas", "terrain",
          ("aridity", "salt_pan", "is_river", "boundary_type"),
          "Dune habitat potential, dry salt pans, coastal sabkha candidates, incised rivers, mesas and rift valleys.", "heuristic",
          "Dune candidates require desert aridity (< 0.5), excluding steppe. Interprets saved relief; sand "
          "supply, individual mesas, canyon walls and historical lake levels are not simulated. Viewing "
          "this map does not sculpt terrain.",
          categories=DRYLAND_CLASSES),
    _view("dune_fields", "Sand seas & dunes", "terrain", ("dune_type_id", "dune_drift_deg"),
          "Sand seas by dune type, with strokes along the dune crests, and coastal dune belts "
          "along the shore.", "heuristic",
          "Read from the solved seasons' winds as their weather wanders (Fryberger drift potential "
          "and the modes of the sand rose), a sand supply carried downwind from dry river beds, "
          "playas, dry coasts and sandstone, and Lancaster's mobility index. Strokes mark the crest "
          "trend; star dunes have none. A cell shows its dominant dune pattern; a coastal dune belt "
          "is a few kilometres wide, so it is drawn along the shore. Sand thickness and dune "
          "heights (inspect a cell) are estimates; single dunes and their migration are not "
          "simulated.",
          categories=DUNE_CLASSES),
    _view("endorheic_basins", "Endorheic drainage basins", "water_air", ("drainage_basin_id",),
          "Whole catchments draining inland, distinguished from catchments with an ocean terminus.", "deterministic_derivative",
          "Reads saved Hydrology V2 termini. Unclassified catchments remain unknown rather than being inferred from aridity.",
          categories=(("ocean", "Ocean outlet", "#518bad"),
                      ("closed", "Closed inland terminus", "#c99a59"),
                      ("unknown", "Unclassified terminus", "#b2aaa0")),
          required_files=("hydrology_graph.json",)),
    _view("isotherms", "Temperature & isotherms", "climate", ("temp_annual",),
          "Mean annual temperature with contours at 10 °C intervals.", "deterministic_derivative",
          "Contours interpolate annual cell temperatures; they do not resolve local daily extremes.",
          (_variant("temperature", "Annual temperature", "isotherm_temperature_c", "°C", -50, 50, "coolwarm"),)),
    _view("mantle_activity", "Mantle activity indicators", "terrain",
          ("boundary_type", "boundary_intensity", "resource_geothermal"),
          "Saved plume roots and geothermal indicators alongside upwelling and subduction seams.", "proxy",
          "Surface indicators and prescribed plume locations, not a mantle temperature, depth section or convection simulation.",
          # Faded in from nothing, so cells without a sign keep the ground
          # and coasts instead of a black globe.
          (_variant("heat", "Geothermal / plume indicators", "mantle_heat_indicator", "relative index", 0, 1, "inferno",
                    blend_start=0.02, blend_full=0.2),
           _variant("seams", "Upwelling (+) / subduction (−) seams", "mantle_seam_indicator", "signed relative index", -1, 1, "coolwarm")),
          required_files=("world_summary.json",)),
    _view("ocean_biodiversity", "Oceanic biodiversity potential", "life_society",
          ("temp_annual", "temp_warmest", "temp_coldest", "precip_annual", "canopy",
           "soil_fertility", "soil_drainage", "is_river", "lake", "drainage_km2", "biome_id", "ice_fraction"),
          "Overlap of suitable feeding habitats in the app's marine species catalogue.", "heuristic",
          "Counts catalogue habitat envelopes at suitability ≥ 0.5; broad duplicate mollusk and cephalopod "
          "groups are excluded. Not observed species richness or abundance.",
          (_variant(
              "overlap",
              "Suitable marine habitat envelopes",
              "ocean_habitat_overlap",
              "catalogue envelopes",
              0,
              None,
              "YlGnBu",
              mask_land=True,
          ),)),
)
SCENARIO_FIELDS = ("temp_annual", "aridity", "soil_fertility")
SCENARIO_NOTE = (
    "Choose a starting settlement (including one you place in Sculptor). "
    "A terrain-weighted land-only planning scenario on today's geography, not "
    "dated history or simulated population. Yellow arrows point away from the "
    "white origin towards reachable named settlements. Mixed coast cells may "
    "close passages on the bounded 240 × 120 routing graph."
)
VIEWS += (
    _view("annual_evaporation", "Annual evaporation", "climate",
          ("evaporation_annual_mm", "ocean_evaporation_mm", "land_evapotranspiration_mm"),
          "Annual ocean moisture uptake and land recycling recorded by the climate solver.", "simulated_field",
          "Saved annual moisture-source diagnostics, using the rainfall calibration. Land recycling is an "
          "evapotranspiration proxy; values are mm/year equivalent, not measured actual or potential ET. "
          "Older worlds need a climate rebuild.",
          (_variant(
              "total",
              "Ocean evaporation + land recycling",
              "annual_evaporation_equivalent",
              "mm/year equivalent",
              0,
              3000,
              "YlGnBu",
          ),
           _variant("ocean", "Ocean moisture uptake", "annual_ocean_evaporation", "mm/year equivalent", 0, 3000, "YlGnBu", mask_land=True),
           _variant("land", "Land recycling source", "annual_land_recycling", "mm/year equivalent", 0, 3000, "YlGnBu", mask_ocean=True))),
    _view("bioluminescence", "Oceanic bioluminescence potential", "water_air", ("temp_annual", "ice_fraction"),
          "Surface plankton environment and available mesopelagic water-column habitat.", "heuristic",
          "Broad bioluminescent plankton environment (temperature, ice and coastal access) and the "
          "available 200–1000 m water column. No organism census, bloom, night-time brightness, salinity "
          "or agitation is simulated.",
          (_variant("surface", "Surface plankton environment", "biolum_surface", "relative habitat index", 0, 1, "Blues", mask_land=True),
           _variant(
              "deep",
              "Mesopelagic water-column habitat",
              "biolum_deep",
              "available fraction of 200–1000 m layer",
              0,
              1,
              "Blues",
              mask_land=True,
          ))),
    _view("biogeographic_regions", "Biogeographic realms", "life_society",
          ("bio_realm",),
          "Realms of wild life, parted by deep sea, high mountains, desert and narrow necks of land.",
          "heuristic",
          "Realms are drawn from land joined at low sea level (shelves under 130 m), barriers on land and "
          "the width of the sea, and on a Deep Time world from when their crust last lay together. "
          "Isolation and endemism are estimates at the scale of continents, not a census of animals.",
          required_files=("biogeographic_realms.json",)),
    _view("human_migration", "Human migration scenario", "life_society", SCENARIO_FIELDS,
          "How far people walking out from a chosen settlement would reach, weighted by the ground they cross.", "scenario",
          SCENARIO_NOTE,
          (_variant(
              "reach",
              "Land dispersal cost",
              "human_migration_index",
              "terrain-weighted km (not years)",
              0,
              15000,
              "viridis",
              mask_ocean=True,
          ),),
          required_files=("world_summary.json", "world_config.json"),
          tasks={"story": "How people could have spread from a chosen origin"}),
    _view("stone_age", "Stone Age settlement scenario", "life_society", SCENARIO_FIELDS,
          "Land reach and agricultural environment from a selected starting settlement.", "scenario",
          "Assumes an agrarian Stone Age scenario, using soil fertility, aridity, thermal comfort and "
          "terrain reach from your origin. It does not represent every Stone Age society, invent dated "
          "settlements or establish technology history.",
          (_variant(
              "potential",
              "Agrarian settlement potential",
              "stone_age_index",
              "relative scenario index",
              0,
              1,
              "YlGnBu",
              mask_ocean=True,
          ),),
          required_files=("world_summary.json", "world_config.json")),
    _view("bronze_age", "Bronze Age metallurgy scenario", "life_society", SCENARIO_FIELDS,
          "Agrarian settlement reach with access to both copper and tin prospects.", "scenario",
          "Assumes tin-bronze working is known. Soil, climate and origin reach are limited by terrain "
          "access to both modelled copper and tin prospects. It counts every prospect, worked or not: this "
          "is potential, while the markets make bronze only where worked copper and tin lie within 1,500 "
          "road-km of each other by recorded route, so the two can disagree. No tin access means zero "
          "bronze opportunity. Trade imports, arsenical bronze, dates and actual technology adoption are "
          "unresolved.",
          (_variant(
              "potential",
              "Tin-bronze settlement opportunity",
              "bronze_age_index",
              "relative scenario index",
              0,
              1,
              "YlGnBu",
              mask_ocean=True,
          ),),
          required_files=("world_summary.json", "world_config.json")),
    _view("iron_age", "Iron Age metallurgy scenario", "life_society", SCENARIO_FIELDS,
          "Agrarian settlement reach constrained by access to iron prospects.", "scenario",
          "Assumes iron working is known. Soil, climate and origin reach are limited by terrain access to "
          "modelled iron prospects, worked or not: this is potential, not the worked deposits the markets "
          "count. Furnace technology, fuel logistics, imports, dates and actual adoption are unresolved.",
          (_variant(
              "potential",
              "Iron-working settlement opportunity",
              "iron_age_index",
              "relative scenario index",
              0,
              1,
              "YlGnBu",
              mask_ocean=True,
          ),),
          required_files=("world_summary.json", "world_config.json")),
    _view("spheres_of_influence", "Spheres of influence potential", "life_society", SCENARIO_FIELDS + ("realm",),
          "Select a realm and explore its terrain-constrained reach beyond its borders.", "scenario",
          "A realm's saved territory seeds a land-only influence index, decaying over 1500 "
          "terrain-weighted km. It can extend beyond borders without changing ownership. Power, alliances, "
          "naval reach, rival competition and political events are not simulated. Mixed coast cells may "
          "close passages on the 240 × 120 graph.",
          (_variant(
              "reach",
              "Selected realm's land influence",
              "spheres_of_influence_index",
              "relative scenario index",
              0,
              1,
              "YlGnBu",
              mask_ocean=True,
          ),),
          required_files=("world_summary.json", "world_config.json"),
          tasks={"peoples": "How far a realm could reach beyond its borders"}),
    _view("bird_migration", "Bird migration candidates", "life_society", ("temp_annual", "canopy"),
          "Candidate wooded-habitat flyways between warm winter and cooler breeding areas.", "heuristic",
          "A migratory woodland-bird analogue: warm and cool wooded endpoints, with penalties for ocean "
          "flight and mountains. At most one route per hemisphere, only where both endpoints exist. Spring "
          "arrows go north, autumn south; southern seasons are reversed. These are candidate flyways, not "
          "tracked birds or stopover/weather forecasts; graph ≤ 240 × 120.",
          # Woodland habitat is a land reading; the open sea keeps its own
          # colour rather than the ramp's palest step.
          (_variant("habitat", "Woodland migration habitat", "bird_migration_index", "relative habitat index", 0, 1, "YlGnBu",
                    mask_ocean=True),)),
    _view("whale_migration", "Whale migration candidates", "life_society", ("temp_annual", "ice_fraction"),
          "Ocean-constrained routes between warm breeding and cool feeding habitat analogues.", "heuristic",
          "A humpback-like analogue: warm low-latitude breeding and cool higher-latitude feeding water, "
          "with land and sea-ice barriers. At most one reachable route per hemisphere. Spring goes north, "
          "autumn south; southern seasons are reversed. Prey, learned routes and actual animals are "
          "unknown; graph ≤ 240 × 120 conservatively closes mixed coast cells.",
          (_variant(
              "habitat",
              "Breeding / feeding environment",
              "whale_migration_index",
              "relative habitat index",
              0,
              1,
              "YlGnBu",
              mask_land=True,
          ),)),
)
VIEWS += (
    _view('waterways', 'Waterways — clean map', 'water_air', ('is_river','lake'),
          'Light gray land with rivers, lakes and ocean; no settlement names.', 'simulated_field',
          'Saved cell waterways; small channels below simulation resolution are absent.',
          categories=(('land','Land','#e5e7e8'),('river','Rivers','#1365b4'),('lake','Lakes','#3482c0'),('sea','Ocean','#6ca5ca'))),
    _view('settlement_distribution', 'Settlement distribution — no labels', 'life_society', (),
          'A clean distribution of saved settlements without place names.', 'deterministic_derivative',
          'Log-scaled settlement counts per cell with a small visual smoothing stencil. This is settlement concentration, not people per square kilometre.',
          (_variant('density','Settlement concentration','settlement_concentration','relative index',0,1,'inferno',mask_ocean=True),),
          required_files=('world_summary.json',)),
)
BY_ID = {row["id"]: row for row in VIEWS}
#: The views ``calculate`` can read on a continent's or a region's frame.
PLANE_VIEWS = frozenset(("settlement_distribution", "dryland_landforms"))
SCALED_VIEWS = {key: row["spec"] for key, row in BY_ID.items()}
SCALED_VIEWS["annual_insolation"]["optional_fields"] = tuple(ORBIT_FIELDS) + (
    "illumination_fixed", "illumination_model_version", "substellar_lat_deg", "substellar_lon_deg")
SCALED_VIEWS["annual_insolation"]["recipe_version"] = 4
SCALED_VIEWS["ocean_biodiversity"]["recipe_version"] = 4
# Redrawn: the depth ramp ends at the world's own deepest sea, mantle heat
# fades in from the ground, bird habitat leaves the sea alone.
for _key in ("bathymetry", "mantle_activity", "bird_migration"):
    SCALED_VIEWS[_key]["recipe_version"] = 3
# Recoloured so no two classes fall together for red-green colour-blind
# readers (tests/test_map_colour_vision.py).
for _key in ("seafloor", "biogeographic_regions", "dune_fields"):
    SCALED_VIEWS[_key]["recipe_version"] = 3
# Read relative to the best ground the origin reaches (atlas_scenarios.calculate).
for _key in ("stone_age", "bronze_age", "iron_age"):
    SCALED_VIEWS[_key]["recipe_version"] = 3
SCALED_VIEWS["ocean_biodiversity"]["optional_fields"] = ("sst_anomaly", "current_v", "discharge_mean_m3s")
from .deposits import FIELDS as DEPOSIT_FIELDS, FINGERPRINT_FILES as DEPOSIT_FILES
for metallurgy_view in ("bronze_age", "iron_age"):
    SCALED_VIEWS[metallurgy_view]["optional_fields"] = tuple(
        name for name in DEPOSIT_FIELDS
        if name not in SCALED_VIEWS[metallurgy_view]["required_fields"])
    SCALED_VIEWS[metallurgy_view]["cache_dependencies"] = DEPOSIT_FILES + ("overrides.json",)
CATALOG_VIEWS = tuple({k: v for k, v in row.items()
                       if k not in {"spec", "categories", "evidence", "limitation"}}
                      for row in VIEWS)


#: One colour per realm, in the realm table's order (largest first).
REALM_COLOURS = ("#6f9b5f", "#c58b4c", "#5f8fb0", "#b5677d", "#d7a6d9", "#c9b45a",
                 "#4f9e95", "#7a4b2e", "#7f9a3d", "#5d6fa3", "#c47a9e", "#8a8a5c")


def realm_categories(world_dir):
    """The realm table as map classes: value = realm id + 1."""
    from .biogeography import read_table
    table = read_table(world_dir) or {}
    return [dict(key=f"realm_{row['id'] + 1}", label=str(row.get("name") or f"Realm {row['id'] + 1}"),
                 value=int(row["id"]) + 1, color=REALM_COLOURS[int(row["id"]) % len(REALM_COLOURS)],
                 default=True)
            for row in table.get("realms") or []]


def categories(view_id, fields=None, world_dir=None):
    if view_id == "biogeographic_regions":
        return realm_categories(world_dir)
    return [dict(key=key, label=label, color=color, value=i, default=True)
            for i, (key, label, color) in enumerate(BY_ID[view_id]["categories"], 1)]


def neighbours(field):
    """Wrap longitude; clamp latitude instead of joining opposite poles."""
    a = np.asarray(field)
    padded = np.pad(a, ((1, 1), (0, 0)), mode="edge")
    return [np.roll(padded[1 + dr:1 + dr + a.shape[0]], dc, axis=1)
            for dr in (-1, 0, 1) for dc in (-1, 0, 1)]


def relief_and_slope(elevation, radius_km):
    elevation = np.asarray(elevation, dtype=float)
    local = neighbours(elevation)
    relief = np.maximum.reduce(local) - np.minimum.reduce(local)
    lat = np.deg2rad(90 - (np.arange(elevation.shape[0]) + .5) * 180 / elevation.shape[0])
    dy = np.pi * radius_km * 1000 / elevation.shape[0]
    dx = 2 * np.pi * radius_km * 1000 / elevation.shape[1] * np.maximum(np.cos(lat), .01)[:, None]
    north = np.vstack((elevation[:1], elevation[:-1]))
    south = np.vstack((elevation[1:], elevation[-1:]))
    slope = np.hypot((np.roll(elevation, -1, 1) - np.roll(elevation, 1, 1)) / (2 * dx),
                     (south - north) / (2 * dy))
    return relief, slope


def plane_relief_and_slope(elevation, plane):
    """``relief_and_slope`` on a frame's plane, between ground a world cell
    apart (measurements.span_neighbours), as the world's rule reads its
    neighbouring cells; also the nine readings, for the rules that compare
    a cell with its neighbourhood."""
    from .measurements import span_neighbours
    local = span_neighbours(elevation, plane.span)
    relief = np.maximum.reduce(local) - np.minimum.reduce(local)
    step_m = 2 * plane.span * plane.cell_km * 1000
    slope = np.hypot((local[5] - local[3]) / step_m, (local[7] - local[1]) / step_m)
    return relief, slope, local


def _settlements(world_dir):
    """The world's settlements once each, as (lat, lon) pairs."""
    from .manifest import read_json
    summary=read_json(os.path.join(world_dir,'world_summary.json'),{})
    out=[]
    seen=set()
    for key in ('cradles','secondary_centres','towns'):
        for row in summary.get(key,[]):
            if not isinstance(row,dict):continue
            try:lat,lon=float(row['lat']),float(row['lon'])
            except (ValueError,TypeError,KeyError):continue
            if not np.isfinite(lat+lon) or not -90<=lat<=90:continue
            identity=(row.get('id'),lat,lon)
            if identity in seen:continue
            seen.add(identity)
            out.append((lat,lon))
    return out


def _settlement_density(world_dir, shape):
    """The world's settlement density on its own grid, as its map draws it."""
    from .year_diagnostics import blur
    density=np.zeros(shape,dtype=float)
    for lat,lon in _settlements(world_dir):
        r=min(shape[0]-1,max(0,int((90-lat)/180*shape[0])))
        c=int(((lon+180)%360)/360*shape[1])
        density[r,c]+=1
    return np.log1p(blur(density,2))


def _plane_settlement_density(world_dir, plane):
    """The world's settlement density on a frame's plane: each settlement
    spread over a world cell's worth of ground round its own place, then
    smoothed as the world's map smooths, a world cell at a step."""
    from .measurements import plane_cells
    frame=plane.frame
    span=plane.span
    points=_settlements(world_dir)
    density=np.zeros(frame.shape,dtype=float)
    if points:
        rows,cols=plane_cells(plane,[p[0] for p in points],[p[1] for p in points])
        keep=np.isfinite(rows)&np.isfinite(cols)
        r=np.floor(rows[keep]).astype(np.int64)
        c=np.floor(cols[keep]).astype(np.int64)
        inside=(r>=0)&(r<frame.h)&(c>=0)&(c<frame.w)
        np.add.at(density,(r[inside],c[inside]),1.0)
    from .measurements import span_neighbours
    # A box a world cell wide holds each settlement as a world cell does.
    density=span_neighbours(density,span)[4]*span*span
    rows=np.clip(np.arange(frame.h)[:,None]+np.array([-span,span]),0,frame.h-1)
    cols=np.clip(np.arange(frame.w)[:,None]+np.array([-span,span]),0,frame.w-1)
    for _ in range(2):
        density=(density[:,cols[:,0]]+2*density+density[:,cols[:,1]])/4
        density=(density[rows[:,0]]+2*density+density[rows[:,1]])/4
    return np.log1p(density)


def calculate(view_id, fields, world_dir=None, radius_km=6371., *, origin=None, season="spring",
              plane=None):
    """A view's fields by its rules. ``plane`` (measurements.plane_of)
    reads dryland landforms or settlement distribution on a continent's or
    a region's frame: its rules between ground a world cell apart, its
    distances on the frame's plane."""
    elevation = np.asarray(fields["elevation"], dtype=float)
    land = np.asarray(fields["land"], dtype=bool)
    depth = np.maximum(-elevation, 0.)
    if plane is not None and view_id not in PLANE_VIEWS:
        raise ValueError(f"{view_id} is not measured on a frame's plane")
    if view_id == 'waterways':
        return {'waterways_class':np.where(~land,4,np.where(np.asarray(fields['lake'])>0,3,np.where(np.asarray(fields['is_river'])>0,2,1))).astype(np.int16)}
    if view_id == 'settlement_distribution':
        if plane is not None:
            # The world's own highest density sets the scale, so the frame
            # reads as the world's map does.
            density=_plane_settlement_density(world_dir,plane)
            top=float(_settlement_density(world_dir,plane.world_shape).max())
        else:
            density=_settlement_density(world_dir,land.shape)
            top=float(density.max())
        return {'settlement_concentration':np.where(land,density/max(top,1e-9),np.nan)}
    from .atlas_scenarios import SCENARIO_VIEWS
    if view_id in SCENARIO_VIEWS:
        from .atlas_scenarios import calculate as scenario
        return scenario(view_id, fields, world_dir, radius_km, origin, season)
    if view_id == "biogeographic_regions":
        realm = np.asarray(fields["bio_realm"], dtype=np.int32)
        return {"biogeographic_regions_class": np.where(land & (realm >= 0), realm + 1, 0).astype(np.int16)}
    if view_id == "annual_evaporation":
        return {"annual_evaporation_equivalent": fields["evaporation_annual_mm"],
                "annual_ocean_evaporation": np.where(land, np.nan, fields["ocean_evaporation_mm"]),
                "annual_land_recycling": np.where(land, fields["land_evapotranspiration_mm"], np.nan)}
    if view_id == "bioluminescence":
        from .deposits import distance_km
        thermal = np.exp(-((np.asarray(fields["temp_annual"]) - 18) / 12) ** 2)
        ice_free = 1 - np.clip(fields["ice_fraction"], 0, 1)
        coastal = .35 + .65 * np.exp(-distance_km(land, radius_km) / 600)
        return {"biolum_surface": np.where(land, np.nan, thermal * ice_free * coastal),
                "biolum_deep": np.where(land, np.nan, np.clip((depth - 200) / 800, 0, 1))}
    if view_id == "bathymetry":
        return {"ocean_depth_m": np.where(land, np.nan, depth)}
    if view_id == "ocean_crust_age":
        age = np.asarray(fields["geologic_crust_age_myr"], dtype=float)
        oceanic = ~land & ~np.asarray(fields["continental_crust"], dtype=bool)
        return {"ocean_age_myr": np.where(oceanic, age, np.nan)}
    if view_id == "annual_insolation":
        from .config import load_saved_config
        from .orbit import (fixed_orbital_state, annual_insolation_by_latitude,
                            fixed_stellar_insolation, annual_mean_stellar_flux,
                            saved_illumination, author_irradiance_wm2)
        with open(os.path.join(world_dir, "world_config.json"), encoding="utf-8") as handle:
            cfg, _ = load_saved_config(json.load(handle))
        orbit = fixed_orbital_state(cfg, saved_orbit(fields))
        lat = np.deg2rad(90 - (np.arange(land.shape[0]) + .5) * 180 / land.shape[0])
        # A disc whose rings are moved: its sunlight at its climate latitude.
        from .disc_shape import climate_lat_rad
        lat = climate_lat_rad(lat, cfg)
        light = saved_illumination(fields)
        longitude = np.deg2rad(-180 + (np.arange(land.shape[1]) + .5) * 360 / land.shape[1])
        from .exomoon import annual_insolation, enabled as is_exomoon
        if light["illumination_mode"] == "fixed":
            slat, slon = light["substellar_lat_deg"], light["substellar_lon_deg"]
            flux = fixed_stellar_insolation(
                lat[:, None], longitude[None, :], slat, slon,
                annual_mean_stellar_flux(orbit))
        elif is_exomoon(cfg):
            # A moon of a giant: its near side loses the eclipses and gains
            # the host's light, as its climate read them.
            flux = annual_insolation(
                lat[:, None], longitude[None, :], cfg, orbit, samples=96)
        else:
            flux = np.broadcast_to(
                annual_insolation_by_latitude(lat, orbit, samples=360)[:, None], land.shape)
        # Shown on Earth's scale, as the author enters the star: the
        # climate's own units hold Earth's sunlight at 1395 (world/orbit.py
        # climate_irradiance_wm2).
        return {"annual_insolation_wm2": author_irradiance_wm2(flux)}
    if view_id == "isotherms":
        return {"isotherm_temperature_c": np.asarray(fields["temp_annual"], dtype=float)}
    if view_id == "doldrums":
        speed = np.hypot(fields["wind_u"], fields["wind_v"])
        lat = 90 - (np.arange(land.shape[0]) + .5) * 180 / land.shape[0]
        calm = np.clip(1 - speed / 5, 0, 1) * np.clip((25 - np.abs(lat)) / 10, 0, 1)[:, None]
        return {"tropical_calms": np.where(land, np.nan, calm)}
    if view_id == "ocean_biodiversity":
        from .species_ranges import Habitat, SPECIES, is_sea_species
        habitat = Habitat(fields, radius_km=radius_km)
        overlap = np.zeros(land.shape, dtype=np.float32)
        for row in SPECIES:
            if is_sea_species(row) and row["id"] not in {"mollusk", "cephalopod"}:
                overlap += habitat.suitability(row) >= .5
                habitat._memo.clear()  # one full-grid species raster at a time
        return {"ocean_habitat_overlap": np.where(habitat.ocean, overlap, np.nan)}
    if view_id == "mantle_activity":
        from .tectonics import RIDGE, RIFT, SUBDUCT, ARC
        btype = np.asarray(fields["boundary_type"])
        intensity = np.nan_to_num(np.asarray(fields["boundary_intensity"], dtype=float), nan=0.)
        top = float(np.percentile(intensity[intensity > 0], 95)) if (intensity > 0).any() else 1.
        strength = np.clip(intensity / max(top, 1e-6), 0, 1)
        heat = np.clip(np.asarray(fields["resource_geothermal"], dtype=float), 0, 1).copy()
        with open(os.path.join(world_dir, "world_summary.json"), encoding="utf-8") as handle:
            summary = json.load(handle)
        from .deposits import great_circle_km
        lat = (90 - (np.arange(land.shape[0]) + .5) * 180 / land.shape[0])[:, None]
        lon = (-180 + (np.arange(land.shape[1]) + .5) * 360 / land.shape[1])[None, :]
        lat, lon = np.broadcast_arrays(lat, lon)
        for plume in summary.get("mantle_plumes", []):
            if plume.get("lat") is not None and plume.get("lon") is not None:
                distance = great_circle_km(float(plume["lat"]), float(plume["lon"]), lat, lon, radius_km)
                heat = np.maximum(heat, np.exp(-(distance / 200.) ** 2))
        seams = np.where(np.isin(btype, (RIDGE, RIFT)), strength,
                         np.where(np.isin(btype, (SUBDUCT, ARC)), -strength, 0.))
        return {"mantle_heat_indicator": heat, "mantle_seam_indicator": seams}
    if view_id == "dune_fields":
        from .dune_fields import COASTAL
        types = np.where(land, np.asarray(fields["dune_type_id"], dtype=np.int16), 0)
        # A coastal dune belt is a line along the shore, not a cell of sand.
        return {"dune_fields_class": np.where(types == COASTAL, 0, types).astype(np.int16),
                "dune_crests": dune_crests(types, fields["dune_drift_deg"]),
                "dune_coasts": dune_coasts(types == COASTAL, land)}
    if view_id == "endorheic_basins":
        with open(os.path.join(world_dir, "hydrology_graph.json"), encoding="utf-8") as handle:
            graph = json.load(handle)
        basin = np.asarray(fields["drainage_basin_id"], dtype=int)
        classes = np.where(land, 3, 0).astype(np.int16)
        terminal = {}
        for row in graph.get("drainage_basins", []):
            kind = row.get("terminal_kind")
            if kind in {"ocean", "closed_lake", "closed_sink"}:
                key = int(row["id"])
                if np.iinfo(np.int64).min <= key <= np.iinfo(np.int64).max:
                    terminal[key] = 1 if kind == "ocean" else 2
        if terminal:
            # Sparse IDs need no allocation proportional to the largest ID.
            ids = np.array(sorted(terminal), dtype=np.int64)
            codes = np.array([terminal[int(key)] for key in ids], dtype=np.int16)
            position = np.searchsorted(ids, basin)
            np.minimum(position, len(ids) - 1, out=position)
            known = land & (ids[position] == basin)
            classes[known] = codes[position[known]]
        return {"endorheic_basins_class": classes}
    if view_id == "dryland_landforms" and plane is not None:
        from .measurements import plane_distance_km
        relief, slope, local = plane_relief_and_slope(elevation, plane)
        return {"dryland_landforms_class": _dryland_classes(
            fields, elevation, land, relief, slope, np.asarray(fields["boundary_type"]),
            lambda mask: plane_distance_km(mask, plane.cell_km), sum(local) / 9)}
    relief, slope = relief_and_slope(elevation, radius_km)
    if view_id == "rugosity":
        return {"local_relief_m": relief, "surface_slope": slope}
    from .tectonics import RIDGE, RIFT
    btype = np.asarray(fields["boundary_type"])
    if view_id == "seafloor":
        from .deposits import distance_km
        continental = np.asarray(fields["continental_crust"], dtype=bool)
        margin_distance = distance_km(continental | land, radius_km)
        continental_margin = margin_distance < 350
        classes = np.full(land.shape, 4, dtype=np.int16)
        classes[(depth > 200) & (depth < 3000)] = 2
        classes[(depth >= 3000) & (depth < 4500) & continental_margin & (slope < .02)] = 3
        classes[depth <= 200] = 1
        # Depressed rough reaches on the margin; sediment fans are only
        # candidates downstream of those reaches, never observed deposits.
        depression = elevation < sum(neighbours(elevation)) / 9 - 150
        canyon = (classes == 2) & depression & (relief > 500)
        classes[(classes == 3) & np.maximum.reduce(neighbours(canyon))] = 8
        classes[canyon] = 7
        classes[(btype == RIDGE) & ~continental & (depth > 200)] = 5
        classes[depth >= 6500] = 6
        classes[land] = 0
        return {"seafloor_class": classes}
    if view_id == "dryland_landforms":
        from .deposits import distance_km
        return {"dryland_landforms_class": _dryland_classes(
            fields, elevation, land, relief, slope, btype,
            lambda mask: distance_km(mask, radius_km), sum(neighbours(elevation)) / 9)}
    raise ValueError(f"Unknown environmental map {view_id}")


def _dryland_classes(fields, elevation, land, relief, slope, btype, distance, mean9):
    """The dryland landform classes from a grid's relief, slope, distance
    rule (km to the nearest cell of a mask) and the mean of each cell's 3 x 3
    neighbourhood: the same rules on the world's grid or a frame's plane."""
    from .tectonics import RIFT
    arid = np.asarray(fields["aridity"], dtype=float) < .5
    pan = np.asarray(fields["salt_pan"], dtype=bool)
    river = np.asarray(fields["is_river"], dtype=bool)
    classes = np.zeros(land.shape, dtype=np.int16)
    classes[land & arid & (relief < 100) & ~pan & ~river] = 1
    classes[land & pan] = 2
    classes[land & pan & (elevation < 30) & (distance(~land) < 80)] = 3
    classes[land & arid & (elevation > 300) & (slope < .015) & (relief > 250)] = 5
    classes[land & river & (relief > 300)] = 4
    depressed = elevation < mean9
    classes[land & (btype == RIFT) & depressed] = 6
    return classes


#: Crest strokes: one per this many cells along each axis, at most.
CREST_STROKES_ACROSS = 120


def dune_crests(types, drift):
    """Crest strokes (x0, y0, x1, y1, type) in native cell units.

    One stroke per lattice cell inside a dune field, along the crest trend
    (world/dune_fields.crest_bearing); a star dune gets three short arms.
    """
    from .dune_fields import crest_bearing
    types = np.asarray(types)
    drift = np.asarray(drift, dtype=float)
    step = max(2, types.shape[1] // CREST_STROKES_ACROSS)
    half = 0.42 * step
    rows = []
    for r in range(step // 2, types.shape[0], step):
        for c in range(step // 2, types.shape[1], step):
            kind = int(types[r, c])
            if kind <= 0 or kind >= len(DUNE_TYPES) or DUNE_TYPES[kind][0] == "coastal":
                continue
            x, y = c + 0.5, r + 0.5
            crest = crest_bearing(DUNE_TYPES[kind][0], float(drift[r, c]))
            bearings = (crest,) if crest is not None else (0.0, 60.0, 120.0)
            reach = half if crest is not None else 0.6 * half
            for bearing in bearings:
                a = np.radians(bearing)
                dx, dy = np.sin(a) * reach, -np.cos(a) * reach
                rows.append((x - dx, y - dy, x + dx, y + dy, kind))
    return np.asarray(rows, dtype=np.float32).reshape(-1, 5)


def dune_coasts(belt, land):
    """Shore strokes (x0, y0, x1, y1) in native cell units along each coastal
    dune belt: the cell edges it shares with the sea, or a short stroke
    across a corner where the sea only touches diagonally."""
    belt = np.asarray(belt, dtype=bool)
    sea = ~np.asarray(land, dtype=bool)
    h, w = belt.shape
    rows = []
    for r, c in zip(*np.nonzero(belt)):
        edges = []
        for dr, dc, edge in ((-1, 0, (c, r, c + 1, r)), (1, 0, (c, r + 1, c + 1, r + 1)),
                             (0, -1, (c, r, c, r + 1)), (0, 1, (c + 1, r, c + 1, r + 1))):
            if 0 <= r + dr < h and sea[r + dr, (c + dc) % w]:
                edges.append(edge)
        if not edges:
            for dr, dc in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
                if 0 <= r + dr < h and sea[r + dr, (c + dc) % w]:
                    x, y = c + (dc > 0), r + (dr > 0)
                    edges.append((x - 0.5 * dc, y, x, y - 0.5 * dr))
        rows.extend(edges)
    return np.asarray(rows, dtype=np.float32).reshape(-1, 4)


def draw_dune_coasts(image, coasts, scale, selected=None):
    """Draw the coastal dune belts along the shore in their legend colour."""
    from PIL import ImageDraw
    from .dune_fields import COASTAL
    if selected is not None and "coastal" not in selected:
        return
    draw = ImageDraw.Draw(image)
    width = max(2, int(round(scale * 1.6)))
    colour = tuple(DUNE_TYPES[COASTAL][2])
    for x0, y0, x1, y1 in np.asarray(coasts, dtype=float).reshape(-1, 4):
        draw.line((x0 * scale, y0 * scale, x1 * scale, y1 * scale), fill=colour, width=width)


def draw_dune_crests(image, crests, scale, selected=None):
    """Draw the crest strokes over the coloured sand seas."""
    from PIL import ImageDraw
    shown = None if selected is None else {
        index for index, (key, _label, _colour) in enumerate(DUNE_TYPES) if key in selected}
    draw = ImageDraw.Draw(image)
    width = max(1, int(round(scale * 0.75)))
    for x0, y0, x1, y1, kind in np.asarray(crests, dtype=float).reshape(-1, 5):
        if shown is not None and int(kind) not in shown:
            continue
        draw.line((x0 * scale, y0 * scale, x1 * scale, y1 * scale), fill="#4a3520", width=width)


def saved_orbit(fields):
    """Use the climate snapshot's actual orbit, including a deep-time era."""
    return {key: float(np.asarray(fields[field]).reshape(-1)[0])
            for field, key in ORBIT_FIELDS.items() if field in fields
            and np.size(fields[field]) and np.isfinite(np.asarray(fields[field]).reshape(-1)[0])}


def draw_isotherms(image, temperatures, scale):
    """Contour vertices on a wrapped longitude raster, including labels."""
    import contourpy
    from PIL import ImageDraw
    from world.dynamic_map_paint import _region_label_font
    values = np.asarray(temperatures, dtype=float)
    if min(values.shape) < 2 or not np.isfinite(values).any():
        return
    wrapped = np.column_stack((values[:, -1:], values, values[:, :1]))
    generator = contourpy.contour_generator(z=wrapped, name="serial", corner_mask=True)
    draw = ImageDraw.Draw(image)
    font = _region_label_font(max(9, 9 * scale))
    for level in range(-80, 81, 10):
        for line in generator.lines(level):
            points = [(float(x) - .5, float(y) + .5) for x, y in line]
            if len(points) < 2:
                continue
            draw.line(points, fill="#353535", width=max(1, scale))
            if len(points) > 30 * scale and image.width > 120 * scale:
                x, y = points[len(points) // 2]
                if 25 * scale < x < image.width - 25 * scale and 10 * scale < y < image.height - 10 * scale:
                    draw.text((x, y), f"{level}°", fill="#252525", font=font,
                              stroke_width=max(1, scale), stroke_fill="#f5f1e5")

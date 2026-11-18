"""A flat world's ground for its peoples (docs/design/flat-worlds.md, P5a).

The globe's build reads its soils, resources, canopy, groundwater and
farming potential off the settled terrain, climate and water
(world/override.py ``_finish_ground``) before the civilisation stages read
them. The flat build made none of them. Here they are made on the plane by
the globe's own modules wherever those only read the grid's surface
(neighbours, distances through ``jump_flood_distance``, cell areas and
noise coordinates), fed from the flat build's fields:

* :func:`views` gives the flat build's plates, climate and water the shape
  the globe's stages read them in (``tec.btype`` in the globe's classes,
  ``clim.seasons`` as four seasonal frames of the flat sun's months, the
  water's ``discharge_m3yr``, ``max_slope``, recharge and storage);
* :func:`canopy` is the globe's canopy rule (world/biomes.py) with the
  flat climate's moisture index for the soil water the flat build does not
  carry;
* :func:`build` runs the globe's surface geology (world/surface.py),
  geological resources (world/resources.py), wild crops
  (world/domestication.py) and aquifers (world/aquifers.py) on the plane;
* :func:`archive_fields` names every result as the globe's archive does
  (``soil_fertility``, ``resource_development_potential``,
  ``farming_potential``, ``aquifer_id``, ``groundwater_storage_mm`` ...),
  so the saved-world readers and :func:`world.flat_peoples.flat_civilisation`
  read a flat world's ground as they read a globe's.

What the flat build has no counterpart for is left out rather than invented:
no glaciation history (ice caps are biomes only), no hotspots, interior
basins or flood basalts, no tides. The biogeographic realms
(world/biogeography.py) are measured on the sheet (P6), and the crops
spread within them as on a globe. Nothing here is read by a globe or a
disc.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict

import numpy as np

from .sphere import smoothstep

#: The flat sun's months each of the globe's four seasons is the mean of
#: (world/flat_world.py ``SEASON_MONTHS``, repeated here so this module does
#: not import the build).
SEASON_MONTHS = {"midwinter": (11, 0), "spring": (2, 3), "midsummer": (5, 6),
                 "autumn": (8, 9)}
SECONDS_PER_YEAR = 365.25 * 86400.0
#: The canopy closes as the moisture index (rain over Köppen's dry line)
#: rises from the steppe's wet edge to twice it: the flat climate's stand-in
#: for the share of the year's demand the soil meets.
CANOPY_MOISTURE = (0.8, 2.0)
#: Trees need a month this warm (°C): the tree line, from the months the
#: lapse rate already cooled.
TREELINE_WARMEST_C = (8.0, 12.0)


def _monthly_mean(values, months):
    return np.asarray(values)[list(months)].mean(axis=0)


def seasons(clim) -> Dict[str, Dict[str, np.ndarray]]:
    """The four seasons as the globe's climate keeps them (``clim.seasons``):
    each season's temperature, its rain as a yearly rate (``precip_mm`` and
    ``precip_raw``, mm a year), winds and pressure, the mean of its two months."""
    out = {}
    for name, months in SEASON_MONTHS.items():
        rain = _monthly_mean(clim.rain_monthly_mm, months) * 12.0
        out[name] = {
            "temperature": _monthly_mean(clim.monthly_c, months),
            "precip_mm": rain,
            "precip_raw": rain,
            "wind_u": _monthly_mean(clim.wind_monthly_e, months),
            "wind_v": _monthly_mean(clim.wind_monthly_n, months),
            "pressure": _monthly_mean(clim.pressure_monthly_hpa, months),
        }
    return out


def views(grid, cfg, tec, clim) -> SimpleNamespace:
    """The flat build's plates, climate and water as the globe's stages read
    them: ``tec``, ``clim``, ``hyd`` and ``glacial`` (None: no ice history)."""
    from .flat_world import globe_boundary_codes
    from .terrain_metrics import maximum_descent
    land = np.asarray(tec.land, dtype=bool)
    elevation = np.asarray(tec.elevation, dtype=float)
    shape = land.shape
    zeros = np.zeros(shape)
    btype = globe_boundary_codes(tec)
    boundary = btype != 0
    # How strongly each cell feels its plate boundary, 1 on it and fading
    # over two cells either side, as the globe's ``b_intensity`` reads.
    intensity = boundary.astype(float)
    for _step in range(2):
        intensity = np.maximum(intensity, 0.5 * grid.neighbors8(intensity).max(axis=0))
    tec_view = SimpleNamespace(
        btype=btype, b_intensity=intensity, continental_mask=np.asarray(tec.continental, bool),
        plate_id=np.asarray(tec.plate_id), plates=list(getattr(tec, "plates", []) or []),
        hotspots=[], interior_basins=[], igneous_provinces=[],
        igneous_province_intensity=zeros, craton_field=None, foundation=None)

    frames = seasons(clim)
    temps = np.stack([season["temperature"] for season in frames.values()])
    precs = np.stack([season["precip_mm"] for season in frames.values()])
    warm = temps.argmax(axis=0)
    cold = temps.argmin(axis=0)
    rows, cols = np.indices(shape)
    clim_view = SimpleNamespace(
        temp_annual=np.asarray(clim.temperature_c, dtype=float),
        temp_warmest=np.asarray(clim.monthly_c).max(axis=0),
        temp_coldest=np.asarray(clim.monthly_c).min(axis=0),
        precip_annual=np.asarray(clim.precipitation_mm, dtype=float),
        precip_wettest=precs.max(axis=0), precip_driest=precs.min(axis=0),
        precip_warm_season=precs[warm, rows, cols], precip_cold_season=precs[cold, rows, cols],
        seasons=frames, season_weights=np.full(len(frames), 1.0 / len(frames)),
        wind_u_annual=np.asarray(clim.wind_e, dtype=float),
        wind_v_annual=np.asarray(clim.wind_n, dtype=float),
        # Sea ice the months the sea freezes; land ice is a biome only.
        ice_fraction=np.asarray(clim.sea_ice_months, dtype=float) / 12.0,
        sst_anomaly=None, orbital_state=None)

    water = clim.water
    lake = np.asarray(clim.lake, dtype=bool)
    river = np.asarray(clim.river, dtype=bool) & land
    slope = maximum_descent(grid, elevation)
    # The baseflow store's share of the runoff (world/flat_hydrology.py): its
    # yearly recharge, and the store it holds, a mean month's recharge times
    # its residence in months.
    from .flat_hydrology import BASEFLOW_MONTHS, BASEFLOW_SHARE
    runoff = np.where(land, np.asarray(water.runoff_annual_mm, dtype=float), 0.0)
    recharge = BASEFLOW_SHARE * runoff
    storage = recharge / 12.0 * BASEFLOW_MONTHS
    hyd_view = SimpleNamespace(
        elev=elevation, land=land, max_slope=slope,
        drainage_km2=np.asarray(water.drainage_km2, dtype=float),
        discharge_mean_m3s=np.asarray(water.discharge_mean_m3s, dtype=float),
        discharge_m3yr=np.asarray(water.discharge_mean_m3s, dtype=float) * SECONDS_PER_YEAR,
        discharge_min_m3s=np.asarray(water.discharge_min_m3s, dtype=float),
        discharge_peak_m3s=np.asarray(water.discharge_peak_m3s, dtype=float),
        permanence_index=np.asarray(water.permanence_index, dtype=float),
        channel_regime_id=np.asarray(water.channel_regime_id),
        lake_regime_id=np.asarray(water.lake_regime_id),
        is_river=river, lake=lake, salt_pan=np.zeros(shape, dtype=bool),
        water=lake.copy(), tides=None, deltas=[], rivers=[], river_reaches=[],
        channel_downstream=np.asarray(water.downstream).reshape(-1),
        groundwater_recharge_mm_yr=recharge, groundwater_storage_mm=storage,
        snowmelt_fraction=np.asarray(water.snowmelt_fraction, dtype=float))
    hyd_view.substrate_permeability = permeability(tec_view, land, slope)
    return SimpleNamespace(tec=tec_view, clim=clim_view, hyd=hyd_view, glacial=None)


def permeability(tec_view, land, slope) -> np.ndarray:
    """The globe's pre-soil infiltration capacity (world/hydrology.py
    ``_substrate_permeability``) from what a flat world's plates say: ocean
    crust and fractured boundary rock admit more, steep ground sheds water.
    No shields (the flat plates have no cratons) and no glacial legacy."""
    value = np.full(land.shape, 0.40, dtype=float)
    value += np.where(tec_view.continental_mask, -0.03, 0.08)
    value += 0.13 * np.isin(tec_view.btype, (3, 4, 5))
    value *= 1.0 - 0.62 * np.clip(np.asarray(slope, dtype=float) / 0.08, 0.0, 1.0)
    return np.where(land, np.clip(value, 0.03, 0.82), 0.0)


def canopy(grid, land, elevation, slope, clim_view, aridity, biome_id) -> np.ndarray:
    """How closed the forest is, 0 to 1: the globe's rule (world/biomes.py)
    of warmth, water, slope and the tree line, smoothed the globe's way, with
    the moisture index for the soil water and the warmest month for the
    tree line; open wetlands and dunes thinned as the globe thins them."""
    from .biomes import BIOME_INDEX, WETLAND_CANOPY
    land = np.asarray(land, dtype=bool)
    warmth = smoothstep(-6.0, 12.0, clim_view.temp_annual) * smoothstep(
        46.0, 30.0, clim_view.temp_warmest)
    water = smoothstep(*CANOPY_MOISTURE, np.asarray(aridity, dtype=float))
    steep = smoothstep(0.06, 0.012, np.asarray(slope, dtype=float))
    above_treeline = smoothstep(*TREELINE_WARMEST_C, clim_view.temp_warmest)
    value = warmth * water * (0.55 + 0.45 * steep) * above_treeline
    value = np.where(land, np.clip(value, 0.0, 1.0), 0.0)
    value = grid.smooth(value, passes=2, weight=0.35) * land
    biome_id = np.asarray(biome_id)
    for key, factor in WETLAND_CANOPY.items():
        value = np.where(biome_id == BIOME_INDEX[key], value * factor, value)
    for key in ("ice_cap", "polar_desert", "hot_desert", "cold_desert", "lake"):
        value = np.where(biome_id == BIOME_INDEX[key], 0.0, value)
    return value


def build(grid, cfg, tec, clim) -> SimpleNamespace:
    """Soils, resources, canopy, crops and aquifers on a flat world.

    ``tec`` and ``clim`` are the flat build's plates and climate
    (world/flat_tectonics.py, world/flat_climate.py), ``tec.elevation`` the
    ground the climate settled. Returns the stage views (:func:`views`) and
    ``surface``, ``resources``, ``canopy``, ``aridity``, ``biome_id``,
    ``domestication`` and ``aquifers`` as the globe's build leaves them.
    """
    from .aquifers import build_aquifers, pluvial_strength
    from .biomes import BIOME_INDEX
    from .domestication import build_domestication
    from .resources import GeologicalResources
    from .surface import BEDROCK_INDEX, SurfaceGeology
    stage = views(grid, cfg, tec, clim)
    land = stage.hyd.land
    elevation = stage.hyd.elev
    biome_id = np.where(np.asarray(clim.biome) >= 0, clim.biome, BIOME_INDEX["ocean"]).astype(np.int16)
    aridity = np.where(land, np.asarray(clim.aridity, dtype=float), 0.0)
    cover = canopy(grid, land, elevation, stage.hyd.max_slope, stage.clim, aridity, biome_id)
    surface = SurfaceGeology(grid, cfg, elevation, land, stage.tec, stage.clim, stage.hyd,
                             biome_id, aridity, glaciation=None).run()
    # The realms of wild life on the sheet (P6), which the crops spread in.
    from .biogeography import build_realms
    from .planar_grid import sheet_of
    biogeography = build_realms(land, elevation, radius_km=grid.radius_km, aridity=aridity,
                                biome_id=biome_id, sheet=sheet_of(grid))
    resources = GeologicalResources(grid, cfg, elevation, land, stage.tec, stage.clim,
                                    stage.hyd, surface, glaciation=None).run()
    domestication = build_domestication(
        grid, land, temp_annual=stage.clim.temp_annual, temp_coldest=stage.clim.temp_coldest,
        precip_mm=stage.clim.precip_annual, moisture=aridity, elevation=elevation,
        biome_id=biome_id, soil_fertility=surface.fertility, slope=stage.hyd.max_slope,
        biogeography=biogeography)
    aquifers = build_aquifers(
        grid, elevation, land,
        permeability=stage.hyd.substrate_permeability,
        storage_mm=stage.hyd.groundwater_storage_mm,
        bedrock_id=surface.bedrock_id, bedrock_index=BEDROCK_INDEX,
        recharge_mm=stage.hyd.groundwater_recharge_mm_yr, moisture=aridity,
        surface_water=stage.hyd.is_river | stage.hyd.lake,
        pluvial=pluvial_strength(cfg), fault_intensity=stage.tec.b_intensity)
    return SimpleNamespace(
        tec=stage.tec, clim=stage.clim, hyd=stage.hyd, glacial=None,
        elevation=elevation, land=land, biome_id=biome_id, aridity=aridity, canopy=cover,
        surface=surface, resources=resources, domestication=domestication, aquifers=aquifers,
        biogeography=biogeography)


#: The resource layers the globe's archive saves (world/override.py
#: ``_write_simulation_record``), by archive name and attribute.
RESOURCE_FIELDS = (
    ("resource_hydrocarbons", "hydrocarbons_potential"), ("resource_coal", "coal_potential"),
    ("resource_iron", "iron_potential"), ("resource_banded_iron", "banded_iron_potential"),
    ("resource_copper", "copper_potential"), ("resource_precious", "precious_potential"),
    ("resource_evaporites", "evaporites_potential"),
    ("resource_strategic", "strategic_potential"),
    ("resource_geothermal", "geothermal_potential"), ("resource_uranium", "uranium_potential"),
    ("resource_lithium", "lithium_potential"), ("resource_rare_earths", "rare_earths_potential"),
    ("resource_bauxite", "bauxite_potential"), ("resource_phosphate", "phosphate_potential"),
    ("resource_diamonds", "diamonds_potential"),
    ("resource_offshore_hydrocarbons", "offshore_hydrocarbons_potential"),
)


def archive_fields(ground) -> Dict[str, np.ndarray]:
    """:func:`build`'s results under the globe archive's names and types."""
    from .terrain_metrics import MODEL_VERSION as SLOPE_MODEL_VERSION
    surface, resources = ground.surface, ground.resources
    domestication, aquifers = ground.domestication, ground.aquifers
    out: Dict[str, Any] = {
        "canopy": ground.canopy.astype(np.float32),
        "terrain_slope_m_m": ground.hyd.max_slope.astype(np.float32),
        "terrain_slope_schema": np.asarray(SLOPE_MODEL_VERSION, dtype=np.int16),
        "groundwater_storage_mm": ground.hyd.groundwater_storage_mm.astype(np.float32),
        "groundwater_recharge_mm_yr": ground.hyd.groundwater_recharge_mm_yr.astype(np.float32),
        "substrate_permeability": ground.hyd.substrate_permeability.astype(np.float32),
        "lithology_id": surface.lithology_id, "rock_family_id": surface.rock_family_id,
        "surface_cover_id": surface.surface_cover_id,
        "present_ice_cover": surface.present_ice_cover,
        "bedrock_id": surface.bedrock_id, "soil_id": surface.soil_id,
        "soil_depth_m": surface.soil_depth_m.astype(np.float32),
        "soil_fertility": surface.fertility.astype(np.float32),
        "soil_rockiness": surface.rockiness.astype(np.float32),
        "soil_drainage": surface.drainage.astype(np.float32),
        "soil_organic_carbon": surface.organic_carbon.astype(np.float32),
        "surface_crust_age_myr": surface.crust_age_myr.astype(np.float32),
        "resource_primary_id": resources.primary_id.astype(np.int16),
        "resource_prospectivity": resources.prospectivity.astype(np.float32),
        "resource_diversity": resources.diversity.astype(np.int16),
        "resource_development_potential": resources.development_potential.astype(np.float32),
        # What a town's early market knew of the ground (world/markets.py
        # reads it from the settlement record), which the globe keeps on
        # its resources stage rather than in its archive.
        "flat_resource_early_primary_id": resources.early_primary_id.astype(np.int16),
        "flat_resource_early_prospectivity": resources.early_prospectivity.astype(np.float32),
        "farming_potential": domestication["farming_potential"].astype(np.float32),
        "farming_origin": domestication["farming_origin"].astype(np.int16),
        "wild_crop_count": domestication["stand_count"].astype(np.int16),
        "aquifer_id": aquifers["aquifer_map"].astype(np.int16),
        "depth_to_water_m": aquifers["depth_to_water_m"].astype(np.float32),
        "aquifer_thickness_m": aquifers["saturated_thickness_m"].astype(np.float32),
    }
    for name, attribute in RESOURCE_FIELDS:
        out[name] = getattr(resources, attribute).astype(np.float32)
    biogeography = getattr(ground, "biogeography", None)
    if biogeography is not None:
        out["bio_realm"] = np.asarray(biogeography["realm_map"]).astype(np.int16)
    return out


def reports(ground) -> Dict[str, Any]:
    """The reports the globe writes beside its archive (``aquifers.json``,
    ``domestication.json``) and the ground's summary lines."""
    from .biogeography import summarise as summarise_realms
    from .domestication import summarise
    aquifers = {key: value for key, value in ground.aquifers.items()
                if key not in ("aquifer_map", "depth_to_water_m", "saturated_thickness_m",
                               "productivity_field")}
    domestication = summarise(ground.domestication)
    domestication["influenced_hearths"] = False
    return {"aquifers": aquifers, "domestication": domestication,
            "surface_geology": ground.surface.summary,
            "geological_resources": ground.resources.summary,
            "biogeographic_realms": (summarise_realms(ground.biogeography)
                                     if getattr(ground, "biogeography", None) is not None else None)}


def measures(ground) -> Dict[str, Any]:
    """The ground's measures for the flat world's summary: land means of
    the soil, canopy, resources and groundwater, the share of the land a
    crop package could farm, and the aquifers found."""
    land = np.asarray(ground.land, dtype=bool)

    def mean(values):
        values = np.asarray(values, dtype=float)[land]
        return round(float(values.mean()), 3) if values.size else None

    farming = np.asarray(ground.domestication["farming_potential"], dtype=float)[land]
    return {
        "soil_fertility": mean(ground.surface.fertility),
        "soil_depth_m": mean(ground.surface.soil_depth_m),
        "canopy": mean(ground.canopy),
        "resource_development_potential": mean(ground.resources.development_potential),
        "groundwater_storage_mm": mean(ground.hyd.groundwater_storage_mm),
        "farmable_share": round(float((farming > 0.05).mean()), 4) if farming.size else 0.0,
        "aquifers": len(ground.aquifers.get("aquifers") or []),
        "biogeographic_realms": len((getattr(ground, "biogeography", None) or {}).get("realms") or []),
    }

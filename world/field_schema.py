"""Shared numerical field names, units and storage contracts.

The export allowlist is intentionally separate from the complete archive schema:
metadata scalars and compressed seasonal frames are not full-grid GIS layers.
"""
from __future__ import annotations

from typing import Dict

from .ui_text import Text

# The inspector and the weather year show these two to the reader, so
# they are messages (world/ui_text.py); saved files read their English.
CURRENT_UNITS = Text("relative vector")
CURRENT_BASIS = Text(
    "Wind-driven circulation normalized by the ocean's 98th-percentile vector "
    "magnitude before smoothing and coastal projection. Direction and relative "
    "strength only; not calibrated metres per second or an absolute comparison "
    "between worlds."
)

# Public, documented cell fields only.  Keeping this allowlist here makes the
# download's privacy boundary auditable and prevents later project files from
# being swept into the archive accidentally.
FIELD_METADATA: Dict[str, Dict[str, str]] = {
    'terrain_slope_m_m': {'title': 'Maximum sampled ground descent', 'units': 'metres per metre',
        'note': 'Steepest positive drop to a native D8 neighbour divided by the production stencil length. Includes underwater bed relief; resolution dependent, not water-surface or subcell slope.'},
    "drainage_terrain_before_m": {"title": "Terrain before bounded drainage repair", "units": "metres"},
    "elevation": {"title": "Surface elevation", "units": "metres"},
    "land": {"title": "Land mask", "units": "boolean, 1 land"},
    "landmass_id": {"title": "Landmass each land cell belongs to", "units": "category, 0 is sea",
                    "note": "The landmass's place in the area ranking plus one, four-connected and wrapping in longitude. world_summary.json's landmasses rows carry the label their number names."},
    "plate_id": {"title": "Tectonic plate identifier", "units": "category"},
    "boundary_type": {"title": "Plate boundary classification", "units": "category"},
    "boundary_intensity": {"title": "Relative boundary intensity", "units": "0 to 1.4, relative to the 96th percentile"},
    "plate_velocity_east": {"title": "Eastward plate motion", "units": "radians per million years"},
    "plate_velocity_north": {"title": "Northward plate motion", "units": "radians per million years"},
    "continental_crust": {"title": "Continental crust mask", "units": "boolean, 1 continental"},
    "temp_annual": {"title": "Mean annual temperature", "units": "degrees Celsius"},
    "temp_warmest": {"title": "Warmest seasonal temperature", "units": "degrees Celsius"},
    "temp_coldest": {"title": "Coldest seasonal temperature", "units": "degrees Celsius"},
    "precip_annual": {"title": "Annual precipitation", "units": "millimetres per year"},
    "wind_u": {"title": "Annual mean eastward near-surface wind", "units": "metres per second"},
    "wind_v": {"title": "Annual mean northward near-surface wind", "units": "metres per second"},
    "current_u": {"title": "Eastward surface-ocean current", "units": CURRENT_UNITS, "basis": CURRENT_BASIS},
    "current_v": {"title": "Northward surface-ocean current", "units": CURRENT_UNITS, "basis": CURRENT_BASIS},
    "sst_anomaly": {"title": "Sea-surface temperature anomaly from ocean circulation", "units": "degrees Celsius"},
    "drainage_km2": {"title": "Upstream drainage area", "units": "square kilometres"},
    "is_river": {"title": "Rendered river network", "units": "boolean, 1 river"},
    "lake": {"title": "Standing lake mask (fresh or saline)", "units": "boolean, 1 lake"},
    "salt_pan": {"title": "Endorheic salt-pan mask", "units": "boolean, 1 salt pan"},
    "flow_angle_rad": {"title": "Continuous downslope flow bearing", "units": "radians clockwise from north"},
    "hydrology_routing_elevation_m": {"title": "Water surface used for routing: ground, or lake level over standing water", "units": "metres"},
    "hydrology_filled_elevation_m": {"title": "Depression-filled hydrology surface", "units": "metres"},
    "flow_receiver_a": {"title": "Primary distributed-flow receiver", "units": "zero-based flattened cell index"},
    "flow_receiver_b": {"title": "Secondary distributed-flow receiver", "units": "zero-based flattened cell index"},
    "flow_fraction_a": {"title": "Flow fraction to primary receiver", "units": "0 to 1"},
    "flow_fraction_b": {"title": "Flow fraction to secondary receiver", "units": "0 to 1"},
    "channel_receiver": {"title": "Cell the channel runs on to", "units": "zero-based flattened cell index",
                         "note": "One receiver per cell, as the rivers follow it; open lakes run to their outlet. drainage_km2 is area accumulated along it."},
    "drainage_basin_id": {"title": "Outlet-defined drainage basin", "units": "category",
        "note": "Terminal native cell (row * width + column) plus one; zero is sea or unassigned. Identity is independent of area rank."},
    "depression_id": {"title": "Topographic depression identifier", "units": "category, negative is none",
        "note": "Lowest native cell (row * width + column), with equal heights tied by smallest cell index. Zero is valid; minus one is none."},
    "depression_depth_m": {"title": "Depression depth below spill surface", "units": "metres"},
    "lake_id": {"title": "Solved lake-node identifier", "units": "category, negative is none",
        "note": "Pool's lowest native cell (row * width + column), with equal heights tied by smallest cell index. Zero is valid; minus one is none. Separate from internal hierarchy node indices."},
    "lake_regime_id": {"title": "Lake water-balance regime", "units": "category: 1 open, 2 closed fresh, 3 closed saline, 4 small freshwater lake, 5 seasonal salt pan"},
    "lake_depth_m": {"title": "Solved standing-water depth", "units": "metres"},
    "lake_outlet": {"title": "Solved lake outlet cell", "units": "boolean, 1 outlet"},
    "runoff_annual_mm": {"title": "Annual surface and baseflow runoff", "units": "millimetres per year"},
    "drainage_terrain_delta_m": {"title": "Delivered terrain repair before climate reconciliation; positive fill, negative cut", "units": "m"},
    "drainage_terrain_protected": {"title": "Ground excluded from automatic drainage terrain repair", "units": "boolean"},
    "delta_built_ground": {"title": "Ground a river delta built out into the sea after drainage repair", "units": "boolean"},
    "coastal_deposit_m": {"title": "Ground the sea built after drainage repair: barriers, spits and atoll islands raised from the sea, lagoons behind them", "units": "metres, positive raised"},
    "coastal_deposit_kind": {"title": "What the sea built in each cell", "units": "category: 0 none, 1 barrier, 2 lagoon, 3 inlet, 4 spit, 5 atoll island"},
    "barrier_density": {"title": "Sub-grid barrier-island and lagoon coast on the coast's own sea cells", "units": "0 to 1"},
    "spit_density": {"title": "Sub-grid spit past a coast corner the drift runs off", "units": "0 to 1"},
    "reef_kind": {"title": "Reef field", "units": "category: 0 none, 1 fringing, 2 barrier, 3 bank, 4 atoll"},
    "reef_density": {"title": "Sub-grid reef cover", "units": "0 to 1"},
    "cay_density": {"title": "Sub-grid sand cays on reefs shallower than 10 m", "units": "0 to 1"},
    "coastal_wear_m": {"title": "Change the waves made to the ground: negative where a coast was cut back, positive where a cliff was raised", "units": "metres",
                       "note": "Saved only when coastal erosion ran; imported and drawn coasts are held at 0."},
    "coastal_form_m": {"title": "Ground the sea drowned after drainage repair: valleys cut toward the glacial lowstand and tidal funnels", "units": "metres, negative lowered"},
    "outlet_incision_m": {"title": "Outlets overflowing humid basins cut through their rims after drainage repair", "units": "metres, negative lowered"},
    "hydrology_runoff_source": {"title": "Land contributing local runoff before lake interception", "units": "boolean, 1 contributes",
                                "note": "Sealed runoff model 1 includes built-ground drains; unmarked legacy worlds exclude sealed ground."},
    "sealed_runoff_mask": {"title": "Built land using prompt-drain runoff convention", "units": "boolean",
                           "note": "Model 1 routes liquid less a fixed urban loss, with zero infiltration and vegetation ET. Drain capacity is reported in the hydrology graph's built_ground record, not routed."},
    "sealed_glacier_melt_mm_yr": {"title": "Prescribed glacier melt entering built-ground drains", "units": "millimetres per year",
                                  "note": "Existing degree-day glacier flux; not a finite glacier-stock depletion budget. Zero outside the sealed runoff mask."},
    "sealed_urban_loss_mm_yr": {"title": "Liquid lost on built ground before its drains", "units": "millimetres per year",
                                "note": "A fixed 10% of rain, snowmelt and glacier melt on built ground: surface wetting evaporated after storms and pipe leakage (world/built_ground.py). Zero outside the sealed runoff mask."},
    "runoff_midwinter_mm": {"title": "Midwinter runoff", "units": "millimetres in season"},
    "runoff_spring_mm": {"title": "Spring runoff", "units": "millimetres in season"},
    "runoff_midsummer_mm": {"title": "Midsummer runoff", "units": "millimetres in season"},
    "runoff_autumn_mm": {"title": "Autumn runoff", "units": "millimetres in season"},
    "snowpack_mm": {"title": "End-of-year snow-water storage", "units": "millimetres water equivalent",
                   "note": "Snow model 2 uses a minimum climatological starting store, retains annual snow surplus, and has no storage cap; positive accumulation is not annual equilibrium. Legacy model 1 used ten warm-up years and a 20000 mm cap."},
    "snowpack_initial_mm": {"title": "Minimum climatological initial snow-water storage", "units": "millimetres water equivalent"},
    **{f'surface_liquid_{season}_mm': {
        'title': f'{season.title()} rain and modeled snowmelt before terrestrial losses',
        'units': 'millimetres per year' if season == 'annual' else 'millimetres in season',
        'note': 'Shared degree-day land-snow proxy, integrated over the annual lake footprint for direct liquid input. Excludes glacier melt; not lake ice or energy balance.'}
       for season in ('midwinter', 'spring', 'midsummer', 'autumn', 'annual')},
    **{f'snow_reflection_{season}_fraction': {
        'title': f'{season.title()} mean snow reflection proxy', 'units': 'fraction',
        'note': 'Exact season mean of the 10–200mm snow-water smoothstep under uniform forcing; not measured albedo, snow depth or glacier age.'}
       for season in ('midwinter', 'spring', 'midsummer', 'autumn', 'annual')},
    "snow_accumulation_mm_yr": {"title": "Annual retained snow-water surplus", "units": "millimetres water equivalent per year",
                                "note": "Positive surplus remains in snow storage; glacier conversion, ice flow and accumulation age are not modeled by this field."},
    "snowmelt_fraction": {
        "title": "Snow and glacier melt input divided by annual runoff",
        "units": "nonnegative ratio; may exceed 1",
        "note": "Melt input is measured before interception, infiltration and evapotranspiration losses; this is not a fraction of runoff attributed to melt.",
    },
    "groundwater_storage_mm": {"title": "Equilibrated shallow groundwater storage", "units": "millimetres"},
    **{f"soil_water_{key}_mm": {
        "title": title, "units": "millimetres per year",
        "note": ("Thornthwaite-Mather soil-water balance through the four solved seasons in order, "
                 "a 150 mm bucket per cell that sheds saturated, frozen, tight and built-over "
                 "ground's water, settled to a repeating year (world/soil_water.py); the rivers' "
                 "runoff is its surplus. Priestley-Taylor demand from each season's net radiation "
                 "and temperature, the climate's own; whole millimetres; zero at sea.")}
       for key, title in (("pet", "Potential evapotranspiration"),
                          ("aet", "Actual evapotranspiration from the soil-water balance"),
                          ("deficit", "Water deficit: demand the soil could not meet"),
                          ("surplus", "Water surplus: all the water the land passes to rivers and groundwater"))},
    'groundwater_recharge_mm_yr': {
        'title': 'Annual shallow-groundwater recharge', 'units': 'millimetres per year',
        'note': 'The share of the soil-water surplus that drained through the soil to the shallow groundwater model, before surface routing/source exclusions; not deep aquifer replenishment or lake-seepage return.'},
    'groundwater_baseflow_mm_yr': {
        'title': 'Annual shallow-groundwater baseflow', 'units': 'millimetres per year',
        'note': 'Local shallow groundwater release already included in annual runoff; do not add it to runoff again.'},
    "aquifer_id": {
        "title": "Aquifer body identifier",
        "units": "category, negative is none",
        "categories": "metadata/aquifers.json::aquifers",
    },
    "depth_to_water_m": {"title": "Water-table depth below the surface", "units": "metres"},
    "aquifer_thickness_m": {"title": "Saturated aquifer thickness", "units": "metres"},
    "substrate_permeability": {"title": "Hydrologic substrate permeability", "units": "0 to 1"},
    "permafrost_fraction": {"title": "Seasonal permafrost fraction", "units": "0 to 1"},
    "discharge_mean_m3s": {"title": "Mean annual river discharge", "units": "cubic metres per second"},
    "discharge_min_m3s": {"title": "Minimum seasonal river discharge", "units": "cubic metres per second"},
    "discharge_peak_m3s": {"title": "Peak seasonal river discharge", "units": "cubic metres per second"},
    "discharge_midwinter_m3s": {"title": "Midwinter river discharge", "units": "cubic metres per second"},
    "discharge_spring_m3s": {"title": "Spring river discharge", "units": "cubic metres per second"},
    "discharge_midsummer_m3s": {"title": "Midsummer river discharge", "units": "cubic metres per second"},
    "discharge_autumn_m3s": {"title": "Autumn river discharge", "units": "cubic metres per second"},
    "permanence_index": {"title": "Low-flow to mean-flow permanence", "units": "0 to 1"},
    "channel_regime_id": {"title": "River permanence class", "units": "category: 1 perennial, 2 seasonal, 3 ephemeral"},
    "stream_order": {"title": "Strahler stream order", "units": "integer order"},
    "channel_morphology_id": {"title": "Channel morphology", "units": "category: 1 confined, 2 wandering, 3 meandering, 4 braided, 5 anastomosing"},
    "channel_bed_id": {"title": "Channel bed material", "units": "category: 1 gravel, 2 sand"},
    "channel_width_m": {"title": "Estimated bankfull channel width", "units": "metres"},
    "channel_depth_m": {"title": "Estimated bankfull channel depth", "units": "metres"},
    "floodplain_width_km": {"title": "Estimated active floodplain width", "units": "kilometres"},
    "tidal_range_m": {"title": "Equilibrium tidal range", "units": "metres"},
    "coastal_tidal_range_m": {"title": "Amplified coastal tidal range", "units": "metres"},
    "intertidal_fraction": {"title": "Intertidal cell fraction", "units": "0 to 1"},
    "ice_fraction": {"title": "Annual ice-cover fraction", "units": "0 to 1"},
    "ice_thickness_m": {"title": "Ice-sheet thickness above the ground", "units": "metres",
                        "note": "Nye's plastic profile in from the margin of each body of land ice of 50,000 km2 or more; elevation stays the ground under it (world/ice_sheets.py)."},
    "biome_id": {"title": "Biome identifier", "units": "category"},
    "canopy": {"title": "Vegetation canopy fraction", "units": "0 to 1"},
    "aridity": {"title": "Precipitation divided by the Koppen dry-climate threshold", "units": "dimensionless; larger is wetter"},
    "ridge_evidence": {
        "title": "Mountain-range ridge evidence", "units": "0 to 1",
        "note": "descriptive crest evidence; never edits elevation"},
    "ridge_skeleton_id": {
        "title": "Ridge centerline system identifier",
        "units": "category, zero is none",
        "categories": "metadata/ridge_skeleton.json::systems"},
    "physiographic_region": {
        "title": "Natural physiographic region identifier",
        "units": "category, negative is none",
        "categories": "metadata/physiography.json::regions",
    },
    "lithology_id": {"title": "Effective named rock candidate", "units": "category", "categories": "metadata/geology.json::rocks"},
    "rock_family_id": {"title": "Effective rock family", "units": "category", "categories": "metadata/geology.json::families"},
    "surface_cover_id": {"title": "Surficial deposit cover", "units": "category", "categories": "metadata/geology.json::covers"},
    "present_ice_cover": {"title": "Present ice cover", "units": "boolean", "categories": "metadata/geology.json::ice"},
    "lithology_authored": {"title": "Author-selected bedrock", "units": "boolean", "categories": "metadata/geology.json::authored"},
    "bedrock_id": {"title": "Bedrock parent-material class", "units": "category"},
    "soil_id": {"title": "Terrestrial soil class", "units": "category"},
    "soil_depth_m": {"title": "Estimated soil profile depth", "units": "metres"},
    "soil_fertility": {"title": "Relative soil fertility", "units": "0 to 1"},
    "soil_rockiness": {"title": "Surface rockiness", "units": "0 to 1"},
    "soil_drainage": {"title": "Free-drainage index", "units": "0 to 1"},
    "soil_organic_carbon": {"title": "Relative soil organic carbon", "units": "0 to 1"},
    "surface_crust_age_myr": {"title": "Estimated surface-parent crust age", "units": "million years"},
    "igneous_province_intensity": {
        "title": "Flood-basalt province intensity",
        "units": "relative index, 0 to 2",
    },
    "glacial_intensity": {"title": "Cold-phase glacial legacy", "units": "0 to 1"},
    "glacial_maximum_ice_thickness_m": {"title": "Maximum reconstructed ice thickness", "units": "metres"},
    "glacial_ice_flux": {"title": "Normalized palaeo-ice flux", "units": "0 to 1"},
    "glacial_erosion_m": {"title": "Glacial erosion depth", "units": "metres"},
    "glacial_deposition_m": {"title": "Glacial till deposition depth", "units": "metres"},
    "glacial_lake_potential": {"title": "Post-glacial lake potential", "units": "0 to 1"},
    "glacial_lake_density_per_10000_km2": {"title": "Estimated sub-grid glacial lake density", "units": "lakes per 10000 square kilometres"},
    "fjord_density": {"title": "Sub-grid fjord density (1 where the trough is sea)", "units": "0 to 1"},
    "resource_primary_id": {"title": "Dominant geological resource province", "units": "category"},
    "resource_prospectivity": {"title": "Strongest geological prospectivity", "units": "0 to 1"},
    "resource_diversity": {"title": "Deposit families above prospectivity threshold", "units": "count"},
    "resource_development_potential": {"title": "Accessible resource-development potential", "units": "0 to 1"},
    "resource_hydrocarbons": {"title": "Hydrocarbon prospectivity", "units": "0 to 1"},
    "resource_coal": {"title": "Coal prospectivity", "units": "0 to 1"},
    "resource_iron": {"title": "Iron prospectivity", "units": "0 to 1"},
    "resource_banded_iron": {"title": "Banded iron formation prospectivity",
                             "units": "0 to 1"},
    "resource_copper": {"title": "Copper and base-metal prospectivity", "units": "0 to 1"},
    "resource_precious": {"title": "Precious-metal prospectivity", "units": "0 to 1"},
    "resource_evaporites": {"title": "Salt and evaporite prospectivity", "units": "0 to 1"},
    "resource_strategic": {"title": "Strategic-mineral prospectivity", "units": "0 to 1"},
    "resource_geothermal": {"title": "Geothermal prospectivity", "units": "0 to 1"},
    "resource_uranium": {"title": "Uranium prospectivity", "units": "0 to 1"},
    "resource_lithium": {"title": "Lithium brine and pegmatite prospectivity", "units": "0 to 1"},
    "resource_rare_earths": {"title": "Rare-earth prospectivity", "units": "0 to 1"},
    "resource_bauxite": {"title": "Bauxite laterite prospectivity", "units": "0 to 1"},
    "resource_phosphate": {"title": "Phosphate prospectivity", "units": "0 to 1"},
    "resource_diamonds": {"title": "Diamond (kimberlite) prospectivity", "units": "0 to 1"},
    "resource_offshore_hydrocarbons": {"title": "Offshore oil and gas prospectivity (shelf sea)",
                                       "units": "0 to 1"},
    "suitability": {"title": "Settlement suitability", "units": "0 to 1"},
    "realm": {"title": "Realm assignment", "units": "category, negative is wilderness"},
    "realm_growth_km": {"title": "How far its realm had grown to take this ground (-1 outside every realm)",
                       "units": "kilometres of travel from the realm's seat"},
    "fantasy_id": {"title": "Fantasy-region identifier", "units": "category"},
    "fantasy_intensity": {"title": "Fantasy influence intensity", "units": "0 to 1"},
    "ground_surface": {"title": "Described desert ground (1 gypsum, 2 quartz, 3 golden, "
                                "4 red, 5 basalt, 6 salt, 7 stony; 0 none)",
                       "units": "category"},
    "dune_type_id": {"title": "Dune field type (1 barchan, 2 transverse, 3 linear, 4 star, "
                              "5 parabolic, 6 coastal dune belt; 0 no dune field)",
                     "units": "category",
                     "note": "Derived from seasonal winds (Fryberger drift potential and the modes of the "
                             "sand rose), sand supply and plant cover (world/dune_fields.py); a cell's "
                             "dominant dune pattern, not single dunes. A coastal dune belt (6) is a feature "
                             "of the cell's coastline, narrower than the cell."},
    "dune_drift_deg": {"title": "Resultant sand drift direction over a dune field",
                       "units": "degrees clockwise from north, toward which sand moves; -1 outside dune fields",
                       "note": "Fryberger resultant drift direction of the solved seasons' winds as the "
                               "weather wanders; onshore drift on a coastal dune belt."},
    "dune_sand_thickness_m": {"title": "Equivalent sand thickness of a dune field",
                              "units": "metres of sand spread flat; 0 outside dune fields",
                              "note": "From the sand supply and how the net drift slackens downwind "
                                      "(world/dune_fields.py); an estimate, not a sediment budget."},
    "dune_height_m": {"title": "Typical dune height over a dune field",
                      "units": "metres crest above the dune floor; 0 outside dune fields",
                      "note": "The equivalent sand thickness over each dune form's cross-section and "
                              "spacing (world/dune_fields.HEIGHT_PER_SAND_M)."},
    "geologic_terrane_id": {"title": "Deep-time terrane identifier", "units": "category"},
    "bio_realm": {"title": "Realm of wild life (biogeographic_realms.json; -1 at sea)",
                  "units": "category, negative is sea"},
    "geologic_crust_age_myr": {"title": "Crust age", "units": "million years"},
    "geologic_crust_thickness_km": {"title": "Crust thickness", "units": "kilometres"},
    "geologic_event_mask": {"title": "Kinds of event the deep-time crust went through",
                            "units": "bit field, bit n set for event n (world/geologic_history.py)",
                            "note": "Read as ore belts: suture, collision, arc, rift, plume (ORE_BELTS)."},
    "geologic_shelf_sea_myr": {"title": "Time the deep-time crust lay under a shallow sea",
                               "units": "million years"},
    "geologic_warm_shelf_myr": {"title": "Time the deep-time crust lay under a warm shallow sea",
                                "units": "million years",
                                "note": "Seas of 20 C and more, where limestone is laid down."},
}

CATEGORICAL_FIELDS = {
    "plate_id", "boundary_type", "biome_id", "realm", "fantasy_id",
    "geologic_terrane_id", "geologic_event_mask", "bedrock_id", "soil_id", "lithology_id", "rock_family_id", "surface_cover_id",
    "resource_primary_id", "resource_diversity",
    "drainage_basin_id", "depression_id", "lake_id", "lake_regime_id",
    "channel_regime_id", "stream_order", "channel_morphology_id", "channel_bed_id", "aquifer_id",
    "physiographic_region", "ridge_skeleton_id", "ground_surface", "bio_realm", "dune_type_id",
    "landmass_id",
}
BOOLEAN_FIELDS = {
    "land", "continental_crust", "is_river", "lake", "salt_pan",
    "lake_outlet", "present_ice_cover", "lithology_authored", "hydrology_runoff_source", "drainage_terrain_protected", "sealed_runoff_mask",
    "delta_built_ground",
}

# Version 1 describes the complete generation archive, not the optional export
# bundle. An unversioned archive remains readable as legacy; absence must never
# be used to downgrade a declared v1 archive to the legacy contract.
ARCHIVE_SCHEMA_VERSION = 2
SCALAR_FIELDS = {
    'sealed_runoff_schema': ((), 'version', 'integer'),
    'surface_liquid_schema': ((), 'version', 'integer'),
    'erosion_flow_model_version': ((), 'version', 'integer'),
    'terrain_slope_schema': ((), 'version', 'integer'),
    'hydrology_conditioning_schema': ((), 'version', 'integer'),
    'snow_reflection_model_version': ((), 'version', 'integer'),
    "archive_schema_version": ((), "version", "integer"),
    "drainage_terrain_schema": ((), "version", "integer"),
    "lake_routing_schema": ((), "version", "integer"),
    "climate_coupling_schema": ((), "version", "integer"),
    "seasonal_frame_version": ((), "version", "integer"),
    "lithology_model_version": ((), "version", "integer"),
    "groundwater_model_version": ((), "version", "integer"),
    'groundwater_flux_schema': ((), 'version', 'integer'),
    "snow_model_version": ((), "version", "integer"),
    "soil_water_model_version": ((), "version", "integer"),
    "soil_water_capacity_mm": ((1,), "mm", "real"),
    "moisture_provenance_schema": ((1,), "version", "integer"),
    "ridge_skeleton_schema": ((1,), "version", "integer"),
    # Saved only by a fixed-light build (orbit.saved_illumination reads them).
    "illumination_model_version": ((1,), "version", "integer"),
    "illumination_fixed": ((1,), "flag", "integer"),
    "substellar_lat_deg": ((1,), "degrees", "real"),
    "substellar_lon_deg": ((1,), "degrees", "real"),
    "orbital_obliquity_deg": ((1,), "degrees", "real"),
    "orbital_eccentricity": ((1,), "fraction", "real"),
    "orbital_precession_deg": ((1,), "degrees", "real"),
    "orbital_distance_au": ((1,), "AU", "real"),
    "annual_mean_stellar_flux_wm2": ((1,), "W/m2", "real"),
    "geologic_foundation_age_myr": ((1,), "Myr", "real"),
}
EXTRA_GRID_FIELDS = {
    "signature_base_biome": ("category", "integer"),
    "signature_base_canopy": ("fraction", "real"),
    "precip_ocean_source_mm": ("mm/year", "real"),
    "precip_recycled_source_mm": ("mm/year", "real"),
    "precip_unresolved_source_mm": ("mm/year", "real"),
    "moisture_unresolved_fraction": ("fraction", "real"),
    "ocean_evaporation_mm": ("mm/year", "real"),
    "land_evapotranspiration_mm": ("mm/year", "real"),
    "evaporation_annual_mm": ("mm/year", "real"),
    "farming_potential": ("fraction", "real"),
    "farming_origin": ("category, negative is none", "integer"),
    "wild_crop_count": ("count", "integer"),
}
SEASONAL_UNITS = {
    "temperature": "degC", "pressure": "hPa modeled sea-level pressure anomaly; not absolute pressure",
    "wind_u": "m/s", "wind_v": "m/s", "precip_raw": "raw solver rainfall before annual scaling",
}
SEASONAL_FIELDS = {
    f"season_{season}_{field}": units
    for season in ("midwinter", "spring", "midsummer", "autumn")
    for field, units in SEASONAL_UNITS.items()
}
#: Each season's air at the end of its moisture solve, by source tracer, at
#: the seasonal frames' half resolution (climate.moisture_state_frames).
MOISTURE_STATE_FIELDS = {
    f"season_{season}_moisture_{tracer}":
        "column moisture proxy left by the season's solve (solver units)"
    for season in ("midwinter", "spring", "midsummer", "autumn")
    for tracer in ("ocean", "recycled")
}
#: Each season's soil-water balance at the seasonal frames' half resolution
#: (world/soil_water.py): whole millimetres over the season, and the store in
#: 250ths of field capacity.
SOIL_WATER_SEASONAL_FIELDS = {
    f"soil_water_{season}_{quantity}": units
    for season in ("midwinter", "spring", "midsummer", "autumn")
    for quantity, units in (("aet_mm", "mm in season"), ("deficit_mm", "mm in season"),
                            ("surplus_mm", "mm in season"),
                            ("storage", "250ths of field capacity, season mean"))
}
GEOLOGIC_FIELDS = frozenset({
    "geologic_terrane_id", "geologic_crust_age_myr",
    "geologic_crust_thickness_km", "geologic_foundation_age_myr",
})
#: What the kept era's crust remembered, saved beside the geologic fields when
#: its history kept a record (world/geologic_history.py FOUNDATION_RECORD).
GEOLOGIC_RECORD_FIELDS = frozenset({
    "geologic_event_mask", "geologic_shelf_sea_myr", "geologic_warm_shelf_myr",
})
DUNE_FIELDS = frozenset({"dune_type_id", "dune_drift_deg"})
#: Sand thickness and dune height, saved with the dune fields since dune model 2.
DUNE_SIZE_FIELDS = frozenset({"dune_sand_thickness_m", "dune_height_m"})
OPTIONAL_FIELDS = GEOLOGIC_FIELDS | GEOLOGIC_RECORD_FIELDS | DUNE_FIELDS | DUNE_SIZE_FIELDS | set(MOISTURE_STATE_FIELDS) | {
    "ground_surface", "lithology_authored", "delta_built_ground", "coastal_form_m", "outlet_incision_m", "bio_realm",
    "ice_thickness_m", "coastal_wear_m", "coastal_deposit_m", "coastal_deposit_kind",
    "barrier_density", "spit_density", "reef_kind", "reef_density", "cay_density",
    # Saved from Delta V13 on; a world made before it updates to get it.
    "landmass_id",
    # The modern resource families, saved from Delta V14 on.
    "resource_uranium", "resource_lithium", "resource_rare_earths", "resource_bauxite",
    "resource_phosphate", "resource_diamonds", "resource_offshore_hydrocarbons"}
# Frozen for v1. Adding a new optional export must not invalidate older v1
# worlds. A changed required set needs a new archive version and reader branch.
REQUIRED_V1_FIELDS = frozenset("""
annual_mean_stellar_flux_wm2 aquifer_id aquifer_thickness_m archive_schema_version aridity
bedrock_id biome_id boundary_intensity boundary_type canopy channel_depth_m
channel_morphology_id channel_regime_id channel_width_m coastal_tidal_range_m continental_crust
current_u current_v depression_depth_m depression_id depth_to_water_m discharge_autumn_m3s
discharge_mean_m3s discharge_midsummer_m3s discharge_midwinter_m3s discharge_min_m3s
discharge_peak_m3s discharge_spring_m3s drainage_basin_id drainage_km2 elevation
evaporation_annual_mm fantasy_id fantasy_intensity farming_origin farming_potential
floodplain_width_km flow_angle_rad flow_fraction_a flow_fraction_b flow_receiver_a
flow_receiver_b glacial_deposition_m glacial_erosion_m glacial_ice_flux glacial_intensity
glacial_lake_density_per_10000_km2 glacial_lake_potential glacial_maximum_ice_thickness_m
groundwater_storage_mm hydrology_filled_elevation_m hydrology_routing_elevation_m ice_fraction
igneous_province_intensity intertidal_fraction is_river lake lake_depth_m lake_id lake_outlet
lake_regime_id land land_evapotranspiration_mm lithology_id lithology_model_version
moisture_provenance_schema moisture_unresolved_fraction ocean_evaporation_mm orbital_distance_au
orbital_eccentricity orbital_obliquity_deg orbital_precession_deg permafrost_fraction
permanence_index physiographic_region plate_id plate_velocity_east plate_velocity_north
precip_annual precip_ocean_source_mm precip_recycled_source_mm precip_unresolved_source_mm
present_ice_cover realm realm_growth_km resource_banded_iron resource_coal resource_copper
resource_development_potential resource_diversity resource_evaporites resource_geothermal
resource_hydrocarbons resource_iron resource_precious resource_primary_id resource_prospectivity
resource_strategic ridge_evidence ridge_skeleton_id ridge_skeleton_schema rock_family_id
runoff_annual_mm runoff_autumn_mm runoff_midsummer_mm runoff_midwinter_mm runoff_spring_mm
salt_pan season_autumn_precip_raw season_autumn_pressure season_autumn_temperature
season_autumn_wind_u season_autumn_wind_v season_midsummer_precip_raw season_midsummer_pressure
season_midsummer_temperature season_midsummer_wind_u season_midsummer_wind_v
season_midwinter_precip_raw season_midwinter_pressure season_midwinter_temperature
season_midwinter_wind_u season_midwinter_wind_v season_spring_precip_raw season_spring_pressure
season_spring_temperature season_spring_wind_u season_spring_wind_v snowmelt_fraction
snowpack_mm soil_depth_m soil_drainage soil_fertility soil_id soil_organic_carbon soil_rockiness
sst_anomaly stream_order substrate_permeability suitability surface_cover_id
surface_crust_age_myr temp_annual temp_coldest temp_warmest tidal_range_m wild_crop_count wind_u
wind_v
""".split())
REQUIRED_V1_COMPANIONS = (
    "moisture_provenance.json", "hydrology_graph.json",
    "tectonic_provenance.json", "orbital_forcing.json",
)
REQUIRED_V2_FIELDS = REQUIRED_V1_FIELDS | {"climate_coupling_schema"}
REQUIRED_V2_COMPANIONS = REQUIRED_V1_COMPANIONS + ("climate_coupling.json",)


# Monthly observations use -9999 on cells with no record. Four uint64 words
# record the actual 16-by-16 shoreline locations within a model cell.
OBSERVED_FIELDS = {
    "observed_temp_monthly": (12, "degC", "real", -3350, 3204, -9999),
    "observed_precip_monthly": (12, "mm/month", "real", 0, 6554, -9999),
    "observed_lake_subcells": (4, "64 shoreline bits", "uint64", None, None, None),
    "observed_lake_fraction": (0, "fraction", "real", 0, 1, None),
    "observed_shore_id": (0, "lake catalogue index", "integer", 0, 65535, None),
    "observed_river_name_id": (0, "river catalogue index", "integer", 0, 65535, None),
    "observed_land_cover": (0, "IGBP class", "integer", 0, 17, 255),
    "observed_koppen": (0, "Köppen class", "integer", -1, 30, None),
}


def storage_contract(name: str, shape: tuple[int, int]) -> dict | None:
    """Describe shape/type/units without guessing the meaning of unknown data."""
    if name in OBSERVED_FIELDS:
        layers, units, kind, low, high, missing = OBSERVED_FIELDS[name]
        return {"shape": (layers, *shape) if layers else shape, "units": units, "kind": kind,
                "minimum": low, "maximum": high, "missing": missing}
    if name in SCALAR_FIELDS:
        dimensions, units, kind = SCALAR_FIELDS[name]
        return {"shape": dimensions, "units": units, "kind": kind}
    if name in SEASONAL_FIELDS or name in MOISTURE_STATE_FIELDS or name in SOIL_WATER_SEASONAL_FIELDS:
        from .grid_sampling import compact_shape
        dimensions = compact_shape(shape)
        units = (SEASONAL_FIELDS.get(name) or MOISTURE_STATE_FIELDS.get(name)
                 or SOIL_WATER_SEASONAL_FIELDS[name])
        return {"shape": dimensions, "units": units, "kind": "real"}
    if name in EXTRA_GRID_FIELDS:
        units, kind = EXTRA_GRID_FIELDS[name]
    elif name in FIELD_METADATA:
        units = FIELD_METADATA[name]["units"]
        kind = ("boolean" if name in BOOLEAN_FIELDS else "integer"
                if name in CATEGORICAL_FIELDS or name.startswith("flow_receiver_")
                or name == "channel_receiver"
                else "real")
    else:
        return None
    return {"shape": shape, "units": units, "kind": kind}


def category_bounds() -> dict[str, tuple[int, int | None]]:
    """Use the same category tables as the simulation and its readers."""
    from .biomes import BIOME_NAMES
    from .hydrology import CHANNEL_BED_IDS, CHANNEL_MORPHOLOGY_IDS, CHANNEL_REGIME_NAMES, LAKE_REGIME_NAMES
    from .lithology import ROCKS, FAMILIES, COVERS
    from .resources import RESOURCE_NAMES
    from .surface import BEDROCK_NAMES, SOIL_NAMES
    from .dune_fields import DUNE_TYPES
    bounds = {name: (-1, None) for name in CATEGORICAL_FIELDS}
    for name, size in {
        "biome_id": len(BIOME_NAMES), "boundary_type": 7,
        "bedrock_id": len(BEDROCK_NAMES), "soil_id": len(SOIL_NAMES),
        "lithology_id": len(ROCKS), "rock_family_id": len(FAMILIES),
        "surface_cover_id": len(COVERS), "resource_primary_id": len(RESOURCE_NAMES),
        "lake_regime_id": len(LAKE_REGIME_NAMES),
        "channel_regime_id": len(CHANNEL_REGIME_NAMES),
        "channel_morphology_id": len(CHANNEL_MORPHOLOGY_IDS),
        "channel_bed_id": len(CHANNEL_BED_IDS),
        "ground_surface": 8,
        "dune_type_id": len(DUNE_TYPES),
    }.items():
        bounds[name] = (0, size - 1)
    for name in ("plate_id", "resource_diversity", "stream_order", "ridge_skeleton_id", "wild_crop_count",
                 "landmass_id"):
        bounds[name] = (0, None)
    bounds["farming_origin"] = (-1, None)
    return bounds

"""Explicit numeric setup instructions, offered for review before application."""
from __future__ import annotations

import math
import re

from .brief_units import convert, labels, pattern as unit_pattern

# field, names, expected unit, readable example. Counts require no unit.
SPECS = (
    ('radius_km', ('planet radius','world radius','radius'), 'km', 'planet radius 7000 km'),
    ('gravity', ('surface gravity','gravity'), 'm/s²', 'gravity 12 m/s²'),
    ('day_length_hours', ('day length','rotation period','day lasts'), 'hours', 'day length 30 hours'),
    ('year_length_days', ('year length','year lasts','year of'), 'days', 'year length 600 days'),
    ('surface_pressure_bar', ('surface pressure','atmospheric pressure','air pressure'), 'bar', 'air pressure 1.5 bar'),
    ('ocean_salinity_ppt', ('ocean salinity','sea salinity','salinity'), 'ppt', 'ocean salinity 40 ppt'),
    ('moon_mass_lunar', ('moon mass','lunar mass'), 'lunar masses', 'moon mass 2 lunar masses'),
    ('moon_distance_km', ('moon distance','lunar distance'), 'km', 'moon distance 400000 km'),
    ('orbital_distance_au', ('orbital distance','orbit distance'), 'AU', 'orbital distance 1.2 AU'),
    ('orbital_eccentricity', ('orbital eccentricity','eccentricity'), '', 'eccentricity 0.2'),
    ('atmospheric_greenhouse_c', ('greenhouse warming','greenhouse offset'), '°C', 'greenhouse warming 5 °C'),
    ('target_land_fraction', ('land coverage','land cover'), '%', 'land coverage 40%'),
    ('n_plates', ('tectonic plates','plate count','plates'), '', 'plate count 24'),
    ('n_hotspots', ('hotspot count','volcanic hotspots','hotspots'), '', 'hotspot count 12'),
    ('max_orogeny_m', ('mountain belt height','maximum mountain uplift'), 'm', 'mountain belt height 7000 m'),
    ('continental_base_m', ('continental platform height','continental base height'), 'm', 'continental platform height 600 m'),
    ('continental_relief_m', ('interior relief','continental roughness'), 'm', 'interior relief 1200 m'),
    ('oceanic_relief_m', ('seafloor roughness','ocean floor roughness'), 'm', 'seafloor roughness 400 m'),
    ('trench_depth_m', ('trench depth','deepest trench depth'), 'm', 'trench depth 9000 m'),
    ('ridge_height_m', ('ocean ridge height','seafloor ridge height'), 'm', 'ocean ridge height 2000 m'),
    ('coastal_erosion', ('coastal erosion','wave erosion'), '', 'coastal erosion 1.2'),
    ('coastal_deposition', ('coastal deposition','coastal sand growth'), '', 'coastal deposition 1.5'),
    ('resource_abundance', ('resource abundance','mineral abundance'), '', 'resource abundance 1.8'),
    ('soil_profile_depth_m', ('soil depth','soil profile depth'), 'm', 'soil depth 3 m'),
    ('treeline_base_m', ('equatorial treeline','treeline height'), 'm', 'equatorial treeline 4500 m'),
    ('n_towns', ('town count','generated towns'), '', 'town count 300'),
    ('n_cradles', ('founding hearths','civilization cradles','civilisation cradles'), '', 'founding hearths 8'),
    ('town_min_separation_km', ('minimum town spacing','town spacing'), 'km', 'town spacing 150 km'),
    ('realm_reach_km', ('realm reach','realm travel reach'), 'km', 'realm reach 2500 km'),
    ('star_mass_solar', ('stellar mass','star mass'), 'solar masses', 'star mass 0.8 solar masses'),
    ('star_luminosity_solar', ('stellar luminosity','star luminosity'), 'solar luminosities', 'star luminosity 1.2 solar luminosities'),
    ('moon_orbital_period_days', ('moon orbital period','lunar orbital period'), 'days', 'moon orbital period 35 days'),
    ('moon_inclination_deg', ('moon inclination','lunar inclination'), '°', 'moon inclination 12 degrees'),
    ('tidal_amplification', ('tidal amplification','tidal strength'), '', 'tidal amplification 1.5'),
    ('max_tidal_range_m', ('maximum tidal range','tidal range cap'), 'm', 'maximum tidal range 25 m'),
    ('glacial_sea_level_drop_m', ('glacial sea level drop','ice age sea level drop'), 'm', 'glacial sea level drop 120 m'),
    ('n_microcontinents', ('microcontinent count','microcontinents'), '', 'microcontinent count 16'),
    ('n_igneous_provinces', ('flood basalt province count','igneous province count'), '', 'igneous province count 5'),
    ('igneous_province_height_m', ('flood basalt height','igneous province height'), 'm', 'flood basalt height 1500 m'),
    ('igneous_province_km', ('flood basalt radius','igneous province radius'), 'km', 'flood basalt radius 900 km'),
    ('hotspot_chain_length', ('hotspot chain length','hotspot chain islands'), '', 'hotspot chain length 20'),
    ('coast_raggedness', ('coast roughness','coast raggedness'), '', 'coast roughness 1.4'),
    ('craton_max_latitude_deg', ('maximum craton latitude','craton latitude limit'), '°', 'maximum craton latitude 65 degrees'),
    ('range_spacing_km', ('mountain range spacing','range spacing'), 'km', 'mountain range spacing 90 km'),
    ('range_relief_share', ('mountain valley share','range relief share'), '%', 'mountain valley share 60%'),
    ('dissection_m', ('valley dissection','valley incision depth'), 'm', 'valley dissection 2400 m'),
    ('n_interior_basins', ('interior basin count','interior basins'), '', 'interior basin count 8'),
    ('interior_basin_flood_chance', ('basin flooding chance','basin flood chance'), '%', 'basin flooding chance 30%'),
    ('rift_shoulder_m', ('rift shoulder height','rift flank height'), 'm', 'rift shoulder height 1400 m'),
    ('rift_floor_m', ('rift floor elevation','rift valley floor elevation'), 'm', 'rift floor elevation -3000 m'),
    ('coastal_transition_km', ('coastal transition width','coastal plain transition'), 'km', 'coastal transition width 180 km'),
    ('floodplain_development', ('floodplain development','floodplain width scale'), '', 'floodplain development 1.6'),
    ('channel_meander_scale', ('river meander strength','channel meander strength'), '', 'river meander strength 1.8'),
    ('channel_braiding_threshold', ('river braiding threshold','channel braiding threshold'), '', 'river braiding threshold 0.5'),
    ('sediment_supply_scale', ('sediment supply','river sediment supply'), '', 'sediment supply 1.5'),
    ('bank_cohesion_scale', ('river bank cohesion','bank cohesion'), '', 'bank cohesion 1.4'),
    ('runoff_infiltration_scale', ('runoff infiltration','ground infiltration'), '', 'runoff infiltration 1.2'),
    ('groundwater_baseflow_fraction', ('groundwater return share','baseflow return share'), '%', 'groundwater return share 75%'),
    ('vegetation_interception_max', ('canopy interception','vegetation interception'), '%', 'canopy interception 20%'),
    ('lake_evaporation_scale', ('lake evaporation','lake evaporation scale'), '', 'lake evaporation 1.2'),
    ('lake_seepage_mm_yr', ('lake seepage','lake bed leakage'), 'mm/year', 'lake seepage 120 mm/year'),
    ('lake_min_depth_m', ('minimum lake depth','lake depth threshold'), 'm', 'minimum lake depth 40 m'),
    ('river_threshold_km2', ('river drainage threshold','minimum river drainage area'), 'km²', 'river drainage threshold 12000 km²'),
    ('hydro_breach_max_depth_m', ('maximum drainage breach depth','drainage breach depth'), 'm', 'maximum drainage breach depth 100 m'),
    ('forest_cover', ('forest density','forest cover multiplier'), '', 'forest density 1.5'),
    ('wetland_cover', ('wetland density','wetland cover multiplier'), '', 'wetland density 1.5'),
    ('glacial_history_strength', ('glacial history strength','ice age imprint'), '', 'glacial history strength 1.5'),
    ('glacial_sheet_reach_km', ('ice sheet reach','glacial sheet reach'), 'km', 'ice sheet reach 2600 km'),
    ('glacial_max_erosion_m', ('glacial erosion ceiling','maximum glacial erosion'), 'm', 'glacial erosion ceiling 250 m'),
    ('glacial_max_cooling_c', ('ice age cooling','glacial cooling'), '°C', 'ice age cooling 9 °C'),
    ('glacial_fjord_depth_m', ('fjord carving depth','glacial fjord depth'), 'm', 'fjord carving depth 800 m'),
    ('landscape_erosional_age_myr', ('drainage age','landscape erosion age'), 'Myr', 'drainage age 40 Myr'),
    ('resource_mountain_bias', ('mountain resource bias','highland mineral bias'), '', 'mountain resource bias 1.2'),
    ('resource_min_prospectivity', ('minimum resource prospectivity','resource prospectivity threshold'), '%', 'minimum resource prospectivity 30%'),
    ('solar_constant', ('stellar irradiance','solar constant'), 'W/m²', 'stellar irradiance 1400 W/m²'),
    ('periapsis_phase_deg', ('periapsis phase','closest approach phase'), '°', 'periapsis phase 90 degrees'),
    ('substellar_lat_deg', ('substellar latitude','star facing latitude'), '°', 'substellar latitude 20 degrees'),
    ('substellar_lon_deg', ('substellar longitude','star facing longitude'), '°', 'substellar longitude -60 degrees'),
    ('target_ice_fraction', ('target ice coverage','target ice cover'), '%', 'target ice coverage 20%'),
    ('n_cratons', ('craton count','continental nuclei'), '', 'craton count 18'),
    ('n_assemblies', ('continent assembly count','craton assembly count'), '', 'continent assembly count 6'),
    ('lone_craton_chance', ('lone craton chance','isolated craton chance'), '%', 'lone craton chance 40%'),
    ('craton_radius_km', ('craton radius','continental nucleus radius'), 'km', 'craton radius 1800 km'),
    ('continental_crust_fraction', ('continental crust coverage','continental crust share'), '%', 'continental crust coverage 45%'),
    ('continent_zone_gap_km', ('continent zone gap','ocean gap between zones'), 'km', 'continent zone gap 1400 km'),
    ('equator_sst_c', ('equatorial sea temperature','equator sea temperature'), '°C', 'equatorial sea temperature 28 °C'),
    ('polar_sst_c', ('polar sea temperature','polar ocean temperature'), '°C', 'polar sea temperature -12 °C'),
    ('lapse_rate_c_per_km', ('temperature lapse rate','altitude cooling rate'), '°C/km', 'temperature lapse rate 6 °C/km'),
    ('max_seasonal_swing_c', ('maximum seasonal swing','seasonal temperature cap'), '°C', 'maximum seasonal swing 40 °C'),
    ('hadley_edge_deg', ('Hadley cell edge','Hadley edge latitude'), '°', 'Hadley cell edge 30 degrees'),
    ('itcz_shift_deg', ('rain belt migration','ITCZ migration'), '°', 'rain belt migration 12 degrees'),
    ('thermal_pressure_gain', ('monsoon pressure strength','thermal pressure gain'), '', 'monsoon pressure strength 0.6'),
    ('max_wind_ms', ('maximum wind speed','wind speed cap'), 'm/s', 'maximum wind speed 40 m/s'),
    ('orographic_gain', ('orographic rain strength','mountain rainfall gain'), '', 'orographic rain strength 3.5'),
    ('global_mean_precip_mm', ('global annual rainfall','planetary rainfall budget'), 'mm/year', 'global annual rainfall 1300 mm/year'),
    ('glacier_melt_mm_yr', ('glacier meltwater','inherited ice meltwater'), 'mm/year', 'glacier meltwater 400 mm/year'),
    ('fluvial_erosion_scale', ('river erosion strength','fluvial erosion strength'), '', 'river erosion strength 1.4'),
    ('hillslope_diffusion_scale', ('hillslope creep strength','slope diffusion strength'), '', 'hillslope creep strength 0.8'),
    ('delta_min_drainage_km2', ('delta drainage threshold','minimum delta drainage'), 'km²', 'delta drainage threshold 90000 km²'),
    ('lake_min_area_km2', ('substantial lake area threshold','large lake area threshold'), 'km²', 'substantial lake area threshold 8000 km²'),
    ('primary_ridge_count', ('primary ridge count','spreading system count'), '', 'primary ridge count 5'),
    ('plate_motion_coherence', ('plate motion coherence','coherent plate motion'), '%', 'plate motion coherence 80%'),
    ('plate_motion_twist', ('plate motion twist','plate rotation share'), '%', 'plate motion twist 20%'),
    ('ridge_anchor_separation_deg', ('ridge anchor separation','spreading system separation'), '°', 'ridge anchor separation 45 degrees'),
    ('rift_flood_share', ('rift flooding share','flooded rift share'), '%', 'rift flooding share 40%'),
    ('rift_segment_share', ('rift graben share','rift trough share'), '%', 'rift graben share 60%'),
    ('rift_sill_uplift_m', ('rift sill uplift','rift sill height'), 'm', 'rift sill uplift 500 m'),
    ('land_break_m', ('lowland coast detail height','low coast detail amplitude'), 'm', 'lowland coast detail height 300 m'),
    ('land_break_reach_km', ('lowland coast detail reach','low coast inland reach'), 'km', 'lowland coast detail reach 200 km'),
    ('land_break_relief_m', ('lowland coast detail ceiling','low coast elevation ceiling'), 'm', 'lowland coast detail ceiling 450 m'),
    ('active_margin_transition_km', ('active margin width','active coast transition'), 'km', 'active margin width 100 km'),
    ('ferrel_edge_deg', ('Ferrel cell edge','subpolar low latitude'), '°', 'Ferrel cell edge 65 degrees'),
    ('desert_min_area_km2', ('minimum desert area','desert area threshold'), 'km²', 'minimum desert area 50000 km²'),
    ('hydro_micro_depression_area_km2', ('small basin fill area','micro depression area threshold'), 'km²', 'small basin fill area 2000 km²'),
    ('hydro_micro_depression_depth_m', ('small basin fill depth','micro depression depth threshold'), 'm', 'small basin fill depth 30 m'),
    ('river_perennial_min_fraction', ('perennial river low flow share','perennial low flow fraction'), '%', 'perennial river low flow share 15%'),
    ('lake_closed_salinity_aridity', ('closed lake salinity aridity','salt lake aridity threshold'), '', 'closed lake salinity aridity 0.5'),
    ('glacial_max_deposition_m', ('glacial deposition ceiling','maximum glacial deposition'), 'm', 'glacial deposition ceiling 90 m'),
    ('glacial_lake_density', ('glacial lake density','ice age lake density'), '', 'glacial lake density 1.5'),
    ('n_secondary', ('secondary settlement centres','secondary settlement centers'), '', 'secondary settlement centres 20'),
    ('n_minor_realms', ('minor realm count','minor polity count'), '', 'minor realm count 12'),
    ('wilderness_share', ('unclaimed land share','wilderness land share'), '%', 'unclaimed land share 35%'),
    ('port_share', ('sheltered port share','port selection share'), '%', 'sheltered port share 60%'),
    ('settled_landmass_min_km2', ('minimum settled landmass area','settled landmass area threshold'), 'km²', 'minimum settled landmass area 1200000 km²'),
    ('atlas_lake_shore_detail', ('lake shore detail','lake shoreline irregularity'), '%', 'lake shore detail 30%'),
    ('erosion_passes', ('erosion passes','erosion rounds'), '', 'erosion passes 3'),
    ('biome_smoothing_passes', ('biome smoothing passes','biome smoothing rounds'), '', 'biome smoothing passes 2'),
    ('river_convergence_min', ('river convergence threshold','minimum river convergence'), '', 'river convergence threshold 3'),
    ('hydro_depression_epsilon_m', ('drainage flat relief','flat drainage increment'), 'm', 'drainage flat relief 0.5 m'),
    ('hydro_breach_max_length_cells', ('drainage breach cell limit','maximum drainage breach cells'), '', 'drainage breach cell limit 20'),
    ('river_min_mean_discharge_m3s', ('minimum mean river flow','mean river discharge threshold'), 'm³/s', 'minimum mean river flow 5 m³/s'),
    ('river_min_peak_discharge_m3s', ('minimum peak river flow','peak river discharge threshold'), 'm³/s', 'minimum peak river flow 20 m³/s'),
    ('river_perennial_min_discharge_m3s', ('perennial river minimum flow','perennial discharge threshold'), 'm³/s', 'perennial river minimum flow 2 m³/s'),
    ('snowmelt_base_temperature_c', ('snowmelt base temperature','snowmelt temperature threshold'), '°C', 'snowmelt base temperature 1 °C'),
    ('banded_iron_peak_age_myr', ('banded iron peak age','iron formation peak age'), 'Myr', 'banded iron peak age 2500 Myr'),
    ('banded_iron_window_myr', ('banded iron age window','iron formation age window'), 'Myr', 'banded iron age window 800 Myr'),
    ('rift_segment_scale', ('rift segmentation scale','rift segment frequency'), '', 'rift segmentation scale 60'),
    ('interior_basin_lobes', ('interior basin lobes','basin lobe count'), '', 'interior basin lobes 4'),
    ('w_resources', ('resource settlement weight','settlement mineral weight'), '', 'resource settlement weight 0.1'),
    ('road_coarsen', ('political grid coarsening','realm planning grid scale'), '', 'political grid coarsening 4'),
    ('coastal_rise_m_per_km', ('coastal land rise','passive coast land slope'), 'm/km', 'coastal land rise 10 m/km'),
    ('active_margin_rise_m_per_km', ('active coast land rise','active margin land slope'), 'm/km', 'active coast land rise 30 m/km'),
    ('nearshore_depth_m_per_km', ('passive nearshore depth gradient','passive nearshore slope'), 'm/km', 'passive nearshore depth gradient 15 m/km'),
    ('active_nearshore_depth_m_per_km', ('active nearshore depth gradient','active nearshore slope'), 'm/km', 'active nearshore depth gradient 50 m/km'),
    ('rift_sill_floor', ('rift sill depth share','rift sill trough share'), '%', 'rift sill depth share 25%'),
    ('rift_flood_gain', ('rift flooding depth multiplier','failed rift depth gain'), '', 'rift flooding depth multiplier 2'),
    ('name_max_syllables', ('maximum name syllables','name syllable limit'), '', 'maximum name syllables 6'),
    ('name_family_min', ('minimum language families','minimum naming families'), '', 'minimum language families 2'),
    ('name_family_max', ('maximum language families','maximum naming families'), '', 'maximum language families 8'),
    ('plate_junction_repair_passes', ('plate junction repair passes','plate junction repair rounds'), '', 'plate junction repair passes 4'),
    ('hotspot_island_km', ('volcanic island radius','hotspot island radius'), 'km', 'volcanic island radius 80 km'),
    ('hotspot_swell_m', ('hotspot swell height','volcanic chain swell'), 'm', 'hotspot swell height 600 m'),
    ('interior_basin_km', ('interior basin radius','inland basin radius'), 'km', 'interior basin radius 1200 km'),
    ('interior_basin_depth_m', ('interior basin depth','inland basin depth'), 'm', 'interior basin depth 900 m'),
    ('temp_profile_exponent', ('latitude temperature exponent','temperature profile exponent'), '', 'latitude temperature exponent 0.5'),
    ('ice_albedo_cooling_c', ('ice albedo cooling','ice reflection cooling'), '°C', 'ice albedo cooling 6 °C'),
    ('ice_sheet_hold_c', ('ice sheet summer tolerance','inherited ice warmth tolerance'), '°C', 'ice sheet summer tolerance 2 °C'),
    ('ocean_thermal_damping', ('ocean seasonal swing share','ocean temperature swing share'), '%', 'ocean seasonal swing share 25%'),
    ('land_thermal_damping', ('land seasonal swing share','land temperature swing share'), '%', 'land seasonal swing share 35%'),
    ('continentality_gain', ('inland seasonal amplification','continental seasonality gain'), '', 'inland seasonal amplification 1.2'),
    ('heat_transport_passes', ('heat transport passes','meridional heat transport rounds'), '', 'heat transport passes 20'),
    ('itcz_land_boost', ('land rain belt boost','continental rain belt boost'), '', 'land rain belt boost 1.2'),
    ('pressure_smoothing_km', ('pressure smoothing distance','pressure smoothing scale'), 'km', 'pressure smoothing distance 600 km'),
    ('divergence_smoothing_km', ('wind divergence smoothing distance','divergence smoothing scale'), 'km', 'wind divergence smoothing distance 500 km'),
    ('convergence_gain', ('convergence rainfall strength','convergence rain gain'), '', 'convergence rainfall strength 4'),
    ('convective_gain', ('convective rainfall strength','convective rain gain'), '', 'convective rainfall strength 2'),
    ('subsidence_suppression', ('sinking air rain suppression','subsidence rain suppression'), '%', 'sinking air rain suppression 80%'),
    ('land_recycle', ('land rainfall recycling','rainfall recycling share'), '%', 'land rainfall recycling 65%'),
    ('eddy_mixing', ('storm moisture mixing','eddy moisture mixing'), '', 'storm moisture mixing 0.6'),
    ('eddy_length_km', ('storm moisture transport distance','eddy transport distance'), 'km', 'storm moisture transport distance 500 km'),
    ('storm_wander_ms', ('storm track wandering speed','storm meander speed'), 'm/s', 'storm track wandering speed 4 m/s'),
    ('current_sst_gain', ('ocean current temperature influence','current sea temperature limit'), '°C', 'ocean current temperature influence 8 °C'),
    ('evaporation_rate', ('surface evaporation coefficient','surface evaporation rate'), '', 'surface evaporation coefficient 0.06'),
    ('sst_advect_iterations', ('sea temperature advection passes','ocean temperature advection rounds'), '', 'sea temperature advection passes 100'),
    ('groundwater_recession_per_year', ('groundwater drainage rate','aquifer drainage rate'), '1/year', 'groundwater drainage rate 1.5 per year'),
    ('major_river_threshold_km2', ('major river drainage threshold','large river drainage threshold'), 'km²', 'major river drainage threshold 250000 km²'),
    ('delta_max_slope', ('maximum delta slope','delta slope ceiling'), '%', 'maximum delta slope 0.13%'),
    ('delta_max_depth_m', ('maximum delta water depth','delta water depth limit'), 'm', 'maximum delta water depth 300 m'),
    ('delta_reach_km', ('delta fan reach','delta fan length'), 'km', 'delta fan reach 200 km'),
    ('erosion_strength', ('overall erosion strength','combined erosion strength'), '', 'overall erosion strength 1.2'),
    ('w_agriculture', ('agriculture settlement weight','farming settlement weight'), '', 'agriculture settlement weight 0.5'),
    ('w_water', ('freshwater settlement weight','water settlement weight'), '', 'freshwater settlement weight 0.2'),
    ('w_coast', ('coastal settlement weight','coast settlement weight'), '', 'coastal settlement weight 0.2'),
    ('w_terrain', ('terrain settlement weight','terrain suitability weight'), '', 'terrain settlement weight 0.2'),
    ('w_highland', ('highland settlement weight','upland settlement weight'), '', 'highland settlement weight 0.15'),
    ('w_season', ('seasonality settlement weight','seasonal settlement weight'), '', 'seasonality settlement weight 0.1'),
    ('road_max_link_km', ('maximum road link distance','road link distance limit'), 'km', 'maximum road link distance 3000 km'),
    ('road_wall_elev_m', ('road mountain detour height','road detour elevation'), 'm', 'road mountain detour height 4500 m'),
    ('pass_min_elev_m', ('minimum pass elevation','pass elevation threshold'), 'm', 'minimum pass elevation 1000 m'),
    ('pass_min_climb_m', ('minimum pass climb','pass climb threshold'), 'm', 'minimum pass climb 600 m'),
    ('pass_min_separation_km', ('minimum pass spacing','pass spacing'), 'km', 'minimum pass spacing 800 km'),
    ('port_max_coast_km', ('maximum port coast distance','port coast distance limit'), 'km', 'maximum port coast distance 180 km'),
    ('sea_lane_max_km', ('maximum sea lane distance','sea lane distance limit'), 'km', 'maximum sea lane distance 4000 km'),
    ('irrigation_gain', ('desert irrigation strength','river irrigation strength'), '', 'desert irrigation strength 1.2'),
    ('cradle_min_separation_km', ('founding hearth spacing','civilisation cradle spacing'), 'km', 'founding hearth spacing 1600 km'),
    ('interior_basin_depth_spread', ('basin depth variability','interior basin depth spread'), '', 'basin depth variability 0.8'),
    ('interior_basin_aspect_min', ('minimum basin elongation','minimum basin aspect ratio'), '', 'minimum basin elongation 1.5'),
    ('interior_basin_aspect_max', ('maximum basin elongation','maximum basin aspect ratio'), '', 'maximum basin elongation 3'),
    ('treeline_fall_m_per_deg', ('treeline latitude falloff','treeline fall per latitude'), 'm/degree', 'treeline latitude falloff 60 m/degree'),
    ('tropical_wet_floor_mm', ('tropical wetness floor','tropical wet rainfall floor'), 'mm/year', 'tropical wetness floor 800 mm/year'),
    ('temperate_rain_mm', ('temperate rainforest threshold','temperate rainforest rainfall'), 'mm/year', 'temperate rainforest threshold 1800 mm/year'),
    ('savanna_max_precip_mm', ('savanna rainfall ceiling','maximum savanna rainfall'), 'mm/year', 'savanna rainfall ceiling 1900 mm/year'),
    ('koppen_offset_summer_mm', ('summer dominated aridity offset','summer rain aridity offset'), 'mm/year', 'summer dominated aridity offset 300 mm/year'),
    ('koppen_offset_even_mm', ('even rainfall aridity offset','balanced rainfall aridity offset'), 'mm/year', 'even rainfall aridity offset 150 mm/year'),
    ('koppen_offset_winter_mm', ('winter dominated aridity offset','winter rain aridity offset'), 'mm/year', 'winter dominated aridity offset 20 mm/year'),
    ('reef_max_depth_m', ('maximum reef water depth','reef water depth limit'), 'm', 'maximum reef water depth 80 m'),
    ('reef_min_temp_c', ('minimum reef temperature','reef temperature floor'), '°C', 'minimum reef temperature 22 °C'),
    ('shelf_sea_depth_m', ('shelf sea depth threshold','shelf sea depth limit'), 'm', 'shelf sea depth threshold 250 m'),
    ('craton_lobe_reach', ('continental lobe reach','craton lobe reach'), '', 'continental lobe reach 1.4'),
    ('craton_lobe_taper', ('continental lobe taper','craton lobe taper'), '', 'continental lobe taper 0.7'),
    ('craton_gulf_scale', ('continental gulf frequency','craton gulf frequency'), '', 'continental gulf frequency 6'),
    ('craton_shape_spread', ('continental shape variability','craton shape variability'), '', 'continental shape variability 0.5'),
    ('dissection_scale', ('valley detail frequency','dissection frequency'), '', 'valley detail frequency 120'),
    ('land_break_scale', ('lowland coast detail frequency','low coast detail frequency'), '', 'lowland coast detail frequency 150'),
    ('land_break_polar_cap', ('polar coast detail multiplier','polar lowland coast detail'), '', 'polar coast detail multiplier 4'),
    ('interior_basin_wobble', ('basin outline irregularity','inland basin irregularity'), '', 'basin outline irregularity 1.1'),
    ('summit_soft_ceiling_m', ('summit soft ceiling','mountain summit ceiling'), 'm', 'summit soft ceiling 6500 m'),
    ('relief_scale', ('overall relief multiplier','terrain relief multiplier'), '', 'overall relief multiplier 1.2'),
    ('volcanism', ('volcanic relief strength','volcanism multiplier'), '', 'volcanic relief strength 1.3'),
    ('ridge_reach_km', ('ocean ridge influence width','spreading ridge influence reach'), 'km', 'ocean ridge influence width 800 km'),
    ('trench_reach_km', ('ocean trench influence width','subduction trench influence reach'), 'km', 'ocean trench influence width 220 km'),
    ('coastal_plain_m', ('coastal plain height','coastal plain base elevation'), 'm', 'coastal plain height 100 m'),
)
_NUMBER = r'([+-]?(?:\d+(?:\.\d*)?|\.\d+))'
_EXPLICIT_BOUNDS = {
    'equator_sst_c': (-100,100), 'polar_sst_c': (-100,100),
    'delta_min_drainage_km2': (1,100000000), 'lake_min_area_km2': (1,100000000),
    'hotspot_island_km': (1,20000), 'interior_basin_km': (1,30000), 'temp_profile_exponent': (.01,10),
    'ice_albedo_cooling_c': (0,100), 'ocean_thermal_damping': (0,1),
    'land_thermal_damping': (0,1), 'continentality_gain': (0,10),
    'itcz_land_boost': (0,10), 'pressure_smoothing_km': (1,30000),
    'divergence_smoothing_km': (1,30000), 'convergence_gain': (0,100),
    'convective_gain': (0,100), 'subsidence_suppression': (0,1),
    'land_recycle': (0,1), 'eddy_mixing': (0,10), 'eddy_length_km': (1,30000),
    'storm_wander_ms': (0,1000), 'current_sst_gain': (0,100), 'evaporation_rate': (0,1),
    'delta_max_slope': (0,1), 'delta_max_depth_m': (-30000,0),
    'major_river_threshold_km2': (1,100000000), 'delta_reach_km': (1,30000),
    'w_agriculture': (0,10), 'w_water': (0,10), 'w_coast': (0,10),
    'w_terrain': (0,10), 'w_highland': (0,10), 'w_season': (0,10),
    'interior_basin_depth_spread': (0,3),
    'treeline_fall_m_per_deg': (0,500), 'reef_min_temp_c': (-100,100),
    'craton_lobe_reach': (.1,4), 'craton_lobe_taper': (.01,1),
    'craton_gulf_scale': (.1,200), 'craton_shape_spread': (0,2),
    'interior_basin_wobble': (0,3), 'relief_scale': (0,5), 'volcanism': (0,5),
    'ridge_reach_km': (1,30000), 'trench_reach_km': (1,30000),
}


def bounds(field):
    from .config import LIMITS
    low,high = LIMITS.get(field, _EXPLICIT_BOUNDS.get(field,
        (-30000,0) if field=='trench_depth_m' else (0,30000)))
    return (0.0 if field=='target_ice_fraction' else low),high


def matches(text):
    """Return the same (match, table-row) shape as brief._matches, plus limits."""
    from .config import CONFIG
    hits, notes, claims, requests, owned = [], [], [], [], []
    for field, names, unit, example in SPECS:
        name = '(?:' + '|'.join(re.escape(name) for name in names) + ')'
        suffix = r'\s*(?P<unit>' + unit_pattern(unit) + r')(?![\w/^])(?!\s*(?:/|per\b|\^))' if unit else r'(?![\w.])'
        pattern = re.compile(r'\b' + name + r'(?:\s+(?:of|is|at|equals|to))*\s*[:=]?\s*' + _NUMBER + suffix, re.I)
        requests.extend((match,field,names,unit,pattern) for match in pattern.finditer(text))
    # A named feature radius owns its entire phrase, even when invalid or
    # uncertain. The generic planet "radius" alias must not turn its suffix
    # into a second planetary instruction or an unrelated bounds warning.
    for match,field,names,unit,pattern in sorted(requests,key=lambda row:(row[0].start(),-row[0].end())):
        if any(start<=match.start() and match.end()<=end for start,end in owned):
            continue
        owned.append(match.span())
        # A minimum, maximum, hypothetical or negated number is not an exact setting.
        prefix = text[max(0,match.start()-35):match.start()]
        claims.append((match, field))
        if re.search(r'\b(?:no|not|without|avoid|maybe|perhaps|at least|at most)\s*$', prefix, re.I):
            continue
        if re.match(r'\s*(?:to|through|or|[-–—]|±|\+/-|and)\s*[+-]?\d', text[match.end():], re.I):
            notes.append(f'“{match[0]}” begins a range or choice. Use one exact setting here, or a measured range in Limits.')
            continue
        value = convert(float(match[1]), match['unit'] if unit else '', unit,
                        difference=field in {'atmospheric_greenhouse_c','max_seasonal_swing_c','glacial_max_cooling_c',
                            'ice_albedo_cooling_c','ice_sheet_hold_c','current_sst_gain'})
        if field in ('trench_depth_m','delta_max_depth_m'): value = -abs(value)
        integer = isinstance(getattr(CONFIG,field), int)
        low, high = bounds(field)
        if not math.isfinite(value) or not low<=value<=high or integer and not value.is_integer():
            notes.append(f'“{match[0]}” is outside {field.replace("_"," ")} limits ({low:g}–{high:g}); no numeric change was proposed.')
            continue
        value = int(value) if integer else value
        label = f'{names[0].capitalize()}: {value:g}' + ('%' if unit=='%' else f' {unit}' if unit else '')
        if unit == '%': label = f'{names[0].capitalize()}: {value*100:g}%'
        hits.append((match, (pattern.pattern, {field:value}, label)))
    return sorted(hits,key=lambda row:row[0].start()), notes, claims


def vocabulary():
    return [{'phrases':[example], 'sets':field, 'control':'settings-body', 'value':None,
             'reads_as':f'An exact {names[0]} instruction, applied only after review. '
                        + f'Allowed instruction values: {bounds(field)[0]:g}–{bounds(field)[1]:g} in saved setting units.'
                        + (f' Accepted units: {", ".join(labels(unit))}.' if unit else '')}
            for field,names,unit,example in SPECS]

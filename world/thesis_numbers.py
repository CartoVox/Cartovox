"""Exact numbers in the description, offered for review before application.

The description reads the numbers an author writes about the world itself:
its size, day and year, star and moon, land, climate and peoples. Each is
read through a qualified name ("planet radius", never a bare "radius"), so a
story sentence ("an island of radius 1200 km", "the year of 300 days of
rain") never sets a planet setting.

Every number written after a name the reader knows is acted on or reported:
out of range (in the author's own unit), not a whole number, unclear
("1.000"), missing its unit, uncertain, a range, a measured check that
belongs in Must have, or a setting only Advanced holds. Nothing is passed
over in silence.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

from .brief_units import UNITS, NUMBER, ambiguous, convert, labels, pattern as unit_pattern, said, value
from .story_contract import NUMBER as COUNT

# field, qualified names, expected unit, readable example. Counts take no
# unit. These are the numbers an author writes; every other setting stays in
# Advanced, where its own control says what it does.
SPECS = (
    ("radius_km", ("planet radius", "world radius"), "km", "planet radius 7000 km"),
    ("gravity", ("surface gravity",), "m/s²", "surface gravity 12 m/s²"),
    ("day_length_hours", ("day length", "length of day", "length of the day", "rotation period"),
     "hours", "day length 30 hours"),
    ("year_length_days", ("year length", "length of year", "length of the year"), "days",
     "year length 600 days"),
    ("surface_pressure_bar", ("air pressure", "surface pressure", "atmospheric pressure"), "bar",
     "air pressure 1.5 bar"),
    ("orbital_distance_au", ("orbital distance", "orbit distance"), "AU", "orbital distance 1.2 AU"),
    ("orbital_eccentricity", ("orbital eccentricity",), "", "orbital eccentricity 0.2"),
    ("star_luminosity_solar", ("star luminosity", "stellar luminosity"), "solar luminosities",
     "star luminosity 0.5 solar luminosities"),
    ("moon_mass_lunar", ("moon mass", "lunar mass"), "lunar masses", "moon mass 2 lunar masses"),
    ("moon_distance_km", ("moon distance", "lunar distance"), "km", "moon distance 400000 km"),
    ("atmospheric_greenhouse_c", ("greenhouse warming", "greenhouse offset"), "°C",
     "greenhouse warming 5 °C"),
    ("equator_sst_c", ("equatorial sea temperature", "equator sea temperature"), "°C",
     "equatorial sea temperature 28 °C"),
    ("polar_sst_c", ("polar sea temperature", "polar ocean temperature"), "°C",
     "polar sea temperature -12 °C"),
    ("global_mean_precip_mm", ("global annual rainfall", "global rainfall", "planetary rainfall budget"),
     "mm/year", "global annual rainfall 1300 mm/year"),
    ("target_ice_fraction", ("ice coverage", "ice cover", "target ice coverage", "target ice cover"), "%",
     "ice coverage 20%"),
    ("target_land_fraction", ("land coverage", "land cover"), "%", "land coverage 40%"),
    ("ocean_salinity_ppt", ("ocean salinity", "sea salinity"), "ppt", "ocean salinity 40 ppt"),
    ("n_plates", ("plate count", "number of plates", "tectonic plate count",
                  "number of tectonic plates", "tectonic plates"), "", "plate count 24"),
    ("n_hotspots", ("hotspot count", "number of hotspots", "volcanic hotspots"), "",
     "hotspot count 12"),
    ("max_orogeny_m", ("mountain height", "mountain belt height", "maximum mountain uplift"), "m",
     "mountain height 7000 m"),
    ("n_towns", ("town count", "number of towns", "generated towns"), "", "town count 300"),
    ("town_min_separation_km", ("town spacing", "minimum town spacing"), "km", "town spacing 150 km"),
    ("n_cradles", ("civilisation cradles", "civilization cradles", "founding hearths"), "",
     "civilisation cradles 8"),
    ("n_minor_realms", ("minor realm count", "number of minor realms", "minor polity count"), "",
     "minor realm count 12"),
    ("wilderness_share", ("unclaimed land share", "wilderness share", "wilderness land share"), "%",
     "unclaimed land share 35%"),
)
#: Names too plain to say whose number it is. They are reported with the
#: qualified name to write, and never read: "an island of radius 1200 km" is
#: an island's radius, not the planet's.
BARE = {
    "radius_km": ("radius",),
    "gravity": ("gravity",),
    "day_length_hours": ("day lasts", "day of"),
    "year_length_days": ("year lasts", "year of"),
    "orbital_eccentricity": ("eccentricity",),
    "ocean_salinity_ppt": ("salinity",),
    "n_plates": ("plates",),
    "n_hotspots": ("hotspots",),
}
#: Names the description once read for settings only Advanced holds now. A
#: number written after one is reported with where its setting lives, as a
#: number after any Advanced control's own label is; neither is read.
FORMER_NAMES = {
    "continental_base_m": ("continental platform height", "continental base height"),
    "continental_relief_m": ("interior relief", "continental roughness"),
    "oceanic_relief_m": ("seafloor roughness", "ocean floor roughness"),
    "trench_depth_m": ("trench depth", "deepest trench depth"),
    "ridge_height_m": ("ocean ridge height", "seafloor ridge height"),
    "coastal_erosion": ("coastal erosion", "wave erosion"),
    "coastal_deposition": ("coastal deposition", "coastal sand growth"),
    "resource_abundance": ("resource abundance", "mineral abundance"),
    "soil_profile_depth_m": ("soil depth", "soil profile depth"),
    "treeline_base_m": ("equatorial treeline", "treeline height"),
    "realm_reach_km": ("realm reach", "realm travel reach"),
    "star_mass_solar": ("stellar mass", "star mass"),
    "moon_orbital_period_days": ("moon orbital period", "lunar orbital period"),
    "moon_inclination_deg": ("moon inclination", "lunar inclination"),
    "tidal_amplification": ("tidal amplification", "tidal strength"),
    "max_tidal_range_m": ("maximum tidal range", "tidal range cap"),
    "glacial_sea_level_drop_m": ("glacial sea level drop", "ice age sea level drop"),
    "n_microcontinents": ("microcontinent count", "microcontinents"),
    "n_igneous_provinces": ("flood basalt province count", "igneous province count"),
    "igneous_province_height_m": ("flood basalt height", "igneous province height"),
    "igneous_province_km": ("flood basalt radius", "igneous province radius"),
    "hotspot_chain_length": ("hotspot chain length", "hotspot chain islands"),
    "coast_raggedness": ("coast roughness", "coast raggedness"),
    "craton_max_latitude_deg": ("maximum craton latitude", "craton latitude limit"),
    "range_spacing_km": ("mountain range spacing", "range spacing"),
    "range_relief_share": ("mountain valley share", "range relief share"),
    "dissection_m": ("valley dissection", "valley incision depth"),
    "n_interior_basins": ("interior basin count", "interior basins"),
    "interior_basin_flood_chance": ("basin flooding chance", "basin flood chance"),
    "rift_shoulder_m": ("rift shoulder height", "rift flank height"),
    "rift_floor_m": ("rift floor elevation", "rift valley floor elevation"),
    "coastal_transition_km": ("coastal transition width", "coastal plain transition"),
    "floodplain_development": ("floodplain development", "floodplain width scale"),
    "channel_meander_scale": ("river meander strength", "channel meander strength"),
    "channel_braiding_threshold": ("river braiding threshold", "channel braiding threshold"),
    "sediment_supply_scale": ("sediment supply", "river sediment supply"),
    "bank_cohesion_scale": ("river bank cohesion", "bank cohesion"),
    "runoff_infiltration_scale": ("runoff infiltration", "ground infiltration"),
    "groundwater_baseflow_fraction": ("groundwater return share", "baseflow return share"),
    "vegetation_interception_max": ("canopy interception", "vegetation interception"),
    "lake_evaporation_scale": ("lake evaporation", "lake evaporation scale"),
    "lake_seepage_mm_yr": ("lake seepage", "lake bed leakage"),
    "lake_min_depth_m": ("minimum lake depth", "lake depth threshold"),
    "river_threshold_km2": ("river drainage threshold", "minimum river drainage area"),
    "hydro_breach_max_depth_m": ("maximum drainage breach depth", "drainage breach depth"),
    "forest_cover": ("forest density", "forest cover multiplier"),
    "wetland_cover": ("wetland density", "wetland cover multiplier"),
    "glacial_history_strength": ("glacial history strength", "ice age imprint"),
    "glacial_sheet_reach_km": ("ice sheet reach", "glacial sheet reach"),
    "glacial_max_erosion_m": ("glacial erosion ceiling", "maximum glacial erosion"),
    "glacial_max_cooling_c": ("ice age cooling", "glacial cooling"),
    "glacial_fjord_depth_m": ("fjord carving depth", "glacial fjord depth"),
    "landscape_erosional_age_myr": ("drainage age", "landscape erosion age"),
    "resource_mountain_bias": ("mountain resource bias", "highland mineral bias"),
    "resource_min_prospectivity": ("minimum resource prospectivity", "resource prospectivity threshold"),
    "stellar_irradiance_wm2": ("stellar irradiance", "solar constant"),
    "longitude_of_periapsis_deg": ("longitude of perihelion", "longitude of periapsis"),
    "substellar_lat_deg": ("substellar latitude", "star facing latitude"),
    "substellar_lon_deg": ("substellar longitude", "star facing longitude"),
    "n_cratons": ("craton count", "continental nuclei"),
    "n_assemblies": ("continent assembly count", "craton assembly count"),
    "lone_craton_chance": ("lone craton chance", "isolated craton chance"),
    "craton_radius_km": ("craton radius", "continental nucleus radius"),
    "continental_crust_fraction": ("continental crust coverage", "continental crust share"),
    "continent_zone_gap_km": ("continent zone gap", "ocean gap between zones"),
    "lapse_rate_c_per_km": ("temperature lapse rate", "altitude cooling rate"),
    "max_seasonal_swing_c": ("maximum seasonal swing", "seasonal temperature cap"),
    "hadley_edge_deg": ("Hadley cell edge", "Hadley edge latitude"),
    "itcz_shift_deg": ("rain belt migration", "ITCZ migration"),
    "thermal_pressure_gain": ("monsoon pressure strength", "thermal pressure gain"),
    "max_wind_ms": ("maximum wind speed", "wind speed cap"),
    "wind_belt_strength": ("pressure belt strength", "wind belt depth"),
    "wind_strength": ("wind strength multiplier", "wind speed multiplier"),
    "orographic_gain": ("orographic rain strength", "mountain rainfall gain"),
    "glacier_melt_mm_yr": ("glacier meltwater", "inherited ice meltwater"),
    "fluvial_erosion_scale": ("river erosion strength", "fluvial erosion strength"),
    "hillslope_diffusion_scale": ("hillslope creep strength", "slope diffusion strength"),
    "stream_power_area_exponent": ("stream power exponent", "stream power area exponent"),
    "delta_min_drainage_km2": ("delta drainage threshold", "minimum delta drainage"),
    "lake_min_area_km2": ("substantial lake area threshold", "large lake area threshold"),
    "primary_ridge_count": ("primary ridge count", "spreading system count"),
    "plate_motion_coherence": ("plate motion coherence", "coherent plate motion"),
    "plate_motion_twist": ("plate motion twist", "plate rotation share"),
    "ridge_anchor_separation_deg": ("ridge anchor separation", "spreading system separation"),
    "rift_flood_share": ("rift flooding share", "flooded rift share"),
    "rift_segment_share": ("rift graben share", "rift trough share"),
    "rift_sill_uplift_m": ("rift sill uplift", "rift sill height"),
    "land_break_m": ("lowland coast detail height", "low coast detail amplitude"),
    "land_break_reach_km": ("lowland coast detail reach", "low coast inland reach"),
    "land_break_relief_m": ("lowland coast detail ceiling", "low coast elevation ceiling"),
    "active_margin_transition_km": ("active margin width", "active coast transition"),
    "ferrel_edge_deg": ("Ferrel cell edge", "subpolar low latitude"),
    "desert_min_area_km2": ("minimum desert area", "desert area threshold"),
    "hydro_micro_depression_area_km2": ("small basin fill area", "micro depression area threshold"),
    "hydro_micro_depression_depth_m": ("small basin fill depth", "micro depression depth threshold"),
    "river_perennial_min_fraction": ("perennial river low flow share", "perennial low flow fraction"),
    "lake_closed_salinity_aridity": ("closed lake salinity aridity", "salt lake aridity threshold"),
    "glacial_max_deposition_m": ("glacial deposition ceiling", "maximum glacial deposition"),
    "glacial_lake_density": ("glacial lake density", "ice age lake density"),
    "n_secondary": ("secondary settlement centres", "secondary settlement centers"),
    "port_share": ("sheltered port share", "port selection share"),
    "settled_landmass_min_km2": ("minimum settled landmass area", "settled landmass area threshold"),
    "atlas_lake_shore_detail": ("lake shore detail", "lake shoreline irregularity"),
    "erosion_passes": ("erosion passes", "erosion rounds"),
    "biome_smoothing_passes": ("biome smoothing passes", "biome smoothing rounds"),
    "river_convergence_min": ("river convergence threshold", "minimum river convergence"),
    "hydro_depression_epsilon_m": ("drainage flat relief", "flat drainage increment"),
    "hydro_breach_max_length_cells": ("drainage breach cell limit", "maximum drainage breach cells"),
    "river_min_mean_discharge_m3s": ("minimum mean river flow", "mean river discharge threshold"),
    "river_min_peak_discharge_m3s": ("minimum peak river flow", "peak river discharge threshold"),
    "river_perennial_min_discharge_m3s": ("perennial river minimum flow", "perennial discharge threshold"),
    "snowmelt_base_temperature_c": ("snowmelt base temperature", "snowmelt temperature threshold"),
    "banded_iron_peak_age_myr": ("banded iron peak age", "iron formation peak age"),
    "banded_iron_window_myr": ("banded iron age window", "iron formation age window"),
    "rift_segment_scale": ("rift segmentation scale", "rift segment frequency"),
    "interior_basin_lobes": ("interior basin lobes", "basin lobe count"),
    "w_resources": ("resource settlement weight", "settlement mineral weight"),
    "road_coarsen": ("political grid coarsening", "realm planning grid scale"),
    "coastal_rise_m_per_km": ("coastal land rise", "passive coast land slope"),
    "active_margin_rise_m_per_km": ("active coast land rise", "active margin land slope"),
    "nearshore_depth_m_per_km": ("passive nearshore depth gradient", "passive nearshore slope"),
    "active_nearshore_depth_m_per_km": ("active nearshore depth gradient", "active nearshore slope"),
    "rift_sill_floor": ("rift sill depth share", "rift sill trough share"),
    "rift_flood_gain": ("rift flooding depth multiplier", "failed rift depth gain"),
    "name_max_syllables": ("maximum name syllables", "name syllable limit"),
    "name_family_min": ("minimum language families", "minimum naming families"),
    "name_family_max": ("maximum language families", "maximum naming families"),
    "plate_junction_repair_passes": ("plate junction repair passes", "plate junction repair rounds"),
    "hotspot_island_km": ("volcanic island radius", "hotspot island radius"),
    "hotspot_swell_m": ("hotspot swell height", "volcanic chain swell"),
    "interior_basin_km": ("interior basin radius", "inland basin radius"),
    "interior_basin_depth_m": ("interior basin depth", "inland basin depth"),
    "temp_profile_exponent": ("latitude temperature exponent", "temperature profile exponent"),
    "ice_albedo_cooling_c": ("ice albedo cooling", "ice reflection cooling"),
    "ice_sheet_hold_c": ("ice sheet summer tolerance", "inherited ice warmth tolerance"),
    "ocean_thermal_damping": ("ocean seasonal swing share", "ocean temperature swing share"),
    "land_thermal_damping": ("land seasonal swing share", "land temperature swing share"),
    "continentality_gain": ("inland seasonal amplification", "continental seasonality gain"),
    "heat_transport_passes": ("heat transport passes", "meridional heat transport rounds"),
    "itcz_land_boost": ("land rain belt boost", "continental rain belt boost"),
    "pressure_smoothing_km": ("pressure smoothing distance", "pressure smoothing scale"),
    "divergence_smoothing_km": ("wind divergence smoothing distance", "divergence smoothing scale"),
    "convergence_gain": ("convergence rainfall strength", "convergence rain gain"),
    "convective_gain": ("convective rainfall strength", "convective rain gain"),
    "subsidence_suppression": ("sinking air rain suppression", "subsidence rain suppression"),
    "land_recycle": ("land rainfall recycling", "rainfall recycling share"),
    "eddy_mixing": ("storm moisture mixing", "eddy moisture mixing"),
    "eddy_length_km": ("storm moisture transport distance", "eddy transport distance"),
    "storm_wander_ms": ("storm track wandering speed", "storm meander speed"),
    "current_sst_gain": ("ocean current temperature influence", "current sea temperature limit"),
    "evaporation_rate": ("surface evaporation coefficient", "surface evaporation rate"),
    "sst_advect_iterations": ("sea temperature advection passes", "ocean temperature advection rounds"),
    "groundwater_recession_per_year": ("groundwater drainage rate", "aquifer drainage rate"),
    "major_river_threshold_km2": ("major river drainage threshold", "large river drainage threshold"),
    "delta_max_slope": ("maximum delta slope", "delta slope ceiling"),
    "delta_max_depth_m": ("maximum delta water depth", "delta water depth limit"),
    "delta_reach_km": ("delta fan reach", "delta fan length"),
    "erosion_strength": ("overall erosion strength", "combined erosion strength"),
    "w_agriculture": ("agriculture settlement weight", "farming settlement weight"),
    "w_water": ("freshwater settlement weight", "water settlement weight"),
    "w_coast": ("coastal settlement weight", "coast settlement weight"),
    "w_terrain": ("terrain settlement weight", "terrain suitability weight"),
    "w_highland": ("highland settlement weight", "upland settlement weight"),
    "w_season": ("seasonality settlement weight", "seasonal settlement weight"),
    "road_max_link_km": ("maximum road link distance", "road link distance limit"),
    "road_wall_elev_m": ("road mountain detour height", "road detour elevation"),
    "pass_min_elev_m": ("minimum pass elevation", "pass elevation threshold"),
    "pass_min_climb_m": ("minimum pass climb", "pass climb threshold"),
    "pass_min_separation_km": ("minimum pass spacing", "pass spacing"),
    "port_max_coast_km": ("maximum port coast distance", "port coast distance limit"),
    "sea_lane_max_km": ("maximum sea lane distance", "sea lane distance limit"),
    "irrigation_gain": ("desert irrigation strength", "river irrigation strength"),
    "cradle_min_separation_km": ("founding hearth spacing", "civilisation cradle spacing"),
    "interior_basin_depth_spread": ("basin depth variability", "interior basin depth spread"),
    "interior_basin_aspect_min": ("minimum basin elongation", "minimum basin aspect ratio"),
    "interior_basin_aspect_max": ("maximum basin elongation", "maximum basin aspect ratio"),
    "treeline_fall_m_per_deg": ("treeline latitude falloff", "treeline fall per latitude"),
    "tropical_wet_floor_mm": ("tropical wetness floor", "tropical wet rainfall floor"),
    "temperate_rain_mm": ("temperate rainforest threshold", "temperate rainforest rainfall"),
    "savanna_max_precip_mm": ("savanna rainfall ceiling", "maximum savanna rainfall"),
    "dry_line_scale": ("aridity threshold scale", "dry line multiplier"),
    "koppen_offset_summer_mm": ("summer dominated aridity offset", "summer rain aridity offset"),
    "koppen_offset_even_mm": ("even rainfall aridity offset", "balanced rainfall aridity offset"),
    "koppen_offset_winter_mm": ("winter dominated aridity offset", "winter rain aridity offset"),
    "reef_max_depth_m": ("maximum reef water depth", "reef water depth limit"),
    "reef_min_temp_c": ("minimum reef temperature", "reef temperature floor"),
    "shelf_sea_depth_m": ("shelf sea depth threshold", "shelf sea depth limit"),
    "craton_lobe_reach": ("continental lobe reach", "craton lobe reach"),
    "craton_lobe_taper": ("continental lobe taper", "craton lobe taper"),
    "craton_gulf_scale": ("continental gulf frequency", "craton gulf frequency"),
    "craton_shape_spread": ("continental shape variability", "craton shape variability"),
    "dissection_scale": ("valley detail frequency", "dissection frequency"),
    "land_break_scale": ("lowland coast detail frequency", "low coast detail frequency"),
    "land_break_polar_cap": ("polar coast detail multiplier", "polar lowland coast detail"),
    "interior_basin_wobble": ("basin outline irregularity", "inland basin irregularity"),
    "summit_soft_ceiling_m": ("summit soft ceiling", "mountain summit ceiling"),
    "relief_scale": ("overall relief multiplier", "terrain relief multiplier"),
    "volcanism": ("volcanic relief strength", "volcanism multiplier"),
    "ridge_reach_km": ("ocean ridge influence width", "spreading ridge influence reach"),
    "trench_reach_km": ("ocean trench influence width", "subduction trench influence reach"),
    "coastal_plain_m": ("coastal plain height", "coastal plain base elevation"),
    "terrain_sea_level_fraction": ("foundation water threshold", "heightmap water threshold"),
    "terrain_land_max_m": ("foundation maximum land height", "heightmap summit height"),
    "terrain_ocean_depth_m": ("foundation maximum ocean depth", "heightmap ocean depth"),
    "terrain_height_gamma": ("foundation height gamma", "heightmap height gamma"),
    "terrain_guide_strength": ("foundation guidance strength", "terrain guide strength"),
    "terrain_range_height_m": ("foundation mountain range height", "painted mountain range height"),
    "terrain_class_steer": ("painted climate steering", "foundation climate steering"),
    "plate_boundary_warp": ("plate boundary distortion", "plate boundary warp"),
    "craton_warp": ("continental coastline distortion", "craton coastline warp"),
    "craton_gulf_warp": ("continental gulf distortion", "craton gulf warp"),
    "collision_reach_km": ("continental collision reach", "collision influence width"),
    "arc_continent_reach_km": ("continental arc reach", "continental arc influence width"),
    "arc_probe_km": ("volcanic arc probe distance", "arc continent probe distance"),
    "noise_octaves": ("terrain noise octaves", "fractal noise octaves"),
    "noise_base_frequency": ("terrain base noise frequency", "fractal base frequency"),
    "noise_lacunarity": ("terrain noise lacunarity", "fractal noise lacunarity"),
    "noise_gain": ("terrain noise persistence", "fractal noise gain"),
    "seam_window_km": ("map seam search width", "ocean seam window"),
    "atlas_supersample": ("atlas supersampling", "atlas samples per axis"),
    "plate_max_dimension": ("maximum atlas dimension", "atlas maximum image dimension"),
    "atlas_village_label_density": ("village label density", "minor settlement label density"),
    "atlas_coast_weight_px": ("atlas coast stroke width", "atlas coastline stroke width"),
    "atlas_ground_softness": ("atlas ground softness", "atlas relief softness"),
    "data_map_detail_scale": ("data map detail multiplier", "data map detail scale"),
    "plate_speed_min": ("minimum plate motion rate", "minimum plate angular speed"),
    "plate_speed_max": ("maximum plate motion rate", "maximum plate angular speed"),
    "oceanic_base_m": ("oceanic platform elevation", "oceanic base elevation"),
    "abyssal_floor_m": ("abyssal floor elevation", "deep ocean floor elevation"),
    "slope_depth_m": ("continental slope elevation", "shelf slope elevation"),
    "shelf_depth_outer_m": ("outer shelf floor elevation", "outer shelf elevation"),
    "shelf_depth_inner_m": ("inner shelf floor elevation", "inner shelf elevation"),
    "shelf_outer_km": ("outer continental shelf width", "outer shelf width"),
    "shelf_inner_km": ("inner continental shelf width", "inner shelf width"),
    "hillshade_exaggeration": ("hillshade relief exaggeration", "hillshade vertical exaggeration"),
    "hillshade_azimuth_deg": ("hillshade light azimuth", "hillshade illumination azimuth"),
    "graticule_step_deg": ("graticule spacing", "map graticule interval"),
    "plate_width_world": ("world atlas width", "world plate image width"),
    "plate_width_continent": ("continental atlas width", "continent plate image width"),
    "plate_width_region": ("regional atlas width", "regional plate image width"),
    "atlas_memory_headroom": ("atlas memory allowance", "atlas available memory share"),
    "atlas_coast_hachures": ("offshore coast stroke count", "coastal hachure count"),
    "data_map_coast_detail": ("data map coast detail", "data map shoreline detail"),
    "atlas_coast_detail": ("atlas coast detail", "atlas shoreline detail"),
    "plate_region_km": ("regional atlas span", "regional plate framing height"),
    "story_seed": ("story generation seed", "world lore seed"),
    "n_themes": ("magic theme count", "fantasy theme count"),
    "power_radius_km": ("place of power radius", "power region radius"),
    "leyline_max_km": ("maximum leyline length", "leyline distance limit"),
    "drawn_realm_hold": ("authored border hold", "drawn realm border strength"),
    "plate_max_continents": ("maximum continental atlas plates", "continental atlas plate limit"),
    "plate_max_regions": ("maximum regional atlas plates", "regional atlas plate limit"),
    "brush_variants": ("painted stamp variants", "atlas brush variant count"),
    "climate_samples_per_year": ("climate samples per year", "annual climate samples"),
    "rainout_base": ("background rainout rate", "base rainout rate"),
    "snowmelt_factor_mm_c_day": ("degree day snowmelt rate", "snowmelt degree day factor"),
}

#: Settings whose bounds the configuration does not declare.
_EXPLICIT_BOUNDS = {"equator_sst_c": (-100, 100), "polar_sst_c": (-100, 100)}
#: Warming is a difference: 9 °F of warming is 5 °C, with no origin offset.
_DIFFERENCES = {"atmospheric_greenhouse_c"}
_CONNECT = r"(?:\s+(?:of|is|at|equals|to))*\s*[:=]?\s*"
#: Anything an author might mean as a number, so a malformed one is still
#: reported: "3e2", "1,5", "1.000.000".
_WRITTEN = r"(?P<raw>[+-]?\.?\d[\d.,]*+(?:[ \u00a0\u202f]\d{3}(?!\d))*(?:e[+-]?\d+)?)"
#: Any unit after a number, so a report quotes the whole request. Compound
#: units go first: "200 feet per degree" is quoted whole, not as "200 feet".
_ANY_UNIT = (r"(?:\s*(?P<unit>"
             + "|".join(unit_pattern(unit) for unit in sorted(UNITS, key=lambda unit: "/" not in unit))
             + r")(?![\w/^]))?")
_UNCERTAIN = re.compile(r"\b(?:no|not|without|avoid|maybe|perhaps|at least|at most)\s*$", re.I)
_RANGE = re.compile(r"\s*(?:to|through|or|[-–—]|±|\+/-|and)\s*[+-]?\d", re.I)


def bounds(field):
    from .config import LIMITS
    low, high = LIMITS.get(field, _EXPLICIT_BOUNDS.get(field, (0, 30000)))
    # -1 is "let the ice emerge", a choice Advanced offers and prose does not.
    return (0.0 if field == "target_ice_fraction" else low), high


def _label(names):
    return names[0][:1].upper() + names[0][1:]


def _shown(number):
    return f"{number:,.0f}" if abs(number) >= 1000 else f"{number:.4g}"


def _limits(field, unit, written):
    """A setting's bounds, said in the unit the author wrote."""
    low, high = bounds(field)
    if unit == "%":
        return f"{_shown(low * 100)}% to {_shown(high * 100)}%"
    if not unit:
        return f"{_shown(low)} to {_shown(high)}"
    difference = field in _DIFFERENCES
    (low, name), (high, _name) = (said(bound, written, unit, difference=difference) for bound in (low, high))
    return f"{_shown(low)} to {_shown(high)} {name}"


def _evidence(match):
    """The words read, from the name to the number or its unit."""
    end = match.end("unit") if match["unit"] else match.end("raw")
    return match.string[match.start():end].rstrip(".,")


def _unit_hint(unit, example):
    wanted = "a percentage" if unit == "%" else "one of these units: " + ", ".join(labels(unit))
    return f"{wanted}, as in “{example}”"


@lru_cache(maxsize=1)
def _patterns():
    rows = []
    for field, names, unit, example in SPECS:
        suffix = r"\s*(?P<unit>" + unit_pattern(unit) + r")(?![\w/^])(?!\s*(?:/|per\b|\^))"
        for qualified, words in ((True, names), (False, BARE.get(field, ()))):
            if not words:
                continue
            name = "(?:" + "|".join(re.escape(word) for word in words) + ")"
            # A bare name is reported only with its unit: "a day of 3 kings"
            # is a story, "a day of 30 hours" is a length of day.
            tail = suffix if unit and not qualified else f"(?:{suffix})?"
            rows.append((re.compile(r"\b" + name + _CONNECT + _WRITTEN + tail + r"(?!\w)", re.I),
                         field, names, unit, example, qualified))
    return rows


@lru_cache(maxsize=1)
def _measured_names():
    """Limits measurements, which the search checks and nothing sets."""
    from .brief_limits import metric_ranges
    from .metric_requests import ALIASES
    plain = {metric["id"]: metric["label"] for metric in metric_ranges()}
    names = {alias: plain[metric] for metric, aliases in ALIASES.items() if metric in plain
             for alias in aliases if " " in alias}
    alternatives = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return re.compile(rf"\b(?P<name>{alternatives})" + _CONNECT + _WRITTEN + _ANY_UNIT, re.I), names


@lru_cache(maxsize=1)
def _advanced_names():
    """Advanced settings by the names their controls show, and by their former names."""
    from .config import CONFIG, config_schema
    from .setting_help import option_label, unit_for
    kept = {field for field, *_rest in SPECS} | {"axial_tilt_deg"}
    shown = {}
    for group in config_schema(CONFIG):
        for item in group["fields"]:
            field = item["name"]
            current = getattr(CONFIG, field, None)
            if field in kept or isinstance(current, bool) or not isinstance(current, (int, float)):
                continue
            shown[field] = (option_label(field, unit_for(field, current)),
                            group["name"][:1] + group["name"][1:].lower())
    # One-word labels ("Width", "Volcanism") are ordinary prose.
    names = {label.casefold(): (label, group) for label, group in shown.values() if " " in label}
    for field, former in FORMER_NAMES.items():
        names.update({name.casefold(): shown[field] for name in former})
    alternatives = "|".join(r"\s+".join(map(re.escape, name.split()))
                            for name in sorted(names, key=len, reverse=True))
    return re.compile(rf"\b(?P<name>{alternatives})" + _CONNECT + _WRITTEN + _ANY_UNIT, re.I), names


def _read(match, field, names, unit, example):
    """The value a qualified instruction asks for, or why it cannot be read."""
    from .config import CONFIG
    raw = match["raw"].rstrip(".,")
    evidence = _evidence(match)
    label = _label(names)
    if not re.fullmatch(NUMBER, raw):
        return None, (f"“{evidence}” was not read: write the number in digits, with a dot for "
                      "decimals and commas or spaces between thousands (for example 1,000 or 2.5).")
    if unit and not match["unit"]:
        return None, f"“{evidence}” was not read: {label} needs {_unit_hint(unit, example)}."
    written = match["unit"] or ""
    low, high = bounds(field)

    def setting(number):
        # 35% is 0.35, not 0.35000000000000003: the review shows what was written.
        return float(f"{convert(number, written, unit, difference=field in _DIFFERENCES):.12g}")
    # "1.000" is one with a decimal point and a thousand with grouping dots.
    # Only when the thousand is a value this setting can take is it unclear;
    # "air pressure 101.325 kPa" can only be a decimal.
    if ambiguous(raw) and low <= setting(value(raw.replace(".", ""))) <= high:
        whole = value(raw.replace(".", ""))
        return None, (f"“{evidence}” was not read: {raw} could mean {value(raw):g} or {_shown(whole)}. "
                      f"Write {value(raw):g} or {_shown(whole)}.")
    number = setting(value(raw))
    if not math.isfinite(number) or not low <= number <= high:
        return None, (f"“{evidence}” was not read: {label} runs from "
                      f"{_limits(field, unit, written)}.")
    if isinstance(getattr(CONFIG, field), int):
        if not float(number).is_integer():
            return None, f"“{evidence}” was not read: {label} takes a whole number."
        number = int(number)
    return number, ""


def _found(text):
    """Every named number in ``text``, longest first at each place.

    One ownership pass over all three kinds, so "maximum regional atlas
    plates 5" is one Advanced setting, not a bare "plates 5"; at a tie the
    setting the description reads wins over a measured check.
    """
    found = [(match, 0, row) for pattern, *row in _patterns() for match in pattern.finditer(text)]
    measured, plain = _measured_names()
    found += [(match, 1, plain[match["name"].casefold()]) for match in measured.finditer(text)]
    advanced, settings = _advanced_names()
    found += [(match, 2, settings[" ".join(match["name"].casefold().split())])
              for match in advanced.finditer(text)]
    return sorted(found, key=lambda row: (row[0].start(), -row[0].end(), row[1]))


def _report(text, match, field, names, unit, example, qualified):
    """(value, '') for an instruction the reader acts on, else (None, why)."""
    evidence = _evidence(match)
    if not qualified:
        written = evidence[match.start("raw") - match.start():]
        return None, (f"“{evidence}” was not read: it does not say whose it is. "
                      f"Write “{names[0]} {written}” to set the planet's.")
    if _UNCERTAIN.search(text[max(0, match.start() - 35):match.start()]):
        return None, f"“{evidence}” was not read: the words before it make it uncertain or negate it."
    if _RANGE.match(text[match.end():]):
        return None, (f"“{evidence}” begins a range or choice. Use one exact setting here, "
                      "or a measured range in Limits.")
    return _read(match, field, names, unit, example)


# --- the number first ---------------------------------------------------------
#
# "With 70% ocean, 30% land, five main continents and nine major tectonic
# plates" is how an author states a planet, and the reader only knew the
# name-first form ("land coverage 30%"). Two shapes are read number-first:
# a share of the surface that is land or water, and a count of tectonic
# plates. Each needs words that make it the planet's: "30% of the people" and
# "nine of the plates" are not, and a bare "nine plates" with nothing about
# the world beside it is reported, not read.

_SHARE = re.compile(
    r"(?<![\w.,])(?P<raw>\d{1,3}(?:\.\d+)?)\s*(?:%|per\s*cent\b|percent\b)\s*"
    r"(?:of\s+(?:the|its|their)\s+(?:surface|world|planet|moon|globe)\s+"
    r"(?:is\s+|as\s+|under\s+|covered\s+by\s+)?)?"
    r"(?P<what>land|dry\s+land|ocean|oceans|sea|seas|water)\b(?!\s+(?:of|on|in|at)\b)", re.I)
_PLATE_WORDS = r"(?:(?:major|main|large|big|great|minor|small|tectonic|crustal|lithospheric)\s+){0,3}"
_PLATES = re.compile(
    r"\b(?P<raw>" + COUNT + r")\s+(?P<words>" + _PLATE_WORDS + r")plates\b(?!\s+of\b)", re.I)
#: What makes a bare "nine plates" the planet's: the clause is about its
#: crust, land or seas.
_WORLD_WORDS = re.compile(
    r"\b(?:tectonic|tectonics|crust|continents?|oceans?|land|planet|world|moon|"
    r"drift(?:s|ing)?|rift(?:s|ing)?|subduct\w*|collid\w*|ridges?)\b", re.I)
_RANGE_BEFORE = re.compile(r"\d\s*(?:%|percent|per\s*cent)?\s*(?:to|or|-|–|—)\s*$", re.I)


def _clause(text, start, end):
    left = max(text.rfind(mark, 0, start) for mark in ".;!?") + 1
    stops = [index for index in (text.find(mark, end) for mark in ".;!?") if index >= 0]
    return text[left:min(stops) if stops else len(text)]


def _number_first(text):
    """(match, field, number or None, note) for each number-first instruction."""
    from .story_contract import number_value
    rows = []
    for match in _SHARE.finditer(text):
        before = text[max(0, match.start() - 35):match.start()]
        evidence = match.group(0)
        if _UNCERTAIN.search(before) or _RANGE_BEFORE.search(before):
            rows.append((match, "target_land_fraction", None,
                         f"“{evidence}” was not read: the words before it make it a range, uncertain "
                         "or negated. Write one share (“30% land”), or set a Land coverage range."))
            continue
        share = float(match["raw"]) / 100.0
        land = share if match["what"].lower().endswith("land") else 1.0 - share
        low, high = bounds("target_land_fraction")
        if not 0.0 <= share <= 1.0 or not low <= land <= high:
            rows.append((match, "target_land_fraction", None,
                         f"“{evidence}” was not read: land coverage runs from "
                         f"{_limits('target_land_fraction', '%', '%')}."))
            continue
        rows.append((match, "target_land_fraction", round(land, 4), ""))
    for match in _PLATES.finditer(text):
        evidence = match.group(0)
        words = match["words"].lower()
        if "tectonic" not in words and "crustal" not in words and "lithospheric" not in words \
                and not _WORLD_WORDS.search(_clause(text, match.start(), match.end())):
            rows.append((match, "n_plates", None,
                         f"“{evidence}” was not read: it does not say they are the planet's "
                         f"plates. Write “{match['raw']} tectonic plates” to set the plate count."))
            continue
        count = number_value(match["raw"])
        low, high = bounds("n_plates")
        if not low <= count <= high:
            rows.append((match, "n_plates", None,
                         f"“{evidence}” was not read: the plate count runs from "
                         f"{_shown(low)} to {_shown(high)}."))
            continue
        rows.append((match, "n_plates", int(count), ""))
    return rows


def matches(text):
    """Explicit numbers as (match, table-row) hits, reports, and claimed spans.

    A claimed span is the reader's even when nothing is proposed from it, so
    no vaguer cue reads the same words: "maybe gravity 2 g" asks for no
    heavy-gravity planet either.
    """
    hits, notes, claims, owned = [], [], [], []
    for match, kind, row in _found(text):
        if any(start < match.end() and match.start() < end for start, end in owned):
            continue
        owned.append(match.span())
        claims.append((match, row[0] if kind == 0 else ""))
        if kind == 1:
            notes.append((match.start(), f"“{_evidence(match)}” was not read: {row} is measured on each "
                                         "candidate, not set. Add it to Must have or Prefer and the "
                                         "search checks it."))
            continue
        if kind == 2:
            label, group = row
            notes.append((match.start(), f"“{_evidence(match)}” was not read: the description sets the "
                                         f"numbers an author writes. Advanced has this one: {label}, "
                                         f"under {group}."))
            continue
        field, names, unit, _example, _qualified = row
        number, why = _report(text, match, *row)
        if why:
            notes.append((match.start(), why))
            continue
        shown = f"{number * 100:g}%" if unit == "%" else f"{number:g}" + (f" {unit}" if unit else "")
        hits.append((match, (match.re.pattern, {field: number}, f"{_label(names)}: {shown}")))
    names = {field: names for field, names, _unit, _example in SPECS}
    for match, field, number, why in _number_first(text):
        if any(start < match.end() and match.start() < end for start, end in owned):
            continue
        owned.append(match.span())
        claims.append((match, field))
        if why:
            notes.append((match.start(), why))
            continue
        shown = f"{number * 100:g}%" if field == "target_land_fraction" else f"{number:g}"
        hits.append((match, (match.re.pattern, {field: number}, f"{_label(names[field])}: {shown}")))
    hits.sort(key=lambda row: row[0].start())
    notes.sort(key=lambda row: row[0])
    return hits, [note for _at, note in notes], claims


def vocabulary():
    rows = [{"phrases": [example, *names[1:]], "sets": field, "control": "settings-body", "value": None,
             "reads_as": f"Sets {names[0]} after review, from {_limits(field, unit, unit)}."
                         + (f" Accepted units: {', '.join(labels(unit))}." if unit else "")}
            for field, names, unit, example in SPECS]
    rows.append({"phrases": ["30% land", "70% ocean", "30% of the surface is land"],
                 "sets": "target_land_fraction", "control": "settings-body", "value": None,
                 "reads_as": "Sets Land coverage after review; a share of ocean, sea or water sets "
                             "the rest as land. “30% of the people” is not read."})
    rows.append({"phrases": ["nine tectonic plates", "9 major tectonic plates"],
                 "sets": "n_plates", "control": "settings-body", "value": None,
                 "reads_as": "Sets the plate count after review. Plates with nothing about the "
                             "world beside them (“nine plates on the table”) are reported, not read."})
    rows.append({"phrases": ["radius 1200 km", "year of 300 days", "gravity 2 g"],
                 "sets": "", "control": "", "value": None,
                 "reads_as": "Reported, not read: a bare name does not say whose number it is. "
                             "Write planet radius, year length or surface gravity to set the planet's."})
    rows.append({"phrases": ["erosion passes 3", "Hadley cell edge 30 degrees"],
                 "sets": "", "control": "", "value": None,
                 "reads_as": "Reported, not read: every other Advanced setting written with a number "
                             "is named back with where it lives. Open all Advanced controls to set it."})
    return rows

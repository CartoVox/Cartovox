"""Explicit numeric setup instructions, offered for review before application."""
from __future__ import annotations

import math
import re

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
)
_NUMBER = r'([+-]?(?:\d+(?:\.\d*)?|\.\d+))'
_UNITS = {
    'km': r'km|kilomet(?:er|re)s?', 'm': r'km|m|met(?:er|re)s?',
    'm/s²': r'm/s(?:²|2)|met(?:er|re)s? per second squared',
    'hours': r'hours?|hrs?|h', 'days': r'days?', 'bar': r'bars?',
    'ppt': r'ppt|parts per thousand', 'lunar masses': r'lunar masses|lunar mass|moons?',
    'AU': r'au', '°C': r'°\s*c|degrees? c(?:elsius)?', '%': r'%|percent', '': '',
    '°':r'°|degrees?', 'solar masses':r'solar masses|solar mass',
    'solar luminosities':r'solar luminosities|solar luminosity',
    'mm/year':r'mm\s*/\s*(?:year|yr)|mm per year|millimet(?:er|re)s? per year',
    'km²':r'km[²2]|square kilomet(?:er|re)s?', 'Myr':r'myr|million years?',
}


def matches(text):
    """Return the same (match, table-row) shape as brief._matches, plus limits."""
    from .config import CONFIG, LIMITS
    hits, notes, claims = [], [], []
    for field, names, unit, example in SPECS:
        name = '(?:' + '|'.join(re.escape(name) for name in names) + ')'
        suffix = r'\s*(?:' + _UNITS[unit] + r')(?!\w)' if unit else r'(?![\w.])'
        pattern = re.compile(r'\b' + name + r'(?:\s+(?:of|is|at|equals|to))*\s*[:=]?\s*' + _NUMBER + suffix, re.I)
        for match in pattern.finditer(text):
            # A minimum, maximum, hypothetical or negated number is not an exact setting.
            prefix = text[max(0,match.start()-35):match.start()]
            if re.search(r'\b(?:no|not|without|avoid|maybe|perhaps|at least|at most)\s*$', prefix, re.I):
                continue
            claims.append((match, field))
            if re.match(r'\s*(?:to|through|or|[-–—]|±|\+/-|and)\s*[+-]?\d', text[match.end():], re.I):
                notes.append(f'“{match[0]}” begins a range or choice. Use one exact setting here, or a measured range in Limits.')
                continue
            value = float(match[1])
            if unit == 'm' and re.search(r'\bkm\b', match[0], re.I):
                value *= 1000
            if unit == '%': value /= 100
            if field == 'trench_depth_m': value = -abs(value)
            integer = isinstance(getattr(CONFIG,field), int)
            low, high = LIMITS.get(field, (-30000,0) if field=='trench_depth_m' else (0,30000))
            if not math.isfinite(value) or not low<=value<=high or integer and not value.is_integer():
                notes.append(f'“{match[0]}” is outside {field.replace("_"," ")} limits ({low:g}–{high:g}); no numeric change was proposed.')
                continue
            value = int(value) if integer else value
            label = f'{names[0].capitalize()}: {value:g}' + ('%' if unit=='%' else f' {unit}' if unit else '')
            if unit == '%': label = f'{names[0].capitalize()}: {value*100:g}%'
            hits.append((match, (pattern.pattern, {field:value}, label)))
    return sorted(hits,key=lambda row:row[0].start()), notes, claims


def vocabulary():
    from .config import LIMITS
    return [{'phrases':[example], 'sets':field, 'control':'settings-body', 'value':None,
             'reads_as':f'An exact {names[0]} instruction, applied only after review. '
                        + (f'Allowed values: {LIMITS[field][0]:g}–{LIMITS[field][1]:g} in saved setting units.' if field in LIMITS else 'Uses the existing Advanced setting.')}
            for field,names,unit,example in SPECS]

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
)
_NUMBER = r'([+-]?(?:\d+(?:\.\d*)?|\.\d+))'
_UNITS = {
    'km': r'km|kilomet(?:er|re)s?', 'm': r'km|m|met(?:er|re)s?',
    'm/s²': r'm/s(?:²|2)|met(?:er|re)s? per second squared',
    'hours': r'hours?|hrs?|h', 'days': r'days?', 'bar': r'bars?',
    'ppt': r'ppt|parts per thousand', 'lunar masses': r'lunar masses|lunar mass|moons?',
    'AU': r'au', '°C': r'°\s*c|degrees? c(?:elsius)?', '%': r'%|percent', '': '',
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

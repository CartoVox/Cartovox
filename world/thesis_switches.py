"""Explicit on/off and mode instructions, proposed through their owning controls."""
from __future__ import annotations

import re

# Named generation choices and city drawing, with no arbitrary field syntax.
SWITCHES = (
    ('tides_enabled', ('tides', 'tidal simulation')),
    ('coast_margin_typing', ('coast margin typing', 'tectonic coast typing')),
    ('glaciation_enabled', ('glaciation', 'glacial erosion')),
    ('resource_model_enabled', ('mineral resources', 'resource model')),
    ('fantasy_enabled', ('fantasy regions', 'impossible regions')),
    ('theme_volcanic', ('volcanic themes', 'fire themes')),
    ('theme_blight', ('blight themes', 'blighted themes')),
    ('theme_fey', ('fey themes', 'enchanted themes')),
    ('theme_ocean', ('ocean themes', 'oceanic themes')),
    ('theme_frost', ('frost themes', 'frozen themes')),
    ('theme_fungal', ('fungal themes', 'mushroom themes')),
    ('build_roads', ('generated roads', 'road network')),
    ('build_sea_lanes', ('generated sea lanes', 'sea lane network')),
    ('build_realms', ('generated realms', 'political realms')),
    ('generate_city_maps', ('city maps', 'city plans')),
    ('drawn_roads', ('authored roads', 'drawn roads')),
    ('drawn_sea_lanes', ('authored sea lanes', 'drawn sea lanes')),
    ('terrain_sea_level_auto', ('automatic foundation waterline', 'automatic heightmap waterline')),
    ('center_continents', ('automatic map centering', 'automatic continent centering')),
    ('draw_graticule', ('map graticule', 'atlas graticule')),
    ('draw_titles', ('atlas titles', 'map plate titles')),
)
MODES = (
    ('rotation_direction', ('rotation direction', 'planet rotation'), ('prograde', 'retrograde')),
    ('illumination_mode', ('illumination mode', 'light cycle'), ('rotating', 'fixed')),
    ('civilisation', ('settlement generation', 'civilisation mode', 'civilization mode'), ('full','authored','none')),
    ('realm_source', ('realm source', 'political realm source'), ('generated','authored')),
    ('generated_lore', ('generated lore', 'lore generation'), ('suggestions','none')),
    ('terrain_land_heights', ('foundation land heights', 'heightmap land heights'), ('auto','picture','guide','generated')),
    ('terrain_sea_floor', ('foundation seafloor heights', 'heightmap seafloor heights'), ('auto','picture','guide','generated')),
    ('land_relief', ('land relief mode', 'land relief'), ('generated','flat')),
    ('atlas_label_profile', ('atlas label profile', 'atlas labeling profile'), ('quiet','balanced','reference')),
    ('lake_display_profile', ('lake display profile', 'lake drawing profile'), ('scientific','balanced','major')),
    ('palette', ('atlas palette', 'map ground palette'), ('atlas','parchment')),
)
_UNCERTAIN = re.compile(
    r"\b(?:maybe|perhaps|possibly|might|could|not|never|without|avoid|"
    r"don't|do not|doesn't|does not|won't|will not)\s+(?:be\s+)?$", re.I)
_CHOICE = re.compile(r'\s*(?:(?:or|rather than)\b|and\s+(?:on|off|enabled|disabled|prograde|retrograde|rotating|fixed)\b)', re.I)


def matches(text):
    """Return setting-table hits and spans that own their explicit wording.

    Ownership includes an uncertain instruction, so 'maybe glaciation off'
    cannot accidentally ask the vague climate reader for a cold world.
    """
    hits, claims = [], []
    for field, names in SWITCHES:
        noun = '(?:' + '|'.join(re.escape(name) for name in names) + ')'
        pattern = re.compile(
            rf'\b(?:{noun}\s*(?:(?:is|are|set to)\s+|[:=]\s*)?'
            rf'(?P<state>on|off|enabled|disabled)|'
            rf'(?P<verb>enable|disable|turn on|turn off)\s+{noun})\b', re.I)
        for match in pattern.finditer(text):
            claims.append(match.span())
            if _UNCERTAIN.search(text[max(0, match.start()-40):match.start()]) or _CHOICE.match(text[match.end():]):
                continue
            value = (match['state'] or match['verb']).lower() in {'on', 'enabled', 'enable', 'turn on'}
            hits.append((match, (pattern.pattern, {field: value}, f'{names[0].capitalize()}: {"on" if value else "off"}')))
    for field, names, values in MODES:
        choice=re.compile(r'\s*and\s+(?:'+'|'.join(map(re.escape,values))+r')\b',re.I)
        pattern = re.compile(r'\b(?:' + '|'.join(map(re.escape, names))
            + r')\s*(?:(?:is|set to)\s+|[:=]\s*)?(' + '|'.join(values) + r')\b', re.I)
        for match in pattern.finditer(text):
            claims.append(match.span())
            if (_UNCERTAIN.search(text[max(0, match.start()-40):match.start()])
                    or _CHOICE.match(text[match.end():]) or choice.match(text[match.end():])):
                continue
            value = match[1].lower()
            hits.append((match, (pattern.pattern, {field:value}, f'{names[0].capitalize()}: {value}')))
    return sorted(hits, key=lambda row:row[0].start()), claims


def vocabulary():
    rows = [{'phrases': [*(f'{name} {state}' for name in names for state in ('on','off')), f'enable {names[0]}', f'disable {names[0]}'],
             'sets':field, 'control':'header-city-maps' if field=='generate_city_maps' else 'settings-body', 'value':None,
             'reads_as':f'Explicitly enable or disable {names[0]} after review. Other generation choices stay as supplied.'}
            for field,names in SWITCHES]
    rows.extend({'phrases':[f'{names[0]} {value}' for value in values],
                 'sets':field, 'control':'settings-body', 'value':None,
                 'reads_as':f'Choose the existing {names[0]} mode after review.'}
                for field,names,values in MODES)
    return rows

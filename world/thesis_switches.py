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
    ('draw_leylines', ('leyline drawing', 'drawn leylines')),
    ('atlas_memory_guard', ('atlas memory guard', 'atlas memory protection')),
    ('atlas_margin', ('atlas page margins', 'atlas map margins')),
    ('atlas_shelf_stroke', ('atlas shelf strokes', 'continental shelf strokes')),
    ('atlas_depth_contours', ('atlas depth contours', 'ocean depth contours')),
    ('atlas_sea_rhumbs', ('atlas sea rhumbs', 'sea compass lines')),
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
    ('terrain_image_mode', ('foundation image interpretation', 'heightmap image interpretation'),
        ('auto','heightfield','land-water','colour-map','transparent-mask','hypsometric-map','contour-map')),
    ('terrain_relief_placement', ('foundation relief placement', 'heightmap relief placement'), ('tectonic','coastal','interior','lowland')),
    ('terrain_ground', ('foundation ground treatment', 'heightmap ground treatment'), ('reconstruct','as_supplied')),
    ('magic_source', ('magic system source', 'magic origin'), ('geological','celestial','divine','biological','unknown')),
    ('magic_cost', ('magic system cost', 'magic cost'), ('low','moderate','high','catastrophic')),
    ('continent_contact', ('continental contact', 'continent contact mode'), ('connected','distant','out_of_contact')),
    ('name_apostrophe_policy', ('name apostrophe policy', 'place name apostrophes'), ('rare','forbid')),
    ('name_family_relation', ('name family relationship', 'language family relationship'), ('one_family','related_cluster','varied_world')),
)
#: Plain words for an existing mode. "Generate the physical world first;
#: leave settlements and realms for us to place later" is the Civilisation
#: choice that grows no towns or realms of its own and keeps the author's:
#: an audit's author had to find it among 35 Advanced fields.
_PLACES = r"(?:settlements?|towns?|cities|villages|places|realms?|kingdoms?|nations?|borders)"
PHRASES = (
    (re.compile(
        r"\b(?:leave|leaving|save|saving|keep|keeping)\s+(?:the\s+)?" + _PLACES
        + r"(?:\s*(?:,|and|&)\s*(?:the\s+)?" + _PLACES + r")*\s+(?:for\s+(?:us|me)\s+to\s+"
        r"(?:place|draw|add|make)(?:\s+(?:later|ourselves|myself))?|(?:for|until)\s+later|to\s+(?:us|me))|"
        r"\b(?:i|we)(?:'ll|\s+will)\s+(?:place|draw|add)\s+(?:the\s+|our\s+|my\s+)?" + _PLACES
        + r"(?:\s+(?:and|&)\s+(?:the\s+)?" + _PLACES + r")?\s+(?:ourselves|myself|later|by\s+hand)|"
        r"\b(?:generate|build|make)\s+(?:only\s+)?the\s+physical\s+world\s+first\b", re.I),
     {"civilisation": "authored", "realm_source": "authored"},
     "Civilisation: only the places and realms you make; no towns or realms generated"),
)
_UNCERTAIN = re.compile(
    r"\b(?:maybe|perhaps|possibly|might|could|not|never|without|avoid|"
    r"don't|do not|doesn't|does not|won't|will not)\s+(?:be\s+)?$", re.I)
_CHOICE = re.compile(r"\s*(?:(?:or|rather than)\b|and\s+(?:on|off|enabled|disabled|prograde|retrograde|"
                     r"rotating|fixed)\b)", re.I)


def _held(text, match):
    """Uncertain wording, or one of a choice: the author's to settle."""
    return bool(_UNCERTAIN.search(text[max(0, match.start() - 40):match.start()])
                or _CHOICE.match(text[match.end():]))


def matches(text):
    """Return setting-table hits and spans that own their explicit wording.

    Ownership includes an uncertain instruction, so 'maybe glaciation off'
    cannot accidentally ask the vague climate reader for a cold world.
    """
    hits, claims = [], []
    for field, names in SWITCHES:
        noun = "(?:" + "|".join(re.escape(name) for name in names) + ")"
        pattern = re.compile(
            rf"\b(?:{noun}\s*(?:(?:is|are|set to)\s+|[:=]\s*)?"
            rf"(?P<state>on|off|enabled|disabled)|"
            rf"(?P<verb>enable|disable|turn on|turn off)\s+{noun})\b", re.I)
        for match in pattern.finditer(text):
            claims.append(match.span())
            if _held(text, match):
                continue
            value = (match["state"] or match["verb"]).lower() in {"on", "enabled", "enable", "turn on"}
            label = f'{names[0].capitalize()}: {"on" if value else "off"}'
            hits.append((match, (pattern.pattern, {field: value}, label)))
    for field, names, values in MODES:
        # Human-readable spaces and the saved enum separators share one value.
        spellings = {value: re.escape(value).replace("_", r"[_ -]").replace(r"\-", r"[_ -]")
                     for value in values}
        choices = "|".join(spellings.values())
        another = re.compile(r"\s*and\s+(?:" + choices + r")\b", re.I)
        pattern = re.compile(r"\b(?:" + "|".join(map(re.escape, names))
                             + r")\s*(?:(?:is|set to)\s+|[:=]\s*)?(" + choices + r")\b", re.I)
        for match in pattern.finditer(text):
            claims.append(match.span())
            if _held(text, match) or another.match(text[match.end():]):
                continue
            value = next(value for value, spelling in spellings.items()
                         if re.fullmatch(spelling, match[1], re.I))
            hits.append((match, (pattern.pattern, {field: value}, f"{names[0].capitalize()}: {value}")))
    for pattern, values, label in PHRASES:
        for match in pattern.finditer(text):
            claims.append(match.span())
            if _held(text, match):
                continue
            hits.append((match, (pattern.pattern, dict(values), label)))
    return sorted(hits, key=lambda row: row[0].start()), claims


def vocabulary():
    rows = [{"phrases": [*(f"{name} {state}" for name in names for state in ("on", "off")),
                         f"enable {names[0]}", f"disable {names[0]}"],
             "sets": field, "value": None,
             "control": "header-city-maps" if field == "generate_city_maps" else "settings-body",
             "reads_as": f"Explicitly enable or disable {names[0]} after review. "
                         "Other generation choices stay as supplied."}
            for field, names in SWITCHES]
    rows.extend({"phrases": [f'{names[0]} {value.replace("_", " ").replace("-", " ")}' for value in values],
                 "sets": field, "control": "settings-body", "value": None,
                 "reads_as": f"Choose the existing {names[0]} mode after review."}
                for field, names, values in MODES)
    rows.append({"phrases": ["leave settlements and realms for later",
                             "we will place the towns ourselves",
                             "generate the physical world first"],
                 "sets": "civilisation", "control": "settings-body", "value": None,
                 "reads_as": "Choose Civilisation: only the places and realms you make, after "
                             "review. No towns or realms are generated; yours are kept."})
    return rows

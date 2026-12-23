"""Bounded, review-only geographic placement proposals from setup prose.

Cardinals refer to the whole equirectangular world sheet, never guessed
continents or named places. Accepted records use the described-region engine.
"""
from __future__ import annotations

import re
import hashlib
from typing import Any

ANCHORS = {
    "north": (45, 0), "south": (-45, 0), "east": (0, 90),
    "west": (0, -90), "northwest": (45, -90), "northeast": (45, 90),
    "southwest": (-45, -90), "southeast": (-45, 90), "centre": (0, 0),
}
RADII = {"small": 500, "medium": 1000, "large": 1600, "vast": 2200}
MAX_PLACES = 32
SEMANTICS = ("Directions refer to the whole map: north/south = latitude ±45°, "
             "east/west = longitude ±90°, centre = 0°, 0°. Diagonals combine "
             "these coordinates. Medium areas have a 1,000 km radius. Review "
             "and move each area before applying; these are approximate areas, "
             "not promises about an eventual continent.")
# Literal aliases are also understood by the described-region engine. Keep
# longer names first so "salt marsh" is one feature, rather than "marsh".
PLACEMENT_WORDS = (
    ('cave system','cave network','caves','caverns','underdark'),
    ('salt marsh','salt marshes','tidal marsh','tidal marshes','saltings'),
    ('mangrove coast','mangrove swamp','mangroves','mangrove'),
    ('peat bog','peat bogs','blanket bog','peatland','peatlands','bog','bogs'),
    ('fenland','fenlands','fen','fens'),
    ('moorland','moorlands','moor','moors'),
    ('reed bed','reed beds','reedbed','reedbeds'),
    ('flooded forest','swamp forest','cypress swamp','bayou','bayous'),
    ('grassland','grasslands','meadow','meadows','prairie'),
    ('deep lake','deep lakes','lake basin','lake','lakes'),
    ('great inland sea','inland sea','inland seas'),
    ('canyon','gorge','ravine','chasm','rift'),
    ('sea channel','sea passage','strait','straits','narrows','seaway'),
    ('lowland','lowlands','low country','flatland','floodplain','flood plain'),
    ('caldera','volcanic country'),
    ('icebound','frostbound','snowfields','permafrost'),
    ('ruins','ruin','fallen city','lost city'),
    ('holy site','shrine','temple','monastery','sanctum'),
    ('necropolis','tomb','tombs','barrow','barrows','crypt'),
    ('stronghold','fortress','citadel','tower'),
    ('ash waste','ash wastes','ashland','ashlands'),
    ('glass waste','glass wastes','glasswaste'),
    ('feywood','silverwood','enchanted woodland'),
    ('fungal forest','fungal','mushroom'),
    ('floating islands','floating island','floating isles','sky island','skyland'),
    ('drowned ruins','sunken country','submerged'),
    ('maelstrom','whirlpool','vortex'),
)
from .region_briefs import SAND_WORDS
MATERIAL_WORDS = tuple(tuple(dict.fromkeys((kind.lower(),*desert,
    *(word+' desert' for word in ground if 'desert' not in word.split()),*ground)))
                       for _key,kind,ground,desert in SAND_WORDS)
PLACEMENT_WORDS += MATERIAL_WORDS
_MATERIAL_FEATURE = re.compile(r'\b(?:'+'|'.join(re.escape(word) for word in sorted(
    {word for group in MATERIAL_WORDS for word in group},key=lambda word:(-len(word),word)))+r')\b',re.I)
_SCOPED_CLIMATE = r"(?:hot|cold|warm) (?:deserts?|forests?|woodlands?)"
_FEATURE = _SCOPED_CLIMATE + '|' + '|'.join(re.escape(word) for word in sorted(
    {word for group in PLACEMENT_WORDS for word in group},key=lambda word:(-len(word),word)))
_FEATURE += r"|mountain ranges?|mountains?|highlands?|hills?|forests?|woodlands?|deserts?|rainforests?|jungles?|steppes?|tundra|volcanoes?|swamps?|marshes|wetlands?|plains?"
_DIAGONAL = r"north[ -]?west|north[ -]?east|south[ -]?west|south[ -]?east"
_DIRECTION = rf"(?:{_DIAGONAL})(?:ern)?|north(?:ern)?|south(?:ern)?|east(?:ern)?|west(?:ern)?|cent(?:re|er)|middle|central"
_PATTERN = re.compile(
    rf"\b(?:(?P<size>small|large|vast|medium)\s+)?(?P<feature>{_FEATURE})\b"
    rf"\s+(?:(?:should|must)\s+be\s+|(?:lie|lies|sit|sits)\s+)?"
    rf"(?:(?:in|to|across|at|on)\s+(?:the\s+)?|covers\s+(?:the|its)\s+)"
    rf"(?P<where>{_DIRECTION})\b", re.I)
#: "Northern mountains", "vast south-eastern forests".
_ADJECTIVE_PATTERN = re.compile(
    rf"\b(?:(?P<size>small|large|vast|medium)\s+)?(?P<where>(?:{_DIAGONAL})(?:ern)?|"
    rf"northern|southern|eastern|western|central)\s+(?P<feature>{_FEATURE})\b", re.I)
#: A bounded subject such as "the southern one is a hot desert".
_CLIMATE_SUBJECT = re.compile(
    rf"\b(?:the\s+)?(?P<where>{_DIRECTION})(?:\s+(?:one|continent|side|half|lands?))?"
    rf"\s+(?:is|are|has|have|holds?)\s+(?:(?:a|an)\s+)?"
    rf"(?:(?P<size>small|large|vast|medium)\s+)?(?P<feature>{_SCOPED_CLIMATE})\b", re.I)
_SCOPED_CLIMATE_WORDS = re.compile(_SCOPED_CLIMATE, re.I)


def scoped_climates(text):
    """Local temperature phrases that take priority over a generic zone match."""
    return [match for match in _matches(text)
            if _SCOPED_CLIMATE_WORDS.fullmatch(match.group("feature"))]


#: Where one placed feature ends and the next begins inside a clause.
_JOIN = re.compile(r"\b(?:and|then|but|while|whereas)\b", re.I)
_UNCERTAIN = re.compile(r"\b(?:maybe|perhaps|possibly|might|could|either|or)\b", re.I)
#: A negation of the feature itself, just before it: "no desert in the
#: south", "not a jungle in the east", "few deserts in the north".
_FEATURE_NEGATION = re.compile(
    r"\b(?:(?:no|not|never|without|avoid|avoiding|few|fewer|less|hardly any|"
    r"scarcely any|barely any|lacks?|lacking|free of|none of the)|"
    r"(?:don't|do not|doesn't|does not|won't|will not)(?:\s+[a-z]+)?)"
    r"\s+(?:(?:a|an|any|the|some)\s+)?$", re.I)


def negates_feature(text, start):
    """Whether the words just before ``start`` negate the feature there."""
    return bool(_FEATURE_NEGATION.search(text[max(0, start - 40):start]))


def _matches(text):
    """Every placed feature in ``text``, in order, overlaps dropped."""
    found = sorted([*_PATTERN.finditer(text), *_ADJECTIVE_PATTERN.finditer(text),
                    *_CLIMATE_SUBJECT.finditer(text)],
                   key=lambda match: (match.start(), -match.end()))
    kept = []
    for match in found:
        if not kept or match.start() >= kept[-1].end():
            kept.append(match)
    return kept


def _direction(word):
    word = re.sub(r"[ -]", "", word.lower())
    if word.endswith("ern") and word[:-3] in ANCHORS:
        word = word[:-3]
    return {"center": "centre", "middle": "centre", "central": "centre"}.get(word, word)


def _singular(feature):
    """One identity for "forest" and "forests", "marsh" and "marshes"."""
    if feature.endswith("es") and feature[:-2].endswith(("sh", "ch", "o", "x")):
        return feature[:-2]
    return feature[:-1] if feature.endswith("s") else feature


#: How one placed feature can be written, with "{}" for the feature.
PLACEMENT_FORMS = (
    "{} in the north", "{} near Ember",
    "{} at 25 N, 60 W with radius 500 miles", "{} at 25 N, 60 W with diameter 600 miles",
    "{} at 25 N, 60 W with size 400 km by 800 km", "{} at latitude -25 longitude 60",
    "{} 300 miles east of Ember", "{} 500 km on bearing 75 degrees from Ember",
    "{} 25% of the way from Ember to Frost", "{} at Ember with radius 200 miles",
    "{} 300 miles east of Ember with diameter 600 km",
    "{} 25% of the way from Ember to Frost with size 400 by 800 km",
    "{} at 25 N, 60 W with area 500000 km²", "{} at Ember with area 0.2% of planet",
    "{} 25% of the way from Ember to Frost with rectangular area 500000 km² at ratio 2:1",
)


def vocabulary():
    from .region_briefs import read_description, explain
    return [{"phrases": [form.format(group[0]) for form in PLACEMENT_FORMS] + list(group[1:]),
             "sets": "region_briefs", "control": "brief-placed-features", "value": None,
             "reads_as": explain(read_description(group[0]))
             + " Add a map direction or named anchor to an alias, then review the proposed area. "
               "Named anchors need a unique saved location."}
            for group in PLACEMENT_WORDS]


def _segments(clause):
    """A clause cut at "and"/"then" between two placed features.

    "Mountains in the northwest and forests in the south" is two requests;
    "mountains and forests in the north" stays one, and is left for the
    author because it gives two features one place.
    """
    matches = _matches(clause)
    pieces, at = [], 0
    for before, after in zip(matches, matches[1:]):
        join = _JOIN.search(clause, before.end(), after.start())
        if join:
            pieces.append((at, clause[at:join.start()]))
            at = join.end()
    pieces.append((at, clause[at:]))
    return pieces


def _held(visible, matches, feature_word):
    """Why a clause's placed feature is left for the author, or ''."""
    if any(negates_feature(visible, match.start()) for match in matches):
        return "Negative requests do not add a feature."
    if (_UNCERTAIN.search(visible)
            or len(re.findall(rf"\b(?:{_DIRECTION})\b", visible, re.I)) > 1):
        return "Uncertain or competing locations need your choice."
    if re.search(r"\b(?:of|near|beside|beyond|between)\b", visible, re.I):
        return "Relative or named locations need manual placement."
    if len(matches) > 1 or len(feature_word.findall(visible)) > 1:
        return "Several features in one clause need separate locations."
    return ""


def read_places(text: Any, *, read_spans=(), anchors=None, radius_km=6100.) -> dict:
    """Return proposals and visible leftovers; never mutate authored input.

    One clause at a time bounds uncertainty; clauses are cut at commas and
    at "and" between two placed features. A place relative to a town, a
    named landmass, or several competing directions is not guessed. Words
    the placed-climate reader already read (``read_spans``) are its own:
    they are neither proposed again nor reported as left over.

    An area's id is its feature and direction, never where the words sit,
    so editing earlier prose does not re-offer an area already applied.
    """
    source = str(text or "")[:12000]
    # A named material in a world-map area needs its complete feature phrase.
    # Keep the established continent-relative climate-zone grammar intact.
    materials = [match.span() for match in _MATERIAL_FEATURE.finditer(source)]
    read_spans = [(start, end) for start, end in read_spans
                  if re.search(r"\b(?:continent|landmass|island)\b", source[start:end], re.I)
                  or not any(left <= start < right for left, right in materials)]
    from .thesis_relations import read_relations
    from .thesis_coordinates import read_coordinates
    proposals, leftovers, spans = read_relations(source, _FEATURE, anchors or [], RADII, radius_km)
    coordinates, coordinate_notes, coordinate_spans = read_coordinates(source, _FEATURE, RADII, radius_km)
    proposals.extend(coordinates)
    leftovers.extend(coordinate_notes)
    spans.extend(coordinate_spans)
    proposals.sort(key=lambda row: row["at"])
    seen = {}
    feature_word = re.compile(rf"\b(?:{_FEATURE})\b", re.I)
    for clause_match in re.finditer(r"[^,;.!?]+", source):
        for offset, piece in _segments(clause_match.group(0)):
            base = clause_match.start() + offset
            if any(base < end and start < base + len(piece) for start, end in spans):
                continue
            visible = "".join(" " if any(start <= base + index < end for start, end in read_spans)
                              else char for index, char in enumerate(piece))
            words = piece.strip()
            matches = _matches(visible)
            if not matches:
                if feature_word.search(visible):
                    leftovers.append({"text": words, "reason": "No supported map direction; place this area manually."})
                continue
            reason = _held(visible, matches, feature_word)
            if reason:
                spans.extend((base + match.start(), base + match.end()) for match in matches)
                leftovers.append({"text": words, "reason": reason})
                continue
            match = matches[0]
            start, end = base + match.start(), base + match.end()
            if len(proposals) >= MAX_PLACES:
                leftovers.append({"text": words, "reason": f"{MAX_PLACES} proposed areas is the limit; place additional areas manually."})
                continue
            direction = _direction(match.group("where"))
            feature = match.group("feature").lower()
            size = (match.group("size") or "medium").lower()
            key = f"{_singular(feature)}|{direction}"
            seen[key] = seen.get(key, 0) + 1
            identity = hashlib.sha256(key.encode()).hexdigest()[:12]
            lat, lon = ANCHORS[direction]
            from .region_briefs import normalise_region, read_description, explain
            region = normalise_region({"id": f"edit_thesis_{identity}" + (f"_{seen[key]}" if seen[key] > 1 else ""),
                                       "shape": "circle", "name": f"{feature.capitalize()} · {direction}", "text": feature,
                                       "lat": lat, "lon": lon, "radius_km": RADII[size]})
            proposals.append({"id": region["id"], "at": start, "evidence": words,
                              "feature": feature, "where": direction, "size": size,
                              "region": region, "reading": explain(read_description(feature), region)})
            spans.append((start, end))
            tail = visible[match.end():].strip()
            if tail:
                leftovers.append({"text": tail, "reason": "This extra detail was not interpreted; retain it as your description."})
    if len(proposals) > MAX_PLACES:
        leftovers.extend({"text": row["evidence"], "reason": f"{MAX_PLACES} proposed areas is the limit."}
                         for row in proposals[MAX_PLACES:])
    return {"proposals": proposals[:MAX_PLACES], "leftovers": leftovers, "note": SEMANTICS,
            "max_places": MAX_PLACES, "spans": spans}


def normalise_places(raw):
    """Bounded finite, local areas; retain authored prose and IDs exactly."""
    import math
    from .region_briefs import normalise_region
    result, seen = [], set()
    for index, item in enumerate(raw if isinstance(raw, (list, tuple)) else []):
        try:
            region = normalise_region(item, index)
        except (ValueError, TypeError, OverflowError):
            region = None
        if not region or region['id'] in seen:
            continue
        if not -90 <= region['lat'] <= 90 or not -180 <= region['lon'] <= 180:
            continue
        if region['shape'] == 'circle' and not 10 <= region['radius_km'] <= 2500:
            continue
        if region['shape'] != 'circle' and any(not math.isfinite(region.get(key, 0)) or not 0 < region.get(key, 0) <= bound for key, bound in [('lat_span_deg', 90), ('lon_span_deg', 180)]):
            continue
        region['text'] = region['text'][:4000]
        region['name'] = region['name'][:160]
        result.append(region)
        seen.add(region['id'])
        if len(result) == MAX_PLACES:
            break
    return result


def materialise_places(world_dir, brief, radius_km=None):
    """Install initial author areas; saved edits and deletions win on rebuild.

    Called only when creating a world, not whenever its brief is read.
    ``radius_km`` is the new world's globe, which the areas are measured on.
    """
    from .region_briefs import on_planet
    regions = normalise_places((brief or {}).get('region_briefs'))
    if radius_km:
        regions = [on_planet(row, radius_km) for row in regions]
    from .edit_schema import normalise_operation
    regions = [normalise_operation('region_briefs', row, index) for index, row in enumerate(regions)]
    if not regions:
        return
    from .override import get_world_overrides, save_world_overrides
    saved = get_world_overrides(world_dir)
    existing = saved.get('region_briefs') or []
    ids = {row.get('id') for row in existing}
    saved['region_briefs'] = existing + [row for row in regions if row['id'] not in ids]
    save_world_overrides(world_dir, saved)


def preview_places(cfg, grid, elevation, land, regions):
    """Apply the existing terrain/climate authorship to a candidate card.

    Forest shading indicates the authored canopy area; it is explicitly
    conditional on climate, as the generation woodland multiplier is.
    """
    import numpy as np
    from .region_briefs import terrain_operations, climate_masks, on_planet, region_mask, read_region, explain
    from .override import apply_elevation_nudges
    from .card_climate import solve, aridity, TINTS
    from .climate_zones import apply_zones, climate_holds
    regions = [on_planet(region, cfg.radius_km) for region in normalise_places(regions) if region["enabled"]]
    # A card has no plates to build a mountain guide on: its mountains are
    # stamped, as a world whose map gives its own heights stamps them.
    operations = terrain_operations(regions, mountain_guide=False)
    ground = (apply_elevation_nudges(grid, elevation.copy(), operations,
                                     gravity_ms2=getattr(cfg, "gravity", None))
              if operations else elevation)
    ground_land = ground > 0
    masks, climates = climate_masks(grid, regions)
    climate = solve(cfg, grid, ground, ground_land) if masks or any(read_region(r)['vegetation'] for r in regions) else None
    if climate is not None:
        apply_zones(climate, grid, ground_land, [], cfg=cfg, masks=masks, mask_climates=climates, seed=cfg.seed, elevation=ground)
    colour, alpha = np.zeros(land.shape + (3,)), np.zeros(land.shape)
    reports = []
    for region in regions:
        if not region["enabled"]:
            continue
        mask = region_mask(grid, region) & ground_land
        reading = read_region(region)
        kept = mask
        tint = None
        if reading['climate'] and climate is not None:
            kept = mask & climate_holds(reading['climate'], temp_annual=climate.temp_annual, temp_coldest=climate.temp_coldest, aridity=aridity(cfg, climate))
            tint = TINTS.get(reading['climate'])
        elif reading['vegetation'] == 'forest' and climate is not None:
            kept = mask & (aridity(cfg, climate) >= 1) & (climate.temp_warmest > 10)
            tint = (66, 115, 69)
        if tint is not None:
            colour[kept] = tint
            alpha[kept] = 0.7
        reports.append({'id': region['id'], 'name': region['name'], 'reading': explain(reading, region),
                        'land_cells': int(mask.sum()), 'climate_compatible_cells': int(kept.sum()),
                        'note': 'Approximate authored area; forest remains conditional on climate.'})
    return ground, ground_land, (colour, alpha) if alpha.any() else None, reports


def affirmative_zones(text, zones):
    """Thesis proposals only; rule-zone parsing retains its negative checks.

    Only a negation of the climate itself drops a zone. The rest of its
    sentence says something else: "a desert in the south with few rivers",
    "the western desert has no oases", "less rain than the north" and "or
    the east" leave the desert where the sentence put it. Dropping those
    sent the word "desert" back to a planet-wide arid setting.
    """
    return [row for row in zones if not negates_feature(text, row['start'])]

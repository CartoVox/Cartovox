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
MAX_PLACES = 8
SEMANTICS = ("Directions refer to the whole map: north/south = latitude ±45°, "
             "east/west = longitude ±90°, centre = 0°, 0°. Diagonals combine "
             "these coordinates. Medium areas have a 1,000 km radius. Review "
             "and move each area before applying; these are approximate areas, "
             "not promises about an eventual continent.")
_FEATURE = r"mountain ranges?|mountains?|highlands?|hills?|forests?|woodlands?|deserts?|rainforests?|jungles?|steppes?|tundra|volcanoes?|swamps?|marshes|wetlands?|plains?"
_DIRECTION = r"north[ -]?west|north[ -]?east|south[ -]?west|south[ -]?east|north(?:ern)?|south(?:ern)?|east(?:ern)?|west(?:ern)?|cent(?:re|er)|middle|central"
_PATTERN = re.compile(
    rf"\b(?:(?P<size>small|large|vast|medium)\s+)?(?P<feature>{_FEATURE})\b"
    rf"\s+(?:(?:should|must)\s+be\s+|(?:lie|lies|sit|sits)\s+)?"
    rf"(?:in|to|across|at|on)\s+(?:the\s+)?(?P<where>{_DIRECTION})\b", re.I)
_NEGATIVE = re.compile(r"\b(?:no|not|without|avoid|never|don't|do not|few|less)\b", re.I)
_UNCERTAIN = re.compile(r"\b(?:maybe|perhaps|possibly|might|could|either|or)\b", re.I)


def read_places(text: Any, *, legacy_spans=()) -> dict:
    """Return proposals and visible leftovers; never mutate authored input.

    One clause at a time bounds negation and uncertainty. A place relative
    to a town, a named landmass, or several competing directions is not
    guessed. Existing legacy climate phrases remain in their old pipeline.
    """
    source = str(text or "")[:12000]
    proposals, leftovers, spans = [], [], []
    for clause_match in re.finditer(r"[^,;.!?]+", source):
        clause = clause_match.group(0).strip()
        matches = list(_PATTERN.finditer(clause))
        if not matches:
            if re.search(rf"\b(?:{_FEATURE})\b", clause, re.I):
                leftovers.append({"text": clause, "reason": "No supported map direction; place this area manually."})
            continue
        reason = ("Negative requests do not add a feature." if _NEGATIVE.search(clause)
                  else "Uncertain or competing locations need your choice." if _UNCERTAIN.search(clause) or len(list(re.finditer(rf"\b(?:{_DIRECTION})\b", clause, re.I))) > 1
                  else "Relative or named locations need manual placement." if re.search(r"\b(?:of|near|beside|beyond|between)\b", clause, re.I)
                  else "Several features in one clause need separate locations." if len(matches) > 1 or len(list(re.finditer(rf"\b(?:{_FEATURE})\b", clause, re.I))) > 1
                  else "")
        if reason:
            for match in matches:
                start = clause_match.start() + clause_match.group(0).find(clause) + match.start()
                spans.append((start, start + len(match.group(0))))
            leftovers.append({"text": clause, "reason": reason})
            continue
        match = matches[0]
        start = clause_match.start() + clause_match.group(0).find(clause) + match.start()
        end = start + len(match.group(0))
        if any(start < span[1] and span[0] < end for span in legacy_spans):
            continue
        if len(proposals) >= MAX_PLACES:
            leftovers.append({"text": clause, "reason": "Eight proposed areas is the limit; place additional areas manually."})
            continue
        direction = re.sub(r"[ -]", "", match.group("where").lower())
        direction = {"northern": "north", "southern": "south", "eastern": "east", "western": "west", "center": "centre", "middle": "centre", "central": "centre"}.get(direction, direction)
        feature = match.group("feature").lower()
        size = match.group("size") or "medium"
        lat, lon = ANCHORS[direction]
        from .region_briefs import normalise_region, read_description, explain
        region = normalise_region({"id": f"edit_thesis_{start:08d}_{hashlib.sha256((feature + direction + size).encode()).hexdigest()[:8]}", "shape": "circle", "name": f"{feature.capitalize()} · {direction}", "text": feature, "lat": lat, "lon": lon, "radius_km": RADII[size]})
        proposals.append({"id": region["id"], "at": start, "evidence": clause,
                          "feature": feature, "where": direction, "size": size,
                          "region": region, "reading": explain(read_description(feature), region)})
        spans.append((start, end))
        tail = clause[match.end():].strip()
        if tail:
            leftovers.append({"text": tail, "reason": "This extra detail was not interpreted; retain it as your description."})
    return {"proposals": proposals, "leftovers": leftovers, "note": SEMANTICS,
            "max_places": MAX_PLACES, "spans": spans}


def normalise_places(raw):
    """Eight finite, local areas; retain authored prose and IDs exactly."""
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


def materialise_places(world_dir, brief):
    """Install initial author areas; saved edits and deletions win on rebuild.

    Called only when creating a world, not whenever its brief is read.
    """
    regions = normalise_places((brief or {}).get('region_briefs'))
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
    from .region_briefs import terrain_operations, climate_masks, region_mask, read_description, explain
    from .override import apply_elevation_nudges
    from .card_climate import solve, aridity, TINTS
    from .climate_zones import apply_zones, climate_holds
    regions = [region for region in normalise_places(regions) if region["enabled"]]
    operations = terrain_operations(regions)
    ground = apply_elevation_nudges(grid, elevation.copy(), operations) if operations else elevation
    ground_land = ground > 0
    masks, climates = climate_masks(grid, regions)
    climate = solve(cfg, grid, ground, ground_land) if masks or any(read_description(r['text'])['vegetation'] for r in regions) else None
    if climate is not None:
        apply_zones(climate, grid, ground_land, [], cfg=cfg, masks=masks, mask_climates=climates, seed=cfg.seed)
    colour, alpha = np.zeros(land.shape + (3,)), np.zeros(land.shape)
    reports = []
    for region in regions:
        if not region["enabled"]:
            continue
        mask = region_mask(grid, region) & ground_land
        reading = read_description(region['text'])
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


#: A negation of the feature itself, just before it: "no desert in the
#: south", "not a jungle in the east", "few deserts in the north".
_FEATURE_NEGATION = re.compile(
    r"\b(?:no|not|never|without|few|fewer|less|hardly any|scarcely any|"
    r"barely any|lacks?|lacking|free of|none of the)\s+(?:(?:a|an|any|the)\s+)?$", re.I)


def negates_feature(text, start):
    """Whether the words just before ``start`` negate the feature there."""
    return bool(_FEATURE_NEGATION.search(text[max(0, start - 40):start]))


def affirmative_zones(text, zones):
    """Thesis proposals only; rule-zone parsing retains its negative checks.

    Only a negation of the climate itself drops a zone. The rest of its
    sentence says something else: "a desert in the south with few rivers",
    "the western desert has no oases", "less rain than the north" and "or
    the east" leave the desert where the sentence put it. Dropping those
    sent the word "desert" back to a planet-wide arid setting.
    """
    return [row for row in zones if not negates_feature(text, row['start'])]

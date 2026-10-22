"""Reviewable feature placements relative to explicitly located author places."""
from __future__ import annotations

import hashlib
import math
import re

from .brief_placement import destination, midpoint, interpolate
from .brief_units import NUMBER, convert, pattern as unit_pattern, value
from .thesis_dimensions import SUFFIX, geometry

BEARINGS = {"north": 0, "northeast": 45, "east": 90, "southeast": 135,
            "south": 180, "southwest": 225, "west": 270, "northwest": 315}


def _name(text):
    return " ".join(str(text or "").strip().strip("\"“”'").casefold().split())


def _point(row):
    if not isinstance(row, dict):
        return None
    point = row.get("homeland") or row
    try:
        lat, lon = float(point["lat"]), float(point["lon"])
        if math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180:
            return lat, lon
    except (KeyError, ValueError, TypeError, OverflowError):
        pass
    return None


#: What follows "at" or "near" that is not an anchor's name: a map direction
#: ("a desert at the centre"), which the direction reader places, or the
#: middle of the land itself ("an inland sea at its heart"), which is the
#: world's shape and is read as such. Taking either for an unknown anchor
#: swallowed the words, and with them the inland sea a continent was to hold.
_NOT_AN_ANCHOR = re.compile(
    r"(?:the\s+)?(?:north[ -]?east|north[ -]?west|south[ -]?east|south[ -]?west|"
    r"north|south|east|west|cent(?:re|er)|middle)(?:ern)?"
    r"|(?:its|their|the|this|that)\s+(?:very\s+)?(?:heart|cent(?:re|er)|core|middle|midst)"
    r"(?:\s+of\s+(?:the\s+|this\s+|that\s+)?(?:world|map|land|lands|continent|"
    r"landmass|planet))?", re.I)


def _pattern(feature_pattern):
    # Quoted names can contain "and". Unquoted names must be an exact match.
    name = r'(?:"[^"\n]+"|“[^”\n]+”|[^,;.!?\n]+?)'
    km = unit_pattern("km")
    direction = r"north[ -]?east|north[ -]?west|south[ -]?east|south[ -]?west|north|south|east|west"
    return re.compile(
        rf"\b(?:(?P<size>small|medium|large|vast)\s+)?(?P<feature>{feature_pattern})\b\s+"
        rf"(?:(?:in|to)\s+(?:the\s+)?)?(?:"
        rf"(?:(?P<distance>{NUMBER})\s*(?P<unit>{km})\s+)?(?P<direction>{direction})\s+of\s+(?P<anchor>{name})"
        rf"|(?P<bearing_distance>{NUMBER})\s*(?P<bearing_unit>{km})\s+(?:on\s+)?bearing\s+"
        rf"(?P<bearing>{NUMBER})\s*(?:°|degrees?)\s+from\s+(?P<bearing_anchor>{name})"
        rf"|(?P<percent>{NUMBER})\s*(?:%|percent)\s+(?:of\s+the\s+way\s+)?from\s+(?P<route_first>{name})"
        rf"\s+to\s+(?P<route_second>{name})"
        rf"|near\s+(?P<near>{name})|at\s+(?!(?:[+-]?(?:\d|\.\d)|latitude\b))(?P<at>{name})"
        rf"|between\s+(?P<first>{name})\s+and\s+(?P<second>{name})){SUFFIX}"
        r"(?=\s*(?:[,;!?\n]|\.(?!\d)|$))", re.I)


def read_relations(text, feature_pattern, anchors, radii, radius_km):
    from .region_briefs import normalise_region, read_description, explain
    from .thesis_places import negates_feature
    known = {}
    for row in anchors[:128] if isinstance(anchors, list) else []:
        point = _point(row)
        if point and _name(row.get("name")):
            known.setdefault(_name(row["name"]), []).append(point)
    proposals, leftovers, spans = [], [], []
    for match in _pattern(feature_pattern).finditer(text):
        single = match["at"] or match["near"]
        if (single and _name(single) not in known
                and _NOT_AN_ANCHOR.fullmatch(single.strip())):
            continue
        spans.append((match.start(), match.end()))
        evidence = match[0]

        def leave(reason):
            leftovers.append({"text": evidence, "reason": reason})
        before = text[max(0, match.start() - 30):match.start()]
        if (negates_feature(text, match.start())
                or re.search(r"\b(?:maybe|perhaps|possibly|might|could)\s*$", before, re.I)):
            leave("Negative or uncertain placement needs your choice.")
            continue
        pair = match["first"] or match["route_first"]
        if pair:
            names = [pair, match["second"] or match["route_second"]]
        else:
            names = [match["anchor"] or match["near"] or match["at"] or match["bearing_anchor"]]
        points = [known.get(_name(name), []) for name in names]
        if any(len(rows) != 1 for rows in points):
            leave("Name each anchor uniquely and give it a location in your geographic areas or realm roster.")
            continue
        point = points[0][0]
        written = match["distance"] or match["bearing_distance"]
        distance = convert(value(written) if written else 1000.,
                           match["unit"] or match["bearing_unit"] or "km", "km")
        if (not match["route_first"] and not match["at"]
                and not 1 <= distance <= min(12000, math.pi * radius_km)):
            leave("Use a distance from 1 to 12,000 km, within half the planet circumference.")
            continue
        if pair:
            fraction = value(match["percent"]) / 100 if match["percent"] else .5
            if not 0 <= fraction <= 1:
                leave("A position along the route needs 0 to 100 percent.")
                continue
            if match["route_first"]:
                point = interpolate(point, points[1][0], fraction)
            else:
                point = midpoint(point, points[1][0])
            if point is None:
                leave("Opposite points have no unique midpoint; place this area manually.")
                continue
        elif match["direction"]:
            point = destination(point, BEARINGS[re.sub(r"[ -]", "", match["direction"].lower())],
                                distance, radius_km)
        elif match["bearing"]:
            bearing = value(match["bearing"])
            if not 0 <= bearing <= 360:
                leave("Use a bearing from 0 to 360 degrees clockwise from north.")
                continue
            point = destination(point, bearing, distance, radius_km)
        feature = match["feature"].lower()
        key = f'{feature}|{match["direction"] or "near" if not pair else "between"}|{names}|{distance}'
        if match["bearing"]:
            key += f'|bearing:{match["bearing"]}'
        if match["percent"]:
            key += f'|fraction:{match["percent"]}'
        if match["at"]:
            key += "|at"
        try:
            dimensions = geometry(match["dimensions"], round(point[0], 6), radius_km,
                                  radii[match["size"] or "medium"])
        except (TypeError, ValueError, OverflowError) as error:
            leave(str(error))
            continue
        if match["dimensions"]:
            key += "|dimensions:" + " ".join(match["dimensions"].casefold().split())
        identity = hashlib.sha256(key.encode()).hexdigest()[:12]
        region = normalise_region({"id": f"edit_thesis_relative_{identity}", **dimensions,
                                   "name": f'{feature.capitalize()} · {" / ".join(name.strip(chr(34)) for name in names)}',
                                   "text": feature, "lat": round(point[0], 6), "lon": round(point[1], 6)})
        proposals.append({"id": region["id"], "at": match.start(), "evidence": evidence,
                          "feature": feature, "where": "relative", "size": match["size"] or "medium",
                          "region": region,
                          "reading": explain(read_description(feature), region)
                          + " Reviewed coordinates are fixed when applied; later anchor edits do not move this area."})
    return proposals, leftovers, spans

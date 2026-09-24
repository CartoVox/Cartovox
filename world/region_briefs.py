"""Draw a shape on the map and say what belongs there.

An author asked for this almost exactly:

    "I think it would be really neat to be able to draw a circle or square on
    the map and then sort of describe what needs to go there, like for
    example, if I put a circle to the north of a town and said that there
    needs to be a cave system there or put a circle on one of my islands and
    say that it's volcanic"

Two things have to be true for that to be worth having, and they pull against
each other.

It has to *do* something. A shape with a sentence attached that changes
nothing is a sticky note, and the request plainly means "there needs to be a
cave system there", not "remind me there is one". So a brief that names
something CartoVox can place gets it placed: a named region on the map, in
the codex and in the gazetteer, with the author's own words as its lore, and
where the words describe ground rather than a landmark, the terrain under it
moves.

And it has to be honest about the rest. A reader who writes three sentences
and watches one of them take effect should be told which one, rather than
left to guess whether the other two were understood, ignored, or silently
misread. So reading a brief reports what it acted on *and what it did not*,
in the author's own words -- the same contract the world thesis keeps.

What this deliberately does not do is guess. There is no attempt to infer
that "a place of old sorrow" means a blighted waste. Unrecognised text is
kept verbatim as canon and reported as unread, which is the truthful outcome
and leaves the author in charge of their own prose.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

from .fantasy import FANTASY_INDEX

SCHEMA_VERSION = 1

#: Shapes an author can draw. A circle is a centre and a radius; a rectangle
#: is a pair of corners. Nothing else is accepted, because a shape the
#: renderer cannot draw is a region nobody can find again.
SHAPES = ("circle", "rect")


def _term(words: Iterable[str], *, kind: str = "", fantasy: str = "",
          terrain: str = "", climate: str = "", hydrology: str = "",
          says: str = "") -> Dict[str, Any]:
    return {"words": tuple(words), "kind": kind, "fantasy": fantasy,
            "terrain": terrain, "climate": climate, "hydrology": hydrology,
            "says": says}


#: What CartoVox can act on, and what each word actually causes.
#:
#: `fantasy` names one of the painted region types, so the place appears on
#: the map, in the codex and in the gazetteer. `kind` is the label a reader
#: sees. `terrain` moves the ground: a volcanic island should stand higher and
#: rougher than the sea around it, and a drowned ruin should not. `climate`
#: pulls the solved rain and warmth toward a desert, a steppe, a rainforest,
#: cold or warm country (see `world.climate_zones`). `hydrology` "sealed" is
#: built-over ground: no river rises on it and no lake stands on it, which
#: is what an author meant by "it keeps trying to put rivers in my manmade
#: city".
#:
#: Phrases are matched before single words, so "cave system" is read as caves
#: rather than as the word "system".
VOCABULARY: Tuple[Dict[str, Any], ...] = (
    _term(("cave system", "caves", "cavern", "caverns", "cave network",
           "underdark", "catacomb", "catacombs"),
          kind="Cave system", terrain="rough",
          says="a cave system, with the ground above it broken"),
    _term(("volcano", "volcanic", "volcanoes", "caldera", "lava"),
          kind="Volcanic country", fantasy="firelands", terrain="raise",
          says="volcanic country, standing higher and rougher"),
    _term(("ashland", "ashlands", "ashen", "ash waste", "cinder"),
          kind="Ashlands", fantasy="ashland",
          says="ashlands"),
    _term(("ruin", "ruins", "ruined", "fallen city", "lost city"),
          kind="Ruins", says="ruins"),
    _term(("blight", "blighted", "blightland", "cursed", "waste"),
          kind="Blighted waste", fantasy="blightland",
          says="a blighted waste"),
    _term(("fey", "feywood", "enchanted", "silverwood", "faerie"),
          kind="Silverwood", fantasy="feywood",
          says="fey woodland"),
    _term(("fungal", "fungus", "mushroom", "myconid"),
          kind="Fungal forest", fantasy="fungal",
          says="fungal forest"),
    _term(("frozen", "frostbound", "frostbitten", "glacial", "icebound"),
          kind="Frostbound reach", fantasy="frostbound", climate="cold",
          says="frostbound country, colder than the land around it"),
    _term(("desert", "deserts", "arid", "dunes", "dune sea", "sand sea",
           "sands", "badlands", "salt flats", "wasteland"),
          kind="Desert", climate="desert",
          says="desert, far drier than the land around it"),
    _term(("steppe", "steppes", "scrubland", "semi-arid", "dry grassland",
           "dry plains"),
          kind="Steppe", climate="dry",
          says="dry steppe"),
    _term(("jungle", "jungles", "rainforest", "rain forest", "cloud forest",
           "lush", "verdant"),
          kind="Rainforest", climate="wet",
          says="wet, green country"),
    _term(("tundra", "permafrost", "snowbound", "snowfields"),
          kind="Tundra", climate="cold",
          says="cold country"),
    _term(("tropical", "sweltering", "scorching", "sun-baked"),
          kind="Hot country", climate="warm",
          says="warm country"),
    _term(("man-made", "manmade", "artificial", "paved", "built over",
           "built-over", "stone city", "walled city", "metropolis", "urban",
           "city", "citadel city"),
          kind="Built ground", hydrology="sealed",
          says="built-over ground, where no river rises and no lake stands"),
    _term(("glass waste", "glasswaste", "glassed", "vitrified"),
          kind="Glass waste", fantasy="glasswaste",
          says="a glass waste"),
    _term(("floating isle", "floating isles", "floating island",
           "floating islands", "skyland", "sky island"),
          kind="Floating isles", fantasy="skyland",
          says="floating isles"),
    _term(("drowned", "sunken", "submerged", "flooded ruins"),
          kind="Drowned ruins", fantasy="sunken", terrain="lower",
          says="drowned country, with the ground brought down"),
    _term(("maelstrom", "whirlpool", "vortex"),
          kind="The Maelstrom", fantasy="maelstrom",
          says="a maelstrom"),
    _term(("mountain", "mountains", "mountainous", "peaks", "highland",
           "highlands"),
          kind="Highland", terrain="raise",
          says="high ground"),
    _term(("marsh", "marshes", "swamp", "swamps", "fen", "bog", "wetland"),
          kind="Marshland", terrain="lower",
          says="low, wet ground"),
    _term(("canyon", "gorge", "ravine", "chasm", "rift"),
          kind="Canyon", terrain="lower",
          says="a cut in the ground"),
    _term(("shrine", "temple", "monastery", "sanctum", "holy site"),
          kind="Holy site", says="a holy site"),
    _term(("tomb", "tombs", "barrow", "barrows", "crypt", "necropolis"),
          kind="Tomb", says="a tomb"),
    _term(("tower", "citadel", "fortress", "keep", "stronghold"),
          kind="Stronghold", says="a stronghold"),
)

#: Words that carry no instruction on their own. Reporting "and" and "the" as
#: unread would bury the words that matter.
_STOPWORDS = frozenset("""
a an and are as at be been but by for from has have here in into is it its
my of on or our some that the their there these they this those to was were
what where which will with you your need needs needed should must put place
placed be_there something area region spot
""".split())

_WORD = re.compile(r"[a-z][a-z'-]*")

#: Terrain intents, as an elevation operation the sculpt engine already runs.
#: A brief does not invent a new way to move ground; it writes the same
#: records a brush writes, so it re-applies on every regeneration and an
#: author can see and disable it beside their own edits.
_TERRAIN_OPERATIONS = {
    "raise": {"mode": "delta", "delta_m": 900.0, "strength": 0.75},
    "lower": {"mode": "delta", "delta_m": -650.0, "strength": 0.75},
    "rough": {"mode": "roughen", "roughness": 0.55, "strength": 0.6},
}


def _normalise(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def read_brief(text: Any) -> Dict[str, Any]:
    """What a description asks for, and what of it went unread.

    Returns the matched terms in the order they were written, the effects
    they imply, and every remaining word the reader did not act on.
    """
    lowered = _normalise(text)
    matched: List[Dict[str, Any]] = []
    consumed: List[Tuple[int, int]] = []

    # Longest phrase first, so "cave system" is not read as "system", and
    # "floating island" is not read as two unrelated words.
    terms = sorted(
        ((term, word) for term in VOCABULARY for word in term["words"]),
        key=lambda pair: len(pair[1]), reverse=True)
    for term, word in terms:
        if any(term is row["term"] for row in matched):
            continue
        for found in re.finditer(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])",
                                 lowered):
            span = found.span()
            if any(start < span[1] and span[0] < end for start, end in consumed):
                continue
            consumed.append(span)
            matched.append({"term": term, "word": word, "at": span[0]})
            break

    matched.sort(key=lambda row: row["at"])
    covered = set()
    for start, end in consumed:
        covered.update(range(start, end))

    unread: List[str] = []
    for found in _WORD.finditer(lowered):
        word = found.group(0)
        if word in _STOPWORDS or len(word) < 3:
            continue
        if any(index in covered for index in range(*found.span())):
            continue
        if word not in unread:
            unread.append(word)

    return {
        "text": str(text or "").strip(),
        "understood": [
            {"word": row["word"], "kind": row["term"]["kind"],
             "fantasy": row["term"]["fantasy"],
             "terrain": row["term"]["terrain"],
             "climate": row["term"]["climate"],
             "hydrology": row["term"]["hydrology"],
             "says": row["term"]["says"]}
            for row in matched
        ],
        "unread": unread,
        # The first named thing is what the region is called; later ones
        # colour it. An author who writes "a volcanic island with caves" is
        # describing volcanic country, not a cave system.
        "kind": next((row["term"]["kind"] for row in matched
                      if row["term"]["kind"]), ""),
        "fantasy": next((row["term"]["fantasy"] for row in matched
                         if row["term"]["fantasy"]), ""),
        "terrain": next((row["term"]["terrain"] for row in matched
                         if row["term"]["terrain"]), ""),
        "climate": next((row["term"]["climate"] for row in matched
                         if row["term"]["climate"]), ""),
        "hydrology": next((row["term"]["hydrology"] for row in matched
                           if row["term"]["hydrology"]), ""),
    }


def explain(reading: Mapping[str, Any]) -> str:
    """One sentence an author can check the reading against."""
    understood = list(reading.get("understood") or [])
    unread = list(reading.get("unread") or [])
    if not understood:
        said = "Nothing here names something CartoVox can place, so this "\
               "stays as written."
    else:
        parts = [row["says"] for row in understood if row.get("says")]
        said = "Read as " + "; ".join(dict.fromkeys(parts)) + "."
    if unread:
        shown = ", ".join(unread[:8])
        more = "" if len(unread) <= 8 else f", and {len(unread) - 8} more"
        said += (f" Kept as written, not acted on: {shown}{more}.")
    return said


def normalise_brief(brief: Mapping[str, Any], index: int = 0) -> Optional[Dict[str, Any]]:
    """One saved region brief, or None when it does not describe a place."""
    if not isinstance(brief, Mapping):
        return None
    shape = str(brief.get("shape") or "circle").lower()
    if shape not in SHAPES:
        return None
    try:
        lat = float(brief.get("lat"))
        lon = float(brief.get("lon"))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None

    out: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "id": str(brief.get("id") or f"region_{index + 1}"),
        "enabled": bool(brief.get("enabled", True)),
        "shape": shape,
        "lat": lat,
        "lon": lon,
        "text": str(brief.get("text") or "").strip(),
        "name": str(brief.get("name") or "").strip(),
    }
    if shape == "circle":
        try:
            radius = float(brief.get("radius_km") or 0.0)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(radius) or radius <= 0:
            return None
        out["radius_km"] = radius
    else:
        try:
            out["lat_span_deg"] = abs(float(brief.get("lat_span_deg") or 0.0))
            out["lon_span_deg"] = abs(float(brief.get("lon_span_deg") or 0.0))
        except (TypeError, ValueError):
            return None
        if out["lat_span_deg"] <= 0 or out["lon_span_deg"] <= 0:
            return None
    return out


def region_mask(grid, brief: Mapping[str, Any]) -> np.ndarray:
    """The cells a drawn shape covers.

    A rectangle is drawn in degrees because that is how it was drawn on an
    equirectangular sheet; a circle is measured on the ground, so one drawn
    near a pole is the same size as one drawn at the equator rather than a
    thin sliver of it.
    """
    lat2d = np.asarray(getattr(grid, "lat2d_deg", None))
    lon2d = np.asarray(getattr(grid, "lon2d_deg", None))
    if lat2d is None or lat2d.size == 0:
        raise ValueError("grid has no degree coordinates")
    lat = float(brief["lat"])
    lon = float(brief["lon"])

    if brief.get("shape") == "rect":
        half_lat = float(brief["lat_span_deg"]) / 2.0
        half_lon = float(brief["lon_span_deg"]) / 2.0
        # Longitude wraps; a rectangle drawn over the seam is still one box.
        delta_lon = np.abs(((lon2d - lon + 180.0) % 360.0) - 180.0)
        return (np.abs(lat2d - lat) <= half_lat) & (delta_lon <= half_lon)

    radius_km = float(brief["radius_km"])
    radius_of_planet = float(getattr(grid, "radius_km", 6371.0)) or 6371.0
    lat1 = np.radians(lat2d)
    lat0 = math.radians(lat)
    dlat = lat1 - lat0
    dlon = np.radians(((lon2d - lon + 180.0) % 360.0) - 180.0)
    a = np.sin(dlat / 2.0) ** 2 + math.cos(lat0) * np.cos(lat1) * np.sin(dlon / 2.0) ** 2
    distance = 2.0 * radius_of_planet * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))
    return distance <= radius_km


def _area_km2(grid, mask: np.ndarray) -> float:
    area = getattr(grid, "cell_area_km2", None)
    if area is None:
        return 0.0
    return float(np.asarray(area)[mask].sum())


def terrain_operations(briefs: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The elevation edits a set of briefs implies.

    Written as ordinary sculpt operations so they re-apply on regeneration
    like any other author edit, and so an author can see what their sentence
    did to the ground beside the edits they made by hand.
    """
    out: List[Dict[str, Any]] = []
    for index, raw in enumerate(briefs or ()):
        brief = normalise_brief(raw, index)
        if brief is None or not brief["enabled"]:
            continue
        reading = read_brief(brief["text"])
        recipe = _TERRAIN_OPERATIONS.get(reading["terrain"])
        if not recipe:
            continue
        radius = brief.get("radius_km")
        if radius is None:
            # A rectangle's terrain effect is applied over a circle that fits
            # inside it: the brush is radial, and overshooting the corners
            # would move ground the author did not draw over.
            span_km = min(
                float(brief["lat_span_deg"]) * 111.0,
                float(brief["lon_span_deg"]) * 111.0
                * max(0.08, math.cos(math.radians(brief["lat"]))))
            radius = max(10.0, span_km / 2.0)
        operation = {
            "id": f"edit_region_{brief['id']}",
            "lat": brief["lat"], "lon": brief["lon"],
            "radius_km": float(radius),
            "enabled": True,
            "domain": "terrain", "action": "reshape",
            "from_region_brief": brief["id"],
        }
        operation.update(recipe)
        out.append(operation)
    return out


def _enabled(briefs: Iterable[Mapping[str, Any]]):
    for index, raw in enumerate(briefs or ()):
        brief = normalise_brief(raw, index)
        if brief is not None and brief["enabled"]:
            yield brief, read_brief(brief["text"])


def climate_masks(grid, briefs: Iterable[Mapping[str, Any]]):
    """Drawn shapes whose words name a climate, and that climate."""
    masks, climates = [], []
    for brief, reading in _enabled(briefs):
        if reading["climate"]:
            masks.append(region_mask(grid, brief))
            climates.append(reading["climate"])
    return masks, climates


def sealed_mask(grid, briefs: Iterable[Mapping[str, Any]]) -> Optional[np.ndarray]:
    """Built-over ground, where hydrology lets no river rise; None if none."""
    sealed = None
    for brief, reading in _enabled(briefs):
        if reading["hydrology"] != "sealed":
            continue
        mask = region_mask(grid, brief)
        sealed = mask if sealed is None else (sealed | mask)
    return sealed


def describe_regions(grid, briefs: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Author-drawn regions, in the shape the fantasy layer already paints.

    The same record a story pin makes, so a described region is a place on
    the map, a page in the codex and an entry in the gazetteer without any of
    those having to learn what a region brief is.
    """
    out: List[Dict[str, Any]] = []
    for index, raw in enumerate(briefs or ()):
        brief = normalise_brief(raw, index)
        if brief is None or not brief["enabled"]:
            continue
        if not brief["text"] and not brief["name"]:
            continue
        reading = read_brief(brief["text"])
        mask = region_mask(grid, brief)
        if not mask.any():
            continue
        kind = reading["kind"] or "Author's region"
        entry: Dict[str, Any] = {
            "name": brief["name"] or kind,
            "kind": kind,
            "lat": brief["lat"],
            "lon": brief["lon"],
            "area_km2": _area_km2(grid, mask),
            "why": "an author drew this and said what belongs here",
            "custom_lore": brief["text"],
            "region_brief": {
                "id": brief["id"],
                "shape": brief["shape"],
                "understood": reading["understood"],
                "unread": reading["unread"],
                "reading": explain(reading),
            },
        }
        fantasy = reading["fantasy"]
        if fantasy and fantasy in FANTASY_INDEX:
            entry["fantasy_key"] = fantasy
            entry["fantasy_id"] = FANTASY_INDEX[fantasy]
        out.append(entry)
    return out


def paint_fantasy(grid, fantasy_id: np.ndarray,
                  briefs: Iterable[Mapping[str, Any]],
                  land: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Colour the map where a brief named a kind the map already paints.

    Marine kinds are left to the water and land kinds to the land, so a
    circle dropped over a coastline does not paint a firelands across the
    sea it happens to overlap.
    """
    from .fantasy import FANTASY_TYPES

    marine = {key: bool(is_marine) for key, _n, _c, is_marine in FANTASY_TYPES}
    painted: List[str] = []
    cells = 0
    for index, raw in enumerate(briefs or ()):
        brief = normalise_brief(raw, index)
        if brief is None or not brief["enabled"]:
            continue
        reading = read_brief(brief["text"])
        key = reading["fantasy"]
        if not key or key not in FANTASY_INDEX:
            continue
        mask = region_mask(grid, brief)
        if land is not None:
            mask = mask & (~np.asarray(land) if marine.get(key) else np.asarray(land))
        if not mask.any():
            continue
        fantasy_id[mask] = FANTASY_INDEX[key]
        painted.append(brief["id"])
        cells += int(mask.sum())
    return {"painted": painted, "cells": cells}


def report(briefs: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """What every brief was read as, for the build log and the studio."""
    rows = []
    for index, raw in enumerate(briefs or ()):
        brief = normalise_brief(raw, index)
        if brief is None:
            continue
        reading = read_brief(brief["text"])
        rows.append({
            "id": brief["id"], "enabled": brief["enabled"],
            "shape": brief["shape"], "text": brief["text"],
            "kind": reading["kind"], "understood": reading["understood"],
            "unread": reading["unread"], "reading": explain(reading),
        })
    return {"schema_version": SCHEMA_VERSION, "regions": rows,
            "acted_on": sum(1 for row in rows
                            if row["enabled"] and row["understood"]),
            "kept_as_written": sum(1 for row in rows
                                   if row["enabled"] and not row["understood"])}

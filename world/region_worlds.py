"""Region worlds: a region as the world's home map (docs/region-worlds.md, R2).

Create's *A region* path makes a world whose home map is one region of a host
planet, built at the detail the author chose through R1's region maps
(world/region_maps.py, region_generation.py):

1. **Describe.** The author gives the region's size (in miles or km, or a
   preset from 50 x 50 miles to a continent), its detail level, and what it
   is like: Create's menus (:data:`REGION_CHOICES`: climate, wetness,
   terrain, coast, water, polity; a latitude band; the planet's look), each
   read as the words it stands for, and optional words of its own.
   :func:`plan` answers live with each level's cell size and R1's estimate
   for this machine, the host planet's tier and build time, and what the
   choices and words were read as (:func:`read_aim`).
2. **The host planet** is an ordinary Sketch world (Quick for a region of
   :data:`QUICK_FROM_KM` or more) built from the same brief
   (:func:`host_brief`, the thesis reading's own brief cues). Its manifest
   carries ``region_world``, so the Library knows it for a region world from
   the start.
3. **Candidates.** :func:`search` slides a window of the region's size over
   the host planet, scores every place against the brief (latitude,
   temperature, rainfall, coast or interior, mountains or lowland, rivers)
   and keeps the best that are apart from one another, each with a small
   preview cut from the host planet with the window drawn on it.
4. **Build.** The chosen window becomes a region map (a centre and a size)
   built at the chosen level by R1's job; :func:`record_choice` keeps which
   region is the world's home map in the manifest.

Nothing here writes outside the manifest and ``regions/``.
"""

from __future__ import annotations

import base64
import io
import math
import os
import re
import warnings
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import region_maps as rm
from .flat_closer import on_world_sheet

MANIFEST_KEY = "region_world"
SCHEMA_VERSION = 1

#: The sizes Create offers, in the unit each is said in.
SIZE_PRESETS: Tuple[Dict[str, Any], ...] = (
    {"id": "50mi", "width": 50.0, "height": 50.0, "unit": "mi"},
    {"id": "100mi", "width": 100.0, "height": 100.0, "unit": "mi"},
    {"id": "300mi", "width": 300.0, "height": 300.0, "unit": "mi"},
    {"id": "1000mi", "width": 1000.0, "height": 1000.0, "unit": "mi"},
    {"id": "continent", "width": 3000.0, "height": 3000.0, "unit": "km"},
)
#: A region world is at least this wide on its shorter side, and at most
#: region_maps.MAX_SIDE_KM on its longer.
MIN_REGION_KM = 10.0

#: Latitude bands an author can choose, in degrees from the equator.
LATITUDE_BANDS: Dict[str, Tuple[float, float]] = {
    "tropical": (0.0, 23.5),
    "subtropical": (23.5, 35.0),
    "temperate": (35.0, 55.0),
    "subpolar": (55.0, 66.5),
    "polar": (66.5, 85.0),
}

#: A region this wide or wider is searched for on a Quick host planet; a
#: smaller one on a Sketch (the owner's rule, docs/region-worlds.md).
QUICK_FROM_KM = 1000.0
#: The host grids, rows by columns (world/generation_quality.py).
HOST_GRIDS = {"sketch": (180, 360), "quick": (360, 720)}
#: World-ready medians with plates deferred on the 1.0 reference Mac,
#: from docs/scientific-evidence/v1-final-qualification-2026-11-20.
HOST_SECONDS = {"sketch": 15.02, "quick": 27.06}
HOST_SECONDS_FALLBACK = {"sketch": 17.10, "quick": 53.16}
#: Settling the region's peoples after its tiles (world/region_peoples.py),
#: on a pooled grid of at most its own cells whatever the level: 10.6 s on
#: a 2,000 km disc at High on the reference Mac (2026-11-25).
PEOPLES_SECONDS = 11.0
EARTH_RADIUS_KM = 6371.0

#: Candidate regions Create shows.
DEFAULT_CANDIDATES = 9
MAX_CANDIDATES = 12
MIN_CANDIDATES = 6
#: At most this many window centres are scored on the host planet.
MAX_CENTRES = 40000
#: Pixels across a candidate's preview.
PREVIEW_PIXELS = 384


class RegionWorldError(ValueError):
    """A region world request this app cannot make."""


# ---------------------------------------------------------------------------
# Size
# ---------------------------------------------------------------------------

def clean_size(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The region's width, height and unit from a request: a preset id, or a
    custom width and height in ``mi`` or ``km``."""
    preset = str(body.get("size") or body.get("preset") or "")
    row = next((p for p in SIZE_PRESETS if p["id"] == preset), None)
    if row is not None:
        width, height, unit = row["width"], row["height"], row["unit"]
    else:
        unit = str(body.get("unit") or "mi")
        if unit not in ("mi", "km"):
            raise RegionWorldError("Give the region's size in miles or km")
        try:
            width = float(body.get("width"))
            height = float(body.get("height", width))
        except (TypeError, ValueError):
            raise RegionWorldError("The region's width and height must be numbers") from None
    scale = rm.KM_PER_MILE if unit == "mi" else 1.0
    if not (math.isfinite(width) and math.isfinite(height)):
        raise RegionWorldError("The region's width and height must be numbers")
    short, long_ = min(width, height) * scale, max(width, height) * scale
    if short < MIN_REGION_KM:
        raise RegionWorldError(f"A region world is at least {MIN_REGION_KM:g} km across")
    if long_ > rm.MAX_SIDE_KM:
        raise RegionWorldError(f"A region world is at most {rm.MAX_SIDE_KM:,.0f} km across")
    return {"width": round(width, 3), "height": round(height, 3), "unit": unit,
            "width_km": round(width * scale, 3), "height_km": round(height * scale, 3),
            "preset": row["id"] if row else None}


def size_label(size: Mapping[str, Any]) -> str:
    """``100 × 100 mi``: how a card says the region's size."""
    def number(value):
        value = float(value)
        return f"{value:,.0f}" if abs(value - round(value)) < 1e-6 else f"{value:,.1f}"
    return f"{number(size['width'])} × {number(size['height'])} {size['unit']}"


def host_tier(size: Mapping[str, Any]) -> str:
    return "quick" if max(size["width_km"], size["height_km"]) >= QUICK_FROM_KM else "sketch"


# ---------------------------------------------------------------------------
# The brief
# ---------------------------------------------------------------------------

#: Words the window search reads beyond the thesis reading's brief cues, each
#: with what it asks of a window. Longer phrases are read first, and a phrase
#: read once is not read again inside a longer one ("inland sea" is a coast,
#: not the interior).
WINDOW_WORDS: Tuple[Tuple[str, str, str], ...] = (
    ("far from the sea", "coast", "interior"), ("away from the sea", "coast", "interior"),
    ("inland sea", "coast", "coast"), ("archipelago", "coast", "islands"),
    ("island chain", "coast", "islands"), ("islands", "coast", "islands"),
    ("island", "coast", "island"), ("isle", "coast", "island"),
    ("coastal", "coast", "coast"), ("coast", "coast", "coast"),
    ("fjords", "coast", "coast"), ("fjord", "coast", "coast"), ("shore", "coast", "coast"),
    ("harbour", "coast", "coast"), ("harbor", "coast", "coast"), ("bay", "coast", "coast"),
    ("gulf", "coast", "coast"), ("peninsula", "coast", "coast"), ("cliffs", "coast", "coast"),
    ("sea", "coast", "coast"), ("inland", "coast", "interior"),
    ("landlocked", "coast", "interior"), ("interior", "coast", "interior"),
    ("heartland", "coast", "interior"),
    ("mountains", "relief", "rugged"), ("mountain", "relief", "rugged"),
    ("peaks", "relief", "rugged"), ("highlands", "relief", "rugged"),
    ("alpine", "relief", "rugged"), ("volcanic", "relief", "rugged"),
    ("crags", "relief", "rugged"), ("plateau", "relief", "high"),
    ("rolling hills", "relief", "hilly"), ("hills", "relief", "hilly"),
    ("hilly", "relief", "hilly"), ("uplands", "relief", "hilly"), ("downs", "relief", "hilly"),
    ("mixed terrain", "relief", "mixed"), ("varied terrain", "relief", "mixed"),
    ("plains", "relief", "low"), ("lowlands", "relief", "low"), ("lowland", "relief", "low"),
    ("flat", "relief", "low"), ("steppe", "relief", "low"), ("prairie", "relief", "low"),
    ("delta", "relief", "low"), ("marshes", "relief", "low"), ("fens", "relief", "low"),
    ("river valley", "river", "river"), ("rivers", "river", "river"),
    ("river", "river", "river"),
    ("lake district", "lake", "lakes"), ("lakes", "lake", "lakes"), ("lake", "lake", "lakes"),
    ("far north", "latitude", "subpolar"), ("arctic", "latitude", "polar"),
    ("antarctic", "latitude", "polar"), ("polar", "latitude", "polar"),
    ("tundra", "latitude", "polar"), ("glaciers", "latitude", "polar"),
    ("subarctic", "latitude", "subpolar"), ("boreal", "latitude", "subpolar"),
    ("taiga", "latitude", "subpolar"), ("tropical", "latitude", "tropical"),
    ("tropics", "latitude", "tropical"), ("jungle", "latitude", "tropical"),
    ("rainforest", "latitude", "tropical"), ("rain forest", "latitude", "tropical"),
    ("equatorial", "latitude", "tropical"), ("temperate", "latitude", "temperate"),
    ("desert", "wetness", "arid"), ("dry", "wetness", "arid"), ("arid", "wetness", "arid"),
    ("wet", "wetness", "wet"), ("rainy", "wetness", "wet"), ("lush", "wetness", "wet"),
    ("swamp", "wetness", "wet"), ("moderate rainfall", "wetness", "moderate"),
    ("moderate rain", "wetness", "moderate"), ("cold", "temperature", "cold"),
    ("frozen", "temperature", "cold"), ("icy", "temperature", "cold"),
    ("warm", "temperature", "warm"), ("hot", "temperature", "warm"),
    ("northern", "hemisphere", "north"), ("southern", "hemisphere", "south"),
    ("far south", "hemisphere", "south"),
)

#: Words that ask for more than their own kind: a fjord is a glacial
#: valley the sea has drowned, so a coast of fjords is a mountainous one (a
#: tester's "kingdom of fjords" found lowland coasts 20 m high); a delta is
#: low ground where a river meets the sea.
IMPLIED_WORDS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "fjords": (("relief", "rugged"),), "fjord": (("relief", "rugged"),),
    "delta": (("coast", "coast"),),
}

#: What each aim says, for the reading Create shows.
AIM_SAYS = {
    ("coast", "coast"): "on a coast", ("coast", "islands"): "islands and sea",
    ("coast", "island"): "an island", ("coast", "interior"): "far from the sea",
    ("relief", "rugged"): "mountains", ("relief", "high"): "high ground",
    ("relief", "low"): "low, gentle ground", ("relief", "hilly"): "hills",
    ("relief", "mixed"): "mountains and lowland", ("river", "river"): "a river",
    ("lake", "lakes"): "lakes",
    ("wetness", "arid"): "dry", ("wetness", "wet"): "wet", ("wetness", "moderate"): "moderate rain",
    ("temperature", "cold"): "cold", ("temperature", "warm"): "warm",
    ("hemisphere", "north"): "in the north", ("hemisphere", "south"): "in the south",
}
BAND_SAYS = {"tropical": "tropical latitudes", "subtropical": "subtropical latitudes",
             "temperate": "temperate latitudes", "subpolar": "subpolar latitudes",
             "polar": "polar latitudes"}

#: Create's choices for a region (Describe, web/region-create.js): each
#: option's name on the sheet and the words it stands for, read by the same
#: brief reader as the author's own words (the thesis reading's cues for the
#: host planet, :data:`WINDOW_WORDS` for the window search), so a choice and
#: a word mean the same thing. "Any" is no choice. Polity is read by the
#: region's crowning (world/region_peoples.py ``polity_of``), not the search.
REGION_CHOICES: Dict[str, Dict[str, Tuple[str, str]]] = {
    "climate": {"polar": ("Polar", "polar"), "cold": ("Cold", "cold"),
                "temperate": ("Temperate", "temperate"), "warm": ("Warm", "warm"),
                "tropical": ("Tropical", "tropical"), "arid": ("Arid", "arid")},
    "wetness": {"dry": ("Dry", "dry lands"), "moderate": ("Moderate", "moderate rainfall"),
                "wet": ("Wet", "wet and lush")},
    "terrain": {"flat": ("Flat", "flat plains"), "hills": ("Hills", "rolling hills"),
                "mountains": ("Mountains", "towering mountains"),
                "mixed": ("Mixed", "mixed terrain")},
    "coast": {"inland": ("Inland", "landlocked"), "coastal": ("Coastal", "coastal"),
              "island": ("Island(s)", "island"), "archipelago": ("Archipelago", "archipelago")},
    "water": {"rivers": ("Rivers", "many rivers"), "lakes": ("Lakes", "lakes"),
              "fjords": ("Fjords", "fjords"), "delta": ("Delta", "river delta")},
    "polity": {"kingdom": ("Kingdom", "kingdom"), "duchy": ("Duchy", "duchy"),
               "republic": ("Republic", "republic"), "free_cities": ("Free cities", "free cities"),
               "tribes": ("Tribes", "tribes"), "wild": ("None/wild", "")},
}
#: Each choice's name on the sheet, for the checks a place card lists.
CHOICE_GROUPS = {"climate": "Climate", "wetness": "Wetness", "terrain": "Terrain",
                 "coast": "Coast", "water": "Water", "polity": "Polity"}
#: The order the window choices are read in: a later one wins a kind an
#: earlier one set, so a chosen terrain wins over the ground a fjord or a
#: delta implies, a chosen coast over a fjord's plain coast (an island of
#: fjords), and a chosen wetness over a climate's rain.
CHOICE_ORDER = ("climate", "water", "wetness", "terrain", "coast")
#: The order a place card lists them in.
CHOICE_SHOWN = ("climate", "wetness", "terrain", "coast", "water")
#: Kinds an earlier menu keeps against a later one that contradicts it:
#: fjords and a delta are coasts, so Inland gives way to them.
CHOICE_LEADS = {"coast": "water"}
#: Values of a kind that differ but do not contradict each other: an island
#: or islands are on a coast, and mixed terrain has mountains and lowland.
AGREEING = {"coast": ({"coast", "island"}, {"coast", "islands"}),
            "relief": ({"mixed", "rugged"}, {"mixed", "low"})}
#: The latitude band's names on the sheet (web/index.html region-latitude).
BAND_NAMES = {"tropical": "Tropical (0–23°)", "subtropical": "Subtropical (23–35°)",
              "temperate": "Temperate (35–55°)", "subpolar": "Subpolar (55–66°)",
              "polar": "Polar (66–85°)"}
#: The note the sheet shows when two choices ask one kind for different
#: things: why the winner wins. ``{winner}`` and ``{loser}`` are a menu and
#: its option ("Water: Fjords"). A kept earlier choice's own note first.
CONFLICT_LEADS = {"coast": "{winner} needs a coast, so {loser} is read as Coastal."}
CONFLICT_NOTES = {
    "coast": "{winner} sets the coast, so {loser} does not.",
    "relief": "{winner} sets the ground, so {loser} does not.",
    "wetness": "{winner} sets the rain, so {loser} does not.",
    "temperature": "{winner} sets the warmth, so {loser} does not.",
    "latitude": "{winner} sets where the region lies, so {loser} does not.",
}
CONFLICT_ANY = "{winner} wins over {loser}."
#: A choice against the author's own words; ``{asks}`` is what they asked.
CONFLICT_WORDS = "{winner} wins over your own words, which ask for {asks}."


def agree(kind: str, a: Optional[str], b: Optional[str]) -> bool:
    """Whether two asks of one kind can both be met (:data:`AGREEING`)."""
    return a == b or any({a, b} == pair for pair in AGREEING.get(kind, ()))


def _conflict(kind: str, winner: Mapping[str, str], loser: Mapping[str, Any],
              note: str) -> Dict[str, Any]:
    """One contradiction the sheet notes: the kind, the choice that wins,
    the one that gives way (a choice, or the author's words and what they
    asked), the note's message and the note in English."""
    def label(side):
        return f"{side['group']}: {side['says']}" if side.get("group") else ""
    values = {"winner": label(winner), "loser": label(loser), "asks": loser.get("asks", "")}
    return {"kind": kind, "winner": dict(winner), "loser": dict(loser), "note": note,
            "text": note.format(**values)}


def clean_choices(raw: Any) -> Dict[str, str]:
    """The choices a request made, without the ones left on Any; an option
    this sheet does not offer is refused."""
    if raw in (None, ""):
        return {}
    if not isinstance(raw, Mapping):
        raise RegionWorldError("The region's choices must be a set of options")
    out: Dict[str, str] = {}
    for key, value in raw.items():
        if key in ("planet", "seasons") or value in (None, "", "any"):
            continue
        if not isinstance(value, str) or value not in REGION_CHOICES.get(key, {}):
            raise RegionWorldError(f"Choose one of the offered options for {key}")
        out[key] = str(value)
    return out


def choice_words(choices: Any) -> str:
    """The words the choices stand for, one phrase each, in reading order:
    what a blank canvas's brief carries when a chosen region is drawn."""
    chosen = clean_choices(choices)
    order = (*CHOICE_ORDER, "polity")
    return ", ".join(REGION_CHOICES[key][chosen[key]][1] for key in order
                     if key in chosen and REGION_CHOICES[key][chosen[key]][1])


def _read_words(text: str) -> Tuple[Dict[str, str], List[Dict[str, str]], List[Dict[str, Any]]]:
    """What words ask of a window: the thesis reading's brief cues first,
    then :data:`WINDOW_WORDS`. Returns the aim, the phrases read and the
    cues."""
    from .brief import read_thesis
    lowered = re.sub(r"\s+", " ", text.lower())
    aim: Dict[str, str] = {}
    read: List[Dict[str, str]] = []
    reading = read_thesis(text) if text else {"cues": []}
    cues = [cue for cue in reading.get("cues") or [] if cue.get("kind") == "brief"]
    for cue in cues:
        field, value = cue.get("field"), cue.get("value")
        if field == "climate.temperature" and value in ("cold", "warm"):
            aim.setdefault("temperature", value)
        elif field == "climate.wetness":
            aim.setdefault("wetness", "arid" if value == "arid" else "wet")
        elif field == "geology.coasts" and value not in (None, "auto"):
            aim.setdefault("coast", "coast")
        elif field == "geology.mountains" and value == "towering":
            aim.setdefault("relief", "rugged")
        elif field == "geology.mountains" and value == "subtle" \
                and re.search(r"hill|upland", str(cue.get("evidence") or "").lower()):
            # "Rolling hills", "gentle uplands": hills, not a plain.
            aim.setdefault("relief", "hilly")
        elif field == "geology.mountains" and value in ("flat", "subtle"):
            aim.setdefault("relief", "low")
        elif field == "topology.archetype" and value == "archipelago":
            aim.setdefault("coast", "islands")
    taken: List[Tuple[int, int]] = []
    for phrase, kind, value in sorted(WINDOW_WORDS, key=lambda row: -len(row[0])):
        for match in re.finditer(rf"\b{re.escape(phrase)}\b", lowered):
            span = match.span()
            if any(a < span[1] and span[0] < b for a, b in taken):
                continue
            taken.append(span)
            for k, v in ((kind, value), *IMPLIED_WORDS.get(phrase, ())):
                if k not in aim:
                    aim[k] = v
                    read.append({"phrase": phrase, "kind": k, "value": v})
            break
    if re.search(r"\bfar north\b", lowered):
        aim.setdefault("hemisphere", "north")
    return aim, read, cues


# Explicit menu words take precedence over broader window-search cues.
BRIEF_MENU_WORDS = {
    "water": (("river delta", "delta"), ("delta", "delta"),
              ("fjords", "fjords"), ("fjord", "fjords"),
              ("river valley", "rivers"), ("rivers", "rivers"), ("river", "rivers"),
              ("lake district", "lakes"), ("lakes", "lakes"), ("lake", "lakes")),
    "polity": tuple((phrase, key) for key, (_label, phrase) in
                    REGION_CHOICES["polity"].items() if phrase),
}
BRIEF_FILLER = frozenset("a an the of and or with in on at for to by from that is it has".split())


def _brief_menu_reading(text, aim, chosen, cues):
    """Read the matching menus and return significant wording left over."""
    suggestions = {
        "climate": aim.get("temperature") or aim.get("latitude"),
        "wetness": {"arid": "dry"}.get(aim.get("wetness"), aim.get("wetness")),
        "terrain": {"low": "flat", "hilly": "hills", "rugged": "mountains",
                    "mixed": "mixed"}.get(aim.get("relief")),
        "coast": {"coast": "coastal", "interior": "inland", "island": "island",
                  "islands": "archipelago"}.get(aim.get("coast")),
    }
    suggestions = {key: value for key, value in suggestions.items()
                   if value in REGION_CHOICES[key] and key not in chosen}
    consumed = list(re.finditer(r"[^\W_]+", text))
    covered = set()
    reserved = set()

    def words(phrase):
        return set(index for match in re.finditer(
            rf"\b{re.escape(phrase)}\b", text, re.IGNORECASE)
            for index, word in enumerate(consumed)
            if match.start() <= word.start() < match.end())

    for key, options in BRIEF_MENU_WORDS.items():
        mentions = [(min(indices), -len(indices), value, indices)
                    for phrase, value in options if (indices := words(phrase))]
        if not mentions:
            continue
        mentions.sort(key=lambda row: row[:2])
        preferred = chosen.get(key) or mentions[0][2]
        if key not in chosen:
            suggestions[key] = preferred
        used = set()
        for _start, _count, value, indices in mentions:
            if used & indices:
                continue
            used.update(indices)
            if value == preferred:
                covered.update(indices)
            else:
                reserved.update(indices)

    for phrase, kind, value in WINDOW_WORDS:
        if aim.get(kind) == value:
            covered.update(words(phrase) - reserved)
    for cue in cues:
        if evidence := str(cue.get("evidence") or "").strip():
            covered.update(words(evidence) - reserved)

    unread = []
    start = last = None
    for index, word in enumerate(consumed):
        ignored = index in covered or word.group().lower() in BRIEF_FILLER
        if ignored or (last is not None and text[last:word.start()].strip()):
            if start is not None:
                unread.append(text[start:last])
                start = last = None
        if not ignored:
            if start is None:
                start = word.start()
            last = word.end()
    if start is not None:
        unread.append(text[start:last])
    return suggestions, unread


def read_aim(text: Any, latitude_band: Optional[str] = None,
             choices: Any = None) -> Dict[str, Any]:
    """What the brief and the choices ask of a window, read by the thesis
    reading (world/brief.py ``read_thesis``) and the words in
    :data:`WINDOW_WORDS`.

    ``latitude_band`` is the author's choice, or ``None``/``"auto"`` for
    any. ``choices`` are Create's options (:data:`REGION_CHOICES`), each
    read as the words it stands for and winning over the author's own words
    kind by kind. Returns the aim (one value per kind of ask), the phrases
    each came from, the thesis reading's own brief cues and the asks a
    place card checks: one per chosen option, then one per kind the words
    alone asked for.

    Two choices that ask one kind for things that cannot both be met (the
    same tables read them, so every such pair is found, not listed) give
    ``conflicts``: which wins and why, for the sheet's note. A later menu
    wins, but for :data:`CHOICE_LEADS`; the latitude band wins over a
    climate's latitude; a choice wins over the author's own words.
    """
    text = str(text or "").strip()
    chosen = clean_choices(choices)
    aim, read, cues = _read_words(text)
    said = dict(aim)
    owner: Dict[str, str] = {}
    conflicts: List[Dict[str, Any]] = []

    def side(key):
        return {"group": CHOICE_GROUPS[key], "says": REGION_CHOICES[key][chosen[key]][0]}

    def words_ask(kind):
        return AIM_SAYS.get((kind, said[kind])) or BAND_SAYS.get(said[kind], said[kind])

    # Choices that asked nothing a leading choice left them (Inland beside
    # Fjords): the host planet's brief leaves their words out too.
    set_aside = []
    for key in CHOICE_ORDER:
        if key not in chosen:
            continue
        asked = _read_words(REGION_CHOICES[key][chosen[key]][1])[0]
        kept = 0
        for kind, value in asked.items():
            by = owner.get(kind)
            if by is not None and not agree(kind, aim[kind], value):
                if CHOICE_LEADS.get(kind) == by:
                    conflicts.append(_conflict(kind, side(by), side(key), CONFLICT_LEADS[kind]))
                    continue
                conflicts.append(_conflict(kind, side(key), side(by),
                                           CONFLICT_NOTES.get(kind, CONFLICT_ANY)))
            elif by is None and kind in said and not agree(kind, said[kind], value):
                conflicts.append(_conflict(kind, side(key), {"asks": words_ask(kind)},
                                           CONFLICT_WORDS))
            aim[kind] = value
            owner[kind] = key
            kept += 1
        if asked and not kept:
            set_aside.append(key)
    band = str(latitude_band or "auto")
    picked = band in LATITUDE_BANDS
    if picked:
        chosen_band = {"group": "Latitude band", "says": BAND_NAMES[band]}
        if owner.get("latitude") and aim["latitude"] != band:
            conflicts.append(_conflict("latitude", chosen_band, side(owner["latitude"]),
                                       CONFLICT_NOTES["latitude"]))
        elif "latitude" not in owner and said.get("latitude") not in (None, band):
            conflicts.append(_conflict("latitude", chosen_band, {"asks": words_ask("latitude")},
                                       CONFLICT_WORDS))
        aim["latitude"] = band
        owner.pop("latitude", None)
    elif band != "auto":
        raise RegionWorldError("Choose a latitude band, or let the description decide")
    asks = [{"kind": "latitude", "says": BAND_SAYS[aim["latitude"]]}] \
        if "latitude" in aim and "latitude" not in owner else []
    shown = []
    for key in CHOICE_SHOWN:
        kinds = [kind for kind, by in owner.items() if by == key]
        if kinds:
            shown.append({"kind": f"choice.{key}", "says": REGION_CHOICES[key][chosen[key]][0],
                          "group": CHOICE_GROUPS[key], "kinds": kinds})
    asks = shown + asks
    asks += [{"kind": kind, "says": AIM_SAYS[(kind, aim[kind])]}
             for kind in ("temperature", "wetness", "coast", "relief", "river", "lake", "hemisphere")
             if (kind, aim.get(kind)) in AIM_SAYS and kind not in owner]
    if "coast" not in aim:
        asks.append({"kind": "land", "says": "mostly land"})
    says = [row["says"] for row in asks if row["kind"] != "land"]
    suggested_choices, unread_words = _brief_menu_reading(text, said, chosen, cues)
    return {"aim": aim, "latitude_chosen": picked, "phrases": read, "says": says, "asks": asks,
            "suggested_choices": suggested_choices, "unread_words": unread_words,
            "conflicts": conflicts, "set_aside": set_aside,
            "choices": chosen, "polity": chosen.get("polity"),
            "words": ", ".join(part for part in (choice_words(chosen), text) if part),
            "cues": [{"field": c.get("field"), "value": c.get("value"),
                      "label": c.get("label"), "evidence": c.get("evidence")} for c in cues]}


def host_brief(text: Any, choices: Any = None) -> Dict[str, Any]:
    """The host planet's brief: the default brief, the region's description
    as its thesis, and every brief cue the thesis reading finds applied, so
    the planet is built from the same brief as the region; then the cues of
    the words each choice stands for, so a choice wins over a word. A
    choice that gave way to a leading one (:func:`read_aim` ``set_aside``)
    is left out, as the window search leaves it."""
    from .brief import _default_brief, _put, read_thesis
    brief = _default_brief()
    text = str(text or "").strip()[:4000]
    brief["thesis"] = text
    chosen = clean_choices(choices)
    aside = set(read_aim(text, None, chosen)["set_aside"])
    phrases = [text] + [REGION_CHOICES[key][chosen[key]][1] for key in CHOICE_ORDER
                        if key in chosen and key not in aside]
    for phrase in phrases:
        if not phrase:
            continue
        for cue in read_thesis(phrase).get("cues") or []:
            if cue.get("kind") == "brief" and isinstance(cue.get("field"), str):
                _put(brief, cue["field"], cue.get("value"))
    seasons = clean_seasons(choices)
    if seasons:
        _put(brief, "climate.seasonality", seasons)
    return brief


#: The seasons the sheet offers: the brief's own (world/brief.py
#: ``climate.seasonality``), so a region's planet keeps the year the author
#: chose, whatever its words say.
SEASON_CHOICES = ("no_summer", "no_winter", "gentle", "extreme", "none")


def clean_seasons(raw: Any) -> Optional[str]:
    """The seasons a request chose: ``None`` for the planet's own."""
    value = raw.get("seasons") if isinstance(raw, Mapping) else None
    if value in (None, "", "any"):
        return None
    if value not in SEASON_CHOICES:
        raise RegionWorldError("Choose one of the offered options for seasons")
    return str(value)


def planet_choices() -> List[Dict[str, str]]:
    """The host planet's looks Create offers: Earth-like, and each of
    Generate's planet profiles (world/planet_classes.py) a preset stands
    behind."""
    from .planet_classes import PLANET_PROFILES
    return [{"id": entry["profile_id"], "name": entry["name"]} for entry in PLANET_PROFILES
            if entry["profile_id"] == "earthlike" or entry.get("preset")]


def clean_planet(raw: Any) -> Optional[str]:
    """The host planet's profile a request chose: ``None`` for Earth-like."""
    choices = raw.get("planet") if isinstance(raw, Mapping) else None
    if choices in (None, "", "any", "earthlike"):
        return None
    if not isinstance(choices, str) or choices not in {row["id"] for row in planet_choices()}:
        raise RegionWorldError("Choose one of the offered planets")
    return str(choices)


#: The host planet's star and orbit the sheet offers, folded beneath its
#: menus: Create's own Star & orbit and Axis wobble groups
#: (web/celestial-settings.js GROUPS "star" and "axis"), so a region world's
#: planet can be the author's own system.
ORBIT_SETTINGS = ("star_mass_solar", "star_luminosity_solar", "orbital_distance_au",
                  "orbital_eccentricity", "year_length_days", "day_length_hours",
                  "axial_tilt_deg", "rotation_direction", "spin_orbit_resonance",
                  "longitude_of_periapsis_deg", "precession_period_years", "precession_year",
                  "apsidal_precession_period_years", "obliquity_cycle_amplitude_deg",
                  "obliquity_cycle_period_years", "chaotic_obliquity")


def clean_orbit(raw: Any) -> Dict[str, Any]:
    """The star and orbit settings a request changed, each read as its
    setting reads it and held to its range (world/config.py LIMITS); ``{}``
    when none, so the planet is built exactly as without them. A setting
    outside :data:`ORBIT_SETTINGS`, or one that is not a value it can take,
    is refused."""
    from .config import SETTING_CHOICES, PlanetConfig, _coerce_config_value, clamp_field
    if raw in (None, ""):
        return {}
    if not isinstance(raw, Mapping):
        raise RegionWorldError("The star and orbit must be a set of settings")
    unknown = sorted(set(raw) - set(ORBIT_SETTINGS))
    if unknown:
        raise RegionWorldError(f"Not a star or orbit setting: {', '.join(unknown)}")
    defaults = PlanetConfig()
    out: Dict[str, Any] = {}
    for name in ORBIT_SETTINGS:
        if name not in raw:
            continue
        try:
            value = _coerce_config_value(name, raw[name], getattr(defaults, name))
            value, _clamped = clamp_field(name, value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise RegionWorldError(f"Check the star and orbit: {exc}") from exc
        offered = SETTING_CHOICES.get(name)
        if offered and value not in {key for key, _label in offered}:
            raise RegionWorldError(f"Choose one of the offered options for {name}")
        out[name] = value
    return out


# ---------------------------------------------------------------------------
# The plan: every level's cell size and estimate before there is a world
# ---------------------------------------------------------------------------

def host_seconds(tier: str) -> float:
    """Reference wall time for building a host with this installation's solver."""
    from .transport_kernel import available
    return (HOST_SECONDS if available() else HOST_SECONDS_FALLBACK)[tier]


def plan(size: Mapping[str, Any], room: Mapping[str, int]) -> Dict[str, Any]:
    """Each detail level's finest cell and R1's estimate for this machine, on
    the host planet the region will be searched for on; with the host's own
    build time added to the level's."""
    tier = host_tier(size)
    globe_seconds = host_seconds(tier)
    rows, _cols = HOST_GRIDS[tier]
    world_cell = math.pi * EARTH_RADIUS_KM / rows
    extent = {"kind": "centre", "lat": 45.0, "lon": 0.0, "width": size["width_km"],
              "height": size["height_km"], "unit": "km"}
    shape = rm.region_shape(rm.clean_extent(extent), EARTH_RADIUS_KM)
    levels = {}
    level_steps = {level: rm.frame_steps(shape, rm.level_chain(world_cell, shape.side_km, level))
                   for level in rm.LEVEL_ORDER}
    estimates = rm.level_estimates(level_steps, room)
    for level, steps in level_steps.items():
        estimate = estimates[level]
        levels[level] = {
            "cells_across": rm.DETAIL_LEVELS[level],
            "cell_m": round(float(steps[-1].frame.cell_km) * 1000.0, 1),
            "width": steps[-1].frame.w, "height": steps[-1].frame.h,
            "steps": [{"kind": sf.kind, "cell_km": round(sf.frame.cell_km, 4)} for sf in steps],
            "estimate": estimate,
            "total_seconds": round(globe_seconds + estimate["seconds"] + PEOPLES_SECONDS, 1),
        }
    return {"size": dict(size), "label": size_label(size),
            "host": {"tier": tier, "seconds": globe_seconds,
                     "cell_km": round(world_cell, 2)},
            "levels": levels, "estimate_basis": rm.ESTIMATE_BASIS,
            "physics_floor_km": rm.PHYSICS_FLOOR_KM}


# ---------------------------------------------------------------------------
# Searching the host planet for windows
# ---------------------------------------------------------------------------

def inverse_laea(lat0, lon0, x_km, y_km, radius_km: float = EARTH_RADIUS_KM):
    """Latitude and longitude (degrees) of plane points (km east and north)
    on a Lambert azimuthal equal-area plane centred on (lat0, lon0); centres
    broadcast against points."""
    phi0 = np.deg2rad(np.asarray(lat0, dtype=float))
    lam0 = np.deg2rad(np.asarray(lon0, dtype=float))
    x = np.asarray(x_km, dtype=float)
    y = np.asarray(y_km, dtype=float)
    rho = np.hypot(x, y)
    c = 2.0 * np.arcsin(np.clip(rho / (2.0 * radius_km), -1.0, 1.0))
    sin_c, cos_c = np.sin(c), np.cos(c)
    safe = np.where(rho > 1e-9, rho, 1.0)
    sin_phi = cos_c * np.sin(phi0) + np.where(rho > 1e-9, y * sin_c * np.cos(phi0) / safe, 0.0)
    lat = np.arcsin(np.clip(sin_phi, -1.0, 1.0))
    lon = lam0 + np.arctan2(x * sin_c, rho * np.cos(phi0) * cos_c - y * np.sin(phi0) * sin_c)
    return np.rad2deg(lat), (np.rad2deg(lon) + 180.0) % 360.0 - 180.0


def sample_global(field: np.ndarray, lat, lon, sheet=None) -> np.ndarray:
    """An equirectangular field at latitudes and longitudes, bilinear,
    wrapping east-west and clamped at the poles. On a flat world's
    ``sheet`` (frame degrees) the columns wrap only round a torus and are
    held at the sheet's edges otherwise."""
    height, width = field.shape
    row = (90.0 - np.asarray(lat, dtype=float)) / 180.0 * height - 0.5
    col = (np.asarray(lon, dtype=float) + 180.0) / 360.0 * width - 0.5
    row = np.clip(row, 0.0, height - 1.0)
    if sheet is not None and not sheet.wraps:
        col = np.clip(col, 0.0, width - 1.0)
    r0 = np.minimum(np.floor(row).astype(np.int64), max(height - 2, 0))
    r1 = np.minimum(r0 + 1, height - 1)
    fr = row - r0
    c0f = np.floor(col)
    fc = col - c0f
    c0 = c0f.astype(np.int64) % width
    c1 = (c0 + 1) % width
    f = np.asarray(field, dtype=np.float32)
    top = f[r0, c0] * (1 - fc) + f[r0, c1] * fc
    bottom = f[r1, c0] * (1 - fc) + f[r1, c1] * fc
    return top * (1 - fr) + bottom * fr


WINDOW_FIELDS = ("elevation", "land", "temp_annual", "precip_annual")


def read_host(world_dir: str) -> Dict[str, np.ndarray]:
    """The host planet's fields the search reads."""
    path = os.path.join(world_dir, "world_data.npz")
    out: Dict[str, np.ndarray] = {}
    with np.load(path, allow_pickle=False) as data:
        for name in WINDOW_FIELDS:
            out[name] = np.asarray(data[name], dtype=np.float32)
        for name in ("is_river", "lake"):
            if name in data.files:
                out[name] = np.asarray(data[name], dtype=np.float32)
    return out


def _centres(spacing_km: float, max_lat: float = 85.0) -> Tuple[np.ndarray, np.ndarray]:
    """Window centres on rows of latitude ``spacing_km`` apart, each row's
    centres the same ground distance apart."""
    lats, lons = [], []
    step = spacing_km / 111.195
    for lat in np.arange(-max_lat + step / 2.0, max_lat, step):
        count = max(1, int(round(360.0 * 111.195 * math.cos(math.radians(lat)) / spacing_km)))
        offset = (len(lats) % 2) * 0.5
        lon = -180.0 + (np.arange(count) + 0.5 + offset) * 360.0 / count
        lats.append(np.full(count, lat))
        lons.append((lon + 180.0) % 360.0 - 180.0)
    return np.concatenate(lats), np.concatenate(lons)


def window_stats(fields: Mapping[str, np.ndarray], lat, lon, width_km: float,
                 height_km: float, samples: int, sheet=None) -> Dict[str, np.ndarray]:
    """What a window of the host planet holds, for windows centred on each
    (lat, lon): its land share, the land's mean temperature and rainfall,
    its mean and greatest height and relief, whether a river crosses it or a
    lake lies in it, and
    the land share of a ring as wide again round it. On a flat world's
    ``sheet`` the windows are straight km on it."""
    lat = np.asarray(lat, dtype=float)[:, None]
    lon = np.asarray(lon, dtype=float)[:, None]
    t = (np.arange(samples) + 0.5) / samples - 0.5
    gx, gy = np.meshgrid(t * width_km, t * height_km)
    inverse = _inverse_for(sheet)
    pl, po = inverse(lat, lon, gx.ravel()[None, :], gy.ravel()[None, :])

    def sample_global(field, a, b):
        return _sample(field, a, b, sheet)

    land = np.clip(sample_global(fields["land"], pl, po), 0.0, 1.0)
    elevation = sample_global(fields["elevation"], pl, po)
    temp = sample_global(fields["temp_annual"], pl, po)
    rain = sample_global(fields["precip_annual"], pl, po)
    weight = land + 1e-6
    share = land.mean(axis=1)
    land_elev = np.where(land > 0.5, elevation, np.nan)
    with np.errstate(all="ignore"), warnings.catch_warnings():
        # A window of open sea has no land heights.
        warnings.simplefilter("ignore", RuntimeWarning)
        high = np.nanmax(land_elev, axis=1)
        low = np.nanmin(land_elev, axis=1)
        mean_elev = np.nanmean(land_elev, axis=1)
    high = np.nan_to_num(high, nan=0.0)
    relief = np.nan_to_num(high - low, nan=0.0)
    mean_elev = np.nan_to_num(mean_elev, nan=0.0)
    out = {"land_share": share, "temp": (temp * weight).sum(axis=1) / weight.sum(axis=1),
           "rain": (rain * weight).sum(axis=1) / weight.sum(axis=1),
           "mean_elevation": mean_elev, "highest": high, "relief": relief}
    if "is_river" in fields:
        river = sample_global(fields["is_river"], pl, po)
        out["river"] = (river > 0.35).any(axis=1)
    else:
        out["river"] = np.zeros(share.shape, dtype=bool)
    if "lake" in fields:
        out["lake"] = (sample_global(fields["lake"], pl, po) > 0.35).any(axis=1)
    else:
        out["lake"] = np.zeros(share.shape, dtype=bool)
    # A ring as wide again round the window: is the sea near?
    edge = t * 2.0
    rx = np.r_[edge * width_km, np.full(samples, width_km),
               edge * width_km, np.full(samples, -width_km)]
    ry = np.r_[np.full(samples, height_km), edge * height_km,
               np.full(samples, -height_km), edge * height_km]
    rl, ro = inverse(lat, lon, rx[None, :], ry[None, :])
    out["ring_land_share"] = np.clip(sample_global(fields["land"], rl, ro), 0.0, 1.0).mean(axis=1)
    return out


def _inverse_for(sheet):
    """The host's plane round a centre: the globe's equal-area plane, or a
    flat world's sheet read straight (world/frames.py ``sheet_degrees``)."""
    if sheet is None:
        return inverse_laea
    from .frames import sheet_degrees
    return lambda lat0, lon0, x, y: sheet_degrees(sheet, lat0, lon0, x, y)


_sample = sample_global


def _ramp(value, good, bad):
    """0 where ``value`` reaches ``good``, 1 where it reaches ``bad``."""
    return np.clip((np.asarray(value, dtype=float) - good) / (bad - good), 0.0, 1.0)


def penalties(stats: Mapping[str, np.ndarray], lat: np.ndarray,
              aim: Mapping[str, str], latitude_chosen: bool) -> Dict[str, Tuple[float, np.ndarray]]:
    """Each ask's weight and how far each window is from it (0 meets it,
    1 is far from it)."""
    out: Dict[str, Tuple[float, np.ndarray]] = {}
    share = stats["land_share"]
    absolute = np.abs(lat)
    if "latitude" in aim:
        low, high = LATITUDE_BANDS[aim["latitude"]]
        outside = np.maximum(low - absolute, 0.0) + np.maximum(absolute - high, 0.0)
        out["latitude"] = (3.0 if latitude_chosen else 1.5, np.clip(outside / 12.0, 0.0, 1.0))
    hemisphere = aim.get("hemisphere")
    if hemisphere:
        out["hemisphere"] = (1.0, ((lat < 0) if hemisphere == "north" else (lat > 0)).astype(float))
    temperature = aim.get("temperature")
    if temperature == "cold":
        # Cold, not frozen: a cold land still holds forest and people.
        # "Polar", "arctic" and the like ask for the ice by latitude.
        out["temperature"] = (1.5, np.maximum(_ramp(stats["temp"], 3.0, 15.0),
                                              _ramp(stats["temp"], -8.0, -20.0)))
    elif temperature == "warm":
        out["temperature"] = (1.5, _ramp(stats["temp"], 20.0, 8.0))
    wetness = aim.get("wetness")
    if wetness == "arid":
        out["wetness"] = (1.5, _ramp(stats["rain"], 350.0, 1000.0))
    elif wetness == "wet":
        out["wetness"] = (1.5, _ramp(stats["rain"], 1300.0, 500.0))
    elif wetness == "moderate":
        out["wetness"] = (1.5, np.maximum(_ramp(stats["rain"], 500.0, 250.0),
                                          _ramp(stats["rain"], 1300.0, 2000.0)))
    coast = aim.get("coast")
    if coast == "coast":
        out["coast"] = (1.5, np.maximum(_ramp(share, 0.4, 0.05), _ramp(share, 0.8, 0.99)))
    elif coast == "islands":
        out["coast"] = (1.5, np.maximum(_ramp(share, 0.15, 0.02), _ramp(share, 0.5, 0.9)))
    elif coast == "island":
        # Land the sea goes round: most of the window's own ground, almost
        # none of the ring round it (a continent's cape keeps a quarter).
        out["coast"] = (1.5, np.maximum.reduce([_ramp(share, 0.3, 0.08), _ramp(share, 0.85, 0.98),
                                                _ramp(stats["ring_land_share"], 0.15, 0.5)]))
    elif coast == "interior":
        nearest = np.minimum(share, stats["ring_land_share"])
        out["coast"] = (1.5, _ramp(nearest, 0.995, 0.7))
    else:
        # A region is land the author chose: mostly land, unless asked.
        out["land"] = (0.7, _ramp(share, 0.7, 0.25))
    relief = aim.get("relief")
    if relief == "rugged":
        rugged = np.maximum(stats["highest"], stats["mean_elevation"] * 1.5)
        out["relief"] = (1.0, _ramp(rugged, 2200.0, 400.0))
    elif relief == "high":
        out["relief"] = (1.0, _ramp(stats["mean_elevation"], 1200.0, 300.0))
    elif relief == "low":
        out["relief"] = (1.0, np.maximum(_ramp(stats["mean_elevation"], 350.0, 1200.0),
                                         _ramp(stats["relief"], 500.0, 1500.0)))
    elif relief == "hilly":
        # Broken ground, but no great range.
        out["relief"] = (1.0, np.maximum(_ramp(stats["relief"], 350.0, 100.0),
                                         _ramp(stats["highest"], 1800.0, 3000.0)))
    elif relief == "mixed":
        # A range and the lowland at its foot in the one window.
        out["relief"] = (1.0, np.maximum(_ramp(stats["relief"], 1500.0, 500.0),
                                         _ramp(stats["mean_elevation"], 900.0, 1600.0)))
    if aim.get("river") == "river":
        out["river"] = (0.6, (~stats["river"]).astype(float))
    if aim.get("lake") == "lakes":
        out["lake"] = (0.8, (~stats["lake"]).astype(float))
    return out


def window_samples(fields: Mapping[str, np.ndarray], size: Mapping[str, Any],
                   sheet=None) -> int:
    """Samples across a window: half a host cell apart, 7 to 15."""
    cell_km = math.pi * EARTH_RADIUS_KM / fields["land"].shape[0]
    if sheet is not None:
        cell_km = sheet.height_km / fields["land"].shape[0]
    side = max(float(size["width_km"]), float(size["height_km"]))
    return int(np.clip(round(side / cell_km * 1.5), 7, 15))


def search_fields(fields: Mapping[str, np.ndarray], size: Mapping[str, Any],
                  aim_reading: Mapping[str, Any], *, count: int = DEFAULT_CANDIDATES,
                  sheet=None) -> List[Dict[str, Any]]:
    """The best windows of the region's size on the host planet's fields,
    apart from one another: each with its centre, score (0-100), what it
    holds and which asks it meets. On a flat world's ``sheet`` the windows
    are laid straight across it, and a latitude asked for is not read (a
    sheet has none)."""
    count = int(min(MAX_CANDIDATES, max(1, count)))
    height, _width = fields["land"].shape
    cell_km = math.pi * EARTH_RADIUS_KM / height
    width_km, height_km = float(size["width_km"]), float(size["height_km"])
    side = max(width_km, height_km)
    if sheet is not None:
        from .flat_closer import sheet_centres
        cell_km = sheet.height_km / height
        spacing = max(side / 3.0, cell_km / 2.0,
                      math.sqrt(sheet.width_km * sheet.height_km / MAX_CENTRES))
        lat, lon = sheet_centres(sheet, spacing, width_km, height_km)
    else:
        spacing = max(side / 3.0, cell_km / 2.0, math.sqrt(4.0 * math.pi * EARTH_RADIUS_KM ** 2
                                                           / MAX_CENTRES))
        lat, lon = _centres(spacing)
    samples = window_samples(fields, size, sheet)
    stats = window_stats(fields, lat, lon, width_km, height_km, samples, sheet)
    aim = aim_reading.get("aim") or {}
    if sheet is not None:
        aim = {kind: value for kind, value in aim.items()
               if kind not in ("latitude", "hemisphere")}
    asks = penalties(stats, lat, aim, bool(aim_reading.get("latitude_chosen")))
    total_weight = sum(weight for weight, _p in asks.values()) or 1.0
    miss = sum(weight * p for weight, p in asks.values()) / total_weight
    # Some land always: a window of open sea is no region.
    usable = stats["land_share"] >= 0.08
    score = np.where(usable, 100.0 * (1.0 - miss), -1.0)
    # Ties go to the window nearest the share of land the brief implies: a
    # coast's middle, islands' scatter, or else the most ground to work on.
    middle = {"coast": 0.6, "islands": 0.3, "island": 0.55}.get(aim.get("coast"))
    tie = (-np.abs(stats["land_share"] - middle) if middle is not None
           else stats["land_share"])
    if sheet is None and not any(kind in aim for kind in ("latitude", "temperature")):
        # Nothing asked of where it lies or how warm: "good land anywhere"
        # is land people can live on. Every all-land window tied at 100
        # and the scan runs from the south pole, so a brief left at Any
        # offered nine places at 81-83 degrees south, all ice at -12 C.
        # Within that, the mildest first rather than the coldest that
        # passes, which the same southward scan would put first again.
        tie = tie + (1.0 - np.maximum(_ramp(stats["temp"], 8.0, -10.0),
                                      _ramp(stats["temp"], 24.0, 32.0))) \
            + 0.01 * (1.0 - np.clip(np.abs(stats["temp"] - 15.0) / 40.0, 0.0, 1.0))
    order = np.argsort(-(score + 0.5 * tie), kind="stable")
    apart_km = max(1.5 * side, 2.5 * cell_km)
    centres = np.stack([np.cos(np.deg2rad(lat)) * np.cos(np.deg2rad(lon)),
                        np.cos(np.deg2rad(lat)) * np.sin(np.deg2rad(lon)),
                        np.sin(np.deg2rad(lat))], axis=1)
    cos_apart = math.cos(apart_km / EARTH_RADIUS_KM)
    chosen: List[int] = []
    for index in order:
        if score[index] < 0 or len(chosen) >= count:
            break
        if chosen and sheet is not None:
            # Straight km apart on the sheet.
            if np.min(sheet.km(lat[chosen], lon[chosen], lat[index], lon[index])) < apart_km:
                continue
        elif chosen and (centres[chosen] @ centres[index]).max() > cos_apart:
            continue
        chosen.append(int(index))
    out = []
    for rank, index in enumerate(chosen):
        meets = {kind: bool(p[index] < 0.25) for kind, (_w, p) in asks.items()}
        # A chosen option is met when every ask it stands for is.
        for ask in aim_reading.get("asks") or []:
            if ask.get("kinds"):
                meets[ask["kind"]] = all(meets.get(kind, True) for kind in ask["kinds"])
        out.append({
            "rank": rank + 1, "lat": round(float(lat[index]), 4), "lon": round(float(lon[index]), 4),
            "score": round(float(score[index]), 1),
            "land_share": round(float(stats["land_share"][index]), 3),
            "temperature_c": round(float(stats["temp"][index]), 1),
            "precipitation_mm": round(float(stats["rain"][index])),
            "mean_elevation_m": round(float(stats["mean_elevation"][index])),
            "highest_m": round(float(stats["highest"][index])),
            "relief_m": round(float(stats["relief"][index])),
            "river": bool(stats["river"][index]),
            "coast": bool(0.05 < stats["land_share"][index] < 0.95
                          or stats["ring_land_share"][index] < 0.95),
            "meets": meets,
        })
    return out


def preview_png(fields: Mapping[str, np.ndarray], lat: float, lon: float,
                width_km: float, height_km: float, *, pixels: int = PREVIEW_PIXELS,
                sheet=None) -> bytes:
    """A small relief picture of the host planet round a window, the window
    outlined: at least five host cells across, so a region smaller than a
    cell still shows the ground it sits in."""
    from PIL import Image, ImageDraw
    from .continent_views import hill_shade
    from .map_appearance import land_ramp, ramp, ramp_stops
    height, _width = fields["land"].shape
    cell_km = math.pi * EARTH_RADIUS_KM / height if sheet is None else sheet.height_km / height
    context = max(2.0 * max(width_km, height_km), 6.0 * cell_km)
    t = ((np.arange(pixels) + 0.5) / pixels - 0.5) * context
    gx, gy = np.meshgrid(t, -t)
    pl, po = _inverse_for(sheet)(lat, lon, gx, gy)
    # The coast traced where the planet's signed height crosses zero between
    # its cell centres, not cell by cell.
    from .continent_views import signed_height
    signed = sample_global(signed_height(fields["elevation"], fields["land"] > 0.5), pl, po,
                           sheet)
    land = signed > 0
    shade = hill_shade(signed, context / pixels)
    land_stops, sea_stops = ramp_stops("natural")
    rgb = np.where(land[..., None], land_ramp(signed, land_stops),
                   ramp(np.minimum(signed, 0.0), sea_stops))
    rgb = rgb * np.where(land[..., None], (0.62 + 0.5 * shade)[..., None],
                         (0.85 + 0.25 * shade)[..., None])
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    draw = ImageDraw.Draw(image)
    scale = pixels / context
    half_w, half_h = width_km / 2.0 * scale, height_km / 2.0 * scale
    middle = pixels / 2.0
    box = [middle - half_w, middle - half_h, middle + half_w, middle + half_h]
    draw.rectangle(box, outline=(250, 247, 238), width=3)
    draw.rectangle(box, outline=(122, 32, 52), width=1)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def forward_laea(lat0: float, lon0: float, lat, lon, radius_km: float = EARTH_RADIUS_KM):
    """Plane points (km east and north) of latitudes and longitudes on the
    Lambert azimuthal equal-area plane centred on (lat0, lon0): the inverse
    of :func:`inverse_laea`."""
    phi0, lam0 = math.radians(lat0), math.radians(lon0)
    phi = np.deg2rad(np.asarray(lat, dtype=float))
    delta = np.deg2rad(np.asarray(lon, dtype=float)) - lam0
    cos_c = math.sin(phi0) * np.sin(phi) + math.cos(phi0) * np.cos(phi) * np.cos(delta)
    k = np.sqrt(2.0 / np.maximum(1.0 + cos_c, 1e-12))
    x = radius_km * k * np.cos(phi) * np.sin(delta)
    y = radius_km * k * (math.cos(phi0) * np.sin(phi) - math.sin(phi0) * np.cos(phi) * np.cos(delta))
    return x, y


#: Fine cells the refinement solves across a preview, at most, per pixel of
#: it: the window is simulated no finer than the card shows it.
PREVIEW_CELLS_PER_PIXEL = 0.6
#: A preview's JPEG quality: a shaded relief at this size is a tenth of the
#: bytes as a PNG, and the square still draws clean.
PREVIEW_QUALITY = 88
#: The share of the regional refinement's own sub-cell relief a preview
#: adds below its solved cells: at the card's size the full amount reads as
#: an even orange peel over plains and ranges alike.
PREVIEW_DETAIL = 0.6
#: Pixels of land or sea smaller than this in a preview are folded into
#: what surrounds them: a flat coast near sea level otherwise draws as a
#: spray of one-pixel islands, each inked.
PREVIEW_SPECK_PX = 10
#: How deep a lake is coloured: as a sea this deep.
LAKE_DEPTH_M = -120.0


def _without_specks(land: np.ndarray, lake: np.ndarray) -> np.ndarray:
    """``land`` with its islets and sea holes under PREVIEW_SPECK_PX pixels
    folded into what surrounds them (lakes are kept as lakes)."""
    import cv2
    out = land.copy()
    for value in (True, False):
        mask = (out == value) & ~lake
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=4)
        small = np.flatnonzero(stats[:, cv2.CC_STAT_AREA] < PREVIEW_SPECK_PX)
        small = small[small > 0]
        if small.size:
            out[np.isin(labels, small)] = not value
    return out


def preview_context_km(width_km: float, height_km: float, cell_km: float) -> float:
    """The ground a preview shows across: the region and as much again
    round it, and at least two host cells, so a small region still shows
    the coast or range it sits in."""
    return max(2.0 * max(width_km, height_km), 2.0 * cell_km)


def _sample_grid(field: np.ndarray, rows, cols) -> np.ndarray:
    """A grid at fractional (row, col) positions of its cell centres,
    bilinear and clamped at its edges."""
    height, width = field.shape
    rows = np.clip(np.asarray(rows, dtype=float), 0.0, height - 1.0)
    cols = np.clip(np.asarray(cols, dtype=float), 0.0, width - 1.0)
    r0 = np.minimum(np.floor(rows).astype(np.int64), max(height - 2, 0))
    c0 = np.minimum(np.floor(cols).astype(np.int64), max(width - 2, 0))
    r1, c1 = np.minimum(r0 + 1, height - 1), np.minimum(c0 + 1, width - 1)
    fr, fc = rows - r0, cols - c0
    f = np.asarray(field, dtype=np.float32)
    top = f[r0, c0] * (1 - fc) + f[r0, c1] * fc
    bottom = f[r1, c0] * (1 - fc) + f[r1, c1] * fc
    return top * (1 - fr) + bottom * fr


def refined_preview(saved: Tuple[Mapping[str, np.ndarray], Any], lat: float, lon: float,
                    width_km: float, height_km: float, *,
                    pixels: int = PREVIEW_PIXELS) -> bytes:
    """A candidate's picture at the card's own pixels, from the host
    planet's ground refined in the window: the regional re-simulation
    (world/downscale.py: generated sub-cell relief, its rain, its rivers
    routed on it) at the finest scale the picture shows, and below that a
    fractal relief scaled by the ground's own roughness, so a plain stays
    smooth and a range gets ridges. Relief shaded, the coast inked, the
    rivers drawn as lines, the region's square outlined. A JPEG.

    ``saved`` is ``(fields, cfg)`` from ``downscale._saved_fields``. Raises
    ``ValueError`` for a window the re-simulation cannot frame."""
    from PIL import Image, ImageDraw
    from . import downscale as ds
    from .continent_views import hill_shade
    from .map_appearance import land_ramp, ramp, ramp_stops
    from .river_display import WINDOW_SPACING_PX, drawn_threshold_km2
    fields, cfg = saved
    height, width = fields["elevation"].shape
    lat_step, lon_step = 180.0 / height, 360.0 / width
    cell_km = math.pi * EARTH_RADIUS_KM / height
    context = preview_context_km(width_km, height_km, cell_km)
    km_per_px = context / pixels
    t = ((np.arange(pixels) + 0.5) / pixels - 0.5) * context
    gx, gy = np.meshgrid(t, -t)
    pl, po = inverse_laea(lat, lon, gx, gy)
    east_of = (po - lon + 180.0) % 360.0 - 180.0
    bounds = ds.clamp_bounds(float(pl.max()), float(pl.min()),
                             lon + float(east_of.min()), lon + float(east_of.max()))
    across = max((bounds[0] - bounds[1]) / lat_step, (bounds[3] - bounds[2]) / lon_step, 1.0)
    scale = max(ds.HD_SCALES)
    while scale > min(ds.HD_SCALES) and across * scale > pixels * PREVIEW_CELLS_PER_PIXEL:
        scale //= 2
    scale = ds.fit_scale(bounds, scale, height, width)
    sea = float(getattr(cfg, "sea_level_m", 0.0))
    result = ds.downscale_window(
        fields, bounds=bounds, scale=scale, seed=int(getattr(cfg, "seed", 0)),
        planet_radius_km=float(getattr(cfg, "radius_km", 6100.0)),
        lapse_c_per_km=float(getattr(cfg, "lapse_rate_c_per_km", 6.2)),
        sea_level_m=sea, cfg=cfg, biomes=False)
    # Where the result's fine cells lie: its first row and column are the
    # window's first coarse cell inside the margin.
    _row0, _row1, col0, _col1 = ds._window_slice(bounds, height, width, lat_step, lon_step,
                                                ds.MARGIN_CELLS)
    # The raster reaches a pole beside one (downscale ``_pole_margins``).
    top = float(result["extent"][0])
    left = -180.0 + (col0 + ds.MARGIN_CELLS) * lon_step
    fine_lat, fine_lon = lat_step / scale, lon_step / scale
    rows = (top - pl) / fine_lat - 0.5
    signed = np.asarray(result["elevation"], dtype=np.float32) - sea
    fine_rows, fine_cols = signed.shape
    # Columns either side of the window's middle, so ground to its west is
    # not read as far to its east.
    middle_lon = left + fine_cols * fine_lon / 2.0
    cols = (((po - middle_lon + 180.0) % 360.0 - 180.0) / fine_lon + fine_cols / 2.0) - 0.5
    ground = _sample_grid(signed, rows, cols)
    # Beside a pole the picture runs round more of the planet than a window
    # holds (downscale MAX_SPAN_DEG). Its ground there is the planet's own:
    # the window's edge cells drawn on made rings and a hard seam.
    inside = np.minimum(np.minimum(cols, fine_cols - 1 - cols), np.minimum(
        np.where(top >= 90.0 - 1e-6, np.inf, rows),
        np.where(float(result["extent"][1]) <= -90.0 + 1e-6, np.inf, fine_rows - 1 - rows)))
    refined = np.clip(inside / (2.0 * scale) + 0.5, 0.0, 1.0).astype(np.float32)
    if refined.min() < 1.0:
        planet = np.asarray(fields["elevation"], dtype=np.float32) - sea
        ground = ground * refined + sample_global(planet, pl, po) * (1.0 - refined)
    # Below the solved cells: relief as rough as the ground round it is.
    km_per_cell = float(result.get("km_per_cell") or context)
    octaves = int(np.clip(round(math.log2(max(km_per_cell / km_per_px, 1.0))), 0, 6))
    if octaves:
        rough = ds._coarse_relief(np.maximum(signed, -200.0))
        seed = (int(getattr(cfg, "seed", 0)) * 1_000_003
                + int(round(lat * 1000)) * 7919 + int(round(lon * 1000))) % (2 ** 63)
        noise = ds._fbm(np.random.default_rng(seed), ground.shape, octaves=octaves,
                        start=max(2, int(context / km_per_cell)))
        ground = ground + (noise * _sample_grid(rough, rows, cols) * refined * PREVIEW_DETAIL
                           * ds.DETAIL_FRACTION / ds._FBM_RANGE).astype(np.float32)
    lake = (_sample_grid(np.asarray(result["lake"], dtype=np.float32), rows, cols) * refined > 0.5
            if result.get("lake") is not None else np.zeros(ground.shape, dtype=bool))
    land = _without_specks((ground > 0) & ~lake, lake)
    ground = np.where(land, np.maximum(ground, 0.5), np.minimum(ground, -0.5))
    shade = hill_shade(np.where(lake, -1.0, ground), km_per_px)
    land_stops, sea_stops = ramp_stops("natural")
    rgb = np.where(land[..., None], land_ramp(ground, land_stops),
                   ramp(np.where(lake, LAKE_DEPTH_M, np.minimum(ground, 0.0)), sea_stops))
    rgb = rgb * np.where(land[..., None], (0.62 + 0.5 * shade)[..., None],
                         (0.85 + 0.25 * shade)[..., None])
    # The coast inked one pixel wide on the land side.
    padded = np.pad(land, 1, mode="edge")
    shore = land & ~(padded[:-2, 1:-1] & padded[2:, 1:-1] & padded[1:-1, :-2] & padded[1:-1, 2:])
    rgb = np.where(shore[..., None], rgb * 0.55, rgb)
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    # Rivers and the square drawn twice as fine and brought down, smooth.
    fine = 2
    over = Image.new("RGBA", (pixels * fine, pixels * fine), (0, 0, 0, 0))
    draw = ImageDraw.Draw(over)
    threshold = max(float(result.get("channel_threshold_km2") or 1.0), 1e-6)
    for line in ds.river_lines(result, drawn_threshold_km2(km_per_px, WINDOW_SPACING_PX)):
        points = np.asarray(line["points"], dtype=float)
        x_km, y_km = forward_laea(lat, lon, top - points[:, 1] * fine_lat,
                                  left + points[:, 0] * fine_lon)
        px = (x_km / context + 0.5) * pixels * fine
        py = (0.5 - y_km / context) * pixels * fine
        weight = float(np.clip(0.55 + 0.45 * math.log10(1.0 + line["flow_km2"] / threshold),
                               0.55, 2.4))
        draw.line(list(zip(px.tolist(), py.tolist())), fill=(64, 118, 176, 255),
                  width=max(1, int(round(weight * fine))), joint="curve")
    scale_px = pixels * fine / context
    half_w, half_h = width_km / 2.0 * scale_px, height_km / 2.0 * scale_px
    middle = pixels * fine / 2.0
    box = [middle - half_w, middle - half_h, middle + half_w, middle + half_h]
    draw.rectangle(box, outline=(250, 247, 238, 255), width=3 * fine)
    draw.rectangle(box, outline=(122, 32, 52, 255), width=fine)
    image = Image.alpha_composite(image.convert("RGBA"),
                                  over.resize((pixels, pixels), Image.LANCZOS)).convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=PREVIEW_QUALITY, optimize=True)
    return buffer.getvalue()


def _previews(world_dir: str, fields: Mapping[str, np.ndarray], rows: Sequence[Mapping[str, Any]],
              size: Mapping[str, Any], sheet=None) -> List[str]:
    """Each candidate's picture as a data URL, refined in parallel; a
    window the refinement cannot frame keeps the host planet's own ground.
    A flat world's candidates show its own ground on the sheet (the
    refinement frames a globe's windows)."""
    from .generation_performance import SidePool
    from .downscale import _saved_fields
    saved = None
    if sheet is None:
        try:
            saved_fields, cfg, _stamp = _saved_fields(world_dir)
            saved = (saved_fields, cfg)
        except (OSError, ValueError, KeyError):
            saved = None

    def one(row):
        if saved is not None:
            try:
                body = refined_preview(saved, row["lat"], row["lon"],
                                       size["width_km"], size["height_km"])
                return "data:image/jpeg;base64," + base64.b64encode(body).decode("ascii")
            except ValueError:
                pass
        body = preview_png(fields, row["lat"], row["lon"], size["width_km"], size["height_km"],
                           sheet=sheet)
        return "data:image/png;base64," + base64.b64encode(body).decode("ascii")

    if not rows:
        return []
    # Each preview's ground in the host world's own biomes (world/custom_biomes.py).
    from .custom_biomes import carried
    from .performance import usable_cpus
    with SidePool(max_workers=max(1, min(len(rows), usable_cpus()))) as pool:
        return list(pool.map(carried(one), rows))


def search(world_dir: str, size: Mapping[str, Any], text: Any,
           latitude_band: Optional[str] = None, *, count: int = DEFAULT_CANDIDATES,
           choices: Any = None) -> Dict[str, Any]:
    """Candidate regions on a saved host planet, best first, each with a
    preview of its ground refined in the window (a data URL)."""
    from .flat_closer import sheet_for
    sheet = sheet_for(world_dir)
    reading = read_aim(text, latitude_band, choices)
    fields = read_host(world_dir)
    found = search_fields(fields, size, reading, count=count, sheet=sheet)
    for row, picture in zip(found, _previews(world_dir, fields, found, size, sheet)):
        row["preview"] = picture
    height, _width = fields["land"].shape
    cell_km = math.pi * EARTH_RADIUS_KM / height if sheet is None else sheet.height_km / height
    out = {"size": dict(size), "label": size_label(size), "reading": reading,
           "host_cell_km": round(cell_km, 2), "candidates": found}
    if sheet is not None:
        from .flat_closer import sheet_record
        out["sheet"] = sheet_record(sheet)
    return out


# ---------------------------------------------------------------------------
# The world's record
# ---------------------------------------------------------------------------

def host_record(size: Mapping[str, Any], level: str, text: Any,
                latitude_band: Optional[str], choices: Any = None,
                orbit: Any = None, disc: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """What a host planet's manifest says before its region is chosen: its
    choices too, the planet's look among them, which the region's crowning
    reads its polity from, and the star and orbit the author set
    (:func:`clean_orbit`), only when they set one. A disc world's globe
    keeps its disc (world/disc_worlds.py ``clean_disc``)."""
    if level not in rm.DETAIL_LEVELS:
        raise RegionWorldError("Choose Standard, High or Ultra")
    chosen = clean_choices(choices)
    planet = clean_planet(choices)
    if planet:
        chosen["planet"] = planet
    seasons = clean_seasons(choices)
    if seasons:
        chosen["seasons"] = seasons
    record = {"schema_version": SCHEMA_VERSION, "stage": "host",
              "size": {k: size[k] for k in ("width", "height", "unit", "width_km", "height_km")},
              "level": level, "brief": str(text or "").strip()[:4000],
              "latitude_band": str(latitude_band or "auto"), "choices": chosen, "region": None}
    own_orbit = clean_orbit(orbit)
    if own_orbit:
        record["orbit"] = own_orbit
    if disc:
        record["shape"] = "disc"
        record["disc"] = dict(disc)
    return record


#: A host planet no region was chosen on for this long is one the author
#: left: the next region world's host, and the Library's next listing, clear
#: it away (discard_hosts).
ABANDONED_HOST_SECONDS = 6 * 3600


def unchosen_host(manifest: Optional[Mapping[str, Any]]) -> bool:
    """Whether a world is a region world's host planet with no region chosen
    yet: the planet Create searches for places on. It is part of the region
    world it becomes, never a world of its own, so the Library, its search,
    the storage panel and the Trash leave it out until a region is chosen on
    it, and it is deleted, never moved to the Trash."""
    record = (manifest or {}).get(MANIFEST_KEY)
    return isinstance(record, Mapping) and not record.get("region")


def remove_host(path: str) -> bool:
    """Delete an unchosen host planet's folder outright (never to the
    Trash). Whether it is gone."""
    from .windows_safe import remove_tree
    try:
        remove_tree(path)
    except OSError:
        pass
    return not os.path.exists(path)


def _touched(path: str, manifest: Optional[Mapping[str, Any]]) -> float:
    """When a host planet was last written: its manifest's own stamp, or
    else its folder's, so a build cut short before its stamp was saved
    still ages."""
    stamp = (manifest or {}).get("updated_at") or (manifest or {}).get("created_at")
    if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
        return float(stamp)
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def discard_hosts(worlds_root: str, *, replaces: Optional[str] = None,
                  now: Optional[float] = None,
                  keep: Sequence[str] = ()) -> List[str]:
    """Delete host planets no region was chosen on: ``replaces`` (the one
    Create searched before the brief changed), any left for
    ABANDONED_HOST_SECONDS (a build a crash or a quit cut short among them)
    and any that reached the Trash. ``keep`` names worlds a job is building
    now, left alone. Returns the ids deleted."""
    import time
    from .manifest import load_manifest
    from .trash import TRASH_DIRNAME
    now = time.time() if now is None else float(now)
    removed: List[str] = []
    try:
        names = sorted(os.listdir(worlds_root))
    except OSError:
        return removed
    for name in names:
        path = os.path.join(worlds_root, name)
        if name.startswith(".") or name in keep or not os.path.isdir(path):
            continue
        manifest = load_manifest(path)
        if not unchosen_host(manifest):
            continue
        if (name == replaces or now - _touched(path, manifest) > ABANDONED_HOST_SECONDS) \
                and remove_host(path):
            removed.append(name)
    trash = os.path.join(worlds_root, TRASH_DIRNAME)
    try:
        entries = sorted(os.listdir(trash))
    except OSError:
        entries = []
    for name in entries:
        path = os.path.join(trash, name)
        if os.path.isdir(path) and unchosen_host(load_manifest(path)) and remove_host(path):
            removed.append(name)
    return removed


def record_choice(world_dir: str, rid: str, lat: float, lon: float,
                  size: Mapping[str, Any], level: str,
                  drawn: Optional[Mapping[str, Any]] = None,
                  choices: Any = None) -> Dict[str, Any]:
    """Keep the chosen region as the world's home map; ``drawn`` names the
    author's map it was built from (world/region_drawing.py). ``choices``,
    when given, are the ones it is built with (a polity changed after the
    planet was built is the region's)."""
    from .manifest import load_manifest, update_manifest
    current = dict((load_manifest(world_dir) or {}).get(MANIFEST_KEY) or {})
    if choices is not None:
        chosen = clean_choices(choices)
        # The planet and its seasons are the host's own, built already.
        built = {key: value for key, value in (current.get("choices") or {}).items()
                 if key in ("planet", "seasons") and value}
        current["choices"] = {**chosen, **built}
    record = {**current, "schema_version": SCHEMA_VERSION, "stage": "region", "region": rid,
              "level": level, "centre": [round(float(lat), 6), round(float(lon), 6)],
              "size": {k: size[k] for k in ("width", "height", "unit", "width_km", "height_km")},
              "drawn": dict(drawn) if drawn else None}
    update_manifest(world_dir, {MANIFEST_KEY: record})
    return record


#: A region world's Library card, kept beside its region's extent: the
#: region's picture and what it holds. They travel in a project backup and
#: outlast the display-cache limit (world/storage.py), so a copy brought in
#: shows its region, not its planet, before the region is built again.
CARD_PICTURE = "card.png"
CARD_FACTS = "card.json"
#: 2: the picture is drawn smooth at the card's size (it was the region's
#: first map tile, sampled a point a pixel). 3: in relief, the view the
#: region opens on, from its finest ground (natural colour's classes come
#: from its simulated cells and showed as blocks at the card's size). 4: in
#: natural colour again, as the build window's last picture of it showed it
#: (its ice and forests; the relief card read as a different world from the
#: one just watched being built), and a disc clear past its Edge
#: (region_views.render_picture).
CARD_SCHEMA = 4
#: The view the card is drawn in: the build window's last (region_generation
#: LIVE_VIEWS).
CARD_VIEW = "natural_colour"
#: The picture's pixels: the Library shows it at most 300 CSS pixels tall
#: and 600 wide (the Continue band), drawn for a device pixel ratio of 2.
CARD_SHORT_PX = 600
CARD_LONG_PX = 1200

#: How the card words a region's year: its land's mean temperature (°C)
#: and rain (mm), each against the first bound it is under.
TEMPERATURE_WORDS = ((-5.0, "Frozen"), (3.0, "Cold"), (9.0, "Cool"), (17.0, "Temperate"),
                     (24.0, "Warm"), (math.inf, "Hot"))
RAIN_WORDS = ((250.0, "Arid"), (500.0, "Dry"), (1000.0, "Moist"), (2000.0, "Wet"),
              (math.inf, "Very wet"))


def card_paths(world_dir: str, rid: str) -> Tuple[str, str]:
    """The card's picture and facts for region ``rid``."""
    folder = rm.region_dir(world_dir, rid)
    return os.path.join(folder, CARD_PICTURE), os.path.join(folder, CARD_FACTS)


def _word(value: Optional[float], bands) -> Optional[str]:
    if value is None:
        return None
    return next(word for most, word in bands if float(value) < most)


@on_world_sheet(0)
def region_facts(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    """What a region world's overview and card say of its region, from its
    record and its settled peoples: its size and area, its detail, its
    places by kind, its realm and divisions, its rivers, lakes and year."""
    from . import region_peoples as rp
    from .manifest import load_manifest, read_json
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY) or {}
    size = record.get("size") or {}
    peoples = read_json(rp.peoples_path(world_dir, rid, level), None)
    if not isinstance(peoples, Mapping):
        raise rp.PeoplesNotBuilt("This region's peoples are not settled yet")
    measured = peoples.get("measured") or {}
    width_km, height_km = float(size.get("width_km") or 0), float(size.get("height_km") or 0)
    ruler = peoples.get("ruler") or None
    realms = [r.get("name") for r in peoples.get("realms") or [] if r.get("name")]
    climate = dict(measured.get("climate") or {})
    if climate:
        climate["temperature_word"] = _word(climate.get("temp_c"), TEMPERATURE_WORDS)
        climate["rain_word"] = _word(climate.get("rain_mm"), RAIN_WORDS)
    capital = next((p for p in peoples.get("places") or [] if p.get("class") == "capital"), None)
    area = width_km * height_km
    if isinstance(record.get("disc"), Mapping):
        # A disc's area is its circle's, not its frame's square.
        area = math.pi * float(record["disc"].get("rim_km") or 0) ** 2
    return {
        "schema_version": CARD_SCHEMA, "region": rid, "level": level,
        "name": peoples.get("name") or None,
        "size": size_label(size) if size else None,
        "area_km2": round(area, 1),
        "area_mi2": round(area / rm.KM_PER_MILE ** 2, 1),
        "cell_m": round(float((peoples.get("frame") or {}).get("cell_km") or 0) * 1000.0, 1),
        "places": {k: int(v) for k, v in (measured.get("places_by_class") or {}).items()},
        "divisions": {"count": len(peoples.get("divisions") or []), "term": peoples.get("term")},
        "realm": ({"name": ruler.get("name"), "kind": ruler.get("kind"),
                   "crowned": bool(ruler.get("crowned"))} if ruler else None),
        "realms": realms[:4],
        "capital": capital.get("name") if capital else None,
        "rivers": measured.get("rivers"), "lakes": measured.get("lakes"),
        "climate": climate or None,
        # Create's None/wild: no realm, no towns, at most scattered hamlets.
        "wild": bool(peoples.get("wild")),
    }


@on_world_sheet(0)
def save_card(world_dir: str, rid: Optional[str] = None, level: Optional[str] = None, *,
              picture: bool = True) -> Optional[Dict[str, Any]]:
    """Write a region world's card for its home region: its facts and, with
    ``picture``, the region whole in natural colour (a disc clear past its
    Edge). ``None`` when ``rid`` is not the world's home region."""
    from .manifest import atomic_write_json, load_manifest
    from .windows_safe import replace_file
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    if not isinstance(record, Mapping) or not record.get("region"):
        return None
    home_rid, home_level = str(record["region"]), str(record.get("level") or "standard")
    if (rid is not None and str(rid) != home_rid) or (level is not None and str(level) != home_level):
        return None
    facts = region_facts(world_dir, home_rid, home_level)
    picture_path, facts_path = card_paths(world_dir, home_rid)
    if picture:
        from .region_views import picture_size, render_picture
        frame = rm.plan_level(world_dir, rm.read_spec(world_dir, home_rid),
                              home_level)["steps"][-1].frame
        body = render_picture(world_dir, home_rid, home_level,
                              *picture_size(frame.w, frame.h, CARD_SHORT_PX, CARD_LONG_PX),
                              view=CARD_VIEW)
        temporary = f"{picture_path}.tmp"
        with open(temporary, "wb") as handle:
            handle.write(body)
        replace_file(temporary, picture_path)
    atomic_write_json(facts_path, facts)
    return facts


@on_world_sheet(1)
def library_summary(world_id: str, world_dir: str,
                    manifest: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """What the Library card says of a region world: its size and, once the
    region is built, its picture and what it holds (``facts``,
    :func:`region_facts`). ``None`` for a world that is not one.

    ``status`` is ``ready``, ``rebuild_needed`` (its region was chosen but
    its tiles or peoples are missing or were built from the world as it was
    before: a backup brought in, an update, a restored revision, the cache
    limit) or ``choosing`` (no region yet). Opening a world whose region
    needs building builds it again (web/continent-maps.js ``openHome``).
    A region that needs building keeps the card it was last built with."""
    from .manifest import read_json
    record = (manifest or {}).get(MANIFEST_KEY)
    if not isinstance(record, Mapping) or not isinstance(record.get("size"), Mapping):
        return None
    out = {"sheet_km": [record["size"].get("width_km"), record["size"].get("height_km")],
           "size": size_label(record["size"]), "level": record.get("level"),
           "region": record.get("region"), "built": False, "status": "choosing"}
    if isinstance(record.get("disc"), Mapping):
        # A disc world: the viewer draws it as a disc, never its hidden globe.
        from .disc_worlds import size_label as disc_label
        out["size"] = disc_label(record["disc"])
        out["shape"] = "disc"
        out["disc"] = dict(record["disc"])
        # Its card is framed a little past the rim (the title screen's
        # first paint relies on that); the Library enlarges it by this
        # share's inverse so the disc, not its frame, fills the card.
        from .title_picture import rim_share
        out["picture_rim_share"] = round(rim_share(record["disc"]), 4)
    rid, level = record.get("region"), record.get("level")
    if rid and level in rm.DETAIL_LEVELS:
        out["status"] = home_state(world_dir, str(rid), str(level))
        try:
            picture_path, facts_path = card_paths(world_dir, str(rid))
        except KeyError:
            return out
        facts = read_json(facts_path, None)
        current = (isinstance(facts, Mapping) and facts.get("region") == rid
                   and facts.get("level") == level and facts.get("schema_version") == CARD_SCHEMA)
        if out["status"] == "ready":
            out["built"] = True
            if not current or not os.path.isfile(picture_path):
                # A region settled before its card was kept: kept now, once.
                try:
                    facts = save_card(world_dir)
                    current = facts is not None
                except Exception:  # noqa: BLE001 - the card is a convenience
                    current = False
        if current:
            out["facts"] = dict(facts)
            # The star and orbit its planet was built with, said beside the
            # region (web/shared-helpers.js regionFacts).
            if isinstance(record.get("orbit"), Mapping) and record["orbit"]:
                out["facts"]["orbit"] = dict(record["orbit"])
        if out["built"] or os.path.isfile(picture_path):
            out["picture"] = f"/api/worlds/{world_id}/region-world/picture"
    return out


@on_world_sheet(0)
def home_state(world_dir: str, rid: str, level: str) -> str:
    """``ready`` when the region's level is built from the world as it is,
    with every tile on disk and its peoples settled on them; else
    ``rebuild_needed``. Reads the build record, not the plan: cheap enough
    for every Library card."""
    from . import region_peoples as rp
    from .manifest import read_json
    from .region_generation import build_path, missing_files, record_current
    try:
        built = read_json(build_path(world_dir, rid, level), None)
        if (not isinstance(built, Mapping) or built.get("status") != "generated"
                or not record_current(world_dir, built) or missing_files(world_dir, built)
                or rp.status(world_dir, rid, level) != "fresh"):
            return "rebuild_needed"
    except (KeyError, rm.RegionError):
        return "rebuild_needed"
    return "ready"


@on_world_sheet(0)
def rebuild_home(world_dir: str, *, log=None, progress=None, stop=None) -> Optional[Dict[str, Any]]:
    """Build a region world's region again on the world as it is now (after
    Update to this version): framed again from its saved extent, its tiles
    built (those still matching kept) and its peoples settled. Every edit of
    the world reaches it through the world, which the rebuild replayed;
    region maps keep no edits of their own. ``None`` for a world that is
    not a region world; otherwise what was done, or why not (a level that
    no longer fits this machine is left for the author to build)."""
    from . import region_generation as rg
    from . import region_peoples as rp
    from .manifest import load_manifest
    log = log or (lambda _line: None)
    progress = progress or (lambda _fraction, _label: None)
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    if not isinstance(record, Mapping) or not record.get("region"):
        return None
    rid, level = str(record["region"]), str(record.get("level") or "standard")
    spec = rm.read_spec(world_dir, rid)
    made = rm.create_region(world_dir, spec["extent"], spec.get("name"))
    estimate = made["levels"][level]["estimate"]
    if not estimate["fits"]:
        log(f"[region] {rid} at {level} no longer fits this machine; build it from the World map")
        return {"region": rid, "level": level, "status": "refused"}
    # A two-sided disc's back is built again with its front
    # (world/disc_faces.py), each taking half the bar.
    regions = [rid]
    if record.get("back_region"):
        back = str(record["back_region"])
        back_spec = rm.read_spec(world_dir, back)
        rm.create_region(world_dir, back_spec["extent"], back_spec.get("name"))
        regions.append(back)
    part = 1.0 / len(regions)
    built = None
    for k, one in enumerate(regions):
        lo = k * part
        done = rg.generate(world_dir, one, level, log=log, stop=stop,
                           progress=lambda f, label, lo=lo: progress(lo + part * f * rg.TILES_SHARE,
                                                                     label))
        rp.build(world_dir, one, level, log=log, progress=lambda f, label, lo=lo:
                 progress(lo + part * (rg.TILES_SHARE + (1.0 - rg.TILES_SHARE) * f), label))
        built = built or done
    return {"region": rid, "level": level, "status": built["status"],
            "measured": built.get("measured")}


@on_world_sheet(0)
def home(world_dir: str) -> Dict[str, Any]:
    """The region a region world opens on."""
    from .manifest import load_manifest
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    if not isinstance(record, Mapping) or not record.get("region"):
        raise FileNotFoundError("This world's region has not been chosen yet")
    return dict(record)


# ---------------------------------------------------------------------------
# The Compendium of a region world
# ---------------------------------------------------------------------------

#: Lore lists whose generated rows each name realms, peoples and places: a
#: region world keeps only the rows whose names are all in its region.
SCOPED_LORE_LISTS = ("realms", "cultures", "author_questions", "story_hooks",
                     "places_of_power", "interpretation_alternatives")


def _host_realm_id(ref: Any) -> Optional[str]:
    """The lore id (``realm_<n>``) of a region record's host-realm reference
    (``C<n>``); None for the region's own crown or no realm."""
    if not isinstance(ref, Mapping):
        return None
    key = str(ref.get("id") or "")
    return f"realm_{key[1:]}" if key[:1] == "C" and key[1:].isdigit() else None


def _home_peoples(world_dir: str) -> Optional[Tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """A built region world's home record and its settled peoples (both
    faces' on a two-sided disc), or None."""
    from . import region_peoples as rp
    from .manifest import load_manifest, read_json
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    if not isinstance(record, Mapping) or not record.get("region") or not record.get("level"):
        return None
    try:
        peoples = read_json(rp.peoples_path(world_dir, str(record["region"]),
                                            str(record["level"])), None)
    except (KeyError, ValueError, OSError):
        return None
    if not isinstance(peoples, Mapping):
        return None
    if record.get("back_region"):
        # A two-sided disc is settled on both its faces.
        back = read_json(rp.peoples_path(world_dir, str(record["back_region"]), str(record["level"])), None)
        if isinstance(back, Mapping):
            peoples = {**peoples, **{key: [*(peoples.get(key) or []), *(back.get(key) or [])]
                                     for key in ("places", "divisions", "realms")}}
    return record, peoples


#: Region place classes as the campaign's living world ranks towns.
_TOWN_TIERS = {"capital": "Capital", "city": "Regional centre", "town": "Town", "village": "Village"}


def home_peoples_file(world_dir: str) -> Tuple[str, ...]:
    """The settled peoples file of a built region world, from the world's
    folder, for a reader's stamp; empty for any other world."""
    from . import region_peoples as rp
    from .manifest import load_manifest
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    if not isinstance(record, Mapping) or not record.get("region") or not record.get("level"):
        return ()
    try:
        return (os.path.relpath(rp.peoples_path(world_dir, str(record["region"]), str(record["level"])), world_dir),)
    except (KeyError, ValueError):
        return ()


def home_towns(world_dir: str) -> Optional[List[Dict[str, Any]]]:
    """A built region world's own towns, for a campaign played in it
    (world/living_world.py, world/campaign_starters.py): the same rows a
    planet's towns make, ``link_id`` naming each one's page. Villages stand in
    where the region has few towns. None for any other world, and for a disc,
    whose map measures distance its own way."""
    from .disc_worlds import disc_of
    found = _home_peoples(world_dir)
    if found is None or disc_of(world_dir) is not None:
        return None
    rows = [row for row in found[1].get("places") or [] if isinstance(row, Mapping)
            and row.get("class") in _TOWN_TIERS and row.get("lat") is not None]
    towns = [row for row in rows if row["class"] != "village"]
    if len(towns) < 6:
        towns = rows
    out = []
    for row in towns:
        realm = row.get("realm") if isinstance(row.get("realm"), Mapping) else {}
        out.append({"id": str(row["id"]), "name": str(row["name"]), "tier": _TOWN_TIERS[row["class"]],
                    "realm": str(realm.get("name") or ""),
                    "realm_id": _host_realm_id(realm) or str(realm.get("id") or ""),
                    "port": bool(row.get("port")), "lat": float(row["lat"]), "lon": float(row["lon"]),
                    "population": int(row.get("population") or 0),
                    "link_kind": "place", "link_id": f"regionplaces:{row['id']}"})
    order = ("Capital", "Regional centre", "Town", "Village")
    out.sort(key=lambda row: (order.index(row["tier"]), -row["population"], row["id"]))
    return out or None


def present_host_realms(world_dir: str) -> Optional[set]:
    """The host realms (``C<n>``) a built region world's places and divisions
    belong to, or None when the world is not one."""
    found = _home_peoples(world_dir)
    if found is None:
        return None
    peoples = found[1]
    refs = [*(peoples.get("realms") or []),
            *((p.get("realm") if isinstance(p, Mapping) else None) for p in peoples.get("places") or []),
            *((d.get("realm") if isinstance(d, Mapping) else None) for d in peoples.get("divisions") or [])]
    return {f"C{rid.split('_', 1)[1]}" for rid in map(_host_realm_id, refs) if rid}


def globe_radius_km(world_dir: str) -> float:
    """The radius of the globe a world is, or a region or a disc lies on."""
    from .manifest import read_json
    try:
        radius = float((read_json(os.path.join(world_dir, "world_config.json"), {}) or {})["radius_km"])
    except (KeyError, TypeError, ValueError, OSError):
        return EARTH_RADIUS_KM
    return radius if math.isfinite(radius) and radius > 0 else EARTH_RADIUS_KM


def surface_km(world_dir: str):
    """How far apart two points of a world are, in km (``km(lat0, lon0, lat1,
    lon1)``): over its own globe, or straight across a flat world's sheet or
    a disc's plane."""
    from .disc_worlds import disc_of, plane_km
    from .flat_closer import sheet_for
    from .measurements import spherical_distance_km
    sheet, disc = sheet_for(world_dir), disc_of(world_dir)
    if sheet is not None:
        return sheet.km
    if disc is not None:
        def across(lat0: float, lon0: float, lat1: float, lon1: float) -> float:
            x, y = plane_km(disc, [lat0, lat1], [lon0, lon1])
            return math.hypot(float(x[1] - x[0]), float(y[1] - y[0]))
        return across
    radius = globe_radius_km(world_dir)
    return lambda lat0, lon0, lat1, lon1: spherical_distance_km((lat0, lon0), (lat1, lon1), radius)


def window_test(world_dir: str, margin: float = 0.0):
    """A built region world's test of whether a point lies in its region's
    window (``inside(lat, lon) -> bool``), or on a disc inside its rim (on
    either face); None for any other world. ``margin`` is the share of each
    side of a window left out along its edges."""
    found = _home_peoples(world_dir)
    if found is None:
        return None
    record = found[0]
    centre, size = record.get("centre") or [], record.get("size") or {}
    if len(centre) != 2 or not size.get("width_km") or not size.get("height_km"):
        return None
    lat0, lon0 = float(centre[0]), float(centre[1])
    half_w, half_h = (float(size[side]) * (0.5 - margin) for side in ("width_km", "height_km"))
    radius = globe_radius_km(world_dir)
    disc = record.get("disc")
    if isinstance(disc, Mapping):
        from .disc_worlds import outside, plane_km

        def within_rim(lat: Any, lon: Any) -> bool:
            try:
                return not bool(outside(*plane_km(disc, float(lat), float(lon)), disc))
            except (TypeError, ValueError):
                return False
        return within_rim
    from .flat_closer import sheet_for
    sheet = sheet_for(world_dir)

    def on_sheet(lat: Any, lon: Any) -> bool:
        try:
            east, north = sheet.offsets(lat0, lon0, float(lat), float(lon))
        except (TypeError, ValueError):
            return False
        return bool(abs(east) <= half_w and abs(north) <= half_h)
    if sheet is not None:
        return on_sheet

    def inside(lat: Any, lon: Any) -> bool:
        try:
            x, y = forward_laea(lat0, lon0, float(lat), float(lon), radius)
        except (TypeError, ValueError):
            return False
        return bool(abs(float(x)) <= half_w and abs(float(y)) <= half_h)
    return inside


def scoped_lore(world_dir: str, lore: Mapping[str, Any]) -> Dict[str, Any]:
    """A built region world's lore as its Compendium shows it: the host
    planet's generated realms, peoples, questions, story hooks and places of
    power only where everything they name is present in the region.

    The host is hidden behind the region, but its whole ``world_lore.json``
    was the Compendium's: the overview asked who shares the water round a
    capital a thousand kilometres away, and about the border of two realms
    neither of which reaches the region (QA116S turn 3). Present are the
    region's own names (its places, divisions and crowned realm), the host
    realms its places and divisions belong to and their peoples (wherever
    their hearths), the host's
    places of power inside the region's window, and any host name the
    region's own place lore names. Rows the author wrote are kept as they
    are; a world that is not a built region world is returned unchanged."""
    found = _home_peoples(world_dir)
    if found is None:
        return dict(lore)
    record, peoples = found
    rows = lambda key: [row for row in lore.get(key) or [] if isinstance(row, Mapping)]
    realms, cultures, powers = rows("realms"), rows("cultures"), rows("places_of_power")
    places = [p for p in peoples.get("places") or [] if isinstance(p, Mapping)]
    divisions = [d for d in peoples.get("divisions") or [] if isinstance(d, Mapping)]
    present_ids = {f"realm_{key[1:]}" for key in present_host_realms(world_dir) or ()}
    present = {str(v) for v in (
        peoples.get("name"), *(p.get("name") for p in places),
        *(d.get("name") for d in divisions), *(d.get("seat_name") for d in divisions),
        *(r.get("name") for r in peoples.get("realms") or [] if isinstance(r, Mapping)))
        if v}
    for realm in realms:
        if realm.get("id") in present_ids:
            present.update(str(v) for v in (realm.get("name"), realm.get("culture_name")) if v)
    inside = window_test(world_dir)
    if inside is not None:
        present.update(str(power["name"]) for power in powers
                       if power.get("name") and power.get("lat") is not None
                       and power.get("lon") is not None and inside(power["lat"], power["lon"]))
    host_ids = {str(r.get("id")) for r in realms if r.get("id")}
    host = {str(v) for v in (
        *(r.get(k) for r in realms for k in ("name", "capital", "culture_name")),
        *(c.get(k) for c in cultures for k in ("name", "primary_hearth")),
        *(p.get("name") for p in powers),
        *((lore.get("names") or {}).get("cities") or {}).values()) if v} - present
    # Host context the region's own lore names explicitly is present too.
    told = " ".join(str(p.get("lore") or "") for p in places)
    present |= {name for name in host if name in told}
    host -= present

    def holds(*names: Any) -> bool:
        for name in names:
            name = str(name or "").replace("[[", "").replace("]]", "").strip()
            if name and (name in host or (name in host_ids and name not in present_ids)):
                return False
        return True

    def authored(row: Mapping[str, Any]) -> bool:
        return row.get("canon_status") not in (None, "generated_suggestion", "author_question")

    keep = {
        "realms": lambda r: r.get("id") in present_ids,
        # A people of a realm present is present, wherever its hearth.
        "cultures": lambda c: str(c.get("name") or "") in present,
        "author_questions": lambda q: holds(q.get("realm_id"), q.get("realm_name"),
                                            *(q.get("related_entities") or [])),
        "story_hooks": lambda h: holds(h.get("key_location"), h.get("factions_involved"),
                                       *(step.get("label") for step in h.get("causal_chain") or []
                                         if isinstance(step, Mapping))),
        "places_of_power": lambda p: str(p.get("name") or "") in present,
        "interpretation_alternatives": lambda i: holds(i.get("subject")),
    }
    shown = dict(lore)
    for key in SCOPED_LORE_LISTS:
        if isinstance(lore.get(key), list):
            shown[key] = [row for row in lore[key]
                          if not isinstance(row, Mapping) or authored(row) or keep[key](row)]
    # A crowned region is a realm of its own the host never knew: none of the
    # host's questions or hooks hold there, so the overview was empty
    # (QA116S turn 5). It asks its own, from its own crown, lords and places.
    crown = next((r for r in peoples.get("realms") or []
                  if isinstance(r, Mapping) and r.get("crowned")), None)
    if crown is not None:
        own_questions, own_hooks = crown_story(crown, places, divisions, peoples.get("measured") or {})
        generated = lambda rows: [r for r in rows if isinstance(r, Mapping) and not authored(r)]
        if not generated(shown.get("author_questions") or []):
            shown["author_questions"] = [*(shown.get("author_questions") or []), *own_questions]
        if not generated(shown.get("story_hooks") or []):
            shown["story_hooks"] = [*(shown.get("story_hooks") or []), *own_hooks]
    return shown


def crown_story(crown: Mapping[str, Any], places: Sequence[Mapping[str, Any]],
                divisions: Sequence[Mapping[str, Any]], measured: Mapping[str, Any]
                ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """A crowned region's author questions and story hooks, written as the
    planet's are (world/lore.py): measured facts as evidence, the social
    answer left to the author, a map focus and a note target on each."""
    realm_name = str(crown.get("name") or "the realm")
    ruler = crown.get("ruler") if isinstance(crown.get("ruler"), Mapping) else {}
    ruler_title = str(ruler.get("title") or "ruler")
    by_id = {str(p.get("id")): p for p in places}
    capital = by_id.get(str(crown.get("capital"))) or next(
        (p for p in places if p.get("class") == "capital"), None)
    if capital is None:
        return [], []
    capital_name = str(capital.get("name"))
    target = {"kind": "realm", "id": "crown", "name": realm_name}

    def focus(place: Mapping[str, Any], kind: str) -> Dict[str, Any]:
        return {"name": str(place.get("name")), "kind": kind,
                **({"lat": round(float(place["lat"]), 4), "lon": round(float(place["lon"]), 4)}
                   if place.get("lat") is not None and place.get("lon") is not None else {})}

    questions: List[Dict[str, Any]] = []

    def ask(suffix: str, question: str, why: str, dimensions: List[str],
            evidence: List[Dict[str, str]], where: Dict[str, Any], related: List[str]) -> None:
        qid = f"decision_crown_{suffix}"
        questions.append({
            "id": qid, "realm_id": "crown", "realm_name": realm_name, "question": question,
            "why_now": why, "dimensions": dimensions, "measured_evidence": evidence,
            "field_status": {"measured_evidence": "measured"}, "map_focus": where,
            "override_target": {**target, "note_slug": qid},
            "related_entities": list(dict.fromkeys([realm_name, *[r for r in related if r]])),
            "canon_status": "author_question"})

    rain = round(float(capital.get("precip_mm") or 0))
    ask("water", f"Who decides how water is shared around {capital_name}, and what remains outside that authority?",
        f"The region's climate at {capital_name} records about {rain:,} mm of rain each year"
        + (", and it is a harbour" if capital.get("port") else "") + ". The social rule is not authored.",
        ["climate", "water"],
        [{"label": "Annual rainfall", "value": f"{rain:,} mm/year", "source": "region.places.precip_mm"},
         {"label": "People", "value": f"{int(capital.get('population') or 0):,}",
          "source": "region.places.population"}],
        focus(capital, "capital"), [capital_name])
    lords = sorted((d for d in divisions if isinstance(d.get("lord"), Mapping)
                    and d.get("seat_name") and d.get("seat") != capital.get("id")),
                   key=lambda d: -float(d.get("area_km2") or 0))
    if lords:
        held = lords[0]
        lord = held["lord"]
        lord_name = " ".join(str(v) for v in (lord.get("title"), lord.get("name")) if v)
        seat = by_id.get(str(held.get("seat"))) or {"name": held["seat_name"]}
        ask("obligation", f"What does {lord_name} of {held['name']} owe the {ruler_title} in {capital_name}, "
            "and what would make that debt go unpaid?",
            f"{held['name']} holds about {round(float(held.get('area_km2') or 0)):,} km² round {held['seat_name']}, "
            f"the largest lordship outside {capital_name}'s own. The obligation is not authored.",
            ["politics", "land"],
            [{"label": "Area", "value": f"{round(float(held.get('area_km2') or 0)):,} km²",
              "source": "region.divisions.area_km2"},
             {"label": "Seat", "value": str(held["seat_name"]), "source": "region.divisions.seat_name"}],
            focus(seat, "seat"), [held["name"], str(held["seat_name"])])
    ports = sorted((p for p in places if p.get("port") and p is not capital and p.get("class") != "castle"),
                   key=lambda p: -int(p.get("population") or 0))
    if ports:
        port = ports[0]
        ask("harbour", f"Who profits when ships put in at {port['name']}, and who in {capital_name} wants that changed?",
            f"{port['name']} is a harbour of about {int(port.get('population') or 0):,} people; "
            f"the region has {int(measured.get('harbours') or len(ports))} harbours. Who holds its quays is not authored.",
            ["trade", "sea"],
            [{"label": "People", "value": f"{int(port.get('population') or 0):,}", "source": "region.places.population"},
             {"label": "Harbours", "value": str(int(measured.get("harbours") or len(ports))),
              "source": "region.measured.harbours"}],
            focus(port, "harbour"), [str(port["name"])])
    crossings = measured.get("crossings") or {}
    passages = sum(int(crossings.get(k) or 0) for k in ("bridge", "ford", "ferry"))
    if passages:
        ask("crossings", f"Who keeps the bridges, fords and ferries on the roads to {capital_name}, "
            "and what do they take for passage?",
            f"The region's roads cross water {passages:,} times: {int(crossings.get('bridge') or 0):,} bridges, "
            f"{int(crossings.get('ford') or 0):,} fords and {int(crossings.get('ferry') or 0):,} ferries. "
            "Who levies them is not authored.",
            ["roads", "trade"],
            [{"label": kind.title() + "s", "value": str(int(crossings.get(kind) or 0)),
              "source": f"region.measured.crossings.{kind}"} for kind in ("bridge", "ford", "ferry")],
            focus(capital, "capital"), [capital_name])
    castles = [p for p in places if p.get("class") == "castle" and p.get("castellan")]
    if castles:
        castle = castles[0]
        ask("castle", f"For whom does {castle['castellan']} hold {castle['name']}, and against whom?",
            f"{castle['name']} is one of {len(castles)} castles with a castellan in {realm_name}. "
            "Its allegiance is not authored.",
            ["politics", "defence"],
            [{"label": "Castles", "value": str(len(castles)), "source": "region.places.class"}],
            focus(castle, "castle"), [str(castle["name"])])

    def chain(label: str, detail: str, source: str) -> Dict[str, str]:
        return {"label": label, "detail": detail, "source": source}

    def hook(title: str, category: str, synopsis: str, factions: Optional[str], location: str,
             steps: List[Dict[str, str]], question: str) -> Dict[str, Any]:
        return {"title": title, "category": category, "synopsis": synopsis,
                "factions_involved": factions, "key_location": location, "causal_chain": steps,
                "author_question": question, "canon_status": "generated_suggestion"}

    hooks = [hook(
        f"The claim on {capital_name}", "Hearth and authority",
        f"[[{capital_name}]] is the seat of [[{realm_name}]], a town of about "
        f"{int(capital.get('population') or 0):,} people with about {rain:,} mm of rain a year. "
        f"Its {ruler_title} rules from it; what holds that rule in place is not set down.",
        None, capital_name,
        [chain(capital_name, f"about {int(capital.get('population') or 0):,} people", "region.places.population"),
         chain(realm_name, f"ruled from {capital_name}", "region.realms.capital")],
        f"Who would take {capital_name} if the {ruler_title} fell, and what would they promise to keep it?")]
    if lords:
        held = lords[0]
        lord = held["lord"]
        lord_name = " ".join(str(v) for v in (lord.get("title"), lord.get("name")) if v)
        hooks.append(hook(
            f"The lord of {held['seat_name']}", "Lord and crown",
            f"[[{held['name']}]] is held by {lord_name} from [[{held['seat_name']}]], "
            f"about {round(float(held.get('area_km2') or 0)):,} km² of [[{realm_name}]]. "
            f"What it owes [[{capital_name}]] is not set down.",
            held["name"], str(held["seat_name"]),
            [chain(str(held["seat_name"]), "seat of the largest lordship", "region.divisions.seat_name"),
             chain(str(held["name"]), f"about {round(float(held.get('area_km2') or 0)):,} km²", "region.divisions.area_km2"),
             chain(realm_name, f"ruled from {capital_name}", "region.realms.capital")],
            f"What would {lord_name} ask of the {ruler_title} in return for loyalty?"))
    if ports:
        port = ports[0]
        hooks.append(hook(
            f"Ships at {port['name']}", "Trade and harbour",
            f"[[{port['name']}]] is the busiest harbour of [[{realm_name}]] outside [[{capital_name}]], "
            f"a town of about {int(port.get('population') or 0):,} people. Who holds its quays is not set down.",
            None, str(port["name"]),
            [chain(str(port["name"]), "harbour", "region.places.port"),
             chain(realm_name, f"ruled from {capital_name}", "region.realms.capital")],
            f"What cargo comes into {port['name']} that {capital_name} would rather never arrived?"))
    return questions, hooks


# ---------------------------------------------------------------------------
# How long a region world took to build
# ---------------------------------------------------------------------------

#: The tiers a region world's hidden host planet is built at (host_tier).
HOST_TIERS = ("sketch", "quick")


def record_home_build(world_dir: str, rid: str, level: str, seconds: float) -> bool:
    """Count a region world's home region build in its Library figures.

    Only the host planet's build was recorded, so a region world's card said
    "Built in 48s" of a build that took minutes more (QA116S turn 4). The
    first build of the home region joins the planet's row (one figure, the
    whole build, at the region's level); a later one is a rebuild of its own.
    A region that is not the world's home is not the world's build."""
    from .build_history import record_world, world_builds
    from .manifest import load_manifest, update_manifest, utc_timestamp
    manifest = load_manifest(world_dir) or {}
    record = manifest.get(MANIFEST_KEY)
    if not isinstance(record, Mapping) or record.get("region") != rid or seconds <= 0:
        return False
    rows = world_builds(manifest)
    if len(rows) == 1 and rows[0]["kind"] == "new" and rows[0]["tier"] in HOST_TIERS:
        whole = {**rows[0], "seconds": round(rows[0]["seconds"] + float(seconds), 1),
                 "tier": str(level), "finished_at": utc_timestamp()}
        update_manifest(world_dir, {"builds": [whole]})
        return True
    return record_world(world_dir, seconds, kind="whole_rebuild", tier=str(level))

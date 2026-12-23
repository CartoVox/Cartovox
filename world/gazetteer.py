"""The writer's gazetteer: every named thing in a saved world, and a dossier for each.

A generated world already knows a great deal about any city, realm, range,
river, desert, lake, sea, natural region, biome, culture, tongue or place of
power: its climate season by season, the river at its door, the soil and the
crops, the ore under it, the tide on its shore, the meaning and sound of its
name, the people who hold it, the roads out of it, and the questions the lore
left open. That knowledge is scattered across ``world_summary.json``,
``world_lore.json``, ``physiography.json``, ``city_plans.json``, the saved
fields and the Compendium vault. This module gathers it into one place so a writer
can open any name beside the manuscript and read the world's answer.

Everything here is read-only. Facts carry a status so the reader can tell a
simulation measurement from a derived estimate, a lore suggestion, or a
writing prompt that merely follows from the measurements.
"""

from __future__ import annotations


import copy
import math
import os
import re
import threading
from collections import OrderedDict
from contextlib import contextmanager
from functools import cached_property, lru_cache
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from .freshness import input_stamp, stat_stamp
from .manifest import read_json, read_shared_json
from .lore_status import field_status, lore_value
from .measurements import LAND_BASIS
from .political_presentation import NO_REALMS_YET
from .government_reading import reading_rows as government_reading_rows
from . import author_seasons
from .ui_text import Figure, Joined, Text, disc_hub_text, sheet_middle_text

SCHEMA_VERSION = 1

MEASURED = "measured"
DERIVED = "derived"
MODELLED = "modelled"
SUGGESTION = "suggestion"
AUTHORED = "authored"
PROMPT = "prompt"

# What a badge's tooltip says. The badge words themselves are the app's
# shared provenance vocabulary (web/shared-helpers.js PROVENANCE: Measured,
# Suggested, Your canon); each explanation starts with its word. They are
# catalogue messages the panel says itself (web/gazetteer.js badgeHtml).
STATUS_LABELS = {
    MEASURED: "Measured by the simulation",
    DERIVED: "Measured: derived from measured fields",
    MODELLED: "Modelled potential under stated assumptions; not measured production or actual trade",
    SUGGESTION: "Suggested by CartoVox; yours to accept or change",
    AUTHORED: "Your canon: written or accepted by you",
    PROMPT: "Writing prompt that follows from the measurements",
}

# kind, singular label, group shown as a filter chip
KINDS: Tuple[Tuple[str, str, str], ...] = (
    ("world", "World", "world"),
    ("extremes", "Highest or deepest point", "world"),
    ("cities", "Settlement", "places"),
    ("realms", "Realm", "peoples"),
    # A realm's provinces and, in a world divided deeper, their counties,
    # baronies and so on (world/provinces.py, world/divisions.py).
    ("divisions", "Division", "lands"),
    ("cultures", "Culture", "peoples"),
    # A faith the lore records: an imported map's religions
    # (world/imported_structure.py) and the faith questions a generated world
    # asks of its realms (world/lore.py), each on its own page.
    ("religions", "Faith", "peoples"),
    ("tongues", "Tongue", "peoples"),
    ("continents", "Continent", "lands"),
    ("lands", "Natural region", "lands"),
    ("ranges", "Mountain range", "lands"),
    ("deserts", "Desert", "lands"),
    ("biomes", "Biome", "lands"),
    ("species", "Species", "lands"),
    ("rivers", "River", "waters"),
    ("lakes", "Lake", "waters"),
    ("oceans", "Ocean", "waters"),
    ("waters", "Sea or bay", "waters"),
    ("powers", "Place of power", "places"),
    # Manmade stone ground an author built with the Sculptor's Built island
    # tool (world/built_islands.py), named by them or in the local tongue.
    ("built", "Built island", "places"),
    # Volcanoes, caves and coastal landforms read out of the saved fields
    # (world/geosites.py): named, but not entries of the name registry.
    ("volcanoes", "Volcano", "lands"),
    ("caves", "Cave", "lands"),
    ("coasts", "Coastal landform", "waters"),
    ("springs", "Hot spring", "lands"),
    ("vents", "Sea-floor vent", "waters"),
    ("landmarks", "Peak, waterfall, oasis or depression", "lands"),
    # Moraines, drumlins, eskers and cirques the ice age left
    # (world/geosite_landforms.py).
    ("glacial", "Ice-carved landform", "lands"),
    # The caverns, underground seas and rivers and the mine shafts of the
    # layer under the world (world/underworld.py).
    ("underworld", "Underworld place", "lands"),
    # A wall the author drew with the Wall tool (world/walls.py).
    ("walls", "Wall", "places"),
    # Canals, dams and reservoirs built by the author (world/canals.py, world/dams.py).
    ("waterworks", "Waterworks", "waters"),
    # A region world's own towns, villages, hamlets and castles, and its
    # baronies, shires or provinces (world/region_peoples.py).
    ("regionplaces", "Town, village or castle", "places"),
    ("regiondivisions", "Barony, shire or province", "lands"),
    # The quarters, landmarks, gates and bridges an author's city names
    # (world/city_world.py), under the settlement they stand in.
    ("cityplaces", "Quarter, landmark, gate or bridge", "places"),
    ("characters", "Character", "peoples"),
    # The night sky's constellations, the author's where they drew them
    # (world/sky_lore.py), and the sky's own page beside them.
    ("sky", "Constellation", "world"),
)
KIND_LABELS = {kind: label for kind, label, _group in KINDS}
#: A "powers" entry the author placed as an ordinary place (a story pin they
#: did not call a place of magic): an observatory, not a place of power.
LANDMARK_LABEL = "Landmark"
#: A generated faith the author has not yet answered.
FAITH_QUESTION_LABEL = "Faith question"
# Search order when scores tie: the things a writer names most often first.
KIND_RANK = {
    "characters": 0, "cities": 0, "world": 1, "extremes": 1, "realms": 1, "continents": 2, "ranges": 2, "rivers": 2,
    "powers": 2, "built": 2, "divisions": 3, "cultures": 3, "religions": 3, "tongues": 3, "deserts": 3, "lakes": 3, "oceans": 3,
    "waters": 3, "biomes": 4, "lands": 5, "volcanoes": 3, "coasts": 3, "caves": 4,
    "springs": 4, "vents": 4, "glacial": 4, "walls": 3, "waterworks": 3, "regionplaces": 1, "regiondivisions": 2,
    "cityplaces": 3, "sky": 3, "underworld": 4,
}
KIND_GROUPS = {kind: group for kind, _label, group in KINDS}
GROUP_LABELS = {
    "world": "World", "places": "Places", "peoples": "Peoples",
    "lands": "Lands", "waters": "Waters",
}

SEASONS = ("midwinter", "spring", "midsummer", "autumn")
SEASON_LABELS = {
    "midwinter": "Midwinter", "spring": "Spring",
    "midsummer": "Midsummer", "autumn": "Autumn",
}
# The saved seasons follow the northern calendar; south of the equator the
# same field is the other half of the year.
SOUTHERN_LABELS = {
    "midwinter": Text("high summer"), "spring": Text("autumn"),
    "midsummer": Text("deep winter"), "autumn": Text("spring"),
}
#: The saved seasons as the people north of the equator name them.
NORTHERN_LABELS = {
    "midwinter": Text("midwinter"), "spring": Text("spring"),
    "midsummer": Text("midsummer"), "autumn": Text("autumn"),
}


def _local_season(season: str, lat: Any, config: Optional[Mapping[str, Any]] = None) -> str:
    """A saved (northern-calendar) season as the people at ``lat`` name it: by
    its light in a world whose author keeps one warmth all year."""
    la = _num(lat)
    if config is not None and author_seasons.by_light(config) and season in author_seasons.QUARTERS:
        quarter = author_seasons.QUARTERS[season]
        if la is not None and la < 0:
            quarter = {"spring": "autumn", "summer": "winter", "autumn": "spring", "winter": "summer"}[quarter]
        return author_seasons.LIGHT_SEASONS[quarter]
    if la is not None and la < 0:
        return SOUTHERN_LABELS.get(season, season)
    return NORTHERN_LABELS.get(season) or SEASON_LABELS.get(season, season).lower()


#: Biomes that are open country whatever their canopy score: their trees are
#: groves and gallery woods, never a closed canopy.
_OPEN_COUNTRY = {
    "Tropical savanna": "savanna", "Temperate grassland": "grassland",
    "Tall-grass prairie": "prairie", "Short-grass prairie": "prairie",
    "Flooded grassland": "floodplain", "Montane grassland": "upland grassland",
    "Cold steppe": "steppe", "Semi-arid scrub": "scrub", "Tundra": "tundra",
}
_OPEN_COUNTRY_WORDS = {word: Text(word) for word in _OPEN_COUNTRY.values()}

SEASON_DECLINATION = {
    "midwinter": -1.0, "spring": 0.0, "midsummer": 1.0, "autumn": 0.0,
}

TRAVEL_MODES = (
    ("foot", Text("on foot"), 27.0),
    ("horse", Text("on horseback"), 46.0),
    ("caravan", Text("by caravan"), 24.0),
    ("ship", Text("by ship"), 175.0),
)
OVERLAND_DETOUR = 1.25
MAX_NEIGHBOURS = 8
#: The farthest up its river a port is marked: its sea is the nearest within it.
PORT_INLAND_KM = 160.0
MAX_LIST = 12

COMPASS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
           "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")

# What a reader would notice first. Prompts, not canon: the writer decides
# what to keep. Keyed by the Terran biome names the summary uses.
#: What two biomes say instead in a world whose author keeps one warmth all
#: year (world/author_seasons.py).
LIGHT_SENSES = {
    ("Boreal forest", "touch"): Text("needle litter, frost in the bark"),
    ("Tall-grass prairie", "sight"): Text("grass to a rider's stirrup rolling to the horizon"),
}


def _biome_senses(biome: str, no_summer: bool, still_sun: bool = False) -> Dict[str, Text]:
    said = {key: Text(line) for key, line in (BIOME_SENSES.get(biome) or {}).items()}
    if still_sun and biome == "Temperate broadleaf forest":
        said["sight"] = Text("oak and beech, dappled light that never moves across the ground")
    if said and no_summer:
        said.update({key: line for (name, key), line in LIGHT_SENSES.items() if name == biome})
    return said


BIOME_SENSES: Dict[str, Dict[str, str]] = {
    "Open ocean": {"sight": "a horizon with nothing on it; swell in long ranks", "sound": "wind in rigging, water against the hull", "smell": "salt and tar", "touch": "spray, sun, cold nights on deck"},
    "Shelf sea": {"sight": "green water, sails on the horizon, gulls working the shallows", "sound": "gulls, breaking water on bars", "smell": "salt, weed at low tide", "touch": "damp wind, cool water"},
    "Warm reef shallows": {"sight": "water that shows the bottom; coral heads and white sand", "sound": "surf on the reef edge", "smell": "warm brine, drying weed", "touch": "warm shallows, sharp coral"},
    "Freshwater lake": {"sight": "flat water reflecting the sky, reeds at the margin", "sound": "wavelets, waterfowl, frogs at dusk", "smell": "wet reed, mud", "touch": "cold water, soft shoreline"},
    "Lake": {"sight": "still water reflecting the sky", "sound": "wavelets on the shore, birds over the water", "smell": "wet stone and mud", "touch": "cold water at the margin"},
    "Salt lake": {"sight": "pale still water ringed with white salt; few reeds", "sound": "wind over brine, thin bird calls", "smell": "brine and sulphurous mud", "touch": "water that stings cuts and dries to a crust on skin"},
    "Salt pan": {"sight": "white crust to the horizon, mirages by noon", "sound": "wind, nothing else", "smell": "brine and dust", "touch": "crust that cracks underfoot; glare"},
    "Ice cap": {"sight": "white to the horizon, blue in the crevasses", "sound": "wind, the groan of moving ice", "smell": "nothing; the cold takes scent", "touch": "cold that finds every gap in clothing"},
    "Polar desert": {"sight": "bare frozen ground, patterned stone, thin snow", "sound": "wind over gravel", "smell": "cold, clean air", "touch": "frozen ground that never softens"},
    "Tundra": {"sight": "low mats of moss and lichen, ponds in every hollow, no trees", "sound": "wind, waders, mosquitoes in the thaw", "smell": "peat and wet moss", "touch": "spongy ground over frozen soil"},
    "Alpine zone": {"sight": "rock and scree above the treeline, snow in the gullies", "sound": "wind, rockfall, meltwater", "smell": "thin cold air, wet stone", "touch": "thin air, sun that burns and shade that freezes"},
    "Boreal forest": {"sight": "dark conifers, bog openings, long shadows", "sound": "wind in needles, silence under snow", "smell": "resin, woodsmoke, cold damp", "touch": "needle litter, biting insects in summer"},
    "Cold steppe": {"sight": "short grass to the horizon, big sky, distant herds", "sound": "wind in grass, hooves", "smell": "dust, dung fires, dry grass", "touch": "wind with nothing to break it"},
    "Cold desert": {"sight": "gravel plains, salt-scarred basins, bare hills", "sound": "wind, grit against stone", "smell": "dust, dry sage-scent", "touch": "hot days, hard frosts"},
    "Temperate broadleaf forest": {"sight": "oak and beech, dappled light, leaf-fall in autumn", "sound": "birdsong, wind in leaves, rain on canopy", "smell": "leaf mould, wet bark", "touch": "soft leaf litter, cool shade"},
    "Temperate rainforest": {"sight": "moss on every trunk, ferns, mist in the canopy", "sound": "constant drip, streams everywhere", "smell": "wet moss, rot, cedar", "touch": "everything damp, spongy ground"},
    "Temperate grassland": {"sight": "tall grass, hedged fields where farmed, wide horizons", "sound": "wind in grass, larks, cattle", "smell": "hay, turned earth", "touch": "sun and open wind"},
    "Tall-grass prairie": {"sight": "grass to a rider's stirrup rolling to the horizon, flowers in summer", "sound": "wind moving through the grass in waves, meadowlarks, insects", "smell": "sweet grass, rain on deep soil, smoke after a burn", "touch": "grass that drags at the legs, soft dark earth, open wind"},
    "Short-grass prairie": {"sight": "short tawny turf under a huge sky, burrow mounds, grazing herds", "sound": "wind, whistles from the burrows, hooves", "smell": "dry grass, sage, dust", "touch": "firm dry ground, sun and wind with no shade"},
    "Flooded grassland": {"sight": "grass standing in sheets of shallow water, wading birds, tree islands", "sound": "frogs, wading birds, water moving through the grass", "smell": "wet grass and warm mud", "touch": "ankle-deep water in the wet season, cracked mud in the dry"},
    "Montane grassland": {"sight": "high meadows and tussock slopes above the forest, rock outcrops", "sound": "wind, whistling marmots, distant bells", "smell": "thin cold air, crushed herbs", "touch": "springy turf, sun that burns, sudden chill in cloud"},
    "Mediterranean woodland": {"sight": "olive-grey scrub, terraced hills, pale stone", "sound": "cicadas, goat bells", "smell": "thyme, resin, hot dust", "touch": "dry heat, cool stone in the shade"},
    "Subtropical desert": {"sight": "dunes or hammada, heat shimmer, deep shade under any wall", "sound": "silence, wind at night", "smell": "hot rock, dry dust", "touch": "burning sand by day, chill by dawn"},
    "Semi-arid scrub": {"sight": "thorn scrub, red earth, dry watercourses", "sound": "insects, wind, dogs", "smell": "dust and goat", "touch": "grit, thorns, thin shade"},
    "Tropical savanna": {"sight": "tall grass, scattered flat-topped trees, grass fires in the dry season", "sound": "insects, distant thunder before the rains", "smell": "dust, then rain on hot ground", "touch": "heat, red dust, sudden downpours"},
    "Monsoon forest": {"sight": "trees that drop leaves in the dry months, flooded fields in the wet", "sound": "monsoon rain on roofs, frogs", "smell": "wet earth, rot, blossom", "touch": "humid heat, warm rain"},
    "Tropical rainforest": {"sight": "green walls, canopy shutting out the sky, orchids and vines", "sound": "insects, frogs, rain, birds never seen", "smell": "rot and blossom, wet leaves", "touch": "heat and damp that never lifts"},
    "Marsh": {"sight": "reed beds, channels, standing water, birds in clouds", "sound": "frogs, bitterns, insects", "smell": "mud, stagnant water, reed smoke", "touch": "soft ground, biting insects, damp"},
    "Swamp forest": {"sight": "trees standing in dark water, buttressed trunks, hanging moss", "sound": "frogs, dripping, something moving in the water", "smell": "rot, tannin-brown water, blossom", "touch": "knee-deep water, roots underfoot, heavy damp heat"},
    "Bog and fen": {"sight": "open moss in red and green, cotton-grass, dark pools, a few stunted pines", "sound": "curlews, wind, the suck of each step", "smell": "peat and wet moss, peat smoke from the steadings", "touch": "ground that quakes and gives underfoot, cold water in every footprint"},
    "Salt marsh": {"sight": "grey-green sward cut by winding creeks, mud at low water", "sound": "the tide filling the creeks, redshanks, geese", "smell": "salt mud, sea lavender", "touch": "wet turf, sucking mud where the creeks run"},
    "Mangrove coast": {"sight": "roots in brown water, mudflats at low tide, crabs", "sound": "tidal water in roots, birds", "smell": "salt mud, rot", "touch": "sticky mud, humid air"},
}

BIOME_LIVING: Dict[str, str] = {
    "Tall-grass prairie": "grazing herds and grassland birds; cereal potential where soil and water allow",
    "Short-grass prairie": "drought-tolerant grasses, grazing herds and burrowing animals",
    "Flooded grassland": "seasonal pasture and waterbirds; flood timing needs local evidence",
    "Montane grassland": "upland herbs, cool-season grasses and mountain grazing animals",
    "Tundra": "reindeer or their like, migrating birds, foxes; berries and lichen for those who know them",
    "Boreal forest": "moose-scale browsers, wolves, fur-bearers; fish in the lakes",
    "Cold steppe": "herds of grazers and the riders who follow them; hardy grain where it is farmed",
    "Temperate broadleaf forest": "deer, boar, songbirds; mast years feed pigs and people",
    "Temperate rainforest": "salmon-scale river runs, elk-scale browsers, giant conifers",
    "Temperate grassland": "grazing herds, hares, hawks; the world's easiest cereal ground",
    "Mediterranean woodland": "goats, vines, olives, sheep on the hills",
    "Subtropical desert": "camels or their equivalent, lizards, nothing without water",
    "Semi-arid scrub": "goats, thorn-browsing antelope, snakes; drought-hardy grain",
    "Tropical savanna": "great herds and the cats that follow them; cattle where people keep them",
    "Monsoon forest": "rice on the floodplain, water buffalo, elephants in the forest",
    "Tropical rainforest": "everything lives in the canopy; monkeys, hornbills, snakes",
    "Marsh": "waterfowl, eels, reeds for thatch and boats",
    "Salt lake": "brine shrimp and the wading birds that feed on them; salt for whoever rakes it",
    "Swamp forest": "crocodiles or their like, wading birds, fish in the flooded forest; timber that does not rot",
    "Bog and fen": "cranes and waders, bog berries, peat cut for fuel and bog iron dug from the margins",
    "Salt marsh": "geese and waders in their thousands, salt-marsh sheep, samphire, salt boiled from the brine",
    "Mangrove coast": "crabs, mudskippers, oysters on the roots; fish nurseries",
}

_LOCAL_SUMMARY_KINDS = {"cities", "realms"}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _num(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _saved_tilt(planet: Mapping[str, Any], cfg: Mapping[str, Any]) -> Optional[float]:
    """The axial tilt as the author set it (0 to 180 degrees), or None."""
    for value in (planet.get("axial_tilt_deg"), cfg.get("axial_tilt_deg")):
        tilt = _num(value)
        if tilt is not None:
            return tilt
    return None


def season_tilt(planet: Mapping[str, Any], cfg: Mapping[str, Any],
                default: float = 23.4) -> float:
    """The tilt the seasons see, 0 to 90 degrees.

    Daylight, the noon sun and the midnight-sun circle are all linear in it,
    and a planet tilted past 90 degrees is one turned over: 97 degrees has
    the seasons of 83 (orbit.effective_obliquity). A world with no tilt
    saved reads as ``default``; a tilt of 0 is a tilt of 0.
    """
    from .orbit import effective_obliquity
    tilt = _saved_tilt(planet, cfg)
    return effective_obliquity(default if tilt is None else tilt)


def _tilt_words(planet: Mapping[str, Any], still_sun: bool = False) -> str:
    """The planet dossier's tilt: the number, and the seasons it gives; none
    under a sun that never moves (world/calendar.py seasonless)."""
    from .orbit import effective_obliquity
    saved = _num(planet.get("axial_tilt_deg"))
    if still_sun:
        return Text("{tilt}° — no seasons, as the sun never moves in the sky", tilt=_fmt(saved, 1))
    seen = effective_obliquity(0.0 if saved is None else saved)
    tilt, seen_text = _fmt(saved, 1), _fmt(seen, 1)
    # One message per strength, so each language agrees its adjective.
    if saved is not None and saved > 90.0:
        if seen > 28:
            return Text("{tilt}° — turned over, so it spins against its orbit; strong seasons, "
                        "as a tilt of {seen}° gives", tilt=tilt, seen=seen_text)
        if seen < 18:
            return Text("{tilt}° — turned over, so it spins against its orbit; mild seasons, "
                        "as a tilt of {seen}° gives", tilt=tilt, seen=seen_text)
        return Text("{tilt}° — turned over, so it spins against its orbit; earthlike seasons, "
                    "as a tilt of {seen}° gives", tilt=tilt, seen=seen_text)
    if seen > 28:
        return Text("{tilt}° — strong seasons", tilt=tilt)
    if seen < 18:
        return Text("{tilt}° — mild seasons", tilt=tilt)
    return Text("{tilt}° — earthlike seasons", tilt=tilt)


def _fmt(value: Any, digits: int = 0) -> str:
    number = _num(value)
    if number is None:
        return "—"
    if digits == 0:
        return f"{number:,.0f}"
    return f"{number:,.{digits}f}"


# A measure is its figure and its unit, so a reader of another language
# sees the figure in their own decimal mark and groups (world/ui_text.py
# Figure); the English is the f-string it always was.
def _km2(value: Any) -> str:
    number = _num(value)
    if number is None:
        return "—"
    if number >= 1.0e6:
        return Joined([Figure(number / 1.0e6, ".1f"), "M km²"], "")
    if number >= 1.0e4:
        return Joined([Figure(number / 1.0e3, ".0f"), "k km²"], "")
    return Joined([Figure(number, ",.0f"), "km²"])


def _km(value: Any) -> str:
    number = _num(value)
    return "—" if number is None else Joined([Figure(number, ",.0f"), "km"])


def _m(value: Any) -> str:
    number = _num(value)
    return "—" if number is None else Joined([Figure(number, "z,.0f"), "m"])


def _c(value: Any) -> str:
    number = _num(value)
    return "—" if number is None else Joined([Figure(number, "z.1f"), "°C"])


def _mm(value: Any) -> str:
    number = _num(value)
    return "—" if number is None else Joined([Figure(number, ",.0f"), "mm"])


def _pct(value: Any, digits: int = 0) -> str:
    number = _num(value)
    return "—" if number is None else f"{number * 100:.{digits}f}%"


def _lower_word(word: Any) -> Any:
    """A biome's name as it reads inside a sentence ("boreal forest"): a
    message, so the sentence says it in the reader's language too."""
    from .biomes import BIOME_NAMES
    text = str(word)
    return Text(text.lower()) if text in BIOME_NAMES else text.lower()


def _said(word: Any) -> Any:
    """An interface word saved as data (a tier, a kind's label) as a message."""
    return Text(word) if isinstance(word, str) and word and not isinstance(word, Text) else word


def _word(word: Any) -> Any:
    """A biome's name as a message, or the word as it is."""
    from .biomes import BIOME_NAMES
    return Text(str(word)) if str(word) in BIOME_NAMES else word


def _government(word: Any, realm: Any = None) -> Any:
    """A realm's government as a message when the generator named it
    ("Confederacy") or the realm's authored design composed it ("Temple
    Council"), so the reader sees it in their language; an author's own
    word stays as written."""
    from .government import design_label
    from .lore import government_types
    text = str(word or "")
    if text in government_types():
        return Text(text)
    designed = design_label(realm)
    return designed if designed is not None and designed == text else text


def _with_label(name: Any, label: Any) -> str:
    """'The Green Vale (temperate hills)', or the bare name where the region
    has no label: never 'The Green Vale (None)'."""
    return f"{name} ({label})" if label else str(name)


def _coord(lat: Any, lon: Any) -> str:
    la, lo = _num(lat), _num(lon)
    if la is None or lo is None:
        return "—"
    return (f"{abs(la):.1f}°{'N' if la >= 0 else 'S'} "
            f"{abs(lo):.1f}°{'E' if lo >= 0 else 'W'}")


_CENTROID_RE = re.compile(
    r"(-?[0-9.]+)\s*°\s*([NS])[,\s]+(-?[0-9.]+)\s*°\s*([EW])")


def _parse_coord(text: Any) -> Tuple[Optional[float], Optional[float]]:
    """``"42.9°S 92.4°W"`` → (-42.9, -92.4)."""
    if isinstance(text, Mapping):
        return _num(text.get("lat", text.get("latitude_deg"))), \
            _num(text.get("lon", text.get("longitude_deg")))
    match = _CENTROID_RE.search(str(text or ""))
    if not match:
        return None, None
    lat = float(match.group(1)) * (-1.0 if match.group(2) == "S" else 1.0)
    lon = float(match.group(3)) * (-1.0 if match.group(4) == "W" else 1.0)
    return lat, lon


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float,
                  radius_km: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlam = math.radians(lon2 - lon1)
    a = (math.sin(dphi / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dlam / 2) ** 2)
    return 2.0 * radius_km * math.asin(min(1.0, math.sqrt(a)))


def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlam = math.radians(lon2 - lon1)
    x = math.sin(dlam) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dlam)
    deg = (math.degrees(math.atan2(x, y)) + 360.0) % 360.0
    return COMPASS[int((deg + 11.25) // 22.5) % 16]


def _compass_from(u: Any, v: Any) -> Optional[str]:
    """The direction a wind or current comes *from*, given east/north parts."""
    ue, vn = _num(u), _num(v)
    if ue is None or vn is None or (abs(ue) < 1e-6 and abs(vn) < 1e-6):
        return None
    deg = (math.degrees(math.atan2(-ue, -vn)) + 360.0) % 360.0
    return COMPASS[int((deg + 11.25) // 22.5) % 16]


def _daylight_hours(latitude: float, declination_deg: float,
                    day_hours: float) -> float:
    lat = math.radians(latitude)
    dec = math.radians(declination_deg)
    x = -math.tan(lat) * math.tan(dec)
    if x <= -1.0:
        return day_hours
    if x >= 1.0:
        return 0.0
    return day_hours * math.acos(x) / math.pi


def _fact(label: str, value: Any, status: str = MEASURED,
          note: str = "") -> Dict[str, Any]:
    # A value that is a message (world/ui_text.py) stays one, so the panel
    # can say it in the reader's language.
    row: Dict[str, Any] = {"label": label, "value": value if isinstance(value, str) else str(value),
                           "status": status}
    if note:
        row["note"] = note
    return row


def _section(section_id: str, title: str, facts: Iterable[Dict[str, Any]] = (),
             paragraphs: Iterable[str] = (), items: Iterable[Any] = (),
             status: str = "") -> Optional[Dict[str, Any]]:
    facts = [row for row in facts if row and row.get("value") not in ("", "—", "None")]
    paragraphs = [text for text in paragraphs if text]
    items = [item for item in items if item]
    if not facts and not paragraphs and not items:
        return None
    row: Dict[str, Any] = {"id": section_id, "title": title, "facts": facts,
                           "paragraphs": paragraphs, "items": items}
    if status:
        row["status"] = status
    return row


def _mentions(text: Any, name: str) -> bool:
    return bool(name) and name.casefold() in str(text or "").casefold()


def _clean_markdown_links(text: Any) -> str:
    return re.sub(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]",
                  lambda m: m.group(2) or m.group(1), str(text or ""))


def _uniq(rows: Iterable[Any]) -> List[Any]:
    seen = set()
    out = []
    for row in rows:
        key = (row.get("id") or row.get("path") or row.get("name") or repr(sorted(row.items()))
               if isinstance(row, Mapping) else row)
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


# --------------------------------------------------------------------------
# A saved world, read lazily
# --------------------------------------------------------------------------

@lru_cache(maxsize=2)
def _filed_events(path, stamp):
    """Read-only canon events for dossiers of the same saved Chronicle."""
    from .historical_maps import _normalise_all, _ordered
    raw = read_json(path, {}) or {}
    try:
        eras, _ = _normalise_all(raw.get("eras"))
    except (TypeError, ValueError, KeyError, IndexError):
        return []
    return [(era, event) for era in _ordered(eras) for event in era["events"]
            if _run_event(event) or (not event.get("source_event_id")
                                     and event.get("canon_status") in ("author_canon", None))]


@lru_cache(maxsize=2)
def _endpoint_index(world_dir, stamp):
    """The route facts dossiers use, including endpoint records in old GeoJSON."""
    from .transport_facts import transport_kind
    out: Dict[str, List[dict]] = {}
    for feature in _World(world_dir).features:
        props = feature.get("properties") or {}
        kind = transport_kind(feature)
        if kind is None:
            continue
        ends = props.get("endpoints") or []
        if len(ends) != 2:
            continue
        for index, (here, there) in enumerate(((ends[0], ends[1]), (ends[1], ends[0]))):
            row = {
                "to": str(there), "name": props.get("name"),
                "kind": kind.replace('_', ' '),
                "route_class": props.get("route_class"),
                "length_km": _num(props.get("length_km")),
            }
            if kind == "river_service":
                row["direction"] = str(props.get("direction") or "both")
                row["reverse"] = bool(index == 1)
                if isinstance(props.get("reaches"), list):
                    row["reaches"] = list(props["reaches"])
            out.setdefault(str(here), []).append(row)
    return out



#: A lore timeline year that is a history year alone: "12", "Year 12".
_LORE_YEAR = re.compile(r"^(Year\s+)?(-?\d+)$")


class _World:
    def __init__(self, world_dir: str, scope: Any = None):
        self.dir = os.path.realpath(world_dir)
        # A pinned reading of the archive for many dossiers (bulk_world).
        self.scope = scope
        self.pending_sites = None
        self._season_stamp = None
        self._season_grids = None
        self._last_seasonal = None
        self.editing = False

    def _json(self, name: str, default: Any = None) -> Any:
        return read_json(os.path.join(self.dir, name), default) or default

    @cached_property
    def summary(self) -> dict:
        # Only read: the shared, frozen parse every route opening a world reads.
        return read_shared_json(os.path.join(self.dir, "world_summary.json"), {}) or {}

    @cached_property
    def named_waters(self):
        """Which named sea each cell of the world's water is of
        (world/named_waters.py), or None where nothing was saved to say."""
        from .named_waters import of_world
        return of_world(self.dir, self.names)

    @cached_property
    def tongue_specs(self) -> Dict[str, Any]:
        """Every family as the generator spells it now, with this world's
        own tongues and the Lexicon's changes in."""
        from .names import family_specs, installed_tongues
        from .tongues import specs_from_world_dir
        with installed_tongues(specs_from_world_dir(self.dir)):
            return dict(family_specs())

    @cached_property
    def dossier_pages(self) -> dict:
        return self._json("lore_overrides.json", {}).get("dossier_pages") or {}

    @cached_property
    def author_lore(self) -> List[dict]:
        """The author's lore, read once however many dossiers are built."""
        try:
            from .lore_scope import catalog
            # With each page's text: "Mentioned in your lore" reads it.
            return catalog(self.dir, text=True)["entries"]
        except Exception:  # noqa: BLE001 - lore that cannot be read must not cost a dossier
            return []

    @cached_property
    def campaigns(self) -> List[dict]:
        """The world's campaigns as saved, read once (world/campaign.py)."""
        raw = self._json("campaigns.json", {}) or {}
        rows = raw.get("campaigns") if isinstance(raw, Mapping) else None
        return [row for row in rows if isinstance(row, Mapping)] if isinstance(rows, list) else []

    @cached_property
    def roll_tables(self) -> Dict[str, Any]:
        """The author's roll tables (world/roll_tables.py), read once."""
        from .roll_tables import read
        try:
            return read(self.dir)
        except (OSError, ValueError):
            return {"revision": 0, "tables": []}

    @cached_property
    def chronicle_events(self) -> List[Tuple[dict, dict]]:
        """The canon Chronicle's events the author wrote there or a history
        run filed (``lh_`` ids, world/living_history.py), with their eras.

        Events the Chronicle took over from the lore's generated history keep
        a ``source_event_id`` and are left out: a dossier's story material
        already lists them from the lore.
        """
        from .historical_maps import HISTORY_FILE
        path = os.path.join(self.dir, HISTORY_FILE)
        rows = _filed_events(path, stat_stamp(path))
        if self.reckoning is None:
            return rows
        from .history_years import reader_era, reader_event
        eras: Dict[int, Any] = {}
        return [(eras.setdefault(id(era), reader_era({**era, "events": None}, self.reckoning)),
                 reader_event(event, self.reckoning)) for era, event in rows]

    @cached_property
    def reckoning(self) -> Optional[dict]:
        """The world calendar the author set (world/calendar_eras.py), or
        None: a dossier's history years are written in it. Unset, every year
        reads exactly as the history counts it."""
        from .calendar_eras import load
        return load(self.dir)

    def year(self, value: Any) -> str:
        """A history year as this world writes it (``1204 TA``); unset, as
        ``str`` writes it. The lore's own "Year 12" is a history year too
        (the Chronicle reads it so); its other words ("Present") stay."""
        if self.reckoning is None:
            return str(value)
        from .calendar_eras import label
        if isinstance(value, str):
            match = _LORE_YEAR.match(value)
            return f"{match.group(1)}{label(self.reckoning, int(match.group(2)))}" if match else value
        return label(self.reckoning, value)

    @cached_property
    def names(self) -> dict:
        names = self.summary.get("names") or {}
        if not isinstance(names.get("etymology"), dict):
            return names
        # A world renamed before meanings followed names still carries the
        # generated gloss in its summary; read it as it would be saved now.
        from .lexicon import root_meanings
        from .naming import apply_name_meanings, load_name_choices
        return apply_name_meanings(copy.deepcopy(names), load_name_choices(self.dir),
                                   root_meanings(self.dir))

    @cached_property
    def lore(self) -> dict:
        return read_shared_json(os.path.join(self.dir, "world_lore.json"), {}) or {}

    @cached_property
    def physiography(self) -> dict:
        return self._json("physiography.json", {}) or {}

    @cached_property
    def regions(self) -> List[dict]:
        rows = [row for row in (self.physiography.get("regions") or [])
                if isinstance(row, Mapping) and row.get("id") is not None]
        if not os.path.isfile(os.path.join(self.dir, "own_regions.json")):
            return rows
        # As the author edited them (world/own_regions.py): a hidden or
        # merged region is gone, a repainted one carries its new extent.
        from .own_regions import effective_natural_regions
        edited = {str(row["id"]): row for row in effective_natural_regions(self.dir)}
        return [edited[str(row["id"])] for row in rows if str(row["id"]) in edited]

    @cached_property
    def own_regions(self) -> List[dict]:
        """The author's own regions (world/own_regions.py), with their extent."""
        if not os.path.isfile(os.path.join(self.dir, "own_regions.json")):
            return []
        from .own_regions import own_regions
        home = _region_home(self.dir)
        if home:
            # A region world's regions are measured on its own map, whose
            # cells are far finer than its host planet's
            # (world/own_region_maps.py).
            from .own_region_maps import read_map
            from .own_regions import measured_regions
            try:
                rows = measured_regions(read_map(self.dir, {"kind": "region", "region": home[0],
                                                            "level": home[1]}))
                return [row for row in rows if row.get("area_km2")]
            except (OSError, ValueError, KeyError):
                pass
        return [row for row in own_regions(self.dir) if row.get("area_km2")]

    @cached_property
    def regions_by_id(self) -> Dict[str, dict]:
        return {str(row["id"]): row for row in self.regions}

    @cached_property
    def place_arms(self) -> Dict[str, dict]:
        """The arms each realm seat and regional centre bears (world/heraldry.py),
        by settlement id, worked out once however many dossiers are built."""
        try:
            from .heraldry import place_arms
            return {row["id"]: row for row in place_arms(self.dir, self.lore, self.summary)
                    if row.get("kind") == "town"}
        except Exception:  # noqa: BLE001 - arms that cannot be drawn must not cost a dossier
            return {}

    @cached_property
    def house_arms(self) -> Dict[str, dict]:
        """The arms of every house the character pages name, by house name."""
        try:
            from .heraldry import house_arms
            return {row["name"].casefold(): row for row in house_arms(self.dir, self.lore, self.summary)}
        except Exception:  # noqa: BLE001 - arms that cannot be drawn must not cost a dossier
            return {}

    @cached_property
    def city_plans(self) -> Dict[str, dict]:
        report = self._json(os.path.join("city_plans", "city_plans.json"), {}) or {}
        return {str(row.get("key")): row for row in (report.get("plans") or [])
                if isinstance(row, Mapping) and row.get("key")}

    @cached_property
    def aquifers(self) -> List[dict]:
        return [row for row in ((self._json("aquifers.json", {}) or {}).get("aquifers") or [])
                if isinstance(row, Mapping)]

    @cached_property
    def domestication(self) -> dict:
        return self._json("domestication.json", {}) or {}

    @cached_property
    def config(self) -> dict:
        return self._json("world_config.json", {}) or {}

    @cached_property
    def manifest(self) -> dict:
        return self._json("world.json", {}) or {}

    @cached_property
    def world_name(self) -> str:
        return str(self.names.get("world") or self.summary.get("world_name")
                   or self.manifest.get("name") or "This world")

    @cached_property
    def sheet(self) -> Optional[Tuple[float, float, bool, bool]]:
        """A flat world's sheet, (width km, height km, whether it wraps), or
        None. Its points are frame degrees (world/planar_grid.py): a place on
        a plane, measured and given in km, never a latitude."""
        flat = self._json("flat_world.json", {}) or {}
        size = flat.get("sheet_km") if isinstance(flat, Mapping) else None
        if not isinstance(size, list) or len(size) != 2 or not all(_num(v) for v in size):
            return None
        return float(size[0]), float(size[1]), flat.get("edge") in ("ring", "wrap", "torus"), flat.get("edge") in ("wrap", "torus")

    @cached_property
    def radius_km(self) -> float:
        if self.sheet is not None:
            # The radius a globe of the sheet's rows would have: what turns
            # the rows into the sheet's own cell size (coast_reading.cell_km).
            return self.sheet[1] / math.pi
        return _num((self.summary.get("planet") or {}).get("radius_km")) \
            or _num(self.config.get("radius_km")) or 6371.0

    def _sheet_offset(self, lat1: float, lon1: float, lat2: float, lon2: float
                      ) -> Tuple[float, float]:
        """(east, north) km from the first point to the second on the sheet."""
        width, height, wraps, wraps_y = self.sheet
        east = (float(lon2) - float(lon1)) / 360.0 * width
        north = (float(lat2) - float(lat1)) / 180.0 * height
        if wraps:
            east -= width * round(east / width)
        if wraps_y:
            north -= height * round(north / height)
        return east, north

    def km(self, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """The ground distance between two points: a great circle on a globe,
        a straight line on a flat world's sheet."""
        if self.sheet is None:
            return _haversine_km(lat1, lon1, lat2, lon2, self.radius_km)
        return math.hypot(*self._sheet_offset(lat1, lon1, lat2, lon2))

    def bearing(self, lat1: float, lon1: float, lat2: float, lon2: float) -> str:
        """The compass point from the first point toward the second; on a
        flat world north is the top of the sheet."""
        if self.sheet is None:
            return _bearing(lat1, lon1, lat2, lon2)
        east, north = self._sheet_offset(lat1, lon1, lat2, lon2)
        deg = (math.degrees(math.atan2(east, north)) + 360.0) % 360.0
        return COMPASS[int((deg + 11.25) // 22.5) % 16]

    def where(self, lat: Any, lon: Any) -> Any:
        """Where a point is: latitude and longitude on a globe, km from the
        middle of the sheet on a flat world, and from the hub on a disc."""
        la, lo = _num(lat), _num(lon)
        if la is None or lo is None:
            return "—"
        if self.disc is not None:
            from .disc_worlds import hub_of
            at = hub_of(self.disc, la, lo)
            return disc_hub_text(_fmt(at["distance_km"]), _fmt(at["bearing_deg"]), at.get("face"))
        if self.sheet is None:
            return _coord(lat, lon)
        east, north = self._sheet_offset(0.0, 0.0, la, lo)
        return sheet_middle_text(east, north, _fmt(abs(east)), _fmt(abs(north)))

    @cached_property
    def disc(self) -> Optional[Dict[str, Any]]:
        """A disc world's settings, or None."""
        from .disc_worlds import disc_of
        return disc_of(self.dir)

    @cached_property
    def still_sun(self) -> bool:
        """No part of the year is warmer or lighter than another (world/calendar.py seasonless)."""
        return bool(self.calendar.get("seasonless"))

    @cached_property
    def no_summer(self) -> bool:
        """Its pages speak of no summer: the year's warmth hardly turns, or not at all."""
        return self.still_sun or author_seasons.by_light(self.config)

    @cached_property
    def cell_km(self) -> Optional[float]:
        """How far apart the map's cells are, north to south."""
        from .coast_reading import cell_km
        return cell_km(self.grid_shape[0], self.radius_km)

    @cached_property
    def etymology(self) -> dict:
        return self.names.get("etymology") or {}

    @cached_property
    def spoken_tongues(self) -> List[str]:
        """The tongues this world names in (lexicon.spoken_families)."""
        from .lexicon import spoken_families
        return list(spoken_families(self.names))

    def borrowed_names(self, record: Mapping[str, Any], name: str) -> List[dict]:
        """A name as every other tongue this world speaks says it with its
        own sounds (world/borrowing.py); empty for a name in no tongue."""
        own = str(record.get("lang") or "")
        if not own or own not in self.tongue_specs:
            return []
        from .borrowing import borrowed_forms
        from .names import _core_of
        stem = _core_of(name) if record.get("renamed") or not record.get("stem") else str(record["stem"])
        labels = {key: str(spec.get("label") or key.title()) for key, spec in self.tongue_specs.items()}
        return borrowed_forms(stem, own, self.tongue_specs, self.spoken_tongues, labels,
                              profiles=self._tongue_profiles)

    @cached_property
    def _tongue_profiles(self) -> Dict[str, dict]:
        """Each tongue's sounds (borrowing.profile), filled as names ask."""
        return {}

    @cached_property
    def registry(self) -> Dict[str, dict]:
        report = self.summary.get("name_registry") or self._json("name_registry.json", {}) or {}
        return {str(row.get("id")): row for row in (report.get("records") or [])
                if isinstance(row, Mapping) and row.get("id")}

    @cached_property
    def books_text(self) -> List[dict]:
        """The author's books, read once per reading of the world (the scene index)."""
        from .manuscript.appearances import books_text
        try:
            return books_text(self.dir)
        except (OSError, ValueError):
            return []

    @cached_property
    def features(self) -> List[dict]:
        from .transport_facts import saved_transport_features, is_transport_feature
        from .manifest import shared_reads
        report = self._json("world_features.geojson", {}) or {}
        # A standalone article has no request scope. Let the route
        # reader use the same frozen summary for its settlement labels.
        with shared_reads(names=("world_summary.json",)):
            routes = saved_transport_features(self.dir, _shared=True)
        return [row for row in (report.get("features") or []) if isinstance(row, Mapping)
                and not is_transport_feature(row)] + routes

    @cached_property
    def routes_by_endpoint(self) -> Dict[str, List[dict]]:
        from .transport_facts import FEATURE_INPUTS
        stamp = tuple(stat_stamp(os.path.join(self.dir, name)) for name in FEATURE_INPUTS)
        return _endpoint_index(self.dir, stamp)

    @cached_property
    def settlements(self) -> List[dict]:
        """Every settlement with its id, tier and the fields the summary saved."""
        from .nations import settlement_roles
        city_names = self.names.get("cities") or {}
        roles = settlement_roles(self.names)
        groups = (
            ("C", "Capital", self.summary.get("cradles") or []),
            ("s", "Regional centre", self.summary.get("secondary_centres") or []),
            ("t", "Town", self.summary.get("towns") or []),
        )
        rows = []
        for prefix, tier, entries in groups:
            for index, row in enumerate(entries, 1):
                if not isinstance(row, Mapping):
                    continue
                fid = f"{prefix}{index}"
                rows.append({
                    "id": fid, "tier": roles.get(fid, tier),
                    "name": str(city_names.get(fid) or row.get("name") or fid),
                    "lat": _num(row.get("lat")), "lon": _num(row.get("lon")),
                    "row": row.get("row"), "col": row.get("col"),
                    "data": dict(row),
                })
        return rows

    @cached_property
    def settlements_by_id(self) -> Dict[str, dict]:
        return {row["id"]: row for row in self.settlements}

    @cached_property
    def settlement_faiths(self) -> Dict[str, str]:
        from .settlement_faith import settlement_faiths
        return settlement_faiths(self.lore)

    @cached_property
    def settlement_landmass(self) -> Dict[str, int]:
        """Which landmass each settlement stands on (absent where unknown).

        Natural regions never cross the sea and neighbour each other only
        across land, so the regions joined by their neighbours are the
        landmasses; a settlement's is that of the region under it.
        """
        import numpy as np
        path = os.path.join(self.dir, "world_data.npz")
        try:
            with np.load(path, allow_pickle=False) as data:
                if "physiographic_region" not in data.files:
                    return {}
                region_map = np.asarray(data["physiographic_region"])
        except (OSError, ValueError):
            return {}
        parent: Dict[str, str] = {}

        def find(key: str) -> str:
            parent.setdefault(key, key)
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key

        for region in self.regions:
            for other in region.get("neighbours") or []:
                parent[find(str(region["id"]))] = find(str(other))
        roots: Dict[str, int] = {}
        out = {}
        for row in self.settlements:
            try:
                value = int(region_map[int(row["row"]), int(row["col"])])
            except (TypeError, ValueError, IndexError):
                continue
            if value < 0:
                continue
            out[row["id"]] = roots.setdefault(find(f"phys_{value:04d}"), len(roots))
        return out

    @cached_property
    def settlements_by_name(self) -> Dict[str, dict]:
        return {row["name"].casefold(): row for row in self.settlements}

    @cached_property
    def settlement_realms(self) -> Dict[str, str]:
        """Settlement id → realm feature id (``C3``) from the saved realm field."""
        out: Dict[str, str] = {}
        for row in self.settlements:
            realm_id = row["data"].get("realm_id")
            if isinstance(realm_id, (int, float)) and not isinstance(realm_id, bool):
                out[row["id"]] = f"C{int(realm_id) + 1}"
        path = os.path.join(self.dir, "world_data.npz")
        if len(out) == len(self.settlements) or not os.path.isfile(path):
            return out
        try:
            import numpy as np
            with np.load(path, allow_pickle=False) as data:
                if "realm" not in data.files:
                    return out
                realm = data["realm"]
        except (OSError, ValueError):
            return out
        if realm.ndim != 2:
            return out
        height, width = realm.shape
        for row in self.settlements:
            if row["id"] in out or row["lat"] is None or row["lon"] is None:
                continue
            r = min(height - 1, max(0, int((90.0 - row["lat"]) / 180.0 * height)))
            c = min(width - 1, max(0, int((row["lon"] + 180.0) / 360.0 * width)))
            value = int(realm[r, c])
            if value >= 0:
                out[row["id"]] = f"C{value + 1}"
        return out

    @cached_property
    def lore_realms(self) -> List[dict]:
        return [row for row in (self.lore.get("realms") or []) if isinstance(row, Mapping)]

    @cached_property
    def lore_realm_by_fid(self) -> Dict[str, dict]:
        """``C1`` → the lore realm record, by owner id first, then by name."""
        out: Dict[str, dict] = {}
        realm_names = self.names.get("realms") or {}
        by_name = {str(row.get("name")).casefold(): row for row in self.lore_realms}
        for fid, name in realm_names.items():
            row = by_name.get(str(name).casefold())
            if row:
                out[str(fid)] = row
        for row in self.lore_realms:
            owner = (row.get("provenance") or {}).get("realm_owner_id")
            if isinstance(owner, (int, float)) and not isinstance(owner, bool):
                out.setdefault(f"C{int(owner) + 1}", row)
        return out

    @cached_property
    def lore_cultures(self) -> List[dict]:
        from .culture_tree import present_cultures
        rows = [row for row in (self.lore.get("cultures") or []) if isinstance(row, Mapping)]
        return present_cultures(self.dir, rows)

    @cached_property
    def culture_by_id(self) -> Dict[str, dict]:
        return {str(row.get("id")): row for row in self.lore_cultures if row.get("id")}

    @cached_property
    def vault_pages(self) -> Dict[str, Dict[str, str]]:
        """Generated vault pages by kind and lower-cased stem."""
        root = os.path.join(self.dir, "codex", "_generated")
        out: Dict[str, Dict[str, str]] = {}
        if not os.path.isdir(root):
            return out
        for kind in ("cities", "realms", "cultures", "lands", "places_of_power", ""):
            folder = os.path.join(root, kind) if kind else root
            if not os.path.isdir(folder):
                continue
            bucket = out.setdefault(kind or "root", {})
            try:
                names = sorted(os.listdir(folder))
            except OSError:
                continue
            for name in names:
                if not name.lower().endswith(".md"):
                    continue
                stem = name[:-3]
                rel = "/".join(part for part in ("codex/_generated", kind, name) if part)
                bucket[stem.casefold()] = rel
                match = re.search(r"\(((?:phys|own)_[0-9]+)\)$", stem)
                if match:
                    bucket[match.group(1)] = rel
        return out

    def page_for(self, kind: str, *stems: str) -> Optional[Dict[str, str]]:
        from .codex import page_stem
        bucket = self.vault_pages.get(kind) or {}
        for stem in stems:
            if not stem:
                continue
            # A realm called Aux is filed as "Aux (realm)" (world/codex.py).
            rel = bucket.get(str(stem).casefold()) or bucket.get(page_stem(str(stem), kind).casefold())
            if rel:
                title = os.path.basename(rel)[:-3]
                return {"title": title, "path": rel,
                        "label": KIND_LABELS.get(kind, "Page") if kind != "root" else "Page"}
        return None

    def handbook_for(self, realm_name: str) -> Optional[Dict[str, str]]:
        if not realm_name:
            return None
        from .codex import page_stem
        stem = realm_name if os.path.isfile(os.path.join(self.dir, "handbooks", f"{realm_name}.md")) \
            else page_stem(realm_name, "realms")
        path = os.path.join(self.dir, "handbooks", f"{stem}.md")
        if stem and os.path.isfile(path):
            return {"title": f"{realm_name} handbook", "path": f"handbooks/{stem}.md",
                    "label": Text("Realm handbook")}
        return None

    @cached_property
    def grid_shape(self) -> Tuple[int, int]:
        """Rows and columns of the saved grid, from the fields themselves."""
        path = os.path.join(self.dir, "world_data.npz")
        if os.path.isfile(path):
            try:
                import numpy as np
                with np.load(path, allow_pickle=False) as data:
                    for name in ("elevation", "land", "realm"):
                        if name in data.files and data[name].ndim == 2:
                            return tuple(int(x) for x in data[name].shape)
            except (OSError, ValueError):
                pass
        h = int(_num(self.config.get("height")) or 0)
        w = int(_num(self.config.get("width")) or 0)
        return (h, w) if h > 0 and w > 0 else (720, 1440)

    @cached_property
    def extremes(self) -> Dict[str, Any]:
        """Where the highest and the deepest cells are (world/extremes.py)."""
        try:
            from .extremes import world_extremes
            return world_extremes(self.dir)
        except (OSError, ValueError, KeyError):
            return {"highest": None, "deepest": None}

    @cached_property
    def calendar(self) -> dict:
        try:
            from .calendar import world_calendar
            from .config import load_saved_config
            cfg, _report = load_saved_config(self.config)
            return world_calendar(self.dir, cfg)
        except Exception:  # noqa: BLE001 - a fixture world may lack the orbit
            return {}

    def cell(self, lat: Any, lon: Any, *, include_hazards: bool = True) -> Optional[dict]:
        la, lo = _num(lat), _num(lon)
        if la is None or lo is None:
            return None
        try:
            if self.sheet is not None:
                # A flat world's cell is read by its own inspector
                # (world/flat_library.py), which measures the sheet.
                from .flat_library import cell as flat_cell
                return flat_cell(self.dir, la, lo)
            from .cell_inspector import inspect_world_cell
            return inspect_world_cell(self.dir, la, lo, scope=self.scope,
                                      include_hazards=include_hazards, for_dossier=True)
        except (OSError, ValueError, KeyError, TypeError, ImportError):
            return None

    def seasonal(self, lat: Any, lon: Any) -> Dict[str, Dict[str, Optional[float]]]:
        """Saved seasonal temperature, rain share and wind at one point."""
        la, lo = _num(lat), _num(lon)
        path = os.path.join(self.dir, "world_data.npz")
        if la is None or lo is None or not os.path.isfile(path):
            return {}
        stamp = stat_stamp(path)
        if stamp != self._season_stamp:
            self._season_grids = self._last_seasonal = None
            self._season_stamp = stamp
        if self._last_seasonal and self._last_seasonal[0] == (la, lo):
            return self._last_seasonal[1]
        out: Dict[str, Dict[str, Optional[float]]] = {}
        try:
            import numpy as np
            from contextlib import nullcontext
            with (nullcontext(self.scope.data) if self.scope is not None
                  else np.load(path, allow_pickle=False)) as data:
                files = set(data.files)

                def at(name: str) -> Optional[float]:
                    if name not in files:
                        return None
                    field = data[name]
                    if field.ndim != 2:
                        return None
                    h, w = field.shape
                    r = min(h - 1, max(0, int((90.0 - la) / 180.0 * h)))
                    c = min(w - 1, max(0, int((lo + 180.0) / 360.0 * w)))
                    return _num(field[r, c])

                raw = {season: at(f"season_{season}_precip_raw") for season in SEASONS}
                total = sum(value for value in raw.values() if value)
                # The seasons' one shared reading at the place's cell (the
                # frame with the annual mean's fine detail), not its frame box's.
                from .seasonal_temperature import season_temperature_grids
                if self._season_grids is None:
                    self._season_grids = season_temperature_grids(data)
                grids = self._season_grids
                for season in SEASONS:
                    share = (raw[season] / total) if raw[season] and total else None
                    temperature = None
                    if season in grids:
                        native = grids[season].shape
                        nr = min(native[0] - 1, max(0, int((90.0 - la) / 180.0 * native[0])))
                        nc = min(native[1] - 1, max(0, int((lo + 180.0) / 360.0 * native[1])))
                        temperature = _num(grids[season][nr, nc])
                    out[season] = {
                        "temperature_c": temperature if temperature is not None
                        else at(f"season_{season}_temperature"),
                        "rain_share": share,
                        "wind_u": at(f"season_{season}_wind_u"),
                        "wind_v": at(f"season_{season}_wind_v"),
                    }
        except (OSError, ValueError):
            return {}
        self._last_seasonal = ((la, lo), out)
        return out


# --------------------------------------------------------------------------
# Index
# --------------------------------------------------------------------------

_INDEX_CACHE: OrderedDict[str, Tuple[tuple, dict]] = OrderedDict()
_INDEX_LOCK = threading.Lock()
_INDEX_WORLDS = 4


def _entry(kind: str, fid: str, name: str, subtitle: str = "",
           lat: Any = None, lon: Any = None, page: Optional[dict] = None,
           aliases: Iterable[str] = ()) -> Dict[str, Any]:
    search = " ".join(part for part in (name, subtitle, *aliases) if part).casefold()
    row: Dict[str, Any] = {
        "id": f"{kind}:{fid}", "kind": kind, "kind_label": KIND_LABELS.get(kind, kind),
        "group": KIND_GROUPS.get(kind, "places"), "name": str(name),
        "subtitle": subtitle, "lat": _num(lat), "lon": _num(lon),
        "page": page["path"] if page else None, "search": search, "rank": 0,
    }
    if kind == "characters":
        # Who a speech tag names: Insights attributes dialogue by these.
        row["aliases"] = [str(alias) for alias in aliases if alias]
    return row


def _ring_system_gazetteer_index(root: str, *, write_cache: bool = True) -> Dict[str, Any]:
    """Merged gazetteer index spanning every built ring in a ring system."""
    from .ring_system import cross_ring_records, load_system
    system = load_system(root) or {}
    system_name = str(system.get("name") or os.path.basename(root))
    rings = list(system.get("rings") or ())
    entries: List[Dict[str, Any]] = [
        _entry(
            "world", "world", system_name,
            Text("Planet + ring") if system.get("planet") else Text("ring system · {count} rings", count=len(rings)),
            aliases=[system.get("preset") or "", "ring system", *[str(r.get("name") or "") for r in rings]],
        )
    ]
    for ring_entry, sheet_dir in cross_ring_records(root):
        rid = str(ring_entry["id"])
        rname = str(ring_entry.get("name") or rid)
        sub = build_gazetteer_index(sheet_dir, write_cache=write_cache)
        for row in sub.get("entries") or ():
            item = dict(row)
            item["id"] = f"ring:{rid}:{item['id']}"
            item["ring_id"] = rid
            item["ring_name"] = rname
            if item["kind"] == "world":
                item["name"] = rname
                role = str(ring_entry.get("role") or "")
                item["subtitle"] = (Text("Planet") if role == "planet" else
                                    Text("ring · {role}", role=role) if role else Text("ringworld"))
            item["search"] = f"{item.get('search') or ''} {rname}".strip()
            entries.append(item)

    from .author_tags import attach as attach_tags
    attach_tags(root, entries)

    kinds = []
    counts: Dict[str, int] = {}
    for row in entries:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
    for kind, label, group in KINDS:
        if counts.get(kind):
            kinds.append({"id": kind, "label": label, "group": group,
                          "group_label": GROUP_LABELS[group], "count": counts[kind]})
    return {
        "schema_version": SCHEMA_VERSION,
        "world": system_name,
        "ring_system": {
            "name": system_name,
            "ring_count": len(rings),
            "shared_story": bool(system.get("shared_story", False)),
            "rings": [{"id": str(r["id"]), "name": str(r.get("name") or r["id"])} for r in rings],
        },
        "entries": entries,
        "kinds": kinds,
        "groups": [{"id": key, "label": label} for key, label in GROUP_LABELS.items()
                   if any(row["group"] == key for row in entries)],
        "statuses": STATUS_LABELS,
    }


def _land_entries(world: _World) -> List[Dict[str, Any]]:
    entries = []
    names, summary = world.names, world.summary
    for index, row in enumerate(summary.get("landmasses") or [], 1):
        name = (names.get("continents") or {}).get(f"L{index}")
        if not name or not isinstance(row, Mapping):
            continue
        lat, lon = _parse_coord(row.get("centroid"))
        entries.append(_entry("continents", f"L{index}", str(name),
                              f"landmass of {_km2(row.get('area_km2'))}", lat, lon))

    for region in world.regions:
        name = region.get("name")
        if not name:
            continue
        centroid = region.get("centroid") or {}
        entries.append(_entry(
            "lands", str(region["id"]), str(name),
            f"{region.get('label') or 'natural region'} · {_km2(region.get('area_km2'))}",
            centroid.get("latitude_deg"), centroid.get("longitude_deg"),
            world.page_for("lands", str(region["id"]), str(name))))

    # The author's own regions, beside the natural ones: a West Coast is
    # looked for where a writer looks for the land's regions.
    from .own_regions import KIND_LABELS as OWN_KIND_LABELS
    for region in world.own_regions:
        centroid = region.get("anchor") or region.get("centroid") or {}
        label = OWN_KIND_LABELS.get(region.get("kind"), "Region")
        entry = _entry(
            "lands", str(region["id"]), str(region["name"]),
            f"{label.lower()} · {_km2(region.get('area_km2'))}",
            centroid.get("latitude_deg"), centroid.get("longitude_deg"),
            world.page_for("lands", str(region["id"]), str(region["name"])))
        entry["kind_label"] = label
        entry["i18n"] = {"subtitle": Text("{label} · {area}", label=Text(label),
                                          area=_km2(region.get("area_km2"))).message()}
        entries.append(entry)

    for index, row in enumerate(summary.get("mountain_ranges") or [], 1):
        name = (names.get("ranges") or {}).get(f"M{index}")
        if not name or not isinstance(row, Mapping):
            continue
        lat, lon = _parse_coord(row.get("centroid"))
        entries.append(_entry(
            "ranges", f"M{index}", str(name),
            f"{_km(row.get('length_km'))} long · summit {_m(row.get('max_elev_m'))} · {row.get('origin') or 'range'}",
            lat, lon))

    for index, row in enumerate(summary.get("deserts") or [], 1):
        name = (names.get("deserts") or {}).get(f"D{index}")
        if not name or not isinstance(row, Mapping):
            continue
        lat, lon = _parse_coord(row.get("centroid"))
        entries.append(_entry(
            "deserts", f"D{index}", str(name),
            f"{_km2(row.get('area_km2'))} · {str(row.get('cause') or 'desert').split(' — ')[0]}",
            lat, lon))
    return entries


def _water_entries(world: _World) -> List[Dict[str, Any]]:
    entries = []
    names, summary = world.names, world.summary
    for index, row in enumerate(summary.get("rivers") or [], 1):
        if not isinstance(row, Mapping):
            continue
        index = row["rank"] if isinstance(row.get("rank"), int) else index
        name = (names.get("rivers") or {}).get(f"R{index}")
        if not name:
            continue
        lat, lon = _parse_coord(row.get("mouth"))
        entries.append(_entry(
            "rivers", f"R{index}", str(name),
            f"{_km(row.get('length_km'))} · basin {_km2(row.get('basin_km2'))}", lat, lon))

    grid_h, grid_w = _grid_shape(world)
    for index, site in enumerate(names.get("lake_sites") or [], 1):
        if not isinstance(site, Mapping) or not site.get("name"):
            continue
        lat, lon = _rowcol_latlon(site.get("row"), site.get("col"), grid_h, grid_w)
        entries.append(_entry("lakes", f"K{index}", str(site["name"]),
                              f"lake of {_km2(site.get('area_km2'))}", lat, lon))

    for index, site in enumerate(names.get("ocean_sites") or [], 1):
        if not isinstance(site, Mapping) or not site.get("name"):
            continue
        lat, lon = _rowcol_latlon(site.get("row"), site.get("col"), grid_h, grid_w)
        entries.append(_entry("oceans", f"O{index}", str(site["name"]), "ocean", lat, lon))

    for index, site in enumerate(names.get("water_sites") or [], 1):
        if not isinstance(site, Mapping) or not site.get("name"):
            continue
        lat, lon = site.get("lat"), site.get("lon")
        if lat is None:
            lat, lon = _rowcol_latlon(site.get("row"), site.get("col"), grid_h, grid_w)
        entries.append(_entry(
            "waters", f"W{index}", str(site["name"]),
            f"{site.get('kind') or 'sea'} · {_km2(site.get('area_km2'))}", lat, lon))

    for index, row in enumerate(summary.get("places_of_power") or [], 1):
        if not isinstance(row, Mapping):
            continue
        name = (names.get("powers") or {}).get(f"P{index}") or row.get("name") or f"Site {index}"
        entry = _entry(
            "powers", f"P{index}", str(name), str(row.get("kind") or "place of power"),
            row.get("lat"), row.get("lon"),
            world.page_for("places_of_power", str(name)))
        # A story pin the author did not call a place of magic is a landmark.
        if row.get("magical") is False:
            entry["kind_label"] = LANDMARK_LABEL
            entry["search"] += " landmark"
        entries.append(entry)
    return entries


def _geosite_entries(world_dir: str, *, write_cache: bool = True,
                     portals: Optional[Mapping[str, Mapping[str, Any]]] = None,
                     removed: Optional[set] = None) -> List[Dict[str, Any]]:
    entries = []
    for kind, site in _geosite_rows(world_dir, write_cache=write_cache):
        if removed and str(site["id"]) in removed:
            continue
        portal = (portals or {}).get(str(site["id"]))
        name = str(portal.get("name") or site["name"]) if portal else str(site["name"])
        lat, lon = site.get("lat"), site.get("lon")
        if portal and portal.get("lat") is not None and portal.get("lon") is not None:
            lat, lon = portal["lat"], portal["lon"]
        entry = _entry(kind, str(site["id"]), name, _geosite_subtitle(site),
                       lat, lon, aliases=_GEOSITE_SEARCH_WORDS.get(site["kind"], ()))
        entry["feature_kind"] = site["kind"]
        entry["feature_terms"] = [site["kind"].replace("_", " "),
                                  *_GEOSITE_SEARCH_WORDS.get(site["kind"], ())]
        entries.append(entry)
    return entries


def warm_place_cells(world_dir: str) -> None:
    """Pick the cells at the same coordinates used by the place articles."""
    from .cell_data import warm_points
    from .cell_inspector import _cell_index

    world = _World(world_dir)
    shape = world.grid_shape
    rows = world.settlements + _land_entries(world) + _water_entries(world)
    points = (_cell_index(shape, row["lat"], (row["lon"] + 180) % 360 - 180)[:2]
              for row in rows if row.get("lat") is not None and row.get("lon") is not None)
    warm_points(os.path.join(world.dir, "world_data.npz"), shape, points)


def build_gazetteer_index(world_dir: str, *, write_cache: bool = True) -> Dict[str, Any]:
    """Every named thing a writer can open, with enough to search and sort."""
    root = os.path.realpath(world_dir)
    from .ring_system import is_ring_system
    if is_ring_system(root):
        return _ring_system_gazetteer_index(root, write_cache=write_cache)
    from .author_tags import tag_file
    home = _region_home(root)
    stamp = input_stamp(root, ("world_summary.json", "world_lore.json", "physiography.json",
                               "codex/_generated", "city_plans/city_plans.json",
                               "codex/characters", os.path.relpath(tag_file(root), root), "divisions.json", "lore_overrides.json",
                               "world_config.json", "world_features.geojson", "transport_source.json",
                               "walls.json", "canals.json", "dams.json", "own_regions.json", "sky_constellations.json",
                               "sky_scenario.json", "world_brief.json", "historical_map.json", "calendar_eras.json",
                               "underworld_edits.json",
                               *(_region_peoples_file(*face) for face in (home, _back_home(root)) if face)))
    from .city_world import index_stamp as _city_stamp
    stamp = (stamp, _city_stamp(root))
    with _INDEX_LOCK:
        cached = _INDEX_CACHE.get(root)
        if cached and cached[0] == stamp:
            _INDEX_CACHE.move_to_end(root)
            return cached[1]
    world = _World(root)
    entries: List[Dict[str, Any]] = []
    names = world.names
    summary = world.summary
    realm_names = names.get("realms") or {}
    demonyms = names.get("demonyms") or {}

    entries.append(_entry("world", "world", world.world_name,
                          "the world, its sky and its calendar" if world.sheet is not None or world.config.get("world_shape") == "disc"
                          else "the planet, its sky and its calendar"))
    for fid, point in world.extremes.items():
        if point:
            label, subtitle, aliases = _extreme_words(fid, point)
            entries.append(_entry("extremes", fid, label, subtitle, point["lat"], point["lon"],
                                  aliases=aliases))

    for row in world.settlements:
        data = row["data"]
        realm_fid = world.settlement_realms.get(row["id"])
        realm = realm_names.get(realm_fid) if realm_fid else None
        pieces = [_said(row["tier"])]
        if realm:
            pieces.append(str(realm))
        if data.get("biome"):
            pieces.append(_word(data["biome"]))
        subtitle = Joined(pieces, " · ")
        etym = (world.etymology.get("cities") or {}).get(row["id"]) or {}
        entry = _entry(
            "cities", row["id"], row["name"], str(subtitle), row["lat"], row["lon"],
            world.page_for("cities", row["name"]),
            aliases=[etym.get("exonym") or "", str(data.get("kind") or ""),
                     world.settlement_faiths.get(row["id"], ""),
                     # Found by what a neighbour calls it, too.
                     *(item["name"] for item in world.borrowed_names(etym, row["name"]))])
        entry["rank"] = 0 if row["tier"] == "Capital" else 1 if row["tier"] == "Regional centre" else 2
        # The tier and the biome in the reader's language, as the realm's
        # line below: the index keeps the English search reads.
        entry["i18n"] = {"subtitle": subtitle.message()}
        entries.append(entry)

    # A region world's front page picks its realms from those the region
    # holds, not the hidden planet's (QA116S turn 3).
    from .region_worlds import present_host_realms
    held = present_host_realms(root) if home else None
    for fid, name in realm_names.items():
        lore = world.lore_realm_by_fid.get(str(fid)) or {}
        pieces = [_government(lore.get("government_type"), lore) or Text("Realm")]
        if lore.get("capital"):
            pieces.append(Text("capital {name}", name=lore["capital"]))
        seat = (lore.get("provenance") or {}).get("seat") or {}
        if seat.get("lat") is None or seat.get("lon") is None:
            # Older worlds record the realm and its seat separately, without provenance.
            seat = (world.settlements_by_name.get(str(lore.get("capital") or "").casefold())
                    or world.settlements_by_id.get(str(fid)) or {})
        subtitle = Joined(pieces, " · ")
        entry = _entry(
            "realms", str(fid), str(name), str(subtitle), seat.get("lat"), seat.get("lon"),
            world.page_for("realms", str(name)),
            aliases=[str(demonyms.get(fid) or ""), str(lore.get("culture_name") or ""),
                     *(item["name"] for item in world.borrowed_names(
                         (world.etymology.get("realms") or {}).get(str(fid)) or {}, str(name)))])
        if lore.get("id"):
            entry["lore_id"] = lore["id"]
        if held is not None:
            entry["in_region"] = str(fid) in held
        # The line stays English in the index (search reads it); the reader
        # sees it in their language from its message (world/ui_text.py).
        entry["i18n"] = {"subtitle": subtitle.message()}
        entries.append(entry)

    for row in _divisions(world):
        label = row.get("label") or {}
        entry = _entry("divisions", str(row["id"]), str(row.get("name") or row["id"]), _division_subtitle(row),
                       label.get("lat"), label.get("lon"), aliases=[str(row.get("seat") or "")])
        entry["rank"] = int(row.get("level") or 1)
        entries.append(entry)

    from .lore import culture_way
    for culture in world.lore_cultures:
        hearth = world.settlements_by_name.get(str(culture.get("primary_hearth") or "").casefold())
        where = hearth or culture.get("centre") or {}
        entries.append(_entry(
            "cultures", str(culture.get("id")), str(culture.get("name") or culture.get("id")),
            # The generator's word for the people is said in the reader's language.
            culture_way(culture.get("archetype"), _status_of(culture, "archetype"))
            or str(culture.get("way_of_life") or "") or culture_way(culture.get("environment")) or "culture",
            where.get("lat"), where.get("lon"),
            world.page_for("cultures", str(culture.get("name") or "")),
            aliases=[str(culture.get("demonym") or "")]))

    for faith in _faiths(world):
        centre = faith.get("centre") or next(
            (site for site in _faith_sites(world, faith) if site.get("lat") is not None), None) or {}
        entry = _entry(
            "religions", str(faith["id"]), str(faith["name"]), _faith_subtitle(faith),
            centre.get("lat"), centre.get("lon"), world.page_for("root", "Religions"),
            aliases=[str(faith.get("deity") or "")])
        # An unanswered question reads as one in the index and on hover, as
        # its own page heads it.
        if not _faith_written(faith):
            entry["kind_label"] = FAITH_QUESTION_LABEL
        entries.append(entry)

    from .culture_tree import hidden_language_ids
    hidden_tongues = hidden_language_ids(world.dir)
    for key, tongue in (names.get("tongues") or {}).items():
        if not isinstance(tongue, Mapping) or str(key) in hidden_tongues:
            continue
        entries.append(_entry(
            "tongues", str(key), _tongue_name(names, str(key)), str(tongue.get("blurb") or "tongue"),
            page=world.page_for("root", "Tongues"),
            aliases=list(tongue.get("hearth_names") or [])))

    entries.extend(_land_entries(world))

    for row in summary.get("built_islands") or []:
        if not isinstance(row, Mapping) or not row.get("id"):
            continue
        entries.append(_entry(
            "built", str(row["id"]), str(row.get("name") or "Built island"),
            f"built island · {_km2(row.get('area_km2'))} · {_m(row.get('height_m'))} above the sea",
            row.get("lat"), row.get("lon"), aliases=["built island", "built ground"]))

    biome_areas = {str(row.get("biome")): _num(row.get("area_km2"))
                   for row in (summary.get("biome_areas") or []) if isinstance(row, Mapping)}
    try:
        from .biomes import BIOME_NAMES
    except ImportError:  # pragma: no cover
        BIOME_NAMES = []
    for index, biome in enumerate(BIOME_NAMES):
        area = biome_areas.get(biome)
        if area is None:
            continue
        entries.append(_entry("biomes", str(index), biome, _km2(area)))

    from .species_ranges import GROUP_LABELS as SPECIES_GROUPS, catalogue_rows
    for row in catalogue_rows(root):
        entries.append(_entry("species", row["id"], row["name"], SPECIES_GROUPS[row["group"]],
                              aliases=(row["note"], *row.get("uses", ()))))

    entries.extend(_water_entries(world))

    try:
        from .underworld import world_underworld
        underworld_records = world_underworld(world_dir, write_cache=write_cache)[0]
    except (OSError, ValueError, KeyError, TypeError):
        underworld_records = {}
    portals = {str(row["source_id"]): row
               for row in underworld_records.get("portals") or []
               if row.get("source_id") is not None
               and (row.get("source") == "geosite"
                    or (row.get("source") == "author" and row.get("kind") != "mine"))}
    removed_portals = (underworld_records.get("underworld_edits") or {}).get("removed_portals") or []
    removed_sources = {str(row["source_id"]) for row in removed_portals
                       if row.get("source_id") is not None and row.get("kind") != "mine"}
    entries.extend(_geosite_entries(world_dir, write_cache=write_cache, portals=portals,
                                    removed=removed_sources))

    # What lies under the world (world/underworld.py): its caverns, seas,
    # rivers and mine shafts. The portals that are surface geosites keep
    # their own entries above, whose pages say where they lead down; the
    # author's own portals add an entry of their own.
    for row in _underworld_rows(world_dir, write_cache=write_cache, records=underworld_records):
        entry = _entry("underworld", str(row["id"]), str(row["name"]), _underworld_subtitle(row),
                       row.get("lat"), row.get("lon"),
                       aliases=("underworld", "underground", *_UNDERWORLD_WORDS.get(row["kind"], ())))
        entry["feature_kind"] = row["kind"]
        entries.append(entry)

    # The walls the author drew (world/walls.py), found by name or by kind.
    from .walls import saved_walls
    for row in saved_walls(world_dir):
        lat, lon = _wall_middle(row)
        entries.append(_entry("walls", str(row["edit_id"]), str(row["name"]), _wall_subtitle(row),
                              lat, lon, aliases=(str(row.get("kind_label") or ""), "wall")))

    # Canals, dams and reservoirs built by the author (world/canals.py, world/dams.py).
    from .canals import saved_canals
    from .dams import saved_dams
    for row in saved_canals(world_dir):
        lat, lon = _wall_middle(row)
        eid = str(row.get("edit_id") or row.get("id") or "")
        if not eid:
            continue
        sub = f"canal · {_km(row.get('length_km'))}"
        if row.get("km_saved_most"):
            sub += f" · saves up to {_km(row['km_saved_most'])}"
        entries.append(_entry("waterworks", f"canal:{eid}", str(row.get("name") or "Canal"), sub,
                              lat, lon, aliases=("canal", "ship canal", "waterworks")))
    for row in saved_dams(world_dir):
        lat, lon = _wall_middle(row)
        eid = str(row.get("edit_id") or row.get("id") or "")
        if not eid:
            continue
        sub = f"dam · crest {_m(row.get('crest_m'))}" if row.get("crest_m") is not None else "dam"
        if row.get("area_km2"):
            sub += f" · {_km2(row['area_km2'])} reservoir"
        entries.append(_entry("waterworks", f"dam:{eid}", str(row.get("name") or "Dam"), sub,
                              lat, lon, aliases=("dam", "waterworks")))
        if row.get("status") == "applied" and row.get("area_km2"):
            res_name = str(row.get("reservoir_name") or f"{row.get('name') or 'Dam'} Reservoir")
            res_sub = f"reservoir · {_km2(row.get('area_km2'))}"
            if row.get("volume_km3") is not None:
                res_sub += f" · {row['volume_km3']} km³"
            entries.append(_entry("waterworks", f"reservoir:{eid}", res_name, res_sub,
                                  lat, lon, aliases=("reservoir", "lake", "waterworks", str(row.get("name") or ""))))

    # A region world's own places and divisions (world/region_peoples.py).
    entries.extend(_region_entries(root))
    # What the author's cities name, under their settlements.
    homes = {e['id']: e for e in entries if e['kind'] == 'cities'}
    entries.extend(_city_entries(world, homes))
    # The constellations and the night sky's own page.
    entries.extend(_sky_entries(world))

    # Author-made characters: their pages in codex/characters.
    try:
        from .manuscript.characters import list_characters
        for person in list_characters(world_dir):
            fields = person.get("fields") or {}
            bits = [fields.get("role"), fields.get("home"), fields.get("culture")]
            entries.append(_entry("characters", person["id"], person["name"], " · ".join(bit for bit in bits if bit),
                                  None, None, {"path": person["path"]}, person.get("aliases") or ()))
    except Exception:  # noqa: BLE001 - a broken page must not hide the world
        pass

    # The author's tags (world/author_tags.py). Reading them never writes.
    try:
        from .author_tags import attach as attach_tags
        attach_tags(root, entries)
    except Exception:  # noqa: BLE001 - a damaged tag file must not hide the world
        pass

    # A region world's home page reads the region, not its hidden planet
    # (QA116S turn 5): every located host entry says whether it lies in the
    # region's window, and each shelf counts what the region holds.
    region_counts: Optional[Dict[str, int]] = None
    if home:
        from .region_worlds import window_test
        inside = window_test(root)
        region_counts = {}
        for row in entries:
            if inside is not None and "in_region" not in row and row["kind"] not in REGION_OWN_KINDS \
                    and row.get("lat") is not None and row.get("lon") is not None:
                row["in_region"] = inside(row["lat"], row["lon"])
            if row.get("in_region") is not False:
                region_counts[row["kind"]] = region_counts.get(row["kind"], 0) + 1
    kinds = []
    counts: Dict[str, int] = {}
    for row in entries:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
    for kind, label, group in KINDS:
        if counts.get(kind):
            kinds.append({"id": kind, "label": label, "group": group,
                          "group_label": GROUP_LABELS[group], "count": counts[kind],
                          **({"region_count": region_counts.get(kind, 0)} if region_counts is not None else {})})
    index = {
        "schema_version": SCHEMA_VERSION,
        "world": world.world_name,
        "entries": entries,
        "kinds": kinds,
        "groups": [{"id": key, "label": label} for key, label in GROUP_LABELS.items()
                   if any(row["group"] == key for row in entries)],
        "statuses": STATUS_LABELS,
        **({"region": {"picture": f"/api/worlds/{os.path.basename(root)}/region-world/picture"}}
           if home else {}),
    }
    with _INDEX_LOCK:
        _INDEX_CACHE[root] = (stamp, index)
        _INDEX_CACHE.move_to_end(root)
        while len(_INDEX_CACHE) > _INDEX_WORLDS:
            _INDEX_CACHE.popitem(last=False)
    return index


_CARDS_CACHE: Dict[str, Tuple[dict, dict]] = {}


def build_gazetteer_cards(world_dir: str) -> Dict[str, Any]:
    """A pointer card's arms and first facts for every realm, settlement,
    culture and faith, from the saved summary and lore alone.

    A hover card used to wait on the whole dossier, which for a realm reads
    its seat's cell, hazards and storms (about a second the first time).
    These are read once with the index and kept as long as it is."""
    root = os.path.realpath(world_dir)
    from .ring_system import cross_ring_records, is_ring_system, load_system
    if is_ring_system(root):
        system = load_system(root) or {}
        active_id = str(system.get("active_ring_id") or system.get("primary_ring_id") or "")
        merged: Dict[str, Any] = {}
        for ring_entry, sheet_dir in cross_ring_records(root):
            rid = str(ring_entry["id"])
            rname = str(ring_entry.get("name") or rid)
            sub_cards = (build_gazetteer_cards(sheet_dir) or {}).get("cards") or {}
            for eid, card in sub_cards.items():
                tagged = dict(card, ring_id=rid, ring_name=rname)
                merged[f"ring:{rid}:{eid}"] = tagged
                if rid == active_id:
                    merged[eid] = tagged
        return {"schema_version": SCHEMA_VERSION, "cards": merged}
    index = build_gazetteer_index(root)
    cached = _CARDS_CACHE.get(root)
    if cached and cached[0] is index:
        return cached[1]
    world = _World(root)
    cards: Dict[str, Dict[str, Any]] = {}
    realm_names = world.names.get("realms") or {}
    arms_by_id = {str(row.get("id")): row for row in world.summary.get("arms") or [] if isinstance(row, Mapping)}
    for fid, name in realm_names.items():
        lore = world.lore_realm_by_fid.get(str(fid)) or {}
        facts = []
        if lore.get("government_type"):
            facts.append(_fact(Text("Government"), _government(lore["government_type"], lore), DERIVED))
        if lore.get("capital"):
            facts.append(_fact(Text("Capital"), str(lore["capital"]), DERIVED))
        if _num(lore.get("territory_share_pct")) is not None:
            facts.append(_fact(Text("Territory"), Text("{share}% of {basis}", share=_fmt(lore.get("territory_share_pct"), 1),
                                                       basis=_said(LAND_BASIS)), DERIVED))
        if lore.get("culture_name"):
            facts.append(_fact(Text("People"), str(lore["culture_name"]), DERIVED))
        arms = arms_by_id.get(str(lore.get("id")))
        drawn = arms and os.path.isfile(os.path.join(root, str(arms.get("path") or "")))
        cards[f"realms:{fid}"] = {"arms": arms["path"] if drawn else None, "facts": facts}
    from .city_world import map_marks
    built = map_marks(root)
    for row in world.settlements:
        data = row["data"]
        facts = []
        city = built.get(str(row["id"]))
        if city:
            # A town the author built: the people its city holds, the figure its
            # dossier, the maps and the city builder give.
            facts.append(_fact(Text("Population"), Text("{count} people", count=_fmt(city["people"])), AUTHORED))
        elif _num(data.get("population")):
            facts.append(_fact(Text("Population"), Text("{count} people", count=_fmt(data["population"])), MODELLED))
        if _num(data.get("elevation_m")) is not None:
            facts.append(_fact(Text("Elevation"), _m(data["elevation_m"])))
        cards[f"cities:{row['id']}"] = {"arms": None, "facts": facts}
    for culture in world.lore_cultures:
        facts = [_fact(label, _clean_markdown_links(culture[key]), _status_of(culture, key))
                 for key, label in (("demonym", Text("One of them")), ("way_of_life", Text("Way of life")),
                                    ("philosophy", Text("Outlook"))) if culture.get(key)]
        cards[f"cultures:{culture.get('id')}"] = {"arms": None, "facts": facts}
    for faith in _faiths(world):
        realms = [str(realm_names[fid]) for fid in _faith_realm_fids(world, faith)]
        facts = []
        if realms:
            facts.append(_fact(Text("Followed in") if _faith_written(faith) else Text("Asked of"),
                               ", ".join(realms), DERIVED))
        sites = [site["name"] for site in _faith_sites(world, faith)]
        if sites:
            facts.append(_fact(Text("Holy site"), ", ".join(sites), DERIVED))
        if faith.get("primary_doctrine"):
            facts.append(_fact(Text("Doctrine"), str(faith["primary_doctrine"]), AUTHORED))
        cards[f"religions:{faith['id']}"] = {"arms": None, "facts": facts}
    out = {"schema_version": SCHEMA_VERSION, "cards": cards}
    _CARDS_CACHE[root] = (index, out)
    return out


def _grid_shape(world: _World) -> Tuple[int, int]:
    return world.grid_shape


def _rowcol_latlon(row: Any, col: Any, height: int, width: int
                   ) -> Tuple[Optional[float], Optional[float]]:
    r, c = _num(row), _num(col)
    if r is None or c is None or not height or not width:
        return None, None
    return 90.0 - (r + 0.5) * 180.0 / height, -180.0 + (c + 0.5) * 360.0 / width


def search_gazetteer(index: Mapping[str, Any], query: str = "", kind: str = "",
                     group: str = "", limit: int = 40) -> Dict[str, Any]:
    """Prefix matches first, then anywhere in the name, then in the subtitle."""
    needle = str(query or "").strip().casefold()
    rows = []
    for row in index.get("entries") or []:
        if kind and row.get("kind") != kind:
            continue
        if group and row.get("group") != group:
            continue
        name = str(row.get("name") or "").casefold()
        if not needle:
            score = 3
        elif name.startswith(needle):
            score = 0
        elif needle in name:
            score = 1
        elif needle in str(row.get("search") or "").casefold():
            score = 2
        else:
            continue
        rows.append((score, row))
    rows.sort(key=lambda item: (item[0], KIND_RANK.get(item[1].get("kind"), 5),
                                item[1].get("rank", 0), item[1]["name"].casefold()))
    limit = max(1, min(int(limit or 40), 400))
    return {
        "schema_version": SCHEMA_VERSION,
        "query": query, "kind": kind, "group": group,
        "total": len(rows),
        "entries": [row for _score, row in rows[:limit]],
        "truncated": len(rows) > limit,
    }


# --------------------------------------------------------------------------
# Shared dossier pieces
# --------------------------------------------------------------------------

def _resolve_entry(world: _World, entry_id: str) -> Tuple[str, str]:
    text = str(entry_id or "").strip()
    if ":" not in text:
        raise KeyError("A gazetteer id looks like kind:feature, for example cities:C1")
    kind, fid = text.split(":", 1)
    if kind not in KIND_LABELS:
        raise KeyError(f"Unknown gazetteer kind {kind!r}")
    if not fid or "/" in fid or ".." in fid:
        raise KeyError("Invalid gazetteer feature id")
    return kind, fid


def _name_section(world: _World, bucket: str, fid: str, name: str) -> Tuple[Optional[dict], dict]:
    """The etymology, sound and registry record behind one name."""
    record = (world.etymology.get(bucket) or {}).get(fid) or {}
    registry = world.registry.get(f"{bucket}:{fid}") or {}
    facts = []
    # The roots and the sound belong to the generated word; a renamed place
    # would otherwise be "said" as, and "mean", a name it no longer has.
    renamed = bool(record.get("renamed"))
    pronunciation = {
        "say": None if renamed else record.get("say") or registry.get("pronunciation"),
        "ipa": None if renamed else record.get("ipa"),
        "gloss": record.get("gloss") or registry.get("gloss"),
        "language": record.get("lang") or registry.get("language"),
        "roots": [] if renamed else [
            dict(form=r.get("form"), meaning=r.get("meaning"))
            for r in (record.get("roots") or []) if isinstance(r, Mapping) and r.get("form")],
        # A renamed place's generated name is not what outsiders call it.
        "exonym": None if renamed and record.get("exonym") == record.get("name")
        else record.get("exonym"),
        # What each other tongue of the world calls it (world/borrowing.py).
        "borrowed": world.borrowed_names(record, name),
        "status": registry.get("status"),
    }
    if pronunciation["say"]:
        facts.append(_fact(Text("Said"), " · ".join(x for x in (pronunciation["say"], pronunciation["ipa"]) if x), DERIVED))
    meaning_source = record.get("meaning_source") or registry.get("meaning_source")
    if pronunciation["gloss"]:
        facts.append(_fact(Text("The name means"), pronunciation["gloss"],
                           AUTHORED if meaning_source == "author" else DERIVED))
    elif meaning_source == "unrecorded":
        facts.append(_fact(Text("The name means"), Text("not recorded"), DERIVED,
                           Text("add one in the Naming studio or Names and descriptions")))
    if pronunciation["roots"]:
        facts.append(_fact(Text("Roots"), " + ".join(f"{r['form']} “{r['meaning']}”" for r in pronunciation["roots"]), DERIVED))
    if pronunciation["language"]:
        facts.append(_fact(Text("Tongue"), _tongue_name(world.names, pronunciation["language"]), DERIVED))
    if pronunciation["borrowed"]:
        facts.append(_fact(Text("In other tongues"),
                           " · ".join(f"{row['label']}: {row['name']}" for row in pronunciation["borrowed"]),
                           DERIVED, Text("the name as each tongue's own sounds say it")))
    elif pronunciation["exonym"] and str(pronunciation["exonym"]).casefold() not in (
            name.casefold(), str(record.get("stem") or "").casefold()):
        facts.append(_fact(Text("Outsiders call it"), pronunciation["exonym"], DERIVED))
    generated_as = None
    if registry.get("generated") and registry.get("canonical") not in (None, registry["generated"]):
        generated_as = registry["generated"]
    elif renamed and record.get("name") and record["name"] != name:
        generated_as = record["name"]
    if generated_as:
        old_meaning = record.get("generated_gloss")
        facts.append(_fact(Text("Generated as"), generated_as, DERIVED,
                           Text("renamed by the author; the canonical name is the one shown. It meant “{meaning}”",
                                meaning=old_meaning) if old_meaning
                           else Text("renamed by the author; the canonical name is the one shown")))
    alternatives = [alt.get("name") for alt in (registry.get("alternatives") or [])
                    if isinstance(alt, Mapping) and alt.get("name")]
    if alternatives:
        facts.append(_fact(Text("Names it nearly had"), ", ".join(alternatives[:6]), DERIVED,
                           Text("spare names in the same tongue, handy for streets, ships, or families")))
    conflicts = [f"{c.get('name')} ({c.get('severity')})" for c in (registry.get("conflicts") or [])
                 if isinstance(c, Mapping) and c.get("name")]
    if conflicts:
        facts.append(_fact(Text("Sounds like"), ", ".join(conflicts[:5]), DERIVED,
                           Text("names a reader could confuse with this one")))
    return _section("name", Text("The name"), facts), pronunciation


def _lexicon(world: _World, language: str, limit: int = 48) -> List[dict]:
    """Roots seen in this tongue's place names, with their meanings."""
    if not language:
        return []
    seen: Dict[str, str] = {}
    for bucket in world.etymology.values():
        if not isinstance(bucket, Mapping):
            continue
        for record in bucket.values():
            if not isinstance(record, Mapping) or record.get("lang") != language:
                continue
            for root in record.get("roots") or []:
                if isinstance(root, Mapping) and root.get("form") and root.get("meaning"):
                    seen.setdefault(str(root["form"]), str(root["meaning"]))
    rows = sorted(seen.items(), key=lambda item: item[0].casefold())
    return [{"form": form, "meaning": meaning} for form, meaning in rows[:limit]]


def _person_names(world: _World, language: str, count: int = 8) -> Tuple[List[dict], str]:
    """Given names this tongue would give a character, and the tongue's name.

    Built the way the world builds its people's names (blood, rank and the
    sacred), from the tongue's own roots, the same every time for this world;
    names a character page or a place already has are passed over."""
    from .names import Language, _stable_hash, family_label, installed_tongues
    from .tongues import specs_from_world_dir
    import numpy as np
    taken = {str(value).casefold() for bucket in world.names.values() if isinstance(bucket, Mapping)
             for value in bucket.values() if isinstance(value, str)}
    try:
        from .manuscript.characters import list_characters
        taken |= {str(row.get("name") or "").casefold() for row in list_characters(world.dir)}
    except Exception:  # noqa: BLE001 - a world with no character pages yet
        pass
    seed = _stable_hash(("character-names", language, str(world.config.get("seed") or ""))) % (2 ** 31)
    rows: List[dict] = []
    with installed_tongues(specs_from_world_dir(world.dir)):
        try:
            speaker = Language(language, seed)
        except KeyError:
            return [], ""
        label = str(family_label(language))
        for index in range(count * 4):
            made = speaker.compose(np.random.default_rng(seed + index * 7919), "person")
            name = str(made.get("name") or "")
            if not name or name.casefold() in taken:
                continue
            taken.add(name.casefold())
            rows.append({"name": name, "say": made.get("say") or "",
                         "meaning": " + ".join(str(root.get("meaning") or "") for root in made.get("roots") or []
                                               if root.get("meaning"))})
            if len(rows) >= count:
                break
    return rows, label


def _person_names_by_form(world: _World, language: str, shown: Sequence[Mapping[str, Any]],
                          count: int = 4) -> Optional[dict]:
    """A few given names in each of the tongue's forms (world/given_forms.py),
    with the endings each form takes, or that it makes no distinction:
    ``{"marks", "endings": {form: [...]}, "names": {form: [...]}}``. Names
    the world, its character pages or the page's other names hold are
    passed over."""
    from .given_forms import FORMS, family_forms, samples
    from .names import family_specs, installed_tongues
    from .tongues import specs_from_world_dir
    taken = {str(value).casefold() for bucket in world.names.values() if isinstance(bucket, Mapping)
             for value in bucket.values() if isinstance(value, str)}
    taken |= {str(row.get("name") or "").casefold() for row in shown}
    try:
        from .manuscript.characters import list_characters
        taken |= {str(row.get("name") or "").casefold() for row in list_characters(world.dir)}
    except Exception:  # noqa: BLE001 - a world with no character pages yet
        pass
    with installed_tongues(specs_from_world_dir(world.dir)):
        spec = family_specs().get(language)
        if not spec:
            return None
        made = samples(language, spec, seed=int(world.config.get("seed") or 0), count=count, taken=taken,
                       override=family_forms(world.dir).get(language))
    forms = made["forms"]
    if not forms.get("marks"):
        return {"marks": False, "endings": {}, "names": {}}
    return {"marks": True, "endings": {form: list(forms.get(form) or []) for form in FORMS},
            "names": {form: made["names"].get(form) or [] for form in FORMS}}


def _tongue_name(names: Mapping[str, Any], language: str) -> str:
    """A tongue as its page is titled: the author's name for one they
    defined ("Low Ostrevic", not "Tongue:Low-Ostrevic")."""
    meta = (names.get("tongues") or {}).get(language)
    if isinstance(meta, Mapping) and meta.get("label"):
        return str(meta["label"])
    return str(language).title()


def _tongue_spec(world: _World, language: str) -> Optional[Mapping[str, Any]]:
    """The tongue as the generator spells it now, the Lexicon's changes in."""
    return world.tongue_specs.get(language)


def _name_build_section(world: _World, bucket: str, fid: str,
                        lat: Any = None, lon: Any = None) -> Optional[dict]:
    """How the name was built (world/name_explainer.py): its tongue and the
    dialect of the hearth nearest the place, each root and where it came
    from, and how the roots were put together."""
    from .name_explainer import dialect_near, explain
    record = (world.etymology.get(bucket) or {}).get(fid) or {}
    if not isinstance(record, Mapping) or not record.get("lang") or record.get("renamed"):
        return None
    lang = str(record["lang"])
    positions = {sid: (row["lat"], row["lon"]) for sid, row in world.settlements_by_id.items()
                 if _num(row.get("lat")) is not None and _num(row.get("lon")) is not None}
    intent = world.names.get("language_intent") or {}
    near = dialect_near(intent.get("assignments") if isinstance(intent, Mapping) else None,
                        positions, lang, _num(lat), _num(lon),
                        world.km)
    dialect = None
    if near and world.settlements_by_id.get(near["hearth_id"]):
        dialect = {"hearth": world.settlements_by_id[near["hearth_id"]]["name"],
                   "loan_from": near.get("loan_from")}
    steps = explain(record, world.tongue_specs.get(lang), world.tongue_specs, dialect)
    return _section("name_built", Text("How the name was built"), items=steps, status=DERIVED)


def _sound_change_sentences(raw: Any) -> List[Any]:
    """A daughter tongue's sound changes in plain sentences
    (world/sound_changes.py describe), each a message: "a vowel" is said in
    the reader's language, the letters as written."""
    from . import sound_changes
    from .ui_text import Joined
    rules, _notes = sound_changes.parse(raw)
    out: List[Any] = []
    for row in sound_changes.describe(rules):
        values: Dict[str, Any] = dict(row["values"])
        for side, pieces in (row.get("sides") or {}).items():
            values[side] = Joined([Text(piece) if piece in sound_changes.SIDE_WORDS.values() else piece
                                   for piece in pieces], " + ")
        out.append(Text(row["text"], **values))
    return out


def _phrasebook_section(spec: Mapping[str, Any], language: str,
                        tongue: Mapping[str, Any], specs: Mapping[str, Any]) -> Optional[dict]:
    """The tongue's phrasebook (world/phrasebook.py): each phrase in the
    reader's language beside what is said, word for word beneath it. The
    place phrases name the tongue's first hearth."""
    from .phrasebook import phrasebook
    hearths = [str(name) for name in tongue.get("hearth_names") or [] if name]
    place = hearths[0] if hearths else ""
    book = phrasebook(spec, language, place, specs)
    facts = [_fact(Text(row["key"], place=place), row["phrase"], SUGGESTION, row["gloss"])
             for row in book["phrases"]]
    return _section("phrasebook", Text("Phrasebook"), facts)


def _tongue_figures(world: _World, language: str, tongue: Mapping[str, Any]) -> List[dict]:
    """The pictures a tongue's page shows (GET tongues/figure): a script for
    flavour, and the family of tongues when it has kin or neighbours."""
    label = str(tongue.get("label") or language.split(":")[-1].title())
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or "tongue"
    rows = [{"kind": "script", "tongue": language, "file": f"{slug}-script.svg", "label": label,
             "title": Text("A script for {tongue}", tongue=label),
             "note": Text("An invented script for flavour, one sign for each of the tongue's sounds.")}]
    spoken = world.names.get("tongues") or {}
    if tongue.get("parent") or tongue.get("loans") or len(spoken) > 1:
        rows.append({"kind": "tree", "tongue": language, "file": "family-of-tongues.svg",
                     "title": Text("The family of tongues"),
                     "note": Text("Who descends from whom, and who borrows words from whom.")})
    return rows


def _polar_line_note(biome: str, warmest: Optional[float]) -> str:
    """Where the biome map and the cell's own warmest month fall on opposite
    sides of the polar line, say so: tundra an author's biome guide or edit
    drew on warmer ground (the simulation's smoothing no longer crosses the
    line, but worlds saved before that rule can), or alpine rock, bog or
    marsh where no month reaches 10 °C. A settlement there is read as too
    cold to farm either way (civilization.too_cold_to_farm), and the dossier
    says why."""
    from .civilization import POLAR_WARMEST_C, too_cold_to_farm
    if warmest is None:
        return ""
    polar = too_cold_to_farm(None, biome)
    if polar and warmest >= POLAR_WARMEST_C:
        return Text("drawn as {biome}, though this cell's own warmest month, {warmest}, is past the "
                    "{line} °C polar line; a settlement here is read as too cold to farm",
                    biome=_lower_word(biome), warmest=_c(warmest), line=Figure(POLAR_WARMEST_C, ".0f"))
    if not polar and warmest < POLAR_WARMEST_C:
        return Text("no month here reaches {line} °C (warmest {warmest}): "
                    "a settlement here is read as too cold to farm",
                    line=Figure(POLAR_WARMEST_C, ".0f"), warmest=_c(warmest))
    return ""


def _climate_sections(world: _World, cell: Optional[dict], lat: Any, lon: Any,
                      fallback: Optional[Mapping[str, Any]] = None) -> List[dict]:
    """Climate, seasons, water and ground at one point, from the saved cell."""
    out: List[dict] = []
    climate = (cell or {}).get("climate") or {}
    hydrology = (cell or {}).get("hydrology") or {}
    surface = (cell or {}).get("surface") or {}
    geology = (cell or {}).get("surface_geology") or {}
    ecology = (cell or {}).get("ecology") or {}
    fallback = fallback or {}

    temp = climate.get("temperature_annual_c", fallback.get("temp_annual_c"))
    cold = climate.get("temperature_coldest_c", fallback.get("temp_coldest_c"))
    warm = climate.get("temperature_warmest_c", fallback.get("temp_warmest_c"))
    rain = climate.get("precipitation_annual_mm", fallback.get("precip_mm"))
    koppen = climate.get("koppen") or {}
    facts = []
    if koppen.get("name"):
        facts.append(_fact(Text("Climate"), Text("{climate} ({code})", climate=koppen["name"], code=koppen.get("code")),
                           DERIVED))
    if temp is not None:
        facts.append(_fact(Text("Mean temperature"), _c(temp)))
    if cold is not None and warm is not None and not world.still_sun:
        facts.append(_fact(Text("Coldest and warmest months"), Text("{low} to {high}", low=_c(cold), high=_c(warm))))
    if rain is not None:
        facts.append(_fact(Text("Rain a year"), _mm(rain)))
    ocean_mm = climate.get("precipitation_ocean_source_mm")
    recycled_mm = climate.get("precipitation_recycled_source_mm")
    if ocean_mm is not None and recycled_mm is not None and _num(rain):
        facts.append(_fact(Text("Where the rain comes from"),
                           Text("{sea} off the sea, {land} breathed out by the land",
                                sea=_pct(_num(ocean_mm) / _num(rain)), land=_pct(_num(recycled_mm) / _num(rain))),
                           DERIVED))
    wind_from = _compass_from(climate.get("wind_east"), climate.get("wind_north"))
    if wind_from:
        speeds = _seasonal_wind_speeds(world, lat, lon, cell)
        annual = _num(climate.get("wind_speed"))
        if speeds and annual is not None and annual < 0.5 * (sum(speeds) / len(speeds)):
            facts.append(_fact(Text("Prevailing wind"), Text(
                "from the {direction} on balance, but it turns with the seasons: {low}–{high} m/s in each "
                "season, {annual} m/s averaged over the year", direction=wind_from, low=_fmt(min(speeds), 1),
                high=_fmt(max(speeds), 1), annual=_fmt(annual, 1)), DERIVED))
        elif speeds and _fmt(min(speeds), 1) != _fmt(max(speeds), 1):
            facts.append(_fact(Text("Prevailing wind"), Text(
                "from the {direction}; {low}–{high} m/s through the seasons", direction=wind_from,
                low=_fmt(min(speeds), 1), high=_fmt(max(speeds), 1))))
        else:
            facts.append(_fact(Text("Prevailing wind"), Text(
                "from the {direction} at {speed} m/s", direction=wind_from, speed=_fmt(climate.get("wind_speed"), 1))))
    aridity = ecology.get("aridity_index", fallback.get("aridity"))
    if aridity is not None:
        number = _num(aridity)
        index = _fmt(aridity, 2)
        word = ((Text("{index} (arid)", index=index) if number < 0.5
                 else Text("{index} (dry)", index=index) if number < 1.0
                 else Text("{index} (humid)", index=index) if number < 2.0
                 else Text("{index} (wet)", index=index)) if number is not None else f"{index} ()")
        facts.append(_fact(Text("Aridity index"), word, DERIVED))
    if _num(climate.get("ice_fraction")):
        facts.append(_fact(Text("Ice cover"), _pct(climate.get("ice_fraction"))))
    # The hazard maps' reading at this place (world/hazard_maps.py).
    hazards = (cell or {}).get("hazards") or {}
    for key, label in (("seismic", Text("Earthquake hazard")), ("tsunami", Text("Tsunami")),
                       ("snow", Text("Snow")), ("monsoon", Text("Monsoon")),
                       ("cyclones", Text("Tropical cyclones")),
                       ("storms", Text("Frequent storms"))):
        if hazards.get(key):
            facts.append(_fact(label, hazards[key] if isinstance(hazards[key], str) else str(hazards[key]), DERIVED))
    ground = climate.get("ground") or {}
    summer = ground.get("summer") or {}
    warmest = ground.get("warmest") or {}
    if ground.get("mode") == "fixed" and warmest.get("clear_c") is not None:
        # A star that never moves: one steady ground (world/fixed_light_ground.py).
        values = dict(ground=ground.get("label"), clear=_fmt(warmest["clear_c"], 0),
                      cloud=_fmt(warmest.get("overcast_c"), 0), underfoot=ground.get("underfoot"))
        if ground.get("described") and warmest.get("ordinary_clear_c") is not None:
            text = Text("{ground}: about {clear} °C under clear skies and {cloud} °C under cloud, day and night "
                        "alike (ordinary desert ground here: {ordinary} °C); {underfoot}",
                        ordinary=_fmt(warmest["ordinary_clear_c"], 0), **values)
        else:
            text = Text("{ground}: about {clear} °C under clear skies and {cloud} °C under cloud, day and night "
                        "alike; {underfoot}", **values)
        facts.append(_fact(Text("Ground underfoot"), text, DERIVED))
    elif summer.get("midday_c") is not None:
        # Open, dry ground by day and night (world/desert_ground.py).
        values = dict(ground=ground.get("label"), midday=_fmt(summer["midday_c"], 0),
                      dawn=_fmt(summer.get("predawn_c"), 0), underfoot=ground.get("underfoot"))
        if ground.get("described") and summer.get("ordinary_midday_c") is not None:
            text = Text("{ground}: about {midday} °C at midday in summer, {dawn} °C before dawn (ordinary desert "
                        "ground here: {ordinary} °C at midday); {underfoot}",
                        ordinary=_fmt(summer["ordinary_midday_c"], 0), **values)
        else:
            text = Text("{ground}: about {midday} °C at midday in summer, {dawn} °C before dawn; {underfoot}",
                        **values)
        facts.append(_fact(Text("Ground underfoot"), text, DERIVED))
    elif (climate.get('ground_status') or {}).get('status') == 'unavailable':
        facts.append(_fact(Text('Ground underfoot'), climate['ground_status']['note'], DERIVED))
    if climate.get("sst_anomaly_c") is not None:
        anomaly = _fmt(climate.get("sst_anomaly_c"), 1)
        if world.disc is not None:
            sst = Text("{anomaly} °C against the norm at this distance from the hub",
                       anomaly=anomaly)
        elif world.sheet is not None:
            sst = Text("{anomaly} °C against the norm of this band of the sheet",
                       anomaly=anomaly)
        else:
            sst = Text("{anomaly} °C against the latitude norm", anomaly=anomaly)
        facts.append(_fact(Text("Sea surface anomaly"), sst, DERIVED))
    current_from = _compass_from(climate.get("current_east"), climate.get("current_north"))
    if current_from:
        facts.append(_fact(Text("Current"), Text(
            "flowing from the {direction}; relative strength {strength} (not a measured speed)",
            direction=current_from, strength=_fmt(climate.get("current_speed"), 2)), DERIVED))
    section = _section("climate", Text("Climate"), facts)
    if section:
        out.append(section)

    # Water
    facts = []
    if hydrology.get("river"):
        width = hydrology.get("bankfull_width_m")
        depth = hydrology.get("bankfull_depth_m")
        regime = hydrology.get("river_regime") or Text("river")
        morphology = hydrology.get("channel_morphology") or ""
        size = dict(width=_m(width), depth=_fmt(depth, 1))
        facts.append(_fact(Text("River here"), Text(
            "{regime}, {form} channel {width} wide and {depth} m deep at bankfull",
            regime=regime, form=morphology, **size) if morphology else Text(
            "{regime} channel {width} wide and {depth} m deep at bankfull", regime=regime, **size)
            if _num(width) is not None and _num(depth) is not None else regime))
        if hydrology.get("channel_form_note"):
            facts.append(_fact(Text("Channel"), hydrology["channel_form_note"]))
        seasonal = hydrology.get("seasonal_discharge_m3s") or {}
        if seasonal:
            peak = max(seasonal, key=lambda key: _num(seasonal[key]) or 0.0)
            low = min(seasonal, key=lambda key: _num(seasonal[key]) or 0.0)
            steady = world.still_sun or _fmt(seasonal[peak]) == _fmt(seasonal[low])
            facts.append(_fact(Text("Flow"), Text(
                "{mean} m³/s all year", mean=_fmt(hydrology.get("mean_discharge_m3s"))) if steady else Text(
                "{mean} m³/s on average; highest in {peak} ({peak_flow} m³/s), lowest in {low} ({low_flow} m³/s)",
                mean=_fmt(hydrology.get("mean_discharge_m3s")), peak=_local_season(peak, lat, world.config),
                peak_flow=_fmt(seasonal[peak]), low=_local_season(low, lat, world.config), low_flow=_fmt(seasonal[low]))))
        if _num(hydrology.get("floodplain_width_km")):
            facts.append(_fact(Text("Floodplain"), Text("{width} km wide", width=_fmt(hydrology.get("floodplain_width_km"), 1)),
                               DERIVED))
    elif _num(hydrology.get("drainage_km2")):
        facts.append(_fact(Text("Catchment above this point"), _km2(hydrology.get("drainage_km2"))))
    if hydrology.get("lake"):
        facts.append(_fact(Text("Lake"), Text("{regime}, {depth} deep", regime=hydrology.get("lake_regime") or Text("lake"),
                                              depth=_m(hydrology.get("lake_depth_m")))))
    if hydrology.get("salt_pan"):
        facts.append(_fact(Text("Ground"), Text("a salt pan: water arrives, and leaves as vapour")))
    scope = hydrology.get("tidal_scope")
    tide = hydrology.get("tidal_range_m")
    if scope in ("ocean", "coastal") and tide is not None:
        tide_range = _fmt(tide, 1)
        facts.append(_fact(Text("Tide"), Text("{range} m range (macrotidal)", range=tide_range) if _num(tide) >= 4
                           else Text("{range} m range (mesotidal)", range=tide_range) if _num(tide) >= 2
                           else Text("{range} m range (microtidal)", range=tide_range)))
        if _num(hydrology.get("intertidal_fraction")):
            facts.append(_fact(Text("Shore that dries at low water"), _pct(hydrology.get("intertidal_fraction")), DERIVED))
    if _num(hydrology.get("snowpack_mm")):
        facts.append(_fact(Text("End-of-year snow storage"), Text("{water} of water held as snow",
                                                                   water=_mm(hydrology.get("snowpack_mm")))))
    if _num(hydrology.get("snow_accumulation_mm_yr")):
        facts.append(_fact(Text("Annual snow accumulation"), Text(
            "{water} water equivalent retained per year; not an annual equilibrium or glacier-age estimate",
            water=_mm(hydrology.get("snow_accumulation_mm_yr")))))
    if _num(hydrology.get("permafrost_fraction")):
        facts.append(_fact(Text("Permafrost"), _pct(hydrology.get("permafrost_fraction"))))
    aquifer = hydrology.get("aquifer") or {}
    if aquifer:
        depth = hydrology.get("depth_to_water_m")
        yield_m3 = aquifer.get("estimated_well_yield_m3_day")
        # The water, then where wells reach it, then what a well gives:
        # clauses said in turn.
        parts: List[Any] = [Text("renewable water") if aquifer.get("renewable") else Text("fossil water")]
        if depth is not None:
            parts.append(Text(", standing at the surface in wet ground") if (_num(depth) or 0.0) < 1.0
                         else Text(", wells reach it at {depth}", depth=_m(depth)))
        if yield_m3 is not None:
            parts.append(Text("; a good well gives about {amount} m³ a day", amount=_fmt(yield_m3)))
        facts.append(_fact(Text("Groundwater"), Joined(parts, ""), DERIVED))
    elif hydrology.get("depth_to_water_m") is not None and cell:
        facts.append(_fact(Text("Groundwater"), Text("no mapped aquifer; wells depend on local seeps"), DERIVED))
    if _num(hydrology.get("runoff_annual_mm")) is not None and cell:
        facts.append(_fact(Text("Runoff"), Text("{water} a year leaves as streams",
                                                water=_mm(hydrology.get("runoff_annual_mm"))), DERIVED))
    section = _section("water", Text("Water"), facts)
    if section:
        out.append(section)

    # Ground
    facts = []
    if surface.get("elevation_m") is not None:
        facts.append(_fact(Text("Elevation"), _m(surface.get("elevation_m"))))
    elif fallback.get("elevation_m") is not None:
        facts.append(_fact(Text("Elevation"), _m(fallback.get("elevation_m"))))
    biome_here = ecology.get("biome") or fallback.get("biome")
    if biome_here:
        facts.append(_fact(Text("Biome"), _word(biome_here), MEASURED, _polar_line_note(str(biome_here), _num(warm))))
    if ecology.get("canopy_fraction") is not None:
        canopy = _num(ecology["canopy_fraction"]) or 0.0
        biome_name = str(ecology.get("biome") or fallback.get("biome") or "")
        open_kind = _OPEN_COUNTRY.get(biome_name)
        if open_kind and canopy > 0.3:
            # The canopy score measures how much tree the climate could hold;
            # the biome says the country is open, so the trees stand in groves
            # and along water rather than as a closed forest.
            words = Text("{share} — well-wooded {country}: trees in groves and along watercourses, "
                         "not a closed forest", share=_pct(canopy), country=_OPEN_COUNTRY_WORDS[open_kind])
        else:
            words = (Text("{share} — closed canopy", share=_pct(canopy)) if canopy > 0.6
                     else Text("{share} — open woodland", share=_pct(canopy)) if canopy > 0.3
                     else Text("{share} — scattered trees", share=_pct(canopy)) if canopy > 0.1
                     else Text("{share} — open ground", share=_pct(canopy)))
        facts.append(_fact(Text("Tree cover"), words, DERIVED))
    natural = (cell or {}).get("natural_region") or {}
    if natural.get("name"):
        facts.append(_fact(Text("Natural region"), _with_label(natural['name'], natural.get('label')), DERIVED))
    wild = ecology.get("biogeographic_realm") or {}
    if wild.get("text"):
        facts.append(_fact(Text("Wild life"), wild["text"], MODELLED,
                           Text("realms of wild life drawn from the sea, mountains and deserts between "
                                "them; an estimate at the scale of continents")))
    if geology.get("soil"):
        fert = _num(geology.get("fertility"))
        values = dict(soil=geology["soil"], fertility=_pct(fert), depth=_fmt(geology.get("soil_depth_m"), 1))
        facts.append(_fact(Text("Soil"), Text("{soil}, rich ({fertility} fertility), {depth} m deep", **values)
                           if fert is not None and fert > 0.7
                           else Text("{soil}, fair ({fertility} fertility), {depth} m deep", **values)
                           if fert is not None and fert > 0.4
                           else Text("{soil}, poor ({fertility} fertility), {depth} m deep", **values)))
        if _num(geology.get("rockiness")) and _num(geology.get("rockiness")) > 0.2:
            facts.append(_fact(Text("Stones"), Text("{share} rocky ground; walls and clearance cairns",
                                                    share=_pct(geology.get("rockiness"))), DERIVED))
    elif fallback.get("soil_fertility") is not None:
        facts.append(_fact(Text("Soil fertility"), _pct(fallback.get("soil_fertility"))))
    if geology.get("bedrock"):
        facts.append(_fact(Text("Bedrock"), geology["bedrock"]))
    boundary = surface.get("boundary") or {}
    if boundary.get("name") and boundary.get("name") != "plate interior" and _num(boundary.get("intensity")):
        facts.append(_fact(Text("Tectonic setting"), Text(
            "{boundary} — earthquakes and, where the rock is volcanic, eruptions belong here",
            boundary=boundary["name"]), DERIVED))
    glacial = (cell or {}).get("glacial_history") or {}
    if _num(glacial.get("legacy_intensity")) and _num(glacial.get("legacy_intensity")) > 0.15:
        facts.append(_fact(Text("Ice age legacy"), Text(
            "ice once lay {thickness} thick here; scoured rock, erratics and about {ponds} ponds per 10,000 km²",
            thickness=_m(glacial.get("maximum_ice_thickness_m")),
            ponds=_fmt(glacial.get("subgrid_lakes_per_10000_km2"))), DERIVED))
    resources = (cell or {}).get("geological_resources") or {}
    if resources.get("primary") and _num(resources.get("prospectivity")):
        potentials = resources.get("potentials") or {}
        ranked = sorted(((k, _num(v) or 0.0) for k, v in potentials.items()), key=lambda kv: -kv[1])
        if not resources.get("primary_id"):
            # No family is strong enough to name the province: the score is
            # the strongest family's, so say which family it belongs to.
            reading = resources.get("interpretation") or Text("not proven reserves")
            facts.append(_fact(Text("Under the ground"), Text(
                "no dominant mapped prospect; the strongest family here is {family} at {share} ({reading})",
                family=ranked[0][0].replace("_", " "), share=_pct(ranked[0][1]), reading=reading)
                if ranked and ranked[0][1] > 0
                else Text("no dominant mapped prospect ({reading})", reading=reading)))
        else:
            facts.append(_fact(Text("Under the ground"), Text(
                "{resource} ({share} prospectivity; {reading})", resource=resources["primary"],
                share=_pct(resources.get("prospectivity")),
                reading=resources.get("interpretation") or Text("not proven reserves"))))
        others = [f"{k.replace('_', ' ')} {_pct(v)}" for k, v in ranked[1:4]
                  if v >= 0.25 and k not in MODERN_PROSPECTS]
        if others:
            facts.append(_fact(Text("Also possible"), ", ".join(others), DERIVED))
    for key, line in MODERN_PROSPECTS.items():
        share = _num((resources.get("potentials") or {}).get(key))
        if share is not None and share >= MODERN_PROSPECT_SHARE:
            facts.append(_fact(Text("Modern prospect"), Text(line, share=_pct(share)), DERIVED))
    fantasy = (cell or {}).get("fantasy") or {}
    if fantasy.get("classification") and _num(fantasy.get("intensity")):
        facts.append(_fact(Text("Magical region"), Text("{kind} at {share} intensity", kind=fantasy["classification"],
                                                        share=_pct(fantasy.get("intensity")))))
    section = _section("ground", Text("Ground"), facts)
    if section:
        out.append(section)
    return out


#: The families a modern-day reader looks for (world/resources.py, the last
#: seven), each with the line its dossier gives where its potential reaches
#: :data:`MODERN_PROSPECT_SHARE`, keyed as the cell inspector names them.
MODERN_PROSPECTS = {
    "uranium": "uranium at {share}: fertile granite, or sandstone and basins its uplands drained into",
    "lithium": "lithium at {share}: brine under dry salt flats, or pegmatite in old granite",
    "rare_earths": "rare earths at {share}: carbonatite and alkaline rock of a rift or mantle plume",
    "bauxite": "bauxite at {share}: aluminium ore in a deep tropical weathering crust",
    "phosphate": "phosphate at {share}: marine beds laid off a cold upwelling coast",
    "diamonds": "diamonds at {share}: kimberlite country on an ancient craton",
    "offshore_oil_and_gas": "offshore oil and gas at {share}: shelf sediment over continental crust",
}
MODERN_PROSPECT_SHARE = 0.35


def _seasonal_wind_speeds(world: _World, lat: Any, lon: Any, cell: Optional[dict]) -> List[float]:
    """The wind speed of each saved season here (m/s).

    The annual wind is the average of the seasons' wind vectors, so where the
    wind turns with the seasons (a monsoon) it cancels to a near calm that no
    season has: how hard the wind blows is read from the seasons.
    """
    if world is None:
        return []
    return [float(row["wind_speed"]) for row in _seasons(world, lat, lon, cell)
            if row.get("wind_speed") is not None]


def _seasons(world: _World, lat: Any, lon: Any, cell: Optional[dict]) -> List[dict]:
    la = _num(lat)
    if la is None:
        return []
    seasonal = world.seasonal(lat, lon)
    if not seasonal:
        return []
    planet = world.summary.get("planet") or {}
    tilt = season_tilt(planet, world.config)
    day_hours = _num(planet.get("day_length_hours")) or _num(world.config.get("day_length_hours")) or 24.0
    rain_total = _num(((cell or {}).get("climate") or {}).get("precipitation_annual_mm"))
    hydrology = (cell or {}).get("hydrology") or {}
    discharge = hydrology.get("seasonal_discharge_m3s") or {}
    runoff = hydrology.get("seasonal_runoff_mm") or {}
    # Fixed light has no axial light seasons: the same stellar height all year
    # wherever the place stands, and calendar phases named as the calendar does.
    from .manuscript.scene_context import fixed_daylight, illumination_for_world
    if getattr(world, "_illumination", None) is None:
        world._illumination = illumination_for_world(world)
    lo = _num(lon)
    sun_la = _sun_latitude(world, la)
    fixed = (fixed_daylight(world._illumination, sun_la, lo, day_hours)
             if lo is not None else None)
    rows = []
    for season in SEASONS:
        values = seasonal.get(season) or {}
        temp = values.get("temperature_c")
        share = values.get("rain_share")
        daylight = (fixed["hours"] if fixed is not None
                    else _daylight_hours(sun_la, SEASON_DECLINATION[season] * tilt, day_hours))
        wind_from = _compass_from(values.get("wind_u"), values.get("wind_v"))
        speed = None
        if values.get("wind_u") is not None and values.get("wind_v") is not None:
            speed = math.hypot(values["wind_u"], values["wind_v"])
        row = {
            "id": season,
            "label": Text(SEASON_LABELS[season]),
            "local_label": _local_season(season, sun_la, world.config)
                           if fixed is None and author_seasons.by_light(world.config) else
                           (SOUTHERN_LABELS[season] if sun_la < 0 and fixed is None
                            else NORTHERN_LABELS[season]),
            "temperature_c": round(temp, 1) if temp is not None else None,
            "rain_share": round(share, 3) if share is not None else None,
            "rain_mm": round(rain_total * share) if (rain_total is not None and share is not None) else None,
            "daylight_hours": round(daylight, 1) if daylight is not None else None,
            "wind_from": wind_from,
            "wind_speed": round(speed, 1) if speed is not None else None,
            "river_m3s": _num(discharge.get(season)),
            "runoff_mm": _num(runoff.get(season)),
        }
        notes = []
        if temp is not None:
            if temp <= -10:
                notes.append(Text("deep cold; rivers and lakes frozen"))
            elif temp <= 0 and fixed is not None:
                # No nights to freeze in: the cold is steady (fixed_light_ground).
                notes.append(Text("frost that does not lift; standing water freezes"))
            elif temp <= 0:
                notes.append(Text("frost most nights; standing water freezes"))
            elif temp >= 30:
                notes.append(Text("heat that stops work at midday"))
        if share is not None:
            if share >= 0.45:
                notes.append(Text("the rainy season"))
            elif share <= 0.1:
                notes.append(Text("the dry season"))
        if fixed is not None:
            notes.append(fixed["note"])
        elif daylight >= day_hours - 0.5:
            notes.append(Text("the sun does not set"))
        elif daylight <= 0.5:
            notes.append(Text("the sun does not rise"))
        elif daylight >= day_hours * 0.7:
            notes.append(Text("long light evenings"))
        elif daylight <= day_hours * 0.3:
            notes.append(Text("short days, long nights"))
        if discharge and _num(discharge.get(season)) is not None:
            peak = max(discharge, key=lambda key: _num(discharge[key]) or 0.0)
            if peak == season and len(set(_num(v) for v in discharge.values())) > 1:
                notes.append(Text("the river runs highest"))
        row["notes"] = notes
        rows.append(row)
    return [_whole_year(rows, rain_total, fixed)] if world.still_sun else rows


def _whole_year(rows: List[dict], rain_total: Optional[float], fixed: Optional[Mapping[str, Any]]) -> dict:
    """The one row of a world without seasons: its saved quarters differ only
    by the solver's rounding, and naming them told a spring that never comes."""
    def mean(key):
        values = [row[key] for row in rows if row[key] is not None]
        return round(sum(values) / len(values), 1) if values else None
    winds = [row["wind_from"] for row in rows if row["wind_from"]]
    notes = [note for note in rows[0]["notes"] if all(note in row["notes"] for row in rows)]
    if fixed is not None and fixed["note"] not in notes:
        notes.append(fixed["note"])
    return {"id": "year", "label": Text("All year"), "local_label": None, "temperature_c": mean("temperature_c"),
            "rain_share": 1.0, "rain_mm": round(rain_total) if rain_total is not None else None,
            "daylight_hours": rows[0]["daylight_hours"],
            "wind_from": max(winds, key=winds.count) if winds else None, "wind_speed": mean("wind_speed"),
            "river_m3s": mean("river_m3s"), "runoff_mm": mean("runoff_mm"), "notes": notes}


def _sun_latitude(world: _World, lat: float) -> float:
    """The latitude whose sun stands over a place: on a disc its climate's,
    not its hidden globe's (world/disc_shape.py climate_lat_deg)."""
    if world.config.get("world_shape") != "disc":
        return lat
    from types import SimpleNamespace
    from .disc_shape import climate_lat_deg
    return float(climate_lat_deg(lat, SimpleNamespace(**world.config)))


def _sky(world: _World, lat: Any, cell: Optional[dict]) -> Optional[dict]:
    planet = world.summary.get("planet") or {}
    cfg = world.config
    calendar = world.calendar
    day_hours = _num(planet.get("day_length_hours")) or _num(cfg.get("day_length_hours"))
    year_days = _num(planet.get("year_length_local_days")) or _num(cfg.get("year_length_days"))
    facts = []
    if day_hours:
        facts.append(_fact(Text("A day"), Text("{hours} hours", hours=_fmt(day_hours, 1)), MEASURED))
    counted = bool((calendar.get("day") or {}).get("per_turn"))
    if year_days:
        facts.append(_fact(Text("A year"), Text(
            "{days} days of 24 hours; turns of the world in it: {turns}",
            days=_fmt(calendar["year"]["days"], 1), turns=_fmt(year_days, 1)) if counted
                           else Text("1 local day") if round(year_days, 1) == 1.0
                           else Text("{days} local days", days=_fmt(year_days)), MEASURED))
    month = (calendar.get("month") or {})
    synodic = _num(month.get("synodic_days"))
    # A moon whose month is a day or two long, under a day that lasts weeks:
    # "1.0 days; 1 in a year", "a week of 1 days" told nothing.
    brief = synodic is not None and synodic < 2.0 and bool(day_hours)
    if synodic:
        facts.append(_fact(Text("A month"), Text(
            "{hours} hours from full moon to full moon", hours=_fmt(synodic * (24.0 if counted else day_hours), 1)) if brief else Text(
            "{days} days from full moon to full moon; {months} in a year",
            days=_fmt(synodic, 1), months=month.get("whole_months_in_a_year")), DERIVED))
    week = calendar.get("week") or {}
    if _num(week.get("whole_days")) and week["whole_days"] > 1:
        facts.append(_fact(Text("A week"), Text("{days} days, the moon quartered", days=week["whole_days"]), DERIVED))
    intercalation = calendar.get("intercalation") or {}
    if intercalation.get("note") and not brief:
        # Without a moon's month nothing drifts; the note says why there are
        # no months at all.
        label = Text("Calendar drift") if month else Text("A month")
        facts.append(_fact(label, intercalation["note"], DERIVED))
    if world.sheet is not None:
        # A flat world's sun, light and pull are its almanac's to say, place by
        # place (world/flat_almanac.py): it has no tilt, moon or tides, and
        # the settings of a planet it was never built with are not its own.
        return _section("sky", Text("Sky and calendar"), facts)
    moon_mass = _num(cfg.get("moon_mass_lunar"))
    moon_distance = _num(cfg.get("moon_distance_km"))
    if moon_mass and moon_distance:
        apparent = (moon_mass ** (1.0 / 3.0)) * 384400.0 / moon_distance
        width = _fmt(apparent, 1)
        looks = (Text("looks enormous in the sky, {width}× the width of Earth's moon", width=width) if apparent >= 2.0
                 else Text("looks large in the sky, {width}× the width of Earth's moon", width=width) if apparent >= 1.3
                 else Text("looks much like Earth's in the sky, {width}× the width of Earth's moon", width=width)
                 if apparent >= 0.8
                 else Text("looks small in the sky, {width}× the width of Earth's moon", width=width))
        facts.append(_fact(Text("The moon"), looks, DERIVED, Text("same density as our moon assumed")))
        if _num(cfg.get("moon_inclination_deg")) is not None:
            facts.append(_fact(Text("Eclipses"), Text("several a year") if _num(cfg.get("moon_inclination_deg")) < 2
                               else Text("a few a year, never in the same place twice running"), DERIVED))
    from .exomoon import describe as describe_exomoon, notes_for
    host = describe_exomoon(cfg)
    if host is not None:
        # The moon of a giant: the host in the sky, its eclipses, its pull.
        # Modelled, because each is an approximation the report names.
        first, second = notes_for(host)
        facts.append(_fact(Text("The giant host"), first, MODELLED,
                           Text("host-locked rotation assumed")))
        facts.append(_fact(Text("Eclipses"), second, MODELLED,
                           Text("cylindrical host shadow, no penumbra")))
    tides = planet.get("tides") or {}
    if host is not None and tides.get("enabled"):
        range_m = host["tides"]["periodic_range_m"]
        turns = (Text("the host's bulge stands still; its eccentricity tide rises {range} m once in {hours} hours",
                      range=_fmt(range_m, 2), hours=_fmt(host["tides"]["period_hours"], 1))
                 if range_m > 0 else
                 Text("the host's bulge stands still: only the star's small tide turns, twice in {hours} hours",
                      hours=_fmt(host["derived"]["day_length_hours"] / 2.0, 1)))
        facts.append(_fact(Text("Tides turn"), turns, MODELLED, Text("equilibrium heights")))
    elif tides.get("enabled") and _num(tides.get("semidiurnal_period_hours")):
        from .calendar import is_moonless
        hours = _fmt(tides.get("semidiurnal_period_hours"), 1)
        ratio = _num(tides.get("spring_to_neap_range_ratio"))
        if is_moonless(cfg.get("moon_mass_lunar")):
            turns = Text("twice in {hours} hours, raised by the star alone, with no spring or neap tides", hours=hours)
        elif ratio is not None:
            turns = Text("twice in {hours} hours; spring tides {ratio}× the neaps", hours=hours, ratio=_fmt(ratio, 2))
        else:
            turns = Text("twice in {hours} hours", hours=hours)
        facts.append(_fact(Text("Tides turn"), turns, DERIVED))
    # The tilt the seasons see: a planet turned over (past 90 degrees) has
    # the sun of one tilted the other way short of 90.
    tilt = (None if _saved_tilt(planet, cfg) is None
            else season_tilt(planet, cfg))
    la = _num(lat)
    if la is not None:
        la = _sun_latitude(world, la)
    from .config import rotation_sign
    if rotation_sign(cfg) < 0:
        turned = _saved_tilt(planet, cfg)
        facts.append(_fact(Text("Sunrise"), Text(
            "in the west: the planet lies turned over, tilted {tilt}°, and spins against its orbit",
            tilt=_fmt(turned, 1)) if turned is not None and turned > 90.0
            else Text("in the west: the planet spins against its orbit"), DERIVED))
    light = ((cell or {}).get("climate") or {}).get("fixed_light") or {}
    if light:
        # The star stands still: its height here, not a noon that moves.
        height = _num(light.get("stellar_elevation_deg"))
        away = _fmt(light.get("terminator_distance_km"), 0)
        band = str(light.get("band"))
        star = (Text("{height}° above the horizon, never moving; the terminator is {distance} km away",
                     height=_fmt(height, 0), distance=away) if band == "day"
                else Text("just below the horizon ({height}°), a permanent twilight; the terminator is "
                          "{distance} km away", height=_fmt(height, 1), distance=away) if band == "twilight"
                else Text("never rises here; the terminator is {distance} km away", distance=away)
                if band == "night" else None)
        if star:
            facts.append(_fact(Text("The star"), star, DERIVED))
    elif calendar.get("seasonless"):
        pass    # no noon and no season to read it by; the place's cell says its sun
    elif tilt is not None and la is not None and abs(la) + tilt >= 90.0:
        if world.disc is not None:
            midnight = (Text("this close to the hub the sun neither sets on the longest days nor rises on the shortest")
                        if author_seasons.by_light(world.config) else Text(
                        "this close to the hub the sun neither sets in high summer nor rises in deep winter"))
        else:
            midnight = (Text("this far poleward the sun neither sets on the longest days nor rises on the shortest")
                        if author_seasons.by_light(world.config) else Text(
                        "this far poleward the sun neither sets in high summer nor rises in deep winter"))
        facts.append(_fact(Text("Midnight sun"), midnight, DERIVED))
    elif tilt is not None and la is not None:
        summer = 90.0 - abs(abs(la) - tilt)
        winter = max(0.0, 90.0 - (abs(la) + tilt))
        heights = dict(summer=_fmt(summer, 0), winter=_fmt(winter, 0))
        facts.append(_fact(Text("Sun at noon"), Text(
            "{summer}° high in local high summer, {winter}° in deep winter — it passes straight overhead in between",
            **heights) if abs(la) <= tilt
            else Text("{summer}° high on the longest day, {winter}° on the shortest", **heights)
            if author_seasons.by_light(world.config) else Text("{summer}° high in local high summer, {winter}° in deep winter", **heights), DERIVED))
    gravity = _num(planet.get("gravity_ms2"))
    if gravity and abs(gravity - 9.81) > 0.3:
        values = dict(gravity=_fmt(gravity, 1), share=_pct(abs(gravity - 9.81) / 9.81))
        facts.append(_fact(Text("Weight"), Text("gravity {gravity} m/s², heavier than Earth by {share}", **values)
                           if gravity > 9.81 else Text("gravity {gravity} m/s², lighter than Earth by {share}", **values)))
    return _section("sky", Text("Sky and calendar"), facts)


def _worked_here(world: _World, fid: Optional[str], primary: str) -> Optional[bool]:
    """Whether the market a settlement belongs to sells the goods of the
    mineral province under it; None where there is no settlement to ask.

    A province is a prospect. Only a worked deposit puts its metal in the
    market (world/goods.py), and the dossier must not say the ground gives
    what nobody there digs.
    """
    if not fid:
        return None
    from .markets import _ROCK, market_of
    keys = set(_ROCK.get(primary, ()))
    market = market_of(world.lore, fid) or {}
    return bool(keys & set(market.get("supply") or {}))


def _senses(world: _World, cell: Optional[dict], fallback: Mapping[str, Any],
            fid: Optional[str] = None) -> Dict[str, List[str]]:
    """What a character would notice. Rules over measurements; never canon."""
    climate = (cell or {}).get("climate") or {}
    hydrology = (cell or {}).get("hydrology") or {}
    ecology = (cell or {}).get("ecology") or {}
    surface = (cell or {}).get("surface") or {}
    geology = (cell or {}).get("surface_geology") or {}
    out: Dict[str, List[str]] = {"sight": [], "sound": [], "smell": [], "touch": [], "living": []}
    biome = ecology.get("biome") or fallback.get("biome")
    base = _biome_senses(str(biome), world.no_summer, world.still_sun) if biome else None
    if base:
        for key in ("sight", "sound", "smell", "touch"):
            out[key].append(base[key])
    if biome and BIOME_LIVING.get(str(biome)):
        out["living"].append(Text(BIOME_LIVING[str(biome)]))
    cold = _num(climate.get("temperature_coldest_c", fallback.get("temp_coldest_c")))
    warm = _num(climate.get("temperature_warmest_c", fallback.get("temp_warmest_c")))
    rain = _num(climate.get("precipitation_annual_mm", fallback.get("precip_mm")))
    light = climate.get("fixed_light") or {}
    if light:
        # No winters, mornings or dawns under a star that never moves.
        if light.get("frost") == "always":
            out["touch"].append(Text("frost that never melts; ice on every bucket"))
        elif light.get("frost") == "with the weather":
            out["touch"].append(Text("frost whenever the sky clears; breath always visible"))
        if light.get("band") == "twilight":
            out["sight"].append(Text("a sky that never brightens past dawn, the star's glow fixed on one horizon"))
        elif light.get("band") == "night":
            out["sight"].append(Text("a night that never ends; stars and aurora, no sunrise ever"))
    elif cold is not None and cold < -5:
        out["touch"].append(Text("winters that kill the unprepared; ice on every bucket by morning"))
    elif cold is not None and cold < 5:
        out["touch"].append(Text("frosts in the cold months; breath visible at dawn"))
    if warm is not None and warm > 30:
        out["touch"].append(Text("heat that empties the streets after noon") if world.no_summer
                            else Text("summer heat that empties the streets after noon"))
    if rain is not None and rain > 2000:
        out["sound"].append(Text("rain on roofs most days; gutters always running"))
    elif rain is not None and rain < 250:
        out["sight"].append(Text("dust on everything; water carried, guarded, paid for"))
    wind_from = _compass_from(climate.get("wind_east"), climate.get("wind_north"))
    coordinates = (cell or {}).get("coordinates") or {}
    speeds = _seasonal_wind_speeds(world, coordinates.get("cell_center_latitude", fallback.get("lat")),
                                   coordinates.get("cell_center_longitude", fallback.get("lon")), cell) if cell else []
    # How hard it blows is the seasons' typical speed, not the annual vector.
    speed = sum(speeds) / len(speeds) if speeds else _num(climate.get("wind_speed"))
    if wind_from and speed:
        out["touch"].append(
            Text("a gale from the {direction}; smoke, washing and weathercocks all point away from it",
                 direction=wind_from) if speed > 14
            else Text("a steady wind from the {direction}; smoke, washing and weathercocks all point away from it",
                      direction=wind_from) if speed > 7
            else Text("a light air from the {direction}; smoke, washing and weathercocks all point away from it",
                      direction=wind_from))
    coast = _num(fallback.get("shore_distance_km"))
    tide = _num(hydrology.get("tidal_range_m"))
    # Quays and rigging belong to a port. A town the map puts on the coast
    # without a harbour of its own (coast_reading) has the sea near, not a
    # waterfront: it used to be given quays, surf and halyards all the same.
    port = bool(fallback.get("port"))
    if coast is not None and coast <= 15 and port:
        out["smell"].append(Text("salt, weed and fish on the wind"))
        out["sound"].append(Text("gulls, surf, halyards"))
        if tide is not None and tide >= 4:
            out["sight"].append(Text("a {range} m tide that leaves boats sitting on mud twice a day and sends the sea "
                                     "back at a walking pace", range=_fmt(tide, 0)))
        elif tide is not None and tide < 1:
            out["sight"].append(Text("a sea that barely rises or falls; quays that never dry"))
    elif coast is not None and coast <= 15:
        out["smell"].append(Text("salt on the wind when it blows off the sea"))
        out["sound"].append(Text("gulls inland ahead of bad weather"))
        out["sight"].append(Text("no quay of its own; boats are hauled up on the nearest shore, and cargo goes by "
                                 "the nearest port"))
    elif coast is not None and coast <= 80:
        out["sight"].append(Text("sea weather arriving before the sea is seen; a day's walk to the shore"))
    if hydrology.get("river"):
        width = _num(hydrology.get("bankfull_width_m")) or 0.0
        if width >= 300:
            out["sight"].append(Text("a river too wide to shout across; ferries, not bridges"))
        elif width >= 60:
            out["sight"].append(Text("a river bridged with effort: a few crossings, each of them a toll or a fort"))
        else:
            out["sight"].append(Text("a stream a horse can ford in most seasons"))
        morph = str(hydrology.get("channel_morphology") or "")
        if morph == "braided":
            note = str(hydrology.get("channel_form_note")
                       or "A braided river: its channels shift between gravel bars each spring melt.")
            out["sight"].append(note[:1].lower() + note[1:].rstrip("."))
        seasonal = hydrology.get("seasonal_discharge_m3s") or {}
        if seasonal:
            values = [v for v in (_num(x) for x in seasonal.values()) if v is not None]
            if values and not world.still_sun and min(values) > 0 and max(values) / min(values) >= 2.5:
                peak = max(seasonal, key=lambda key: _num(seasonal[key]) or 0.0)
                here = ((cell or {}).get("coordinates") or {}).get("cell_center_latitude", fallback.get("lat"))
                out["sound"].append(Text("a river that roars in {season} and whispers the rest of the year",
                                         season=_local_season(peak, here, world.config)))
    elev = _num(surface.get("elevation_m", fallback.get("elevation_m")))
    if elev is not None and elev >= 2500:
        out["touch"].append(Text("thin air that shortens breath and sleep; sun that burns in cold weather"))
    elif elev is not None and elev >= 1200:
        out["touch"].append(Text("upland air: cold nights all year") if world.no_summer
                            else Text("upland air: cool nights even in summer"))
    soil = str(geology.get("soil") or "")
    if "floodplain" in soil.lower() or "alluvial" in soil.lower():
        out["smell"].append(Text("river mud and standing water after the floods"))
    if _num(geology.get("rockiness")) and _num(geology.get("rockiness")) > 0.3:
        out["sight"].append(Text("field walls built from the stones the plough turned up"))
    resources = (cell or {}).get("geological_resources") or {}
    primary = str(resources.get("primary") or "")
    worked = _worked_here(world, fid, primary) if primary else None
    if primary and worked is False and _num(resources.get("prospectivity")) and _num(resources.get("prospectivity")) > 0.5:
        out["sight"].append(Text("prospectors' pits and stained rock in the hills; nobody here works them yet"))
    elif primary and _num(resources.get("prospectivity")) and _num(resources.get("prospectivity")) > 0.5:
        if "Coal" in primary:
            out["smell"].append(Text("coal smoke, sulphur in the fog"))
        elif "Copper" in primary or "Iron" in primary:
            out["sound"].append(Text("hammers; the smell of charcoal and slag from the smelting yards"))
        elif "Precious" in primary:
            out["sight"].append(Text("assay houses, strongrooms, more guards than a town this size should need"))
        elif "Salt" in primary:
            out["sight"].append(Text("salt pans, brine wells, carts leaving white on the road"))
        elif "Geothermal" in primary:
            out["smell"].append(Text("sulphur; steam from the ground on cold mornings"))
    glacial = (cell or {}).get("glacial_history") or {}
    if _num(glacial.get("legacy_intensity")) and _num(glacial.get("legacy_intensity")) > 0.3:
        out["sight"].append(Text("boulders the size of houses dropped where no cliff could have shed them"))
    if _num(hydrology.get("permafrost_fraction")):
        out["touch"].append(Text("ground that stays frozen a spade's depth down all year") if world.no_summer
                            else Text("ground that stays frozen a spade's depth down all summer"))
    fantasy = (cell or {}).get("fantasy") or {}
    if fantasy.get("classification") and _num(fantasy.get("intensity")):
        out["sight"].append(Text("the marks of a {kind} region on the land and its people",
                                 kind=fantasy["classification"]))
    canopy = _num(ecology.get("canopy_fraction"))
    if canopy is not None and canopy > 0.7 and biome and "forest" in str(biome).lower():
        out["sight"].append(Text("a canopy closed enough that noon is dusk on the forest floor"))
    return {key: _uniq(values) for key, values in out.items() if values}


def _nearest_settlements(world: _World, lat: Any, lon: Any, *, exclude: str = "",
                         limit: int = MAX_NEIGHBOURS, radius_km: Optional[float] = None
                         ) -> List[dict]:
    la, lo = _num(lat), _num(lon)
    if la is None or lo is None:
        return []
    rows = []
    for row in world.settlements:
        if row["id"] == exclude or row["lat"] is None or row["lon"] is None:
            continue
        distance = world.km(la, lo, row["lat"], row["lon"])
        if radius_km is not None and distance > radius_km:
            continue
        rows.append((distance, row))
    rows.sort(key=lambda item: item[0])
    realm_names = world.names.get("realms") or {}
    out = []
    for distance, row in rows[:limit]:
        realm_fid = world.settlement_realms.get(row["id"])
        out.append({
            "id": f"cities:{row['id']}", "name": row["name"], "kind": "cities",
            "tier": _said(row["tier"]), "distance_km": round(distance),
            "bearing": world.bearing(la, lo, row["lat"], row["lon"]),
            "realm": realm_names.get(realm_fid) if realm_fid else None,
            "port": bool(row["data"].get("port")),
        })
    return out


def _landmass_cover(world: _World, regions: Sequence[Mapping[str, Any]]) -> Dict[str, float]:
    """Biome areas (km²) over the cells of a landmass's natural regions.

    Read cell by cell from the saved biome map: counting each region
    wholly as its dominant biome doubled some biomes' shares.
    """
    import numpy as np
    from .biomes import BIOME_NAMES
    from .grid_for import grid_for
    ids = [int(str(r.get("id"))[5:]) for r in regions
           if str(r.get("id") or "").startswith("phys_") and str(r.get("id"))[5:].isdigit()]
    try:
        with np.load(os.path.join(world.dir, "world_data.npz"), allow_pickle=False) as data:
            if not {"physiographic_region", "biome_id"} <= set(data.files) or not ids:
                return {}
            cells = np.isin(np.asarray(data["physiographic_region"]), ids)
            biome = np.asarray(data["biome_id"])[cells]
            height, width = cells.shape
    except (OSError, ValueError):
        return {}
    area = np.broadcast_to(grid_for(world.dir, width, height, world.radius_km).cell_area_km2,
                           cells.shape)[cells]
    out: Dict[str, float] = {}
    for value in np.unique(biome):
        if 0 <= int(value) < len(BIOME_NAMES):
            out[BIOME_NAMES[int(value)]] = float(area[biome == value].sum())
    return out


def _travel_estimates(distance_km: float, routes: Iterable[dict], *,
                      across_sea: bool = False) -> List[dict]:
    """Days between two places by each way the world records.

    A ship needs a recorded sea lane between them; walking, riding and a
    caravan follow a recorded road (or a straight-line detour where there is
    none) and are not offered between two landmasses.
    """
    routes = [row for row in routes or [] if isinstance(row, Mapping)]
    lane = next((row for row in routes if row.get("kind") == "sea lane"), None)
    road, railway = (next((row for row in routes if row.get("kind") == kind
                           and row.get("length_km")), None) for kind in ("road", "railway"))
    # Walkers and riders keep to the road; the line's own length stands in
    # where a railway is the only way recorded.
    overland = road or railway
    rows = []
    for mode, label, speed in TRAVEL_MODES:
        if mode == "ship":
            if lane is None:
                continue
            length = lane["length_km"] if lane.get("length_km") else distance_km * 1.15
        else:
            if overland is not None:
                length = overland["length_km"]
            elif across_sea:
                continue
            else:
                length = distance_km * OVERLAND_DETOUR
        days = length / speed
        rows.append({"mode": mode, "label": label, "days": round(days, 1) if days < 10 else round(days),
                     "distance_km": round(length)})
    if railway is not None:
        # A railway between the two: a train at its line's pace
        # (world/route_kinds.py), first in the list.
        from .route_kinds import RAIL_SPEED_KM_DAY, rail_kind
        days = railway["length_km"] / RAIL_SPEED_KM_DAY[rail_kind(railway.get("route_class"))]
        rows.insert(0, {"mode": "rail", "label": Text("by rail"),
                        "days": round(days, 1) if days < 10 else round(days),
                        "distance_km": round(railway["length_km"])})
    river_service = next((row for row in routes if row.get("kind") == "river service"
                          and row.get("length_km")), None)
    if river_service is not None:
        direction = str(river_service.get("direction") or "both")
        reverse = bool(river_service.get("reverse"))
        if direction == "both" or not reverse:
            from .river_service import RIVER_SERVICE_SPEED_KM_DAY
            pace = (RIVER_SERVICE_SPEED_KM_DAY["downstream"] if direction == "downstream"
                    else RIVER_SERVICE_SPEED_KM_DAY["upstream"] if direction == "upstream"
                    else RIVER_SERVICE_SPEED_KM_DAY["still"])
            days = river_service["length_km"] / pace
            rows.append({"mode": "riverboat", "label": Text("by river service"),
                         "days": round(days, 1) if days < 10 else round(days),
                         "distance_km": round(river_service["length_km"])})
    return rows


def _neighbours_for_settlement(world: _World, settlement: dict) -> List[dict]:
    rows = _nearest_settlements(world, settlement["lat"], settlement["lon"],
                                exclude=settlement["id"], limit=MAX_NEIGHBOURS)
    # Every recorded way to each place: a pair can have a road and a sea lane.
    every: Dict[str, List[dict]] = {}
    for row in world.routes_by_endpoint.get(settlement["id"], []):
        every.setdefault(row["to"], []).append(row)
    # The row's headline route: the road, railway or river service first, else the lane.
    routes = {other: next((row for row in found if row["kind"] in ("road", "railway", "river service")), found[0])
              for other, found in every.items()}
    ids = {row["id"].split(":", 1)[1] for row in rows}
    # Roads reach further than the nearest handful; a road's far end belongs here.
    for other_id, route in routes.items():
        if other_id in ids or other_id not in world.settlements_by_id:
            continue
        other = world.settlements_by_id[other_id]
        if other["lat"] is None:
            continue
        distance = world.km(settlement["lat"], settlement["lon"], other["lat"], other["lon"])
        realm_fid = world.settlement_realms.get(other_id)
        rows.append({
            "id": f"cities:{other_id}", "name": other["name"], "kind": "cities",
            "tier": _said(other["tier"]), "distance_km": round(distance),
            "bearing": world.bearing(settlement["lat"], settlement["lon"], other["lat"], other["lon"]),
            "realm": (world.names.get("realms") or {}).get(realm_fid) if realm_fid else None,
            "port": bool(other["data"].get("port")),
        })
    landmass = world.settlement_landmass
    here = landmass.get(settlement["id"])
    for row in rows:
        other_id = row["id"].split(":", 1)[1]
        route = routes.get(other_id)
        route_info = None
        if route:
            route_info = {"kind": route["kind"], "name": route.get("name"),
                          "route_class": route.get("route_class"), "length_km": route.get("length_km")}
            if route.get("kind") == "river service":
                route_info["direction"] = route.get("direction") or "both"
        row["route"] = route_info
        there = landmass.get(other_id)
        row["travel"] = _travel_estimates(
            row["distance_km"], every.get(other_id, []),
            across_sea=here is not None and there is not None and here != there)
    rows.sort(key=lambda row: (row["route"] is None, row["distance_km"]))
    return rows


def _nearby_landmarks(world: _World, lat: Any, lon: Any, *, exclude_id: str = "",
                      limit: int = 6) -> List[dict]:
    """The named ranges, rivers, lakes, deserts, seas and powers within reach."""
    la, lo = _num(lat), _num(lon)
    if la is None or lo is None:
        return []
    # Keep the same order as the index, without generating unrelated underground features.
    rows = []
    sites = world.pending_sites.result() if world.pending_sites else _geosite_entries(world.dir)
    for entry in _land_entries(world) + _water_entries(world) + sites:
        if entry["kind"] not in ("ranges", "rivers", "lakes", "deserts", "waters", "oceans", "powers", "lands",
                                 "continents", "volcanoes", "caves", "coasts", "springs", "vents"):
            continue
        if entry["id"] == exclude_id or entry["lat"] is None or entry["lon"] is None:
            continue
        distance = world.km(la, lo, entry["lat"], entry["lon"])
        rows.append((distance, entry))
    rows.sort(key=lambda item: item[0])
    out = []
    seen_kinds: Dict[str, int] = {}
    for distance, entry in rows:
        if seen_kinds.get(entry["kind"], 0) >= 2:
            continue
        seen_kinds[entry["kind"]] = seen_kinds.get(entry["kind"], 0) + 1
        out.append({
            "id": entry["id"], "name": entry["name"], "kind": entry["kind"],
            "kind_label": Text(entry["kind_label"]), "distance_km": round(distance),
            "bearing": world.bearing(la, lo, entry["lat"], entry["lon"]),
            "note": Text("measured to the mouth") if entry["kind"] == "rivers" else Text("measured to the centre"),
        })
        if len(out) >= limit:
            break
    return out


def _people_section(world: _World, realm_fid: Optional[str]) -> Tuple[Optional[dict], List[dict], Optional[str]]:
    """Realm, culture and tongue, and the related entries they link to."""
    if not realm_fid:
        return None, [], None
    names = world.names
    realm_name = (names.get("realms") or {}).get(realm_fid)
    if not realm_name:
        return None, [], None
    lore = world.lore_realm_by_fid.get(realm_fid) or {}
    culture = world.culture_by_id.get(str(lore.get("culture_id"))) or {}
    language = (names.get("languages") or {}).get(realm_fid)
    tongue = (names.get("tongues") or {}).get(language) if language else None
    facts = [_fact(Text("Realm"), realm_name, DERIVED)]
    related = [{"id": f"realms:{realm_fid}", "name": realm_name, "kind": "realms", "relation": Text("held by")}]
    if lore.get("government_type"):
        government = [_government(lore["government_type"], lore)]
        if lore.get("government_desc"):
            government.append(str(lore["government_desc"]))
        facts.append(_fact(Text("Government"), Joined(government, " — "), _status_of(lore, "government_desc")))
    facts.extend(_fact(label, value, AUTHORED)
                 for label, value in government_reading_rows(lore))
    ruler = lore.get("ruler") or {}
    if ruler.get("name"):
        facts.append(_fact(Text("Ruler"), f"{ruler['name']}" + (f" ({ruler['title']})" if ruler.get("title") else ""),
                           _status_of(ruler, "name")))
    if not str(ruler.get("personality") or "").strip() and not str(ruler.get("secret_motive") or "").strip():
        facts.append(_fact(Text("Author prompt:"),
                           Text("What demeanor and private aim should this ruler carry?"), PROMPT))
    people = (names.get("peoples") or {}).get(realm_fid)
    demonym = (names.get("demonyms") or {}).get(realm_fid)
    if people:
        text = str(people)
        if demonym:
            text = (Text("{people}; one of them is an {demonym}", people=text, demonym=demonym)
                    if str(demonym)[:1].lower() in "aeiou"
                    else Text("{people}; one of them is a {demonym}", people=text, demonym=demonym))
        facts.append(_fact(Text("The people"), text, DERIVED))
    if culture:
        text = f"{culture.get('name')} — {culture.get('archetype') or culture.get('environment') or ''}".rstrip(" —")
        # Most realms borrow the culture of a founding hearth; one seated in
        # other country lives otherwise (a tundra realm of a river-valley
        # people is not a realm of farmers), so its own way of life is said.
        seat = str((lore.get("pressures") or {}).get("settlement_pattern") or "")
        if seat and culture.get("environment") and seat != culture.get("environment"):
            from .lore import KIND_LABEL
            if seat in KIND_LABEL:
                text = Text("{culture}; in this realm they live as {way}", culture=text, way=Text(KIND_LABEL[seat]))
        facts.append(_fact(Text("Culture"), text, SUGGESTION))
        related.append({"id": f"cultures:{culture.get('id')}", "name": culture.get("name"), "kind": "cultures",
                        "relation": Text("culture")})
        for key in ("architecture", "attire", "diet", "taboos", "military", "burial"):
            if culture.get(key):
                facts.append(_fact(_CULTURE_LABELS[key], culture[key], AUTHORED))
    if language:
        text = _tongue_name(names, language)
        if isinstance(tongue, Mapping) and tongue.get("blurb"):
            text += f" — {tongue['blurb']}"
        facts.append(_fact(Text("Tongue"), text, DERIVED))
        related.append({"id": f"tongues:{language}", "name": _tongue_name(names, language), "kind": "tongues",
                        "relation": Text("tongue")})
    if lore.get("neighbours"):
        facts.append(_fact(Text("Mapped neighbours"), ", ".join(map(str, lore["neighbours"])), MEASURED))
    if lore.get("known_world"):
        # The ocean the author kept between worlds (world/contact.py).
        facts.append(_fact(Text("Known world"), str(lore["known_world"]), DERIVED))
    if lore.get("relations"):
        facts.extend((_relations_section(lore) or {}).get("facts") or [])
    else:
        for field in ("allies", "rivals"):
            if lore.get(field):
                facts.append(_fact(Text("Allies") if field == "allies" else Text("Rivals"), ", ".join(map(str, lore[field])),
                                   AUTHORED if field_status(lore, field) == "author" else SUGGESTION))
    for dispute in lore.get("disputes") or []:
        facts.append(_fact(Text("Dispute"), str(dispute),
                           AUTHORED if field_status(lore, "disputes") == "author" else SUGGESTION))
    return _section("people", Text("People and power"), facts), related, language


#: A culture's own fields, as the dossier labels them.
_CULTURE_LABELS = {"architecture": Text("Architecture"), "attire": Text("Attire"), "diet": Text("Diet"),
                   "taboos": Text("Taboos"), "military": Text("Military"), "burial": Text("Burial")}


def _story_material(world: _World, name: str, *, realm_name: str = "",
                    realm_fid: str = "") -> Optional[dict]:
    """Hooks, questions, events, faiths and trade the lore attaches to this name."""
    lore = world.lore
    items: List[dict] = []
    for hook in lore.get("story_hooks") or []:
        if not isinstance(hook, Mapping):
            continue
        if _mentions(hook.get("key_location"), name) or _mentions(hook.get("synopsis"), name) \
                or (realm_name and _mentions(hook.get("synopsis"), realm_name) and not name):
            items.append({"kind": "hook", "title": hook.get("title"),
                          "text": _clean_markdown_links(hook.get("synopsis")),
                          "question": hook.get("author_question"),
                          "status": SUGGESTION if hook.get("canon_status") != "author_canon" else AUTHORED})
    for question in lore.get("author_questions") or []:
        if not isinstance(question, Mapping):
            continue
        focus = question.get("map_focus") or {}
        related = [str(x) for x in (question.get("related_entities") or [])]
        if (_mentions(focus.get("name"), name) or _mentions(question.get("question"), name)
                or (realm_name and question.get("realm_name") == realm_name and name == realm_name)
                or name in related):
            evidence = "; ".join(f"{row.get('label')}: {row.get('value')}" for row in (question.get("measured_evidence") or [])
                                 if isinstance(row, Mapping))
            items.append({"kind": "question", "title": question.get("question"),
                          "text": question.get("why_now"), "evidence": evidence, "status": SUGGESTION})
    for era in lore.get("timeline") or []:
        for event in (era.get("events") or []) if isinstance(era, Mapping) else []:
            if not isinstance(event, Mapping):
                continue
            participants = [str(x) for x in (event.get("participants") or [])]
            if _mentions(event.get("location"), name) or name in participants:
                items.append({"kind": "event", "title": f"{world.year(event.get('year'))}: "
                                                        f"{_clean_markdown_links(event.get('event'))}",
                              "text": event.get("persistent_consequence") or event.get("result"),
                              "status": AUTHORED if event.get("canon_status") == "author_canon"
                              else MEASURED if event.get("canon_status") == "measured_foundation" else SUGGESTION})
    for religion in lore.get("religions") or []:
        if not isinstance(religion, Mapping):
            continue
        followed = bool(realm_name) and realm_name in (religion.get("followers") or [])
        if _mentions(religion.get("sacred_site"), name) or followed or (
                realm_name and _mentions(religion.get("name"), realm_name)):
            items.append({"kind": "faith", "title": religion.get("name"),
                          "text": (religion.get("primary_doctrine") or religion.get("focus_suggestion")
                                   or ", ".join(str(religion[key]) for key in ("kind", "form", "deity")
                                                if religion.get(key)) or None),
                          "question": religion.get("author_question"),
                          "status": AUTHORED if religion.get("primary_doctrine")
                          or religion.get("canon_status") == "author_canon" else SUGGESTION})
    trade = lore.get("trade") or {}
    for bundle in trade.get("resources") or []:
        if isinstance(bundle, Mapping) and _mentions(bundle.get("location"), name):
            authored = field_status(trade, "resources") == "author"
            modelled = trade.get("resource_evidence_version") == 1
            title = (Text("Authored produce: {name}", name=bundle.get("name")) if authored
                     else Text("Goods collected at its market: {name}", name=bundle.get("name")) if modelled
                     else Text("Suggested produce: {name}", name=bundle.get("name")))
            items.append({"kind": "produce", "title": title,
                          "text": f"{bundle.get('category') or ''} — {bundle.get('use') or ''}".strip(" —"),
                          "status": AUTHORED if authored else MODELLED if modelled else SUGGESTION})
    for route in trade.get("routes") or []:
        if not isinstance(route, Mapping):
            continue
        if _mentions(route.get("origin"), name) or _mentions(route.get("destination"), name):
            authored = field_status(trade, "routes") == "author"
            mapped = (route.get("evidence") or {}).get("method") == "mapped_path_with_recorded_endpoints"
            cargo, hazard = lore_value(route, "goods_traded"), lore_value(route, "major_hazard")
            detail = (Text("{cargo}; hazard: {hazard}", cargo=str(cargo or ""), hazard=hazard) if hazard
                      else str(cargo or ""))
            if mapped and not authored:
                detail = Text("Mapped length: {length} km. Cargo, traffic and hazards are not measured.",
                              length=route.get("length_km"))
            items.append({"kind": "trade", "title": f"{route.get('name')}: {route.get('origin')} ⇄ {route.get('destination')}",
                          "text": detail, "source_evidence": route.get("evidence") if mapped else None,
                          "status": AUTHORED if authored else DERIVED if mapped else SUGGESTION})
    for alt in lore.get("interpretation_alternatives") or []:
        if isinstance(alt, Mapping) and name and _mentions(alt.get("subject"), name) and alt.get("subject") == name:
            options = ", ".join(str(row.get("type")) for row in (alt.get("alternatives") or []) if isinstance(row, Mapping) and row.get("type"))
            if options:
                items.append({"kind": "alternative", "title": Text("Could instead be: {options}", options=options),
                              "text": _clean_markdown_links(alt.get("measured_pressure")), "status": SUGGESTION})
    return _section("story", Text("Story material"), items=items[:MAX_LIST * 2])


def _figures_for(world: _World, fid: str, name: str) -> List[dict]:
    rows = []
    # A town the author built has its own plan, in the city builder.
    plan = world.city_plans.get(fid) if _built_people(world, fid) is None else None
    if plan and plan.get("path"):
        rows.append({"path": plan["path"], "label": Text("Plan of {name}", name=name), "kind": "city plan"})
    return rows


def _related_from_links(world: _World, region_ids: Iterable[str]) -> Tuple[List[dict], List[dict]]:
    """Realms and settlements the saved natural-region links attach to regions."""
    links = world.summary.get("natural_region_links") or {}
    realm_names = world.names.get("realms") or {}
    realms: Dict[str, float] = {}
    settlements: List[dict] = []
    seen = set()
    for region_id in region_ids:
        row = links.get(region_id) or {}
        for realm in row.get("realms") or []:
            if isinstance(realm, Mapping) and realm.get("realm_id"):
                realms[str(realm["realm_id"])] = realms.get(str(realm["realm_id"]), 0.0) + (_num(realm.get("overlap_km2")) or 0.0)
        for settlement in row.get("settlements") or []:
            sid = settlement.get("id") if isinstance(settlement, Mapping) else settlement
            sid = str(sid or "")
            if sid and sid not in seen and sid in world.settlements_by_id:
                seen.add(sid)
                record = world.settlements_by_id[sid]
                settlements.append({"id": f"cities:{sid}", "name": record["name"], "kind": "cities",
                                    "relation": _said(record["tier"])})
    realm_rows = [{"id": f"realms:{fid}", "name": realm_names.get(fid, fid), "kind": "realms",
                   "relation": Text("holds {area}", area=_km2(area))}
                  for fid, area in sorted(realms.items(), key=lambda kv: -kv[1]) if realm_names.get(fid)]
    return realm_rows, settlements


def _settlements_within(world: _World, lat: Any, lon: Any, radius_km: float, limit: int = MAX_LIST) -> List[dict]:
    rows = _nearest_settlements(world, lat, lon, limit=limit, radius_km=radius_km)
    return [{"id": row["id"], "name": row["name"], "kind": "cities",
             "relation": Text("{tier}, {distance} km {bearing}", tier=_said(str(row["tier"]).lower()),
                              distance=row["distance_km"], bearing=row["bearing"])} for row in rows]


def _realms_listing(world: _World, key: str, name: str) -> List[dict]:
    """Realms whose measured geography names this river, range, desert or power."""
    realm_names = world.names.get("realms") or {}
    out = []
    for fid, geo in (world.summary.get("realm_geography") or {}).items():
        if not isinstance(geo, Mapping):
            continue
        values = geo.get(key) or []
        if any(str(value).casefold() == name.casefold() for value in values) and realm_names.get(fid):
            out.append({"id": f"realms:{fid}", "name": realm_names[fid], "kind": "realms", "relation": Text("claims it")})
    return out


def _brief(dossier: Mapping[str, Any]) -> str:
    """A markdown brief a writer can paste into chapter notes."""
    lines = [f"## {dossier['name']} — {dossier['kind_label'].lower()}"]
    if dossier.get("subtitle"):
        lines.append(f"*{dossier['subtitle']}*")
    say = (dossier.get("pronunciation") or {})
    if say.get("say"):
        lines.append(f"Said *{say['say']}*" + (f"; means “{say['gloss']}”" if say.get("gloss") else ""))
    for section in dossier.get("sections") or []:
        rows = [f"- **{row['label']}**: {row['value']}" for row in section.get("facts") or []]
        for item in section.get("items") or []:
            if isinstance(item, Mapping) and item.get("title"):
                rows.append(f"- {item['title']}" + (f" — {item['text']}" if item.get("text") else ""))
            elif isinstance(item, str):
                rows.append(f"- {item}")
        if rows:
            lines.append("")
            lines.append(f"### {section['title']}")
            lines.extend(rows[:MAX_LIST])
    seasons = dossier.get("seasons") or []
    if seasons:
        lines.append("")
        lines.append("### A year here")
        for row in seasons:
            bits = [row["label"]]
            if row.get("local_label") and row["local_label"] != row["label"].lower():
                bits[0] += f" (local {row['local_label']})"
            if row.get("temperature_c") is not None:
                bits.append(f"{row['temperature_c']:z.0f} °C")
            if row.get("rain_mm") is not None:
                bits.append(f"{row['rain_mm']} mm")
            if row.get("daylight_hours") is not None:
                bits.append(f"{row['daylight_hours']} h daylight")
            if row.get("wind_from"):
                bits.append(f"wind {row['wind_from']}")
            if row.get("notes"):
                bits.append("; ".join(row["notes"]))
            lines.append("- " + " · ".join(bits))
    senses = dossier.get("senses") or {}
    if senses:
        lines.append("")
        lines.append("### On the page")
        for key in ("sight", "sound", "smell", "touch", "living"):
            for text in senses.get(key) or []:
                lines.append(f"- *{key}*: {text}")
    neighbours = dossier.get("neighbours") or []
    if neighbours:
        lines.append("")
        lines.append("### Roads out")
        for row in neighbours[:6]:
            travel = ", ".join(f"{t['days']} d {t['label']}" for t in (row.get("travel") or [])[:3])
            route = f" by {row['route']['kind']}" if row.get("route") else ""
            lines.append(f"- {row['name']} ({row.get('tier', '').lower()}), {row['distance_km']} km {row['bearing']}{route}" + (f": {travel}" if travel else ""))
    lines.append("")
    lines.append("*Measured facts from the simulation; suggestions and prompts are yours to keep or discard.*")
    return "\n".join(lines).strip() + "\n"


def _base(kind: str, fid: str, name: str, subtitle: str = "", lat: Any = None,
          lon: Any = None) -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "id": f"{kind}:{fid}", "kind": kind, "kind_label": _said(KIND_LABELS.get(kind, kind)),
        "group": KIND_GROUPS.get(kind, "places"),
        "name": name, "subtitle": subtitle,
        "location": ({"lat": round(_num(lat), 3), "lon": round(_num(lon), 3)}
                     if _num(lat) is not None and _num(lon) is not None else None),
        "pronunciation": None,
        "sections": [], "seasons": [], "senses": {}, "neighbours": [], "landmarks": [],
        "related": [], "pages": [], "figures": [], "lexicon": [],
        "caveats": [],
        "statuses": STATUS_LABELS,
    }


def _imported_section(world: _World, dossier: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Imported pages the author merged with this entry (world/lore_merges.py).

    A typed record merged here brings its other names and its own fields --
    a spreadsheet's columns, a page's front matter -- which become this
    entry's facts, marked as the author's.
    """
    from .lore_merges import pages_for
    rows = pages_for(world.dir, str(dossier.get("id") or ""))
    paragraphs = []
    facts = []
    names = [alias for row in rows for alias in row.get("aliases") or []
             if str(alias).casefold() != str(dossier.get("name") or "").casefold()]
    if names:
        facts.append(_fact(Text("Also called"), ", ".join(dict.fromkeys(names)), AUTHORED))
    seen: Dict[str, str] = {}
    for row in rows:
        for key, value in (row.get("fields") or {}).items():
            label = str(key) if seen.get(str(key).casefold(), value) == value else f"{key} ({row['title']})"
            seen.setdefault(str(key).casefold(), value)
            facts.append(_fact(label, value, AUTHORED, note=Text("From {title}, imported", title=row["title"])))
    for row in rows:
        dossier["pages"].append({"path": row["path"], "title": row["title"], "label": Text("Imported note")})
        # The page's first paragraph, front matter and headings left out.
        text = re.sub(r"^---\n.*?\n---\n", "", row["text"], flags=re.S)
        text = "\n".join(line for line in text.split("\n") if not line.lstrip().startswith("#"))
        body = [part.strip() for part in text.split("\n\n") if part.strip()]
        if body:
            first = _clean_markdown_links(" ".join(body[0].split()))
            paragraphs.append(f"{row['title']}: {first[:600]}" + ("…" if len(first) > 600 else ""))
        else:
            paragraphs.append(Text("{title}: no text yet", title=row["title"]))
    return _section("imported", Text("Your imported notes"), facts, paragraphs=paragraphs, status=AUTHORED) if rows else None


def _books_section(world: _World, dossier: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Where the entry appears in the author's books (world/manuscript/appearances.py)."""
    from .manuscript.appearances import appearances
    aliases: List[str] = []
    if dossier.get("kind") == "characters":
        from .manuscript.characters import list_characters
        person = next((row for row in list_characters(world.dir) if f"characters:{row['id']}" == dossier.get("id")), None)
        aliases = list((person or {}).get("aliases") or [])
    try:
        found = appearances(world.dir, str(dossier.get("id") or ""), str(dossier.get("name") or ""), aliases,
                            world.books_text)
    except (OSError, ValueError):
        return None
    facts = []
    for row in found["chapters"]:
        bits = ([Text("named {count} time", count=row["mentions"]) if row["mentions"] == 1
                 else Text("named {count} times", count=row["mentions"])] if row["mentions"] else [])
        for scene in row["scenes"]:
            bits.append(Text("scene {scene} ({role})", scene=scene["title"] or scene["id"], role=scene["role"]))
        facts.append(_fact(f"{row['book_title']}: {row['chapter_title'] or row['chapter']}", Joined(bits, "; "), AUTHORED))
    dossier["appearances"] = found
    return _section("books", Text("In your books"), facts)


#: How many of the author's pages "Mentioned in your lore" lists, and how
#: much of the sentence that names the entry it quotes.
MENTION_LIMIT = 12
MENTION_EXCERPT = 220


def _mention_names(dossier: Mapping[str, Any]) -> List[str]:
    """The names a page may call this entry by: its own, and without "The "."""
    name = " ".join(str(dossier.get("name") or "").split())
    names = [name] if len(name) >= 3 else []
    if name.casefold().startswith("the ") and len(name) >= 8:
        names.append(name[4:])
    return names


def _mention_sentence(text: str, pattern: "re.Pattern[str]") -> Optional[str]:
    """The sentence of ``text`` that names the entry, links read as words."""
    body = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)
    for paragraph in body.split("\n\n"):
        if paragraph.lstrip().startswith("#"):
            continue
        plain = " ".join(_clean_markdown_links(paragraph).split())
        match = pattern.search(plain)
        if not match:
            continue
        starts = [m.end() for m in re.finditer(r"[.!?]\s+", plain[:match.start()])]
        start = starts[-1] if starts else 0
        stop = re.search(r"[.!?](\s|$)", plain[match.end():])
        sentence = plain[start:match.end() + (stop.end() if stop else len(plain))].strip()
        if len(sentence) > MENTION_EXCERPT:
            sentence = sentence[:MENTION_EXCERPT].rsplit(" ", 1)[0] + "…"
        return sentence
    return None


def _mentioned_section(world: _World, dossier: Dict[str, Any],
                       filed: Iterable[str]) -> Optional[Dict[str, Any]]:
    """The author's pages that name this entry without being filed to it.

    A backlink, as Obsidian and Kanka keep one: a note about a trade war that
    names a town is part of that town's story even though it was filed to the
    realm. Pages already listed under "Your lore that applies here", and the
    entry's own page, are left out.
    """
    from .lore_scope import split_secrets
    names = _mention_names(dossier)
    if not names or not world.author_lore:
        return None
    pattern = re.compile(r"(?<![\w'’])(?:" + "|".join(re.escape(name) for name in names)
                         + r")(?![\w'’])", re.I)
    skip = {str(dossier.get("id") or ""), *filed}
    items = []
    for row in world.author_lore:
        if row.get("id") in skip:
            continue
        text = str(row.get("text") or "")
        if not any(name.casefold() in text.casefold() for name in names):
            continue
        # A page's secret is quoted as one, so the author knows not to share it.
        public, secrets = split_secrets(text)
        sentence = _mention_sentence(public, pattern)
        if not sentence and secrets:
            found = _mention_sentence("\n\n".join(secrets), pattern)
            sentence = Text("In a secret: {sentence}", sentence=found) if found else None
        if not sentence:
            continue
        items.append({"kind": "lore", "id": row["id"], "name": row["title"],
                      "title": f"{row['title']} ({str(row.get('category_label') or '').lower()})",
                      "text": sentence})
        if len(items) >= MENTION_LIMIT:
            break
    if not items:
        return None
    for item in items:
        dossier["related"].append({"id": item["id"], "name": item["name"], "kind": "lore",
                                   "relation": Text("mentions it")})
    return _section("mentioned", Text("Mentioned in your lore"),
                    items=[{key: item[key] for key in ("kind", "id", "title", "text")} for item in items],
                    status=AUTHORED)


def _campaign_texts(campaign: Mapping[str, Any]) -> Iterator[Tuple[Any, str]]:
    """What a campaign's game master wrote, piece by piece: each session,
    quest and board card with its title, its notes and its secrets."""
    name = str(campaign.get("name") or "")

    def rows(key: str) -> List[Mapping[str, Any]]:
        value = campaign.get(key)
        return [row for row in value if isinstance(row, Mapping)] if isinstance(value, list) else []

    for session in rows("sessions"):
        secrets = [str(row.get("text") or "") for row in session.get("secrets") or [] if isinstance(row, Mapping)]
        title = str(session.get("title") or "")
        label = (Text("{campaign}: session {number}, {title}", campaign=name, number=session.get("number"), title=title)
                 if title else Text("{campaign}: session {number}", campaign=name, number=session.get("number")))
        yield label, "\n\n".join([title, str(session.get("strong_start") or ""),
                                   str(session.get("notes") or ""), *secrets])
    for quest in rows("quests"):
        yield (Text("{campaign}: quest {title}", campaign=name, title=str(quest.get("title") or "")),
               "\n\n".join(str(quest.get(key) or "") for key in ("title", "player_text", "notes")))
    board = campaign.get("board") if isinstance(campaign.get("board"), Mapping) else {}
    for card in board.get("cards") or []:
        if isinstance(card, Mapping):
            yield (Text("{campaign}: card {title}", campaign=name, title=str(card.get("title") or "")),
                   "\n\n".join(str(card.get(key) or "") for key in ("title", "body")))


def _campaigns_section(world: _World, dossier: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Where the game master's campaigns name this entry.

    A backlink from play, beside the ones from the author's lore and books:
    a session's notes, a quest or a card on the board that names the town is
    part of its story too, as Kanka lists every mention of an entity.
    """
    names = _mention_names(dossier)
    if not names or not world.campaigns:
        return None
    pattern = re.compile(r"(?<![\w'’])(?:" + "|".join(re.escape(name) for name in names)
                         + r")(?![\w'’])", re.I)
    items = []
    for campaign in world.campaigns:
        for label, text in _campaign_texts(campaign):
            if not pattern.search(text):
                continue
            sentence = _mention_sentence(text, pattern)
            items.append({"kind": "campaign", "title": label, "text": sentence, "status": AUTHORED})
            if len(items) >= MENTION_LIMIT:
                break
        if len(items) >= MENTION_LIMIT:
            break
    return _section("campaigns", Text("In your campaigns"), items=items, status=AUTHORED) if items else None


def _table_scope(dossier: Mapping[str, Any]) -> Optional[str]:
    """The roll-table scope an entry is (world/roll_tables.py catalog): a
    realm or a biome; None for anything else."""
    kind, _, fid = str(dossier.get("id") or "").partition(":")
    if kind == "realms" and re.fullmatch(r"C[1-9][0-9]*", fid):
        return f"realm:{int(fid[1:]) - 1}"
    if kind == "biomes" and fid.isdigit():
        from .biomes import BIOMES
        index = int(fid)
        return f"biome:{BIOMES[index][0]}" if index < len(BIOMES) else None
    return None


def _roll_tables(world: _World, dossier: Dict[str, Any]) -> None:
    """The author's roll tables for this page, ready to roll on it.

    A realm's and a biome's own tables, and on a town's page the tables of
    the realms, biomes and regions it stands in (a table names up to eight
    towns of its ground). As World Anvil and Kanka keep a page's random
    tables beside it: "rumours in this town" is a roll away from its page.
    """
    scope = _table_scope(dossier)
    name = str(dossier.get("name") or "")
    rows = []
    for table in world.roll_tables.get("tables") or []:
        held = table.get("scope") or {}
        here = (held.get("id") == scope if scope
                else dossier.get("kind") == "cities" and name and name in (held.get("places") or []))
        if not here:
            continue
        rows.append({"id": table["id"], "title": table["title"], "kind": table["kind"],
                     "entries": [{"text": row["text"], "weight": row["weight"]} for row in table["entries"]]})
    if rows:
        dossier["roll_tables"] = rows
    if scope:
        # Where the page may start a table of its own.
        dossier["roll_table_scope"] = {"id": scope, "revision": world.roll_tables.get("revision", 0)}


def _chronicle_when(era: Mapping[str, Any], event: Mapping[str, Any],
                    reckoning: Optional[Mapping[str, Any]] = None) -> str:
    """"Year 312", "Year 312–318", or the era's own words for an undated event;
    with a world calendar (world/calendar_eras.py) "Year 1516 TA", "Year
    1516–1522 TA", the era's history-year label and title in it too."""
    year, end = event.get("year"), event.get("end_year")
    if isinstance(year, int):
        # end_year is exclusive: a one-year event is "Year 105".
        last = end - 1 if isinstance(end, int) else None
        if reckoning is not None:
            from .calendar_eras import label as year_label, span_label
            return "Year " + (span_label(reckoning, year, last) if last is not None and last > year
                              else year_label(reckoning, year))
        return f"Year {year}" + (f"–{last}" if last is not None and last > year else "")
    label = str(era.get("year_label") or "")
    if reckoning is not None:
        from .calendar_eras import era_label, era_title
        return (era_label(reckoning, label) if label and label != "Undated"
                else era_title(reckoning, era.get("title") or ""))
    return label if label and label != "Undated" else str(era.get("title") or "")


def _run_event(event: Mapping[str, Any]) -> bool:
    """Whether a Chronicle event came from a history run (edited or not)."""
    return event.get("canon_status") == "living_history" or str(event.get("id") or "").startswith("lh_")


#: What a page's timeline keeps first when it holds more than it shows: the
#: author's own events, then a realm's endings and turns, its wars, its
#: plagues and flights, and last its towns and roads.
CHRONICLE_RANK = {"border": 1, "politics": 1, "war": 2, "disaster": 3, "migration": 3}


def _spread(rows: List[Any], count: int) -> List[Any]:
    """``count`` of ``rows``, evenly across them, first and last kept."""
    if count <= 0:
        return []
    if len(rows) <= count:
        return list(rows)
    if count == 1:
        return [rows[0]]
    return [rows[round(k * (len(rows) - 1) / (count - 1))] for k in range(count)]


def _chronicle_section(world: _World, dossier: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The entry's own timeline: the canon Chronicle's events that touch it.

    An event touches an entry that takes part in it, that it renames or
    ends, or that its title or description names; a history run's event,
    whose long telling names every place its weather touched, only by its
    title. In the order they happened, as Kanka and World Anvil keep a
    timeline on every page; each opens in the Chronicle. A page with more
    than it shows keeps the author's events and the run's turning points,
    spread over its years, and says how many more the Chronicle holds.
    """
    names = _mention_names(dossier)
    if not names or not world.chronicle_events:
        return None
    folded = {name.casefold() for name in names}
    # A character's page gives their age at each dated event.
    born = died = None
    if dossier.get("kind") == "characters":
        from .manuscript.characters import list_characters
        from .manuscript.links import born_year
        page = next((row for row in list_characters(world.dir)
                     if f"characters:{row['id']}" == dossier.get("id")), None)
        if page:
            born, died = born_year(page["fields"].get("born")), born_year(page["fields"].get("died"))
    pattern = re.compile(r"(?<![\w'’])(?:" + "|".join(re.escape(name) for name in names)
                         + r")(?![\w'’])", re.I)
    rows = []
    for era, event in world.chronicle_events:
        touched = ({str(x).casefold() for x in event.get("participants") or []}
                   | {str(x).casefold() for x in event.get("ends") or []}
                   | {str(row.get(key) or "").casefold() for row in event.get("renames") or []
                      for key in ("from", "to")})
        run = _run_event(event)
        told = f"{event.get('title') or ''}" + ("" if run else f" {event.get('description') or ''}")
        if not (folded & touched or pattern.search(told)):
            continue
        text = " ".join(_clean_markdown_links(event.get("description")).split())
        if len(text) > MENTION_EXCERPT:
            text = text[:MENTION_EXCERPT].rsplit(" ", 1)[0] + "…"
        when = _chronicle_when(era, event, world.reckoning)
        item = {"kind": "event", "title": f"{when}: {event.get('title')}" if when else str(event.get("title")),
                "text": text or None,
                "status": MODELLED if event.get("canon_status") == "living_history" else AUTHORED,
                "chronicle_event": str(event.get("id") or ""), "chronicle_branch": "canon"}
        if run:
            # The run's own telling is read in the Chronicle; here its consequence.
            consequence = next((line[len("Consequence:"):].strip() for line in str(event.get("description") or "")
                                .splitlines() if line.startswith("Consequence:")), "")
            item["text"] = consequence or None
        if born is not None and isinstance(event.get("year"), int):
            from .manuscript.links import age_in
            age = age_in(born, died, event["year"])
            if age is not None:
                item["age"] = Text("aged {age}", age=age)
        rank = CHRONICLE_RANK.get(str(event.get("type")), 4) if event.get("canon_status") == "living_history" else 0
        rows.append(((event.get("year") is None, event.get("year") or 0, era.get("order") or 0), item, rank))
    if not rows:
        return None
    rows.sort(key=lambda row: row[0])
    shown = rows
    if len(rows) > MAX_LIST * 2:
        shown = []
        for rank in sorted({row[2] for row in rows}):
            tier = [row for row in rows if row[2] == rank]
            shown += _spread(tier, MAX_LIST * 2 - len(shown))
        shown.sort(key=lambda row: row[0])
    items = [row[1] for row in shown]
    if len(rows) > len(shown):
        items.append({"kind": "note", "title": Text("{count} more in the Chronicle", count=len(rows) - len(shown))})
    return _section("chronicle", Text("In the Chronicle"), items=items, status=AUTHORED)


def _finish(world: _World, dossier: Dict[str, Any]) -> Dict[str, Any]:
    dossier["sections"].insert(0, _imported_section(world, dossier))
    # The author's lore filed as applying to this entry, or to the whole
    # world on the world's own dossier (world/lore_scope.py).
    from .lore_scope import scoped_section
    scoped = scoped_section(world.dir, str(dossier.get("id") or ""), world.author_lore)
    dossier["sections"].insert(1, scoped)
    # Each one opens from the dossier's chips, like any other connection.
    for row in (scoped or {}).get("entries") or []:
        dossier["related"].append({"id": row["id"], "name": row["name"], "kind": "lore",
                                   "relation": str(row["category"]).lower()})
    filed = [row["id"] for row in (scoped or {}).get("entries") or []]
    # The pictures of the pages filed here join the place's own figures, after them.
    pages = {row["id"]: row for row in world.author_lore if row["id"] in filed}
    pictures = [{"kind": "picture", "path": path, "label": Text("From {title}", title=row["title"])}
                for row in pages.values() for path in row.get("pictures") or []]
    dossier["figures"] = [*(dossier.get("figures") or []), *pictures[:MAX_LIST]]
    # After the entry's own sections, beside "In your books": where else the
    # author has written about it.
    dossier["sections"].append(_chronicle_section(world, dossier))
    dossier["sections"].append(_mentioned_section(world, dossier, filed))
    dossier["sections"].append(_books_section(world, dossier))
    dossier["sections"].append(_campaigns_section(world, dossier))
    _roll_tables(world, dossier)
    # The author's tags on this entry (world/author_tags.py); the panel draws
    # them and lets the author change them, so they stay data, not a section.
    try:
        from .author_tags import tags_for
        tags = tags_for(world.dir, str(dossier.get("id") or ""))
        if tags:
            dossier["tags"] = tags
    except Exception:  # noqa: BLE001 - a damaged tag file must not hide the dossier
        pass
    dossier["sections"] = [row for row in dossier["sections"] if row]
    dossier["related"] = _uniq(dossier["related"])
    dossier["pages"] = _uniq(dossier["pages"])
    if not dossier["caveats"]:
        dossier["caveats"].append(Text(
            "Measurements come from the saved simulation at map resolution; a city is one cell of "
            "many kilometres. Suggestions and prompts are derived from those measurements and are "
            "not canon until you write them."))
    from .dossier_edit import prepare
    prepare(world, dossier, world.editing)
    dossier["brief_markdown"] = _brief(dossier)
    return dossier


# --------------------------------------------------------------------------
# Kind builders
# --------------------------------------------------------------------------

def _status_of(record: Mapping[str, Any], key: str, default: str = SUGGESTION) -> str:
    """A lore field's provenance as a dossier badge: the author's own words
    are canon wherever they were typed, not a "suggestion" because the field
    started life as one."""
    value = str(((record or {}).get("field_status") or {}).get(key) or "")
    if value in ("author", "author_intent", "author_canon"):
        return AUTHORED
    if value == "measured":
        return MEASURED
    return default


def _authored_settlement_facts(world: _World, fid: str) -> List[Dict[str, Any]]:
    """The author's own description of one settlement, if they wrote one."""
    from .lore_override import SETTLEMENT_PROSE_LABELS

    for entry in (world.lore.get("settlements") or []):
        if not isinstance(entry, Mapping) or str(entry.get("id") or "") != fid:
            continue
        return [_fact(label, entry.get(field), AUTHORED)
                for field, label in SETTLEMENT_PROSE_LABELS
                if str(entry.get(field) or "").strip()]
    return []


def _built_area_at(world: _World, row: Any, col: Any) -> Optional[Mapping[str, Any]]:
    """The described built ground (world/built_ground.py) a town stands on or
    beside: its own cell or one of the eight around it."""
    areas = [area for area in world.summary.get("built_ground") or [] if isinstance(area, Mapping)]
    r, c = _num(row), _num(col)
    if not areas or r is None or c is None:
        return None
    height, width = _grid_shape(world)
    if not width:
        return None
    near = {int(rr) * width + int(c + dc) % width
            for rr in (r - 1, r, r + 1) if 0 <= rr < height for dc in (-1, 0, 1)}
    return next((area for area in areas if near & set(area.get("cells") or ())), None)


def _drains_text(world: _World, area: Mapping[str, Any], lat: Any, place: str,
                 coastal: bool = False) -> Joined:
    """What a built area's drains do, in words: "The Varn runs under the city in
    culverts; its drains overflow in the wet season".

    ``place`` is "the town", "the city", "built ground" or a town's name.
    """
    names = world.names.get("rivers") or {}
    rivers = [str(names[key]) for key in area.get("rivers") or () if names.get(key)]
    # A delta's river whose arm runs into the town sends that share of its
    # water through the town's drains without running under it.
    beside = [str(names[key]) for key in area.get("drained_rivers") or () if names.get(key)]
    # "the town", "the city" and "built ground" are messages; a town's name is its own.
    place = Text(place) if place in ("the town", "the city", "built ground") else place

    def lead(found: List[str]) -> str:
        # The sentence starts with the river's name.
        joined = " and ".join(found)
        return joined[:1].upper() + joined[1:]

    if rivers:
        values = dict(rivers=lead(rivers), place=place, length=_km(area.get("culvert_km")))
        opening = (Text("{rivers} runs under {place} in culverts for about {length}", **values) if len(rivers) == 1
                   else Text("{rivers} run under {place} in culverts for about {length}", **values))
    elif area.get("culverts"):
        opening = Text("A stream runs under {place} in culverts", place=place)
    elif beside:
        values = dict(rivers=lead(beside), place=place, load=_fmt(area.get("mean_load_m3s")))
        opening = (Text("{rivers} sends part of its water through the drains of {place}, "
                        "about {load} m³/s on average", **values) if len(beside) == 1
                   else Text("{rivers} send part of their water through the drains of {place}, "
                             "about {load} m³/s on average", **values))
    else:
        opening = Text("Rain on {place} runs off its streets into drains", place=place)
    parts: List[Any] = [opening]
    # A world without seasons has one, "annual".
    seasons = [_local_season(str(season), lat, getattr(world, "config", None)) for season in area.get("overflow_seasons") or ()]
    wettest = str(area.get("wettest_season"))
    if seasons:
        from .ui_text import and_list
        when = Text("all year") if "annual" in seasons else Text("in {seasons}", seasons=and_list(seasons))
        parts.append(Text("; its drains overflow {when}, by about {flow} m³/s at the worst",
                          when=when, flow=_fmt(area.get("overflow_m3s"))))
        # What the pipes cannot take runs along the streets, not across the plots
        # (web/cartovox-settlement-overflow.js draws it on the town plan).
        to = (Text("its culvert") if area.get("culverts") else Text("the river") if rivers or beside
              else Text("the shore") if coastal else Text("the low edge of {place}", place=place))
        parts.append(Text(", and what they cannot carry runs along the streets down to {to}", to=to))
    else:
        parts.append(Text("; its drains keep up all year") if wettest == "annual"
                     else Text("; its drains keep up even in {season}", season=_local_season(wettest, lat, getattr(world, "config", None) or {})))
    return Joined(parts, "")


#: A river this large (m^3 a year, about 1,000 m^3/s) is a great river to a
#: town on its bank: a highway for boats and a moat.
GREAT_RIVER_M3YR = 3.15e10


def why_here(data: Mapping[str, Any], roads: int = 0) -> List[Text]:
    """The reasons the ground gives for a town standing where it does,
    read from its own record as a geographer would: water, harbour,
    crossroads, soil, farmland and minerals, then how good its ground scores."""
    reasons: List[Text] = []
    flow = _num(data.get("discharge_m3yr")) or 0.0
    if data.get("site_on") == "river":
        reasons.append(Text("on the bank of a great river") if flow >= GREAT_RIVER_M3YR
                       else Text("on a river"))
    if data.get("port"):
        reasons.append(Text("a sheltered harbour"))
    elif data.get("coastal"):
        reasons.append(Text("on the coast"))
    if roads >= 3:
        reasons.append(Text("where {count} roads meet", count=roads))
    if (_num(data.get("soil_fertility")) or 0.0) >= 0.7:
        reasons.append(Text("fertile soil"))
    if _num(data.get("hinterland_people")):
        reasons.append(Text("farmland that feeds about {count} people", count=_fmt(data.get("hinterland_people"))))
    if (_num(data.get("resource_prospectivity")) or 0.0) >= 0.6:
        reasons.append(Text("minerals within reach"))
    if _num(data.get("suitability")) is not None:
        reasons.append(Text("{share} of the best ground the model scores", share=_pct(data.get("suitability"))))
    return reasons


def _settlement_dossier(world: _World, fid: str) -> Dict[str, Any]:
    settlement = world.settlements_by_id.get(fid)
    if not settlement:
        raise KeyError(f"No settlement {fid!r} in this world")
    data = settlement["data"]
    name = settlement["name"]
    realm_fid = world.settlement_realms.get(fid)
    realm_name = (world.names.get("realms") or {}).get(realm_fid) if realm_fid else None
    subtitle = Joined([bit for bit in (_said(settlement["tier"]), realm_name, data.get("kind")) if bit], " · ")
    dossier = _base("cities", fid, name, subtitle, settlement["lat"], settlement["lon"])
    dossier["edit"] = {"bucket": "settlements", "id": fid}
    cell = world.cell(settlement["lat"], settlement["lon"])
    if settlement["tier"] != "Capital":
        owner = ((cell or {}).get("civilization") or {}).get("realm_id")
        if isinstance(owner, int) and owner >= 0:
            from .provinces import capitals
            if fid not in capitals(world.lore, world.summary, world.names):
                dossier["capital_candidate"] = owner

    facts = [_fact(Text("Where"), world.where(settlement["lat"], settlement["lon"]))]
    authored_faith = any(str(row.get("id")) == fid and row.get("faith")
                         for row in world.lore.get("settlements") or [])
    if not authored_faith and world.settlement_faiths.get(fid):
        facts.append(_fact(Text("Faith"), world.settlement_faiths[fid], DERIVED))
    facts.append(_fact(Text("Character"), str(data.get("kind") or settlement["tier"]), DERIVED))
    from .provinces import of_settlement
    province = of_settlement(world.lore, fid)
    if province:
        from .provinces import custom_terms
        from .divisions import term_word
        word = term_word(province.get("term")) if custom_terms([province]) else Text("Province")
        facts.append(_fact(word, Text("{name}, its seat", name=str(province.get("name")))
                           if province.get("seat_id") == fid else str(province.get("name")),
                           AUTHORED if province.get("authored") else DERIVED))
    # In a world divided deeper than its provinces, the county, barony and so
    # on the town sits in, one fact per level in the realm's own words.
    from .division_pages import chains_of
    from .divisions import named_rows, term_word
    for row in chains_of(named_rows(world.dir)).get(fid) or []:
        facts.append(_fact(term_word(str(row.get("term") or "")),
                           Text("{name}, its seat", name=str(row.get("name")))
                           if row.get("seat_id") == fid else str(row.get("name")),
                           AUTHORED if row.get("authored") else DERIVED))

    lanes_here = [row for row in world.routes_by_endpoint.get(fid, [])
                  if row.get("kind") == "sea lane"]
    if data.get("port") and lanes_here:
        facts.append(_fact(Text("Harbour"), Text("a working port; ships call here"), DERIVED))
    elif data.get("port"):
        # Every port ends a generated lane where another harbour is within
        # reach by sea (settlement._port_sea_lanes); one that is not, or a
        # world whose lanes are only the author's, says what it lacks.
        facts.append(_fact(Text("Harbour"), Text("a sheltered harbour, but no recorded sea lane calls here"), DERIVED))
    elif lanes_here:
        # A sea lane may leave a place with no sheltered harbour of its own:
        # its ships load at the nearest reachable shore.
        away = _num(data.get("shore_distance_km"))
        one = len(lanes_here) == 1
        harbour = (Text("no sheltered harbour of its own; its sea lane leaves from the coast about {distance} away",
                        distance=_km(away)) if one and away
                   else Text("no sheltered harbour of its own; its sea lanes leave from the coast about {distance} away",
                             distance=_km(away)) if away
                   else Text("no sheltered harbour of its own; its sea lane leaves from the coast") if one
                   else Text("no sheltered harbour of its own; its sea lanes leave from the coast"))
        facts.append(_fact(Text("Harbour"), harbour, DERIVED))
    # From the town's centre to the sea's edge, 0 on a cell that touches it
    # (civilization.shore_distance_km); cell centres read a port 33-69 km
    # from the sea. The one reading Find places, Travel and Settlement
    # Studio state too (world/coast_reading.py), with what it was read on.
    from .coast_reading import coast_reading
    shore = _num(data.get("shore_distance_km"))
    reading = coast_reading(data, world.cell_km)
    if reading:
        if reading["on_coast"] and not data.get("port") and not lanes_here:
            facts.append(_fact(Text("Harbour"), Text("no sheltered harbour of its own; not a port"), DERIVED))
        facts.append(_fact(Text("To the sea"), reading["text"], MEASURED, reading["basis"]))
    if _num(data.get("river_distance_to_ocean_km")) is not None and _num(data.get("drainage_km2")):
        # Cell to cell along the river, so a coast town's river is a whole
        # cell long even where the sea touches its cell: say so.
        facts.append(_fact(Text("By river to the sea"), Text("{distance} downstream",
                                                              distance=_km(data.get("river_distance_to_ocean_km"))),
                           DERIVED,
                           Text("along the river between map-cell centres, about {cell} km apart",
                                cell=Figure(reading['cell_km'], ","))
                           if reading and reading.get("cell_km") else ""))
    built = _built_area_at(world, settlement["row"], settlement["col"])
    if built is not None:
        place = "the town" if settlement["tier"] == "Town" else "the city"
        coastal = shore is not None and shore <= 0
        facts.append(_fact(Text("Drains"), _drains_text(world, built, settlement["lat"], place, coastal), DERIVED,
                           Text("built ground you described; drains sized for a design storm over it, "
                                "set against the season's average flow, so overflow is a flooding risk, not a forecast")))
    city_people = _built_people(world, fid)
    if city_people is not None:
        facts.append(_built_people_fact(city_people, data.get("population")))
    elif _num(data.get("population")):
        # Grown where its roads meet or cross its river (settlement_population.grow_at_crossroads).
        growth = _num((data.get("crossroads") or {}).get("growth")) or 0.0
        if (_num(data.get("ground_population")) or 0.0) >= (_num(data.get("population")) or 0.0):
            growth = 0.0  # held at its tier's ceiling, or not grown
        basis = (Text("sized from the farmland nearer to it than to any other place, its market and its trade, "
                      "then grown {share} where its roads meet or cross its river; a pre-industrial reference, "
                      "not a census", share=_pct(growth)) if growth > 0 else
                 Text("sized from the farmland nearer to it than to any other place, its market "
                      "and its trade; a pre-industrial reference, not a census"))
        facts.append(_fact(Text("People"), Text("about {count}", count=_fmt(data.get("population"))), SUGGESTION,
                           basis))
    roads_here = sum(1 for row in world.routes_by_endpoint.get(fid, []) if row.get("kind") == "road")
    reasons = why_here(data, roads_here)
    if reasons:
        facts.append(_fact(Text("Why people settled here"), Joined(reasons, "; "), DERIVED))
    # The world's own sketch of its plan gives way to the city the author built:
    # its quarters and walls are in The city below.
    plan = world.city_plans.get(fid) if city_people is None else None
    if plan:
        why = str(plan.get("why") or "").rstrip("; ")
        values = dict(style=plan.get("style") or Text("streets"), radius=_fmt(plan.get("radius_km"), 1))
        facts.append(_fact(Text("Plan"), Text("{style} within about {radius} km; {why}", why=why, **values) if why
                           else Text("{style} within about {radius} km", **values), DERIVED))
        if plan.get("quarters"):
            facts.append(_fact(Text("Quarters"), ", ".join(map(str, plan["quarters"])), SUGGESTION))
    # What the author wrote leads the dossier. Everything below it is the
    # world explaining itself; this is the one part that is theirs, and a
    # reader who wrote it should not have to scroll past nine sections of
    # measurements to find it again.
    written = _section("written", Text("What you have written"),
                       _authored_settlement_facts(world, fid), status=AUTHORED)
    if written:
        dossier["sections"].append(written)
    dossier["sections"].append(_section("place", Text("The place"), facts))
    from .town_services import saved_roster
    roster = saved_roster(world.lore, fid)
    if roster:
        kept = []
        for key, label in (("inns", "Inns and taverns"), ("smithies", "Smithies"), ("guilds", "Guilds"),
                           ("notables", "Notable people"), ("townsfolk", "Townsfolk")):
            names = [row if isinstance(row, str) else row["name"] for row in roster.get(key, [])]
            if names:
                kept.append(_fact(Text(label), Joined(names, " · "), AUTHORED))
        for service in roster.get("services", []):
            fact = _fact(service["what"], str(service["count"]), AUTHORED, service["why"])
            for display, source in (("label", "what"), ("note", "why")):
                if source in service.get("i18n", {}):
                    fact.setdefault("i18n", {})[display] = service["i18n"][source]
            kept.append(fact)
        dossier["sections"].append(_section("roster", Text("Services and townsfolk"), kept, status=AUTHORED))
    dossier["sections"].append(_market_section(world, fid))
    # Who holds the town: its own section, which a player vault leaves out.
    from .regiments import at_station, describe
    dossier["sections"].append(_section("armies", Text("Garrison"), [
        _fact(Text("Garrison") if regiment.get("kind") == "army" else Text("Fleet"),
              f"{regiment.get('name')}: {describe(regiment)}",
              AUTHORED if regiment.get("authored") else SUGGESTION)
        for regiment in at_station(world.lore, fid)]))
    name_section, pronunciation = _name_section(world, "cities", fid, name)
    dossier["pronunciation"] = pronunciation
    dossier["sections"].append(name_section)
    dossier["sections"].append(_name_build_section(world, "cities", fid, settlement["lat"], settlement["lon"]))
    dossier["sections"].extend(_climate_sections(world, cell, settlement["lat"], settlement["lon"], data))

    # Livelihood
    facts = []
    domestication = (cell or {}).get("domestication") or {}
    origin = domestication.get("first_origin") or domestication.get("local_cradle") or {}
    if origin.get("founder_crops"):
        # The package a farming cradle domesticated, carried up to thousands of
        # km: not what this town grows ("fibre plant" at towns whose market has
        # no fibre). Its own fields are its market's goods.
        from .civilization import settlement_too_cold, settlement_too_dry, too_cold_by_seasons
        # The verdict the town's kind was chosen on, which its market and
        # city plan read too.
        crops = ", ".join(map(str, origin["founder_crops"])).lower()
        founder = (Text("{crops} — none ripens here; too cold to farm in the seasons wet enough to grow in", crops=crops)
                   if settlement_too_cold(data) and too_cold_by_seasons(data)
                   else Text("{crops} — none ripens here; too cold to farm", crops=crops) if settlement_too_cold(data)
                   else Text("{crops} — none ripens here; too dry to farm, with no river, lake, oasis or spring "
                             "near enough to water fields", crops=crops)
                   if settlement_too_dry(data) else crops)
        facts.append(_fact(Text("Founder crops"), founder, DERIVED,
                           Text("the package first domesticated at the farming cradle whose reach covers this place; "
                                "what this town's own ground grows is in its market's goods")))
    if _num(domestication.get("farming_potential")) is not None:
        potential = _num(domestication.get("farming_potential"))
        # The saved "farming potential" is the strength of the wild founder-
        # crop package a farming cradle could start from (the inspector's
        # "Farming package strength"), not whether fields grow here. Read as
        # farming, it called towns with good growing seasons, in rain-fed
        # farming country, herders; the growing seasons are the Agricultural
        # calendar's to tell.
        strength = _pct(potential)
        facts.append(_fact(Text("Wild crop package"),
                           Text("{share} strength — a rich founder-crop package", share=strength) if potential > 0.6
                           else Text("{share} strength — a partial founder-crop package", share=strength)
                           if potential > 0.25
                           else Text("{share} strength — few wild crops worth domesticating", share=strength), DERIVED,
                           Text("how much a first farming people could domesticate from the wild here; "
                                "not how well fields grow")))
    # What waters its fields, as the inspector and the Agricultural calendar
    # read it: a reliable river or lake, an oasis or spring, or a river's flood.
    irrigation = ((cell or {}).get("hydrology") or {}).get("irrigation") or {}
    from .civilization import settlement_too_cold
    if irrigation.get("text") and not settlement_too_cold(data):
        facts.append(_fact(Text("Irrigation"), irrigation["text"], DERIVED,
                           Text("the Agricultural calendar's irrigation within reach of this town")))
    biome = ((cell or {}).get("ecology") or {}).get("biome") or data.get("biome")
    try:
        from .biome_traits import TERRAN_TRADE_GOODS
        from .biomes import BIOME_INDEX, BIOME_NAMES
        key = None
        if biome in BIOME_NAMES:
            index = BIOME_NAMES.index(biome)
            key = next((k for k, v in BIOME_INDEX.items() if v == index), None)
        if key and TERRAN_TRADE_GOODS.get(key):
            facts.append(_fact(Text("The land gives"), TERRAN_TRADE_GOODS[key], DERIVED))
    except ImportError:  # pragma: no cover
        pass
    resources = (cell or {}).get("geological_resources") or {}
    try:
        from world.travel_settings import RESOURCE_TRADE_GOODS
        primary = str(resources.get("primary") or "")
        goods = RESOURCE_TRADE_GOODS.get(primary)
        if goods and _num(resources.get("prospectivity")) and _num(resources.get("prospectivity")) > 0.3:
            if _worked_here(world, fid, primary):
                facts.append(_fact(Text("The ground gives"), goods, DERIVED))
            else:
                facts.append(_fact(Text("The ground could give"), Text(
                    "{goods} — a {share} prospect; no worked deposit supplies its market yet",
                    goods=goods, share=_pct(resources.get("prospectivity"))), MODELLED))
    except ImportError:  # pragma: no cover
        pass
    dossier["sections"].append(_section("livelihood", Text("Livelihood"), facts))
    dossier["sections"].append(_foodways_section(world, f"cities:{fid}"))

    people, related, language = _people_section(world, realm_fid)
    dossier["sections"].append(people)
    dossier["related"].extend(related)
    dossier["lexicon"] = _lexicon(world, language or (pronunciation or {}).get("language") or "")
    dossier["sections"].append(_sky(world, settlement["lat"], cell))
    dossier["seasons"] = _seasons(world, settlement["lat"], settlement["lon"], cell)
    dossier["senses"] = _senses(world, cell, data, fid)
    dossier["neighbours"] = _neighbours_for_settlement(world, settlement)
    dossier["landmarks"] = _nearby_landmarks(world, settlement["lat"], settlement["lon"])
    natural = (cell or {}).get("natural_region") or {}
    if natural.get("id"):
        dossier["related"].append({"id": f"lands:{natural['id']}", "name": natural.get("name"), "kind": "lands",
                                   "relation": Text("lies in")})
    if biome:
        try:
            from .biomes import BIOME_NAMES
            if biome in BIOME_NAMES:
                dossier["related"].append({"id": f"biomes:{BIOME_NAMES.index(biome)}", "name": _word(biome),
                                           "kind": "biomes", "relation": Text("biome")})
        except ImportError:  # pragma: no cover
            pass
    dossier["sections"].append(_story_material(world, name, realm_name=realm_name or "", realm_fid=realm_fid or ""))
    why = ((cell or {}).get("why_here") or {}).get("targets") or []
    for target in why:
        if isinstance(target, Mapping) and target.get("id") == "settlement" and target.get("summary"):
            dossier["caveats"].append(str(target["summary"]))
            break
    page = world.page_for("cities", name)
    if page:
        dossier["pages"].append(page)
    if realm_name:
        handbook = world.handbook_for(realm_name)
        if handbook:
            dossier["pages"].append(handbook)
    dossier["figures"] = _figures_for(world, fid, name)
    # The arms are the place's, not part of what the author wrote, which
    # leads the dossier on its own.
    _arms_part(world, dossier, "places", world.place_arms.get(fid),
               next((section["facts"] for section in dossier["sections"]
                     if isinstance(section, dict) and section.get("id") != "written"
                     and isinstance(section.get("facts"), list)), None))
    _city_part(world, dossier, fid, data.get("population"))
    return _finish(world, dossier)


def _relations_section(lore: Mapping[str, Any]) -> Dict[str, Any]:
    """The realm's stance toward the others (world/diplomacy.py), neutral left out."""
    from .diplomacy import LABELS, STANCES
    facts = []
    if lore.get("overlord"):
        facts.append(_fact(Text("Overlord"), str(lore["overlord"]), AUTHORED))
    if lore.get("vassals"):
        facts.append(_fact(Text("Vassals"), ", ".join(map(str, lore["vassals"])), AUTHORED))
    grouped: Dict[str, List[Mapping[str, Any]]] = {}
    for item in lore.get("relations") or []:
        # The realms an ocean keeps out of contact are said once, in Known
        # world, as diplomacy.notable says them (an author's own No contact
        # is still listed).
        if isinstance(item, Mapping) and item.get("stance") == "no contact" \
                and not item.get("authored") and lore.get("known_world"):
            continue
        if isinstance(item, Mapping) and item.get("stance") not in (None, "neutral"):
            grouped.setdefault(str(item["stance"]), []).append(item)
    for stance in STANCES:
        rows = grouped.get(stance) or []
        # One author's decision cannot promote other suggested relations in
        # the same stance group into authored canon.
        for authored in (True, False):
            members = [row for row in rows if bool(row.get("authored")) == authored]
            if members:
                label = (Text("{stance} (suggested)", stance=_said(LABELS[stance]))
                         if not authored and any(row.get("authored") for row in rows) else _said(LABELS[stance]))
                facts.append(_fact(label, ", ".join(str(row.get("name")) for row in members),
                                   AUTHORED if authored else SUGGESTION))
    return _section("relations", Text("Relations"), facts)


def _provinces_section(world: _World, realm: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The realm's provinces (world/provinces.py), the capital's first."""
    from .provinces import of_realm, level_label
    rows = sorted(of_realm(world.lore, str(realm.get("id") or "")),
                  key=lambda row: (not row.get("capital"), -(_num(row.get("share_pct")) or 0.0)))
    facts = []
    for row in rows:
        count = len(row.get("settlements") or [])
        values = dict(seat=row.get("seat"), count=count, area=_fmt(row.get("area_km2")),
                      share=_fmt(row.get("share_pct"), 1))
        value = (Text("seat {seat} · {count} settlement · {area} km², {share}% of the realm", **values) if count == 1
                 else Text("seat {seat} · {count} settlements · {area} km², {share}% of the realm", **values))
        # What the author wrote rides as the note, which a player vault
        # leaves out: a province's lord and its trouble are the GM's.
        facts.append(_fact(str(row.get("name")), value, AUTHORED if row.get("authored") else DERIVED,
                           str(row.get("description") or "")))
    return _section("provinces", level_label(rows), facts)


def _divisions(world: _World) -> List[Dict[str, Any]]:
    """Every province (level 1) and every division below them, named."""
    from .divisions import named_rows
    rows = [{**row, "level": 1} for row in world.lore.get("provinces") or []
            if isinstance(row, Mapping) and row.get("id")]
    return rows + named_rows(world.dir)


def _division_subtitle(row: Mapping[str, Any]) -> str:
    from .divisions import term_word
    word = term_word(str(row.get("term") or ""))
    within = row.get("parent_name") if int(row.get("level") or 1) > 1 else row.get("realm_name")
    return Text("{term} in {place}", term=word, place=within) if within else word


def _division_dossier(world: _World, fid: str) -> Dict[str, Any]:
    """A province or a division below one: where it is, what it holds, what
    it is part of and what it is divided into."""
    from .divisions import term_word
    rows = _divisions(world)
    row = next((item for item in rows if str(item.get("id")) == fid), None)
    if row is None:
        raise KeyError(f"No division {fid!r} in this world")
    level = int(row.get("level") or 1)
    word = term_word(str(row.get("term") or ""))
    label = row.get("label") or {}
    lat, lon = label.get("lat"), label.get("lon")
    dossier = _base("divisions", fid, str(row.get("name") or fid), _division_subtitle(row), lat, lon)
    realm_fid = next((key for key, realm in world.lore_realm_by_fid.items()
                      if str(realm.get("id")) == str(row.get("realm_id"))), None)
    status = AUTHORED if row.get("authored") else DERIVED
    seat = str(row.get("seat") or "")
    if row.get("capital"):
        seat = Text("{seat}, the realm's capital", seat=seat)
    elif row.get("manor"):
        seat = Text("{seat}, a manor rather than a town", seat=seat)
    within = row.get("parent_name") if level > 1 else row.get("realm_name")
    count = len(row.get("settlements") or [])
    facts = [
        _fact(Text("Kind"), Text("{term}, level {level} below the realm", term=word, level=level), DERIVED),
        _fact(Text("Realm"), str(row.get("realm_name") or ""), DERIVED),
        _fact(Text("Part of"), str(row.get("parent_name") or ""), DERIVED) if level > 1 else None,
        _fact(Text("Seat"), seat, DERIVED),
        _fact(Text("Area"), Text("{area}, {share}% of {place}", area=_km2(row.get("area_km2")),
                                 share=_fmt(row.get("share_pct"), 1), place=within or Text("its realm")), DERIVED),
        _fact(Text("Settlements"), Text("{count} settlement", count=count) if count == 1
              else Text("{count} settlements", count=count), DERIVED),
    ]
    if row.get("generated_name") and row.get("generated_name") != row.get("name"):
        facts.append(_fact(Text("Generated as"), str(row["generated_name"]), DERIVED))
    dossier["sections"].append(_section("division", Text("The {term}", term=word.lower()), [fact for fact in facts if fact]))
    if row.get("description"):
        dossier["sections"].append(_section("description", Text("What it is"), paragraphs=[str(row["description"])],
                                            status=status))
    parts = sorted((item for item in rows if str(item.get("parent_id")) == fid),
                   key=lambda item: (not item.get("capital"), -(_num(item.get("share_pct")) or 0.0)))
    if parts:
        part_word = term_word(str(parts[0].get("term") or ""))
        dossier["sections"].append(_section("parts", Text("Divided into {count}", count=len(parts)), [
            _fact(str(item.get("name")), Text("seat {seat} · {area}, {share}%", seat=item.get("seat"),
                                              area=_km2(item.get("area_km2")), share=_fmt(item.get("share_pct"), 1)),
                  AUTHORED if item.get("authored") else DERIVED, str(item.get("description") or ""))
            for item in parts]))
        for item in parts:
            dossier["related"].append({"id": f"divisions:{item['id']}", "name": item.get("name"), "kind": "divisions",
                                       "relation": Text("a {term} of it", term=part_word.lower())})
    if level > 1:
        dossier["related"].insert(0, {"id": f"divisions:{row.get('parent_id')}", "name": row.get("parent_name"),
                                      "kind": "divisions", "relation": Text("part of it")})
    if realm_fid:
        dossier["related"].insert(0, {"id": f"realms:{realm_fid}", "name": row.get("realm_name"),
                                      "kind": "realms", "relation": Text("its realm")})
    for sid in row.get("settlements") or []:
        place = world.settlements_by_id.get(sid)
        if place:
            dossier["related"].append({"id": f"cities:{sid}", "name": place["name"], "kind": "cities",
                                       "relation": Text("its seat") if sid == row.get("seat_id")
                                       else _said(place["tier"].lower())})
    dossier["child_map"] = {"region_id": f"division:{fid}", "name": str(row.get("name") or fid)}
    if lat is not None:
        cell = world.cell(lat, lon)
        dossier["seasons"] = _seasons(world, lat, lon, cell)
        dossier["senses"] = _senses(world, cell, {})
    return _finish(world, dossier)


def _armies_section(world: _World, realm: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The realm's regiments and fleets (world/regiments.py): the world's are suggestions."""
    from .regiments import describe, of_realm, evidence_text, personnel_complete
    rows = sorted(of_realm(world.lore, str(realm.get("id") or "")),
                  key=lambda row: (row.get("kind") != "army", -int(row.get("total") or 0)))
    if not rows and not (world.lore.get('military_reference') or {}).get('realms', {}).get(str(realm.get('id'))):
        return None
    men = sum(int(row.get("total") or 0) for row in rows)
    ships = sum(int((row.get("units") or {}).get("warships") or 0) for row in rows)
    facts = [_fact(Text("Under arms") if personnel_complete(rows) else Text("Recorded personnel (crew incomplete)"),
                   Text("{men}, and {ships} warships", men=Figure(men, ","), ships=Figure(ships, ",")) if ships else f"{men:,}",
                   AUTHORED if any(row.get("authored") for row in rows) else SUGGESTION)]
    facts.append(_fact(Text('Suggestion basis'), evidence_text(world.lore, realm.get('id')), SUGGESTION))
    for row in rows:
        # The author's notes ride as the note, which a player vault leaves out.
        facts.append(_fact(str(row.get("name")), Text("{unit} · at {station}", unit=describe(row),
                                                      station=row.get("station_name")),
                           AUTHORED if row.get("authored") else SUGGESTION, str(row.get("notes") or "")))
    return _section("armies", Text("Armies and fleets"), facts)


def _trade_section(world: _World, realm: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """What the realm's markets sell that is dear elsewhere, and what they must buy."""
    from .markets import realm_members, realm_trade
    trade = realm_trade(world.lore, str(realm.get("id") or ""))
    untraded = trade.get("untraded_specialties") or []
    passed = ""
    if trade.get("passed_on"):
        cities = world.names.get("cities") or {}
        realm_names = {str(row.get("id")): str(row.get("name")) for row in world.lore.get("realms") or []
                       if isinstance(row, Mapping)}
        homes = {key: realm_id for realm_id in realm_names
                 for key in realm_members(world.lore, realm_id) or ()}
        towns = [Text("{town} (of {realm})", town=cities.get(key) or key, realm=realm_names[homes[key]])
                 if key in homes else Text("{town} (of no realm)", town=cities.get(key) or key)
                 for key in trade.get("passed_on_from") or []]
        shown = towns[:3] + ([Text("{count} more", count=len(towns) - 3)] if len(towns) > 3 else [])
        where = (Text("{first} and {second}", first=Joined(shown[:-1], ", "), second=shown[-1]) if len(shown) > 1
                 else shown[0] if shown else Text("towns beyond its borders"))
        passed = Text("{goods} — from {where}", goods=", ".join(trade["passed_on"]), where=where)
    specialties_note = Text("proposed names and descriptions based on the realm's own towns' goods")
    # A sea catch whose town no market reaches by recorded route
    # (world/markets.py ``catch_note``).
    if len(untraded) == 1:
        specialties_note = Text("proposed names and descriptions based on the realm's own towns' goods; {catch} is a "
                                "sea catch whose town no market is within reach of by recorded route, so it is not "
                                "traded", catch=_and(untraded))
    elif untraded:
        specialties_note = Text("proposed names and descriptions based on the realm's own towns' goods; {catch} are "
                                "sea catches whose towns no market is within reach of by recorded route, so they are "
                                "not traded", catch=_and(untraded))
    return _section("trade", Text("Trade"), [
        _fact(Text("Possible exports"), ", ".join(trade["exports"]), MODELLED,
              Text("goods made on the realm's own ground or in its market towns that cost more at reachable markets; "
                   "demand and shipments are not established")),
        _fact(Text("Passed on from beyond its borders"), passed, MODELLED,
              Text("goods its markets collect only from towns outside the realm, which bring them there because no "
                   "market of their own lies within reach; they cost more at reachable markets")),
        _fact(Text("Possible imports"), ", ".join(trade["imports"]), MODELLED,
              Text("nonlocal goods with higher estimated access costs; actual purchases are not established")),
        _fact(Text("Suggested specialties"), ", ".join(trade.get("specialties") or []), SUGGESTION, specialties_note)])


#: How sure each line of the cuisine sheet is (world/foodways.py).
_FOODWAYS_STATUS = {"building": MEASURED, "farming": MODELLED, "trade": MODELLED}


def _foodways_section(world: _World, entry_id: str) -> Optional[Dict[str, Any]]:
    """What the place eats, burns, wears and builds with (world/foodways.py),
    and a few lines to set a table with."""
    from .foodways import sheet
    try:
        value = sheet(world.dir, entry_id, world=world)
    except (KeyError, OSError, ValueError):
        return None
    facts = []
    for group in value["groups"]:
        parts = [Text("{label} ({detail})", label=row["label"], detail=row["detail"]) if row.get("detail")
                 else row["label"] for row in group["rows"]]
        note = {"trade": Text("what its markets buy from elsewhere and where it is cheapest; purchases are "
                              "not established"),
                "building": Text("modelled bedrock under its land, and the timber its towns or wild "
                                 "woods give"),
                "farming": Text("the farming hearth whose founder crops reached most of its fields")}.get(
            group["id"], Text("goods its markets credit to its own towns, and wild species whose ranges "
                              "cover its land"))
        facts.append(_fact(group["title"], Joined(parts, "; "), _FOODWAYS_STATUS.get(group["id"], DERIVED), note))
    paragraphs = [Joined(value["table"], " ")] if value["table"] else []
    return _section("foodways", Text("Cuisine and material culture"), facts, paragraphs)


def _collection_note(way: Optional[Mapping[str, Any]]) -> str:
    """How a town's goods reach its market, from the way it was assigned by
    (world/markets.py ``collection_paths``)."""
    from .markets import REACH_KM
    way = way or {}
    basis = way.get("basis")
    if basis in ("recorded_route", "recorded_route_other_realm") and way.get("cost_km") is not None:
        values = dict(cost=f"{way['cost_km']:,.0f}", distance=f"{way['distance_km']:,.0f}")
        if basis == "recorded_route":
            return Text("the market it reaches most cheaply along recorded routes, {cost} road-equivalent km "
                        "({distance} km of road, sea lane or railway); collection along it is assumed, not observed",
                        **values)
        return Text("no market of its own realm is within reach by recorded route; the cheapest of any realm, "
                    "{cost} road-equivalent km ({distance} km of road, sea lane or railway); collection along it "
                    "is assumed, not observed", **values)
    if basis == "no_recorded_route":
        return Text("no recorded route within {reach} road-equivalent km of any market; joined the nearest by "
                    "distance ({distance} km), so its goods are listed there but not priced",
                    reach=Figure(REACH_KM, ",.0f"), distance=Figure(way.get('straight_line_km') or 0, ",.0f"))
    if basis == "straight_line_proxy":
        return Text("nearest market of its realm by straight line; this world saved no routes, so access is unverified")
    return Text("nearest market in its realm when assigned; local collection is assumed, not proven by a route")


def _landing_note(way: Optional[Mapping[str, Any]], market: str) -> str:
    """Why a coastal town's sea catch goes to another market than its own
    (world/markets.py ``landing_paths``)."""
    way = way or {}
    if way.get("basis") == "straight_line_proxy":
        return Text("{market}, its own market, lies inland and collects nothing from the sea; the nearest coastal "
                    "market by straight line, since this world saved no routes, so access is unverified", market=market)
    values = dict(market=market, cost=f"{way.get('cost_km') or 0:,.0f}", distance=f"{way.get('distance_km') or 0:,.0f}")
    if way.get("basis") == "recorded_route":
        return Text("{market}, its own market, lies inland and collects nothing from the sea; the coastal market it "
                    "reaches most cheaply along recorded routes, {cost} road-equivalent km ({distance} km of road, "
                    "sea lane or railway); landing is assumed, not observed", **values)
    return Text("{market}, its own market, lies inland and collects nothing from the sea; no coastal market of its "
                "own realm is within reach by recorded route; the cheapest of any realm, {cost} road-equivalent km "
                "({distance} km of road, sea lane or railway); landing is assumed, not observed", **values)


def _carried_note(way: Optional[Mapping[str, Any]], market: str, goods: List[str]) -> str:
    """Why a coastal town's sea catch is landed at the town and carried
    inland (world/markets.py ``carried_inland``): its own market lies inland
    and no coastal market is within reach to land it."""
    from .markets import REACH_KM, label
    way = way or {}
    named = _and([label(good) for good in goods])
    legacy = way.get("basis") == "straight_line_proxy"
    reason = (f"{market}, its own market, lies inland and collects nothing from the sea, and "
              + ("no market of this world lies on the coast to land it" if legacy else
                 f"no coastal market is within {REACH_KM:,.0f} road-equivalent km by recorded route to land it")
              + f"; its {named} {'is' if len(goods) == 1 else 'are'} landed here and carried inland, bought by "
              f"{market} along ")
    if legacy:
        road = "the straight line here, since this world saved no routes, so access is unverified"
    else:
        road = (f"the way this town's goods go there ({way.get('cost_km') or 0:,.0f} road-equivalent km, "
                f"{way.get('distance_km') or 0:,.0f} km of road, sea lane or railway)")
    return (f"{reason}{road}, and by any other market within reach of this town; collected at none; "
            "landing is assumed, not observed")


def _and(items: List[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return f"{', '.join(items[:-1])} and {items[-1]}" if len(items) > 1 else "".join(items)


def _supplier(world: _World, item: Mapping[str, Any]) -> str:
    """"from Bababad", or "from Gulloy, which trades at Bababad", as the codex
    says it (world/markets.py ``supplier``)."""
    from .markets import supplier
    return supplier(item, world.names.get("cities") or {})


def _market_section(world: _World, fid: str) -> Optional[Dict[str, Any]]:
    """The market a settlement is, or trades at (world/markets.py)."""
    from .markets import (NOT_TRADED, REACH_KM, carried_inland, catch_note, goods_line, label, landing_of,
                          market_of, price_line, CURRENCY_LIMITS, specialty_line, unlanded_catch)
    market = market_of(world.lore, fid)
    authored = (world.lore.get("town_specialties") or {}).get(fid)
    author_facts = ([_fact(Text("Author specialty"), str(authored.get("name") or "")
                          + (f" — {authored['description']}" if authored.get("description") else ""), AUTHORED,
                          Text("author narrative; does not establish goods, production, sea catch or transport routes"))]
                    if isinstance(authored, Mapping) else [])
    if not market:
        return _section("market", Text("Specialty"), author_facts) if author_facts else None
    # What the place is known for by name, drawn from its ground (a town's
    # wine, a port's pearls, the stones of a worked deposit).
    specialties = [item for item in market.get("specialties") or [] if isinstance(item, Mapping)]
    own = next((item for item in specialties if item.get("settlement") == fid), None)
    known = ([_fact(Text("Suggested specialty"), specialty_line(own), SUGGESTION,
                    Text("a proposed specialty based on local goods potential; remove its good from the market to "
                         "set it aside"))]
             if own else [])
    if market.get("settlement") != fid:
        landing = landing_of(world.lore, fid)
        unlanded = unlanded_catch(world.lore, fid)
        carried = carried_inland(world.lore, fid)
        catch = ([_fact(Text("Sea catch landed at"), str(landing[0].get("name")), MODELLED,
                        _landing_note(landing[1], str(market.get("name"))))] if landing else [])
        if carried:
            # No coastal market is within reach to land its catch: it is
            # landed here and carried inland (world/markets.py
            # ``carried_inland``), whatever its specialty.
            catch = [_fact(Text("Sea catch landed at"), Text("here, and carried inland"), MODELLED,
                           _carried_note((market.get("collection_paths") or {}).get(fid), str(market.get("name")),
                                         carried))]
        if unlanded:
            # Nor does any market reach it to carry its catch inland
            # (world/markets.py ``unlanded_catch``), whatever its specialty.
            catch = [_fact(Text("Sea catch landed at"), Text("no market"), MODELLED,
                           f"{market.get('name')}, its own market, lies inland and collects nothing from the sea; "
                           f"no coastal market is within {REACH_KM:,.0f} road-equivalent km by recorded route to "
                           "land it, and no market is within reach of this town by recorded route to carry it "
                           f"inland; its {_and([label(good) for good in unlanded])} "
                           f"{'is' if len(unlanded) == 1 else 'are'} not traded in this model")]
        where = catch_note(world.lore, own) if own else ""
        if where == NOT_TRADED:
            known = [_fact(Text("Suggested specialty"), specialty_line(own), SUGGESTION,
                           Text("a proposed specialty based on local goods potential; its catch is landed at no market, "
                                "and no market reaches this town to carry it inland, so it is not traded in this model"))]
        elif where and own.get("good") in carried:
            known = [_fact(Text("Suggested specialty"), specialty_line(own), SUGGESTION,
                           Text("a proposed specialty based on local goods potential; its catch is landed here and "
                                "carried inland, collected at no market, so no market's goods list it to strike"))]
        elif where and landing:
            known = [_fact(Text("Suggested specialty"), specialty_line(own), SUGGESTION,
                           Text("a proposed specialty based on local goods potential; remove its good from the market "
                                "of {market}, where it is landed, to set it aside", market=landing[0].get("name")))]
        return _section("market", Text("Market"), [
            _fact(Text("Local collection market"), str(market.get('name')), MODELLED,
                  _collection_note((market.get("collection_paths") or {}).get(fid)))] + catch + known + author_facts)
    status = AUTHORED if (market.get("field_status") or {}).get("famous_for") == "author" else SUGGESTION
    others = [str(item.get("name")) for item in specialties if item is not own and item.get("name")]
    # A coastal town of an inland market keeps its name for its catch, which
    # is landed at a coastal market (and sold there), at the town itself
    # (and carried inland) or at none (and not traded), never collected here
    # (world/markets.py ``catch_note``).
    wheres = [("carried" if item.get("good") in carried_inland(world.lore, str(item.get("settlement") or ""))
               else catch_note(world.lore, item)) for item in specialties if item is not own]
    elsewhere = sum(1 for where in wheres if where and where not in (NOT_TRADED, "carried"))
    inland = wheres.count("carried")
    untraded = wheres.count(NOT_TRADED)
    offshore = ([f"{elsewhere} {'is a sea catch' if elsewhere == 1 else 'are sea catches'} landed at a coastal "
                 "market, not collected here"] if elsewhere else []) + (
                [f"{inland} {'is a sea catch' if inland == 1 else 'are sea catches'} landed at "
                 f"{'its' if inland == 1 else 'their'} own town and carried inland, not collected here"]
                if inland else []) + (
                [f"{untraded} {'is a sea catch of a town' if untraded == 1 else 'are sea catches of towns'} no "
                 "market is within reach of by recorded route, not traded"] if untraded else [])
    stranded = sum((way or {}).get("basis") == "no_recorded_route"
                   for way in (market.get("collection_paths") or {}).values())
    count = len(market.get('towns') or [])
    landed = len(market.get("landing_paths") or {})
    # Its own coastal towns' catch it does not collect (world/markets.py
    # ``carried_inland``, ``unlanded_catch``).
    carried_towns = len(market.get("carried_inland") or {})
    unlanded_towns = len(market.get("unlanded_catch") or {})
    notes = ([f"{stranded} of them {'has' if stranded == 1 else 'have'} no recorded route here; "
              "their goods are listed but not priced"] if stranded else []) + (
             [f"it also lands the sea catch of {landed} coastal town{'' if landed == 1 else 's'} whose own "
              f"market{' is' if landed == 1 else 's are'} inland"] if landed else []) + (
             [f"it lies inland and collects no sea catch: {carried_towns} of its coastal towns "
              f"land{'s' if carried_towns == 1 else ''} {'its' if carried_towns == 1 else 'their'} catch at home, "
              "whence it is carried inland and bought here along the town's road"] if carried_towns else []) + (
             [f"no market is within reach of {unlanded_towns} of its coastal towns by recorded route, so "
              f"{'its' if unlanded_towns == 1 else 'their'} catch is not traded"] if unlanded_towns else [])
    tier = market.get("tier")
    facts = [_fact(Text("Market"), Text("a {tier} collecting from {count} town", tier=tier, count=count) if count == 1
                   else Text("a {tier} collecting from {count} towns", tier=tier, count=count), MODELLED,
                   "; ".join(notes)),
             *known, *author_facts,
             _fact(Text("Famous for"), str(market.get("famous_for") or ""), status, str(market.get("notes") or "")),
             _fact(Text("Its towns' specialties"), ", ".join(others[:6]) + (f", and {len(others) - 6} more" if len(others) > 6 else ""),
                   SUGGESTION, "; ".join(["proposed drinks or luxuries, not established production", *offshore])),
             _fact(Text("Potential goods"), goods_line(market), MODELLED,
                   Text("what it is famous for, then what fewest of the world's markets hold; the staples most markets "
                        "hold are summarised. Relative availability only; output, labour, demand and actual shipments "
                        "are not measured")),
             _fact(Text("Possible outside suppliers"), "; ".join(f"{item['label']} ({item['word']}, {_supplier(world, item)})"
                                    for item in market.get("buys") or []), MODELLED,
                   Text("relative cost estimates along the recorded route to the nearest town that makes each good: "
                        "for a craft, the working its dearest input comes from; for bronze, the working it is cast at; "
                        "a sea good of a coastal town whose own market is inland is named by the coastal market it lands "
                        "its catch at, or, where no coastal market is within reach, by that town alone, where it is "
                        "landed and carried inland")
                   if market.get("market_connections") is not None else
                   Text("legacy straight-line access estimates; mapped connectivity is unverified"))]
    facts.append(_fact(Text("Suggested prices") if market.get("currency") else Text("Relative price indices"),
                       "; ".join(price_line(good, price) for good, price in (market.get("prices") or {}).items()),
                       SUGGESTION, CURRENCY_LIMITS))
    if market.get("added"):
        facts.append(_fact(Text("Author-added goods"), ", ".join(label(good) for good in market["added"]), AUTHORED))
    if market.get("removed"):
        facts.append(_fact(Text("Author-excluded goods"), ", ".join(label(good) for good in market["removed"]), AUTHORED))
    basis = market.get("provenance") or {}
    if basis:
        facts.append(_fact(Text("Evidence and limits"), str(basis.get("method", "unknown")).replace("_", " "), MODELLED,
                           str(basis.get("limits") or "")))
    return _section("market", Text("Market"), facts)


def _realm_dossier(world: _World, fid: str) -> Dict[str, Any]:
    realm_names = world.names.get("realms") or {}
    name = realm_names.get(fid)
    if not name:
        raise KeyError(f"No realm {fid!r} in this world")
    lore = world.lore_realm_by_fid.get(fid) or {}
    seat = (lore.get("provenance") or {}).get("seat") or {}
    capital = world.settlements_by_name.get(str(lore.get("capital") or "").casefold())
    lat = seat.get("lat") if seat else (capital["lat"] if capital else None)
    lon = seat.get("lon") if seat else (capital["lon"] if capital else None)
    subtitle = Joined([bit for bit in (_government(lore.get("government_type"), lore),
                                       Text("capital {name}", name=lore["capital"]) if lore.get("capital") else "")
                       if bit], " · ")
    dossier = _base("realms", fid, str(name), subtitle, lat, lon)
    people, related, language = _people_section(world, fid)
    dossier["sections"].append(people)
    dossier["related"].extend(row for row in related if row["kind"] != "realms")
    name_section, pronunciation = _name_section(world, "realms", fid, str(name))
    dossier["pronunciation"] = pronunciation
    dossier["sections"].append(name_section)
    dossier["sections"].append(_name_build_section(world, "realms", fid, lat, lon))
    dossier["edit"] = {"bucket": "realms", "id": str(lore.get("id") or fid)}
    facts = []
    if _num(lore.get("territory_share_pct")) is not None:
        facts.append(_fact(Text("Territory"), Text("{share}% of {basis}", share=_fmt(lore.get("territory_share_pct"), 1),
                                                   basis=_said(LAND_BASIS)), DERIVED))
    for key, label in (("motto", Text("Motto")), ("history", Text("History"))):
        if str(lore.get(key) or "").strip() and _status_of(lore, key, "") == AUTHORED:
            facts.append(_fact(label, _clean_markdown_links(lore[key]), AUTHORED))
    ruler = lore.get("ruler") or {}
    for key, label in (("personality", Text("Ruler's character")), ("secret_motive", Text("Ruler's secret"))):
        if str(ruler.get(key) or "").strip():
            facts.append(_fact(label, _clean_markdown_links(ruler[key]),
                               _status_of(ruler, key, SUGGESTION)))
    if lore.get("strategic_strength"):
        facts.append(_fact(Text("Strength"), _clean_markdown_links(lore["strategic_strength"]),
                           _status_of(lore, "strategic_strength", DERIVED)))
    if lore.get("strategic_vulnerability"):
        facts.append(_fact(Text("Weakness"), _clean_markdown_links(lore["strategic_vulnerability"]),
                           _status_of(lore, "strategic_vulnerability", DERIVED)))
    pressures = lore.get("pressures") or {}
    if pressures.get("settlement_pattern"):
        shore = _num(pressures.get("shore_distance_km"))
        values = dict(pattern=pressures["settlement_pattern"], rain=_mm(pressures.get("annual_rainfall_mm")))
        facts.append(_fact(Text("Heartland"), Text("{pattern}, {rain} of rain", **values) if shore is None
                           else Text("{pattern}, {rain} of rain, on the coast", **values) if shore <= 0
                           else Text("{pattern}, {rain} of rain, {distance} from the coast", distance=_km(shore),
                                     **values), DERIVED))
    for alt in lore.get("government_alternatives") or []:
        if isinstance(alt, Mapping) and alt.get("type"):
            facts.append(_fact(Text("Could be a {kind}", kind=alt["type"]), f"{alt.get('description') or ''}" + (f" (ruler: {alt['ruler_title']})" if alt.get("ruler_title") else ""), SUGGESTION))
    arms = next((row for row in world.summary.get("arms") or []
                 if isinstance(row, Mapping) and row.get("id") == lore.get("id")), None)
    if arms and arms.get("blazon"):
        facts.insert(0, _arms_fact(arms))
    dossier["sections"].append(_section("realm", Text("The realm"), facts))
    dossier["sections"].append(_relations_section(lore))
    dossier["sections"].append(_provinces_section(world, lore))
    for row in _divisions(world):
        if row.get("level") == 1 and str(row.get("realm_id")) == str(lore.get("id")):
            dossier["related"].append({"id": f"divisions:{row['id']}", "name": row.get("name"),
                                       "kind": "divisions", "relation": Text("a province")})
    if lore.get("id"):
        dossier["child_map"] = {"region_id": f"realm:{lore['id']}", "name": str(name)}
    dossier["sections"].append(_armies_section(world, lore))
    dossier["sections"].append(_trade_section(world, lore))
    dossier["sections"].append(_foodways_section(world, f"realms:{fid}"))

    geo = (world.summary.get("realm_geography") or {}).get(fid) or {}
    facts = []
    biomes = [f"{row.get('biome')} {_fmt(row.get('share_pct'), 0)}%" for row in (geo.get("biomes") or []) if isinstance(row, Mapping)]
    if biomes:
        facts.append(_fact(Text("Land"), Joined([Text("{biome} {share}%", biome=_word(row.get("biome")),
                                                      share=_fmt(row.get("share_pct"), 0))
                                                 for row in (geo.get("biomes") or []) if isinstance(row, Mapping)][:6],
                                                ", ")))
    for key, label in (("ranges", Text("Mountains")), ("rivers", Text("Rivers")), ("deserts", Text("Deserts")),
                       ("powers", Text("Places of power"))):
        values = [str(v) for v in (geo.get(key) or [])]
        if values:
            facts.append(_fact(label, ", ".join(values)))
    if geo.get("lake_area_km2") is not None:
        facts.append(_fact(Text("Lakes"), Text("{area} of standing water", area=_km2(geo.get("lake_area_km2")))))
    elif _num(geo.get("lakes")):
        facts.append(_fact(Text("Lakes"), Text("{count} mapped cells of standing water (area not recorded)",
                                               count=_fmt(geo.get("lakes")))))
    regions = [row for row in (geo.get("natural_regions") or []) if isinstance(row, Mapping)]
    if regions:
        facts.append(_fact(Text("Natural regions"), Joined([Text(
            "{name} ({label}, {share}% of the realm)", name=row.get("name"), label=row.get("label"),
            share=_fmt(row.get("share_of_realm_pct"))) for row in regions[:6]], ", ")))
        for row in regions[:8]:
            dossier["related"].append({"id": f"lands:{row.get('id')}", "name": row.get("name"), "kind": "lands",
                                       "relation": Text("{share}% of the realm",
                                                        share=_fmt(row.get("share_of_realm_pct")))})
    dossier["sections"].append(_section("geography", Text("Geography"), facts))

    inside = [row for row in world.settlements if world.settlement_realms.get(row["id"]) == fid]
    inside.sort(key=lambda row: (0 if row["tier"] == "Capital" else 1 if row["tier"] == "Regional centre" else 2, -(_num(row["data"].get("suitability")) or 0.0)))
    for row in inside[:MAX_LIST * 2]:
        tier = _said(row["tier"].lower())
        dossier["related"].append({"id": f"cities:{row['id']}", "name": row["name"], "kind": "cities",
                                   "relation": Text("{tier} · port", tier=tier) if row["data"].get("port") else tier})
    if inside:
        ports = sum(1 for row in inside if row["data"].get("port"))
        dossier["sections"].append(_section("settlements", Text("Settlements"), [
            _fact(Text("Recorded"), Text("{count} settlements, {ports} of them ports", count=len(inside), ports=ports),
                  DERIVED),
            _fact(Text("Capital"), lore.get("capital") or (inside[0]["name"] if inside else "—"), DERIVED),
        ]))
    # Keep the same order as the index, without generating unrelated underground features.
    nearby = {str(value) for key in ("ranges", "rivers", "deserts", "powers")
              for value in geo.get(key) or []}
    for entry in _land_entries(world) + _water_entries(world):
        if entry["kind"] in ("ranges", "rivers", "deserts", "powers") and entry["name"] in nearby:
            dossier["related"].append({"id": entry["id"], "name": entry["name"], "kind": entry["kind"],
                                       "relation": Text("within reach")})
    if lat is not None:
        cell = world.cell(lat, lon, include_hazards=False)
        dossier["seasons"] = _seasons(world, lat, lon, cell)
        dossier["sections"].append(_sky(world, lat, cell))
        dossier["senses"] = _senses(world, cell, capital["data"] if capital else {})
        dossier["neighbours"] = _neighbours_for_settlement(world, capital) if capital else []
    dossier["lexicon"] = _lexicon(world, language or "")
    realm_story = _story_material(world, str(name), realm_name=str(name), realm_fid=fid)
    dossier["sections"].append(realm_story)
    if lore.get("capital"):
        capital_story = _story_material(world, str(lore["capital"]))
        if capital_story:
            # A hook about the realm that names its capital belongs to the
            # realm already: listed twice, the capital's section repeated
            # most of the realm's.
            told = {(item.get("kind"), str(item.get("title"))) for item in (realm_story or {}).get("items") or []}
            capital_story["items"] = [item for item in capital_story["items"]
                                      if (item.get("kind"), str(item.get("title"))) not in told]
        if capital_story and capital_story["items"]:
            capital_story["id"] = "story-capital"
            capital_story["title"] = Text("At the capital, {name}", name=lore["capital"])
            dossier["sections"].append(capital_story)
    dossier["related"].extend(_faith_links(world, fid))
    page = world.page_for("realms", str(name))
    if page:
        dossier["pages"].append(page)
    handbook = world.handbook_for(str(name))
    if handbook:
        dossier["pages"].append(handbook)
    if capital:
        dossier["figures"] = _figures_for(world, capital["id"], capital["name"])
    flag = next((row for row in world.summary.get("flags") or []
                 if isinstance(row, Mapping) and row.get("id") == (lore.get("id") or fid)), None)
    if flag and os.path.isfile(os.path.join(world.dir, str(flag.get("path") or ""))):
        figure = {"path": flag["path"], "label": Text("Flag of {name}", name=name), "kind": "flag"}
        if flag.get("png") and os.path.isfile(os.path.join(world.dir, str(flag["png"]))):
            figure["insert_path"] = flag["png"]
        dossier["figures"].insert(0, figure)
    if arms and os.path.isfile(os.path.join(world.dir, str(arms.get("path") or ""))):
        figure = {"path": arms["path"], "label": Text("Arms of {name}", name=name), "kind": "arms"}
        # Manuscripts embed pictures, so the arms go in as their PNG.
        if arms.get("png") and os.path.isfile(os.path.join(world.dir, str(arms["png"]))):
            figure["insert_path"] = arms["png"]
        dossier["figures"].insert(0, figure)
    return _finish(world, dossier)


def _culture_dossier(world: _World, fid: str) -> Dict[str, Any]:
    culture = world.culture_by_id.get(fid)
    if not culture:
        raise KeyError(f"No culture {fid!r} in this world")
    name = str(culture.get("name") or fid)
    hearth = world.settlements_by_name.get(str(culture.get("primary_hearth") or "").casefold())
    where = hearth or culture.get("centre") or {}
    from .lore import culture_way
    dossier = _base("cultures", fid, name, culture_way(culture.get("archetype"), _status_of(culture, "archetype"))
                    or str(culture.get("way_of_life") or ""), where.get("lat"), where.get("lon"))
    if culture.get("id") and not culture.get("authored"):
        dossier["edit"] = {"bucket": "cultures", "id": str(culture["id"])}

    def st(key: str) -> str:
        return _status_of(culture, key)

    facts = []
    for key, label in (("demonym", Text("One of them")), ("way_of_life", Text("Way of life")),
                       ("naming_language", Text("Naming language")),
                       ("environment", Text("Environment")), ("archetype", Text("Archetype")),
                       ("philosophy", Text("Outlook")), ("history", Text("History")),
                       ("architecture", Text("Architecture")), ("attire", Text("Attire")),
                       ("diet", Text("Diet")), ("taboos", Text("Taboos")), ("military", Text("Arms")),
                       ("burial", Text("Burial"))):
        if culture.get(key) and key in ("environment", "archetype"):
            # The generator's words for a people, in the reader's language.
            facts.append(_fact(label, culture_way(culture[key], st(key)), st(key)))
        elif culture.get(key):
            facts.append(_fact(label, _clean_markdown_links(culture[key]), st(key)))
    unset = [key for key in ("architecture", "attire", "diet", "taboos", "military", "burial") if not culture.get(key)]
    if unset:
        facts.append(_fact(Text("Unwritten"), Text("{fields} — yours to decide", fields=Joined(
            [_UNSET_WORDS[key] for key in unset], ", ")), PROMPT))
    dossier["sections"].append(_section("culture", Text("The culture"), facts))
    realm_names = world.names.get("realms") or {}
    languages = world.names.get("languages") or {}
    language = None
    for realm_fid, lore in world.lore_realm_by_fid.items():
        if str(lore.get("culture_id")) == fid and realm_names.get(realm_fid):
            dossier["related"].append({"id": f"realms:{realm_fid}", "name": realm_names[realm_fid], "kind": "realms",
                                       "relation": Text("realm of this culture")})
            language = language or languages.get(realm_fid)
    if hearth:
        dossier["related"].append({"id": f"cities:{hearth['id']}", "name": hearth["name"], "kind": "cities",
                                   "relation": Text("hearth")})
        cell = world.cell(hearth["lat"], hearth["lon"])
        dossier["sections"].extend(_climate_sections(world, cell, hearth["lat"], hearth["lon"], hearth["data"]))
        dossier["seasons"] = _seasons(world, hearth["lat"], hearth["lon"], cell)
        dossier["senses"] = _senses(world, cell, hearth["data"])
        dossier["figures"] = _figures_for(world, hearth["id"], hearth["name"])
    if language:
        dossier["related"].append({"id": f"tongues:{language}", "name": _tongue_name(world.names, language),
                                   "kind": "tongues", "relation": Text("tongue")})
        dossier["lexicon"] = _lexicon(world, language)
    dossier["sections"].append(_story_material(world, name))
    page = world.page_for("cultures", name)
    if page:
        dossier["pages"].append(page)
    return _finish(world, dossier)


def _faiths(world: _World) -> List[dict]:
    """Every faith the lore records: the author's own and the questions a
    generated world asks of its realms, each of which has its own page."""
    return [row for row in world.lore.get("religions") or []
            if isinstance(row, Mapping) and row.get("id") and row.get("name")]


def _faith_written(faith: Mapping[str, Any]) -> bool:
    """A faith the author holds, or a generated question they have answered."""
    return faith.get("canon_status") == "author_canon" or bool(faith.get("primary_doctrine"))


def _faith_subtitle(faith: Mapping[str, Any]) -> str:
    bits = [str(faith[key]) for key in ("kind", "form") if faith.get(key)]
    if bits:
        return " · ".join(bits)
    return "faith" if _faith_written(faith) else "faith question · unwritten"


def _faith_realm_fids(world: _World, faith: Mapping[str, Any]) -> List[str]:
    """The realms that follow a faith, as gazetteer realm ids (C1, C2, ...).

    An author's faith lists its realms; a generated question names the one
    realm it is asked of, in its name and in its question."""
    realm_names = world.names.get("realms") or {}
    by_lore_id = {str(lore.get("id")): realm_fid for realm_fid, lore in world.lore_realm_by_fid.items()}
    by_name = {str(name).casefold(): str(realm_fid) for realm_fid, name in realm_names.items()}
    fids = [by_lore_id[str(value)] for value in faith.get("follower_realm_ids") or []
            if str(value) in by_lore_id]
    fids += [by_name[str(value).casefold()] for value in faith.get("followers") or []
             if str(value).casefold() in by_name]
    if not fids:
        for key in ("realm_id", "realm"):
            value = str(faith.get(key) or "")
            if value in by_lore_id:
                fids.append(by_lore_id[value])
            elif value.casefold() in by_name:
                fids.append(by_name[value.casefold()])
    if not fids:
        for text, pattern in ((faith.get("name"), r"^Faith question for (.+)$"),
                              (faith.get("author_question"), r"^Does (.+?) recognise ")):
            match = re.match(pattern, str(text or ""))
            if match and match.group(1).casefold() in by_name:
                fids.append(by_name[match.group(1).casefold()])
                break
    return [fid for fid in _uniq(fids) if realm_names.get(fid)]


def _faith_sites(world: _World, faith: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The faith's holy sites: a place of power or a settlement of the same
    name opens its own entry; any other name is listed as written."""
    names = [str(faith.get("sacred_site") or "").strip()]
    names += [str(site).strip() for site in faith.get("holy_sites") or [] if isinstance(site, str)]
    powers = world.names.get("powers") or {}
    out: List[Dict[str, Any]] = []
    for name in _uniq(name for name in names if name):
        site: Dict[str, Any] = {"name": name}
        for index, row in enumerate(world.summary.get("places_of_power") or [], 1):
            if not isinstance(row, Mapping):
                continue
            label = str(powers.get(f"P{index}") or row.get("name") or "")
            if label.casefold() == name.casefold():
                site.update(id=f"powers:P{index}", kind="powers", lat=row.get("lat"), lon=row.get("lon"),
                            what=str(row.get("kind") or "place of power"))
                break
        else:
            town = world.settlements_by_name.get(name.casefold())
            if town:
                site.update(id=f"cities:{town['id']}", kind="cities", lat=town["lat"], lon=town["lon"],
                            what=str(town["tier"]).lower())
        out.append(site)
    return out


def _faith_links(world: _World, fid: str) -> List[Dict[str, Any]]:
    """The faiths a realm follows or is asked about, as related links."""
    return [{"id": f"religions:{faith['id']}", "name": str(faith["name"]), "kind": "religions",
             "relation": Text("faith") if _faith_written(faith) else Text("faith question")}
            for faith in _faiths(world) if fid in _faith_realm_fids(world, faith)]


def _faith_site_links(world: _World, name: str) -> List[Dict[str, Any]]:
    """The faiths that hold this place sacred, as related links."""
    return [{"id": f"religions:{faith['id']}", "name": str(faith["name"]), "kind": "religions",
             "relation": Text("holy site of")}
            for faith in _faiths(world)
            if any(site["name"].casefold() == name.casefold() for site in _faith_sites(world, faith))]


#: A culture's or faith's unwritten fields, as the dossier lists them.
_UNSET_WORDS = {"architecture": Text("architecture"), "attire": Text("attire"), "diet": Text("diet"),
                "taboos": Text("taboos"), "military": Text("military"), "burial": Text("burial"),
                "domain": Text("domain"), "holy_symbol": Text("holy symbol"), "clergy_title": Text("clergy"),
                "primary_doctrine": Text("doctrine"), "commandment": Text("commandment")}


def _held_share(value: Any) -> str:
    return f"{float(value):.0%}" if isinstance(value, (int, float)) else ""


def _religion_dossier(world: _World, fid: str) -> Dict[str, Any]:
    faith = next((row for row in _faiths(world) if str(row["id"]) == fid), None)
    if not faith:
        raise KeyError(f"No faith {fid!r} in this world")
    name = str(faith["name"])
    written = _faith_written(faith)
    canon = faith.get("canon_status") == "author_canon"
    sites = _faith_sites(world, faith)
    realm_fids = _faith_realm_fids(world, faith)
    realm_names = world.names.get("realms") or {}
    # It stands at its holy site, else at the seat of the realm it is asked of.
    centre = faith.get("centre") or next((site for site in sites if site.get("lat") is not None), None) or {}
    if not centre and realm_fids:
        centre = ((world.lore_realm_by_fid.get(realm_fids[0]) or {}).get("provenance") or {}).get("seat") or {}
    dossier = _base("religions", fid, name, _faith_subtitle(faith), centre.get("lat"), centre.get("lon"))
    if not written:
        dossier["kind_label"] = Text("Faith question")
    dossier["edit"] = {"bucket": "religions", "id": fid}

    facts = [_fact(label, faith[key], AUTHORED) for key, label in (
        ("kind", Text("Kind")), ("form", Text("Form")), ("deity", Text("Deity")), ("culture", Text("Culture")),
        ("history", Text("History"))) if faith.get(key)]
    if faith.get("author_question") and not canon:
        facts.append(_fact(Text("The question"), _clean_markdown_links(faith["author_question"]),
                           AUTHORED if written else PROMPT,
                           note="" if written else Text(
                               "Asked of this realm by the generated world; nothing here is canon "
                               "until you answer it.")))
    dossier["sections"].append(_section("faith", Text("The faith"), facts))

    # Tenets: what the author has written, what is still theirs to decide,
    # and the generated world's constrained suggestions beside them.
    tenets = [_fact(label, faith[key], AUTHORED) for key, label in (
        ("domain", Text("Domain")), ("primary_doctrine", Text("Doctrine")), ("commandment", Text("Commandment")),
        ("holy_symbol", Text("Holy symbol")), ("clergy_title", Text("Clergy"))) if faith.get(key)]
    if faith.get("focus_suggestion") and not faith.get("primary_doctrine"):
        tenets.append(_fact(Text("A possible practice"), _clean_markdown_links(faith["focus_suggestion"]),
                            SUGGESTION))
    # An imported faith has no commandment field, so none is asked of it.
    unset = [_UNSET_WORDS[key] for key in ("domain", "holy_symbol", "clergy_title", "primary_doctrine", "commandment")
             if not faith.get(key) and (key != "commandment" or "commandment" in faith)]
    if unset:
        tenets.append(_fact(Text("Unwritten"), Text("{fields} — yours to decide", fields=Joined(unset, ", ")), PROMPT))
    symbols = [{"kind": "symbol", "title": row.get("suggestion"), "text": row.get("basis"), "status": SUGGESTION}
               for row in faith.get("symbol_suggestions") or []
               if isinstance(row, Mapping) and row.get("suggestion") and not faith.get("holy_symbol")]
    dossier["sections"].append(_section("tenets", Text("Tenets"), tenets, items=symbols))

    site_facts = []
    for site in sites:
        bits = [bit for bit in (site.get("what"), world.where(site.get("lat"), site.get("lon"))
                                if site.get("lat") is not None else "") if bit]
        site_facts.append(_fact(site["name"], Joined(bits, " · ") if bits else Text("not a place on the map yet"),
                                AUTHORED if canon else DERIVED))
        if site.get("id"):
            dossier["related"].append({"id": site["id"], "name": site["name"], "kind": site["kind"],
                                       "relation": Text("holy site")})
    if not sites:
        site_facts.append(_fact(Text("Holy site"), Text("none recorded — yours to decide"), PROMPT))
    dossier["sections"].append(_section("sites", Text("Holy sites"), site_facts))

    # Followers by realm: an imported faith's measured share of each realm's
    # ground; otherwise the realm it is followed in or asked of, with the
    # share of the world's land that realm holds.
    held = faith.get("held") or {}
    followers = [_fact(str(realm), Text("{share} of its ground", share=_held_share(share)), MEASURED)
                 for realm, share in sorted(held.items(), key=lambda item: -float(item[1] or 0))]
    if followers:
        followers[0]["note"] = Text("The share of each realm's ground whose people follow it, "
                                    "counted from the imported map's own cells.")
    for realm_fid in realm_fids:
        realm_name = str(realm_names[realm_fid])
        lore = world.lore_realm_by_fid.get(realm_fid) or {}
        if realm_name not in held:
            share = _num(lore.get("territory_share_pct"))
            relation = Text("followed here") if written else Text("asked of this realm")
            followers.append(_fact(realm_name, relation if share is None else Joined([relation, Text(
                "the realm holds {share}% of {basis}", share=_fmt(share, 1), basis=_said(LAND_BASIS))], " · "),
                DERIVED))
        dossier["related"].append({"id": f"realms:{realm_fid}", "name": realm_name,
                                   "kind": "realms", "relation": Text("realm of this faith")})
        culture = world.culture_by_id.get(str(lore.get("culture_id") or ""))
        if culture:
            dossier["related"].append({"id": f"cultures:{culture.get('id')}", "name": culture.get("name"),
                                       "kind": "cultures", "relation": Text("culture")})
    dossier["sections"].append(_section("followers", Text("Followers by realm"), followers))

    evidence = [_fact(str(row["label"]), str(row["value"]),
                      AUTHORED if str(row.get("source") or "").startswith("generation_intent") else MEASURED)
                for row in faith.get("measured_basis") or []
                if isinstance(row, Mapping) and row.get("label") and row.get("value")]
    dossier["sections"].append(_section("evidence", Text("Brief and map evidence"), evidence))

    culture = next((row for row in world.lore_cultures
                    if faith.get("culture") and row.get("name") == faith.get("culture")), None)
    if culture:
        dossier["related"].append({"id": f"cultures:{culture.get('id')}", "name": culture.get("name"),
                                   "kind": "cultures", "relation": Text("culture")})
    for other in _faiths(world):
        if str(other["id"]) != fid and set(_faith_realm_fids(world, other)) & set(realm_fids):
            dossier["related"].append({"id": f"religions:{other['id']}", "name": str(other["name"]),
                                       "kind": "religions", "relation": Text("faith of the same realm")})
    dossier["sections"].append(_story_material(world, name))
    page = world.page_for("root", "Religions")
    if page:
        dossier["pages"].append(page)
    return _finish(world, dossier)


def _tongue_dossier(world: _World, fid: str) -> Dict[str, Any]:
    tongues = world.names.get("tongues") or {}
    tongue = tongues.get(fid)
    if not isinstance(tongue, Mapping):
        raise KeyError(f"No tongue {fid!r} in this world")
    name = _tongue_name(world.names, fid)
    dossier = _base("tongues", fid, name, str(tongue.get("blurb") or ""))
    dossier["edit"] = {"bucket": "tongues", "id": fid}
    facts = []
    if tongue.get("blurb"):
        facts.append(_fact(Text("Sound"), tongue["blurb"], DERIVED))
    if tongue.get("stress"):
        from .tongue_sounds import STRESS_LABELS
        label = STRESS_LABELS.get(tongue["stress"], STRESS_LABELS["penultimate"])
        facts.append(_fact(Text("Stress"), Text(label[0].upper() + label[1:]), DERIVED))
    if tongue.get("hearth_names"):
        facts.append(_fact(Text("Spoken from"), ", ".join(map(str, tongue["hearth_names"])), DERIVED))
    if tongue.get("loans"):
        facts.append(_fact(Text("Borrows from"), ", ".join(_tongue_name(world.names, x) for x in tongue["loans"]), DERIVED))
    if tongue.get("parent"):
        facts.append(_fact(Text("Descends from"), str(tongue["parent"]), AUTHORED))
    intent = (world.names.get("language_intent") or {}).get(fid)
    if isinstance(intent, Mapping):
        for key, value in intent.items():
            if value and key not in ("id",):
                facts.append(_fact(str(key).replace("_", " ").title(), str(value), AUTHORED))
    realm_names = world.names.get("realms") or {}
    speakers = [realm_fid for realm_fid, lang in (world.names.get("languages") or {}).items() if lang == fid]
    if speakers:
        facts.append(_fact(Text("Realms that speak it"), ", ".join(str(realm_names.get(r, r)) for r in speakers), DERIVED))
        for realm_fid in speakers:
            if realm_names.get(realm_fid):
                dossier["related"].append({"id": f"realms:{realm_fid}", "name": realm_names[realm_fid], "kind": "realms",
                                           "relation": Text("speaks it")})
    for hearth in tongue.get("hearth_ids") or []:
        record = world.settlements_by_id.get(str(hearth))
        if record:
            dossier["related"].append({"id": f"cities:{record['id']}", "name": record["name"], "kind": "cities",
                                       "relation": Text("hearth")})
    dossier["sections"].append(_section("tongue", Text("The tongue"), facts))
    dossier["lexicon"] = _lexicon(world, fid, limit=120)
    samples: List[Any] = []
    for bucket, label in (("cities", Text("settlements: {names}")), ("rivers", Text("rivers: {names}")),
                          ("ranges", Text("mountains: {names}")), ("lakes", Text("lakes: {names}")),
                          ("waters", Text("seas: {names}")), ("deserts", Text("deserts: {names}")),
                          ("physiography", Text("regions: {names}"))):
        names = [rec.get("name") for rec in (world.etymology.get(bucket) or {}).values()
                 if isinstance(rec, Mapping) and rec.get("lang") == fid and rec.get("name")]
        if names:
            samples.append(Text(label.key, names=", ".join(map(str, names[:6]))))
    if samples:
        dossier["sections"].append(_section("names", Text("Names in this tongue"), items=samples, status=DERIVED))
    changes = _sound_change_sentences(tongue.get("changes"))
    if changes:
        dossier["sections"].append(_section("changes", Text("Sound changes"), items=changes, status=AUTHORED))
    dossier["sections"].append(_loans_section(world, fid))
    dossier["sections"].append(_section("naming", Text("Naming a character"), paragraphs=[Text(
        "Build a name from two roots in the lexicon below, keep the stress where the tongue puts it, "
        "and check it against the sound-alike list of any place it will share a page with.")], status=PROMPT))
    spec = _tongue_spec(world, fid)
    if spec:
        dossier["sections"].append(_phrasebook_section(spec, fid, tongue, world.tongue_specs))
    dossier["tongue_figures"] = _tongue_figures(world, fid, tongue) if spec else []
    dossier["person_names"], dossier["tongue_label"] = _person_names(world, fid)
    dossier["person_names_by_form"] = _person_names_by_form(world, fid, dossier["person_names"])
    page = world.page_for("root", "Tongues")
    if page:
        dossier["pages"].append(page)
    return _finish(world, dossier)


def _loans_section(world: _World, fid: str) -> Optional[Dict[str, Any]]:
    """How a tongue says the names of the world's other tongues: the sounds
    it lacks, how many consonants it puts together, how its words end, and
    the realms' and great cities' names as it says them (world/borrowing.py)."""
    from .borrowing import adapt, profile
    spec = world.tongue_specs.get(fid)
    others = [key for key in world.spoken_tongues if key != fid and key in world.tongue_specs]
    if not spec or not others:
        return None
    mine = profile(spec)
    theirs = set()
    for key in others:
        theirs |= profile(world.tongue_specs[key])["consonants"]
    facts = []
    lacks = sorted(theirs - mine["consonants"])
    if lacks:
        facts.append(_fact(Text("Sounds it lacks"), ", ".join(lacks), DERIVED,
                           Text("each becomes the nearest sound it has")))
    facts.append(_fact(Text("Consonants together"),
                       Text("one at a time") if mine["medial"] <= 1 else Text("up to {count}", count=mine["medial"]),
                       DERIVED))
    finals = sorted(mine["finals"]) if mine["coda"] else []
    facts.append(_fact(Text("Words end in"),
                       Text("a vowel, or {letters}", letters=", ".join(finals)) if finals else Text("a vowel"),
                       DERIVED))
    items = []
    for bucket in ("realms", "cities"):
        for record in (world.etymology.get(bucket) or {}).values():
            if len(items) >= 6:
                break
            if not isinstance(record, Mapping) or record.get("lang") not in others or not record.get("stem"):
                continue
            said = adapt(record["stem"], mine)
            if said.casefold() == str(record["stem"]).casefold():
                continue
            label = str(world.tongue_specs[record["lang"]].get("label") or record["lang"]).title()
            items.append(Text("{name} ({tongue}) becomes {borrowed}",
                              name=record["stem"], tongue=label, borrowed=said))
    return _section("loans", Text("Other tongues' names in its mouth"), facts, items=items, status=DERIVED)


def _landmark_common(world: _World, dossier: Dict[str, Any], lat: Any, lon: Any,
                     *, name: str, radius_km: Optional[float] = None,
                     bucket: str = "", fid: str = "") -> Optional[dict]:
    cell = world.cell(lat, lon) if _num(lat) is not None else None
    if bucket and fid:
        name_section, pronunciation = _name_section(world, bucket, fid, name)
        dossier["pronunciation"] = pronunciation
        dossier["sections"].append(name_section)
        dossier["sections"].append(_name_build_section(world, bucket, fid, lat, lon))
    dossier["sections"].extend(_climate_sections(world, cell, lat, lon))
    dossier["seasons"] = _seasons(world, lat, lon, cell)
    dossier["senses"] = _senses(world, cell, {})
    if radius_km:
        dossier["related"].extend(_settlements_within(world, lat, lon, radius_km))
    dossier["neighbours"] = [dict(row, travel=_travel_estimates(row["distance_km"], []))
                             for row in _nearest_settlements(world, lat, lon, limit=6)]
    dossier["landmarks"] = _nearby_landmarks(world, lat, lon, exclude_id=dossier["id"])
    civilization = (cell or {}).get("civilization") or {}
    if civilization.get("realm_entity_id"):
        realm_fid = str(civilization["realm_entity_id"]).split(":", 1)[-1]
        if (world.names.get("realms") or {}).get(realm_fid):
            dossier["related"].append({"id": f"realms:{realm_fid}", "name": civilization.get("realm"), "kind": "realms",
                                       "relation": Text("held by")})
    natural = (cell or {}).get("natural_region") or {}
    if natural.get("id") and dossier["kind"] != "lands":
        dossier["related"].append({"id": f"lands:{natural['id']}", "name": natural.get("name"), "kind": "lands",
                                   "relation": Text("natural region")})
    dossier["sections"].append(_story_material(world, name))
    return cell


def _continent_dossier(world: _World, fid: str) -> Dict[str, Any]:
    name = (world.names.get("continents") or {}).get(fid)
    index = int(fid[1:]) if fid[1:].isdigit() else 0
    rows = world.summary.get("landmasses") or []
    if not name or index < 1 or index > len(rows):
        raise KeyError(f"No continent {fid!r} in this world")
    row = rows[index - 1]
    lat, lon = _parse_coord(row.get("centroid"))
    dossier = _base("continents", fid, str(name), Text("landmass of {area}", area=_km2(row.get("area_km2"))), lat, lon)
    # A flat world's record keeps no degrees or means of its own.
    span = [_num(value) for value in row.get("lat_range") or []]
    reach_from = f"{_fmt(abs(_num((row.get('lat_range') or [0, 0])[0]) or 0))}°{'S' if (_num((row.get('lat_range') or [0])[0]) or 0) < 0 else 'N'}"
    reach_to = f"{_fmt(abs(_num((row.get('lat_range') or [0, 0])[1]) or 0))}°{'S' if (_num((row.get('lat_range') or [0, 0])[1]) or 0) < 0 else 'N'}"
    facts = [
        _fact(Text("Area"), _km2(row.get("area_km2"))),
        _fact(Text("Reach"), Text("{extent} across; from {south} to {north}", extent=_km(row.get("extent_km")),
                                  south=reach_from, north=reach_to)
              if len(span) == 2 and None not in span and world.disc is None else
              Text("{size} across", size=_km(row.get("extent_km"))), DERIVED),
        _fact(Text("Highest point"), _m(row.get("max_elev_m"))),
        _fact(Text("Typical height"), _m(row.get("mean_elev_m"))),
    ]
    if _num(row.get("mean_temp_c")) is not None:
        facts.append(_fact(Text("Mean climate"), Text(
            "{temperature}, {rain} of rain a year", temperature=_c(row.get("mean_temp_c")),
            rain=_mm(row.get("mean_precip_mm")))))
    area = _num(row.get("area_km2")) or 0.0
    regions = [r for r in world.regions if _num(r.get("landmass_km2")) and abs(_num(r["landmass_km2"]) - area) <= max(1.0, area * 0.01)]
    if regions:
        regions.sort(key=lambda r: -(_num(r.get("area_km2")) or 0.0))
        facts.append(_fact(Text("Natural regions"), f"{len(regions)}: " + ", ".join(_with_label(r.get('name'), r.get('label')) for r in regions[:8]), DERIVED))
        mix = _landmass_cover(world, regions)
        total = sum(mix.values()) or 1.0
        if mix:
            facts.append(_fact(Text("Land cover"), Joined([Text("{biome} {share}", biome=_word(b), share=_pct(a / total))
                                                           for b, a in sorted(mix.items(), key=lambda kv: -kv[1])[:6]],
                                                          ", "), MEASURED,
                               Text("the saved biome of every cell on the landmass")))
        for r in regions[:MAX_LIST]:
            dossier["related"].append({"id": f"lands:{r['id']}", "name": r.get("name"), "kind": "lands",
                                       "relation": str(r.get("label") or "") or Text("region")})
        realms, settlements = _related_from_links(world, [str(r["id"]) for r in regions])
        dossier["related"].extend(realms)
        dossier["related"].extend(settlements[:MAX_LIST])
        if realms:
            facts.append(_fact(Text("Realms"), ", ".join(r["name"] for r in realms), DERIVED))
    dossier["sections"].append(_section("landmass", Text("The landmass"), facts))
    if _landmark_common(world, dossier, lat, lon, name=str(name), bucket="continents", fid=fid):
        dossier["caveats"].append(Text("Climate and ground are read at one cell at the landmass's centre, which may even be sea; the figures above describe the whole landmass."))
    return _finish(world, dossier)


def _range_dossier(world: _World, fid: str) -> Dict[str, Any]:
    name = (world.names.get("ranges") or {}).get(fid)
    index = int(fid[1:]) if fid[1:].isdigit() else 0
    rows = world.summary.get("mountain_ranges") or []
    if not name or index < 1 or index > len(rows):
        raise KeyError(f"No range {fid!r} in this world")
    row = rows[index - 1]
    lat, lon = _parse_coord(row.get("centroid"))
    dossier = _base("ranges", fid, str(name), Text("{length} · summit {height}", length=_km(row.get("length_km")),
                                                   height=_m(row.get("max_elev_m"))), lat, lon)
    origin = str(row.get("origin") or "")
    # The origin and how it shows, one message each.
    how = {
        "continental collision": Text("continental collision — two continents driven together; folded, faulted, still rising"),
        "oceanic subduction": Text("oceanic subduction — an ocean plate diving under the coast; volcanoes in a line, earthquakes without warning"),
        "intra-oceanic arc": Text("intra-oceanic arc — a volcanic island arc; steep cones and black sand"),
        "continental rift": Text("continental rift — a continent tearing; block mountains with a valley between"),
        "spreading ridge": Text("spreading ridge — new crust rising along a seam"),
        "transform fault": Text("transform fault — plates grinding past each other; long straight valleys"),
    }.get(origin, origin)
    facts = [
        _fact(Text("Length"), _km(row.get("length_km"))),
        _fact(Text("Area"), _km2(row.get("area_km2"))),
        _fact(Text("Summit"), _m(row.get("max_elev_m"))),
        _fact(Text("Typical height"), _m(row.get("mean_elev_m"))),
        _fact(Text("Origin"), how, DERIVED),
    ]
    from .held_passes import crossing, crossing_text, range_passes, range_reach_km
    radius = range_reach_km(row)
    passes = range_passes(world.summary.get("passes") or [], fid, _grid_shape(world))
    if passes:
        facts.append(_fact(Text("Passes"), Joined([Text(
            "{height} pass ({climb} climb) at {where}, {crossing}", height=_m(pas.get("elev_m")),
            climb=_m(pas.get("climb_m")), where=world.where(plat, plon), crossing=crossing_text(pas))
            for pas, plat, plon in passes[:5]], "; "), DERIVED,
            Text("each pass closed and the cheapest overland route round it solved on the "
                 "terrain cost the roads were built on")
            if any(crossing(pas) for pas, _lat, _lon in passes[:5]) else ""))
    else:
        facts.append(_fact(Text("Passes"), Text("no road crosses it at a held pass; crossings are the writer's to place"),
                           PROMPT))
    snowline = None
    # Snow on the summit is read from the saved climate at the summit cell;
    # a latitude rule of thumb only where the summit was not recorded.
    summit = row.get("summit") if isinstance(row.get("summit"), Mapping) else None
    summit_at = _rowcol_latlon(summit.get("row"), summit.get("col"), *_grid_shape(world)) if summit else (None, None)
    peak = world.cell(*summit_at) if summit_at[0] is not None else None
    warmest = _num(((peak or {}).get("climate") or {}).get("temperature_warmest_c"))
    if warmest is not None:
        ice = _num(((peak or {}).get("climate") or {}).get("ice_fraction")) or 0.0
        facts.append(_fact(Text("Summit snow"), (
            Text("snow and ice lie on the summit all year (warmest month {warmest} °C)", warmest=_fmt(warmest, 1))
            if warmest <= 0.0 or ice >= 0.5 else
            Text("no snow on the summit all year ({warmest} °C)", warmest=_fmt(warmest, 1)) if world.still_sun else
            Text("the summit thaws in its warmest month ({warmest} °C)", warmest=_fmt(warmest, 1))
            if author_seasons.by_light(world.config) else
            Text("the summit thaws in summer (warmest month {warmest} °C)", warmest=_fmt(warmest, 1))), DERIVED,
            Text("the saved climate at the range's highest cell")))
    elif lat is not None and world.sheet is None:
        snowline = max(0.0, 4800.0 - abs(lat) * 55.0)
        snow_all_year = (_num(row.get("max_elev_m")) or 0) > snowline
        if world.disc is not None:
            snow_words = Text(
                "about {height} at this distance from the hub — the summits carry snow all year",
                height=_m(snowline)) if snow_all_year else Text(
                "about {height} at this distance from the hub — the peaks clear of snow in summer",
                height=_m(snowline))
            snow_note = Text("a hub-distance rule of thumb, not a measured field")
        else:
            snow_words = Text(
                "about {height} at this latitude — the summits carry snow all year",
                height=_m(snowline)) if snow_all_year else Text(
                "about {height} at this latitude — the peaks clear of snow in summer",
                height=_m(snowline))
            snow_note = Text("a latitude rule of thumb, not a measured field")
        facts.append(_fact(Text("Snowline"), snow_words, DERIVED, snow_note))
    dossier["sections"].append(_section("range", Text("The range"), facts))
    dossier["related"].extend(_realms_listing(world, "ranges", str(name)))
    cell = _landmark_common(world, dossier, lat, lon, name=str(name), radius_km=radius, bucket="ranges", fid=fid)
    if cell:
        dossier["caveats"].append(Text("Climate and ground are read at the range's centre; valleys and flanks differ."))
    return _finish(world, dossier)


def _sand_seas_text(record: Any) -> Optional[str]:
    """'34% of it: a field of linear dunes running NNE–SSW, ...' from a saved
    dune-field summary (world/dune_fields.field_summary), or None."""
    if not isinstance(record, Mapping) or not record.get("text"):
        return None
    share = _num(record.get("share"))
    text = str(record["text"])
    return (Text("{share} of it under sand: {dunes}", share=f"{share:.0%}", dunes=f"{text[0].lower()}{text[1:]}")
            if share is not None else text)


def _sand_sea_fact(record: Any):
    text = _sand_seas_text(record)
    return _fact(Text("Sand seas"), text, DERIVED,
                 Text("the dominant dune type and its trend, from the seasonal winds and the sand supply")) if text else None


def _desert_dossier(world: _World, fid: str) -> Dict[str, Any]:
    name = (world.names.get("deserts") or {}).get(fid)
    index = int(fid[1:]) if fid[1:].isdigit() else 0
    rows = world.summary.get("deserts") or []
    if not name or index < 1 or index > len(rows):
        raise KeyError(f"No desert {fid!r} in this world")
    row = rows[index - 1]
    lat, lon = _parse_coord(row.get("centroid"))
    dossier = _base("deserts", fid, str(name), _km2(row.get("area_km2")), lat, lon)
    facts = [
        _fact(Text("Area"), _km2(row.get("area_km2"))),
        _fact(Text("Rain"), Text("{rain} a year", rain=_mm(row.get("precip_mm")))),
        _fact(Text("Why it is dry"), str(row.get("cause") or ""), DERIVED),
    ]
    sand = _sand_sea_fact(row.get("sand_sea"))
    if sand:
        facts.append(sand)
    radius = max(200.0, math.sqrt((_num(row.get("area_km2")) or 0.0) / math.pi))
    aquifers = []
    for aquifer in world.aquifers:
        centroid = aquifer.get("centroid") or {}
        alat, alon = _num(centroid.get("latitude_deg")), _num(centroid.get("longitude_deg"))
        if alat is None or lat is None:
            continue
        if world.km(lat, lon, alat, alon) <= radius + math.sqrt((_num(aquifer.get("area_km2")) or 0.0) / math.pi):
            aquifers.append(aquifer)
    if aquifers:
        fossil = [a for a in aquifers if not a.get("renewable")]
        facts.append(_fact(Text("Water under it"), Text(
            "{count} aquifers, {fossil} of them fossil water that rain no longer refills; wells at {depth} at best",
            count=len(aquifers), fossil=len(fossil),
            depth=_m(min((_num((a.get('depth_to_water_m') or {}).get('median')) or 0.0) for a in aquifers))), DERIVED))
        if any(a.get("supports_arid_settlement") for a in aquifers):
            facts.append(_fact(Text("Oases"), Text("groundwater here can carry a town"), DERIVED))
    dossier["sections"].append(_section("desert", Text("The desert"), facts))
    dossier["related"].extend(_realms_listing(world, "deserts", str(name)))
    if _landmark_common(world, dossier, lat, lon, name=str(name), radius_km=radius, bucket="deserts", fid=fid):
        dossier["caveats"].append(Text("Climate and ground are read at one cell at the desert's centre; the figures above are its averages."))
    return _finish(world, dossier)


_COMPASS = ("north", "north-east", "east", "south-east",
            "south", "south-west", "west", "north-west")


def _delta_sea(world: _World, record: Mapping[str, Any]) -> Optional[Tuple[str, str]]:
    """``(id, name)`` of the named water a delta's arms reach: the one its
    mouth and the new ground of its plain touch the most (world/named_waters.py),
    never the nearest name. None where that water has no name."""
    waters = world.named_waters
    row, col = _num(record.get("row")), _num(record.get("col"))
    if waters is None or row is None or col is None:
        return None
    height, width = waters.land.shape
    if not (0 <= row < height and 0 <= col < width):
        return None
    return waters.beside([int(row) * width + int(col), *(record.get("plain_cells") or ())])


def _river_delta_fact(world: _World, fid: str):
    """The delta a river ends in, from the build's own record of its deltas.

    Returns ``(fact, related sea or None)``, or None for a river whose mouth
    built no delta (it ends in an estuary, or in a lake or a closed basin).
    """
    from .deltas import for_river
    record = for_river(world.summary, fid)
    if record is None:
        return None
    sea = _delta_sea(world, record)
    bearing = _num(record.get("bearing_deg"))
    area = _num(record.get("plain_area_km2")) or 0.0
    from .deltas import FORM_PHRASES
    # A river-dominated delta is what "fanning into the sea" already says.
    form = (FORM_PHRASES.get(str(record.get("form") or ""))
            if record.get("built") and record.get("form") != "river" else None)
    into = sea[1] if sea else Text("the sea")
    # The delta, the way it fans and what it is: clauses said in turn.
    parts: List[Any] = [Text("The river ends in a delta of about {area}", area=_km2(area)) if area >= 1.0
                        else Text("The river ends in a delta")]
    parts.append(Text(", fanning {direction} into {sea}", sea=into,
                      direction=Text(_COMPASS[int(((bearing % 360.0) + 22.5) // 45.0) % 8]))
                 if bearing is not None else Text(", fanning into {sea}", sea=into))
    if form:
        parts.append(Text(": {form}", form=form))
    related = None
    if sea:
        related = {"id": sea[0], "name": sea[1], "kind": sea[0].split(":", 1)[0],
                   "relation": Text("its delta fans into")}
    return _fact(Text("Delta"), Joined(parts, ""), DERIVED,
                 Text("decided by the simulation: a large river arriving with almost no "
                      "gradient over a shallow shelf")), related


def _summary_river(world: _World, fid: str) -> Optional[Mapping[str, Any]]:
    """The saved summary row of river ``R<n>``: the row numbered n."""
    index = int(fid[1:]) if fid[1:].isdigit() else 0
    rows = [row for row in world.summary.get("rivers") or [] if isinstance(row, Mapping)]
    row = next((row for row in rows if row.get("rank") == index), None)
    if row is None and 1 <= index <= len(rows) and not any("rank" in item for item in rows):
        row = rows[index - 1]
    return row


def _named_lake(world: _World, lake_id: Any) -> Optional[Tuple[str, str]]:
    """``(gazetteer id, name)`` of the named lake with this settled lake id."""
    if lake_id is None:
        return None
    for number, site in enumerate(world.names.get("lake_sites") or [], 1):
        if isinstance(site, Mapping) and site.get("name") and site.get("lake_id") == lake_id:
            return f"lakes:K{number}", str(site["name"])
    return None


def _river_dossier(world: _World, fid: str) -> Dict[str, Any]:
    name = (world.names.get("rivers") or {}).get(fid)
    row = _summary_river(world, fid)
    if not name or row is None:
        raise KeyError(f"No river {fid!r} in this world")
    lat, lon = _parse_coord(row.get("mouth"))
    dossier = _base("rivers", fid, str(name), Text("{length} · basin {area}", length=_km(row.get("length_km")),
                                                   area=_km2(row.get("basin_km2"))), lat, lon)
    discharge = _num(row.get("discharge_m3s")) or 0.0
    scale = (Text("one of the great rivers of the world") if discharge > 15000
             else Text("a major river") if discharge > 3000
             else Text("a substantial river") if discharge > 500 else Text("a modest river"))
    flow = Text("{flow} m³/s — {scale}", flow=_fmt(discharge), scale=scale)
    ends = row.get("ends_in") or "sea"
    end_lake = _named_lake(world, row.get("end_lake_id")) if ends == "lake" else None
    # The lakes it runs through, as generation traced it (world/river_courses):
    # the river leaving each is this river under this name.
    through = [lake for lake in (row.get("through_lake_ids") or []) if isinstance(lake, int)]
    named_through = [found for found in (_named_lake(world, lake) for lake in through) if found]
    receiving = row.get("flows_into")
    receiving_name = (world.names.get("rivers") or {}).get(receiving) if isinstance(receiving, str) else None
    if ends == "lake":
        # The river ends on the lake's shore, not at a mouth on the sea; where
        # the lake overflows, its water runs on as another river, of which
        # this one is a tributary.
        end_facts = [_fact(Text("Flow into the lake"), flow, DERIVED),
                     _fact(Text("Ends in"), Text("{lake} at {where}", lake=end_lake[1] if end_lake else Text("a lake"),
                                                 where=world.where(lat, lon)), DERIVED)]
        if receiving_name:
            end_facts.append(_fact(Text("Drains on as"), Text("{river}, of which it is a tributary",
                                                              river=receiving_name), DERIVED))
        outlet = row.get("lake_outlet")
        if isinstance(outlet, Mapping) and outlet.get("at"):
            # The lake carries its water on with no river drawn below it.
            out_lat, out_lon = _parse_coord(outlet.get("at"))
            if out_lat is not None:
                end_facts.append(_fact(Text("The lake drains"),
                                       Text("to the sea at {where}", where=world.where(out_lat, out_lon))
                                       if outlet.get("to") == "sea" else
                                       Text("to a closed basin at {where}", where=world.where(out_lat, out_lon)),
                                       DERIVED))
    elif ends == "closed basin":
        end_facts = [_fact(Text("Flow where it ends"), flow, DERIVED),
                     _fact(Text("Ends in"), Text("a closed basin at {where}", where=world.where(lat, lon)), DERIVED)]
    else:
        end_facts = [_fact(Text("Flow at the mouth"), flow, DERIVED),
                     _fact(Text("Mouth"), world.where(lat, lon))]
    source = _parse_coord(row.get("source")) if row.get("source") else (None, None)
    crossed: Any = ", ".join(lake_name for _lake_id, lake_name in named_through)
    unnamed = len(through) - len(named_through)
    if unnamed and crossed:
        crossed = (Text("{lakes} and {count} smaller lake", lakes=crossed, count=unnamed) if unnamed == 1
                   else Text("{lakes} and {count} smaller lakes", lakes=crossed, count=unnamed))
    elif unnamed:
        crossed = Text("a lake") if unnamed == 1 else Text("{count} lakes", count=unnamed)
    facts = [
        _fact(Text("Length"), _km(row.get("length_km")), MEASURED,
              Text("from its farthest source, through the lakes it crosses") if through
              else Text("from its farthest source")),
        _fact(Text("Rises"), world.where(*source)) if source[0] is not None else None,
        _fact(Text("Basin"), _km2(row.get("basin_km2"))),
        _fact(Text("Runs through"), crossed, DERIVED,
              Text("the river leaving each lake is this river")) if through else None,
        *end_facts,
    ]
    for lake_fid, lake_name in named_through:
        dossier["related"].append({"id": lake_fid, "name": lake_name, "kind": "lakes", "relation": Text("runs through")})
    if end_lake:
        dossier["related"].append({"id": end_lake[0], "name": end_lake[1], "kind": "lakes", "relation": Text("ends in")})
    if receiving_name:
        dossier["related"].append({"id": f"rivers:{receiving}", "name": receiving_name, "kind": "rivers",
                                   "relation": Text("drains on as")})
    far = (world.names.get("rivers_far") or {}).get(fid)
    if far:
        facts.append(_fact(Text("Called upstream"), str(far), DERIVED))
    for area in world.summary.get("built_ground") or []:
        if isinstance(area, Mapping) and fid in [*(area.get("rivers") or ()), *(area.get("drained_rivers") or ())]:
            town = next((row for row in world.settlements
                         if _built_area_at(world, row["row"], row["col"]) is area), None)
            facts.append(_fact(Text("Under built ground"), _drains_text(
                world, area, lat, town["name"] if town else "built ground"), DERIVED))
    delta = _river_delta_fact(world, fid)
    if delta is not None:
        facts.append(delta[0])
        if delta[1] is not None:
            dossier["related"].append(delta[1])
    dossier["sections"].append(_section("river", Text("The river"), facts))
    dossier["related"].extend(_realms_listing(world, "rivers", str(name)))
    cell = _landmark_common(world, dossier, lat, lon, name=str(name), radius_km=400.0, bucket="rivers", fid=fid)
    hydrology = (cell or {}).get("hydrology") or {}
    if hydrology.get("river"):
        dossier["caveats"].append(Text("Channel, flow and flood figures are read where the river ends; upstream reaches are narrower and quicker."))
    return _finish(world, dossier)


def _lake_dossier(world: _World, fid: str) -> Dict[str, Any]:
    sites = world.names.get("lake_sites") or []
    index = int(fid[1:]) if fid[1:].isdigit() else 0
    if index < 1 or index > len(sites):
        raise KeyError(f"No lake {fid!r} in this world")
    site = sites[index - 1]
    h, w = _grid_shape(world)
    lat, lon = _rowcol_latlon(site.get("row"), site.get("col"), h, w)
    name = str(site.get("name") or (world.names.get("lakes") or {}).get(fid) or fid)
    dossier = _base("lakes", fid, name, Text("lake of {area}", area=_km2(site.get("area_km2"))), lat, lon)
    facts = [_fact(Text("Area"), _km2(site.get("area_km2")))]
    area = _num(site.get("area_km2")) or 0.0
    cell = _landmark_common(world, dossier, lat, lon, name=name,
                            radius_km=max(150.0, math.sqrt(area / math.pi) * 2.0),
                            bucket="lakes", fid=fid)
    lake_id = ((cell or {}).get("hydrology") or {}).get("lake_id")
    nodes = [n for n in ((world.summary.get("standing_water") or {}).get("nodes") or []) if isinstance(n, Mapping)]
    # Area is not identity: neighbouring or unrelated lakes can be equally large.
    matches = [n for n in nodes if lake_id is not None and n.get("id") == lake_id]
    node = matches[0] if len(matches) == 1 else None
    if node:
        regime = str(node.get("regime") or "unknown")
        if regime == "seasonal_lake":
            regime = "small_freshwater_lake"
        kind = regime.replace("_", " ")
        facts.append(_fact(Text("Kind"), Text("{kind}; has a recorded outlet", kind=kind) if node.get("hydrologically_open")
                           else Text("{kind}; closed in the saved water-balance scenario", kind=kind), DERIVED))
        facts.append(_fact(Text("Depth"), Text("{depth} at most; {volume} km³ of water", depth=_m(node.get("maximum_depth_m")),
                                               volume=_fmt(node.get("volume_km3"))), DERIVED))
        if _num(node.get("residence_time_years")):
            facts.append(_fact(Text("Scenario residence estimate"), Text("{years} years",
                                                                         years=_fmt(node.get("residence_time_years"), 1)),
                               DERIVED))
        dossier["caveats"].append(Text("Lake level and residence time are water-balance scenario estimates; an outlet alone does not establish a route to the sea."))
    else:
        dossier["caveats"].append(Text("The name anchor has no unique saved lake identity; depth and drainage details are unavailable."))
    dossier["sections"].insert(0, _section("lake", Text("The lake"), facts))
    return _finish(world, dossier)


def _sea_dossier(world: _World, kind: str, fid: str) -> Dict[str, Any]:
    sites = world.names.get("ocean_sites" if kind == "oceans" else "water_sites") or []
    index = int(fid[1:]) if fid[1:].isdigit() else 0
    if index < 1 or index > len(sites):
        raise KeyError(f"No {KIND_LABELS[kind].lower()} {fid!r} in this world")
    site = sites[index - 1]
    h, w = _grid_shape(world)
    lat, lon = site.get("lat"), site.get("lon")
    if lat is None:
        lat, lon = _rowcol_latlon(site.get("row"), site.get("col"), h, w)
    name = str(site.get("name") or fid)
    body = None
    if kind == "waters":
        bodies = world.summary.get("water_bodies") or []
        body = bodies[index - 1] if index <= len(bodies) and isinstance(bodies[index - 1], Mapping) else None
    if kind == "oceans":
        # An ocean is not measured as a closed area: its naming point is the
        # open water farthest from any shore, and that distance is its measure.
        reach = _num(site.get("shore_distance_km"))
        dossier = _base(kind, fid, name, Text("ocean"), lat, lon)
        facts = [_fact(Text("Farthest from land"), Text("{distance} at its centre", distance=_km(reach)), DERIVED)] if reach else []
        radius = max(300.0, (reach or 0.0) * 1.3)
    else:
        dossier = _base(kind, fid, name, Text("{kind} · {area}", kind=(body or {}).get("kind") or _said(KIND_LABELS[kind].lower()),
                                              area=_km2(site.get("area_km2"))), lat, lon)
        facts = [_fact(Text("Area"), _km2(site.get("area_km2")))]
        radius = max(300.0, math.sqrt((_num(site.get("area_km2")) or 0.0) / math.pi) * 1.3)
    if body:
        facts.append(_fact(Text("Greatest extent"), _km(body.get("length_km")), DERIVED))
    # What is on this sea is read from its own water; a circle round its name
    # took in the harbours of the seas beside it, and missed its far shores.
    waters = world.named_waters
    key = f"{kind}:{fid}"
    if waters is not None and not waters.cells(key).size:
        waters = None  # a save whose sea is not found again: the circle is all there is

    def on_it(at_lat: Any, at_lon: Any, reach_km: float = 0.0) -> bool:
        if waters is None:
            return world.km(lat, lon, at_lat, at_lon) <= radius
        found = waters.near(at_lat, at_lon, max(1, math.ceil(reach_km / waters.cell_km)))
        return found is not None and found[0] == key

    def harbour(row: Mapping[str, Any]) -> bool:
        town = world.settlements_by_id[str(row["id"]).split(":", 1)[1]]
        return bool(row.get("port")) and on_it(town["lat"], town["lon"], PORT_INLAND_KM)

    ports = [row for row in _nearest_settlements(world, lat, lon, limit=len(world.settlements)) if harbour(row)]
    if ports:
        facts.append(_fact(Text("Harbours on it"), ", ".join(row["name"] for row in ports[:8]), DERIVED))
        dossier["related"].extend({"id": row["id"], "name": row["name"], "kind": "cities",
                                   "relation": Text("port, {distance} km {bearing}", distance=row["distance_km"],
                                                    bearing=row["bearing"])} for row in ports[:MAX_LIST])
    lanes = [f for f in world.features if (f.get("properties") or {}).get("type") == "Sea Lane"]
    if lanes and lat is not None:
        near = []
        for lane in lanes:
            coords = (lane.get("geometry") or {}).get("coordinates") or []
            # A lane that crosses the seam is saved as a MultiLineString: a
            # list of lines, not of points.
            if coords and isinstance(coords[0], (list, tuple)) and coords[0] \
                    and isinstance(coords[0][0], (list, tuple)):
                coords = [point for part in coords for point in part]
            if not coords:
                continue
            mid = coords[len(coords) // 2]
            if on_it(mid[1], mid[0]):
                near.append(lane["properties"].get("name"))
        if near:
            facts.append(_fact(Text("Sea lanes"), ", ".join(str(n) for n in near[:6]), DERIVED))
    powers = [row for row in (world.summary.get("places_of_power") or []) if isinstance(row, Mapping) and row.get("theme") == "ocean"]
    for power in powers:
        if lat is not None and _num(power.get("lat")) is not None and on_it(power["lat"], power["lon"]):
            facts.append(_fact(Text("Something in the water"), f"{power.get('name')}: {power.get('why')}", MEASURED))
    dossier["sections"].append(_section("sea", Text("The water"), facts))
    _landmark_common(world, dossier, lat, lon, name=name, bucket=kind, fid=fid)
    dossier["caveats"].append(Text("Readings are taken at the open-water centre; coasts and shelves differ."))
    return _finish(world, dossier)


def _power_dossier(world: _World, fid: str) -> Dict[str, Any]:
    rows = world.summary.get("places_of_power") or []
    index = int(fid[1:]) if fid[1:].isdigit() else 0
    if index < 1 or index > len(rows):
        raise KeyError(f"No place of power {fid!r} in this world")
    row = rows[index - 1]
    name = str((world.names.get("powers") or {}).get(fid) or row.get("name") or fid)
    lat, lon = row.get("lat"), row.get("lon")
    dossier = _base("powers", fid, name, str(row.get("kind") or "place of power"), lat, lon)
    lore = next((p for p in (world.lore.get("places_of_power") or []) if isinstance(p, Mapping) and str(p.get("name")).casefold() == name.casefold()), {})
    system = lore.get("system") or {}
    # A story pin or a described region is the author's place: its kind and
    # words are theirs, and a landmark they did not call a place of magic
    # takes none of the world's magic (lore._authored_place). It used to read
    # "Observatory (None theme)", "150k km², about — across", and its prose
    # twice as a suggestion beside a magical cost nobody wrote.
    authored = "custom_lore" in row
    magical = row.get("magical") is not False
    if not magical:
        dossier["kind_label"] = _said(LANDMARK_LABEL)
    kind = str(row.get("kind") or "")
    theme = str(row.get("theme") or "")
    words = kind.casefold()
    if any(word in words for word in ("cave", "cavern", "grotto")):
        dossier["site_map"] = "cave"
    elif any(word in words for word in ("temple", "shrine", "altar", "sanctuary")):
        dossier["site_map"] = "temple"
    elif "ruin" in words or "dungeon" in words:
        dossier["site_map"] = "ruin"
    elif magical:
        dossier["site_map"] = "power"
    facts = [_fact(Text("Kind"), Text("{kind} ({theme} theme)", kind=kind, theme=theme) if kind and theme else kind or theme,
                   AUTHORED if authored else MEASURED)]
    area = _num(row.get("area_km2")) if row.get("area_set", True) else None
    if area:
        across = _num(row.get("radius_km"))
        across = 2.0 * across if across else 2.0 * math.sqrt(area / math.pi)
        facts.append(_fact(Text("Footprint"), Text("{area}, about {across} across", area=_km2(area), across=_km(across)),
                           DERIVED))
    if authored:
        facts.append(_fact(Text("Placed"), Text("by the author") if row.get("why") == "an author-placed story pin"
                           else str(row.get("why") or "") or Text("by the author"), AUTHORED))
    else:
        facts.append(_fact(Text("Why here"), str(row.get("why") or ""), DERIVED))
    if lore.get("id"):
        dossier["edit"] = {"bucket": "places_of_power", "id": str(lore["id"])}
    words = (("origin_legend", Text("In your words") if authored else Text("Origin")),
             ("supernatural_phenomenon", Text("What happens")), ("rumored_relic", Text("Relic")))
    for key, label in words:
        # The same words under two headings are said once.
        if lore.get(key) and not (key == "supernatural_phenomenon"
                                  and lore.get(key) == lore.get("origin_legend")):
            facts.append(_fact(label, lore[key], _status_of(lore, key)))
    if magical:
        for key, label in (("source", Text("Source of power")), ("cost", Text("Cost")), ("constraint", Text("Limit")),
                           ("failure_mode", Text("When it fails")), ("physical_consequence", Text("Physical trace"))):
            if system.get(key):
                facts.append(_fact(label, system[key], _status_of(system, key)))
        intent = world.summary.get("generation_intent") or {}
        if intent.get("magic_source") or intent.get("magic_cost"):
            facts.append(_fact(Text("Magic in this world"), Text("sourced from the {source}; cost {cost}",
                                                                  source=intent.get("magic_source"),
                                                                  cost=intent.get("magic_cost")), AUTHORED))
    dossier["sections"].append(_section("power", Text("The place of power") if magical else Text("The landmark"), facts))
    dossier["related"].extend(_realms_listing(world, "powers", name))
    dossier["related"].extend(_faith_site_links(world, name))
    _landmark_common(world, dossier, lat, lon, name=name, radius_km=max(150.0, (_num(row.get("radius_km")) or 0.0) * 3), bucket="powers", fid=fid)
    page = world.page_for("places_of_power", name)
    if page:
        dossier["pages"].append(page)
    return _finish(world, dossier)


def _built_dossier(world: _World, fid: str) -> Dict[str, Any]:
    row = next((row for row in world.summary.get("built_islands") or []
                if isinstance(row, Mapping) and str(row.get("id")) == fid), None)
    if row is None:
        raise KeyError(f"No built island {fid!r} in this world")
    name = str((world.names.get("built") or {}).get(fid) or row.get("name") or "Built island")
    lat, lon = row.get("lat"), row.get("lon")
    # The same line the index row carries, as a wall's and a range's are.
    dossier = _base("built", fid, name, Text("built island · {area} · {height} above the sea",
                                             area=_km2(row.get("area_km2")), height=_m(row.get("height_m"))), lat, lon)
    named_by = (_fact(Text("Name"), Text("named by the author"), AUTHORED) if row.get("author_named")
                else _fact(Text("Name"), Text("drawn in the tongue spoken nearest it"), DERIVED))
    facts = [
        _fact(Text("Kind"), Text("Built island: manmade stone ground"), AUTHORED),
        _fact(Text("Area"), _km2(row.get("area_km2"))),
        _fact(Text("Height"), Text("{height} above the sea, behind a sheer sea wall", height=_m(row.get("height_m"))),
              AUTHORED),
        _fact(Text("Ground"), Text("paved stone: no trees, no wetland, no soil-grown cover; rain runs "
                                   "to drains and a river reaching it runs on in culverts"), DERIVED),
        named_by,
    ]
    dossier["sections"].append(_section("built", Text("The built island"), facts))
    radius = max(60.0, math.sqrt((_num(row.get("area_km2")) or 0.0) / math.pi) * 1.5)
    _landmark_common(world, dossier, lat, lon, name=name, radius_km=radius, bucket="built", fid=fid)
    return _finish(world, dossier)


#: gazetteer kind -> geosite family (world/geosites.py)
GEOSITE_KINDS = {"volcanoes": "volcano", "caves": "cave", "coasts": "coast",
                 "springs": "spring", "vents": "vent", "landmarks": "landmark",
                 "glacial": "glacial"}
#: Words an author may search by that a site's own name and kind do not say.
_GEOSITE_SEARCH_WORDS = {
    "geyser": ("hot springs", "geysers", "fumaroles"),
    "hot_spring": ("hot springs", "thermal springs", "baths"),
    "vent_field": ("hydrothermal vents", "black smokers", "white smokers", "sea-floor vents"),
    "cold_seep": ("cold seeps", "methane seeps", "sea-floor vents"),
    "fjord": ("fjords", "fjord coast", "sea loch"),
    "ria": ("ria", "drowned valley", "inlet", "river mouth"),
    "estuary": ("estuary", "firth", "river mouth", "tidal funnel"),
    "headland": ("headland", "cape", "point", "ness", "promontory", "sea stacks"),
    "sea_cliffs": ("sea cliffs", "cliffs", "sea stacks"),
    "isthmus": ("isthmus", "land bridge", "neck of land"),
    "island_arc": ("island arc", "island chain", "archipelago", "islands"),
    "lagoon": ("lagoon", "barrier islands", "lido"),
    "barrier": ("barrier islands", "sandbar", "lido"),
    "spit": ("spit", "sandbar", "sand bar"),
    "cay": ("cays", "keys", "reef bank"),
    "atoll": ("atoll", "coral", "reef"),
    "barrier_reef": ("barrier reef", "coral reef", "reef"),
    "fringing_reef": ("fringing reef", "coral reef", "reef"),
    "sinkholes": ("sinkholes", "dolines", "karst"),
    "cenote": ("cenote", "sinkhole", "sacred well", "karst"),
    "karst_towers": ("tower karst", "karst towers", "stone forest", "fenglin"),
    "blue_hole": ("blue hole", "sinkhole", "sea cave"),
    "sea_stacks": ("sea stacks", "stacks", "needles"),
    "natural_arch": ("sea arch", "natural arch", "arch"),
    "tombolo": ("tombolo", "sandbar", "causeway", "tied island"),
    "tepui": ("tepui", "table mountain", "plateau"),
    "inselberg": ("inselberg", "monolith", "bornhardt", "rock dome"),
    "mesa_country": ("mesa", "mesas", "butte", "buttes"),
    "badlands": ("badlands", "breaks", "hoodoos"),
    "canyon": ("canyon", "gorge", "ravine"),
    "salt_flat": ("salt flat", "salt pan", "playa", "chott"),
    "moraine": ("moraine", "glacial ridge"),
    "drumlins": ("drumlins", "drumlin field"),
    "esker": ("esker", "gravel ridge"),
    "cirque": ("cirque", "corrie", "cwm", "tarn"),
    "crater_lake": ("crater lake", "caldera lake"),
    "maar": ("maar", "explosion crater", "crater"),
    "mud_volcano": ("mud volcano", "mud pots", "mud volcanoes"),
}
_GEOSITE_KIND_OF = {family: kind for kind, family in GEOSITE_KINDS.items()}


#: Words an author may search the underworld by.
_UNDERWORLD_WORDS = {
    "mega_cavern": ("cavern", "great cave", "underdark"),
    "rift_chasm": ("chasm", "cavern", "rift"),
    "magma_hall": ("magma", "cavern", "forge"),
    "aquifer_vault": ("cistern", "cavern", "aquifer"),
    "underground_sea": ("underground sea", "sunless sea", "aquifer"),
    "underground_river": ("underground river", "underflow", "spring"),
    "mine": ("mine", "mine shaft", "delving"),
}


def _underworld_rows(world_dir: str, *, write_cache: bool = True,
                     records: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """The named places of the underworld a dossier opens: caverns, seas,
    rivers, the mine shafts and the author's own portals (the geosite
    portals have their own pages)."""
    if records is None:
        try:
            from world.underworld import world_underworld
            records, _grids = world_underworld(world_dir, write_cache=write_cache)
        except (OSError, ValueError, KeyError, TypeError):
            return []
    from world.underworld import named_places
    return [row for row in named_places(records)
            if row["group"] != "portals" or row.get("kind") == "mine"
            or (row.get("source") == "author" and not row.get("source_id"))]


def _underworld_portal(world_dir: str, site: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The underworld portal a surface geosite is, if it is one and the
    layer is already measured (a dossier must not wait for it)."""
    try:
        from world.underworld import cached_underworld
        records = cached_underworld(world_dir)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    for row in (records or {}).get("portals") or []:
        if row.get("source") == "geosite" and row.get("source_id") == site.get("id"):
            return {"portal": row, "records": records}
    return None


def _underworld_subtitle(row: Mapping[str, Any]) -> str:
    from world.underworld import KIND_LABELS as UNDER_LABELS, TIERS
    tiers = {key: label for _value, key, label, _note in TIERS}
    bits = [UNDER_LABELS.get(row["kind"], row["kind"]), tiers.get(row.get("tier"), "")]
    if row.get("length_km"):
        bits.append(_km(row["length_km"]))
    elif row.get("area_km2"):
        bits.append(_km2(row["area_km2"]))
    elif row.get("depth_m"):
        bits.append(_m(row["depth_m"]))
    return " · ".join(bit for bit in bits if bit)


_OUTLET_WORDS = {
    "spring": Text("at a spring where the limestone ends"),
    "coast": Text("under the shore, into the sea"),
    "sea": Text("into an underground sea"),
    "sump": Text("in a sump under a closed basin"),
}


def _underworld_dossier(world: _World, fid: str) -> Dict[str, Any]:
    from world.underworld import BIOME_LABELS, KIND_LABELS as UNDER_LABELS, TIERS, find, world_underworld
    records, _grids = world_underworld(world.dir)
    row = find(records, fid)
    if row is None:
        raise KeyError(f"No underworld place {fid!r} in this world")
    tiers = {key: (label, note) for _value, key, label, note in TIERS}
    name = str(row["name"])
    lat, lon = row.get("lat"), row.get("lon")
    dossier = _base("underworld", fid, name, _underworld_subtitle(row), lat, lon)
    facts = [_fact(Text("Kind"), Text(UNDER_LABELS.get(row["kind"], row["kind"])), DERIVED)]
    if row.get("tier") in tiers:
        label, note = tiers[row["tier"]]
        facts.append(_fact(Text("Depth tier"), Text(label), DERIVED, note=note))
    if row.get("biome") in BIOME_LABELS:
        facts.append(_fact(Text("Life down there"), Text(BIOME_LABELS[row["biome"]]), SUGGESTION))
    if row.get("reason"):
        facts.append(_fact(Text("Why here"), Text(row["reason"]), DERIVED))
    if row.get("depth_m"):
        facts.append(_fact(Text("Depth below the surface"), Text("about {depth}", depth=_m(row["depth_m"])),
                           SUGGESTION))
    if row.get("span_km"):
        facts.append(_fact(Text("Span"), _km(row["span_km"]), SUGGESTION))
    if row.get("area_km2"):
        facts.append(_fact(Text("Extent"), _km2(row["area_km2"]), DERIVED))
    if row.get("stored_water_km3"):
        facts.append(_fact(Text("Water held"), Text("about {volume} km³", volume=_fmt(row["stored_water_km3"])),
                           DERIVED))
    if row.get("length_km"):
        facts.append(_fact(Text("Length"), _km(row["length_km"]), DERIVED))
    if row["kind"] == "underground_river":
        facts.append(_fact(Text("Goes underground at"), _m(row.get("sink_elevation_m")), DERIVED))
        facts.append(_fact(Text("Comes out"), _OUTLET_WORDS.get(row.get("outlet"), row.get("outlet")), DERIVED))
        if row.get("joins_river_name"):
            facts.append(_fact(Text("Feeds"), row["joins_river_name"], DERIVED))
            dossier["related"].append({"id": f"rivers:{row['joins_river']}", "name": row["joins_river_name"],
                                       "kind": "rivers", "relation": Text("its spring feeds")})
    if row.get("mineral"):
        facts.append(_fact(Text("Worked for"), str(row["mineral"]), DERIVED))
    if row.get("name_meaning"):
        facts.append(_fact(Text("The name means"), row["name_meaning"], DERIVED))
    if row.get("name_say") or row.get("name_meaning"):
        dossier["pronunciation"] = {"say": row.get("name_say"), "gloss": row.get("name_meaning"),
                                    "language": row.get("name_language")}
    dossier["sections"].append(_section("underworld", Text("Under the world"), facts))
    # The layers' links: the portals that lead down here, the cavern a
    # shaft or a sea leads to, the rivers that run into a sea.
    by_id = {r["id"]: r for group in ("caverns", "seas", "rivers", "portals")
             for r in records.get(group) or []}
    from world.geosite_specs import GAZETTEER_KIND

    def link(target: Mapping[str, Any], relation: Text) -> None:
        if not target.get("name"):
            return
        if target.get("source") == "geosite":
            family = {"cenote": "cave", "sinkhole": "cave", "cave_mouth": "cave", "lava_tube": "cave",
                      "caldera_vent": "volcano"}.get(target["kind"])
            gid = f"{GAZETTEER_KIND[family]}:{target['source_id']}" if family else None
        else:
            gid = f"underworld:{target['id']}"
        if gid:
            dossier["related"].append({"id": gid, "name": target["name"], "kind": gid.split(":", 1)[0],
                                       "relation": relation})

    if row.get("leads_to") in by_id:
        link(by_id[row["leads_to"]], Text("leads down to"))
    for portal in records.get("portals") or []:
        if portal.get("leads_to") == fid:
            link(portal, Text("a way down"))
    for river in records.get("rivers") or []:
        if river.get("outlet_sea") == fid:
            link(river, Text("drains into it"))
    if row.get("outlet_sea") in by_id:
        link(by_id[row["outlet_sea"]], Text("drains into"))
    if row.get("sink_portal") in by_id:
        link(by_id[row["sink_portal"]], Text("goes underground at"))
    _landmark_common(world, dossier, lat, lon, name=name, radius_km=200.0)
    # The cell's weather, its year and what a character would notice there
    # are the ground's, hundreds of metres overhead: no rain on roofs and no
    # daylight reach a cavern. The year and the senses go; the climate,
    # water and ground stay, named for the surface they describe.
    dossier["seasons"] = []
    dossier["senses"] = {}
    above = {"climate": Text("Climate at the surface above"), "water": Text("Water at the surface above"),
             "ground": Text("Ground at the surface above")}
    for section in dossier["sections"]:
        if section and section.get("id") in above:
            section["title"] = above[section["id"]]
    dossier["caveats"].append(Text(
        "Read by rules from the saved rock, karst, rifts, heat, aquifers and drainage; "
        "the underworld is placed, not surveyed, and a place is one cell of many kilometres."))
    return _finish(world, dossier)


def _geosite_rows(world_dir: str, *, write_cache: bool = True) -> List[Tuple[str, Dict[str, Any]]]:
    """Every named volcano, cave and coastal landform with its gazetteer
    kind; none for a world whose fields cannot be read."""
    try:
        from world.geosites import world_geosites
        # Measured once per saved world and kept in its derived cache
        # (.geosites-cache, world/storage.py CACHE_DIRS), which a rebuild's new
        # fields make stale; the gazetteer writes nothing else.
        sites = world_geosites(world_dir, write_cache=write_cache).get("sites") or []
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [(_GEOSITE_KIND_OF[site["family"]], site) for site in sites
            if site.get("name") and site.get("family") in _GEOSITE_KIND_OF]


def _geosite_subtitle(site: Mapping[str, Any]) -> str:
    bits = [str(site.get("kind_label") or "")]
    if site.get("status"):
        bits.append(str(site["status"]))
    if site.get("family") in ("spring", "vent") and site.get("temperature_c") is not None:
        if site.get("kind") == "vent_field":
            bits.append(str(site.get("vent_type") or ""))
        elif site.get("kind") == "hot_spring":
            bits.append(str(site.get("temperature_class") or ""))
        bits.append(f"{_fmt(site['temperature_c'])} °C")
        return " · ".join(bit for bit in bits if bit)
    if site.get("length_km"):
        bits.append(_km(site["length_km"]))
    elif site.get("family") == "volcano" and site.get("elevation_m") is not None:
        bits.append(_m(site["elevation_m"]))
    return " · ".join(bit for bit in bits if bit)


_STATE_WORDS = {
    "active": Text("Active: erupting in living memory, or could at any time"),
    "dormant": Text("Dormant: quiet for centuries, not dead"),
    "extinct": Text("Extinct: the fire under it has gone"),
}


def underworld_edits_active(world_dir: str) -> bool:
    try:
        from . import underworld_edits
        return underworld_edits.active(world_dir)
    except (ImportError, OSError, ValueError):
        return False


def _geosite_dossier(world: _World, kind: str, fid: str) -> Dict[str, Any]:
    from world.geosite_specs import KIND_NOTES
    site = next((row for gk, row in _geosite_rows(world.dir)
                 if gk == kind and str(row["id"]) == fid), None)
    if site is None:
        raise KeyError(f"No {KIND_LABELS[kind].lower()} {fid!r} in this world")
    name = str(site["name"])
    lat, lon = site.get("lat"), site.get("lon")
    portal_for_site = None
    removed_site = False
    if underworld_edits_active(world.dir):
        try:
            from .underworld import world_underworld
            under_records, _under_grids = world_underworld(world.dir)
            removed_sites = {str(row["source_id"]) for row in
                             (under_records.get("underworld_edits") or {}).get("removed_portals") or []
                             if row.get("source_id") is not None and row.get("kind") != "mine"}
            removed_site = str(site["id"]) in removed_sites
            if not removed_site:
                portal_for_site = next(
                    (row for row in under_records.get("portals") or []
                     if str(row.get("source_id")) == str(site["id"])
                     and row.get("source") in ("geosite", "author")
                     and row.get("kind") != "mine"), None)
                if portal_for_site and portal_for_site.get("name"):
                    name = str(portal_for_site["name"])
                if portal_for_site and portal_for_site.get("lat") is not None:
                    lat, lon = portal_for_site["lat"], portal_for_site["lon"]
        except (OSError, ValueError, TypeError):
            portal_for_site = None
    if removed_site:
        raise KeyError(f"No {KIND_LABELS[kind].lower()} {fid!r} in this world")
    dossier = _base(kind, fid, name, _geosite_subtitle(site), lat, lon)
    if kind == "caves":
        dossier["site_map"] = "cave"
    facts = [_fact(Text("Kind"), site.get("kind_label"), DERIVED, note=KIND_NOTES.get(site["kind"], ""))]
    if site.get("status"):
        facts.append(_fact(Text("State"), _STATE_WORDS.get(site["status"], site["status"]), DERIVED))
    if site.get("reason"):
        facts.append(_fact(Text("Why here"), site["reason"], DERIVED))
    if site.get("temperature_c") is not None:
        kind_word = {"hot_spring": site.get("temperature_class"), "vent_field": site.get("vent_type"),
                     "cold_seep": Text("as cold as the deep water round it")}.get(site["kind"])
        heat = _fmt(site["temperature_c"])
        value = (Text("about {temperature} °C, {kind}", temperature=heat, kind=kind_word) if kind_word
                 else Text("about {temperature} °C", temperature=heat))
        where = {"vent_field": Text("Water at the vent"), "cold_seep": Text("Water at the seep")}.get(
            site["kind"], Text("Water at the spring"))
        facts.append(_fact(where, value, SUGGESTION))
    elevation = _num(site.get("elevation_m"))
    if elevation is not None and site["family"] != "coast":
        if site["family"] in ("spring", "vent"):
            label = Text("Depth") if elevation < 0 else Text("Height")
        elif site["family"] == "cave":
            label = Text("Entrance at") if site["kind"] != "sinkholes" else Text("Ground level")
        elif site["family"] in ("landmark", "glacial") and site["kind"] not in ("peak", "tepui", "inselberg",
                                                                                   "cirque"):
            label = Text("Below sea level") if elevation < 0 else Text("Ground level")
        elif site["kind"] in ("crater_lake", "maar", "mud_volcano"):
            label = Text("Ground level")
        else:
            label = Text("Summit") if elevation > 0 else Text("Summit below the sea")
        facts.append(_fact(label, _m(abs(elevation))))
    if site.get("below_sea_level_km2"):
        facts.append(_fact(Text("Ground below sea level"), _km2(site["below_sea_level_km2"]), DERIVED))
    if site.get("age_myr") is not None:
        facts.append(_fact(Text("Age"), Text("about {age} million years", age=_fmt(site["age_myr"], 1)), DERIVED))
    if site.get("river"):
        facts.append(_fact(Text("River"), site["river"], DERIVED))
        listed = {f"R{row['rank'] if isinstance(row.get('rank'), int) else index}"
                  for index, row in enumerate(world.summary.get("rivers") or [], 1)
                  if isinstance(row, Mapping)}
        if site.get("river_id") in listed:
            dossier["related"].append({"id": f"rivers:{site['river_id']}", "name": site["river"],
                                       "kind": "rivers", "relation": Text("its river")})
    if site.get("fjords") is not None:
        facts.append(_fact(Text("Fjords cut below the sea"), str(site["fjords"]) if site["fjords"]
                           else Text("none a whole cell wide; the fjords are narrower than the map's cells"),
                           DERIVED))
    if site.get("tidal_range_m") is not None:
        facts.append(_fact(Text("Tidal range"), Text("about {range} m", range=_fmt(site["tidal_range_m"], 1)), DERIVED))
    if site.get("mouth_width_km"):
        facts.append(_fact(Text("Width at the mouth"), _km(site["mouth_width_km"]), DERIVED))
    if site.get("drainage_km2"):
        facts.append(_fact(Text("River basin"), _km2(site["drainage_km2"]), DERIVED))
    if site.get("width_km"):
        facts.append(_fact(Text("Narrowest"), _km(site["width_km"]), DERIVED))
    if site.get("sides_km2"):
        sides = site["sides_km2"]
        facts.append(_fact(Text("Joins"), Text("{one} of land to {other}", one=_km2(sides[0]), other=_km2(sides[1])),
                           DERIVED))
    if site.get("length_km"):
        word = (Text("Known passages") if site["family"] == "cave" else Text("Fjorded coast")
                if site.get("fjords") is not None else Text("Length"))
        facts.append(_fact(word, _km(site["length_km"]),
                           SUGGESTION if site["family"] == "cave" else DERIVED))
    if site.get("depth_m"):
        word = Text("Deepest point") if site["family"] == "cave" else Text("Greatest depth")
        facts.append(_fact(word, _m(site["depth_m"]), SUGGESTION if site["family"] == "cave" else DERIVED))
    if site.get("relief_m"):
        facts.append(_fact(Text("Local relief"), _m(site["relief_m"]), DERIVED))
    if site.get("extent_km2"):
        facts.append(_fact(Text("Extent"), _km2(site["extent_km2"]), DERIVED))
    if site.get("wall_m"):
        facts.append(_fact(Text("Walls rise to"), _m(site["wall_m"]), DERIVED))
    if site.get("area_km2"):
        facts.append(_fact(Text("Water at map scale"), _km2(site["area_km2"]), DERIVED))
    if site.get("islands"):
        facts.append(_fact(Text("Islands seen at map scale"), str(site["islands"]), DERIVED))
    if site.get("highest_m"):
        facts.append(_fact(Text("Highest point"), _m(site["highest_m"]), DERIVED))
    if site.get("volcanoes"):
        facts.append(_fact(Text("Volcanoes"), Text("{count}, {active} active", count=site["volcanoes"],
                                                   active=site.get("active_volcanoes") or 0), DERIVED))
    if site.get("cliff_m"):
        facts.append(_fact(Text("Cliffs the waves raised"), Text("up to {height}", height=_m(site["cliff_m"])), DERIVED))
    if site.get("top_m"):
        facts.append(_fact(Text("Cliff tops"), Text("up to {height}", height=_m(site["top_m"])), DERIVED))
    if site.get("stacks"):
        facts.append(_fact(Text("Sea stacks at map scale"), str(site["stacks"]), DERIVED))
    if site.get("barrier_km"):
        facts.append(_fact(Text("Barrier islands"), _km(site["barrier_km"]), DERIVED))
    if site.get("inlets") is not None and site["kind"] == "lagoon":
        facts.append(_fact(Text("Tidal inlets"), str(site["inlets"]), DERIVED))
    if site.get("bank_km2"):
        facts.append(_fact(Text("Shallow reef bank"), _km2(site["bank_km2"]), DERIVED))
    if site.get("reef_km2"):
        facts.append(_fact(Text("Living reef"), _km2(site["reef_km2"]), DERIVED))
    if site.get("name_say") or site.get("name_meaning"):
        dossier["pronunciation"] = {"say": site.get("name_say"), "gloss": site.get("name_meaning"),
                                    "language": site.get("name_language")}
    if site.get("name_meaning"):
        facts.append(_fact(Text("The name means"), site["name_meaning"], DERIVED))
    if site.get("name_language"):
        facts.append(_fact(Text("Tongue"), _tongue_name(world.names, site["name_language"]), DERIVED))
    town = site.get("nearest_settlement") or {}
    if town.get("name"):
        facts.append(_fact(Text("Nearest settlement"), f"{town['name']}, {_km(town.get('distance_km'))}", DERIVED))
    below = _underworld_portal(world.dir, site)
    if below is None and portal_for_site is not None:
        below = {"portal": portal_for_site, "records": under_records}
    if below:
        portal, records = below["portal"], below["records"]
        facts.append(_fact(Text("Way down"), Text("A portal to the Underworld ({kind})",
                                                  kind=Text(portal["kind_label"])), DERIVED))
        cavern = next((row for row in records.get("caverns") or [] if row["id"] == portal.get("leads_to")), None)
        if cavern and cavern.get("name"):
            dossier["related"].append({"id": f"underworld:{cavern['id']}", "name": cavern["name"],
                                       "kind": "underworld", "relation": Text("leads down to")})
        river = next((row for row in records.get("rivers") or [] if row.get("sink_portal") == portal["id"]), None)
        if river and river.get("name"):
            dossier["related"].append({"id": f"underworld:{river['id']}", "name": river["name"],
                                       "kind": "underworld", "relation": Text("its water runs on as")})
    title = {"volcano": Text("The volcano"), "cave": Text("The cave"), "coast": Text("The landform"),
             "spring": Text("The spring"), "vent": Text("The vents"), "landmark": Text("The landmark"),
             "glacial": Text("The landform")}[site["family"]]
    dossier["sections"].append(_section("geosite", title, facts))
    _landmark_common(world, dossier, lat, lon, name=name, radius_km=200.0)
    if site.get("authored"):
        dossier["caveats"].append(Text("The author set this landform down with the Sculptor."))
    elif site["kind"] in SHAPED_COAST_KINDS or (site["kind"] == "fjord" and site.get("fjords") is not None):
        dossier["caveats"].append(Text(
            "Read from the saved ground and what the build's plates, waves, glaciers and rising sea "
            "did to it; a site is one cell of many kilometres, and its finer shape is not drawn."))
    else:
        dossier["caveats"].append(Text(
            "Found by rules read over the saved geology and shore, not simulated eruptions, dissolution "
            "or waves; a site is one cell of many kilometres."))
    return _finish(world, dossier)


#: Coastal kinds read from the ground the coastal steps shaped (world/geosite_shaped.py).
SHAPED_COAST_KINDS = frozenset({"ria", "estuary", "headland", "sea_cliffs", "isthmus", "island_arc",
                                "spit", "barrier_reef", "fringing_reef"})


def _own_region_dossier(world: _World, fid: str) -> Dict[str, Any]:
    """A region the author drew: what it takes in, measured over its cells
    (world/own_regions.py), and the climate at its heart."""
    import numpy as np
    from .own_regions import KIND_LABELS as OWN_KIND_LABELS, cell_areas_km2, state
    region = next((row for row in world.own_regions if row["id"] == fid), None)
    if region is None:
        raise KeyError(f"No region {fid!r} in this world")
    held = state(world.dir)
    mask = held["masks"].get(fid)
    ground = held["ground"]
    record = next((row for row in held["document"]["regions"] if row["id"] == fid), {})
    name = str(region["name"])
    label = OWN_KIND_LABELS.get(region.get("kind"), "Region")
    centre = region.get("anchor") or region.get("centroid") or {}
    lat, lon = centre.get("latitude_deg"), centre.get("longitude_deg")
    dossier = _base("lands", fid, name, Text("{label} · {area}", label=Text(label),
                                             area=_km2(region.get("area_km2"))), lat, lon)
    dossier["kind_label"] = _said(label)
    share = float(region.get("land_share") or 0.0)
    facts = [
        _fact(Text("Kind"), Text(label), AUTHORED),
        _fact(Text("Area"), Text("{area}; {land} of it land, {sea} sea", area=_km2(region.get("area_km2")),
                                 land=_pct(share), sea=_pct(1.0 - share)), MEASURED),
    ]
    if record.get("notes"):
        facts.append(_fact(Text("Your notes"), record["notes"], AUTHORED))
    land_cells = mask & ground.land if mask is not None else None
    realm_rows: List[dict] = []
    natural_rows: List[dict] = []
    settlement_rows: List[dict] = []
    river_rows: List[dict] = []
    path = os.path.join(world.dir, "world_data.npz")
    if land_cells is not None and land_cells.any() and os.path.isfile(path):
        areas = np.broadcast_to(cell_areas_km2(ground.height, ground.width, ground.radius_km), mask.shape)
        weights = areas[land_cells]
        with np.load(path, allow_pickle=False) as data:
            def field(key):
                return np.asarray(data[key])[land_cells] if key in data.files and data[key].shape == mask.shape else None
            elevation = field("elevation")
            temperature = field("temp_annual")
            rain = field("precip_annual")
            biome = field("biome_id")
            realm = field("realm")
        if elevation is not None:
            facts.append(_fact(Text("Height"), Text("{typical} typical, from {low} to {high}",
                                                    typical=_m(float(np.median(elevation))),
                                                    low=_m(float(elevation.min())), high=_m(float(elevation.max())))))
        if temperature is not None and rain is not None:
            facts.append(_fact(Text("Mean climate"), Text("{temperature}, {rain} of rain a year",
                                                          temperature=_c(float(np.average(temperature, weights=weights))),
                                                          rain=_mm(float(np.average(rain, weights=weights))))))
        if biome is not None:
            try:
                from .biomes import BIOME_INDEX, BIOME_NAMES
                from .biome_author import names_for
                own_names = names_for(world.dir)
                values, inverse = np.unique(biome, return_inverse=True)
                totals = np.bincount(inverse, weights=weights)
                ranked = sorted(zip(totals, values), reverse=True)[:3]

                def _biome_word(value: int):
                    key = next((name for name, index in BIOME_INDEX.items()
                                if index == int(value)), None)
                    if key and key in own_names:
                        return own_names[key]
                    return _word(BIOME_NAMES[int(value)])

                words = [f"{_biome_word(value)} ({_pct(total / weights.sum())})"
                         for total, value in ranked if 0 <= int(value) < len(BIOME_NAMES)]
                if words:
                    facts.append(_fact(Text("Biomes"), ", ".join(str(word) for word in words), DERIVED))
                painted = field("biome_author")
                if painted is not None and bool((np.asarray(painted) > 0).any()):
                    facts.append(_fact(Text("Biome source"), Text("Painted"), AUTHORED))
            except ImportError:  # pragma: no cover
                pass
        realm_names = world.names.get("realms") or {}
        if realm is not None:
            values, inverse = np.unique(realm, return_inverse=True)
            totals = np.bincount(inverse, weights=weights)
            for total, value in sorted(zip(totals, values), reverse=True):
                rfid = f"C{int(value) + 1}"
                if int(value) >= 0 and realm_names.get(rfid):
                    realm_rows.append({"id": f"realms:{rfid}", "name": realm_names[rfid], "kind": "realms",
                                       "relation": Text("holds {area}", area=_km2(total))})
        natural = held["natural"][land_cells]
        values, inverse = np.unique(natural, return_inverse=True)
        totals = np.bincount(inverse, weights=weights)
        for total, value in sorted(zip(totals, values), reverse=True):
            other = world.regions_by_id.get(f"phys_{int(value):04d}")
            if int(value) >= 0 and other and other.get("name"):
                natural_rows.append({"id": f"lands:{other['id']}", "name": other["name"], "kind": "lands",
                                     "relation": Text("{share} of its land", share=_pct(total / weights.sum()))})
    found = _region_record(world.dir)
    if found is not None:
        # A region world's places inside it, on its own map.
        from .own_region_maps import region_dossier
        try:
            card = region_dossier(world.dir, found[2], fid)
        except (KeyError, OSError, ValueError):
            card = {}
        for place in card.get("holds") or []:
            settlement_rows.append({"id": f"regionplaces:{place['id']}", "name": place["name"],
                                    "kind": "regionplaces",
                                    "relation": _said(REGION_CLASS_LABELS.get(place.get("class"), "Town"))})
    if mask is not None:
        for row in world.settlements:
            try:
                inside = bool(mask[int(row["row"]), int(row["col"])])
            except (TypeError, ValueError, IndexError, KeyError):
                continue
            if inside:
                settlement_rows.append({"id": f"cities:{row['id']}", "name": row["name"], "kind": "cities",
                                        "relation": _said(row["tier"])})
        settlement_rows.sort(key=lambda row: (0 if row["relation"] == _said("Capital") else 1, row["name"]))
        river_rows = _rivers_through(world, mask)
    if realm_rows:
        facts.append(_fact(Text("Realms"), ", ".join(row["name"] for row in realm_rows[:8]), DERIVED))
    if natural_rows:
        facts.append(_fact(Text("Natural regions"), ", ".join(row["name"] for row in natural_rows[:8]), DERIVED))
    if river_rows:
        facts.append(_fact(Text("Rivers"), ", ".join(row["name"] for row in river_rows[:8]), DERIVED))
    if settlement_rows:
        facts.append(_fact(Text("Settlements"), Text("{count} inside it", count=len(settlement_rows)), MEASURED))
    dossier["sections"].append(_section("region", Text("The region"), facts))
    dossier["related"].extend(realm_rows[:MAX_LIST])
    dossier["related"].extend(natural_rows[:MAX_LIST])
    dossier["related"].extend(river_rows[:MAX_LIST])
    dossier["related"].extend(settlement_rows[:MAX_LIST])
    if _landmark_common(world, dossier, lat, lon, name=name):
        dossier["caveats"].append(Text("Climate and ground are read at one cell at the region's centre; the figures above describe the whole region."))
    page = world.page_for("lands", fid, name)
    if page:
        dossier["pages"].append(page)
    return _finish(world, dossier)


def _rivers_through(world: _World, mask) -> List[dict]:
    """The named rivers whose course runs through a set of cells, the
    longest stretch inside it first."""
    import numpy as np
    try:
        from .hydrology_export import saved_named_rivers
        from .river_courses import course_stretches, numbered_courses
        names = world.names.get("rivers") or {}
        hydro = saved_named_rivers(world.dir, mask) if names else None
    except (ImportError, OSError, ValueError, KeyError):
        return []
    if hydro is None:
        return []
    flat = np.asarray(mask).reshape(-1)
    found = []
    try:
        for number, course in numbered_courses(hydro, (world.names.get("feature_order") or {}).get("rivers"), 60):
            name = names.get(f"R{number}")
            if not name:
                continue
            cells = [np.asarray(stretch, dtype=np.int64).reshape(-1) for stretch in course_stretches(hydro, course)]
            cells = np.concatenate(cells) if cells else np.zeros(0, dtype=np.int64)
            cells = cells[(cells >= 0) & (cells < flat.size)]
            inside = int(flat[cells].sum()) if cells.size else 0
            if inside:
                found.append((inside, number, name))
    except (IndexError, KeyError, TypeError, ValueError):
        return []
    return [{"id": f"rivers:R{number}", "name": name, "kind": "rivers", "relation": Text("runs through it")}
            for _inside, number, name in sorted(found, key=lambda row: (-row[0], row[1]))]


def _land_dossier(world: _World, fid: str) -> Dict[str, Any]:
    if fid.startswith("own_"):
        return _own_region_dossier(world, fid)
    region = world.regions_by_id.get(fid)
    if not region:
        raise KeyError(f"No natural region {fid!r} in this world")
    try:
        from .physiography import region_detail
        detail = region_detail(world.physiography, fid) or dict(region)
    except ImportError:  # pragma: no cover
        detail = dict(region)
    name = str(region.get("name") or fid)
    centroid = region.get("centroid") or {}
    lat, lon = centroid.get("latitude_deg"), centroid.get("longitude_deg")
    dossier = _base("lands", fid, name, Text("{label} · {area}", label=region.get("label") or Text("natural region"),
                                             area=_km2(region.get("area_km2"))), lat, lon)
    elev = region.get("elevation_m") or {}
    facts = [
        _fact(Text("Character"), f"{region.get('label')} ({region.get('landform')}, {region.get('character')})", DERIVED),
        _fact(Text("Area"), Text("{area}, {share} of the world's land", area=_km2(region.get("area_km2")),
                                 share=_pct(region.get("area_share"), 1))),
        _fact(Text("Height"), Text("{typical} typical, from {low} to {high}; relief {relief}", typical=_m(elev.get("median")),
                                   low=_m(elev.get("min")), high=_m(elev.get("max")), relief=_m(region.get("relief_m")))),
        _fact(Text("Mean climate"), Text("{temperature}, moisture index {index}", temperature=_c(region.get("temperature_c")),
                                         index=_fmt(region.get("moisture_index"), 2))),
        _fact(Text("To the coast"), _km(region.get("coast_distance_km"))),
    ]
    if (detail.get("dominant_biome") or {}).get("name"):
        facts.append(_fact(Text("Dominant biome"), _word(detail["dominant_biome"]["name"]), DERIVED))
    if (detail.get("dominant_bedrock") or {}).get("name"):
        facts.append(_fact(Text("Bedrock"), detail["dominant_bedrock"]["name"], DERIVED))
    sand = _sand_sea_fact(region.get("erg"))
    if sand:
        facts.append(sand)
    if region.get("isolated"):
        facts.append(_fact(Text("Isolation"), Text("an island region with no land neighbour"), DERIVED))
    neighbours = [n for n in (detail.get("neighbours") or []) if isinstance(n, Mapping) and n.get("name")]
    if neighbours:
        facts.append(_fact(Text("Borders"), ", ".join(_with_label(n['name'], n.get('label')) for n in neighbours[:8]), DERIVED))
        dossier["related"].extend({"id": f"lands:{n['id']}", "name": n["name"], "kind": "lands",
                                   "relation": Text("borders")} for n in neighbours[:8])
    dossier["sections"].append(_section("region", Text("The land"), facts))
    realms, settlements = _related_from_links(world, [fid])
    dossier["related"].extend(realms)
    dossier["related"].extend(settlements[:MAX_LIST])
    if _landmark_common(world, dossier, lat, lon, name=name, bucket="physiography", fid=fid):
        dossier["caveats"].append(Text("Climate and ground are read at one cell at the region's centre; the figures above describe the whole region."))
    page = world.page_for("lands", fid, name)
    if page:
        dossier["pages"].append(page)
    return _finish(world, dossier)


def _species_dossier(world: _World, fid: str) -> Dict[str, Any]:
    from . import author_species, species_ranges

    authored, mode = author_species.configuration(world.dir)
    try:
        row = species_ranges.species(fid, authored=authored)
    except ValueError as exc:
        raise KeyError(f"No species {fid!r}") from exc
    name = row["name"] if row["group"] == "author_species" else _word(row["name"])
    dossier = _base("species", fid, name, Text(species_ranges.GROUP_LABELS[row["group"]]))
    dossier["species_map"] = fid
    labels = {"flexible": "Very flexible", "balanced": "Balanced", "realistic": "Very realistic"}
    facts = [_fact(Text("Ecosystem realism"), Text(labels[mode]), AUTHORED)]
    for band in species_ranges.needs(row):
        low, high, unit = band["low"], band["high"], band["unit"]
        if low is None and high is None:
            continue
        if low is None:
            value = f"≤ {high:g} {unit}".rstrip()
        elif high is None:
            value = f"≥ {low:g} {unit}".rstrip()
        else:
            value = Text("{low} to {high} {unit}" if unit else "{low} to {high}",
                         low=f"{low:g}", high=f"{high:g}", **({"unit": unit} if unit else {}))
        facts.append(_fact(Text(band["label"]), value, DERIVED))
    if row.get("uses"):
        facts.append(_fact(Text("Uses"), ", ".join(row["uses"]), DERIVED))
    catalogue = (*species_ranges.MAP_SPECIES, *authored)
    names = {entry["id"]: entry["name"] for entry in catalogue}
    relations = author_species.relationship_notes(authored, names).get(fid, ())
    paragraphs = [row["note"], *map(_said, species_ranges.habits(row)), *relations]
    dossier["sections"].append(_section("habitat", Text("Habitat requirements"), facts, paragraphs))
    related = {link["target"] for link in row.get("links", ())}
    related.update(entry["id"] for entry in authored if any(link["target"] == fid for link in entry["links"]))
    dossier["related"].extend({"id": f"species:{key}", "kind": "species", "name": names[key]}
                              for key in sorted(related))
    return _finish(world, dossier)


def _painted_biome_word(world_dir: str, index: int):
    """Painted or simulated for this biome, or None when nobody has painted.

    Absent when the archive has no mask, so an unpainted world's dossier
    stays the one it always was.
    """
    import numpy as np
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        return None
    try:
        with np.load(path, allow_pickle=False) as data:
            if "biome_author" not in data.files or "biome_id" not in data.files:
                return None
            mask = np.asarray(data["biome_author"])
            biome = np.asarray(data["biome_id"])
    except (OSError, ValueError):
        return None
    if mask.shape != biome.shape:
        return None
    here = biome == index
    if not bool(here.any()):
        return None
    return Text("Painted") if bool((mask[here] > 0).any()) else Text("Simulated")


def _biome_dossier(world: _World, fid: str) -> Dict[str, Any]:
    try:
        from .biome_traits import TERRAN_TRADE_GOODS, TERRAN_TRAITS
        from .biomes import BIOME_INDEX, BIOME_NAMES
    except ImportError as exc:  # pragma: no cover
        raise KeyError("Biome vocabulary unavailable") from exc
    index = int(fid) if fid.isdigit() else -1
    if not 0 <= index < len(BIOME_NAMES):
        raise KeyError(f"No biome {fid!r}")
    name = BIOME_NAMES[index]
    key = next((k for k, v in BIOME_INDEX.items() if v == index), None)
    from .biome_author import names_for
    author_name = names_for(world.dir).get(key) if key else None
    # An author's own biome (world/custom_biomes.py) says what it is, and
    # reads as the biome it behaves like for travellers, goods and senses.
    from .custom_biomes import host_key, reading as own_reading
    own = own_reading(index)
    trait_key = host_key(key) if own and key else key
    senses_name = BIOME_NAMES[BIOME_INDEX[trait_key]] if own and trait_key in BIOME_INDEX else name
    areas = {str(row.get("biome")): _num(row.get("area_km2")) for row in (world.summary.get("biome_areas") or []) if isinstance(row, Mapping)}
    area = areas.get(name)
    dossier = _base("biomes", fid, author_name if author_name else _word(name),
                    _km2(area) if area else "")
    planet = world.summary.get("planet") or {}
    land_area = _num(planet.get("land_area_km2"))
    facts = []
    from .biomes import explain_grassland
    grassland_reading = explain_grassland(key)
    if grassland_reading:
        facts.append(_fact(Text("Classification"), grassland_reading, DERIVED))
    if own:
        facts.append(_fact(Text("Classification"), own["why"], AUTHORED))
        if own["description"]:
            facts.append(_fact(Text("In your words"), own["description"], AUTHORED))
    if area is not None:
        facts.append(_fact(Text("Extent"), Text("{area}, {share} of the land", area=_km2(area), share=_pct(area / land_area))
                           if land_area and key and not TERRAN_TRAITS.get(trait_key, {}).get('aquatic') else f"{_km2(area)}"))
    traits = [t for t, v in (TERRAN_TRAITS.get(trait_key or "", {}) or {}).items() if v >= 0.5]
    if traits:
        words = {"waterlogged": Text("waterlogged, slow going"), "fevered": Text("unhealthy to settle in — fevers"),
                 "impassable_cold": Text("cold enough to close travel"),
                 "forested": Text("forested enough to hide an army"),
                 "parched": Text("parched; water decides everything"), "aquatic": Text("open water")}
        facts.append(_fact(Text("For travellers"), Joined([words.get(t, t) for t in traits], "; "), DERIVED))
    if trait_key and TERRAN_TRADE_GOODS.get(trait_key):
        facts.append(_fact(Text("Trade goods"), TERRAN_TRADE_GOODS[trait_key], DERIVED))
    if BIOME_LIVING.get(senses_name):
        facts.append(_fact(Text("Living things"), Text(BIOME_LIVING[senses_name]), PROMPT))
    towns = [row for row in world.settlements if str(row["data"].get("biome")) == name]
    if towns:
        temps = [_num(row["data"].get("temp_annual_c")) for row in towns]
        temps = [t for t in temps if t is not None]
        rains = [_num(row["data"].get("precip_mm")) for row in towns]
        rains = [r for r in rains if r is not None]
        if temps and rains:
            facts.append(_fact(Text("Where people live in it"), Text(
                "{count} settlements; {cold} to {warm} mean, {dry} to {wet} of rain", count=len(towns),
                cold=_c(min(temps)), warm=_c(max(temps)), dry=_mm(min(rains)), wet=_mm(max(rains))), DERIVED))
        towns.sort(key=lambda row: (0 if row["tier"] == "Capital" else 1 if row["tier"] == "Regional centre" else 2, row["name"]))
        dossier["related"].extend({"id": f"cities:{row['id']}", "name": row["name"], "kind": "cities",
                                   "relation": _said(row["tier"].lower())} for row in towns[:MAX_LIST])
    regions = [r for r in world.regions if r.get("dominant_biome_id") == index]
    regions.sort(key=lambda r: -(_num(r.get("area_km2")) or 0.0))
    if regions:
        facts.append(_fact(Text("Natural regions of it"), ", ".join(f"{r.get('name')}" for r in regions[:8]), DERIVED))
        dossier["related"].extend({"id": f"lands:{r['id']}", "name": r.get("name"), "kind": "lands", "relation": str(r.get("label") or "")} for r in regions[:MAX_LIST])
    realm_names = world.names.get("realms") or {}
    holders = []
    for rfid, geo in (world.summary.get("realm_geography") or {}).items():
        for row in (geo.get("biomes") or []) if isinstance(geo, Mapping) else []:
            if isinstance(row, Mapping) and row.get("biome") == name and realm_names.get(rfid):
                holders.append((_num(row.get("share_pct")) or 0.0, rfid))
    holders.sort(reverse=True)
    if holders:
        facts.append(_fact(Text("Realms built on it"), ", ".join(f"{realm_names[r]} ({_fmt(s)}%)" for s, r in holders[:6]), DERIVED))
        dossier["related"].extend({"id": f"realms:{r}", "name": realm_names[r], "kind": "realms",
                                   "relation": Text("{share}% of its land", share=_fmt(s))} for s, r in holders[:8])
    painted_word = _painted_biome_word(world.dir, index)
    if painted_word is not None:
        facts.append(_fact(Text("Biome source"), painted_word, AUTHORED))
    dossier["sections"].append(_section("biome", Text("The biome"), facts))
    senses = _biome_senses(str(senses_name), world.no_summer, world.still_sun)
    if senses:
        dossier["senses"] = {k: [v] for k, v in senses.items()}
        if BIOME_LIVING.get(senses_name):
            dossier["senses"]["living"] = [Text(BIOME_LIVING[senses_name])]
    return _finish(world, dossier)


def _world_dossier(world: _World) -> Dict[str, Any]:
    summary = world.summary
    planet = summary.get("planet") or {}
    classification = summary.get("classification") or {}
    flat = summary.get("flat_world") if world.sheet is not None else None
    # A disc's page is its disc's, read as World facts reads it: never the
    # radius, the land or the depths of the hidden globe it is drawn from.
    from .disc_worlds import disc_of
    disc = disc_of(world.dir)
    if disc is not None:
        from .world_facts import world_facts
        try:
            own = world_facts(world.dir)["planet"]
        except (OSError, ValueError, KeyError):
            own = {}
        planet = {**planet, "land_fraction": (_num(own.get("land_share")) or 0.0) / 100.0,
                  "land_area_km2": own.get("land_km2"), "highest_point_m": own.get("highest_m"),
                  "deepest_point_m": own.get("deepest_m")}
    dossier = _base("world", "world", world.world_name,
                    Text("the world") if disc is not None else str(classification.get("name") or "")
                    or (Text("the world") if flat else Text("the planet")))
    dossier["edit"] = {"lore_new": "world"}
    heights = _fact(Text("Highest and deepest"), Text("{high} above the sea, {deep} below", high=_m(planet.get("highest_point_m")),
                                                      deep=_m(abs(_num(planet.get("deepest_point_m")) or 0))), MEASURED)
    facts = [
        _fact(Text("Kind of world"), Text("Doughnut planet") if flat.get("torus") else Text("Ringworld")
              if flat.get("ringworld") else Text("Flat world"), DERIVED),
        _fact(Text("Size"), Text("{width} × {height}", width=_km(world.sheet[0]),
                                 height=_km(world.sheet[1])), MEASURED),
        _fact(Text("Land"), Text("{share} of the surface, {area}", share=_pct(planet.get("land_fraction")),
                                 area=_km2(planet.get("land_area_km2"))), MEASURED),
        heights,
    ] if flat else [
        _fact(Text("Kind of world"), Text("Disc world"), DERIVED),
        _fact(Text("Size"), Text("{size} across", size=_km(disc["diameter_km"])), MEASURED),
        *([_fact(Text("Land"), Text("{share} of the surface, {area}", share=_pct(planet["land_fraction"]),
                                    area=_km2(planet["land_area_km2"])), MEASURED), heights] if own else []),
        _fact(Text("Gravity"), f"{_fmt(planet.get('gravity_ms2'), 1)} m/s²", MEASURED),
    ] if disc is not None else [
        _fact(Text("Kind of world"), f"{classification.get('name')} — {classification.get('summary')}".strip(" —"), DERIVED),
        _fact(Text("Size"), Text("radius {radius}, {around} around", radius=_km(planet.get("radius_km")),
                                 around=_km(planet.get("circumference_km"))), MEASURED),
        _fact(Text("Land"), Text("{share} of the surface, {area}; {north} of it north of the equator",
                                 share=_pct(planet.get("land_fraction")), area=_km2(planet.get("land_area_km2")),
                                 north=_pct(planet.get("northern_land_fraction"))), MEASURED),
        heights,
        _fact(Text("Ice"), Text("{share} of the surface", share=_pct(planet.get("realized_ice_fraction"))), MEASURED),
        _fact(Text("Gravity"), f"{_fmt(planet.get('gravity_ms2'), 1)} m/s²", MEASURED),
        _fact(Text("Tilt"), _tilt_words(planet, bool(world.calendar.get("seasonless"))), DERIVED),
    ]
    dossier["sections"].append(_section("planet", Text("The world") if flat or disc is not None else Text("The planet"), facts))
    from .ring_system import system_for_ring_dir
    ring_parent = system_for_ring_dir(world.dir)
    if ring_parent is not None:
        sys_root, sys_doc, _ring_row = ring_parent
        dossier["sections"].insert(0, _ring_system_dossier_section(sys_root, sys_doc))
    from .region_worlds import window_test
    on_disc = window_test(world.dir) if disc is not None else None
    for fid, point in world.extremes.items():
        if point and (on_disc is None or on_disc(point.get("lat"), point.get("lon"))):
            label, subtitle, _aliases = _extreme_words(fid, point)
            dossier["related"].append({"id": f"extremes:{fid}", "name": label,
                                       "kind": "extremes", "relation": subtitle})
    # No one noon stands for a disc: its sun is lower ring by ring.
    dossier["sections"].append(_sky(world, None if disc is not None else 0.0, None))
    from .analysis import CONTINENT_MIN_AREA_KM2, published_features
    published = published_features(summary)
    counts = [
        _fact(Text("Continents"), str(len([r for r in (summary.get('landmasses') or []) if (_num(r.get('area_km2')) or 0) >= CONTINENT_MIN_AREA_KM2])), DERIVED),
        # A world whose realms are left to the author has none yet; the note
        # says where they come from rather than leave a bare "0".
        _fact(Text("Realms"), str(len(world.names.get("realms") or {})), DERIVED,
              "" if world.names.get("realms") else _said(NO_REALMS_YET)),
        _fact(Text("Settlements"), Text("{count} recorded, {ports} ports", count=len(world.settlements),
                                        ports=sum(1 for r in world.settlements if r['data'].get('port'))), DERIVED),
        _fact(Text("Named rivers"), str(len(published["rivers"] & set(world.names.get("rivers") or {}))), DERIVED),
        _fact(Text("Named ranges"), str(len(published["ranges"] & set(world.names.get("ranges") or {}))), DERIVED),
        _fact(Text("Natural regions"), str(len(world.regions)), DERIVED),
        _fact(Text("Tongues"), ", ".join(_tongue_name(world.names, k) for k in (world.names.get("tongues") or {})), DERIVED),
    ]
    dossier["sections"].append(_section("counts", Text("What is in it"), counts))
    biomes = [Text("{biome} {area}", biome=_word(row.get("biome")), area=_km2(row.get("area_km2")))
              for row in (summary.get("biome_areas") or [])
              if isinstance(row, Mapping) and row.get("biome") not in ("Open ocean", "Shelf sea")][:8]
    if biomes:
        dossier["sections"].append(_section("cover", Text("Land cover"), items=biomes, status=MEASURED))
    intent = summary.get("generation_intent") or {}
    if intent.get("magic_source"):
        dossier["sections"].append(_section("magic", Text("Magic"), [
            _fact(Text("Source"), str(intent.get("magic_source")), AUTHORED),
            _fact(Text("Cost"), str(intent.get("magic_cost")), AUTHORED),
        ]))
    hooks = [{"kind": "hook", "title": h.get("title"), "text": _clean_markdown_links(h.get("synopsis")), "status": SUGGESTION}
             for h in (world.lore.get("story_hooks") or []) if isinstance(h, Mapping)]
    questions = len(world.lore.get("author_questions") or [])
    if questions:
        hooks.append({"kind": "question", "title": Text("{count} open author questions", count=questions),
                      "text": Text("Each realm page lists the ones that touch it."), "status": SUGGESTION})
    dossier["sections"].append(_section("story", Text("Story material"), items=hooks[:MAX_LIST]))
    for stem in ("Overview", "Timeline", "Story_Hooks", "Author_Questions", "Trade_and_Economy", "Tongues", "Geography"):
        page = world.page_for("root", stem)
        if page:
            dossier["pages"].append(page)
    return _finish(world, dossier)


#: Search words for the two extremes, beyond their titles.
EXTREME_ALIASES = {
    "highest": ("highest peak", "tallest peak", "tallest mountain", "summit",
                "roof of the world", "top of the world"),
    "deepest": ("deepest trench", "deepest depth", "lowest point", "ocean floor",
                "abyss", "bottom of the sea"),
}


def _extreme_words(fid: str, point: Mapping[str, Any]) -> Tuple[str, str, Tuple[str, ...]]:
    if fid == "highest":
        return (Text("Highest point"), Text("{height} above the sea", height=_m(point.get("elevation_m"))),
                EXTREME_ALIASES["highest"])
    return (Text("Deepest point"), Text("{depth} below the sea", depth=_m(abs(_num(point.get("elevation_m")) or 0))),
            EXTREME_ALIASES["deepest"])


def _peak_range(world: _World, point: Mapping[str, Any]) -> Optional[Tuple[str, str]]:
    """The named range whose summit this is: the one whose recorded summit
    is this height, nearest first; failing that, the nearest range that
    reaches this far."""
    lat, lon, height = point.get("lat"), point.get("lon"), _num(point.get("elevation_m"))
    names = world.names.get("ranges") or {}
    candidates = []
    for index, row in enumerate(world.summary.get("mountain_ranges") or [], 1):
        name = names.get(f"M{index}")
        if not name or not isinstance(row, Mapping):
            continue
        rlat, rlon = _parse_coord(row.get("centroid"))
        if rlat is None:
            continue
        distance = world.km(lat, lon, rlat, rlon)
        summit = _num(row.get("max_elev_m"))
        same = summit is not None and height is not None and abs(summit - height) <= 1.0
        reach = max(400.0, (_num(row.get("length_km")) or 0.0) * 0.5)
        if same or distance <= reach:
            candidates.append((0 if same else 1, distance, f"M{index}", str(name)))
    if not candidates:
        return None
    _rank, _distance, fid, name = min(candidates)
    return fid, name


def _nearest_water(world: _World, point: Mapping[str, Any]) -> Optional[Tuple[str, str, float]]:
    """The nearest named ocean, sea or bay to a point at sea."""
    h, w = _grid_shape(world)
    best = None
    for kind, listing, prefix in (("oceans", "ocean_sites", "O"), ("waters", "water_sites", "W")):
        for index, site in enumerate(world.names.get(listing) or [], 1):
            if not isinstance(site, Mapping) or not site.get("name"):
                continue
            slat, slon = _num(site.get("lat")), _num(site.get("lon"))
            if slat is None or slon is None:
                slat, slon = _rowcol_latlon(site.get("row"), site.get("col"), h, w)
            if slat is None:
                continue
            distance = world.km(point["lat"], point["lon"], slat, slon)
            if best is None or distance < best[2]:
                best = (f"{kind}:{prefix}{index}", str(site["name"]), distance)
    return best


def _extreme_dossier(world: _World, fid: str) -> Dict[str, Any]:
    point = world.extremes.get(fid) if fid in ("highest", "deepest") else None
    if not point:
        raise KeyError(f"No {fid!r} point in this world")
    name, subtitle, _aliases = _extreme_words(fid, point)
    lat, lon = point["lat"], point["lon"]
    dossier = _base("extremes", fid, name, subtitle, lat, lon)
    height = _num(point.get("elevation_m")) or 0.0
    depth = _m(abs(height))
    facts = [
        _fact(Text("Height") if fid == "highest" else Text("Depth"),
              Text("{height} above the sea", height=depth) if height >= 0
              else Text("{depth} below the sea", depth=depth)),
        _fact(Text("Where"), world.where(lat, lon)),
    ]
    if fid == "highest":
        found = _peak_range(world, point)
        if found:
            facts.append(_fact(Text("In"), found[1], DERIVED, Text("the named range this summit belongs to")))
            dossier["related"].append({"id": f"ranges:{found[0]}", "name": found[1],
                                       "kind": "ranges", "relation": Text("its range")})
    else:
        waters = world.named_waters
        within = waters.near(lat, lon, 0) if waters is not None else None
        if within:
            facts.append(_fact(Text("In"), within[1], DERIVED, Text("the named water this point lies in")))
            dossier["related"].append({"id": within[0], "name": within[1], "kind": within[0].split(":", 1)[0],
                                       "relation": Text("the water it lies in")})
        found = None if within else _nearest_water(world, point)
        if found:
            facts.append(_fact(Text("Nearest named water"), Text("{water}, {distance} away", water=found[1],
                                                                  distance=_km(found[2])), DERIVED))
            kind = found[0].split(":", 1)[0]
            dossier["related"].append({"id": found[0], "name": found[1], "kind": kind,
                                       "relation": Text("nearest named water")})
    tied = int(point.get("tied_cells") or 1)
    if tied > 1:
        patches = int(point.get("tied_patches") or 1)
        cells = _fmt(tied)
        high = fid == "highest"
        shared = ((Text("{cells} cells at this height in {patches} patches", cells=cells, patches=patches) if high
                   else Text("{cells} cells at this depth in {patches} patches", cells=cells, patches=patches))
                  if patches > 1 else
                  (Text("{cells} cells at this height", cells=cells) if high
                   else Text("{cells} cells at this depth", cells=cells)))
        facts.append(_fact(Text("Shared by"), shared, MEASURED, Text("marked at the heart of the largest patch")))
        dossier["caveats"].append(Text(
            "{cells} cells of the saved map share this height, so there is no single point; the mark sits at the "
            "heart of the largest patch of them. An imported heightmap or a floor on the sea depth makes flat "
            "extremes like this.", cells=cells) if high else Text(
            "{cells} cells of the saved map share this depth, so there is no single point; the mark sits at the "
            "heart of the largest patch of them. An imported heightmap or a floor on the sea depth makes flat "
            "extremes like this.", cells=cells))
    other = "deepest" if fid == "highest" else "highest"
    if world.extremes.get(other):
        other_name, _sub, _ = _extreme_words(other, world.extremes[other])
        dossier["related"].append({"id": f"extremes:{other}", "name": other_name,
                                   "kind": "extremes", "relation": Text("the other extreme")})
    section = _section("extreme", Text("The point"), facts)
    dossier["sections"].append(section)
    cell = _landmark_common(world, dossier, lat, lon, name=name)
    boundary = ((cell or {}).get("surface") or {}).get("boundary") or {}
    if boundary.get("code") and boundary.get("name") and section:
        section["facts"].insert(2, _fact(Text("Setting"), boundary["name"] if isinstance(boundary["name"], str)
                                         else str(boundary["name"]), DERIVED,
                                         Text("the plate boundary under this cell")))
    return _finish(world, dossier)


def _arms_fact(row):
    fact = _fact(Text("Arms"), row["blazon"], AUTHORED if row.get("authored") else DERIVED)
    if row.get("blazons"):
        fact["blazons"] = row["blazons"]
    return fact


def _arms_part(world: _World, dossier: Dict[str, Any], folder: str,
               row: Optional[Mapping[str, Any]], facts: Optional[list]) -> None:
    """A house's or a town's arms on its dossier: the blazon among its facts,
    and, once they are drawn in the arms folder, the drawing first among its
    figures, so it stands beside the name."""
    if not row:
        return
    if facts is not None and row.get("blazon"):
        facts.insert(0, _arms_fact(row))
    try:
        from .heraldry import drawn_arms
        drawn = drawn_arms(world.dir, folder, row)
    except Exception:  # noqa: BLE001 - a drawing that cannot be read must not cost the dossier
        return
    if drawn["svg"]:
        figure = {"path": drawn["svg"], "label": Text("Arms of {name}", name=row["name"]), "kind": "arms"}
        if drawn["png"]:
            figure["insert_path"] = drawn["png"]
        dossier.setdefault("figures", []).insert(0, figure)


def _with_house_arms(world: _World, family: Dict[str, Any]) -> Dict[str, Any]:
    """Each person in a family tree with their house's arms beside the name,
    once those arms are drawn in the arms folder (``arms``: the drawing's
    path, ``arms_house``: whose they are). Reads only, as the dossier does."""
    try:
        from .heraldry import drawn_arms
    except Exception:  # noqa: BLE001 - arms that cannot be drawn must not cost the tree
        return family
    drawn: Dict[str, Optional[str]] = {}
    for node in family.get("nodes") or []:
        house = str(node.get("house") or "").strip()
        row = world.house_arms.get(house.casefold()) if house else None
        if not row:
            continue
        if house.casefold() not in drawn:
            try:
                drawn[house.casefold()] = drawn_arms(world.dir, "houses", row)["svg"]
            except Exception:  # noqa: BLE001 - a drawing that cannot be read is left off
                drawn[house.casefold()] = None
        if drawn[house.casefold()]:
            node["arms"] = drawn[house.casefold()]
            node["arms_house"] = row["name"]
    return family


def _culture_tongue(world: _World, value: Any) -> str:
    """The tongue a culture a character page names speaks, "" when the
    world holds no such culture or it speaks none. The culture is matched
    by its id, name or demonym; its tongue is its realms' (the realms whose
    culture it is), else its hearth's realm's, else its naming language
    read as a tongue's label."""
    wanted = str(value or "").strip().casefold()
    if not wanted:
        return ""
    culture = next((row for row in world.lore_cultures
                    if wanted in {str(row.get(key) or "").strip().casefold() for key in ("id", "name", "demonym")}), None)
    if not culture:
        return ""
    languages = world.names.get("languages") or {}
    for realm_fid, lore in world.lore_realm_by_fid.items():
        if str(lore.get("culture_id")) == str(culture.get("id")) and languages.get(realm_fid):
            return str(languages[realm_fid])
    hearth = world.settlements_by_name.get(str(culture.get("primary_hearth") or "").casefold())
    if hearth and languages.get(world.settlement_realms.get(hearth["id"])):
        return str(languages[world.settlement_realms[hearth["id"]]])
    spoken = str(culture.get("naming_language") or "").strip().casefold()
    for key in world.names.get("tongues") or {}:
        if spoken and spoken in {str(key).casefold(), _tongue_name(world.names, key).casefold()}:
            return str(key)
    return ""


def _world_faith(world: _World, value: Any) -> Optional[dict]:
    """The world's faith a character page names, by its id or name; None
    for a faith in the author's own words."""
    wanted = str(value or "").strip().casefold().removeprefix("religions:")
    if not wanted:
        return None
    return next((row for row in _faiths(world)
                 if wanted in {str(row.get(key) or "").strip().casefold() for key in ("id", "name")}), None)


def _faith_tongue(world: _World, value: Any) -> str:
    """The tongue the realms keeping a faith a character page names speak,
    the first of them that speaks one; "" when the world holds no such
    faith or none of its realms speaks a tongue."""
    faith = _world_faith(world, value)
    languages = world.names.get("languages") or {}
    for realm_fid in _faith_realm_fids(world, faith) if faith else ():
        if languages.get(realm_fid):
            return str(languages[realm_fid])
    return ""


def _character_dossier(world: _World, fid: str) -> Dict[str, Any]:
    from .manuscript.characters import list_characters
    pages = list_characters(world.dir)
    person = next((row for row in pages if row["id"] == fid), None)
    if person is None:
        raise KeyError(f"No character {fid!r} in this world")
    fields = person.get("fields") or {}
    subtitle = " · ".join(bit for bit in (fields.get("role"), fields.get("home")) if bit)
    home_entry = None
    if fields.get("home"):
        index = build_gazetteer_index(world.dir)
        wanted = str(fields["home"]).strip()
        home_entry = next((row for row in index["entries"] if row["id"] == wanted
                           or row["name"].casefold() == wanted.casefold()), None)
    dossier = _base("characters", fid, person["name"], subtitle,
                    home_entry["lat"] if home_entry else None, home_entry["lon"] if home_entry else None)
    facts = []
    if person.get("aliases"):
        facts.append(_fact(Text("Also called"), ", ".join(person["aliases"]), "authored"))
    for key, label in (("pronouns", Text("Pronouns")), ("role", Text("Role")), ("born", Text("Born")),
                       ("died", Text("Died")), ("realm", Text("Realm")), ("culture", Text("Culture")),
                       ("tongue", Text("Tongue"))):
        if fields.get(key):
            facts.append(_fact(label, fields[key], "authored"))
    # A faith of the world's own is shown by its name and opens its dossier;
    # one in the author's words is shown as written.
    faith = _world_faith(world, fields.get("faith")) if fields.get("faith") else None
    if fields.get("faith"):
        facts.append(_fact(Text("Faith"), str(faith["name"]) if faith else fields["faith"], "authored"))
    related_faith = ({"id": f"religions:{faith['id']}", "name": str(faith["name"]), "kind": "religions",
                      "relation": Text("faith")} if faith else None)
    if home_entry:
        facts.append(_fact(Text("Home"), home_entry["name"], "authored"))
        dossier["related"] = [{"id": home_entry["id"], "name": home_entry["name"], "kind": home_entry["kind"],
                               "kind_label": _said(home_entry.get("kind_label"))}]
    elif fields.get("home"):
        facts.append(_fact(Text("Home"), fields["home"], "authored"))
    # A birthplace names a place like home does, and opens its dossier when
    # the world has a place by that name.
    if fields.get("birthplace"):
        wanted = str(fields["birthplace"]).strip()
        birth_entry = next((row for row in build_gazetteer_index(world.dir)["entries"]
                            if row["id"] == wanted or row["name"].casefold() == wanted.casefold()), None)
        facts.append(_fact(Text("Birthplace"), birth_entry["name"] if birth_entry else wanted, "authored"))
        if birth_entry and (not home_entry or birth_entry["id"] != home_entry["id"]):
            dossier.setdefault("related", []).append({
                "id": birth_entry["id"], "name": birth_entry["name"], "kind": birth_entry["kind"],
                "kind_label": _said(birth_entry.get("kind_label")), "relation": Text("birthplace")})
    if related_faith:
        dossier.setdefault("related", []).append(related_faith)
    dossier["sections"].append(_section("person", Text("The person"), facts))
    # The family the character pages write down (world/family.py).
    from .family import details, label as family_label, world_graph, relatives, tree
    kin = world_graph(world.dir, pages)
    related = relatives(kin, fid)
    people = kin["people"]
    name = lambda key: (str(people[key]["name"]) if people[key]["page"]  # noqa: E731
                        else Text("{name} (no page yet)", name=str(people[key]["name"])))
    house = people[fid].get("house") or ""
    def relation_label(field, key, default):
        link = details(kin, fid, field, key)
        return family_label(link["status"]) if link.get("status") else default

    def relative_name(field, key):
        parts = [name(key)]
        link = details(kin, fid, field, key)
        if link.get("status") and field != "siblings":
            parts.append(family_label(link["status"]))
        if link.get("secret"):
            parts.append(Text("Secret"))
        return Joined(parts, " · ")

    partners = Text("Partners") if any(details(kin, fid, "spouses", k).get("status")
                                        for k in related["spouses"]) else Text("Married to")
    family = [_fact(label, Joined([relative_name(field, k) for k in related[field]], ", "), "authored")
              for field, label in (("parents", Text("Parents")), ("spouses", partners),
                                   ("children", Text("Children")), ("siblings", Text("Brothers and sisters")))]
    if house:
        family.insert(0, _fact(Text("House"), Text("{house} (by birth)", house=house)
                               if people[fid].get("house_inherited") else house,
                               "authored", Text("{count} other members", count=len(related["house"]))
                               if related["house"] else ""))
    section = _section("family", Text("Family"), family)
    if house:
        _arms_part(world, dossier, "houses", world.house_arms.get(str(house).casefold()),
                   section["facts"] if section else None)
    if section:
        dossier["sections"].append(section)
        dossier["family_tree"] = _with_house_arms(world, tree(kin, fid))
        seen = {row.get("id") for row in dossier.get("related") or []}
        for field, relation in (("parents", Text("parent")), ("spouses", Text("spouse")), ("children", Text("child")),
                                ("siblings", Text("sibling"))):
            for key in related[field]:
                if people[key]["page"] and f"characters:{key}" not in seen:
                    dossier.setdefault("related", []).append({"id": f"characters:{key}", "name": people[key]["name"],
                                                              "kind": "characters", "relation": relation_label(field, key, relation)})
    dossier["pages"] = [{"path": person["path"], "title": person["name"]}]
    # The tongue and realm the character's page names, as written, so Write's
    # Suggest a name draws names their people would give.
    dossier["naming"] = {key: str(fields.get(key) or "") for key in ("tongue", "realm", "culture", "faith")}
    # A culture is rarely a tongue's label or a realm's name: the world's
    # culture records say which tongue it speaks, and failing a culture, the
    # realms keeping the character's faith speak theirs.
    dossier["naming"]["culture_tongue"] = (_culture_tongue(world, fields.get("culture"))
                                           or _faith_tongue(world, fields.get("faith")))
    # And the form their pronouns ask for (world/given_forms.py), "" for any.
    from .given_forms import form_from_pronouns
    dossier["naming"]["gender"] = form_from_pronouns(fields.get("pronouns"))
    return _finish(world, dossier)


@contextmanager
def bulk_world(world_dir: str) -> Iterator["_World"]:
    """One reading of a world for many dossiers (a player vault, an export).

    Pass what this yields as ``world`` to :func:`build_gazetteer_entry`. The
    archive is pinned and checked once and each field and report is read
    once, instead of once per dossier (world/cell_scope.py).
    """
    from .cell_scope import cell_scope
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        # A world without an archive has no cells to pin; its dossiers read
        # what it has, as one dossier on its own would.
        yield _World(world_dir)
        return
    with cell_scope(world_dir) as scope:
        yield _World(world_dir, scope)


def _wall_middle(row: Mapping[str, Any]) -> Tuple[Optional[float], Optional[float]]:
    """Where a wall's name is pinned: the middle point of the line drawn."""
    points = row.get("points") or []
    if not points:
        return None, None
    middle = points[len(points) // 2]
    return _num(middle[1]), _num(middle[0])


def _wall_course(row: Mapping[str, Any]) -> str:
    share = _num(row.get("land_share")) or 0.0
    if row.get("crosses_coast"):
        return Text("over land and sea, crossing the coast; {share}% of it stands on land", share=Figure(share * 100, ".0f"))
    return Text("on land all the way") if share >= 1.0 else Text("out over the water all the way")


def _wall_subtitle(row: Mapping[str, Any]) -> Joined:
    bits = [_said(str(row.get("kind_label") or "Wall")), _km(row.get("length_km"))]
    if row.get("crosses_coast"):
        bits.append(Text("over land and sea"))
    elif (_num(row.get("land_share")) or 0.0) < 1.0:
        bits.append(Text("over the sea"))
    return Joined(bits, " · ")


def _waterworks_dossier(world: _World, fid: str) -> Dict[str, Any]:
    """A canal, dam or reservoir built by the author (world/canals.py, world/dams.py)."""
    from .canals import saved_canals
    from .dams import saved_dams

    part, _, key = str(fid).partition(":")
    if part == "canal":
        row = next((r for r in saved_canals(world.dir) if str(r.get("edit_id") or r.get("id")) == key), None)
        if row is None:
            raise KeyError(f"No canal {fid!r} in this world")
        lat, lon = _wall_middle(row)
        sub = f"canal · {_km(row.get('length_km'))}"
        dossier = _base("waterworks", fid, str(row.get("name") or "Canal"), sub, lat, lon)
        facts = [
            _fact(Text("Kind"), Text("Ship canal"), AUTHORED),
            _fact(Text("Length"), _km(row.get("length_km")), DERIVED),
        ]
        if row.get("cut_km"):
            facts.append(_fact(Text("Cut across land"), _km(row.get("cut_km")), DERIVED))
        lanes = row.get("lanes") or []
        facts.append(_fact(Text("Sea lanes routed through it"), str(len(lanes)), DERIVED))
        if row.get("km_saved_most"):
            facts.append(_fact(Text("Greatest distance saved"),
                               f"{_km(row['km_saved_most'])} ({row.get('days_saved_most', 0)} days under sail)", DERIVED))
        if row.get("lanes_new"):
            facts.append(_fact(Text("New sea connections opened"), str(row["lanes_new"]), DERIVED))
        dossier["sections"].append(_section("waterworks", Text("The canal"), facts))
        return _finish(world, dossier)

    if part in ("dam", "reservoir"):
        row = next((r for r in saved_dams(world.dir) if str(r.get("edit_id") or r.get("id")) == key), None)
        if row is None:
            raise KeyError(f"No dam or reservoir {fid!r} in this world")
        lat, lon = _wall_middle(row)
        is_res = part == "reservoir"
        title = str(row.get("reservoir_name") or f"{row.get('name') or 'Dam'} Reservoir") if is_res else str(row.get("name") or "Dam")
        sub = (f"reservoir · {_km2(row.get('area_km2'))}" if is_res
               else (f"dam · crest {_m(row.get('crest_m'))}" if row.get("crest_m") is not None else "dam"))
        dossier = _base("waterworks", fid, title, sub, lat, lon)
        facts = [_fact(Text("Kind"), Text("Reservoir" if is_res else "Dam"), AUTHORED)]
        if row.get("crest_m") is not None:
            facts.append(_fact(Text("Crest elevation"), _m(row["crest_m"]), DERIVED))
        if row.get("bed_m") is not None and not is_res:
            facts.append(_fact(Text("Riverbed elevation"), _m(row["bed_m"]), DERIVED))
        if row.get("area_km2") is not None:
            facts.append(_fact(Text("Reservoir area"), _km2(row["area_km2"]), DERIVED))
        if row.get("volume_km3") is not None:
            facts.append(_fact(Text("Reservoir volume"), f"{row['volume_km3']} km³", DERIVED))
        if row.get("max_depth_m") is not None:
            facts.append(_fact(Text("Maximum depth"), _m(row["max_depth_m"]), DERIVED))
        drowned = list(row.get("submerged") or [])
        facts.append(_fact(Text("Drowned towns"), ", ".join(drowned) if drowned else Text("None"), DERIVED))
        flow = row.get("flow")
        if isinstance(flow, Mapping) and flow.get("before_m3s") and flow.get("after_m3s"):
            low_ch = flow.get("low_change")
            high_ch = flow.get("high_change")
            if low_ch is not None:
                facts.append(_fact(Text("Dry-season flow change"), f"{low_ch * 100:+.0f}%", DERIVED))
            if high_ch is not None:
                facts.append(_fact(Text("High-water peak change"), f"{high_ch * 100:+.0f}%", DERIVED))
            if flow.get("fill_years") is not None:
                facts.append(_fact(Text("Time to fill"), f"{flow['fill_years']} years", DERIVED))
            dossier["waterworks_flow"] = dict(flow)
        if is_res:
            dossier["related"].append({
                "id": f"waterworks:dam:{key}", "name": str(row.get("name") or "Dam"),
                "kind": "waterworks", "relation": Text("held back by"),
            })
        elif row.get("status") == "applied" and row.get("area_km2"):
            dossier["related"].append({
                "id": f"waterworks:reservoir:{key}",
                "name": str(row.get("reservoir_name") or f"{row.get('name') or 'Dam'} Reservoir"),
                "kind": "waterworks", "relation": Text("impounds"),
            })
        dossier["sections"].append(_section("waterworks", Text("The reservoir" if is_res else "The dam"), facts))
        return _finish(world, dossier)

    raise KeyError(f"Unknown waterworks entry {fid!r}")


def _wall_dossier(world: _World, fid: str) -> Dict[str, Any]:
    """A wall the author drew: what it is, how long, over what, through whose land."""
    import numpy as np
    from .walls import saved_walls
    row = next((row for row in saved_walls(world.dir) if str(row.get("edit_id")) == fid), None)
    if row is None:
        raise KeyError(f"No wall {fid!r} in this world")
    lat, lon = _wall_middle(row)
    dossier = _base("walls", fid, str(row["name"]), _wall_subtitle(row), lat, lon)
    if row.get("name_say") or row.get("name_meaning"):
        dossier["pronunciation"] = {"say": row.get("name_say"), "gloss": row.get("name_meaning"),
                                    "language": row.get("name_language")}
    facts = [
        _fact(Text("Kind"), _said(str(row.get("kind_label") or "Wall")), AUTHORED),
        _fact(Text("Length"), _km(row.get("length_km")), DERIVED,
              note=Text("Along the line you drew, over the planet's curve.")),
        _fact(Text("Runs"), _wall_course(row), DERIVED),
        _fact(Text("Travel"), Text("ships and travellers pass it: a wall does not change routes, sea "
                                   "lanes or journeys in this version"), AUTHORED),
    ]
    if row.get("name_meaning"):
        facts.append(_fact(Text("Its name means"), str(row["name_meaning"]), SUGGESTION))
    realms = []
    try:
        with np.load(os.path.join(world.dir, "world_data.npz"), allow_pickle=False) as saved:
            field = np.asarray(saved["realm"]) if "realm" in saved.files else None
    except (OSError, ValueError):
        field = None
    if field is not None:
        cells = np.asarray(row.get("cells") or [], dtype=int).reshape(-1, 2)
        cells = cells[(cells[:, 0] >= 0) & (cells[:, 0] < field.shape[0])]
        owners = [int(value) for value in field[cells[:, 0], cells[:, 1] % field.shape[1]]]
        realm_names = world.names.get("realms") or {}
        for owner in dict.fromkeys(value for value in owners if value >= 0):
            name = realm_names.get(f"C{owner + 1}")
            if name:
                realms.append(name)
                dossier["related"].append({"id": f"realms:C{owner + 1}", "name": str(name),
                                           "kind": "realms", "relation": Text("it runs through")})
    if realms:
        facts.append(_fact(Text("Through"), ", ".join(str(name) for name in realms), DERIVED))
    dossier["sections"].append(_section("wall", Text("The wall"), facts))
    dossier["caveats"].append(Text("A wall is drawn, not built into the ground: the land and sea "
                                   "under it are as the world made them."))
    return _finish(world, dossier)


# --------------------------------------------------------------------------
# A region world's own places and divisions
# --------------------------------------------------------------------------

#: A region place's class as its entry names it.
REGION_CLASS_LABELS = {"capital": "Capital", "city": "City", "town": "Town", "village": "Village",
                       "hamlet": "Hamlet", "castle": "Castle"}
REGION_ROAD_LABELS = {"main_road": "Main road", "road": "Road", "track": "Track"}


#: A region world's own index rows: always in its region.
REGION_OWN_KINDS = frozenset({"regionplaces", "regiondivisions"})


def _region_home(world_dir: str) -> Optional[Tuple[str, str]]:
    """A region world's own region and level, or None for any other world."""
    from .manifest import load_manifest
    record = (load_manifest(world_dir) or {}).get("region_world")
    if not isinstance(record, Mapping) or not record.get("region"):
        return None
    return str(record["region"]), str(record.get("level") or "standard")


def _region_peoples_file(rid: str, level: str) -> str:
    return f"regions/{rid}/{level}/peoples.json"


def _region_record(world_dir: str) -> Optional[Tuple[str, str, Dict[str, Any]]]:
    """A region world's settled region (``rid, level, record``), or None
    when it is not one or its region is not settled yet. Never settles it:
    the region map's job does."""
    home = _region_home(world_dir)
    if home is None:
        return None
    from . import region_peoples as rp
    try:
        return home[0], home[1], rp.read(world_dir, *home, build_missing=False)
    except (FileNotFoundError, KeyError, ValueError, OSError):
        return None


#: What the ids of a two-sided disc's back start with, as Travel names its
#: places (world/region_travel.py BACK_PREFIX).
BACK_PREFIX = "back:"


def _sided(subtitle: str, prefix: str) -> str:
    """A subtitle, saying so when the place is on the disc's back."""
    return Joined([subtitle, Text("back of the disc")], " · ") if prefix else subtitle


def _back_home(world_dir: str) -> Optional[Tuple[str, str]]:
    """The region and level of a two-sided disc's back, or None."""
    home = _region_home(world_dir)
    if home is None:
        return None
    from .disc_worlds import disc_of, face_region
    disc = disc_of(world_dir)
    back = face_region(disc, "back") if disc else None
    return (str(back), home[1]) if back else None


def _back_record(world_dir: str) -> Optional[Tuple[str, str, Dict[str, Any]]]:
    """A two-sided disc's back as :func:`_region_record` gives the front, or
    None when there is none or it is not settled yet."""
    home = _back_home(world_dir)
    if home is None:
        return None
    from . import region_peoples as rp
    try:
        return home[0], home[1], rp.read(world_dir, *home, build_missing=False)
    except (FileNotFoundError, KeyError, ValueError, OSError):
        return None


def _region_records(world_dir: str) -> List[Tuple[str, Tuple[str, str, Dict[str, Any]]]]:
    """A region world's settled ground: its region, and a two-sided disc's
    back, each with what the ids of its places start with."""
    return [(prefix, found) for prefix, found in (("", _region_record(world_dir)),
                                                  (BACK_PREFIX, _back_record(world_dir))) if found]


def _region_record_of(world_dir: str, fid: str) -> Tuple[str, str, str, str, Dict[str, Any]]:
    """Where a region place or division id is kept: what its ids start with,
    its own id there, the region, its level and record."""
    prefix = BACK_PREFIX if str(fid).startswith(BACK_PREFIX) else ""
    found = _back_record(world_dir) if prefix else _region_record(world_dir)
    if found is None:
        raise KeyError("This world has no settled region")
    return (prefix, str(fid)[len(prefix):], *found)


def _region_place_subtitle(place: Mapping[str, Any], divisions: Mapping[str, str],
                           wild: bool = False) -> str:
    bits = [REGION_CLASS_LABELS.get(place["class"], str(place["class"]).title())]
    if divisions.get(place.get("division")):
        bits.append(divisions[place["division"]])
    elif wild:
        bits.append("wild land")
    if place.get("population"):
        bits.append(f"{_fmt(place['population'])} people")
    return " · ".join(bits)


def _region_entries(world_dir: str) -> List[Dict[str, Any]]:
    """Index rows for a region world's places and divisions."""
    return [row for prefix, (_rid, _level, record) in _region_records(world_dir)
            for row in _record_entries(record, prefix)]


def _record_entries(record: Mapping[str, Any], prefix: str) -> List[Dict[str, Any]]:
    from . import region_peoples as rp
    term = str(record.get("term") or "division")
    names = {d["id"]: d["name"] for d in record["divisions"]}
    out = []
    for division in record["divisions"]:
        seat = rp.place_of(record, division.get("seat"))
        entry = _entry("regiondivisions", prefix + division["id"], division["name"],
                       _sided(f"{term.title()} · {_km2(division.get('area_km2'))} · seat "
                              f"{division.get('seat_name') or '—'}", prefix),
                       (seat or {}).get("lat"), (seat or {}).get("lon"),
                       aliases=[term, str(division.get("seat_name") or "")])
        entry["rank"] = int(division.get("index") or 0)
        entry["kind_label"] = term.title()
        out.append(entry)
    for place in record["places"]:
        entry = _entry("regionplaces", prefix + place["id"], place["name"],
                       _sided(_region_place_subtitle(place, names, bool(record.get("wild"))), prefix),
                       place.get("lat"), place.get("lon"),
                       aliases=[str(place["class"]), *(["harbour"] if place.get("port") else [])])
        entry["rank"] = rp.CLASSES.index(place["class"]) if place["class"] in rp.CLASSES else 9
        entry["kind_label"] = REGION_CLASS_LABELS.get(place["class"], entry["kind_label"])
        out.append(entry)
    return out


def _region_person(person: Any) -> str:
    """A lord or castellan as the region keeps them: a name, or a record
    with a title and a name."""
    if isinstance(person, Mapping):
        return " ".join(str(part) for part in (person.get("title"), person.get("name")) if part)
    return str(person or "")


def _region_naming(dossier: Dict[str, Any], naming: Optional[Mapping[str, Any]]) -> None:
    if naming and (naming.get("say") or naming.get("meaning")):
        dossier["pronunciation"] = {"say": naming.get("say"), "gloss": naming.get("meaning"),
                                    "language": naming.get("language")}


def _region_caveat(record: Mapping[str, Any]) -> str:
    return Text("Measured on the region map at {size} m cells. The places, their people, lords and stories were "
                "settled on the region by CartoVox: suggestions, not canon until you write them.",
                size=_fmt(record["frame"]["cell_km"] * 1000))


def _region_place_dossier(world: _World, fid: str) -> Dict[str, Any]:
    """A region world's town, village, hamlet or castle: its people, ground,
    climate, lord and story, its neighbours and roads (world/region_gazetteer.py)."""
    from .region_gazetteer import FeatureNotFound, dossier as region_dossier
    prefix, own_id, rid, level, record = _region_record_of(world.dir, fid)
    try:
        card = region_dossier(world.dir, rid, own_id, level=level)
    except FeatureNotFound as exc:
        raise KeyError(str(exc)) from exc
    if card.get("type") != "place":
        raise KeyError(f"{fid} is not a place of this region")
    place = card["place"]
    names = {d["id"]: d["name"] for d in record["divisions"]}
    full = next(p for p in record["places"] if p["id"] == place["id"])
    subtitle = _sided(_region_place_subtitle(full, names, bool(record.get("wild"))), prefix)
    dossier = _base("regionplaces", fid, place["name"], subtitle, place.get("lat"), place.get("lon"))
    dossier["region_map"] = f"{rid}:{level}"
    dossier["region_at"] = place.get("at")
    # A disc's climate chart and almanac read its own map at the place
    # (world/disc_worlds.py disc_cell), so a disc place offers them.
    from .disc_worlds import disc_of
    if disc_of(world.dir) is not None:
        dossier["disc_climate"] = True
    dossier["place_class"] = place["class"]
    dossier["kind_label"] = _said(REGION_CLASS_LABELS.get(place["class"], dossier["kind_label"]))
    _region_naming(dossier, card.get("naming"))
    climate = card.get("climate") or {}
    lord = card.get("lord") or {}
    # A place the author built as a city gives its city's people.
    built = _built_people(world, fid)
    facts = [
        _fact(Text("Kind"), _said(REGION_CLASS_LABELS.get(place["class"], place["class"])), MEASURED),
        (_built_people_fact(built, card.get("population")) if built is not None else
         _fact(Text("People"), Text("about {count}", count=_fmt(card.get("population"))), SUGGESTION,
               note=Text("From the ground it farms and the market it holds"))),
        _fact(Text("Height"), _m(card.get("height_m")), MEASURED),
        _fact(Text("Mean temperature"), _c(climate.get("temp_annual_c")), MEASURED),
        _fact(Text("Rain"), _mm(climate.get("precip_mm")), MEASURED),
    ]
    if card.get("lives_by"):
        facts.append(_fact(Text("Lives by"), ", ".join(card["lives_by"]), DERIVED))
    for label, person in ((Text("Lord"), lord), (Text("Castellan"), card.get("castellan"))):
        if _region_person(person):
            facts.append(_fact(label, _region_person(person), SUGGESTION))
    if names.get(full.get("division")):
        facts.append(_fact(Text("Division"), names[full["division"]], DERIVED))
        dossier["related"].append({"id": f"regiondivisions:{prefix}{full['division']}",
                                   "name": names[full["division"]], "kind": "regiondivisions",
                                   "relation": Text("lies in")})
    realm = place.get("realm") or {}
    if realm.get("name"):
        facts.append(_fact(Text("Realm"), str(realm["name"]), DERIVED))
        if realm.get("id"):
            dossier["related"].append({"id": f"realms:{realm['id']}", "name": str(realm["name"]),
                                       "kind": "realms", "relation": Text("held by")})
    elif record.get("wild"):
        # Create's None/wild: no realm, lord or town anywhere in the region.
        facts.append(_fact(Text("Realm"), Text("None: a wild land, with no towns"), DERIVED))
    if place.get("port"):
        facts.append(_fact(Text("Harbour"), Text("a sheltered shore"), DERIVED))
    dossier["sections"].append(_section("place", Text("The place"), facts))
    if card.get("lore"):
        dossier["sections"].append(_section("story", Text("Its story"), paragraphs=[card["lore"]],
                                            status=SUGGESTION))
    if card.get("features"):
        dossier["sections"].append(_section("features", Text("What stands there"),
                                            items=[str(row) for row in card["features"]]))
    roads = [Text("{road} to {place}, {length}", road=_said(REGION_ROAD_LABELS.get(r["rank"], r["rank"])),
                  place=r["toward"], length=_km(r["length_km"]))
             for r in card.get("roads") or []]
    if roads:
        dossier["sections"].append(_section("roads", Text("Roads"), items=roads))
    for row in card.get("nearest_places") or []:
        dossier["neighbours"].append({
            "id": f"regionplaces:{prefix}{row['id']}", "name": row["name"],
            "tier": _said(REGION_CLASS_LABELS.get(row.get("class"), "")),
            "distance_km": row.get("distance_km"), "bearing": row.get("direction") or ""})
    dossier["caveats"].append(_region_caveat(record))
    _city_part(world, dossier, fid, card.get("population"))
    return _finish(world, dossier)


def _region_division_dossier(world: _World, fid: str) -> Dict[str, Any]:
    """A region world's barony, shire or province: its seat, lord, people
    and places (world/region_gazetteer.py)."""
    from .region_gazetteer import FeatureNotFound, dossier as region_dossier
    prefix, own_id, rid, level, record = _region_record_of(world.dir, fid)
    try:
        card = region_dossier(world.dir, rid, own_id, level=level)
    except FeatureNotFound as exc:
        raise KeyError(str(exc)) from exc
    if card.get("kind") != "division":
        raise KeyError(f"{fid} is not a division of this region")
    data = card.get("data") or {}
    term = str(card.get("term") or "division")
    latlon = card.get("latlon") or [None, None]
    dossier = _base("regiondivisions", fid, card["name"],
                    _sided(f"{term.title()} · {_km2(data.get('area_km2'))}", prefix), latlon[0], latlon[1])
    dossier["kind_label"] = term.title()
    dossier["region_map"] = f"{rid}:{level}"
    dossier["region_at"] = card.get("at")
    lord = data.get("lord") or {}
    counts = data.get("places_by_class") or {}
    facts = [
        _fact(Text("Kind"), term.title(), DERIVED),
        _fact(Text("Area"), _km2(data.get("area_km2")), MEASURED),
        _fact(Text("Seat"), data.get("seat") or "—", DERIVED),
        _fact(Text("People"), Text("about {count}", count=_fmt(data.get("population"))), SUGGESTION),
        _fact(Text("Places"), ", ".join(f"{n} {REGION_CLASS_LABELS.get(k, k).lower()}{'' if n == 1 else 's'}"
                                        for k, n in counts.items()) or Text("none"), DERIVED),
    ]
    if _region_person(lord):
        facts.append(_fact(Text("Lord"), _region_person(lord), SUGGESTION))
    realm = data.get("realm") or {}
    if realm.get("name"):
        facts.append(_fact(Text("Realm"), str(realm["name"]), DERIVED))
        if realm.get("id"):
            dossier["related"].append({"id": f"realms:{realm['id']}", "name": str(realm["name"]),
                                       "kind": "realms", "relation": Text("held by")})
    dossier["sections"].append(_section("division", Text("The {term}", term=term), facts))
    for row in card.get("holds") or []:
        dossier["related"].append({"id": f"regionplaces:{prefix}{row['id']}", "name": row["name"],
                                   "kind": "regionplaces",
                                   "relation": _said(REGION_CLASS_LABELS.get(row.get("class"), "").lower())})
    dossier["caveats"].append(_region_caveat(record))
    return _finish(world, dossier)


# ---------------------------------------------------------------------------
# An author's cities (world/city_world.py)
# ---------------------------------------------------------------------------

#: What a city's named feature is, as the dossier says it.
CITY_FEATURE_LABELS = {
    "district": Text("Quarter"), "landmark": Text("Landmark"), "gate": Text("Gate"),
    "bridge": Text("Bridge"), "square": Text("Square"), "quay": Text("Quay"),
    "street": Text("Street"), "wall": Text("Wall"),
}
#: Named city features that become gazetteer entries; streets stay in their city.
CITY_ENTRY_KINDS = ("district", "landmark", "gate", "bridge", "square", "quay")
#: The most entries one city adds to the gazetteer.
CITY_ENTRY_CAP = 400


def _city_home(world: _World, place_id: str) -> Tuple[str, Optional[float], Optional[float]]:
    """The gazetteer id of the settlement a city stands in, and where it is."""
    settlement = world.settlements_by_id.get(place_id)
    if settlement:
        return f"cities:{place_id}", settlement["lat"], settlement["lon"]
    return f"regionplaces:{place_id}", None, None


def _city_entries(world: _World, homes) -> List[Dict[str, Any]]:
    from .city_world import cities_index, place_city
    out: List[Dict[str, Any]] = []
    try:
        cities = cities_index(world.dir)
    except (OSError, ValueError):
        return out
    for row in cities:
        try:
            city = place_city(world.dir, row["place_id"])
        except (OSError, ValueError):
            continue
        if not city:
            continue
        # Find places and the Gazetteer both search this settlement row.
        # A person belongs at the city, without a second world coordinate.
        home = homes.get("cities:" + row["place_id"])
        if home and city.get("kept_people"):
            home["search"] += " " + " ".join(city["kept_people"]).casefold()
        _home, lat, lon = _city_home(world, row["place_id"])
        if lat is None and row.get("lonlat"):
            lon, lat = row["lonlat"][0], row["lonlat"][1]
        named = [item for item in city["named"] if item["kind"] in CITY_ENTRY_KINDS][:CITY_ENTRY_CAP]
        for item in named:
            label = CITY_FEATURE_LABELS.get(item["kind"], CITY_FEATURE_LABELS["landmark"])
            entry = _entry("cityplaces", f"{row['place_id']}~{item['id']}", item["name"],
                           Text("{kind} in {city}", kind=label, city=city["name"]), lat, lon,
                           aliases=[city["name"]])
            entry["kind_label"] = label
            out.append(entry)
    return out


def _built_people(world: _World, place_id: str) -> Optional[int]:
    """The people the author's city of a place holds, or None for a place with no
    planned city (world/city_world.py map_marks, read once per state of the cities)."""
    from .city_world import map_marks
    try:
        mark = map_marks(world.dir).get(str(place_id))
    except (OSError, ValueError):
        return None
    return int(mark["people"]) if mark else None


def _built_people_fact(people: int, reckoned: Any) -> Dict[str, Any]:
    """A built town's People: its city's figure, with what the world reckoned beside it."""
    note = (Text("as built in the city builder; the world reckoned about {count} from its farmland and trade",
                 count=_fmt(reckoned)) if _num(reckoned) else Text("as built in the city builder"))
    return _fact(Text("People"), _fmt(people), AUTHORED, note)


def _city_part(world: _World, dossier: Dict[str, Any], place_id: str, population: Any) -> None:
    """A settlement's city, when the author has one: its figures, quarters and named places."""
    from .city_world import place_city, settlement_area_targets
    area = settlement_area_targets(world.dir).get(place_id)
    if area is not None:
        dossier["target_area_km2"] = area
        if _num(population):
            dossier["area_population"] = population
    try:
        city = place_city(world.dir, place_id)
    except (OSError, ValueError):
        return
    if not city:
        return
    figures = city["stats"]
    dossier["city"] = city
    walls = figures["walls"]
    facts = [
        _fact(Text("People"), Text("{placed} of {target} planned", placed=_fmt(figures["population"]["placed"]),
                                   target=_fmt(figures["population"]["target"])), AUTHORED),
        _fact(Text("Quarters"), _fmt(len(figures["districts"])), AUTHORED),
        _fact(Text("Built area"), _km2(figures["area_km2"]) if figures["area_km2"] else "—", AUTHORED),
        _fact(Text("Walls"), (Text("{count} circuits, {length}", count=walls["circuits"],
                                   length=_km(walls["length_km"]))
                              if walls["circuits"] else Text("none")), AUTHORED),
        _fact(Text("Gates"), _fmt(figures["gates"]), AUTHORED),
        _fact(Text("Bridges"), _fmt(figures["bridges"]), AUTHORED),
        _fact(Text("Buildings"), _fmt(figures["buildings"]), AUTHORED),
    ]
    if "target_area_km2" in figures:
        facts[2] = _fact(Text("Area"), Text("Aimed {target}, built {built}",
            target=Joined([Figure(figures["target_area_km2"], ",.3g"), "km²"]),
            built=Joined([Figure(figures["area_km2"], ",.3g"), "km²"])), AUTHORED)
        density = figures["density_per_km2"]
        if density is not None:
            facts.append(_fact(Text("Density"), Text("{count} people/{unit}",
                               count=Figure(density, ",.0f"), unit="km²"), DERIVED,
                               Text("Unusual population density.") if density < 50 or density > 60000 else None))
    if figures["harbours"]:
        facts.insert(-1, _fact(Text("Harbours"), _fmt(figures["harbours"]), AUTHORED))
    items = []
    for district in figures["districts"]:
        people = (Text("about {count} people", count=_fmt(district["people"])) if district["people_estimated"]
                  else Text("{count} people", count=_fmt(district["people"])))
        name = district.get("name") or district["id"]
        if district.get("area_km2"):
            items.append(Text("{name}: {people}, {area}", name=name, people=people,
                              area=_km2(district["area_km2"])))
        else:
            items.append(Text("{name}: {people}", name=name, people=people))
    section = _section("city", Text("The city"), facts, items=items if len(items) > 1 else ())
    if section:
        dossier["sections"].append(section)
    grew = _city_growth_items(city.get("growth") or [], world)
    if grew:
        growth = _section("city-growth", Text("How the city grew"), (), items=grew)
        if growth:
            dossier["sections"].append(growth)
    for item in city["named"]:
        if item["kind"] in CITY_ENTRY_KINDS:
            dossier["related"].append({"id": f"cityplaces:{place_id}~{item['id']}", "name": item["name"],
                                       "kind": "cityplaces",
                                       "relation": CITY_FEATURE_LABELS.get(item["kind"],
                                                                           CITY_FEATURE_LABELS["landmark"])})
    if city["ground"]["stale"]:
        dossier["caveats"].append(Text("The map changed after this city read its ground. Choose Refresh ground "
                                       "from the map to read it again."))


#: How a city began, by the nucleus its growth chose (web/cartovox-city-growth-sim.js).
_CITY_BEGAN = {
    "harbour": "It began as a hamlet on the shore where boats put in.",
    "ford": "It began as a hamlet where its road crossed the river.",
    "castle": "It began as a hamlet under a castle on the high ground.",
    "temple": "It began as a hamlet round a holy place.",
    "crossroads": "It began as a hamlet where its roads met.",
}


def _city_growth_items(entries: Sequence[Mapping[str, Any]], world: Optional[_World] = None) -> List[Any]:
    """A city's growth (city_world.growth_lore) as the dossier says it: each entry what
    the growth did, its year where the history dates it, its quarter by the city's name."""
    items: List[Any] = []
    for row in entries:
        kind, quarter = row.get("kind"), row.get("quarter")
        if kind == "began":
            what: Any = Text(_CITY_BEGAN.get(str(row.get("nucleus")), _CITY_BEGAN["crossroads"]))
            if row.get("planned"):
                what = Joined([what, Text("It was laid out as a grid on its main road.")])
        elif kind == "stage":
            stage = Text(str(row.get("name") or "")) if row.get("name") else str(row.get("stage"))
            what = (Text("{stage}: built mostly in {quarter}.", stage=stage, quarter=quarter) if quarter
                    else Text("{stage}.", stage=stage))
        elif kind == "walls":
            what = Text("Its first walls stood.")
        elif kind == "burnt":
            title = row.get("title") or ""
            what = (Text("{event}: {quarter} burnt, and was rebuilt.", event=title, quarter=quarter) if quarter
                    else Text("{event}: a quarter burnt, and was rebuilt.", event=title))
        else:
            continue
        year = row.get("year")
        shown = world.year(year) if world is not None else str(year)
        items.append(Text("{year}: {what}", year=shown, what=what) if year is not None else what)
    return items


def _city_feature_dossier(world: _World, fid: str) -> Dict[str, Any]:
    """A quarter, landmark, gate or bridge of an author's city."""
    from .city_world import place_city
    place_id, _sep, feature_id = fid.partition("~")
    city = place_city(world.dir, place_id) if place_id and feature_id else None
    item = next((row for row in (city or {}).get("named") or [] if row["id"] == feature_id), None)
    if not city or not item:
        raise KeyError(f"No named place {fid!r} in this world's cities")
    home, lat, lon = _city_home(world, place_id)
    label = CITY_FEATURE_LABELS.get(item["kind"], CITY_FEATURE_LABELS["landmark"])
    dossier = _base("cityplaces", fid, item["name"], Text("{kind} in {city}", kind=label, city=city["name"]),
                    lat, lon)
    dossier["kind_label"] = label
    facts = [_fact(Text("Kind"), label, AUTHORED), _fact(Text("City"), city["name"], AUTHORED)]
    district = next((row for row in city["stats"]["districts"] if row["id"] == feature_id), None)
    if district:
        facts.append(_fact(Text("People"), (Text("about {count}", count=_fmt(district["people"]))
                                            if district["people_estimated"] else _fmt(district["people"])),
                           AUTHORED))
        facts.append(_fact(Text("Buildings"), _fmt(district["buildings"]), AUTHORED))
        if district.get("area_km2"):
            facts.append(_fact(Text("Area"), _km2(district["area_km2"]), AUTHORED))
    dossier["sections"].append(_section("place", Text("The place"), facts))
    dossier["related"].append({"id": home, "name": city["name"], "kind": home.split(":", 1)[0],
                               "relation": Text("stands in")})
    dossier["city_feature"] = {"place_id": place_id, "feature_id": feature_id}
    return _finish(world, dossier)


# ---------------------------------------------------------------------------
# The night sky and its constellations (world/sky_lore.py)
# ---------------------------------------------------------------------------

#: The night sky's own page among the constellations.
SKY_OVERVIEW = "overview"
NIGHT_SKY_LABEL = "Night sky"


def _culture_fid(culture_id: str) -> str:
    """The lore's culture id for a summary's ``C3``."""
    return f"culture_{str(culture_id)[1:]}"


def _sky_entries(world: _World) -> List[Dict[str, Any]]:
    from .sky_lore import SEASON_WORDS, constellations
    try:
        figures = constellations(world.dir)
    except Exception:  # noqa: BLE001 - a sky that cannot be read must not hide the world
        return []
    if not figures:
        return []
    out = []
    overview = _entry("sky", SKY_OVERVIEW, Text(NIGHT_SKY_LABEL),
                      Text("{count} constellations, the brightest stars and their stories", count=len(figures)),
                      aliases=["stars", "constellations", "star chart"])
    overview["name"] = NIGHT_SKY_LABEL
    overview["kind_label"] = NIGHT_SKY_LABEL
    overview["i18n"] = {"subtitle": overview["subtitle"].message(), "name": Text(NIGHT_SKY_LABEL).message()}
    overview["subtitle"] = str(overview["subtitle"])
    out.append(overview)
    for row in figures:
        season = row.get("season")
        subtitle = (Text("Constellation; rides highest in {season}", season=SEASON_WORDS[season]) if season
                    else Text("Constellation"))
        entry = _entry("sky", str(row["id"]), row["name"], str(subtitle),
                       aliases=[item["name"] for item in row["names"]])
        entry["i18n"] = {"subtitle": subtitle.message()}
        out.append(entry)
    return out


def _sky_overview_dossier(world: _World) -> Dict[str, Any]:
    from .sky_lore import SEASON_WORDS, excerpt, overview
    sky = overview(world.dir)
    dossier = _base("sky", SKY_OVERVIEW, Text(NIGHT_SKY_LABEL), Text("the constellations and the brightest stars"))
    dossier["kind_label"] = _said(NIGHT_SKY_LABEL)
    dossier["figures"].append({"kind": "star chart", "path": "star-chart:both",
                               "label": Text("Star chart of {world}", world=world.world_name)})
    facts = []
    for row in sky["figures"]:
        season = row.get("season")
        value = (Text("rides highest in {season}; {count} stars", season=SEASON_WORDS[season], count=len(row["stars"]))
                 if season else Text("{count} stars", count=len(row["stars"])))
        facts.append(_fact(row["name"], value, AUTHORED if row["lore"].get("season") else DERIVED))
        dossier["related"].append({"id": f"sky:{row['id']}", "name": row["name"], "kind": "sky",
                                   "relation": Text("constellation")})
    dossier["sections"].append(_section("constellations", Text("The constellations"), facts))
    stars = [_fact(star["name"] or Text("Unnamed star"),
                   (Text("magnitude {magnitude}, “{meaning}”", magnitude=_fmt(star["magnitude"], 1),
                         meaning=star["meaning"]) if star["meaning"]
                    else Text("magnitude {magnitude}", magnitude=_fmt(star["magnitude"], 1))), DERIVED)
             for star in sky["stars"]]
    dossier["sections"].append(_section("stars", Text("The brightest stars"), stars))
    stories = [{"kind": "story", "title": row["name"], "text": excerpt(row["lore"]["story"]), "status": AUTHORED}
               for row in sky["figures"] if row["lore"].get("story")]
    dossier["sections"].append(_section("stories", Text("Stories in the stars"), items=stories, status=AUTHORED))
    if world.disc is not None:
        sky_caveat = Text("The constellations are the author's where they drew them, else the "
                          "observatory's; seasons are where the sun stands opposite a figure at "
                          "midnight, in the hub's and the rim's words.")
    elif world.sheet is not None:
        sky_caveat = Text("The constellations are the author's where they drew them, else the "
                          "observatory's; seasons are where the sun stands opposite a figure at "
                          "midnight.")
    else:
        sky_caveat = Text("The constellations are the author's where they drew them, else the "
                          "observatory's; seasons are where the sun stands opposite a figure at "
                          "midnight, in the northern hemisphere's words.")
    dossier["caveats"].append(sky_caveat)
    return _finish(world, dossier)


def _sky_dossier(world: _World, fid: str) -> Dict[str, Any]:
    """The night sky's page, or one constellation's: its stars, story, names
    among the peoples, season and rising, and what it belongs to."""
    if fid == SKY_OVERVIEW:
        return _sky_overview_dossier(world)
    from .sky_lore import SEASON_WORDS, find, risings
    row = find(world.dir, fid)
    if row is None:
        raise KeyError(f"No constellation {fid!r} in this sky")
    lore = row["lore"]
    dossier = _base("sky", fid, row["name"], Text("Constellation"))
    dossier["edit"] = {"bucket": "constellations", "id": str(row["id"])}
    north = (row.get("dec_deg") or 0.0) >= 0.0
    dossier["figures"].append({"kind": "star chart", "path": f"star-chart:{'north' if north else 'south'}:{row['id']}",
                               "label": Text("{name} among the stars", name=row["name"])})
    facts = [_fact(Text("Stars drawn"), _fmt(len(row["stars"])), AUTHORED if row.get("from") is None else DERIVED)]
    star = row.get("brightest") or {}
    if star:
        facts.append(_fact(Text("Brightest star"),
                           Text("{name}, magnitude {magnitude}", name=star.get("name") or Text("unnamed"),
                                magnitude=_fmt(star["magnitude"], 1)), DERIVED))
        facts.append(_fact(Text("Seen from"), (Text("everywhere north of {lat}° S", lat=_fmt(90 - row["dec_deg"], 0))
                                               if north else
                                               Text("everywhere south of {lat}° N", lat=_fmt(90 + row["dec_deg"], 0))),
                           DERIVED))
    if row.get("season"):
        facts.append(_fact(Text("Rides highest"), Text("in {season}, at midnight", season=SEASON_WORDS[row["season"]]),
                           AUTHORED if lore.get("season") else DERIVED))
    teller = row.get("teller")
    if teller:
        from .calendar_designer import cultures
        lat = next((culture.get("lat") for culture in cultures(world.dir) if culture["id"] == teller["id"]), None)
        if lat is not None and star:
            rising = next((item for item in risings(world.dir, float(lat)) if item["id"] == str(row["id"])), None)
            if rising and rising["day_of_year"] is not None:
                facts.append(_fact(Text("First seen at dawn"),
                                   Text("about day {day} of the year, at the hearth of the {people}",
                                        day=int(rising["day_of_year"]) + 1, people=teller["name"]), DERIVED))
    dossier["sections"].append(_section("sky", Text("In the sky"), facts))
    if lore.get("story"):
        told = Text("Its story, as the {people} tell it", people=teller["name"]) if teller else Text("Its story")
        dossier["sections"].append(_section("story", told, paragraphs=lore["story"].split("\n\n"),
                                            status=AUTHORED))
    names = [_fact(item["culture_name"], (Text("{name}, “{meaning}”", name=item["name"], meaning=item["meaning"])
                                          if item["meaning"] else item["name"]),
                   AUTHORED if item["authored"] else SUGGESTION)
             for item in row["names"]]
    dossier["sections"].append(_section("names", Text("Names among the peoples"), names))
    for item in row["names"]:
        dossier["related"].append({"id": f"cultures:{_culture_fid(item['culture'])}", "name": item["culture_name"],
                                   "kind": "cultures", "relation": Text("calls it {name}", name=item["name"])})
    faiths = {str(faith.get("id")): faith for faith in _faiths(world)}
    for key in lore.get("faiths") or []:
        if key in faiths:
            dossier["related"].append({"id": f"religions:{key}", "name": str(faiths[key]["name"]),
                                       "kind": "religions", "relation": Text("holy to")})
    if lore.get("events"):
        from .sky_lore import overview
        events = {event["id"]: event for event in overview(world.dir)["events"]}
        items = []
        for key in lore["events"]:
            event = events.get(key)
            if event:
                title = (Text("Year {year}: {event}", event=event["title"],
                              year=event["year"] if world.reckoning is None else world.year(event["year"]))
                         if event["year"] is not None else event["title"])
                items.append({"kind": "event", "title": title, "text": event["era"] or None, "status": AUTHORED})
        dossier["sections"].append(_section("events", Text("Its part in the Chronicle"), items=items, status=AUTHORED))
    # The festivals the cultures' calendars keep at its rising
    # (world/calendar_designer.py): only the author's saved calendars link one.
    from .calendar_designer import CALENDAR_FILE
    saved = world._json(CALENDAR_FILE, {}) or {}
    feasts = [{"kind": "festival", "title": str(feast.get("name") or ""),
               "text": str(calendar.get("name") or "") or None, "status": AUTHORED}
              for calendar in saved.get("calendars") or [] if isinstance(calendar, Mapping)
              for feast in calendar.get("festivals") or []
              if isinstance(feast, Mapping) and feast.get("constellation") == str(row["id"])]
    dossier["sections"].append(_section("festivals", Text("Festivals kept at its rising"), items=feasts,
                                        status=AUTHORED))
    dossier["related"].append({"id": f"sky:{SKY_OVERVIEW}", "name": _said(NIGHT_SKY_LABEL), "kind": "sky",
                               "relation": Text("in")})
    dossier["caveats"].append(Text("Seasons and risings come from where the sun stands on the saved orbit; "
                                   "a rising is within a few days of what an observer would see."))
    return _finish(world, dossier)


def _ring_system_dossier_section(system_root: str, system: Mapping[str, Any]) -> Dict[str, Any]:
    """Structured Ring system section for the World dossier."""
    from .ring_system import (
        DEFAULT_SYZYGY_DAYS, eclipse_context, orbital_season_context,
        rings_by_radius,
    )
    rings = rings_by_radius(system)
    star = system.get("star") or {}
    clock = system.get("clock") or {}
    syz = float(clock.get("syzygy_days") or DEFAULT_SYZYGY_DAYS)
    prec = bool(clock.get("precession_enabled", False))
    ecl_on = bool(clock.get("eclipses_enabled", True))
    shared = bool(system.get("shared_story", False))
    facts = [
        _fact(Text("System"), str(system.get("name") or ""), MEASURED),
        _fact(Text("Rings"), Text("{count} rings ({preset})", count=len(rings), preset=str(system.get("preset") or "custom")), MEASURED),
        _fact(Text("Shared star"), Text("{source} · {flux} W/m²",
                                        source=str(star.get("light_source") or "central"),
                                        flux=f"{float(star.get('stellar_irradiance_wm2') or 825):,.0f}"), MEASURED),
        _fact(Text("Syzygy cycle"), Text("Every {days} days", days=f"{syz:g}"), MEASURED,
              Text("Gimbal precession active") if prec else ""),
        _fact(Text("Eclipse bands"), Text("Active") if ecl_on else Text("Off"), MEASURED),
        _fact(Text("Story"), Text("Shared across all rings") if shared else Text("Independent per ring"), AUTHORED),
    ]
    items = []
    if system.get("system_mode") == "planet_ring":
        from .planet_ring import physics_summary, tether_specs
        planet = system["planet"]
        phys = physics_summary(system)
        mode_labels = {
            "orbit": Text("Orbiting habitat"),
            "inside": Text("Inner surface · spin gravity"),
            "outside": Text("Outer highway · planet gravity"),
        }
        facts = [
            _fact(Text("System"), str(system.get("name") or ""), MEASURED),
            _fact(Text("Planet"), planet["name"], MEASURED),
            _fact(Text("Habitat mode"), mode_labels.get(phys["habitat_mode"], Text("Planet + ring")), MEASURED),
            _fact(Text("Shared star"), Text("{flux} W/m²", flux=f"{float(star.get('stellar_irradiance_wm2') or 1361):,.0f}"), MEASURED),
            _fact(
                Text("Orbital tethers") if phys["habitat_mode"] == "outside" else Text("Planet eclipse"),
                Text("{count} tethers ({altitude} km)", count=phys["tether_count"], altitude=f"{phys['altitude_km']:,.0f}")
                if phys["habitat_mode"] == "outside"
                else Text("{low}–{high} h per cycle", low=f"{phys['eclipse_min_hours']:.2f}", high=f"{phys['eclipse_max_hours']:.2f}"),
                MEASURED,
            ),
            _fact(Text("Story"), Text("Shared across planet and ring") if shared else Text("Independent per body"), AUTHORED),
        ]
        items.append({
            "kind": "world",
            "title": planet["name"],
            "text": f"R = {planet['radius_km']:,.1f} km · {planet['gravity']:.2f} m/s² · ringshine {phys['ringshine_wm2']:.1f} W/m²",
            "status": MEASURED,
        })
        if phys["habitat_mode"] == "outside":
            for tether in list(system.get("tethers") or tether_specs(system)):
                items.append({
                    "kind": "tether",
                    "title": str(tether["name"]),
                    "text": f"0°N, {tether['lon']:g}° · {tether['altitude_km']:,.0f} km",
                    "status": MEASURED,
                })
    for row in rings:
        rid = str(row["id"])
        plane = row.get("plane") or {}
        ecl = eclipse_context(system, rid)
        seas = orbital_season_context(system, rid)
        bits = [
            f"R = {float(row.get('radius_km') or 0):,.0f} km",
            f"width {float(row.get('width_km') or 0):,.0f} km",
            f"tilt {float(plane.get('tilt_deg') or 0):.1f}°",
        ]
        if ecl:
            bits.append("eclipsed by " + ", ".join(c["name"] for c in ecl["casters"]))
        if seas:
            bits.append(f"±{seas['seasonal_swing_deg']:.1f}° seasonal tilt")
        role = str(row.get("role") or "")
        title = f"{row['name']} ({role})" if role else str(row["name"])
        items.append({"kind": "ring", "title": title, "text": " · ".join(bits), "status": MEASURED})
    return _section("ring_system", Text("Planet + ring") if system.get("planet") else Text("Ring system"), facts, items=items, status=MEASURED)


def _ring_system_shared_story_section(system_root: str) -> Optional[Dict[str, Any]]:
    """Shared story section (spanning peoples & inter-ring routes) when enabled."""
    from .ring_system_story import load_shared_story
    story = load_shared_story(system_root)
    if not story:
        return None
    items = []
    for sp in story.get("spanning_peoples") or ():
        items.append({"kind": "people", "title": str(sp.get("name") or ""),
                      "text": str(sp.get("summary") or ""), "status": SUGGESTION})
    for rt in story.get("inter_ring_routes") or ():
        items.append({"kind": "route", "title": str(rt.get("name") or ""),
                      "text": str(rt.get("description") or ""), "status": SUGGESTION})
    if not items:
        return None
    return _section("shared_story", Text("Shared story across rings"), items=items, status=SUGGESTION)


def _prefix_ring_dossier(dossier: Dict[str, Any], rid: str, rname: str, system: Mapping[str, Any],
                         system_root: str) -> Dict[str, Any]:
    prefix = f"ring:{rid}:"
    if not str(dossier.get("id") or "").startswith("ring:"):
        dossier["id"] = prefix + str(dossier.get("id") or "")
    from .author_tags import tags_for
    system_tags = tags_for(system_root, dossier["id"])
    if system_tags:
        tags = {tag["id"]: tag for tag in dossier.get("tags", [])}
        tags.update({tag["id"]: tag for tag in system_tags})
        dossier["tags"] = list(tags.values())
    dossier["ring_id"] = rid
    dossier["ring_name"] = rname
    dossier["system_name"] = str(system.get("name") or "")
    for rel in dossier.get("related") or ():
        if isinstance(rel, dict) and rel.get("id"):
            rel_id = str(rel["id"])
            if rel_id != "world:world" and not rel_id.startswith("ring:"):
                rel["id"] = prefix + rel_id
    planet = system.get("planet") or {}
    body_label = Text("Planet") if rid == planet.get("id") else Text("Ring")
    ring_fact = _fact(body_label, Text("{ring} · {system}", ring=rname, system=dossier["system_name"]), MEASURED)
    if dossier.get("sections"):
        first = dossier["sections"][0]
        if isinstance(first, dict) and isinstance(first.get("facts"), list):
            first["facts"] = [ring_fact, *first["facts"]]
        else:
            dossier["sections"].insert(0, _section("ring_context", body_label, [ring_fact]))
    else:
        dossier["sections"] = [_section("ring_context", body_label, [ring_fact])]
    # Surface cross-ring links when Shared story is active.
    if system.get("shared_story"):
        from .ring_system_story import load_shared_story
        story = load_shared_story(system_root)
        if story:
            links = []
            for rt in story.get("inter_ring_routes") or ():
                if rt.get("origin_ring_id") == rid or rt.get("destination_ring_id") == rid:
                    links.append({"kind": "route", "title": str(rt.get("name") or ""),
                                  "text": str(rt.get("description") or ""), "status": SUGGESTION})
            if links:
                dossier["sections"].append(_section("ring_system_links", Text("Across the ring system"),
                                                    items=links, status=SUGGESTION))
    return dossier


def build_gazetteer_entry(world_dir: str, entry_id: str, *,
                          world: Optional["_World"] = None, editing: bool = False) -> Dict[str, Any]:
    """The dossier for one gazetteer id, or KeyError when nothing answers to it.

    Pass ``world`` (a ``_World`` for the same folder) to build many dossiers
    from one reading of the saved files instead of one reading each.
    """
    from .ring_system import (
        cross_ring_records, is_ring_system, load_system, resolve_ring, system_members,
        ring_dir as resolve_ring_dir,
    )
    if world is None and is_ring_system(world_dir):
        system = load_system(world_dir) or {}
        raw_id = str(entry_id or "")
        if raw_id == "world:world":
            primary = resolve_ring(system, str(system.get("primary_ring_id") or ""))
            sheet_dir = resolve_ring_dir(world_dir, str(primary["id"]))
            dossier = _world_dossier(_World(sheet_dir))
            from .author_tags import tags_for
            dossier["tags"] = tags_for(world_dir, raw_id)
            dossier["name"] = str(system.get("name") or dossier["name"])
            dossier["subtitle"] = Text("Planet + ring") if system.get("planet") else Text("ring system · {count} rings", count=len(system.get("rings") or ()))
            dossier["ring_system"] = {
                "name": str(system.get("name") or ""),
                "ring_count": len(system.get("rings") or ()),
                "shared_story": bool(system.get("shared_story", False)),
            }
            # Replace the single-ring section with the system's complete sections.
            dossier["sections"] = [s for s in dossier.get("sections") or () if s.get("id") != "ring_system"]
            dossier["sections"].insert(0, _ring_system_dossier_section(world_dir, system))
            shared_sec = _ring_system_shared_story_section(world_dir)
            if shared_sec is not None:
                dossier["sections"].insert(1, shared_sec)
            ring_rel = [
                {"id": f"ring:{r['id']}:world:world", "name": str(r.get("name") or r["id"]),
                 "kind": "world", "relation": str(r.get("role") or "ring")}
                for r in system_members(system)
            ]
            dossier["related"] = ring_rel + [
                dict(rel, id=f"ring:{primary['id']}:{rel['id']}")
                if not str(rel.get("id") or "").startswith("ring:") and rel.get("id") != "world:world"
                else rel
                for rel in dossier.get("related") or ()
            ]
            return dossier
        if raw_id.startswith("ring:"):
            parts = raw_id.split(":", 2)
            if len(parts) == 3 and parts[1] and parts[2]:
                rid, inner_id = parts[1], parts[2]
                ring_row = resolve_ring(system, rid)
                sheet_dir = resolve_ring_dir(world_dir, rid)
                dossier = build_gazetteer_entry(sheet_dir, inner_id, editing=editing)
                return _prefix_ring_dossier(dossier, rid, str(ring_row.get("name") or rid), system, world_dir)
        # Bare id on a ring system: check active ring first, then siblings.
        active = resolve_ring(system)
        active_id = str(active["id"])
        ordered = [(active, resolve_ring_dir(world_dir, active_id))] + [
            (entry, sdir) for entry, sdir in cross_ring_records(world_dir)
            if str(entry["id"]) != active_id
        ]
        last_err: Optional[KeyError] = None
        for ring_row, sdir in ordered:
            try:
                dossier = build_gazetteer_entry(sdir, raw_id, editing=editing)
                return _prefix_ring_dossier(dossier, str(ring_row["id"]),
                                            str(ring_row.get("name") or ring_row["id"]), system, world_dir)
            except KeyError as exc:
                last_err = exc
        if last_err is not None:
            raise last_err
    if str(entry_id or "").startswith("lore:"):
        # The author's own lore (world/lore_scope.py): never part of the
        # shared index, so only asked for by its own id.
        from .lore_scope import dossier as lore_dossier
        return lore_dossier(world_dir, str(entry_id))
    single = world is None
    world = world if world is not None else _World(world_dir)
    world.editing = editing
    kind, fid = _resolve_entry(world, entry_id)
    if single and kind in ("cities", "continents", "ranges", "deserts", "rivers",
                           "lakes", "oceans", "waters", "powers"):
        # Older saves and restored archives can lack the post-build geography
        # cache. Its terrain analysis is independent of the place's weather.
        from .geosite_specs import CACHE_DIR, CACHE_FILE
        from .low_memory import PROFILE, saved_profile
        if (not os.path.exists(os.path.join(world.dir, CACHE_DIR, CACHE_FILE))
                and saved_profile(world.dir) != PROFILE and 0 < math.prod(world.grid_shape) <= 1_000_000):
            from .generation_performance import SidePool
            from .manifest import shared_reads

            def sites():
                with shared_reads():
                    return _geosite_entries(world.dir)

            # Both readers use the same immutable summary. Read it once
            # before starting the worker, and join it inside this snapshot.
            _ = world.summary
            with SidePool(max_workers=1, thread_name_prefix="gazetteer-sites") as pool:
                world.pending_sites = pool.submit(sites)
                return _entry_contents(world, kind, fid)
    return _entry_contents(world, kind, fid)


def _entry_contents(world: _World, kind: str, fid: str) -> Dict[str, Any]:
    if kind == "world":
        return _world_dossier(world)
    if kind == "extremes":
        return _extreme_dossier(world, fid)
    if kind == "cities":
        return _settlement_dossier(world, fid)
    if kind == "realms":
        return _realm_dossier(world, fid)
    if kind == "divisions":
        return _division_dossier(world, fid)
    if kind == "cultures":
        return _culture_dossier(world, fid)
    if kind == "religions":
        return _religion_dossier(world, fid)
    if kind == "tongues":
        return _tongue_dossier(world, fid)
    if kind == "continents":
        return _continent_dossier(world, fid)
    if kind == "lands":
        return _land_dossier(world, fid)
    if kind == "ranges":
        return _range_dossier(world, fid)
    if kind == "deserts":
        return _desert_dossier(world, fid)
    if kind == "biomes":
        return _biome_dossier(world, fid)
    if kind == "species":
        return _species_dossier(world, fid)
    if kind == "rivers":
        return _river_dossier(world, fid)
    if kind == "lakes":
        return _lake_dossier(world, fid)
    if kind in ("oceans", "waters"):
        return _sea_dossier(world, kind, fid)
    if kind == "powers":
        return _power_dossier(world, fid)
    if kind == "built":
        return _built_dossier(world, fid)
    if kind in GEOSITE_KINDS:
        return _geosite_dossier(world, kind, fid)
    if kind == "underworld":
        return _underworld_dossier(world, fid)
    if kind == "characters":
        return _character_dossier(world, fid)
    if kind == "walls":
        return _wall_dossier(world, fid)
    if kind == "waterworks":
        return _waterworks_dossier(world, fid)
    if kind == "regionplaces":
        return _region_place_dossier(world, fid)
    if kind == "regiondivisions":
        return _region_division_dossier(world, fid)
    if kind == "cityplaces":
        return _city_feature_dossier(world, fid)
    if kind == "sky":
        return _sky_dossier(world, fid)
    raise KeyError(f"Unknown gazetteer kind {kind!r}")


def find_gazetteer_id(world_dir: str, name: str) -> Optional[str]:
    """The gazetteer id a bare name (a vault page title, say) resolves to."""
    wanted = str(name or "").strip().casefold()
    if not wanted:
        return None
    wanted = re.sub(r"\s*\(((?:phys|own)_[0-9]+)\)$", "", wanted)
    index = build_gazetteer_index(world_dir)
    ranked = sorted(index["entries"], key=lambda row: (
        0 if row["kind"] == "cities" else 1 if row["kind"] == "realms" else 2))
    for row in ranked:
        if row["name"].casefold() == wanted:
            return row["id"]
    match = re.search(r"\(((?:phys|own)_[0-9]+)\)", str(name or ""))
    if match:
        return f"lands:{match.group(1)}"
    return None


__all__ = [
    "SCHEMA_VERSION", "KINDS", "KIND_LABELS", "STATUS_LABELS",
    "build_gazetteer_index", "build_gazetteer_entry", "search_gazetteer",
    "find_gazetteer_id",
]

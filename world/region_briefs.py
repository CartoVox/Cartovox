"""Described regions: draw a shape on the map and say what belongs there.

The Sculptor's *Describe a region* tool makes one. The module keeps its old
file name, and the saved records keep theirs (the ``region_briefs`` bucket
in ``overrides.json``), but the thing itself is a *described region*: not
the World Brief, and not a natural region or a regional lens.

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
cave system there", not "remind me there is one". So a described region
that names something CartoVox can place gets it placed: a named region on the map, in
the Compendium and in the gazetteer, with the author's own words as its lore, and
where the words describe ground rather than a landmark, the terrain under it
moves.

And it has to be honest about the rest. A reader who writes three sentences
and watches one of them take effect should be told which one, rather than
left to guess whether the other two were understood, ignored, or silently
misread. So reading a description reports what it acted on *and what it did not*,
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
#: is a pair of corners; a polygon is the corners clicked round an area.
#: Nothing else is accepted, because a shape the renderer cannot draw is a
#: region nobody can find again.
SHAPES = ("circle", "rect", "polygon")
# Optional author controls. Absence keeps the original description's recipe.
TERRAIN_CONTROLS = {
    "terrain_strength": (0.0, 1.0),
    "terrain_amount_m": (1.0, 5000.0),
    "terrain_hardness": (0.0, 1.0),
    "terrain_bearing_deg": (0.0, 360.0),
    "protection_blend_km": (0.0, 500.0),
}
#: Corners a drawn polygon may have.
MAX_POLYGON_POINTS = 64


def _term(words: Iterable[str], *, kind: str = "", fantasy: str = "",
          terrain: str = "", climate: str = "", hydrology: str = "",
          vegetation: str = "", says: str = "", surface: str = "",
          wetland: str = "") -> Dict[str, Any]:
    return {"words": tuple(words), "kind": kind, "fantasy": fantasy,
            "terrain": terrain, "climate": climate, "hydrology": hydrology,
            "vegetation": vegetation, "says": says, "surface": surface,
            "wetland": wetland}


#: How much more readily trees close in inside a region whose words ask for
#: forest, or less for open country: a multiplier on `forest_cover`, read by
#: `world.biomes.classify`. It moves the forest's edge, never the desert's:
#: a forest written over a desert stays a desert, and the reading says so.
WOODLAND_MULTIPLIER = {"forest": 2.0, "open": 0.35}


BUILT_GROUND_SAYS = "built-over ground with local storm drains and rivers around its edge"
#: Words that make the drawn shape a built island (world/built_islands.py).
#: Not "polder": a polder is farmland below the sea behind dykes, and a
#: built island is paving above it, with no soil.
BUILT_ISLAND_WORDS = (
    "built island", "built islands", "artificial island", "artificial islands",
    "man-made island", "man-made islands", "manmade island", "manmade islands",
    "man made island", "man made islands", "stone island", "stone islands",
    "reclaimed land", "land reclamation", "harbour platform", "harbor platform",
    "stone platform", "fortress island", "island fortress", "sea fort",
    "sea forts", "sea fortress")
#: Words a built island already is, read as part of it rather than as a
#: second instruction: "a built island of stone behind a sea wall".
BUILT_ISLAND_QUALIFIERS = ("of stone", "in stone", "stone", "behind a sea wall",
                           "behind sea walls", "behind its sea wall", "sea wall", "sea walls",
                           "seawall", "seawalls", "sea-walled", "sheer wall",
                           "sheer walls", "paved stone")
#: Words that draw a wall (world/walls.py), by the Wall tool's kinds.
#: Built-ground words that also put a wall round the place: a town's wall
#: runs round its edge whatever its shape.
WALLED_PLACE_WORDS = frozenset(("walled city", "walled", "walled town"))

WALL_WORDS = (
    ("great_wall", ("wall", "walls", "great wall", "city wall", "city walls",
                    "border wall", "frontier wall", "defensive wall",
                    "defensive walls", "curtain wall", "stone wall")),
    ("sea_wall", ("sea wall", "sea walls", "seawall", "seawalls", "breakwater",
                  "breakwaters")),
    ("earthwork", ("earthwork", "earthworks", "earthwork rampart",
                   "earthwork ramparts", "rampart", "ramparts", "dyke", "dykes",
                   "dike", "dikes", "earth bank")),
)
WALL_SAYS = ("a wall, which describing a region draws as a Wall edit of its own, "
             "round the shape or along it")


#: What CartoVox can act on, and what each word actually causes.
#:
#: `fantasy` names one of the painted region types, so the place appears on
#: the map, in the Compendium and in the gazetteer. `kind` is the label a reader
#: sees. `terrain` moves the ground: a volcanic island should stand higher and
#: rougher than the sea around it, and a drowned ruin should not. `climate`
#: pulls the solved rain and warmth toward a desert, a steppe, a rainforest,
#: cold or warm country (see `world.climate_zones`). `hydrology` "sealed" is
#: built-over ground: rivers go round its footprint and its own rainfall
#: drains onto the surrounding ground, which is what an
#: author meant by "it keeps trying to put rivers in my manmade city".
#: `vegetation` "forest" lets trees close in wherever the climate allows
#: them, and "open" keeps the ground clear of them. `wetland` names the
#: wetland the ground becomes (`world.biomes.WETLAND_WISHES`): a bog, a
#: marsh, a swamp, a salt marsh or a mangrove coast, or "wetland" to let the
#: climate choose, on any ground but desert and ice.
#:
#: Phrases are matched before single words, so "cave system" is read as caves
#: rather than as the word "system".
VOCABULARY: Tuple[Dict[str, Any], ...] = (
    _term(("cave system", "caves", "cavern", "caverns", "cave network",
           "underdark", "catacomb", "catacombs"),
          kind="Cave system", terrain="rough",
          says="a cave system, with the ground above it broken"),
    # Volcanic geology: volcanoes and their islands, raised and rough. It
    # is the Firelands, a place of power, only with fire or magic in the
    # words too (FIRE_MAGIC_WORDS).
    _term(("volcano", "volcanic", "volcanoes", "lava"),
          kind="Volcanic country", terrain="raise",
          says="volcanic country, standing higher and rougher"),
    _term(("firelands", "fireland", "land of fire", "lands of fire"),
          kind="Firelands", fantasy="firelands",
          says="the Firelands, a place of power where the ground burns"),
    _term(("ashland", "ashlands", "ashen", "ash waste", "ash wastes",
           "ash wasteland", "ash wastelands", "cinder",
           "ashen waste", "ashen wastes", "ashen wasteland", "ashen wastelands"),
          kind="Ashlands", fantasy="ashland",
          says="ashlands"),
    _term(("ruin", "ruins", "ruined", "fallen city", "lost city"),
          kind="Ruins", says="ruins"),
    _term(("blight", "blighted", "blightland", "cursed",
           "blighted waste", "blighted wastes", "blighted wasteland", "blighted wastelands",
           "cursed waste", "cursed wastes", "cursed wasteland", "cursed wastelands"),
          kind="Blighted waste", fantasy="blightland",
          says="a blighted waste"),
    _term(("fey", "feywood", "enchanted", "silverwood", "faerie"),
          kind="Silverwood", fantasy="feywood",
          says="fey woodland"),
    _term(("fungal", "fungus", "mushroom", "myconid"),
          kind="Fungal forest", fantasy="fungal",
          says="fungal forest"),
    _term(("frozen", "frostbound", "frostbitten", "glacial", "icebound",
           "frozen waste", "frozen wastes", "frozen wasteland", "frozen wastelands",
           "frostbound waste", "frostbound wastes", "frostbound wasteland", "frostbound wastelands",
           "icebound waste", "icebound wastes", "icebound wasteland", "icebound wastelands",
           "glacial waste", "glacial wastes", "glacial wasteland", "glacial wastelands",
           "frostbitten waste", "frostbitten wastes", "frostbitten wasteland", "frostbitten wastelands"),
          kind="Frostbound reach", fantasy="frostbound", climate="cold",
          says="frostbound country, colder than the land around it"),
    _term(("cold forest", "cold forests", "cold woodland", "cold woodlands"),
          kind="Forest", climate="cold", vegetation="forest",
          says="forest, wherever the climate lets trees grow"),
    _term(("warm forest", "warm forests", "warm woodland", "warm woodlands",
           "hot forest", "hot forests", "hot woodland", "hot woodlands"),
          kind="Forest", climate="warm", vegetation="forest",
          says="forest, wherever the climate lets trees grow"),
    _term(("desert", "deserts", "arid", "badlands", "wasteland", "wastelands",
           "waste", "wastes", "dry waste", "dry wastes"),
          kind="Desert", climate="desert",
          says="desert, far drier than the land around it"),
    _term(("steppe", "steppes", "scrubland", "semi-arid", "dry grassland",
           "dry plains"),
          kind="Steppe", climate="dry",
          says="dry steppe"),
    _term(("jungle", "jungles", "rainforest", "rainforests", "rain forest",
           "rain forests", "cloud forest", "cloud forests", "lush", "verdant"),
          kind="Rainforest", climate="wet",
          says="wet, green country"),
    _term(("forest", "forests", "forested", "woodland", "woodlands", "wooded",
           "woods", "taiga", "boreal forest", "boreal", "old-growth", "old growth",
           "greenwood", "wildwood", "timberland"),
          kind="Forest", vegetation="forest",
          says="forest, wherever the climate lets trees grow"),
    _term(("clearing", "cleared", "felled", "logged", "deforested", "treeless",
           "grassland", "grasslands", "meadow", "meadows", "prairie"),
          kind="Open country", vegetation="open",
          says="open country, clear of trees"),
    _term(("tundra", "permafrost", "snowbound", "snowfields", "arctic",
           "subarctic"),
          kind="Tundra", climate="cold",
          says="cold country"),
    _term(("tropical", "sweltering", "scorching", "sun-baked"),
          kind="Hot country", climate="warm",
          says="warm country"),
    _term(("man-made", "manmade", "artificial", "paved", "built over",
           "built-over", "stone city", "walled city", "metropolis", "urban",
           "city", "citadel city", "town", "walled", "walled town", "stone town",
           "floating city", "masonry", "stonework", "flagstones", "cobbled",
           "cobblestones", "streets", "made of stone", "all stone"),
          kind="Built ground", hydrology="sealed",
          says=BUILT_GROUND_SAYS),
    # A built island is its own edit, not a described region: adding the
    # region writes the Built island tool's record over the shape
    # (`built_island_corners`). Read in a region, as a saved one is at
    # every rebuild, the words are built ground, as "manmade" and "stone
    # platform" always were, so the island's own record does the building.
    dict(_term(BUILT_ISLAND_WORDS, kind="Built ground", hydrology="sealed",
               says=BUILT_GROUND_SAYS),
         built_island=True),
    # A wall is a line edit of its own too (`wall_points`): the region's
    # words choose its kind, and the shape where it runs.
    *(dict(_term(words, says=WALL_SAYS), wall=kind) for kind, words in WALL_WORDS),
    _term(("glass waste", "glass wastes", "glass wasteland", "glass wastelands",
           "glasswaste", "glassed", "vitrified"),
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
    _term(("mountain", "mountains", "mountain range", "mountain ranges",
           "mountainous", "peaks", "highland", "highlands"),
          kind="Highland", terrain="raise",
          says="a mountain belt the plates raise here, with its ranges, foothills "
               "and valleys, keeping the coast"),
    _term(("rolling hills", "hill country", "hills", "hill", "hilly"),
          kind="Hills", terrain="hills",
          says="hill country the plates raise here, keeping the coast"),
    _term(("deep lake", "deep lakes"),
          kind="Lake", terrain="deep_lake",
          says="a deeper inland basin; its water still depends on rain, "
               "inflow and evaporation"),
    _term(("great inland sea", "large inland sea", "inland sea", "inland seas"),
          kind="Inland sea", terrain="lake",
          says="an inland basin across the drawn shape, keeping the coast; "
               "its water still depends on rain, inflow and evaporation"),
    _term(("lake", "lakes", "lake basin"),
          kind="Lake", terrain="lake",
          says="an inland basin, keeping the coast; its water still depends "
               "on rain, inflow and evaporation"),
    dict(_term(("great delta", "great deltas", "river delta", "river deltas",
                "delta", "deltas"),
               kind="Delta", terrain="lowland", wetland="marsh",
               says="low, marshy delta ground wherever the climate allows it, "
                    "and a delta built out into the sea at the mouth of the "
                    "largest river reaching the sea here, split into "
                    "distributaries, where its shelf is shallow enough"),
         delta=True),
    # Wetlands are what the ground is, not how high it stands: a moor is a
    # blanket bog on high ground, and lowering it would drown it.
    _term(("bog", "bogs", "peat bog", "peat bogs", "raised bog", "blanket bog",
           "peatland", "peatlands", "peat", "muskeg", "quagmire", "quaking bog"),
          kind="Bog", wetland="bog",
          says="bog: waterlogged peat, wherever the ground is not desert or ice"),
    _term(("moor", "moors", "moorland", "moorlands"),
          kind="Moorland", wetland="bog",
          says="moorland, read as blanket bog over the ground"),
    _term(("boggy",), wetland="bog", says="boggy ground"),
    _term(("fen", "fens", "fenland", "fenlands"),
          kind="Fenland", wetland="wetland",
          says="fen: peat where it is cool and wet enough, marsh elsewhere"),
    _term(("mire", "mires", "morass", "wetland", "wetlands"),
          kind="Wetland", wetland="wetland",
          says="wetland, of the kind the climate grows there"),
    _term(("marsh", "marshes", "marshland", "marshlands", "reed bed",
           "reed beds", "reedbed", "reedbeds"),
          kind="Marsh", wetland="marsh",
          says="marsh: reeds and standing water"),
    _term(("marshy",), wetland="marsh", says="marshy ground"),
    _term(("swamp", "swamps", "swampland", "swamplands", "bayou", "bayous",
           "cypress swamp", "swamp forest", "flooded forest", "carr"),
          kind="Swamp", wetland="swamp",
          says="swamp: forest standing in water"),
    _term(("swampy",), wetland="swamp", says="swampy ground"),
    _term(("salt marsh", "salt marshes", "saltmarsh", "saltmarshes",
           "tidal marsh", "tidal marshes", "saltings"),
          kind="Salt marsh", wetland="salt_marsh",
          says="salt marsh: tidal turf cut by creeks"),
    _term(("mangrove", "mangroves", "mangrove swamp", "mangrove coast"),
          kind="Mangrove coast", wetland="mangrove",
          says="mangroves"),
    # A crater is one landform at the region's centre (world/craters.py),
    # the Crater tool's own edit; its lake is the rain's, and "crater lake"
    # holds the bowl as a kept lake basin is held.
    _term(("crater lake", "crater lakes", "caldera lake", "caldera lakes"),
          kind="Crater lake", terrain="crater_lake",
          says="a caldera whose bowl is kept, so it holds a lake wherever the "
               "rain can fill it"),
    _term(("caldera", "calderas"),
          kind="Caldera", terrain="caldera",
          says="a caldera: the highest ground here collapsed into a bowl with a steep "
               "wall and a rim; a lake fills it if the rain allows"),
    _term(("maar", "maars", "explosion crater", "explosion craters"),
          kind="Maar", terrain="maar",
          says="a maar: a shallow explosion crater with a low rim"),
    _term(("crater", "craters", "impact crater", "impact craters", "meteor crater",
           "meteorite crater", "impact basin", "astrobleme"),
          kind="Crater", terrain="crater",
          says="an impact crater: a raised rim, a bowl and, when it is large, a "
               "central peak"),
    _term(("canyon", "gorge", "ravine", "chasm", "rift"),
          kind="Canyon", terrain="lower",
          says="a cut in the ground"),
    _term(("strait", "straits", "sea channel", "narrows", "seaway",
           "sea passage", "passage to the sea"),
          kind="Strait", terrain="strait",
          says="a strait, with the sea cut through along the shape"),
    _term(("lowland", "lowlands", "low country", "low ground", "low-lying",
           "low lying", "flatland", "flatlands", "floodplain", "flood plain",
           "plain", "plains"),
          kind="Lowland", terrain="lowland",
          says="lowland, with the ground brought down to a plain that "
               "stays land"),
    _term(("protect this coast", "protect this coastline", "protect the coast",
           "protect the coastline", "protect this shore", "protect this shoreline",
           "protect this ground", "protect this land", "protect this area",
           "protect this region", "protect it", "preserve this coast",
           "preserve this coastline", "preserve the coast", "preserve the coastline",
           "preserve this ground", "keep this coast", "keep this coastline",
           "keep the coast", "keep the coastline", "keep this shore",
           "keep this shoreline", "keep this ground", "keep as it is",
           "keep it as it is", "keep as is", "leave as it is", "leave it as it is",
           "leave as is", "leave alone", "leave it alone", "untouched",
           "unchanged", "do not change", "don't change", "do not touch",
           "don't touch"),
          kind="Protected ground", terrain="protect",
          says="ground kept exactly as it is now, through every rebuild"),
    _term(("shrine", "temple", "monastery", "sanctum", "holy site"),
          kind="Holy site", says="a holy site"),
    _term(("tomb", "tombs", "barrow", "barrows", "crypt", "necropolis"),
          kind="Tomb", says="a tomb"),
    _term(("tower", "citadel", "fortress", "keep", "stronghold"),
          kind="Stronghold", says="a stronghold"),
)

# A waste's explicit character takes precedence over the ordinary dry-land
# noun. Share its spans with the world reading so frozen/ashen/blighted
# wastes cannot also suggest an unrelated arid planet.
_QUALIFIED_WASTES = re.compile(
    r"\b(?:frozen|frostbound|icebound|glacial|frostbitten|ashen|ash|blighted|cursed|glass)\s+"
    r"(?P<noun>waste(?:land)?s?)\b", re.I)
_WASTE_PHRASES = re.compile(
    r"\b(?:(?:frozen|frostbound|icebound|glacial|frostbitten|ashen|ash|blighted|cursed|glass|dry)\s+)?"
    r"waste(?:land)?s?\b", re.I)
_NEGATED_WASTE = re.compile(r"\b(?:no|not|without|avoid|never)\s+(?:a\s+|any\s+)?$")


def qualified_waste_spans(text: str) -> List[Tuple[int, int]]:
    return [match.span("noun") for match in _QUALIFIED_WASTES.finditer(text)]


def negated_waste_spans(text: str) -> List[Tuple[int, int]]:
    """The exact waste phrases rejected by the bounded negative grammar."""
    return [match.span() for match in _WASTE_PHRASES.finditer(text)
            if _NEGATED_WASTE.search(text[max(0, match.start() - 32):match.start()])]

#: What a desert is made of (`world.desert_ground`): the sand's colour sets
#: how much sunlight the ground throws back, so how hot it gets underfoot,
#: how the air over it runs and how it is drawn. The first list for each is
#: the ground alone -- "a black sand beach" is not a desert -- and the second
#: names a desert in the same breath ("white dunes", "a stony desert"), so it
#: dries the region as "desert" does. A named colour beats plain "sand".
SAND_WORDS: Tuple[Tuple[str, str, Tuple[str, ...], Tuple[str, ...]], ...] = (
    ("gypsum", "White sand desert",
     ("white sand", "white sands", "white-sand", "gypsum", "gypsum sand",
      "gypsum sands", "white gypsum", "white gypsum sand", "alabaster",
      "alabaster sand", "salt-white sand", "salt white sand",
      "snow-white sand", "snow white sand"),
     ("white desert", "white dunes", "gypsum dunes", "white dune sea")),
    ("quartz", "Pale sand desert",
     ("quartz sand", "white quartz sand", "pale sand", "pale sands",
      "silica sand", "silver sand", "silver sands", "bleached sand"),
     ("pale dunes", "quartz dunes", "silver dunes")),
    ("golden", "Sand sea",
     ("golden sand", "golden sands", "yellow sand", "yellow sands", "sand",
      "sandy", "ordinary sand"),
     ("dunes", "dune sea", "sand sea", "sand seas", "sands", "erg",
      "dune field", "dunefield", "golden dunes", "yellow dunes")),
    ("red", "Red desert",
     ("red sand", "red sands", "iron-red sand", "iron red sand",
      "iron-stained sand", "rust-red sand", "rust red sand", "ochre sand",
      "ochre sands", "crimson sand"),
     ("red desert", "red dunes", "ochre dunes", "crimson dunes")),
    ("basalt", "Black sand desert",
     ("black sand", "black sands", "black volcanic sand", "volcanic sand",
      "volcanic sands", "basalt sand", "basaltic sand", "black basalt sand",
      "obsidian sand", "ash sand", "volcanic ash sand", "cinder sand",
      "black glass sand", "dark volcanic sand"),
     ("black desert", "black dunes", "ash dunes", "obsidian dunes")),
    ("salt", "Salt flat",
     ("salt crust",),
     ("salt flat", "salt flats", "salt pan", "salt pans", "playa", "playas",
      "salt desert")),
    ("stony", "Stony desert",
     ("desert pavement", "gibber"),
     ("stony desert", "rocky desert", "stone desert", "reg", "hamada",
      "gibber plain", "gibber plains", "gravel plain", "gravel plains",
      "gravel desert")),
)
DESERT_KIND = {key: kind for key, kind, _ground, _desert in SAND_WORDS}
#: What a region is called when its only named thing is a wetland adjective.
WETLAND_KIND = {"bog": "Bog", "marsh": "Marsh", "swamp": "Swamp",
                "salt_marsh": "Salt marsh", "mangrove": "Mangrove coast",
                "wetland": "Wetland"}


def _sand_terms() -> Tuple[Dict[str, Any], ...]:
    from .desert_ground import BY_KEY
    rows = []
    for key, kind, ground, desert in SAND_WORDS:
        says = BY_KEY[key].says
        rows.append(_term(ground, kind=BY_KEY[key].label, surface=key,
                          says=says))
        rows.append(_term(desert, kind=kind, surface=key, climate="desert",
                          says=f"{says}, in a desert far drier than the land "
                               "around it"))
    return tuple(rows)


VOCABULARY = VOCABULARY + _sand_terms()

#: Words that carry no instruction on their own. Reporting "and" and "the" as
#: unread would bury the words that matter.
_STOPWORDS = frozenset("""
a an and are as at be been but by for from has have here in into is it its
my of on or our some that the their there these they this those to was were
what where which will with you your need needs needed should must put place
placed be_there something area region spot reserve make cut running runs
""".split())

#: Which way a channel runs, read only when the words asked for a strait or a
#: lowland on a circle: a circle has no long side to follow. Elsewhere these
#: phrases are left unread, because nothing would act on them.
DIRECTIONS: Tuple[Tuple[Tuple[str, ...], float, str], ...] = (
    (("north to south", "south to north", "north-south", "north\u2013south"),
     0.0, "running north to south"),
    (("east to west", "west to east", "east-west", "east\u2013west"),
     90.0, "running east to west"),
    (("northeast to southwest", "north-east to south-west",
      "southwest to northeast", "south-west to north-east"),
     45.0, "running north-east to south-west"),
    (("northwest to southeast", "north-west to south-east",
      "southeast to northwest", "south-east to north-west"),
     135.0, "running north-west to south-east"),
)
_DIRECTED = frozenset({"strait"})

_WORD = re.compile(r"[a-z][a-z'-]*")

#: Terrain intents, as an elevation operation the sculpt engine already runs.
#: A described region does not invent a new way to move ground; it writes the same
#: records a brush writes, so it re-applies on every regeneration and an
#: author can see and disable it beside their own edits.
_TERRAIN_OPERATIONS = {
    "raise": {"mode": "delta", "delta_m": 900.0, "strength": 0.75},
    "lower": {"mode": "delta", "delta_m": -650.0, "strength": 0.75},
    "rough": {"mode": "roughen", "roughness": 0.55, "strength": 0.6},
}


def _normalise(text: Any) -> str:
    # A typographic apostrophe is the same word ("don\u2019t touch").
    text = str(text or "").replace("\u2019", "'")
    return re.sub(r"\s+", " ", text).strip().lower()


#: Words that make volcanic country the Firelands, a place of power: the
#: fire in it, or magic. Read only beside a volcanic word, so "a magic
#: forest" stays a forest and "volcanic islands" stay plain geology.
FIRE_MAGIC_WORDS = re.compile(
    r"(?<![a-z])(?:fire|fires|fiery|flame|flames|flaming|burning|blazing|ember|embers|"
    r"inferno|infernal|hellfire|magic|magical|arcane|sorcery|sorcerous|eldritch|"
    r"enchanted fire)(?![a-z])")
VOLCANIC_FIRE = _term((), fantasy="firelands",
                      says="fire or magic in volcanic country: the Firelands, a place of power")


def _find(word: str, lowered: str, consumed: List[Tuple[int, int]]):
    """The first free occurrence of ``word``, or None."""
    for found in re.finditer(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])",
                             lowered):
        span = found.span()
        if not any(start < span[1] and span[0] < end for start, end in consumed):
            return span
    return None


#: A kept area's soft edge when the words ask for one without a width.
SOFT_EDGE_KM = 150.0
#: "with a soft edge", "blend it over 200 km", "a 300 km soft edge".
_SOFT_EDGE = re.compile(
    r"(?:(?P<before>\d+(?:\.\d+)?)\s*km\s+)?(?:soft|softened|gentle|blended|feathered)\s+edges?"
    r"(?:\s+(?:of|over)\s+(?P<after>\d+(?:\.\d+)?)\s*km)?"
    r"|blend(?:ed|ing)?\s+(?:it\s+|the\s+edges?\s+|in\s+)?over\s+(?P<over>\d+(?:\.\d+)?)\s*km")


def read_description(text: Any) -> Dict[str, Any]:
    """What a description asks for, and what of it went unread.

    Returns the matched terms in the order they were written, the effects
    they imply, and every remaining word the reader did not act on.
    """
    lowered = _normalise(text)
    matched: List[Dict[str, Any]] = []
    consumed: List[Tuple[int, int]] = []
    # A rejected waste is kept as prose, not placed as a positive region.
    # Keep these spans out of matching without consuming them: the remaining
    # words must still appear in the explanation as not acted on.
    rejected = negated_waste_spans(lowered)

    # Longest phrase first, so "cave system" is not read as "system", and
    # "floating island" is not read as two unrelated words.
    terms = sorted(
        ((term, word) for term in VOCABULARY for word in term["words"]),
        key=lambda pair: len(pair[1]), reverse=True)
    for term, word in terms:
        span = _find(word, lowered, consumed + rejected)
        if span is None:
            continue
        consumed.append(span)
        # A second phrase for an instruction already read ("don't touch
        # this, keep it as it is") is understood, not unread; it is not a
        # second instruction.
        if not any(term is row["term"] for row in matched):
            matched.append({"term": term, "word": word, "at": span[0]})

    # Volcanic words with fire or magic beside them: the Firelands.
    if any(row["term"]["kind"] == "Volcanic country" for row in matched):
        for found in FIRE_MAGIC_WORDS.finditer(lowered):
            span = found.span()
            if any(start < span[1] and span[0] < end for start, end in consumed + rejected):
                continue
            consumed.append(span)
            if not any(row["term"] is VOLCANIC_FIRE for row in matched):
                matched.append({"term": VOLCANIC_FIRE, "word": found.group(0), "at": span[0]})

    from .mineral_requests import read_requests
    minerals = read_requests(lowered)
    if minerals['matches']:
        consumed.extend(match.span() for match in re.finditer(r'\b(?:deposits?|veins?|lodes?|ores?|geodes?|rich)\b', lowered))
    for request in minerals['matches']:
        consumed.append(request['span'])
        if request.get('mineral'):
            says = f"an author-placed {request['word']} deposit at this region's centre, if it is land"
        else:
            says = f"rich author-placed {request['group']} deposits within this region's land"
        matched.append({'term': _term((request['word'],), kind='Mineral deposits', says=says),
                        'word': request['word'], 'at': request['span'][0]})

    matched.sort(key=lambda row: row["at"])
    terrain = next((row["term"]["terrain"] for row in matched
                    if row["term"]["terrain"]), "")
    # A crater is the landform itself: "a volcanic caldera" is a caldera,
    # not volcanic country raised round one.
    crater = next((row["term"]["terrain"] for row in matched
                   if row["term"]["terrain"] in CRATER_KINDS), "")
    if crater and terrain in ("raise", "rough", "lower"):
        terrain = crater
    bearing: Optional[float] = None
    if terrain in _DIRECTED:
        phrases = sorted(((word, degrees, says) for words, degrees, says in DIRECTIONS
                          for word in words), key=lambda row: len(row[0]), reverse=True)
        for word, degrees, says in phrases:
            span = _find(word, lowered, consumed)
            if span is not None:
                consumed.append(span)
                matched.append({"term": _term((word,), says=says), "word": word,
                                "at": span[0]})
                matched.sort(key=lambda row: row["at"])
                bearing = degrees
                break
    blend_km: Optional[float] = None
    if terrain == "protect":
        for found in _SOFT_EDGE.finditer(lowered):
            span = found.span()
            if any(start < span[1] and span[0] < end for start, end in consumed):
                continue
            width = found.group("before") or found.group("after") or found.group("over")
            blend_km = max(10.0, min(500.0, float(width))) if width else SOFT_EDGE_KM
            consumed.append(span)
            matched.append({"term": _term((found.group(0),), says=f"with a soft edge {blend_km:.0f} km wide"),
                            "word": found.group(0), "at": span[0]})
            matched.sort(key=lambda row: row["at"])
            break
    built_island = any(row["term"].get("built_island") for row in matched)
    height_m: Optional[float] = None
    if built_island:
        height_m = _read_island_words(lowered, matched, consumed)
    wall = next((row["term"]["wall"] for row in matched if row["term"].get("wall")), "")
    # A walled city or town is built ground with its wall round it: the
    # owner asked that "a walled stone city" draw the wall as well.
    # The words are one term with "stone city", so read them from the text.
    walled = not wall and any(_find(word, lowered, rejected) is not None
                              for word in WALLED_PLACE_WORDS)
    if walled:
        wall = "great_wall"
    # One ground per region. A named colour beats plain "sand", so "white
    # sand dunes" is a white desert, not a golden one.
    surfaces = [row["term"]["surface"] for row in matched if row["term"]["surface"]]
    surface = next((key for key in surfaces if key != "golden"),
                   surfaces[0] if surfaces else "")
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

    climate = next((row["term"]["climate"] for row in matched
                    if row["term"]["climate"]), "")
    # The first named thing is what the region is called; later ones colour
    # it. An author who writes "a volcanic island with caves" is describing
    # volcanic country, not a cave system. A sand named first in a desert is
    # the kind of desert: "white sand desert" is a white sand desert.
    first = next((row["term"] for row in matched if row["term"]["kind"]), None)
    kind = first["kind"] if first else ""
    if first is not None and first["surface"] and surface and climate == "desert":
        kind = DESERT_KIND[surface]
    # One wetland per region, the first named: "a boggy moor" is a bog.
    wetland = next((row["term"]["wetland"] for row in matched
                    if row["term"]["wetland"]), "")
    if not kind and wetland:
        kind = WETLAND_KIND[wetland]
    return {
        "text": str(text or "").strip(),
        "understood": [_understood(row, surface, terrain) for row in matched],
        "unread": unread,
        "kind": kind,
        "fantasy": next((row["term"]["fantasy"] for row in matched
                         if row["term"]["fantasy"]), ""),
        "terrain": terrain,
        # Which way a strait or lowland drawn as a circle runs; None when the
        # words did not say (a rectangle follows its own long side).
        "bearing_deg": bearing,
        # How wide a kept area's soft edge is; None for a hard edge.
        "blend_km": blend_km,
        "climate": climate,
        "hydrology": next((row["term"]["hydrology"] for row in matched
                           if row["term"]["hydrology"]), ""),
        "vegetation": next((row["term"]["vegetation"] for row in matched
                            if row["term"]["vegetation"]), ""),
        # What the ground is made of (a `desert_ground` material), or "".
        "surface": surface,
        # The wetland the ground becomes (`world.biomes.WETLAND_WISHES`), or "".
        "wetland": wetland,
        # Whether the words ask for a delta at the main river's mouth.
        "delta": any(row["term"].get("delta") for row in matched),
        "minerals": minerals['minerals'],
        "mineral_groups": minerals['groups'],
        "mineral_rich": minerals['rich'],
        # Whether adding the region makes its shape a built island, at what
        # height (None: the tool's default), and the kind of wall it draws.
        "built_island": built_island,
        "built_island_height_m": height_m,
        "wall": wall,
        "walled_place": walled,
    }


#: "6 m", "raised 10 metres", "standing 20 ft above the sea": a built
#: island's height, read only when the words asked for one.
_ISLAND_HEIGHT = re.compile(
    r"(?:(?:raised|standing|stands|rising|set|built)\s+(?:up\s+)?(?:to\s+|at\s+)?)?"
    r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>m|metres?|meters?|ft|feet|foot)(?![a-z])"
    r"(?:\s+(?:high|tall|up|above\s+(?:the\s+)?(?:sea(?:\s+level)?|water|waves)))?")
_FOOT_M = 0.3048


def _read_island_words(lowered: str, matched: List[Dict[str, Any]],
                       consumed: List[Tuple[int, int]]) -> Optional[float]:
    """Read what a built island's words say of it: its stone and sea wall
    (the island's own, not a second wall) and its height, or None for the
    tool's default. Rows are added to ``matched`` and spans to ``consumed``."""
    from .built_islands import MAX_HEIGHT_M, MIN_HEIGHT_M
    for row in list(matched):
        if row["term"].get("wall") and row["word"] in BUILT_ISLAND_QUALIFIERS:
            # Read again below as the island's own wall, with its words.
            matched.remove(row)
            consumed.remove((row["at"], row["at"] + len(row["word"])))
    for word in sorted(BUILT_ISLAND_QUALIFIERS, key=len, reverse=True):
        span = _find(word, lowered, consumed)
        while span is not None:
            consumed.append(span)
            matched.append({"term": _term((word,), says=""), "word": word, "at": span[0]})
            span = _find(word, lowered, consumed)
    height = None
    for found in _ISLAND_HEIGHT.finditer(lowered):
        span = found.span()
        if any(start < span[1] and span[0] < end for start, end in consumed):
            continue
        value = float(found.group("value"))
        if found.group("unit") in ("ft", "feet", "foot"):
            value *= _FOOT_M
        height = round(max(MIN_HEIGHT_M, min(MAX_HEIGHT_M, value)), 1)
        says = f"standing {height:g} m above the sea"
        if abs(height - value) > 0.05:
            says = (f"{value:g} m read as {height:g} m: a built island stands "
                    f"{MIN_HEIGHT_M:g} to {MAX_HEIGHT_M:g} m above the sea")
        consumed.append(span)
        matched.append({"term": _term((found.group(0),), says=says),
                        "word": found.group(0), "at": span[0]})
        break
    matched.sort(key=lambda row: row["at"])
    return height


def _understood(row: Mapping[str, Any], surface: str, terrain: str) -> Dict[str, Any]:
    term = row["term"]
    out = {"word": row["word"], "kind": term["kind"],
           "fantasy": term["fantasy"], "terrain": term["terrain"],
           "climate": term["climate"], "hydrology": term["hydrology"],
           "vegetation": term["vegetation"], "says": term["says"]}
    if term["terrain"] and term["terrain"] != terrain:
        # One shape receives one terrain instruction, the first named. Do
        # not promise a lake beside hills when only the hills will be shaped.
        out["says"] = (f"{term['kind'] or row['word']} also named, but only the "
                       "first terrain instruction shapes this region; draw "
                       "another region for this ground change")
        if term["wetland"]:
            out["says"] += "; the wetland request still applies where the climate permits"
    if term["wetland"]:
        # Only a wetland word carries the key, so every other region reads
        # (and is saved) exactly as it did.
        out["wetland"] = term["wetland"]
    if term["surface"]:
        # Only a ground word carries the key, so a region described without
        # one reads (and is saved) exactly as it always was.
        from .desert_ground import reading_example
        out["surface"] = term["surface"]
        if term["surface"] == "golden" and surface != "golden":
            # Plain "dunes" beside a named colour: the dunes are that colour,
            # and all the word still does is make the country a desert.
            out["says"] = ("dunes, in a desert far drier than the land around it"
                           if term["climate"] else "")
        elif term["surface"] != surface:
            from .desert_ground import BY_KEY
            out["says"] = (f"{BY_KEY[term['surface']].label.lower()} as well, but a "
                           "region has one ground and the first named is kept; "
                           "draw a second region for this one")
        else:
            out["says"] = f"{term['says']} ({reading_example(surface)})"
    return out


def explain(reading: Mapping[str, Any],
            region: Optional[Mapping[str, Any]] = None) -> str:
    """One sentence an author can check the reading against.

    With the drawn shape, it also says when the shape changes what the words
    can do: a strait needs a direction, and a circle has no long side.
    """
    understood = list(reading.get("understood") or [])
    unread = list(reading.get("unread") or [])
    if not understood:
        said = "Nothing here names something CartoVox can place, so this "\
               "stays as written."
    else:
        parts = [row["says"] for row in understood if row.get("says")]
        said = "Read as " + "; ".join(dict.fromkeys(parts)) + "."
    if (region is not None and region.get("shape", "circle") == "circle"
            and reading.get("terrain") == "strait"
            and reading.get("bearing_deg") is None):
        said += (" A circle has no long side to follow, so the sea is cut as a "
                 "round sound. Say which way it runs (north to south, east to "
                 "west) or draw a long rectangle to cut a channel.")
    if reading.get("surface") and reading.get("climate") != "desert":
        said += (" The sand shows on open, dry ground inside the shape; forest "
                 "and grassland there stay as they are.")
    if region is not None:
        terrain = reading.get("terrain")
        if terrain and terrain != "protect" and "terrain_strength" in region:
            said += f" Ground changes use {region['terrain_strength'] * 100:g}% of the described effect; climate and landmarks keep their own requests."
        scaled = "terrain_amount_m" in region or region.get("terrain_strength", 1.0) != 1.0
        shape = normalise_region(region) if scaled else None
        guided = _guide_operation(shape, reading) if shape is not None else None
        if guided is not None:
            target = (float(region.get("terrain_amount_m", 0.0)) if "terrain_amount_m" in region
                      else None)
            built = guided['strokes'][0]['strength'].replace('high', 'high peaks')
            if target is not None:
                said += f" The plates build the strength nearest {target * float(region.get('terrain_strength', 1.0)):g} m: {built}."
            else:
                said += f" The plates build them as {built}."
        elif shape is not None and _guide_operation(
                {key: value for key, value in shape.items()
                 if key not in {"terrain_strength", "terrain_amount_m"}}, reading) is not None:
            said += " That is too low for the plates to build a range, so the ground is raised as a gentle rise instead."
        elif terrain in {"raise", "lower", "rough", "hills", "lake", "deep_lake"} and "terrain_amount_m" in region:
            said += f" Relief or basin cutting uses {region['terrain_amount_m']:g} m before strength and edge falloff."
        if terrain in _SHAPED - {"protect"} and "terrain_hardness" in region:
            said += f" The ground brush uses {region['terrain_hardness'] * 100:g}% edge hardness."
        if terrain == "strait" and region.get("shape") == "circle" and "terrain_bearing_deg" in region:
            said += f" The channel runs on bearing {region['terrain_bearing_deg']:g}° clockwise from north."
        if terrain == "protect" and "protection_blend_km" in region:
            said += f" Kept ground has a {region['protection_blend_km']:g} km soft edge."
    if unread:
        shown = ", ".join(unread[:8])
        more = "" if len(unread) <= 8 else f", and {len(unread) - 8} more"
        said += (f" Kept as written, not acted on: {shown}{more}.")
    return said


def normalise_region(region: Mapping[str, Any], index: int = 0) -> Optional[Dict[str, Any]]:
    """One saved described region, or None when it does not describe a place."""
    if not isinstance(region, Mapping):
        return None
    shape = str(region.get("shape") or "circle").lower()
    if shape not in SHAPES:
        return None
    try:
        lat = float(region.get("lat"))
        lon = float(region.get("lon"))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None

    out: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "id": str(region.get("id") or f"region_{index + 1}"),
        "enabled": bool(region.get("enabled", True)),
        "shape": shape,
        "lat": lat,
        "lon": lon,
        "text": str(region.get("text") or "").strip(),
        "name": str(region.get("name") or "").strip(),
    }
    if shape == "circle":
        try:
            radius = float(region.get("radius_km") or 0.0)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(radius) or radius <= 0:
            return None
        out["radius_km"] = radius
    elif shape == "polygon":
        # The corners are the shape; its centre and spans are its bounding
        # box, which is what every word that is not "keep this ground" reads.
        from .terrain_protection import protection_polygon
        points = region.get("points")
        if not isinstance(points, list) or not 3 <= len(points) <= MAX_POLYGON_POINTS:
            return None
        try:
            corners = protection_polygon({"polygon": points})
        except ValueError:
            return None
        lats = [lat for lat, _ in corners]
        lons = [lon for _, lon in corners]
        out["points"] = [{"lat": round(float(p["lat"]), 6), "lon": round(float(p["lon"]), 6)} for p in points]
        out["lat"] = (min(lats) + max(lats)) / 2.0
        out["lon"] = _wrap((min(lons) + max(lons)) / 2.0)
        out["lat_span_deg"] = max(lats) - min(lats)
        out["lon_span_deg"] = max(lons) - min(lons)
        if out["lat_span_deg"] <= 0 or out["lon_span_deg"] <= 0:
            return None
    else:
        try:
            out["lat_span_deg"] = abs(float(region.get("lat_span_deg") or 0.0))
            out["lon_span_deg"] = abs(float(region.get("lon_span_deg") or 0.0))
        except (TypeError, ValueError):
            return None
        if out["lat_span_deg"] <= 0 or out["lon_span_deg"] <= 0:
            return None
    planet = _planet_radius(region.get("planet_radius_km"))
    if planet:
        out["planet_radius_km"] = planet
    if region.get("baked_terrain"):
        out["baked_terrain"] = str(region["baked_terrain"])
    for field, (low, high) in TERRAIN_CONTROLS.items():
        raw = region.get(field)
        if raw is None or raw == "" or isinstance(raw, bool):
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(value):
            out[field] = max(low, min(high, value))
    from .region_effects import normalise as normalise_effects
    effects=normalise_effects(region.get('effects'))
    if effects: out['effects']=effects
    # A drawn region this brief belongs to. Kept only when it names one;
    # a brief saved before the link existed has no such field.
    link = region.get("own_region")
    if isinstance(link, str) and re.fullmatch(r"own_\d{4,6}", link):
        out["own_region"] = link
    return out


def _planet_radius(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        radius = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return radius if math.isfinite(radius) and 1.0 <= radius <= 1e6 else None


def on_planet(region: Mapping[str, Any], radius_km: float) -> Dict[str, Any]:
    """The region as one described on a globe of ``radius_km``: its degrees
    are that globe's. A region saved before regions said their planet has no
    ``planet_radius_km`` and is measured as it was built, on an Earth, so a
    saved world's described ground stays where it is when it is rebuilt."""
    return {**region, "planet_radius_km": float(radius_km)}


def read_region(region: Mapping[str, Any]) -> Dict[str, Any]:
    """Read prose with the area's explicit controls taking precedence."""
    reading = read_description(region["text"])
    from .region_effects import apply as apply_effects
    apply_effects(reading,region.get('effects'))
    if reading["terrain"] == "strait" and region.get("shape") == "circle" and "terrain_bearing_deg" in region:
        reading["bearing_deg"] = region["terrain_bearing_deg"]
        direction_words = {word for words, _degrees, _says in DIRECTIONS for word in words}
        for row in reading["understood"]:
            if row["word"] in direction_words:
                row["says"] = "direction supplied by the area's channel bearing control"
    if reading["terrain"] == "protect" and "protection_blend_km" in region:
        reading["blend_km"] = region["protection_blend_km"]
        for row in reading["understood"]:
            if _SOFT_EDGE.fullmatch(row["word"]):
                row["says"] = "edge width supplied by the area's kept-ground control"
    return reading


def region_mask(grid, region: Mapping[str, Any]) -> np.ndarray:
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
    lat = float(region["lat"])
    lon = float(region["lon"])

    if region.get("shape") == "polygon":
        from .terrain_protection import polygon_mask, protection_polygon
        return polygon_mask(grid, protection_polygon({"polygon": region["points"]}))

    if region.get("shape") == "rect":
        half_lat = float(region["lat_span_deg"]) / 2.0
        half_lon = float(region["lon_span_deg"]) / 2.0
        # Longitude wraps; a rectangle drawn over the seam is still one box.
        delta_lon = np.abs(((lon2d - lon + 180.0) % 360.0) - 180.0)
        return (np.abs(lat2d - lat) <= half_lat) & (delta_lon <= half_lon)

    radius_km = float(region["radius_km"])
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


def terrain_operations(regions: Iterable[Mapping[str, Any]], *,
                       mountain_guide: bool = True) -> List[Dict[str, Any]]:
    """The elevation edits a set of described regions implies.

    Written as ordinary sculpt operations so they re-apply on regeneration
    like any other author edit, and so an author can see what their sentence
    did to the ground beside the edits they made by hand. Mountains and hills
    are a mountain guide's marks (:func:`_guide_operation`), which the plates
    build; ``mountain_guide=False`` asks for the brushes that stamp them
    instead, for ground a guide cannot build on (an import whose map gives
    its own heights) and for previews drawn before any plates exist.
    """
    out: List[Dict[str, Any]] = []
    for index, raw in enumerate(regions or ()):
        region = normalise_region(raw, index)
        if region is None or not region["enabled"]:
            continue
        from .terrain_snapshot import baked
        if baked(region):
            continue
        reading = read_region(region)
        factor = region.get("terrain_strength", 1.0)
        if factor == 0 and reading["terrain"] != "protect":
            continue
        guided = _guide_operation(region, reading) if mountain_guide else None
        if guided is not None:
            out.append(guided)
            continue
        if reading["terrain"] in _SHAPED:
            operations = _shaped_operations(region, reading)
            for operation in operations:
                if operation["mode"] == "protect":
                    continue
                operation["strength"] *= factor
                if "terrain_amount_m" in region and "delta_m" in operation:
                    operation["delta_m"] = math.copysign(region["terrain_amount_m"], operation["delta_m"])
                if "terrain_hardness" in region:
                    operation["hardness"] = region["terrain_hardness"]
            out.extend(operations)
            continue
        if reading["terrain"] in CRATER_KINDS:
            out.append(_crater_operation(region, reading["terrain"]))
            continue
        recipe = _TERRAIN_OPERATIONS.get(reading["terrain"])
        if not recipe:
            continue
        radius = region.get("radius_km")
        if radius is None:
            # A rectangle's terrain effect is applied over a circle that fits
            # inside it: the brush is radial, and overshooting the corners
            # would move ground the author did not draw over.
            span_km = min(
                float(region["lat_span_deg"]) * _degree_km(region),
                float(region["lon_span_deg"]) * _degree_km(region)
                * max(0.08, math.cos(math.radians(region["lat"]))))
            radius = max(10.0, span_km / 2.0)
        operation = {
            "id": f"edit_region_{region['id']}",
            "lat": region["lat"], "lon": region["lon"],
            "radius_km": float(radius),
            "enabled": True,
            "domain": "terrain", "action": "reshape",
            "from_region_brief": region["id"],
        }
        operation.update(recipe)
        # The radial delta tools apply their amount directly (not their
        # strength); scaling the amount also avoids their minimum strength.
        if "terrain_amount_m" in region or factor != 1:
            amount = region.get("terrain_amount_m", operation.get("delta_m", 1500.0))
            operation["delta_m"] = math.copysign(abs(amount) * factor, operation.get("delta_m", 1500.0))
        out.append(operation)
    return out


#: The terrain words a mountain guide builds (world/mountain_guide.py), by the
#: kind of term that named them, and the strength it builds them at. "Peaks"
#: asks for the guide's high peaks.
GUIDED_KINDS = {"Highland": "mountains", "Hills": "hills"}
#: The same, for the Ground shape menu's choices (world/region_effects.py).
GUIDED_TERRAINS = {"raise": "mountains", "hills": "hills"}
GUIDED_HIGH_WORDS = frozenset({"peaks"})


def _guide_operation(region: Mapping[str, Any],
                     reading: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """A region's mountains or hills as a mountain guide record: one stroke
    along the shape's long side, as wide as the shape, that the plates build
    as a belt of ranges, foothills and valleys rather than a stamped dome.

    The record says the generator's own ranges stand: a sentence about one
    region is not a request to lower every other range (only the author's own
    guide asks that). An explicit height picks the nearest strength.
    """
    first = next((row for row in reading.get("understood", []) if row.get("terrain")), {})
    if "terrain" in (reading.get("effect_overrides") or {}):
        # A Ground shape menu choice builds as its word does (Raise ground as
        # "mountains"), and a choice of anything else keeps the plates out
        # whatever the description says.
        strength = GUIDED_TERRAINS.get(str(reading.get("terrain") or ""))
    else:
        strength = GUIDED_KINDS.get(str(first.get("kind") or ""))
        if reading.get("terrain") != first.get("terrain"):
            strength = None
    if strength is None:
        return None
    from .mountain_guide import LEVELS, UPLIFT_M, WIDTH_KM
    if strength == "mountains" and first.get("word") in GUIDED_HIGH_WORDS:
        strength = "high"
    factor = float(region.get("terrain_strength", 1.0))
    if "terrain_amount_m" in region or factor != 1.0:
        # An explicit height, scaled by the region's ground-change strength,
        # picks the nearest strength the plates build. Too little to reach
        # even hills is not a range: the stamped brushes carry it instead.
        amount = float(region.get("terrain_amount_m", UPLIFT_M[LEVELS[strength]])) * factor
        nearest = min(range(len(UPLIFT_M)), key=lambda level: abs(UPLIFT_M[level] - amount))
        if nearest == 0:
            return None
        strength = next(key for key, level in LEVELS.items() if level == nearest)
    path, half_width = _axis(region, None, 1.0)
    width = max(WIDTH_KM[0], min(WIDTH_KM[1], 2.0 * half_width))
    stroke = {"points": [{"lat": round(lat, 6), "lon": round(lon, 6)} for lat, lon in path],
              "width_km": round(width, 3), "strength": strength}
    if region.get("shape") == "polygon":
        # A drawn polygon is marked exactly, concave corners and all.
        stroke.update(points=[dict(point) for point in region["points"]], fill="polygon")
    return {"id": f"edit_region_{region['id']}", "enabled": True,
            "domain": "terrain", "action": "reshape", "from_region_brief": region["id"],
            "mode": "mountain_guide", "own_ranges": True, "strokes": [stroke],
            "lat": float(region["lat"]), "lon": _wrap(float(region["lon"]))}


#: The crater words' terrains and the Crater tool's kind each places
#: (world/craters.py); a crater lake is a caldera that keeps its lake.
CRATER_KINDS = {"crater_lake": "caldera", "caldera": "caldera", "maar": "maar",
                "crater": "impact"}


def _crater_operation(region: Mapping[str, Any], terrain: str) -> Dict[str, Any]:
    """The Crater tool's record for a region: its rim on the region's own
    edge (a rectangle's inscribed circle), at the region's centre."""
    from .craters import REACH
    radius = region.get("radius_km")
    if radius is None:
        radius = max(5.0, min(float(region["lat_span_deg"]) * _degree_km(region),
                              float(region["lon_span_deg"]) * _degree_km(region)
                              * max(0.08, math.cos(math.radians(region["lat"])))) / 2.0)
    lat, lon = float(region["lat"]), _wrap(float(region["lon"]))
    return {"id": f"edit_region_{region['id']}", "enabled": True, "domain": "terrain",
            "action": "reshape", "from_region_brief": region["id"],
            "mode": "stroke", "tool": "crater", "crater_kind": CRATER_KINDS[terrain],
            "keep_lake": terrain == "crater_lake",
            "radius_km": max(5.0, min(1500.0, float(radius) * REACH)),
            "path": [{"lat": round(lat, 6), "lon": round(lon, 6)}], "lat": lat, "lon": lon}


#: Terrain words that follow the drawn shape rather than a round brush. A
#: strait and a lowland are painted strokes (``world.sculpt_stroke``) along
#: the shape's long side, so a thin rectangle over an isthmus cuts a channel
#: the length of the rectangle instead of a round hole in its middle. Kept
#: ground is a row of terrain-scope protections covering the shape: what is
#: there now is restored after every edit and through glaciation and rivers.
_SHAPED = frozenset({"strait", "lowland", "protect", "hills", "lake", "deep_lake"})
#: Ground distance per degree of latitude on an Earth, as the rest of this
#: module reads a rectangle drawn in degrees (:func:`_degree_km` on the
#: region's own planet).
KM_PER_DEGREE = 111.0
#: A strait is sea at shelf depth: navigable, and no deeper than the shelf
#: around most coasts, so it does not read as an ocean trench.
STRAIT_FLOOR_M = -200.0
#: A lowland is brought down toward this height and never below sea level.
LOWLAND_M = 80.0
#: Authoring amounts, in metres, using the existing sculpt tools. They are
#: changes to the ground, not promises of absolute relief or lake depth.
#: A basin stays above sea level, so inland water is settled by hydrology
#: instead of being misclassified as a new ocean.
HILL_RELIEF_M = 250.0
LAKE_CUT_M = 400.0
DEEP_LAKE_CUT_M = 1200.0
#: Protection discs are 10-800 km across (``terrain_protection``); a long
#: thin coast is covered by a row of them, at most this many.
MAX_PROTECTION_DISCS = 24
#: Segments in a derived stroke's path (the engine takes up to 1,500 points).
STROKE_NODES = 400


def _wrap(lon: float) -> float:
    return ((lon + 180.0) % 360.0) - 180.0


def _degree_km(region: Mapping[str, Any]) -> float:
    """A degree of latitude, in km, on the planet the region was described on."""
    return KM_PER_DEGREE * (float(region.get("planet_radius_km") or 6371.0) / 6371.0)


def _destination(lat: float, lon: float, bearing_deg: float, distance_km: float,
                 degree_km: float = KM_PER_DEGREE) -> Tuple[float, float]:
    """The point ``distance_km`` along ``bearing_deg`` on a sphere."""
    radius = degree_km * 180.0 / math.pi
    angle = distance_km / radius
    phi, lam, theta = math.radians(lat), math.radians(lon), math.radians(bearing_deg)
    phi2 = math.asin(max(-1.0, min(1.0, math.sin(phi) * math.cos(angle)
                                   + math.cos(phi) * math.sin(angle) * math.cos(theta))))
    lam2 = lam + math.atan2(math.sin(theta) * math.sin(angle) * math.cos(phi),
                            math.cos(angle) - math.sin(phi) * math.sin(phi2))
    return math.degrees(phi2), _wrap(math.degrees(lam2))


def _axis(region: Mapping[str, Any], bearing: Optional[float],
          width_share: float) -> Tuple[List[Tuple[float, float]], float]:
    """A path along the shape's long side and the half-width around it.

    A rectangle runs along its longer side, with the ends pulled in by the
    half-width so the stroke's rounded caps stay inside what was drawn. A
    circle runs along ``bearing`` when the words gave one, as a band
    ``width_share`` of its radius wide; without one it is the whole disc.
    """
    lat, lon = float(region["lat"]), float(region["lon"])
    if region.get("shape") in ("rect", "polygon"):
        lat_km = float(region["lat_span_deg"]) * _degree_km(region)
        lon_km = (float(region["lon_span_deg"]) * _degree_km(region)
                  * max(0.08, math.cos(math.radians(lat))))
        along, across = (lat_km, lon_km) if lat_km >= lon_km else (lon_km, lat_km)
        heading = 0.0 if lat_km >= lon_km else 90.0
        half_width = across / 2.0
        reach = along / 2.0 - half_width
    else:
        radius = float(region["radius_km"])
        if bearing is None:
            return [(lat, _wrap(lon))], radius
        heading = bearing
        half_width = radius * width_share
        reach = radius - half_width
    if reach <= 0.0:
        return [(lat, _wrap(lon))], half_width
    start = _destination(lat, lon, heading + 180.0, reach, _degree_km(region))
    end = _destination(lat, lon, heading, reach, _degree_km(region))
    # The stroke engine measures each segment against its chord, which is
    # exact only for the short segments a hand draws; a long two-point path
    # bows the band off its line by degrees. Sample it the way a hand would.
    length = 2.0 * reach
    count = min(STROKE_NODES, max(1, math.ceil(length / max(10.0, half_width * 0.5))))
    bearing = _bearing(*start, *end)
    return ([_destination(*start, bearing, length * i / count, _degree_km(region))
             for i in range(count + 1)], half_width)


def brush_for(reading: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The paint tool a description's ground words make on a continent or
    region map (Describe in its Sculpt panel, web/continent-sculpt.js): one
    dab of the map's own brush over the area, measured on its fine cells
    and folded into the world as its strokes are, with the amounts the World
    map's described regions shape the ground by. None where the words name
    no ground to paint (climate, life or story alone, or a kept coast).
    Each names the ``terrain`` it paints."""
    terrain = str(reading.get("terrain") or "")
    if terrain in CRATER_KINDS:
        return {"tool": "crater", "crater_kind": CRATER_KINDS[terrain],
                "keep_lake": terrain == "crater_lake", "terrain": terrain}
    brushes = {
        "raise": {"tool": "mountains", "delta_m": _TERRAIN_OPERATIONS["raise"]["delta_m"],
                  "strength": _TERRAIN_OPERATIONS["raise"]["strength"]},
        "lower": {"tool": "lower", "delta_m": -_TERRAIN_OPERATIONS["lower"]["delta_m"],
                  "strength": _TERRAIN_OPERATIONS["lower"]["strength"]},
        "rough": {"tool": "weather", "strength": _TERRAIN_OPERATIONS["rough"]["strength"]},
        "hills": {"tool": "raise", "delta_m": HILL_RELIEF_M, "strength": 0.75},
        "lowland": {"tool": "flatten", "target_m": LOWLAND_M, "strength": 0.75},
        "strait": {"tool": "flatten", "target_m": STRAIT_FLOOR_M, "strength": 1.0},
        "lake": {"tool": "lower", "delta_m": LAKE_CUT_M, "strength": 0.75},
        "deep_lake": {"tool": "lower", "delta_m": DEEP_LAKE_CUT_M, "strength": 0.75},
    }
    brush = brushes.get(terrain)
    return dict(brush, terrain=terrain) if brush else None


def brushes_for(reading: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every paint tool a description's ground words make on a continent or
    region map, in the order they were written (:func:`brush_for` each): a
    dab of the map's own brush is cheap, so "volcanic hills round a lake"
    raises the volcanic ground, its hills and cuts its lake, where the World
    map's described region shapes its first only. A crater is the landform
    itself, so the volcanic or rough words it was read with paint nothing
    of their own."""
    first = str(reading.get("terrain") or "")
    terrains = [first] if first else []
    for row in reading.get("understood") or ():
        terrain = str(row.get("terrain") or "")
        if not terrain or terrain in terrains:
            continue
        if first in CRATER_KINDS and terrain in ("raise", "rough", "lower"):
            continue
        terrains.append(terrain)
    out = [brush_for({"terrain": terrain}) for terrain in terrains]
    return [brush for brush in out if brush]


def _shaped_operations(region: Mapping[str, Any],
                       reading: Mapping[str, Any]) -> List[Dict[str, Any]]:
    terrain = reading["terrain"]
    base = {"enabled": True, "domain": "terrain", "action": "reshape",
            "from_region_brief": region["id"]}
    if terrain == "protect" and reading.get("blend_km") is not None:
        base = dict(base, blend_km=float(reading["blend_km"]))
    if terrain == "protect" and region.get("shape") == "polygon":
        # A drawn area is kept exactly as drawn: one protection, its corners.
        return [dict(base, id=f"edit_region_{region['id']}", mode="protect",
                     protection_scope="terrain", polygon=[dict(p) for p in region["points"]],
                     lat=region["lat"], lon=region["lon"])]
    if terrain == "protect":
        path, half_width = _axis(region, None, 1.0)
        radius = max(10.0, min(800.0, half_width))
        if len(path) >= 2:
            (lat0, lon0), (lat1, lon1) = path[0], path[-1]
            length = _ground_km(lat0, lon0, lat1, lon1, _degree_km(region))
            count = min(MAX_PROTECTION_DISCS, max(2, math.ceil(length / radius) + 1))
            bearing = _bearing(lat0, lon0, lat1, lon1)
            centres = [_destination(lat0, lon0, bearing, length * i / (count - 1), _degree_km(region))
                       for i in range(count)]
        else:
            centres = path
        return [dict(base, id=f"edit_region_{region['id']}" + (f"_{i + 1}" if i else ""),
                     mode="protect", protection_scope="terrain",
                     lat=c_lat, lon=c_lon, radius_km=radius)
                for i, (c_lat, c_lon) in enumerate(centres)]

    strait = terrain == "strait"
    path, half_width = _axis(region, reading.get("bearing_deg"), 0.3 if strait else 1.0)
    radius = max(5.0, min(1500.0, half_width))
    centre_lat = sum(point[0] for point in path) / len(path)
    reach = max([_ground_km(centre_lat, float(region["lon"]), p_lat, p_lon, _degree_km(region))
                 for p_lat, p_lon in path] + [0.0])
    stroke = dict(
        base, id=f"edit_region_{region['id']}", mode="stroke",
        path=[{"lat": round(p_lat, 6), "lon": round(p_lon, 6)} for p_lat, p_lon in path],
        radius_km=radius, hardness=0.6, strength=1.0,
        # A footprint for the tools that read one: the stroke's centre and a
        # radius that encloses the whole capsule.
        lat=float(region["lat"]), lon=_wrap(float(region["lon"])))
    stroke["footprint_radius_km"] = reach + radius
    if strait:
        stroke.update(tool="sea", target_m=STRAIT_FLOOR_M, affect="all")
    elif terrain == "hills":
        stroke.update(tool="mountains", delta_m=HILL_RELIEF_M, affect="land",
                      keep_coast=True)
    elif terrain in {"lake", "deep_lake"}:
        stroke.update(tool="canyon", delta_m=(DEEP_LAKE_CUT_M
                      if terrain == "deep_lake" else LAKE_CUT_M),
                      affect="land", keep_coast=True)
    else:
        stroke.update(tool="flatten", target_m=LOWLAND_M, affect="land",
                      keep_coast=True, strength=0.95)
    first_terrain = next((row for row in reading.get("understood", [])
                          if row.get("terrain")), {})
    if (region.get("shape") == "polygon"
            and (terrain in {"hills", "lake", "deep_lake"}
                 or first_terrain.get("kind") == "Delta")):
        # New landform descriptions use the same exact filled shape as a
        # polygon brush, including concave corners and date-line wrapping.
        stroke.update(fill="polygon", path=[dict(p) for p in region["points"]])
    return [stroke]


def _ground_km(lat0: float, lon0: float, lat1: float, lon1: float,
               degree_km: float = KM_PER_DEGREE) -> float:
    radius = degree_km * 180.0 / math.pi
    phi0, phi1 = math.radians(lat0), math.radians(lat1)
    dphi = phi1 - phi0
    dlam = math.radians(_wrap(lon1 - lon0))
    a = math.sin(dphi / 2) ** 2 + math.cos(phi0) * math.cos(phi1) * math.sin(dlam / 2) ** 2
    return 2.0 * radius * math.asin(min(1.0, math.sqrt(a)))


def _bearing(lat0: float, lon0: float, lat1: float, lon1: float) -> float:
    phi0, phi1 = math.radians(lat0), math.radians(lat1)
    dlam = math.radians(_wrap(lon1 - lon0))
    return math.degrees(math.atan2(
        math.sin(dlam) * math.cos(phi1),
        math.cos(phi0) * math.sin(phi1) - math.sin(phi0) * math.cos(phi1) * math.cos(dlam)))


#: Corners round a drawn circle, for a built island or a wall: the most a
#: polygon dragged out from its centre has in the Sculptor.
CIRCLE_CORNERS = 64
#: A rectangle or a shape at least this many times longer than it is wide
#: is a wall along it, as a strait is cut along it; anything rounder is a
#: wall round its edge.
WALL_ALONG_RATIO = 4.0


def _outline(region: Mapping[str, Any]) -> List[Tuple[float, float]]:
    """The drawn shape's corners as (lat, lon): a polygon's own, a
    rectangle's four, and a circle's measured on the ground."""
    lat, lon = float(region["lat"]), float(region["lon"])
    if region.get("shape") == "polygon":
        return [(float(p["lat"]), float(p["lon"])) for p in region["points"]]
    if region.get("shape") == "rect":
        half_lat = float(region["lat_span_deg"]) / 2.0
        half_lon = float(region["lon_span_deg"]) / 2.0
        return [(max(-89.9, lat - half_lat), _wrap(lon - half_lon)),
                (max(-89.9, lat - half_lat), _wrap(lon + half_lon)),
                (min(89.9, lat + half_lat), _wrap(lon + half_lon)),
                (min(89.9, lat + half_lat), _wrap(lon - half_lon))]
    radius = float(region["radius_km"])
    return [_destination(lat, lon, 360.0 * k / CIRCLE_CORNERS, radius, _degree_km(region))
            for k in range(CIRCLE_CORNERS)]


def built_island_corners(region: Mapping[str, Any]) -> List[Dict[str, float]]:
    """The corners a built island over the drawn shape has: what the Built
    island tool would be given had the author drawn the shape with it."""
    return [{"lat": round(lat, 6), "lon": round(lon, 6)} for lat, lon in _outline(region)]


def wall_points(region: Mapping[str, Any], ring: bool = False) -> Tuple[List[List[float]], bool]:
    """The [lon, lat] points a wall over the drawn shape runs through, and
    whether it runs along the shape (True) rather than round its edge.

    A wall is a line and a region is an area, so the shape says which line:
    a long thin rectangle or shape is a wall down its middle, the long way,
    as the Great Wall is drawn; anything rounder is a wall round its edge,
    as a town's or a fortress's is."""
    if not ring and region.get("shape") in ("rect", "polygon"):
        lat, lon = float(region["lat"]), float(region["lon"])
        lat_span, lon_span = float(region["lat_span_deg"]), float(region["lon_span_deg"])
        lat_km = lat_span * _degree_km(region)
        lon_km = lon_span * _degree_km(region) * max(0.08, math.cos(math.radians(lat)))
        if max(lat_km, lon_km) >= WALL_ALONG_RATIO * min(lat_km, lon_km):
            if lat_km >= lon_km:
                ends = [[lon, lat - lat_span / 2.0], [lon, lat + lat_span / 2.0]]
            else:
                ends = [[_wrap(lon - lon_span / 2.0), lat], [_wrap(lon + lon_span / 2.0), lat]]
            return [[round(x, 4), round(y, 4)] for x, y in ends], True
    ring = [[round(lon, 4), round(lat, 4)] for lat, lon in _outline(region)]
    return ring + [list(ring[0])], False


def _other_requests(reading: Mapping[str, Any]) -> bool:
    """Whether a reading asks for anything besides its built island and
    wall, or keeps words as written: then the region is kept too."""
    if reading.get("unread"):
        return True
    for row in reading.get("understood") or []:
        if row.get("_addition"):
            continue
        if row.get("kind") == "Built ground" and reading.get("built_island"):
            continue
        if row.get("kind") or any(row.get(field) for field in (
                "fantasy", "terrain", "climate", "vegetation", "wetland", "surface")):
            return True
    return False


def additions(region: Mapping[str, Any], reading: Dict[str, Any]) -> Dict[str, Any]:
    """The edits of their own a described region's words add: a built
    island over the shape and a wall round or along it.

    Answered with the reading, so the Sculptor adds them through the Built
    island and Wall tools' own records, and says what each will be in the
    reading. ``keeps_region`` is whether the described region is saved as
    well, for words of the description those edits do not cover.
    """
    from .built_islands import DEFAULT_HEIGHT_M
    from .route_kinds import WALL_KIND_LABELS
    out: Dict[str, Any] = {"built_island_edit": None, "wall_edit": None, "keeps_region": True}
    if not reading.get("built_island") and not reading.get("wall"):
        return out
    island_words = set(BUILT_ISLAND_WORDS)
    wall_words = {word for _kind, words in WALL_WORDS for word in words}
    if reading.get("built_island"):
        height = reading.get("built_island_height_m")
        out["built_island_edit"] = {"corners": built_island_corners(region),
                               "height_m": height}
        shown = DEFAULT_HEIGHT_M if height is None else height
        island_says = (f"a built island: adding the region makes the shape a paved stone "
                       f"platform {shown:g} m above the sea behind a sheer wall, with no "
                       "beach, where no river rises and nothing grows; over land the "
                       "ground inside is levelled to that height. It is named and listed "
                       "in Edits, where it can be moved, resized or removed")
    if reading.get("wall"):
        points, along = wall_points(region, ring=bool(reading.get("walled_place")))
        out["wall_edit"] = {"points": points, "road_class": reading["wall"]}
        label = WALL_KIND_LABELS.get(reading["wall"], "Wall").lower()
        article = "an" if label[0] in "aeiou" else "a"
        wall_says = (f"{article} {label} {'along the length of' if along else 'round the edge of'} "
                     "the shape, added as a Wall edit of its own and named in the "
                     "world's old tongue unless you name it")
    for row in reading.get("understood") or []:
        if reading.get("built_island") and row.get("word") in island_words:
            row["says"] = island_says
            row["_addition"] = True
        elif reading.get("walled_place") and row.get("kind") == "Built ground":
            # The place stays built ground; its words also draw its wall.
            row["says"] = f"{row.get('says') or 'built ground'}, with {wall_says}"
        elif reading.get("wall") and row.get("word") in wall_words:
            row["says"] = wall_says
            row["_addition"] = True
        elif reading.get("built_island") and _ISLAND_HEIGHT.fullmatch(row.get("word") or ""):
            # The island's sentence gives its height; only a height out of
            # range keeps its own note.
            if "read as" not in row.get("says", ""):
                row["says"] = ""
            row["_addition"] = True
        elif reading.get("built_island") and not row.get("says"):
            row["_addition"] = True
    out["keeps_region"] = _other_requests(reading)
    for row in reading.get("understood") or []:
        row.pop("_addition", None)
    return out


def additions_sentence(found: Mapping[str, Any]) -> str:
    """What becomes of the region itself, beside the edits its words add."""
    if not found.get("built_island_edit") and not found.get("wall_edit"):
        return ""
    if found.get("keeps_region"):
        return (" The region is kept as well, over the same shape, for the rest of "
                "its words.")
    return " Nothing else here needs a described region, so none is kept."


def _enabled(regions: Iterable[Mapping[str, Any]]):
    for index, raw in enumerate(regions or ()):
        region = normalise_region(raw, index)
        if region is not None and region["enabled"]:
            yield region, read_region(region)


def climate_masks(grid, regions: Iterable[Mapping[str, Any]]):
    """Drawn shapes whose words name a climate, and that climate."""
    masks, climates = [], []
    for region, reading in _enabled(regions):
        if reading["climate"]:
            masks.append(region_mask(grid, region))
            climates.append(reading["climate"])
    return masks, climates


def sand_note(text: Any) -> Optional[str]:
    """What the World Brief says when a thesis names a desert's sand.

    A world-wide reading cannot tell which desert is the white one, so the
    answer points at the place where it can be said: a drawn region.
    """
    reading = read_description(text)
    named = [row["word"] for row in reading["understood"]
             if row.get("surface") and row["surface"] != "golden"]
    if not named:
        return None
    quoted = " and ".join(f"“{word}”" for word in dict.fromkeys(named[:2]))
    verb = "says" if len(dict.fromkeys(named[:2])) == 1 else "say"
    return (f"{quoted} {verb} what a desert is made of, and that is set place "
            "by place: draw the desert on the map in the Sculptor with "
            "Describe a region and say it there (“a white gypsum sand "
            "desert”, “a black volcanic sand desert”). Its colour on the map "
            "and how hot its ground gets by day and night follow.")


def ground_regions(regions: Iterable[Mapping[str, Any]]):
    """(region, material key) for every enabled region whose words name a ground."""
    for region, reading in _enabled(regions):
        if reading.get("surface"):
            yield region, reading["surface"]


def sealed_mask(grid, regions: Iterable[Mapping[str, Any]]) -> Optional[np.ndarray]:
    """Built-over ground, where hydrology lets no river rise; None if none."""
    sealed = None
    for region, reading in _enabled(regions):
        if reading["hydrology"] != "sealed":
            continue
        mask = region_mask(grid, region)
        sealed = mask if sealed is None else (sealed | mask)
    return sealed


def delta_requests(grid, regions: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Drawn shapes whose words ask for a delta: their id and cells.

    The hydrology builds one at the mouth of the largest river reaching the
    sea inside each (``Hydrology.find_deltas``), with the size threshold
    relaxed there, and the build reports whether it could.
    """
    return [{"id": region["id"], "mask": region_mask(grid, region)}
            for region, reading in _enabled(regions) if reading.get("delta")]


def delta_sentence(outcome: Optional[Mapping[str, Any]]) -> str:
    """What became of a region's delta, for its reading."""
    if not outcome:
        return ""
    if outcome.get("built"):
        return (" A delta was built at the mouth of the main river here: about "
                f"{float(outcome.get('area_km2') or 0.0):,.0f} km² of new low ground.")
    return (" No delta was built: "
            f"{outcome.get('reason') or 'nothing here could build one'}.")


def woodland_field(grid, regions: Iterable[Mapping[str, Any]]) -> Optional[np.ndarray]:
    """Where drawn regions ask for forest or open country; None if nowhere.

    A per-cell multiplier on `forest_cover` (1 outside every such region).
    Where regions overlap, the later one wins, as a later brush stroke would.
    """
    field = None
    for region, reading in _enabled(regions):
        factor = WOODLAND_MULTIPLIER.get(reading.get("vegetation") or "")
        if factor is None:
            continue
        if field is None:
            field = np.ones(grid.lat2d.shape, dtype=float)
        field[region_mask(grid, region)] = factor
    return field


def wetland_field(grid, regions: Iterable[Mapping[str, Any]]) -> Optional[np.ndarray]:
    """Where drawn regions ask for a wetland; None if nowhere.

    Codes into `world.biomes.WETLAND_WISHES` (0 outside every such region),
    read by `world.biomes.classify`. Where regions overlap, the later one
    wins, as a later brush stroke would.
    """
    from .biomes import WETLAND_WISHES
    field = None
    for region, reading in _enabled(regions):
        wish = reading.get("wetland") or ""
        if wish not in WETLAND_WISHES:
            continue
        if field is None:
            field = np.zeros(grid.lat2d.shape, dtype=np.int8)
        field[region_mask(grid, region)] = WETLAND_WISHES.index(wish) + 1
    return field


def describe_regions(grid, regions: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Author-drawn regions, in the shape the fantasy layer already paints.

    The same record a story pin makes, so a described region is a place on
    the map, a page in the Compendium and an entry in the gazetteer without any of
    those having to learn what a described region is.
    """
    out: List[Dict[str, Any]] = []
    for index, raw in enumerate(regions or ()):
        region = normalise_region(raw, index)
        if region is None or not region["enabled"]:
            continue
        if not region["text"] and not region["name"]:
            continue
        reading = read_region(region)
        mask = region_mask(grid, region)
        if not mask.any():
            continue
        kind = reading["kind"] or "Author's region"
        entry: Dict[str, Any] = {
            "name": region["name"] or kind,
            "kind": kind,
            "lat": region["lat"],
            "lon": region["lon"],
            "area_km2": _area_km2(grid, mask),
            "why": "an author drew this and said what belongs here",
            "custom_lore": region["text"],
            "region_brief": {
                "id": region["id"],
                "shape": region["shape"],
                "understood": reading["understood"],
                "unread": reading["unread"],
                "reading": explain(reading, region),
            },
        }
        fantasy = reading["fantasy"]
        if fantasy and fantasy in FANTASY_INDEX:
            entry["fantasy_key"] = fantasy
            entry["fantasy_id"] = FANTASY_INDEX[fantasy]
        # A region is a place of magic when its words asked for one; a delta
        # or a stretch of marsh is a landmark, as a story pin is.
        entry["magical"] = "fantasy_key" in entry
        out.append(entry)
    return out


def pin_place(pin: Mapping[str, Any]) -> Dict[str, Any]:
    """A story pin as a place the fantasy layer marks, in the shape
    :func:`describe_regions` gives a described region: a place on the map, a
    page in the Compendium and an entry in the gazetteer, its description
    as its lore. A place described on a continent or region map (Describe
    in its Sculpt panel, ``described``) whose words named a kind of magic
    is a place of power of that kind, as a World map described region is."""
    entry: Dict[str, Any] = {
        "name": pin.get("name", "Custom POI"),
        "kind": pin.get("kind") or "Landmark",
        "lat": float(pin.get("lat", 0.0)),
        "lon": float(pin.get("lon", 0.0)),
        # The size the map draws and labels a pin at. Only a size the author
        # gave is the site's own; the rest is drawing.
        "area_km2": float(pin.get("area_km2", 150000)),
        "area_set": "area_km2" in pin,
        # An observatory is a landmark, not a place of power, unless the
        # author says it is a place of magic.
        "magical": bool(pin.get("magical")),
        "why": ("an author described this place and said what belongs here"
                if pin.get("described") else "an author-placed story pin"),
        "custom_lore": pin.get("description", ""),
    }
    fantasy = str(pin.get("fantasy_key") or "")
    if fantasy in FANTASY_INDEX:
        entry["fantasy_key"] = fantasy
        entry["fantasy_id"] = FANTASY_INDEX[fantasy]
        entry["magical"] = True
    return entry


def paint_fantasy(grid, fantasy_id: np.ndarray,
                  regions: Iterable[Mapping[str, Any]],
                  land: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Colour the map where a described region named a kind the map already paints.

    Marine kinds are left to the water and land kinds to the land, so a
    circle dropped over a coastline does not paint a firelands across the
    sea it happens to overlap.
    """
    from .fantasy import FANTASY_TYPES

    marine = {key: bool(is_marine) for key, _n, _c, is_marine in FANTASY_TYPES}
    painted: List[str] = []
    cells = 0
    for index, raw in enumerate(regions or ()):
        region = normalise_region(raw, index)
        if region is None or not region["enabled"]:
            continue
        reading = read_region(region)
        key = reading["fantasy"]
        if not key or key not in FANTASY_INDEX:
            continue
        mask = region_mask(grid, region)
        if land is not None:
            mask = mask & (~np.asarray(land) if marine.get(key) else np.asarray(land))
        if not mask.any():
            continue
        fantasy_id[mask] = FANTASY_INDEX[key]
        painted.append(region["id"])
        cells += int(mask.sum())
    return {"painted": painted, "cells": cells}


def report(regions: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """What every described region was read as, for the build log and the studio."""
    rows = []
    for index, raw in enumerate(regions or ()):
        region = normalise_region(raw, index)
        if region is None:
            continue
        reading = read_region(region)
        rows.append({
            "id": region["id"], "enabled": region["enabled"],
            "shape": region["shape"], "text": region["text"],
            "kind": reading["kind"], "understood": reading["understood"],
            "unread": reading["unread"], "reading": explain(reading, region),
        })
    return {"schema_version": SCHEMA_VERSION, "regions": rows,
            "acted_on": sum(1 for row in rows
                            if row["enabled"] and row["understood"]),
            "kept_as_written": sum(1 for row in rows
                                   if row["enabled"] and not row["understood"])}

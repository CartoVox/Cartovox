"""Author-facing World Briefs compiled into low-level simulation settings."""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .config import PlanetConfig, apply_dict_overrides
from .presets import PRESETS, get_preset_config
from . import season_words
from .names import FAMILY_ORDER, LEGACY_FAMILY_ORDER
from .ui_text import Figure, Joined, Text, message as ui_message


#: 3: the graded controls gained their neutral middle ("auto": as the land
#: shape and planet make it), their other choices became steps from it, and
#: Land coverage left at its default no longer asks for a share at all.
BRIEF_SCHEMA_VERSION = 3

#: What a graded control holds when the author has not moved it: the value is
#: whatever the land shape and the planet type make it. See GRADED_STEPS.
AUTO = "auto"

LANGUAGE_FAMILIES = tuple(FAMILY_ORDER)
LANGUAGE_RELATIONS = ("one_family", "related_cluster", "varied_world")

#: The open sea "Two worlds across a wide ocean" keeps between the two zones
#: of continents. Land may reach 300 km into it (tectonics.ISOLATION_SLACK_KM)
#: on either side, so the coasts stand at least about 2,000 km apart: wider
#: than contact.DIVIDE_GAP_KM, the ocean that divides one world's peoples
#: from another's.
OCEAN_DIVIDE_GAP_KM = 2600.0

ARCHETYPE_NAMES = {
    "balanced": Text("Balanced Continents"),
    "pangaea": Text("One Great Continent"),
    "archipelago": Text("Shattered Archipelago"),
    "inland_sea": Text("The Inner Sea"),
    "twin_hemispheres": Text("Twin Worlds"),
    "ice_age": Text("Glacial Age"),
    "tropical": Text("Verdant Tropics"),
}

#: The three bands the Land coverage control offers, and two without a world
#: ocean, as the share of the surface each asks for. A band is a target: it
#: wins over whatever share the land shape and the planet carry. Left on its
#: default ("auto", stored as no range at all) the control asks for nothing
#: and the land shape and planet keep their own share. The page keeps one
#: copy of these ranges and of `_land_band`'s edges (web/world-brief.js);
#: tests/test_brief_schema.py pins both to this one.
LAND_BANDS = {"low": [0.18, 0.27], "balanced": [0.26, 0.36],
              "high": [0.34, 0.45],
              # Water only in enclosed basins: seas, never one world ocean.
              "inland": [0.86, 0.9],
              # No ocean at all (world/tectonics.py is_dry_world).
              "dry": [1.0, 1.0]}


def _land_band(land: Any) -> str:
    """Which Land coverage band a saved land-fraction range sits in.

    No range is the control's neutral: the share is the land shape's and
    the planet's own.
    """
    if land is None or land == AUTO:
        return AUTO
    try:
        midpoint = (float(land[0]) + float(land[1])) / 2.0
    except (TypeError, ValueError, IndexError):
        return "balanced"
    if midpoint >= 0.995:
        return "dry"
    if midpoint >= 0.6:
        return "inland"
    return "low" if midpoint < 0.28 else ("high" if midpoint > 0.33 else "balanced")


# --- what a World Brief holds -----------------------------------------------
#
# One table of every field: where it lives, what kind of value it holds, the
# choices the page offers in the page's own words, its default, and what the
# engine receives from it. `normalize_brief` reads a brief through this table
# and nothing else, so a key the table does not name is not part of a brief,
# and a value outside a field's choices never reaches the engine — it used to
# be stored as given and compile, silently, to the default (or, for the magic
# fields, to whatever text it was: `apply_dict_overrides` does not check
# config.py's allowed lists). tests/test_brief_schema.py pins every menu in
# web/index.html, every starter brief and every thesis cue to these choices.

@dataclass(frozen=True)
class BriefField:
    """One field of a World Brief."""

    #: Where it lives: "story_frame", or "<section>.<key>".
    path: str
    #: enum, text, flag, land_range, family_count, families, rules,
    #: tongues, zones, guide or version.
    kind: str
    default: Any
    #: What the page calls it, for messages an author reads.
    label: str
    #: What the engine receives from it, in one line.
    compiles_to: str
    #: (value, the menu's words for it), in menu order.
    options: Tuple[Tuple[Any, str], ...] = ()
    #: The page control that holds it, if one does.
    control: str = ""
    #: A graded control: its default is its neutral middle ("as the land
    #: shape and planet make it") and every other choice moves that baseline
    #: a step (GRADED_STEPS), or for Land coverage sets a target.
    graded: bool = False

    @property
    def values(self) -> Tuple[Any, ...]:
        return tuple(value for value, _label in self.options)

    def option_label(self, value: Any) -> str:
        return next((label for option, label in self.options
                     if option == value), str(value))


#: The words for a graded control's neutral middle. The climate controls are
#: the planet type's alone (no land shape sets a temperature, a rainfall or a
#: tilt); the land controls answer to the land shape and the planet both,
#: which together are the world. Short, because Great rivers sits three to a
#: row ("From shape & planet" was cut off there at compact widths).
FROM_PLANET = "From the planet"
FROM_WORLD = "From the world"

LAND_BAND_OPTIONS = (
    (AUTO, "From land shape & planet"),
    ("low", "Oceanic"), ("balanced", "Balanced"), ("high", "Land-rich"),
    ("inland", "Inland seas only"), ("dry", "No oceans: a dry world"))

#: How many families the Minimum and Maximum families menus offer.
FAMILY_COUNT_OPTIONS = tuple((count, str(count))
                             for count in range(1, len(LANGUAGE_FAMILIES) + 1))

#: The keys a Must have, Prefer or Avoid rule may carry when it is an object
#: rather than plain text: its words, or a measured metric and its bounds.
RULE_KEYS = ("rule", "metric", "min", "max", "unit", "label", "weight")

BRIEF_SCHEMA: Tuple[BriefField, ...] = (
    BriefField("schema_version", "version", BRIEF_SCHEMA_VERSION,
               "Brief version", "nothing; always written as the current version"),
    BriefField("thesis", "text", "", "Your world in a few sentences",
               "nothing directly: the reading proposes changes to the other "
               "controls, which the author applies", control="brief-thesis"),
    BriefField("story_frame", "enum", "epic", "Story frame",
               "settlement-layer settings (STORY_FRAME_OVERRIDES): realm "
               "reach, wilderness, spacing, suitability weights",
               (("epic", "Epic world history"),
                ("maritime_rivalry", "Maritime rivalry"),
                ("frontier", "Dangerous frontier"),
                ("migration", "Migration and diaspora"),
                ("trade_crossroads", "Trade crossroads"),
                ("imperial_collapse", "Imperial collapse"),
                ("exploration", "Exploration")),
               control="brief-story-frame"),
    BriefField("topology.archetype", "enum", "balanced", "Land shape",
               "the preset the run starts from",
               tuple((key, ARCHETYPE_NAMES.get(key, preset["name"]))
                     for key, preset in PRESETS.items()),
               control="header-preset-select"),
    # The graded controls. Each default is the neutral middle: the value is
    # the land shape's and the planet type's own. Every other choice is a
    # step from there (GRADED_STEPS) -- Warm is warmer than the planet, not
    # a temperature -- except Land coverage, whose bands are targets.
    BriefField("topology.land_fraction", "land_range", None,
               "Land coverage",
               "target_land_fraction, the midpoint of the range, as a target "
               "that wins over the land shape and planet; the default asks "
               "for nothing and leaves their share",
               LAND_BAND_OPTIONS, control="brief-land", graded=True),
    # Not graded: "One world" asks for nothing and leaves the land shape's
    # own arrangement; "Two worlds" lays the continents in two zones with
    # OCEAN_DIVIDE_GAP_KM of open, islandless ocean between them.
    BriefField("topology.ocean_divide", "enum", "none", "Ocean divide",
               "continent_zones and continent_zone_gap_km: two zones of "
               "continents a wide ocean apart; one world asks for nothing",
               (("none", "One world"), ("wide", "Two worlds across a wide ocean")),
               control="brief-ocean-divide"),
    BriefField("geology.age", "enum", AUTO, "Geological age",
               "steps relief_scale, erosion_strength, erosion_passes and "
               "volcanism from the land shape and planet",
               (("young", "Young and violent"), (AUTO, FROM_WORLD),
                ("old", "Old and eroded")), control="brief-geology-age",
               graded=True),
    BriefField("geology.coasts", "enum", AUTO, "Coasts",
               "steps the coastline break and shelf settings from the land "
               "shape and planet (COAST_OVERRIDES)",
               ((AUTO, FROM_WORLD), ("broken", "Broken"), ("fjorded", "Fjorded"),
                ("drowned", "Drowned"), ("smooth", "Broad and smooth")),
               control="brief-coasts", graded=True),
    BriefField("geology.mountains", "enum", AUTO, "Mountains",
               "steps relief_scale from the land shape and planet; flat sets "
               "land_relief to flat",
               (("flat", "None: flat land to sculpt"), ("subtle", "Old and subtle"),
                (AUTO, FROM_WORLD), ("towering", "Towering")),
               control="brief-mountains", graded=True),
    BriefField("climate.temperature", "enum", AUTO, "Climate",
               "steps equator_sst_c and polar_sst_c from the planet",
               (("cold", "Cold"), (AUTO, FROM_PLANET), ("warm", "Warm")),
               control="brief-temperature", graded=True),
    BriefField("climate.wetness", "enum", AUTO, "Rainfall",
               "steps the water budget and the dry belts from the planet "
               "(WETNESS_OVERRIDES)",
               (("arid", "Arid"), (AUTO, FROM_PLANET), ("lush", "Lush")),
               control="brief-wetness", graded=True),
    BriefField("climate.seasonality", "enum", AUTO, "Seasons",
               "steps axial_tilt_deg from the planet; No summers, No winters "
               "and No seasons set season_strength and season_hold "
               "(world/author_seasons.py)",
               (("gentle", "Gentle"), (AUTO, FROM_PLANET), ("extreme", "Extreme"),
                ("no_summer", "No summers"), ("no_winter", "No winters"),
                ("none", "No seasons")),
               control="brief-seasons", graded=True),
    BriefField("climate.forests", "enum", "natural", "Forests",
               "steps forest_cover from the planet",
               (("open", "Open country"), ("natural", "As climate allows"),
                ("abundant", "Heavily forested")), control="brief-forests",
               graded=True),
    BriefField("hydrology.great_rivers", "enum", AUTO, "Great rivers",
               "steps river_threshold_km2 from the land shape and planet",
               (("few", "A few dominant"), (AUTO, FROM_WORLD),
                ("many", "Many river systems")), control="brief-rivers",
               graded=True),
    BriefField("civilisation.density", "enum", "balanced", "Realms & settlements",
               "the cradle and realm counts; authored and none set civilisation",
               (("sparse", "Generated: sparse frontiers"),
                ("balanced", "Generated realms and towns"),
                ("dense", "Generated: dense old world"),
                ("authored", "Only the realms and places I make"),
                ("none", "No peoples — a physical world")),
               control="brief-density"),
    BriefField("civilisation.realms", "enum", "generated", "Realms & settlements",
               "realm_source",
               (("generated", "Generated realms"),
                ("authored", "Only the realms I draw")), control="brief-density"),
    BriefField("civilisation.lore", "enum", "suggestions", "Generated lore",
               "generated_lore",
               (("suggestions", "Suggest lore for me"),
                ("none", "None: I bring my own")), control="brief-lore"),
    BriefField("civilisation.maritime", "enum", "mixed", "Maritime life",
               "build_sea_lanes, port_share, sea_lane_max_km",
               (("inland", "Mostly inland"), ("mixed", "Mixed"),
                ("dominant", "Sea-dominant")), control="brief-maritime"),
    BriefField("civilisation.overseas_contact", "enum", "connected",
               "Contact between continents", "continent_contact",
               (("connected", "Connected"),
                ("distant", "Distant: languages of their own"),
                ("out_of_contact", "Out of contact")), control="brief-contact"),
    BriefField("civilisation.use_domestication_hearths", "flag", False,
               "Let crops shape the first civilizations",
               "nothing here: the page sends it as the use_domestication_hearths "
               "setting with the Advanced changes; the brief keeps the choice "
               "so it is still ticked after a reload",
               control="brief-domestication-hearths"),
    BriefField("magic.prevalence", "enum", "rare", "Magic",
               "fantasy_enabled, n_themes, power_radius_km",
               (("absent", "Absent"), ("whispered", "Whispered"),
                ("rare", "Rare and costly"), ("regional", "Regional power"),
                ("common", "Common"), ("world_defining", "World-defining")),
               control="brief-magic"),
    BriefField("magic.source", "enum", "geological", "Magic source", "magic_source",
               (("geological", "World and geology"), ("celestial", "Celestial cycles"),
                ("divine", "Divine beings"), ("biological", "Living systems"),
                ("unknown", "Unknown")), control="brief-magic-source"),
    BriefField("magic.cost", "enum", "high", "Magic cost", "magic_cost",
               (("low", "Low"), ("moderate", "Moderate"), ("high", "High"),
                ("catastrophic", "Catastrophic")), control="brief-magic-cost"),
    BriefField("naming.max_syllables", "enum", 4, "Name length", "name_max_syllables",
               ((3, "Short"), (4, "Novel-friendly"), (5, "Ceremonial")),
               control="brief-name-length"),
    BriefField("naming.apostrophes", "enum", "rare", "Apostrophes",
               "name_apostrophe_policy",
               (("forbid", "None"), ("rare", "Rare")), control="brief-apostrophes"),
    BriefField("naming.family_relation", "enum", "related_cluster", "Relationship",
               "name_family_relation",
               (("one_family", "One family"), ("related_cluster", "Related cluster"),
                ("varied_world", "Varied world")), control="brief-family-relation"),
    # Before the family fields: an author's tongue is a family the others
    # may name.
    BriefField("naming.tongues", "tongues", [], "Tongues",
               "language families of the author's own, installed for the run "
               "(world/tongues.py)", control="brief-tongues"),
    BriefField("naming.family_count", "family_count", [2, 6],
               "Minimum and maximum families", "name_family_min, name_family_max",
               FAMILY_COUNT_OPTIONS, control="brief-family-min"),
    BriefField("naming.allowed_families", "families", [], "Families it may name in",
               "name_allowed_families", control="brief-family-allowed"),
    BriefField("naming.forbidden_families", "families", [],
               "Families it may not name in", "name_forbidden_families",
               control="brief-family-forbidden"),
    BriefField("must_have", "rules", [], "Must have",
               "checks every candidate must pass; a continent count also sets "
               "continent_target. Desert or jungle words only suggest a "
               "Rainfall in the reading", control="brief-must-have"),
    BriefField("prefer", "rules", [], "Prefer",
               "checks that raise a candidate's score without ruling it out; "
               "a continent count sets continent_target when Must have has "
               "none. Desert or jungle words only suggest a Rainfall in the "
               "reading", control="brief-prefer"),
    BriefField("avoid", "rules", [], "Avoid",
               "checks every candidate must fail. Desert or jungle words only "
               "suggest a Rainfall in the reading", control="brief-avoid"),
    # Climates placed on the land: [{"climate", "where", "size"}]. See
    # `world.climate_zones`; applied from a thesis cue.
    BriefField("region_briefs", "regions", [], "Placed features",
               "reviewed described regions applied through the Sculptor authoring pipeline",
               control="brief-region-briefs"),
    BriefField("climate_zones", "zones", [], "Placed climates",
               "climates laid on the largest continent when the world is built "
               "(world/climate_zones.py)", control="brief-climate-zones"),
    # Where the author marked mountains before the world exists: one guide
    # record, {"strokes": [...], "own_ranges": bool}, or {} for none. See
    # `world.mountain_guide.brief_guide`; the cards are ranked by how much
    # of it their land covers and the build's plates raise ranges along it.
    BriefField("mountain_guide", "guide", {}, "Marked mountains",
               "mountain belts the plates build where the author painted them "
               "(world/mountain_guide.py)", control="brief-mountain-guide"),
    # Suggestions the author said are not what they meant: [{"field",
    # "clause"}]. Kept with the clause they were read from, so editing that
    # clause offers them again. A clash the author settled also names its
    # "phrase" ("ancient" was not about the land's age).
    BriefField("dismissed", "dismissals", [], "Dismissed suggestions",
               "nothing: the reading leaves these suggestions out of Apply "
               "all and the search question until their clause changes",
               control="brief-thesis-reading"),
)

#: The most dismissals a brief keeps, and the longest clause it keeps one by.
MAX_DISMISSED = 64
MAX_DISMISSED_CLAUSE = 600

BRIEF_FIELDS: Dict[str, BriefField] = {field.path: field for field in BRIEF_SCHEMA}

#: The groups a brief's dotted fields live in, and what the page calls each.
BRIEF_SECTIONS = {
    "topology": "Land shape and coverage", "geology": "Land & sea",
    "climate": "Climate", "hydrology": "Great rivers",
    "civilisation": "Peoples", "magic": "Magic", "naming": "Languages",
}


def _put(out: Dict[str, Any], path: str, value: Any) -> None:
    if "." in path:
        section, key = path.split(".", 1)
        out.setdefault(section, {})[key] = value
    else:
        out[path] = value


def _default_brief() -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for field in BRIEF_SCHEMA:
        _put(out, field.path, copy.deepcopy(field.default))
    return out


DEFAULT_BRIEF: Dict[str, Any] = _default_brief()


#: One worked thesis per silhouette. Each names a landform, a climate, how
#: people live with it, and what the map must show — the four things the
#: reading below looks for — so an author who starts from one starts well.
EXAMPLE_THESES = {
    "balanced": (
        "Three continents share one temperate world, divided by a wide "
        "ocean that only seafarers cross. The east is an old, dense "
        "heartland of river kingdoms; the west is a wild land under "
        "towering young mountains. The map must show the one strait that "
        "joins them."),
    "pangaea": (
        "One great continent, ancient and eroded, with a vast arid interior "
        "that no empire has ever held. Life clings to the fjorded coasts "
        "and a few mighty rivers. The map must show how far the desert "
        "reaches from the sea."),
    "archipelago": (
        "A shattered archipelago of volcanic islands under a warm, lush "
        "monsoon sky. Seafaring cities trade and feud along the chains, "
        "and magic is rare and costly, sworn to the sea. The map must show "
        "which islands can see each other."),
    "inland_sea": (
        "A warm inner sea binds rival shores; the north is glaciated and "
        "difficult, the south dry and old. Dense harbour cities ring the "
        "sea while the interior stays a sparse frontier. The map must show "
        "the narrow mouth where the sea meets the ocean."),
    "twin_hemispheres": (
        "Twin continents face each other across a cold, stormy ocean, one "
        "young and volcanic, one ancient and worn down. Neither knows much "
        "of the other. The map must show the island stepping-stones between "
        "them."),
    "rifted": (
        "One old continent is tearing in half. A rift valley runs three "
        "thousand miles down its spine, walled by escarpments and strung "
        "with deep finger lakes that are becoming a sea. The dense "
        "river kingdoms of the western shoulder no longer trade with the "
        "east. The map must show where the rift has already let the ocean "
        "in."),
    "drowned": (
        "Broad, low continents whose hearts are shallow seas: every realm "
        "here is a coastal realm and no one lives more than a week from a "
        "shore. Seafaring is ordinary, not heroic. The map must show which "
        "interior seas connect to the ocean and which are closed."),
    "fjordland": (
        "A world of reaching peninsulas and drowned glacial valleys, where "
        "the coastline is longer than any road. Sparse harbour peoples hold "
        "the heads of the fjords and the islands between them, and an "
        "overland journey of ten miles is a voyage of a hundred. The map "
        "must show which arms of the sea are navigable."),
    "equatorial_belt": (
        "All the land in this world is a girdle around its middle, and from "
        "there to either pole is open water no fleet has crossed. The belt "
        "is a crowded, ancient, tropical heartland of dense river kingdoms. "
        "The map must show the two great circumpolar oceans and the one "
        "current that carries ships between the belt's far ends."),
    "ice_age": (
        "A glaciated world in a long ice age: fjorded coasts, harsh winters, "
        "and a thin belt of habitable land near the equator where every "
        "realm is crowded together. The map must show where the ice ends."),
    "tropical": (
        "Verdant tropics laced with many rivers and drowned coasts, where "
        "river kingdoms rise and fall with the floods. Magic is everywhere, "
        "cheap and dangerous. The map must show the deltas."),
    "high_obliquity": (
        "A tilted world of extreme seasons: the poles bake under a summer "
        "that never sets, then freeze for half a year. Caravan peoples "
        "migrate overland with the light across a sparse frontier. The map "
        "must show the two belts where anything can be farmed."),
    "slow_rotator": (
        "A world that turns once a month, its day a warm, sun-scorched "
        "desert and its night a frozen dark. Dense old cities crowd the "
        "twilight coasts, and seafaring fleets chase the terminator. The "
        "map must show where dawn stands today."),
    "eccentric_orbit": (
        "An eccentric orbit gives this world a short lush summer and a long "
        "killing winter. Great rivers carry the thaw; sparse frontier folk "
        "follow the melt. The map must show the winter refuges."),
    "greenhouse_ocean": (
        "A hot greenhouse ocean world with drowned coasts and no ice at all, "
        "where seafaring island cities trade across warm, humid seas. Magic "
        "is rare and sworn to the deep. The map must show the few high "
        "islands that stay above the storms."),
    "thin_cold": (
        "A small, thin-aired cold desert world, ancient and eroded, where "
        "life survives in a few sheltered basins fed by a few great rivers. "
        "Sparse frontier settlements guard the water. The map must show "
        "which basins connect."),
    "great_moon": (
        "A great moon drags vast tides across broken coasts and fjorded "
        "shores; harbour cities live by the tide table. Rivers are many and "
        "short. The map must show the tidal flats the sea crosses twice a "
        "day."),
    "young_violent": (
        "A young, violent planet of volcanoes, earthquakes and towering "
        "ranges, warm and lush in the lowlands. Sparse frontier peoples "
        "settle between eruptions; magic is world-defining and born of the "
        "fire. The map must show the calderas."),
    "dim_star": (
        "A cold world huddled close to a dim star, where the whole year "
        "passes in four months and the ember-coloured sun hangs half again "
        "its proper size. Ice reaches down from both poles and the dense "
        "old realms crowd into a temperate girdle. The map must show how "
        "far the winter ice comes and which seas it closes."),
}

#: What a thesis can say that the structured controls can carry. Each entry
#: is a phrase family, the brief field it implies, the value, and how to
#: say that back to the author. Word boundaries keep "ports" out of
#: "supports" and "hot" out of "hotel".
#:
#: These are the *brief* cues: they land in one of the dozen author controls
#: beside the thesis. Two further tables follow — one for the planet profile,
#: one for the Advanced sheet — because a thesis says far more than twelve
#: controls can hold, and silence used to be the only answer to the rest.
#: The must-have an inner sea becomes when another silhouette holds the
#: geography. Its words are the ones the story contract measures
#: (``metrics.RULE_PHRASES``: enclosed sea of at least 0.35 M km²).
INNER_SEA_RULE = "an inland sea"

#: Things people build. "Ancient" in front of one of them is the age of the
#: buildings and of their history, not of the land: "ancient observatories
#: watch the moon from the highest peaks" on a volcanic world is old stone on
#: young mountains, and used to be read as old, eroded geology that clashed
#: with "volcanic".
BUILT_THINGS = (
    r"(?:observator(?:y|ies)|temples?|ruins?|cit(?:y|ies)|towns?|villages?|"
    r"walls?|towers?|castles?|forts?|fortress(?:es)?|citadels?|keeps?|"
    r"monaster(?:y|ies)|shrines?|sanctuar(?:y|ies)|librar(?:y|ies)|palaces?|"
    r"tombs?|monuments?|statues?|lighthouses?|bridges?|roads?|aqueducts?|"
    r"halls?|ports?|harbou?rs?|mines?|stairs?|standing stones|stone circles?|"
    r"pyramids?|ziggurats?|cathedrals?|churches|altars?|gates?|canals?)")
#: A word an author may put between "ancient" and the building.
BUILT_QUALIFIERS = (
    r"(?:(?:stone|ruined|crumbling|broken|great|lost|forgotten|sacred|holy|"
    r"abandoned|hidden|sunken|empty|carved|mountain|hilltop|cliff-?top|"
    r"island|lunar|star|sky|royal|imperial)\s+)?")
#: "Ancient observatories", "ancient stone towers": history, not terrain.
ANCIENT_BUILT = rf"\bancient\s+{BUILT_QUALIFIERS}{BUILT_THINGS}\b"

_RELATIVE_STRAIT = re.compile(
    r"\b(?:split|divided|separated|parted) by (?:an?\s+)?"
    r"(?:[\w-]+\s+){0,3}(?:straits?|sea channels?|narrows)\b")
_STRAIT_PAIR = re.compile(r"\b(?:two|2) (?:major |great )?(?:continents|landmasses)\s+"
               + _RELATIVE_STRAIT.pattern)
THESIS_CUES = (
    # --- the silhouette ---------------------------------------------------
    (r"\b(archipelag\w*|island chains?|scattered islands|thousand islands|"
     r"shattered isles|island realms?|sea of islands|island kingdoms|"
     r"chains? of islands|strings? of islands|scattering of islands|islands scattered across|"
     r"island nations|countless islands|islands everywhere|island-?strewn|"
     r"island (?:worlds?|planets?)|(?:world|planet) (?:made |full )?(?:up )?of (?:\w+ )?islands)\b",
     "topology.archetype", "archipelago", Text("a shattered archipelago")),
    # A plain "sea" is an inner one only where the words put it inside the
    # land: "a central sea", "a sea at its heart", "a sea in the middle";
    # "the sea in the middle of the world" is the ocean, and stays unread.
    # Plural too ("large inland seas"), except where the plural is the
    # land coverage that has no world ocean ("inland seas only").
    # "Mediterranean" on its own is the sea; a Mediterranean climate is
    # read as warmth, below.
    (r"\b(inner seas?|(?<!only )inland seas?(?!\s+only)|enclosed seas?|"
     r"great gulf|middle sea|mediterranean(?!\s+climate)|"
     r"ringed sea|land-?locked sea|central sea|a sea (?:at|in) (?:its|the) "
     r"(?:heart|centre|center|core|middle|midst))\b",
     "topology.archetype", "inland_sea", Text("an inner sea")),
    (r"\b(supercontinent|one great continent|single continent|pangaea|"
     r"one landmass|a single landmass|world-?continent|one vast continent|"
     r"one (?:huge|giant|enormous|massive|(?:big|large|great)(?= continent(?! and\b))) continent)\b",
     "topology.archetype", "pangaea", Text("one great continent")),
    # The other four land shapes had no words at all, so the app's own
    # example descriptions for them suggested some other shape.
    (r"\b(rifted (?:world|continents?|lands?)|a world of rifts|continent splitting along deep rift valleys|"
     r"(?:continent|land|world) (?:is )?tearing in half|torn continents?|continent tearing itself apart|split landmass)\b",
     "topology.archetype", "rifted", Text("a rifted world")),
    (r"\b(drowned continents?|flooded continents?|sunken continents?|"
     r"half-?drowned (?:lands?|continents?)|"
     r"hearts? (?:are|is) shallow seas?)\b",
     "topology.archetype", "drowned", Text("drowned continents")),
    (r"\b(fjord ?lands?|reaching peninsulas|a world of (?:fjords|peninsulas)|"
     r"peninsulas everywhere)\b",
     "topology.archetype", "fjordland", Text("a fjordland of peninsulas")),
    (r"\b(ring of land|belt of land|belt of (?:hot|warm) land (?:along|around) the equator|girdle (?:of land|around)|"
     r"equatorial (?:belt|ring|continent)|ring continent|"
     r"land (?:circles|girdles|rings) the (?:world|equator|planet))\b",
     "topology.archetype", "equatorial_belt", Text("an equatorial belt of land")),
    (r"\b(twin continents?|two continents|two great continents|two worlds|"
     r"paired continents|facing continents|two hemispheres)\b",
     "topology.archetype", "twin_hemispheres", Text("twin continents")),
    (_STRAIT_PAIR.pattern, "topology.archetype", "rifted", Text("a rifted world")),
    # An old world and a new one: a wide, islandless ocean between two
    # zones of continents, whatever the silhouette.
    (r"\b(old worlds? and (?:the |a )?new worlds?|the new world|"
     r"an? (?:undiscovered|unknown|uncharted|unfound|lost|hidden) continents?|"
     r"continents? (?:no one|nobody) has (?:found|reached|crossed to)|"
     r"across an? (?:vast|wide|great|endless|uncrossed|uncrossable|trackless) oceans?|"
     r"beyond the (?:great|endless|western|eastern|outer|trackless) ocean)\b",
     "topology.ocean_divide", "wide", Text("two worlds across a wide ocean")),
    # --- how much of the world is land -----------------------------------
    (r"\b(water covers (?:most|almost all|nearly all)|covered (?:mostly )?(?:in|by|with) water|"
     r"ocean world|water world|world of water|mostly (ocean|sea|water)|"
     r"little land|scattered land|endless ocean|sea-?covered|waterworld|"
     r"ocean planet|water planet|endless (?:seas?|waters)|vast oceans)\b",
     "topology.land_fraction", "low", Text("an oceanic world, little land")),
    (r"\b(land-?rich|vast continents|continent-?heavy|endless land|"
     r"land without end|mostly land|great landmasses|"
     r"(?:big|huge|giant|massive|enormous|sprawling) continents|"
     r"dried (?:sea ?beds?|seas|oceans)|the seas? (?:shrank|have shrunk))\b",
     "topology.land_fraction", "high", Text("a land-rich world")),
    # No ocean: a Delta V1 tester's previews always had one, whatever the
    # brief said. Inland seas keep rain; with no water at all, the only
    # water is ice and its meltwater.
    (r"\b(no (?:open )?oceans?|without (?:any )?oceans?|no world ocean|"
     r"an? (?:ocean-?less|waterless) (?:world|planet)|no water at all|"
     r"oceans? (?:boiled|dried) away)\b",
     "topology.land_fraction", "dry", Text("no oceans: a dry world")),
    (r"\b(inland seas? only|only inland seas?|landlocked seas?|"
     r"lakes instead of (?:an )?oceans?|seas? but no oceans?)\b",
     "topology.land_fraction", "inland", Text("inland seas instead of an ocean")),
    # --- forests -----------------------------------------------------------
    (r"\b(heavily (?:forested|wooded)|densely (?:forested|wooded)|"
     r"(?:a )?forest(?:ed)? (?:world|planet|continent)|world of forests?|"
     r"endless (?:forests?|woods)|great forests?|vast forests?|"
     r"deep (?:forests?|woods)|boreal forests?|taiga|old-growth forests?|"
     r"(?:elven|enchanted|dark|haunted|primeval|primordial|tangled|thick|ancient|"
     r"dense|wild|misty|endless) (?:forests?|woods|woodlands?)|"
     r"forests? everywhere|covered (?:in|by|with) (?:\w+ )?(?:forests?|woods|trees)|wooded|woodlands?|forest-?clad|"
     r"forest (?:kingdoms?|realms?))\b",
     "climate.forests", "abundant", Text("a heavily forested world")),
    (r"\b(few forests|little forest|hardly any (?:forests?|trees)|"
     r"no forests?|no trees|few woods|few trees|"
     r"open (?:grass)?lands? everywhere|a (?:grassland|steppe) (?:world|planet)|"
     r"(?:a )?treeless (?:world|planet|land))\b",
     "climate.forests", "open", Text("open country with few forests")),
    # --- climate ----------------------------------------------------------
    (r"\b(ice ages?|glaciat\w*|glaciers?|frozen|tundra|permafrost|boreal|"
     r"glacial waste(?:land)?s?|frostbitten waste(?:land)?s?|"
     r"sub-?arctic|frost-?bound|iron winters?|snowbound|polar world|"
     r"cold(?!\s+(?:iron|steel|comfort|blood|shoulder))|chill|bitter winters?|"
     r"icy|snowy|chilly|freezing|frigid|wintry|glacial|snow-?covered|"
     r"ice-?bound)\b",
     "climate.temperature", "cold", Text("a cold world")),
    # Hot springs and geysers are volcanic ground, not a hot climate: they
    # read as hotspots in the Advanced sheet.
    (r"\b(warm|hot(?!\s+springs?)|sultry|sun-?scorched|balmy|tropic heat|sweltering|"
     r"baking|torrid|scorching|searing|blistering|sun-?drenched|steamy|"
     r"mediterranean climate|olive groves?)\b",
     "climate.temperature", "warm", Text("a warm world")),
    # The default value had no phrase, so the most ordinary way to describe a
    # climate — "one temperate world" — read as nothing at all. A cue that
    # lands on a control already holding that value reports "set", which
    # tells the author they were understood; silence does not. Climate's
    # middle is the planet's own temperatures, which on an Earth-like
    # planet is a temperate world.
    (r"\b(temperate|mild climate|moderate climate|neither hot nor cold|"
     r"earth-?like climate|seasons like our own)\b",
     "climate.temperature", AUTO, Text("the planet's own temperatures")),
    (r"\b(tropic\w*|jungles?|rain ?forests?|monsoons?|humid|lush|verdant|"
     r"swamps?|mangroves?|rain-?soaked|drenched|green and wet|"
     r"rainy|rain-?lashed|rain-?swept|soggy|damp|drizzl\w*|"
     r"wet(?!\s+seasons?))\b",
     "climate.wetness", "lush", Text("lush, wet lands")),
    (r"\b(deserts?|arid|droughts?|world of ergs|sandy ergs|dry ?lands?|drylands?|parched|dust ?bowls?|"
     r"waste(?:land)?s?|badlands?|salt ?flats?|salt ?pans?|dunes?|rainless|"
     r"scrub|sun-?baked|dusty|sand ?seas?|thirsty lands?|"
     r"dry,? (?:(?:dying|dead|dusty|barren|harsh|hot|cold|windy) )?"
     r"(?:world|planet|continents?|climate|country|interior|lands))\b",
     "climate.wetness", "arid", Text("arid lands")),
    # A year without a summer is no extreme season: "endless winters" used to
    # read as one, whose steeper tilt gives the hottest summers of all.
    (r"\b((?:no|without(?: a| any)?|never (?:a|any|knows?|sees?|has|have|had)(?: an?)?) "
     r"summers?(?:time)?(?![ -](?:rains?|storms?|monsoons?|droughts?|heat|palace|court|crops?|harvests?))|"
     r"summerless|"
     r"summers? (?:never|no longer) (?:come|arrive|return)s?|summer never came|"
     r"summers? (?:is|are|has|have) (?:gone|vanished|forgotten)|"
     r"(?:eternal|endless|perpetual|everlasting|unending|never-?ending|permanent|year-?round|"
     r"constant|fimbul) ?winters?|"
     r"winters? (?:all (?:year|the time)|(?:the )?(?:whole|entire) year|all through the year|"
     r"(?:that )?(?:never|will not|does not|doesn't|do not|don't) ends?|without (?:an )?end|"
     r"(?:that )?lasts? (?:all year|forever|for ever))|"
     r"(?:it is |it's )?always winter|winter(?:'s)? (?:has )?no end)\b",
     "climate.seasonality", "no_summer", Text("no summers: winter all year")),
    (r"\b((?:no|without(?: a| any)?|never (?:a|any|knows?|sees?|has|have|had)(?: an?)?) "
     r"winters?(?:time)?(?![ -](?:rains?|storms?|palace|court|crops?|wheat|solstice))|"
     r"winterless|"
     r"winters? (?:never|no longer) (?:come|arrive|return)s?|winter never came|"
     r"(?:eternal|endless|perpetual|everlasting|unending|never-?ending|permanent|year-?round|"
     r"constant) summers?|"
     r"summers? (?:all (?:year|the time)|(?:the )?(?:whole|entire) year|all through the year|"
     r"(?:that )?(?:never|will not|does not|doesn't|do not|don't) ends?|without (?:an )?end|"
     r"(?:that )?lasts? (?:all year|forever|for ever))|"
     r"(?:it is |it's )?always summer)\b",
     "climate.seasonality", "no_winter", Text("no winters: summer all year")),
    (r"\b((?:no|without(?: any)?) seasons|seasonless|one long season|"
     r"seasons? (?:never|do not|does not|don't|doesn't) (?:change|turn)s?|"
     r"the same (?:weather|warmth|temperature) all year)\b",
     "climate.seasonality", "none", Text("no seasons: the same warmth all year")),
    (r"\b(harsh winters?|long winters?|brutal seasons?|extreme seasons?|"
     r"killing frosts?|violent seasons?|seasons? that kill|"
     r"summers? that never sets?|savage seasons?|hard winters?|"
     r"cruel winters?|scorching summers?)\b",
     "climate.seasonality", "extreme", Text("extreme seasons")),
    (r"\b(gentle seasons?|even seasons?|little seasonal|"
     r"mild seasons?|(?:endless|eternal) spring|mild winters?)\b",
     "climate.seasonality", "gentle", Text("gentle seasons")),
    # The same five in German, French, Spanish, Portuguese and Polish.
    *season_words.CUES,
    # --- geology ----------------------------------------------------------
    (r"\b(volcan\w*|young mountains|violent geology|earthquakes?|lava|"
     r"calderas?|eruptions?|fresh crust|raw ranges?|still rising|"
     r"a young (?:world|planet|land))\b",
     "geology.age", "young", Text("young, violent geology")),
    # "Ancient forests" are old trees, not old ground.
    (rf"\b(ancient(?!\s+{BUILT_QUALIFIERS}{BUILT_THINGS}\b)"
     r"(?!\s+(?:forests?|woods|woodlands?)\b)|worn down|eroded|"
     r"old mountains|weathered|"
     r"ground down|time-?worn|stumps? of mountains|old bones of|"
     r"an old (?:world|planet|land))\b",
     "geology.age", "old", Text("old, eroded geology")),
    (r"\b(towering|colossal peaks?|sky-?piercing|great ranges?|high ranges?|"
     r"soaring peaks?|roof of the world|"
     r"(?:immense|huge|giant|enormous|massive) mountains?|mountainous|"
     r"jagged peaks?|snow-?capped (?:peaks?|mountains?|ranges?)|alpine|"
     r"high mountains?|craggy|mountain ranges everywhere)\b",
     "geology.mountains", "towering", Text("towering mountains")),
    (r"\b(low hills?|rolling hills?|gentle uplands?|no mountains|"
     r"hills? rather than mountains|worn hills?|subtle relief|hilly|"
     r"great plains|endless plains|vast plains|flat plains|flatlands?|"
     r"low-?lying)\b",
     "geology.mountains", "subtle", Text("old, subtle relief")),
    (r"\b(completely flat|totally flat|entirely flat|perfectly flat|flat everywhere|"
     r"flat (?:world|planet|terrain|continents?)|no relief|without (?:any )?relief|"
     r"blank terrain)\b",
     "geology.mountains", "flat", Text("flat land to sculpt yourself")),
    (r"\b(fjords?|fjorded|sea ?lochs?|glacial inlets?)\b",
     "geology.coasts", "fjorded", Text("fjorded coasts")),
    (r"\b(drowned coasts?|sunken coasts?|flooded coasts?|drowned valleys?|"
     r"rias?|drowned river mouths?|drowned shores?|drowned coastlines?|"
     r"flooded coastlines?|rising seas?|risen seas?|the seas? rose|"
     r"sunken (?:lands?|valleys?|kingdoms?))\b",
     "geology.coasts", "drowned", Text("drowned coasts")),
    (r"\b(broken coasts?|ragged coasts?|shattered coasts?|torn coasts?|"
     r"a coast of a thousand|bitten coasts?|jagged shores?|"
     r"(?:broken|ragged|shattered|jagged|rugged|craggy) coastlines?|"
     r"jagged coasts?|rugged coasts?)\b",
     "geology.coasts", "broken", Text("broken coasts")),
    (r"\b(smooth coasts?|long beaches|unbroken shores?|straight coasts?|"
     r"sweeping shores?|shelving sands?|smooth coastlines?|"
     r"straight coastlines?|sandy beaches)\b",
     "geology.coasts", "smooth", Text("broad, smooth coasts")),
    # --- water ------------------------------------------------------------
    (r"\b(great rivers?|mighty rivers?|river deltas?|river kingdoms?|"
     r"a few rivers|one great river|the great river|river valleys? civilis|"
     r"(?:big|huge|long|vast|giant|broad) rivers?)\b",
     "hydrology.great_rivers", "few", Text("a few dominant rivers")),
    (r"\b(many rivers|river-?laced|laced with (many )?rivers|countless rivers|"
     r"veined with rivers|a thousand streams|river networks?|"
     r"streams? everywhere|well-?watered|a world of rivers|"
     r"rivers everywhere|riverlands?|river country)\b",
     "hydrology.great_rivers", "many", Text("many river systems")),
    # --- people -----------------------------------------------------------
    (r"\b(seafar\w*|maritime|naval|sailors?|fleets?|trade winds|"
     r"harbou?r cities|ports?|shipping|sea ?lanes?|sea ?roads?|"
     r"island traders?|whalers?|sea ?powers?|sea-?kings?|sea ?lords?|"
     r"longships?|vikings?|sea ?raiders?|raiders from the sea|pirates?|"
     r"corsairs?|buccaneers?|privateers?|navies|merchant (?:fleets?|princes?|"
     r"republics?))\b",
     "civilisation.maritime", "dominant", Text("a sea-dominant civilisation")),
    (r"\b(landlocked|caravans?|steppes?|overland|horse ?lords|"
     r"interior peoples?|no ships|inland empires?|river traffic only|"
     r"horse ?(?:peoples?|clans?|tribes?)|khanates?)\b",
     "civilisation.maritime", "inland", Text("an inland civilisation")),
    # What that ocean means to the peoples on either side of it.
    (r"\b(out of contact|no contact|never (?:met|been in contact)|uncontacted|"
     r"unaware of (?:each other|one another|the other)|"
     r"know nothing of (?:each other|one another|the other)|"
     r"an? (?:undiscovered|unknown|uncharted|unfound|lost|hidden) continents?|"
     r"undiscovered (?:lands?|peoples?|shores?)|first contact|"
     r"cut off from (?:each other|one another|the rest)|isolated peoples?)\b",
     "civilisation.overseas_contact", "out_of_contact", Text("peoples out of contact across the ocean")),
    (r"\b(only (?:by )?rumou?rs? of|known only (?:by|through) rumou?r|"
     r"rare (?:ocean )?voyages?|half-?legendary (?:lands?|shores?|peoples?)|"
     r"distant cousins across|far-?off peoples?)\b",
     "civilisation.overseas_contact", "distant", Text("distant peoples known by rumour")),
    # "an old, dense heartland" is one request: the "old," before it is
    # its evidence too, or the clause before the comma read as not understood.
    (r"\b(empires?|crowded|(?:old,? )?dense (cities|heartland|old world|river|population)|"
     r"densely (?:populated|settled|peopled)|"
     r"old kingdoms|ancient cities|teeming|packed with cities|"
     r"city-?states?|old and settled|long-?settled|one empire|"
     r"universal empire|imperial peace|the empire holds)\b",
     "civilisation.density", "dense", Text("a dense old world")),
    (r"\b(frontiers?|wilderness|sparse|untamed|few settlements|unsettled|"
     r"thinly peopled|empty lands?|scattered holdfasts?|the edge of the map|"
     r"few people|sparsely (?:populated|settled|peopled)|thinly (?:populated|settled))\b",
     "civilisation.density", "sparse", Text("sparse frontiers")),
    # A world with nobody in it. Testers who only want the physical planet
    # turned off roads, realms and sea lanes one by one and still waited on
    # the rest of the civilisation stages.
    # Whole-world phrasing only: "uninhabited islands" or "no towns in the
    # north" describe a region of a peopled world, not an empty one.
    (r"\b((?:an? )?(?:uninhabited|unpeopled|empty) (?:world|planet)|"
     r"no civili[sz]ations?|"
     r"no (?:people|peoples|settlements|towns|cities|kingdoms) at all|"
     r"(?:a world|a planet) without (?:people|peoples|civili[sz]ation)|"
     r"before (?:the first )?(?:people|humans|mankind)|"
     r"(?:just|only) the (?:physical )?(?:planet|world|geography))\b",
     "civilisation.density", "none", Text("no peoples: only the physical world")),
    # An author with a world of their own already: names and territories,
    # but none of CartoVox's invented histories, faiths or governments.
    (r"\b((?:i|we) (?:already )?(?:have|bring|wrote|write) (?:my|our) own "
     r"(?:lore|history|histories|names and lore|lore and names)|"
     r"(?:my|our) own lore|no (?:generated|invented) (?:lore|history)|"
     r"(?:don't|do not) (?:generate|invent|write) (?:any )?(?:lore|history))\b",
     "civilisation.lore", "none", Text("no generated lore: you bring your own")),
    # --- magic ------------------------------------------------------------
    (r"\b(no magic|magic is gone|without magic|mundane world|"
     r"magic is dead|the age of magic ended|nothing supernatural)\b",
     "magic.prevalence", "absent", Text("no magic")),
    (r"\b(magic is (whispered|half-?remembered|rumou?red)|"
     r"whispered magic|rumou?rs of magic|magic is barely)\b",
     "magic.prevalence", "whispered", Text("whispered, half-believed magic")),
    (r"\b(magic is (rare|scarce|costly)|rare magic|forbidden magic|"
     r"rare and costly|hedge magic|magic is dangerous and rare)\b",
     "magic.prevalence", "rare", Text("rare, costly magic")),
    (r"\b(magic is regional|magic pools|places of power|magic belongs to|"
     r"only in certain lands|regional power)\b",
     "magic.prevalence", "regional", Text("magic held in particular regions")),
    (r"\b(magic (is )?everywhere|saturated with magic|world-?defining magic|"
     r"sorcery rules|magic is (cheap|common)|the world runs on magic|"
     r"magic shaped the world)\b",
     "magic.prevalence", "world_defining", Text("world-defining magic")),
    # --- the shape of the story -------------------------------------------
    # `story_frame` used to be seven options the pipeline never read. It now
    # moves the settlement layer (see STORY_FRAME_OVERRIDES), so a thesis may
    # name it.
    (r"\b(rival (fleets?|navies|shores?|ports?)|naval rivalry|"
     r"contest(ed)? (sea|straits?)|sea ?power rivalry|thalassocrac\w*)\b",
     "story_frame", "maritime_rivalry", Text("a maritime rivalry")),
    (r"\b(frontier|the edge of settlement|beyond the last|marches?|"
     r"borderlands?|homestead\w*|colonists?)\b",
     "story_frame", "frontier", Text("a dangerous frontier")),
    (r"\b(migration|diaspora|exile|exodus|wandering peoples?|refugees?|"
     r"the long march|driven from)\b",
     "story_frame", "migration", Text("a migration and diaspora")),
    (r"\b(crossroads?|trade routes?|caravanserai|entrep[oô]t|"
     r"trading cities|the roads meet|silk road)\b",
     "story_frame", "trade_crossroads", Text("a trade crossroads")),
    (r"\b(fallen empire|after the fall|collapsed empire|ruins? of (an|the) "
     r"empire|imperial collapse|the empire fell|successor kingdoms?|"
     r"petty kingdoms?|a hundred banners|fractured realms?)\b",
     "story_frame", "imperial_collapse", Text("an imperial collapse")),
    (r"\b(explorers?|uncharted|unmapped|first (contact|landfall)|"
     r"age of (sail|discovery)|voyages? of discovery|terra incognita)\b",
     "story_frame", "exploration", Text("an age of exploration")),
)

#: A thesis that names a *planet* should reach the planet, not a dozen
#: numbers. Each of these is a vetted profile from ``planet_classes`` — the
#: same bundle the Planet type pills apply — so a cue lands on a combination
#: that has been built and looked at, rather than on one lever pulled alone.
#: CartoVox ships an example thesis for every one of these profiles; before this
#: table, pasting its own example produced no suggestion at all.
THESIS_PLANET_CUES = (
    (r"\b(great moon|huge moon|enormous moon|vast tides?|macrotidal|"
     r"strong tides?|great tides?|tide ?tables?|tidal flats?|tidal races?|the tide crosses|"
     r"moon drags)\b",
     "macrotidal", Text("a great moon and macrotidal coasts")),
    (r"\b(turns once a month|month-?long days?|the long day|slow rotator|"
     r"day that never ends|terminator|sun barely moves|slow-?turning world)\b",
     "slow_rotator", Text("a slow rotator with a month-long day")),
    # "Lying on its side" is Uranus's 98 degrees now that a tilt reaches
    # past 90, so it is read as a number (tilt_reading), not this planet.
    (r"\b(tilted world|extreme obliquity|axial tilt|"
     r"poles bake|summer that never sets|inverted seasons)\b",
     "high_obliquity", Text("a tilted world with inverted seasons")),
    (r"\b(eccentric orbit|elliptical orbit|long killing winter|"
     r"short summer and a long winter|the long winter|far from its sun "
     r"for half)\b",
     "eccentric", Text("an eccentric orbit: a short summer, a long winter")),
    (r"\b(greenhouse|hothouse|no ice at all|ice-?free world|"
     r"drowned world|world without winter)\b",
     "greenhouse", Text("a greenhouse ocean world")),
    (r"\b(thin air|thin atmosphere|thin-?aired|little air|"
     r"cold desert world|air too thin)\b",
     "thin_cold", Text("a thin-aired cold desert world")),
    (r"\b(ice ages?|glacial age|the long ice|world in an ice age|"
     r"ice sheets?|under the ice|snowball (?:earth|world|planet)|"
     r"ice (?:world|planet)|(?:a )?world (?:covered|locked) in ice|"
     r"ice-?covered (?:world|planet))\b",
     "glaciated", Text("a world in an ice age")),
    (r"\b(young,? violent planet|still forming|world still assembling|"
     r"volcanoes everywhere|fire and ash everywhere|restless young world)\b",
     "young_violent", Text("a young, violent planet")),
    (r"\b(verdant tropics|lush and warm world|greenhouse tropics|"
     r"a world of jungle|tropical world|jungle (?:world|planet))\b",
     "tropical", Text("a lush, warm world")),
    (r"\b(dim stars?|red dwarf|orange dwarf|small red (sun|star)|"
     r"red sun|ember-?coloured (sun|star)|cool star|faint sun|"
     r"a year of (four|three|two) months)\b",
     "dim_star", Text("a dim star and a short year")),
    # The ordinary planet had no words, so "an Earth-like world" read as
    # nothing. On the default planet it reads back as already set; with
    # another planet chosen it proposes going back to this one.
    (r"\b(earth-?like(?!\s+climate)|like (?:our )?earth|a second earth|"
     r"earth analogue|terran (?:world|planet))\b",
     "earthlike", Text("an Earth-like planet")),
)

#: The rest of the world. These land in the Advanced sheet, which is where
#: the other 290 controls live; each entry sets the small group of fields
#: that carries the phrase, at a value far enough from the default to be
#: legible on the finished map.
#:
#: Two rules hold this table honest, and ``tests/test_thesis_vocabulary.py``
#: enforces both: every field is a real, author-visible setting inside its
#: own limits, and no field here is one the brief controls already compile
#: to — a cue must never quietly fight the control beside it.
# Land placement and climate are independent. Keep a geographic phrase's
# span so "no tropical land" does not also suggest a dry global climate.
_TEMPERATE_LAND = re.compile(
    r"\b(?:(?:lands?|continents?|landmasses?) (?:lie |lies |mostly )?in (?:the )?"
    r"temperate (?:belts?|latitudes?|zones?)|no tropical land"
    r"(?=\s*(?:$|[,.!?;:]|\b(?:and|but|anywhere|at all)\b)))\b"
)
_TEMPERATE_STORY = rf"\btemperate (?:world|planet)\b|{_TEMPERATE_LAND.pattern}"
_GLOBAL_VOLCANIC_CHAINS = {"n_hotspots": 15, "hotspot_chain_length": 9}

THESIS_SETTING_CUES = (
    (_TEMPERATE_STORY, {"craton_min_latitude_deg": 40.0},
     Text("Start continents at least 40° from the equator")),
    # These are the switches used by Discover's ringed and binary worlds.
    (r"\b(ringed worlds?|ringed planets?|planetary rings|a ring across the sky|"
     r"bright rings around the planet|girdled by broad bright rings)\b",
     {"rings_enabled": True}, Text("Planetary rings")),
    (r"\b(two suns|twin suns|binary stars?|binary suns?|double star|"
     r"planet orbiting two stars|world circling a pair of stars)\b",
     {"star_system": "circumbinary"}, Text("Two suns")),
    # --- the crust --------------------------------------------------------
    (r"\b(many plates|restless crust|shattered crust|plate boundaries "
     r"everywhere|a crust in pieces|grinding plates)\b",
     {"n_plates": 24, "plate_speed_max": 5.0},
     Text("a restless crust of many fast plates")),
    (r"\b(few plates|one great plate|stable crust|quiet crust|"
     r"the crust has not moved|still crust)\b",
     {"n_plates": 8, "plate_speed_max": 2.0},
     Text("a quiet crust of few slow plates")),
    (r"\b(island arcs?|volcanic islands?|chains? of volcanoes|hot ?spots?|"
     r"volcanic chains?|smoking islands?|geysers?|hot springs?|fumaroles?)\b",
     _GLOBAL_VOLCANIC_CHAINS,
     Text("hotspot chains and volcanic island arcs")),
    (r"\b(flood basalts?|basalt plateaus?|trap country|lava plateaus?|"
     r"stepped basalt|the traps)\b",
     {"n_igneous_provinces": 4, "igneous_province_km": 950.0},
     Text("flood-basalt provinces")),
    (r"\b(rift valleys?|great rift|riftlands?|the rift|tearing apart|"
     r"a continent splitting)\b",
     {"rift_segment_share": 0.62, "rift_flood_share": 0.46},
     Text("long rift valleys, some of them flooded")),
    (r"\b(microcontinents?|lost continents?|drifting fragments?|"
     r"broken-?off lands?|continental splinters?)\b",
     {"n_microcontinents": 15},
     Text("many rifted microcontinents")),
    (r"\b(trenches?|the deeps|abyssal|bottomless sea|deep ocean floor)\b",
     {"trench_depth_m": -10500.0, "abyssal_floor_m": -6200.0},
     Text("deeper trenches and a deeper abyss")),
    (r"\b(canyons?|gorges?|ravines?|badlands?|dissected|cut to pieces|"
     r"deep-?cut valleys?|mesas?|buttes?)\b",
     {"dissection_m": 2600.0, "dissection_scale": 128.0},
     Text("deeply dissected, canyon-cut uplands")),
    (r"\b(interior basins?|great basins?|inland basins?|sag basins?|"
     r"a bite out of the continent)\b",
     {"interior_basin_km": 1250.0, "interior_basin_depth_m": 1150.0,
      "interior_basin_lobes": 4},
     Text("broader, deeper interior basins")),
    (r"\b(shelf seas?|shallow seas?|broad shelves|banks and shallows|"
     r"wading seas?|sunlit shallows|(?:shallow|flooded|wide|continental) "
     r"shel(?:f|ves))\b",
     {"shelf_sea_depth_m": 265.0, "shelf_depth_outer_m": -105.0,
      "nearshore_depth_m_per_km": 4.5},
     Text("shallow water reaching further offshore")),
    (r"\b(high plateaus?|tablelands?|altiplano|the high country|"
     r"a raised continent|high continental interior)\b",
     {"continental_base_m": 780.0, "coastal_rise_m_per_km": 22.0},
     Text("a high continental platform")),
    # --- sky and orbit ----------------------------------------------------
    (r"\b(moonless|no moon|without a moon|has no moon|lost its moon)\b",
     {"moon_mass_lunar": 0.0, "tidal_amplification": 0.6},
     Text("a moonless world with weak tides")),
    (r"\b(thick air|dense atmosphere|heavy air|soupy air|"
     r"pressure of the deep air)\b",
     {"surface_pressure_bar": 2.2},
     Text("a thick atmosphere")),
    (r"\b(heavy world|crushing gravity|high gravity|weighs on you|"
     r"gravity presses)\b",
     {"gravity": 13.0},
     Text("high gravity")),
    (r"\b(low gravity|light gravity|leap|feather-?light world|"
     r"gravity is gentle)\b",
     {"gravity": 6.2},
     Text("low gravity")),
    # Radius and gravity move together, or the cue asks for a 4,300 km
    # rock that pulls like Earth. The pairs sit inside the marginal and
    # habitable classes in `planet_classes`.
    (r"\b(small world|little planet|a world you can walk|tiny world|"
     r"close horizons?)\b",
     {"radius_km": 4300.0, "gravity": 7.0},
     Text("a small world with close horizons")),
    (r"\b(vast world|giant planet|enormous world|huge world|"
     r"distances that break empires)\b",
     {"radius_km": 9500.0, "gravity": 12.0},
     Text("a vast, heavy world")),
    (r"\b(dim sun|red sun|dying star|faint star|failing sun|"
     r"cold light|a sun that gives little)\b",
     {"star_luminosity_solar": 0.62, "orbital_distance_au": 0.78},
     Text("a dim star, closer in")),
    (r"\b(fierce sun|blazing star|bright sun|white sun|hard light)\b",
     {"star_luminosity_solar": 1.6, "orbital_distance_au": 1.28},
     Text("a bright star, further out")),
    (r"\b(long years?|the year is long|a year of|slow year|long seasons)\b",
     {"year_length_days": 900.0},
     Text("a long year")),
    (r"\b(short days?|fast-?spinning|fast spin|rapid rotation|quick rotation|the day is short|"
     r"racing sun)\b",
     {"day_length_hours": 15.0},
     Text("a short day and strong Coriolis")),
    (r"\b(salt seas?|briny|brine|bitter sea|salt ocean|the sea is salt)\b",
     {"ocean_salinity_ppt": 52.0},
     Text("a saltier ocean")),
    (r"\b(fresh seas?|brackish|sweet water sea|half-?fresh sea)\b",
     {"ocean_salinity_ppt": 18.0},
     Text("a fresher, more easily frozen ocean")),
    (r"\b(ice caps?|polar caps?|frozen poles?|crowned with ice)\b",
     {"target_ice_fraction": 0.14},
     Text("solved polar ice cover")),
    # --- weather ----------------------------------------------------------
    (r"\b(monsoons?|the rains come|wet season|the rains fail|"
     r"seasonal rains?)\b",
     {"itcz_shift_deg": 13.0, "itcz_land_boost": 1.1,
      "thermal_pressure_gain": 0.6},
     Text("a strong monsoon swing")),
    (r"\b(storms?|stormy|storm ?belts?|gales?|tempests?|storm-?wracked|"
     r"hurricanes?|typhoons?|squalls?|windswept|wind-?swept|"
     r"howling winds?|wind-?lashed)\b",
     {"storm_wander_ms": 5.0, "max_wind_ms": 38.0},
     Text("a stormier world")),
    (r"\b(calm seas?|still air|windless|doldrums|airs? that never move)\b",
     {"storm_wander_ms": 1.6, "max_wind_ms": 22.0},
     Text("calm air and quiet seas")),
    (r"\b(rain ?shadows?|dry side of the mountains?|lee of the mountains?|"
     r"the mountains? take the rain)\b",
     {"orographic_gain": 3.8},
     Text("sharper orographic rain and rain shadows")),
    (r"\b(fog|foggy|fog-?bound|sea ?mists?|mists?|misty|mist-?shrouded|"
     r"haar|the coast is never clear)\b",
     {"evaporation_rate": 0.062},
     Text("a wetter marine air mass")),
    # --- rivers, lakes and ice -------------------------------------------
    (r"\b(braided (rivers?|channels?)|shifting channels?|gravel braids?|"
     r"silt-?choked)\b",
     {"channel_braiding_threshold": 0.44, "sediment_supply_scale": 1.55},
     Text("braided, sediment-laden rivers")),
    (r"\b(meander\w*|oxbows?|lazy rivers?|winding rivers?|"
     r"rivers? that wander)\b",
     {"channel_meander_scale": 1.42, "floodplain_development": 1.35,
      "bank_cohesion_scale": 1.2},
     Text("meandering rivers and wide floodplains")),
    (r"\b(deltas?|river mouths?|distributar\w*|the fan of the river)\b",
     {"delta_min_drainage_km2": 40000.0, "delta_reach_km": 240.0},
     Text("more, longer deltas")),
    (r"\b(marsh(es|land)?|marshy|swamps?|swampy|swamplands?|bayous?|"
     r"wetlands?|fens?|fenlands?|bogs?|boggy|peat ?lands?|peat ?bogs?|"
     r"mires?|muskeg|moors?|moorlands?|reed ?beds?|drowned lowlands?)\b",
     {"floodplain_development": 1.45, "runoff_infiltration_scale": 0.6,
      "wetland_cover": 1.8},
     Text("broad wetlands and standing water")),
    (r"\b(great lakes?|many lakes?|lots of lakes|lakes everywhere|lake ?districts?|lake country|"
     r"a thousand lakes?|inland waters)\b",
     {"lake_min_area_km2": 2500.0, "lake_min_depth_m": 35.0,
      "glacial_lake_density": 1.7},
     Text("stronger glacial lake imprint; lower substantial-lake thresholds")),
    (r"\b(salt lakes?|salt ?pans?|playas?|dry lake|soda lakes?|"
     r"bitter lakes?|closed basins?)\b",
     {"lake_closed_salinity_aridity": 0.62, "lake_evaporation_scale": 1.45},
     Text("salt pans and closed, saline basins")),
    (r"\b(oases|oasis|artesian|well ?water|underground rivers?|"
     r"aquifers?|water beneath the sand)\b",
     {"groundwater_baseflow_fraction": 0.82, "runoff_infiltration_scale": 1.05},
     Text("strong groundwater, springs and oases")),
    (r"\b(wadis?|arroyos?|dry riverbeds?|seasonal rivers?|ephemeral "
     r"(rivers?|streams?)|rivers? that vanish)\b",
     {"river_perennial_min_fraction": 0.22,
      "groundwater_baseflow_fraction": 0.42},
     Text("seasonal rivers that fail in the dry season")),
    (r"\b(meltwater|glacier-?fed|snowmelt|the thaw|fed by the snows?)\b",
     {"glacier_melt_mm_yr": 520.0, "snowmelt_factor_mm_c_day": 4.2},
     Text("glacier- and snowmelt-fed rivers")),
    (r"\b(moraines?|drumlins?|scoured by ice|glacial lakes?|erratics?|"
     r"ice-?carved)\b",
     {"glacial_history_strength": 1.5, "glacial_max_erosion_m": 245.0,
      "glacial_lake_density": 1.8},
     Text("a heavier glacial legacy")),
    (r"\b(never glaciated|the ice never came|no ice has ever)\b",
     {"glaciation_enabled": False},
     Text("no glacial history at all")),
    (r"\b(old drainage|ancient rivers?|worn valleys?|"
     r"rivers? older than the mountains)\b",
     {"landscape_erosional_age_myr": 42.0},
     Text("an old, mature drainage network")),
    # --- what grows -------------------------------------------------------
    (r"\b(savannah?s?|grasslands?|veld|plains of grass|grass seas?)\b",
     {"savanna_max_precip_mm": 2100.0},
     Text("a wider savanna belt")),
    (r"\b(steppes?|prairies?|rangeland|short grass)\b",
     {"desert_min_area_km2": 90000.0},
     Text("steppe where small deserts would have been")),
    (r"\b(treeless|bare uplands?|above the tree ?line|windswept moors?|"
     r"nothing grows tall)\b",
     {"treeline_base_m": 3200.0, "treeline_fall_m_per_deg": 70.0},
     Text("a low tree line")),
    (r"\b(forested peaks?|trees to the summit|wooded mountains?|"
     r"forest without end)\b",
     {"treeline_base_m": 5200.0, "treeline_fall_m_per_deg": 42.0},
     Text("a high tree line")),
    (r"\b(reefs?|corals?|atolls?|barrier reef|reef cities)\b",
     {"reef_max_depth_m": 95.0, "reef_min_temp_c": 19.0},
     Text("wide coral reefs")),
    # --- what is in the ground -------------------------------------------
    (r"\b(?:metal[ -]rich mountains?|ore[ -]rich mountains?|"
     r"mountains? rich in (?:metals?|ores?))\b",
     {"resource_mountain_bias": 1.0},
     Text("metal-rich mountains, favouring suitable mountain geology")),
    (r"\b(ore|ores|mines?|mining|iron|gold|silver|mineral wealth|"
     r"rich veins?|deep delvings?)\b",
     {"resource_abundance": 1.5, "resource_min_prospectivity": 0.24},
     Text("rich ore and mineral provinces")),
    (r"\b(barren rock|no metal|resource-?poor|nothing worth digging|"
     r"stone and nothing else)\b",
     {"resource_abundance": 0.6, "resource_min_prospectivity": 0.42},
     Text("a resource-poor crust")),
    # --- the impossible layer --------------------------------------------
    # Themes default to all six enabled, so naming one only means something
    # if the others go quiet. These patterns therefore demand an explicit
    # "all of it is X" phrasing rather than the bare noun.
    (r"\b(sworn to the (sea|deep)|magic of the (deep|sea|tides?)|"
     r"sea-?magic|the deep is the only)\b",
     {"theme_ocean": True, "theme_volcanic": False, "theme_blight": False,
      "theme_fey": False, "theme_frost": False, "theme_fungal": False,},
     Text("an impossible layer that is all sea")),
    (r"\b(born of the fire|magic of the fire|fire ?magic|ash(?:en)? waste(?:land)?s?|"
     r"the mountain's heart|sworn to the fire)\b",
     {"theme_volcanic": True, "theme_ocean": False, "theme_blight": False,
      "theme_fey": False, "theme_frost": False, "theme_fungal": False,},
     Text("an impossible layer that is all fire and ash")),
    (r"\b(sworn to the (wood|forest)|fey ?wood|the wood is alive|"
     r"greenwood magic|magic of the forest)\b",
     {"theme_fey": True, "theme_ocean": False, "theme_volcanic": False,
      "theme_blight": False, "theme_frost": False, "theme_fungal": False,},
     Text("an impossible layer that is all wood")),
    (r"\b(sworn to the (cold|frost|winter)|frost ?magic|winter ?magic|"
     r"the cold is alive)\b",
     {"theme_frost": True, "theme_ocean": False, "theme_volcanic": False,
      "theme_blight": False, "theme_fey": False, "theme_fungal": False,},
     Text("an impossible layer that is all frost")),
    (r"\b(blighted lands?|blighted waste(?:land)?s?|cursed waste(?:land)?s?|the dead lands?|cursed ground|"
     r"the blight)\b",
     {"theme_blight": True, "theme_ocean": False, "theme_volcanic": False,
      "theme_fey": False, "theme_frost": False, "theme_fungal": False,},
     Text("an impossible layer that is all blight")),
    (r"\b(ley ?lines?|ley ?web|lines? of power|the lines run)\b",
     {"draw_leylines": True, "leyline_max_km": 12000.0},
     Text("leylines drawn between places of power")),
    # --- peoples ----------------------------------------------------------
    (r"\b(nomads?|nomadic|herders?|drovers?|the wagon peoples?|following the herds?|"
     r"pastoral\w*)\b",
     {"w_agriculture": 0.30, "w_season": 0.14, "w_highland": 0.12},
     Text("herding rather than cropland deciding where people settle")),
    (r"\b(imperial roads?|highways?|paved roads?|the roads run|"
     r"post ?roads?|a road to every)\b",
     {"build_roads": True, "road_coarsen": 3, "road_wall_elev_m": 4600.0},
     Text("roads solved more finely and pushed over higher ground")),
    (r"\b(no roads|trackless|pathless|roadless|nobody has built a road)\b",
     {"build_roads": False},
     Text("no roads at all")),
    (r"\b(mountain passes?|keeps? in the passes?|the pass is held|"
     r"toll passes?)\b",
     {"pass_min_elev_m": 700.0, "pass_min_climb_m": 420.0},
     Text("keeps held at more of the passes")),
    (r"\b(irrigation|canals?|river farming|flood ?plain farming|"
     r"the canals?|water law)\b",
     {"irrigation_gain": 1.32},
     Text("irrigated farming along desert rivers")),
    # --- the spin ---------------------------------------------------------
    (r"\b(tidally locked|eternal day and night|eyeball (?:world|planet)|"
     r"the sun never moves|permanent (?:day(?:light)?|night|light|dark)(?: side)?|"
     r"one (?:face|side) (?:always )?faces the (?:sun|star))\b",
     {"illumination_mode": "fixed"},
     Text("permanent day/night climate; choose the star-facing point in Planet & climate")),
    # A retrograde rotation is one setting with no number to it, so it gets
    # its own block rather than a place in the planet rows above.
    (r"\b(retrograde|spins? backwards?|turns? backwards?|"
     r"sun rises in the west|turns? the wrong way|spins? the wrong way)\b",
     {"rotation_direction": "retrograde"},
     Text("a retrograde spin: the sun rises in the west and the wind belts mirror")),
)

# --- an axial tilt in degrees -----------------------------------------------
THESIS_SETTING_CUES += (
    (r"\b(barrier islands?|barrier beaches|sand spits?|spits and lagoons|lagoon coasts?|sand cays?)\b",
     {"coastal_deposition":1.65}, Text("stronger sand barriers, spits and reef growth where conditions support them")),
    (r"\b(wave-cut cliffs?|sea cliffs?|sea stacks?|wave erosion|sculpted by waves)\b",
     {"coastal_erosion":1.2}, Text("stronger wave erosion of exposed soft coasts")),
    (r"\b(no coastal erosion|no wave erosion|untouched coastlines?)\b",
     {"coastal_erosion":0.0}, Text("no wave erosion of the generated coast")),
    (r"\b(no coastal deposition|no coastal sand growth)\b",
     {"coastal_deposition":0.0}, Text("no coastal sand and reef growth")),
    (r"\b(continental spines?|parallel mountain ranges|cordilleras?|fold belts?)\b",
     {"range_relief_share":0.65,"range_spacing_km":110.0}, Text("more strongly divided parallel mountain belts")),
    (r"\b(broad river plains?|alluvial plains?|fertile floodplains?)\b",
     {"floodplain_development":1.8}, Text("broader developed floodplains")),
    (r"\b(deep soils?|thick soils?|deep topsoil)\b",
     {"soil_profile_depth_m":4.0}, Text("deeper regional soil profiles")),
    (r"\b(thin soils?|skeletal soils?|shallow topsoil)\b",
     {"soil_profile_depth_m":0.8}, Text("shallower regional soil profiles")),
    (r"\b(highland ores?|mountain mines?)\b",
     {"resource_mountain_bias":1.4}, Text("metal prospects concentrated in suitable mountain geology")),
    (r"\b(smooth sea ?floor|flat abyssal plains?|gentle ocean floor)\b",
     {"oceanic_relief_m":220.0}, Text("smoother ocean-floor relief")),
    (r"\b(rugged sea ?floor|rough ocean floor|rugged abyss)\b",
     {"oceanic_relief_m":1100.0}, Text("rougher ocean-floor relief")),
    (r"\b(slow plates?|sluggish plate motion)\b",
     {"plate_speed_min":0.2,"plate_speed_max":1.3}, Text("slower plate motion")),
    (r"\b(fast plates?|rapid plate motion)\b",
     {"plate_speed_min":1.2,"plate_speed_max":5.5}, Text("faster plate motion")),
)

#
# A tilt is a number, not a phrase, so it is read here rather than given a
# row of its own above: "an axial tilt of 97 degrees", "tilted 97°", "a
# 97-degree tilt", and "like Uranus" or "lying on its side" for Uranus's own
# 98. It lands in the Advanced sheet as an exact axial_tilt_deg. The Seasons
# control steps the tilt too; Advanced wins last (world/composition.py), and
# the reading says so when Seasons is set, so the select never loses quietly.

TILT_FIELD = "axial_tilt_deg"

#: Uranus's tilt, which "like Uranus" and "on its side" ask for.
URANUS_TILT_DEG = 98.0

_TILT_NUMBER = r"(\d{1,3}(?:\.\d+)?)"
#: A number must carry its unit, so "tilted three times" is no tilt.
_TILT_UNIT = r"\s*(?:°|º|-?\s*degrees?\b|deg\b)"

#: A tilt given in degrees, either way round.
THESIS_TILT_PATTERNS = (
    re.compile(r"\b(?:axial tilt|tilt|obliquity|tilted|tipped(?: over)?)"
               r"(?:\s+(?:of|at|by|is|about|around|roughly|nearly|almost|"
               r"some|over|to|far|right))*\s*:?\s*" + _TILT_NUMBER + _TILT_UNIT),
    re.compile(_TILT_NUMBER + _TILT_UNIT
               + r"(?:\s+|-)(?:of\s+)?(?:axial\s+)?(?:tilt|obliquity)\b"),
)

#: A tilt given by naming the planet that has it.
THESIS_TILT_NAMED = re.compile(
    r"\b(?:like uranus|as uranus (?:is|does)|uranus-?like|uranian|"
    r"(?:tilted|lying|lies|lay|laid|tipped|knocked|rolled|turned|rolls|"
    r"spins|spinning)(?: over)? on(?:to)? its side)\b")

#: What the vocabulary publishes for the tilt, as an author types it.
TILT_PHRASES = ("an axial tilt of 97 degrees", "tilted 97°", "a 97-degree tilt",
                "obliquity of 97°", "like Uranus", "tilted on its side",
                "lying on its side")


def tilt_reading(lowered: str) -> List[Dict[str, Any]]:
    """Every axial tilt a description asks for, earliest first.

    Each is ``{"at", "end", "value", "evidence", "named"}``; ``value`` is
    the tilt the words give, before the settings' own bounds.
    """
    hits: List[Dict[str, Any]] = []
    for pattern in THESIS_TILT_PATTERNS:
        for match in pattern.finditer(lowered):
            hits.append({"at": match.start(), "end": match.end(),
                         "value": float(match.group(1)),
                         "evidence": match.group(0).strip(), "named": False})
    for match in THESIS_TILT_NAMED.finditer(lowered):
        hits.append({"at": match.start(), "end": match.end(),
                     "value": URANUS_TILT_DEG, "evidence": match.group(0),
                     "named": True})
    hits.sort(key=lambda hit: (hit["at"], -hit["end"]))
    # One phrase read twice (both patterns can see "tilt of 97°") is one.
    kept: List[Dict[str, Any]] = []
    for hit in hits:
        if kept and hit["at"] < kept[-1]["end"]:
            continue
        kept.append(hit)
    return kept


def _tilt_words(value: float, named: bool) -> str:
    """What a tilt the reading proposes will do, in the reading's voice."""
    from .orbit import effective_obliquity, is_turned_over
    shown = f"{value:g}"
    head = (Text("a planet on its side, tilted {degrees}° as Uranus is", degrees=shown)
            if named else Text("an axial tilt of {degrees}°", degrees=shown))
    if is_turned_over(value):
        return Text("{tilt}: past 90° the planet lies turned over and spins "
                    "against its orbit, with the seasons of a tilt of {seasons}°",
                    tilt=head, seasons=f"{effective_obliquity(value):g}")
    if value >= 54.0:
        return Text("{tilt}: the poles take more sun across the year than the "
                    "equator", tilt=head)
    return head

#: What a thesis may ask for that CartoVox does not model. Saying so is the
#: point: the reading used to answer these with silence, which reads as
#: agreement. Each is reported as author canon — kept with the world, never
#: simulated — with the reason in the model's own words.
#: Words that ask for a disc world rather than a globe: the reading says
#: ``world_shape: "disc"`` and points at Create's A disc world.
DISC_WORLD_WORDS = (r"\b(flat world|flat earth|flat disc|flat disk|disc world|discworld|"
                    r"disc-world|disk world|diskworld|disk-world|disc-shaped world|"
                    r"world is a disc|world is a disk|edge of the world|world's edge|"
                    r"worlds edge|falls off the edge|fall off the edge|rimfall)\b")

THESIS_UNSUPPORTED = (
    (r"\b(two moons|twin moons|three moons|second moon|many moons|several moons|multiple moons|"
     r"moons hang)\b",
     Text("Create shapes one dominant moon. After the build, add up to eight more "
          "in Sky & planet, Sky setup: their tides add to the coast's, and a check "
          "says whether the moons keep their orbits.")),
    # A flat, round world with an Edge is a disc world (world/disc_worlds.py):
    # the reading points at its own way to begin, as it does at Exomoon mode.
    (DISC_WORLD_WORDS,
     Text("A flat world with an Edge is its own way to begin: Create, A disc "
          "world. Its climate runs in rings from the hub to the rim.")),
    (r"\b(hollow world|world on the back of|world tree|infinite plane)\b",
     Text("CartoVox builds globes and disc worlds. A hollow or stacked world can "
          "be part of your story, but the maps can't show it.")),
    (r"\b(no sun|sunless|starless sky|the sun went out)\b",
     Text("Without a sun there is no climate to work out: sunlight drives "
          "everything CartoVox simulates. Keep it in your story.")),
    (r"\b(seas? of (methane|ammonia|acid)|not water|liquid methane)\b",
     Text("Seas and rivers are always water here. Methane or acid seas can be "
          "part of your story, but not something you can set.")),
    # Earth's own names: a tester wrote "Earth-like but with no Atlantic"
    # and heard nothing back about the Atlantic.
    (r"\b(atlantic|pacific|indian ocean|europe|africa|asia|eurasia|"
     r"the americas|north america|south america|australia|antarctica)\b",
     Text("CartoVox builds new geography, so Earth's own oceans and continents "
          "can't be named, added or left out. Describe the shape instead (an "
          "inner sea, twin continents, an ocean too wide to cross), or import "
          "a map of your own.")),
    # A genre is a mood, not a landform; the reading says so rather than
    # passing over the first words of a description in silence.
    (r"\b(high fantasy|low fantasy|grimdark|sword[- ]and[- ](?:sandal|sorcery)|"
     r"steampunk|science fantasy|sci-?fi|space opera|post-?apocalyptic|"
     r"dark fantasy|epic fantasy)\b",
     Text("A genre doesn't shape the ground by itself. Say what the land, "
          "climate and peoples are like, or begin from one under Start from "
          "a genre.")),
    (r"\b(floating islands?|sky ?islands?|islands? in the sky|"
     r"levitating (rock|stone|land))\b",
     Text("CartoVox can't build floating land as terrain. It can be one of the "
          "world's places of power, and part of your own lore.")),
    # A habitable moon of a giant planet: the audit's Vessa. Exomoon mode
    # builds it (world/exomoon.py); the reading points at the switch rather
    # than turning it on, since "gas giant" in a brief is as often scenery.
    (r"\b(gas giant|ice giant|giant host|host planet|moon of a giant|"
     r"moon of the giant)\b",
     Text("A moon of a giant planet is set in Planet & climate: turn on This "
          "world orbits a giant planet under Star, orbit & moon. The host then "
          "sets the day, year and tilt, eclipses the near side and raises the "
          "tides.")),
    (r"\b(pair is separating|pairs are separating|continents are separating|"
     r"drifting apart|rifting apart|pulling apart|approaching collision|"
     r"on a collision course|colliding continents|continents colliding|"
     r"converging continents)\b",
     Text("Which continents drift apart or close in isn't read from the "
          "description. Tectonics → Tectonic Director draws plate motions by "
          "hand.")),
    (r"\b(temperate continents?|tropical continents?|warm continents?|"
     r"cold continents?|frozen continents?|icy continents?|arid continents?|"
     r"desert continents?|jungle continents?)\b",
     Text("The climate of one particular continent isn't something CartoVox "
          "can aim at yet: its latitude decides it. A placed climate (“a cold "
          "north”) steers part of the land.")),
    # An exact count of polities is the one number authors most often ask
    # for and the one the pipeline cannot promise. Continents are counted on
    # the structural preview, before any people exist; realms are grown
    # afterwards from travel cost over the finished geography, so there is
    # nothing to score at the moment a seed is chosen. Saying so beats the
    # silence a tester read as "the words are not in the vocabulary".
    (r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
     r"[0-9]{1,3})\s+(?:\w+\s+)?"
     r"(?:realms?|kingdoms?|territor(?:y|ies)|regions?|nations?|states?|"
     r"polities|empires?|duch(?:y|ies)|principalit(?:y|ies)|factions?)\b",
     Text("An exact number of realms is not something CartoVox can aim at: "
          "realms grow out of the finished land. Peoples density sets how "
          "crowded the world is, from a few realms to many. Once the world is "
          "built, rename or merge them in Nations.")),
    # Said, not silent: an author who wrote "ancient observatories" should
    # see that the word was understood, and what it was understood to mean.
    (ANCIENT_BUILT,
     Text("“Ancient” here is the age of what was built and of its history, "
          "not of the land, so it does not make the terrain old or eroded. "
          "Keep the buildings in your lore, or place them on the map with a "
          "story pin.")),
)

# --- climates with a place ---------------------------------------------------
#
# "When I say there is a large desert in the center of the continent (which
# is the main location in the world), it never inserts a desert." The reading
# heard "desert" and offered an arid planet. A climate with a place and a
# size is a zone (`world.climate_zones`), and these phrases propose one.

_ZONE_CLIMATE_WORDS = (
    ("desert", r"deserts?|sand ?seas?|dune ?seas?|dunes|waste(?:land)?s?|badlands"),
    ("dry", r"steppes?|dry grasslands?|scrublands?|drylands?"),
    ("wet", r"rain ?forests?|jungles?|swamps?|marshes|marshlands?|wetlands?"),
    ("cold", r"tundras?|ice ?fields?|(?:frozen|frostbound|icebound|glacial|frostbitten) waste(?:land)?s?|snowfields?"),
)
_ZONE_SIZE = (r"(?:(?P<size>small|little|modest|large|big|great|huge|vast|"
              r"immense|enormous|wide|sprawling|broad)\s+)?")
_ZONE_WHERE = (r"(?P<where>cent(?:re|er)|middle|heart|interior|core|"
               r"north(?:ern)?|south(?:ern)?|east(?:ern)?|west(?:ern)?)\b"
               r"(?![ -](?:east|west)(?:ern)?\b)")
_ZONE_OF = (r"(?:\s+(?:part|half|third|reaches|lands))?(?:\s+of\s+(?:the\s+|"
            r"this\s+|our\s+|its\s+)?(?:\w+\s+)?(?:continent|land|landmass|"
            r"world|mainland|realm|map))?")


def _zone_patterns():
    for climate, words in _ZONE_CLIMATE_WORDS:
        kind = f"(?P<kind>{words})"
        yield climate, re.compile(
            r"\b" + _ZONE_SIZE + kind + r"\s+(?:that\s+)?(?:lies\s+|sits\s+|"
            r"stretches\s+|spreads\s+|runs\s+)?(?:in|at|across|over|covering|"
            r"covers|fills|filling|dominates|dominating|through)\s+(?:the\s+|"
            r"its\s+)?(?:very\s+)?" + _ZONE_WHERE + _ZONE_OF)
        yield climate, re.compile(
            r"\b(?:the\s+)?" + _ZONE_WHERE + _ZONE_OF + r"\s+(?:is|are|holds|"
            r"has|becomes)\s+(?:a\s+|an\s+|one\s+)?" + _ZONE_SIZE + kind + r"\b")
        yield climate, re.compile(
            r"\b" + _ZONE_SIZE + kind + r"\s+(?P<where>heart|interior|core)\b")
        yield climate, re.compile(
            r"\b" + _ZONE_SIZE + r"(?P<where>central|northern|southern|eastern|"
            r"western)\s+" + kind + r"\b")


_ZONE_PATTERNS = tuple(_zone_patterns())
_ZONE_WHERE_WORDS = {
    "centre": "centre", "center": "centre", "middle": "centre",
    "heart": "centre", "interior": "centre", "core": "centre",
    "central": "centre", "north": "north", "northern": "north",
    "south": "south", "southern": "south", "east": "east",
    "eastern": "east", "west": "west", "western": "west",
}
_ZONE_SIZE_WORDS = {
    "small": "small", "little": "small", "modest": "small",
    "large": "large", "big": "large", "great": "large", "wide": "large",
    "broad": "large", "huge": "vast", "vast": "vast", "immense": "vast",
    "enormous": "vast", "sprawling": "vast",
}


def zone_matches(lowered: str) -> List[Dict[str, Any]]:
    """Every placed climate the text asks for, first mention of each."""
    found: List[Dict[str, Any]] = []
    from .region_briefs import qualified_waste_spans
    qualified_wastes = qualified_waste_spans(lowered)
    for climate, pattern in _ZONE_PATTERNS:
        for match in pattern.finditer(lowered):
            if climate == "desert" and any(
                    match.start("kind") < end and start < match.end("kind")
                    for start, end in qualified_wastes):
                continue
            if any(match.start() < row["end"] and row["start"] < match.end()
                   for row in found):
                continue
            where = _ZONE_WHERE_WORDS.get(match.group("where"), "centre")
            size = _ZONE_SIZE_WORDS.get(match.group("size") or "", "medium")
            found.append({"start": match.start(), "end": match.end(),
                          "evidence": match.group(0).strip(),
                          "zone": {"climate": climate, "where": where,
                                   "size": size}})
    found.sort(key=lambda row: row["start"])
    seen, unique = set(), []
    for row in found:
        key = (row["zone"]["climate"], row["zone"]["where"])
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return unique


#: A negating word within a few words before a cue phrase: "few deserts",
#: "no jungles", "hardly any ice". Only cues with a stated opposite flip.
_NEGATION = re.compile(
    r"\b(no|few|fewer|less|little|without|hardly any|scarcely any|not many|"
    r"never|lacks?|lacking|free of|rarely|barely any|none of the)"
    r"\b(?:\s+(?:[a-z]+|,))?\s*$"
)

#: "Not an eternal winter", "it isn't a land of endless summer": a refusal of
#: a year without seasons, never the wish for one.
_DENIES_HELD_SEASON = re.compile(
    r"\b(?:(?:no|without)(?:\s+(?:an?|any|the|such))?|(?:not|never|\w+n['’]t)(?:\s+(?:an?|the|in|of|quite|really|"
    r"some|any|have|(?:land|world|place|realm|country|age|time)s?))*)\s*$")

#: What the opposite of a cue is, and how to say the negated request back.
THESIS_INVERSE = {
    ("climate.wetness", "arid"): ("lush", Text("few deserts, a lush world")),
    ("climate.wetness", "lush"): ("arid", Text("little rain, an arid world")),
    ("climate.temperature", "cold"): ("warm", Text("little ice, a warm world")),
    ("climate.temperature", "warm"): ("cold", Text("little warmth, a cold world")),
    ("climate.seasonality", "extreme"): ("gentle", Text("gentle, even seasons")),
    ("climate.seasonality", "gentle"): ("extreme", Text("extreme seasons")),
    ("geology.mountains", "towering"): ("subtle", Text("no great mountains")),
    ("geology.mountains", "subtle"): ("towering", Text("towering mountains")),
    ("civilisation.density", "dense"): ("sparse", Text("few people, sparse frontiers")),
    ("civilisation.density", "sparse"): ("dense", Text("a dense, settled world")),
    ("civilisation.maritime", "dominant"): ("inland", Text("little seafaring")),
    ("civilisation.maritime", "inland"): ("dominant", Text("a seafaring world")),
    ("hydrology.great_rivers", "many"): ("few", Text("few rivers")),
    ("hydrology.great_rivers", "few"): ("many", Text("many river systems")),
    ("topology.land_fraction", "low"): ("high", Text("a land-rich world")),
    ("topology.land_fraction", "high"): ("low", Text("little land")),
}

THESIS_ADVICE = {
    "geography": Text("Name a landform or a climate — an inner sea, fjords, a "
                      "desert interior — and the reading can set the shape "
                      "controls from it."),
    "people": Text("Say how people live with it: seafaring, a dense old "
                   "heartland, a sparse frontier."),
    "map": Text("Say what the map must show: a strait, a delta, where the ice "
                "ends. Whatever CartoVox can't measure is left for you to judge."),
    "length": Text("Two or three sentences work best: what the world is, what "
                   "is scarce or contested, and what the map must show."),
}

#: Silhouettes that say how many continents there are. A count stated
#: elsewhere in the description wins over them; an archipelago (None) beside
#: one becomes islands among the continents.
_COUNTED_SILHOUETTES = {"pangaea": 1, "twin_hemispheres": 2, "archipelago": None}

#: Which brief control each cue field lives in, for the client's Apply.
THESIS_FIELD_CONTROLS = {
    "topology.archetype": "header-preset-select",
    "topology.land_fraction": "brief-land",
    "climate.temperature": "brief-temperature",
    "climate.wetness": "brief-wetness",
    "climate.seasonality": "brief-seasons",
    "climate.forests": "brief-forests",
    "geology.age": "brief-geology-age",
    "geology.mountains": "brief-mountains",
    "geology.coasts": "brief-coasts",
    "civilisation.maritime": "brief-maritime",
    "civilisation.overseas_contact": "brief-contact",
    "topology.ocean_divide": "brief-ocean-divide",
    "civilisation.density": "brief-density",
    "civilisation.lore": "brief-lore",
    "hydrology.great_rivers": "brief-rivers",
    "magic.prevalence": "brief-magic",
    "story_frame": "brief-story-frame",
}

#: What the brief's Forests control asks of `forest_cover`.
FOREST_COVER = {"open": 0.55, "abundant": 1.7}


def _brief_value(brief: Dict[str, Any], field: str) -> Any:
    if "." not in field:
        return brief.get(field)
    section, key = field.split(".", 1)
    value = (brief.get(section) or {}).get(key)
    if field == "topology.land_fraction":
        return _land_band(value)
    return value


def _matches(table, lowered: str):
    """Every phrase family that fires, with where in the text it fired.

    Position matters: the old reading took the first row in the *table*,
    so a thesis whose first sentence said "ancient, worn down" and whose
    third said "volcanic" was read as young, because `young` was written
    higher up. What the author wrote first is the better answer.

    Every occurrence is yielded, not just the first. One pattern holds a
    family of synonyms, so "permafrost and tundra" fires the same row twice;
    searching once saw permafrost and never knew tundra was there, which
    left the reading unable to tell the author that their second word was
    understood. Callers still take the earliest as the winner.
    """
    for row in table:
        for match in re.finditer(row[0], lowered):
            yield match, row


def _negated(lowered: str, match) -> Optional[str]:
    """The negating phrase just before a cue, if there is one."""
    window = lowered[max(0, match.start() - 40):match.start()]
    negation = _NEGATION.search(window)
    if not negation:
        return None
    return lowered[max(0, match.start() - 40):match.end()][negation.start():]


#: A refusal of a land shape: "no inland sea", "without an archipelago".
#: Narrower than `_NEGATION`, whose "little" and "few" are sizes here: "a
#: little inland sea" asks for one.
_SILHOUETTE_DENIAL = re.compile(
    r"\b(?:no|not an?|never an?|without(?: an?| any)?|free of|lacks?(?: an?)?|"
    r"lacking(?: an?)?|none of the)\s+(?:[a-z]+\s+)?$")


def _denies_silhouette(lowered: str, match) -> Optional[str]:
    """The refusal just before a land-shape cue, quoted with it, if any."""
    window = lowered[max(0, match.start() - 40):match.start()]
    denial = _SILHOUETTE_DENIAL.search(window)
    if not denial:
        return None
    return lowered[max(0, match.start() - 40):match.end()][denial.start():]


def _resolved_config(brief: Dict[str, Any], planet_profile: Optional[str],
                     settings: Optional[Dict[str, Any]]):
    """The config an Advanced cue is judged against: what the run would use.

    The generator's own composition (world/composition.py): the land shape,
    the planet type, the brief's choices on top of them, and the author's
    Advanced changes last.
    """
    from .composition import compose
    return compose(brief, planet_profile, settings)["config"]


def _same_setting(current: Any, wanted: Any) -> bool:
    if isinstance(wanted, bool) or isinstance(current, bool):
        return bool(current) == bool(wanted)
    try:
        return abs(float(current) - float(wanted)) <= 1e-6
    except (TypeError, ValueError):
        return str(current) == str(wanted)


def _echo(field: str, control: str, start: int, evidence: str, label: str,
          won: str, *, same: bool) -> Dict[str, Any]:
    """Report a phrase that was recognised but did not get to set the control.

    One control takes one request, so a second phrase aiming at the same
    control is dropped. Dropping it silently is indistinguishable from not
    knowing the word, which teaches authors to stop using words that work.
    Two cases read differently: an echo agrees with the phrase that won and
    needs nothing, a clash asks for something else and the author has to
    choose.
    """
    note = (Text("“{said}” says the same as “{won}”, which is already set",
                 said=evidence, won=won)
            if same else
            Text("“{said}” asks for {label}, but “{won}” comes first in your "
                 "description, so that is the one used", said=evidence,
                 label=label, won=won))
    return {"kind": "echo", "field": field, "control": control, "at": start,
            "evidence": evidence, "label": label, "agrees_with": won,
            "same": same, "note": note}


#: Words that ask each zone for a character of its own.
_ZONE_CHARACTER = re.compile(
    r"\b(landscapes?|terrains?|features|biomes?|scenery|own (?:climate|"
    r"weather|temperature))\b", re.I)


def _zone_cue(grouping: Dict[str, Any], continent: Optional[Dict[str, Any]],
              cfg: Any, text: str) -> Tuple[Dict[str, Any], List[str]]:
    """The Advanced cue a zones sentence proposes, and what it cannot do.

    Three numbers reach the geography: how many zones, how many sit toward
    the poles, and how many are beyond reach. Everything else a zones
    sentence says is reported, not dropped.
    """
    from .tectonics import ISOLATION_GAP_KM
    zones, cold, cut_off = (grouping["zones"], grouping["cold"],
                            grouping["isolated"])
    values = {"continent_zones": zones, "continent_cold_zones": cold,
              "continent_isolated_zones": cut_off}
    parts = [Text("{count} zones of continents, with wider sea between zones "
                  "than within them", count=zones)]
    if cold:
        parts.append(Text("{count} cold, toward the poles", count=cold))
    if cut_off:
        parts.append(Text("{count} beyond reach: {gap} km of open ocean around "
                          "them and no sea lane in or out", count=cut_off,
                          gap=Figure(ISOLATION_GAP_KM, ",.0f")))
    notes = list(grouping["notes"])
    per = grouping.get("per_zone")
    made = grouping.get("continents")
    if made and continent and made != int(continent.get("target", 0)):
        notes.append(Text("“{said}” makes {made} continents, not {target}: the "
                          "continent count comes from the count, and the zones "
                          "share it out.", said=grouping['evidence'], made=made,
                          target=continent['target']))
    elif made and not continent:
        notes.append(Text("“{said}” makes {made} continents: add a continent "
                          "count ({made} continents) so the geography lays that "
                          "many down.", said=grouping['evidence'], made=made))
    if per and continent and per * zones != int(continent.get("target", 0)):
        notes.append(Text("{zones} zones of {per} continents make {made}, not "
                          "{target}: the continent count comes from the count, "
                          "and each zone gets its share of it.", zones=zones,
                          per=per, made=per * zones, target=continent['target']))
    elif per and not continent:
        notes.append(Text("{zones} zones of {per} continents each: add a "
                          "continent count ({made} continents) so the geography "
                          "lays that many down.", zones=zones, per=per,
                          made=per * zones))
    if cold > 2:
        notes.append(Text("A world has two poles: cold zones past the second sit "
                          "at high latitude between them."))
    if _ZONE_CHARACTER.search(text):
        notes.append(Text("Each zone takes its temperature from its latitude — "
                          "cold ones at the poles, the rest spread from north to "
                          "south — but its landscape comes from the simulation, "
                          "not from being a zone. To give one zone a desert or a "
                          "mountain spine, draw a described region over it in the "
                          "Sculptor."))
    current = {name: int(getattr(cfg, name, 0) or 0) for name in values}
    return ({"kind": "setting", "at": grouping["at"],
             "field": "settings." + "+".join(sorted(values)),
             "control": "settings-body", "value": values,
             "label": Joined(parts, "; "), "evidence": grouping["evidence"],
             "current": current,
             "agrees": all(current[name] == value
                           for name, value in values.items())}, notes)


#: What a size ranking is measured as, said beside the check it becomes.
GRADED_NOTE = Text("Measured as the larger half of the major continents at "
                   "least twice the area of the smaller half; how many of "
                   "each size is not checked.")


def _shape_check_cues(text: str, brief: Dict[str, Any], counts: Dict[str, Any],
                      archipelago_hits: List[tuple], echoes: List[Dict[str, Any]],
                      skip: Sequence[Tuple[int, int]]) -> List[Dict[str, Any]]:
    """Shape requests the search can measure, offered as Prefer checks.

    The size ranks a description gives its continents, archipelagos beside a
    stated continent count, and the phrases of world/thesis_checks.py. One
    request per measure; a later phrase for the same measure is an echo.
    """
    from .thesis_checks import GRADED_RULE, ISLANDS_RULE, check_cue, read_checks
    cues: List[Dict[str, Any]] = []
    sizes = counts["sizes"]
    if counts["graded"]:
        first, last = sizes[0], sizes[-1]
        cue = check_cue(GRADED_RULE, "large and small continents",
                        at=first["start"], brief=brief,
                        evidence=text[first["start"]:last["end"]],
                        approximate=True, note=GRADED_NOTE)
        if cue:
            cue["span"] = [first["start"], last["end"]]
            cues.append(cue)
    if archipelago_hits:
        start, evidence = archipelago_hits[0]
        cue = check_cue(ISLANDS_RULE, "many islands among the continents",
                        at=start, evidence=evidence, brief=brief)
        if cue:
            cues.append(cue)
    found, _spans = read_checks(text, brief, skip=skip, counted=counts["spans"])
    held = {cue["field"]: cue for cue in cues}
    for cue in found:
        won = held.get(cue["field"])
        if won is None:
            held[cue["field"]] = cue
            cues.append(cue)
        elif cue["evidence"] != won["evidence"]:
            echoes.append(_echo(cue["field"], "brief-prefer", cue["at"],
                                cue["evidence"], cue["label"], won["evidence"],
                                same=cue["value"] == won["value"]))
    return cues


def _setting_words(value: Any) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, (int, float)):
        return f"{value:g}"
    return str(value)


def _mark_overrides(cues: List[Dict[str, Any]], settings: Any,
                    touched: Optional[Sequence[str]]) -> None:
    """Say which suggestions would replace something set by hand.

    A Must have or Prefer the author wrote (Limits), an Advanced value they
    changed, or a brief control they chose: applying the suggestion would
    replace it, so it says so, and Apply all leaves it out.
    """
    advanced = settings if isinstance(settings, Mapping) else {}
    chosen = {str(item) for item in touched or []}
    for cue in cues:
        if cue.get("agrees"):
            continue
        field = str(cue.get("field") or "")
        if field.startswith(("must_have.", "prefer.")):
            if cue.get("replace_rules"):
                cue["overrides"] = {"by": "limits",
                                    "current": "; ".join(cue["replace_rules"])}
        elif cue.get("kind") == "setting" and isinstance(cue.get("value"), Mapping):
            held = [f"{name.replace('_', ' ')} {_setting_words(advanced[name])}"
                    for name, value in cue["value"].items()
                    if name in advanced and not _same_setting(advanced[name], value)]
            if held:
                cue["overrides"] = {"by": "advanced", "current": ", ".join(held)}
        elif cue.get("kind") == "planet" and "planet-pills" in chosen:
            from .planet_classes import PLANET_PROFILES
            current = cue.get("current")
            name = next((entry["name"] for entry in PLANET_PROFILES if entry["profile_id"] == current), current)
            cue["overrides"] = {"by": "brief", "current": name}
        elif (cue.get("kind") == "brief" and cue.get("control") in chosen
              and field in BRIEF_FIELDS):
            current = cue.get("current")
            if field == "topology.land_fraction":
                current = _land_band(current)
            held = BRIEF_FIELDS[field]
            label = held.option_label(current)
            cue["overrides"] = {"by": "brief", "current": _word(held, label)
                                if current in held.values else label}


# A candidate may contain a narrow channel, but the brief cannot place one
# between specific landmasses or require their compass alignment.
_NORTH_SOUTH = re.compile(r"\b(?:north\s*[-–/]\s*south|south\s*[-–/]\s*north)\b")
_PLACED_ISLANDS = re.compile(
    # Floating isles are placed as authored places of power by thesis_places.
    r"(?<!\bfloating )\b(?:volcanic\s+)?(?:islands|isles|archipelagos?)\s+(?:in|to) the "
    r"(?:north|south|east|west)\b")
_SCOPED_GEOGRAPHY = re.compile(
    r"\s+(?P<detail>empire(?:\s+with(?:\s+\w+){0,3}\s+rivers?)?"
    r"|(?:and|with)(?:\s+\w+){0,3}\s+(?:fjords?|rivers?))\b")


_LOCAL_DIRECTION = r"(?:north(?:[ -]?(?:east|west))?|south(?:[ -]?(?:east|west))?|east|west)"
_LOCAL_AREA = rf"{_LOCAL_DIRECTION}(?:ern)?\s+(?:coast|shore|peninsula|island|continent|region)"
_LOCAL_MONSOON = re.compile(
    rf"\b(?:(?:only\s+)?(?:the\s+)?{_LOCAL_AREA}\s+"
    rf"(?:has|gets|experiences)\s+(?:a\s+)?monsoons?|"
    rf"monsoons?\s+(?:only\s+)?(?:in|on|along)\s+(?:the\s+)?{_LOCAL_AREA})\b"
)

# An explicit contrast or an adjective tied to a particular landform cannot
# justify a whole-world climate cue. These phrases don't locate a site by
# coordinates or give an existing whole-continent zone its usual wording.
_LOCAL_CLIMATE_ADJECTIVE = r"(?:tropical|dry|cold|humid|warm|wet|temperate)"
_UNMODELED_LOCAL_CLIMATE = (
    re.compile(rf"\b{_LOCAL_CLIMATE_ADJECTIVE}\s+{_LOCAL_DIRECTION}\s+"
               rf"(?:and|with|but|while)\s+(?:(?:a|an|the)\s+)?"
               rf"{_LOCAL_CLIMATE_ADJECTIVE}\s+{_LOCAL_DIRECTION}\b"),
    re.compile(r"\b(?:the\s+)?(?:coast|shore)\s+is\s+mediterranean(?:\s+climate)?\b"),
    re.compile(r"\b(?:the\s+)?inland\s+plateau\s+is\s+tundra\b"),
    re.compile(rf"\b(?:long|short|bitter)\s+winters?\s+(?:in|on|along)\s+"
               rf"(?:the\s+)?{_LOCAL_AREA}\b"),
    re.compile(rf"\b(?:marsh(?:es)?|marshlands?|wetlands?)\s+only\s+on\s+"
               rf"(?:its|the)\s+{_LOCAL_DIRECTION}(?:ern)?\s+bank\b"),
)


_RAGGED_COAST = r"(?:ragged|rugged|jagged|broken|shattered|craggy)\s+(?:coast(?:line)?|shore)s?"
_DIRECTIONAL_LAND = rf"(?:(?:the|its)\s+)?{_LOCAL_DIRECTION}(?:ern)?\s+(?:continent|island|peninsula|region)"
# Use the original prose for a capitalized named landmass. A generic location
# ("the whole world") must never become a false local match.
_NAMED_LAND = r"(?:[^\W\da-z_]\w*(?:[-’']\w+)*)(?: +[^\W\da-z_]\w*(?:[-’']\w+)*)?"
_LAND_SCOPE = rf"(?:(?i:{_DIRECTIONAL_LAND})|(?i:(?:the\s+)?continent\s+of\s+)?{_NAMED_LAND})"
_LOCAL_COAST = re.compile(
    rf"\b(?:{_LAND_SCOPE}(?i:\s+(?:has|holds)\s+(?:a\s+)?{_RAGGED_COAST})|"
    rf"(?i:{_RAGGED_COAST}\s+(?:on|of|along)\s+){_LAND_SCOPE})\b"
)


def _local_geology(text):
    from .story_contract import NUMBER
    island_count = rf"{NUMBER}\s+volcanic\s+(?:islands|isles)"
    volcanic = re.compile(
        rf"\b(?:{_LOCAL_DIRECTION}(?:ern)?\s+chain\s+(?:of|has|holds)\s+{island_count}|"
        rf"{island_count}\s+(?:in|to)\s+(?:the\s+)?{_LOCAL_DIRECTION})\b", re.I)
    for pattern, kind, note in (
        (_LOCAL_COAST, "coast", Text("The brief cannot reshape the coastline of just that landmass.")),
        (volcanic, "volcanic", Text("A pinned hotspot sets where a track starts and how many links it has. "
                                    "Land and sea determine which links become islands.")),
    ):
        for match in pattern.finditer(text):
            yield match, kind, note


def _optional_geology_proxies(limits, cues, brief, cfg):
    # These offers live outside normal cues, the build ledger, and bulk apply.
    fields = {cue["field"] for cue in cues}
    offered = {}
    for limit in limits:
        proxy = limit.get("local_detail")
        if proxy == "coast" and "geology.coasts" not in fields:
            if _brief_value(brief, "geology.coasts") != "broken":
                offered[proxy] = {"kind": "brief", "field": "geology.coasts",
                                  "control": THESIS_FIELD_CONTROLS["geology.coasts"],
                                  "value": "broken", "label": Text("Also make coasts ragged worldwide?")}
        elif proxy == "volcanic":
            values = _GLOBAL_VOLCANIC_CHAINS
            field = "settings." + "+".join(sorted(values))
            setting_overlap = any(set(values) & set(cue["value"]) for cue in cues
                                  if cue["kind"] == "setting")
            if not setting_overlap and not all(_same_setting(getattr(cfg, key), value)
                                                for key, value in values.items()):
                offered[proxy] = {"kind": "setting", "field": field, "control": "settings-body",
                                  "value": dict(values),
                                  "label": Text("Also encourage volcanic island chains worldwide?")}
    return list(offered.values())


def _relative_shape_limits(text, scoped, counts, local_geology):
    """Tell the reader which geography was requested but could not be set."""
    limits = []

    def note(match, detail, *, mask=True, group=0):
        limits.append({"at": match.start(group), "evidence": match.group(group), "label": "",
                       "note": detail, "mask": mask})

    strait = _RELATIVE_STRAIT.search(text)
    if strait and (counts["total"] or re.search(
            r"\b(?:continents|landmasses)\b[^.;!?]*$", text[:strait.start()])):
        note(strait, Text("The brief cannot guarantee a strait of the requested width or weather "
                          "between these continents. Inspect the channels on your candidates."))
    axis = _NORTH_SOUTH.search(text) if counts["total"] else None
    if axis is None and counts["total"]:
        # "The southern one ... the north ..." describes a pair's position,
        # even without a literal phrase like "north–south".
        directions = {match.group("where").removesuffix("ern") for match in scoped}
        if {"north", "south"} <= directions:
            axis = re.search(r"\b(?:north(?:ern)?|south(?:ern)?) (?:one|continent)\b", text)
    if axis:
        note(axis, Text("The brief cannot guarantee which continent lies north or south. "
                        "Review the proposed climate areas on the candidate map."), mask=False)
    local_geology = list(local_geology)
    islands = _PLACED_ISLANDS.search(text)
    if islands and not any(match.start() < islands.end() and islands.start() < match.end()
                           for match, _, _ in local_geology):
        note(islands, Text("The brief cannot place groups of islands in the requested direction. "
                           "Check their position on the candidate map."))
    for monsoon in _LOCAL_MONSOON.finditer(text):
        note(monsoon, Text("The brief cannot set a monsoon for just one area. "
                           "This request stays in your description."))
    for pattern in _UNMODELED_LOCAL_CLIMATE:
        for local in pattern.finditer(text):
            note(local, Text("This local request stays in your description. "
                             "The brief has no setting for it at that location."))
    for match, kind, detail in local_geology:
        note(match, detail)
        limits[-1]["local_detail"] = kind
    for scope in scoped:
        if scope.group("feature").split()[1].startswith("desert"):
            note(scope, Text("A placed desert steers rainfall. Its temperature still follows "
                             "the local climate."), mask=False, group="feature")
        local = _SCOPED_GEOGRAPHY.match(text, scope.end())
        if local:
            note(local, Text("The brief keeps these details with the area you described. "
                             "Place them by hand to give them an exact location."), group="detail")
    return limits


def _scope_temperature_proposals(places, scoped, echoes):
    """Opposite local temperatures only compete at the same map direction."""
    by_start = {match.start(): match for match in scoped}
    first = {}
    kept = []
    for proposal in places["proposals"]:
        match = by_start.get(proposal["at"])
        if match:
            direction = proposal["where"]
            temperature = "cold" if proposal["feature"].lower().startswith("cold ") else "warm"
            earlier = first.setdefault(direction, (temperature, proposal))
            if earlier[0] != temperature:
                echoes.append(_echo(f"region_briefs.temperature.{direction}", "brief-placed-features",
                                    proposal["at"], match.group(0), proposal["feature"],
                                    earlier[1]["evidence"], same=False))
                continue
        kept.append(proposal)
    places["proposals"] = kept


def read_thesis(thesis: Any, raw_brief: Optional[Dict[str, Any]] = None,
                settings: Optional[Dict[str, Any]] = None,
                planet_profile: Optional[str] = None, placement_anchors=None,
                output_options=None,
                touched: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Say what a thesis implies, and where the controls disagree with it.

    A thesis used to be prose the generator never read. This reads it the
    same way an editor would — for landforms, climates, ways of life and
    the thing the map must show — and reports each cue against the
    structured brief, so the author can apply it or reword the sentence.
    Nothing here changes the brief on its own.

    A cue lands on the highest-level control that carries its meaning: a
    brief control where one exists, a whole planet profile where the phrase
    names a planet, and an Advanced field where only the Advanced sheet can
    say it. What CartoVox cannot model at all is reported too, rather than
    passed over in a silence that reads as agreement.

    ``touched`` names the brief controls the author set by hand, so a cue
    that would change one says so. Every cue carries the clause it was read
    from; the brief's ``dismissed`` list holds the (field, clause) pairs the
    author said were not what they meant.
    """
    text = str(thesis or "").strip()
    brief = normalize_brief(raw_brief)
    words = [word for word in re.split(r"\s+", text) if word]
    sentences = [part for part in re.split(r"[.!?]+", text) if part.strip()]
    lowered = text.lower()

    from .thesis_switches import matches as switch_matches
    switch_hits, switch_spans = switch_matches(text)
    # How many continents, and how they rank by size, before any phrase
    # family reads a count: "Two continents are large" after "five main
    # continents" ranks five, it does not ask for a pair.
    from .story_contract import continent_reading
    counts = continent_reading(text)
    ambiguities: List[Dict[str, Any]] = list(counts["notes"])
    archipelago_hits: List[tuple] = []

    # --- cues that land in the brief's own controls ------------------------
    # Every phrase that matched, per control, so the ones that lose the
    # control can still be reported. A reader who writes "permafrost and
    # tundra" and sees only permafrost quoted back concludes tundra is not
    # in the vocabulary; it is, and it asked for the same thing.
    echoes: List[Dict[str, Any]] = []
    brief_claims: Dict[str, List[tuple]] = {}
    from .thesis_places import affirmative_zones, read_places, scoped_climates
    scoped = scoped_climates(lowered)
    shape_limits = _relative_shape_limits(lowered, scoped, counts, _local_geology(text))
    limit_spans = [(row["at"], row["at"] + len(row["evidence"]))
                   for row in shape_limits if row.get("mask")]
    zones = [row for row in affirmative_zones(lowered, zone_matches(lowered))
             if not any(row["start"] < match.end() and match.start() < row["end"]
                        for match in scoped)]
    placement_cfg = _resolved_config(brief,planet_profile,settings)
    anchors = [*(brief.get('region_briefs') or []),*(placement_anchors if isinstance(placement_anchors,list) else [])]
    places = read_places(text, read_spans=[*switch_spans, *limit_spans,
                                         *((row["start"], row["end"]) for row in zones)],
                         anchors=anchors,radius_km=float(placement_cfg.radius_km))
    places["spans"].extend(limit_spans)
    _scope_temperature_proposals(places, scoped, echoes)
    from .thesis_numbers import matches as numeric_matches
    numeric_source=''.join(' ' if any(start<=index<end for start,end in places['spans']) else char
                           for index,char in enumerate(text))
    numeric_hits, numeric_notes, numeric_claims = numeric_matches(numeric_source)
    numeric_spans=[match.span() for match,_field in numeric_claims]
    zones = [row for row in zones if not any(row['start']<end and start<row['end'] for start,end in places['spans'])]
    from .region_briefs import negated_waste_spans, qualified_waste_spans
    qualified_wastes = qualified_waste_spans(lowered)
    rejected_wastes = negated_waste_spans(lowered)
    # Zones of continents: "the other two zones, frosty" is two cold zones,
    # not a cold planet, so the climate words inside them are theirs.
    from .story_contract import pair_reading, zone_reading
    grouping = zone_reading(text) or pair_reading(text)
    grouped = grouping["spans"] if grouping else []
    placed_inner_sea: List[tuple] = []
    refused_silhouettes: List[str] = []
    land_belts = [match.span() for match in _TEMPERATE_LAND.finditer(lowered)]
    for match, (_pattern, field, value, label) in _matches(THESIS_CUES, lowered):
        if field.startswith("climate.") and any(start <= match.start() < end for start, end in land_belts):
            continue
        if any(match.start() < end and start < match.end() for start,end in [*switch_spans,*numeric_spans]):
            continue
        if value == "twin_hemispheres" and _STRAIT_PAIR.match(lowered, match.start()):
            # The author placed the coasts next to each other. Twin Hemispheres
            # puts an ocean between them; the rifted cue keeps narrow seas.
            continue
        if field == "topology.archetype" and value in _COUNTED_SILHOUETTES:
            if any(match.start() < end and start < match.end()
                   for start, end in counts["size_spans"]):
                # A size group of the continents, not a land shape.
                continue
            total = counts["total"]
            if (total and not _negated(lowered, match)
                    and not _denies_silhouette(lowered, match)):
                low, high = total[0]
                implied = _COUNTED_SILHOUETTES[value]
                if implied is None:
                    # Archipelagos beside a stated count of continents are
                    # islands among them: measured, not a land shape.
                    archipelago_hits.append((match.start(), match.group(0)))
                    continue
                if not low <= implied <= high:
                    ambiguities.append({
                        "at": match.start(), "evidence": match.group(0),
                        "label": label,
                        "note": Text("“{said}” asks for {label}, but “{total}” "
                                     "says how many continents there are, so "
                                     "the land shape was not suggested. Keep "
                                     "the one you mean.", said=match.group(0),
                                     label=label, total=total[2])})
                    continue
        if field == "climate.temperature" and value == "cold" and any(
                match.start() < end and start < match.end()
                for start, end in rejected_wastes):
            # Rejecting frozen wastes does not ask for a cold or warm planet.
            # Other positive temperature words remain independent cues.
            continue
        if field == "climate.wetness" and any(
                match.start() < end and start < match.end()
                for start, end in qualified_wastes):
            continue
        # A desert with a place is one desert, not an arid planet. An inner
        # sea with a place is still a sea the world must hold: it is kept
        # aside, and becomes the must-have below when another silhouette
        # holds the geography ("one continent with a central inland sea").
        # The qualified strait is both a narrow-sea silhouette and a local
        # width the generator cannot promise. Preserve its separate warning.
        if _pattern != _STRAIT_PAIR.pattern and any(
                match.start() < end and start < match.end()
                for start, end in places["spans"]):
            if ((field, value) == ("topology.archetype", "inland_sea")
                    and not _denies_silhouette(lowered, match)):
                placed_inner_sea.append(
                    (match.start(), value, label, match.group(0)))
            continue
        if field.startswith("climate.") and any(
                match.start() < row["end"] and row["start"] < match.end()
                for row in zones):
            continue
        if field.startswith("climate.") and any(
                start <= match.start() < end for start, end in grouped):
            continue
        if field.startswith("climate.") and re.match(
                r"\s+continents?\b", lowered[match.end():]):
            # "A temperate continent" is one continent's climate, which is
            # reported as not something to aim at, not the planet's.
            continue
        evidence = match.group(0)
        # "Few deserts" asks for the opposite of "deserts". A negating word
        # just before the phrase flips the cue where an opposite exists, and
        # the evidence quotes the whole request so the author sees why.
        abroad = _pattern in season_words.PATTERNS
        if abroad and season_words.titled(lowered, match.start()):
            # A queen of eternal winter, not a year of it.
            continue
        negated = season_words.refused(lowered, match) if abroad else _negated(lowered, match)
        if negated and (field, value) in THESIS_INVERSE:
            value, label = THESIS_INVERSE[(field, value)]
            evidence = negated
        elif negated and abroad:
            refused_silhouettes.append(Text(
                "“{said}” refuses a year without seasons, so the seasons stay as they are.", said=negated))
            continue
        elif not abroad and value in ("no_summer", "no_winter") \
                and _DENIES_HELD_SEASON.search(lowered[max(0, match.start() - 60):match.start()]):
            denied = _DENIES_HELD_SEASON.search(lowered[max(0, match.start() - 60):match.start()])
            refused_silhouettes.append(Text(
                "“{said}” refuses a year without seasons, so the seasons stay as they are.",
                said=f"{denied.group(0).strip()} {evidence}"))
            continue
        elif field == "topology.archetype" and _denies_silhouette(lowered, match):
            # "No inland sea, one great continent" was a must-have for the
            # sea it refused. A land shape has no opposite to flip to.
            refused_silhouettes.append(Text(
                "“{said}” refuses a land shape, and a shape has no opposite to "
                "ask for, so nothing was set. Add it to Avoid to have the search "
                "steer away from one.", said=_denies_silhouette(lowered, match)))
            continue
        brief_claims.setdefault(field, []).append(
            (match.start(), value, label, evidence))
    # An inner sea is a feature a single continent can hold, not only a
    # silhouette of its own. When the thesis names another silhouette too,
    # that one takes the geography and the sea becomes a must-have check the
    # world is searched for, instead of a clash the author has to resolve.
    silhouettes = brief_claims.get("topology.archetype") or []
    inner_sea = sorted([*placed_inner_sea, *(claim for claim in silhouettes
                                             if claim[1] == "inland_sea")])
    # A stated count of continents holds the geography the same way.
    if inner_sea and (counts["total"] or any(claim[1] != "inland_sea"
                                             for claim in silhouettes)):
        brief_claims["topology.archetype"] = [
            claim for claim in silhouettes if claim[1] != "inland_sea"]
        if not brief_claims["topology.archetype"]:
            del brief_claims["topology.archetype"]
    else:
        inner_sea = []
    brief_hits: Dict[str, Any] = {}
    for field, claims in brief_claims.items():
        # One control, one request: the phrase the author wrote first wins.
        claims.sort(key=lambda claim: claim[0])
        brief_hits[field] = claims[0]
        _, won_value, _, won_evidence = claims[0]
        for start, value, label, evidence in claims[1:]:
            if evidence == won_evidence:
                continue
            echoes.append(_echo(field, THESIS_FIELD_CONTROLS.get(field, ""),
                                start, evidence, label, won_evidence,
                                same=value == won_value))
    cues: List[Dict[str, Any]] = []
    for field, (start, value, label, evidence) in brief_hits.items():
        current = _brief_value(brief, field)
        cues.append({
            "kind": "brief", "at": start,
            "field": field,
            "control": THESIS_FIELD_CONTROLS.get(field, ""),
            "value": value,
            "label": label,
            "evidence": evidence,
            "current": current,
            "agrees": current == value,
        })

    # --- what the rules lean toward ---------------------------------------
    # Rule words never set Rainfall themselves; they are offered here, after
    # every phrase of the description, the same way a phrase is.
    rule_cue, rule_echo = _rule_wetness_cue(
        brief, brief_hits.get("climate.wetness"), len(text) + 1)
    if rule_cue:
        cues.append(rule_cue)
    if rule_echo:
        echoes.append(rule_echo)

    # --- climates with a place --------------------------------------------
    from .climate_zones import describe_zone, rule_zones
    placed = brief.get("climate_zones") or []

    def zone_cue(zone, **extra):
        return {
            "kind": "brief",
            # One field per zone, so each has its own Apply.
            "field": f"climate_zones.{zone['climate']}.{zone['where']}",
            "control": "brief-climate-zones",
            "value": zone,
            "label": describe_zone(zone),
            "current": placed,
            "agrees": any(item.get("climate") == zone["climate"]
                          and item.get("where") == zone["where"]
                          and item.get("size") == zone["size"]
                          for item in placed),
            **extra,
        }

    for row in zones:
        cues.append(zone_cue(row["zone"], at=row["start"], evidence=row["evidence"]))
    # A Must have or Prefer that names a climate in a place proposes the
    # same zone, with the same Apply: rule words offer, never set (as
    # Rainfall does, above). Where the description names the same place,
    # its phrase is the one offered.
    described = {(row["zone"]["climate"], row["zone"]["where"]) for row in zones}
    for row in rule_zones(brief):
        place = (row["zone"]["climate"], row["zone"]["where"])
        if not row["places"] or place in described:
            continue
        described.add(place)
        cues.append(zone_cue(row["zone"], at=len(text) + 2, source="rules",
                             evidence=row["said"], rules=[row["said"]]))

    # --- an axial tilt in degrees -----------------------------------------
    # Read before the planets, so the "axial tilt" inside "an axial tilt of
    # 97 degrees" asks for 97 degrees, not for the Tilted world's 62.
    tilts = tilt_reading(lowered)

    # --- cues that name a whole planet ------------------------------------
    planet_hit = None
    planet_claims: List[tuple] = []
    for match, (_pattern, profile_id, label) in _matches(THESIS_PLANET_CUES,
                                                         lowered):
        if any(match.start() < end and start < match.end() for start,end in [*switch_spans,*numeric_spans]):
            continue
        if any(match.start()<end and start<match.end() for start,end in places['spans']):
            continue
        if any(match.start() < hit["end"] and hit["at"] < match.end()
               for hit in tilts):
            continue
        planet_claims.append((match.start(), profile_id, label, match.group(0)))
        if planet_hit is None or match.start() < planet_hit[0]:
            planet_hit = (match.start(), profile_id, label, match.group(0))
    if planet_hit:
        for start, profile_id, label, evidence in planet_claims:
            if evidence == planet_hit[3]:
                continue
            echoes.append(_echo("planet.profile", "planet-pills", start,
                                evidence, label, planet_hit[3],
                                same=profile_id == planet_hit[1]))
    if planet_hit:
        start, profile_id, label, evidence = planet_hit
        cues.append({
            "kind": "planet", "at": start,
            "field": "planet.profile", "control": "planet-pills",
            "value": profile_id, "label": label, "evidence": evidence,
            "current": planet_profile or "earthlike",
            "agrees": (planet_profile or "earthlike") == profile_id,
        })

    # --- cues that only the Advanced sheet can carry ----------------------
    cfg = placement_cfg
    setting_seen: set = set()
    # Earliest in the text wins a field here too: two phrases asking the
    # same setting for different values must not be resolved by which one
    # happens to sit higher in the table.
    setting_won: Dict[str, tuple] = {}
    explicit_patterns={row[0] for _match,row in [*numeric_hits,*switch_hits]}
    setting_hits = [hit for hit in _matches(THESIS_SETTING_CUES, lowered)
                    if not any(hit[0].start()<end and start<hit[0].end() for start,end in switch_spans)
                    if not any(hit[0].start()<end and start<hit[0].end() for start,end in places['spans'])
                    if not any(hit[0].start()<end and start<hit[0].end() for start,end in numeric_spans)]
    setting_hits.extend(numeric_hits)
    setting_hits.extend(switch_hits)
    for match, (_pattern, values, label) in sorted(
            setting_hits,
            key=lambda hit: hit[0].start()):
        evidence = match.group(0)
        if ({"resource_mountain_bias", "rings_enabled", "star_system", "craton_min_latitude_deg"} & values.keys()
                and (_negated(lowered, match) or
                re.search(r"\b(?:not|without|no|avoid)\s+(?:a\s+|any\s+)?$", lowered[max(0, match.start()-32):match.start()]))):
            continue
        if re.fullmatch(r"(?:ash(?:en)?|blighted|cursed) waste(?:land)?s?", match.group(0)):
            negated = _negated(lowered, match)
            if not negated:
                before = lowered[max(0, match.start() - 32):match.start()]
                denied = re.search(r"\b(?:not|avoid)\s+(?:a\s+|any\s+)?$", before)
                if denied:
                    negated = before[denied.start():] + evidence
            if negated:
                # Rejecting one authored theme does not request every other
                # theme, nor enable the impossible layer itself.
                theme = "theme_volcanic" if match.group(0).startswith("ash") else "theme_blight"
                values = {theme: False}
                label = (Text("no ash/fire in the impossible layer") if theme == "theme_volcanic"
                         else Text("no blight in the impossible layer"))
                evidence = negated
        if "illumination_mode" in values and (_negated(lowered, match) or
                re.search(r"\b(?:not|without|no)\s+(?:a\s+)?$", lowered[max(0,match.start()-24):match.start()])):
            values = {"illumination_mode": "rotating"}
            label = Text("a rotating light cycle instead of permanent day/night")
        # Two phrases asking for the same field is one request, not two.
        if setting_seen & set(values):
            # Say so rather than dropping it. The phrase is in the
            # vocabulary; an earlier one simply reached these fields first.
            clash = sorted(setting_seen & set(values))
            won_evidence, won_values = setting_won[clash[0]]
            if evidence != won_evidence:
                echoes.append(_echo(
                    "settings." + "+".join(clash), "settings-body",
                    match.start(), evidence, label, won_evidence,
                    same=all(_same_setting(won_values.get(name), value)
                             for name, value in values.items()
                             if name in won_values)))
            continue
        setting_seen |= set(values)
        for name in values:
            setting_won[name] = (evidence, values)
        current = {name: _plain_value(getattr(cfg, name, None))
                   for name in values}
        output = "generate_city_maps" in values
        if output:
            supplied = output_options.get("city_maps") if isinstance(output_options, Mapping) else None
            current["generate_city_maps"] = supplied if isinstance(supplied,bool) else True
        cues.append({
            "kind": "output" if output else "setting", "at": match.start(),
            "field": "outputs.city_maps" if output else "settings." + "+".join(sorted(values)),
            "control": "header-city-maps" if output else "settings-body",
            "value": {name: _plain_value(value) for name, value in values.items()},
            "label": label,
            "evidence": evidence,
            "current": current,
            "agrees": all(_same_setting(current[name], value)
                          for name, value in values.items()),
            **({'keyword_preview':False} if _pattern in explicit_patterns else {}),
        })

    tilt_notes: List[str] = []
    if tilts:
        from .config import clamp_field, rotation_sign
        won = tilts[0]
        wanted, clamped = clamp_field("axial_tilt_deg", won["value"])
        label = _tilt_words(wanted, won["named"])
        if clamped:
            label = Text("{tilt} (a tilt runs from 0° to 180°)", tilt=label)
        # Read by name, as every Advanced cue is: the reading describes the
        # tilt, it does not build anything from it.
        current = _plain_value(getattr(cfg, TILT_FIELD, None))
        cues.append({
            "kind": "setting", "at": won["at"],
            "field": "settings.axial_tilt_deg", "control": "settings-body",
            "value": {"axial_tilt_deg": wanted}, "label": label,
            "evidence": won["evidence"],
            "current": {"axial_tilt_deg": current},
            "agrees": _same_setting(current, wanted),
            "keyword_preview": False,
        })
        for hit in tilts[1:]:
            if hit["evidence"] == won["evidence"]:
                continue
            echoes.append(_echo(
                "settings.axial_tilt_deg", "settings-body", hit["at"],
                hit["evidence"], _tilt_words(hit["value"], hit["named"]),
                won["evidence"],
                same=_same_setting(hit["value"], won["value"])))
        seasons = (brief.get("climate") or {}).get("seasonality")
        if seasons not in (None, "", AUTO):
            tilt_notes.append(Text(
                "Seasons steps the planet's tilt, and an exact tilt set in "
                "Advanced replaces that step: with this tilt applied, the "
                "Seasons choice no longer moves it."))
        retrograde_asked = any(
            cue.get("field") == "settings.rotation_direction"
            and (cue.get("value") or {}).get("rotation_direction") == "retrograde"
            for cue in cues)
        # rotation_sign with the tilt held at 0 is the direction as chosen.
        if wanted > 90.0 and (retrograde_asked
                              or rotation_sign(cfg, tilt=0.0) < 0):
            tilt_notes.append(Text(
                "A tilt of {degrees}° already turns the planet over, so it "
                "spins against its orbit by itself; a Retrograde spin on top "
                "of it turns it back to spin with its orbit. Leave Spin "
                "direction on Prograde for a planet like Uranus.",
                degrees=f"{wanted:g}"))

    if inner_sea:
        start, _value, _label, evidence = inner_sea[0]
        rules = [str(rule.get("rule", "") if isinstance(rule, dict) else rule)
                 for rule in brief.get("must_have") or []]
        held = [rule for rule in rules
                if re.search(r"\b(inner|inland|enclosed|land-?locked) sea\b",
                             rule, re.I)]
        cues.append({
            "kind": "brief", "at": start,
            "field": "must_have.inland_sea", "control": "brief-must-have",
            "value": INNER_SEA_RULE, "rule": INNER_SEA_RULE,
            "label": Text("an inland sea inside it — added to Must have so the "
                          "search looks for one"),
            "evidence": evidence, "current": held, "agrees": bool(held),
            "replace_rules": [],
        })

    from .story_contract import continent_suggestion, island_note
    from .metrics import describe_brief_contract
    from .create_setup_checks import review as setup_review
    # What a count means depends on how much land there is to share out.
    # Read to describe the count, not to build anything from it.
    sheet = cfg
    land_km2 = float(sheet.target_land_fraction) * 4.0 * math.pi \
        * float(sheet.radius_km) ** 2
    continent = continent_suggestion(text, brief.get("must_have") or [],
                                     land_km2, reading=counts)
    group_notes: List[str] = []
    if grouping:
        cue, group_notes = _zone_cue(grouping, continent, cfg, text)
        cues.append(cue)
    cues.extend(_shape_check_cues(
        text, brief, counts, archipelago_hits, echoes,
        skip=[*switch_spans, *numeric_spans, *places["spans"]]))
    cues.sort(key=lambda cue: cue.get("at", 0))
    if continent:
        start = continent.pop("start")
        cues.insert(0, {**continent, "kind": "brief", "at": -1,
                        "span": [start, start + len(continent["evidence"])]})

    # --- what CartoVox will not pretend to model -----------------------------
    unsupported: List[str] = list(dict.fromkeys(row["note"] for row in shape_limits))
    unsupported_rows: List[Dict[str, Any]] = list(shape_limits)
    for pattern, note in THESIS_UNSUPPORTED:
        found = re.search(pattern, lowered)
        if found:
            unsupported.append(note)
            unsupported_rows.append({"at": found.start(), "evidence": found.group(0),
                                     "label": "", "note": note})
    # "The map must show ..." is what the advice asks every description to
    # end on, and the ledger then called it not understood. It is read as
    # what it is: the author's own test of the finished map. In the ledger
    # only; it is not a limit of CartoVox's to list among the notes.
    shown = re.search(r"\b(?:the )?map (?:must|should) show\b", lowered)
    if shown:
        unsupported_rows.append({"at": shown.start(), "evidence": shown.group(0), "label": "",
                                 "note": Text("What the map must show is yours to judge "
                                              "on the finished map; nothing is set from it.")})
    unsupported.extend(refused_silhouettes)
    unsupported.extend(group_notes)
    unsupported.extend(tilt_notes)
    unsupported.extend(numeric_notes)
    islands = island_note(text)
    if islands:
        unsupported.append(islands)
    from .region_briefs import sand_note
    sand = sand_note(text)
    if sand:
        unsupported.append(sand)

    # --- what the author set by hand, and what they dismissed ---------------
    _mark_overrides(cues, settings, touched)
    from .thesis_ledger import account as ledger_account, build as build_ledger, clause_at
    dismissed = {(row["field"], row["clause"]) for row in brief.get("dismissed") or []
                 if not row.get("phrase")}
    settled = {(row["field"], row["clause"], row["phrase"])
               for row in brief.get("dismissed") or [] if row.get("phrase")}
    for cue in cues:
        anchor = (cue.get("span") or [cue.get("at", -1)])[0]
        cue["clause"] = (clause_at(text, anchor) if 0 <= anchor < len(text)
                         else " ".join(str(cue.get("evidence") or "").split()))
        if (cue["field"], cue["clause"]) in dismissed:
            cue["dismissed"] = True
    # A clash is where the author can say what a phrase was about: "ancient"
    # in "ancient observatories" is not the age of the land, whatever the
    # word means elsewhere. The answer is kept like a dismissed suggestion,
    # by the phrase's control and clause, and the clash stops asking.
    for echo in echoes:
        echo["clause"] = (clause_at(text, echo["at"]) if 0 <= echo["at"] < len(text)
                          else " ".join(str(echo.get("evidence") or "").split()))
        if not echo["same"] and (echo["field"], echo["clause"],
                                 " ".join(str(echo["evidence"]).split())) in settled:
            echo["dismissed"] = True
            echo["note"] = Text("“{said}” is not about {label}, as you said, so "
                                "it no longer asks for it", said=echo['evidence'],
                                label=echo['label'])
    ledger = build_ledger(
        text, [cue for cue in cues if cue.get("source") != "rules"],
        echoes=echoes, ambiguities=ambiguities, unsupported=unsupported_rows,
        places=places.get("proposals") or [],
        placed_ids=[row.get("id") for row in brief.get("region_briefs") or []])

    conflicts = [cue for cue in cues if not cue["agrees"] and not cue.get("dismissed")]
    # How well the description is written is judged on the description: a
    # suggestion the rules make is not a phrase the author wrote there.
    described = [cue for cue in cues if cue.get("source") != "rules"]
    themes = {cue["field"].split(".")[0] for cue in described}
    if continent:
        themes.add("topology")
    advice: List[str] = []
    if not text:
        strength = "empty"
    else:
        if len(words) < 12:
            advice.append(THESIS_ADVICE["length"])
        if not themes & {"topology", "climate", "geology", "hydrology",
                         "planet", "settings"}:
            advice.append(THESIS_ADVICE["geography"])
        if not themes & {"civilisation", "magic", "story_frame"}:
            advice.append(THESIS_ADVICE["people"])
        if not re.search(r"\b(map must show|must show|should show|show the)\b",
                         lowered):
            advice.append(THESIS_ADVICE["map"])
        strength = ("strong" if len(described) >= 3 and not advice
                    and not ambiguities
                    else "workable" if len(described) >= 2
                    or (described and len(words) >= 12)
                    else "thin")
    return {
        "places": {key: value for key, value in places.items() if key != "spans"},
        "setup_checks": setup_review(cfg,settings or {},
            {key:value for cue in cues if cue.get('kind')=='setting' and not cue.get('agrees')
             for key,value in cue.get('value',{}).items()}),
        "word_count": len(words),
        "sentence_count": len(sentences),
        "strength": strength,
        "cues": cues,
        "optional_proxies": _optional_geology_proxies(shape_limits, cues, brief, cfg),
        "conflict_count": len(conflicts),
        "dismissed_count": sum(1 for cue in cues if cue.get("dismissed")),
        "advice": advice,
        "unsupported": unsupported,
        # A disc world asked for (Create's A disc world builds one).
        "world_shape": "disc" if re.search(DISC_WORLD_WORDS, lowered) else "globe",
        "echoes": sorted(echoes, key=lambda echo: echo["at"]),
        # Where two readings of the description cannot both hold, said
        # rather than settled by whichever phrase came first.
        "ambiguities": [{**row, "note_i18n": ui_message(row["note"])}
                        for row in sorted(ambiguities, key=lambda row: row["at"])],
        # What the description asked for, clause by clause, and what became
        # of each request (world/thesis_ledger.py).
        "ledger": ledger,
        # The same, as the Build step's account: what will be used, what a
        # value set by hand beats, and what will not be applied.
        "account": ledger_account(ledger),
        # The planet chosen brings its own checks (an Ice age's ground for
        # its ice sheets): "What the search checks" lists the ones the
        # search makes, which used to leave them out.
        "search_contract": describe_brief_contract(brief, planet_profile, effective_config=cfg),
        # Two channels, and an author who does not know there are two reads
        # the fuzzy one as the whole product. A tester put it exactly right:
        # the thesis feels like "a mass of connected feelings" rather than
        # word-to-map. That is true of the thesis and false of the checks
        # beneath it, so the panel has to say which is which.
        "note": Text("For exact counts, use Must have, Prefer or Avoid."),
    }


def _plain_value(value: Any) -> Any:
    """JSON-safe, and a bool stays a bool rather than becoming 1."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float, str)):
        return value
    return str(value)


def starter_brief(archetype: str = "balanced") -> Dict[str, Any]:
    """The brief a land shape opens on.

    A brief's graded choices are steps from what the land shape and planet
    already make, so a starter asks only for what its preset does not carry.
    These used to restate each preset as absolutes -- a land band beside the
    preset's own share, Cold on the ice age, Warm and Lush on the tropics,
    Drowned coasts on the drowned interior -- which, read as steps, would
    have made each of those worlds twice what its preset is.
    """
    archetype = archetype if archetype in PRESETS else "balanced"
    brief = copy.deepcopy(DEFAULT_BRIEF)
    brief["topology"]["archetype"] = archetype
    if archetype == "archipelago":
        brief["civilisation"]["maritime"] = "dominant"
    if archetype == "ice_age":
        # Glacially cut coasts: the preset is cold already but carries no
        # fjords of its own.
        brief["geology"]["coasts"] = "fjorded"
    # The four new geographies. Each opens on the thing that makes it itself,
    # so an author who picks one and generates immediately gets that world
    # rather than a balanced one wearing its name -- where the preset does
    # not already hold it.
    if archetype == "rifted":
        brief["geology"]["age"] = "young"
        brief["hydrology"]["great_rivers"] = "many"
    if archetype == "drowned":
        # Broad, low continents; the drowned interiors are the preset's own.
        brief["geology"]["mountains"] = "subtle"
        brief["civilisation"]["maritime"] = "dominant"
    if archetype == "fjordland":
        # The reaching arms and the straits between them are the preset's.
        brief["civilisation"]["maritime"] = "dominant"
    if archetype == "equatorial_belt":
        # A warmer planet than ours under its girdle of land: the preset
        # places the land and leaves the climate Earth's.
        brief["climate"]["temperature"] = "warm"
        brief["civilisation"]["maritime"] = "dominant"
    return brief


# --- reading a brief through the schema --------------------------------------

def _note(field: str, message: str, level: str = "warning") -> Dict[str, str]:
    return {"level": level, "field": field, "message": message}


def _shown(value: Any) -> str:
    """A value as an author would recognise it in a message."""
    if value is None:
        return Text("empty")
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return Text("the number {number}", number=f"{value:g}")
    if isinstance(value, str):
        return Text("“{value}”", value=value if len(value) <= 40 else value[:39] + "…")
    if isinstance(value, Mapping):
        return Text("a group of settings")
    if isinstance(value, (list, tuple)):
        return Text("a list")
    return Text("an unreadable value")


def _word(field: BriefField, label: str) -> str:
    """One of a field's menu words, said in the reader's language. The land
    shapes' names are the presets' own and stay as the header shows them."""
    return label if field.path == "topology.archetype" else Text(label)


def _choices(field: BriefField) -> Optional[Dict[str, Any]]:
    """A field's menu words for a message, or None when there are too many."""
    labels = [_word(field, label) for _value, label in field.options]
    if len(labels) > 8:
        return None
    return {"choices": Joined(labels[:-1], ", "), "last": labels[-1]}


def _whole(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value == int(value):
        return int(value)
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def _family_keys(out: Dict[str, Any]) -> Tuple[str, ...]:
    from .tongues import key_for
    tongues = (out.get("naming") or {}).get("tongues") or []
    return tuple(LANGUAGE_FAMILIES) + tuple(key_for(tongue["id"])
                                            for tongue in tongues)


def _default_family_keys(out: Dict[str, Any]) -> Tuple[str, ...]:
    """Optional built-ins are known choices, not part of the implicit pool."""
    return tuple(LEGACY_FAMILY_ORDER) + tuple(
        key for key in _family_keys(out) if key.startswith("tongue:"))


def _read_rules(field: BriefField, value: Any,
                notes: List[Dict[str, str]]) -> List[Any]:
    """Rules as text, or as objects carrying their words or a metric.

    A single string is one rule: iterating it made one rule per character.
    """
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        notes.append(_note(field.path, Text("{field} should be a list of rules, not "
                                            "{value}, so it was left empty.",
                                            field=Text(field.label), value=_shown(value))))
        return []
    rules: List[Any] = []
    unread: List[str] = []
    for item in value:
        if isinstance(item, str):
            if item.strip():
                rules.append(item)
            continue
        if isinstance(item, Mapping):
            rule = {key: copy.deepcopy(item[key]) for key in RULE_KEYS if key in item}
            if "weight" in rule:
                weight = rule["weight"]
                if (isinstance(weight, bool) or not isinstance(weight, (int, float))
                        or not math.isfinite(weight) or not 1 <= weight <= 10):
                    notes.append(_note(field.path, Text("Preference importance must be a number from 1 to 10; normal importance was used.")))
                    rule.pop("weight")
            words = rule.get("rule")
            if words is not None and not isinstance(words, str):
                unread.append(_shown(words))
                continue
            if isinstance(rule.get("metric"), str) or (words or "").strip():
                rules.append(rule)
                continue
            if words is None:
                unread.append(_shown(item))
            continue
        unread.append(_shown(item))
    if unread:
        said = {"field": Text(field.label), "values": Joined(unread, ", ")}
        notes.append(_note(field.path, Text(
            "{field}: {values} is not a rule written in words, so it was left out.", **said)
            if len(unread) == 1 else Text(
            "{field}: {values} are not rules written in words, so they were left out.",
            **said)))
    return rules


def _read_field(field: BriefField, value: Any, out: Dict[str, Any],
                notes: List[Dict[str, str]]) -> Any:
    """`value` as `field` holds it, or the field's default with a note."""
    kind, default = field.kind, copy.deepcopy(field.default)
    if kind == "version":
        return BRIEF_SCHEMA_VERSION
    if kind == "text":
        if isinstance(value, str):
            return value
        notes.append(_note(field.path, Text("{field} should be text, not {value}, so "
                                            "it was left empty.", field=Text(field.label),
                                            value=_shown(value))))
        return default
    if kind == "flag":
        if isinstance(value, bool):
            return value
        notes.append(_note(field.path, Text("{field} should be on or off, not {value}, "
                                            "so it is off.", field=Text(field.label),
                                            value=_shown(value))))
        return default
    if kind == "enum":
        number = isinstance(field.default, int)
        candidate = _whole(value) if number else value
        if (isinstance(candidate, int if number else str)
                and not isinstance(candidate, bool) and candidate in field.values):
            return candidate
        said = {"field": Text(field.label), "value": _shown(value),
                "used": _word(field, field.option_label(field.default))}
        choices = _choices(field)
        # Coded so Create can leave it unsaid: its control already shows
        # the default, and a Delta V6 autosave's retired middles land here.
        if isinstance(value, str) or (number and _number(value) is not None):
            message = (Text("{field}: {value} is not one of its choices ({choices} or "
                            "{last}), so {used} is used.", **said, **choices) if choices
                       else Text("{field}: {value} is not one of its choices, so {used} "
                                 "is used.", **said))
        else:
            message = (Text("{field} should be one of its choices ({choices} or {last}), "
                            "not {value}, so {used} is used.", **said, **choices) if choices
                       else Text("{field} should be one of its choices, not {value}, so "
                                 "{used} is used.", **said))
        notes.append({**_note(field.path, message), "code": "unread_choice"})
        return default
    if kind == "land_range":
        # No range, or the menu's own word for none, is the neutral middle.
        if value is None or value == AUTO:
            return None
        if isinstance(value, str) and value in LAND_BANDS:
            return list(LAND_BANDS[value])
        if isinstance(value, (list, tuple)) and len(value) == 2:
            pair = [_number(item) for item in value]
            if None not in pair:
                return pair
        notes.append(_note(field.path, Text("{field} should be a minimum and a maximum "
                                            "share of the surface, not {value}, so "
                                            "{used} is used.", field=Text(field.label),
                                            value=_shown(value),
                                            used=_word(field, field.option_label(AUTO)))))
        return default
    if kind == "family_count":
        if isinstance(value, (list, tuple)) and len(value) == 2:
            pair = [_whole(item) for item in value]
            if None not in pair:
                return pair
        notes.append(_note(field.path, Text("{field} should be two whole numbers, not "
                                            "{value}, so 2 to 4 is used.",
                                            field=Text(field.label), value=_shown(value))))
        return default
    if kind == "families":
        if not isinstance(value, (list, tuple)):
            notes.append(_note(field.path, Text("{field} should be a list of families, "
                                                "not {value}, so it was left empty.",
                                                field=Text(field.label),
                                                value=_shown(value))))
            return default
        known = _family_keys(out)
        kept = [item for item in value if isinstance(item, str) and item in known]
        unknown = [_shown(item) for item in value
                   if not (isinstance(item, str) and item in known)]
        if unknown:
            said = {"field": Text(field.label), "values": Joined(unknown, ", ")}
            notes.append(_note(field.path, Text(
                "{field}: {values} is not a language family here, so it was left out.",
                **said) if len(unknown) == 1 else Text(
                "{field}: {values} are not language families here, so they were left "
                "out.", **said)))
        return list(dict.fromkeys(kept))
    if kind == "rules":
        return _read_rules(field, value, notes)
    if kind == "dismissals":
        kept, seen = [], set()
        for row in value if isinstance(value, (list, tuple)) else []:
            if not isinstance(row, Mapping):
                continue
            field_name, clause = row.get("field"), row.get("clause")
            if not (isinstance(field_name, str) and isinstance(clause, str)
                    and field_name and len(field_name) <= 200
                    and len(clause) <= MAX_DISMISSED_CLAUSE):
                continue
            # A clash the author settled names its own phrase, so saying
            # "ancient" was not about the land's age leaves the phrase that
            # won the control in the same clause where it was.
            phrase = row.get("phrase")
            phrase = (" ".join(phrase.split())
                      if isinstance(phrase, str) and 0 < len(phrase) <= 200 else None)
            key = (field_name, " ".join(clause.split()), phrase)
            if key not in seen and len(kept) < MAX_DISMISSED:
                seen.add(key)
                kept.append({"field": key[0], "clause": key[1],
                             **({"phrase": phrase} if phrase else {})})
        return kept
    if kind == "regions":
        from .thesis_places import normalise_places
        kept = normalise_places(value)
        if not isinstance(value, (list, tuple)) or len(kept) != len(value):
            notes.append(_note(field.path, Text("Placed features: invalid, duplicate or excess areas were left out (maximum eight).")))
        return kept
    if kind == "guide":
        from .mountain_guide import brief_guide
        try:
            return brief_guide(value)
        except ValueError:
            notes.append(_note(field.path, Text("Marked mountains could not be read, "
                                                "so none are marked.")))
            return default
    if kind in ("tongues", "zones"):
        if isinstance(value, (list, tuple)):
            if kind == "tongues":
                from .tongues import normalise_tongues
                return normalise_tongues(value)
            from .climate_zones import normalise_zones
            return normalise_zones(value)
        notes.append(_note(field.path, Text("{field} should be a list, not {value}, so "
                                            "it was left empty.", field=Text(field.label),
                                            value=_shown(value))))
        return default
    raise ValueError(f"unknown brief field kind {kind!r}")


def _normalise(raw: Any) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """A brief read through BRIEF_SCHEMA, and what could not be read.

    Never raises. A field of the wrong type, or a choice no menu offers,
    falls back to its default with a note naming it; a key the schema does
    not have is left out, and the note names it too.
    """
    notes: List[Dict[str, str]] = []
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        notes.append(_note("brief", Text("A World Brief should be a group of settings, "
                                         "not {value}, so the default brief is used.",
                                         value=_shown(raw))))
        raw = {}
    top = {field.path for field in BRIEF_SCHEMA if "." not in field.path}
    sections: Dict[str, Mapping] = {}
    unknown: List[str] = []
    for key, value in raw.items():
        if key in top:
            continue
        if key in BRIEF_SECTIONS:
            if isinstance(value, Mapping):
                sections[key] = value
                unknown.extend(f"{key}.{inner}" for inner in value
                               if f"{key}.{inner}" not in BRIEF_FIELDS)
            else:
                notes.append(_note(key, Text("{section} should be a group of settings, "
                                             "not {value}, so its defaults are used.",
                                             section=Text(BRIEF_SECTIONS[key]),
                                             value=_shown(value))))
            continue
        unknown.append(str(key))
    out: Dict[str, Any] = {}
    for field in BRIEF_SCHEMA:
        if "." in field.path:
            section, key = field.path.split(".", 1)
            source = sections.get(section) or {}
        else:
            source, key = raw, field.path
        value = (_read_field(field, source[key], out, notes) if key in source
                 else copy.deepcopy(field.default))
        _put(out, field.path, value)

    # How many families a world names in, bounded by how many it has.
    naming = out["naming"]
    families = min(len(LANGUAGE_FAMILIES), len(
        _family_keys(out) if naming["allowed_families"] else _default_family_keys(out)))
    lo, hi = naming["family_count"]
    lo = max(1, min(families, lo))
    hi = max(lo, min(families, hi))
    if naming["family_relation"] == "one_family":
        lo = hi = 1
    naming["family_count"] = [lo, hi]

    if unknown:
        notes.append({
            **_note(unknown[0] if len(unknown) == 1 else "brief",
                    Text("Left out {fields}: it is not part of a World Brief.",
                         fields=", ".join(unknown)) if len(unknown) == 1 else
                    Text("Left out {fields}: they are not part of a World Brief.",
                         fields=", ".join(unknown))),
            "code": "unknown_fields",
        })
    return out, notes


def read_brief(raw: Any) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """A brief read through BRIEF_SCHEMA, and a message for each field that
    could not be read as written (it holds its default instead)."""
    return _normalise(raw)


def normalize_brief(raw: Any) -> Dict[str, Any]:
    """Read a brief through BRIEF_SCHEMA: every field, and nothing else."""
    return _normalise(raw)[0]


def _percent(value: float) -> str:
    return f"{value * 100:.0f}%"


def _contradictions(brief: Dict[str, Any]) -> List[Dict[str, str]]:
    """Where the brief's rules ask for what its own controls rule out, or
    for what the search cannot measure, in words an author reads."""
    from .metrics import author_rule_spec, no_ocean_band, ruled_out_without_ocean
    from .story_contract import continent_band, rule_text
    messages: List[Dict[str, str]] = []
    archetype = brief["topology"]["archetype"]
    lists = (("must_have", "Must have", "must"), ("prefer", "Prefer", "prefer"),
             ("avoid", "Avoid", "avoid"))
    # One Great Continent is a promise about continents too.
    if archetype == "pangaea":
        for key, word, _mode in lists[:2]:
            for rule in brief[key]:
                band = continent_band(rule)
                if band is not None and band[0] > 1:
                    messages.append(_note(
                        key, Text("One Great Continent puts nearly all the land in one "
                                  "mass, but {list} asks for “{rule}”. The land is laid "
                                  "down as that many continents, and the one-continent "
                                  "check (85% of the land in one mass) will fail on most "
                                  "candidates. Pick another land shape, or take the "
                                  "count out.", list=Text(word), rule=rule_text(rule))))
    # Flat land has no peaks to find.
    if brief["geology"]["mountains"] == "flat":
        for key, word, _mode in lists[:2]:
            for rule in brief[key]:
                spec = author_rule_spec(rule, "must")
                if spec.get("metric") == "highest_peak_m" and spec.get("low") is not None:
                    messages.append(_note(
                        key, Text("Mountains is set to None: flat land to sculpt, so "
                                  "there are no high peaks for “{rule}” to find. Choose "
                                  "another Mountains setting, or take it out of {list}.",
                                  rule=rule_text(rule) or spec['label'], list=Text(word)),
                        "error" if key == "must_have" else "warning"))
    # With no world ocean the land is one mass. The land shape's checks that
    # count continents or islands are left out (metrics.LEFT_OUT_WITHOUT_OCEAN),
    # but the author's own rules are their words: kept, measured, and named
    # here when the Land choice rules them out on every world.
    band = no_ocean_band(brief)
    if band:
        land = Text(dict(LAND_BAND_OPTIONS)[band].split(":")[0])
        for key, word, mode in lists:
            for rule in brief[key]:
                if not ruled_out_without_ocean(rule, mode, band):
                    continue
                said = {"land": land, "rule": rule_text(rule), "list": Text(word)}
                if band == "dry":
                    message = (Text("Land coverage “{land}” leaves the land one mass with "
                                    "no sea at all, so every world has what Avoid: "
                                    "“{rule}” rules out. Choose another Land coverage, or "
                                    "take it out of {list}.", **said) if mode == "avoid"
                               else Text("Land coverage “{land}” leaves the land one mass "
                                         "with no sea at all, so {list}: “{rule}” can't be "
                                         "met on any world. Choose another Land coverage, "
                                         "or take it out of {list}.", **said))
                else:
                    message = (Text("Land coverage “{land}” leaves no world ocean, only one "
                                    "landmass around its seas, so every world has what "
                                    "Avoid: “{rule}” rules out. Choose another Land "
                                    "coverage, or take it out of {list}.", **said)
                               if mode == "avoid"
                               else Text("Land coverage “{land}” leaves no world ocean, "
                                         "only one landmass around its seas, so {list}: "
                                         "“{rule}” can't be met on any world. Choose "
                                         "another Land coverage, or take it out of {list}.",
                                         **said))
                messages.append(_note(
                    key, message, "error" if key == "must_have" else "warning"))
    # What the search reads but cannot measure at the size it searches at.
    from .climate_zones import rule_notes, rule_zones
    placing = {(row["key"], row["index"]) for row in rule_zones(brief)}
    for key, word, mode in lists:
        for index, rule in enumerate(brief[key]):
            if (key, index) in placing:
                continue
            reason = author_rule_spec(rule, mode).get("unmeasured")
            if reason:
                messages.append(_note(
                    key, Text("{list}: “{rule}” is left to you rather than counted. "
                              "{reason} Judge it on the finished world.",
                              list=Text(word), rule=rule_text(rule), reason=reason)))
    # A climate in a place is placed, then measured: until it is placed,
    # the rule says how.
    messages.extend(_note(key, note) for key, note in rule_notes(brief))
    civilisation = brief["civilisation"]
    if civilisation["density"] == "none" and civilisation["realms"] == "authored":
        messages.append(_note("civilisation.realms",
                              Text("Realms & settlements: No peoples builds no realms at "
                                   "all, so “Only the realms I draw” has nothing to keep.")))
    return messages


def validate_brief(raw: Any) -> List[Dict[str, str]]:
    """What an author should know about a brief before it is built.

    An error stops a build (``build_refusal``); a warning is said and the
    build goes ahead. A value the schema could not read is a warning: it fell
    back to its default, and the world can be built from what is left.
    """
    from .metrics import describe_brief_contract
    brief, messages = _normalise(raw)
    land = brief["topology"]["land_fraction"]
    # Left to the land shape and planet, the share is theirs and in range.
    lo, hi = land if land is not None else (0.3, 0.3)
    land_ok = 0.0 <= lo <= 1.0 and 0.0 <= hi <= 1.0 and lo <= hi
    if land is None:
        pass
    elif not (0.0 <= lo <= 1.0 and 0.0 <= hi <= 1.0):
        messages.append(_note("topology.land_fraction",
                              Text("Land coverage asks for {low} to {high} of the "
                                   "surface; it has to stay between 0% and 100%.",
                                   low=_percent(lo), high=_percent(hi)),
                              "error"))
    elif lo > hi:
        messages.append(_note("topology.land_fraction",
                              Text("Land coverage: the least land ({low}) is more than "
                                   "the most ({high}). Swap them, or pick one of the "
                                   "bands.", low=_percent(lo), high=_percent(hi)),
                              "error"))
    else:
        band = _land_band((lo, hi))
        if band == "dry":
            messages.append(_note("topology.land_fraction",
                                  Text("With no ocean there is no sea to evaporate: the "
                                       "water is ice caps, their meltwater rivers and "
                                       "basin lakes, and most of the land is desert. "
                                       "Inland seas keep rain.")))
        elif (lo < 0.08 or hi > 0.65) and band != "inland":
            messages.append(_note("topology.land_fraction",
                                  Text("With this much or this little land, some of the "
                                       "other things you asked for may not fit.")))
    archetype = brief["topology"]["archetype"]
    if archetype == "archipelago" and land_ok and lo > 0.4:
        messages.append(_note("topology.land_fraction",
                              Text("High land coverage conflicts with a shattered archipelago.")))
    if archetype == "pangaea" and brief["civilisation"]["maritime"] == "dominant":
        messages.append(_note("civilisation.maritime",
                              Text("One compact continent leaves fewer separate seas for "
                                   "rival sea powers.")))
    messages.extend(_contradictions(brief))
    naming = brief["naming"]
    installed = _default_family_keys(brief)
    available = (set(naming["allowed_families"] or installed)
                 - set(naming["forbidden_families"]))
    if not available:
        messages.append(_note("naming.allowed_families",
                              Text("At least one language family must remain available."),
                              "error"))
    if available and naming["family_count"][1] > len(available):
        messages.append(_note("naming.family_count",
                              Text("The family range is wider than the allowed pool; "
                                   "CartoVox will use every available family at most.")))
    messages.extend(_note("must_have", message, "error")
                    for message in describe_brief_contract(brief)["conflicts"])
    return messages


def build_refusal(raw: Any) -> Optional[str]:
    """Why a brief cannot be built, or None when it can.

    A brief with an error used to be built anyway, with the error printed in
    the log nobody reads; the generate route answers with this instead, the
    way it refuses any other request it cannot run.
    """
    return refusal_for(validate_brief(raw))


def refusal_for(messages: List[Dict[str, str]]) -> Optional[str]:
    """The refusal ``validate_brief``'s messages add up to, if any."""
    errors = [message["message"] for message in messages
              if message["level"] == "error"]
    if not errors:
        return None
    return Text("Fix the World Brief before building: {errors}",
                errors=Joined(errors, " "))


#: What the Rainfall control does to the engine, on the balanced world.
#: Raising the planetary water budget alone barely touches the deserts: a
#: world's dry belts are made by the subtropical sinking air and by how far
#: ocean moisture can be carried and re-evaporated inland. So each setting
#: also moves those. Measured on one seed at half resolution: arid ~35% of
#: land desert, Earth-like ~20%, lush ~6%.
#:
#: These were absolute values once, and on any other planet they overwrote
#: its own: Lush lowered the tropics' rain from 1600 to 1500 mm. They are
#: now where each step lands from the balanced world's own values, which is
#: how GRADED_STEPS measures the step (see there).
WETNESS_OVERRIDES: Dict[str, Dict[str, float]] = {
    "arid": {"global_mean_precip_mm": 720.0, "subsidence_suppression": 0.95,
             "land_recycle": 0.55, "eddy_mixing": 0.35},
    "lush": {"global_mean_precip_mm": 1500.0, "subsidence_suppression": 0.50,
             "land_recycle": 0.85, "eddy_mixing": 0.70},
}

#: What the Climate control gave the balanced world as absolutes: a cold
#: world's seas 23 °C at the equator and -18 °C at the poles, a warm one's
#: 32 °C and -3 °C. On the ice-age preset "Cold" used to *warm* the equator,
#: 22 to 23 °C, because 23 was the value Cold wrote.
TEMPERATURE_BALANCED: Dict[str, Dict[str, float]] = {
    "cold": {"equator_sst_c": 23.0, "polar_sst_c": -18.0},
    "warm": {"equator_sst_c": 32.0, "polar_sst_c": -3.0},
}

#: What the Seasons control gave the balanced world: its axial tilt.
SEASONS_BALANCED: Dict[str, Dict[str, float]] = {
    "gentle": {"axial_tilt_deg": 14.0},
    "extreme": {"axial_tilt_deg": 38.0},
}

#: The Seasons control's other choices are the author's own seasons
#: (world/author_seasons.py), the same on every planet.
def _held_seasons() -> Dict[str, Dict[str, Any]]:
    from .author_seasons import PRESETS
    return {option: {"season_strength": PRESETS[option][0], "season_hold": PRESETS[option][1]}
            for option in ("no_summer", "no_winter", "none")}


SEASONS_HELD = _held_seasons()

#: What Geological age gave the balanced world.
AGE_BALANCED: Dict[str, Dict[str, Any]] = {
    "young": {"relief_scale": 1.28, "erosion_strength": 0.72,
              "erosion_passes": 1, "volcanism": 1.35},
    "old": {"relief_scale": 0.74, "erosion_strength": 1.35,
            "erosion_passes": 3, "volcanism": 0.65},
}

#: What Mountains gave the balanced world's relief: Old and subtle caps the
#: relief that Geological age leaves at this, Towering lifts it to at least
#: this. Applied as factors of the land shape's and planet's own relief.
MOUNTAIN_RELIEF = {"subtle": 0.78, "towering": 1.45}

#: What Great rivers gave the balanced world: how much drainage draws a river.
RIVERS_BALANCED: Dict[str, Dict[str, float]] = {
    "few": {"river_threshold_km2": 15000.0},
    "many": {"river_threshold_km2": 5500.0},
}

#: What the Story frame control does to the engine.
#:
#: It used to do nothing at all. Seven options were offered, collected,
#: autosaved and written into the saved world, and no stage of the pipeline
#: ever read the field — an author who chose "Imperial collapse" got the
#: same world as one who chose "Epic world history", down to the byte.
#:
#: A story frame is a claim about *people*, so it moves the settlement layer
#: and nothing physical: how far a realm reaches, how much ground stays
#: unclaimed, how far apart hearths and towns sit, and which suitability
#: terms lead. Deliberately disjoint from the fields the Civilisation and
#: Maritime controls compile to, so a frame can never overrule the control
#: the author set directly.
STORY_FRAME_OVERRIDES: Dict[str, Dict[str, Any]] = {
    "epic": {},
    "maritime_rivalry": {"w_coast": 0.20, "port_max_coast_km": 220.0,
                         "realm_reach_km": 2200.0},
    "frontier": {"wilderness_share": 0.40, "town_min_separation_km": 260.0,
                 "realm_reach_km": 2000.0},
    "migration": {"cradle_min_separation_km": 1900.0, "w_water": 0.18,
                  "wilderness_share": 0.34},
    "trade_crossroads": {"road_max_link_km": 3400.0, "w_resources": 0.09,
                         "realm_reach_km": 3100.0, "n_towns": 520},
    "imperial_collapse": {"realm_reach_km": 1600.0, "wilderness_share": 0.36,
                          "pass_min_separation_km": 520.0},
    "exploration": {"settled_landmass_min_km2": 3.0e5, "w_coast": 0.18,
                    "town_min_separation_km": 220.0},
}

#: What the Coasts control does to the engine, on the balanced world.
#:
#: Broken, fjorded and drowned used to compile to one identical set of three
#: numbers: an author choosing between them was choosing between three names
#: for the same coastline. They are three different causes, so they get
#: three different signatures — a fjord is glacially cut, a drowned coast is
#: a flooded shelf, a broken coast is neither. Like the other graded tables
#: these are where each step lands from the balanced world (GRADED_STEPS):
#: Drowned on the drowned interior used to *halve* its flooded basins.
COAST_OVERRIDES: Dict[str, Dict[str, Any]] = {
    "broken": {"land_break_m": 390.0, "land_break_scale": 155.0,
               "n_interior_basins": 5},
    # Deep, narrow, long inlets — the geometry of a drowned glacial valley.
    # The outlet glaciers cut their troughs deeper below the sea, so more of
    # a glaciated coast is notched by fjords the sea now fills
    # (world/glaciation.py). It deliberately does *not* switch the world's
    # glacial history on: that would change lakes, till and erosion
    # everywhere from a control that only says "coasts".
    "fjorded": {"land_break_m": 430.0, "land_break_scale": 205.0,
                "land_break_reach_km": 240.0, "land_break_relief_m": 560.0,
                "n_interior_basins": 5, "glacial_fjord_depth_m": 1000.0},
    "drowned": {"land_break_m": 330.0, "land_break_scale": 120.0,
                "n_interior_basins": 6, "shelf_outer_km": 320.0,
                "coastal_plain_m": 55.0, "coastal_transition_km": 245.0,
                "interior_basin_flood_chance": 0.34},
    "smooth": {"land_break_m": 120.0, "craton_warp": 0.08},
}

# --- the graded controls as steps -------------------------------------------
#
# A graded choice used to be an absolute value written over whatever the land
# shape and planet had made: Warm cooled the tropics' poles from 4 to -3 °C,
# Lush lowered their rain, Cold warmed the ice age's equator. Each choice is
# now a step from that baseline, sized by what it always did to the balanced
# world -- so on the balanced world every choice still gives exactly the
# value it gave, and on every other world it moves the planet's own value the
# way its word says. Temperatures, tilt, shares, counts and chances step by a
# difference; amounts (rain, relief, distances, thresholds) by a ratio.
# Temperature and relief credit a same-direction grade already supplied by
# the planet, completing only the remaining balanced grade. Advanced numbers
# still win last; other graded controls retain their relative steps.

#: Fields a step moves by adding; every other stepped field is scaled.
_ADDITIVE = frozenset({
    "equator_sst_c", "polar_sst_c", "axial_tilt_deg",
    "subsidence_suppression", "land_recycle", "eddy_mixing",
    "erosion_passes", "n_interior_basins", "interior_basin_flood_chance",
})

#: Bounds a step keeps to where config.LIMITS has none.
_STEP_BOUNDS = {"subsidence_suppression": (0.0, 1.0),
                "land_recycle": (0.0, 1.0), "eddy_mixing": (0.0, 1.0)}


def _steps(table: Mapping[str, Mapping[str, Any]]) -> Dict[str, Dict[str, Tuple[str, float]]]:
    """The steps a balanced-world table measures, field by field."""
    from .config import CONFIG
    out: Dict[str, Dict[str, Tuple[str, float]]] = {}
    for option, values in table.items():
        out[option] = {}
        for name, value in values.items():
            default = getattr(CONFIG, name)
            out[option][name] = (("add", round(value - default, 6))
                                 if name in _ADDITIVE
                                 else ("scale", value / default))
    return out


#: Every graded control's step, by brief field and choice: (how, amount) per
#: config field. The neutral middle ("auto", Forests' "natural") has none.
GRADED_STEPS: Dict[str, Dict[str, Dict[str, Tuple[str, float]]]] = {
    "climate.temperature": _steps(TEMPERATURE_BALANCED),
    "climate.wetness": _steps(WETNESS_OVERRIDES),
    "climate.seasonality": _steps(SEASONS_BALANCED),
    "climate.forests": _steps({option: {"forest_cover": cover}
                               for option, cover in FOREST_COVER.items()}),
    "hydrology.great_rivers": _steps(RIVERS_BALANCED),
    "geology.coasts": _steps(COAST_OVERRIDES),
    # Relief is shared with Mountains, and stepped once for both below.
    "geology.age": _steps({option: {name: value for name, value in row.items()
                                    if name != "relief_scale"}
                           for option, row in AGE_BALANCED.items()}),
}


def _stepped(baseline: Any, name: str, how: str, amount: float,
             *, credit: bool = False) -> Any:
    """One field of the baseline, moved one step."""
    current = getattr(baseline, name)
    if name == "axial_tilt_deg":
        return _stepped_tilt(float(current), amount)
    value = current + amount if how == "add" else current * amount
    if credit:
        # A temperature or relief grade can already be supplied by the
        # selected planet. Complete its familiar balanced-world grade rather
        # than applying that grade twice. Opposite-direction baselines keep
        # their relative step. The original baseline, before age/mountains,
        # decides this; Earth keeps every legacy age/mountain combination.
        from .config import CONFIG
        default = getattr(CONFIG, name)
        endpoint = default + amount if how == "add" else default * amount
        direction = endpoint - default
        if direction * (current - default) > 0:
            value = max(current, endpoint) if direction > 0 else min(current, endpoint)
    low, high = _STEP_BOUNDS.get(name, (None, None))
    if low is not None:
        value = max(low, value)
    if high is not None:
        value = min(high, value)
    if isinstance(current, int) and not isinstance(current, bool):
        return int(round(value))
    return round(float(value), 6)


def _stepped_tilt(current: float, amount: float) -> float:
    """The Seasons step on the tilt the seasons see, on the same side of 90.

    Extreme adds to the tilt and Gentle takes from it, which is right for
    every planet short of 90 degrees. A planet turned over past 90 has the
    seasons of 180 minus its tilt (97 degrees is 83), so adding would have
    *softened* its seasons; the step moves that seasonal tilt instead and
    keeps the planet turned over, spinning the way it did. Either way the
    step stops at 0 and at 90, where the seasons are already as gentle or
    as harsh as a tilt can make them -- short of 90 by half a degree on a
    turned-over planet, because exactly 90 is upright again (orbit.py) and
    would quietly reverse its spin.
    """
    from .orbit import effective_obliquity, is_turned_over
    turned = is_turned_over(current)
    seen = min(max(effective_obliquity(current) + amount, 0.0),
               TURNED_OVER_STEP_CAP if turned else 90.0)
    value = 180.0 - seen if turned else seen
    return round(float(value), 6)


#: How close to 90 the Seasons step takes a turned-over planet's seasonal
#: tilt: 89.5 leaves it at 90.5, still turned over.
TURNED_OVER_STEP_CAP = 89.5


def relief_factor(age: Any, mountains: Any) -> float:
    """How far Geological age and Mountains move the baseline's relief.

    Age moves it; Old and subtle caps it and Towering lifts it, as they
    always did on the balanced world (1.28 young, at most 0.78 subtle, at
    least 1.45 towering).
    """
    factor = float(AGE_BALANCED.get(str(age), {}).get("relief_scale", 1.0))
    if mountains == "subtle":
        factor = min(factor, MOUNTAIN_RELIEF["subtle"])
    elif mountains == "towering":
        factor = max(factor, MOUNTAIN_RELIEF["towering"])
    return factor


_DESERT_WORDS = re.compile(r"\b(deserts?|arid|dry ?lands?|drylands?|droughts?|dunes?|waste(?:land)?s?)\b")
_LUSH_WORDS = re.compile(r"\b(jungles?|rain ?forests?|monsoons?|lush|swamps?|marsh(?:es|land)?)\b")


def effective_wetness(brief: Dict[str, Any]) -> str:
    """The Rainfall the engine is given: the Rainfall control, and only it.

    Rule words used to move it. With Rainfall on Earth-like, "Avoid:
    jungles" compiled to an arid world and "Avoid: wastelands of the north"
    to a lush one while the control still said Earth-like and the checks
    panel listed both rules as left to the author; once Rainfall was set,
    the rule lost without a word. What the rules lean toward is now a
    suggestion the reading offers with an Apply (``rule_wetness``), so the
    compiled world only ever has the Rainfall the page shows.
    """
    return str((brief.get("climate") or {}).get("wetness") or AUTO)


#: The three rule lists and what the page calls each, in the page's order.
RULE_LISTS = (("must_have", "Must have"), ("prefer", "Prefer"),
              ("avoid", "Avoid"))


def rule_wetness(brief: Dict[str, Any]) -> Dict[str, Any]:
    """Which way the brief's own rules lean on Rainfall, said as rules.

    Read the way the search reads a rule: a desert under Must have or Prefer
    leans dry, under Avoid it leans wet, and a negating word in front ("no
    deserts", "few jungles") turns it round; jungles, rainforests and swamps
    lean the other way. ``value`` is ``arid`` or ``lush`` when every rule
    that leans agrees, else None; ``rules`` names those rules as the page
    shows them ("Avoid: jungles"), and ``conflict`` the rules when they lean
    both ways. Nothing here changes the brief: the reading offers it.
    """
    leaning: Dict[str, List[str]] = {"arid": [], "lush": []}
    from .region_briefs import qualified_waste_spans
    for key, word in RULE_LISTS:
        for rule in brief.get(key) or []:
            text = str(rule.get("rule", "") if isinstance(rule, dict) else rule).strip()
            lowered = text.lower()
            for start, end in qualified_waste_spans(lowered):
                lowered = lowered[:start] + " " * (end - start) + lowered[end:]
            # "A large desert in the centre" is one desert in one place
            # (world/climate_zones.py), not a drier planet: its words lean
            # nothing, as the description's do not.
            for row in zone_matches(lowered):
                lowered = (lowered[:row["start"]] + " " * (row["end"] - row["start"])
                           + lowered[row["end"]:])
            for pattern, wanted, opposite in ((_DESERT_WORDS, "arid", "lush"),
                                              (_LUSH_WORDS, "lush", "arid")):
                match = pattern.search(lowered)
                if not match:
                    continue
                flipped = (key == "avoid") != bool(_negated(lowered, match))
                said = Text("{list}: {rule}", list=Text(word), rule=text)
                bucket = leaning[opposite if flipped else wanted]
                if said not in bucket:
                    bucket.append(said)
    if leaning["arid"] and leaning["lush"]:
        return {"value": None, "rules": [],
                "conflict": leaning["arid"] + leaning["lush"]}
    for value in ("arid", "lush"):
        if leaning[value]:
            return {"value": value, "rules": leaning[value], "conflict": []}
    return {"value": None, "rules": [], "conflict": []}


def _rule_wetness_cue(brief: Dict[str, Any], said: Optional[tuple], at: int
                      ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """The Rainfall suggestion the rules make, as a cue or as an echo.

    A cue when the description says nothing about rain; an echo when it
    does, because one control takes one suggestion and the description is
    the author's own account of the world. ``said`` is the description's
    Rainfall claim, ``(start, value, label, evidence)``, when it has one.
    """
    field = "climate.wetness"
    control = THESIS_FIELD_CONTROLS.get(field, "")
    leaning = rule_wetness(brief)
    quoted = Joined((Text("“{value}”", value=rule)
                     for rule in leaning["rules"] or leaning["conflict"]), ", ")
    if leaning["conflict"]:
        return None, {"kind": "echo", "field": field, "control": control,
                      "at": at, "evidence": "; ".join(leaning["conflict"]),
                      "label": "", "agrees_with": "", "same": False,
                      "note": Text("Your rules lean both drier and wetter ({rules}), "
                                   "so they suggest no Rainfall.", rules=quoted)}
    if not leaning["value"]:
        return None, None
    value = leaning["value"]
    spec = BRIEF_FIELDS[field]
    label = Text("{field}: {choice}", field=Text(spec.label),
                 choice=Text(spec.option_label(value)))
    if said:
        _start, won_value, won_label, won_evidence = said
        same = won_value == value
        note = (Text("{rules} asks for the same Rainfall as “{won}” in your "
                     "description.", rules=quoted, won=won_evidence) if same else
                Text("{rules} suggests {label}, but your description asks for "
                     "{asked} (“{won}”), so that is the suggestion offered. "
                     "Rainfall is yours to choose.", rules=quoted, label=label,
                     asked=won_label, won=won_evidence))
        return None, {"kind": "echo", "field": field, "control": control,
                      "at": at, "evidence": "; ".join(leaning["rules"]),
                      "label": label, "agrees_with": won_evidence,
                      "same": same, "note": note}
    current = _brief_value(brief, field)
    return {"kind": "brief", "source": "rules", "at": at, "field": field,
            "control": control, "value": value, "label": label,
            "evidence": "; ".join(leaning["rules"]),
            "rules": list(leaning["rules"]),
            "current": current, "agrees": current == value}, None


def brief_overrides(raw: Optional[Dict[str, Any]], baseline: Any = None
                    ) -> Tuple[str, Dict[str, Any]]:
    """Compile creative choices into conservative, existing engine controls.

    ``baseline`` is the config the graded choices step from: the land shape
    with the planet type on it (world/composition.py composes it). Without
    one they step from the land shape's preset alone.
    """
    brief = normalize_brief(raw)
    archetype = brief["topology"]["archetype"]
    if baseline is None:
        baseline = get_preset_config(archetype)
    overrides, _origin = compile_choices(brief, baseline)
    return archetype, overrides


def _size_grading(brief: Dict[str, Any]) -> Optional[Tuple[str, float]]:
    """The Must have or Prefer list asking for continents of graded sizes,
    and how far to grow the larger half for it; None when neither asks."""
    from .metrics import author_rule_spec
    for key, mode in (("must_have", "must"), ("prefer", "prefer")):
        for rule in brief.get(key) or []:
            spec = author_rule_spec(rule, mode)
            low = spec.get("low")
            if (spec.get("kind") == "range" and spec.get("metric") == "continent_size_ratio"
                    and low is not None and low > 1.0):
                return key, round(min(4.0, max(2.5, 1.25 * float(low))), 3)
    return None


def _shape_levers(brief: Dict[str, Any]) -> List[Tuple[str, str, Any]]:
    """The measured lines a setting lays down rather than leaves to the
    seed: (list, setting, value) for Few islands, Avoid many islands and a
    Temperate world, each a ceiling on what is measured.

    A ceiling of H islands keeps three in five of them, so a build a little
    busier than its card still keeps the line; a ceiling of H% tropical land
    keeps nuclei 58 - H degrees from the equator (40 for a Temperate world).
    """
    from .metrics import author_rule_spec
    levers: Dict[str, Tuple[str, Any]] = {}
    for key, mode in (("must_have", "must"), ("prefer", "prefer"), ("avoid", "avoid")):
        for rule in brief.get(key) or []:
            spec = author_rule_spec(rule, mode)
            high = spec.get("high")
            if (spec.get("kind") != "range" or spec.get("outside") or high is None
                    or spec.get("low") is not None):
                continue
            if spec.get("metric") == "island_count":
                levers.setdefault("island_limit", (key, max(0, int(round(0.6 * float(high))))))
            elif spec.get("metric") == "tropical_land_share" and float(high) < 30.0:
                levers.setdefault("craton_min_latitude_deg",
                                  (key, float(min(50.0, max(20.0, 58.0 - float(high))))))
    return [(key, name, value) for name, (key, value) in levers.items()]


def compile_choices(brief: Dict[str, Any], baseline: Any
                    ) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """What a read brief asks of the engine, and which control asked.

    Returns the overrides and, for each one, the brief field that set it
    ("climate.temperature", "story_frame", ...), so the reading and the
    Advanced sheet can say where a value came from. A graded control left on
    its middle sets nothing: the baseline's own value stands.
    """
    overrides: Dict[str, Any] = {}
    origin: Dict[str, str] = {}

    def put(path: str, values: Mapping[str, Any]) -> None:
        for name, value in values.items():
            overrides[name] = value
            origin[name] = path

    def step(path: str, choice: Any) -> None:
        for name, (how, amount) in GRADED_STEPS[path].get(str(choice), {}).items():
            put(path, {name: _stepped(baseline, name, how, amount,
                                    credit=path == "climate.temperature")})

    # The story frame goes down first, so an explicit Civilisation or
    # Maritime choice below always has the last word over it.
    put("story_frame", STORY_FRAME_OVERRIDES.get(
        str(brief.get("story_frame") or "epic"), {}))
    # A band is a target and wins; no band leaves the share to the land
    # shape and planet.
    land = brief["topology"].get("land_fraction")
    if isinstance(land, (list, tuple)) and len(land) == 2:
        try:
            put("topology.land_fraction", {
                "target_land_fraction": (float(land[0]) + float(land[1])) / 2.0})
        except (TypeError, ValueError):
            pass
    # Two worlds: the continents in two zones with a wide, islandless ocean
    # between them (tectonics._build_counted_continents), however many
    # continents the land shape or a Must-have count makes.
    if brief["topology"].get("ocean_divide") == "wide":
        put("topology.ocean_divide", {"continent_zones": 2,
                                      "continent_zone_gap_km": OCEAN_DIVIDE_GAP_KM})
    # A continent count the search measures is one the geography aims at
    # too: the same Must-have line lays that many continents down.
    from .story_contract import MAX_CONTINENTS, band_target, continent_band
    for key in ("must_have", "prefer"):
        bands = [band for band in (continent_band(rule)
                                   for rule in brief.get(key) or [])
                 if band is not None and band[1] > 0]
        if bands:
            band = bands[0]
            if key == 'must_have' and len(bands) > 1:
                intersection = (max(low for low, _ in bands), min(high for _, high in bands))
                if intersection[0] <= intersection[1]:
                    band = intersection
            put(key, {"continent_target": max(
                1, min(MAX_CONTINENTS, band_target(band)))})
            break
    # Large and small continents, on a counted world, are laid down large
    # and small. Counted continents are drawn near one size, so a count with
    # "graded continent sizes" met both on one seed in thirty
    # (2026-12-07, 32 seeds each of two, three and four continents); grown
    # 2.5 times, on two in three, the count itself about as often as before.
    counted = (overrides.get("continent_target")
               or int(getattr(baseline, "continent_target", 0) or 0) > 0
               or max(int(overrides.get("continent_zones") or 0),
                      int(getattr(baseline, "continent_zones", 0) or 0)) > 1)
    grading = _size_grading(brief) if counted else None
    if grading is not None:
        put(grading[0], {"continent_size_grading": grading[1]})
    # Few islands and a Temperate world: no seed-to-seed chance moved them
    # (2026-12-07, 36 seeds: Avoid many islands on a supercontinent held on
    # 13, a Temperate world on 1), so the line sets the lever that does.
    for key, name, value in _shape_levers(brief):
        put(key, {name: value})

    geology = brief.get("geology", {})
    age, mountains = geology.get("age", AUTO), geology.get("mountains", AUTO)
    step("geology.age", age)
    if mountains == "flat":
        # No mountains at all: the land is levelled to a low plain once it
        # is built, for an author who sculpts every range themselves.
        put("geology.mountains", {"land_relief": "flat"})
    factor = relief_factor(age, mountains)
    if factor != 1.0:
        put("geology.mountains" if mountains in MOUNTAIN_RELIEF else "geology.age",
            {"relief_scale": _stepped(baseline, "relief_scale", "scale", factor,
                                      credit=True)})
    step("geology.coasts", geology.get("coasts"))

    climate = brief.get("climate", {})
    step("climate.temperature", climate.get("temperature"))
    step("climate.wetness", effective_wetness(brief))
    step("climate.seasonality", climate.get("seasonality"))
    put("climate.seasonality", SEASONS_HELD.get(str(climate.get("seasonality")), {}))
    # Forests: how readily trees close in where the climate allows them
    # (world/biomes.py). "natural" is the world as the climate grows it.
    step("climate.forests", climate.get("forests"))
    step("hydrology.great_rivers",
         (brief.get("hydrology") or {}).get("great_rivers"))

    # Peoples, magic and names: no land shape or planet sets these, so a
    # choice here is the value itself.
    civilisation = brief.get("civilisation", {})
    density = civilisation.get("density")
    if density in ("authored", "none"):
        # Only the author's own places, or nobody at all. The counts do not
        # apply: "authored" keeps exactly what was drawn or pinned and
        # "none" places nothing, so no realms, roads or lanes are built.
        put("civilisation.density", {"civilisation": density})
    elif density == "sparse":
        put("civilisation.density",
            {"n_cradles": 4, "n_secondary": 7, "n_minor_realms": 4})
    elif density == "dense":
        put("civilisation.density",
            {"n_cradles": 10, "n_secondary": 28, "n_minor_realms": 18})
    # A separate question: bringing your own lore used to sit in the same
    # chain as the density, so it silently dropped Sparse and Dense.
    if civilisation.get("lore") == "none":
        put("civilisation.lore", {"generated_lore": "none"})
    # Another: where the realms come from. "authored" keeps every town the
    # density asks for and grows only the realms the author draws.
    if civilisation.get("realms") == "authored" and density != "none":
        put("civilisation.realms", {"realm_source": "authored"})
    # What a wide ocean means to the peoples either side of it. Connected
    # asks for nothing, so an Advanced choice still stands.
    if civilisation.get("overseas_contact") in ("distant", "out_of_contact"):
        put("civilisation.overseas_contact",
            {"continent_contact": civilisation["overseas_contact"]})
    maritime = civilisation.get("maritime")
    if maritime == "dominant":
        put("civilisation.maritime", {"build_sea_lanes": True, "port_share": 0.78,
                                      "sea_lane_max_km": 4200.0})
    elif maritime == "inland":
        put("civilisation.maritime", {"port_share": 0.22, "sea_lane_max_km": 2200.0})

    magic = brief.get("magic", {})
    prevalence = magic.get("prevalence", "rare")
    if prevalence == "absent":
        put("magic.prevalence", {"fantasy_enabled": False})
    elif prevalence in ("whispered", "rare"):
        put("magic.prevalence", {"fantasy_enabled": True,
                                 "n_themes": 2 if prevalence == "whispered" else 3})
    elif prevalence == "regional":
        put("magic.prevalence", {"fantasy_enabled": True, "n_themes": 5})
    elif prevalence == "common":
        put("magic.prevalence", {"fantasy_enabled": True, "n_themes": 6})
    elif prevalence == "world_defining":
        # Six is every theme there is, so asking for seven was the same
        # world as asking for six: Common and World-defining compiled
        # identically. A world-defining magic is instead one whose places of
        # power are large enough to organise geography, with the ley web
        # drawn because the author has said it matters.
        put("magic.prevalence", {"fantasy_enabled": True, "n_themes": 6,
                                 "power_radius_km": 700.0})
    put("magic.source", {"magic_source": str(magic.get("source") or "geological")})
    put("magic.cost", {"magic_cost": str(magic.get("cost") or "high")})

    naming = brief.get("naming", {})
    count = naming.get("family_count") or [2, 6]
    put("naming.max_syllables",
        {"name_max_syllables": int(naming.get("max_syllables") or 4)})
    put("naming.apostrophes",
        {"name_apostrophe_policy": str(naming.get("apostrophes") or "rare")})
    put("naming.family_count", {"name_family_min": int(count[0]),
                                "name_family_max": int(count[1])})
    put("naming.family_relation", {"name_family_relation": str(
        naming.get("family_relation") or "related_cluster")})
    put("naming.allowed_families",
        {"name_allowed_families": tuple(naming.get("allowed_families") or ())})
    put("naming.forbidden_families",
        {"name_forbidden_families": tuple(naming.get("forbidden_families") or ())})
    return overrides, origin


def compile_brief(raw: Optional[Dict[str, Any]], *, seed: int,
                  width: Optional[int] = None, height: Optional[int] = None,
                  expert_overrides: Optional[Dict[str, Any]] = None,
                  planet_profile: Optional[str] = None,
                  ) -> Tuple[PlanetConfig, Dict[str, Any], List[Dict[str, str]]]:
    """The config a brief builds: land shape, planet, brief, then Advanced.

    ``expert_overrides`` are the author's Advanced changes, which win last.
    The planet type is composed here from ``planet_profile`` rather than
    arriving inside them, so the brief's choices can sit on top of it
    (world/composition.py).
    """
    from .composition import compose
    brief = normalize_brief(raw)
    cfg = compose(brief, planet_profile, expert_overrides)["config"]
    dimensions = {"seed": seed}
    if width is not None:
        dimensions["width"] = int(width)
    if height is not None:
        dimensions["height"] = int(height)
    cfg = apply_dict_overrides(cfg, dimensions)
    # Validated as written, so a field that fell back to its default is said.
    return cfg, brief, validate_brief(raw)


#: Genres to start from. A genre is a mood, not a landform, so each one is a
#: description written in words the reader acts on: choosing one writes it
#: into the description and applies its reading, the way "Use an example"
#: does, and every suggestion it makes is one the author can see and undo.
GENRE_STARTS: Tuple[Dict[str, str], ...] = (
    {"id": "high_fantasy", "name": "High fantasy",
     "thesis": ("Twin continents under towering young mountains, with great "
                "forests in the west and old, dense river kingdoms in the "
                "east. Magic is regional, held in places of power. The map "
                "must show the one pass through the mountains.")},
    {"id": "sword_and_sandal", "name": "Sword and sandal",
     "thesis": ("A warm inner sea ringed by city-states, olive groves and "
                "rugged coastlines, with seafaring fleets on every shore. The "
                "interior is dry hill country. The map must show the "
                "straits.")},
    {"id": "frozen_north", "name": "Frozen north",
     "thesis": ("A cold world of taiga, fjords and long winters, where "
                "longships raid along the coasts and sparse holdfasts cling "
                "to the valleys. The map must show where the ice ends.")},
    {"id": "archipelago", "name": "Archipelago",
     "thesis": ("A shattered archipelago of volcanic islands on a warm, "
                "endless sea, with coral reefs and island traders. Seafaring "
                "is everything. The map must show which islands can see each "
                "other.")},
    {"id": "desert_empire", "name": "Desert empire",
     "thesis": ("One great continent with a vast arid interior of dunes and "
                "salt lakes, crossed by caravans between oases. One great "
                "river feeds an old empire. The map must show how far the "
                "desert reaches.")},
    {"id": "alien_world", "name": "Alien world",
     "thesis": ("A tidally locked world under a red dwarf, wrapped in thick "
                "air, its seas briny and its land lush with jungles and many "
                "rivers. Storms circle the day side, and sparse frontier "
                "peoples settle the twilight. The map must show the twilight "
                "ring.")},
)


def list_starter_briefs() -> List[Dict[str, Any]]:
    """Every preset's starter brief and example thesis.

    ``planet_profile`` names the planet type a planetary preset now is, so
    "Use an example" can offer that planet's example: keyed on the
    geography alone it reached nine of the nineteen.
    """
    from .planet_classes import alias_for
    rows = []
    for key, value in PRESETS.items():
        alias = alias_for(key) or {}
        rows.append({
            "id": key, "name": ARCHETYPE_NAMES.get(key, value["name"]),
            "description": value["description"], "brief": starter_brief(key),
            "example_thesis": EXAMPLE_THESES.get(key, EXAMPLE_THESES["balanced"]),
            "planet_profile": (alias["id"] if alias.get("kind") == "planet_profile"
                               else None)})
    return rows


# --- the vocabulary, said out loud -----------------------------------------
#
# A tester reverse engineered this table by feeding the reading isolated
# sentences, because nothing in CartoVox or its documentation said which
# words it knows. That is a reasonable thing to do and an unreasonable thing
# to require. The phrases are data; they can describe themselves.

def _spans(body: str):
    """Walk a pattern once, reporting each character's bracket depth.

    Alternation inside a group is not alternation between phrases. Splitting
    the raw string on "|" tore "mostly (ocean|sea|water)" into three
    fragments, one of which was the word "water)".
    """
    depth = 0
    for index, char in enumerate(body):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        yield index, char, depth


def _drop_lookaheads(body: str) -> str:
    """Remove (?!...) and (?<!...) groups, which may themselves contain groups."""
    while True:
        starts = [index for index in (body.find("(?!"), body.find("(?<!")) if index >= 0]
        if not starts:
            return body
        start = min(starts)
        depth = 0
        for index, char, _ in _spans(body[start:]):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    body = body[:start] + body[start + index + 1:]
                    break
        else:
            return body[:start]


def _split_alternatives(body: str) -> List[str]:
    parts, last = [], 0
    for index, char, depth in _spans(body):
        if char == "|" and depth == 0:
            parts.append(body[last:index])
            last = index + 1
    parts.append(body[last:])
    return parts


#: Most rows are a flat list of synonyms and print themselves. A few are a
#: grammar rather than a phrase family — a number followed by any of several
#: nouns — and flattening one into an alternation would publish a list no
#: author would ever type. Those rows declare what to show instead.
#: Keyed by a distinctive fragment of the pattern it belongs to.
PHRASE_EXAMPLES = {
    _TEMPERATE_STORY: ("a temperate world", "lands in the temperate belts", "no tropical land"),
    _STRAIT_PAIR.pattern: ("two continents divided by a narrow strait", "2 landmasses separated by a sea channel"),
    "metal[ -]rich": ("metal-rich mountains", "ore-rich mountains", "mountains rich in metals"),
    "polities|empires": ("six warring realms", "6 territories",
                         "three kingdoms", "4 rival nations"),
    r"\bancient\s+": ("ancient observatories", "ancient temples", "ancient ruins",
                      "ancient stone towers", "ancient city walls"),
    **season_words.EXAMPLES,
}


def _readable(pattern: str) -> List[str]:
    """Turn one phrase family's regex back into the phrases an author types.

    Approximate on purpose: a trailing `\\w*` becomes an ellipsis because the
    family really does accept any ending, and an optional hyphen is shown
    hyphenated because that is the form people write. The goal is a list an
    author can scan, not a second copy of the grammar.
    """
    body = pattern.strip()
    # A row whose pattern is a grammar rather than a list says so, and its
    # declared examples are published in place of a flattened alternation.
    for marker, examples in PHRASE_EXAMPLES.items():
        if marker in body:
            return list(examples)
    body = re.sub(r"^\\b\(", "", body)
    body = re.sub(r"\)\\b$", "", body)
    body = _drop_lookaheads(body)
    out: List[str] = []
    for alt in _split_alternatives(body):
        alt = alt.strip()
        if not alt:
            continue
        alt = alt.replace(r"\w*", "…").replace(r"\s+", " ").replace(r"\s", " ")
        # An optional group reads as a choice the author may leave out.
        alt = re.sub(r"\(\?:([^()]*)\)\?",
                     lambda m: f"[{m.group(1).replace('|', ' or ')}]", alt)
        alt = re.sub(r"\(\?:([^()]*)\)",
                     lambda m: f"({m.group(1).replace('|', ' or ')})", alt)
        alt = alt.replace("-?", "-").replace(" ?", " ")
        # Plain capture groups carry choices too, and must be rewritten while
        # their bodies are still free of brackets — the `ages?` rule below
        # introduces brackets of its own and would hide the outer group.
        while True:
            rewritten = re.sub(
                r"\(([^()|]*\|[^()]*)\)\??",
                lambda m: "(" + m.group(1).replace("|", " or ") + ")", alt)
            if rewritten == alt:
                break
            alt = rewritten
        # An optional group keeps its brackets but not its padding, so
        # "magic (is )?everywhere" reads as "magic (is) everywhere".
        alt = re.sub(r"\(([^()]*?)\s*\)\?\s*", r"(\1) ", alt)
        alt = alt.replace(",?", ",")
        alt = re.sub(r"([a-z])\?", r"(\1)", alt)       # ages? -> age(s)
        alt = alt.replace("\\", "").strip()
        alt = re.sub(r"\s{2,}", " ", alt)
        if alt:
            out.append(alt)
    return out


def vocabulary() -> Dict[str, Any]:
    """Every phrase the thesis reading knows, and what each one sets.

    Four channels, because they behave differently and an author needs to
    know which one they are talking to. Brief and planet cues propose a
    control; setting cues propose Advanced fields; unsupported phrases are
    recognised precisely so CartoVox can say it will not model them.
    """
    from .thesis_numbers import vocabulary as numeric_vocabulary
    number_rows = numeric_vocabulary()
    from .thesis_switches import vocabulary as switch_vocabulary
    switch_rows = switch_vocabulary()
    from .thesis_places import vocabulary as place_vocabulary
    place_rows = place_vocabulary()
    from .metrics import RULE_PHRASES, UNMEASURED_RULES
    from .brief_limits import catalog as limits_catalog

    brief_rows = [{
        "phrases": _readable(pattern),
        "sets": field,
        "control": THESIS_FIELD_CONTROLS.get(field, ""),
        "value": value,
        "reads_as": label,
    } for pattern, field, value, label in THESIS_CUES]

    planet_rows = [{
        "phrases": _readable(pattern),
        "sets": "planet.profile",
        "control": "planet-pills",
        "value": profile_id,
        "reads_as": label,
    } for pattern, profile_id, label in THESIS_PLANET_CUES]

    setting_rows = [{
        "phrases": _readable(pattern),
        "sets": ", ".join(sorted(values)),
        "control": "settings-body",
        "value": {name: _plain_value(value) for name, value in values.items()},
        "reads_as": label,
    } for pattern, values, label in THESIS_SETTING_CUES]

    unsupported_rows = [{
        "phrases": _readable(pattern),
        "sets": "",
        "control": "",
        "value": None,
        "reads_as": note,
    } for pattern, note in THESIS_UNSUPPORTED]

    rule_rows = [{
        "phrases": sorted(phrases),
        "sets": spec[0],
        "control": "brief-must-have",
        "value": {"minimum": spec[1], "maximum": spec[2], "unit": spec[3]},
        "reads_as": ("left to you, not counted: "
                     + UNMEASURED_RULES[phrases][0].lower()
                     + UNMEASURED_RULES[phrases][1:]
                     if phrases in UNMEASURED_RULES
                     else "already a complaint, so Avoid leaves it alone"
                     if is_remedy else "flips to its complement under Avoid"),
    } for phrases, spec, is_remedy in RULE_PHRASES]
    # Counts are a grammar, not a phrase list, so the row shows examples.
    rule_rows.insert(0, {
        "phrases": ["exactly 3 continents", "thirty continents",
                    "about 30 continents", "20 to 30 continents",
                    "a dozen continents"],
        "sets": "major_continent_count",
        "control": "brief-must-have",
        "value": {"minimum": None, "maximum": None, "unit": ""},
        "reads_as": ("counted on every candidate, and the geography lays "
                     "that many continents down"),
    })
    from .metric_requests import vocabulary as metric_vocabulary
    rule_rows.extend(metric_vocabulary())

    return {
        "brief": brief_rows,
        "planet": planet_rows,
        "settings": setting_rows,
        "numbers": number_rows,
        "switches": switch_rows,
        "places": place_rows,
        "unsupported": unsupported_rows,
        "rules": rule_rows,
        "limits": limits_catalog(),
        "examples": {
            "story": [
                ("Tilt 30°.", "Offers a 30° axial tilt for review."),
                ("Planet radius 7000 km.", "Offers a planet radius of 7,000 km for review."),
                ("Exactly three continents.", "Makes three major continents a required candidate check."),
                ("A desert in the south.", "Suggests a desert in the south of the largest continent."),
            ],
            "must_have": [
                ("20 to 40 islands", "Requires between 20 and 40 mapped islands."),
                ("land coverage 25–40%", "Requires land to cover 25–40% of the world."),
            ],
            "prefer": [
                ("highest peak 6 ± 1 km", "Ranks candidates higher when their highest peak is 5 to 7 km."),
            ],
            "avoid": [
                ("polar land at least 10%", "Rules out candidates with 10% or more polar land."),
            ],
        },
        "counts": {
            "brief": len(brief_rows), "planet": len(planet_rows),
            "settings": len(setting_rows), "unsupported": len(unsupported_rows),
            "rules": len(rule_rows),
            "numbers": len(number_rows),
            "switches": len(switch_rows),
            "places": len(place_rows),
        },
        "notes": [
            "One control takes one request. Where two phrases reach the same "
            "control, the one written first in your description wins; the other is "
            "reported back rather than dropped.",
            "A negating word just before a phrase flips it where an opposite "
            "exists, so “few deserts” asks for the opposite of “deserts”.",
            "Hyphens are optional wherever one is shown, and a trailing … "
            "means the family accepts any ending of that word.",
            "Clear phrases can fill controls as you write. The reading shows which "
            "requests need review and which stay in your story.",
            "Numbers are read after their full name — “planet radius 7000 km”, "
            "not “radius 7000 km” — so the numbers in a story stay the story's. "
            "Write 1,000 or 1 000 for a thousand. A number the description cannot "
            "use is reported with the reason: out of range, not a whole number, "
            "missing its unit, or a setting only Advanced holds.",
            "An axial tilt is read in degrees — “"
            + "”, “".join(TILT_PHRASES[:4]) + "” — and “like Uranus” or "
            "“lying on its side” ask for Uranus's 98°. Past 90° the planet "
            "lies turned over and spins against its orbit.",
            "Counts of continents are read in words or digits — “30 "
            "continents”, “a dozen continents”, “20 to 30 continents” — and "
            "zones of them too: “5 zones of 6 continents”, “the other two "
            "zones, frosty”, “cannot be reached” set how many zones there "
            "are, how many sit toward the poles and how many no sea lane "
            "reaches.",
        ],
    }

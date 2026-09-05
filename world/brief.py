"""Author-facing World Briefs compiled into low-level simulation settings."""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional, Tuple

from .config import PlanetConfig, apply_dict_overrides
from .presets import PRESETS, get_preset_config


BRIEF_SCHEMA_VERSION = 2

LANGUAGE_FAMILIES = (
    "vahlen", "aeloria", "qadir", "shen", "motu", "khorash",
)
LANGUAGE_RELATIONS = ("one_family", "related_cluster", "varied_world")

ARCHETYPE_NAMES = {
    "balanced": "Balanced Continents",
    "pangaea": "One Great Continent",
    "archipelago": "Shattered Archipelago",
    "inland_sea": "The Inner Sea",
    "twin_hemispheres": "Twin Worlds",
    "ice_age": "Glacial Age",
    "tropical": "Verdant Tropics",
}

DEFAULT_BRIEF: Dict[str, Any] = {
    "schema_version": BRIEF_SCHEMA_VERSION,
    "title": "Untitled World Brief",
    "thesis": "",
    "story_frame": "epic",
    "topology": {
        "archetype": "balanced",
        "priority": "must",
        "land_fraction": [0.26, 0.36],
    },
    "geology": {"age": "mature", "coasts": "varied", "mountains": "prominent"},
    "climate": {"temperature": "temperate", "seasonality": "varied", "wetness": "varied"},
    "hydrology": {"great_rivers": "several", "lakes": "some"},
    "civilisation": {"density": "balanced", "contact": "old_trade_web", "maritime": "mixed"},
    "magic": {"prevalence": "rare", "source": "geological", "cost": "high"},
    "naming": {
        "readability": "novel_friendly",
        "max_syllables": 4,
        "apostrophes": "rare",
        "family_count": [2, 4],
        "family_relation": "related_cluster",
        "allowed_families": [],
        "forbidden_families": [],
        "tongues": [],
    },
    "must_have": [],
    "prefer": [],
    "avoid": [],
    "author_notes": "",
}


#: One worked thesis per silhouette. Each names a landform, a climate, how
#: people live with it, and what the map must show — the four things the
#: reading below looks for — so an author who starts from one starts well.
EXAMPLE_THESES = {
    "balanced": (
        "Three continents share one temperate world, divided by a wide "
        "ocean that only the western peoples have learned to cross. The "
        "east is an old, dense heartland of river kingdoms; the west is a "
        "sparse frontier under towering young mountains. The map must show "
        "the one strait that joins them."),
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
}

#: What a thesis can say that the structured controls can carry. Each entry
#: is a phrase family, the brief field it implies, the value, and how to
#: say that back to the author. Word boundaries keep "ports" out of
#: "supports" and "hot" out of "hotel".
THESIS_CUES = (
    (r"\b(archipelag\w*|island chains?|scattered islands|thousand islands)\b",
     "topology.archetype", "archipelago", "a shattered archipelago"),
    (r"\b(inner sea|inland sea|enclosed sea|great gulf)\b",
     "topology.archetype", "inland_sea", "an inner sea"),
    (r"\b(supercontinent|one great continent|single continent|pangaea)\b",
     "topology.archetype", "pangaea", "one great continent"),
    (r"\b(twin continents?|two continents|two great continents|two worlds)\b",
     "topology.archetype", "twin_hemispheres", "twin continents"),
    (r"\b(ice age|glaciat\w*|glaciers?|frozen|tundra|permafrost)\b",
     "climate.temperature", "cold", "a cold world"),
    (r"\b(warm|hot|sultry|sun-?scorched|balmy)\b",
     "climate.temperature", "warm", "a warm world"),
    (r"\b(tropic\w*|jungles?|rain ?forests?|monsoons?|humid|lush)\b",
     "climate.wetness", "lush", "lush, wet lands"),
    (r"\b(deserts?|arid|droughts?|dry ?lands?|parched|dust ?bowl)\b",
     "climate.wetness", "arid", "arid lands"),
    (r"\b(harsh winters?|long winters?|brutal seasons?|extreme seasons?|killing frosts?)\b",
     "climate.seasonality", "extreme", "extreme seasons"),
    (r"\b(volcan\w*|young mountains|violent geology|earthquakes?|lava)\b",
     "geology.age", "young", "young, violent geology"),
    (r"\b(ancient|worn down|eroded|old mountains|weathered)\b",
     "geology.age", "old", "old, eroded geology"),
    (r"\b(towering|colossal peaks?|sky-?piercing|great ranges?|high ranges?)\b",
     "geology.mountains", "towering", "towering mountains"),
    (r"\b(fjords?|fjorded)\b", "geology.coasts", "fjorded", "fjorded coasts"),
    (r"\b(drowned coasts?|sunken coasts?|flooded coasts?)\b",
     "geology.coasts", "drowned", "drowned coasts"),
    (r"\b(broken coasts?|ragged coasts?|shattered coasts?)\b",
     "geology.coasts", "broken", "broken coasts"),
    (r"\b(seafar\w*|maritime|naval|sailors?|fleets?|trade winds|harbou?r cities|ports?)\b",
     "civilisation.maritime", "dominant", "a sea-dominant civilisation"),
    (r"\b(landlocked|caravans?|steppes?|overland|horse ?lords)\b",
     "civilisation.maritime", "inland", "an inland civilisation"),
    (r"\b(great rivers?|mighty rivers?|river deltas?|river kingdoms?|a few rivers)\b",
     "hydrology.great_rivers", "few", "a few dominant rivers"),
    (r"\b(many rivers|river-?laced|laced with (many )?rivers|countless rivers|veined with rivers)\b",
     "hydrology.great_rivers", "many", "many river systems"),
    (r"\b(empires?|crowded|dense (cities|heartland|old world)|old kingdoms|ancient cities|teeming)\b",
     "civilisation.density", "dense", "a dense old world"),
    (r"\b(frontiers?|wilderness|sparse|untamed|few settlements|unsettled)\b",
     "civilisation.density", "sparse", "sparse frontiers"),
    (r"\b(no magic|magic is gone|without magic|mundane world)\b",
     "magic.prevalence", "absent", "no magic"),
    (r"\b(magic is (rare|scarce|costly)|rare magic|forbidden magic|rare and costly)\b",
     "magic.prevalence", "rare", "rare, costly magic"),
    (r"\b(magic (is )?everywhere|saturated with magic|world-?defining magic|sorcery rules|magic is (cheap|common))\b",
     "magic.prevalence", "world_defining", "world-defining magic"),
)

#: A negating word within a few words before a cue phrase: "few deserts",
#: "no jungles", "hardly any ice". Only cues with a stated opposite flip.
_NEGATION = re.compile(
    r"\b(no|few|fewer|less|little|without|hardly any|scarcely any|not many|"
    r"never|lacks?|lacking|free of|rarely)\b(?:\s+(?:[a-z]+|,))?\s*$"
)

#: What the opposite of a cue is, and how to say the negated request back.
THESIS_INVERSE = {
    ("climate.wetness", "arid"): ("lush", "few deserts, a lush world"),
    ("climate.wetness", "lush"): ("arid", "little rain, an arid world"),
    ("climate.temperature", "cold"): ("warm", "little ice, a warm world"),
    ("climate.temperature", "warm"): ("cold", "little warmth, a cold world"),
}

THESIS_ADVICE = {
    "geography": ("Name a landform or a climate — an inner sea, fjords, a "
                  "desert interior — and the reading can set the shape "
                  "controls from it."),
    "people": ("Say how people live with it: seafaring, a dense old "
               "heartland, a sparse frontier."),
    "map": ("Say what the map must show. A strait, a delta, where the ice "
            "ends: keep these for author review unless a supported check measures them."),
    "length": ("Two or three sentences work best: what the world is, what "
               "is scarce or contested, and what the map must show."),
}

#: Which brief control each cue field lives in, for the client's Apply.
THESIS_FIELD_CONTROLS = {
    "topology.archetype": "header-preset-select",
    "climate.temperature": "brief-temperature",
    "climate.wetness": "brief-wetness",
    "climate.seasonality": "brief-seasons",
    "geology.age": "brief-geology-age",
    "geology.mountains": "brief-mountains",
    "geology.coasts": "brief-coasts",
    "civilisation.maritime": "brief-maritime",
    "civilisation.density": "brief-density",
    "hydrology.great_rivers": "brief-rivers",
    "magic.prevalence": "brief-magic",
}


def _brief_value(brief: Dict[str, Any], field: str) -> Any:
    section, key = field.split(".", 1)
    value = (brief.get(section) or {}).get(key)
    return value


def read_thesis(thesis: Any, raw_brief: Optional[Dict[str, Any]] = None
                ) -> Dict[str, Any]:
    """Say what a thesis implies, and where the controls disagree with it.

    A thesis used to be prose the generator never read. This reads it the
    same way an editor would — for landforms, climates, ways of life and
    the thing the map must show — and reports each cue against the
    structured brief, so the author can apply it or reword the sentence.
    Nothing here changes the brief on its own.
    """
    import re
    text = str(thesis or "").strip()
    brief = normalize_brief(raw_brief)
    words = [word for word in re.split(r"\s+", text) if word]
    sentences = [part for part in re.split(r"[.!?]+", text) if part.strip()]
    lowered = text.lower()
    cues: List[Dict[str, Any]] = []
    seen_fields: set = set()
    for pattern, field, value, label in THESIS_CUES:
        match = re.search(pattern, lowered)
        if not match:
            continue
        # The first phrase that names a control wins; a second phrase for the
        # same control is reported as evidence, not a competing request.
        if field in seen_fields:
            continue
        seen_fields.add(field)
        evidence = match.group(0)
        # "Few deserts" asks for the opposite of "deserts". A negating word
        # just before the phrase flips the cue where an opposite exists, and
        # the evidence quotes the whole request so the author sees why.
        negation = _NEGATION.search(lowered[max(0, match.start() - 40):match.start()])
        if negation and (field, value) in THESIS_INVERSE:
            value, label = THESIS_INVERSE[(field, value)]
            evidence = lowered[max(0, match.start() - 40):match.end()][negation.start():]
        current = _brief_value(brief, field)
        cues.append({
            "field": field,
            "control": THESIS_FIELD_CONTROLS.get(field, ""),
            "value": value,
            "label": label,
            "evidence": evidence,
            "current": current,
            "agrees": current == value,
        })
    from .story_contract import continent_suggestion
    from .metrics import describe_brief_contract
    continent = continent_suggestion(text, brief.get("must_have") or [])
    if continent:
        cues.insert(0, continent)
    conflicts = [cue for cue in cues if not cue["agrees"]]
    themes = {cue["field"].split(".")[0] for cue in cues}
    if continent:
        themes.add("topology")
    advice: List[str] = []
    if not text:
        strength = "empty"
    else:
        if len(words) < 12:
            advice.append(THESIS_ADVICE["length"])
        if not themes & {"topology", "climate", "geology", "hydrology"}:
            advice.append(THESIS_ADVICE["geography"])
        if not themes & {"civilisation", "magic"}:
            advice.append(THESIS_ADVICE["people"])
        if not re.search(r"\b(map must show|must show|should show|show the)\b",
                         lowered):
            advice.append(THESIS_ADVICE["map"])
        strength = ("strong" if len(cues) >= 3 and not advice
                    else "workable" if len(cues) >= 2 or (cues and len(words) >= 12)
                    else "thin")
    return {
        "word_count": len(words),
        "sentence_count": len(sentences),
        "strength": strength,
        "cues": cues,
        "conflict_count": len(conflicts),
        "advice": advice,
        "search_contract": describe_brief_contract(brief),
        "note": ("The reading only suggests. Apply a cue to set that control; "
                 "only supported, applied controls are scored against previews. "
                 "The full thesis is kept with the world for author review."),
    }


def starter_brief(archetype: str = "balanced") -> Dict[str, Any]:
    archetype = archetype if archetype in PRESETS else "balanced"
    brief = copy.deepcopy(DEFAULT_BRIEF)
    brief["title"] = ARCHETYPE_NAMES.get(archetype, PRESETS[archetype]["name"])
    brief["topology"]["archetype"] = archetype
    land = {
        "pangaea": [0.29, 0.38], "archipelago": [0.18, 0.28],
        "inland_sea": [0.28, 0.38], "twin_hemispheres": [0.25, 0.35],
        "ice_age": [0.28, 0.40], "tropical": [0.22, 0.32],
    }.get(archetype)
    if land:
        brief["topology"]["land_fraction"] = land
    if archetype == "archipelago":
        brief["civilisation"]["maritime"] = "dominant"
    if archetype == "ice_age":
        brief["climate"]["temperature"] = "cold"
        brief["geology"]["coasts"] = "fjorded"
    if archetype == "tropical":
        brief["climate"]["temperature"] = "warm"
        brief["climate"]["wetness"] = "lush"
    return brief


def normalize_brief(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Merge a partial JSON brief with defaults while preserving author notes."""
    out = copy.deepcopy(DEFAULT_BRIEF)
    raw = raw or {}
    for key, value in raw.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key].update(copy.deepcopy(value))
        else:
            out[key] = copy.deepcopy(value)
    archetype = out.get("topology", {}).get("archetype", "balanced")
    if archetype not in PRESETS:
        out["topology"]["archetype"] = "balanced"

    # Schema-1 briefs only recorded a boolean hint. Preserve its intent while
    # filling the new bounded controls: related=True becomes the coherent
    # cluster default; False asks for the deliberately varied assignment.
    raw_naming = raw.get("naming") if isinstance(raw.get("naming"), dict) else {}
    naming = out["naming"]
    if "family_relation" not in raw_naming and "related_languages" in raw_naming:
        naming["family_relation"] = (
            "related_cluster" if raw_naming.get("related_languages")
            else "varied_world")
    relation = str(naming.get("family_relation") or "related_cluster")
    naming["family_relation"] = (
        relation if relation in LANGUAGE_RELATIONS else "related_cluster")
    count = naming.get("family_count", [2, 4])
    try:
        if not isinstance(count, (list, tuple)) or len(count) != 2:
            raise ValueError
        lo, hi = int(count[0]), int(count[1])
    except (TypeError, ValueError):
        lo, hi = 2, 4
    from .tongues import key_for, normalise_tongues
    naming["tongues"] = normalise_tongues(naming.get("tongues"))
    tongue_keys = [key_for(tongue["id"]) for tongue in naming["tongues"]]
    family_keys = tuple(LANGUAGE_FAMILIES) + tuple(tongue_keys)
    lo = max(1, min(len(family_keys), lo))
    hi = max(lo, min(len(family_keys), hi))
    if naming["family_relation"] == "one_family":
        lo = hi = 1
    naming["family_count"] = [lo, hi]
    allowed = [str(key) for key in naming.get("allowed_families") or []
               if str(key) in family_keys]
    forbidden = [str(key) for key in naming.get("forbidden_families") or []
                 if str(key) in family_keys]
    naming["allowed_families"] = list(dict.fromkeys(allowed))
    naming["forbidden_families"] = list(dict.fromkeys(forbidden))
    naming.pop("related_languages", None)
    out["schema_version"] = BRIEF_SCHEMA_VERSION
    return out


def validate_brief(raw: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    brief = normalize_brief(raw)
    messages: List[Dict[str, str]] = []
    land = brief["topology"].get("land_fraction", [0.26, 0.36])
    if not isinstance(land, (list, tuple)) or len(land) != 2:
        messages.append({"level": "error", "field": "topology.land_fraction",
                         "message": "Land fraction must be a minimum and maximum."})
        land_values = None
    else:
        try:
            lo, hi = float(land[0]), float(land[1])
            land_values = (lo, hi)
        except (TypeError, ValueError):
            land_values = None
            messages.append({"level": "error", "field": "topology.land_fraction",
                             "message": "Land fraction bounds must be numbers."})
    if land_values is not None:
        lo, hi = land_values
        if lo > hi:
            messages.append({"level": "error", "field": "topology.land_fraction",
                             "message": "Minimum land fraction cannot exceed maximum."})
        if lo < 0.08 or hi > 0.65:
            messages.append({"level": "warning", "field": "topology.land_fraction",
                             "message": "Extreme land coverage may overwhelm other requested features."})
    archetype = brief["topology"]["archetype"]
    if archetype == "archipelago" and land_values is not None and land_values[0] > 0.4:
        messages.append({"level": "warning", "field": "topology.land_fraction",
                         "message": "High land coverage conflicts with a shattered archipelago."})
    if archetype == "pangaea" and brief["civilisation"].get("maritime") == "dominant":
        messages.append({"level": "warning", "field": "civilisation.maritime",
                         "message": "A single compact continent offers fewer independent maritime theatres."})
    naming = brief["naming"]
    from .tongues import key_for
    installed = tuple(LANGUAGE_FAMILIES) + tuple(
        key_for(tongue["id"]) for tongue in naming.get("tongues") or [])
    available = (set(naming.get("allowed_families") or installed)
                 - set(naming.get("forbidden_families") or []))
    if not available:
        messages.append({
            "level": "error", "field": "naming.allowed_families",
            "message": "At least one language family must remain available.",
        })
    family_max = int((naming.get("family_count") or [2, 4])[1])
    if available and family_max > len(available):
        messages.append({
            "level": "warning", "field": "naming.family_count",
            "message": ("The family range is wider than the allowed pool; "
                        "Atlas will use every available family at most."),
        })
    from .metrics import describe_brief_contract
    messages.extend({"level": "error", "field": "must_have", "message": message}
                    for message in describe_brief_contract(brief)["conflicts"])
    return messages


#: What the Rainfall control does to the engine. Raising the planetary water
#: budget alone barely touches the deserts: a world's dry belts are made by
#: the subtropical sinking air and by how far ocean moisture can be carried
#: and re-evaporated inland. So each setting also moves those. Measured on
#: one seed at half resolution: arid ~35% of land desert, varied ~20%
#: (Earth-like), lush ~6%.
WETNESS_OVERRIDES: Dict[str, Dict[str, float]] = {
    "arid": {"global_mean_precip_mm": 720.0, "subsidence_suppression": 0.95,
             "land_recycle": 0.55, "eddy_mixing": 0.35},
    "lush": {"global_mean_precip_mm": 1500.0, "subsidence_suppression": 0.50,
             "land_recycle": 0.85, "eddy_mixing": 0.70},
}

_DESERT_WORDS = re.compile(r"\b(deserts?|arid|dry ?lands?|drylands?|droughts?|dunes?|wastelands?)\b")
_LUSH_WORDS = re.compile(r"\b(jungles?|rain ?forests?|monsoons?|lush|swamps?|marsh(?:es|land)?)\b")


def _rule_text(rules: Any) -> str:
    return " ".join(
        str(rule.get("rule", "") if isinstance(rule, dict) else rule).lower()
        for rule in (rules or []))


def effective_wetness(brief: Dict[str, Any]) -> str:
    """The Rainfall setting after the author's own rules have had their say.

    The Rainfall control decides. When it is left on ``varied``, an Avoid
    rule that names deserts asks for a lush world, and a Must-have or
    Prefer rule that names them asks for an arid one; the reverse holds for
    jungles and rainforests. Before this, "Avoid: deserts" was recorded and
    shown for review but never reached the engine.
    """
    wetness = str((brief.get("climate") or {}).get("wetness") or "varied")
    if wetness != "varied":
        return wetness
    avoid = _rule_text(brief.get("avoid"))
    wanted = _rule_text(brief.get("must_have")) + " " + _rule_text(brief.get("prefer"))
    wants_dry = bool(_DESERT_WORDS.search(wanted) or _LUSH_WORDS.search(avoid))
    wants_wet = bool(_DESERT_WORDS.search(avoid) or _LUSH_WORDS.search(wanted))
    if wants_wet and not wants_dry:
        return "lush"
    if wants_dry and not wants_wet:
        return "arid"
    return wetness


def brief_overrides(raw: Optional[Dict[str, Any]]) -> Tuple[str, Dict[str, Any]]:
    """Compile creative choices into conservative, existing engine controls."""
    brief = normalize_brief(raw)
    archetype = brief["topology"]["archetype"]
    overrides: Dict[str, Any] = {}
    land = brief["topology"].get("land_fraction", [0.26, 0.36])
    if isinstance(land, (list, tuple)) and len(land) == 2:
        try:
            overrides["target_land_fraction"] = (float(land[0]) + float(land[1])) / 2.0
        except (TypeError, ValueError):
            pass

    geology = brief.get("geology", {})
    age = geology.get("age", "mature")
    if age == "young":
        overrides.update(relief_scale=1.28, erosion_strength=0.72, erosion_passes=1,
                         volcanism=1.35)
    elif age == "old":
        overrides.update(relief_scale=0.74, erosion_strength=1.35, erosion_passes=3,
                         volcanism=0.65)
    mountains = geology.get("mountains")
    if mountains == "subtle":
        overrides["relief_scale"] = min(overrides.get("relief_scale", 1.0), 0.78)
    elif mountains == "towering":
        overrides["relief_scale"] = max(overrides.get("relief_scale", 1.0), 1.45)
    coasts = geology.get("coasts")
    if coasts in ("broken", "fjorded", "drowned"):
        overrides.update(land_break_m=390.0, land_break_scale=155.0,
                         n_interior_basins=5)
    elif coasts == "smooth":
        overrides.update(land_break_m=120.0, craton_warp=0.08)

    climate = brief.get("climate", {})
    temperature = climate.get("temperature")
    if temperature == "cold":
        overrides.update(equator_sst_c=23.0, polar_sst_c=-18.0)
    elif temperature == "warm":
        overrides.update(equator_sst_c=32.0, polar_sst_c=-3.0)
    wetness = effective_wetness(brief)
    if wetness == "arid":
        overrides.update(WETNESS_OVERRIDES["arid"])
    elif wetness == "lush":
        overrides.update(WETNESS_OVERRIDES["lush"])
    seasonality = climate.get("seasonality")
    if seasonality == "gentle":
        overrides["axial_tilt_deg"] = 14.0
    elif seasonality == "extreme":
        overrides["axial_tilt_deg"] = 38.0

    hydrology = brief.get("hydrology", {})
    rivers = hydrology.get("great_rivers")
    if rivers == "few":
        overrides["river_threshold_km2"] = 15000.0
    elif rivers == "many":
        overrides["river_threshold_km2"] = 5500.0

    civilisation = brief.get("civilisation", {})
    density = civilisation.get("density")
    if density == "sparse":
        overrides.update(n_cradles=4, n_secondary=7, n_minor_realms=4)
    elif density == "dense":
        overrides.update(n_cradles=10, n_secondary=28, n_minor_realms=18)
    maritime = civilisation.get("maritime")
    if maritime == "dominant":
        overrides.update(build_sea_lanes=True, port_share=0.78,
                         sea_lane_max_km=4200.0)
    elif maritime == "inland":
        overrides.update(port_share=0.22, sea_lane_max_km=2200.0)

    magic = brief.get("magic", {})
    prevalence = magic.get("prevalence", "rare")
    if prevalence == "absent":
        overrides["fantasy_enabled"] = False
    elif prevalence in ("whispered", "rare"):
        overrides.update(fantasy_enabled=True, n_themes=2 if prevalence == "whispered" else 3)
    elif prevalence == "regional":
        overrides.update(fantasy_enabled=True, n_themes=5)
    elif prevalence in ("common", "world_defining"):
        overrides.update(fantasy_enabled=True, n_themes=7)
    overrides["magic_source"] = str(magic.get("source") or "geological")
    overrides["magic_cost"] = str(magic.get("cost") or "high")

    naming = brief.get("naming", {})
    overrides["name_max_syllables"] = int(naming.get("max_syllables") or 4)
    overrides["name_apostrophe_policy"] = str(
        naming.get("apostrophes") or "rare")
    count = naming.get("family_count") or [2, 4]
    overrides["name_family_min"] = int(count[0])
    overrides["name_family_max"] = int(count[1])
    overrides["name_family_relation"] = str(
        naming.get("family_relation") or "related_cluster")
    overrides["name_allowed_families"] = tuple(
        naming.get("allowed_families") or ())
    overrides["name_forbidden_families"] = tuple(
        naming.get("forbidden_families") or ())
    return archetype, overrides


def compile_brief(raw: Optional[Dict[str, Any]], *, seed: int,
                  width: Optional[int] = None, height: Optional[int] = None,
                  expert_overrides: Optional[Dict[str, Any]] = None
                  ) -> Tuple[PlanetConfig, Dict[str, Any], List[Dict[str, str]]]:
    brief = normalize_brief(raw)
    archetype, overrides = brief_overrides(brief)
    cfg = get_preset_config(archetype)
    overrides.update(expert_overrides or {})
    cfg = apply_dict_overrides(cfg, overrides)
    dimensions = {"seed": seed}
    if width is not None:
        dimensions["width"] = int(width)
    if height is not None:
        dimensions["height"] = int(height)
    cfg = apply_dict_overrides(cfg, dimensions)
    return cfg, brief, validate_brief(brief)


def list_starter_briefs() -> List[Dict[str, Any]]:
    return [{"id": key, "name": ARCHETYPE_NAMES.get(key, value["name"]),
             "description": value["description"], "brief": starter_brief(key),
             "example_thesis": EXAMPLE_THESES.get(key, EXAMPLE_THESES["balanced"])}
            for key, value in PRESETS.items()]

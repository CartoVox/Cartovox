"""What a map cannot say, asked before the world is built on it.

A landmass silhouette carries a coastline and nothing else. A painted biome
map adds where the forests and deserts are, but not how high its mountains
stand or how the rest of the climate should lean. Until now those gaps were
filled silently by preset values; an author who imported a bare coastline
got whatever relief the tectonic seed happened to make inside it, and only
found out after the simulation.

This module turns the gaps into questions. Each question names what the map
could not say, offers a few worded answers, and maps every answer onto
ordinary generation settings -- the same fields the Advanced settings sheet
already exposes, so an answer is visible there, carried by recipes, and
editable by hand. The first option of every question keeps the sheet as it
is: an unanswered interview changes nothing, which is what keeps every
existing world reproducible.

The questions asked depend on the map: a numeric elevation grid is not asked
how high its peaks are, and a map with painted mountains is not asked where
they should rise.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

SCHEMA_VERSION = 1

#: Kinds whose surface is a flat silhouette: relief inside the coastline is
#: borrowed from the tectonic seed and can be steered.
CATEGORICAL_KINDS = ("land-water", "transparent-mask", "contour-map",
                     "colour-map")
#: Kinds already carrying heights in metres; peak height is not a question.
METRIC_KINDS = ("elevation-metres",)
#: Classes whose reading leans the climate one way or another.
CLIMATE_CLASSES = ("forest", "desert", "wetland", "tundra", "ice",
                   "grassland")

MAX_ANSWERS = 16
MAX_TOKEN = 40


def _option(option_id: str, label: str, detail: str,
            **settings: Any) -> Dict[str, Any]:
    return {"id": option_id, "label": label, "detail": detail,
            "settings": dict(settings)}


def _keep(detail: str) -> Dict[str, Any]:
    """The first option of every question: the sheet stays as it is."""
    return _option("keep", "Leave it to CartoVox", detail)


def _question(question_id: str, title: str, why: str,
              options: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    options = list(options)
    assert options and options[0]["id"] == "keep" and not options[0]["settings"]
    return {"id": question_id, "title": title, "why": why,
            "default": "keep", "options": options}


def _context(kind: str, reading: Optional[Mapping[str, Any]], *,
             drawn: bool, painted_classes: Iterable[str]) -> Dict[str, Any]:
    kind = str(kind or "")
    classes: List[str] = []
    if isinstance(reading, Mapping) and reading.get("readable"):
        raw = reading.get("classes") or {}
        if isinstance(raw, Mapping):
            classes = [str(cid) for cid, share in raw.items()
                       if isinstance(share, (int, float)) and share > 0]
        elif isinstance(raw, (list, tuple)):
            classes = [str(cid) for cid in raw]
        land_classes = reading.get("land_classes")
        if isinstance(land_classes, (list, tuple)) and not classes:
            classes = [str(cid) for cid in land_classes]
    painted = [str(cid) for cid in painted_classes if isinstance(cid, str)]
    everything = set(classes) | set(painted)
    return {
        "kind": kind,
        "drawn": bool(drawn),
        "read_classes": sorted(set(classes)),
        "painted_classes": sorted(set(painted)),
        "painted_mountains": "mountains" in everything,
        "climate_classes": sorted(everything & set(CLIMATE_CLASSES)),
    }


def _relief_placement(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] not in CATEGORICAL_KINDS or ctx["painted_mountains"]:
        return None
    return _question(
        "relief_placement",
        "Where should the mountains rise?",
        "Your map draws a coastline but no heights. CartoVox borrows the relief "
        "a tectonic seed would have raised inside that coastline; this "
        "decides where that relief gathers.",
        [
            _keep("The borrowed relief stays wherever the seed put it."),
            _option("coastal", "Along the coasts",
                    "A belt of ranges stands behind the shore, like the "
                    "Andes, and the interior stays lower.",
                    terrain_relief_placement="coastal"),
            _option("interior", "Deep inland",
                    "The highest ground sits far from any coast, like the "
                    "Himalaya, and the coasts stay low.",
                    terrain_relief_placement="interior"),
            _option("lowland", "Low and rolling",
                    "No great ranges: hills at most, wide plains, and "
                    "rivers that wander.",
                    terrain_relief_placement="lowland"),
        ])


def _peak_height(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] in METRIC_KINDS:
        return None
    ranges = ctx["painted_mountains"]
    why = ("A picture has no scale of height. This sets how high the "
           "highest ground of your world reaches"
           + (", and how far the ranges you painted rise above the land "
              "around them." if ranges else "."))

    def option(option_id, label, detail, land_max, range_height):
        settings = {"terrain_land_max_m": land_max}
        if ranges:
            settings["terrain_range_height_m"] = range_height
        return _option(option_id, label, detail, **settings)

    return _question(
        "peak_height",
        "How high do the tallest peaks reach?",
        why,
        [
            _keep("The preset's ceiling, about 6,500 m: Earth-like."),
            option("gentle", "Gentle, under 3,000 m",
                   "Old, worn uplands; passes are easy and snow is rare.",
                   2500.0, 900.0),
            option("earthlike", "Earth-like, about 6,500 m",
                   "Real mountain belts with snow lines and rain shadows.",
                   6500.0, 2000.0),
            option("towering", "Towering, near 10,000 m",
                   "Ranges that wall off whole regions and hold ice year "
                   "round.",
                   9500.0, 3200.0),
        ])


def _relief_character(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] in METRIC_KINDS:
        return None
    return _question(
        "relief_character",
        "Is the land young and rugged, or old and worn?",
        "The same heights can be spread evenly or piled into a few sharp "
        "peaks. This shapes how the relief is distributed between lowland "
        "and summit.",
        [
            _keep("Heights spread evenly, as the preset has it."),
            _option("rugged", "Young and rugged",
                    "Most land stays low while a few peaks rise sharply: "
                    "deep valleys, steep fronts.",
                    terrain_height_gamma=1.6),
            _option("worn", "Old and worn",
                    "Broad uplands and rounded hills; the high ground is "
                    "wide rather than sharp.",
                    terrain_height_gamma=0.7),
        ])


def _sea_depth(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] in METRIC_KINDS:
        return None
    return _question(
        "sea_depth",
        "How deep are the seas?",
        "A map shows where the water is, not how deep. Depth decides "
        "shelves, tides at the coast and how far the open ocean moderates "
        "the climate.",
        [
            _keep("Earth-like deeps, about 8,000 m at the most."),
            _option("shallow", "Shallow shelf seas",
                    "Wide shelves and warm, tidal coasts; deeps of a few "
                    "thousand metres.",
                    terrain_ocean_depth_m=3000.0),
            _option("abyssal", "Abyssal oceans",
                    "Steep drops off the coast into trenches over 10,000 m "
                    "deep.",
                    terrain_ocean_depth_m=11000.0),
        ])


def _wetness(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    steered = bool(ctx["climate_classes"])
    return _question(
        "wetness",
        "How wet is this world as a whole?",
        "The planet's water budget: how much rain falls in a year, "
        "everywhere, before winds and mountains decide where."
        + (" The forests and deserts on your map still steer the local "
           "climate on top of this." if steered else ""),
        [
            _keep("An Earth-like budget, about 1,100 mm a year."),
            _option("dry", "Dry",
                    "Steppe and desert spread; forests keep to the coasts "
                    "and mountains.",
                    global_mean_precip_mm=750.0),
            _option("wet", "Wet",
                    "Rainforest and marsh spread; deserts shrink to the "
                    "driest rain shadows.",
                    global_mean_precip_mm=1500.0),
        ])


def _warmth(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    return _question(
        "warmth",
        "How warm is the age you are building?",
        "A picture cannot say whether its poles are frozen. This shifts "
        "the whole planet's temperature before the climate is solved.",
        [
            _keep("Temperate, as the preset has it."),
            _option("ice_age", "An ice age",
                    "About 5 °C colder: ice caps reach far, tree lines drop.",
                    atmospheric_greenhouse_c=-5.0),
            _option("hothouse", "A hothouse",
                    "About 5 °C warmer: little ice, wider tropics.",
                    atmospheric_greenhouse_c=5.0),
        ])


def _class_steer(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if not ctx["climate_classes"]:
        return None
    source = ("the cover you painted" if ctx["drawn"]
              else "the colours read from your map")
    return _question(
        "class_steer",
        "How closely should the climate follow your colours?",
        f"CartoVox solves a climate from the land and then steers it toward "
        f"{source}: wetter under forest, drier under desert, colder under "
        "ice. This is how far it goes.",
        [
            _keep("Part of the way, so painted regions and solved weather "
                  "meet in the middle."),
            _option("gently", "Gently",
                    "A suggestion: the solved climate wins where the two "
                    "disagree.",
                    terrain_class_steer=0.5),
            _option("closely", "Closely",
                    "Your colours largely decide: forest stays forest even "
                    "in a rain shadow.",
                    terrain_class_steer=1.5),
        ])


BUILDERS = (_relief_placement, _peak_height, _relief_character, _sea_depth,
            _wetness, _warmth, _class_steer)


def build_interview(kind: str, reading: Optional[Mapping[str, Any]] = None,
                    *, drawn: bool = False,
                    painted_classes: Iterable[str] = ()) -> Dict[str, Any]:
    """The questions this map leaves open, in the order to ask them."""
    ctx = _context(kind, reading, drawn=drawn,
                   painted_classes=painted_classes)
    questions = [q for q in (build(ctx) for build in BUILDERS) if q]
    fields = sorted({field for question in questions
                     for option in question["options"]
                     for field in option["settings"]})
    return {
        "schema_version": SCHEMA_VERSION,
        "context": ctx,
        "questions": questions,
        "settings_fields": fields,
        "note": ("Every answer is an ordinary setting on the Advanced "
                 "settings sheet; unanswered questions keep the preset."),
    }


def _clean_answers(answers: Any) -> Dict[str, str]:
    if not isinstance(answers, Mapping):
        return {}
    cleaned: Dict[str, str] = {}
    for key, value in answers.items():
        if len(cleaned) >= MAX_ANSWERS:
            break
        if isinstance(key, str) and isinstance(value, str):
            cleaned[key[:MAX_TOKEN]] = value[:MAX_TOKEN]
    return cleaned


def resolve_answers(answers: Any, interview: Mapping[str, Any]
                    ) -> Dict[str, Any]:
    """Answers as settings, with what was ignored and why, for the record."""
    cleaned = _clean_answers(answers)
    by_id = {q["id"]: q for q in interview.get("questions") or []}
    accepted: Dict[str, str] = {}
    settings: Dict[str, Any] = {}
    lines: List[str] = []
    ignored: List[Dict[str, str]] = []
    for question_id, option_id in cleaned.items():
        question = by_id.get(question_id)
        if question is None:
            ignored.append({"question": question_id,
                            "reason": "not asked for this map"})
            continue
        option = next((o for o in question["options"]
                       if o["id"] == option_id), None)
        if option is None:
            ignored.append({"question": question_id,
                            "reason": f"unknown answer {option_id!r}"})
            continue
        accepted[question_id] = option_id
        if option["settings"]:
            settings.update(option["settings"])
            set_text = ", ".join(f"{field} = {value}"
                                 for field, value in option["settings"].items())
            lines.append(f"{question['title']} {option['label']} ({set_text}).")
        else:
            lines.append(f"{question['title']} {option['label']}.")
    unanswered = [q["id"] for q in interview.get("questions") or []
                  if q["id"] not in accepted]
    return {
        "schema_version": SCHEMA_VERSION,
        "answers": accepted,
        "settings": settings,
        "lines": lines,
        "ignored": ignored,
        "unanswered": unanswered,
        "note": ("Answers set these fields on the Create sheet when they "
                 "were chosen; world_config.json holds the values the world "
                 "was finally built with."),
    }


def summarise(resolved: Mapping[str, Any]) -> str:
    """One sentence for a dossier or a build record."""
    answered = len(resolved.get("answers") or {})
    open_count = len(resolved.get("unanswered") or [])
    if not answered:
        return ("No interview answers: every question was left to the "
                "preset.")
    settings = resolved.get("settings") or {}
    return (f"{answered} question{'s' if answered != 1 else ''} answered, "
            f"{open_count} left to the preset, setting "
            f"{len(settings)} field{'s' if len(settings) != 1 else ''}.")

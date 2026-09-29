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
#: Kinds whose heights are read from the picture's own shading, side by side
#: of the coastline (world/terrain_import.side_sources).
SHADED_KINDS = ("heightfield", "hypsometric-map")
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


def _flat(evidence: Optional[Mapping[str, Any]], side: str) -> Optional[bool]:
    row = (evidence or {}).get(side) if isinstance(evidence, Mapping) else None
    if not isinstance(row, Mapping) or "one_flat_tone" not in row:
        return None
    return bool(row["one_flat_tone"])


def _context(kind: str, reading: Optional[Mapping[str, Any]], *,
             drawn: bool, painted_classes: Iterable[str],
             evidence: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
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
        # Whether each side of a shaded picture is one flat tone: no heights
        # to read there. None when the map was not read that way.
        "land_flat": _flat(evidence, "land") if kind in SHADED_KINDS else None,
        "sea_flat": _flat(evidence, "sea") if kind in SHADED_KINDS else None,
    }


def _relief_placement(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    silhouette = ctx["kind"] in CATEGORICAL_KINDS
    coloured_in = ctx["kind"] in SHADED_KINDS and ctx.get("land_flat")
    if not (silhouette or coloured_in) or ctx["painted_mountains"]:
        return None
    return _question(
        "relief_placement",
        "Where should the mountains rise?",
        ("Your map draws a coastline but no heights. " if silhouette else
         "The land on your map is one flat colour, so it has no heights to read. ")
        + "CartoVox borrows the relief a tectonic seed would have raised inside "
        "that coastline; this decides where that relief gathers -- or leaves "
        "the land flat for you to sculpt.",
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
            _option("flat", "Nowhere: flat land I will sculpt",
                    "The land is levelled to a low plain once it is built. "
                    "Raise every hill and range yourself in the Sculptor.",
                    land_relief="flat"),
        ])


def _land_heights(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] not in SHADED_KINDS or ctx.get("land_flat") is None:
        return None
    flat = ctx["land_flat"]
    return _question(
        "land_heights",
        "Where do the land's heights come from?",
        ("Your land is one flat colour: read as it stands it would be one flat "
         "height, with no hills or ranges anywhere." if flat else
         "Your land is shaded, and CartoVox reads lighter as higher.")
        + " This decides whether the picture or the simulation shapes it.",
        [
            _keep("CartoVox raises its own relief inside your coastline, since "
                  "the land has no shading to read." if flat else
                  "Your shading becomes the land's heights."),
            _option("picture", "From my picture",
                    "Read the land's tones as heights"
                    + (", even though that leaves it flat." if flat else "."),
                    terrain_land_heights="picture"),
            _option("generated", "Raised by CartoVox",
                    "Keep only your coastline; hills and ranges come from a "
                    "tectonic seed.",
                    terrain_land_heights="generated"),
        ])


def _sea_floor(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] not in SHADED_KINDS or ctx.get("sea_flat") is None:
        return None
    flat = ctx["sea_flat"]
    return _question(
        "sea_floor",
        "Where do the sea's depths come from?",
        ("Your sea is one flat colour, so the picture says nothing about how "
         "deep it is." if flat else
         "Your sea is shaded, and CartoVox reads darker as deeper.")
        + " This decides whether the picture or the simulation shapes the sea floor.",
        [
            _keep("CartoVox shapes shelves, basins and trenches under your sea, "
                  "since it has no shading to read." if flat else
                  "Your shading becomes the sea's depths."),
            _option("picture", "From my picture",
                    "Read the sea's tones as depths"
                    + (", even though that leaves one flat sea floor." if flat else "."),
                    terrain_sea_floor="picture"),
            _option("generated", "Shaped by CartoVox",
                    "Keep your coastline and let a tectonic seed shape the "
                    "shelves, ridges and trenches.",
                    terrain_sea_floor="generated"),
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


def _settlement_fill(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """How much the world adds to the places the author already has.

    A tester drew thirty towns and got thirty more beside them. The places
    an author pins already displace the world's own, one for one -- but
    displacing is not the same as stopping, and there was no way to say
    "these are all of them" short of finding three counts on a sheet of 329.
    """
    return _question(
        "settlement_fill",
        "How much should CartoVox add to the places you already have?",
        "Every town, city and capital you drew or pinned is kept and takes "
        "the place of one CartoVox would have chosen. This decides how many "
        "it still goes on to invent around them -- and whether it invents "
        "any at all.",
        [
            _keep("A fully settled world: hundreds of places, most of them "
                  "small, so no region is empty."),
            _option("sparse", "Fewer, so mine stand out",
                    "About a quarter as many invented places. Yours are the "
                    "ones a reader finds first, with enough between them to "
                    "make a journey.",
                    n_secondary=5, n_towns=90),
            _option("mine_only", "Only the realms and places I make",
                    "CartoVox invents no settlements and no realms at all: "
                    "the places you drew and the realms you drew or named "
                    "are the world's. If you drew none, it has none -- trace "
                    "them later with the Sculptor's Realm and Settlement "
                    "tools.",
                    civilisation="authored", realm_source="authored"),
            _option("none", "No peoples at all",
                    "A physical world: no settlements, realms, roads, sea "
                    "lanes or city plans, and a much faster build. Anything "
                    "you drew as a city is left out.",
                    civilisation="none"),
        ])


BUILDERS = (_land_heights, _relief_placement, _peak_height, _relief_character,
            _sea_floor, _sea_depth, _wetness, _warmth, _class_steer, _settlement_fill)


# ---------------------------------------------------------------------------
# Measurements: the numbers an author already has
# ---------------------------------------------------------------------------
#
# The questions above offer worded buckets, because a picture has no scale and
# most authors are choosing a feel rather than stating a fact. But some
# authors have the fact: a scale bar on the map, a peak height in the
# appendix, a world that lore already says is half Earth's gravity. Buckets
# make those authors round their own world off.
#
# So a measurement is a second kind of question: a number, in the author's own
# units, landing on the same ordinary settings. Blank is the default and sets
# nothing, which keeps the guarantee the whole interview rests on. Where a
# measurement and a bucket write the same field the measurement wins, because
# the author who typed 4,200 m meant 4,200 m and not "alpine".

#: Kilometres in one mile, for a scale bar that reads in miles.
KM_PER_MILE = 1.609344
#: 2*pi, for turning a whole-world map's width into the planet's radius.
TAU = 6.283185307179586


def _unit(unit_id: str, label: str, factor: float) -> Dict[str, Any]:
    """One unit an answer can be typed in, and what multiplies it."""
    return {"id": unit_id, "label": label, "factor": factor}


def _measure(measure_id: str, title: str, why: str, *, field: str,
             low: float, high: float, step: float, units: Sequence[Dict[str, Any]],
             places: int = 0, offset: float = 0.0,
             example: str = "") -> Dict[str, Any]:
    """A question answered with a number rather than a phrase.

    ``low``/``high`` bound what may be typed, in the first unit's terms. The
    value reaching the setting is ``number * unit.factor + offset``, and
    ``resolve_answers`` checks that against the field's own documented limits
    before it accepts it -- a measurement that cannot be built is refused with
    a reason rather than silently clamped into a different world.
    """
    return {
        "id": measure_id, "kind": "number", "title": title, "why": why,
        "field": field, "units": list(units), "min": low, "max": high,
        "step": step, "places": places, "offset": offset, "example": example,
        "default": None,
    }


def _measurements(ctx: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every measurement worth offering for this map."""
    rows: List[Dict[str, Any]] = [
        _measure(
            "map_width", "How wide is your map, edge to edge?",
            "A scale bar is the one measurement most maps already carry. "
            "CartoVox reads a whole-world map as wrapping the planet, so its "
            "width is the circumference, and the circumference sets how big "
            "the world is -- which decides how far apart everything on it "
            "ends up being.",
            field="radius_km", low=500.0, high=250000.0, step=100.0,
            units=[_unit("km", "km", 1.0 / TAU),
                   _unit("mi", "miles", KM_PER_MILE / TAU)],
            example="Earth is about 40,075 km around."),
    ]
    if ctx["kind"] not in METRIC_KINDS:
        rows.append(_measure(
            "peak_height_m", "How high is your highest peak?",
            "If your world already has a number for this, type it and the "
            "bucket above steps aside.",
            field="terrain_land_max_m", low=100.0, high=30000.0, step=100.0,
            units=[_unit("m", "m", 1.0), _unit("ft", "feet", 0.3048)],
            example="Everest is 8,849 m."))
        rows.append(_measure(
            "ocean_depth_m", "How deep is your deepest ocean?",
            "Typed as a depth below sea level; CartoVox stores it as a "
            "negative elevation. This sets the floor the abyssal plains "
            "reach, which is what makes an ocean read as deep water rather "
            "than a flooded shelf.",
            field="abyssal_floor_m", low=200.0, high=15000.0, step=100.0,
            units=[_unit("m", "m", -1.0), _unit("ft", "feet", -0.3048)],
            example="Earth's abyssal plains sit near 5,600 m."))
    rows.append(_measure(
        "land_share", "How much of your world is land?",
        "The share of the whole surface, not of your map. CartoVox solves "
        "sea level to hit it, so this decides where your coastline sits "
        "rather than being read off the picture.",
        field="target_land_fraction", low=2.0, high=90.0, step=1.0,
        units=[_unit("pct", "%", 0.01)],
        example="Earth is about 29%."))
    rows.extend([
        _measure(
            "axial_tilt", "What is your world's axial tilt?",
            "Tilt is what makes seasons. At zero there are none; past about "
            "54 degrees the poles are warmer than the equator across the "
            "year.",
            field="axial_tilt_deg", low=0.0, high=90.0, step=0.5, places=1,
            units=[_unit("deg", "°", 1.0)],
            example="Earth is 23.4°."),
        _measure(
            "day_length", "How long is a day?",
            "The rotation period. A slow world has weak Coriolis force, so "
            "its winds and rain bands reorganise into a few broad belts.",
            field="day_length_hours", low=1.0, high=2000.0, step=0.5, places=1,
            units=[_unit("h", "hours", 1.0)],
            example="Earth is 24 h; CartoVox's default world is 26 h."),
        _measure(
            "year_length", "How long is a year, in your world's own days?",
            "Local days per orbit. The calendar, the seasons and every "
            "journey date are counted in these.",
            field="year_length_days", low=2.0, high=100000.0, step=1.0,
            units=[_unit("d", "days", 1.0)],
            example="Earth is 365.25; CartoVox's default is 402."),
        _measure(
            "gravity", "What is surface gravity?",
            "Gravity decides how tall a mountain can stand before it "
            "spreads under its own weight, and how quickly rivers cut.",
            field="gravity", low=0.5, high=40.0, step=0.1, places=2,
            units=[_unit("ms2", "m/s²", 1.0),
                   _unit("g", "× Earth", 9.80665)],
            example="Earth is 9.81 m/s²."),
        _measure(
            "pressure", "What is air pressure at sea level?",
            "A thin atmosphere carries little heat and little rain; a thick "
            "one evens the whole world out.",
            field="surface_pressure_bar", low=0.05, high=20.0, step=0.05,
            places=2, units=[_unit("bar", "bar", 1.0)],
            example="Earth is 1 bar."),
    ])
    return rows


def build_interview(kind: str, reading: Optional[Mapping[str, Any]] = None,
                    *, drawn: bool = False,
                    painted_classes: Iterable[str] = (),
                    evidence: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The questions this map leaves open, in the order to ask them.

    ``evidence`` is what the picture's shading says on each side of its
    coastline (world/import_workshop.height_evidence), for shaded kinds.
    """
    ctx = _context(kind, reading, drawn=drawn,
                   painted_classes=painted_classes, evidence=evidence)
    questions = [q for q in (build(ctx) for build in BUILDERS) if q]
    measurements = _measurements(ctx)
    fields = sorted({field for question in questions
                     for option in question["options"]
                     for field in option["settings"]}
                    | {row["field"] for row in measurements})
    return {
        "schema_version": SCHEMA_VERSION,
        "context": ctx,
        "questions": questions,
        "measurements": measurements,
        "settings_fields": fields,
        "note": ("Every answer is an ordinary setting on the Advanced "
                 "settings sheet; unanswered questions keep the preset."),
        "measurements_note": (
            "Numbers you already have. Leave one blank and CartoVox decides "
            "it, exactly as before; where a number and a choice above set the "
            "same thing, your number wins."),
    }


def _clean_answers(answers: Any) -> Dict[str, str]:
    if not isinstance(answers, Mapping):
        return {}
    cleaned: Dict[str, str] = {}
    for key, value in answers.items():
        # The measurements travel in the same envelope under their own key;
        # without this they read as an answer to a question nobody asked.
        if key == "measurements":
            continue
        if len(cleaned) >= MAX_ANSWERS:
            break
        if isinstance(key, str) and isinstance(value, str):
            cleaned[key[:MAX_TOKEN]] = value[:MAX_TOKEN]
    return cleaned


def _clean_measurements(raw: Any) -> Dict[str, Dict[str, Any]]:
    """`{id: {"value": number, "unit": id}}`, with anything unusable dropped."""
    if not isinstance(raw, Mapping):
        return {}
    cleaned: Dict[str, Dict[str, Any]] = {}
    for key, entry in raw.items():
        if len(cleaned) >= MAX_ANSWERS:
            break
        name = str(key)[:MAX_TOKEN]
        value: Any = entry
        unit: Any = None
        if isinstance(entry, Mapping):
            value = entry.get("value")
            unit = entry.get("unit")
        # A blank box is not an answer, and must not read as zero.
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number != number or number in (float("inf"), float("-inf")):
            continue
        cleaned[name] = {"value": number,
                         "unit": str(unit)[:MAX_TOKEN] if unit is not None else None}
    return cleaned


def _field_limits(field: str):
    """The field's own documented bounds, or None when it has none."""
    from .config import LIMITS

    bounds = LIMITS.get(field)
    return (float(bounds[0]), float(bounds[1])) if bounds else None


def _resolve_measurements(raw: Any, interview: Mapping[str, Any]):
    """Typed numbers as settings, plus what was refused and why."""
    rows = {row["id"]: row for row in interview.get("measurements") or []}
    accepted: Dict[str, Dict[str, Any]] = {}
    settings: Dict[str, Any] = {}
    lines: List[str] = []
    ignored: List[Dict[str, str]] = []
    for measure_id, entry in _clean_measurements(raw).items():
        row = rows.get(measure_id)
        if row is None:
            ignored.append({"question": measure_id,
                            "reason": "not offered for this map"})
            continue
        units = row["units"]
        unit = next((u for u in units if u["id"] == entry["unit"]), units[0])
        number = entry["value"]
        if not (row["min"] <= number <= row["max"]):
            ignored.append({
                "question": measure_id,
                "reason": (f"{number:g} is outside {row['min']:g}-"
                           f"{row['max']:g} {unit['label']}")})
            continue
        value = number * unit["factor"] + row["offset"]
        bounds = _field_limits(row["field"])
        if bounds and not (bounds[0] <= value <= bounds[1]):
            # Refused rather than clamped: a clamped measurement builds a
            # world the author did not ask for and never told them so.
            ignored.append({
                "question": measure_id,
                "reason": (f"{number:g} {unit['label']} works out as "
                           f"{row['field']} = {value:g}, outside its "
                           f"{bounds[0]:g} to {bounds[1]:g}")})
            continue
        value = round(value, 6)
        accepted[measure_id] = {"value": number, "unit": unit["id"]}
        settings[row["field"]] = value
        lines.append(f"{row['title']} {number:g} {unit['label']} "
                     f"({row['field']} = {value:g}).")
    return accepted, settings, lines, ignored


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
    # Measurements last, so a number the author typed wins the field a
    # worded bucket also sets. They meant the number.
    measured, measured_settings, measured_lines, measured_ignored = (
        _resolve_measurements(
            answers.get("measurements") if isinstance(answers, Mapping) else None,
            interview))
    settings.update(measured_settings)
    lines.extend(measured_lines)
    ignored.extend(measured_ignored)
    unanswered = [q["id"] for q in interview.get("questions") or []
                  if q["id"] not in accepted]
    unmeasured = [row["id"] for row in interview.get("measurements") or []
                  if row["id"] not in measured]
    return {
        "schema_version": SCHEMA_VERSION,
        "answers": accepted,
        "measurements": measured,
        "settings": settings,
        "lines": lines,
        "ignored": ignored,
        "unanswered": unanswered,
        "unmeasured": unmeasured,
        "note": ("Answers set these fields on the Create sheet when they "
                 "were chosen; world_config.json holds the values the world "
                 "was finally built with."),
    }


def summarise(resolved: Mapping[str, Any]) -> str:
    """One sentence for a dossier or a build record."""
    answered = len(resolved.get("answers") or {})
    open_count = len(resolved.get("unanswered") or [])
    measured = len(resolved.get("measurements") or {})
    if not answered and not measured:
        return ("No interview answers: every question was left to the "
                "preset.")
    settings = resolved.get("settings") or {}
    parts = []
    if answered:
        parts.append(f"{answered} question{'s' if answered != 1 else ''} answered")
    if measured:
        parts.append(f"{measured} measurement{'s' if measured != 1 else ''} given")
    return (f"{', '.join(parts)}, {open_count} left to the preset, setting "
            f"{len(settings)} field{'s' if len(settings) != 1 else ''}.")

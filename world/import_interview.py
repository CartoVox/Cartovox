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
        ("Your map draws no heights" if silhouette else
         "Your land is one flat colour")
        + "; CartoVox borrows relief from a tectonic seed.",
        [
            _keep("Wherever the seed put it."),
            _option("coastal", "Along the coasts",
                    "A belt of ranges behind the shore, like the Andes.",
                    terrain_relief_placement="coastal"),
            _option("interior", "Deep inland",
                    "Far from any coast, like the Himalaya.",
                    terrain_relief_placement="interior"),
            _option("lowland", "Low and rolling",
                    "Hills at most, and wide plains.",
                    terrain_relief_placement="lowland"),
            _option("flat", "Nowhere: flat land I will sculpt",
                    "Levelled to a low plain for you to sculpt.",
                    land_relief="flat"),
        ])


def _land_heights(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] not in SHADED_KINDS or ctx.get("land_flat") is None:
        return None
    flat = ctx["land_flat"]
    return _question(
        "land_heights",
        "Where do the land's heights come from?",
        ("Your land is one flat colour: there are no hills to read." if flat else
         "Your land is shaded; lighter reads as higher."),
        [
            _keep("CartoVox raises its own relief inside your coastline." if flat else
                  "Your shading becomes the heights."),
            _option("picture", "From my picture",
                    "Read the tones as heights"
                    + (", even though they are flat." if flat else "."),
                    terrain_land_heights="picture"),
            _option("guide", "My picture as a guide",
                    "Keep where it is high and low; CartoVox makes the ground.",
                    terrain_land_heights="guide"),
            _option("generated", "Raised by CartoVox",
                    "Keep only your coastline; relief comes from a tectonic seed.",
                    terrain_land_heights="generated"),
        ])


def _sea_floor(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] not in SHADED_KINDS or ctx.get("sea_flat") is None:
        return None
    flat = ctx["sea_flat"]
    return _question(
        "sea_floor",
        "Where do the sea's depths come from?",
        ("Your sea is one flat colour: there are no depths to read." if flat else
         "Your sea is shaded; darker reads as deeper."),
        [
            _keep("CartoVox shapes shelves, basins and trenches." if flat else
                  "Your shading becomes the depths."),
            _option("picture", "From my picture",
                    "Read the sea's tones as depths"
                    + (", leaving a flat floor." if flat else "."),
                    terrain_sea_floor="picture"),
            _option("guide", "My picture as a guide",
                    "Keep where it is shallow and deep; CartoVox shapes the floor.",
                    terrain_sea_floor="guide"),
            _option("generated", "Shaped by CartoVox",
                    "Keep your coastline; a tectonic seed shapes the floor.",
                    terrain_sea_floor="generated"),
        ])


def _peak_height(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] in METRIC_KINDS:
        return None
    ranges = ctx["painted_mountains"]
    why = ("A picture has no height scale"
           + ("; this also sets how high your painted ranges rise." if ranges else "."))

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
            _keep("The preset's ceiling, about 6,500 m."),
            option("gentle", "Gentle, under 3,000 m",
                   "Worn uplands; snow is rare.",
                   2500.0, 900.0),
            option("earthlike", "Earth-like, about 6,500 m",
                   "Snow lines and rain shadows.",
                   6500.0, 2000.0),
            option("towering", "Towering, near 10,000 m",
                   "Ranges that wall off regions and hold ice.",
                   9500.0, 3200.0),
        ])


def _height_range(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    # Asked of a greyscale heightmap only: a terrain tool's export, whose
    # greys may be heights as stored, a narrow band, or two known heights.
    if ctx["kind"] != "heightfield" or ctx["drawn"]:
        return None
    return _question(
        "height_range",
        "How do its greys become heights?",
        "A heightmap file says which tone is higher, not how high.",
        [
            _keep("Fitted to a real planet's heights: few peaks, broad lowlands."),
            _option("raw", "Raw, as stored",
                    "White is the highest summit and black the deepest trench.",
                    terrain_height_range="raw"),
            _option("full", "Full range",
                    "The brightest land becomes the summit, for a file in a narrow band of greys.",
                    terrain_height_range="full"),
            _option("metres", "Metres you set",
                    "Black and white stand at the heights you type below.",
                    terrain_height_range="metres"),
        ])


def _relief_character(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] in METRIC_KINDS:
        return None
    return _question(
        "relief_character",
        "Is the land young and rugged, or old and worn?",
        "How heights spread between lowland and summit.",
        [
            _keep("Heights spread evenly."),
            _option("rugged", "Young and rugged",
                    "Mostly low, with a few sharp peaks.",
                    terrain_height_gamma=1.6),
            _option("worn", "Old and worn",
                    "Broad uplands and rounded hills.",
                    terrain_height_gamma=0.7),
        ])


def _sea_depth(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if ctx["kind"] in METRIC_KINDS:
        return None
    return _question(
        "sea_depth",
        "How deep are the seas?",
        "A map shows where the water is, not how deep.",
        [
            _keep("Earth-like, about 8,000 m at the most."),
            _option("shallow", "Shallow shelf seas",
                    "Wide shelves; deeps of a few thousand metres.",
                    terrain_ocean_depth_m=3000.0),
            _option("abyssal", "Abyssal oceans",
                    "Trenches over 10,000 m deep.",
                    terrain_ocean_depth_m=11000.0),
        ])


def _wetness(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    steered = bool(ctx["climate_classes"])
    return _question(
        "wetness",
        "How wet is this world as a whole?",
        ("Yearly rain for the whole planet; your painted cover still steers it locally."
         if steered else
         "Yearly rain for the whole planet, before winds and mountains place it."),
        [
            _keep("Earth-like, about 1,100 mm a year."),
            _option("dry", "Dry",
                    "Steppe and desert spread.",
                    global_mean_precip_mm=750.0),
            _option("wet", "Wet",
                    "Rainforest and marsh spread.",
                    global_mean_precip_mm=1500.0),
        ])


def _warmth(ctx: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    return _question(
        "warmth",
        "How warm is the age you are building?",
        "Shifts the whole planet's temperature before the climate is solved.",
        [
            _keep("Temperate, as the preset has it."),
            _option("ice_age", "An ice age",
                    "About 5 °C colder.",
                    atmospheric_greenhouse_c=-5.0),
            _option("hothouse", "A hothouse",
                    "About 5 °C warmer.",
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
        f"How far the solved climate bends toward {source}.",
        [
            _keep("Part of the way; the two meet in the middle."),
            _option("gently", "Gently",
                    "The solved climate wins where they disagree.",
                    terrain_class_steer=0.5),
            _option("closely", "Closely",
                    "Your colours largely decide.",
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
        "Places you drew or pinned are kept; this sets how many more are invented.",
        [
            _keep("A fully settled world: hundreds of places."),
            _option("sparse", "Fewer, so mine stand out",
                    "About a quarter as many invented places.",
                    n_secondary=5, n_towns=90),
            _option("mine_only", "Only the realms and places I make",
                    "Nothing invented; with none drawn, there are none.",
                    civilisation="authored", realm_source="authored"),
            _option("none", "No peoples at all",
                    "No settlements, realms or roads; a much faster build.",
                    civilisation="none"),
        ])


BUILDERS = (_land_heights, _relief_placement, _height_range, _peak_height, _relief_character,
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
            "A whole-world map's width is the circumference; it sets the world's size.",
            field="radius_km", low=500.0, high=250000.0, step=100.0,
            units=[_unit("km", "km", 1.0 / TAU),
                   _unit("mi", "miles", KM_PER_MILE / TAU)],
            example="Earth is about 40,075 km around."),
    ]
    if ctx["kind"] not in METRIC_KINDS:
        rows.append(_measure(
            "peak_height_m", "How high is your highest peak?",
            "A number here overrides the choice above.",
            field="terrain_land_max_m", low=100.0, high=30000.0, step=100.0,
            units=[_unit("m", "m", 1.0), _unit("ft", "feet", 0.3048)],
            example="Everest is 8,849 m."))
        rows.append(_measure(
            "ocean_depth_m", "How deep is your deepest ocean?",
            "Depth below sea level of the abyssal plains.",
            field="abyssal_floor_m", low=200.0, high=15000.0, step=100.0,
            units=[_unit("m", "m", -1.0), _unit("ft", "feet", -0.3048)],
            example="Earth's abyssal plains sit near 5,600 m."))
    if ctx["kind"] == "heightfield" and not ctx["drawn"]:
        # Typing either reads the heightmap in metres (resolve_answers).
        rows.append(_measure(
            "heightmap_black_m", "What height is black in your heightmap?",
            "Below zero for a sea floor, above zero if black is dry land.",
            field="terrain_height_low_m", low=-30000.0, high=30000.0, step=10.0,
            units=[_unit("m", "m", 1.0), _unit("ft", "feet", 0.3048)],
            example="A Gaea export mapped from -500 m starts at -500."))
        rows.append(_measure(
            "heightmap_white_m", "What height is white?",
            "The height the brightest grey the file can hold stands at.",
            field="terrain_height_high_m", low=-30000.0, high=30000.0, step=10.0,
            units=[_unit("m", "m", 1.0), _unit("ft", "feet", 0.3048)],
            example="Everest is 8,849 m."))
    rows.append(_measure(
        "land_share", "How much of your world is land?",
        "Of the whole surface, not your map; sea level is solved for it.",
        field="target_land_fraction", low=2.0, high=90.0, step=1.0,
        units=[_unit("pct", "%", 0.01)],
        example="Earth is about 29%."))
    rows.extend([
        _measure(
            "axial_tilt", "What is your world's axial tilt?",
            "No seasons at 0°; past about 54° the poles are warmest; past "
            "90° the planet is turned over and spins backwards.",
            field="axial_tilt_deg", low=0.0, high=180.0, step=0.5, places=1,
            units=[_unit("deg", "°", 1.0)],
            example="Earth is 23.4°; Uranus, turned over, is 98°."),
        _measure(
            "day_length", "How long is a day?",
            "A slow world gets a few broad wind and rain belts.",
            field="day_length_hours", low=1.0, high=2000.0, step=0.5, places=1,
            units=[_unit("h", "hours", 1.0)],
            example="Earth is 24 h; CartoVox's default world is 26 h."),
        _measure(
            "year_length", "How long is a year, in your world's own days?",
            "In local days; calendars and journey dates count in them.",
            field="year_length_days", low=2.0, high=100000.0, step=1.0,
            units=[_unit("d", "days", 1.0)],
            example="Earth is 365.25; CartoVox's default is 402."),
        _measure(
            "gravity", "What is surface gravity?",
            "Only the tide model reads it for now.",
            field="gravity", low=0.5, high=40.0, step=0.1, places=2,
            units=[_unit("ms2", "m/s²", 1.0),
                   _unit("g", "× Earth", 9.80665)],
            example="Earth is 9.81 m/s²."),
        _measure(
            "pressure", "What is air pressure at sea level?",
            "A thick atmosphere evens out heat; a thin one carries little rain.",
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
        "note": "Each answer is an ordinary Advanced setting.",
        "measurements_note": (
            "Leave one blank to let CartoVox decide; a number beats a choice above."),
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
    if ({"terrain_height_low_m", "terrain_height_high_m"} & set(measured_settings)
            and settings.get("terrain_height_range") in (None, "auto")):
        # Heights typed for black or white mean the file is read in metres.
        settings["terrain_height_range"] = "metres"
        lines.append("Heightmap read in the metres given (terrain_height_range = metres).")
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

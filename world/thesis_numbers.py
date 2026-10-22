"""Exact numbers in the description, offered for review before application.

The description reads the numbers an author writes about the world itself:
its size, day and year, star and moon, land, climate and peoples. Each is
read through a qualified name ("planet radius", never a bare "radius"), so a
story sentence ("an island of radius 1200 km", "the year of 300 days of
rain") never sets a planet setting.

Every number written after a name the reader knows is acted on or reported:
out of range (in the author's own unit), not a whole number, unclear
("1.000"), missing its unit, uncertain, a range, a measured check that
belongs in Must have, or a setting only Advanced holds. Nothing is passed
over in silence.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

from .brief_units import UNITS, NUMBER, ambiguous, convert, labels, pattern as unit_pattern, said, value

# field, qualified names, expected unit, readable example. Counts take no
# unit. These are the numbers an author writes; every other setting stays in
# Advanced, where its own control says what it does.
SPECS = (
    ("radius_km", ("planet radius", "world radius"), "km", "planet radius 7000 km"),
    ("gravity", ("surface gravity",), "m/s²", "surface gravity 12 m/s²"),
    ("day_length_hours", ("day length", "length of day", "length of the day", "rotation period"),
     "hours", "day length 30 hours"),
    ("year_length_days", ("year length", "length of year", "length of the year"), "days",
     "year length 600 days"),
    ("surface_pressure_bar", ("air pressure", "surface pressure", "atmospheric pressure"), "bar",
     "air pressure 1.5 bar"),
    ("orbital_distance_au", ("orbital distance", "orbit distance"), "AU", "orbital distance 1.2 AU"),
    ("orbital_eccentricity", ("orbital eccentricity",), "", "orbital eccentricity 0.2"),
    ("star_luminosity_solar", ("star luminosity", "stellar luminosity"), "solar luminosities",
     "star luminosity 0.5 solar luminosities"),
    ("moon_mass_lunar", ("moon mass", "lunar mass"), "lunar masses", "moon mass 2 lunar masses"),
    ("moon_distance_km", ("moon distance", "lunar distance"), "km", "moon distance 400000 km"),
    ("atmospheric_greenhouse_c", ("greenhouse warming",), "°C", "greenhouse warming 5 °C"),
    ("equator_sst_c", ("equatorial sea temperature", "equator sea temperature"), "°C",
     "equatorial sea temperature 28 °C"),
    ("polar_sst_c", ("polar sea temperature", "polar ocean temperature"), "°C",
     "polar sea temperature -12 °C"),
    ("global_mean_precip_mm", ("global annual rainfall", "global rainfall"), "mm/year",
     "global annual rainfall 1300 mm/year"),
    ("target_ice_fraction", ("ice coverage", "ice cover"), "%", "ice coverage 20%"),
    ("target_land_fraction", ("land coverage", "land cover"), "%", "land coverage 40%"),
    ("ocean_salinity_ppt", ("ocean salinity", "sea salinity"), "ppt", "ocean salinity 40 ppt"),
    ("n_plates", ("plate count", "number of plates", "tectonic plate count",
                  "number of tectonic plates", "tectonic plates"), "", "plate count 24"),
    ("n_hotspots", ("hotspot count", "number of hotspots", "volcanic hotspots"), "",
     "hotspot count 12"),
    ("max_orogeny_m", ("mountain height", "mountain belt height"), "m", "mountain height 7000 m"),
    ("n_towns", ("town count", "number of towns"), "", "town count 300"),
    ("town_min_separation_km", ("town spacing", "minimum town spacing"), "km", "town spacing 150 km"),
    ("n_cradles", ("civilisation cradles", "civilization cradles", "founding hearths"), "",
     "civilisation cradles 8"),
    ("n_minor_realms", ("minor realm count", "number of minor realms"), "", "minor realm count 12"),
    ("wilderness_share", ("unclaimed land share", "wilderness share"), "%", "unclaimed land share 35%"),
)
#: Names too plain to say whose number it is. They are reported with the
#: qualified name to write, and never read: "an island of radius 1200 km" is
#: an island's radius, not the planet's.
BARE = {
    "radius_km": ("radius",),
    "gravity": ("gravity",),
    "day_length_hours": ("day lasts", "day of"),
    "year_length_days": ("year lasts", "year of"),
    "orbital_eccentricity": ("eccentricity",),
    "ocean_salinity_ppt": ("salinity",),
    "n_plates": ("plates",),
    "n_hotspots": ("hotspots",),
}
#: Settings whose bounds the configuration does not declare.
_EXPLICIT_BOUNDS = {"equator_sst_c": (-100, 100), "polar_sst_c": (-100, 100)}
#: Warming is a difference: 9 °F of warming is 5 °C, with no origin offset.
_DIFFERENCES = {"atmospheric_greenhouse_c"}
_CONNECT = r"(?:\s+(?:of|is|at|equals|to))*\s*[:=]?\s*"
#: Anything an author might mean as a number, so a malformed one is still
#: reported: "3e2", "1,5", "1.000.000".
_WRITTEN = r"(?P<raw>[+-]?\.?\d[\d.,]*+(?:[ \u00a0\u202f]\d{3}(?!\d))*(?:e[+-]?\d+)?)"
#: Any unit after a number, so a report quotes the whole request.
_ANY_UNIT = r"(?:\s*(?P<unit>" + "|".join(unit_pattern(unit) for unit in UNITS) + r")(?![\w/^]))?"
_UNCERTAIN = re.compile(r"\b(?:no|not|without|avoid|maybe|perhaps|at least|at most)\s*$", re.I)
_RANGE = re.compile(r"\s*(?:to|through|or|[-–—]|±|\+/-|and)\s*[+-]?\d", re.I)


def bounds(field):
    from .config import LIMITS
    low, high = LIMITS.get(field, _EXPLICIT_BOUNDS.get(field, (0, 30000)))
    # -1 is "let the ice emerge", a choice Advanced offers and prose does not.
    return (0.0 if field == "target_ice_fraction" else low), high


def _label(names):
    return names[0][:1].upper() + names[0][1:]


def _shown(number):
    return f"{number:,.0f}" if abs(number) >= 1000 else f"{number:.4g}"


def _limits(field, unit, written):
    """A setting's bounds, said in the unit the author wrote."""
    low, high = bounds(field)
    if unit == "%":
        return f"{_shown(low * 100)}% to {_shown(high * 100)}%"
    if not unit:
        return f"{_shown(low)} to {_shown(high)}"
    difference = field in _DIFFERENCES
    (low, name), (high, _name) = (said(bound, written, unit, difference=difference) for bound in (low, high))
    return f"{_shown(low)} to {_shown(high)} {name}"


def _evidence(match):
    """The words read, from the name to the number or its unit."""
    end = match.end("unit") if match["unit"] else match.end("raw")
    return match.string[match.start():end].rstrip(".,")


def _unit_hint(unit, example):
    wanted = "a percentage" if unit == "%" else "one of these units: " + ", ".join(labels(unit))
    return f"{wanted}, as in “{example}”"


@lru_cache(maxsize=1)
def _patterns():
    rows = []
    for field, names, unit, example in SPECS:
        suffix = r"\s*(?P<unit>" + unit_pattern(unit) + r")(?![\w/^])(?!\s*(?:/|per\b|\^))"
        for qualified, words in ((True, names), (False, BARE.get(field, ()))):
            if not words:
                continue
            name = "(?:" + "|".join(re.escape(word) for word in words) + ")"
            # A bare name is reported only with its unit: "a day of 3 kings"
            # is a story, "a day of 30 hours" is a length of day.
            tail = suffix if unit and not qualified else f"(?:{suffix})?"
            rows.append((re.compile(r"\b" + name + _CONNECT + _WRITTEN + tail + r"(?!\w)", re.I),
                         field, names, unit, example, qualified))
    return rows


@lru_cache(maxsize=1)
def _measured_names():
    """Limits measurements, which the search checks and nothing sets."""
    from .brief_limits import metric_ranges
    from .metric_requests import ALIASES
    plain = {metric["id"]: metric["label"] for metric in metric_ranges()}
    names = {alias: plain[metric] for metric, aliases in ALIASES.items() if metric in plain
             for alias in aliases if " " in alias}
    alternatives = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return re.compile(rf"\b(?P<name>{alternatives})" + _CONNECT + _WRITTEN + _ANY_UNIT, re.I), names


@lru_cache(maxsize=1)
def _advanced_names():
    """Advanced settings by the names their controls show, past the ones above."""
    from .config import CONFIG, config_schema
    from .setting_help import option_label, unit_for
    kept = {field for field, *_rest in SPECS} | {"axial_tilt_deg"}
    names = {}
    for group in config_schema(CONFIG):
        for item in group["fields"]:
            field = item["name"]
            current = getattr(CONFIG, field, None)
            if field in kept or isinstance(current, bool) or not isinstance(current, (int, float)):
                continue
            label = option_label(field, unit_for(field, current))
            # One-word labels ("Width", "Volcanism") are ordinary prose.
            if " " in label:
                names.setdefault(label.casefold(), (label, group["name"][:1] + group["name"][1:].lower()))
    alternatives = "|".join(r"\s+".join(map(re.escape, name.split()))
                            for name in sorted(names, key=len, reverse=True))
    return re.compile(rf"\b(?P<name>{alternatives})" + _CONNECT + _WRITTEN + _ANY_UNIT, re.I), names


def _read(match, field, names, unit, example):
    """The value a qualified instruction asks for, or why it cannot be read."""
    from .config import CONFIG
    raw = match["raw"].rstrip(".,")
    evidence = _evidence(match)
    label = _label(names)
    if not re.fullmatch(NUMBER, raw):
        return None, (f"“{evidence}” was not read: write the number in digits, with a dot for "
                      "decimals and commas or spaces between thousands (for example 1,000 or 2.5).")
    if ambiguous(raw):
        whole = value(raw.replace(".", ""))
        return None, (f"“{evidence}” was not read: {raw} could mean {value(raw):g} or {_shown(whole)}. "
                      f"Write {value(raw):g} or {_shown(whole)}.")
    if unit and not match["unit"]:
        return None, f"“{evidence}” was not read: {label} needs {_unit_hint(unit, example)}."
    written = match["unit"] or ""
    number = convert(value(raw), written, unit, difference=field in _DIFFERENCES)
    # 35% is 0.35, not 0.35000000000000003: the review shows what was written.
    number = float(f"{number:.12g}")
    low, high = bounds(field)
    if not math.isfinite(number) or not low <= number <= high:
        return None, (f"“{evidence}” was not read: {label} runs from "
                      f"{_limits(field, unit, written)}.")
    if isinstance(getattr(CONFIG, field), int):
        if not float(number).is_integer():
            return None, f"“{evidence}” was not read: {label} takes a whole number."
        number = int(number)
    return number, ""


def matches(text):
    """Explicit numbers as (match, table-row) hits, reports, and claimed spans.

    A claimed span is the reader's even when nothing is proposed from it, so
    no vaguer cue reads the same words: "maybe gravity 2 g" asks for no
    heavy-gravity planet either.
    """
    hits, notes, claims, owned = [], [], [], []
    found = [(match, *row) for pattern, *row in _patterns() for match in pattern.finditer(text)]

    def free(match):
        return not any(start < match.end() and match.start() < end for start, end in owned)
    # The longest name at a place owns it: "tectonic plates 24" is one
    # request, not a second one for "plates".
    found.sort(key=lambda row: (row[0].start(), -row[0].end()))
    for match, field, names, unit, example, qualified in found:
        if not free(match):
            continue
        owned.append(match.span())
        claims.append((match, field))
        evidence = _evidence(match)
        if not qualified:
            written = evidence[match.start("raw") - match.start():]
            notes.append((match.start(), f"“{evidence}” was not read: it does not say whose it is. "
                                         f"Write “{names[0]} {written}” to set the planet's."))
            continue
        before = text[max(0, match.start() - 35):match.start()]
        if _UNCERTAIN.search(before):
            notes.append((match.start(), f"“{evidence}” was not read: the words before it make it "
                                         "uncertain or negate it."))
            continue
        if _RANGE.match(text[match.end():]):
            notes.append((match.start(), f"“{evidence}” begins a range or choice. Use one exact "
                                         "setting here, or a measured range in Limits."))
            continue
        number, why = _read(match, field, names, unit, example)
        if why:
            notes.append((match.start(), why))
            continue
        shown = f"{number * 100:g}%" if unit == "%" else f"{number:g}" + (f" {unit}" if unit else "")
        hits.append((match, (match.re.pattern, {field: number}, f"{_label(names)}: {shown}")))
    measured, plain = _measured_names()
    for match in measured.finditer(text):
        if free(match):
            owned.append(match.span())
            claims.append((match, ""))
            notes.append((match.start(), f"“{_evidence(match)}” was not read: "
                                         f"{plain[match['name'].casefold()]} is measured on each candidate, "
                                         "not set. Add it to Must have or Prefer and the search checks it."))
    advanced, settings = _advanced_names()
    for match in advanced.finditer(text):
        if free(match):
            owned.append(match.span())
            claims.append((match, ""))
            label, group = settings[" ".join(match["name"].casefold().split())]
            notes.append((match.start(), f"“{_evidence(match)}” was not read: the description sets "
                                         f"the numbers an author writes. Advanced has this one: {label}, "
                                         f"under {group}."))
    return (sorted(hits, key=lambda row: row[0].start()),
            [note for _at, note in sorted(notes, key=lambda row: row[0])], claims)


def vocabulary():
    rows = [{"phrases": [example, *names[1:]], "sets": field, "control": "settings-body", "value": None,
             "reads_as": f"Sets {names[0]} after review, from {_limits(field, unit, unit)}."
                         + (f" Accepted units: {', '.join(labels(unit))}." if unit else "")}
            for field, names, unit, example in SPECS]
    rows.append({"phrases": ["radius 1200 km", "year of 300 days", "gravity 2 g"],
                 "sets": "", "control": "", "value": None,
                 "reads_as": "Reported, not read: a bare name does not say whose number it is. "
                             "Write planet radius, year length or surface gravity to set the planet's."})
    rows.append({"phrases": ["erosion passes 3", "Hadley edge 30 degrees"],
                 "sets": "", "control": "", "value": None,
                 "reads_as": "Reported, not read: every other Advanced setting written with a number "
                             "is named back with where it lives. Open all Advanced controls to set it."})
    return rows

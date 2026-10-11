"""Fast structural metrics, contract checks, and story-geography summaries."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image

from .analysis import (CONTINENT_MIN_AREA_KM2, ISLAND_DEFINITION,
                       ISLAND_MIN_AREA_KM2, label_components)
from .story_contract import (CONTINENT_METHOD, NUMBER, band_target,
                             continent_band, continent_rule, rule_text)


#: Metrics that count things, so their complement steps by one.
COUNT_METRICS = frozenset(
    ("island_count", "major_continent_count", "land_component_count"))

SCALAR_METRICS = frozenset((
    "major_continent_count land_component_count island_count land_fraction "
    "land_area_mkm2 largest_land_share second_land_share twin_mass_ratio "
    "primary_separation_deg inland_sea_area_mkm2 inland_sea_share "
    "coastline_thousand_km coast_complexity polar_land_share "
    "high_latitude_land_share tropical_land_share highest_peak_m deepest_trench_m"
).split())


def _angular_separation(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    lat1, lat2 = map(math.radians, (a.get("centroid_lat", 0), b.get("centroid_lat", 0)))
    dlon = math.radians(b.get("centroid_lon", 0) - a.get("centroid_lon", 0))
    dot = math.sin(lat1) * math.sin(lat2) + math.cos(lat1) * math.cos(lat2) * math.cos(dlon)
    return math.degrees(math.acos(max(-1.0, min(1.0, dot))))


def _coast_length_km(grid, land: np.ndarray) -> float:
    east = land != np.roll(land, -1, axis=1)
    south = land[:-1, :] != land[1:, :]
    horizontal_edges = float((east * grid.dlon_km).sum())
    vertical_edges = float(south.sum() * grid.dlat_km)
    return horizontal_edges + vertical_edges


def _signature(land: np.ndarray, width: int = 24, height: int = 12) -> List[int]:
    image = Image.fromarray((land.astype(np.uint8) * 255), mode="L")
    resized = image.resize((width, height), Image.Resampling.BOX)
    return [int(round(value / 17.0)) for value in np.asarray(resized).ravel()]


_HEX = "0123456789abcdef"


def pack_signature(values: Any) -> str:
    """A shape signature (288 levels of 0-15) as one hex digit per cell.

    The browser only carries a signature back for taste, and as a JSON list
    of numbers it was half of every candidate's metrics.
    """
    return "".join(_HEX[max(0, min(int(value), 15))] for value in values)


def unpack_signature(text: Any) -> List[int] | None:
    """The levels of a packed signature, or None when it is not one."""
    if not isinstance(text, str) or not text or len(text) > 512:
        return None
    try:
        return [int(digit, 16) for digit in text]
    except ValueError:
        return None


def structural_metrics(grid, land: np.ndarray, elev: np.ndarray) -> Dict[str, Any]:
    """Measure topology using only the cheap structural simulation stage."""
    area = grid.cell_area_km2
    land_area = float(area[land].sum())
    _, land_comps = label_components(grid, land, min_area_km2=ISLAND_MIN_AREA_KM2)
    # Enclosed water is counted from the same size an island is.
    _, water_comps = label_components(grid, ~land, min_area_km2=ISLAND_MIN_AREA_KM2)
    major = [item for item in land_comps if item["area_km2"] >= CONTINENT_MIN_AREA_KM2]
    largest = land_comps[0]["area_km2"] if land_comps else 0.0
    second = land_comps[1]["area_km2"] if len(land_comps) > 1 else 0.0
    inland_water = sum(item["area_km2"] for item in water_comps[1:])
    coast = _coast_length_km(grid, land)
    land_mkm2 = land_area / 1e6
    pair_sep = (_angular_separation(major[0], major[1])
                if len(major) >= 2 else 0.0)
    polar = float(area[land & (np.abs(grid.lat2d_deg) > 66)].sum())
    high_latitude = float(area[land & (np.abs(grid.lat2d_deg) > 55)].sum())
    tropical = float(area[land & (np.abs(grid.lat2d_deg) < 23.5)].sum())
    return {
        "major_continent_count": len(major),
        "land_component_count": len(land_comps),
        "island_count": max(0, len(land_comps) - len(major)),
        "land_fraction": land_area / max(grid.total_area_km2, 1.0),
        "land_area_mkm2": land_mkm2,
        "largest_land_share": largest / max(land_area, 1.0),
        "second_land_share": second / max(land_area, 1.0),
        "twin_mass_ratio": second / max(largest, 1.0),
        "primary_separation_deg": pair_sep,
        "inland_sea_area_mkm2": inland_water / 1e6,
        "inland_sea_share": inland_water / max(grid.total_area_km2, 1.0),
        "coastline_thousand_km": coast / 1000.0,
        "coast_complexity": coast / max(math.sqrt(land_area), 1.0),
        "polar_land_share": polar / max(land_area, 1.0),
        "high_latitude_land_share": high_latitude / max(land_area, 1.0),
        "tropical_land_share": tropical / max(land_area, 1.0),
        "highest_peak_m": float(elev[land].max()) if land.any() else 0.0,
        "deepest_trench_m": float(elev.min()),
        "shape_signature": _signature(land),
    }


def shape_distance(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    """Return 0..1 structural distance between two recentered previews."""
    sa = np.asarray((a.get("metrics") or a).get("shape_signature", []), dtype=float)
    sb = np.asarray((b.get("metrics") or b).get("shape_signature", []), dtype=float)
    if sa.size == 0 or sa.shape != sb.shape:
        return 1.0
    visual = float(np.abs(sa - sb).mean() / 15.0)
    ma, mb = a.get("metrics", a), b.get("metrics", b)
    scalar = (
        abs(ma.get("largest_land_share", 0) - mb.get("largest_land_share", 0)) +
        min(abs(ma.get("major_continent_count", 0) - mb.get("major_continent_count", 0)) / 8.0, 1.0) +
        min(abs(ma.get("island_count", 0) - mb.get("island_count", 0)) / 40.0, 1.0)
    ) / 3.0
    return round(min(1.0, visual * 0.72 + scalar * 0.28), 4)


#: One shape for every check, wherever it is shown: the search plan before
#: any world is measured, each candidate's contract (Candidates and Choose)
#: and the checks a saved world re-runs on its own landmasses. A check is
#:
#: ``id``       stable: the same check has the same id in all of those places
#:              (kind, metric, mode and the rule's own words, normalised)
#: ``schema``   :data:`CHECK_SCHEMA_VERSION`
#: ``kind``     ``topology`` (the land shape's own promise), ``range`` (a
#:              rule read as a measured range), ``count`` (a continent count)
#:              or ``unread`` (words the search cannot measure: left to you)
#: ``mode``     ``must``, ``prefer`` or ``avoid``; ``hard`` when it decides
#:              pass or fail rather than only the score
#: ``metric``   what is measured (None when unread)
#: ``label``    the author-facing words; ``target`` what is asked, in words
#: ``low``/``high``/``unit``  the bounds, in the units ``value`` is shown in
#:              (a count's ``low``/``high`` is its band, ``aim`` the one
#:              count the geography aims at)
#: ``value``    what was measured, None before measuring or when unread
#: ``passed``   True / False, or None when not measured
#: ``gap``      counts only: how far outside the band (None until measured)
#: ``scored``   ``kind != "unread"``, kept because the brief panel reads it
#:
#: plus ``method`` on counts, ``unmeasured`` (why it is left to you) on some
#: unread checks, and ``basis`` on a saved world's re-checks.
CHECK_SCHEMA_VERSION = 1
CHECK_KINDS = ("topology", "range", "count", "unread")
CHECK_MODES = ("must", "prefer", "avoid")
#: What an unread check asks for, in the words every surface uses for it.
UNREAD_TARGET = "left to you"
_BRIEF_MODES = (("must_have", "must"), ("prefer", "prefer"), ("avoid", "avoid"))
SAVED_CONTINENT_METHOD = (
    f"Connected landmasses of at least {CONTINENT_MIN_AREA_KM2 / 1e6:g} "
    "million km² in this saved simulation.")


def _normalised(text: Any) -> str:
    """Rule words as they are matched and identified: lower case, hyphens and
    dashes read as spaces, one space between words, no closing stop."""
    lowered = re.sub(r"[-‐‑–—]", " ", str(text or "").lower())
    return " ".join(lowered.split()).strip(" .!;,")


def check_id(kind: str, metric: Any, mode: str, text: Any) -> str:
    """The stable id of a check: its kind, metric, mode and normalised words."""
    key = "\x1f".join((kind, str(metric or ""), mode, _normalised(text)))
    return f"{kind}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:10]}"


def _range_target(low: float, high: float, unit: str) -> str:
    target = []
    if low is not None:
        target.append(f"≥ {low:g}{unit}")
    if high is not None:
        target.append(f"≤ {high:g}{unit}")
    return " and ".join(target)


def _new_check(kind: str, mode: str, hard: bool, label: str, identity: Any, *,
               metric: Any = None, low: Any = None, high: Any = None,
               unit: str = "", target: Any = None, **extra: Any
               ) -> Dict[str, Any]:
    """A described check, not yet measured."""
    check = {
        "id": check_id(kind, metric, mode, identity),
        "schema": CHECK_SCHEMA_VERSION,
        "kind": kind, "mode": mode, "hard": hard,
        "scored": kind != "unread",
        "metric": metric, "label": label,
        "target": (UNREAD_TARGET if kind == "unread"
                   else _range_target(low, high, unit) if target is None
                   else target),
        "low": low, "high": high, "unit": unit,
        "value": None, "passed": None,
    }
    if kind == "count":
        check["gap"] = None
    check.update(extra)
    return check


def _unread(check: Dict[str, Any]) -> Dict[str, Any]:
    """A check whose measurement is missing is left to the author. Its id is
    the one it was described with, so it still matches the plan."""
    check.update(kind="unread", scored=False, target=UNREAD_TARGET,
                 value=None, passed=None)
    check.pop("gap", None)
    return check


def _measure(check: Dict[str, Any], metrics: Any, scale: float = 1
             ) -> Dict[str, Any]:
    """Fill in ``value`` and ``passed`` from a world's metrics, in place.

    ``scale`` puts a share into the percent its bounds are written in.
    """
    if metrics is None or check["kind"] == "unread":
        return check
    if check["metric"] not in metrics:
        return _unread(check)
    raw = metrics[check["metric"]]
    if check["kind"] == "count":
        value = float(raw)
        # How far outside the band, so a search that cannot hit thirty can
        # still prefer twenty-eight to nine.
        gap = max(0.0, check["low"] - value, value - check["high"])
        passed = gap == 0.0
        if check["mode"] == "avoid":
            passed = not passed
        check.update(value=value, passed=passed, gap=gap)
        return check
    value = raw * scale
    low, high = check["low"], check["high"]
    check.update(value=round(float(value), 3),
                 passed=(low is None or value >= low) and (high is None or value <= high))
    return check


def _unique_ids(checks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The same rule written twice is two checks: the second id gets ``-2``."""
    seen: Dict[str, int] = {}
    for check in checks:
        base = check["id"]
        seen[base] = seen.get(base, 0) + 1
        if seen[base] > 1:
            check["id"] = f"{base}-{seen[base]}"
    return checks


#: The topology checks that count continents themselves.
_SILHOUETTE_COUNT_CHECKS = frozenset(("Major continents",
                                      "Major continent variety"))

#: Each land shape's own promise: (label, metric, scale, low, high, hard, unit).
_TOPOLOGY_ROWS = {
    "pangaea": [
        ("Land in the great continent", "largest_land_share", 100, 85, None, True, "%"),
        ("Major continents", "major_continent_count", 1, None, 2, True, ""),
    ],
    "archipelago": [
        ("Largest landmass share", "largest_land_share", 100, None, 55, True, "%"),
        ("Substantial islands", "island_count", 1, 12, None, True, ""),
    ],
    "inland_sea": [
        ("Enclosed sea area", "inland_sea_area_mkm2", 1, .35, None, True, "M km²"),
        ("Dominant containing landmass", "largest_land_share", 100, 45, None, False, "%"),
    ],
    "twin_hemispheres": [
        ("Major continents", "major_continent_count", 1, 2, 3, True, ""),
        ("Second-to-first mass ratio", "twin_mass_ratio", 100, 52, None, True, "%"),
        ("Primary separation", "primary_separation_deg", 1, 55, None, False, "°"),
    ],
    "ice_age": [
        ("High-latitude land available for ice sheets", "high_latitude_land_share", 100, 14, None, True, "%"),
    ],
    "tropical": [
        ("Land inside the tropics", "tropical_land_share", 100, 30, None, True, "%"),
    ],
    "balanced": [
        ("Major continent variety", "major_continent_count", 1, 3, 7, False, ""),
        ("No overwhelming landmass", "largest_land_share", 100, None, 82, False, "%"),
    ],
}


def _topology_checks(archetype: str, metrics: Any = None,
                     authored_count: bool = False) -> List[Dict[str, Any]]:
    checks = []
    for label, metric, scale, low, high, hard, unit in _TOPOLOGY_ROWS.get(
            archetype, _TOPOLOGY_ROWS["balanced"]):
        # A silhouette's own continent count is its default, not the
        # author's word. Asked for thirty, a balanced world's "three to
        # seven" would mark every seed that has thirty as only a near match.
        if authored_count and label in _SILHOUETTE_COUNT_CHECKS:
            continue
        check = _new_check("topology", "must" if hard else "prefer", hard, label,
                           f"{archetype}: {label}", metric=metric, low=low,
                           high=high, unit=unit)
        checks.append(_measure(check, metrics, scale))
    return checks


def topology_check_specs(archetype: str) -> List[Dict[str, Any]]:
    """Describe the same checks search evaluates, without inventing observations."""
    return _topology_checks(archetype)


def _authored_continent_count(brief: Dict[str, Any]) -> bool:
    return any(continent_band(rule) is not None
               for mode in ("must_have", "prefer")
               for rule in brief.get(mode, []) or [])


def _contract(checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Pass, status and score of a list of measured checks."""
    scored = [item for item in checks if item["scored"]]
    review = [item for item in checks if not item["scored"]]
    passed = all(item["passed"] for item in scored if item["hard"])
    weighted = sum(1.0 if item["passed"] else 0.0 for item in scored) / max(len(scored), 1)
    return {
        "passed": passed,
        "fully_evaluated": not review,
        "review_required_count": len(review),
        "status": ("match" if passed and weighted == 1 and not review
                   else "review" if passed and review
                   else "near" if weighted >= 0.5 else "miss"),
        "score": round(weighted * 100, 1),
        "checks": _unique_ids(checks),
    }


def evaluate_topology(archetype: str, metrics: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate the measurable promise made by a topology archetype."""
    return {"archetype": archetype, **_contract(_topology_checks(archetype, metrics))}


#: A smooth coast is a coast_complexity of at most 18. The search measures
#: candidates at 240×120, and there every coastline is a staircase of grid
#: cells: eight seeds of a One Great Continent with Broad and smooth coasts
#: read 21 to 50 (2026-10-11), so a Must have of one failed every candidate.
#: The words are still read, so the vocabulary knows them and a broken coast
#: is not mistaken for one, but the check is left to the author rather than
#: counted.
SMOOTH_COAST = ("smooth coast", "smooth coastline", "simple coast",
                "simple coastline", "few harbours", "few harbors",
                "unbroken coast", "unbroken coastline")
UNMEASURED_RULES = {
    SMOOTH_COAST: ("The candidate search can't measure a smooth coast at its "
                   "preview size, where every coastline is a staircase of "
                   "cells."),
}

#: What a Must-have, Prefer or Avoid line can say that the seed search can
#: actually measure. Each row is (phrases, (metric, minimum, maximum, unit),
#: complaint).
#:
#: The structural preview measures eighteen things about a candidate world,
#: and ten phrase families used to reach them: everything else an author
#: typed came back "author review", which is honest but unhelpful when the
#: measurement was sitting right there. Order matters — the first row whose
#: phrase appears wins — so the specific sits above the general.
#:
#: A phrase is matched as whole words (a plural too): "tropical" used to be
#: found inside "subtropical deserts" and asked for a tropical world. Most
#: phrases name a feature, and its range says what having it measures. The
#: feature is wanted under Must have and Prefer, and its complement is wanted
#: under Avoid or after a negating word ("no inland sea", "not far apart").
#:
#: The third element marks a phrase that is *already* a complaint — "one
#: round blob", "too much polar land" — so its range is the remedy in every
#: mode, and neither Avoid nor a negation turns it back into a demand. Plain
#: feature words used to sit in those rows ("polar land", "mostly land",
#: "overwhelming landmass"), so a Must have of polar land asked for less of it.
RULE_PHRASES = (
    (("inner sea", "inland sea", "enclosed sea", "landlocked sea"),
     ("inland_sea_area_mkm2", 0.35, None, "M km²"), False),
    (("many islands", "island chain", "archipelago", "scattered islands"),
     ("island_count", 12, None, ""), False),
    (("few islands", "no islands", "without islands"),
     ("island_count", None, 4, ""), False),
    (SMOOTH_COAST, ("coast_complexity", None, 18, ""), False),
    (("broken coast", "broken coastline", "complex coast", "complex coastline",
      "many harbours", "many harbors", "fjord", "fjorded", "fjordland",
      "ragged coast", "ragged coastline", "indented coast",
      "indented coastline"),
     ("coast_complexity", 30, None, ""), False),
    (("long coastline", "much coast", "much coastline", "coast everywhere",
      "endless shore"),
     ("coastline_thousand_km", 260, None, " thousand km"), False),
    (("twin continent", "two great lands", "rival continent",
      "matched continents", "a second continent"),
     ("twin_mass_ratio", 0.52, None, ""), False),
    (("great continent", "single continent", "pangaea", "supercontinent",
      "one landmass", "overwhelming landmass"),
     ("largest_land_share", 0.82, None, ""), False),
    (("northern frontier", "polar frontier", "glaciated frontier",
      "high latitude land", "arctic land"),
     ("high_latitude_land_share", 0.14, None, ""), False),
    (("temperate world", "little tropics", "no tropical",
      "out of the tropics"),
     ("tropical_land_share", None, 0.18, ""), False),
    (("tropical",),
     ("tropical_land_share", 0.30, None, ""), False),
    (("high mountains", "towering peaks", "great peaks", "tall mountains",
      "a great range"),
     ("highest_peak_m", 5200, None, " m"), False),
    (("deep trench", "abyssal trench", "ocean trench", "the deeps"),
     ("deepest_trench_m", None, -8000, " m"), False),
    (("ocean world", "mostly ocean", "little land", "water world",
      "few lands"),
     ("land_fraction", None, 0.24, ""), False),
    (("vast lands", "room to travel", "a large world", "huge landmass area"),
     ("land_area_mkm2", 150, None, " M km²"), False),
    (("distant continents", "far apart", "isolated continents",
      "unreachable shores"),
     ("primary_separation_deg", 70, None, "°"), False),
    (("close continents", "near neighbours", "near neighbors",
      "a narrow crossing", "within reach of each other"),
     ("primary_separation_deg", None, 45, "°"), False),
    (("many landmasses", "fragmented world", "broken world"),
     ("land_component_count", 14, None, ""), False),
    (("round blob", "one blob"),
     ("largest_land_share", None, 0.82, ""), True),
    (("too much polar",),
     ("polar_land_share", None, 0.28, ""), True),
    # A tenth of the land beyond the polar circles: Earth has about 13%,
    # mostly Antarctica, and one candidate in five has this much.
    (("polar land", "ice-covered poles"),
     ("polar_land_share", 0.10, None, ""), False),
    (("too much land",),
     ("land_fraction", None, 0.42, ""), True),
    (("mostly land", "land-locked world"),
     ("land_fraction", 0.42, None, ""), False),
)


def _phrase_pattern(phrase: str) -> "re.Pattern[str]":
    words = _normalised(phrase).split()
    return re.compile(r"\b" + r"\s+".join(map(re.escape, words)) + r"(?:s|es)?\b")


_RULE_PATTERNS = tuple(tuple(_phrase_pattern(term) for term in terms)
                       for terms, _spec, _complaint in RULE_PHRASES)

#: "not" and its kin, which the thesis reader's negation does not list (it
#: reads "not many" as one phrase). Up to two words may sit between.
_NOT = re.compile(r"\b(?:not|nor|neither|isn't|aren't|wasn't|don't|doesn't|"
                  r"no longer)\b(?:\s+[a-z']+){0,2}\s*$")


def rule_phrase_row(text: Any) -> Tuple[int, Any, str] | None:
    """The first phrase row a rule's words reach: ``(row, match, words)``."""
    words = _normalised(text)
    for index, patterns in enumerate(_RULE_PATTERNS):
        for pattern in patterns:
            match = pattern.search(words)
            if match:
                return index, match, words
    return None


def _negated(words: str, match: Any) -> bool:
    """Whether a negating word comes just before the phrase: the thesis
    reader's own list ("no", "few", "without", ...) and "not"."""
    from .brief import _negated as thesis_negated
    if thesis_negated(words, match):
        return True
    return bool(_NOT.search(words[max(0, match.start() - 40):match.start()]))


def _rule_identity(rule: Any) -> str:
    """The words a rule is identified by. A metric rule's bounds are part of
    them, so two metric rules on one measurement are two checks."""
    text = rule_text(rule)
    if isinstance(rule, dict) and rule.get("metric"):
        bounds = " ".join(f"{key}={rule.get(key)}" for key in ("metric", "min", "max"))
        return f"{text} {bounds}".strip()
    return text


def _author_check(rule: Any, mode: str, metrics: Any = None
                  ) -> Dict[str, Any]:
    """One author rule as a check; measured when ``metrics`` are given."""
    text = rule_text(rule)
    lowered = text.lower()
    hard = mode in ("must", "avoid")
    identity = _rule_identity(rule)
    label = text or "Unnamed author constraint"
    # Unread words have only their label to say what was asked, and under
    # Avoid that is the opposite of the words, so the label says Avoid.
    unread_label = ("Avoid: " if mode == "avoid" else "") + label
    band = continent_band(rule)
    if band is not None:
        check = _new_check(
            "count", mode, hard, label, identity, metric="major_continent_count",
            low=band[0], high=band[1],
            target=("not " if mode == "avoid" else "") + continent_rule(band),
            aim=band_target(band), method=CONTINENT_METHOD)
        return _measure(check, metrics)
    if isinstance(rule, dict) and rule.get("metric"):
        metric = str(rule["metric"])
        low, high = rule.get("min"), rule.get("max")
        if (metric not in SCALAR_METRICS or (low is None and high is None)
                or any(bound is not None and (not isinstance(bound, (int, float))
                       or not math.isfinite(bound)) for bound in (low, high))):
            return _new_check("unread", mode, hard, unread_label, identity)
        check = _new_check("range", mode, hard,
                           str(rule.get("label") or metric.replace("_", " ").title()),
                           identity, metric=metric, low=low, high=high,
                           unit=str(rule.get("unit") or ""))
        return _measure(check, metrics)

    found = None
    # A longer continent request is not satisfied by one smaller clause in it.
    if not ("continent" in lowered and re.search(r"\b" + NUMBER, lowered)):
        found = rule_phrase_row(text)
    if found is None:
        return _new_check("unread", mode, hard, unread_label, identity)
    index, match, words = found
    terms, (metric, low, high, unit), complaint = RULE_PHRASES[index]
    if terms in UNMEASURED_RULES:
        return _new_check("unread", mode, hard, unread_label, identity,
                          unmeasured=UNMEASURED_RULES[terms])
    scale = 100 if metric.endswith("_share") or metric in ("twin_mass_ratio", "land_fraction") else 1
    if scale == 100:
        low = low * 100 if low is not None else None
        high = high * 100 if high is not None else None
        unit = "%"
    if not complaint and (mode == "avoid") != _negated(words, match):
        # Avoiding a feature, or asking for it with "no" or "not" in front,
        # is requiring its complement, whichever side of the range the
        # phrase was written on: "many islands" becomes a ceiling, "a deep
        # trench" becomes a floor. Avoiding "no inland sea" asks for one.
        # Counts are whole, so their complement steps one past the bound.
        step = 1 if metric in COUNT_METRICS else 0
        low, high = (None if high is None else high + step,
                     None if low is None else low - step)
    check = _new_check("range", mode, hard, label, identity, metric=metric,
                       low=low, high=high, unit=unit)
    return _measure(check, metrics, scale)


def author_rule_spec(rule: Any, mode: str) -> Dict[str, Any]:
    """Describe a check before search, without pretending to measure a world."""
    return _author_check(rule, mode)


def _author_checks(brief: Dict[str, Any], metrics: Any = None
                   ) -> List[Dict[str, Any]]:
    return [_author_check(rule, mode, metrics)
            for key, mode in _BRIEF_MODES for rule in brief.get(key, []) or []]


def describe_brief_contract(brief: Dict[str, Any]) -> Dict[str, Any]:
    archetype = (brief.get("topology") or {}).get("archetype", "balanced")
    topology = _topology_checks(archetype,
                                authored_count=_authored_continent_count(brief))
    checks = _author_checks(brief)
    _unique_ids(topology + checks)
    counts = {(check["low"], check["high"]) for check in checks
              if check["mode"] == "must" and check["kind"] == "count"}
    avoided = {(check["low"], check["high"]) for check in checks
               if check["mode"] == "avoid" and check["kind"] == "count"}
    conflicts = []
    if len(counts) > 1:
        conflicts.append("Different exact continent counts cannot all be must-haves. Keep one count.")
    if counts & avoided:
        conflicts.append("The same continent count is required and avoided. Choose which rule to keep.")
    return {"checks": checks, "topology_checks": topology, "conflicts": conflicts,
            "check_schema": CHECK_SCHEMA_VERSION,
            # What "islands" counts, so a candidate card can say it.
            "island_definition": ISLAND_DEFINITION,
            "note": "The search also checks each world has the land shape you picked. Climate and story details it can't measure are left for you to judge."}


def saved_continent_checks(brief: Dict[str, Any], count: int) -> List[Dict[str, Any]]:
    """Recheck supported counts against the saved world's own landmasses."""
    checks = [{**_author_check(rule, mode, {"major_continent_count": count}),
               "basis": "saved_simulation", "method": SAVED_CONTINENT_METHOD}
              for key, mode in _BRIEF_MODES
              for rule in brief.get(key, []) or [] if continent_band(rule) is not None]
    return _unique_ids(checks)


def evaluate_brief_contract(brief: Dict[str, Any], metrics: Dict[str, Any]
                            ) -> Dict[str, Any]:
    """Combine the archetype promise with measurable author constraints."""
    archetype = (brief.get("topology") or {}).get("archetype", "balanced")
    checks = _topology_checks(archetype, metrics,
                              authored_count=_authored_continent_count(brief))
    checks += _author_checks(brief, metrics)
    return {"archetype": archetype, **_contract(checks)}


def _avoid_text(avoid_rules: Any) -> str:
    return " ".join(
        str(rule.get("rule", "") if isinstance(rule, dict) else rule).lower()
        for rule in (avoid_rules or [])
    )


def story_affordances(metrics: Dict[str, Any], archetype: str = "balanced",
                      avoid_rules: Any = None) -> List[str]:
    """Describe measured geography as possibilities, not generated canon."""
    m = metrics
    avoid = _avoid_text(avoid_rules)
    avoid_islands = any(term in avoid for term in (
        "island", "archipelago", "scattered", "fragmented world"))
    avoid_broken_coasts = any(term in avoid for term in (
        "broken coast", "complex coast", "many harbours", "many harbors"))
    avoid_maritime = any(term in avoid for term in (
        "maritime", "naval", "seafaring", "sea trade", "ocean trade",
        "harbour", "harbor", "ports", "navigation"))
    items: List[str] = []
    if archetype == "ice_age":
        if m["high_latitude_land_share"] >= 0.14:
            items.append("Ice sheets divide the north into refuges, migration corridors, and isolated peoples.")
        if m["coast_complexity"] >= 24 and not avoid_maritime:
            items.append("Glacially cut coasts can become fjords, sheltered sea roads, and difficult overland frontiers.")
        if m["island_count"] >= 8 and not avoid_islands and not avoid_maritime:
            items.append("Post-glacial islands preserve relict cultures and contested stepping-stone routes.")
        if len(items) < 3:
            items.append("Advancing and retreating ice can repeatedly displace settlement between cold margins and temperate refugia.")
        if len(items) < 3:
            items.append("Meltwater corridors can seed young lakes, outwash plains, and routes through the former ice front.")
        return items[:3]
    if m["inland_sea_area_mkm2"] >= 0.35 and not avoid_maritime:
        items.append("An enclosed sea can bind rival shores into one trade theatre.")
    if m["twin_mass_ratio"] >= 0.52 and m["major_continent_count"] >= 2:
        items.append("Two comparable continental powers create a natural old-world rivalry.")
    if m["largest_land_share"] >= 0.82:
        items.append("One dominant interior supports long overland frontiers and distant margins.")
    if m["island_count"] >= 18 and not avoid_islands and not avoid_maritime:
        items.append("Numerous substantial islands reward navigation, diaspora, and contested straits.")
    if m["coast_complexity"] >= 35 and not avoid_broken_coasts and not avoid_maritime:
        items.append("A broken coastline provides defensible harbours and many regional identities.")
    if m["polar_land_share"] >= 0.18:
        items.append("Extensive high-latitude land offers a glaciated or seasonally isolated frontier.")
    if m["tropical_land_share"] >= 0.38:
        items.append("A broad tropical belt can support ecological abundance and difficult interiors.")
    if not items:
        items.append("A balanced continental spread leaves the world's central conflict open to the author.")
    return items[:3]

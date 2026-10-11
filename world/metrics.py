"""Fast structural metrics, contract checks, and story-geography summaries."""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Tuple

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


def _range_target(low: float, high: float, unit: str) -> str:
    target = []
    if low is not None:
        target.append(f"≥ {low:g}{unit}")
    if high is not None:
        target.append(f"≤ {high:g}{unit}")
    return " and ".join(target)


def _check(label: str, value: float, low: float = None, high: float = None,
           hard: bool = True, unit: str = "") -> Dict[str, Any]:
    passed = (low is None or value >= low) and (high is None or value <= high)
    return {"label": label, "value": round(float(value), 3),
            "target": _range_target(low, high, unit), "passed": passed, "hard": hard}


#: The topology checks that count continents themselves.
_SILHOUETTE_COUNT_CHECKS = frozenset(("Major continents",
                                      "Major continent variety"))


def topology_check_specs(archetype: str) -> List[Dict[str, Any]]:
    """Describe the same checks search evaluates, without inventing observations."""
    rows = {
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
    return [{"label": label, "metric": metric, "multiplier": multiplier,
             "low": low, "high": high, "hard": hard, "unit": unit,
             "target": _range_target(low, high, unit), "scored": True,
             "source": "topology", "mode": "must" if hard else "prefer"}
            for label, metric, multiplier, low, high, hard, unit
            in rows.get(archetype, rows["balanced"])]


def _authored_continent_count(brief: Dict[str, Any]) -> bool:
    return any(continent_band(rule) is not None
               for mode in ("must_have", "prefer")
               for rule in brief.get(mode, []) or [])


def evaluate_topology(archetype: str, metrics: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate the measurable promise made by a topology archetype."""
    checks = [{**spec, **_check(spec["label"],
                               metrics[spec["metric"]] * spec["multiplier"],
                               spec["low"], spec["high"], spec["hard"], spec["unit"])}
              for spec in topology_check_specs(archetype)]

    hard = [item for item in checks if item["hard"]]
    passed = all(item["passed"] for item in hard)
    weighted = sum(1.0 if item["passed"] else 0.0 for item in checks) / max(len(checks), 1)
    return {
        "archetype": archetype,
        "passed": passed,
        "status": "match" if passed and weighted == 1 else ("near" if weighted >= 0.5 else "miss"),
        "score": round(weighted * 100, 1),
        "checks": checks,
    }


#: A smooth coast is a coast_complexity of at most 18. The search measures
#: candidates at 240×120, and there every coastline is a staircase of grid
#: cells: eight seeds of a One Great Continent with Broad and smooth coasts
#: read 21 to 50 (2026-10-11), so a Must have of one failed every candidate.
#: The words are still read, so the vocabulary knows them and a broken coast
#: is not mistaken for one, but the check is left to the author rather than
#: counted.
SMOOTH_COAST = ("smooth coast", "simple coast", "few harbours", "few harbors",
                "unbroken coast")
UNMEASURED_RULES = {
    SMOOTH_COAST: ("The candidate search can't measure a smooth coast at its "
                   "preview size, where every coastline is a staircase of "
                   "cells."),
}

#: What a Must-have or Avoid line can say that the seed search can actually
#: measure. Each row is (phrases, (metric, minimum, maximum, unit), remedy).
#:
#: The structural preview measures eighteen things about a candidate world,
#: and ten phrase families used to reach them: everything else an author
#: typed came back "author review", which is honest but unhelpful when the
#: measurement was sitting right there. Order matters — the first row whose
#: phrase appears wins — so the specific sits above the general.
#:
#: The third element marks a phrase that is *already* a complaint — "one
#: round blob", "too much polar land". Its spec is the remedy, so the
#: avoid-mode flip below leaves it alone; every other phrase names a feature
#: and flips to its complement when it appears under Avoid.
RULE_PHRASES = (
    (("inner sea", "inland sea", "enclosed sea", "landlocked sea"),
     ("inland_sea_area_mkm2", 0.35, None, "M km²"), False),
    (("many islands", "island chain", "archipelago", "scattered islands"),
     ("island_count", 12, None, ""), False),
    (("few islands", "no islands", "without islands"),
     ("island_count", None, 4, ""), False),
    (SMOOTH_COAST, ("coast_complexity", None, 18, ""), False),
    (("broken coast", "complex coast", "many harbours", "many harbors",
      "fjord", "ragged coast", "indented coast"),
     ("coast_complexity", 30, None, ""), False),
    (("long coastline", "much coast", "coast everywhere", "endless shore"),
     ("coastline_thousand_km", 260, None, " thousand km"), False),
    (("twin continent", "two great lands", "rival continent",
      "matched continents", "a second continent"),
     ("twin_mass_ratio", 0.52, None, ""), False),
    (("great continent", "single continent", "pangaea", "supercontinent",
      "one landmass"),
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
    (("round blob", "one blob", "overwhelming landmass", "one round"),
     ("largest_land_share", None, 0.82, ""), True),
    (("too much polar", "polar land", "ice-covered poles"),
     ("polar_land_share", None, 0.28, ""), True),
    (("too much land", "mostly land", "land-locked world"),
     ("land_fraction", None, 0.42, ""), True),
)


def author_rule_spec(rule: Any, mode: str) -> Dict[str, Any]:
    """Describe a check before search, without pretending to measure a world."""
    text = rule_text(rule)
    lowered = text.lower()
    hard = mode in ("must", "avoid")
    label_prefix = "Avoid: " if mode == "avoid" else ""
    base = {"label": label_prefix + (text or "Unnamed author constraint"),
            "hard": hard, "source": "author", "mode": mode}
    band = continent_band(rule)
    if band is not None:
        spec = {**base, "metric": "major_continent_count",
                "count_band": list(band), "count_target": band_target(band),
                "target": ("not " if mode == "avoid" else "")
                          + continent_rule(band),
                "method": CONTINENT_METHOD, "scored": True}
        if band[0] == band[1]:
            spec["expected_count"] = band[0]
        return spec
    if isinstance(rule, dict) and rule.get("metric"):
        metric = str(rule["metric"])
        low, high = rule.get("min"), rule.get("max")
        if (metric not in SCALAR_METRICS or (low is None and high is None)
                or any(bound is not None and (not isinstance(bound, (int, float))
                       or not math.isfinite(bound)) for bound in (low, high))):
            return {**base, "target": "author review", "scored": False,
                    "requires_author_review": True}
        unit = str(rule.get("unit") or "")
        label = str(rule.get("label") or metric.replace("_", " ").title())
        return {**base, "label": label, "metric": metric, "low": low, "high": high,
                "unit": unit, "multiplier": 1, "scored": True,
                "target": _range_target(low, high, unit)}

    specs = []
    remedy = False
    # A longer continent request is not satisfied by one smaller clause in it.
    if "continent" in lowered and re.search(r"\b" + NUMBER, lowered):
        pass
    else:
        for terms, spec, is_remedy in RULE_PHRASES:
            if any(term in lowered for term in terms):
                if terms in UNMEASURED_RULES:
                    return {**base, "target": "author review", "scored": False,
                            "requires_author_review": True,
                            "unmeasured": UNMEASURED_RULES[terms]}
                specs, remedy = [spec], is_remedy
                break

    if not specs:
        return {**base, "target": "author review", "scored": False,
                "requires_author_review": True}
    metric, low, high, unit = specs[0]
    multiplier = 100 if metric.endswith("_share") or metric in ("twin_mass_ratio", "land_fraction") else 1
    if multiplier == 100:
        low = low * 100 if low is not None else None
        high = high * 100 if high is not None else None
        unit = "%"
    if mode == "avoid" and not remedy:
        # Avoiding a feature is requiring its complement, whichever side of
        # the range the phrase was written on: "many islands" becomes a
        # ceiling, "a deep trench" becomes a floor. Counts are whole, so
        # their complement steps one past the bound.
        step = 1 if metric in COUNT_METRICS else 0
        low, high = (None if high is None else high + step,
                     None if low is None else low - step)
    return {**base, "metric": metric, "low": low, "high": high, "unit": unit,
            "multiplier": multiplier, "scored": True,
            "target": _range_target(low, high, unit)}


def _author_rule_check(rule: Any, metrics: Dict[str, Any], mode: str
                       ) -> Dict[str, Any]:
    spec = author_rule_spec(rule, mode)
    if not spec["scored"] or spec.get("metric") not in metrics:
        return {**spec, "value": None, "passed": None, "scored": False,
                "target": "author review", "requires_author_review": True}
    value = float(metrics[spec["metric"]])
    if "count_band" in spec:
        low, high = spec["count_band"]
        # How far outside the band, so a search that cannot hit thirty can
        # still prefer twenty-eight to nine.
        gap = max(0.0, low - value, value - high)
        passed = gap == 0.0
        if mode == "avoid":
            passed = not passed
        return {**spec, "value": value, "passed": passed, "count_gap": gap,
                "actual": f"{value:g} major continent{'s' if value != 1 else ''}"}
    checked = _check(spec["label"], value * spec["multiplier"],
                     spec["low"], spec["high"], spec["hard"], spec["unit"])
    return {**spec, **checked}


def describe_brief_contract(brief: Dict[str, Any]) -> Dict[str, Any]:
    checks = [author_rule_spec(rule, mode)
              for key, mode in (("must_have", "must"), ("prefer", "prefer"), ("avoid", "avoid"))
              for rule in brief.get(key, []) or []]
    counts = {tuple(check["count_band"]) for check in checks
              if check["mode"] == "must" and "count_band" in check}
    avoided = {tuple(check["count_band"]) for check in checks
               if check["mode"] == "avoid" and "count_band" in check}
    conflicts = []
    if len(counts) > 1:
        conflicts.append("Different exact continent counts cannot all be must-haves. Keep one count.")
    if counts & avoided:
        conflicts.append("The same continent count is required and avoided. Choose which rule to keep.")
    topology = topology_check_specs((brief.get("topology") or {}).get("archetype", "balanced"))
    if _authored_continent_count(brief):
        topology = [check for check in topology
                    if check["label"] not in _SILHOUETTE_COUNT_CHECKS]
    return {"checks": checks, "topology_checks": topology, "conflicts": conflicts,
            # What "islands" counts, so a candidate card can say it.
            "island_definition": ISLAND_DEFINITION,
            "note": "The search also checks each world has the land shape you picked. Climate and story details it can't measure are left for you to judge."}


def saved_continent_checks(brief: Dict[str, Any], count: int) -> List[Dict[str, Any]]:
    """Recheck supported counts against the saved world's own landmasses."""
    return [{**_author_rule_check(rule, {"major_continent_count": count}, mode),
             "basis": "saved_simulation", "method": "Connected landmasses of at least 2 million km² in this saved simulation."}
            for key, mode in (("must_have", "must"), ("prefer", "prefer"), ("avoid", "avoid"))
            for rule in brief.get(key, []) or [] if continent_band(rule) is not None]


def evaluate_brief_contract(brief: Dict[str, Any], metrics: Dict[str, Any]
                            ) -> Dict[str, Any]:
    """Combine the archetype promise with measurable author constraints."""
    archetype = (brief.get("topology") or {}).get("archetype", "balanced")
    contract = evaluate_topology(archetype, metrics)
    checks = list(contract["checks"])
    # A silhouette's own continent count is its default, not the author's
    # word. Asked for thirty, a balanced world's "three to seven" would mark
    # every seed that has thirty as only a near match.
    if _authored_continent_count(brief):
        checks = [item for item in checks
                  if item.get("label") not in _SILHOUETTE_COUNT_CHECKS]
    for mode in ("must_have", "prefer", "avoid"):
        check_mode = {"must_have": "must", "prefer": "prefer", "avoid": "avoid"}[mode]
        for rule in brief.get(mode, []) or []:
            checks.append(_author_rule_check(rule, metrics, check_mode))
    scored = [item for item in checks if item.get("scored", True)]
    review_checks = [item for item in checks if not item.get("scored", True)]
    hard = [item for item in scored if item.get("hard")]
    passed = all(item["passed"] for item in hard)
    weighted = sum(1.0 if item["passed"] else 0.0 for item in scored) / max(len(scored), 1)
    fully_evaluated = not review_checks
    contract.update(
        passed=passed,
        fully_evaluated=fully_evaluated,
        review_required_count=len(review_checks),
        status=("match" if passed and weighted == 1 and fully_evaluated
                else "review" if passed and review_checks
                else "near" if weighted >= 0.5 else "miss"),
        score=round(weighted * 100, 1),
        checks=checks,
    )
    return contract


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

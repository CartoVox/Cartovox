"""Fast structural metrics, contract checks, and story-geography summaries."""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Tuple

import numpy as np
from PIL import Image

from .analysis import label_components


MAJOR_LAND_KM2 = 2.0e6
MIN_ISLAND_KM2 = 4.0e4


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
    _, land_comps = label_components(grid, land, min_area_km2=MIN_ISLAND_KM2)
    _, water_comps = label_components(grid, ~land, min_area_km2=MIN_ISLAND_KM2)
    major = [item for item in land_comps if item["area_km2"] >= MAJOR_LAND_KM2]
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


def _check(label: str, value: float, low: float = None, high: float = None,
           hard: bool = True, unit: str = "") -> Dict[str, Any]:
    passed = (low is None or value >= low) and (high is None or value <= high)
    target = []
    if low is not None:
        target.append(f"≥ {low:g}{unit}")
    if high is not None:
        target.append(f"≤ {high:g}{unit}")
    return {"label": label, "value": round(float(value), 3),
            "target": " and ".join(target), "passed": passed, "hard": hard}


def evaluate_topology(archetype: str, metrics: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate the measurable promise made by a topology archetype."""
    m = metrics
    checks: List[Dict[str, Any]] = []
    if archetype == "pangaea":
        checks = [
            _check("Land in the great continent", m["largest_land_share"] * 100, low=85, unit="%"),
            _check("Major continents", m["major_continent_count"], high=2),
        ]
    elif archetype == "archipelago":
        checks = [
            _check("Largest landmass share", m["largest_land_share"] * 100, high=55, unit="%"),
            _check("Substantial islands", m["island_count"], low=12),
        ]
    elif archetype == "inland_sea":
        checks = [
            _check("Enclosed sea area", m["inland_sea_area_mkm2"], low=0.35, unit="M km²"),
            _check("Dominant containing landmass", m["largest_land_share"] * 100, low=45, unit="%", hard=False),
        ]
    elif archetype == "twin_hemispheres":
        checks = [
            _check("Major continents", m["major_continent_count"], low=2, high=3),
            _check("Second-to-first mass ratio", m["twin_mass_ratio"] * 100, low=52, unit="%"),
            _check("Primary separation", m["primary_separation_deg"], low=55, unit="°", hard=False),
        ]
    elif archetype == "ice_age":
        checks = [
            _check("High-latitude land available for ice sheets",
                   m["high_latitude_land_share"] * 100, low=14, unit="%"),
        ]
    elif archetype == "tropical":
        checks = [
            _check("Land inside the tropics", m["tropical_land_share"] * 100,
                   low=30, unit="%"),
        ]
    else:
        checks = [
            _check("Major continent variety", m["major_continent_count"],
                   low=3, high=7, hard=False),
            _check("No overwhelming landmass", m["largest_land_share"] * 100,
                   high=82, unit="%", hard=False),
        ]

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


def _author_rule_check(rule: Any, metrics: Dict[str, Any], mode: str
                       ) -> Dict[str, Any]:
    """Compile one author phrase or structured metric into a visible check."""
    if isinstance(rule, dict) and rule.get("metric") in metrics:
        metric = str(rule["metric"])
        value = float(metrics[metric])
        check = _check(str(rule.get("label") or metric.replace("_", " ").title()),
                       value, low=rule.get("min"), high=rule.get("max"),
                       hard=mode in ("must", "avoid"),
                       unit=str(rule.get("unit") or ""))
        return check
    text = str(rule.get("rule", "") if isinstance(rule, dict) else rule).strip()
    lowered = text.lower()
    hard = mode in ("must", "avoid")
    label_prefix = "Avoid: " if mode == "avoid" else ""

    specs = []
    if any(term in lowered for term in ("inner sea", "inland sea", "enclosed sea")):
        specs = [("inland_sea_area_mkm2", 0.35, None, "M km²")]
    elif any(term in lowered for term in ("many islands", "island chain", "archipelago")):
        specs = [("island_count", 12, None, "")]
    elif any(term in lowered for term in ("broken coast", "complex coast", "many harbours", "many harbors")):
        specs = [("coast_complexity", 30, None, "")]
    elif any(term in lowered for term in ("twin continent", "two continents", "two great lands")):
        specs = [("twin_mass_ratio", 0.52, None, "")]
    elif any(term in lowered for term in ("great continent", "single continent", "pangaea")):
        specs = [("largest_land_share", 0.82, None, "")]
    elif any(term in lowered for term in ("northern frontier", "polar frontier", "glaciated frontier")):
        specs = [("high_latitude_land_share", 0.14, None, "")]
    elif "tropical" in lowered:
        specs = [("tropical_land_share", 0.30, None, "")]
    elif any(term in lowered for term in ("round blob", "one blob", "overwhelming landmass")):
        # This is already worded as an undesirable quality, so an Avoid entry
        # passes when the dominant mass stays below the threshold.
        value = metrics["largest_land_share"] * 100
        return _check(label_prefix + (text or "One overwhelming landmass"),
                      value, high=82, hard=hard, unit="%")
    elif "too much polar" in lowered:
        value = metrics["polar_land_share"] * 100
        return _check(label_prefix + (text or "Too much polar land"),
                      value, high=28, hard=hard, unit="%")
    elif any(term in lowered for term in ("too much land", "mostly land")):
        value = metrics["land_fraction"] * 100
        return _check(label_prefix + (text or "Too much land"),
                      value, high=42, hard=hard, unit="%")

    if not specs:
        return {"label": text or "Unnamed author constraint", "value": None,
                "target": "author review", "passed": None, "hard": hard,
                "scored": False, "requires_author_review": True}

    metric, low, high, unit = specs[0]
    value = float(metrics[metric])
    # Ratios are easier for authors to read as percentages.
    if metric.endswith("_share") or metric == "twin_mass_ratio":
        value *= 100
        low = low * 100 if low is not None else None
        high = high * 100 if high is not None else None
        unit = "%"
    # Avoiding a positively worded constraint means staying below its normal
    # threshold. Explicitly negative phrases were handled above.
    if mode == "avoid":
        high, low = (low - 1 if metric == "island_count" else low), None
    check = _check(label_prefix + text, value, low=low, high=high,
                   hard=hard, unit=unit)
    check["scored"] = True
    return check


def evaluate_brief_contract(brief: Dict[str, Any], metrics: Dict[str, Any]
                            ) -> Dict[str, Any]:
    """Combine the archetype promise with measurable author constraints."""
    archetype = (brief.get("topology") or {}).get("archetype", "balanced")
    contract = evaluate_topology(archetype, metrics)
    checks = list(contract["checks"])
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

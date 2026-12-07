"""Fast structural metrics, contract checks, and story-geography summaries."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Dict, List, Mapping, Tuple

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
    "shallow_sea_share "
    "coastline_thousand_km coast_complexity polar_land_share "
    "high_latitude_land_share tropical_land_share highest_peak_m deepest_trench_m "
    "northern_land_share north_pole_land_share south_pole_land_share "
    "continent_size_ratio"
).split())
SHARE_METRICS = frozenset(key for key in SCALAR_METRICS
                         if key.endswith('_share') or key in ('land_fraction', 'twin_mass_ratio'))

#: Water shallower than this sits on continental crust: the shelf break.
SHALLOW_SEA_M = -200.0

# Definitions travel with a measured check, so preview and saved readings
# say what their number means without changing the historical measurement.
STRUCTURAL_METRIC_METHODS = {
    "largest_land_share": (
        "Area of the largest mapped landmass divided by all land area. "
        "Landmasses use edge-connected cells, wrapping longitude; mapped "
        f"landmasses are at least {ISLAND_MIN_AREA_KM2:,.0f} km². "
        "Areas are weighted by latitude on the measured grid; finer grids "
        "can join or split narrow land connections."),
    "tropical_land_share": (
        "Land area between 23.5° south and 23.5° north divided by all land "
        "area, weighted by latitude on the measured grid. This is a fixed "
        "geographic band, not warm climate or the planet's axial tilt."),
    "land_pair_compactness": (
        "The land split between two centres, each cell to the nearer one, "
        "the centres starting at the largest landmass and the far side of "
        "the globe and settling in the middle of their own land. 100% is two "
        "round continents: half the land within the angle two discs of the "
        "same area would need of their centres. Land strung across the globe "
        "reads lower, whatever share of the planet is land."),
    "northern_land_share": (
        "Land area north of the equator divided by all land area, weighted "
        "by latitude on the measured grid. 50% is land shared evenly "
        "between the hemispheres."),
    "north_pole_land_share": (
        "How much of the cap beyond 80° north is land, by area. 0% is open "
        "sea at the pole; 100% is a pole covered by land."),
    "south_pole_land_share": (
        "How much of the cap beyond 80° south is land, by area. 0% is open "
        "sea at the pole; 100% is a pole covered by land."),
    "continent_size_ratio": (
        "The major continents (connected landmasses of at least "
        f"{CONTINENT_MIN_AREA_KM2 / 1e6:g} million km²) ranked by area: the "
        "mean area of the larger half divided by the mean area of the "
        "smaller half (the middle one of an odd number is left out). Near 1 "
        "is continents of a similar size; 2 is large ones twice the small "
        "ones. Fewer than two major continents reads 1."),
    "rift_valley_depth_m": (
        "How far continental rifts (plates pulling apart under continental "
        "crust on both sides) sit below their flanks: the lower quarter of "
        "the ground 100-220 km from a rift less the middle of the ground "
        "within 60 km of one. A world with no continental rift reads 0."),
}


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


#: A continental rift's axis and flanks, in km from the rift: the graben
#: floor (tectonics: its trough falls off over 70 km) and the ground its
#: shoulders stand on (they peak 135 km out).
RIFT_AXIS_KM = 60.0
RIFT_FLANK_KM = (100.0, 220.0)


def _rift_valley_depth(grid, elev: np.ndarray, boundary_type: np.ndarray) -> float:
    """How far the world's continental rifts sit below their flanks, in m.

    The lower quarter of the ground 100-220 km from a continental rift
    (a divergent boundary between two continental plates) less the median
    ground within 60 km of one: a graben's floor against its walls. The
    lower quarter, so a mountain belt beside a rift does not stand in for
    its shoulders. A world with no continental rift reads 0.
    """
    from .sphere import jump_flood_distance
    from .tectonics import RIFT
    rift = np.asarray(boundary_type) == RIFT
    if not rift.any():
        return 0.0
    distance, _ = jump_flood_distance(grid, rift)
    axis = distance < RIFT_AXIS_KM
    flank = (distance > RIFT_FLANK_KM[0]) & (distance < RIFT_FLANK_KM[1])
    if not flank.any():
        return 0.0
    return float(np.percentile(elev[flank], 25) - np.median(elev[axis]))


def _land_pair_compactness(grid, land: np.ndarray, largest: Dict[str, Any] | None
                           ) -> float:
    """How closely the land gathers round two centres, 0 to about 1.

    Every land cell goes to the nearer of two centres, started from the
    largest landmass and the land of the opposite hemisphere and moved to
    the middle of their own land a few times (two-means on the sphere).
    Half the land then lies within some angle of its own centre; this is the
    angle two round continents of the same total area would need, over that
    angle. Two round continents read 1; land spread over the globe reads
    lower, whatever share of the planet is land.
    """
    weight = grid.cell_area_km2[land]
    total = float(weight.sum())
    if largest is None or total <= 0:
        return 0.0
    xyz = grid.xyz[land]
    lat, lon = map(math.radians, (largest["centroid_lat"], largest["centroid_lon"]))
    first = np.array([math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon),
                      math.sin(lat)])
    opposite = xyz @ first < 0
    second = (weight[opposite] @ xyz[opposite]) if opposite.any() else -first
    second = second / max(float(np.linalg.norm(second)), 1e-12)
    for _ in range(6):
        nearer = xyz @ first >= xyz @ second
        for side, centre in ((nearer, first), (~nearer, second)):
            if side.any():
                moved = weight[side] @ xyz[side]
                centre[:] = moved / max(float(np.linalg.norm(moved)), 1e-12)
    nearer = xyz @ first >= xyz @ second
    angle = np.arccos(np.clip(np.where(nearer, xyz @ first, xyz @ second), -1.0, 1.0))
    order = np.argsort(angle)
    half = int(np.searchsorted(np.cumsum(weight[order]), 0.5 * total))
    spread = float(angle[order][min(half, order.size - 1)])
    # Two round continents holding this land put half of it within this angle.
    round_pair = math.acos(1.0 - 0.5 * total / max(grid.total_area_km2, 1.0))
    return round_pair / max(spread, 1e-9)


def _size_ratio(major: List[Dict[str, Any]]) -> float:
    """The larger half of the major continents over the smaller half, by
    mean area: how far "two large and two small" sets them apart."""
    areas = sorted((float(item["area_km2"]) for item in major), reverse=True)
    half = len(areas) // 2
    if half < 1:
        return 1.0
    top = sum(areas[:half]) / half
    bottom = sum(areas[-half:]) / half
    return top / max(bottom, 1.0)


def structural_metrics(grid, land: np.ndarray, elev: np.ndarray,
                       boundary_type: np.ndarray | None = None) -> Dict[str, Any]:
    """Measure topology using only the cheap structural simulation stage.

    ``boundary_type`` is the plate boundaries (tectonics ``btype``, a saved
    world's ``boundary_type``); without it the rift valleys are not measured.
    """
    area = grid.cell_area_km2
    land_area = float(area[land].sum())
    _, land_comps = label_components(grid, land, min_area_km2=ISLAND_MIN_AREA_KM2)
    # Enclosed water is counted from the same size an island is.
    _, water_comps = label_components(grid, ~land, min_area_km2=ISLAND_MIN_AREA_KM2)
    major = [item for item in land_comps if item["area_km2"] >= CONTINENT_MIN_AREA_KM2]
    largest = land_comps[0]["area_km2"] if land_comps else 0.0
    second = land_comps[1]["area_km2"] if len(land_comps) > 1 else 0.0
    inland_water = sum(item["area_km2"] for item in water_comps[1:])
    # Sea on continental crust: a drowned continent's flooded heart. It reads
    # the same at every grid a build uses, because the sea floor is the
    # tectonic stage's and a build leaves it as it is.
    shallow = float(area[~land & (elev > SHALLOW_SEA_M)].sum())
    coast = _coast_length_km(grid, land)
    land_mkm2 = land_area / 1e6
    pair_sep = (_angular_separation(major[0], major[1])
                if len(major) >= 2 else 0.0)
    polar = float(area[land & (np.abs(grid.lat2d_deg) > 66)].sum())
    high_latitude = float(area[land & (np.abs(grid.lat2d_deg) > 55)].sum())
    tropical = float(area[land & (np.abs(grid.lat2d_deg) < 23.5)].sum())
    northern = float(area[land & (grid.lat2d_deg > 0)].sum())
    north_cap = grid.lat2d_deg > 80
    south_cap = grid.lat2d_deg < -80
    measured = {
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
        "shallow_sea_share": shallow / max(land_area, 1.0),
        "coastline_thousand_km": coast / 1000.0,
        "coast_complexity": coast / max(math.sqrt(land_area), 1.0),
        "polar_land_share": polar / max(land_area, 1.0),
        "high_latitude_land_share": high_latitude / max(land_area, 1.0),
        "tropical_land_share": tropical / max(land_area, 1.0),
        "northern_land_share": northern / max(land_area, 1.0),
        "north_pole_land_share": float(area[land & north_cap].sum())
        / max(float(area[north_cap].sum()), 1.0),
        "south_pole_land_share": float(area[land & south_cap].sum())
        / max(float(area[south_cap].sum()), 1.0),
        "continent_size_ratio": _size_ratio(major),
        "highest_peak_m": float(elev[land].max()) if land.any() else 0.0,
        "deepest_trench_m": float(elev.min()),
        "land_pair_compactness": _land_pair_compactness(
            grid, land, land_comps[0] if land_comps else None),
        "shape_signature": _signature(land),
    }
    if boundary_type is not None:
        measured["rift_valley_depth_m"] = _rift_valley_depth(grid, elev, boundary_type)
    return measured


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
    if metric in STRUCTURAL_METRIC_METHODS:
        check["method"] = STRUCTURAL_METRIC_METHODS[metric]
    check.update(extra)
    return check


def _unread(check: Dict[str, Any]) -> Dict[str, Any]:
    """A check whose measurement is missing is left to the author. Its id is
    the one it was described with, so it still matches the plan."""
    check.update(kind="unread", scored=False, target=UNREAD_TARGET,
                 value=None, passed=None)
    check.pop("gap", None)
    return check


#: How far a check's measurement moves from the card to the Quick build, per
#: metric: ``(relative, shift, spread)``. Measured 2026-10-11 on 384 seeds of
#: the nine geographies and fifteen geography-and-planet pairs, each card at
#: 240 x 120 against the same seed at 720 x 360. That is the Quick build's
#: own land and sea floor: two Quick builds, a drowned and a rifted world,
#: measured exactly so on every land and sea-floor figure, and the highest
#: peak within 150 m, which erosion lowers.
#:
#: ``shift`` is the median move, as a share of the value where ``relative``
#: (a coastline gains 72% of its complexity at the finer grid, because it
#: has more cells to wander between) and as an amount otherwise. ``spread``
#: is the 84th percentile of the rest of the move: about one standard
#: deviation, without letting a measure that seldom moves -- a continent
#: count, which moves by one in one seed in six -- claim that it never does.
CARD_TO_BUILD_DRIFT = {
    "coast_complexity": (True, 0.715, 0.287),
    "coastline_thousand_km": (True, 0.715, 0.287),
    "island_count": (True, -0.096, 0.283),
    "land_component_count": (True, -0.081, 0.26),
    "highest_peak_m": (True, 0.03, 0.047),
    "major_continent_count": (False, 0.0, 1.0),
    "largest_land_share": (False, -0.001, 0.069),
    "second_land_share": (False, -0.001, 0.038),
    "twin_mass_ratio": (False, -0.001, 0.143),
    "primary_separation_deg": (False, 0.0, 24.3),
    "inland_sea_area_mkm2": (False, -0.27, 5.0),
    "inland_sea_share": (False, -0.0006, 0.0109),
    "shallow_sea_share": (False, 0.011, 0.017),
    "high_latitude_land_share": (False, 0.005, 0.018),
    "polar_land_share": (False, 0.0, 0.010),
    "tropical_land_share": (False, -0.010, 0.022),
    "deepest_trench_m": (False, -399.0, 386.0),
    # 2026-10-15: 216 cards of the nine geographies against the same seeds'
    # land at 720 x 360 (Sketch and Quick builds alike), and 24 rifted cards
    # against their Quick builds, whose grabens read alike on average but
    # closer together (correlation 0.72: a shallow card builds deeper).
    "land_pair_compactness": (False, -0.003, 0.022),
    "rift_valley_depth_m": (False, -23.0, 230.0),
    # 2026-12-07: 144 cards of the nine geographies' starter briefs against
    # the same seeds at 720 x 360. Without a row these four were left out of
    # the margin, so a card passing or missing "graded continent sizes" or
    # "most land in the north" ranked as if it had not been asked. The size
    # ratio jumps when a small continent crosses the size line, hence the
    # wide relative spread.
    "continent_size_ratio": (True, 0.0, 0.441),
    "northern_land_share": (False, 0.0, 0.009),
    "north_pole_land_share": (False, 0.0, 0.021),
    "south_pole_land_share": (False, 0.0, 0.023),
    # Solved to its target, so it does not move; the floor keeps it finite.
    "land_fraction": (False, 0.0, 0.002),
    "land_area_mkm2": (False, 0.0, 0.05),
}
#: The least a relative spread is taken to be, near a value of nothing.
_DRIFT_FLOOR = {"coast_complexity": 1.0, "coastline_thousand_km": 10.0,
                "island_count": 1.0, "land_component_count": 1.0,
                "highest_peak_m": 100.0, "continent_size_ratio": 0.5}


def _build_margin(metric: Any, raw: float, low: Any, high: Any,
                  scale: float) -> float | None:
    """How safely a measured check holds at the build, in drifts.

    The distance from the value the Quick build is expected to measure to
    the check's nearest bound, over how far that measurement typically
    moves card to build (:data:`CARD_TO_BUILD_DRIFT`). Positive when the
    build should pass, negative when it should fail; None for a measure
    whose drift is not known. A count passes at its bound, so its bound
    is taken half a step outside it.
    """
    drift = CARD_TO_BUILD_DRIFT.get(metric)
    if drift is None or (low is None and high is None) or not math.isfinite(raw):
        return None
    relative, shift, spread = drift
    if relative:
        expected = raw * (1.0 + shift)
        sigma = max(abs(raw) * spread, _DRIFT_FLOOR.get(metric, 1e-3))
    else:
        expected, sigma = raw + shift, spread
    half = 0.5 if metric in COUNT_METRICS else 0.0
    edges = []
    if low is not None:
        edges.append(expected - (low / scale - half))
    if high is not None:
        edges.append(high / scale + half - expected)
    return min(edges) / sigma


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
    inside = (low is None or value >= low) and (high is None or value <= high)
    check.update(value=round(float(value), 3),
                 passed=not inside if check.get("outside") else inside)
    margin = _build_margin(check["metric"], float(raw), low, high, scale)
    if margin is not None and check.get("outside"):
        margin = -margin
    if margin is not None:
        # Read once by _contract and never kept on the check.
        check["_margin"] = margin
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
#:
#: Every geography has its own rows, calibrated 2026-10-11 on the search's
#: own previews: 48 seeds of each shape's starter brief at 240 x 120, the
#: card's grid. A must-have is a measure that holds still from card to build
#: (:data:`CARD_TO_BUILD_DRIFT`), set so about nine in ten of the shape's own
#: worlds pass it and the shapes it is not are mostly turned away; a measure
#: that moves a lot is only a preference. Before this, the four newer
#: geographies borrowed balanced's rows and failed them: seven of twelve
#: rifted cards scored a 0% miss against "three to seven continents". Each
#: comment gives the share of the shape's own worlds that pass every row,
#: then the other shapes'.
_TOPOLOGY_ROWS = {
    # 90% of pangaea worlds; rifted 90%, every other shape 21% or less.
    "pangaea": [
        ("Land in the great continent", "largest_land_share", 100, 85, None, True, "%"),
        ("Major continents", "major_continent_count", 1, None, 2, True, ""),
    ],
    # 83%; balanced 71%: island-rich worlds are common, a shattered one is not.
    "archipelago": [
        ("Largest landmass share", "largest_land_share", 100, None, 55, True, "%"),
        ("Substantial islands", "island_count", 1, 12, None, True, ""),
    ],
    # The enclosed sea was a must-have of 0.35 M km², which every world of
    # every shape has (a balanced world's tenth percentile is 1.8). At 3 M km²
    # it is the inner sea 94% of these worlds have and 33% of archipelagos;
    # but it is the least steady measure there is -- a channel the finer
    # grid opens or closes moves 5 M km² in one seed in six -- so it is a
    # preference. 75% pass both rows.
    "inland_sea": [
        ("Enclosed sea area", "inland_sea_area_mkm2", 1, 3, None, False, "M km²"),
        ("Dominant containing landmass", "largest_land_share", 100, 45, None, False, "%"),
    ],
    # 83% of 48 twin cards and of 24 Sketch builds (2026-10-15);
    # inland sea 33% (its three assemblies often weld into two opposite
    # masses that are twins in all but name), every other shape 8% or less.
    # Two continents of at least 2 M km² and a second at 52% of the first
    # passed 56%: the generator always lays its two assemblies 151-179°
    # apart, but a loner craton or a split assembly makes a third or ninth
    # "continent", and one assembly is often twice the other.
    "twin_hemispheres": [
        ("Great landmasses on opposite sides", "primary_separation_deg", 1, 130, None, True, "°"),
        ("Land in the second great landmass", "second_land_share", 100, 20, None, True, "%"),
        ("Land gathered round two centres", "land_pair_compactness", 100, 78, None, True, "%"),
    ],
    # 92% of rifted cards (two miss the great continent, two the rifts) and
    # 96% of their Sketch builds; no world of another shape passes both, on
    # cards or builds. A dominant continent and enclosed seas were all this
    # asked before, and 88% of pangaeas had both. What a rifted world has and
    # a pangaea has not is its rifts' grabens. Under every planet and every
    # Land and Mountains choice a pangaea's rifts sat at most 85 m below
    # their flanks on 16 seeds' cards, and no build of another shape more than
    # 137 m; a rifted world's sat 109-913 m on its cards and 408-900 m built.
    # Flat land and a young violent planet read shallowest: three of sixteen
    # seeds under 150 m, against one or two under any other choice
    # (2026-10-15).
    "rifted": [
        ("Land in a dominant continent", "largest_land_share", 100, 85, None, True, "%"),
        ("Rift valleys sunk below their flanks", "rift_valley_depth_m", 1, 150, None, True, " m"),
    ],
    # 96%; archipelago and fjordland 21%, every other geography none. Sea
    # shallower than 200 m against the land's own area: a drowned world's
    # flooded continental crust (median 38%; a balanced world's 23%).
    "drowned": [
        ("Shallow seas, against the land's area", "shallow_sea_share", 100, 30, None, True, "%"),
    ],
    # 94%; archipelago 21%, drowned 15%, every other shape 8% or less. Its
    # high-latitude land (median 16%) is a balanced world's (14%), so the
    # coast is the promise, not where it sits.
    "fjordland": [
        ("Coast complexity", "coast_complexity", 1, 48, None, True, ""),
        ("Island chains", "island_count", 1, 40, None, False, ""),
    ],
    # 88%; twin hemispheres 40%, drowned 38%, every other geography 33% or
    # less (Lush and warm, a planet chosen as the land shape, 65%).
    "equatorial_belt": [
        ("Land inside the tropics", "tropical_land_share", 100, 45, None, True, "%"),
        ("Land past 55°, where the belt leaves open ocean", "high_latitude_land_share", 100, None, 12, True, "%"),
    ],
    # 90%; a planet preset chosen as the land shape 75-90% (_land_rows).
    "balanced": [
        ("Major continent variety", "major_continent_count", 1, 3, 7, False, ""),
        ("No overwhelming landmass", "largest_land_share", 100, None, 82, False, "%"),
    ],
}

#: What only the plate boundaries show: measured for a land shape whose
#: rows read it, since the distance field it needs is a few percent of a
#: card's time and seconds on a full world.
BOUNDARY_METRICS = frozenset(("rift_valley_depth_m",))


def reads_plate_boundaries(archetype: Any) -> bool:
    """Whether a land shape's checks measure what the plate boundaries show."""
    return any(row[1] in BOUNDARY_METRICS
               for row in _TOPOLOGY_ROWS.get(archetype, ()))


#: What a planet promises about its land, checked when that planet is
#: chosen: (label, metric, scale, low, high, hard, unit, needs_reach).
#: ``needs_reach`` is how far poleward the land must be able to sit for the
#: row to be a must-have (:func:`_planet_rows`).
#:
#: Calibrated on 24 seeds of every geography under every planet (2,160
#: previews). An Ice age needs ground for its ice sheets: 92-100% of its
#: worlds pass on five geographies and 71% on inland sea, twin hemispheres
#: and drowned, against 8-25% of Lush and warm worlds on archipelago and
#: balanced land. A Lush and warm planet needs land in the tropics: 79-100%
#: of its worlds pass. Both checks were land-shape rows until Ice age and
#: Lush and warm became planets, and went unasked from then.
#:
#: The other planets promise nothing a seed decides: climate, orbit or tides,
#: which a structural preview does not simulate, or a setting every seed
#: obeys alike -- a greenhouse ocean's land is solved to its target, a thin
#: cold world's radius is set, a young violent world's peaks reach 16 km on
#: every seed. A tilted world's forced craton latitude already lets its land
#: reach the poles, and its seeds' high-latitude land is an Earth-like
#: planet's.
_PLANET_ROWS = {
    "glaciated": [
        ("High-latitude land for ice sheets", "high_latitude_land_share", 100, 8, None, True, "%", 30.0),
    ],
    "tropical": [
        ("Land inside the tropics", "tropical_land_share", 100, 35, None, True, "%", None),
    ],
}


#: The Land coverage bands with no world ocean (brief.LAND_BANDS): "inland"
#: keeps its water in enclosed seas, "dry" has none at all.
NO_OCEAN_BANDS = ("inland", "dry")

#: What a land shape measures about land divided by a world ocean. With no
#: world ocean the land is one mass, and these are the Land choice's answer,
#: not the seed's: on 8 seeds of every geography's starter brief under each
#: band (144 previews at 240 x 120, 2026-10-12) every world had one major
#: continent, the largest landmass held 98.6-100% of the land, the second
#: 0.3% at most, and the two largest sat 0° apart. Islands are islets in
#: the inland seas (none on a dry world, 0-10 on an inland one, 12-32 on a
#: fjordland). Balanced's "three to seven continents" and "no landmass over
#: 82%" failed all 16 of its worlds, as every archipelago and
#: twin-hemisphere row failed its 16; the rows a one-mass world passes
#: (pangaea's, rifted's great continent) pass whatever the seed. One mass
#: split between two centres is not two lands, so how closely it gathers
#: round them is left out with the rest.
ONE_MASS_METRICS = frozenset((
    "major_continent_count", "land_component_count", "island_count",
    "largest_land_share", "second_land_share", "twin_mass_ratio",
    "primary_separation_deg", "land_pair_compactness"))
#: What a land shape measures of the land against the open ocean around it:
#: the shelf seas against the land's area, the coast against the land's
#: size, where the land sits by latitude. With 86% of the surface land or
#: more, the land sits at every latitude and has little coast for its size:
#: a drowned world's shallow seas measured 0-3.4% of its land (it asks for
#: 30%), a fjordland's coast 0-34 (48), an equatorial belt's land in the
#: tropics 41-46% and past 55° 11-18% (45% and 12%: one inland belt in
#: eight passed each; the whole globe's shares are 41% and 18%).
OPEN_OCEAN_METRICS = frozenset((
    "shallow_sea_share", "coast_complexity", "coastline_thousand_km",
    "tropical_land_share", "high_latitude_land_share", "polar_land_share"))
#: The seas an inland world keeps and a dry one does not: 4-42 M km² of
#: enclosed sea on every inland world, so the inland-sea shape's enclosed
#: sea still means something there, and nothing on a dry one.
SEA_METRICS = frozenset(("inland_sea_area_mkm2", "inland_sea_share"))
#: What a dry world's drained sea floor confounds.
#: A rift there opens beside the dry ocean basins, whose floors sit in its
#: flanks: on 16 seeds a dry rifted world's valleys read 44-332 m below them
#: (an inland one's 520 m or more, a pangaea's at most 85), so the check
#: failed half of them for the basins, not the rifts.
DRY_FLOOR_METRICS = frozenset(("rift_valley_depth_m",))
#: The land shape's rows each band leaves out, by what they measure. Only
#: the land shape's own rows: a planet's rows ask where the land sits, which
#: a world that is all land answers (an Ice age's high-latitude land, a lush
#: planet's tropics), and an author's rules are the author's words, kept and
#: measured, with a message when the Land choice rules them out
#: (:func:`ruled_out_without_ocean`).
LEFT_OUT_WITHOUT_OCEAN = {
    "inland": ONE_MASS_METRICS | OPEN_OCEAN_METRICS,
    "dry": ONE_MASS_METRICS | OPEN_OCEAN_METRICS | SEA_METRICS | DRY_FLOOR_METRICS,
}
#: Why, in the words "What the search checks" and Choose print.
LEFT_OUT_REASONS = {
    "inland": ("No world ocean: the land is one mass around its inland seas, "
               "so the land shape's checks that count continents or islands, "
               "or measure the land against an open ocean, are left out."),
    "dry": ("No world ocean: the land is one mass with no sea at all, so the "
            "land shape's checks that count continents or islands, or "
            "measure the land against a sea or its drained floor, are left out."),
}
#: What a world of each band measures whatever its seed, for the figures
#: its Land choice decides (the measurements above): an author's rule that
#: fails here fails on every candidate. An inland world's islets and coast
#: vary with the seed, so they are not given.
NO_OCEAN_WORLD = {
    "inland": {"major_continent_count": 1, "largest_land_share": 1.0,
               "second_land_share": 0.0, "twin_mass_ratio": 0.0,
               "primary_separation_deg": 0.0},
    "dry": {"major_continent_count": 1, "land_component_count": 1,
            "island_count": 0, "largest_land_share": 1.0,
            "second_land_share": 0.0, "twin_mass_ratio": 0.0,
            "primary_separation_deg": 0.0, "inland_sea_area_mkm2": 0.0,
            "inland_sea_share": 0.0, "shallow_sea_share": 0.0,
            "coast_complexity": 0.0, "coastline_thousand_km": 0.0},
}


def _land_target(config: Any) -> float | None:
    value = (config.get("target_land_fraction") if isinstance(config, Mapping)
             else getattr(config, "target_land_fraction", None))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and 0 <= value <= 1 else None


def no_ocean_band(brief: Any, effective_config: Any = None) -> str | None:
    """The brief's Land coverage band when it leaves no world ocean, else None."""
    from .brief import _land_band
    if effective_config is not None:
        from .tectonics import DRY_WORLD_LAND_FRACTION
        value = _land_target(effective_config)
        if value is None:
            return None
        return "dry" if value >= DRY_WORLD_LAND_FRACTION else "inland" if value >= .86 else None
    topology = (brief or {}).get("topology") if isinstance(brief, dict) else None
    band = _land_band((topology or {}).get("land_fraction"))
    return band if band in NO_OCEAN_BANDS else None


def observed_no_ocean_band(metrics: Mapping[str, Any], effective_config: Any = None) -> str | None:
    """Use saved land evidence, never the requested land share, for applicability.

    All saved land proves no sea. Inland applicability requires the generated
    world's recorded inland target plus compatible actual observations. High
    land coverage alone is not a hydrological classification of its water.
    """
    fraction = metrics.get("land_fraction")
    if (isinstance(fraction, bool) or not isinstance(fraction, (int, float))
            or not math.isfinite(fraction) or not 0 <= fraction <= 1. + 1e-12):
        return None
    if fraction >= 1.0 - 1e-12:
        return "dry"
    largest = metrics.get("largest_land_share")
    if (no_ocean_band({}, effective_config) == "inland"
            and fraction >= .86 and metrics.get("major_continent_count") == 1
            and not isinstance(largest, bool) and isinstance(largest, (int, float))
            and math.isfinite(largest) and .98 <= largest <= 1. + 1e-12):
        return "inland"
    return None


def ruled_out_without_ocean(rule: Any, mode: str, band: str | None) -> bool:
    """Whether an author's rule fails on every world of a band with no ocean.

    The rule is measured against what such a world always measures
    (:data:`NO_OCEAN_WORLD`); a rule about anything else is not decided by
    the band, and is not ruled out.
    """
    world = NO_OCEAN_WORLD.get(band or "")
    if not world:
        return False
    return _author_check(rule, mode, world)["passed"] is False


def _planet_of_preset(archetype: str) -> str | None:
    """The planet profile a planet preset chosen as the land shape stands for."""
    from .planet_classes import PLANET_PROFILES
    return next((entry["profile_id"] for entry in PLANET_PROFILES
                 if entry["preset"] == archetype), None)


def _land_rows(archetype: str, no_ocean: str | None = None) -> list:
    """The land shape's rows. A planet preset chosen as the land shape (a
    brief from before the planet was its own choice) changes the planet, not
    the land's arrangement: its land is the Earth-like geography's, and its
    previews pass that geography's rows as often as a balanced world's do
    (75-90% against 90%), so it keeps them, under its own name.

    ``no_ocean`` is a Land coverage band with no world ocean: the rows that
    need one are left out (:data:`LEFT_OUT_WITHOUT_OCEAN`).
    """
    rows = _TOPOLOGY_ROWS.get(archetype, _TOPOLOGY_ROWS["balanced"])
    left_out = LEFT_OUT_WITHOUT_OCEAN.get(no_ocean or "")
    return [row for row in rows if row[1] not in left_out] if left_out else rows


def _craton_reach(archetype: str, planet_profile: str | None) -> float:
    """How far poleward this geography lets the land's cratons sit, in degrees.

    The geography owns the field; a planet that does not lose it to the
    geography (or forces it, as a tilted world does) sets it instead.
    """
    from .config import CONFIG
    from .planet_classes import FORCED_FIELDS, planet_profile as profile_entry
    from .presets import PRESETS
    field = "craton_max_latitude_deg"
    geography = (PRESETS.get(archetype) or {}).get("config", {})
    planet = {}
    if planet_profile:
        try:
            preset = profile_entry(planet_profile)["preset"]
        except ValueError:
            preset = None
        planet = (PRESETS.get(preset) or {}).get("config", {}) if preset else {}
    if field in planet and (field not in geography
                            or field in FORCED_FIELDS.get(planet_profile, {})):
        return float(planet[field])
    return float(geography.get(field, getattr(CONFIG, field)))


def _planet_rows(archetype: str, planet_profile: str | None,
                 land_rows: list) -> list:
    """The chosen planet's rows, as (row, profile) pairs.

    A row the land shape already asks for at least as strictly and as
    firmly is left out.
    A row that needs land at high latitude is only a preference on a
    geography that keeps every craton inside the tropics: an Ice age over an
    Equatorial belt has nowhere to grow its ice sheets, and a must-have
    would fail every seed rather than choose between them.
    """
    rows = []
    for row in _PLANET_ROWS.get(planet_profile or "", ()):
        label, metric, scale, low, high, hard, unit, needs_reach = row
        if any(other[1] == metric and (other[5] or not hard)
               and (low is None or (other[3] is not None and other[3] >= low))
               and (high is None or (other[4] is not None and other[4] <= high))
               for other in land_rows):
            continue
        if needs_reach is not None and _craton_reach(archetype, planet_profile) < needs_reach:
            hard = False
        rows.append(((label, metric, scale, low, high, hard, unit), planet_profile))
    return rows


def _planet_checks_for(archetype: str, planet_profile: str | None,
                       no_ocean: str | None = None) -> list:
    """Every planet row that applies, as (row, profile) pairs: the chosen
    planet's, and a planet preset's own when one is chosen as the land.
    A land row left out for want of an ocean no longer stands in for one."""
    land = _land_rows(archetype, no_ocean)
    rows, planets = [], []
    for profile in (_planet_of_preset(archetype), planet_profile):
        if profile and profile not in planets:
            planets.append(profile)
            rows += _planet_rows(archetype, profile, land)
    return rows


def _topology_checks(archetype: str, metrics: Any = None,
                     authored_count: bool = False,
                     planet_profile: str | None = None,
                     no_ocean: str | None = None) -> List[Dict[str, Any]]:
    """The land shape's own checks, then the planet's.

    ``planet_profile`` is the planet the author chose (generation_inputs);
    a planet preset chosen as the land shape brings its own planet too.
    ``no_ocean`` is the brief's Land coverage band when it has no world
    ocean, which leaves out the land shape's rows that need one.
    """
    rows = ([(row, None) for row in _land_rows(archetype, no_ocean)]
            + _planet_checks_for(archetype, planet_profile, no_ocean))
    checks = []
    for (label, metric, scale, low, high, hard, unit), profile in rows:
        # A silhouette's own continent count is its default, not the
        # author's word. Asked for thirty, a balanced world's "three to
        # seven" would mark every seed that has thirty as only a near match.
        if authored_count and label in _SILHOUETTE_COUNT_CHECKS:
            continue
        identity = f"planet {profile}: {label}" if profile else f"{archetype}: {label}"
        check = _new_check("topology", "must" if hard else "prefer", hard, label,
                           identity, metric=metric, low=low, high=high, unit=unit)
        checks.append(_measure(check, metrics, scale))
    return checks


def topology_check_specs(archetype: str, planet_profile: str | None = None
                         ) -> List[Dict[str, Any]]:
    """Describe the same checks search evaluates, without inventing observations."""
    return _topology_checks(archetype, planet_profile=planet_profile)


def _authored_continent_count(brief: Dict[str, Any]) -> bool:
    return any(continent_band(rule) is not None
               for mode in ("must_have", "prefer")
               for rule in brief.get(mode, []) or [])


#: A must-have's margin counts this many times a preference's.
MUST_MARGIN_WEIGHT = 2.0
#: A check this many drifts clear of its bound is as safe as one can be.
SAFE_MARGIN_DRIFTS = 2.0


def _margin(checks: List[Dict[str, Any]]) -> float:
    """How safely a candidate's checks hold at the build, -1 to 1.

    Each measured check's margin (:func:`_build_margin`), capped at
    :data:`SAFE_MARGIN_DRIFTS` either way and scaled to one, averaged with a
    must-have weighing :data:`MUST_MARGIN_WEIGHT` times a preference. A
    continent count is ranked by how far it misses instead (search._quality).
    """
    total = weight_sum = 0.0
    for check in checks:
        margin = check.pop("_margin", None)
        if margin is None or not check["scored"]:
            continue
        weight = MUST_MARGIN_WEIGHT if check["hard"] else check.get("weight", 1.0)
        total += weight * max(-1.0, min(1.0, margin / SAFE_MARGIN_DRIFTS))
        weight_sum += weight
    return round(total / weight_sum, 4) if weight_sum else 0.0


def _contract(checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Pass, status and score of a list of measured checks.

    ``build_margin`` is how safely they hold at the build (:func:`_margin`):
    the search ranks by it, and nothing shows it.
    """
    scored = [item for item in checks if item["scored"]]
    review = [item for item in checks if not item["scored"]]
    passed = all(item["passed"] for item in scored if item["hard"])
    # Nothing measured is nothing missed: a land shape whose checks all need
    # a world ocean has none on a brief without one (LEFT_OUT_WITHOUT_OCEAN).
    weighted = (sum((1.0 if item["passed"] else 0.0) * item.get("weight", 1.0) for item in scored)
                / sum(item.get("weight", 1.0) for item in scored)
                if scored else 1.0)
    return {
        "passed": passed,
        "fully_evaluated": not review,
        "review_required_count": len(review),
        "status": ("match" if passed and weighted == 1 and not review
                   else "review" if passed and review
                   else "near" if weighted >= 0.5 else "miss"),
        "score": round(weighted * 100, 1),
        "build_margin": _margin(checks),
        "checks": _unique_ids(checks),
    }


def evaluate_topology(archetype: str, metrics: Dict[str, Any],
                      planet_profile: str | None = None) -> Dict[str, Any]:
    """Evaluate the measurable promise made by a topology archetype."""
    return {"archetype": archetype, **_contract(_topology_checks(
        archetype, metrics, planet_profile=planet_profile))}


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
#: Why a ceiling on how broken a coast is is left to the author too. A
#: coastline reads about 70% more complex at the detail a world is built at
#: than on its card (384 seeds, 240x120 against 720x360, 2026-10-11), so a
#: card under the ceiling builds over it: "Avoid: broken coast" (at most 29)
#: passed 47 of 48 shown cards whose builds then failed. A floor -- a broken
#: coast wanted -- only grows at the build, so it is still counted.
COAST_CEILING_UNMEASURED = (
    "The candidate search can't promise a coast stays this unbroken: a "
    "coastline reads far more broken at the detail a world is built at than "
    "on its card.")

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
    # 3 M km², as the Inland sea shape asks: every world encloses 0.35 M km²
    # somewhere, so the old floor asked for nothing.
    (("inner sea", "inland sea", "enclosed sea", "landlocked sea"),
     ("inland_sea_area_mkm2", 3.0, None, "M km²"), False),
    (("many islands", "island chain", "archipelago", "scattered islands"),
     ("island_count", 12, None, ""), False),
    # Between a few and many: what one candidate in three holds.
    (("some islands", "a scattering of islands", "a moderate number of islands"),
     ("island_count", 4, 12, ""), False),
    # The size ranks of the major continents (``continent_size_ratio``).
    (("graded continent sizes", "continents of different sizes",
      "large and small continents", "unequal continents"),
     ("continent_size_ratio", 2.0, None, "×"), False),
    (("even continent sizes", "continents of similar size",
      "evenly sized continents", "similar sized continents"),
     ("continent_size_ratio", None, 1.5, "×"), False),
    # Land by hemisphere, and what lies at each pole. Before "polar land",
    # which "south polar land" also contains.
    (("northern land majority", "most land in the north",
      "land mostly in the north", "northern majority"),
     ("northern_land_share", 0.55, None, ""), False),
    (("southern land majority", "most land in the south",
      "land mostly in the south", "southern majority"),
     ("northern_land_share", None, 0.45, ""), False),
    (("land in both hemispheres", "balanced hemispheres"),
     ("northern_land_share", 0.42, 0.58, ""), False),
    (("land at the north pole", "north polar land", "north polar continent",
      "north pole is land"),
     ("north_pole_land_share", 0.5, None, ""), False),
    (("sea at the north pole", "north polar sea", "north polar ocean",
      "north pole is ocean", "north pole is sea"),
     ("north_pole_land_share", None, 0.1, ""), False),
    (("land at the south pole", "south polar land", "south polar continent",
      "south pole is land"),
     ("south_pole_land_share", 0.5, None, ""), False),
    (("sea at the south pole", "south polar sea", "south polar ocean",
      "south pole is ocean", "south pole is sea"),
     ("south_pole_land_share", None, 0.1, ""), False),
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


def _unweighted_author_check(rule: Any, mode: str, metrics: Any = None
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
    if not (isinstance(rule, dict) and rule.get("metric")):
        from .metric_requests import parse_request
        numeric = parse_request(text)
        if numeric is not None:
            rule = numeric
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
        # Structured rules keep fractions in storage, just as older API rules
        # did. Present shares consistently with phrase and topology checks.
        scale = 100 if metric in SHARE_METRICS else 1
        if scale == 100:
            check.update(low=low * 100 if low is not None else None,
                         high=high * 100 if high is not None else None, unit='%')
            check['target'] = _range_target(check['low'], check['high'], '%')
        if mode == "avoid":
            # Avoiding a range is passing outside it: "Avoid peak at most
            # 3000 m" passes on a 4000 m peak, not on a 2000 m one.
            check.update(outside=True, target="not " + check["target"])
        return _measure(check, metrics, scale)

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
    if metric == "coast_complexity" and high is not None:
        return _new_check("unread", mode, hard, unread_label, identity,
                          unmeasured=COAST_CEILING_UNMEASURED)
    check = _new_check("range", mode, hard, label, identity, metric=metric,
                       low=low, high=high, unit=unit)
    return _measure(check, metrics, scale)


def _with_rule_weight(check: Dict[str, Any], rule: Any, mode: str) -> Dict[str, Any]:
    weight = rule.get("weight", 1) if isinstance(rule, dict) else 1
    if (mode == "prefer" and not isinstance(weight, bool)
            and isinstance(weight, (int, float)) and math.isfinite(weight)
            and 1 < weight <= 10):
        check["weight"] = weight
    return check


def _author_check(rule: Any, mode: str, metrics: Any = None) -> Dict[str, Any]:
    return _with_rule_weight(_unweighted_author_check(rule, mode, metrics), rule, mode)


def author_rule_spec(rule: Any, mode: str) -> Dict[str, Any]:
    """Describe a check before search, without pretending to measure a world."""
    return _author_check(rule, mode)


def _author_checks(brief: Dict[str, Any], metrics: Any = None
                   ) -> List[Dict[str, Any]]:
    # A rule that names a climate in a place, and every climate the brief
    # places, is measured on the zone itself (world/climate_zones.py).
    from .climate_zones import zone_checks
    by_rule, placed = zone_checks(brief, metrics)
    checks = []
    for key, mode in _BRIEF_MODES:
        for index, rule in enumerate(brief.get(key, []) or []):
            if (key, index) not in by_rule:
                checks.append(_author_check(rule, mode, metrics))
            elif by_rule[(key, index)] is not None:
                checks.append(_with_rule_weight(by_rule[(key, index)], rule, mode))
    return checks + placed


def _profile(planet_profile: Any) -> str | None:
    """The planet the checks are for: None for an Earth-like planet."""
    return (planet_profile if isinstance(planet_profile, str) and planet_profile
            and planet_profile != "earthlike" else None)


def _left_out(archetype: str, no_ocean: str | None,
              authored_count: bool) -> Dict[str, Any] | None:
    """The land shape's checks a brief with no world ocean leaves out, and
    why, for "What the search checks" on Describe and the checks on Choose.
    None when the brief has an ocean or nothing was left out."""
    if not no_ocean:
        return None
    kept = set(_land_rows(archetype, no_ocean))
    labels = []
    for row in _land_rows(archetype):
        label, _metric, _scale, low, high, _hard, unit = row
        # An authored count already set the shape's own count aside.
        if row in kept or (authored_count and label in _SILHOUETTE_COUNT_CHECKS):
            continue
        labels.append(f"{label} ({_range_target(low, high, unit)})")
    if not labels:
        return None
    return {"band": no_ocean, "reason": LEFT_OUT_REASONS[no_ocean],
            "labels": labels}


def describe_brief_contract(brief: Dict[str, Any],
                            planet_profile: str | None = None, *,
                            effective_config: Any = None) -> Dict[str, Any]:
    """The checks a search will make, before any world is measured.

    ``planet_profile`` is the planet the author chose; its own checks join
    the land shape's (:func:`_topology_checks`). A brief whose Land coverage
    leaves no world ocean leaves out the land shape's checks that need one,
    and ``left_out`` says which and why.
    """
    archetype = (brief.get("topology") or {}).get("archetype", "balanced")
    no_ocean = no_ocean_band(brief, effective_config)
    authored_count = _authored_continent_count(brief)
    topology = _topology_checks(archetype, authored_count=authored_count,
                                planet_profile=_profile(planet_profile),
                                no_ocean=no_ocean)
    planet_checked = bool(_planet_checks_for(archetype, _profile(planet_profile),
                                             no_ocean))
    land_checked = any(not (authored_count and row[0] in _SILHOUETTE_COUNT_CHECKS)
                       for row in _land_rows(archetype, no_ocean))
    checks = _author_checks(brief)
    _unique_ids(topology + checks)
    counts = {(check["low"], check["high"]) for check in checks
              if check["mode"] == "must" and check["kind"] == "count"}
    avoided = {(check["low"], check["high"]) for check in checks
               if check["mode"] == "avoid" and check["kind"] == "count"}
    conflicts = []
    if len(counts) > 1 and max(low for low, _ in counts) > min(high for _, high in counts):
        conflicts.append("Different exact continent counts cannot all be must-haves. Keep one count.")
    if counts & avoided:
        conflicts.append("The same continent count is required and avoided. Choose which rule to keep.")
    conflicts.extend(_range_conflicts(checks, brief))
    from .climate_zones import zone_conflicts
    conflicts.extend(zone_conflicts(brief))
    promised = " and ".join(word for word, asked in (
        ("land shape", land_checked), ("planet", planet_checked)) if asked)
    return {"checks": checks, "topology_checks": topology, "conflicts": conflicts,
            "check_schema": CHECK_SCHEMA_VERSION,
            # What "islands" counts, so a candidate card can say it.
            "island_definition": ISLAND_DEFINITION,
            "left_out": _left_out(archetype, no_ocean, authored_count),
            "note": ((f"The search also checks each world has the {promised} "
                      "you picked. " if promised else "")
                     + "Climate and story details it can't measure are left "
                     "for you to judge.")}


def _range_conflicts(checks, brief):
    """Contradictory author bounds stop search rather than wasting its budget."""
    from .brief_limits import metric_ranges
    offered = {row["id"]: row for row in metric_ranges()}
    conflicts = []
    for key, _mode in _BRIEF_MODES:
        for rule in brief.get(key, []) or []:
            if (not isinstance(rule, dict) or not isinstance(rule.get('metric'), str)
                    or rule['metric'] not in SCALAR_METRICS):
                continue
            low, high = rule.get('min'), rule.get('max')
            if ((low is None and high is None)
                    or any(value is not None and (type(value) not in (int, float)
                            or not math.isfinite(value)) for value in (low, high))):
                conflicts.append(f"{rule.get('label') or rule['metric']}: enter at least one finite numeric bound.")
            elif low is not None and high is not None and low > high:
                conflicts.append(f"{rule.get('label') or rule['metric']}: the minimum exceeds the maximum.")
            elif rule['metric'] in offered:
                # The bounds the Limits controls offer, for rules from any
                # source (a recipe, the API), not only the page.
                spec = offered[rule['metric']]
                scale = 100 if spec['percent'] else 1
                if any(value is not None and (not spec['min'] <= value * scale <= spec['max']
                                              or (spec['integer'] and not float(value).is_integer()))
                       for value in (low, high)):
                    unit = f" {spec['unit']}" if spec['unit'] else ''
                    conflicts.append(f"{rule.get('label') or spec['label']}: use {spec['min']:g}–{spec['max']:g}{unit}"
                                     f"{', in whole numbers' if spec['integer'] else ''}.")
    grouped = {}
    for check in checks:
        if check.get('scored') and check.get('hard') and check['kind'] in ('range', 'count'):
            # Unit text is a presentation label; every check of a metric uses
            # its native scale, even when an older rule spells that label differently.
            grouped.setdefault(check['metric'], []).append(check)
    for metric, rows in grouped.items():
        required = [row for row in rows if not (row['kind'] == 'count' and row['mode'] == 'avoid')
                    and not row.get('outside')]
        if not required:
            continue
        low = max((row['low'] for row in required if row['low'] is not None), default=-math.inf)
        high = min((row['high'] for row in required if row['high'] is not None), default=math.inf)
        if metric in COUNT_METRICS:
            low, high = max(0, math.ceil(low)) if math.isfinite(low) else 0, math.floor(high) if math.isfinite(high) else math.inf
        if low > high:
            # The existing count diagnostic above is more specific.
            if not all(row['kind'] == 'count' for row in required):
                conflicts.append(f"Required limits for {metric.replace('_', ' ')} do not overlap. Change or remove a bound.")
            continue
        if metric == 'major_continent_count':
            cursor = low
            for excluded in sorted((row for row in rows if row['kind'] == 'count' and row['mode'] == 'avoid'),
                                   key=lambda row: row['low']):
                if excluded['low'] > cursor:
                    break
                cursor = max(cursor, excluded['high'] + 1)
            if cursor > high and not any('same continent count' in text for text in conflicts):
                conflicts.append('The required continent range is entirely ruled out by Avoid. Change one of these checks.')
            continue
        # Avoided ranges rule values out; only when they cover every value
        # the required bounds leave is there nothing left to find.
        step = 1 if metric in COUNT_METRICS else 0
        cursor, reached = low, False
        for row in sorted((row for row in rows if row.get('outside')),
                          key=lambda row: -math.inf if row['low'] is None else row['low']):
            if (-math.inf if row['low'] is None else row['low']) > cursor:
                break
            end = math.inf if row['high'] is None else row['high']
            cursor, reached = max(cursor, end + step), True
        if reached and (cursor > high if step else cursor >= high):
            conflicts.append(f"Required limits for {metric.replace('_', ' ')} are entirely ruled out by Avoid. "
                             "Change one of these checks.")
    return conflicts


def saved_continent_checks(brief: Dict[str, Any], count: int) -> List[Dict[str, Any]]:
    """Recheck supported counts against the saved world's own landmasses."""
    checks = [{**_author_check(rule, mode, {"major_continent_count": count}),
               "basis": "saved_simulation", "method": SAVED_CONTINENT_METHOD}
              for key, mode in _BRIEF_MODES
              for rule in brief.get(key, []) or [] if continent_band(rule) is not None]
    return _unique_ids(checks)


def evaluate_brief_contract(brief: Dict[str, Any], metrics: Dict[str, Any],
                            planet_profile: str | None = None, *,
                            effective_config: Any = None,
                            measured_applicability: bool = False) -> Dict[str, Any]:
    """Combine the archetype promise with measurable author constraints.

    ``planet_profile`` is the planet the author chose. The search, the
    sharper preview on Choose and the saved world's re-check all pass it,
    so a planet's checks have one id in all three; the contract names it.
    """
    archetype = (brief.get("topology") or {}).get("archetype", "balanced")
    profile = _profile(planet_profile)
    no_ocean = (observed_no_ocean_band(metrics, effective_config) if measured_applicability
                else no_ocean_band(brief, effective_config))
    authored_count = _authored_continent_count(brief)
    checks = _topology_checks(archetype, metrics, authored_count=authored_count,
                              planet_profile=profile, no_ocean=no_ocean)
    checks += _author_checks(brief, metrics)
    return {"archetype": archetype, "planet_profile": profile, **_contract(checks),
            "left_out": _left_out(archetype, no_ocean, authored_count)}


def _avoid_text(avoid_rules: Any) -> str:
    return " ".join(
        str(rule.get("rule", "") if isinstance(rule, dict) else rule).lower()
        for rule in (avoid_rules or [])
    )


def story_affordances(metrics: Dict[str, Any], archetype: str = "balanced",
                      avoid_rules: Any = None, *,
                      planet_profile: str | None = None) -> List[str]:
    """Geographic possibilities and conditional planet scenarios, never canon.

    The ice-age lines follow an Ice age planet. Neither a structural preview
    nor its land shares observes ice or its history.
    """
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
    if planet_profile == "glaciated":
        if m["high_latitude_land_share"] >= 0.14:
            items.append("In the chosen ice-age scenario, ice sheets could divide high-latitude land into refuges and migration corridors.")
        if m["coast_complexity"] >= 24 and not avoid_maritime:
            items.append("If ice carved these coasts in the chosen ice-age scenario, fjords could shelter sea roads and complicate overland travel.")
        if m["island_count"] >= 8 and not avoid_islands and not avoid_maritime:
            items.append("If ice retreated in the chosen ice-age scenario, post-glacial islands could preserve relict cultures and contested stepping-stone routes.")
        if len(items) < 3:
            items.append("In the chosen ice-age scenario, advancing or retreating ice could displace settlement toward temperate refugia.")
        if len(items) < 3:
            items.append("If an ice front melted in the chosen ice-age scenario, meltwater corridors could seed young lakes, outwash plains, and travel routes.")
        return items[:3]
    if m["inland_sea_area_mkm2"] >= 3.0 and not avoid_maritime:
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
        items.append("Extensive polar land can create remote frontiers; its ice and seasons depend on the planet.")
    if m["tropical_land_share"] >= 0.38:
        items.append("A broad tropical belt can support ecological abundance and difficult interiors.")
    if not items:
        items.append("A balanced continental spread leaves the world's central conflict open to the author.")
    return items[:3]

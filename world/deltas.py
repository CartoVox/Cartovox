"""River deltas as the maps, the summary and the dossier read them.

The hydrology decides which mouths build a delta (``Hydrology.find_deltas``:
a big river, almost no gradient left, a load that can build on a shelf
shallow enough), and the build lays the largest out into the sea as new
ground with routed distributaries (world/delta_building.py). This module
never re-decides that. It reads those records and gives every reader the
same three things:

* the **record** saved in ``world_summary.json`` (``deltas``): where the mouth
  is, which river, how far the fan reaches, which way it faces, and the delta
  plain it spreads over;
* the **delta plain**: low ground (under ``PLAIN_MAX_ELEVATION_M``) joined to
  the mouth, within the fan's reach. It uses only the land, elevation and
  standing-water fields, so a fresh build, a story-only rebuild that resumes
  from the checkpoint and the dashboard's redraw from the archive all find the
  same cells;
* the **distributaries** the everyday sheets sketch where a delta was not
  built out (its fan is smaller than a cell): channels that leave the river
  at an apex upstream and fan out over the plain to the coast, bowed outward
  as the illustrated atlas bows them. They are drawn on land only and stop
  at the first water, so no ground is invented. A built delta's arms are
  river reaches and are drawn as rivers.

Nothing here writes a simulated field; the archive is untouched.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

#: The delta plain's ceiling, shared with the wetland model's delta plains.
PLAIN_MAX_ELEVATION_M = 25.0
#: How far upstream of the mouth the distributaries leave the river, as a share
#: of the fan's reach. The apex sits on the river's own channel, a little
#: short of the full reach so the arms leave the river where it has already
#: straightened across its plain (the Nile's apex, Cairo, is ~160 km inland).
APEX_SHARE = 0.7
#: A river this large splits into four distributaries rather than two.
FOUR_ARMS_DRAINAGE_KM2 = 1_500_000.0
#: Outward angles of the distributaries from the apex-to-mouth line, radians.
#: The same ±0.40 the illustrated atlas fans at, with an inner pair for the
#: biggest rivers.
TWO_ARMS = (-0.48, 0.48)
FOUR_ARMS = (-0.52, -0.26, 0.26, 0.52)
#: How far an end may miss its target angle, radians.
ARM_TOLERANCE = 0.22


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def _wrap_dx(dx: float, width: int) -> float:
    if dx > width / 2:
        dx -= width
    elif dx < -width / 2:
        dx += width
    return dx


def _km_per_cell(grid: Any, row: float) -> Tuple[float, float]:
    """(east, north) kilometres per cell at a row of ``grid``."""
    r = int(np.clip(int(math.floor(row)), 0, grid.h - 1))
    dlon = np.asarray(grid.dlon_km)
    kx = float(dlon[r, 0] if dlon.ndim == 2 else dlon)
    return max(kx, 1e-6), float(grid.dlat_km)


def _bearing_deg(grid: Any, row: int, dy: float, dx: float) -> float:
    """Compass bearing (0 north, 90 east) of an outward step in cells."""
    kx, ky = _km_per_cell(grid, row)
    east, north = dx * kx, -dy * ky
    return float(math.degrees(math.atan2(east, north)) % 360.0)


def apex_cell(grid: Any, path: Sequence[int], reach_km: float) -> Tuple[int, int]:
    """The river cell where the distributaries leave the main channel.

    Walks the channel upstream from its mouth until ``APEX_SHARE`` of the fan's
    reach is covered, and never past the river's source.
    """
    path = [int(p) for p in path]
    w = grid.w
    target = float(reach_km) * APEX_SHARE
    covered = 0.0
    y0, x0 = divmod(path[-1], w)
    apex = divmod(path[-2] if len(path) > 1 else path[-1], w)
    for k in range(len(path) - 2, -1, -1):
        y1, x1 = divmod(path[k], w)
        kx, ky = _km_per_cell(grid, (y0 + y1) / 2.0)
        covered += math.hypot(_wrap_dx(x1 - x0, w) * kx, (y1 - y0) * ky)
        apex = (y1, x1)
        y0, x0 = y1, x1
        if covered >= target:
            break
    return int(apex[0]), int(apex[1])


def sites(grid: Any, hydro: Any) -> List[Dict[str, Any]]:
    """The simulation's deltas, each joined to its river and apex.

    ``river_rank`` is the river's rank (world/river_courses.ranked, largest
    basin first), the rank every feature number is drawn from. A delta is
    built at a sea mouth, so its river is always the lowest stretch of a
    river that runs through lakes, named under its number.
    """
    deltas = list(getattr(hydro, "deltas", None) or [])
    if not deltas:
        return []
    from .river_courses import ranked, river_courses
    rivers = list(getattr(hydro, "rivers", None) or [])
    rank_of = {index: rank for rank, index in enumerate(ranked(rivers))}
    by_mouth = {}
    for index, river in enumerate(rivers):
        path = river.get("path")
        if path is None or len(path) < 2:
            continue
        by_mouth.setdefault(int(path[-1]), (rank_of[index], river))
    # A river reaching the sea a few cells below a lake has no traced river
    # at its mouth: its course runs on past the lake, under its number.
    for course in river_courses(hydro):
        members = course.get("members") or []
        if (course.get("terminal_kind") == "ocean" and members
                and 0 <= members[-1] < len(rivers)):
            by_mouth.setdefault(int(course["mouth"]), (rank_of[members[-1]], None))
    out = []
    for delta in deltas:
        row, col = int(delta["row"]), int(delta["col"])
        found = by_mouth.get(row * grid.w + col)
        rank, river = found if found is not None else (None, None)
        if delta.get("built") and delta.get("apex") is not None:
            # A built delta's apex is the old shore its fan grew from.
            apex = divmod(int(delta["apex"]), grid.w)
        elif river is not None:
            apex = apex_cell(grid, river["path"], float(delta["reach_km"]))
        else:
            # A mouth with no traced river: step inland against the bearing.
            kx, ky = _km_per_cell(grid, row)
            back = float(delta["reach_km"]) * APEX_SHARE
            norm = math.hypot(float(delta["dx"]) * kx, float(delta["dy"]) * ky) or 1.0
            apex = (int(round(row - float(delta["dy"]) * ky / norm * back / ky)),
                    int(round(col - float(delta["dx"]) * kx / norm * back / kx)) % grid.w)
        out.append({
            "row": row, "col": col,
            "dy": float(delta["dy"]), "dx": float(delta["dx"]),
            "drainage_km2": float(delta["drainage_km2"]),
            "reach_km": float(delta["reach_km"]),
            "apex_row": int(apex[0]), "apex_col": int(apex[1]),
            "river_rank": rank,
            "built": bool(delta.get("built")),
            "fan_area_km2": float(delta.get("fan_area_km2") or 0.0),
            "sediment_mt_yr": float(delta.get("sediment_mt_yr") or 0.0),
            "distributaries": int(delta.get("distributaries") or 0),
            "form": str(delta.get("form") or "river"),
        })
    return out


# ---------------------------------------------------------------------------
# The delta plain
# ---------------------------------------------------------------------------

def _window(grid: Any, row: int, col: int, reach_km: float):
    """Row and (wrapped) column indices of the box that holds a fan."""
    kx, ky = _km_per_cell(grid, row)
    ry = int(math.ceil(reach_km / ky)) + 1
    rx = min(int(math.ceil(reach_km / kx)) + 1, grid.w // 2 - 1)
    rows = np.arange(max(0, row - ry), min(grid.h, row + ry + 1))
    cols = np.arange(col - rx, col + rx + 1) % grid.w
    return rows, cols


def _distance_km(grid: Any, rows: np.ndarray, cols: np.ndarray,
                 row: int, col: int) -> np.ndarray:
    lat = np.radians(np.asarray(grid.lat_deg)[rows])[:, None]
    lon = np.radians(np.asarray(grid.lon_deg)[cols])[None, :]
    lat0 = math.radians(float(np.asarray(grid.lat_deg)[row]))
    lon0 = math.radians(float(np.asarray(grid.lon_deg)[col]))
    cos_angle = (np.sin(lat) * math.sin(lat0)
                 + np.cos(lat) * math.cos(lat0) * np.cos(lon - lon0))
    return float(grid.radius_km) * np.arccos(np.clip(cos_angle, -1.0, 1.0))


def _dilate8(mask: np.ndarray) -> np.ndarray:
    out = mask.copy()
    out[1:, :] |= mask[:-1, :]
    out[:-1, :] |= mask[1:, :]
    out[:, 1:] |= mask[:, :-1]
    out[:, :-1] |= mask[:, 1:]
    out[1:, 1:] |= mask[:-1, :-1]
    out[1:, :-1] |= mask[:-1, 1:]
    out[:-1, 1:] |= mask[1:, :-1]
    out[:-1, :-1] |= mask[1:, 1:]
    return out


def plain_labels(grid: Any, land: np.ndarray, elev: np.ndarray,
                 delta_sites: Sequence[Mapping[str, Any]], *,
                 lake: Optional[np.ndarray] = None,
                 salt_pan: Optional[np.ndarray] = None) -> np.ndarray:
    """Which delta's plain each cell is on: 0 for none, else index + 1.

    A plain is the low ground joined to the mouth: cells under
    ``PLAIN_MAX_ELEVATION_M``, within the fan's reach of the mouth, reached
    from the land beside the mouth without climbing out of that band. Where
    two plains meet, the larger river (listed first) keeps the cell.
    """
    land = np.asarray(land, dtype=bool)
    labels = np.zeros(land.shape, dtype=np.int32)
    if not len(delta_sites):
        return labels
    elev = np.asarray(elev)
    ground = land.copy()
    if lake is not None:
        ground &= ~np.asarray(lake, dtype=bool)
    if salt_pan is not None:
        ground &= ~np.asarray(salt_pan, dtype=bool)
    for index, site in enumerate(delta_sites, 1):
        row, col = int(site["row"]), int(site["col"])
        reach = float(site["reach_km"])
        rows, cols = _window(grid, row, col, reach)
        sub = np.ix_(rows, cols)
        low = (ground[sub] & (elev[sub] < PLAIN_MAX_ELEVATION_M)
               & (_distance_km(grid, rows, cols, row, col) <= reach)
               & (labels[sub] == 0))
        if not low.any():
            continue
        seed = np.zeros_like(low)
        r0 = int(np.searchsorted(rows, row))
        c0 = int(np.flatnonzero(cols == col)[0])
        seed[max(0, r0 - 1):r0 + 2, max(0, c0 - 1):c0 + 2] = True
        region = seed & low
        while region.any():
            grown = _dilate8(region) & low
            if grown.sum() == region.sum():
                break
            region = grown
        if region.any():
            window = labels[sub]
            window[region] = index
            labels[sub] = window
    return labels


# ---------------------------------------------------------------------------
# The summary record
# ---------------------------------------------------------------------------

def river_number(rank: Optional[int], order: Optional[Sequence[int]] = None,
                 limit: int = 60) -> Optional[int]:
    """The feature number (``R<n>``) a river rank is named under, if any."""
    from .river_courses import course_number
    return course_number(rank, order, limit)


def records(grid: Any, hydro: Any, elev: np.ndarray, land: np.ndarray, *,
            names: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """The deltas as ``world_summary.json`` keeps them.

    One row per delta the simulation found, in its order (largest river
    first): the mouth (``row``/``col``, a sea cell, and ``lat``/``lon``), the
    river's feature id and name where it has one, the basin, the fan's reach
    and bearing, the apex where the distributaries leave the river, and the
    delta plain: its area and its cells (flat indices into the world grid).
    """
    names = names or {}
    order = ((names.get("feature_order") or {}).get("rivers")) or None
    river_names = names.get("rivers") or {}
    found = sites(grid, hydro)
    labels = plain_labels(grid, land, elev, found,
                          lake=getattr(hydro, "lake", None),
                          salt_pan=getattr(hydro, "salt_pan", None))
    area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=float), labels.shape)
    out = []
    for index, site in enumerate(found, 1):
        row, col = site["row"], site["col"]
        number = river_number(site["river_rank"], order)
        river_id = f"R{number}" if number is not None else None
        cells = np.flatnonzero(labels.reshape(-1) == index)
        out.append({
            "row": row, "col": col,
            "lat": round(float(np.asarray(grid.lat_deg)[row]), 4),
            "lon": round(float(np.asarray(grid.lon_deg)[col]), 4),
            "river_id": river_id,
            "river": (river_names.get(river_id) if river_id else None),
            "drainage_km2": round(site["drainage_km2"], 1),
            "reach_km": round(site["reach_km"], 2),
            "bearing_deg": round(_bearing_deg(grid, row, site["dy"], site["dx"]), 1),
            "dy": site["dy"], "dx": site["dx"],
            "apex_row": site["apex_row"], "apex_col": site["apex_col"],
            "plain_area_km2": round(float(area.reshape(-1)[cells].sum()), 1),
            "plain_cells": [int(c) for c in cells],
            # Built: the river laid new ground out into the sea (the fan's
            # area), split into distributary channels the rivers carry.
            "built": site["built"],
            "fan_area_km2": round(site["fan_area_km2"], 1),
            "sediment_mt_yr": round(site["sediment_mt_yr"], 2),
            "distributaries": site["distributaries"],
            # Galloway's form: river-, wave- or tide-dominated
            # (delta_building.delta_form).
            "form": site["form"],
        })
    return out


def summary_rows(summary: Mapping[str, Any]) -> List[Dict[str, Any]]:
    rows = summary.get("deltas") if isinstance(summary, Mapping) else None
    return [row for row in (rows or []) if isinstance(row, Mapping)]


def at_cell(summary: Mapping[str, Any], row: int, col: int, width: int
            ) -> Optional[Dict[str, Any]]:
    """The delta whose plain holds this cell, from the saved summary."""
    flat = int(row) * int(width) + int(col)
    for record in summary_rows(summary):
        if flat in set(int(c) for c in (record.get("plain_cells") or [])):
            return dict(record)
    return None


def for_river(summary: Mapping[str, Any], river_id: str) -> Optional[Dict[str, Any]]:
    for record in summary_rows(summary):
        if record.get("river_id") == river_id:
            return dict(record)
    return None


def scaled_sites(summary: Mapping[str, Any], scale: int, shape: Tuple[int, int]
                 ) -> Tuple[List[Dict[str, Any]], np.ndarray]:
    """Saved deltas for a sheet drawn ``scale`` times the simulation grid.

    Returns the drawing sites (cell coordinates in the scaled grid, centred on
    the saved cells) and the delta plain as a boolean mask on the saved grid,
    for the caller to refine to its own scale.
    """
    h, w = shape
    rows = summary_rows(summary)
    plain = np.zeros((h, w), dtype=bool)
    out = []
    for record in rows:
        cells = np.asarray(record.get("plain_cells") or [], dtype=np.int64)
        cells = cells[(cells >= 0) & (cells < h * w)]
        plain.reshape(-1)[cells] = True

        def at(value):
            return (float(value) + 0.5) * scale - 0.5

        out.append({
            "row": at(record["row"]), "col": at(record["col"]),
            "apex_row": at(record.get("apex_row", record["row"])),
            "apex_col": at(record.get("apex_col", record["col"])),
            "dy": float(record.get("dy", 0.0)), "dx": float(record.get("dx", 0.0)),
            "drainage_km2": float(record.get("drainage_km2") or 0.0),
            "reach_km": float(record.get("reach_km") or 0.0),
            "detail": int(scale),
            "built": bool(record.get("built")),
        })
    return out, plain


# ---------------------------------------------------------------------------
# Distributaries for the everyday sheets
# ---------------------------------------------------------------------------

def distributaries(grid: Any, land: np.ndarray, site: Mapping[str, Any], *,
                   blocked: Optional[np.ndarray] = None
                   ) -> List[List[Tuple[float, float]]]:
    """Distributary channels of one delta, as polylines in cell units.

    Each arm leaves the river at the apex, bows outward and runs across the
    plain to the coast, where it ends at the first water cell. The ends are
    shore cells of the very water the river runs into, within the fan's
    reach of the mouth and at the fan's angles, so an arm never ends inland,
    never paints over the sea and never wanders off to a neighbouring pond.
    A coast with no such shore at an angle gets no arm there. Coordinates are
    ``(x, y)`` with cell centres at ``+0.5``, as the river overlay draws them.

    A delta the simulation built has real distributaries, routed and drawn
    as river reaches, so none are sketched for it here.
    """
    if site.get("built"):
        return []
    land = np.asarray(land, dtype=bool)
    h, w = land.shape
    row, col = float(site["row"]), float(site["col"])
    ar, ac = float(site["apex_row"]), float(site["apex_col"])
    reach = float(site["reach_km"])
    kx, ky = _km_per_cell(grid, ar)
    # Apex-to-mouth line, in kilometres.
    base_e = _wrap_dx(col - ac, w) * kx
    base_s = (row - ar) * ky
    length = math.hypot(base_e, base_s)
    if length < 1e-6:
        return []
    base = math.atan2(base_s, base_e)
    spreads = (FOUR_ARMS if float(site.get("drainage_km2") or 0.0)
               >= FOUR_ARMS_DRAINAGE_KM2 else TWO_ARMS)

    # Candidate ends: the shore of the water the river itself runs into,
    # within the fan's reach of the mouth. A separate pond or inlet nearby
    # is not the sea the delta builds into.
    irow, icol = int(round(row)), int(round(col)) % w
    rows, cols = _window(grid, irow, icol, reach)
    sub = np.ix_(rows, cols)
    water = ~land[sub]
    if blocked is not None:
        water &= ~np.asarray(blocked, dtype=bool)[sub]
    r0 = int(np.searchsorted(rows, irow))
    c0 = int(np.flatnonzero(cols == icol)[0])
    # The mouth's own water: its cell, or on a finer sheet the block it became.
    near = max(1, int(site.get("detail", 1)))
    seed = np.zeros_like(water)
    seed[max(0, r0 - near):r0 + near + 1, max(0, c0 - near):c0 + near + 1] = True
    body = seed & water
    if not body.any():
        return []
    while True:
        grown = _dilate8(body) & water
        if grown.sum() == body.sum():
            break
        body = grown
    shore = body & _dilate8(~water & land[sub])
    yy, xx = np.nonzero(shore)
    if yy.size == 0:
        return []
    cy = rows[yy].astype(float)
    cx = np.array([ac + _wrap_dx(float(c) - ac, w) for c in cols[xx]])
    ve, vs = (cx - ac) * kx, (cy - ar) * ky
    dist = np.hypot(ve, vs)
    from_mouth = np.hypot(np.array([_wrap_dx(x - col, w) for x in cx]) * kx, (cy - row) * ky)
    angle = (np.arctan2(vs, ve) - base + math.pi) % (2 * math.pi) - math.pi

    stop = ~land
    if blocked is not None:
        stop = stop | np.asarray(blocked, dtype=bool)
    arms = []
    used = set()
    for spread in spreads:
        ok = ((np.abs(angle - spread) <= ARM_TOLERANCE)
              & (dist >= 0.55 * length) & (dist <= 1.7 * length)
              & (from_mouth <= reach))
        if not ok.any():
            continue
        # The nearest end at about the right angle: the coast, not the far sea.
        score = dist / length + 2.0 * np.abs(angle - spread)
        score[~ok] = np.inf
        pick = int(np.argmin(score))
        key = (int(cy[pick]), int(cx[pick]) % w)
        if key in used:
            continue
        used.add(key)
        end_e, end_s = ve[pick], vs[pick]
        # Leave the river nearly along it, then bow out: the control point
        # sits on a line only part of the way to the end's angle.
        lead = math.hypot(end_e, end_s) * 0.55
        ctrl_a = base + spread * 0.35
        ctrl_e, ctrl_s = lead * math.cos(ctrl_a), lead * math.sin(ctrl_a)
        points = []
        steps = 12
        for k in range(steps + 1):
            t = k / steps
            e = 2 * (1 - t) * t * ctrl_e + t * t * end_e
            s = 2 * (1 - t) * t * ctrl_s + t * t * end_s
            x, y = ac + 0.5 + e / kx, ar + 0.5 + s / ky
            points.append((x, y))
            cell_y = int(np.clip(math.floor(y), 0, h - 1))
            cell_x = int(math.floor(x)) % w
            if k > 0 and stop[cell_y, cell_x]:
                break
        else:
            continue
        if len(points) >= 3:
            arms.append(points)
    return arms


def trunk_width(drainage_km2: float, river_threshold_km2: float) -> float:
    """The width the river overlay gives a basin trunk of this size."""
    ratio = max(float(drainage_km2) / max(float(river_threshold_km2), 1.0), 1.0)
    return float(np.clip(0.85 + 0.42 * np.log10(ratio), 0.9, 2.6))


def drawing_sites(grid: Any, hydro: Any) -> List[Dict[str, Any]]:
    """Deltas for a sheet: saved sites on a redrawn sheet, else the simulation's."""
    saved = getattr(hydro, "delta_sites", None)
    if saved is not None:
        return list(saved)
    return sites(grid, hydro)


def plain_mask(grid: Any, hydro: Any, land: np.ndarray, elev: np.ndarray
               ) -> np.ndarray:
    """The delta plain on a sheet's own grid."""
    saved = getattr(hydro, "delta_plain", None)
    if saved is not None:
        return np.asarray(saved, dtype=bool)
    found = sites(grid, hydro)
    if not found:
        return np.zeros(np.shape(land), dtype=bool)
    return plain_labels(grid, land, elev, found,
                        lake=getattr(hydro, "lake", None),
                        salt_pan=getattr(hydro, "salt_pan", None)) > 0


#: How the inspector and the gazetteer say each delta form.
FORM_PHRASES = {
    "river": "built out into the sea by its river",
    "wave": "spread along the shore by the waves",
    "tide": "shaped by the tide, the river leaving by one broad channel between bars",
}


def describe(record: Mapping[str, Any]) -> str:
    """"On the <River> delta, <its form>", for the inspector."""
    river = str(record.get("river") or "").strip()
    if river[:4].lower() == "the ":
        river = river[4:]
    place = f"On the {river} delta" if river else "On a river delta"
    form = FORM_PHRASES.get(str(record.get("form") or "")) if record.get("built") else None
    return f"{place}, {form}" if form else place


def attach_saved(hydro: Any, summary: Mapping[str, Any], scale: int,
                 saved_shape: Tuple[int, int]) -> Any:
    """Give a hydrology read back from disk the saved deltas.

    A sheet redrawn from the archive (the dashboard's map at any detail, a
    projection source) has no live hydrology to ask, so it reads the deltas
    ``world_summary.json`` recorded and draws exactly those.
    """
    found, plain = scaled_sites(summary, int(scale), tuple(saved_shape))
    if int(scale) > 1:
        if plain.any():
            from .upsample import upsample_mask
            plain = upsample_mask(plain, int(scale))
        else:
            plain = np.zeros((plain.shape[0] * int(scale), plain.shape[1] * int(scale)),
                             dtype=bool)
    hydro.delta_sites = found
    hydro.delta_plain = plain
    hydro.delta_detail_scale = int(scale)
    return hydro


def fan_polygon(site: Mapping[str, Any], arms: Sequence[Sequence[Tuple[float, float]]]
                ) -> List[Tuple[float, float]]:
    """The ground a delta's distributaries enclose, apex to coast.

    Bounded by the outermost arms; with one arm, by that arm and the river's
    own mouth. Coordinates in cell units, as :func:`distributaries` gives them.
    """
    if not arms:
        return []
    mouth = (float(site["col"]) + 0.5, float(site["row"]) + 0.5)
    if len(arms) == 1:
        return list(arms[0]) + [mouth]
    return list(arms[0]) + [mouth] + list(reversed(arms[-1]))


def fan_coverage(grid: Any, hydro: Any, land: np.ndarray, *,
                 plain: Optional[np.ndarray] = None,
                 blocked: Optional[np.ndarray] = None,
                 supersample: int = 4) -> np.ndarray:
    """How much of each cell lies inside a delta's fan, 0 to 1, on land only.

    The wash the relief sheet lays over a delta: the triangle its
    distributaries spread across, joined with the measured delta plain.
    """
    from PIL import Image, ImageDraw
    land = np.asarray(land, dtype=bool)
    h, w = land.shape
    cover = np.zeros((h, w), dtype=float)
    k = max(1, int(supersample))
    for site in drawing_sites(grid, hydro):
        polygon = fan_polygon(site, distributaries(grid, land, site, blocked=blocked))
        if len(polygon) < 3:
            continue
        # Rasterised in the fan's own box: a whole sheet at supersample is
        # hundreds of megabytes on a detailed dashboard map.
        xs = [x for x, _ in polygon]
        ys = [y for _, y in polygon]
        x0, y0 = int(math.floor(min(xs))), int(math.floor(min(ys)))
        x1, y1 = int(math.ceil(max(xs))) + 1, int(math.ceil(max(ys))) + 1
        canvas = Image.new("L", ((x1 - x0) * k, (y1 - y0) * k), 0)
        ImageDraw.Draw(canvas).polygon(
            [((x - x0) * k, (y - y0) * k) for x, y in polygon], fill=255)
        piece = np.asarray(canvas.resize((x1 - x0, y1 - y0), Image.Resampling.BOX),
                           dtype=float) / 255.0
        rows = np.arange(y0, y1)
        keep = (rows >= 0) & (rows < h)
        cols = np.arange(x0, x1) % w
        sub = np.ix_(rows[keep], cols)
        cover[sub] = np.maximum(cover[sub], piece[keep])
    if plain is not None:
        cover = np.maximum(cover, np.asarray(plain, dtype=float))
    return np.where(land, cover, 0.0)

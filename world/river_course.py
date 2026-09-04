"""The course a solved river takes across the map: one model for every sheet.

Hydrology routes water cell to cell, so a reach is a chain of cell centres
that turns only in eighths of a circle. Drawn as it is, a river is a
wiring diagram: straight legs, hard corners, tributaries meeting head-on.
Real rivers bend at every scale, wander widest where they run flat and
carry the most water, and join their trunk tangentially.

This module turns a reach's cells and the hydrology's own measurements
(morphology, sinuosity, confinement, discharge) into a continuous course:
a smooth spline through the routed cells, a wander made of several
wavelengths whose amplitude the physics allows, kept on land and out of
standing water, arriving and leaving along the tangent of the reaches it
connects to. The course starts and ends exactly on the routed cell centres,
so the network's topology, every export, and every reading that looks up a
cell stay true. The same function serves the live simulation, the saved
graph a redraw rebuilds from, the vector sheet and the atlas plates.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

#: Samples along the course per routed cell: enough for a smooth stroke at
#: four times the grid without a polyline showing its joints.
SAMPLES_PER_CELL = 6

#: How far a wander may swing a channel from its routed cell centre, in
#: cells, before the physics scales it down. A reach never leaves the cells
#: hydrology gave it by more than this, whatever its morphology.
MAX_SWING_CELLS = 0.85


def _unwrap(columns: np.ndarray, width: int) -> np.ndarray:
    """Columns as a continuous run across the seam."""
    x = columns.astype(float) + 0.5
    for index in range(1, len(x)):
        delta = x[index] - x[index - 1]
        if delta > width / 2:
            x[index:] -= width
        elif delta < -width / 2:
            x[index:] += width
    return x


def _catmull_rom(points: np.ndarray, samples: int, *,
                 entry: Optional[np.ndarray] = None,
                 exit_: Optional[np.ndarray] = None) -> np.ndarray:
    """A centripetal Catmull-Rom spline through the points, densified.

    ``entry`` and ``exit_`` are unit tangents at the two ends when a
    neighbouring reach says which way the water arrives or leaves; without
    them the end tangents follow the first and last legs. Vectorised over
    every segment at once: a world has thousands of reaches to redraw.
    """
    n = len(points)
    if n < 2:
        return points.copy()
    first_leg = points[1] - points[0]
    last_leg = points[-1] - points[-2]
    before = points[0] - (entry * np.linalg.norm(first_leg) if entry is not None else first_leg)
    after = points[-1] + (exit_ * np.linalg.norm(last_leg) if exit_ is not None else last_leg)
    extended = np.vstack([before, points, after])
    p0 = extended[:-3]
    p1 = extended[1:-2]
    p2 = extended[2:-1]
    p3 = extended[3:]
    # Centripetal knots: no cusps or loops on tight turns.
    d01 = np.sqrt(np.maximum(np.linalg.norm(p1 - p0, axis=1), 1e-9))
    d12 = np.sqrt(np.maximum(np.linalg.norm(p2 - p1, axis=1), 1e-9))
    d23 = np.sqrt(np.maximum(np.linalg.norm(p3 - p2, axis=1), 1e-9))
    t0 = np.zeros_like(d01)
    t1 = t0 + d01
    t2 = t1 + d12
    t3 = t2 + d23
    u = np.linspace(0.0, 1.0, samples + 1)[1:]                      # (S,)
    t = t1[:, None] + (t2 - t1)[:, None] * u[None, :]               # (N, S)

    def lerp(a, b, ta, tb):
        weight = ((t - ta[:, None]) / np.maximum((tb - ta)[:, None], 1e-9))[..., None]
        return a[:, None, :] * (1.0 - weight) + b[:, None, :] * weight

    a1 = lerp(p0, p1, t0, t1)
    a2 = lerp(p1, p2, t1, t2)
    a3 = lerp(p2, p3, t2, t3)

    def blend(a, b, ta, tb):
        weight = ((t - ta[:, None]) / np.maximum((tb - ta)[:, None], 1e-9))[..., None]
        return a * (1.0 - weight) + b * weight

    b1 = blend(a1, a2, t0, t2)
    b2 = blend(a2, a3, t1, t3)
    curve = blend(b1, b2, t1, t2)                                     # (N, S, 2)
    return np.vstack([points[:1], curve.reshape(-1, 2)])


def wander_amplitude(attributes: Mapping[str, Any], *, meander_scale: float = 1.0,
                     length_cells: float = 10.0) -> float:
    """How far, in cells, this reach may swing from its routed line.

    Read from what hydrology measured: the sinuosity it deemed physically
    possible, how confined the valley is, and the channel's morphology. A
    confined mountain torrent barely swings; a mature lowland meanderer
    swings most. Short reaches swing less, since they have no room to.
    """
    sinuosity = float(attributes.get("sinuosity_target", 1.0) or 1.0)
    confinement = float(np.clip(float(attributes.get("confinement", 0.5) or 0.0), 0.0, 1.0))
    morphology = str(attributes.get("morphology", "") or "")
    reach = np.clip((sinuosity - 1.0) / 0.55, 0.0, 1.0)
    freedom = 1.0 - 0.75 * confinement
    kind = {"meandering": 1.0, "wandering": 0.8, "anastomosing": 0.9,
            "braided": 0.45, "confined": 0.18}.get(morphology, 0.6)
    room = float(np.clip(length_cells / 4.0, 0.25, 1.0))
    return float(np.clip(MAX_SWING_CELLS * reach * freedom * kind * room * float(meander_scale),
                         0.0, MAX_SWING_CELLS * max(float(meander_scale), 0.0)))


def _wander(distance: np.ndarray, amplitude: float, confinement: float,
            seed: int) -> np.ndarray:
    """A deterministic, organic offset along the course.

    Three wavelengths that are not multiples of one another: the valley's
    long swing, the bend within it, and a little ripple, each seeded from
    the reach's id so the same river is the same river on every sheet.
    """
    if amplitude <= 0.0 or distance.size == 0:
        return np.zeros_like(distance)
    rng = np.random.default_rng(int(seed) * 7919 + 17)
    phases = rng.uniform(0.0, 2.0 * math.pi, 3)
    long_wave = 5.0 + 9.0 * (1.0 - confinement)
    waves = ((1.0, long_wave), (0.42, long_wave / 2.618), (0.16, long_wave / 6.1))
    offset = np.zeros_like(distance)
    for (weight, wavelength), phase in zip(waves, phases):
        offset += weight * np.sin(distance * 2.0 * math.pi / wavelength + phase)
    return offset / 1.58 * amplitude


def reach_course(path_cells: Sequence[int], width: int, height: int, *,
                 attributes: Optional[Mapping[str, Any]] = None,
                 land: Optional[np.ndarray] = None,
                 water: Optional[np.ndarray] = None,
                 flow_angle: Optional[np.ndarray] = None,
                 dlon_km: Optional[np.ndarray] = None,
                 dlat_km: float = 1.0,
                 meander_scale: float = 1.0,
                 entry_tangent: Optional[Sequence[float]] = None,
                 exit_tangent: Optional[Sequence[float]] = None,
                 samples_per_cell: int = SAMPLES_PER_CELL) -> np.ndarray:
    """The continuous course of one reach, as (x, y) in cell units.

    ``path_cells`` are flat cell indices in routing order. The result starts
    and ends on the first and last cell centres; x is wrapped into
    ``[0, width)`` and y clipped to the sheet. ``land`` and ``water`` (sea
    or standing water) keep the wander off ground a river cannot cross;
    the final cell may itself be water, the mouth, and is left alone.
    """
    attributes = dict(attributes or {})
    path = np.asarray(path_cells, dtype=np.int64)
    if path.size == 0:
        return np.zeros((0, 2), dtype=float)
    rows, columns = np.divmod(path, int(width))
    x = _unwrap(columns, int(width))
    y = rows.astype(float) + 0.5
    centres = np.column_stack((x, y))
    if len(centres) < 2:
        return np.column_stack((np.mod(x, width), y))

    entry = _unit(entry_tangent)
    exit_ = _unit(exit_tangent)
    if entry is None and flow_angle is not None:
        entry = _flow_tangent(flow_angle, path[0], rows[0], columns[0], dlon_km, dlat_km)
    if exit_ is None and flow_angle is not None:
        exit_ = _flow_tangent(flow_angle, path[-1], rows[-1], columns[-1], dlon_km, dlat_km)
    samples = max(2, int(samples_per_cell))
    points = _catmull_rom(centres, samples, entry=entry, exit_=exit_)
    points = _ease_ends(points, samples, entry=entry, exit_=exit_)
    if land is not None or water is not None:
        # A spline through two diagonal cells can cut the corner through the
        # sea; where it does, that stretch follows the straight leg instead.
        chord = np.vstack([centres[:1], np.concatenate([
            centres[i] + (centres[i + 1] - centres[i]) * np.linspace(0.0, 1.0, samples + 1)[1:, None]
            for i in range(len(centres) - 1)])])
        if chord.shape == points.shape:
            points = _prefer_dry(points, chord, width, height, land, water)

    if len(points) >= 4:
        segments = np.linalg.norm(np.diff(points, axis=0), axis=1)
        distance = np.concatenate(([0.0], np.cumsum(segments)))
        total = float(distance[-1]) if distance[-1] > 0 else 1.0
        confinement = float(np.clip(float(attributes.get("confinement", 0.5) or 0.0), 0.0, 1.0))
        amplitude = wander_amplitude(attributes, meander_scale=meander_scale,
                                     length_cells=total)
        if amplitude > 0.0:
            direction = np.gradient(points, axis=0)
            norms = np.maximum(np.linalg.norm(direction, axis=1), 1e-9)
            normal = np.column_stack((-direction[:, 1] / norms, direction[:, 0] / norms))
            offset = _wander(distance, amplitude, confinement,
                             int(attributes.get("id", 0) or 0))
            # Pinned at both ends: the course leaves and arrives on the
            # routed cell centres the network is built from.
            ease = min(1.5, total * 0.25)
            taper = np.clip(np.minimum(distance, total - distance) / max(ease, 1e-6), 0.0, 1.0)
            taper = taper * taper * (3.0 - 2.0 * taper)
            offset = offset * taper
            if land is not None or water is not None:
                offset = _keep_on_land(points, normal, offset, width, height, land, water)
            points = points + normal * offset[:, None]

    points[:, 0] = np.mod(points[:, 0], width)
    points[:, 1] = np.clip(points[:, 1], 0.0, height - 1e-6)
    return points


def _hermite(p0: np.ndarray, m0: np.ndarray, p1: np.ndarray, m1: np.ndarray,
             count: int) -> np.ndarray:
    """``count`` points from p0 to p1 with the given end tangents, p0 excluded."""
    t = np.linspace(0.0, 1.0, count + 1)[1:, None]
    t2, t3 = t * t, t * t * t
    return ((2 * t3 - 3 * t2 + 1) * p0 + (t3 - 2 * t2 + t) * m0
            + (-2 * t3 + 3 * t2) * p1 + (t3 - t2) * m1)


def _ease_ends(points: np.ndarray, samples: int, *,
               entry: Optional[np.ndarray], exit_: Optional[np.ndarray]) -> np.ndarray:
    """Redraw the first and last legs so the course truly leaves and arrives
    along the tangents its neighbours set: a tributary sweeps into its trunk
    rather than striking it square, and a trunk sets off the way its main
    feeder was flowing."""
    out = points.copy()
    n = len(out)
    if n < 2 * samples + 2:
        return out
    if exit_ is not None:
        p0 = out[-samples - 1]
        p1 = out[-1]
        leg = float(np.linalg.norm(p1 - p0))
        m0 = (out[-samples - 1] - out[-samples - 2]) * samples
        m1 = exit_ * leg * 1.8
        out[-samples:] = _hermite(p0, m0, p1, m1, samples)
    if entry is not None:
        p0 = out[0]
        p1 = out[samples]
        leg = float(np.linalg.norm(p1 - p0))
        m0 = entry * leg * 1.8
        m1 = (out[samples + 1] - out[samples]) * samples
        out[1:samples + 1] = _hermite(p0, m0, p1, m1, samples)
    return out


def _unit(vector: Optional[Sequence[float]]) -> Optional[np.ndarray]:
    if vector is None:
        return None
    array = np.asarray(vector, dtype=float)
    norm = float(np.linalg.norm(array))
    return array / norm if norm > 1e-9 else None


def _flow_tangent(flow_angle: np.ndarray, cell: int, row: int, column: int,
                  dlon_km: Optional[np.ndarray], dlat_km: float) -> Optional[np.ndarray]:
    """The flow bearing at a cell as a sheet-space unit tangent."""
    try:
        theta = float(np.asarray(flow_angle).reshape(-1)[int(cell)])
    except (IndexError, TypeError, ValueError):
        return None
    if not math.isfinite(theta):
        return None
    local_dlon = float(np.asarray(dlon_km)[row, column]) if dlon_km is not None else 1.0
    tx = math.sin(theta) / max(local_dlon, 1e-6)
    ty = -math.cos(theta) / max(float(dlat_km), 1e-6)
    return _unit((tx, ty))


def _blocked_mask(width: int, height: int, land: Optional[np.ndarray],
                  water: Optional[np.ndarray]) -> Optional[np.ndarray]:
    blocked = np.zeros((height, width), dtype=bool)
    if land is not None:
        blocked |= ~np.asarray(land, dtype=bool)
    if water is not None:
        blocked |= np.asarray(water, dtype=bool)
    return blocked if blocked.any() else None


def _cells_under(points: np.ndarray, width: int, height: int) -> Tuple[np.ndarray, np.ndarray]:
    cols = np.mod(np.floor(points[:, 0]).astype(np.int64), width)
    rows = np.clip(np.floor(points[:, 1]).astype(np.int64), 0, height - 1)
    return rows, cols


def _prefer_dry(points: np.ndarray, chord: np.ndarray, width: int, height: int,
                land: Optional[np.ndarray], water: Optional[np.ndarray]) -> np.ndarray:
    """Spline samples that landed on sea or a lake take the chord's place."""
    blocked = _blocked_mask(width, height, land, water)
    if blocked is None or len(points) < 3:
        return points
    rows, cols = _cells_under(points, width, height)
    wet = blocked[rows, cols]
    wet[0] = wet[-1] = False
    if not wet.any():
        return points
    out = points.copy()
    out[wet] = chord[wet]
    return out


def _keep_on_land(points: np.ndarray, normal: np.ndarray, offset: np.ndarray,
                  width: int, height: int, land: Optional[np.ndarray],
                  water: Optional[np.ndarray]) -> np.ndarray:
    """Shrink any swing that would carry the channel into sea or a lake."""
    blocked = _blocked_mask(width, height, land, water)
    if blocked is None:
        return offset
    out = offset.copy()
    scale = np.ones(len(points))
    interior = np.ones(len(points), dtype=bool)
    interior[0] = interior[-1] = False
    for _ in range(5):
        trial = points + normal * (out * scale)[:, None]
        rows, cols = _cells_under(trial, width, height)
        wet = blocked[rows, cols] & interior
        if not wet.any():
            break
        scale[wet] *= 0.5
    else:
        trial = points + normal * (out * scale)[:, None]
        rows, cols = _cells_under(trial, width, height)
        scale[blocked[rows, cols] & interior] = 0.0
    return out * scale


def _leg_direction(path: np.ndarray, width: int, *, at_start: bool) -> Optional[np.ndarray]:
    """The direction of a reach's first or last leg, seam-safe."""
    path = np.asarray(path, dtype=np.int64)
    if path.size < 2:
        return None
    pair = path[:2] if at_start else path[-2:]
    rows, columns = np.divmod(pair, int(width))
    x = _unwrap(columns, int(width))
    return _unit((x[1] - x[0], float(rows[1] - rows[0])))


def courses_for_reaches(reaches: Iterable[Dict[str, Any]], width: int, height: int, *,
                        land: Optional[np.ndarray] = None,
                        water: Optional[np.ndarray] = None,
                        flow_angle: Optional[np.ndarray] = None,
                        dlon_km: Optional[np.ndarray] = None,
                        dlat_km: float = 1.0,
                        meander_scale: float = 1.0,
                        scale: float = 1.0,
                        samples_per_cell: int = SAMPLES_PER_CELL) -> int:
    """Set ``geometry_xy`` on every reach that carries a ``path``.

    A tributary leaves along its own last leg but is asked to arrive along
    the first leg of the reach it joins, and a trunk sets off along the last
    leg of its largest feeder, so confluences read as water joining water
    rather than lines crossing. ``scale`` multiplies the result for a sheet
    drawn larger than the grid. Returns how many reaches were given a course.
    """
    rows = list(reaches)
    by_id = {int(reach.get("id", index)): reach for index, reach in enumerate(rows)}
    count = 0
    for reach in rows:
        path = reach.get("path")
        if path is None:
            continue
        path = np.asarray(path, dtype=np.int64)
        if path.size < 2:
            continue
        downstream = by_id.get(int(reach.get("downstream_reach", -1)))
        exit_tangent = (_leg_direction(downstream["path"], width, at_start=True)
                        if downstream is not None and downstream.get("path") is not None else None)
        feeders = [by_id[int(value)] for value in reach.get("upstream_reaches", []) or []
                   if int(value) in by_id and by_id[int(value)].get("path") is not None]
        entry_tangent = None
        if feeders:
            main = max(feeders, key=lambda row: float(row.get("mean_discharge_m3s", 0.0) or 0.0))
            entry_tangent = _leg_direction(main["path"], width, at_start=False)
        course = reach_course(
            path, width, height, attributes=reach, land=land, water=water,
            flow_angle=flow_angle, dlon_km=dlon_km, dlat_km=dlat_km,
            meander_scale=meander_scale, entry_tangent=entry_tangent,
            exit_tangent=exit_tangent, samples_per_cell=samples_per_cell)
        if scale != 1.0:
            course = course * float(scale)
        reach["geometry_xy"] = course
        count += 1
    return count


def walk_receivers(start: int, end: int, receiver: np.ndarray, limit: int, *,
                   alternate: Optional[np.ndarray] = None,
                   channel: Optional[np.ndarray] = None,
                   drainage: Optional[np.ndarray] = None) -> List[int]:
    """The cells from ``start`` to ``end`` along the saved routing.

    A saved world made before the graph recorded every reach's cells still
    holds the routing fields; the channel is read back from them. Where the
    flow splits between two receivers the walk takes the one that is a
    river cell carrying more drainage, which is the channel hydrology drew.
    The walk gives up after ``limit`` steps and returns just the two ends.
    """
    receiver = np.asarray(receiver).reshape(-1)
    second = np.asarray(alternate).reshape(-1) if alternate is not None else None
    is_channel = np.asarray(channel).reshape(-1) if channel is not None else None
    flow = np.asarray(drainage, dtype=float).reshape(-1) if drainage is not None else None
    path = [int(start)]
    cursor = int(start)
    seen = {cursor}
    for _ in range(max(int(limit), 1)):
        if cursor == int(end):
            return path
        candidates = []
        for field in (receiver, second):
            if field is None or not (0 <= cursor < field.size):
                continue
            nxt = int(field[cursor])
            if nxt < 0 or nxt == cursor or nxt in seen:
                continue
            channel_cell = bool(is_channel[nxt]) if is_channel is not None and nxt < is_channel.size else True
            weight = float(flow[nxt]) if flow is not None and nxt < flow.size else 0.0
            candidates.append((channel_cell or nxt == int(end), weight, nxt))
        if not candidates:
            break
        candidates.sort(key=lambda row: (row[0], row[1]), reverse=True)
        cursor = candidates[0][2]
        seen.add(cursor)
        path.append(cursor)
    return path if path[-1] == int(end) else [int(start), int(end)]


def taper_widths(width_start: float, width_end: float, count: int) -> np.ndarray:
    """Stroke widths along a course, widening downstream."""
    if count <= 1:
        return np.asarray([width_end], dtype=float)
    return np.linspace(float(width_start), float(width_end), int(count))

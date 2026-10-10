"""Explicit river drawing policy over exact finite channel evidence.

The primary drawing forest selects an existing largest-volume branch; it never
concentrates water onto that branch. Source-cell area/count and convergence are
drawing proxies, not a new physical catchment. Recorded spill tails can seed
channels independently. Historical mean flow is clipped at observed endpoint
water, not mislabeled as instantaneous or permanent flow.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from types import MappingProxyType

import numpy as np
from PIL import Image, ImageDraw


@dataclass(frozen=True)
class FiniteRiverDisplay:
    context_sha256: str
    geometry_sha256: str
    start_step: int
    end_step: int
    edge_indices: np.ndarray
    edges: np.ndarray
    end_fraction: np.ndarray
    mean_discharge_m3s: np.ndarray
    drawing_source_area_m2: np.ndarray
    drawing_source_cells: np.ndarray
    drawing_convergence: np.ndarray
    native_elevation_m: np.ndarray
    native_land: np.ndarray
    endpoint_depth_m: np.ndarray
    excluded_mask: np.ndarray
    native_grid_inputs: object
    selection_policy: object
    recorded_array_bytes: int
    model_version: int = 1
    scope: str = ('Selected historical interval mean flow, clipped to endpoint liquid; '
                  'drawing source area/count are primary-forest proxies. Full split-flow '
                  'and hydraulic evidence remain unchanged; no permanence or instant rate.')


def _positive_number(value, name, *, allow_zero=True):
    if isinstance(value, (bool, np.bool_)) or np.ndim(value) != 0:
        raise ValueError(name + ' must be a finite nonnegative scalar')
    number = float(value)
    if not math.isfinite(number) or number < 0 or (not allow_zero and number == 0):
        raise ValueError(name + ' must be a finite nonnegative scalar')
    return number


def _shore_fraction(geometry, depth, edges):
    first, second = edges.T
    z = geometry.elevation.ravel(); land = geometry.land.ravel()
    wet = depth.ravel()[second] > 0
    receiving = wet | ~land[second]
    result = np.ones(len(edges), dtype='<f8')
    if receiving.any():
        a, b = first[receiving], second[receiving]
        head = np.where(land[b], z[b] + depth.ravel()[b], geometry.ocean_level_m)
        if np.any(z[a] < head) or np.any(z[b] > head):
            raise ValueError('Observed river shoreline does not bracket the receiving surface')
        difference = z[a] - z[b]
        fraction = np.zeros(len(a))
        np.divide(z[a] - head, difference, out=fraction, where=difference > 0)
        result[receiving] = fraction
    return result


def select_river_display(session, graph, interval, *, minimum_drainage_km2=9000.,
                         minimum_source_cells=5., minimum_convergence=1.5,
                         minimum_mean_discharge_m3s=6., excluded=None,
                         max_record_bytes=512 * 1024**2):
    """Select only supported dry edges; preserve original flow and snapshots.

    Current dry support defines the primary drawing forest. Real source-cell
    counts/areas follow that forest as a presentation proxy. Seed thresholds
    apply at channel starts; continuity follows supported primary edges to
    actual endpoint water or pits. Positive supported spill tails can seed
    regardless of source-area floor. Exclusions hide ink only, not flow.
    """
    session._bound()
    if graph.catalogue.recovery.context_sha256 != session.context_sha256:
        raise ValueError('River drawing graph does not match the native water context')
    # The graph method checks interval type/range and finite mean rates.
    rates = graph.edge_discharge_m3s(interval)
    frame = graph.catalogue.recovery.frames[interval]
    season, substep = divmod(frame.start_step % len(session.cycle.steps), session.cycle.steps_per_season)
    seconds = session.cycle.season_weights[season] / session.cycle.steps_per_season * session.year_seconds
    snapshot = graph.catalogue.snapshots[interval + 1]
    if (frame.end_step != frame.start_step + 1 or frame.season != session.cycle.season_names[season]
            or frame.substep != substep or frame.duration_seconds != seconds
            or snapshot.completed_steps != frame.end_step
            or not np.array_equal(snapshot.depth_m, frame.water.depth_m)):
        raise ValueError('River drawing interval and observed water clock disagree')
    thresholds = [_positive_number(value, name) for value, name in (
        (minimum_drainage_km2, 'Drawing source area'), (minimum_source_cells, 'Drawing source cells'),
        (minimum_convergence, 'Drawing convergence'), (minimum_mean_discharge_m3s, 'Mean discharge'))]
    if thresholds[0] > np.finfo(float).max / 1e6:
        raise ValueError('Drawing source area exceeds finite metric range')
    if type(max_record_bytes) is not int or max_record_bytes <= 0:
        raise ValueError('River drawing array budget must be a positive integer')
    geometry = session.geometry; shape = geometry.land.shape; size = geometry.land.size
    blocked = np.zeros(shape, dtype=bool) if excluded is None else np.array(excluded, copy=True)
    if blocked.shape != shape or blocked.dtype.kind != 'b':
        raise ValueError('River drawing exclusion needs a native boolean mask')
    first, second = graph.edges.T
    dry = geometry.land.ravel() & (snapshot.depth_m.ravel() == 0)
    supported = (rates > 0) & dry[first]
    fractions = np.ones(len(first), dtype='<f8')
    fractions[supported] = _shore_fraction(geometry, snapshot.depth_m, graph.edges[supported])
    supported &= fractions > 0
    volume = graph.runoff_volume_m3[interval] + graph.spill_volume_m3[interval]
    # Stable destination-cell tie break. This chooses ink, not water routing.
    candidates = np.flatnonzero(supported)
    order = np.lexsort((second[candidates], -volume[candidates], first[candidates]))
    sorted_candidates = candidates[order]
    _, offsets = np.unique(first[sorted_candidates], return_index=True)
    primary = np.full(size, -1, dtype='<i8')
    primary[first[sorted_candidates[offsets]]] = sorted_candidates[offsets]
    source = (frame.water.runoff_source_m3.ravel() > 0) & dry
    area = np.where(source, geometry.areas, 0.)
    cells = source.astype('<f8'); longest = np.ones(size, dtype='<i8')
    for cell in geometry.split_flow.order:
        edge = primary[cell]
        if edge < 0: continue
        target = second[edge]
        area[target] += area[cell]; cells[target] += cells[cell]
        longest[target] = max(longest[target], longest[cell] + 1)
    convergence = cells / longest
    if not np.isfinite(area).all():
        raise ValueError('River drawing source-area proxy exceeds finite numeric range')
    enough = (area[first] >= thresholds[0] * 1e6) & (cells[first] >= thresholds[1]) & (convergence[first] >= thresholds[2])
    primary_mask = np.zeros(len(first), dtype=bool)
    primary_mask[primary[primary >= 0]] = True
    active = supported & (rates >= thresholds[3]) & ((primary_mask & enough) | (graph.spill_volume_m3[interval] > 0))
    enabled = np.zeros(size, dtype=bool); enabled[second[active]] = True
    for cell in geometry.split_flow.order:
        edge = primary[cell]
        if edge >= 0 and enabled[cell]:
            active[edge] = True; enabled[second[edge]] = True
    # Excluded ground still participates in evidence/continuity; only its ink
    # is hidden, allowing a supported channel below a culvert to remain visible.
    active &= ~blocked.ravel()[first] & ~blocked.ravel()[second]
    indices = np.flatnonzero(active).astype('<i8')
    payload = (indices, graph.edges[indices].copy(), fractions[indices], rates[indices],
               area[first[indices]], cells[first[indices]], convergence[first[indices]])
    recorded = graph.recorded_array_bytes + sum(values.nbytes for values in payload)
    recorded += blocked.nbytes + geometry.elevation.nbytes + geometry.land.nbytes
    recorded += sum(value.nbytes for value in geometry.grid_inputs.values() if isinstance(value, np.ndarray))
    if recorded > max_record_bytes:
        raise ValueError('River drawing arrays exceed the configured byte budget')
    for values in payload: values.setflags(write=False)
    blocked.setflags(write=False)
    policy = MappingProxyType(dict(zip(('minimum_drainage_km2', 'minimum_source_cells',
        'minimum_convergence', 'minimum_mean_discharge_m3s'), thresholds)))
    policy = MappingProxyType({**policy, 'excluded_sha256': hashlib.sha256(blocked.tobytes()).hexdigest(),
        'method': 'Primary positive-volume ink forest plus supported spill seeds; endpoint linear shoreline'})
    session._bound()
    return FiniteRiverDisplay(session.context_sha256, json.loads(session._context_json)['geometry_sha256'],
        frame.start_step, frame.end_step, *payload, geometry.elevation, geometry.land,
        snapshot.depth_m, blocked, geometry.grid_inputs, policy, recorded)


def _edge_segments(first, second, fraction, width, height):
    """Native raster neighbours cross longitude seams and folded polar rims."""
    r1, c1 = divmod(int(first), width); r2, c2 = divmod(int(second), width)
    a = np.array([c1 + .5, r1 + .5]); b = np.array([c2 + .5, r2 + .5])
    if r1 == r2 and r1 in (0, height - 1) and abs(c1 - c2) > 1 and abs(c1 - c2) < width - 1:
        rim = 0. if r1 == 0 else float(height)
        if fraction <= .5:
            return [(a, a + (np.array([a[0], rim]) - a) * (2 * fraction))]
        return [(a, np.array([a[0], rim])),
                (np.array([b[0], rim]), np.array([b[0], rim]) + (b - np.array([b[0], rim])) * (2 * fraction - 1))]
    dx = (b[0] - a[0] + width / 2) % width - width / 2
    end = a + np.array([dx, b[1] - a[1]]) * fraction
    if 0 <= end[0] <= width:
        return [(a, end)]
    boundary = 0. if end[0] < 0 else float(width)
    crossing = a + (end - a) * ((boundary - a[0]) / (end[0] - a[0]))
    shift = np.array([float(width) if boundary == 0 else -float(width), 0.])
    return [(a, crossing), (crossing + shift, end + shift)]


def finite_river_overlay(grid, display, *, supersample=3, color=(70, 143, 204, 255), target=None):
    """Draw explicit mean-flow display without moving native channel vertices."""
    if display.native_land.shape != (grid.h, grid.w):
        raise ValueError('Finite river display and rendered native grid disagree')
    for name, expected in display.native_grid_inputs.items():
        if not np.array_equal(getattr(grid, name), expected):
            raise ValueError('Finite river display and rendered native grid metrics disagree')
    target = tuple(target) if target else (grid.w, grid.h)
    scale = max(1, int(supersample), -(-target[0] // grid.w))
    overlay = Image.new('RGBA', (grid.w * scale, grid.h * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, 'RGBA')
    order = np.argsort(display.mean_discharge_m3s, kind='stable')
    for extra, ink in ((.66, (20, 49, 78, 190)), (0., color)):
        for index in order:
            edge = display.edges[index]; q = display.mean_discharge_m3s[index]
            stroke = float(np.clip(.66 + .16 * np.log10(q + 1.), .62, 2.8)) + extra
            for start, end in _edge_segments(*edge, display.end_fraction[index], grid.w, grid.h):
                draw.line([tuple(start * scale), tuple(end * scale)], fill=ink,
                          width=max(1, int(round(stroke * scale))))
    if overlay.size != target:
        overlay = overlay.resize(target, Image.Resampling.LANCZOS)
        pixels = np.asarray(overlay).copy(); alpha = pixels[..., 3].astype(np.float32)
        pixels[..., 3] = np.where(alpha < 14., 0., np.clip((alpha - 10.) * 1.12, 0., 255.)).astype('uint8')
        overlay = Image.fromarray(pixels)
    return overlay

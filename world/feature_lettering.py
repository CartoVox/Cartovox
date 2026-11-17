"""Bounded lettering candidates derived from one saved geographic world."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import numpy as np

from .manifest import read_json


MAX_REGIONS = 16
MAX_TERRAIN = 30
MAX_RIVERS = 24
MAX_ROUTES = 64
MAX_PATH_POINTS = 96

def _clean_name(value: Any) -> str:
    return str(value or "").strip()[:160]


def _names(summary: dict[str, Any], group: str) -> dict[str, str]:
    records = summary.get("names", {}).get(group, {})
    if not isinstance(records, dict):
        return {}
    return {str(key): _clean_name(value) for key, value in records.items()
            if _clean_name(value)}


def _longest_run(row: np.ndarray) -> tuple[int, int] | None:
    indices = np.flatnonzero(row)
    if not len(indices):
        return None
    breaks = np.flatnonzero(np.diff(indices) > 1)
    starts = np.r_[0, breaks + 1]
    stops = np.r_[breaks + 1, len(indices)]
    start, stop = max(zip(starts, stops), key=lambda pair: pair[1] - pair[0])
    return int(indices[start]), int(indices[stop - 1])


def _mask_path(mask: np.ndarray) -> tuple[float, float, list[list[float]], int] | None:
    """Find a readable interior chord instead of labelling a bounding box."""
    best: tuple[int, int, int] | None = None
    for row_index in np.flatnonzero(np.any(mask, axis=1)):
        run = _longest_run(mask[int(row_index)])
        if run is None:
            continue
        candidate = (run[1] - run[0] + 1, int(row_index), run[0])
        if best is None or candidate[0] > best[0]:
            best = candidate
    if best is None or best[0] < 3:
        return None
    length, row_index, start = best
    stop = start + length - 1
    inset = min(max(1, length // 12), max(1, (length - 2) // 3))
    start += inset
    stop -= inset
    if stop <= start:
        return None
    columns = np.linspace(start, stop, min(9, max(3, stop - start + 1)))
    points: list[tuple[float, float]] = []
    for value in columns:
        column = int(round(value))
        rows = np.flatnonzero(mask[:, column])
        if not len(rows):
            row = row_index
        else:
            near = rows[np.argmin(abs(rows - row_index))]
            row = int(near)
        points.append((column + .5, row + .5))
    width, height = mask.shape[1], mask.shape[0]
    absolute = [(x / width * 100.0, y / height * 100.0) for x, y in points]
    center_x = sum(point[0] for point in absolute) / len(absolute)
    center_y = sum(point[1] for point in absolute) / len(absolute)
    relative = [[round(x - center_x, 5), round((y - center_y) * height / width, 5)]
                for x, y in absolute]
    return round(center_x, 5), round(center_y, 5), relative, stop - start + 1


def _mask_candidate(identifier: str, group: str, role: str, name: str,
                    mask: np.ndarray, description: str, size: float,
                    spacing: float) -> dict[str, Any] | None:
    geometry = _mask_path(mask)
    if geometry is None:
        return None
    x, y, path, span = geometry
    return {
        "id": identifier,
        "group": group,
        "label": f"{name} · {description}",
        "description": (f"Saved {description}; the suggested path stays inside a "
                        f"{span}-cell-wide interior run."),
        "caption": {
            "text": name, "role": role, "source": identifier,
            "x": x, "y": y, "size": size, "angle": 0, "curve": 0,
            "spacing": spacing, "font": "display" if role == "region" else "italic",
            "path": path, "path_offset": 50, "path_shift": 0,
            "upright": True,
        },
    }


def _continuous_segments(coordinates: Any) -> list[list[list[float]]]:
    segments: list[list[list[float]]] = [[]]
    for raw in coordinates if isinstance(coordinates, list) else []:
        if (not isinstance(raw, list) or len(raw) < 2
                or not all(isinstance(value, (int, float)) and math.isfinite(value)
                           for value in raw[:2])):
            if len(segments[-1]) >= 2:
                segments.append([])
            continue
        lon, lat = float(raw[0]), float(raw[1])
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            continue
        if segments[-1] and abs(lon - segments[-1][-1][0]) > 180:
            segments.append([])
        segments[-1].append([lon, lat])
    return [segment for segment in segments if len(segment) >= 2]


def _decimate(points: list[list[float]]) -> list[list[float]]:
    if len(points) <= MAX_PATH_POINTS:
        return points
    indices = np.linspace(0, len(points) - 1, MAX_PATH_POINTS).round().astype(int)
    return [points[int(index)] for index in np.unique(indices)]


def _path_candidate(identifier: str, group: str, role: str, name: str,
                    coordinates: Any, description: str, *, size: float,
                    spacing: float, shift: float) -> dict[str, Any] | None:
    segments = _continuous_segments(coordinates)
    if not segments:
        return None
    points = _decimate(max(segments, key=lambda row: sum(
        math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(row, row[1:]))))
    xs = [(point[0] + 180.0) / 360.0 * 100.0 for point in points]
    ys = [(90.0 - point[1]) / 180.0 * 100.0 for point in points]
    center_x = (min(xs) + max(xs)) / 2
    center_y = (min(ys) + max(ys)) / 2
    relative = [[round(x - center_x, 5), round((y - center_y) / 2, 5)]
                for x, y in zip(xs, ys)]
    if len({tuple(point) for point in relative}) < 2:
        return None
    return {
        "id": identifier,
        "group": group,
        "label": f"{name} · {description}",
        "description": description,
        "caption": {
            "text": name, "role": role, "source": identifier,
            "x": round(center_x, 5), "y": round(center_y, 5),
            "size": size, "angle": 0, "curve": 0, "spacing": spacing,
            "font": "italic" if role == "river" else "serif",
            "path": relative, "path_offset": 50, "path_shift": shift,
            "upright": True,
        },
    }


def _regions(summary: dict[str, Any], realm: np.ndarray) -> list[dict[str, Any]]:
    result = []
    for index in sorted(int(value) for value in np.unique(realm) if int(value) >= 0):
        name = _names(summary, "realms").get(f"C{index + 1}")
        if not name:
            continue
        cells = int(np.count_nonzero(realm == index))
        row = _mask_candidate(
            f"realm:C{index + 1}", "regions", "region", name,
            realm == index, f"realm territory · {cells:,} cells", 1.45, .16)
        if row:
            result.append(row)
    return sorted(result, key=lambda row: -int(row["description"].split("·")[-1].split()[0].replace(",", "")))[:MAX_REGIONS]


def _terrain(world_dir: Path, physiographic: np.ndarray) -> list[dict[str, Any]]:
    report = read_json(world_dir / "physiography.json", {}) or {}
    rows = report.get("regions", []) if isinstance(report, dict) else []
    result = []
    for record in sorted((row for row in rows if isinstance(row, dict)),
                         key=lambda row: float(row.get("area_km2", 0) or 0), reverse=True):
        match = re.fullmatch(r"(?:phys_|land_)(\d+)", str(record.get("id", "")))
        name = _clean_name(record.get("name"))
        if not match or not name:
            continue
        index = int(match.group(1))
        area = float(record.get("area_km2", 0) or 0)
        label = _clean_name(record.get("label")) or "physiographic region"
        row = _mask_candidate(
            f"terrain:{record['id']}", "terrain", "terrain", name,
            physiographic == index, f"{label} · {area:,.0f} km²", 1.1, .08)
        if row:
            result.append(row)
        if len(result) >= MAX_TERRAIN:
            break
    return result


def _route_candidates(features: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for feature in features:
        props = feature.get("properties", {}) if isinstance(feature, dict) else {}
        kind = _clean_name(props.get("type"))
        normalized = kind.casefold().replace("_", " ")
        # The author's walls are lettered along their length as roads are.
        if "road" not in normalized and "sea lane" not in normalized and normalized != "wall":
            continue
        name = _clean_name(props.get("name"))
        geometry = feature.get("geometry", {})
        if not name or geometry.get("type") != "LineString":
            continue
        length = float(props.get("length_km", 0) or 0)
        route_class = (_clean_name(props.get("route_class"))
                       or _clean_name(props.get("kind_label")).casefold() or normalized)
        sea_lane = "sea lane" in normalized
        row = _path_candidate(
            f"route:{props.get('id', len(result))}", "routes", "road", name,
            geometry.get("coordinates"),
            f"Saved {normalized} · {route_class} · {length:,.0f} km",
            size=.78 if sea_lane else .72, spacing=.025,
            shift=-.7 if sea_lane else -.55)
        if row:
            result.append(row)
    return sorted(result, key=lambda row: row["label"].casefold())[:MAX_ROUTES]


def _join_reaches(chain: list[int], geometry: dict[int, list[list[float]]]) -> list[list[float]]:
    """The drawn course of reaches listed source first, as one line."""
    points: list[list[float]] = []
    for identifier in chain:
        part = list(geometry.get(identifier, []))
        if len(part) < 2:
            continue
        if points:
            direct = math.hypot(points[-1][0] - part[0][0], points[-1][1] - part[0][1])
            reverse = math.hypot(points[-1][0] - part[-1][0], points[-1][1] - part[-1][1])
            if reverse < direct:
                part.reverse()
            if part[0] == points[-1]:
                part = part[1:]
        points.extend(part)
    return points


def _river_candidates(summary: dict[str, Any], graph: dict[str, Any],
                      features: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each named river's name along its own course, as generation traced it
    (the graph's ``river_courses``): along its lowest traced river, from that
    river's farthest headwater to where it ends. A river that runs through
    lakes is offered again on each stretch above a lake, after every river's
    first offer."""
    from .hydrology_export import saved_course_reaches
    geometry = {}
    for feature in features:
        props = feature.get("properties", {}) if isinstance(feature, dict) else {}
        match = re.fullmatch(r"river_reach_(\d+)", str(props.get("id", "")))
        shape = feature.get("geometry", {})
        if match and shape.get("type") == "LineString":
            geometry[int(match.group(1))] = shape.get("coordinates", [])
    courses = saved_course_reaches(graph if isinstance(graph, dict) else {})
    order = ((summary.get("names") or {}).get("feature_order") or {}).get("rivers") \
        if isinstance(summary.get("names"), dict) else None
    result, above = [], []
    named = _names(summary, "rivers")
    for index, record in enumerate(summary.get("rivers", []) if isinstance(summary.get("rivers"), list) else [], 1):
        if len(result) >= MAX_RIVERS:
            break
        if not isinstance(record, dict):
            continue
        number = record["rank"] if isinstance(record.get("rank"), int) else index
        name = named.get(f"R{number}")
        measured = int(order[number - 1]) if order and number <= len(order) else number - 1
        members = courses.get(measured) or []
        if not name or not members:
            continue
        length = float(record.get("length_km", 0) or 0)
        discharge = float(record.get("discharge_m3s", 0) or 0)
        row = _path_candidate(
            f"river:R{number}", "rivers", "river", name, _join_reaches(members[0], geometry),
            f"Saved major river · {length:,.0f} km · {discharge:,.0f} m³/s",
            size=.78, spacing=.035, shift=-.7)
        if row:
            result.append(row)
            above.extend(
                (f"river:R{number}:{stretch}", name, members[stretch - 1],
                 f"Saved major river, above a lake it runs through · {length:,.0f} km")
                for stretch in range(2, len(members) + 1))
    for identifier, name, chain, description in above:
        if len(result) >= MAX_RIVERS:
            break
        row = _path_candidate(identifier, "rivers", "river", name, _join_reaches(chain, geometry),
                              description, size=.78, spacing=.035, shift=-.7)
        if row:
            result.append(row)
    return result


def catalog(world_dir: str | Path) -> dict[str, Any]:
    """Return read-only, editable label suggestions from saved map evidence."""
    root = Path(world_dir)
    summary = read_json(root / "world_summary.json", {}) or {}
    features_data = read_json(root / "world_features.geojson", {}) or {}
    graph = read_json(root / "hydrology_graph.json", {}) or {}
    features = features_data.get("features", []) if isinstance(features_data, dict) else []
    with np.load(root / "world_data.npz", allow_pickle=False) as archive:
        shape = np.asarray(archive["elevation"]).shape
        realm = np.asarray(archive["realm"]) if "realm" in archive.files else np.full(shape, -1)
        physiographic = (np.asarray(archive["physiographic_region"])
                         if "physiographic_region" in archive.files else np.full(shape, -1))
    own = []
    if (root / "own_regions.json").is_file():
        # The natural regions as the author edited them, and the author's
        # own regions beside the realms (world/own_regions.py).
        from .own_regions import natural_map, own_masks, own_regions
        try:
            edited = natural_map(str(root))
            if edited.shape == physiographic.shape:
                physiographic = edited
            masks = own_masks(str(root))
            for region in own_regions(str(root)):
                mask = masks.get(region["id"])
                if mask is None or mask.shape != shape:
                    continue
                row = _mask_candidate(
                    f"own:{region['id']}", "regions", "region", region["name"], mask,
                    f"your region · {float(region.get('area_km2') or 0):,.0f} km²", 1.3, .14)
                if row:
                    own.append(row)
        except (OSError, ValueError, KeyError):
            own = []
    candidates = [
        *_regions(summary, realm),
        *own[:MAX_REGIONS],
        *_terrain(root, physiographic),
        *_river_candidates(summary, graph, features),
        *_route_candidates(features),
    ]
    groups = [
        {"id": "regions", "label": "Realms and regions",
         "description": "Names follow an interior path through each saved realm territory."},
        {"id": "terrain", "label": "Terrain and natural regions",
         "description": "Names follow saved physiographic footprints, ordered by area."},
        {"id": "rivers", "label": "Major rivers",
         "description": "Names follow each named river's own course, as the build traced it."},
        {"id": "routes", "label": "Roads and sea lanes",
         "description": "Names follow the exact saved route geometry."},
    ]
    counts = {group["id"]: sum(row["group"] == group["id"] for row in candidates)
              for group in groups}
    return {
        "version": 1,
        "groups": [{**group, "count": counts[group["id"]]} for group in groups],
        "candidates": candidates,
        "total": len(candidates),
        "source": ("Saved realm and physiographic masks, canonical names, river graph "
                   "and geographic route geometry. Adding lettering does not rename or "
                   "change those records."),
    }

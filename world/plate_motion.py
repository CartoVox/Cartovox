"""Plate motions an author sets by hand: a bearing and a speed per plate.

Two doors lead here. An imported plate map's regions can each be given a
motion arrow on the import's plate guide page; those travel in the world's
tectonic intent (world/tectonic_intent.py, ``speed_cm_yr`` beside the
drift bearing). A built world's plates can be turned in the editor with the
Plate motion tool; each change is one sculpt record,
``{"mode": "plate_motion", "plate", "bearing_deg", "speed_cm_yr"}``, kept
in ``elevation_nudges`` so it is listed, switched off and undone like any
other edit, and read by the tectonics before a single boundary is classified
(``Tectonics(plate_motions=...)``).

Either way the motion becomes an Euler rotation fitted to the arrow on the
sphere: the pole lies a quarter turn from the plate's anchor, square to the
arrow, so the plate moves at the anchor exactly as drawn, and the angular
rate is the speed over the planet's radius. The classifier then reads every
boundary from the relative motion as it always has, so mountains rise where
plates now converge and rifts open where they part.

The anchor is the plate's own cell nearest its area-weighted centre: it sits
on the plate even when the plate is a crescent, and a whole-cell seam shift
moves it with the plate, so the editor (which sees the published frame) and
the tectonics (which run before the seam is moved) name the same ground.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Iterable, List, Mapping, Optional

import numpy as np

MODE = "plate_motion"

#: Earth-like speeds, cm/yr: the Eurasian plate creeps about 2, the Pacific
#: plate runs 7 to 10, and India reached about 15 before it met Asia.
SPEED_PRESETS = {"slow": 2.0, "typical": 5.0, "fast": 10.0}
MIN_SPEED_CM_YR = 0.5
#: The generator draws faster plates than Earth's (0.6 to 3.2 degrees per
#: Myr by default, about 7 to 36 cm/yr on an Earth-sized world, and up to
#: 5.5 for a fast brief), so the ceiling holds every plate it can make.
MAX_SPEED_CM_YR = 60.0
#: An editor record may name any plate a world can have.
MAX_PLATE_ID = 63


def omega_deg_per_myr(speed_cm_yr: float, radius_km: float) -> float:
    """The angular rate that moves ground at the anchor at this speed.

    1 cm/yr is 10 km/Myr; over the radius that is radians per Myr.
    """
    return math.degrees(float(speed_cm_yr) * 10.0 / max(float(radius_km), 1e-9))


def speed_cm_yr(omega_deg: float, radius_km: float) -> float:
    """The speed at a point a quarter turn from the pole, for an angular rate."""
    return math.radians(float(omega_deg)) * float(radius_km) / 10.0


def validate(operation: Mapping[str, Any]) -> Dict[str, Any]:
    """One editor record checked and tidied; a ValueError says what is wrong."""
    if not isinstance(operation, Mapping):
        raise ValueError("A plate motion must be an object")
    try:
        plate = int(operation.get("plate"))
        bearing = float(operation.get("bearing_deg"))
        speed = float(operation.get("speed_cm_yr"))
    except (TypeError, ValueError) as exc:
        raise ValueError("A plate motion needs a plate, a bearing and a speed") from exc
    if not 0 <= plate <= MAX_PLATE_ID:
        raise ValueError("A plate motion names a plate this world cannot have")
    if not math.isfinite(bearing):
        raise ValueError("A plate motion's bearing must be a number of degrees")
    if not (math.isfinite(speed) and MIN_SPEED_CM_YR <= speed <= MAX_SPEED_CM_YR):
        raise ValueError(f"A plate's speed must be between {MIN_SPEED_CM_YR:g} and "
                         f"{MAX_SPEED_CM_YR:g} cm/yr")
    out = dict(operation)
    out.update(plate=plate, bearing_deg=round(bearing % 360.0, 2),
               speed_cm_yr=round(speed, 2))
    return out


def is_motion(operation: Any) -> bool:
    return isinstance(operation, Mapping) and operation.get("mode") == MODE


def from_edits(operations: Iterable[Mapping[str, Any]]) -> Dict[int, Dict[str, float]]:
    """The motion each plate is given by the enabled records, in order: a
    later record for the same plate replaces an earlier one."""
    from .edit_schema import enabled_operations
    motions: Dict[int, Dict[str, float]] = {}
    for operation in enabled_operations(operations or []):
        if not is_motion(operation):
            continue
        row = validate(operation)
        motions[row["plate"]] = {"bearing_deg": row["bearing_deg"],
                                 "speed_cm_yr": row["speed_cm_yr"]}
    return motions


def anchor_index(xyz: np.ndarray, area: np.ndarray, mask: np.ndarray) -> Optional[int]:
    """The flat index of the plate cell nearest the plate's area-weighted
    centre, or None for a plate with no cells."""
    if not mask.any():
        return None
    centre = (xyz[mask] * area[mask, None]).sum(axis=0)
    norm = float(np.linalg.norm(centre))
    if norm < 1e-9:
        return int(np.flatnonzero(mask.reshape(-1))[0])
    score = np.where(mask, np.einsum("ijk,k->ij", xyz, centre / norm), -np.inf)
    return int(np.argmax(score))


def tangent(position: np.ndarray, bearing_deg: float) -> np.ndarray:
    """The unit compass direction at a point on the unit sphere."""
    x, y, z = (float(v) for v in position)
    lat = math.asin(max(-1.0, min(1.0, z)))
    lon = math.atan2(y, x)
    east = np.array([-math.sin(lon), math.cos(lon), 0.0])
    north = np.array([-math.sin(lat) * math.cos(lon), -math.sin(lat) * math.sin(lon),
                      math.cos(lat)])
    bearing = math.radians(float(bearing_deg))
    direction = north * math.cos(bearing) + east * math.sin(bearing)
    norm = float(np.linalg.norm(direction))
    if norm < 1e-9:
        direction = np.cross(position, np.array([1.0, 0.0, 0.0]))
        norm = float(np.linalg.norm(direction))
    return direction / max(norm, 1e-12)


def fitted_rotation(anchor: np.ndarray, bearing_deg: float, speed: float,
                    radius_km: float):
    """``(euler, omega_deg_per_myr)`` that moves ``anchor`` along the bearing
    at ``speed`` cm/yr: for a tangent v at r, (r x v) x r == v."""
    anchor = np.asarray(anchor, dtype=float)
    anchor = anchor / max(float(np.linalg.norm(anchor)), 1e-12)
    euler = np.cross(anchor, tangent(anchor, bearing_deg))
    euler /= max(float(np.linalg.norm(euler)), 1e-12)
    return euler, omega_deg_per_myr(speed, radius_km)


def motion_at(euler: np.ndarray, omega_deg: float, position: np.ndarray,
              radius_km: float) -> Dict[str, float]:
    """The bearing and speed a rotation gives the ground at a point."""
    position = np.asarray(position, dtype=float)
    velocity = math.radians(float(omega_deg)) * np.cross(np.asarray(euler, dtype=float), position)
    x, y, z = (float(v) for v in position)
    lat, lon = math.asin(max(-1.0, min(1.0, z))), math.atan2(y, x)
    east = float(np.dot(velocity, [-math.sin(lon), math.cos(lon), 0.0]))
    north = float(np.dot(velocity, [-math.sin(lat) * math.cos(lon),
                                    -math.sin(lat) * math.sin(lon), math.cos(lat)]))
    return {"bearing_deg": round(math.degrees(math.atan2(east, north)) % 360.0, 1),
            "speed_cm_yr": round(math.hypot(east, north) * float(radius_km) / 10.0, 2)}


#: What each saved boundary class is called in the editor's plate summary.
_BOUNDARY_SIDES = {1: "converge", 2: "converge", 3: "converge",
                   4: "diverge", 5: "diverge", 6: "transform"}


def world_plates(world_dir: str) -> Dict[str, Any]:
    """Each plate of a built world as the Plate motion tool shows it: where
    its arrow sits, the motion it has now, and how its boundaries divide
    between converging, pulling apart and sliding past."""
    from .manifest import read_json
    from .species_ranges import saved_radius_km
    from .sphere import Grid
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
        if "plate_id" not in saved.files:
            raise LookupError("This world has no saved plates")
        plate_id = np.asarray(saved["plate_id"]).astype(np.int32)
        boundary = (np.asarray(saved["boundary_type"]) if "boundary_type" in saved.files
                    else np.zeros(plate_id.shape, np.int8))
    radius = saved_radius_km(world_dir)
    height, width = plate_id.shape
    grid = Grid(width, height, radius)
    provenance = read_json(os.path.join(world_dir, "tectonic_provenance.json"), {}) or {}
    rotations = {int(row.get("id")): row for row in provenance.get("plates") or []
                 if isinstance(row, Mapping) and row.get("id") is not None}
    area = np.asarray(grid.cell_area_km2, dtype=float)
    total = float(area.sum())
    span = np.sqrt(area)
    plates: List[Dict[str, Any]] = []
    for identity in (int(v) for v in np.unique(plate_id) if v >= 0):
        mask = plate_id == identity
        index = anchor_index(grid.xyz, area, mask)
        if index is None:
            continue
        row, col = divmod(index, width)
        anchor = grid.xyz[row, col]
        entry: Dict[str, Any] = {
            "id": identity,
            "lat": round(float(np.degrees(grid.lat2d[row, col])), 3),
            "lon": round(float(np.degrees(grid.lon2d[row, col])), 3),
            "share": round(float(area[mask].sum()) / total, 4),
        }
        rotation = rotations.get(identity) or {}
        pole = rotation.get("euler_pole") or {}
        if isinstance(pole, Mapping) and rotation.get("angular_speed_deg_per_myr") is not None:
            lat, lon = math.radians(float(pole["latitude_deg"])), math.radians(float(pole["longitude_deg"]))
            euler = np.array([math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon),
                              math.sin(lat)])
            entry.update(motion_at(euler, float(rotation["angular_speed_deg_per_myr"]),
                                   anchor, radius))
        edges = {"converge": 0.0, "diverge": 0.0, "transform": 0.0}
        for code, side in _BOUNDARY_SIDES.items():
            edges[side] += float(span[mask & (boundary == code)].sum())
        entry["boundary_km"] = {key: round(value) for key, value in edges.items()}
        plates.append(entry)
    return {"schema_version": 1, "radius_km": radius, "plates": plates,
            "presets": dict(SPEED_PRESETS),
            "limits": {"min_cm_yr": MIN_SPEED_CM_YR, "max_cm_yr": MAX_SPEED_CM_YR}}


def drawn_mountains(reading_index: Optional[np.ndarray], class_ids: Iterable[str],
                    relief: Optional[np.ndarray], land: np.ndarray) -> np.ndarray:
    """Where an imported map draws its own mountains: the cells it reads as
    mountains, or, with heights to read, the highest tenth of its land."""
    land = np.asarray(land, dtype=bool)
    mountains = np.zeros(land.shape, dtype=bool)
    ids = list(class_ids)
    if reading_index is not None and "mountains" in ids:
        index = np.asarray(reading_index)
        if index.shape != land.shape:
            from .import_guides import _fit
            index = np.rint(_fit(index.astype(np.float32), *land.shape, nearest=True))
        mountains |= (index == ids.index("mountains")) & land
    if not mountains.any() and relief is not None and land.any():
        values = np.asarray(relief, dtype=float)
        if values.shape == land.shape:
            cut = float(np.percentile(values[land], 90))
            spread = float(np.percentile(values[land], 99) - np.percentile(values[land], 10))
            if spread > 1e-6:
                mountains = land & (values >= cut)
    return mountains


def mark_edge_mountains(edges: List[Dict[str, Any]], mountains: np.ndarray,
                        reach_cells: int = 2) -> None:
    """Give each edge point a fourth value, 1 where the author's mountains
    stand within ``reach_cells`` of it on the whole-planet canvas."""
    mountains = np.asarray(mountains, dtype=bool)
    if not mountains.any():
        return
    height, width = mountains.shape
    near = mountains.copy()
    for _ in range(max(0, int(reach_cells))):
        grown = near.copy()
        grown[1:] |= near[:-1]
        grown[:-1] |= near[1:]
        grown |= np.roll(near, 1, axis=1) | np.roll(near, -1, axis=1)
        near = grown
    for edge in edges:
        for point in edge.get("points") or []:
            row = int(min(height - 1, max(0, (90.0 - float(point[0])) / 180.0 * height)))
            col = int(((float(point[1]) + 180.0) / 360.0 * width)) % width
            point.append(1 if near[row, col] else 0)

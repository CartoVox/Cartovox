"""Author constraints on saved elevation; derived world systems still rebuild."""
from dataclasses import dataclass
import math
import os
import tempfile
from typing import Any, Mapping
import numpy as np
from .edit_schema import enabled_operations
from .sphere import Grid


#: Corners a drawn kept area may have.
MAX_POLYGON_VERTICES = 200


def protection_polygon(operation: Mapping[str, Any]) -> list[tuple[float, float]]:
    """A drawn area's corners as (lat, lon), longitudes unwrapped from the first.

    Unwrapped, a shape drawn across the date line is one shape. A shape that
    goes all the way round a pole has no inside on this map, so it is refused.
    """
    points = operation.get("polygon")
    if not isinstance(points, list) or not 3 <= len(points) <= MAX_POLYGON_VERTICES:
        raise ValueError(f"A kept area needs 3 to {MAX_POLYGON_VERTICES} corners")
    corners = []
    for point in points:
        try:
            lat, lon = float(point["lat"]), float(point["lon"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Each corner needs a latitude and longitude") from exc
        if not (math.isfinite(lat) and -90 <= lat <= 90 and math.isfinite(lon) and -180 <= lon <= 180):
            raise ValueError("Corner latitude must be -90 to 90 and longitude -180 to 180")
        corners.append((lat, lon))
    unwrapped = [corners[0]]
    for lat, lon in corners[1:]:
        step = lon - unwrapped[-1][1]
        while step > 180.0:
            step -= 360.0
        while step < -180.0:
            step += 360.0
        unwrapped.append((lat, unwrapped[-1][1] + step))
    closing = corners[0][1] - unwrapped[-1][1]
    while closing > 180.0:
        closing -= 360.0
    while closing < -180.0:
        closing += 360.0
    if abs(unwrapped[-1][1] + closing - unwrapped[0][1]) > 1e-9:
        raise ValueError("A kept area cannot go all the way round a pole")
    return unwrapped


def polygon_mask(grid: Grid, corners: list[tuple[float, float]]) -> np.ndarray:
    """The cells whose centres lie inside a drawn shape (even-odd rule).

    Row by row: where the edges cross the row's latitude, and the columns
    between each pair of crossings, tried at the shape's own longitudes and a
    turn of the world either side. The browser's sculpt engine does exactly
    this, on the same cell centres, so both keep the same cells.
    """
    lat_deg = np.asarray(grid.lat_deg, dtype=np.float64)
    lon_deg = np.asarray(grid.lon_deg, dtype=np.float64)
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    lats = [lat for lat, _ in corners]
    count = len(corners)
    for row in np.nonzero((lat_deg >= min(lats)) & (lat_deg <= max(lats)))[0]:
        y = float(lat_deg[row])
        crossings = []
        j = count - 1
        for i in range(count):
            yi, xi = corners[i]
            yj, xj = corners[j]
            if (yi > y) != (yj > y):
                crossings.append((xj - xi) * (y - yi) / (yj - yi) + xi)
            j = i
        crossings.sort()
        for start, end in zip(crossings[0::2], crossings[1::2]):
            for turn in (-360.0, 0.0, 360.0):
                first = int(np.searchsorted(lon_deg, start - turn, side="left"))
                last = int(np.searchsorted(lon_deg, end - turn, side="left"))
                mask[row, first:last] = True
    return mask


def _polygon_centre(corners: list[tuple[float, float]]) -> tuple[float, float, float]:
    lats = [lat for lat, _ in corners]
    lons = [lon for _, lon in corners]
    lat = (min(lats) + max(lats)) / 2.0
    lon = ((min(lons) + max(lons)) / 2.0 + 180.0) % 360.0 - 180.0
    reach = 0.0
    for c_lat, c_lon in corners:
        p1, p2 = math.radians(lat), math.radians(c_lat)
        dl = math.radians(c_lon - lon)
        h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        reach = max(reach, 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h))))
    return lat, lon, reach


def validate_sculpt_protection(operation: Mapping[str, Any]) -> tuple[float, float, float]:
    """Validate before a job can persist an invalid protection record.

    A disc gives its centre and radius; a drawn area its bounding centre and
    how far its farthest corner lies from it.
    """
    if operation.get("polygon") is not None:
        if operation.get("protection_scope", "sculpt") not in {"sculpt", "terrain"}:
            raise ValueError("Protection scope must be sculpt or terrain")
        return _polygon_centre(protection_polygon(operation))
    try:
        lat, lon, radius = (float(operation[key]) for key in
                            ("lat", "lon", "radius_km"))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Sculpt protection needs latitude, longitude and radius") from exc
    if not (math.isfinite(lat) and -90 <= lat <= 90
            and math.isfinite(lon) and -180 <= lon <= 180
            and math.isfinite(radius) and 10 <= radius <= 800):
        raise ValueError("Sculpt protection needs valid coordinates and a radius of 10–800 km")
    if operation.get("protection_scope", "sculpt") not in {"sculpt", "terrain"}:
        raise ValueError("Protection scope must be sculpt or terrain")
    return lat, lon, radius


def sculpt_protection_mask(grid: Grid, operation: Mapping[str, Any]) -> np.ndarray:
    """A bounded spherical area, including across the longitude seam/poles, or a drawn one."""
    if operation.get("polygon") is not None:
        validate_sculpt_protection(operation)
        return polygon_mask(grid, protection_polygon(operation))
    lat, lon, radius = validate_sculpt_protection(operation)
    latitude, longitude = math.radians(lat), math.radians(lon)
    centre = np.array([math.cos(latitude) * math.cos(longitude),
                       math.cos(latitude) * math.sin(longitude), math.sin(latitude)])
    distance = np.arccos(np.clip(np.einsum("ijk,k->ij", grid.xyz, centre), -1, 1))
    return distance * grid.radius_km <= radius


@dataclass
class TerrainProtection:
    mask: np.ndarray
    values: np.ndarray

    @classmethod
    def from_elevation(cls, grid, elevation, operations):
        selected = [op for op in enabled_operations(operations)
                    if op.get("mode") == "protect"
                    and op.get("protection_scope") == "terrain"]
        if not selected:
            return None
        if elevation.shape != (grid.h, grid.w) or not np.isfinite(elevation).all():
            raise ValueError("Preserved terrain needs a finite saved elevation grid at the current resolution")
        mask = np.zeros(elevation.shape, dtype=bool)
        for op in selected:
            mask |= sculpt_protection_mask(grid, op)
        return cls(mask, np.asarray(elevation[mask], dtype=np.float64).copy())

    @classmethod
    def from_world(cls, grid, world_dir, operations):
        selected = [op for op in enabled_operations(operations)
                    if op.get("mode") == "protect" and op.get("protection_scope") == "terrain"]
        if not selected:
            return None
        mask = np.zeros((grid.h, grid.w), dtype=bool)
        for operation in selected:
            mask |= sculpt_protection_mask(grid, operation)
        captured = np.zeros(mask.shape, dtype=bool)
        elevation = np.zeros(mask.shape, dtype=np.float64)
        snapshot = os.path.join(world_dir, "terrain_preservation.npz")
        if os.path.isfile(snapshot):
            with np.load(snapshot, allow_pickle=False) as saved:
                captured = saved["mask"]
                values = saved["values"]
                if (int(saved["version"].item()) != 1 or captured.dtype != np.bool_
                        or captured.shape != mask.shape
                        or float(saved["radius_km"].item()) != grid.radius_km
                        or values.shape != (int(captured.sum()),)
                        or not np.isfinite(values).all()):
                    raise ValueError("Saved terrain preservation snapshot does not match this world grid")
                elevation[captured] = values
        missing = mask & ~captured
        if missing.any() or not os.path.isfile(snapshot):
            path = os.path.join(world_dir, "world_data.npz")
            if not os.path.isfile(path):
                raise ValueError("Preserve terrain requires a saved numerical world")
            with np.load(path, allow_pickle=False) as saved:
                current = saved["elevation"]
                if current.shape != mask.shape or not np.isfinite(current).all():
                    raise ValueError("Preserved terrain needs a finite saved elevation grid at the current resolution")
                elevation[missing] = current[missing]
        return cls(mask, elevation[mask].copy())

    def save(self, world_dir, grid):
        """An authoritative, portable snapshot, captured with each revision."""
        fd, temporary = tempfile.mkstemp(prefix=".tmp-preservation-", dir=world_dir)
        try:
            with os.fdopen(fd, "wb") as output:
                np.savez_compressed(output, version=np.array(1), mask=self.mask,
                                    values=self.values, radius_km=np.array(grid.radius_km))
            os.replace(temporary, os.path.join(world_dir, "terrain_preservation.npz"))
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def restore(self, elevation):
        """Restore in place before the next solver reads the surface."""
        elevation[self.mask] = self.values
        return elevation

    def report(self, grid):
        return {"scope": "saved_elevation", "protected_cells": int(self.mask.sum()),
                "protected_area_km2": float(grid.cell_area_km2[self.mask].sum()),
                "dependent_systems_rebuilt": True}

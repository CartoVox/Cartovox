"""Author constraints on saved elevation; derived world systems still rebuild."""
from dataclasses import dataclass
import math
import os
import tempfile
from typing import Any, Mapping
import numpy as np
from .edit_schema import enabled_operations
from .sphere import Grid


def validate_sculpt_protection(operation: Mapping[str, Any]) -> tuple[float, float, float]:
    """Validate before a job can persist an invalid protection record."""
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
    """A bounded spherical area, including across the longitude seam/poles."""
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

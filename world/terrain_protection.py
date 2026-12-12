"""Author constraints on saved elevation; derived world systems still rebuild."""
from dataclasses import dataclass
import math
import os
import tempfile
from typing import Any, Mapping
import numpy as np
from .edit_schema import enabled_operations
from .sphere import Grid
from .windows_safe import replace_file


#: Corners a drawn kept area may have.
MAX_POLYGON_VERTICES = 200


def protection_polygon(operation: Mapping[str, Any], what: str = "A kept area"
                       ) -> list[tuple[float, float]]:
    """A drawn area's corners as (lat, lon), longitudes unwrapped from the first.

    Unwrapped, a shape drawn across the date line is one shape. A shape that
    goes all the way round a pole has no inside on this map, so it is refused.
    ``what`` names the shape in the errors (a filled sculpt polygon uses this
    too).
    """
    points = operation.get("polygon")
    if not isinstance(points, list) or not 3 <= len(points) <= MAX_POLYGON_VERTICES:
        raise ValueError(f"{what} needs 3 to {MAX_POLYGON_VERTICES} corners")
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
        raise ValueError(f"{what} cannot go all the way round a pole")
    return unwrapped


def polygon_mask(grid: Grid, corners: list[tuple[float, float]]) -> np.ndarray:
    """The cells whose centres lie inside a drawn shape (even-odd rule).

    Row by row: where the edges cross the row's latitude, and the columns
    between each pair of crossings, tested on every longitude turn
    intersecting the interval. The browser's sculpt engine does exactly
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
            first_turn = math.ceil((start - lon_deg[-1]) / 360.0)
            last_turn = math.floor((end - lon_deg[0]) / 360.0)
            for winding in range(first_turn, last_turn + 1):
                turn = winding * 360.0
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
    _validate_blend(operation)
    if operation.get("footprint") is not None:
        # An exact kept footprint: a selected feature's own cells, such as a
        # kept river's valley (world/feature_terrain.py). Its centre and
        # radius are the footprint's centroid and equivalent radius.
        from .terrain_footprint import ENCODING
        footprint = operation.get("footprint")
        if not isinstance(footprint, Mapping) or footprint.get("encoding") != ENCODING:
            raise ValueError("A kept footprint must be an encoded cell mask")
        if operation.get("protection_scope", "sculpt") not in {"sculpt", "terrain"}:
            raise ValueError("Protection scope must be sculpt or terrain")
        try:
            lat, lon, radius = (float(operation[key]) for key in ("lat", "lon", "radius_km"))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("A kept footprint needs its centre and equivalent radius") from exc
        if not (math.isfinite(lat) and -90 <= lat <= 90 and math.isfinite(lon)
                and -180 <= lon <= 180 and math.isfinite(radius) and radius > 0):
            raise ValueError("A kept footprint needs a valid centre and radius")
        return lat, lon, radius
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


#: How wide a kept area's soft edge may be.
MAX_BLEND_KM = 500.0
#: The band is at most this many grid steps wide, whatever the resolution.
MAX_BLEND_STEPS = 64
#: Neighbour order for growing the band: edges first, then corners. Both
#: engines take a new cell's edge height from the first of these that
#: reaches it, so they agree cell for cell.
BLEND_OFFSETS = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))


def _validate_blend(operation: Mapping[str, Any]) -> float:
    value = operation.get("blend_km")
    if value in (None, 0, 0.0):
        return 0.0
    try:
        blend = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("A soft edge needs a width in kilometres") from exc
    if not (math.isfinite(blend) and 0.0 <= blend <= MAX_BLEND_KM):
        raise ValueError(f"A soft edge is 0 to {MAX_BLEND_KM:.0f} km wide")
    if blend and operation.get("protection_scope") != "terrain":
        raise ValueError("Only preserved terrain has a soft edge")
    return blend


def blend_steps(grid: Grid, blend_km: float) -> int:
    """The band's width in grid steps: a step is one cell north to south."""
    # floor(x + 0.5), not round(): the browser rounds halves up, Python to even.
    return max(1, min(MAX_BLEND_STEPS, int(math.floor(float(blend_km) / (math.pi * grid.radius_km / grid.h) + 0.5))))


def soften_kept_edges(grid: Grid, out: np.ndarray, operations, kept: np.ndarray) -> None:
    """Fade the ground around each softened kept area toward its edge, in place.

    A kept area holds its saved ground exactly, so an edit beside it ends in
    a step. With a soft edge, the band outside it -- grown one grid step at a
    time, each new cell taking the height of the kept cell it grew from --
    is pulled toward that height: all the way at the edge, not at all past
    the band. Kept cells, this area's and every other's, never move.
    """
    h, w = out.shape
    for operation in enabled_operations(operations):
        if not (operation.get("mode") == "protect" and operation.get("protection_scope") == "terrain"):
            continue
        blend = _validate_blend(operation)
        if not blend:
            continue
        steps = blend_steps(grid, blend)
        source = sculpt_protection_mask(grid, operation)
        if not source.any():
            continue
        value = np.where(source, out, 0.0)
        reached = kept | source
        distance = np.zeros(out.shape, dtype=np.int32)
        frontier = source
        for step in range(1, steps + 1):
            new = np.zeros(out.shape, dtype=bool)
            for dr, dc in BLEND_OFFSETS:
                moved = np.zeros(out.shape, dtype=bool)
                taken = np.zeros(out.shape, dtype=np.float64)
                rows = slice(max(0, dr), h + min(0, dr))
                src_rows = slice(max(0, -dr), h - max(0, dr))
                moved[rows] = np.roll(frontier[src_rows], dc, axis=1)
                taken[rows] = np.roll(value[src_rows], dc, axis=1)
                claim = moved & ~reached & ~new
                value[claim] = taken[claim]
                new |= claim
            if not new.any():
                break
            distance[new] = step
            reached |= new
            frontier = new
        band = distance > 0
        weight = distance[band] / float(steps + 1)
        out[band] = value[band] + (out[band] - value[band]) * weight


def sculpt_protection_mask(grid: Grid, operation: Mapping[str, Any]) -> np.ndarray:
    """A bounded spherical area, including across the longitude seam/poles, a
    drawn one, or a selected feature's exact footprint."""
    if operation.get("footprint") is not None:
        from .terrain_footprint import decode_mask
        validate_sculpt_protection(operation)
        footprint = operation["footprint"]
        if (operation.get("feature_type") == "lake"
                and operation.get("action") == "keep"
                and ((footprint.get("height"), footprint.get("width")) != (grid.h, grid.w)
                     or operation.get("source_radius_km") != grid.radius_km)):
            raise ValueError("A kept lake basin requires its original saved grid resolution and planet radius")
        return decode_mask(footprint, (grid.h, grid.w))
    if operation.get("polygon") is not None:
        validate_sculpt_protection(operation)
        return polygon_mask(grid, protection_polygon(operation))
    lat, lon, radius = validate_sculpt_protection(operation)
    if getattr(grid, "plane", False):
        from .sculpt_sheet import offsets
        return grid.inside & (np.hypot(*offsets(grid, lat, lon)) <= radius)
    latitude, longitude = math.radians(lat), math.radians(lon)
    centre = np.array([math.cos(latitude) * math.cos(longitude),
                       math.cos(latitude) * math.sin(longitude), math.sin(latitude)])
    distance = np.arccos(np.clip(np.einsum("ijk,k->ij", grid.xyz, centre), -1, 1))
    return distance * grid.radius_km <= radius


def _built_heights(grid, operations):
    """Built islands' cells and heights (world/built_islands), or None."""
    from .built_islands import held_heights
    return held_heights(grid, operations)


def _fixed_heights(grid, operations):
    """Exact levels of authored outlet cuts and built platforms."""
    from .terrain_footprint import decode_mask

    built = _built_heights(grid, operations)
    cuts = [op for op in enabled_operations(operations)
            if op.get("mode") == "footprint_target" and op.get("basin_outlet") is True]
    if not cuts:
        return built
    shape = (grid.h, grid.w)
    cells = np.zeros(shape, dtype=bool)
    heights = np.zeros(shape, dtype=np.float64)
    for op in cuts:
        selected = decode_mask(op["footprint"], shape)
        target = float(op["target_m"])
        if not np.isfinite(target):
            raise ValueError("An outlet height must be finite")
        heights[selected] = target
        cells |= selected
    if built is not None:
        built_cells, built_heights = built
        heights[built_cells] = built_heights[built_cells]
        cells |= built_cells
    return cells, heights


@dataclass
class TerrainProtection:
    mask: np.ndarray
    values: np.ndarray
    #: What the world saves: the kept ground where it was drawn, before a
    #: moved island took any of it along (:meth:`carried`).
    drawn: "TerrainProtection | None" = None

    @classmethod
    def from_elevation(cls, grid, elevation, operations):
        selected = [op for op in enabled_operations(operations)
                    if op.get("mode") == "protect"
                    and op.get("protection_scope") == "terrain"]
        built = _fixed_heights(grid, operations)
        if not selected and built is None:
            return None
        if elevation.shape != (grid.h, grid.w) or not np.isfinite(elevation).all():
            raise ValueError("Preserved terrain needs a finite saved elevation grid at the current resolution")
        mask = np.zeros(elevation.shape, dtype=bool)
        for op in selected:
            mask |= sculpt_protection_mask(grid, op)
        return cls._with_built(mask, np.asarray(elevation, dtype=np.float64), built)

    @classmethod
    def _with_built(cls, mask, elevation, built):
        """Kept cells hold ``elevation``; a built island's hold its height."""
        if built is None:
            return cls(mask, np.asarray(elevation[mask], dtype=np.float64).copy())
        cells, heights = built
        held = np.where(cells, heights, elevation)
        mask = mask | cells
        return cls(mask, np.asarray(held[mask], dtype=np.float64).copy())

    @classmethod
    def from_world(cls, grid, world_dir, operations):
        selected = [op for op in enabled_operations(operations)
                    if op.get("mode") == "protect" and op.get("protection_scope") == "terrain"]
        built = _fixed_heights(grid, operations)
        if not selected and built is None:
            return None
        if not selected:
            # Only built islands: they hold their own height, not the saved
            # ground, so no snapshot or saved world is read.
            return cls._with_built(np.zeros((grid.h, grid.w), dtype=bool),
                                   np.zeros((grid.h, grid.w), dtype=np.float64), built)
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
        return cls._with_built(mask, elevation, built)

    def whole(self, shape):
        """(mask, values) as whole-grid arrays, to be carried."""
        values = np.zeros(shape, dtype=np.float64)
        values[self.mask] = self.values
        return self.mask.copy(), values

    def carried(self, mask, values):
        """Hold ``mask`` at ``values`` from here on: kept ground a moved
        island took along (world/island_moves.apply). The snapshot saved
        stays the ground as drawn, which the edit list moves again on every
        rebuild."""
        if self.drawn is None:
            self.drawn = TerrainProtection(self.mask.copy(), self.values.copy())
        self.mask = mask
        self.values = np.asarray(values[mask], dtype=np.float64).copy()

    def save(self, world_dir, grid):
        """An authoritative, portable snapshot, captured with each revision."""
        drawn = self.drawn or self
        fd, temporary = tempfile.mkstemp(prefix=".tmp-preservation-", dir=world_dir)
        try:
            with os.fdopen(fd, "wb") as output:
                np.savez_compressed(output, version=np.array(1), mask=drawn.mask,
                                    values=drawn.values, radius_km=np.array(grid.radius_km))
            replace_file(temporary, os.path.join(world_dir, "terrain_preservation.npz"))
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

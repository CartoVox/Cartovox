"""The climate of a region world read where the region lies.

A region world is simulated on a whole planet and shows its author the
region alone. The Climate panel's readings (world/climate_lab.py: a season's
range and mean, and what a change of climate did) are taken here over the
region: from the region's own built map where that map holds the field, and
otherwise from the planet's saved cells inside the region.

Every other world has no window (:func:`window` is None) and keeps its
whole-world reading.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import numpy as np

from .flat_closer import on_world_sheet

#: Points along each side at which the planet's own cells are read.
LATTICE = 160

_MAPS: Dict[Tuple[str, ...], Tuple[float, Dict[str, Any]]] = {}
MAPS_KEPT = 4


class Window:
    """The region (or a one-sided disc) a world opens on."""

    def __init__(self, world_dir: str, rid: str, level: str, plan: Mapping[str, Any], disc=None):
        self.dir, self.rid, self.level, self.plan, self.disc = world_dir, rid, level, plan, disc
        frame = plan["steps"][-1].frame
        steps = (np.arange(LATTICE) + 0.5) / LATTICE
        across, down = np.meshgrid(steps, steps)
        lat, lon = frame.lonlat_at(across, down)
        lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
        keep = np.isfinite(lat) & np.isfinite(lon)
        if disc is not None:
            keep &= np.hypot(frame.x_min_km + across * frame.w * frame.cell_km,
                             frame.y_max_km - down * frame.h * frame.cell_km) <= float(disc["rim_km"])
        self.lat, self.lon = lat[keep], lon[keep]

    @property
    def scope(self) -> str:
        return "disc" if self.disc is not None else "region"

    def cells(self, shape: Sequence[int]) -> Tuple[np.ndarray, np.ndarray]:
        """The planet's cell under each point, on a grid of ``shape``. The
        points are evenly spread on an equal-area plane, so a plain mean over
        them is the mean over the region."""
        height, width = shape
        rows = np.clip(((90.0 - self.lat) / 180.0 * height).astype(int), 0, height - 1)
        return rows, np.floor((self.lon + 180.0) / 360.0 * width).astype(int) % width

    def covers(self, shape: Sequence[int]) -> np.ndarray:
        """Which cells of a planet's grid of ``shape`` lie in the region: those
        whose centre does, and any cell a point falls in, so a region smaller
        than one cell still has it."""
        height, width = shape
        frame = self.plan["steps"][-1].frame
        lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
        lon = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
        with np.errstate(all="ignore"):
            across, down = frame.fractions(lat[:, None], lon[None, :])
            out = (across >= 0) & (across <= 1) & (down >= 0) & (down <= 1)
            if self.disc is not None:
                out &= np.hypot(frame.x_min_km + across * frame.w * frame.cell_km,
                                frame.y_max_km - down * frame.h * frame.cell_km) <= float(self.disc["rim_km"])
        out = np.array(np.broadcast_to(out, (height, width)))
        out[self.cells(shape)] = True
        return out

    def built(self, names: Sequence[str]) -> Optional[Dict[str, np.ndarray]]:
        """The region's own map of ``names`` at its first simulated step, one
        value a cell of the region, or None while it is not built from the
        world as it is now."""
        from . import region_generation as rg
        from . import region_maps as rm
        try:
            stamp = os.path.getmtime(rg.build_path(self.dir, self.rid, self.level))
            names = tuple(sorted(set(names)))
            key = (os.path.realpath(self.dir), self.rid, self.level, *names)
            spec = rm.read_spec(self.dir, self.rid)
            if rg.level_status(self.dir, spec, self.level, plan=self.plan)["status"] != "generated":
                return None
            kept = _MAPS.get(key)
            if kept is not None and kept[0] == stamp:
                return kept[1]
            fields = rg.level_fields(self.dir, self.rid, self.level, names, step=0, plan=self.plan)
        except (OSError, ValueError, KeyError):
            return None
        if any(name not in fields for name in names):
            return None
        first, last = self.plan["steps"][0].frame, self.plan["steps"][-1].frame
        x = first.x_min_km + (np.arange(first.w) + 0.5) * first.cell_km
        y = first.y_max_km - (np.arange(first.h) + 0.5) * first.cell_km
        if self.disc is not None:
            inside = np.hypot(x[None, :], y[:, None]) <= float(self.disc["rim_km"])
        else:
            # The first step's frame may reach a cell past the region's edge.
            inside = (((x > last.x_min_km) & (x < last.x_min_km + last.w * last.cell_km))[None, :]
                      & ((y < last.y_max_km) & (y > last.y_max_km - last.h * last.cell_km))[:, None])
        if not inside.any():
            return None
        out = {name: np.asarray(fields[name])[inside] for name in names}
        while len(_MAPS) >= MAPS_KEPT:
            del _MAPS[next(iter(_MAPS))]
        _MAPS[key] = (stamp, out)
        return out


@on_world_sheet(0)
def window(world_dir: str) -> Optional[Window]:
    """The part of the planet a region world or a one-sided disc shows, or
    None for every other world (a two-sided disc shows its whole globe)."""
    from . import region_maps as rm
    from .disc_worlds import disc_of, two_sided
    from .manifest import load_manifest
    from .region_worlds import MANIFEST_KEY
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    if not isinstance(record, Mapping) or not record.get("region") or not record.get("level"):
        return None
    disc = disc_of(world_dir)
    if disc is not None and two_sided(disc):
        return None
    rid, level = str(record["region"]), str(record["level"])
    try:
        plan = rm.plan_level(world_dir, rm.read_spec(world_dir, rid), level)
        found = Window(world_dir, rid, level, plan, disc)
    except (OSError, ValueError, KeyError):
        return None
    return found if found.lat.size else None

"""Move island on a continent map (Sculpt on a continent, as on a region
map, world/region_island_moves.py).

The author clicks an island on a continent map, drags it and turns it, and
Apply makes it one edit of the world's list:

- **A world landmass.** When the island is the continent's view of land the
  world holds (``region_island_moves.WORLD_SHARE`` of the fine land on that
  landmass's world cells is this island), the edit is the world's own
  ``island_move`` record, traced on the world's cells as the Sculptor traces
  one, with ``made_on`` naming the continent. The continent follows the
  world when it is brought up to date.
- **An island only the continent holds.** The edit is a continent fold with
  ``tool: "move_island"``: the island's ground, its share and the sea floor
  under it, kept on the continent's own cells in its plane, as a region
  island's are. Its change, averaged over each world cell, is the fold, so
  the continent keeps every world cell's mean; laid on the continent's tiles
  (``continent_sculpt.lay_on``) its set-down land stands even where the
  world is open sea.

Nothing here writes a file.
"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any, Dict, Mapping, Sequence

import numpy as np

from . import continent_sculpt as cs
from . import island_moves
from . import region_island_moves as rim


def _continent(world_dir: str, number: int) -> Dict[str, Any]:
    """The continent's frame, its stored heights and which cells are
    stored, once it is generated and up to date."""
    from . import continent_generation as gen
    from . import continents as cn
    from .continent_views import arrays
    record = cn.continent_record(world_dir, number)
    if record.get("status") != "generated":
        raise LookupError("Update this continent map before sculpting on it"
                          if record.get("status") == "out_of_date"
                          else "Generate this continent map before sculpting on it")
    analysis = cn.analyse(world_dir)
    frame = cn._find(analysis, number)["frames"][gen.LEVEL].frame
    z = np.asarray(arrays(world_dir, number, ["elevation"])["elevation"], dtype=np.float64)
    known = np.isfinite(frame.lat_deg) & np.isfinite(frame.lon_deg) & np.isfinite(z)
    where = {"map": "continent", "number": int(number), "level": gen.LEVEL,
             "detail_km": round(float(frame.cell_km), 4)}
    return {"grid": analysis["grid"], "frame": frame, "z": np.nan_to_num(z), "known": known,
            "where": where}


def _picked(world_dir: str, number: int, lat: float, lon: float) -> Dict[str, Any]:
    """The island under (lat, lon) on the continent: the world's landmass
    it is the view of (None when only the continent holds it), and the
    island with the cells round it, cut out of the continent's ground."""
    found = _continent(world_dir, number)
    frame, z, known = found["frame"], found["z"], found["known"]
    cell = rim._cell_of(frame, lat, lon)
    if cell is None or not (known[cell] and z[cell] > 0.0):
        raise ValueError("Click on land to pick up an island")
    island = rim._island(z, known, cell)
    found["world"] = rim._world_landmass(found["grid"], rim._world_heights(world_dir),
                                         SimpleNamespace(frame=frame), z, known, island)
    rows, cols = np.nonzero(island)
    margin = rim.MAX_SHELF_CELLS + 2
    r0, r1 = max(0, int(rows.min()) - margin), min(frame.h, int(rows.max()) + margin + 1)
    c0, c1 = max(0, int(cols.min()) - margin), min(frame.w, int(cols.max()) + margin + 1)
    found["bounds"] = (r0, r1, c0, c1)
    found["cut"] = (z[r0:r1, c0:c1], known[r0:r1, c0:c1], island[r0:r1, c0:c1])
    return found


def pick(world_dir: str, number: int, lat: float, lon: float, scope: str = "one") -> Dict[str, Any]:
    """The island under (lat, lon) on continent ``number``'s map, picked up.

    ``kind`` "world": the world's own landmass, with the ``island_move``
    record to set down. ``kind`` "continent": an island only the continent
    holds; :func:`move` makes its edit. Both give the outline to hold it by,
    one cell out from its coast, and its middle, in the continent's cells.
    ``scope`` is what of an authored chain goes along
    (``region_island_moves.SCOPES``). Reads only."""
    found = _picked(world_dir, number, float(lat), float(lon))
    frame = found["frame"]
    if found["world"] is not None:
        return rim.world_pick(world_dir, found["grid"], found["world"], found["where"], frame,
                              rim.chain_scope(scope))
    if rim.chain_scope(scope) != "one":
        rim._refuse_chain()
    _z, known, island = found["cut"]
    rim._whole(island, known)
    r0, _r1, c0, _c1 = found["bounds"]
    source = rim._plane_centre(frame, island, r0, c0)
    return {"kind": "continent", "pick": {"lat": float(lat), "lon": float(lon)},
            "source": source, "made_on": found["where"],
            "area_km2": round(float(island.sum()) * frame.cell_km ** 2, 3),
            "outline_cells": [[x + c0, r + r0] for x, r in rim._outline(island)],
            "centre_cells": rim.on_cells(frame, [(source["lat"], source["lon"])])[0]}


def move(world_dir: str, number: int, raw: Mapping[str, Any],
         pending: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """A continent island picked at ``raw["pick"]`` set down at
    ``raw["target"]``, turned ``raw["rotation_deg"]``: the world's edit (a
    fold with its ``move``, kept on the continent's cells), as
    :func:`world.continent_sculpt.fold` makes one for a stroke, and what it
    comes to on both maps. Reads only."""
    if not isinstance(raw, Mapping):
        raise ValueError("A continent edit is an object")
    picked = island_moves._point(raw.get("pick"), "picked")
    found = _picked(world_dir, number, *picked)
    if found["world"] is not None:
        raise ValueError("This island is the world's own landmass: it moves with the world")
    z_cut, known_cut, island = found["cut"]
    rim._whole(island, known_cut)
    frame, grid, z, known = found["frame"], found["grid"], found["z"], found["known"]
    r0, _r1, c0, _c1 = found["bounds"]
    from .continent_views import arrays
    r0, r1, c0, c1 = found["bounds"]
    rocks = {name: np.asarray(value)[r0:r1, c0:c1]
             for name, value in arrays(world_dir, number, list(rim.ROCK_FIELDS)).items()}
    edit = rim.move_edit(frame, z_cut, known_cut, island, r0, c0, found["where"], raw, rocks)
    every = cs.world_cells(grid, np.nan_to_num(frame.lat_deg), np.nan_to_num(frame.lon_deg))
    counts = np.bincount(every[known], minlength=grid.w * grid.h)
    from .craters import world_gravity_ms2
    summary = rim.folded(edit, frame, grid, counts, pending,
                         lambda rows, cols: (z[rows, cols], known[rows, cols]),
                         world_gravity_ms2(world_dir))
    supplied = str(raw.get("id") or "")
    edit["id"] = supplied if supplied.startswith("edit_") else cs._edit_id(edit)
    summary["world_cell_km"] = round(math.pi * float(grid.radius_km) / grid.h, 1)
    return {"record": edit, "summary": summary}

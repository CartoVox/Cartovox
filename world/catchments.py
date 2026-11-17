"""Catchment divides: where one river system's ground ends and the next begins.

Every land cell already belongs to one outlet-defined basin,
``drainage_basin_id``: ``Hydrology._label_drainage_basins`` follows the
channel forest's receivers from the cell to the sea, a lake with no outlet or
a closed hollow, passing through open lakes to their outlet. Its identity
is that terminal's native cell plus one; area rank is separate. A divide is an edge between two land
cells of different basins. Nothing here is saved: a divide is read off the
saved basin field whenever it is wanted, so it can never disagree with it.

An edit that moves a river's course or adds a tributary changes the basin
it lies in; one that crosses a divide hands ground from one river system to
another (a capture). ``path_basins`` says which basins a line passes through
and where it crosses, so such an edit can say so before it is applied.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

import numpy as np


def divide_cells(basin_id: np.ndarray, land: np.ndarray, *,
                 basins: Optional[Iterable[int]] = None, frame=None) -> np.ndarray:
    """Land cells on a divide: both sides of every edge between two basins.

    Edges are the four sides of a cell; longitude wraps where the map's
    ``frame`` does (the world's own grid when None). ``basins`` limits
    the divides to edges whose two sides are both in that set, which is how
    a map showing only some watersheds draws only their divides.
    """
    basin = np.asarray(basin_id, dtype=np.int64)
    valid = np.asarray(land, dtype=bool) & (basin > 0)
    if basins is not None:
        valid &= np.isin(basin, np.fromiter(basins, dtype=np.int64))
    divide = np.zeros(basin.shape, dtype=bool)
    from .frames import shift_x
    east = valid & shift_x(valid, -1, frame) & (basin != shift_x(basin, -1, frame))
    divide |= east | shift_x(east, 1, frame)
    south = valid[:-1] & valid[1:] & (basin[:-1] != basin[1:])
    divide[:-1] |= south
    divide[1:] |= south
    return divide


def path_basins(basin_id: np.ndarray, cells: Iterable[int]) -> Dict[str, Any]:
    """The basins a line of cells passes through, and where it crosses.

    ``cells`` are flat indices in the order the line runs; sea cells (basin
    0) are skipped. ``basins`` lists each basin once, in the order the line
    first enters it; ``crossings`` gives the position along ``cells`` of each
    step from one basin into another.
    """
    flat = np.asarray(basin_id, dtype=np.int64).reshape(-1)
    order: List[int] = []
    crossings: List[Dict[str, int]] = []
    previous = 0
    for index, cell in enumerate(cells):
        value = int(flat[int(cell)])
        if value <= 0:
            continue
        if value not in order:
            order.append(value)
        if previous and value != previous:
            crossings.append({"index": index, "from": previous, "to": value})
        previous = value
    return {"basins": order, "crossings": crossings}

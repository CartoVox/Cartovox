"""Many cell inspections of one world, from one reading of it.

One inspector click reads the world afresh, which is right for one click. A
book of dossiers is hundreds of clicks (a player vault of a Sketch world is 528
pages), and each one hashed the whole archive twice, decoded whole fields to
keep one tile of each, parsed the world summary again and drew every road's
full-grid footprint to ask whether it passed through one cell: 43.8 s for 528
pages at Sketch, and minutes more at Full. Inside :func:`cell_scope` the
archive is pinned and checked once, each field is decoded once, each report
parsed once and the roads indexed by cell once. Memory is bounded by what the
scope reads and freed when it closes.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Tuple

import numpy as np

from .cell_data import pinned_cell_data


class CellScope:
    def __init__(self, world_dir: str, data: Any):
        self.world_dir = world_dir
        self.data = data
        self._json: Dict[str, dict] = {}
        self._routes: Optional[List[dict]] = None
        self._route_cells: Dict[Tuple[int, int], List[int]] = {}

    def json(self, path: str) -> dict:
        """A report as ``cell_inspector._read_json`` reads it, parsed once.

        The same object is handed to every caller in the scope, so callers
        read it and never change it.
        """
        if path not in self._json:
            from .cell_inspector import _read_json
            self._json[path] = _read_json(path)
        return self._json[path]

    def summary(self) -> dict:
        return self.json(os.path.join(self.world_dir, "world_summary.json"))

    def routes_at(self, row: int, col: int, shape: Tuple[int, int]) -> List[dict]:
        """The routes ``feature_routes.routes_at_cell`` would find, from an index."""
        if self._routes is None:
            from .feature_routes import _line_mask, saved_routes
            from .manifest import read_json
            config = read_json(os.path.join(self.world_dir, "world_config.json"), {}) or {}
            radius = max(2, int(config.get("road_coarsen", 4)) // 2 + 1)
            self._routes = saved_routes(self.world_dir, shape)
            for index, route in enumerate(self._routes):
                rows, cols = np.nonzero(_line_mask(route["path"], shape, radius))
                for cell in zip(rows.tolist(), cols.tolist()):
                    self._route_cells.setdefault(cell, []).append(index)
        return [self._routes[index] for index in self._route_cells.get((int(row), int(col)), ())]


@contextmanager
def cell_scope(world_dir: str) -> Iterator[CellScope]:
    """Pin a world's archive and reports for many cell inspections."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")
    with pinned_cell_data(path) as data:
        yield CellScope(world_dir, data)

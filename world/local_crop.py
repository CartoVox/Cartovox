"""The edited basins of a local rebuild, cut out of the world grid.

A local rebuild (world/local_rebuild.py) settles the lakes of the basins an
edit reaches again, to cut their outlets (world/basin_outlets.py). The lakes
it reads are those basins' own: every basin within a cell of the edit and
the channels below it to the sea are in the water footprint
(world/edit_influence.py). Settled over the whole world, most of a settle is
whole-grid passes (half a second at Quick, every time), for lakes thousands
of kilometres from the edit. Here the footprint and a margin of ground round
it are cut out of the grid (:class:`Crop`) and settled on their own, on a
grid of just those cells (:func:`crop_grid`), and the lakes it gives are put
back on the world's cells (:func:`Crop.settled`).

The crop's edge is not the world's: water at it reads the cells across the
crop, not its real neighbours. A lake the edit reaches that comes within
:data:`EDGE_CELLS` of it (or whose spill path does) reads that edge, and the
whole world is settled instead; lakes of the margin are left out. A crop
past :data:`MAX_SHARE` of the world's cells is not worth cutting. Every
reading of the crop is the world's own reading of those cells, apart from
what a settle measures over the whole grid: the shields' share of the crust
the rock's permeability is scaled by is the world's (``shield_scale``).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any, Optional

import numpy as np

from .sphere import Grid

#: Cells of ground round the footprint a crop takes in.
HALO_CELLS = 16
#: A lake or spill path the edit reaches this close to the crop's edge reads
#: ground across the crop, not its own: a wider crop is tried once
#: (:meth:`Crop.wider`), then the whole world is settled.
EDGE_CELLS = 3
#: Past this share of the world's cells the whole world is settled.
MAX_SHARE = 0.25


def crop_grid(parent: Grid, row0: int, row1: int, cols: np.ndarray) -> Grid:
    """Rows ``row0:row1`` and columns ``cols`` of ``parent`` as a grid of
    their own: their latitudes, longitudes and sizes are the world's. It is
    a :class:`Grid` (the native water readers take no other), so every
    neighbourhood still wraps, now at the crop's edges (:class:`Crop`)."""
    grid = Grid.__new__(Grid)
    grid.w = int(len(cols))
    grid.h = int(row1 - row0)
    grid.radius_km = parent.radius_km
    grid.gpu_backend = getattr(parent, "gpu_backend", None)
    grid.lat_deg = np.asarray(parent.lat_deg)[row0:row1]
    grid.lon_deg = np.asarray(parent.lon_deg)[cols]
    grid.lat = np.deg2rad(grid.lat_deg)
    grid.lon = np.deg2rad(grid.lon_deg)
    grid.dlat_km = parent.dlat_km
    # From one column to the next, radians.
    grid.lon_step = getattr(parent, "lon_step", 2.0 * np.pi / parent.w)
    grid._drawing = False
    # The world's cell widths: a crop is as many columns of the same sphere.
    dlon_km = 2.0 * np.pi * parent.radius_km / parent.w * np.cos(grid.lat2d)
    np.maximum(dlon_km, 1e-6, out=dlon_km)
    grid.__dict__["dlon_km"] = dlon_km
    for name in ("lon2d", "lat2d_deg", "lon2d_deg", "xyz", "cell_area_km2", "total_area_km2"):
        getattr(grid, name)
    return grid


class _View:
    """An object of the world (a climate, the ice, the plates) read on a crop:
    each of its grids is cut to it, everything else is read as it is."""

    def __init__(self, crop: "Crop", source: Any):
        self._crop = crop
        self._source = source

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        value = self._crop.cut_any(getattr(self._source, name))
        self.__dict__[name] = value
        return value


class _MappingView(Mapping):
    """A mapping of the world's (a climate's seasons) read on a crop, value
    by value as it is read: a season kept in part refuses to be walked
    (world/stage_checkpoint.py), and its keys are walked only if the
    reader walks them."""

    def __init__(self, crop: "Crop", source: Mapping):
        self._crop = crop
        self._source = source
        self._cut: dict = {}

    def __getitem__(self, key):
        if key not in self._cut:
            self._cut[key] = self._crop.cut_any(self._source[key])
        return self._cut[key]

    def __iter__(self):
        return iter(self._source)

    def __len__(self):
        return len(self._source)

    def __contains__(self, key):
        return key in self._source


class Crop:
    """Rows ``row0:row1`` and columns ``cols`` (wrapping) of a world grid."""

    def __init__(self, grid: Grid, row0: int, row1: int, cols: np.ndarray):
        self.world = grid
        self.shape = (int(grid.h), int(grid.w))
        self.row0, self.row1 = int(row0), int(row1)
        self.cols = np.asarray(cols, dtype=np.int64)
        self.grid = crop_grid(grid, self.row0, self.row1, self.cols)
        rows = np.arange(self.row0, self.row1, dtype=np.int64)
        # The world's flat index of each crop cell, in the crop's own order.
        self.flat = (rows[:, None] * self.shape[1] + self.cols[None, :]).ravel()
        edge = np.zeros((self.grid.h, self.grid.w), dtype=bool)
        if self.row0 > 0:
            edge[:EDGE_CELLS] = True
        if self.row1 < self.shape[0]:
            edge[-EDGE_CELLS:] = True
        if self.grid.w < self.shape[1]:
            edge[:, :EDGE_CELLS] = True
            edge[:, -EDGE_CELLS:] = True
        # The crop's edge, on the world's cells.
        self.edge = np.zeros(self.shape[0] * self.shape[1], dtype=bool)
        self.edge[self.flat[edge.ravel()]] = True

    @classmethod
    def around(cls, grid: Grid, mask: np.ndarray, halo: int = HALO_CELLS,
               columns: Optional[int] = None) -> Optional["Crop"]:
        """The crop holding ``mask`` and ``halo`` cells round it (``columns``
        of them east and west), or None when it would be more than
        :data:`MAX_SHARE` of the world."""
        bounds = cls.bounds(mask, halo, columns)
        if bounds is None:
            return None
        crop = cls(grid, *bounds)
        crop.asked = np.array(mask, dtype=bool, copy=True), int(halo)
        return crop

    def wider(self) -> Optional["Crop"]:
        """The crop to try when a lake the edit reaches meets this one's edge,
        or None when none is worth cutting.

        A halo is counted in cells, and near a pole a column is a tenth of a
        row's width or less: 16 of them are a few tens of km, and a channel
        beside the footprint ran out of the crop there and came back in on
        its far side. The wider crop's halo is as wide east and west as it is
        north and south, on the ground; where it was already, twice as wide.
        """
        mask, halo = self.asked
        rows = np.flatnonzero(mask.any(axis=1))
        cosine = np.cos(np.asarray(self.world.lat)[[rows[0], rows[-1]]]).min()
        columns = min(int(np.ceil(halo / max(cosine, 1e-6))), self.shape[1])
        if columns < 1.5 * halo:
            halo, columns = 2 * halo, 2 * columns
        crop = Crop.around(self.world, mask, halo, columns)
        return None if crop is None or crop.flat.size <= self.flat.size else crop

    @staticmethod
    def bounds(mask: np.ndarray, halo: int, columns: Optional[int] = None):
        """Row bounds and wrapped columns, also usable without building a grid."""
        mask = np.asarray(mask, dtype=bool)
        columns = halo if columns is None else columns
        height, width = mask.shape
        rows = np.flatnonzero(mask.any(axis=1))
        if not rows.size:
            return None
        row0, row1 = max(int(rows[0]) - halo, 0), min(int(rows[-1]) + 1 + halo, height)
        occupied = mask.any(axis=0)
        # The columns are a circle: the crop leaves out the longest run of
        # columns the mask does not reach, the seam included.
        empty = ~np.r_[occupied, occupied]
        best_start, best_length, start = 0, 0, None
        for index, free in enumerate(empty):
            if free and start is None:
                start = index
            if (not free or index == empty.size - 1) and start is not None:
                stop = index if not free else index + 1
                if stop - start > best_length:
                    best_start, best_length = start, stop - start
                start = None
        best_length = min(best_length, width)
        span = width - best_length
        if span + 2 * columns >= width:
            cols = np.arange(width, dtype=np.int64)
        else:
            first = (best_start + best_length) % width
            count = span + 2 * columns
            # An even width keeps the grid's polar neighbours as they are on
            # the world (world/surface_topology.py).
            count += count % 2
            cols = (first - columns + np.arange(count, dtype=np.int64)) % width
        if (row1 - row0) * cols.size > MAX_SHARE * height * width:
            return None
        return row0, row1, cols

    # -- the world's fields, on the crop -----------------------------------

    def cut(self, values):
        """A grid of the world (or a stack of grids, or a flat field) on the crop."""
        values = np.asarray(values)
        height, width = self.shape
        if values.ndim >= 2 and values.shape[-2:] == (height, width):
            return np.take(values[..., self.row0:self.row1, :], self.cols, axis=-1)
        if values.ndim >= 3 and values.shape[:2] == (height, width):
            return np.take(values[self.row0:self.row1], self.cols, axis=1)
        if values.ndim == 1 and values.size == height * width:
            return values[self.flat]
        return values

    def cut_any(self, value):
        """``value`` read on the crop: arrays cut, mappings cut value by
        value, objects holding grids read through a view; everything else
        (numbers, names, records) as it is."""
        if isinstance(value, np.ndarray):
            return self.cut(value)
        if isinstance(value, Mapping):
            return _MappingView(self, value)
        if isinstance(value, SimpleNamespace) or (
                hasattr(value, "__dict__") and not isinstance(value, type)
                and not callable(value) and any(isinstance(item, np.ndarray)
                                                for item in vars(value).values())):
            return self.view(value)
        return value

    def view(self, source):
        return None if source is None else _View(self, source)

    def protection(self, held):
        """A TerrainProtection (world/terrain_protection.py) on the crop: the
        kept cells inside it at their kept heights."""
        if held is None:
            return None
        mask = np.asarray(held.mask, dtype=bool)
        heights = np.zeros(mask.shape)
        heights[mask] = held.values
        cut = self.cut(mask)
        return type(held)(cut, np.asarray(self.cut(heights)[cut], dtype=np.float64))

    def paste(self, world, values):
        """``world`` (a grid of the world's, copied) with the crop's cells
        taken from ``values`` (a grid of the crop's)."""
        out = np.array(world, copy=True)
        out.reshape(-1)[self.flat] = np.asarray(values, dtype=out.dtype).reshape(-1)
        return out

    def world_index(self, index: int) -> int:
        """The world's flat index of a crop cell's flat index."""
        return int(self.flat[int(index)]) if index >= 0 else int(index)

    # -- the lakes it settles, on the world's cells ------------------------

    def deltas(self, fans):
        """Distributaries for an outlet trial, with indices local to this grid.

        Include the upstream approach as well as the fan itself. Splitting
        either at the crop boundary can redirect the inflow, so in that
        case hand the trial back to the whole grid.
        """
        if not fans:
            return []
        index = np.full(self.edge.size, -1, dtype=np.int64)
        index[self.flat] = np.arange(self.flat.size)
        result = []
        for fan in fans:
            cells = [int(fan["apex"]), int(fan["mouth"]), *fan["cells"]]
            count = len(cells)
            cells.extend(fan.get("approach") or [])
            local = index[cells]
            if (local < 0).all():
                continue
            if (local < 0).any() or self.edge[cells].any():
                return None
            result.append(dict(fan, apex=int(local[0]), mouth=int(local[1]),
                               cells=local[2:count].tolist(), approach=local[count:].tolist()))
        return result

    def _lake_cells(self, node) -> np.ndarray:
        """The world's flat cells of a lake settled on the crop."""
        local = np.asarray(node.cells, dtype=np.int64).reshape(-1, 2)
        return self.flat[local[:, 0] * self.grid.w + local[:, 1]]

    def _lake(self, node, flat: np.ndarray):
        """A lake settled on the crop, on the world's cells ``flat``."""
        width = self.shape[1]
        return dataclasses.replace(
            node, id=self.world_index(node.id), pit=self.world_index(node.pit),
            spill_cell=self.world_index(node.spill_cell),
            outlet_cell=self.world_index(node.outlet_cell),
            cells=np.column_stack((flat // width, flat % width)).astype(np.int64))

    def settled(self, water, reached: np.ndarray):
        """The settled lakes of ``water`` (a Hydrology settled on the crop)
        on the world's cells: ``lake_nodes`` and ``lake_routing``, as
        world/basin_outlets.py reads them. None when a lake that meets
        ``reached`` (the world's cells the outlet passes may read) or its
        spill path comes near the crop's edge; lakes of the margin that do
        are left out."""
        reached = np.asarray(reached, dtype=bool).ravel()
        routing = dict(getattr(water, "lake_routing", None) or {})
        transfers = []
        dropped = set()
        for transfer in routing.get("transfers", []):
            cells = self.flat[np.asarray(transfer.get("cells") or [], dtype=np.int64)]
            if self.edge[cells].any():
                if reached[cells].any():
                    return None
                dropped.add(int(transfer.get("source_lake", -1)))
                continue
            row = dict(transfer, cells=[int(cell) for cell in cells])
            for key in ("source_lake", "receiving_lake"):
                if key in row:
                    row[key] = self.world_index(int(row[key]))
            transfers.append(row)
        nodes = []
        for node in getattr(water, "lake_nodes", None) or []:
            flat = self._lake_cells(node)
            if self.edge[flat].any() or int(node.id) in dropped:
                if reached[flat].any():
                    return None
                continue
            nodes.append(self._lake(node, flat))
        routing["transfers"] = transfers
        return SimpleNamespace(lake_nodes=nodes, lake_routing=routing, crop=self)

    # -- the rivers it routes, on the world's cells ------------------------

    def _from_the_edge(self, water) -> np.ndarray:
        """The crop's land whose water may have come in over its edge: the
        edge itself and everything down the channels and the lakes from it."""
        down = np.asarray(water.channel_downstream, dtype=np.int64).ravel()
        fed = self.edge[self.flat] & np.asarray(water.land, dtype=bool).ravel()
        order = np.asarray(water.channel_order, dtype=np.int64)
        lakes = []
        for node in getattr(water, "lake_nodes", None) or []:
            local = np.asarray(node.cells, dtype=np.int64).reshape(-1, 2)
            lakes.append((local[:, 0] * self.grid.w + local[:, 1], int(node.outlet_cell)))
        while True:
            before = int(fed.sum())
            for cell in order[down[order] >= 0].tolist():
                if fed[cell]:
                    fed[down[cell]] = True
            for cells, outlet in lakes:
                if fed[cells].any():
                    fed[cells] = True
                    if outlet >= 0:
                        fed[outlet] = True
            if int(fed.sum()) == before:
                return fed

    def routed(self, water, region: np.ndarray):
        """The rivers of ``water`` (a Hydrology settled and traced on the
        crop) on the world's cells, as world/coastal_forms.shape_coast reads
        them ``within`` the world's cells ``region``. None when a cell of
        ``region`` lies outside the crop, or drinks from its edge: the water
        across it is not the world's. Outside the crop there is no river, so
        only the rivers that meet ``region`` may be read."""
        region = np.asarray(region, dtype=bool).ravel()
        inside = np.zeros(region.size, dtype=bool)
        inside[self.flat] = True
        if (region & (~inside | self.edge)).any():
            return None
        if (self._from_the_edge(water) & region[self.flat]).any():
            return None
        from .delta_building import _lake_passage, basin_measures

        def field(values, outside=0):
            values = np.asarray(values)
            return self.paste(np.full(self.shape, outside, dtype=values.dtype), values)

        down = np.asarray(water.channel_downstream, dtype=np.int64).ravel()
        down = np.where(down >= 0, self.flat[np.maximum(down, 0)], down)
        rivers = []
        for record in water.rivers:
            path = self.flat[np.asarray(record["path"], dtype=np.int64)]
            rivers.append(dict(record, path=path, mouth=int(path[-1])))
        passage = _lake_passage(water)
        nodes = [self._lake(node, self._lake_cells(node)) for node in water.lake_nodes]
        out = SimpleNamespace(
            cfg=water.cfg, g=self.world, rivers=rivers, lake_nodes=nodes,
            channel_downstream=field(down, -1),
            **{name: field(getattr(water, name)) for name in (
                "water", "is_river", "channel_step_km", "drainage_km2",
                "channel_drainage_km2", "drainage_basin_id")})
        # What the rivers' loads read of their basins and their lakes
        # (world/delta_building.river_load), already worked out on the crop.
        out._delta_basin_measures = basin_measures(water)
        out._delta_lake_passage = {
            "through": {self.world_index(cell): [(self.world_index(lake), area)
                                                 for lake, area in lakes]
                        for cell, lakes in passage["through"].items()},
            "passes": {self.world_index(lake): share
                       for lake, share in passage["passes"].items()},
            "nodes": nodes}
        return out

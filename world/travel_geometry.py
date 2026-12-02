"""Cell-centre spherical geometry without full-world coordinate copies.

Travel needs coordinates at visited cells, not all the simulation's geometry
planes. Broadcast views and lazily indexed unit vectors keep native maps usable.
"""
import math

import numpy as np


class _Vectors:
    def __init__(self, grid):
        self.grid = grid

    def __getitem__(self, key):
        row, col = key
        g = self.grid
        cl = g.cos_lat[row]
        return np.stack(np.broadcast_arrays(cl * g.cos_lon[col],
            cl * g.sin_lon[col], g.sin_lat[row]), axis=-1)


class TravelGrid:
    def __init__(self, width, height, radius_km):
        self.w, self.h, self.radius_km = int(width), int(height), float(radius_km)
        self.lat_deg = 90. - (np.arange(height) + .5) * 180. / height
        self.lon_deg = -180. + (np.arange(width) + .5) * 360. / width
        self.lat, self.lon = np.deg2rad(self.lat_deg), np.deg2rad(self.lon_deg)
        self.cos_lat, self.sin_lat = np.cos(self.lat), np.sin(self.lat)
        self.cos_lon, self.sin_lon = np.cos(self.lon), np.sin(self.lon)
        self.lat2d = np.broadcast_to(self.lat[:, None], (height, width))
        self.lat2d_deg = np.broadcast_to(self.lat_deg[:, None], (height, width))
        self.lon2d_deg = np.broadcast_to(self.lon_deg[None, :], (height, width))
        self.xyz = _Vectors(self)
        self.dlat_km = math.pi * self.radius_km / height

    def great_circle_km(self, xyz_a, xyz_b):
        # atan2 of chord/cross is well-conditioned for adjacent native cells
        # and antipodes, unlike arccos(dot) close to either endpoint.
        return np.arctan2(np.linalg.norm(np.cross(xyz_a, xyz_b), axis=-1),
                         np.sum(xyz_a * xyz_b, axis=-1)) * self.radius_km

    def bearing(self, start, end):
        """Unit (east,north) at the start of the shorter spherical arc."""
        r, c = start
        rr, cc = end
        dl = self.lon[cc] - self.lon[c]
        east = self.cos_lat[rr] * math.sin(dl)
        north = self.cos_lat[r] * self.sin_lat[rr] - self.sin_lat[r] * self.cos_lat[rr] * math.cos(dl)
        norm = math.hypot(east, north) or 1.
        return east / norm, north / norm


class _SheetPoints:
    """Cells' centres on a flat world's sheet, (east km, north km, 0)."""

    def __init__(self, grid):
        self.grid = grid

    def __getitem__(self, key):
        row, col = key
        g = self.grid
        return np.stack(np.broadcast_arrays(g.x_km[col], g.y_km[row], 0.0), axis=-1)


class SheetTravelGrid(TravelGrid):
    """:class:`TravelGrid` on a flat world's sheet (world/planar_grid.py).

    The same cells, frame degrees and methods a journey reads, measured on
    the plane: ``xyz`` is a cell's (east, north) km from the sheet's middle,
    ``great_circle_km`` the straight km between two of them (the nearest way
    round on a torus), ``bearing`` the straight line's direction with north
    the top of the sheet. ``plane``, ``cell_km``, ``wraps`` and the sheet's
    size are the planar grid's, so the router a journey searches with is the
    plane's (world/transport_routing.py ``router_for``). ``radius_km`` is the
    sheet's equivalent radius, whose ``pi * r / h`` is the cell.
    """

    plane = True

    def __init__(self, width, height, cell_km, wraps=False, wraps_y=None):
        cell_km = float(cell_km)
        super().__init__(width, height, cell_km * int(height) / math.pi)
        self.cell_km = cell_km
        self.wraps = bool(wraps)
        self.wraps_y = self.wraps if wraps_y is None else wraps_y
        self.width_km = self.w * cell_km
        self.height_km = self.h * cell_km
        self.x_km = (np.arange(self.w) + 0.5) * cell_km - self.width_km / 2.0
        self.y_km = self.height_km / 2.0 - (np.arange(self.h) + 0.5) * cell_km
        self.xyz = _SheetPoints(self)
        self.dlat_km = cell_km

    def _nearest(self, d, period, *, north=False):
        return d - period * np.round(d / period) if (self.wraps_y if north else self.wraps) else d

    def great_circle_km(self, xyz_a, xyz_b):
        xyz_a, xyz_b = np.asarray(xyz_a, dtype=float), np.asarray(xyz_b, dtype=float)
        east = self._nearest(xyz_b[..., 0] - xyz_a[..., 0], self.width_km)
        north = self._nearest(xyz_b[..., 1] - xyz_a[..., 1], self.height_km, north=True)
        return np.hypot(east, north)

    def bearing(self, start, end):
        """Unit (east, north) of the straight step, north the sheet's top."""
        r, c = start
        rr, cc = end
        east = float(self._nearest(self.x_km[cc] - self.x_km[c], self.width_km))
        north = float(self._nearest(self.y_km[rr] - self.y_km[r], self.height_km, north=True))
        norm = math.hypot(east, north) or 1.
        return east / norm, north / norm


def travel_grid_for(config, width: int, height: int, radius_km: float) -> TravelGrid:
    """The grid a journey is costed on: a globe's :class:`TravelGrid`, or a
    flat world's :class:`SheetTravelGrid` (``config`` its saved settings)."""
    from .planar_grid import sheet_of
    sheet = sheet_of(config)
    if sheet is None:
        return TravelGrid(width, height, radius_km)
    return SheetTravelGrid(width, height, sheet.dx_km(width), wraps=sheet.wraps, wraps_y=sheet.wraps_y)


def travel_router(grid, mask, radius_km=None, **kwargs):
    """The router a journey searches ``grid`` with: the globe's
    ``NativeRouter(mask, radius_km)`` exactly as before, or a flat world's
    planar router."""
    from .transport_routing import NativeRouter, router_for
    if getattr(grid, "plane", False):
        return router_for(grid, mask, **kwargs)
    return NativeRouter(mask, grid.radius_km if radius_km is None else radius_km, **kwargs)

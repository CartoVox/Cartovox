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

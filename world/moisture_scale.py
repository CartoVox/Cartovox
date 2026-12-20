"""Transport at atmospheric scale, rain and its sources at relief scale.

Only the air's repeated circulation is limited. The pressure, wind, lapse
rate, upwind climb, rain shadow and surface fluxes come from the native
relief. Closed globe only: a local solve must honour its actual boundary.
"""
import cv2
import numpy as np

from .sphere import Grid

MAX_COLUMNS = 720
MAX_ROWS = 360


def transport_scale(grid):
    if type(grid) is not Grid or (grid.w <= MAX_COLUMNS and grid.h <= MAX_ROWS):
        return None
    if not hasattr(grid, '_moisture_scale'):
        grid._moisture_scale = MoistureScale(grid, min(grid.w, MAX_COLUMNS),
                                             min(grid.h, MAX_ROWS))
    return grid._moisture_scale


class MoistureScale:
    def __init__(self, grid, w, h):
        self.domain = Grid(w, h, grid.radius_km)
        self.size = w, h
        self.area = grid.cell_area_km2
        self.weight = self.area[:, :1]
        self.norm = 1 / cv2.resize(self.weight, (1, h), interpolation=cv2.INTER_AREA)
        # Periodic longitude. Clamp latitude *before* the wrap interpolation.
        x = (np.arange(grid.w) + .5)*w/grid.w - .5
        y = np.clip((np.arange(grid.h) + .5)*h/grid.h - .5, 0, h-1)
        self.coords = cv2.convertMaps(*np.meshgrid(x.astype('f'), y.astype('f')), cv2.CV_16SC2)

    def reduce(self, plane):
        weighted = np.broadcast_to(plane, self.area.shape) * self.weight
        return cv2.resize(weighted, self.size, interpolation=cv2.INTER_AREA) * self.norm

    def expand(self, plane):
        return cv2.remap(plane, *self.coords, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)

    def rain_weight(self, base, slope, storm, capacity):
        """Fine/coarse condensation potential for the same passing column.

        The upwind rise is signed by the wind before taking this ratio. Only
        its positive part rains. The capacity term favours cooler summits.
        Keep a background for saturation rain, and bound isolated peaks.
        """
        lift = .04 + np.clip(base + .7*storm, 0, .9) + (-np.expm1(-.7*slope))
        factor = lift / self.expand(self.reduce(lift))
        lapse = self.expand(self.reduce(capacity)) / np.maximum(capacity, 1e-6)
        return np.clip(factor * np.clip(lapse, .8, 1.25), .25, 4.)

    def restore(self, plane, weight=None):
        """Preserve the globe integral separately for every source."""
        if not np.any(plane):
            return np.zeros_like(self.area)
        out = self.expand(plane)
        if weight is not None:
            out *= weight
        mass = np.sum(out * self.area)
        if mass > 0:
            out *= np.sum(plane * self.domain.cell_area_km2) / mass
        return out

"""Native latitude statistics and bounded, disposable Shape climate fields."""
import base64
from dataclasses import replace

import numpy as np
from PIL import Image

from . import card_climate
from .orbit import (daily_mean_insolation, effective_obliquity,
                    fixed_stellar_insolation)
from .sphere import Grid


def measure(cfg, grid, labels, parts=()):
    """Sum sphere cells once. The six totals are low, middle, high N then S."""
    tilt = effective_obliquity(cfg.axial_tilt_deg)
    lines = [tilt, 90 - tilt]
    cuts = lines if 0 < tilt < 45 else [30, 60]
    lat = grid.lat_deg
    zone = np.searchsorted(cuts, abs(lat), side="right") + 3 * (lat < 0)
    n = len(parts) + 1
    ids = labels if parts else (labels > 0)
    area = grid.cell_area_km2
    bands = np.zeros((n+1, 6))
    for i in range(6):
        rows = zone == i
        totals = np.bincount(ids[rows].ravel(), area[rows].ravel(), minlength=n+1)
        bands[:, i] = totals[:n+1]
    # A vector centre remains meaningful across the date line.
    moments = np.stack([np.bincount(ids.ravel(), (area * v).ravel(), minlength=n+1)
                        for v in np.moveaxis(grid.xyz, 2, 0)], axis=1)
    for p in parts:
        p['bands'] = bands[p['label']].tolist()
        p['moment'] = moments[p['label']].tolist()
    vector = moments[1:].sum(axis=0)
    x, y, z = vector
    totals = bands[1:].sum(axis=0)
    centre = (np.rad2deg([np.arctan2(y, x), np.arctan2(z, np.hypot(x, y))]).tolist()
              if np.linalg.norm(vector) > totals.sum() * 1e-9 else None)
    rows = np.flatnonzero(labels.any(axis=1))
    return dict(bands=totals.tolist(), cuts=cuts, lines=lines, centre=centre,
                extent=[float(lat[rows[-1]]), float(lat[rows[0]])] if rows.size else [],
                fixed=cfg.illumination_mode == "fixed", lapse=cfg.lapse_rate_c_per_km)


def estimate(cfg, grid):
    """Immediate relative warmth from annual light, before the card solve."""
    if cfg.illumination_mode == "fixed":
        light = fixed_stellar_insolation(grid.lat2d, grid.lon2d, cfg.substellar_lat_deg,
                                        cfg.substellar_lon_deg, 1.)
    else:
        tilt = np.deg2rad(effective_obliquity(cfg.axial_tilt_deg))
        light = np.mean([daily_mean_insolation(grid.lat2d, np.arcsin(np.sin(tilt)*np.sin(a)), 1.)
                         for a in np.arange(12) * np.pi/6], axis=0)
    return np.clip(14 + 180 * (light - .25), -45, 48)


def refine(cfg, grid, elev, land, brief, shift, intent):
    """Ambient temperature. The client reapplies lapse at the moving height."""
    from .climate_zones import apply_zones, zone_plan
    climate = card_climate.solve(cfg, grid, elev, land)
    zones = zone_plan(brief or {})["applied"]
    if zones:
        anchors = card_climate.anchors_for(cfg, grid, land, zones, seed=cfg.seed,
                                           tectonic_intent=intent, seam_shift_deg=shift)
        apply_zones(climate, grid, land, zones, cfg=cfg, seed=cfg.seed,
                    anchors=anchors, elevation=elev)
    return climate.temp_annual + np.maximum(elev, 0) * cfg.lapse_rate_c_per_km / 1000


def packed(field):
    return base64.b64encode(np.rint(field).clip(-32768, 32767).astype('<i2')).decode('ascii')


class Reading:
    def __init__(self, view, elevation):
        base = view.base
        grid = base.grid
        cfg = base.tectonics.cfg
        self.summary = measure(cfg, grid, view.index.labels, view.index.parts)
        width = min(grid.w, card_climate.CARD_CLIMATE_WIDTH)
        height = min(grid.h, width // 2)
        self.grid = Grid(width, height, grid.radius_km)
        self.cfg = replace(cfg, width=width, height=height)
        self.elev = card_climate.downsample(elevation, height, width)
        self.land = card_climate.downsample(view.index.labels > 0, height, width) >= .5
        self.elev = np.where(self.land, np.maximum(self.elev, 1), np.minimum(self.elev, -1))
        self.summary.update(width=width, height=height, heat=packed(estimate(cfg, self.grid)))
        # Same sample points as the label image used by the gesture preview.
        size = (min(720, grid.w), min(360, grid.h))
        self.summary['height_m'] = packed(np.asarray(Image.fromarray(elevation.astype('f')).resize(
            size, Image.Resampling.NEAREST)))
        self.heat = None

    def climate(self, base):
        if self.heat is None:
            field = refine(self.cfg, self.grid, self.elev, self.land, base.brief,
                           360 * base.frame['shift_turns'], base.intent)
            self.heat = packed(field)
        return self.heat

"""Atmospheric work domain for a local Sculpt rebuild.

The existing moisture solver holds the saved air at the boundary of its
window. Pressure, orographic lift, storm tracks and the projected wind
carrier feeding that window used to be recomputed on *every* longitude.
Solve them instead on a wider strip. Keeping every latitude preserves the
insolation calibration, north/south distances and the meridional circulation.

Closing the strip changes zonal averages and the carrier projection. This
is a paired approximation: both grounds read exactly the same strip, halo
and saved inflow. Only the difference, tapered inside the original footprint,
is ever used. An edit that moves the coast reads the distance to its own sea,
measured over the whole planet (:func:`sea_distance`). Wide edits and polar
or fixed-sun windows keep the whole-planet dynamics. The separate edit review
catches barriers large enough to invalidate even the saved air outside the
footprint.
"""
from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np

from .climate import BLOCKING_LOOKAHEAD_KM, LEE_DESCENT_LOOKBACK_KM, Climate
from .climate_window import ClimateWindow, moisture_margin
from .local_crop import Crop
from .moisture_transport import eddy_offsets
from .sphere import Grid


#: The strip's least margin on each side of the window, as a share of the
#: circle (40 degrees). Near the equator a range is seen over few columns, and
#: closing so narrow a strip bent its winds: an edit's rain there was off by
#: as much as the edit moved it. Past this width little more is gained.
LEAST_MARGIN_SHARE = 1.0 / 9.0
#: And its most (60 degrees). Near the pole a range's reach is a great many
#: columns, on the most poleward row alone.
MOST_MARGIN_SHARE = 1.0 / 6.0


class _StripClimate(Climate):
    def __init__(self, strip, cfg, elevation, land, clim, sea_distance_km=None):
        sea_distance_km = clim.dist_to_sea if sea_distance_km is None else sea_distance_km
        super().__init__(strip.grid, cfg, strip.cut(elevation), strip.cut(land),
                         orbital_state=clim.orbital_state,
                         sea_distance_km=strip.cut(sea_distance_km))
        # Both look-ahead kernels convert angles to indices assuming a
        # 2π-wide plane. Express their starting longitudes in that chart
        # and stretch eastward steps by the same factor. Noise, sunlight,
        # gradients and all other callers still see real world coordinates.
        g = strip.grid
        chart = Grid(g.w, g.h, g.radius_km, drawing=True)
        self._sampling = chart, self._wind_across() * (g.w / strip.world.w)

    def _wind_sampling(self):
        return self._sampling


def strip_around(grid, cfg, clim, window):
    """Return (crop, inner window) or None for the original global drivers."""
    from .exomoon import enabled as is_exomoon
    from .locked_climate import is_tidally_locked

    if (type(grid) is not Grid or cfg.world_shape != "globe" or cfg.illumination_mode == "fixed"
            or is_exomoon(cfg) or is_tidally_locked(cfg) or cfg.region_wind
            or getattr(clim, "dist_to_sea", None) is None):
        return None
    r0, r1 = window.rows
    c0, c1 = window.cols
    # The most poleward row needs the most cells to see over a range.
    # A transport step must also fit, including its eddy and soil margin.
    cell_km = min(grid.dlon_km[r0, 0], grid.dlon_km[r1 - 1, 0])
    reach = max(max(BLOCKING_LOOKAHEAD_KM), max(LEE_DESCENT_LOOKBACK_KM))
    look = math.ceil(reach / cell_km) + 1
    step = moisture_margin(grid, eddy_offsets(grid, cfg.eddy_length_km))
    margin = max(look, step)
    widest = (2 * grid.w) // 3
    if c1 - c0 + 2 * margin > widest or r0 == 0 or r1 == grid.h:
        return None
    # Two margins still hold a range's whole reach at the cap, so no cell of
    # the window sees the window over the strip's edge.
    margin = max(step, min(look, round(MOST_MARGIN_SHARE * grid.w)))
    margin = max(margin, min(round(LEAST_MARGIN_SHARE * grid.w), (widest - (c1 - c0)) // 2))
    width = c1 - c0 + 2 * margin
    width += width % 2
    cols = (c0 - margin + np.arange(width)) % grid.w
    return Crop(grid, 0, grid.h, cols), ClimateWindow(window.rows, (margin, margin + c1 - c0))


def sea_distance(grid, clim, saved_land, land):
    """How far every cell of the planet lies from the sea of ``land``, km: the
    saved climate's own reading on the saved coast."""
    if land is saved_land or np.array_equal(land, saved_land):
        return clim.dist_to_sea
    from .sphere import jump_flood_distance
    return jump_flood_distance(grid, ~np.asarray(land, dtype=bool))[0]


def run(strip, cfg, clim, elevation, land, boundary, evaporation, sea_distance_km=None):
    """Cut already expanded saved fields, including every moisture tracer.
    ``sea_distance_km`` is :func:`sea_distance` where the coast moved.

    Expand only the planes consumed by local_climate's splice. Zeros in
    uncomputed columns are never read inside the change mask.
    """
    crop, window = strip

    def cut(value):
        if isinstance(value, np.ndarray):
            return crop.cut(value)
        if isinstance(value, dict):
            return {k: cut(v) for k, v in value.items()}
        if isinstance(value, list):
            return [cut(v) for v in value]
        return value

    air = _StripClimate(crop, cfg, elevation, land, clim, sea_distance_km)
    air.run(window=window, boundary=type(boundary)(**cut(vars(boundary))),
            land_evaporation=cut(evaporation))

    def expand(values):
        plane = np.zeros(crop.shape, dtype=values.dtype)
        plane[:, crop.cols] = values
        return plane

    out = SimpleNamespace(seasons={})
    for key in ("temp_annual", "temp_coldest", "temp_warmest", "ice_fraction",
                "ice_thickness_m", "ocean_evaporation_mm", "land_evapotranspiration_mm"):
        setattr(out, key, expand(getattr(air, key)))
    for name, season in air.seasons.items():
        out.seasons[name] = {key: expand(season[key]) for key in (
            "temperature", "wind_u", "wind_v", "pressure", "precip_raw")}
    return out

"""How high the land ice stands above the ground it covers.

The climate decides where land keeps its ice (``Climate.ice_fraction``). An ice
sheet is not a white coat on the bed: it builds a dome whose surface stands
kilometres above the rock, and the air over it is that much colder. The
thickness here is the perfectly plastic profile of Nye (1951; Cuffey &
Paterson 2010, The Physics of Glaciers, 4th ed., §8.4):

    H = sqrt(2 tau0 d / (rho g))

with ``d`` the distance in from the ice margin, ``tau0`` the basal yield
stress and ``rho`` the density of ice. At 100 kPa and Earth's gravity it gives
Greenland's summit (about 500 km in from the margin) 3.3 km of ice, against
3.2 km measured. The profile is steep at the edge and flat on the dome, so a
sheet's height grows with the square root of its size. Lower gravity builds
thicker ice on the same footprint.

The profile is the ice *surface*, risen from the ground (or the sea) at the
nearest margin. Over a basin the ice is thick; a range higher than the
surface stands through it bare, as the Transantarctic Mountains do, instead of
carrying kilometres of ice on its peaks.

Only ice sheets stand up this way: bodies of ice of at least 50,000 km2, the
size glaciologists draw between an ice cap and an ice sheet. Smaller cover on
a grid this coarse is mountain ice, valley glaciers and small caps among the
cell's own peaks, whose surface is the mountains' and is left at the ground.

The bed stays the ground (``elevation``); the ice surface is the bed plus this
thickness, and it is what the air's lapse rate and the relief sheets read.
"""

from __future__ import annotations

import numpy as np

from .sphere import jump_flood_distance, smoothstep

#: Basal yield stress, Pa: the middle of the 50-150 kPa that fits measured
#: ice-sheet profiles (Cuffey & Paterson 2010, §8.4).
ICE_YIELD_STRESS_PA = 100_000.0
#: Glacier ice, kg/m3.
ICE_DENSITY_KG_M3 = 917.0
#: Land that keeps ice over at least half its area is under the sheet.
ICE_SHEET_COVER = 0.5
#: Area of one connected body of ice from which it is a sheet, km2, with the
#: profile fading in from half of it.
ICE_SHEET_MIN_AREA_KM2 = 50_000.0
#: The thickest ice measured on Earth is about 4.8 km (East Antarctica). The
#: square-root profile outruns it only on sheets wider than any real one, where
#: low snowfall flattens the dome (Vialov's profile), so it stops here.
ICE_SHEET_MAX_THICKNESS_M = 4000.0


def ice_sheet_thickness(grid, cfg, elevation, ice_fraction, land) -> np.ndarray:
    """Ice thickness in metres on land under the sheet; zero elsewhere.

    The margin is the edge of the ice-covered cells: each cell's distance in
    from the margin is the distance to the nearest cell without a sheet (open
    ground or sea), less the half cell between that cell's centre and the
    edge, and the surface rises from that cell's ground, or from sea level. A
    body of ice under ``ICE_SHEET_MIN_AREA_KM2`` stands no higher.
    """
    from .analysis import label_components
    land = np.asarray(land, dtype=bool)
    ground = np.asarray(elevation, dtype=float)
    sheet = land & (np.asarray(ice_fraction, dtype=float) >= ICE_SHEET_COVER)
    if not sheet.any():
        return np.zeros(land.shape, dtype=float)
    distance_km, margin = jump_flood_distance(grid, ~sheet)
    inward_m = np.maximum(distance_km - 0.5 * float(grid.dlat_km), 0.0) * 1000.0
    gravity = max(float(getattr(cfg, "gravity", 9.81)), 0.5)
    rise = np.sqrt(2.0 * ICE_YIELD_STRESS_PA * inward_m / (ICE_DENSITY_KG_M3 * gravity))
    base = np.maximum(ground.reshape(-1)[np.maximum(margin, 0)], 0.0).reshape(land.shape)
    height = np.maximum(base + rise - ground, 0.0)
    labels, bodies = label_components(grid, sheet)
    size = np.zeros(len(bodies) + 1)
    size[[body["id"] + 1 for body in bodies]] = [body["area_km2"] for body in bodies]
    weight = smoothstep(0.5 * ICE_SHEET_MIN_AREA_KM2, ICE_SHEET_MIN_AREA_KM2, size[labels + 1])
    return np.where(sheet, weight * np.minimum(height, ICE_SHEET_MAX_THICKNESS_M), 0.0)


def ice_surface(elevation, land, ice_thickness):
    """The height of the ground as it is seen: the ice surface where a sheet
    covers the land, the ground itself everywhere else. Without any sheet
    (``ice_thickness`` None or all zero) ``elevation`` comes back as it was
    given."""
    if ice_thickness is None:
        return elevation
    lift = np.where(np.asarray(land, dtype=bool), np.asarray(ice_thickness, dtype=float), 0.0)
    if not lift.any():
        return elevation
    return np.add(np.asarray(elevation, dtype=float), lift, out=lift)


#: The white an ice sheet is washed toward on a tinted sheet, and how far.
ICE_SHEET_WHITE = (236.0, 241.0, 245.0)
ICE_SHEET_WASH = 0.82
#: Rows of a sheet washed at once (bounds the memory).
WASH_BAND_ROWS = 256


def wash_ice_sheets(rgb, land, ice_thickness):
    """Draw an ice sheet as ice, as atlases draw Greenland: the tint is washed
    toward white over the first 300 m of ice, so its height is left to the
    shading rather than to the rock colours of a height tint.

    ``rgb`` (float) is washed in place, a band of rows at a time (the same
    sums, without a sheet's colour planes again per step), and returned."""
    if ice_thickness is None:
        return rgb
    land = np.asarray(land)
    ice_thickness = np.asarray(ice_thickness)
    for top in range(0, rgb.shape[0], WASH_BAND_ROWS):
        rows = slice(top, top + WASH_BAND_ROWS)
        cover = ICE_SHEET_WASH * smoothstep(
            0.0, 300.0, np.where(land[rows], ice_thickness[rows], 0.0))
        keep = 1.0 - cover
        for channel, white in enumerate(ICE_SHEET_WHITE):
            rgb[rows, :, channel] *= keep
            rgb[rows, :, channel] += white * cover
    return rgb

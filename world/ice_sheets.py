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
margin it is measured from. Over a basin the ice is thick; a range higher
than the surface stands through it bare, as the Transantarctic Mountains do,
instead of carrying kilometres of ice on its peaks.

The ground the surface rises from is the margin's near the cell, blended over
the stretch of edge about as near as the nearest (``margin_ground``). Taken
from the single nearest margin cell it jumped by up to the difference between
two margins (sea on one side, a 2 km rim on the other) along the line where
the nearest changed: a straight seam across the sheet, drawn as dotted lines
across Antarctica. The blend widens with the distance in, so the surface is
continuous and a cell by the edge still stands on that edge's ground.

Only ice sheets stand up this way: bodies of ice of at least 50,000 km2, the
size glaciologists draw between an ice cap and an ice sheet. Smaller cover on
a grid this coarse is mountain ice, valley glaciers and small caps among the
cell's own peaks, whose surface is the mountains' and is left at the ground.

The world's ``elevation`` stays the ground as it would stand unloaded; the ice
surface is that ground plus this thickness, and it is what the air's lapse
rate and the relief sheets read.

**The sheet presses its bed down.** A sheet's weight sinks the rock under it
until the mantle it displaces balances the ice (Airy isostasy, as Deep Time
presses its own sheets, world/geologic_history.py): a depression of
rho_ice / rho_mantle of the ice above it. The ice surface stays where the
profile sets it, so the ice reaches down into its hollow:
the true thickness is the profile's rise plus the depression, and the
depression is rho_ice / rho_mantle of that, ``ICE_DEPRESSION_SHARE`` of the
rise. Greenland's interior bed lies near sea level under 3 km of ice, about
0.8 km below where the same balance would let it rebound. The sheets on a finished
world are in balance with its climate, so the depression is the equilibrium
one; nothing beneath a grounded sheet reads the bed but the bed's own readings
(``ground_under_ice``: the inspector, the heightmap of the ground under the
ice), and every other reading keeps ``elevation``.

**Ground the ice age pressed is still rising.** The glacial maximum's sheets
(world/glaciation.py ``maximum_ice_thickness_m``) were thicker and wider than
today's, and the mantle gives their hollow back slowly: ``rebound_owed`` is
what is left of it, by Deep Time's own relaxation. The ice age lowers
``elevation`` by it before the rivers and lakes are found, so the land the
sheets left (Hudson Bay, the Baltic) lies low and holds its lakes.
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
#: Edge grounds are gathered in steps of this many metres to blend them: each
#: step costs one distance pass.
ICE_MARGIN_STEP_M = 100.0
#: How far past the nearest margin a farther one still counts in the blend, as
#: a share of the nearest's distance: its weight falls by e over this much.
ICE_MARGIN_BLEND = 0.25
#: Area of one connected body of ice from which it is a sheet, km2, with the
#: profile fading in from half of it.
ICE_SHEET_MIN_AREA_KM2 = 50_000.0
#: The thickest ice measured on Earth is about 4.8 km (East Antarctica). The
#: square-root profile outruns it only on sheets wider than any real one, where
#: low snowfall flattens the dome (Vialov's profile), so it stops here.
ICE_SHEET_MAX_THICKNESS_M = 4000.0
#: Mantle rock, kg/m3, as Deep Time presses its sheets with.
MANTLE_DENSITY_KG_M3 = 3300.0
#: The depression in balance, as a share of the profile's rise: d = r (rise + d)
#: with r = rho_ice / rho_mantle, so d = rise r / (1 - r) (0.385).
ICE_DEPRESSION_SHARE = (ICE_DENSITY_KG_M3 / MANTLE_DENSITY_KG_M3) / (
    1.0 - ICE_DENSITY_KG_M3 / MANTLE_DENSITY_KG_M3)
#: The thickest ice measured on Earth (East Antarctica's 4.8 km): the rise and
#: its hollow together stop there.
ICE_MAX_MEASURED_M = 4800.0
#: How fast the mantle lets a bed come back up once its ice has gone, years:
#: the e-folding time Deep Time relaxes its depression with
#: (world/geologic_history.py ``ISOSTATIC_RESPONSE_MYR``).
ISOSTATIC_RESPONSE_YR = 10_000.0
#: Years since the last glacial maximum, when the ice age's sheets stood at
#: their reconstructed thickness (Earth's: 26-19 ka, Clark et al. 2009).
GLACIAL_MAXIMUM_AGE_YR = 20_000.0
#: The share of the glacial maximum's surplus hollow the ground still owes:
#: exp(-20 / 10) = 0.135. Under a 3 km dome, as the Laurentide's over Hudson
#: Bay, that leaves about 110 m to rise at 11 mm a year; GPS measures the bay
#: rising 10-13 mm a year (Sella et al. 2007).
REBOUND_OWED_SHARE = float(np.exp(-GLACIAL_MAXIMUM_AGE_YR / ISOSTATIC_RESPONSE_YR))


def ice_sheet_thickness(grid, cfg, elevation, ice_fraction, land) -> np.ndarray:
    """Ice thickness in metres on land under the sheet; zero elsewhere.

    The margin is the edge of the ice-covered cells: each cell's distance in
    from the margin is the distance to the nearest cell without a sheet (open
    ground or sea), less the half cell between that cell's centre and the
    edge, and the surface rises from the margin's ground near it, or from sea
    level (``margin_ground``). A body of ice under ``ICE_SHEET_MIN_AREA_KM2``
    stands no higher.
    """
    from .analysis import label_components
    land = np.asarray(land, dtype=bool)
    ground = np.asarray(elevation, dtype=float)
    sheet = land & (np.asarray(ice_fraction, dtype=float) >= ICE_SHEET_COVER)
    if not sheet.any():
        return np.zeros(land.shape, dtype=float)
    distance_km, _ = jump_flood_distance(grid, ~sheet)
    inward_m = np.maximum(distance_km - 0.5 * float(grid.dlat_km), 0.0) * 1000.0
    gravity = max(float(getattr(cfg, "gravity", 9.81)), 0.5)
    rise = np.sqrt(2.0 * ICE_YIELD_STRESS_PA * inward_m / (ICE_DENSITY_KG_M3 * gravity))
    base = margin_ground(grid, ground, sheet)
    height = np.maximum(base + rise - ground, 0.0)
    labels, bodies = label_components(grid, sheet)
    size = np.zeros(len(bodies) + 1)
    size[[body["id"] + 1 for body in bodies]] = [body["area_km2"] for body in bodies]
    weight = smoothstep(0.5 * ICE_SHEET_MIN_AREA_KM2, ICE_SHEET_MIN_AREA_KM2, size[labels + 1])
    return np.where(sheet, weight * np.minimum(height, ICE_SHEET_MAX_THICKNESS_M), 0.0)


def margin_ground(grid, ground, sheet) -> np.ndarray:
    """The ground (sea level at the least) a sheet's surface rises from at
    each cell: the edge's, weighted by how near each stretch of it is.

    The edge cells (margin cells beside the sheet) are taken in
    ``ICE_MARGIN_STEP_M`` steps of their ground. Each step's weight is
    exp(-(d - d0) / (``ICE_MARGIN_BLEND`` d0)), d its nearest cell's distance
    and d0 the nearest edge cell's; each step stands at the
    mean ground of its cells. Every distance is continuous, so the blend is:
    where one step is much the nearest it is that step's ground, and where
    two are about as near it passes from one to the other over a stretch as
    wide as a share of the distance in. A sheet whose edge is all one height
    rises from that height.
    """
    ground = np.asarray(ground, dtype=float)
    sheet = np.asarray(sheet, dtype=bool)
    margin = ~sheet
    held = np.maximum(ground, 0.0)
    # Beside the sheet: within one cell of it, diagonals included.
    rows = sheet.copy()
    rows[1:] |= sheet[:-1]
    rows[:-1] |= sheet[1:]
    edge = margin & (rows | np.roll(rows, 1, axis=1) | np.roll(rows, -1, axis=1))
    if not edge.any():
        edge = margin
    if not edge.any():
        return np.zeros(ground.shape)
    steps = np.ceil(held / ICE_MARGIN_STEP_M)
    nearest, _ = jump_flood_distance(grid, edge)
    reach = ICE_MARGIN_BLEND * np.maximum(nearest, 1e-6)
    total = np.zeros(ground.shape)
    weighted = np.zeros(ground.shape)
    for step in np.unique(steps[edge]):
        cells = edge & (steps == step)
        level = float(held[cells].mean())
        distance, _ = jump_flood_distance(grid, cells)
        weight = np.exp(-np.maximum(distance - nearest, 0.0) / reach)
        total += weight
        weighted += weight * level
    return weighted / np.maximum(total, 1e-300)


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


def bed_depression(ice_thickness) -> np.ndarray:
    """How far each sheet's weight has pressed its bed below ``elevation``, m:
    Airy balance under the profile's rise (``ice_thickness``, the saved
    ``ice_thickness_m``), the ice standing at most ``ICE_MAX_MEASURED_M`` deep."""
    rise = np.maximum(np.asarray(ice_thickness, dtype=float), 0.0)
    return np.minimum(rise * ICE_DEPRESSION_SHARE, np.maximum(ICE_MAX_MEASURED_M - rise, 0.0))


def rebound_owed(maximum_ice_thickness, present_rise) -> np.ndarray:
    """How far the ground still stands below where it will come to rest, m,
    because the ice age's heavier ice pressed it down and the mantle has not
    yet let it all back up: Deep Time's relaxation (the depression closes on
    its target by exp(-t / ``ISOSTATIC_RESPONSE_YR``)), run from the glacial
    maximum's Airy hollow under ``maximum_ice_thickness`` toward today's,
    under the sheet's ``present_rise`` (``bed_depression``; zero where no
    sheet stands). Where today's ice presses as hard or harder, nothing is
    owed: that bed's hollow is the present sheet's."""
    then = (np.maximum(np.asarray(maximum_ice_thickness, dtype=float), 0.0)
            * (ICE_DENSITY_KG_M3 / MANTLE_DENSITY_KG_M3))
    now = bed_depression(present_rise)
    return np.maximum(then - now, 0.0) * REBOUND_OWED_SHARE


def ground_under_ice(elevation, land, ice_thickness):
    """(bed, ice thickness) as they stand: the rock under a sheet pressed down
    by its weight (``bed_depression``) and the ice reaching down to it. The
    ice surface, bed plus thickness, is ``ice_surface``'s. Without any sheet
    ``elevation`` and the thickness come back as they were given."""
    if ice_thickness is None:
        return elevation, ice_thickness
    rise = np.where(np.asarray(land, dtype=bool), np.asarray(ice_thickness, dtype=float), 0.0)
    if not rise.any():
        return elevation, ice_thickness
    sunk = bed_depression(rise)
    return np.asarray(elevation, dtype=float) - sunk, rise + sunk


#: The white an ice sheet is washed toward on a tinted sheet, and how far.
ICE_SHEET_WHITE = (211.0, 223.0, 230.0)
ICE_SHEET_WASH = 0.76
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

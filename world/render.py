"""
Map rendering.

Two styles on purpose:
  * the relief, biome, Settlement and Landmarks sheets are composited by
    hand in numpy so they look like maps rather than like plots --
    hypsometric tints, hillshade, tapered rivers, a drawn coastline -- and
    carry their keys in the app's key panel, not on the picture;
  * the physical sheets (winds, currents, plates, climate) are matplotlib, so
    they carry the scales and legends you need to actually read the numbers.
"""

import contextlib
import contextvars
import os
import shutil
import threading

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, ListedColormap, BoundaryNorm

from .biomes import BIOME_COLORS, BIOME_NAMES
from .surface import SOIL_COLORS
from .resources import OFFSHORE_KEYS, RESOURCE_COLORS, RESOURCE_INDEX
from .route_kinds import MPL_STYLE as ROAD_MPL_STYLE, kinds_of
from .tectonics import (COLLIDE, SUBDUCT, ARC, RIFT, RIDGE, TRANSFORM,
                        BOUNDARY_NAMES)
from .sphere import smoothstep, normalize
from .ui_text import signed_figure


# Fixed annual-rainfall classes, closely following the thresholds used by
# familiar world-climate maps.  These are deliberately not per-world
# quantiles: a colour must mean the same number of millimetres in every atlas.
PRECIPITATION_BOUNDS_MM = np.array([
    0, 25, 75, 125, 225, 275, 375, 475,
    725, 975, 1475, 2475, 4975, 7475, 10005,
], dtype=float)
PRECIPITATION_COLORS = [
    "#eeeeee",  # 0–24: virtually rainless
    "#d1d1d1",  # 25–74
    "#a6a8aa",  # 75–124
    "#c97878",  # 125–224
    "#d9a17d",  # 225–274
    "#ffc66d",  # 275–374
    "#fff36a",  # 375–474
    "#9af39b",  # 475–724
    "#32df43",  # 725–974
    "#10b52d",  # 975–1474
    "#087d2c",  # 1475–2474
    "#08736a",  # 2475–4974
    "#bc32ba",  # 4975–7474
    "#74207c",  # 7475–10004
]
PRECIPITATION_OVER_COLOR = "#1775d1"
PRECIPITATION_OCEAN_COLOR = "#e3e8eb"
PRECIPITATION_BANDS_FILENAME = "07_precipitation_bands_v1.png"
PRECIPITATION_LEGACY_FILENAME = "07_precipitation_annual.png"


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def hillshade(grid, elev, vert_exag=5.0, azimuth_deg=315.0, altitude_deg=42.0):
    from .gpu_acceleration import hillshade as accelerated_hillshade
    cpu = lambda: _hillshade_cpu(grid, elev, vert_exag, azimuth_deg, altitude_deg)
    accelerated = accelerated_hillshade(grid, elev, vert_exag, azimuth_deg, altitude_deg, cpu)
    return accelerated if accelerated is not None else cpu()


#: Rows of a sheet worked at once wherever its pixels are their own: the
#: whole sheet's slope arithmetic held seven of its planes, and each
#: whole-sheet colour step the three colour planes again.
BAND_ROWS = 256


def _hillshade_cpu(grid, elev, vert_exag=5.0, azimuth_deg=315.0, altitude_deg=42.0):
    slopes = getattr(grid, "terrain_slopes", None)
    elev = np.asarray(elev)
    if slopes is None:
        # The north-south step reads the grid's own pole rule, so it is
        # taken whole; everything after it is per pixel, a band at a time.
        north_south = grid.roll_y(elev, -1)
        if north_south.flags.writeable and not np.may_share_memory(north_south, elev):
            north_south -= grid.roll_y(elev, 1)
        else:
            north_south = north_south - grid.roll_y(elev, 1)
        dlon = np.broadcast_to(grid.dlon_km, np.shape(elev))
    else:
        # Presentation tiles sample east/north slopes from the native sphere;
        # the screen projection must not rotate the terrain's light source.
        east, north = slopes
    az = np.deg2rad(360.0 - azimuth_deg + 90.0)
    alt = np.deg2rad(altitude_deg)
    rows = np.shape(elev)[0] if slopes is None else np.shape(east)[0]
    out = None
    for top in range(0, max(rows, 1), BAND_ROWS):
        band = slice(top, top + BAND_ROWS)
        if slopes is None:
            ground = elev[band]
            dzdx = (np.roll(ground, -1, 1) - np.roll(ground, 1, 1)) / (2 * dlon[band] * 1000.0)
            dzdy = north_south[band] / (2 * grid.dlat_km * 1000.0)
        else:
            dzdx, dzdy = east[band], north[band]
        dzdx = dzdx * vert_exag
        dzdy = dzdy * vert_exag
        slope = np.arctan(np.hypot(dzdx, dzdy))
        aspect = np.arctan2(dzdy, -dzdx)
        sh = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
        if out is None:
            out = np.empty((rows,) + sh.shape[1:], dtype=sh.dtype)
        np.clip(sh, 0.0, 1.0, out=out[band])
    return out


def _ramp(stops):
    """stops: list of (value, (r,g,b)). Returns f(value_array) -> float rgb."""
    vals = np.array([s[0] for s in stops], dtype=np.float64)
    cols = np.array([s[1] for s in stops], dtype=np.float64)

    def f(x):
        out = np.empty(x.shape + (3,))
        for c in range(3):
            out[..., c] = np.interp(x, vals, cols[:, c])
        return out

    return f


#: The hypsometric breakpoints, named so a legend can be built from the
#: same table the sheet is painted from rather than a copy of it.
from .map_appearance import (ramp_stops, ramp, grade_colors, normalise_map_style,
                             normalise_shallows, sea_colour_depth, sea_relief_shading,
                             land_ramp)

LAND_RAMP_STOPS, SEA_RAMP_STOPS = ramp_stops()
LAND_RAMP = _ramp(LAND_RAMP_STOPS)
SEA_RAMP = _ramp(SEA_RAMP_STOPS)


def river_field(grid, hydro, cfg):
    """Tapered river ribbon: width grows downstream with drainage area."""
    drain = hydro.drainage_km2
    strength = np.zeros(drain.shape)
    thr = getattr(hydro, "effective_river_threshold_km2",
                  cfg.river_threshold_km2)
    m = hydro.is_river & hydro.land if hasattr(hydro, "land") else hydro.is_river
    r = np.log10(np.maximum(drain, 1.0)) - np.log10(np.maximum(thr, 1.0))
    strength = np.where(hydro.is_river, np.clip(r / 2.2, 0.06, 1.0), 0.0)

    # Grow the wide reaches outward so trunk rivers read at map scale.
    wide = strength.copy()
    acc = strength.copy()
    for k in range(3):
        nb = grid.neighbors8(wide)
        wide = np.maximum(wide * 0.0, nb.max(axis=0) - 0.30 - 0.16 * k)
        acc = np.maximum(acc, wide)
    return np.clip(acc, 0.0, 1.0)


def _chaikin(points, rounds=2):
    """Corner-cut a pixel polyline while keeping its endpoints fixed."""
    pts = np.asarray(points, dtype=float)
    if len(pts) < 3:
        return pts
    for _ in range(rounds):
        q = 0.75 * pts[:-1] + 0.25 * pts[1:]
        r = 0.25 * pts[:-1] + 0.75 * pts[1:]
        interleaved = np.empty((len(q) * 2, 2), dtype=float)
        interleaved[0::2] = q
        interleaved[1::2] = r
        pts = np.vstack([pts[0], interleaved, pts[-1]])
    return pts


def _split_wrapped_path(path, width, excluded=None):
    """Split a river at the map seam and anywhere no channel may be drawn.

    Standing water is a hydrologic node, not a strip of terrain carrying a
    visible centreline.  Incoming reaches stop at its shore and an outlet reach
    starts outside it.  The solver supplies those separate reaches in Hydrology
    V2; filtering here also keeps older saved-world paths from being painted
    across a lake while they are migrated.
    """
    sequences = []
    current = []
    previous_x = None
    for cell in np.asarray(path, dtype=np.int64):
        y, x = divmod(int(cell), width)
        if excluded is not None and bool(excluded[y, x]):
            if len(current) >= 2:
                sequences.append(current)
            current = []
            previous_x = None
            continue
        if previous_x is not None and abs(x - previous_x) > width // 2:
            if len(current) >= 2:
                sequences.append(current)
            current = []
        current.append((x + 0.5, y + 0.5))
        previous_x = x
    if len(current) >= 2:
        sequences.append(current)
    return sequences


def _split_wrapped_geometry(points, width, excluded=None, height=None):
    """Shared seam/pole parts, then split visual exclusions without new curves.

    Without a mask, pass height to identify the south frame; the north frame
    is always zero. Production supplies the native mask and grid height.
    """
    from .river_course import projected_parts
    if points is None:
        return []
    native_height = height if height is not None else (excluded.shape[0] if excluded is not None else np.inf)
    chunks, current = [], []
    array = np.asarray(points, dtype=float)
    if array.ndim == 2 and array.shape[1] >= 2:
        # The finite runs, found for the whole line at once.
        finite = np.isfinite(array[:, :2]).all(axis=1)
        edges = np.flatnonzero(np.diff(np.concatenate(([0], finite.view(np.int8), [0]))))
        chunks = [array[start:stop, :2] for start, stop in zip(edges[::2], edges[1::2]) if stop - start >= 2]
    else:
        for point in array:
            if point.size < 2 or not np.isfinite(point[:2]).all():
                if len(current) >= 2: chunks.append(current)
                current = []
            else:
                current.append(point[:2])
        if len(current) >= 2: chunks.append(current)
    sequences = []
    for chunk in chunks:
        for part in projected_parts(chunk, width, native_height):
            if excluded is None:
                sequences.append(list(part))
                continue
            # The excluded cells under a part's points, looked up together.
            xy = np.asarray(part)
            rows = np.clip(np.floor(xy[:, 1]), 0, excluded.shape[0] - 1).astype(np.int64)
            blocked = excluded[rows, np.floor(xy[:, 0]).astype(np.int64) % width].tolist()
            current = []
            for point, stop in zip(part, blocked):
                if stop:
                    if len(current) >= 2: sequences.append(current)
                    current = []
                else:
                    current.append(point)
            if len(current) >= 2: sequences.append(current)
    return sequences


def _river_overlay(grid, hydro, cfg, supersample=3,
                   color=(70, 143, 204, 255), target=None, land=None, casing=True):
    """A seam-safe, cased river network with preserved tributaries.

    The narrow blue-on-blue semi-transparent stroke used to dissolve into the
    shaded terrain after the supersampled layer was reduced. A restrained dark
    casing supplies a definite bank edge and the opaque core survives resize;
    drainage still controls the hierarchy and no channel is moved. The
    Satellite look draws water without a bank line (``casing=False``).
    """
    if getattr(hydro, 'finite_hydrology_schema', None) is not None:
        from .finite_hydrology import validate_finite_observation
        validate_finite_observation(hydro, grid)
        if hydro.finite_river_display is None:
            return Image.new('RGBA', tuple(target) if target else (grid.w, grid.h), (0, 0, 0, 0))
    finite = getattr(hydro, 'finite_river_display', None)
    if finite is not None:
        from .finite_river_display import finite_river_overlay
        if (getattr(hydro, 'finite_water_context_sha256', None) != finite.context_sha256
                or not np.array_equal(hydro.elev, finite.native_elevation_m)
                or not np.array_equal(hydro.land, finite.native_land)
                or not np.array_equal(hydro.water, finite.endpoint_depth_m > 0)
                or not np.array_equal(np.asarray(getattr(hydro, 'lake', hydro.water), dtype=bool)
                    | np.asarray(getattr(hydro, 'salt_pan', np.zeros_like(hydro.water)), dtype=bool), finite.endpoint_depth_m > 0)
                or not np.array_equal(getattr(hydro, 'channel_exclusion_mask', np.zeros_like(hydro.water)), finite.excluded_mask)):
            raise ValueError('Finite river rendering requires matching terrain, water endpoint and context')
        return finite_river_overlay(grid, finite, supersample=supersample, color=color, target=target)
    # The sheet may have been redrawn larger than the grid, in which case the
    # channels have to be inked at that size or every river lands in the
    # wrong place. Drawing finer also costs nothing here, since the network
    # was always supersampled before being reduced.
    target = tuple(target) if target else (grid.w, grid.h)
    scale = max(1, int(supersample), -(-target[0] // max(grid.w, 1)))
    overlay = Image.new("RGBA", (grid.w * scale, grid.h * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")
    # The standing water this sheet paints: a river is carried across a lake
    # the sheet hides (``_sheet_river_reaches``), so only shown water cuts it.
    shown_water = _shown_water(grid, hydro, cfg)
    excluded = (
        (shown_water if shown_water is not None else
         np.asarray(getattr(hydro, "lake", np.zeros((grid.h, grid.w))), dtype=bool)
         | np.asarray(getattr(hydro, "salt_pan", np.zeros((grid.h, grid.w))), dtype=bool))
        # Built ground a river runs under in culverts.
        | np.asarray(getattr(hydro, "channel_exclusion_mask",
                             np.zeros((grid.h, grid.w))), dtype=bool)
    )

    def draw_paths(records, width_px, fill):
        for record in records:
            geometry = record.get("geometry_xy")
            if geometry is not None:
                sequences = _split_wrapped_geometry(
                    geometry, grid.w, excluded=excluded)
            else:
                sequences = _split_wrapped_path(
                    record.get("path", []), grid.w, excluded=excluded)
            for sequence in sequences:
                points = np.asarray(sequence) * scale
                if geometry is None:
                    points = _chaikin(points, rounds=1)
                if len(points) < 2:
                    continue
                draw.line([tuple(p) for p in points], fill=fill,
                          width=max(1, int(round(width_px * scale))), joint="curve")

    def draw_deltas():
        """Distributaries where the simulation built a delta (world/deltas.py).

        Drawn after the rivers so each arm leaves the trunk at its apex, and
        cased like a trunk so it reads as the same water, only thinner. They
        run over the delta plain and stop at the coast: no ground is added.
        """
        ground = land if land is not None else getattr(hydro, "land", None)
        if ground is None:
            return
        from .deltas import distributaries, drawing_sites, trunk_width
        ground = np.asarray(ground, dtype=bool)
        if ground.shape != (grid.h, grid.w):
            return
        for site in drawing_sites(grid, hydro):
            trunk = trunk_width(site["drainage_km2"], cfg.river_threshold_km2)
            for arm in distributaries(grid, ground, site, blocked=excluded):
                points = np.asarray(arm) * scale
                # Tapered in three runs, as a reach is: narrower toward the sea.
                bounds = np.linspace(0, len(points) - 1, 4).astype(int)
                for extra, fill in ((0.45, (20, 49, 78, 150)), (0.0, color))[0 if casing else 1:]:
                    for index in range(3):
                        part = points[bounds[index]:bounds[index + 1] + 1]
                        if len(part) < 2:
                            continue
                        core = max(0.8, trunk * (0.66 - 0.24 * (index + 0.5) / 3))
                        draw.line([tuple(p) for p in part], fill=fill,
                                  width=max(1, int(round((core + extra) * scale))),
                                  joint="curve")

    reaches = _sheet_river_reaches(grid, hydro, land, target, shown_water=shown_water)
    if reaches:
        def stroke_width(reach):
            q = max(float(reach.get("mean_discharge_m3s", 0.0)), 0.01)
            order = max(int(reach.get("stream_order", 1)), 1)
            return float(np.clip(
                0.48 + 0.18 * order + 0.16 * np.log10(q + 1.0), 0.62, 2.8))

        by_id = {int(reach.get("id", index)): reach for index, reach in enumerate(reaches)}
        # A river carried across a lake the sheet hides feeds the reach
        # leaving the lake as a tributary feeds its trunk: that reach starts
        # as wide as the widest river drawn into it, not narrower.
        through = {}
        for reach in reaches:
            if reach.get("through_hidden_lake"):
                through.setdefault(int(reach.get("lake_outlet_reach", -1)), []).append(reach)
        # Each reach is drawn twice, casing then core, along the same split
        # geometry: split it once.
        split = {}

        def sequences_of(reach):
            key = id(reach)
            if key not in split:
                split[key] = _split_wrapped_geometry(reach["geometry_xy"], grid.w, excluded=excluded)
            return split[key]

        def draw_tapered(reach, extra, fill):
            """A reach widens from what feeds it to its own width, so a
            confluence reads as water joining water rather than a step."""
            geometry = reach.get("geometry_xy")
            own = stroke_width(reach) + extra
            feeders = [by_id[int(v)] for v in reach.get("upstream_reaches", []) or [] if int(v) in by_id]
            feeders += through.get(int(reach.get("id", -1)), [])
            start_width = (max(stroke_width(f) for f in feeders) + extra) if feeders else own * 0.72
            if geometry is None:
                draw_paths([reach], own, fill)
                return
            for sequence in sequences_of(reach):
                points = np.asarray(sequence) * scale
                if len(points) < 2:
                    continue
                pieces = max(1, min(6, len(points) // 4))
                bounds = np.linspace(0, len(points) - 1, pieces + 1).astype(int)
                for index in range(pieces):
                    part = points[bounds[index]:bounds[index + 1] + 1]
                    if len(part) < 2:
                        continue
                    width_px = start_width + (own - start_width) * (index + 0.5) / pieces
                    draw.line([tuple(p) for p in part], fill=fill,
                              width=max(1, int(round(width_px * scale))), joint="curve")

        for reach in sorted(
                reaches, key=lambda item: float(item.get("mean_discharge_m3s", 0.0))):
            if casing:
                draw_tapered(reach, 0.66, (20, 49, 78, 190))
            draw_tapered(reach, 0.0, color)
        draw_deltas()
        if (grid.w * scale, grid.h * scale) != target:
            overlay = overlay.resize(target, Image.Resampling.LANCZOS)
            pixels = np.asarray(overlay).copy()
            alpha = pixels[..., 3].astype(np.float32)
            pixels[..., 3] = np.where(
                alpha < 14.0, 0.0, np.clip((alpha - 10.0) * 1.12, 0.0, 255.0)
            ).astype(np.uint8)
            overlay = Image.fromarray(pixels, mode="RGBA")
        return overlay

    branches = getattr(hydro, "river_branches", None) or getattr(hydro, "rivers", [])
    # Bank casing first, then the water core. The casing is intentionally
    # weaker on tributaries so the network does not become a black comb.
    if casing:
        draw_paths(branches, 1.28, (21, 52, 82, 170))
    draw_paths(branches, 0.76, color)
    # Basin trunks are redrawn by size, so the hierarchy reads without turning
    # every tributary into a giant ribbon at its shared mouth.
    for system in reversed(getattr(hydro, "rivers", [])):
        ratio = max(float(system.get("drainage_km2", 1.0))
                    / max(float(cfg.river_threshold_km2), 1.0), 1.0)
        width_px = float(np.clip(0.85 + 0.42 * np.log10(ratio), 0.9, 2.6))
        if casing:
            draw_paths([system], width_px + 0.72, (20, 49, 78, 205))
        draw_paths([system], width_px, color)
    draw_deltas()
    if (grid.w * scale, grid.h * scale) != target:
        overlay = overlay.resize(target, Image.Resampling.LANCZOS)
        # Lanczos creates a good one-pixel antialias, but its faint outer lobes
        # made dense river networks look foggy. Retain the edge while removing
        # only the nearly transparent resampling dust.
        pixels = np.asarray(overlay).copy()
        alpha = pixels[..., 3].astype(np.float32)
        pixels[..., 3] = np.where(
            alpha < 14.0, 0.0, np.clip((alpha - 10.0) * 1.12, 0.0, 255.0)
        ).astype(np.uint8)
        overlay = Image.fromarray(pixels, mode="RGBA")
    return overlay


def _shown_water(grid, hydro, cfg):
    """The lakes and salt pans a sheet paints (world/lake_display.py), or
    None for a hydrology without lakes on this grid."""
    lake = getattr(hydro, "lake", None)
    if lake is None or np.shape(lake) != (grid.h, grid.w):
        return None
    from .lake_display import select_lakes_for_display
    displayed = getattr(hydro, "displayed_lakes", None) or select_lakes_for_display(
        grid, hydro, names=getattr(hydro, "names", None),
        profile=getattr(cfg, "lake_display_profile", "balanced"))
    return np.asarray(displayed.lake, dtype=bool) | np.asarray(displayed.salt_pan, dtype=bool)


def _sheet_river_reaches(grid, hydro, land, target, shown_water=None):
    """The reaches a sheet of ``target`` pixels draws, ended at its coast.

    The rivers drawn follow the sheet's scale (world/river_display.py), and
    each course that reaches the sea stops at the coast this sheet draws,
    meeting it square on, rather than running on over the water. Courses
    are in the units of ``grid``, the sheet's own (a denser drawing's
    reaches are scaled to it). Given the water the sheet paints
    (``shown_water``), a river is carried across a lake the sheet hides.
    """
    from .river_display import (basin_field, basin_threshold_km2, drawn_reaches,
                                drawn_threshold_km2, ends_in_sea, mask_sea, meet_the_sea,
                                through_hidden_lakes)
    reaches = list(getattr(hydro, "river_reaches", None) or [])
    if not reaches:
        return []
    km_per_px = float(grid.dlat_km) * grid.h / max(int(target[1]), 1)
    # Sheet cells per simulation cell: a denser sheet's grid is the scaled
    # one, and its saved reaches carry their own drainage and mouths, read
    # on the simulation's grid (world/upsample.py saved_river_reaches).
    cell = float(getattr(hydro, "drawing_scale", 1) or 1)
    native = getattr(hydro, "land", None) if cell == 1 else None
    field = getattr(hydro, "drainage_km2", None) if cell == 1 else None
    basin_id = getattr(hydro, "drainage_basin_id", None)
    basins = (basin_field(basin_id, field) if field is not None
              and np.shape(basin_id) == np.shape(field) else None)
    shown = drawn_reaches(reaches, drawn_threshold_km2(km_per_px), drainage=field,
                          basin_km2=basin_threshold_km2(km_per_px), basins=basins)
    ground = land if land is not None else getattr(hydro, "land", None)
    if ground is None or np.shape(ground) != (grid.h, grid.w):
        return shown
    is_sea = mask_sea(ground)
    out = []
    for reach in shown:
        geometry = reach.get("geometry_xy")
        if geometry is None or len(geometry) < 2:
            out.append(reach)
            continue
        drawn = meet_the_sea(np.asarray(geometry, dtype=float), is_sea, cell,
                             mouth=ends_in_sea(reach, native), width=grid.w)
        out.append(dict(reach, geometry_xy=drawn))
    if shown_water is not None and np.shape(shown_water) == (grid.h, grid.w):
        out = through_hidden_lakes(out, cell=cell, shown_water=mask_sea(~shown_water),
                                   is_sea=is_sea, width=grid.w)
    return out


def _visible_river_reaches(reaches, grid_width):
    """Apply a resolution-aware stream hierarchy to whole-world sheets."""
    reaches = list(reaches or [])
    if len(reaches) < 12:
        return reaches
    discharge = np.asarray([
        max(float(reach.get("mean_discharge_m3s", 0.0)), 0.0)
        for reach in reaches
    ], dtype=float)
    percentile = 72.0 if int(grid_width) <= 720 else 58.0
    cutoff = float(np.percentile(discharge, percentile)) if discharge.size else 0.0
    return [
        reach for reach in reaches
        if int(reach.get("stream_order", 1)) >= 2
        or float(reach.get("mean_discharge_m3s", 0.0)) >= cutoff
    ]


def _composite_rivers(img, grid, hydro, cfg, color=(70, 143, 204, 255), land=None,
                      casing=True):
    base = img.convert("RGBA")
    overlay = _river_overlay(grid, hydro, cfg, target=img.size, color=color,
                             land=land, casing=casing)
    return Image.alpha_composite(base, overlay).convert("RGB")


# ---------------------------------------------------------------------------
# Hero sheets
# ---------------------------------------------------------------------------


def _detail_sheet(rgb, land, grid, cfg, stream, coast_darkening=0.42):
    """Redraw a data sheet with sub-cell shoreline detail, if asked.

    Off by default and a strict identity when off: a relief sheet is a data
    product first, so it shows the mask the simulation produced unless
    somebody explicitly asks for something else.
    """
    scale = int(getattr(cfg, "data_map_detail_scale", 1) or 1)
    detail = float(getattr(cfg, "data_map_coast_detail", 0.0) or 0.0)
    if scale <= 1 and detail <= 0.0:
        return rgb
    from .subcell import apply_detail
    return apply_detail(rgb, land, grid, scale=scale, detail=detail,
                        seed=int(getattr(cfg, "seed", 0)), stream=stream,
                        coast_darkening=coast_darkening)


def _neighbour_sum(grid, values):
    """Sum the eight neighbours without materialising an eight-plane stack."""
    values = np.asarray(values)
    total = np.zeros(values.shape, dtype=np.float32)
    for dy in (-1, 0, 1):
        row = grid.roll_y(values, dy) if dy else values
        for dx in (-1, 0, 1):
            if dx or dy:
                total += np.roll(row, dx, axis=1) if dx else row
    return total


def _neighbour_any(grid, mask):
    """Whether any adjacent cell is true, with longitude wrapping only."""
    mask = np.asarray(mask, dtype=bool)
    result = np.zeros(mask.shape, dtype=bool)
    for dy in (-1, 0, 1):
        row = grid.roll_y(mask, dy) if dy else mask
        for dx in (-1, 0, 1):
            if dx or dy:
                result |= np.roll(row, dx, axis=1) if dx else row
    return result


def _neighbour_all(grid, mask):
    """Whether every adjacent cell is true, with longitude wrapping only."""
    mask = np.asarray(mask, dtype=bool)
    result = np.ones(mask.shape, dtype=bool)
    for dy in (-1, 0, 1):
        row = grid.roll_y(mask, dy) if dy else mask
        for dx in (-1, 0, 1):
            if dx or dy:
                result &= np.roll(row, dx, axis=1) if dx else row
    return result


def _graphical_landcover(rgb, grid, elev, land, biome_id, canopy):
    """Blend measured landcover into hypsometric colour without hard seams.

    Elevation remains the foundation: high or locally rugged ground keeps its
    rock tint.  At lower elevations, the saved biome and continuous canopy
    fields supply the green-to-dry variation visible on a graphical physical
    atlas.  A one-cell, land-only colour average softens classification edges;
    it never changes the biome IDs or lets ocean colour bleed through a coast.
    """
    if biome_id is None or np.shape(biome_id) != np.shape(land):
        return rgb
    ids = np.clip(np.asarray(biome_id, dtype=np.int64), 0, len(BIOME_COLORS) - 1)
    cover = grade_colors(BIOME_COLORS, "graphical")[ids].astype(np.float32)
    count = _neighbour_sum(grid, np.asarray(land, dtype=np.float32))
    for channel in range(3):
        around = _neighbour_sum(grid, cover[..., channel] * land)
        cover[..., channel] = (
            cover[..., channel] + .22 * around
        ) / (1.0 + .22 * count)

    local = (np.roll(elev, 2, 1) + np.roll(elev, -2, 1)
             + grid.roll_y(elev, 2) + grid.roll_y(elev, -2)) * .25
    rugged = np.clip(np.abs(elev - local) / 1400.0, 0.0, 1.0)
    high = np.clip((elev - 850.0) / 3600.0, 0.0, 1.0)
    weight = np.clip(.72 - .34 * high - .30 * rugged, .18, .72)
    weight *= land
    for channel in range(3):
        rgb[..., channel] *= 1.0 - weight
        rgb[..., channel] += cover[..., channel] * weight

    if canopy is not None and np.shape(canopy) == np.shape(land):
        density = np.clip(np.asarray(canopy, dtype=np.float64), 0.0, 1.0)
        forest = .24 * density * (1.0 - .55 * high) * land
        for channel, ink in enumerate((19.0, 64.0, 37.0)):
            rgb[..., channel] *= 1.0 - forest
            rgb[..., channel] += ink * forest
    return rgb


def _sand_tint(rgb, grid, land, ground_surface, strength):
    """Colour the ground an author described (white gypsum, black volcanic
    sand...) toward that sand. ``ground_surface`` is the saved material id
    per cell (see ``world.desert_ground``); None leaves the sheet untouched.
    The edge is feathered over one cell, as the graphical land cover is, so
    a described desert does not end in a stamped disc. ``rgb`` is tinted in
    place, a colour plane at a time, and returned."""
    if ground_surface is None or np.shape(ground_surface) != np.shape(land):
        return rgb
    from .desert_ground import MATERIALS
    ids = np.asarray(ground_surface, dtype=np.int64)
    land = np.asarray(land, dtype=bool)
    described = ((ids > 0) & land).astype(np.float64)
    if not described.any():
        return rgb
    palette = np.array([(0, 0, 0)] + [m.colour for m in MATERIALS], dtype=np.float64)
    material = np.clip(ids, 0, len(MATERIALS))
    around = _neighbour_sum(grid, described)
    weight = (described + .35 * around) / (1.0 + .35 * 8.0) * land
    weight = np.where(described > 0, 1.0, weight) * strength
    total = np.maximum(described + .35 * around, 1e-9)
    keep = 1.0 - weight
    for c in range(3):
        colour = palette[material, c] * described
        mixed = (colour + .35 * _neighbour_sum(grid, colour)) / total
        mixed *= weight
        rgb[..., c] *= keep
        rgb[..., c] += mixed
    return rgb


def _built_ground_tint(rgb, land, biome_id, map_style):
    """A built island's paved ground in its own colour (world/built_islands.py).

    The relief sheets colour the ground by its height, so a platform four
    metres above the sea read as the greenest lowland. Built ground is one
    biome class, the class every biome-coloured map already paints; here it
    is painted over the height tint as well, in place. A world without it is
    untouched.
    """
    if biome_id is None or np.shape(biome_id) != np.shape(land):
        return rgb
    from .biomes import BIOME_INDEX
    built = (np.asarray(biome_id) == BIOME_INDEX["built_ground"]) & np.asarray(land, dtype=bool)
    if not built.any():
        return rgb
    colour = grade_colors(BIOME_COLORS, map_style)[BIOME_INDEX["built_ground"]]
    rgb[built] = np.asarray(colour, dtype=float)
    return rgb


def _render_layer_tints(grid, cfg, elev, land, hydro, out_path, title, names, *,
                        pnginfo, map_style, draw_geography=True, draw_rivers=True,
                        biome_id=None):
    """A classic atlas sheet: stepped height and depth bands, flat.

    No hillshade, no shelf glow and no ground texture; the bands are the
    vector map's own (map_appearance.band_table), so the two agree. Lakes are
    the shallow sea band, coasts and rivers are drawn as on every sheet.
    """
    from .map_appearance import band_fill, band_ramp_stops, land_band_fill
    land_stops, sea_stops = band_ramp_stops(map_style)
    rgb = np.where(land[..., None], land_band_fill(elev, land_stops),
                   band_fill(np.minimum(elev, -1e-6), sea_stops))
    rgb = _built_ground_tint(rgb, land, biome_id, map_style)
    from .lake_display import select_lakes_for_display
    displayed = getattr(hydro, "displayed_lakes", None) or select_lakes_for_display(
        grid, hydro, names=names,
        profile=getattr(cfg, "lake_display_profile", "balanced"))
    lake = band_fill(np.array([-100.0]), sea_stops)[0]
    rgb = np.where(displayed.lake[..., None], lake, rgb)
    rgb = np.where(displayed.salt_pan[..., None], np.array([226.0, 222.0, 208.0]), rgb)
    nb = grid.neighbors8(land.astype(np.int8))
    coast = land & (nb.min(axis=0) == 0)
    coast_ink = .6
    if draw_geography:
        rgb = np.where(coast[..., None], rgb * coast_ink, rgb)
    rgb = _detail_sheet(rgb, land, grid, cfg, stream=1, coast_darkening=coast_ink)
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    river = tuple(int(v) for v in band_fill(np.array([-1500.0]), sea_stops)[0]) + (255,)
    if draw_geography and draw_rivers:
        img = _composite_rivers(img, grid, hydro, cfg, color=river, land=land)
    if cfg.draw_graticule:
        _graticule(img, grid, cfg.graticule_step_deg)
    captioned = img.copy()
    if title and cfg.draw_titles:
        _caption(captioned, title)
    _save_captioned(captioned, out_path, title if cfg.draw_titles else None, pnginfo, clean=img)
    return img


def _relief_image(grid, cfg, elev, bed, land, hydro, names, *, map_style, shallows,
                  biome_id, canopy, ground_surface, ice_thickness, draw_geography,
                  land_stops, sea_stops, water_level):
    """The relief sheet's pixels, before rivers, grid and caption.

    The colour planes are worked in place, the same sums in the same order
    as the whole-sheet expressions they replace: each of those held the
    sheet's three colour planes again (a hundred megabytes apiece at 2x),
    and every one was still held while the rivers were drawn. The water and
    the deltas are read first, from the masks alone, so their working
    planes are gone before the colour planes are made.
    """
    # General-purpose relief uses a cartographic selection. The raw masks stay
    # on ``hydro`` for river clipping, inspection and every scientific export.
    from .lake_display import select_lakes_for_display
    displayed = getattr(hydro, "displayed_lakes", None) or select_lakes_for_display(
        grid, hydro, names=names,
        profile=getattr(cfg, "lake_display_profile", "balanced"))
    lake = np.asarray(displayed.lake, dtype=bool)
    salt_pan = np.asarray(displayed.salt_pan, dtype=bool)
    # A delta reads as damp, reedy ground (laid on below), over the ground
    # its distributaries spread across and the measured delta plain -- only
    # where the simulation built a delta (world/deltas.py).
    from .deltas import fan_coverage, plain_mask
    ground = land & ~displayed.lake & ~displayed.salt_pan
    fan = getattr(hydro, "displayed_delta_fan", None)
    if fan is None:
        fan = fan_coverage(grid, hydro, ground,
                           plain=plain_mask(grid, hydro, land, bed) & ground,
                           blocked=displayed.lake | displayed.salt_pan)
    blurred = None
    if fan.any():
        # Soft-edged, so the delta reads as one stretch of wet ground rather
        # than the cells it was measured on.
        detail = max(1, int(getattr(hydro, "delta_detail_scale", 1)))
        coverage = np.empty(fan.shape, dtype=np.uint8)
        for top in range(0, fan.shape[0], BAND_ROWS):
            rows = slice(top, top + BAND_ROWS)
            coverage[rows] = (fan[rows] * 255).astype(np.uint8)
        blurred = np.asarray(Image.fromarray(coverage).filter(
            ImageFilter.GaussianBlur(0.5 * detail)))
        del coverage
    del fan, displayed

    sh = hillshade(grid, elev, cfg.hillshade_exaggeration, cfg.hillshade_azimuth_deg)
    # 1 shows the seafloor's relief through the sea colour; a flat sea is flat.
    sea_relief = sea_relief_shading(shallows)
    sea = ~land
    rgb = np.empty(np.shape(elev) + (3,))
    for top in range(0, rgb.shape[0], BAND_ROWS):
        rows = slice(top, top + BAND_ROWS)
        band, water = rgb[rows], sea[rows]
        band[...] = land_ramp(elev[rows], land_stops)
        band[water] = ramp(sea_colour_depth(elev[rows][water], shallows), sea_stops)
    if map_style == "graphical":
        rgb = _graphical_landcover(
            rgb, grid, elev, land, biome_id=biome_id, canopy=canopy)
    rgb = _sand_tint(rgb, grid, land, ground_surface, 0.72)
    rgb = _built_ground_tint(rgb, land, biome_id, map_style)
    from .ice_sheets import wash_ice_sheets
    rgb = wash_ice_sheets(rgb, land, ice_thickness)
    if map_style == "classic":
        shade = np.where(land, 0.42 + 0.78 * sh,
                         0.80 + 0.30 * (sea_relief * sh + (1 - sea_relief) * .7))[..., None]
        rgb *= shade
        del shade
        if shallows == "glow":
            shelf = (~land) & (elev > -260.0)
            rgb[shelf] = rgb[shelf] * .85 + np.array([110, 168, 190]) * .15
    else:
        # A broad fill light keeps ridges readable whichever way they run.
        fill = hillshade(grid, elev, cfg.hillshade_exaggeration * .7,
                         cfg.hillshade_azimuth_deg + 85, altitude_deg=55)
        contrast = .72 * sh
        fill *= .28
        contrast += fill
        del fill
        flat = .72 * np.sin(np.deg2rad(42)) + .28 * np.sin(np.deg2rad(55))
        contrast -= flat
        land_contrast = .94 if map_style == "graphical" else .72
        sea_contrast = .32 if map_style == "graphical" else .22
        shade = land_contrast * contrast
        shade[sea] = sea_relief * sea_contrast * contrast[sea]
        shade += 1
        rgb *= shade[..., None]
        del shade
        # Cool recesses and warm ridge light add depth without invented noise.
        shadow = np.clip(-contrast, 0, .6)
        highlight = np.clip(contrast, 0, .4)
        del contrast
        shadow_ink = (np.array([-14, -1, 12]) if map_style == "graphical"
                      else np.array([-9, 1, 13]))
        highlight_ink = (np.array([19, 13, 2]) if map_style == "graphical"
                         else np.array([14, 9, 1]))
        weight = np.where(land, 1.0, sea_relief)
        for channel in range(3):
            ink = shadow * shadow_ink[channel]
            ink += highlight * highlight_ink[channel]
            ink *= weight
            rgb[..., channel] += ink
        del shadow, highlight, weight, ink
        # Local elevation curvature supplies subtle rock texture from the
        # actual terrain. Longitude wraps; the grid handles the polar edges.
        texture = _curvature(grid, elev, 1)
        texture /= 250
        np.tanh(texture, out=texture)
        texture *= .035
        if map_style == "graphical":
            broad = _curvature(grid, elev, 3)
            broad /= 650.0
            np.tanh(broad, out=broad)
            broad *= .045
            texture += broad
            del broad
        grain = texture * (1.65 if map_style == "graphical" else 1.0)
        grain[sea] = sea_relief * texture[sea] * (.75 if map_style == "graphical" else .3)
        grain += 1
        rgb *= grain[..., None]
        del texture, grain

    if map_style == "classic":
        rgb[lake] = np.array([64, 118, 176]) * (0.7 + 0.5 * sh[lake])[:, None]
    else:
        rgb[lake] = (ramp(np.array(water_level), sea_stops)
                     * (0.88 + 0.16 * sh[lake])[:, None])
    rgb[salt_pan] = np.array([226, 222, 208]) * (0.7 + 0.5 * sh[salt_pan])[:, None]

    # The delta's wash: a cool green over the lowland colour, keeping its
    # relief shading.
    if blurred is not None:
        wash = np.array([74, 120, 116] if map_style != "classic" else [84, 128, 122], float)
        reed = ramp(np.array(-120.0), sea_stops) * 0.8
        for top in range(0, blurred.shape[0], BAND_ROWS):
            rows = slice(top, top + BAND_ROWS)
            soft = np.asarray(blurred[rows], dtype=float) / 255.0
            soft = np.where(ground[rows], soft, 0.0)
            half = 0.5 * soft
            keep = 1.0 - half
            light = 0.66 + 0.45 * sh[rows]
            for channel in range(3):
                rgb[rows, :, channel] *= keep
                tint = wash[channel] * light
                tint *= half
                rgb[rows, :, channel] += tint
            # On a sheet drawn finer than the simulation there is room for
            # the marsh sign: short water-coloured dashes across the delta.
            if detail >= 2:
                yy = np.arange(top, top + soft.shape[0])[:, None]
                xx = np.arange(soft.shape[1])[None, :]
                dash = (soft > 0.5) & (yy % 4 == 1) & ((xx + 3 * (yy // 4)) % 6 < 3)
                band = rgb[rows]
                band[dash] = band[dash] * 0.5 + reed * 0.5
        del blurred
    del sh, ground

    # Graphical relief carries the reference's luminous shelf edge. It is
    # derived from the saved land mask and bathymetry, not a painted coastline
    # displaced from the simulation.
    # The author's shallows choice can turn that edge off.
    if map_style == "graphical":
        if shallows == "glow":
            water_edge = (~land) & _neighbour_any(grid, land)
            water_halo = (~land) & _neighbour_any(grid, water_edge)
            shallow = ramp(np.array(-60.0), sea_stops)
            rgb[water_halo] = rgb[water_halo] * .87 + shallow * .13
            rgb[water_edge] = rgb[water_edge] * .62 + shallow * .38
        coast = land & ~_neighbour_all(grid, land)
    else:
        nb = grid.neighbors8(land.astype(np.int8))
        coast = land & (nb.min(axis=0) == 0)
        del nb

    # Coastline
    coast_ink = (.42 if map_style == "classic"
                 else .58 if map_style == "graphical" else .76)
    if draw_geography:
        rgb[coast] *= coast_ink

    rgb = _detail_sheet(rgb, land, grid, cfg, stream=1, coast_darkening=coast_ink)
    return Image.fromarray(np.clip(rgb, 0, 255, out=rgb).astype(np.uint8))


def _curvature(grid, elev, step):
    """``elev`` less the mean of its four neighbours ``step`` cells away,
    summed in the order the whole-sheet expression summed them."""
    around = np.roll(elev, step, 1)
    around += np.roll(elev, -step, 1)
    around += grid.roll_y(elev, step)
    around += grid.roll_y(elev, -step)
    around *= .25
    return np.subtract(elev, around, out=around)


def render_relief(grid, cfg, elev, land, hydro, out_path, title=None, names=None,
                  *, pnginfo=None, map_style="natural", biome_id=None,
                  canopy=None, shallows="glow", ground_surface=None,
                  draw_geography=True, draw_rivers=True, ice_thickness=None,
                  satellite=None):
    """The physical relief sheet.

    ``draw_rivers`` is the author's switch for the river ink (the
    presentation's ``rivers``); lakes, deltas and the coast stay. Off, the
    rivers are left out of the drawing only -- never out of the world.
    ``ice_thickness`` (the saved ``ice_thickness_m``) lifts the tints and
    the shading onto the ice sheets' surface; the ground under them stays
    ``elev`` for everything else. ``satellite`` carries the Satellite look's
    ground and water inputs at this grid (world/satellite.py), when the
    caller has them."""
    if getattr(hydro, 'finite_hydrology_schema', None) is not None:
        from .finite_hydrology import validate_finite_observation
        validate_finite_observation(hydro, grid, elev, land)
    from .ice_sheets import ice_surface
    bed, elev = elev, ice_surface(elev, land, ice_thickness)
    map_style = normalise_map_style(map_style)
    if map_style == "satellite":
        from .satellite import render_satellite_relief
        return render_satellite_relief(
            grid, cfg, elev, bed, land, hydro, out_path, title, names,
            pnginfo=pnginfo, inputs=satellite, biome_id=biome_id, canopy=canopy,
            ground_surface=ground_surface, ice_thickness=ice_thickness,
            draw_geography=draw_geography, draw_rivers=draw_rivers)
    from .map_appearance import tint_steps
    if tint_steps(map_style):
        return _render_layer_tints(grid, cfg, elev, land, hydro, out_path, title, names,
                                   pnginfo=pnginfo, map_style=map_style,
                                   draw_geography=draw_geography,
                                   draw_rivers=draw_rivers, biome_id=biome_id)
    shallows = normalise_shallows(shallows)
    land_stops, sea_stops = ramp_stops(map_style)
    water_level = -600.0 if map_style == "graphical" else -200.0
    img = _relief_image(grid, cfg, elev, bed, np.asarray(land, dtype=bool), hydro, names,
                        map_style=map_style, shallows=shallows, biome_id=biome_id,
                        canopy=canopy, ground_surface=ground_surface,
                        ice_thickness=ice_thickness, draw_geography=draw_geography,
                        land_stops=land_stops, sea_stops=sea_stops,
                        water_level=water_level)
    del elev
    water = tuple(int(v) for v in ramp(np.array(water_level), sea_stops)) + (255,)
    if draw_geography and draw_rivers:
        img = _composite_rivers(img, grid, hydro, cfg,
                                color=(70, 143, 204, 255) if map_style == "classic" else water,
                                land=land)
    if cfg.draw_graticule:
        _graticule(img, grid, cfg.graticule_step_deg)
    # Caption a copy, and hand back the clean sheet. The globe renderer
    # reprojects whatever it is given, and the caption bar sits on the top rows
    # of the image -- which are the north polar cap -- so a captioned sheet
    # paints a black smear over the pole of every globe.
    captioned = img.copy()
    if title and cfg.draw_titles:
        _caption(captioned, title)
    _save_captioned(captioned, out_path, title if cfg.draw_titles else None, pnginfo, clean=img)
    return img


def _biome_colours(rgb, land, canopy, sh, coast):
    # Modulate forest colour by how closed the canopy is.
    dark = rgb * 0.72
    rgb = np.where(land[..., None], rgb * (1 - 0.35 * canopy[..., None]) + dark * (0.35 * canopy[..., None]), rgb)

    shade = np.where(land, 0.55 + 0.62 * sh, 0.9 + 0.2 * sh)[..., None]
    rgb = rgb * shade

    rgb = np.where(coast[..., None], rgb * 0.45, rgb)

    return rgb


def render_biomes(grid, cfg, elev, land, hydro, biome_id, canopy, out_path,
                  title=None, *, pnginfo=None, map_style="natural",
                  ground_surface=None, draw_rivers=True, ice_thickness=None):
    from .ice_sheets import ice_surface
    sh = hillshade(grid, ice_surface(elev, land, ice_thickness),
                   cfg.hillshade_exaggeration * 0.8, cfg.hillshade_azimuth_deg)
    rgb = grade_colors(BIOME_COLORS, map_style)[biome_id]
    rgb = _sand_tint(rgb, grid, land, ground_surface, 0.85)

    from .raster_tiles import pixels
    fields = dict(rgb=rgb, land=land, canopy=canopy, sh=sh,
                  coast=land & (grid.neighbors8(land.astype(np.int8)).min(axis=0) == 0))
    # Subcell detailing consumes the unrounded colours: retain that path.
    if (int(getattr(cfg, 'data_map_detail_scale', 1) or 1) > 1
            or float(getattr(cfg, 'data_map_coast_detail', 0.0) or 0.0) > 0):
        rgb = _biome_colours(**fields)
    else:
        rgb = pixels(out_path, fields, lambda block: np.clip(
            _biome_colours(**block), 0, 255).astype(np.uint8), identity='biomes')
    rgb = _detail_sheet(rgb, land, grid, cfg, stream=1, coast_darkening=0.45)
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    if draw_rivers:
        img = _composite_rivers(
            img, grid, hydro, cfg, land=land)
    if cfg.draw_graticule:
        _graticule(img, grid, cfg.graticule_step_deg)
    captioned = img.copy()
    if title and cfg.draw_titles:
        _caption(captioned, title)
    _save_captioned(captioned, out_path, title if cfg.draw_titles else None, pnginfo, clean=img)
    return img


def _soils_pixels(elev, land, lake, soil_id, soil_depth_m, rockiness, sh, coast):
    rgb = SOIL_COLORS[np.asarray(soil_id, dtype=np.int16)].astype(np.float64)

    depth = np.clip(np.asarray(soil_depth_m, dtype=float) / 3.5, 0.0, 1.0)
    rock = np.asarray(rockiness, dtype=float)
    material = (0.90 + 0.10 * depth - 0.10 * rock)[..., None]
    shade = np.where(land, 0.58 + 0.58 * sh, 0.88 + 0.18 * sh)[..., None]
    rgb = rgb * material * shade

    # Oceans keep the familiar bathymetric ramp; the soil classification is a
    # terrestrial layer, not an excuse to flatten all water into one swatch.
    ocean = ~land
    rgb = np.where(
        ocean[..., None],
        SEA_RAMP(np.minimum(elev, 0.0)) * (0.88 + 0.18 * sh[..., None]),
        rgb)
    rgb = np.where(
        lake[..., None],
        np.array([65, 120, 176], dtype=float) * (0.72 + 0.42 * sh[..., None]),
        rgb)

    rgb = np.where(coast[..., None], rgb * 0.46, rgb)

    return np.clip(rgb, 0, 255).astype(np.uint8)


def render_soils(grid, cfg, elev, land, hydro, surface, out_path, title=None,
                 *, draw_rivers=True):
    """Render categorical soils while retaining relief and river context."""
    sh = hillshade(
        grid, elev, cfg.hillshade_exaggeration * 0.58,
        cfg.hillshade_azimuth_deg)
    from .raster_tiles import pixels
    fields = dict(elev=elev,
        land=land,
        lake=hydro.lake,
        soil_id=surface.soil_id,
        soil_depth_m=surface.soil_depth_m,
        rockiness=surface.rockiness,
        sh=sh,
        coast=land & (grid.neighbors8(land.astype(np.int8)).min(axis=0) == 0))
    rgb = pixels(out_path, fields, lambda block: _soils_pixels(**block),
                 identity=('soils', SOIL_COLORS))
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    if draw_rivers:
        img = _composite_rivers(img, grid, hydro, cfg, land=land)
    if cfg.draw_graticule:
        _graticule(img, grid, cfg.graticule_step_deg)
    captioned = img.copy()
    if title and cfg.draw_titles:
        _caption(captioned, title)
    _save_captioned(captioned, out_path, title if cfg.draw_titles else None, clean=img)
    return img


def _resources_pixels(elev, land, lake, primary_id, prospectivity, sh, coast):
    primary = np.asarray(primary_id, dtype=np.int16)
    colour = RESOURCE_COLORS[primary].astype(np.float64)
    confidence = np.asarray(prospectivity, dtype=float)
    neutral = np.array([173, 165, 145], dtype=float)
    strength = np.clip((confidence - 0.18) / 0.72, 0.0, 1.0)[..., None]
    rgb = neutral * (1.0 - strength) + colour * strength
    rgb *= np.where(land, 0.68 + 0.48 * sh, 1.0)[..., None]

    ocean = ~land
    sea = SEA_RAMP(np.minimum(elev, 0.0)) * (0.88 + 0.18 * sh[..., None])
    # Offshore oil and gas tints the shelf sea it lies under.
    offshore = ocean & np.isin(primary, [RESOURCE_INDEX[key] for key in OFFSHORE_KEYS])
    sea = np.where(offshore[..., None], sea * 0.45 + colour * 0.55, sea)
    rgb = np.where(ocean[..., None], sea, rgb)
    rgb = np.where(
        lake[..., None],
        np.array([65, 120, 176], dtype=float) * (0.72 + 0.42 * sh[..., None]),
        rgb)
    rgb = np.where(coast[..., None], rgb * 0.48, rgb)

    return np.clip(rgb, 0, 255).astype(np.uint8)


def render_resources(grid, cfg, elev, land, hydro, resources, out_path,
                     title=None, *, draw_rivers=True):
    """Render dominant geological provinces with confidence as saturation."""
    sh = hillshade(
        grid, elev, cfg.hillshade_exaggeration * 0.48,
        cfg.hillshade_azimuth_deg)
    from .raster_tiles import pixels
    fields = dict(elev=elev,
        land=land,
        lake=hydro.lake,
        primary_id=resources.primary_id,
        prospectivity=resources.prospectivity,
        sh=sh,
        coast=land & (grid.neighbors8(land.astype(np.int8)).min(axis=0) == 0))
    rgb = pixels(out_path, fields, lambda block: _resources_pixels(**block),
                 identity=('resources', RESOURCE_COLORS))
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    if draw_rivers:
        img = _composite_rivers(img, grid, hydro, cfg, land=land)
    if cfg.draw_graticule:
        _graticule(img, grid, cfg.graticule_step_deg)
    captioned = img.copy()
    if title and cfg.draw_titles:
        _caption(captioned, title)
    _save_captioned(captioned, out_path, title if cfg.draw_titles else None, clean=img)
    return img


def _graticule(img, grid, step=30):
    d = ImageDraw.Draw(img, "RGBA")
    w, h = img.size
    for lon in range(-180, 181, step):
        x = (lon + 180) / 360.0 * w
        d.line([(x, 0), (x, h)], fill=(255, 255, 255, 34), width=1)
    for lat in range(-90, 91, step):
        y = (90 - lat) / 180.0 * h
        d.line([(0, y), (w, y)], fill=(255, 255, 255, 34), width=1)
    d.line([(0, h / 2), (w, h / 2)], fill=(255, 255, 255, 70), width=1)


CAPTION_HEIGHT = 40


def _save_captioned(captioned, out_path, title, pnginfo=None, *, clean):
    """Keep every geographic pixel separately from the printable title.

    A caption overlays polar cells; cropping it cannot recover those cells.
    All captioned map types supply an equally sized clean projection source.
    """
    if out_path is None:
        return
    import os
    from PIL import PngImagePlugin
    info = pnginfo if pnginfo is not None else PngImagePlugin.PngInfo()
    if title:
        info.add_text("atlas_caption", str(title))
        info.add_text("atlas_caption_height", str(CAPTION_HEIGHT))
        source_dir = os.path.join(os.path.dirname(out_path), "projection_sources")
        os.makedirs(source_dir, exist_ok=True)
        clean.save(os.path.join(source_dir, os.path.basename(out_path)))
    captioned.save(out_path, pnginfo=info)


def _caption(img, text):
    d = ImageDraw.Draw(img, "RGBA")
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Times New Roman.ttf", 26)
    except Exception:
        font = ImageFont.load_default()
    d.rectangle([0, 0, img.size[0], CAPTION_HEIGHT], fill=(0, 0, 0, 110))
    d.text((14, 8), text, fill=(240, 238, 230, 255), font=font)


# ---------------------------------------------------------------------------
# Orthographic globes
# ---------------------------------------------------------------------------

def render_globes(grid, base_img, out_path, size=520, views=((0, 20), (90, 20), (180, 20), (270, 20)),
                  background=(14, 16, 22), pad=16):
    """Reproject the finished equirectangular sheet onto globes."""
    src = np.asarray(base_img).astype(np.float64)
    h, w = src.shape[:2]
    tiles = []
    for lon0, lat0 in views:
        yy, xx = np.mgrid[0:size, 0:size]
        u = (xx - size / 2) / (size / 2 - 2)
        v = -(yy - size / 2) / (size / 2 - 2)
        rho = np.hypot(u, v)
        inside = rho <= 1.0
        c = np.arcsin(np.clip(rho, 0, 1))
        lat0r, lon0r = np.deg2rad(lat0), np.deg2rad(lon0)
        with np.errstate(invalid="ignore", divide="ignore"):
            lat = np.arcsin(np.cos(c) * np.sin(lat0r) + v * np.sin(c) * np.cos(lat0r) / np.maximum(rho, 1e-9))
            lon = lon0r + np.arctan2(u * np.sin(c),
                                     rho * np.cos(lat0r) * np.cos(c) - v * np.sin(lat0r) * np.sin(c))
        px = ((np.rad2deg(lon) + 180.0) % 360.0) / 360.0 * w
        py = (90.0 - np.rad2deg(lat)) / 180.0 * h
        x0 = np.clip(px.astype(int), 0, w - 1)
        y0 = np.clip(py.astype(int), 0, h - 1)
        tile = src[y0, x0]
        tile[~inside] = background
        # soft limb
        limb = np.clip((1.0 - rho) * 26.0, 0, 1)[..., None]
        tile = tile * (0.35 + 0.65 * limb) + np.array(background) * (1 - limb) * 0.0
        tiles.append(np.clip(tile, 0, 255).astype(np.uint8))

    cols = 2
    rows = int(np.ceil(len(tiles) / cols))
    canvas = np.full((rows * size + pad * (rows + 1), cols * size + pad * (cols + 1), 3),
                     background, dtype=np.uint8)
    for i, t in enumerate(tiles):
        r, c = divmod(i, cols)
        y = pad + r * (size + pad)
        x = pad + c * (size + pad)
        canvas[y:y + size, x:x + size] = t
    Image.fromarray(canvas).save(out_path)


# ---------------------------------------------------------------------------
# Analytical sheets (matplotlib)
# ---------------------------------------------------------------------------

# How many times denser than the saved sheet an analytical figure is drawn.
# A figure's size is set in inches and its lines, markers and lettering in
# points, so raising the dots per inch draws the same page again with every
# stroke in proportion -- a sharper sheet, not an enlarged one. A context
# variable rather than an argument keeps every sheet's signature as it was,
# and keeps one request's density from reaching a figure another thread is
# drawing at the same moment (world.sheet_density).
_FIGURE_DENSITY = contextvars.ContextVar("figure_density", default=1)


@contextlib.contextmanager
def figure_density(scale):
    """Draw the analytical figures inside this block `scale` times denser."""
    token = _FIGURE_DENSITY.set(int(scale))
    try:
        yield
    finally:
        _FIGURE_DENSITY.reset(token)


def _base_fig(grid, figsize=(16, 8.6)):
    fig, ax = plt.subplots(figsize=figsize, dpi=110 * _FIGURE_DENSITY.get())
    ax.set_xlim(-180, 180)
    ax.set_ylim(-90, 90)
    ax.set_xticks(range(-180, 181, 30))
    ax.set_yticks(range(-90, 91, 30))
    ax.tick_params(labelsize=8, colors="#555")
    ax.grid(alpha=0.15, lw=0.5)
    return fig, ax


def _coast(ax, grid, land, color="k", lw=0.7):
    ax.contour(grid.lon_deg, grid.lat_deg, land.astype(float), levels=[0.5],
               colors=color, linewidths=lw)


def _finish(fig, ax, title, path, cbar=None, label=""):
    ax.set_title(title, fontsize=13, pad=10)
    if cbar is not None:
        cb = fig.colorbar(cbar, ax=ax, fraction=0.025, pad=0.015)
        cb.set_label(label, fontsize=9)
        cb.ax.tick_params(labelsize=8)
    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)


#: Each plate boundary's colour, line weight and legend: the plate sheet and
#: the map browser's tectonics view (world/tectonic_map.py) share them.
BOUNDARY_STYLES = {
    COLLIDE:   ("#b00020", 2.6, "continental collision (fold mountains)"),
    SUBDUCT:   ("#ff7f0e", 2.4, "subduction margin (trench + cordillera)"),
    ARC:       ("#8c6d1f", 1.8, "intra-oceanic arc"),
    RIDGE:     ("#1f77b4", 1.6, "spreading ridge"),
    RIFT:      ("#7b1fa2", 2.0, "continental rift"),
    TRANSFORM: ("#4a4a4a", 1.0, "transform fault"),
}


#: One colour per plate, plate ``i`` taking ``PLATE_COLOURS[i % 20]``: the
#: plate sheet, the World map's plate view and its key, and the continent's
#: plates all share it. Kept close to matplotlib's tab20, but every pair stays
#: at least dE 9 apart for red-green colour-blind readers, both as the key
#: swatch and in the map's paler tint (tests/test_map_colour_vision.py).
PLATE_COLOURS = (
    "#0966a0", "#aacfff", "#fd7e03", "#eca664", "#34aa3e",
    "#9fe893", "#cd171f", "#f99e96", "#9f72cc", "#bda1d2",
    "#8a5448", "#b6888a", "#d063a2", "#f3b0d0", "#6e6a6c",
    "#d4d1bf", "#c1c22f", "#e0e27a", "#009aa7", "#a2e8f6",
)


def plate_colour(plate_id):
    """The hex colour of one plate (see :data:`PLATE_COLOURS`)."""
    return PLATE_COLOURS[int(plate_id) % len(PLATE_COLOURS)]


def render_plates(grid, tec, land, out_path):
    fig, ax = _base_fig(grid)
    n = len(tec.plates)
    cmap = ListedColormap([plate_colour(index) for index in range(n)])
    ax.pcolormesh(grid.lon_deg, grid.lat_deg, tec.plate_id, cmap=cmap, alpha=0.55,
                  shading="auto", vmin=-0.5, vmax=n - 0.5)

    for bt, (col, lw, lab) in BOUNDARY_STYLES.items():
        m = tec.btype == bt
        if not m.any():
            continue
        yy, xx = np.nonzero(m)
        ax.scatter(grid.lon_deg[xx], grid.lat_deg[yy], s=lw * 1.6, c=col,
                   marker="s", linewidths=0, label=lab)

    # Plate motion vectors. Direction is what matters here, so normalise:
    # the raw angular velocities are small enough that a shared scale renders
    # every arrow as a dot.
    step = 36
    ue = tec.vel_e[::step, ::step]
    un = tec.vel_n[::step, ::step]
    mag = np.hypot(ue, un)
    ref = max(float(np.percentile(mag, 90)), 1e-12)
    scale_f = np.clip(mag / ref, 0.35, 1.4) / np.maximum(mag, 1e-12)
    ax.quiver(grid.lon_deg[::step], grid.lat_deg[::step],
              ue * scale_f, un * scale_f,
              color="#111", scale=30, width=0.0022, alpha=0.75)

    # The correlated snapshot model is organized around a few primary ridge
    # contacts. Mark them explicitly so the arrows can be read as a system,
    # rather than as another unexplained field of directions.
    for index, anchor in enumerate(
            getattr(tec, "primary_ridge_anchors", [])):
        point = np.asarray(anchor["xyz"], dtype=float)
        lat = np.rad2deg(np.arcsin(np.clip(point[2], -1.0, 1.0)))
        lon = np.rad2deg(np.arctan2(point[1], point[0]))
        ax.scatter(
            lon, lat, marker="D", s=42, color="#f7f2c8",
            edgecolor="#075f82", linewidth=1.2, zorder=8)
        ax.annotate(
            f"R{index + 1}", (lon, lat), xytext=(5, 5),
            textcoords="offset points", fontsize=7.5, fontweight="bold",
            color="#063f58", zorder=9)

    _coast(ax, grid, land, color="#111", lw=0.8)
    ax.legend(loc="lower left", fontsize=7.5, framealpha=0.9, markerscale=4, ncol=3)
    _finish(
        fig, ax,
        "Lithospheric plates carry continental crust — boundary types and motion",
        out_path)


def render_scalar(grid, land, field, out_path, title, cmap, label,
                  vmin=None, vmax=None, mask_ocean=False, log=False):
    fig, ax = _base_fig(grid)
    f = np.where(~land, np.nan, field) if mask_ocean else field
    if log:
        f = np.log10(np.maximum(f, 1e-3))
    im = ax.pcolormesh(grid.lon_deg, grid.lat_deg, f, cmap=cmap, shading="auto",
                       vmin=vmin, vmax=vmax)
    _coast(ax, grid, land, color="#111", lw=0.8)
    _finish(fig, ax, title, out_path, cbar=im, label=label)


def precipitation_color_scale():
    """Return the shared categorical rainfall palette and physical thresholds."""
    # with_extremes, not set_under/over/bad: Matplotlib 3.11 deprecates the
    # setters, and the copy it returns keeps the name and the colours.
    cmap = ListedColormap(PRECIPITATION_COLORS, name="atlas_annual_rainfall").with_extremes(
        under=PRECIPITATION_COLORS[0], over=PRECIPITATION_OVER_COLOR,
        bad=PRECIPITATION_OCEAN_COLOR)
    norm = BoundaryNorm(PRECIPITATION_BOUNDS_MM, cmap.N, clip=False)
    return cmap, norm


def render_precipitation(grid, land, field, out_path):
    """Render total annual rainfall as comparable, discrete mm/year bands."""
    fig, ax = _base_fig(grid, figsize=(17, 8.6))
    ax.set_facecolor(PRECIPITATION_OCEAN_COLOR)
    rainfall = np.ma.masked_where(~land, np.maximum(np.asarray(field), 0.0))
    cmap, norm = precipitation_color_scale()
    im = ax.pcolormesh(
        grid.lon_deg,
        grid.lat_deg,
        rainfall,
        cmap=cmap,
        norm=norm,
        shading="auto",
    )
    _coast(ax, grid, land, color="#34383b", lw=0.75)
    ax.set_title("Total annual rainfall — discrete bands", fontsize=13, pad=10)
    cb = fig.colorbar(
        im,
        ax=ax,
        fraction=0.032,
        pad=0.018,
        boundaries=PRECIPITATION_BOUNDS_MM,
        ticks=PRECIPITATION_BOUNDS_MM,
        # Equal-height swatches keep the dry thresholds legible; the labels
        # carry the unequal physical ranges.
        spacing="uniform",
        extend="max",
    )
    tick_labels = [f"{int(value):,}" for value in PRECIPITATION_BOUNDS_MM]
    tick_labels[-1] += "+"
    cb.set_ticklabels(tick_labels)
    cb.set_label("total annual precipitation (mm/year)", fontsize=9)
    cb.ax.tick_params(labelsize=7.5)
    fig.tight_layout()
    fig.savefig(out_path, facecolor="white")
    plt.close(fig)


def render_precipitation_products(grid, land, field, out_dir):
    """Write the current banded rainfall map and its compatibility alias.

    The versioned filename prevents an old continuous-colour raster from being
    mistaken for the current product after an application update.  The legacy
    alias remains for exports, scripts, and saved dashboards that know the
    original filename.
    """
    os.makedirs(out_dir, exist_ok=True)
    versioned = os.path.join(out_dir, PRECIPITATION_BANDS_FILENAME)
    legacy = os.path.join(out_dir, PRECIPITATION_LEGACY_FILENAME)
    render_precipitation(grid, land, field, versioned)
    shutil.copyfile(versioned, legacy)
    return versioned


def render_winds(grid, land, season_name, data, out_path):
    fig, ax = _base_fig(grid)
    im = ax.pcolormesh(grid.lon_deg, grid.lat_deg, data["pressure"], cmap="RdBu_r",
                       shading="auto", vmin=-16, vmax=16)
    step = 22
    u = data["wind_u"][::step, ::step]
    v = data["wind_v"][::step, ::step]
    # Compress the length scale: a handful of cells with steep pressure
    # gradients would otherwise draw arrows long enough to cross the map and
    # bury the pattern everywhere else.
    mag = np.hypot(u, v)
    ref = max(float(np.percentile(mag, 85)), 1e-9)
    shown = np.sqrt(np.clip(mag / ref, 0.0, 3.0)) / np.maximum(mag, 1e-9)
    ax.quiver(grid.lon_deg[::step], grid.lat_deg[::step], u * shown, v * shown,
              color="#111", scale=42, width=0.0016, alpha=0.85)
    _coast(ax, grid, land, color="#111", lw=0.9)
    _finish(fig, ax,
            f"Pressure anomaly and prevailing winds — {season_name} "
            f"(solar declination {signed_figure(data['declination_deg'], 1)}°)",
            out_path, cbar=im, label="sea-level pressure anomaly (hPa)")


_STREAMLINES = threading.Lock()


@contextlib.contextmanager
def _plain_streamlines():
    """Matplotlib's streamlines with its point lookups read from plain lists.

    ``streamplot`` integrates every line a point at a time, and each step
    reads its grids through ``interpgrid`` on masked arrays: four masked
    scalar reads a call, some 280,000 for the currents map, two thirds of
    its time. Here a read at one point takes the same corners from lists
    made once per grid and does the same sums in the same order on the same
    doubles, so every line, and every pixel, is the one matplotlib draws;
    a masked corner ends the line as a masked sum does. Anything else (a
    float32 grid, the per-line widths read along whole arrays) goes to
    matplotlib's own ``interpgrid``.
    """
    from matplotlib import streamplot as module
    with _STREAMLINES:
        original = module.interpgrid
        tables = {}

        def interpgrid(a, xi, yi):
            if type(xi) not in _SCALARS or type(yi) not in _SCALARS:
                return original(a, xi, yi)
            table = tables.get(id(a))
            if table is None:
                plain = (isinstance(a, np.ma.MaskedArray) and a.ndim == 2
                         and a.dtype == np.float64)
                # ``a`` is kept with its lists, so its id is not reused meanwhile.
                table = tables[id(a)] = (a, plain and np.ma.getdata(a).tolist(),
                                         plain and np.ma.getmaskarray(a).tolist())
            _a, values, masked = table
            if values is False:
                return original(a, xi, yi)
            ny, nx = len(values), len(values[0])
            x = int(xi)
            y = int(yi)
            xn = x if x == nx - 1 else x + 1
            yn = y if y == ny - 1 else y + 1
            row, below = masked[y], masked[yn]
            if row[x] or row[xn] or below[x] or below[xn]:
                raise module.TerminateTrajectory
            row, below = values[y], values[yn]
            xt = xi - x
            yt = yi - y
            a0 = row[x] * (1 - xt) + row[xn] * xt
            a1 = below[x] * (1 - xt) + below[xn] * xt
            return np.float64(a0 * (1 - yt) + a1 * yt)

        module.interpgrid = interpgrid
        try:
            yield
        finally:
            module.interpgrid = original


_SCALARS = (int, float, np.float64)


def render_currents(grid, land, climate, out_path):
    fig, ax = _base_fig(grid)
    im = ax.pcolormesh(grid.lon_deg, grid.lat_deg,
                       np.where(land, np.nan, climate.sst_anomaly),
                       cmap="RdBu_r", shading="auto", vmin=-6, vmax=6)
    # streamplot requires a strictly increasing y axis; our grid runs north to
    # south, so reverse row order without changing northward velocity's sign.
    # Streamplot integrates in lon/lat coordinates: a metre east spans more
    # longitude at high latitude. Mask land so paths stop at the shoreline.
    speed = np.hypot(climate.current_u, climate.current_v)
    u = np.ma.masked_where(land, climate.current_u / np.cos(grid.lat2d))
    v = np.ma.masked_where(land, climate.current_v)
    with _plain_streamlines():
        ax.streamplot(grid.lon_deg, grid.lat_deg[::-1],
                      u[::-1], v[::-1],
                      density=2.2, linewidth=np.clip(speed[::-1] * 2.2, 0.2, 1.8),
                      color="#0d0d0d", arrowsize=0.6)
    _coast(ax, grid, land, color="#111", lw=0.9)
    _finish(fig, ax, "Wind-driven currents (relative strength) and the sea-surface temperature "
                     "anomaly of currents and upwelling", out_path, cbar=im,
            label="SST anomaly from currents and upwelling (°C)")


def render_biome_legend(grid, land, biome_id, out_path):
    from .biome_display import biome_display_rows

    fig, ax = _base_fig(grid)
    cmap = ListedColormap(BIOME_COLORS / 255.0)
    ax.pcolormesh(grid.lon_deg, grid.lat_deg, biome_id, cmap=cmap, shading="auto",
                  vmin=0, vmax=len(BIOME_NAMES) - 1)
    _coast(ax, grid, land, color="#111", lw=0.8)
    present = set(biome_id.reshape(-1).tolist())
    handles = [plt.Line2D([], [], marker="s", ls="", markersize=8,
                          color=BIOME_COLORS[i] / 255.0, label=BIOME_NAMES[i])
               for i, _ in biome_display_rows() if i in present]
    ax.legend(handles=handles, loc="center left", bbox_to_anchor=(1.005, 0.5),
              fontsize=7.5, frameon=False)
    ax.set_title("Biomes", fontsize=13, pad=10)
    fig.tight_layout()
    fig.savefig(out_path, facecolor="white", bbox_inches="tight")
    plt.close(fig)


def _civilization_route_segments(grid, path):
    """Return seam-safe longitude/latitude segments for one solved route."""
    segments, current, previous_col = [], [], None
    for row, col in np.asarray(path, dtype=np.int64):
        row = int(np.clip(row, 0, grid.h - 1))
        col = int(col) % grid.w
        if previous_col is not None and abs(col - previous_col) > grid.w // 2:
            if len(current) >= 2:
                segments.append(current)
            current = []
        current.append((float(grid.lon2d_deg[row, col]),
                        float(grid.lat2d_deg[row, col])))
        previous_col = col
    if len(current) >= 2:
        segments.append(current)
    return segments


def _civilization_town_labels(civ, limit=54):
    """Choose a legible, suitability-ranked sample of minor towns."""
    occupied = [(float(row["lat"]), float(row["lon"]))
                for row in list(civ.cradles) + list(civ.secondary)]
    selected = []
    candidates = sorted(
        enumerate(getattr(civ, "towns", []), 1),
        key=lambda item: -float(item[1].get("suitability", 0.0)))
    for number, town in candidates:
        lat, lon = float(town["lat"]), float(town["lon"])
        separated = True
        for other_lat, other_lon in occupied:
            dx = abs(lon - other_lon)
            dx = min(dx, 360.0 - dx) * max(0.25, np.cos(np.deg2rad(lat)))
            dy = abs(lat - other_lat)
            if (dx / 7.0) ** 2 + (dy / 4.0) ** 2 < 1.0:
                separated = False
                break
        if not separated:
            continue
        selected.append((number, town))
        occupied.append((lat, lon))
        if len(selected) >= max(0, int(limit)):
            break
    return selected


# ---------------------------------------------------------------------------
# The Settlement and Landmarks sheets: drawn as maps, not as charts
# ---------------------------------------------------------------------------
#
# Both used to be matplotlib figures -- a white page, axes, tick labels, a
# colour bar and a legend -- and the Landmarks one was the picture a build
# ended on. They are now bare equirectangular plates like the relief sheet:
# the whole image is the world, coasts are traced between cell centres
# rather than stepped, and the key lives in the app's own key panel
# (world/map_catalog.py ``value_scale``), not on the picture.

#: The sheets are drawn at a whole number of pixels a cell, reaching about
#: this width, and never wider than SHEET_MAX_WIDTH.
SHEET_TARGET_WIDTH = 2160
SHEET_MAX_WIDTH = 4096
#: Lines and symbols are drawn this many times finer and reduced, which is
#: what smooths their edges (PIL draws lines without antialiasing).
SHEET_SUPERSAMPLE = 2

from .sheet_style import (  # noqa: E402 - the sheets' colours, shared with their keys
    AUTHOR_MARK, CAPITAL_MARK, CENTRE_MARK, CIVILIZATION_ROAD_STYLE,
    CIVILIZATION_SEA_LANE_STYLE, LANDMARK_GROUND_STOPS, LANDMARK_GROUND_TOP_M,
    PASS_MARK, POWER_MARK, SHEET_COAST, SHEET_HALO, SHEET_LAKE, SHEET_RIVER,
    SHEET_SEA, SHEET_SHORE, SUITABILITY_STOPS, TOWN_MARK, landmarks_key,
    settlement_key)

SUITABILITY_RAMP = _ramp(SUITABILITY_STOPS)
LANDMARK_GROUND_RAMP = _ramp(LANDMARK_GROUND_STOPS)


def suitability_colours(values):
    """Settlement suitability (0 to 1) in the Settlement sheet's colours,
    float RGB; the sharpened windows and the flat sheet paint with it."""
    return SUITABILITY_RAMP(np.clip(np.asarray(values, dtype=np.float64), 0.0, 1.0))


def _sheet_scale(grid):
    """Pixels a cell for a settlement sheet of this grid."""
    width = max(int(grid.w), 1)
    scale = -(-SHEET_TARGET_WIDTH // width)
    return int(max(1, min(scale, SHEET_MAX_WIDTH // width)))


def _sheet_unit(width_px):
    """Pixels a point on a sheet this wide: line widths, symbols and type
    keep their proportion to the world whatever size the sheet is drawn."""
    return max(0.75, float(width_px) / SHEET_TARGET_WIDTH) * 1.6


def _sheet_upsample(field, scale, soften=0.0):
    """A cell field at ``scale`` pixels a cell, smooth between cell centres
    (bicubic) and continuous across the date line; ``soften`` blurs it by
    that many cells more, across the date line too."""
    field = np.asarray(field, dtype=np.float32)
    if scale == 1 and not soften:
        return field.copy()
    h, w = field.shape
    pad = 2 if w > 4 else 0
    if pad:
        field = np.concatenate([field[:, -pad:], field, field[:, :pad]], axis=1)
    image = Image.fromarray(np.ascontiguousarray(field)).resize(
        (field.shape[1] * scale, h * scale), Image.Resampling.BICUBIC)
    out = np.asarray(image, dtype=np.float32)
    if soften:
        import cv2
        out = cv2.GaussianBlur(out, (0, 0), sigmaX=float(soften) * scale,
                               borderType=cv2.BORDER_REPLICATE)
    return out[:, pad * scale:(pad + w) * scale] if pad else out


def _sheet_coverage(mask, scale):
    """How much of each pixel a cell mask covers, rounded between cell
    centres: upsampled, then softened by under half a cell so the coast
    turns its corners instead of stepping round them. A lone cell keeps
    more than half its centre, so no island is lost."""
    return _sheet_upsample(np.asarray(mask, dtype=np.float32), scale,
                           soften=0.45 if scale > 1 else 0.0)


def _fill_sea_from_land(values, land, steps=3):
    """Carry a land-only field a few cells out to sea, so smoothing it does
    not fade every coast toward the sea's value."""
    values = np.where(land, np.asarray(values, dtype=np.float32), 0.0).astype(np.float32)
    known = np.asarray(land, dtype=bool).copy()
    for _ in range(int(steps)):
        total = np.zeros_like(values)
        count = np.zeros(values.shape, dtype=np.float32)
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            total += np.roll(np.where(known, values, 0.0), shift, axis=axis)
            count += np.roll(known, shift, axis=axis)
        grow = ~known & (count > 0)
        values[grow] = total[grow] / count[grow]
        known |= grow
    return values


def _sheet_base(grid, cfg, elev, land, hydro, tint, scale):
    """The ground of a settlement sheet, RGB uint8: ``tint`` (float RGB on
    the grid, land only) under a soft hillshade, a sea with a shallow band
    along the coast, lakes, a coast traced between cell centres and the
    rivers. Returns the image and the land's coverage at its pixels."""
    land = np.asarray(land, dtype=bool)
    coverage = _sheet_coverage(land, scale)
    # One to two pixels of edge whatever the scale: the coast is a line.
    alpha = np.clip((coverage - 0.5) * scale + 0.5, 0.0, 1.0)[..., None]

    height = np.asarray(elev, dtype=np.float64)
    try:
        shade = hillshade(grid, height, float(getattr(cfg, "hillshade_exaggeration", 5.0) or 5.0) * 0.8,
                          float(getattr(cfg, "hillshade_azimuth_deg", 315.0) or 315.0))
    except Exception:  # noqa: BLE001 - a flat sheet is still a sheet
        shade = np.full(land.shape, np.sin(np.deg2rad(42.0)))
    # 1 on level ground; the lit and shaded slopes either side of it.
    shade = np.clip(1.0 + 0.62 * (np.asarray(shade, dtype=np.float32) - np.sin(np.deg2rad(42.0))),
                    0.74, 1.12)
    shade = _sheet_upsample(np.where(land, shade, 1.0), scale)[..., None]

    ground = np.stack([_sheet_upsample(_fill_sea_from_land(tint[..., c], land), scale)
                       for c in range(3)], axis=-1)
    ground *= shade

    # The shallow band: the land's coverage spread a little way out to sea.
    reach = Image.fromarray((np.clip(coverage, 0.0, 1.0) * 255).astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(radius=max(2.0, 1.6 * scale)))
    band = np.clip(np.asarray(reach, dtype=np.float32) / 255.0 * 2.4, 0.0, 1.0)[..., None]
    sea = (np.asarray(SHEET_SEA, dtype=np.float32) * (1.0 - band)
           + np.asarray(SHEET_SHORE, dtype=np.float32) * band)

    rgb = ground * alpha + sea * (1.0 - alpha)
    water = _shown_water(grid, hydro, cfg) if hydro is not None else None
    if water is not None and np.any(water & land):
        lake = np.clip((_sheet_coverage(water & land, scale) - 0.5) * scale + 0.5,
                       0.0, 1.0)[..., None]
        rgb = rgb * (1.0 - lake) + np.asarray(SHEET_LAKE, dtype=np.float32) * lake
    # The coast's ink: the half-way line of the land's coverage.
    ink = np.clip(1.0 - np.abs(coverage - 0.5) * scale / 0.8, 0.0, 1.0)[..., None] * 0.85
    rgb = rgb * (1.0 - ink) + np.asarray(SHEET_COAST, dtype=np.float32) * ink
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")

    if hydro is not None:
        try:
            image = _composite_rivers(image, grid, hydro, cfg if cfg is not None else _SheetConfig(),
                                      color=SHEET_RIVER, land=land, casing=False)
        except Exception:  # noqa: BLE001 - a sheet without its rivers drawn
            major = np.asarray(getattr(hydro, "is_major_river", np.zeros(land.shape)), dtype=bool)
            if major.shape == land.shape and major.any():
                river = np.clip((_sheet_upsample(major.astype(np.float32), scale) - 0.35) * 2.0,
                                0.0, 1.0)[..., None] * 0.8
                pixels = np.asarray(image, dtype=np.float32)
                pixels = pixels * (1.0 - river) + np.asarray(SHEET_RIVER[:3], np.float32) * river
                image = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8), "RGB")
    return image, coverage


class _SheetConfig:
    """What the river overlay reads of a config, for a caller without one."""
    river_threshold_km2 = 2000.0
    lake_display_profile = "balanced"


_DASH_PATTERNS = {"-": None, "--": (3.7, 1.6), "-.": (6.4, 1.6, 1.0, 1.6), ":": (1.0, 1.65)}


def _dash_pattern(style):
    """A matplotlib line style as on/off lengths in line widths, or None."""
    if isinstance(style, tuple):
        return tuple(float(part) for part in style[1]) if len(style) > 1 and style[1] else None
    return _DASH_PATTERNS.get(style)


def _dashed(draw, points, fill, width, pattern):
    """A polyline in dashes: ``pattern`` alternates on and off, in pixels."""
    index, left, on = 0, float(pattern[0]), True
    for (x0, y0), (x1, y1) in zip(points[:-1], points[1:]):
        length = float(np.hypot(x1 - x0, y1 - y0))
        at = 0.0
        while length - at > 1e-6:
            step = min(left, length - at)
            if on:
                t0, t1 = at / length, (at + step) / length
                draw.line([(x0 + (x1 - x0) * t0, y0 + (y1 - y0) * t0),
                           (x0 + (x1 - x0) * t1, y0 + (y1 - y0) * t1)], fill=fill, width=width)
            at += step
            left -= step
            if left <= 1e-6:
                index = (index + 1) % len(pattern)
                left, on = float(pattern[index]), not on


def _rgba(colour, alpha=1.0):
    if isinstance(colour, str):
        colour = tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return tuple(int(v) for v in colour[:3]) + (int(round(255 * float(alpha))),)


class _SheetInk:
    """Lines and marks on a settlement sheet, drawn finer and reduced."""

    def __init__(self, size, unit):
        self.ss = SHEET_SUPERSAMPLE
        self.size = size
        self.unit = unit
        self.layer = Image.new("RGBA", (size[0] * self.ss, size[1] * self.ss), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.layer, "RGBA")

    def xy(self, lon, lat):
        """Pixel of a longitude and latitude on the final sheet."""
        return ((float(lon) + 180.0) / 360.0 * self.size[0],
                (90.0 - float(lat)) / 180.0 * self.size[1])

    def _points(self, segment):
        return [(x * self.ss, y * self.ss) for x, y in (self.xy(lon, lat) for lon, lat in segment)]

    def route(self, grid, path, width_pt, style, colour, alpha):
        width = max(1, int(round(width_pt * self.unit * self.ss)))
        fill = _rgba(colour, alpha)
        pattern = _dash_pattern(style)
        for segment in _civilization_route_segments(grid, path):
            points = self._points(segment)
            if pattern:
                _dashed(self.draw, points, fill, width, [part * width for part in pattern])
            else:
                self.draw.line(points, fill=fill, width=width, joint="curve")

    def railway(self, grid, path, kind):
        from .route_kinds import pil_rail
        for segment in _civilization_route_segments(grid, path):
            pil_rail(self.draw, self._points(segment), kind, 9.0 * self.unit * self.ss)

    def wall(self, run, kind):
        from .route_kinds import pil_wall
        pil_wall(self.draw, self._points(run), kind, 9.0 * self.unit * self.ss)

    def mark(self, lon, lat, shape, radius_pt, fill, ring, ring_pt=1.0):
        x, y = self.xy(lon, lat)
        x, y = x * self.ss, y * self.ss
        r = radius_pt * self.unit * self.ss
        line = max(1, int(round(ring_pt * self.unit * self.ss)))
        if shape == "capital":
            self.draw.ellipse((x - r, y - r, x + r, y + r), fill=fill + (255,), outline=ring + (255,), width=line)
            dot = r * 0.34
            self.draw.ellipse((x - dot, y - dot, x + dot, y + dot), fill=ring + (255,))
            return
        if shape in ("o", "circle"):
            self.draw.ellipse((x - r, y - r, x + r, y + r), fill=fill + (255,), outline=ring + (255,), width=line)
            return
        if shape in ("x", "X", "P"):
            arm = r * 0.9
            angle = 0.0 if shape == "P" else np.pi / 4
            for turn in (0.0, np.pi / 2):
                dx, dy = arm * np.cos(angle + turn), arm * np.sin(angle + turn)
                self.draw.line([(x - dx, y - dy), (x + dx, y + dy)], fill=ring + (255,), width=line * 3)
                self.draw.line([(x - dx, y - dy), (x + dx, y + dy)], fill=fill + (255,), width=line * 2)
            return
        corners = {
            "s": ((-1, -1), (1, -1), (1, 1), (-1, 1)),
            "^": ((0, -1.15), (1.05, 0.8), (-1.05, 0.8)),
            "v": ((0, 1.15), (1.05, -0.8), (-1.05, -0.8)),
            "D": ((0, -1.25), (1.0, 0), (0, 1.25), (-1.0, 0)),
            "d": ((0, -1.2), (0.8, 0), (0, 1.2), (-0.8, 0)),
        }.get(shape, ((0, -1.2), (0.8, 0), (0, 1.2), (-0.8, 0)))
        self.draw.polygon([(x + cx * r, y + cy * r) for cx, cy in corners],
                          fill=fill + (255,), outline=ring + (255,), width=line)

    def onto(self, image):
        reduced = self.layer.resize(self.size, Image.Resampling.LANCZOS)
        return Image.alpha_composite(image.convert("RGBA"), reduced).convert("RGB")


def _sheet_routes(ink, grid, settlement, road_styles, lane_style):
    """Roads, railways, sea lanes and walls, under the marks."""
    from .route_kinds import rail_kind, wall_kind
    from .walls import wall_segments
    if settlement is None:
        return
    classes = list(getattr(settlement, "road_class", []) or [])
    kinds = kinds_of(classes, getattr(settlement, "road_kind", None))
    lane_width, lane_dash, lane_colour, lane_alpha = lane_style
    for route in getattr(settlement, "sea_lanes", []) or []:
        ink.route(grid, route, lane_width, lane_dash, lane_colour, lane_alpha)
    roads = list(enumerate(getattr(settlement, "roads", []) or []))
    # Lesser roads first, so a trunk crosses over them.
    ranked = sorted(roads, key=lambda item: road_styles.get(
        kinds[item[0]] if item[0] < len(kinds) else "spur", road_styles["spur"])[0])
    for index, route in ranked:
        kind = kinds[index] if index < len(kinds) else "spur"
        width, style, colour, alpha = road_styles.get(kind, road_styles["spur"])
        ink.route(grid, route, width, style, colour, alpha)
    lines = list(getattr(settlement, "railway_class", []) or [])
    for index, route in enumerate(getattr(settlement, "railways", []) or []):
        ink.railway(grid, route, rail_kind(lines[index] if index < len(lines) else None))
    walls = list(getattr(settlement, "wall_class", []) or [])
    for index, points in enumerate(getattr(settlement, "wall_points", []) or []):
        kind = wall_kind(walls[index] if index < len(walls) else None)
        for run in wall_segments(points):
            ink.wall(run, kind)


def _sheet_wall_names(placer, ink, settlement, font):
    """Each named wall's name beside the middle of its longest run."""
    from .walls import wall_segments
    names = list(getattr(settlement, "wall_names", []) or []) if settlement is not None else []
    for index, points in enumerate(getattr(settlement, "wall_points", []) or [] if settlement is not None else []):
        name = names[index] if index < len(names) else None
        runs = wall_segments(points)
        if not name or not runs:
            continue
        run = max(runs, key=len)
        lon, lat = run[len(run) // 2]
        placer.point(ink.xy(lon, lat), str(name), font, fill=(43, 38, 33, 255), halo=SHEET_HALO,
                     radius=4.0 * ink.unit, halo_w=2, want=None, key=f"wall {index}")


def _sheet_fonts(unit):
    from .atlas import _font
    return {
        "capital": _font(max(9, int(round(9.0 * unit))), "display@600"),
        "centre": _font(max(8, int(round(7.6 * unit))), "body@600"),
        "town": _font(max(7, int(round(6.6 * unit))), "body"),
        "landmark": _font(max(7, int(round(6.8 * unit))), "italic"),
    }


def _sheet_places(ink, civ, names, fonts, *, towns=True):
    """Capitals, regional centres and (``towns``) the lettered towns: their
    marks first, then their names in rank order, so a capital's name is
    never the one that gives way."""
    city_names = (names or {}).get("cities") or {}
    cradles = list(getattr(civ, "cradles", []) or [])
    secondary = list(getattr(civ, "secondary", []) or [])
    minor = _civilization_town_labels(civ) if towns else []
    for _number, town in minor:
        ink.mark(town["lon"], town["lat"], "o", 1.5, *TOWN_MARK, ring_pt=0.55)
    for city in secondary:
        ink.mark(city["lon"], city["lat"], "o", 2.6, *CENTRE_MARK, ring_pt=0.8)
    for city in cradles:
        ink.mark(city["lon"], city["lat"], "capital", 4.2, *CAPITAL_MARK, ring_pt=0.9)
    labels = []
    for index, city in enumerate(cradles, 1):
        labels.append((city, str(city_names.get(f"C{index}") or f"Capital {index}"),
                       fonts["capital"], (30, 24, 18, 255), 4.6))
    for index, city in enumerate(secondary, 1):
        labels.append((city, str(city_names.get(f"s{index}") or f"Regional centre {index}"),
                       fonts["centre"], (36, 30, 24, 255), 3.0))
    for number, town in minor:
        labels.append((town, str(city_names.get(f"t{number}") or f"Town {number}"),
                       fonts["town"], (52, 44, 36, 255), 2.0))
    return labels


def _letter(placer, ink, labels):
    for row, text, font, fill, radius in labels:
        placer.point(ink.xy(row["lon"], row["lat"]), text, font, fill=fill, halo=SHEET_HALO,
                     radius=radius * ink.unit, halo_w=2, want=None, key=f"{text}@{row['lon']},{row['lat']}")


def _save_sheet(image, out_path):
    image.save(out_path, optimize=False, compress_level=6)


def render_civilization(grid, land, civ, hydro, out_path, names=None,
                         settlement=None, *, cfg=None, elev=None):
    """The Settlement sheet: suitability on the ground, the named cities and
    towns, roads and sea lanes, as a bare plate the World map can project.

    ``elev`` lights the ground; a caller without it gets the suitability
    unshaded."""
    from .labels import LabelPlacer
    land = np.asarray(land, dtype=bool)
    scale = _sheet_scale(grid)
    tint = suitability_colours(np.where(land, civ.suitability, 0.0))
    image, _coverage = _sheet_base(grid, cfg, elev if elev is not None else np.zeros(land.shape),
                                   land, hydro, tint, scale)
    unit = _sheet_unit(image.width)
    ink = _SheetInk(image.size, unit)
    _sheet_routes(ink, grid, settlement, CIVILIZATION_ROAD_STYLE, CIVILIZATION_SEA_LANE_STYLE)
    fonts = _sheet_fonts(unit)
    labels = _sheet_places(ink, civ, names, fonts)
    image = ink.onto(image)
    placer = LabelPlacer(image, margin=2.0, ppc=float(scale))
    _letter(placer, ink, labels)
    _sheet_wall_names(placer, ink, settlement, fonts["town"])
    placer.flush()
    _save_sheet(image, out_path)
    return image


def _landmark_marker(kind, *, author=False):
    """Return one stable map symbol for a landmark's semantic kind."""
    value = str(kind or "").lower()
    if any(word in value for word in ("fort", "citadel", "castle", "keep")):
        return "s"
    if any(word in value for word in ("ruin", "lost", "abandoned")):
        return "P"
    if any(word in value for word in ("shrine", "temple", "holy", "sacred")):
        return "^"
    if any(word in value for word in ("dungeon", "cave", "cavern", "crypt")):
        return "v"
    if any(word in value for word in ("maelstrom", "sunken", "sea")):
        return "X"
    return "D" if author else "d"


def _landmark_label_rows(fantasy, limit=42):
    """Prefer author canon and consequential generated sites without crowding."""
    rows = list(enumerate(getattr(fantasy, "regions", []) or [], 1))
    rows.sort(key=lambda item: (
        not bool(item[1].get("custom_lore") or item[1].get("author_named")),
        -float(item[1].get("area_km2") or 0.0), item[0]))
    selected = []
    occupied = []
    for number, row in rows:
        lat, lon = float(row.get("lat", 0.0)), float(row.get("lon", 0.0))
        if any((min(abs(lon - other_lon), 360.0 - abs(lon - other_lon))
                * max(0.25, np.cos(np.deg2rad(lat))) / 7.0) ** 2
               + ((lat - other_lat) / 4.0) ** 2 < 1.0
               for other_lat, other_lon in occupied):
            continue
        selected.append((number, row))
        occupied.append((lat, lon))
        if len(selected) >= max(0, int(limit)):
            break
    return selected


#: The Landmarks sheet's roads: a shade darker and wider than the
#: Settlement sheet's, since they cross relief rather than a pale wash.
LANDMARK_ROAD_STYLE = {
    "trunk": (1.65, "-", "#563b28", 0.9),
    "spur": (1.05, "-", "#6f5137", 0.8),
    "track": (0.75, "--", "#806a53", 0.7),
    **ROAD_MPL_STYLE,
}
LANDMARK_SEA_LANE_STYLE = (1.05, (0, (5, 3)), "#287f98", 0.8)


def render_landmarks_routes(grid, elev, land, civ, hydro, out_path, names=None,
                            settlement=None, fantasy=None, *, cfg=None):
    """The Landmarks & routes sheet, a story-planning map from the saved
    features: named centres, roads, sea lanes, held passes, places of power
    and the author's landmarks over the lit ground, as a bare plate."""
    from .labels import LabelPlacer
    land = np.asarray(land, dtype=bool)
    elev = np.asarray(elev, dtype=np.float64)
    scale = _sheet_scale(grid)
    tint = LANDMARK_GROUND_RAMP(np.clip(elev, 0.0, LANDMARK_GROUND_TOP_M))
    image, _coverage = _sheet_base(grid, cfg, elev, land, hydro, tint, scale)
    unit = _sheet_unit(image.width)
    ink = _SheetInk(image.size, unit)
    _sheet_routes(ink, grid, settlement, LANDMARK_ROAD_STYLE, LANDMARK_SEA_LANE_STYLE)
    for fort in (getattr(settlement, "forts", []) or []) if settlement is not None else []:
        row = int(np.clip(int(fort["row"]), 0, grid.h - 1))
        col = int(fort["col"]) % grid.w
        ink.mark(float(grid.lon_deg[col]), float(grid.lat_deg[row]), "x", 2.4, *PASS_MARK, ring_pt=0.6)

    fonts = _sheet_fonts(unit)
    power_names = (names or {}).get("powers") or {}
    sites = list(getattr(fantasy, "regions", []) or []) if fantasy is not None else []
    labelled = {number for number, _row in _landmark_label_rows(fantasy)} if fantasy is not None else set()
    landmark_labels = []
    for index, site in enumerate(sites, 1):
        author = bool(site.get("custom_lore") or site.get("author_named"))
        lon, lat = float(site.get("lon", 0.0)), float(site.get("lat", 0.0))
        fill, ring = AUTHOR_MARK if author else POWER_MARK
        ink.mark(lon, lat, _landmark_marker(site.get("kind"), author=author),
                 3.1 if author else 2.7, fill, ring, ring_pt=0.7)
        if index in labelled:
            landmark_labels.append((
                {"lon": lon, "lat": lat},
                str(power_names.get(f"P{index}") or site.get("name") or f"Landmark {index}"),
                fonts["landmark"], (74, 44, 86, 255) if not author else (110, 40, 32, 255), 3.0))
    # Centres only: the towns would bury the landmarks this sheet is for.
    labels = _sheet_places(ink, civ, names, fonts, towns=False)
    image = ink.onto(image)
    placer = LabelPlacer(image, margin=2.0, ppc=float(scale))
    centres = [row for row in labels if row[2] is fonts["capital"]]
    _letter(placer, ink, centres)
    _letter(placer, ink, landmark_labels)
    _letter(placer, ink, [row for row in labels if row[2] is not fonts["capital"]])
    _sheet_wall_names(placer, ink, settlement, fonts["town"])
    placer.flush()
    _save_sheet(image, out_path)
    return image


def _save_season_panel(fig, out_path, layout):
    """Keep this fixed panel's tight bounds, not its data or its rendered map.

    ``bbox_inches='tight'`` draws the whole figure to measure it, then draws
    it again to save. Field values only affect clipped artists inside these
    axes; the grid, titles, scale and rendering settings determine the bounds.
    An unchanged layout therefore needs only the final draw on later builds.
    """
    from pathlib import Path
    from matplotlib.transforms import Bbox
    from matplotlib import font_manager
    from matplotlib.text import Text
    from .manifest import atomic_write_json, read_json
    from .publication_reuse import fingerprint, renderer_identity
    # Layout engines and an overridden export DPI can measure at a different
    # geometry from this canvas. Keep matplotlib's own path in those modes.
    if fig.get_layout_engine() is not None or matplotlib.rcParams['savefig.dpi'] != 'figure':
        fig.savefig(out_path, facecolor="white", bbox_inches="tight")
        return
    font_paths = sorted({font_manager.findfont(text.get_fontproperties())
                         for text in fig.findobj(Text)})
    fonts = []
    for font_path in font_paths:
        stamp = os.stat(font_path)
        fonts.append((font_path, stamp.st_size, stamp.st_mtime_ns, stamp.st_ctime_ns))
    path = Path(out_path).parent / '.stage-cache' / 'season-panel-layouts.json'
    key = fingerprint((renderer_identity(), layout, fonts,
                       {name: str(value) for name, value in matplotlib.rcParams.items()}))
    stored = read_json(str(path), {})
    stored = stored if isinstance(stored, dict) else {}
    record = stored.get(key)
    bounds = None
    if isinstance(record, dict):
        candidate = record.get('bounds')
        if (isinstance(candidate, list) and len(candidate) == 4
                and all(type(v) in (int, float) and np.isfinite(v) for v in candidate)
                and candidate[2] > 0 and candidate[3] > 0
                and record.get('digest') == fingerprint((key, candidate))):
            bounds = candidate
    if bounds is None:
        fig.canvas.draw()
        bounds = list(fig.get_tightbbox(fig.canvas.get_renderer()).padded(
            matplotlib.rcParams['savefig.pad_inches']).bounds)
    fig.savefig(out_path, facecolor="white", bbox_inches=Bbox.from_bounds(*bounds))
    try:
        stored[key] = {'bounds': bounds, 'digest': fingerprint((key, bounds))}
        # Temperature and rain use two entries. Bound retained layouts after
        # renamed seasons, changed fonts or a new renderer as well.
        atomic_write_json(str(path), dict(list(stored.items())[-8:]))
    except OSError:
        pass  # a disposable layout must never prevent saving the map


def render_season_panel(grid, land, climate, out_path, key, title, cmap, label,
                        vmin, vmax, mask_ocean=False):
    fig, axes = plt.subplots(2, 2, figsize=(17, 9.6), dpi=105)
    for ax, (name, data) in zip(axes.ravel(), climate.seasons.items()):
        f = data[key]
        if mask_ocean:
            f = np.where(land, f, np.nan)
        im = ax.pcolormesh(grid.lon_deg, grid.lat_deg, f, cmap=cmap,
                           shading="auto", vmin=vmin, vmax=vmax)
        ax.contour(grid.lon_deg, grid.lat_deg, land.astype(float), levels=[0.5],
                   colors="k", linewidths=0.6)
        ax.set_title(f"{name}  (declination {signed_figure(data['declination_deg'], 1)}°)",
                     fontsize=10)
        ax.set_xticks([]); ax.set_yticks([])
    fig.suptitle(title, fontsize=14)
    cb = fig.colorbar(im, ax=axes, fraction=0.02, pad=0.012)
    cb.set_label(label, fontsize=9)
    _save_season_panel(fig, out_path, (
        grid.lon_deg, grid.lat_deg, title, cmap, label, vmin, vmax,
        [(name, data['declination_deg']) for name, data in climate.seasons.items()]))
    plt.close(fig)

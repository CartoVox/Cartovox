"""Regional scientific sheets, realms, rivers and projection sampling."""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np

from . import downscale as ds
from . import regional_art as art
from world.regional_refinement_settings import REFINED_VIEWS, SHEET_WIDTH


# ---------------------------------------------------------------------------
# Sheets
# ---------------------------------------------------------------------------

def _sample(result, bounds, width_px: int):
    """Fine-grid coordinates of every pixel of a sheet spanning `bounds`."""
    south, north, west, east = (float(value) for value in bounds)
    window = result["window"]
    factor = result["factor"]
    height_px = max(2, int(round(width_px * (north - south) / max(east - west, 1e-6))))
    lat = north - (np.arange(height_px) + 0.5) / height_px * (north - south)
    lon = west + (np.arange(width_px) + 0.5) / width_px * (east - west)
    fine_row = ((90.0 - lat) / window["dlat"] - window["row0"]) * factor - 0.5
    fine_col = ((lon + 180.0) / window["dlon"] - window["col0"]) * factor - 0.5
    return fine_row, fine_col


def _bilinear_at(field, rows, cols):
    height, width = field.shape
    y = np.clip(rows, 0, height - 1)
    x = np.clip(cols, 0, width - 1)
    y0 = np.floor(y).astype(int)
    x0 = np.floor(x).astype(int)
    y1 = np.minimum(y0 + 1, height - 1)
    x1 = np.minimum(x0 + 1, width - 1)
    fy = (y - y0)[:, None]
    fx = (x - x0)[None, :]
    if field.ndim == 3:
        fy = fy[..., None]
        fx = fx[..., None]
    top = field[y0][:, x0] * (1 - fx) + field[y0][:, x1] * fx
    bottom = field[y1][:, x0] * (1 - fx) + field[y1][:, x1] * fx
    return top * (1 - fy) + bottom * fy


def _nearest_at(field, rows, cols):
    height, width = field.shape
    y = np.clip(np.round(rows).astype(int), 0, height - 1)
    x = np.clip(np.round(cols).astype(int), 0, width - 1)
    return field[y][:, x]


def _hillshade(z, dy_km, dx_km):
    grad_y, grad_x = np.gradient(z)
    dzdx = grad_x / (np.asarray(dx_km)[:, None] * 1000.0) * 5.0
    dzdy = -grad_y / (dy_km * 1000.0) * 5.0
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    azimuth = np.deg2rad(360.0 - 315.0 + 90.0)
    altitude = np.deg2rad(42.0)
    return np.clip(np.sin(altitude) * np.cos(slope)
                   + np.cos(altitude) * np.sin(slope) * np.cos(azimuth - aspect), 0.0, 1.0)


def render_sheet(result: Mapping[str, Any], bounds, view: str,
                 width_px: int = SHEET_WIDTH, realm_colours=None) -> bytes:
    """A child-map sheet drawn from refined data, spanning exactly `bounds`.

    ``realm_colours`` are the author's own realm colours (realm value ->
    ``#rrggbb``, world/nations.author_colours), used by the realms sheet.
    """
    import io

    from PIL import Image

    from .biomes import BIOME_COLORS
    from .render import LAND_RAMP_STOPS, SEA_RAMP, land_ramp

    if view not in REFINED_VIEWS:
        raise ValueError(f"Refined sheets are {', '.join(REFINED_VIEWS)}")
    artistic = view in art.ART_VIEWS
    relief_view = view == "relief" or artistic
    rows, cols = _sample(result, bounds, width_px)
    z = np.asarray(result["elevation"], dtype=float)
    shade = _bilinear_at(_hillshade(z, result["dy_km"], result["dx_km"]), rows, cols)
    elevation = _bilinear_at(z, rows, cols)
    sea_level = float(result.get("sea_level", 0.0))
    # Land is recomputed from the interpolated height, as the simulation
    # defines it, so the coast is drawn smooth rather than cell by cell --
    # with the hollows below the datum the refined land holds as land.
    land = elevation > sea_level
    saved_land = result.get("land")
    if saved_land is not None:
        hollow = np.asarray(saved_land, dtype=bool) & (z <= sea_level)
        if hollow.any():
            land |= _bilinear_at(hollow.astype(float), rows, cols) > 0.5
    # A fjord or a drowned valley a cell or two wide is drawn from its own
    # cells (world/regional_coasts.py): the interpolated height between its
    # walls would close it up into a line of shore.
    # So is a barrier island, a spit or a cay the sea built offshore.
    formed = result.get("coast_kind")
    seabed = None
    if formed is not None and np.any(formed):
        from .regional_coasts import drawn_land, drawn_water
        formed = np.asarray(formed)
        wet, dry = drawn_water(formed), drawn_land(formed)
        drowned = _bilinear_at(wet.astype(float), rows, cols) > 0.35
        built = (_bilinear_at(dry.astype(float), rows, cols) > 0.5) & ~drowned
        land = (land & ~drowned) | built
        # Its depth is its floor's, not the walls' blended in; its height its own.
        elevation = np.where(drowned, np.minimum(elevation, _nearest_at(
            np.where(wet, z, sea_level), rows, cols)), elevation)
        elevation = np.where(built, np.maximum(elevation, _nearest_at(
            np.where(dry, z, sea_level + 1.0), rows, cols)), elevation)
        from .regional_coasts import seabed_masks
        seabed = seabed_masks(formed, lambda values: _bilinear_at(values, rows, cols))
    # The relief draws the lakes the parent's relief draws; the biomes all.
    lakes = result.get("lake_shown") if relief_view else result.get("lake")
    lake = land & (_bilinear_at(np.asarray(lakes if lakes is not None else np.zeros(z.shape),
                                           dtype=float), rows, cols) > 0.5)
    sea = np.array([28.0, 62.0, 104.0])
    if artistic:
        rgb = art.colours(view, elevation, sea_level, shade, land)
    elif view == "relief":
        rgb = np.where(land[..., None], land_ramp(elevation - sea_level, LAND_RAMP_STOPS),
                       SEA_RAMP(np.minimum(elevation - sea_level, 0.0)))
        rgb = rgb * np.where(land, 0.42 + 0.78 * shade, 0.80 + 0.30 * shade)[..., None]
    elif view == "realms":
        rgb = _realm_colours(result, rows, cols, land, shade, realm_colours)
    elif view == "biomes":
        classes = _nearest_at(np.asarray(result["biome_id"], dtype=np.int64), rows, cols)
        rgb = BIOME_COLORS[np.clip(classes, 0, len(BIOME_COLORS) - 1)].astype(float)
        rgb = rgb * np.where(land, 0.70 + 0.42 * shade, 0.92 + 0.12 * shade)[..., None]
    else:
        rain = result.get("precip_mm")
        field = (np.zeros(elevation.shape) if rain is None else
                 np.log1p(np.clip(_bilinear_at(np.asarray(rain, dtype=float), rows, cols), 0.0, None))
                 / math.log1p(3000.0))
        tint = ds._ramp(field, [(0.0, (206, 172, 108)), (0.45, (168, 194, 96)),
                                (0.7, (66, 152, 96)), (1.0, (30, 78, 160))])
        rgb = tint * (0.55 + 0.6 * shade)[..., None]
        rgb = np.where(land[..., None], rgb, sea * (0.75 + 0.45 * shade[..., None]))
    if seabed is not None and relief_view:
        # Reefs and lagoons, a seabed class (world/regional_deposits.py).
        from .regional_coasts import tint_seabed
        rgb = np.where(land[..., None], rgb, tint_seabed(rgb, *seabed, stipple=artistic))
    pans = result.get("salt_pan")
    if relief_view and pans is not None and np.any(pans):
        # A salt pan is drawn as the world's relief draws it: a pale flat.
        from .biomes import BIOME_INDEX
        pan = land & (_bilinear_at(np.asarray(pans, dtype=float), rows, cols) > 0.5)
        # A flat retains its shape; in an art view its light tone comes from that family.
        if artistic:
            from PIL import ImageColor
            pan_colour = np.array(ImageColor.getrgb(art.ART_VIEWS[view]["local"]["appearance"]["scene"]["background"]))
        else:
            pan_colour = BIOME_COLORS[BIOME_INDEX["salt_pan"]].astype(float)
        rgb = np.where(pan[..., None], pan_colour * (0.80 + 0.25 * shade[..., None]), rgb)
    if view == "relief" and result.get("biome_id") is not None:
        # A built island's paving in its own colour, as the world's relief
        # draws it (world/render.py _built_ground_tint).
        from .biomes import BIOME_INDEX
        classes = _nearest_at(np.asarray(result["biome_id"], dtype=np.int64), rows, cols)
        paved = land & (classes == BIOME_INDEX["built_ground"])
        if paved.any():
            paving = BIOME_COLORS[BIOME_INDEX["built_ground"]].astype(float)
            rgb = np.where(paved[..., None], paving * (0.42 + 0.78 * shade[..., None]), rgb)
    if view != "precipitation":
        rgb = np.where(lake[..., None], np.array(art.lake_ink(view) if artistic else [66.0, 118.0, 160.0])
                       * (0.82 + 0.25 * shade[..., None]), rgb)
    water = ~land | lake
    coast = ~water & (np.roll(water, 1, 0) | np.roll(water, -1, 0)
                      | np.roll(water, 1, 1) | np.roll(water, -1, 1))
    if artistic:
        # Sheet edges are not neighbours. Sampling already handles longitude.
        edge = np.pad(water, 1, mode="edge")
        coast = ~water & (edge[:-2, 1:-1] | edge[2:, 1:-1]
                          | edge[1:-1, :-2] | edge[1:-1, 2:])
        opacity = art.ART_VIEWS[view]["world"]["appearance"]["layer_styles"]["coastline"]["opacity"]
        rgb = np.where(coast[..., None], rgb * (1 - opacity) + np.array(art.ink(view, "coastline")) * opacity, rgb)
    else:
        rgb = np.where(coast[..., None], rgb * 0.62, rgb)
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    if artistic or view in ("relief", "biomes", "realms"):
        drawn = result.get("river_drawn") if relief_view or view == "realms" else None
        rivers = result["is_river"] if drawn is None else drawn
        if view == "realms":
            # Only rivers the size of the world's own: the ones a border
            # may follow, without the hillside streams over the realms.
            big = float(np.asarray(result.get("parent_river_km2", 0.0)))
            if big > 0:
                rivers = rivers & (np.asarray(result["drainage_km2"]) >= big)
        image = _draw_rivers(image, result, rows, cols, rivers,
                             ink=art.ink(view, "rivers") if artistic else (58, 112, 172),
                             weight=art.ART_VIEWS[view]["world"]["appearance"]["layer_styles"]["rivers"]["width"] if artistic else 1)
    output = io.BytesIO()
    # Not `optimize`: on a 1,800 px sheet it took two seconds a sheet, most
    # of an author's wait, to save about a tenth of the bytes.
    image.save(output, format="PNG", compress_level=6)
    return output.getvalue()


def _realm_colours(result, rows, cols, land, shade, author=None):
    """Realm territories as the world's realm sheet tints them
    (world/styles.py, realm_colour), with their borders, on the refined ground.

    Each realm's cells are sampled smoothly and the most confident realm
    takes a pixel, so a border drawn at the fine cell size is not a stair.
    """
    from .styles import realm_colour

    paper = np.array([241.0, 238.0, 226.0])
    sea = np.array([74.0, 132.0, 171.0])
    rgb = np.where(land[..., None], paper * (0.84 + 0.22 * shade[..., None]),
                   sea * (0.88 + 0.16 * shade[..., None]))
    realm = result.get("realm")
    if realm is None:
        return rgb
    realm = np.asarray(realm, dtype=np.int64)
    owner = np.full(land.shape, -1, dtype=np.int64)
    best = np.zeros(land.shape)
    from .regional_refinement_places import _box_mean
    for value in [int(v) for v in np.unique(realm) if v >= 0]:
        # Softened over a cell first, so a border cut cell by cell along a
        # river or a crest is drawn as a line rather than a stair.
        confidence = _bilinear_at(_box_mean((realm == value).astype(float), 1), rows, cols)
        take = confidence > best
        owner[take] = value
        best[take] = confidence[take]
    owner = np.where(land & (best >= 0.5), owner, -1)
    alpha = 122.0 / 255.0
    for value in [int(v) for v in np.unique(owner) if v >= 0]:
        colour = np.array(realm_colour(value, author), dtype=float)
        mask = (owner == value)[..., None]
        rgb = np.where(mask, rgb * (1.0 - alpha) + colour * alpha, rgb)
    border = np.zeros(land.shape, dtype=bool)
    east = (owner[:, 1:] != owner[:, :-1]) & land[:, 1:] & land[:, :-1]
    south = (owner[1:, :] != owner[:-1, :]) & land[1:, :] & land[:-1, :]
    border[:, 1:] |= east
    border[:, :-1] |= east
    border[1:, :] |= south
    border[:-1, :] |= south
    ink = np.array([45.0, 48.0, 52.0])
    return np.where(border[..., None], rgb * (1.0 - 225.0 / 255.0) + ink * 225.0 / 255.0, rgb)


def _river_curves(result, rivers):
    """Each river cell's stretch of channel as a short smooth curve.

    A channel running cell to cell turns in 45 degree steps. Drawing each
    stretch from the midpoint of the link above it to the midpoint of the
    link below it, bent through the cell centre (a quadratic curve), cuts
    those corners the way Chaikin smoothing does without moving the river
    off its cells. A tributary runs on to the middle of the stretch it
    joins.
    """
    rivers = np.asarray(rivers, dtype=bool)
    receiver = np.asarray(result["receiver"])
    drainage = np.asarray(result["drainage_km2"], dtype=float)
    width = rivers.shape[1]
    # How big each stretch is: its catchment against the smallest one drawn,
    # on a log scale that reaches full width at a thousand times it.
    smallest = float(drainage[rivers].min()) if rivers.any() else 1.0
    size = np.clip(np.log10(np.maximum(drainage, smallest) / max(smallest, 1e-6)) / 3.0, 0.0, 1.0)
    cells = np.flatnonzero(rivers.ravel())
    targets = receiver.ravel()[cells]
    # The main stem into each cell: the upstream river with most catchment.
    main_upstream = {}
    for cell, target in sorted(zip(cells.tolist(), targets.tolist()),
                               key=lambda pair: drainage.ravel()[pair[0]]):
        if target >= 0:
            main_upstream[target] = cell

    def centre(index):
        row, col = divmod(int(index), width)
        return np.array([row + 0.5, col + 0.5])

    curves = []
    t = np.linspace(0.0, 1.0, 6)[:, None]
    for cell, target in zip(cells.tolist(), targets.tolist()):
        here = centre(cell)
        upstream = main_upstream.get(cell)
        start = (here + centre(upstream)) / 2 if upstream is not None else here
        end = (here + centre(target)) / 2 if target >= 0 else here
        points = (1 - t) ** 2 * start + 2 * (1 - t) * t * here + t ** 2 * end
        grade = float(size.ravel()[cell])
        curves.append((points, grade))
        if target >= 0 and main_upstream.get(target) != cell:
            # A tributary: on from its own end to the middle of the stretch
            # it joins.
            below = main_upstream.get(target)
            there = centre(target)
            joined_start = (there + centre(below)) / 2 if below is not None else there
            receiver_next = int(receiver.ravel()[target])
            joined_end = (there + centre(receiver_next)) / 2 if receiver_next >= 0 else there
            middle = 0.25 * joined_start + 0.5 * there + 0.25 * joined_end
            curves.append((np.stack([end, middle]), grade))
    return curves


def _draw_rivers(image, result, rows, cols, rivers, ink=(58, 112, 172), weight=1):
    """Rivers as smooth lines along the refined channels, widening downstream."""
    from PIL import Image, ImageDraw

    if "receiver" not in result:
        # Older archives retain the river cells but no routing; display those
        # cells rather than inventing downstream connections.
        mask = Image.fromarray(np.clip(_bilinear_at(np.asarray(rivers, float), rows, cols) * 255, 0, 255).astype(np.uint8), "L")
        return Image.composite(Image.new("RGB", image.size, ink), image, mask)
    supersample = 3
    width_px, height_px = image.size
    overlay = Image.new("L", (width_px * supersample, height_px * supersample), 0)
    draw = ImageDraw.Draw(overlay)
    # Pixel position of a fine-grid coordinate, from the sampling grids.
    row_scale = (len(rows) - 1) / max(rows[-1] - rows[0], 1e-9)
    col_scale = (len(cols) - 1) / max(cols[-1] - cols[0], 1e-9)
    per_cell = col_scale
    for points, grade in _river_curves(result, rivers):
        # Fine coordinates are cell-edge based; the sampling grid is centred.
        xs = ((points[:, 1] - 0.5 - cols[0]) * col_scale + 0.5) * supersample
        ys = ((points[:, 0] - 0.5 - rows[0]) * row_scale + 0.5) * supersample
        # Width in sheet pixels: a pixel for a headwater, three for a trunk
        # river, and wider still when a fine cell is drawn large.
        width = max(1, int(round(supersample * weight * (1.0 + 2.2 * grade)
                                 * min(max(per_cell / 5.0, 0.8), 2.2))))
        draw.line(list(zip(xs.tolist(), ys.tolist())), fill=255, width=width, joint="curve")
    mask = overlay.resize((width_px, height_px), Image.LANCZOS)
    blue = Image.new("RGB", (width_px, height_px), ink)
    return Image.composite(blue, image, mask)

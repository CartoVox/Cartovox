"""Dynamic-map drawing, labels and contextual overlays."""

from __future__ import annotations

from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont
import numpy as np

from .frames import GlobalFrame, shift_x as _shift_x
from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_bbox as fallback_text_bbox
from .glyph_fallback import text_length as fallback_text_length
from .paths import resource_path
from .render import PRECIPITATION_BOUNDS_MM, PRECIPITATION_OCEAN_COLOR, hillshade
from .sphere import Grid
from .upsample import SCALED_VIEW_REGISTRY
from world.dynamic_map_controls import (
    _FARMING_POTENTIAL_THRESHOLDS,
    _aquifer_status_key,
    _physiography_key,
    _read_aquifers,
    _read_domestication,
    _read_physiography,
    _realm_color,
    _variant_spec,
)
from world.dynamic_map_types import _FieldBundle


# Every painter below draws a picture of some frame's grid at ``scale``
# pixels per cell (world/frames.py). ``frame=None`` is the saved world's own
# equirectangular grid, which wraps east-west: the only frame maps are drawn
# on until continent maps arrive. Records saved against the world's grid
# (ports, cradles, river reaches) are placed through the frame, so on
# another frame they land where they are on the ground; on the world's own
# grid the frame hands back the cell arithmetic unchanged.

def _copies(width: int, frame=None) -> tuple:
    """Horizontal offsets a mark is drawn at (both edges where it wraps)."""
    return (-width, 0, width) if frame is None else frame.copies(width)


def _map_frames(world_dir, width: int, height: int, frame=None):
    """(the map's frame, the saved world's frame) for a picture drawn on
    ``frame`` (the world's own grid, ``width`` x ``height`` cells, when None).
    Saved records are cells of the second; they are drawn on the first.
    """
    if frame is not None:
        if world_dir is None:
            return frame, frame
        from .field_source import WorldFieldSource
        return frame, WorldFieldSource(world_dir).frame
    from .species_ranges import saved_radius_km
    world = GlobalFrame(width, height, saved_radius_km(world_dir))
    return world, world


def _world_placer(world_dir, size: tuple[int, int], world_px: tuple[float, float],
                  frame=None):
    """(the map's frame, ``place``) for marks saved against the world's grid.

    ``place(x, y)`` takes a position in pixels of the world's own grid
    drawn at ``world_px`` pixels per cell (across, down) and gives the pixel
    on a picture of ``size`` drawn on ``frame``. On the world's own grid it
    is the position itself, unchanged.
    """
    width, height = size
    sx, sy = world_px
    if frame is None:
        frame, world = _map_frames(world_dir, int(round(width / sx)),
                                   int(round(height / sy)), None)
    else:
        frame, world = _map_frames(world_dir, frame.w, frame.h, frame)
    if frame.same_grid(world):
        return frame, lambda x, y: (x, y)
    to_x, to_y = width / frame.w, height / frame.h

    def place(x, y):
        fx, fy = frame.from_frame_xy(np.asarray(x, dtype=float) / sx,
                                     np.asarray(y, dtype=float) / sy, world)
        return fx * to_x, fy * to_y
    return frame, place


def _neutral_geography(grid: Grid, elevation: np.ndarray,
                       land: np.ndarray, map_style="natural",
                       shallows="glow", *, colour_elevation=None) -> tuple[np.ndarray, np.ndarray]:
    shade = hillshade(grid, elevation, vert_exag=2.8)
    terrain = elevation if colour_elevation is None else colour_elevation
    return neutral_colours(terrain, land, shade, map_style, shallows), shade


def neutral_colours(elevation: np.ndarray, land: np.ndarray, shade: np.ndarray,
                    map_style="natural", shallows="glow") -> np.ndarray:
    """The plain ground a dynamic view is painted over, lit by ``shade``:
    grey land and the look's sea, on any frame."""
    from .map_appearance import ramp, ramp_stops, sea_colour_depth, sea_relief_shading
    sea_stops = ramp_stops(map_style)[1]
    land_color = np.array([151.0, 150.0, 139.0])
    relief = sea_relief_shading(shallows)
    sea_shade = relief * shade + (1.0 - relief) * 0.75
    rgb = np.where(
        land[..., None],
        land_color * (0.68 + 0.42 * shade[..., None]),
        ramp(sea_colour_depth(elevation, shallows), sea_stops)
        * (0.88 + 0.16 * sea_shade[..., None]),
    )
    return rgb


def _paint_categories(rgb: np.ndarray, shade: np.ndarray,
                      values: np.ndarray, categories: list[dict],
                      selected: set[str], land: np.ndarray,
                      view_id: str) -> np.ndarray:
    if view_id in {"states", "counties"}:
        # A county sheet can contain hundreds of territories. Look up each
        # cell's colour once instead of repainting the whole world per county.
        indices = np.asarray(values, dtype=np.int32) + 1  # -1 is undivided
        # Room for every listed division too: a continent's part of the
        # world may hold only some of them.
        size = max([int(indices.max())] + [int(row["value"]) + 1 for row in categories]) + 1
        palette = np.zeros((size, 3), dtype=float)
        enabled = np.zeros(len(palette), dtype=bool)
        for row in categories:
            index = int(row["value"]) + 1
            if row["key"] in selected:
                palette[index] = ImageColor_getrgb(row["color"])
                enabled[index] = True
        lit = palette[indices] * (0.76 + 0.31 * shade[..., None])
        return np.where((land & enabled[indices])[..., None], lit, rgb)
    for row in categories:
        if row["key"] not in selected:
            continue
        mask = values == int(row["value"])
        if not mask.any():
            continue
        if view_id in {"soils", "bedrock", "realms", "river_regimes",
                       "stream_order", "lake_regimes", "drainage_basins",
                       "koppen", "vegetation_types", "faiths", "dryland_landforms", "endorheic_basins",
                       "dune_fields"}:
            mask &= land
        if view_id == "seafloor":
            mask &= ~land
        color = np.array(ImageColor_getrgb(row["color"]), dtype=float)
        if view_id == 'waterways':
            rgb = np.where(mask[...,None],color,rgb)
            continue
        lit = color * (0.76 + 0.31 * shade[..., None])
        rgb = np.where(mask[..., None], lit, rgb)
    return rgb


def _paint_languages(rgb: np.ndarray, shade: np.ndarray, data: "_FieldBundle",
                     categories: list[dict], selected: set[str],
                     land: np.ndarray) -> np.ndarray:
    """Each family in its colour; where a world saved how far its realms grew,
    a frontier's speech blends the families either side of it
    (world/culture_maps.py)."""
    chosen = [row for row in categories if row["key"] in selected]
    if not chosen:
        return rgb
    total = np.zeros(land.shape)
    mixed = np.zeros(land.shape + (3,))
    for row in chosen:
        name = f"language_weight_{int(row['value'])}"
        weight = np.asarray(data[name], dtype=float) if name in data.files \
            else (np.asarray(data["language_family"]) == int(row["value"])).astype(float)
        colour = np.array(ImageColor_getrgb(row["color"]), dtype=float)
        mixed += weight[..., None] * colour
        total += weight
    # A family switched off leaves its ground unpainted rather than handing
    # it to its neighbour.
    family = np.asarray(data["language_family"], dtype=np.int32)
    shown = land & np.isin(family, [int(row["value"]) for row in chosen]) & (total > 1e-3)
    colour = mixed / np.maximum(total, 1e-6)[..., None]
    lit = colour * (0.76 + 0.31 * shade[..., None])
    return np.where(shown[..., None], lit, rgb)


def ImageColor_getrgb(color: str) -> tuple[int, int, int]:
    """Parse our own controlled #rrggbb strings without another PIL import."""
    value = color.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"invalid map colour: {color}")
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))


def _paint_resources(rgb: np.ndarray, shade: np.ndarray,
                     data: np.lib.npyio.NpzFile, categories: list[dict],
                     selected: set[str], land: np.ndarray) -> np.ndarray:
    from .resources import OFFSHORE_KEYS
    # A world saved before a family existed has no field for it to paint.
    present = set(data.files) if hasattr(data, "files") else set(data)
    chosen = [row for row in categories if row["key"] in selected
              and f"resource_{row['key']}" in present]
    if not chosen:
        return rgb
    potentials = np.stack([
        np.asarray(data[f"resource_{row['key']}"], dtype=np.float32)
        for row in chosen
    ])
    known_potentials = np.where(np.isfinite(potentials), potentials, -np.inf)
    winner = np.argmax(known_potentials, axis=0)
    strength = np.max(known_potentials, axis=0)
    # Offshore oil and gas is the one family drawn on the (shelf) sea.
    at_sea = np.asarray([row["key"] in OFFSHORE_KEYS for row in chosen])[winner]
    visible = np.where(at_sea, ~land, land) & np.isfinite(strength) & (strength >= 0.22)
    color_stack = np.asarray([
        ImageColor_getrgb(row["color"]) for row in chosen
    ], dtype=float)
    color = color_stack[winner]
    saturation = np.clip((strength - 0.18) / 0.64, 0.18, 1.0)[..., None]
    neutral = rgb.copy()
    colored = neutral * (1.0 - saturation) + color * saturation
    colored *= (0.82 + 0.24 * shade[..., None])
    return np.where(visible[..., None], colored, rgb)


def _paint_precipitation(rgb: np.ndarray, data: np.lib.npyio.NpzFile,
                         categories: list[dict], selected: set[str],
                         land: np.ndarray) -> np.ndarray:
    rainfall = np.asarray(data["precip_annual"], dtype=float)
    band = np.digitize(rainfall, PRECIPITATION_BOUNDS_MM[1:], right=False)
    for row in categories:
        if row["key"] not in selected:
            continue
        mask = land & np.isfinite(rainfall) & (band == int(row["value"]))
        rgb[mask] = np.asarray(ImageColor_getrgb(row["color"]), dtype=float)
    rgb[~land] = np.asarray(ImageColor_getrgb(PRECIPITATION_OCEAN_COLOR),
                            dtype=float)
    return rgb


def _inner_boundary(mask: np.ndarray, frame=None) -> np.ndarray:
    """Cells inside a mask that touch its edge; longitude wraps where the
    frame does."""
    mask = np.asarray(mask, dtype=bool)
    boundary = mask & ~_shift_x(mask, 1, frame)
    boundary |= mask & ~_shift_x(mask, -1, frame)
    boundary[1:] |= mask[1:] & ~mask[:-1]
    boundary[:-1] |= mask[:-1] & ~mask[1:]
    boundary[0] |= mask[0]
    boundary[-1] |= mask[-1]
    return boundary


def _paint_domestication(rgb: np.ndarray, shade: np.ndarray,
                         data: _FieldBundle, categories: list[dict],
                         selected: set[str], land: np.ndarray,
                         *, spread: bool, wild_crops: bool, frame=None) -> np.ndarray:
    """Draw package strength first, then evidence about origins and reach."""
    potential = np.asarray(data["farming_potential"], dtype=float)
    band = np.digitize(
        potential, _FARMING_POTENTIAL_THRESHOLDS, right=False)
    for row in categories:
        if row["key"] not in selected:
            continue
        mask = land & np.isfinite(potential) & (band == int(row["value"]))
        color = np.asarray(ImageColor_getrgb(row["color"]), dtype=float)
        lit = color * (0.75 + 0.33 * shade[..., None])
        rgb = np.where(mask[..., None], lit, rgb)

    if spread:
        origin = np.asarray(data["farming_origin"], dtype=np.int32)
        for origin_id in sorted(
                int(value) for value in np.unique(origin) if int(value) >= 0):
            mask = land & (origin == origin_id)
            color = np.asarray(_realm_color(origin_id + 71), dtype=float)
            rgb[mask] = rgb[mask] * 0.78 + color * 0.22
            rgb[_inner_boundary(mask, frame)] *= 0.62

    if wild_crops:
        crop_count = np.asarray(data["wild_crop_count"], dtype=np.int32)
        outline = _inner_boundary(land & (crop_count >= 4), frame)
        rgb[outline] = (
            rgb[outline] * 0.25 + np.asarray((245, 209, 96)) * 0.75)
    return rgb


def _paint_groundwater(rgb: np.ndarray, shade: np.ndarray,
                       data: _FieldBundle, categories: list[dict],
                       selected: set[str], land: np.ndarray,
                       world_dir: str, *, arid_support: bool, frame=None) -> np.ndarray:
    """Draw aquifer bodies while preserving depth and thickness evidence."""
    aquifer_ids = np.asarray(data["aquifer_id"], dtype=np.int32)
    depth = np.maximum(
        np.asarray(data["depth_to_water_m"], dtype=float), 0.0)
    thickness = np.maximum(
        np.asarray(data["aquifer_thickness_m"], dtype=float), 0.0)
    bodies = _read_aquifers(world_dir).get("aquifers") or []
    colors = {
        row["key"]: np.asarray(ImageColor_getrgb(row["color"]), dtype=float)
        for row in categories if row["key"] in selected
    }
    outlined = np.zeros(land.shape, dtype=bool)
    bulk = np.clip(thickness / 600.0, 0.0, 1.0)
    accessibility = np.exp(-depth / 240.0)
    alpha = 0.30 + 0.58 * bulk
    light = 0.62 + 0.23 * shade + 0.18 * accessibility

    for index, body in enumerate(bodies):
        if not isinstance(body, dict):
            continue
        status = _aquifer_status_key(body)
        color = colors.get(status)
        if color is None:
            continue
        mask = (land & (aquifer_ids == index)
                & np.isfinite(depth) & np.isfinite(thickness))
        if not mask.any():
            continue

        # Saturated thickness controls how strongly the body reads, while a
        # shallow water table is brighter than an equally thick deep body.
        local_alpha = alpha[mask, None]
        painted = np.clip(color * light[mask, None], 0.0, 255.0)
        rgb[mask] = rgb[mask] * (1.0 - local_alpha) \
            + painted * local_alpha
        rgb[_inner_boundary(mask, frame)] *= 0.58
        if arid_support and body.get("supports_arid_settlement"):
            outlined |= _inner_boundary(mask, frame)

    if outlined.any():
        accent = np.asarray((191, 91, 205), dtype=float)
        rgb[outlined] = rgb[outlined] * 0.18 + accent * 0.82
    return rgb


def _draw_domestication_cradles(image: Image.Image, world_dir: str,
                                 scale: int, frame=None) -> None:
    centres = _read_domestication(world_dir).get("centres") or []
    if not centres:
        return
    draw = ImageDraw.Draw(image)
    width, height = image.size
    frame, world = _map_frames(world_dir, width // max(scale, 1),
                               height // max(scale, 1), frame)
    radius = max(6, 6 * scale)
    font = _region_label_font(max(9, 9 * scale))
    for index, centre in enumerate(centres):
        if not isinstance(centre, dict):
            continue
        try:
            cx, cy = frame.cell_xy(float(centre["row"]), float(centre["column"]), world)
            x = int(round(cx * scale))
            y = int(round(cy * scale))
        except (KeyError, TypeError, ValueError):
            continue
        if frame.wraps:
            x %= width
        elif not 0 <= x < width:
            continue
        y = min(height - 1, max(0, y))
        fill = _realm_color(index + 71)
        for shift in frame.copies(width):
            cx = x + shift
            if cx + radius < 0 or cx - radius >= width:
                continue
            draw.ellipse(
                (cx - radius, y - radius, cx + radius, y + radius),
                fill=fill, outline=(249, 235, 185), width=max(2, scale),
            )
            label = str(index + 1)
            box = fallback_text_bbox(draw, (0, 0), label, font)
            draw_fallback_text(
                draw,
                (cx - (box[2] - box[0]) / 2,
                 y - (box[3] - box[1]) / 2 - box[1]),
                label, font, (30, 28, 24),
            )


def _paint_natural_regions(rgb: np.ndarray, shade: np.ndarray,
                           region_ids: np.ndarray, categories: list[dict],
                           selected: set[str], land: np.ndarray,
                           world_dir: str, frame=None) -> np.ndarray:
    """Colour named regions by their landform/character family.

    The filter intentionally has a few meaningful physiographic families,
    rather than hundreds of checkboxes for individual named places. Region
    identity remains legible through boundaries, labels, search, and the cell
    inspector.
    """
    regions = _read_physiography(world_dir).get("regions") or []
    color_by_key = {
        row["key"]: np.asarray(ImageColor_getrgb(row["color"]), dtype=float)
        for row in categories if row["key"] in selected
    }

    # One lookup and one pass, rather than one pass per region.
    #
    # This loop used to walk all 830 regions of a full world, and each turn
    # built two whole 720x1440x3 float grids -- the lit colour and a fresh
    # `np.where` copy -- to paint the handful of cells belonging to one
    # region. That is about 41 GB of allocation churn for a single frame, and
    # it cost 6.6 s at 1x and 27 s at 2x. The filter panel re-pays that on
    # every toggle, because the render cache is keyed on the exact parameter
    # set: unchecking one of seventeen classes took 7.2 s in the app.
    #
    # A region's colour depends only on its index, so a palette indexed by
    # that id turns the whole thing into one gather. The lit term is hoisted
    # because it never varied between iterations in the first place.
    region_count = len(regions)
    palette = np.zeros((region_count + 1, 3), dtype=float)
    painted = np.zeros(region_count + 1, dtype=bool)
    for region_index, region in enumerate(regions):
        if not isinstance(region, dict):
            continue
        color = color_by_key.get(_physiography_key(region))
        if color is None:
            continue
        palette[region_index] = color
        painted[region_index] = True

    # The trailing slot is the "no region" bucket, so out-of-range and
    # negative ids land somewhere harmless instead of wrapping.
    ids = np.where((region_ids >= 0) & (region_ids < region_count),
                   region_ids, region_count)
    fill = land & painted[ids]
    lit = palette[ids] * (0.74 + 0.34 * shade)[..., None]
    rgb = np.where(fill[..., None], lit, rgb)

    # A region map answers a different question from a landform heatmap only
    # if the contiguous places themselves remain visible. Draw both sides of
    # every internal edge so narrow river-corridor regions are not lost.
    valid = land & (region_ids >= 0)
    boundary = np.zeros(valid.shape, dtype=bool)
    east = _shift_x(region_ids, -1, frame)
    east_valid = valid & _shift_x(valid, -1, frame)
    changed = east_valid & (region_ids != east)
    boundary |= changed | _shift_x(changed, 1, frame)
    changed = (valid[:-1] & valid[1:]
               & (region_ids[:-1] != region_ids[1:]))
    boundary[:-1] |= changed
    boundary[1:] |= changed
    rgb[boundary] *= 0.58
    return rgb


@lru_cache(maxsize=12)
def _region_label_font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype(
            str(resource_path("web", "vendor", "fonts",
                              "Newsreader-Variable.ttf")), size=size)
    except OSError:
        return ImageFont.load_default()


def _boxes_overlap_wrapped(a: tuple[float, float, float, float],
                           b: tuple[float, float, float, float],
                           width: int, padding: float = 2.0, frame=None) -> bool:
    for shift in _copies(width, frame):
        if (a[0] - padding < b[2] + shift
                and a[2] + padding > b[0] + shift
                and a[1] - padding < b[3]
                and a[3] + padding > b[1]):
            return True
    return False


def _label_target(frame, latitude: float, longitude: float,
                  width: int, height: int) -> tuple[int, int] | None:
    """The pixel a label at this latitude and longitude aims for: rows from
    the top row's centre to the bottom row's, columns over the whole width.
    None when it falls outside a frame that does not wrap."""
    fx, fy = frame.fractions(latitude, longitude)
    if not (np.isfinite(fx) and np.isfinite(fy)):
        return None
    target_y = int(round(fy * (height - 1)))
    target_x = int(round(fx * width))
    if frame.wraps:
        return target_x % width, target_y
    if not (0 <= target_x < width and 0 <= target_y < height):
        return None
    return target_x, target_y


def _region_label_anchor(region_ids: np.ndarray, region_index: int,
                         region: dict, scale: int, frame=None) -> tuple[int, int] | None:
    """Return a centroid anchored inside the region, including seam regions."""
    height, width = region_ids.shape
    centroid = region.get("centroid") or {}
    try:
        latitude = float(centroid["latitude_deg"])
        longitude = float(centroid["longitude_deg"])
    except (KeyError, TypeError, ValueError):
        return None
    if frame is None:
        # The world's grid; its positions need no planet size.
        frame = GlobalFrame(width, height, 1.0)
    target = _label_target(frame, latitude, longitude, width, height)
    if target is not None and region_ids[target[1], target[0]] == region_index:
        return target

    row_span = region.get("row_span") or (0, max(height // scale - 1, 0))
    try:
        first = max(0, int(row_span[0]) * scale)
        last = min(height, (int(row_span[1]) + 1) * scale)
    except (IndexError, TypeError, ValueError):
        first, last = 0, height
    rows, columns = np.nonzero(region_ids[first:last] == region_index)
    if not rows.size:
        return None
    rows = rows + first
    if target is None:
        return int(columns[0]), int(rows[0])
    target_x, target_y = target
    dx = frame.wrapped_dx(np.abs(columns - target_x), width)
    best = int(np.argmin((rows - target_y) ** 2 + dx ** 2))
    return int(columns[best]), int(rows[best])


def _draw_natural_region_labels(image: Image.Image,
                                region_ids: np.ndarray,
                                selected: set[str], world_dir: str,
                                scale: int, frame=None) -> None:
    report = _read_physiography(world_dir)
    regions = report.get("regions") or []
    minimum_area = float(report.get("minimum_region_km2") or 0.0)
    ranked = sorted(
        ((index, row) for index, row in enumerate(regions)
         if isinstance(row, dict)
         and float(row.get("area_km2") or 0.0) >= minimum_area
         and _physiography_key(row) in selected
         and (row.get("name") or row.get("label"))),
        key=lambda item: float(item[1].get("area_km2") or 0.0),
        reverse=True,
    )
    if not ranked:
        return

    draw = ImageDraw.Draw(image)
    width, height = image.size
    placed: list[tuple[float, float, float, float]] = []
    for rank, (region_index, region) in enumerate(ranked):
        anchor = _region_label_anchor(region_ids, region_index, region, scale, frame)
        if anchor is None:
            continue
        label = str(region.get("name") or region.get("label")).strip()
        if not label:
            continue
        font_size = max(8, int(round((10 if rank < 16 else 9) * scale)))
        font = _region_label_font(font_size)
        text_box = fallback_text_bbox(draw, (0, 0), label, font, stroke_width=1)
        text_width = text_box[2] - text_box[0]
        text_height = text_box[3] - text_box[1]
        left = anchor[0] - text_width / 2
        top = anchor[1] - text_height / 2
        box = (left, top, left + text_width, top + text_height)
        if any(_boxes_overlap_wrapped(box, other, width, frame=frame) for other in placed):
            continue
        placed.append(box)
        for shift in _copies(width, frame):
            shifted_left = left + shift
            if shifted_left >= width or shifted_left + text_width < 0:
                continue
            draw_fallback_text(
                draw, (shifted_left, top), label, font, (43, 39, 32),
                stroke_width=max(1, scale), stroke_fill=(239, 232, 210),
            )


def _aquifer_label_anchor(aquifer_ids: np.ndarray, aquifer_index: int,
                          body: dict, frame=None) -> tuple[int, int] | None:
    height, width = aquifer_ids.shape
    centroid = body.get("centroid") or {}
    try:
        latitude = float(centroid["latitude_deg"])
        longitude = float(centroid["longitude_deg"])
    except (KeyError, TypeError, ValueError):
        return None
    if frame is None:
        frame = GlobalFrame(width, height, 1.0)
    target = _label_target(frame, latitude, longitude, width, height)
    if target is not None:
        target = (target[0], min(height - 1, max(0, target[1])))
        if aquifer_ids[target[1], target[0]] == aquifer_index:
            return target

    rows, columns = np.nonzero(aquifer_ids == aquifer_index)
    if not rows.size:
        return None
    if target is None:
        return int(columns[0]), int(rows[0])
    target_x, target_y = target
    dx = frame.wrapped_dx(np.abs(columns - target_x), width)
    best = int(np.argmin((rows - target_y) ** 2 + dx ** 2))
    return int(columns[best]), int(rows[best])


def _draw_groundwater_labels(image: Image.Image, aquifer_ids: np.ndarray,
                             selected: set[str], world_dir: str,
                             scale: int, frame=None) -> None:
    bodies = _read_aquifers(world_dir).get("aquifers") or []
    ranked = sorted(
        ((index, body) for index, body in enumerate(bodies)
         if isinstance(body, dict)
         and _aquifer_status_key(body) in selected),
        key=lambda item: (
            bool(item[1].get("supports_arid_settlement")),
            item[1].get("renewable") is False,
            float(item[1].get("area_km2") or 0.0),
        ),
        reverse=True,
    )
    if not ranked:
        return

    draw = ImageDraw.Draw(image)
    width, _height = image.size
    placed: list[tuple[float, float, float, float]] = []
    font = _region_label_font(max(8, 9 * scale))
    for aquifer_index, body in ranked[:32]:
        anchor = _aquifer_label_anchor(aquifer_ids, aquifer_index, body, frame)
        if anchor is None:
            continue
        label = str(body.get("id") or f"aq_{aquifer_index:04d}") \
            .upper().replace("_", "-")
        text_box = fallback_text_bbox(draw, (0, 0), label, font, stroke_width=1)
        text_width = text_box[2] - text_box[0]
        text_height = text_box[3] - text_box[1]
        left = anchor[0] - text_width / 2
        top = anchor[1] - text_height / 2
        box = (left, top, left + text_width, top + text_height)
        if any(_boxes_overlap_wrapped(box, other, width, padding=4.0, frame=frame)
               for other in placed):
            continue
        placed.append(box)
        for shift in _copies(width, frame):
            shifted_left = left + shift
            if shifted_left >= width or shifted_left + text_width < 0:
                continue
            draw_fallback_text(
                draw, (shifted_left, top), label, font, (28, 42, 48),
                stroke_width=max(1, scale), stroke_fill=(229, 244, 242),
            )


def _draw_maritime_ports(image: Image.Image, world_dir: str,
                         origin_key: str, scale: int, frame=None) -> None:
    """Mark every sailing endpoint and name the selected catchment origin."""
    from .decision_maps import reachable_maritime_ports
    ports = reachable_maritime_ports(world_dir)
    if not ports:
        return
    draw = ImageDraw.Draw(image)
    font = _region_label_font(max(10, 11 * scale))
    width, height = image.size
    frame, world = _map_frames(world_dir, width // max(scale, 1),
                               height // max(scale, 1), frame)
    for port in ports:
        x, y = frame.cell_xy(float(port.get("row") or 0), float(port.get("col") or 0), world)
        x, y = x * scale, y * scale
        if frame.wraps:
            x %= width
        elif not 0 <= x < width:
            continue
        y = float(np.clip(y, 0, height - 1))
        selected = str(port.get("id")) == str(origin_key)
        radius = (4.5 if selected else 2.4) * scale
        fill = (248, 189, 67) if selected else (230, 244, 242)
        outline = (45, 55, 69) if selected else (39, 92, 111)
        draw.ellipse(
            (x - radius, y - radius, x + radius, y + radius),
            fill=fill, outline=outline, width=max(1, scale))
        if selected:
            label = str(port.get("name") or port.get("id") or "Port")
            draw_fallback_text(
                draw, (x + 7 * scale, y - 7 * scale), label, font, (248, 246, 235),
                stroke_width=max(1, scale), stroke_fill=(22, 30, 42))


def _paint_scalar(rgb: np.ndarray, data: _FieldBundle, view_id: str,
                  land: np.ndarray,
                  variant_key: str | None = None, map_style="natural", value_scale=None, palette="default",
                  world_dir: str | None = None) -> np.ndarray:
    """Paint a clean field plate, rerendered rather than resizing a sheet."""
    from matplotlib import colormaps
    from matplotlib.colors import ListedColormap

    view_spec = SCALED_VIEW_REGISTRY[view_id]
    variant = _variant_spec(view_id, variant_key)
    scalar = (variant.get("scalar") if variant else view_spec.get("scalar")) \
        or {}
    field_name = str(
        variant["field"] if variant else view_spec["primary_field"])
    values = np.asarray(data[field_name], dtype=float)
    if scalar.get("log"):
        values = np.log10(np.maximum(values, 1e-3))
    # Percentile bounds come from the cells painted, as the key's do.
    painted_cells = np.isfinite(values)
    if scalar.get("mask_ocean"):
        painted_cells &= land
    if scalar.get("mask_land"):
        painted_cells &= ~land
    finite = values[painted_cells]
    if not finite.size:
        return rgb
    vmin = scalar.get("vmin")
    vmax = scalar.get("vmax")
    if value_scale:
        # Auto bounds come from native data, exactly as the legend does.
        # Recomputing percentiles after interpolation changes the colour key.
        vmin, vmax = value_scale["minimum"], value_scale["maximum"]
        if scalar.get("log"):
            vmin, vmax = np.log10(max(vmin, 1e-3)), np.log10(max(vmax, 1e-3))
    if vmin is None:
        vmin = float(np.percentile(finite, 1.0))
    if vmax is None:
        vmax = float(np.percentile(finite, 99.0))
    if not float(vmax) > float(vmin):
        vmax = float(vmin) + 1.0
    normalized = np.clip(
        (values - float(vmin)) / (float(vmax) - float(vmin)), 0.0, 1.0)
    colors = scalar.get("colors")
    # A listed ramp paints its colours as steps; a smooth one blends them.
    if palette != 'default':
        # A built-in gradient, or the world's own ramp laid on this map's
        # range in its units (world/colour_ramps.py).
        from .map_palettes import colormap as palette_colormap
        unit = str((variant or view_spec).get("unit") or "")
        bounds = (vmin, vmax) if not scalar.get("log") else (10.0 ** float(vmin), 10.0 ** float(vmax))
        colormap = palette_colormap(palette, world_dir, bounds[0], bounds[1], unit)
    elif colors and scalar.get("smooth"):
        from matplotlib.colors import LinearSegmentedColormap
        colormap = LinearSegmentedColormap.from_list(
            f"{view_id}-ramp", list(colors))
    elif colors:
        colormap = ListedColormap(list(colors))
    else:
        colormap = colormaps[str(scalar.get("cmap") or "viridis")]
    from .map_appearance import grade_colors
    painted = grade_colors(np.asarray(colormap(normalized)[..., :3]) * 255.0, map_style)
    valid = np.isfinite(values)
    if scalar.get("mask_ocean"):
        valid &= land
    if scalar.get("mask_land"):
        valid &= ~land
    if scalar.get("blend_start") is not None:
        blend_start = float(scalar["blend_start"])
        blend_full = float(scalar.get("blend_full", blend_start + 1.0))
        if blend_full <= blend_start:
            raise ValueError("scalar blend_full must exceed blend_start")
        alpha = np.nan_to_num(np.clip(
            (values - blend_start) / (blend_full - blend_start), 0.0, 1.0
        ), nan=0.0)[..., None]
        blended = rgb * (1.0 - alpha) + painted * alpha
        return np.where(valid[..., None], blended, rgb)
    return np.where(valid[..., None], painted, rgb)


def _paint_lakes(rgb: np.ndarray, data: np.lib.npyio.NpzFile,
                 enabled: bool, *, palette="earth") -> np.ndarray:
    if not enabled or "lake" not in data.files:
        return rgb
    lake = np.asarray(data["lake"], dtype=bool)
    from .planet_palette import tint
    rgb[lake] = tint(np.array([65.0, 120.0, 176.0]), palette, "ocean")
    return rgb


def _paint_rivers(rgb: np.ndarray, grid: Grid,
                  data: np.lib.npyio.NpzFile, enabled: bool,
                  land: np.ndarray) -> np.ndarray:
    if not enabled or not {"is_river", "drainage_km2"}.issubset(data.files):
        return rgb
    river = np.asarray(data["is_river"], dtype=bool) & land
    drainage = np.asarray(data["drainage_km2"], dtype=float)
    values = drainage[river & np.isfinite(drainage)]
    if not values.size:
        return rgb
    threshold = max(float(np.percentile(values, 8.0)), 1.0)
    strength = np.where(
        river,
        np.clip((np.log10(np.maximum(drainage, 1.0)) - np.log10(threshold))
                / 2.0 + 0.38, 0.38, 1.0),
        0.0,
    )
    grown = strength.copy()
    for loss in (0.42, 0.62):
        grown = np.maximum(grown, grid.neighbors8(grown).max(axis=0) - loss)
    alpha = np.clip(grown, 0.0, 0.92)[..., None]
    river_color = np.array([40.0, 111.0, 174.0])
    return rgb * (1.0 - alpha) + river_color * alpha


def _saved_land(world_dir: str, shape) -> np.ndarray | None:
    """The world's saved land mask, if it has one of this shape."""
    import os
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            if "land" not in data.files:
                return None
            land = np.asarray(data["land"], dtype=bool)
    except (OSError, ValueError):
        return None
    return land if land.shape == tuple(shape) else None


def _draw_river_reaches(image: Image.Image, world_dir: str | None,
                        scale: int, frame=None, colour_of=None) -> Image.Image | None:
    """Draw the saved reach graph as lines whose weight follows discharge.

    At Original scale the historical mask painter stays; at 2x and beyond a
    dilated cell mask turns every channel into a blob and a dense first-order
    network into a fan.  The persisted reach graph carries the real
    hierarchy, so density redraws use it.

    ``colour_of`` (a reach to its colour, or None to leave it out) draws a
    map of the channels' own classes along their courses
    (:func:`channel_class_colours`).
    """
    from .species_ranges import saved_radius_km
    from .upsample import saved_river_reaches

    if not world_dir:
        return None
    # The courses bend by kilometres of ground, so at the planet's own size.
    # The reach graph is the world's: its courses are cells of the world's
    # grid, drawn through the map's frame.
    if frame is None:
        grid = Grid(image.width // max(scale, 1), image.height // max(scale, 1),
                    saved_radius_km(world_dir))
        world = frame = GlobalFrame.of(grid)
    else:
        world = _map_frames(world_dir, frame.w, frame.h, frame)[1]
        grid = world.grid
    reaches = saved_river_reaches(world_dir, grid, scale=scale)
    if not reaches:
        return None
    # The rivers this map's scale calls for (world/river_display.py), and on
    # the world's own sheet each ended at the cell coast it paints.
    from .river_display import (basin_threshold_km2, drawn_reaches, drawn_threshold_km2,
                                mask_sea, meet_the_sea)
    km_per_px = float(np.mean(frame.cell_height_km)) / max(int(scale), 1)
    reaches = drawn_reaches(reaches, drawn_threshold_km2(km_per_px),
                            basin_km2=basin_threshold_km2(km_per_px))
    if frame.same_grid(world):
        land = _saved_land(world_dir, (grid.h, grid.w))
        if land is not None:
            is_sea = mask_sea(land)
            cells = float(max(int(scale), 1))
            reaches = [dict(row, geometry_xy=meet_the_sea(
                np.asarray(row["geometry_xy"], dtype=float),
                lambda points: is_sea(np.asarray(points, dtype=float) / cells), cells,
                mouth=bool(row.get("ends_in_sea")), width=image.width))
                for row in reaches]
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")
    discharges = [max(float(row.get("mean_discharge_m3s") or 0.0), 0.0)
                  for row in reaches]
    floor = max(float(np.percentile(discharges, 8.0)) if discharges else 1.0, 1.0)
    for row, discharge in zip(reaches, discharges):
        order = int(row.get("stream_order") or 1)
        # Weight by discharge first and hierarchy second, in output pixels.
        relative = np.log10(max(discharge, 1.0)) - np.log10(floor)
        width = 0.35 * scale + 0.28 * scale * max(relative, 0.0) + 0.12 * scale * (order - 1)
        width = int(round(min(max(width, 1.0), 1.6 * scale)))
        alpha = int(min(255, 150 + 24 * order))
        colour = (40, 111, 174)
        if colour_of is not None:
            colour = colour_of(row)
            if colour is None:
                continue
            alpha = 255
        points = [(float(x), float(y)) for x, y in row["geometry_xy"]]
        if len(points) < 2:
            continue
        if not frame.same_grid(world):
            xs, ys = frame.from_frame_xy(np.array([p[0] for p in points]) / scale,
                                         np.array([p[1] for p in points]) / scale, world)
            points = [(float(x) * scale, float(y) * scale) for x, y in zip(xs, ys)
                      if np.isfinite(x) and np.isfinite(y)]
            if len(points) < 2:
                continue
        # Seam and polar transfers use the same projected course parts as
        # native raster, vector and GeoJSON output.
        from .river_course import projected_parts
        runs = projected_parts(points, image.width, image.height,
                               split_seam=frame.wraps, wrap=frame.wraps)
        for run in runs:
            if len(run) >= 2:
                draw.line(run, fill=(*colour, alpha), width=width, joint="curve")
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


#: The views whose classes are the channels' own: drawn along the courses
#: at 2x and beyond rather than as each cell's square (_render).
CHANNEL_CLASS_VIEWS = {"stream_order": "stream_order", "river_regimes": "channel_regime_id"}


def channel_class_colours(world_dir: str, view_id: str, categories: list[dict],
                          selected: set):
    """A reach's colour on a channel class map (:data:`CHANNEL_CLASS_VIEWS`),
    None where its class is not shown: its Strahler order, or the regime
    most of its cells keep."""
    import os
    colours = {int(row["value"]): ImageColor_getrgb(row["color"]) for row in categories
               if row["key"] in selected}
    field = CHANNEL_CLASS_VIEWS[view_id]
    values = None
    if field != "stream_order":
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            if field in data.files:
                values = np.asarray(data[field], dtype=np.int64).ravel()

    def colour_of(row):
        if values is None:
            value = int(row.get(field) or 0)
        else:
            path = np.asarray(row.get("path") if row.get("path") is not None else [],
                              dtype=np.int64)
            path = path[(path >= 0) & (path < values.size)]
            kept = values[path][values[path] > 0]
            value = int(np.bincount(kept).argmax()) if kept.size else 0
        return colours.get(value)
    return colour_of


def _paint_coast(rgb: np.ndarray, grid: Grid, land: np.ndarray) -> np.ndarray:
    coast = land & (grid.neighbors8(land.astype(np.int8)).min(axis=0) == 0)
    rgb[coast] *= 0.55
    return rgb


def _paint_graticule(rgb: np.ndarray, enabled: bool, frame=None) -> np.ndarray:
    """Every 30 degrees of latitude and longitude, lightly.

    On the world's grid a parallel is a row and a meridian a column. On a
    frame where they curve (a continent's), each line is the cells where the
    30-degree band changes from one neighbour to the next.
    """
    if not enabled:
        return rgb
    height, width = rgb.shape[:2]
    grid_color = np.array([238.0, 241.0, 242.0])
    if frame is None or isinstance(frame, GlobalFrame):
        rows = [int(round((90 - latitude) / 180 * (height - 1)))
                for latitude in range(-60, 61, 30)]
        cols = [int(round((longitude + 180) / 360 * (width - 1)))
                for longitude in range(-150, 181, 30)]
        rgb[rows, :, :] = rgb[rows, :, :] * 0.72 + grid_color * 0.28
        rgb[:, cols, :] = rgb[:, cols, :] * 0.72 + grid_color * 0.28
        return rgb
    raster = frame if frame.shape == (height, width) else frame.scaled(height // frame.h)
    lines = np.zeros((height, width), dtype=bool)
    for degrees in (raster.lat_deg, raster.lon_deg):
        band = np.floor(np.nan_to_num(degrees, nan=-999.0) / 30.0)
        lines[:, 1:] |= band[:, 1:] != band[:, :-1]
        lines[1:] |= band[1:] != band[:-1]
    rgb[lines] = rgb[lines] * 0.72 + grid_color * 0.28
    return rgb

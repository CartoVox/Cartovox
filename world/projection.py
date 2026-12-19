"""Map-projection exports for finished global rasters.

The simulation grid and canonical products remain equirectangular because that
representation preserves every model cell and wraps cleanly.  Exports can be
reprojected for readers and downstream tools without changing the simulation.
"""

from __future__ import annotations

import json
import math
import os
from types import SimpleNamespace
from typing import Dict, Iterable, Optional

import numpy as np
from PIL import Image, PngImagePlugin

from . import atlas_projections


WEB_MERCATOR_MAX_LAT = math.degrees(math.atan(math.sinh(math.pi)))
#: Where a world sheet shown in Mercator stops. Web Mercator's 85° cap makes a
#: square sheet whose top and bottom are mostly swollen polar ground; the
#: world sheet stops where Mercator's height is two thirds of its width, a
#: 3:2 landscape sheet reaching about 76° north and south. The Web Mercator
#: export and map tiles keep the standard 85° square.
SHEET_MERCATOR_Y = 2.0 * math.pi / 3.0
SHEET_MERCATOR_MAX_LAT = math.degrees(math.atan(math.sinh(SHEET_MERCATOR_Y)))

PROJECTION_SPECS = {
    # The simulation's own sheet, the one the studio calls Stretched. An
    # author looking at it wants to save it as it is; it was the one view
    # the picture export could not make.
    "equirectangular": {
        "name": "Stretched (equirectangular)",
        "suffix": "stretched",
        "aspect": 2.0,
        "coverage": "whole world, both poles stretched across the top and bottom edges",
        "property": "equidistant along every meridian",
        "distortion": "Latitude and longitude are evenly spaced; land is stretched "
                      "east to west more and more toward the poles.",
    },
    "mercator": {
        "name": "Web Mercator (spherical)",
        "suffix": "mercator",
        "aspect": 1.0,
        "coverage": "85.051129°S–85.051129°N; poles omitted",
        "property": "conformal",
        "distortion": "Local angles are preserved; area inflation grows sharply toward the latitude limit.",
    },
    "equal-earth": {
        "name": "Equal Earth",
        "suffix": "equal_earth",
        "aspect": 2.05458,
        "coverage": "whole world, including both poles",
        "property": "equal-area",
        "distortion": "Relative area is preserved; shapes and angles are intentionally compromised.",
    },
    "mollweide": {
        "name": "Mollweide",
        "suffix": "mollweide",
        "aspect": 2.0,
        "coverage": "whole world in an elliptical frame",
        "property": "equal-area",
        "distortion": "Relative area is preserved; shape distortion grows toward the outer meridians.",
    },
    "robinson": {
        "name": "Robinson",
        "suffix": "robinson",
        "aspect": 1.97166,
        "coverage": "whole world in a rounded frame",
        "property": "compromise",
        "distortion": "Area, distance, direction, and shape are balanced rather than strictly preserved.",
    },
    **{
        key: {"name": name, "suffix": key.replace("-", "_"),
              "aspect": atlas_projections.EXTENTS[key][0] / atlas_projections.EXTENTS[key][1],
              "coverage": coverage, "property": kind, "distortion": distortion}
        for key, (name, coverage, kind, distortion) in atlas_projections.ATLAS_PROJECTIONS.items()
    },
    # Gott, Goldberg and Vanderbei (2021): the two faces of one flat disk.
    # Each hemisphere is drawn azimuthal-equidistant from its pole, the
    # equator is the shared rim, and the southern face is mirrored so the
    # coastlines meet when the sheet is folded back to back.
    "gott": {
        "name": "Gott double-sided disk",
        "suffix": "gott",
        "aspect": 2.0,
        "coverage": "whole world as two hemispheres: north in the left disk, south in the right",
        "property": "azimuthal equidistant",
        "distortion": "Distances from each pole are true and no hemisphere is split; "
                      "shapes and areas stretch toward the equatorial rim where the disks meet.",
    },
    # Butterfly maps (world/polyhedral.py): the globe on a polyhedron, each
    # face projected from the centre and the faces unfolded round the North
    # Pole. Great circles are straight within a face; the oceans stay whole.
    "cahill": {
        "name": "Cahill butterfly",
        "suffix": "cahill",
        "aspect": 1.73205,
        "coverage": "whole world on the eight faces of an octahedron, unfolded round the North Pole",
        "property": "polyhedral gnomonic (great circles straight within a face)",
        "distortion": "Scale varies little across each face; the world is cut along "
                      "the fold lines between the lobes.",
    },
    "waterman": {
        "name": "Waterman butterfly",
        "suffix": "waterman",
        "aspect": 1.61642,
        "coverage": "whole world on a truncated octahedron, unfolded round the North Pole",
        "property": "polyhedral gnomonic (great circles straight within a face)",
        "distortion": "Scale varies less than on Cahill's octahedron; cuts fall mostly "
                      "at sea, so continents stay whole.",
    },
    # The hex-grid world map of Traveller and the other role-playing games
    # (world/icosahedral.py): twenty triangles, five on top, ten in the
    # middle band and five below, each flattened with Snyder's equal-area
    # polyhedral projection.
    "dymaxion": {
        "name": "Dymaxion (Fuller)", "suffix": "dymaxion", "aspect": 2.11695,
        "coverage": "Twenty equal-area faces with editable seams.",
        "property": "polyhedral equal-area (Snyder)",
        "distortion": "Areas are true on every face.",
    },
    "icosahedron": {
        "name": "Polyhedral (icosahedron)",
        "suffix": "icosahedron",
        "aspect": 2.11695,
        "coverage": "whole world on the twenty faces of an icosahedron, laid out as "
                    "a strip of five, ten and five triangles that folds into a globe",
        "property": "equal-area (Snyder's polyhedral projection)",
        "distortion": "Relative area is preserved on every face; angles bend by up to "
                      "17° near the corners, and the world is cut along eleven edges.",
    },
}

# Robinson tabular coefficients at five-degree latitude intervals. These are
# the projection's published normalized X/Y values and make the inverse
# deterministic without bringing a GIS runtime into the desktop app.
_ROBINSON_X = np.asarray([
    1.0000, .9986, .9954, .9900, .9822, .9730, .9600, .9427, .9216,
    .8962, .8679, .8350, .7986, .7597, .7186, .6732, .6213, .5722, .5322,
], dtype=np.float64)
_ROBINSON_Y = np.asarray([
    .0000, .0620, .1240, .1860, .2480, .3100, .3720, .4340, .4958,
    .5571, .6176, .6769, .7346, .7903, .8435, .8936, .9394, .9761, 1.0000,
], dtype=np.float64)


def projection_spec(projection: str) -> dict:
    key = str(projection or "").strip().lower().replace("_", "-")
    key = {"stretched": "equirectangular", "plate-carree": "equirectangular"}.get(key, key)
    if key.startswith("dymaxion-"):
        from .dymaxion import solid, valid
        if valid(key):
            return {**PROJECTION_SPECS["dymaxion"], "id": key, "aspect": solid(key).aspect}
    if key not in PROJECTION_SPECS:
        raise ValueError(
            "Projection must be Stretched (equirectangular), Mercator, Equal Earth, "
            "Mollweide, Robinson, Orthographic, Winkel tripel, Sinusoidal, Interrupted Goode "
            "homolosine, the Gott double-sided disk, the Cahill or "
            "Waterman butterfly, or the polyhedral icosahedron")
    return {"id": key, **PROJECTION_SPECS[key]}


def render_saved_precipitation(world_dir: str) -> str:
    """Build the current rainfall sheet from an existing world's saved fields."""
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(
            "world_data.npz is required to rebuild the rainfall map")

    from .render import render_precipitation_products
    from .grid_for import grid_for

    saved_config = {}
    config_path = os.path.join(world_dir, "world_config.json")
    if os.path.isfile(config_path):
        with open(config_path, "r", encoding="utf-8") as handle:
            saved_config = json.load(handle)
        if not isinstance(saved_config, dict):
            saved_config = {}

    with np.load(data_path, allow_pickle=False) as data:
        if not {"elevation", "land", "precip_annual"}.issubset(data.files):
            raise ValueError("saved world is missing rainfall fields")
        height, width = data["elevation"].shape
        land = np.asarray(data["land"], dtype=bool)
        rainfall = np.asarray(data["precip_annual"], dtype=float)
        if land.shape != (height, width) or rainfall.shape != (height, width):
            raise ValueError("saved rainfall fields do not match the world grid")

    grid = grid_for(saved_config, width, height, float(saved_config.get("radius_km", 6371.0)))
    return render_precipitation_products(grid, land, rainfall, world_dir)


def render_saved_projection_source(world_dir: str, source_key: str) -> str:
    """Rebuild a clean relief or biome sheet for a legacy saved world.

    Older worlds only stored the presentation raster, whose caption occupies
    the north-polar rows. Reprojecting that file would stretch the title across
    the Mercator cap. The saved numerical fields are authoritative, so this
    reconstructs the same uncaptioned map used by new generations.
    """
    if source_key not in {"relief", "biomes"}:
        raise ValueError(f"unsupported projection source: {source_key}")

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(
            "world_data.npz is required to rebuild a clean projection source")

    from .config import CONFIG, apply_dict_overrides
    from .render import render_biomes, render_relief
    from .sphere import Grid

    config_path = os.path.join(world_dir, "world_config.json")
    saved_config = {}
    if os.path.isfile(config_path):
        with open(config_path, encoding="utf-8") as handle:
            saved_config = json.load(handle)
    cfg = apply_dict_overrides(CONFIG, saved_config or {})
    summary = {}
    summary_path = os.path.join(world_dir, "world_summary.json")
    if os.path.isfile(summary_path):
        with open(summary_path, encoding="utf-8") as handle:
            summary = json.load(handle) or {}

    with np.load(data_path) as data:
        elevation = np.asarray(data["elevation"], dtype=float)
        land = np.asarray(data["land"], dtype=bool)
        hydro = SimpleNamespace(
            drainage_km2=np.asarray(data["drainage_km2"], dtype=float),
            is_river=np.asarray(data["is_river"], dtype=bool),
            lake=np.asarray(data["lake"], dtype=bool),
            salt_pan=np.asarray(data["salt_pan"], dtype=bool),
            lake_id=(np.asarray(data["lake_id"], dtype=np.int32)
                     if "lake_id" in data.files else None),
            lake_regime_id=(np.asarray(data["lake_regime_id"], dtype=np.int8)
                            if "lake_regime_id" in data.files else None),
            lake_depth_m=(np.asarray(data["lake_depth_m"], dtype=float)
                          if "lake_depth_m" in data.files else None),
            lake_outlet=(np.asarray(data["lake_outlet"], dtype=bool)
                         if "lake_outlet" in data.files else None),
            lake_nodes=list((summary.get("standing_water") or {}).get(
                "nodes") or []),
            names=summary.get("names") or {},
            land=land,
        )
        biome_id = (np.asarray(data["biome_id"], dtype=np.int64)
                    if "biome_id" in data.files else None)
        canopy = (np.asarray(data["canopy"], dtype=float)
                  if "canopy" in data.files else None)
        ground_surface = (np.asarray(data["ground_surface"], dtype=np.int64)
                          if "ground_surface" in data.files else None)
        ice_thickness = (np.asarray(data["ice_thickness_m"], dtype=float)
                         if "ice_thickness_m" in data.files else None)
        from .sea_ice import frozen_sea_of
        frozen_sea = frozen_sea_of(data, cfg)
        if source_key == "biomes" and biome_id is None:
            raise ValueError("saved world is missing biome fields")

    grid = Grid(elevation.shape[1], elevation.shape[0],
                float(saved_config.get("radius_km", cfg.radius_km)))
    source_dir = os.path.join(world_dir, "projection_sources")
    os.makedirs(source_dir, exist_ok=True)
    filename = "01_relief.png" if source_key == "relief" else "02_biomes.png"
    output_path = os.path.join(source_dir, filename)
    from .presentation import load_presentation
    presentation = load_presentation(world_dir)
    map_style = presentation["map_style"]
    shallows = presentation["shallows"]
    palette = presentation.get("planet_palette", "earth")
    # A clean base, like the dashboard's own drawing: no 30 degree grid the
    # author did not ask for, and the rivers only when the world shows them.
    from dataclasses import replace
    cfg = replace(cfg, draw_graticule=False)
    if source_key == "relief":
        render_relief(grid, cfg, elevation, land, hydro, output_path,
                      names=hydro.names, map_style=map_style,
                      biome_id=biome_id, canopy=canopy, shallows=shallows,
                      ground_surface=ground_surface,
                      draw_rivers=presentation["rivers"], ice_thickness=ice_thickness,
                      palette=palette, sea_ice=frozen_sea)
    else:
        render_biomes(
            grid, cfg, elevation, land, hydro, biome_id, canopy, output_path,
            map_style=map_style, ground_surface=ground_surface,
            draw_rivers=presentation["rivers"], ice_thickness=ice_thickness, palette=palette,
            sea_ice=frozen_sea)
    return output_path


def mercator_y(latitude_deg: np.ndarray | float) -> np.ndarray:
    """Return spherical Mercator Y in radians for latitude in degrees."""
    lat = np.asarray(latitude_deg, dtype=np.float64)
    lat = np.clip(lat, -WEB_MERCATOR_MAX_LAT, WEB_MERCATOR_MAX_LAT)
    rad = np.deg2rad(lat)
    return np.log(np.tan(np.pi / 4.0 + rad / 2.0))


def inverse_mercator_latitude(y: np.ndarray | float) -> np.ndarray:
    """Return latitude in degrees for spherical Mercator Y in radians."""
    return np.rad2deg(np.arctan(np.sinh(np.asarray(y, dtype=np.float64))))


def reproject_equirectangular_image(
    image: Image.Image,
    *,
    width: Optional[int] = None,
    max_latitude: float = WEB_MERCATOR_MAX_LAT,
) -> Image.Image:
    """Reproject a north-up 2:1 global raster to spherical Mercator.

    The longitude axis is unchanged.  Latitude is sampled at output pixel
    centres through the inverse Mercator transform.  The default latitude cap
    is the standard Web Mercator limit, producing a square whole-world image.
    Pixels poleward of the cap are intentionally omitted because Mercator sends
    the poles to infinity.
    """
    src = image
    if src.width < 2 or src.height < 2:
        raise ValueError("source image must be at least 2 by 2 pixels")
    max_latitude = float(max_latitude)
    if not 1.0 <= max_latitude <= WEB_MERCATOR_MAX_LAT:
        raise ValueError(
            f"max_latitude must be between 1 and {WEB_MERCATOR_MAX_LAT:.6f} degrees")

    out_width = int(width or src.width)
    if out_width < 2:
        raise ValueError("output width must be at least 2 pixels")
    if src.width != out_width:
        src = src.resize((out_width, src.height), Image.Resampling.LANCZOS)

    ymax = float(mercator_y(max_latitude))
    out_height = max(2, int(round(out_width * ymax / math.pi)))
    row_y = ymax - (np.arange(out_height, dtype=np.float64) + 0.5) \
        * (2.0 * ymax / out_height)
    lat = inverse_mercator_latitude(row_y)

    # Equirectangular source rows are pixel-centred from +90 to -90 degrees.
    source_y = ((90.0 - lat) / 180.0) * src.height - 0.5
    y0 = np.floor(source_y).astype(np.int64)
    blend = source_y - y0
    y0 = np.clip(y0, 0, src.height - 1)
    y1 = np.clip(y0 + 1, 0, src.height - 1)

    arr = np.asarray(src)
    work = arr.astype(np.float32)
    if work.ndim == 2:
        out = work[y0] * (1.0 - blend[:, None]) + work[y1] * blend[:, None]
    else:
        alpha = blend[:, None, None]
        out = work[y0] * (1.0 - alpha) + work[y1] * alpha
    out = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    return Image.fromarray(out, mode=src.mode)


def open_at_meridian(image: Image.Image, meridian: float) -> Image.Image:
    """An equirectangular sheet opened with ``meridian`` (degrees) at its
    middle, exactly: a whole-pixel roll, and where the meridian falls between
    two columns each pixel shared between its two neighbours by how far it
    falls, so the picture sits where the overlays' formulas put it."""
    meridian = ((float(meridian) + 180.0) % 360.0 + 360.0) % 360.0 - 180.0
    if not meridian:
        return image
    if image.mode not in ("L", "LA", "RGB", "RGBA"):
        image = image.convert("RGBA")
    pixels = np.asarray(image)
    width = pixels.shape[1]
    shift = meridian / 360.0 * width
    whole = int(math.floor(shift))
    part = shift - whole
    rolled = np.roll(pixels, -whole, axis=1)
    if part < 1e-6:
        return Image.fromarray(rolled, mode=image.mode)
    if part > 1.0 - 1e-6:
        return Image.fromarray(np.roll(pixels, -(whole + 1), axis=1), mode=image.mode)
    blended = rolled.astype(np.float32) * (1.0 - part) \
        + np.roll(rolled, -1, axis=1).astype(np.float32) * part
    return Image.fromarray(np.clip(np.rint(blended), 0, 255).astype(np.uint8), mode=image.mode)


def _sample_projection_row(source: np.ndarray, longitude: np.ndarray,
                           latitude: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Bilinearly sample one inverse-projected row with a transparent frame."""
    height, width = source.shape[:2]
    output = np.zeros((longitude.size, 4), dtype=np.uint8)
    if not np.any(valid):
        return output
    lon = longitude[valid]
    lat = latitude[valid]
    source_x = ((lon / (2.0 * np.pi) + 0.5) * width - 0.5) % width
    source_y = np.clip((0.5 - lat / np.pi) * height - 0.5, 0, height - 1)
    # A longitude of exactly +180 lands on `width` after the modulo's
    # floating slack; wrap it like any other column.
    x0 = np.floor(source_x).astype(np.int64) % width
    y0 = np.floor(source_y).astype(np.int64)
    x1 = (x0 + 1) % width
    y1 = np.minimum(y0 + 1, height - 1)
    fx = (source_x - x0)[:, None]
    fy = (source_y - y0)[:, None]
    top = source[y0, x0] * (1.0 - fx) + source[y0, x1] * fx
    bottom = source[y1, x0] * (1.0 - fx) + source[y1, x1] * fx
    sampled = top * (1.0 - fy) + bottom * fy
    output[valid] = np.clip(np.rint(sampled), 0, 255).astype(np.uint8)
    return output


def _mollweide_inverse(x: np.ndarray, y: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    sqrt_two = math.sqrt(2.0)
    if abs(y) > sqrt_two:
        empty = np.zeros_like(x)
        return empty, empty, np.zeros_like(x, dtype=bool)
    theta = math.asin(float(np.clip(y / sqrt_two, -1.0, 1.0)))
    denominator = 2.0 * sqrt_two * math.cos(theta)
    if abs(denominator) < 1e-12:
        valid = np.abs(x) < 1e-9
        longitude = np.zeros_like(x)
    else:
        longitude = np.pi * x / denominator
        valid = np.abs(longitude) <= np.pi
    latitude = np.full_like(
        x, math.asin(float(np.clip(
            (2.0 * theta + math.sin(2.0 * theta)) / np.pi, -1.0, 1.0))))
    return longitude, latitude, valid


def _equal_earth_inverse(x: np.ndarray, y: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    a1, a2, a3, a4 = 1.340264, -0.081106, 0.000893, 0.003796
    theta = float(np.clip(y / a1, -math.pi / 3.0, math.pi / 3.0))
    for _ in range(10):
        theta2 = theta * theta
        value = (a1 * theta + a2 * theta ** 3
                 + a3 * theta ** 7 + a4 * theta ** 9)
        derivative = (a1 + 3.0 * a2 * theta2
                      + 7.0 * a3 * theta ** 6 + 9.0 * a4 * theta ** 8)
        theta -= (value - y) / derivative
    sin_latitude = 2.0 * math.sin(theta) / math.sqrt(3.0)
    if abs(sin_latitude) > 1.000001:
        empty = np.zeros_like(x)
        return empty, empty, np.zeros_like(x, dtype=bool)
    latitude_value = math.asin(float(np.clip(sin_latitude, -1.0, 1.0)))
    denominator = 2.0 * math.sqrt(3.0) * math.cos(theta)
    polynomial = (a1 + 3.0 * a2 * theta ** 2
                  + 7.0 * a3 * theta ** 6 + 9.0 * a4 * theta ** 8)
    longitude = x * 3.0 * polynomial / denominator
    latitude = np.full_like(x, latitude_value)
    return longitude, latitude, np.abs(longitude) <= np.pi


def _robinson_inverse(x: np.ndarray, y: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    normalized_y = abs(y) / 1.3523
    if normalized_y > 1.0:
        empty = np.zeros_like(x)
        return empty, empty, np.zeros_like(x, dtype=bool)
    latitude_deg = float(np.interp(
        normalized_y, _ROBINSON_Y, np.arange(0.0, 95.0, 5.0)))
    coefficient = float(np.interp(
        latitude_deg, np.arange(0.0, 95.0, 5.0), _ROBINSON_X))
    longitude = x / (0.8487 * coefficient)
    latitude = np.full_like(x, math.radians(
        math.copysign(latitude_deg, y)))
    return longitude, latitude, np.abs(longitude) <= np.pi


def _gott_inverse(x: np.ndarray, y: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One sheet row of the double-sided disk: unit disks centred at x = -1 and x = +1.

    The left disk is the northern hemisphere seen from above its pole, the
    right disk the southern, mirrored so that a point on the equator sits at
    the same rim position on both faces.  Distance from a disk centre is
    colatitude; the angle round the centre is longitude, with the prime
    meridian running along the horizontal midline of the whole sheet.
    """
    north = x < 0.0
    dx = np.where(north, x + 1.0, 1.0 - x)
    r = np.hypot(dx, y)
    valid = r <= 1.0 + 1e-9
    latitude = (1.0 - np.minimum(r, 1.0)) * (np.pi / 2.0) * np.where(north, 1.0, -1.0)
    longitude = np.arctan2(y, dx)
    return longitude, latitude, valid


CURVED_MERIDIANS = frozenset(("equal-earth", "mollweide", "robinson", "sinusoidal"))


def left_meridian(projection, y_fraction):
    """Left edge of a single curved world sheet, as a fraction of its width."""
    from .presentation import forward_fraction, inverse_fraction, projection_base
    # The limb is the sheet's shape, whatever meridian sits at its middle.
    projection = projection_base(projection)
    _, latitude, _ = inverse_fraction(projection, .5, y_fraction)
    left, _ = forward_fraction(projection, -180., latitude)
    return np.clip(left, 0., .5)


def soften_limb(rgba, projection, sheet_size, origin=(0, 0)):
    """Give pixels crossed by a curved meridian their covered share of ink.

    Whole sheets and tiles measure the same projected outline in sheet pixels.
    Interior pixels, including transparent parts of the source, keep their ink.
    """
    from .presentation import projection_base
    projection = projection_base(projection)
    if projection not in CURVED_MERIDIANS:
        return

    width, height = sheet_size
    x, y = origin
    rows, columns = rgba.shape[:2]
    valid_rows = np.arange(max(0, -y), min(rows, height - y))
    if not valid_rows.size:
        return
    # Integrate the exact horizontal coverage at eight heights in the pixel.
    # The middle read provides the nearest pixel on the map when a centre
    # falls outside but part of the pixel still belongs to the world.
    offsets = np.append((np.arange(8) + .5) / 8, .5)
    fy = (y + valid_rows[:, None] + offsets) / height
    edge = left_meridian(projection, fy) * width
    first = np.floor(edge.min(axis=1)).astype(int)
    stop = np.ceil(edge.max(axis=1)).astype(int)
    inside = np.ceil(edge[:, -1] - .5).astype(int)
    for pixels, start_x in ((rgba, x), (rgba[:, ::-1], width - x - columns)):
        for j in np.flatnonzero((first < start_x + columns) & (stop > start_x)):
            cols = np.arange(max(first[j], start_x), min(stop[j], start_x + columns))
            if not cols.size:
                continue
            local = cols - start_x
            coverage = np.clip(cols[:, None] + 1. - edge[j, :-1], 0., 1.).mean(axis=1)
            sample = np.clip(np.maximum(cols, inside[j]) - start_x, 0, columns - 1)
            ink = pixels[valid_rows[j], sample].copy()
            ink[:, 3] = np.rint(ink[:, 3] * coverage).astype(np.uint8)
            pixels[valid_rows[j], local] = ink


def reproject_compromise_image(image: Image.Image, projection: str, *,
                               width: Optional[int] = None) -> Image.Image:
    """Render a full-world Equal Earth, Mollweide, Robinson, Gott double-disk,
    butterfly or icosahedron PNG (pole up, or turned: world/icosahedral.py),
    a flat sheet about its own central meridian when its id names one."""
    from .icosahedral import is_turn_id
    from .presentation import split_meridian
    turned = projection if is_turn_id(projection) else None
    projection, meridian = (projection, 0.0) if turned else split_meridian(projection)
    spec = projection_spec("icosahedron" if turned else projection)
    if spec["id"] == "mercator":
        return reproject_equirectangular_image(open_at_meridian(image, meridian), width=width,
                                               max_latitude=SHEET_MERCATOR_MAX_LAT)
    if image.width < 2 or image.height < 2:
        raise ValueError("source image must be at least 2 by 2 pixels")
    output_width = int(width or image.width)
    if output_width < 2:
        raise ValueError("output width must be at least 2 pixels")
    if spec["id"] == "equirectangular":
        # The source is already this sheet: every pixel kept, nothing warped
        # and no transparent frame to add.
        sheet = open_at_meridian(image, meridian) if meridian else image.copy()
        if output_width != image.width:
            sheet = sheet.resize((output_width, max(2, output_width // 2)),
                                 Image.LANCZOS)
        return sheet
    output_height = max(2, int(round(output_width / float(spec["aspect"]))))
    source = np.asarray(image.convert("RGBA"), dtype=np.float32)
    output = np.zeros((output_height, output_width, 4), dtype=np.uint8)
    if projection.startswith("dymaxion") or spec["id"] in ("cahill", "waterman", "icosahedron"):
        from .presentation import polyhedral_shape
        shape = polyhedral_shape(turned or spec["id"])
        output_height = max(2, int(round(output_width / shape.aspect)))
        output = np.zeros((output_height, output_width, 4), dtype=np.uint8)
        fx = (np.arange(output_width, dtype=np.float64) + 0.5) / output_width
        for row in range(output_height):
            longitude, latitude, valid = shape.inverse(fx, (row + 0.5) / output_height)
            output[row] = _sample_projection_row(
                source, np.radians(longitude), np.radians(latitude), valid)
        return Image.fromarray(output, mode="RGBA")

    if spec["id"] in atlas_projections.EXTENTS:
        x_max, y_max = atlas_projections.EXTENTS[spec["id"]]

        def inverse(x, y):
            return atlas_projections.inverse(spec["id"], x, y)
    elif spec["id"] == "mollweide":
        x_max, y_max, inverse = 2.0 * math.sqrt(2.0), math.sqrt(2.0), _mollweide_inverse
    elif spec["id"] == "equal-earth":
        a1, a2, a3, a4 = 1.340264, -0.081106, 0.000893, 0.003796
        theta = math.asin(math.sqrt(3.0) / 2.0)
        y_max = a1 * theta + a2 * theta ** 3 + a3 * theta ** 7 + a4 * theta ** 9
        x_max = 2.0 * math.sqrt(3.0) * math.pi / (3.0 * a1)
        inverse = _equal_earth_inverse
    elif spec["id"] == "gott":
        x_max, y_max, inverse = 2.0, 1.0, _gott_inverse
    else:
        x_max, y_max, inverse = 0.8487 * math.pi, 1.3523, _robinson_inverse

    x = ((np.arange(output_width, dtype=np.float64) + 0.5)
         / output_width * 2.0 - 1.0) * x_max
    for row in range(output_height):
        y = (1.0 - (row + 0.5) / output_height * 2.0) * y_max
        longitude, latitude, valid = inverse(x, y)
        output[row] = _sample_projection_row(
            source, longitude + math.radians(meridian), latitude, valid)
    soften_limb(output, spec["id"], (output_width, output_height))
    return Image.fromarray(output, mode="RGBA")


def export_mercator_image(
    source_path: str,
    output_path: str,
    *,
    width: Optional[int] = None,
    max_latitude: float = WEB_MERCATOR_MAX_LAT,
    meridian: float = 0.0,
) -> Dict[str, object]:
    """Reproject one raster and return serialisable export metadata."""
    with Image.open(source_path) as source:
        projected = reproject_equirectangular_image(
            open_at_meridian(source, meridian), width=width, max_latitude=max_latitude)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        spec = projection_spec("mercator")
        png_info = PngImagePlugin.PngInfo()
        png_info.add_text("Projection", spec["name"])
        png_info.add_text("Projection property", spec["property"])
        png_info.add_text("Projection coverage", spec["coverage"])
        png_info.add_text("Projection distortion", spec["distortion"])
        if meridian:
            png_info.add_text("Central meridian", f"{float(meridian):g}")
        projected.save(output_path, pnginfo=png_info)
        return {
            "projection": spec["name"],
            "projection_id": spec["id"],
            "property": spec["property"],
            "coverage": spec["coverage"],
            "distortion": spec["distortion"],
            "source": os.path.basename(source_path),
            "file": output_path,
            "width": projected.width,
            "height": projected.height,
            "latitude_limit_deg": round(float(max_latitude), 6),
            "central_meridian": float(meridian),
        }


def export_projection_image(source_path: str, output_path: str, *,
                            projection: str, width: Optional[int] = None) -> Dict[str, object]:
    """Export one named projection and embed its identity in the PNG; a flat
    sheet's id may name the central meridian it is opened about."""
    from .presentation import meridian_id, split_meridian
    projection, meridian = split_meridian(projection) if "-meridian-" in str(projection) \
        else (projection, 0.0)
    spec = projection_spec(projection)
    if spec["id"] == "mercator":
        return export_mercator_image(source_path, output_path, width=width, meridian=meridian)
    with Image.open(source_path) as source:
        projected = reproject_compromise_image(
            source, meridian_id(spec["id"], meridian) if meridian else spec["id"], width=width)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    png_info = PngImagePlugin.PngInfo()
    png_info.add_text("Projection", spec["name"])
    png_info.add_text("Projection property", spec["property"])
    png_info.add_text("Projection coverage", spec["coverage"])
    png_info.add_text("Projection distortion", spec["distortion"])
    if meridian:
        png_info.add_text("Central meridian", f"{float(meridian):g}")
    projected.save(output_path, pnginfo=png_info)
    return {
        "projection": spec["name"],
        "projection_id": spec["id"],
        "property": spec["property"],
        "coverage": spec["coverage"],
        "distortion": spec["distortion"],
        "source": os.path.basename(source_path),
        "file": output_path,
        "width": projected.width,
        "height": projected.height,
        "central_meridian": float(meridian),
    }


def export_mercator_bundle(
    out_dir: str,
    *,
    filenames: Optional[Iterable[str]] = None,
) -> Dict[str, object]:
    """Write Mercator versions of the global author-facing raster products."""
    products = list(filenames or ("01_relief.png", "02_biomes.png"))

    target_dir = os.path.join(out_dir, "projections", "mercator")
    os.makedirs(target_dir, exist_ok=True)
    # This directory is a derived bundle. Remove only prior files produced by
    # this exporter so changing the product set cannot leave stale maps behind.
    for name in os.listdir(target_dir):
        if name.endswith("_mercator.png"):
            os.remove(os.path.join(target_dir, name))
    exported = []
    for relative in products:
        from .data_sheets import ensure
        ensure(out_dir, relative)
        clean_source = os.path.join(out_dir, "projection_sources", relative)
        source = clean_source if os.path.isfile(clean_source) else os.path.join(out_dir, relative)
        if not os.path.isfile(source):
            continue
        stem = os.path.splitext(os.path.basename(relative))[0]
        target = os.path.join(target_dir, f"{stem}_mercator.png")
        metadata = export_mercator_image(source, target)
        metadata["file"] = os.path.relpath(target, out_dir)
        exported.append(metadata)
    return {
        "projection": "Web Mercator (spherical)",
        "latitude_limit_deg": round(WEB_MERCATOR_MAX_LAT, 6),
        "products": exported,
    }

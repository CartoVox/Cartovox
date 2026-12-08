"""Aligned PNG layers from a saved world, packaged without resampling it."""
from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
import zipfile

import numpy as np
from PIL import Image, ImageDraw

from .freshness import input_stamp
from .heightmap import heightmap_levels, heightmap_png, heightmap_pnginfo
from .manifest import MANIFEST_NAME, load_manifest, read_json
from .ui_text import Text


LAYERS = {
    "heightmap": "heightmap_16bit.png",
    "land": "land_mask.png",
    "sea": "sea_mask.png",
    "water": "water_mask.png",
    "biome": "biome_mask.png",
    "rainfall": "rainfall.png",
    "temperature": "temperature.png",
    "night-lights": "night_lights.png",
    "rivers": "river_overlay.png",
    "contours": "contour_overlay.png",
    "hillshade": "hillshade_overlay.png",
}
HEIGHT_SCALE = "heightmap_16bit.json"
SOURCES = ("world_data.npz", "world_config.json", MANIFEST_NAME)
CLIMATE = {"rainfall": ("precip_annual", "mm/year"), "temperature": ("temp_annual", "degrees Celsius")}


class WorldChanged(ValueError):
    """The export could not read a single saved revision."""


def _snapshot(root, with_lights):
    if any((root / name).is_symlink() for name in SOURCES):
        raise ValueError(Text("Exports must stay inside their world."))
    stamp = input_stamp(root, SOURCES)
    if with_lights:
        from .satellite_overlays import revision
        return (*stamp, revision(str(root)))
    return stamp


def _require_saved(root):
    from .jobs import REGISTRY
    manifest = load_manifest(str(root)) or {}
    status = REGISTRY.status_snapshot(manifest.get("id") or root.name, "", 0)
    if (manifest.get("project_status", "completed") != "completed"
            or status.get("status") in ("running", "queued")):
        raise WorldChanged(Text("Finish saving this world before exporting its layers."))


def _raster(data, name, shape):
    if name not in data:
        return None
    values = data[name]
    if values.shape != shape or values.dtype.kind not in "bifu" or not np.isfinite(values).all():
        raise ValueError(Text("The saved layers do not match the terrain grid."))
    return values


def _frame(grid, shape):
    height, width = shape
    planar = getattr(grid, "plane", False)
    projection = "equirectangular"
    if planar:
        projection = {"ring": "ring_sheet", "torus": "torus_sheet"}.get(grid.edge, "flat_sheet")
    x = 1000.0 * (grid.cell_km if planar else 2.0 * math.pi * grid.radius_km / width)
    frame = {
        "width": width, "height": height, "projection": projection,
        "row_order": "north to south", "column_order": "west to east",
        "wrap_x": grid.wraps if planar else True, "wrap_y": grid.wraps_y if planar else False,
        "metres_per_pixel": x, "metres_per_pixel_x": x,
        "metres_per_pixel_y": 1000.0 * grid.dlat_km,
    }
    if not planar:
        frame.update(radius_km=grid.radius_km, extent_degrees=[-180, -90, 180, 90],
                     x_scale_reference="equator",
                     metres_per_pixel_x_by_row=(x * np.cos(grid.lat)).tolist())
    elif grid.row_scale is not None:
        frame.update(x_scale_reference="major radius",
                     metres_per_pixel_x_by_row=(x * grid.row_scale).tolist())
    return frame


def _mask(values):
    return Image.fromarray(values.astype(np.uint8) * 255)


def _biome_mask(biome, inside, config):
    from .custom_biomes import table_for
    rows = table_for(config.get("custom_biomes") or ()).biomes
    valid = inside & (biome >= 0) & (biome < len(rows))
    image = Image.fromarray(np.where(valid, biome, 255).astype(np.uint8))
    image.putpalette([component for _, _, colour in rows for component in colour]
                     + [0, 0, 0] * (256 - len(rows)))
    image.info["transparency"] = 255
    return image, {"no_data_index": 255, "classes": {
        index: {"key": key, "name": name, "rgb": colour}
        for index, (key, name, colour) in enumerate(rows)}}


def _contours(elevation, land, frame):
    import contourpy
    from .cartography import CONTOUR_INK

    image = Image.new("RGBA", (frame["width"], frame["height"]))
    interval = 250
    if land.any():
        low, high = float(elevation[land].min()), float(elevation[land].max())
        interval *= max(1, math.ceil((high - low) / (64 * interval)))
        pad_x, pad_y = int(frame["wrap_x"]), int(frame["wrap_y"])
        pad = ((pad_y, pad_y), (pad_x, pad_x))
        values = np.ma.array(np.pad(elevation, pad, mode="wrap"),
                             mask=np.pad(~land, pad, mode="wrap"))
        lines = contourpy.contour_generator(z=values)
        pen = ImageDraw.Draw(image)
        for level in range((math.floor(low / interval) + 1) * interval, math.ceil(high), interval):
            for line in lines.lines(level):
                pen.line([tuple(point) for point in line - (pad_x, pad_y)], fill=CONTOUR_INK)
    return image, interval


def _hillshade(elevation, land, grid):
    from .relief_light import flat_light, hillshade
    east, north = grid.gradient(elevation / 1000.0)
    light = hillshade(east, -north) - flat_light()
    grey = np.where(light > 0, 255, 0).astype(np.uint8)
    alpha = np.rint(np.where(land, np.abs(light), 0) * 255).astype(np.uint8)
    return Image.merge("LA", (Image.fromarray(grey), Image.fromarray(alpha))).convert("RGBA")


def _json(archive, name, value):
    archive.writestr(name, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                     compress_type=zipfile.ZIP_DEFLATED)


def _write_layers(archive, root, data, config, layers):
    from .grid_for import is_flat
    from .planar_grid import saved_planar_grid, sheet_of
    from .sphere import Grid

    elevation = data["elevation"]
    if elevation.ndim != 2 or min(elevation.shape) < 2 or not np.isfinite(elevation).all():
        raise ValueError(Text("The saved layers do not match the terrain grid."))
    shape = height, width = elevation.shape
    inside = _raster(data, "flat_inside", shape)
    if is_flat(config):
        grid = saved_planar_grid(config, width, height, inside)
        inside = grid.inside
    else:
        grid = Grid(width, height, float(config.get("radius_km", 6100.0)), drawing=True)
        inside = np.ones(shape, dtype=bool)
    frame = _frame(grid, shape)
    saved_land = _raster(data, "land", shape)
    land = (elevation > 0 if saved_land is None else saved_land.astype(bool)) & inside
    sea = ~land & inside
    rivers = _raster(data, "is_river", shape) if {"rivers", "water"} & layers else None
    lakes = _raster(data, "lake", shape) if "water" in layers else None
    surface = elevation
    if {"heightmap", "contours", "hillshade"} & layers:
        thickness = _raster(data, "ice_thickness_m", shape)
        if thickness is not None and np.any(thickness > 0):
            from .ice_sheets import ice_surface
            surface = ice_surface(elevation, land, thickness)
    files, missing = {}, []
    for layer, filename in LAYERS.items():
        if layer not in layers:
            continue
        pnginfo = None
        details = {}
        if layer == "heightmap":
            levels, scale = heightmap_levels(surface)
            scale.update(frame, ground="surface", sea_level_m=0)
            image = heightmap_png(levels, scale)
            pnginfo = heightmap_pnginfo(scale)
            _json(archive, HEIGHT_SCALE, scale)
            details = {"scale_file": HEIGHT_SCALE}
        elif layer in ("land", "sea"):
            image = _mask(land if layer == "land" else sea)
        elif layer == "water":
            water = sea.copy()
            for values in (rivers, lakes):
                if values is not None:
                    water |= values.astype(bool) & inside
            image = _mask(water)
            details = {"includes": ["sea", *(["lakes"] if lakes is not None else []),
                                    *(["rivers"] if rivers is not None else [])]}
        elif layer == "biome":
            biome = _raster(data, "biome_id", shape)
            if biome is None:
                missing.append(layer)
                continue
            image, details = _biome_mask(biome, inside, config)
        elif layer in CLIMATE:
            field, unit = CLIMATE[layer]
            values = _raster(data, field, shape)
            if values is None:
                missing.append(layer)
                continue
            levels, scale = heightmap_levels(values)
            image = heightmap_png(levels, scale)
            details = {"unit": unit, "offset": scale["low_m"], "units_per_step": scale["metres_per_step"],
                       "read_back": "value = offset + grey * units_per_step"}
        elif layer == "night-lights":
            from .satellite_overlays import saved_light_field
            lights = saved_light_field(str(root), width, height, sheet=sheet_of(grid), minimum_radius=0.5)
            image = Image.fromarray(np.rint(lights * inside * 255).astype(np.uint8))
            details = {"source": "relative town and road light intensity"}
        elif layer == "rivers":
            if rivers is None:
                missing.append(layer)
                continue
            image = Image.new("RGBA", (width, height), (46, 96, 152))
            image.putalpha(_mask(rivers.astype(bool) & inside))
        elif layer == "contours":
            image, interval = _contours(surface, land, frame)
            details = {"interval_m": interval}
        else:
            image = _hillshade(surface, land, grid)
        with archive.open(filename, "w", force_zip64=True) as stream:
            image.save(stream, "PNG", pnginfo=pnginfo)
        files[filename] = details
    _json(archive, "layers.json", {"schema_version": 1, **frame, "files": files, "missing_layers": missing})


def export(world_dir: str, selected) -> str:
    """Return a temporary ZIP of the selected layers, plus their metadata."""
    layers = frozenset(selected)
    if not layers:
        raise ValueError(Text("Choose at least one layer to export."))
    if not layers <= LAYERS.keys():
        raise ValueError(Text("Choose layers from the export list."))
    root = Path(world_dir)
    before = _snapshot(root, "night-lights" in layers)
    _require_saved(root)
    source = root / "world_data.npz"
    if not source.is_file():
        raise FileNotFoundError(Text("This world has no saved terrain to export"))
    config = read_json(str(root / "world_config.json"), {})
    from .datum_migration_validation import current_datum_recorded
    try:
        current_datum_recorded(config)
    except ValueError as exc:
        raise ValueError(Text("Update this world to the current elevation datum before exporting its layers.")) from exc
    with tempfile.NamedTemporaryFile(prefix="cartovox-layers-", suffix=".zip", delete=False) as handle:
        target = Path(handle.name)
    try:
        with np.load(source, allow_pickle=False) as data, zipfile.ZipFile(target, "w") as archive:
            _write_layers(archive, root, data, config, layers)
        if before != _snapshot(root, "night-lights" in layers):
            raise WorldChanged(Text("The saved world changed during export. Try again."))
        _require_saved(root)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return str(target)

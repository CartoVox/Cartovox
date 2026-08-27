"""Interactive scientific map layers rendered from a saved numeric world.

The generated PNGs remain durable publication products.  This module provides
the dashboard with a second, deliberately small rendering boundary: users can
isolate categorical classes and turn contextual overlays on and off without
re-running the simulation or altering ``world_data.npz``.
"""

from __future__ import annotations

import colorsys
from functools import lru_cache
from io import BytesIO
import json
import os
import zipfile
from typing import Iterable

import numpy as np
from PIL import Image

from .biomes import BIOMES
from .render import (
    PRECIPITATION_BOUNDS_MM,
    PRECIPITATION_COLORS,
    PRECIPITATION_OCEAN_COLOR,
    PRECIPITATION_OVER_COLOR,
    SEA_RAMP,
    hillshade,
)
from .resources import RESOURCES, RESOURCE_INDEX
from .sphere import Grid
from .surface import BEDROCKS, SOILS
from .upsample import (
    SCALED_VIEW_REGISTRY,
    field_resampling_kind,
    scaled_view_required_fields,
    upsample_categorical,
    upsample_continuous,
    upsample_mask,
    validate_scale,
)


DYNAMIC_MAP_SCHEMA_VERSION = 2
DYNAMIC_VIEW_IDS = frozenset(
    view_id for view_id, spec in SCALED_VIEW_REGISTRY.items()
    if spec.get("dynamic_filter")
)
_VIEW_ARRAY = {
    view_id: str(spec["primary_field"])
    for view_id, spec in SCALED_VIEW_REGISTRY.items()
    if spec.get("dynamic_filter") and spec.get("primary_field")
}
_REQUIRED_FIELDS = {
    view_id: set(scaled_view_required_fields(view_id))
    for view_id in DYNAMIC_VIEW_IDS
}


def _hex(rgb: Iterable[int]) -> str:
    return "#" + "".join(f"{int(value):02x}" for value in rgb)


def _category(key: str, label: str, color, value: int) -> dict:
    return {
        "key": key,
        "label": label,
        "color": _hex(color) if not isinstance(color, str) else color,
        "value": int(value),
        "default": True,
    }


def _realm_color(realm_id: int) -> tuple[int, int, int]:
    """A stable, well-spaced colour for an arbitrary realm number."""
    hue = (0.08 + realm_id * 0.61803398875) % 1.0
    red, green, blue = colorsys.hsv_to_rgb(hue, 0.54, 0.82)
    return tuple(int(round(channel * 255)) for channel in (red, green, blue))


def _read_realm_names(world_dir: str) -> dict:
    try:
        with open(os.path.join(world_dir, "world_summary.json"),
                  encoding="utf-8") as handle:
            summary = json.load(handle)
        names = (summary.get("names") or {}).get("realms") or {}
        return names if isinstance(names, dict) else {}
    except (OSError, TypeError, ValueError):
        return {}


def _precipitation_categories() -> list[dict]:
    rows = []
    colors = list(PRECIPITATION_COLORS) + [PRECIPITATION_OVER_COLOR]
    for index, color in enumerate(colors):
        lower = int(PRECIPITATION_BOUNDS_MM[index])
        if index + 1 < len(PRECIPITATION_BOUNDS_MM):
            upper = int(PRECIPITATION_BOUNDS_MM[index + 1]) - 1
            label = f"{lower:,}-{upper:,} mm"
        else:
            label = f"{lower:,}+ mm"
        rows.append(_category(f"band_{index}", label, color, index))
    return rows


def _view_categories(world_dir: str, view_id: str,
                     data: np.lib.npyio.NpzFile) -> list[dict]:
    if SCALED_VIEW_REGISTRY[view_id].get("dynamic_mode") == "scalar":
        return []
    if view_id == "soils":
        return [_category(row[0], row[1], row[2], index)
                for index, row in enumerate(SOILS) if row[0] != "water"]
    if view_id == "bedrock":
        return [_category(row[0], row[1], row[2], index)
                for index, row in enumerate(BEDROCKS) if row[0] != "water"]
    if view_id == "resources":
        return [_category(row[0], row[1], row[2], index)
                for index, row in enumerate(RESOURCES) if row[0] != "none"]
    if view_id == "precipitation":
        return _precipitation_categories()
    if view_id == "biomes":
        return [_category(row[0], row[1], row[2], index)
                for index, row in enumerate(BIOMES)]
    if view_id == "realms":
        realm = np.asarray(data["realm"], dtype=np.int32)
        land = np.asarray(data["land"], dtype=bool)
        names = _read_realm_names(world_dir)
        rows = [_category("wilderness", "Unclaimed wilderness",
                          (112, 120, 105), -1)]
        for realm_id in sorted(int(value) for value in np.unique(realm[land])
                               if int(value) >= 0):
            rows.append(_category(
                f"realm_{realm_id}",
                str(names.get(f"C{realm_id + 1}") or f"Realm {realm_id + 1}"),
                _realm_color(realm_id), realm_id))
        return rows
    if view_id == "river_regimes":
        return [
            _category("perennial", "Perennial channels", (31, 99, 171), 1),
            _category("seasonal", "Seasonal channels", (34, 163, 180), 2),
            _category("ephemeral", "Ephemeral channels", (218, 153, 54), 3),
        ]
    if view_id == "stream_order":
        order = np.asarray(data["stream_order"], dtype=np.int32)
        palette = ((174, 214, 241), (115, 181, 226), (58, 140, 201),
                   (26, 96, 161), (13, 62, 120), (7, 39, 82))
        values = sorted(int(value) for value in np.unique(order) if int(value) > 0)
        return [_category(
            f"order_{value}", f"Strahler order {value}",
            palette[min(value - 1, len(palette) - 1)], value)
            for value in values]
    if view_id == "lake_regimes":
        return [
            _category("open", "Open lake with outlet", (49, 118, 183), 1),
            _category("closed_fresh", "Closed fresh lake", (75, 157, 201), 2),
            _category("closed_saline", "Closed saline lake", (144, 118, 170), 3),
            _category("seasonal_lake", "Seasonal lake", (86, 176, 173), 4),
            _category("seasonal_salt_pan", "Seasonal salt pan", (202, 171, 115), 5),
        ]
    if view_id == "drainage_basins":
        basin = np.asarray(data["drainage_basin_id"], dtype=np.int32)
        land = np.asarray(data["land"], dtype=bool)
        values, counts = np.unique(basin[land & (basin > 0)], return_counts=True)
        ranked = values[np.argsort(-counts, kind="stable")][:32]
        return [_category(
            f"basin_{int(value)}", f"Watershed {int(value)}",
            _realm_color(int(value) + 37), int(value)) for value in ranked]
    raise ValueError(f"unsupported dynamic map view: {view_id}")


def dynamic_map_spec(world_dir: str, view_id: str) -> dict | None:
    """Return the dashboard control contract when a view can be rebuilt."""
    if view_id not in DYNAMIC_VIEW_IDS:
        return None
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        return None
    try:
        with np.load(data_path, allow_pickle=False) as data:
            if not _REQUIRED_FIELDS[view_id].issubset(data.files):
                return None
            categories = _view_categories(world_dir, view_id, data)
            fields = set(data.files)
    # A catalogue request can arrive while a newly generated numeric archive
    # is still being atomically promoted, or it can encounter a damaged legacy
    # archive.  Dynamic controls are optional metadata; neither condition may
    # take the durable PNG catalogue down with it.
    except (EOFError, OSError, KeyError, TypeError, ValueError,
            zipfile.BadZipFile):
        return None

    mode = str(
        SCALED_VIEW_REGISTRY[view_id].get("dynamic_mode") or "categories")
    overlays = []
    if mode == "scalar":
        return {
            "schema_version": DYNAMIC_MAP_SCHEMA_VERSION,
            "mode": mode,
            "categories": [],
            "overlays": [],
        }
    if {"is_river", "drainage_km2"}.issubset(fields):
        overlays.append({
            "key": "rivers", "label": "Rivers",
            "default": view_id not in {"river_regimes", "stream_order"},
        })
    if "lake" in fields:
        overlays.append({
            "key": "lakes", "label": "Lakes",
            "default": view_id != "lake_regimes",
        })
    overlays.append({"key": "graticule", "label": "30 degree grid", "default": False})
    return {
        "schema_version": DYNAMIC_MAP_SCHEMA_VERSION,
        "mode": mode,
        "categories": categories,
        "overlays": overlays,
    }


def _neutral_geography(grid: Grid, elevation: np.ndarray,
                       land: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    shade = hillshade(grid, elevation, vert_exag=2.8)
    land_color = np.array([151.0, 150.0, 139.0])
    rgb = np.where(
        land[..., None],
        land_color * (0.68 + 0.42 * shade[..., None]),
        SEA_RAMP(np.minimum(elevation, 0.0)) * (0.88 + 0.16 * shade[..., None]),
    )
    return rgb, shade


def _paint_categories(rgb: np.ndarray, shade: np.ndarray,
                      values: np.ndarray, categories: list[dict],
                      selected: set[str], land: np.ndarray,
                      view_id: str) -> np.ndarray:
    for row in categories:
        if row["key"] not in selected:
            continue
        mask = values == int(row["value"])
        if view_id in {"soils", "bedrock", "realms", "river_regimes",
                       "stream_order", "lake_regimes", "drainage_basins"}:
            mask &= land
        color = np.array(ImageColor_getrgb(row["color"]), dtype=float)
        lit = color * (0.76 + 0.31 * shade[..., None])
        rgb = np.where(mask[..., None], lit, rgb)
    return rgb


def ImageColor_getrgb(color: str) -> tuple[int, int, int]:
    """Parse our own controlled #rrggbb strings without another PIL import."""
    value = color.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"invalid map colour: {color}")
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))


def _paint_resources(rgb: np.ndarray, shade: np.ndarray,
                     data: np.lib.npyio.NpzFile, categories: list[dict],
                     selected: set[str], land: np.ndarray) -> np.ndarray:
    chosen = [row for row in categories if row["key"] in selected]
    if not chosen:
        return rgb
    potentials = np.stack([
        np.asarray(data[f"resource_{row['key']}"], dtype=np.float32)
        for row in chosen
    ])
    winner = np.argmax(potentials, axis=0)
    strength = np.max(potentials, axis=0)
    visible = land & (strength >= 0.22)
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
        mask = land & (band == int(row["value"]))
        rgb[mask] = np.asarray(ImageColor_getrgb(row["color"]), dtype=float)
    rgb[~land] = np.asarray(ImageColor_getrgb(PRECIPITATION_OCEAN_COLOR),
                            dtype=float)
    return rgb


def _paint_scalar(rgb: np.ndarray, data: _FieldBundle, view_id: str,
                  land: np.ndarray) -> np.ndarray:
    """Paint a clean field plate, rerendered rather than resizing a sheet."""
    from matplotlib import colormaps

    view_spec = SCALED_VIEW_REGISTRY[view_id]
    scalar = view_spec.get("scalar") or {}
    values = np.asarray(data[str(view_spec["primary_field"])], dtype=float)
    if scalar.get("log"):
        values = np.log10(np.maximum(values, 1e-3))
    finite = values[np.isfinite(values)]
    if not finite.size:
        return rgb
    vmin = scalar.get("vmin")
    vmax = scalar.get("vmax")
    if vmin is None:
        vmin = float(np.percentile(finite, 1.0))
    if vmax is None:
        vmax = float(np.percentile(finite, 99.0))
    if not float(vmax) > float(vmin):
        vmax = float(vmin) + 1.0
    normalized = np.clip(
        (values - float(vmin)) / (float(vmax) - float(vmin)), 0.0, 1.0)
    painted = np.asarray(
        colormaps[str(scalar.get("cmap") or "viridis")](normalized)[..., :3]
    ) * 255.0
    if scalar.get("mask_ocean"):
        return np.where(land[..., None], painted, rgb)
    return painted


def _paint_lakes(rgb: np.ndarray, data: np.lib.npyio.NpzFile,
                 enabled: bool) -> np.ndarray:
    if not enabled or "lake" not in data.files:
        return rgb
    lake = np.asarray(data["lake"], dtype=bool)
    rgb[lake] = np.array([65.0, 120.0, 176.0])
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


def _paint_coast(rgb: np.ndarray, grid: Grid, land: np.ndarray) -> np.ndarray:
    coast = land & (grid.neighbors8(land.astype(np.int8)).min(axis=0) == 0)
    rgb[coast] *= 0.55
    return rgb


def _paint_graticule(rgb: np.ndarray, enabled: bool) -> np.ndarray:
    if not enabled:
        return rgb
    height, width = rgb.shape[:2]
    rows = [int(round((90 - latitude) / 180 * (height - 1)))
            for latitude in range(-60, 61, 30)]
    cols = [int(round((longitude + 180) / 360 * (width - 1)))
            for longitude in range(-150, 181, 30)]
    grid_color = np.array([238.0, 241.0, 242.0])
    rgb[rows, :, :] = rgb[rows, :, :] * 0.72 + grid_color * 0.28
    rgb[:, cols, :] = rgb[:, cols, :] * 0.72 + grid_color * 0.28
    return rgb


class _FieldBundle:
    """The small npz-like interface used by the painters after resampling."""

    def __init__(self, fields: dict[str, np.ndarray]):
        self._fields = fields
        self.files = tuple(fields)

    def __getitem__(self, name: str) -> np.ndarray:
        return self._fields[name]


def _resampled_fields(data: np.lib.npyio.NpzFile, view_id: str,
                      scale: int) -> _FieldBundle:
    """Load only fields used by one dynamic drawing under the central rules."""
    scale = validate_scale(scale)
    wanted = set(_REQUIRED_FIELDS[view_id])
    wanted.update({"is_river", "drainage_km2", "lake"})
    fields: dict[str, np.ndarray] = {}

    elevation = np.asarray(data["elevation"], dtype=float)
    fields["elevation"] = upsample_continuous(elevation, scale)
    fields["land"] = fields["elevation"] > 0.0

    for name in sorted(wanted - {"elevation", "land"}):
        if name not in data.files:
            continue
        source = np.asarray(data[name])
        kind = field_resampling_kind(name)
        if kind == "continuous":
            fields[name] = upsample_continuous(source.astype(float), scale)
        elif kind == "categorical":
            fields[name] = upsample_categorical(source, scale)
        elif kind == "binary_boundary":
            fields[name] = upsample_mask(source.astype(bool), scale)
        else:
            raise ValueError(
                f"saved field {name} has no dashboard resampling rule")
    if SCALED_VIEW_REGISTRY[view_id].get("computed") == "seasonal_range":
        fields["seasonal_range"] = (
            np.asarray(fields["temp_warmest"], dtype=float)
            - np.asarray(fields["temp_coldest"], dtype=float)
        )
    return _FieldBundle(fields)


@lru_cache(maxsize=36)
def _render_cached(data_path: str, data_mtime_ns: int, summary_mtime_ns: int,
                   view_id: str, selected_keys: tuple[str, ...],
                   river_enabled: bool, lake_enabled: bool,
                   graticule_enabled: bool, scale: int) -> bytes:
    del data_mtime_ns, summary_mtime_ns  # cache-busting inputs
    world_dir = os.path.dirname(data_path)
    with np.load(data_path, allow_pickle=False) as data:
        spec = dynamic_map_spec(world_dir, view_id)
        if not spec:
            raise ValueError(f"{view_id} is unavailable for this saved world")
        categories = spec["categories"]
        valid = {row["key"] for row in categories}
        selected = set(selected_keys)
        unknown = selected - valid
        if unknown:
            raise ValueError("unknown map classes: " + ", ".join(sorted(unknown)))

        render_data = _resampled_fields(data, view_id, scale)
        elevation = np.asarray(render_data["elevation"], dtype=float)
        land = np.asarray(render_data["land"], dtype=bool)
        if elevation.ndim != 2 or land.shape != elevation.shape:
            raise ValueError("saved map fields do not share a two-dimensional grid")
        grid = Grid(elevation.shape[1], elevation.shape[0], 6371.0)
        rgb, shade = _neutral_geography(grid, elevation, land)

        if spec.get("mode") == "scalar":
            rgb = _paint_scalar(rgb, render_data, view_id, land)
        elif view_id == "resources":
            rgb = _paint_resources(
                rgb, shade, render_data, categories, selected, land)
        elif view_id == "precipitation":
            rgb = _paint_precipitation(
                rgb, render_data, categories, selected, land)
        else:
            values = np.asarray(
                render_data[_VIEW_ARRAY[view_id]], dtype=np.int32)
            if values.shape != elevation.shape:
                raise ValueError(f"saved {view_id} field does not match the world grid")
            rgb = _paint_categories(
                rgb, shade, values, categories, selected, land, view_id)

        rgb = _paint_lakes(rgb, render_data, lake_enabled)
        rgb = _paint_coast(rgb, grid, land)
        rgb = _paint_rivers(
            rgb, grid, render_data, river_enabled, land)
        rgb = _paint_graticule(rgb, graticule_enabled)
        image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")

    output = BytesIO()
    image.save(output, format="PNG", compress_level=4)
    return output.getvalue()


def render_dynamic_map(world_dir: str, view_id: str,
                       selected_keys: Iterable[str] | None = None,
                       *, rivers: bool = True, lakes: bool = True,
                       graticule: bool = False, scale: int = 1) -> bytes:
    """Render one filtered PNG without mutating the saved world."""
    if view_id not in DYNAMIC_VIEW_IDS:
        raise ValueError(f"unsupported dynamic map view: {view_id}")
    scale = validate_scale(scale)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved dynamic map data")
    spec = dynamic_map_spec(world_dir, view_id)
    if not spec:
        raise ValueError(f"{view_id} is unavailable for this saved world")
    if spec.get("mode") == "scalar":
        # Scalar plates intentionally expose no contextual overlay controls;
        # their 1x dynamic source and cached density redraw must therefore use
        # the same clean field-only presentation.
        rivers = lakes = graticule = False
    if selected_keys is None:
        selected_keys = [row["key"] for row in spec["categories"]
                         if row.get("default", True)]
    selected = tuple(sorted({str(value) for value in selected_keys if value}))
    summary_path = os.path.join(world_dir, "world_summary.json")
    summary_mtime = (os.stat(summary_path).st_mtime_ns
                     if os.path.isfile(summary_path) else 0)
    return _render_cached(
        data_path, os.stat(data_path).st_mtime_ns, summary_mtime,
        view_id, selected, bool(rivers), bool(lakes), bool(graticule), scale)

"""Denser drawings of the saved sheets that used to be Original-only.

The dashboard's drawing-density tiers (world.upsample) resample saved fields
onto a finer grid and hand them to the relief, biome and data-map renderers,
so 2x there means twice the saved simulation grid. That basis cannot describe
a captioned figure, a sheet of four globes or a cartographic style: their
page was never one pixel per cell, and scaling the PNG would only enlarge
its lettering and margins. Those sheets were served at their original size
only.

Some of them can honestly be drawn again. A figure is set in inches and
points, so drawing it at a higher dots-per-inch gives the same page with
every stroke in proportion; every cartographic style is drawn from saved
fields at any width; the globes are the relief wrapped onto four
spheres, and the relief already has denser drawings. For those, a tier here
is a multiple of the saved sheet itself: Original is the file the world kept,
2x is the same page drawn twice as wide and tall from the same saved world.
It is proven, not assumed: drawn at 1x from the saved world, each of these
sheets is byte-identical to the one the world kept (tests/test_sheet_density),
except the currents, whose streamlines are traced again from the saved
single-precision current field and land a pixel apart in places.

Every other sheet says plainly why it stays at its original size, in
`original_only_reason`: the seasonal fields are saved at half the grid, the
settlement sheets draw major rivers from a channel tree the simulation did
not keep, an illustrated plate is painted at its authored size, and an
imported picture has only the pixels it came with.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from types import SimpleNamespace

import numpy as np
from PIL import Image, PngImagePlugin
from .sailing_chart import REQUIRED_FIELDS as SAILING_FIELDS
from .windows_safe import replace_file


#: A tier is this many times the saved sheet's width and height. 1 is the
#: saved sheet itself, served as it is; 4 is the largest page the figures
#: and styles are measured at (a 7040 x 3784 figure, a 5760 x 2880 style,
#: at most 2.5 GB while the Swiss relief style draws).
SHEET_SCALES = (1, 2, 3, 4)
SHEET_RENDER_VERSION = 1
SCALE_BASIS = "original_sheet"
CACHE_PREFIX = "__sheet_"

SHEET_NOTICE = (
    "A denser sheet is this page drawn again from the saved world at two to "
    "four times its size: lines, symbols and lettering stay sharp as you "
    "zoom, but each simulated cell is still one cell, and nothing below it "
    "was simulated."
)

# What each sheet is drawn from. `fields` must be in world_data.npz and
# `files` beside it, or the sheet stays at its original size and says so.
SHEET_REGISTRY = {
    "sailing_chart": {
        "kind": "sailing_chart", "file": "__sailing_chart.png",
        "fields": SAILING_FIELDS,
        "dependencies": ("world_summary.json", "transport_source.json", "atlas_source.json"),
        "note": "Four seasonal wind samples share one scale; annual currents use a separate relative scale. Lanes and strait names read the saved authoring records.",
    },
    "globes": {
        "kind": "globes", "file": "03_globes.png",
        "fields": ("elevation",),
        "dependencies": ("presentation.json", "hydrology_graph.json"),
        "note": ("Each globe is wrapped from the relief drawn at the same "
                 "density, in the map look chosen now."),
    },
    "tectonics": {
        "kind": "figure", "file": "04_tectonics.png",
        "fields": ("land", "plate_id", "boundary_type",
                   "plate_velocity_east", "plate_velocity_north"),
        "files": ("tectonic_provenance.json",),
    },
    "biome_key": {
        "kind": "figure", "file": "05_biome_key.png",
        "fields": ("land", "biome_id"),
    },
    "currents": {
        "kind": "figure", "file": "11_ocean_currents.png",
        "fields": ("land", "elevation", "sst_anomaly", "current_u", "current_v"),
        "note": ("The streamlines are traced again from the saved current "
                 "field, so a few may start a little apart from the "
                 "original sheet's."),
    },
    "tides": {
        "kind": "figure", "file": "16_tidal_range.png",
        "fields": ("land", "coastal_tidal_range_m"),
    },
    "glacial": {
        "kind": "figure", "file": "18_glacial_legacy.png",
        "fields": ("land", "glacial_intensity"),
    },
    # Every cartographic style, drawn from saved fields with the main rivers
    # generation traced (hydrology_export.saved_main_rivers).
    **{f"style_{key}": {
        "kind": "style", "style": key,
        "file": os.path.join("styles", f"style_{key}.png"),
        "fields": ("elevation", "land", "is_river", "lake", *extra),
        "dependencies": ("world_summary.json", "hydrology_graph.json"),
    } for key, extra in (
        ("political", ()), ("realms", ()), ("ink", ()), ("grimdark", ()),
        ("imhof", ()), ("tolkien", ("biome_id", "canopy")),
        ("nautical", ("biome_id", "canopy")),
        ("modern", ("biome_id", "canopy")))},
}

# Why a sheet that cannot be drawn again stays at its original size. Keyed by
# view id, then by view-id prefix.
_ORIGINAL_ONLY = {
    "seasonal_temperature": "seasonal_fields_saved_coarse",
    "seasonal_precipitation": "seasonal_fields_saved_coarse",
    "civilization": "traced_rivers_not_saved",
    "landmarks_routes": "traced_rivers_not_saved",
    "imported_map": "authored_picture",
}
_ORIGINAL_ONLY_PREFIXES = (
    ("wind_", "seasonal_fields_saved_coarse"),
)

# The styles the style route adds lazily to a world that lacks them.
DERIVED_STYLES = frozenset({"tolkien", "nautical", "modern", "ink", "political", "realms", "grimdark", "imhof"})

# The derived styles are drawn at 1440 px wide whatever the grid, so a style
# not yet drawn is still known to be this wide.
_STYLE_WIDTH = 1440
_FIGURE_DPI = 110

# One sheet is drawn at a time: pyplot keeps global state, and a 4x Swiss
# relief style holds 2.5 GB while it draws. A second request for the same
# sheet waits here and then finds it in the cache.
_DRAW_LOCK = threading.Lock()


def sheet_views() -> tuple[str, ...]:
    return tuple(SHEET_REGISTRY)


def original_only_reason(view_id: str) -> str | None:
    """The plain reason a sheet has no denser drawing, if it is one of ours."""
    view_id = str(view_id or "")
    if view_id in _ORIGINAL_ONLY:
        return _ORIGINAL_ONLY[view_id]
    for prefix, reason in _ORIGINAL_ONLY_PREFIXES:
        if view_id.startswith(prefix):
            return reason
    return None


def validate_scale(scale) -> int:
    from .upsample import validate_scale as validate
    return validate(scale)


def _spec(view_id: str) -> dict:
    spec = SHEET_REGISTRY.get(str(view_id or ""))
    if spec is None:
        raise ValueError("view must be one of " + ", ".join(SHEET_REGISTRY))
    return spec


def original_path(world_dir: str, view_id: str) -> str:
    return os.path.join(world_dir, _spec(view_id)["file"])


def missing_inputs(world_dir: str, view_id: str,
                   fields: frozenset | set | None) -> list[str]:
    """What a sheet needs that this world has not saved."""
    spec = _spec(view_id)
    missing = []
    if fields is None:
        missing.append("world_data.npz")
    else:
        missing.extend(name for name in spec["fields"] if name not in fields)
    missing.extend(
        name for name in spec.get("files") or ()
        if not os.path.isfile(os.path.join(world_dir, name)))
    return missing


def basis_dimensions(world_dir: str, view_id: str,
                     simulation: dict | None) -> dict | None:
    """The saved sheet's own size, which every tier is a multiple of."""
    spec = _spec(view_id)
    if spec["kind"] == "sailing_chart":
        from .sailing_chart import WIDTH, HEIGHT
        return {"width": WIDTH, "height": HEIGHT}
    try:
        with Image.open(original_path(world_dir, view_id)) as image:
            width, height = image.size
        return {"width": int(width), "height": int(height)}
    except (OSError, ValueError):
        pass
    if spec["kind"] == "style" and simulation:
        return {"width": _STYLE_WIDTH,
                "height": int(_STYLE_WIDTH * simulation["height"]
                              / simulation["width"])}
    return None


def capability(world_dir: str, view_id: str, *, fields,
               simulation: dict | None) -> dict | None:
    """The density selector a sheet offers, or None when it has none."""
    if view_id not in SHEET_REGISTRY or not simulation:
        return None
    if missing_inputs(world_dir, view_id, fields):
        return None
    basis = basis_dimensions(world_dir, view_id, simulation)
    if basis is None:
        return None
    spec = SHEET_REGISTRY[view_id]
    result = {
        "mode": "sheet_redraw",
        "selector": True,
        "supported_scales": list(SHEET_SCALES),
        "view": view_id,
        "current_scale": 1,
        "current_file_above_1x": False,
        "scale_basis": SCALE_BASIS,
        "scale_basis_dimensions": basis,
        # The saved sheet is what a world opens on; a denser drawing takes a
        # second or several to draw, so it is the author's choice to ask.
        "default_selection": "original",
        "simulation_resolution_unchanged": True,
    }
    if spec.get("note"):
        result["sheet_note"] = spec["note"]
    return result


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

def _output_name(view_id: str, scale: int) -> str:
    return f"{CACHE_PREFIX}{view_id}@{int(scale)}x.png"


def output_path(world_dir: str, view_id: str, scale: int) -> str:
    _spec(view_id)
    return os.path.join(world_dir, "projection_sources",
                        _output_name(view_id, scale))


def is_cache_filename(filename: str) -> bool:
    """Whether a file in ``projection_sources/`` is one of these drawings."""
    for view_id in SHEET_REGISTRY:
        for scale in (SHEET_SCALES if view_id == "sailing_chart" else SHEET_SCALES[1:]):
            name = _output_name(view_id, scale)
            if filename in {name, name + ".cache.json"}:
                return True
    return False


def cache_records(world_dir: str) -> list[dict]:
    """The drawings on disk, in world.upsample's cache-record shape."""
    records = []
    for view_id in SHEET_REGISTRY:
        for scale in (SHEET_SCALES if view_id == "sailing_chart" else SHEET_SCALES[1:]):
            output = output_path(world_dir, view_id, scale)
            metadata = output + ".cache.json"
            files = [path for path in (output, metadata) if os.path.isfile(path)]
            if not files:
                continue
            size = last_used = 0
            for path in files:
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                size += int(stat.st_size)
                last_used = max(last_used, int(stat.st_mtime_ns))
            records.append({
                "view": view_id, "variant": None, "scale": scale,
                "output": output, "metadata": metadata, "files": files,
                "size_bytes": size, "last_used_ns": last_used,
            })
    return records


def _dependency_records(world_dir: str, view_id: str) -> list[dict]:
    spec = _spec(view_id)
    originals = [] if spec["kind"] == "sailing_chart" else [spec["file"]]
    names = ["world_data.npz", "world_config.json", *originals,
             *(spec.get("files") or ()), *(spec.get("dependencies") or ())]
    if spec["kind"] == "sailing_chart":
        from .freshness import source_record
        return [source_record(world_dir, name) for name in dict.fromkeys(names)]
    records = []
    for name in dict.fromkeys(names):
        if name == "presentation.json":
            # The globes are drawn in the look, not from the whole file: a
            # projection or a marked grid line saves it too.
            from .presentation import look
            map_style, shallows, rivers = look(world_dir)
            records.append({"file": name, "map_style": map_style,
                            "shallows": shallows, "rivers": rivers})
            continue
        try:
            stat = os.stat(os.path.join(world_dir, name))
        except OSError:
            records.append({"file": name, "missing": True})
        else:
            records.append({"file": name, "size": int(stat.st_size),
                            "mtime_ns": int(stat.st_mtime_ns)})
    return records


def cache_key(world_dir: str, view_id: str, scale: int) -> str:
    payload = {
        "renderer_version": SHEET_RENDER_VERSION,
        "view": view_id,
        "scale": int(scale),
        "dependencies": _dependency_records(world_dir, view_id),
    }
    spec = SHEET_REGISTRY[view_id]
    if spec["kind"] == "style":
        from .styles import DERIVED_STYLE_VERSIONS
        from .presentation import load_presentation
        payload["style_version"] = DERIVED_STYLE_VERSIONS[spec["style"]]
        palette = load_presentation(world_dir).get("planet_palette")
        if palette:
            payload["planet_palette"] = palette
    if spec["kind"] == "globes":
        # The globes are wrapped from the relief's own denser drawing, so
        # they are stale whenever it is.
        from .upsample import scaled_source_cache_key
        payload["relief"] = scaled_source_cache_key(world_dir, "relief", scale)
    encoded = json.dumps(payload, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def etag(world_dir: str, view_id: str, scale: int) -> str:
    return f'"atlas-sheet-{cache_key(world_dir, view_id, scale)}"'


def _read_metadata(output: str) -> dict:
    try:
        with open(output + ".cache.json", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _saved_world(world_dir: str, names) -> tuple:
    from .grid_for import grid_for
    from .upsample import load_saved_config

    cfg, saved = load_saved_config(world_dir)
    with np.load(os.path.join(world_dir, "world_data.npz"),
                 allow_pickle=False) as data:
        fields = {name: np.asarray(data[name]) for name in names}
    height, width = next(iter(fields.values())).shape
    grid = grid_for(saved, width, height, float(saved.get("radius_km", cfg.radius_km)))
    return grid, fields


def _draw_figure(world_dir: str, view_id: str, path: str) -> None:
    """Call the sheet's own renderer on the saved fields, as generation did."""
    from . import render

    spec = SHEET_REGISTRY[view_id]
    grid, field = _saved_world(world_dir, spec["fields"])
    land = field["land"].astype(bool)
    if view_id == "tectonics":
        with open(os.path.join(world_dir, "tectonic_provenance.json"),
                  encoding="utf-8") as handle:
            provenance = json.load(handle)
        anchors = []
        for ridge in (provenance.get("plate_motion") or {}).get(
                "primary_ridges") or []:
            lat = np.deg2rad(float(ridge["location"]["latitude_deg"]))
            lon = np.deg2rad(float(ridge["location"]["longitude_deg"]))
            anchors.append({"xyz": [np.cos(lat) * np.cos(lon),
                                    np.cos(lat) * np.sin(lon), np.sin(lat)]})
        plate_id = field["plate_id"]
        plate_count = int(provenance.get("plate_count")
                          or int(plate_id.max()) + 1)
        tectonics = SimpleNamespace(
            plates=range(plate_count), plate_id=plate_id,
            btype=field["boundary_type"],
            vel_e=field["plate_velocity_east"],
            vel_n=field["plate_velocity_north"],
            primary_ridge_anchors=anchors)
        render.render_plates(grid, tectonics, land, path)
    elif view_id == "biome_key":
        render.render_biome_legend(grid, land, field["biome_id"], path)
    elif view_id == "currents":
        climate = SimpleNamespace(**{
            name: np.asarray(field[name], dtype=float)
            for name in ("sst_anomaly", "current_u", "current_v")})
        render.render_currents(grid, land, climate, path, elev=field["elevation"])
    elif view_id == "tides":
        # The same colour ceiling generation chose, from the same field.
        tidal = field["coastal_tidal_range_m"]
        values = tidal[tidal > 0]
        vmax = max(4.0, float(np.percentile(values, 99))) if values.size else 4.0
        render.render_scalar(
            grid, land, tidal, path, "Typical coastal tidal range", "viridis",
            "metres, low to high tide", vmin=0, vmax=vmax)
    elif view_id == "glacial":
        render.render_scalar(
            grid, land, field["glacial_intensity"], path,
            "Cold-phase glacial legacy", "Blues",
            "maximum reconstructed ice influence (0 to 1)",
            vmin=0, vmax=1, mask_ocean=True)
    else:  # pragma: no cover - the registry and this switch move together
        raise ValueError(f"no figure renderer for {view_id}")


def draw(world_dir: str, view_id: str, scale: int, path: str) -> None:
    """Draw one sheet `scale` times denser than the saved one into `path`."""
    from . import render

    spec = _spec(view_id)
    scale = validate_scale(scale)
    kind = spec["kind"]
    if kind == "sailing_chart":
        from .sailing_chart import draw as draw_sailing_chart
        draw_sailing_chart(world_dir, scale, path)
    elif kind == "figure":
        with render.figure_density(scale):
            _draw_figure(world_dir, view_id, path)
    elif kind == "style":
        from .styles import draw_saved_derived_style, style_png_info
        basis = basis_dimensions(world_dir, view_id, None)
        width = int((basis or {"width": _STYLE_WIDTH})["width"]) * scale
        image = draw_saved_derived_style(world_dir, spec["style"], width)
        image.save(path, pnginfo=style_png_info(image))
    elif kind == "globes":
        from .upsample import render_scaled_source
        from .presentation import load_presentation
        palette = load_presentation(world_dir).get("planet_palette")
        if scale == 1 and not palette:
            from .data_sheets import ensure
            ensure(world_dir, "01_relief.png")
            relief_path = os.path.join(world_dir, "projection_sources",
                                       "01_relief.png")
            if not os.path.isfile(relief_path):
                relief_path = os.path.join(world_dir, "01_relief.png")
        else:
            relief_path = render_scaled_source(world_dir, "relief", scale)
        with Image.open(relief_path) as relief:
            base = relief.convert("RGB")
        render.render_globes(None, base, path, size=520 * scale,
                             pad=16 * scale, palette=palette or "earth")
    else:  # pragma: no cover
        raise ValueError(f"unknown sheet kind {kind}")


def _metadata(world_dir: str, view_id: str, scale: int, image) -> PngImagePlugin.PngInfo:
    with np.load(os.path.join(world_dir, "world_data.npz"),
                 allow_pickle=False) as data:
        rows, columns = np.asarray(data["elevation"] if "elevation" in data.files
                                   else data["land"]).shape
    info = PngImagePlugin.PngInfo()
    info.add_text("Software", "CartoVox dashboard renderer")
    info.add_text("Title", f"{view_id} {scale}x sheet")
    info.add_text("Description", (
        f"The saved {view_id} sheet drawn {scale} times denser, at "
        f"{image.width} x {image.height} pixels, from a {columns} x {rows} "
        "cell simulation. Lines and lettering are sharper; nothing below "
        "one cell was simulated."))
    info.add_text("Comment", json.dumps({
        "view": view_id, "scale": scale, "scale_basis": SCALE_BASIS,
        "simulation": {"columns": int(columns), "rows": int(rows)},
        "render": {"width": image.width, "height": image.height},
        "simulation_resolution_unchanged": True,
    }))
    return info


def render_sheet(world_dir: str, view_id: str, scale: int) -> str:
    """Return the path of one sheet at `scale`, drawing and caching it.

    Scale 1 is the saved sheet itself, never a redraw, so asking for it
    serves exactly the file the world kept.
    """
    _spec(view_id)
    scale = validate_scale(scale)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(
            "world_data.npz is required to draw this sheet again")
    with np.load(data_path, allow_pickle=False) as data:
        saved_fields = set(data.files)
    missing = missing_inputs(world_dir, view_id, saved_fields)
    if missing:
        raise FileNotFoundError(
            "This world did not save what the sheet is drawn from: "
            + ", ".join(missing))
    spec = _spec(view_id)
    from .presentation import load_presentation
    recolour_globes = spec["kind"] == "globes" and "planet_palette" in load_presentation(world_dir)
    if scale == 1 and spec["kind"] != "sailing_chart" and not recolour_globes:
        if spec["kind"] == "style":
            # The same refresh the style route makes, so Original here is
            # the sheet the dashboard shows as Original.
            from .styles import (render_saved_derived_style,
                                 saved_derived_style_needs_refresh)
            if (spec["style"] in DERIVED_STYLES
                    and saved_derived_style_needs_refresh(world_dir, spec["style"])):
                render_saved_derived_style(world_dir, spec["style"])
        path = original_path(world_dir, view_id)
        if not os.path.isfile(path):
            raise FileNotFoundError(f"{_spec(view_id)['file']} is not saved")
        return path

    from .manifest import atomic_write_json
    from .upsample import cleanup_scaled_cache

    output = output_path(world_dir, view_id, scale)
    os.makedirs(os.path.dirname(output), exist_ok=True)
    with _DRAW_LOCK:
        for attempt in range(2):
            key = cache_key(world_dir, view_id, scale)
            if (os.path.isfile(output)
                    and _read_metadata(output).get("cache_key") == key):
                try:
                    os.utime(output + ".cache.json", None)
                except OSError:
                    pass
                cleanup_scaled_cache(world_dir, preserve=output)
                return output
            fd, drawn = tempfile.mkstemp(
                prefix=f".tmp-{os.path.basename(output)}-", suffix=".png",
                dir=os.path.dirname(output))
            os.close(fd)
            fd, published = tempfile.mkstemp(
                prefix=f".tmp-{os.path.basename(output)}-", suffix=".png",
                dir=os.path.dirname(output))
            os.close(fd)
            try:
                draw(world_dir, view_id, scale, drawn)
                # Re-saved rather than renamed so the PNG carries the same
                # drawing-versus-simulation statement as every other denser
                # drawing the dashboard serves.
                with Image.open(drawn) as image:
                    image.load()
                    info = _metadata(world_dir, view_id, scale, image)
                    if _spec(view_id)["kind"] == "style":
                        from .styles import style_png_info
                        style_png_info(image, info)
                    image.save(published, format="PNG", compress_level=4, pnginfo=info)
                if cache_key(world_dir, view_id, scale) != key:
                    if attempt == 0:
                        continue
                    raise OSError(
                        "the saved world changed while the sheet was drawing")
                replace_file(published, output)
                published = ""
                atomic_write_json(output + ".cache.json", {
                    "cache_key": key,
                    "renderer_version": SHEET_RENDER_VERSION,
                    "view": view_id,
                    "scale": scale,
                    "dependencies": _dependency_records(world_dir, view_id),
                })
                cleanup_scaled_cache(world_dir, preserve=output)
                return output
            finally:
                for path in (drawn, published):
                    if path:
                        try:
                            os.unlink(path)
                        except OSError:
                            pass
    raise OSError("the sheet was not drawn")

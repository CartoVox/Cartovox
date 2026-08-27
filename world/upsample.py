"""Render saved worlds at higher pixel density without inventing terrain.

The data maps were written at exactly one pixel per simulation cell, so
`01_relief.png` is 1440x720 for a 1440x720 grid. There was no headroom at all,
and the Regional Lens made that visible by cropping the grid-resolution raster
and then LANCZOS-enlarging the crop — a literal upscale of 26 km pixels.

This module resamples the *saved fields* instead, then hands them to the
existing renderers at a larger grid. Nothing is invented:

* Continuous fields — elevation, drainage, canopy — are genuinely smooth
  between cell centres, so bicubic interpolation is a statement about the
  field the simulation already solved.
* Categorical fields — biome, realm, bedrock, soil — are resampled
  nearest-neighbour. Interpolating a class index would blend "taiga" (9) and
  "cold steppe" (10) into a biome that does not exist.
* Land is *recomputed* as ``elevation > 0`` rather than resampled, because
  that is precisely how the simulation defines it (`Tectonics.run`). The
  coastline therefore gains real sub-cell shape that is exactly consistent
  with the interpolated elevation, rather than a smoothed mask that disagrees
  with the terrain under it.

What this does not do is give the simulation more to say inside one cell. A
26 km cell is still a 26 km cell; this makes the *drawing* honest at the size
it is displayed.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from numbers import Integral
from types import MappingProxyType, SimpleNamespace

import numpy as np
from PIL import Image

from .sphere import Grid


# Dashboard density is an absolute multiple of the saved simulation grid. A
# larger value is never relative to the currently displayed file. Enlarging
# beyond 4x stops buying visible detail and starts costing real memory: a 4x
# relief sheet is 5760x2880 for a 1440x720 world before the river overlay's own
# supersampling multiplies it again.
SUPPORTED_SCALES = (1, 2, 3, 4)
MAX_SCALE = SUPPORTED_SCALES[-1]
RESOLUTION_CONTRACT_SCHEMA_VERSION = 1
SCALED_RENDER_CACHE_SCHEMA_VERSION = 1
SCALED_RENDER_VERSION = 2
SCALED_SOURCE_FILES = MappingProxyType({
    "relief": "01_relief.png",
    "biomes": "02_biomes.png",
})
SCALED_SOURCE_DEPENDENCIES = (
    "world_data.npz",
    "world_config.json",
    "world_summary.json",
)

_SCALED_RENDER_LOCKS: dict[str, threading.Lock] = {}
_SCALED_RENDER_LOCKS_GUARD = threading.Lock()

# One registry owns the field semantics used by every saved-field rerender.
# New fields must be classified here before they may be exposed through a
# scaled dashboard view.
FIELD_RESAMPLING = MappingProxyType({
    "elevation": "continuous",
    "drainage_km2": "continuous",
    "canopy": "continuous",
    "lake_depth_m": "continuous",
    "biome_id": "categorical",
    "lake_id": "categorical",
    "lake_regime_id": "categorical",
    "lake": "binary_boundary",
    "salt_pan": "binary_boundary",
    "is_river": "binary_boundary",
    "lake_outlet": "binary_boundary",
    "land": "derived",
})
RESAMPLING_METHODS = MappingProxyType({
    "continuous": "bicubic",
    "categorical": "nearest_neighbor",
    "binary_boundary": "bicubic_then_threshold",
    "derived": "recompute_from_elevation",
})

# Compatibility aliases for code that reasons about one class of fields. They
# are derived from the registry so the declarations cannot drift apart.
CONTINUOUS_FIELDS = tuple(
    name for name, kind in FIELD_RESAMPLING.items() if kind == "continuous")
CATEGORICAL_FIELDS = tuple(
    name for name, kind in FIELD_RESAMPLING.items() if kind == "categorical")
BINARY_MASK_FIELDS = tuple(
    name for name, kind in FIELD_RESAMPLING.items()
    if kind == "binary_boundary")


def dashboard_resolution_contract() -> dict:
    """Return the JSON-safe public contract for high-density map drawings."""
    field_rules = []
    for kind in ("continuous", "categorical", "binary_boundary", "derived"):
        field_rules.append({
            "kind": kind,
            "method": RESAMPLING_METHODS[kind],
            "fields": [
                name for name, field_kind in FIELD_RESAMPLING.items()
                if field_kind == kind
            ],
        })
    return {
        "schema_version": RESOLUTION_CONTRACT_SCHEMA_VERSION,
        "scale_basis": "absolute_multiple_of_saved_simulation_grid",
        "supported_scales": list(SUPPORTED_SCALES),
        "simulation_resolution_unchanged": True,
        "ml_super_resolution": {
            "available": False,
            "status": "out_of_scope",
        },
        "notice": (
            "Higher pixel-density drawings reduce raster blur, but do not "
            "increase simulation resolution or create coastlines, rivers, "
            "settlements, or other features below one saved simulation cell."
        ),
        "field_rules": field_rules,
    }


def validate_scale(scale) -> int:
    """Return a canonical dashboard scale or reject an invalid value.

    Query parameters arrive as strings, so the canonical strings ``1`` through
    ``4`` are accepted. Floats, booleans, padded values and heuristic labels
    such as ``auto`` are rejected rather than silently changing the request.
    """
    if isinstance(scale, str):
        if scale not in {str(value) for value in SUPPORTED_SCALES}:
            raise ValueError("scale must be one of 1, 2, 3, or 4")
        value = int(scale)
    elif isinstance(scale, Integral) and not isinstance(scale, bool):
        value = int(scale)
    else:
        raise ValueError("scale must be one of 1, 2, 3, or 4")
    if value not in SUPPORTED_SCALES:
        raise ValueError("scale must be one of 1, 2, 3, or 4")
    return value


def _validate_source(source_key: str) -> str:
    source_key = str(source_key or "")
    if source_key not in SCALED_SOURCE_FILES:
        raise ValueError(
            "view must be one of " + ", ".join(SCALED_SOURCE_FILES))
    return source_key


def _scaled_output_path(world_dir: str, source_key: str, scale: int) -> str:
    source_key = _validate_source(source_key)
    scale = validate_scale(scale)
    filename = SCALED_SOURCE_FILES[source_key]
    if scale > 1:
        stem, extension = os.path.splitext(filename)
        filename = f"{stem}@{scale}x{extension}"
    return os.path.join(world_dir, "projection_sources", filename)


def _scaled_dependency_records(world_dir: str) -> list[dict]:
    records = []
    for filename in SCALED_SOURCE_DEPENDENCIES:
        path = os.path.join(world_dir, filename)
        try:
            stat = os.stat(path)
        except FileNotFoundError:
            records.append({"file": filename, "missing": True})
        else:
            records.append({
                "file": filename,
                "size": int(stat.st_size),
                "mtime_ns": int(stat.st_mtime_ns),
            })
    return records


def scaled_source_cache_key(world_dir: str, source_key: str,
                            scale: int) -> str:
    """Fingerprint every saved input that can change a scaled drawing."""
    source_key = _validate_source(source_key)
    scale = validate_scale(scale)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(
            "world_data.npz is required to re-render this world")
    payload = {
        "cache_schema_version": SCALED_RENDER_CACHE_SCHEMA_VERSION,
        "renderer_version": SCALED_RENDER_VERSION,
        "view": source_key,
        "scale": scale,
        "dependencies": _scaled_dependency_records(world_dir),
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _scaled_metadata_path(output_path: str) -> str:
    return output_path + ".cache.json"


def _read_scaled_metadata(output_path: str) -> dict:
    try:
        with open(_scaled_metadata_path(output_path), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def scaled_source_etag(world_dir: str, source_key: str, scale: int) -> str:
    """Return the strong HTTP validator for a rendered scaled source."""
    output_path = _scaled_output_path(world_dir, source_key, scale)
    metadata = _read_scaled_metadata(output_path)
    cache_key = metadata.get("cache_key")
    if not isinstance(cache_key, str) or len(cache_key) != 64:
        cache_key = scaled_source_cache_key(world_dir, source_key, scale)
    return f'"atlas-scaled-{cache_key}"'


def _scaled_render_lock(output_path: str) -> threading.Lock:
    key = os.path.realpath(output_path)
    with _SCALED_RENDER_LOCKS_GUARD:
        return _SCALED_RENDER_LOCKS.setdefault(key, threading.Lock())


def _wrap_pad(field: np.ndarray, pad: int) -> np.ndarray:
    """Pad longitudinally by wrapping and latitudinally by edge replication."""
    wrapped = np.concatenate(
        [field[:, -pad:], field, field[:, :pad]], axis=1)
    return np.concatenate(
        [wrapped[:1].repeat(pad, axis=0), wrapped,
         wrapped[-1:].repeat(pad, axis=0)], axis=0)


def upsample_continuous(field: np.ndarray, scale: int) -> np.ndarray:
    """Bicubic resample, wrapping in longitude so the seam stays invisible."""
    scale = validate_scale(scale)
    if scale == 1:
        return np.asarray(field, dtype=np.float64)
    source = np.asarray(field, dtype=np.float32)
    pad = 2
    padded = _wrap_pad(source, pad)
    height, width = padded.shape
    image = Image.fromarray(padded, mode="F").resize(
        (width * scale, height * scale), Image.Resampling.BICUBIC)
    grown = np.asarray(image, dtype=np.float64)
    edge = pad * scale
    return grown[edge:-edge, edge:-edge]


def upsample_categorical(field: np.ndarray, scale: int) -> np.ndarray:
    """Nearest-neighbour repeat. A class index must never be interpolated.

    Blending biome 9 (taiga) and biome 10 (cold steppe) yields 9.5, which is
    not a classification the simulation ever produced.
    """
    scale = validate_scale(scale)
    source = np.asarray(field)
    if scale == 1:
        return source
    return np.repeat(np.repeat(source, scale, axis=0), scale, axis=1)


def upsample_mask(field: np.ndarray, scale: int, threshold: float = 0.5) -> np.ndarray:
    """Refine a *binary* mask's boundary by interpolating, then thresholding.

    This is allowed where `upsample_categorical` is not, and the difference is
    the number of classes. Interpolating a multi-class index invents classes
    that never existed. Interpolating a two-class mask cannot: every output
    value is still one of the two, and all that moves is where the boundary
    between adjacent cells is drawn — from a staircase along cell edges to a
    curve through them, which is a better guess about the same data.

    Without this, a nearest-neighbour lake beside a bicubic-smooth hillshade
    reads as a bug: the terrain flows and the water is built from 4x4 blocks.
    """
    scale = validate_scale(scale)
    source = np.asarray(field, dtype=bool)
    if scale == 1:
        return source
    return upsample_continuous(source.astype(np.float32), scale) >= threshold


def load_saved_config(world_dir: str):
    from .config import CONFIG, apply_dict_overrides

    path = os.path.join(world_dir, "world_config.json")
    saved = {}
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as handle:
                saved = json.load(handle) or {}
        except (OSError, ValueError):
            saved = {}
    return apply_dict_overrides(CONFIG, saved), saved


def load_scaled_world(world_dir: str, scale: int = 1, *, need_biomes: bool = False):
    """Return (grid, cfg, elevation, land, hydro, biome_id, canopy) at `scale`.

    Raises FileNotFoundError when the world has no saved numeric archive, which
    is the only honest answer for a legacy or partial project.
    """
    scale = validate_scale(scale)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(
            "world_data.npz is required to re-render this world")

    cfg, saved = load_saved_config(world_dir)
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    with np.load(data_path, allow_pickle=False) as data:
        def field(name, default=None):
            if name in data.files:
                return np.asarray(data[name])
            return default

        elevation = upsample_continuous(
            np.asarray(data["elevation"], dtype=float), scale)
        height, width = elevation.shape
        blank_f = np.zeros((height, width), dtype=float)
        blank_b = np.zeros((height, width), dtype=bool)

        # Land is defined by the simulation as elevation above the datum, so
        # recomputing it keeps the coastline exactly consistent with the
        # terrain that was just interpolated.
        land = elevation > 0.0

        drainage = field("drainage_km2")
        hydro = SimpleNamespace(
            drainage_km2=(upsample_continuous(drainage.astype(float), scale)
                          if drainage is not None else blank_f),
            is_river=(upsample_mask(field("is_river").astype(bool), scale)
                      if field("is_river") is not None else blank_b),
            lake=(upsample_mask(field("lake").astype(bool), scale)
                  if field("lake") is not None else blank_b),
            salt_pan=(upsample_mask(field("salt_pan").astype(bool), scale)
                      if field("salt_pan") is not None else blank_b),
            lake_id=(upsample_categorical(
                field("lake_id").astype(np.int32), scale)
                if field("lake_id") is not None else None),
            lake_regime_id=(upsample_categorical(
                field("lake_regime_id").astype(np.int8), scale)
                if field("lake_regime_id") is not None else None),
            lake_depth_m=(upsample_continuous(
                field("lake_depth_m").astype(float), scale)
                if field("lake_depth_m") is not None else None),
            lake_outlet=(upsample_mask(
                field("lake_outlet").astype(bool), scale)
                if field("lake_outlet") is not None else None),
            lake_nodes=list((summary.get("standing_water") or {}).get(
                "nodes") or []),
            names=summary.get("names") or {},
            land=land,
            rivers=[],
        )

        biome_id = canopy = None
        if need_biomes:
            raw_biome = field("biome_id")
            if raw_biome is None:
                raise KeyError(
                    "world_data.npz has no biome_id field for a biome map")
            biome_id = upsample_categorical(
                raw_biome.astype(np.int64), scale)
            raw_canopy = field("canopy")
            canopy = (upsample_continuous(raw_canopy.astype(float), scale)
                      if raw_canopy is not None else blank_f)

    grid = Grid(width, height, float(saved.get("radius_km", cfg.radius_km)))
    return grid, cfg, elevation, land, hydro, biome_id, canopy


def render_scaled_source(world_dir: str, source_key: str, scale: int = 1) -> str:
    """Re-render `relief` or `biomes` from saved fields at `scale`, and cache it.

    The output lives beside the 1x sheet in ``projection_sources/`` so the
    Regional Lens, the Mercator export and anything else that wants a clean
    uncaptioned base can share one cache.
    """
    source_key = _validate_source(source_key)
    scale = validate_scale(scale)
    output_path = _scaled_output_path(world_dir, source_key, scale)
    source_dir = os.path.dirname(output_path)
    os.makedirs(source_dir, exist_ok=True)

    # The Studio HTTP server is threaded. Holding one lock per deterministic
    # output lets simultaneous requests share the first build while unrelated
    # worlds, views, and scales continue in parallel.
    with _scaled_render_lock(output_path):
        for attempt in range(2):
            cache_key = scaled_source_cache_key(world_dir, source_key, scale)
            metadata = _read_scaled_metadata(output_path)
            if (os.path.isfile(output_path)
                    and metadata.get("cache_key") == cache_key):
                return output_path

            grid, cfg, elevation, land, hydro, biome_id, canopy = load_scaled_world(
                world_dir, scale, need_biomes=(source_key == "biomes"))

            # A graticule drawn at 1x line weight looks like hairline noise once
            # the sheet is four times larger, and the lens crops it anyway.
            import dataclasses
            cfg = dataclasses.replace(
                cfg,
                draw_graticule=cfg.draw_graticule and scale == 1,
                # These generation-time display options are already absolute
                # density controls. Applying them again after saved-field
                # scaling would turn a requested 3x drawing into 9x and could
                # add decorative coastline noise below the simulation grid.
                data_map_detail_scale=1,
                data_map_coast_detail=0.0,
            )

            from .render import render_biomes, render_relief
            from .render_studio import honesty, honesty_png_metadata

            honesty_report = honesty(
                grid.w // scale, grid.h // scale, grid.radius_km, grid.w)
            png_metadata = honesty_png_metadata(
                honesty_report,
                f"{source_key} {scale}x dashboard drawing",
                software="Atlas Studio dashboard renderer",
                extra={
                    "view": source_key,
                    "scale": scale,
                    "simulation_resolution_unchanged": True,
                },
            )

            fd, temporary_path = tempfile.mkstemp(
                prefix=f".tmp-{os.path.basename(output_path)}-",
                suffix=".png", dir=source_dir)
            os.close(fd)
            try:
                if source_key == "relief":
                    render_relief(
                        grid, cfg, elevation, land, hydro, temporary_path,
                        names=hydro.names, pnginfo=png_metadata)
                else:
                    render_biomes(
                        grid, cfg, elevation, land, hydro, biome_id, canopy,
                        temporary_path, pnginfo=png_metadata)

                # A re-simulation or author-visible config/name edit that
                # lands during the draw invalidates it before publication.
                final_key = scaled_source_cache_key(
                    world_dir, source_key, scale)
                if final_key != cache_key:
                    if attempt == 0:
                        continue
                    raise OSError(
                        "the saved world changed while the scaled map was drawing")

                os.replace(temporary_path, output_path)
                temporary_path = ""
                from .manifest import atomic_write_json
                atomic_write_json(_scaled_metadata_path(output_path), {
                    "schema_version": SCALED_RENDER_CACHE_SCHEMA_VERSION,
                    "cache_key": cache_key,
                    "renderer_version": SCALED_RENDER_VERSION,
                    "view": source_key,
                    "scale": scale,
                    "dependencies": _scaled_dependency_records(world_dir),
                })
                return output_path
            finally:
                if temporary_path:
                    try:
                        os.unlink(temporary_path)
                    except OSError:
                        pass

    raise OSError("scaled map rendering did not produce an output")


def saved_river_reaches(world_dir: str, grid) -> list:
    """Rebuild drawable river reaches from the persisted hydrology graph.

    `hydrology_graph.json` keeps the directed network — every reach's endpoints
    and stream order — but not the sub-cell cubic curve, which lives only in
    the live simulation. Straight segments between endpoints therefore lose a
    reach's wander while keeping the network exactly where it belongs, and
    reaches are short enough that the difference is slight.

    Without this a rebuilt vector sheet would carry coastlines and lakes but no
    rivers at all, which is a worse map than the one it replaced.
    """
    from .manifest import read_json

    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    reaches = graph.get("river_reaches") or []
    rebuilt = []
    for reach in reaches:
        start, end = reach.get("start"), reach.get("end")
        if not isinstance(start, dict) or not isinstance(end, dict):
            continue
        try:
            first = (float(start["column"]), float(start["row"]))
            last = (float(end["column"]), float(end["row"]))
        except (KeyError, TypeError, ValueError):
            continue
        if first == last:
            continue
        rebuilt.append({
            "id": int(reach.get("id", len(rebuilt))),
            "stream_order": int(reach.get("stream_order", 1)),
            "geometry_xy": [list(first), list(last)],
        })
    return rebuilt


def render_saved_svg(world_dir: str) -> str:
    """Rebuild `vectors/world_map.svg` from the saved fields.

    Worlds generated before the vector export traced real coastlines carry an
    SVG built from one rectangle per land cell — the raster restated, which
    zooms to crisp squares. Rebuilding from the numeric archive gives them the
    same contour-traced coastline a new world gets, without re-simulating.
    """
    from types import SimpleNamespace

    from .export import export_svg

    grid, _cfg, elevation, land, hydro, _biome, _canopy = load_scaled_world(
        world_dir, 1)
    hydro.river_reaches = saved_river_reaches(world_dir, grid)
    return export_svg(
        world_dir, grid, land, hydro,
        SimpleNamespace(cradles=[]), None, SimpleNamespace(roads=[]),
        _saved_names(world_dir), elevation=elevation)


def _saved_names(world_dir: str) -> dict:
    from .manifest import read_json

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names")
    return names if isinstance(names, dict) else {}


def svg_needs_rebuild(world_dir: str) -> bool:
    """True when the stored SVG predates the contour-traced exporter.

    Detected by content rather than a version stamp: the old exporter emitted
    one <rect> per run of land cells, so a stale file has thousands of them
    where a traced one has exactly one — the ocean background. No world needs
    to have been marked in advance for this to work.
    """
    path = os.path.join(world_dir, "vectors", "world_map.svg")
    if not os.path.isfile(path):
        return True
    try:
        with open(path, encoding="utf-8") as handle:
            head = handle.read(400_000)
    except OSError:
        return True
    return head.count("<rect") > 8

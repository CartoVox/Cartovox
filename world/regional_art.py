"""Shared art families on saved regional ground; no terrain is generated here."""
from __future__ import annotations

import hashlib
import json
import math
import os

import numpy as np
from PIL import ImageColor

from .cartography import ART_DIRECTIONS
from .map_appearance import MAP_STYLES, ramp, ramp_stops

ART_VIEWS = {f"art_{item['id']}": item for item in ART_DIRECTIONS}
RENDER_VERSION = 2


def cache_name(view: str) -> str:
    direction = ART_VIEWS[view]
    appearance = direction["world"]["appearance"]
    stamp = json.dumps([RENDER_VERSION, appearance, MAP_STYLES[appearance["map_style"]],
                        direction["local"]["appearance"]["scene"]["background"]],
                       sort_keys=True).encode()
    return f"{view}-{hashlib.sha256(stamp).hexdigest()[:12]}.png"


def colours(view: str, elevation, sea_level: float, shade, land):
    """The World family's actual ramps and relief treatment, on this sheet."""
    appearance = ART_VIEWS[view]["world"]["appearance"]
    land_ramp, sea_ramp = ramp_stops(appearance["map_style"])
    height = elevation - sea_level
    depth = np.minimum(height, 0.0)
    bands = appearance["ocean_bands"]
    if bands:
        step = 11000.0 / bands
        depth = np.floor(depth / step) * step
    from .map_appearance import land_ramp as land_colours
    rgb = np.where(land[..., None], land_colours(height, land_ramp),
                   ramp(depth, sea_ramp))
    relief = appearance["layer_styles"]["relief"]["opacity"]
    rgb *= (1.0 - relief + relief * (0.42 + 0.78 * shade))[..., None]
    return rgb


def ink(view: str, layer: str):
    return ImageColor.getrgb(ART_VIEWS[view]["world"]["appearance"]["layer_styles"][layer]["color"])


def lake_ink(view: str):
    palette = MAP_STYLES[ART_VIEWS[view]["world"]["appearance"]["map_style"]]
    # Use the family's own water ink where the palette has no lake override.
    return ImageColor.getrgb(palette["lake"]) if "lake" in palette else ink(view, "rivers")


def parent_data(world_dir: str, bounds):
    """A padded window of the saved cells, with receivers remapped locally.

    Longitude remains unwrapped. The extra columns around a full-width or
    dateline view are copies of saved cells, so interpolation has neighbours
    on both sides of the cut without inventing a seam or rerouting water.
    """
    from .config import load_saved_config
    from .manifest import read_json
    from .regional_refinement import _displayed_lakes
    from .regional_refinement_geometry import _grid_geometry

    cfg, _ = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as archive:
        z = archive["elevation"]
        if z.ndim != 2 or min(z.shape) < 2:
            raise ValueError("Regional art needs a saved elevation grid of at least two rows and columns")
        height, width = z.shape
        south, north, west, east = bounds
        dlat, dlon = 180.0 / height, 360.0 / width
        row0 = max(0, min(height - 2, math.floor((90 - north) / dlat) - 2))
        row1 = min(height, max(row0 + 2, math.ceil((90 - south) / dlat) + 2))
        col0 = math.floor((west + 180) / dlon) - 2
        col1 = math.ceil((east + 180) / dlon) + 2
        rows, cols = np.arange(row0, row1), np.arange(col0, col1) % width
        window = {"row0": row0, "row1": row1, "col0": col0, "col1": col1,
                  "dlat": dlat, "dlon": dlon, "factor": 1, "shape": (len(rows), len(cols))}
        take = lambda field: np.asarray(field)[np.ix_(rows, cols)].copy()
        result = {"elevation": take(z), "window": window, "factor": 1,
                  "sea_level": float(cfg.sea_level_m)}
        for name in ("lake", "salt_pan", "is_river", "drainage_km2"):
            if name in archive:
                field = archive[name]
                if field.shape != z.shape:
                    raise ValueError(f"Saved {name} does not match the elevation grid")
                result[name] = take(field)
        if "lake" in archive and np.any(result.get("lake")):
            result["lake_shown"] = take(_displayed_lakes(world_dir, archive, cfg))
        else:
            result["lake_shown"] = result.get("lake", np.zeros(window["shape"], bool))
        result.setdefault("is_river", np.zeros(window["shape"], bool))
        result["river_drawn"] = result["is_river"] & ~result["lake_shown"]
        result.setdefault("drainage_km2", np.ones(window["shape"]))
        if "flow_receiver_a" in archive:
            from .regional_refinement_hydrology import _channel_receivers
            # Use the saved channel receiver, or in older worlds the dominant
            # split-flow branch, as inherited river corridors do. Branch A is
            # not necessarily the channel.
            routing = {}
            for name in ("flow_receiver_a", "flow_receiver_b", "flow_fraction_a", "flow_fraction_b",
                         "channel_receiver"):
                if name in archive:
                    routing[name] = archive[name]
                    if routing[name].shape != z.shape:
                        raise ValueError("Saved river receivers do not match the elevation grid")
            field = _channel_receivers(routing)
            receiver = take(field).astype(np.int64)
            target_row, target_col = receiver // width, receiver % width
            delta = (target_col - cols[None, :] + width // 2) % width - width // 2
            local_col = np.arange(len(cols))[None, :] + delta
            local_row = target_row - row0
            valid = ((receiver >= 0) & (local_row >= 0) & (local_row < len(rows))
                     & (local_col >= 0) & (local_col < len(cols)))
            result["receiver"] = np.where(valid, local_row * len(cols) + local_col, -1)
    dy, dx, _lat = _grid_geometry(window, cfg.radius_km, height)
    result.update(dy_km=dy, dx_km=dx)
    return result


def render_parent(world_dir: str, bounds, view: str, width_px: int = 1800) -> bytes:
    from .regional_refinement_render import render_sheet
    if view not in ART_VIEWS:
        raise ValueError("Choose a supported regional art direction")
    return render_sheet(parent_data(world_dir, bounds), bounds, view, width_px)

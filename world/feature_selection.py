"""Render an honest full-footprint highlight for a typed editor target."""

from __future__ import annotations

import base64
import io
import json
import os
import re
from typing import Any

import numpy as np
from PIL import Image


_CELL_KEY = re.compile(r"^(\d+)-(\d+)$")


def _component_at(mask: np.ndarray, row: int, col: int) -> np.ndarray:
    """Return the four-connected component containing a wrapped grid cell."""
    height, width = mask.shape
    if not (0 <= row < height and 0 <= col < width) or not mask[row, col]:
        raise ValueError("The selected feature is no longer present at its anchor")
    selected = np.zeros(mask.shape, dtype=bool)
    selected[row, col] = True
    stack = [(row, col)]
    while stack:
        y, x = stack.pop()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, (x + dx) % width
            if (0 <= ny < height and mask[ny, nx] and not selected[ny, nx]):
                selected[ny, nx] = True
                stack.append((ny, nx))
    return selected


def _anchor(value: str, shape: tuple[int, int]) -> tuple[int, int]:
    match = _CELL_KEY.fullmatch(value)
    if not match:
        raise ValueError("Feature anchor is invalid")
    row, col = int(match.group(1)), int(match.group(2))
    if not (0 <= row < shape[0] and 0 <= col < shape[1]):
        raise ValueError("Feature anchor is outside this world")
    return row, col


def _region_index(world_dir: str, region_id: str) -> int:
    path = os.path.join(world_dir, "physiography.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            regions = (json.load(handle) or {}).get("regions") or []
    except (OSError, ValueError, TypeError):
        regions = []
    for index, region in enumerate(regions):
        if isinstance(region, dict) and str(region.get("id")) == region_id:
            return index
    match = re.search(r"(\d+)$", region_id)
    if match:
        return int(match.group(1))
    raise ValueError("Natural region is no longer available")


def _landmark_cell(world_dir: str, domain: str, kind: str, key: str,
                   shape: tuple[int, int]) -> tuple[int, int]:
    """The saved cell of a story pin, held pass or place of power."""
    from .cell_inspector import _point_cell
    from .manifest import read_json
    if kind == "story_pin":
        from .edit_schema import normalise_operation
        overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
        # Ids as the edit list gives them, derived for an old anonymous pin.
        rows = [pin for pin in (
            normalise_operation("custom_pois", raw, index)
            for index, raw in enumerate(overrides.get("custom_pois") or [])
            if isinstance(raw, dict)) if str(pin.get("id")) == key]
    else:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        group = summary.get("passes" if kind == "pass" else "places_of_power") or []
        number = key[1:] if kind == "place_of_power" else key
        index = int(number) if number.isdigit() else 0
        rows = [group[index - 1]] if 1 <= index <= len(group) else []
    cell = _point_cell(rows[0], shape) if rows and isinstance(rows[0], dict) else None
    if cell is None:
        raise ValueError("The selected landmark is no longer present")
    return cell


def selection_mask(world_dir: str, feature_id: str) -> tuple[np.ndarray, str]:
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved cell data")
    parts = str(feature_id or "").split(":")
    if len(parts) < 3:
        raise ValueError("Feature identifier is invalid")
    domain, kind = parts[0], parts[1]
    with np.load(data_path, allow_pickle=False) as data:
        if "elevation" not in data.files or data["elevation"].ndim != 2:
            raise ValueError("world_data.npz has no two-dimensional elevation grid")
        shape = data["elevation"].shape

        if domain == "hydrology" and kind == "lake" and len(parts) == 3:
            if "lake_id" not in data.files:
                raise ValueError("This world has no saved lake identities")
            mask = data["lake_id"] == int(parts[2])
            label = "lake"
        elif domain == "hydrology" and kind == "river" and len(parts) == 3:
            if "is_river" not in data.files:
                raise ValueError("This world has no saved river channels")
            river = data["is_river"].astype(bool)
            if _CELL_KEY.fullmatch(parts[2]):
                row, col = _anchor(parts[2], shape)
                mask = _component_at(river, row, col)
            else:
                if "drainage_basin_id" not in data.files:
                    raise ValueError("This world has no saved drainage basins")
                mask = river & (data["drainage_basin_id"] == int(parts[2]))
            label = "river reach"
        elif domain == "terrain" and kind == "region" and len(parts) == 3:
            if "physiographic_region" not in data.files:
                raise ValueError("This world has no saved natural regions")
            mask = data["physiographic_region"] == _region_index(
                world_dir, parts[2])
            label = "natural region"
        elif domain == "ecology" and kind == "biome" and len(parts) == 4:
            if "biome_id" not in data.files:
                raise ValueError("This world has no saved biomes")
            row, col = _anchor(parts[3], shape)
            mask = _component_at(data["biome_id"] == int(parts[2]), row, col)
            label = "connected biome patch"
        elif (domain == "civilization" and kind == "settlement"
              and len(parts) == 3):
            from .feature_civilization import settlement_reference
            _prefix, _number, _tier, settlement = settlement_reference(
                world_dir, feature_id)
            row = int(settlement.get("row", -1))
            col = int(settlement.get("col", -1))
            if not (0 <= row < shape[0] and 0 <= col < shape[1]):
                raise ValueError(
                    "The selected settlement has no valid saved location")
            mask = np.zeros(shape, dtype=bool)
            mask[row, col] = True
            label = "settlement"
        elif (domain, kind) in {("story", "story_pin"), ("settlement", "pass"),
                                ("fantasy", "place_of_power")}:
            # Landmarks are points: the pin, the pass, or a place of power
            # whose footprint is gone, marked at its own cell.
            row, col = _landmark_cell(world_dir, domain, kind, ":".join(parts[2:]), shape)
            mask = np.zeros(shape, dtype=bool)
            mask[row, col] = True
            label = {"story_pin": "author landmark", "pass": "held pass",
                     "place_of_power": "place of power"}[kind]
        elif (domain == "settlement" and kind in {"road", "sea_lane", "railway", "wall"}
              and (len(parts) == 3 or (len(parts) == 4 and parts[2] == "drawn"))):
            from .feature_routes import route_selection_mask
            from .route_kinds import route_noun
            mask = route_selection_mask(world_dir, feature_id, shape)
            label = route_noun(kind)
        elif (domain == "settlement" and kind == "realm"
              and len(parts) == 4):
            if "realm" not in data.files:
                raise ValueError("This world has no saved realm frontiers")
            row, col = _anchor(parts[3], shape)
            realm_id = int(parts[2])
            mask = _component_at(data["realm"] == realm_id, row, col)
            label = "connected realm territory"
        elif (domain == "fantasy" and kind == "magical_region"
              and len(parts) == 4):
            if "fantasy_id" not in data.files:
                raise ValueError("This world has no saved magical regions")
            row, col = _anchor(parts[3], shape)
            fantasy_id = int(parts[2])
            if int(data["fantasy_id"][row, col]) != fantasy_id:
                raise ValueError(
                    "The selected magical region is no longer present at its anchor")
            # The id is the generated region/type identity. Fragmented
            # features such as floating isles are one authored target.
            mask = data["fantasy_id"] == fantasy_id
            label = "generated magical-region footprint"
        elif domain == "terrain" and kind == "surface" and len(parts) == 3:
            if "land" not in data.files:
                raise ValueError("This world has no saved land mask")
            row, col = _anchor(parts[2], shape)
            land = data["land"].astype(bool)
            mask = _component_at(land if land[row, col] else ~land, row, col)
            label = "connected landmass" if land[row, col] else "connected water body"
        else:
            raise ValueError("This feature type cannot be highlighted")
    mask = np.asarray(mask, dtype=bool)
    if not mask.any():
        raise ValueError("The selected feature is no longer present")
    return mask, label


def _overlay_data_url(mask: np.ndarray) -> str:
    up = np.zeros_like(mask)
    down = np.zeros_like(mask)
    up[1:] = mask[:-1]
    down[:-1] = mask[1:]
    interior = mask & up & down & np.roll(mask, 1, axis=1) & np.roll(
        mask, -1, axis=1)
    edge = mask & ~interior
    pixels = np.zeros((*mask.shape, 4), dtype=np.uint8)
    pixels[mask] = (232, 188, 92, 58)
    pixels[edge] = (255, 222, 130, 220)
    stream = io.BytesIO()
    Image.fromarray(pixels, mode="RGBA").save(
        stream, format="PNG", optimize=True)
    encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def render_feature_selection(world_dir: str, feature_id: str) -> dict[str, Any]:
    mask, label = selection_mask(world_dir, feature_id)
    return {
        "feature_id": feature_id,
        "label": label,
        "cell_count": int(mask.sum()),
        "overlay": _overlay_data_url(mask),
    }

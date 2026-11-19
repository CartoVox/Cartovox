"""Build previewable author moves for generated settlements."""

from __future__ import annotations

import base64
import io
import os
import re
from typing import Any, Mapping

import numpy as np
from PIL import Image, ImageDraw

from .feature_edits import MIN_AUTHOR_SUITABILITY, author_site_fit
from .manifest import load_manifest, read_json


_SETTLEMENT_ID = re.compile(r"^civilization:settlement:([Cst])(\d+)$")
_GROUPS = {
    "C": ("cradles", "Capital"),
    "s": ("secondary_centres", "Regional centre"),
    "t": ("towns", "Town"),
}
_AUTHOR_TIERS = {
    "capital": ("C", "Capital"),
    "regional": ("s", "Regional centre"),
    "town": ("t", "Town"),
}
_MIN_AUTHOR_SUITABILITY = MIN_AUTHOR_SUITABILITY


def settlement_reference(
        world_dir: str, feature_id: str
) -> tuple[str, int, str, dict[str, Any]]:
    """Resolve a saved settlement id to its tier, index, label and record."""
    match = _SETTLEMENT_ID.fullmatch(str(feature_id or ""))
    if not match:
        raise ValueError("Only a selected settlement can use this action")
    prefix, number_text = match.groups()
    number = int(number_text)
    if number < 1:
        raise ValueError("Selected settlement identity is invalid")
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    group, tier = _GROUPS[prefix]
    rows = summary.get(group) or []
    if number > len(rows) or not isinstance(rows[number - 1], Mapping):
        raise ValueError("The selected settlement is no longer present")
    record = dict(rows[number - 1])
    names = (summary.get("names") or {}).get("cities") or {}
    record["name"] = str(
        names.get(f"{prefix}{number}") or record.get("name")
        or f"{tier} {number}")
    return prefix, number, tier, record


def _cell(latitude: float, longitude: float,
          shape: tuple[int, int]) -> tuple[int, int]:
    latitude = float(latitude)
    longitude = float(longitude)
    if not np.isfinite(latitude) or not -90.0 <= latitude <= 90.0:
        raise ValueError("Destination latitude must be between -90 and 90")
    if not np.isfinite(longitude):
        raise ValueError("Destination longitude must be finite")
    height, width = shape
    longitude = (longitude + 180.0) % 360.0
    row = min(height - 1, max(
        0, int((90.0 - latitude) / 180.0 * height)))
    col = min(width - 1, max(0, int(longitude / 360.0 * width)))
    return row, col


def _centre(row: int, col: int,
            shape: tuple[int, int]) -> tuple[float, float]:
    height, width = shape
    latitude = 90.0 - (row + 0.5) * 180.0 / height
    longitude = -180.0 + (col + 0.5) * 360.0 / width
    return latitude, longitude


def _preview(shape: tuple[int, int], source: tuple[int, int] | None,
             target: tuple[int, int]) -> str:
    height, width = shape
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    radius = max(2, min(height, width) // 240)

    def marker(cell: tuple[int, int], fill: tuple[int, int, int, int]):
        row, col = cell
        draw.ellipse(
            (col - radius, row - radius, col + radius, row + radius),
            fill=fill, outline=(255, 245, 215, 255), width=1)

    if source is not None:
        marker(source, (242, 132, 105, 230))
    marker(target, (102, 214, 142, 240))
    stream = io.BytesIO()
    image.save(stream, format="PNG", optimize=True)
    encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def settlement_fit_grid(suitability, land) -> np.ndarray:
    """``author_site_fit`` for every cell at once (NaN at sea)."""
    scores = np.asarray(suitability, dtype=float)
    land = np.asarray(land, dtype=bool)
    ground = np.where(land & np.isfinite(scores), scores, -np.inf)
    padded = np.pad(ground, ((1, 1), (0, 0)), constant_values=-np.inf)
    wet = np.pad(~land, ((1, 1), (0, 0)), constant_values=False)
    best = np.full(ground.shape, -np.inf)
    shore = np.zeros(ground.shape, dtype=bool)
    for dr in (0, 1, 2):
        rows = padded[dr:dr + ground.shape[0]]
        water = wet[dr:dr + ground.shape[0]]
        for dc in (-1, 0, 1):
            best = np.maximum(best, np.roll(rows, -dc, axis=1))
            shore |= np.roll(water, -dc, axis=1)
    fit = np.where(shore, best, np.where(np.isfinite(ground), ground, -np.inf))
    return np.where(land & np.isfinite(fit), fit, np.nan)


def settlement_fit_overlay(world_dir: str) -> dict[str, Any]:
    """Where the author may place a settlement, as a map-sized overlay.

    Land that passes the same check a placement is refused by is tinted;
    land that fails is dimmed; sea and occupied cells stay clear.
    """
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    data_path = os.path.join(world_dir, "world_data.npz")
    with np.load(data_path, allow_pickle=False) as saved:
        if "land" not in saved.files or saved["land"].ndim != 2:
            raise ValueError("This world has no saved land surface")
        if "suitability" not in saved.files:
            raise ValueError("This world has no settlement-suitability scores")
        land = np.asarray(saved["land"], dtype=bool)
        suitability = np.asarray(saved["suitability"], dtype=float)
    fit = settlement_fit_grid(suitability, land)
    passes = land & (fit >= _MIN_AUTHOR_SUITABILITY)
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    for group, _tier in _GROUPS.values():
        for row in summary.get(group) or []:
            if isinstance(row, Mapping):
                r, c = int(row.get("row", -1)), int(row.get("col", -1))
                if 0 <= r < land.shape[0] and 0 <= c < land.shape[1]:
                    passes[r, c] = False
    rgba = np.zeros((*land.shape, 4), dtype=np.uint8)
    rgba[land & ~passes] = (24, 18, 16, 120)
    rgba[passes] = (102, 214, 142, 110)
    stream = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(stream, format="PNG", optimize=True)
    encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    land_cells = int(land.sum())
    return {
        "schema_version": 1,
        "active_revision": revision,
        "overlay": f"data:image/png;base64,{encoded}",
        "threshold": _MIN_AUTHOR_SUITABILITY,
        "land_share": (round(float(passes.sum()) / land_cells, 4)
                       if land_cells else 0.0),
    }


def build_settlement_feature_operation(
        world_dir: str, feature_id: str | None, action: str, *,
        target_latitude: float | None = None,
        target_longitude: float | None = None,
        settlement_tier: str = "town",
        settlement_name: str | None = None,
        expected_revision: str | None = None) -> dict[str, Any]:
    """Return one durable settlement placement and its exact point preview."""
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    action = str(action or "").strip().lower()
    if action not in {"add", "move"}:
        raise ValueError("Settlement action must be add or move")

    source = None
    settlement = None
    if action == "move":
        prefix, number, tier, settlement = settlement_reference(
            world_dir, str(feature_id or ""))
    else:
        tier_key = str(settlement_tier or "town").strip().lower()
        if tier_key not in {"auto", *_AUTHOR_TIERS}:
            raise ValueError(
                "Settlement tier must be auto, capital, regional, or town")
        prefix, tier = _AUTHOR_TIERS.get(tier_key, (None, None))
        number = 0
        settlement_name = str(settlement_name or "").strip()
        if len(settlement_name) > 80:
            raise ValueError("Settlement name must be at most 80 characters")

    data_path = os.path.join(world_dir, "world_data.npz")
    with np.load(data_path, allow_pickle=False) as saved:
        if "land" not in saved.files or saved["land"].ndim != 2:
            raise ValueError("This world has no saved land surface")
        land = np.asarray(saved["land"], dtype=bool)
        suitability = (np.asarray(saved["suitability"], dtype=float)
                       if "suitability" in saved.files else None)
    shape = land.shape
    if settlement is not None:
        source = (int(settlement.get("row", -1)),
                  int(settlement.get("col", -1)))
        if not (0 <= source[0] < shape[0] and 0 <= source[1] < shape[1]):
            raise ValueError("The selected settlement has no valid saved location")
    if target_latitude is None or target_longitude is None:
        raise ValueError("Choose a destination on the map")
    target = _cell(target_latitude, target_longitude, shape)
    if source is not None and target == source:
        raise ValueError("Choose a different destination for this settlement")
    if not land[target]:
        raise ValueError("Settlements can only be placed on land")

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    occupied = {
        (int(row.get("row", -1)), int(row.get("col", -1)))
        for group, _tier in _GROUPS.values()
        for row in (summary.get(group) or []) if isinstance(row, Mapping)
    }
    if target in occupied:
        raise ValueError("Another settlement already occupies that cell")

    target_score = (author_site_fit(suitability, land, *target)
                    if suitability is not None else None)
    if target_score is None or not np.isfinite(target_score):
        raise ValueError("This world has no settlement-suitability score here")
    if target_score < _MIN_AUTHOR_SUITABILITY:
        from .ui_text import Figure, Text
        # Rounding up could tell the author a refused cell meets the threshold.
        percent = int(max(0.0, target_score) * 1000) / 10
        raise ValueError(Text(
            "Settlement suitability must be at least 20%. This site scores {percent}%. "
            "Show where settlements fit highlights suitable land.",
            percent=Figure(percent, ".1f")))

    placement_basis = None
    if action == "add" and tier_key == "auto":
        latitude, _longitude = _centre(*target, shape)
        major_cells = []
        for group in ("cradles", "secondary_centres"):
            major_cells.extend(
                (int(row.get("row", -1)), int(row.get("col", -1)))
                for row in (summary.get(group) or [])
                if isinstance(row, Mapping))
        nearest_major_deg = 180.0
        # A flat world's frame degrees are a position on its sheet: its
        # cells are square, so a column is as far as a row, and its edges
        # meet only on a torus (world/planar_grid.py).
        from .planar_grid import sheet_of
        sheet = sheet_of(world_dir)
        for other_row, other_col in major_cells:
            if sheet is not None:
                col_cells = abs(other_col - target[1])
                if sheet.wraps:
                    col_cells = min(col_cells, shape[1] - col_cells)
                nearest_major_deg = min(nearest_major_deg, float(np.hypot(
                    abs(other_row - target[0]) * 180.0 / shape[0], col_cells * 180.0 / shape[0])))
                continue
            row_degrees = abs(other_row - target[0]) * 180.0 / shape[0]
            col_cells = min(
                abs(other_col - target[1]),
                shape[1] - abs(other_col - target[1]))
            col_degrees = (col_cells * 360.0 / shape[1]
                           * max(0.2, np.cos(np.deg2rad(latitude))))
            nearest_major_deg = min(
                nearest_major_deg,
                float(np.hypot(row_degrees, col_degrees)))
        if target_score >= 0.72 and nearest_major_deg >= 24.0:
            tier_key = "capital"
        elif target_score >= 0.42 or nearest_major_deg >= 16.0:
            tier_key = "regional"
        else:
            tier_key = "town"
        prefix, tier = _AUTHOR_TIERS[tier_key]
        placement_basis = {
            "rule": "suitability_and_major_centre_spacing",
            "nearest_major_centre_degrees": round(nearest_major_deg, 2),
            "resolved_tier": tier_key,
        }

    source_lat, source_lon = (
        _centre(*source, shape) if source is not None else (None, None))
    target_lat, target_lon = _centre(*target, shape)
    name = (str(settlement["name"]) if settlement is not None
            else settlement_name or f"New {tier.lower()}")
    role = f"{prefix}{number}" if number else prefix
    operation = {
        "domain": "civilization",
        "action": action,
        "feature_type": "settlement",
        "feature_id": (feature_id if action == "move"
                       else "civilization:settlement:author"),
        "feature_name": name,
        "feature_detail": tier,
        "feature_action_label": (
            f"Move {name}" if action == "move"
            else (f"Place {name}" if settlement_name
                  else f"Place {name[:1].lower()}{name[1:]}")),
        "feature_role": role,
        "settlement_tier": next(
            (key for key, value in _AUTHOR_TIERS.items()
             if value[0] == prefix), "town"),
        "lat": round(source_lat if source_lat is not None else target_lat, 6),
        "lon": round(source_lon if source_lon is not None else target_lon, 6),
        "target_lat": round(target_lat, 6),
        "target_lon": round(target_lon, 6),
        "target_row": target[0],
        "target_col": target[1],
    }
    if action == "add" and settlement_name:
        operation["author_name"] = settlement_name
    if source is not None:
        operation.update(source_row=source[0], source_col=source[1])
    return {
        "schema_version": 1,
        "active_revision": revision,
        "operation": operation,
        "preview_overlay": _preview(shape, source, target),
        "summary": {
            "feature_id": feature_id,
            "feature_name": name,
            "tier": tier,
            "source": ({"row": source[0], "column": source[1]}
                       if source is not None else None),
            "target": {"row": target[0], "column": target[1]},
            "target_suitability": (
                round(target_score, 4) if target_score is not None else None),
            "statement": (
                "Settlement-only preview; roads, realms, names, lore and maps "
                f"rebuild after the {action} while terrain and climate stay "
                "unchanged."),
            "placement_basis": placement_basis,
        },
    }

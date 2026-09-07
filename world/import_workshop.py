"""Bring your own map: see what Atlas read before it builds a world on it.

Importing a map already works. What it does not do is *show its working*. An
author picks a file and the next thing they see is a finished planet, so if
Atlas read their coastline wrongly — took the label ink for mountains, or the
sea for land because the image was inverted — they discover it several minutes
later in the shape of a world they did not draw.

This module is the bench between those two moments:

* **Read it and say what it looks like.** Greyscale height, a coloured
  reference map, or numeric metres — detected, with a reason and a confidence
  rather than a silent guess.
* **Clean it.** Invert, threshold, crop, rotate, flip, roll the seam, smooth,
  drop specks, and lift label ink out of a coloured map before any of it is
  treated as terrain.
* **Show the coastline and the drainage that follow**, before committing.
* **Say exactly what will be rebuilt**, and — the part that is easy to skip —
  say plainly which of the author's intentions this file cannot carry.

That last point is the honest one. A PNG holds a coastline and a surface. It
does not hold the names of towns, the borders of realms or the roads between
them, so an author who asks to preserve those from an image is told the file
cannot carry them and pointed at the export that can.
"""

from __future__ import annotations

import base64
from collections import deque
import io
import math
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

SCHEMA_VERSION = 1

#: Working size for a preview. Large enough to judge a coastline, small
#: enough to answer while the author is still looking at it.
PREVIEW_WIDTH = 480
PREVIEW_HEIGHT = 240

# The tester's 9,401 x 4,419 reference map occupied nearly half a gigabyte
# when it was immediately expanded to float RGB.  The simulation itself does
# not use that many cells, and the import workshop certainly does not need
# them, so inspect a bounded working copy while retaining the original shape
# in the report.
MAX_WORKING_WIDTH = 2048
MAX_WORKING_HEIGHT = 1024
MAX_SOURCE_PIXELS = 80_000_000

#: Compatibility floor. Installed/browser clients receive a disk-aware limit.
MAX_SOURCE_BYTES = 24 * 1024 * 1024

SUPPORTED_SOURCE_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".gif",
    ".npy", ".npz", ".csv", ".tsv", ".txt", ".asc",
)
NUMERIC_SOURCE_EXTENSIONS = (".npy", ".npz", ".csv", ".tsv", ".txt", ".asc")

#: What an author may ask to keep, and whether an image can carry it.
INTENTS = {
    "coastline": {"label": "The coastline",
                  "from_image": True,
                  "note": "The land/water boundary is read directly."},
    "elevation": {"label": "The elevation",
                  "from_image": True,
                  "note": "Greyscale is read as height; a flat colour mask "
                          "has no height and borrows relief from a generated "
                          "world inside your coastline."},
    "names": {"label": "Place names",
              "from_image": False,
              "note": "An image holds pixels, not text. Names need a data "
                      "export — the interoperability adapters."},
    "settlements": {"label": "Settlements",
                    "from_image": False,
                    "note": "A dot on a map is not a settlement record. "
                            "These need a data export."},
    "borders": {"label": "Realm borders",
                "from_image": False,
                "note": "Atlas grows realms from travel cost and hearths. "
                        "Imported borders need a data export."},
    "routes": {"label": "Roads and routes",
               "from_image": False,
               "note": "Atlas routes roads over the terrain it ends up with. "
                       "Imported routes need a data export."},
}

#: Every layer Atlas rebuilds on top of an imported surface, in pipeline
#: order. Listed so an author knows what is theirs and what is derived.
REBUILT_LAYERS = (
    ("climate", "Insolation, winds, currents, temperature and rainfall"),
    ("glaciation", "Ice extent, flow and glacial legacy"),
    ("hydrology", "Depressions, rivers, lakes and discharge"),
    ("tides", "Tidal range and intertidal ground"),
    ("biomes", "Köppen classification and canopy"),
    ("surface", "Bedrock, soil depth, fertility and rockiness"),
    ("resources", "Prospectivity and resource families"),
    ("physiography", "The world's natural regions"),
    ("aquifers", "Water-bearing bodies and their geometry"),
    ("domestication", "Wild crop packages and cradles of agriculture"),
    ("civilisation", "Settlement suitability, hearths and realms"),
    ("settlement", "Roads and realm frontiers"),
    ("names", "Every generated name"),
    ("lore", "Realms, cultures, religions and history"),
)

#: Catchment a cell needs before it counts as a channel, in cells. Absolute
#: rather than a percentile so the reported share means something.
CHANNEL_MIN_CATCHMENT_CELLS = 25.0

#: Operations a source may be cleaned with, applied in the order given.
OPERATIONS = ("invert", "threshold", "crop", "rotate", "flip", "roll",
              "smooth", "despeckle", "remove_ink")


# ---------------------------------------------------------------------------
# Reading a source
# ---------------------------------------------------------------------------

def _bounded_numeric(array: np.ndarray) -> Tuple[np.ndarray, List[int]]:
    """Bound a numeric preview before downstream float copies multiply RAM."""
    values = np.asarray(array, dtype=float)
    original_shape = [int(v) for v in values.shape]
    scale = min(
        1.0,
        MAX_WORKING_HEIGHT / max(values.shape[0], 1),
        MAX_WORKING_WIDTH / max(values.shape[1], 1),
    )
    if scale < 1.0:
        width = max(2, int(round(values.shape[1] * scale)))
        height = max(2, int(round(values.shape[0] * scale)))
        image = Image.fromarray(values.astype(np.float32), mode="F")
        values = np.asarray(image.resize(
            (width, height), Image.Resampling.BILINEAR), dtype=float)
    return values, original_shape

def read_source(data: bytes, filename: str = "", *,
                max_source_bytes: int = MAX_SOURCE_BYTES) -> Dict[str, Any]:
    """Decode an uploaded file into a normalised working field.

    Returns the field scaled to 0..1 for images, or metres for numeric data,
    with enough about the original to describe it honestly.
    """
    if not data:
        raise ValueError("No file was supplied")
    if len(data) > max_source_bytes:
        raise ValueError(
            f"That file is larger than the {max_source_bytes // (1024*1024)} "
            "MB limit")

    extension = os.path.splitext(str(filename or ""))[1].lower()
    if extension in (".npy", ".npz"):
        try:
            loaded = np.load(io.BytesIO(data), allow_pickle=False)
            if isinstance(loaded, np.lib.npyio.NpzFile):
                keys = [key for key in loaded.files
                        if np.asarray(loaded[key]).ndim == 2]
                preferred = [key for key in (
                    "elevation", "height", "heightfield", "dem", "terrain")
                    if key in keys]
                candidates = preferred + [key for key in keys
                                           if key not in preferred]
                if not candidates:
                    raise ValueError("the archive contains no 2D numeric grid")
                array_key = candidates[0]
                array = np.asarray(loaded[array_key])
                loaded.close()
            else:
                array_key, array = None, loaded
        except (OSError, ValueError) as exc:
            raise ValueError(
                f"Could not read that {extension} file: {exc}") from exc
        array = np.asarray(array, dtype=float)
        if array.ndim != 2:
            raise ValueError("A numeric heightfield must be two-dimensional")
        if not np.isfinite(array).all():
            raise ValueError("A numeric heightfield must be finite throughout")
        array, original_shape = _bounded_numeric(array)
        return {"kind": "elevation-metres", "field": array, "rgb": None,
                "shape": original_shape,
                "working_shape": [int(v) for v in array.shape],
                "units": "metres", "array_key": array_key}

    if extension in (".csv", ".tsv", ".txt", ".asc"):
        try:
            text = data.decode("utf-8-sig")
            nodata = None
            if extension == ".asc":
                lines = text.splitlines()
                header = {}
                while lines and len(header) < 6:
                    parts = lines[0].strip().split(None, 1)
                    if len(parts) != 2 or parts[0].lower() not in {
                            "ncols", "nrows", "xllcorner", "yllcorner",
                            "xllcenter", "yllcenter", "cellsize", "nodata_value"}:
                        break
                    header[parts[0].lower()] = float(parts[1])
                    lines.pop(0)
                nodata = header.get("nodata_value")
                text = "\n".join(lines)
                delimiter = None
            else:
                delimiter = "," if extension == ".csv" else None
            array = np.genfromtxt(io.StringIO(text), delimiter=delimiter)
            array = np.asarray(array, dtype=float)
            if array.ndim != 2 or min(array.shape) < 2:
                raise ValueError("the file does not contain a 2D numeric grid")
            if nodata is not None:
                missing = np.isclose(array, nodata)
                if missing.any():
                    valid = array[~missing & np.isfinite(array)]
                    if not valid.size:
                        raise ValueError("the grid contains only NODATA cells")
                    array[missing] = float(valid.min())
            if not np.isfinite(array).all():
                raise ValueError("the grid contains blank or non-numeric cells")
        except (UnicodeError, ValueError) as exc:
            raise ValueError(
                f"Could not read that {extension} numeric grid: {exc}") from exc
        array, original_shape = _bounded_numeric(array)
        return {"kind": "numeric-grid", "field": array, "rgb": None,
                "shape": original_shape,
                "working_shape": [int(v) for v in array.shape],
                "units": "numeric source units", "nodata_value": nodata}

    try:
        with Image.open(io.BytesIO(data)) as image:
            shape = [int(image.height), int(image.width)]
            if image.width * image.height > MAX_SOURCE_PIXELS:
                raise ValueError(
                    "That image has too many pixels to decode safely; resize "
                    "it below 80 megapixels first")
            original_mode = str(image.mode)
            if original_mode in {"I", "I;16", "I;16B", "I;16L", "F"}:
                scalar = image.copy()
                scalar.thumbnail((MAX_WORKING_WIDTH, MAX_WORKING_HEIGHT),
                                 Image.Resampling.BILINEAR)
                values = np.asarray(scalar, dtype=np.float64)
                finite = values[np.isfinite(values)]
                if not finite.size:
                    raise ValueError("A heightmap must contain finite values")
                lo, hi = np.percentile(finite, [0.1, 99.9])
                luminance = np.clip(
                    (values - lo) / max(float(hi - lo), 1e-12), 0.0, 1.0)
                rgb = np.repeat(luminance[..., None], 3, axis=2)
                alpha = np.ones(luminance.shape, dtype=float)
                return {
                    "kind": "image", "field": luminance, "rgb": rgb,
                    "alpha": alpha, "shape": shape,
                    "working_shape": [int(v) for v in luminance.shape],
                    "units": "0 to 1", "source_mode": original_mode,
                    "source_precision": "high-bit-depth grayscale",
                }
            working = image.convert("RGBA")
            working.thumbnail((MAX_WORKING_WIDTH, MAX_WORKING_HEIGHT),
                              Image.Resampling.LANCZOS)
            rgba = np.asarray(working, dtype=np.float32) / 255.0
            rgb = rgba[..., :3]
            alpha = rgba[..., 3]
    except (OSError, ValueError) as exc:
        raise ValueError(f"Could not read that image: {exc}") from exc

    luminance = (rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587
                 + rgb[..., 2] * 0.114).astype(float)
    return {"kind": "image", "field": luminance, "rgb": rgb,
            "alpha": alpha, "shape": shape,
            "working_shape": [int(v) for v in luminance.shape],
            "units": "0 to 1", "source_mode": original_mode}


def _colour_complexity(rgb: np.ndarray) -> Tuple[float, int]:
    """Entropy and significant-colour count on a coarse RGB cube.

    A two-colour coastline mask and a fully illustrated political map can both
    be blue and white.  Luminance cannot tell them apart; colour complexity
    can, and it is cheap enough to report before a build.
    """
    buckets = np.clip((np.asarray(rgb) * 8).astype(np.int16), 0, 7)
    index = buckets[..., 0] * 64 + buckets[..., 1] * 8 + buckets[..., 2]
    histogram = np.bincount(index.ravel(), minlength=512).astype(float)
    share = histogram / max(float(histogram.sum()), 1.0)
    occupied = share[share > 0]
    entropy = float(-(occupied * np.log2(occupied)).sum())
    return entropy, int((share > 0.005).sum())


def detect_kind(source: Mapping[str, Any]) -> Dict[str, Any]:
    """Say what this source looks like, and why.

    A silent guess is the thing that goes wrong. An inverted heightfield and
    a land-water mask look nothing alike once measured, so the measurement is
    reported alongside the verdict and the author can override it.
    """
    if source["kind"] in ("elevation-metres", "numeric-grid"):
        field = source["field"]
        unique = np.unique(field)
        if source["kind"] == "numeric-grid" and unique.size <= 4:
            return {
                "kind": "land-water",
                "confidence": 0.92,
                "reason": (
                    f"A numeric grid with {unique.size} distinct values, read "
                    "as an explicit land and water mask."),
                "range": [round(float(field.min()), 3),
                          round(float(field.max()), 3)],
            }
        return {
            "kind": "elevation-metres",
            "confidence": 1.0 if source["kind"] == "elevation-metres" else 0.8,
            "reason": (
                "A numeric array, read as metres."
                if source["kind"] == "elevation-metres" else
                "A continuous numeric grid, provisionally read as elevation; "
                "confirm its units and sea level in the preview."),
            "range": [round(float(field.min()), 1), round(float(field.max()), 1)],
        }

    rgb = source["rgb"]
    field = source["field"]
    alpha = source.get("alpha")
    transparent_share = float(np.mean(alpha < 0.5)) if alpha is not None else 0.0
    opaque_share = float(np.mean(alpha >= 0.5)) if alpha is not None else 1.0
    if transparent_share >= 0.01 and opaque_share >= 0.01:
        return {
            "kind": "transparent-mask",
            "confidence": 0.98,
            "reason": (
                f"Transparency outlines {opaque_share * 100:.0f}% of the "
                "canvas, read as the supplied land silhouette."),
            "transparent_share": round(transparent_share, 4),
        }
    saturation = float(np.mean(rgb.max(axis=2) - rgb.min(axis=2)))
    blue_water = float(np.mean(((rgb[..., 2] - rgb[..., 0]) > 0.12)
                               & ((rgb[..., 2] - rgb[..., 1]) > 0.02)))
    whiteness = float(np.mean(
        ((rgb.max(axis=2) - rgb.min(axis=2)) < 0.13) & (field > 0.72)))
    histogram, _edges = np.histogram(field, bins=32, range=(0.0, 1.0))
    share = histogram / max(histogram.sum(), 1)
    # A drawn map lives in a few flat colours; a heightfield is continuous.
    peaks = int((share > 0.08).sum())
    colour_entropy, significant_colours = _colour_complexity(rgb)
    green_land = float(np.mean(
        (rgb[..., 1] > rgb[..., 0] * 1.04)
        & (rgb[..., 1] > rgb[..., 2] * 1.05)))
    warm_relief = float(np.mean(
        (rgb[..., 0] > rgb[..., 1] * 1.08)
        & (rgb[..., 1] > rgb[..., 2] * 1.04)))
    horizontal_change = np.sqrt(np.sum(np.diff(rgb, axis=1) ** 2, axis=2))
    vertical_change = np.sqrt(np.sum(np.diff(rgb, axis=0) ** 2, axis=2))
    smooth_colour_steps = max(
        float(np.mean((horizontal_change > 0.001)
                      & (horizontal_change < 0.20))),
        float(np.mean((vertical_change > 0.001)
                      & (vertical_change < 0.20))),
    )
    hard_colour_edges = float(
        (np.mean(horizontal_change > 0.25)
         + np.mean(vertical_change > 0.25)) / 2.0)

    relief_continuity = smooth_colour_steps > 0.04 or (
        colour_entropy > 1.8 and hard_colour_edges < 0.02)
    if (blue_water > 0.02 and green_land > 0.025 and warm_relief > 0.012
            and relief_continuity):
        return {
            "kind": "hypsometric-map",
            "confidence": 0.72,
            "reason": (
                "Blue water plus green lowlands and warm/brown highlands read "
                "as a hypsometric or physical-relief map. Check both the "
                "coastline and inferred elevation."),
            "blue_water_share": round(blue_water, 4),
            "green_lowland_share": round(green_land, 4),
            "warm_highland_share": round(warm_relief, 4),
            "smooth_colour_step_share": round(smooth_colour_steps, 4),
            "hard_colour_edge_share": round(hard_colour_edges, 4),
            "colour_entropy": round(colour_entropy, 3),
            "significant_colours": significant_colours,
        }

    if saturation > 0.12 and blue_water > 0.02:
        confidence = min(1.0, 0.55 + blue_water * 2.0 + saturation)
        if colour_entropy > 1.8 or significant_colours > 6:
            return {
                "kind": "colour-map",
                "confidence": round(confidence, 3),
                "reason": (
                    f"A finished colour map with {significant_colours} major "
                    "colour families. Atlas will infer the ocean palette and "
                    "ignore political fills, labels and drawn detail."),
                "saturation": round(saturation, 3),
                "blue_water_share": round(blue_water, 4),
                "colour_entropy": round(colour_entropy, 3),
                "significant_colours": significant_colours,
            }
        return {
            "kind": "land-water",
            "confidence": round(confidence, 3),
            "reason": (f"Coloured, with {blue_water * 100:.0f}% of it reading "
                       "as water. Treated as a land and water mask."),
            "saturation": round(saturation, 3),
            "blue_water_share": round(blue_water, 4),
            "white_share": round(whiteness, 4),
            "colour_entropy": round(colour_entropy, 3),
            "significant_colours": significant_colours,
        }
    if saturation > 0.12 and colour_entropy > 2.2:
        return {
            "kind": "colour-map",
            "confidence": 0.55,
            "reason": (
                f"A complex illustrated map with {significant_colours} major "
                "colour families, but no strong blue-water convention. Atlas "
                "will start from the dominant edge colour; check the preview."),
            "saturation": round(saturation, 3),
            "blue_water_share": round(blue_water, 4),
            "colour_entropy": round(colour_entropy, 3),
            "significant_colours": significant_colours,
        }
    if peaks <= 3 and saturation < 0.06:
        return {
            "kind": "land-water",
            "confidence": 0.5,
            "reason": (f"Nearly greyscale but only {peaks} tones carry the "
                       "image, so it reads as a flat mask rather than a "
                       "surface."),
            "saturation": round(saturation, 3),
        }
    return {
        "kind": "heightfield",
        "confidence": round(min(1.0, 0.5 + (peaks / 12.0)), 3),
        "reason": (f"Continuous tone across {peaks} bands, read as height."),
        "saturation": round(saturation, 3),
    }


# ---------------------------------------------------------------------------
# Cleaning
# ---------------------------------------------------------------------------

def _blur(field: np.ndarray, radius: int) -> np.ndarray:
    """Separable box blur, wrapping in longitude and edging at the poles."""
    radius = max(0, int(radius))
    if radius < 1:
        return field
    window = 2 * radius + 1
    out = np.asarray(field, dtype=float)
    padded = np.pad(out, ((radius, radius), (0, 0)), mode="edge")
    out = sum(padded[i:i + out.shape[0], :] for i in range(window)) / window
    padded = np.pad(out, ((0, 0), (radius, radius)), mode="wrap")
    return sum(padded[:, i:i + out.shape[1]] for i in range(window)) / window


def remove_ink(rgb: np.ndarray, field: np.ndarray, *,
               darkness: float = 0.28,
               saturation: float = 0.16) -> Dict[str, Any]:
    """Lift label and border ink out of a coloured map.

    Printed maps carry text and boundary lines in near-neutral dark ink laid
    over the colour beneath. Left in place that ink becomes terrain — a
    caption reads as a mountain range, a border as a trench. The ink is found
    by darkness and low saturation, then filled from the colour around it, so
    what is left is the map without its writing.
    """
    rgb = np.asarray(rgb, dtype=float)
    field = np.asarray(field, dtype=float)
    neutral = (rgb.max(axis=2) - rgb.min(axis=2)) < saturation
    ink = neutral & (field < darkness)
    share = float(ink.mean())
    if not ink.any():
        return {"field": field, "rgb": rgb, "removed_share": 0.0,
                "mask": ink}

    # Fill from the surroundings: repeated blur of the un-inked field, kept
    # only where the ink was. Cheap, and it borrows the local colour rather
    # than inventing a value.
    filled = np.where(ink, np.nan, field)
    working = np.where(ink, float(np.nanmedian(filled)), field)
    for _ in range(6):
        smoothed = _blur(working, 2)
        working = np.where(ink, smoothed, field)
    colour = np.asarray(rgb, dtype=float).copy()
    for channel in range(3):
        plane = colour[..., channel]
        replacement = np.where(ink, float(np.median(plane[~ink])), plane)
        for _ in range(6):
            replacement = np.where(ink, _blur(replacement, 2), plane)
        colour[..., channel] = replacement
    return {"field": working, "rgb": colour,
            "removed_share": round(share, 5), "mask": ink}


def _despeckle(mask: np.ndarray, min_cells: int) -> Tuple[np.ndarray, int]:
    """Drop islands and lakes below `min_cells`, both ways round."""
    from .analysis import label_components
    from .sphere import Grid

    height, width = mask.shape
    grid = Grid(width, height, 6100.0)
    removed = 0
    out = np.asarray(mask, dtype=bool).copy()
    for value in (True, False):
        labels, components = label_components(grid, out == value)
        for component in components:
            cells = len(component.get("cells", ()))
            if cells and cells < min_cells:
                out[labels == component["id"]] = not value
                removed += 1
    return out, removed


def _remove_label_marks(mask: np.ndarray) -> Tuple[np.ndarray, int]:
    """Drop map lettering that was read as land.

    A finished map carries names in open water -- "ITHOS" across a strait,
    "ELANDRIS" under a coast -- and a colour reading takes their strokes for
    islets. Lettering has a shape islets do not: a row of small marks of the
    same height sitting on one baseline, or a single short wide block where
    the letters merged. Both are removed; a lone round islet, a cluster of
    islets at different heights, and anything the size of a real island are
    left alone.
    """
    from .analysis import label_components
    from .sphere import Grid

    out = np.asarray(mask, dtype=bool).copy()
    height, width = out.shape
    grid = Grid(width, height, 6100.0)
    labels, components = label_components(grid, out)
    limit = max(64, int(out.size * 0.0006))
    glyphs = []
    for component in components:
        cells = component.get("cells")
        if cells is None or not len(cells) or len(cells) > limit:
            continue
        rows, cols = cells[:, 0], cells[:, 1]
        h = int(rows.max() - rows.min() + 1)
        w = int(cols.max() - cols.min() + 1)
        if h > 6:
            continue
        glyphs.append({"id": component["id"], "n": len(cells), "h": h, "w": w,
                       "fill": len(cells) / float(w * h),
                       "centre": (rows.min() + rows.max()) / 2.0,
                       "left": int(cols.min()), "right": int(cols.max())})
    doomed = set()
    # A single word whose letters merged: short, wide, solid.
    for g in glyphs:
        if g["h"] <= 5 and g["w"] >= 9 and g["w"] >= 2.0 * g["h"] and g["fill"] >= 0.6:
            doomed.add(g["id"])
    # A row of marks on one baseline with matching heights.
    glyphs.sort(key=lambda g: (g["centre"], g["left"]))
    used = set()
    for index, g in enumerate(glyphs):
        if g["id"] in used:
            continue
        row = [g]
        for other in glyphs[index + 1:]:
            if other["id"] in used:
                continue
            if abs(other["centre"] - g["centre"]) > 1.5:
                continue
            gap = other["left"] - max(item["right"] for item in row)
            heights = [item["h"] for item in row] + [other["h"]]
            if 0 <= gap <= 2.5 * max(heights) and max(heights) <= 1.6 * min(heights):
                row.append(other)
        if len(row) >= 3:
            for item in row:
                doomed.add(item["id"])
                used.add(item["id"])
    for component_id in doomed:
        out[labels == component_id] = False
    return out, len(doomed)


def _remove_thin_land_artifacts(mask: np.ndarray,
                                min_length: int = 12) -> Tuple[np.ndarray, int]:
    """Remove long pen strokes in the ocean without deleting round islands.

    A scale bar or graticule can contain hundreds of pixels and therefore is
    not a "speck". Its component is nevertheless only a few pixels thick. The
    cleanup option treats that geometry as cartographic ink; authors can turn
    the option off when a deliberately needle-thin island matters more.
    """
    from .analysis import label_components
    from .sphere import Grid

    out = np.asarray(mask, dtype=bool).copy()
    grid = Grid(out.shape[1], out.shape[0], 6100.0)
    labels, components = label_components(grid, out)
    removed = 0
    cell_limit = max(64, int(out.size * 0.004))
    for component in components:
        cells = component.get("cells")
        if cells is None or not len(cells) or len(cells) > cell_limit:
            continue
        y_span = int(cells[:, 0].max() - cells[:, 0].min() + 1)
        x_span = int(cells[:, 1].max() - cells[:, 1].min() + 1)
        longest = max(y_span, x_span)
        average_thickness = len(cells) / max(float(longest), 1.0)
        # A component touching both longitude edges may be a real seam-
        # crossing island whose naive bounding box looks long and thin.
        crosses_seam = (cells[:, 1].min() == 0
                        and cells[:, 1].max() == out.shape[1] - 1)
        if (not crosses_seam and longest >= min_length
                and average_thickness <= 8.0):
            out[labels == component["id"]] = False
            removed += 1
    return out, removed


def apply_operations(source: Mapping[str, Any],
                     operations: Sequence[Mapping[str, Any]]
                     ) -> Dict[str, Any]:
    """Apply cleanup steps in order, reporting what each one did."""
    field = np.asarray(source["field"], dtype=float).copy()
    rgb = source.get("rgb")
    alpha = source.get("alpha")
    applied: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []

    for step in operations or []:
        name = str((step or {}).get("op") or "").strip().lower()
        if name not in OPERATIONS:
            rejected.append({"op": name or "(unnamed)",
                             "reason": "not a cleanup this workshop performs"})
            continue
        try:
            if name == "invert":
                span = float(field.max() - field.min())
                field = float(field.max()) - field + float(field.min()) \
                    if span > 0 else field
                applied.append({"op": name})
            elif name == "threshold":
                at = float(step.get("at", 0.5))
                field = np.where(field >= at, 1.0, 0.0)
                applied.append({"op": name, "at": at})
            elif name == "crop":
                top = max(0, int(step.get("top", 0)))
                left = max(0, int(step.get("left", 0)))
                bottom = min(field.shape[0], int(step.get(
                    "bottom", field.shape[0])))
                right = min(field.shape[1], int(step.get(
                    "right", field.shape[1])))
                if bottom - top < 2 or right - left < 2:
                    raise ValueError("the crop leaves nothing behind")
                field = field[top:bottom, left:right]
                if rgb is not None:
                    rgb = rgb[top:bottom, left:right]
                if alpha is not None:
                    alpha = alpha[top:bottom, left:right]
                applied.append({"op": name, "shape": list(field.shape)})
            elif name == "rotate":
                turns = int(step.get("quarter_turns", 1)) % 4
                field = np.rot90(field, turns)
                if rgb is not None:
                    rgb = np.rot90(rgb, turns)
                if alpha is not None:
                    alpha = np.rot90(alpha, turns)
                applied.append({"op": name, "quarter_turns": turns})
            elif name == "flip":
                axis = 0 if str(step.get("axis", "vertical")) == "vertical" else 1
                field = np.flip(field, axis=axis)
                if rgb is not None:
                    rgb = np.flip(rgb, axis=axis)
                if alpha is not None:
                    alpha = np.flip(alpha, axis=axis)
                applied.append({"op": name, "axis": int(axis)})
            elif name == "roll":
                # Moving the seam, which is what an author wants when their
                # map is centred on a different meridian from Atlas's.
                by = int(step.get("columns", 0))
                field = np.roll(field, by, axis=1)
                if rgb is not None:
                    rgb = np.roll(rgb, by, axis=1)
                if alpha is not None:
                    alpha = np.roll(alpha, by, axis=1)
                applied.append({"op": name, "columns": by})
            elif name == "smooth":
                radius = int(step.get("radius", 1))
                field = _blur(field, radius)
                applied.append({"op": name, "radius": radius})
            elif name == "remove_ink":
                if rgb is None:
                    raise ValueError(
                        "there is no colour to tell ink from ground")
                outcome = remove_ink(
                    rgb, field,
                    darkness=float(step.get("darkness", 0.28)),
                    saturation=float(step.get("saturation", 0.16)))
                field = outcome["field"]
                rgb = outcome.get("rgb", rgb)
                applied.append({"op": name,
                                "removed_share": outcome["removed_share"]})
            elif name == "despeckle":
                # Deferred: it works on the land mask, which only exists once
                # a sea level is chosen, so it runs during the preview.
                applied.append({"op": name,
                                "min_cells": int(step.get("min_cells", 6))})
        except (TypeError, ValueError) as exc:
            rejected.append({"op": name, "reason": str(exc)})

    return {"field": field, "rgb": rgb, "alpha": alpha, "applied": applied,
            "rejected": rejected}


# ---------------------------------------------------------------------------
# The preview
# ---------------------------------------------------------------------------

def _resize(field: np.ndarray, width: int, height: int) -> np.ndarray:
    image = Image.fromarray(np.asarray(field, dtype=np.float32), mode="F")
    return np.asarray(image.resize((width, height), Image.BILINEAR),
                      dtype=float)


def _resize_rgb(rgb: Optional[np.ndarray], width: int,
                height: int) -> Optional[np.ndarray]:
    if rgb is None:
        return None
    image = Image.fromarray(
        np.clip(np.asarray(rgb) * 255.0, 0, 255).astype(np.uint8), mode="RGB")
    return np.asarray(image.resize((width, height), Image.Resampling.BILINEAR),
                      dtype=float) / 255.0


def _border_connected(mask: np.ndarray) -> np.ndarray:
    """Keep candidate water connected to the map edge.

    Political regions can use exactly the same blue as the sea.  Their coast
    outline separates them spatially, while the actual ocean reaches the map
    edge.  That spatial fact is much more reliable than asking brightness to
    distinguish two intentionally similar inks.
    """
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    reached = np.zeros_like(mask)
    depth = max(1, min(height, width) // 80)
    ys, xs = np.nonzero(mask & (
        (np.arange(height)[:, None] < depth)
        | (np.arange(height)[:, None] >= height - depth)
        | (np.arange(width)[None, :] < depth)
        | (np.arange(width)[None, :] >= width - depth)))
    queue = deque()
    for y, x in zip(ys.tolist(), xs.tolist()):
        if not reached[y, x]:
            reached[y, x] = True
            queue.append((y, x))
    while queue:
        y, x = queue.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x),
                       (y, (x - 1) % width), (y, (x + 1) % width)):
            if 0 <= ny < height and mask[ny, nx] and not reached[ny, nx]:
                reached[ny, nx] = True
                queue.append((ny, nx))
    return reached


def _colour_map_land(rgb: np.ndarray, alpha: Optional[np.ndarray] = None,
                     ocean_sensitivity: float = 0.22
                     ) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Infer coastlines from a finished colour or political map.

    The sea palette is learned from colours that reach the map edge.  Blue
    families are preferred when present, but a sepia or monochrome map can
    still fall back to the dominant edge colours.  Only edge-connected
    candidates become ocean, which stops a blue political fill inside a dark
    coastline from turning into an inland sea.
    """
    rgb = np.asarray(rgb, dtype=float)
    height, width = rgb.shape[:2]
    sensitivity = min(0.60, max(0.05, float(ocean_sensitivity)))
    quantized = Image.fromarray(
        np.clip(rgb * 255.0, 0, 255).astype(np.uint8), mode="RGB").quantize(
            colors=24, method=Image.Quantize.MEDIANCUT,
            dither=Image.Dither.NONE)
    labels = np.asarray(quantized, dtype=np.int16)
    count = int(labels.max()) + 1
    palette = np.asarray(quantized.getpalette(), dtype=float).reshape(-1, 3)
    centres = palette[:count] / 255.0

    edge_depth = max(2, min(height, width) // 32)
    edge = np.zeros((height, width), dtype=bool)
    edge[:edge_depth, :] = edge[-edge_depth:, :] = True
    edge[:, :edge_depth] = edge[:, -edge_depth:] = True
    all_counts = np.bincount(labels.ravel(), minlength=count).astype(float)
    edge_counts = np.bincount(labels[edge].ravel(), minlength=count).astype(float)
    all_share = all_counts / max(float(all_counts.sum()), 1.0)
    edge_share = edge_counts / max(float(edge_counts.sum()), 1.0)

    blue = ((centres[:, 2] - centres[:, 0]) > 0.055) \
        & ((centres[:, 2] - centres[:, 1]) > 0.012) \
        & ((centres.max(axis=1) - centres.min(axis=1)) > 0.10)
    blue_at_edge = float(edge_share[blue].sum())
    selected = np.zeros(count, dtype=bool)
    used_blue_convention = blue_at_edge >= 0.08
    if used_blue_convention:
        # Include coastal bathymetric bands even when a particular shade does
        # not itself reach the outer image border.
        selected = blue & ((all_share >= 0.002) | (edge_share >= 0.002))
    else:
        # Non-blue maps need a cautious fallback. Prefer colours unusually
        # concentrated on the edge, then cover at most three quarters of it.
        affinity = edge_share / np.maximum(all_share, 1e-9)
        order = np.argsort(-(edge_share * np.minimum(affinity, 4.0)))
        covered = 0.0
        for index in order:
            if edge_share[index] < 0.01 or covered >= 0.72:
                break
            selected[index] = True
            covered += float(edge_share[index])

    if not selected.any():
        selected[int(np.argmax(edge_counts))] = True

    selected_centres = centres[selected]
    distance2 = np.min(np.sum(
        (rgb[..., None, :] - selected_centres[None, None, ...]) ** 2,
        axis=-1), axis=-1)
    close_to_ocean = distance2 <= sensitivity ** 2
    if used_blue_convention:
        # A loose hue guard keeps beige and green political fills out even if
        # their luminance lies close to a pale coastal-water band.
        hue_guard = (rgb[..., 2] - rgb[..., 0] > 0.015) \
            & (rgb[..., 2] - rgb[..., 1] > -0.025) \
            & ((rgb.max(axis=2) - rgb.min(axis=2)) > 0.08)
        candidate = close_to_ocean & hue_guard
    else:
        candidate = close_to_ocean
    if alpha is not None:
        candidate |= np.asarray(alpha) < 0.5

    # Rivers and decorative blue strokes run from land to sea. If they remain
    # in the candidate mask they become tunnels through which every blue map
    # symbol can join the ocean. A scale-aware binary opening removes those
    # narrow strokes, then restores the edge of broad water bodies.
    line_radius = max(1, int(round(min(height, width) / 480.0)))
    broad_water = _blur(candidate.astype(float), line_radius) > 0.999
    broad_water = _blur(broad_water.astype(float), line_radius) > 0.001
    water = _border_connected(broad_water)
    land = ~water
    diagnostics = {
        "method": "edge-connected ocean palette",
        "ocean_sensitivity": round(sensitivity, 3),
        "blue_water_convention": used_blue_convention,
        "blue_share_at_edge": round(blue_at_edge, 4),
        "ocean_palette_colours": int(selected.sum()),
        "line_cleanup_radius": line_radius,
        "edge_water_share": round(float(water[edge].mean()), 4),
    }
    return land, diagnostics


def _land_for_kind(cleaned: Mapping[str, Any], kind: str,
                   sea_level: float, ocean_sensitivity: float,
                   operations: Sequence[Mapping[str, Any]]
                   ) -> Tuple[np.ndarray, Dict[str, Any]]:
    if kind in ("colour-map", "hypsometric-map", "contour-map"):
        land, diagnostics = _colour_map_land(
            cleaned.get("rgb"), cleaned.get("alpha"), ocean_sensitivity)
        # Inversion happens to luminance in apply_operations. A colour map is
        # classified from RGB instead, so apply that author choice here.
        if any(str((step or {}).get("op") or "") == "invert"
               for step in operations or []):
            land = ~land
        return land, diagnostics
    if kind == "transparent-mask":
        alpha = cleaned.get("alpha")
        if alpha is None:
            raise ValueError(
                "A transparent-mask interpretation needs an image with alpha")
        land = np.asarray(alpha, dtype=float) >= 0.5
        if any(str((step or {}).get("op") or "") == "invert"
               for step in operations or []):
            land = ~land
        return land, {
            "method": "image transparency silhouette",
            "opaque_share": round(float(land.mean()), 4),
        }
    return _land_from(np.asarray(cleaned["field"], dtype=float),
                      kind, sea_level), {
        "method": ("brightness above sea level" if kind == "heightfield"
                   else "explicit land and water mask")}


def preview(source: Mapping[str, Any],
            operations: Sequence[Mapping[str, Any]] = (),
            *, kind: str = "", sea_level: float = 0.5,
            ocean_sensitivity: float = 0.22,
            width: int = PREVIEW_WIDTH,
            height: int = PREVIEW_HEIGHT) -> Dict[str, Any]:
    """What Atlas would read from this file, before it builds anything.

    Reports the coastline it infers and the drainage that would run on it, so
    an inverted image or a mistaken sea level is caught here rather than
    several minutes into a world.
    """
    detected = detect_kind(source)
    resolved_kind = kind if kind in (
        "heightfield", "land-water", "colour-map", "elevation-metres",
        "transparent-mask", "hypsometric-map", "contour-map") \
        else detected["kind"]

    cleaned = apply_operations(source, operations)
    cleaned = dict(cleaned)
    cleaned["field"] = _resize(cleaned["field"], width, height)
    cleaned["rgb"] = _resize_rgb(cleaned.get("rgb"), width, height)
    if cleaned.get("alpha") is not None:
        cleaned["alpha"] = _resize(cleaned["alpha"], width, height)

    before = {
        "field": _resize(np.asarray(source["field"], dtype=float),
                         width, height),
        "rgb": _resize_rgb(source.get("rgb"), width, height),
        "alpha": (_resize(source["alpha"], width, height)
                  if source.get("alpha") is not None else None),
    }
    before_land, _before_diagnostics = _land_for_kind(
        before, resolved_kind, sea_level, ocean_sensitivity, ())

    land, interpretation = _land_for_kind(
        cleaned, resolved_kind, sea_level, ocean_sensitivity, operations)
    despeckled = 0
    for step in operations or []:
        if str((step or {}).get("op") or "") == "despeckle":
            land, despeckled = _despeckle(
                land, max(1, int(step.get("min_cells", 6))))
            land, thin_removed = _remove_thin_land_artifacts(land)
            land, label_removed = _remove_label_marks(land)
            despeckled += thin_removed + label_removed

    # Drainage on the surface the author would actually get. A coastline that
    # routes no water is usually a coastline read the wrong way round.
    elevation_field = cleaned["field"]
    if resolved_kind == "hypsometric-map":
        elevation_field = _hypsometric_field(cleaned.get("rgb"), land)
    elevation = _elevation_from(elevation_field, resolved_kind,
                                sea_level, land)
    drainage = _drainage(elevation, land)

    return {
        "schema_version": SCHEMA_VERSION,
        "detected": detected,
        "using_kind": resolved_kind,
        "sea_level": round(float(sea_level), 4),
        "interpretation": interpretation,
        "shape": [height, width],
        "applied": cleaned["applied"],
        "rejected": cleaned["rejected"],
        "before": {
            "land_share": round(float(before_land.mean()), 4),
            "coastline_cells": int(_coast(before_land).sum()),
        },
        "after": {
            "land_share": round(float(land.mean()), 4),
            "coastline_cells": int(_coast(land).sum()),
            "specks_removed": despeckled,
            "landmasses": _landmass_count(land),
        },
        "drainage": drainage,
        "land_mask": land,
        "elevation": elevation,
        "note": ("This is what Atlas reads, not what it will build. Every "
                 "layer below the surface is re-simulated on it. The land "
                 "share and landmass count below are the two numbers worth "
                 "checking before you commit."),
    }


def _land_from(field: np.ndarray, kind: str, sea_level: float) -> np.ndarray:
    if kind == "elevation-metres":
        return field > 0.0
    return field > float(sea_level)


def _elevation_from(field: np.ndarray, kind: str, sea_level: float,
                    land: np.ndarray) -> np.ndarray:
    if kind == "elevation-metres":
        return np.asarray(field, dtype=float)
    if kind in ("land-water", "colour-map", "transparent-mask", "contour-map"):
        # A flat mask has no surface to route water over, so the preview
        # gives it a gentle slope inland. The real import borrows generated
        # relief instead; this is only enough to show a drainage pattern.
        from .sphere import Grid, jump_flood_distance
        grid = Grid(land.shape[1], land.shape[0], 6100.0)
        inland, _seed = jump_flood_distance(grid, ~land)
        offshore, _seed2 = jump_flood_distance(grid, land)
        return np.where(land, inland * 0.6, -offshore * 0.6)
    sea = float(sea_level)
    above = np.clip((field - sea) / max(1.0 - sea, 1e-6), 0.0, 1.0)
    below = np.clip((sea - field) / max(sea, 1e-6), 0.0, 1.0)
    return np.where(land, above * 6500.0, -below * 8000.0)


def _hypsometric_field(rgb: Optional[np.ndarray], land: np.ndarray, *,
                       smooth_radius: Optional[int] = None) -> np.ndarray:
    """Approximate a conventional physical-map colour ramp as 0..1 relief.

    Green is conventionally low, yellow and tan mid, brown high and near-white
    the highest. The ramp is read per pixel and then smoothed *over the land
    alone*, at a radius of a few percent of the sheet, because on a drawn map
    every stamped tree, hatch line and outline is darker or lighter than its
    surroundings: read raw, each one became a hill and the ground between two
    of them a hollow that hydrology filled with a lake. The sheet's own spread
    of tints is laid between the shore and the foothills; painted ranges rise
    above that from their class, not from their pixels. This is an
    approximation surfaced in the report, never a claim to recover the
    cartographer's DEM.
    """
    if rgb is None:
        raise ValueError("A hypsometric interpretation needs a colour image")
    colour = np.asarray(rgb, dtype=float)
    land = np.asarray(land, dtype=bool)
    red, green, blue = (colour[..., index] for index in range(3))
    warmth = np.clip(red - blue, 0.0, 1.0)
    brown = np.clip(red - green, 0.0, 1.0)
    pale = np.clip(colour.min(axis=2) - 0.72, 0.0, 0.28) / 0.28
    vegetation = np.clip(green - np.maximum(red, blue), 0.0, 1.0)
    ramp = warmth * 0.25 + brown * 0.38 + pale * 0.24 - vegetation * 0.10
    depth = np.clip(blue - red, 0.0, 1.0)

    height, width = land.shape
    radius = (int(smooth_radius) if smooth_radius is not None
              else max(2, min(height, width) // 40))

    def masked_blur(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
        weight = _blur(mask.astype(float), radius)
        total = _blur(np.where(mask, values, 0.0), radius)
        return np.where(weight > 1e-6, total / np.maximum(weight, 1e-6), 0.0)

    ramp_land = masked_blur(ramp, land)
    if land.any():
        low, high = np.percentile(ramp_land[land], [5, 98])
    else:
        low, high = 0.0, 1.0
    unit = np.clip((ramp_land - low) / max(float(high - low), 1e-6), 0.0, 1.0) ** 2
    land_height = HYPSOMETRIC_SHORE + unit * (HYPSOMETRIC_FOOTHILLS - HYPSOMETRIC_SHORE)
    ocean_depth = 0.30 - masked_blur(depth, ~land) * 0.18
    return np.where(land, np.clip(land_height, HYPSOMETRIC_SHORE, 1.0),
                    np.clip(ocean_depth, 0.02, 0.49))


def _coast(land: np.ndarray) -> np.ndarray:
    neighbours = (np.roll(land, 1, 0) & np.roll(land, -1, 0)
                  & np.roll(land, 1, 1) & np.roll(land, -1, 1))
    return land & ~neighbours


def _landmass_count(land: np.ndarray) -> int:
    from .analysis import label_components
    from .sphere import Grid
    grid = Grid(land.shape[1], land.shape[0], 6100.0)
    _labels, components = label_components(grid, land)
    return len(components)


def _drainage(elevation: np.ndarray, land: np.ndarray) -> Dict[str, Any]:
    """A cheap flow solution, to show the water this coastline would carry."""
    from .downscale import accumulate_flow, fill_depressions

    if not land.any():
        return {"available": False,
                "note": "There is no land, so there is nothing to drain."}
    rim = np.zeros(land.shape, dtype=bool)
    rim[0, :] = rim[-1, :] = True
    drains = (~land) | rim
    filled = fill_depressions(elevation, drains, max_passes=120)
    flow = accumulate_flow(filled, land, np.where(land, 1.0, 0.0))
    accumulation = flow["accumulation"]
    # An absolute threshold, in cells of catchment. A percentile made the
    # channel share come out at three per cent of land whatever the terrain,
    # because that is what a ninety-seventh percentile *is* — a number that
    # cannot discriminate is worse than no number.
    channels = land & (accumulation >= CHANNEL_MIN_CATCHMENT_CELLS)
    land_cells = max(int(land.sum()), 1)
    return {
        "available": True,
        "channel_cells": int(channels.sum()),
        "channel_share_of_land": round(float(channels.sum() / land_cells), 4),
        "largest_catchment_cells": int(accumulation[land].max()),
        "largest_catchment_share_of_land": round(
            float(accumulation[land].max() / land_cells), 4),
        "note": ("Drainage on the surface as read. Atlas cannot tell an "
                 "inverted heightfield from a correct one — both drain "
                 "perfectly well — so check the coastline below is the way "
                 "round you drew it."),
    }


# ---------------------------------------------------------------------------
# What is kept, and what is rebuilt
# ---------------------------------------------------------------------------

def intent_report(requested: Sequence[str],
                  source_kind: str = "image") -> Dict[str, Any]:
    """Which of the author's intentions this file can actually carry.

    Asked to preserve names or borders from a PNG, Atlas must say that the
    file does not contain them rather than accepting the request and
    generating its own.
    """
    honoured, unavailable, unknown = [], [], []
    for name in requested or []:
        key = str(name).strip().lower()
        spec = INTENTS.get(key)
        if spec is None:
            unknown.append(key)
        elif spec["from_image"] or source_kind == "elevation-metres":
            honoured.append({"intent": key, "label": spec["label"],
                             "note": spec["note"]})
        else:
            unavailable.append({"intent": key, "label": spec["label"],
                                "note": spec["note"]})
    return {
        "honoured": honoured,
        "unavailable": unavailable,
        "unknown": unknown,
        "note": ("An image holds a surface and a coastline. Anything else "
                 "you want carried across needs a structured export, which "
                 "the interoperability adapters will read."),
    }


def rebuild_plan(source_kind: str = "image") -> Dict[str, Any]:
    """Exactly what Atlas keeps from the file and what it re-simulates."""
    kept = ["The coastline you supplied"]
    if source_kind == "elevation-metres":
        kept.append("Your elevations, in metres")
    elif source_kind in ("heightfield", "hypsometric-map"):
        kept.append("Your surface, mapped onto Atlas's height range")
    else:
        kept.append("Nothing else — a flat mask has no surface, so relief is "
                    "borrowed from a generated world inside your coastline")
    return {
        "kept": kept,
        "rebuilt": [{"stage": stage, "detail": detail}
                    for stage, detail in REBUILT_LAYERS],
        "note": ("Everything in the second list is solved on your terrain "
                 "rather than carried over. That is the point of importing "
                 "into Atlas rather than drawing on top of it."),
    }


COLOUR_KINDS = ("colour-map", "hypsometric-map", "contour-map")
#: The classes are read at one size for the workshop table and for the
#: sidecar generation honours, so the row an author corrects is the row the
#: world gets. It is about a simulation grid's width: finer buys nothing the
#: grid can carry, coarser blurs a stamped forest into its neighbours.
READING_WIDTH = 1024


def _reading_shape(shape) -> Tuple[int, int]:
    height, width = int(shape[0]), int(shape[1])
    if width <= READING_WIDTH:
        return height, width
    return max(1, int(round(height * READING_WIDTH / width))), READING_WIDTH


def _confirmed_land(cleaned: Mapping[str, Any], resolved: str, sea_level: float,
                    ocean_sensitivity: float,
                    operations: Sequence[Mapping[str, Any]]
                    ) -> Tuple[np.ndarray, Dict[str, Any], int]:
    """The land mask the author confirms: the kind's reading plus despeckling."""
    land, interpretation = _land_for_kind(
        cleaned, resolved, sea_level, ocean_sensitivity, operations)
    specks_removed = 0
    for step in operations or []:
        if str((step or {}).get("op") or "") == "despeckle":
            land, specks_removed = _despeckle(
                land, max(1, int(step.get("min_cells", 6))))
            land, thin_removed = _remove_thin_land_artifacts(land)
            land, label_removed = _remove_label_marks(land)
            specks_removed += thin_removed + label_removed
    return land, interpretation, specks_removed
#: Where a hypsometric sheet's land sits in the prepared 0..1 surface: just
#: above the sea-level half for the lowest tint, the foothills for the highest.
#: With the default 6,500 m ceiling that is roughly 65 m to 1,800 m, and the
#: square in between keeps most land low; painted ranges rise beyond it by class.
HYPSOMETRIC_SHORE = 0.505
HYPSOMETRIC_FOOTHILLS = 0.64


def read_map_meaning(cleaned: Mapping[str, Any], land: np.ndarray,
                     kind: str,
                     legend: Optional[Sequence[Mapping[str, Any]]] = None
                     ) -> Dict[str, Any]:
    """What the colours say beyond the coastline, for a colour kind.

    A greyscale height, a numeric grid or a silhouette carries no classes,
    and says so rather than inventing them.
    """
    from . import map_reading
    rgb = cleaned.get("rgb")
    if kind not in COLOUR_KINDS or rgb is None:
        return {
            "schema_version": map_reading.SCHEMA_VERSION,
            "readable": False,
            "clusters": [],
            "classes": {},
            "land_classes": [],
            "legend": [],
            "reason": ("Only a coloured map carries forests, deserts, ice and "
                       "mountains as colours; this file is read for its "
                       "coastline" + (" and elevation" if kind in (
                           "heightfield", "elevation-metres") else "") + "."),
            "summary": "No classes read: not a colour map.",
        }
    height, width = _reading_shape(np.asarray(land).shape)
    rgb = _resize_rgb(rgb, width, height)
    land = _resize(np.asarray(land, dtype=float), width, height) >= 0.5
    reading = map_reading.read_classes(rgb, land, legend=legend)
    report = map_reading.json_safe(reading)
    report["summary"] = map_reading.describe(reading)
    report["overlay_data_url"] = map_reading.overlay_png_data_url(
        reading["class_index"])
    report["reading_shape"] = [int(height), int(width)]
    report["_class_index"] = reading["class_index"]
    return report


def suggest_world_extent(land: np.ndarray, interpretation: Optional[Mapping[str, Any]] = None
                         ) -> Dict[str, Any]:
    """Does this sheet look like a whole planet, or a region of one?

    A map whose land never reaches the edge of the picture, with water all
    round it, is a region: its author drew one continent, not a globe, and
    stretching it across a sphere puts its north coast at the pole. Land
    that runs off the edge is the sign of a whole-world sheet whose
    continents continue round the back. The author is told the reason and
    can choose either way.
    """
    land = np.asarray(land, dtype=bool)
    height, width = land.shape
    depth = max(1, min(height, width) // 40)
    edge = np.zeros(land.shape, dtype=bool)
    edge[:depth, :] = edge[-depth:, :] = True
    edge[:, :depth] = edge[:, -depth:] = True
    edge_land = float(land[edge].mean()) if edge.any() else 0.0
    land_share = float(land.mean())
    rows = np.nonzero(land.any(axis=1))[0]
    cols = np.nonzero(land.any(axis=0))[0]
    if not len(rows):
        return {"suggested": "planet", "edge_land_share": 0.0, "land_share": 0.0,
                "reason": "No land was read, so the sheet is taken as a whole planet."}
    extent_share = ((rows[-1] - rows[0] + 1) / height) * ((cols[-1] - cols[0] + 1) / width)
    if edge_land < 0.02 and extent_share < 0.9:
        return {
            "suggested": "region", "edge_land_share": round(edge_land, 4),
            "land_share": round(land_share, 4),
            "reason": ("The land sits inside the picture with water all round it: "
                       "this reads as one region of a larger planet. Atlas can "
                       "generate the rest of the world around it."),
        }
    return {
        "suggested": "planet", "edge_land_share": round(edge_land, 4),
        "land_share": round(land_share, 4),
        "reason": ("Land runs to the edge of the picture, as a whole-world sheet's "
                   "continents do when they continue round the back."),
    }


def inspect(data: bytes, filename: str = "",
            operations: Sequence[Mapping[str, Any]] = (),
            *, kind: str = "", sea_level: float = 0.5,
            ocean_sensitivity: float = 0.22,
            intents: Sequence[str] = (),
            legend: Optional[Sequence[Mapping[str, Any]]] = None,
            max_source_bytes: int = MAX_SOURCE_BYTES,
            drawn: bool = False,
            painted_classes: Sequence[str] = ()) -> Dict[str, Any]:
    """The whole bench in one call: read, clean, preview, and be honest.

    Returns nothing but JSON-safe values — the rasters stay here, because a
    preview is judged by its numbers and its rendered image, not by shipping
    a megabyte of floats to a browser.
    """
    source = read_source(
        data, filename, max_source_bytes=max_source_bytes)
    result = preview(source, operations, kind=kind, sea_level=sea_level,
                     ocean_sensitivity=ocean_sensitivity)
    resolved = result["using_kind"]
    land = result.pop("land_mask")
    elevation = result.pop("elevation")
    result["intents"] = intent_report(intents, resolved)
    result["plan"] = rebuild_plan(resolved)
    result["world_extent"] = suggest_world_extent(land, result.get("interpretation"))
    result["source"] = {"filename": str(filename or ""),
                        "shape": source["shape"],
                        "working_shape": source.get("working_shape",
                                                    source["shape"]),
                        "units": source["units"]}
    result["_land"] = land
    result["_elevation"] = elevation
    result["preview_data_url"] = render_preview_data_url(result)
    # The coastline as a plain mask, so the trace viewer can start from it.
    result["land_mask_data_url"] = render_mask_data_url(land)
    # The map's meaning, read from the cleaned colours and the confirmed
    # coastline at the reading size -- the same reading generation gets.
    cleaned = apply_operations(source, operations)
    if resolved in COLOUR_KINDS and cleaned.get("rgb") is not None:
        confirmed, _interpretation, _specks = _confirmed_land(
            cleaned, resolved, sea_level, ocean_sensitivity, operations)
    else:
        confirmed = land
    reading = read_map_meaning(cleaned, confirmed, resolved, legend)
    reading.pop("_class_index", None)
    result["reading"] = reading
    # What the map cannot say, asked as questions whose answers are plain
    # settings; a drawing's painted cover counts like a colour map's classes.
    from .import_interview import build_interview
    result["interview"] = build_interview(
        resolved, reading, drawn=bool(drawn),
        painted_classes=[str(c) for c in painted_classes or ()
                         if isinstance(c, str)])
    return result


def _preview_image(result: Mapping[str, Any]) -> Image.Image:
    land = np.asarray(result["_land"], dtype=bool)
    elevation = np.asarray(result["_elevation"], dtype=float)
    if land.any():
        high = float(np.percentile(elevation[land], 98))
        low = float(np.percentile(elevation[land], 2))
    else:
        high, low = 1.0, 0.0
    ramp = np.clip((elevation - low) / max(high - low, 1.0), 0.0, 1.0)
    rgb = np.stack([90 + 150 * ramp, 120 + 110 * ramp, 80 + 80 * ramp], axis=-1)
    sea = np.array([28.0, 62.0, 104.0])
    rgb = np.where(land[..., None], rgb, sea)
    rgb[_coast(land)] = np.array([250.0, 240.0, 210.0])
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))


def render_preview(result: Mapping[str, Any], out_path: str) -> str:
    """A plate of the inferred coastline, for the author to look at."""
    _preview_image(result).save(out_path)
    return out_path


def render_mask_data_url(land: np.ndarray) -> str:
    """The land mask as a 1-bit PNG data URL: white land, black water.

    Small even at full working size, and exact: the trace viewer's Auto
    trace turns it into editable outlines with no guessing from colours.
    """
    mask = np.asarray(land, dtype=bool)
    image = Image.fromarray((mask.astype(np.uint8) * 255), mode="L").convert("1")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def render_preview_data_url(result: Mapping[str, Any]) -> str:
    """Browser-ready preview without writing an author upload to disk."""
    buffer = io.BytesIO()
    # A palette PNG keeps this response small even for a detailed coastline.
    _preview_image(result).save(buffer, format="PNG", optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _place_on_world_canvas(array: np.ndarray, coverage_fraction: float,
                           *, categorical: bool = False,
                           centre_latitude: float = 0.0
                           ) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """Place one regional source on a 2:1 global canvas with a coverage mask.

    The source is centred on the meridian and on ``centre_latitude``, kept
    whole inside the canvas: an author who drew a northern kingdom can put
    it in the north without its top row becoming the pole.
    """
    source = np.asarray(array)
    canvas_height, canvas_width = 512, 1024
    fraction = float(np.clip(coverage_fraction, 0.20, 0.90))
    target_width = max(32, int(round(canvas_width * fraction)))
    target_height = max(16, int(round(
        target_width * source.shape[0] / max(source.shape[1], 1))))
    maximum_height = int(round(canvas_height * 0.86))
    if target_height > maximum_height:
        scale = maximum_height / target_height
        target_height = maximum_height
        target_width = max(32, int(round(target_width * scale)))
    mode = "L" if categorical else "F"
    values = source.astype(np.uint8) * 255 if categorical \
        else source.astype(np.float32)
    resized = Image.fromarray(values, mode=mode).resize(
        (target_width, target_height),
        Image.Resampling.NEAREST if categorical else Image.Resampling.BILINEAR)
    resized_array = np.asarray(resized)
    if categorical:
        resized_array = resized_array >= 128
        canvas = np.zeros((canvas_height, canvas_width), dtype=bool)
    else:
        canvas = np.zeros((canvas_height, canvas_width), dtype=np.float32)
    latitude = float(np.clip(float(centre_latitude or 0.0), -80.0, 80.0))
    centre_row = (90.0 - latitude) / 180.0 * canvas_height
    top = int(round(centre_row - target_height / 2.0))
    top = max(0, min(canvas_height - target_height, top))
    left = (canvas_width - target_width) // 2
    canvas[top:top + target_height, left:left + target_width] = resized_array
    coverage = np.zeros((canvas_height, canvas_width), dtype=bool)
    coverage[top:top + target_height, left:left + target_width] = True
    return canvas, coverage, {
        "requested_longitude_fraction": round(fraction, 3),
        "centre_latitude": round(latitude, 2),
        "placed_latitudes": [round(90.0 - (top + target_height) / canvas_height * 180.0, 2),
                             round(90.0 - top / canvas_height * 180.0, 2)],
        "canvas_shape": [canvas_height, canvas_width],
        "placed_shape": [target_height, target_width],
        "placed_bounds_pixels": [top, left, top + target_height,
                                  left + target_width],
        "imported_canvas_share": round(float(coverage.mean()), 4),
    }


def prepare_generation(data: bytes, filename: str = "",
                       operations: Sequence[Mapping[str, Any]] = (),
                       *, kind: str = "", sea_level: float = 0.5,
                       ocean_sensitivity: float = 0.22,
                       max_source_bytes: int = MAX_SOURCE_BYTES,
                       complete_world: bool = False,
                       coverage_fraction: float = 0.68,
                       centre_latitude: float = 0.0,
                       legend: Optional[Sequence[Mapping[str, Any]]] = None,
                       answers: Optional[Mapping[str, str]] = None,
                       drawn: bool = False,
                       painted_classes: Sequence[str] = ()
                       ) -> Dict[str, Any]:
    """Turn the confirmed preview into the exact foundation generation uses.

    This closes the most important workshop bug: its controls used to change
    the diagnostic numbers but generation still received the untouched source
    image.  The prepared mask or heightfield is now the single hand-off point,
    so the coastline the author confirms is the coastline the solver gets.
    """
    source = read_source(
        data, filename, max_source_bytes=max_source_bytes)
    detected = detect_kind(source)
    resolved = kind if kind in (
        "heightfield", "land-water", "colour-map", "elevation-metres",
        "transparent-mask", "hypsometric-map", "contour-map") \
        else detected["kind"]
    if resolved in ("colour-map", "hypsometric-map", "contour-map") \
            and source.get("rgb") is None:
        raise ValueError(f"A {resolved} interpretation needs a colour image")
    cleaned = apply_operations(source, operations)
    land, interpretation, specks_removed = _confirmed_land(
        cleaned, resolved, sea_level, ocean_sensitivity, operations)

    land_share = float(land.mean())
    if land_share < 0.005 or land_share > 0.995:
        raise ValueError(
            f"The confirmed import reads as {land_share:.1%} land. Adjust the "
            "interpretation until the preview contains both land and water.")

    # The map's meaning at working resolution, kept as provenance and, for
    # colour maps, as the class raster generation will honour.
    reading = read_map_meaning(cleaned, land, resolved, legend)
    class_index = reading.pop("_class_index", None)
    reading.pop("overlay_data_url", None)
    # The interview's answers, resolved against the questions this map was
    # actually asked, so the record says what was chosen and what was left.
    from .import_interview import build_interview, resolve_answers
    interview = resolve_answers(answers or {}, build_interview(
        resolved, reading, drawn=bool(drawn),
        painted_classes=[str(c) for c in painted_classes or ()
                         if isinstance(c, str)]))

    output = io.BytesIO()
    completion = None
    if resolved in ("land-water", "colour-map", "transparent-mask",
                    "contour-map"):
        coverage = None
        if complete_world:
            land, coverage, completion = _place_on_world_canvas(
                land, coverage_fraction, categorical=True,
                centre_latitude=centre_latitude)
        pixels = np.empty((*land.shape, 3), dtype=np.uint8)
        pixels[~land] = (24, 72, 156)
        pixels[land] = (255, 255, 255)
        if coverage is not None:
            pixels = np.dstack((pixels, coverage.astype(np.uint8) * 255))
            image_mode = "RGBA"
        else:
            image_mode = "RGB"
        Image.fromarray(pixels, mode=image_mode).save(
            output, format="PNG", optimize=True)
        extension = ".png"
        terrain_mode = "land-water"
        prepared_sea_level = 0.5
    elif resolved == "elevation-metres":
        field = np.asarray(cleaned["field"], dtype=np.float32)
        if complete_world:
            field, coverage, completion = _place_on_world_canvas(
                field, coverage_fraction, centre_latitude=centre_latitude)
            np.savez_compressed(
                output, elevation=field,
                coverage=coverage.astype(np.uint8))
            extension = ".npz"
        else:
            np.save(output, field)
            extension = ".npy"
        terrain_mode = "auto"
        prepared_sea_level = sea_level
    else:
        field = (_hypsometric_field(cleaned.get("rgb"), land)
                 if resolved == "hypsometric-map" else
                 np.clip(np.asarray(cleaned["field"], dtype=float), 0.0, 1.0))
        coverage = None
        if complete_world:
            field, coverage, completion = _place_on_world_canvas(
                field, coverage_fraction, centre_latitude=centre_latitude)
        pixels = np.rint(field * 255.0).astype(np.uint8)
        if coverage is not None:
            pixels = np.dstack((pixels, pixels, pixels,
                                coverage.astype(np.uint8) * 255))
            image_mode = "RGBA"
        else:
            image_mode = "L"
        Image.fromarray(pixels, mode=image_mode).save(
            output, format="PNG", optimize=True)
        extension = ".png"
        terrain_mode = "heightfield"
        prepared_sea_level = sea_level

    if class_index is not None and complete_world and completion:
        # The class raster is placed exactly where the land was placed;
        # outside the import there is no reading.
        from .map_intent import NO_READING
        canvas_h, canvas_w = completion["canvas_shape"]
        top, left, bottom, right = completion["placed_bounds_pixels"]
        placed = np.asarray(Image.fromarray(
            np.asarray(class_index, dtype=np.uint8), mode="L").resize(
                (right - left, bottom - top), Image.Resampling.NEAREST))
        canvas_classes = np.full((canvas_h, canvas_w), NO_READING, dtype=np.uint8)
        canvas_classes[top:bottom, left:right] = placed
        class_index = canvas_classes

    return {
        "data": output.getvalue(),
        "extension": extension,
        "terrain_image_mode": terrain_mode,
        "terrain_sea_level_fraction": float(prepared_sea_level),
        "class_index": class_index,
        "report": {
            "reading": reading,
            "schema_version": SCHEMA_VERSION,
            "source_filename": str(filename or ""),
            "source_shape": source["shape"],
            "working_shape": [int(v) for v in land.shape],
            "detected": detected,
            "using_kind": resolved,
            "sea_level": round(float(sea_level), 4),
            "interpretation": interpretation,
            "operations": cleaned["applied"],
            "rejected_operations": cleaned["rejected"],
            "specks_removed": int(specks_removed),
            "realized_land_fraction": round(land_share, 6),
            "interview": interview,
            "world_completion": {
                "enabled": bool(complete_world),
                **(completion or {}),
                "outside_import": (
                    "Generated tectonic terrain supplies all cells outside "
                    "the placed source; the confirmed source is unchanged "
                    "inside its coverage."
                    if complete_world else
                    "The confirmed source covers the complete planet."),
            },
            "note": ("This prepared foundation is the exact mask or surface "
                     "used by generation. The untouched upload is archived "
                     "beside it for recovery."),
        },
    }


def json_safe(result: Mapping[str, Any]) -> Dict[str, Any]:
    """The reportable part, with the rasters left behind."""
    return {key: value for key, value in result.items()
            if not key.startswith("_")}

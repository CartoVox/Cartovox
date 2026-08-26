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

#: Largest source accepted, matching the upload limit the client enforces.
MAX_SOURCE_BYTES = 24 * 1024 * 1024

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

def read_source(data: bytes, filename: str = "") -> Dict[str, Any]:
    """Decode an uploaded file into a normalised working field.

    Returns the field scaled to 0..1 for images, or metres for numeric data,
    with enough about the original to describe it honestly.
    """
    if not data:
        raise ValueError("No file was supplied")
    if len(data) > MAX_SOURCE_BYTES:
        raise ValueError(
            f"That file is larger than the {MAX_SOURCE_BYTES // (1024*1024)} "
            "MB limit")

    extension = os.path.splitext(str(filename or ""))[1].lower()
    if extension == ".npy":
        try:
            array = np.load(io.BytesIO(data), allow_pickle=False)
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not read that .npy file: {exc}") from exc
        array = np.asarray(array, dtype=float)
        if array.ndim != 2:
            raise ValueError("A .npy heightfield must be two-dimensional")
        if not np.isfinite(array).all():
            raise ValueError("A .npy heightfield must be finite throughout")
        return {"kind": "elevation-metres", "field": array, "rgb": None,
                "shape": [int(v) for v in array.shape],
                "units": "metres"}

    try:
        with Image.open(io.BytesIO(data)) as image:
            shape = [int(image.height), int(image.width)]
            rgb = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    except (OSError, ValueError) as exc:
        raise ValueError(f"Could not read that image: {exc}") from exc

    luminance = (rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587
                 + rgb[..., 2] * 0.114).astype(float)
    return {"kind": "image", "field": luminance, "rgb": rgb, "shape": shape,
            "units": "0 to 1"}


def detect_kind(source: Mapping[str, Any]) -> Dict[str, Any]:
    """Say what this source looks like, and why.

    A silent guess is the thing that goes wrong. An inverted heightfield and
    a land-water mask look nothing alike once measured, so the measurement is
    reported alongside the verdict and the author can override it.
    """
    if source["kind"] == "elevation-metres":
        field = source["field"]
        return {
            "kind": "elevation-metres",
            "confidence": 1.0,
            "reason": "A numeric array, read as metres.",
            "range": [round(float(field.min()), 1), round(float(field.max()), 1)],
        }

    rgb = source["rgb"]
    field = source["field"]
    saturation = float(np.mean(rgb.max(axis=2) - rgb.min(axis=2)))
    blue_water = float(np.mean(((rgb[..., 2] - rgb[..., 0]) > 0.12)
                               & ((rgb[..., 2] - rgb[..., 1]) > 0.02)))
    whiteness = float(np.mean(
        ((rgb.max(axis=2) - rgb.min(axis=2)) < 0.13) & (field > 0.72)))
    histogram, _edges = np.histogram(field, bins=32, range=(0.0, 1.0))
    share = histogram / max(histogram.sum(), 1)
    # A drawn map lives in a few flat colours; a heightfield is continuous.
    peaks = int((share > 0.08).sum())

    if saturation > 0.12 and blue_water > 0.02:
        confidence = min(1.0, 0.55 + blue_water * 2.0 + saturation)
        return {
            "kind": "land-water",
            "confidence": round(confidence, 3),
            "reason": (f"Coloured, with {blue_water * 100:.0f}% of it reading "
                       "as water. Treated as a land and water mask."),
            "saturation": round(saturation, 3),
            "blue_water_share": round(blue_water, 4),
            "white_share": round(whiteness, 4),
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
        return {"field": field, "removed_share": 0.0, "mask": ink}

    # Fill from the surroundings: repeated blur of the un-inked field, kept
    # only where the ink was. Cheap, and it borrows the local colour rather
    # than inventing a value.
    filled = np.where(ink, np.nan, field)
    working = np.where(ink, float(np.nanmedian(filled)), field)
    for _ in range(6):
        smoothed = _blur(working, 2)
        working = np.where(ink, smoothed, field)
    return {"field": working, "removed_share": round(share, 5), "mask": ink}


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


def apply_operations(source: Mapping[str, Any],
                     operations: Sequence[Mapping[str, Any]]
                     ) -> Dict[str, Any]:
    """Apply cleanup steps in order, reporting what each one did."""
    field = np.asarray(source["field"], dtype=float).copy()
    rgb = source.get("rgb")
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
                applied.append({"op": name, "shape": list(field.shape)})
            elif name == "rotate":
                turns = int(step.get("quarter_turns", 1)) % 4
                field = np.rot90(field, turns)
                if rgb is not None:
                    rgb = np.rot90(rgb, turns)
                applied.append({"op": name, "quarter_turns": turns})
            elif name == "flip":
                axis = 0 if str(step.get("axis", "vertical")) == "vertical" else 1
                field = np.flip(field, axis=axis)
                if rgb is not None:
                    rgb = np.flip(rgb, axis=axis)
                applied.append({"op": name, "axis": int(axis)})
            elif name == "roll":
                # Moving the seam, which is what an author wants when their
                # map is centred on a different meridian from Atlas's.
                by = int(step.get("columns", 0))
                field = np.roll(field, by, axis=1)
                if rgb is not None:
                    rgb = np.roll(rgb, by, axis=1)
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
                applied.append({"op": name,
                                "removed_share": outcome["removed_share"]})
            elif name == "despeckle":
                # Deferred: it works on the land mask, which only exists once
                # a sea level is chosen, so it runs during the preview.
                applied.append({"op": name,
                                "min_cells": int(step.get("min_cells", 6))})
        except (TypeError, ValueError) as exc:
            rejected.append({"op": name, "reason": str(exc)})

    return {"field": field, "rgb": rgb, "applied": applied,
            "rejected": rejected}


# ---------------------------------------------------------------------------
# The preview
# ---------------------------------------------------------------------------

def _resize(field: np.ndarray, width: int, height: int) -> np.ndarray:
    image = Image.fromarray(np.asarray(field, dtype=np.float32), mode="F")
    return np.asarray(image.resize((width, height), Image.BILINEAR),
                      dtype=float)


def preview(source: Mapping[str, Any],
            operations: Sequence[Mapping[str, Any]] = (),
            *, kind: str = "", sea_level: float = 0.5,
            width: int = PREVIEW_WIDTH,
            height: int = PREVIEW_HEIGHT) -> Dict[str, Any]:
    """What Atlas would read from this file, before it builds anything.

    Reports the coastline it infers and the drainage that would run on it, so
    an inverted image or a mistaken sea level is caught here rather than
    several minutes into a world.
    """
    detected = detect_kind(source)
    resolved_kind = kind if kind in ("heightfield", "land-water",
                                     "elevation-metres") else detected["kind"]

    cleaned = apply_operations(source, operations)
    field = _resize(cleaned["field"], width, height)

    before_field = _resize(np.asarray(source["field"], dtype=float),
                           width, height)
    before_land = _land_from(before_field, resolved_kind, sea_level)

    land = _land_from(field, resolved_kind, sea_level)
    despeckled = 0
    for step in operations or []:
        if str((step or {}).get("op") or "") == "despeckle":
            land, despeckled = _despeckle(
                land, max(1, int(step.get("min_cells", 6))))

    # Drainage on the surface the author would actually get. A coastline that
    # routes no water is usually a coastline read the wrong way round.
    elevation = _elevation_from(field, resolved_kind, sea_level, land)
    drainage = _drainage(elevation, land)

    return {
        "schema_version": SCHEMA_VERSION,
        "detected": detected,
        "using_kind": resolved_kind,
        "sea_level": round(float(sea_level), 4),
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
    if kind == "land-water":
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
    elif source_kind == "heightfield":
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


def inspect(data: bytes, filename: str = "",
            operations: Sequence[Mapping[str, Any]] = (),
            *, kind: str = "", sea_level: float = 0.5,
            intents: Sequence[str] = ()) -> Dict[str, Any]:
    """The whole bench in one call: read, clean, preview, and be honest.

    Returns nothing but JSON-safe values — the rasters stay here, because a
    preview is judged by its numbers and its rendered image, not by shipping
    a megabyte of floats to a browser.
    """
    source = read_source(data, filename)
    result = preview(source, operations, kind=kind, sea_level=sea_level)
    resolved = result["using_kind"]
    land = result.pop("land_mask")
    elevation = result.pop("elevation")
    result["intents"] = intent_report(intents, resolved)
    result["plan"] = rebuild_plan(resolved)
    result["source"] = {"filename": str(filename or ""),
                        "shape": source["shape"], "units": source["units"]}
    result["_land"] = land
    result["_elevation"] = elevation
    return result


def render_preview(result: Mapping[str, Any], out_path: str) -> str:
    """A plate of the inferred coastline, for the author to look at."""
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
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).save(out_path)
    return out_path


def json_safe(result: Mapping[str, Any]) -> Dict[str, Any]:
    """The reportable part, with the rasters left behind."""
    return {key: value for key, value in result.items()
            if not key.startswith("_")}

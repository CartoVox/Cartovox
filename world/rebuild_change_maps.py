"""Bounded, change-preserving maps of completed rebuild differences."""
from __future__ import annotations

import base64
import io
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFont

MAX_WIDTH, MAX_HEIGHT = 960, 480
OCEAN = "#223042"
LAND = "#616b76"
INCREASE = "#f4b45f"
DECREASE = "#63c8ee"
MIXED = "#d98aff"
PROTECTED = "#f2efe6"


def _pool(mask, height, width):
    """Every source cell belongs to one bin; an isolated change cannot vanish."""
    rows = np.arange(height) * mask.shape[0] // height
    cols = np.arange(width) * mask.shape[1] // width
    return np.logical_or.reduceat(np.logical_or.reduceat(mask, rows, axis=0), cols, axis=1)


def _outline(mask):
    """Cells of a mask that touch a cell outside it (east-west wrapping)."""
    inside = mask.copy()
    inside[1:-1] &= mask[:-2] & mask[2:]
    inside &= np.roll(mask, 1, axis=1) & np.roll(mask, -1, axis=1)
    return mask & ~inside


def change_map(before, after, land, *, key, label, unit, tolerance, protected=None, outline=None):
    source_height, source_width = before.shape
    scale = max(1, source_width / MAX_WIDTH, source_height / MAX_HEIGHT)
    width, height = math.ceil(source_width / scale), math.ceil(source_height / scale)
    delta = after.astype(float) - before.astype(float)
    increase, decrease = delta > tolerance, delta < -tolerance
    source_cells = before.size
    if outline is not None:
        increase &= outline
        decrease &= outline
        land = land & outline
        source_cells = int(outline.sum())
    changed = increase | decrease
    if key == "biome_id":
        increase, decrease = changed, np.zeros_like(changed)
        positive, negative = "Different biome", None
    elif key == "land":
        positive, negative = "Became land", "Became sea"
    elif key in {"is_river", "lake"}:
        noun = "river" if key == "is_river" else "lake"
        positive, negative = f"Added {noun} cells", f"Removed {noun} cells"
    else:
        positive, negative = "Increase", "Decrease"
    up, down = _pool(increase, height, width), _pool(decrease, height, width)
    pixels = np.empty((height, width, 3), dtype=np.uint8)
    def rgb(color): return tuple(bytes.fromhex(color[1:]))
    pixels[:] = rgb(OCEAN)
    pixels[_pool(land, height, width)] = rgb(LAND)
    pixels[up] = rgb(INCREASE); pixels[down] = rgb(DECREASE)
    pixels[up & down] = rgb(MIXED)
    inside = None
    if protected is not None and protected.shape == changed.shape and protected.any():
        # The boundary is drawn over the change colours: it is the reference
        # line the author compares against.
        pixels[_outline(_pool(protected, height, width))] = rgb(PROTECTED)
        inside = int((changed & protected).sum())
    legend = [{"color": INCREASE, "label": positive, "cells": int(increase.sum())}]
    if negative:
        legend.extend([{"color": DECREASE, "label": negative, "cells": int(decrease.sum())},
                       {"color": MIXED, "label": "Both directions in one preview pixel"}])
    if inside is not None:
        legend.append({"color": PROTECTED, "label": f"Edge of protected ground ({inside:,} changed cells inside it)",
                       "cells": int(protected.sum())})
    if outline is not None:
        from .flat_world import VOID_RGB
        pixels[~_pool(outline, height, width)] = VOID_RGB
        legend.append({"color": "#%02x%02x%02x" % VOID_RGB, "label": "Outside the sheet"})
    legend.extend([{"color": LAND, "label": "No measured change / original land"},
                   {"color": OCEAN, "label": "No measured change / original sea"}])
    note = (f"Saved grid {source_width} × {source_height}; preview {width} × {height}. "
            "Each preview pixel marks any changed cell it contains; colored area can overstate the affected area. "
            "Counts use the original grid, not surface area. Colors show direction, not magnitude.")
    if not unit:
        note = note.replace("Colors show direction, not magnitude.", "Colors show changed classifications, not severity.")
    # The screen keeps labels at normal text size; the download includes its legend.
    canvas_width = max(640, width)
    display_scale = min(canvas_width / width, MAX_HEIGHT / height)
    map_width, map_height = round(width * display_scale), round(height * display_scale)
    image = Image.new("RGB", (canvas_width, map_height + (322 if outline is not None else 300)), "#15202e")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.load_default(size=15)
    except TypeError:  # Pillow 10.0, still supported by requirements.txt.
        font = ImageFont.load_default()
    draw.text((16, 12), f"Completed rebuild - {label}", font=font, fill="white")
    count = int(changed.sum())
    draw.text((16, 36), f"{count:,} of {source_cells:,} cells changed ({100 * count / source_cells:.2f}%)", font=font, fill="white")
    frame = "North at top | Flat sheet grid" if outline is not None else "North at top | West -180° to east +180° | Latitude / longitude grid"
    draw.text((16, 59), frame, font=font, fill="white")
    image.paste(Image.fromarray(pixels).resize((map_width, map_height), Image.Resampling.NEAREST),
                ((canvas_width - map_width) // 2, 84))
    y = map_height + 96
    for entry in legend:
        draw.rectangle((16, y + 2, 28, y + 14), fill=entry["color"])
        text = entry["label"] + (f" - {entry['cells']:,} source cells" if "cells" in entry else "")
        draw.text((38, y), text, font=font, fill="white"); y += 22
    detail = f"Tolerance: {tolerance} {unit}" if unit else "Classification differences counted exactly"
    draw.text((16, y + 4), detail, font=font, fill="white")
    draw.text((16, y + 26), f"Grid {source_width} x {source_height}; preview {width} x {height}; any-change aggregation", font=font, fill="white")
    draw.text((16, y + 48), "Colored area is not an area estimate. Counts are source cells.", font=font, fill="white")
    stream = io.BytesIO(); image.save(stream, format="PNG")
    preview = io.BytesIO(); Image.fromarray(pixels).save(preview, format="PNG")
    return {"key": key, "label": label, "legend": legend, "note": note,
            "source_width": source_width, "source_height": source_height,
            "width": width, "height": height, "changed_cells": count,
            "changed_inside_protection": inside,
            "percent": 100 * count / source_cells,
            "preview_png": "data:image/png;base64," + base64.b64encode(preview.getvalue()).decode(),
            "png": "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()}

"""Local, edge-aware land segmentation for the drawing reference image.

An edge map alone cannot distinguish coastlines from writing or borders.
Colour/alpha evidence and connected regions supply that distinction; explicit
land/water samples let the author resolve maps with ambiguous conventions.
The result is a raster mask, so archipelagos are never capped at 64 polygons.
"""

from __future__ import annotations

import base64
import io
import math
import os
import warnings
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

MAX_PIXELS = 160_000_000
MAX_WORKING_PIXELS = 4_000_000
MAX_EDGE = 4096
MAX_BYTES = 32 * 1024 * 1024
MODES = {"auto", "colour", "line-art", "light-land", "dark-land", "alpha", "drawn-outline"}
#: How each reading is named where the app says which one it used.
READING_LABELS = {
    "colour": "Read by colour: the sea's colour against the land's",
    "line-art": "Read as a line drawing",
    "light-land": "Read as light land on dark water",
    "dark-land": "Read as dark land on light water",
    "alpha": "Read from transparency",
    "drawn-outline": "Read as a drawn outline map",
}


def _number(options, key, default, low, high):
    try:
        value = float(options.get(key, default))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {key}") from exc
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{key} must be between {low} and {high}")
    return value


def _read(raw: bytes | os.PathLike[str], *, max_bytes: int = MAX_BYTES):
    is_path = isinstance(raw, (str, os.PathLike))
    size = os.path.getsize(raw) if is_path and os.path.isfile(raw) else (0 if is_path else len(raw or b""))
    if not size or size > int(max_bytes):
        raise ValueError(f"Choose a reference image smaller than {int(max_bytes) // (1024 * 1024)} MB.")
    from .import_picture import PictureTooLarge, open_picture
    try:
        # Read in bands (world/import_picture.py): the reference is only ever
        # used at its working size, so it is never decoded whole.
        try:
            picture = open_picture(raw, limit=MAX_PIXELS)
        except PictureTooLarge as exc:
            raise ValueError("Use an image with at least 8 pixels per side and at most 160 million pixels.") from exc
        if min(picture.size) < 8:
            raise ValueError("Use an image with at least 8 pixels per side and at most 160 million pixels.")
        original = list(picture.size)
        if picture.orientation in {5, 6, 7, 8}:
            original.reverse()
        scale = min(1, MAX_EDGE / max(picture.size),
                    math.sqrt(MAX_WORKING_PIXELS / (picture.width * picture.height)))
        if scale < 1:
            source = picture.thumbnail(tuple(max(8, round(v * scale)) for v in picture.size),
                                       Image.Resampling.LANCZOS, reducing_gap=3)
        else:
            source = picture.assembled()
        rgba = picture.upright(source).convert("RGBA")
        pixels = np.asarray(rgba)
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("That reference image could not be read.") from exc
    return pixels[..., :3], pixels[..., 3], original


def _components(mask):
    return cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)


def _drop_small(mask, minimum):
    if minimum <= 1:
        return mask, 0
    count, labels, stats, _ = _components(mask)
    keep = stats[:, cv2.CC_STAT_AREA] >= minimum
    keep[0] = False
    return keep[labels], int(np.count_nonzero(~keep[1:]))


def _edges(rgb, sensitivity, gap):
    # Bilateral filtering suppresses paper/JPEG texture without blurring coasts.
    smooth = cv2.bilateralFilter(rgb, 5, 22, 3)
    gray = cv2.cvtColor(smooth, cv2.COLOR_RGB2GRAY)
    contrast = max(12, float(np.percentile(gray, 95) - np.percentile(gray, 5)))
    high = max(15, contrast * (1.1 - sensitivity / 140))
    edges = cv2.Canny(smooth, high * 0.4, high, L2gradient=True)
    if gap:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * gap + 1,) * 2)
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
    return smooth, gray, edges != 0


def _samples(options, width, height):
    raw = options.get("samples", [])
    if not isinstance(raw, list) or len(raw) > 64:
        raise ValueError("Use at most 64 land/water samples.")
    samples = []
    for sample in raw:
        if not isinstance(sample, dict) or sample.get("kind") not in {"land", "water"}:
            raise ValueError("Each sample must identify land or water.")
        x = _number(sample, "x", -1, 0, 1)
        y = _number(sample, "y", -1, 0, 1)
        samples.append((min(width - 1, int(x * width)),
                        min(height - 1, int(y * height)), sample["kind"]))
    return samples


def _border(mask, depth):
    border = np.zeros(mask.shape, bool)
    border[:depth] = border[-depth:] = True
    border[:, :depth] = border[:, -depth:] = True
    return border


def _polar_coast(local, top, height):
    """Is this region land running off the top or bottom of the sheet?

    A whole-world sheet puts its polar land along the top or bottom edge: it
    runs off the sheet across most of its own width and meets the sea along a
    coast that wanders. A ruler, margin or frame strip lying there has a
    straight inner side instead, and a frame around the sheet touches both.
    ``local`` is the region's own bounding box, starting at row ``top``.
    """
    at_top = top == 0
    at_bottom = top + local.shape[0] == height
    if at_top == at_bottom:
        return False
    edge = local[0] if at_top else local[-1]
    if edge.mean() < 0.5:
        return False
    depth = np.count_nonzero(local, axis=0)[edge]
    low, high = np.percentile(depth, [10, 90])
    return bool(high - low >= max(3, high * 0.3))


def map_content_bounds(rgb):
    """Find a rectangular map inside a uniform, neutral frame or matte.

    Require all four margins in one grey (dark or light), an interior that is
    mostly some other colour right up to its straight edges, and a nearly
    uniform exterior. Ordinary ocean margins, white polar land and
    edge-touching continents do not meet this test. Coordinates are exclusive
    pixel bounds in the working image.
    """
    height, width = rgb.shape[:2]
    ring = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    frame_colour = np.median(ring, axis=0)
    if np.ptp(frame_colour) >= 30:
        return None
    # Content is whatever differs from the frame: on a grey frame that is the
    # map's white land as much as its coloured sea.
    distance = np.abs(rgb.astype(np.int16) - frame_colour.astype(np.int16)).max(axis=2)
    coloured = distance > 30
    rows = np.flatnonzero(coloured.mean(axis=1) > 0.6)
    if not rows.size:
        return None
    top, bottom = int(rows[0]), int(rows[-1]) + 1
    columns = np.flatnonzero(coloured[top:bottom].mean(axis=0) > 0.6)
    if not columns.size:
        return None
    left, right = int(columns[0]), int(columns[-1]) + 1
    if (min(left, top, width-right, height-bottom) < 2
            or right-left < width * 0.6 or bottom-top < height * 0.6
            or coloured[top:bottom, left:right].mean() < 0.85):
        return None
    # A frame's inner edge is a straight line; a continent on a grey sea is not.
    inside = coloured[top:bottom, left:right]
    if min(inside[0].mean(), inside[-1].mean(), inside[:, 0].mean(), inside[:, -1].mean()) < 0.85:
        return None
    # A painted map is mostly colour; a bare sheet of paper on a table is
    # left to the photograph reader, which squares it up.
    painted = (np.ptp(rgb[top:bottom, left:right], axis=2) > 24) & (rgb[top:bottom, left:right].max(axis=2) > 60)
    if painted.mean() < 0.5:
        return None
    outside = np.ones((height, width), dtype=bool)
    outside[top:bottom, left:right] = False
    matte = distance < 24
    if not 0.04 < outside.mean() < 0.5 or matte[outside].mean() < 0.95:
        return None
    return left, top, right, bottom


def _blue(rgb):
    """The blue-of-water test, on a palette table or on a picture."""
    channels = np.asarray(rgb, np.int16)
    return ((channels[..., 2] - channels[..., 0] > 14)
            & (channels[..., 2] - channels[..., 1] > 3))


def _sea_regions(thumbnail_rgb, edge_band):
    """The bodies of water in a thumbnail: blue that reaches the map edge.

    A sea reaches the edge of the sheet; an interior political fill does not.
    Prominence *along* that edge cannot stand in for this: on a whole-world
    sheet the ocean fills the middle of the picture while polar ice holds the
    top and bottom rows, so the ice looks far more like a margin than the sea
    it covers. Small blue rims, roses and marginalia are dropped by area.
    """
    blue = cv2.morphologyEx(_blue(thumbnail_rgb).astype(np.uint8), cv2.MORPH_OPEN,
                            np.ones((3, 3), np.uint8)) != 0
    _, labels, stats, _ = _components(blue)
    reaching = np.unique(labels[edge_band & blue])
    reaching = reaching[reaching > 0]
    if not reaching.size:
        return np.zeros(blue.shape, bool)
    areas = stats[reaching, cv2.CC_STAT_AREA]
    keep = reaching[areas >= max(blue.size * 0.005, int(areas.max()) * 0.05)]
    return np.isin(labels, keep)


def _water_like(colour):
    """Could this colour be a map's water? Blue, blue-green or slate."""
    hue, saturation, _value = cv2.cvtColor(
        np.asarray(colour, np.uint8).reshape(1, 1, 3), cv2.COLOR_RGB2HSV)[0, 0]
    return saturation >= 15 and 75 <= hue <= 135


def _inland_water(thumbnail_rgb):
    """The water on a sheet that has none at its edge.

    A landlocked map — a kingdom with a lake, a river basin — still says which
    colour its water is, and lakes and rivers are the whole of the evidence.
    A whole sheet turns on this evidence, so the decision asks for blue that is
    unmistakably painted rather than a compression tint on an ink edge; the
    shades around it still join the water once that is settled.
    """
    blue = _blue(thumbnail_rgb)
    channels = np.asarray(thumbnail_rgb, np.int16)
    confident = blue & (channels[..., 2] - channels[..., 0] > 30)
    if np.count_nonzero(confident) < blue.size * 0.0015:
        return np.zeros(blue.shape, bool)
    return blue


def _ocean_palette(blue, counts, totals, inside, sea_area, at_edge=True):
    """Which quantised colours are the sea itself."""
    # A colour is ocean when its own pixels lie in a body of water, and — for a
    # sea, which by definition runs off the sheet — when that colour is itself
    # found at the edge. A lagoon or a province painted a different blue inside
    # the coast is not the sea, however firmly the two touch.
    chosen = blue & (inside > totals * 0.5) & (inside > max(4, sea_area * 0.02))
    if at_edge:
        # Presence, not prominence: a coastal shelf or a depth band reaches the
        # edge in a handful of places, while a body that never reaches it at all
        # is something the sea encloses rather than the sea.
        chosen = chosen & (counts >= 2)
    if chosen.any() or not blue.any():
        return chosen
    # No body of water was found: fall back to blue that is prominent along
    # the edge, as the margin sea of a framed map is.
    affinity = (counts / max(1, counts.sum())) / np.maximum(totals / max(1, totals.sum()), 1e-6)
    chosen = blue & (counts > counts.sum() * 0.005) & (affinity > 0.8)
    if not chosen.any():
        chosen[int(np.argmax(np.where(blue, counts, 0)))] = True
    return chosen


#: OpenCV hue (half degrees) from which a blue is a violet: a realm's fill on
#: a political map, not a depth of the blue sea beside it.
VIOLET_HUE = 130


def _without_violet_fills(palette, selected, inside):
    """The learned ocean less any violet, when its widest water is not violet.

    A lavender or purple realm passes the blue-of-water test, and one drawn
    out to the coast joins the sea it touches: the whole country was read as
    water. A sea that is itself painted violet keeps its colour.
    """
    hues = cv2.cvtColor(palette[None, ...], cv2.COLOR_RGB2HSV)[0, :, 0]
    violet = hues >= VIOLET_HUE
    if not (selected & ~violet).any():
        return selected
    widest = int(np.argmax(np.where(selected, inside, -1)))
    return selected if violet[widest] else selected & ~violet


def _water_gates(centre_hsv, training_hues, sensitivity):
    """One hue/saturation/value gate per ocean colour, without the duplicates.

    A learned ocean palette holds a dozen near-identical shades of the same
    water. Their gates are unioned, so any gate another one already contains
    costs a full pass over the picture and can add nothing.
    """
    gates = []
    for hue, saturation, value in centre_hsv:
        tolerance = 3 + sensitivity * 0.07
        if training_hues is not None:
            spread = np.abs(training_hues.astype(float) - hue)
            spread = np.minimum(spread, 180 - spread)
            tolerance = max(tolerance, min(12, float(np.percentile(spread, 99)) + 1))
        # Shallows are a washed-out version of the water beside them, so a gate
        # has to reach below its own colour — but only so far. Reaching all the
        # way down by ratio alone lets a pale fill sharing the sea's hue, a
        # province drawn out to the coast, pass as more sea. Paler water than
        # this has a colour of its own and is learned as one.
        floor = max(6, saturation * 0.35, saturation - (60 + sensitivity))
        gates.append((float(hue), tolerance, floor, value * 0.55))
    kept = []
    for gate in sorted(gates, key=lambda g: (g[2], g[3], -g[1])):
        hue, tolerance, floor, dimmest = gate
        if any(min(abs(hue - other[0]), 180 - abs(hue - other[0])) + tolerance <= other[1]
               and other[2] <= floor and other[3] <= dimmest for other in kept):
            continue
        kept.append(gate)
    return kept


def _colour_land(rgb, barriers, samples, sensitivity, cleanup=True):
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    # Quantising only learns the ocean palette; detection keeps full resolution.
    bounds = map_content_bounds(rgb)
    palette_rgb = rgb
    if bounds:
        left, top, right, bottom = bounds
        palette_rgb = rgb[top:bottom, left:right]
    thumbnail = Image.fromarray(palette_rgb).resize((256, 128))
    quantized = thumbnail.quantize(colors=24, dither=Image.Dither.NONE)
    palette = np.asarray(quantized.getpalette(), np.uint8).reshape(-1, 3)
    small_labels = np.asarray(quantized)
    small_edge = _border(small_labels, 5)
    counts = np.bincount(small_labels[small_edge], minlength=len(palette))
    totals = np.bincount(small_labels.ravel(), minlength=len(palette))
    blue = _blue(palette)
    sea = _sea_regions(np.asarray(thumbnail), small_edge)
    # Either a blue edge or a body of water says this map paints its sea blue.
    blue_ocean = (counts[blue].sum() > counts.sum() * 0.08
                  or float(sea.mean()) > 0.12)
    dominant = int(np.argmax(counts))
    main = int(np.argmax(totals))
    if totals[dominant] < totals.sum() * 0.25 and totals[main] > totals.sum() * 0.25:
        dominant = main
    if not blue_ocean and not sea.any() and not _water_like(palette[dominant]):
        # Nothing blue reaches the edge and the colour that does could not be
        # water. Reading it as the sea anyway turns a landlocked sheet inside
        # out — the page becomes ocean and its lakes the only land. The blue
        # the map does carry is better evidence than the colour of its paper.
        sea = _inland_water(np.asarray(thumbnail))
    inside = np.bincount(small_labels[sea], minlength=len(palette))
    selected = (_ocean_palette(blue, counts, totals, inside, int(sea.sum()),
                               at_edge=blue_ocean)
                if blue_ocean or sea.any() else np.zeros(len(palette), bool))
    selected = _without_violet_fills(palette, selected, inside)
    reading = "sea" if blue_ocean else "inland"
    if selected.any():
        centres = palette[selected]
    else:
        reading = "edge"
        centres = palette[[dominant]]
    water_samples = [(x, y) for x, y, kind in samples if kind == "water"]
    if water_samples:
        centres = np.array([rgb[y, x] for x, y in water_samples], dtype=np.uint8)
    palette_lab = cv2.cvtColor(centres[None, ...], cv2.COLOR_RGB2LAB)[0].astype(np.float32)
    lab_float = lab.astype(np.float32)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.float32)
    centre_hsv = cv2.cvtColor(centres[None, ...], cv2.COLOR_RGB2HSV)[0].astype(np.float32)
    # Water's value changes under waves, coastal halos, ice and bathymetric
    # bands; its hue is much more stable. Learn that family from every ocean
    # colour rather than tracing each value band as a second coastline. The
    # widest body of water speaks for the sea where one reading must be named.
    weight = inside if sea.any() else counts
    primary = int(np.argmax([weight[np.argmin(np.sum((palette.astype(float) - colour) ** 2, axis=1))]
                             for colour in centres]))
    training_hues = None
    if reading != "edge" and not water_samples and sea.any():
        # How far the hue of *this* water actually ranges — shading, ice, depth
        # bands — measured on the colours learned as water rather than on every
        # blue pixel they touch. Widening the family with the neighbour the
        # reading is meant to exclude would only argue in a circle.
        learned = sea & selected[small_labels]
        if learned.any():
            training_hues = cv2.cvtColor(np.asarray(thumbnail), cv2.COLOR_RGB2HSV)[..., 0][learned]
    if reading != "edge" and np.max(centre_hsv[:, 1]) >= 20:
        candidate = np.zeros(barriers.shape, bool)
        for hue, tolerance, floor, dimmest in _water_gates(centre_hsv, training_hues, sensitivity):
            dh = np.abs(hsv[..., 0] - hue)
            dh = np.minimum(dh, 180 - dh)
            candidate |= (dh <= tolerance) & (hsv[..., 1] >= floor) & (hsv[..., 2] >= dimmest)
    else:
        # A map without a blue sea is read by colour distance instead. The
        # whole-picture pass per ocean colour is only paid for when it is used.
        distance = np.full(barriers.shape, np.inf, np.float32)
        for centre in palette_lab:
            delta = lab_float - centre
            delta[..., 0] *= 0.15
            distance = np.minimum(distance, np.sum(delta ** 2, axis=2))
        candidate = distance <= (3 + sensitivity * 0.12) ** 2
    if cleanup:
        # Grid lines and rivers must not connect a pale blue political fill
        # to the outside ocean. Opening closes these one-pixel tunnels.
        candidate = cv2.morphologyEx(candidate.astype(np.uint8), cv2.MORPH_OPEN,
                                    np.ones((3, 3), np.uint8)) != 0
    land = ~candidate
    # Thin disconnected neutral ink is decoration; coloured compact islets
    # keep their full mask. This never applies to explicit alpha/flat masks.
    count, marks, mark_stats, _ = _components(land)
    weak_colour = (hsv[..., 1] < max(20, float(centre_hsv[:, 1].max()) * 0.55)) | (hsv[..., 2] < 95)
    for index in range(1, count) if cleanup else ():
        x, y, w, h, area = map(int, mark_stats[index])
        local = marks[y:y+h, x:x+w] == index
        dark_ink = (hsv[y:y+h, x:x+w, 1] < 65) & (hsv[y:y+h, x:x+w, 2] < 120)
        if area < land.size * 0.002 and np.mean(dark_ink[local]) > 0.5:
            land[y:y+h, x:x+w][local] = False
            continue
        # Neutral rulers near the page edge are common on illustrated maps.
        # White polar land along the top or bottom is just as long and thin,
        # but its coast wanders where a ruler's edge is straight.
        near_border = (x < land.shape[1] * 0.03 or x + w > land.shape[1] * 0.97
                       or y < land.shape[0] * 0.03 or y + h > land.shape[0] * 0.97)
        neutral_share = np.mean(hsv[y:y+h, x:x+w, 1][local] < 20)
        if (near_border and max(w, h) > 12 * min(w, h) and neutral_share > 0.8
                and not _polar_coast(local, y, land.shape[0])):
            land[y:y+h, x:x+w][local] = False
            continue
        if area > max(64, land.size * 0.0008) or area / max(w, h) > 6:
            continue
        if np.mean(weak_colour[y:y+h, x:x+w][local]) > 0.4:
            land[y:y+h, x:x+w][local] = False
    # Pale political fills and small neutral symbol holes do not provide the
    # same water evidence as a lake with the ocean's saturated palette.
    count, water_labels, water_stats, _ = _components(~land)
    outside = set(np.unique(water_labels[_border(land, 1)]).tolist())
    explicit = {int(water_labels[y, x]) for x, y, kind in samples if kind == "water"}
    for index in range(1, count) if cleanup else ():
        if index in outside or index in explicit:
            continue
        x, y, w, h, area = map(int, water_stats[index])
        local = water_labels[y:y+h, x:x+w] == index
        water_saturation = centre_hsv[primary, 1]
        region_saturation = np.mean(hsv[y:y+h, x:x+w, 1][local])
        if area < max(16, land.size * 0.00005) or region_saturation < water_saturation * 0.7:
            land[y:y+h, x:x+w][local] = True
    # A contrasting page/frame touching the image edge is outside the map.
    # Remove its connected component only when most of it is that page colour;
    # cropped continents are retained instead of being removed just for touching an edge.
    page_colour = palette[int(np.argmax(counts))]
    page_lab = cv2.cvtColor(page_colour[None, None, :], cv2.COLOR_RGB2LAB)[0, 0].astype(float)
    if np.min(np.sum((palette_lab - page_lab) ** 2, axis=1)) > 20 ** 2:
        page_pixels = np.sum((lab_float - page_lab) ** 2, axis=2) < 12 ** 2
        count, land_labels, stats, _ = _components(land)
        edge_band = _border(land, max(2, min(land.shape) // 30))
        for index in np.unique(land_labels[_border(land, 1)]):
            if not index:
                continue
            region = land_labels == index
            x, y, w, h, area = map(int, stats[index])
            # Colour alone cannot distinguish parchment from a continent.
            # A removable frame must also remain close to the page perimeter,
            # and polar land in the page's colour is still land.
            if (np.count_nonzero(page_pixels & region) > area * 0.5
                    and np.count_nonzero(edge_band & region) > area * 0.7
                    and not _polar_coast(region[y:y+h, x:x+w], y, land.shape[0])):
                land[region] = False
    if bounds:
        land[:top] = land[bottom:] = False
        land[:, :left] = land[:, right:] = False
    return land, lab, reading


def _line_land(gray, edges, samples, gap):
    # Include the actual dark stroke so both sides of a thick ink line agree.
    threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ink = gray < min(190, max(40, threshold + 1))
    barriers = ink | edges
    if gap:
        barriers = cv2.morphologyEx(barriers.astype(np.uint8), cv2.MORPH_CLOSE,
                                   np.ones((2 * gap + 1,) * 2, np.uint8)) != 0
    count, labels, stats, _ = _components(~barriers)
    edge = _border(barriers, 1)
    ids = np.unique(labels[edge & ~barriers])
    water_samples = [(x, y) for x, y, kind in samples if kind == "water"]
    if water_samples:
        ids = np.append(ids, [labels[y, x] for x, y in water_samples])
    elif count > 1:
        # A decorative rectangular frame can disconnect the ocean from the
        # image border. Include the largest bright region as a second cue.
        largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        ids = np.append(ids, largest)
    water = np.isin(labels, ids[ids > 0])
    land = (~barriers) & ~water
    for x, y, kind in samples:
        region = labels == labels[y, x]
        if labels[y, x] > 0:
            land[region] = kind == "land"
    # Give coastal strokes to their adjacent land; isolated writing in water
    # is not itself an island. Closed letter counters remain ambiguous.
    near_land = cv2.dilate(land.astype(np.uint8), np.ones((5, 5), np.uint8)) != 0
    return land | (barriers & near_land), barriers


def _correct_samples(land, lab, barriers, samples, sensitivity):
    for x, y, kind in samples:
        # Fixed-range fill cannot drift through a gradient into another class.
        flood_mask = np.pad(barriers.astype(np.uint8), 1, constant_values=1)
        flood_mask[y + 1, x + 1] = 0
        tolerance = int(6 + sensitivity * 0.6)
        cv2.floodFill(lab, flood_mask, (x, y), (0, 0, 0),
                      (tolerance,) * 3, (tolerance,) * 3,
                      4 | cv2.FLOODFILL_FIXED_RANGE | cv2.FLOODFILL_MASK_ONLY | (2 << 8))
        land[flood_mask[1:-1, 1:-1] == 2] = kind == "land"
    return land


def _resize_mask(mask, width, height):
    if mask.shape == (height, width):
        return mask, 0
    resized = cv2.resize(mask.astype(np.float32), (width, height),
                         interpolation=cv2.INTER_AREA) >= 0.5
    preserved = 0
    # Subpixel islands/lakes get one cell rather than silently disappearing.
    for value in (True, False):
        count, labels, stats, centres = _components(mask == value)
        for index in range(1, count):
            x, y, w, h, area = stats[index]
            if int(area) * width * height / mask.size >= 2:
                continue
            tx = min(width - 1, int(centres[index, 0] * width / mask.shape[1]))
            ty = min(height - 1, int(centres[index, 1] * height / mask.shape[0]))
            if resized[ty, tx] != value:
                resized[ty, tx] = value
                preserved += 1
    return resized, preserved


def _png(array):
    stream = io.BytesIO()
    Image.fromarray(array).save(stream, format="PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def segment_land(rgb: np.ndarray, alpha: np.ndarray | None = None,
                 options: dict[str, Any] | None = None) -> tuple[np.ndarray, dict]:
    """Shared coastline reader. RGB/alpha are bounded uint8 working pixels.

    Explicit light/dark modes preserve mask polarity; auto infers polarity
    from the border. Heightfields are deliberately handled by the importer.

    A photograph of a sheet of paper is read on the sheet alone, squared up:
    the table or cloth around it is neither land nor sea and comes back as
    water, and the answer is mapped back onto the photograph's own pixels.
    With ``options["regions"]`` a drawn-outline reading also returns the
    regions it decided on (``details["_regions"]``, 0 outside the sheet).

    With ``options["gaps"]`` the picture was combined from several files
    (world/import_mosaic.py) and its transparency is where no file reached,
    not a coastline: every reading but Transparency reads the files' pixels
    only, and a drawn outline map is read sheet by sheet.
    """
    options = options or {}
    mode = options.get("mode", "auto")
    if mode not in MODES:
        raise ValueError("Choose Auto, Colour map, Line drawing, Drawn outlines, Light land, Dark land or Transparency.")
    pixels = np.ascontiguousarray(rgb, dtype=np.uint8)
    opaque = alpha is None or not np.any(np.asarray(alpha) < 255)
    if options.get("gaps") and not opaque and mode != "alpha":
        known = np.asarray(alpha) >= 128
        if known.any():
            from .import_mosaic import fill_gaps
            # The colours under a gap are gone once a canvas has drawn it:
            # smear the files' own colours in, as the combined picture does.
            filled = fill_gaps(pixels.copy(), known)
            land, details = _segment_land(filled, None, options, excluded=~known,
                                          photographed=bool(options.get("photographed")),
                                          sheets=True)
            if details.get("method") == "drawn-outline":
                count = int((details.get("drawn_outline") or {}).get("sheets") or 0)
                if count > 1:
                    details["warnings"].insert(0, f"Each of the {count} sheets was read on its own; "
                                                  "the space between them is not part of the map.")
            return land, details
    photo = None
    if (mode in {"auto", "drawn-outline"} and opaque
            and options.get("sheet", True) is not False):
        from .drawn_outline import prepare_photo
        photo = prepare_photo(pixels)
    if photo is None:
        return _segment_land(pixels, alpha, options)
    height, width = pixels.shape[:2]
    out_w, out_h = photo["size"]
    matrix = photo["matrix"]
    samples = []
    for sample in options.get("samples", []) or []:
        if not isinstance(sample, dict):
            samples.append(sample)
            continue
        try:
            point = np.float32([[[float(sample.get("x")) * width, float(sample.get("y")) * height]]])
        except (TypeError, ValueError):
            samples.append(sample)
            continue
        x, y = cv2.perspectiveTransform(point, matrix)[0, 0]
        if 0 <= x < out_w and 0 <= y < out_h:
            samples.append({**sample, "x": float(x) / out_w, "y": float(y) / out_h})
    land, details = _segment_land(photo["rgb"], None, {**options, "samples": samples},
                                  excluded=photo["excluded"], photographed=True)
    inverse = np.linalg.inv(matrix)
    back = cv2.warpPerspective(land.astype(np.uint8), inverse, (width, height),
                               flags=cv2.INTER_NEAREST, borderValue=0).astype(bool)
    back &= photo["sheet_mask"]
    if "_regions" in details:
        regions = cv2.warpPerspective(details["_regions"].astype(np.float32), inverse, (width, height),
                                      flags=cv2.INTER_NEAREST, borderValue=0)
        regions = np.rint(regions).astype(np.int32)
        regions[~photo["sheet_mask"]] = 0
        details["_regions"] = regions
    details["sheet"] = {"found": True, "squared": True, "holes": photo["holes"],
                        "corners": [[round(float(x), 1), round(float(y), 1)]
                                    for x, y in photo["corners"]]}
    details["warnings"].insert(0, "The sheet of paper was found in the photograph and read on its own; "
                                  "the table around it is not part of the map.")
    return back, details


def _segment_land(rgb: np.ndarray, alpha: np.ndarray | None, options: dict[str, Any],
                  excluded: np.ndarray | None = None, photographed: bool = False,
                  sheets: bool = False) -> tuple[np.ndarray, dict]:
    mode = options.get("mode", "auto")
    sensitivity = _number(options, "sensitivity", 35, 0, 100)
    gap = int(_number(options, "close_gaps", 1, 0, 3))
    minimum = int(_number(options, "min_area", 4, 1, 1000))
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    if alpha is None:
        alpha = np.full(rgb.shape[:2], 255, np.uint8)
    elif np.any(alpha < 255):
        # Hidden transparent RGB is arbitrary; every entry point sees the
        # same composited colours that the reference viewer displays.
        rgb = (rgb.astype(np.float32) * (alpha[..., None] / 255)
               + 255 - alpha[..., None]).astype(np.uint8)
    samples = _samples(options, rgb.shape[1], rgb.shape[0])
    smooth, gray, edges = _edges(rgb, sensitivity, gap)
    warnings = []
    alpha_mask = alpha >= 128
    regions = None
    several = sheets and excluded is not None
    if mode == "auto" and alpha_mask.all():
        from .drawn_outline import drawn_evidence, sheets_evidence
        if (sheets_evidence if several else drawn_evidence)(rgb, excluded, photographed)["drawn"]:
            mode = "drawn-outline"
    if mode == "auto":
        saturation = np.percentile(np.ptp(rgb, axis=2), 80)
        if 0.001 < np.mean(alpha_mask) < 0.999:
            mode = "alpha"
        elif saturation < 18:
            threshold, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            dark = binary == 0
            border_dark = np.mean(dark[_border(dark, max(1, min(dark.shape) // 50))])
            count, labels, stats, _ = _components(~dark)
            outside = set(np.unique(labels[_border(dark, 1)]).tolist())
            enclosed_light = sum(int(stats[i, cv2.CC_STAT_AREA]) for i in range(1, count) if i not in outside)
            thickness = cv2.distanceTransform(dark.astype(np.uint8), cv2.DIST_L2, 3)
            thin_ink = not dark.any() or np.percentile(thickness[dark], 90) <= max(3, min(dark.shape) * 0.008)
            mode = "line-art" if thin_ink and dark.mean() < 0.24 and border_dark < 0.5 and enclosed_light > dark.size * 0.005 else (
                "light-land" if border_dark > 0.5 else "dark-land")
        else:
            mode = "colour"
    if mode == "drawn-outline":
        from .drawn_outline import read_outline_map, read_outline_sheets
        land, regions, reading = (read_outline_sheets if several else read_outline_map)(
            rgb, excluded, [(x, y, kind) for x, y, kind in samples])
        close = reading.get("uncertain_regions", 0)
        warnings.append(
            "Read as a drawn outline map: land is what the drawn coasts enclose, judged by the "
            "names, borders and rivers drawn inside it; the nearly empty paper reaching the edge "
            "of the sheet is the sea."
            + (f" {close} region{'' if close == 1 else 's'} were a close call." if close else "")
            + " Click a region in Inspect the reading to swap land and sea.")
    elif mode == "alpha":
        land = alpha_mask
        if land.all() or not land.any():
            warnings.append("This image has no useful transparent boundary. Try a different reading.")
    elif mode == "line-art":
        land, edges = _line_land(gray, edges, samples, gap)
        warnings.append("Closed labels, decorative frames and lakes can resemble land. Mark water or land to correct the preview.")
    elif mode in {"light-land", "dark-land"}:
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        land = binary != 0 if mode == "light-land" else binary == 0
    else:
        land, lab, reading = _colour_land(smooth, edges, samples, sensitivity,
                                         cleanup=options.get("cleanup", True) is not False)
        land[alpha < 128] = False
        marked = any(kind == "water" for _x, _y, kind in samples)
        if reading == "inland" and not marked:
            warnings.append("No water reaches the edge of this map, so its blue areas were read as water and everything else as land. Mark water, or swap land and water, if this sheet has a coast.")
        elif reading == "edge" and not marked:
            warnings.append("Water was inferred from edge colours. Mark a water area if the map has a border or unusual colours.")
        land = _correct_samples(land, lab, edges, samples, sensitivity)
    if mode not in {"colour", "line-art", "drawn-outline"}:
        land = _correct_samples(land, cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB),
                                edges, samples, sensitivity)
    if options.get("invert"):
        land = ~land
    if excluded is not None:
        land = land & ~excluded
    land, removed = _drop_small(land, minimum)
    details = {"method": mode, "removed_regions": removed, "warnings": warnings,
               "reading_label": READING_LABELS.get(mode, "")}
    if mode == "drawn-outline":
        details["drawn_outline"] = reading
        if options.get("regions"):
            details["_regions"] = regions
    return land, details


def detect_outline(raw: bytes | os.PathLike[str], options: dict[str, Any] | None = None,
                   *, max_bytes: int | None = None) -> dict:
    options = options or {}
    width = int(_number(options, "width", 1024, 8, 4096))
    height = int(_number(options, "height", 512, 8, 4096))
    if width * height > 4_718_592:
        raise ValueError("Use a detection canvas with at most 4.7 million pixels.")
    rgb, alpha, original = _read(raw, max_bytes=MAX_BYTES if max_bytes is None else int(max_bytes))
    land, details = segment_land(rgb, alpha, options)
    mode, warnings = details["method"], details["warnings"]
    removed = details["removed_regions"]
    land, preserved = _resize_mask(land, width, height)
    if mode == "colour" and options.get("cleanup", True) is not False:
        count, labels, stats, _ = _components(~land)
        fill = stats[:, cv2.CC_STAT_AREA] < max(8, land.size * 0.00005)
        fill[0] = False
        fill[np.unique(labels[_border(land, 1)])] = False
        for x, y, kind in _samples(options, width, height):
            if kind == "water":
                fill[labels[y, x]] = False
        land |= fill[labels]
    if original != [rgb.shape[1], rgb.shape[0]]:
        warnings.append(f"Large image inspected at {rgb.shape[1]} × {rgb.shape[0]}; features smaller than a working pixel cannot be recovered.")
    if preserved:
        warnings.append(f"{preserved} tiny features were kept as one canvas pixel. Use a larger canvas for more detail.")
    share = float(land.mean())
    if share < 0.005 or share > 0.995:
        warnings.append("Almost everything reads as one class. Try another reading or mark land and water before applying.")
    contours, hierarchy = cv2.findContours(land.astype(np.uint8), cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    land_regions = _components(land)[0] - 1
    lakes = 0
    if hierarchy is not None:
        for index in range(len(contours)):
            parent, depth = int(hierarchy[0, index, 3]), 0
            while parent >= 0:
                depth += 1
                parent = int(hierarchy[0, parent, 3])
            lakes += depth % 2
    overlay = np.zeros((height, width, 4), np.uint8)
    overlay[land] = (74, 222, 128, 55)
    cv2.drawContours(overlay, contours, -1, (74, 255, 157, 240), 1)
    return {"mask_data_url": _png(land.astype(np.uint8) * 255),
            "overlay_data_url": _png(overlay), "width": width, "height": height,
            "source_size": original, "working_size": [rgb.shape[1], rgb.shape[0]],
            "method": mode, "land_regions": land_regions, "lakes": lakes,
            "land_share": round(share, 5), "removed_regions": removed,
            "preserved_features": preserved, "warnings": warnings}

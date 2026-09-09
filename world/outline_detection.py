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
import warnings
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

MAX_PIXELS = 160_000_000
MAX_WORKING_PIXELS = 4_000_000
MAX_EDGE = 4096
MAX_BYTES = 32 * 1024 * 1024
MODES = {"auto", "colour", "line-art", "light-land", "dark-land", "alpha"}


def _number(options, key, default, low, high):
    try:
        value = float(options.get(key, default))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {key}") from exc
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{key} must be between {low} and {high}")
    return value


def _read(raw: bytes):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Choose a reference image smaller than 32 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            source = Image.open(io.BytesIO(raw))
        with source:
            if source.width * source.height > MAX_PIXELS or min(source.size) < 8:
                raise ValueError("Use an image with at least 8 pixels per side and at most 160 million pixels.")
            original = list(source.size)
            if source.getexif().get(274) in {5, 6, 7, 8}:
                original.reverse()
            scale = min(1, MAX_EDGE / max(source.size),
                        math.sqrt(MAX_WORKING_PIXELS / (source.width * source.height)))
            if scale < 1:
                source.thumbnail(tuple(max(8, round(v * scale)) for v in source.size),
                                 Image.Resampling.LANCZOS, reducing_gap=3)
            # Resize before RGBA conversion or EXIF copying: a large PNG must
            # not create multiple full-resolution float/colour copies.
            rgba = ImageOps.exif_transpose(source).convert("RGBA")
            pixels = np.asarray(rgba)
    except (OSError, Image.DecompressionBombError) as exc:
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


def map_content_bounds(rgb):
    """Find a coloured rectangular map inside a dark, neutral interface matte.

    Require all four margins, a mostly coloured interior and a nearly uniform
    dark exterior. Ordinary ocean margins and edge-touching continents do not
    meet this test. Coordinates are exclusive pixel bounds in the working image.
    """
    height, width = rgb.shape[:2]
    coloured = (np.ptp(rgb, axis=2) > 24) & (rgb.max(axis=2) > 60)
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
    outside = np.ones((height, width), dtype=bool)
    outside[top:bottom, left:right] = False
    matte = (np.ptp(rgb, axis=2) < 30) & (rgb.max(axis=2) < 80)
    if not 0.04 < outside.mean() < 0.5 or matte[outside].mean() < 0.95:
        return None
    return left, top, right, bottom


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
    blue = ((palette[:, 2].astype(float) - palette[:, 0]) > 14) & (
        (palette[:, 2].astype(float) - palette[:, 1]) > 3)
    blue_ocean = counts[blue].sum() > counts.sum() * 0.08
    if blue_ocean:
        affinity = (counts / max(1, counts.sum())) / np.maximum(totals / max(1, totals.sum()), 1e-6)
        selected = blue & (counts > counts.sum() * 0.005) & (affinity > 0.8)
        if not selected.any():
            selected[int(np.argmax(np.where(blue, counts, 0)))] = True
        centres = palette[selected]
    else:
        dominant = int(np.argmax(counts))
        main = int(np.argmax(totals))
        if totals[dominant] < totals.sum() * 0.25 and totals[main] > totals.sum() * 0.25:
            dominant = main
        centres = palette[[dominant]]
    water_samples = [(x, y) for x, y, kind in samples if kind == "water"]
    if water_samples:
        centres = np.array([rgb[y, x] for x, y in water_samples], dtype=np.uint8)
    palette_lab = cv2.cvtColor(centres[None, ...], cv2.COLOR_RGB2LAB)[0].astype(np.float32)
    distance = np.full(barriers.shape, np.inf, np.float32)
    lab_float = lab.astype(np.float32)
    for centre in palette_lab:
        delta = lab_float - centre
        delta[..., 0] *= 0.15
        distance = np.minimum(distance, np.sum(delta ** 2, axis=2))
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.float32)
    centre_hsv = cv2.cvtColor(centres[None, ...], cv2.COLOR_RGB2HSV)[0].astype(np.float32)
    # Water's value changes under waves, coastal halos and bathymetric bands;
    # its hue is much more stable. Learn that family rather than tracing each
    # decorative value band as a second coastline.
    primary = int(np.argmax([counts[np.argmin(np.sum((palette.astype(float) - colour) ** 2, axis=1))]
                             for colour in centres]))
    ocean_hsv = centre_hsv if water_samples else centre_hsv[[primary]]
    training_hues = None
    if blue_ocean and not water_samples:
        # Learn shaded/coastal water from blue regions connected to the map
        # perimeter. Interior political fills must not widen the ocean palette.
        small_rgb = np.asarray(thumbnail).astype(np.int16)
        blue_regions = ((small_rgb[..., 2] - small_rgb[..., 0] > 14)
                        & (small_rgb[..., 2] - small_rgb[..., 1] > 3))
        blue_regions = cv2.morphologyEx(blue_regions.astype(np.uint8), cv2.MORPH_OPEN,
                                       np.ones((3, 3), np.uint8)) != 0
        _, labels, _, _ = _components(blue_regions)
        connected = np.unique(labels[small_edge & blue_regions])
        ocean = np.isin(labels, connected[connected > 0])
        if ocean.any():
            training_hues = cv2.cvtColor(np.asarray(thumbnail), cv2.COLOR_RGB2HSV)[..., 0][ocean]
    if blue_ocean and np.max(ocean_hsv[:, 1]) >= 20:
        candidate = np.zeros(barriers.shape, bool)
        for hue, saturation, _value in ocean_hsv:
            dh = np.abs(hsv[..., 0] - hue)
            dh = np.minimum(dh, 180 - dh)
            tolerance = 3 + sensitivity * 0.07
            if training_hues is not None:
                spread = np.abs(training_hues.astype(float) - hue)
                spread = np.minimum(spread, 180 - spread)
                tolerance = max(tolerance, min(12, float(np.percentile(spread, 99)) + 1))
            candidate |= ((dh <= tolerance)
                          & (hsv[..., 1] >= max(6, saturation * 0.35))
                          & (hsv[..., 2] >= _value * 0.55))
    else:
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
    weak_colour = (hsv[..., 1] < max(20, float(ocean_hsv[:, 1].max()) * 0.55)) | (hsv[..., 2] < 95)
    for index in range(1, count) if cleanup else ():
        x, y, w, h, area = map(int, mark_stats[index])
        local = marks[y:y+h, x:x+w] == index
        dark_ink = (hsv[y:y+h, x:x+w, 1] < 65) & (hsv[y:y+h, x:x+w, 2] < 120)
        if area < land.size * 0.002 and np.mean(dark_ink[local]) > 0.5:
            land[y:y+h, x:x+w][local] = False
            continue
        # Neutral rulers near the page edge are common on illustrated maps.
        near_border = (x < land.shape[1] * 0.03 or x + w > land.shape[1] * 0.97
                       or y < land.shape[0] * 0.03 or y + h > land.shape[0] * 0.97)
        neutral_share = np.mean(hsv[y:y+h, x:x+w, 1][local] < 20)
        if near_border and max(w, h) > 12 * min(w, h) and neutral_share > 0.8:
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
        water_saturation = ocean_hsv[primary if water_samples else 0, 1]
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
            area = stats[index, cv2.CC_STAT_AREA]
            # Colour alone cannot distinguish parchment from a continent.
            # A removable frame must also remain close to the page perimeter.
            if (np.count_nonzero(page_pixels & region) > area * 0.5
                    and np.count_nonzero(edge_band & region) > area * 0.7):
                land[region] = False
    if bounds:
        land[:top] = land[bottom:] = False
        land[:, :left] = land[:, right:] = False
    return land, lab, blue_ocean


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
    """
    options = options or {}
    mode = options.get("mode", "auto")
    if mode not in MODES:
        raise ValueError("Choose Auto, Colour map, Line drawing, Light land, Dark land or Transparency.")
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
    if mode == "alpha":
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
        land, lab, blue = _colour_land(smooth, edges, samples, sensitivity,
                                      cleanup=options.get("cleanup", True) is not False)
        land[alpha < 128] = False
        if not blue:
            warnings.append("Water was inferred from edge colours. Mark a water area if the map has a border or unusual colours.")
        land = _correct_samples(land, lab, edges, samples, sensitivity)
    if mode not in {"colour", "line-art"}:
        land = _correct_samples(land, cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB),
                                edges, samples, sensitivity)
    if options.get("invert"):
        land = ~land
    land, removed = _drop_small(land, minimum)
    return land, {"method": mode, "removed_regions": removed, "warnings": warnings}


def detect_outline(raw: bytes, options: dict[str, Any] | None = None) -> dict:
    options = options or {}
    width = int(_number(options, "width", 1024, 8, 4096))
    height = int(_number(options, "height", 512, 8, 4096))
    if width * height > 4_718_592:
        raise ValueError("Use a detection canvas with at most 4.7 million pixels.")
    rgb, alpha, original = _read(raw)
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

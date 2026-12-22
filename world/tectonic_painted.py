"""Plate boundaries painted roughly over a picture of the author's map.

An author with no plate data paints where the plates should meet straight
onto a picture of their world -- typically a render of their own GeoJSON
layers -- with a thick brush, in one bright colour, leaving gaps and loose
ends. The strict formats (world/tectonic_guide.py) refuse all of that:
the lines must be thin, closed, dark and on plain white.

This reads such a picture as it is. The line colour is the author's, or the
most line-like vivid colour in the picture: of the vivid hues, the one whose
pixels lie in narrow strokes rather than filled areas -- or, on a light
picture with no vivid strokes, its black or dark lines. Pixels within a
tolerance of it are the strokes; stray specks are dropped; gaps up to a
share of the picture's width are closed (a morphological closing, which also
joins a stroke that stops short of the picture's edge to that edge); and
each pixel of a stroke is given to the nearest region either side, so a
thick stroke divides at its middle. A loose end that closes nothing simply
divides nothing. Regions under 1% of the picture fold into their
neighbours. What remains goes through the same checks, fitting and
geometric edits as any other plate guide.

The picture need not cover the whole sheet. Placed by ``placement`` (left,
top, width and height as shares of the main map's sheet), it defaults to
the box the land of a GeoJSON or shapefile import occupies -- a render of
those files covers their extent -- or to the whole sheet for a picture.
Outside it the plates are simulated, as round a regional import.
"""
from __future__ import annotations

import base64
import hashlib
import io
import warnings
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageOps

from .tectonic_guide import (MAX_PLATES, MIN_REGION_SHARE, MOTION_NOTE, components,
                             resize, validate_regions)

#: A JPEG is decoded straight to about DETECT_WIDTH by its own DCT scaling
#: (1/2, 1/4 or 1/8), so it is never held at full size and may be as large
#: as a 32,768 x 16,384 render. Any other picture is loaded whole and then
#: reduced, so it keeps PIL's own ceiling of twice its decompression-bomb
#: limit: about 16,384 x 10,900. Strokes are found at DETECT_WIDTH and the
#: plates drawn at WORK_WIDTH.
MAX_JPEG_PIXELS = 540_000_000
MAX_PIXELS = 178_000_000
DETECT_WIDTH = 4096
WORK_WIDTH = 2048
#: How far, in RGB, a pixel may be from the line colour and still be line.
DEFAULT_TOLERANCE = 90
TOLERANCE_RANGE = (10, 220)
#: Gaps up to this share of the picture's width are bridged.
DEFAULT_GAP = .04
GAP_RANGE = (0.0, .1)
#: Colour sampling: what counts as vivid, and how narrow a stroke is.
VIVID_SATURATION = 100
VIVID_VALUE = 60
STROKE_WIDTH_SHARE = .04
LINE_LIKE = .6
#: Dark lines (any hue, every channel under DARK_VALUE) are looked for only
#: on a picture whose median brightness is at least LIGHT_VALUE.
DARK_VALUE = 96
LIGHT_VALUE = 200
#: A matched blob whose box is smaller than this share of the width is a speck.
SPECK_SHARE = .006
PREVIEW_WIDTH = 960
#: A placed guide whose proportions differ from its box's by more than this
#: is still stretched to fit, and its card says so.
PROPORTION_WARNING = 1.08
PLACEMENT_KEYS = ("left", "top", "width", "height")
WHOLE_SHEET = {"left": 0.0, "top": 0.0, "width": 1.0, "height": 1.0}


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

def parse_colour(value: Any) -> Optional[Tuple[int, int, int]]:
    text = str(value or "").strip().lstrip("#")
    if len(text) != 6:
        return None
    try:
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def hex_colour(rgb: Sequence[int]) -> str:
    return "#%02x%02x%02x" % tuple(int(v) for v in rgb)


def normalise_placement(raw: Any) -> Optional[Dict[str, float]]:
    """A placement box as shares of the sheet, or None for the default."""
    if not isinstance(raw, Mapping):
        return None
    try:
        box = {key: float(raw[key]) for key in PLACEMENT_KEYS}
    except (KeyError, TypeError, ValueError):
        return None
    if not all(np.isfinite(list(box.values()))):
        return None
    box["width"] = min(1.0, max(.02, box["width"]))
    box["height"] = min(1.0, max(.02, box["height"]))
    box["left"] = min(1.0, max(-1.0, box["left"]))
    box["top"] = min(1.0 - .02, max(-box["height"] + .02, box["top"]))
    return {key: round(value, 6) for key, value in box.items()}


def options(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """The painted-lines settings an upload or recipe entry carries, checked;
    absent ones are left out so the reader picks its own."""
    out: Dict[str, Any] = {}
    colour = parse_colour(entry.get("line_colour"))
    if colour is not None:
        out["line_colour"] = hex_colour(colour)
    for key, low_high, cast in (("tolerance", TOLERANCE_RANGE, int), ("gap", GAP_RANGE, float)):
        try:
            value = cast(entry[key])
        except (KeyError, TypeError, ValueError):
            continue
        if np.isfinite(value):
            out[key] = min(low_high[1], max(low_high[0], value))
    placement = normalise_placement(entry.get("placement"))
    if placement is not None:
        out["placement"] = placement
    return out


def land_extent(land: np.ndarray) -> Optional[Dict[str, float]]:
    """The box the land occupies, as shares of the sheet. Longitude wraps:
    land across the seam is boxed across it, past the widest empty band."""
    land = np.asarray(land, bool)
    height, width = land.shape
    rows = np.nonzero(land.any(axis=1))[0]
    if not len(rows):
        return None
    columns = land.any(axis=0)
    if columns.all():
        left, span = 0, width
    else:
        empty = ~columns
        # The longest run of empty columns, round the seam.
        doubled = np.concatenate([empty, empty])
        best, best_end, run = 0, 0, 0
        for index, value in enumerate(doubled):
            run = run + 1 if value else 0
            if run > best:
                best, best_end = min(run, width), index
        left = (best_end + 1) % width
        span = width - best
    return {"left": round(left / width, 6), "top": round(rows[0] / height, 6),
            "width": round(span / width, 6),
            "height": round((rows[-1] + 1 - rows[0]) / height, 6)}


# ---------------------------------------------------------------------------
# Reading the picture
# ---------------------------------------------------------------------------

def decode(data: bytes | os.PathLike[str]) -> Tuple[np.ndarray, List[int]]:
    """The picture as RGB at most DETECT_WIDTH wide, and its own [h, w]."""
    import os
    from PIL import JpegImagePlugin
    is_path = isinstance(data, (str, os.PathLike))
    too_large = ("Use a painted plate map at least 8 pixels each way: a JPEG of at most "
                 "540 megapixels (32,768 x 16,384), or another picture of at most 178 "
                 "megapixels (16,384 x 10,900).")
    try:
        if is_path:
            with open(data, "rb") as head:
                magic = head.read(3)
        else:
            magic = data[:3]
        if magic == b"\xff\xd8\xff":
            # Opened by its own plugin: Image.open would refuse a JPEG past
            # PIL's bomb limit before draft() could decode it small.
            image, limit = JpegImagePlugin.JpegImageFile(data if is_path else io.BytesIO(data)), MAX_JPEG_PIXELS
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", Image.DecompressionBombWarning)
                image, limit = Image.open(data if is_path else io.BytesIO(data)), MAX_PIXELS
        with image:
            if image.width * image.height > limit or min(image.size) < 8:
                raise ValueError(too_large)
            original = [int(image.height), int(image.width)]
            if image.getexif().get(274) in {5, 6, 7, 8}:
                original.reverse()
            scale = min(1.0, DETECT_WIDTH / max(image.size))
            if scale < 1 and image.format == "JPEG":
                # Decoded at 1/2, 1/4 or 1/8 straight from the DCT: a 16k
                # JPEG never exists in memory at full size.
                image.draft("RGB", (max(8, int(image.width * scale)),
                                    max(8, int(image.height * scale))))
            image = ImageOps.exif_transpose(image)
            if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
                flat = Image.new("RGB", image.size, (255, 255, 255))
                flat.paste(image.convert("RGBA"), mask=image.convert("RGBA").getchannel("A"))
                image = flat
            image = image.convert("RGB")
            if max(image.size) > DETECT_WIDTH:
                factor = max(image.size) / DETECT_WIDTH
                image = image.resize((max(8, round(image.width / factor)),
                                      max(8, round(image.height / factor))),
                                     Image.Resampling.BOX, reducing_gap=2.0)
            return np.asarray(image, np.uint8), original
    except Image.DecompressionBombError as error:
        raise ValueError(too_large) from error
    except (OSError, SyntaxError) as error:
        raise ValueError("The painted plate map could not be read as a picture.") from error


def _small(rgb: np.ndarray, width: int) -> np.ndarray:
    import cv2
    if rgb.shape[1] <= width:
        return rgb
    height = max(2, round(rgb.shape[0] * width / rgb.shape[1]))
    return cv2.resize(rgb, (width, height), interpolation=cv2.INTER_AREA)


def small_keeping_lines(rgb: np.ndarray, width: int) -> np.ndarray:
    """The picture at most ``width`` across, each block of pixels standing as
    its most unlike pixel: a one-pixel, antialiased line survives the
    reduction in its own colour, where averaging fades it into the ground
    (a black hairline on white becomes a pale grey dotted run)."""
    if rgb.shape[1] <= width:
        return rgb
    k = int(np.ceil(rgb.shape[1] / width))
    rows, cols = (rgb.shape[0] // k) * k, (rgb.shape[1] // k) * k
    if rows < k:
        return _small(rgb, width)
    out = np.empty((rows // k, cols // k, 3), np.uint8)
    band = max(1, 4096 // k)  # block rows a pass, so a huge picture is read in strips
    for top in range(0, rows // k, band):
        part = rgb[top * k:min(rows, (top + band) * k), :cols].astype(np.int16)
        n = part.shape[0] // k
        blocks = part.reshape(n, k, cols // k, k, 3).transpose(0, 2, 1, 3, 4).reshape(n, cols // k, k * k, 3)
        apart = ((blocks - blocks.mean(axis=2, keepdims=True)) ** 2).sum(axis=3)
        pick = apart.argmax(axis=2)[..., None, None]
        out[top:top + n] = np.take_along_axis(blocks, pick, axis=2)[:, :, 0, :]
    return out


def line_colours(rgb: np.ndarray, limit: int = 5) -> List[Dict[str, Any]]:
    """Vivid colours in the picture, most line-like first.

    A painted boundary is a vivid colour in narrow strokes; a vivid sea or a
    brightly filled country is a wide area. Each candidate hue is opened
    with a disc STROKE_WIDTH_SHARE of the width across: what the opening
    removes lay in strokes. ``line_like`` is that share of the hue."""
    import cv2
    small = _small(rgb, 1024)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    hue = hsv[..., 0].astype(np.int16)
    vivid = (hsv[..., 1] >= VIVID_SATURATION) & (hsv[..., 2] >= VIVID_VALUE)
    total = vivid.size
    if vivid.sum() < total * .0005:
        return []
    bins = np.bincount(hue[vivid] // 6, minlength=30)
    size = max(5, int(round(small.shape[1] * STROKE_WIDTH_SHARE)) | 1)
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    chosen: List[int] = []
    found: List[Dict[str, Any]] = []
    for peak in np.argsort(bins)[::-1]:
        if bins[peak] < total * .0005 or len(chosen) >= limit:
            break
        if any(min(abs(int(peak) - c), 30 - abs(int(peak) - c)) <= 1 for c in chosen):
            continue
        chosen.append(int(peak))
        centre = int(peak) * 6 + 3
        distance = np.abs(hue - centre)
        mask = vivid & (np.minimum(distance, 180 - distance) <= 9)
        opened = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, disc) > 0
        strokes = mask & ~opened
        # Strokes run some way: scattered pixels of a hue (a fill's edge,
        # JPEG noise) are not lines.
        count, labels, stats, _ = cv2.connectedComponentsWithStats(strokes.astype(np.uint8), connectivity=8)
        reach = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
        runs = reach >= max(5, .02 * small.shape[1])
        runs[0] = False
        strokes = runs[labels]
        if not strokes.any():
            continue
        colour = np.median(small[strokes], axis=0)
        found.append({"hex": hex_colour(colour), "share": round(float(mask.mean()), 5),
                      "line_like": round(float(strokes.sum() / max(1, mask.sum())), 3),
                      "_score": float(strokes.sum())})
    found.sort(key=lambda row: (row["line_like"] >= LINE_LIKE, row["_score"]), reverse=True)
    for row in found:
        row.pop("_score")
    return found


def dark_lines(rgb: np.ndarray, light: Optional[np.ndarray] = None) -> List[Dict[str, Any]]:
    """Black or dark lines on an otherwise light picture, as a line colour
    candidate (none when the picture is not light, or the dark lies in
    filled areas rather than strokes). ``light``, when given, is where the
    picture should be light (the land of a river map whose sea is grey).

    Read only when no vivid colour lies in strokes: on a coloured render,
    dark coastlines and lettering are not the plate lines."""
    import cv2
    small = small_keeping_lines(rgb, 1024)
    value = small.max(axis=2)
    dark = value < DARK_VALUE
    area = np.ones(dark.shape, bool)
    if light is not None:
        area = cv2.resize(np.asarray(light, np.uint8), (dark.shape[1], dark.shape[0]),
                          interpolation=cv2.INTER_NEAREST) > 0
        if not area.any():
            return []
    if not .0005 < dark[area].mean() < .15 or float(np.median(value[area])) < LIGHT_VALUE:
        return []
    size = max(5, int(round(small.shape[1] * STROKE_WIDTH_SHARE)) | 1)
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    strokes = dark & ~(cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, disc) > 0)
    # An antialiased hairline is a dotted run of dark pixels: a stroke is
    # measured with its gaps of a pixel or two bridged.
    joined = cv2.dilate(strokes.astype(np.uint8), np.ones((5, 5), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
    reach = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    runs = reach >= max(5, .02 * small.shape[1])
    runs[0] = False
    strokes = runs[labels] & strokes
    if not strokes.any():
        return []
    return [{"hex": hex_colour(np.median(small[strokes], axis=0)), "share": round(float(dark.mean()), 5),
             "line_like": round(float(strokes.sum() / max(1, dark.sum())), 3)}]


def strokes(rgb: np.ndarray, colour: Sequence[int], tolerance: float) -> np.ndarray:
    """Pixels within ``tolerance`` (RGB distance) of the line colour, at
    WORK_WIDTH: a working cell is line where a quarter of it was."""
    import cv2
    target = np.asarray(colour, np.int32)
    mask = np.zeros(rgb.shape[:2], bool)
    for start in range(0, rgb.shape[0], 256):
        block = rgb[start:start + 256].astype(np.int32) - target
        mask[start:start + 256] = (block * block).sum(axis=2) <= int(tolerance) ** 2
    if rgb.shape[1] > WORK_WIDTH:
        height = max(2, round(rgb.shape[0] * WORK_WIDTH / rgb.shape[1]))
        mask = cv2.resize(mask.astype(np.uint8) * 255, (WORK_WIDTH, height),
                          interpolation=cv2.INTER_AREA) >= 64
    return mask


def _drop_specks(mask: np.ndarray) -> np.ndarray:
    """The strokes with pinholes filled (a JPEG's speckle inside a thick
    stroke) and stray specks of the line colour removed."""
    import cv2
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    padded = np.pad(mask.astype(np.uint8), 3, mode="edge")
    mask = (cv2.morphologyEx(padded, cv2.MORPH_CLOSE, disc) > 0)[3:-3, 3:-3]
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    if count <= 1:
        return mask
    reach = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    keep = reach >= max(3, SPECK_SHARE * mask.shape[1])
    keep[0] = False
    return keep[labels]


#: Lines are thinned and their ends found at this width; the bridges are
#: drawn back at the working width.
END_WIDTH = 1024
NEIGHBOURS = ((-1, 0), (0, 1), (1, 0), (0, -1), (-1, 1), (1, 1), (1, -1), (-1, -1))


def _ring(mask: np.ndarray) -> List[np.ndarray]:
    """The eight neighbours of every cell, clockwise from north; rows stop
    at the edges, columns wrap."""
    padded = np.pad(mask, ((1, 1), (0, 0)))
    north, south = padded[:-2], padded[2:]
    return [north, np.roll(north, -1, 1), np.roll(mask, -1, 1), np.roll(south, -1, 1),
            south, np.roll(south, 1, 1), np.roll(mask, 1, 1), np.roll(north, 1, 1)]


def thin(mask: np.ndarray) -> np.ndarray:
    """Zhang-Suen thinning of the strokes to lines one cell wide."""
    work = np.asarray(mask, bool).copy()
    for _ in range(64):
        changed = False
        for second in (False, True):
            p2, _p3, p4, _p5, p6, _p7, p8, _p9 = ring = _ring(work)
            degree = sum(point.astype(np.uint8) for point in ring)
            runs = sum((~ring[i] & ring[(i + 1) % 8]).astype(np.uint8) for i in range(8))
            block = (p2 & p4 & p8) | (p2 & p6 & p8) if second else (p2 & p4 & p6) | (p4 & p6 & p8)
            remove = work & (degree >= 2) & (degree <= 6) & (runs == 1) & ~block
            if remove.any():
                work[remove] = False
                changed = True
        if not changed:
            break
    return work


def line_ends(skeleton: np.ndarray, *, spur: int, apart: bool = False):
    """The ends of thinned lines, each with the way the line runs out of it.

    An end is a cell whose neighbours form one short run (a thinned line can
    finish in a little stair). An end that meets a branch within ``spur``
    steps is a burr thinning leaves on a thick stroke, not an end -- unless
    burrs are all that branch has besides one line, which is how a thick
    stroke's blunt end thins: a fork. That branch is the end. With
    ``apart`` the lines leaving a branch are told apart four-connected, so
    two that leave it diagonally side by side -- common where thin drawn
    lines cross -- are not taken for one."""
    import cv2
    height, width = skeleton.shape
    ring = _ring(skeleton)
    degree = sum(point.astype(np.uint8) for point in ring)
    runs = sum((~ring[i] & ring[(i + 1) % 8]).astype(np.uint8) for i in range(8))
    tips = skeleton & ((degree == 0) | ((runs == 1) & (degree <= 3)))
    branch = skeleton & (runs >= 3)
    _count, clusters = cv2.connectedComponents(branch.astype(np.uint8), connectivity=8)
    found, burrs = [], {}

    def heading(row, column, origin):
        away = np.array([row - origin[0], column - origin[1]], float)
        away[1] = (away[1] + width / 2) % width - width / 2
        norm = float(np.hypot(*away))
        return away / norm if norm else away

    for row, column in np.argwhere(tips):
        here, seen, burr = (int(row), int(column)), {(int(row), int(column))}, False
        for _ in range(spur):
            step = [(here[0] + dy, (here[1] + dx) % width) for dy, dx in NEIGHBOURS
                    if 0 <= here[0] + dy < height and skeleton[here[0] + dy, (here[1] + dx) % width]
                    and (here[0] + dy, (here[1] + dx) % width) not in seen]
            if not step:
                break
            seen.update(step)
            here = step[0]
            if branch[here]:
                burr = True
                burrs.setdefault(int(clusters[here]), []).append((int(row), int(column)))
                break
        if not burr:
            found.append(((int(row), int(column)), heading(row, column, here)))
    # Each cluster's cells, gathered in one pass over the sheet.
    clustered = np.argwhere(clusters) if burrs else np.empty((0, 2), np.int64)
    labels = clusters[clustered[:, 0], clustered[:, 1]]
    order = np.argsort(labels, kind="stable")
    clustered, labels = clustered[order], labels[order]
    for cluster, ends in burrs.items():
        first, past = np.searchsorted(labels, (cluster, cluster + 1))
        cells = clustered[first:past]
        members = {(int(r), int(c)) for r, c in cells}
        around = {(r + dy, (c + dx) % width) for r, c in members for dy, dx in NEIGHBOURS
                  if 0 <= r + dy < height and skeleton[r + dy, (c + dx) % width]} - members
        groups, left = 0, set(around)
        steps = NEIGHBOURS[:4] if apart else NEIGHBOURS
        while left:
            groups += 1
            stack = [left.pop()]
            while stack:
                r, c = stack.pop()
                joined = {(r + dy, (c + dx) % width) for dy, dx in steps} & left
                left -= joined
                stack.extend(joined)
        if groups - len(ends) <= 1:
            centre = cells.mean(axis=0)
            tip = np.mean(ends, axis=0)
            nearest = cells[int(np.argmin(np.hypot(*(cells - centre).T)))]
            found.append(((int(nearest[0]), int(nearest[1])), heading(tip[0], tip[1], centre)))
    return found


def _along(skeleton: np.ndarray, start: Tuple[int, int], limit: int) -> set:
    """The line cells within ``limit`` steps of ``start`` along the line."""
    height, width = skeleton.shape
    reached, frontier = {start}, [start]
    for _ in range(limit):
        following = []
        for row, column in frontier:
            for dy, dx in NEIGHBOURS:
                cell = (row + dy, (column + dx) % width)
                if 0 <= cell[0] < height and skeleton[cell] and cell not in reached:
                    reached.add(cell)
                    following.append(cell)
        if not following:
            break
        frontier = following
    return reached


def bridge(mask: np.ndarray, gap: float, *, wrap: bool, work_width: int = END_WIDTH,
           apart: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """The strokes with their gaps bridged, and the loose ends left over.

    Each end of a thinned line looks ahead (not behind it) for the nearest
    other line within ``gap`` of the width -- another line, or the far part
    of its own -- or the picture's edge, which closes a region as a line
    does (the left and right edges of a whole-world sheet wrap and do not).
    An end with nothing in reach is loose and divides nothing. Loose ends
    come back as [row, column] shares of the picture, for its preview.
    Ends are found at most ``work_width`` wide (boundary lines, already
    thin, pass their own width); ``apart`` is line_ends'."""
    import cv2
    small = mask
    if mask.shape[1] > work_width:
        height = max(2, round(mask.shape[0] * work_width / mask.shape[1]))
        small = cv2.resize(mask.astype(np.uint8) * 255, (work_width, height),
                           interpolation=cv2.INTER_AREA) >= 96
    height, width = small.shape
    scale = mask.shape[1] / width, mask.shape[0] / height
    skeleton = thin(small)
    # A thinned end stops about half the stroke's width short of the paint:
    # each end reaches that much further, so a gap is measured paint to paint.
    inset = cv2.distanceTransform(small.astype(np.uint8), cv2.DIST_L2, 3)
    points = np.argwhere(skeleton).astype(float)
    lines = mask.astype(np.uint8)
    thickness = max(2, int(round(2 * scale[0])))
    loose = []
    for (row, column), away in line_ends(skeleton, spur=max(3, width // 100), apart=apart):
        reach = gap * width + (2 * float(inset[row, column]) if gap > 0 else 0)
        targets = []
        if reach >= 1 and len(points):
            offset = points - (row, column)
            distance = np.hypot(offset[:, 0], offset[:, 1])
            near = np.nonzero((distance <= reach) & (offset @ away >= -.25 * distance))[0]
            if len(near):
                own = _along(skeleton, (row, column), int(2 * reach) + 2)
                for index in near[np.argsort(distance[near])]:
                    if (int(points[index][0]), int(points[index][1])) not in own:
                        targets.append((float(distance[index]), points[index]))
                        break
        edges = [(row + .5, (-.5, column)), (height - .5 - row, (height - .5, column))]
        if not wrap:
            edges += [(column + .5, (row, -.5)), (width - .5 - column, (row, width - .5))]
        for distance, cell in edges:
            facing = (np.array(cell) - (row, column)) @ away >= -.25 * distance
            if distance <= 1 or (distance <= reach and facing):
                targets.append((float(distance), np.array(cell)))
        if not targets:
            loose.append(((row + .5) / height, (column + .5) / width))
            continue
        distance, target = min(targets, key=lambda item: item[0])
        if distance <= 1:
            continue
        start = (int((column + .5) * scale[0]), int((row + .5) * scale[1]))
        end = (int(np.clip((target[1] + .5) * scale[0], 0, mask.shape[1] - 1)),
               int(np.clip((target[0] + .5) * scale[1], 0, mask.shape[0] - 1)))
        cv2.line(lines, start, end, 1, thickness=thickness)
    return lines > 0, np.array(loose, float).reshape(-1, 2)


def _nearest_fill(labels: np.ndarray, *, wrap: bool) -> np.ndarray:
    """Every line cell (0) takes the label of the nearest region cell."""
    import cv2
    pad = labels.shape[1] // 4 if wrap else 0
    work = np.pad(labels, ((0, 0), (pad, pad)), mode="wrap") if pad else labels
    lines = (work == 0).astype(np.uint8)
    _distance, nearest = cv2.distanceTransformWithLabels(
        lines, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    lookup = np.zeros(int(nearest.max()) + 1, np.int32)
    lookup[nearest[lines == 0]] = work[lines == 0]
    filled = lookup[nearest]
    return filled[:, pad:pad + labels.shape[1]] if pad else filled


def regions(lines: np.ndarray, *, wrap: bool) -> Tuple[np.ndarray, int, int]:
    """Plate ids from closed lines, the regions folded in, and the count."""
    labels, count = components(~lines, wrap=wrap)
    labels = labels.astype(np.int32)
    if count:
        sizes = np.bincount(labels.ravel(), minlength=count + 1)
        small = np.nonzero(sizes[1:] < MIN_REGION_SHARE * labels.size)[0] + 1
        labels[np.isin(labels, small)] = 0
        kept = [value for value in range(1, count + 1) if value not in set(small.tolist())]
    else:
        small, kept = np.array([], int), []
    if len(kept) < 2:
        raise ValueError(
            "The painted lines close fewer than two plate regions. Check the line colour, "
            "raise the colour tolerance or the gap bridging, or paint the lines right across.")
    if len(kept) > MAX_PLATES:
        raise ValueError(
            f"The painted lines close {len(kept)} plate regions; a plate map holds at most "
            f"{MAX_PLATES}. Lower the colour tolerance, or remove lines or lettering in the "
            "line colour.")
    lookup = np.zeros(count + 1, np.int32)
    for new, old in enumerate(kept, 1):
        lookup[old] = new
    filled = _nearest_fill(lookup[labels], wrap=wrap)
    return (filled - 1).astype(np.int16), len(kept), int(len(small))


# ---------------------------------------------------------------------------
# The guide
# ---------------------------------------------------------------------------

def picture_land(rgb: np.ndarray, lines: np.ndarray) -> Optional[Dict[str, float]]:
    """The box the land takes on a render, as shares of the picture, or None.

    The sea is the commonest colour round the picture's edge; land is what
    is neither sea nor painted line, once thin grid lines and lettering are
    opened away. None when the edge has no colour that covers a fifth of
    the picture -- a picture with no plain sea to measure by."""
    import cv2
    small = _small(rgb, 512).astype(np.int32)
    height, width = small.shape[:2]
    line = cv2.dilate(_fit_mask(lines, (height, width)).astype(np.uint8),
                      np.ones((5, 5), np.uint8)) > 0
    depth = max(2, min(height, width) // 50)
    edge = np.zeros((height, width), bool)
    edge[:depth] = edge[-depth:] = True
    edge[:, :depth] = edge[:, -depth:] = True
    edge &= ~line
    if not edge.any():
        return None
    codes = (small[..., 0] // 16) * 256 + (small[..., 1] // 16) * 16 + small[..., 2] // 16
    common = np.bincount(codes[edge].ravel()).argmax()
    sea_rgb = np.median(small[edge & (codes == common)], axis=0)
    sea = np.sqrt(((small - sea_rgb) ** 2).sum(axis=2)) < 40
    if sea.mean() < .2:
        return None
    land = (~sea & ~line).astype(np.uint8)
    land = cv2.morphologyEx(land, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)) > 0
    rows = np.nonzero(land.mean(axis=1) > .004)[0]
    columns = np.nonzero(land.mean(axis=0) > .004)[0]
    if not len(rows) or not len(columns):
        return None
    return {"left": columns[0] / width, "top": rows[0] / height,
            "width": (columns[-1] + 1 - columns[0]) / width,
            "height": (rows[-1] + 1 - rows[0]) / height}


def fit_to_land(rgb: np.ndarray, lines: np.ndarray, extent: Mapping[str, float],
                sheet_shape: Sequence[int]) -> Optional[Dict[str, float]]:
    """Where a render of the imported files sits on the sheet.

    The render's own land box is matched to the imported land's box: the
    picture is moved and stretched until the two boxes agree. None -- and
    the picture is taken to be the land's box -- when the render shows no
    plain sea, or the fit would stretch it by more than 15% one way more
    than the other, which a render of the same files does not need."""
    seen = picture_land(rgb, lines)
    if seen is None or seen["width"] < .05 or seen["height"] < .05:
        return None
    width = extent["width"] / seen["width"]
    height = extent["height"] / seen["height"]
    box = {"left": extent["left"] - seen["left"] * width,
           "top": extent["top"] - seen["top"] * height, "width": width, "height": height}
    picture_ratio = rgb.shape[1] / rgb.shape[0]
    box_ratio = (width * sheet_shape[1]) / max(1e-9, height * sheet_shape[0])
    if width > 1 or height > 1 or abs(np.log(picture_ratio / box_ratio)) > np.log(1.15):
        return None
    return normalise_placement(box)


def _place(ids: np.ndarray, sheet_shape: Sequence[int], box: Mapping[str, float]) -> np.ndarray:
    """The picture's plates on the sheet inside ``box``; -1 elsewhere."""
    height, width = (int(v) for v in sheet_shape)
    if box == WHOLE_SHEET:
        return resize(ids, width, height, whole_plates=True)
    x0 = int(round(box["left"] * width))
    y0 = int(round(box["top"] * height))
    box_w = max(1, min(width, int(round((box["left"] + box["width"]) * width)) - x0))
    box_h = max(1, int(round((box["top"] + box["height"]) * height)) - y0)
    placed = resize(ids, box_w, box_h, whole_plates=True)
    sheet = np.full((height, width), -1, np.int16)
    rows = np.arange(box_h) + y0
    inside = (rows >= 0) & (rows < height)
    columns = (np.arange(box_w) + x0) % width
    sheet[np.ix_(rows[inside], columns)] = placed[inside]
    return sheet


def read(data: bytes, filename: str, main_source: Mapping[str, Any],
         operations: Sequence[Mapping[str, Any]] = (),
         settings: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """A painted plate map read and fitted to the main map's sheet.

    Returns what world/tectonic_guide.read does -- ``plate_id`` on the
    cleaned sheet and the report -- plus ``painted``, what the previews are
    drawn from."""
    from .import_guides import GEOMETRIC_OPERATIONS
    from .import_workshop import apply_operations
    chosen = options(settings or {})
    rgb, original = decode(data)
    candidates = line_colours(rgb)
    if "line_colour" not in chosen and not (candidates and candidates[0]["line_like"] >= LINE_LIKE):
        # No vivid paint: black or dark lines on a light picture, such as a
        # plate map drawn for Boundary lines.
        candidates += dark_lines(rgb)
    detected = next((row for row in candidates if row["line_like"] >= LINE_LIKE), None)
    if "line_colour" in chosen:
        colour, colour_source = parse_colour(chosen["line_colour"]), "chosen"
    elif detected is not None:
        colour, colour_source = parse_colour(detected["hex"]), "detected"
    else:
        raise ValueError("No painted line colour could be found: no vivid colour on this "
                         "picture, and no dark one on a light picture, lies in narrow strokes. "
                         "Pick the colour your lines are painted in.")
    tolerance = float(chosen.get("tolerance", DEFAULT_TOLERANCE))
    gap = float(chosen.get("gap", DEFAULT_GAP))
    sheet_shape = np.shape(main_source["field"])
    vector = bool(main_source.get("vector"))
    found = _drop_specks(strokes(rgb, colour, tolerance))
    if not found.any():
        raise ValueError(f"Nothing on the picture is within the colour tolerance of "
                         f"{hex_colour(colour)}. Pick the line colour again or raise the tolerance.")
    extent = land_extent(np.asarray(main_source["field"]) > .5) if vector else None
    if "placement" in chosen:
        box, placement_source = chosen["placement"], "chosen"
    elif extent:
        fitted = fit_to_land(rgb, found, extent, sheet_shape)
        box, placement_source = (fitted, "fitted") if fitted else (extent, "land")
    else:
        box, placement_source = dict(WHOLE_SHEET), "sheet"
    if box["width"] >= 1.0 and box["height"] >= 1.0 and box["top"] <= 0 and box["left"] in (0, 0.0):
        box = dict(WHOLE_SHEET)
    wrap = box["width"] >= 1.0
    lines, loose = bridge(found, gap, wrap=wrap)
    ids, count, folded = regions(lines, wrap=wrap)
    work_shape = list(ids.shape)
    sheet = _place(ids, sheet_shape, box)
    covered = np.unique(sheet[sheet >= 0])
    if len(covered) != count:
        raise ValueError("A plate is too small to survive on the main map's sheet, or lies "
                         "outside it; paint broader plates or place the picture inside the map.")
    validate_regions(sheet, partial=True)
    moved = [step for step in operations if (step or {}).get("op") in GEOMETRIC_OPERATIONS]
    plate_id = apply_operations({"field": sheet}, moved)["field"].astype(np.int16)
    if len(np.unique(plate_id[plate_id >= 0])) != count:
        raise ValueError("A plate disappeared during fitting or cropping; review a guide covering the same area.")
    validate_regions(plate_id, partial=True)
    notes = ["Read as painted lines: thick strokes divided at their middles, gaps bridged "
             "and loose ends ignored."]
    if len(loose):
        one = len(loose) == 1
        notes.append(f"{len(loose)} loose end{'' if one else 's'} close{'s' if one else ''} "
                     f"nothing, so {'it divides' if one else 'they divide'} nothing; "
                     f"{'it is' if one else 'they are'} ringed in red on the lines picture.")
    if folded:
        notes.append(f"{folded} region{' was' if folded == 1 else 's were'} under 1% of the "
                     "picture and joined the plate beside it.")
    picture_ratio = original[1] / max(1, original[0])
    box_ratio = (box["width"] * sheet_shape[1]) / max(1e-9, box["height"] * sheet_shape[0])
    if abs(np.log(picture_ratio / box_ratio)) > np.log(PROPORTION_WARNING):
        notes.append(f"Its proportions ({picture_ratio:.2f}:1) differ from the area it is "
                     f"placed on ({box_ratio:.2f}:1), so it was stretched to fit. A picture "
                     "in another projection than longitude and latitude, such as Web "
                     "Mercator, does not line up by moving and stretching alone.")
    if box != WHOLE_SHEET:
        notes.append("Outside the placed picture the plates are simulated.")
    painted = {"line_colour": hex_colour(colour), "colour_source": colour_source,
               "tolerance": round(tolerance, 3), "gap": round(gap, 4),
               "placement": {key: float(box[key]) for key in PLACEMENT_KEYS},
               "placement_source": placement_source,
               "land_extent": extent,
               "vector": vector,
               "candidates": candidates, "stroke_share": round(float(found.mean()), 5),
               "bridged_share": round(float((lines & ~found).mean()), 5),
               "regions_folded": folded, "loose_ends": int(len(loose)),
               "working_shape": work_shape}
    if vector:
        painted["placement_degrees"] = degrees(box)
    report = {
        "kind": "tectonic", "label": "Tectonic plate map", "filename": str(filename),
        "format": "painted-lines", "read_as": "painted-lines", "plate_count": count,
        "shape": original, "fitted_to": list(plate_id.shape),
        "operations_repeated": [step["op"] for step in moved],
        "source_sha256": (__import__("world.upload_stream", fromlist=["sha256_of"]).sha256_of(data)),
        "summary": f"{count} plate regions from painted lines. {MOTION_NOTE}",
        "notes": notes, "painted": painted,
    }
    return {"plate_id": plate_id, "report": report,
            "painted": {"rgb": _small(rgb, PREVIEW_WIDTH), "strokes": found, "lines": lines, "loose": loose,
                        "box": box, "sheet_shape": list(sheet_shape), "wrap": wrap}}


def degrees(box: Mapping[str, float]) -> Dict[str, float]:
    """A placement on a longitude/latitude sheet, in degrees."""
    west = -180.0 + 360.0 * box["left"]
    return {"west": round(west, 3), "east": round(west + 360.0 * box["width"], 3),
            "north": round(90.0 - 180.0 * box["top"], 3),
            "south": round(90.0 - 180.0 * (box["top"] + box["height"]), 3)}


# ---------------------------------------------------------------------------
# Previews
# ---------------------------------------------------------------------------

def _png(pixels: np.ndarray) -> str:
    stream = io.BytesIO()
    Image.fromarray(np.asarray(pixels, np.uint8)).save(stream, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def _fit_mask(mask: np.ndarray, shape: Sequence[int]) -> np.ndarray:
    import cv2
    if mask.shape == tuple(shape):
        return mask
    return cv2.resize(mask.astype(np.uint8) * 255, (int(shape[1]), int(shape[0])),
                      interpolation=cv2.INTER_AREA) >= 64


STROKE_RGB = (255, 255, 255)
BRIDGE_RGB = (250, 190, 40)
END_RGB = (236, 72, 72)
COAST_RGB = (110, 220, 255)


def lines_picture(painted: Mapping[str, Any]) -> str:
    """The picture dimmed, the strokes read in white, the bridged gaps in
    amber and the loose ends ringed in red."""
    import cv2
    rgb = np.asarray(painted["rgb"])
    shape = rgb.shape[:2]
    found = _fit_mask(painted["strokes"], shape)
    lines = _fit_mask(painted["lines"], shape)
    picture = (rgb.astype(np.float32) * .45 + 40).astype(np.uint8)
    picture[lines & ~found] = BRIDGE_RGB
    picture[found] = STROKE_RGB
    radius = max(3, shape[1] // 120)
    for row, column in painted["loose"]:
        cv2.circle(picture, (int(column * shape[1]), int(row * shape[0])), radius, END_RGB,
                   thickness=max(1, radius // 3), lineType=cv2.LINE_AA)
    return _png(picture)


def align_picture(painted: Mapping[str, Any], land: np.ndarray,
                  operations: Sequence[Mapping[str, Any]] = ()) -> str:
    """The main map's land underneath, the picture placed over it at half
    strength with its lines read in white, and the box outlined: what the
    author moves and stretches until the two coastlines agree."""
    from .import_guides import GEOMETRIC_OPERATIONS
    from .import_workshop import apply_operations
    height, width = (int(v) for v in painted["sheet_shape"])
    box = painted["box"]
    x0 = int(round(box["left"] * width))
    y0 = int(round(box["top"] * height))
    box_w = max(1, min(width, int(round((box["left"] + box["width"]) * width)) - x0))
    box_h = max(1, int(round((box["top"] + box["height"]) * height)) - y0)
    rgb = np.asarray(Image.fromarray(np.asarray(painted["rgb"], np.uint8)).resize(
        (box_w, box_h), Image.Resampling.BILINEAR), np.float32)
    lines = _fit_mask(painted["lines"], (box_h, box_w))
    layer = np.zeros((height, width, 3), np.float32)
    cover = np.zeros((height, width), np.float32)
    rows = np.arange(box_h) + y0
    inside = (rows >= 0) & (rows < height)
    columns = (np.arange(box_w) + x0) % width
    index = np.ix_(rows[inside], columns)
    layer[index] = rgb[inside]
    layer[index] = np.where(lines[inside][..., None], np.float32(255), layer[index])
    cover[index] = np.where(lines[inside], 1.0, .5)
    edge = np.zeros((box_h, box_w), bool)
    edge[[0, -1], :] = edge[:, [0, -1]] = True
    cover[index] = np.where(edge[inside], 1.0, cover[index])
    layer[index] = np.where(edge[inside][..., None], np.float32(BRIDGE_RGB[0]), layer[index])
    moved = [step for step in operations if (step or {}).get("op") in GEOMETRIC_OPERATIONS]
    channels = [apply_operations({"field": layer[..., c]}, moved)["field"] for c in range(3)]
    layer = np.dstack(channels)
    cover = apply_operations({"field": cover}, moved)["field"]
    land = np.asarray(land, bool)
    if land.shape != layer.shape[:2]:
        land = np.asarray(Image.fromarray(land.astype(np.uint8) * 255).resize(
            (layer.shape[1], layer.shape[0]), Image.Resampling.NEAREST)) > 127
    # Just the placed picture and a margin round it, drawn large enough to
    # compare the two coastlines.
    rows = np.nonzero((cover > 0).any(axis=1))[0]
    columns = np.nonzero((cover > 0).any(axis=0))[0]
    if len(rows) and len(columns) == columns[-1] - columns[0] + 1:
        margin_r = max(4, len(rows) // 6)
        margin_c = max(4, len(columns) // 6)
        window = (slice(max(0, rows[0] - margin_r), min(cover.shape[0], rows[-1] + margin_r + 1)),
                  slice(max(0, columns[0] - margin_c), min(cover.shape[1], columns[-1] + margin_c + 1)))
        layer, cover, land = layer[window], cover[window], land[window]
    size = (PREVIEW_WIDTH, max(2, round(cover.shape[0] * PREVIEW_WIDTH / cover.shape[1])))
    layer = np.dstack([np.asarray(Image.fromarray(layer[..., c].astype(np.float32), mode="F").resize(
        size, Image.Resampling.BILINEAR)) for c in range(3)])
    cover = np.asarray(Image.fromarray(cover.astype(np.float32), mode="F").resize(
        size, Image.Resampling.BILINEAR))[..., None]
    land = np.asarray(Image.fromarray(land.astype(np.uint8) * 255).resize(
        size, Image.Resampling.NEAREST)) > 127
    base = np.where(land[..., None], np.float32([[[214, 200, 160]]]), np.float32([[[28, 46, 72]]]))
    picture = np.clip(base * (1 - cover) + layer * cover, 0, 255).astype(np.uint8)
    # The main map's own coastline on top, crisp, in cyan.
    coast = land & np.logical_or.reduce([np.roll(land, shift, axis) != land
                                        for shift in (-1, 1) for axis in (0, 1)])
    picture[coast] = COAST_RGB
    return _png(picture)

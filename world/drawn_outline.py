"""Maps drawn as lines on paper, and photographs of paper maps.

A pencil or ink map on plain paper paints land and sea the same colour: the
only coastline is the drawn line. A colour reader has nothing to separate, and
a photograph adds a table around the sheet, a lighting gradient across it and
the ruled lines of a notebook through the sea. This module answers three
questions in order:

* where is the sheet (`find_sheet`), and can it be squared up (`rectify`);
* what does the paper look like without its lighting (`flatten`);
* which of the regions the drawn lines enclose are land (`read_outline_map`).

Several photographed sheets combined into one import (world/import_mosaic.py)
cannot be squared up, because the author placed them as photographed: each
keeps only its paper (`sheet_backdrop`), and each is then judged and read on
its own (`sheets_evidence`, `read_outline_sheets`), exactly as one sheet is.

Land is decided from what a map draws *inside* land: names, borders, rivers.
The region that reaches the edge of the sheet and is nearly empty is the sea;
regions a coast encloses are land; a region that reaches the edge but carries
the detail of a country is land that runs off the sheet. Where that is a close
call the reader still picks one, and says how many calls were close, because
every region can be swapped with one click in the review.
"""

from __future__ import annotations

import hashlib
import math
from collections import OrderedDict
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np

#: How a drawn-outline reading is named wherever the app says what it did.
READING_LABEL = "Read as a drawn outline map"


def _ellipse(size: int) -> np.ndarray:
    size = max(1, int(size))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def _fill_holes(mask: np.ndarray) -> np.ndarray:
    """Everything the mask encloses, as seen from the image border."""
    padded = np.pad(mask.astype(np.uint8), 1)
    flood = padded.copy()
    cv2.floodFill(flood, None, (0, 0), 2)
    return (flood != 2)[1:-1, 1:-1]


def _order_corners(points: np.ndarray) -> np.ndarray:
    """Top-left, top-right, bottom-right, bottom-left."""
    points = np.asarray(points, np.float32).reshape(-1, 2)
    total = points.sum(axis=1)
    diff = points[:, 1] - points[:, 0]
    return np.float32([points[np.argmin(total)], points[np.argmin(diff)],
                       points[np.argmax(total)], points[np.argmax(diff)]])


def _quad(contour: np.ndarray) -> Optional[np.ndarray]:
    """Four corners that describe a (possibly torn or curled) sheet outline."""
    hull = cv2.convexHull(contour)
    perimeter = cv2.arcLength(hull, True)
    for epsilon in (0.01, 0.02, 0.03, 0.045, 0.06, 0.08):
        approx = cv2.approxPolyDP(hull, epsilon * perimeter, True)
        if len(approx) == 4:
            return _order_corners(approx)
        if len(approx) < 4:
            break
    box = cv2.boxPoints(cv2.minAreaRect(hull))
    return _order_corners(box)


def _polygon_mask(shape, corners) -> np.ndarray:
    mask = np.zeros(shape, np.uint8)
    cv2.fillPoly(mask, [np.round(corners).astype(np.int32)], 1)
    return mask.astype(bool)


def find_sheet(rgb: np.ndarray) -> Optional[Dict[str, Any]]:
    """The sheet of paper in a photograph, or None when there is no backdrop.

    Paper is the largest bright, nearly neutral region, and it has to look like
    a sheet: most of it filling a four-cornered outline, with a backdrop of a
    different brightness or colour around it. Flat digital pictures (masks,
    silhouettes, drawings exported from an app) have no backdrop and are
    returned as None, so nothing about them changes. Returns the sheet mask at
    full size, its four corners (top-left, top-right, bottom-right, bottom-
    left, in pixels) and whether those corners are clean enough to square the
    sheet up.
    """
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    height, width = rgb.shape[:2]
    if min(height, width) < 64:
        return None
    scale = min(1.0, 512.0 / max(height, width))
    small = (cv2.resize(rgb, (max(8, round(width * scale)), max(8, round(height * scale))),
                        interpolation=cv2.INTER_AREA) if scale < 1 else rgb)
    quantised = (small >> 3).astype(np.int32)
    keys = quantised[..., 0] * 1024 + quantised[..., 1] * 32 + quantised[..., 2]
    if np.unique(keys).size < 24:
        return None  # a flat, few-colour picture is not a photograph
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB).astype(np.float32)
    lightness = lab[..., 0]
    chroma = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
    score = np.clip(lightness - 2.5 * np.maximum(0, chroma - 24), 0, 255).astype(np.uint8)
    threshold, _ = cv2.threshold(score, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bright = score > threshold
    sh, sw = bright.shape
    kernel = max(3, round(min(sh, sw) * 0.025)) | 1
    closed = cv2.morphologyEx(bright.astype(np.uint8), cv2.MORPH_CLOSE, _ellipse(kernel))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=4)
    if count < 2:
        return None
    largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    sheet = _fill_holes(labels == largest)
    share = float(sheet.mean())
    if not 0.15 <= share <= 0.97:
        return None
    outside = ~sheet
    paper = sheet & bright
    if not paper.any() or not outside.any():
        return None
    paper_l = float(np.median(lightness[paper]))
    paper_c = float(np.median(chroma[paper]))
    back_l = float(np.median(lightness[outside]))
    back_ab = np.median(lab[outside][:, 1:], axis=0)
    paper_ab = np.median(lab[paper][:, 1:], axis=0)
    colour_gap = float(np.hypot(*(back_ab - paper_ab)))
    if paper_l < 140 or paper_c > 38:
        return None  # not paper: too dark or too colourful
    if paper_l - back_l < 22 and colour_gap < 18:
        return None  # no backdrop that differs from the paper
    contours, _ = cv2.findContours(sheet.astype(np.uint8), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    contour = max(contours, key=cv2.contourArea)
    hull_area = cv2.contourArea(cv2.convexHull(contour))
    if hull_area <= 0 or sheet.sum() / hull_area < 0.88:
        return None
    corners = _quad(contour)
    quad = _polygon_mask(sheet.shape, corners)
    union = np.count_nonzero(quad | sheet)
    fit = np.count_nonzero(quad & sheet) / max(union, 1)
    if fit < 0.86:
        return None  # a continent or blob, not a sheet
    full_corners = corners / scale if scale < 1 else corners
    mask = cv2.resize(sheet.astype(np.uint8) * 255, (width, height),
                      interpolation=cv2.INTER_LINEAR) >= 128
    return {"mask": mask, "corners": full_corners.astype(np.float32),
            "rectify": bool(fit >= 0.93), "share": round(share, 4), "fit": round(fit, 4)}


def punch_holes(rgb: np.ndarray, sheet: np.ndarray) -> np.ndarray:
    """Holes through the sheet near its edge that show the backdrop.

    Binder holes are round, a few percent of the sheet wide, near an edge and
    the backdrop's colour. Ink never is all four.
    """
    outside = ~sheet
    if not outside.any():
        return np.zeros(sheet.shape, bool)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    backdrop = np.median(lab[outside], axis=0)
    close = np.sqrt(np.sum((lab - backdrop) ** 2, axis=2)) < 28
    inside = cv2.erode(sheet.astype(np.uint8), _ellipse(3)).astype(bool)
    candidate = (close & inside).astype(np.uint8)
    count, labels, stats, centres = cv2.connectedComponentsWithStats(candidate, connectivity=8)
    area = float(sheet.sum())
    depth = cv2.distanceTransform(sheet.astype(np.uint8), cv2.DIST_L2, 3)
    reach = 0.16 * math.sqrt(area)
    holes = np.zeros(sheet.shape, bool)
    for index in range(1, count):
        x, y, w, h, pixels = map(int, stats[index])
        if not area * 0.00015 <= pixels <= area * 0.012:
            continue
        if max(w, h) > 1.6 * min(w, h) or pixels / (math.pi * (max(w, h) / 2) ** 2) < 0.6:
            continue
        cx, cy = centres[index]
        if depth[min(int(cy), sheet.shape[0] - 1), min(int(cx), sheet.shape[1] - 1)] > reach:
            continue
        holes |= labels == index
    return cv2.dilate(holes.astype(np.uint8), _ellipse(5)).astype(bool)


def rectify(rgb: np.ndarray, corners: np.ndarray, inset: float = 0.008,
            max_size: Tuple[int, int] = (2048, 2048)) -> Dict[str, Any]:
    """Square the sheet up with a perspective warp, trimming its very edge.

    The inset drops the paper's own edge and the shadow beside it, which are
    what a reader otherwise takes for a coast along the border of the map.
    Returns the warped picture, the homography from photo to sheet pixels and
    the sheet's size.
    """
    tl, tr, br, bl = np.asarray(corners, np.float32)
    out_w = max(np.hypot(*(tr - tl)), np.hypot(*(br - bl)))
    out_h = max(np.hypot(*(bl - tl)), np.hypot(*(br - tr)))
    shrink = min(1.0, max_size[0] / out_w, max_size[1] / out_h)
    out_w, out_h = max(16, int(round(out_w * shrink))), max(16, int(round(out_h * shrink)))
    margin = inset * min(out_w, out_h) + 1
    target = np.float32([[-margin, -margin], [out_w - 1 + margin, -margin],
                         [out_w - 1 + margin, out_h - 1 + margin], [-margin, out_h - 1 + margin]])
    matrix = cv2.getPerspectiveTransform(np.float32([tl, tr, br, bl]), target)
    warped = cv2.warpPerspective(rgb, matrix, (out_w, out_h), flags=cv2.INTER_AREA,
                                 borderMode=cv2.BORDER_REPLICATE)
    return {"rgb": warped, "matrix": matrix, "size": (out_w, out_h)}


def prepare_photo(rgb: np.ndarray) -> Optional[Dict[str, Any]]:
    """The sheet squared up, its holes and torn edges painted as blank paper.

    None when the picture is not a photographed sheet with clean corners
    and a plain backdrop. A rectangular pale highland can fit the sheet
    geometry; its surrounding terrain must not be cropped away as a table.
    """
    sheet = find_sheet(rgb)
    if (sheet is None or not sheet["rectify"]
            or not _plain_backdrop(rgb, ~sheet["mask"])):
        return None
    holes = punch_holes(rgb, sheet["mask"])
    warped = rectify(rgb, sheet["corners"])
    out_w, out_h = warped["size"]
    keep = sheet["mask"] & ~holes
    kept = cv2.warpPerspective(keep.astype(np.uint8), warped["matrix"], (out_w, out_h),
                               flags=cv2.INTER_NEAREST, borderValue=0).astype(bool)
    picture = warped["rgb"].copy()
    excluded = ~kept
    if excluded.any() and kept.any():
        lab = cv2.cvtColor(picture, cv2.COLOR_RGB2LAB)
        lightness = lab[..., 0][kept]
        bright = kept & (lab[..., 0] >= np.percentile(lightness, 40))
        paper = np.median(picture[bright], axis=0).astype(np.uint8)
        picture[excluded] = paper
    return {"rgb": picture, "matrix": warped["matrix"], "size": warped["size"],
            "corners": sheet["corners"], "excluded": excluded,
            "holes": int(cv2.connectedComponents(holes.astype(np.uint8))[0] - 1),
            "sheet_mask": sheet["mask"]}


#: Most of what surrounds a photographed sheet is one table or cloth: this
#: share of it within ``BACKDROP_DELTA`` (CIELAB) of its median colour. A pale
#: highland on a cropped relief map passes `find_sheet`'s tests, but what
#: surrounds it is sea, lowland and mountain (measured at most 0.68, against
#: 0.95 and more for tables and cloths).
BACKDROP_PLAIN_SHARE = 0.85
BACKDROP_DELTA = 25.0


def _plain_backdrop(rgb: np.ndarray, outside: np.ndarray) -> bool:
    scale = min(1.0, 512.0 / max(rgb.shape[:2]))
    size = (max(8, round(rgb.shape[1] * scale)), max(8, round(rgb.shape[0] * scale)))
    small = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    around = cv2.resize(outside.astype(np.uint8), size, interpolation=cv2.INTER_NEAREST).astype(bool) \
        if scale < 1 else outside
    if not around.any():
        return False
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB).astype(np.float32)[around]
    distance = np.sqrt(((lab - np.median(lab, axis=0)) ** 2).sum(axis=1))
    return float(np.mean(distance < BACKDROP_DELTA)) >= BACKDROP_PLAIN_SHARE


def sheet_backdrop(rgb: np.ndarray) -> Optional[Dict[str, Any]]:
    """Which pixels of a photographed sheet are paper, kept in the photo's own pixels.

    One section of a combined import (world/import_mosaic.py) cannot be
    squared up: the author placed it as it was photographed. Instead the table
    or cloth around the sheet and any punched holes are marked as no part of
    the map, with the paper's own edge and its shadow inset as `rectify` trims
    them. None when the picture is not a photographed sheet.
    """
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    sheet = find_sheet(rgb)
    if sheet is None:
        return None
    if not _plain_backdrop(rgb, ~sheet["mask"]) and not _patterned_paper_backdrop(rgb, sheet):
        return None
    holes = punch_holes(rgb, sheet["mask"])
    # Inside the sheet's four corners only, as squaring it up keeps: a glare
    # band or a pale object can join the paper's bright region beyond them.
    inside = sheet["mask"] & _polygon_mask(sheet["mask"].shape, sheet["corners"])
    inset = max(1, int(round(0.008 * min(rgb.shape[:2]))))
    paper = cv2.erode((inside & ~holes).astype(np.uint8),
                      _ellipse(2 * inset + 1)).astype(bool)
    if not paper.any():
        return None
    return {"paper": paper, "share": round(float(paper.mean()), 4),
            "holes": int(cv2.connectedComponents(holes.astype(np.uint8))[0] - 1)}


def _patterned_paper_backdrop(rgb, sheet):
    """A narrow cloth exception: clean sheet, drawn ink, repeated backdrop.

    Kept out of prepare_photo so a pale relief plateau still cannot trigger
    full-frame cropping. Irregular terrain and painted map fills fail these
    independent paper and repeated-texture checks.
    """
    if sheet["fit"] < 0.95:
        return False
    squared = rectify(rgb, sheet["corners"])["rgb"]
    evidence = drawn_evidence(squared, photographed=True)
    if not evidence["drawn"] or evidence["plain_share"] < 0.94:
        return False
    scale = min(1.0, 512 / max(rgb.shape[:2]))
    size = (round(rgb.shape[1] * scale), round(rgb.shape[0] * scale))
    grey = cv2.cvtColor(cv2.resize(rgb, size), cv2.COLOR_RGB2GRAY).astype(float)
    outside = ~cv2.resize(sheet["mask"].astype(np.uint8), size,
                         interpolation=cv2.INTER_NEAREST).astype(bool)
    # Remove illumination before testing repeat periods in either direction.
    texture = grey - cv2.GaussianBlur(grey, (0, 0), 12)
    if np.std(texture[outside]) < 8:
        return False
    for axis in (0, 1):
        for lag in range(8, min(81, size[1 - axis] // 3)):
            other = np.roll(texture, lag, axis=axis)
            valid = outside & np.roll(outside, lag, axis=axis)
            if axis == 0:
                valid[:lag] = False
            else:
                valid[:, :lag] = False
            if valid.sum() < 1000:
                continue
            a, b = texture[valid], other[valid]
            if np.std(a) > 8 and np.std(b) > 8 and np.corrcoef(a, b)[0, 1] > 0.85:
                return True
    return False


# ---------------------------------------------------------------------------
# Several sheets on one picture
# ---------------------------------------------------------------------------

#: A separate piece of a combined picture smaller than this share of all its
#: pieces is a scrap, not a sheet, and is not read.
MIN_SHEET_SHARE = 0.01


def separate_sheets(excluded: np.ndarray):
    """The separate pieces of paper on a picture of several (a combined import).

    Each is ``(x, y, width, height, mask)``: its bounding box and which pixels
    of that box are the piece. Sheets that touch or overlap are one piece,
    which is right: they are parts of one drawing.
    """
    paper = ~np.asarray(excluded, bool)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(paper.astype(np.uint8), connectivity=8)
    total = float(paper.sum())
    pieces = []
    for index in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[index])
        if area < max(64.0, MIN_SHEET_SHARE * total):
            continue
        pieces.append((x, y, w, h, labels[y:y + h, x:x + w] == index))
    return pieces


def _blank_paper(crop: np.ndarray, piece: np.ndarray) -> np.ndarray:
    """A piece's box with everything that is not the piece painted as its
    paper, the way `prepare_photo` paints punched holes and torn edges."""
    picture = np.ascontiguousarray(crop, dtype=np.uint8).copy()
    if piece.all() or not piece.any():
        return picture
    lightness = cv2.cvtColor(picture, cv2.COLOR_RGB2LAB)[..., 0]
    bright = piece & (lightness >= np.percentile(lightness[piece], 40))
    picture[~piece] = np.median(picture[bright], axis=0).astype(np.uint8)
    return picture


def sheets_evidence(rgb: np.ndarray, excluded: np.ndarray,
                    photographed: bool = False) -> Dict[str, Any]:
    """`drawn_evidence` for a picture of several sheets, each judged on its own.

    The picture counts as drawn when sheets holding most of its paper are.
    """
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    rows = []
    for x, y, w, h, piece in separate_sheets(excluded):
        crop = _blank_paper(rgb[y:y + h, x:x + w], piece)
        rows.append((float(piece.sum()), drawn_evidence(crop, ~piece, photographed)))
    if not rows:
        return {"drawn": False, "reason": "no sheet", "sheets": 0, "drawn_sheets": 0}
    total = sum(area for area, _ in rows)
    drawn = sum(area for area, evidence in rows if evidence["drawn"])

    def weighted(key: str) -> float:
        return sum(area * float(evidence.get(key) or 0.0) for area, evidence in rows) / max(total, 1.0)

    return {"drawn": bool(drawn >= 0.5 * total), "sheets": len(rows),
            "drawn_sheets": sum(1 for _, evidence in rows if evidence["drawn"]),
            "plain_share": round(weighted("plain_share"), 4),
            "ink_share": round(weighted("ink_share"), 5),
            "photographed": bool(photographed)}


# ---------------------------------------------------------------------------
# Lighting
# ---------------------------------------------------------------------------

def flatten(rgb: np.ndarray, excluded: Optional[np.ndarray] = None) -> Dict[str, np.ndarray]:
    """The picture measured against its own paper, lighting divided out.

    The paper's brightness is the local bright envelope (a closing wipes out
    anything narrower than the kernel, which every pen line is), smoothed.
    Dividing by it turns glare bands and shadows into flat paper and leaves
    ink as darkness. The paper's colour is estimated the same way, so a
    stroke's tint is measured against the paper beside it.
    """
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    height, width = lab.shape[:2]
    factor = max(1, int(round(max(height, width) / 640)))
    small = cv2.resize(lab, (max(8, width // factor), max(8, height // factor)),
                       interpolation=cv2.INTER_AREA)
    kernel = max(5, int(round(min(small.shape[:2]) * 0.045))) | 1
    envelope = cv2.morphologyEx(small[..., 0], cv2.MORPH_CLOSE,
                                cv2.getStructuringElement(cv2.MORPH_RECT, (kernel, kernel)))
    envelope = cv2.GaussianBlur(envelope.astype(np.float32), (0, 0), kernel / 3)
    tint_a = cv2.medianBlur(small[..., 1], kernel if kernel <= 255 else 255).astype(np.float32)
    tint_b = cv2.medianBlur(small[..., 2], kernel if kernel <= 255 else 255).astype(np.float32)
    # The lighting model: the envelope blurred until only illumination remains.
    lighting = cv2.GaussianBlur(envelope, (0, 0), min(small.shape[:2]) * 0.12)
    size = (width, height)
    envelope = cv2.resize(envelope, size, interpolation=cv2.INTER_LINEAR)
    lighting = cv2.resize(lighting, size, interpolation=cv2.INTER_LINEAR)
    tint_a = cv2.resize(tint_a, size, interpolation=cv2.INTER_LINEAR)
    tint_b = cv2.resize(tint_b, size, interpolation=cv2.INTER_LINEAR)
    lightness = lab[..., 0].astype(np.float32)
    darkness = np.clip(1 - lightness / np.maximum(envelope, 1), 0, 1)
    # Ink absorbs: a pixel is the paper times the ink's transmittance. Grey
    # pencil and black ink pass every channel alike; a blue ruling or a red
    # border does not, however faint it is and whatever colour the paper is.
    small_rgb = cv2.resize(rgb, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_AREA)
    paper_rgb = cv2.morphologyEx(small_rgb, cv2.MORPH_CLOSE,
                                 cv2.getStructuringElement(cv2.MORPH_RECT, (kernel, kernel)))
    paper_rgb = cv2.GaussianBlur(paper_rgb.astype(np.float32), (0, 0), kernel / 3)
    paper_rgb = cv2.resize(paper_rgb, size, interpolation=cv2.INTER_LINEAR)
    transmit = np.clip(rgb.astype(np.float32) / np.maximum(paper_rgb, 1), 0, 1.2)
    tint = transmit.max(axis=2) - transmit.min(axis=2)
    return {"darkness": darkness, "tint": tint, "envelope": envelope,
            "lighting": lighting, "lightness": lightness,
            "paper_a": tint_a, "paper_b": tint_b}


def _ink(flat: Dict[str, np.ndarray], sheet: np.ndarray) -> Dict[str, Any]:
    darkness = flat["darkness"]
    values = darkness[sheet]
    if not values.size:
        values = darkness.ravel()
    centre = float(np.median(values))
    spread = float(np.median(np.abs(values - centre))) * 1.4826
    threshold = float(np.clip(max(0.1, centre + 7 * spread), 0.1, 0.3))
    ink = (darkness > threshold) & sheet
    # A pen line is dark and grey; a ruled line or a coloured border is tinted.
    neutral = flat["tint"] < 0.05 + 0.3 * darkness
    return {"ink": ink, "neutral": ink & neutral, "coloured": ink & ~neutral, "darkness": darkness,
            "threshold": threshold, "noise": spread}


def _straight_lines(ink: np.ndarray, coloured: np.ndarray,
                    darkness: np.ndarray) -> Tuple[np.ndarray, np.ndarray, int]:
    """Ruled lines, margins and frames: long, straight runs across the sheet.

    Returns the pixels to take out of the ink, the pixels on a ruling that are
    pen rather than ruling, and how many lines there were. A ruling is tinted
    and faint; where a pencil line crosses or runs along it, the mixture is
    tinted too but darker than the ruling ever is, and stays pen. A neutral
    straight line (a ruled frame) goes except where another stroke crosses it.
    """
    height, width = ink.shape
    shortest = min(height, width)
    lines = cv2.HoughLinesP(ink.astype(np.uint8) * 255, 1, np.pi / 720,
                            threshold=max(30, int(shortest * 0.25)),
                            minLineLength=int(shortest * 0.4),
                            maxLineGap=max(3, int(shortest * 0.01)))
    remove = np.zeros(ink.shape, bool)
    pen = np.zeros(ink.shape, bool)
    frames = np.zeros(ink.shape, np.uint8)
    found = 0
    thickness = 3 if shortest < 1200 else 5
    for x1, y1, x2, y2 in ([] if lines is None else lines[:, 0]):
        x0, x3 = max(0, min(x1, x2) - 4), min(width, max(x1, x2) + 5)
        y0, y3 = max(0, min(y1, y2) - 4), min(height, max(y1, y2) + 5)
        band = np.zeros((y3 - y0, x3 - x0), np.uint8)
        cv2.line(band, (int(x1 - x0), int(y1 - y0)), (int(x2 - x0), int(y2 - y0)), 1, thickness)
        band = band.astype(bool)
        local_ink = ink[y0:y3, x0:x3]
        on = band & local_ink
        if not on.any():
            continue
        found += 1
        tinted = coloured[y0:y3, x0:x3][on]
        # A ruling is tinted or faint (a photo's blur can grey a thin blue
        # line); a ruled frame is drawn as dark as the map itself.
        if tinted.mean() >= 0.25 or np.median(darkness[y0:y3, x0:x3][on]) < 0.22:
            # The ruling's own darkness is steady along it; pen adds to it.
            local_dark = darkness[y0:y3, x0:x3]
            values = local_dark[on]
            middle = float(np.median(values))
            spread = float(np.median(np.abs(values - middle))) * 1.4826
            limit = float(np.clip(middle + max(0.05, 3 * spread), 0.12, 0.3))
            # Ink leaving the band on either side is a stroke crossing it.
            beyond = (local_ink & ~band).astype(np.uint8)
            crossing = cv2.dilate(beyond, _ellipse(thickness + 2)).astype(bool)
            remove[y0:y3, x0:x3] |= on & (local_dark < limit) & ~crossing
            pen[y0:y3, x0:x3] |= on & ((local_dark >= limit) | crossing)
        else:
            frames[y0:y3, x0:x3] |= band.astype(np.uint8)
    if frames.any():
        band = frames.astype(bool)
        beyond = (ink & ~band).astype(np.uint8)
        crossing = cv2.dilate(beyond, _ellipse(7)).astype(bool)
        remove |= band & ink & ~crossing
    return remove, pen & ~remove, found


def _thin(mask: np.ndarray, iterations: int = 40) -> np.ndarray:
    """Zhang-Suen thinning, vectorised: a one-pixel skeleton of the strokes."""
    image = np.pad(mask.astype(np.uint8), 1)
    for _ in range(iterations):
        changed = False
        for step in (0, 1):
            p2 = image[:-2, 1:-1]; p3 = image[:-2, 2:]; p4 = image[1:-1, 2:]
            p5 = image[2:, 2:]; p6 = image[2:, 1:-1]; p7 = image[2:, :-2]
            p8 = image[1:-1, :-2]; p9 = image[:-2, :-2]
            neighbours = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            ring = [p2, p3, p4, p5, p6, p7, p8, p9, p2]
            transitions = sum(((ring[i] == 0) & (ring[i + 1] == 1)).astype(np.uint8)
                              for i in range(8))
            if step == 0:
                a = p2 * p4 * p6
                b = p4 * p6 * p8
            else:
                a = p2 * p4 * p8
                b = p2 * p6 * p8
            centre = image[1:-1, 1:-1]
            remove = ((centre == 1) & (neighbours >= 2) & (neighbours <= 6)
                      & (transitions == 1) & (a == 0) & (b == 0))
            if remove.any():
                centre[remove] = 0
                changed = True
        if not changed:
            break
    return image[1:-1, 1:-1].astype(bool)


def _bridge_gaps(barriers: np.ndarray, reach: int, stroke: int) -> Tuple[np.ndarray, int]:
    """Join a coast's loose ends to the line they were heading for.

    A pencil skips; a closing large enough to jump every skip would also weld
    two coasts across a strait. So only the ends of long strokes are joined,
    only forward (within 65 degrees of the way the stroke was going), and only
    to ink that is not the stroke's own last stretch.
    """
    skeleton = _thin(barriers)
    if not skeleton.any():
        return barriers, 0
    count, labels, stats, _ = cv2.connectedComponentsWithStats(skeleton.astype(np.uint8), connectivity=8)
    padded = np.pad(skeleton.astype(np.uint8), 1)
    neighbours = sum(np.roll(np.roll(padded, dy, 0), dx, 1)
                     for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                     if dy or dx)[1:-1, 1:-1]
    ends = np.argwhere(skeleton & (neighbours == 1))
    long_enough = np.zeros(count, bool)
    lengths = np.bincount(labels.ravel(), minlength=count)
    long_enough[1:] = lengths[1:] >= 3 * reach
    out = barriers.astype(np.uint8).copy()
    height, width = skeleton.shape
    joined = 0
    offsets = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
    for y, x in ends:
        own_label = labels[y, x]
        if not long_enough[own_label]:
            continue
        # Walk back along the stroke: those pixels are its own, not a target.
        own = {(int(y), int(x))}
        frontier = [(int(y), int(x))]
        trail = []
        for _depth in range(int(reach * 2.5)):
            nxt = []
            for cy, cx in frontier:
                for dy, dx in offsets:
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < height and 0 <= nx < width and skeleton[ny, nx] \
                            and (ny, nx) not in own:
                        own.add((ny, nx))
                        nxt.append((ny, nx))
            if not nxt:
                break
            frontier = nxt
            trail.append(nxt[0])
        if len(trail) < 4:
            continue
        back = np.array(trail[min(len(trail) - 1, 8)], float)
        direction = np.array([y, x], float) - back
        norm = np.hypot(*direction)
        if norm == 0:
            continue
        direction /= norm
        y0, y1 = max(0, y - reach), min(height, y + reach + 1)
        x0, x1 = max(0, x - reach), min(width, x + reach + 1)
        window = barriers[y0:y1, x0:x1]
        candidates = np.argwhere(window)
        if not candidates.size:
            continue
        candidates = candidates + [y0, x0]
        vectors = candidates - [y, x]
        distance = np.hypot(vectors[:, 0], vectors[:, 1])
        with np.errstate(invalid="ignore", divide="ignore"):
            cosine = (vectors @ direction) / distance
        own_image = np.zeros((y1 - y0, x1 - x0), np.uint8)
        for oy, ox in own:
            if y0 <= oy < y1 and x0 <= ox < x1:
                own_image[oy - y0, ox - x0] = 1
        own_image = cv2.dilate(own_image, _ellipse(2 * stroke + 3))
        own_mask = own_image[candidates[:, 0] - y0, candidates[:, 1] - x0].astype(bool)
        # Ink right beside the end is the stroke itself, not somewhere to go.
        valid = (distance > stroke + 1) & (distance <= reach) & (cosine >= math.cos(math.radians(65)))
        valid &= ~own_mask
        if not valid.any():
            continue
        target = candidates[valid][np.argmin(distance[valid])]
        cv2.line(out, (int(x), int(y)), (int(target[1]), int(target[0])), 1, max(1, stroke))
        joined += 1
    return out.astype(bool), joined


# ---------------------------------------------------------------------------
# Choosing the reader
# ---------------------------------------------------------------------------

_CACHE: "OrderedDict[Tuple, Any]" = OrderedDict()


def _cached(kind: str, rgb: np.ndarray, extra: Tuple, compute):
    digest = hashlib.blake2b(np.ascontiguousarray(rgb).tobytes(), digest_size=16).hexdigest()
    key = (kind, rgb.shape, digest, extra)
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    value = compute()
    _CACHE[key] = value
    while len(_CACHE) > 6:
        _CACHE.popitem(last=False)
    return value


def drawn_evidence(rgb: np.ndarray, excluded: Optional[np.ndarray] = None,
                   photographed: bool = False) -> Dict[str, Any]:
    """Whether this sheet is a map drawn as lines on one colour of paper.

    Three things must hold. The paper must be one colour almost everywhere
    once the lighting is divided out (a painted map has fills; a glare band or
    a shadow is lighting, not a fill). What is drawn on it must be thin grey
    or black line work, not solid shapes. And the picture must be a real sheet
    rather than a clean digital line drawing, which the line-art reader
    already reads exactly — a photograph, a scan's paper texture, or a tinted
    page all count.
    """
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    extra = (None if excluded is None else hashlib.blake2b(
        np.packbits(excluded).tobytes(), digest_size=8).hexdigest(), bool(photographed))
    return _cached("evidence", rgb, extra,
                   lambda: _drawn_evidence(rgb, excluded, photographed))


def _drawn_evidence(rgb, excluded, photographed):
    height, width = rgb.shape[:2]
    if min(height, width) < 48:
        return {"drawn": False, "reason": "too small"}
    sheet = np.ones((height, width), bool) if excluded is None else ~excluded
    flat = flatten(rgb, excluded)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    # The paper's colour, and how much of the sheet is that colour.
    paper_a = float(np.median(flat["paper_a"][sheet]))
    paper_b = float(np.median(flat["paper_b"][sheet]))
    paper_chroma = math.hypot(paper_a - 128, paper_b - 128)
    tint_chroma = np.hypot(flat["paper_a"] - 128, flat["paper_b"] - 128)
    tint_gap = np.hypot(flat["paper_a"] - paper_a, flat["paper_b"] - paper_b)
    # Glare washes paper toward white: less chroma, same hue, is still paper.
    paper_coloured = (tint_gap < 9) | (tint_chroma < min(8.0, paper_chroma * 0.6 + 3))
    # Fills darker than the lighting allows are painted, not lit.
    lit = flat["envelope"] / np.maximum(flat["lighting"], 1) > 0.8
    plain = paper_coloured & lit
    plain_share = float(np.mean(plain[sheet]))
    ink = _ink(flat, sheet)
    # Solid shapes: dark against the lighting model and thick.
    solid = (flat["lightness"] / np.maximum(flat["lighting"], 1) < 1 - max(0.25, ink["threshold"])) & sheet
    depth = cv2.distanceTransform(solid.astype(np.uint8), cv2.DIST_L2, 3)
    thick_limit = max(3.0, min(height, width) * 0.007)
    solid_share = float(np.mean(depth[sheet] > thick_limit))
    neutral_share = float(np.mean(ink["neutral"][sheet]))
    envelope = flat["envelope"][sheet]
    unevenness = float((np.percentile(envelope, 97) - np.percentile(envelope, 3))
                       / max(np.median(envelope), 1))
    real_sheet = bool(photographed or paper_chroma > 5 or unevenness > 0.035
                      or ink["noise"] > 0.004)
    # Line work, not tone: at least one long connected line, as a coast is
    # (grain and texture are a scatter of short specks).
    strokes = ink["neutral"]
    strength = float(np.percentile(ink["darkness"][strokes], 90)) if strokes.any() else 0.0
    longest = 0.0
    if strokes.any():
        count, _labels, stats, _ = cv2.connectedComponentsWithStats(strokes.astype(np.uint8), connectivity=8)
        if count > 1:
            extent = np.maximum(stats[1:, cv2.CC_STAT_WIDTH], stats[1:, cv2.CC_STAT_HEIGHT])
            longest = float(extent.max()) / max(height, width)
    # Paper is white, cream, buff or grey. A strongly coloured "page" is a
    # painted sea, and white shapes on it are painted land, not glare. And
    # paper is one tone under its lighting: a surface whose brightness spans
    # most of the range is a picture of heights, however smooth.
    drawn = bool(real_sheet and paper_chroma <= 28 and plain_share >= 0.86
                 and unevenness <= 0.6 and strength >= 0.2 and longest >= 0.15
                 and solid_share < 0.006 and 0.003 <= neutral_share <= 0.25)
    return {"drawn": drawn, "plain_share": round(plain_share, 4),
            "stroke_strength": round(strength, 3), "longest_line": round(longest, 3),
            "solid_share": round(solid_share, 5), "ink_share": round(neutral_share, 5),
            "paper_chroma": round(paper_chroma, 2), "unevenness": round(unevenness, 4),
            "photographed": bool(photographed), "real_sheet": real_sheet}


# ---------------------------------------------------------------------------
# The reader
# ---------------------------------------------------------------------------

def read_outline_map(rgb: np.ndarray, excluded: Optional[np.ndarray] = None,
                     samples=()) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """Land, the regions it was decided on, and what the reading found.

    ``samples`` are (x, y, "land"|"water") in pixels: a marked point settles
    its region. The region raster numbers every region from 1, with 0 for
    pixels outside the sheet; each region is wholly land or wholly sea, so a
    review can swap one by its number.
    """
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    extra = (None if excluded is None else hashlib.blake2b(
        np.packbits(excluded).tobytes(), digest_size=8).hexdigest(),
        tuple(tuple(s) for s in samples))
    land, regions, info = _cached("reading", rgb, extra,
                                  lambda: _read_outline_map(rgb, excluded, samples))
    return land.copy(), regions.copy(), dict(info)


def _read_outline_map(rgb, excluded, samples):
    height, width = rgb.shape[:2]
    sheet = np.ones((height, width), bool) if excluded is None else ~np.asarray(excluded, bool)
    shortest = min(height, width)
    flat = flatten(rgb, excluded)
    ink = _ink(flat, sheet)
    ruling, pen, ruled = _straight_lines(ink["ink"], ink["coloured"], flat["darkness"])
    barriers = (ink["neutral"] | pen) & ~ruling
    area = float(sheet.sum())
    # Specks: JPEG noise and paper grain, and whatever the sheet's edge left.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(barriers.astype(np.uint8), connectivity=8)
    small = stats[:, cv2.CC_STAT_AREA] < max(5, area * 0.000012)
    small[0] = False
    edge = np.zeros(sheet.shape, bool)
    edge_band = max(2, int(shortest * 0.012))
    edge[:edge_band] = edge[-edge_band:] = True
    edge[:, :edge_band] = edge[:, -edge_band:] = True
    edge |= cv2.dilate((~sheet).astype(np.uint8), _ellipse(2 * edge_band + 1)).astype(bool)
    near_edge = np.zeros(count, bool)
    near_edge[np.unique(labels[edge & barriers])] = True
    near_edge &= stats[:, cv2.CC_STAT_AREA] < area * 0.0006
    near_edge[0] = False
    barriers &= ~(small | near_edge)[labels]
    # Stroke width, and how far a skipped stretch of pencil may be bridged.
    depth = cv2.distanceTransform(barriers.astype(np.uint8), cv2.DIST_L2, 3)
    stroke = float(np.clip(2 * np.percentile(depth[barriers], 85), 1, 12)) if barriers.any() else 2.0
    gap = int(np.clip(round(stroke * 0.8) + 1, 1, max(2, shortest * 0.006)))
    closed = cv2.morphologyEx(barriers.astype(np.uint8), cv2.MORPH_CLOSE,
                              _ellipse(2 * gap + 1)).astype(bool)
    reach = int(max(6, shortest * 0.04))
    closed, joined = _bridge_gaps(closed, reach, max(1, int(round(stroke))))
    free = sheet & ~closed
    count, labels, stats, _ = cv2.connectedComponentsWithStats(free.astype(np.uint8), connectivity=4)
    sizes = stats[:, cv2.CC_STAT_AREA].astype(float)
    tiny = sizes < max(24.0, area * 0.00018)
    tiny[0] = True
    big = np.where(tiny[labels], 0, labels).astype(np.int32)
    ids = np.flatnonzero(~tiny)
    if not ids.size:
        empty = np.zeros((height, width), bool)
        return empty, sheet.astype(np.int32), {"regions": 0, "reason": "no enclosed paper"}
    # Every pixel belongs to its nearest real region: strokes split down the
    # middle, letters and the holes in them go to what they are written on.
    source = (big == 0).astype(np.uint8)
    _, nearest = cv2.distanceTransformWithLabels(source, cv2.DIST_L2, 3,
                                                 labelType=cv2.DIST_LABEL_PIXEL)
    lookup = np.zeros(int(nearest.max()) + 1, np.int32)
    lookup[nearest[big > 0]] = big[big > 0]
    owner = lookup[nearest]
    owner[~sheet] = 0
    # Detail: ink with one region on every side of it is writing or drawing
    # inside that region; ink with two regions beside it is a coast or a
    # border between them. Judged pixel by pixel, so a name that touches a
    # coast still counts for the country it names.
    detail_pixels = np.zeros(count, float)
    marks = (barriers | (tiny[labels] & free)) & sheet
    radius = int(round(stroke)) + 2
    free_owner = np.where(big > 0, owner, 0).astype(np.float32)
    window = _ellipse(2 * radius + 1)
    highest = cv2.dilate(free_owner, window)
    lowest = -cv2.dilate(-np.where(free_owner > 0, free_owner, np.float32(1e9)), window)
    alone = marks & (((highest > 0) & (highest == lowest)) | (highest == 0))
    detail_pixels += np.bincount(owner[alone], minlength=count)[:count]
    coloured = ink["coloured"] & ~ruling & ~pen & sheet
    detail_pixels += np.bincount(owner[coloured], minlength=count)[:count]
    region_area = np.bincount(owner[owner > 0], minlength=count)[:count].astype(float)
    density = detail_pixels / np.maximum(region_area, 1)
    # Which regions reach the edge of the sheet.
    rim = np.zeros(sheet.shape, bool)
    rim[:2] = rim[-2:] = True
    rim[:, :2] = rim[:, -2:] = True
    rim |= cv2.dilate((~sheet).astype(np.uint8), _ellipse(5)).astype(bool)
    rim_pixels = np.bincount(owner[rim & sheet], minlength=count)[:count]
    touches_rim = rim_pixels > max(3, stroke * 2)
    # Neighbours across a stroke.
    neighbours: Dict[int, set] = {int(i): set() for i in ids}
    stroke_pixels = closed & sheet
    if stroke_pixels.any():
        grown = cv2.dilate(owner.astype(np.float32), np.ones((3, 3), np.uint8)).astype(np.int64)
        shrunk = -cv2.dilate(-owner.astype(np.float32), np.ones((3, 3), np.uint8))
        shrunk = shrunk.astype(np.int64)
        boundary = (grown != shrunk) & (shrunk > 0)
        pairs = np.unique(np.stack([grown[boundary], shrunk[boundary]], axis=1), axis=0)
        for a, b in pairs:
            if a != b and int(a) in neighbours and int(b) in neighbours:
                neighbours[int(a)].add(int(b))
                neighbours[int(b)].add(int(a))
    land_class = np.zeros(count, bool)
    uncertain = 0
    border_ids = [int(i) for i in ids if touches_rim[i]]
    if border_ids:
        largest = max(region_area[i] for i in border_ids)
        roomy = [i for i in border_ids if region_area[i] >= 0.25 * largest]
        sea = min(roomy, key=lambda i: (density[i], -region_area[i]))
    else:
        sea = int(ids[np.argmax(region_area[ids])])
    sea_density = float(density[sea])
    # What "detailed" means on this sheet: several times the sea's own marks,
    # and at least a name's worth of ink for a region of its size.
    floor = 0.006
    for i in ids:
        i = int(i)
        if i == sea:
            continue
        if touches_rim[i]:
            limit = max(floor, 3.5 * sea_density)
            land_class[i] = density[i] >= limit
            if 0.5 * limit <= density[i] <= 2 * limit:
                uncertain += 1
        else:
            land_class[i] = True
    # An empty closed loop inside land is a lake.
    detailed = [float(density[i]) for i in ids if land_class[i]]
    typical = float(np.median(detailed)) if detailed else floor
    lakes = 0
    for i in ids:
        i = int(i)
        if not land_class[i] or touches_rim[i] or not neighbours[i]:
            continue
        if density[i] < min(floor * 0.35, typical * 0.15) and region_area[i] < area * 0.03 \
                and all(land_class[j] for j in neighbours[i]):
            land_class[i] = False
            lakes += 1
    for x, y, kind in samples or ():
        x, y = int(x), int(y)
        if 0 <= y < height and 0 <= x < width and owner[y, x] > 0:
            land_class[owner[y, x]] = kind == "land"
    land = land_class[owner] & sheet
    # Renumber regions 1..n so the review's raster stays compact.
    renumber = np.zeros(count, np.int32)
    renumber[ids] = np.arange(1, ids.size + 1, dtype=np.int32)
    regions = renumber[owner]
    info = {"regions": int(ids.size), "land_regions": int(land_class[ids].sum()),
            "sea_regions": int((~land_class[ids]).sum()), "lakes": lakes,
            "uncertain_regions": int(uncertain), "stroke_width": round(stroke, 2),
            "ruled_lines": int(ruled), "bridged_gaps": int(joined),
            "ink_threshold": round(ink["threshold"], 3)}
    return land, regions, info


def read_outline_sheets(rgb: np.ndarray, excluded: np.ndarray,
                        samples=()) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """`read_outline_map` for a picture of several sheets: each sheet read on its own.

    A combined import lays photographed sheets side by side with nothing
    between them. Each has its own paper, its own sea reaching its own edge
    and its own coasts, so each is read exactly as a single photographed sheet
    is; the regions are numbered across all of them.
    """
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    height, width = rgb.shape[:2]
    land = np.zeros((height, width), bool)
    regions = np.zeros((height, width), np.int32)
    totals = {"regions": 0, "land_regions": 0, "sea_regions": 0, "lakes": 0,
              "uncertain_regions": 0, "ruled_lines": 0, "bridged_gaps": 0}
    strokes = []
    offset = 0
    pieces = separate_sheets(excluded)
    for x, y, w, h, piece in pieces:
        crop = _blank_paper(rgb[y:y + h, x:x + w], piece)
        local = [(int(sx) - x, int(sy) - y, kind) for sx, sy, kind in samples or ()
                 if x <= int(sx) < x + w and y <= int(sy) < y + h and piece[int(sy) - y, int(sx) - x]]
        piece_land, piece_regions, info = read_outline_map(crop, ~piece, local)
        land[y:y + h, x:x + w] |= piece_land & piece
        numbered = (piece_regions > 0) & piece
        regions[y:y + h, x:x + w][numbered] = piece_regions[numbered] + offset
        offset += int(piece_regions[numbered].max()) if numbered.any() else 0
        for key in totals:
            totals[key] += int(info.get(key) or 0)
        if info.get("stroke_width"):
            strokes.append(float(info["stroke_width"]))
    return land, regions, {**totals, "sheets": len(pieces),
                           "stroke_width": round(float(np.median(strokes)), 2) if strokes else 0.0}


def regions_from_mask(land: np.ndarray, excluded: Optional[np.ndarray] = None) -> np.ndarray:
    """Regions for any reading: each landmass and each body of water."""
    land = np.asarray(land, bool)
    sheet = np.ones(land.shape, bool) if excluded is None else ~np.asarray(excluded, bool)
    count_land, land_labels = cv2.connectedComponents((land & sheet).astype(np.uint8), connectivity=8)
    count_water, water_labels = cv2.connectedComponents((~land & sheet).astype(np.uint8), connectivity=4)
    regions = np.where(land, land_labels, np.where(water_labels > 0, water_labels + count_land - 1, 0))
    regions[~sheet] = 0
    return regions.astype(np.int32)


def encode_regions(regions: np.ndarray) -> np.ndarray:
    """Region numbers as RGB pixels (low byte red), for a PNG a browser reads."""
    values = np.asarray(regions, np.int64)
    return np.stack([values & 255, (values >> 8) & 255, (values >> 16) & 255],
                    axis=-1).astype(np.uint8)


def sheet_fraction(corners, shape, x: float, y: float) -> Optional[Tuple[float, float]]:
    """Where a point of the photo lands on the squared-up sheet, as fractions."""
    source = np.float32(corners)
    target = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]])
    matrix = cv2.getPerspectiveTransform(source, target)
    point = cv2.perspectiveTransform(np.float32([[[x * shape[1], y * shape[0]]]]), matrix)[0, 0]
    return float(point[0]), float(point[1])

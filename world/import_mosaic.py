"""Several map files of one world, combined into one picture.

An author who scanned a map in quarters, or drew a continent across four
sheets, has *sections* of one world. This module places them on one sheet
and blends them into a single picture that the ordinary import reads like
any other map (world/import_workshop.py), so everything after it -- the
coastline reading, the interview, "what is this import for", the guide
layers -- works on the combined picture unchanged.

Placement, per section, is a transform from that file's own pixels (as it
opens, EXIF orientation applied) into the *mosaic* plane::

    q = R(rotation) . diag(scale, scale * aspect) . p + (x, y)

or, where a perspective correction was well-conditioned enough to keep, a
3x3 ``matrix`` that replaces it. The plane's unit is a pixel of the anchor
section, which sits at the identity.

Where sections overlap, placement is found automatically: SIFT features on a
bounded working copy, Lowe's ratio test, a RANSAC similarity (scale, rotation,
translation) per pair, a check that the two pictures actually agree where the
fit lays them over each other, and a least-squares solve over every reliable
pair so a loop of four quarters closes. Sections that match nothing are
reported as unmatched and left for the author to place by hand, by grid or by
latitude and longitude.

The combined picture keeps the parts no section covers as *unknown*: fully
transparent, with the neighbouring colours smeared into them so the readers'
statistics are not skewed, and a PNG text chunk (``MOSAIC_PNG_KEY``) that
tells the importer the transparency means "no section here" rather than
"this is a land silhouette". The importer then reads those parts as neither
land nor sea -- generated with the world's surroundings when the map is
placed within a larger world -- or as sea when the author says so.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo

SCHEMA_VERSION = 1

#: The PNG text chunk that marks a combined picture. Its value is JSON
#: ``{"schema_version", "gaps"}``; see ``mosaic_marker``.
MOSAIC_PNG_KEY = "cartovox-mosaic"
GAP_MODES = ("unknown", "sea")
BLEND_MODES = ("feather", "best", "stack")

MAX_SECTIONS = 12
#: Long side of the copy features are found on. Enough for a scanned
#: quarter's coastline corners and lettering, small enough that twelve
#: sections match in seconds.
MATCH_SIDE = 1600
SIFT_FEATURES = 6000
#: The combined picture's ceiling: 8,192 px on its long side and a pixel
#: budget that keeps the blend's working memory near a few hundred MB.
MAX_MOSAIC_SIDE = 8192
MAX_MOSAIC_PIXELS = 24_000_000
#: The sections, each pre-scaled to the output, may hold at most this many
#: times the output's pixels between them; beyond it the output shrinks.
MAX_SECTION_PIXEL_SHARE = 2.0
MAX_SECTION_PIXELS = 80_000_000
STRIP_ROWS = 256

# Matching thresholds. A pair is *matched* only when every one holds.
RATIO_TEST = 0.75
RANSAC_PIXELS = 3.0            # reprojection tolerance, working pixels
MIN_INLIERS = 20
MIN_INLIER_RATIO = 0.25        # of the matches that passed the ratio test
MIN_SPREAD = 0.01              # inliers' bounding box, share of the smaller picture
MIN_AGREEMENT = 0.45           # normalised cross-correlation where they overlap
MIN_OVERLAP = 0.005            # overlap, share of the smaller picture
SCALE_RANGE = (1 / 12, 12.0)
# A perspective fit replaces the similarity only when it is this much better
# and stays close to a similarity at the section's corners.
HOMOGRAPHY_GAIN = 0.6          # RMS residual must fall below this share
HOMOGRAPHY_MIN_RMS = 1.5       # full-resolution pixels; below it, nothing to fix
HOMOGRAPHY_MAX_W = 0.08        # |1 - w| at the corners
HOMOGRAPHY_MAX_SHEAR = 1.25    # ratio of the affine part's singular values


# ---------------------------------------------------------------------------
# Transforms
# ---------------------------------------------------------------------------

IDENTITY = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "aspect": 1.0}


def normalise_transform(raw: Any) -> Dict[str, Any]:
    """A placement as the browser or a recipe sent it, bounded and finite."""
    raw = raw if isinstance(raw, Mapping) else {}

    def number(key: str, default: float, low: float, high: float) -> float:
        try:
            value = float(raw.get(key, default))
        except (TypeError, ValueError):
            value = default
        if not math.isfinite(value):
            value = default
        return float(min(high, max(low, value)))

    out: Dict[str, Any] = {
        "x": number("x", 0.0, -1e7, 1e7),
        "y": number("y", 0.0, -1e7, 1e7),
        "scale": number("scale", 1.0, 1e-3, 1e3),
        "rotation": number("rotation", 0.0, -3600.0, 3600.0),
        "aspect": number("aspect", 1.0, 1e-2, 1e2),
    }
    matrix = raw.get("matrix")
    if isinstance(matrix, Sequence) and len(matrix) == 3:
        try:
            values = np.asarray(matrix, dtype=float)
        except (TypeError, ValueError):
            values = None
        if values is not None and values.shape == (3, 3) \
                and np.isfinite(values).all() and abs(values[2, 2]) > 1e-9:
            values = values / values[2, 2]
            if abs(np.linalg.det(values[:2, :2])) > 1e-9:
                out["matrix"] = [[round(float(v), 10) for v in row] for row in values]
    return out


def transform_matrix(transform: Mapping[str, Any]) -> np.ndarray:
    """The 3x3 matrix taking a section's pixels to the mosaic plane."""
    if transform.get("matrix") is not None:
        return np.asarray(transform["matrix"], dtype=float)
    theta = math.radians(float(transform.get("rotation", 0.0)))
    scale = float(transform.get("scale", 1.0))
    aspect = float(transform.get("aspect", 1.0))
    c, s = math.cos(theta), math.sin(theta)
    return np.array([
        [scale * c, -scale * aspect * s, float(transform.get("x", 0.0))],
        [scale * s, scale * aspect * c, float(transform.get("y", 0.0))],
        [0.0, 0.0, 1.0]])


def similarity_from_matrix(matrix: np.ndarray) -> Dict[str, float]:
    """The nearest similarity to an affine 2x3/3x3, as a transform."""
    a, b = float(matrix[0, 0]), float(matrix[1, 0])
    return {"x": float(matrix[0, 2]), "y": float(matrix[1, 2]),
            "scale": math.hypot(a, b),
            "rotation": math.degrees(math.atan2(b, a)), "aspect": 1.0}


def _apply(matrix: np.ndarray, points: np.ndarray) -> np.ndarray:
    points = np.asarray(points, dtype=float).reshape(-1, 2)
    homogeneous = np.hstack([points, np.ones((len(points), 1))]) @ matrix.T
    return homogeneous[:, :2] / homogeneous[:, 2:3]


def corners(width: int, height: int) -> np.ndarray:
    return np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=float)


def _round_transform(transform: Mapping[str, Any]) -> Dict[str, Any]:
    out = {"x": round(float(transform["x"]), 4), "y": round(float(transform["y"]), 4),
           "scale": round(float(transform["scale"]), 8),
           "rotation": round(float(transform["rotation"]), 6),
           "aspect": round(float(transform.get("aspect", 1.0)), 8)}
    if transform.get("matrix") is not None:
        out["matrix"] = [[round(float(v), 10) for v in row] for row in transform["matrix"]]
    return out


# ---------------------------------------------------------------------------
# Arrangements the author asks for by name
# ---------------------------------------------------------------------------

def grid_arrangement(sizes: Sequence[Tuple[int, int]], rows: int, columns: int,
                     order: str = "rows", overlap: float = 0.0
                     ) -> List[Optional[Dict[str, float]]]:
    """Sections laid edge to edge in a grid, in the order they were chosen.

    ``sizes`` are ``(width, height)``. ``order`` "rows" fills across then
    down, "columns" down then across. Each column is as wide as its widest
    section and each row as tall as its tallest, less ``overlap`` pixels
    where neighbours share a strip. Sections past rows x columns get None.
    web/import-mosaic.js ``gridArrangement`` is the same arithmetic.
    """
    rows, columns = max(1, int(rows)), max(1, int(columns))
    cells: List[Optional[Tuple[int, int]]] = []
    for index in range(len(sizes)):
        if index >= rows * columns:
            cells.append(None)
        elif order == "columns":
            cells.append((index % rows, index // rows))
        else:
            cells.append((index // columns, index % columns))
    widths = [0.0] * columns
    heights = [0.0] * rows
    for (width, height), cell in zip(sizes, cells):
        if cell is None:
            continue
        widths[cell[1]] = max(widths[cell[1]], float(width))
        heights[cell[0]] = max(heights[cell[0]], float(height))
    placed: List[Optional[Dict[str, float]]] = []
    for cell in cells:
        if cell is None:
            placed.append(None)
            continue
        row, column = cell
        placed.append({"x": sum(widths[:column]) - column * float(overlap),
                       "y": sum(heights[:row]) - row * float(overlap),
                       "scale": 1.0, "rotation": 0.0, "aspect": 1.0})
    return placed


def normalise_bounds(raw: Any) -> Optional[Dict[str, float]]:
    """A section's own extent in degrees, or None when it gives none."""
    if not isinstance(raw, Mapping):
        return None
    try:
        west, east = float(raw["west"]), float(raw["east"])
        south, north = float(raw["south"]), float(raw["north"])
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (west, east, south, north)):
        return None
    if not (-90.0 <= south < north <= 90.0):
        return None
    if east <= west:
        east += 360.0          # crosses the date line
    if not (0.0 < east - west <= 360.0):
        return None
    return {"west": west, "east": east, "south": south, "north": north}


def coordinate_arrangement(sizes: Sequence[Tuple[int, int]],
                           bounds: Sequence[Optional[Mapping[str, float]]]
                           ) -> Dict[str, Any]:
    """Sections placed by the latitude and longitude each one covers.

    The plane is equirectangular at the finest section's pixels per degree;
    a section's own proportions give way to its box (``aspect``). Returns
    the transforms (None where a section gave no box) and the union extent.
    web/import-mosaic.js ``coordinateArrangement`` mirrors it.
    """
    boxes = [normalise_bounds(box) for box in bounds]
    known = [(size, box) for size, box in zip(sizes, boxes) if box]
    if not known:
        return {"transforms": [None] * len(sizes), "extent": None}
    per_degree = max(max(w / (b["east"] - b["west"]), h / (b["north"] - b["south"]))
                     for (w, h), b in known)
    west = min(b["west"] for _, b in known)
    north = max(b["north"] for _, b in known)
    transforms: List[Optional[Dict[str, float]]] = []
    for (width, height), box in zip(sizes, boxes):
        if not box:
            transforms.append(None)
            continue
        scale = (box["east"] - box["west"]) * per_degree / max(width, 1)
        tall = (box["north"] - box["south"]) * per_degree / max(height, 1)
        transforms.append({"x": (box["west"] - west) * per_degree,
                           "y": (north - box["north"]) * per_degree,
                           "scale": scale, "rotation": 0.0, "aspect": tall / scale})
    extent = {"west": west, "east": max(b["east"] for _, b in known),
              "south": min(b["south"] for _, b in known), "north": north}
    return {"transforms": transforms, "extent": extent,
            "pixels_per_degree": per_degree}


# ---------------------------------------------------------------------------
# Reading sections
# ---------------------------------------------------------------------------

def _section_source(section: Mapping[str, Any]):
    return section["path"] if section.get("path") is not None else section["data"]


def _section_size(section: Mapping[str, Any]) -> int:
    if section.get("size") is not None:
        return int(section["size"])
    if section.get("path") is not None:
        return os.path.getsize(section["path"])
    return len(section["data"])


def decode_sections(raw: Any, max_total_bytes: int, *,
                    need_transforms: bool = False) -> List[Dict[str, Any]]:
    """Sections as the browser sends them, resolved by upload_id or decoded from base64.

    ``raw`` is ``[{"name", "upload_id" | "data_url", "transform"?, "bounds"?}]``.
    Refuses, with the section named, anything invalid or past ``max_total_bytes``.
    """
    import binascii
    from .upload_stream import UploadError, resolve_upload
    if not isinstance(raw, list) or not raw:
        raise ValueError("Choose the map files to combine")
    if len(raw) > MAX_SECTIONS:
        raise ValueError(f"Combine at most {MAX_SECTIONS} map files at once")
    sections: List[Dict[str, Any]] = []
    total = 0
    for index, entry in enumerate(raw):
        if not isinstance(entry, Mapping):
            raise ValueError(f"Section {index + 1} is not a map file")
        name = str(entry.get("name") or f"section-{index + 1}.png")[:160]
        if entry.get("upload_id"):
            try:
                uploaded = resolve_upload(str(entry["upload_id"]))
            except UploadError as exc:
                raise ValueError(f"{name} could not be read: {exc}") from exc
            total += uploaded.size
            if total > int(max_total_bytes):
                raise ValueError(
                    "The map files together are larger than the "
                    f"{int(max_total_bytes) // (1024 * 1024)} MB an import can hold")
            section = {"index": index, "name": name or uploaded.filename,
                       "path": uploaded.path, "upload_id": uploaded.upload_id,
                       "size": uploaded.size, "sha256": uploaded.sha256,
                       "include": entry.get("include") is not False}
        else:
            header, _, encoded = str(entry.get("data_url") or "").partition(",")
            if not header.startswith("data:") or not header.endswith(";base64"):
                raise ValueError(f"{name} must be sent as base64 file data")
            try:
                data = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError(f"{name} could not be decoded") from exc
            total += len(data)
            if total > int(max_total_bytes):
                raise ValueError(
                    "The map files together are larger than the "
                    f"{int(max_total_bytes) // (1024 * 1024)} MB an import can hold")
            section = {"index": index, "name": name, "data": data, "size": len(data),
                       "sha256": hashlib.sha256(data).hexdigest(),
                       "include": entry.get("include") is not False}
        if need_transforms or entry.get("transform") is not None:
            section["transform"] = normalise_transform(entry.get("transform"))
        bounds = normalise_bounds(entry.get("bounds"))
        if bounds:
            section["bounds"] = bounds
        sections.append(section)
    return sections


def _open(data: Any, name: str) -> Image.Image:
    """The section as it opens, EXIF orientation applied, in RGBA.

    Read through world/import_picture.py, so a PNG or TIFF section is
    assembled band by band rather than decoded beside a converted copy."""
    from .import_picture import PictureTooLarge, open_picture
    try:
        try:
            picture = open_picture(data, limit=MAX_SECTION_PIXELS)
        except PictureTooLarge as exc:
            raise ValueError(f"{name} has too many pixels to decode safely; "
                             "resize it below 80 megapixels first") from exc
        image = picture.upright(picture.assembled())
        if image.mode in ("I", "I;16", "I;16B", "I;16L", "F"):
            values = np.asarray(image, dtype=np.float64)
            lo, hi = np.percentile(values, [0.1, 99.9])
            grey = np.clip((values - lo) / max(float(hi - lo), 1e-12), 0, 1)
            image = Image.fromarray(np.rint(grey * 255).astype(np.uint8), mode="L")
        return image.convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(f"Could not read {name} as a picture: {exc}") from exc


#: A plain margin: near-black or near-white, with little colour, joined to
#: the picture's edge and no deeper than this share of its shorter side --
#: the paper around a scan, or the wedges a rotated scan leaves.
MARGIN_DEPTH = 0.16
MARGIN_MAX_SHARE = 0.45


def trim_margins(rgba: np.ndarray) -> Tuple[np.ndarray, float]:
    """Make a section's plain margins transparent; returns the share trimmed.

    Only pixels that are nearly black or nearly white *and* grey, connected
    to the edge, and within ``MARGIN_DEPTH`` of it: a sea or a paper tint
    has colour, and nothing deep inside the picture is ever touched. A trim
    that would take more than ``MARGIN_MAX_SHARE`` is not a margin and is
    skipped.
    """
    import cv2
    light = rgba[..., :3].max(axis=2)
    dark = rgba[..., :3].min(axis=2)
    grey = (light.astype(np.int16) - dark) < 26
    plain = grey & ((light < 40) | (dark > 232)) & (rgba[..., 3] >= 128)
    height, width = plain.shape
    depth = max(2, int(round(MARGIN_DEPTH * min(height, width))))
    near = np.zeros_like(plain)
    near[:depth] = near[-depth:] = True
    near[:, :depth] = near[:, -depth:] = True
    plain &= near
    if not plain.any():
        return rgba, 0.0
    count, labels = cv2.connectedComponents(plain.astype(np.uint8), connectivity=8)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    edge = edge[edge != 0]
    if not len(edge):
        return rgba, 0.0
    margin = np.isin(labels, edge)
    # The antialiased or JPEG-rung seam between margin and content.
    margin = cv2.dilate(margin.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    share = float(margin.mean())
    if share > MARGIN_MAX_SHARE:
        return rgba, 0.0
    out = rgba.copy()
    out[margin, 3] = 0
    return out, share


def trim_backdrop(rgba: np.ndarray) -> Tuple[np.ndarray, Optional[Dict[str, Any]]]:
    """A photographed sheet of paper: the table around it made transparent.

    The same sheet a single photographed map is read on (world/drawn_outline.py),
    kept in the photo's own pixels so the section's placement still holds. The
    table, the cloth, punched holes and the paper's very edge become "no section
    here" -- neither land nor sea -- instead of being read as part of the map.
    Returns the section unchanged and None for anything that is not a photo of
    a sheet: a scan, an exported map, a picture with transparency of its own.
    """
    if (rgba[..., 3] < 255).any():
        return rgba, None
    from .drawn_outline import sheet_backdrop
    found = sheet_backdrop(rgba[..., :3])
    if found is None:
        return rgba, None
    out = rgba.copy()
    out[~found["paper"], 3] = 0
    return out, {"paper_share": found["share"], "holes": found["holes"]}


def trim_section(rgba: np.ndarray) -> Tuple[np.ndarray, Optional[Dict[str, Any]]]:
    """Everything around a section that is not map: a photographed sheet's
    table, otherwise a scan's plain margins."""
    trimmed, sheet = trim_backdrop(rgba)
    if sheet is not None:
        return trimmed, sheet
    return trim_margins(rgba)[0], None


def prepared_sections(sections, *, trim=True):
    """Display copies in the original pixel plane; originals stay in the recipe."""
    rows = []
    for section in sections:
        image = _open(_section_source(section), section["name"])
        rgba = np.asarray(image)
        sheet = None
        if trim:
            rgba, sheet = trim_section(rgba)
        stream = io.BytesIO()
        preview = Image.fromarray(rgba)
        preview.thumbnail((MATCH_SIDE, MATCH_SIDE), Image.Resampling.LANCZOS)
        preview.save(stream, format="PNG")
        rows.append({"width": image.width, "height": image.height,
                     "preview_data_url": data_url(stream.getvalue()),
                     "paper_sheet": sheet})
    return {"sections": rows}


def preserve_traced_gaps(source: bytes | os.PathLike[str], traced: bytes | os.PathLike[str]) -> bytes:
    """Keep the source coverage and gap decision on a hand-traced mask."""
    src = source if isinstance(source, (str, os.PathLike)) else io.BytesIO(source)
    with Image.open(src) as original:
        marker = read_marker(original.info)
        if not marker:
            raise ValueError("The trace source is not a combined map")
        alpha = ImageOps.exif_transpose(original).convert("RGBA").getchannel("A")
    mask = _open(traced, "traced.png")
    mask.putalpha(alpha.resize(mask.size, Image.Resampling.NEAREST))
    info = PngInfo()
    info.add_text(MOSAIC_PNG_KEY, json.dumps(marker, separators=(",", ":")))
    stream = io.BytesIO()
    mask.save(stream, format="PNG", pnginfo=info)
    return stream.getvalue()


def _size(data: Any, name: str) -> Tuple[int, int]:
    from .import_picture import open_picture
    try:
        picture = open_picture(data, limit=MAX_SECTION_PIXELS)
        width, height = picture.size
        orientation = picture.orientation
    except (OSError, SyntaxError) as exc:
        raise ValueError(f"Could not read {name} as a picture: {exc}") from exc
    return (height, width) if orientation in (5, 6, 7, 8) else (width, height)


# ---------------------------------------------------------------------------
# Automatic placement
# ---------------------------------------------------------------------------

def _working(data: bytes, name: str, trim: bool = True) -> Dict[str, Any]:
    import cv2
    image = _open(data, name)
    width, height = image.size
    factor = min(1.0, MATCH_SIDE / max(width, height))
    if factor < 1.0:
        image = image.resize((max(1, round(width * factor)), max(1, round(height * factor))),
                             Image.Resampling.LANCZOS)
    rgba = np.asarray(image)
    if trim:
        rgba = trim_section(rgba)[0]
    opaque = rgba[..., 3] >= 128
    grey = cv2.cvtColor(np.ascontiguousarray(rgba[..., :3]), cv2.COLOR_RGB2GRAY)
    grey[~opaque] = 0
    # The same local contrast whatever the scan's exposure.
    grey = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(grey)
    sift = cv2.SIFT_create(nfeatures=SIFT_FEATURES)
    mask = (opaque.astype(np.uint8) * 255)
    keypoints, descriptors = sift.detectAndCompute(grey, mask)
    points = np.array([kp.pt for kp in keypoints], dtype=np.float32).reshape(-1, 2)
    # Sub-pixel positions measured on the working copy, in its own pixels:
    # a pixel centre at working (u, v) is full-resolution ((u+.5)/f - .5).
    return {"width": width, "height": height, "factor": factor,
            "shape": grey.shape, "grey": grey, "opaque": opaque,
            "points": points, "descriptors": descriptors}


def _to_full(points: np.ndarray, working: Mapping[str, Any]) -> np.ndarray:
    """Working-copy positions in the section's own pixels (pixel centres at
    integers on both, as OpenCV and PIL's resampling place them)."""
    height, width = working["shape"]
    factor = np.array([width / working["width"], height / working["height"]])
    return (np.asarray(points, dtype=float) + 0.5) / factor - 0.5


def _similarity_fit(source: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Least-squares similarity taking ``source`` onto ``target`` (Umeyama)."""
    mean_s, mean_t = source.mean(axis=0), target.mean(axis=0)
    a, b = source - mean_s, target - mean_t
    covariance = b.T @ a / len(source)
    u, singular, vt = np.linalg.svd(covariance)
    d = np.eye(2)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        d[1, 1] = -1
    rotation = u @ d @ vt
    variance = (a ** 2).sum() / len(source)
    scale = float(np.trace(np.diag(singular) @ d) / max(variance, 1e-12))
    matrix = np.eye(3)
    matrix[:2, :2] = scale * rotation
    matrix[:2, 2] = mean_t - scale * rotation @ mean_s
    return matrix


def _agreement(first: Mapping[str, Any], second: Mapping[str, Any],
               matrix: np.ndarray) -> Tuple[float, float]:
    """How well the two pictures agree where ``matrix`` (first's working
    pixels to second's) lays them over each other: normalised
    cross-correlation of their local contrast, and the overlap's share of the
    smaller picture."""
    import cv2
    height, width = second["shape"]
    warped = cv2.warpAffine(first["grey"], matrix[:2], (width, height),
                            flags=cv2.INTER_LINEAR, borderValue=0)
    inside = cv2.warpAffine(first["opaque"].astype(np.uint8), matrix[:2], (width, height),
                            flags=cv2.INTER_NEAREST, borderValue=0) > 0
    inside &= second["opaque"]
    inside = cv2.erode(inside.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    smaller = min(first["opaque"].sum(), second["opaque"].sum())
    overlap = float(inside.sum()) / max(float(smaller), 1.0)
    if inside.sum() < 64:
        return 0.0, overlap

    def contrast(image: np.ndarray) -> np.ndarray:
        values = cv2.GaussianBlur(image.astype(np.float32), (0, 0), 1.2)
        return values - cv2.GaussianBlur(values, (0, 0), 8.0)

    a, b = contrast(warped)[inside], contrast(second["grey"])[inside]
    a, b = a - a.mean(), b - b.mean()
    denominator = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return (float((a * b).sum()) / denominator if denominator > 0 else 0.0), overlap


def match_pair(first: Mapping[str, Any], second: Mapping[str, Any]) -> Dict[str, Any]:
    """Whether two sections overlap, and the similarity that lays the first
    over the second (full-resolution pixels to full-resolution pixels)."""
    import cv2
    report: Dict[str, Any] = {"matched": False, "confidence": 0.0, "matches": 0,
                              "inliers": 0, "inlier_ratio": 0.0, "agreement": 0.0}
    if first["descriptors"] is None or second["descriptors"] is None \
            or len(first["points"]) < 2 or len(second["points"]) < 2:
        report["reason"] = "one of them has too little detail to match"
        return report
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    pairs = matcher.knnMatch(first["descriptors"], second["descriptors"], k=2)
    good = [pair[0] for pair in pairs
            if len(pair) == 2 and pair[0].distance < RATIO_TEST * pair[1].distance]
    report["matches"] = len(good)
    if len(good) < MIN_INLIERS:
        report["reason"] = "no shared detail found"
        return report
    source = first["points"][[m.queryIdx for m in good]]
    target = second["points"][[m.trainIdx for m in good]]
    cv2.setRNGSeed(1)
    matrix, inliers = cv2.estimateAffinePartial2D(
        source, target, method=cv2.RANSAC, ransacReprojThreshold=RANSAC_PIXELS,
        maxIters=8000, confidence=0.999, refineIters=20)
    if matrix is None or inliers is None:
        report["reason"] = "no consistent placement among the shared details"
        return report
    keep = inliers.ravel().astype(bool)
    count = int(keep.sum())
    report["inliers"] = count
    report["inlier_ratio"] = round(count / len(good), 4)
    working = np.vstack([matrix, [0.0, 0.0, 1.0]])
    scale = math.hypot(working[0, 0], working[1, 0]) * first["factor"] / second["factor"]
    spread_box = np.ptp(source[keep], axis=0) if count else np.zeros(2)
    spread = float(spread_box[0] * spread_box[1]) / max(
        float(first["shape"][0] * first["shape"][1]), 1.0)
    agreement, overlap = _agreement(first, second, working)
    report["agreement"] = round(agreement, 4)
    report["overlap"] = round(overlap, 4)
    # Confidence rises with the evidence and falls with any of its doubts.
    confidence = ((1.0 - math.exp(-count / 30.0))
                  * min(1.0, report["inlier_ratio"] / 0.5)
                  * float(np.clip((agreement - 0.2) / 0.5, 0.0, 1.0)))
    report["confidence"] = round(confidence, 4)
    reason = None
    if count < MIN_INLIERS:
        reason = f"only {count} details agree on one placement"
    elif report["inlier_ratio"] < MIN_INLIER_RATIO:
        reason = "most shared details disagree about the placement"
    elif not (SCALE_RANGE[0] <= scale <= SCALE_RANGE[1]):
        reason = "the fit would resize one section implausibly"
    elif spread < MIN_SPREAD:
        reason = "the shared details all sit in one small spot"
    elif overlap < MIN_OVERLAP:
        reason = "the fit leaves them barely overlapping"
    elif agreement < MIN_AGREEMENT:
        reason = "the pictures do not look alike where the fit overlaps them"
    if reason:
        report["reason"] = reason
        return report
    # The pair's placement, fitted again on the inliers in full-resolution
    # pixels so the working copies' rounding does not leak into it.
    src_full = _to_full(source[keep], first)
    dst_full = _to_full(target[keep], second)
    full = _similarity_fit(src_full, dst_full)
    residual = _apply(full, src_full) - dst_full
    report.update({
        "matched": True,
        "relative": _round_transform(similarity_from_matrix(full)),
        "residual_px": round(float(np.sqrt((residual ** 2).sum(axis=1).mean())), 3),
        "_points": (src_full, dst_full),
    })
    return report


def _solve_component(members: Sequence[int], anchor: int,
                     edges: Sequence[Tuple[int, int, Mapping[str, Any]]]
                     ) -> Dict[int, np.ndarray]:
    """Similarities for one connected group, least squares over every
    reliable pair, the anchor held at the identity.

    ``T(p) = [a -b; b a] p + t`` is linear in (a, b, tx, ty), so the whole
    loop of pairs is one weighted linear solve: a 2x2 grid's four overlaps
    close on each other instead of the last one inheriting every error.
    """
    unknown = [m for m in members if m != anchor]
    column = {member: 4 * i for i, member in enumerate(unknown)}
    rows: List[np.ndarray] = []
    values: List[float] = []
    size = 4 * len(unknown)
    for first, second, report in edges:
        if first not in members:
            continue
        src, dst = report["_points"]
        step = max(1, len(src) // 400)
        src, dst = src[::step], dst[::step]
        weight = math.sqrt(max(float(report["confidence"]), 1e-3))
        for (px, py), (qx, qy) in zip(src, dst):
            # T_first(p) - T_second(q) = 0, one row per coordinate.
            for axis in (0, 1):
                row = np.zeros(size)
                constant = 0.0
                for member, (ux, uy), sign in ((first, (px, py), 1.0),
                                               (second, (qx, qy), -1.0)):
                    coefficients = ((ux, -uy, 1.0, 0.0) if axis == 0
                                    else (uy, ux, 0.0, 1.0))
                    if member == anchor:
                        constant -= sign * (ux if axis == 0 else uy)
                    else:
                        row[column[member]:column[member] + 4] += sign * np.array(coefficients)
                rows.append(row * weight)
                values.append(constant * weight)
    solved = {anchor: np.eye(3)}
    if not unknown:
        return solved
    solution, *_ = np.linalg.lstsq(np.asarray(rows), np.asarray(values), rcond=None)
    for member in unknown:
        a, b, tx, ty = solution[column[member]:column[member] + 4]
        solved[member] = np.array([[a, -b, tx], [b, a, ty], [0.0, 0.0, 1.0]])
    return solved


def _refine_perspective(member: int, matrix: np.ndarray, size: Tuple[int, int],
                        placed: Mapping[int, np.ndarray],
                        edges: Sequence[Tuple[int, int, Mapping[str, Any]]]
                        ) -> Optional[Dict[str, Any]]:
    """A homography for one section, kept only when it is well-conditioned
    and clearly better than its similarity (a scan photographed at an angle)."""
    import cv2
    own: List[np.ndarray] = []
    plane: List[np.ndarray] = []
    for first, second, report in edges:
        src, dst = report["_points"]
        if first == member and second in placed:
            own.append(src)
            plane.append(_apply(placed[second], dst))
        elif second == member and first in placed:
            own.append(dst)
            plane.append(_apply(placed[first], src))
    if not own:
        return None
    own_points, plane_points = np.vstack(own), np.vstack(plane)
    if len(own_points) < 12:
        return None
    similar = np.sqrt(((_apply(matrix, own_points) - plane_points) ** 2).sum(axis=1).mean())
    if similar < HOMOGRAPHY_MIN_RMS:
        return None
    cv2.setRNGSeed(1)
    homography, mask = cv2.findHomography(own_points.astype(np.float32),
                                          plane_points.astype(np.float32),
                                          cv2.RANSAC, 3.0, maxIters=4000, confidence=0.999)
    if homography is None:
        return None
    homography = homography / homography[2, 2]
    rms = np.sqrt(((_apply(homography, own_points) - plane_points) ** 2).sum(axis=1).mean())
    width, height = size
    w = (np.hstack([corners(width, height), np.ones((4, 1))]) @ homography.T)[:, 2]
    singular = np.linalg.svd(homography[:2, :2], compute_uv=False)
    if (rms > HOMOGRAPHY_GAIN * similar or np.abs(1 - w).max() > HOMOGRAPHY_MAX_W
            or np.linalg.det(homography[:2, :2]) <= 0
            or singular[0] / max(singular[1], 1e-9) > HOMOGRAPHY_MAX_SHEAR):
        return None
    return {"matrix": homography, "rms_similarity": float(similar), "rms": float(rms)}


def match_sections(sections: Sequence[Mapping[str, Any]], *,
                   trim: bool = True) -> Dict[str, Any]:
    """Find every overlapping pair and place each connected group.

    Returns per-section sizes and placements, one report per pair, and the
    groups. The largest group (ties: the one holding the earliest section)
    is placed around its best-connected section; every other group and lone
    section is set out to its right, marked unplaced, for the author.
    """
    working = [_working(_section_source(section), section["name"], trim) for section in sections]
    count = len(working)
    pairs: List[Dict[str, Any]] = []
    edges: List[Tuple[int, int, Dict[str, Any]]] = []
    for first in range(count):
        for second in range(first + 1, count):
            report = match_pair(working[first], working[second])
            if report.get("matched"):
                edges.append((first, second, report))
            pairs.append({"a": first, "b": second,
                          **{k: v for k, v in report.items() if not k.startswith("_")}})
    # Connected groups over the reliable pairs.
    parent = list(range(count))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for first, second, _ in edges:
        root_a, root_b = find(first), find(second)
        if root_a != root_b:
            parent[max(root_a, root_b)] = min(root_a, root_b)
    groups: Dict[int, List[int]] = {}
    for index in range(count):
        groups.setdefault(find(index), []).append(index)
    ordered = sorted(groups.values(), key=lambda members: (-len(members), members[0]))
    strength = [0.0] * count
    for first, second, report in edges:
        strength[first] += report["confidence"]
        strength[second] += report["confidence"]
    placements: List[Dict[str, Any]] = [dict() for _ in range(count)]
    sizes = [(w["width"], w["height"]) for w in working]
    right = 0.0
    top = 0.0
    for rank, members in enumerate(ordered):
        anchor = max(members, key=lambda m: (strength[m], -m))
        solved = _solve_component(members, anchor, edges)
        refined: Dict[int, Dict[str, Any]] = {}
        for member in members:
            if member == anchor:
                continue
            others = {k: v for k, v in solved.items() if k != member}
            better = _refine_perspective(member, solved[member], sizes[member], others, edges)
            if better:
                refined[member] = better
        matrices = {m: (refined[m]["matrix"] if m in refined else solved[m]) for m in members}
        # Groups after the first sit to the right of everything so far.
        box = np.vstack([_apply(matrices[m], corners(*sizes[m])) for m in members])
        low, high = box.min(axis=0), box.max(axis=0)
        if rank == 0:
            offset = np.zeros(2)
            top = float(low[1])
        else:
            offset = np.array([right + 0.05 * max(high[0] - low[0], 1.0) - low[0],
                               top - low[1]])
        shift = np.array([[1, 0, offset[0]], [0, 1, offset[1]], [0, 0, 1.0]])
        for member in members:
            placed = shift @ matrices[member]
            transform = similarity_from_matrix(placed)
            if member in refined:
                transform["matrix"] = placed / placed[2, 2]
            placements[member] = {
                "index": member,
                "transform": _round_transform(transform),
                "group": rank,
                "anchor": member == anchor,
                "placed": rank == 0 and (len(members) > 1 or count == 1),
                "method": ("anchor" if member == anchor and rank == 0 else
                           "matched" if rank == 0 or len(members) > 1 else "unmatched"),
                **({"perspective": {"rms_similarity": round(refined[member]["rms_similarity"], 3),
                                    "rms": round(refined[member]["rms"], 3)}}
                   if member in refined else {}),
            }
        right = max(right, float((box + offset).max(axis=0)[0]))
    matched = sum(1 for p in pairs if p["matched"])
    return {
        "schema_version": SCHEMA_VERSION,
        "sections": [{"index": i, "name": s["name"], "width": sizes[i][0],
                      "height": sizes[i][1], "features": int(len(working[i]["points"])),
                      "sha256": s.get("sha256")}
                     for i, s in enumerate(sections)],
        "pairs": pairs,
        "placements": placements,
        "groups": ordered,
        "summary": _match_summary(count, matched, ordered),
        "thresholds": {"ratio_test": RATIO_TEST, "ransac_px": RANSAC_PIXELS,
                       "min_inliers": MIN_INLIERS, "min_inlier_ratio": MIN_INLIER_RATIO,
                       "min_agreement": MIN_AGREEMENT, "match_side": MATCH_SIDE},
    }


def _match_summary(count: int, matched: int, groups: Sequence[Sequence[int]]) -> str:
    if count == 1:
        return "One section: nothing to match it against."
    main = len(groups[0]) if groups else 0
    if main == count:
        return (f"{'Both' if count == 2 else f'All {count}'} sections were placed from where they overlap "
                f"({matched} matching pair{'' if matched == 1 else 's'}).")
    if main <= 1:
        return ("No two sections overlap enough to place automatically. "
                "Arrange them as a grid, by latitude and longitude, or by hand.")
    left = count - main
    return (f"{main} of {count} sections were placed from where they overlap; "
            f"{left} did not match and {'waits' if left == 1 else 'wait'} to the right "
            "for you to place.")


# ---------------------------------------------------------------------------
# The combined picture
# ---------------------------------------------------------------------------

def read_marker(info: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The marker from an opened PNG's ``info``, or None for any other picture."""
    raw = info.get(MOSAIC_PNG_KEY) if isinstance(info, Mapping) else None
    if not raw:
        return None
    try:
        value = json.loads(str(raw))
    except ValueError:
        return None
    if not isinstance(value, Mapping):
        return None
    gaps = str(value.get("gaps") or "unknown")
    record = {key: value[key] for key in ("schema_version", "blend", "known_share",
                                          "trim_margins", "extent", "left_out", "pairs")
              if key in value}
    sections = value.get("sections")
    if isinstance(sections, list):
        record["sections"] = [dict(part) for part in sections[:MAX_SECTIONS]
                              if isinstance(part, Mapping)]
    return {**record, "gaps": gaps if gaps in GAP_MODES else "unknown"}


def _feather_weight(alpha: np.ndarray, radius: float) -> np.ndarray:
    """0..255: how far inside its own section a pixel sits, up to ``radius``."""
    import cv2
    inside = (alpha >= 128).astype(np.uint8)
    inside = np.pad(inside, 1)          # the section's edge is an edge too
    distance = cv2.distanceTransform(inside, cv2.DIST_L2, 3)[1:-1, 1:-1]
    return np.clip(np.rint(distance / max(radius, 1.0) * 254.0) + (distance > 0),
                   0, 255).astype(np.uint8)


def _sharpness(rgba: np.ndarray) -> float:
    import cv2
    grey = cv2.cvtColor(np.ascontiguousarray(rgba[..., :3]), cv2.COLOR_RGB2GRAY)
    return float(cv2.Laplacian(grey, cv2.CV_32F).var())


def _fill_gaps(rgb: np.ndarray, known: np.ndarray) -> np.ndarray:
    """Smear the nearest known colours into the gaps, cheaply: nearest
    neighbour on a small copy, enlarged and softened. Readers see
    plausible colours at a gap's edge instead of a hard black or white.
    Writes into ``rgb`` and returns it."""
    import cv2
    if known.all() or not known.any():
        return rgb
    height, width = known.shape
    factor = min(1.0, 512.0 / max(height, width))
    small_size = (max(1, round(width * factor)), max(1, round(height * factor)))
    # Reduced first, in bytes, so nothing full-size is ever held as floats.
    # The gaps are black until filled, so the area average of the picture
    # over the area average of ``known`` is the known colours' mean.
    weight = cv2.resize(known.astype(np.uint8) * 255, small_size,
                        interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    colour = cv2.resize(np.where(known[..., None], rgb, 0).astype(np.uint8) if rgb[~known].any()
                        else rgb, small_size, interpolation=cv2.INTER_AREA).astype(np.float32)
    have = weight > 0.02
    small = np.zeros_like(colour)
    small[have] = colour[have] / weight[have][:, None]
    _distance, labels = cv2.distanceTransformWithLabels(
        (~have).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    # Labels number the zero (known) pixels in scan order from 1.
    order = np.zeros(int(labels.max()) + 1, dtype=np.int64)
    scan = np.flatnonzero(have.ravel())
    order[labels.ravel()[scan]] = scan
    nearest = order[labels.ravel()]
    filled = small.reshape(-1, 3)[nearest].reshape(small.shape)
    filled = np.clip(np.rint(cv2.GaussianBlur(filled, (0, 0), 2.0)), 0, 255).astype(np.uint8)
    big = cv2.resize(filled, (width, height), interpolation=cv2.INTER_LINEAR)
    rgb[~known] = big[~known]
    return rgb


#: The coastline reader fills a combined picture's gaps the same way when the
#: picture reaches it through a canvas, which drops the colours under them.
fill_gaps = _fill_gaps


def photographed_sheets(marker: Optional[Mapping[str, Any]]) -> int:
    """How many of a combined picture's files were photographed sheets of paper."""
    return sum(1 for part in (marker or {}).get("sections") or ()
               if isinstance(part, Mapping) and part.get("paper_sheet"))


def build_mosaic(sections: Sequence[Mapping[str, Any]], *,
                 gaps: str = "unknown", blend: str = "feather",
                 max_side: int = MAX_MOSAIC_SIDE,
                 max_pixels: int = MAX_MOSAIC_PIXELS,
                 max_bytes: Optional[int] = None,
                 trim: bool = True,
                 provenance: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Blend the sections, each at its transform, into one picture.

    ``sections`` carry ``data``, ``name``, ``sha256`` and ``transform``;
    ``include`` False leaves one out. The plane is sized to the placed
    sections, then scaled down (never up) to ``max_side`` and ``max_pixels``;
    each section is reduced to the output's scale before it is warped, and
    the blend runs in strips, so memory follows the output, not the inputs.

    ``blend`` "feather" weights each section by how far inside itself a pixel
    sits, so seams fade; "best" takes each pixel from the sharpest,
    highest-resolution section covering it; "stack" composites the first file
    over the ones below it using each image's alpha. Where no section reaches, the
    picture is transparent and marked ``gaps`` ("unknown" or "sea").
    """
    import cv2
    if gaps not in GAP_MODES:
        raise ValueError("Gaps between sections are unknown or sea")
    if blend not in BLEND_MODES:
        raise ValueError("Unknown overlap mode")
    chosen = [s for s in sections if s.get("include", True) is not False]
    if not chosen:
        raise ValueError("Include at least one section in the combined map")
    sizes = [_size(_section_source(s), s["name"]) for s in chosen]
    matrices = [transform_matrix(normalise_transform(s.get("transform"))) for s in chosen]
    placed = [_apply(m, corners(*size)) for m, size in zip(matrices, sizes)]
    low = np.floor(np.vstack(placed).min(axis=0))
    high = np.ceil(np.vstack(placed).max(axis=0))
    plane_w, plane_h = float(high[0] - low[0]), float(high[1] - low[1])
    if plane_w < 2 or plane_h < 2:
        raise ValueError("The sections are placed too small to combine")
    scale = min(1.0, max_side / max(plane_w, plane_h),
                math.sqrt(max_pixels / (plane_w * plane_h)))
    # Each section's own size at the output's scale bounds the working set.
    own_scale = [math.sqrt(abs(np.linalg.det(m[:2, :2]))) for m in matrices]
    budget = sum(w * h * min(1.0, (scale * s) ** 2) for (w, h), s in zip(sizes, own_scale))
    ceiling = MAX_SECTION_PIXEL_SHARE * max(1.0, plane_w * plane_h * scale * scale)
    if budget > ceiling:
        scale *= math.sqrt(ceiling / budget)
    width = max(1, int(math.ceil(plane_w * scale)))
    height = max(1, int(math.ceil(plane_h * scale)))
    output = np.array([[scale, 0, -low[0] * scale], [0, scale, -low[1] * scale], [0, 0, 1.0]])
    radius = float(np.clip(0.015 * max(width, height), 8.0, 96.0))

    reduced: List[Dict[str, Any]] = []
    # Which sections are photographed sheets whose table was left out.
    sheets: List[Optional[Dict[str, Any]]] = []
    for section, size, matrix, s in zip(chosen, sizes, matrices, own_scale):
        image = _open(_section_source(section), section["name"])
        sheet = None
        if trim:
            rgba, sheet = trim_section(np.asarray(image))
            image = Image.fromarray(rgba)
        factor = min(1.0, scale * s)
        if factor < 0.999:
            image = image.resize((max(1, round(size[0] * factor)), max(1, round(size[1] * factor))),
                                 Image.Resampling.LANCZOS)
        rgba = np.asarray(image)
        del image
        sheets.append(sheet)
        factor_x = rgba.shape[1] / size[0]
        factor_y = rgba.shape[0] / size[1]
        to_output = output @ matrix @ np.diag([1 / factor_x, 1 / factor_y, 1.0])
        # Native pixels per output pixel: a finer scan wins "best".
        resolution = 1.0 / max(scale * s, 1e-9)
        reduced.append({"rgba": rgba, "weight": _feather_weight(rgba[..., 3], radius),
                        "matrix": to_output, "perspective": section.get("transform", {}).get("matrix") is not None,
                        "quality": min(resolution, 4.0) * 1000.0 + math.log1p(_sharpness(rgba)),
                        "box": np.vstack([_apply(to_output, corners(rgba.shape[1], rgba.shape[0]))])})

    picture = np.zeros((height, width, 4), dtype=np.uint8)
    owners = np.full((height, width), 255, dtype=np.uint8)
    for top in range(0, height, STRIP_ROWS):
        rows = min(STRIP_ROWS, height - top)
        colour = np.zeros((rows, width, 3), dtype=np.float32)
        total = np.zeros((rows, width), dtype=np.float32)
        best = np.full((rows, width), -1.0, dtype=np.float32)
        owner = np.full((rows, width), 255, dtype=np.uint8)
        for number, entry in enumerate(reduced):
            box = entry["box"]
            if box[:, 1].max() < top or box[:, 1].min() > top + rows:
                continue
            strip = np.array([[1, 0, 0], [0, 1, -top], [0, 0, 1.0]]) @ entry["matrix"]
            if entry["perspective"]:
                rgba = cv2.warpPerspective(entry["rgba"], strip, (width, rows),
                                           flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0))
                weight = cv2.warpPerspective(entry["weight"], strip, (width, rows),
                                             flags=cv2.INTER_LINEAR, borderValue=0)
            else:
                rgba = cv2.warpAffine(entry["rgba"], strip[:2], (width, rows),
                                      flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0))
                weight = cv2.warpAffine(entry["weight"], strip[:2], (width, rows),
                                        flags=cv2.INTER_LINEAR, borderValue=0)
            if blend == "stack":
                # Accumulate front to back. Only the uncovered fraction of a
                # lower sheet contributes, including through translucent ink.
                contribution = (1.0 - total) * (rgba[..., 3].astype(np.float32) / 255.0)
                colour += rgba[..., :3] * contribution[..., None]
                total += contribution
                dominant = (contribution > 0) & (contribution > best)
                owner[dominant] = number
                best = np.maximum(best, contribution)
                continue
            present = (rgba[..., 3] >= 128) & (weight > 0)
            if not present.any():
                continue
            if blend == "feather":
                w = weight.astype(np.float32) * present
                colour += rgba[..., :3].astype(np.float32) * w[..., None]
                total += w
                score = w
            else:
                score = np.where(present, entry["quality"] + weight.astype(np.float32) / 255.0, -1.0)
            better = score > best
            owner[better & present] = number
            best = np.maximum(best, score)
            if blend == "best":
                colour[better] = rgba[..., :3][better]
                total[better & present] = 1.0
        known = total > 0
        strip_rgb = np.zeros((rows, width, 3), dtype=np.uint8)
        strip_rgb[known] = np.clip(np.rint(colour[known] / total[known][:, None]), 0, 255)
        picture[top:top + rows, :, :3] = strip_rgb
        picture[top:top + rows, :, 3] = (np.rint(total * 255) if blend == "stack" else known * 255)
        owners[top:top + rows] = owner
    del reduced
    known = picture[..., 3] > 0
    picture[..., :3] = _fill_gaps(picture[..., :3], known)

    total_pixels = float(width * height)
    by_section = np.bincount(owners.ravel(), minlength=256)
    reports = []
    for number, (section, size, matrix) in enumerate(zip(chosen, sizes, matrices)):
        box = _apply(output @ matrix, corners(*size))
        reports.append({
            "index": int(section.get("index", number)),
            "name": section["name"],
            "sha256": section.get("sha256") or hashlib.sha256(section["data"]).hexdigest(),
            "bytes": _section_size(section),
            "width": size[0], "height": size[1],
            "transform": _round_transform(normalise_transform(section.get("transform"))),
            **({"bounds": section["bounds"]} if section.get("bounds") else {}),
            # A photographed sheet of paper: read as one, its table left out.
            **({"paper_sheet": sheets[number]} if sheets[number] else {}),
            # Which part of the combined picture this file supplied.
            "share": round(float(by_section[number]) / total_pixels, 6),
            "bounds_fraction": [round(float(v), 6) for v in (
                box[:, 0].min() / width, box[:, 1].min() / height,
                box[:, 0].max() / width, box[:, 1].max() / height)],
        })
    left_out = [{"index": int(s.get("index", -1)), "name": s["name"]}
                for s in sections if s.get("include", True) is False]
    # The picture carries its own provenance: which file each part came
    # from, where it was placed and how the gaps are to be read.
    marker = {
        "schema_version": SCHEMA_VERSION, "gaps": gaps, "blend": blend,
        "trim_margins": bool(trim), "known_share": round(float(known.mean()), 6),
        "sections": reports, "left_out": left_out,
        **({"extent": dict(provenance["extent"])}
           if (provenance or {}).get("extent") else {}),
        **({"pairs": [{k: pair[k] for k in ("a", "b", "matched", "confidence", "inliers")
                       if k in pair} for pair in provenance["pairs"]]}
           if (provenance or {}).get("pairs") else {}),
    }
    encoded, final_scale = _encode(picture, marker, max_bytes)
    del picture
    if final_scale < 1.0:
        width = max(1, round(width * final_scale))
        height = max(1, round(height * final_scale))
        owners = np.asarray(Image.fromarray(owners).resize((width, height), Image.Resampling.NEAREST))
        scale *= final_scale
    return {
        **marker,
        "png": encoded,
        "width": int(width), "height": int(height),
        "scale": round(float(scale), 8),
        "origin": [float(low[0]), float(low[1])],
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "owners_png": _owners_png(owners),
    }


def _encode(picture: np.ndarray, marker: Mapping[str, Any],
            max_bytes: Optional[int]) -> Tuple[bytes, float]:
    """PNG with the marker, shrunk until it fits under ``max_bytes``."""
    info = PngInfo()
    info.add_text(MOSAIC_PNG_KEY, json.dumps(marker, separators=(",", ":"),
                                             ensure_ascii=True, allow_nan=False))
    scale = 1.0
    image = Image.fromarray(picture, mode="RGBA")
    for _attempt in range(8):
        stream = io.BytesIO()
        image.save(stream, format="PNG", pnginfo=info, compress_level=6)
        data = stream.getvalue()
        if max_bytes is None or len(data) <= max_bytes:
            return data, scale
        shrink = max(0.25, min(0.95, math.sqrt(max_bytes / len(data)) * 0.92))
        scale *= shrink
        image = Image.fromarray(picture, mode="RGBA").resize(
            (max(1, round(picture.shape[1] * scale)), max(1, round(picture.shape[0] * scale))),
            Image.Resampling.LANCZOS)
    raise ValueError("The combined map is too large to import; include fewer or smaller sections")


#: Section colours for the parts map: which file each part came from.
PART_COLOURS = ((230, 97, 1), (94, 60, 153), (27, 158, 119), (217, 95, 2), (117, 112, 179),
                (231, 41, 138), (102, 166, 30), (230, 171, 2), (166, 118, 29),
                (31, 120, 180), (178, 223, 138), (251, 154, 153))


def _owners_png(owners: np.ndarray) -> str:
    height, width = owners.shape
    factor = min(1.0, 480.0 / max(height, width))
    small = np.asarray(Image.fromarray(owners).resize(
        (max(1, round(width * factor)), max(1, round(height * factor))),
        Image.Resampling.NEAREST))
    palette = np.zeros((256, 4), dtype=np.uint8)
    for number, colour in enumerate(PART_COLOURS):
        palette[number] = (*colour, 200)
    for number in range(len(PART_COLOURS), 255):
        palette[number] = (*PART_COLOURS[number % len(PART_COLOURS)], 200)
    stream = io.BytesIO()
    Image.fromarray(palette[small], mode="RGBA").save(stream, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def arrangement_record(built: Mapping[str, Any]) -> Dict[str, Any]:
    """What an import keeps about how its picture was combined: small, no
    pixels, enough to say which file each part came from and to rebuild the
    same picture from the same files."""
    return {key: value for key, value in built.items()
            if key not in ("png", "owners_png")}


def section_filename(index: int, name: str) -> str:
    """Where a section's original is kept in the world folder."""
    import os
    extension = os.path.splitext(str(name or ""))[1].lower()
    if extension not in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".gif"):
        extension = ".png"
    return f"source_section_{int(index) + 1:02d}{extension}"


def data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")

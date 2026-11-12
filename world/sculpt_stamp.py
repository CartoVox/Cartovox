"""The heightmap stamp: a whole landform set down on the ground at once.

A stamp is a painted stroke's record (world/sculpt_stroke.py) with ``tool:
"stamp"`` and one centre. Instead of a brush swept along a path it carries
a *shape*: one of the built-in landforms below, or the author's own
grayscale image. The shape is laid on a square on the ground round the
centre -- ``radius_km`` from the centre to each side, turned clockwise by
``bearing_deg`` -- and its value there (-1 to 1 for a built-in landform, 0
black to 1 white for an image) times ``delta_m`` is the height it brings.

How that height meets the ground is the stamp's blend:

* ``add``: the ground plus the stamp.
* ``raise`` (raise to): the ground lifted to the stamp's surface where that
  is higher, never lowered. The surface stands on the ground's own level
  under the stamp (its weighted mean), so a volcano stamped on a plateau
  rises from the plateau.
* ``lower`` (lower to): the ground cut down to the stamp's surface where
  that is lower, never raised.
* ``replace``: the ground becomes the stamp's surface.
* ``max``: only the stamp's raising part is added (a crater's rim, never its
  bowl).
* ``min``: only its cutting part (a crater's bowl, never its rim).

The edge falls away by the brush's ``hardness`` across the square's own
distance (the larger of its two axes), and ``strength`` scales the whole.

Every number here is arithmetic the browser repeats exactly
(``stampFrame``, ``stampValue`` and ``stampHeights`` in
web/sculpt-engine.js): no lookup table, no seeded noise.
``tests/test_sculpt_stamp.py`` holds the two to the same metres.

Nothing here reads or writes a world directory.
"""

from __future__ import annotations

import base64
import binascii
import functools
import math
from typing import Any, Dict, Mapping, Tuple

import numpy as np

#: The built-in landforms, in the order the Sculptor lists them.
SHAPES = (
    "volcano", "caldera", "crater", "mesa", "butte", "fjord", "rift",
    "atoll", "meteor_scar", "ridge_spur", "dune_field", "cirque",
)
#: The author's own grayscale image.
IMAGE = "image"
BLENDS = ("add", "raise", "lower", "replace", "max", "min")
#: An image is kept in the record at most this many pixels a side (the
#: browser reduces a larger one before it is saved), and at least this many.
MAX_IMAGE_SIDE = 256
MIN_IMAGE_SIDE = 2
#: The longest name an image keeps for the edit list.
MAX_NAME = 80


def _smoothstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _taper(t, start, width):
    """1 up to ``start``, falling smoothly to 0 over ``width``."""
    return 1.0 - _smoothstep((t - start) / width)


# ---------------------------------------------------------------------------
# The shapes, as functions of the square's own coordinates: u to the right,
# v up (along ``bearing_deg``), both -1 to 1 at its sides.
# ---------------------------------------------------------------------------

def _volcano(u, v, r):
    # Concave flanks to a summit with a small crater in it.
    cone = np.maximum(0.0, 1.0 - r) ** 1.6
    return cone - 0.28 * np.exp(-(r / 0.09) ** 2)


def _caldera(u, v, r):
    # A broad shield whose summit collapsed into a wide, flat-floored bowl.
    shield = np.maximum(0.0, 1.0 - r) ** 0.7
    return shield - 0.55 * _taper(r, 0.28, 0.1)


def _crater(u, v, r):
    # An impact bowl with a raised rim.
    bowl = np.where(r < 0.62, -(1.0 - (r / 0.62) ** 2), 0.0)
    return bowl + 0.3 * np.exp(-((r - 0.62) / 0.12) ** 2)


def _mesa(u, v, r):
    return _taper(r, 0.55, 0.18)


def _butte(u, v, r):
    # A narrow tower over its own apron of fallen rock.
    return np.maximum(_taper(r, 0.28, 0.08), 0.35 * _taper(r, 0.3, 0.45))


def _fjord(u, v, r):
    # A U-shaped trough along the stamp's length.
    return -_taper(np.abs(u), 0.1, 0.12) * _taper(np.abs(v), 0.7, 0.28)


def _rift(u, v, r):
    # A sunken floor between raised shoulders.
    across = np.abs(u)
    floor = -_taper(across, 0.14, 0.06)
    shoulders = 0.4 * np.exp(-((across - 0.32) / 0.1) ** 2)
    return (floor + shoulders) * _taper(np.abs(v), 0.65, 0.3)


def _atoll(u, v, r):
    # A reef ring round a shallow lagoon.
    ring = np.exp(-((r - 0.68) / 0.07) ** 2)
    return ring - 0.2 * _taper(r, 0.5, 0.12)


def _meteor_scar(u, v, r):
    # A long gouge with a rim, as a grazing strike leaves.
    e = np.sqrt((u / 0.25) ** 2 + (v / 0.8) ** 2)
    bowl = np.where(e < 1.0, -(1.0 - e * e), 0.0)
    return bowl + 0.25 * np.exp(-((e - 1.0) / 0.15) ** 2)


def _ridge_spur(u, v, r):
    # A ridge narrowing and falling from its foot (bottom) to its tip (top).
    t = (v + 1.0) * 0.5
    width = 0.1 + 0.2 * (1.0 - t)
    return (1.0 - 0.7 * t) * np.exp(-(u / width) ** 2) * _taper(np.abs(v), 0.8, 0.2)


def _dune_field(u, v, r):
    # Crests across the stamp, gentle on the windward side, steep in the lee.
    phase = v * 4.5 + 0.35 * np.sin(u * 3.1)
    p = phase - np.floor(phase)
    profile = np.where(p < 0.7, p / 0.7, (1.0 - p) / 0.3)
    return profile * _taper(r, 0.65, 0.35)


def _cirque(u, v, r):
    # An armchair hollow open downhill (bottom), its headwall behind it.
    d = np.sqrt(u * u + (v * 0.8 + 0.1) ** 2)
    opening = np.where(v > -0.2, 1.0, _taper(-v, 0.2, 0.4))
    bowl = -_taper(d, 0.35, 0.25) * opening
    headwall = 0.35 * np.exp(-((d - 0.62) / 0.1) ** 2) * _smoothstep((v + 0.1) / 0.3)
    return bowl + headwall


_SHAPE_FUNCTIONS = {
    "volcano": _volcano, "caldera": _caldera, "crater": _crater, "mesa": _mesa,
    "butte": _butte, "fjord": _fjord, "rift": _rift, "atoll": _atoll,
    "meteor_scar": _meteor_scar, "ridge_spur": _ridge_spur,
    "dune_field": _dune_field, "cirque": _cirque,
}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

@functools.lru_cache(maxsize=32)
def _decode_image(width: int, height: int, data: str) -> np.ndarray:
    try:
        raw = base64.b64decode(data.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise ValueError("A stamp's image is not readable") from exc
    if len(raw) != width * height:
        raise ValueError("A stamp's image does not hold its own size of pixels")
    pixels = np.frombuffer(raw, dtype=np.uint8).reshape(height, width)
    out = pixels.astype(np.float64) / 255.0
    out.setflags(write=False)
    return out


def _image(value: Any) -> Tuple[np.ndarray, str]:
    if not isinstance(value, Mapping):
        raise ValueError("An image stamp needs its image")
    try:
        width = int(value.get("width"))
        height = int(value.get("height"))
    except (TypeError, ValueError) as exc:
        raise ValueError("A stamp's image needs a width and a height") from exc
    if not (MIN_IMAGE_SIDE <= width <= MAX_IMAGE_SIDE
            and MIN_IMAGE_SIDE <= height <= MAX_IMAGE_SIDE):
        raise ValueError(
            f"A stamp's image is {MIN_IMAGE_SIDE} to {MAX_IMAGE_SIDE} pixels a side")
    data = value.get("data")
    if not isinstance(data, str):
        raise ValueError("A stamp's image is not readable")
    name = str(value.get("name") or "")[:MAX_NAME]
    return _decode_image(width, height, data), name


def validate(operation: Mapping[str, Any]) -> Dict[str, Any]:
    """The stamp's own settings, or ``ValueError``."""
    path = operation.get("path") or []
    if len(path) != 1:
        raise ValueError("A stamp is placed at one centre")
    if str(operation.get("fill") or "line") != "line":
        raise ValueError("A stamp is placed at a centre, not as a polygon")
    shape = str(operation.get("stamp_shape") or "volcano")
    if shape not in SHAPES and shape != IMAGE:
        raise ValueError(f"A stamp's shape is {', '.join(SHAPES)} or an image")
    blend = str(operation.get("stamp_blend") or "add")
    if blend not in BLENDS:
        raise ValueError(f"A stamp blends by {', '.join(BLENDS)}")
    raw = operation.get("bearing_deg", 0.0)
    try:
        bearing = float(0.0 if raw is None else raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("A stamp's turn is a number of degrees") from exc
    if not math.isfinite(bearing):
        raise ValueError("A stamp's turn is a number of degrees")
    # The level the stamp's surface stands on, when it was measured where
    # the stamp was placed (a continent or region map pins it, so every tile
    # lays the same surface); else the ground's own under it, each time.
    level = operation.get("base_m")
    if level is not None:
        try:
            level = float(level)
        except (TypeError, ValueError) as exc:
            raise ValueError("A stamp's level is a height in metres") from exc
        if not math.isfinite(level):
            raise ValueError("A stamp's level is a height in metres")
        level = min(12000.0, max(-12000.0, level))
    image, name = (None, "")
    if shape == IMAGE:
        image, name = _image(operation.get("stamp_image"))
    if image is None:
        extent = (1.0, 1.0)
    else:
        longer = float(max(image.shape))
        extent = (image.shape[1] / longer, image.shape[0] / longer)
    return {"stamp_shape": shape, "stamp_blend": blend,
            "bearing_deg": bearing % 360.0, "stamp_pixels": image,
            "stamp_name": name, "stamp_extent": extent, "base_m": level}


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def reach(params: Mapping[str, Any], planet_radius_km: float) -> float:
    """The angular radius (radians) of a cap holding the whole square."""
    ex, ey = params["stamp_extent"]
    ratio = float(params["radius_km"]) * math.sqrt(ex * ex + ey * ey) / float(planet_radius_km)
    return math.asin(ratio) if ratio < 1.0 else math.pi / 2.0


def frame(params: Mapping[str, Any], xyz: np.ndarray, planet_radius_km: float
          ) -> Tuple[np.ndarray, np.ndarray]:
    """The square's own coordinates (u right, v up; -1 to 1 at its sides) of
    cells at unit vectors ``xyz`` (``(..., 3)``): their offsets on the plane
    touching the planet at the centre, turned by the bearing. A cell on the
    far side of the planet is infinitely far."""
    lat, lon, _p = params["nodes"][0]
    a, b = math.radians(lat), math.radians(lon)
    centre = np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)])
    east = np.array([-math.sin(b), math.cos(b), 0.0])
    north = np.array([-math.sin(a) * math.cos(b), -math.sin(a) * math.sin(b), math.cos(a)])
    xyz = np.asarray(xyz, dtype=np.float64)
    x = (xyz @ east) * planet_radius_km
    y = (xyz @ north) * planet_radius_km
    turn = math.radians(params["bearing_deg"])
    cos_t, sin_t = math.cos(turn), math.sin(turn)
    up = y * cos_t + x * sin_t
    right = x * cos_t - y * sin_t
    ex, ey = params["stamp_extent"]
    size = float(params["radius_km"])
    behind = (xyz @ centre) <= 0.0
    u = np.where(behind, np.inf, right / (size * ex))
    v = np.where(behind, np.inf, up / (size * ey))
    return u, v


def edge_weights(params: Mapping[str, Any], u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Weight in [0, 1]: 0 outside the square, the brush falloff across it."""
    from .sculpt_stroke import falloff
    t = np.maximum(np.abs(u), np.abs(v))
    with np.errstate(invalid="ignore"):
        return np.where(np.isfinite(t), falloff(np.where(np.isfinite(t), t, 2.0),
                                                params["hardness"]), 0.0)


def value(params: Mapping[str, Any], u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """The stamp's shape at ``u``, ``v`` (inside the square)."""
    u = np.asarray(u, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    pixels = params.get("stamp_pixels")
    if pixels is None:
        r = np.sqrt(u * u + v * v)
        return _SHAPE_FUNCTIONS[params["stamp_shape"]](u, v, r)
    # Bilinear between pixel centres, the image's top row to the north.
    rows, cols = pixels.shape
    px = np.clip((u + 1.0) * 0.5 * cols - 0.5, 0.0, cols - 1.0)
    py = np.clip((1.0 - v) * 0.5 * rows - 0.5, 0.0, rows - 1.0)
    x0 = np.minimum(np.floor(px).astype(np.int64), cols - 2)
    y0 = np.minimum(np.floor(py).astype(np.int64), rows - 2)
    fx = px - x0
    fy = py - y0
    top = pixels[y0, x0] * (1.0 - fx) + pixels[y0, x0 + 1] * fx
    bottom = pixels[y0 + 1, x0] * (1.0 - fx) + pixels[y0 + 1, x0 + 1] * fx
    return top * (1.0 - fy) + bottom * fy


def heights(params: Mapping[str, Any], h: np.ndarray, w: np.ndarray,
            s: np.ndarray) -> np.ndarray:
    """New heights of cells on ground ``h`` with edge weights ``w`` (> 0)
    and the shape's values ``s`` there."""
    h = np.asarray(h, dtype=np.float64)
    w = np.asarray(w, dtype=np.float64)
    lift = float(params["delta_m"]) * np.asarray(s, dtype=np.float64)
    share = w * float(params["strength"])
    blend = params["stamp_blend"]
    if blend == "add":
        return h + share * lift
    if blend == "max":
        return h + share * np.maximum(lift, 0.0)
    if blend == "min":
        return h + share * np.minimum(lift, 0.0)
    level = params.get("base_m")
    if level is None:
        level = footing(h, w)
    gap = level + lift - h
    if blend == "raise":
        gap = np.maximum(gap, 0.0)
    elif blend == "lower":
        gap = np.minimum(gap, 0.0)
    return h + share * gap


#: The blends whose surface stands on a level (the others only add).
LEVELLED = ("raise", "lower", "replace")


def footing(h: np.ndarray, w: np.ndarray) -> float:
    """The ground's own level under a stamp: its height weighted by the
    stamp's edge weights ``w``."""
    total = float(np.sum(w))
    return float(np.sum(np.asarray(w) * np.asarray(h))) / total if total > 0.0 else 0.0


def describe(params: Mapping[str, Any]) -> str:
    """The stamp in the edit list's words."""
    shape = (params["stamp_name"] or "image") if params["stamp_shape"] == IMAGE \
        else params["stamp_shape"].replace("_", " ")
    across = round(2.0 * float(params["radius_km"]))
    return (f"stamp · {shape} · {across:,} km across · {params['stamp_blend']}"
            f" · {round(float(params['delta_m'])):,} m")


def is_stamp(operation: Any) -> bool:
    return isinstance(operation, Mapping) and operation.get("tool") == "stamp"


def image_record(pixels: np.ndarray, name: str = "") -> Dict[str, Any]:
    """An image stamp's ``stamp_image`` from 8-bit grayscale ``pixels``."""
    pixels = np.ascontiguousarray(pixels, dtype=np.uint8)
    record: Dict[str, Any] = {"width": int(pixels.shape[1]), "height": int(pixels.shape[0]),
                              "data": base64.b64encode(pixels.tobytes()).decode("ascii")}
    if name:
        record["name"] = str(name)[:MAX_NAME]
    return record

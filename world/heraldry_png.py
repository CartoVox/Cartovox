"""A coat of arms as a PNG, for the manuscript exports that embed pictures.

World/heraldry.py draws arms as SVG, which the Compendium and the dossier show as
they are. A Word document or a printed book wants a picture, and there is no
SVG renderer among the app's dependencies, so this draws the same design --
the same shield, divisions, ordinary and charges from the same path data --
with Pillow, supersampled and scaled down so the edges are smooth.
"""
from __future__ import annotations

import functools
import io
import math
import re
from typing import Any, List, Mapping, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw

Point = Tuple[float, float]
SUPERSAMPLE = 3
_TOKEN = re.compile(r"[AaCcHhLlMmQqVvZz]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _arc(start: Point, rx: float, ry: float, rotation: float, large: bool, sweep: bool, end: Point) -> List[Point]:
    """An SVG arc as points (the endpoint-to-centre conversion of the spec)."""
    x1, y1 = start
    x2, y2 = end
    if rx == 0 or ry == 0 or (x1, y1) == (x2, y2):
        return [end]
    phi = math.radians(rotation)
    cos, sin = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    xp, yp = cos * dx + sin * dy, -sin * dx + cos * dy
    rx, ry = abs(rx), abs(ry)
    scale = xp * xp / (rx * rx) + yp * yp / (ry * ry)
    if scale > 1:
        rx, ry = rx * math.sqrt(scale), ry * math.sqrt(scale)
    num = rx * rx * ry * ry - rx * rx * yp * yp - ry * ry * xp * xp
    den = rx * rx * yp * yp + ry * ry * xp * xp
    factor = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        factor = -factor
    cxp, cyp = factor * rx * yp / ry, -factor * ry * xp / rx
    cx = cos * cxp - sin * cyp + (x1 + x2) / 2
    cy = sin * cxp + cos * cyp + (y1 + y2) / 2

    def angle(ux, uy, vx, vy):
        return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)

    start_angle = angle(1, 0, (xp - cxp) / rx, (yp - cyp) / ry)
    delta = angle((xp - cxp) / rx, (yp - cyp) / ry, (-xp - cxp) / rx, (-yp - cyp) / ry)
    if not sweep and delta > 0:
        delta -= 2 * math.pi
    elif sweep and delta < 0:
        delta += 2 * math.pi
    steps = max(4, int(abs(delta) / (math.pi / 24)))
    points = []
    for index in range(1, steps + 1):
        t = start_angle + delta * index / steps
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        points.append((cos * ex - sin * ey + cx, sin * ex + cos * ey + cy))
    return points


def subpaths(d: str) -> List[List[Point]]:
    """The path's subpaths as polygons, curves flattened."""
    tokens = _TOKEN.findall(d)
    out: List[List[Point]] = []
    current: List[Point] = []
    x = y = 0.0
    start = (0.0, 0.0)
    command = ""
    index = 0

    def number():
        nonlocal index
        value = float(tokens[index])
        index += 1
        return value

    while index < len(tokens):
        if tokens[index].isalpha():
            command = tokens[index]
            index += 1
            if command in "Zz":
                if current:
                    out.append(current)
                current = []
                x, y = start
                continue
        relative = command.islower()
        kind = command.upper()
        if kind == "M":
            nx, ny = number(), number()
            if relative:
                nx, ny = x + nx, y + ny
            if current:
                out.append(current)
            current = [(nx, ny)]
            x, y = start = (nx, ny)
            command = "l" if relative else "L"
        elif kind == "L":
            nx, ny = number(), number()
            x, y = (x + nx, y + ny) if relative else (nx, ny)
            current.append((x, y))
        elif kind == "H":
            nx = number()
            x = x + nx if relative else nx
            current.append((x, y))
        elif kind == "V":
            ny = number()
            y = y + ny if relative else ny
            current.append((x, y))
        elif kind == "C":
            c = [number() for _ in range(6)]
            if relative:
                c = [c[i] + (x if i % 2 == 0 else y) for i in range(6)]
            p0 = (x, y)
            for step in range(1, 17):
                t = step / 16
                u = 1 - t
                current.append((u ** 3 * p0[0] + 3 * u * u * t * c[0] + 3 * u * t * t * c[2] + t ** 3 * c[4],
                                u ** 3 * p0[1] + 3 * u * u * t * c[1] + 3 * u * t * t * c[3] + t ** 3 * c[5]))
            x, y = c[4], c[5]
        elif kind == "Q":
            c = [number() for _ in range(4)]
            if relative:
                c = [c[i] + (x if i % 2 == 0 else y) for i in range(4)]
            p0 = (x, y)
            for step in range(1, 13):
                t = step / 12
                u = 1 - t
                current.append((u * u * p0[0] + 2 * u * t * c[0] + t * t * c[2],
                                u * u * p0[1] + 2 * u * t * c[1] + t * t * c[3]))
            x, y = c[2], c[3]
        elif kind == "A":
            rx, ry, rotation, large, sweep, nx, ny = (number() for _ in range(7))
            end = (x + nx, y + ny) if relative else (nx, ny)
            current.extend(_arc((x, y), rx, ry, rotation, bool(large), bool(sweep), end))
            x, y = end
        else:
            index += 1
    if current:
        out.append(current)
    return out


class _Canvas:
    def __init__(self, width: int, height: int, scale: float):
        self.w, self.h, self.scale = width, height, scale
        self.rgb = np.zeros((height, width, 3), np.float32)
        self.alpha = np.zeros((height, width), np.float32)

    def mask(self, d: str, transform=(0.0, 0.0, 1.0)) -> np.ndarray:
        """Even-odd fill of a path, in canvas pixels."""
        tx, ty, s = transform
        out = np.zeros((self.h, self.w), bool)
        for points in subpaths(d):
            if len(points) < 3:
                continue
            layer = Image.new("1", (self.w, self.h), 0)
            ImageDraw.Draw(layer).polygon([((px * s + tx) * self.scale, (py * s + ty) * self.scale)
                                           for px, py in points], fill=1)
            out ^= np.asarray(layer, bool)
        return out

    def paint(self, where: np.ndarray, colour: str, opacity: float = 1.0) -> None:
        # Only the painted pixels change: arithmetic over the whole canvas left
        # every other pixel as it was and cost most of a build's arms.
        import cv2
        rgb = np.array([int(colour[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255.0
        # The painted pixels' box, from one pass over the mask.
        x, y, w, h = cv2.boundingRect(np.ascontiguousarray(where).view(np.uint8))
        if not w:
            return
        box = (slice(y, y + h), slice(x, x + w))
        a, inside, rgb_box, alpha_box = np.float32(opacity), where[box], self.rgb[box], self.alpha[box]
        value = rgb if opacity == 1.0 else rgb_box * (1 - a) + rgb * a
        np.copyto(rgb_box, value, where=inside[..., None])
        np.maximum(alpha_box, a, out=alpha_box, where=inside)


def _erode(mask: np.ndarray, radius: float) -> np.ndarray:
    import cv2
    size = max(1, int(round(radius * 2)) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    # A boolean mask is already bytes of 0 and 1, and so is what cv2 returns.
    return cv2.erode(np.ascontiguousarray(mask).view(np.uint8), kernel).view(bool)


def _dilate(mask: np.ndarray, radius: float) -> np.ndarray:
    import cv2
    size = max(1, int(round(radius * 2)) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    return cv2.dilate(np.ascontiguousarray(mask).view(np.uint8), kernel).view(bool)


@functools.lru_cache(maxsize=4)
def _lighting(w: int, h: int) -> Tuple[np.ndarray, np.ndarray]:
    """The gradient's light and shade over a canvas, the same for every shield."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.hypot((xx - 0.35 * w) / (0.8 * w), (yy - 0.25 * h) / (0.8 * h)).clip(0, 1)
    light = np.where(r < 0.55, 0.28 * (1 - r / 0.55), 0.0)
    dark = np.where(r > 0.55, 0.22 * (r - 0.55) / 0.45, 0.0)
    light.setflags(write=False)
    dark.setflags(write=False)
    return light, dark


def png(spec: Mapping[str, Any], width: int = 400) -> bytes:
    """The arms drawn as a PNG ``width`` pixels wide (transparent round the shield)."""
    from . import heraldry as hd
    spec = hd.clean_spec(spec)
    if spec.get("version") == 2:
        from .heraldry_render import draw
        return draw(spec, width, png=True)
    scale = width * SUPERSAMPLE / hd.W
    canvas = _Canvas(int(round(hd.W * scale)), int(round(hd.H * scale)), scale)
    shield = canvas.mask(hd._shield_path(spec["shape"]))
    field = spec["field"]
    canvas.paint(shield, hd.TINCTURES[field["tinctures"][0]])
    regions = hd._division_regions(field["division"])
    second = canvas.mask(" ".join(regions)) & shield if regions else np.zeros_like(shield)
    if regions:
        canvas.paint(second, hd.TINCTURES[field["tinctures"][1]])
    ordinary = spec.get("ordinary")
    if ordinary:
        colour = hd.TINCTURES[ordinary["tincture"]]
        if ordinary["kind"] == "bordure":
            canvas.paint(shield & ~_erode(shield, 22 * scale), colour)
        else:
            canvas.paint(canvas.mask(hd._ordinary_path(ordinary["kind"], ordinary["line"])) & shield, colour)
    charge = spec.get("charge")
    if charge:
        path = hd._charge_path(charge["kind"])
        for x, y, size in hd._placements(spec):
            shape = canvas.mask(path, (x, y, size)) & shield
            if charge["tincture"] == "counterchanged":
                a, b = (hd.TINCTURES[t] for t in field["tinctures"])
                canvas.paint(shape & ~second, b)
                canvas.paint(shape & second, a)
            else:
                canvas.paint(shape, hd.TINCTURES[charge["tincture"]])
                canvas.paint(shape & ~_erode(shape, 1.5 * scale), "#1e1c1b", 0.35)
    # The light of the SVG's radial gradient (bright upper left, dark rim),
    # then the shield's outline, a band of rows at a time: the whole canvas in
    # double precision at once was the largest allocation of a world build.
    light, dark = _lighting(canvas.w, canvas.h)
    outline = _dilate(shield, 2.5 * scale) & ~_erode(shield, 2.5 * scale)
    ink = np.array([int("1e1c1b"[i:i + 2], 16) for i in (0, 2, 4)], np.float32) / 255.0
    out = np.empty((canvas.h, canvas.w, 4), np.uint8)
    for start in range(0, canvas.h, 128):
        rows = slice(start, start + 128)
        inside = shield[rows].astype(np.float32)[..., None]
        lit, shade = light[rows][..., None], dark[rows][..., None]
        glow = lit * inside
        rgb = canvas.rgb[rows] * (1 - glow) + glow
        rgb *= 1 - shade * inside
        edge = outline[rows]
        rgb[edge] = ink
        alpha = canvas.alpha[rows].copy()
        alpha[edge] = np.maximum(alpha[edge], np.float32(1.0))
        # Straight into the band, cast as astype casts: no stacked copy.
        rgb *= 255
        alpha *= 255
        out[rows, :, :3] = rgb.clip(0, 255, out=rgb)
        out[rows, :, 3] = alpha.clip(0, 255, out=alpha)
    image = Image.fromarray(out, "RGBA")
    image = image.resize((width, int(round(width * hd.H / hd.W))), Image.LANCZOS)
    buffer = io.BytesIO()
    # zlib's level 6: a ninth of the encoder's time at level 9 with Pillow's
    # optimize pass, for files about an eighth larger. The pixels are the same.
    image.save(buffer, "PNG", compress_level=6)
    return buffer.getvalue()

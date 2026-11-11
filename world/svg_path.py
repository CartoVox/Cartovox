"""SVG path data as polylines, for writers that cannot take a path string.

The vector map's PDF and PNG are drawn by Matplotlib, which has no SVG path
parser; the pin icons (world/pin_icons.py) are SVG path data. This reads the
commands those icons use (M, L, H, V, C, S, Q, T, A and Z, absolute and
relative, with implicit repeats) and flattens curves and arcs into short
straight runs, fine enough for a symbol a few points across.
"""

from __future__ import annotations

import math
import re
from typing import List, Tuple

import numpy as np

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
#: Straight runs per curve or arc.
STEPS = 12


def _bezier(points: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """A quadratic or cubic Bézier from its control points, without its start."""
    out = []
    for step in range(1, STEPS + 1):
        t = step / STEPS
        row = list(points)
        while len(row) > 1:
            row = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1])
                   for a, b in zip(row, row[1:])]
        out.append(row[0])
    return out


def _arc(start: Tuple[float, float], rx: float, ry: float, rotation: float,
         large: bool, sweep: bool, end: Tuple[float, float]) -> List[Tuple[float, float]]:
    """An elliptical arc (SVG implementation notes, F.6.5), without its start."""
    if start == end:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [end]
    phi = math.radians(rotation % 360.0)
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)
    dx, dy = (start[0] - end[0]) / 2.0, (start[1] - end[1]) / 2.0
    x1 = cos_phi * dx + sin_phi * dy
    y1 = -sin_phi * dx + cos_phi * dy
    # Radii too small to reach the end are scaled up until they just do.
    grow = x1 ** 2 / rx ** 2 + y1 ** 2 / ry ** 2
    if grow > 1:
        rx, ry = rx * math.sqrt(grow), ry * math.sqrt(grow)
    top = rx ** 2 * ry ** 2 - rx ** 2 * y1 ** 2 - ry ** 2 * x1 ** 2
    bottom = rx ** 2 * y1 ** 2 + ry ** 2 * x1 ** 2
    factor = math.sqrt(max(0.0, top / bottom)) if bottom else 0.0
    if large == sweep:
        factor = -factor
    cx1, cy1 = factor * rx * y1 / ry, -factor * ry * x1 / rx
    cx = cos_phi * cx1 - sin_phi * cy1 + (start[0] + end[0]) / 2.0
    cy = sin_phi * cx1 + cos_phi * cy1 + (start[1] + end[1]) / 2.0
    theta = math.atan2((y1 - cy1) / ry, (x1 - cx1) / rx)
    delta = math.atan2((-y1 - cy1) / ry, (-x1 - cx1) / rx) - theta
    if sweep and delta < 0:
        delta += 2 * math.pi
    elif not sweep and delta > 0:
        delta -= 2 * math.pi
    out = []
    for step in range(1, STEPS + 1):
        angle = theta + delta * step / STEPS
        x, y = rx * math.cos(angle), ry * math.sin(angle)
        out.append((cos_phi * x - sin_phi * y + cx, sin_phi * x + cos_phi * y + cy))
    out[-1] = end
    return out


def polylines(data: str) -> List[Tuple[np.ndarray, bool]]:
    """Each subpath of ``data`` as (points, closed)."""
    tokens = _TOKEN.findall(data or "")
    paths: List[Tuple[np.ndarray, bool]] = []
    current: List[Tuple[float, float]] = []
    x = y = 0.0
    start = (0.0, 0.0)
    last_control = None
    command = ""
    index = 0

    def finish(closed: bool) -> None:
        if len(current) >= 2:
            paths.append((np.array(current, dtype=float), closed))

    while index < len(tokens):
        token = tokens[index]
        if token.isalpha():
            command = token
            index += 1
            if command in "Zz":
                finish(True)
                current = []
                x, y = start
                last_control = None
                continue
        elif not command:
            raise ValueError("SVG path data must start with a command")
        upper = command.upper()
        count = _ARGS[upper]
        args = [float(value) for value in tokens[index:index + count]]
        if len(args) < count or any(token.isalpha() for token in tokens[index:index + count]):
            raise ValueError(f"SVG path command {command} is missing numbers")
        index += count
        relative = command.islower()
        control = None
        if upper == "M":
            finish(False)
            x, y = (x + args[0], y + args[1]) if relative else (args[0], args[1])
            current = [(x, y)]
            start = (x, y)
            # Further pairs after a moveto are lines.
            command = "l" if relative else "L"
        elif upper == "L":
            x, y = (x + args[0], y + args[1]) if relative else (args[0], args[1])
            current.append((x, y))
        elif upper == "H":
            x = x + args[0] if relative else args[0]
            current.append((x, y))
        elif upper == "V":
            y = y + args[0] if relative else args[0]
            current.append((x, y))
        elif upper in "CS":
            if upper == "C":
                c1 = (x + args[0], y + args[1]) if relative else (args[0], args[1])
                rest = args[2:]
            else:
                c1 = (2 * x - last_control[0], 2 * y - last_control[1]) if last_control else (x, y)
                rest = args
            c2 = (x + rest[0], y + rest[1]) if relative else (rest[0], rest[1])
            end = (x + rest[2], y + rest[3]) if relative else (rest[2], rest[3])
            current.extend(_bezier([(x, y), c1, c2, end]))
            control = c2
            x, y = end
        elif upper in "QT":
            if upper == "Q":
                c1 = (x + args[0], y + args[1]) if relative else (args[0], args[1])
                end = (x + args[2], y + args[3]) if relative else (args[2], args[3])
            else:
                c1 = (2 * x - last_control[0], 2 * y - last_control[1]) if last_control else (x, y)
                end = (x + args[0], y + args[1]) if relative else (args[0], args[1])
            current.extend(_bezier([(x, y), c1, end]))
            control = c1
            x, y = end
        elif upper == "A":
            end = (x + args[5], y + args[6]) if relative else (args[5], args[6])
            current.extend(_arc((x, y), args[0], args[1], args[2], bool(args[3]), bool(args[4]), end))
            x, y = end
        last_control = control
    finish(False)
    return paths

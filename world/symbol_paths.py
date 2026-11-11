"""The map symbols' SVG path data read back as point lists, for drawing them
outside a browser (the book map, symbol sheets).

The library (world/map_symbols.py) writes its paths with four commands only:
``M`` and ``L`` with absolute points, ``Z``, and the relative half-ellipse
arcs ``a rx ry 0 1 0 dx 0`` its circles and ellipses are made of. This reads
exactly that much; anything else is refused rather than guessed.
"""
from __future__ import annotations

import math
import re
from typing import List, Tuple

_TOKEN = re.compile(r"[MLZa]|-?\d*\.?\d+(?:e-?\d+)?")
#: Points along each half-ellipse arc.
ARC_STEPS = 12

Point = Tuple[float, float]


def subpaths(d: str) -> List[Tuple[List[Point], bool]]:
    """``d`` as its subpaths: each a list of points and whether it is closed."""
    tokens = _TOKEN.findall(d)
    out: List[Tuple[List[Point], bool]] = []
    points: List[Point] = []
    index = 0

    def number() -> float:
        nonlocal index
        value = float(tokens[index])
        index += 1
        return value

    while index < len(tokens):
        command = tokens[index]
        index += 1
        if command == "M":
            if points:
                out.append((points, False))
            points = [(number(), number())]
        elif command == "L":
            points.append((number(), number()))
        elif command == "Z":
            if points:
                out.append((points, True))
            points = []
        elif command == "a":
            rx, ry = number(), number()
            _rotation, large, sweep = number(), number(), number()
            dx, dy = number(), number()
            if dy != 0 or large != 1 or sweep != 0 or not points:
                raise ValueError("unsupported arc in a map symbol path")
            x0, y0 = points[-1]
            cx = x0 + dx / 2.0
            start = math.pi if dx > 0 else 0.0
            for step in range(1, ARC_STEPS + 1):
                angle = start - math.pi * step / ARC_STEPS
                points.append((cx + rx * math.cos(angle), y0 - ry * math.sin(angle)))
        else:
            raise ValueError(f"unsupported command {command!r} in a map symbol path")
    if points:
        out.append((points, False))
    return out

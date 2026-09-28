"""The Rooms and furnishings kit, for interiors the server furnishes itself.

Render Studio's starter kits (``web/render-structures.js`` ``starterKit``) are
drawn in the browser. An interior made from a building (``scene_interiors``)
is written by the server, so the pieces it furnishes a room with are drawn
here from the same numbers: the same parts, names, colours and proportions,
in the kit's own units, where a unit is about a centimetre (a bed is 130 by
200). ``tests/test_interior_kit.py`` holds the two to each other, so a piece
changed in one place and not the other fails there, not in an author's
tavern.

Every piece is ordinary scene objects in one group, so it can be moved,
recoloured or taken apart like anything the author placed, and the
isometric view stands each one up by its name ("Bed frame" is a bed).
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Tuple

#: The kit's colours, as the Clay and linen palette draws them.
CLAY = {"roof": "#a35d43", "light": "#c98660", "dark": "#754b3a", "cloth": "#ead9b5", "leaves": "#829367"}
INK, STONE, WOOD = "#493f35", "#b9b09c", "#ad8555"

#: What each piece is called, and its size in kit units (width, depth), for
#: fitting it into a room before any of it is drawn.
NAMES = {"bed": "Linen bed", "dining": "Dining table and benches", "round-table": "Round table and stools",
         "hearth": "Stone hearth", "bookcase": "Filled bookcase", "barrels": "Barrel pair",
         "chest": "Travel chest", "rug": "Woven rug"}


def _parts(piece: str) -> List[Dict[str, Any]]:
    """The piece's parts, in drawing order, each in kit units about its centre."""
    p, items = CLAY, []

    def add(kind, label, x, y, w, h, fill, **extra):
        # Thin boards use polygon geometry within the object aspect limits,
        # exactly as the browser kit does.
        if kind == "rectangle" and (w / h > 4 or w / h < .25):
            extent = max(w, h)
            dx, dy = w / extent, h / extent
            kind, extra = "polygon", {**extra, "points": [[-dx, -dy], [dx, -dy], [dx, dy], [-dx, dy]]}
            w = h = extent
        items.append({"kind": kind, "name": label, "x": x, "y": y, "w": w, "h": h, "fill": fill,
                      "stroke": INK, "width": 2, **extra})

    def rect(label, x, y, w, h, fill, **extra):
        add("rectangle", label, x, y, w, h, fill, **extra)

    def oval(label, x, y, w, h, fill, **extra):
        add("ellipse", label, x, y, w, h, fill, **extra)

    def line(label, x, y, length, angle=0, color=INK, width=2):
        add("line", label, x, y, length, length, "none", angle=angle, stroke=color, width=width)

    if piece == "bed":
        rect("Bed frame", 0, 0, 130, 200, WOOD); rect("Bed headboard", 0, -95, 145, 30, p["dark"])
        rect("Bed linen", 0, 0, 110, 170, p["cloth"]); rect("Bed quilt", 0, 30, 110, 110, p["roof"])
        rect("Quilt folded edge", 0, -20, 110, 30, p["light"])
        for x in (-28, 28):
            rect("Linen pillow", x, -55, 45, 30, p["cloth"])
        for x in (-35, 0, 35):
            line("Quilt stitching", x, 35, 80, 90, p["light"], 1)
        rect("Bed footboard", 0, 95, 145, 25, WOOD)
    elif piece == "dining":
        for y in (-65, 65):
            rect("Dining bench", 0, y, 180, 30, p["dark"]); line("Bench seat seam", 0, y, 165, 0, WOOD, 2)
        rect("Dining tabletop", 0, 0, 190, 85, WOOD)
        for y in (-22, 0, 22):
            line("Table plank seam", 0, y, 180, 0, p["dark"], 1)
        rect("Dining runner", 0, 0, 45, 95, p["cloth"])
        for x in (-60, 60):
            oval("Dining plate", x, 0, 30, 30, p["cloth"]); oval("Plate inset", x, 0, 25, 25, p["light"], width=1)
    elif piece == "round-table":
        for x, y in ((0, -80), (80, 0), (0, 80), (-80, 0)):
            oval("Round stool", x, y, 40, 40, p["dark"]); oval("Stool seat", x, y, 30, 30, WOOD)
        oval("Round table rim", 0, 0, 125, 125, p["dark"]); oval("Round tabletop", 0, 0, 110, 110, WOOD)
        for y in (-25, 0, 25):
            line("Round table plank", 0, y, 90 if y else 105, 0, p["dark"], 1)
        oval("Serving tray", 0, 0, 40, 40, p["roof"]); oval("Tray inset", 0, 0, 25, 25, p["cloth"])
    elif piece == "hearth":
        rect("Hearth stone apron", 0, 25, 170, 145, STONE); rect("Hearth surround", 0, -15, 150, 115, p["dark"])
        rect("Hearth ash bed", 0, 0, 110, 85, "#5b5148")
        for x in (-62, 62):
            rect("Hearth side stone", x, -5, 25, 115, "#d5cbb5")
        rect("Hearth back stone", 0, -60, 150, 25, STONE)
        line("Hearth log", 0, 10, 85, 25, WOOD, 9); line("Hearth crossed log", 0, 10, 85, -25, WOOD, 9)
        add("polygon", "Hearth flame", 0, 0, 55, 65, p["light"], stroke=p["roof"],
            points=[[-1, 1], [-.7, 0], [-.2, .3], [0, -1], [.4, -.2], [.8, -.6], [1, 1]])
        add("polygon", "Hearth ember", 0, 15, 25, 30, p["cloth"], stroke=p["light"], points=[[-1, 1], [0, -1], [1, 1]])
    elif piece == "bookcase":
        rect("Bookcase frame", 0, 0, 180, 95, p["dark"]); rect("Bookcase inset", 0, 0, 160, 75, WOOD)
        for y in (-22, 22):
            for i, color in enumerate((p["roof"], p["cloth"], p["leaves"], p["light"], p["roof"])):
                rect("Book spine", -60 + i * 30, y, 25, 30, color, width=1)
        rect("Bookcase shelf", 0, 0, 165, 25, p["dark"])
    elif piece == "barrels":
        for x, y in ((-45, -20), (45, 20)):
            oval("Barrel rim", x, y, 85, 85, p["dark"]); oval("Barrel lid", x, y, 70, 70, WOOD)
            for dx in (-17, 17):
                line("Barrel iron band", x + dx, y, 60, 90, p["dark"], 4)
            line("Barrel lid seam", x, y, 65, 90, p["light"], 1); oval("Barrel bung", x, y, 25, 25, p["roof"], width=1)
    elif piece == "chest":
        rect("Chest frame", 0, 0, 135, 85, p["dark"]); rect("Chest lid", 0, 0, 120, 70, WOOD)
        for y in (-18, 18):
            line("Chest plank seam", 0, y, 110, 0, p["dark"], 1)
        for x in (-40, 40):
            rect("Chest iron band", x, 0, 25, 75, p["dark"])
        rect("Chest latch", 0, 35, 25, 30, p["cloth"])
    elif piece == "rug":
        rect("Rug fringe backing", 0, 0, 165, 215, p["cloth"]); rect("Rug border", 0, 0, 160, 180, p["dark"])
        rect("Rug woven field", 0, 0, 140, 160, p["roof"]); rect("Rug inset", 0, 0, 110, 130, p["light"])
        for y in (-38, 0, 38):
            add("polygon", "Rug diamond", 0, y, 55, 35, p["cloth"], stroke=p["dark"], width=1,
                points=[[0, -1], [1, 0], [0, 1], [-1, 0]])
        for x in (-60, -30, 0, 30, 60):
            for y in (-97, 97):
                line("Rug fringe", x, y, 25, 90, p["dark"], 1)
    else:
        raise ValueError(f"The interiors kit has no piece called {piece}")
    return items


def _extent(part: Dict[str, Any]) -> Tuple[float, float, float, float]:
    """A part's box in kit units: lines by their length along their angle,
    outlines by their own points, everything else by its size."""
    if part["kind"] == "line":
        angle = math.radians(part.get("angle", 0))
        dx, dy = abs(math.cos(angle)) * part["w"] / 2, abs(math.sin(angle)) * part["w"] / 2
        return part["x"] - dx, part["y"] - dy, part["x"] + dx, part["y"] + dy
    if "points" in part:
        xs = [point[0] * part["w"] / 2 for point in part["points"]]
        ys = [point[1] * part["h"] / 2 for point in part["points"]]
        return part["x"] + min(xs), part["y"] + min(ys), part["x"] + max(xs), part["y"] + max(ys)
    return part["x"] - part["w"] / 2, part["y"] - part["h"] / 2, part["x"] + part["w"] / 2, part["y"] + part["h"] / 2


def _box(piece: str) -> Tuple[float, float, float, float]:
    boxes = [_extent(part) for part in _parts(piece)]
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def reach(piece: str) -> Tuple[float, float]:
    """The piece's footprint in kit units, (width, depth). The depth runs
    toward the piece's back, the top of its drawing."""
    x0, y0, x1, y1 = _box(piece)
    return x1 - x0, y1 - y0


def centre(piece: str) -> Tuple[float, float]:
    """The middle of the piece's footprint, in kit units about its origin."""
    x0, y0, x1, y1 = _box(piece)
    return (x0 + x1) / 2, (y0 + y1) / 2


def objects(piece: str, place: Callable[[float, float], Tuple[float, float]], scale: float, turn: float,
            group: str, layer: str, sheet_height: float, identity: Callable[[], str]) -> List[Dict[str, Any]]:
    """The piece as scene objects.

    ``place(x, y)`` takes a point in kit units, already turned, to canvas
    units (1000 across); ``scale`` is canvas units per kit unit and ``turn``
    the piece's turn in degrees, so a bed can lie with its head to any wall.
    """
    cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    result = []
    for part in _parts(piece):
        x, y = place(part["x"] * cos - part["y"] * sin, part["x"] * sin + part["y"] * cos)
        angle = ((part.get("angle", 0) + turn + 180.0) % 360.0) - 180.0
        item = {"id": identity(), "kind": part["kind"], "name": part["name"], "x": round(x / 10.0, 4),
                "y": round(y / sheet_height * 100.0, 4), "size": round(max(.25, part["h"] * scale / 10.0), 4),
                "aspect": round(part["w"] / part["h"], 6), "angle": round(angle, 4), "fill": part["fill"],
                "stroke": part["stroke"], "width": part["width"], "group": group,
                "group_names": [NAMES[piece]], "layer": layer}
        if "points" in part:
            item["points"] = part["points"]
        result.append(item)
    return result

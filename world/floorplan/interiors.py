"""Fit the Rooms and furnishings kit to a building's actual walls.

The floor raster uses metres for collisions, including door swings, landings
and fractional squares. Only the placements leave this module, in the same
five-foot square coordinates as the other floor-plan programs.
"""
from __future__ import annotations

import math
from typing import List, Tuple

from ..scene_height import UNIT_METRES

CELL_FT = 5


def sheet_width_m(columns):
    """Use one scale for the walls and collision raster, including half-cell ties."""
    return columns * CELL_FT * UNIT_METRES["ft"]


SQUARE_M = sheet_width_m(1)

#: A flight of stairs in metres, across and along its climb, and the landing
#: kept clear at each end of it.
STAIR_W, STAIR_L, LANDING_M = 1.0, 3.4, 0.9
#: Clear floor kept round a placed piece, and round a doorway so its door
#: swings and the way through stays open.
CLEAR_M, DOORWAY_M = 0.35, 1.1
#: A piece that may stand anywhere in a room keeps about this far from the
#: pieces already in it, where the room allows.
SPREAD_M = 3.0
#: Raster cells a metre, when finding room for furniture.
PX = 10
#: The most cells one floor's raster holds. Finding room for a piece keeps
#: several whole-floor tables, so a 400 m hall at ``PX`` took 2.6 GB; past
#: this a floor is drawn coarser instead (a house is far below it).
MAX_FLOOR_CELLS = 500_000
#: Pieces the kit has no drawing for: one named shape each, which the
#: isometric view stands up by its name. Name, width and depth in metres,
#: colour, height in feet. A stair is given no height: the isometric view
#: climbs it to the floor above, and a flight is not a wall a tabletop or
#: a line of sight should stop at.
SIMPLE = {"altar": ("Altar", 2.4, 1.0, "#efe6d0", 3.5), "bench": ("Bench", 2.0, 0.45, "#ad8555", 1.5),
          "anvil": ("Anvil", 0.8, 0.45, "#5b5148", 2.5), "stairs": ("Stairs", STAIR_W, STAIR_L, "#b9b09c", 0)}
#: Pieces drawn as one of the scene's own symbols (``map_objects`` kinds):
#: name, the side of its square in metres, colour, height in feet.
STAMPS = {"brazier": ("Brazier", 0.8, "#5a5048", 3)}
#: Pieces that stand with their back to a wall; the rest stand in the room.
AGAINST_WALL = frozenset({"bed", "hearth", "bookcase", "barrels", "chest", "altar", "stairs"})
#: The light each fire gives, as the editor's own kinds of light
#: (``render-objects.js`` LIGHT_KINDS): name, colour, reach in feet,
#: intensity and softness.
LIGHTS = {"hearth": ("Hearth", "#ff9a4d", 40, .9, .65), "brazier": ("Brazier", "#ff8a3d", 30, .85, .6),
          "altar": ("Altar candles", "#ffd08a", 15, .7, .75), "lantern": ("Lantern", "#ffdca8", 60, .8, .5)}
#: Buildings laid out as a nave: an altar and pews facing it.
TEMPLES = frozenset({"temple", "chapel", "shrine"})
#: Buildings whose first room gets a brazier, and those lit by a hanging
#: lantern because nothing in them burns.
BRAZIERS = frozenset({"tower", "keep", "castle", "citadel", "gatehouse", "barracks"})
LANTERNS = frozenset({"market", "barn", "granary", "mill", "windmill", "watermill", "stable", "building"})
#: The pews: an aisle down the middle, the gap between two pews in a row,
#: the step from one row to the next, and the first row's distance from
#: the altar. A temple holds at most ``MAX_PEWS`` of them.
AISLE_M, PEW_GAP_M, PEW_ROW_M, PEW_FRONT_M, MAX_PEWS = 1.4, 0.4, 1.3, 2.0, 32
#: The most pews either side of the aisle in one row.
PEWS_A_SIDE = 4


def _area_m2(plan, room) -> float:
    return float(room.sum()) / (plan.cells * plan.cells)


def _furnishings(kind: str, storey: int, storeys: int, first: bool, rooms: int, area: float = 0.0) -> List[str]:
    """What furnishes a room, in the order it is tried. ``first`` is the room
    a visitor walks into (or, upstairs, the one the stairs arrive in);
    ``area`` its floor in square metres, so a great room gets more than a
    small one. A piece that does not fit is left out; nothing is crowded
    past a wall. A temple's nave and a hall's tables are laid out by
    purpose first (``_temple``, ``_hall``)."""
    if storey < 0:
        return ["barrels", "barrels", "chest", "barrels", "chest"]
    if kind in TEMPLES:
        return ["altar"] + ["bench"] * 8 if storey == 0 else ["chest", "bookcase"]
    if kind == "market":
        return ["round-table", "barrels", "chest", "barrels", "chest"]
    if kind in ("barn", "granary", "mill", "windmill", "watermill"):
        return ["barrels", "barrels", "chest", "barrels", "chest"] if storey == 0 else ["barrels", "chest"]
    if kind == "forge":
        return ["hearth", "anvil", "barrels", "chest"] if storey == 0 else ["bed", "chest"]
    if kind == "hall":
        if storey == 0:
            # The tables are the hall's own (``_hall``); a great hall gets
            # round tables for the rest of the floor and stores by the walls.
            more = max(0, min(4, int(area // 120)))
            return ["hearth", "dining", "dining"] + ["round-table"] * (1 + more) + ["barrels", "chest"] * (1 + more // 2)
        more = max(0, min(4, int(area // 60)))
        return ["bed", "chest"] * (1 + more) + ["bookcase", "rug"]
    if kind in ("tavern", "inn"):
        if storey == 0:
            return ["hearth", "round-table", "round-table", "round-table", "barrels"] if first \
                else ["barrels", "barrels", "chest"]
        return ["bed", "chest"]
    if kind in ("tower", "keep", "castle", "citadel", "gatehouse"):
        if storey == 0:
            return ["barrels", "chest", "dining"] if first else ["barrels", "chest"]
        return ["bed", "bookcase", "chest", "rug"]
    # A house, a shanty, anything else lived in.
    if storey > 0:
        return ["bed", "chest", "rug"]
    if storeys == 1 and rooms == 1:
        return ["hearth", "bed", "dining", "chest"]
    if first:
        return ["hearth", "dining", "barrels"]
    return ["bed", "chest", "rug"] if storeys == 1 else ["bookcase", "barrels", "chest"]


def _footprint(piece: str) -> Tuple[float, float]:
    from ..interior_kit import reach
    if piece in SIMPLE:
        return SIMPLE[piece][1], SIMPLE[piece][2]
    if piece in STAMPS:
        return STAMPS[piece][1], STAMPS[piece][1]
    w, d = reach(piece)
    return w / 100.0, d / 100.0


class InteriorFloor:
    """One floor of the interior as a raster in the building's own frame.

    The frame runs along the building's longest wall, so furniture lines up
    with the walls. Walls and doorways are drawn in; the spaces they leave
    apart are the rooms; what is placed is kept clear of what comes next.
    """

    def __init__(self, outline, per_m, barriers, doorways, blocked=()):
        import cv2
        import numpy as np
        from PIL import Image, ImageDraw
        count = len(outline)
        longest = max(range(count), key=lambda i: math.dist(outline[i], outline[(i + 1) % count]))
        a, b = outline[longest], outline[(longest + 1) % count]
        length = math.dist(a, b)
        self.a, self.per_m = a, per_m
        self.along = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        self.across = (-self.along[1], self.along[0])
        self.angle = math.degrees(math.atan2(self.along[1], self.along[0]))
        frame = [self.frame(p) for p in outline]
        self.u0 = min(p[0] for p in frame) - .5
        self.v0 = min(p[1] for p in frame) - .5
        extent = (max(p[0] for p in frame) - self.u0 + .5) * (max(p[1] for p in frame) - self.v0 + .5)
        # Cells a metre on this floor: ``PX``, unless the building is so big
        # the raster would pass MAX_FLOOR_CELLS.
        cells = self.cells = PX if extent * PX * PX <= MAX_FLOOR_CELLS else math.sqrt(MAX_FLOOR_CELLS / extent)
        width = math.ceil((max(p[0] for p in frame) - self.u0 + .5) * cells) + 1
        height = math.ceil((max(p[1] for p in frame) - self.v0 + .5) * cells) + 1
        floor = Image.new("L", (width, height), 0)
        ImageDraw.Draw(floor).polygon([self.px(p) for p in outline], fill=1)
        walls = Image.new("L", (width, height), 0)
        pen = ImageDraw.Draw(walls)
        thick = max(2, round(.3 * cells))
        for line in barriers:
            pen.line([self.px(p) for p in line], fill=1, width=thick)
            for p in line:
                x, y = self.px(p)
                pen.ellipse([x - thick / 2, y - thick / 2, x + thick / 2, y + thick / 2], fill=1)
        self.room = (np.asarray(floor) == 1) & (np.asarray(walls) == 0)
        _, self.labels = cv2.connectedComponents(self.room.astype(np.uint8), connectivity=4)
        # Doorways and anything already standing are kept clear.
        keep = Image.new("L", (width, height), 0)
        pen = ImageDraw.Draw(keep)
        reach = DOORWAY_M * cells
        self.doors = [self.px(p) for p in doorways]
        for x, y in self.doors:
            pen.ellipse([x - reach, y - reach, x + reach, y + reach], fill=1)
        for ring in blocked:
            pen.polygon([self.px(p) for p in ring], fill=1)
        self.taken = np.asarray(keep) == 1
        #: The middle of every piece placed so far, in raster cells: a piece
        #: that may stand anywhere keeps its distance from them.
        self.placed: List[Tuple[float, float]] = []

    def frame(self, p):
        """A canvas point in metres along and across the building."""
        dx, dy = p[0] - self.a[0], p[1] - self.a[1]
        return ((dx * self.along[0] + dy * self.along[1]) / self.per_m,
                (dx * self.across[0] + dy * self.across[1]) / self.per_m)

    def canvas(self, u, v):
        return [self.a[0] + (u * self.along[0] + v * self.across[0]) * self.per_m,
                self.a[1] + (u * self.along[1] + v * self.across[1]) * self.per_m]

    def px(self, p):
        u, v = self.frame(p)
        return ((u - self.u0) * self.cells, (v - self.v0) * self.cells)

    def standing_squares(self, step):
        """Centres of five-foot squares clear of door swings, kit and stair landings."""
        import cv2
        import numpy as np
        free = (self.room & ~self.taken).astype(np.uint8)
        distance = cv2.distanceTransform(free, cv2.DIST_L2, 5)
        rows, cols = distance.shape
        # Search only the footprint, even on the widest sheet.
        corners = [self.canvas(self.u0+u/self.cells, self.v0+v/self.cells)
                   for u in (0, cols) for v in (0, rows)]
        xs, ys = zip(*corners)
        candidates = []
        for j in range(math.floor(min(ys)/step), math.ceil(max(ys)/step)):
            for i in range(math.floor(min(xs)/step), math.ceil(max(xs)/step)):
                x, y = self.px(((i+.5)*step, (j+.5)*step))
                u, v = round(x), round(y)
                if 0 <= u < cols and 0 <= v < rows and distance[v, u] >= .38*self.cells:
                    candidates.append((float(distance[v, u]), i+.5, j+.5))
        return [(x, y) for _, x, y in sorted(candidates, reverse=True)]

    def rooms(self, start):
        """Room masks, the one holding ``start`` (a canvas point) first, then
        the others largest first; slivers under two square metres are left."""
        import numpy as np
        cells = self.cells
        x, y = (int(round(c)) for c in self.px(start))
        near = self.labels[max(0, y - 6):y + 7, max(0, x - 6):x + 7]
        first = int(np.bincount(near[near > 0]).argmax()) if (near > 0).any() else 0
        sizes = np.bincount(self.labels.ravel())
        order = sorted((label for label in range(1, len(sizes)) if sizes[label] >= 2 * cells * cells),
                       key=lambda label: (label != first, -sizes[label], label))
        return [self.labels == label for label in order]

    def place(self, piece, room):
        """Where ``piece`` fits in ``room``: (centre u, v in metres, quarter
        turns from the frame) or None. Pieces for a wall stand with their
        back to one, as far from the doors as the room allows; the others as
        near the middle of the room as they fit."""
        import numpy as np
        cells = self.cells
        w, d = _footprint(piece)
        stairs = piece == "stairs"
        if stairs:
            d += 2 * LANDING_M
        free = room & ~self.taken
        rows, cols = free.shape
        total = np.pad(free.astype(np.int32), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        inside = np.pad(room.astype(np.int32), ((3, 3), (3, 3)))
        inside = np.pad(inside, ((1, 0), (1, 0))).cumsum(0).cumsum(1)

        def box(table, y0, x0, h, w_):
            return table[y0 + h, x0 + w_] - table[y0, x0 + w_] - table[y0 + h, x0] + table[y0, x0]

        ys_room, xs_room = np.nonzero(room)
        if not len(xs_room):
            return None
        middle = (xs_room.mean(), ys_room.mean())
        long_across = (xs_room.max() - xs_room.min()) >= (ys_room.max() - ys_room.min())
        best = None
        for turn in range(4):
            wide, deep = (w, d) if turn % 2 == 0 else (d, w)
            wp, dp = math.ceil(wide * cells), math.ceil(deep * cells)
            if wp >= cols or dp >= rows:
                continue
            y0, x0 = np.mgrid[0:rows - dp + 1, 0:cols - wp + 1]
            fits = box(total, y0, x0, dp, wp) == wp * dp
            if not fits.any():
                continue
            y0, x0 = y0[fits], x0[fits]
            cx, cy = x0 + wp / 2, y0 + dp / 2
            if piece in AGAINST_WALL:
                # The side it stands against: the top of its drawing, or for
                # a stair its left side, so it climbs along the wall.
                side = (["left", "top", "right", "bottom"] if stairs else ["top", "right", "bottom", "left"])[turn]
                sy, sx = y0 + 3, x0 + 3                      # into the padded table
                if side == "top":
                    strip, size = box(inside, sy - 2, sx, 2, wp), 2 * wp
                elif side == "bottom":
                    strip, size = box(inside, sy + dp, sx, 2, wp), 2 * wp
                elif side == "left":
                    strip, size = box(inside, sy, sx - 2, dp, 2), 2 * dp
                else:
                    strip, size = box(inside, sy, sx + wp, dp, 2), 2 * dp
                ok = strip <= size * .1
                if not ok.any():
                    continue
                cx, cy = cx[ok], cy[ok]
                # Away from the doors, and past a few metres from them, as
                # square to the room as it can be: an altar faces the door.
                score = .25 * np.hypot(cx - middle[0], cy - middle[1])
                if self.doors:
                    doors = np.asarray(self.doors)
                    score = score - np.minimum(4 * cells, np.min(np.hypot(
                        cx[:, None] - doors[None, :, 0], cy[:, None] - doors[None, :, 1]), axis=1))
                score = score + self._crowding(cx, cy)
            else:
                score = np.hypot(cx - middle[0], cy - middle[1])
                # A long piece lies along the room's length.
                if (wide >= deep) != long_across:
                    score = score + cells * .5
                # Spread out: a second table goes to its own part of the room,
                # not beside the first.
                score = score + 2 * self._crowding(cx, cy)
            index = int(np.argmin(score))
            if best is None or score[index] < best[0] - 1e-9:
                best = (float(score[index]), float(cx[index]), float(cy[index]), turn, wp, dp)
        if best is None:
            return None
        _, cx, cy, turn, wp, dp = best
        self._take(cx, cy, wp, dp)
        return cx / cells + self.u0, cy / cells + self.v0, turn

    def _crowding(self, cx, cy):
        """How far each candidate middle falls inside ``SPREAD_M`` of a piece
        already placed, in raster cells: nothing past it."""
        import numpy as np
        if not self.placed:
            return 0.0
        # One placed piece at a time: a vast hall has half a million
        # candidates, and a table of them by every piece would not fit.
        nearest = np.full(len(cx), np.inf)
        for px, py in self.placed:
            np.minimum(nearest, np.hypot(cx - px, cy - py), out=nearest)
        return np.maximum(0.0, SPREAD_M * self.cells - nearest)

    def _take(self, cx, cy, wp, dp, clear_m=CLEAR_M):
        """Mark a placed piece's box (raster cells about ``cx, cy``) and the
        clear floor round it as taken: nothing placed later overlaps it."""
        clear = round(clear_m * self.cells)
        x0, y0 = int(round(cx - wp / 2)), int(round(cy - dp / 2))
        self.taken[max(0, y0 - clear):y0 + dp + clear, max(0, x0 - clear):x0 + wp + clear] = True
        self.placed.append((float(cx), float(cy)))

    def place_at(self, piece, room, u, v, quarter, clear_m=CLEAR_M):
        """``piece`` standing exactly at (u, v) metres, turned ``quarter``
        quarters, if all of it is free floor of ``room``: the spot, or None."""
        cells = self.cells
        w, d = _footprint(piece)
        wide, deep = (w, d) if quarter % 2 == 0 else (d, w)
        wp, dp = math.ceil(wide * cells), math.ceil(deep * cells)
        cx, cy = (u - self.u0) * cells, (v - self.v0) * cells
        x0, y0 = int(round(cx - wp / 2)), int(round(cy - dp / 2))
        rows, cols = room.shape
        if x0 < 0 or y0 < 0 or x0 + wp > cols or y0 + dp > rows:
            return None
        box = (slice(y0, y0 + dp), slice(x0, x0 + wp))
        if not room[box].all() or self.taken[box].any():
            return None
        self._take(cx, cy, wp, dp, clear_m)
        return u, v, quarter

    def axis(self, room, door, inward):
        """The room's long axis from a door: where the door is (u, v metres),
        the unit step into the room along the grid (du, dv), and how far the
        room runs that way from the door before its far wall, in metres."""
        import numpy as np
        cells = self.cells
        du, dv = inward
        if abs(du) >= abs(dv):
            step = (1.0 if du > 0 else -1.0, 0.0)
        else:
            step = (0.0, 1.0 if dv > 0 else -1.0)
        u, v = door
        rows, cols = room.shape
        inside, run, t = False, 0.0, 0.0
        limit = (rows + cols) / cells
        while t < limit:
            x = int((u + step[0] * t - self.u0) * cells)
            y = int((v + step[1] * t - self.v0) * cells)
            if not (0 <= x < cols and 0 <= y < rows):
                break
            here = bool(room[y, x])
            if here:
                inside, run = True, t
            elif inside:
                break
            t += 1.0 / cells
        return (u, v), step, run if inside else 0.0


def _facing(step: Tuple[float, float]) -> int:
    """The quarter turn that sets a wall piece's back (the top of its
    drawing) toward ``step``, a unit step along the grid."""
    return {(0.0, -1.0): 0, (1.0, 0.0): 1, (0.0, 1.0): 2, (-1.0, 0.0): 3}[step]


def _across(step: Tuple[float, float]) -> int:
    """The quarter turn that lays a long piece across ``step``."""
    return 1 if step[0] else 0


def _sideways(plan, room, at, side, limit):
    """How far the room's floor runs from ``at`` (u, v metres) along
    ``side``, a unit step, before a wall: at most ``limit`` metres."""
    rows, cols = room.shape
    t, step = 0.0, 1.0 / plan.cells
    while t < limit:
        x = int((at[0] + side[0] * t - plan.u0) * plan.cells)
        y = int((at[1] + side[1] * t - plan.v0) * plan.cells)
        if not (0 <= x < cols and 0 <= y < rows) or not room[y, x]:
            break
        t += step
    return t


def _nearest_fit(plan, room, piece, at, side, quarter, reach=3.0, clear_m=CLEAR_M):
    """``piece`` placed at ``at`` or, failing that, as little to one side of
    it as fits, out to ``reach`` metres: the spot, or None."""
    for offset in [0.0] + [sign * k * .25 for k in range(1, int(reach / .25) + 1) for sign in (1, -1)]:
        spot = plan.place_at(piece, room, at[0] + side[0] * offset, at[1] + side[1] * offset, quarter, clear_m)
        if spot:
            return spot
    return None


def _nave(plan, room, door, inward):
    """The line a temple's nave runs along: in from the door when the door
    is at an end of the room, else down the room's length, toward the end
    farther from the door (a side door opens onto the nave). As
    ``InteriorFloor.axis``: where it starts, its unit step and its length."""
    import numpy as np
    start, step, run = plan.axis(room, door, inward)
    ys, xs = np.nonzero(room)
    if not len(xs):
        return start, step, run
    extent_u, extent_v = (xs.max() - xs.min()) / plan.cells, (ys.max() - ys.min()) / plan.cells
    if run >= .75 * max(extent_u, extent_v):
        return start, step, run
    centre = ((xs.max() + xs.min()) / 2 / plan.cells + plan.u0, (ys.max() + ys.min()) / 2 / plan.cells + plan.v0)
    if extent_u >= extent_v:
        step = (1.0 if centre[0] >= door[0] else -1.0, 0.0)
    else:
        step = (0.0, 1.0 if centre[1] >= door[1] else -1.0)
    back = _sideways(plan, room, centre, (-step[0], -step[1]), extent_u + extent_v)
    near = (centre[0] - step[0] * back, centre[1] - step[1] * back)
    return plan.axis(room, near, step)


def _temple(plan, room, door, inward, put) -> bool:
    """A temple's nave: the altar against the far wall on the line in from
    the door, a brazier either side of it, and rows of pews facing it either
    side of an aisle down the middle, from the altar back toward the door.
    False when the room has no length to lay a nave along."""
    start, step, run = _nave(plan, room, door, inward)
    _, altar_d = _footprint("altar")
    if run < altar_d + PEW_FRONT_M + 2.0:
        return False
    side = (-step[1], step[0])
    at = lambda t, offset=0.0: (start[0] + step[0] * t + side[0] * offset, start[1] + step[1] * t + side[1] * offset)
    altar_t = run - altar_d / 2 - .3
    altar = _nearest_fit(plan, room, "altar", at(altar_t), side, _facing(step), reach=4.0)
    if altar is None:
        return False
    put("altar", altar)
    # The altar may have moved off the line to fit: the nave follows it.
    along = (altar[0] - start[0]) * step[0] + (altar[1] - start[1]) * step[1]
    across = (altar[0] - start[0]) * side[0] + (altar[1] - start[1]) * side[1]
    altar_w, _ = _footprint("altar")
    for sign in (1, -1):
        spot = plan.place_at("brazier", room, *at(along, across + sign * (altar_w / 2 + .8)), 0)
        if spot:
            put("brazier", spot)
    bench_w, bench_d = _footprint("bench")
    pews, row = 0, along - altar_d / 2 - PEW_FRONT_M - bench_d / 2
    while row > DOORWAY_M + 1.0 and pews < MAX_PEWS:
        for sign in (1, -1):
            for k in range(PEWS_A_SIDE):
                offset = across + sign * (AISLE_M / 2 + bench_w / 2 + k * (bench_w + PEW_GAP_M))
                spot = pews < MAX_PEWS and plan.place_at("bench", room, *at(row, offset), _across(step), .15)
                if not spot:
                    break                             # the row stops at its wall
                put("bench", spot)
                pews += 1
        row -= PEW_ROW_M
    return True


def _hall(plan, room, door, inward, put) -> bool:
    """A feasting hall: the high table across the far end, long tables down
    the hall toward the door (two lines in a wide hall); the hearth, round
    tables and stores follow, each where its purpose puts it. False when
    the hall is too short for a high table."""
    start, step, run = plan.axis(room, door, inward)
    table_w, table_d = _footprint("dining")
    if run < table_d + 2.0:
        return False
    side = (-step[1], step[0])
    at = lambda t, offset=0.0: (start[0] + step[0] * t + side[0] * offset, start[1] + step[1] * t + side[1] * offset)
    # The hall's width across the line in, measured halfway down it: the
    # tables stand on its middle line, wherever along the wall the door is.
    middle = at(run / 2)
    left = _sideways(plan, room, middle, side, 200.0)
    right = _sideways(plan, room, middle, (-side[0], -side[1]), 200.0)
    centre = (left - right) / 2
    width = left + right
    high_t = run - table_d / 2 - 1.0
    high = _nearest_fit(plan, room, "dining", at(high_t, centre), side, _across(step), reach=width / 2)
    if high is not None:
        put("dining", high)
    lines = [centre - width / 4, centre + width / 4] if width >= 2 * table_d + 6.0 else [centre]
    along = _across(step) ^ 1
    for offset in lines:
        t = high_t - table_d / 2 - 1.6 - table_w / 2
        for _ in range(4):
            if t < DOORWAY_M + 1.5 + table_w / 2:
                break
            spot = plan.place_at("dining", room, *at(t, offset), along)
            if spot:
                put("dining", spot)
            t -= table_w + .9
    return True


def _stair_ring(plan, spot):
    """The corners of a placed stair, in canvas units, without its landings."""
    u, v, quarter = spot
    half_w, half_l = STAIR_W / 2, STAIR_L / 2
    if quarter % 2:
        half_w, half_l = half_l, half_w
    return [plan.canvas(u + du, v + dv) for du, dv in
            ((-half_w, -half_l), (half_w, -half_l), (half_w, half_l), (-half_w, half_l))]


def _landing(plan, spot):
    """Where the stair arrives on the floor above: past its top edge."""
    u, v, quarter = spot
    reach = STAIR_L / 2 + LANDING_M / 2
    du, dv = [(0, -reach), (reach, 0), (0, reach), (-reach, 0)][quarter]
    return plan.canvas(u + du, v + dv)


def furnish_interior(outline, barriers, doorways, *, columns, start, avoid, entrance, outward,
                     kind, storey, storeys, cellar=False, standing=None):
    """Plan one storey on a 1000-unit-wide drawing. Keep the raster private.

    The return value holds ordinary prop placements, light anchors and an
    optional flights up and down. Only the landing and stairwell polygon are
    returned in drawing units, for the next storey's partition cuts.
    """
    step = 1000 / columns
    plan = InteriorFloor(outline, 1000 / sheet_width_m(columns), barriers, doorways, [avoid] if avoid else ())
    rooms = plan.rooms(start)
    furniture, lights = [], []

    def placement(piece, spot, index):
        x, y = plan.canvas(*spot[:2])
        w, d = _footprint(piece)
        return dict(prop="kit." + piece, room=f"r{index + 1}", variant=0,
                    x=x / step, y=y / step, angle=plan.angle + 90 * spot[2],
                    size_sq=d / SQUARE_M, aspect=w / d)

    def reserve_flight():
        for index, room in enumerate(rooms):
            spot = plan.place("stairs", room)
            if spot is not None:
                return placement("stairs", spot, index), _landing(plan, spot), _stair_ring(plan, spot)
        return None

    # Reserve both footprints and their landings before dressing the room.
    # A narrow cottage can run out of space. Never draw an orphan level.
    up = reserve_flight() if 0 <= storey < storeys - 1 else None
    down = reserve_flight() if cellar and storey == 0 else None
    if storey >= 0 and up is None:
        storeys = storey + 1

    def put(piece, spot):
        prop = placement(piece, spot, index)
        furniture.append(prop)
        if storey == 0 and piece in LIGHTS:
            lights.append((piece, (prop["x"], prop["y"])))

    # The way in, in the floor plan's frame: where a nave or a hall runs from.
    door_uv = plan.frame(entrance)
    inward_uv = (-(outward[0] * plan.along[0] + outward[1] * plan.along[1]),
                 -(outward[0] * plan.across[0] + outward[1] * plan.across[1]))
    for index, room in enumerate(rooms):
        pieces = _furnishings(kind, storey, storeys, index == 0, len(rooms), _area_m2(plan, room))
        if storey == 0 and index == 0 and kind in TEMPLES and _temple(plan, room, door_uv, inward_uv, put):
            pieces = []
        elif storey == 0 and index == 0 and kind == "hall" and _hall(plan, room, door_uv, inward_uv, put):
            pieces = [piece for piece in pieces if piece != "dining"]
        if storey == 0 and index == 0 and kind in BRAZIERS:
            pieces = pieces + ["brazier"]
        for piece in pieces:
            spot = plan.place(piece, room)
            if spot is not None:
                put(piece, spot)
    if storey == 0 and not lights and kind in LANTERNS and rooms:
        # Nothing here burns: a lantern hangs in the middle of the way in.
        import numpy as np
        ys, xs = np.nonzero(rooms[0])
        x, y = plan.canvas(xs.mean() / plan.cells + plan.u0, ys.mean() / plan.cells + plan.v0)
        lights.append(("lantern", (x / step, y / step)))
    if storey == 0 and standing is not None:
        standing.extend(plan.standing_squares(step))
    return furniture, lights, up, down

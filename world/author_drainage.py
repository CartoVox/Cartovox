"""Which way each author river runs, over the ground it was drawn on.

An author's rivers come as lines, without a direction: a picture or a
drawing does not say which end is the spring. A river drawn alone has one
mouth, but a map drawn river by river has hundreds, and at a world's cell
size the springs of neighbouring basins touch across the divide between
them. Taken as one connected mask, such a map is one river: it used to be
given one mouth and cut downhill to it through every range between
(5.7 km deep on a tester's continent).

Here the lines are a graph -- a cell is joined to the next along its own
line, to the line it ends on, and to the lake it enters -- and every line end
on the coast is a mouth. Water is let in at all the mouths at once and rises
up the lines, always over the lowest ground first, so each reach drains to
the mouth it climbs least to reach, and two basins part at the highest
ground between them.
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

#: Not on an author river or lake.
OFF = -2
#: A mouth: the water leaves the line here, to the sea or by the ground.
MOUTH = -1
#: A drawn lake at least this many cells in size has a cell of its own.
MIN_LAKE_CELLS = .5
#: Rounds of ending rivers short of ground too high to cross; each round
#: settles every river that does not depend on another's new end.
MAX_PARTINGS = 200
#: A network with no mouth on the coast is joined to the next river, lake or
#: sea this many cells from one of its ends.
JOIN_CELLS = 3


@dataclass
class Drainage:
    """The author's rivers and lakes as one forest on the grid (flat cells)."""
    #: The next cell downstream; MOUTH at a mouth, OFF off the network.
    down: np.ndarray
    #: Network cells, every cell after the one it drains to.
    order: List[int]
    #: 0 off the lakes, else a lake's number (1...).
    lake: np.ndarray
    #: The first and last land cell of each line.
    ends: List[int] = field(default_factory=list)
    #: River cells added to join a network that stopped short.
    joined: List[int] = field(default_factory=list)
    joined_ends: int = 0
    #: Cells where a river ends inland because the ground on its way rises
    #: further than ``climb_m`` above it.
    parted: List[int] = field(default_factory=list)
    #: What became of each lake drawn (:func:`lake_numbers`).
    lakes: List[Dict[str, object]] = field(default_factory=list)
    #: The ground is the author's own: rivers are fitted to it, not it to them.
    heights_win: bool = False
    to_sea: int = 0
    to_lake: int = 0
    inland: int = 0


def _touching(a: int, b: int, width: int) -> bool:
    across = abs(a % width - b % width)
    return abs(a // width - b // width) <= 1 and min(across, width - across) <= 1


def around(cell: int, width: int, height: int, reach: int = 1):
    row, column = divmod(cell, width)
    for r in range(max(0, row - reach), min(height, row + reach + 1)):
        for dx in range(-reach, reach + 1):
            if r != row or dx:
                yield r * width + (column + dx) % width


def straight(a: int, b: int, width: int) -> List[int]:
    """Cells strictly between ``a`` and ``b``, the short way round."""
    (ra, ca), (rb, cb) = divmod(a, width), divmod(b, width)
    if cb - ca > width / 2:
        cb -= width
    elif ca - cb > width / 2:
        cb += width
    steps = max(abs(rb - ra), abs(cb - ca))
    return [int(round(ra + (rb - ra) * i / steps)) * width
            + int(round(ca + (cb - ca) * i / steps)) % width for i in range(1, steps)]


def drain(ground: np.ndarray, land: np.ndarray, paths: Sequence[Sequence[int]],
          lakes: np.ndarray, width: int, *, climb_m: float = np.inf) -> Drainage:
    """The forest of ``paths`` (each line's cells in drawing order) and
    ``lakes`` (flat lake numbers, 0 off them) over ``ground``.

    ``climb_m`` is how far above the water behind it a sill may stand and
    still be crossed. Where the ground is the author's own, a river that
    would have to be cut deeper than that ends at its lowest cell instead,
    and its water goes on by the ground."""
    height = land.size // width
    links: Dict[int, set] = {}

    def link(a: int, b: int) -> None:
        links.setdefault(a, set()).add(b)
        links.setdefault(b, set()).add(a)

    def beside_sea(cell: int) -> bool:
        return any(not land[other] for other in around(cell, width, height))

    mouths = set()
    ends = []
    for cell in np.flatnonzero(lakes).tolist():
        links.setdefault(cell, set())
        for other in around(cell, width, height):
            if lakes[other] == lakes[cell]:
                link(cell, other)
    for path in paths:
        path = [int(cell) for cell in path]
        dry = [index for index, cell in enumerate(path) if land[cell]]
        for index in dry:
            cell = path[index]
            links.setdefault(cell, set())
            last = index + 1 >= len(path) or not _touching(cell, path[index + 1], width)
            first = index == 0 or not _touching(path[index - 1], cell, width)
            if not last and land[path[index + 1]]:
                link(cell, path[index + 1])
            if first or last or not land[path[index - 1]] or not land[path[index + 1]]:
                ends.append(cell)
    ends = list(dict.fromkeys(ends))
    for cell in ends:
        if lakes[cell]:
            continue
        if beside_sea(cell):
            mouths.add(cell)
        for other in around(cell, width, height):
            if lakes[other]:
                link(cell, other)

    def spread(start: int, seen: Dict[int, int], name: int) -> List[int]:
        seen[start] = name
        piece = [start]
        for cell in piece:
            for other in links[cell]:
                if other not in seen:
                    seen[other] = name
                    piece.append(other)
        return piece

    owner: Dict[int, int] = {}
    pieces: List[List[int]] = []
    for cell in list(links):
        if cell not in owner:
            pieces.append(spread(cell, owner, len(pieces)))
    has_mouth = [any(cell in mouths for cell in piece) for piece in pieces]
    has_lake = [any(lakes[cell] for cell in piece) for piece in pieces]
    parent = list(range(len(pieces)))

    def find(piece: int) -> int:
        while parent[piece] != piece:
            parent[piece] = parent[parent[piece]]
            piece = parent[piece]
        return piece

    # Nearest first, each network that has no mouth once.
    ways = []
    for cell in ends:
        own = owner[cell]
        # A network that ends in a lake has its water's end: it is joined
        # only to what its line touches.
        if has_mouth[own] or lakes[cell]:
            continue
        for other in around(cell, width, height, 1 if has_lake[own] else JOIN_CELLS):
            if (other in owner and owner[other] != own) or not land[other]:
                row, column = divmod(cell, width)
                across = abs(column - other % width)
                apart = np.hypot(row - other // width, min(across, width - across))
                # What touches comes first, from the lowest end: the mouth of
                # a river, before its springs.
                ways.append((max(1.5, float(apart)), float(ground[cell]), cell, other))
    ways.sort()
    result = Drainage(ends=ends, down=np.full(land.size, OFF, dtype=np.int64), order=[],
                      lake=np.asarray(lakes, dtype=np.int64))
    for _apart, _height, cell, other in ways:
        a = find(owner[cell])
        b = find(owner[other]) if other in owner else -1
        if a == b or has_mouth[a]:
            continue
        chain = [cell, *straight(cell, other, width)]
        if not all(land[step] for step in chain):
            chain = chain[:next(i for i, step in enumerate(chain) if not land[step])]
            b = -1
        # The gap between a river and the next is not a way through a ridge.
        top = max([float(ground[step]) for step in chain[1:]] + ([float(ground[other])] if b >= 0 else [-np.inf]))
        if top - float(ground[cell]) > climb_m:
            continue
        for step in chain[1:]:
            if step not in links:
                result.joined.append(step)
                owner[step] = a
        for one, two in zip(chain, chain[1:]):
            link(one, two)
        if b >= 0:
            link(chain[-1], other)
            parent[a] = b
        else:
            mouths.add(chain[-1])
            has_mouth[a] = True
        result.joined_ends += 1
    # What is left drains to a coast it only passes, a lake, or its lowest end.
    owner.clear()
    end_set = set(ends)
    for cell in list(links):
        if cell in owner:
            continue
        piece = spread(cell, owner, 0)
        rivers = [one for one in piece if not lakes[one]]
        if any(one in mouths for one in piece):
            result.to_sea += 1
            continue
        if not rivers:
            mouths.add(min(piece, key=lambda one: (ground[one], one)))
            continue
        coastal = [one for one in rivers if beside_sea(one)]
        water = [one for one in piece if lakes[one]]
        if coastal:
            result.to_sea += 1
            pool = coastal
        elif water:
            result.to_lake += 1
            pool = water
        else:
            result.inland += 1
            pool = [one for one in rivers if one in end_set] or rivers
        mouths.add(min(pool, key=lambda one: (ground[one], one)))
    # A lake lies level: it is crossed at its lowest ground.
    level = {}
    for cell in np.flatnonzero(lakes).tolist():
        number = int(lakes[cell])
        level[number] = min(level.get(number, np.inf), float(ground[cell]))

    def stand(cell: int) -> float:
        return level[int(lakes[cell])] if lakes[cell] else float(ground[cell])

    for _ in range(MAX_PARTINGS):
        result.down[:] = OFF
        result.order.clear()
        heap = [(stand(cell), 0, cell, MOUTH) for cell in sorted(mouths)]
        heapq.heapify(heap)
        while heap:
            head, steps, cell, below = heapq.heappop(heap)
            if result.down[cell] != OFF:
                continue
            result.down[cell] = below
            result.order.append(cell)
            for other in links[cell]:
                if result.down[other] == OFF:
                    heapq.heappush(heap, (max(head, stand(other)), steps + 1, other, cell))
        if not np.isfinite(climb_m):
            break
        # Down every river, the lowest water so far and where it stood: a
        # sill too far above it is not cut, and the water ends down there.
        # Only the first such end down each river is taken in a round: what
        # climbs on below it may run back to it once it is there.
        lowest = {cell: (stand(cell), cell) for cell in result.order}
        parted, waiting = set(), set()
        for cell in reversed(result.order):
            below = int(result.down[cell])
            if below < 0:
                continue
            if cell in waiting:
                waiting.add(below)
            elif stand(below) - lowest[cell][0] > climb_m:
                parted.add(lowest[cell][1])
                waiting.add(below)
            else:
                lowest[below] = min(lowest[below], lowest[cell])
        parted -= mouths
        if not parted:
            break
        mouths |= parted
        result.parted.extend(sorted(parted))
    return result


def lake_numbers(rows: Sequence[Mapping[str, object]], land: np.ndarray, width: int
                 ) -> Tuple[np.ndarray, List[Dict[str, object]]]:
    """The cells of each drawn lake as flat lake numbers, and what became of
    each lake: ``held``, ``shared`` (one water body with a lake beside it at
    this cell size), ``small`` (under half a cell) or ``shore`` (nowhere but
    on the coast, where a cell cannot hold water above the sea).

    A lake at least half a cell in size has a cell of its own, even where no
    cell's middle falls inside it: the one under its middle, or beside it
    when that one lies on the coast."""
    from .drawn_rivers import _unwrap, polygon_cells
    height = land.size // width
    land = np.asarray(land, bool).reshape(height, width)
    coast = np.zeros_like(land)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            shifted = np.roll(~land, (dy, dx), axis=(0, 1))
            if dy > 0:
                shifted[:dy] = False
            elif dy < 0:
                shifted[dy:] = False
            coast |= shifted
    dry = land & ~coast
    dry_cells = dry.ravel()
    owner = np.zeros(height * width, np.int32)
    out: List[Dict[str, object]] = []
    sizes = []
    for row in rows:
        ring = _unwrap(row.get("points") or [])
        xs = np.array([(lon + 180.) / 360. * width for lon, _ in ring])
        ys = np.array([(90. - lat) / 180. * height for _, lat in ring])
        sizes.append((.5 * abs(float(np.dot(xs, np.roll(ys, -1)) - np.dot(ys, np.roll(xs, -1)))), xs, ys)
                     if len(ring) >= 3 else (0., xs, ys))
    # Largest first: a pond takes what the lakes leave.
    for index in sorted(range(len(sizes)), key=lambda i: -sizes[i][0]):
        size, xs, ys = sizes[index]
        entry: Dict[str, object] = {"lake": index, "size_cells": round(size, 2), "status": "held"}
        out.append(entry)
        if not len(xs):
            entry["status"] = "small"
            continue
        cells = polygon_cells(rows[index]["points"], width, height)
        cells = cells[dry_cells[cells]]
        if not cells.size:
            if size < MIN_LAKE_CELLS:
                entry["status"] = "small"
                continue
            row, column = int(np.clip(np.floor(ys.mean()), 0, height - 1)), int(np.floor(xs.mean())) % width
            near = [(max(abs(r - ys.mean() + .5), abs(((c + .5 - xs.mean()) + width / 2) % width - width / 2)), r, c)
                    for r in range(max(0, row - 1), min(height, row + 2))
                    for c in ((column + step) % width for step in (-1, 0, 1)) if dry[r, c]]
            if not near:
                entry["status"] = "shore"
                continue
            _apart, r, c = min(near)
            cells = np.array([r * width + c])
        owner[cells[owner[cells] == 0]] = index + 1
    # Lakes that touch are one body of water on this grid.
    numbers = np.zeros(height * width, np.int64)
    flat = owner
    count = 0
    bodies: Dict[int, set] = {}
    for start in np.flatnonzero(flat).tolist():
        if numbers[start]:
            continue
        count += 1
        numbers[start] = count
        body = [start]
        for cell in body:
            bodies.setdefault(count, set()).add(int(flat[cell]) - 1)
            for other in around(cell, width, height):
                if flat[other] and not numbers[other]:
                    numbers[other] = count
                    body.append(other)
    first = {min(members): members for members in bodies.values()}
    leading = set(first)
    in_body = set().union(*bodies.values()) if bodies else set()
    for entry in out:
        if entry["status"] == "held" and entry["lake"] not in leading:
            entry["status"] = "shared" if entry["lake"] in in_body or sizes[entry["lake"]][0] else "small"
    out.sort(key=lambda entry: entry["lake"])
    return numbers, out


#: The world map's grids by detail, as the import review counts them.
DETAIL_GRIDS = (("sketch", 360), ("quick", 720), ("full", 1440))
#: A river with more than this share of its cells on longer rivers' cells
#: has no course of its own on the grid.
RUN_TOGETHER_SHARE = .5


def grid_fit(geometry: Mapping[str, Sequence[Mapping[str, object]]],
             land: Optional[np.ndarray] = None) -> List[Dict[str, object]]:
    """What each detail's grid can hold of the drawn rivers and lakes, placed
    on the world: how many rivers keep a course of their own, rather than
    running along the cells of a longer one, and how many lakes have a cell.
    ``land`` is the coastline over the whole world, when it is known."""
    from PIL import Image
    from .river_inclusion import line_cells
    rows: List[Dict[str, object]] = []
    rivers = [row for row in geometry.get("rivers") or []]
    lakes = [row for row in geometry.get("lakes") or []]
    for detail, width in DETAIL_GRIDS:
        height = width // 2
        if land is None:
            ground = np.ones((height, width), bool)
        else:
            ground = np.asarray(Image.fromarray(np.asarray(land, np.uint8) * 255).resize(
                (width, height), Image.Resampling.BILINEAR)) > 127
        paths = sorted((line_cells(row, width, height) for row in rivers), key=len, reverse=True)
        taken = np.zeros(height * width, bool)
        apart = 0
        for path in paths:
            if len(path) and taken[path].mean() <= RUN_TOGETHER_SHARE:
                apart += 1
            taken[path] = True
        _numbers, status = lake_numbers(lakes, ground.ravel(), width)
        rows.append({"detail": detail, "width": width, "rivers": len(rivers), "rivers_apart": apart,
                     "lakes": len(lakes),
                     "lakes_held": sum(row["status"] in ("held", "shared") for row in status)})
    return rows

"""A drawn or imported route's line, mended into a path of touching cells.

A route the author drew, or one an imported map brought (an Azgaar map's
roads, trails and sea routes; a GeoJSON's lines), is laid as drawn
(``Settlements._lay_author_routes``): the cells under its line, in order.
The saved-route contract (world/transport_integrity.py) asks every route
for a path where each step moves to a touching cell, and stopped the whole
build when one did not. An Azgaar map holds routes that close on themselves
(first point == last), trails that go out to a burg and come back the same
way, and routes that cross their own line; the old cell listing skipped a
cell met a second time, so the path jumped from the cell before the return
to the cell after it, and a 498-route map failed to build (AZ-1).

The line is walked cell by cell (``drawn_rivers.river_cells(walk=True)``)
and mended here before it is saved:

* a step that stays in its cell is dropped;
* a stretch that goes out and comes back the same way is folded away, so a
  doubled-back trail is the way out once;
* a route that ends where it began is opened, its last step left off;
* two cells in a row that do not touch (never from the walk itself, kept
  for lines that reach here another way) are joined by the shortest way over
  the route's own ground nearby, else by a straight run of cells;
* what is left with fewer than two cells is not a route, and is reported as
  left out rather than failing the build.

Adjacency is the contract's own: east-west wraps on a globe and on a wrapping
sheet, north-south only on a sheet that wraps that way too.
"""

from __future__ import annotations

from collections import deque
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

Cell = Tuple[int, int]

#: How far past a gap's own span the search for a way round may look, in cells.
BRIDGE_MARGIN = 6
#: The most cells one bridge search visits before it takes the straight run.
BRIDGE_BUDGET = 20000
#: What a mend counts, in the order the report lists them.
MENDS = ("repeats", "backtracks", "loops", "gaps")


def wraps(grid) -> Tuple[bool, bool]:
    """``(east-west, north-south)``: the edges a route may step across.

    The saved contract's rule (transport_facts.write_transport_source,
    transport_integrity.native_route_issues): a globe wraps east-west only;
    a flat sheet wraps where its edges join.
    """
    if not getattr(grid, "plane", False):
        return True, False
    east_west = bool(getattr(grid, "wraps", False))
    return east_west, east_west and bool(getattr(grid, "wraps_y", True))


def _step(a: Cell, b: Cell, width: int, height: int, wrap_x: bool, wrap_y: bool) -> Tuple[int, int]:
    dr, dc = abs(a[0] - b[0]), abs(a[1] - b[1])
    if wrap_x:
        dc = min(dc, width - dc)
    if wrap_y:
        dr = min(dr, height - dr)
    return dr, dc


def touching(a: Cell, b: Cell, width: int, height: int, wrap_x: bool, wrap_y: bool) -> bool:
    """One step apart: a different cell sharing an edge or a corner."""
    dr, dc = _step(a, b, width, height, wrap_x, wrap_y)
    return max(dr, dc) == 1


def is_path(cells: Sequence[Sequence[int]], width: int, height: int,
            wrap_x: bool, wrap_y: bool) -> bool:
    """At least two cells, inside the grid, each step to a touching cell."""
    if len(cells) < 2:
        return False
    for row, col in cells:
        if not (0 <= row < height and 0 <= col < width):
            return False
    return all(touching(tuple(a), tuple(b), width, height, wrap_x, wrap_y)
               for a, b in zip(cells, cells[1:]))


def _straight(a: Cell, b: Cell, width: int, height: int, wrap_x: bool, wrap_y: bool) -> List[Cell]:
    """The cells a straight run from ``a`` to ``b`` crosses, both ends included."""
    ar, ac = a
    br, bc = b
    if wrap_x and abs(bc - ac) > width / 2:
        bc += width if bc < ac else -width
    if wrap_y and abs(br - ar) > height / 2:
        br += height if br < ar else -height
    steps = max(abs(br - ar), abs(bc - ac))
    out: List[Cell] = []
    for index in range(steps + 1):
        t = index / steps if steps else 0.0
        row = int(round(ar + (br - ar) * t))
        col = int(round(ac + (bc - ac) * t))
        row = row % height if wrap_y else min(max(row, 0), height - 1)
        col = col % width if wrap_x else min(max(col, 0), width - 1)
        cell = (row, col)
        if not out or out[-1] != cell:
            out.append(cell)
    return out


def _bridge(a: Cell, b: Cell, width: int, height: int, wrap_x: bool, wrap_y: bool,
            passable: Optional[np.ndarray]) -> List[Cell]:
    """The cells from ``a`` to ``b``, both included, each step touching.

    The shortest way over ``passable`` ground within a few cells of the gap
    when there is one (a road's gap is bridged along the land, not across a
    bay), else the straight run between them.
    """
    if passable is not None and passable[a] and passable[b]:
        dr, dc = _step(a, b, width, height, wrap_x, wrap_y)
        reach = max(dr, dc) + BRIDGE_MARGIN
        came: Dict[Cell, Optional[Cell]] = {a: None}
        queue = deque([a])
        while queue and len(came) < BRIDGE_BUDGET:
            here = queue.popleft()
            if here == b:
                path = [b]
                while came[path[-1]] is not None:
                    path.append(came[path[-1]])
                return path[::-1]
            for drow in (-1, 0, 1):
                for dcol in (-1, 0, 1):
                    if not drow and not dcol:
                        continue
                    row, col = here[0] + drow, here[1] + dcol
                    if wrap_y:
                        row %= height
                    elif not 0 <= row < height:
                        continue
                    if wrap_x:
                        col %= width
                    elif not 0 <= col < width:
                        continue
                    nxt = (row, col)
                    if nxt in came or not passable[nxt]:
                        continue
                    if max(*_step(a, nxt, width, height, wrap_x, wrap_y),
                           *_step(b, nxt, width, height, wrap_x, wrap_y)) > reach:
                        continue
                    came[nxt] = here
                    queue.append(nxt)
    return _straight(a, b, width, height, wrap_x, wrap_y)


def mend(cells: Sequence[Sequence[int]], width: int, height: int, *,
         wrap_x: bool = True, wrap_y: bool = False,
         passable: Optional[np.ndarray] = None) -> Tuple[Optional[List[Cell]], Dict[str, int]]:
    """``(path, mends)``: the walked cells as a route, and what it took.

    ``path`` is None when nothing of a route is left (fewer than two cells
    once its doubled-back stretches are folded away). ``mends`` counts each
    kind of change (:data:`MENDS`); all zero for a line that was already a
    path. The first cell is always kept; the last is kept unless the route
    closed on itself.
    """
    counts = {key: 0 for key in MENDS}
    stack: List[Cell] = []

    def push(cell: Cell) -> None:
        if stack and cell == stack[-1]:
            counts["repeats"] += 1
        elif len(stack) >= 2 and cell == stack[-2]:
            # Back where it was a step ago: the step out is folded away.
            stack.pop()
            counts["backtracks"] += 1
        else:
            stack.append(cell)

    for value in cells:
        cell = (int(value[0]), int(value[1]))
        if stack and cell != stack[-1] and not touching(stack[-1], cell, width, height,
                                                       wrap_x, wrap_y):
            counts["gaps"] += 1
            for between in _bridge(stack[-1], cell, width, height, wrap_x, wrap_y,
                                   passable)[1:-1]:
                push(between)
        push(cell)
    if len(stack) >= 3 and stack[0] == stack[-1]:
        # A route that ends where it began: opened, its last step left off.
        stack.pop()
        counts["loops"] += 1
    if not is_path(stack, width, height, wrap_x, wrap_y):
        return None, counts
    return stack, counts


#: How the report speaks of each mend.
MEND_WORDS = {"repeats": ("step that stayed in its cell", "steps that stayed in their cell"),
              "backtracks": ("doubled-back step folded away", "doubled-back steps folded away"),
              "loops": ("closed loop opened", "closed loops opened"),
              "gaps": ("gap bridged", "gaps bridged")}
NOUNS = {"road": ("road", "roads"), "sea_lane": ("sea lane", "sea lanes"),
         "railway": ("railway", "railways"),
         "river_service": ("river service", "river services")}
#: The section this adds to an imported world's import_report.md.
REPORT_HEADING = "## Routes laid on the world's grid"


def _counted(count: int, words: Tuple[str, str]) -> str:
    return f"{count} {words[0] if count == 1 else words[1]}"


def outcome(rows: Sequence[dict], *, imported_only: bool = False) -> Dict[str, List[dict]]:
    """The author's routes a build mended onto the grid, and those it left out,
    from its settlement edit report (feature_edits.report_author_roads)."""
    from .recipe_roads import IMPORTED, origin_of_edit
    mended, dropped = [], []
    for row in rows or []:
        if not isinstance(row, dict) or row.get("action") != "draw":
            continue
        if imported_only and origin_of_edit(row) not in IMPORTED:
            continue
        if row.get("reason") == "no_path":
            dropped.append(row)
        elif row.get("status") == "applied" and row.get("mended"):
            mended.append(row)
    return {"mended": mended, "dropped": dropped}


def _what(rows: Sequence[dict]) -> str:
    totals = {key: sum(int((row.get("mended") or {}).get(key, 0)) for row in rows) for key in MENDS}
    return ", ".join(_counted(totals[key], MEND_WORDS[key]) for key in MENDS if totals[key])


def _kinds(rows: Sequence[dict]) -> str:
    parts = []
    for kind, words in NOUNS.items():
        count = sum(1 for row in rows if (row.get("feature_type") or "road") == kind)
        if count:
            parts.append(_counted(count, words))
    return " and ".join(parts)


def _names(rows: Sequence[dict], most: int = 8) -> str:
    names = [str(row.get("feature_name") or row.get("id")) for row in rows]
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def log_lines(rows: Sequence[dict]) -> List[str]:
    """The build log's lines for routes mended or left out; none when every
    route was already a path."""
    found = outcome(rows)
    lines = []
    if found["mended"]:
        lines.append(f"  {_kinds(found['mended'])} of yours mended to run cell to cell "
                     f"({_what(found['mended'])})")
    if found["dropped"]:
        lines.append(f"  {_kinds(found['dropped'])} of yours left out: nothing of "
                     f"{'it' if len(found['dropped']) == 1 else 'them'} is left to lay once "
                     f"{'its' if len(found['dropped']) == 1 else 'their'} doubled-back steps "
                     f"are folded away ({_names(found['dropped'])})")
    return lines


def report_section(rows: Sequence[dict]) -> str:
    """The import report's section on the imported routes this build mended
    or left out ('' when it laid every one as it came)."""
    found = outcome(rows, imported_only=True)
    if not found["mended"] and not found["dropped"]:
        return ""
    lines = [REPORT_HEADING, "",
             "Each route from the file is laid on the world's grid cell by cell, every "
             "step to a touching cell. Some needed mending to be laid that way; none "
             "stopped the build.", ""]
    if found["mended"]:
        lines.append(f"- **Mended.** {_kinds(found['mended'])}: {_what(found['mended'])} "
                     f"({_names(found['mended'])}).")
    if found["dropped"]:
        lines.append(f"- **Left out.** {_kinds(found['dropped'])}: nothing is left to lay "
                     f"once the doubled-back steps are folded away "
                     f"({_names(found['dropped'], most=40)}).")
    lines.append("")
    return "\n".join(lines)


def write_import_report(world_dir: str, rows: Sequence[dict]) -> Optional[str]:
    """Rewrite an imported world's import_report.md: the workshop's report as
    it was written at import, with this build's account of the author's
    rivers and lakes and of their routes after it.

    Rebuilt from the recipe every time, so a rebuild that mends nothing takes
    an old section away. Returns the path, or None for a world without one.
    """
    import os
    from .import_workshop import IMPORT_REPORT_FILE
    from .manifest import read_json
    from .recipe_roads import RECIPE
    from .windows_safe import atomic_write_text
    recipe = read_json(os.path.join(world_dir, RECIPE), None)
    page = ((recipe or {}).get("import_report") or {}).get("markdown") if isinstance(recipe, dict) else None
    path = os.path.join(world_dir, IMPORT_REPORT_FILE)
    if not page or not os.path.exists(path):
        return None
    from .river_guide import ground_section
    section = "\n".join(part for part in (ground_section(world_dir), report_section(rows)) if part)
    atomic_write_text(path, page.rstrip("\n") + "\n\n" + section if section else page)
    return path

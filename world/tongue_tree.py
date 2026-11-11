"""The family tree of a world's tongues: who descends from whom, and who
borrows from whom.

Two kinds of kinship make a world's languages a family rather than a list.
A daughter tongue descends from its parent by sound changes
(world/sound_changes.py): the author's line, drawn as a tree. And a people
borrows words from the neighbours it lives beside (the loanwords of
world/names.py Language): contact, drawn as a dashed line between
branches. A parent no hearth speaks any more still stands in the tree, as
the old tongue its daughters came from.

The diagram is an SVG with its own words in the reader's language.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence
from xml.sax.saxutils import escape

from .ui_text import Text, say

_INK = "#2b2118"
_FADED = "#7a6a55"
_PAPER = "#f6efdf"
_FOCUS = "#8a3b1f"
_NODE_W = 150.0
_NODE_H = 40.0
_GAP_X = 26.0
_GAP_Y = 54.0
_MARGIN = 28.0
#: How far back a line is followed, at most.
MAX_DEPTH = 8


def tree(names: Mapping[str, Any], specs: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """The tongues of a world as ``{"nodes", "edges"}``.

    A node is ``{"id", "label", "spoken", "depth"}``; an edge is
    ``{"from", "to", "kind"}`` with kind ``descent`` (parent to daughter)
    or ``contact`` (lender to borrower). ``names`` is the saved names
    record, whose ``tongues`` are the tongues spoken; ``specs`` every
    family as the generator spells it, for each tongue's parent."""
    spoken = names.get("tongues") or {}
    spoken = spoken if isinstance(spoken, Mapping) else {}
    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Dict[str, str]] = []

    def label(key: str) -> str:
        meta = spoken.get(key)
        if isinstance(meta, Mapping) and meta.get("label"):
            return str(meta["label"])
        spec = specs.get(key) or {}
        return str(spec.get("label") or key.split(":")[-1].replace("-", " ").title())

    def add(key: str) -> None:
        if key not in nodes:
            nodes[key] = {"id": key, "label": label(key), "spoken": key in spoken}

    for key in spoken:
        add(key)
        child, seen = key, {key}
        for _step in range(MAX_DEPTH):
            parent = (specs.get(child) or {}).get("parent")
            if not parent or parent in seen:
                break
            seen.add(parent)
            add(parent)
            if not any(row["kind"] == "descent" and row["to"] == child for row in edges):
                edges.append({"from": parent, "to": child, "kind": "descent"})
            child = parent
    for key, meta in spoken.items():
        for lender in (meta or {}).get("loans") or [] if isinstance(meta, Mapping) else []:
            lender = str(lender)
            if lender in nodes and lender != key:
                edges.append({"from": lender, "to": key, "kind": "contact"})
    parents = {row["to"]: row["from"] for row in edges if row["kind"] == "descent"}
    for key, node in nodes.items():
        depth, step = 0, key
        while step in parents and depth < MAX_DEPTH:
            step = parents[step]
            depth += 1
        node["depth"] = depth
        node["root"] = step
    return {"nodes": list(nodes.values()), "edges": edges}


def _layout(rows: Sequence[Mapping[str, Any]], edges: Sequence[Mapping[str, Any]]) -> Dict[str, tuple]:
    """Each node's top-left corner: generations top to bottom, a daughter
    under its parent's branch, branches in the order the world lists them."""
    order = {row["id"]: index for index, row in enumerate(rows)}
    children: Dict[str, List[str]] = {}
    for edge in edges:
        if edge["kind"] == "descent":
            children.setdefault(edge["from"], []).append(edge["to"])
    placed: Dict[str, tuple] = {}
    column = [0.0]

    def place(key: str, depth: int) -> float:
        kids = sorted(children.get(key, []), key=lambda k: order.get(k, 0))
        if not kids:
            x = column[0]
            column[0] += _NODE_W + _GAP_X
        else:
            xs = [place(kid, depth + 1) for kid in kids]
            x = (xs[0] + xs[-1]) / 2
        placed[key] = (x, depth * (_NODE_H + _GAP_Y))
        return x

    for row in rows:
        if row["depth"] == 0 and row["id"] not in placed:
            place(row["id"], 0)
    return placed


def tree_svg(data: Mapping[str, Any], focus: Optional[str] = None, code: str = "en") -> str:
    """The tree as an SVG: each tongue a box, a solid line from parent to
    daughter, a dashed arrow from a lender to the tongue that borrows."""
    rows = list(data.get("nodes") or [])
    edges = list(data.get("edges") or [])
    spots = _layout(rows, edges)
    by_id = {row["id"]: row for row in rows}
    title = escape(say(Text("The family of tongues"), code))
    width = max((x for x, _y in spots.values()), default=0.0) + _NODE_W + _MARGIN * 2
    depth = max((row["depth"] for row in rows), default=0)
    top = 92.0
    legend_y = top + (depth + 1) * (_NODE_H + _GAP_Y)
    height = legend_y + 40
    width = max(width, 420.0)
    body: List[str] = [f'<text x="{_MARGIN:g}" y="38" font-size="20" fill="{_INK}">{title}</text>']

    def box(key: str) -> tuple:
        x, y = spots[key]
        return _MARGIN + x, top + y

    drawn = [edge for edge in edges if edge["from"] in spots and edge["to"] in spots]
    for edge in drawn:
        if edge["kind"] != "descent":
            continue
        (x1, y1), (x2, y2) = box(edge["from"]), box(edge["to"])
        sx, sy, ex, ey = x1 + _NODE_W / 2, y1 + _NODE_H, x2 + _NODE_W / 2, y2
        mid = (sy + ey) / 2
        body.append(f'<path d="M{sx:g} {sy:g}C{sx:g} {mid:g} {ex:g} {mid:g} {ex:g} {ey:g}" '
                    f'fill="none" stroke="{_INK}" stroke-width="1.6"/>')
    contact: List[str] = []
    for edge in drawn:
        if edge["kind"] != "contact":
            continue
        (x1, y1), (x2, y2) = box(edge["from"]), box(edge["to"])
        sx, sy = x1 + _NODE_W / 2, y1
        ex, ey = x2 + _NODE_W / 2, y2
        # A bow above the higher box; drawn over the boxes on a paper
        # halo, so a line that crosses a tongue on its way reads as crossing.
        bend = min(60.0, 18.0 + abs(ex - sx) / 6)
        cy = min(sy, ey) - bend
        path = f'M{sx:g} {sy:g}Q{(sx + ex) / 2:g} {cy:g} {ex:g} {ey:g}'
        contact.append(f'<path d="{path}" fill="none" stroke="{_PAPER}" stroke-width="4"/>'
                       f'<path d="{path}" fill="none" stroke="{_FADED}" stroke-width="1.3" '
                       f'stroke-dasharray="5 4" marker-end="url(#borrow)"/>')
    unspoken = escape(say(Text("not spoken here"), code))
    for key in spots:
        row = by_id.get(key)
        if not row:
            continue
        x, y = box(key)
        chosen = key == focus
        stroke = _FOCUS if chosen else _INK
        dash = "" if row["spoken"] else ' stroke-dasharray="3 3"'
        body.append(f'<rect x="{x:g}" y="{y:g}" width="{_NODE_W:g}" height="{_NODE_H:g}" rx="5" '
                    f'fill="{_PAPER}" stroke="{stroke}" stroke-width="{2.4 if chosen else 1.4:g}"{dash}/>')
        text_y = y + (_NODE_H / 2 + 5 if row["spoken"] else _NODE_H / 2)
        weight = ' font-weight="bold"' if chosen else ""
        body.append(f'<text x="{x + _NODE_W / 2:g}" y="{text_y:g}" font-size="14" text-anchor="middle" '
                    f'fill="{stroke}"{weight}>{escape(row["label"])}</text>')
        if not row["spoken"]:
            body.append(f'<text x="{x + _NODE_W / 2:g}" y="{y + _NODE_H - 6:g}" font-size="10" '
                        f'text-anchor="middle" fill="{_FADED}">{unspoken}</text>')
    body.extend(contact)
    descent = escape(say(Text("descends from"), code))
    borrows = escape(say(Text("borrows words from"), code))
    ly = legend_y + 10
    body.append(f'<path d="M{_MARGIN:g} {ly:g}L{_MARGIN + 30:g} {ly:g}" stroke="{_INK}" stroke-width="1.6"/>'
                f'<text x="{_MARGIN + 38:g}" y="{ly + 4:g}" font-size="12" fill="{_FADED}">{descent}</text>'
                f'<path d="M{_MARGIN + 190:g} {ly:g}L{_MARGIN + 220:g} {ly:g}" stroke="{_FADED}" '
                f'stroke-width="1.3" stroke-dasharray="5 4" marker-end="url(#borrow)"/>'
                f'<text x="{_MARGIN + 230:g}" y="{ly + 4:g}" font-size="12" fill="{_FADED}">{borrows}</text>')
    marker = (f'<defs><marker id="borrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" '
              f'orient="auto-start-reverse"><path d="M0 0L8 4L0 8z" fill="{_FADED}"/></marker></defs>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}" height="{height:g}" '
            f'viewBox="0 0 {width:g} {height:g}" font-family="Georgia, \'Times New Roman\', serif" '
            f'role="img" aria-label="{title}">{marker}'
            f'<rect width="100%" height="100%" fill="{_PAPER}"/>{"".join(body)}</svg>')

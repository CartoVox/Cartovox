"""Relations the author draws in the web of relations.

A tie between any two names of the web (realms, peoples, characters,
languages, imported records) that no other part of the world records:
"rival of", "sworn to", "owes a debt to". Drawn by dragging from one name to
another in the Compendium's Web of relations (web/relations-graph.js), retyped
or removed by choosing the tie. They live in ``relations.json`` beside the
world, author data like the roll tables, and every save names the revision it
was made from: a stale one is refused (409) rather than taking back what
another window drew.

The suggestions fit the two names joined: realms get alliances, rivalry,
tribute and war; people get family, teachers and rivals; cultures and
languages get their own kinship words, and a mixed pair gets what a realm can
be to a people or a person to a tongue. They are words offered in a datalist,
never a closed set: a saved tie keeps exactly the label the author gave it.

The author can also arrange the web by dragging its points. Those places live
in the same file, under ``layout``, as fractions of the drawing (x, y in
0..1), and are written only when the author drags a point -- opening a world
writes nothing.
"""
from __future__ import annotations

import math
import os
import secrets
import threading
from typing import Any, Dict, List, Mapping

from .manifest import atomic_write_json, read_json

FILE = "relations.json"
MAX_RELATIONS = 2000
MAX_LAYOUT = 2000
MAX_NODE = 200
MAX_LABEL = 80
LOCK = threading.RLock()
#: Kinds offered when a tie is drawn between two imported records, or when
#: one of the two has no fitting set; any other label the author types is
#: kept as written.
SUGGESTED = ("ally of", "rival of", "enemy of", "sworn to", "trades with",
             "owes a debt to", "loves", "mentor of", "serves", "related to")
#: The suggestions for a pair, keyed by the two groups in alphabetical order
#: (``"culture|realm"``). The groups are the web's own: realm, culture,
#: character and language.
PAIR_KINDS: Dict[str, tuple] = {
    "realm|realm": ("allied with", "rival of", "at war with", "trades with",
                    "vassal of", "overlord of", "pays tribute to",
                    "border dispute with", "peace treaty with"),
    "character|character": ("parent of", "child of", "sibling of", "married to",
                            "mentor of", "student of", "rival of", "friend of",
                            "enemy of", "loves", "serves", "owes a debt to"),
    "culture|culture": ("parent culture of", "descended from", "kin culture of",
                        "rival tradition of", "shares customs with", "absorbed into"),
    "language|language": ("parent tongue of", "daughter tongue of", "kin tongue of",
                          "loanwords from", "mutually intelligible with", "creole of"),
    "culture|realm": ("home of", "people of", "patron of", "conquered by"),
    "character|culture": ("member of", "raised in", "leader of", "outcast from"),
    "character|language": ("speaks", "native speaker of", "learned", "swore in"),
    "culture|language": ("speaks", "writes in", "sacred tongue of", "borrowed words from"),
    "character|realm": ("ruler of", "serves", "subject of", "born in",
                        "exiled from", "commands"),
    "language|realm": ("speaks", "official tongue of", "borrowed from"),
}


class Conflict(ValueError):
    """A save made from relations another window has changed since."""


def _label(value: Any) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise ValueError("A relation needs a name, such as “rival of”")
    if len(text) > MAX_LABEL:
        raise ValueError(f"A relation's name is at most {MAX_LABEL} characters")
    return text


def _node(value: Any) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 200:
        raise ValueError("A relation joins two names of the web")
    return text


def _positions(values: Any) -> Dict[str, List[float]]:
    """Checked places for the web's points: each a pair of fractions of the
    drawing, so an arrangement keeps its shape at any window size."""
    if not isinstance(values, Mapping):
        raise ValueError("An arrangement is a place for each name")
    out: Dict[str, List[float]] = {}
    for key, point in values.items():
        if len(out) >= MAX_LAYOUT:
            raise ValueError(f"A world arranges up to {MAX_LAYOUT} names")
        if not isinstance(key, str) or not key.strip() or len(key) > MAX_NODE:
            continue
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            continue
        try:
            x, y = (float(point[0]), float(point[1]))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        out[key.strip()] = [round(min(1.0, max(0.0, x)), 4), round(min(1.0, max(0.0, y)), 4)]
    if not out:
        raise ValueError("An arrangement is a place for each name")
    return out


def read(world_dir: str) -> Dict[str, Any]:
    value = read_json(os.path.join(world_dir, FILE), None)
    if not isinstance(value, Mapping):
        return {"schema": 1, "revision": 0, "relations": [], "layout": {}}
    rows: List[Dict[str, Any]] = []
    for row in value.get("relations") or []:
        if not isinstance(row, Mapping):
            continue
        try:
            rows.append({"id": str(row.get("id") or ""), "from": _node(row.get("from")),
                         "to": _node(row.get("to")), "label": _label(row.get("label"))})
        except ValueError:
            continue
    layout: Dict[str, List[float]] = {}
    saved = value.get("layout")
    if isinstance(saved, Mapping):
        for key, point in list(saved.items())[:MAX_LAYOUT]:
            try:
                one = _positions({key: point})
            except ValueError:
                continue
            layout.update(one)
    revision = value.get("revision")
    return {"schema": 1, "revision": revision if isinstance(revision, int) and revision >= 0 else 0,
            "relations": [row for row in rows if row["id"]][:MAX_RELATIONS], "layout": layout}


def update(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    """``add`` (from, to, label), ``retype`` (id, label), ``remove`` (id) or
    ``arrange`` (positions), made from ``revision``; the relations as they now
    stand. Arranging merges the named points into the saved layout, so
    arranging one section never loses another section's places."""
    with LOCK:
        value = read(world_dir)
        if command.get("revision") != value["revision"]:
            raise Conflict("The web of relations changed in another window; it has been read again.")
        action = command.get("action")
        rows = value["relations"]
        if action == "add":
            start, end = _node(command.get("from")), _node(command.get("to"))
            if start == end:
                raise ValueError("A relation joins two different names")
            if len(rows) >= MAX_RELATIONS:
                raise ValueError(f"A world keeps up to {MAX_RELATIONS} drawn relations")
            rows.append({"id": secrets.token_hex(6), "from": start, "to": end,
                         "label": _label(command.get("label"))})
        elif action in ("retype", "remove"):
            row = next((item for item in rows if item["id"] == str(command.get("id") or "")), None)
            if row is None:
                raise KeyError("That relation is no longer in this world")
            if action == "remove":
                rows.remove(row)
            else:
                row["label"] = _label(command.get("label"))
        elif action == "arrange":
            layout = dict(value["layout"])
            layout.update(_positions(command.get("positions")))
            if len(layout) > MAX_LAYOUT:
                raise ValueError(f"A world arranges up to {MAX_LAYOUT} names")
            value["layout"] = layout
        else:
            raise ValueError("Choose add, retype, remove or arrange")
        value["revision"] += 1
        if not value.get("layout"):
            value.pop("layout", None)
        atomic_write_json(os.path.join(world_dir, FILE), value)
        return value

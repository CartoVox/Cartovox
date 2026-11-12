"""Relations the author draws in the web of relations.

A tie between any two names of the web (realms, peoples, characters,
imported records) that no other part of the world records: "rival of",
"sworn to", "owes a debt to". Drawn by dragging from one name to another
in the Compendium's Web of relations (web/relations-graph.js), retyped or
removed by choosing the tie. They live in ``relations.json`` beside the
world, author data like the roll tables, and every save names the
revision it was made from: a stale one is refused (409) rather than
taking back what another window drew.
"""
from __future__ import annotations

import os
import secrets
import threading
from typing import Any, Dict, List, Mapping

from .manifest import atomic_write_json, read_json

FILE = "relations.json"
MAX_RELATIONS = 2000
MAX_LABEL = 80
LOCK = threading.RLock()
#: Kinds offered when a tie is drawn; any other label the author types is kept as written.
SUGGESTED = ("ally of", "rival of", "enemy of", "sworn to", "trades with",
             "owes a debt to", "loves", "mentor of", "serves", "related to")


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


def read(world_dir: str) -> Dict[str, Any]:
    value = read_json(os.path.join(world_dir, FILE), None)
    if not isinstance(value, Mapping):
        return {"schema": 1, "revision": 0, "relations": []}
    rows: List[Dict[str, Any]] = []
    for row in value.get("relations") or []:
        if not isinstance(row, Mapping):
            continue
        try:
            rows.append({"id": str(row.get("id") or ""), "from": _node(row.get("from")),
                         "to": _node(row.get("to")), "label": _label(row.get("label"))})
        except ValueError:
            continue
    revision = value.get("revision")
    return {"schema": 1, "revision": revision if isinstance(revision, int) and revision >= 0 else 0,
            "relations": [row for row in rows if row["id"]][:MAX_RELATIONS]}


def update(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    """``add`` (from, to, label), ``retype`` (id, label) or ``remove`` (id),
    made from ``revision``; the relations as they now stand."""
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
        else:
            raise ValueError("Choose add, retype or remove")
        value["revision"] += 1
        atomic_write_json(os.path.join(world_dir, FILE), value)
        return value

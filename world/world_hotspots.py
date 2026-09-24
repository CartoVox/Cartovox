"""Places on the World map that open something the author made.

A scene can link to another scene and back out to the world; the World map
could not link anywhere. A hotspot is a labelled point on the World map that
opens a scene, a Codex article or a manuscript chapter. It is author data,
kept beside the world in ``world_hotspots.json`` with a revision so two
windows cannot overwrite each other, and it names its destination durably:
a scene by id and creation time (a scene deleted and recreated under the
same name is not the one linked), a chapter by book and chapter file, an
article by its title. A destination that has gone is shown as unavailable,
never silently retargeted.
"""

from __future__ import annotations

import json
import math
import os
import re
from typing import Any, Dict, List, Mapping

from .manifest import atomic_write_json

FILE = "world_hotspots.json"
MAX_PINS = 100
MAX_BYTES = 128 * 1024
TARGET_KINDS = ("scene", "article", "chapter")
_ID = re.compile(r"[a-zA-Z0-9_-]{1,80}")


class HotspotConflict(ValueError):
    """The hotspots changed in another window since they were read."""


def _text(value: Any, limit: int, what: str, *, required: bool = True) -> str:
    if not isinstance(value, str) or any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise ValueError(f"{what} must be printable text")
    value = value.strip()
    if (required and not value) or len(value) > limit:
        raise ValueError(f"{what} needs 1 to {limit} characters" if required
                         else f"{what} is at most {limit} characters")
    return value


def clean_target(target: Any) -> Dict[str, Any]:
    if not isinstance(target, dict) or target.get("kind") not in TARGET_KINDS:
        raise ValueError("A hotspot opens a scene, an article or a chapter")
    kind = target["kind"]
    if kind == "scene":
        from .scene_hierarchy import clean
        if set(target) != {"kind", "id", "name", "created_at"}:
            raise ValueError("A scene destination needs its id, name and creation time")
        return {"kind": "scene", **clean({key: target[key] for key in ("id", "name", "created_at")})}
    if kind == "article":
        if set(target) != {"kind", "title", "path"}:
            raise ValueError("An article destination needs its title and page")
        path = target["path"]
        if (not isinstance(path, str) or not path.startswith("codex/") or not path.endswith(".md")
                or ".." in path.split("/") or len(path) > 400 or any(ord(c) < 32 for c in path)):
            raise ValueError("An article destination is a page in the Codex")
        return {"kind": "article", "title": _text(target["title"], 200, "An article title"), "path": path}
    if set(target) != {"kind", "book", "chapter", "name"}:
        raise ValueError("A chapter destination needs its book, chapter and name")
    # Book and chapter ids are file names made from their titles, checked the
    # way the manuscript checks them.
    from .manuscript.storage import clean_title
    for key, what in (("book", "Book"), ("chapter", "Chapter")):
        if not isinstance(target[key], str) or clean_title(target[key], what=what) != target[key]:
            raise ValueError("Invalid book or chapter")
    return {"kind": "chapter", "book": target["book"], "chapter": target["chapter"],
            "name": _text(target["name"], 200, "A chapter name")}


def clean(value: Any) -> Dict[str, Any]:
    if (not isinstance(value, dict) or set(value) != {"version", "revision", "pins"}
            or value["version"] != 1 or type(value["revision"]) is not int or value["revision"] < 0
            or not isinstance(value["pins"], list) or len(value["pins"]) > MAX_PINS):
        raise ValueError(f"Invalid hotspots; up to {MAX_PINS} are supported")
    pins, seen = [], set()
    for pin in value["pins"]:
        if not isinstance(pin, dict) or not {"id", "label", "lat", "lon", "target"} <= set(pin) \
                or set(pin) - {"id", "label", "lat", "lon", "target", "note"}:
            raise ValueError("A hotspot has an id, label, position, destination and optional note")
        if not isinstance(pin["id"], str) or not _ID.fullmatch(pin["id"]) or pin["id"] in seen:
            raise ValueError("Invalid or repeated hotspot id")
        seen.add(pin["id"])
        for key, limit in (("lat", 90.0), ("lon", 180.0)):
            number = pin[key]
            if type(number) not in (int, float) or not math.isfinite(number) or abs(number) > limit:
                raise ValueError("Hotspot latitude must be -90 to 90 and longitude -180 to 180")
        row = {"id": pin["id"], "label": _text(pin["label"], 80, "A hotspot label"),
               "lat": round(float(pin["lat"]), 6), "lon": round(float(pin["lon"]), 6),
               "target": clean_target(pin["target"])}
        note = _text(pin.get("note", ""), 500, "A hotspot note", required=False)
        if note:
            row["note"] = note
        pins.append(row)
    return {"version": 1, "revision": value["revision"], "pins": pins}


def read_file(world_dir: str) -> Dict[str, Any]:
    path = os.path.join(world_dir, FILE)
    if os.path.islink(path):
        raise ValueError("Hotspots must not be a symbolic link")
    if not os.path.exists(path):
        return {"version": 1, "revision": 0, "pins": []}
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError("Hotspots exceed 128 KiB")
    with open(path, encoding="utf-8") as handle:
        return clean(json.load(handle))


def _scenes() -> Dict[str, Mapping[str, Any]]:
    try:
        from .scene_hierarchy import active_rows
        return active_rows()
    except (OSError, ValueError, KeyError):
        return {}


def _articles(world_dir: str) -> List[Dict[str, str]]:
    """Codex pages by title and path; chapters are offered as chapters."""
    try:
        from .manuscript import list_link_targets
        rows = [row for row in list_link_targets(world_dir)["targets"] if row.get("kind") != "novels"]
    except (OSError, ValueError, KeyError):
        return []
    return sorted(({"kind": "article", "title": row["title"], "path": row["path"]} for row in rows),
                  key=lambda row: (row["title"].casefold(), row["path"]))


def _chapters(world_dir: str) -> List[Dict[str, str]]:
    try:
        from .manuscript import list_manuscript
        books = list_manuscript(world_dir)["books"]
    except (OSError, ValueError, KeyError):
        return []
    return [{"kind": "chapter", "book": book["id"], "chapter": chapter["file"],
             "name": f"{book['title']} — {chapter['title']}"}
            for book in books for chapter in book.get("chapters") or []
            if chapter.get("file")]


def available(target: Mapping[str, Any], scenes, articles, chapters) -> bool:
    if target["kind"] == "scene":
        live = scenes.get(target["id"])
        return bool(live and live.get("created_at") == target["created_at"])
    if target["kind"] == "article":
        return any(row["path"] == target["path"] for row in articles)
    return any(row["book"] == target["book"] and row["chapter"] == target["chapter"] for row in chapters)


def describe(world_dir: str, value: Mapping[str, Any], *, choices: bool = True) -> Dict[str, Any]:
    """The hotspots, each saying whether its destination is still there."""
    scenes, articles, chapters = _scenes(), _articles(world_dir), _chapters(world_dir)
    pins = [{**pin, "available": available(pin["target"], scenes, articles, chapters)}
            for pin in value["pins"]]
    out: Dict[str, Any] = {**value, "pins": pins}
    if choices:
        from .scene_hierarchy import reference
        world_id = os.path.basename(os.path.abspath(world_dir))
        rows = sorted(scenes.values(), key=lambda row: (
            (row.get("link") or {}).get("world_id") != world_id, str(row.get("name", "")).casefold()))
        out["choices"] = {
            "scene": [{"kind": "scene", **reference(row)} for row in rows],
            "article": articles,
            "chapter": chapters,
        }
    return out


def read(world_dir: str) -> Dict[str, Any]:
    return describe(world_dir, read_file(world_dir))


def save(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    before = read_file(world_dir)
    if type(command.get("revision")) is not int or command["revision"] != before["revision"]:
        raise HotspotConflict("Hotspots changed in another window. Reload them before editing.")
    value = clean({"version": 1, "revision": before["revision"] + 1, "pins": command.get("pins")})
    old = {pin["id"]: pin for pin in before["pins"]}
    scenes, articles, chapters = _scenes(), _articles(world_dir), _chapters(world_dir)
    for pin in value["pins"]:
        # A destination that has gone may stay where it was; a new one must exist.
        if old.get(pin["id"], {}).get("target") != pin["target"] \
                and not available(pin["target"], scenes, articles, chapters):
            raise ValueError("That destination is not available. Reload hotspots and choose again.")
    if len((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")) > MAX_BYTES:
        raise ValueError("Hotspots exceed 128 KiB")
    atomic_write_json(os.path.join(world_dir, FILE), value)
    return describe(world_dir, value)

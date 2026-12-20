"""Places on the World map that open something the author made.

A scene can link to another scene and back out to the world; the World map
could not link anywhere. A hotspot is a labelled point on the World map that
opens a scene, a Compendium article or a manuscript chapter. It is author data,
kept beside the world in ``world_hotspots.json`` with a revision so two
windows cannot overwrite each other, and it names its destination durably:
a scene by id and creation time (a scene deleted and recreated under the
same name is not the one linked), a chapter by book and chapter file, an
article by its title. A destination that has gone is shown as unavailable,
never silently retargeted.

Besides a scene, an article or a chapter, a hotspot can open a saved
viewpoint of a scene (``scene_views``: a map, a floor, the plan or the
isometric picture) or a file kept with the Compendium's imported notes.

A hotspot is a pin, or an area: ``area`` is a drawn outline of longitude,
latitude points and the pin's own position is where its label sits. It
belongs to the World map, or with ``map`` to one regional child map
(``regional_projects.json``), whose sheet shows it with the world's own.
"""

from __future__ import annotations

import json
import math
import os
import re
from typing import Any, Dict, List, Mapping

from .manifest import atomic_write_json

FILE = "world_hotspots.json"
#: An author can pin a whole gazetteer (the fork's 25k culled pins): the
#: World map draws only the pins in view (web/world-exploration.js) and a
#: continent map holds each pin's place on its frame (continent-maps.js).
MAX_PINS = 25000
MAX_BYTES = 32 * 1024 * 1024
#: An outline needs a triangle and is kept to what a hand draws.
MIN_AREA_POINTS = 3
MAX_AREA_POINTS = 120
TARGET_KINDS = ("scene", "article", "chapter", "attachment", "view")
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
        raise ValueError("A hotspot opens a scene, a viewpoint, an article, a file or a chapter")
    kind = target["kind"]
    if kind == "attachment":
        # A file kept with the Compendium: a PDF of old campaign notes, a letter.
        from .scene_hotspots import _ATTACHMENT
        if set(target) != {"kind", "name", "path"} or not isinstance(target["path"], str) \
                or not _ATTACHMENT.fullmatch(target["path"]):
            raise ValueError("A file destination is one kept with the Compendium")
        return {"kind": "attachment", "name": _text(target["name"], 200, "A file name"), "path": target["path"]}
    if kind == "view":
        # A saved viewpoint of a scene (world/scene_views.py).
        from .scene_hierarchy import clean
        if set(target) != {"kind", "scene", "view", "name"} or not isinstance(target["view"], str) \
                or not _ID.fullmatch(target["view"]):
            raise ValueError("A viewpoint destination needs its scene, viewpoint and name")
        return {"kind": "view", "scene": clean(target["scene"]), "view": target["view"],
                "name": _text(target["name"], 80, "A viewpoint name")}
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
            raise ValueError("An article destination is a page in the Compendium")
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


def clean_area(value: Any) -> List[List[float]]:
    """An outline as [lon, lat] points, or ValueError.

    An outline may not cross the date line: every edge, the closing one
    included, spans less than half the world in longitude, so the shape a map
    draws edge by edge is the shape the author drew.
    """
    if (not isinstance(value, list) or not MIN_AREA_POINTS <= len(value) <= MAX_AREA_POINTS):
        raise ValueError(f"An area has {MIN_AREA_POINTS} to {MAX_AREA_POINTS} points")
    points = []
    for point in value:
        if (not isinstance(point, list) or len(point) != 2
                or any(type(n) not in (int, float) or not math.isfinite(n) for n in point)
                or abs(point[0]) > 180 or abs(point[1]) > 90):
            raise ValueError("An area point is a longitude and a latitude")
        points.append([round(float(point[0]), 5), round(float(point[1]), 5)])
    for (lon_a, _), (lon_b, _) in zip(points, points[1:] + points[:1]):
        if abs(lon_b - lon_a) >= 180:
            raise ValueError("An area cannot cross the date line; draw it on one side of 180°")
    return points


def contains(area: List[List[float]], lon: float, lat: float) -> bool:
    """Whether a point is inside an outline (even-odd, in degrees)."""
    inside = False
    for (x1, y1), (x2, y2) in zip(area, area[1:] + area[:1]):
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def clean(value: Any) -> Dict[str, Any]:
    if (not isinstance(value, dict) or set(value) != {"version", "revision", "pins"}
            or value["version"] != 1 or type(value["revision"]) is not int or value["revision"] < 0
            or not isinstance(value["pins"], list) or len(value["pins"]) > MAX_PINS):
        raise ValueError(f"Invalid hotspots; up to {MAX_PINS} are supported")
    pins, seen = [], set()
    for pin in value["pins"]:
        if not isinstance(pin, dict) or not {"id", "label", "lat", "lon", "target"} <= set(pin) \
                or set(pin) - {"id", "label", "lat", "lon", "target", "note", "area", "map"}:
            raise ValueError("A hotspot has an id, label, position, destination "
                             "and optional note, area and map")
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
        if "area" in pin:
            row["area"] = clean_area(pin["area"])
        if "map" in pin:
            if not isinstance(pin["map"], str) or not _ID.fullmatch(pin["map"]):
                raise ValueError("A hotspot's map is a regional map id")
            row["map"] = pin["map"]
        pins.append(row)
    return {"version": 1, "revision": value["revision"], "pins": pins}


def read_file(world_dir: str) -> Dict[str, Any]:
    path = os.path.join(world_dir, FILE)
    if os.path.islink(path):
        raise ValueError("Hotspots must not be a symbolic link")
    if not os.path.exists(path):
        return {"version": 1, "revision": 0, "pins": []}
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError("Hotspots exceed 32 MiB")
    with open(path, encoding="utf-8") as handle:
        return clean(json.load(handle))


def _scenes() -> Dict[str, Mapping[str, Any]]:
    try:
        from .scene_hierarchy import active_rows
        return active_rows()
    except (OSError, ValueError, KeyError):
        return {}


def _articles(world_dir: str) -> List[Dict[str, str]]:
    """Compendium pages by title and path; chapters are offered as chapters."""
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


def regional_maps(world_dir: str) -> Dict[str, str]:
    """The world's regional child maps, id to title."""
    try:
        from .regional_projects import load_regional_projects
        data = load_regional_projects(world_dir, decorate=False)
    except (OSError, ValueError, KeyError):
        return {}
    return {row["id"]: row["title"] for row in data.get("projects") or []}


def drop_map(world_dir: str, map_id: str) -> int:
    """Remove a deleted regional map's hotspots; how many went with it."""
    try:
        before = read_file(world_dir)
    except (OSError, ValueError):
        # An unreadable hotspot file is reported where hotspots are edited;
        # it must not stop the map being deleted.
        return 0
    kept = [pin for pin in before["pins"] if pin.get("map") != map_id]
    if len(kept) == len(before["pins"]):
        return 0
    atomic_write_json(os.path.join(world_dir, FILE),
                      {"version": 1, "revision": before["revision"] + 1, "pins": kept})
    return len(before["pins"]) - len(kept)


def _files(world_dir: str) -> List[Dict[str, str]]:
    """Files kept with the Compendium's imported notes, by path."""
    from .scene_hotspots import _codex
    world_id = os.path.basename(os.path.abspath(world_dir))
    try:
        _, _, files = _codex(world_id, world_dir)
    except (OSError, ValueError, KeyError):
        return []
    return [{"kind": "attachment", "name": row["name"], "path": row["path"]} for row in files]


def _views(scenes) -> List[Dict[str, Any]]:
    """Every scene's saved viewpoints."""
    from .scene_hierarchy import reference
    from .scene_projects import resolve
    from .scene_views import read_folder
    rows = []
    for row in scenes.values():
        try:
            views = read_folder(resolve(row["id"]))["viewpoints"]
        except (OSError, ValueError, KeyError):
            continue
        rows += [{"kind": "view", "scene": reference(row), "view": view["id"],
                  "name": view["name"]} for view in views]
    return rows


def available(target: Mapping[str, Any], scenes, articles, chapters, files=(), views=()) -> bool:
    return _available(target, scenes, _keys(articles, chapters, files, views))


def _keys(articles, chapters, files=(), views=()) -> Dict[str, set]:
    """The destinations as sets: with thousands of pins, a scan of every
    article for every pin was quadratic."""
    return {"article": {row["path"] for row in articles},
            "attachment": {row["path"] for row in files},
            "chapter": {(row["book"], row["chapter"]) for row in chapters},
            "view": {(row["scene"]["id"], row["view"]) for row in views}}


def _available(target: Mapping[str, Any], scenes, keys: Mapping[str, set]) -> bool:
    if target["kind"] == "scene":
        live = scenes.get(target["id"])
        return bool(live and live.get("created_at") == target["created_at"])
    if target["kind"] in ("article", "attachment"):
        return target["path"] in keys[target["kind"]]
    if target["kind"] == "view":
        live = scenes.get(target["scene"]["id"])
        return bool(live and live.get("created_at") == target["scene"]["created_at"]
                    and (target["scene"]["id"], target["view"]) in keys["view"])
    return (target["book"], target["chapter"]) in keys["chapter"]


def _sources(world_dir: str, value: Mapping[str, Any], choices: bool):
    """What the destinations are checked against; files and viewpoints only
    when a pin opens one or the author is choosing."""
    scenes, articles, chapters = _scenes(), _articles(world_dir), _chapters(world_dir)
    kinds = {pin["target"]["kind"] for pin in value["pins"]}
    files = _files(world_dir) if choices or "attachment" in kinds else []
    views = _views(scenes) if choices or "view" in kinds else []
    return scenes, articles, chapters, files, views


def describe(world_dir: str, value: Mapping[str, Any], *, choices: bool = True) -> Dict[str, Any]:
    """The hotspots, each saying whether its destination is still there."""
    scenes, articles, chapters, files, views = _sources(world_dir, value, choices)
    keys = _keys(articles, chapters, files, views)
    pins = [{**pin, "available": _available(pin["target"], scenes, keys)}
            for pin in value["pins"]]
    out: Dict[str, Any] = {**value, "pins": pins}
    if choices:
        from .scene_hierarchy import reference
        world_id = os.path.basename(os.path.abspath(world_dir))
        first = lambda row: ((row.get("link") or {}).get("world_id") != world_id,  # noqa: E731
                             str(row.get("name", "")).casefold())
        rows = sorted(scenes.values(), key=first)
        order = {row["id"]: index for index, row in enumerate(rows)}
        out["choices"] = {
            "scene": [{"kind": "scene", **reference(row)} for row in rows],
            "view": sorted(views, key=lambda row: (order.get(row["scene"]["id"], 0), row["name"].casefold())),
            "article": articles,
            "attachment": files,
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
    scenes, articles, chapters, files, views = _sources(world_dir, value, False)
    maps = regional_maps(world_dir)
    keys = _keys(articles, chapters, files, views)
    for pin in value["pins"]:
        if pin.get("map") and old.get(pin["id"], {}).get("map") != pin["map"] and pin["map"] not in maps:
            raise ValueError("That regional map is not in this world. Reload hotspots and try again.")
        # A destination that has gone may stay where it was; a new one must exist.
        if old.get(pin["id"], {}).get("target") != pin["target"] \
                and not _available(pin["target"], scenes, keys):
            raise ValueError("That destination is not available. Reload hotspots and choose again.")
    if len((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")) > MAX_BYTES:
        raise ValueError("Hotspots exceed 32 MiB")
    atomic_write_json(os.path.join(world_dir, FILE), value)
    return describe(world_dir, value)

"""What the author wrote or drew beside the map follows its place through a rebuild.

world/name_continuity keeps each place's number and name through a
re-simulation and re-keys what the author filed under an id. Three kinds of
author work were still left where the place used to be:

* **Drawn marks.** A regional project's pins, routes and centre, a Chronicle
  event, a campaign's journeys and tokens, a hotspot on the World map are
  stored as longitude and latitude. An author puts a pin *on* a town; a sculpt moves most disturbed
  towns by a cell (111 km on a Sketch world), and the pin was left in the
  empty cell beside it. A mark within three quarters of a cell of where a
  settlement or place of power stood is that place's mark: it moves with the
  place (:func:`follow_marks`). A mark on a place the rebuild did not find
  stays where the place stood, and is said.
* **What changed under a regional project.** The project is a child map of
  a stretch of the world; a sculpt can raise its hills, drown its coast and
  move its towns without the project saying so. Each project whose ground
  or places changed gets a short note, ``rebuild_changes``, that its panel
  shows until the author dismisses it (:func:`regional_changes`).
* **Prose.** A ``[[wiki link]]`` in a chapter, an author page in the Compendium
  or a note resolves by the place's page title -- its name, and for a
  natural region its number. A place the rebuild renamed or renumbered has
  its links rewritten to the page it has now; a link to a place the rebuild
  did not find is left as written and listed in the naming studio's
  *Released in a rebuild*, except that a natural region's number is taken
  out of it, since the number now belongs to another region and the World
  panel resolves a region's link by its number (:func:`follow_links`).
* **Plain mentions.** A chapter that names a settlement or place of power
  in plain words, with no link to follow, cannot be rewritten: whether
  "the harbour of Saltmere" still holds once Saltmere stands 300 km inland,
  or is gone, is the author's to judge. Each chapter's mentions of a place
  the rebuild moved a long way or did not find are listed for the rebuild
  review, *Mentions to check* (:func:`plain_mentions`).

Each pass writes only what changed: a rebuild that moved nothing leaves
every file as it was.
"""

from __future__ import annotations

import copy
import math
import os
import re
import time
import zipfile
import zlib
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

from .manifest import atomic_write_json

#: How near a mark must lie to where a place stood to be that place's mark,
#: in grid cells: a click on the town's marker lands in its cell.
ANCHOR_CELLS = 0.75
#: Point places an author pins marks to: settlements and places of power.
ANCHOR_BUCKETS = ("cities", "powers")
#: Height changes smaller than this are not called a change of ground.
GROUND_CHANGE_M = 1.0
#: How many place names a regional note spells out before saying "and N more".
NOTE_NAMES = 4
#: A place moved further than this, in cells, has moved for the story too: a
#: sculpt moves most disturbed towns by a cell, which no sentence notices.
MOVED_MENTION_CELLS = 2.0
#: The rebuild review's list of plain mentions, one row per place and chapter.
MENTIONS_FILE = "rebuild_mentions.json"
MAX_MENTIONS = 200


def _read(path: str) -> Any:
    from .manifest import read_json
    return read_json(path, None)


def _wrap(lon: float) -> float:
    return ((lon + 180.0) % 360.0) - 180.0


def _km(a_lat: float, a_lon: float, lat: np.ndarray, lon: np.ndarray, radius: float) -> np.ndarray:
    p1, p2 = math.radians(a_lat), np.radians(lat)
    dl = np.radians(((lon - a_lon + 180.0) % 360.0) - 180.0)
    h = np.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2.0 * radius * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))


# ---------------------------------------------------------------------------
# Drawn marks
# ---------------------------------------------------------------------------

class Anchors:
    """Where each point place stood, and where the rebuild put it.

    ``pairs`` is new id -> previous id by bucket (world/name_continuity
    ``carry``); ``before`` and ``after`` the saved sites (``[lat, lon]`` by
    bucket and id) of the previous world and of this one.
    """

    def __init__(self, pairs: Mapping[str, Mapping[str, str]], before: Mapping[str, Any],
                 after: Mapping[str, Any], *, cell_km: float, radius_km: float, sheet=None):
        self.sheet = sheet
        self.radius = float(radius_km)
        self.cell_km = float(cell_km)
        self.reach = ANCHOR_CELLS * float(cell_km)
        rows = []
        for bucket in ANCHOR_BUCKETS:
            now = {old: new for new, old in (pairs.get(bucket) or {}).items()}
            for old_id, point in ((before or {}).get(bucket) or {}).items():
                if not (isinstance(point, list) and len(point) == 2):
                    continue
                new_id = now.get(old_id)
                target = ((after or {}).get(bucket) or {}).get(new_id) if new_id else None
                rows.append((bucket, old_id, float(point[0]), float(point[1]),
                             new_id, list(target) if isinstance(target, list) and len(target) == 2 else None))
        self.rows = rows
        self.lat = np.array([row[2] for row in rows], dtype=float)
        self.lon = np.array([row[3] for row in rows], dtype=float)
        #: Whether any place moved or went; when none did no mark can move.
        self.active = any(row[5] is None or [row[2], row[3]] != row[5] for row in rows)

    def at(self, lat: float, lon: float) -> Optional[Tuple[str, str, float, float, Optional[str], Optional[List[float]]]]:
        """The place a mark at (lat, lon) belongs to, or None."""
        if not self.rows:
            return None
        distance = (self.sheet.km(lat, lon, self.lat, self.lon) if self.sheet is not None
                    else _km(lat, lon, self.lat, self.lon, self.radius))
        index = int(np.argmin(distance))
        return self.rows[index] if distance[index] <= self.reach else None

    def follow(self, lat: float, lon: float) -> Tuple[str, Optional[Tuple[float, float]], Optional[Tuple[str, str]]]:
        """``("stay" | "move" | "stranded", new (lat, lon), (bucket, previous id))``."""
        place = self.at(lat, lon)
        if place is None:
            return "stay", None, None
        bucket, old_id, old_lat, old_lon, _new_id, target = place
        if target is None:
            return "stranded", None, (bucket, old_id)
        if [old_lat, old_lon] == target:
            return "stay", None, (bucket, old_id)
        lat += target[0] - old_lat
        lon += target[1] - old_lon
        new_lat = ((lat + 90.0) % 180.0 - 90.0 if self.sheet and self.sheet.wraps_y
                   else min(90.0, max(-90.0, lat)))
        new_lon = _wrap(lon) if self.sheet is None or self.sheet.wraps else min(180.0, max(-180.0, lon))
        return "move", (round(new_lat, 6), round(new_lon, 6)), (bucket, old_id)


class _Tally:
    """What happened to the marks of one owner (a project, the Chronicle …)."""

    def __init__(self) -> None:
        self.moved: List[Tuple[str, str]] = []
        self.stranded: List[Tuple[str, str]] = []

    def note(self, fate: str, place: Optional[Tuple[str, str]]) -> None:
        if fate == "move" and place and place not in self.moved:
            self.moved.append(place)
        elif fate == "stranded" and place and place not in self.stranded:
            self.stranded.append(place)


def _follow_latlon(record: Dict[str, Any], anchors: Anchors, tally: _Tally,
                   lat_key: str = "lat", lon_key: str = "lon") -> int:
    lat, lon = record.get(lat_key), record.get(lon_key)
    if type(lat) not in (int, float) or type(lon) not in (int, float):
        return 0
    fate, point, place = anchors.follow(float(lat), float(lon))
    tally.note(fate, place)
    if fate != "move":
        return 0
    record[lat_key], record[lon_key] = point
    return 1


def _follow_vertices(points: Any, anchors: Anchors, tally: _Tally) -> int:
    """``[[lon, lat], …]`` in place; a lone ``[lon, lat]`` is one vertex."""
    if not isinstance(points, list):
        return 0
    if len(points) == 2 and all(type(n) in (int, float) for n in points):
        points = [points]
    moved = 0
    for vertex in points:
        if not (isinstance(vertex, list) and len(vertex) >= 2
                and all(type(n) in (int, float) for n in vertex[:2])):
            continue
        fate, point, place = anchors.follow(float(vertex[1]), float(vertex[0]))
        tally.note(fate, place)
        if fate == "move":
            vertex[0], vertex[1] = point[1], point[0]
            moved += 1
    return moved


def _follow_projects(data: Dict[str, Any], anchors: Anchors) -> Dict[str, _Tally]:
    from .regional_projects import _bounds
    tallies: Dict[str, _Tally] = {}
    for project in data.get("projects") or []:
        if not isinstance(project, dict):
            continue
        tally = tallies.setdefault(str(project.get("id") or ""), _Tally())
        centre = project.get("center")
        if isinstance(centre, dict) and _follow_latlon(centre, anchors, tally):
            try:
                project["bounds"] = [round(value, 6) for value in _bounds(
                    float(centre["lat"]), float(centre["lon"]), float(project.get("radius_km") or 1200))]
            except (TypeError, ValueError):
                pass
        for pin in project.get("pins") or []:
            if isinstance(pin, dict):
                _follow_latlon(pin, anchors, tally)
        for route in project.get("routes") or []:
            if isinstance(route, dict):
                _follow_vertices(route.get("coordinates"), anchors, tally)
    return tallies


def _follow_chronicle(data: Dict[str, Any], anchors: Anchors) -> _Tally:
    """Every event point and line, in the canon line and in each branch.

    An area (a war's front, a border) is drawn around places, not on them;
    moving the corners that happen to lie near a town would bend its outline,
    so areas stay as drawn.
    """
    tally = _Tally()

    def eras(rows: Any) -> None:
        for era in rows or []:
            for event in (era.get("events") or []) if isinstance(era, dict) else []:
                geometry = event.get("geometry") if isinstance(event, dict) else None
                if isinstance(geometry, dict) and geometry.get("type") in ("point", "line"):
                    _follow_vertices(geometry.get("coordinates"), anchors, tally)

    eras(data.get("eras"))
    for branch in data.get("branches") or []:
        if isinstance(branch, dict):
            eras(branch.get("eras"))
    return tally


def _follow_campaigns(data: Dict[str, Any], anchors: Anchors) -> _Tally:
    """Journeys, circled regions, tokens and their trails, quests, arrows, wars.

    Drawn territory is an outline, left as drawn (see :func:`_follow_chronicle`).
    """
    tally = _Tally()
    for campaign in data.get("campaigns") or []:
        if not isinstance(campaign, dict):
            continue
        for track in campaign.get("tracks") or []:
            if isinstance(track, dict):
                _follow_vertices(track.get("coordinates"), anchors, tally)
        for key in ("regions", "quests"):
            for row in campaign.get(key) or []:
                if isinstance(row, dict):
                    _follow_latlon(row, anchors, tally)
        for token in campaign.get("tokens") or []:
            if not isinstance(token, dict):
                continue
            _follow_latlon(token, anchors, tally)
            for step in token.get("trail") or []:
                if isinstance(step, dict):
                    _follow_latlon(step, anchors, tally)
        for operation in campaign.get("operations") or []:
            if isinstance(operation, dict):
                _follow_vertices(operation.get("coordinates"), anchors, tally)
        for war in campaign.get("wars") or []:
            if isinstance(war, dict):
                _follow_war(war, anchors, tally)
    return tally


def _follow_war(war: Dict[str, Any], anchors: Anchors, tally: _Tally) -> None:
    """A war's dated places, sieges, supply ends, frontlines and blockades
    (world/campaign_war.py). Its territory is an outline, left as drawn."""
    for unit in war.get("units") or []:
        for frame in (unit.get("keyframes") or []) if isinstance(unit, dict) else []:
            if isinstance(frame, dict):
                _follow_latlon(frame, anchors, tally)
    for shape in war.get("shapes") or []:
        if not isinstance(shape, dict):
            continue
        for key in ("place", "from", "to"):
            if isinstance(shape.get(key), dict):
                _follow_latlon(shape[key], anchors, tally)
        if shape.get("kind") == "blockade":
            _follow_vertices(shape.get("points"), anchors, tally)
        for version in shape.get("versions") or []:
            if isinstance(version, dict):
                _follow_vertices(version.get("points"), anchors, tally)


def _follow_hotspots(data: Dict[str, Any], anchors: Anchors) -> _Tally:
    """World-map hotspots placed on a place; one with a drawn outline stays.

    The file carries a revision so two windows cannot overwrite each other
    (world/world_hotspots.py); moving a hotspot is a new revision.
    """
    tally = _Tally()
    moved = 0
    for pin in data.get("pins") or []:
        if isinstance(pin, dict) and not pin.get("area"):
            moved += _follow_latlon(pin, anchors, tally)
    if moved and type(data.get("revision")) is int:
        data["revision"] += 1
    return tally


def follow_marks(world_dir: str, anchors: Anchors, *,
                 write: Callable[[str, Any], None]) -> Dict[str, Any]:
    """Move the marks drawn on a place that moved; say which stand on a place that went.

    Regional projects, the Chronicle, the campaigns and the World map's
    hotspots. Returns, per file,
    how many places took marks with them and which places the marks of a
    vanished place stood on, plus each regional project's tally for
    :func:`regional_changes`.
    """
    report: Dict[str, Any] = {"projects": {}, "files": {}}
    if not anchors.active:
        return report
    for name, mover in (("regional_projects.json", None), ("historical_map.json", _follow_chronicle),
                        ("campaigns.json", _follow_campaigns), ("world_hotspots.json", _follow_hotspots)):
        path = os.path.join(world_dir, name)
        data = _read(path)
        if not isinstance(data, dict):
            continue
        before = copy.deepcopy(data)
        if mover is None:
            report["projects"] = _follow_projects(data, anchors)
            tallies = list(report["projects"].values())
        else:
            tallies = [mover(data, anchors)]
        moved = sorted({place for tally in tallies for place in tally.moved})
        stranded = sorted({place for tally in tallies for place in tally.stranded})
        report["files"][name] = {"moved": moved, "stranded": stranded}
        if data != before:
            write(name, data)
    return report


# ---------------------------------------------------------------------------
# What changed under each regional project
# ---------------------------------------------------------------------------

def _names(places: Iterable[str]) -> str:
    rows = [str(place) for place in places if place]
    if len(rows) <= NOTE_NAMES:
        return ", ".join(rows[:-1]) + (" and " if len(rows) > 1 else "") + (rows[-1] if rows else "")
    return ", ".join(rows[:NOTE_NAMES]) + f" and {len(rows) - NOTE_NAMES} more"


def _area(value: float) -> str:
    return f"{value:,.0f} km²" if value >= 10 else "under 10 km²"


def _project_mask(grid: Any, project: Mapping[str, Any]) -> Optional[np.ndarray]:
    centre = project.get("center") or {}
    try:
        lat, lon = float(centre["lat"]), float(centre["lon"])
        radius = float(project.get("radius_km") or 1200)
    except (KeyError, TypeError, ValueError):
        return None
    lat2d = np.asarray(grid.lat2d_deg)
    lon2d = np.asarray(grid.lon2d_deg)
    return _km(lat, lon, lat2d, lon2d, float(grid.radius_km)) <= radius


def _inside(project: Mapping[str, Any], point: Any, radius_km: float) -> bool:
    centre = project.get("center") or {}
    if not (isinstance(point, list) and len(point) == 2):
        return False
    try:
        distance = _km(float(centre["lat"]), float(centre["lon"]), np.array([float(point[0])]),
                       np.array([float(point[1])]), radius_km)[0]
        return distance <= float(project.get("radius_km") or 1200)
    except (KeyError, TypeError, ValueError):
        return False


def regional_changes(world_dir: str, grid: Any, elevation: np.ndarray, land: np.ndarray,
                     previous: Optional[Tuple[np.ndarray, np.ndarray]],
                     pairs: Mapping[str, Mapping[str, str]], before_sites: Mapping[str, Any],
                     after_sites: Mapping[str, Any], marks: Mapping[str, Any], *,
                     old_name: Callable[[str, str], str], new_name: Callable[[str, str], str],
                     write: Callable[[str, Any], None], now: Optional[int] = None) -> List[Dict[str, Any]]:
    """Note, on each regional project whose ground or places changed, what changed.

    ``previous`` is the previous world's ``(elevation, land)``, read before
    the rebuild replaced its archive; ``marks`` the regional-project part of
    :func:`follow_marks`. The note replaces any earlier one: it is what the
    last rebuild that changed this region changed. A project nothing
    happened to keeps its file and its earlier note as they are.
    """
    path = os.path.join(world_dir, "regional_projects.json")
    data = _read(path)
    if not isinstance(data, dict) or not isinstance(data.get("projects"), list) or not data["projects"]:
        return []
    radius = float(grid.radius_km)
    area = np.asarray(grid.cell_area_km2)
    old_elevation, old_land = previous if previous is not None else (None, None)
    same_grid = old_elevation is not None and np.shape(old_elevation) == np.shape(elevation)
    cities_now = {old: new for new, old in (pairs.get("cities") or {}).items()}
    old_cities = (before_sites or {}).get("cities") or {}
    new_cities = (after_sites or {}).get("cities") or {}
    paired_new = set(cities_now.values())
    notes = []
    for project in data["projects"]:
        if not isinstance(project, dict):
            continue
        lines: List[str] = []
        mask = _project_mask(grid, project)
        if mask is not None and same_grid:
            delta = np.asarray(elevation, dtype=np.float64) - np.asarray(old_elevation, dtype=np.float64)
            changed = mask & (np.abs(delta) >= GROUND_CHANGE_M)
            if changed.any():
                share = float(area[changed].sum() / max(area[mask].sum(), 1.0))
                rise, drop = float(delta[changed].max()), float(delta[changed].min())
                bits = []
                if rise >= GROUND_CHANGE_M:
                    bits.append(f"raised up to {rise:,.0f} m")
                if drop <= -GROUND_CHANGE_M:
                    bits.append(f"lowered up to {-drop:,.0f} m")
                lines.append(f"The ground changed under {share:.0%} of this region"
                             + (f": {' and '.join(bits)}." if bits else "."))
                drowned = mask & np.asarray(old_land, dtype=bool) & ~np.asarray(land, dtype=bool)
                raised = mask & ~np.asarray(old_land, dtype=bool) & np.asarray(land, dtype=bool)
                coast = []
                if drowned.any():
                    coast.append(f"{_area(float(area[drowned].sum()))} of land went under the sea")
                if raised.any():
                    coast.append(f"{_area(float(area[raised].sum()))} rose out of it")
                if coast:
                    lines.append("The coast moved: " + " and ".join(coast) + ".")
        moved, gone, left, arrived = [], [], [], []
        for old_id, point in old_cities.items():
            if not _inside(project, point, radius):
                continue
            new_id = cities_now.get(old_id)
            if new_id is None:
                gone.append(old_name("cities", old_id))
            elif not _inside(project, new_cities.get(new_id), radius):
                left.append(old_name("cities", old_id))
            elif new_cities.get(new_id) != point:
                moved.append(old_name("cities", old_id))
        for new_id, point in new_cities.items():
            if new_id not in paired_new and _inside(project, point, radius):
                arrived.append(new_name("cities", new_id))
        tally = (marks or {}).get(str(project.get("id") or ""))
        followed = {place for place in (tally.moved if tally else [])}
        if moved:
            took = sum(1 for bucket, ident in followed if bucket == "cities")
            lines.append(f"Moved a little: {_names(moved)}"
                         + (f"; the pins and route points on {'it' if took == 1 else 'them'} moved too." if took else "."))
        if left:
            lines.append(f"Now outside this region: {_names(left)}.")
        if gone:
            lines.append(f"Not found after the rebuild: {_names(gone)}.")
        stranded = [old_name(bucket, ident) for bucket, ident in (tally.stranded if tally else [])]
        if stranded:
            lines.append(f"Pins or route points stand where {_names(stranded)} stood; "
                         f"{'it is' if len(stranded) == 1 else 'they are'} gone, so they were left as drawn.")
        if arrived:
            lines.append(f"New here: {_names(arrived)}. Refresh the parent features to add them.")
        if not lines:
            continue
        project["rebuild_changes"] = {"at": int(now if now is not None else time.time()), "lines": lines[:8]}
        notes.append({"project": project.get("title") or project.get("id"), "lines": lines[:8]})
    if notes:
        write("regional_projects.json", data)
    return notes


def previous_ground(world_dir: str) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """The saved elevation and land, read before the rebuild replaces them.

    Read only when a regional project exists to compare them for.
    """
    projects = _read(os.path.join(world_dir, "regional_projects.json"))
    if not isinstance(projects, dict) or not projects.get("projects"):
        return None
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
            if "elevation" not in saved.files or "land" not in saved.files:
                return None
            return np.asarray(saved["elevation"]), np.asarray(saved["land"], dtype=bool)
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile, zlib.error):
        return None


# ---------------------------------------------------------------------------
# Prose links
# ---------------------------------------------------------------------------

#: A wiki link, not an embed: ``[[target]]``, ``[[target|alias]]``,
#: ``[[target#heading]]``, with an optional folder in the target.
LINK = re.compile(r"(?<!!)\[\[([^\[\]\n]+)\]\]")
_REGION_TITLE = re.compile(r"^(.*?)\s*\((phys_[0-9]+)\)$")
#: Gazetteer kinds a rebuild pairs, and the pairing bucket each reads.
JUDGED = {"cities": "cities", "realms": "realms", "cultures": "cultures", "powers": "powers",
          "lands": "regions", "rivers": "rivers", "lakes": "lakes", "ranges": "ranges",
          "deserts": "deserts", "waters": "waters", "oceans": "oceans", "continents": "continents"}
#: When one title names two things (a realm and its capital), the one the
#: World panel opens.
_RANK = {kind: rank for rank, kind in enumerate(JUDGED)}
MAX_PROSE_BYTES = 4 * 1024 * 1024
#: The Compendium folder each judged kind's pages are filed in.
_PAGE_FOLDERS = {"cities": "cities", "realms": "realms", "cultures": "cultures",
                 "powers": "places_of_power"}


def _slug(name: str) -> str:
    from .codex import _slug as slug
    return slug(str(name or ""))


def _prose_pages(world_dir: str) -> List[Tuple[str, str]]:
    """``(path, owner)`` for every Markdown page the author wrote in the Compendium.

    Chapters are listed separately (:func:`_chapters`), since a chapter keeps
    its own history; generated pages, hidden folders and the novel template
    are the app's.
    """
    root = os.path.join(world_dir, "codex")
    novels = os.path.join(root, "novels")
    out = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if not name.startswith(".") and name != "_template"
                         and os.path.join(folder, name) not in (os.path.join(root, "_generated"), novels))
        for name in sorted(files):
            path = os.path.join(folder, name)
            if name.endswith(".md") and not name.startswith(".") and not os.path.islink(path):
                out.append((path, os.path.relpath(path, world_dir).replace(os.sep, "/")))
    return out


def _chapters(world_dir: str) -> List[Tuple[str, str, str, str]]:
    """``(book, chapter file, path, "Book — Chapter")`` for every chapter."""
    try:
        from .manuscript import list_manuscript
        from .manuscript.base import MANIFEST_NAME, NOVELS_DIR
        from .manuscript.storage import _book_dir
        root = os.path.join(world_dir, NOVELS_DIR)
        if not os.path.isdir(root) or not any(
                os.path.isfile(os.path.join(root, name, MANIFEST_NAME))
                for name in os.listdir(root)
                if not name.startswith((".", "_")) and os.path.isdir(os.path.join(root, name))):
            return []
        books = list_manuscript(world_dir)["books"]
    except (OSError, ValueError, KeyError, ImportError):
        return []
    out = []
    for book in books:
        try:
            folder = _book_dir(world_dir, book["id"])
        except Exception:  # noqa: BLE001 - a damaged book is skipped, not fatal
            continue
        for chapter in book.get("chapters") or []:
            out.append((book["id"], chapter["file"], os.path.join(folder, chapter["file"] + ".md"),
                        f"{book.get('title') or book['id']} — {chapter.get('title') or chapter['file']}"))
    return out


def _text(path: str) -> Optional[str]:
    try:
        if os.path.islink(path) or os.path.getsize(path) > MAX_PROSE_BYTES:
            return None
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _strings(child)


def has_links(world_dir: str) -> bool:
    """Whether any of the author's prose holds a wiki link: cheap, and read first."""
    for path, _owner in _prose_pages(world_dir):
        if "[[" in (_text(path) or ""):
            return True
    for _book, _chapter, path, _owner in _chapters(world_dir):
        if "[[" in (_text(path) or ""):
            return True
    overrides = _read(os.path.join(world_dir, "lore_overrides.json"))
    return any("[[" in text for text in _strings(overrides))


def place_index(world_dir: str) -> Dict[str, List[Tuple[str, str, str]]]:
    """Every title a link can name a paired place by: folded title -> places.

    A place answers to its name and to its Compendium page's file name (the name
    without the characters a file name drops); a natural region's page also
    carries its number, ``Name (phys_0042)``.
    """
    from .gazetteer import build_gazetteer_index
    index: Dict[str, List[Tuple[str, str, str]]] = {}
    for row in build_gazetteer_index(world_dir).get("entries") or []:
        kind, _, ident = str(row.get("id") or "").partition(":")
        name = str(row.get("name") or "").strip()
        if kind not in JUDGED or not ident or not name:
            continue
        keys = {name.casefold(), _slug(name).casefold()}
        if kind in _PAGE_FOLDERS:
            # A realm called Aux has the page "Aux (realm)" (world/codex.py).
            from .codex import page_stem
            keys.add(page_stem(name, _PAGE_FOLDERS[kind]).casefold())
        if kind == "lands":
            keys = {f"{_slug(name)} ({ident})".casefold(), f"{name} ({ident})".casefold()} | keys
        for key in keys:
            if key and (kind, ident, name) not in index.setdefault(key, []):
                index[key].append((kind, ident, name))
    for rows in index.values():
        rows.sort(key=lambda row: _RANK[row[0]])
    return index


def _split(inner: str) -> Tuple[str, str, str, str]:
    """``(folder/, title, #heading, |alias)`` of a link's inside."""
    target, bar, alias = inner.partition("|")
    target, hash_, heading = target.partition("#")
    target = target.strip()
    folder, slash, title = target.rpartition("/")
    title = title[:-3] if title.lower().endswith(".md") else title
    return (folder + slash, title, hash_ + heading if hash_ else "", bar + alias if bar else "")


class Links:
    """The rewrite each link title gets, decided once per title."""

    def __init__(self, before: Mapping[str, List[Tuple[str, str, str]]],
                 after: Mapping[str, List[Tuple[str, str, str]]],
                 pairs: Mapping[str, Mapping[str, str]], *, vault: Iterable[str] = ()):
        self.before, self.after = before, after
        self.now = {bucket: {old: new for new, old in (rows or {}).items()} for bucket, rows in pairs.items()}
        self.judged = {bucket for bucket in JUDGED.values() if bucket in pairs}
        self.vault = {title.casefold() for title in vault}
        self.after_by_id = {(kind, ident): name for rows in after.values() for kind, ident, name in rows}
        self.decided: Dict[str, Tuple[str, Optional[str], Optional[Tuple[str, str, str]]]] = {}

    def decide(self, title: str) -> Tuple[str, Optional[str], Optional[Tuple[str, str, str]]]:
        """``("keep" | "follow" | "gone", the title it takes, the place it named)``."""
        key = title.strip().casefold()
        if key in self.decided:
            return self.decided[key]
        result: Tuple[str, Optional[str], Optional[Tuple[str, str, str]]] = ("keep", None, None)
        region = _REGION_TITLE.match(title.strip())
        # Still a page or a place of the rebuilt world: nothing to do. A
        # region's title must match with its number, since the World panel
        # would otherwise open whatever region holds that number now.
        if key in self.after or (key in self.vault and not region):
            self.decided[key] = result
            return result
        places = self.before.get(key) or []
        place = next((row for row in places if JUDGED[row[0]] in self.judged), None)
        if place is not None:
            kind, old_id, old_name = place
            new_id = self.now.get(JUDGED[kind], {}).get(old_id)
            new_name = self.after_by_id.get((kind, new_id)) if new_id else None
            if new_id is None or new_name is None:
                bare = region.group(1).strip() if region else title.strip()
                result = ("gone", bare if region else None, place)
            elif region:
                result = ("follow", f"{_slug(new_name)} ({new_id})", place)
            elif key == _slug(old_name).casefold() and key != old_name.casefold():
                result = ("follow", _slug(new_name), place)
            else:
                result = ("follow", new_name, place)
            if result[0] == "follow" and result[1] == title.strip():
                result = ("keep", None, None)
        self.decided[key] = result
        return result

    def rewrite(self, text: str, owner: str, found: List[Dict[str, Any]]) -> str:
        """``text`` with every link to a renamed or renumbered place pointed at its page."""
        def one(match: re.Match) -> str:
            folder, title, heading, alias = _split(match.group(1))
            fate, title_now, place = self.decide(title)
            if fate == "keep":
                return match.group(0)
            found.append({"fate": fate, "owner": owner, "was": match.group(0), "place": place,
                          "title": title, "now": title_now})
            if title_now is None:
                return match.group(0)
            if fate == "gone":
                # The region's number belongs to another region now; the name
                # the author wrote stays, with nothing to open.
                folder = ""
            return f"[[{folder}{title_now}{heading}{alias}]]"

        return LINK.sub(one, text)


def _vault_titles(world_dir: str) -> List[str]:
    """Titles of every page in the Compendium, generated or written."""
    root = os.path.join(world_dir, "codex")
    return [name[:-3] for _folder, _dirs, files in os.walk(root)
            for name in files if name.endswith(".md")]


def follow_links(world_dir: str, before: Mapping[str, List[Tuple[str, str, str]]],
                 pairs: Mapping[str, Mapping[str, str]]) -> Dict[str, Any]:
    """Point every prose link at the page its place has after the rebuild.

    ``before`` is :func:`place_index` of the world as it stood, read before
    the rebuild wrote anything; ``pairs`` the rebuild's pairing (new id ->
    previous id by bucket). Run after the rebuilt world's summary, lore and
    Compendium are written. Chapters keep the text they had in their history,
    as any save does. Returns what was followed and what points at a place
    the rebuild did not find (``gone``), for the log and the released review.
    """
    links = Links(before, place_index(world_dir), pairs, vault=_vault_titles(world_dir))
    found: List[Dict[str, Any]] = []
    changed_files: List[str] = []
    # Chapters, with history.
    by_book: Dict[str, List[Tuple[str, str, str]]] = {}
    for book, chapter, path, owner in _chapters(world_dir):
        by_book.setdefault(book, []).append((chapter, path, owner))
    for book, rows in by_book.items():
        from .manuscript.storage import (_book_dir, _load_manifest, _record_history,
                                         _atomic_write_text, _save_manifest)
        folder = _book_dir(world_dir, book)
        manifest = _load_manifest(folder)
        by_file = {row["file"]: row for row in manifest.get("chapters") or []}
        touched = False
        for chapter, path, owner in rows:
            text = _text(path)
            if not text or "[[" not in text:
                continue
            new = links.rewrite(text, owner, found)
            if new != text and chapter in by_file:
                _record_history(folder, chapter, text)
                _atomic_write_text(path, new)
                by_file[chapter]["updated_at"] = int(time.time())
                changed_files.append(os.path.relpath(path, world_dir))
                touched = True
        if touched:
            _save_manifest(folder, manifest)
    # Pages the author wrote in the Compendium.
    for path, owner in _prose_pages(world_dir):
        text = _text(path)
        if not text or "[[" not in text:
            continue
        new = links.rewrite(text, owner, found)
        if new != text:
            from .manuscript.storage import _atomic_write_text
            _atomic_write_text(path, new)
            changed_files.append(owner)
    # Notes and written canon.
    path = os.path.join(world_dir, "lore_overrides.json")
    overrides = _read(path)
    if isinstance(overrides, dict):
        def walk(value: Any, where: str) -> Any:
            if isinstance(value, str):
                return links.rewrite(value, where, found) if "[[" in value else value
            if isinstance(value, dict):
                return {key: walk(child, f"{where} · {key}" if where else str(key))
                        for key, child in value.items()}
            if isinstance(value, list):
                return [walk(child, where) for child in value]
            return value
        rewritten = walk(overrides, "")
        if rewritten != overrides:
            atomic_write_json(path, rewritten)
            changed_files.append("lore_overrides.json")
    followed = [row for row in found if row["fate"] == "follow"]
    gone = [row for row in found if row["fate"] == "gone"]
    return {"followed": followed, "gone": gone, "files": changed_files}


def changed_places(anchors: Anchors, old_name: Callable[[str, str], str]) -> List[Dict[str, Any]]:
    """The point places this rebuild moved a long way or did not find, by the name they had."""
    rows = []
    for bucket, old_id, lat, lon, _new_id, target in anchors.rows:
        name = str(old_name(bucket, old_id) or "").strip()
        if len(name) < 3:
            continue
        if target is None:
            rows.append({"bucket": bucket, "feature_id": old_id, "name": name, "fate": "gone"})
            continue
        km = float(_km(lat, lon, np.array([target[0]]), np.array([target[1]]), anchors.radius)[0])
        if km > MOVED_MENTION_CELLS * anchors.cell_km:
            rows.append({"bucket": bucket, "feature_id": old_id, "name": name, "fate": "moved",
                         "km": round(km)})
    return rows


def plain_mentions(world_dir: str, places: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Each chapter's first plain mention of each changed place, with a line of it.

    A mention inside a ``[[link]]`` is the link's (:func:`follow_links`); one
    in code is not prose. Names match whole, as written (a leading article in
    either case), the way the books' own checks read them.
    """
    from .manuscript.removed_places import _CODE, _mentions
    from .manuscript.continuity_checks import excerpt
    by_name: Dict[str, Mapping[str, Any]] = {}
    for place in places:
        by_name.setdefault(str(place["name"]).casefold(), place)
    if not by_name:
        return []
    names = {key: str(place["name"]) for key, place in by_name.items()}
    rows: List[Dict[str, Any]] = []
    for book, chapter, path, owner in _chapters(world_dir):
        text = _text(path)
        if not text:
            continue
        # Same length, so every position still points into the chapter.
        prose = LINK.sub(lambda match: " " * len(match.group(0)),
                         _CODE.sub(lambda match: " " * len(match.group(0)), text))
        for key, spans in _mentions(names, prose).items():
            place = by_name[key]
            rows.append({"bucket": place["bucket"], "feature_id": place["feature_id"],
                         "name": place["name"], "fate": place["fate"],
                         **({"km": place["km"]} if "km" in place else {}),
                         "book": book, "chapter": chapter, "owner": owner, "count": len(spans),
                         "excerpt": excerpt(text, *spans[0])})
            if len(rows) >= MAX_MENTIONS:
                return rows
    return rows


def write_mentions(world_dir: str, rows: List[Dict[str, Any]]) -> None:
    """The rebuild review's mentions: this rebuild's, replacing the last one's."""
    path = os.path.join(world_dir, MENTIONS_FILE)
    if rows:
        atomic_write_json(path, {"version": 1, "made_at": int(time.time()), "mentions": rows})
    elif os.path.exists(path):
        os.unlink(path)


def read_mentions(world_dir: str) -> List[Dict[str, Any]]:
    """The mentions the last rebuild left for the author to check."""
    value = _read(os.path.join(world_dir, MENTIONS_FILE))
    rows = value.get("mentions") if isinstance(value, dict) and value.get("version") == 1 else None
    return [row for row in rows if isinstance(row, dict)][:MAX_MENTIONS] if isinstance(rows, list) else []


def released_link_entries(gone: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Rows for the released review: one per place and page that links to it."""
    rows, seen = [], set()
    for row in gone:
        kind, ident, name = row["place"]
        key = (kind, ident, row["owner"])
        if key in seen:
            continue
        seen.add(key)
        rows.append({"section": "link", "bucket": kind, "feature_id": ident, "name": name,
                     "owner": str(row["owner"])[:160], "released_by": "rebuild"})
    return rows


# ---------------------------------------------------------------------------
# What changed under the author's own pages
# ---------------------------------------------------------------------------

#: What the last rebuild changed among the places the author's lore can name:
#: renamed, moved a long way, given to another realm, or not found. The
#: Compendium reads it for each page of the author's that names one
#: (world/lore_scope.py); the next rebuild replaces it.
LORE_CHANGES_FILE = "lore_changes.json"
MAX_LORE_CHANGES = 400


def has_lore_pages(world_dir: str) -> bool:
    """Whether the author has pages of lore of their own: cheap, read first."""
    overrides = _read(os.path.join(world_dir, "lore_overrides.json"))
    if isinstance(overrides, dict) and any(str(text or "").strip() for text in (overrides.get("notes") or {}).values()):
        return True
    from .lore_import import ACTIVE
    folder = os.path.join(world_dir, ACTIVE)
    return os.path.isdir(folder) and any(name.startswith("lore-") for name in os.listdir(folder))


def lore_watch(world_dir: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """The named places as they stand: by kind, each id's name, site and,
    for a settlement, the realm that holds it. Read before a rebuild writes
    anything, and compared with the rebuilt world by :func:`lore_changes`."""
    from .gazetteer import _World, build_gazetteer_index
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for row in build_gazetteer_index(world_dir).get("entries") or []:
        kind, _, ident = str(row.get("id") or "").partition(":")
        if kind not in JUDGED or not ident:
            continue
        out.setdefault(kind, {})[ident] = {"name": str(row.get("name") or ""), "lat": row.get("lat"),
                                           "lon": row.get("lon")}
    world = _World(world_dir)
    realms = (world.names or {}).get("realms") or {}
    for ident, realm in world.settlement_realms.items():
        place = (out.get("cities") or {}).get(ident)
        if place is not None and realms.get(realm):
            place["owner"] = str(realms[realm])
    return out


def lore_changes(before: Mapping[str, Mapping[str, Mapping[str, Any]]],
                 after: Mapping[str, Mapping[str, Mapping[str, Any]]],
                 pairs: Mapping[str, Mapping[str, str]], *, radius_km: float, cell_km: float) -> List[Dict[str, Any]]:
    """Each named place this rebuild renamed, moved a long way, gave to
    another realm or did not find, by the name it had and the page it has now."""
    from .name_continuity import ID_PATTERNS
    rows: List[Dict[str, Any]] = []
    for kind, places in before.items():
        bucket = JUDGED[kind]
        now = ({old: new for new, old in (pairs.get(bucket) or {}).items()}
               if bucket in pairs else None)
        pattern = ID_PATTERNS.get(bucket)
        for old_id, was in places.items():
            # The pairs are keyed by the bucket's ids (C1, R4); an entry filed
            # under another id (a culture's culture_1) is not in them, and is
            # read as unpaired rather than called gone after every rebuild.
            keyed = now is not None and (pattern is None or re.fullmatch(pattern, str(old_id), re.I))
            new_id = now.get(old_id) if keyed else old_id
            place = (after.get(kind) or {}).get(new_id) if new_id else None
            if place is None and not keyed:
                # A kind the rebuild does not pair: nothing can be said of it.
                continue
            row: Dict[str, Any] = {"id": f"{kind}:{new_id}" if place is not None else None,
                                   "was_id": f"{kind}:{old_id}", "kind": kind,
                                   "was_name": was.get("name") or "", "name": (place or {}).get("name") or "",
                                   "changes": []}
            if place is None:
                row["changes"].append("gone")
            else:
                if place.get("name") and was.get("name") and place["name"] != was["name"]:
                    row["changes"].append("renamed")
                points = [was.get("lat"), was.get("lon"), place.get("lat"), place.get("lon")]
                if kind in ANCHOR_BUCKETS and all(isinstance(value, (int, float)) for value in points):
                    km = float(_km(points[0], points[1], np.array([points[2]]), np.array([points[3]]), radius_km)[0])
                    if km > MOVED_MENTION_CELLS * cell_km:
                        row["changes"].append("moved")
                        row["km"] = round(km)
                if was.get("owner") and place.get("owner") and was["owner"] != place["owner"]:
                    row["changes"].append("owner")
                    row["owner_was"], row["owner_now"] = was["owner"], place["owner"]
            if row["changes"]:
                rows.append(row)
                if len(rows) >= MAX_LORE_CHANGES:
                    return rows
    return rows


def write_lore_changes(world_dir: str, rows: List[Dict[str, Any]]) -> None:
    """This rebuild's changes, replacing the last one's; none removes the file."""
    path = os.path.join(world_dir, LORE_CHANGES_FILE)
    if rows:
        atomic_write_json(path, {"version": 1, "made_at": int(time.time()), "changes": rows})
    elif os.path.exists(path):
        os.unlink(path)


def read_lore_changes(world_dir: str) -> List[Dict[str, Any]]:
    """What the last rebuild changed among the places, as :func:`write_lore_changes` kept it."""
    value = _read(os.path.join(world_dir, LORE_CHANGES_FILE))
    rows = value.get("changes") if isinstance(value, dict) and value.get("version") == 1 else None
    return [row for row in rows if isinstance(row, dict)][:MAX_LORE_CHANGES] if isinstance(rows, list) else []


#: The most pages one rebuild's note can be dismissed on.
MAX_DISMISSED = 2000


def dismissed_lore_changes(world_dir: str) -> set:
    """The pages whose author has read the last rebuild's note and put it
    away; the next rebuild's note shows on every page again."""
    value = _read(os.path.join(world_dir, LORE_CHANGES_FILE))
    rows = value.get("dismissed") if isinstance(value, dict) and value.get("version") == 1 else None
    return {str(row) for row in rows if isinstance(row, str)} if isinstance(rows, list) else set()


def dismiss_lore_changes(world_dir: str, page_id: Any) -> Dict[str, Any]:
    """Put the last rebuild's note away on one page. It is kept beside the
    note itself, so the next rebuild, which writes a new note, brings it
    back; with no note there is nothing to put away."""
    page = str(page_id or "").strip()
    if not page or len(page) > 400:
        raise ValueError("Choose a page of your lore")
    path = os.path.join(world_dir, LORE_CHANGES_FILE)
    value = _read(path)
    if not isinstance(value, dict) or value.get("version") != 1:
        return {"dismissed": page}
    dismissed = sorted(dismissed_lore_changes(world_dir) | {page})[:MAX_DISMISSED]
    atomic_write_json(path, {**value, "dismissed": dismissed})
    return {"dismissed": page}


def publish_links(out_dir: str, places_before: Mapping[str, Any],
                        pairs: Mapping[str, Mapping[str, str]], named: Mapping[str, Any], *, log) -> None:
    """Prose links follow a renamed or renumbered place; links to a vanished one are listed.

    After the rebuilt world's summary, lore and Compendium are written, since a
    link resolves against them. The world is committed by now, so a failure
    here is said and stepped over.
    """
    from . import name_continuity as continuity
    try:
        result = follow_links(out_dir, places_before, pairs)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        log(f"  your links were not checked against the rebuilt world: {type(exc).__name__}: {exc}")
        return
    if result["followed"]:
        titles = list(dict.fromkeys(f"{row['title']} → {row['now']}" for row in result["followed"]))
        log(f"  {len(result['followed'])} link(s) in your writing followed their place to its "
             f"page now: {', '.join(titles[:8])}" + (" …" if len(titles) > 8 else ""))
    if result["gone"]:
        rows = released_link_entries(result["gone"])
        places = list(dict.fromkeys(row["name"] for row in rows))
        log(f"  {len(result['gone'])} link(s) in your writing name a place this rebuild did not "
             f"find; they are left as written and listed under Released in a rebuild: "
             f"{', '.join(places[:8])}" + (" …" if len(places) > 8 else ""))
        continuity.write_released(out_dir, {"previous": continuity.read_released(out_dir),
                                            "released_names": [], "released_entries": rows}, named)

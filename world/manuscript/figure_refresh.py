"""Maps a chapter embeds, kept current with the world they were drawn from.

A scene map, a chapter's journey, calendar or weather, and a book map are
saved as pictures under ``renders/manuscript/figures`` and embedded as
``![[path]]``; the chapter keeps only the link. Rebuild the world, restyle
the map or rename a place, and the picture still shows the world as it was.
So each of them remembers how it was made -- its recipe (the place and
span, the sheet, the chapter, the book map's trim and lettering) and a
fingerprint of what it was drawn from -- in ``renders/manuscript/
figure_recipes.json`` (:func:`remember`).

:func:`review` reads every chapter of every book for the figures it embeds
and says which are older than the world, and why: the world was rebuilt,
the sheet it was cut from was redrawn or restyled, names changed, or the
chapter's scene places and days changed. :func:`refresh` draws them again
from their recipes -- the same crop, span, sheet and file, so every chapter
showing one shows the new picture -- and keeps the pictures it replaced, so
:func:`undo_refresh` puts them all back in one step.

An atlas plate embedded in a chapter is redrawn by the Atlas, not here; the
review names those that are older too (world/atlas_freshness.py).
"""
from __future__ import annotations

import copy
import os
import re
import shutil
import time
from typing import Any, Dict, List, Mapping

from ..freshness import digest, file_hash, source_record
from ..manifest import atomic_write_json, load_manifest, read_json
from .base import ManuscriptConflict, ManuscriptError
from .figures import figure_label, is_figure_path
from .scene_map import FIGURES_DIR, SHEETS
from .storage import locked_write

RECIPES_FILE = os.path.join("renders", "manuscript", "figure_recipes.json")
UNDO_DIR = os.path.join("renders", "manuscript", ".figure-refresh-undo")
UNDO_FILE = os.path.join(UNDO_DIR, "undo.json")
KINDS = ("scene", "journey", "calendar", "weather", "book_map")
CHAPTER_KINDS = ("journey", "calendar", "weather")
#: The file names the map makers give, for telling a map made before
#: figures kept their recipe from a picture that is not a map at all.
MAP_NAME = re.compile(r"(?:(?:journey|calendar|weather|book-map)-[A-Za-z0-9_.-]+|[A-Za-z0-9-]+-[0-9]+km)\.png")
_EMBED_RE = re.compile(r"!\[\[([^\]|\n]+)(?:\|[^\]\n]*)?\]\]")


def _name(path: str) -> str:
    """The file name of a manuscript figure path, or "" for any other figure."""
    prefix = FIGURES_DIR.replace(os.sep, "/") + "/"
    path = str(path or "").strip()
    return path[len(prefix):] if path.startswith(prefix) and "/" not in path[len(prefix):] else ""


def _sheet(world_dir: str, recipe: Mapping[str, Any]) -> str:
    """The sheet a scene map or journey is cut from, as the maker chooses it."""
    name = str(recipe.get("sheet") or "")
    candidates = [name] if re.fullmatch(r"[0-9]{2}_[a-z0-9_]+\.png", name) else list(SHEETS)
    return next((c for c in candidates if os.path.isfile(os.path.join(world_dir, c))), "")


def _chapter_places(world_dir: str, recipe: Mapping[str, Any]) -> str:
    """The chapter's scenes as a figure reads them: order, place, day, hour, year."""
    from .chapter_figures import _chapter_scenes
    try:
        _row, scenes = _chapter_scenes(world_dir, recipe.get("book"), recipe.get("chapter"))
    except (KeyError, OSError, ManuscriptError):
        return "missing"
    return digest([[scene.get(key) for key in ("id", "location_id", "location", "day", "hour", "year")]
                   for scene in scenes])


def inputs(world_dir: str, recipe: Mapping[str, Any]) -> Dict[str, str]:
    """A fingerprint of what the figure is drawn from, one entry per reason
    it could be older: ``world``, ``names``, ``look`` and ``chapter``."""
    root = os.path.realpath(world_dir)
    summary = source_record(root, "world_summary.json")
    out = {
        "world": digest([file_hash(os.path.join(root, "world_data.npz")), summary.get("canonical") or summary]),
        "names": digest([file_hash(os.path.join(root, name))
                         for name in ("name_registry.json", "lore_overrides.json", "name_sites.json")]),
    }
    kind = recipe.get("kind")
    if kind in ("scene", "journey"):
        sheet = _sheet(root, recipe)
        out["look"] = digest([sheet, file_hash(os.path.join(root, sheet)) if sheet else "missing"])
    if kind in CHAPTER_KINDS:
        out["chapter"] = _chapter_places(root, recipe)
    return out


def _load(world_dir: str) -> Dict[str, Any]:
    data = read_json(os.path.join(world_dir, RECIPES_FILE), {}) or {}
    rows = data.get("figures") if isinstance(data, Mapping) else None
    return {str(key): dict(value) for key, value in (rows or {}).items() if isinstance(value, Mapping)}


def _save(world_dir: str, rows: Mapping[str, Any]) -> None:
    path = os.path.join(world_dir, RECIPES_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_json(path, {"schema_version": 1, "figures": dict(sorted(rows.items()))})


def _revision(world_dir: str) -> str:
    return str((load_manifest(world_dir) or {}).get("active_revision") or "")


def remember(world_dir: str, path: str, recipe: Mapping[str, Any]) -> None:
    """Keep how the figure at ``path`` was made and what it was made from.
    A figure the review cannot read is no reason for its maker to fail."""
    name = _name(path)
    if not name or recipe.get("kind") not in KINDS:
        return
    try:
        rows = _load(world_dir)
        rows[name] = {"recipe": dict(recipe), "inputs": inputs(world_dir, recipe),
                      "revision": _revision(world_dir), "made_at": int(time.time())}
        _save(world_dir, rows)
    except (OSError, ValueError, TypeError):
        pass


def _embedded(world_dir: str) -> Dict[str, List[Dict[str, str]]]:
    """Every figure path a chapter embeds, with the chapters embedding it."""
    from .books import list_manuscript
    from .storage import _book_dir, _load_manifest, _read_text
    used: Dict[str, List[Dict[str, str]]] = {}
    for book in list_manuscript(world_dir).get("books") or []:
        try:
            book_dir = _book_dir(world_dir, book["id"])
            manifest = _load_manifest(book_dir)
        except (OSError, ManuscriptError, KeyError):
            continue
        for row in manifest["chapters"]:
            try:
                text = _read_text(os.path.join(book_dir, row["file"] + ".md"))
            except OSError:
                continue
            for path in dict.fromkeys(match.group(1).strip() for match in _EMBED_RE.finditer(text)):
                if is_figure_path(path):
                    used.setdefault(path, []).append({
                        "book": book["id"], "book_title": book.get("title") or book["id"],
                        "chapter": row["file"], "chapter_title": row["title"]})
    return used


def _plate_status(world_dir: str, paths: List[str]) -> Dict[str, Dict[str, str]]:
    """The Atlas's own word on embedded plates: older or current."""
    plates = [{"file": os.path.basename(path), "title": figure_label(path), "path": os.path.join(world_dir, path)}
              for path in paths if path.startswith("plates/")]
    if not plates:
        return {}
    try:
        from ..atlas_freshness import freshness
        rows = freshness(world_dir, plates)["plates"]
    except (OSError, ValueError, KeyError, TypeError, ImportError):
        return {}
    return {f"plates/{row['file']}": row for row in rows}


def review(world_dir: str) -> Dict[str, Any]:
    """Every embedded figure that is older than the world, and why.

    ``status`` is ``outdated`` (refreshable here), ``plate`` (an atlas
    plate the Atlas must redraw) or ``unknown`` (a manuscript figure made
    before figures kept their recipe; insert it again once to keep one)."""
    root = os.path.realpath(world_dir)
    used = _embedded(root)
    recipes = _load(root)
    plates = _plate_status(root, list(used))
    rows: List[Dict[str, Any]] = []
    current = 0
    for path, chapters in sorted(used.items()):
        base = {"path": path, "label": figure_label(path), "chapters": chapters}
        name = _name(path)
        if path.startswith("plates/"):
            plate = plates.get(path)
            if plate and plate.get("status") == "older":
                rows.append({**base, "status": "plate", "kind": "plate", "reasons": ["plate"],
                             "refreshable": False})
            else:
                current += 1
            continue
        if not name:
            current += 1  # a world sheet or a realm's arms: always the current file
            continue
        entry = recipes.get(name)
        if entry is None and not MAP_NAME.fullmatch(name):
            current += 1  # a line said in a tongue, say: not drawn from the map
            continue
        if entry is None:
            rows.append({**base, "status": "unknown", "kind": "", "reasons": ["recipe"], "refreshable": False})
            continue
        recipe = entry.get("recipe") or {}
        now = inputs(root, recipe)
        saved = entry.get("inputs") or {}
        reasons = [key for key in ("world", "look", "names", "chapter") if key in now and saved.get(key) != now[key]]
        if not os.path.isfile(os.path.join(root, path)):
            reasons.insert(0, "missing")
        if reasons:
            rows.append({**base, "status": "outdated", "kind": recipe.get("kind"), "reasons": reasons,
                         "refreshable": True, "made_at": entry.get("made_at"),
                         "revision": entry.get("revision") or ""})
        else:
            current += 1
    return {"figures": rows, "current": current, "embedded": len(used),
            "outdated": sum(row["status"] == "outdated" for row in rows),
            "revision": _revision(root), "undo": os.path.isfile(os.path.join(root, UNDO_FILE))}


def _draw(world_dir: str, name: str, recipe: Mapping[str, Any]) -> Dict[str, Any]:
    """Draw a figure again from its recipe, into the same file."""
    kind = recipe.get("kind")
    if kind == "scene":
        from .scene_map import scene_map
        return scene_map(world_dir, recipe.get("location"), recipe.get("km"), recipe.get("sheet") or "",
                         file_name=name)
    if kind in CHAPTER_KINDS:
        from .chapter_figures import chapter_figure
        return chapter_figure(world_dir, kind, recipe.get("book"), recipe.get("chapter"))
    if kind == "book_map":
        from ..book_map import clean_request, save_figure
        return save_figure(world_dir, clean_request(recipe.get("request") or {}), str(recipe.get("language") or "en"))
    raise ManuscriptError("This figure cannot be drawn again")


@locked_write
def refresh(world_dir: str, paths: Any = None) -> Dict[str, Any]:
    """Draw the outdated figures again (or only ``paths`` among them) from
    their recipes. The pictures replaced are kept, so one Undo puts them
    all back; a figure that cannot be drawn now (its place or chapter is
    gone) is reported and left as it was."""
    root = os.path.realpath(world_dir)
    wanted = {str(item) for item in paths} if isinstance(paths, (list, tuple)) else None
    rows = [row for row in review(root)["figures"] if row["refreshable"]
            and (wanted is None or row["path"] in wanted)]
    if not rows:
        raise ManuscriptError("No embedded map is older than the world")
    recipes = _load(root)
    before = copy.deepcopy(recipes)
    undo_dir = os.path.join(root, UNDO_DIR)
    shutil.rmtree(undo_dir, ignore_errors=True)
    os.makedirs(undo_dir, exist_ok=True)
    kept, refreshed, failed = [], [], []
    for row in rows:
        name = _name(row["path"])
        source = os.path.join(root, row["path"])
        backup = ""
        if os.path.isfile(source):
            backup = f"{len(kept):03d}-{name}"
            shutil.copy2(source, os.path.join(undo_dir, backup))
        entry = recipes[name]
        try:
            drawn = _draw(root, name, entry["recipe"])
        except (KeyError, OSError, ValueError, ManuscriptError) as exc:
            if backup:
                os.unlink(os.path.join(undo_dir, backup))
            failed.append({"path": row["path"], "label": row["label"], "reason": str(exc).strip("'\"")})
            continue
        if drawn.get("path") != row["path"]:
            # A maker that names its file differently now (a chapter renamed):
            # the chapters still embed the old path, so keep the old picture.
            if backup:
                shutil.copy2(os.path.join(undo_dir, backup), source)
                os.unlink(os.path.join(undo_dir, backup))
            failed.append({"path": row["path"], "label": row["label"],
                           "reason": "It would now be saved under another name; insert it again."})
            continue
        recipes = _load(root)  # the maker remembered its new inputs
        kept.append({"path": row["path"], "backup": backup, "after": file_hash(source),
                     "entry": before.get(name)})
        refreshed.append({"path": row["path"], "label": row["label"], "chapters": row["chapters"]})
    if kept:
        atomic_write_json(os.path.join(root, UNDO_FILE),
                          {"schema_version": 1, "at": int(time.time()), "figures": kept})
    else:
        shutil.rmtree(undo_dir, ignore_errors=True)
    return {"refreshed": refreshed, "failed": failed, "undo": bool(kept)}


@locked_write
def undo_refresh(world_dir: str) -> Dict[str, Any]:
    """Put back every picture the last refresh replaced, as one step. A
    picture drawn again since refuses it (409) rather than losing it."""
    root = os.path.realpath(world_dir)
    record = read_json(os.path.join(root, UNDO_FILE), None)
    rows = record.get("figures") if isinstance(record, Mapping) else None
    if not isinstance(rows, list) or not rows:
        raise ManuscriptError("There is no refresh of maps to undo")
    for row in rows:
        if not _name(row.get("path")):
            raise ManuscriptError("The refresh record is not readable")
        if file_hash(os.path.join(root, row["path"])) != row.get("after"):
            raise ManuscriptConflict(f"{figure_label(row['path'])} was drawn again after the refresh",
                                     {"path": row["path"]})
    recipes = _load(root)
    for row in rows:
        name = _name(row["path"])
        target = os.path.join(root, row["path"])
        if row.get("backup"):
            shutil.copy2(os.path.join(root, UNDO_DIR, os.path.basename(row["backup"])), target)
        elif os.path.isfile(target):
            os.unlink(target)
        if isinstance(row.get("entry"), Mapping):
            recipes[name] = dict(row["entry"])
    _save(root, recipes)
    shutil.rmtree(os.path.join(root, UNDO_DIR), ignore_errors=True)
    return {"restored": [{"path": row["path"], "label": figure_label(row["path"])} for row in rows]}

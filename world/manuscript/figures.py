"""Maps, plates and city plans a chapter can embed as ``![[path]]``."""

from __future__ import annotations

import os
import re
from typing import Any
from .base import FIGURE_RE, SCHEMA_VERSION
from ..sheet_files import SHEET_FOLDERS, find_sheet, is_sheet


def list_figures(world_dir: str) -> dict[str, Any]:
    """Maps and city plans an author can place in a chapter as ``![[path]]``."""
    root = os.path.realpath(world_dir)
    rows: list[dict[str, Any]] = []
    # Each map by the name the map library gives it ("Annual temperature",
    # not "Temperature annual"), each city plan by its town ("Iskawic's
    # Crossing", not "S5 iskawic s crossing"); the file's own words otherwise.
    titles = _map_titles()
    plans = _plan_names(root)

    shown: set[str] = set()

    def label_for(name: str) -> str:
        label = titles.get(name) or plans.get(name) or figure_label(name)
        # Two files of one map (rainfall bands and totals) keep apart.
        if label in shown:
            label = f"{label} · {figure_label(name)}"
        shown.add(label)
        return label

    from ..data_sheets import FILES, info
    promised = FILES.intersection(info(root).get('keys', {}))
    for name in sorted(set(os.listdir(root)) | promised):
        if re.fullmatch(r"[0-9]{2}_[a-z0-9_]+\.png", name):
            rows.append({"path": name, "label": label_for(name), "kind": "map"})
    for folder, kind in (("plates", "plate"), ("city_plans", "city plan")):
        full = os.path.join(root, folder)
        if not os.path.isdir(full):
            continue
        for name in sorted(os.listdir(full)):
            if is_sheet(name) and not name.startswith("."):
                rows.append({"path": f"{folder}/{name}", "label": label_for(name), "kind": kind})
    # Every realm's arms, as the picture drawn beside its SVG (world/heraldry.py).
    try:
        import json
        with open(os.path.join(root, "arms", "arms.json"), encoding="utf-8") as handle:
            realms = json.load(handle).get("realms") or []
    except (OSError, ValueError, AttributeError):
        realms = []
    for realm in realms:
        path = f"arms/{realm.get('id')}.png"
        if isinstance(realm, dict) and os.path.isfile(os.path.join(root, path)):
            rows.append({"path": path, "label": f"Arms of {realm.get('name') or realm.get('id')}", "kind": "arms"})
    rows = [row for row in rows if FIGURE_RE.match(row["path"])]
    return {"schema_version": SCHEMA_VERSION, "figures": rows}


def _map_titles() -> dict[str, str]:
    """The map library's title for each saved map file."""
    try:
        from ..map_catalog import STATIC_MAP_VIEWS
    except ImportError:  # pragma: no cover - the catalog ships with the app
        return {}
    titles: dict[str, str] = {}
    for view in STATIC_MAP_VIEWS:
        for name in (view.get("filename"), *(view.get("filenames") or ())):
            if name and view.get("title"):
                titles.setdefault(str(name), str(view["title"]))
    return titles


def _plan_names(root: str) -> dict[str, str]:
    """The town each city plan sheet draws, by the sheet's file name."""
    try:
        import json
        with open(os.path.join(root, "city_plans", "city_plans.json"), encoding="utf-8") as handle:
            plans = json.load(handle).get("plans") or []
    except (OSError, ValueError, AttributeError):
        return {}
    names: dict[str, str] = {}
    for plan in plans:
        if isinstance(plan, dict) and plan.get("file") and plan.get("name"):
            stem = os.path.splitext(str(plan["file"]))[0]
            # A plan is read under either sheet suffix (sheet_files.py).
            for suffix in (".webp", ".png", ".jpg"):
                names[stem + suffix] = str(plan["name"])
    return names


def figure_label(path: str) -> str:
    """A picture's name from its file: "01_relief.png" is "Relief"; also an
    e-book's text for a reader who cannot see the picture."""
    stem = os.path.splitext(os.path.basename(str(path or "")))[0]
    stem = re.sub(r"^[0-9]{2}_", "", stem)
    return stem.replace("_", " ").replace("-", " ").strip().capitalize()


def is_figure_path(path: Any) -> bool:
    return bool(FIGURE_RE.match(str(path or "").strip()))


def figure_file(world_dir: str, path: str) -> str:
    """Where a figure's picture is on disk; a plate or city plan under either suffix."""
    from ..data_sheets import ensure
    ensure(world_dir, path)
    full = os.path.join(world_dir, path)
    if str(path).split("/", 1)[0] in SHEET_FOLDERS and not os.path.isfile(full):
        return find_sheet(full) or full
    return full
def figure_options(alias: str) -> dict[str, Any]:
    parts = str(alias or "").split("|")
    width, align = 100, "center"
    while parts:
        last = parts[-1]
        if re.fullmatch(r"width=(25|50|75|100)", last):
            width = int(parts.pop().split("=")[1])
        elif re.fullmatch(r"align=(left|center|right)", last):
            align = parts.pop().split("=")[1]
        else:
            break
    return {"caption": "|".join(parts), "width": width, "align": align}

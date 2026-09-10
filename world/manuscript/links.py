"""Vault pages a ``[[wiki link]]`` can reach, and the continuity report."""

from __future__ import annotations

import os
import re
import time
from typing import Any
from .base import SCHEMA_VERSION
from .figures import is_figure_path
from .metrics import count_words
from .storage import _book_dir, _load_manifest, _read_text


MAX_LINK_TARGETS = 6000
_KIND_LABELS = {
    "characters": "Character", "realms": "Realm", "cities": "City", "cultures": "Culture",
    "religions": "Religion", "places_of_power": "Place of power",
    "lands": "Natural region", "geography": "Geography", "novels": "Chapter",
}


def list_link_targets(world_dir: str) -> dict[str, Any]:
    """Every vault page a `[[wiki link]]` can point at, for autocomplete.

    Walks ``codex/`` once: generated pages, author pages and manuscript
    chapters alike, skipping hidden folders (history, trash) and the
    novel template. Titles are file stems, which is how Obsidian resolves a
    bare ``[[Name]]``; ``path`` disambiguates two pages with one stem.
    """
    root = os.path.realpath(world_dir)
    codex = os.path.join(root, "codex")
    rows: list[dict[str, Any]] = []
    if not os.path.isdir(codex):
        return {"schema_version": SCHEMA_VERSION, "targets": rows, "truncated": False}
    for folder, dirs, files in os.walk(codex):
        dirs[:] = sorted(name for name in dirs
                         if not name.startswith(".") and name != "_template")
        relative_folder = os.path.relpath(folder, codex).replace(os.sep, "/")
        parts = [] if relative_folder == "." else relative_folder.split("/")
        if parts and parts[0] == "_generated":
            parts = parts[1:]
        kind = parts[0] if parts else ""
        for name in sorted(files):
            if not name.lower().endswith(".md") or name.startswith("."):
                continue
            full = os.path.realpath(os.path.join(folder, name))
            if not full.startswith(codex + os.sep):
                continue
            rows.append({
                "title": name[:-3],
                "path": os.path.relpath(full, root).replace(os.sep, "/"),
                "kind": kind,
                "label": _KIND_LABELS.get(kind, kind.replace("_", " ").title() if kind else "Page"),
            })
            if len(rows) >= MAX_LINK_TARGETS:
                return {"schema_version": SCHEMA_VERSION, "targets": rows, "truncated": True}
    rows.sort(key=lambda row: (row["title"].casefold(), row["path"]))
    return {"schema_version": SCHEMA_VERSION, "targets": rows, "truncated": False}
# --------------------------------------------------------------------------
# Continuity
# --------------------------------------------------------------------------

_WIKILINK_RE = re.compile(r"(!?)\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")


_COLD_WORDS = re.compile(r"\b(?:snow(?:s|ed|ing|fall|drift|storm)?|frost(?:s|ed|y)?|frozen|freez(?:e|es|ing)|icicles?|blizzard|sleet|hoarfrost)\b", re.I)
_HEAT_WORDS = re.compile(r"\b(?:swelter(?:ing|ed)?|heatwave|scorching|sun-?baked|sweat(?:ing|ed)?|parch(?:ed|ing)|blistering heat)\b", re.I)
_WET_WORDS = re.compile(r"\b(?:monsoon|downpour|deluge|torrential)\b", re.I)
FASTEST_OVERLAND_KM_DAY = 46.0  # horseback on a road, from world/travel.py


def scene_checks(world_dir: str, markdown: str, scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Scenes against the world: order in time, travel time and the season.

    Only scenes that name a place (gazetteer id) and a day take part; a
    suggestion never blocks anything. Climate words are checked against the
    place's seasonal temperature and rain share for the scene's season.
    """
    from .. import gazetteer as gz
    from ..calendar import date_for_day
    from .scenes import split_scenes
    issues: list[dict[str, Any]] = []
    located = [row for row in scenes if row.get("location_id") or row.get("day") is not None]
    if not located:
        return issues
    try:
        index = gz.build_gazetteer_index(world_dir)
    except Exception:  # noqa: BLE001 - a fixture world may have no index
        return issues
    by_id = {row["id"]: row for row in index["entries"]}
    world = gz._World(world_dir)
    calendar = world.calendar or {}
    year_days = gz._num((calendar.get("year") or {}).get("days")) or 365.0
    segments = {segment["id"]: segment["text"] for segment in split_scenes(markdown)}
    previous = None
    for scene in scenes:
        label = f"Scene {scene.get('index', 0) + 1}" + (f" · {scene['title']}" if scene.get("title") else "")
        day = scene.get("day")
        entry = by_id.get(str(scene.get("location_id") or ""))
        if day is not None and previous and previous.get("day") is not None:
            same_year = (scene.get("year") or 0) == (previous.get("year") or 0)
            if same_year and day < previous["day"]:
                issues.append({"scene": scene["id"], "label": label, "kind": "order",
                               "message": f"day {int(day)} comes before the previous scene's day {int(previous['day'])}."})
            elif previous.get("entry") is not None and entry is not None and entry["id"] != previous["entry"]["id"] \
                    and entry.get("lat") is not None and previous["entry"].get("lat") is not None:
                elapsed = day - previous["day"] + ((scene.get("year") or 0) - (previous.get("year") or 0)) * year_days
                distance = gz._haversine_km(previous["entry"]["lat"], previous["entry"]["lon"],
                                            entry["lat"], entry["lon"], world.radius_km)
                needed = distance * gz.OVERLAND_DETOUR / FASTEST_OVERLAND_KM_DAY
                if elapsed >= 0 and needed > elapsed + 0.5 and distance > 20:
                    issues.append({"scene": scene["id"], "label": label, "kind": "travel",
                                   "message": f"{previous['entry']['name']} to {entry['name']} is about {round(distance)} km, "
                                              f"{round(needed, 1)} days on horseback, but only {round(elapsed, 1)} days pass."})
        if day is not None and entry is not None and entry.get("lat") is not None:
            text = segments.get(scene["id"], "")
            season = (date_for_day(calendar, day - 1) if calendar else {}).get("season")
            key = {"spring": "spring", "summer": "midsummer", "autumn": "autumn", "winter": "midwinter"}.get(season)
            seasonal = world.seasonal(entry["lat"], entry["lon"]) if key else {}
            values = seasonal.get(key) or {}
            temperature = values.get("temperature_c")
            share = values.get("rain_share")
            if temperature is not None:
                cold = _COLD_WORDS.search(text)
                if cold and temperature >= 10:
                    issues.append({"scene": scene["id"], "label": label, "kind": "climate",
                                   "message": f"mentions “{cold.group(0)}” but {entry['name']} averages {round(temperature)} °C in {season}."})
                heat = _HEAT_WORDS.search(text)
                if heat and temperature <= 5:
                    issues.append({"scene": scene["id"], "label": label, "kind": "climate",
                                   "message": f"mentions “{heat.group(0)}” but {entry['name']} averages {round(temperature)} °C in {season}."})
            if share is not None and share <= 0.1:
                wet = _WET_WORDS.search(text)
                if wet:
                    issues.append({"scene": scene["id"], "label": label, "kind": "climate",
                                   "message": f"mentions “{wet.group(0)}” in {entry['name']}'s dry season."})
        previous = {"day": day, "year": scene.get("year"), "entry": entry} if (day is not None or entry is not None) else previous
    return issues


def continuity_report(world_dir: str, book: Any) -> dict[str, Any]:
    """Check explicit vault references and report chapter target progress."""
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    targets = list_link_targets(world_dir)["targets"]
    by_title = {str(row["title"]).casefold(): row for row in targets}
    by_path = {str(row["path"]).casefold().removesuffix(".md"): row for row in targets}
    chapters = []
    totals = {"unresolved_links": 0, "below_target": 0, "scene_issues": 0}
    for row in manifest["chapters"]:
        path = os.path.join(book_dir, row["file"] + ".md")
        try:
            text = _read_text(path)
        except OSError:
            text = ""
        unresolved = []
        seen_links: set[str] = set()
        for match in _WIKILINK_RE.finditer(text):
            if match.group(1):
                target = match.group(2).strip()
                if not is_figure_path(target) or not os.path.isfile(os.path.join(world_dir, target)):
                    unresolved.append({"target": target, "kind": "figure"})
                continue
            target = match.group(2).split("#")[0].strip()
            lower = target.casefold().removesuffix(".md")
            stem = lower.rsplit("/", 1)[-1]
            resolved = (by_path.get(f"codex/{lower}") or by_path.get(f"codex/_generated/{lower}")
                        or by_path.get(lower) or by_title.get(stem))
            if resolved is None and target.casefold() not in seen_links:
                seen_links.add(target.casefold())
                unresolved.append({"target": target, "kind": "link"})
        words = count_words(text)
        below = bool(row["target_words"]) and words < row["target_words"]
        from .scenes import scene_rows
        try:
            issues = scene_checks(world_dir, text, scene_rows(text, row.get("scenes")))
        except Exception:  # noqa: BLE001 - checks are suggestions, never a blocker
            issues = []
        totals["unresolved_links"] += len(unresolved)
        totals["below_target"] += int(below)
        totals["scene_issues"] += len(issues)
        chapters.append({
            "file": row["file"], "title": row["title"], "status": row["status"],
            "words": words, "target_words": row["target_words"], "below_target": below,
            "unresolved_links": unresolved, "scene_issues": issues,
        })
    return {
        "schema_version": SCHEMA_VERSION,
        "book": os.path.basename(book_dir),
        "title": manifest["title"],
        "checked_at": int(time.time()),
        "totals": totals,
        "chapters": chapters,
    }

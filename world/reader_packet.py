"""A reader's companion: the parts of a world an author chooses to give readers.

A novel's appendix, a series wiki, a map in the front of the book. The
author picks the realms, places, peoples and characters; the companion
gives each the dossier page a player vault gives (world/player_vault.py:
the place as it stands, without story material, the author's notes or
armies), and, if asked, the map, a guide to saying the names, the
canon history as the Chronicle dates it, and the distance chart between
each chosen realm's towns (world/distance_chart.py; the world's capitals
when no realm is chosen). Nothing is included that the
author did not choose, and links run only between pages that are in it.
"""
from __future__ import annotations

import io
import os
import zipfile
from typing import Any, Dict, Iterable, List, Set

PARTS = ("map", "glossary", "timeline", "distances")
MAX_ENTRIES = 400
FOLDERS = {"realms": "Realms", "cultures": "Peoples", "characters": "People", "cities": "Places",
           "powers": "Places", "lands": "Lands", "continents": "Lands", "ranges": "Lands", "rivers": "Waters",
           "lakes": "Waters", "waters": "Waters", "oceans": "Waters", "deserts": "Lands", "biomes": "Lands",
           "tongues": "Tongues"}
#: The picture that goes in the front of the book, best first.
MAPS = ("12_civilisation.png", "styles/realm_territories.png", "01_relief.png")


def _map_file(world_dir: str) -> str:
    from .data_sheets import ensure
    for name in MAPS:
        ensure(world_dir, name)
        path = os.path.join(world_dir, name)
        if os.path.isfile(path):
            return path
    return ""


def _timeline(world_dir: str) -> List[str]:
    """The canon history, era by era, with the years the Chronicle gives."""
    from .historical_maps import load_historical_map
    from .player_chronicle import _engine_era, _is_private, player_prose
    from . import calendar_eras
    # The world calendar (FK-12); unset, every year reads as the history counts it.
    reckoning = calendar_eras.load(world_dir)
    lines: List[str] = []
    from .history_years import reader_eras
    for era in reader_eras(world_dir, load_historical_map(world_dir, branch="canon").get("eras") or []):
        if _is_private(era):
            continue
        # Readers get what the player chronicle gives: no hidden events or
        # secret blocks, and none of the engine's working.
        events = [event for event in era.get("events") or []
                  if event.get("canon_status") != "generated_proposal" and not _is_private(event)]
        summary = player_prose(era.get("summary") or "", engine=_engine_era(era))
        if not events and not summary:
            continue
        years = calendar_eras.era_label(reckoning, era.get("year_label") or "")
        title = calendar_eras.era_title(reckoning, era.get("title") or "") or "An era"
        lines += [f"## {title}" + (f" ({years})" if years and years != "Undated" else ""), ""]
        if summary:
            lines += [summary, ""]
        for event in sorted(events, key=lambda row: (row.get("year") is None, row.get("year") or 0)):
            when = ""
            if isinstance(event.get("year"), int):
                # end_year is exclusive: a one-year event is "Year 105".
                last = event.get("end_year") - 1 if isinstance(event.get("end_year"), int) else None
                when = "Year " + (calendar_eras.span_label(reckoning, event["year"], last)
                                  if last is not None and last > event["year"]
                                  else calendar_eras.label(reckoning, event["year"])) + " — "
            text = f"- {when}**{event.get('title') or 'An event'}**"
            description = player_prose(event.get("description") or "")
            if description:
                text += f": {description}"
            lines.append(text)
        lines.append("")
    return lines


def _distances(world_dir: str, chosen: List[Dict[str, Any]]) -> List[Any]:
    """A distance chart for each chosen realm, or one between the world's
    capitals: ``(page name, chart)``. A realm with fewer than two towns, or
    a world without the saved ground to travel, has none."""
    from .distance_chart import chart
    from .player_vault import _file_name
    realms = [str(entry.get("name") or "") for entry in chosen if entry.get("kind") == "realms"]
    asked = [(f"Distances in {realm}", {"realm": realm}) for realm in realms if realm] or [
        ("Distances between the capitals", {})]
    out = []
    for title, choice in asked:
        try:
            out.append((_file_name(title), chart(world_dir, **choice)))
        except (LookupError, ValueError, OSError):
            continue
    return out


def build(world_dir: str, entries: Iterable[str], title: str = "", parts: Iterable[str] = PARTS) -> Dict[str, Any]:
    """The companion as a zip in memory, and what went into it."""
    from .gazetteer import build_gazetteer_entry, build_gazetteer_index, bulk_world
    from .player_vault import _file_name, page
    parts = {part for part in parts if part in PARTS}
    index = {row["id"]: row for row in build_gazetteer_index(world_dir).get("entries") or []}
    chosen = []
    for entry_id in entries:
        if entry_id in index and index[entry_id] not in chosen:
            chosen.append(index[entry_id])
    chosen = chosen[:MAX_ENTRIES]
    if not chosen and not parts:
        raise ValueError("Choose something for the companion: a place, a person, the map or the history")
    world_name = next((row["name"] for row in index.values() if row.get("kind") == "world"), "") or "the world"
    title = " ".join(str(title or "").split())[:120] or f"A reader's companion to {world_name}"
    root = _file_name(title)
    names: Dict[str, str] = {}
    taken: Set[str] = set()
    for entry in chosen:
        base = _file_name(entry.get("name") or entry["id"])
        name = base if base.lower() not in taken else _file_name(f"{base} ({entry.get('kind_label') or entry.get('kind')})")
        taken.add(name.lower())
        names[entry["id"]] = name
    buffer = io.BytesIO()
    glossary: List[str] = []
    folders: Dict[str, List[str]] = {}
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive, bulk_world(world_dir) as world:
        for entry in chosen:
            dossier = build_gazetteer_entry(world_dir, entry["id"], world=world)
            folder = FOLDERS.get(entry.get("kind"), "Places")
            archive.writestr(f"{root}/{folder}/{names[entry['id']]}.md", page(dossier, names, set()))
            folders.setdefault(folder, []).append(names[entry["id"]])
            said = dossier.get("pronunciation") or {}
            if said.get("say"):
                gloss = f" — “{said['gloss']}”" if said.get("gloss") else ""
                glossary.append(f"- **{dossier.get('name')}** *{said['say']}*{gloss}")
        contents = [f"# {title}", ""]
        picture = _map_file(world_dir) if "map" in parts else ""
        if picture:
            with open(picture, "rb") as handle:
                archive.writestr(f"{root}/Map.png", handle.read())
            contents += ["![[Map.png]]", ""]
        for folder in dict.fromkeys(FOLDERS.values()):
            members = sorted(folders.get(folder) or [], key=str.lower)
            if members:
                contents += [f"## {folder}", ""] + [f"- [[{name}]]" for name in members] + [""]
        if "glossary" in parts and glossary:
            archive.writestr(f"{root}/Saying the names.md",
                             "\n".join(["# Saying the names", ""] + sorted(glossary, key=str.lower)) + "\n")
            contents += ["- [[Saying the names]]"]
        history = _timeline(world_dir) if "timeline" in parts else []
        if history:
            archive.writestr(f"{root}/History.md", "\n".join(["# History", ""] + history).rstrip() + "\n")
            contents += ["- [[History]]"]
        distances = _distances(world_dir, chosen) if "distances" in parts else []
        if distances:
            from .distance_chart import chart_markdown, draw
            for name, result in distances:
                archive.writestr(f"{root}/{name}.svg", draw(result, "svg"))
                archive.writestr(f"{root}/{name}.md", f"![[{name}.svg]]\n\n" + chart_markdown(result))
                contents += [f"- [[{name}]]"]
        archive.writestr(f"{root}/Companion.md", "\n".join(contents).rstrip() + "\n")
        from .free_reader import build as build_reader, FILENAME
        archive.writestr(f"{root}/{FILENAME}", build_reader())
    data = buffer.getvalue()
    return {"zip": data, "bytes": len(data), "pages": len(chosen), "root": root,
            "map": bool(picture), "glossary": len(glossary) if "glossary" in parts else 0,
            "history": bool(history), "distances": len(distances)}

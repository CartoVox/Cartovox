"""Character arcs: each character's beats across the book, and the Checks
that read them.

A beat (world/manuscript/planning.py ``character_arcs``) is what a
character wants or needs, a turning point, or how they stand at a chapter,
tied to that chapter and, once placed, one of its scenes. Checks flag a
beat whose scene is unset or gone, and an arc whose last beat comes well
before the end of the book while the character is still in it. Both are
low confidence: an arc may well end early on purpose.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from .continuity_checks import finding

KIND_NAMES = {"want": "want", "need": "need", "turn": "turning point", "state": "state"}
#: An arc whose last beat falls before this share of the book stops mid-book.
STOPS_BEFORE = 2 / 3
#: Books shorter than this have no middle to stop in.
MIN_CHAPTERS = 3


def _fold(value: Any) -> str:
    return str(value or "").strip().casefold()


def _appears(scene: Mapping[str, Any], name: str) -> bool:
    return any(_fold(person) == name for person in [scene.get("pov"), *(scene.get("characters") or [])])


def arc_issues(beats: Iterable[Mapping[str, Any]], chapters: list[Mapping[str, Any]],
               scene_lists: Mapping[str, list[Mapping[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """Arc findings by the chapter file each belongs to. ``chapters`` are
    the book's chapter rows in reading order; ``scene_lists`` each
    chapter's scene rows (their ids and cast)."""
    order = {row["file"]: index for index, row in enumerate(chapters)}
    titles = {row["file"]: row.get("title") or row["file"] for row in chapters}
    found: dict[str, list[dict[str, Any]]] = {}

    def scene_of(chapter: str, scene: str) -> tuple[str, str]:
        rows = scene_lists.get(chapter) or []
        for index, row in enumerate(rows):
            if row.get("id") == scene:
                return row["id"], f"Scene {index + 1}"
        return (rows[0]["id"], "Scene 1") if rows else ("", "")

    last: dict[str, tuple[int, Mapping[str, Any]]] = {}
    for beat in beats:
        chapter = beat.get("chapter")
        if chapter not in order:
            continue
        name = str(beat.get("character") or "")
        kind = KIND_NAMES.get(beat.get("kind"), "beat")
        known = {row.get("id") for row in scene_lists.get(chapter) or []}
        if not beat.get("scene") or beat["scene"] not in known:
            scene, label = scene_of(chapter, "")
            found.setdefault(chapter, []).append(finding(
                scene, label, "arc",
                f"{name}’s {kind} “{beat.get('text')}” is set at {titles[chapter]} but no scene there carries it.",
                quote=name, world="Choose the scene where it happens, or move the beat.",
                confidence="low", subjects=[name], claims=()))
        key = _fold(name)
        if key not in last or order[chapter] >= last[key][0]:
            last[key] = (order[chapter], beat)
    total = len(chapters)
    if total < MIN_CHAPTERS:
        return found
    for key, (at, beat) in last.items():
        if at + 1 > total * STOPS_BEFORE:
            continue
        name = str(beat.get("character") or "")
        later = sum(1 for row in chapters[at + 1:] for scene in scene_lists.get(row["file"]) or []
                    if _appears(scene, key))
        still = f" {name} is in {later} later scene{'s' if later != 1 else ''}." if later else ""
        scene, label = scene_of(beat["chapter"], beat.get("scene") or "")
        found.setdefault(beat["chapter"], []).append(finding(
            scene, label, "arc",
            f"{name}’s arc stops here, in chapter {at + 1} of {total}.{still}",
            quote=name, world="Give the arc a later beat, or let it end here on purpose.",
            confidence="low", subjects=[name], claims=()))
    return found

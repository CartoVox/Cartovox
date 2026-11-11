"""Setup and payoff threads: the promises a book makes and keeps.

A comment (``<!-- atlas:note id=… -->`` in the prose, its words in the
manifest) may mark its words as the setup or the payoff of a named thread
-- the locked door in chapter 2, opened in chapter 19. Plottr, Campfire's
arcs and Scrivener writers keep this list by hand. Here the marks are the
list: each thread is read in story order from every chapter's comments, and
the Checks report a setup never paid off, a payoff that comes before its
setup, and a thread whose two ends are far apart in the book. Exports leave
the marks out with the comments (world/manuscript/export.py).
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Mapping

from .continuity_checks import finding
from .scenes import split_scenes
from .storage import _read_text

#: A setup and payoff further apart than this many chapters, and more than
#: half the book apart, are worth a second look (a slow fuse, or a forgotten one).
FAR_CHAPTERS = 8
_MARK = r"<!-- atlas:note id={id} -->"
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _marked(text: str, note_id: str) -> tuple[int, str]:
    """Where a comment's anchor stands in the chapter, and the words it marks."""
    match = re.search(_MARK.format(id=re.escape(note_id)) + r"(.*?)<!-- /atlas:note -->", text, re.S)
    if not match:
        found = text.find(_MARK.format(id=note_id))
        return (found if found >= 0 else len(text)), ""
    return match.start(), " ".join(_COMMENT.sub("", match.group(1)).split())


def book_threads(book_dir: str, manifest: Mapping[str, Any],
                 texts: Mapping[str, str] | None = None) -> List[Dict[str, Any]]:
    """Each named thread with its marks in story order: chapter number and
    file, the comment id, setup or payoff, and the words marked."""
    threads: Dict[str, Dict[str, Any]] = {}
    for number, chapter in enumerate(manifest.get("chapters") or [], 1):
        marks = [row for row in chapter.get("annotations") or [] if row.get("thread") and row.get("role")]
        if not marks:
            continue
        if texts is not None and chapter["file"] in texts:
            text = texts[chapter["file"]] or ""
        else:
            try:
                text = _read_text(os.path.join(book_dir, chapter["file"] + ".md"))
            except OSError:
                text = ""
        segments = split_scenes(text)
        for row in marks:
            at, words = _marked(text, row["id"])
            index, segment = next(((index, segment) for index, segment in enumerate(segments)
                                   if segment["start"] <= at < segment["end"]),
                                  (0, segments[0] if segments else {"id": ""}))
            key = str(row["thread"]).casefold()
            thread = threads.setdefault(key, {"name": row["thread"], "marks": []})
            thread["marks"].append({"chapter": chapter["file"], "chapter_title": chapter.get("title") or chapter["file"],
                                    "number": number, "at": at, "note": row["id"], "role": row["role"],
                                    "words": words, "scene": segment["id"], "label": f"Scene {index + 1}"})
    out = []
    for thread in sorted(threads.values(), key=lambda row: str(row["name"]).casefold()):
        thread["marks"].sort(key=lambda mark: (mark["number"], mark["at"]))
        out.append(thread)
    return out


def thread_issues(threads: List[Dict[str, Any]], chapters: int) -> Dict[str, List[Dict[str, Any]]]:
    """Checks on the threads, by the chapter file each finding belongs to:
    a setup with no payoff anywhere after it, a payoff with no setup before
    it, and a setup whose first payoff is far off."""
    found: Dict[str, List[Dict[str, Any]]] = {}

    def report(mark: Mapping[str, Any], message: str, world: str, confidence: str = "high") -> None:
        found.setdefault(mark["chapter"], []).append(finding(
            mark["scene"], mark["label"], "thread", message, quote=mark["words"], excerpt=mark["words"],
            world=world, confidence=confidence, subjects=[mark["thread"]], claims=(mark["words"],)))

    for thread in threads:
        name = thread["name"]
        setups = [mark for mark in thread["marks"] if mark["role"] == "setup"]
        payoffs = [mark for mark in thread["marks"] if mark["role"] == "payoff"]
        for mark in thread["marks"]:
            mark["thread"] = name
        if setups and not payoffs:
            report(setups[0], f"The thread “{name}” is set up here but never paid off.",
                   "Mark its payoff, or let it go.")
        first_setup = setups[0] if setups else None
        for payoff in payoffs:
            if first_setup is None or (payoff["number"], payoff["at"]) < (first_setup["number"], first_setup["at"]):
                where = (f" Its setup comes later, in chapter {first_setup['number']}."
                         if first_setup else " It has no setup.")
                report(payoff, f"The thread “{name}” is paid off here before it is set up.{where}",
                       "A payoff lands when the reader already holds the promise.")
        if first_setup and payoffs:
            after = [mark for mark in payoffs if (mark["number"], mark["at"]) > (first_setup["number"], first_setup["at"])]
            if after:
                gap = after[0]["number"] - first_setup["number"]
                if gap > FAR_CHAPTERS and gap * 2 > chapters:
                    report(first_setup, f"The thread “{name}” waits {gap} chapters for its payoff, "
                                        f"in chapter {after[0]['number']}.",
                           "A reminder between the two keeps the promise alive.", "low")
    return found

"""A book's Glossary: the world's places, peoples and powers its chapters link.

Every ``[[wiki link]]`` in the prose names a vault page; the Glossary is
those pages, once each, in alphabetical order: the page's name in bold, its
kind ("City", "Realm" -- in the book's language; for a page in a folder the
author made, the ``kind`` or ``type`` its properties give) and the opening
sentence of the page. A link to another chapter is not a world entry and is left out.
It prints as a back page after the Dramatis personae, in Read (through
``GET /manuscript/glossary``) and in every export.
"""

from __future__ import annotations

import os
import re
from typing import Any, Iterable, Mapping

from .book_language import words
from .links import _KIND_LABELS, list_link_targets

_LINK_RE = re.compile(r"(?<!!)\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")
#: The longest description a Glossary entry quotes from its page.
MAX_DESCRIPTION_CHARS = 240
_PROSE_RE = re.compile(r"^[^\W\d_]")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-Þ\"'“‘])")


def _plain(line: str) -> str:
    """A vault line as plain words: links read as what they show."""
    line = _LINK_RE.sub(lambda match: (match[2] or match[1].rsplit("/", 1)[-1]).strip(), line)
    line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
    return re.sub(r"\s+", " ", re.sub(r"[*_`]", "", line)).strip()


def _own_kinds(text: str) -> dict[str, str]:
    """What a page says it is in its Obsidian properties: its ``kind`` and
    ``type`` values as labels ("Artifact"), each only when it has one. A
    property written as a list gives its first item; a link reads as the
    name it shows."""
    from ..codex import properties_end
    lines = text.split("\n")
    found: dict[str, str] = {}
    key = ""
    for line in lines[1:max(properties_end(lines) - 1, 1)]:
        match = re.match(r"^(kind|type)\s*:\s*(.*)$", line, re.I)
        if match:
            key = match[1].lower()
            found.setdefault(key, match[2])
            continue
        item = re.match(r"^\s+-\s*(.+)$", line)
        if key and item and not found.get(key):
            found[key] = item[1]
        elif not line[:1].isspace():
            key = ""
    labels = {}
    for key, value in found.items():
        value = _plain(value.strip().strip("\"'"))
        if value:
            labels[key] = value[:1].upper() + value[1:]
    return labels


def _description(text: str) -> str:
    """The page's first sentence or two of prose, at most a few lines."""
    from ..codex import properties_end
    lines = text.split("\n")
    for line in lines[properties_end(lines):]:
        plain = _plain(line)
        # Headings, tables, lists, quotes and embeds are not the page's prose.
        if not plain or line.lstrip().startswith(("#", "|", ">", "-", "*", "!", "<", "%")):
            continue
        if not _PROSE_RE.match(plain) or len(plain.split()) < 4:
            continue
        kept = ""
        for sentence in _SENTENCE_RE.split(plain):
            if kept and len(kept) + len(sentence) + 1 > MAX_DESCRIPTION_CHARS:
                break
            kept = f"{kept} {sentence}".strip()
        return kept if len(kept) <= MAX_DESCRIPTION_CHARS else kept[:MAX_DESCRIPTION_CHARS - 1].rstrip() + "…"
    return ""


def glossary_rows(world_dir: str, texts: Iterable[str]) -> list[dict[str, str]]:
    """The world pages ``texts`` link, once each, alphabetically:
    ``name``, ``kind`` (its English label) and ``description``."""
    wanted: list[str] = []
    for text in texts:
        wanted += [match[1].strip() for match in _LINK_RE.finditer(text)]
    if not wanted:
        return []
    targets = list_link_targets(world_dir)["targets"]
    by_path = {row["path"].casefold().removesuffix(".md"): row for row in targets}
    by_title = {}
    for row in targets:
        by_title.setdefault(row["title"].casefold(), row)
    from ..codex import first_heading
    root = os.path.realpath(world_dir)
    rows: dict[str, dict[str, str]] = {}
    for target in wanted:
        key = target.casefold().removesuffix(".md")
        found = by_path.get(key) or by_title.get(key.rsplit("/", 1)[-1])
        if not found or found["kind"] == "novels" or found["path"] in rows:
            continue
        try:
            with open(os.path.join(root, found["path"]), encoding="utf-8") as handle:
                page = handle.read(64_000)
        except OSError:
            continue
        name = first_heading(page) or found["title"].replace("_", " ")
        # The world's own folders have a label each, in the book's language.
        # A page in a folder the author made says what it is in its
        # properties (``kind``, else ``type``), or goes without a kind: a
        # folder's name ("my_artifacts") is not one.
        if found["kind"] in _KIND_LABELS:
            kind = found["label"]
        else:
            own = _own_kinds(page)
            kind = own.get("kind") or own.get("type", "")
        rows[found["path"]] = {"name": name, "kind": kind, "description": _description(page)}
    return sorted(rows.values(), key=lambda row: (row["name"].casefold(), row["kind"]))


def glossary_text(rows: Iterable[Mapping[str, str]], code: str) -> str:
    """The Glossary page: one paragraph per entry, its name in bold on a
    line of its own (as the Dramatis personae page sets a name)."""
    out = []
    for row in rows:
        kind = words(row["kind"], code) if row.get("kind") else ""
        line = ". ".join(part for part in (kind, row.get("description", "").rstrip(".")) if part)
        out.append(f"**{row['name']}**" + (f"\n{line}." if line else ""))
    return "\n\n".join(out)


def book_glossary(world_dir: str, book_dir: str, manifest: Mapping[str, Any], code: str) -> str:
    """The Glossary page's text for a book that prints one, else ""."""
    if not manifest["style"].get("glossary"):
        return ""
    from .storage import _read_text
    texts = []
    for row in manifest["chapters"]:
        try:
            texts.append(_read_text(os.path.join(book_dir, row["file"] + ".md")))
        except OSError:
            continue
    return glossary_text(glossary_rows(world_dir, texts), code)

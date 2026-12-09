"""What the author's own lore is about, and where it belongs.

An imported page or a note the author wrote used to have one way into the
world: a pin on the map. That is right for a tavern and wrong for most lore.
A religion held on every continent, a magic system, an age of history, a
plague that crosses every border -- none of them is a point, and a tester who
imported one "that covers nearly all land in the world" found it could only
be pinned somewhere and then appeared in no category and nowhere else in the
Compendium.

So every piece of the author's lore now carries two things beside its text:

* a **category** -- what kind of thing it is (a phenomenon, a faith, a magic
  or law, an era, a faction, a creature or species, an event...). For an
  imported page this is the record type the import review already chose
  (``entity_type``); for a note written in the Lore editor it is kept in
  ``lore_overrides.json`` under ``note_meta``.
* an **applies-to scope** -- the whole world, or a set of the world's own
  entries (realms, provinces, cultures, faiths, natural regions, continents,
  seas, cities...) named by their gazetteer ids. With no scope it is what it
  always was: a note that may carry pins on the map.

This module is the one reader of both. The Compendium's "Your lore" page, the
Overview's world-wide section, the gazetteer (search, dossiers, the
"Lore that applies here" section on a realm's page), and the Obsidian vault's
index all read :func:`catalog`, so an entry filed as a phenomenon of the whole
world appears as one in every one of them.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

#: Categories an entry can be filed under, in the order the Compendium lists them.
#: The keys are the import review's record types; "note" is a page with no
#: category. ``creature`` covers a species as well as a single beast.
CATEGORY_LABELS: Dict[str, str] = {
    "phenomenon": "Phenomenon",
    "magic": "Magic or law",
    "faith": "Faith",
    "faction": "Faction",
    "era": "Era of history",
    "event": "Event",
    "character": "Character",
    "creature": "Creature or species",
    "place": "Place",
    "item": "Item",
    "note": "Note",
}
CATEGORY_PLURALS: Dict[str, str] = {
    "phenomenon": "Phenomena",
    "magic": "Magic and laws",
    "faith": "Faiths",
    "faction": "Factions",
    "era": "Eras of history",
    "event": "Events",
    "character": "Characters",
    "creature": "Creatures and species",
    "place": "Places",
    "item": "Items",
    "note": "Notes",
}
CATEGORIES = tuple(CATEGORY_LABELS)

#: The world's entries a piece of lore may apply to: everything the gazetteer
#: names except the world itself (that is the ``world`` scope), its two
#: extremes, and the author's characters, which are people rather than places.
SCOPE_KINDS = frozenset({
    "realms", "divisions", "cultures", "religions", "tongues", "continents",
    "lands", "ranges", "deserts", "biomes", "rivers", "lakes", "oceans",
    "waters", "powers", "cities",
})
MAX_SCOPE_ENTRIES = 40
_SCOPE_ID = re.compile(r"[a-z]+:[A-Za-z0-9_.\-]{1,80}")
MAX_NOTE_META = 2000
#: Tags on a page of the author's lore, as Obsidian writes them: words of
#: letters, digits, ``_``, ``-`` and ``/`` (a nested tag), no spaces.
MAX_TAGS = 24
MAX_TAG = 40
_TAG_DROP = re.compile(r"[^\w/\-]+")

#: A secret inside a page, written as Obsidian writes a callout: a quote whose
#: first line is ``> [!secret]`` (a title may follow it), every line after it
#: that still starts with ``>`` belonging to it. LegendKeeper's secret blocks
#: and World Anvil's secrets, in a form the vault shows as a callout too. It is
#: the game master's: the Compendium shows it apart, and nothing a player or a
#: reader gets (a shared page in the player vault, an excerpt, the Glossary)
#: carries it.
_SECRET_START = re.compile(r"^[ \t]*>[ \t]*\[!secret\][+-]?[ \t]*(.*)$", re.I)


def split_secrets(text: Any) -> Tuple[str, List[str]]:
    """A page's text without its secret blocks, and each secret as plain text."""
    kept: List[str] = []
    secrets: List[List[str]] = []
    current: Optional[List[str]] = None
    for line in str(text or "").split("\n"):
        start = _SECRET_START.match(line)
        if start:
            current = [start[1]]
            secrets.append(current)
            continue
        if current is not None and line.lstrip().startswith(">"):
            current.append(re.sub(r"^[ \t]*>[ \t]?", "", line))
            continue
        current = None
        kept.append(line)
    public = re.sub(r"\n{3,}", "\n\n", "\n".join(kept))
    said = [" ".join(" ".join(lines).split()) for lines in secrets]
    return public, [line for line in said if line]


def clean_tags(value: Any) -> List[str]:
    """Tags as they are saved: ``#`` dropped, spaces made dashes, each once.

    A list, or one line of tags split by commas, semicolons or spaces. A tag
    of digits alone is no tag in Obsidian, so it is refused by name.
    """
    if value is None:
        return []
    if isinstance(value, str):
        value = re.split(r"[,;\s]+", value)
    if not isinstance(value, (list, tuple)):
        raise ValueError("Tags are a list of words")
    out: List[str] = []
    seen = set()
    for raw in value:
        tag = _TAG_DROP.sub("", "-".join(str(raw or "").strip().lstrip("#").split())).strip("/-")
        if not tag or tag.casefold() in seen:
            continue
        if len(tag) > MAX_TAG:
            raise ValueError(f"A tag is at most {MAX_TAG} characters")
        if tag.isdigit():
            raise ValueError(f"#{tag} needs a letter: a tag of numbers alone is no tag")
        seen.add(tag.casefold())
        out.append(tag)
    if len(out) > MAX_TAGS:
        raise ValueError(f"Use at most {MAX_TAGS} tags on a page")
    return out


_FRONT = re.compile(r"\A(\ufeff?)---[ \t]*\r?\n(.*?)\r?\n?---[ \t]*(?:\r?\n|\Z)", re.S)
_FRONT_TAGS = re.compile(r"^(?:tags|tag)[ \t]*:", re.I)


#: A page's parent: another page of the author's lore, by its catalog id.
_PARENT = re.compile(r"lore:(?:note:[^\s:]{1,120}|lore-[a-f0-9]{32}:[1-9][0-9]{0,2})")


def clean_parent(value: Any) -> Optional[str]:
    """A page's parent as it is saved, or None for a page at the top."""
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not _PARENT.fullmatch(value):
        raise ValueError("A page's parent is another page of your lore")
    return value


def front_tags(text: Any) -> List[str]:
    """The tags an imported page's own front matter gives it."""
    from .lore_import import front_matter
    fields, _body = front_matter(str(text or ""))
    for key, value in fields.items():
        if key.casefold() in ("tags", "tag"):
            try:
                return clean_tags(value if isinstance(value, list) else str(value or ""))
            except ValueError:
                return []
    return []


def with_front_tags(text: str, tags: List[str]) -> str:
    """``text`` with its front matter's ``tags`` set to ``tags`` (none: the key
    goes, and a block left empty goes with it). Every other line stays as
    written, so a vault page's properties are its own."""
    line = f"tags: [{', '.join(tags)}]" if tags else None
    match = _FRONT.match(text)
    if not match:
        return f"---\n{line}\n---\n{text}" if line else text
    kept: List[str] = []
    placed = skipping = False
    for raw in match.group(2).splitlines():
        if skipping and re.match(r"^\s+-", raw):
            continue
        skipping = False
        if _FRONT_TAGS.match(raw):
            skipping = True
            if line and not placed:
                kept.append(line)
                placed = True
            continue
        kept.append(raw)
    if line and not placed:
        kept.append(line)
    body = text[match.end():]
    if not any(row.strip() for row in kept):
        return match.group(1) + body
    return f"{match.group(1)}---\n" + "\n".join(kept) + "\n---\n" + body


def set_page_tags(world_dir: str, batch: Any, revision: Any, page_id: Any, tags: Any) -> Dict[str, Any]:
    """An imported page's tags, written into its own front matter (where the
    vault and Obsidian read them); a stale ``revision`` is a Conflict."""
    from . import lore_import as li
    tags = clean_tags(tags)
    folder = li.batch_folder(world_dir, batch)
    report = li.report_at(folder)
    page = next((row for row in report["pages"] if row.get("id") == page_id
                 and page_id in (report.get("selected") or [])), None)
    if page is None:
        raise ValueError("Choose a saved imported page")
    text = (folder / page["file"]).read_text("utf-8")
    return li.edit_page(world_dir, batch, revision, page_id=page_id, markdown=with_front_tags(text, tags))


def without_secrets(text: Any) -> str:
    return split_secrets(text)[0]


def category_label(category: Any) -> str:
    return CATEGORY_LABELS.get(str(category or "note"), "Note")


def clean_scope(value: Any) -> Optional[Dict[str, Any]]:
    """A scope as it is saved, or None for "no scope" (the map, as before).

    ``{"world": true}`` is the whole world. ``{"entries": [...]}`` is a set of
    the world's own entries, each a gazetteer id (``realms:C1``) or a row
    ``{"id", "name"}`` -- the name is kept only so the entry can still be
    read if the world is rebuilt without it. Anything else is refused by name
    rather than quietly dropped, because a scope the author chose and did not
    get is lore in the wrong place.
    """
    if value is None or value == {} or value == "map":
        return None
    if value == "world":
        return {"world": True}
    if not isinstance(value, Mapping):
        raise ValueError("Choose the whole world, or the regions, peoples and places it applies to")
    if set(value) - {"world", "entries"}:
        raise ValueError("A scope is the whole world or a list of the world's entries")
    if value.get("world") is True:
        if value.get("entries"):
            raise ValueError("Lore that applies to the whole world names no entries")
        return {"world": True}
    rows = value.get("entries")
    if not isinstance(rows, list):
        raise ValueError("Choose the regions, peoples and places this lore applies to")
    out: List[Dict[str, str]] = []
    seen = set()
    for row in rows:
        entry_id = row.get("id") if isinstance(row, Mapping) else row
        name = row.get("name") if isinstance(row, Mapping) else ""
        entry_id = str(entry_id or "").strip()
        if not _SCOPE_ID.fullmatch(entry_id) or entry_id.split(":", 1)[0] not in SCOPE_KINDS:
            raise ValueError(f"{entry_id or 'An empty entry'} is not a region, people or place of this world")
        if entry_id in seen:
            continue
        seen.add(entry_id)
        clean = {"id": entry_id}
        name = " ".join(str(name or "").split())[:120]
        if name:
            clean["name"] = name
        out.append(clean)
    if not out:
        return None
    if len(out) > MAX_SCOPE_ENTRIES:
        raise ValueError(f"Lore can apply to at most {MAX_SCOPE_ENTRIES} entries; choose the whole world instead")
    return {"entries": out}


def checked_scope(world_dir: str, value: Any) -> Optional[Dict[str, Any]]:
    """:func:`clean_scope`, with every entry checked against this world and
    named as the world names it now."""
    scope = clean_scope(value)
    if not scope or not scope.get("entries"):
        return scope
    known = _entries_by_id(world_dir)
    rows = []
    for row in scope["entries"]:
        entry = known.get(row["id"])
        if entry is None:
            raise ValueError(f"{row.get('name') or row['id']} is not in this world")
        rows.append({"id": row["id"], "name": str(entry.get("name") or row.get("name") or row["id"])})
    return {"entries": rows}


def clean_note_meta(value: Any) -> Dict[str, Dict[str, Any]]:
    """``note_meta`` from ``lore_overrides.json``: a category and scope per note.

    Read leniently, because it sits in a document the author may edit by hand
    in the raw JSON box: an entry that does not parse is left out rather than
    refusing the whole canon file.
    """
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(value, Mapping):
        return out
    for slug, meta in list(value.items())[:MAX_NOTE_META]:
        if not isinstance(meta, Mapping):
            continue
        row: Dict[str, Any] = {}
        category = str(meta.get("category") or "note")
        if category in CATEGORY_LABELS and category != "note":
            row["category"] = category
        try:
            scope = clean_scope(meta.get("scope"))
        except ValueError:
            scope = None
        if scope:
            row["scope"] = scope
        # Shared with the players: the page goes into a campaign's player
        # vault, its secrets left out (world/player_vault.py).
        if meta.get("players") is True:
            row["players"] = True
        try:
            tags = clean_tags(meta.get("tags"))
        except ValueError:
            tags = []
        if tags:
            row["tags"] = tags
        try:
            parent = clean_parent(meta.get("parent"))
        except ValueError:
            parent = None
        if parent and parent != f"lore:note:{slug}":
            row["parent"] = parent
        # The page's infobox: its kind's fields (world/lore_templates.py) and
        # any of the author's own, as short text.
        from .lore_import import clean_fields
        fields, problem = clean_fields(meta.get("fields"))
        if fields and not problem:
            row["fields"] = fields
        # Structured worldbuilding data (magic system, pantheon tree, faction org chart).
        from .lore_structured import clean_structured
        structured = clean_structured(meta.get("structured"))
        if structured:
            row["structured"] = structured
        if row:
            out[str(slug)] = row
    return out


# ---------------------------------------------------------------------------
# Reading every piece of the author's lore
# ---------------------------------------------------------------------------

_FAITH_NAMES: Dict[str, Tuple[Tuple[int, int], List[str]]] = {}


def world_faith_names(world_dir: str) -> List[str]:
    """The names of the world's faiths (world_lore.json religions), A to Z,
    the generated questions left out: what a character's Faith field offers
    beside the author's own words. Read again only when the file changes."""
    path = os.path.join(world_dir, "world_lore.json")
    try:
        stat = os.stat(path)
    except OSError:
        return []
    stamp = (stat.st_mtime_ns, stat.st_size)
    held = _FAITH_NAMES.get(path)
    if held and held[0] == stamp:
        return list(held[1])
    from .manifest import read_json
    from .obsidian_kit import written_part
    # A lore save has just written the lore and said what it holds of its
    # faiths (their ids, names and sites), so it is not parsed again.
    part = written_part(path)
    if part is not None:
        given = [row[1] for row in part.get("religions") or [] if row is not None]
    else:
        lore = read_json(path, {}) or {}
        given = [row.get("name") for row in lore.get("religions") or [] if isinstance(row, dict)]
    names = sorted({str(name) for name in given
                    if name and not str(name).startswith("Faith question")}, key=str.casefold)
    _FAITH_NAMES[path] = (stamp, names)
    return list(names)


def _entries_by_id(world_dir: str) -> Dict[str, Mapping[str, Any]]:
    try:
        from .gazetteer import build_gazetteer_index
        return {row["id"]: row for row in build_gazetteer_index(world_dir).get("entries") or []}
    except Exception:  # noqa: BLE001 - a world without a gazetteer still lists its lore
        return {}


def _excerpt(text: str, limit: int = 280) -> str:
    """The first paragraph of a page, front matter, headings and secrets left out."""
    text = re.sub(r"^---\n.*?\n---\n", "", without_secrets(text), flags=re.S)
    body = [part.strip() for part in text.split("\n\n")
            if part.strip() and not part.lstrip().startswith("#")]
    first = " ".join(body[0].split()) if body else ""
    first = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", first)
    first = re.sub(r"\[\[([^\]]+)\]\]", r"\1", first)
    first = re.sub(r"[*_`>]", "", first)
    return first[:limit] + ("…" if len(first) > limit else "")


def _note_title(slug: str, text: str) -> str:
    first = re.match(r"^\s*#{1,6}\s+([^\n]+)", str(text or ""))
    if first:
        return first[1].strip()
    return str(slug).replace("_", " ").replace("-", " ").strip().capitalize() or "Untitled note"


def _scope_view(scope: Optional[Mapping[str, Any]], pins: int,
                known: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """The scope as a reader sees it: named, with the world's current names."""
    if scope and scope.get("world"):
        return {"kind": "world", "label": "The whole world", "entries": []}
    if scope and scope.get("entries"):
        rows = []
        for row in scope["entries"]:
            entry = known.get(row["id"])
            rows.append({"id": row["id"], "name": str((entry or {}).get("name") or row.get("name") or row["id"]),
                         "kind": row["id"].split(":", 1)[0],
                         "kind_label": str((entry or {}).get("kind_label") or ""),
                         **({} if entry or not known else {"missing": True})})
        names = [row["name"] for row in rows]
        label = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        return {"kind": "entries", "label": label, "entries": rows}
    if pins:
        return {"kind": "map", "label": f"{pins} place{'' if pins == 1 else 's'} on the map", "entries": []}
    return {"kind": "none", "label": "Not placed yet", "entries": []}


#: The most pictures one page shows in its gallery.
MAX_PICTURES = 12


def _picture_figures(row: Mapping[str, Any], label: Any) -> List[Dict[str, Any]]:
    """A page's pictures as dossier figures, captioned ``label``."""
    return [{"kind": "picture", "path": path, "label": label} for path in row.get("pictures") or []]


def _imported_rows(world_dir: str) -> Iterable[Dict[str, Any]]:
    from . import lore_import as li
    from .lore_merges import for_batch
    for batch in li.list_batches(world_dir)["batches"]:
        if batch.get("trash") or batch.get("error"):
            continue
        try:
            folder = li.batch_folder(world_dir, batch["id"])
            report = li.report_at(folder)
            locations = li.locations_at(folder, report)
            merges = for_batch(world_dir, batch["id"])
            files = li.attachment_list(folder, report)
        except (OSError, ValueError, KeyError):
            continue
        # The pictures each page embeds or was given: its gallery; and the
        # other files it carries, to download from its page.
        pictures: Dict[str, List[str]] = {}
        others: Dict[str, List[Dict[str, Any]]] = {}
        for row in files:
            if row["kind"] == "image" and row["exists"]:
                for page_id in row["pages"]:
                    pictures.setdefault(page_id, []).append(row["path"])
            elif row["exists"]:
                for page_id in row["pages"]:
                    others.setdefault(page_id, []).append({"name": row["name"], "path": row["path"],
                                                           "bytes": row["bytes"]})
        selected = set(report.get("selected") or [])
        for page in report["pages"]:
            if page.get("id") not in selected or page.get("merged_into"):
                continue
            try:
                text = (folder / page["file"]).read_text("utf-8")
            except (OSError, KeyError, TypeError):
                text = ""
            category = str(page.get("entity_type") or "note")
            pins = len(li.pins(locations, page["id"]))
            merged = merges.get(page["id"])
            yield {
                "id": f"lore:{batch['id']}:{page['id']}",
                "source": "imported",
                "title": str(page.get("title") or "Untitled page"),
                "aliases": list(page.get("aliases") or []),
                "category": category,
                "category_label": category_label(category),
                "saved_scope": page.get("scope"),
                "pins": pins,
                "batch": batch["id"],
                "batch_title": str(batch.get("title") or ""),
                "revision": batch.get("revision"),
                "page": page["id"],
                "path": f"{li.ACTIVE}/{batch['id']}/{page['file']}",
                # Its tags live in its own front matter (:func:`front_tags`).
                "fields": {key: value for key, value in (page.get("fields") or {}).items()
                           if str(key).casefold() not in ("tags", "tag")} if category != "note" else {},
                "tags": front_tags(text),
                "saved_parent": page.get("parent"),
                "players": page.get("players") is True,
                "secrets": len(split_secrets(text)[1]),
                "pictures": pictures.get(page["id"], [])[:MAX_PICTURES],
                "files": others.get(page["id"], []),
                "excerpt": _excerpt(text),
                "text": text,
                **({"is": {"id": merged.get("entity"), "name": merged.get("name"),
                           "kind_label": merged.get("kind_label")}} if merged else {}),
            }


def _written_rows(world_dir: str) -> Iterable[Dict[str, Any]]:
    from .lore_override import get_lore_overrides
    try:
        overrides = get_lore_overrides(world_dir)
    except Exception:  # noqa: BLE001 - an unreadable canon file is reported where it is edited
        return
    from .lore_attachments import listing
    meta = clean_note_meta(overrides.get("note_meta"))
    for slug, text in (overrides.get("notes") or {}).items():
        text = str(text or "")
        if not text.strip():
            continue
        row = meta.get(str(slug)) or {}
        # The files attached to it (world/lore_attachments.py): its pictures
        # make its gallery, as an imported page's do.
        try:
            attached = listing(world_dir, str(slug))
        except (OSError, ValueError):
            attached = {"files": [], "revision": ""}
        category = row.get("category", "note")
        yield {
            "id": f"lore:note:{slug}",
            "source": "written",
            "title": _note_title(slug, text),
            "aliases": [],
            "category": category,
            "category_label": category_label(category),
            "saved_scope": row.get("scope"),
            "pins": 0,
            "slug": str(slug),
            "path": "codex/_generated/Author_Notes.md",
            "fields": dict(row.get("fields") or {}),
            "tags": list(row.get("tags") or []),
            "saved_parent": row.get("parent"),
            "players": row.get("players") is True,
            "secrets": len(split_secrets(text)[1]),
            "attachments": attached["files"],
            "attachments_revision": attached["revision"],
            "pictures": [item["path"] for item in attached["files"] if item["kind"] == "image"][:MAX_PICTURES],
            "files": [{"name": item["name"], "path": item["path"], "bytes": item["bytes"]}
                      for item in attached["files"] if item["kind"] != "image"],
            "excerpt": _excerpt(re.sub(r"^\s*#{1,6}\s+[^\n]*\n?", "", text, count=1)),
            "text": text,
            **({"structured": row["structured"]} if row.get("structured") else {}),
        }


def catalog(world_dir: str, *, text: bool = False) -> Dict[str, Any]:
    """Every piece of the author's own lore, filed by category, with its scope.

    Imported pages (not in trash, not merged into another record) and the
    notes written in the Lore editor. ``text`` keeps each page's whole text,
    for the vault and the gazetteer; the Compendium needs only the excerpt.
    """
    from .lore_templates import kind_fields
    rows = [*_imported_rows(world_dir), *_written_rows(world_dir)]
    # The gazetteer is read only when some entry names the world's entries:
    # a world with no scoped lore (every freshly generated one) never pays for it.
    known = (_entries_by_id(world_dir)
             if any((row.get("saved_scope") or {}).get("entries") for row in rows) else {})
    for row in rows:
        row["scope"] = _scope_view(row.get("saved_scope"), row.get("pins", 0), known)
    order = {key: index for index, key in enumerate(CATEGORIES)}
    rows.sort(key=lambda row: (order.get(row["category"], 99), row["title"].casefold()))
    _page_tree(rows)
    _rebuild_changes(world_dir, rows)
    if not text:
        for row in rows:
            row.pop("text", None)
    counts: Dict[str, int] = {}
    tags: Dict[str, List[Any]] = {}
    for row in rows:
        counts[row["category"]] = counts.get(row["category"], 0) + 1
        for tag in row.get("tags") or []:
            tags.setdefault(tag.casefold(), [tag, 0])[1] += 1
    return {
        "entries": rows,
        # Every tag in use and how many pages carry it, A to Z.
        "tags": [{"tag": tag, "count": count} for _key, (tag, count) in sorted(tags.items())],
        "categories": [{"id": key, "label": CATEGORY_LABELS[key], "plural": CATEGORY_PLURALS[key],
                        "count": counts.get(key, 0)} for key in CATEGORIES],
        # The infobox fields each kind of page is written with.
        "kind_fields": {key: kind_fields(key) for key in CATEGORIES if kind_fields(key)},
        # The world's own answers a field offers, beside the author's words.
        "kind_choices": {"character": {"Faith": world_faith_names(world_dir)}},
        "scope_kinds": sorted(SCOPE_KINDS),
    }


#: A page's links: ``[[Title]]``, ``[[folder/Title|shown]]``, ``[[Title#part]]``.
_PAGE_LINK = re.compile(r"\[\[([^\]|#]+)")
#: The most changes one page lists.
MAX_PAGE_CHANGES = 12


def _rebuild_changes(world_dir: str, rows: List[Dict[str, Any]]) -> None:
    """Each page's ``changed``: the places it applies to or links to that
    the last rebuild renamed, moved a long way, gave to another realm or did
    not find (world/rebuild_follow.py ``lore_changes``). A link the rebuild
    followed to the new name is read by either name."""
    from .rebuild_follow import dismissed_lore_changes, read_lore_changes
    changes = read_lore_changes(world_dir)
    if not changes:
        return
    # A page whose author put the note away keeps it away until the next rebuild.
    dismissed = dismissed_lore_changes(world_dir)
    by_id: Dict[str, Dict[str, Any]] = {}
    by_name: Dict[str, Dict[str, Any]] = {}
    for change in changes:
        for key in (change.get("id"), change.get("was_id")):
            if key:
                by_id.setdefault(str(key), change)
        for name in (change.get("name"), change.get("was_name")):
            if name:
                by_name.setdefault(str(name).casefold(), change)
    for row in rows:
        if row["id"] in dismissed:
            continue
        found: Dict[str, Dict[str, Any]] = {}
        for entry in (row.get("saved_scope") or {}).get("entries") or []:
            change = by_id.get(str(entry.get("id")))
            if change:
                found.setdefault(change["was_id"], change)
        for match in _PAGE_LINK.finditer(row.get("text") or ""):
            title = re.sub(r"\.md$", "", match[1].strip().rsplit("/", 1)[-1], flags=re.I)
            change = by_name.get(title.casefold())
            if change:
                found.setdefault(change["was_id"], change)
        if found:
            row["changed"] = list(found.values())[:MAX_PAGE_CHANGES]


def change_sentence(change: Mapping[str, Any]) -> str:
    """What the rebuild did to one place, said as a reader says it."""
    from .ui_text import Joined, Text
    was, name = change.get("was_name") or "", change.get("name") or change.get("was_name") or ""
    said = []
    for kind in change.get("changes") or []:
        if kind == "gone":
            said.append(Text("{was} is not in the rebuilt world", was=was))
        elif kind == "renamed":
            said.append(Text("{was} is now called {name}", was=was, name=name))
        elif kind == "moved":
            said.append(Text("{name} moved {km} km", name=name, km=change.get("km", "")))
        elif kind == "owner":
            said.append(Text("{name} now belongs to {owner}, not {was}", name=name,
                             owner=change.get("owner_now", ""), was=change.get("owner_was", "")))
    return Joined(said, "; ")


def _page_tree(rows: List[Dict[str, Any]]) -> None:
    """Each page's parent, ancestors and children, as LegendKeeper's and
    World Anvil's page trees nest them. A parent that is gone (trashed,
    merged, deleted) or that would make a loop leaves the page at the top;
    the saved choice is kept, so it comes back with the page."""
    by_id = {row["id"]: row for row in rows}
    for row in rows:
        row["parent"] = None
        row["ancestors"] = []
        row["children"] = []
    for row in rows:
        chain: List[Dict[str, Any]] = []
        seen = {row["id"]}
        at = by_id.get(row.get("saved_parent") or "")
        while at is not None and at["id"] not in seen and len(chain) < 12:
            chain.append(at)
            seen.add(at["id"])
            at = by_id.get(at.get("saved_parent") or "")
        if at is not None:
            # A loop: the page stays at the top until the author breaks it.
            chain = []
        if chain:
            row["parent"] = chain[0]["id"]
            row["ancestors"] = [{"id": item["id"], "title": item["title"]} for item in reversed(chain)]
    for row in rows:
        if row["parent"]:
            by_id[row["parent"]]["children"].append({"id": row["id"], "title": row["title"],
                                                     "category_label": row["category_label"]})
    for row in rows:
        row["children"].sort(key=lambda item: item["title"].casefold())


#: How many of the places a page names it offers to file it under.
MAX_SUGGESTED = 8


def with_suggested_scopes(world_dir: str, result: Dict[str, Any]) -> Dict[str, Any]:
    """A catalog read with ``text=True``, its unfiled entries given the
    world's places their text names, and every page's text then dropped.

    A page imported or written without a scope ("applies to nothing yet")
    that names Nattoheimr and Taiwaka is most likely about them; the
    Compendium offers to file it there in one click. Only names that are
    one entry's alone are offered, longest first, so "Hold of Mearhawald"
    is not also read as "Mearhawald".
    """
    unfiled = [row for row in result["entries"] if row["scope"]["kind"] in ("none", "map")
               and str(row.get("text") or "").strip()]
    if unfiled:
        owners: Dict[str, set] = {}
        names: Dict[str, Mapping[str, Any]] = {}
        for entry in _entries_by_id(world_dir).values():
            name = " ".join(str(entry.get("name") or "").split())
            if entry.get("kind") not in SCOPE_KINDS or len(name) < 3:
                continue
            owners.setdefault(name.casefold(), set()).add(entry["id"])
            names[name.casefold()] = entry
        unique = {key: entry for key, entry in names.items() if len(owners[key]) == 1}
        if unique:
            spellings = sorted(unique, key=lambda key: (-len(key), key))
            pattern = re.compile(r"(?<![\w'’])(?:" + "|".join(re.escape(key) for key in spellings)
                                 + r")(?![\w'’])", re.I)
            for row in unfiled:
                body = re.sub(r"^---\n.*?\n---\n", "", row["text"], flags=re.S)
                body = re.sub(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]", r"\1", body)
                found: Dict[str, Dict[str, Any]] = {}
                for match in pattern.finditer(body):
                    entry = unique.get(match[0].casefold())
                    if entry and entry["id"] not in found:
                        found[entry["id"]] = {"id": entry["id"], "name": entry["name"],
                                              "kind_label": str(entry.get("kind_label") or "")}
                    if len(found) >= MAX_SUGGESTED:
                        break
                if found:
                    row["suggested_scope"] = list(found.values())
    for row in result["entries"]:
        row.pop("text", None)
    return result


def applies_to(rows: Iterable[Mapping[str, Any]], entity_id: str) -> List[Mapping[str, Any]]:
    """The entries of a catalog that apply to one gazetteer entry.

    ``world:world`` answers with the lore of the whole world.
    """
    out = []
    for row in rows:
        scope = row.get("scope") or {}
        if entity_id == "world:world":
            if scope.get("kind") == "world":
                out.append(row)
        elif any(entry.get("id") == entity_id for entry in scope.get("entries") or []):
            out.append(row)
    return out


# ---------------------------------------------------------------------------
# The gazetteer: search rows and a dossier per entry
# ---------------------------------------------------------------------------

GAZETTEER_KIND = "lore"
GAZETTEER_GROUP = "lore"


def gazetteer_rows(world_dir: str) -> List[Dict[str, Any]]:
    """Search rows for the gazetteer, shaped like its own entries."""
    from .lore_structured import search_terms as structured_search_terms
    rows = []
    for row in catalog(world_dir)["entries"]:
        extra = structured_search_terms(row.get("structured"))
        rows.append({
            "id": row["id"], "kind": GAZETTEER_KIND, "kind_label": row["category_label"],
            "group": GAZETTEER_GROUP, "name": row["title"],
            "subtitle": f"{row['category_label']} · {row['scope']['label']}",
            "lat": None, "lon": None, "page": row.get("path"),
            "search": " ".join([row["title"], row["category_label"], row["scope"]["label"],
                                row.get("excerpt") or "", extra,
                                *row.get("aliases", []), *(f"#{tag}" for tag in row.get("tags") or [])]).casefold(),
            "tags": list(row.get("tags") or []),
            "rank": 1,
        })
    return rows


def with_lore(index: Mapping[str, Any], world_dir: str, *, across_rings: bool = False) -> Dict[str, Any]:
    """A gazetteer index with the author's lore added to its entries.

    Only the gazetteer's own route shows it. The cached index every other
    reader shares -- the player vault, the interactive map, KML, rebuild
    follow-up -- stays the world's named things alone, so the author's lore
    never reaches a player-safe export by way of it.
    """
    rows = gazetteer_rows(world_dir)
    if across_rings and index.get("ring_system"):
        from .ring_system import cross_ring_records
        for ring, directory in cross_ring_records(world_dir):
            rid = str(ring["id"])
            name = str(ring.get("name") or rid)
            for row in gazetteer_rows(directory):
                rows.append({**row, "id": f"ring:{rid}:{row['id']}", "ring_id": rid,
                             "ring_name": name, "search": f"{row['search']} {name.casefold()}"})
    if not rows:
        return dict(index)
    out = dict(index)
    out["entries"] = [*index.get("entries", []), *rows]
    out["kinds"] = [*index.get("kinds", []),
                    {"id": GAZETTEER_KIND, "label": "Your lore", "group": GAZETTEER_GROUP,
                     "group_label": "Your lore", "count": len(rows)}]
    out["groups"] = [*index.get("groups", []), {"id": GAZETTEER_GROUP, "label": "Your lore"}]
    return out


def _find(world_dir: str, entry_id: str) -> Mapping[str, Any]:
    for row in catalog(world_dir, text=True)["entries"]:
        if row["id"] == entry_id:
            return row
    raise KeyError("That lore entry is not in this world")


def dossier(world_dir: str, entry_id: str) -> Dict[str, Any]:
    """A gazetteer dossier for one entry of the author's lore."""
    from .gazetteer import AUTHORED, STATUS_LABELS, _fact, _section
    from .ui_text import Text
    row = _find(world_dir, entry_id)
    scope = row["scope"]
    subtitle = f"{row['category_label']} · applies to {scope['label'].lower() if scope['kind'] == 'world' else scope['label']}"
    public, secrets = split_secrets(row.get("text") or "")
    body = re.sub(r"^---\n.*?\n---\n", "", public, flags=re.S)
    body = re.sub(r"^\s*#{1,6}\s+[^\n]*\n?", "", body, count=1)
    paragraphs = [" ".join(part.split()) for part in body.split("\n\n")
                  if part.strip() and not part.lstrip().startswith("#")][:6]
    facts = [_fact("Category", row["category_label"], AUTHORED),
             _fact("Applies to", scope["label"], AUTHORED)]
    if row.get("aliases"):
        facts.append(_fact("Also called", ", ".join(row["aliases"]), AUTHORED))
    if row.get("tags"):
        facts.append(_fact(Text("Tags"), " ".join(f"#{tag}" for tag in row["tags"]), AUTHORED))
        try:
            from .author_tags import by_name
            row["tag_details"] = by_name(world_dir, row["tags"])
        except Exception:  # noqa: BLE001 - a damaged tag file must not hide the lore
            pass
    # The kind's own fields first, in its order, then the author's others.
    from .lore_templates import kind_fields
    fields = dict(row.get("fields") or {})
    for key in kind_fields(row["category"]):
        if fields.get(key):
            facts.append(_fact(Text(key), str(fields.pop(key)), AUTHORED))
    for key, value in fields.items():
        facts.append(_fact(str(key), str(value), AUTHORED))
    if row.get("is"):
        facts.append(_fact("In the world", f"{row['is'].get('name')} ({row['is'].get('kind_label')})", AUTHORED))
    if row.get("ancestors"):
        facts.append(_fact(Text("Under"), row["ancestors"][-1]["title"], AUTHORED))
    related = []
    if scope["kind"] == "world":
        related.append({"id": "world:world", "name": "The whole world", "kind": "world", "relation": "applies to"})
    for entry in scope["entries"]:
        if not entry.get("missing"):
            related.append({"id": entry["id"], "name": entry["name"], "kind": entry["kind"],
                            "relation": "applies to"})
    if row.get("is") and row["is"].get("id"):
        related.append({"id": row["is"]["id"], "name": row["is"].get("name"), "kind": row["is"]["id"].split(":")[0],
                        "relation": "is this in the world"})
    if row.get("ancestors"):
        parent = row["ancestors"][-1]
        related.append({"id": parent["id"], "name": parent["title"], "kind": GAZETTEER_KIND,
                        "relation": Text("is under it")})
    # Resolve [[Target]] wiki links written inside the page into Connected chips.
    raw_links = [re.sub(r"\.md$", "", m.group(1).strip().rsplit("/", 1)[-1], flags=re.I)
                 for m in _PAGE_LINK.finditer(public)]
    if raw_links:
        seen_related = {item["id"] for item in related if item.get("id")}
        by_name = {str(item.get("name") or "").casefold(): item for item in _entries_by_id(world_dir).values()
                   if item.get("name") and item.get("id")}
        for target_name in raw_links:
            match = by_name.get(target_name.casefold())
            if match and match["id"] != row["id"] and match["id"] not in seen_related:
                seen_related.add(match["id"])
                related.append({"id": match["id"], "name": match["name"], "kind": match.get("kind") or "place",
                                "relation": Text("linked from this page")})
    label = "Imported note" if row["source"] == "imported" else "Your note"
    if row.get("players"):
        facts.append(_fact(Text("Players"), Text("Shared with players, without its secrets"), AUTHORED))
    # The facts alone come first, so the page shows them as its infobox
    # (web/gazetteer.js infoboxSection) beside its words.
    sections = [_section("lore-infobox", Text("At a glance"), facts, status=AUTHORED),
                _section("lore-text", "In your words", paragraphs=paragraphs, status=AUTHORED),
                # Kept apart, so a reader can tell at a glance what a player
                # never sees.
                _section("secrets", Text("Secrets: only you see these"), paragraphs=secrets[:12], status=AUTHORED)]
    # A faith or a war the author wrote has a timeline, other pages that
    # name it and chapters it appears in, as any place in the world does.
    from .gazetteer import _World, _books_section, _campaigns_section, _chronicle_section, _mentioned_section
    world = _World(world_dir)
    entry = {"id": row["id"], "name": row["title"], "kind": GAZETTEER_KIND, "related": related}
    sections += [_chronicle_section(world, entry), _mentioned_section(world, entry, []),
                 _books_section(world, entry), _campaigns_section(world, entry)]
    from .lore_structured import dossier_payload
    structured_view = dossier_payload(row.get("structured"))
    return {
        "schema_version": 1, "id": row["id"], "kind": GAZETTEER_KIND, "kind_label": row["category_label"],
        "group": GAZETTEER_GROUP, "name": row["title"], "subtitle": subtitle, "location": None,
        "pronunciation": None,
        "sections": [section for section in sections if section],
        **({"structured": structured_view} if structured_view else {}),
        "seasons": [], "senses": {}, "neighbours": [], "landmarks": [], "related": related,
        "pages": [{"path": row["path"], "title": row["title"], "label": label}] if row.get("path") else [],
        "figures": _picture_figures(row, row["title"]), "lexicon": [],
        "tags": list(row.get("tag_details") or []),
        # Its other files (a PDF of the house rules, a letter), to download.
        "attachments": list(row.get("files") or []),
        "caveats": ["Written or imported by you. Change its category or what it applies to from Your lore in the Compendium."],
        "statuses": STATUS_LABELS,
        # The page tree: the pages above it, for the breadcrumbs, and the
        # pages under it (web/gazetteer.js).
        "ancestors": [{"id": item["id"], "name": item["title"]} for item in row.get("ancestors") or []],
        # What the last rebuild changed under it, each with the page it has now.
        "rebuild_changes": [{"id": change.get("id"), "name": change.get("name") or change.get("was_name"),
                             "text": change_sentence(change)} for change in row.get("changed") or []],
        "children": [{"id": item["id"], "name": item["title"], "kind_label": item["category_label"]}
                     for item in row.get("children") or []],
        "edit": {"lore": row["id"], **({"structured": structured_view["kind"]} if structured_view else {})},
        "brief_markdown": "\n\n".join([f"# {row['title']}", f"*{subtitle}*", *paragraphs]),
    }


def scoped_section(world_dir: str, entity_id: str,
                   entries: Optional[List[Mapping[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """"Lore that applies here" on a gazetteer dossier, or None.

    ``entries`` is a catalog already read, for the bulk builders that make a
    dossier of every entry in the world.
    """
    from .gazetteer import AUTHORED, _section
    try:
        rows = applies_to(entries if entries is not None else catalog(world_dir)["entries"], entity_id)
    except Exception:  # noqa: BLE001 - lore that cannot be read must not cost the dossier
        return None
    if not rows:
        return None
    items = [{"kind": "lore", "title": f"{row['title']} ({row['category_label'].lower()})",
              "text": row.get("excerpt") or "", "id": row["id"]} for row in rows]
    title = "Lore of the whole world" if entity_id == "world:world" else "Your lore that applies here"
    section = _section("lore", title, items=items, status=AUTHORED)
    section["entries"] = [{"id": row["id"], "name": row["title"], "category": row["category_label"]} for row in rows]
    return section


# ---------------------------------------------------------------------------
# The Obsidian vault: an index page, and the world-wide lore on the Overview
# ---------------------------------------------------------------------------

VAULT_INDEX = "Your_Lore.md"
_OVERVIEW_START = "<!-- cartovox:your-lore -->"
_OVERVIEW_END = "<!-- /cartovox:your-lore -->"


def _vault_link(row: Mapping[str, Any]) -> str:
    if row["source"] == "imported":
        stem = os.path.splitext(os.path.basename(str(row["path"])))[0]
        return f"[[{stem}|{row['title']}]]"
    return f"[[Author_Notes#{row['title']}|{row['title']}]]"


def write_vault_index(world_dir: str) -> bool:
    """``codex/_generated/Your_Lore.md`` and the Overview's world-wide section.

    Written after the generated pages (and again when the vault is packed,
    because a category or scope changed in the Compendium does not rebuild the
    world). A world with no lore of the author's gets neither, so a freshly
    generated world's vault is exactly what it was.
    """
    generated = os.path.join(world_dir, "codex", "_generated")
    if not os.path.isdir(generated):
        return False
    try:
        rows = catalog(world_dir)["entries"]
    except Exception:  # noqa: BLE001 - the vault is still worth having without the index
        rows = []
    index_path = os.path.join(generated, VAULT_INDEX)
    overview_path = os.path.join(generated, "Overview.md")
    written = ""
    if os.path.isfile(overview_path):
        with open(overview_path, encoding="utf-8") as handle:
            written = handle.read()
    # The block is always appended as "\n\n" + block, so cutting there gives
    # back the page exactly as the generator wrote it.
    overview = written.split("\n\n" + _OVERVIEW_START, 1)[0]
    if not rows:
        if os.path.isfile(index_path):
            os.remove(index_path)
        if overview != written:
            with open(overview_path, "w", encoding="utf-8") as handle:
                handle.write(overview)
        return False
    # Obsidian reads a page's tags from its properties: the index carries
    # every tag the author's pages do, so its tag pane finds them here.
    tagged = sorted({tag for row in rows for tag in row.get("tags") or []}, key=str.casefold)
    from .codex import properties_lines
    lines = [*properties_lines({"tags": ["cartovox/lore", *tagged]}), "", "# Your lore", "",
             "> Everything you imported or wrote, filed by what it is and what it applies to.", ""]
    for key in CATEGORIES:
        group = [row for row in rows if row["category"] == key]
        if not group:
            continue
        lines += [f"## {CATEGORY_PLURALS[key]}", ""]
        for row in group:
            scope = row["scope"]
            where = ("the whole world" if scope["kind"] == "world"
                     else ", ".join(f"[[{entry['name']}]]" for entry in scope["entries"])
                     if scope["kind"] == "entries" else scope["label"].lower())
            lines.append(f"- {_vault_link(row)} — applies to {where}"
                         + "".join(f" #{tag}" for tag in row.get("tags") or [])
                         + (f". {row['excerpt']}" if row.get("excerpt") else ""))
        lines.append("")
    if tagged:
        lines += ["## By tag", ""]
        for tag in tagged:
            pages = [_vault_link(row) for row in rows
                     if tag.casefold() in {item.casefold() for item in row.get("tags") or []}]
            lines.append(f"- #{tag}: " + ", ".join(pages))
        lines.append("")
    with open(index_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
    world_wide = [row for row in rows if row["scope"]["kind"] == "world"]
    if overview:
        block = [_OVERVIEW_START, "## Your lore", "",
                 f"- **[[Your_Lore]]**: {len(rows)} entr{'y' if len(rows) == 1 else 'ies'} of your own, by category."]
        if world_wide:
            block += ["", "### Across the whole world", ""]
            block += [f"- {_vault_link(row)} — {row['category_label'].lower()}" for row in world_wide]
        block.append(_OVERVIEW_END)
        with open(overview_path, "w", encoding="utf-8") as handle:
            handle.write(overview + "\n\n" + "\n".join(block) + "\n")
    # A realm called Aux is filed as "Aux (realm)" (world/codex.py).
    from .codex import relink, renamed_pages
    relink([path for path in (index_path, overview_path) if os.path.isfile(path)],
           renamed_pages(generated))
    return True

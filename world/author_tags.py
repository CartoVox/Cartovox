"""Author-made tags for everything a world names.

A tag is the author's own word: a name, a colour and a short explanation.
Any named thing can carry it -- a realm, a culture, a faith, a species, a
place, a character, a lore page including a magic system or a pantheon, or
a scene of the manuscript. The tags themselves and the tags on those things
live in ``codex/tags.json``, an author overlay like the culture tree and the
roll tables: reading a world never writes it, and a world nobody has tagged
stays byte-identical.

Pages of the author's lore keep their tags in their own place, where they
always were: a written note's tags in ``lore_overrides.json`` (``note_meta``)
and an imported page's in its front matter (``world/lore_scope.py``). Those
tags appear here as if they had been made in this file. The first time the
author edits a tag the merged definitions are written, so the magic-system
tags of older worlds become ordinary author tags without rewriting any
saved file.

The tags on everything else are stored here, keyed by the id the rest of the
app already uses: a gazetteer id ("realms:C1", "religions:r2") or a scene's
"scene:<book>:<chapter>:<scene>".
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from .manifest import atomic_write_json, read_json
from .ui_text import Text

FILE = os.path.join("codex", "tags.json")
SCHEMA_VERSION = 1
MAX_TAGS = 400
MAX_NAME = 60
MAX_EXPLANATION = 280
MAX_ASSIGNMENTS = 4000
MAX_TAGS_PER_TARGET = 24
MAX_TARGET = 200
_TAG_ID = re.compile(r"tag_[a-z0-9]{8,24}\Z")
_CONTROLS = re.compile(r"[\x00-\x1f\x7f]")
#: Colours a tag gets until the author picks one, by its name, so the same
#: word is the same colour in every window and every world.
PALETTE = ("#c8743a", "#4f8fba", "#7a9e57", "#b6608f", "#caa54a",
           "#6d7fc4", "#b96b5b", "#4f9e91", "#9b7bb8", "#7f8f4f")

_LOCK = threading.RLock()


class Conflict(ValueError):
    """A save made from tags another window has changed since."""


def _empty() -> Dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "revision": 0,
            "tags": [], "assignments": {}}


def _name(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value or "").replace("#", " ")).strip()
    text = _CONTROLS.sub("", text)[:MAX_NAME].strip()
    if not text or not any(ch.isalpha() for ch in text):
        raise ValueError(Text("A tag needs a name of letters or numbers."))
    return text


def _explanation(value: Any) -> str:
    return _CONTROLS.sub("", re.sub(r"\s+", " ", str(value or ""))).strip()[:MAX_EXPLANATION]


def _colour(value: Any, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        digest = hashlib.sha1(name.casefold().encode("utf-8")).digest()
        return PALETTE[digest[0] % len(PALETTE)]
    match = re.fullmatch(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", text)
    if not match:
        raise ValueError(Text("Choose a tag colour as #rrggbb."))
    digits = match.group(1).lower()
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    return f"#{digits}"


def tag_id(name: str) -> str:
    """The stable id of a tag name: the same word keeps the same id."""
    return "tag_" + hashlib.sha1(name.casefold().encode("utf-8")).hexdigest()[:12]


def _target(value: Any) -> str:
    text = str(value or "").strip()
    if not text or len(text) > MAX_TARGET or _CONTROLS.search(text):
        raise ValueError(Text("That is not a name a tag can be put on."))
    local = text
    if text.startswith("ring:"):
        member, _, local = text.removeprefix("ring:").partition(":")
        if not member:
            raise ValueError(Text("That is not a name a tag can be put on."))
    kind, separator, name = local.partition(":")
    from .gazetteer import KINDS
    allowed = {row[0] for row in KINDS} | {"lore", "scene"}
    if kind not in allowed or not separator or not name:
        raise ValueError(Text("That is not a name a tag can be put on."))
    return text


def _definition(row: Mapping[str, Any]) -> Optional[Dict[str, str]]:
    try:
        name = _name(row.get("name"))
    except ValueError:
        return None
    ident = str(row.get("id") or "")
    if not _TAG_ID.fullmatch(ident) or ident != tag_id(name):
        ident = tag_id(name)
    return {"id": ident, "name": name, "colour": _colour(row.get("colour"), name),
            "explanation": _explanation(row.get("explanation"))}


def _default(name: str) -> Dict[str, str]:
    return {"id": tag_id(name), "name": name, "colour": _colour("", name), "explanation": ""}


def _by_id(rows: Iterable[Mapping[str, Any]]) -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {}
    for row in rows:
        kept = _definition(row)
        if kept:
            out.setdefault(kept["id"], kept)
    return out


def _read_file(world_dir: str) -> Dict[str, Any]:
    raw = read_json(os.path.join(world_dir, FILE), None)
    if not isinstance(raw, Mapping):
        return _empty()
    tags = _by_id(row for row in (raw.get("tags") or []) if isinstance(row, Mapping))
    known = set(tags)
    assignments: Dict[str, List[str]] = {}
    saved = raw.get("assignments")
    if isinstance(saved, Mapping):
        for key, values in list(saved.items())[:MAX_ASSIGNMENTS]:
            try:
                target = _target(key)
            except ValueError:
                continue
            kept: List[str] = []
            for value in values if isinstance(values, (list, tuple)) else ():
                ident = str(value or "")
                if ident in known and ident not in kept:
                    kept.append(ident)
                if len(kept) == MAX_TAGS_PER_TARGET:
                    break
            if kept:
                assignments[target] = kept
    revision = raw.get("revision")
    return {"schema_version": SCHEMA_VERSION,
            "revision": revision if isinstance(revision, int) and revision >= 0 else 0,
            "tags": sorted(tags.values(), key=lambda row: row["name"].casefold()),
            "assignments": assignments}


def tag_file(world_dir: str) -> str:
    """The catalogue used on this map, including a system-wide edit."""
    from .ring_system import RINGS_DIR, is_ring_system
    parent = os.path.dirname(os.path.normpath(world_dir))
    root = os.path.dirname(parent)
    if os.path.basename(parent) == RINGS_DIR and is_ring_system(root) and os.path.isfile(os.path.join(root, FILE)):
        return os.path.join(root, FILE)
    return os.path.join(world_dir, FILE)


def read(world_dir: str) -> Dict[str, Any]:
    """Return a system catalogue or one member's view of it, without writing."""
    from .ring_system import cross_ring_records, is_ring_system
    path = tag_file(world_dir)
    if path != os.path.join(world_dir, FILE):
        parent, member = os.path.split(os.path.normpath(world_dir))
        root = os.path.dirname(parent)
        stored = _read_file(root)
        prefix = f"ring:{member}:"
        stored["assignments"] = {key[len(prefix):]: values for key, values in stored["assignments"].items()
                                 if key.startswith(prefix)}
        return stored
    if not is_ring_system(world_dir) or os.path.isfile(os.path.join(world_dir, FILE)):
        return _read_file(world_dir)

    # Earlier studios saved each member's tags beside its own manuscript.
    # Qualify those targets at read time. The first system edit persists the
    # combined catalogue atomically and subsequent reads prefer that file.
    result = _empty()
    tags = {}
    for entry, folder in cross_ring_records(world_dir):
        old = _read_file(folder)
        for tag in old["tags"]:
            tags.setdefault(tag["id"], tag)
        for key, values in old["assignments"].items():
            target = key if key.startswith("ring:") else f"ring:{entry['id']}:{key}"
            held = result["assignments"].setdefault(target, [])
            held.extend(value for value in values if value not in held)
    result["tags"] = list(tags.values())
    return result


def _lore_rows(world_dir: str) -> List[Mapping[str, Any]]:
    """The author's lore rows, tags included, or none when it cannot be read."""
    try:
        from .lore_scope import catalog
        from .ring_system import cross_ring_records, is_ring_system
        if is_ring_system(world_dir):
            return [{**row, "id": f"ring:{member['id']}:{row['id']}"}
                    for member, folder in cross_ring_records(world_dir)
                    for row in catalog(folder)["entries"]]
        return catalog(world_dir)["entries"]
    except Exception:  # noqa: BLE001 - a damaged lore file must not hide the store
        return []


def _lore_definitions(rows: Iterable[Mapping[str, Any]]) -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {}
    for row in rows:
        for name in row.get("tags") or []:
            try:
                cleaned = _name(name)
            except ValueError:
                continue
            out.setdefault(tag_id(cleaned), _default(cleaned))
    return out


def definitions(world_dir: str, lore_rows: Optional[Iterable[Mapping[str, Any]]] = None) -> Dict[str, Dict[str, str]]:
    """Every tag an author can use: the stored ones and those their lore
    already carries. The stored definition wins, so a colour or explanation
    the author chose is never replaced by the default the name derives."""
    stored = read(world_dir)
    out = {row["id"]: row for row in stored["tags"]}
    for ident, row in _lore_definitions(_lore_rows(world_dir) if lore_rows is None else lore_rows).items():
        out.setdefault(ident, row)
    return out


def by_name(world_dir: str, names: Iterable[Any]) -> List[Dict[str, str]]:
    """Tag details for a list of names, using the stored definition when one
    exists and the name's own default otherwise. Used for lore pages, whose
    tags stay in their own files."""
    defined = {row["name"].casefold(): row for row in definitions(world_dir).values()}
    out: List[Dict[str, str]] = []
    for value in names or ():
        try:
            name = _name(value)
        except ValueError:
            continue
        row = defined.get(name.casefold()) or _default(name)
        if row not in out:
            out.append(dict(row))
    return out


def tags_for(world_dir: str, target: str) -> List[Dict[str, str]]:
    """The tags one stored target carries (a gazetteer id or a scene)."""
    stored = read(world_dir)
    wanted = set(stored["assignments"].get(str(target)) or ())
    return [dict(row) for row in stored["tags"] if row["id"] in wanted]


def attach(world_dir: str, entries: Iterable[Dict[str, Any]], *, search_field: str = "search") -> None:
    """Put each stored tag on its gazetteer entry, as names search reads."""
    stored = read(world_dir)
    names = {row["id"]: row["name"] for row in stored["tags"]}
    for entry in entries:
        wanted = stored["assignments"].get(str(entry.get("id"))) or ()
        tags = [names[ident] for ident in wanted if ident in names]
        if tags:
            entry["tags"] = list(dict.fromkeys([*(entry.get("tags") or []), *tags]))
            entry[search_field] = (str(entry.get(search_field) or "") + " " + " ".join(
                f"#{name}" for name in tags)).strip()


def _scene_use(world_dir: str, target: str) -> Optional[Dict[str, Any]]:
    from .manuscript.base import MANIFEST_NAME, NOVELS_DIR
    from .manuscript.storage import _load_manifest
    parts = target.split(":")
    if len(parts) != 4 or any(not part or part in (".", "..") or "/" in part or "\\" in part
                              for part in parts[1:]):
        return None
    _scene, book, chapter, scene = parts
    folder = os.path.join(world_dir, NOVELS_DIR, book)
    if not os.path.isfile(os.path.join(folder, MANIFEST_NAME)):
        return None
    try:
        manifest = _load_manifest(folder)
    except Exception:  # noqa: BLE001 - a damaged book must not hide the tags
        return None
    row = next((item for item in manifest.get("chapters") or []
                if str(item.get("file")) == chapter), None)
    if not row:
        return None
    meta = next((item for item in row.get("scenes") or []
                 if isinstance(item, Mapping) and str(item.get("id")) == scene), {})
    title = str(meta.get("title") or "").strip()
    name = title or str(row.get("title") or chapter)
    return {"id": target, "name": name, "kind": "scene", "kind_label": "Manuscript scene",
            "group": "manuscript",
            "open": {"type": "chapter", "book": book, "chapter": chapter, "scene": scene}}


def catalog(world_dir: str) -> Dict[str, Any]:
    """Every tag with the things that carry it: the Tags page's one answer.

    Uses come from the gazetteer (realms, cultures, faiths, species, places,
    characters...), the author's lore (magic systems, pantheons and the rest)
    and tagged manuscript scenes. A tag shared by a magic system and a faith
    therefore lists both, which is how a magic type reaches the faith it is
    practised in.
    """
    stored = read(world_dir)
    lore_rows = _lore_rows(world_dir)
    definitions = {row["id"]: row for row in stored["tags"]}
    for ident, row in _lore_definitions(lore_rows).items():
        definitions.setdefault(ident, row)
    names = {row["name"].casefold(): row for row in definitions.values()}
    uses: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    def use(name: Any, item: Dict[str, Any]) -> None:
        try:
            cleaned = _name(name)
        except ValueError:
            return
        row = names.get(cleaned.casefold())
        if not row:
            return
        target = item.get("id")
        if not target or any(old.get("id") == target for old in uses[row["id"]]):
            return
        uses[row["id"]].append(item)

    try:
        from .gazetteer import build_gazetteer_index
        for entry in build_gazetteer_index(world_dir).get("entries") or []:
            for name in entry.get("tags") or []:
                use(name, {"id": entry.get("id"), "name": entry.get("name"),
                           "kind": entry.get("kind"), "kind_label": entry.get("kind_label"),
                           "group": entry.get("group"),
                           "open": {"type": "gazetteer", "id": entry.get("id")}})
    except Exception:  # noqa: BLE001 - the tag page still lists what it can
        pass

    for row in lore_rows:
        structured = row.get("structured") or {}
        kind = structured.get("kind") if isinstance(structured, Mapping) else None
        label = {"magic_system": "Magic system", "pantheon": "Pantheon",
                 "faction_chart": "Faction org chart"}.get(kind) or row.get("category_label")
        for name in row.get("tags") or []:
            use(name, {"id": row.get("id"), "name": row.get("title"), "kind": "lore",
                       "kind_label": label, "group": "lore",
                       "open": {"type": "gazetteer", "id": row.get("id")}})

    for target in stored["assignments"]:
        folder, local, member = world_dir, target, None
        if target.startswith("ring:"):
            member, _, local = target[5:].partition(":")
        if not local.startswith("scene:"):
            continue
        if member:
            from .ring_system import cross_ring_records
            folder = next((path for body, path in cross_ring_records(world_dir) if body["id"] == member), None)
            if not folder:
                continue
        scene = _scene_use(folder, local)
        if scene:
            if member:
                scene["id"] = target
                scene["open"]["ring_id"] = member
            for ident in stored["assignments"][target]:
                row = definitions.get(ident)
                if row and not any(old.get("id") == target for old in uses[row["id"]]):
                    uses[row["id"]].append(scene)

    order = {"magic_system": 0, "pantheon": 1, "religions": 2, "cultures": 3, "realms": 4,
             "species": 5, "cities": 6, "characters": 7, "lore": 8, "scene": 9}

    def rank(item: Mapping[str, Any]) -> Tuple[int, str, str]:
        kind = str(item.get("kind") or "")
        label = str(item.get("kind_label") or "")
        if kind == "lore" and label in ("Magic system", "Pantheon", "Faction org chart"):
            return (order["magic_system" if label == "Magic system" else "pantheon" if label == "Pantheon" else "lore"], label, str(item.get("name") or "").casefold())
        return (order.get(kind, 20), label, str(item.get("name") or "").casefold())

    rows = []
    for row in definitions.values():
        rows.append({**row, "count": len(uses[row["id"]]),
                     "uses": sorted(uses[row["id"]], key=rank)})
    rows.sort(key=lambda row: row["name"].casefold())
    answer = {"schema_version": SCHEMA_VERSION, "revision": stored["revision"], "tags": rows}
    from .ring_system import is_ring_system, ring_dir
    if is_ring_system(world_dir):
        answer["active_ring_id"] = os.path.basename(ring_dir(world_dir))
    return answer


def update(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    """Create, edit or delete a tag, or put tags on a target, from a revision.

    The first save also writes the definitions the author's lore already
    used, so old magic-system tags become author tags here without touching
    the files that held them.
    """
    with _LOCK:
        stored = read(world_dir)
        if command.get("revision") != stored["revision"]:
            raise Conflict(Text("The tags changed in another window; they have been read again."))
        lore_rows = _lore_rows(world_dir)
        definitions = {row["id"]: row for row in stored["tags"]}
        for ident, row in _lore_definitions(lore_rows).items():
            definitions.setdefault(ident, row)
        assignments = {key: list(value) for key, value in stored["assignments"].items()}
        action = str(command.get("action") or "")

        def find(value: Any) -> Optional[Dict[str, str]]:
            ident = str(value or "")
            row = definitions.get(ident)
            if row:
                return row
            for item in definitions.values():
                if item["name"].casefold() == ident.casefold():
                    return item
            return None

        if action == "create":
            name = _name(command.get("name"))
            if any(row["name"].casefold() == name.casefold() for row in definitions.values()):
                raise ValueError(Text("A tag called {name} already exists.", name=name))
            if len(definitions) >= MAX_TAGS:
                raise ValueError(Text("A world keeps up to {count} tags.", count=MAX_TAGS))
            row = {"id": tag_id(name), "name": name,
                   "colour": _colour(command.get("colour"), name),
                   "explanation": _explanation(command.get("explanation"))}
            definitions[row["id"]] = row
        elif action == "edit":
            row = find(command.get("id"))
            if row is None:
                raise KeyError(Text("That tag is no longer in this world"))
            if command.get("colour") is not None:
                row["colour"] = _colour(command.get("colour"), row["name"])
            if command.get("explanation") is not None:
                row["explanation"] = _explanation(command.get("explanation"))
        elif action == "delete":
            row = find(command.get("id"))
            if row is None:
                raise KeyError(Text("That tag is no longer in this world"))
            in_use = any(row["id"] in values for values in assignments.values()) or any(
                row["name"].casefold() in {str(name).casefold() for name in item.get("tags") or []}
                for item in lore_rows)
            if in_use:
                raise ValueError(Text("Take the tag off everything it is on before deleting it."))
            definitions.pop(row["id"], None)
        elif action in ("assign", "unassign"):
            target = _target(command.get("target"))
            if target.startswith("scene:"):
                from .ring_system import is_ring_system, ring_dir
                if is_ring_system(world_dir):
                    target = f"ring:{os.path.basename(ring_dir(world_dir))}:{target}"
            values = command.get("tags")
            wanted: List[Dict[str, str]] = []
            for value in values if isinstance(values, (list, tuple)) else ():
                row = find(value)
                if row and row not in wanted:
                    wanted.append(row)
                if len(wanted) == MAX_TAGS_PER_TARGET:
                    break
            if action == "unassign":
                row = find(command.get("tag") if command.get("tag") is not None
                           else (values[0] if isinstance(values, (list, tuple)) and values else ""))
                if row is None:
                    raise KeyError(Text("That tag is no longer in this world"))
                kept = [ident for ident in assignments.get(target, []) if ident != row["id"]]
                if kept:
                    assignments[target] = kept
                else:
                    assignments.pop(target, None)
            else:
                if wanted:
                    assignments[target] = [row["id"] for row in wanted]
                else:
                    assignments.pop(target, None)
            if len(assignments) > MAX_ASSIGNMENTS:
                raise ValueError(Text("A world keeps tags on up to {count} things.", count=MAX_ASSIGNMENTS))
        else:
            raise ValueError(Text("Choose create, edit, delete, assign or unassign"))

        stored["tags"] = sorted(definitions.values(), key=lambda row: row["name"].casefold())
        stored["assignments"] = dict(sorted(assignments.items()))
        stored["revision"] = int(stored["revision"]) + 1
        path = os.path.join(world_dir, FILE)
        from .ring_system import is_ring_system
        if not stored["tags"] and not stored["assignments"] and not is_ring_system(world_dir):
            if os.path.isfile(path):
                os.remove(path)
        else:
            atomic_write_json(path, {"schema_version": SCHEMA_VERSION, "revision": stored["revision"],
                                     "tags": stored["tags"], "assignments": stored["assignments"]})
        return {"schema_version": SCHEMA_VERSION, "revision": stored["revision"],
                "tags": stored["tags"], "assignments": stored["assignments"]}

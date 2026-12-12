"""A chart edit is a versioned patch to the affected character pages.

Only the server holds undo snapshots. A client cannot supply arbitrary Markdown
or ask Undo to replace a newer page. The project lock covers checks and writes.
"""
from collections import OrderedDict
from pathlib import Path
import secrets

from . import family
from .dynasty import _load_saved, _revision
from .manuscript.base import ManuscriptConflict
from .manuscript.characters import (_FRONT_RE, character_page, characters_root, list_characters,
                                    parse_front_matter)
from .manuscript.storage import _atomic_write_text, clean_title
from .map_documents import synchronized
from .ui_text import Text

_UNDO = OrderedDict()


def revision(world_dir, pages):
    versions = [(row["id"], row["version"]) for row in pages]
    return _revision([versions, _load_saved(world_dir)])


def _conflict(current):
    raise ManuscriptConflict(Text("The family changed elsewhere. Reload the tree before editing."), {"revision": current})


def _page_path(world_dir, key):
    root = Path(characters_root(world_dir))
    path = root / (key + ".md")
    if (not key or key.startswith(".") or "/" in key or "\\" in key or path.is_symlink()
            or root.is_symlink() or not root.resolve().is_relative_to(Path(world_dir).resolve())):
        raise ValueError(Text("Choose a character page."))
    return path


def _publish(world_dir, before, after):
    """Keep the full preimages available until every participating page is published."""
    paths = {key: _page_path(world_dir, key) for key in after}
    written = []
    try:
        for key, path in paths.items():
            expected = before[key]
            if (path.read_bytes() if path.exists() else None) != (expected.encode() if expected is not None else None):
                _conflict("")
            if after[key] is None:
                path.unlink()
            else:
                _atomic_write_text(str(path), after[key])
            written.append(key)
    except Exception:
        for key in reversed(written):
            if before[key] is None:
                paths[key].unlink(missing_ok=True)
            else:
                _atomic_write_text(str(paths[key]), before[key])
        raise


def _rewrite(text, values):
    newline = "\r\n" if "\r\n" in text else "\n"
    normalized = text.replace("\r\n", "\n")
    match = _FRONT_RE.match(normalized)
    block = match.group(1).split("\n") if match else []
    lines = [line for line in block if line.partition(":")[0].strip().lower() not in values]
    lines.extend(f"{field}: {value}" for field, value in values.items() if value)
    header = "\n".join(["---", *lines, "---", ""]).replace("\n", newline)
    if not match:
        return header + text
    return header + text[len(match.group().replace("\n", newline)):]


def _cycle(g, parent, child):
    seen, stack = set(), [parent]
    while stack:
        person = stack.pop()
        if person == child:
            return True
        if person not in seen:
            seen.add(person)
            stack.extend(g["parents"].get(person, ()))
    return False


def _patch_page(key, text, g, pair, details, names, original):
    """Refresh both readable shadows. Only the canonical owner carries the typed link."""
    fields = parse_front_matter(text.replace("\r\n", "\n"))
    data = family.decode_links(fields.get("family_links"), strict=True)
    kind, a, b = pair
    owner = b if kind == "parent" else a
    links = [x for x in data.get("links", []) if x["id"] in names
             and family.edge_key(x["kind"], x["id"], key) != pair]
    if key == owner and details:
        links.append({"kind": kind, "id": a if kind == "parent" else b, **details})
    updated = {"links": links} if links else {}
    values = {}
    for field, role in (("parents", "parent"), ("spouses", "spouse")):
        legacy = family.legacy_names(fields, data, field)
        related = g[field].get(original[key], ())
        typed = [names[p] for p in related if p in names
                 and g["relations"].get(family.edge_key(role, p, original[key]), {}).get("source") == "page"
                 and family.edge_key(role, p, key) != pair]
        if role == kind and (kind != "parent" or key == b):
            other = a if key == b else b
            legacy = [name for name in legacy if g["lookup"].get(name.casefold()) != original[other]]
            if details and not details.get("removed"):
                typed.append(names[other])
        if typed:
            updated[field] = typed
        if data.get(field) or typed or legacy != family._names(fields.get(field)):
            values[field] = ", ".join([*legacy, *typed])
    if data or updated:
        values["family_links"] = family.encode_links(updated) if updated else ""
    return _rewrite(text, values) if values else text


def _change(world_dir, pages, body):
    g = family.world_graph(world_dir, pages)
    texts = {p["id"]: p["text"] for p in pages}
    names = {p["id"]: p["name"] for p in pages}
    new_name = body.get("name")
    first, second, kind = body.get("from"), body.get("to"), body.get("kind")
    if any(x is not None and not isinstance(x, str) for x in (first, second, kind, body.get("operation"))):
        raise ValueError(Text("Choose a relationship."))
    if kind not in family.DEFAULT or body.get("operation") not in {"add", "change", "remove"}:
        raise ValueError(Text("Choose a relationship."))
    if new_name is not None:
        if not isinstance(new_name, str) or body["operation"] != "add":
            raise ValueError(Text("Choose a character page."))
        title = clean_title(new_name, what="Character name")
        found = g["lookup"].get(title.casefold())
        if title in g["people"] or (found and g["people"][found]["page"]):
            raise ValueError(Text("That character already has a page. Choose it in the list."))
        if found:
            title = found
        else:
            g["people"][title] = {"name": title, "page": False}
        if first is None and second is not None:
            first = title
        elif second is None and first is not None:
            second = title
        else:
            raise ValueError(Text("Choose a character page."))
    if first not in g["people"] or second not in g["people"] or first == second:
        raise ValueError(Text("Choose two different people."))
    pair = family.edge_key(kind, first, second)
    field = {"parent": "parents", "spouse": "spouses", "sibling": "siblings"}[kind]
    exists = first in g[field].get(second, ())
    if exists != (body["operation"] != "add") and not (exists and new_name is not None):
        raise ValueError(Text("Check the existing relationship between these people."))
    if kind == "parent" and body["operation"] == "add" and _cycle(g, first, second):
        raise ValueError(Text("A person cannot be their own ancestor."))
    if body["operation"] == "remove":
        details = {"removed": True} if pair in g["dynasty_edges"] else {}
    else:
        status = body.get("status", family.DEFAULT[kind])
        if not isinstance(status, str) or not status.strip() or len(status) > 80 or "\n" in status or "\r" in status:
            raise ValueError(Text("Choose a relationship."))
        details = {"status": status.strip(), "secret": body.get("secret") is True}
    # A sketched relative receives a real page at first edit. Dynasty IDs
    # remain the file stem so subsequent rebuilds find the same character.
    original, before, sources = {}, {}, {}
    for person in (first, second):
        node = g["people"][person]
        key = clean_title(node["name"]) if person.startswith("named:") and not node["page"] else person
        if key in original or (not node["page"] and key in texts):
            raise ValueError(Text("Choose two different people."))
        original[key] = person
        names[key] = node["name"]
        before[key] = texts.get(key)
        # Removing a legacy name must not create a new, unrelated page for it.
        if key in texts:
            sources[key] = texts[key]
        elif body["operation"] != "remove" or node.get("dynasty"):
            sources[key] = character_page(node["name"], node)
    pair = family.edge_key(kind, *original)
    after = {key: _patch_page(key, text, g, pair, details, names, original) for key, text in sources.items()}
    after = {key: value for key, value in after.items() if value != before[key]}
    ids = {old: key for key, old in original.items() if key in sources}
    return {key: before[key] for key in after}, after, ids


@synchronized
def edit(world_dir, body):
    pages = list_characters(world_dir, snapshot=True)
    current = revision(world_dir, pages)
    if body.get("revision") != current:
        _conflict(current)
    folder = str(Path(world_dir).resolve())
    if body.get("operation") == "undo":
        token = body.get("undo")
        record = _UNDO.get(token) if isinstance(token, str) else None
        if not record or record[:2] != (folder, current):
            _conflict(current)
        _, _, before, after = record
        _publish(world_dir, after, before)
        del _UNDO[token]
        return {"revision": revision(world_dir, list_characters(world_dir, snapshot=True))}
    before, after, ids = _change(world_dir, pages, body)
    _publish(world_dir, before, after)
    new_revision = revision(world_dir, list_characters(world_dir, snapshot=True))
    token = secrets.token_urlsafe(24)
    _UNDO[token] = (folder, new_revision, before, after)
    while len(_UNDO) > 100:
        _UNDO.popitem(last=False)
    return {"revision": new_revision, "undo": token, "ids": ids}

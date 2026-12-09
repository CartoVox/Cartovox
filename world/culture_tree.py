"""Cultures and sub-languages an author adds, and generated ones they hide.

Generated cultures stay in the lore the simulation wrote
(``world_lore.generated.json``, and the copy the world was saved with).
A culture or subculture the author adds, and a sub-language under a tongue,
live in ``codex/culture_tree.json``. Nothing reads that file while a world
is built, so a world saved without these controls is unchanged on disk.
Hiding a generated culture or tongue leaves it out of the lists and can be
undone; the simulation's file is not rewritten.

Rebuilds rekey a generated culture's id the way name continuity rekeys its
naming id (``culture_2`` follows ``C2``). An id the author minted
(``author_culture_…``, ``author_language_…``) stays. A parent the rebuild
released becomes a root, and the culture itself remains.
"""
from __future__ import annotations

import os
import re
import secrets
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .manifest import atomic_write_json, read_json
from .ui_text import Text

TREE_FILE = os.path.join("codex", "culture_tree.json")
SCHEMA_VERSION = 1
MAX_NAME = 120
MAX_NOTE = 2000
MAX_DEPTH = 8
MAX_ADDED = 200
_AUTHOR_CULTURE = "author_culture_"
_AUTHOR_LANGUAGE = "author_language_"
_CULTURE_ID = re.compile(r"culture_(\d+)\Z")
_NAMING_ID = re.compile(r"C(\d+)\Z")


def _empty() -> Dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION,
            "cultures": {"hidden": [], "added": []},
            "languages": {"hidden": [], "added": []}}


def _clip(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _added_row(row: Mapping[str, Any], *, language: bool) -> Optional[Dict[str, str]]:
    ident = str(row.get("id") or "")
    name = _clip(row.get("name"), MAX_NAME)
    prefix = _AUTHOR_LANGUAGE if language else _AUTHOR_CULTURE
    if not ident.startswith(prefix) or not name:
        return None
    kept = {"id": ident[:80], "name": name, "parent": str(row.get("parent") or "")[:80],
            "note": _clip(row.get("note"), MAX_NOTE)}
    if language:
        kept["tongue"] = str(row.get("tongue") or "")[:80]
    else:
        kept["demonym"] = _clip(row.get("demonym"), MAX_NAME)
    return kept


def _hidden(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    kept: List[str] = []
    for item in value:
        ident = str(item or "")[:80]
        if ident and ident not in kept:
            kept.append(ident)
    return kept


def load(world_dir: str) -> Dict[str, Any]:
    """The overlay, normalised. Empty when the author has not used it.
    Reading does not create the file."""
    raw = read_json(os.path.join(world_dir, TREE_FILE), None)
    data = _empty()
    if not isinstance(raw, Mapping):
        return data
    cultures = raw.get("cultures") if isinstance(raw.get("cultures"), Mapping) else {}
    languages = raw.get("languages") if isinstance(raw.get("languages"), Mapping) else {}
    data["cultures"]["hidden"] = _hidden(cultures.get("hidden"))
    data["languages"]["hidden"] = _hidden(languages.get("hidden"))
    for row in cultures.get("added") or []:
        if isinstance(row, Mapping):
            kept = _added_row(row, language=False)
            if kept:
                data["cultures"]["added"].append(kept)
    for row in languages.get("added") or []:
        if isinstance(row, Mapping):
            kept = _added_row(row, language=True)
            if kept:
                data["languages"]["added"].append(kept)
    return data


def _blank(data: Mapping[str, Any]) -> bool:
    cultures, languages = data["cultures"], data["languages"]
    return not (cultures["hidden"] or cultures["added"] or languages["hidden"] or languages["added"])


def save(world_dir: str, data: Mapping[str, Any]) -> None:
    """Write the overlay, or delete it when nothing remains, so undoing
    every change leaves the world directory as it was."""
    path = os.path.join(world_dir, TREE_FILE)
    if _blank(data):
        if os.path.isfile(path):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_json(path, {"schema_version": SCHEMA_VERSION,
                             "cultures": data["cultures"], "languages": data["languages"]})


def _lore(world_dir: str) -> Mapping[str, Any]:
    lore = read_json(os.path.join(world_dir, "world_lore.json"), None)
    if not isinstance(lore, Mapping) or not lore.get("cultures"):
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        nested = summary.get("lore") if isinstance(summary, Mapping) else None
        lore = nested if isinstance(nested, Mapping) else {}
    return lore


def _generated_cultures(world_dir: str) -> List[Mapping[str, Any]]:
    rows = _lore(world_dir).get("cultures") or []
    return [row for row in rows if isinstance(row, Mapping) and row.get("id")]


def _spoken(world_dir: str) -> Dict[str, Mapping[str, Any]]:
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names") if isinstance(summary, Mapping) and isinstance(summary.get("names"), Mapping) else {}
    tongues = names.get("tongues") if isinstance(names.get("tongues"), Mapping) else {}
    return {str(key): value for key, value in tongues.items() if isinstance(value, Mapping)}


def _name_of(value: Any, fallback: str) -> str:
    text = str(value or "").strip()
    return text or fallback


def _by_id(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Mapping[str, Any]]:
    return {str(row.get("id")): row for row in rows if row.get("id")}


def _parent_map(rows: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    return {str(row.get("id")): str(row.get("parent") or "") for row in rows if row.get("id")}


def _ancestor_hidden(parent: str, hidden: set, parents: Mapping[str, str]) -> bool:
    seen: set = set()
    current = parent
    while current and current not in seen:
        if current in hidden:
            return True
        seen.add(current)
        current = parents.get(current) or ""
    return False


def _chain(start: str, parents: Mapping[str, str], *, language: bool) -> List[str]:
    """Parents from ``start`` up to the root. Raises when it loops or the
    new node under ``start`` would pass eight deep."""
    seen: List[str] = []
    current = start
    while current:
        if current in seen:
            raise ValueError(Text("A language cannot sit under itself.") if language
                             else Text("A culture cannot sit under itself."))
        seen.append(current)
        current = parents.get(current) or ""
        if len(seen) >= MAX_DEPTH:
            raise ValueError(Text("The language tree is eight deep. This one would go deeper.") if language
                             else Text("The culture tree is eight deep. This one would go deeper."))
    return seen


def _depth(ident: str, parents: Mapping[str, str]) -> int:
    depth = 0
    seen: set = set()
    current = parents.get(ident) or ""
    while current and current not in seen and depth < MAX_DEPTH + 1:
        seen.add(current)
        depth += 1
        current = parents.get(current) or ""
    return depth


def _fresh_id(prefix: str, taken: set) -> str:
    while True:
        ident = prefix + secrets.token_hex(4)
        if ident not in taken:
            return ident


def _require_name(value: Any) -> str:
    name = _clip(value, MAX_NAME + 1)
    if not name:
        raise ValueError(Text("Give it a name."))
    return name[:MAX_NAME]


def present_cultures(world_dir: str, rows: Sequence[Any]) -> List[dict]:
    """Visible cultures: generated rows the author has not hidden, then
    cultures they added. Copies the rows; does not write."""
    data = load(world_dir)
    hidden = set(data["cultures"]["hidden"])
    added = data["cultures"]["added"]
    parents = _parent_map(added)
    out: List[dict] = []
    for row in rows or []:
        if not isinstance(row, Mapping):
            continue
        if str(row.get("id") or "") in hidden:
            continue
        out.append(dict(row))
    for row in added:
        if _ancestor_hidden(str(row.get("parent") or ""), hidden, parents):
            continue
        out.append(_author_culture(row))
    return out


def _author_culture(row: Mapping[str, str]) -> dict:
    note = row.get("note") or ""
    return {"id": row["id"], "name": row["name"], "demonym": row.get("demonym") or "",
            "environment": "", "archetype": "", "philosophy": note,
            "architecture": "", "attire": "", "diet": "", "taboos": [],
            "military": "", "burial": "", "primary_hearth": "",
            "parent": row.get("parent") or "", "note": note,
            "source": "author", "authored": True,
            "field_status": {"name": "author", "demonym": "author", "philosophy": "author"}}


def hidden_language_ids(world_dir: str) -> set:
    """Tongue keys the author hid. Empty when they have not."""
    return set(load(world_dir)["languages"]["hidden"])


def language_binding(world_dir: str, key: str) -> Dict[str, Any]:
    """``key`` as the studio should open it: a spoken tongue, or a
    sub-language resolved to the tongue whose script it writes in.
    KeyError when this world has neither."""
    ident = str(key or "")
    spoken = _spoken(world_dir)
    if ident in spoken:
        meta = spoken[ident]
        return {"id": ident, "tongue": ident,
                "label": _name_of(meta.get("label"), ident), "authored": False}
    added = _by_id(load(world_dir)["languages"]["added"])
    row = added.get(ident)
    if not row:
        raise KeyError(ident)
    tongue = str(row.get("tongue") or "")
    if tongue not in spoken:
        tongue = _root_tongue(ident, added, spoken)
    if tongue not in spoken:
        raise KeyError(ident)
    return {"id": ident, "tongue": tongue, "label": row["name"], "authored": True}


def _root_tongue(ident: str, added: Mapping[str, Mapping[str, Any]], spoken: Mapping[str, Any]) -> str:
    seen: set = set()
    current = ident
    while current and current not in spoken and current not in seen:
        seen.add(current)
        row = added.get(current)
        current = str((row or {}).get("parent") or "")
    return current if current in spoken else ""


def _culture_nodes(world_dir: str, data: Mapping[str, Any]) -> Tuple[List[dict], List[dict]]:
    generated = _generated_cultures(world_dir)
    by_generated = {str(row.get("id")): row for row in generated}
    hidden = [ident for ident in data["cultures"]["hidden"] if ident in by_generated]
    hidden_set = set(hidden)
    added = data["cultures"]["added"]
    parents = {ident: "" for ident in by_generated}
    parents.update(_parent_map(added))
    nodes: List[dict] = []
    for row in generated:
        ident = str(row.get("id"))
        if ident in hidden_set:
            continue
        nodes.append(_generated_node(row, _depth(ident, parents)))
    for row in added:
        if _ancestor_hidden(str(row.get("parent") or ""), hidden_set, parents):
            continue
        nodes.append({"id": row["id"], "name": row["name"], "parent": row.get("parent") or "",
                      "depth": _depth(row["id"], parents), "authored": True,
                      "demonym": row.get("demonym") or "", "note": row.get("note") or "",
                      "archetype": "", "philosophy": row.get("note") or "",
                      "environment": "", "primary_hearth": "",
                      "architecture": "", "attire": "", "diet": "", "taboos": "",
                      "military": "", "burial": ""})
    concealed = [{"id": ident, "name": _name_of(by_generated[ident].get("name"), ident)} for ident in hidden]
    return nodes, concealed


def _plain(row: Mapping[str, Any], key: str) -> str:
    value = row.get(key)
    if isinstance(value, list):
        return ", ".join(str(item) for item in value if str(item or "").strip())
    return str(value or "")


def _generated_node(row: Mapping[str, Any], depth: int) -> dict:
    ident = str(row.get("id"))
    return {"id": ident, "name": _name_of(row.get("name"), ident), "parent": "",
            "depth": depth, "authored": False,
            "demonym": _plain(row, "demonym"), "note": "",
            "archetype": _plain(row, "archetype"), "philosophy": _plain(row, "philosophy"),
            "environment": _plain(row, "environment"), "primary_hearth": _plain(row, "primary_hearth"),
            "architecture": _plain(row, "architecture"), "attire": _plain(row, "attire"),
            "diet": _plain(row, "diet"), "taboos": _plain(row, "taboos"),
            "military": _plain(row, "military"), "burial": _plain(row, "burial")}


def _language_nodes(world_dir: str, data: Mapping[str, Any]) -> Tuple[List[dict], List[dict]]:
    spoken = _spoken(world_dir)
    hidden = [ident for ident in data["languages"]["hidden"] if ident in spoken]
    hidden_set = set(hidden)
    added = data["languages"]["added"]
    parents = {ident: "" for ident in spoken}
    parents.update(_parent_map(added))
    nodes: List[dict] = []
    for ident, meta in spoken.items():
        if ident in hidden_set:
            continue
        label = _name_of(meta.get("label"), ident)
        nodes.append({"id": ident, "name": label, "label": label, "parent": "",
                      "depth": 0, "authored": False, "tongue": ident, "note": ""})
    for row in added:
        if _ancestor_hidden(str(row.get("parent") or ""), hidden_set, parents):
            continue
        tongue = str(row.get("tongue") or "") or _root_tongue(row["id"], _by_id(added), spoken)
        nodes.append({"id": row["id"], "name": row["name"], "label": row["name"],
                      "parent": row.get("parent") or "", "depth": _depth(row["id"], parents),
                      "authored": True, "tongue": tongue, "note": row.get("note") or ""})
    concealed = [{"id": ident, "name": _name_of(spoken[ident].get("label"), ident)} for ident in hidden]
    return nodes, concealed


def view(world_dir: str) -> Dict[str, Any]:
    """The culture tree and the language tree. Does not write."""
    data = load(world_dir)
    cultures, cultures_hidden = _culture_nodes(world_dir, data)
    languages, languages_hidden = _language_nodes(world_dir, data)
    return {"cultures": {"nodes": cultures, "hidden": cultures_hidden},
            "languages": {"nodes": languages, "hidden": languages_hidden}}


def studio_languages(world_dir: str, current: str = "") -> List[Dict[str, Any]]:
    """Tongues and sub-languages for the studio's chooser. ``current`` stays
    listed when it is hidden, so the open page can still be read."""
    nodes, _hidden = _language_nodes(world_dir, load(world_dir))
    listed = [{"id": row["id"], "label": row["label"], "parent": row["parent"], "depth": row["depth"]}
              for row in nodes]
    if current and current not in {row["id"] for row in listed}:
        try:
            binding = language_binding(world_dir, current)
        except KeyError:
            binding = None
        if binding:
            listed.append({"id": binding["id"], "label": binding["label"], "parent": "",
                           "depth": 0 if not binding["authored"] else 1})
    return listed


def _culture_parent(world_dir: str, data: Mapping[str, Any], parent: str) -> str:
    parent = str(parent or "")
    if not parent:
        return ""
    generated = {str(row.get("id")) for row in _generated_cultures(world_dir)}
    added = _by_id(data["cultures"]["added"])
    hidden = set(data["cultures"]["hidden"])
    if parent not in generated and parent not in added:
        raise ValueError(Text("Choose a culture that is on the tree."))
    parents = {ident: "" for ident in generated}
    parents.update(_parent_map(data["cultures"]["added"]))
    if parent in hidden or _ancestor_hidden(parents.get(parent) or "", hidden, parents):
        raise ValueError(Text("That culture is hidden."))
    _chain(parent, parents, language=False)
    return parent


def _language_parent(world_dir: str, data: Mapping[str, Any], parent: str) -> Tuple[str, str]:
    parent = str(parent or "")
    if not parent:
        raise ValueError(Text("Choose a tongue or a sub-language."))
    spoken = _spoken(world_dir)
    added = _by_id(data["languages"]["added"])
    hidden = set(data["languages"]["hidden"])
    if parent not in spoken and parent not in added:
        raise ValueError(Text("Choose a language that is on the tree."))
    parents = {ident: "" for ident in spoken}
    parents.update(_parent_map(data["languages"]["added"]))
    if parent in hidden or _ancestor_hidden(parents.get(parent) or "", hidden, parents):
        raise ValueError(Text("That language is hidden."))
    _chain(parent, parents, language=True)
    if parent in spoken:
        return parent, parent
    tongue = str(added[parent].get("tongue") or "") or _root_tongue(parent, added, spoken)
    if tongue not in spoken:
        raise ValueError(Text("Choose a tongue or a sub-language."))
    return parent, tongue


def _add_culture(world_dir: str, data: Dict[str, Any], body: Mapping[str, Any]) -> Text:
    added = data["cultures"]["added"]
    if len(added) >= MAX_ADDED:
        raise ValueError(Text("The culture tree is full."))
    name = _require_name(body.get("name"))
    parent = _culture_parent(world_dir, data, str(body.get("parent") or ""))
    ident = _fresh_id(_AUTHOR_CULTURE, {row["id"] for row in added})
    added.append({"id": ident, "name": name, "parent": parent,
                  "demonym": _clip(body.get("demonym"), MAX_NAME),
                  "note": _clip(body.get("note"), MAX_NOTE)})
    return Text("{name} added.", name=name)


def _add_language(world_dir: str, data: Dict[str, Any], body: Mapping[str, Any]) -> Text:
    added = data["languages"]["added"]
    if len(added) >= MAX_ADDED:
        raise ValueError(Text("The language tree is full."))
    name = _require_name(body.get("name"))
    parent, tongue = _language_parent(world_dir, data, str(body.get("parent") or ""))
    ident = _fresh_id(_AUTHOR_LANGUAGE, {row["id"] for row in added})
    added.append({"id": ident, "name": name, "parent": parent, "tongue": tongue,
                  "note": _clip(body.get("note"), MAX_NOTE)})
    return Text("{name} added.", name=name)


def _hide(kind: str, known: set, data: Dict[str, Any], ident: str, name: str) -> Text:
    hidden = data[kind]["hidden"]
    if ident not in known:
        raise ValueError(Text("Choose a language that is on the tree.") if kind == "languages"
                         else Text("Choose a culture that is on the tree."))
    if ident not in hidden:
        hidden.append(ident)
    return Text("{name} hidden. Bring it back whenever you want.", name=name)


def _restore(kind: str, data: Dict[str, Any], ident: str, name: str) -> Text:
    hidden = data[kind]["hidden"]
    if ident not in hidden:
        raise ValueError(Text("That language is not hidden.") if kind == "languages"
                         else Text("That culture is not hidden."))
    data[kind]["hidden"] = [item for item in hidden if item != ident]
    return Text("{name} is back on the tree.", name=name)


def _remove_added(kind: str, data: Dict[str, Any], ident: str) -> Text:
    """Delete an author-added row and give its children that row's parent."""
    added = data[kind]["added"]
    row = next((item for item in added if item["id"] == ident), None)
    if row is None:
        raise ValueError(Text("Only a sub-language you added can be removed.") if kind == "languages"
                         else Text("Only a culture you added can be removed."))
    parent = row.get("parent") or ""
    for child in added:
        if child is not row and child.get("parent") == ident:
            child["parent"] = parent
    data[kind]["added"] = [item for item in added if item["id"] != ident]
    return Text("{name} removed.", name=row["name"])


def change(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """One author action. Writes the overlay only. The lore files stay."""
    action = str((body or {}).get("action") or "")
    data = load(world_dir)
    if action == "add-culture":
        status = _add_culture(world_dir, data, body)
    elif action == "add-language":
        status = _add_language(world_dir, data, body)
    elif action == "hide-culture":
        ident = str(body.get("id") or "")
        known = {str(row.get("id")) for row in _generated_cultures(world_dir)}
        if ident not in known and any(row["id"] == ident for row in data["cultures"]["added"]):
            raise ValueError(Text("Only a culture you added can be removed."))
        name = _culture_name(world_dir, data, ident)
        status = _hide("cultures", known, data, ident, name)
    elif action == "hide-language":
        ident = str(body.get("id") or "")
        spoken = _spoken(world_dir)
        if ident not in spoken and any(row["id"] == ident for row in data["languages"]["added"]):
            raise ValueError(Text("Only a sub-language you added can be removed."))
        name = _language_name(spoken, data, ident)
        status = _hide("languages", set(spoken), data, ident, name)
    elif action == "restore-culture":
        ident = str(body.get("id") or "")
        status = _restore("cultures", data, ident, _culture_name(world_dir, data, ident))
    elif action == "restore-language":
        ident = str(body.get("id") or "")
        status = _restore("languages", data, ident, _language_name(_spoken(world_dir), data, ident))
    elif action == "remove-culture":
        ident = str(body.get("id") or "")
        generated = {str(row.get("id")) for row in _generated_cultures(world_dir)}
        if ident in generated or ident in data["cultures"]["hidden"]:
            raise ValueError(Text(
                "A generated culture is hidden, not deleted. Bring it back from the hidden list."))
        status = _remove_added("cultures", data, ident)
    elif action == "remove-language":
        ident = str(body.get("id") or "")
        if ident in _spoken(world_dir) or ident in data["languages"]["hidden"]:
            raise ValueError(Text(
                "A generated language is hidden, not deleted. Bring it back from the hidden list."))
        status = _remove_added("languages", data, ident)
    else:
        raise ValueError(Text("Unknown culture change “{action}”.", action=action[:40]))
    save(world_dir, data)
    shown = view(world_dir)
    shown["status"] = status
    return shown


def _culture_name(world_dir: str, data: Mapping[str, Any], ident: str) -> str:
    for row in _generated_cultures(world_dir):
        if str(row.get("id")) == ident:
            return _name_of(row.get("name"), ident)
    for row in data["cultures"]["added"]:
        if row["id"] == ident:
            return row["name"]
    return ident


def _language_name(spoken: Mapping[str, Mapping[str, Any]], data: Mapping[str, Any], ident: str) -> str:
    meta = spoken.get(ident)
    if isinstance(meta, Mapping):
        return _name_of(meta.get("label"), ident)
    for row in data["languages"]["added"]:
        if row["id"] == ident:
            return row["name"]
    return ident


def _naming_of(culture_id: str) -> str:
    match = _CULTURE_ID.fullmatch(culture_id)
    return f"C{match.group(1)}" if match else ""


def _culture_of(naming: str) -> str:
    match = _NAMING_ID.fullmatch(naming or "")
    return f"culture_{match.group(1)}" if match else ""


def _rekey(ident: str, fates: Any) -> Optional[str]:
    """The culture id after a rebuild. None when that generated culture
    was released. Author ids are returned unchanged."""
    naming = _naming_of(ident)
    if not naming:
        return ident
    fate, new = fates.of("cultures", naming)
    if fate == "release":
        return None
    if fate == "move" and new:
        return _culture_of(str(new)) or ident
    return ident


def carry(world_dir: str, fates: Any) -> List[Dict[str, str]]:
    """Follow generated culture ids across a rebuild. Does not write when
    the overlay is absent or no id moved."""
    path = os.path.join(world_dir, TREE_FILE)
    if not os.path.isfile(path):
        return []
    data = load(world_dir)
    moves: List[Dict[str, str]] = []
    changed = False
    hidden: List[str] = []
    for ident in data["cultures"]["hidden"]:
        new = _rekey(ident, fates)
        if new is None:
            changed = True
            continue
        if new != ident:
            changed = True
            moves.append({"was": ident, "now": new})
        if new not in hidden:
            hidden.append(new)
    added: List[Dict[str, str]] = []
    for row in data["cultures"]["added"]:
        kept = dict(row)
        parent = kept.get("parent") or ""
        if parent:
            new_parent = _rekey(parent, fates)
            if new_parent is None:
                new_parent = ""
            if new_parent != parent:
                changed = True
                if new_parent:
                    moves.append({"was": parent, "now": new_parent})
            kept["parent"] = new_parent
        added.append(kept)
    if not changed:
        return []
    data["cultures"]["hidden"] = hidden
    data["cultures"]["added"] = added
    save(world_dir, data)
    return moves

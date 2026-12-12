"""Family trees: who is whose child, spouse and kin, from the characters' own pages.

A character page's front matter (world/manuscript/characters.py) can name its
``parents`` and ``spouses`` (comma separated), its ``house``, and when it
``died`` beside when it was ``born``. A name is matched to a character by
its page name or one of its aliases; a parent who has no page yet is still a
person in the tree, marked as such, so an author can sketch a dynasty before
writing its members. Typed links name stable page IDs. The plain names beside them are
readable shadows. Dynasty overlays are merged only by world_graph.
"""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping

from .ui_text import Text

DEFAULT = {"parent": "birth", "spouse": "married", "sibling": "sibling"}
LABELS = {"birth": "Born to", "adopted": "Adopted", "fostered": "Fostered", "illegitimate": "Illegitimate",
          "married": "Married", "betrothed": "Betrothed", "lover": "Lover", "consort": "Consort",
          "widowed": "Widowed", "divorced": "Divorced", "sibling": "Sibling"}


def label(status):
    return Text(LABELS[status]) if status in LABELS else status


def decode_links(value, *, strict=False):
    """An unrecognised hand-edited field remains readable and is never silently rewritten."""
    if not value:
        return {}
    try:
        data = json.loads(value) if isinstance(value, str) else value
        if not isinstance(data, dict):
            raise ValueError
        for field in ("parents", "spouses", "links"):
            if not isinstance(data.get(field, []), list):
                raise ValueError
        if any(not isinstance(name, str) for field in ("parents", "spouses") for name in data.get(field, [])):
            raise ValueError
        for link in data.get("links", []):
            if (not isinstance(link, dict) or not isinstance(link.get("id"), str)
                    or link.get("kind") not in DEFAULT or not isinstance(link.get("status", ""), str)):
                raise ValueError
        return data
    except (ValueError, TypeError, RecursionError):
        if strict:
            raise ValueError(Text("Check the family_links field on the character page.")) from None
        return {}


def encode_links(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def legacy_names(fields, data, field):
    # Suppress even a renamed or deleted page's last shadow, before resolving names.
    names = _names(fields.get(field))
    for old in data.get(field, []):
        for part in _names(old):
            if part in names:
                names.remove(part)
    return names


def _index(g):
    children = defaultdict(list)
    for child, parents in g["parents"].items():
        parents.sort(key=lambda p: g["relations"].get(("parent", p, child), {}).get("status", "birth") != "birth")
        for parent in parents:
            children[parent].append(child)
    g["children"] = dict(children)
    _inherit_houses(g["people"], g["parents"])
    return g


def _names(value: Any) -> List[str]:
    return [part.strip() for part in str(value or "").replace(";", ",").split(",") if part.strip()]


def graph(characters: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """Everyone the character pages name, and how they are related."""
    people: Dict[str, Dict[str, Any]] = {}
    lookup: Dict[str, str] = {}
    rows = list(characters)
    for row in rows:
        fields = row.get("fields") or {}
        people[row["id"]] = {"id": row["id"], "name": row["name"], "page": True,
                             "house": fields.get("house") or "", "born": fields.get("born") or "",
                             "birthplace": fields.get("birthplace") or "", "died": fields.get("died") or ""}
        for name in [row["name"], row["id"], *(row.get("aliases") or [])]:
            lookup.setdefault(str(name).casefold(), row["id"])

    def person(name: str) -> str:
        key = lookup.get(name.casefold())
        if key:
            return key
        key = f"named:{name}"
        people.setdefault(key, {"id": key, "name": name, "page": False, "house": "", "born": "", "died": ""})
        lookup[name.casefold()] = key
        return key

    parents, spouses, siblings = defaultdict(list), defaultdict(set), defaultdict(set)
    relations, removed = {}, set()
    for row in rows:
        fields = row.get("fields") or {}
        own = row["id"]
        data = decode_links(fields.get("family_links"))
        for link in data.get("links", []):
            kind, other = link["kind"], link["id"]
            if other == own or other not in people or not people[other]["page"]:
                continue
            key = edge_key(kind, other, own)
            if link.get("removed"):
                removed.add(key)
                continue
            relations[key] = {"status": link.get("status") or DEFAULT[kind], "secret": bool(link.get("secret")),
                              "source": "page"}
            if kind == "parent":
                if other not in parents[own]:
                    parents[own].append(other)
            else:
                pairs = spouses if kind == "spouse" else siblings
                pairs[own].add(other)
                pairs[other].add(own)
        for name in legacy_names(fields, data, "parents")[:2]:
            parent = person(name)
            if parent != own and parent not in parents[own]:
                parents[own].append(parent)
        for name in legacy_names(fields, data, "spouses"):
            spouse = person(name)
            if spouse != own:
                spouses[own].add(spouse)
                spouses[spouse].add(own)
    return _index({"people": people, "parents": dict(parents), "relations": relations, "removed": removed,
                   "siblings": {k: sorted(v) for k, v in siblings.items()},
                   "spouses": {k: sorted(v) for k, v in spouses.items()}, "lookup": lookup})


def _inherit_houses(people, parents):
    # A child with no house of its own is of its first-named parent's house.
    while True:
        changed = False
        for child, named in parents.items():
            if people[child]["house"]:
                continue
            house = next((people[parent]["house"] for parent in named if people[parent]["house"]), "")
            if house:
                people[child]["house"], people[child]["house_inherited"] = house, True
                changed = True
        if not changed:
            break


def edge_key(kind, first, second):
    if kind in {"spouse", "sibling"}:
        first, second = sorted((first, second))
    return kind, first, second


def details(g, key, field, other):
    """Look up either direction of a link without consulting the vault again."""
    if field == "parents":
        pair = ("parent", other, key)
    elif field == "children":
        pair = ("parent", key, other)
    else:
        pair = edge_key("spouse" if field == "spouses" else "sibling", key, other)
    return g.get("relations", {}).get(pair, {})


def visible_siblings(g, key):
    """An explicit sibling link has its own line only until a parent is shared."""
    parents = set(g["parents"].get(key, ()))
    return [s for s in g.get("siblings", {}).get(key, ()) if not parents.intersection(g["parents"].get(s, ()))]


def world_graph(world_dir, characters=None):
    """Combine written kin with the Dynasty studio's members, identified by stable ID."""
    from .dynasty import _clean_member_overlay, _load_saved
    from .manuscript.characters import list_characters

    g = graph(list_characters(world_dir) if characters is None else characters)
    records = {key: _clean_member_overlay(key, raw)
               for key, raw in _load_saved(world_dir)["members"].items() if isinstance(raw, Mapping)}
    g["dynasty_edges"] = set()
    for key, row in records.items():
        if row["deleted"]:
            continue
        if key in g["people"]:
            person = g["people"][key]
            if not person["house"]:
                person["house"] = row["cadet_house"] or row["house"]
            continue
        if not row["name"]:
            continue
        g["people"][key] = {"id": key, "name": row["name"], "page": False, "dynasty": True,
                            "house": row["cadet_house"] or row["house"], "born": row["born"], "died": row["died"]}
    for key, row in records.items():
        if row["deleted"] or key not in g["people"]:
            continue
        for field, kind in (("parents", "parent"), ("spouses", "spouse")):
            for other in row[field]:
                if other not in g["people"] or records.get(other, {}).get("deleted"):
                    continue
                pair = edge_key(kind, other, key)
                g["dynasty_edges"].add(pair)
                if pair in g["removed"]:
                    continue
                adjacent = g[field].setdefault(key, [])
                if other in adjacent:
                    continue
                adjacent.append(other)
                if kind == "spouse":
                    g[field].setdefault(other, []).append(key)
                relation = g["relations"][edge_key(kind, other, key)] = {"source": "dynasty"}
                if kind == "parent" and row["branch"] == "illegitimate":
                    relation["status"] = "illegitimate"
    return _index(g)


def player_graph(g):
    """Filter private links before traversal, including the houses inherited through them."""
    private = {key for key, data in g.get("relations", {}).items() if data.get("secret")}
    if not private:
        return g
    people = {key: dict(node) for key, node in g["people"].items()}
    for node in people.values():
        if node.pop("house_inherited", False):
            node["house"] = ""
    parents = {child: [p for p in values if edge_key("parent", p, child) not in private]
               for child, values in g["parents"].items()}
    spouses = {p: [q for q in values if edge_key("spouse", p, q) not in private]
               for p, values in g["spouses"].items()}
    siblings = {p: [q for q in values if edge_key("sibling", p, q) not in private]
                for p, values in g.get("siblings", {}).items()}
    return _index({**g, "people": people, "parents": parents, "spouses": spouses, "siblings": siblings,
                   "relations": {key: data for key, data in g.get("relations", {}).items() if key not in private}})


def children_of(g: Mapping[str, Any], key: str) -> List[str]:
    return sorted(g["children"].get(key, ()),
                  key=lambda child: _order(g, child))


def _order(g: Mapping[str, Any], key: str):
    person = g["people"].get(key) or {}
    from .historical_maps import _year
    born = _year(person.get("born"))
    return (born is None, born if born is not None else 0, str(person.get("name") or key).casefold())


def relatives(g: Mapping[str, Any], key: str) -> Dict[str, List[str]]:
    parents = list(g["parents"].get(key) or [])
    siblings = sorted(({child for parent in parents for child in children_of(g, parent)} | set(g["siblings"].get(key, ()))) - {key},
                      key=lambda child: _order(g, child))
    house = (g["people"].get(key) or {}).get("house") or ""
    kin = sorted((other for other, person in g["people"].items()
                  if house and other != key and person.get("house") == house), key=lambda other: _order(g, other))
    return {"parents": parents, "spouses": list(g["spouses"].get(key) or []), "children": children_of(g, key),
            "siblings": siblings, "house": kin}


def tree(g: Mapping[str, Any], key: str, up: int = 2, down: int = 2, *,
         include_siblings: bool = False) -> Dict[str, Any]:
    """Read the requested depth. Each person appears once, including in cyclic old pages."""
    if key not in g["people"]:
        raise KeyError(key)
    generation = {key: 0}
    children = g["children"]

    def expand(links, depth, direction):
        frontier = {key}
        for level in range(1, depth + 1):
            frontier = {other for node in frontier for other in links.get(node, ())
                        if other not in generation}
            if not frontier:
                return False
            generation.update((node, direction * level) for node in frontier)
        return any(other not in generation for node in frontier for other in links.get(node, ()))

    more_up = expand(g["parents"], up, -1)
    more_down = expand(children, down, 1)
    for sibling in g["siblings"].get(key, ()):
        generation.setdefault(sibling, 0)
    if include_siblings:
        for parent in g["parents"].get(key, ()):
            for sibling in children[parent]:
                generation.setdefault(sibling, 0)
    # A descendant's other parent stands beside the one it descends from.
    for person, level in list(generation.items()):
        if level > 0:
            for parent in g["parents"].get(person) or []:
                generation.setdefault(parent, level - 1)
    for person, level in list(generation.items()):
        for spouse in g["spouses"].get(person) or []:
            generation.setdefault(spouse, level)
    edges = [{"from": parent, "to": child, "kind": "parent"}
             for child in generation for parent in g["parents"].get(child) or [] if parent in generation]
    edges += [{"from": a, "to": b, "kind": "spouse"} for a in generation for b in g["spouses"].get(a) or []
              if b in generation and a < b]
    edges += [{"from": a, "to": b, "kind": "sibling"} for a in generation for b in visible_siblings(g, a)
              if b in generation and a < b]
    metadata = g.get("relations", {})
    for edge in edges:
        edge.update(metadata.get(edge_key(edge["kind"], edge["from"], edge["to"]), {}))
    nodes = [{**g["people"][person], "generation": level} for person, level in generation.items()]
    nodes.sort(key=lambda node: (node["generation"], _order(g, node["id"])))
    return {"root": key, "nodes": nodes, "edges": edges, "more_up": more_up, "more_down": more_down}

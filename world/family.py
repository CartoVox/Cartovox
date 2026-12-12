"""Family trees: who is whose child, spouse and kin, from the characters' own pages.

A character page's front matter (world/manuscript/characters.py) can name its
``parents`` and ``spouses`` (comma separated), its ``house``, and when it
``died`` beside when it was ``born``. A name is matched to a character by
its page name or one of its aliases; a parent who has no page yet is still a
person in the tree, marked as such, so an author can sketch a dynasty before
writing its members. Nothing here is generated: a family is only what the
author has written.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Set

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

    parents: Dict[str, List[str]] = {}
    spouses: Dict[str, Set[str]] = {}
    for row in rows:
        fields = row.get("fields") or {}
        own = row["id"]
        for name in _names(fields.get("parents"))[:2]:
            parent = person(name)
            if parent != own and parent not in parents.setdefault(own, []):
                parents[own].append(parent)
        for name in _names(fields.get("spouses")):
            spouse = person(name)
            if spouse != own:
                spouses.setdefault(own, set()).add(spouse)
                spouses.setdefault(spouse, set()).add(own)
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
    return {"people": people, "parents": parents, "spouses": {key: sorted(value) for key, value in spouses.items()}}


def children_of(g: Mapping[str, Any], key: str) -> List[str]:
    return sorted((child for child, parents in g["parents"].items() if key in parents),
                  key=lambda child: _order(g, child))


def _order(g: Mapping[str, Any], key: str):
    person = g["people"].get(key) or {}
    from .historical_maps import _year
    born = _year(person.get("born"))
    return (born is None, born if born is not None else 0, str(person.get("name") or key).casefold())


def relatives(g: Mapping[str, Any], key: str) -> Dict[str, List[str]]:
    parents = list(g["parents"].get(key) or [])
    siblings = sorted({child for parent in parents for child in children_of(g, parent)} - {key},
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
    children = {}
    for child, parents in g["parents"].items():
        for parent in parents:
            children.setdefault(parent, []).append(child)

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
    nodes = [{**g["people"][person], "generation": level} for person, level in generation.items()]
    nodes.sort(key=lambda node: (node["generation"], _order(g, node["id"])))
    return {"root": key, "nodes": nodes, "edges": edges, "more_up": more_up, "more_down": more_down}

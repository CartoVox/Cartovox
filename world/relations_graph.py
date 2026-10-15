"""The web of relations: who is tied to whom across the whole world.

One graph from everything that already records a relation -- realms'
stances and vassalage (world/diplomacy.py), each realm's people, the family
the character pages write down (world/family.py), and the relationships an
author drew between imported records (world/lore_relationships.py). An
imported record merged with the world's own entry (world/lore_merges.py) is
that entry here, so the graph never shows Ashford twice.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Tuple

MAX_NODES = 1500
MAX_EDGES = 6000


def graph(world_dir: str) -> Dict[str, Any]:
    from .diplomacy import COLOURS, LABELS
    from .gazetteer import build_gazetteer_index
    from .manifest import read_json

    index = build_gazetteer_index(world_dir).get("entries") or []
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Dict[str, Any]] = []
    seen: set = set()

    def node(node_id: str, name: str, group: str, kind_label: str, entry: bool) -> str:
        if node_id not in nodes and len(nodes) < MAX_NODES:
            nodes[node_id] = {"id": node_id, "name": name, "group": group, "kind_label": kind_label,
                              "entry": entry}
        return node_id

    def edge(a: str, b: str, kind: str, label: str, colour: str = "", directed: bool = False) -> None:
        if a == b or a not in nodes or b not in nodes or len(edges) >= MAX_EDGES:
            return
        mark = (a, b, kind, label) if directed else (min(a, b), max(a, b), kind, label)
        if mark in seen:
            return
        seen.add(mark)
        edges.append({"from": a, "to": b, "kind": kind, "label": label, "colour": colour, "directed": directed})

    by_kind: Dict[str, Dict[str, str]] = {}
    for entry in index:
        by_kind.setdefault(entry.get("kind"), {})[str(entry.get("name") or "").casefold()] = entry["id"]
        if entry.get("kind") in ("realms", "cultures", "characters"):
            group = {"realms": "realm", "cultures": "culture", "characters": "character"}[entry["kind"]]
            node(entry["id"], entry.get("name") or entry["id"], group, entry.get("kind_label") or group, True)
    realm_ids = by_kind.get("realms", {})
    culture_ids = by_kind.get("cultures", {})

    # Realms: their stances toward one another, vassalage and their people.
    realms = [row for row in lore.get("realms") or [] if isinstance(row, dict) and row.get("name")]
    lore_to_node = {str(row.get("id")): realm_ids.get(str(row["name"]).casefold()) for row in realms}
    for realm in realms:
        own = realm_ids.get(str(realm["name"]).casefold())
        if not own:
            continue
        for relation in realm.get("relations") or []:
            stance = relation.get("stance")
            other = lore_to_node.get(str(relation.get("id")))
            # Peoples an ocean keeps apart are no relation to draw: each
            # realm says so once, in its Known world (world/contact.py).
            divided = (stance == "no contact" and not relation.get("authored")
                       and realm.get("known_world"))
            if other and stance and stance != "neutral" and not divided:
                edge(own, other, "stance", LABELS.get(stance, stance)
                     + (" (your canon)" if relation.get("authored") else " (suggested)"),
                     COLOURS.get(stance, ""))
        overlord = realm_ids.get(str(realm.get("overlord") or "").casefold())
        if overlord:
            edge(own, overlord, "vassal", "vassal of", "", directed=True)
        people = culture_ids.get(str(realm.get("culture_name") or "").casefold())
        if people:
            edge(own, people, "people", "people", "")

    # Families, from the character pages.
    try:
        from .family import graph as family_graph
        from .manuscript.characters import list_characters
        kin = family_graph(list_characters(world_dir))
    except (OSError, ValueError):
        kin = {"people": {}, "parents": {}, "spouses": {}}

    def person(key: str) -> str:
        found = kin["people"].get(key) or {}
        if found.get("page"):
            return node(f"characters:{key}", found["name"], "character", "Character", True)
        return node(f"named:{found.get('name') or key}", found.get("name") or key, "character", "Named, no page", False)

    for child, parents in kin["parents"].items():
        for parent in parents:
            edge(person(parent), person(child), "family", "parent of", "", directed=True)
    for a, others in kin["spouses"].items():
        for b in others:
            edge(person(a), person(b), "family", "married to", "")

    # Imported records and the relationships drawn between them.
    try:
        from .lore_import import ACTIVE, report_at, safe_folder
        from .lore_merges import _read as read_merges
        from .lore_relationships import read_state
        merges = read_merges(world_dir)["merges"]
        folder = safe_folder(world_dir, ACTIVE)
        batches = sorted(path for path in folder.iterdir() if path.name.startswith("lore-")) if folder.exists() else []
    except (OSError, ValueError):
        merges, batches = {}, []
    for batch in batches:
        try:
            report = report_at(batch)
            state = read_state(batch, report)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        pages = {row["id"]: row for row in report.get("pages") or []
                 if row.get("id") in (report.get("selected") or []) and row.get("entity_type", "note") != "note"}

        def record(page_id: str, batch_name: str = batch.name) -> str:
            merged = merges.get(f"{batch_name}:{page_id}")
            if merged and merged.get("entity") in nodes:
                return merged["entity"]
            if merged:
                return node(merged["entity"], merged.get("name") or merged["entity"], "imported",
                            merged.get("kind_label") or "Entry", True)
            page = pages.get(page_id)
            if not page:
                return ""
            return node(f"imported:{batch_name}:{page_id}", page.get("title") or "Untitled", "imported",
                        str(page.get("entity_type") or "record").capitalize(), False)

        for page_id in pages:
            record(page_id)
        for row in (state.get("links") or []) if isinstance(state, dict) else []:
            source, target = str(row.get("source") or ""), str(row.get("target") or "")
            a = record(source)
            other = row.get("target_batch")
            if other:
                # A record of another batch, named as the link saved it.
                merged = merges.get(f"{other}:{target}")
                b = (node(merged["entity"], merged.get("name") or merged["entity"], "imported",
                          merged.get("kind_label") or "Entry", True) if merged and merged.get("entity") not in nodes
                     else merged["entity"] if merged
                     else node(f"imported:{other}:{target}", str(row.get("target_name") or "Untitled"), "imported",
                               str(row.get("target_type") or "record").capitalize(), False))
            else:
                b = record(target)
            if a and b:
                edge(a, b, "imported", str(row.get("type") or "related to").replace("_", " "), "", directed=True)
    kept = {edge_["from"] for edge_ in edges} | {edge_["to"] for edge_ in edges}
    return {"schema_version": 1,
            "nodes": [row for row in nodes.values() if row["id"] in kept or row["group"] == "realm"],
            "edges": edges,
            "kinds": [{"id": "stance", "label": "Relations between realms"},
                      {"id": "vassal", "label": "Vassals"},
                      {"id": "people", "label": "Peoples"},
                      {"id": "family", "label": "Families"},
                      {"id": "imported", "label": "Imported relationships"}]}

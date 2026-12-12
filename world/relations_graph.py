"""The web of relations: who is tied to whom across the whole world.

One graph from everything that already records a relation -- realms'
stances and vassalage (world/diplomacy.py), each realm's people, the family
the character pages write down (world/family.py), and the relationships an
author drew between imported records (world/lore_relationships.py). The
names are the four sections the Compendium shows -- realms, cultures, people
and languages -- so each keeps a web of its own, and a tie the author draws
(world/author_relations.py) can join any two of them. An imported record
merged with the world's own entry (world/lore_merges.py) is that entry here,
so the graph never shows Ashford twice.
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

    index = build_gazetteer_index(world_dir, write_cache=False).get("entries") or []
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Dict[str, Any]] = []
    seen: set = set()

    def node(node_id: str, name: str, group: str, kind_label: str, entry: bool,
             tags: Any = ()) -> str:
        if node_id not in nodes and len(nodes) < MAX_NODES:
            nodes[node_id] = {"id": node_id, "name": name, "group": group, "kind_label": kind_label,
                              "entry": entry, "tags": list(tags)}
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
        if entry.get("kind") in ("realms", "cultures", "characters", "tongues"):
            group = {"realms": "realm", "cultures": "culture", "characters": "character",
                     "tongues": "language"}[entry["kind"]]
            node(entry["id"], entry.get("name") or entry["id"], group, entry.get("kind_label") or group, True,
                 entry.get("tags") or ())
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
        from .family import details, label as family_label, visible_siblings, world_graph
        kin = world_graph(world_dir)
    except (OSError, ValueError):
        kin = {"people": {}, "parents": {}, "spouses": {}}

    def person(key: str) -> str:
        found = kin["people"].get(key) or {}
        if found.get("page"):
            return node(f"characters:{key}", found["name"], "character", "Character", True)
        return node(f"named:{found.get('name') or key}", found.get("name") or key, "character", "Named, no page", False)

    for child, parents in kin["parents"].items():
        for parent in parents:
            status = details(kin, child, "parents", parent).get("status")
            edge(person(parent), person(child), "family", family_label(status) if status else "parent of", "", directed=True)
    for a, others in kin["spouses"].items():
        for b in others:
            status = details(kin, a, "spouses", b).get("status")
            edge(person(a), person(b), "family", family_label(status) if status else "married to", "")
    for a in kin.get("siblings", {}):
        for b in visible_siblings(kin, a):
            edge(person(a), person(b), "family", family_label("sibling"))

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
    # The ties the author drew between names of the web (world/author_relations.py).
    from .author_relations import PAIR_KINDS, SUGGESTED, read as read_drawn
    drawn = read_drawn(world_dir)
    for row in drawn["relations"]:
        if row["from"] in nodes and row["to"] in nodes and len(edges) < MAX_EDGES:
            edges.append({"from": row["from"], "to": row["to"], "kind": "drawn", "label": row["label"],
                          "colour": "", "directed": True, "relation_id": row["id"]})
    kept = {edge_["from"] for edge_ in edges} | {edge_["to"] for edge_ in edges}
    # Every name of the four sections travels even when nothing ties it: a
    # section is where the author finds a lonely culture, person or tongue to
    # join. Imported records stay only when a tie names them.
    return {"schema_version": 1, "drawn_revision": drawn["revision"], "suggested_relations": list(SUGGESTED),
            "suggested_by_pair": {key: list(labels) for key, labels in PAIR_KINDS.items()},
            "layout": drawn["layout"],
            "nodes": [row for row in nodes.values()
                      if row["id"] in kept or row["group"] in ("realm", "culture", "character", "language")],
            "edges": edges,
            "kinds": [{"id": "stance", "label": "Relations between realms"},
                      {"id": "vassal", "label": "Vassals"},
                      {"id": "people", "label": "Peoples"},
                      {"id": "family", "label": "Families"},
                      {"id": "imported", "label": "Imported relationships"},
                      {"id": "drawn", "label": "Relations you drew"}]}


#: The most neighbours a page's own web shows: past this it is a hairball,
#: and the whole web is a click away.
MAX_NEIGHBOURS = 14
#: The webs held for the dossiers opened since their inputs last changed,
#: one per world folder, the newest few.
_WEB_CACHE: Dict[str, Tuple[Any, Any, Dict[str, Any]]] = {}
WEB_CACHE_WORLDS = 4


def _files_stamp(folder: str, pattern: str = "") -> Tuple[Any, ...]:
    """Each file of ``folder`` (ending in ``pattern``) by name, size and time:
    a page edited in place in the vault changes it, as one added does."""
    try:
        with os.scandir(folder) as found:
            rows = []
            for item in found:
                if item.is_file(follow_symlinks=False) and item.name.endswith(pattern):
                    stat = item.stat(follow_symlinks=False)
                    rows.append((item.name, stat.st_size, stat.st_mtime_ns))
    except OSError:
        return ()
    return tuple(sorted(rows))


def _web_stamp(root: str) -> Tuple[Any, ...]:
    """Everything the web is read from, beside the gazetteer index: the
    lore, the character pages, each import's report, records and
    relationships, its merges and the ties the author drew."""
    from .freshness import input_stamp
    from .lore_import import ACTIVE
    imported = os.path.join(root, ACTIVE)
    batches = []
    try:
        with os.scandir(imported) as found:
            names = sorted(item.name for item in found if item.name.startswith("lore-"))
    except OSError:
        names = []
    for name in names:
        batches.append((name, _files_stamp(os.path.join(imported, name, ".import"))))
    return (input_stamp(root, ("world_lore.json", "lore_merges.json", "relations.json", "dynasties.json",
                              "codex/tags.json")),
            _files_stamp(os.path.join(root, "codex", "characters"), ".md"), tuple(batches))


def cached_graph(world_dir: str) -> Dict[str, Any]:
    """:func:`graph`, read again only when one of its inputs changed.

    A dossier opens with its page's own web, and the whole web was built for
    each one: some 22 ms on a Quick world, most of it reading the world's
    lore. The web is the same until the lore, a character page, an import or
    a drawn tie changes, or the gazetteer index is built again."""
    from .gazetteer import build_gazetteer_index
    root = os.path.realpath(world_dir)
    index = build_gazetteer_index(root, write_cache=False)
    stamp = _web_stamp(root)
    held = _WEB_CACHE.get(root)
    if held and held[0] == stamp and held[1] is index:
        return held[2]
    web = graph(root)
    _WEB_CACHE.pop(root, None)
    while len(_WEB_CACHE) >= WEB_CACHE_WORLDS:
        _WEB_CACHE.pop(next(iter(_WEB_CACHE)))
    _WEB_CACHE[root] = (stamp, index, web)
    return web


def _page_id(node_id: str) -> str:
    """The Compendium page a node of the web opens, or '' for a name with none."""
    if node_id.startswith("imported:"):
        return "lore:" + node_id[len("imported:"):]
    if node_id.startswith("named:"):
        return ""
    return node_id


def neighbourhood(world_dir: str, entry_id: str, dossier: Dict[str, Any]) -> Dict[str, Any]:
    """One page's neighbours in the web of relations, as Obsidian's local
    graph shows a note's: every tie the web records to it (the author's
    drawn ties first), and for a page of the author's lore the page tree
    and what it applies to. ``{"centre", "nodes", "edges", "more"}``; a page
    tied to nothing has no nodes."""
    centre = str(entry_id)
    # The page as the web names it: an imported record by its batch, or the
    # world's entry it was merged with.
    aliases = {centre}
    if centre.startswith("lore:lore-"):
        aliases.add("imported:" + centre[len("lore:"):])
    for row in dossier.get("related") or []:
        if row.get("relation") == "is this in the world" and row.get("id"):
            aliases.add(str(row["id"]))
    try:
        web = cached_graph(world_dir)
    except (OSError, ValueError, KeyError, TypeError):
        web = {"nodes": [], "edges": []}
    names = {row["id"]: row for row in web.get("nodes") or []}
    found: List[Dict[str, Any]] = []
    for edge in web.get("edges") or []:
        if edge["from"] in aliases and edge["to"] not in aliases:
            found.append({"other": edge["to"], "label": edge.get("label") or "", "kind": edge["kind"], "out": True})
        elif edge["to"] in aliases and edge["from"] not in aliases:
            found.append({"other": edge["from"], "label": edge.get("label") or "", "kind": edge["kind"], "out": False})
    # A page of the author's lore is tied to the pages around it in its tree
    # and to the entries it applies to, though the web records neither.
    if centre.startswith("lore:"):
        if dossier.get("ancestors"):
            parent = dossier["ancestors"][-1]
            found.append({"other": parent["id"], "label": "under", "kind": "tree", "out": True,
                          "name": parent["name"], "kind_label": "Your lore"})
        for row in dossier.get("children") or []:
            found.append({"other": row["id"], "label": "under", "kind": "tree", "out": False,
                          "name": row["name"], "kind_label": row.get("kind_label") or "Your lore"})
        for row in dossier.get("related") or []:
            if row.get("relation") == "applies to" and row.get("id") != "world:world":
                found.append({"other": row["id"], "label": "applies to", "kind": "scope", "out": True,
                              "name": row.get("name") or row["id"], "kind_label": row.get("kind", "")})
    order = {"drawn": 0, "tree": 1, "imported": 2, "family": 3, "stance": 4, "vassal": 5, "scope": 6, "people": 7}
    found.sort(key=lambda row: order.get(row["kind"], 9))
    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Dict[str, Any]] = []
    for row in found:
        other = row["other"]
        if other not in nodes and len(nodes) >= MAX_NEIGHBOURS:
            continue
        known = names.get(other) or {}
        nodes.setdefault(other, {"id": other, "page": _page_id(other),
                                 "name": str(known.get("name") or row.get("name") or other),
                                 "kind_label": str(known.get("kind_label") or row.get("kind_label") or ""),
                                 "group": str(known.get("group") or ("lore" if other.startswith("lore:") else "entry"))})
        edges.append({"to": other, "label": row["label"], "kind": row["kind"], "out": row["out"]})
    more = len({row["other"] for row in found}) - len(nodes)
    return {"centre": {"id": centre, "name": str(dossier.get("name") or centre)},
            "nodes": list(nodes.values()), "edges": edges, "more": max(0, more)}


# ---------------------------------------------------------------------------
# Exports: the same web for Obsidian, Gephi and print
# ---------------------------------------------------------------------------

GROUP_COLOURS = {"realm": "#e4b85f", "culture": "#77caba", "character": "#c678d8", "imported": "#e57b6f"}
EDGE_COLOURS = {"people": "#77caba", "family": "#c678d8", "vassal": "#f0b35a", "imported": "#e57b6f",
                "drawn": "#8fb3e8"}
#: JSON Canvas's own colour presets (1 red .. 6 purple), by group.
CANVAS_COLOURS = {"realm": "3", "culture": "4", "character": "6", "imported": "1"}
FORMATS = {"canvas": "application/json", "graphml": "application/xml; charset=utf-8",
           "svg": "image/svg+xml; charset=utf-8"}


def layout(g: Dict[str, Any], width: float = 1600.0, height: float = 1200.0,
           rounds: int = 200) -> Dict[str, Tuple[float, float]]:
    """Places for every node: a circle to start, then springs along the
    edges and a push between every pair. Deterministic, as the Compendium's
    drawing is (web/relations-graph.js), so the same world exports the same web."""
    import numpy as np
    ids = [row["id"] for row in g.get("nodes") or []]
    n = len(ids)
    if not n:
        return {}
    index = {key: i for i, key in enumerate(ids)}
    angle = 2 * np.pi * np.arange(n) / n
    radius = min(width, height) * 0.38
    pos = np.stack([width / 2 + radius * np.cos(angle), height / 2 + radius * np.sin(angle)], axis=1)
    links = np.array([(index[e["from"]], index[e["to"]]) for e in g.get("edges") or []
                      if e["from"] in index and e["to"] in index], dtype=int).reshape(-1, 2)
    ideal = max(40.0, (width * height / n) ** 0.5 * 0.8)
    # The push between every pair costs n²: a large web takes fewer rounds.
    rounds = rounds if n <= 400 else max(40, int(rounds * 400 / n))
    for step in range(rounds):
        heat = 1.0 - step / rounds
        delta = pos[:, None, :] - pos[None, :, :]
        d2 = np.maximum((delta ** 2).sum(axis=2), 0.01)
        move = (delta * (ideal * ideal / d2)[:, :, None]).sum(axis=1) * 0.05
        if len(links):
            pull = pos[links[:, 1]] - pos[links[:, 0]]
            length = np.maximum(np.linalg.norm(pull, axis=1, keepdims=True), 0.01)
            force = pull * ((length - ideal) / length) * 0.1
            np.add.at(move, links[:, 0], force)
            np.add.at(move, links[:, 1], -force)
        move += (np.array([width / 2, height / 2]) - pos) * 0.01
        size = np.maximum(np.linalg.norm(move, axis=1, keepdims=True), 1e-9)
        pos += move / size * np.minimum(size, 30.0 * heat + 1.0)
        pos[:, 0] = pos[:, 0].clip(40, width - 40)
        pos[:, 1] = pos[:, 1].clip(30, height - 30)
    # The places the author dragged are part of the world's web, so an export
    # keeps the arrangement; they are fractions of the drawing, scaled to it.
    saved = g.get("layout") if isinstance(g.get("layout"), dict) else {}
    for key, point in saved.items():
        if key not in index or not isinstance(point, (list, tuple)) or len(point) != 2:
            continue
        try:
            x, y = float(point[0]) * width, float(point[1]) * height
        except (TypeError, ValueError):
            continue
        pos[index[key]] = (min(width - 40, max(40, x)), min(height - 30, max(30, y)))
    return {key: (float(pos[i, 0]), float(pos[i, 1])) for key, i in index.items()}


def _canvas_id(node_id: str) -> str:
    import hashlib
    return hashlib.sha1(str(node_id).encode("utf-8")).hexdigest()[:16]


def json_canvas(g: Dict[str, Any]) -> Dict[str, Any]:
    """The web as an Obsidian canvas (the open JSON Canvas format): one card
    per name, linked to its vault page by name, and one edge per tie."""
    at = layout(g, width=4800.0, height=3600.0)
    cards = []
    for row in g.get("nodes") or []:
        x, y = at.get(row["id"], (0.0, 0.0))
        name = str(row["name"])
        text = f"[[{name}]]\n{row['kind_label']}" if row.get("entry") else f"**{name}**\n{row['kind_label']}"
        card = {"id": _canvas_id(row["id"]), "type": "text", "text": text,
                "x": int(round(x - 120)), "y": int(round(y - 40)), "width": 240, "height": 80}
        if row.get("group") in CANVAS_COLOURS:
            card["color"] = CANVAS_COLOURS[row["group"]]
        cards.append(card)
    lines = []
    for number, edge in enumerate(g.get("edges") or []):
        line = {"id": f"edge-{number}", "fromNode": _canvas_id(edge["from"]), "toNode": _canvas_id(edge["to"]),
                "label": edge.get("label") or "", "toEnd": "arrow" if edge.get("directed") else "none"}
        if edge.get("colour"):
            line["color"] = edge["colour"]
        lines.append(line)
    return {"nodes": cards, "edges": lines}


def graphml(g: Dict[str, Any]) -> str:
    """The web as GraphML for Gephi, yEd or Cytoscape: names, kinds and
    groups on the nodes; kinds, labels and direction on the edges."""
    from xml.sax.saxutils import escape, quoteattr

    def boolean(value: Any) -> str:
        return "true" if value else "false"

    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
             '  <key id="name" for="node" attr.name="name" attr.type="string"/>',
             '  <key id="group" for="node" attr.name="group" attr.type="string"/>',
             '  <key id="kind_label" for="node" attr.name="kind" attr.type="string"/>',
             '  <key id="entry" for="node" attr.name="has_page" attr.type="boolean"/>',
             '  <key id="ekind" for="edge" attr.name="kind" attr.type="string"/>',
             '  <key id="label" for="edge" attr.name="label" attr.type="string"/>',
             '  <key id="directed" for="edge" attr.name="directed" attr.type="boolean"/>',
             '  <graph id="relations" edgedefault="undirected">']
    for row in g.get("nodes") or []:
        lines.append(f'    <node id={quoteattr(str(row["id"]))}>'
                     f'<data key="name">{escape(str(row["name"]))}</data>'
                     f'<data key="group">{escape(str(row["group"]))}</data>'
                     f'<data key="kind_label">{escape(str(row["kind_label"]))}</data>'
                     f'<data key="entry">{boolean(row.get("entry"))}</data></node>')
    for number, edge in enumerate(g.get("edges") or []):
        directed = ' directed="true"' if edge.get("directed") else ""
        lines.append(f'    <edge id="e{number}" source={quoteattr(str(edge["from"]))} '
                     f'target={quoteattr(str(edge["to"]))}{directed}>'
                     f'<data key="ekind">{escape(str(edge["kind"]))}</data>'
                     f'<data key="label">{escape(str(edge.get("label") or ""))}</data>'
                     f'<data key="directed">{boolean(edge.get("directed"))}</data></edge>')
    lines += ["  </graph>", "</graphml>", ""]
    return "\n".join(lines)


def svg(g: Dict[str, Any], title: str = "Web of relations") -> str:
    """The web drawn for print: coloured dots by group, ties by kind, names above."""
    from xml.sax.saxutils import escape
    width, height = 1600.0, 1200.0
    at = layout(g, width, height)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(width)}" height="{int(height)}" '
             f'viewBox="0 0 {int(width)} {int(height)}" font-family="Georgia, serif" font-size="13">',
             f'<title>{escape(title)}</title><rect width="100%" height="100%" fill="#fbf8f0"/>',
             '<defs><marker id="arrow" viewBox="0 0 10 10" refX="16" refY="5" markerWidth="7" markerHeight="7" '
             'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 Z" fill="#8a8370"/></marker></defs>']
    for edge in g.get("edges") or []:
        if edge["from"] not in at or edge["to"] not in at:
            continue
        (x1, y1), (x2, y2) = at[edge["from"]], at[edge["to"]]
        colour = edge.get("colour") or EDGE_COLOURS.get(edge["kind"], "#b8b2a2")
        arrow = ' marker-end="url(#arrow)"' if edge.get("directed") else ""
        parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{escape(colour)}" '
                     f'stroke-width="1.4" stroke-opacity="0.8"{arrow}>'
                     f'<title>{escape(str(edge.get("label") or ""))}</title></line>')
    for row in g.get("nodes") or []:
        x, y = at[row["id"]]
        colour = GROUP_COLOURS.get(row["group"], "#d8d1bf")
        parts.append(f'<g transform="translate({x:.1f} {y:.1f})"><circle r="{7 if row["group"] == "realm" else 5.5}" '
                     f'fill="{colour}" stroke="#3b3628" stroke-width="0.8"/>'
                     f'<text y="-10" text-anchor="middle" fill="#2c281d" paint-order="stroke" stroke="#fbf8f0" '
                     f'stroke-width="3">{escape(str(row["name"]))}</text></g>')
    parts.append("</svg>")
    return "\n".join(parts)


def export(world_dir: str, fmt: str) -> Tuple[bytes, str]:
    """The world's web in one of ``FORMATS``, with its content type."""
    import json
    if fmt not in FORMATS:
        raise ValueError("The web of relations exports as an Obsidian canvas, GraphML or SVG")
    g = graph(world_dir)
    if fmt == "canvas":
        body = json.dumps(json_canvas(g), indent=1, ensure_ascii=False)
    elif fmt == "graphml":
        body = graphml(g)
    else:
        body = svg(g)
    return body.encode("utf-8"), FORMATS[fmt]

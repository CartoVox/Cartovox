"""Structured worldbuilding entries saved inside existing lore storage.

Magic systems, pantheons and faction org charts live as ordinary entries in
``lore_overrides.json`` (Markdown prose in ``notes[slug]`` plus metadata and
the validated structured fields in ``note_meta[slug]["structured"]``). Because
every entry renders clean Markdown with ``[[ ]]`` links and populates the
existing catalog, search, World Bible export, gazetteer dossiers and wiki
links all read them with no separate storage system.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

KINDS: Tuple[str, ...] = ("magic_system", "pantheon", "faction_chart")
KIND_CATEGORY: Dict[str, str] = {
    "magic_system": "magic",
    "pantheon": "faith",
    "faction_chart": "faction",
}
KIND_LABELS: Dict[str, str] = {
    "magic_system": "Magic system",
    "pantheon": "Pantheon",
    "faction_chart": "Faction org chart",
}
PANTHEON_RELATIONS: Tuple[str, ...] = (
    "sibling of",
    "consort of",
    "rival of",
    "allied with",
    "created",
    "bound by",
    "mentor of",
)

MAX_ITEMS = 60
MAX_RELATIONS = 120
MAX_TEXT = 400
MAX_SUMMARY = 2000
MAX_ID = 64
_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_WIKI_LINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")


def _clean_text(value: Any, limit: int = MAX_TEXT) -> str:
    return " ".join(str(value or "").replace("\r", " ").split())[:limit]


def _clean_id(value: Any, fallback: str) -> str:
    raw = str(value or "").strip()
    if raw and _ID_RE.fullmatch(raw):
        return raw
    return fallback


def _clean_domains(value: Any) -> List[str]:
    if isinstance(value, str):
        parts = re.split(r"[,;]+", value)
    elif isinstance(value, (list, tuple)):
        parts = value
    else:
        return []
    out: List[str] = []
    seen = set()
    for item in parts:
        text = _clean_text(item, 80)
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        out.append(text)
        if len(out) >= 12:
            break
    return out


def _break_cycles(rows: List[Dict[str, Any]], parent_key: str) -> List[Dict[str, Any]]:
    """Drop self-links, unknown parents, and cycle edges deterministically."""
    by_id = {row["id"]: row for row in rows}
    for row in rows:
        parent = row.get(parent_key) or ""
        if not parent or parent == row["id"] or parent not in by_id:
            row[parent_key] = ""
            continue
        seen = {row["id"]}
        cursor = parent
        loop = False
        while cursor:
            if cursor in seen:
                loop = True
                break
            seen.add(cursor)
            next_row = by_id.get(cursor)
            cursor = (next_row.get(parent_key) or "") if next_row else ""
        if loop:
            row[parent_key] = ""
    return rows


def clean_structured(value: Any) -> Optional[Dict[str, Any]]:
    """Validate and normalize a structured lore payload, or None if invalid."""
    if not isinstance(value, Mapping):
        return None
    kind = str(value.get("kind") or "").strip()
    if kind not in KINDS:
        return None
    summary = _clean_text(value.get("summary"), MAX_SUMMARY)

    if kind == "magic_system":
        sources = []
        for item in (value.get("sources") or [])[:MAX_ITEMS]:
            if isinstance(item, str):
                name, detail = _clean_text(item, 140), ""
            elif isinstance(item, Mapping):
                name = _clean_text(item.get("name"), 140)
                detail = _clean_text(item.get("detail"), MAX_TEXT)
            else:
                continue
            if name or detail:
                sources.append({"name": name or detail[:60], "detail": detail})
        rules = [_clean_text(item, MAX_TEXT) for item in (value.get("rules") or [])[:MAX_ITEMS]]
        rules = [r for r in rules if r]
        costs = [_clean_text(item, MAX_TEXT) for item in (value.get("costs") or [])[:MAX_ITEMS]]
        costs = [c for c in costs if c]
        practitioners = []
        for item in (value.get("practitioners") or [])[:MAX_ITEMS]:
            if isinstance(item, str):
                name, role = _clean_text(item, 140), ""
            elif isinstance(item, Mapping):
                name = _clean_text(item.get("name"), 140)
                role = _clean_text(item.get("role"), MAX_TEXT)
            else:
                continue
            if name or role:
                practitioners.append({"name": name or role[:60], "role": role})
        links = []
        seen_links = set()
        for item in (value.get("links") or [])[:MAX_ITEMS]:
            if isinstance(item, str):
                name = _clean_text(item, 120)
                entry_id, kind_label = "", ""
            elif isinstance(item, Mapping):
                name = _clean_text(item.get("name"), 120)
                entry_id = _clean_text(item.get("id"), 100)
                kind_label = _clean_text(item.get("kind_label"), 60)
            else:
                continue
            key = (entry_id or name).casefold()
            if not name or key in seen_links:
                continue
            seen_links.add(key)
            links.append({"id": entry_id, "name": name, "kind_label": kind_label})
        return {
            "kind": "magic_system",
            "summary": summary,
            "sources": sources,
            "rules": rules,
            "costs": costs,
            "practitioners": practitioners,
            "links": links,
        }

    if kind == "pantheon":
        deities: List[Dict[str, Any]] = []
        seen_ids = set()
        for idx, item in enumerate((value.get("deities") or [])[:MAX_ITEMS], 1):
            if not isinstance(item, Mapping):
                continue
            name = _clean_text(item.get("name"), 140)
            if not name:
                continue
            did = _clean_id(item.get("id"), f"d{idx}")
            while did in seen_ids:
                did = f"{did}_{idx}"
            seen_ids.add(did)
            deities.append({
                "id": did,
                "name": name,
                "domains": _clean_domains(item.get("domains")),
                "epithet": _clean_text(item.get("epithet"), 160),
                "parent": str(item.get("parent") or "").strip(),
            })
        _break_cycles(deities, "parent")
        valid_ids = {row["id"] for row in deities}
        relationships: List[Dict[str, Any]] = []
        seen_rel = set()
        for item in (value.get("relationships") or [])[:MAX_RELATIONS]:
            if not isinstance(item, Mapping):
                continue
            src = str(item.get("source") or "").strip()
            dst = str(item.get("target") or "").strip()
            rel = _clean_text(item.get("relation"), 60) or "allied with"
            note = _clean_text(item.get("note"), 200)
            if src not in valid_ids or dst not in valid_ids or src == dst:
                continue
            key = (src, dst, rel.casefold())
            if key in seen_rel:
                continue
            seen_rel.add(key)
            relationships.append({"source": src, "target": dst, "relation": rel, "note": note})
        return {
            "kind": "pantheon",
            "summary": summary,
            "deities": deities,
            "relationships": relationships,
        }

    # faction_chart
    offices: List[Dict[str, Any]] = []
    seen_ids = set()
    for idx, item in enumerate((value.get("offices") or [])[:MAX_ITEMS], 1):
        if not isinstance(item, Mapping):
            continue
        office = _clean_text(item.get("office"), 140)
        rank = _clean_text(item.get("rank"), 100)
        holder = _clean_text(item.get("holder"), 140)
        if not (office or rank or holder):
            continue
        oid = _clean_id(item.get("id"), f"o{idx}")
        while oid in seen_ids:
            oid = f"{oid}_{idx}"
        seen_ids.add(oid)
        offices.append({
            "id": oid,
            "rank": rank,
            "office": office or rank or holder,
            "holder": holder,
            "reports_to": str(item.get("reports_to") or "").strip(),
            "note": _clean_text(item.get("note"), 240),
        })
    _break_cycles(offices, "reports_to")
    return {
        "kind": "faction_chart",
        "summary": summary,
        "offices": offices,
    }


def _wiki_ref(name: str) -> str:
    text = str(name or "").strip()
    if not text:
        return ""
    return text if "[[" in text and "]]" in text else f"[[{text}]]"


def render_markdown(title: str, structured: Mapping[str, Any], *,
                    scope: Optional[Mapping[str, Any]] = None) -> str:
    """Render a clean Markdown lore page with [[ ]] links from structured data."""
    clean = clean_structured(structured)
    heading = _clean_text(title, 120) or "Untitled"
    lines: List[str] = [f"# {heading}"]
    if not clean:
        return "\n".join(lines) + "\n"
    if clean.get("summary"):
        lines += ["", clean["summary"]]

    kind = clean["kind"]
    if kind == "magic_system":
        if clean["sources"]:
            lines += ["", "## Sources", ""]
            for row in clean["sources"]:
                lines.append(f"- **{row['name']}**: {row['detail']}" if row["detail"] else f"- **{row['name']}**")
        if clean["rules"]:
            lines += ["", "## Rules", ""]
            lines.extend(f"- {rule}" for rule in clean["rules"])
        if clean["costs"]:
            lines += ["", "## Costs and limits", ""]
            lines.extend(f"- {cost}" for cost in clean["costs"])
        if clean["practitioners"]:
            lines += ["", "## Practitioners", ""]
            for row in clean["practitioners"]:
                lines.append(f"- **{row['name']}** — {row['role']}" if row["role"] else f"- **{row['name']}**")
        linked = list(clean["links"])
        if scope and isinstance(scope.get("entries"), list):
            seen = {(item.get("id") or item["name"]).casefold() for item in linked}
            for entry in scope["entries"]:
                name = _clean_text(entry.get("name"), 120)
                eid = _clean_text(entry.get("id"), 100)
                if name and (eid or name).casefold() not in seen:
                    seen.add((eid or name).casefold())
                    linked.append({"id": eid, "name": name, "kind_label": _clean_text(entry.get("kind_label"), 60)})
        if linked:
            lines += ["", "## Places and peoples", ""]
            for item in linked:
                suffix = f" ({item['kind_label']})" if item.get("kind_label") else ""
                lines.append(f"- {_wiki_ref(item['name'])}{suffix}")

    elif kind == "pantheon":
        by_id = {row["id"]: row for row in clean["deities"]}
        if clean["deities"]:
            lines += ["", "## Deities", ""]
            for row in clean["deities"]:
                bits = [f"**{row['name']}**"]
                if row["epithet"]:
                    bits.append(f"({row['epithet']})")
                if row["domains"]:
                    bits.append("— " + ", ".join(row["domains"]))
                if row["parent"] and row["parent"] in by_id:
                    bits.append(f"[under {by_id[row['parent']]['name']}]")
                lines.append("- " + " ".join(bits))
        if clean["relationships"]:
            lines += ["", "## Relationships", ""]
            for rel in clean["relationships"]:
                src = by_id[rel["source"]]["name"]
                dst = by_id[rel["target"]]["name"]
                note = f": {rel['note']}" if rel["note"] else ""
                lines.append(f"- {src} — {rel['relation']} — {dst}{note}")

    elif kind == "faction_chart":
        by_id = {row["id"]: row for row in clean["offices"]}
        if clean["offices"]:
            lines += ["", "## Ranks and offices", ""]
            for row in clean["offices"]:
                bits = []
                if row["rank"]:
                    bits.append(f"[{row['rank']}]")
                bits.append(f"**{row['office']}**")
                if row["holder"]:
                    bits.append(f"— {row['holder']}")
                if row["reports_to"] and row["reports_to"] in by_id:
                    bits.append(f"(reports to {by_id[row['reports_to']]['office']})")
                if row["note"]:
                    bits.append(f"· {row['note']}")
                lines.append("- " + " ".join(bits))

    return "\n".join(lines) + "\n"


def infobox_fields(structured: Any) -> Dict[str, str]:
    """Derive standard infobox fields from a structured lore entry."""
    clean = clean_structured(structured)
    if not clean:
        return {}
    kind = clean["kind"]
    fields: Dict[str, str] = {}
    if kind == "magic_system":
        if clean["sources"]:
            fields["Source"] = ", ".join(row["name"] for row in clean["sources"][:5])
        if clean["costs"]:
            fields["Cost"] = "; ".join(clean["costs"][:3])
        if clean["practitioners"]:
            fields["Who uses it"] = ", ".join(row["name"] for row in clean["practitioners"][:5])
        if clean["rules"]:
            fields["Limits"] = "; ".join(clean["rules"][:3])
    elif kind == "pantheon":
        if clean["deities"]:
            names = [row["name"] for row in clean["deities"]]
            extra = f" (+{len(names) - 6})" if len(names) > 6 else ""
            fields["Worshipped"] = ", ".join(names[:6]) + extra
    elif kind == "faction_chart":
        roots = [row for row in clean["offices"] if not row["reports_to"]]
        leaders = [row["holder"] or row["office"] for row in (roots or clean["offices"])[:3] if (row["holder"] or row["office"])]
        if leaders:
            fields["Leader"] = ", ".join(leaders)
        if clean["offices"]:
            fields["Members"] = f"{len(clean['offices'])} office" + ("" if len(clean["offices"]) == 1 else "s")
    return fields


def search_terms(structured: Any) -> str:
    """Flattened searchable text covering every structured field."""
    clean = clean_structured(structured)
    if not clean:
        return ""
    parts: List[str] = [KIND_LABELS[clean["kind"]], clean.get("summary") or ""]
    kind = clean["kind"]
    if kind == "magic_system":
        for row in clean["sources"]:
            parts.extend((row["name"], row["detail"]))
        parts.extend(clean["rules"])
        parts.extend(clean["costs"])
        for row in clean["practitioners"]:
            parts.extend((row["name"], row["role"]))
        for row in clean["links"]:
            parts.append(row["name"])
    elif kind == "pantheon":
        for row in clean["deities"]:
            parts.extend((row["name"], row["epithet"], *row["domains"]))
        for rel in clean["relationships"]:
            parts.extend((rel["relation"], rel["note"]))
    elif kind == "faction_chart":
        for row in clean["offices"]:
            parts.extend((row["rank"], row["office"], row["holder"], row["note"]))
    text = " ".join(part for part in parts if part)
    return _WIKI_LINK_RE.sub(lambda m: m.group(2) or m.group(1), text)


def build_tree(rows: List[Dict[str, Any]], parent_key: str) -> List[Dict[str, Any]]:
    """Build nested root nodes with recursive ``children`` lists."""
    by_id = {row["id"]: {**row, "children": []} for row in rows}
    roots: List[Dict[str, Any]] = []
    for row in rows:
        node = by_id[row["id"]]
        parent_id = row.get(parent_key) or ""
        if parent_id and parent_id in by_id and parent_id != row["id"]:
            by_id[parent_id]["children"].append(node)
        else:
            roots.append(node)
    return roots


def dossier_payload(structured: Any) -> Optional[Dict[str, Any]]:
    """Structured data shaped for Compendium dossier rendering (trees & charts)."""
    clean = clean_structured(structured)
    if not clean:
        return None
    kind = clean["kind"]
    out: Dict[str, Any] = {
        "kind": kind,
        "label": KIND_LABELS[kind],
        "summary": clean["summary"],
    }
    if kind == "magic_system":
        out.update(
            sources=clean["sources"],
            rules=clean["rules"],
            costs=clean["costs"],
            practitioners=clean["practitioners"],
            links=clean["links"],
        )
    elif kind == "pantheon":
        by_id = {row["id"]: row["name"] for row in clean["deities"]}
        out.update(
            deities=clean["deities"],
            tree=build_tree(clean["deities"], "parent"),
            relationships=[
                {**rel, "source_name": by_id.get(rel["source"], rel["source"]),
                 "target_name": by_id.get(rel["target"], rel["target"])}
                for rel in clean["relationships"]
            ],
        )
    elif kind == "faction_chart":
        out.update(
            offices=clean["offices"],
            tree=build_tree(clean["offices"], "reports_to"),
        )
    return out

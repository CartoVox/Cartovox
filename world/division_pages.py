"""Division pages for the Compendium vault: a page for each province and for each
county, barony and so on below it, in a world divided deeper than its
provinces (world/divisions.py).

A realm page lists its provinces; a world divided two, three or four levels
deep has thousands of divisions more, and an author writing about a barony
wants somewhere to write. Each division gets a page in
``codex/_generated/divisions/``: what it is part of, its seat, its
settlements, its size and the author's description, and links to the parts
it is divided into. ``Divisions.md`` beside the other generated pages lists
every realm's provinces and their first parts. A world divided only into
provinces writes none of this, so its vault is as it was.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence

#: The most settlements a page names before it counts the rest.
MAX_SETTLEMENTS = 40


def _slug(name: str) -> str:
    # The vault's own file naming (world/codex.py), so links resolve alike.
    return "".join(c for c in name if c.isalnum() or c in (" ", "_", "-")).strip()


def _link(target: str, name: str) -> str:
    return f"[[{target}]]" if target == name else f"[[{target}|{name.replace('|', '-')}]]"


def _read_overrides(world_dir: str) -> Mapping[str, Any]:
    try:
        from .manifest import load_json
        value = load_json(os.path.join(world_dir, "lore_overrides.json"))
    except (OSError, ValueError):
        return {}
    return (value.get("provinces") or {}) if isinstance(value, dict) else {}


def _rows(world_dir: str, lore: Mapping[str, Any], stats: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every province and deeper division, named as the lore now names them;
    empty for a world divided only into provinces."""
    from . import divisions
    geometry = divisions.read(world_dir)
    if not geometry or not geometry.get("levels"):
        return []
    deeper = divisions.apply(divisions.rows_of(geometry), _read_overrides(world_dir),
                             stats.get("names") or {}, lore)
    provinces = [dict(row, level=1) for row in lore.get("provinces") or []
                 if isinstance(row, Mapping) and row.get("id")]
    return provinces + deeper


def _page_names(rows: Sequence[Mapping[str, Any]], taken: set) -> Dict[str, str]:
    """A file name for each division: its name, or its name and id where two
    divisions (or a division and another vault page) share one."""
    from .codex import page_stem
    names: Dict[str, str] = {}
    for row in sorted(rows, key=lambda item: str(item["id"])):
        base = page_stem(str(row.get("name") or row["id"]), "divisions") or str(row["id"])
        name = base if base.casefold() not in taken else f"{base} ({row['id']})"
        taken.add(name.casefold())
        names[str(row["id"])] = name
    return names


def _pages_for(rows: Sequence[Mapping[str, Any]], lore: Mapping[str, Any],
               stats: Mapping[str, Any]) -> Dict[str, str]:
    """Each division's page name. Realm and settlement pages keep their
    names; a division that would share one gives way."""
    city_names = (stats.get("names") or {}).get("cities") or {}
    realms = [str(row.get("name") or "") for row in lore.get("realms") or [] if isinstance(row, Mapping)]
    taken = {name.casefold() for name in realms + [str(v) for v in city_names.values()] if name}
    return _page_names(rows, taken)


def chains_of(rows: Sequence[Mapping[str, Any]]) -> Dict[str, List[Mapping[str, Any]]]:
    """Each settlement's divisions, the province first and each level below
    it after: the rows whose ``settlements`` list names it."""
    chains: Dict[str, List[Mapping[str, Any]]] = {}
    for row in sorted(rows, key=lambda row: int(row.get("level") or 1)):
        for fid in row.get("settlements") or []:
            chains.setdefault(str(fid), []).append(row)
    return chains


def vault_divisions(world_dir: str, lore: Mapping[str, Any],
                    stats: Mapping[str, Any]) -> Dict[str, Any]:
    """What the vault says of a world divided deeper than its provinces: every
    division (``rows``), each one's page name (``pages``), how many lie below
    the provinces (``deeper``), and each settlement's chain of divisions
    (``chains``: settlement id to the province and every level below it,
    each with its term word, name, page and a link that resolves). Empty for
    a world divided only into provinces, so its pages are as they were."""
    from .divisions import term_word
    rows = _rows(world_dir, lore, stats)
    if not rows:
        return {}
    pages = _pages_for(rows, lore, stats)
    chains = {}
    for fid, chain in chains_of(rows).items():
        chains[fid] = [{"id": str(row["id"]), "level": int(row.get("level") or 1),
                        "word": term_word(str(row.get("term") or "Province of {}")),
                        "name": str(row.get("name") or row["id"]), "page": pages[str(row["id"])],
                        "link": _link(pages[str(row["id"])], str(row.get("name") or row["id"])),
                        "seat": str(row.get("seat_id") or "") == fid, "authored": bool(row.get("authored"))}
                       for row in chain]
    return {"rows": rows, "pages": pages, "chains": chains,
            "deeper": sum(1 for row in rows if int(row.get("level") or 1) > 1)}


def write_division_pages(generated_dir: str, world_dir: str, lore: Mapping[str, Any],
                         stats: Mapping[str, Any], divided: Optional[Mapping[str, Any]] = None) -> int:
    """Write the division pages and their index; returns how many pages.
    ``divided`` is ``vault_divisions`` already read, when the caller has it."""
    from .codex import vault_folder, vault_page
    from .divisions import plural, term_word
    divided = vault_divisions(world_dir, lore, stats) if divided is None else divided
    rows = divided.get("rows") or []
    if not rows:
        return 0
    city_names = (stats.get("names") or {}).get("cities") or {}
    described = {str(entry.get("id") or "") for entry in lore.get("settlements") or []
                 if isinstance(entry, Mapping)}
    realms = {str(row.get("id")): str(row.get("name") or "") for row in lore.get("realms") or []
              if isinstance(row, Mapping)}
    pages = divided["pages"]
    by_id = {str(row["id"]): row for row in rows}
    parts: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        parent = str(row.get("parent_id") or row.get("realm_id") or "")
        parts.setdefault(parent, []).append(row)

    def division_link(row: Mapping[str, Any]) -> str:
        return _link(pages[str(row["id"])], str(row.get("name") or row["id"]))

    def settlement(fid: str) -> str:
        name = str(city_names.get(fid) or fid)
        # Capitals and regional centres have pages; a town once written about.
        return f"[[{name}]]" if fid[:1] in ("C", "s") or fid in described else name

    folder = os.path.join(generated_dir, "divisions")
    vault_folder(folder)
    for row in rows:
        fid = str(row["id"])
        word = term_word(str(row.get("term") or "Province of {}"))
        realm = realms.get(str(row.get("realm_id")), "") or str(row.get("realm_name") or "")
        parent = by_id.get(str(row.get("parent_id") or ""))
        front = ["---", f"kind: {json.dumps(word, ensure_ascii=False)}",
                 f"division_id: {json.dumps(fid)}", f"level: {int(row.get('level') or 1)}"]
        if realm:
            front.append(f"realm: {json.dumps(realm, ensure_ascii=False)}")
        front.append("---")
        lines = front + ["", f"# {row.get('name') or fid}", ""]
        within = f"A {word.lower()} of " + (division_link(parent) + (f", in [[{realm}]]" if realm else "")
                                            if parent else (f"[[{realm}]]" if realm else "its realm"))
        seat_id = str(row.get("seat_id") or "")
        seat = (f"the manor of {row.get('seat')}" if row.get("manor")
                else settlement(seat_id) if seat_id else str(row.get("seat") or ""))
        lines.append(f"{within}, seated at {seat}" + (" (the capital)" if row.get("capital") else "") + ".")
        lines.append("")
        share = row.get("share_pct")
        lines.append(f"- **Area**: {int(row.get('area_km2') or 0):,} km²"
                     + (f" ({float(share):g}% of {'the ' + term_word(str(parent.get('term'))).lower() if parent else 'the realm'})"
                        if share is not None else ""))
        held = [str(item) for item in row.get("settlements") or []]
        if held:
            shown = ", ".join(settlement(item) for item in held[:MAX_SETTLEMENTS])
            more = len(held) - MAX_SETTLEMENTS
            lines.append(f"- **Settlements** ({len(held)}): {shown}" + (f", and {more} more" if more > 0 else ""))
        if row.get("description"):
            lines += ["", str(row["description"])]
        inner = parts.get(fid) or []
        if inner:
            inner_word = plural(term_word(str(inner[0].get("term") or ""))).lower()
            lines += ["", f"## Divided into {len(inner)} {inner_word}", ""]
            for child in sorted(inner, key=lambda item: (not item.get("capital"), -int(item.get("area_km2") or 0))):
                count = len(child.get("settlements") or [])
                lines.append(f"- {division_link(child)} — {int(child.get('area_km2') or 0):,} km², "
                             f"{count} settlement{'' if count == 1 else 's'}")
        lines += ["", "---", "[[Divisions]]" + (f" | [[{realm}]]" if realm else "")]
        with vault_page(os.path.join(folder, f"{pages[fid]}.md")) as handle:
            handle.write("\n".join(lines))

    # The index: each realm's provinces and their first parts; deeper
    # levels are a click further, from their parent's page.
    index = ["# Divisions", "", "Every realm's provinces and the parts they are divided into, "
             "in each realm's own words. Deeper levels are listed on their parent's page.", ""]
    for realm_id, name in realms.items():
        provinces = sorted(parts.get(realm_id) or [], key=lambda item: (not item.get("capital"),
                                                                      -float(item.get("share_pct") or 0)))
        provinces = [row for row in provinces if int(row.get("level") or 1) == 1]
        if not provinces:
            continue
        index += [f"## [[{name}]]", ""]
        for row in provinces:
            index.append(f"- {division_link(row)}")
            for child in sorted(parts.get(str(row["id"])) or [], key=lambda item: -int(item.get("area_km2") or 0)):
                index.append(f"  - {division_link(child)}")
        index.append("")
    with vault_page(os.path.join(generated_dir, "Divisions.md")) as handle:
        handle.write("\n".join(index).rstrip() + "\n")
    return len(rows)

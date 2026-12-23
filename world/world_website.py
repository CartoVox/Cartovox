"""Publish a multi-page, themeable static world website with no backend.

Reuses ``world/offline_web_map.py``'s bounded tile pyramid (up to its raised
``MAX_LEVEL``), renders searchable Compendium wiki pages with resolved
``[[ ]]`` links, a Chronicle timeline, and interactive family, pantheon and
faction org-chart graphs. Works directly from a local folder (``file://``)
or static hosts such as GitHub Pages, Netlify and itch.io.
"""
from __future__ import annotations

import html
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from . import map_tiles, offline_web_map as owm, website_pictures
from .inline_text import html_line, join_breaks
from .manifest import load_world_brief, read_json
from .ui_text import Text, say
from .web_assets import WebAssets

THEMES: Tuple[str, ...] = ("parchment", "atlas-day", "atlas-dark", "midnight")
DEFAULT_THEME = "parchment"
DEFAULT_MAX_LEVEL = 3

_WIKI_LINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slug(text: str, taken: set) -> str:
    base = _SLUG_RE.sub("-", str(text or "").lower()).strip("-")[:56] or "page"
    candidate = base
    n = 2
    while candidate in taken:
        candidate = f"{base}-{n}"
        n += 1
    taken.add(candidate)
    return candidate


def _clean_theme(theme: Any) -> str:
    val = str(theme or DEFAULT_THEME).strip().lower()
    return val if val in THEMES else DEFAULT_THEME


def _clean_level(max_level: Any) -> int:
    if max_level is None:
        return min(DEFAULT_MAX_LEVEL, owm.MAX_LEVEL)
    try:
        value = int(max_level)
    except (TypeError, ValueError):
        return min(DEFAULT_MAX_LEVEL, owm.MAX_LEVEL)
    return max(0, min(owm.MAX_LEVEL, value))


def _pages_and_places(world_dir: str, campaign: Optional[Mapping[str, Any]], *, language: str = "en",
                      told: bool = False) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], float]:
    """Collect wiki pages and map pins respecting the player-safe boundary.

    ``told`` also fills the pages of rivers, seas, ranges and the like with
    their facts and every page with its linked places (world/website_nature.py);
    an estimate only counts the pages."""
    from .lore_scope import catalog as lore_catalog
    from .player_vault import hidden_names, player_fields, player_text, player_value
    from .lore_structured import dossier_payload, search_terms as structured_terms

    taken: set = set()
    pages: List[Dict[str, Any]] = []
    places: List[Dict[str, Any]] = []

    raw_places, radius = owm._places(world_dir, campaign, ids=True)
    from . import website_nature
    from .region_share import home_map
    home = home_map(world_dir)
    nature = website_nature.Nature(world_dir, campaign.get("fog") if campaign is not None else None, radius, home)
    for row in website_nature.entries(world_dir, nature, {str(row.get("id")) for row in raw_places},
                                      players=campaign is not None):
        raw_places.append({**row, "search": "", **({"at": owm._at(home, row)} if home is not None else {})})
    for row in raw_places:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        slug = _slug(name, taken)
        desc = str(row.get("description") or "").strip()
        page = {
            "id": str(row.get("id") or ""),
            "slug": slug,
            "name": name,
            "kind_label": str(row.get("kind_label") or "Place"),
            "subtitle": str(row.get("subtitle") or ""),
            "body": desc,
            "lat": row.get("lat"),
            "lon": row.get("lon"),
            "place_index": len(places),
            "tags": [],
            "facts": [],
            "structured": None,
            "pictures": website_pictures.of_vault_page(row["folder"], desc) if row.get("folder") else None,
            "search": " ".join(filter(None, [
                name, row.get("kind_label"), row.get("subtitle"), row.get("search"),
                _words(website_pictures.without(desc)),
            ])).lower(),
        }
        pages.append(page)
        places.append({
            "name": name,
            "kind_label": page["kind_label"],
            "subtitle": page["subtitle"],
            "lat": row.get("lat"),
            "lon": row.get("lon"),
            "slug": slug,
            "search": page["search"],
            **({"at": row["at"]} if row.get("at") else {}),
        })

    if told:
        _link_pages(world_dir, nature, pages, campaign, language)

    # Author lore entries (structured magic systems, pantheons, org charts, notes).
    try:
        entries = lore_catalog(world_dir, text=True).get("entries") or []
    except Exception:  # noqa: BLE001
        entries = []
    if campaign is not None:
        # The pages shared with the players, as the player vault gives them:
        # a page can be shared and still name a place they have not found.
        entries = [row for row in entries if row.get("players")]
        hidden = hidden_names(world_dir, campaign) if entries else set()
        entries = [{**row, "shown": website_pictures.of_entry(row, hidden),
                    "text": player_text(row.get("text"), hidden),
                    "structured": player_value(row.get("structured"), hidden),
                    "fields": player_fields(row.get("fields"), hidden),
                    "scope": player_value(row.get("scope") or {}, hidden),
                    "tags": [tag for tag in row.get("tags") or () if not _tag_names(tag, hidden)]} for row in entries]
    for row in entries:
        body = str(row.get("text") or "")
        name = str(row.get("title") or "").strip()
        if not name:
            continue
        slug = _slug(name, taken)
        structured = dossier_payload(row.get("structured"))
        facts = [{"label": str(k), "value": str(v)} for k, v in (row.get("fields") or {}).items() if v]
        scope_label = (row.get("scope") or {}).get("label") or ""
        if scope_label:
            facts.insert(0, {"label": "Applies to", "value": scope_label})
        pages.append({
            "slug": slug,
            "name": name,
            "kind_label": str(row.get("category_label") or "Lore"),
            "subtitle": f"{row.get('category_label') or 'Lore'} · {scope_label}" if scope_label else str(row.get("category_label") or "Lore"),
            "body": body,
            "lat": None,
            "lon": None,
            "place_index": None,
            "tags": list(row.get("tags") or []),
            "facts": facts,
            "structured": structured,
            "pictures": row["shown"] if "shown" in row else website_pictures.of_entry(row),
            "search": " ".join(filter(None, [
                name, row.get("category_label"), scope_label,
                structured_terms(row.get("structured")),
                " ".join(row.get("tags") or ()),
                _words(website_pictures.without(body)),
            ])).lower(),
        })
    return pages, places, radius


def _tag_names(tag: str, names: Any) -> bool:
    """Whether a tag holds one of ``names``; a tag has dashes where a name has spaces."""
    def plain(text: Any) -> str:
        return f" {' '.join(re.split(r'[\W_]+', str(text).casefold())).strip()} "
    said = plain(tag)
    return any(plain(name).strip() and plain(name) in said for name in names)


def _link_pages(world_dir: str, nature: Any, pages: List[Dict[str, Any]],
                campaign: Optional[Mapping[str, Any]], language: str) -> None:
    """The facts of the natural features' pages, and each page's linked
    places (``linked``: ``[(heading, [(name, slug)])]``), only ever to pages
    the site has."""
    from . import website_nature
    known = {page["id"]: page for page in pages if page["id"]}
    players = campaign is not None
    links = nature.links([page for key, page in known.items() if key.startswith(("cities:", "regionplaces:"))],
                         peoples=not players)
    for key, groups in links.items():
        page = known.get(key)
        if page is None:
            continue
        rows = []
        for kind, heading in website_nature.LINKED.items():
            found = [known[other] for other in groups.get(kind, ()) if other in known]
            if found:
                rows.append((say(heading, language), [(other["name"], other["slug"])
                                                      for other in found[:website_nature.MAX_LINKS]]))
        page["linked"] = rows
        page["linked_title"] = say(website_nature.TITLES.get(key.split(":", 1)[0], website_nature.TITLE), language)
    unknown = website_nature.unknown_names(world_dir, nature, {page["name"] for page in pages}) if players else ()
    told = website_nature.told(world_dir, nature, [key for key in known if key.split(":", 1)[0] in website_nature.KINDS],
                               players=players, unknown=unknown, language=language)
    for key, record in told.items():
        known[key].update(facts=record["facts"], said=record["said"], sections=record["sections"],
                          caveats=record["caveats"])


def _words(text: str) -> str:
    """Every word of ``text`` once, for the site's search."""
    return " ".join(dict.fromkeys(str(text or "").lower().split()))


def _timeline_events(world_dir: str, campaign: Optional[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """Chronicle and world timeline events, strictly player-safe when campaign is set."""
    if campaign is not None:
        return owm._timeline(world_dir, campaign)
    events = list(owm._timeline(world_dir, None))
    seen = {(e.get("date", ""), e.get("title", "")).lower() if False else (str(e.get("date", "")).lower(), str(e.get("title", "")).lower()) for e in events}
    chronicle = read_json(os.path.join(world_dir, "historical_map.json"), {}) or {}
    from .calendar_eras import era_title as titled, label, load as load_reckoning
    from .history_years import reader_era
    # The history's years as the world's calendar writes them; unset, as counted.
    reckoning = load_reckoning(world_dir)
    for era in chronicle.get("eras") or ():
        if not isinstance(era, Mapping):
            continue
        era = reader_era(era, reckoning)
        era_title = titled(reckoning, era.get("title") or era.get("name") or "")
        for ev in era.get("events") or ():
            if not isinstance(ev, Mapping):
                continue
            title = str(ev.get("title") or ev.get("event") or "").strip()
            if not title:
                continue
            date = label(reckoning, ev["year"]) if ev.get("year") is not None else str(ev.get("date") or "")
            key = (date.lower(), title.lower())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "title": title,
                "date": date,
                "context": era_title,
                "summary": str(ev.get("description") or ev.get("summary") or "").strip(),
            })
    return events


def _family_graphs(world_dir: str, campaign: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Family trees from character pages (omitted in player-safe mode to prevent spoilers)."""
    if campaign is not None:
        return []
    try:
        from .family import graph as family_graph
        from .manuscript import characters as ms_chars
        rows = ms_chars.list_characters(world_dir)
    except Exception:  # noqa: BLE001
        return []
    if not rows:
        return []
    g = family_graph(rows)
    people = g.get("people") or {}
    parents_map = g.get("parents") or {}
    spouses_map = g.get("spouses") or {}
    if not parents_map and not spouses_map:
        return []
    # Group connected components into named house/family trees.
    adj: Dict[str, set] = {pid: set() for pid in people}
    for child, ps in parents_map.items():
        for p in ps:
            adj.setdefault(child, set()).add(p)
            adj.setdefault(p, set()).add(child)
    for pid, sps in spouses_map.items():
        for sp in sps:
            adj.setdefault(pid, set()).add(sp)
            adj.setdefault(sp, set()).add(pid)
    visited = set()
    trees = []
    for pid in sorted(people):
        if pid in visited or not adj.get(pid):
            continue
        comp = []
        stack = [pid]
        while stack:
            cur = stack.pop()
            if cur in visited:
                continue
            visited.add(cur)
            comp.append(cur)
            stack.extend(adj.get(cur, ()))
        comp_set = set(comp)
        houses = [people[c]["house"] for c in comp if people[c].get("house")]
        label = f"House {houses[0]}" if houses else f"Family of {people[comp[0]]['name']}"
        roots = [c for c in sorted(comp) if not (set(parents_map.get(c, ())) & comp_set)]
        if not roots:
            roots = [sorted(comp)[0]]

        def build_node(node_id: str, seen_branch: set) -> Dict[str, Any]:
            p = people[node_id]
            kids = [k for k in sorted(comp) if node_id in parents_map.get(k, ()) and k not in seen_branch]
            return {
                "id": node_id,
                "name": p["name"],
                "house": p.get("house") or "",
                "dates": " – ".join(x for x in (p.get("born"), p.get("died")) if x),
                "spouses": [people[s]["name"] for s in spouses_map.get(node_id, ()) if s in people],
                "children": [build_node(k, seen_branch | {k}) for k in kids],
            }

        trees.append({
            "kind": "family",
            "title": label,
            "tree": [build_node(r, {r}) for r in roots],
        })
    return trees


def _graphs(world_dir: str, pages: List[Dict[str, Any]], campaign: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    graphs: List[Dict[str, Any]] = []
    graphs.extend(_family_graphs(world_dir, campaign))
    for page in pages:
        st = page.get("structured")
        if st and st.get("kind") in ("pantheon", "faction_chart"):
            graphs.append({
                "kind": st["kind"],
                "title": page["name"],
                "slug": page["slug"],
                "structured": st,
            })
    return graphs


def estimate(world_dir: str, *, players: bool = False, campaign_id: Optional[str] = None,
             max_level: Any = DEFAULT_MAX_LEVEL) -> Dict[str, Any]:
    """Estimate output size, tile count, wiki pages and graphs before export."""
    campaign = owm._campaign(world_dir, campaign_id) if players else None
    top = _clean_level(max_level)
    tile_est = owm.estimate(world_dir, for_players=players, campaign_id=campaign_id, max_level=top)
    pages, _places, _radius = _pages_and_places(world_dir, campaign)
    timeline = _timeline_events(world_dir, campaign)
    graphs = _graphs(world_dir, pages, campaign)
    # A picture at a reader's size is about 160 KB.
    drawn = sum(len((page.get("pictures") or {}).get("files") or ()) for page in pages)
    extra_mib = round((drawn * 160 + len(pages) * 4 + len(timeline) * 0.2 + 64) / 1024, 2)
    return {
        **tile_est,
        "pages": len(pages),
        "page_sample": [page["name"] for page in pages[:12]],
        "timeline": len(timeline),
        "graphs": len(graphs),
        "low_mib": round(tile_est["low_mib"] + extra_mib, 1),
        "high_mib": max(2, round(tile_est["high_mib"] + extra_mib * 2)),
    }


def _render_inline(text: str, name_to_slug: Mapping[str, str], prefix: str = "", pictures: Any = None) -> str:
    raw = str(text or "").replace("\ue100", "").replace("\ue101", "")
    links: List[str] = []

    def keep(made: str) -> str:
        links.append(made)
        return f"\ue100{len(links) - 1}\ue101"

    raw = pictures.inline(raw, keep) if pictures is not None else website_pictures.without(raw)

    def link(match: re.Match) -> str:
        target = match.group(1).strip()
        label = html.escape((match.group(2) or target).strip())
        slug = name_to_slug.get(target.casefold())
        return keep(f'<a class="wikilink" href="{prefix}{html.escape(slug)}.html">{label}</a>' if slug
                    else f'<span class="wikilink is-plain">{label}</span>')

    made = html_line(_WIKI_LINK_RE.sub(link, raw))
    return re.sub("\ue100(\\d+)\ue101", lambda match: links[int(match[1])], made)


_TABLE_RULE_RE = re.compile(r"^\|?[ \t]*:?-{2,}:?[ \t]*(?:\|[ \t]*:?-{2,}:?[ \t]*)*\|?$")


def _table_cells(line: str) -> List[str]:
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|"))]


def _markdown_to_html(body: str, name_to_slug: Mapping[str, str], prefix: str = "", pictures: Any = None) -> str:
    """A Compendium page's text for readers: its properties, the prompts for
    pages nobody has written yet, and headings with nothing under them are
    the author's tools and stay in the vault."""
    from .vault_sync import PLACEHOLDERS
    text = re.sub(r"\A---[ \t]*\n.*?\n---[ \t]*(?:\n|\Z)", "", str(body or "").replace("\r\n", "\n"), flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    lines = [line.strip() for line in join_breaks(text).splitlines()]
    blocks: List[Tuple[int, str]] = []          # (heading level or 0, html)
    index = 0

    def inline(value: str) -> str:
        return _render_inline(value.strip(), name_to_slug, prefix, pictures)

    def run(pattern: str) -> List[str]:
        """The neighbouring lines from here that match, without their mark."""
        nonlocal index
        found = []
        while index < len(lines) and re.match(pattern, lines[index]):
            found.append(re.sub(pattern, "", lines[index], count=1))
            index += 1
        return found

    while index < len(lines):
        line = lines[index]
        heading = re.match(r"^(#{1,6})\s+(.*?)\s*#*$", line)
        if not line or line in PLACEHOLDERS or re.fullmatch(r"(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,}", line):
            index += 1
        elif heading:
            level = len(heading[1])
            if level > 1:                       # The page's h1 already renders the title.
                blocks.append((level, f"<h{level}>{inline(heading[2])}</h{level}>"))
            index += 1
        elif re.match(r"^[-*+]\s+", line):
            blocks.append((0, "<ul>\n" + "\n".join(f"<li>{inline(row)}</li>" for row in run(r"^[-*+]\s+")) + "\n</ul>"))
        elif re.match(r"^\d+[.)]\s+", line):
            start = int(re.match(r"\d+", line)[0])
            blocks.append((0, f'<ol{f" start={chr(34)}{start}{chr(34)}" if start != 1 else ""}>\n'
                           + "\n".join(f"<li>{inline(row)}</li>" for row in run(r"^\d+[.)]\s+")) + "\n</ol>"))
        elif line.startswith(">"):
            blocks.append((0, "<blockquote>" + "".join(
                f"<p>{inline(row)}</p>" for row in run(r"^>\s?") if row.strip()) + "</blockquote>"))
        elif line.startswith("|") and index + 1 < len(lines) and _TABLE_RULE_RE.match(lines[index + 1]):
            head = "".join(f"<th>{inline(cell)}</th>" for cell in _table_cells(line))
            index += 2
            rows = []
            while index < len(lines) and lines[index].startswith("|"):
                rows.append("<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in _table_cells(lines[index])) + "</tr>")
                index += 1
            blocks.append((0, f'<div class="table-scroll"><table><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'))
        else:
            alone = pictures.alone(line) if pictures is not None else None
            made = inline(line) if alone is None else ""
            if alone or made.strip():
                blocks.append((0, alone or f"<p>{made}</p>"))
            index += 1
    out: List[Tuple[int, str]] = []
    for level, made in reversed(blocks):
        # Read from the end, so a heading over only empty headings goes too.
        if not level or (out and not 0 < out[-1][0] <= level):
            out.append((level, made))
    return "\n".join(made for _level, made in reversed(out))


def _structured_html(st: Mapping[str, Any], name_to_slug: Mapping[str, str], prefix: str = "") -> str:
    kind = st.get("kind")
    if kind == "magic_system":
        sections = []
        if st.get("sources"):
            items = "".join(f"<li><strong>{_render_inline(r['name'], name_to_slug, prefix)}</strong>"
                            + (f" — {_render_inline(r['detail'], name_to_slug, prefix)}" if r.get("detail") else "")
                            + "</li>" for r in st["sources"])
            sections.append(f'<div class="card"><h3>Sources</h3><ul>{items}</ul></div>')
        if st.get("rules"):
            items = "".join(f"<li>{_render_inline(r, name_to_slug, prefix)}</li>" for r in st["rules"])
            sections.append(f'<div class="card"><h3>Rules</h3><ul>{items}</ul></div>')
        if st.get("costs"):
            items = "".join(f"<li>{_render_inline(c, name_to_slug, prefix)}</li>" for c in st["costs"])
            sections.append(f'<div class="card"><h3>Costs and limits</h3><ul>{items}</ul></div>')
        if st.get("practitioners"):
            items = "".join(f"<li><strong>{_render_inline(r['name'], name_to_slug, prefix)}</strong>"
                            + (f" — {_render_inline(r['role'], name_to_slug, prefix)}" if r.get("role") else "")
                            + "</li>" for r in st["practitioners"])
            sections.append(f'<div class="card"><h3>Practitioners</h3><ul>{items}</ul></div>')
        if st.get("links"):
            chips = "".join(
                f'<a class="chip" href="{prefix}{html.escape(name_to_slug[r["name"].casefold()])}.html">{html.escape(r["name"])}</a>'
                if r["name"].casefold() in name_to_slug else f'<span class="chip">{html.escape(r["name"])}</span>'
                for r in st["links"]
            )
            sections.append(f'<div class="card"><h3>Places and peoples</h3><div class="chips">{chips}</div></div>')
        return f'<section class="structured-grid" data-graph="magic_system">{"".join(sections)}</section>'

    if kind == "pantheon":
        def render_deity(node: Mapping[str, Any], depth: int) -> str:
            domains = "".join(f'<span class="pill">{html.escape(d)}</span>' for d in node.get("domains") or ())
            kids = "".join(render_deity(c, depth + 1) for c in node.get("children") or ())
            sub = f'<ul class="tree-children">{kids}</ul>' if kids else ""
            ep = f'<div class="tree-sub">{_render_inline(node["epithet"], name_to_slug, prefix)}</div>' if node.get("epithet") else ""
            return (f'<li class="tree-branch"><div class="tree-node{" is-root" if depth == 0 else ""}">'
                    f'<strong>{html.escape(node["name"])}</strong>{ep}'
                    f'{f"<div class=pills>{domains}</div>" if domains else ""}</div>{sub}</li>')

        roots = "".join(render_deity(r, 0) for r in st.get("tree") or ())
        rels = ""
        if st.get("relationships"):
            items = "".join(
                f'<li><strong>{html.escape(r["source_name"])}</strong> <em>{html.escape(r["relation"])}</em> '
                f'<strong>{html.escape(r["target_name"])}</strong>'
                + (f' · {html.escape(r["note"])}' if r.get("note") else "") + "</li>"
                for r in st["relationships"]
            )
            rels = f'<div class="card"><h3>Relationships</h3><ul>{items}</ul></div>'
        return f'<section class="graph-block" data-graph="pantheon"><ul class="tree-root">{roots}</ul>{rels}</section>'

    if kind == "faction_chart":
        def render_office(node: Mapping[str, Any], depth: int) -> str:
            kids = "".join(render_office(c, depth + 1) for c in node.get("children") or ())
            sub = f'<ul class="tree-children">{kids}</ul>' if kids else ""
            rank = f'<span class="pill">{html.escape(node["rank"])}</span>' if node.get("rank") else ""
            holder = f'<div class="tree-sub">{_render_inline(node["holder"], name_to_slug, prefix)}</div>' if node.get("holder") else ""
            return (f'<li class="tree-branch"><div class="tree-node{" is-root" if depth == 0 else ""}">'
                    f'{rank}<strong>{html.escape(node["office"])}</strong>{holder}</div>{sub}</li>')

        roots = "".join(render_office(r, 0) for r in st.get("tree") or ())
        return f'<section class="graph-block" data-graph="faction_chart"><ul class="tree-root">{roots}</ul></section>'

    return ""


def _nature_html(page: Mapping[str, Any]) -> str:
    """How a natural feature's name is said, the places a page is linked
    with, and the rest of what is told of it."""
    made = [f'<p class="said">{html.escape(page["said"])}</p>'] if page.get("said") else []
    if page.get("linked"):
        rows = "".join(f'<dt>{html.escape(heading)}</dt><dd><ul>' + "".join(
            f'<li><a href="{html.escape(slug)}.html">{html.escape(name)}</a></li>' for name, slug in found) + "</ul></dd>"
            for heading, found in page["linked"])
        made.append(f'<section class="linked-places"><h2>{html.escape(page["linked_title"])}</h2><dl>{rows}</dl></section>')
    for section in page.get("sections") or ():
        rows = "".join(f'<dt>{html.escape(fact["label"])}</dt><dd>{html.escape(fact["value"])}</dd>' for fact in section["facts"])
        made.append(f'<section class="told"><h2>{html.escape(section["title"])}</h2><dl>{rows}</dl></section>')
    made += [f'<p class="tree-sub">{html.escape(note)}</p>' for note in page.get("caveats") or ()]
    return "\n".join(made)


def _family_html(tree: Mapping[str, Any]) -> str:
    def render_person(node: Mapping[str, Any], depth: int) -> str:
        kids = "".join(render_person(c, depth + 1) for c in node.get("children") or ())
        sub = f'<ul class="tree-children">{kids}</ul>' if kids else ""
        spouses = f' <span class="tree-sub">⚭ {html.escape(", ".join(node["spouses"]))}</span>' if node.get("spouses") else ""
        dates = f'<div class="tree-sub">{html.escape(node["dates"])}</div>' if node.get("dates") else ""
        return (f'<li class="tree-branch"><div class="tree-node{" is-root" if depth == 0 else ""}">'
                f'<strong>{html.escape(node["name"])}</strong>{spouses}{dates}</div>{sub}</li>')

    roots = "".join(render_person(r, 0) for r in tree.get("tree") or ())
    return f'<section class="graph-block" data-graph="family"><h2>{html.escape(tree["title"])}</h2><ul class="tree-root">{roots}</ul></section>'


def _page_shell(*, title: str, world_title: str, active: str, theme: str, lang: str,
                body: str, root: str = "", extra_scripts: str = "") -> str:
    nav_items = [
        ("index", "Overview", f"{root}index.html"),
        ("map", "Map", f"{root}map.html"),
        ("compendium", "Compendium", f"{root}compendium.html"),
        ("timeline", "Timeline", f"{root}timeline.html"),
        ("graphs", "Trees & charts", f"{root}graphs.html"),
    ]
    nav_html = "".join(
        f'<a href="{href}" class="nav-link{" active" if key == active else ""}">{label}</a>'
        for key, label, href in nav_items
    )
    theme_opts = "".join(
        f'<option value="{t}"{" selected" if t == theme else ""}>{t.replace("-", " ").title()}</option>'
        for t in THEMES
    )
    return (
        f'<!doctype html><html lang="{html.escape(lang)}" data-site-theme="{html.escape(theme)}"><head>'
        f'<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{html.escape(title)} — {html.escape(world_title)}</title>'
        f'<link rel="stylesheet" href="{root}site.css"></head><body>'
        f'<header class="site-header"><div class="site-header-inner">'
        f'<a class="site-brand" href="{root}index.html">{html.escape(world_title)}</a>'
        f'<nav class="site-nav" aria-label="Main">{nav_html}</nav>'
        f'<label class="theme-pick"><span>Theme</span><select id="site-theme-select" aria-label="Theme">{theme_opts}</select></label>'
        f'</div></header>'
        f'<main class="site-main">{body}</main>'
        f'<footer class="site-footer">Published with CartoVox · Works offline and on static hosts.</footer>'
        f'<script src="{root}site-data.js"></script>'
        f'<script src="{root}site.js"></script>{extra_scripts}</body></html>'
    )


_SITE_CSS = """\
:root, [data-site-theme="parchment"] {
  --bg: #f6f0e4; --bg-panel: #efe6d4; --bg-card: #fbf7ef;
  --ink: #241c14; --ink-muted: #615242; --line: #d6c8b0; --accent: #8b3e24;
  --font-serif: Georgia, "Times New Roman", serif;
  --font-sans: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}
[data-site-theme="atlas-day"] {
  --bg: #f5f7f8; --bg-panel: #e9eef0; --bg-card: #ffffff;
  --ink: #16232b; --ink-muted: #4b5d67; --line: #ced7dc; --accent: #1d5d7a;
}
[data-site-theme="atlas-dark"] {
  --bg: #13181d; --bg-panel: #1b2229; --bg-card: #212a33;
  --ink: #ecf1f4; --ink-muted: #9eb0bd; --line: #32404d; --accent: #d8a24a;
}
[data-site-theme="midnight"] {
  --bg: #0f1220; --bg-panel: #171c30; --bg-card: #1f2640;
  --ink: #edf0fb; --ink-muted: #9ba5c8; --line: #2f385c; --accent: #7da6ff;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font-family: var(--font-sans); line-height: 1.55; }
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.site-header { background: var(--bg-panel); border-bottom: 1px solid var(--line); position: sticky; top: 0; z-index: 20; }
.site-header-inner { max-width: 1120px; margin: 0 auto; padding: 12px 20px; display: flex; flex-wrap: wrap; align-items: center; gap: 16px; }
.site-brand { font-family: var(--font-serif); font-size: 1.25rem; font-weight: 700; color: var(--ink); }
.site-nav { display: flex; flex-wrap: wrap; gap: 8px; margin-right: auto; }
.nav-link { padding: 5px 10px; border-radius: 6px; color: var(--ink); font-size: 0.92rem; }
.nav-link.active, .nav-link:hover { background: var(--bg-card); border: 1px solid var(--line); text-decoration: none; }
.theme-pick { display: inline-flex; align-items: center; gap: 6px; font-size: 0.85rem; color: var(--ink-muted); }
.theme-pick select, .search-input, .select-input { padding: 6px 10px; border: 1px solid var(--line); border-radius: 6px; background: var(--bg-card); color: var(--ink); font: inherit; }
.site-main { max-width: 1120px; margin: 0 auto; padding: 24px 20px 48px; }
.site-footer { max-width: 1120px; margin: 0 auto; padding: 16px 20px 32px; border-top: 1px solid var(--line); color: var(--ink-muted); font-size: 0.85rem; }
h1, h2, h3 { font-family: var(--font-serif); margin-top: 0; }
.hero { background: var(--bg-card); border: 1px solid var(--line); border-radius: 10px; padding: 24px; margin-bottom: 24px; }
.stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin: 20px 0; }
.stat-card, .card { background: var(--bg-card); border: 1px solid var(--line); border-radius: 8px; padding: 14px 16px; }
.stat-card strong { display: block; font-size: 1.4rem; font-family: var(--font-serif); }
.stat-card span { color: var(--ink-muted); font-size: 0.85rem; }
.search-bar { display: flex; flex-wrap: wrap; gap: 10px; margin: 16px 0; }
.search-input { flex: 1 1 260px; }
.wiki-list { list-style: none; padding: 0; margin: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
.wiki-item { background: var(--bg-card); border: 1px solid var(--line); border-radius: 8px; padding: 12px 14px; display: grid; gap: 4px; }
.wiki-item small { color: var(--ink-muted); }
.wiki-article { display: grid; grid-template-columns: minmax(0, 1fr) 260px; gap: 24px; align-items: start; }
@media (max-width: 780px) { .wiki-article { grid-template-columns: 1fr; } }
figure { margin: 0 0 1.2em; } figcaption { margin-top: 4px; color: var(--ink-muted); font-size: 0.88rem; }
.wiki-article img { max-width: 100%; height: auto; border-radius: 6px; vertical-align: middle; }
figure img { display: block; }
.gallery { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 14px; margin-top: 1.4em; } .gallery figure { margin: 0; }
blockquote { margin: 0 0 1em; padding: 2px 14px; border-left: 3px solid var(--line); color: var(--ink-muted); }
.table-scroll { overflow-x: auto; margin-bottom: 1em; } .table-scroll table { border-collapse: collapse; }
.table-scroll th, .table-scroll td { border: 1px solid var(--line); padding: 4px 8px; text-align: left; vertical-align: top; }
.infobox { background: var(--bg-panel); border: 1px solid var(--line); border-radius: 8px; padding: 14px; }
.infobox dl { margin: 0; display: grid; gap: 8px; }
.infobox dt { font-size: 0.78rem; text-transform: uppercase; letter-spacing: .04em; color: var(--ink-muted); }
.infobox dd { margin: 0; }
.linked-places dl, .told dl { display: grid; grid-template-columns: minmax(110px, max-content) minmax(0, 1fr); gap: 8px 16px; margin: 0 0 1.2em; }
.linked-places dt, .told dt { color: var(--ink-muted); }
.linked-places dd, .told dd { margin: 0; }
.linked-places ul { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 2px 14px; }
@media (max-width: 560px) { .linked-places dl, .told dl { grid-template-columns: 1fr; gap: 2px; } }
.chips, .pills { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.chip, .pill { display: inline-block; padding: 2px 8px; border: 1px solid var(--line); border-radius: 999px; background: var(--bg-panel); font-size: 0.8rem; color: var(--ink); }
.structured-grid { display: grid; gap: 14px; margin: 18px 0; }
.tree-root, .tree-children { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.tree-children { margin-left: 24px; padding-left: 16px; border-left: 2px solid var(--line); }
.tree-branch { display: grid; gap: 10px; }
.tree-node { background: var(--bg-card); border: 1px solid var(--line); border-radius: 8px; padding: 10px 14px; }
.tree-node.is-root { border-color: var(--accent); border-width: 2px; }
.tree-sub { color: var(--ink-muted); font-size: 0.88rem; }
.timeline-list { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }
.timeline-item { background: var(--bg-card); border-left: 3px solid var(--accent); border-radius: 6px; padding: 12px 16px; border-top: 1px solid var(--line); border-right: 1px solid var(--line); border-bottom: 1px solid var(--line); }
.map-shell { display: grid; grid-template-columns: 280px minmax(0, 1fr); gap: 16px; min-height: 70vh; }
@media (max-width: 820px) { .map-shell { grid-template-columns: 1fr; } }
.map-side { display: grid; gap: 12px; align-content: start; }
.map-stage { position: relative; min-height: 520px; background: #0c1015; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; touch-action: none; }
.map-tiles { position: absolute; inset: 0; }
.map-tiles img { position: absolute; user-select: none; }
.map-controls { position: absolute; top: 10px; right: 10px; z-index: 5; display: flex; gap: 6px; }
.map-controls button { padding: 6px 10px; border: 1px solid var(--line); border-radius: 6px; background: var(--bg-card); color: var(--ink); cursor: pointer; font: inherit; }
.map-pin { position: absolute; transform: translate(-50%, -100%); padding: 3px 8px; border-radius: 6px; background: var(--accent); color: #fff; font-size: 0.82rem; border: 0; cursor: pointer; z-index: 4; white-space: nowrap; }
.map-places { list-style: none; padding: 0; margin: 0; max-height: 360px; overflow: auto; display: grid; gap: 4px; }
.map-places button { width: 100%; text-align: left; padding: 6px 8px; border: 1px solid var(--line); border-radius: 6px; background: var(--bg-card); color: var(--ink); cursor: pointer; font: inherit; }
.swatches { list-style: none; padding: 0; margin: 8px 0 0; display: grid; gap: 4px; font-size: 0.82rem; }
.swatches li { display: flex; align-items: center; gap: 6px; }
.swatches span { width: 12px; height: 12px; border-radius: 3px; display: inline-block; flex: none; }
"""

_SITE_JS = """\
'use strict';
(() => {
  const data = globalThis.cartovoxSite || {};
  const select = document.getElementById('site-theme-select');
  try {
    const saved = localStorage.getItem('cartovox.siteTheme');
    if (saved && select && [...select.options].some(o => o.value === saved)) {
      document.documentElement.dataset.siteTheme = saved;
      select.value = saved;
    }
  } catch (_) {}
  select?.addEventListener('change', () => {
    document.documentElement.dataset.siteTheme = select.value;
    try { localStorage.setItem('cartovox.siteTheme', select.value); } catch (_) {}
  });

  // Compendium & home search filtering
  const searchInput = document.getElementById('wiki-search');
  const categorySelect = document.getElementById('wiki-category');
  const wikiList = document.getElementById('wiki-list');
  function filterWiki() {
    if (!wikiList) return;
    const q = String(searchInput?.value || '').trim().toLowerCase();
    const cat = String(categorySelect?.value || '');
    const prefix = wikiList.dataset.wikiPrefix || 'wiki/';
    const items = (data.pages || []).filter(p =>
      (!cat || p.kind_label === cat) && (!q || p.search.includes(q))
    );
    wikiList.replaceChildren();
    if (!items.length) {
      const li = document.createElement('li');
      li.className = 'wiki-item';
      li.textContent = 'No matching pages.';
      wikiList.append(li);
      return;
    }
    for (const p of items) {
      const li = document.createElement('li');
      li.className = 'wiki-item';
      const a = document.createElement('a');
      a.href = prefix + p.slug + '.html';
      a.textContent = p.name;
      const small = document.createElement('small');
      small.textContent = p.subtitle || p.kind_label;
      li.append(a, small);
      wikiList.append(li);
    }
  }
  searchInput?.addEventListener('input', filterWiki);
  categorySelect?.addEventListener('change', filterWiki);
  if (wikiList) filterWiki();

  // Timeline search & era filter
  const tlSearch = document.getElementById('timeline-search');
  const tlEra = document.getElementById('timeline-era');
  const tlList = document.getElementById('timeline-list');
  function filterTimeline() {
    if (!tlList) return;
    const q = String(tlSearch?.value || '').trim().toLowerCase();
    const era = String(tlEra?.value || '');
    const rows = (data.timeline || []).filter(ev =>
      (!era || ev.context === era) && (!q || `${ev.date || ''} ${ev.title || ''} ${ev.context || ''} ${ev.summary || ''}`.toLowerCase().includes(q))
    );
    tlList.replaceChildren();
    if (!rows.length) {
      const li = document.createElement('li');
      li.className = 'timeline-item';
      li.textContent = 'No matching events.';
      tlList.append(li);
      return;
    }
    for (const ev of rows) {
      const li = document.createElement('li');
      li.className = 'timeline-item';
      const head = document.createElement('strong');
      head.textContent = [ev.date, ev.title].filter(Boolean).join(' · ');
      li.append(head);
      if (ev.context) {
        const ctx = document.createElement('div');
        ctx.className = 'tree-sub';
        ctx.textContent = ev.context;
        li.append(ctx);
      }
      if (ev.summary) {
        const p = document.createElement('p');
        p.textContent = ev.summary;
        li.append(p);
      }
      tlList.append(li);
    }
  }
  tlSearch?.addEventListener('input', filterTimeline);
  tlEra?.addEventListener('change', filterTimeline);
  if (tlList) filterTimeline();
})();
"""

# Raw, so no line continuation after the quotes: the page would open on a "\".
_MAP_VIEWER_JS = r"""'use strict';
(() => {
  const data = (globalThis.cartovoxSite || {}).map;
  const map = document.getElementById('map');
  const canvas = document.getElementById('tiles');
  if (!data || !map || !canvas) return;
  const node = id => document.getElementById(id);
  const images = new Map();
  let layer = data.defaultLayer, scale = 1, cx = 0.5, cy = 0.5, drag = null, chosen = null;

  for (const item of data.layers) {
    node('layer').add(new Option(item.name, item.id, false, item.id === layer));
  }
  function legend() {
    const current = data.layers.find(r => r.id === layer) || data.layers[0];
    if (!current) return;
    node('legend').textContent = current.legend + (data.fog ? ' · Covered by campaign fog' : '');
    const swatches = node('swatches');
    swatches.replaceChildren();
    for (const row of current.swatches || []) {
      const li = document.createElement('li');
      const chip = document.createElement('span');
      chip.style.backgroundColor = row.colour;
      li.append(chip, row.label);
      swatches.append(li);
    }
  }
  const limit = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  // Where a place stands on the map, as fractions of it.
  const placed = place => place.at || [(place.lon + 180) / 360, (90 - place.lat) / 180];
  function transform() {
    // A region's map keeps its own shape and is fitted whole into the page.
    const shape = data.levels ? data.levels[data.maxLevel].width / data.levels[data.maxLevel].height : 2;
    const width = scale * (data.levels ? Math.min(map.clientWidth, map.clientHeight * shape) : map.clientWidth);
    const height = width / shape;
    return { width, height, left: map.clientWidth / 2 - cx * width, top: map.clientHeight / 2 - cy * height };
  }
  function paint() {
    const { width, height, left, top } = transform();
    if (!width) return;
    const longer = data.levels ? Math.max(width, height) : width / 2;
    const level = limit(Math.ceil(Math.log2(longer * (window.devicePixelRatio || 1) / data.tileSize)), 0, data.maxLevel);
    const sheet = data.levels?.[level];
    const cols = sheet ? sheet.columns : 2 ** (level + 1), rows = sheet ? sheet.rows : 2 ** level;
    const span = sheet ? width * data.tileSize / sheet.width : width / cols;
    const keep = new Set();
    for (let y = Math.max(0, Math.floor(-top / span)); y < Math.min(rows, Math.ceil((map.clientHeight - top) / span)); y++) {
      for (let x = Math.max(0, Math.floor(-left / span)); x < Math.min(cols, Math.ceil((map.clientWidth - left) / span)); x++) {
        const key = `${layer}/${level}/${x}/${y}.${data.suffix}`;
        keep.add(key);
        let img = images.get(key);
        if (!img) {
          img = document.createElement('img');
          img.alt = '';
          img.draggable = false;
          img.src = 'tiles/' + key;
          images.set(key, img);
          canvas.append(img);
        }
        const x0 = Math.round(left + x * span), x1 = Math.round(left + Math.min(width, (x + 1) * span));
        const y0 = Math.round(top + y * span), y1 = Math.round(top + Math.min(height, (y + 1) * span));
        Object.assign(img.style, { left: x0 + 'px', top: y0 + 'px', width: (x1 - x0) + 'px', height: (y1 - y0) + 'px' });
      }
    }
    for (const [k, img] of images) if (!keep.has(k)) { img.remove(); images.delete(k); }
    const pin = node('pin');
    const valid = Number.isFinite(chosen?.lon) && Number.isFinite(chosen?.lat);
    pin.hidden = !valid;
    if (valid) {
      pin.style.left = left + placed(chosen)[0] * width + 'px';
      pin.style.top = top + placed(chosen)[1] * height + 'px';
      pin.textContent = chosen.name;
    }
  }
  function pan(dx, dy) {
    const { width, height } = transform();
    const room = data.levels ? [Math.min(0.5, map.clientWidth / 2 / width), Math.min(0.5, map.clientHeight / 2 / height)]
      : [0.5 / scale, 0.5 / scale];
    cx = limit(cx + dx / width, room[0], 1 - room[0]);
    cy = limit(cy + dy / height, room[1], 1 - room[1]);
    paint();
  }
  function zoom(factor, x = map.clientWidth / 2, y = map.clientHeight / 2) {
    const old = transform();
    scale = limit(scale * factor, 1, 2 ** (data.maxLevel + 2));
    const cur = transform();
    cx = (x - old.left) / old.width - (x - map.clientWidth / 2) / cur.width;
    cy = (y - old.top) / old.height - (y - map.clientHeight / 2) / cur.height;
    pan(0, 0);
  }
  function select(index) {
    chosen = data.places[index];
    if (!chosen) return;
    location.hash = 'place-' + index;
    const card = node('place-card');
    card.replaceChildren();
    const h = document.createElement('h3');
    h.textContent = chosen.name;
    const sub = document.createElement('p');
    sub.textContent = [chosen.kind_label, chosen.subtitle].filter(Boolean).join(' · ');
    card.append(h, sub);
    if (chosen.slug) {
      const link = document.createElement('a');
      link.href = 'wiki/' + chosen.slug + '.html';
      link.textContent = 'Open Compendium page';
      card.append(link);
    }
    card.hidden = false;
    if (Number.isFinite(chosen.lon) && Number.isFinite(chosen.lat)) {
      scale = Math.max(3, scale);
      [cx, cy] = placed(chosen);
    }
    pan(0, 0);
  }
  function searchPlaces() {
    const q = node('map-search').value.trim().toLowerCase();
    const list = node('map-places');
    list.replaceChildren();
    for (const [idx, p] of data.places.entries()) {
      if (q && !(p.search || p.name).toLowerCase().includes(q)) continue;
      const li = document.createElement('li');
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.textContent = p.name;
      btn.onclick = () => select(idx);
      li.append(btn);
      list.append(li);
    }
  }
  node('map-search').addEventListener('input', searchPlaces);
  node('layer').addEventListener('change', e => { layer = e.target.value; legend(); paint(); });
  node('zoom-in').onclick = () => zoom(1.5);
  node('zoom-out').onclick = () => zoom(1 / 1.5);
  node('fit').onclick = () => { scale = 1; cx = cy = 0.5; paint(); };
  map.addEventListener('wheel', e => {
    if (e.ctrlKey || e.metaKey) return;
    e.preventDefault();
    const box = map.getBoundingClientRect();
    zoom(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX - box.left, e.clientY - box.top);
  }, { passive: false });
  map.addEventListener('pointerdown', e => {
    if (e.target.closest('button') || e.button !== 0 || drag) return;
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY };
    map.setPointerCapture(e.pointerId);
  });
  map.addEventListener('pointermove', e => {
    if (drag?.id !== e.pointerId) return;
    pan(drag.x - e.clientX, drag.y - e.clientY);
    drag.x = e.clientX; drag.y = e.clientY;
  });
  map.addEventListener('lostpointercapture', () => { drag = null; });
  window.addEventListener('resize', paint);
  const hash = /^#place-(\d+)$/.exec(location.hash);
  legend();
  searchPlaces();
  if (hash) select(Number(hash[1]));
  paint();
})();
"""


def build(world_dir: str, *, players: bool = False, campaign_id: Optional[str] = None,
          theme: str = DEFAULT_THEME, max_level: Any = DEFAULT_MAX_LEVEL,
          language: str = "en", assets: Any = None,
          progress: Optional[Callable[[int, int, str], None]] = None, watch: Any = None) -> str:
    """Build a standalone multi-page static website ZIP and return its temp file path."""
    assets = assets or WebAssets.default()
    chosen_theme = _clean_theme(theme)
    top = _clean_level(max_level)
    campaign = owm._campaign(world_dir, campaign_id) if players else None
    layers = owm._layers(world_dir, campaign)
    lang = language if language in {"de", "fr", "es", "pt", "pl"} else "en"
    pages, places, radius = _pages_and_places(world_dir, campaign, language=lang, told=True)
    timeline = _timeline_events(world_dir, campaign)
    graphs = _graphs(world_dir, pages, campaign)

    fog = campaign["fog"] if campaign is not None and campaign["fog"].get("enabled") else None
    if fog and len(fog["steps"]) > 100:
        raise ValueError(Text("This campaign’s fog is too complex for a static world website."))

    if campaign is None:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
        world_title = str(manifest.get("name") or summary.get("world_name") or summary.get("name") or Path(world_dir).name)
        brief = load_world_brief(world_dir) or {}
        thesis = str(brief.get("thesis") or manifest.get("notes") or "").strip()
    else:
        world_title = str(campaign["player_title"])
        thesis = str(campaign.get("player_summary") or "").strip()

    locale = json.loads(owm._asset(assets, f"locales/{lang}.json"))
    words = locale.get("messages", locale)
    from .dynamic_map_controls import dynamic_map_spec
    layer_rows = []
    for key in layers:
        swatches = []
        if key in {"biomes", "realms", "koppen", "precipitation"}:
            spec = dynamic_map_spec(world_dir, key) or {}
            swatches = [{"colour": row["color"], "label": words.get(row["label"], row["label"])}
                        for row in spec.get("categories", ()) if row.get("color") and row.get("label")]
        layer_rows.append({"id": key, "name": words.get(owm.LAYERS[key][0], owm.LAYERS[key][0]),
                           "legend": words.get(owm.LAYERS[key][1], owm.LAYERS[key][1]), "swatches": swatches})

    suffix = "png" if fog else "jpg"
    name_to_slug = {p["name"].casefold(): p["slug"] for p in pages}
    categories = sorted({p["kind_label"] for p in pages})
    eras = sorted({ev["context"] for ev in timeline if ev.get("context")})

    from .region_share import home_map
    home = home_map(world_dir)
    levels = home.levels(top) if home is not None else None
    if levels:
        top = len(levels) - 1
        total_tiles = len(layers) * sum(row["columns"] * row["rows"] for row in levels)
    else:
        total_tiles = len(layers) * sum(2 * 4 ** lvl for lvl in range(top + 1))
    total_steps = total_tiles + len(pages) + 6
    done_steps = 0

    def tick(phase: str) -> None:
        nonlocal done_steps
        done_steps += 1
        if callable(progress):
            progress(done_steps, total_steps, phase)

    site_data = {
        "title": world_title,
        "theme": chosen_theme,
        "players": bool(campaign is not None),
        "pages": [{"slug": p["slug"], "name": p["name"], "kind_label": p["kind_label"],
                   "subtitle": p["subtitle"], "search": p["search"]} for p in pages],
        "timeline": timeline,
        "map": {
            "defaultLayer": ((campaign or {}).get("base_map_view")
                             if (campaign or {}).get("base_map_view") in layers else next(iter(layers))),
            "layers": layer_rows,
            "places": places,
            "fog": bool(fog),
            "suffix": suffix,
            "maxLevel": top,
            "tileSize": map_tiles.TILE_SIZE,
            **({"levels": levels} if levels else {}),
        },
    }
    encoded_data = json.dumps(site_data, ensure_ascii=True).replace("<", "\\u003c")

    # Home page (index.html)
    featured = "".join(
        f'<li class="wiki-item"><a href="wiki/{html.escape(p["slug"])}.html">{html.escape(p["name"])}</a>'
        f'<small>{html.escape(p["subtitle"] or p["kind_label"])}</small></li>'
        for p in pages[:12]
    )
    index_body = (
        f'<section class="hero"><h1>{html.escape(world_title)}</h1>'
        f'{f"<p>{html.escape(thesis)}</p>" if thesis else ""}'
        f'<div class="chips">'
        f'<a class="chip" href="map.html">Explore deep-zoom map</a>'
        f'<a class="chip" href="compendium.html">Browse Compendium ({len(pages)})</a>'
        f'<a class="chip" href="timeline.html">Chronicle timeline ({len(timeline)})</a>'
        f'<a class="chip" href="graphs.html">Trees &amp; org charts ({len(graphs)})</a>'
        f'</div></section>'
        f'<div class="stats-grid">'
        f'<div class="stat-card"><strong>{len(pages)}</strong><span>Compendium pages</span></div>'
        f'<div class="stat-card"><strong>{len(layers)}</strong><span>Map layers (zoom 0–{top})</span></div>'
        f'<div class="stat-card"><strong>{len(timeline)}</strong><span>Timeline events</span></div>'
        f'<div class="stat-card"><strong>{len(graphs)}</strong><span>Family, pantheon &amp; org graphs</span></div>'
        f'</div>'
        f'<section><h2>Featured entries</h2><ul class="wiki-list">{featured or "<li class=wiki-item>No entries yet.</li>"}</ul></section>'
    )

    # Compendium index (compendium.html)
    cat_opts = '<option value="">All categories</option>' + "".join(
        f'<option value="{html.escape(c)}">{html.escape(c)}</option>' for c in categories
    )
    compendium_body = (
        f'<h1>Compendium</h1>'
        f'<div class="search-bar">'
        f'<input id="wiki-search" class="search-input" type="search" placeholder="Search places, peoples, deities, magic, offices…">'
        f'<select id="wiki-category" class="select-input" aria-label="Category">{cat_opts}</select>'
        f'</div>'
        f'<ul id="wiki-list" class="wiki-list" data-wiki-prefix="wiki/"></ul>'
    )

    # Timeline page (timeline.html)
    era_opts = '<option value="">All eras</option>' + "".join(
        f'<option value="{html.escape(e)}">{html.escape(e)}</option>' for e in eras
    )
    timeline_body = (
        f'<h1>Chronicle timeline</h1>'
        f'<div class="search-bar">'
        f'<input id="timeline-search" class="search-input" type="search" placeholder="Filter timeline events…">'
        f'<select id="timeline-era" class="select-input" aria-label="Era">{era_opts}</select>'
        f'</div>'
        f'<ol id="timeline-list" class="timeline-list"></ol>'
    )

    # Graphs page (graphs.html)
    graph_blocks = []
    for g in graphs:
        if g["kind"] == "family":
            graph_blocks.append(_family_html(g))
        else:
            title_link = f'<a href="wiki/{html.escape(g["slug"])}.html">{html.escape(g["title"])}</a>'
            graph_blocks.append(f'<article class="card"><h2>{title_link}</h2>'
                                + _structured_html(g["structured"], name_to_slug, prefix="wiki/") + "</article>")
    graphs_body = (
        f'<h1>Trees &amp; org charts</h1>'
        + ("\n".join(graph_blocks) if graph_blocks else '<p class="card">No family trees, pantheons or faction org charts recorded yet.</p>')
    )

    # Deep-zoom Map page (map.html)
    map_body = (
        f'<h1>Deep-zoom map</h1>'
        f'<div class="map-shell">'
        f'<aside class="map-side">'
        f'<label><span>Layer</span><select id="layer" class="select-input" style="width:100%"></select></label>'
        f'<div class="card"><div id="legend"></div><ul id="swatches" class="swatches"></ul></div>'
        f'<input id="map-search" class="search-input" type="search" placeholder="Search places…">'
        f'<div id="place-card" class="card" hidden></div>'
        f'<ul id="map-places" class="map-places"></ul>'
        f'</aside>'
        f'<div id="map" class="map-stage" tabindex="0" aria-label="World map">'
        f'<div id="tiles" class="map-tiles"></div>'
        f'<button id="pin" class="map-pin" type="button" hidden></button>'
        f'<div class="map-controls">'
        f'<button id="zoom-in" type="button">+</button>'
        f'<button id="zoom-out" type="button">−</button>'
        f'<button id="fit" type="button">Fit</button>'
        f'</div></div></div>'
    )

    fd, filename = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    try:
        with ZipFile(filename, "w", ZIP_DEFLATED) as archive:
            archive.writestr(".nojekyll", "")
            archive.writestr("site.css", _SITE_CSS)
            archive.writestr("site.js", _SITE_JS)
            archive.writestr("map-viewer.js", _MAP_VIEWER_JS)
            archive.writestr("site-data.js", f"globalThis.cartovoxSite = {encoded_data};\n")
            tick("assets")

            archive.writestr("index.html", _page_shell(
                title="Overview", world_title=world_title, active="index",
                theme=chosen_theme, lang=lang, body=index_body))
            tick("index")
            archive.writestr("compendium.html", _page_shell(
                title="Compendium", world_title=world_title, active="compendium",
                theme=chosen_theme, lang=lang, body=compendium_body))
            tick("compendium")
            archive.writestr("timeline.html", _page_shell(
                title="Timeline", world_title=world_title, active="timeline",
                theme=chosen_theme, lang=lang, body=timeline_body))
            tick("timeline")
            archive.writestr("graphs.html", _page_shell(
                title="Trees & charts", world_title=world_title, active="graphs",
                theme=chosen_theme, lang=lang, body=graphs_body))
            tick("graphs")
            archive.writestr("map.html", _page_shell(
                title="Map", world_title=world_title, active="map",
                theme=chosen_theme, lang=lang, body=map_body,
                extra_scripts='<script src="map-viewer.js"></script>'))
            tick("map")

            # Each picture is in the site once, under a name of its own bytes.
            pictures = website_pictures.Pictures(
                world_dir, lambda name, body: archive.writestr(name, body, ZIP_STORED))
            for p in pages:
                shown = pictures.page(p.get("pictures"), "../")
                facts_html = "".join(
                    f'<dt>{html.escape(f["label"])}</dt><dd>{html.escape(f["value"])}</dd>'
                    for f in p["facts"]
                )
                if p.get("place_index") is not None and p.get("lat") is not None and p.get("lon") is not None:
                    facts_html += f'<dt>Coordinates</dt><dd><a href="../map.html#place-{p["place_index"]}">Show on map ({float(p["lat"]):.2f}°, {float(p["lon"]):.2f}°)</a></dd>'
                if p.get("tags"):
                    facts_html += f'<dt>Tags</dt><dd>{" ".join("#" + html.escape(tag) for tag in p["tags"])}</dd>'
                st_block = _structured_html(p["structured"], name_to_slug, prefix="") if p.get("structured") else ""
                prose = _nature_html(p) + _markdown_to_html(p["body"], name_to_slug, "", shown) + shown.gallery()
                article_body = (
                    f'<p><a href="../compendium.html">← Compendium</a></p>'
                    f'<h1>{html.escape(p["name"])}</h1>'
                    f'<p class="tree-sub">{html.escape(p["subtitle"] or p["kind_label"])}</p>'
                    f'<div class="wiki-article">'
                    f'<div>{st_block}{prose or "<p>No prose written yet.</p>"}</div>'
                    f'<aside class="infobox"><dl><dt>Category</dt><dd>{html.escape(p["kind_label"])}</dd>{facts_html}</dl></aside>'
                    f'</div>'
                )
                archive.writestr(f"wiki/{p['slug']}.html", _page_shell(
                    title=p["name"], world_title=world_title, active="compendium",
                    theme=chosen_theme, lang=lang, body=article_body, root="../"))
                tick("wiki")

            for name, body in (owm.tile_files(world_dir, layers, top, fog, radius, suffix, watch) if home is None
                               else home.tiles(layers, top, campaign, suffix, watch)):
                archive.writestr(name, body, ZIP_STORED)
                tick("tiles")

        if campaign is not None:
            current = owm._campaign(world_dir, campaign["id"])
            if current != campaign or owm._places(world_dir, current)[0] != owm._places(world_dir, campaign)[0]:
                raise ValueError(Text("Player visibility changed during export. Try again."))
        return filename
    except BaseException:
        Path(filename).unlink(missing_ok=True)
        raise

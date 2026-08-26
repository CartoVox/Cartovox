"""
Obsidian-Ready World Codex & Vault Generator.

Takes structured lore from the Lore Forge and builds an interconnected
markdown wiki folder and downloadable zip bundle.
"""

import json
import os
import shutil
import zipfile
from typing import Dict, Any

from .names import resolve_hearth_display_names


def build_codex_vault(out_dir: str, lore: Dict[str, Any], stats: Dict[str, Any]) -> str:
    """
    Construct the Obsidian-ready vault without touching author-owned pages.

    Generated pages live under ``codex/_generated``.  Anything the author puts
    elsewhere in ``codex`` is outside the generator's ownership and survives
    every rebuild.  Older versions deleted the complete vault here, which made
    the advertised writing workflow unsafe.

    Returns the path to the generated zip bundle.
    """
    codex_dir = os.path.join(out_dir, "codex")
    os.makedirs(codex_dir, exist_ok=True)
    generated_dir = os.path.join(codex_dir, "_generated")
    # Only the explicitly generated namespace may be replaced.  Never widen
    # this target to ``codex_dir``: that directory belongs to the author.
    if os.path.isdir(generated_dir):
        shutil.rmtree(generated_dir)
    os.makedirs(generated_dir, exist_ok=True)

    # Subdirectories
    realms_dir = os.path.join(generated_dir, "realms")
    cultures_dir = os.path.join(generated_dir, "cultures")
    poi_dir = os.path.join(generated_dir, "places_of_power")
    geo_dir = os.path.join(generated_dir, "geography")
    cities_dir = os.path.join(generated_dir, "cities")
    novels_dir = os.path.join(generated_dir, "novels")

    for d in (realms_dir, cultures_dir, poi_dir, geo_dir, cities_dir):
        os.makedirs(d, exist_ok=True)

    world_name = lore.get("world_name", "The Realm")
    culture_pages = _culture_page_targets(lore.get("cultures", []))

    # 1. Overview.md
    _write_overview(generated_dir, world_name, lore, stats, culture_pages)

    # 2. Timeline.md
    _write_timeline(generated_dir, world_name, lore.get("timeline", []))

    # 3. Religions.md
    _write_religions(generated_dir, world_name, lore.get("religions", []))

    # 4. Trade_and_Economy.md
    _write_trade(generated_dir, world_name, lore.get("trade", {}))

    # 5. Story_Hooks.md
    _write_story_hooks(generated_dir, world_name, lore.get("story_hooks", []))

    # 6. Realms files
    for r in lore.get("realms", []):
        _write_realm_file(realms_dir, r, lore, culture_pages)

    # 7. Cultures files
    for index, c in enumerate(lore.get("cultures", [])):
        _write_culture_file(cultures_dir, c, culture_pages["by_index"][index])

    # 8. Places of Power files
    for p in lore.get("places_of_power", []):
        _write_poi_file(poi_dir, p)

    # 9. Geography files
    _write_geography_files(geo_dir, stats, lore)

    # 9b. Tongues — what the names on the map are built from.
    _write_tongues_file(generated_dir, world_name, stats)

    # 10. City stubs — one page per settlement, so every [[Capital]] link
    #     in the vault resolves to a place you can write.
    _write_city_files(cities_dir, lore, stats, culture_pages)

    # 11. Author's own notes, if the override layer carries any.
    if lore.get("author_notes"):
        _write_author_notes(generated_dir, lore["author_notes"])

    # 12. Novel scaffold — a starting point for the book series.
    _write_novel_scaffold(novels_dir, world_name, lore)

    # 10. Save JSON database
    json_path = os.path.join(out_dir, "world_lore.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(lore, f, indent=2)

    # 11. Create Zip bundle
    zip_path = os.path.join(out_dir, "codex_vault.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for root, _, files in os.walk(codex_dir):
            for file in files:
                file_full = os.path.join(root, file)
                rel_path = os.path.relpath(file_full, out_dir)
                zipf.write(file_full, rel_path)

    return zip_path


def _slug(name: str) -> str:
    return "".join(c for c in name if c.isalnum() or c in (" ", "_", "-")).strip()


def _culture_page_targets(cultures: list) -> Dict[str, Any]:
    """Give each culture a stable, filesystem-distinct Obsidian page title."""
    base_keys = [(_slug(culture.get("name") or "") or "Culture").casefold()
                 for culture in cultures]
    counts = {key: base_keys.count(key) for key in set(base_keys)}
    used = set()
    by_index = []
    by_id = {}
    for index, culture in enumerate(cultures, 1):
        name = str(culture.get("name") or f"Culture {index}").strip()
        hearth = str(culture.get("primary_hearth") or "").strip()
        identity = str(culture.get("id") or f"culture_{index}")
        if counts[base_keys[index - 1]] == 1:
            candidates = [name]
        else:
            candidates = [
                f"{name} of {hearth}" if hearth else "",
                f"{name} ({identity})",
                f"{name} (Culture {index})",
            ]
        target = None
        for candidate in candidates:
            key = (_slug(candidate) or "").casefold()
            if candidate and key and key not in used:
                target = candidate
                used.add(key)
                break
        if target is None:
            # Stable IDs are the final legacy-migration fallback. They do not
            # alter the author's culture display name.
            target = f"{name} ({identity})"
            suffix = 2
            while (_slug(target) or "").casefold() in used:
                target = f"{name} ({identity}-{suffix})"
                suffix += 1
            used.add((_slug(target) or "").casefold())
        by_index.append(target)
        by_id[identity] = target
    return {"by_index": by_index, "by_id": by_id}


def _culture_link(display_name: str, target: str) -> str:
    display_name = str(display_name or target or "Culture")
    target = str(target or display_name)
    if target == display_name:
        return f"[[{target}]]"
    return f"[[{target}|{display_name}]]"


def _fmt_number(value: Any) -> str:
    """Format an optional measurement without applying numeric syntax to '—'."""
    return f"{value:,}" if isinstance(value, (int, float)) else "—"


def _write_overview(codex_dir: str, world_name: str, lore: Dict[str, Any],
                    stats: Dict[str, Any], culture_pages: Dict[str, Any]):
    lines = [
        f"# {world_name} — World Codex",
        "",
        "> Welcome to the official worldbuilding codex and atlas documentation.",
        "",
        "## 🧭 Codex Navigation",
        f"- 🏛️ **[[Timeline]]**: Chronological history across "
        f"{len(lore.get('timeline', []))} world eras.",
        "- 👑 **Realms & Empires**:",
    ]
    if lore.get("author_notes"):
        lines.append("- 📝 **[[Author_Notes]]**: the author's private pages.")
    for r in lore.get("realms", []):
        lines.append(f"  - [[{r['name']}]] — Capital: *{r['capital']}* ({r['government_type']})")

    lines.extend([
        "- 🌿 **Cultures**:",
    ])
    for index, c in enumerate(lore.get("cultures", [])):
        link = _culture_link(c.get("name"), culture_pages["by_index"][index])
        lines.append(f"  - {link} — *{c['archetype']}* ({c['environment']})")

    lines.extend([
        "- ⚡ **[[Places of Power]]** & Magical Anomalies",
        "- ⚖️ **[[Religions]]** & Deities of the Pantheon",
        "- 🪙 **[[Trade_and_Economy]]**: Caravan roads, currencies, and strategic resources",
        f"- 🗡️ **[[Story_Hooks]]**: {len(lore.get('story_hooks', []))} hooks that name places on the map",
        f"- 🏙️ **Cities & Settlements**: {len(stats.get('cradles', []))} capitals and "
        f"{len(stats.get('secondary_centres', []))} secondary centres, one page each.",
        "- ✍️ **[[Novel_Series_Bible]]**: series premise, canon rules and the writing workflow.",
        f"- 🗣️ **[[Tongues]]**: the {len((stats.get('names') or {}).get('tongues') or {})} "
        "languages that named this map, and what every name on it means.",
        "",
        "> All place names in this vault are links: every capital, culture, realm "
        "and place of power has its own page.",
        "",
        "## 🌍 Planetary Summary",
        f"- **Equatorial Circumference**: "
        f"{_fmt_number(stats.get('planet', {}).get('circumference_km'))} km",
        f"- **Continents**: {len([lm for lm in stats.get('landmasses', []) if lm.get('area_km2', 0) >= 2.0e6])} "
        f"(plus {len([lm for lm in stats.get('landmasses', []) if lm.get('area_km2', 0) < 2.0e6])} islands)",
        f"- **Primary Civilizations**: {len(lore.get('realms', []))} named realms",
        "",
        "---",
        "*Generated by Chronicles of the Realm — Obsidian-Ready Codex Engine.*"
    ])
    with open(os.path.join(codex_dir, "Overview.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _write_timeline(codex_dir: str, world_name: str, timeline: list):
    lines = [
        f"# Historical Timeline of {world_name}",
        "",
        f"A chronicle of {len(timeline)} eras of civilization, cataclysms, and wars.",
        ""
    ]
    for era in timeline:
        lines.append(f"## {era['era']}")
        lines.append(f"*{era['summary']}*")
        lines.append("")
        for ev in era["events"]:
            lines.append(f"- **{ev['year']}**: {ev['event']}")
        lines.append("")
    with open(os.path.join(codex_dir, "Timeline.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _write_religions(codex_dir: str, world_name: str, religions: list):
    lines = [
        f"# Religions and the Divine Pantheon",
        "",
        f"The major faiths and divine orders worshipped across the nations of {world_name}.",
        ""
    ]
    for rel in religions:
        lines.append(f"## {rel['name']}")
        lines.append(f"- **Divine Domain**: {rel['domain']}")
        lines.append(f"- **Holy Symbol**: {rel['holy_symbol']}")
        lines.append(f"- **Priesthood Order**: {rel['clergy_title']}")
        lines.append(f"- **Core Doctrine**: {rel['primary_doctrine']}")
        lines.append(f"- **Sacred Law**: *\"{rel['commandment']}\"*")
        lines.append("")
    with open(os.path.join(codex_dir, "Religions.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _write_trade(codex_dir: str, world_name: str, trade: dict):
    lines = [
        f"# Trade, Resources, and Economy",
        "",
        f"**Currency**: {trade.get('currency_system', 'Standard Coinage')}",
        "",
        "## Strategic & Luxury Resources",
        "| Resource | Category | Location | Primary Use |",
        "|---|---|---|---|",
    ]
    for r in trade.get("resources", []):
        lines.append(f"| **{r['name']}** | {r['category']} | {r['location']} | {r['use']} |")

    lines.extend([
        "",
        "## Major Continental Trade Routes",
        "| Trade Route | Origin | Destination | Cargo Traded | Perils & Hazards |",
        "|---|---|---|---|---|",
    ])
    for route in trade.get("routes", []):
        lines.append(f"| **{route['name']}** | [[{route['origin']}]] | [[{route['destination']}]] | {route['goods_traded']} | {route['major_hazard']} |")

    with open(os.path.join(codex_dir, "Trade_and_Economy.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _write_story_hooks(codex_dir: str, world_name: str, hooks: list):
    lines = [
        f"# Novel Story Hooks & Plot Seeds",
        "",
        f"Narrative entry points, political conspiracies, and mysteries set within {world_name}.",
        ""
    ]
    for h in hooks:
        lines.append(f"## 🗡️ {h.get('title', 'Untitled')}")
        lines.append(f"**Category**: `{h.get('category', 'Misc')}`  ")
        lines.append(f"**Primary Factions**: {h.get('factions_involved', '—')}  ")
        lines.append(f"**Key Epicenter**: [[{h.get('key_location', '—')}]]  ")
        lines.append("")
        lines.append(f"> {h.get('synopsis', '')}")
        lines.append("")
        lines.append("---")
        lines.append("")
    with open(os.path.join(codex_dir, "Story_Hooks.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _write_realm_file(realms_dir: str, realm: dict, lore: dict,
                      culture_pages: Dict[str, Any]):
    culture_name = realm.get("culture_name", "")
    culture_target = culture_pages["by_id"].get(
        str(realm.get("culture_id") or ""), culture_name)
    lines = [
        f"# {realm['name']}",
        "",
        f"**Government**: {realm['government_type']} — *{realm['government_desc']}*  ",
        f"**Capital City**: [[{realm['capital']}]]  ",
        f"**Culture**: {_culture_link(culture_name, culture_target)}  ",
        f"**House Motto**: *{realm['motto']}*  ",
        "",
        "## Sovereign & Court",
        f"- **Reigning Monarch**: **{realm['ruler']['name']}**",
        f"- **Demeanor**: {realm['ruler']['personality']}",
        f"- **Secret Motive**: {realm['ruler']['secret_motive']}",
        "",
        "## Military & Strategic Posture",
        f"- **Strength**: {realm['strategic_strength']}",
        f"- **Vulnerability**: {realm['strategic_vulnerability']}",
        "",
        "## Foreign Relations & Diplomacy",
    ]
    if realm.get("allies"):
        lines.append(f"- **Allied Powers**: {', '.join('[[' + a + ']]' for a in realm['allies'])}")
    if realm.get("rivals"):
        lines.append(f"- **Rival States**: {', '.join('[[' + r + ']]' for r in realm['rivals'])}")
    if realm.get("disputes"):
        lines.append("- **Active Disputes**:")
        for d in realm["disputes"]:
            lines.append(f"  - {d}")

    lines.extend([
        "",
        "---",
        "[[Overview]] | [[Timeline]] | [[Trade_and_Economy]]"
    ])
    filename = f"{_slug(realm['name'])}.md"
    with open(os.path.join(realms_dir, filename), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _write_culture_file(cultures_dir: str, culture: dict, page_target: str):
    lines = [
        f"# {culture['name']}",
        "",
        f"**Cultural Archetype**: `{culture['archetype']}`  ",
        f"**Native Hearth**: [[{culture['primary_hearth']}]]  ",
        f"**Natural Environment**: *{culture['environment']}*  ",
        "",
        "## Philosophy & Worldview",
        f"> {culture['philosophy']}",
        "",
        "## Society & Daily Life",
        f"- **Architecture**: {culture['architecture']}",
        f"- **Traditional Attire**: {culture['attire']}",
        f"- **Staple Diet & Drink**: {culture['diet']}",
        f"- **Taboos & Sacred Laws**: {culture['taboos']}",
        "",
        "## Martial & Mortuary Traditions",
        f"- **Military Doctrine**: {culture['military']}",
        f"- **Funeral Rites**: {culture['burial']}",
        "",
        "---",
        "[[Overview]] | [[Religions]]"
    ]
    filename = f"{_slug(page_target)}.md"
    with open(os.path.join(cultures_dir, filename), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _write_poi_file(poi_dir: str, poi: dict):
    lines = [
        f"# {poi['name']}",
        "",
        f"**Phenomenon Type**: `{poi['kind']}`  ",
        f"**Coordinates**: `{poi['location']}`  ",
        f"**Estimated Span**: `{poi['extent_km2']:,} km²`  ",
        "",
        "## Origin Legend",
        f"> {poi['origin_legend']}",
        "",
        "## Supernatural Anomalies",
        f"{poi['supernatural_phenomenon']}",
        "",
        "## Rumored Relic",
        f"- **Artifact**: **{poi['rumored_relic']}**",
        "",
        "---",
        "[[Overview]] | [[Timeline]] | [[Story_Hooks]]"
    ]
    filename = f"{_slug(poi['name'])}.md"
    with open(os.path.join(poi_dir, filename), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _write_geography_files(geo_dir: str, stats: dict, lore: dict):
    lines = [
        "# Geography & Natural Wonders",
        "",
        "Overview of major mountain cordilleras, river systems, and ocean basins.",
        "",
        "## Major Continents",
    ]
    for lm in stats.get("landmasses", [])[:6]:
        lines.append(f"- **Landmass**: {lm.get('area_km2', 0)/1e6:.1f}M km² "
                     f"(Centroid: {lm.get('centroid', '—')})")

    with open(os.path.join(geo_dir, "Continents_and_Ranges.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


_BUCKET_LABEL = {
    "world": "the world", "continents": "continent", "oceans": "ocean",
    "waters": "enclosed water", "ranges": "range", "rivers": "river",
    "rivers_far": "river, far bank", "lakes": "lake", "deserts": "desert",
    "cities": "settlement", "realms": "realm", "powers": "place of power",
}


def etymology_for(stats: Dict[str, Any], bucket: str, fid: str):
    """The record behind one name, or None if this feature was named by hand."""
    etym = ((stats.get("names") or {}).get("etymology") or {})
    return (etym.get(bucket) or {}).get(fid)


def _etymology_block(rec) -> list:
    """The three lines a named place carries in the vault: roots, sense, sound."""
    if not rec:
        return []
    roots = " + ".join(f"*{r['form']}* (“{r['meaning']}”)"
                       for r in rec.get("roots", []) if r.get("form"))
    out = []
    if roots:
        out.append(f"**Etymology**: {roots}")
    if rec.get("gloss"):
        out.append(f"**The name means**: {rec['gloss']}")
    say = " · ".join(x for x in (rec.get("say"), rec.get("ipa")) if x)
    if say:
        out.append(f"**Said**: {say}")
    if rec.get("exonym") and rec["exonym"].lower() not in str(rec.get("name", "")).lower():
        out.append(f"**Called by outsiders**: {rec['exonym']}")
    return out


def _write_tongues_file(codex_dir: str, world_name: str, stats: Dict[str, Any]):
    """
    One page for the world's languages.

    Names here are assembled from tagged morphemes rather than drawn from a
    pool, so every place name has a real derivation — this is the page that
    makes it available to whoever is writing in the vault.
    """
    names = stats.get("names") or {}
    tongues = names.get("tongues") or {}
    etym = names.get("etymology") or {}
    if not tongues:
        return

    by_lang: Dict[str, list] = {}
    for bucket, entries in etym.items():
        if not isinstance(entries, dict):
            continue
        for fid, rec in entries.items():
            if isinstance(rec, dict) and rec.get("lang"):
                by_lang.setdefault(rec["lang"], []).append((bucket, rec))

    lines = [
        f"# Tongues of {world_name}",
        "",
        "> Every name on the map is built from a dictionary. Each tongue holds a "
        "few dozen morphemes with glosses and semantic domains; each kind of "
        "feature asks for the domains it is about, and a name whose roots say "
        "nothing about the thing is redrawn. The derivations below are how the "
        "names were made, not stories told afterwards.",
        "",
        "A feature speaks the tongue of the nearest hearth, so the language map "
        "is the settlement map. Neighbouring hearths share a dictionary and a "
        "handful of loanwords; distant ones share nothing.",
        "",
    ]
    for key, meta in tongues.items():
        rows = by_lang.get(key, [])
        hearths = resolve_hearth_display_names(
            names, meta, stats.get("name_registry"))
        lines += [
            f"## {key.capitalize()}",
            "",
            f"*{meta.get('blurb', '')}*",
            "",
            "**Spoken at**: " + (", ".join(hearths) if hearths
                                 else "no living hearth — the old tongue"),
            f"**Stress**: {meta.get('stress', 'penultimate')}",
        ]
        if meta.get("loans"):
            lines.append("**Loanwords from**: " + ", ".join(meta["loans"]))
        lines += ["", f"{len(rows)} names on the map.", ""]
        if rows:
            lines += ["| name | what it is | roots | means | said |",
                      "|---|---|---|---|---|"]
            for bucket, rec in rows:
                roots = " + ".join(f"*{r['form']}* “{r['meaning']}”"
                                   for r in rec.get("roots", []) if r.get("form"))
                lines.append(f"| **{rec['name']}** | "
                             f"{_BUCKET_LABEL.get(bucket, bucket)} | "
                             f"{roots or '—'} | {rec.get('gloss', '—')} | "
                             f"{rec.get('say', '—')} |")
            lines.append("")
    lines += ["---", "[[Overview]]"]
    with open(os.path.join(codex_dir, "Tongues.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _fmt_coord(lat: float, lon: float) -> str:
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{abs(lat):.1f}°{ns} {abs(lon):.1f}°{ew}"


def _write_city_files(cities_dir: str, lore: dict, stats: dict,
                      culture_pages: Dict[str, Any]):
    """
    One stub page per settlement so every [[Capital]] / [[City]] link in the
    vault resolves. The physics supplies coordinates, character, climate and
    biome; the prose section is left empty for the author.
    """
    names = stats.get("names") or {}
    city_names = names.get("cities") or {}
    realms = lore.get("realms", [])
    written = set()

    def _path(city_name, i):
        base = _slug(city_name) or f"City_{i}"
        path = os.path.join(cities_dir, base + ".md")
        n = 2
        while path in written:
            path = os.path.join(cities_dir, f"{base}_{n}.md")
            n += 1
        written.add(path)
        return path

    for i, c in enumerate(stats.get("cradles", [])):
        cid = f"C{i + 1}"
        name = city_names.get(cid)
        if not name and i < len(realms):
            name = realms[i].get("capital")
        if not name:
            name = f"City {i + 1}"
        realm = realms[i].get("name") if i < len(realms) else None
        culture = realms[i].get("culture_name") if i < len(realms) else None
        culture_target = (culture_pages["by_id"].get(
            str(realms[i].get("culture_id") or ""), culture)
            if i < len(realms) else culture)

        role = f"**Role**: Capital of [[{realm}]]" if realm else "**Role**: Capital hearth"
        lines = [
            f"# {name}",
            "",
            role,
            f"**Coordinates**: `{_fmt_coord(c.get('lat', 0), c.get('lon', 0))}`",
            f"**Character**: {c.get('kind', 'settlement')}",
            f"**Biome**: {c.get('biome', '—')}",
            f"**Climate**: {c.get('temp_annual_c', 0):.1f} °C mean · "
            f"{c.get('precip_mm', 0):,.0f} mm/yr · "
            f"{c.get('coast_distance_km', 0):,.0f} km to the sea",
            f"**Elevation**: {c.get('elevation_m', 0):,.0f} m · "
            f"**Basin**: {c.get('drainage_km2', 0) / 1e3:,.0f} k km²",
        ]
        if culture:
            lines.append(f"**Culture**: {_culture_link(culture, culture_target)}")
        lines += _etymology_block(etymology_for(stats, "cities", cid))
        lines += [
            "",
            "## Geography",
            "",
            "## History",
            "",
            "> *Unwritten — this page is yours.*",
            "",
            "---",
            f"[[Overview]]" + (f" | [[{realm}]]" if realm else "") + " | [[Timeline]]",
        ]
        with open(_path(name, i + 1), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    for i, c in enumerate(stats.get("secondary_centres", [])):
        sid = f"s{i + 1}"
        name = city_names.get(sid) or f"Settlement {i + 1}"
        lines = [
            f"# {name}",
            "",
            "**Role**: Secondary centre / trade-founded town",
            f"**Coordinates**: `{_fmt_coord(c.get('lat', 0), c.get('lon', 0))}`",
            f"**Character**: {c.get('kind', 'settlement')}",
            f"**Biome**: {c.get('biome', '—')}",
            f"**Rainfall**: {c.get('precip_mm', 0):,.0f} mm/yr · "
            f"**Elevation**: {c.get('elevation_m', 0):,.0f} m",
            *_etymology_block(etymology_for(stats, "cities", sid)),
            "",
            "## History",
            "",
            "> *Unwritten — this page is yours.*",
            "",
            "---",
            "[[Overview]] | [[Timeline]]",
        ]
        with open(_path(name, i + 100), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))


def _write_author_notes(codex_dir: str, notes: dict):
    lines = [
        "# Author's Notes",
        "",
        "> Private pages kept by the author. These live in `lore_overrides.json` "
        "under `notes`, so they survive every regeneration.",
        "",
    ]
    for slug, md in notes.items():
        lines.append(f"## {slug}")
        lines.append("")
        lines.append(str(md))
        lines.append("")
    with open(os.path.join(codex_dir, "Author_Notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _write_novel_scaffold(novels_dir: str, world_name: str, lore: dict):
    """A series bible plus a per-book template, so the novels start from the canon."""
    realm_links = "\n".join(
        f"- [[{r['name']}]] — {r.get('government_type', 'realm')}, capital [[{r.get('capital', '—')}]]"
        for r in lore.get("realms", []))
    hook_links = "\n".join(
        f"- {i + 1}. {h.get('title', '')} ({h.get('category', '')})"
        for i, h in enumerate(lore.get("story_hooks", [])))

    bible = [
        f"# {world_name} — Series Bible",
        "",
        "> The single source of truth for the novel series. Everything here links "
        "back to generated canon; where the canon is silent, the author decides "
        "and records it.",
        "",
        "## Canon rules",
        "- Names, geography and measurements are **deterministic from the seed** — "
        "map, dossier and vault always agree.",
        "- Author edits (renames, rulers, timeline events, notes) live in "
        "`lore_overrides.json` and survive regeneration and re-simulation.",
        "- The physical world obeys its own physics: rain shadows, wind belts, "
        "rivers and realms are consistent. Let the map answer before inventing.",
        "",
        "## Series premise",
        "",
        "> *Logline — one sentence. Who wants what, what stands in the way.*",
        "",
        "## The stage",
        realm_links or "- (no realms generated yet)",
        "",
        "## Working story seeds",
        hook_links or "- (no hooks generated yet)",
        "",
        "## Books",
        "- [ ] Book 1 — copy `novels/_template/` and start there.",
        "",
        "## Continuity log",
        "- Record every canon decision here with a date, and keep the corresponding "
        "override in `lore_overrides.json`.",
        "",
    ]
    codex_root = os.path.dirname(novels_dir)
    with open(os.path.join(codex_root, "Novel_Series_Bible.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(bible))

    template_dir = os.path.join(novels_dir, "_template")
    os.makedirs(template_dir, exist_ok=True)

    plan = [
        "# Novel Plan — Working Title",
        "",
        "**Status**: outline / drafting / revising",
        "",
        "## Logline",
        "> One sentence: protagonist, goal, obstacle.",
        "",
        "## Setting",
        "- Realm: [[]]",
        "- Key locations: [[]], [[]]",
        "- Era: (see [[Timeline]])",
        "",
        "## Synopsis (3 paragraphs)",
        "",
        "## Continuity checklist",
        "- [ ] Distances and travel times match the atlas",
        "- [ ] Climate/biome matches the map for every scene",
        "- [ ] Names come from the correct language family",
        "- [ ] New canon decisions recorded in [[Novel_Series_Bible]] and `lore_overrides.json`",
    ]
    with open(os.path.join(template_dir, "Novel_Plan.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(plan))

    chars = [
        "# Characters",
        "",
        "## Protagonist",
        "- **Name**:",
        "- **Culture**: [[]]  (names should follow the culture's language family)",
        "- **Want / Need**:",
        "- **Flaw**:",
        "- **Voice**:",
        "",
        "## Antagonist",
        "- **Name**:",
        "- **Realm / faction**: [[]]",
        "- **Want / Need**:",
        "",
        "## Supporting cast",
        "- ",
    ]
    with open(os.path.join(template_dir, "Characters.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(chars))

    beats = [
        "# Beat Sheet — Three Acts",
        "",
        "## Act I (setup)",
        "- [ ] Opening image — a place on the map, a season from the climate data",
        "- [ ] Inciting incident",
        "- [ ] Break into two",
        "",
        "## Act II (escalation)",
        "- [ ] Midpoint reversal",
        "- [ ] All is lost",
        "",
        "## Act III (resolution)",
        "- [ ] Climax — anchor it to a real location and its geography",
        "- [ ] Closing image",
        "",
        "> Keep a travel map: trace the route on the atlas and check it against "
        "roads, sea lanes and realm frontiers.",
    ]
    with open(os.path.join(template_dir, "Beat_Sheet.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(beats))

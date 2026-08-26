"""
Per-realm handbooks for the novel series.

One compiled markdown per realm: who rules it, what it is made of (biomes,
rivers, ranges, deserts, lakes, places of power — each measured against the
travel-cost realm mask), its neighbours and disputes, the trade that moves
through it, and every timeline event and story hook that names it.

`measure_realm_geography` runs at build time (it needs the realm masks) and is
stored in world_summary.json as `realm_geography`; `build_handbooks` then only
needs lore + summary, so it can re-run after any lore edit without a simulation.
"""

import json
import os
import zipfile
from typing import Any, Dict, List

import numpy as np

from .biomes import BIOME_NAMES, BIOME_INDEX
from .lore_status import lore_value
from .political_presentation import resolve_political_presentation


# ---------------------------------------------------------------------------
# Realm geography, measured at build time
# ---------------------------------------------------------------------------

def _realm_counts(cells, realm, n):
    """Count cells per realm id, ignoring unclaimed (-1) and minor realms."""
    vals = realm[cells[:, 0], cells[:, 1]]
    ok = (vals >= 0) & (vals < n)
    if not ok.any():
        return np.zeros(n, dtype=int)
    return np.bincount(vals[ok], minlength=n)[:n]


def measure_realm_geography(grid, land, elev, hydro, civ, settle, fant,
                            biome_id, names) -> Dict[str, Any]:
    """
    For each cradle realm: named rivers, ranges, deserts, lakes and places of
    power whose cells fall mostly inside its travel-cost territory, plus its
    biome mix. Returns {C1: {...}, C2: {...}}.
    """
    from .analysis import label_components

    out: Dict[str, Any] = {}
    realm = getattr(settle, "realm", None)
    n = len(civ.cradles)
    if realm is None or n == 0:
        return out

    for i in range(n):
        out[f"C{i + 1}"] = {"rivers": [], "ranges": [], "deserts": [],
                            "lakes": 0, "powers": [], "biomes": []}

    # --- biome mix ----------------------------------------------------
    for i in range(n):
        mask = realm == i
        if not mask.any():
            continue
        ids, counts = np.unique(biome_id[mask], return_counts=True)
        order = np.argsort(-counts)
        top = []
        for idx in order[:6]:
            bid = int(ids[idx])
            if 0 <= bid < len(BIOME_NAMES) and counts[idx] >= 3:
                top.append({"biome": BIOME_NAMES[bid],
                            "share_pct": round(float(counts[idx]) / float(mask.sum()) * 100.0, 1)})
        out[f"C{i + 1}"]["biomes"] = top

    # --- lakes ----------------------------------------------------------
    for i in range(n):
        mask = realm == i
        out[f"C{i + 1}"]["lakes"] = int(getattr(hydro, "lake", np.zeros_like(land))[mask].sum())

    # --- rivers: the named ones, by majority of their channel cells ----
    rivers = sorted(getattr(hydro, "rivers", []), key=lambda r: -r["drainage_km2"])[:20]
    for i, riv in enumerate(rivers, 1):
        cells = np.array([divmod(int(f), grid.w) for f in riv["path"]])
        counts = _realm_counts(cells, realm, n)
        best = int(np.argmax(counts))
        if counts[best] < max(3, int(0.35 * len(cells))):
            continue
        nm = (names.get("rivers") or {}).get(f"R{i}")
        if nm:
            out[f"C{best + 1}"]["rivers"].append(nm)

    # --- mountain ranges ----------------------------------------------
    hi = land & (elev > 1800.0)
    _, rcomps = label_components(grid, hi, min_area_km2=25000.0)
    for i, c in enumerate(rcomps[:16], 1):
        cells = c["cells"]
        counts = _realm_counts(cells, realm, n)
        best = int(np.argmax(counts))
        if counts[best] < max(2, int(0.30 * len(cells))):
            continue
        nm = (names.get("ranges") or {}).get(f"M{i}")
        if nm:
            out[f"C{best + 1}"]["ranges"].append(nm)

    # --- deserts --------------------------------------------------------
    desert_ids = [BIOME_INDEX["hot_desert"], BIOME_INDEX["cold_desert"],
                  BIOME_INDEX["polar_desert"]]
    _, dcomps = label_components(grid, land & np.isin(biome_id, desert_ids),
                                 min_area_km2=60000.0)
    for i, c in enumerate(dcomps[:12], 1):
        cells = c["cells"]
        counts = _realm_counts(cells, realm, n)
        best = int(np.argmax(counts))
        if counts[best] < max(2, int(0.30 * len(cells))):
            continue
        nm = (names.get("deserts") or {}).get(f"D{i}")
        if nm:
            out[f"C{best + 1}"]["deserts"].append(nm)

    # --- places of power, by their anchor cell -------------------------
    if fant is not None:
        for i, r in enumerate(getattr(fant, "regions", []), 1):
            ry = int(np.clip((90 - r["lat"]) / 180 * grid.h, 0, grid.h - 1))
            rx = int(np.clip((r["lon"] + 180) / 360 * grid.w, 0, grid.w - 1))
            owner = int(realm[ry, rx])
            nm = (names.get("powers") or {}).get(f"P{i}")
            if nm and 0 <= owner < n:
                out[f"C{owner + 1}"]["powers"].append(nm)

    return out


# ---------------------------------------------------------------------------
# Handbook rendering
# ---------------------------------------------------------------------------

def _slug(name: str) -> str:
    return "".join(c for c in name if c.isalnum() or c in (" ", "_", "-")).strip()


def _fmt_coord(lat: float, lon: float) -> str:
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{abs(lat):.1f}°{ns} {abs(lon):.1f}°{ew}"


def _mentions(text: Any, needles: List[str]) -> bool:
    text = str(text or "")
    return any(n and n.lower() in text.lower() for n in needles)


def build_handbooks(out_dir: str, lore: Dict[str, Any],
                    stats: Dict[str, Any]) -> str:
    """
    Write one handbook per realm into <out_dir>/handbooks/ and package them as
    realm_handbooks.zip. Returns the zip path.
    """
    presentation = resolve_political_presentation(out_dir, lore, stats)
    hb_dir = os.path.join(out_dir, "handbooks")
    if os.path.isdir(hb_dir):
        import shutil
        shutil.rmtree(hb_dir)
    os.makedirs(hb_dir, exist_ok=True)

    world_name = lore.get("world_name", "The Realm")
    cell_km2 = (stats.get("planet") or {}).get("map_scale_km_per_px_equator", 26.6) ** 2
    all_realms = list(lore.get("realms") or [])
    realms = presentation["detailed_realms"]
    compact_realms = presentation["compact_realms"]
    cultures = {c.get("id"): c for c in lore.get("cultures", [])}
    geo = stats.get("realm_geography") or {}
    cradles = stats.get("cradles") or []
    trade = lore.get("trade") or {}
    timeline = lore.get("timeline") or []
    hooks = lore.get("story_hooks") or []
    all_events = [ev for era in timeline for ev in era.get("events", [])]

    index = [f"# {world_name} — Realm Handbooks", "",
             ("> One compiled handbook per promoted realm, for writing novels "
              "set in it. Secondary political regions remain in structured "
              "data and the compact [[Other_Polities|Other polities]] index."
              if compact_realms else
              "> One compiled handbook per realm, for writing novels set in it. "
              "Everything below is measured from the simulation and linked to "
              "the Obsidian vault."), ""]

    for i, r in enumerate(realms):
        name = r.get("name", f"Realm {i + 1}")
        capital = lore_value(r, "capital", "Capital not recorded")
        try:
            realm_index = int((r.get("provenance") or {}).get(
                "realm_owner_id", all_realms.index(r)))
        except (TypeError, ValueError):
            realm_index = all_realms.index(r)
        cid = f"C{realm_index + 1}"
        g = geo.get(cid, {})
        cradle = cradles[realm_index] if realm_index < len(cradles) else {}
        culture = cultures.get(r.get("culture_id"), {})

        lines = [
            f"# Realm Handbook — {name}",
            "",
            f"*Part of the **{world_name}** canon. Generated from the simulation; "
            "linked pages live in the Obsidian vault (codex/).*",
            "",
            "## The realm",
        ]
        government = lore_value(r, "government_type")
        government_desc = lore_value(r, "government_desc")
        if government is not None:
            suffix = f" — {government_desc}" if government_desc is not None else ""
            lines.append(f"- **Government**: {government}{suffix}")
        motto = lore_value(r, "motto")
        if motto is not None:
            lines.append(f"- **Motto**: *{motto}*")
        ruler = r.get("ruler") or {}
        ruler_name = lore_value(ruler, "name")
        personality = lore_value(ruler, "personality")
        motive = lore_value(ruler, "secret_motive")
        if ruler_name is not None:
            demeanor = f" ({personality})" if personality is not None else ""
            lines.append(f"- **Ruler**: {ruler_name}{demeanor}")
        if motive is not None:
            lines.append(f"- **Secret motive**: {motive}")
        if personality is None and motive is None:
            lines.append(
                "> **Author prompt:** What demeanor and private aim should this "
                "ruler carry?")
        culture_name = lore_value(culture, "name")
        archetype = lore_value(culture, "archetype")
        if culture_name is not None:
            suffix = f" — archetype *{archetype}*" if archetype is not None else ""
            lines.append(f"- **Culture**: {culture_name}{suffix}")
        territory = lore_value(r, "territory_share_pct")
        if territory is not None:
            lines.append(
                f"- **Territory**: {territory}% of the planet's land")
        alternatives = [option for option in r.get("government_alternatives", [])
                        if isinstance(option, dict) and option.get("type")]
        if alternatives:
            lines.extend(["", "### Government alternatives",
                          ("> Suggestions grounded in several measured "
                           "pressures; none is inevitable.")])
            for option in alternatives:
                lines.append(
                    f"- **{option['type']}**: {option.get('description', '')}")
                evidence = [item.get("fact")
                            for item in option.get("evidence", [])
                            if isinstance(item, dict) and item.get("fact")]
                if evidence:
                    lines.append(f"  - Evidence: {'; '.join(evidence)}")
        lines.extend(["", f"## Capital — {capital}"])
        if cradle:
            lines += [
                f"- **Position**: `{_fmt_coord(cradle.get('lat', 0), cradle.get('lon', 0))}`",
                f"- **Character**: {cradle.get('kind', 'not classified')}",
                f"- **Biome**: {cradle.get('biome', 'not classified')}",
                f"- **Climate**: {cradle.get('temp_annual_c', 0):.1f} °C mean, "
                f"{cradle.get('precip_mm', 0):,.0f} mm/yr",
                f"- **River basin**: {cradle.get('drainage_km2', 0)/1e3:,.0f} k km² · "
                f"{cradle.get('coast_distance_km', 0):,.0f} km to the sea",
            ]
        lines.append("")

        lines.append("## Geography inside the realm")
        biomes = ", ".join(f"{b['biome']} ({b['share_pct']}%)" for b in g.get("biomes", []))
        if biomes:
            lines.append(f"- **Biomes**: {biomes}")
        for label, values in (
            ("Rivers", g.get("rivers", [])),
            ("Mountain ranges", g.get("ranges", [])),
            ("Deserts", g.get("deserts", [])),
        ):
            if values:
                lines.append(f"- **{label}**: {', '.join(values)}")
        lakes = g.get("lakes", 0)
        lines.append(f"- **Lakes**: {lakes} cells of standing water "
                     f"(~{lakes * cell_km2:,.0f} km²)")
        realm_powers = g.get("powers", [])
        if realm_powers:
            lines.append(f"- **Places of power**: {', '.join(realm_powers)}")
        lines.append("")

        lines.append("## Foreign relations")
        lines.append(f"- **Allies**: {', '.join(f'[[{a}]]' for a in r.get('allies', [])) or '*none*'}")
        lines.append(f"- **Rivals**: {', '.join(f'[[{a}]]' for a in r.get('rivals', [])) or '*none*'}")
        for d in r.get("disputes", []):
            lines.append(f"  - {d}")
        lines.append("")

        lines.append("## Trade")
        routes = [rt for rt in trade.get("routes", [])
                  if rt.get("origin") == capital or rt.get("destination") == capital]
        if routes:
            for rt in routes:
                hazard = lore_value(rt, "major_hazard")
                hazard_text = f" (hazard: {hazard})" if hazard is not None else ""
                lines.append(f"- **{rt.get('name', 'route')}**: "
                             f"[[{rt.get('origin')}]] ⇄ [[{rt.get('destination')}]] — "
                             f"{rt.get('goods_traded', '')}{hazard_text}")
        else:
            lines.append("- *No recorded routes touch the capital.*")
        lines.append("")

        lines.append("## History")
        evs = [ev for ev in all_events if _mentions(ev.get("event"), [name, capital])]
        if evs:
            for ev in evs:
                year = lore_value(ev, "year")
                prefix = f"**{year}**: " if year is not None else ""
                status = str(ev.get("canon_status") or "legacy")
                status_label = {
                    "generated_proposal": "Proposal - awaiting author acceptance",
                    "generated_suggestion": "Suggestion - not canon",
                    "measured_foundation": "Measured foundation",
                    "author_canon": "Author canon",
                }.get(status)
                label = f"**{status_label}** - " if status_label else ""
                lines.append(f"- {label}{prefix}{ev.get('event')}")
                evidence = [
                    row for row in ev.get("measured_evidence", [])
                    if isinstance(row, dict) and row.get("value")
                ]
                for row in evidence:
                    lines.append(
                        f"  - **{row.get('label', 'Evidence')}**: {row['value']}")
                if ev.get("author_question"):
                    lines.append(
                        f"  - **Author decision:** {ev['author_question']}")
        else:
            lines.append("- *The chronicle is silent on this realm — an open page.*")
        lines.append("")

        lines.append("## Story seeds")
        hs = [h for h in hooks if _mentions(h.get("title"), [name, capital])
              or _mentions(h.get("synopsis"), [name, capital])
              or _mentions(h.get("key_location"), [name, capital])]
        if hs:
            for h in hs:
                lines.append(f"- **{h.get('title', 'hook')}** ({h.get('category', '')}): "
                             f"{h.get('synopsis', '')}")
                chain = [step for step in h.get("causal_chain", [])
                         if isinstance(step, dict) and step.get("detail")]
                if chain:
                    lines.append("  - **Causal chain**: " + " → ".join(
                        f"{step.get('label', 'cause')} — {step['detail']}"
                        for step in chain))
                if h.get("author_question"):
                    lines.append(
                        f"  - **Author question**: {h['author_question']}")
        else:
            lines.append("- *No hook names this realm yet — see Story_Hooks.md for seeds to claim.*")
        lines.append("")

        lines.append("## Writing checklist")
        lines.append("- [ ] Travel times match atlas distances and roads")
        lines.append("- [ ] Weather matches the biome and season for every scene")
        lines.append("- [ ] Names follow the realm's language family")
        lines.append("- [ ] Frontier scenes respect the realm borders on the atlas")
        lines.append("")
        lines.append(f"Vault links: [[{name}]] · [[{capital}]] · "
                     f"[[{culture.get('name', '')}]] · [[Timeline]] · [[Trade_and_Economy]]")

        fname = _slug(name) or f"Realm_{i + 1}"
        with open(os.path.join(hb_dir, fname + ".md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        index.append(f"- **[[{name}]]** — {r.get('government_type', '')}, "
                     f"capital {capital}")

    if compact_realms:
        other_lines = [
            f"# Other Polities of {world_name}",
            "",
            ("> These secondary regions remain in the political raster and "
             "`world_lore.json`. Promote one in the Lore editor to include a "
             "full handbook on the next rebuild."),
            "",
            "| Polity | Capital | Government suggestion | Territory | Frontier pressure |",
            "|---|---|---|---:|---|",
        ]
        for realm in compact_realms:
            values = [
                str(realm.get("name") or "Unnamed polity"),
                f"[[{realm.get('capital') or 'Unrecorded capital'}]]",
                str(realm.get("government_type") or "Open"),
                f"{float(realm.get('territory_share_pct') or 0):.1f}%",
                str(realm.get("strategic_vulnerability") or "Measured frontier"),
            ]
            values = [value.replace("|", "\\|").replace("\n", " ")
                      for value in values]
            other_lines.append("| " + " | ".join(values) + " |")
        other_lines.extend(["", "[[README]] | [[Overview]]"])
        with open(os.path.join(hb_dir, "Other_Polities.md"), "w",
                  encoding="utf-8") as handle:
            handle.write("\n".join(other_lines))
        index.extend([
            "",
            f"## Other polities ({len(compact_realms)})",
            "",
            "- [[Other_Polities|Open the compact secondary-polity index]]",
        ])

    with open(os.path.join(hb_dir, "README.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(index))

    zip_path = os.path.join(out_dir, "realm_handbooks.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for root, _, files in os.walk(hb_dir):
            for file in files:
                full = os.path.join(root, file)
                zipf.write(full, os.path.relpath(full, out_dir))
    return zip_path

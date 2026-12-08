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
from typing import Any, Dict, List, Optional

import numpy as np

from .allocator import release_freed_blocks
from .biomes import BIOME_NAMES, BIOME_INDEX
from .lore import to_the_sea
from .government_reading import reading_rows as government_reading_rows
from .lore_status import lore_value, trade_section, field_status
from .measurements import LAND_BASIS, MEASUREMENT_VERSION
from .political_presentation import NO_REALMS_YET, resolve_political_presentation
from .windows_safe import remove_tree, replacing


# ---------------------------------------------------------------------------
# Realm geography, measured at build time
# ---------------------------------------------------------------------------

#: The handbooks' checklist line a distance chart answers.
TRAVEL_CHECK = "- [ ] Travel times match atlas distances and roads"


def _realm_counts(cells, realm, n):
    """Count cells per realm id, ignoring unclaimed (-1) and minor realms."""
    vals = realm[cells[:, 0], cells[:, 1]]
    ok = (vals >= 0) & (vals < n)
    if not ok.any():
        return np.zeros(n, dtype=int)
    return np.bincount(vals[ok], minlength=n)[:n]


def measure_natural_region_overlaps(
        realm, physiographic_region, regions, realm_count: int,
        cell_area=None) -> Dict[str, list[dict]]:
    """Measure political/physical overlap from the two saved cell maps."""
    realm = np.asarray(realm)
    region_map = np.asarray(physiographic_region)
    region_rows = list(regions or [])
    out = {f"C{owner + 1}": [] for owner in range(max(0, realm_count))}
    if (realm.ndim != 2 or region_map.shape != realm.shape or
            not region_rows or realm_count <= 0):
        return out

    region_count = len(region_rows)
    area = np.asarray(cell_area if cell_area is not None else
                      np.ones_like(realm, dtype=float), dtype=float)
    if area.shape != realm.shape:
        area = np.ones_like(realm, dtype=float)
    region_valid = (region_map >= 0) & (region_map < region_count)
    valid = (region_valid & (realm >= 0) & (realm < realm_count))
    if not valid.any():
        return out

    pair = (realm[valid].astype(np.int64) * region_count +
            region_map[valid].astype(np.int64))
    overlap_area = np.bincount(
        pair, weights=area[valid], minlength=realm_count * region_count,
    ).reshape(realm_count, region_count)
    overlap_cells = np.bincount(
        pair, minlength=realm_count * region_count,
    ).reshape(realm_count, region_count)
    region_area = np.bincount(
        region_map[region_valid].astype(np.int64),
        weights=area[region_valid], minlength=region_count)
    realm_area = overlap_area.sum(axis=1)
    for owner in range(realm_count):
        entries = []
        for region_index in np.flatnonzero(overlap_cells[owner]):
            source = region_rows[int(region_index)]
            if not isinstance(source, dict) or not source.get("id"):
                continue
            measured_area = float(overlap_area[owner, region_index])
            entries.append({
                "id": str(source["id"]),
                "name": source.get("name"),
                "label": source.get("label"),
                "overlap_cells": int(overlap_cells[owner, region_index]),
                "overlap_km2": round(measured_area, 1),
                "share_of_region_pct": round(
                    measured_area /
                    max(float(region_area[region_index]), 1e-9) * 100.0, 1),
                "share_of_realm_pct": round(
                    measured_area /
                    max(float(realm_area[owner]), 1e-9) * 100.0, 1),
            })
        entries.sort(key=lambda row: (
            -row["overlap_km2"],
            str(row.get("name") or row.get("label") or row["id"]).casefold(),
            row["id"],
        ))
        out[f"C{owner + 1}"] = entries
    return out


def measure_realm_geography(grid, land, elev, hydro, civ, settle, fant,
                            biome_id, names, *, physiographic_region=None,
                            physiographic_regions=None) -> Dict[str, Any]:
    """
    For each realm: named rivers, ranges, deserts, lakes and places of power
    whose cells fall mostly inside its travel-cost territory, plus its biome
    mix. When the saved physiographic map is supplied, the same territory mask
    also measures natural-region overlap for the Lands gazetteer. Returns
    {C1: {...}, C2: {...}}.
    """
    from .analysis import label_components, numbered
    # Which measured rank each feature number names (world/analysis.numbered).
    numbering = (names or {}).get("feature_order") or {}

    out: Dict[str, Any] = {}
    realm = getattr(settle, "realm", None)
    if realm is None:
        return out
    claimed = realm[realm >= 0]
    owner_count = int(claimed.max()) + 1 if claimed.size else 0
    n = max(len(getattr(civ, "cradles", []) or []),
            len(getattr(settle, "realm_seats", []) or []), owner_count)
    if n == 0:
        return out

    for i in range(n):
        out[f"C{i + 1}"] = {"rivers": [], "ranges": [], "deserts": [],
                            "lakes": 0, "lake_area_km2": 0.0,
                            "measurement_version": MEASUREMENT_VERSION,
                            "powers": [], "biomes": [],
                            "natural_regions": []}

    # --- biome mix ----------------------------------------------------
    for i in range(n):
        mask = (realm == i) & land
        if not mask.any():
            continue
        ids, inverse, counts = np.unique(biome_id[mask], return_inverse=True,
                                        return_counts=True)
        areas = np.bincount(inverse, weights=grid.cell_area_km2[mask])
        order = np.argsort(-areas, kind="stable")
        top = []
        for idx in order[:6]:
            bid = int(ids[idx])
            if 0 <= bid < len(BIOME_NAMES) and counts[idx] >= 3:
                top.append({"biome": BIOME_NAMES[bid],
                            "share_pct": round(float(areas[idx]) / float(areas.sum()) * 100.0, 1)})
        out[f"C{i + 1}"]["biomes"] = top

    # --- lakes ----------------------------------------------------------
    for i in range(n):
        mask = realm == i
        lake_cells = mask & np.asarray(getattr(hydro, "lake", np.zeros_like(land)), dtype=bool)
        out[f"C{i + 1}"]["lakes"] = int(lake_cells.sum())
        out[f"C{i + 1}"]["lake_area_km2"] = float(grid.cell_area_km2[lake_cells].sum())

    # --- rivers: the named ones, by majority of their channel cells ----
    # A named river is its whole course, through any lakes it crosses
    # (world/river_courses), under its lowest stretch's number.
    from .river_courses import numbered_courses
    traced = list(getattr(hydro, "rivers", None) or [])
    for i, riv in numbered_courses(hydro, numbering.get("rivers")):
        if i > 20:
            break
        paths = [traced[m]["path"] for m in riv.get("members") or [] if 0 <= m < len(traced)] \
            or [riv["path"]]
        cells = np.array([divmod(int(f), grid.w) for path in paths for f in path])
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
    for i, c in numbered(rcomps, numbering.get("ranges"), 16):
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
                  BIOME_INDEX["polar_desert"], BIOME_INDEX["sand_dunes"]]
    _, dcomps = label_components(grid, land & np.isin(biome_id, desert_ids),
                                 min_area_km2=60000.0)
    for i, c in numbered(dcomps, numbering.get("deserts"), 12):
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

    # --- natural regions ---------------------------------------------
    # This is the political/physical overlap boundary. Compute it here, where
    # the realm mask is already authoritative, instead of asking the Compendium
    # renderer to reproduce settlement's territory rules.
    overlaps = measure_natural_region_overlaps(
        realm, physiographic_region, physiographic_regions, n,
        getattr(grid, "cell_area_km2", None))
    for realm_id, entries in overlaps.items():
        out[realm_id]["natural_regions"] = entries

    return out


def measure_natural_region_links(
        physiographic_region, regions, realm_geography,
        cradles, secondary_centres, *, names=None, towns=()) -> Dict[str, Any]:
    """Invert measured overlap and locate generated settlement pages.

    The result is deliberately compact and identifier-based. Compendium rendering
    resolves names from the author-overlaid lore and name registry, so a text
    edit can rebuild links without re-running the simulation.
    """
    region_rows = [row for row in (regions or []) if isinstance(row, dict)]
    links = {
        str(row["id"]): {"realms": [], "settlements": []}
        for row in region_rows if row.get("id")
    }
    for realm_id, geography in (realm_geography or {}).items():
        if not isinstance(geography, dict):
            continue
        for overlap in geography.get("natural_regions") or []:
            if not isinstance(overlap, dict):
                continue
            target = links.get(str(overlap.get("id")))
            if target is None:
                continue
            target["realms"].append({
                "realm_id": str(realm_id),
                **{key: overlap[key] for key in (
                    "overlap_cells", "overlap_km2", "share_of_region_pct",
                    "share_of_realm_pct") if key in overlap},
            })

    region_map = np.asarray(physiographic_region)
    if region_map.ndim == 2:
        from .nations import settlement_roles
        roles = settlement_roles(names or {})
        for default, prefix, rows in (
                ("capital", "C", cradles or []),
                ("secondary_centre", "s", secondary_centres or []),
                (None, "t", towns if roles else ())):
            for index, settlement in enumerate(rows, 1):
                key = f"{prefix}{index}"
                kind = roles.get(key, default)
                if not kind or not isinstance(settlement, dict):
                    continue
                try:
                    row = int(settlement["row"])
                    column = int(settlement.get("col", settlement.get("column")))
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                if not (0 <= row < region_map.shape[0] and
                        0 <= column < region_map.shape[1]):
                    continue
                region_index = int(region_map[row, column])
                if not 0 <= region_index < len(region_rows):
                    continue
                region_id = str(region_rows[region_index].get("id") or "")
                if region_id in links:
                    links[region_id]["settlements"].append({
                        "id": key, "kind": kind.lower()})

    return links


def load_saved_natural_region_links(
        world_dir: str, regions, cradles, secondary_centres) -> Dict[str, Any]:
    """Recover Lands links for a pre-Phase-1.4 saved world.

    Fresh builds persist the compact link table in ``world_summary.json``.
    This adapter lets a lore-only Compendium rebuild use the already-saved realm
    and physiographic arrays instead of requiring a full re-simulation.
    """
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        return {}
    try:
        with np.load(data_path, allow_pickle=False) as saved:
            if not {"realm", "physiographic_region"} <= set(saved.files):
                return {}
            realm = np.asarray(saved["realm"])
            region_map = np.asarray(saved["physiographic_region"])
    except (OSError, ValueError, TypeError):
        return {}
    if realm.shape != region_map.shape or realm.ndim != 2:
        return {}
    claimed = realm[realm >= 0]
    realm_count = int(claimed.max()) + 1 if claimed.size else 0
    overlaps = measure_natural_region_overlaps(
        realm, region_map, regions, realm_count)
    geography = {
        realm_id: {"natural_regions": rows}
        for realm_id, rows in overlaps.items()
    }
    return measure_natural_region_links(
        region_map, regions, geography, cradles, secondary_centres)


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
    pages = {}

    world_name = lore.get("world_name", "The Realm")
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

    from .codex import _unique, page_stem, relink_text, renamed_pages
    # Its vault links reach the Compendium's pages, filed as they are there.
    renamed = renamed_pages(os.path.join(out_dir, "codex", "_generated"))
    files: set = set()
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
        move = ((stats.get("names") or {}).get("capital_moves") or {}).get(cid)
        if move:
            seat = move["seat"]
            group = {"C": "cradles", "s": "secondary_centres", "t": "towns"}[seat[0]]
            cradle = stats[group][int(seat[1:]) - 1]
        culture = cultures.get(r.get("culture_id"), {})

        lines = [
            f"# Realm Handbook — {name}",
            "",
            f"*Part of the **{world_name}** canon. Generated from the simulation; "
            "linked pages live in the Compendium, its Obsidian vault (codex/).*",
            "",
            "## The realm",
        ]
        government = lore_value(r, "government_type")
        government_desc = lore_value(r, "government_desc")
        if government is not None:
            suffix = f" — {government_desc}" if government_desc is not None else ""
            lines.append(f"- **Government**: {government}{suffix}")
        lines.extend(f"- **{label} (your design)**: {value.replace(chr(10), chr(10) + '  ')}"
                     for label, value in government_reading_rows(r))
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
                f"- **Territory**: {territory}% of {LAND_BASIS}")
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
                f"- **Climate**: {cradle.get('temp_annual_c', 0):z.1f} °C mean, "
                f"{cradle.get('precip_mm', 0):,.0f} mm/yr",
                f"- **River basin**: {cradle.get('drainage_km2', 0)/1e3:,.0f} k km² · "
                f"{to_the_sea(cradle)}",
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
        lake_area = g.get("lake_area_km2")
        if lake_area is not None:
            lines.append(f"- **Lakes**: {lake_area:,.0f} km² of standing water")
        else:
            # Legacy cell counts cannot establish area without their locations.
            lines.append(f"- **Lakes**: {lakes} mapped cells of standing water "
                         "(area not recorded)")
        realm_powers = g.get("powers", [])
        if realm_powers:
            lines.append(f"- **Places of power**: {', '.join(realm_powers)}")
        lines.append("")

        lines.append("## Foreign relations")
        if r.get("neighbours"):
            lines.append(f"- **Mapped neighbours**: {', '.join(f'[[{name}]]' for name in r['neighbours'])}")
        if r.get("known_world"):
            lines.append(f"- **Known world**: {r['known_world']}")
        if r.get("relations"):
            from .diplomacy import notable
            for label, names in notable(r):
                lines.append(f"- **{label}**: {', '.join(f'[[{name}]]' for name in names)}")
        else:
            for field in ("allies", "rivals"):
                if r.get(field):
                    label = field.title() + ("" if field_status(r, field) == "author" else " (suggested)")
                    lines.append(f"- **{label}**: {', '.join(f'[[{name}]]' for name in r[field])}")
        if r.get("disputes"):
            lines.append("Authored disputes:" if field_status(r, "disputes") == "author"
                         else "Dispute suggestions · not established:")
            lines.extend(f"- {dispute}" for dispute in r["disputes"])
        lines.append("")

        lines.append("## Trade")
        resources = [row for row in trade.get("resources") or [] if row.get("realm_id") == r.get("id")]
        if resources:
            heading, explanation = trade_section(trade, "resources")
            lines.extend([f"### {heading}", explanation])
            lines.extend(f"- **{row.get('location')}{' market' if row.get('scope') else ''}**: {row.get('name')}"
                         for row in resources)
            lines.append("")
        lines.append(trade_section(trade, "routes")[1])
        routes = [rt for rt in trade.get("routes", [])
                  if rt.get("origin") == capital or rt.get("destination") == capital]
        if routes:
            for rt in routes:
                hazard = lore_value(rt, "major_hazard")
                hazard_text = f" (hazard: {hazard})" if hazard is not None else ""
                lines.append(f"- **{rt.get('name', 'route')}**: "
                             f"[[{rt.get('origin')}]] ⇄ [[{rt.get('destination')}]] — "
                             f"{lore_value(rt, 'goods_traded') or 'cargo not recorded'}{hazard_text}")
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
        lines.append(TRAVEL_CHECK)
        lines.append("- [ ] Weather matches the biome and season for every scene")
        lines.append("- [ ] Names follow the realm's language family")
        lines.append("- [ ] Frontier scenes respect the realm borders on the atlas")
        lines.append("")
        lines.append(f"Vault links: [[{name}]] · [[{capital}]] · "
                     f"[[{culture.get('name', '')}]] · [[Timeline]] · [[Trade_and_Economy]]")

        own = page_stem(name, "realms") or f"Realm_{i + 1}"
        first = own.casefold() not in files
        fname = _unique(own, files)
        if first and _slug(name) and fname != _slug(name):
            renamed[name] = fname
        pages[fname + ".md"] = "\n".join(lines)
        index.append(f"- **[[{name}]]** — {r.get('government_type') or 'Realm'}, "
                     f"capital {capital}")

    if compact_realms:
        other_lines = [
            f"# Other Polities of {world_name}",
            "",
            ("> These secondary regions remain in the political raster and "
             "`world_lore.json`. Promote one in the Lore editor to include a "
             "full handbook on the next rebuild."),
            "",
            "| Polity | Capital | Government suggestion | Territory (land outside lakes) | Frontier pressure |",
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
        pages["Other_Polities.md"] = "\n".join(other_lines)
        index.extend([
            "",
            f"## Other polities ({len(compact_realms)})",
            "",
            "- [[Other_Polities|Open the compact secondary-polity index]]",
        ])

    if not realms and not compact_realms:
        # A world whose realms are left to the author has no handbook to
        # compile; the README says so instead of promising one per realm.
        index.extend([NO_REALMS_YET + " Each realm the author draws gets its "
                      "handbook here.", ""])

    pages["README.md"] = "\n".join(index)
    # Resolve the last link before comparing or writing a page. The emitted
    # text is what the old write-then-relink pass left on disk.
    pages = {name: relink_text(text, renamed) for name, text in pages.items()}
    path = _publish_handbooks(out_dir, pages)
    release_freed_blocks()
    return path


def _publish_handbooks(out_dir: str, pages: Dict[str, str]) -> str:
    from .codex import vault_page
    from .publication_reuse import PublicationReuse

    directory = os.path.join(out_dir, "handbooks")
    archive = "realm_handbooks.zip"
    zip_path = os.path.join(out_dir, archive)
    reuse = PublicationReuse(out_dir, name="handbooks")
    roster_key = reuse.key(list(pages))
    contents_key = reuse.key(list(pages.items()))
    files = [os.path.join("handbooks", name) for name in pages] + [archive]
    same_paths = False
    if os.path.isdir(directory) and not os.path.islink(directory) and not os.path.islink(zip_path):
        with os.scandir(directory) as entries:
            actual = {entry.name: entry.is_file(follow_symlinks=False) for entry in entries}
        same_paths = actual.keys() == pages.keys() and all(actual.values())

    if same_paths and reuse.can_keep("handbooks", contents_key, files):
        return zip_path

    # Changed names or order must still be written in a fresh directory, as
    # before. When only text changes, keep the verified archive's member
    # order and leave unchanged page timestamps alone.
    order = None
    if same_paths and reuse.can_keep("handbook roster", roster_key, [archive]):
        try:
            with zipfile.ZipFile(zip_path) as saved:
                members = saved.namelist()
        except (OSError, zipfile.BadZipFile):
            members = []
        if len(members) == len(pages) and set(members) == {f"handbooks/{name}" for name in pages}:
            order = members
    if order is None:
        if os.path.isdir(directory):
            remove_tree(directory)
        os.makedirs(directory, exist_ok=True)
    for name, text in pages.items():
        with vault_page(os.path.join(directory, name)) as page:
            page.write(text)

    if order is None:
        order = [os.path.relpath(os.path.join(root, name), out_dir)
                 for root, _, members in os.walk(directory) for name in members]
    with replacing(zip_path, ".zip") as staged:
        with zipfile.ZipFile(staged, "w", zipfile.ZIP_DEFLATED) as zipf:
            for relative in order:
                zipf.write(os.path.join(out_dir, relative), relative)
    reuse.record("handbook roster", roster_key, [archive])
    reuse.record("handbooks", contents_key, files)
    reuse.save()
    return zip_path


def with_distances(world_dir: str, zip_path: str) -> Optional[bytes]:
    """The saved handbooks with a distance chart between the world's capitals.

    The chart searches the saved ground once per capital and mode
    (world/distance_chart.py), seconds on a large world, so it is drawn when
    the handbooks are downloaded rather than on every build and lore save.
    The chart's page sits beside the realms' (``Distances.md`` and its SVG),
    the README lists it, and each realm's travel check links to it. A world
    with fewer than two capitals, or without the saved ground, has none:
    None, and the handbooks go as they were saved.
    """
    import io
    from .distance_chart import MAX_TOWNS, chart, chart_markdown, draw
    try:
        result = chart(world_dir, count=MAX_TOWNS)
    except (LookupError, ValueError, OSError):
        return None
    with open(zip_path, "rb") as handle:
        saved = handle.read()
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(saved)) as source, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            folder, _, name = item.filename.rpartition("/")
            if folder == "handbooks" and name == "README.md":
                data += ("\n\n## Distances\n\n- [[Distances]] — km and days between the "
                         "capitals, on foot, on horseback and by sea\n").encode("utf-8")
            elif folder == "handbooks" and name.endswith(".md"):
                data = data.replace(TRAVEL_CHECK.encode("utf-8"),
                                    (TRAVEL_CHECK + " ([[Distances]])").encode("utf-8"))
            target.writestr(item, data)
        target.writestr("handbooks/Distances.svg", draw(result, "svg"))
        target.writestr("handbooks/Distances.md", "![[Distances.svg]]\n\n" + chart_markdown(result))
    return out.getvalue()

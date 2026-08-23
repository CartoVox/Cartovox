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
    hb_dir = os.path.join(out_dir, "handbooks")
    if os.path.isdir(hb_dir):
        import shutil
        shutil.rmtree(hb_dir)
    os.makedirs(hb_dir, exist_ok=True)

    world_name = lore.get("world_name", "The Realm")
    cell_km2 = (stats.get("planet") or {}).get("map_scale_km_per_px_equator", 26.6) ** 2
    realms = lore.get("realms", [])
    cultures = {c.get("id"): c for c in lore.get("cultures", [])}
    geo = stats.get("realm_geography") or {}
    cradles = stats.get("cradles") or []
    trade = lore.get("trade") or {}
    timeline = lore.get("timeline") or []
    hooks = lore.get("story_hooks") or []
    all_events = [ev for era in timeline for ev in era.get("events", [])]

    index = [f"# {world_name} — Realm Handbooks", "",
             "> One compiled handbook per realm, for writing novels set in it. "
             "Everything below is measured from the simulation and linked to "
             "the Obsidian vault.", ""]

    for i, r in enumerate(realms):
        name = r.get("name", f"Realm {i + 1}")
        capital = r.get("capital", "—")
        cid = f"C{i + 1}"
        g = geo.get(cid, {})
        cradle = cradles[i] if i < len(cradles) else {}
        culture = cultures.get(r.get("culture_id"), {})

        lines = [
            f"# Realm Handbook — {name}",
            "",
            f"*Part of the **{world_name}** canon. Generated from the simulation; "
            "linked pages live in the Obsidian vault (codex/).*",
            "",
            "## The realm",
            f"- **Government**: {r.get('government_type', '—')} — "
            f"{r.get('government_desc', '')}",
            f"- **Motto**: *{r.get('motto', '—')}*",
            f"- **Ruler**: {r.get('ruler', {}).get('name', '—')} "
            f"({r.get('ruler', {}).get('personality', '')})",
            f"- **Secret motive**: {r.get('ruler', {}).get('secret_motive', '—')}",
            f"- **Culture**: {culture.get('name', '—')} — "
            f"archetype *{culture.get('archetype', '—')}*",
            f"- **Territory**: {r.get('territory_share_pct', '—')}% of the planet's land",
            "",
            f"## Capital — {capital}",
        ]
        if cradle:
            lines += [
                f"- **Position**: `{_fmt_coord(cradle.get('lat', 0), cradle.get('lon', 0))}`",
                f"- **Character**: {cradle.get('kind', '—')}",
                f"- **Biome**: {cradle.get('biome', '—')}",
                f"- **Climate**: {cradle.get('temp_annual_c', 0):.1f} °C mean, "
                f"{cradle.get('precip_mm', 0):,.0f} mm/yr",
                f"- **River basin**: {cradle.get('drainage_km2', 0)/1e3:,.0f} k km² · "
                f"{cradle.get('coast_distance_km', 0):,.0f} km to the sea",
            ]
        lines.append("")

        lines.append("## Geography inside the realm")
        biomes = ", ".join(f"{b['biome']} ({b['share_pct']}%)" for b in g.get("biomes", []))
        lines.append(f"- **Biomes**: {biomes or '—'}")
        lines.append(f"- **Rivers**: {', '.join(g.get('rivers', [])) or '—'}")
        lines.append(f"- **Mountain ranges**: {', '.join(g.get('ranges', [])) or '—'}")
        lines.append(f"- **Deserts**: {', '.join(g.get('deserts', [])) or '—'}")
        lakes = g.get("lakes", 0)
        lines.append(f"- **Lakes**: {lakes} cells of standing water "
                     f"(~{lakes * cell_km2:,.0f} km²)")
        realm_powers = g.get("powers", [])
        lines.append(f"- **Places of power**: {', '.join(realm_powers) or '—'}")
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
                lines.append(f"- **{rt.get('name', 'route')}**: "
                             f"[[{rt.get('origin')}]] ⇄ [[{rt.get('destination')}]] — "
                             f"{rt.get('goods_traded', '')} (hazard: {rt.get('major_hazard', '—')})")
        else:
            lines.append("- *No recorded routes touch the capital.*")
        lines.append("")

        lines.append("## History")
        evs = [ev for ev in all_events if _mentions(ev.get("event"), [name, capital])]
        if evs:
            for ev in evs:
                lines.append(f"- **{ev.get('year', '—')}**: {ev.get('event')}")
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

    with open(os.path.join(hb_dir, "README.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(index))

    zip_path = os.path.join(out_dir, "realm_handbooks.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for root, _, files in os.walk(hb_dir):
            for file in files:
                full = os.path.join(root, file)
                zipf.write(full, os.path.relpath(full, out_dir))
    return zip_path

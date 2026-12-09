"""Shared story across a ring system (K11 Phase 2, owner decision [2]).

When a ring system has ``shared_story = False`` (default), every ring keeps its
own independent peoples, trade, history, lore and Chronicle, and this module
writes nothing (removing ``ring_system_story.json`` if toggled off).

When ``shared_story = True``, :func:`weave_shared_story` links the built rings
into one shared history:
* **Spanning peoples** — leading cultures and realms anchor on one ring and
  hold charter colonies, sister seats or diaspora branches on sibling rings;
* **Inter-ring trade and travel routes** — measured transfer lanes linking hubs
  across rings with radial separation, plane-tilt delta, syzygy/node transfer
  cadence, and exchanged goods drawn from each ring's own trade resources;
* **Shared lore & unified Chronicle** — multi-ring eras and story hooks merged
  idempotently (prefixed ``ring-sys:``) into every ring's ``world_lore.json``,
  ``world_summary.json`` and Compendium vault, plus ``ring_system_story.json``
  at the system root.
"""

from __future__ import annotations

import copy
import os
import random
from collections.abc import Callable, Mapping
from typing import Any

from .manifest import atomic_write_json, read_json
from .ring_system import (
    DEFAULT_SYZYGY_DAYS,
    cross_ring_records,
    rings_by_radius,
)

SCHEMA_VERSION = 1
STORY_FILE = "ring_system_story.json"
_ERA_PREFIX = "ring-sys:"
_ROUTE_PREFIX = "ring-sys-route-"
_HOOK_PREFIX = "ring-sys-hook-"

_BRANCH_RELATIONS = (
    ("charter_colony", "Charter colony"),
    ("sister_seat", "Sister seat"),
    ("diaspora", "Diaspora branch"),
    ("pilgrim_branch", "Pilgrim enclave"),
)


def load_shared_story(world_dir: str) -> dict[str, Any] | None:
    """Read ``ring_system_story.json`` at system root, or None when absent."""
    if not world_dir:
        return None
    path = os.path.join(world_dir, STORY_FILE)
    if not os.path.isfile(path):
        return None
    data = read_json(path, None)
    return data if isinstance(data, dict) else None


def story_summary(world_dir: str) -> dict[str, Any] | None:
    """Compact counts of the shared system story, or None when inactive."""
    data = load_shared_story(world_dir)
    if not data:
        return None
    return {
        "spanning_peoples_count": len(data.get("spanning_peoples") or ()),
        "inter_ring_routes_count": len(data.get("inter_ring_routes") or ()),
        "shared_eras_count": len(data.get("timeline") or ()),
    }


def _ring_snapshot(entry: Mapping[str, Any], sheet_dir: str) -> dict[str, Any]:
    summary = read_json(os.path.join(sheet_dir, "world_summary.json"), {}) or {}
    lore = read_json(os.path.join(sheet_dir, "world_lore.json"), {}) or {}
    if not lore and isinstance(summary.get("lore"), Mapping):
        lore = dict(summary["lore"])
    realms = [r for r in (lore.get("realms") or ()) if isinstance(r, Mapping)]
    cultures = [c for c in (lore.get("cultures") or ()) if isinstance(c, Mapping)]
    resources = [r for r in ((lore.get("trade") or {}).get("resources") or ()) if isinstance(r, Mapping)]
    cities = (summary.get("names") or {}).get("cities") or {}
    capital = (
        str(realms[0].get("capital") or "")
        if realms else (str(next(iter(cities.values()), "")) if isinstance(cities, Mapping) else "")
    ) or str(entry.get("name") or entry.get("id"))
    goods = str(resources[0].get("name") or "") if resources else "ring staples and worked alloys"
    return {
        "entry": dict(entry),
        "sheet_dir": sheet_dir,
        "id": str(entry["id"]),
        "name": str(entry.get("name") or entry["id"]),
        "role": str(entry.get("role") or ""),
        "radius_km": float(entry.get("radius_km") or 0.0),
        "tilt_deg": float((entry.get("plane") or {}).get("tilt_deg", 0.0)),
        "precession_k": int((entry.get("plane") or {}).get("precession_k", 0)),
        "summary": summary,
        "lore": lore,
        "realms": realms,
        "cultures": cultures,
        "capital": capital,
        "goods": goods,
    }


def _transfer_window(a: Mapping[str, Any], b: Mapping[str, Any],
                     syzygy_days: float, precession_enabled: bool) -> tuple[float | None, str]:
    tilt_delta = abs(float(a["tilt_deg"]) - float(b["tilt_deg"]))
    rel_k = abs(int(a["precession_k"]) - int(b["precession_k"])) if precession_enabled else 0
    if rel_k > 0:
        return round(syzygy_days / rel_k, 1), "syzygy_transfer"
    if tilt_delta > 1.0:
        return round(syzygy_days / 2.0, 1), "node_ferry"
    return None, "orbital_shuttle"


def _strip_shared_lore(lore: dict[str, Any]) -> dict[str, Any]:
    """Remove generated shared-story entries while preserving independent & author lore."""
    cleaned = copy.deepcopy(lore)
    cleaned.pop("shared_system_story", None)
    if isinstance(cleaned.get("timeline"), list):
        cleaned["timeline"] = [
            era for era in cleaned["timeline"]
            if not (isinstance(era, Mapping) and str(era.get("id") or "").startswith(_ERA_PREFIX))
        ]
    if isinstance(cleaned.get("story_hooks"), list):
        cleaned["story_hooks"] = [
            hook for hook in cleaned["story_hooks"]
            if not (isinstance(hook, Mapping) and str(hook.get("id") or "").startswith(_HOOK_PREFIX))
        ]
    if isinstance(cleaned.get("trade"), dict):
        trade = dict(cleaned["trade"])
        trade.pop("inter_ring_routes", None)
        if isinstance(trade.get("routes"), list):
            trade["routes"] = [
                row for row in trade["routes"]
                if not (isinstance(row, Mapping) and str(row.get("id") or "").startswith(_ROUTE_PREFIX))
            ]
        cleaned["trade"] = trade
    if isinstance(cleaned.get("cultures"), list):
        for culture in cleaned["cultures"]:
            if isinstance(culture, dict):
                culture.pop("spans_rings", None)
    if isinstance(cleaned.get("realms"), list):
        for realm in cleaned["realms"]:
            if isinstance(realm, dict):
                realm.pop("ring_system_links", None)
    return cleaned


def _write_ring_lore(sheet_dir: str, summary: dict[str, Any], lore: dict[str, Any]) -> None:
    from .codex import build_codex_vault
    updated_summary = dict(summary)
    updated_summary["lore"] = lore
    atomic_write_json(os.path.join(sheet_dir, "world_lore.json"), lore)
    atomic_write_json(os.path.join(sheet_dir, "world_summary.json"), updated_summary)
    if os.path.isdir(os.path.join(sheet_dir, "codex")) or lore.get("realms") or lore.get("timeline"):
        try:
            build_codex_vault(sheet_dir, lore, updated_summary)
        except (OSError, ValueError, KeyError, TypeError):
            pass


def weave_shared_story(world_dir: str, system: Mapping[str, Any], *,
                       log_callback: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Weave spanning peoples, inter-ring trade/travel routes and a shared
    Chronicle across every built ring in ``world_dir``."""
    def say(line: str) -> None:
        if log_callback is not None:
            log_callback(line)

    snaps_by_id: dict[str, dict[str, Any]] = {}
    ordered_snaps: list[dict[str, Any]] = []
    for entry, sheet_dir in cross_ring_records(world_dir):
        snap = _ring_snapshot(entry, sheet_dir)
        snaps_by_id[snap["id"]] = snap
        ordered_snaps.append(snap)
    if len(ordered_snaps) < 2:
        return {}

    rng = random.Random(int(system.get("seed") or 0) * 1009 + 71)
    system_name = str(system.get("name") or "Ring System")
    paired = system.get("system_mode") == "planet_ring"
    primary_id = str(system.get("primary_ring_id") or ordered_snaps[0]["id"])
    primary = snaps_by_id.get(primary_id) or ordered_snaps[0]
    if paired and system.get("planet", {}).get("id") in snaps_by_id:
        planet_snap = snaps_by_id[system["planet"]["id"]]
        if planet_snap["realms"] or not primary["realms"]:
            primary = planet_snap
    clock = system.get("clock") if isinstance(system.get("clock"), Mapping) else {}
    syzygy_days = float(clock.get("syzygy_days") or DEFAULT_SYZYGY_DAYS)
    precession_on = bool(clock.get("precession_enabled", False))
    eclipses_on = bool(clock.get("eclipses_enabled", True))

    # 1. Spanning peoples: link leading cultures/realms across sibling rings.
    spanning_peoples: list[dict[str, Any]] = []
    siblings = [s for s in ordered_snaps if s["id"] != primary["id"]]
    anchor_count = min(3, max(1, len(ordered_snaps) - 1))
    anchor_pool: list[tuple[dict[str, Any], Mapping[str, Any] | None, Mapping[str, Any] | None]] = []
    for idx in range(anchor_count):
        home = primary if idx == 0 or idx < len(primary["realms"]) else ordered_snaps[idx % len(ordered_snaps)]
        realm = home["realms"][idx % len(home["realms"])] if home["realms"] else None
        culture = home["cultures"][idx % len(home["cultures"])] if home["cultures"] else None
        anchor_pool.append((home, realm, culture))

    for idx, (home, realm, culture) in enumerate(anchor_pool, 1):
        people_name = (
            str((culture or {}).get("name") or "")
            or str((realm or {}).get("culture_name") or "")
            or str((realm or {}).get("name") or "")
            or f"People of {home['name']}"
        )
        home_realm_name = str((realm or {}).get("name") or home["name"])
        home_capital = str((realm or {}).get("capital") or home["capital"])
        home_tongue = str((culture or {}).get("language_family") or (realm or {}).get("language_family") or "")
        partner_rings = [s for s in ordered_snaps if s["id"] != home["id"]]
        if len(partner_rings) > 2:
            partner_rings = partner_rings[:2] if idx == 1 else [partner_rings[(idx - 1) % len(partner_rings)]]
        branches: list[dict[str, Any]] = []
        for b_idx, partner in enumerate(partner_rings):
            p_realm = partner["realms"][(idx + b_idx - 1) % len(partner["realms"])] if partner["realms"] else None
            rel_key, rel_label = _BRANCH_RELATIONS[(idx + b_idx - 1) % len(_BRANCH_RELATIONS)]
            branches.append({
                "ring_id": partner["id"],
                "ring_name": partner["name"],
                "realm_id": str((p_realm or {}).get("id") or ""),
                "realm_name": str((p_realm or {}).get("name") or partner["name"]),
                "capital": str((p_realm or {}).get("capital") or partner["capital"]),
                "relation": rel_key,
                "relation_label": rel_label,
            })
        branch_names = ", ".join(f"{b['capital']} ({b['ring_name']})" for b in branches)
        spanning_peoples.append({
            "id": f"span-{idx}",
            "name": people_name,
            "home_ring_id": home["id"],
            "home_ring_name": home["name"],
            "home_realm_id": str((realm or {}).get("id") or ""),
            "home_realm": home_realm_name,
            "home_capital": home_capital,
            "home_tongue": home_tongue,
            "branches": branches,
            "summary": (
                f"{people_name} trace their origin to {home_capital} on {home['name']} "
                f"and maintain ties across {branch_names}."
            ),
            "canon_status": "generated_suggestion",
        })

    # 2. Inter-ring trade & travel routes (neighbouring rings by radius).
    by_radius = [snaps_by_id[row["id"]] for row in rings_by_radius(system) if row["id"] in snaps_by_id]
    if paired and system["planet"]["id"] in snaps_by_id:
        by_radius.insert(0, snaps_by_id[system["planet"]["id"]])
    route_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for i in range(len(by_radius) - 1):
        route_pairs.append((by_radius[i], by_radius[i + 1]))
    # Add one long-range chord route when 3+ rings exist.
    if len(by_radius) >= 3:
        route_pairs.append((by_radius[0], by_radius[-1]))

    inter_ring_routes: list[dict[str, Any]] = []
    for idx, (a, b) in enumerate(route_pairs, 1):
        radial_gap = round(abs(b["radius_km"] - a["radius_km"]), 1)
        tilt_delta = round(abs(b["tilt_deg"] - a["tilt_deg"]), 1)
        window_days, mode = _transfer_window(a, b, syzygy_days, precession_on)
        window_text = (
            f"every {window_days:g} days at plane crossing"
            if window_days is not None else "continuous coplanar ferry"
        )
        route_name = f"{a['name']} – {b['name']} Crossing"
        inter_ring_routes.append({
            "id": f"{_ROUTE_PREFIX}{idx}",
            "name": route_name,
            "kind": "inter_ring",
            "mode": mode,
            "origin": a["capital"],
            "origin_ring_id": a["id"],
            "origin_ring_name": a["name"],
            "destination": b["capital"],
            "destination_ring_id": b["id"],
            "destination_ring_name": b["name"],
            "radial_gap_km": radial_gap,
            "tilt_delta_deg": tilt_delta,
            "window_days": window_days,
            "goods": f"{a['goods']} ↔ {b['goods']}",
            "description": (
                f"Inter-ring trade and travel route between {a['capital']} ({a['name']}) and "
                f"{b['capital']} ({b['name']}), spanning {radial_gap:,.0f} km radially"
                + (f" across a {tilt_delta:g}° tilt ({window_text})." if tilt_delta > 0 else f" ({window_text}).")
            ),
            "canon_status": "generated_suggestion",
        })

        if paired:
            from .planet_ring import tether_specs
            from .ui_text import Figure, Text, say as translate
            lang = str(system.get("language") or "en")
            transport = "tether" if system.get("habitat_mode") == "outside" else "shuttle"
            service = Text("Tether elevator") if transport == "tether" else Text("Orbital shuttle")
            tethers = list(system.get("tethers") or tether_specs(system))
            tether_names = ", ".join(str(row.get("name") or "") for row in tethers)
            if transport == "tether" and tether_names:
                description = translate(
                    Text(
                        "{service} ({tethers}) climbs {altitude} km between {home} and {habitat}, carrying passengers and {goods}.",
                        service=service, tethers=tether_names, altitude=Figure(radial_gap, ",.0f"),
                        home=a["name"], habitat=b["name"], goods=inter_ring_routes[-1]["goods"],
                    ),
                    lang,
                )
            else:
                description = translate(
                    Text(
                        "{service} between {home} and {habitat} carries passengers and {goods}.",
                        service=service, home=a["name"], habitat=b["name"],
                        goods=inter_ring_routes[-1]["goods"],
                    ),
                    lang,
                )
            inter_ring_routes[-1].update(
                name=f"{a['name']} – {b['name']}",
                mode=transport,
                transport_mode=transport,
                window_days=None,
                tethers=tethers if transport == "tether" else [],
                description=description,
            )

    # 3. Shared system timeline & Chronicle eras.
    first_span = spanning_peoples[0]
    first_route = inter_ring_routes[0]
    first_branch = first_span["branches"][0] if first_span["branches"] else None
    syz_int = int(round(syzygy_days))
    year_shift = rng.randint(0, 40)
    shared_timeline: list[dict[str, Any]] = [
        {
            "id": f"{_ERA_PREFIX}era-founding",
            "era": f"First Hearths of {system_name}",
            "year": f"-{1200 + year_shift}",
            "summary": (
                f"Early settlements take root along {primary['name']}, led by {primary['capital']}, "
                f"while navigators chart the {len(ordered_snaps)} rings around their shared star."
            ),
            "shared_story": True,
            "events": [
                {
                    "id": f"{_ERA_PREFIX}ev-primary-hearth",
                    "year": f"-{1200 + year_shift}",
                    "event": f"[[{primary['capital']}]] rises as the anchor hearth of {primary['name']}.",
                    "participants": [first_span["home_realm"], primary["capital"]],
                    "location": primary["capital"],
                    "ring_id": primary["id"],
                    "ring_name": primary["name"],
                    "cause": f"High-suitability belt ground on {primary['name']} drew the earliest communities.",
                    "result": f"{primary['name']} becomes the reference ring for the system's shared history.",
                    "shared_story": True,
                    "canon_status": "generated_suggestion",
                },
            ],
        },
        {
            "id": f"{_ERA_PREFIX}era-crossing",
            "era": "The First Syzygy Crossings",
            "year": f"-{620 + year_shift}",
            "summary": (
                f"During a {syz_int}-day syzygy realignment, expeditions cross from "
                f"{first_span['home_ring_name']} to sibling rings, planting shared lineages across the system."
            ),
            "shared_story": True,
            "events": [
                {
                    "id": f"{_ERA_PREFIX}ev-first-crossing",
                    "year": f"-{620 + year_shift}",
                    "event": (
                        f"Explorers of {first_span['name']} cross from {first_span['home_capital']} "
                        f"({first_span['home_ring_name']}) to {first_branch['capital']} ({first_branch['ring_name']}) "
                        f"at syzygy."
                        if first_branch else
                        f"First inter-ring expeditions cross between the rings of {system_name} at syzygy."
                    ),
                    "participants": [
                        first_span["name"],
                        first_span["home_realm"],
                        *([first_branch["realm_name"]] if first_branch else []),
                    ],
                    "location": first_branch["capital"] if first_branch else primary["capital"],
                    "ring_id": first_branch["ring_id"] if first_branch else primary["id"],
                    "ring_name": first_branch["ring_name"] if first_branch else primary["name"],
                    "cause": f"Minimum transfer gap during the {syz_int}-day syzygy alignment.",
                    "result": f"{first_span['name']} span more than one ring with shared tongues and customs.",
                    "shared_story": True,
                    "canon_status": "generated_suggestion",
                },
            ],
        },
        {
            "id": f"{_ERA_PREFIX}era-charter",
            "era": "The Inter-Ring Trade Charter",
            "year": f"-{180 + year_shift}",
            "summary": (
                f"Scheduled crossings bind {first_route['origin']} ({first_route['origin_ring_name']}) "
                f"and {first_route['destination']} ({first_route['destination_ring_name']}) into one commercial network."
            ),
            "shared_story": True,
            "events": [
                {
                    "id": f"{_ERA_PREFIX}ev-trade-charter",
                    "year": f"-{180 + year_shift}",
                    "event": (
                        f"The {first_route['name']} opens regular traffic between "
                        f"{first_route['origin']} ({first_route['origin_ring_name']}) and "
                        f"{first_route['destination']} ({first_route['destination_ring_name']})."
                    ),
                    "participants": [first_route["origin"], first_route["destination"]],
                    "location": first_route["origin"],
                    "ring_id": first_route["origin_ring_id"],
                    "ring_name": first_route["origin_ring_name"],
                    "cause": f"Complementary goods across rings: {first_route['goods']}.",
                    "result": "Cross-ring trade treaties and shared calendars take hold.",
                    "shared_story": True,
                    "canon_status": "generated_suggestion",
                },
                *([{
                    "id": f"{_ERA_PREFIX}ev-eclipse-accord",
                    "year": f"-{90 + year_shift}",
                    "event": (
                        f"Outer-ring ports coordinate harvests and navigation around the {syz_int}-day "
                        f"syzygy and inner-ring eclipse bands."
                    ),
                    "participants": [s["name"] for s in ordered_snaps],
                    "location": by_radius[-1]["capital"],
                    "ring_id": by_radius[-1]["id"],
                    "ring_name": by_radius[-1]["name"],
                    "cause": "Recurring shadows cast by inner rings onto outer habitats.",
                    "result": "Shared almanacs mark syzygy days across every ring.",
                    "shared_story": True,
                    "canon_status": "generated_suggestion",
                }] if eclipses_on else []),
            ],
        },
        {
            "id": f"{_ERA_PREFIX}era-present",
            "era": f"{system_name} Today",
            "year": "Present",
            "summary": (
                f"Today {len(ordered_snaps)} inhabited rings share {len(spanning_peoples)} spanning "
                f"people lineages and {len(inter_ring_routes)} active inter-ring routes."
            ),
            "shared_story": True,
            "events": [
                {
                    "id": f"{_ERA_PREFIX}ev-present-system",
                    "year": "Present",
                    "event": (
                        f"All {len(ordered_snaps)} rings of {system_name} share one Chronicle, "
                        f"linked by {len(inter_ring_routes)} inter-ring routes."
                    ),
                    "participants": [s["name"] for s in ordered_snaps],
                    "location": primary["capital"],
                    "ring_id": primary["id"],
                    "ring_name": primary["name"],
                    "cause": "Shared story enabled across the ring system.",
                    "result": "Peoples, trade and lore span every ring; politics remain open to the author.",
                    "shared_story": True,
                    "canon_status": "generated_suggestion",
                },
            ],
        },
    ]

    if paired:
        # Planet + ring shared Chronicle: no sibling-ring syzygy; instead anchor
        # on the home world, the first ascent by tether or shuttle (and any fall
        # or recovery), the trade charter, and the shared present.
        planet_info = system.get("planet") or {}
        planet_snap = snaps_by_id.get(planet_info.get("id") or "planet") or ordered_snaps[0]
        ring_snap = next((s for s in ordered_snaps if s["id"] != planet_snap["id"]), primary)
        transport = "tether" if system.get("habitat_mode") == "outside" else "shuttle"
        via = "the orbital tether elevators" if transport == "tether" else "orbital shuttles"
        fate = str(planet_info.get("home_fate") or "")
        ascent_title = (
            f"The Exodus to {ring_snap['name']}" if fate in ("ruined", "recovering")
            else f"The Raising of {ring_snap['name']}" if transport == "tether"
            else f"First Ascent to {ring_snap['name']}"
        )
        ascent_summary = (
            f"Following the fall of {planet_snap['name']}, survivors establish {ring_snap['name']} "
            f"above their ruined home, watching its recovery from orbit."
            if fate == "recovering"
            else f"After the catastrophe on {planet_snap['name']}, settlers withdraw to {ring_snap['name']} "
                 f"overhead while preserving records of the world below."
            if fate == "ruined"
            else f"Expeditions from {planet_snap['name']} reach {ring_snap['name']} via {via}, "
                 f"binding the planet and its habitat into one shared history."
        )
        shared_timeline = [
            {
                "id": f"{_ERA_PREFIX}era-founding",
                "era": f"Early Ages of {planet_snap['name']}",
                "year": f"-{900 + year_shift}",
                "summary": (
                    f"Civilisation gathers round {planet_snap['capital']} on {planet_snap['name']} "
                    f"beneath the shadow arc of {ring_snap['name']}."
                ),
                "shared_story": True,
                "events": [{
                    "id": f"{_ERA_PREFIX}ev-primary-hearth",
                    "year": f"-{900 + year_shift}",
                    "event": f"[[{planet_snap['capital']}]] rises as the anchor hearth of {planet_snap['name']}.",
                    "participants": [first_span["home_realm"], planet_snap["capital"]],
                    "location": planet_snap["capital"],
                    "ring_id": planet_snap["id"],
                    "ring_name": planet_snap["name"],
                    "shared_story": True,
                    "canon_status": "generated_suggestion",
                }],
            },
            {
                "id": f"{_ERA_PREFIX}era-crossing",
                "era": ascent_title,
                "year": f"-{360 + year_shift}",
                "summary": ascent_summary,
                "shared_story": True,
                "events": [{
                    "id": f"{_ERA_PREFIX}ev-first-crossing",
                    "year": f"-{360 + year_shift}",
                    "event": first_route["description"],
                    "location": first_route["destination"],
                    "participants": [first_span["name"], planet_snap["name"], ring_snap["name"]],
                    "ring_id": ring_snap["id"],
                    "ring_name": ring_snap["name"],
                    "shared_story": True,
                    "canon_status": "generated_suggestion",
                }],
            },
            {
                "id": f"{_ERA_PREFIX}era-charter",
                "era": "Tether Trade Charter" if transport == "tether" else "Orbital Shuttle Charter",
                "year": f"-{120 + year_shift}",
                "summary": (
                    f"Scheduled crossings by {via} bind {first_route['origin']} ({planet_snap['name']}) "
                    f"and {first_route['destination']} ({ring_snap['name']})."
                ),
                "shared_story": True,
                "events": [{
                    "id": f"{_ERA_PREFIX}ev-trade-charter",
                    "year": f"-{120 + year_shift}",
                    "event": (
                        f"{first_route['name']} opens regular passenger and cargo service carrying {first_route['goods']}."
                    ),
                    "location": first_route["origin"],
                    "participants": [first_route["origin"], first_route["destination"]],
                    "ring_id": planet_snap["id"],
                    "ring_name": planet_snap["name"],
                    "shared_story": True,
                    "canon_status": "generated_suggestion",
                }],
            },
            {
                "id": f"{_ERA_PREFIX}era-present",
                "era": f"{system_name} Today",
                "year": "Present",
                "summary": (
                    f"Today {planet_snap['name']} and {ring_snap['name']} share {len(spanning_peoples)} spanning "
                    f"lineages connected by {via}."
                ),
                "shared_story": True,
                "events": [{
                    "id": f"{_ERA_PREFIX}ev-present-system",
                    "year": "Present",
                    "event": f"{planet_snap['name']} and {ring_snap['name']} share one Chronicle across both bodies.",
                    "location": ring_snap["capital"],
                    "participants": [planet_snap["name"], ring_snap["name"]],
                    "ring_id": ring_snap["id"],
                    "ring_name": ring_snap["name"],
                    "shared_story": True,
                    "canon_status": "generated_suggestion",
                }],
            },
        ]

    story_doc: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "system_name": system_name,
        "seed": int(system.get("seed") or 0),
        "syzygy_days": syzygy_days,
        "ring_count": len(ordered_snaps),
        "spanning_peoples": spanning_peoples,
        "inter_ring_routes": inter_ring_routes,
        "timeline": shared_timeline,
    }
    atomic_write_json(os.path.join(world_dir, STORY_FILE), story_doc)

    # 4. Merge shared story into each ring's world_lore.json, summary & Compendium.
    for snap in ordered_snaps:
        rid = snap["id"]
        lore = _strip_shared_lore(snap["lore"])
        # Attach spanning-people links on matching cultures and realms.
        for sp in spanning_peoples:
            involves = sp["home_ring_id"] == rid or any(b["ring_id"] == rid for b in sp["branches"])
            if not involves:
                continue
            partners = [
                {"ring_id": sp["home_ring_id"], "ring_name": sp["home_ring_name"],
                 "realm_name": sp["home_realm"], "capital": sp["home_capital"], "role": "homeland"}
            ] + [
                {"ring_id": b["ring_id"], "ring_name": b["ring_name"],
                 "realm_name": b["realm_name"], "capital": b["capital"], "role": b["relation"]}
                for b in sp["branches"]
            ]
            other_rings = [p for p in partners if p["ring_id"] != rid]
            if isinstance(lore.get("cultures"), list):
                for culture in lore["cultures"]:
                    if not isinstance(culture, dict):
                        continue
                    if (sp["home_ring_id"] == rid and culture.get("name") == sp["name"]) or (
                        any(b["ring_id"] == rid for b in sp["branches"])
                        and not culture.get("spans_rings")
                    ):
                        culture["spans_rings"] = other_rings
                        break
            if isinstance(lore.get("realms"), list):
                target_realm_id = (
                    sp["home_realm_id"] if sp["home_ring_id"] == rid
                    else next((b["realm_id"] for b in sp["branches"] if b["ring_id"] == rid), "")
                )
                for realm in lore["realms"]:
                    if not isinstance(realm, dict):
                        continue
                    if (target_realm_id and realm.get("id") == target_realm_id) or (
                        not target_realm_id and not realm.get("ring_system_links")
                    ):
                        links = list(realm.get("ring_system_links") or ())
                        links.extend(other_rings)
                        realm["ring_system_links"] = links
                        break

        # Attach inter-ring trade & travel routes touching this ring.
        ring_routes = [
            copy.deepcopy(r) for r in inter_ring_routes
            if r["origin_ring_id"] == rid or r["destination_ring_id"] == rid
        ]
        trade = dict(lore.get("trade") or {})
        trade["inter_ring_routes"] = ring_routes
        existing_routes = list(trade.get("routes") or ())
        existing_routes.extend(ring_routes)
        trade["routes"] = existing_routes
        lore["trade"] = trade

        # Prepend shared multi-ring Chronicle eras ahead of ring-local eras.
        existing_timeline = list(lore.get("timeline") or ())
        lore["timeline"] = copy.deepcopy(shared_timeline) + existing_timeline

        # Add a shared-story hook referencing sibling rings.
        hooks = list(lore.get("story_hooks") or ())
        if ring_routes:
            lead_route = ring_routes[0]
            other_name = (lead_route["destination_ring_name"]
                          if lead_route["origin_ring_id"] == rid else lead_route["origin_ring_name"])
            hooks.insert(0, {
                "id": f"{_HOOK_PREFIX}{rid}",
                "title": f"Crossing to {other_name}",
                "synopsis": lead_route["description"],
                "canon_status": "generated_suggestion",
            })
            lore["story_hooks"] = hooks

        lore["shared_system_story"] = {
            "enabled": True,
            "system_name": system_name,
            "spanning_peoples": spanning_peoples,
            "inter_ring_routes": ring_routes,
        }
        _write_ring_lore(snap["sheet_dir"], snap["summary"], lore)

    say(
        f"shared story woven across {len(ordered_snaps)} rings: "
        f"{len(spanning_peoples)} spanning peoples, {len(inter_ring_routes)} inter-ring routes, "
        f"{len(shared_timeline)} shared eras"
    )
    return story_doc


def unweave_shared_story(world_dir: str, system: Mapping[str, Any], *,
                         log_callback: Callable[[str], None] | None = None) -> None:
    """Restore independent per-ring lore and remove ``ring_system_story.json``."""
    _ = system
    story_path = os.path.join(world_dir, STORY_FILE)
    if os.path.isfile(story_path):
        os.remove(story_path)
    count = 0
    for entry, sheet_dir in cross_ring_records(world_dir):
        snap = _ring_snapshot(entry, sheet_dir)
        lore = _strip_shared_lore(snap["lore"])
        _write_ring_lore(sheet_dir, snap["summary"], lore)
        count += 1
    if log_callback is not None:
        log_callback(f"shared story disabled: restored independent lore on {count} rings")

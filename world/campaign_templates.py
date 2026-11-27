"""Campaign templates: a campaign's setup, kept to start another from, in any world.

A campaign is mostly places -- tracks, regions, fog, territory and arrows are
all coordinates on one world -- so a template keeps what is not: what the
players are called and told, which maps and lore they may see, whether the
fog is on, the season the clock starts in, the party and other tokens (by
name, kind, colour and sight, without a place), and the quests as written,
open again. Templates live in the data root beside the worlds, so every
world can start a campaign from one; a campaign started from one puts its
tokens at the world's first capital, to be moved.
"""
from __future__ import annotations

import copy
import os
import time
from typing import Any, Dict, List, Mapping, Optional

FILE = "campaign_templates.json"
SCHEMA_VERSION = 1
MAX_TEMPLATES = 60


def _path() -> str:
    from .paths import data_root
    return os.path.join(str(data_root()), FILE)


def _read() -> List[Dict[str, Any]]:
    from .manifest import read_json
    data = read_json(_path(), {}) or {}
    rows = data.get("templates") if isinstance(data, dict) else None
    return [row for row in rows or [] if isinstance(row, dict) and row.get("id")]


def _write(rows: List[Dict[str, Any]]) -> None:
    from .manifest import atomic_write_json
    os.makedirs(os.path.dirname(_path()), exist_ok=True)
    atomic_write_json(_path(), {"schema_version": SCHEMA_VERSION, "templates": rows})


def summary(row: Mapping[str, Any]) -> Dict[str, Any]:
    setup = row.get("setup") or {}
    return {"id": row["id"], "title": row.get("title") or "Campaign template", "saved_at": row.get("saved_at"),
            "tokens": len(setup.get("tokens") or []), "quests": len(setup.get("quests") or [])}


def list_templates() -> List[Dict[str, Any]]:
    return [summary(row) for row in _read()]


def setup_of(campaign: Mapping[str, Any]) -> Dict[str, Any]:
    """What of a campaign travels to another world."""
    return {
        "name": campaign.get("name"),
        "player_title": campaign.get("player_title"),
        "player_summary": campaign.get("player_summary"),
        "base_map_view": campaign.get("base_map_view"),
        "visible_map_views": list(campaign.get("visible_map_views") or []),
        "visible_lore_categories": list(campaign.get("visible_lore_categories") or []),
        "fog_enabled": bool((campaign.get("fog") or {}).get("enabled")),
        "start_day_of_year": (campaign.get("clock") or {}).get("start_day_of_year", 0.0),
        "tokens": [{key: token.get(key) for key in ("name", "kind", "colour", "player_visible", "notes", "reveal_km")
                    if key in token} | {key: copy.deepcopy(token[key]) for key in ("military_source", "military_source_error") if key in token}
                   for token in campaign.get("tokens") or []],
        "quests": [{key: quest.get(key) for key in ("title", "notes", "player_text", "player_visible")}
                   for quest in campaign.get("quests") or []],
    }


def save(campaign: Mapping[str, Any], title: str) -> Dict[str, Any]:
    """Keep a campaign's setup as a template; one of the same title is replaced."""
    title = " ".join(str(title or "").split())[:80] or str(campaign.get("name") or "Campaign template")
    rows = [row for row in _read() if row.get("title") != title]
    if len(rows) >= MAX_TEMPLATES:
        raise ValueError(f"Keep at most {MAX_TEMPLATES} campaign templates; delete one first")
    from .annotations import identifier
    row = {"id": identifier("template"), "title": title, "saved_at": int(time.time()), "setup": setup_of(campaign)}
    rows.append(row)
    _write(rows)
    return summary(row)


def delete(template_id: str) -> None:
    rows = _read()
    if not any(row["id"] == template_id for row in rows):
        raise KeyError("Campaign template not found")
    _write([row for row in rows if row["id"] != template_id])


def _first_capital(world_dir: str) -> Dict[str, float]:
    from .manifest import read_json
    summary_ = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    for key in ("cradles", "secondary_centres", "towns"):
        for row in summary_.get(key) or []:
            if isinstance(row, Mapping) and isinstance(row.get("lat"), (int, float)):
                return {"lat": float(row["lat"]), "lon": float(row["lon"])}
    return {"lat": 0.0, "lon": 0.0}


def campaign_from(template_id: str, world_dir: str, name: Optional[str] = None) -> Dict[str, Any]:
    """A new campaign (not yet normalised) with a template's setup."""
    row = next((item for item in _read() if item["id"] == template_id), None)
    if row is None:
        raise KeyError("Campaign template not found")
    return from_setup(row.get("setup") or {}, world_dir, name or (row.get("setup") or {}).get("name") or row["title"])


def from_setup(setup, world_dir, name):
    setup = copy.deepcopy(setup)
    start = _first_capital(world_dir)
    return {
        "name": " ".join(str(name or "").split())[:80] or setup.get("name") or "Campaign",
        "player_title": setup.get("player_title"),
        "player_summary": setup.get("player_summary"),
        "base_map_view": setup.get("base_map_view"),
        "visible_map_views": setup.get("visible_map_views") or None,
        "visible_lore_categories": setup.get("visible_lore_categories") or [],
        "clock": {"day": 0, "start_day_of_year": setup.get("start_day_of_year") or 0.0},
        "fog": {"enabled": bool(setup.get("fog_enabled")), "steps": []},
        "tokens": [{**token, **start} for token in setup.get("tokens") or [] if isinstance(token, Mapping)],
        "quests": [{**quest, "status": "open"} for quest in setup.get("quests") or [] if isinstance(quest, Mapping)],
    }

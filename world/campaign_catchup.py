"""A closed campaign session as a handout for one returning player."""
from __future__ import annotations

import hashlib
import json
from typing import Mapping

from . import campaign_fog
from .lore_map import build_lore_overlay
from .player_handout import _campaign, campaign_features, visible

PLACE_ACTIONS = {"journey", "accepted", "declined"}
SIMPLE_ACTIONS = {"roll", "move", "note"}
PLAYER_ACTIONS = SIMPLE_ACTIONS | {"journey"}
PLACE_LINKS = {"pin", "place"}


def _known_places(world_dir: str, campaign: Mapping) -> dict[str, str]:
    try:
        lore = build_lore_overlay(world_dir, prepare=False)
    except (OSError, ValueError, TypeError, KeyError):
        return {}
    radius = float((lore.get("planet") or {}).get("radius_km") or 6371.0)
    return {row["id"]: row["name"] for row in campaign_features(lore, campaign)
            if visible(row, campaign)
            and campaign_fog.visible(campaign.get("fog"), row["lon"], row["lat"], radius)}


def _cards(campaign, session):
    return sorted((card for card in campaign["board"]["cards"]
                   if card["player_visible"] and card["day"] is not None
                   and session["start_day"] <= card["day"] <= session["end_day"]),
                  key=lambda card: card["day"])


def _events(cards, known):
    """Read the public projection and fingerprint precisely what it shares."""
    for card in cards:
        links = card["links"]
        if any(link["kind"] not in PLACE_LINKS or link.get("released") or link["id"] not in known
               for link in links):
            continue
        event = {"day": card["day"], "title": card["title"],
                 "places": list(dict.fromkeys(known[link["id"]] for link in links))}
        source = (card["id"], event, [(link["kind"], link["id"]) for link in links])
        receipt = hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()
        yield receipt, event


def capture_events(world_dir, campaign, session):
    """Keep only the event views the table could see when the session closed."""
    cards = _cards(campaign, session)
    known = _known_places(world_dir, campaign) if any(card["links"] for card in cards) else {}
    return [key for key, _ in _events(cards, known)]


def _activity(rows, known):
    for row in rows:
        if row["private"]:
            continue
        kind = row["kind"]
        if kind in PLACE_ACTIONS and row.get("feature_id") in known:
            yield {"kind": kind, "day": row["day"], "place": known[row["feature_id"]]}
        elif kind in SIMPLE_ACTIONS:
            # Raw log text can carry token labels or free-form notes.
            yield {"kind": kind, "day": row["day"]}


def build(world_dir: str, campaign_id: str, session_id: str, player: str,
          roster: Mapping[str, str]) -> dict:
    if not campaign_id:
        raise KeyError("campaign")
    current = _campaign(world_dir, campaign_id)
    session = next((row for row in current["sessions"]
                    if row["id"] == session_id and row["end_day"] is not None), None)
    if session is None:
        raise KeyError("session")
    rows = current["player_log"]
    players = {row["player_key"]: row["by"] for row in rows if row.get("player_key") and row["by"]}
    players.update(roster)
    if not player:
        return {"players": [{"key": key, "name": name} for key, name in
                            sorted(players.items(), key=lambda item: (item[1].casefold(), item[0]))]}
    if player not in players:
        raise KeyError("player")
    own = [row for row in rows if row.get("player_key") == player and row.get("session_id") == session_id]
    # A recipient needs their own authenticated participation in this session
    # to receive its shared events. A GM's later reply to a proposal alone
    # does not establish participation then.
    held = set(session["catchup_events"]) if any(row["kind"] in PLAYER_ACTIONS for row in own) else set()
    cards = _cards(current, session) if held else []
    known = (_known_places(world_dir, current)
             if any(card["links"] for card in cards) or any(row["kind"] in PLACE_ACTIONS for row in own) else {})
    return {"recipient": players[player], "session": session["number"],
            "start_day": session["start_day"], "end_day": session["end_day"],
            "events": [row for key, row in _events(cards, known) if key in held],
            "activity": list(_activity(own, known))}

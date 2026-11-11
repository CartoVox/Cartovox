"""The world's chronicle from play: what a campaign made happen, as history.

A campaign's own doings are written into the Chronicle (world/historical_maps.py)
as one era named for the campaign, each event dated in the world's calendar
(the campaign's culture calendar where it keeps one) by the campaign day it
happened on:

* every battle the game master applied (world/campaign_battles.py), at its
  field, with its sides and its players' summary;
* every territory change that gave towns to a realm or to no one
  (world/living_world.py ``Politics``), as its outline, until it was handed
  back;
* every piece of news told to the players (``living.revealed``) that is not
  one of those, at the town it was told from.

Writing again adds what is new and leaves the events already written as they
stand, so an author's edits in the Chronicle are kept; Undo in the Chronicle
takes the whole writing back.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Tuple

#: The Chronicle event type of each kind of news (world/living_world.py).
NEWS_TYPES = {"war": "war", "battle": "war", "conquest": "border", "peace": "politics", "storm": "disaster",
              "heatwave": "disaster", "cold_snap": "disaster", "harvest": "disaster", "sighting": "other"}
#: The marker of an event the campaign wrote, before its campaign and record.
SOURCE = "play"


def era_id(campaign: Mapping[str, Any]) -> str:
    return f"era_play_{campaign['id']}"[:100]


def _dating(world_dir: str, campaign: Mapping[str, Any]):
    """A campaign day as the Chronicle dates it: (year, day of the year)."""
    from .calendar_designer import civil_date
    from .campaign import campaign_calendar
    from .living_world import facts
    world = facts(world_dir)
    design = campaign_calendar(world_dir, campaign, world.calendar)
    start = float((campaign.get("clock") or {}).get("start_day_of_year") or 0.0)

    def when(day: int) -> Tuple[int, int]:
        absolute = start + int(day)
        index = math.floor(absolute / world.year_days)
        year = int(civil_date(design, world.calendar, absolute)["year"]) if design is not None else index + 1
        return year, int(math.floor(absolute - index * world.year_days)) + 1

    return when


def play_events(world_dir: str, campaign: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The Chronicle events a campaign's play has made, oldest first."""
    from .living_world import facts, politics
    world = facts(world_dir)
    held = politics(world_dir, campaign)
    when = _dating(world_dir, campaign)
    stem = f"{SOURCE}:{campaign['id']}"
    out: List[Dict[str, Any]] = []

    def add(key: str, day: int, event_type: str, title: str, description: str, geometry: Dict[str, Any],
            participants: List[str], until: Optional[int] = None) -> None:
        year, day_of_year = when(day)
        out.append({"id": f"{stem}:{key}"[:100], "source_event_id": f"{stem}:{key}"[:120], "type": event_type,
                    "title": title, "description": description, "geometry": geometry,
                    "participants": participants, "year": year, "day_of_year": day_of_year,
                    "end_year": when(until)[0] if until is not None else None, "persistent": until is None
                    and event_type == "border", "canon_status": "author_canon", "_day": int(day)})

    for battle in campaign.get("battles") or []:
        place = battle.get("place") or {}
        if not battle.get("applied") or place.get("lat") is None:
            continue
        sides = [str(side.get("name")) for side in (battle.get("setup") or {}).get("sides") or []
                 if isinstance(side, Mapping) and side.get("name")]
        add(f"battle:{battle['id']}", int(battle.get("day") or 0), "war", str(battle.get("title") or "Battle"),
            str(battle.get("player_summary") or ""),
            {"type": "point", "coordinates": [float(place["lon"]), float(place["lat"])]}, sides)
    by_id = {str(row.get("id")): row for row in campaign.get("territory") or []}
    for conquest in held.conquests:
        row = by_id.get(conquest["id"]) or {}
        towns = sorted(conquest["towns"], key=lambda town: world.by_id[town]["name"])
        taker = world.realms.get(conquest["realm"])
        losers = [world.realms[realm] for realm in conquest["taken_from"] if realm in world.realms]
        names = ", ".join(world.by_id[town]["name"] for town in towns[:8]) + (" …" if len(towns) > 8 else "")
        description = (f"{taker} takes {names}" if taker else f"{names} held by no one") + (
            f" from {', '.join(losers)}." if losers else ".")
        if row.get("notes"):
            description += f" {row['notes']}"
        title = str(row.get("title") or "")
        if not title or title == "Border change":
            title = f"{taker} takes {world.by_id[towns[0]]['name']}" if taker else f"{world.by_id[towns[0]]['name']} is lost"
        add(f"conquest:{conquest['id']}", conquest["from"], "border", title, description,
            {"type": "area", "coordinates": [list(point) for point in row.get("points") or []]},
            [name for name in [taker, *losers] if name], conquest["until"])
    written = {row["id"] for row in out}
    for row in (campaign.get("living") or {}).get("revealed") or []:
        kind = str(row["id"]).split(":", 1)[0]
        if kind in ("battle", "conquest") or kind not in NEWS_TYPES:
            continue
        key = f"news:{row['id']}"
        if f"{stem}:{key}"[:100] in written:
            continue
        geometry = ({"type": "point", "coordinates": [float(row["lon"]), float(row["lat"])]}
                    if row.get("lat") is not None and row.get("lon") is not None else {"type": "point", "coordinates": []})
        text = str(row.get("text") or "")
        # Dated when it happened (the last part of its id), not when the party heard it.
        happened = str(row["id"]).rsplit(":", 1)[-1]
        day = int(happened) if happened.isdigit() else int(row.get("day") or 0)
        add(key, day, NEWS_TYPES[kind], text.rstrip(".")[:180], text, geometry, [])
    out.sort(key=lambda row: (row["_day"], row["id"]))
    return out


def write_chronicle(world_dir: str, campaign: Mapping[str, Any]) -> Dict[str, Any]:
    """Write a campaign's play into the Chronicle as its own era; what was
    written: the era, the events added and the ones already there."""
    from .historical_maps import load_historical_map, update_historical_map
    events = play_events(world_dir, campaign)
    era = era_id(campaign)
    current = next((row for row in load_historical_map(world_dir)["eras"] if row["id"] == era), None)
    have = {row.get("source_event_id") for row in (current or {}).get("events") or []}
    fresh = [{key: value for key, value in row.items() if key != "_day"}
             for row in events if row["source_event_id"] not in have]
    years = [row["year"] for row in events]
    name = str(campaign.get("name") or "Campaign")
    record = {"id": era, "title": f"The campaign: {name}",
              "year_label": (f"Year {min(years)}" + (f"–{max(years)}" if max(years) > min(years) else ""))
              if years else "Undated",
              "start_year": min(years) if years else None, "end_year": max(years) + 1 if years else None,
              "summary": (f"Written from play in {name}: the battles applied, the borders the game master "
                          "redrew and the news told to the players, each on the day it happened.")}
    if fresh or current is None:
        update_historical_map(world_dir, {"action": "write_play", "era": record, "events": fresh, "name": name})
    return {"era_id": era, "title": record["title"], "added": len(fresh), "kept": len(events) - len(fresh)}

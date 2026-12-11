"""What the table recorded during a session, as a draft of "What happened".

End session asks the game master what happened. Most of it the table
already knows: the days the clock moved, where each token went and how
far, the quests opened and closed, the secrets ticked as found, the battles
fought and the towns the party's fog cleared. ``draft`` reads those for one
session (the one in play by default) and writes them as plain sentences the
game master edits before ending the session; nothing is saved here.

Each line is a ``Text`` (world/ui_text.py), so the client says it in the
reader's language. Every read is of the campaign and the world's gazetteer;
the world is never changed.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from . import campaign_fog
from .ui_text import Text

#: A token's start or end is "near" the nearest town within this distance.
NEAR_KM = 100.0
#: Towns the fog cleared, named in full up to this many.
TOWNS_NAMED = 8


def _towns(world_dir: str) -> list:
    from .gazetteer import build_gazetteer_index
    try:
        entries = build_gazetteer_index(world_dir)["entries"]
    except (OSError, KeyError, ValueError):
        return []
    return [row for row in entries if row.get("kind") == "cities" and row.get("lat") is not None
            and row.get("name")]


def _nearest(world_dir: str, towns: list, lat: float, lon: float) -> Optional[str]:
    from .campaign import km_between
    best = None
    for row in towns:
        km = km_between(world_dir, lat, lon, float(row["lat"]), float(row["lon"]))
        if km <= NEAR_KM and (best is None or km < best[0]):
            best = (km, row["name"])
    return None if best is None else best[1]


def _session(campaign: Mapping[str, Any], session_id: Any) -> Mapping[str, Any]:
    sessions = campaign.get("sessions") or []
    if session_id:
        found = next((row for row in sessions if row["id"] == str(session_id)), None)
    else:
        found = next((row for row in sessions if row["end_day"] is None), None)
    if found is None:
        raise KeyError("No session is in play: start one first" if not session_id else "Session not found")
    return found


def _journey(world_dir: str, token: Mapping[str, Any], first: int, last: int) -> Optional[Dict[str, Any]]:
    """The token's way through the session's days: where it stood as the
    session began (its last step before it), its steps during it, and how
    far that is."""
    from .campaign import km_between
    trail = token.get("trail") or []
    before = [step for step in trail if step["day"] < first]
    during = [step for step in trail if first <= step["day"] <= last]
    if not during:
        return None
    points = ([before[-1]] if before else []) + during
    km = sum(km_between(world_dir, a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(points, points[1:]))
    if km < 0.5:
        return None
    return {"from": points[0], "to": points[-1], "km": km}


def draft(world_dir: str, campaign: Mapping[str, Any], session_id: Any = None) -> Dict[str, Any]:
    """The session's record as lines for "What happened"."""
    from .campaign import campaign_calendar, day_label, world_calendar
    session = _session(campaign, session_id)
    clock = campaign.get("clock") or {}
    first = int(session["start_day"])
    last = int(session["end_day"]) if session["end_day"] is not None else max(first, int(clock.get("day") or 0))
    calendar = world_calendar(world_dir)
    design = campaign_calendar(world_dir, campaign, calendar)
    lines: List[Any] = []
    if last > first:
        lines.append(Text("From {first} to {last}: {count} days.",
                          first=day_label(calendar, clock, first, design),
                          last=day_label(calendar, clock, last, design), count=last - first))
    else:
        lines.append(Text("All on {date}.", date=day_label(calendar, clock, first, design)))

    towns = None
    for token in campaign.get("tokens") or []:
        way = _journey(world_dir, token, first, last)
        if way is None:
            continue
        if towns is None:
            towns = _towns(world_dir)
        start = _nearest(world_dir, towns, way["from"]["lat"], way["from"]["lon"])
        end = _nearest(world_dir, towns, way["to"]["lat"], way["to"]["lon"])
        values = {"name": token.get("name") or "", "km": int(round(way["km"]))}
        if start and end and start != end:
            lines.append(Text("{name} travelled {km} km, from near {start} to near {end}.", start=start, end=end, **values))
        elif end:
            lines.append(Text("{name} travelled {km} km and ended near {end}.", end=end, **values))
        else:
            lines.append(Text("{name} travelled {km} km.", **values))

    for quest in campaign.get("quests") or []:
        closed = quest.get("closed_day")
        if closed is not None and first <= closed <= last and quest.get("status") in ("done", "failed"):
            lines.append(Text("Quest done: {title}." if quest["status"] == "done" else "Quest failed: {title}.",
                              title=quest["title"]))
        elif first <= int(quest.get("opened_day") or 0) <= last and quest.get("status") == "open":
            lines.append(Text("New quest: {title}.", title=quest["title"]))

    for secret in session.get("secrets") or []:
        if secret.get("found"):
            lines.append(Text("Found: {text}", text=secret["text"]))

    for battle in campaign.get("battles") or []:
        if first <= int(battle.get("day") or 0) <= last:
            lines.append(Text("Battle: {title}.", title=battle["title"]))

    revealed = _towns_revealed(world_dir, campaign, session, towns)
    if revealed:
        shown = revealed[:TOWNS_NAMED]
        names = ", ".join(shown)
        lines.append(Text("The party learned of {names}." if len(revealed) <= TOWNS_NAMED
                          else "The party learned of {names} and {count} more places.",
                          names=names, count=len(revealed) - len(shown)))
    return {"campaign_id": campaign["id"], "session_id": session["id"], "number": session["number"],
            "lines": lines}


def _towns_revealed(world_dir: str, campaign: Mapping[str, Any], session: Mapping[str, Any],
                    towns: Optional[list]) -> list:
    """Towns the fog showed by the session's end that it hid as it began:
    read against the snapshot the session before it ended with."""
    fog = campaign.get("fog") or {}
    if not fog.get("enabled"):
        return []
    label = f"End of session {session['number'] - 1}"
    snapshot = next((row for row in reversed(campaign.get("snapshots") or [])
                     if str(row.get("label") or "") == label
                     or str(row.get("label") or "").startswith(label + ":")), None)
    if snapshot is None:
        return []
    before = (snapshot.get("state") or {}).get("fog") or {}
    if not before.get("enabled"):
        return []
    from .campaign import _radius_km
    radius = _radius_km(world_dir)
    towns = _towns(world_dir) if towns is None else towns
    return [row["name"] for row in towns
            if campaign_fog.visible(fog, row["lon"], row["lat"], radius)
            and not campaign_fog.visible(before, row["lon"], row["lat"], radius)]

"""The game master's session sheet: one printed page to run tonight's game from.

Everything on it is already in the campaign; this gathers it where the party
stands, for the table:

* **Today**: the date on the campaign clock (in the calendar the campaign
  keeps), its feasts, and the weather where the party token stands, with the
  next days' outlook (world/campaign_today.py).
* **Supplies**: each token's days of rations and of water, the ones running low first.
* **Open clocks**: every board card whose progress clock is not yet full.
* **The session**: the latest session's strong start and the secrets the
  party has not yet found, each with a box to tick.
* **The world**: what the party's town has heard, the rumours there, its
  market's prices on the move and what changed since the last session
  (world/living_world.py), each piece of news marked once the players were
  told it.
* **Rolled for tonight**: three rumours and three encounters drawn from the
  roll tables made for where the party stands (world/roll_tables.py
  table_at): a child map's region, its realm or its ground.
* **On the road**: the encounters the latest journey saved from Travel met
  on its rolled road (world/travel_reading.py roll_road), day by day.

The draws are fresh each time the sheet is made; nothing is written.
"""
from __future__ import annotations

import datetime
import secrets
from typing import Any, Callable, Dict, List, Mapping, Optional

#: Draws a kind of table makes for the sheet.
ROLLS = 3
ROLLED = (("rumours", "Rumours"), ("encounters", "Encounters"))
#: Days of supplies at or under which a token is "running low".
LOW_SUPPLIES = 3
def _days(value):
    return None if value is None else float(value)


#: How many of the living world's rows the page has room for.
HEARD_ROWS = 5
WORLD_RUMOURS = 4
MOVERS = 3


def _draws(table: Mapping[str, Any], count: int, randbelow: Callable[[int], int]) -> List[str]:
    """``count`` results of a table, different ones while the table has them."""
    from .roll_tables import draw
    distinct = len({row["text"] for row in table["entries"]})
    out: List[str] = []
    for _attempt in range(count * 8):
        text = draw(table, randbelow)["text"]
        if text not in out or len(set(out)) >= distinct:
            out.append(text)
        if len(out) >= count:
            break
    return out


def build(world_dir: str, campaign_id: Any = None, *, today: Optional[datetime.date] = None,
          randbelow: Callable[[int], int] = secrets.randbelow) -> Dict[str, Any]:
    """The sheet's contents for one campaign (the active one by default)."""
    from .campaign import _find, load_campaigns
    from .campaign_board import clock_text
    from .campaign_today import DEFAULT_OUTLOOK_DAYS, _party, today as campaign_day
    from .manifest import load_manifest
    from .roll_tables import table_at

    data = load_campaigns(world_dir)
    campaign = _find(data, str(campaign_id or data.get("active_id") or ""))
    day = campaign_day(world_dir, campaign["id"], DEFAULT_OUTLOOK_DAYS)
    sessions = sorted(campaign.get("sessions") or [], key=lambda row: row["number"])
    session = sessions[-1] if sessions else None
    # The recap the table opens with: the last session that ended, as its
    # End session wrote it (world/campaign.py end_session).
    ended = [row for row in sessions if row["end_day"] is not None]
    last = ended[-1] if ended else None
    supplies = sorted(({"name": token.get("name") or "Token", "kind": token.get("kind") or "",
                        "days": _days(token.get("supplies_days")), "water": _days(token.get("water_days"))}
                       for token in campaign.get("tokens") or []
                       if token.get("supplies_days") is not None or token.get("water_days") is not None),
                      key=lambda row: (min(value for value in (row["days"], row["water"]) if value is not None),
                                       row["name"]))
    # Each card's title, for the secrets that are about it.
    cards = {card["id"]: card["title"] for card in (campaign.get("board") or {}).get("cards") or []}
    clocks = [{"title": card["title"], "clock": clock_text(card["clock"]),
               "filled": card["clock"]["filled"], "segments": card["clock"]["segments"],
               "ticks_at_session_end": bool(card["clock"].get("session_end"))}
              for card in (campaign.get("board") or {}).get("cards") or []
              if card.get("clock") and card["clock"]["filled"] < card["clock"]["segments"]]
    party = _party(campaign)
    rolled: Dict[str, Any] = {}
    for kind, _title in ROLLED:
        table = table_at(world_dir, kind, party["lat"], party["lon"]) if party is not None else None
        rolled[kind] = ({"table": table["title"], "scope": table["scope"]["name"],
                         "results": _draws(table, ROLLS, randbelow)} if table else None)
    return {
        "world": str((load_manifest(world_dir) or {}).get("name") or ""),
        "campaign": campaign["id"], "campaign_name": campaign.get("name") or "",
        "printed_on": (today or datetime.date.today()).isoformat(),
        "date": (day.get("date") or {}).get("text") or day.get("clock_label") or "",
        "clock_label": day.get("clock_label") or "",
        "festivals": day.get("festivals") or [],
        "festivals_ahead": day.get("festivals_ahead") or [],
        "place": day.get("place"), "weather": day.get("weather"),
        "outlook": day.get("outlook") or [], "outlook_summary": day.get("outlook_summary"),
        "weather_note": day.get("note") or "",
        "supplies": supplies, "clocks": clocks,
        "session": ({"number": session["number"], "title": session.get("title") or "",
                     "strong_start": session.get("strong_start") or "",
                     "secrets": [{"text": row["text"], "found": row["found"],
                                  "card": cards.get(row.get("card_id") or "", "")}
                                 for row in session.get("secrets") or []]}
                    if session else None),
        "last_time": ({"number": last["number"], "title": last.get("title") or "",
                       "summary": last.get("summary") or "", "rewards": last.get("rewards") or "",
                       "hooks": last.get("hooks") or ""}
                      if last and (last.get("summary") or last.get("rewards") or last.get("hooks")) else None),
        "rolled": rolled,
        "road": _road(campaign),
        "living": _living(world_dir, campaign),
    }


def _road(campaign: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The latest saved journey whose rolled road met anything on the way."""
    tracks = [track for track in campaign.get("tracks") or []
              if ((track.get("road") or {}).get("encounters"))]
    if not tracks:
        return None
    track = max(tracks, key=lambda row: str(row.get("updated_at") or ""))
    return {"title": track.get("title") or "Journey", "seed": track["road"]["seed"],
            "encounters": track["road"]["encounters"]}


def _living(world_dir: str, campaign: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The living world's part of the page; None if the world cannot be read."""
    from .living_world import today as world_today
    try:
        world = world_today(world_dir, campaign)
    except (OSError, KeyError, LookupError, ValueError):
        return None
    since = world["digest"]
    market = world["market"] or {}
    return {"place": (world["place"] or {}).get("name") or "",
            "heard": [{"text": str(row["text"]), "date": row["date"], "revealed": row["revealed"]}
                      for row in world["heard"][:HEARD_ROWS]],
            "rumours": [str(row["text"]) for row in world["rumours"][:WORLD_RUMOURS]],
            "movers": [str(row["text"]) for row in (market.get("movers") or [])[:MOVERS]],
            "market": market.get("name") or "",
            "since": {"days": since["days"], "counts": since["counts"],
                      "festivals": [row["name"] for row in since["festivals"]],
                      "clocks": [row["title"] for row in since["clocks"]]}}


def _living_lines(living: Optional[Mapping[str, Any]]) -> List[str]:
    if not living:
        return []
    at = f" in {living['place']}" if living["place"] else ""
    lines = [f"## Word{at}", ""]
    if living["heard"]:
        lines += [f"- {row['text']} *({row['date']})*" + (" · told to the players" if row["revealed"] else "")
                  for row in living["heard"]]
    else:
        lines.append("- No news has reached the party yet.")
    lines.append("")
    if living["rumours"]:
        lines += ["## Rumours from the world", ""] + [f"- {text}" for text in living["rumours"]] + [""]
    if living["movers"]:
        lines += [f"## Prices at {living['market']}", ""] + [f"- {text}" for text in living["movers"]] + [""]
    since = living["since"]
    if since["days"]:
        said = ", ".join(f"{count} {kind.replace('_', ' ')}" for kind, count in sorted(since["counts"].items()))
        lines += ["## Since the last session", "", f"- {since['days']} days passed" + (f": {said}" if said else "")]
        if since["festivals"]:
            lines.append(f"- Feasts kept: {', '.join(since['festivals'][:6])}")
        if since["clocks"]:
            lines.append(f"- Clocks the world moved: {', '.join(since['clocks'])}")
        lines.append("")
    return lines


def markdown(sheet: Mapping[str, Any]) -> str:
    """The sheet as the short Markdown world/print_text.py prints."""
    title = sheet["campaign_name"] or "Campaign"
    session = sheet.get("session")
    heading = f"# {title}" + (f" · Session {session['number']}" if session else "")
    if session and session["title"]:
        heading += f": {session['title']}"
    lines = [heading, "",
             "*" + " · ".join(part for part in (sheet["world"], f"Printed {sheet['printed_on']}") if part) + "*", ""]

    lines += ["## Today", ""]
    when = sheet["date"] or sheet["clock_label"]
    if when:
        lines.append(f"- {when}" + (f" (feast: {', '.join(sheet['festivals'])})" if sheet["festivals"] else ""))
    weather = sheet.get("weather")
    place = sheet.get("place") or {}
    if weather:
        at = f" at {place['name']}" if place.get("name") else ""
        lines.append(f"- Weather{at}: {weather['sky']}, {weather['water']}, {weather['temperature_c']:g} °C, "
                     f"{weather['wind']} from the {weather['wind_from']}")
        for storm in weather.get("storms") or []:
            lines.append(f"- {(storm.get('name') or storm['kind']).capitalize()} within {storm['distance_km']} km, "
                         f"winds of {storm['wind']} m/s")
        outlook = sheet.get("outlook_summary")
        if outlook:
            lines.append(f"- Next days: {outlook['low_c']:g} to {outlook['high_c']:g} °C, "
                         f"{outlook['wet_days']} wet, {outlook['storm_days']} stormy")
    elif sheet.get("weather_note"):
        lines.append(f"- {sheet['weather_note']}")
    if sheet["festivals_ahead"]:
        ahead = ", ".join(f"{row['name']} in {row['in_days']} days" for row in sheet["festivals_ahead"][:3])
        lines.append(f"- Feasts ahead: {ahead}")
    lines.append("")

    lines += ["## Supplies", ""]
    if sheet["supplies"]:
        for row in sheet["supplies"]:
            counted = [value for value in (row["days"], row.get("water")) if value is not None]
            low = " (running low)" if min(counted) <= LOW_SUPPLIES else ""
            said = [f"{value:g} days of {what}" for value, what in ((row["days"], "rations"), (row.get("water"), "water"))
                    if value is not None]
            lines.append(f"- {row['name']}: {', '.join(said)}{low}")
    else:
        lines.append("- No token counts its supplies.")
    lines.append("")

    lines += ["## Open clocks", ""]
    if sheet["clocks"]:
        for row in sheet["clocks"]:
            mark = "●" * row["filled"] + "○" * (row["segments"] - row["filled"])
            moves = " · moves at the session's end" if row["ticks_at_session_end"] else ""
            lines.append(f"- {row['title']}: {mark} {row['clock']}{moves}")
    else:
        lines.append("- No clock is running.")
    lines.append("")

    last = sheet.get("last_time")
    if last:
        lines += [f"## Last time: session {last['number']}" + (f", {last['title']}" if last["title"] else ""), ""]
        if last["summary"]:
            lines += [last["summary"], ""]
        if last["rewards"]:
            lines += [f"- Rewards: {last['rewards']}"]
        if last["hooks"]:
            lines += [f"- Threads to pick up: {last['hooks']}"]
        lines.append("")

    lines += ["## Strong start", ""]
    lines.append((session or {}).get("strong_start") or "No strong start written for this session yet.")
    lines += ["", "## Secrets and clues", ""]
    hidden = [row for row in (session or {}).get("secrets") or [] if not row["found"]]
    if hidden:
        lines += [f"- ☐ {row['text']}" + (f" *(about {row['card']})*" if row.get("card") else "") for row in hidden]
    else:
        lines.append("- None waiting to be found.")
    lines.append("")

    lines += _living_lines(sheet.get("living"))

    for kind, label in ROLLED:
        lines += [f"## {label}", ""]
        rolled = sheet["rolled"].get(kind)
        if rolled:
            lines.append(f"*Rolled on {rolled['table']} ({rolled['scope']})*")
            lines.append("")
            lines += [f"- {text}" for text in rolled["results"]]
        elif not sheet.get("place"):
            lines.append("- Place a party token on the map to roll for where it stands.")
        else:
            lines.append(f"- Make a roll table of {label.lower()} to roll for where the party stands.")
        lines.append("")
    road = sheet.get("road")
    if road:
        lines += [f"## On the road: {road['title']}", "", f"*Rolled with road seed {road['seed']}*", ""]
        for row in road["encounters"]:
            source = f" *(from {row['table']})*" if row["table"] else ""
            lines.append(f"- ☐ Day {row['day']} (rolled {row['roll']} against {row['chance']}): {row['text']}{source}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def pdf(sheet: Mapping[str, Any], paper: str = "a4") -> bytes:
    from .print_text import markdown_pdf
    title = f"Session sheet: {sheet['campaign_name'] or 'Campaign'}"
    # One page for tonight's game: a busy session sets its type smaller to
    # stay on it, and only past what stays readable runs on to a second.
    return markdown_pdf(markdown(sheet), title=title, paper=paper, fit_pages=1)

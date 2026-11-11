"""The game master's session sheet: one printed page to run tonight's game from.

Everything on it is already in the campaign; this gathers it where the party
stands, for the table:

* **Today**: the date on the campaign clock (in the calendar the campaign
  keeps), its feasts, and the weather where the party token stands, with the
  next days' outlook (world/campaign_today.py).
* **Supplies**: each token's days of supplies, the ones running low first.
* **Open clocks**: every board card whose progress clock is not yet full.
* **The session**: the latest session's strong start and the secrets the
  party has not yet found, each with a box to tick.
* **Rolled for tonight**: three rumours and three encounters drawn from the
  roll tables made for where the party stands (world/roll_tables.py
  table_at): a child map's region, its realm or its ground.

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
    from .campaign_today import _party, today as campaign_day
    from .manifest import load_manifest
    from .roll_tables import table_at

    data = load_campaigns(world_dir)
    campaign = _find(data, str(campaign_id or data.get("active_id") or ""))
    day = campaign_day(world_dir, campaign["id"], 3)
    sessions = sorted(campaign.get("sessions") or [], key=lambda row: row["number"])
    session = sessions[-1] if sessions else None
    supplies = sorted(({"name": token.get("name") or "Token", "kind": token.get("kind") or "",
                        "days": float(token["supplies_days"])}
                       for token in campaign.get("tokens") or [] if token.get("supplies_days") is not None),
                      key=lambda row: (row["days"], row["name"]))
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
        "outlook_summary": day.get("outlook_summary"), "weather_note": day.get("note") or "",
        "supplies": supplies, "clocks": clocks,
        "session": ({"number": session["number"], "title": session.get("title") or "",
                     "strong_start": session.get("strong_start") or "",
                     "secrets": [{"text": row["text"], "found": row["found"]} for row in session.get("secrets") or []]}
                    if session else None),
        "rolled": rolled,
    }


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
            low = " (running low)" if row["days"] <= LOW_SUPPLIES else ""
            lines.append(f"- {row['name']}: {row['days']:g} days{low}")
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

    lines += ["## Strong start", ""]
    lines.append((session or {}).get("strong_start") or "No strong start written for this session yet.")
    lines += ["", "## Secrets and clues", ""]
    hidden = [row for row in (session or {}).get("secrets") or [] if not row["found"]]
    if hidden:
        lines += [f"- ☐ {row['text']}" for row in hidden]
    else:
        lines.append("- None waiting to be found.")
    lines.append("")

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
    return "\n".join(lines).rstrip() + "\n"


def pdf(sheet: Mapping[str, Any], paper: str = "a4") -> bytes:
    from .print_text import markdown_pdf
    title = f"Session sheet: {sheet['campaign_name'] or 'Campaign'}"
    return markdown_pdf(markdown(sheet), title=title, paper=paper)

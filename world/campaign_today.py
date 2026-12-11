"""The campaign's day where the party stands: its date, its feasts, its weather.

The campaign clock (world/campaign.py) says which day it is; this reads that
day for the game master's Today card:

* **The date**, in the culture's calendar the campaign keeps (or the world's
  own count of days), and the festivals that fall today and in the week ahead.
* **The weather where the party stands**: the sky, temperature, wind and any
  storm of the seeded year near the party token, read from the weather year
  exactly as a manuscript scene reads a place's day
  (world/manuscript/scene_context.py), and an outlook of the next days. Each
  campaign year draws its own storms, the first being the Weather Year
  panel's (world/living_world.py ``storm_field``).
* **The players' line**: one sentence the players may be shown, when the game
  master has said they are.

It is never a forecast of anything the simulation decided: the weather is the
saved year's seasonal blend at that day, and the storms are the seeded year's.
Nothing is written.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

MAX_OUTLOOK_DAYS = 14
#: The week the Today card and the printable session sheet both read.
DEFAULT_OUTLOOK_DAYS = 7


def _party(campaign: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
    tokens = [row for row in campaign.get("tokens") or [] if row.get("lat") is not None]
    return next((row for row in tokens if row.get("kind") == "party"), tokens[0] if tokens else None)


def _festivals_ahead(design, calendar, absolute: float, days: int) -> List[Dict[str, Any]]:
    from .calendar_designer import civil_date
    out = []
    for offset in range(1, days + 1):
        date = civil_date(design, calendar, absolute + offset)
        for name in date.get("festivals") or []:
            out.append({"in_days": offset, "name": name, "date": date["text"]})
    return out


def player_line(weather: Optional[Mapping[str, Any]], date_text: str) -> str:
    """The sentence the players may be shown about the day."""
    if not weather:
        return date_text
    line = (f"{weather['sky'].capitalize()}, {weather['water']}, {weather['temperature_c']:g} °C, "
            f"{weather['wind']} from the {weather['wind_from']}")
    return f"{date_text}: {line}." if date_text else f"{line}."


def today(world_dir: str, campaign_id: Any = None, days: Any = DEFAULT_OUTLOOK_DAYS) -> Dict[str, Any]:
    """Today on the campaign clock, where the party token stands."""
    from .campaign import _find, campaign_calendar, clock_label, load_campaigns, world_calendar
    from .gazetteer import _World
    from .manuscript.scene_context import _weather

    try:
        days = max(0, min(MAX_OUTLOOK_DAYS, int(days)))
    except (TypeError, ValueError):
        raise ValueError("The outlook is a whole number of days") from None
    data = load_campaigns(world_dir)
    campaign = _find(data, str(campaign_id or data.get("active_id") or ""))
    calendar = world_calendar(world_dir)
    clock = campaign.get("clock") or {}
    absolute = float(clock.get("start_day_of_year") or 0.0) + int(clock.get("day") or 0)
    design = campaign_calendar(world_dir, campaign, calendar)
    out: Dict[str, Any] = {
        "campaign": campaign["id"], "day": int(clock.get("day") or 0),
        "clock_label": clock_label(calendar, clock, design),
        "calendar": design["id"] if design else "",
        "calendar_name": str(design.get("name") or "") if design else "",
        "date": None, "festivals": [], "festivals_ahead": [],
        "place": None, "weather": None, "outlook": [],
        "weather_shown": bool(clock.get("weather_shown")),
    }
    if design is not None:
        from .calendar_designer import civil_date
        date = civil_date(design, calendar, absolute)
        out["date"] = date
        out["festivals"] = list(date.get("festivals") or [])
        out["festivals_ahead"] = _festivals_ahead(design, calendar, absolute, days)
    party = _party(campaign)
    if party is None or not calendar:
        out["note"] = ("Place a party token on the map to read the weather where it stands."
                       if calendar else "This world has no saved orbit to keep days by.")
        out["player_line"] = player_line(None, (out["date"] or {}).get("text") or "")
        return out
    world = _World(world_dir)
    year_days = float(calendar["year"]["days"])
    lat, lon = float(party["lat"]), float(party["lon"])
    out["place"] = {"token": party.get("id"), "name": party.get("name") or "", "lat": lat, "lon": lon}
    from .living_world import storm_field
    storms = storm_field(world_dir, int(absolute // year_days))
    weather = _weather(world_dir, lat, lon, absolute % year_days, world.radius_km, world, year_days,
                       ahead=max(days, 1), storms=storms)
    if weather:
        outlook = weather.pop("next", [])[:days]
        for offset, row in enumerate(outlook, start=1):
            row["in_days"] = offset
            if design is not None:
                from .calendar_designer import civil_date
                row["date"] = civil_date(design, calendar, absolute + offset)["text"]
        out["weather"] = weather
        out["outlook"] = outlook
        # The summary of the days it is said for ("The next 7 days"), not of
        # today as well: counted with today, seven days could hold 8 wet ones.
        ahead = outlook or [weather]
        warm = [row["temperature_c"] for row in ahead]
        out["outlook_summary"] = {"low_c": min(warm), "high_c": max(warm),
                                  "storm_days": sum(1 for row in ahead if row.get("storms")),
                                  "wet_days": sum(1 for row in ahead if row["water"] != "dry")}
    out["player_line"] = player_line(weather, (out["date"] or {}).get("text") or "")
    return out


def player_today(world_dir: str, campaign: Mapping[str, Any]) -> Optional[str]:
    """The players' line for a campaign, when they are shown the weather; else None."""
    if not (campaign.get("clock") or {}).get("weather_shown"):
        return None
    try:
        return today(world_dir, campaign.get("id"), 0).get("player_line") or None
    except (OSError, KeyError, ValueError, LookupError):
        return None

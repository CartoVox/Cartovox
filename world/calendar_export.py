"""A culture's calendar on paper, and in Foundry.

* **The year sheet** (SVG or PDF): every month as a grid of weeks, its days
  under the culture's weekdays, with the moon's quarters, the solstices and
  equinoxes, the festivals and, from the hearth, the eclipses of that year
  (world/place_almanac.py, the same sky the almanac reads).
* **Simple Calendar** (Foundry VTT): the calendar as the Simple Calendar
  Reborn module imports it, with its months (the days outside the months as
  an intercalary month), weekdays, the moon and its phases, the seasons, the
  leap rule and a note for every festival.

Nothing here writes the world.
"""
from __future__ import annotations

import hashlib
import math
from typing import Any, Dict, List, Mapping, Optional

from .calendar_designer import civil_date, civil_year_start, layout, leap_month, year_days
from .ui_text import Text, say

FORMATS = ("svg", "pdf", "png")
PHASE_GLYPHS = ((0.0, "new"), (0.25, "first_quarter"), (0.5, "full"), (0.75, "last_quarter"))
MOON_GLYPHS = {"new": "●", "full": "○", "first_quarter": "◐", "last_quarter": "◑"}
MARK_SYMBOLS = {"spring_equinox": "equinox", "autumn_equinox": "equinox",
                "summer_solstice": "solstice", "winter_solstice": "solstice"}


def _quarters(world_cal: Mapping[str, Any], day: float) -> Optional[str]:
    """The moon's quarter reached during the whole day starting at ``day``."""
    month = world_cal.get("month")
    if not month:
        return None
    synodic = float(month["synodic_days"])
    year = float(world_cal["year"]["days"])
    start = day % year
    a, b = (start % synodic) / synodic, ((start + 1.0) % synodic) / synodic
    for share, key in PHASE_GLYPHS:
        if b < a:  # the day runs over a new moon
            if share == 0.0 or a <= share:
                return key
        elif a <= share < b:
            return key
    return None


def sheet_days(design: Mapping[str, Any], world_cal: Mapping[str, Any], year_index: int = 0,
               eclipses: Optional[List[Mapping[str, Any]]] = None,
               sky: Optional[List[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """One year of a calendar laid out for printing: months of marked days.

    ``sky`` is the year's planetary events (world/planetary_system.py
    orrery): a day with a conjunction or opposition carries its kind.
    """
    shape = layout(world_cal, (design.get("intercalation") or {}).get("rule", "outside_days"))
    marks = {math.floor(float(row["day_of_year"])): row["id"] for row in world_cal.get("marks") or []}
    eclipse_days = {math.floor(float(row["day"]) - 1): row for row in eclipses or []}
    sky_days = {math.floor(float(row["day"]) - 1): row for row in sky or []
                if row.get("kind") in SKY_GLYPHS}
    months: Dict[Any, Dict[str, Any]] = {}
    year = float(world_cal["year"]["days"])
    leap = leap_month(design, shape)
    begins = civil_year_start(design, world_cal, year_index)
    for date in year_days(design, world_cal, year_index):
        key = (date["month_index"] if date["month_index"] is not None
               else "leap" if date.get("leap_month") else "outside")
        block = months.setdefault(key, {"name": date["month_name"], "index": date["month_index"], "days": []})
        if key == "leap":
            block["leap"] = True
        absolute = begins + date["day_of_year"]
        # The sky's marks fall on the sun's day of the year.
        whole = math.floor(absolute - year_index * year)
        block["days"].append({
            "day": date["day_of_month"], "weekday": date.get("weekday_index"),
            "moon": _quarters(world_cal, absolute),
            "mark": marks.get(whole), "eclipse": (eclipse_days.get(whole) or {}).get("kind"),
            "sky": (sky_days.get(whole) or {}).get("kind"),
            "festivals": date.get("festivals") or [],
        })
    order = sorted((key for key in months if key not in ("outside", "leap")))
    rows = [months[key] for key in order]
    if "leap" in months:
        # The leap month stands after the month its rule names.
        rows.insert(min(len(rows), leap["after"] + 1) if leap else len(rows), months["leap"])
    if "outside" in months:
        rows.append(months["outside"])
    for index, row in enumerate(rows):
        source = (design.get("months") or [])
        if row["index"] is not None and row["index"] < len(source):
            row["meaning"] = source[row["index"]].get("meaning") or ""
    era = design.get("era") or {}
    return {"months": rows, "lunar": shape["lunar"],
            "year": int(era.get("start_year", 1)) + year_index,
            "weekdays": [str(row.get("name") or "") for row in design.get("weekdays") or []]}


#: A planetary event's mark on the year sheet: conjunction and opposition.
SKY_GLYPHS = {"conjunction": "☌", "planet_conjunction": "☌", "companion_conjunction": "☌",
              "opposition": "☍", "companion_opposition": "☍"}


def _year_sky(world_dir: str) -> List[Dict[str, Any]]:
    from .place_almanac import _sky_events
    return _sky_events(world_dir)


def _hearth_eclipses(world_dir: str, design: Mapping[str, Any]) -> List[Dict[str, Any]]:
    from .calendar_designer import cultures
    from .place_almanac import _eclipses
    culture = next((row for row in cultures(world_dir) if row["id"] == design.get("culture")), None)
    if not culture or culture.get("lat") is None:
        return []
    try:
        return list(_eclipses(world_dir, float(culture["lat"]), float(culture["lon"])).get("events") or [])
    except Exception:  # noqa: BLE001 - the sheet prints without eclipses
        return []


def year_sheet(world_dir: str, design: Mapping[str, Any], world_cal: Mapping[str, Any], *,
               year_index: int = 0, fmt: str = "svg", language: str = "en",
               eclipses: bool = True) -> bytes:
    """A printable year of one culture's calendar, A3 landscape."""
    from matplotlib.patches import Rectangle

    from .climograph import INK, figure_bytes, new_figure, plain

    if fmt not in FORMATS:
        raise ValueError("A year sheet is SVG, PDF or PNG")
    found = _hearth_eclipses(world_dir, design) if eclipses and year_index == 0 and not world_cal.get("flat_world") else []
    sky = _year_sky(world_dir) if year_index == 0 and not world_cal.get("flat_world") else []
    # Both are reckoned in turns of the planet (world/calendar.py turns_of).
    turn = float(world_cal["day"].get("per_turn") or 1.0)
    if turn != 1.0:
        found, sky = ([{**row, "day": (float(row["day"]) - 1.0) * turn + 1.0} for row in rows] for rows in (found, sky))
    sheet = sheet_days(design, world_cal, year_index, found, sky)
    months = sheet["months"]
    week = max(1, len(sheet["weekdays"]) or 7)
    columns = 4 if len(months) <= 16 else 5
    rows = math.ceil(len(months) / columns)
    width_in, height_in = 16.54, 11.69
    figure = new_figure(width_in, height_in)
    era = design.get("era") or {}
    title = f"{design.get('name') or ''} · {sheet['year']}" + (f" {era['short']}" if era.get("short") else "")
    figure.text(0.03, 0.955, plain(title), fontsize=18, color=INK, weight="bold")
    subtitle = say(Text("{months} months, {weekdays}-day weeks · {days} days in the year",
                        months=sum(1 for row in months if row["index"] is not None), weekdays=week,
                        days=sum(len(row["days"]) for row in months)), language)
    figure.text(0.03, 0.93, plain(subtitle), fontsize=9, color="#555555")

    top, bottom, left, right = 0.9, 0.2, 0.03, 0.97
    cell_w = (right - left) / columns
    cell_h = (top - bottom) / max(rows, 1)
    ink_soft = "#8a8a8a"
    for number, month in enumerate(months):
        col, row = number % columns, number // columns
        x0 = left + col * cell_w + 0.006
        y0 = top - row * cell_h
        figure.text(x0, y0 - 0.012, plain(month["name"]), fontsize=10.5, color=INK, weight="bold")
        if month.get("meaning"):
            figure.text(x0, y0 - 0.026, plain(month["meaning"]), fontsize=6.5, color=ink_soft, style="italic")
        grid_w = cell_w - 0.014
        day_w = grid_w / week
        lines = math.ceil((len(month["days"]) + (month["days"][0]["weekday"] or 0)) / week) if month["days"] else 1
        day_h = min(0.024, (cell_h - 0.06) / max(lines + 1, 1))
        header_y = y0 - 0.042
        for index, name in enumerate(sheet["weekdays"][:week]):
            figure.text(x0 + (index + 0.5) * day_w, header_y, plain(name[:2]), fontsize=6, color=ink_soft,
                        ha="center")
        slot = month["days"][0]["weekday"] or 0 if month["days"] else 0
        line = 0
        for day in month["days"]:
            cx = x0 + (slot + 0.5) * day_w
            cy = header_y - (line + 0.75) * day_h
            if day["festivals"]:
                figure.add_artist(Rectangle((x0 + slot * day_w + 0.001, cy - day_h * 0.42), day_w - 0.002,
                                            day_h * 0.84, transform=figure.transFigure,
                                            facecolor="#f3e2b8", edgecolor="none"))
            figure.text(cx, cy, str(day["day"]), fontsize=7, color=INK, ha="center", va="center")
            glyph = MOON_GLYPHS.get(day["moon"])
            if glyph:
                figure.text(cx + day_w * 0.32, cy + day_h * 0.2, glyph, fontsize=5.5, color=INK,
                            ha="center", va="center")
            if day["mark"]:
                figure.text(cx - day_w * 0.34, cy + day_h * 0.18,
                            "◆" if day["mark"] == "widest_path" or MARK_SYMBOLS.get(day["mark"]) == "solstice" else "◇",
                            fontsize=5, color="#b06a12", ha="center", va="center")
            if day["eclipse"]:
                figure.text(cx - day_w * 0.34, cy - day_h * 0.22, "★", fontsize=5.5, color="#c0392b",
                            ha="center", va="center")
            if day.get("sky"):
                figure.text(cx + day_w * 0.32, cy - day_h * 0.22, SKY_GLYPHS[day["sky"]], fontsize=5.5,
                            color="#3a5f9a", ha="center", va="center")
            slot += 1
            if slot >= week:
                slot, line = 0, line + 1

    # The festivals, in the order they fall, under the months.
    monthly = {row["name"] for row in design.get("festivals") or [] if row.get("recurrence") == "monthly"}
    feasts = [say(Text("Every full moon: {name}", name=name), language) for name in sorted(monthly)]
    for month in months:
        for day in month["days"]:
            for name in day["festivals"]:
                if name not in monthly:
                    feasts.append(f"{day['day']} {month['name']}: {name}")
    figure.text(0.03, 0.175, plain(say(Text("Festivals"), language)), fontsize=10, color=INK, weight="bold")
    per_column = 7
    for index, text in enumerate(feasts[:per_column * 5]):
        figure.text(0.03 + (index // per_column) * 0.19, 0.155 - (index % per_column) * 0.018,
                    plain(text), fontsize=7, color=INK)
    if world_cal.get("flat_world"):
        legend = "   ".join(f"{glyph} {say(mark['label'], language)}"
                            for mark, glyph in zip(world_cal["marks"], ("◆", "◇")))
    else:
        legend = say(Text("● new moon  ○ full moon  ◐ quarters  ◆ solstice  ◇ equinox  ★ eclipse seen at the "
                          "hearth  shaded: a festival"), language)
        if sky:
            legend += "  " + say(Text("☌ conjunction  ☍ opposition"), language)
    figure.text(0.03, 0.02, plain(legend), fontsize=7, color="#555555")
    return figure_bytes(figure, fmt)


# ---------------------------------------------------------------------------
# Simple Calendar (Foundry VTT)
# ---------------------------------------------------------------------------

def _sc_id(*parts: Any) -> str:
    return hashlib.sha256(":".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:16]


def simple_calendar(design: Mapping[str, Any], world_cal: Mapping[str, Any],
                    world_name: str = "") -> Dict[str, Any]:
    """The calendar as a Simple Calendar Reborn import file.

    Simple Calendar counts whole days in its months, so the moon's months are
    the whole days the culture's calendar gives each in the first year; the
    leap day, when the year has a fraction of one, comes every so many years
    in the days outside the months (or the last month).
    """
    shape = layout(world_cal, (design.get("intercalation") or {}).get("rule", "outside_days"))
    leap = leap_month(design, shape)
    sheet = sheet_days(design, world_cal, _ordinary_year(design, world_cal, shape, leap))
    era = design.get("era") or {}
    sheet["year"] = int(era.get("start_year", 1))
    calendar_id = _sc_id("cartovox", world_name, design.get("id"))
    fraction = shape["leap_fraction"]
    # A leap month is the calendar's leap rule, in place of the leap day.
    every = leap["every"] if leap else int(round(1.0 / fraction)) if fraction >= 0.01 else 0
    rows = [(month["name"], len(month["days"]), month["index"] is None, month.get("meaning") or "")
            for month in sheet["months"]]
    if leap:
        rows.insert(leap["after"] + 1, (leap["name"], 0, False, leap.get("meaning") or ""))
    months = []
    for number, (name, days, intercalary, meaning) in enumerate(rows):
        last = number == len(rows) - 1
        is_leap = bool(leap) and number == leap["after"] + 1
        months.append({
            "id": _sc_id(calendar_id, "month", number), "name": name,
            "abbreviation": name[:3], "numericRepresentation": number + 1,
            "numericRepresentationOffset": 0, "numberOfDays": days,
            "numberOfLeapYearDays": leap["days"] if is_leap else days + (1 if last and every and not leap else 0),
            "intercalary": intercalary, "intercalaryInclude": False,
            "startingWeekday": None, "description": meaning,
        })
    shift = (lambda index: index + 1 if leap and index > leap["after"] else index)
    weekdays = [{"id": _sc_id(calendar_id, "weekday", index), "name": name,
                 "abbreviation": name[:2], "numericRepresentation": index + 1, "restday": False}
                for index, name in enumerate(sheet["weekdays"])]
    moons = []
    month = world_cal.get("month")
    if month:
        cycle = float(month["synodic_days"])
        quarter = max(cycle / 4.0 - 1.0, 0.0)
        moons.append({
            "id": _sc_id(calendar_id, "moon"), "name": "Moon", "cycleLength": round(cycle, 4),
            "cycleDayAdjust": 0.5, "color": "#ffffff",
            # This world's months begin with a new moon each year.
            "firstNewMoon": {"yearReset": "x-years", "yearX": 1, "year": sheet["year"], "month": 0, "day": 0},
            "phases": [
                {"name": "New Moon", "length": 1, "icon": "new", "singleDay": True},
                {"name": "Waxing Crescent", "length": quarter, "icon": "waxing-crescent", "singleDay": False},
                {"name": "First Quarter", "length": 1, "icon": "first-quarter", "singleDay": True},
                {"name": "Waxing Gibbous", "length": quarter, "icon": "waxing-gibbous", "singleDay": False},
                {"name": "Full Moon", "length": 1, "icon": "full", "singleDay": True},
                {"name": "Waning Gibbous", "length": quarter, "icon": "waning-gibbous", "singleDay": False},
                {"name": "Last Quarter", "length": 1, "icon": "last-quarter", "singleDay": True},
                {"name": "Waning Crescent", "length": quarter, "icon": "waning-crescent", "singleDay": False},
            ],
        })
    seasons = []
    for row, icon, colour in (("spring_equinox", "spring", "#dffbe0"), ("summer_solstice", "summer", "#fffce8"),
                              ("autumn_equinox", "fall", "#ffe5cc"), ("winter_solstice", "winter", "#e5f6ff")):
        mark = next((item for item in world_cal.get("marks") or [] if item["id"] == row), None)
        if mark is None:
            continue
        date = civil_date({**design, "festivals": []}, world_cal, float(mark["day_of_year"]))
        index = shift(date["month_index"]) if date["month_index"] is not None else len(months) - 1
        seasons.append({"id": _sc_id(calendar_id, "season", row), "name": icon.title() if icon != "fall" else "Autumn",
                        "startingMonth": index, "startingDay": date["day_of_month"] - 1,
                        "color": colour, "icon": icon, "sunriseTime": 0, "sunsetTime": 0})
    hours = float(world_cal["day"]["hours"])
    notes = []
    for row in design.get("festivals") or []:
        date = civil_date({**design, "festivals": []}, world_cal, math.floor(float(row["day_of_year"])))
        index = shift(date["month_index"]) if date["month_index"] is not None else len(months) - 1
        start = {"year": sheet["year"], "month": index, "day": date["day_of_month"] - 1,
                 "hour": 0, "minute": 0, "seconds": 0}
        notes.append({
            "name": row["name"],
            "pages": [{"name": row["name"], "type": "text",
                       "text": {"content": "<p>" + _escape(row.get("notes") or row.get("meaning") or "") + "</p>"}}],
            "flags": {"foundryvtt-simple-calendar": {"noteData": {
                "calendarId": calendar_id, "startDate": start, "endDate": dict(start),
                "allDay": True, "repeats": 2 if row.get("recurrence") == "monthly" else 3,
                "order": 0, "categories": ["Festival"], "remoteUrl": ""}}},
        })
    return {
        "exportVersion": 2,
        "calendars": [{
            "id": calendar_id, "name": design.get("name") or "Calendar",
            "currentDate": {"year": sheet["year"], "month": 0, "day": 0, "seconds": 0},
            "general": {"gameWorldTimeIntegration": "mixed", "showLeapYearIntercalaryDays": False},
            "leapYear": ({"rule": "custom", "customMod": every} if every else {"rule": "none", "customMod": 0}),
            "months": months, "weekdays": weekdays, "moons": moons, "seasons": seasons,
            "noteCategories": [{"id": _sc_id(calendar_id, "festival"), "name": "Festival",
                                "color": "#c9a24a", "textColor": "#000000"}],
            "time": {"hoursInDay": max(1, int(round(hours))), "minutesInHour": 60, "secondsInMinute": 60,
                     "gameTimeRatio": 1, "unifyGameAndClockPause": False, "updateFrequency": 1},
            "year": {"numericRepresentation": sheet["year"], "prefix": "",
                     "postfix": f" {era['short']}" if era.get("short") else "",
                     "showWeekdayHeadings": True, "firstWeekday": 0, "yearZero": 0,
                     "yearNames": [], "yearNamingRule": "default", "yearNamesStart": 0},
        }],
        "notes": {calendar_id: notes},
        "cartovox": {"world": world_name, "calendar": design.get("id"),
                     "day_hours": hours, "year_days": world_cal["year"]["days"],
                     "note": "Simple Calendar counts whole hours and whole days; the world's "
                             "day and year are given here as they are."},
    }


def _ordinary_year(design: Mapping[str, Any], world_cal: Mapping[str, Any],
                   shape: Mapping[str, Any], leap: Optional[Mapping[str, Any]]) -> int:
    """The first year of the calendar that is not a leap year."""
    if leap:
        start = int((design.get("era") or {}).get("start_year", 1))
        return next(index for index in range(leap["every"]) if (start + index) % leap["every"])
    return next((index for index in range(12)
                 if len(year_days(design, world_cal, index)) == shape["whole_days"]), 0)


def _escape(text: Any) -> str:
    import html
    return html.escape(str(text or ""))


# ---------------------------------------------------------------------------
# Fantasy Calendar (fantasy-calendar.com), which Calendarium imports
# ---------------------------------------------------------------------------

def fantasy_calendar(design: Mapping[str, Any], world_cal: Mapping[str, Any],
                     world_name: str = "") -> Dict[str, Any]:
    """The calendar as a fantasy-calendar.com export, the file Obsidian's
    Calendarium plugin imports: its months (the days outside the months as
    an intercalary month), weekdays, the leap day every so many years, the
    moon, the era and a yearly event for every festival (a monthly one says
    when it falls in its description, as Calendarium keeps no moon rule).

    Whole days only, as Simple Calendar's (:func:`simple_calendar`): the
    world's own day and year lengths ride along under ``cartovox``.
    """
    shape = layout(world_cal, (design.get("intercalation") or {}).get("rule", "outside_days"))
    leap = leap_month(design, shape)
    sheet = sheet_days(design, world_cal, _ordinary_year(design, world_cal, shape, leap))
    era = design.get("era") or {}
    first_year = int(era.get("start_year", 1))
    fraction = shape["leap_fraction"]
    every = 0 if leap else int(round(1.0 / fraction)) if fraction >= 0.01 else 0
    timespans = [{"name": month["name"],
                  "type": "month" if month["index"] is not None else "intercalary",
                  "interval": 1, "offset": 0, "length": len(month["days"])}
                 for month in sheet["months"]]
    if leap:
        # A month of its own in the years whose number its interval divides.
        timespans.insert(leap["after"] + 1, {"name": leap["name"], "type": "month",
                                             "interval": leap["every"], "offset": 0, "length": leap["days"]})
    leap_days = ([{"name": "Leap day", "intercalary": False, "timespan": len(timespans) - 1,
                   "adds_week_day": False, "day": 0, "week_day": "", "interval": str(every),
                   "offset": 0}] if every else [])
    moons = []
    month = world_cal.get("month")
    if month:
        moons.append({"name": "Moon", "cycle": round(float(month["synodic_days"]), 4), "shift": 0,
                      "granularity": 24, "color": "#ffffff", "shadow_color": "#292b4a",
                      "hidden": False, "custom_phase": False})
    events = []
    for number, row in enumerate(design.get("festivals") or []):
        date = civil_date({**design, "festivals": []}, world_cal, math.floor(float(row["day_of_year"])))
        index = date["month_index"] if date["month_index"] is not None else len(timespans) - 1
        if leap and date["month_index"] is not None and index > leap["after"]:
            index += 1
        monthly = row.get("recurrence") == "monthly"
        notes = str(row.get("notes") or row.get("meaning") or "")
        # A yearly festival repeats on its month and day; Fantasy Calendar
        # counts months from 0 and days from 1.
        conditions = ([] if monthly else
                      [["Month", "0", [str(index)]], ["&&"], ["Day", "0", [str(date["day_of_month"])]]])
        events.append({
            "id": number, "name": row["name"],
            "description": ("Every full moon. " if monthly else "") + notes,
            "event_category_id": 0,
            "data": {"has_duration": False, "duration": 0, "show_first_last": False,
                     "limited_repeat": False, "limited_repeat_num": 0, "conditions": conditions,
                     "connected_events": [], "date": [], "search_distance": 0},
            "settings": {"color": "Dark-Solid", "text": "text", "hide": False, "hide_full": False,
                         "print": False},
        })
    hours = float(world_cal["day"]["hours"])
    return {
        "name": design.get("name") or "Calendar",
        "static_data": {
            "year_data": {"first_day": 1, "overflow": True,
                          "global_week": sheet["weekdays"] or ["Day"],
                          "timespans": timespans, "leap_days": leap_days},
            "moons": moons,
            "clock": {"enabled": False, "hours": max(1, int(round(hours))), "minutes": 60,
                      "offset": 0, "render": False},
            "seasons": {"data": [], "locations": [], "global_settings": {}},
            "eras": ([{"name": era.get("name") or "", "abbreviation": era.get("short") or "",
                       "description": era.get("meaning") or "",
                       "settings": {"use_custom_format": False, "show_as_event": False,
                                    "starting_era": True, "event_category_id": -1,
                                    "ends_year": False, "restart": False},
                       "date": {"year": first_year, "timespan": 0, "day": 1, "epoch": 0}}]
                     if era.get("name") else []),
            "settings": {"show_era_abbreviation": bool(era.get("short")), "year_zero_exists": False,
                         "hide_moons": False, "hide_events": False},
            "cycles": {"format": "", "data": []},
        },
        "dynamic_data": {"year": first_year, "timespan": 0, "day": 1, "epoch": 0,
                         "custom_location": False, "location": ""},
        "events": events,
        "categories": [{"id": 0, "name": "Festival", "category_settings": {"hide": False},
                        "event_settings": {"color": "Dark-Solid", "text": "text", "hide": False}}],
        "cartovox": {"world": world_name, "calendar": design.get("id"), "day_hours": hours,
                     "year_days": world_cal["year"]["days"],
                     "note": "Calendarium counts whole days; the world's day and year are "
                             "given here as they are."},
    }

"""The calendars a world's cultures keep: their months, days, eras and feasts.

world/calendar.py derives the year, the month and the seasons from the orbit
and says that the names "belong to the cultures that keep the calendar".
This is where they keep it. Each culture's calendar is laid on the world's
own year:

* **Months.** A month is a moon when the moon makes between six and
  twenty-four of them in a year, as the climate charts count them
  (world/climograph.py); otherwise the year is cut into twelve months by
  agreement, or into fewer, of a week or more, when a year is so short that
  a twelfth of it is a day or two (a planet locked close to its star). Month names are made in the culture's tongue from what the
  month is like at the culture's hearth (frost, thaw, sun, storm and the
  moon), through the same dictionary the world's place names come from
  (world/name_by_meaning.py), or typed by the author.
* **The days left over.** The months rarely fill the year. The author keeps
  them as days outside the months, with a name of their own, or folds them
  into the last month. The fraction of a day the year runs past its whole
  days is a leap day in the years it falls, where the left-over days go.
* **A leap month.** The author may insert a month every so many years
  (years whose number divides by it, as a leap year does): the year is
  then its months alone, the leap month added in its years after the
  month chosen, so the calendar wanders from the sun and comes back to
  it as a lunisolar calendar does. The designer says how far it runs
  over a cycle and the leap month's length that keeps it on the sun.
* **Foundings.** A Chronicle event that founds a place on a day of the
  year (its title or description says founded, founding or foundation)
  is kept as a festival by the culture whose people or realm took part.
* **Weekdays.** As many as the moon's quarter has days (world/calendar.py
  ``week``), seven on a moonless world; they run on without a break across
  months and years.
* **The era.** A name, a short form and the number of the first year.
* **Festivals.** Generated feasts fall on the solstices and equinoxes, the
  full moon nearest the harvest, the hearth's sowing and harvest (read from
  the weather year at the hearth), the new year and the culture's faiths; the
  author adds, edits or removes any.

Calendars are author data, kept in ``calendars.json`` beside the world and
untouched by a rebuild. A culture without a saved calendar is given a
generated one on every read, the same each time for the same world, until
the author saves it. Nothing here changes a simulated field.
"""
from __future__ import annotations

import copy
import itertools
import math
import os
import re
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import annotations as anno
from .manifest import atomic_write_json, read_json
from .ui_text import Text, messages

CALENDAR_FILE = "calendars.json"
SCHEMA_VERSION = 1
MAX_CALENDARS = 60
MAX_MONTHS = 24
MAX_WEEKDAYS = 12
MAX_FESTIVALS = 80
#: Months follow the moon when it makes this many in a year (the climate
#: charts' range, world/climograph.py MONTH_RANGE).
MONTH_RANGE = (6, 24)
DEFAULT_MONTHS = 12
#: A twelfth of the year shorter than this is no month; the year is then cut
#: into months of at least SHORTEST_MONTH_DAYS.
SHORTEST_TWELFTH_DAYS = 3.0
SHORTEST_MONTH_DAYS = 7.0
#: What becomes of the days the months leave over.
RULES = ("outside_days", "last_month")
FESTIVAL_KINDS = ("solstice", "equinox", "full_moon", "new_year", "sowing", "harvest",
                  "faith", "founding", "rising", "custom")
#: A festival may keep a constellation's rising: the figure's id in the
#: author's sky (world/sky_constellations.py).
_CONSTELLATION_ID = re.compile(r"[A-Za-z0-9_-]{1,24}\Z")
#: A festival on every full moon, or once a year.
RECURRENCES = ("yearly", "monthly")

#: What a month is like in each season, the words its name is made from.
SEASON_WORDS = {
    "winter": ("frost", "snow", "ice", "dark", "wolf", "night"),
    "spring": ("rain", "green", "flower", "dawn", "leaf", "seed"),
    "summer": ("sun", "gold", "fire", "light", "bright", "noon"),
    "autumn": ("storm", "wind", "red", "ash", "oak", "dusk"),
}
#: The quarter a world without summers or winters names otherwise: light and
#: cold where summer brings no warmth, dark and mild where winter no frost.
HELD_WORDS = {
    ("winter", "summer"): ("light", "bright", "sun", "ice", "snow", "dawn"),
    ("summer", "winter"): ("dark", "night", "rain", "wind", "dusk", "ash"),
}
#: What each weekday is named for, in order.
WEEKDAY_WORDS = ("sun", "moon", "fire", "water", "stone", "wind", "star", "tree",
                 "iron", "gold", "sky", "night")
#: Words that join a name only through a root that means them, or one of
#: the words after them: a month named for a raven because "moon" is a
#: sky-word is no moon, but one named for the moon's silver is.
HEADS = {"moon": ("moon", "silver", "night", "sky"), "day": ("day", "sun", "light", "dawn"),
         "time": ("time", "age", "old"), "year": ("year", "age", "old"), "new": ("new", "first", "young"),
         # A star and an eye (the bright stars, world/sky_observatory.py) too:
         # a raven, near a star only as a sky-word, is no star.
         "star": ("star", "light", "bright"), "eye": ("eye", "watch", "sight")}
#: The southern hemisphere's season at the same time of year.
SOUTHERN = {"winter": "summer", "summer": "winter", "spring": "autumn", "autumn": "spring"}

_text = anno.text


# ---------------------------------------------------------------------------
# The shape of the year
# ---------------------------------------------------------------------------

def layout(world_calendar: Mapping[str, Any], rule: str = "outside_days") -> Dict[str, Any]:
    """How a culture's months lie on the world's year.

    ``month_days`` is the length every month but the last runs to (the moon's
    period, or a twelfth of the year); ``outside_days`` is how many whole
    days stand outside the months in an ordinary year, zero when they are
    folded into the last month.
    """
    year = float(world_calendar["year"]["days"])
    month = world_calendar.get("month") or {}
    count = int(month.get("whole_months_in_a_year") or 0)
    lunar = bool(month) and MONTH_RANGE[0] <= count <= MONTH_RANGE[1]
    if lunar and float(month["synodic_days"]) < SHORTEST_TWELFTH_DAYS:
        lunar = False
    rule = rule if rule in RULES else RULES[0]
    if lunar:
        length = float(month["synodic_days"])
    else:
        count = (DEFAULT_MONTHS if year / DEFAULT_MONTHS >= SHORTEST_TWELFTH_DAYS
                 else max(1, int(year // SHORTEST_MONTH_DAYS)))
        length = year / count if rule == "last_month" else max(1.0, math.floor(year / count))
    whole = math.floor(year)
    left = max(0, whole - int(math.ceil(count * length - 1e-9))) if rule == "outside_days" else 0
    return {"lunar": lunar, "months": count, "month_days": length, "rule": rule,
            "year_days": year, "whole_days": whole, "outside_days": left,
            "leap_fraction": round(year - whole, 4)}


def _shape(design: Mapping[str, Any], world_calendar: Mapping[str, Any]) -> Dict[str, Any]:
    return layout(world_calendar, (design.get("intercalation") or {}).get("rule", RULES[0]))


#: Bounds of the leap-month rule: every 2 to 100 years, 1 to 60 days long.
LEAP_EVERY = (2, 100)
LEAP_DAYS = (1, 60)


def leap_month(design: Mapping[str, Any], shape: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The calendar's leap month, bounded to this year's months, or None."""
    rule = (design.get("intercalation") or {}).get("leap_month")
    if not isinstance(rule, Mapping):
        return None
    try:
        every, days, after = int(rule.get("every")), int(rule.get("days")), int(rule.get("after", shape["months"] - 1))
    except (TypeError, ValueError):
        return None
    if not (LEAP_EVERY[0] <= every <= LEAP_EVERY[1] and LEAP_DAYS[0] <= days <= LEAP_DAYS[1]):
        return None
    common = shape["months"] * shape["month_days"]
    return {"every": every, "days": days, "after": max(0, min(shape["months"] - 1, after)),
            "name": _text(rule.get("name"), 60) or "Leap month", "meaning": _text(rule.get("meaning"), 120),
            "common_days": common}


def _is_leap(year_number: int, every: int) -> bool:
    return year_number % every == 0


def _leaps_before(start: int, index: int, every: int) -> int:
    """How many leap years stand between year number ``start`` and the
    ``index``-th year after it (counting ``start``, not the last)."""
    return (start + index - 1) // every - (start - 1) // every


def civil_year_start(design: Mapping[str, Any], world_calendar: Mapping[str, Any],
                     year_index: int) -> float:
    """The absolute day a culture's year ``year_index`` begins on."""
    shape = _shape(design, world_calendar)
    leap = leap_month(design, shape)
    if not leap:
        return year_index * shape["year_days"]
    start = int((design.get("era") or {}).get("start_year", 1))
    return year_index * leap["common_days"] + leap["days"] * _leaps_before(start, year_index, leap["every"])


def _leap_year_of(design: Mapping[str, Any], leap: Mapping[str, Any], absolute: float) -> tuple:
    """(year index, day of that civil year, whether it is a leap year)."""
    start = int((design.get("era") or {}).get("start_year", 1))
    common, every, days = leap["common_days"], leap["every"], leap["days"]
    begin = lambda index: index * common + days * _leaps_before(start, index, every)
    index = math.floor(absolute / (common + days / every))
    while begin(index) > absolute:
        index -= 1
    while begin(index + 1) <= absolute:
        index += 1
    return index, absolute - begin(index), _is_leap(start + index, every)


def civil_date(design: Mapping[str, Any], world_calendar: Mapping[str, Any],
               absolute_day: float) -> Dict[str, Any]:
    """The date a culture writes for a day counted from the world's first year.

    ``absolute_day`` counts as the campaign clock counts (its start day of the
    year plus the days gone): day zero is the northern spring equinox of year
    one. The month is found from the day of the year as world/calendar.py
    ``date_for_day`` finds it, so the two never disagree.
    """
    shape = _shape(design, world_calendar)
    year_days = shape["year_days"]
    absolute = float(absolute_day)
    length, count = shape["month_days"], shape["months"]
    months = design.get("months") or []
    leap = leap_month(design, shape)
    in_leap_month = False
    if leap:
        # The year is its months, and a leap year has one more after the
        # month the rule names; `day` is then read as an ordinary year's.
        year_index, day, leap_year = _leap_year_of(design, leap, absolute)
        civil_day = day
        opens = (leap["after"] + 1) * length
        if leap_year and day >= opens:
            if day < opens + leap["days"]:
                in_leap_month = True
            else:
                day -= leap["days"]
    else:
        year_index = math.floor(absolute / year_days) if year_days > 0 else 0
        day = absolute - year_index * year_days
        civil_day = day
        leap_year = False
    index = int(day // length)
    out: Dict[str, Any] = {"year_index": year_index, "day_of_year": round(civil_day, 3)}
    era = design.get("era") or {}
    year_number = int(era.get("start_year", 1)) + year_index
    out["year"] = year_number
    if leap:
        out["leap_year"] = leap_year
    if in_leap_month:
        out.update(month_index=None, leap_month=True, day_of_month=int(day - opens) + 1,
                   month_name=_default_word(leap["name"]))
    elif index >= count and shape["rule"] == "outside_days" and not leap:
        out.update(month_index=None, day_of_month=int(day - count * length) + 1,
                   month_name=_default_word(_text((design.get("intercalation") or {}).get("name"), 60)
                                            or "Days outside"))
    else:
        index = min(index, count - 1)
        out.update(month_index=index, day_of_month=int(day - index * length) + 1,
                   month_name=_month_name(months, index))
    weekdays = design.get("weekdays") or []
    if weekdays:
        weekday = int(math.floor(absolute)) % len(weekdays)
        out["weekday_index"] = weekday
        out["weekday"] = str(weekdays[weekday].get("name") or "")
    month = world_calendar.get("month")
    if month:
        synodic = float(month["synodic_days"])
        out["moon_phase"] = round((day % synodic) / synodic, 4)
    short = str(era.get("short") or "").strip()
    out["text"] = f"{out['day_of_month']} {out['month_name']}, {year_number}" + (f" {short}" if short else "")
    out["long"] = (f"{out['weekday']}, " if out.get("weekday") else "") + out["text"]
    if isinstance(out["month_name"], Text):
        # A default name ("Days outside", "Leap month") is the app's word,
        # not the author's: the date is said with it in the reader's
        # language from the message saved beside it. English is unchanged.
        out["text"] = Text("{day} {month}, {year}", day=out["day_of_month"], month=out["month_name"],
                           year=year_number) if not short else \
            Text("{day} {month}, {year} {era}", day=out["day_of_month"], month=out["month_name"],
                 year=year_number, era=short)
        if out.get("weekday"):
            out["long"] = Text("{weekday}, {date}", weekday=out["weekday"], date=out["text"])
        else:
            out["long"] = out["text"]
        out["i18n"] = messages(out, ("text", "long", "month_name"))
    feasts = [] if in_leap_month else festivals_on(design, world_calendar, day)
    if feasts:
        out["festivals"] = [row["name"] for row in feasts]
    return out


def _default_word(name: str) -> str:
    """A month name that is the app's default, as its message; any other as written."""
    if name == "Days outside":
        return Text("Days outside")
    if name == "Leap month":
        return Text("Leap month")
    return name


def _month_name(months: Sequence[Mapping[str, Any]], index: int) -> str:
    if 0 <= index < len(months):
        name = str(months[index].get("name") or "").strip()
        if name:
            return name
    return f"Month {index + 1}"


def festivals_on(design: Mapping[str, Any], world_calendar: Mapping[str, Any],
                 day_of_year: float) -> List[Dict[str, Any]]:
    """The festivals that fall on the whole day holding ``day_of_year``."""
    shape = _shape(design, world_calendar)
    month = world_calendar.get("month") or {}
    today = math.floor(float(day_of_year))
    out = []
    for row in design.get("festivals") or []:
        if row.get("recurrence") == "monthly" and month:
            synodic = float(month["synodic_days"])
            offset = float(row["day_of_year"]) % synodic
            # The same phase of every month in the year.
            k = math.floor((today - offset) / synodic)
            hits = any(math.floor(offset + j * synodic) == today for j in (k, k + 1))
            if hits and today < shape["year_days"]:
                out.append(row)
        elif math.floor(float(row["day_of_year"])) == today:
            out.append(row)
    return out


def year_days(design: Mapping[str, Any], world_calendar: Mapping[str, Any],
              year_index: int) -> List[Dict[str, Any]]:
    """Every whole day of one year of a culture's calendar, in order."""
    first = math.ceil(civil_year_start(design, world_calendar, year_index) - 1e-9)
    last = math.ceil(civil_year_start(design, world_calendar, year_index + 1) - 1e-9)
    return [civil_date(design, world_calendar, day) for day in range(first, last)]


# ---------------------------------------------------------------------------
# Names in the culture's tongue
# ---------------------------------------------------------------------------

class _Namer:
    """Words in one tongue made from what they should mean, never repeated."""

    def __init__(self, world_dir: str, language: Optional[str], key: Any):
        self.world_dir = world_dir
        self.language = language
        self.key = key
        self.used: set = set()

    def __enter__(self):
        from .names import family_specs, installed_tongues
        from .tongues import specs_from_world_dir
        self._install = installed_tongues(specs_from_world_dir(self.world_dir))
        self._install.__enter__()
        specs = family_specs()
        self.spec = specs.get(self.language) if self.language else None
        if self.spec is None and specs:
            self.language = next(iter(specs))
            self.spec = specs[self.language]
        from .name_by_meaning import _roots
        from .names import Language, _stable_hash
        self.roots = []
        if self.spec:
            # Each culture speaks its own dialect of the tongue (a share of its
            # dictionary, as world/names.py Language takes one), so two
            # cultures of one tongue name their months alike but not the same.
            dialect = Language(self.language, _stable_hash(("calendar", self.key)) % (2 ** 31))
            self.roots = _roots({"prefixes": dialect.prefixes, "stems": dialect.stems,
                                 "suffixes": dialect.suffixes})
            # A word the dialect has no root for is looked up in the rest of
            # the tongue, after the dialect's own words.
            kept = {(row["bank"], row["form"]) for row in self.roots}
            self.roots += [row for row in _roots(self.spec) if (row["bank"], row["form"]) not in kept]
        self.forms = {str(row.get("form") or "").casefold() for row in self.roots}
        self.coined: Dict[str, Optional[Dict[str, Any]]] = {}
        self.root_matches = {}
        return self

    def __exit__(self, *exc):
        self._install.__exit__(*exc)
        return False

    def word(self, words: Sequence[str], fallback: str,
             *others: Sequence[str]) -> Dict[str, str]:
        """A name meaning ``words``, or else one of ``others``. When the
        tongue has no root for any of them (a small dictionary has no moon,
        no frost) or every name they make is taken, it is given roots coined
        in its own sounds; the English ``fallback`` only for a tongue with
        no words to coin from."""
        for coin in (False, True):
            for variant in (words, *others):
                made = self._made(variant, coin)
                if made:
                    return made
        name = fallback
        while name.lower() in self.used:
            name += "'"
        self.used.add(name.lower())
        return {"name": name, "meaning": " ".join(words)}

    def _coin(self, word: str) -> Optional[Dict[str, Any]]:
        """A root meaning ``word``, coined for a tongue whose whole dictionary
        has none: spelled in the tongue's own Sounds when it has them, else
        two syllables of its own stems. The same root on every read."""
        if word in self.coined:
            return self.coined[word]
        import numpy as np
        from . import tongue_sounds
        from .names import _stable_hash, _syllables
        sounds = self.spec.get("sounds") if self.spec else None
        pieces = sorted({piece for row in self.roots if row.get("bank") == "stems"
                         for piece in _syllables(row.get("form") or "") if piece})
        root = None
        for attempt in range(24):
            if sounds and tongue_sounds.ready(sounds):
                form = tongue_sounds.spell(sounds, 1 + attempt % 2, "calendar", self.language, word, attempt)
            elif len(pieces) >= 2:
                rng = np.random.default_rng(_stable_hash(("calendar root", self.language, word, attempt)) % (2 ** 31))
                form = "".join(pieces[int(index)] for index in rng.choice(len(pieces), 2, replace=False))
            else:
                break
            if 3 <= len(form) <= 9 and form.casefold() not in self.forms:
                self.forms.add(form.casefold())
                root = {"form": form, "meaning": word, "tags": [], "bank": "stems",
                        "match": "exact", "sense": word, "coined": True}
                break
        self.coined[word] = root
        return root

    def _made(self, words: Sequence[str], coin: bool = False) -> Optional[Dict[str, str]]:
        import numpy as np
        from .name_by_meaning import roots_for
        from .names import _glue, _is_ugly, _stable_hash, _tidy, _title
        options = []
        for word in words:
            found = []
            for said in HEADS.get(word, (word,)):
                if said not in self.root_matches:
                    self.root_matches[said] = roots_for(said, self.roots, limit=4)
                found = self.root_matches[said]
                if word in HEADS:
                    found = [root for root in found if root.get("match") == "exact"]
                if found:
                    break
            if coin:
                # The last resort: a word of the tongue's own coining, after
                # any it has (whose names may all be taken by now).
                coined = self._coin(word)
                found = found + ([coined] if coined else [])
            if found:
                options.append(found)
        if self.spec and options:
            loose = {**self.spec, "min_len": 3, "max_len": max(int(self.spec.get("max_len", 12)), 14)}
            # The best roots first, then the next ones, so a name already
            # given is not repeated.
            combos = sorted(itertools.product(*[range(len(row)) for row in options]),
                            key=lambda combo: (sum(combo), combo))[:12]
            for combo in combos:
                chosen = [options[position][pick] for position, pick in enumerate(combo)]
                forms = [root["form"] for root in chosen]
                if len(set(forms)) < len(forms):
                    continue
                rng = np.random.default_rng(_stable_hash(("calendar", self.key, tuple(forms))) % (2 ** 31))
                raw = _glue(rng, forms, self.spec)
                raw = raw.strip("'-") if self.spec.get("sounds") else _tidy(raw)
                name = _title(raw)
                if not name or name.lower() in self.used or _is_ugly(name, loose):
                    continue
                self.used.add(name.lower())
                return {"name": name, "meaning": " + ".join(str(root.get("sense") or "") for root in chosen)}
        return None


# ---------------------------------------------------------------------------
# What the world says about a culture
# ---------------------------------------------------------------------------

def world_calendar(world_dir: str) -> Optional[Dict[str, Any]]:
    """The world's derived calendar (world/calendar.py), or None if unreadable."""
    from .campaign import world_calendar as derived
    return derived(world_dir)


def cultures(world_dir: str) -> List[Dict[str, Any]]:
    """The world's cultures: key, name, tongue and hearth (its realms, when
    the world names no peoples)."""
    from .obsidian_kit import written_part
    path = os.path.join(world_dir, "world_summary.json")
    # A lore save has just written the summary and said what it holds of
    # these (the names and the cradles): parsing 10 MB again for them was a
    # tenth of the save.
    summary = written_part(path)
    if summary is None:
        from .campaign import summary_names
        summary = summary_names(world_dir)
    summary = summary or {}
    names = summary.get("names") or {}
    languages = names.get("languages") or {}
    hearths = summary.get("cradles") or []
    known = dict(names.get("cultures") or {})
    if not known:
        # A world whose summary names no peoples still has its lore's
        # cultures, numbered as their hearths are ("culture_1" is C1).
        lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
        for row in lore.get("cultures") or []:
            match = re.fullmatch(r"culture_(\d+)", str((row or {}).get("id") or ""))
            if match and row.get("name"):
                known[f"C{match.group(1)}"] = str(row["name"])
    if not known:
        # A world without peoples keeps its calendars by realm.
        known = {key: str(name) for key, name in (names.get("realms") or {}).items()}
    rows = []
    for key, name in known.items():
        match = re.fullmatch(r"C(\d+)", str(key))
        if not match:
            continue
        index = int(match.group(1)) - 1
        hearth = hearths[index] if 0 <= index < len(hearths) and isinstance(hearths[index], Mapping) else {}
        rows.append({"id": str(key), "name": str(name), "language": languages.get(key),
                     "lat": hearth.get("lat"), "lon": hearth.get("lon"),
                     "hearth": (names.get("cities") or {}).get(key) or ""})
    rows.sort(key=lambda row: int(row["id"][1:]))
    return rows


def _faiths(world_dir: str, culture: Mapping[str, Any]) -> List[Dict[str, str]]:
    """The faiths of a culture's realms: a religion named for one of its realms."""
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    realms = [str(row.get("name") or "") for row in lore.get("realms") or []
              if isinstance(row, Mapping) and str(row.get("culture_name") or "") == culture["name"]]
    out = []
    for row in lore.get("religions") or []:
        if not isinstance(row, Mapping):
            continue
        name = str(row.get("name") or "")
        if any(realm and realm in name for realm in realms):
            out.append({"id": str(row.get("id") or ""), "name": name,
                        "sacred_site": str(row.get("sacred_site") or "")})
    return out


#: Crops grow in weather this warm: the line the agricultural calendar reads.
FIELD_WARMTH_C = 10.0


def hearth_seasons(world_dir: str, lat: Optional[float], lon: Optional[float],
                   world_cal: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """When the hearth's fields are sown and reaped, from its weather year.

    The growing season is the longest run of the year warm enough for crops
    (10 °C, the farming line the agricultural calendar reads) and not dry; it
    is sown as it opens and reaped four fifths of the way through it. None
    when the world kept no weather year, or the hearth never warms enough.
    """
    if lat is None or lon is None:
        return None
    from .weather_route import _blend_at, _cell, _rain_reference
    from .weather_year import load_year
    try:
        year = load_year(world_dir)
    except Exception:  # noqa: BLE001 - a world without frames has no hearth reading
        return None
    length = float(year.orbit["year_length_days"])
    row, col = _cell(year, float(lat), float(lon))
    reference = _rain_reference(year)
    samples = 48
    days, warm, wet = [], [], []
    for step in range(samples):
        phase = step / samples
        days.append(year.day_for_phase(phase))
        warm.append(_blend_at(year, "temperature", phase, row, col) >= FIELD_WARMTH_C)
        wet.append(_blend_at(year, "precip_raw", phase, row, col) / reference >= 0.04)
    growing = [a and b for a, b in zip(warm, wet)]
    if not any(growing):
        growing = warm
    if not any(growing):
        return None
    order = sorted(range(samples), key=lambda index: days[index])
    flags = [growing[index] for index in order]
    ordered_days = [days[index] for index in order]
    if all(flags):
        return None
    # The longest run of growing samples, going round the year's end.
    best, best_start, run, run_start = 0, 0, 0, 0
    for position in range(samples * 2):
        if flags[position % samples]:
            if run == 0:
                run_start = position
            run += 1
            if run > best and run <= samples:
                best, best_start = run, run_start
        else:
            run = 0
    sow = ordered_days[best_start % samples]
    span = best / samples * length
    return {"sowing_day": round(sow % length, 2), "harvest_day": round((sow + 0.8 * span) % length, 2),
            "growing_days": round(span, 1)}


def too_cold_for_fields(world_dir: str, lat: Any, lon: Any) -> bool:
    """Whether no part of the weather year reaches the farming line at a place:
    its people sow and reap nothing, so no harvest feast, moon or failure is
    told of them. False when the world kept no weather year."""
    from .weather_route import _blend_at, _cell
    from .weather_year import load_year
    if lat is None or lon is None:
        return False
    try:
        year = load_year(world_dir)
        row, col = _cell(year, float(lat), float(lon))
        return all(_blend_at(year, "temperature", step / 24.0, row, col) < FIELD_WARMTH_C for step in range(24))
    except Exception:  # noqa: BLE001 - as hearth_seasons, a refinement
        return False


# ---------------------------------------------------------------------------
# A generated calendar
# ---------------------------------------------------------------------------

def _seed(world_dir: str) -> int:
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    return int((summary.get("planet") or {}).get("seed") or 0)


def generate(world_dir: str, culture: Mapping[str, Any],
             world_cal: Mapping[str, Any]) -> Dict[str, Any]:
    """A culture's calendar made from its tongue and its hearth's year."""
    from .calendar import date_for_day
    shape = layout(world_cal, RULES[0])
    southern = isinstance(culture.get("lat"), (int, float)) and culture["lat"] < 0
    key = (_seed(world_dir), culture["id"])
    with _Namer(world_dir, culture.get("language"), key) as namer:
        months = []
        seen: Dict[str, int] = {}
        # Where in each season's words a culture starts, its own.
        turn = int(re.sub(r"\D", "", culture["id"]) or 0)
        for index in range(shape["months"]):
            middle = (index + 0.5) * shape["month_days"]
            season = date_for_day(world_cal, middle).get("season")
            if season and southern:
                season = SOUTHERN[season]
            # A sheet's sun has no hemispheres. Its cultures can divide
            # the year without attributing a globe's seasons to their home.
            words = (HELD_WORDS.get((world_cal.get("seasons_held"), season)) or SEASON_WORDS[season]
                     if season else WEEKDAY_WORDS)
            word = words[(seen.get(season, 0) + turn) % len(words)]
            seen[season] = seen.get(season, 0) + 1
            parts = [word, "moon"] if shape["lunar"] else [word, "time"]
            made = namer.word(parts, f"{word.title()}{'moon' if shape['lunar'] else 'month'}",
                              [word], [words[(seen[season] + 2) % len(words)], parts[1]],
                              # Any of the season's words alone, before English.
                              *([other] for other in words if other != word))
            months.append({**made, "season": season})
        week = (world_cal.get("week") or {}).get("whole_days") or 7
        weekdays = [namer.word([word, "day"], f"{word.title()}day", [word], [word, "time"])
                    for word in WEEKDAY_WORDS[:max(3, min(MAX_WEEKDAYS, int(week)))]]
        era_word = namer.word(["first", "crown"], "First Crown", ["old", "king"], ["crown"])
        outside = namer.word(["void", "day"], "Days outside", ["lost", "time"], ["void"])
        hearth = hearth_seasons(world_dir, culture.get("lat"), culture.get("lon"), world_cal)
        festivals = _generated_festivals(world_dir, culture, world_cal, namer, southern, hearth)
        tongue = namer.language
        from .names import family_label
        tongue_label = family_label(tongue) if tongue else ""
    short = re.sub(r"[^A-Za-z]", "", era_word["name"])[:2].upper() or "Y"
    design = {
        "id": culture["id"],
        "culture": culture["id"],
        "name": Text("Reckoning of {people}", people=culture["name"].removeprefix("The ").strip() or culture["name"]),
        "language": tongue,
        "tongue": tongue_label,
        "months": months,
        "weekdays": weekdays,
        "era": {"name": era_word["name"], "meaning": era_word["meaning"], "short": short, "start_year": 1},
        "intercalation": {"rule": RULES[0], "name": outside["name"], "meaning": outside["meaning"]},
        "festivals": festivals,
        "hearth": hearth,
        "status": "generated",
        **_counted_mark(world_cal),
    }
    said = messages(design, ("name",))
    if said:
        design["i18n"] = said
    return design


_FOUNDING = re.compile(r"\bfound(?:ed|ing|ation)\b", re.IGNORECASE)


def foundings(world_dir: str, culture: Mapping[str, Any],
              world_cal: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Festivals for the foundings the Chronicle dates to a day: an event
    whose title or description says founded, founding or foundation, with a
    day of the year, kept by the culture whose people, or one of whose
    realms, took part. Each keeps the event's id, so it is added once."""
    from .historical_maps import historical_eras
    from .manifest import shared_value
    try:
        # Read once for every culture's calendar inside a shared read
        # (world/obsidian_kit.py); only read here.
        eras = shared_value(("calendar_eras", os.path.realpath(world_dir)),
                            lambda: historical_eras(world_dir) or [])
    except (OSError, ValueError, KeyError, TypeError):
        return []
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    own = {str(culture.get("name") or "").casefold()}
    own |= {str(row.get("name") or "").casefold() for row in lore.get("realms") or []
            if isinstance(row, Mapping) and str(row.get("culture_name") or "") == str(culture.get("name") or "")}
    own.discard("")
    # A history's years are written in the world's own reckoning.
    from .calendar_eras import label, load as load_reckoning
    from .history_years import told
    reckoning = load_reckoning(world_dir)
    year = float(world_cal["year"]["days"])
    out = []
    for era in eras:
        for event in era.get("events") or []:
            day = event.get("day_of_year")
            text = f"{event.get('title') or ''} {event.get('description') or ''}"
            if not isinstance(day, int) or not _FOUNDING.search(text) or day > math.ceil(year):
                continue
            if not own & {str(name).casefold() for name in event.get("participants") or []}:
                continue
            when = event.get("year") if isinstance(event.get("year"), int) else era.get("start_year")
            title = told(event, "title", reckoning)
            notes = (Text("Founded in year {year}: {title}.", year=label(reckoning, when), title=title)
                     if isinstance(when, int) else Text("{title}.", title=title))
            row = {"id": f"festival_founding_{_text(event.get('id'), 60)}", "kind": "founding",
                   "name": _text(f"Founding Day: {title}", 80),
                   "meaning": "", "day_of_year": round(float(day - 1), 3), "recurrence": "yearly",
                   "notes": notes, "generated": True, "source_event_id": _text(event.get("id"), 100)}
            said = messages(row, ("notes",))
            if said:
                row["i18n"] = said
            out.append(row)
    return out


def _generated_festivals(world_dir, culture, world_cal, namer, southern, hearth):
    year = float(world_cal["year"]["days"])
    by_light = bool(world_cal.get("seasons_by_light"))
    rows = []

    def add(kind, day, words, fallback, notes="", recurrence="yearly", others=(), **extra):
        made = namer.word(words, fallback, *others)
        row = {"id": f"festival_{kind}_{len(rows) + 1}", "kind": kind, **made,
               "day_of_year": round(float(day) % year, 3), "recurrence": recurrence,
               "notes": notes, "generated": True, **extra}
        said = messages(row, ("notes",))
        if said:
            row["i18n"] = said
        rows.append(row)

    new_year = (Text("New year") if world_cal.get("flat_world") or world_cal.get("seasonless") else
                Text("The first day of the year, at the spring equinox."))
    add("new_year", 0.0, ["new", "year"], "Year's Turning", new_year,
        others=(["new", "time"], ["dawn"]))
    marks = {row["id"]: float(row["day_of_year"]) for row in world_cal.get("marks") or []}
    local = {"summer_solstice": ("winter_solstice" if southern else "summer_solstice"),
             "winter_solstice": ("summer_solstice" if southern else "winter_solstice"),
             "autumn_equinox": ("spring_equinox" if southern else "autumn_equinox")}
    if "summer_solstice" in marks:
        add("solstice", marks[local["summer_solstice"]], ["sun", "high"], "High Sun" if by_light else "Midsummer",
            Text("The longest day at the hearth."), others=(["sun"], ["noon"]))
        add("solstice", marks[local["winter_solstice"]], ["night", "fire"], "Midwinter",
            Text("The shortest day at the hearth."), others=(["night"], ["dark"]))
    if "autumn_equinox" in marks:
        add("equinox", marks[local["autumn_equinox"]], ["dusk", "gold"], "Even Night",
            Text("Day and night are even as the days shorten.") if by_light
            else Text("Day and night are even as the year turns cold."), others=(["dusk"], ["evening"]))
    month = world_cal.get("month")
    harvest_day = (hearth["harvest_day"] if hearth
                   else None if too_cold_for_fields(world_dir, culture.get("lat"), culture.get("lon"))
                   else marks.get(local["autumn_equinox"]))
    if month and harvest_day is not None:
        synodic = float(month["synodic_days"])
        full = (math.floor((harvest_day - synodic / 2) / synodic + 0.5) + 0.5) * synodic
        add("full_moon", full, ["moon", "harvest"], "Harvest Moon",
            Text("The full moon nearest the harvest."), others=(["moon", "gold"], ["moon", "red"]))
    if month:
        synodic = float(month["synodic_days"])
        add("full_moon", synodic / 2, ["moon", "bright"], "Full Moon Night",
            Text("Kept at every full moon."), recurrence="monthly", others=(["moon", "white"], ["moon"]))
    if hearth:
        add("sowing", hearth["sowing_day"], ["seed", "field"], "Sowing Day",
            Text("When the hearth's growing season opens."), others=(["green", "land"], ["green"]))
        add("harvest", hearth["harvest_day"], ["harvest", "field"], "Harvest Home",
            Text("When the hearth's fields are reaped."), others=(["gold", "land"], ["gold", "home"]))
    spring = marks.get("autumn_equinox" if southern else "spring_equinox", 0.0)
    for faith in _faiths(world_dir, culture):
        day = spring + (float(month["synodic_days"]) / 2 if month else 7.0)
        place = faith["sacred_site"]
        add("faith", day, ["holy", "journey"], f"Pilgrimage to {place}" if place else "Holy Day",
            Text("Kept by {faith} at {place}.", faith=faith["name"], place=place) if place
            else Text("Kept by {faith}.", faith=faith["name"]), faith=faith["name"],
            others=(["sacred", "road"], ["holy"]))
    rows += foundings(world_dir, culture, world_cal)
    rows.sort(key=lambda row: row["day_of_year"])
    return rows


# ---------------------------------------------------------------------------
# Saved calendars
# ---------------------------------------------------------------------------

def _word_rows(values: Any, limit: int) -> List[Dict[str, str]]:
    out = []
    for row in values if isinstance(values, list) else []:
        if isinstance(row, str):
            row = {"name": row}
        if not isinstance(row, Mapping):
            continue
        name = _text(row.get("name"), 60)
        if not name:
            continue
        item = {"name": name, "meaning": _text(row.get("meaning"), 120)}
        if row.get("season") in SEASON_WORDS:
            item["season"] = row["season"]
        out.append(item)
        if len(out) >= limit:
            break
    return out


def _festival(value: Any, design: Mapping[str, Any], world_cal: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(value, Mapping):
        return None
    name = _text(value.get("name"), 80)
    if not name:
        return None
    year = float(world_cal["year"]["days"])
    shape = _shape(design, world_cal)
    day = None
    month = value.get("month")
    if isinstance(month, (int, float)) and not isinstance(month, bool) and value.get("day") is not None:
        # A date the author chose: day N of a month (1-based), or of the days
        # outside the months when the month is the one after the last.
        try:
            number = max(1, int(value.get("day")))
        except (TypeError, ValueError):
            number = 1
        index = int(month)
        # The whole day that is that day of the month: months begin part of
        # the way through a day when the moon keeps them.
        if 0 <= index <= shape["months"]:
            day = math.ceil(index * shape["month_days"] - 1e-9) + number - 1
    if day is None:
        try:
            day = float(value.get("day_of_year"))
        except (TypeError, ValueError):
            return None
    if not math.isfinite(day):
        return None
    kind = _text(value.get("kind"), 20)
    recurrence = _text(value.get("recurrence"), 10)
    out = {"id": _text(value.get("id"), 80) or anno.identifier("festival"),
           "kind": kind if kind in FESTIVAL_KINDS else "custom",
           "name": name, "meaning": _text(value.get("meaning"), 120),
           "day_of_year": round(min(max(day, 0.0), year - 1e-3), 3),
           "recurrence": recurrence if recurrence in RECURRENCES else "yearly",
           "notes": _text(value.get("notes"), 600)}
    if value.get("faith"):
        out["faith"] = _text(value.get("faith"), 120)
    constellation = value.get("constellation")
    if isinstance(constellation, str) and _CONSTELLATION_ID.match(constellation):
        out["constellation"] = constellation
    if value.get("generated") is True:
        out["generated"] = True
    if value.get("player_visible") is False:
        out["player_visible"] = False
    return out


def _counted_mark(world_cal: Mapping[str, Any]) -> Dict[str, Any]:
    """What says a slow world's calendar counts its days in 24 hours."""
    return {"counted_days": True} if world_cal["day"].get("per_turn") else {}


def _in_counted_days(value: Mapping[str, Any], world_cal: Mapping[str, Any]) -> Mapping[str, Any]:
    """A calendar saved while a slow world's days were still the planet's own
    turns, with its feasts and its hearth's year on the same moments in days
    of 24 hours (world/calendar.py ``counted_calendar``)."""
    per_turn = world_cal["day"].get("per_turn")
    if not per_turn or value.get("counted_days"):
        return value

    def moved(row, keys):
        if not isinstance(row, Mapping):
            return row
        return {**row, **{key: float(row[key]) * per_turn for key in keys
                          if isinstance(row.get(key), (int, float)) and not isinstance(row.get(key), bool)}}
    feasts = value.get("festivals")
    return {**value, "festivals": [moved(row, ("day_of_year",)) for row in feasts] if isinstance(feasts, list) else feasts,
            "hearth": moved(value.get("hearth"), ("sowing_day", "harvest_day", "growing_days"))}


def normalise(value: Mapping[str, Any], world_cal: Mapping[str, Any]) -> Dict[str, Any]:
    """A calendar as saved: bounded, every name a name, every feast on a day."""
    value = _in_counted_days(value, world_cal)
    shape_rule = _text((value.get("intercalation") or {}).get("rule"), 20)
    rule = shape_rule if shape_rule in RULES else RULES[0]
    shape = layout(world_cal, rule)
    months = _word_rows(value.get("months"), MAX_MONTHS)
    # Months beyond the year's are dropped; missing ones are numbered on read.
    months = months[:shape["months"]]
    era = value.get("era") if isinstance(value.get("era"), Mapping) else {}
    try:
        start_year = int(era.get("start_year", 1))
    except (TypeError, ValueError):
        start_year = 1
    design = {
        "id": _text(value.get("id") or value.get("culture"), 80) or anno.identifier("calendar"),
        "culture": _text(value.get("culture"), 80),
        "name": _text(value.get("name"), 120) or "Calendar",
        "language": _text(value.get("language"), 80),
        "months": months,
        "weekdays": _word_rows(value.get("weekdays"), MAX_WEEKDAYS),
        "era": {"name": _text(era.get("name"), 80), "meaning": _text(era.get("meaning"), 120),
                "short": _text(era.get("short"), 12), "start_year": max(-1_000_000, min(1_000_000, start_year))},
        "intercalation": {"rule": rule,
                          "name": _text((value.get("intercalation") or {}).get("name"), 60) or "Days outside",
                          "meaning": _text((value.get("intercalation") or {}).get("meaning"), 120)},
        "festivals": [],
        "status": "authored",
        **_counted_mark(world_cal),
        "updated_at": int(value.get("updated_at") or time.time()),
    }
    leap = leap_month(value, shape)
    if leap:
        design["intercalation"]["leap_month"] = {key: leap[key] for key in ("every", "days", "after", "name", "meaning")}
    if isinstance(value.get("hearth"), Mapping):
        design["hearth"] = {key: value["hearth"][key] for key in ("sowing_day", "harvest_day", "growing_days")
                            if isinstance(value["hearth"].get(key), (int, float))}
    festivals = []
    for row in value.get("festivals") if isinstance(value.get("festivals"), list) else []:
        festival = _festival(row, design, world_cal)
        if festival and festival["id"] not in {item["id"] for item in festivals}:
            festivals.append(festival)
        if len(festivals) >= MAX_FESTIVALS:
            break
    festivals.sort(key=lambda row: row["day_of_year"])
    design["festivals"] = festivals
    return design


def _saved(world_dir: str) -> Dict[str, Any]:
    data = read_json(os.path.join(world_dir, CALENDAR_FILE), {}) or {}
    rows = data.get("calendars") if isinstance(data, Mapping) else None
    return {"calendars": [row for row in rows or [] if isinstance(row, Mapping)][:MAX_CALENDARS]}


def describe_layout(shape: Mapping[str, Any], leap: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The facts the designer shows beside the months. With a leap month,
    how far the calendar runs from the sun over one cycle of it (ahead when
    positive) and the leap month's length that would keep it on the sun."""
    out = {"lunar": shape["lunar"], "months": shape["months"],
           "month_days": round(shape["month_days"], 3), "outside_days": shape["outside_days"],
           "leap_fraction": shape["leap_fraction"], "year_days": round(shape["year_days"], 3),
           "rule": shape["rule"]}
    common = shape["months"] * shape["month_days"]
    out["suggested_leap_days"] = {str(every): max(LEAP_DAYS[0], min(LEAP_DAYS[1], round(every * (shape["year_days"] - common))))
                                  for every in (2, 3, 4, 5, 8, 19)}
    if leap:
        cycle = leap["every"] * common + leap["days"]
        out["leap_month"] = {"common_days": round(common, 3), "leap_year_days": round(common + leap["days"], 3),
                             "drift_days": round(cycle - leap["every"] * shape["year_days"], 2),
                             "every": leap["every"]}
    return out


def _decorate(design: Dict[str, Any], world_cal: Mapping[str, Any]) -> Dict[str, Any]:
    """What a read adds: the layout, and each festival's date in the calendar."""
    shape = _shape(design, world_cal)
    design["layout"] = describe_layout(shape, leap_month(design, shape))
    if world_cal["day"].get("turn_hours"):
        design["layout"]["turn_hours"] = world_cal["day"]["turn_hours"]
    for row in design.get("festivals") or []:
        date = civil_date({**design, "festivals": []}, world_cal, math.floor(row["day_of_year"]))
        row["month_index"] = date["month_index"]
        row["day_of_month"] = date["day_of_month"]
        row["date"] = f"{date['day_of_month']} {date['month_name']}"
    return design


_CACHE: Dict[tuple, Dict[str, Any]] = {}


def _stamp(world_dir: str) -> tuple:
    parts = [os.path.realpath(world_dir)]
    for name in ("world_summary.json", "world_config.json", "world_data.npz", "world_lore.json",
                 "world_brief.json", CALENDAR_FILE, "historical_map.json", "calendar_eras.json"):
        try:
            parts.append(os.stat(os.path.join(world_dir, name)).st_mtime_ns)
        except OSError:
            parts.append(None)
    return tuple(parts)


def _design_for(world_dir: str, culture: Mapping[str, Any], saved: Optional[Mapping[str, Any]],
                world_cal: Mapping[str, Any]) -> Dict[str, Any]:
    """One culture's calendar: the saved one, or a generated one (cached on
    the files it is made from, so a campaign read does not remake it)."""
    key = _stamp(world_dir) + (culture["id"], saved is not None)
    if key not in _CACHE:
        design = normalise(saved, world_cal) if saved is not None else generate(world_dir, culture, world_cal)
        design["culture_name"] = culture.get("name") or ""
        if saved is not None and culture.get("name"):
            # The author's calendar is theirs: the Chronicle's foundings it
            # does not keep yet are offered beside it, to add or leave.
            kept = {row.get("id") for row in design.get("festivals") or []}
            design["founding_offers"] = [row for row in foundings(world_dir, culture, world_cal)
                                         if row["id"] not in kept]
        if len(_CACHE) > 64:
            _CACHE.clear()
        _CACHE[key] = _decorate(design, world_cal)
    return copy.deepcopy(_CACHE[key])


def list_calendars(world_dir: str) -> Dict[str, Any]:
    """Every culture's calendar, saved or generated, and any saved for a
    culture the world no longer has."""
    world_cal = world_calendar(world_dir)
    if not world_cal:
        raise LookupError("This world has no saved orbit to keep a calendar by")
    saved = {str(row.get("id")): row for row in _saved(world_dir)["calendars"]}
    out = []
    for culture in cultures(world_dir):
        out.append(_design_for(world_dir, culture, saved.pop(culture["id"], None), world_cal))
    for row in saved.values():
        out.append(_design_for(world_dir, {"id": str(row.get("id")), "name": ""}, row, world_cal))
    from .calendar import describe
    return {"schema_version": SCHEMA_VERSION, "calendars": out,
            "world": {"summary": describe(world_cal), "year_days": world_cal["year"]["days"],
                      "month": world_cal.get("month"), "week": world_cal.get("week"),
                      "marks": world_cal.get("marks"),
                      **({"by_light": True} if world_cal.get("seasons_by_light") else {})},
            "kinds": list(FESTIVAL_KINDS), "rules": list(RULES)}


class LocalDateReader:
    """Calendar inputs held for one read operation, such as a book's Checks.

    No process-wide cache: edits to calendars, cultures and the orbit are
    read afresh by the next operation.
    """

    def __init__(self, world_dir: str,
                 calendars: Optional[Sequence[Mapping[str, Any]]] = None):
        from .planar_grid import sheet_of
        self.world_cal = world_calendar(world_dir)
        self.sheet = sheet_of(world_dir) if self.world_cal and self.world_cal.get("flat_world") else None
        self.calendars = (list_calendars(world_dir)["calendars"]
                          if calendars is None and self.world_cal else calendars or [])
        self.hearths = ({row["id"]: row for row in cultures(world_dir)
                        if row.get("lat") is not None and row.get("lon") is not None}
                       if self.world_cal and self.calendars else {})

    def __call__(self, lat: Optional[float], lon: Optional[float],
                 day_of_year: float) -> Optional[Dict[str, Any]]:
        if not self.world_cal or lat is None or lon is None or not self.calendars or not self.hearths:
            return None

        def apart(row: Mapping[str, Any]) -> float:
            hearth = self.hearths.get(str(row.get("id")))
            if not hearth:
                return math.inf
            if self.sheet is not None:
                return float(self.sheet.km(lat, lon, hearth["lat"], hearth["lon"]))
            a, b = math.radians(float(lat)), math.radians(float(hearth["lat"]))
            cosine = math.sin(a) * math.sin(b) + math.cos(a) * math.cos(b) * math.cos(math.radians(float(lon) - float(hearth["lon"])))
            return math.acos(max(-1.0, min(1.0, cosine)))
        design = min(self.calendars, key=apart)
        if apart(design) == math.inf:
            return None
        date = civil_date(design, self.world_cal, float(day_of_year))
        # A generated calendar's name and a default month name stay messages
        # (Text), so a reader's sidecar can say them in its language.
        name = design.get("name") or ""
        return {"calendar": str(design.get("id")), "culture": name if isinstance(name, Text) else str(name),
                "text": Text("{day} {month}", day=date["day_of_month"], month=date["month_name"])
                if isinstance(date["month_name"], Text) else f"{date['day_of_month']} {date['month_name']}",
                "festivals": list(date.get("festivals") or [])}


def local_date(world_dir: str, lat: Optional[float], lon: Optional[float], day_of_year: float,
               calendars: Optional[Sequence[Mapping[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """A place's date in its nearest culture's calendar.

    Use :class:`LocalDateReader` to convert many scene dates with one set
    of calendar and culture inputs.
    """
    if lat is None or lon is None:
        return None
    return LocalDateReader(world_dir, calendars)(lat, lon, day_of_year)


#: Days one request may convert (a weather year has at most 48 steps).
MAX_DATES = 400


def solar_year_dates(design: Mapping[str, Any], world_calendar: Mapping[str, Any],
                     year: int, days: Sequence[float]) -> Dict[str, Any]:
    """Days of the solar year as a culture writes them, in the solar year
    that starts nearest its civil year ``year`` (the Weather year's steps
    in a chosen calendar). Each day counts from the northern spring equinox, as the
    Weather year and the campaign clock count it; a calendar with a leap
    month shows it in its leap years, and a step outside the civil year is
    written in the civil year it falls in."""
    if len(days) > MAX_DATES:
        raise ValueError(Text("Convert at most {count} days at once", count=MAX_DATES))
    era = int((design.get("era") or {}).get("start_year", 1))
    index = int(year) - era
    if abs(index) > 100_000:
        raise ValueError(Text("Choose a year within 100,000 years of the era's first"))
    solar_days = float(world_calendar["year"]["days"])
    begins = civil_year_start(design, world_calendar, index)
    # The solar year that starts nearest the civil year, so most of it is
    # written in that civil year.
    solar_start = round(begins / solar_days) * solar_days if solar_days > 0 else 0.0
    keep = ("text", "long", "year", "month_name", "day_of_month", "leap_year", "leap_month", "festivals", "i18n")
    out = []
    for day in days:
        date = civil_date(design, world_calendar, solar_start + float(day))
        out.append({"day_of_year": round(float(day), 3), **{key: date[key] for key in keep if key in date}})
    leap = leap_month(design, _shape(design, world_calendar))
    return {"calendar": str(design.get("id") or ""), "culture": str(design.get("name") or ""),
            "year": int(year), "first_year": era,
            **({"leap_month": {"name": leap["name"], "every": leap["every"]}} if leap else {}),
            "dates": out}


def find(world_dir: str, calendar_id: Any,
         world_cal: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """One calendar by its id (a culture's key), decorated; None if absent."""
    wanted = _text(calendar_id, 80)
    if not wanted:
        return None
    world_cal = world_cal or world_calendar(world_dir)
    if not world_cal:
        return None
    saved = next((row for row in _saved(world_dir)["calendars"] if str(row.get("id")) == wanted), None)
    culture = next((row for row in cultures(world_dir) if row["id"] == wanted), None)
    if culture is None and saved is None:
        return None
    return _design_for(world_dir, culture or {"id": wanted, "name": ""}, saved, world_cal)


class CalendarConflict(ValueError):
    """A calendar saved over one another window has saved since."""


def update_calendars(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    """Save a calendar whole, or forget one so its culture's is generated again."""
    from .document_lock import document_lock
    world_cal = world_calendar(world_dir)
    if not world_cal:
        raise LookupError("This world has no saved orbit to keep a calendar by")
    action = str(command.get("action") or "save")
    with document_lock(world_dir):
        data = _saved(world_dir)
        rows = data["calendars"]
        if action == "save":
            value = command.get("calendar")
            if not isinstance(value, Mapping):
                raise ValueError("Send the whole calendar")
            design = normalise({**value, "updated_at": int(time.time())}, world_cal)
            # The calendar as the designer read it: a save made from an
            # older copy than the one kept is refused, not written over it.
            base = command.get("base_updated_at")
            held = next((row for row in rows if str(row.get("id")) == design["id"]), None)
            if base is not None and held is not None and str(held.get("updated_at")) != str(base):
                raise CalendarConflict("This calendar was saved in another window since you opened it; "
                                       "your changes are kept here, reopen the calendars to see theirs.")
            rows = [row for row in rows if str(row.get("id")) != design["id"]] + [design]
            if len(rows) > MAX_CALENDARS:
                raise ValueError(f"Keep at most {MAX_CALENDARS} calendars")
        elif action == "reset":
            wanted = _text(command.get("calendar_id"), 80)
            rows = [row for row in rows if str(row.get("id")) != wanted]
        else:
            raise ValueError("Unknown calendar action")
        atomic_write_json(os.path.join(world_dir, CALENDAR_FILE),
                          {"schema_version": SCHEMA_VERSION, "calendars": rows})
    return list_calendars(world_dir)

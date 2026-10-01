"""Vault pages a ``[[wiki link]]`` can reach, and the continuity report."""

from __future__ import annotations

import math
import os
import re
import time
from typing import Any, Mapping
from .base import SCHEMA_VERSION
from .figures import is_figure_path
from .metrics import count_words
from .storage import _book_dir, _load_manifest, _read_text


MAX_LINK_TARGETS = 6000
_KIND_LABELS = {
    "characters": "Character", "realms": "Realm", "cities": "City", "cultures": "Culture",
    "religions": "Religion", "places_of_power": "Place of power",
    "lands": "Natural region", "geography": "Geography", "novels": "Chapter",
}


def list_link_targets(world_dir: str) -> dict[str, Any]:
    """Every vault page a `[[wiki link]]` can point at, for autocomplete.

    Walks ``codex/`` once: generated pages, author pages and manuscript
    chapters alike, skipping hidden folders (history, trash) and the
    novel template. Titles are file stems, which is how Obsidian resolves a
    bare ``[[Name]]``; ``path`` disambiguates two pages with one stem.
    """
    root = os.path.realpath(world_dir)
    codex = os.path.join(root, "codex")
    rows: list[dict[str, Any]] = []
    if not os.path.isdir(codex):
        return {"schema_version": SCHEMA_VERSION, "targets": rows, "truncated": False}
    for folder, dirs, files in os.walk(codex):
        dirs[:] = sorted(name for name in dirs
                         if not name.startswith(".") and name != "_template")
        relative_folder = os.path.relpath(folder, codex).replace(os.sep, "/")
        parts = [] if relative_folder == "." else relative_folder.split("/")
        if parts and parts[0] == "_generated":
            parts = parts[1:]
        kind = parts[0] if parts else ""
        for name in sorted(files):
            if not name.lower().endswith(".md") or name.startswith("."):
                continue
            full = os.path.realpath(os.path.join(folder, name))
            if not full.startswith(codex + os.sep):
                continue
            rows.append({
                "title": name[:-3],
                "path": os.path.relpath(full, root).replace(os.sep, "/"),
                "kind": kind,
                "label": _KIND_LABELS.get(kind, kind.replace("_", " ").title() if kind else "Page"),
            })
            if len(rows) >= MAX_LINK_TARGETS:
                return {"schema_version": SCHEMA_VERSION, "targets": rows, "truncated": True}
    rows.sort(key=lambda row: (row["title"].casefold(), row["path"]))
    return {"schema_version": SCHEMA_VERSION, "targets": rows, "truncated": False}
# --------------------------------------------------------------------------
# Continuity
# --------------------------------------------------------------------------

_WIKILINK_RE = re.compile(r"(!?)\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")


_COLD_WORDS = re.compile(r"\b(?:snow(?:s|ed|ing|fall|drift|storm)?|frost(?:s|ed|y)?|frozen|freez(?:e|es|ing)|icicles?|blizzard|sleet|hoarfrost)\b", re.I)
_HEAT_WORDS = re.compile(r"\b(?:swelter(?:ing|ed)?|heatwave|scorching|sun-?baked|sweat(?:ing|ed)?|parch(?:ed|ing)|blistering heat)\b", re.I)
_WET_WORDS = re.compile(r"\b(?:monsoon|downpour|deluge|torrential)\b", re.I)
FASTEST_OVERLAND_KM_DAY = 46.0  # horseback on a road, from world/travel.py
_LOCAL_SEASON = {"spring": "autumn", "summer": "winter", "autumn": "spring", "winter": "summer"}

# Light and the moon. Each pattern names something a reader can see, so the
# check can say what the sky was doing instead.
_MIDNIGHT_SUN = re.compile(r"\bmidnight sun\b", re.I)
_POLAR_NIGHT = re.compile(r"\bpolar night\b", re.I)
_SUN_UP_WORDS = re.compile(r"\b(?:sunlight|sunlit|sunshine|(?:noonday|midday|noon) sun)\b", re.I)
_NIGHT_SKY_WORDS = re.compile(r"\b(?:starlight|starlit|moonlight|moonlit)\b", re.I)
_FULL_MOON_WORDS = re.compile(r"\bfull moon\b", re.I)
_MOONLESS_WORDS = re.compile(r"\b(?:new moon|moonless|no moon)\b", re.I)
_MOONLIGHT_WORDS = re.compile(r"\b(?:moonlight|moonlit)\b", re.I)
_ANY_MOON_WORDS = re.compile(r"\b(?:full moon|new moon|half moon|crescent moon|moonlight|moonlit|moonrise)\b", re.I)
# "the next full moon" is about another night, not this one.
_ANOTHER_NIGHT = re.compile(r"(?:\b(?:next|last|previous|coming|another|every|each)|"
                            r"\b(?:until|before|after|since|by) the)\s+$", re.I)
# How far from sunrise or sunset a scene's opening hour has to be before
# its light words are held to it. A scene runs on from the hour it opens.
TWILIGHT_MARGIN_HOURS = 1.5
_BORN_YEAR = re.compile(r"\byear\s+(-?\d+)\b", re.I)
_ANY_NUMBER = re.compile(r"(?<![\w.])-?\d+(?!\w|\.\d)")  # not "3rd", not "4.5"


def _this_night(pattern: re.Pattern, text: str) -> re.Match | None:
    """The first match that is about the scene's own day or night."""
    for match in pattern.finditer(text):
        if not _ANOTHER_NIGHT.search(text[max(0, match.start() - 16):match.start()]):
            return match
    return None


def born_year(value: Any) -> int | None:
    """The year a character page's ``born`` field states, if it states one.

    "Year 312", "312" and "312 AE" all read as 312. Anything with more than
    one number and no "year N" in it ("312 or 313", "day 40 of 312") is left
    alone: a check that guesses is worse than no check.
    """
    text = str(value or "").strip()
    if not text:
        return None
    named = _BORN_YEAR.findall(text)
    if len(named) == 1:
        return int(named[0])
    numbers = _ANY_NUMBER.findall(text)
    return int(numbers[0]) if len(numbers) == 1 and not named else None


def _characters_by_name(world_dir: str) -> dict[str, dict[str, Any]]:
    """Character pages, by folded name and alias, with a stated birth year."""
    from .characters import list_characters
    out: dict[str, dict[str, Any]] = {}
    for person in list_characters(world_dir):
        fields = person.get("fields") or {}
        row = {"name": person["name"], "born": born_year(fields.get("born")),
               "died": born_year(fields.get("died")), "fields": fields}
        for name in [person["id"], person["name"], *(person.get("aliases") or [])]:
            out.setdefault(str(name).strip().casefold(), row)
    return out


def tongue_of(person_fields: Mapping[str, Any], specs: Mapping[str, Mapping[str, Any]],
              world: Any, gazetteer_entries: list[dict[str, Any]]) -> str | None:
    """The naming family a character's page points at, or None.

    The ``tongue`` field is read first (a family's name, an authored tongue's
    name, or its gazetteer id), then the ``realm`` and the ``culture`` through
    the languages the world gave their realms. Nothing is inferred from the
    name itself: a check that guesses the tongue would only confirm itself.
    """
    by_name = {}
    for key, spec in specs.items():
        by_name[str(key).casefold()] = key
        if spec.get("label"):
            by_name[str(spec["label"]).casefold()] = key
    tongue = str(person_fields.get("tongue") or "").strip().casefold().removeprefix("tongues:")
    if tongue and tongue in by_name:
        return by_name[tongue]
    names = getattr(world, "names", None) or {}
    realms = names.get("realms") or {}
    languages = names.get("languages") or {}
    realm = str(person_fields.get("realm") or "").strip().casefold().removeprefix("realms:")
    for fid, name in realms.items():
        if realm and realm in (str(fid).casefold(), str(name).casefold()):
            language = str(languages.get(fid) or "").casefold()
            if language in by_name:
                return by_name[language]
    culture = str(person_fields.get("culture") or "").strip().casefold()
    if culture:
        match = next((row for row in gazetteer_entries if row.get("kind") == "cultures"
                      and culture in (str(row["id"]).casefold(), str(row["name"]).casefold())), None)
        if match:
            fid = str(match["id"]).split(":", 1)[-1]
            for realm_fid, lore in (getattr(world, "lore_realm_by_fid", None) or {}).items():
                language = str(languages.get(realm_fid) or "").casefold()
                if str(lore.get("culture_id")) == fid and language in by_name:
                    return by_name[language]
    return None


_NAME_CONSONANTS = "bcdfghjklmnpqrstvwxz"


def name_misfit(name: str, spec: Mapping[str, Any]) -> str | None:
    """What in a name its tongue's generator would never write, if anything.

    Only the generator's hard limits are applied -- a run of consonants as
    long as its hard cluster, a fourth vowel in a row, an apostrophe in a
    tongue that never writes one -- never its preferences, so a rare but
    possible name is not flagged.
    """
    hard = int(spec.get("hard_cluster", 4))
    for word in re.split(r"[\s-]+", str(name or "")):
        letters = "".join(ch for ch in word.lower() if ch.isalpha())
        run = next((m.group(0) for m in re.finditer(rf"[{_NAME_CONSONANTS}]+", letters) if len(m.group(0)) >= hard), None)
        if run:
            return f"“{run}” runs {len(run)} consonants together"
        vowels = re.search(r"[aeiouy]{4,}", letters)
        if vowels:
            return f"“{vowels.group(0)}” runs {len(vowels.group(0))} vowels together"
    if "'" in str(name or "") and float(spec.get("apostrophe", 0.0)) <= 0.2:
        return "it is written with an apostrophe"
    return None


def _tongue_label(key: str, spec: Mapping[str, Any]) -> str:
    return str(spec.get("label") or str(key).title())


def _sky_issues(scene: dict[str, Any], label: str, text: str, entry: dict[str, Any],
                calendar: dict[str, Any], year_days: float, tilt: float,
                day_hours: float, moonless: bool) -> list[dict[str, Any]]:
    """Daylight and moon words against the sky over the place on the day."""
    from ..calendar import date_for_day
    from .continuity_checks import excerpt, finding
    from .scene_context import _moon_word, daylight_hours
    issues: list[dict[str, Any]] = []
    day = scene["day"]
    where = f"{entry['name']} on day {int(day)}"

    def add(kind: str, message: str, match: re.Match | None = None) -> None:
        quote = match.group(0) if match else ""
        # "...but <what the world says>": the half after the quote.
        world = message.split(" but ", 1)[1] if " but " in message else ""
        subjects = [entry["name"]] if kind == "daylight" else [f"day {int(day)}"]
        issues.append(finding(scene["id"], label, kind, message, quote=quote,
                              excerpt=excerpt(text, match.start(), match.end()) if match else "",
                              world=world[:1].upper() + world[1:], subjects=subjects))

    hours = daylight_hours(calendar, year_days, tilt, day_hours, entry["lat"], day)
    never_sets = hours >= day_hours - 0.05
    never_rises = hours <= 0.05
    light = f"about {round(hours, 1)} hours of daylight"
    if (match := _MIDNIGHT_SUN.search(text)) and not never_sets:
        add("daylight", f"mentions “{match.group(0)}” but the sun sets at {where}; {light}.", match)
    if (match := _POLAR_NIGHT.search(text)) and not never_rises:
        add("daylight", f"mentions “{match.group(0)}” but the sun rises at {where}; {light}.", match)
    sun_up = _SUN_UP_WORDS.search(text)
    night_sky = _NIGHT_SKY_WORDS.search(text)
    if sun_up and never_rises:
        add("daylight", f"mentions “{sun_up.group(0)}” but the sun does not rise at {where}.", sun_up)
    elif night_sky and never_sets:
        add("daylight", f"mentions “{night_sky.group(0)}” but the sun does not set at {where}.", night_sky)
    elif scene.get("hour") is not None and not (never_sets or never_rises):
        from .scene_context import _fmt_hours
        hour = float(scene["hour"])
        noon = day_hours / 2.0
        sunrise, sunset = noon - hours / 2.0, noon + hours / 2.0
        times = f"the sun rises at {_fmt_hours(sunrise)} and sets at {_fmt_hours(sunset)}"
        opens = f"the scene opens at {_fmt_hours(hour)}"
        if sun_up and (hour < sunrise - TWILIGHT_MARGIN_HOURS or hour > sunset + TWILIGHT_MARGIN_HOURS):
            add("daylight", f"mentions “{sun_up.group(0)}” but {opens} and at {entry['name']} {times}.", sun_up)
        elif night_sky and sunrise + TWILIGHT_MARGIN_HOURS < hour < sunset - TWILIGHT_MARGIN_HOURS:
            add("daylight", f"mentions “{night_sky.group(0)}” but {opens} and at {entry['name']} {times}.", night_sky)

    if moonless:
        if (match := _ANY_MOON_WORDS.search(text)):
            add("moon", f"mentions “{match.group(0)}” but this world has no moon.", match)
        return issues
    phase = date_for_day(calendar, day - 1).get("moon_phase")
    if phase is None:
        return issues
    moon = _moon_word(phase)
    if (match := _this_night(_FULL_MOON_WORDS, text)) and abs(phase - 0.5) > 0.22:
        add("moon", f"mentions “{match.group(0)}” but on day {int(day)} the moon is {moon}.", match)
    if (match := _this_night(_MOONLESS_WORDS, text)) and abs(phase - 0.5) < 0.22:
        add("moon", f"mentions “{match.group(0)}” but on day {int(day)} the moon is {moon}.", match)
    elif (match := _MOONLIGHT_WORDS.search(text)) and moon == "new":
        add("moon", f"mentions “{match.group(0)}” but on day {int(day)} the moon is new.", match)
    return issues


def scene_checks(world_dir: str, markdown: str, scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Scenes against the world: order, travel, season, sky and births.

    Each check needs its own details: order and travel a day (and a place
    for travel), climate and sky a place and a day, births a year. A
    suggestion never blocks anything. Climate words are checked against the
    place's seasonal temperature and rain share for the scene's season;
    daylight and moon words against the sky the scene card describes for
    that place and day; and a scene dated before its viewpoint character's
    (or a linked character's) stated birth year is flagged, as is one that
    already uses a name the Chronicle gives a place only in a later year.
    """
    from .. import gazetteer as gz
    from ..calendar import date_for_day, is_moonless
    from .scenes import split_scenes
    from .continuity_checks import excerpt, finding, route_between
    from .prose_claims import season_issues
    issues: list[dict[str, Any]] = []
    located = [row for row in scenes if row.get("location_id") or row.get("day") is not None
               or row.get("year") is not None or row.get("pov")]
    if not located and "[[" not in markdown:
        return issues
    try:
        index = gz.build_gazetteer_index(world_dir)
    except Exception:  # noqa: BLE001 - a fixture world may have no index
        index = {"entries": []}
    by_id = {row["id"]: row for row in index["entries"]}
    world = gz._World(world_dir)
    calendar = world.calendar or {}
    year_days = gz._num((calendar.get("year") or {}).get("days")) or 365.0
    segments = {segment["id"]: segment["text"] for segment in split_scenes(markdown)}
    planet = world.summary.get("planet") or {}
    tilt = gz._num(planet.get("axial_tilt_deg")) or gz._num(world.config.get("axial_tilt_deg")) or 23.4
    day_hours = gz._num(planet.get("day_length_hours")) or gz._num(world.config.get("day_length_hours")) or 24.0
    # The calendar's own test, so a world these checks call moonless is one
    # whose calendar keeps no months.
    moonless = is_moonless(world.config.get("moon_mass_lunar"))
    try:
        people = _characters_by_name(world_dir)
    except Exception:  # noqa: BLE001 - character pages are optional
        people = {}
    named: set[str] = set()  # each character's name is judged once per chapter
    specs: dict[str, Any] = {}
    if people:
        try:
            from .. import names as naming_families
            from ..tongues import specs_from_world_dir
            specs = {**naming_families.FAMILIES, **specs_from_world_dir(world_dir)}
        except Exception:  # noqa: BLE001 - a world without naming data is not an error
            specs = {}
    try:
        endings = _endings(world_dir)
    except Exception:  # noqa: BLE001 - a world without a chronicle ends nothing
        endings = {}
    try:
        renamings = _renamings(world_dir)
    except Exception:  # noqa: BLE001 - nor renames anything
        renamings = []
    previous = None
    for scene in scenes:
        label = f"Scene {scene.get('index', 0) + 1}" + (f" · {scene['title']}" if scene.get("title") else "")
        day = scene.get("day")
        entry = by_id.get(str(scene.get("location_id") or ""))
        if day is not None and previous and previous.get("day") is not None:
            same_year = (scene.get("year") or 0) == (previous.get("year") or 0)
            if same_year and day < previous["day"]:
                issues.append(finding(
                    scene["id"], label, "order",
                    f"day {int(day)} comes before the previous scene's day {int(previous['day'])}.",
                    world=f"The scene before it is set on day {int(previous['day'])}."))
            elif previous.get("entry") is not None and entry is not None and entry["id"] != previous["entry"]["id"] \
                    and entry.get("lat") is not None and previous["entry"].get("lat") is not None:
                elapsed = day - previous["day"] + ((scene.get("year") or 0) - (previous.get("year") or 0)) * year_days
                distance = gz._haversine_km(previous["entry"]["lat"], previous["entry"]["lon"],
                                            entry["lat"], entry["lon"], world.radius_km)
                needed = distance * gz.OVERLAND_DETOUR / FASTEST_OVERLAND_KM_DAY
                if elapsed >= 0 and needed > elapsed + 0.5 and distance > 20:
                    world_says = (f"{previous['entry']['name']} to {entry['name']} is about {round(distance):,} km, "
                                  f"{round(needed, 1)} days on horseback")
                    issues.append(finding(
                        scene["id"], label, "travel", f"{world_says}, but only {round(elapsed, 1)} days pass.",
                        world=f"{world_says}.",
                        subjects=[previous["entry"]["name"], entry["name"]],
                        route=route_between(previous["entry"], entry),
                        add_days=math.ceil(needed - elapsed)))
        if day is not None and entry is not None and entry.get("lat") is not None:
            text = segments.get(scene["id"], "")
            season = (date_for_day(calendar, day - 1) if calendar else {}).get("season")
            key = {"spring": "spring", "summer": "midsummer", "autumn": "autumn", "winter": "midwinter"}.get(season)
            seasonal = world.seasonal(entry["lat"], entry["lon"]) if key else {}
            values = seasonal.get(key) or {}
            temperature = values.get("temperature_c")
            share = values.get("rain_share")
            # The season as the locals name it: the calendar's is the north's.
            local = _LOCAL_SEASON.get(season, season) if entry["lat"] < 0 else season
            if temperature is not None:
                averages = f"{entry['name']} averages {round(temperature)} °C in {local}."
                cold = _COLD_WORDS.search(text)
                # Snow on far peaks and a hot kitchen are both right in any
                # season, so a weather word is a low-confidence reading.
                if cold and temperature >= 10:
                    issues.append(finding(
                        scene["id"], label, "climate", f"mentions “{cold.group(0)}” but {averages}",
                        quote=cold.group(0), excerpt=excerpt(text, cold.start(), cold.end()),
                        world=averages, confidence="low", subjects=[entry["name"]]))
                heat = _HEAT_WORDS.search(text)
                if heat and temperature <= 5:
                    issues.append(finding(
                        scene["id"], label, "climate", f"mentions “{heat.group(0)}” but {averages}",
                        quote=heat.group(0), excerpt=excerpt(text, heat.start(), heat.end()),
                        world=averages, confidence="low", subjects=[entry["name"]]))
            if share is not None and share <= 0.1:
                wet = _WET_WORDS.search(text)
                if wet:
                    issues.append(finding(
                        scene["id"], label, "climate", f"mentions “{wet.group(0)}” in {entry['name']}'s dry season.",
                        quote=wet.group(0), excerpt=excerpt(text, wet.start(), wet.end()),
                        world=f"It is {entry['name']}'s dry season.", confidence="low",
                        subjects=[entry["name"]]))
            if local:
                issues.extend(season_issues(scene, label, text, entry, local, temperature, day))
        if day is not None and entry is not None and entry.get("lat") is not None and calendar:
            issues.extend(_sky_issues(scene, label, segments.get(scene["id"], ""), entry,
                                      calendar, year_days, tilt, day_hours, moonless))
        if people:
            names = [str(scene.get("pov") or "")]
            names += [match.group(2).split("#")[0].split("/")[-1]
                      for match in _WIKILINK_RE.finditer(segments.get(scene["id"], "")) if not match.group(1)]
            seen: set[str] = set()
            for name in names:
                person = people.get(name.strip().removesuffix(".md").casefold())
                if person is None or person["name"] in seen:
                    continue
                seen.add(person["name"])
                if person["name"] not in named:
                    named.add(person["name"])
                    key = tongue_of(person["fields"], specs, world, index["entries"]) if specs else None
                    misfit = name_misfit(person["name"], specs[key]) if key else None
                    if misfit:
                        tongue = _tongue_label(key, specs[key])
                        issues.append(finding(
                            scene["id"], label, "name",
                            f"names {person['name']}, but {misfit}, which the {tongue} tongue never does.",
                            quote=person["name"], world=f"The {tongue} tongue never writes a name so.",
                            confidence="low", subjects=[person["name"]]))
                if scene.get("year") is not None and person.get("died") is not None \
                        and scene["year"] > person["died"]:
                    who = (f"its viewpoint character, {person['name']}, " if name == names[0]
                           else f"it links {person['name']}, who ")
                    issues.append(finding(
                        scene["id"], label, "death",
                        f"is set in year {int(scene['year'])} but {who}died in year {person['died']}.",
                        quote=person["name"], world=f"{person['name']} died in year {person['died']}.",
                        subjects=[person["name"]]))
                if scene.get("year") is None or person["born"] is None:
                    continue
                if scene["year"] < person["born"]:
                    who = (f"its viewpoint character, {person['name']}, is" if name == names[0]
                           else f"it links {person['name']}, who is")
                    issues.append(finding(
                        scene["id"], label, "birth",
                        f"is set in year {int(scene['year'])} but {who} not born until year {person['born']}.",
                        quote=person["name"], world=f"{person['name']} is born in year {person['born']}.",
                        subjects=[person["name"]]))
        if scene.get("year") is not None and endings:
            # A place the Chronicle says was destroyed, as the scene's own
            # place or a place it links, after the year it was destroyed.
            places = ([entry["name"]] if entry else []) + [
                match.group(2).split("#")[0].split("/")[-1].removesuffix(".md")
                for match in _WIKILINK_RE.finditer(segments.get(scene["id"], "")) if not match.group(1)]
            for place in dict.fromkeys(name.strip() for name in places if name.strip()):
                ended = endings.get(place.casefold())
                if ended and scene["year"] > ended["year"]:
                    issues.append(finding(
                        scene["id"], label, "gone",
                        f"is set in year {int(scene['year'])} at or about {place}, which "
                        f"{ended['title']} ended in year {ended['year']}.",
                        quote=place, world=f"{ended['title']} ended {place} in year {ended['year']}.",
                        subjects=[place]))
        if scene.get("year") is not None and renamings:
            # A name the Chronicle gives a place in a later year, already
            # used here (whole word, as written).
            text = segments.get(scene["id"], "")
            for renaming in renamings:
                said = re.search(rf"(?<!\w){re.escape(renaming['to'])}(?!\w)", text)
                if scene["year"] < renaming["year"] and said:
                    issues.append(finding(
                        scene["id"], label, "later-name",
                        f"is set in year {int(scene['year'])} but says {renaming['to']}, a name "
                        f"{renaming['from']} took only in year {renaming['year']} ({renaming['title']}).",
                        quote=said.group(0), excerpt=excerpt(text, said.start(), said.end()),
                        world=f"{renaming['from']} took the name {renaming['to']} in year {renaming['year']}.",
                        subjects=[renaming["to"]], claims=(renaming["from"], "name", "called")))
        previous = {"day": day, "year": scene.get("year"), "entry": entry} if (day is not None or entry is not None) else previous
    return issues


def _renamings(world_dir: str) -> list[dict[str, Any]]:
    """Names the canon Chronicle changes (an event's ``renames``), each with its year.

    A name given more than once counts from the first year it was given."""
    from ..historical_maps import load_historical_map
    first: dict[str, dict[str, Any]] = {}
    for era in load_historical_map(world_dir, branch="canon").get("eras") or []:
        for event in era.get("events") or []:
            year = event.get("year") if isinstance(event.get("year"), int) else era.get("start_year")
            if not isinstance(year, int) or event.get("canon_status") == "generated_proposal":
                continue
            for row in event.get("renames") or []:
                key = str(row.get("to") or "").strip().casefold()
                if key and (key not in first or year < first[key]["year"]):
                    first[key] = {"from": row["from"], "to": row["to"], "year": year,
                                  "title": str(event.get("title") or "an event")}
    return list(first.values())


def _endings(world_dir: str) -> dict[str, dict[str, Any]]:
    """Places the canon Chronicle ends (an event's ``ends``), by folded name, with the year."""
    from ..historical_maps import load_historical_map
    out: dict[str, dict[str, Any]] = {}
    for era in load_historical_map(world_dir, branch="canon").get("eras") or []:
        for event in era.get("events") or []:
            year = event.get("year") if isinstance(event.get("year"), int) else era.get("start_year")
            if not isinstance(year, int) or event.get("canon_status") == "generated_proposal":
                continue
            for name in event.get("ends") or []:
                key = str(name).strip().casefold()
                if key and (key not in out or year < out[key]["year"]):
                    out[key] = {"year": year, "title": str(event.get("title") or "an event")}
    return out


def _finding_actions(issue: dict[str, Any], chapter: str) -> list[dict[str, Any]]:
    """What the panel offers for a finding; nothing here edits the prose."""
    actions: list[dict[str, Any]] = []
    if isinstance(issue.get("scene_index"), int):
        actions.append({"kind": "jump"})
    route = issue.pop("route", None)
    if route:
        actions.append({"kind": "route", **route})
    days = issue.pop("add_days", None)
    if days:
        actions.append({"kind": "add_days", "chapter": chapter, "scene": issue.get("scene"), "days": days})
    actions.append({"kind": "accept"})
    return actions


def continuity_report(world_dir: str, book: Any) -> dict[str, Any]:
    """Check references, scenes and prose against the world; report targets.

    Per chapter: wiki links with no page (with the nearest page names), the
    scene-card checks of :func:`scene_checks`, the prose checks of
    ``continuity_checks`` and ``prose_claims``, and the names the world has
    renamed (``impact.py``). Every finding has one shape (see
    ``continuity_checks.finding``) with an ``id``, its chapter and scene, and
    the ``actions`` the panel offers.

    A finding the author's canon settles (``canon.py``: the Continuity Log and
    lore_overrides.json) is listed under ``settled`` with the line that
    settled it, one the author accepted under ``accepted``; neither is in
    ``scene_issues``, and both are counted, so nothing leaves silently.
    """
    from .scenes import scene_rows, split_scenes
    from . import continuity_checks as prose
    from . import prose_claims as claims
    from .canon import Canon, finding_id, load_accepted, load_canon
    from .impact import renamed
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    targets = list_link_targets(world_dir)["targets"]
    by_title = {str(row["title"]).casefold(): row for row in targets}
    by_path = {str(row["path"]).casefold().removesuffix(".md"): row for row in targets}
    texts: dict[str, str] = {}
    for row in manifest["chapters"]:
        try:
            texts[row["file"]] = _read_text(os.path.join(book_dir, row["file"] + ".md"))
        except OSError:
            texts[row["file"]] = ""
    try:
        from .. import gazetteer as gz
        entries = gz.build_gazetteer_index(world_dir)["entries"]
        world = gz._World(world_dir)
        radius_km = world.radius_km
        calendar = world.calendar or {}
        month_days = gz._num((calendar.get("month") or {}).get("synodic_days")) or 30.0
        year_days = (gz._num((calendar.get("year") or {}).get("days"))
                     or gz._num(world.config.get("year_length_days")) or 365.0)
        width = gz._num(world.config.get("width")) or 0
        cell_km = 2 * math.pi * radius_km / width if width else 0.0
        shared = prose.book_context(world_dir, list(texts.values()), entries,
                                    [row["title"] for row in targets])
    except Exception:  # noqa: BLE001 - a world without an index still gets its link checks
        entries, shared, radius_km, month_days, year_days, cell_km = [], None, 6371.0, 30.0, 365.0, 0.0
    try:
        facts = claims.PlaceFacts(world_dir, entries) if entries else None
    except Exception:  # noqa: BLE001 - nor does one whose places cannot be read lose the rest
        facts = None
    try:
        canon = load_canon(world_dir)
    except Exception:  # noqa: BLE001 - an unreadable log settles nothing
        canon = Canon()
    accepted = load_accepted(world_dir, book)
    try:
        pairs = renamed(world_dir)
    except Exception:  # noqa: BLE001 - nor does a world without a registry rename anything
        pairs = []
    current_names = {str(entry.get("name") or "").casefold() for entry in entries}
    chapters = []
    misfits: set[str] = set()
    totals = {"unresolved_links": 0, "below_target": 0, "scene_issues": 0,
              "low_confidence": 0, "settled": 0, "accepted": 0}
    last_place = None
    last_dated = None
    for row in manifest["chapters"]:
        text = texts[row["file"]]
        unresolved = []
        seen_links: set[str] = set()
        for match in _WIKILINK_RE.finditer(text):
            if match.group(1):
                target = match.group(2).strip()
                if not is_figure_path(target) or not os.path.isfile(os.path.join(world_dir, target)):
                    unresolved.append({"target": target, "kind": "figure"})
                continue
            target = match.group(2).split("#")[0].strip()
            lower = target.casefold().removesuffix(".md")
            stem = lower.rsplit("/", 1)[-1]
            resolved = (by_path.get(f"codex/{lower}") or by_path.get(f"codex/_generated/{lower}")
                        or by_path.get(lower) or by_title.get(stem))
            if resolved is None and target.casefold() not in seen_links:
                seen_links.add(target.casefold())
                unresolved.append({"target": target, "kind": "link",
                                   "suggestions": prose.nearest_titles(
                                       stem, (page["title"] for page in targets))})
        words = count_words(text)
        below = bool(row["target_words"]) and words < row["target_words"]
        scenes = scene_rows(text, row.get("scenes"))
        try:
            issues = scene_checks(world_dir, text, scenes)
        except Exception:  # noqa: BLE001 - checks are suggestions, never a blocker
            issues = []
        # A name that does not fit its tongue is said once for the book,
        # at the first scene that names the character.
        issues = [issue for issue in issues if issue["kind"] != "name" or issue["message"] not in misfits]
        misfits.update(issue["message"] for issue in issues if issue["kind"] == "name")
        segments = split_scenes(text)
        labels = {scene["id"]: f"Scene {scene.get('index', 0) + 1}"
                  + (f" · {scene['title']}" if scene.get("title") else "") for scene in scenes}
        if shared is not None:
            try:
                issues += prose.spelling_issues(segments, labels, shared["names"],
                                                shared["vocabulary"], shared["counts"])
                journeys, last_place = prose.journey_issues(
                    scenes, segments, labels, entries, radius_km, month_days, last_place)
                issues += journeys
            except Exception:  # noqa: BLE001 - checks are suggestions, never a blocker
                pass
        try:
            years, last_dated = claims.year_change_issues(
                scenes, segments, labels, row["title"], last_dated, year_days)
            issues += years
            if facts is not None:
                issues += claims.distance_claim_issues(scenes, segments, labels, entries, radius_km, cell_km)
                issues += claims.realm_issues(scenes, segments, labels, facts)
                issues += claims.kind_issues(scenes, segments, labels, facts,
                                             shared["vocabulary"] if shared else ())
            issues += claims.renamed_issues(segments, labels, pairs, current_names)
        except Exception:  # noqa: BLE001 - checks are suggestions, never a blocker
            pass
        position = {scene["id"]: scene.get("index", 0) for scene in scenes}
        open_issues, settled, kept_out = [], [], []
        for issue in sorted(issues, key=lambda item: position.get(item.get("scene"), 0)):
            issue["scene_index"] = position.get(issue.get("scene"))
            issue["chapter"] = row["file"]
            if issue["kind"] == "order" and row["title"] not in issue.get("subjects", []):
                issue.setdefault("subjects", []).append(row["title"])
            issue["id"] = finding_id(issue, row["file"])
            issue["actions"] = _finding_actions(issue, row["file"])
            if issue["id"] in accepted:
                kept_out.append(issue)
                continue
            settled_by = canon.settles(issue)
            if settled_by:
                issue["settled"] = settled_by
                settled.append(issue)
                continue
            open_issues.append(issue)
        totals["unresolved_links"] += len(unresolved)
        totals["below_target"] += int(below)
        totals["scene_issues"] += len(open_issues)
        totals["low_confidence"] += sum(1 for issue in open_issues if issue["confidence"] == "low")
        totals["settled"] += len(settled)
        totals["accepted"] += len(kept_out)
        chapters.append({
            "file": row["file"], "title": row["title"], "status": row["status"],
            "words": words, "target_words": row["target_words"], "below_target": below,
            "unresolved_links": unresolved, "scene_issues": open_issues,
            "settled": settled, "accepted": kept_out,
        })
    return {
        "schema_version": SCHEMA_VERSION,
        "book": os.path.basename(book_dir),
        "title": manifest["title"],
        "checked_at": int(time.time()),
        "totals": totals,
        "canon": {"log": "codex/Continuity_Log.md", "statements": len(canon)},
        "chapters": chapters,
    }

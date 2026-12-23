"""Vault pages a ``[[wiki link]]`` can reach, and the continuity report."""

from __future__ import annotations

import math
import os
import re
import time
from typing import Any, Mapping
from ..manifest import read_json
from .base import SCHEMA_VERSION
from .figures import is_figure_path
from .metrics import count_words
from .storage import _book_dir, _load_manifest, _read_text


MAX_LINK_TARGETS = 6000
#: Research shelf files a link may name besides its Markdown clippings.
_RESEARCH_FILES = frozenset((".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf"))
_KIND_LABELS = {
    "characters": "Character", "realms": "Realm", "cities": "City", "cultures": "Culture",
    "religions": "Religion", "places_of_power": "Place of power",
    "lands": "Natural region", "geography": "Geography", "novels": "Chapter", "research": "Research",
    # One page is one province, county or barony: never "Divisions".
    "divisions": "Division",
}


def list_link_targets(world_dir: str, *, strict: bool = False) -> dict[str, Any]:
    """Every vault page a `[[wiki link]]` can point at, for autocomplete.

    Walks ``codex/`` once: generated pages, author pages and manuscript
    chapters alike, skipping hidden folders (history, trash) and the
    novel template. Titles are file stems, which is how Obsidian resolves a
    bare ``[[Name]]``; ``path`` disambiguates two pages with one stem.
    """
    root = os.path.realpath(world_dir)
    codex = os.path.join(root, "codex")
    rows: list[dict[str, Any]] = []
    # A codex folder that is itself a link leads outside the world: none of
    # its pages can be linked.
    if not os.path.isdir(codex) or os.path.realpath(codex) != codex:
        return {"schema_version": SCHEMA_VERSION, "targets": rows, "truncated": False}
    manifest = read_json(os.path.join(root, "world.json"), {})
    world_name = str(manifest.get("name") or "").strip() if isinstance(manifest, Mapping) else ""

    def walk_error(error):
        if strict:
            raise error

    def walk(folder):
        """(folder, subfolders, page entries), top-down in name order, as os.walk.

        Directory entries say which names are links without asking the disk
        again. Resolving every page's path instead cost a dozen lstat calls a
        page -- 12,000 for a Quick world's codex -- and on a server answering
        other requests each one waited its turn for the interpreter lock, so
        listing these pages at world open took over a second.
        """
        try:
            with os.scandir(folder) as listing:
                entries = sorted(listing, key=lambda entry: entry.name)
        except OSError as error:
            walk_error(error)
            return
        # Linked folders are listed and not entered, as os.walk does.
        dirs = [entry for entry in entries if entry.is_dir(follow_symlinks=False)
                and not entry.name.startswith(".") and entry.name != "_template"]
        yield folder, entries
        for entry in dirs:
            yield from walk(entry.path)

    for folder, entries in walk(codex):
        relative_folder = os.path.relpath(folder, codex).replace(os.sep, "/")
        parts = [] if relative_folder == "." else relative_folder.split("/")
        if parts and parts[0] == "_generated":
            parts = parts[1:]
        kind = parts[0] if parts else ""
        # A book's research shelf (research.py): its pictures and PDFs are
        # linked by title as its clippings are.
        research = len(parts) == 3 and parts[0] == "novels" and parts[2] == "research"
        if research:
            kind = "research"
        for entry in entries:
            name = entry.name
            shelved = research and os.path.splitext(name)[1].lower() in _RESEARCH_FILES
            if not (name.lower().endswith(".md") or shelved) or name.startswith(".") or entry.is_dir():
                continue
            full = entry.path
            if entry.is_symlink():
                # A linked page counts only where it leads inside the codex.
                full = os.path.realpath(full)
                if not full.startswith(codex + os.sep):
                    continue
            path = os.path.relpath(full, root).replace(os.sep, "/")
            row = {
                "title": os.path.splitext(name)[0],
                "path": path,
                "kind": kind,
                "label": _KIND_LABELS.get(kind, kind.replace("_", " ").title() if kind else "Page"),
            }
            if world_name and relative_folder == "_generated" and name == "Overview.md" and full == entry.path:
                row.update(display_title=world_name, kind="world", label="World")
            rows.append(row)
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


def age_in(born: Any, died: Any, year: Any) -> int | None:
    """A character's age in a year of the world, from their page's years.

    Ages count the world's own years (the numbering the born field and the
    scene's Year share), so a culture calendar's year length changes the
    days in a year, not the count. None when a year is unknown, before the
    birth, or after the death: a dead character has no age to show.
    """
    if not isinstance(born, int):
        born = born_year(born)
    if not isinstance(died, int):
        died = born_year(died)
    if born is None or year is None:
        return None
    try:
        year = int(math.floor(float(year)))
    except (TypeError, ValueError):
        return None
    if year < born or (died is not None and year > died):
        return None
    return year - born


#: The most scenes a lifelines answer carries across every book.
MAX_LIFELINE_SCENES = 4000


def lifelines(world_dir: str) -> dict[str, Any]:
    """Every character page's born and died years, and the dated scenes they are in.

    For ages beside a scene's characters, a Chronicle event's participants
    and a dossier's timeline, and the Chronicle's Lifelines view. A house
    is the page's own or its first parent's (world/family.py). A scene is
    listed when it has a Year and names a character with a page, by name or
    alias, as its point of view or among its characters.
    """
    from ..family import details, world_graph
    from .base import MANIFEST_NAME
    from .characters import list_characters
    from .scenes import scene_rows
    from .storage import _novels_root
    pages = list_characters(world_dir)
    graph = world_graph(world_dir, pages)
    kin = graph["people"]
    people, lookup = [], {}
    for page in pages:
        fields = page.get("fields") or {}
        links = []
        for field in ("parents", "children", "spouses", "siblings"):
            for key in graph[field].get(page["id"], ()):
                link = details(graph, page["id"], field, key)
                if link.get("status"):
                    links.append({"name": kin[key]["name"], "role": field, "status": link["status"],
                                  "secret": bool(link.get("secret"))})
        people.append({"id": page["id"], "name": page["name"], "aliases": page.get("aliases") or [],
                       "family": links,
                       "house": str((kin.get(page["id"]) or {}).get("house") or fields.get("house") or ""),
                       "born": born_year(fields.get("born")), "died": born_year(fields.get("died"))})
        for name in [page["id"], page["name"], *(page.get("aliases") or [])]:
            lookup.setdefault(str(name).strip().casefold(), page["id"])
    scenes: list[dict[str, Any]] = []
    root = _novels_root(world_dir)
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        book_dir = os.path.join(root, name)
        if name.startswith((".", "_")) or not os.path.isfile(os.path.join(book_dir, MANIFEST_NAME)):
            continue
        try:
            manifest = _load_manifest(book_dir)
        except (OSError, ValueError, KeyError):
            continue
        for number, chapter in enumerate(manifest.get("chapters") or [], 1):
            try:
                text = _read_text(os.path.join(book_dir, chapter["file"] + ".md"))
            except OSError:
                text = ""
            for scene in scene_rows(text, chapter.get("scenes")):
                if scene.get("year") is None or len(scenes) >= MAX_LIFELINE_SCENES:
                    continue
                names = [str(scene.get("pov") or "").strip(), *(str(n).strip() for n in scene.get("characters") or [])]
                ids = list(dict.fromkeys(lookup[n.casefold()] for n in names if n and n.casefold() in lookup))
                if ids:
                    scenes.append({"book": name, "book_title": manifest.get("title") or name,
                                   "chapter": chapter["file"], "chapter_number": number,
                                   "chapter_title": chapter.get("title") or chapter["file"],
                                   "scene": scene.get("id"), "title": scene.get("title") or "",
                                   "year": int(math.floor(float(scene["year"]))), "people": ids})
    return {"people": people, "scenes": scenes}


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
                day_hours: float, moonless: bool, illumination: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Daylight and moon words against the sky over the place on the day."""
    from ..calendar import date_for_day
    from .continuity_checks import excerpt, finding
    from .scene_context import _moon_word, daylight_hours, fixed_daylight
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

    fixed = (fixed_daylight(illumination or {}, entry["lat"], entry["lon"], day_hours)
             if entry.get("lon") is not None else None)
    if fixed:
        for match in re.finditer(r"\b(?:sunrise|sunset|sun rises|sun sets|dawn breaks|night falls)\b", text, re.I):
            add("daylight", f"mentions “{match.group(0)}” but the star stays fixed at {where}; there is no daily sunrise or sunset.", match)
        sun_up = _SUN_UP_WORDS.search(text)
        night_sky = _NIGHT_SKY_WORDS.search(text)
        if sun_up and fixed["regime"] == "dark":
            add("daylight", f"mentions “{sun_up.group(0)}” but {where} has permanent darkness.", sun_up)
        if night_sky and fixed["regime"] == "lit":
            add("daylight", f"mentions “{night_sky.group(0)}” but {where} has permanent daylight.", night_sky)
    elif (illumination or {}).get("illumination_mode") != "fixed":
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
        elif (scene.get("hour") is not None and not (never_sets or never_rises)
              and not ((calendar.get("day") or {}).get("per_turn"))):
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


def _festival_issues(world_dir: str, scene: dict[str, Any], label: str, entry: dict[str, Any],
                     day: float, readings: dict) -> list[dict[str, Any]]:
    """A scene set on a festival day of the calendar kept nearest its place:
    a note for the author (the day may be meant), not a mistake."""
    from ..calendar_designer import list_calendars, LocalDateReader
    from .continuity_checks import finding
    if "festival_calendars" not in readings:
        try:
            readings["festival_calendars"] = list_calendars(world_dir)["calendars"]
        except (OSError, ValueError, LookupError):
            readings["festival_calendars"] = []
    if not readings["festival_calendars"]:
        return []
    if "festival_date_reader" not in readings:
        readings["festival_date_reader"] = LocalDateReader(world_dir, readings["festival_calendars"])
    dates = readings.setdefault("festival_dates", {})
    key = (entry["lat"], entry.get("lon"), day)
    if key not in dates:
        dates[key] = readings["festival_date_reader"](entry["lat"], entry.get("lon"), day - 1)
    named = dates[key]
    if not named or not named["festivals"]:
        return []
    feasts = ", ".join(named["festivals"])
    world = f"In the {named['culture'] or 'local'} calendar, day {int(day)} is {named['text']}: {feasts}."
    return [finding(scene["id"], label, "festival", f"is set on a festival day at {entry['name']}. {world}",
                    world=world, confidence="low", subjects=[entry["name"], f"day {int(day)}"])]


def scene_checks(world_dir: str, markdown: str, scenes: list[dict[str, Any]], *,
                 family: str | None = None, readings: dict | None = None) -> list[dict[str, Any]]:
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
    from ..calendar import date_for_day, hours_in_day, is_moonless
    from .scenes import split_scenes
    from .scene_context import illumination_for_world
    from .continuity_checks import excerpt, finding, route_between
    from .prose_claims import season_issues
    issues: list[dict[str, Any]] = []
    located = [row for row in scenes if row.get("location_id") or row.get("day") is not None
               or row.get("year") is not None or row.get("pov")]
    if not located and "[[" not in markdown:
        return issues
    readings = {} if readings is None else readings
    try:
        index = readings.get("index") or gz.build_gazetteer_index(world_dir)
    except Exception:  # noqa: BLE001 - a fixture world may have no index
        index = {"entries": []}
    held_index = readings.get("scene_index")
    if held_index is None or held_index[0] is not index:
        held_index = (index, {row["id"]: row for row in index["entries"]})
        readings["scene_index"] = held_index
    by_id = held_index[1]
    world = readings.get("world") or gz._World(world_dir)
    calendar = world.calendar or {}
    year_days = gz._num((calendar.get("year") or {}).get("days")) or 365.0
    segments = (readings['segments'] if 'segments' in readings else
                {segment["id"]: segment["text"] for segment in split_scenes(markdown)})
    planet = world.summary.get("planet") or {}
    tilt = gz.season_tilt(planet, world.config)  # 0-90: a turned-over planet's seasons
    day_hours = gz._num(planet.get("day_length_hours")) or gz._num(world.config.get("day_length_hours")) or 24.0
    # A scene's hour is an hour of the calendar's day; the light is the turn's.
    turn_hours = day_hours
    day_hours = hours_in_day(calendar, turn_hours)
    # The calendar's own test, so a world these checks call moonless is one
    # whose calendar keeps no months.
    moonless = is_moonless(world.config.get("moon_mass_lunar"))
    held_light = readings.get("scene_illumination")
    if held_light is None or held_light[0] is not world:
        held_light = (world, illumination_for_world(world))
        readings["scene_illumination"] = held_light
    illumination = held_light[1]
    fixed_light = illumination.get("illumination_mode") == "fixed"
    try:
        people = readings["people"] if "people" in readings else _characters_by_name(world_dir)
    except Exception:  # noqa: BLE001 - character pages are optional
        people = {}
    named: set[str] = set()  # each character's name is judged once per chapter
    specs: dict[str, Any] = {}
    if people and family in {None, "characters"}:
        try:
            from .. import names as naming_families
            from ..tongues import specs_from_world_dir
            specs = readings.get("specs") or {**naming_families.FAMILIES, **specs_from_world_dir(world_dir)}
        except Exception:  # noqa: BLE001 - a world without naming data is not an error
            specs = {}
    try:
        endings = readings["endings"] if "endings" in readings else _endings(world_dir)
    except Exception:  # noqa: BLE001 - a world without a chronicle ends nothing
        endings = {}
    try:
        renamings = readings["renamings"] if "renamings" in readings else _renamings(world_dir)
    except Exception:  # noqa: BLE001 - nor renames anything
        renamings = []
    # Every year a finding names is a history year, written in the world's
    # own reckoning when the author set one (world/calendar_eras.py).
    from ..calendar_eras import label as year_label, load as load_reckoning
    reckoning = load_reckoning(world_dir)

    def in_year(year: Any) -> str:
        return year_label(reckoning, int(year))

    histories = readings.setdefault('histories', {
        'canon': (endings, renamings), 'generated-history': ({}, [])})
    if family in {None, "chronology", "travel"}:
        from .journeys import RouteReader, evaluate, predecessors
        previous = readings.get("journey_previous")
        if previous is None:
            previous = predecessors([("", scenes)]).get("", {})
        reader = readings.get("route_reader") or RouteReader(world_dir, world)
        # Chronology and travel ask about the same chapter's scene cards.
        # Keep only a successful evaluation, scoped to these exact inputs;
        # a failed family must not turn the other family's failure into a hit.
        inputs = (scenes, previous, index['entries'], reader)
        held = readings.get("scene_journeys")
        if (held is None or any(a is not b for a, b in zip(held[0], inputs))
                or held[1] != (year_days, day_hours)):
            journeys = evaluate(scenes, previous, index['entries'], reader,
                                year_days=year_days, day_hours=day_hours)
            readings["scene_journeys"] = (inputs, (year_days, day_hours), journeys)
        else:
            journeys = held[2]
        issues.extend(journeys["chronology"] if family != "travel" else [])
        issues.extend(journeys["travel"] if family != "chronology" else [])
    for scene in scenes:
        label = f"Scene {scene.get('index', 0) + 1}" + (f" · {scene['title']}" if scene.get("title") else "")
        day = scene.get("day")
        entry = by_id.get(str(scene.get("location_id") or ""))
        historical_place = None
        if family in {None, "history"} and scene.get('year') is not None:
            branch = scene.get('history_branch', 'canon')
            if branch not in histories:
                histories[branch] = _history_changes(world_dir, branch=branch)
            endings, renamings = histories[branch]
            temporal = readings.get('history_states', {}).get((scene['year'], branch))
            if temporal and temporal.metadata['status'] != 'unavailable':
                place = temporal.place(scene.get('location_id', ''))
                historical_place = place
                if place and place.get('presence') == 'absent' and not endings.get(place['name'].casefold()):
                    issues.append(finding(scene['id'], label, 'gone',
                        f"is set at {place['name']} in year {in_year(scene['year'])}, when that settlement did not stand in {temporal.metadata['branch_title']}.",
                        world=temporal.metadata['note'], subjects=[place['name']]))
        if family in {None, "climate"} and day is not None and entry is not None and entry.get("lat") is not None:
            text = segments.get(scene["id"], "")
            season = (date_for_day(calendar, day - 1) if calendar else {}).get("season")
            key = {"spring": "spring", "summer": "midsummer", "autumn": "autumn", "winter": "midwinter"}.get(season)
            if key is None and fixed_light and year_days:
                # No season names the day under a still sun; the saved quarter still holds its climate.
                key = ("spring", "midsummer", "autumn", "midwinter")[int((day - 1) % year_days / year_days * 4) % 4]
            seasonal = world.seasonal(entry["lat"], entry["lon"]) if key else {}
            values = seasonal.get(key) or {}
            temperature = values.get("temperature_c")
            share = values.get("rain_share")
            # The season as the locals name it: the calendar's is the north's.
            local = None if fixed_light else (_LOCAL_SEASON.get(season, season) if entry["lat"] < 0 else season)
            if temperature is not None:
                averages = (f"{entry['name']} averages {round(temperature)} °C in the saved climate phase for day {int(day)}."
                            if fixed_light else f"{entry['name']} averages {round(temperature)} °C in {local}.")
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
                    dry = (f"{entry['name']} has low rainfall in the saved climate phase for day {int(day)}."
                           if fixed_light else f"It is {entry['name']}'s dry season.")
                    issues.append(finding(
                        scene["id"], label, "climate", (f"mentions “{wet.group(0)}” but {dry[:1].lower() + dry[1:]}" if fixed_light
                                               else f"mentions “{wet.group(0)}” in {entry['name']}'s dry season."),
                        quote=wet.group(0), excerpt=excerpt(text, wet.start(), wet.end()),
                        world=dry, confidence="low",
                        subjects=[entry["name"]]))
            if local:
                issues.extend(season_issues(scene, label, text, entry, local, temperature, day))
        if family in {None, "sky"} and day is not None and entry is not None and entry.get("lat") is not None and calendar:
            issues.extend(_sky_issues(scene, label, segments.get(scene["id"], ""), entry,
                                      calendar, year_days, tilt, turn_hours, moonless, illumination))
            issues.extend(_festival_issues(world_dir, scene, label, entry, day, readings))
        if family in {None, "characters"} and people:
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
                        f"is set in year {in_year(scene['year'])} but {who}died in year {in_year(person['died'])}.",
                        quote=person["name"], world=f"{person['name']} died in year {in_year(person['died'])}.",
                        subjects=[person["name"]]))
                if scene.get("year") is None or person["born"] is None:
                    continue
                if scene["year"] < person["born"]:
                    who = (f"its viewpoint character, {person['name']}, is" if name == names[0]
                           else f"it links {person['name']}, who is")
                    issues.append(finding(
                        scene["id"], label, "birth",
                        f"is set in year {in_year(scene['year'])} but {who} not born until year {in_year(person['born'])}.",
                        quote=person["name"], world=f"{person['name']} is born in year {in_year(person['born'])}.",
                        subjects=[person["name"]]))
        if family in {None, "history"} and scene.get("year") is not None and endings:
            # A place the Chronicle says was destroyed, as the scene's own
            # place or a place it links, after the year it was destroyed.
            places = ([entry["name"]] if entry else []) + ([historical_place['name']] if historical_place else []) + [
                match.group(2).split("#")[0].split("/")[-1].removesuffix(".md")
                for match in _WIKILINK_RE.finditer(segments.get(scene["id"], "")) if not match.group(1)]
            for place in dict.fromkeys(name.strip() for name in places if name.strip()):
                ended = endings.get(place.casefold())
                if ended and scene["year"] >= ended["year"]:
                    issues.append(finding(
                        scene["id"], label, "gone",
                        f"is set in year {in_year(scene['year'])} at or about {place}, which "
                        f"{ended['title']} ended in year {in_year(ended['year'])}.",
                        quote=place, world=f"{ended['title']} ended {place} in year {in_year(ended['year'])}.",
                        subjects=[place]))
        if family in {None, "history"} and scene.get("year") is not None and renamings:
            # A name the Chronicle gives a place in a later year, already
            # used here (whole word, as written).
            text = segments.get(scene["id"], "")
            for renaming in renamings:
                said = re.search(rf"(?<!\w){re.escape(renaming['to'])}(?!\w)", text)
                if scene["year"] < renaming["year"] and said:
                    issues.append(finding(
                        scene["id"], label, "later-name",
                        f"is set in year {in_year(scene['year'])} but says {renaming['to']}, a name "
                        f"{renaming['from']} took only in year {in_year(renaming['year'])} ({renaming['title']}).",
                        quote=said.group(0), excerpt=excerpt(text, said.start(), said.end()),
                        world=f"{renaming['from']} took the name {renaming['to']} in year {in_year(renaming['year'])}.",
                        subjects=[renaming["to"]], claims=(renaming["from"], "name", "called")))
    return issues


def _told_eras(world_dir: str, branch: str) -> tuple[str, list]:
    """A branch's eras as a finding quotes them: the history years in their
    sentences written in the world's calendar."""
    from ..historical_maps import chronicle_eras
    from ..history_years import reader_eras
    line, eras = chronicle_eras(world_dir, branch=branch)
    return line, reader_eras(world_dir, eras)


def _history_changes(world_dir: str, *, branch='canon'):
    """Read a branch once for both kinds of dated place changes."""
    chronicle = _told_eras(world_dir, branch)
    return (_endings(world_dir, branch=branch, chronicle=chronicle),
            _renamings(world_dir, branch=branch, chronicle=chronicle))


def _renamings(world_dir: str, *, branch='canon', chronicle=None) -> list[dict[str, Any]]:
    """Names the canon Chronicle changes (an event's ``renames``), each with its year.

    A name given more than once counts from the first year it was given."""
    first: dict[str, dict[str, Any]] = {}
    line, eras = chronicle if chronicle is not None else _told_eras(world_dir, branch)
    if line != branch:
        raise ValueError('This scene history branch no longer exists')
    for era in eras:
        for event in era.get("events") or []:
            year = event.get("year") if isinstance(event.get("year"), int) else era.get("start_year")
            if not isinstance(year, int) or event.get("canon_status") in ("generated_proposal", "generated_suggestion"):
                continue
            changed_names = list(event.get('renames') or []) + [
                {'from':change['previous_name'], 'to':change['name']} for change in event.get('state_changes') or []
                if change.get('action') == 'rename' and change.get('previous_name') and change.get('name')]
            for row in changed_names:
                key = str(row.get("to") or "").strip().casefold()
                if key and (key not in first or year < first[key]["year"]):
                    first[key] = {"from": row["from"], "to": row["to"], "year": year,
                                  "title": str(event.get("title") or "an event")}
    for row in _dated_names(world_dir):
        key = row["to"].casefold()
        if key not in first or row["year"] < first[key]["year"]:
            first[key] = row
    return list(first.values())


def _dated_names(world_dir: str) -> list[dict[str, Any]]:
    """Names the author dated in the Naming studio: the year a place took its name.

    The name registry carries each choice's ``since_year`` and the name it
    ``replaced`` (world/naming.py); a name dated so reads like a Chronicle
    event's rename from the replaced name to the chosen one."""
    from ..manifest import read_json
    from ..naming import REGISTRY_FILE
    registry = read_json(os.path.join(world_dir, REGISTRY_FILE), {}) or {}
    records = registry.get("records") if isinstance(registry, dict) else None
    rows = []
    for record in records or []:
        if not isinstance(record, dict) or type(record.get("since_year")) is not int:
            continue
        to = str(record.get("canonical") or "").strip()
        replaced = str(record.get("replaced") or "").strip()
        if to and replaced and to != replaced:
            rows.append({"from": replaced, "to": to, "year": record["since_year"],
                         "title": "dated in the Naming studio"})
    return rows


def _endings(world_dir: str, *, branch='canon', chronicle=None) -> dict[str, dict[str, Any]]:
    """Places the canon Chronicle ends (an event's ``ends``), by folded name, with the year."""
    out: dict[str, dict[str, Any]] = {}
    line, eras = chronicle if chronicle is not None else _told_eras(world_dir, branch)
    if line != branch:
        raise ValueError('This scene history branch no longer exists')
    for era in eras:
        for event in era.get("events") or []:
            year = event.get("year") if isinstance(event.get("year"), int) else era.get("start_year")
            if not isinstance(year, int) or event.get("canon_status") in ("generated_proposal", "generated_suggestion"):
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
    """Check independent families and report completeness and saved-input identity."""
    from ..manifest import shared_reads
    from .check_report import continuity_report as report
    # A report's readers ask for the same saved files again and again (the
    # summary five times); inside the scope each is parsed once, and the
    # summary is held between reports while it is unchanged.
    with shared_reads():
        return report(world_dir, book)

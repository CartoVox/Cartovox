"""The world's lore and pins as a linked Markdown wiki, zipped (FK-11).

The Compendium's Obsidian vault (world/codex.py) holds the world's places and
peoples; the player chronicle (world/player_chronicle.py) prints the history
for the table. This is the history and the pins as a wiki an author drops
into a vault of their own:

* ``Index.md``: the world, how its years are written, and a link to every page;
* one page per **era** of the Chronicle's canon line, every event in it with
  its year, participants and description, each with a block id so other
  pages link to the event itself;
* one page per **realm** that Living History or an accepted trade run knew,
  or that an event names: when it was founded and ended, its capital, the
  events it took part in, the trade runs it traded in, and the pins that
  hold it;
* one page per **settlement** those runs knew or an event names: founded,
  ended, its trade role, its great works and its ruin, its events and pins;
* one page per **accepted trade run** (ES-1/ES-2): its years, realms, great
  works and ruins;
* one page per **story pin** (the author's points of interest, great works
  among them) and per **map pin** (World map hotspots), with their place as
  ``location`` for the Leaflet plugin, and one page of the **history pins**,
  the facts every Living History run keeps.

Every page opens with YAML front matter (``type``, ``tags`` under
``cartovox/``, ``aliases``, numbers as numbers) as Obsidian's Properties,
Dataview and Bases read it. Links are wikilinks by path, so two pages of one
name in two folders never meet. Years are written in the world's calendar
when the author has set one (world/calendar_eras.py); the front matter keeps
the history's own numbers beside them.

File names are made safe for every system: no folder can be climbed out of
(``..``, slashes and drive letters never survive), Windows' forbidden
characters and device names are replaced, names are cut to a length every
system keeps, and two names that differ only in case are told apart. The zip
is the same bytes every time for the same world: entries sorted, dates fixed.
Headings and folder names are in the reader's interface language. Nothing is
written to the world.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import unicodedata
import zipfile
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from . import calendar_eras
from .manifest import load_manifest, read_json
from .ui_text import Text, say

#: The longest page name kept, in characters (before ``.md``); a vault on
#: Windows sits deep enough in folders that longer names reach its path limit.
MAX_NAME = 80
#: Characters Obsidian's links cannot carry in a page name, besides those no
#: file system keeps.
_UNLINKABLE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*#^\[\]]')
_SPACES = re.compile(r"\s+")
#: Fixed so the zip is the same bytes every time (the earliest a zip keeps).
ZIP_DATE = (1980, 1, 1, 0, 0, 0)
#: More than this many events on one era page are listed by title only.
MAX_EVENTS_PER_ERA = 400


def _t(lang: str, key: str, **values: Any) -> str:
    return say(Text(key, **values), lang)


# -- names -----------------------------------------------------------------

def safe_name(name: Any, fallback: str = "Untitled") -> str:
    """``name`` as a page or folder name every system keeps and every link
    reaches: no path separators or dots to climb with, no character Windows
    or Obsidian refuses, no device name, at most :data:`MAX_NAME` characters."""
    from .windows_safe import windows_safe_name
    text = unicodedata.normalize("NFC", str(name if name is not None else ""))
    text = _UNLINKABLE.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()
    # A leading dot hides a file and ``..`` climbs; neither is a page name.
    text = text.lstrip(". ").strip()
    if len(text) > MAX_NAME:
        text = text[:MAX_NAME].rstrip(" .-")
    text = windows_safe_name(text, " (page)").strip()
    if not text or set(text) <= {".", " "}:
        text = fallback
    return text


class _Names:
    """Page names within one folder, told apart however a file system
    compares them (case and Unicode form)."""

    def __init__(self) -> None:
        self._taken: Dict[str, str] = {}

    def claim(self, key: str, name: Any, fallback: str) -> str:
        base = safe_name(name, fallback)
        chosen, n = base, 2
        while chosen.casefold() in self._taken and self._taken[chosen.casefold()] != key:
            suffix = f" ({n})"
            chosen = base[:MAX_NAME - len(suffix)].rstrip(" .-") + suffix
            n += 1
        self._taken[chosen.casefold()] = key
        return chosen


def _yaml(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(round(value, 6)) if math.isfinite(value) else '""'
    text = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")
    return f'"{text}"'


def front_matter(properties: Mapping[str, Any]) -> List[str]:
    """YAML front matter: empty values left out, lists as lists, ``location``
    as ``[lat, lon]`` (the Leaflet plugin's form)."""
    lines = []
    for key, value in properties.items():
        if value is None or value == "" or value == [] or value == ():
            continue
        if key == "location":
            lat, lon = value
            lines.append(f"location: [{round(float(lat), 4)}, {round(float(lon), 4)}]")
        elif isinstance(value, (list, tuple)):
            lines.append(f"{key}:")
            lines.extend(f"  - {_yaml(item)}" for item in value)
        else:
            lines.append(f"{key}: {_yaml(value)}")
    return ["---", *lines, "---", ""] if lines else []


def _plain(value: Any, limit: int = 4000) -> str:
    """Author text as Markdown body text: one paragraph per line kept, the
    characters that would start a heading or a front matter left harmless."""
    text = str(value if value is not None else "").replace("\r\n", "\n").replace("\r", "\n")[:limit]
    lines = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("#", "---", "```", "^", ">", "|")):
            stripped = "\\" + stripped
        lines.append(stripped)
    # Each line its own paragraph, as the Chronicle shows it.
    return "\n\n".join(lines)


def _inline(value: Any, limit: int = 300) -> str:
    return _SPACES.sub(" ", _plain(value, limit)).strip()


def _block_id(*parts: Any) -> str:
    return "ev-" + hashlib.sha1("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:10]


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _int(value: Any) -> Optional[int]:
    return int(value) if _finite(value) and float(value) == int(value) else None


# -- what the world holds ----------------------------------------------------

def _chronicle(world_dir: str) -> List[Dict[str, Any]]:
    from .historical_maps import load_historical_map
    try:
        data = load_historical_map(world_dir, branch="canon")
    except (OSError, KeyError, ValueError):
        return []
    return [era for era in data.get("eras") or [] if isinstance(era, Mapping)]


def _trade_runs(world_dir: str) -> List[Dict[str, Any]]:
    folder = os.path.join(world_dir, "history", "trade")
    runs = []
    if not os.path.isdir(folder) or os.path.islink(folder):
        return runs
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.json", name) or os.path.islink(path):
            continue
        run = read_json(path, None)
        if isinstance(run, Mapping) and isinstance(run.get("params"), Mapping):
            runs.append(dict(run, run_id=str(run.get("run_id") or run.get("key") or name[:-5])))
    return runs


def _story_pins(world_dir: str) -> List[Dict[str, Any]]:
    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    rows = overrides.get("custom_pois") if isinstance(overrides, Mapping) else None
    return [row for row in rows or [] if isinstance(row, Mapping) and row.get("name")]


def _hotspots(world_dir: str) -> List[Dict[str, Any]]:
    path = os.path.join(world_dir, "world_hotspots.json")
    if not os.path.isfile(path) or os.path.islink(path):
        return []
    data = read_json(path, {}) or {}
    return [row for row in (data.get("pins") or []) if isinstance(row, Mapping) and row.get("label")]


# -- the wiki ------------------------------------------------------------------

class _Wiki:
    def __init__(self, world_dir: str, lang: str) -> None:
        from .history_pins import load_pins
        from .living_history import RUN_FILE, _realm_ids, _settlement_names
        self.lang = lang
        self.world_dir = world_dir
        self.reckoning = calendar_eras.load(world_dir)
        manifest = load_manifest(world_dir) or {}
        self.world = str(manifest.get("name") or "World")
        self.eras = _chronicle(world_dir)
        self.run = read_json(os.path.join(world_dir, RUN_FILE), None) or {}
        self.trades = _trade_runs(world_dir)
        self.story = _story_pins(world_dir)
        self.hotspots = _hotspots(world_dir)
        self.history_pins = load_pins(world_dir)["pins"]
        self.realm_ids = _realm_ids(world_dir)
        try:
            self.town_ids = _settlement_names(world_dir)
        except (OSError, KeyError, TypeError, ValueError):
            self.town_ids = {}
        # Where the world's settlements stand, for each page's location.
        self.town_at: Dict[str, Tuple[float, float]] = {}
        try:
            from .provinces import settlements
            summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
            for row in settlements(summary):
                if row.get("name") and _finite(row.get("lat")) and _finite(row.get("lon")):
                    self.town_at.setdefault(_inline(row["name"], 120), (float(row["lat"]), float(row["lon"])))
        except (OSError, KeyError, TypeError, ValueError):
            pass
        self.folders = {kind: safe_name(_t(lang, label), fallback)
                        for kind, label, fallback in (("eras", "Eras", "Eras"), ("realms", "Realms", "Realms"),
                                                      ("towns", "Settlements", "Settlements"),
                                                      ("trade", "Trade runs", "Trade runs"),
                                                      ("pins", "Pins", "Pins"))}
        self.names = {kind: _Names() for kind in self.folders}
        self.pages: Dict[str, str] = {}

    # Years -----------------------------------------------------------
    def year(self, value: Any) -> str:
        return calendar_eras.label(self.reckoning, value)

    def span(self, first: Any, last: Any) -> str:
        return calendar_eras.span_label(self.reckoning, first, last)

    def link(self, kind: str, name: str, shown: Optional[str] = None, block: Optional[str] = None) -> str:
        target = f"{self.folders[kind]}/{name}" + (f"#^{block}" if block else "")
        words = _inline(shown if shown is not None else name, 200).replace("|", "/").replace("]]", "] ]")
        return f"[[{target}|{words}]]"

    # Gathering -------------------------------------------------------
    def gather(self) -> None:
        # Realms by name (the participants events carry), with what the
        # Living History run and the trade runs know of each.
        self.realms: Dict[str, Dict[str, Any]] = {}
        self.towns: Dict[str, Dict[str, Any]] = {}

        def realm(name: Any) -> Optional[Dict[str, Any]]:
            text = _inline(name, 120)
            if not text:
                return None
            return self.realms.setdefault(text, {"name": text, "events": [], "runs": [], "pins": [],
                                                 "towns": set(), "founded": None, "ended": None,
                                                 "capital": None, "aliases": set()})

        def town(name: Any) -> Optional[Dict[str, Any]]:
            text = _inline(name, 120)
            if not text:
                return None
            return self.towns.setdefault(text, {"name": text, "events": [], "runs": [], "pins": [],
                                                "works": [], "ruins": [], "roles": [], "founded": None,
                                                "ended": None, "at": None, "realms": set()})

        for row in self.run.get("realms") or []:
            if not isinstance(row, Mapping):
                continue
            entry = realm(row.get("name"))
            if entry is None:
                continue
            entry["founded"] = _int(row.get("founded"))
            entry["ended"] = _int(row.get("ended"))
            capital = row.get("capital_at_start") or {}
            if isinstance(capital, Mapping) and capital.get("name"):
                entry["capital"] = _inline(capital["name"], 120)
                place = town(capital["name"])
                place["realms"].add(entry["name"])
                if _finite(capital.get("lat")) and _finite(capital.get("lon")):
                    place["at"] = (float(capital["lat"]), float(capital["lon"]))
                entry["towns"].add(place["name"])
        for name in self.realm_ids.values():
            realm(name)

        town_by_id: Dict[str, str] = {str(k): v for k, v in self.town_ids.items()}
        for index, run in enumerate(self.trades):
            run["label"] = run.get("label") or ""
            names = {}
            for row in run.get("realms") or (run.get("final") or {}).get("realms") or []:
                if isinstance(row, Mapping) and row.get("name"):
                    entry = realm(row["name"])
                    names[str(row.get("id"))] = entry["name"]
                    entry["runs"].append(index)
                    if row.get("founded") is not None and entry["founded"] is None:
                        entry["founded"] = _int(row.get("founded"))
            run["realm_names"] = sorted(set(names.values()), key=str.casefold)
            for row in (run.get("final") or {}).get("towns") or []:
                if not isinstance(row, Mapping) or not row.get("name"):
                    continue
                place = town(row["name"])
                town_by_id.setdefault(str(row.get("id")), place["name"])
                place["runs"].append(index)
                if row.get("role"):
                    place["roles"].append((index, str(row["role"])))
                if place["founded"] is None:
                    place["founded"] = _int(row.get("founded"))
                if row.get("ended") is not None:
                    place["ended"] = _int(row.get("ended"))
                at = row.get("at")
                if place["at"] is None and isinstance(at, list) and len(at) == 2 and all(_finite(v) for v in at):
                    place["at"] = (float(at[1]), float(at[0]))
            life = run.get("empire") or {}
            for work in life.get("works") or []:
                if isinstance(work, Mapping) and work.get("town"):
                    place = town(work["town"])
                    place["works"].append((index, work))
                    if work.get("realm_name"):
                        place["realms"].add(_inline(work["realm_name"], 120))
                        realm(work["realm_name"])["towns"].add(place["name"])
            for ruin in life.get("ruins") or []:
                # [parcel, town id, town name, year abandoned, year resettled]
                if isinstance(ruin, list) and len(ruin) >= 4 and ruin[2]:
                    town(ruin[2])["ruins"].append((index, ruin))
        self.town_by_id = town_by_id

        lore_realms = set(self.realm_ids.values())
        lore_towns = set(self.town_ids.values())
        # The Chronicle's events, filed under their eras.
        self.era_pages: List[Tuple[Mapping[str, Any], str]] = []
        for order, era in enumerate(self.eras, 1):
            title = calendar_eras.era_title(self.reckoning, era.get("title") or "") or _t(self.lang, "An era")
            name = self.names["eras"].claim(str(era.get("id") or order), f"{order:02d} {title}", f"{order:02d}")
            self.era_pages.append((era, name))
            for event in (era.get("events") or [])[:MAX_EVENTS_PER_ERA]:
                if not isinstance(event, Mapping):
                    continue
                block = _block_id(era.get("id"), event.get("id"), event.get("title"))
                stamp = (name, block, event)
                for who in event.get("participants") or []:
                    text = _inline(who, 120)
                    if text in self.realms or text in self.towns:
                        (self.realms.get(text) or self.towns.get(text))["events"].append(stamp)
                    elif text in lore_realms:
                        realm(text)["events"].append(stamp)
                    elif text in lore_towns:
                        town(text)["events"].append(stamp)
        # History pins name realms by id and settlements by id.
        for pin in self.history_pins:
            for key in ("realm", "other"):
                name = self.realm_ids.get(str(pin.get(key))) if pin.get(key) else None
                if name:
                    realm(name)["pins"].append(pin)
            if pin.get("settlement"):
                name = self.town_ids.get(str(pin["settlement"]))
                if name:
                    town(name)["pins"].append(pin)

        for key in sorted(self.realms, key=str.casefold):
            self.realms[key]["page"] = self.names["realms"].claim(key, key, "Realm")
        for key, entry in self.towns.items():
            if entry["at"] is None and key in self.town_at:
                entry["at"] = self.town_at[key]
        for key in sorted(self.towns, key=str.casefold):
            self.towns[key]["page"] = self.names["towns"].claim(key, key, "Settlement")
        self.trade_pages = []
        for index, run in enumerate(self.trades):
            params = run.get("params") or {}
            start = _int(params.get("start_year")) or 0
            end = start + (_int(params.get("span")) or 1) - 1
            label = self._trade_label(run) or _t(self.lang, "Trade run {years}", years=self.span(start, end))
            self.trade_pages.append(self.names["trade"].claim(run["run_id"], label, f"Trade {index + 1}"))
        self.story_pages = [self.names["pins"].claim("story:" + str(pin.get("id") or i), pin.get("name"), f"Pin {i + 1}")
                            for i, pin in enumerate(self.story)]
        self.hotspot_pages = [self.names["pins"].claim("map:" + str(pin.get("id") or i), pin.get("label"), f"Map pin {i + 1}")
                              for i, pin in enumerate(self.hotspots)]
        self.history_page = self.names["pins"].claim("history-pins", _t(self.lang, "History pins"), "History pins")

    def _trade_label(self, run: Mapping[str, Any]) -> str:
        wanted = "trade_" + str(run.get("run_id"))
        for era in self.eras:
            for event in era.get("events") or []:
                if isinstance(event, Mapping) and event.get("id") == wanted:
                    return _inline(event.get("title"), 120)
        return ""

    def realm_link(self, name: str) -> str:
        entry = self.realms.get(_inline(name, 120))
        return self.link("realms", entry["page"], entry["name"]) if entry else _inline(name)

    def town_link(self, name: str) -> str:
        entry = self.towns.get(_inline(name, 120))
        return self.link("towns", entry["page"], entry["name"]) if entry else _inline(name)

    def event_line(self, stamp) -> str:
        page, block, event = stamp
        when = self._event_years(event)
        title = _inline(event.get("title"), 200) or _t(self.lang, "An event")
        return f"- {when + ' · ' if when else ''}{self.link('eras', page, title, block)}"

    def _event_years(self, event: Mapping[str, Any]) -> str:
        year, end = _int(event.get("year")), _int(event.get("end_year"))
        if year is None:
            return ""
        # An event's end year is the first year it no longer holds.
        return self.span(year, end - 1) if end is not None and end - 1 > year else self.year(year)

    def pin_line(self, pin: Mapping[str, Any]) -> str:
        from .history_pins import describe
        text = describe(pin, self.realm_ids, self.town_ids)
        # The years a pin names, in the world's calendar.
        for key in ("year", "from_year", "to_year"):
            if pin.get(key) is not None:
                text = text.replace(f"year {pin[key]}", f"year {self.year(pin[key])}")
        return f"- {_inline(text, 400)}" + (f" ({_inline(pin.get('note'), 300)})" if pin.get("note") else "")

    # Pages -----------------------------------------------------------
    def put(self, folder: Optional[str], name: str, lines: Iterable[str]) -> None:
        path = f"{self.folders[folder]}/{name}.md" if folder else f"{name}.md"
        self.pages[path] = "\n".join(lines).rstrip() + "\n"

    def era_page(self, era: Mapping[str, Any], name: str) -> None:
        t = lambda key, **v: _t(self.lang, key, **v)  # noqa: E731
        start, end = _int(era.get("start_year")), _int(era.get("end_year"))
        title = calendar_eras.era_title(self.reckoning, era.get("title") or "") or t("An era")
        label = calendar_eras.era_label(self.reckoning, _inline(era.get("year_label"), 100))
        lines = front_matter({"type": "era", "tags": ["cartovox/era"], "world": self.world,
                              "years": label, "start_year": start,
                              "end_year": end - 1 if end is not None else None,
                              "source": "living_history" if str(era.get("id") or "").startswith("era_living_")
                              else ("trade" if str(era.get("id") or "").startswith("trade_") else None)})
        lines += [f"# {_inline(title, 200)}", ""]
        if label:
            lines += [f"*{label}*", ""]
        if era.get("summary"):
            lines += [_plain(era["summary"]), ""]
        events = [event for event in (era.get("events") or [])[:MAX_EVENTS_PER_ERA] if isinstance(event, Mapping)]
        lines += [f"## {t('Events')}", ""]
        if not events:
            lines += [t("No events in this era."), ""]
        for event in sorted(events, key=lambda e: (_int(e.get("year")) if _int(e.get("year")) is not None else -10**9,
                                                    str(e.get("title") or ""))):
            block = _block_id(era.get("id"), event.get("id"), event.get("title"))
            when = self._event_years(event)
            title = _inline(event.get("title"), 200) or t("An event")
            lines += [f"### {when + ' · ' if when else ''}{title}", ""]
            who = [_inline(name, 120) for name in event.get("participants") or [] if _inline(name, 120)]
            # The event's first paragraph carries its block id, which the
            # realm and settlement pages link to.
            if who:
                shown = [self.realm_link(n) if n in self.realms else self.town_link(n) if n in self.towns else n
                         for n in who]
                lines += [f"**{t('Participants')}:** {', '.join(shown)} ^{block}", ""]
            else:
                lines += [f"*{when or t('Undated')}* ^{block}", ""]
            if event.get("description"):
                lines += [_plain(event["description"]), ""]
        self.put("eras", name, lines)

    def realm_page(self, entry: Mapping[str, Any]) -> None:
        t = lambda key, **v: _t(self.lang, key, **v)  # noqa: E731
        lines = front_matter({"type": "realm", "tags": ["cartovox/realm"], "world": self.world,
                              "founded": entry["founded"], "ended": entry["ended"],
                              "founded_label": self.year(entry["founded"]) if entry["founded"] is not None else None,
                              "ended_label": self.year(entry["ended"]) if entry["ended"] is not None else None,
                              "capital": self.town_link(entry["capital"]) if entry["capital"] else None})
        lines += [f"# {entry['name']}", ""]
        facts = []
        if entry["founded"] is not None:
            facts.append(f"- **{t('Founded|year')}:** {self.year(entry['founded'])}")
        if entry["ended"] is not None:
            facts.append(f"- **{t('Ended|year')}:** {self.year(entry['ended'])}")
        if entry["capital"]:
            facts.append(f"- **{t('Capital')}:** {self.town_link(entry['capital'])}")
        lines += facts + ([""] if facts else [])
        self._events(lines, entry["events"])
        towns = sorted(entry["towns"] - ({entry["capital"]} if entry["capital"] else set()), key=str.casefold)
        if towns:
            lines += [f"## {t('Settlements')}", ""] + [f"- {self.town_link(n)}" for n in towns] + [""]
        self._runs(lines, entry["runs"])
        if entry["pins"]:
            lines += [f"## {t('History pins')}", ""] + [self.pin_line(p) for p in entry["pins"]] + [""]
        self.put("realms", entry["page"], lines)

    def town_page(self, entry: Mapping[str, Any]) -> None:
        t = lambda key, **v: _t(self.lang, key, **v)  # noqa: E731
        lines = front_matter({"type": "settlement", "tags": ["cartovox/settlement"], "world": self.world,
                              "founded": entry["founded"], "ended": entry["ended"],
                              "realms": [self.realm_link(n) for n in sorted(entry["realms"], key=str.casefold)],
                              "location": entry["at"]})
        lines += [f"# {entry['name']}", ""]
        facts = []
        if entry["founded"] is not None:
            facts.append(f"- **{t('Founded|year')}:** {self.year(entry['founded'])}")
        if entry["ended"] is not None:
            facts.append(f"- **{t('Ended|year')}:** {self.year(entry['ended'])}")
        if entry["realms"]:
            facts.append(f"- **{t('Realms')}:** " + ", ".join(self.realm_link(n) for n in sorted(entry["realms"], key=str.casefold)))
        for index, role in entry["roles"]:
            facts.append(f"- **{t('Trade role')}:** {t(_ROLES.get(role, role))} ({self.link('trade', self.trade_pages[index], self.trade_pages[index])})")
        lines += facts + ([""] if facts else [])
        if entry["works"]:
            lines += [f"## {t('Great works')}", ""]
            for index, work in entry["works"]:
                kind = t(_WORKS.get(str(work.get("kind")), str(work.get("kind") or "")))
                started, done, ended = (_int(work.get(k)) for k in ("started", "completed", "ended"))
                bits = [t("begun {year}", year=self.year(started))] if started is not None else []
                if done is not None:
                    bits.append(t("completed {year}", year=self.year(done)))
                if ended is not None:
                    bits.append(t("lost {year}", year=self.year(ended)))
                by = self.realm_link(work["realm_name"]) if work.get("realm_name") else ""
                lines.append(f"- {kind}{' · ' + by if by else ''} · {', '.join(bits)}")
            lines.append("")
        if entry["ruins"]:
            lines += [f"## {t('Ruins')}", ""]
            for index, ruin in entry["ruins"]:
                fell = _int(ruin[3])
                back = _int(ruin[4]) if len(ruin) > 4 else None
                line = f"- {t('Fell to ruin {year}', year=self.year(fell))}" if fell is not None else f"- {t('A ruin')}"
                if back is not None:
                    line += f" · {t('resettled {year}', year=self.year(back))}"
                lines.append(line)
            lines.append("")
        self._events(lines, entry["events"])
        self._runs(lines, entry["runs"])
        if entry["pins"]:
            lines += [f"## {_t(self.lang, 'History pins')}", ""] + [self.pin_line(p) for p in entry["pins"]] + [""]
        self.put("towns", entry["page"], lines)

    def _events(self, lines: List[str], stamps) -> None:
        if not stamps:
            return
        ordered = sorted(stamps, key=lambda s: (_int(s[2].get("year")) if _int(s[2].get("year")) is not None else -10**9,
                                                s[0], str(s[2].get("title") or "")))
        lines += [f"## {_t(self.lang, 'Events')}", ""] + [self.event_line(s) for s in ordered] + [""]

    def _runs(self, lines: List[str], indexes) -> None:
        runs = sorted(set(indexes))
        if runs:
            lines += [f"## {_t(self.lang, 'Trade runs')}", ""] + [
                f"- {self.link('trade', self.trade_pages[i], self.trade_pages[i])}" for i in runs] + [""]

    def trade_page(self, index: int, run: Mapping[str, Any]) -> None:
        t = lambda key, **v: _t(self.lang, key, **v)  # noqa: E731
        params = run.get("params") or {}
        start = _int(params.get("start_year")) or 0
        end = start + (_int(params.get("span")) or 1) - 1
        lines = front_matter({"type": "trade-run", "tags": ["cartovox/trade-run"], "world": self.world,
                              "run": str(run.get("run_id")), "start_year": start, "end_year": end,
                              "years": self.span(start, end), "seed": _int(run.get("run_seed"))})
        lines += [f"# {self.trade_pages[index]}", "", f"*{self.span(start, end)}*", ""]
        if run["realm_names"]:
            lines += [f"## {t('Realms')}", ""] + [f"- {self.realm_link(n)}" for n in run["realm_names"]] + [""]
        towns = sorted({name for name, e in self.towns.items() if index in e["runs"]}, key=str.casefold)
        if towns:
            lines += [f"## {t('Settlements')}", ""] + [f"- {self.town_link(n)}" for n in towns] + [""]
        works = [(name, work) for name, e in self.towns.items() for i, work in e["works"] if i == index]
        if works:
            lines += [f"## {t('Great works')}", ""]
            for name, work in sorted(works, key=lambda row: (_int(row[1].get("started")) or 0, row[0])):
                kind = t(_WORKS.get(str(work.get("kind")), str(work.get("kind") or "")))
                lines.append(f"- {kind} · {self.town_link(name)}")
            lines.append("")
        self.put("trade", self.trade_pages[index], lines)

    def story_page(self, pin: Mapping[str, Any], name: str) -> None:
        t = lambda key, **v: _t(self.lang, key, **v)  # noqa: E731
        lat, lon = pin.get("lat"), pin.get("lon")
        at = (float(lat), float(lon)) if _finite(lat) and _finite(lon) else None
        lines = front_matter({"type": "story-pin", "tags": ["cartovox/story-pin"], "world": self.world,
                              "kind": _inline(pin.get("kind"), 80), "location": at,
                              "magical": bool(pin.get("magical")) if "magical" in pin else None})
        lines += [f"# {_inline(pin.get('name'), 200)}", ""]
        if at:
            lines += [f"- **{t('Where')}:** {at[0]:.3f}, {at[1]:.3f}", ""]
        if pin.get("description"):
            lines += [_plain(pin["description"]), ""]
        self.put("pins", name, lines)

    def hotspot_page(self, pin: Mapping[str, Any], name: str) -> None:
        t = lambda key, **v: _t(self.lang, key, **v)  # noqa: E731
        at = (float(pin["lat"]), float(pin["lon"])) if _finite(pin.get("lat")) and _finite(pin.get("lon")) else None
        target = pin.get("target") or {}
        lines = front_matter({"type": "map-pin", "tags": ["cartovox/map-pin"], "world": self.world,
                              "location": at, "opens": _inline(target.get("name") or target.get("kind"), 200)})
        lines += [f"# {_inline(pin.get('label'), 200)}", ""]
        if at:
            lines += [f"- **{t('Where')}:** {at[0]:.3f}, {at[1]:.3f}"]
        if target.get("name"):
            lines += [f"- **{t('Opens')}:** {_inline(target['name'], 200)}"]
        lines.append("")
        if pin.get("note"):
            lines += [_plain(pin["note"]), ""]
        self.put("pins", name, lines)

    def history_pins_page(self) -> None:
        t = lambda key, **v: _t(self.lang, key, **v)  # noqa: E731
        lines = front_matter({"type": "history-pins", "tags": ["cartovox/history-pins"], "world": self.world})
        lines += [f"# {t('History pins')}", "", t("Facts every Living History run keeps, whatever the dice say."), ""]
        lines += [self.pin_line(p) for p in self.history_pins] or [t("No history pins yet.")]
        self.put("pins", self.history_page, lines)

    def index(self) -> None:
        t = lambda key, **v: _t(self.lang, key, **v)  # noqa: E731
        lines = front_matter({"type": "index", "tags": ["cartovox/lore-wiki"], "world": self.world,
                              "calendar": calendar_eras.describe(self.reckoning) or None})
        lines += [f"# {t('{world}: lore and pins', world=self.world)}", ""]
        if self.reckoning:
            first = self.reckoning["eras"][0]
            lines += [t("Years are written in the world calendar: history year {year} is {written}.",
                        year=first["start"], written=self.year(first["start"])), ""]
        sections = [
            ("Eras", [self.link("eras", name, calendar_eras.era_title(self.reckoning, era.get("title") or "") or name)
                      for era, name in self.era_pages]),
            ("Realms", [self.link("realms", e["page"], e["name"]) for _k, e in sorted(self.realms.items(), key=lambda kv: kv[0].casefold())]),
            ("Settlements", [self.link("towns", e["page"], e["name"]) for _k, e in sorted(self.towns.items(), key=lambda kv: kv[0].casefold())]),
            ("Trade runs", [self.link("trade", name, name) for name in self.trade_pages]),
            ("Story pins", [self.link("pins", name, name) for name in self.story_pages]),
            ("Map pins", [self.link("pins", name, name) for name in self.hotspot_pages]),
        ]
        for heading, links in sections:
            lines += [f"## {t(heading)}", ""] + ([f"- {link}" for link in links] or [t("None yet.")]) + [""]
        lines += [f"## {t('History pins')}", "", f"- {self.link('pins', self.history_page, t('History pins'))}", ""]
        self.put(None, safe_name(t("Index"), "Index"), lines)

    def build(self) -> Dict[str, str]:
        self.gather()
        self.index()
        for era, name in self.era_pages:
            self.era_page(era, name)
        for entry in self.realms.values():
            self.realm_page(entry)
        for entry in self.towns.values():
            self.town_page(entry)
        for index, run in enumerate(self.trades):
            self.trade_page(index, run)
        for pin, name in zip(self.story, self.story_pages):
            self.story_page(pin, name)
        for pin, name in zip(self.hotspots, self.hotspot_pages):
            self.hotspot_page(pin, name)
        self.history_pins_page()
        return dict(sorted(self.pages.items()))


_ROLES = {"capital": "Capital", "port": "Port", "break_of_bulk": "Transfer town", "checkpoint": "Checkpoint",
          "frontier": "Frontier town", "extraction": "Extraction town", "processing": "Processing town",
          "market_hub": "Market hub", "waystation": "Waystation"}
_WORKS = {"harbour": "Great harbour", "market": "Great market hall", "granary": "Great granary",
          "sanctuary": "Great sanctuary", "foundry": "Great foundry"}


def pages(world_dir: str, lang: str = "en") -> Dict[str, str]:
    """Every page of the wiki, path -> Markdown, in path order."""
    from .ui_text import language
    return _Wiki(world_dir, language(lang)).build()


def _check_path(path: str) -> str:
    parts = path.split("/")
    if (not 1 <= len(parts) <= 2 or any(not part or part in (".", "..") or part != part.strip()
                                         or _UNLINKABLE.search(part) for part in parts)
            or not path.endswith(".md")):
        raise ValueError(f"Unsafe wiki path {path!r}")
    return path


def wiki_zip(world_dir: str, lang: str = "en") -> bytes:
    """The wiki as a zip, the same bytes every time for the same world."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path, text in pages(world_dir, lang).items():
            info = zipfile.ZipInfo(_check_path(path), date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3
            archive.writestr(info, text.encode("utf-8"), compresslevel=9)
    return out.getvalue()

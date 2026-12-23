"""The Props Studio: in-world printables made from the saved world.

A game master hands the players a paper from the town they stand in; a
novelist prints a charter for the book's end papers. Each prop here is set on
A4 or Letter from what the world already holds, and nothing on it is made up
that the world does not say:

* **A broadsheet** for a town: its news (the campaign's living world when a
  campaign runs, the Chronicle's events at the place and its realm, the
  story hooks set there), the weather forecast where it stands
  (world/manuscript/scene_context.py, the Weather Year's own reading), its
  market's prices in the realm's coins (world/coinage.py) and the goods
  brought in from afar (the markets' supply paths), with the rumours folk
  tell.
* **A royal charter, treaty or warrant** under the ruler's name and title,
  dated in the place's own calendar (world/calendar_designer.py), signed in
  the realm's tongue's script (world/tongue_font.py) and sealed in wax
  bearing the realm's arms (world/heraldry.py). A treaty names both realms'
  coins and what one is worth in the other.
* **A wanted poster** for a character page or a bestiary creature: the
  bounty in the realm's coins, reckoned in labourers' day wages, and the
  town where they were last seen (a creature's: the town nearest the heart
  of its range).
* **A naturalist's field plate** for a bestiary creature or a species of
  the Species & varieties catalogue: a framed sketch area, its range on the
  world and the climate it keeps to, measured over that range.
* **A GM screen** of three or four panels: the calendar, a travel-time
  table between the towns around the party (world/distance_chart.py), the
  coins and a price table, weather and encounter roll tables (the author's
  own where kept, else the roll tables' suggestions for the ground) and a
  map strip; the players' face carries the world map.
* **Paper standees**: characters, creatures and realm banners on
  cut-and-fold strips, front and back with base tabs.

Pages are drawn with Pillow (as the token sheet is, world/token_sheets.py)
in the atlas's faces, or the author's own font for headings
(world/author_fonts.py). Paper, stains and the wax are seeded by the
request, so the same request prints the same prop. The world is only read.
"""
from __future__ import annotations

import io
import math
import os
import random
import re
import zlib
from functools import cached_property
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_length as fallback_text_length
from .print_text import PAPERS
from .ui_text import Text, and_list, language, say

#: What the studio makes. The first four are one sheet each.
SINGLE_SHEETS = ("broadsheet", "decree", "wanted", "field_plate", "letter", "diary", "fragment")
KINDS = SINGLE_SHEETS + ("gm_screen", "standees", "manifest")
DECREES = ("charter", "treaty", "warrant")
LOOKS = ("parchment", "woodblock", "clean")
FORMATS = {"png": "image/png", "pdf": "application/pdf"}
DPI = 200
PREVIEW_DPI = 56
MAX_NOTE = 400
#: Ink and paper of each look.
INKS = {"parchment": (52, 34, 20), "woodblock": (24, 20, 16), "clean": (30, 28, 26)}
PAPER_RGB = {"parchment": (234, 218, 180), "woodblock": (240, 233, 214), "clean": (251, 249, 244)}
ACCENT = {"parchment": (128, 34, 26), "woodblock": (120, 26, 22), "clean": (110, 36, 30)}
WAX_RGB = (146, 24, 26)
#: A broadsheet's masthead word, chosen by the town and the seed.
MASTHEADS = ("Gazette", "Courant", "Crier", "Herald", "Intelligencer", "Broadsheet")
#: Labourers' day wages a bounty is worth, by a creature's danger (1 to 5)
#: and for a person.
BOUNTY_WAGES = {1: 10, 2: 30, 3: 80, 4: 200, 5: 500}
PERSON_WAGES = 60
#: Standee sizes in millimetres (width, figure height), by size.
STANDEE_MM = {"medium": (25.0, 40.0), "large": (36.0, 52.0), "huge": (50.0, 66.0)}
TAB_MM = 16.0
#: Towns on the GM screen's travel table.
TRAVEL_TOWNS = 6
DICE = (4, 6, 8, 10, 12, 20)


class PropsError(ValueError):
    pass


# ---------------------------------------------------------------------------
# The request
# ---------------------------------------------------------------------------

def clean_request(values: Mapping[str, Any]) -> Dict[str, Any]:
    """A prop request, checked."""
    def pick(name, allowed, default):
        value = str(values.get(name) or default).strip().lower()
        if value not in allowed:
            raise PropsError(f"{name} must be one of {', '.join(allowed)}")
        return value

    def ident(name):
        value = str(values.get(name) or "").strip()[:200]
        if value and not re.fullmatch(r"[A-Za-z0-9_:.\- ]+", value):
            raise PropsError(f"{name} is not a known id")
        return value

    def flag(name, default):
        return str(values.get(name, default)).strip().lower() in ("1", "true", "yes", "on")

    kind = pick("kind", KINDS, "broadsheet")
    fmt = pick("format", tuple(FORMATS), "pdf" if kind not in SINGLE_SHEETS else "png")
    preview = flag("preview", False)
    if fmt == "png" and kind not in SINGLE_SHEETS and not preview:
        raise PropsError("A GM screen and standees print as PDF")
    try:
        seed = int(values.get("seed") or 1)
    except (TypeError, ValueError) as exc:
        raise PropsError("The seed is a whole number") from exc
    try:
        panels = int(values.get("panels") or 4)
    except (TypeError, ValueError) as exc:
        raise PropsError("A GM screen has 3 or 4 panels") from exc
    if panels not in (3, 4):
        raise PropsError("A GM screen has 3 or 4 panels")
    font = str(values.get("font") or "").strip()
    if font:
        from .author_fonts import is_author_font
        if not is_author_font(font):
            raise PropsError("Choose one of your own fonts for the headings")
    note = re.sub(r"\s+", " ", str(values.get("note") or "")).strip()[:MAX_NOTE]
    return {"kind": kind, "lang": language(values.get("lang")), "paper": pick("paper", tuple(PAPERS), "a4"), "look": pick("look", LOOKS, "parchment"),
            "format": fmt, "seed": seed % (2 ** 31), "decree": pick("decree", DECREES, "charter"),
            "place": ident("place"), "realm": ident("realm"), "other": ident("other"),
            "scope": ident("scope"), "subject": ident("subject"), "campaign": ident("campaign"), "panels": panels, "font": font,
            "script": flag("script", True), "note": note, "preview": preview,
            "characters": flag("characters", True), "creatures": flag("creatures", True),
            "banners": flag("banners", True), "met": flag("met", False)}


def download_name(request: Mapping[str, Any]) -> str:
    stem = {"broadsheet": "broadsheet", "decree": request["decree"], "wanted": "wanted-poster",
            "field_plate": "field-plate", "gm_screen": f"gm-screen-{request['panels']}-panel",
            "standees": "standees", "letter": "letter", "diary": "diary", "manifest": "ships-manifest",
            "fragment": "map-fragment"}[request["kind"]]
    return f"{stem}-{request['paper']}.{request['format']}"


# ---------------------------------------------------------------------------
# What the world holds
# ---------------------------------------------------------------------------

def _read(world_dir: str, name: str, default=None):
    from .manifest import read_json
    value = read_json(os.path.join(world_dir, name), default)
    return value if value is not None else default


def _plain(text: Any) -> str:
    """Author text as a printed line: wiki links and Markdown marks dropped."""
    value = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", str(text or ""))
    value = re.sub(r"\[\[([^\]]+)\]\]", r"\1", value)
    value = re.sub(r"[*_`#>]+", "", value)
    return re.sub(r"\s+", " ", value).strip()


def _sentences(text: str, count: int = 2) -> str:
    parts = re.split(r"(?<=[.!?])\s+", _plain(text))
    return " ".join(parts[:count]).strip()


class _World:
    """The saved world, read as each prop needs it, each part once."""

    def __init__(self, world_dir: str, campaign_id: str = ""):
        self.dir = world_dir
        self.campaign_id = campaign_id
        self.lore = _read(world_dir, "world_lore.json", {}) or {}
        self.summary = _read(world_dir, "world_summary.json", {}) or {}
        config = _read(world_dir, "world_config.json", {}) or {}
        self.seed = int(config.get("seed") or self.summary.get("seed") or 0)
        from .manifest import load_manifest
        self.name = str((load_manifest(world_dir) or {}).get("name") or self.lore.get("world_name") or "The world")
        self._script_fonts: Dict[str, Optional[bytes]] = {}

    # -- places, realms and markets ------------------------------------
    def tr(self, key: str, **values) -> str:
        return say(key if isinstance(key, Text) else Text(key, **values), getattr(self, "language", "en"))

    @cached_property
    def reckoning(self):
        """The world calendar (world/calendar_eras.py), or None when unset."""
        from .calendar_eras import load
        return load(self.dir)

    def year(self, value: Any) -> Any:
        """A history year as the world writes it; unset, the value as it is."""
        if self.reckoning is None:
            return value
        from .calendar_eras import label
        return label(self.reckoning, value)

    @cached_property
    def wraps_map(self):
        from .planar_grid import sheet_of
        sheet = sheet_of(self.dir)
        return sheet is None or sheet.wraps

    @cached_property
    def ports(self):
        trade_ports = {row.get("settlement") for row in self.lore.get("markets") or [] if row.get("port")}
        return [row for row in self.places if row.get("port") or row["id"] in trade_ports]

    @cached_property
    def facts(self):
        from .living_world import facts
        return facts(self.dir)

    @cached_property
    def places(self) -> List[Dict[str, Any]]:
        try:
            return [dict(row) for row in self.facts.places]
        except (OSError, ValueError, KeyError, LookupError):
            return []

    @cached_property
    def place_by_id(self) -> Dict[str, Dict[str, Any]]:
        return {row["id"]: row for row in self.places}

    def place(self, place_id: str) -> Optional[Dict[str, Any]]:
        place_id = str(place_id or "").replace("cities:", "")
        return self.place_by_id.get(place_id)

    @cached_property
    def realms(self) -> List[Dict[str, Any]]:
        return [row for row in self.lore.get("realms") or [] if isinstance(row, Mapping) and row.get("id")]

    def realm(self, realm_id: str) -> Optional[Dict[str, Any]]:
        return next((row for row in self.realms if str(row["id"]) == str(realm_id)), None)

    def realm_of(self, place: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
        if not place:
            return None
        name = str(place.get("realm") or "")
        return next((row for row in self.realms if str(row.get("name") or "") == name), None)

    def realm_near(self, place: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
        """The realm a town is in, or for a town outside every realm the
        realm of the nearest town that has one."""
        found = self.realm_of(place)
        if found or not place:
            return found
        held = [row for row in self.places if row.get("realm")]
        if not held:
            return None
        return self.realm_of(min(held, key=lambda row: _degrees(row["lat"], row["lon"], place["lat"], place["lon"])))

    def capital(self, realm: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
        if not realm:
            return None
        named = str(realm.get("capital") or "")
        return next((row for row in self.places if row.get("name") == named), None) or next(
            (row for row in self.places if row.get("realm") == realm.get("name")), None)

    def nearest_place(self, lat: float, lon: float) -> Optional[Dict[str, Any]]:
        if not self.places:
            return None
        return min(self.places, key=lambda row: _degrees(row["lat"], row["lon"], lat, lon))

    def market_id(self, place: Optional[Mapping[str, Any]]) -> Optional[str]:
        if not place:
            return None
        try:
            return self.facts.market_of.get(place["id"])
        except (AttributeError, OSError, ValueError, KeyError):
            return None

    @cached_property
    def arms(self) -> Dict[str, Dict[str, Any]]:
        try:
            from . import arms_images
            from .heraldry import realm_arms
            out = {}
            for row in realm_arms(self.dir, self.lore, self.summary, self.seed):
                entry = {"spec": row["spec"]}
                if row.get("image"):
                    art = arms_images.artwork(self.dir, "arms", row["image"], title=str(row.get("name") or ""))
                    if art is not None:
                        entry["png"] = art[1]
                out[str(row["id"])] = entry
            return out
        except (OSError, ValueError, KeyError, TypeError, LookupError):
            return {}

    @cached_property
    def house_arms(self) -> Dict[str, Dict[str, Any]]:
        try:
            from . import arms_images
            from .heraldry import house_arms
            out = {}
            for house in house_arms(self.dir, self.lore, self.summary, self.seed):
                entry = {"spec": house["spec"]}
                if house.get("image"):
                    art = arms_images.artwork(self.dir, "arms", house["image"], title=str(house.get("name") or ""))
                    if art is not None:
                        entry["png"] = art[1]
                for member in house.get("members") or []:
                    out.setdefault(str(member).casefold(), entry)
            return out
        except (OSError, ValueError, KeyError, TypeError, LookupError):
            return {}

    def coinage(self, realm: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
        if not realm:
            return None
        try:
            from .coinage import coinage
            return coinage(self.dir, str(realm["id"]), summary=self.summary, lore=self.lore, seed=self.seed)
        except (OSError, ValueError, KeyError, LookupError, TypeError):
            return None

    def prices(self, place: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
        """The town's market's price list: on the campaign's day, moved by
        its harvests and wars, when a campaign runs; as the world stands
        otherwise."""
        market_id = self.market_id(place)
        if not market_id:
            return None
        try:
            if self.campaign is not None:
                from .living_world import market_today
                return market_today(self.dir, self.campaign, market_id)
            from .coinage import price_list
            return price_list(self.dir, market_id)
        except (OSError, ValueError, KeyError, LookupError, TypeError):
            return None

    def market_record(self, place: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
        market_id = self.market_id(place)
        return next((row for row in self.lore.get("markets") or [] if isinstance(row, Mapping)
                     and row.get("id") == market_id), {}) if market_id else {}

    # -- tongues and their script ----------------------------------------
    @cached_property
    def realm_tongues(self) -> Dict[str, str]:
        try:
            from .name_forge import realm_tongues
            return {str(row["id"]): str(row.get("tongue") or "") for row in realm_tongues(self.dir, self.summary, self.lore)}
        except (OSError, ValueError, KeyError, TypeError, LookupError, ImportError):
            return {}

    def script_face(self, realm: Optional[Mapping[str, Any]], size_px: float, tongue: str = ""):
        """The realm's tongue's script as a face, or None."""
        tongue = tongue or self.realm_tongues.get(str((realm or {}).get("id") or ""))
        if not tongue:
            return None
        if tongue not in self._script_fonts:
            try:
                from .tongue_font import world_font
                self._script_fonts[tongue] = world_font(self.dir, tongue)[0]
            except (OSError, ValueError, KeyError, TypeError, LookupError, ImportError):
                self._script_fonts[tongue] = None
        raw = self._script_fonts[tongue]
        if not raw:
            return None
        from PIL import ImageFont
        try:
            return ImageFont.truetype(io.BytesIO(raw), max(8, int(size_px)))
        except OSError:
            return None

    # -- the campaign, the date and the weather ----------------------------
    @cached_property
    def campaign(self) -> Optional[Dict[str, Any]]:
        try:
            from .campaign import _find, load_campaigns
            data = load_campaigns(self.dir)
            wanted = self.campaign_id or str(data.get("active_id") or "")
            if not wanted and not data.get("campaigns"):
                return None
            return _find(data, wanted)
        except (OSError, ValueError, KeyError, LookupError, TypeError):
            return None

    @cached_property
    def calendar(self) -> Optional[Dict[str, Any]]:
        from .campaign import world_calendar
        return world_calendar(self.dir)

    @cached_property
    def absolute_day(self) -> float:
        """Today: the campaign clock's day of the world's years, or the
        first day of the year without a campaign."""
        clock = (self.campaign or {}).get("clock") or {}
        return float(clock.get("start_day_of_year") or 0.0) + int(clock.get("day") or 0)

    @cached_property
    def year_days(self) -> float:
        return float(((self.calendar or {}).get("year") or {}).get("days") or 365.0)

    def date(self, lat: Optional[float], lon: Optional[float]) -> Dict[str, Any]:
        """Today as the place's own culture writes it, with its feasts."""
        out = {"text": "", "festivals": [], "calendar": ""}
        if not self.calendar:
            return out
        try:
            if self.campaign is not None and self.campaign.get("calendar"):
                from .campaign import campaign_calendar
                from .calendar_designer import civil_date
                design = campaign_calendar(self.dir, self.campaign, self.calendar)
                if design is not None:
                    date = civil_date(design, self.calendar, self.absolute_day)
                    return {"text": str(date.get("long") or date.get("text") or ""),
                            "festivals": [str(name) for name in date.get("festivals") or []],
                            "calendar": str(design.get("id") or "")}
            if lat is not None and lon is not None:
                from .calendar_designer import local_date
                date = local_date(self.dir, lat, lon, self.absolute_day) or {}
                if date.get("text"):
                    year = int(self.absolute_day // self.year_days) + 1
                    return {"text": self.tr('{date}, year {year}', date=date['text'], year=year),
                            "festivals": [str(name) for name in date.get("festivals") or []],
                            "calendar": str(date.get("calendar") or "")}
            from .campaign import clock_label
            return {"text": str(clock_label(self.calendar, (self.campaign or {}).get("clock") or {})),
                    "festivals": [], "calendar": ""}
        except (OSError, ValueError, KeyError, LookupError, TypeError):
            return out

    @cached_property
    def calendars(self) -> List[Dict[str, Any]]:
        try:
            from .calendar_designer import list_calendars
            return list(list_calendars(self.dir).get("calendars") or [])
        except (OSError, ValueError, KeyError, LookupError, TypeError):
            return []

    def feasts_ahead(self, calendar_id: Optional[str], count: int = 4) -> List[Tuple[str, str]]:
        """The yearly feasts still to come this year in a culture's
        calendar, soonest first, with their dates."""
        design = next((row for row in self.calendars if row.get("id") == calendar_id), None)
        if not design:
            return []
        today = self.absolute_day % self.year_days
        rows = [row for row in design.get("festivals") or [] if row.get("recurrence") == "yearly"]
        rows.sort(key=lambda row: (float(row.get("day_of_year") or 0) - today) % self.year_days)
        return [(str(row.get("name") or ""), str(row.get("date") or "")) for row in rows
                if (float(row.get("day_of_year") or 0) - today) % self.year_days > 0.5][:count]

    def weather(self, lat: float, lon: float, ahead: int = 3) -> List[Dict[str, Any]]:
        """Today's weather where the place stands and the days after."""
        if not self.calendar:
            return []
        try:
            from .gazetteer import _World as Gazetteer
            from .living_world import storm_field
            from .manuscript.scene_context import _weather
            world = Gazetteer(self.dir)
            storms = storm_field(self.dir, int(self.absolute_day // self.year_days))
            reading = _weather(self.dir, lat, lon, self.absolute_day % self.year_days, world.radius_km, world,
                               self.year_days, ahead=max(1, ahead), storms=storms)
        except (OSError, ValueError, KeyError, LookupError, TypeError, AttributeError):
            return []
        if not reading:
            return []
        later = list(reading.pop("next", []) or [])[:ahead]
        return [reading] + later

    # -- people and creatures ----------------------------------------------
    @cached_property
    def characters(self) -> List[Dict[str, Any]]:
        try:
            from .manuscript.characters import list_characters
            return list_characters(self.dir)
        except (OSError, ValueError, KeyError):
            return []

    def character(self, character_id: str) -> Optional[Dict[str, Any]]:
        key = str(character_id or "").replace("characters:", "")
        return next((row for row in self.characters if row["id"] == key), None)

    def character_text(self, row: Mapping[str, Any]) -> str:
        try:
            with open(os.path.join(self.dir, row["path"]), encoding="utf-8") as handle:
                text = handle.read()
        except (OSError, KeyError):
            return ""
        text = re.sub(r"\A---[ \t]*\n.*?\n---[ \t]*\n?", "", text, flags=re.S)
        lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        return _plain(" ".join(lines))

    @cached_property
    def creatures(self) -> List[Dict[str, Any]]:
        try:
            from .bestiary import read
            return read(self.dir)["creatures"]
        except (OSError, ValueError, KeyError):
            return []

    def creature(self, creature_id: str) -> Optional[Dict[str, Any]]:
        key = str(creature_id or "").replace("creature:", "")
        return next((row for row in self.creatures if row["id"] == key), None)

    @cached_property
    def range_world(self):
        from .bestiary import World
        return World(self.dir)

    # -- news ----------------------------------------------------------------
    def news(self, place: Mapping[str, Any], realm: Optional[Mapping[str, Any]], count: int = 6) -> List[Dict[str, str]]:
        """What a town's paper can print, newest first: what the campaign's
        living world says it has heard, the Chronicle's events at the place,
        then the lore's history of its realm."""
        out: List[Dict[str, str]] = []
        seen = set()

        def add(head: str, body: str = "", when: str = ""):
            head = _plain(head)
            if not head or head.casefold() in seen:
                return
            seen.add(head.casefold())
            out.append({"head": head, "body": _plain(body), "when": _plain(when)})

        if self.campaign is not None:
            try:
                from .living_world import heard
                for row in heard(self.dir, self.campaign, place["id"])["heard"]:
                    add(str(row["text"]), "", str(row.get("heard_date") or ""))
            except (OSError, ValueError, KeyError, LookupError, TypeError):
                pass
        try:
            from .calendar_eras import era_title
            from .city_chronicle import place_chronicle
            from .history_years import told as said
            radius = float((self.summary.get("planet") or {}).get("radius_km") or 6371.0)
            told = place_chronicle(self.dir, place["id"], place["name"], (place["lon"], place["lat"]), radius)
            for row in reversed(told["events"]):
                add(said(row, "title", self.reckoning), era_title(self.reckoning, row.get("era") or ""), self.tr('Year {year}', year=self.year(row['year'])))
        except (OSError, ValueError, KeyError, LookupError, TypeError):
            pass
        names = {str(place.get("name") or "").casefold(), str((realm or {}).get("name") or "").casefold()} - {""}
        for era in reversed(self.lore.get("timeline") or []):
            for event in reversed((era or {}).get("events") or []):
                # The lore's own proposals are not the world's until the
                # author accepts them.
                text = str(event.get("event") or "")
                if event.get("canon_status") == "generated_proposal" or text.startswith("Proposal"):
                    continue
                words = " ".join(str(event.get(key) or "") for key in ("event", "location", "result")).casefold()
                mentions = [str(name).casefold() for name in event.get("participants") or []]
                if any(name in words or name in mentions for name in names):
                    add(text, str(event.get("result") or ""), str(event.get("year") or ""))
        for line in self.diplomacy(realm):
            add(line["head"], line["body"])
        for hook in self.lore.get("story_hooks") or []:
            if str(hook.get("key_location") or "").casefold() in names:
                add(str(hook.get("title") or ""), _sentences(hook.get("synopsis") or "", 2))
        return out[:count]

    def diplomacy(self, realm: Optional[Mapping[str, Any]]) -> List[Dict[str, str]]:
        """The realm's standing with the others that are more than
        neutral to it, wars first."""
        if not realm:
            return []
        heads = {"war": "War with the {other}", "rivalry": "Rivalry with the {other} sharpens",
                 "suspicious": "Suspicion of the {other} grows", "alliance": "The alliance with the {other} holds",
                 "friendly": "Friendship with the {other}"}
        order = list(heads)
        rows = []
        for pair in (self.lore.get("diplomacy") or {}).get("pairs") or []:
            stance = str(pair.get("stance") or "")
            if stance not in heads or str(realm["id"]) not in (str(pair.get("a")), str(pair.get("b"))):
                continue
            other = self.realm(pair["b"] if str(pair.get("a")) == str(realm["id"]) else pair["a"])
            if other:
                rows.append((order.index(stance), str(other.get("name") or ""), stance, _plain(pair.get("note") or "")))
        rows.sort()
        return [{"head": self.tr(heads[stance], other=name), "body": note} for _rank, name, stance, note in rows[:3]]

    def rumours(self, place: Mapping[str, Any], realm: Optional[Mapping[str, Any]], count: int = 4,
                told: Sequence[str] = ()) -> List[str]:
        """What folk are saying: the campaign's living world when one
        runs, else the rumours table's reading of the realm (its places of
        power, the story hooks and the Chronicle set there, its neighbours),
        leaving out what the paper already prints."""
        out: List[str] = []
        if self.campaign is not None:
            try:
                from .living_world import rumours
                out = [_plain(row["text"]) for row in rumours(self.dir, self.campaign, place["id"], count=count)]
            except (OSError, ValueError, KeyError, LookupError, TypeError):
                out = []
        if len(out) < count:
            try:
                from .roll_table_templates import _rumours
                scope, mask = _scope(self, place)
                if mask is not None:
                    index = int(str((realm or {}).get("id") or "realm_0").rsplit("_", 1)[-1]) - 1
                    named = {index: str(realm["name"])} if realm and index >= 0 else {}
                    rows = _rumours(self.lore, scope, mask, named)
                    printed = [head.casefold() for head in told]
                    for row in rows:
                        text = _plain(row["text"])
                        # The paper prints the realm's standing itself; an
                        # instruction to the game master is no rumour.
                        if "Choose one" in text or text.startswith("Talk in ") \
                                or any(head and head in text.casefold() for head in printed):
                            continue
                        if text not in out:
                            out.append(_sentences(text, 2))
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return out[:count]


def _degrees(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(((lon2 - lon1 + 180) % 360) - 180)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * math.degrees(math.asin(min(1.0, math.sqrt(a))))


def options(world_dir: str) -> Dict[str, Any]:
    """What the studio can print about: towns, realms, people, creatures,
    species, the author's fonts and whether the world writes a script."""
    world = _World(world_dir)
    places = [{"id": row["id"], "name": row["name"], "tier": row.get("tier") or "", "realm": row.get("realm") or ""}
              for row in world.places]
    order = {"Capital": 0, "City": 1}
    places.sort(key=lambda row: (order.get(row["tier"], 2), row["name"].casefold()))
    realms = [{"id": str(row["id"]), "name": str(row.get("name") or row["id"]),
               "ruler": str((row.get("ruler") or {}).get("name") or "")} for row in world.realms]
    species = []
    try:
        from .species_ranges import GROUP_LABELS, catalogue_rows
        species = [{"id": row["id"], "name": row["name"], "group": GROUP_LABELS.get(row.get("group"), "")}
                   for row in catalogue_rows(world_dir) if row.get("group") != "sea"]
    except (OSError, ValueError, KeyError, ImportError, TypeError):
        species = []
    fonts = []
    try:
        from .author_fonts import listing, spec_for
        fonts = [{"id": spec_for(row["id"]), "name": row.get("name") or row["id"]}
                 for row in listing().get("fonts") or []]
    except (OSError, ValueError, KeyError, TypeError):
        fonts = []
    from .closer_sheets import saved
    from .ui_text import sidecars
    campaign = world.campaign
    return {"sheets": sidecars(saved(world_dir)), "places": places, "ports": [{"id": row["id"], "name": row["name"]} for row in world.ports], "realms": realms,
            "characters": [{"id": row["id"], "name": row["name"]} for row in world.characters],
            "creatures": [{"id": row["id"], "name": row["name"], "danger": row["danger"]} for row in world.creatures],
            "species": species, "fonts": fonts, "script": bool(world.realm_tongues or any(
                (person.get("fields") or {}).get("tongue") for person in world.characters)),
            "campaign": {"id": campaign["id"], "name": campaign.get("name") or ""} if campaign else None,
            "kinds": list(KINDS), "decrees": list(DECREES), "looks": list(LOOKS), "papers": list(PAPERS)}


# ---------------------------------------------------------------------------
# Paper and ink
# ---------------------------------------------------------------------------

def _paper(size: Tuple[int, int], look: str, seed: int):
    """A sheet of the look's paper: mottled and stained parchment, grainy
    woodblock stock, or plain paper."""
    from PIL import Image
    w, h = size
    base = np.asarray(PAPER_RGB[look], dtype=np.float32)
    if look == "clean":
        return Image.new("RGB", size, PAPER_RGB[look])
    rng = np.random.default_rng(seed)
    small = rng.normal(0, 1, (max(2, h // 140), max(2, w // 140))).astype(np.float32)
    mottle = np.asarray(Image.fromarray(small).resize((w, h), Image.BICUBIC), dtype=np.float32)
    grain = rng.random((h, w), dtype=np.float32)
    if look == "parchment":
        tone = 1.0 - 0.035 * mottle - 0.03 * grain
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        d = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2)) / math.sqrt(2)
        tone *= 1.0 - 0.28 * np.clip(d - 0.5, 0, 1) ** 1.4
        stain = random.Random(seed)
        for _ in range(stain.randint(1, 3)):
            cx, cy = stain.uniform(.12, .88) * w, stain.uniform(.12, .88) * h
            r = stain.uniform(.05, .11) * w
            ring = np.hypot(xx - cx, yy - cy) / r
            tone -= 0.05 * np.exp(-((ring - 1.0) / 0.05) ** 2) + 0.018 * (ring < 1.0)
    else:
        # Woodblock stock: fibres run across the sheet.
        fibres = np.asarray(Image.fromarray(rng.random((h, max(2, w // 24)), dtype=np.float32))
                            .resize((w, h), Image.BILINEAR), dtype=np.float32)
        tone = 1.0 - 0.012 * mottle - 0.03 * grain - 0.025 * fibres
    rgb = np.clip(base[None, None, :] * np.clip(tone, .55, 1.05)[..., None], 0, 255).astype(np.uint8)
    return Image.fromarray(rgb, "RGB")


def _font(size_px: float, style: str):
    from .atlas import _font as atlas_font
    return atlas_font(max(6, int(size_px)), style)


class _Sheet:
    """One page: inches in, pixels drawn, every word kept for the tests."""

    def __init__(self, size_in: Tuple[float, float], look: str, seed: int, dpi: int, heading_font: str = ""):
        from PIL import ImageDraw
        self.dpi = dpi
        self.size_in = size_in
        self.size = (round(size_in[0] * dpi), round(size_in[1] * dpi))
        self.look = look
        self.image = _paper(self.size, look, seed)
        self.draw = ImageDraw.Draw(self.image)
        self.ink = INKS[look]
        self.accent = ACCENT[look]
        self.heading = heading_font or "display@700"
        self.labels: List[str] = []
        # While dry, nothing is drawn: a layout is measured before it is set.
        self.dry = False

    def px(self, inches: float) -> float:
        return inches * self.dpi

    def face(self, points: float, style: str = "body"):
        if style == "display":
            style = self.heading
        return _font(points * self.dpi / 72.0, style)

    def measure(self, words: str, face) -> float:
        return fallback_text_length(self.draw, words, face)

    def fit(self, words: str, width_in: float, points: float, style: str = "body", least: float = 6.0):
        """The largest face up to ``points`` that sets ``words`` in ``width_in``."""
        while points > least:
            face = self.face(points, style)
            if self.measure(words, face) <= self.px(width_in):
                return face, points
            points *= 0.92
        return self.face(least, style), least

    def text(self, x: float, y: float, words: str, points: float = 10, style: str = "body",
             fill=None, anchor: str = "la", face=None) -> None:
        words = str(words)
        if not words or self.dry:
            return
        self.labels.append(words)
        draw_fallback_text(self.draw, (self.px(x), self.px(y)), words,
                           face or self.face(points, style), fill or self.ink, anchor=anchor)

    def wrap(self, words: str, width_in: float, face) -> List[str]:
        from .print_text import _wrap
        return _wrap(str(words), self.px(width_in), lambda value: self.measure(value, face))

    def para(self, x: float, y: float, width: float, words: str, points: float = 9.5, style: str = "body",
             fill=None, leading: float = 1.28, limit: Optional[float] = None, align: str = "left") -> float:
        """A wrapped paragraph from ``y`` down; the y below it. Lines past
        ``limit`` are left off."""
        face = self.face(points, style)
        step = points * leading / 72.0
        for line in self.wrap(words, width, face):
            if limit is not None and y + step > limit:
                break
            if align == "center":
                self.text(x + width / 2, y, line, face=face, fill=fill, anchor="ma")
            else:
                self.text(x, y, line, face=face, fill=fill)
            y += step
        return y

    def rule(self, x0: float, y: float, x1: float, weight: float = 0.8, fill=None) -> None:
        if self.dry:
            return
        self.draw.line([(self.px(x0), self.px(y)), (self.px(x1), self.px(y))], fill=fill or self.ink,
                       width=max(1, round(weight * self.dpi / 72.0)))

    def vline(self, x: float, y0: float, y1: float, weight: float = 0.8, fill=None, dashed: bool = False) -> None:
        if self.dry:
            return
        if dashed:
            self.dashed((x, y0), (x, y1), fill or self.ink, weight)
            return
        self.draw.line([(self.px(x), self.px(y0)), (self.px(x), self.px(y1))], fill=fill or self.ink,
                       width=max(1, round(weight * self.dpi / 72.0)))

    def box(self, x: float, y: float, w: float, h: float, weight: float = 0.8, fill=None, outline=None) -> None:
        self.draw.rectangle([self.px(x), self.px(y), self.px(x + w), self.px(y + h)], fill=fill,
                            outline=outline or self.ink, width=max(1, round(weight * self.dpi / 72.0)))

    def dashed(self, a: Tuple[float, float], b: Tuple[float, float], fill, weight: float = 0.6) -> None:
        (x0, y0), (x1, y1) = (self.px(a[0]), self.px(a[1])), (self.px(b[0]), self.px(b[1]))
        length = math.hypot(x1 - x0, y1 - y0) or 1.0
        dash = self.px(0.06)
        steps = int(length // (2 * dash)) + 1
        for index in range(steps):
            s0, s1 = 2 * index * dash / length, min(1.0, (2 * index + 1) * dash / length)
            self.draw.line([(x0 + (x1 - x0) * s0, y0 + (y1 - y0) * s0), (x0 + (x1 - x0) * s1, y0 + (y1 - y0) * s1)],
                           fill=fill, width=max(1, round(weight * self.dpi / 72.0)))

    def paste(self, picture, x: float, y: float, w: float, h: float, align: str = "center") -> Tuple[float, float, float, float]:
        """A picture fitted inside a box, as large as it goes; where it landed."""
        from PIL import Image
        box_w, box_h = self.px(w), self.px(h)
        scale = min(box_w / picture.width, box_h / picture.height)
        size = (max(1, round(picture.width * scale)), max(1, round(picture.height * scale)))
        fitted = picture.resize(size, Image.LANCZOS)
        left = self.px(x) + (box_w - size[0]) / 2
        top = self.px(y) + ((box_h - size[1]) / 2 if align == "center" else 0)
        if fitted.mode == "RGBA":
            self.image.paste(fitted, (round(left), round(top)), fitted)
        else:
            self.image.paste(fitted, (round(left), round(top)))
        return left / self.dpi, top / self.dpi, size[0] / self.dpi, size[1] / self.dpi

    def ornament_frame(self, inset: float, double: bool = True) -> None:
        """A ruled border, doubled, with a diamond at each corner."""
        w, h = self.size_in
        self.box(inset, inset, w - 2 * inset, h - 2 * inset, weight=1.6)
        if double:
            self.box(inset + 0.07, inset + 0.07, w - 2 * inset - 0.14, h - 2 * inset - 0.14, weight=0.6)
        size = self.px(0.09)
        for cx, cy in ((inset, inset), (w - inset, inset), (inset, h - inset), (w - inset, h - inset)):
            x, y = self.px(cx), self.px(cy)
            self.draw.polygon([(x, y - size), (x + size, y), (x, y + size), (x - size, y)], fill=self.ink)


def _arms_picture(spec: Optional[Mapping[str, Any]], width_px: int):
    if not spec:
        return None
    try:
        from PIL import Image
        if spec.get("png"):
            return Image.open(io.BytesIO(spec["png"])).convert("RGBA")
        design = spec.get("spec") if isinstance(spec.get("spec"), Mapping) else spec
        from .heraldry_png import png
        return Image.open(io.BytesIO(png(design, max(24, int(width_px))))).convert("RGBA")
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _seal(spec: Optional[Mapping[str, Any]], diameter_px: int, seed: int):
    """A blob of red wax with the arms pressed into it, as RGBA."""
    from PIL import Image, ImageFilter
    d = max(32, int(diameter_px))
    size = int(d * 1.2)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cx = cy = size / 2
    angle = np.arctan2(yy - cy, xx - cx)
    rng = random.Random(seed)
    wobble = sum(rng.uniform(0.01, 0.035) * np.sin(k * angle + rng.uniform(0, 6.3)) for k in (3, 5, 7, 11))
    edge = d / 2 * (1.0 + wobble)
    r = np.hypot(xx - cx, yy - cy)
    alpha = np.clip((edge - r) / 1.5, 0, 1)
    # Lit from the upper left: a dome, a groove where the die's ring pressed.
    light = 1.0 - 0.32 * (r / edge) ** 2 + 0.12 * np.clip(-(xx - cx + yy - cy) / d, -1, 1)
    groove = np.exp(-((r / (d / 2) - 0.8) / 0.035) ** 2)
    light -= 0.25 * groove
    tone = light[..., None] * np.asarray(WAX_RGB, dtype=np.float32)
    arms = _arms_picture(spec, int(d * 0.5))
    if arms is not None:
        if arms.height > d * 0.56:
            arms = arms.resize((max(1, round(arms.width * d * 0.56 / arms.height)), round(d * 0.56)))
        layer = np.zeros((size, size), np.float32)
        lum = np.zeros((size, size), np.float32)
        left, top = int(cx - arms.width / 2), int(cy - arms.height / 2)
        a = np.asarray(arms.getchannel("A"), dtype=np.float32) / 255.0
        grey = np.asarray(arms.convert("L"), dtype=np.float32) / 255.0
        layer[top:top + arms.height, left:left + arms.width] = a
        lum[top:top + arms.height, left:left + arms.width] = grey
        # Pressed in: the arms' light parts stand up, the dark sink, and the
        # shield's rim catches the light on one side.
        relief = 0.78 + 0.36 * lum
        rim = np.roll(layer, 2, axis=(0, 1)) - layer
        tone *= (1 - layer[..., None]) + layer[..., None] * relief[..., None]
        tone *= (1.0 - 0.35 * np.clip(rim, 0, 1))[..., None]
        tone *= (1.0 + 0.25 * np.clip(-rim, 0, 1))[..., None]
    rgba = np.dstack([np.clip(tone, 0, 255), alpha * 255]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA").filter(ImageFilter.SMOOTH)


def _map_picture(world_dir: str):
    """The world's lettered map, as the Library shows it."""
    from PIL import Image
    from .data_sheets import ensure
    ensure(world_dir, "12_civilisation.png")
    for name in ("12_civilisation.png", "20_landmarks_routes.png", "02_biomes.png", "01_relief.png"):
        path = os.path.join(world_dir, name)
        if os.path.isfile(path):
            try:
                return Image.open(path).convert("RGB")
            except OSError:
                continue
    return None


def _strip(picture, lat: float, lon: float, aspect: float, look: str, span: float = 1.0, *, wraps=True):
    """A band of the world map centred on a place, ``span`` of the world's
    width across and ``aspect`` times as wide as it is tall, toned for the
    paper; the place's share across and down it."""
    from PIL import Image, ImageOps
    w, h = picture.size
    marker_x = min(w - 1, max(0, (lon + 180) / 360 * w))
    if wraps:
        shift = round(marker_x - w / 2) % w
        turned = Image.new("RGB", (w, h))
        turned.paste(picture.crop((shift, 0, w, h)), (0, 0))
        turned.paste(picture.crop((0, 0, shift, h)), (w - shift, 0))
        marker_x -= round(marker_x - w / 2)
    else:
        turned = picture
    band_w = min(w, max(16, int(w * span)))
    band_h = min(h, max(8, int(band_w / aspect)))
    if band_h == h:
        band_w = min(band_w, int(h * aspect))
    centre = (90 - lat) / 180 * h
    top = int(min(max(0, centre - band_h / 2), h - band_h))
    left = round(min(w - band_w, max(0, marker_x - band_w / 2)))
    band = turned.crop((left, top, left + band_w, top + band_h))
    if look != "clean":
        band = ImageOps.colorize(ImageOps.grayscale(band), black=INKS[look], white=PAPER_RGB[look], mid=(176, 150, 112))
    return band, (marker_x - left) / band_w, (centre - top) / band_h


def _star(sheet: _Sheet, x: float, y: float, r: float, fill) -> None:
    points = []
    for index in range(10):
        radius = sheet.px(r if index % 2 == 0 else r * 0.45)
        angle = -math.pi / 2 + index * math.pi / 5
        points.append((sheet.px(x) + radius * math.cos(angle), sheet.px(y) + radius * math.sin(angle)))
    sheet.draw.polygon(points, fill=fill)


# ---------------------------------------------------------------------------
# Subjects
# ---------------------------------------------------------------------------

def _require_place(world: _World, request: Mapping[str, Any]) -> Dict[str, Any]:
    place = world.place(request["place"]) if request["place"] else None
    if place is None and request["place"]:
        raise PropsError("That town is no longer on this world's map")
    if place is None:
        realm = world.realm(request["realm"]) if request["realm"] else None
        place = world.capital(realm) if realm else None
    if place is None and world.campaign is not None:
        from .campaign_today import _party
        party = _party(world.campaign)
        if party:
            place = world.nearest_place(float(party["lat"]), float(party["lon"]))
    if place is None:
        place = next((row for row in world.places if row.get("tier") == "Capital"), None) or (
            world.places[0] if world.places else None)
    if place is None:
        raise PropsError("This world has no towns to print a prop about")
    return place


def _bounty(world: _World, realm, wages: int, seed: int) -> Tuple[str, int]:
    """A bounty of so many labourers' day wages, in the realm's coins."""
    coins = world.coinage(realm)
    place = world.capital(realm) if realm else None
    sheet = world.prices(place) if place else None
    wage = next((row["amount"] for row in (sheet or {}).get("costs") or [] if row["id"] == "wage"), 8)
    amount = int(round(wages * wage * random.Random(seed).uniform(0.85, 1.25), -1)) or wage * wages
    if coins and coins.get("coins"):
        from .coinage import in_coins
        return in_coins(amount, coins["coins"], parts=2), amount
    return world.tr('{amount} pieces', amount=f'{amount:,}'), amount


def _range_heart(world: _World, creature: Mapping[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[np.ndarray]]:
    """The town nearest the cell that suits a creature best, and its suitability."""
    try:
        from .bestiary import suitability
        rw = world.range_world
        fit = suitability(rw, creature)
    except (OSError, ValueError, KeyError, TypeError):
        return None, None
    if not np.isfinite(fit).any() or float(fit.max()) <= 0:
        return None, fit
    row, col = np.unravel_index(int(np.argmax(fit)), fit.shape)
    return world.nearest_place(float(rw.lats[row]), float(rw.lons[col])), fit


def _species_fit(world: _World, species_id: str) -> Tuple[Dict[str, Any], np.ndarray]:
    from .species_ranges import species, suitability_fields
    row = dict(species(species_id, world_dir=world.dir))
    rw = world.range_world
    fields = suitability_fields(rw.habitat._fields, species_id, radius_km=rw.habitat.radius_km, plane=rw.plane,
                                world_dir=world.dir)
    return row, np.asarray(fields["species_suitability"], dtype=np.float32)


# ---------------------------------------------------------------------------
# The broadsheet
# ---------------------------------------------------------------------------

def _weather_line(world, row: Mapping[str, Any]) -> str:
    reading = world.tr("{sky}, {rain}, {wind} from the {direction}, {temperature} °C",
                       sky=world.tr(row.get("sky") or "").capitalize(), rain=world.tr(row.get("water") or "dry"),
                       wind=world.tr(row.get("wind") or "still air"), direction=world.tr(row.get("wind_from") or "west"),
                       temperature=round(float(row.get("temperature_c") or 0)))
    return reading + (". " + world.tr("Storm nearby") if row.get("storms") else "") + "."


def _flow(sheet: _Sheet, blocks: Sequence[Mapping[str, Any]], columns: Sequence[Tuple[float, float]],
          top: float, bottom: float, scale: float = 1.0) -> bool:
    """Blocks set down the columns in turn, their type ``scale`` times its
    size; a heading never ends a column. True when every line found room."""
    index, y = 0, top
    for block in blocks:
        while index < len(columns):
            need = 0.5 if block.get("head") else 0.25
            if y + need > bottom:
                index, y = index + 1, top
                continue
            break
        if index >= len(columns):
            return False
        x, width = columns[index]
        if block.get("head"):
            face, _points = sheet.fit(block["head"].upper(), width, 9.5 * scale, "display")
            sheet.text(x + width / 2, y, block["head"].upper(), face=face, anchor="ma")
            y += 0.2 * scale
            sheet.rule(x + width * 0.3, y, x + width * 0.7, 0.6)
            y += 0.08
        for line in block.get("lines") or []:
            points = line.get("points", 8.5) * scale
            face = sheet.face(points, line.get("style", "body"))
            step = points * 1.28 / 72.0
            if line.get("pair"):
                # A label and its figure: the label wraps short of the figure.
                room = width - sheet.measure(line["pair"], face) / sheet.dpi - 0.08
                rows = sheet.wrap(line["text"], max(room, width * 0.3), face)
            else:
                rows = sheet.wrap(line["text"], width, face)
            if y + step * min(len(rows), 2) > bottom:
                index, y = index + 1, top
                if index >= len(columns):
                    return False
                x, width = columns[index]
            for number, row in enumerate(rows):
                if y + step > bottom:
                    index, y = index + 1, top
                    if index >= len(columns):
                        return False
                    x, width = columns[index]
                sheet.text(x, y, row, face=face)
                if number == 0 and line.get("pair"):
                    sheet.text(x + width, y, line["pair"], face=face, anchor="ra")
                y += step
            y += line.get("after", 0.04)
        y += 0.1
    return True


def _balanced(sheet: _Sheet, blocks, columns, top: float, bottom: float, draw: bool = True) -> float:
    """The blocks set as large as the page holds them, then as evenly down
    the columns as they go, measured before anything is drawn."""
    sheet.dry = True
    scale = 1.0
    for trial in (1.2, 1.12, 1.05, 1.0):
        if _flow(sheet, blocks, columns, top, bottom, trial):
            scale = trial
            break
    low, high = top + 0.6, bottom
    if _flow(sheet, blocks, columns, top, high, scale):
        for _step in range(12):
            middle = (low + high) / 2
            if _flow(sheet, blocks, columns, top, middle, scale):
                high = middle
            else:
                low = middle
    sheet.dry = False
    used = min(bottom, high + 0.05)
    if draw:
        _flow(sheet, blocks, columns, top, used, scale)
    return used


def _broadsheet(world: _World, request: Mapping[str, Any], dpi: int) -> List[Any]:
    place = _require_place(world, request)
    realm = world.realm_near(place)
    seed = zlib.crc32(f"{request['seed']}:{place['id']}".encode())
    rand = random.Random(seed)
    size = PAPERS[request["paper"]]
    sheet = _Sheet(size, request["look"], seed, dpi, request["font"])
    w, h = size
    margin = 0.55
    # The masthead.
    title = world.tr('The {town} {paper}', town=place['name'], paper=world.tr(MASTHEADS[rand.randrange(len(MASTHEADS))]))
    face, _points = sheet.fit(title, w - 2 * margin, 40, "display")
    sheet.text(w / 2, margin, title, face=face, anchor="ma")
    y = margin + 0.78
    sheet.rule(margin, y, w - margin, 2.0)
    date = world.date(place["lat"], place["lon"])
    coins = world.coinage(realm)
    price = world.tr('Price: one {coin}', coin=coins['smallest']) if coins else ""
    left = world.tr('Printed at {town}', town=place['name']) + (world.tr(', in the {realm}', realm=realm['name']) if realm else "")
    sheet.text(margin, y + 0.07, left, 8.5, "italic")
    sheet.text(w - margin, y + 0.07, " · ".join(part for part in (date["text"], price) if part), 8.5, "italic",
               anchor="ra")
    y += 0.3
    sheet.rule(margin, y, w - margin, 0.8)
    y += 0.18
    # The lead story across the page.
    news = world.news(place, realm)
    if news:
        lead = news[0]
        face, points = sheet.fit(lead["head"].upper(), w - 2 * margin, 22, "display", least=11)
        if sheet.measure(lead["head"].upper(), face) > sheet.px(w - 2 * margin) or points < 12:
            y = sheet.para(margin, y, w - 2 * margin, lead["head"].upper(), 13, "display", align="center", leading=1.15)
        else:
            sheet.text(w / 2, y, lead["head"].upper(), face=face, anchor="ma")
            y += points * 1.25 / 72.0
        body = " ".join(part for part in (lead["when"] + "." if lead["when"] else "", lead["body"]) if part)
        if body:
            y = sheet.para(margin + 0.6, y + 0.03, w - 2 * margin - 1.2, body, 10, "italic", align="center")
        y += 0.1
        sheet.rule(margin, y, w - margin, 0.8)
        y += 0.16
    blocks: List[Dict[str, Any]] = []
    if len(news) > 1:
        blocks.append({"head": world.tr('News of the realm'), "lines": [
            {"text": row["head"] + "." + (f" {row['body']}" if row["body"] else "")
             + (f" ({row['when']})" if row["when"] else ""), "after": 0.08} for row in news[1:]]})
    weather = world.weather(place["lat"], place["lon"], 3)
    if weather:
        lines = [{"text": world.tr('Today:') + ' ' + _weather_line(world, weather[0]), "after": 0.06}]
        for offset, row in enumerate(weather[1:], start=1):
            when = world.tr('Tomorrow') if offset == 1 else world.tr('In {days} days', days=offset)
            lines.append({"text": f"{when}: {_weather_line(world, row)}", "points": 8})
        blocks.append({"head": world.tr('The weather'), "lines": lines})
    feasts = [{"text": world.tr('Kept today: {feasts}.', feasts=', '.join(date['festivals']))}] if date["festivals"] else []
    feasts += [{"text": name, "pair": when, "points": 8} for name, when in world.feasts_ahead(date.get("calendar"), 4)]
    if feasts:
        blocks.append({"head": world.tr('Feasts'), "lines": feasts})
    roads = _travel_table(world, place, 5)
    if roads:
        others = {row["id"]: row["name"] for row in roads["towns"]}
        lines = []
        for pair in sorted(roads["pairs"], key=lambda row: (row["days"].get("foot") or 1e9)):
            if place["id"] not in (pair["a"], pair["b"]) or pair["days"].get("foot") is None:
                continue
            other = others[pair["b"] if pair["a"] == place["id"] else pair["a"]]
            lines.append({"text": other, "pair": world.tr('{days} days on foot', days=f"{pair['days']['foot']:.0f}"), "points": 8})
        if lines:
            blocks.append({"head": world.tr('The roads'), "lines": lines})
    beasts = []
    for creature in world.creatures:
        heart, fit = _range_heart(world, creature)
        if fit is None:
            continue
        row, col = world.range_world.cell(place["lat"], place["lon"])
        if fit[row, col] >= 0.5:
            bounty, _amount = _bounty(world, realm, BOUNTY_WAGES.get(int(creature["danger"]), 30), seed)
            beasts.append({"text": world.tr('{creature} seen in the country about. The reeve offers {bounty} for proof of its end.', creature=creature['name'], bounty=bounty) if creature["danger"] >= 3 else
                                   world.tr('{creature} seen in the country about.', creature=creature['name']), "after": 0.06})
    if beasts:
        blocks.append({"head": world.tr('Beasts abroad'), "lines": beasts[:3]})
    prices = world.prices(place)
    if prices:
        goods = [row for row in prices.get("goods") or [] if row.get("category") == "staples"][:7]
        goods += [row for row in prices.get("goods") or [] if row.get("category") not in ("staples",)
                  and row.get("word") in ("cheap",)][:3]
        lines = [{"text": world.tr(row["label"]).capitalize(), "pair": str(row["price"]), "points": 8} for row in goods]
        lines += [{"text": world.tr(row["what"]).capitalize(), "pair": str(row["price"]), "points": 8}
                  for row in (prices.get("costs") or []) if row["id"] in ("meal", "ale", "bed", "room")]
        moved = [row["text"] for row in prices.get("movers") or []][:2]
        lines += [{"text": str(text), "style": "italic", "points": 8} for text in moved]
        blocks.append({"head": world.tr('Prices at {market}', market=prices['market']['name']), "lines": lines})
    market = world.market_record(place)
    arrivals = []
    for good, row in sorted((market.get("prices") or {}).items(),
                            key=lambda item: -float((item[1] or {}).get("distance_km") or 0)):
        if not isinstance(row, Mapping) or not row.get("from_name") or row.get("from_name") == market.get("name"):
            continue
        sea = any(str(path).startswith("sea_lane") for path in row.get("path_ids") or [])
        from .markets import label
        arrivals.append(world.tr('{goods} from {port}', goods=world.tr(label(good)).capitalize(), port=row['from_name'])
                        + (' ' + world.tr('by sea') if sea else "") + f", {round(float(row.get('distance_km') or 0)):,} km.")
        if len(arrivals) >= 5:
            break
    if arrivals:
        heading = world.tr('Ships and carts in') if market.get("port") else world.tr('Carts in from afar')
        blocks.append({"head": heading, "lines": [{"text": text, "points": 8} for text in arrivals]})
    rumours = world.rumours(place, realm, told=[row["head"] for row in news])
    if rumours:
        blocks.append({"head": world.tr('Heard in the taverns'), "lines": [{"text": world.tr('It is said: {rumour}', rumour=text), "style": "italic"}
                                                                  for text in rumours]})
    if request["note"]:
        blocks.append({"head": world.tr('Notice'), "lines": [{"text": request["note"]}]})
    if not blocks and not news:
        raise PropsError("This town has no news, weather or market to print yet")
    columns_n = 3
    gap = 0.22
    width = (w - 2 * margin - gap * (columns_n - 1)) / columns_n
    columns = [(margin + index * (width + gap), width) for index in range(columns_n)]
    bottom = h - margin - 0.35
    used = _balanced(sheet, blocks, columns, y, bottom, draw=False)
    picture = _map_picture(world.dir)
    room = bottom - used - 0.2
    if picture is not None and room >= 1.6:
        # The country about the town fills the foot of the page.
        map_h = min(room - 0.3, 3.6)
        used = bottom - map_h - 0.3
        band, sx, sy = _strip(picture, place["lat"], place["lon"], (w - 2 * margin) / map_h, request["look"],
                              span=0.3, wraps=world.wraps_map)
        sheet.rule(margin, used + 0.02, w - margin, 0.8)
        sheet.text(w / 2, used + 0.08, world.tr('The country about {town}', town=place['name']), 9, "display", anchor="ma")
        lx, ly, lw, lh = sheet.paste(band, margin, used + 0.3, w - 2 * margin, map_h)
        sheet.box(lx, ly, lw, lh, 0.8)
        _star(sheet, lx + lw * sx, ly + lh * sy, 0.08, sheet.accent)
        bottom = used - 0.1
    for x, _width in columns[1:]:
        sheet.vline(x - gap / 2, y, bottom, 0.5)
    _balanced(sheet, blocks, columns, y, bottom)
    sheet.rule(margin, h - margin - 0.25, w - margin, 0.8)
    sheet.text(w / 2, h - margin - 0.18, world.tr('{world} · set and printed in {town}', world=world.name, town=place['name']), 7, "italic",
               anchor="ma")
    return [sheet]


# ---------------------------------------------------------------------------
# Charters, treaties and warrants
# ---------------------------------------------------------------------------

def _signature(sheet: _Sheet, world: _World, realm, x: float, y: float, width: float, use_script: bool) -> None:
    """The ruler's hand: their name in their tongue's script, and in plain
    letters under the line."""
    ruler = (realm or {}).get("ruler") or {}
    name = str(ruler.get("name") or "")
    if not name:
        return
    face = world.script_face(realm, 26 * sheet.dpi / 72.0) if use_script else None
    if face is not None:
        while sheet.measure(name, face) > sheet.px(width) and face.size > 10:
            face = world.script_face(realm, face.size * 0.88) or face
            if face.size <= 10:
                break
        sheet.text(x + width / 2, y - 0.08, name, face=face, anchor="md", fill=sheet.ink)
    else:
        sheet.text(x + width / 2, y - 0.08, name, 18, "italic", anchor="md")
    sheet.rule(x, y, x + width, 0.6)
    title = str(ruler.get("title") or "")
    # "High Warden Ljoslund of the Hold of Mearhawald": the title once.
    line = name + (f", {title}" if title and not name.startswith(title) else "") \
        + (' ' + world.tr('of the {realm}', realm=realm['name']) if realm else "")
    face, _points = sheet.fit(line, width, 7.5, "italic", least=5.0)
    sheet.text(x + width / 2, y + 0.06, line, face=face, anchor="ma")


def _decree_text(sheet: _Sheet, paragraphs: Sequence[str], given: str, x: float, y: float, width: float,
                 points: float, limit: float, gap: float = 0.0) -> float:
    """A decree's paragraphs from ``y``, the first opening on a large
    initial as a scribe sets it, and the line it was given on; the y below."""
    leading = 1.4
    step = points * leading / 72.0
    for number, text in enumerate(paragraphs):
        if number == 0 and text:
            initial, rest = text[0], text[1:]
            big = points * 2.8
            sheet.text(x, y - points * 0.25 / 72.0, initial, big, "display", fill=sheet.accent)
            indent = sheet.measure(initial, sheet.face(big, "display")) / sheet.dpi + 0.06
            face = sheet.face(points, "body")
            lines = sheet.wrap(rest, width - indent, face)
            for index, line in enumerate(lines[:2]):
                sheet.text(x + indent, y, line, face=face)
                y += step
            if len(lines) > 2:
                y = sheet.para(x, y, width, " ".join(lines[2:]), points, "body", leading=leading, limit=limit)
            elif len(lines) == 1:
                y += step
        else:
            y = sheet.para(x, y, width, text, points, "body", leading=leading, limit=limit)
        y += 0.12 + gap
    return sheet.para(x, y + 0.08, width, given, points * 0.9, "italic", limit=limit)


def _decree(world: _World, request: Mapping[str, Any], dpi: int) -> List[Any]:
    kind = request["decree"]
    place = _require_place(world, request)
    realm = world.realm(request["realm"]) if request["realm"] else world.realm_of(place)
    if realm is None:
        raise PropsError("Choose a realm to issue it")
    seat = world.capital(realm) or place
    seed = zlib.crc32(f"{request['seed']}:{kind}:{realm['id']}:{place['id']}".encode())
    size = PAPERS[request["paper"]]
    sheet = _Sheet(size, request["look"], seed, dpi, request["font"])
    w, h = size
    inset = 0.45
    sheet.ornament_frame(inset)
    margin = inset + 0.55
    ruler = realm.get("ruler") or {}
    ruler_name = str(ruler.get("name") or world.tr('The ruler of the {realm}', realm=realm['name']))
    title = {"charter": world.tr('Royal Charter'), "treaty": world.tr('Treaty'), "warrant": world.tr('Warrant')}[kind]
    other = None
    if kind == "treaty":
        other = world.realm(request["other"]) if request["other"] else None
        if other is None:
            neighbours = [str(row.get("realm_id") or row.get("id") or row) if isinstance(row, Mapping) else str(row)
                          for row in realm.get("neighbours") or []]
            other = next((world.realm(key) for key in neighbours if world.realm(key)), None) or next(
                (row for row in world.realms if row["id"] != realm["id"]), None)
        if other is None or other["id"] == realm["id"]:
            raise PropsError("A treaty needs two realms")
        title = world.tr('Treaty between the {realm} and the {neighbour}', realm=realm['name'], neighbour=other['name'])
    face, points = sheet.fit(title, w - 2 * margin, 34, "display", least=14)
    y = margin + 0.1
    if points <= 14.5 and sheet.measure(title, face) > sheet.px(w - 2 * margin):
        y = sheet.para(margin, y, w - 2 * margin, title, 18, "display", align="center", leading=1.1)
    else:
        sheet.text(w / 2, y, title, face=face, anchor="ma", fill=sheet.accent)
        y += points * 1.3 / 72.0
    if realm.get("motto"):
        sheet.text(w / 2, y, f"“{_plain(realm['motto'])}”", 10, "italic", anchor="ma")
        y += 0.25
    sheet.rule(w / 2 - 1.2, y + 0.05, w / 2 + 1.2, 0.8)
    y += 0.35
    date = world.date(seat["lat"], seat["lon"])
    gov = str(realm.get("government_type") or "realm").lower()
    coins = world.coinage(realm)
    market = world.market_record(place)
    # What the town is known for: its own specialties, else what its market sells.
    famous = [str(row.get("name") or "") for row in market.get("specialties") or []
              if isinstance(row, Mapping) and row.get("settlement") == place["id"]]
    sold = [str(row.get("label") or "") for row in market.get("sells") or [] if isinstance(row, Mapping)]
    famous += [item for item in sold if not any(item.casefold() in known.casefold() for known in famous)]
    famous = [item for item in dict.fromkeys(famous) if item][:3]
    towns = [row["name"] for row in world.places if row.get("realm") == realm.get("name")
             and row["id"] not in (place["id"], seat["id"])][:3]
    people = [row["name"] for row in world.characters
              if str((row.get("fields") or {}).get("realm") or "").casefold() == str(realm.get("name")).casefold()
              and row["name"].casefold() not in ruler_name.casefold()][:3]
    paragraphs: List[str] = []
    if kind == "charter":
        paragraphs.append(world.tr('{ruler} of the {realm}, to all who shall see or hear these presents, greeting.', ruler=ruler_name, realm=realm['name']))
        paragraphs.append(world.tr('Know that we have granted, and by this our charter confirmed, to the town of {town} and to its townsfolk: the right to hold a market and a yearly fair', town=place['name'])
                          + (world.tr(', and to trade in {goods}', goods=and_list(famous)) if famous else "")
                          + ' ' + world.tr('free of our tolls within the bounds of our realm; to keep their own watch and wall; and to choose from among themselves a reeve to answer to us.'))
        paragraphs.append(world.tr('These liberties they shall hold under the laws of our {government}, as long as they keep the peace of the roads and render to us what is owed.', government=world.tr(gov)))
        if coins:
            paragraphs.append(world.tr('For which the town shall pay to our treasury at {town}, each year at the harvest, a fee in good {coin} of our striking.', town=seat['name'], coin=coins['coins'][0]['name']))
    elif kind == "treaty":
        theirs = world.coinage(other)
        paragraphs.append(world.tr('Between {ruler} of the {realm} and {other} of the {neighbour}, these articles are agreed and sworn.', ruler=ruler_name, realm=realm['name'], other=(other.get('ruler') or {}).get('name') or 'the ruler', neighbour=other['name']))
        # A dispute the lore records with this realm: "Kaimana: possible
        # disagreement over border access; not established".
        quarrel = ""
        for row in realm.get("disputes") or []:
            text = _plain(row.get("summary") or row.get("subject") or "") if isinstance(row, Mapping) else _plain(row)
            name, _, what = text.partition(":")
            if name.strip().casefold() == str(other.get("name") or "").casefold() and what:
                what = re.sub(r"^\s*(possible\s+)?disagreement\s+over\s+", "", what.split(";")[0]).strip()
                quarrel = what
                break
        articles = [world.tr('That there be peace between the two realms') + (world.tr(', and an end to the quarrel over {subject}', subject=quarrel)
                                                                    if quarrel else "") + "."]
        their_seat = world.capital(other)
        if their_seat:
            articles.append(world.tr('That merchants and their carts pass freely on the roads between {town} and {neighbour}, paying only the old tolls.', town=seat['name'], neighbour=their_seat['name']))
        if coins and theirs and coins.get("coins") and theirs.get("coins"):
            mine, yours = coins["coins"][0], theirs["coins"][0]
            rate = max(1, round(mine["worth"] / max(1, yours["worth"]) * random.Random(seed).uniform(0.8, 1.2)))
            articles.append(world.tr("That each realm honour the other's coin: one {coin} of the {realm} for {rate} {currency} of the {neighbour}.", coin=mine['name'], realm=realm['name'], rate=rate, currency=yours['name'], neighbour=other['name']))
        articles.append(world.tr("That neither realm shelter the other's outlaws, nor raise fort or tower within a day's ride of the border without the other's leave."))
        articles.append(world.tr('That this peace be read aloud in the market of every town of both realms, and kept until both rulers agree to unmake it.'))
        for number, text in enumerate(articles, 1):
            paragraphs.append(world.tr('Article {number}. {article}', number=number, article=text))
    else:
        person = world.character(request["subject"].replace("character:", "")) if request["subject"] else None
        named = person["name"] if person else world.tr('the bearer named below')
        alias = (person.get("aliases") or [None])[0] if person else None
        home = str((person or {}).get("fields", {}).get("home") or "")
        paragraphs.append(world.tr('{ruler} of the {realm}, to all reeves, wardens and watchmen of our realm, greeting.', ruler=ruler_name, realm=realm['name']))
        paragraphs.append(world.tr('We command you to take and hold {name}', name=named) + (world.tr(', called {alias}', alias=alias) if alias else "")
                          + (world.tr(', of {home}', home=home) if home else "") + world.tr(', wherever found, and to bring them before our court at {town} to answer', town=seat['name']) + ' '
                          + (request["note"] or world.tr('for crimes against the peace of the {realm}', realm=realm['name'])) + ".")
        paragraphs.append(world.tr('Let no one hinder the bearer of this warrant in its keeping, nor give the one named here food, roof or passage, upon pain of our displeasure.'))
    if request["note"] and kind != "warrant":
        paragraphs.append(request["note"])
    witnesses = people or [world.tr('the reeve of {town}', town=name) for name in towns]
    if witnesses and kind != "treaty":
        paragraphs.append(world.tr('Witnessed by {people}.', people=and_list(witnesses)))
    width = w - 2 * margin
    bottom = h - inset - 2.0
    given = world.tr('Given at {town}', town=seat['name']) + (world.tr(', on {date}', date=date['text']) if date["text"] else "") + "."
    # The largest type that sets the text above the signatures.
    top = y
    for points in (16, 15, 14, 13, 12, 11, 10):
        sheet.dry = True
        end = _decree_text(sheet, paragraphs, given, margin, top, width, points, bottom + 1.0)
        sheet.dry = False
        if end <= bottom:
            break
    gap = max(0.0, min(0.6, (bottom - end) / max(1, len(paragraphs) + 1)))
    _decree_text(sheet, paragraphs, given, margin, top, width, points, bottom + 0.3, gap)
    # Signatures and seals.
    from .token_composer import token_image_for
    sig_y = h - inset - 1.25
    if kind == "treaty":
        half = (w - 2 * margin - 0.6) / 2
        _signature(sheet, world, realm, margin, sig_y, half, request["script"])
        _signature(sheet, world, other, margin + half + 0.6, sig_y, half, request["script"])
        for index, owner in enumerate((realm, other)):
            seal = token_image_for(world.dir, "realm", str(owner.get("name") or owner["id"]), int(sheet.px(1.05))) \
                or _seal(world.arms.get(str(owner["id"])), int(sheet.px(1.05)), seed + index)
            sheet.paste(seal, w / 2 - 1.25 + index * 1.4, h - inset - 1.15, 1.1, 1.1)
    else:
        _signature(sheet, world, realm, margin, sig_y, 3.2, request["script"])
        seal = token_image_for(world.dir, "realm", str(realm.get("name") or realm["id"]), int(sheet.px(1.3))) \
            or _seal(world.arms.get(str(realm["id"])), int(sheet.px(1.3)), seed)
        # A ribbon under the seal.
        rx, ry = w - margin - 0.9, h - inset - 1.55
        sheet.draw.polygon([(sheet.px(rx - 0.25), sheet.px(ry)), (sheet.px(rx + 0.05), sheet.px(ry)),
                            (sheet.px(rx - 0.15), sheet.px(ry + 1.25)), (sheet.px(rx - 0.32), sheet.px(ry + 1.05))],
                           fill=(170, 140, 60))
        sheet.draw.polygon([(sheet.px(rx + 0.25), sheet.px(ry)), (sheet.px(rx - 0.05), sheet.px(ry)),
                            (sheet.px(rx + 0.15), sheet.px(ry + 1.25)), (sheet.px(rx + 0.32), sheet.px(ry + 1.05))],
                           fill=(150, 120, 48))
        sheet.paste(seal, rx - 0.7, ry - 0.45, 1.4, 1.4)
    return [sheet]


# ---------------------------------------------------------------------------
# Wanted posters
# ---------------------------------------------------------------------------

def _hatched(sheet: _Sheet, x: float, y: float, w: float, h: float, band: float = 0.2) -> None:
    """A woodcut frame: thick rules, and a band of hatching round the
    sketch area."""
    from PIL import Image, ImageDraw
    size = (round(sheet.px(w)), round(sheet.px(h)))
    layer = Image.new("L", size, 0)
    pen = ImageDraw.Draw(layer)
    step = sheet.px(0.06)
    offset = -size[1]
    while offset < size[0]:
        pen.line([(offset, size[1]), (offset + size[1], 0)], fill=255, width=max(1, round(sheet.dpi / 110)))
        offset += step
    inner = round(sheet.px(band))
    pen.rectangle([inner, inner, size[0] - inner, size[1] - inner], fill=0)
    ink = Image.new("RGB", size, sheet.ink)
    sheet.image.paste(ink, (round(sheet.px(x)), round(sheet.px(y))), layer)
    sheet.box(x, y, w, h, 3.0)
    sheet.box(x + band, y + band, w - 2 * band, h - 2 * band, 1.0)


def _pips(sheet: _Sheet, x: float, y: float, count: int, of: int = 5, size: float = 0.11) -> None:
    """A creature's danger as filled and open rings, centred on ``x``."""
    gap = size * 1.5
    left = x - gap * of / 2
    for index in range(of):
        cx, cy = sheet.px(left + index * gap + size / 2), sheet.px(y + size / 2)
        r = sheet.px(size / 2)
        sheet.draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=sheet.ink,
                           fill=sheet.accent if index < count else None, width=max(1, round(sheet.dpi / 72)))


def _creature_picture(world_dir, creature, ink, size):
    """Prefer an author's token, including older name-bound tokens."""
    from .bestiary import profile_picture
    from .token_composer import token_image_for
    for key in dict.fromkeys((creature["id"], creature["name"])):
        picture = token_image_for(world_dir, "creature", key, size)
        if picture is not None:
            return picture
    return profile_picture(creature, ink, size)


def _wanted(world: _World, request: Mapping[str, Any], dpi: int) -> List[Any]:
    subject = request["subject"]
    kind, _, key = subject.partition(":") if ":" in subject else ("character", "", subject)
    seed = zlib.crc32(f"{request['seed']}:{subject}".encode())
    size = PAPERS[request["paper"]]
    sheet = _Sheet(size, request["look"], seed, dpi, request["font"])
    w, h = size
    margin = 0.6
    portrait = None
    if kind == "creature":
        creature = world.creature(key)
        if creature is None:
            raise PropsError("That creature is no longer in the bestiary")
        name = creature["name"]
        heart, _fit = _range_heart(world, creature)
        place = world.place(request["place"]) if request["place"] else heart
        lines = [_sentences(creature.get("description") or "", 2)]
        crime = world.tr('for the slaughter of flocks and the terror of travellers') if creature["danger"] >= 3 \
            else world.tr('for the harm it does the farms')
        wages = BOUNTY_WAGES.get(int(creature["danger"]), 30)
        cry = world.tr('Dead or alive') if creature["danger"] >= 3 else world.tr('Taken or slain')
        extra = int(creature["danger"])
    else:
        person = world.character(key)
        if person is None:
            raise PropsError("Choose a character page or a bestiary creature for the poster")
        name = person["name"]
        fields = person.get("fields") or {}
        place = world.place(request["place"]) if request["place"] else next(
            (row for row in world.places if row["name"].casefold() == str(fields.get("home") or "").casefold()), None)
        lines = [_sentences(world.character_text(person), 2)]
        known = [str(fields.get(key)) for key in ("role", "culture") if fields.get(key)]
        if person.get("aliases"):
            known.insert(0, world.tr('Also called') + ' ' + ", ".join(person["aliases"][:2]))
        lines.insert(0, ". ".join(known) + ("." if known else ""))
        crime = request["note"] or world.tr('for crimes against the peace of the realm')
        wages = PERSON_WAGES
        cry = "Wanted"
        extra = 0
        portrait = world.house_arms.get(name.casefold())
    if place is None:
        place = _require_place(world, {**request, "place": ""})
    realm = (world.realm(request["realm"]) if request["realm"] else None) or world.realm_near(place)
    reward, _amount = _bounty(world, realm, wages, seed)
    # The poster.
    sheet.box(margin - 0.2, margin - 0.2, w - 2 * margin + 0.4, h - 2 * margin + 0.4, 4.0)
    face, points = sheet.fit(world.tr('WANTED'), w - 2 * margin, 96, "display")
    sheet.text(w / 2, margin, world.tr('WANTED'), face=face, anchor="ma")
    y = margin + points * 1.05 / 72.0
    sub = cry.upper() if kind == "creature" else (crime if request["note"] else world.tr('FOR CRIMES AGAINST THE') + ' '
                                                  + (realm["name"].upper() if realm else world.tr('REALM')))
    face, sub_points = sheet.fit(sub.upper(), w - 2 * margin, 20, "display")
    sheet.text(w / 2, y, sub.upper(), face=face, anchor="ma", fill=sheet.accent)
    y += sub_points * 1.4 / 72.0 + 0.1
    box_w, box_h = w - 2 * margin - 1.4, min(4.2, h * 0.36)
    bx = (w - box_w) / 2
    _hatched(sheet, bx, y, box_w, box_h)
    from .token_composer import token_image_for
    size = max(1, int(sheet.px(1.8)))
    picture = (_creature_picture(world.dir, creature, sheet.ink, size) if kind == "creature"
               else token_image_for(world.dir, "character", name, size))
    if picture is None and portrait:
        picture = _arms_picture(portrait, int(sheet.px(1.6)))
    if picture is not None:
        sheet.paste(picture, bx + box_w / 2 - 0.9, y + 0.4, 1.8, box_h - 0.8)
    else:
        sheet.text(w / 2, y + box_h - 0.32, world.tr('Likeness to be drawn here'), 8, "italic", anchor="ma",
                   fill=(130, 112, 90))
    y += box_h + 0.25
    face, name_points = sheet.fit(name.upper(), w - 2 * margin, 40, "display")
    sheet.text(w / 2, y, name.upper(), face=face, anchor="ma")
    y += name_points * 1.25 / 72.0
    if extra:
        _pips(sheet, w / 2, y + 0.02, extra)
        y += 0.26
    for text in lines:
        if text:
            y = sheet.para(margin + 0.4, y, w - 2 * margin - 0.8, text, 11, "italic", align="center",
                           limit=h - margin - 2.4)
    if kind == "creature":
        y = sheet.para(margin + 0.4, y + 0.05, w - 2 * margin - 0.8, crime.capitalize() + ".", 11, "body",
                       align="center", limit=h - margin - 2.2)
        if request["note"]:
            y = sheet.para(margin + 0.4, y, w - 2 * margin - 0.8, request["note"], 11, "body", align="center",
                           limit=h - margin - 2.0)
    y = max(y + 0.1, h - margin - 2.15)
    sheet.text(w / 2, y, world.tr('Last seen near {town}', town=place['name']), 15, "display", anchor="ma")
    y += 0.4
    sheet.rule(margin + 0.6, y, w - margin - 0.6, 1.2)
    y += 0.12
    sheet.text(w / 2, y, world.tr('REWARD'), 26, "display", anchor="ma", fill=sheet.accent)
    y += 0.48
    face, _p = sheet.fit(reward, w - 2 * margin, 24, "display")
    sheet.text(w / 2, y, reward, face=face, anchor="ma")
    y += 0.46
    ruler = (realm or {}).get("ruler") or {}
    date = world.date(place["lat"], place["lon"])
    issued = world.tr('By order of') + ' ' + (f"{ruler['name']}, {realm['name']}" if ruler.get("name") and realm else world.tr('the reeve')) \
        + (f" · {date['text']}" if date["text"] else "")
    sheet.para(margin + 1.2, y, w - 2 * margin - 2.4, issued, 9, "italic", align="center")
    if realm:
        seal = token_image_for(world.dir, "realm", str(realm.get("name") or realm["id"]), int(sheet.px(0.9))) \
            or _seal(world.arms.get(str(realm["id"])), int(sheet.px(0.9)), seed)
        sheet.paste(seal, w - margin - 1.05, h - margin - 1.05, 0.95, 0.95)
    return [sheet]


# ---------------------------------------------------------------------------
# Field plates
# ---------------------------------------------------------------------------

def _span(cols: np.ndarray, width: int, pad: int, wraps: bool) -> Tuple[int, int]:
    """The first column and the number of columns that show ``cols`` with
    ``pad`` beside them: on a globe the shortest way round, past the date line
    where that is shorter. A range found all round keeps the map as it is."""
    used = np.unique(cols)
    if not wraps:
        start = max(0, int(used[0]) - pad)
        return start, min(width, int(used[-1]) + pad + 1) - start
    gaps = np.diff(np.concatenate([used, [used[0] + width]])) - 1
    widest = int(np.argmax(gaps))
    if gaps[widest] <= 2 * pad:
        return 0, width
    start = int(used[(widest + 1) % used.size]) - pad
    return start % width, width - int(gaps[widest]) + 2 * pad


def _range_crop(world: _World, fit: np.ndarray, look: str, sheet=None):
    """The range on the world, cropped to where it lies, sepia on paper."""
    from PIL import Image
    rw = world.range_world
    land = rw.habitat.land
    inside = fit >= 0.5
    paper = np.asarray(PAPER_RGB[look], dtype=np.float32)
    ink = np.asarray(INKS[look], dtype=np.float32)
    sea = paper * 0.86 + np.array([0, 6, 14], dtype=np.float32)
    ground = paper * 0.97
    base = np.where(land[..., None], ground, sea)
    red = np.asarray(ACCENT[look], dtype=np.float32)
    alpha = np.where(inside, 0.35 + 0.55 * np.clip(fit, 0, 1), 0.0)[..., None]
    picture = base * (1 - alpha) + red * alpha
    # Coasts inked in.
    coast = land & ~(np.roll(land, 1, 0) & np.roll(land, -1, 0) & np.roll(land, 1, 1) & np.roll(land, -1, 1))
    picture[coast] = ink
    if sheet is not None:
        from .closer_sheets import pixels
        row, col, valid = pixels(sheet, fit.shape)
        local = np.where(valid[..., None], picture[row, col], paper)
        return Image.fromarray(np.clip(local, 0, 255).astype(np.uint8))
    rows, cols = np.nonzero(inside)
    h, w = fit.shape
    if rows.size:
        pad_r, pad_c = max(4, h // 12), max(6, w // 12)
        top, bottom = max(0, rows.min() - pad_r), min(h, rows.max() + pad_r + 1)
        start, wide = _span(cols, w, pad_c, world.wraps_map)
        picture = np.roll(picture, -start, axis=1)[top:bottom, :wide]
    image = Image.fromarray(np.clip(picture, 0, 255).astype(np.uint8), "RGB")
    scale = max(1, int(900 / max(image.width, 1)))
    return image.resize((image.width * scale, image.height * scale), Image.NEAREST)


def _climate_rows(world: _World, fit: np.ndarray) -> List[Tuple[str, str]]:
    """The ground a range holds, measured: its warmth, rain, height, trees,
    biomes and realms."""
    from .biomes import BIOMES
    rw = world.range_world
    hab = rw.habitat
    inside = fit >= 0.5
    if not inside.any():
        return [(world.tr('Range'), world.tr('Nowhere on this world suits it'))]
    weights = np.asarray(rw.area, dtype=np.float64)[inside]

    def spread(values, unit, digits=0):
        picked = np.asarray(values, dtype=np.float64)[inside]
        order = np.argsort(picked)
        cumulative = np.cumsum(weights[order]) / weights.sum()
        low = picked[order][np.searchsorted(cumulative, 0.1)]
        high = picked[order][min(len(order) - 1, np.searchsorted(cumulative, 0.9))]
        mean = float(np.average(picked, weights=weights))
        return world.tr('{mean} {unit} (most of it {low} to {high})', mean=f'{mean:.{digits}f}', unit=unit, low=f'{low:.{digits}f}', high=f'{high:.{digits}f}')

    land = hab.land
    share = float(np.asarray(rw.area)[inside & land].sum() / max(np.asarray(rw.area)[land].sum(), 1e-9))
    rows = [(world.tr('Range'), world.tr('{share}% of the land', share=f'{share * 100:.1f}'))]
    rows.append((world.tr('Yearly warmth'), spread(hab.temp_annual, "°C", 1)))
    rows.append((world.tr('Coldest month'), spread(hab.temp_coldest, "°C", 1)))
    rows.append((world.tr('Rain a year'), spread(hab.precip, "mm")))
    rows.append((world.tr('Height'), spread(hab.elevation, "m")))
    rows.append((world.tr('Tree cover'), spread(np.asarray(hab.canopy) * 100, "%")))
    biome = np.asarray(rw.biome)[inside]
    counts = np.bincount(biome[(biome >= 0) & (biome < len(BIOMES))].astype(int),
                         weights=weights[(biome >= 0) & (biome < len(BIOMES))], minlength=len(BIOMES))
    if counts.sum() > 0:
        top = [f"{BIOMES[i][1].lower()} {counts[i] / counts.sum() * 100:.0f}%" for i in np.argsort(-counts)[:3]
               if counts[i] > 0]
        rows.append((world.tr('Ground'), ", ".join(top)))
    if rw.realm is not None:
        held = np.asarray(rw.realm)[inside & (np.asarray(rw.realm) >= 0)].astype(int)
        if held.size:
            names = (world.summary.get("names") or {}).get("realms") or {}
            order = np.argsort(-np.bincount(held))[:3]
            realms = [names.get(f"C{index + 1}", world.tr('Realm {number}', number=index + 1)) for index in order
                      if np.bincount(held)[index] > 0]
            rows.append((world.tr('Met in'), ", ".join(realms)))
    return rows


def _field_plate(world: _World, request: Mapping[str, Any], dpi: int) -> List[Any]:
    subject = request["subject"]
    kind, _, key = subject.partition(":")
    if not key:
        raise PropsError("Choose a creature of the bestiary or a species for the plate")
    if not os.path.isfile(os.path.join(world.dir, "world_data.npz")):
        raise FileNotFoundError("This world has no saved map data to read a range from")
    if kind == "creature":
        creature = world.creature(key)
        if creature is None:
            raise PropsError("That creature is no longer in the bestiary")
        from .bestiary import page, suitability
        name, group = creature["name"], world.tr('From the bestiary')
        fit = suitability(world.range_world, creature)
        notes = _plain(creature.get("description") or "")
        lairs = page(world.range_world, creature).get("lairs") or []
        habits = [world.tr('Makes its lair in {lair}.', lair=', '.join(lairs[:3]))] if lairs else []
    elif kind == "species":
        from .species_ranges import GROUP_LABELS, habits as species_habits
        try:
            row, fit = _species_fit(world, key)
        except (ValueError, KeyError) as exc:
            raise PropsError("That species is not in this world's catalogue") from exc
        name, group = row["name"], GROUP_LABELS.get(row.get("group"), "")
        notes = _plain(row.get("note") or "")
        habits = [str(text) for text in species_habits(row)][:3]
    else:
        raise PropsError("Choose a creature of the bestiary or a species for the plate")
    seed = zlib.crc32(f"{request['seed']}:{subject}".encode())
    size = PAPERS[request["paper"]]
    sheet = _Sheet(size, request["look"], seed, dpi, request["font"])
    w, h = size
    margin = 0.6
    sheet.box(margin - 0.15, margin - 0.15, w - 2 * margin + 0.3, h - 2 * margin + 0.3, 0.8)
    number = random.Random(seed).randint(3, 96)
    sheet.text(margin, margin, world.tr('Plate {number}', number=number), 10, "italic")
    sheet.text(w - margin, margin, world.name, 10, "italic", anchor="ra")
    face, points = sheet.fit(name, w - 2 * margin, 34, "display")
    sheet.text(w / 2, margin + 0.3, name, face=face, anchor="ma")
    y = margin + 0.3 + points * 1.3 / 72.0
    sheet.text(w / 2, y, group, 11, "italic", anchor="ma")
    y += 0.35
    # The sketch area: a framed space with faint guides.
    sketch_h = (h - 2 * margin) * 0.36
    sheet.box(margin, y, w - 2 * margin, sketch_h, 1.2)
    guide = (196, 180, 150) if request["look"] != "clean" else (215, 210, 200)
    for step in range(1, 8):
        gx = margin + (w - 2 * margin) * step / 8
        sheet.dashed((gx, y + 0.1), (gx, y + sketch_h - 0.1), guide, 0.4)
    for step in range(1, 5):
        gy = y + sketch_h * step / 5
        sheet.dashed((margin + 0.1, gy), (w - margin - 0.1, gy), guide, 0.4)
    if kind == "creature":
        art = _creature_picture(world.dir, creature, sheet.ink, 512)
        sheet.paste(art, margin + 0.4, y + 0.12, w - 2 * margin - 0.8, sketch_h - 0.53)
    sheet.text(margin + 0.1, y + sketch_h - 0.22, world.tr('Drawn from life'), 8, "italic", fill=(130, 112, 90))
    # A scale bar under the sketch, in centimetres.
    bar_x = w - margin - 2.1
    for index in range(5):
        fill = sheet.ink if index % 2 == 0 else None
        sheet.box(bar_x + index * 0.3937, y + sketch_h - 0.2, 0.3937, 0.06, 0.5, fill=fill)
    sheet.text(bar_x + 1.97, y + sketch_h - 0.12, "5 cm", 7, "body", anchor="ra")
    y += sketch_h + 0.22
    # The range across the page, then its country beside the notes.
    from .closer_sheets import open_sheet
    local = open_sheet(world.dir, request["scope"]) if request.get("scope") else None
    heading = world.tr('Where it is found')
    if local:
        heading += " · " + local.name
    face, _ = sheet.fit(heading, w - 2 * margin, 11, "display")
    sheet.text(margin, y, heading, face=face)
    range_picture = _range_crop(world, fit, request["look"], local)
    col_w = (w - 2 * margin - 0.3) / 2
    rows = _climate_rows(world, fit)
    # The map gives way to the facts under it, so that none is left off.
    small = sheet.face(8.5, "body")
    lines = sum(len(sheet.wrap(value, col_w - 1.05, small)) for _label, value in rows) + sum(
        len(sheet.wrap(text, col_w, sheet.face(8.5, "italic"))) for text in habits)
    facts = lines * 8.5 * 1.28 / 72.0 + 0.05 * (len(rows) + len(habits)) + 0.6
    room = h - margin - 0.1 - facts - (y + 0.28)
    lx, ly, lw, lh = sheet.paste(range_picture, margin, y + 0.28, w - 2 * margin,
                                 max(1.2, min(2.9, h * 0.25, room)), align="top")
    sheet.box(lx, ly, lw, lh, 0.8)
    y = ly + lh + 0.25
    sheet.text(margin, y, world.tr('Its country') + (' · ' + world.name if local else ''), 11, "display")
    cy = y + 0.3
    sheet.box(margin, cy - 0.06, col_w, 0.02, 0.4, fill=sheet.ink)
    limit = h - margin - 0.1
    for label_text, value in rows:
        sheet.text(margin, cy, label_text, 8.5, "italic")
        cy = sheet.para(margin + 1.05, cy, col_w - 1.05, value, 8.5, "body", limit=limit)
        cy += 0.05
    for text in habits:
        cy = sheet.para(margin, cy + 0.04, col_w, text, 8.5, "italic", limit=limit)
    x2 = margin + col_w + 0.3
    if notes or request["note"]:
        sheet.text(x2, y, world.tr('Notes'), 11, "display")
        sheet.box(x2, y + 0.24, col_w, 0.02, 0.4, fill=sheet.ink)
        text = " ".join(part for part in (notes, request["note"]) if part)
        ny = sheet.para(x2, y + 0.3, col_w, text, 9.5, "body", limit=limit)
    else:
        ny = y + 0.3
    # Ruled lines for the naturalist's own notes, to the foot of the page.
    ny += 0.2
    while ny + 0.3 < limit:
        sheet.dashed((x2, ny + 0.22), (x2 + col_w, ny + 0.22), guide, 0.4)
        ny += 0.3
    return [sheet]


# ---------------------------------------------------------------------------
# The GM screen
# ---------------------------------------------------------------------------

def dice_table(rows: Sequence[Mapping[str, Any]], max_rows: int = 12) -> Tuple[int, List[Tuple[str, str]]]:
    """A weighted table as a die and its faces: the smallest die with a
    face for every row, each row's faces in proportion to its weight."""
    rows = [row for row in rows if str(row.get("text") or "").strip()][:max_rows]
    if not rows:
        return 0, []
    total = sum(max(1, int(row.get("weight") or 1)) for row in rows)
    # A die as large as the weights when one is, so each weight is its
    # faces; else the smallest with a face for every row.
    die = next((side for side in DICE if side >= total), None) or next(
        (side for side in DICE if side >= len(rows)), 20)
    out, at, spent = [], 1, 0.0
    for index, row in enumerate(rows):
        spent += max(1, int(row.get("weight") or 1))
        last = die if index == len(rows) - 1 else max(at, min(die - (len(rows) - 1 - index), round(spent / total * die)))
        faces = str(at) if last == at else f"{at}–{last}"
        out.append((faces, _plain(row["text"])))
        at = last + 1
    return die, out


def _scope(world: _World, place: Mapping[str, Any]) -> Tuple[Dict[str, Any], Optional[np.ndarray]]:
    """The realm (or the ground) a place stands in, as a roll table's scope."""
    from .biomes import BIOMES
    try:
        with np.load(os.path.join(world.dir, "world_data.npz"), allow_pickle=False) as data:
            biome = np.asarray(data["biome_id"])
            realm = np.asarray(data["realm"]) if "realm" in data.files else None
    except (OSError, ValueError, KeyError):
        return {"id": "", "name": "", "biomes": [], "places": []}, None
    h, w = biome.shape
    row = min(h - 1, max(0, int((90 - place["lat"]) / 180 * h)))
    col = int((place["lon"] + 180) % 360 / 360 * w) % w
    if realm is not None and realm[row, col] >= 0:
        mask = realm == realm[row, col]
    else:
        mask = biome == biome[row, col]
    lats = 90 - (np.arange(h) + .5) * 180 / h
    area = np.broadcast_to(np.cos(np.radians(lats))[:, None], (h, w))
    valid = mask & (biome >= 0) & (biome < len(BIOMES))
    counts = np.bincount(biome[valid].astype(int), weights=area[valid], minlength=len(BIOMES))
    biomes = [{"id": BIOMES[i][0], "name": BIOMES[i][1], "share": float(counts[i] / max(counts.sum(), 1e-9))}
              for i in np.argsort(-counts) if counts[i] > 0]
    near = sorted(world.places, key=lambda other: _degrees(other["lat"], other["lon"], place["lat"], place["lon"]))
    return {"id": "", "name": str(place.get("realm") or ""), "biomes": biomes,
            "places": [other["name"] for other in near[1:3]]}, mask


def _season(world: _World, lat: float) -> str:
    phase = (world.absolute_day % world.year_days) / world.year_days
    seasons = ("spring", "summer", "autumn", "winter")
    index = int(phase * 4) % 4
    return seasons[(index + 2) % 4] if lat < 0 else seasons[index]


def _roll_rows(world: _World, place: Mapping[str, Any], kind: str) -> Tuple[str, List[Mapping[str, Any]]]:
    """A roll table for where the place stands: the author's own, else the
    roll tables' suggestions for its ground."""
    try:
        from .roll_tables import table_at
        table = table_at(world.dir, kind, place["lat"], place["lon"])
    except (OSError, ValueError, KeyError, TypeError):
        table = None
    if table:
        return str(table.get("title") or ""), list(table["entries"])
    scope, mask = _scope(world, place)
    try:
        if kind == "weather":
            from .roll_table_templates import _weather
            return "", _weather(world.dir, scope, (place["lat"], place["lon"]), _season(world, place["lat"]))
        from .roll_table_templates import prompts
        rows = list(prompts(kind, scope))
        if mask is not None and kind == "encounters":
            from .bestiary import encounter_rows
            rows = encounter_rows(world.dir, mask) + rows
        return "", rows
    except (OSError, ValueError, KeyError, TypeError):
        return "", []


def _travel_table(world: _World, place: Mapping[str, Any], count: int = TRAVEL_TOWNS) -> Optional[Dict[str, Any]]:
    """Days between the place and the towns nearest it (world/distance_chart.py)."""
    try:
        from .distance_chart import chart
        near = sorted(world.places, key=lambda other: _degrees(other["lat"], other["lon"], place["lat"], place["lon"]))
        ids = [row["id"] for row in near[:count]]
        if len(ids) < 2:
            return None
        return chart(world.dir, ids=ids, modes=["foot", "horse"])
    except (OSError, ValueError, KeyError, LookupError, TypeError):
        return None


def _panel_head(sheet: _Sheet, x: float, y: float, width: float, words: str) -> float:
    sheet.text(x + width / 2, y, words.upper(), 10, "display", anchor="ma", fill=sheet.accent)
    y += 0.2
    sheet.rule(x, y, x + width, 0.6)
    return y + 0.08


def _gm_calendar(sheet, world, place, x, y, width, bottom) -> float:
    y = _panel_head(sheet, x, y, width, world.tr('The calendar'))
    date = world.date(place["lat"], place["lon"])
    if date["text"]:
        y = sheet.para(x, y, width, world.tr('Today: {date}', date=date['text']), 8.5, "italic", limit=bottom)
    design = next((row for row in world.calendars if row.get("id") == date.get("calendar")), None) or (
        world.calendars[0] if world.calendars else None)
    if world.calendar:
        from .calendar import describe
        for text in describe(world.calendar)[:2]:
            y = sheet.para(x, y, width, str(text), 7.5, "body", limit=bottom)
    if design:
        y += 0.05
        sheet.text(x, y, str(design.get("name") or ""), 8.5, "display")
        y += 0.2
        months = design.get("months") or []
        half = (len(months) + 1) // 2
        for index in range(half):
            for column, number in enumerate((index, index + half)):
                if number < len(months):
                    month = months[number]
                    sheet.text(x + column * width / 2, y, f"{number + 1}. {month.get('name')}", 7.5,
                               "body")
                    sheet.text(x + (column + 1) * width / 2 - 0.08, y, str(month.get("season") or "")[:3], 7,
                               "italic", anchor="ra")
            y += 0.15
        days = [str(row.get("name") or "") for row in design.get("weekdays") or []]
        if days:
            y = sheet.para(x, y + 0.04, width, world.tr('Days of the week:') + ' ' + ", ".join(days), 7.5, "italic", limit=bottom)
        feasts = [row for row in design.get("festivals") or [] if row.get("recurrence") == "yearly"][:10]
        if feasts:
            sheet.text(x, y + 0.05, world.tr('Feasts'), 8.5, "display")
            y += 0.25
            for row in feasts:
                if y + 0.15 > bottom:
                    break
                face = sheet.face(7.5, "body")
                sheet.text(x, y, str(row.get("name") or ""), face=face)
                sheet.text(x + width, y, str(row.get("date") or ""), face=face, anchor="ra")
                y += 0.15
    return y


def _gm_travel(sheet, world, place, x, y, width, bottom) -> float:
    y = _panel_head(sheet, x, y, width, world.tr('Days of travel'))
    found = _travel_table(world, place)
    if not found:
        return sheet.para(x, y, width, world.tr('No towns near enough to reckon between.'), 8, "italic")
    towns = found["towns"]
    days = {(row["a"], row["b"]): row["days"] for row in found["pairs"]}
    days.update({(row["b"], row["a"]): row["days"] for row in found["pairs"]})
    n = len(towns)
    label_w = min(1.15, width * 0.38)
    cell = (width - label_w) / max(1, n)
    for index, town in enumerate(towns):
        face, _p = sheet.fit(town["name"], label_w - 0.05, 7.5, "body")
        sheet.text(x, y + 0.2 + index * 0.2, town["name"], face=face)
        sheet.text(x + label_w + (index + 0.5) * cell, y, str(index + 1), 7.5, "display", anchor="ma")
    sheet.text(x + label_w - 0.03, y, world.tr('on foot / horse'), 6, "italic", anchor="ra")
    for i, a in enumerate(towns):
        for j, b in enumerate(towns):
            cx = x + label_w + (j + 0.5) * cell
            cy = y + 0.2 + i * 0.2
            if i == j:
                sheet.text(cx, cy, "·", 7, "body", anchor="ma")
                continue
            value = days.get((a["id"], b["id"])) or {}
            mode = "foot" if j > i else "horse"
            figure = value.get(mode)
            sheet.text(cx, cy, "—" if figure is None else f"{figure:.0f}" if figure >= 10 else f"{figure:.1f}",
                       7, "body" if mode == "foot" else "italic", anchor="ma")
    y += 0.25 + n * 0.2
    y = sheet.para(x, y, width, world.tr("Days on foot above the line, by horse below; the numbers head the towns' columns."),
                   6.5, "italic", limit=bottom)
    for index, town in enumerate(towns):
        if y + 0.14 > bottom:
            break
        sheet.text(x, y, f"{index + 1} {town['name']}", 6.5, "body")
        y += 0.13
    return y


def _gm_coins(sheet, world, place, x, y, width, bottom) -> float:
    realm = world.realm_near(place)
    y = _panel_head(sheet, x, y, width, world.tr('Coin and prices'))
    coins = world.coinage(realm)
    if coins:
        sheet.text(x, y, world.tr('The coins of the {realm}', realm=coins['realm']['name']), 8, "italic")
        y += 0.18
        for row in coins["coins"]:
            face = sheet.face(7.5, "body")
            sheet.text(x, y, f"{row['name']} ({world.tr(row['metal'])})", face=face)
            next_coin = world.tr('= {number} of the next', number=row['of_next']) if row.get("of_next") else world.tr('the smallest')
            sheet.text(x + width, y, next_coin, face=face, anchor="ra")
            y += 0.15
        y += 0.06
    prices = world.prices(place)
    if prices:
        sheet.text(x, y, world.tr('At {market}', market=prices['market']['name']), 8, "italic")
        y += 0.18
        rows = [(world.tr(row["what"]), row["price"]) for row in prices.get("costs") or []]
        rows += [(world.tr(row["label"]), row["price"]) for row in prices.get("goods") or []
                 if row.get("category") == "staples"][:8]
        for what, price in rows:
            if y + 0.15 > bottom:
                break
            face = sheet.face(7, "body")
            label_w = width * 0.55
            trimmed = what[0].upper() + what[1:]
            while sheet.measure(trimmed, face) > sheet.px(label_w) and len(trimmed) > 6:
                trimmed = trimmed[:-2]
            sheet.text(x, y, trimmed if trimmed == what[0].upper() + what[1:] else trimmed.rstrip() + "…", face=face)
            sheet.text(x + width, y, str(price), face=face, anchor="ra")
            y += 0.14
    if not coins and not prices:
        y = sheet.para(x, y, width, world.tr('This town keeps no market.'), 8, "italic")
    return y


def _gm_table(sheet, world, place, x, y, width, bottom, kind, heading) -> float:
    title, rows = _roll_rows(world, place, kind)
    y = _panel_head(sheet, x, y, width, heading)
    die, faces = dice_table(rows, 10 if kind == "weather" else 12)
    if not faces:
        return sheet.para(x, y, width, world.tr('No table for this ground yet.'), 8, "italic")
    sheet.text(x, y, world.tr('Roll d{die}', die=die) + (f" · {title}" if title else ""), 7.5, "italic")
    y += 0.17
    for number, text in faces:
        if y + 0.14 > bottom:
            break
        sheet.text(x, y, number, 7, "display")
        y = sheet.para(x + 0.38, y, width - 0.38, text, 7, "body", leading=1.18, limit=bottom)
        y += 0.02
    return y


def _gm_screen(world: _World, request: Mapping[str, Any], dpi: int) -> List[Any]:
    place = _require_place(world, request)
    realm = world.realm_near(place)
    seed = zlib.crc32(f"{request['seed']}:screen:{place['id']}".encode())
    page_w, page_h = PAPERS[request["paper"]]
    size = (page_h, page_w)
    panels = request["panels"]
    margin = 0.35
    gm = _Sheet(size, request["look"], seed, dpi, request["font"])
    w, h = size
    width = (w - 2 * margin) / panels
    strip_h = 1.25
    bottom = h - margin - strip_h - 0.15
    sections = [[_gm_calendar], [_gm_travel], [_gm_coins],
                [lambda *a: _gm_table(*a, kind="weather", heading=world.tr('Weather')),
                 lambda *a: _gm_table(*a, kind="encounters", heading=world.tr('Encounters'))]]
    if panels == 3:
        sections = [sections[0], sections[1] + sections[2], sections[3]]
    for index, group in enumerate(sections):
        x = margin + index * width + 0.12
        y = margin
        for draw in group:
            y = draw(gm, world, place, x, y, width - 0.24, bottom) + 0.15
        if index:
            gm.vline(margin + index * width, margin, h - margin, 0.6, fill=(150, 136, 116), dashed=True)
    picture = _map_picture(world.dir)
    if picture is not None:
        band, sx, sy = _strip(picture, place["lat"], place["lon"], (w - 2 * margin) / strip_h, request["look"], wraps=world.wraps_map)
        lx, ly, lw, lh = gm.paste(band, margin, h - margin - strip_h, w - 2 * margin, strip_h)
        gm.box(lx, ly, lw, lh, 0.8)
        _star(gm, lx + lw * sx, ly + lh * sy, 0.07, gm.accent)
    # The players' face: the world map, the realm's arms and its name.
    players = _Sheet(size, request["look"], seed + 1, dpi, request["font"])
    players.ornament_frame(margin)
    face, points = players.fit(world.name, w - 2 * margin - 0.6, 40, "display")
    players.text(w / 2, margin + 0.25, world.name, face=face, anchor="ma")
    top = margin + 0.35 + points * 1.3 / 72.0
    if picture is not None:
        band, sx, sy = _strip(picture, 0.0, place["lon"], 2.0, request["look"], wraps=world.wraps_map)
        lx, ly, lw, lh = players.paste(band, margin + 0.3, top, w - 2 * margin - 0.6, h - top - margin - 0.9)
        players.box(lx, ly, lw, lh, 0.8)
    for index in range(1, panels):
        players.vline(margin + index * width, margin, h - margin, 0.6, fill=(150, 136, 116), dashed=True)
    arms = _arms_picture(world.arms.get(str((realm or {}).get("id") or "")), int(players.px(0.6)))
    if arms is not None:
        players.paste(arms, w / 2 - 0.3, h - margin - 0.8, 0.6, 0.65)
    return [gm, players]


# ---------------------------------------------------------------------------
# Standees
# ---------------------------------------------------------------------------

def _standee_pieces(world: _World, request: Mapping[str, Any]) -> List[Dict[str, Any]]:
    pieces: List[Dict[str, Any]] = []
    if request["characters"]:
        people = world.characters
        if request["met"] and world.campaign is not None:
            from .player_vault import known_characters
            people, _strangers = known_characters(world.dir, world.campaign)
        for person in people:
            fields = person.get("fields") or {}
            pieces.append({"name": person["name"], "line": str(fields.get("role") or fields.get("culture") or ""),
                           "arms": world.house_arms.get(person["name"].casefold()), "size": "medium"})
    if request["creatures"]:
        for creature in world.creatures:
            size = "huge" if creature["danger"] >= 5 else "large" if creature["danger"] >= 4 else "medium"
            pieces.append({"name": creature["name"], "line": world.tr("Danger {rating} of 5", rating=int(creature["danger"])),
                           "size": size, "creature": creature, "world_dir": world.dir})
    if request["banners"]:
        for realm in world.realms:
            spec = world.arms.get(str(realm["id"]))
            if spec:
                pieces.append({"name": str(realm.get("name") or ""), "line": "", "arms": spec,
                               "size": "medium", "banner": True})
    return pieces


def _figure(sheet: _Sheet, piece: Mapping[str, Any], x: float, y: float, w: float, h: float, rotate: bool) -> None:
    """One face of a standee, drawn upright (or turned for the back)."""
    from PIL import Image, ImageDraw
    scale = sheet.dpi
    face = Image.new("RGBA", (max(1, round(w * scale)), max(1, round(h * scale))), (0, 0, 0, 0))
    pen = ImageDraw.Draw(face)
    ink = sheet.ink
    fw, fh = face.size
    pen.rectangle([2, 2, fw - 3, fh - 3], outline=ink, width=max(1, round(scale / 72)))
    if piece.get("banner"):
        # A pole and its flag.
        pen.line([(fw * 0.18, fh * 0.06), (fw * 0.18, fh * 0.7)], fill=ink, width=max(2, round(scale / 40)))
        arms = _arms_picture(piece.get("arms"), int(fw * 0.62))
        if arms is not None:
            arms.thumbnail((int(fw * 0.66), int(fh * 0.5)))
            face.paste(arms, (int(fw * 0.22), int(fh * 0.1)), arms)
    elif piece.get("arms"):
        arms = _arms_picture(piece["arms"], int(fw * 0.6))
        if arms is not None:
            arms.thumbnail((int(fw * 0.62), int(fh * 0.45)))
            face.paste(arms, ((fw - arms.width) // 2, int(fh * 0.12)), arms)
    else:
        # A silhouette: a head and shoulders for a person, a rearing hump
        # for a creature, in the ink of the look.
        if piece.get("creature"):
            size = max(8, round(fw * 0.78))
            art = _creature_picture(piece["world_dir"], piece["creature"], ink, size)
            art.thumbnail((size, max(1, round(fh * 0.64))))
            face.alpha_composite(art.convert("RGBA"), ((fw - art.width) // 2, round(fh * 0.38 - art.height / 2)))
        else:
            pen.ellipse([fw * 0.36, fh * 0.12, fw * 0.64, fh * 0.32], fill=ink)
            pen.polygon([(fw * 0.22, fh * 0.72), (fw * 0.32, fh * 0.36), (fw * 0.68, fh * 0.36),
                         (fw * 0.78, fh * 0.72)], fill=ink)
    name = piece["name"]
    size = fh * 0.085
    font = _font(size, sheet.heading)
    while fallback_text_length(pen, name, font) > fw * 0.9 and size > 8:
        size *= 0.9
        font = _font(size, sheet.heading)
    draw_fallback_text(pen, (fw / 2, fh * 0.8), name, font, ink, anchor="mm")
    if piece.get("line"):
        small = _font(max(7, fh * 0.055), "italic")
        line = piece["line"]
        while fallback_text_length(pen, line, small) > fw * 0.9 and len(line) > 4:
            line = line[:-2]
        draw_fallback_text(pen, (fw / 2, fh * 0.9), line, small, ink, anchor="mm")
    sheet.labels.append(name)
    if rotate:
        face = face.rotate(180)
    sheet.image.paste(face, (round(sheet.px(x)), round(sheet.px(y))), face)


def _standees(world: _World, request: Mapping[str, Any], dpi: int) -> List[Any]:
    pieces = _standee_pieces(world, request)
    if not pieces:
        raise PropsError("There is nothing to stand up yet: no character pages, creatures or realm arms")
    seed = zlib.crc32(f"{request['seed']}:standees".encode())
    size = PAPERS[request["paper"]]
    w, h = size
    margin = 0.45
    gap = 0.12
    mm = 1 / 25.4
    sheets: List[_Sheet] = []
    sheet = None
    x = y = row_h = 0.0
    cut = (150, 140, 128)
    fold = (176, 120, 100)
    for piece in pieces:
        piece_w, figure_h = (value * mm for value in STANDEE_MM[piece["size"]])
        tab = TAB_MM * mm
        piece_h = 2 * tab + 2 * figure_h
        if sheet is None or x + piece_w > w - margin:
            x = margin
            y += row_h + gap if sheet is not None else 0
            row_h = 0.0
        if sheet is None or y + piece_h > h - margin:
            sheet = _Sheet(size, request["look"], seed + len(sheets), dpi, request["font"])
            sheet.text(margin, margin * 0.45, world.tr('{world} — standees · cut on the grey line, fold on the dashes', world=world.name),
                       8, "italic")
            sheets.append(sheet)
            x, y, row_h = margin, margin + 0.1, 0.0
        # Cut line round the strip, folds between its parts.
        sheet.box(x, y, piece_w, piece_h, 0.6, outline=cut)
        for at in (tab, tab + figure_h, tab + 2 * figure_h):
            sheet.dashed((x, y + at), (x + piece_w, y + at), fold, 0.6)
        _figure(sheet, piece, x, y + tab + figure_h, piece_w, figure_h, rotate=False)
        _figure(sheet, piece, x, y + tab, piece_w, figure_h, rotate=True)
        for at in (y + tab / 2, y + piece_h - tab / 2):
            sheet.text(x + piece_w / 2, at, world.tr('base'), 6, "italic", anchor="mm", fill=(150, 136, 116))
        x += piece_w + gap
        row_h = max(row_h, piece_h)
    return sheets


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def _personal_page(world: _World, request: Mapping[str, Any], dpi: int) -> List[Any]:
    person = world.character(request["subject"].removeprefix("character:"))
    if not person:
        raise PropsError(world.tr("Choose a character page first."))
    fields = person.get("fields") or {}
    place = world.place(request["place"])
    home = fields.get("home") or (place or {}).get("name") or world.name
    realm = next((row for row in world.realms if fields.get("realm") in (row["id"], row["name"])),
                 world.realm_near(place) if place else None)
    size = PAPERS[request["paper"]]
    sheet = _Sheet(size, request["look"], request["seed"], dpi, request["font"])
    w, h = size
    diary = request["kind"] == "diary"
    sheet.ornament_frame(0.35)
    title = world.tr("Diary of {name}" if diary else "A letter from {name}", name=person["name"])
    y = sheet.para(0.8, 0.8, w - 1.6, title, 22, "display", leading=1.1)
    when = world.date((place or {}).get("lat"), (place or {}).get("lon"))["text"]
    sheet.text(0.8, y + 0.2, " · ".join(filter(None, (home, when))), 10, "italic")
    sheet.rule(0.8, y + 0.5, w - 0.8)
    y += 0.85
    if not diary:
        y = sheet.para(0.9, y, w - 1.8, world.tr("My dear friend,"), 14, "italic") + 0.2
    body = world.character_text(person)
    quotes = re.findall(r'["“«]([^"”»\n]{3,800})["”»]', body)
    # Authors can supply the actual letter, or leave it to the character's
    # recorded speech. Never attribute a third-person dossier to its speaker.
    lines = [request["note"]] if request["note"] else quotes[:3]
    if not lines:
        key = ("I am writing this down in {place} while the day is still fresh." if diary
               else "I am sending this from {place}. I hope it finds you well.")
        lines.append(world.tr(key, place=home))
        if fields.get("role"):
            lines.append(world.tr("My work as {role} keeps me here for now.", role=fields["role"]))
    for line in lines:
        y = sheet.para(0.9, y, w - 1.8, line, 13.5, leading=1.5, limit=h - 2.1) + 0.15
    if not diary:
        sheet.text(0.9, h - 2.1, world.tr("Yours,"), 12, "italic")
    face = world.script_face(realm, sheet.dpi * 0.32, fields.get("tongue") or "") if request["script"] else None
    if face and sheet.measure(person["name"], face) <= sheet.px(w - 1.8):
        sheet.text(0.9, h - 1.65, person["name"], face=face)
        sheet.text(0.9, h - 1.15, person["name"], 9)
    else:
        face, _ = sheet.fit(person["name"], w - 1.8, 20, "italic")
        sheet.text(0.9, h - 1.65, person["name"], face=face)
    return [sheet]


def _cargo_manifest(world: _World, request: Mapping[str, Any], dpi: int) -> List[Any]:
    place = next((p for p in world.ports if p["id"] == request["place"]), None)
    if not place:
        raise PropsError(world.tr("Choose a trading port first."))
    from .markets import label
    size = PAPERS[request["paper"]]
    w, h = size
    positions = (0.75, w * 0.47, w * 0.77)

    def page_header():
        sheet = _Sheet(size, request["look"], request["seed"], dpi, request["font"])
        sheet.ornament_frame(0.4)
        y = sheet.para(0.75, 0.8, w - 1.5, world.tr("Ship’s manifest"), 27, "display")
        y = sheet.para(0.75, y + 0.15, w - 1.5, world.tr("Port of {place}", place=place["name"]), 16, "italic")
        y += 0.45
        for x, key in zip(positions, ("Cargo", "Origin", "Route")):
            sheet.text(x, y, world.tr(key), 11, "display")
        y += 0.28
        sheet.rule(0.75, y, w - 0.75, 1.3)
        return sheet, y

    sheet, y = page_header()
    sheets = [sheet]
    market = world.market_record(place)
    entries = [(good, row) for good, row in sorted((market.get("prices") or {}).items())
               if isinstance(row, Mapping) and row.get("from_name")]
    for good, row in entries:
        if y + 0.6 > h - 2:
            sheet, y = page_header()
            sheets.append(sheet)
        sea = any(str(edge).startswith("sea_lane") for edge in row.get("path_ids") or [])
        route = world.tr("Local") if row["from_name"] == market.get("name") else world.tr("by sea" if sea else "by land")
        values = (world.tr(label(good)), row["from_name"], route)
        widths = (positions[1]-positions[0]-0.15, positions[2]-positions[1]-0.15, w-positions[2]-0.75)
        y = max(sheet.para(x, y + 0.13, width, str(value), 10) for x, width, value in zip(positions, widths, values))
        sheet.rule(0.75, y + 0.05, w - 0.75, 0.35)
    if not entries:
        sheet.para(0.75, y + 0.2, w - 1.5, world.tr("No cargo is recorded at this port."), 11, "italic")
    if request["note"]:
        sheet.para(0.75, h - 1.7, w - 1.5, request["note"], 9, limit=h - 0.65)
    return sheets


def _map_fragment(world: _World, request: Mapping[str, Any], dpi: int) -> List[Any]:
    place = _require_place(world, request)
    picture = _map_picture(world.dir)
    if picture is None:
        raise PropsError(world.tr("This world has no saved map to print."))
    size = PAPERS[request["paper"]]
    sheet = _Sheet(size, request["look"], request["seed"], dpi, request["font"])
    w, h = size
    sheet.ornament_frame(0.4)
    y = sheet.para(0.7, 0.85, w - 1.4, world.tr("Map fragment"), 24, "display")
    y = sheet.para(0.7, y + 0.12, w - 1.4, place["name"], 16, "italic") + 0.3
    band, xmark, ymark = _strip(picture, place["lat"], place["lon"], (w - 1.4) / (h * 0.57),
                                request["look"], span=0.12 + (request["seed"] % 8) * 0.015, wraps=world.wraps_map)
    x, y, width, height = sheet.paste(band, 0.7, y, w - 1.4, h * 0.57)
    sheet.box(x, y, width, height)
    _star(sheet, x + width * xmark, y + height * ymark, 0.1, sheet.accent)
    sheet.para(0.7, y + height + 0.25, w - 1.4, request["note"] or world.name, 11, "italic", limit=h - 0.6)
    return [sheet]


BUILDERS = {"broadsheet": _broadsheet, "decree": _decree, "wanted": _wanted, "field_plate": _field_plate,
            "gm_screen": _gm_screen, "standees": _standees, "letter": _personal_page, "diary": _personal_page,
            "manifest": _cargo_manifest, "fragment": _map_fragment}


def build(world_dir: str, request: Mapping[str, Any]) -> Dict[str, Any]:
    """The prop's pages and every word printed on them."""
    if not os.path.isfile(os.path.join(world_dir, "world_lore.json")) and request["kind"] != "field_plate":
        raise FileNotFoundError("This world has no saved lore to print props from")
    world = _World(world_dir, request.get("campaign") or "")
    world.language = language(request.get("lang"))
    dpi = PREVIEW_DPI if request.get("preview") else DPI
    sheets = BUILDERS[request["kind"]](world, request, dpi)
    return {"pages": [sheet.image for sheet in sheets], "labels": [word for sheet in sheets for word in sheet.labels],
            "dpi": dpi}


def render(world_dir: str, request: Mapping[str, Any]) -> bytes:
    """The prop as the file the request asks for: a PNG of its first page,
    or every page as one PDF."""
    built = build(world_dir, request)
    pages = built["pages"]
    out = io.BytesIO()
    if request["format"] == "png" or request.get("preview"):
        pages[0].save(out, format="PNG", dpi=(built["dpi"], built["dpi"]))
    else:
        pages[0].save(out, format="PDF", save_all=True, append_images=pages[1:], resolution=built["dpi"],
                      title=download_name(request), author="CartoVox", creator="CartoVox")
    return out.getvalue()


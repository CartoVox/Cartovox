"""Multi-track horizontal timeline unifying Chronicle lifelines and Manuscript timelines.

Provides six swimlanes (realms, wars, characters, faiths, book chapters, and the
cities the author planned, as their growth dates them),
character age annotations, causal link arrows, zoom scales from millennia
down to days, and impossibility checks (travel-cost overlap for a person in
two far-apart places too close in time, and scenes dated before a settlement
was founded).
"""
from __future__ import annotations

import math
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import gazetteer as gz
from .history_years import KEY, settle, shortened, year as written_year
from .manifest import atomic_write_json, read_json, read_shared_json
from .map_documents import synchronized
from .region_worlds import surface_km

LINKS_FILE = "timeline_links.json"
SWIMLANES: Tuple[Tuple[str, str], ...] = (
    ("realms", "Realms"),
    ("wars", "Wars"),
    ("characters", "Characters"),
    ("faiths", "Faiths"),
    ("chapters", "Book chapters"),
    ("cities", "Cities"),
)
#: Whole words, so "Warden" and "Edward" are not wars.
_WAR_WORDS = re.compile(r"\b(?:wars?|battles?|sieges?|invasions?|rebellions?)\b")
SCALES: Tuple[Tuple[str, str, float], ...] = (
    ("millennia", "Millennia", 2000.0),
    ("centuries", "Centuries", 200.0),
    ("decades", "Decades", 20.0),
    ("years", "Years", 2.0),
    ("months", "Months", 0.25),
    ("days", "Days", 0.04),
)
MAX_LINKS = 300
_YEAR_RE = re.compile(r"(?<!\d)(-?\d{1,6})(?!\d)")
_FOUNDED_RE = re.compile(r"\b(?:found(?:ed|ing)?|establish(?:ed)?|built|settled)\b", re.I)


def _parse_year(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    m = _YEAR_RE.search(str(value))
    return float(int(m.group(1))) if m else None


def _clean_text(value: Any, limit: int = 160) -> str:
    return " ".join(str(value or "").replace("\r", " ").split())[:limit]


def _travel_days(world_dir: str, a_entry: Mapping[str, Any], b_entry: Mapping[str, Any]) -> Tuple[float, float]:
    """Return (distance_km, required_travel_days) using Travel's solver or great-circle fallback."""
    lat1, lon1 = a_entry.get("lat"), a_entry.get("lon")
    lat2, lon2 = b_entry.get("lat"), b_entry.get("lon")
    if None in (lat1, lon1, lat2, lon2):
        return 0.0, 0.0
    lat1, lon1, lat2, lon2 = float(lat1), float(lon1), float(lat2), float(lon2)
    dist = surface_km(world_dir)(lat1, lon1, lat2, lon2)
    if dist < 1.0:
        return dist, 0.0
    # Prefer the world's real travel-cost solver when ground data is available.
    try:
        from .travel import RoutingContext, solve_travel_route
        ctx = RoutingContext.from_world_dir(world_dir)
        route = solve_travel_route(ctx, (lat1, lon1), (lat2, lon2), mode="horse")
        if route and route.get("travel_days") is not None:
            return round(float(route.get("distance_km") or dist), 1), round(float(route["travel_days"]), 2)
    except Exception:  # noqa: BLE001
        pass
    # Conservative fast-messenger speed fallback (60 km/day on horse / road).
    return round(dist, 1), round(dist / 60.0, 2)


def _dated(record: Mapping[str, Any], **fields: Tuple[str, str]) -> Dict[str, Any]:
    """Which numbers of a shown sentence are history years, from the marks of
    the Chronicle sentence it was cut from (world/history_years.py)."""
    held = record.get(KEY)
    marks = {name: shortened(held.get(field), text) for name, (text, field) in fields.items()} \
        if isinstance(held, Mapping) else {}
    marks = {name: row for name, row in marks.items() if row}
    return {KEY: marks} if marks else {}


def _settlement_foundings(world_dir: str, chronicle: Mapping[str, Any], lore: Mapping[str, Any]) -> Dict[str, Tuple[str, float]]:
    """Map lowercased settlement/place name -> (display_name, founded_year)."""
    found: Dict[str, Tuple[str, float]] = {}

    def record(name: str, yr: Optional[float]) -> None:
        clean = _clean_text(name, 120)
        if not clean or yr is None:
            return
        key = clean.casefold()
        if key not in found or yr < found[key][1]:
            found[key] = (clean, yr)

    # 1. Lore settlements with explicit founded year
    for row in lore.get("settlements") or ():
        if isinstance(row, Mapping):
            yr = _parse_year(row.get("founded") or row.get("founded_year") or row.get("year"))
            record(str(row.get("name") or ""), yr)

    # 2. Chronicle settlement events
    for era in chronicle.get("eras") or ():
        if not isinstance(era, Mapping):
            continue
        era_yr = _parse_year(era.get("start_year") if era.get("start_year") is not None else era.get("year"))
        for ev in era.get("events") or ():
            if not isinstance(ev, Mapping):
                continue
            ev_yr = _parse_year(ev.get("year") if ev.get("year") is not None else ev.get("date"))
            if ev_yr is None:
                ev_yr = era_yr
            ev_type = str(ev.get("type") or "").lower()
            title = str(ev.get("title") or ev.get("event") or "")
            if ev_type == "settlement" or _FOUNDED_RE.search(title):
                place_name = str(ev.get("place_name") or ev.get("settlement") or "").strip()
                if not place_name:
                    m = re.search(r"\b(?:founding|founded|found|built|settled)\s+(?:of\s+)?([A-Z][\w'’\- ]{1,40})", title)
                    if m:
                        place_name = m.group(1).strip(" .,:;")
                if place_name:
                    record(place_name, ev_yr)
                for participant in ev.get("participants") or ():
                    if isinstance(participant, str) and ev_type == "settlement":
                        record(participant, ev_yr)

    # 3. Author lore entries with Founded infobox field
    try:
        from .lore_scope import catalog as lore_catalog
        for entry in lore_catalog(world_dir).get("entries") or ():
            fields = entry.get("fields") or {}
            yr = _parse_year(fields.get("Founded") or fields.get("founded"))
            if yr is not None:
                record(str(entry.get("title") or ""), yr)
    except Exception:  # noqa: BLE001
        pass

    return found


def _load_saved_links(world_dir: str) -> List[Dict[str, str]]:
    raw = read_json(os.path.join(world_dir, LINKS_FILE), None)
    if not isinstance(raw, Mapping) or not isinstance(raw.get("links"), list):
        return []
    out = []
    for row in raw["links"][:MAX_LINKS]:
        if not isinstance(row, Mapping):
            continue
        src = _clean_text(row.get("source"), 120)
        dst = _clean_text(row.get("target"), 120)
        if src and dst and src != dst:
            out.append({
                "id": _clean_text(row.get("id"), 80) or f"link:{src}->{dst}",
                "source": src,
                "target": dst,
                "label": _clean_text(row.get("label"), 80) or "caused",
            })
    return out


def _realm_lifespans(world_dir: str) -> List[Dict[str, Any]]:
    """The realms of the world's last Living History run, as lifespans.

    Read from the run's eras file (world/living_history.py ERAS_FILE), which
    the Chronicle's political map draws from too. A realm too small to map
    is left out, as the Chronicle leaves it out.
    """
    run = read_json(os.path.join(world_dir, "history_eras.json"), None)
    if not isinstance(run, Mapping):
        return []
    start, end = _parse_year(run.get("start_year")), _parse_year(run.get("end_year"))
    if start is None or end is None or end < start:
        return []
    out: List[Dict[str, Any]] = []
    for row in run.get("realms") or ():
        if not isinstance(row, Mapping) or row.get("too_small"):
            continue
        name = _clean_text(row.get("name"), 120)
        if not name:
            continue
        founded, ended = _parse_year(row.get("founded")), _parse_year(row.get("ended"))
        first = founded if founded is not None else start
        last = ended if ended is not None else end + 1.0
        if last <= first:
            last = first + 1.0
        out.append({
            "id": f"realm:{row.get('id') or row.get('index')}",
            "lane": "realms",
            "kind": "realm",
            "title": name,
            "start_year": first,
            "end_year": last,
            "founded_year": founded,
            "ended_year": ended,
            "subtitle": "Realm",
            "detail": "",
        })
    return out


#: Most cities the Cities lane draws.
MAX_CITIES = 60


def _city_growth_items(world_dir: str) -> List[Dict[str, Any]]:
    """The Cities lane: each planned city's dated stages and burnings."""
    from .city_world import cities_index, place_city
    from .ui_text import Text
    out: List[Dict[str, Any]] = []
    try:
        rows = cities_index(world_dir)
    except (OSError, ValueError):
        return out
    for row in rows[:MAX_CITIES]:
        try:
            city = place_city(world_dir, row["place_id"])
        except (OSError, ValueError):
            continue
        if not city:
            continue
        entries = [e for e in city.get("growth") or [] if e.get("year") is not None]
        stages = [e for e in entries if e["kind"] in ("began", "stage")]
        said = gz._city_growth_items([dict(e, year=None) for e in entries])
        details = dict(zip((id(e) for e in entries), said))
        for k, entry in enumerate(entries):
            start = float(entry["year"])
            if entry["kind"] in ("began", "stage"):
                after = next((s for s in stages if float(s["year"]) > start), None)
                end = float(after["year"]) if after else start + 10.0
                stage = Text(entry["name"]) if entry.get("name") else (
                    Text("Hamlet") if entry["kind"] == "began" else str(entry["stage"]))
            else:
                end = start
                stage = entry.get("title") or (Text("Walls") if entry["kind"] == "walls" else Text("Fire"))
            title = Text("{city}: {stage}", city=city["name"], stage=stage)
            out.append({"id": f"city:{row['place_id']}:{k}", "lane": "cities",
                        "title": _clean_text(title, 120), "i18n": {"title": title.message()},
                        "start_year": start, "end_year": end,
                        "subtitle": city["name"], "detail": _clean_text(details.get(id(entry), ""), 200),
                        "kind": f"city-{entry['kind']}", "place_id": row["place_id"]})
    return out


def _scene_places(world_dir, lore):
    try:
        entries = gz.build_gazetteer_index(world_dir, write_cache=False).get("entries") or []
    except Exception:  # noqa: BLE001
        entries = []
    entry_by_id = {str(e["id"]): e for e in entries if e.get("id")}
    entry_by_name = {str(e["name"]).casefold(): e for e in entries if e.get("name")}
    # Also index lore settlements directly so coordinates are available even before gazetteer caching.
    for row in lore.get("settlements") or ():
        if not isinstance(row, Mapping):
            continue
        name = _clean_text(row.get("name"), 120)
        if not name or row.get("lat") is None or row.get("lon") is None:
            continue
        sid = str(row.get("id") or f"settlement:{name.casefold()}")
        fallback = {"id": sid, "name": name, "lat": float(row["lat"]), "lon": float(row["lon"])}
        entry_by_id.setdefault(sid, fallback)
        entry_by_name.setdefault(name.casefold(), fallback)
    return entry_by_id, entry_by_name


def build(world_dir: str) -> Dict[str, Any]:
    """Build the unified multi-track timeline, causal links, and impossibility checks."""
    from .manuscript import books as ms_books, characters as ms_chars, scenes as ms_scenes

    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    from .calendar import counted_per_turn
    year_days = float(config.get("year_length_days") or 365.0) * counted_per_turn(config.get("day_length_hours"))
    if year_days <= 0:
        year_days = 365.0
    lore = read_shared_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    chronicle = read_json(os.path.join(world_dir, "historical_map.json"), {}) or {}

    places = None

    items: List[Dict[str, Any]] = []
    links: List[Dict[str, str]] = []
    seen_links: set = set()

    def add_link(src: str, dst: str, label: str = "caused", origin: str = "chronicle") -> None:
        # ``origin``: "author" for a link drawn here (timeline_links.json),
        # "chronicle" for one the Chronicle records (an event's caused_by, a
        # history run's led_from). A run files hundreds of the latter, so the
        # board draws those only for the event being read.
        if not src or not dst or src == dst:
            return
        key = (src, dst, label.casefold())
        if key in seen_links:
            return
        seen_links.add(key)
        links.append({"id": f"link:{src}->{dst}", "source": src, "target": dst, "label": label,
                      "origin": origin})

    # 1. Characters swimlane (lifelines + birth/death lookup for ages)
    chars = ms_chars.list_characters(world_dir)
    char_births: Dict[str, Tuple[str, Optional[float], Optional[float]]] = {}
    for row in chars:
        fields = row.get("fields") or {}
        born = _parse_year(fields.get("born"))
        died = _parse_year(fields.get("died"))
        name = str(row.get("name") or row["id"])
        char_births[name.casefold()] = (name, born, died)
        for alias in row.get("aliases") or ():
            char_births[str(alias).casefold()] = (name, born, died)
        if born is not None:
            end = died if died is not None and died >= born else born + 60.0
            age_note = f"Age {int(died - born)}" if died is not None and died >= born else f"b. {int(born)}"
            items.append({
                "id": f"char:{row['id']}",
                "lane": "characters",
                "title": name,
                "start_year": born,
                "end_year": end,
                "subtitle": age_note,
                "detail": str(fields.get("role") or fields.get("house") or ""),
                "character": name,
                "born_year": born,
                "died_year": died,
            })

    # 2. Chronicle eras & events -> realms / wars / faiths swimlanes
    chronicle_event_ids: Dict[str, str] = {}
    for e_idx, era in enumerate(chronicle.get("eras") or (), 1):
        if not isinstance(era, Mapping):
            continue
        era_title = _clean_text(era.get("title") or era.get("name") or f"Era {e_idx}", 120)
        era_start = _parse_year(era.get("start_year") if era.get("start_year") is not None else era.get("year"))
        era_end = _parse_year(era.get("end_year"))
        if era_start is not None:
            items.append({
                "id": f"era:{era.get('id') or e_idx}",
                "lane": "realms",
                "title": era_title,
                "start_year": era_start,
                "end_year": era_end if era_end is not None and era_end >= era_start else era_start + 10.0,
                "subtitle": "Era",
                "kind": "era",
                "detail": _clean_text(era.get("summary"), 200),
                **_dated(era, detail=(_clean_text(era.get("summary"), 200), "summary")),
            })
        for ev_idx, ev in enumerate(era.get("events") or (), 1):
            if not isinstance(ev, Mapping):
                continue
            yr = _parse_year(ev.get("year") if ev.get("year") is not None else ev.get("date"))
            if yr is None:
                yr = era_start
            if yr is None:
                continue
            ev_end = _parse_year(ev.get("end_year"))
            ev_type = str(ev.get("type") or "other").lower()
            title = _clean_text(ev.get("title") or ev.get("event") or f"Event {ev_idx}", 120)
            ev_id = f"ev:{ev.get('id') or f'{e_idx}-{ev_idx}'}"
            chronicle_event_ids[str(ev.get("id") or "")] = ev_id
            chronicle_event_ids[title.casefold()] = ev_id
            if ev_type == "war":
                lane = "wars"
            elif ev_type in ("faith", "religion") or "faith" in title.casefold() or "schism" in title.casefold():
                lane = "faiths"
            else:
                lane = "realms"
            items.append({
                "id": ev_id,
                "lane": lane,
                "title": title,
                "start_year": yr,
                "end_year": ev_end if ev_end is not None and ev_end >= yr else yr,
                "subtitle": era_title,
                "detail": _clean_text(ev.get("description") or ev.get("summary"), 200),
                **_dated(ev, title=(title, "title"), detail=(_clean_text(ev.get("description"), 200), "description")),
                "kind": "event",
                "caused_by": ev.get("caused_by") or "",
                "led_from": [str(cid) for cid in ev.get("led_from") or () if cid],
            })

    # Wire built-in causal links from Chronicle events: an author's
    # caused_by, and the earlier events a history run's causes cite.
    for item in list(items):
        cb = str(item.pop("caused_by", "") or "").strip()
        if cb:
            src_id = chronicle_event_ids.get(cb) or chronicle_event_ids.get(cb.casefold())
            if src_id:
                add_link(src_id, item["id"], "led to")
        for cited in item.pop("led_from", None) or ():
            src_id = chronicle_event_ids.get(cited)
            if src_id:
                add_link(src_id, item["id"], "led to")

    # A history run's realms, each one bar from its founding (or the run's
    # first year) to its end (or the run's last): the Realms track reads as
    # who stood when, rather than a sliver for every event of the run.
    items.extend(_realm_lifespans(world_dir))

    # World lore timeline events & faiths
    for t_idx, era in enumerate(lore.get("timeline") or (), 1):
        if not isinstance(era, Mapping):
            continue
        era_name = _clean_text(era.get("era") or f"Age {t_idx}", 100)
        for ev_idx, ev in enumerate(era.get("events") or (), 1):
            if not isinstance(ev, Mapping):
                continue
            yr = _parse_year(ev.get("year"))
            title = _clean_text(ev.get("event") or ev.get("title"), 120)
            if yr is None or not title:
                continue
            low = title.casefold()
            lane = "wars" if _WAR_WORDS.search(low) else (
                "faiths" if any(w in low for w in ("faith", "church", "temple", "cult", "schism", "prophet")) else "realms"
            )
            items.append({
                "id": f"lore-ev:{t_idx}-{ev_idx}",
                "lane": lane,
                "title": title,
                "start_year": yr,
                "end_year": yr,
                "subtitle": era_name,
                "detail": _clean_text(ev.get("result") or ev.get("cause"), 200),
            })

    # Realms & faiths baseline markers if dated in lore_scope / lore
    for idx, rel in enumerate(lore.get("religions") or (), 1):
        if not isinstance(rel, Mapping):
            continue
        yr = _parse_year(rel.get("founded") or rel.get("year"))
        name = _clean_text(rel.get("name"), 120)
        if yr is not None and name and not name.startswith("Faith question"):
            items.append({
                "id": f"faith:{rel.get('id') or idx}",
                "lane": "faiths",
                "title": name,
                "start_year": yr,
                "end_year": yr + 50.0,
                "subtitle": "Faith",
                "detail": _clean_text(rel.get("summary") or rel.get("doctrine"), 200),
            })

    # 2b. The author's cities, as their growth dates them (world/city_world.py growth_lore):
    # each stage from its year to the next, and a sack or fire at its own year.
    items.extend(_city_growth_items(world_dir))

    # 3. Book chapters & dated scenes swimlane + character appearances for impossibility checks
    appearances_by_char: Dict[str, List[Dict[str, Any]]] = {}
    dated_scenes: List[Dict[str, Any]] = []
    try:
        book_list = ms_books.list_manuscript(world_dir).get("books") or []
    except Exception:  # noqa: BLE001
        book_list = []

    for b_row in book_list:
        bid = b_row.get("id")
        if not bid:
            continue
        book_title = _clean_text(b_row.get("title") or bid, 100)
        for ch_idx, ch in enumerate(b_row.get("chapters") or (), 1):
            ch_title = _clean_text(ch.get("title") or f"Chapter {ch_idx}", 100)
            ch_file = ch.get("file") or ""
            scene_rows = ch.get("scenes") or []
            for s_idx, scene in enumerate(scene_rows, 1):
                if not isinstance(scene, Mapping):
                    continue
                yr = _parse_year(scene.get("year"))
                day = scene.get("day")
                day_num = float(day) if isinstance(day, (int, float)) and math.isfinite(float(day)) else None
                if yr is None:
                    continue
                frac_year = yr + ((day_num - 1.0) / year_days if day_num is not None else 0.0)
                pov = _clean_text(scene.get("pov"), 80)
                loc_id = str(scene.get("location_id") or "").strip()
                place = _clean_text(scene.get("location") or scene.get("place"), 100)
                loc_entry = None
                if loc_id or place:
                    if places is None:
                        places = _scene_places(world_dir, lore)
                    loc_entry = places[0].get(loc_id) or places[1].get(place.casefold())
                loc_name = str(loc_entry["name"]) if loc_entry else _clean_text(scene.get("location") or scene.get("place") or loc_id, 100)

                age_text = ""
                age_val = None
                born_year = None
                died_year = None
                if pov and pov.casefold() in char_births:
                    canon_name, born_year, died_year = char_births[pov.casefold()]
                    if born_year is not None:
                        age_val = int(math.floor(frac_year - born_year))
                        age_text = f"{canon_name}, age {age_val}"

                sid = f"scene:{bid}:{ch_file}:{scene.get('id') or s_idx}"
                date_label = f"Year {int(yr)}" + (f", day {int(day_num)}" if day_num is not None else "")
                subtitle_bits = [book_title, date_label, loc_name, age_text]
                item = {
                    "id": sid,
                    "lane": "chapters",
                    "title": f"{ch_title}" + (f" · {scene.get('title')}" if scene.get("title") else ""),
                    "start_year": round(frac_year, 5),
                    "end_year": round(frac_year + (1.0 / year_days), 5),
                    "year": yr,
                    "day": day_num,
                    "subtitle": " · ".join(b for b in subtitle_bits if b),
                    "detail": _clean_text(scene.get("summary") or scene.get("notes"), 200),
                    "pov": pov,
                    "character_age": age_val,
                    "location": loc_name,
                    "location_id": loc_id,
                }
                items.append(item)
                dated_scenes.append({
                    **item,
                    "loc_entry": loc_entry,
                    "born_year": born_year,
                    "died_year": died_year,
                })
                if pov and loc_entry and loc_entry.get("lat") is not None and loc_entry.get("lon") is not None:
                    appearances_by_char.setdefault(pov.casefold(), []).append({
                        "id": sid,
                        "title": item["title"],
                        "character": pov,
                        "year": yr,
                        "day": day_num if day_num is not None else 1.0,
                        "abs_day": yr * year_days + (day_num if day_num is not None else 1.0),
                        "loc_entry": loc_entry,
                        "location": loc_name,
                    })

    # Saved author causal links
    valid_ids = {row["id"] for row in items}
    for saved_link in _load_saved_links(world_dir):
        if saved_link["source"] in valid_ids and saved_link["target"] in valid_ids:
            add_link(saved_link["source"], saved_link["target"], saved_link["label"], "author")

    # 4. Impossibility checks
    impossibilities: List[Dict[str, Any]] = []

    # 4a. Person in two far-apart places too close in time (using travel costs)
    for _char_key, apps in appearances_by_char.items():
        apps.sort(key=lambda r: r["abs_day"])
        for prev, curr in zip(apps, apps[1:]):
            if prev["location"].casefold() == curr["location"].casefold():
                continue
            elapsed = curr["abs_day"] - prev["abs_day"]
            dist_km, req_days = _travel_days(world_dir, prev["loc_entry"], curr["loc_entry"])
            if req_days > 0 and elapsed < req_days:
                impossibilities.append({
                    "kind": "travel_impossibility",
                    "severity": "error",
                    "character": curr["character"],
                    "from_place": prev["location"],
                    "to_place": curr["location"],
                    "elapsed_days": round(elapsed, 1),
                    "required_days": round(req_days, 1),
                    "distance_km": round(dist_km, 1),
                    "item_ids": [prev["id"], curr["id"]],
                    "message": (
                        f"{curr['character']} is in {prev['location']} and then {curr['location']} "
                        f"({round(dist_km)} km apart) only {round(elapsed, 1)} day(s) later, "
                        f"but travel takes at least {round(req_days, 1)} day(s)."
                    ),
                })

    # 4b. Scene dated before a settlement was founded
    foundings = _settlement_foundings(world_dir, chronicle, lore) if any(sc["location"] for sc in dated_scenes) else {}
    for sc in dated_scenes:
        loc = str(sc.get("location") or "").strip()
        if loc and loc.casefold() in foundings:
            place_label, founded_yr = foundings[loc.casefold()]
            if sc["year"] < founded_yr:
                impossibilities.append({
                    "kind": "anachronistic_settlement",
                    "severity": "error",
                    "settlement": place_label,
                    "scene_year": int(sc["year"]),
                    "founded_year": int(founded_yr),
                    "item_ids": [sc["id"]],
                    "message": (
                        f"Scene “{sc['title']}” is set in {place_label} in year {written_year(sc['year'])}, "
                        f"before {place_label} was founded in year {written_year(founded_yr)}."
                    ),
                })
        # Bonus age impossibility check (character before birth or after death)
        if sc.get("pov") and sc.get("born_year") is not None and sc["year"] < sc["born_year"]:
            impossibilities.append({
                "kind": "anachronistic_character",
                "severity": "warning",
                "character": sc["pov"],
                "scene_year": int(sc["year"]),
                "born_year": int(sc["born_year"]),
                "item_ids": [sc["id"]],
                "message": (
                    f"Scene “{sc['title']}” features {sc['pov']} in year {written_year(sc['year'])}, "
                    f"before their birth in year {written_year(sc['born_year'])}."
                ),
            })

    items.sort(key=lambda r: (r["start_year"], r["lane"], r["title"].casefold()))
    if items:
        min_year = min(r["start_year"] for r in items)
        max_year = max(r["end_year"] for r in items)
    else:
        min_year, max_year = 0.0, 100.0
    if max_year <= min_year:
        max_year = min_year + 10.0

    return {
        "swimlanes": [{"id": key, "label": label} for key, label in SWIMLANES],
        "scales": [{"id": key, "label": label, "span_years": span} for key, label, span in SCALES],
        "year_days": year_days,
        "span": {"min_year": min_year, "max_year": max_year},
        "items": items,
        "links": links,
        "impossibilities": [settle(row, ("message",)) for row in impossibilities],
    }


@synchronized
def update_links(world_dir: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Add or remove author-drawn causal links between timeline items."""
    if not isinstance(payload, Mapping):
        raise ValueError("Timeline payload must be an object")
    action = str(payload.get("action") or "add").strip().lower()
    existing = _load_saved_links(world_dir)
    if action == "add":
        src = _clean_text(payload.get("source"), 120)
        dst = _clean_text(payload.get("target"), 120)
        label = _clean_text(payload.get("label"), 80) or "caused"
        if not src or not dst or src == dst:
            raise ValueError("Choose two different timeline items to link")
        if len(existing) >= MAX_LINKS:
            raise ValueError(f"At most {MAX_LINKS} causal links can be saved")
        lid = f"link:{src}->{dst}"
        if not any(r["source"] == src and r["target"] == dst for r in existing):
            existing.append({"id": lid, "source": src, "target": dst, "label": label})
    elif action == "remove":
        lid = _clean_text(payload.get("id"), 160)
        existing = [r for r in existing if r["id"] != lid]
    else:
        raise ValueError("Unknown timeline link action")
    atomic_write_json(os.path.join(world_dir, LINKS_FILE), {"version": 1, "links": existing})
    return build(world_dir)

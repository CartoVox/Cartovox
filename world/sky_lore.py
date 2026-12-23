"""Constellations as lore: their stories, their names among the peoples,
when they ride highest and rise, and the pages, lists and handouts that
carry them through the rest of the app.

A tester asked to "shape constellations to our liking". The constellation
editor (world/sky_constellations.py) lets an author move stars and draw
figures; this module is what the rest of the app reads of them:

* **The figures as the author's sky has them**, each with its brightest
  star, where it stands in this year's sky and its lore (story, the culture
  that tells it, faiths and Chronicle events it belongs to).
* **Names among the peoples.** Cultures see different shapes in the same
  stars, as the Plough is also the Great Bear and the Wagon: each culture
  sees a figure as one of :data:`MOTIFS` and names it in its own tongue
  (the way a culture's months are named, world/calendar_designer.py
  ``_Namer``). A name the author gave in the lore replaces the made one.
* **When it rides highest**: the season in which the figure stands on the
  meridian at midnight (the sun opposite it), each season centred on its
  solstice or equinox, in the words of the hemisphere of the culture that
  tells its story (northern without one) unless the author named a season;
  and **its rising**: the first dawn of the year it is seen low in the east
  (its heliacal rising), for a given latitude, which a festival may keep
  (world/calendar_designer.py).
* **What is up tonight** at a latitude in each season, for the almanac.
* The **Obsidian vault pages**: a page per constellation and a Night sky
  page with the star chart, under ``codex/_generated/Sky``.

Every answer is read from the saved world and the author's sky; nothing
here is read by generation. Positions use the catalogue's figures as the
observatory turns them into this year's sky; the sun's place is the mean
one on the saved orbit (no refraction, no extinction), so a rising is
within a few days of what an observer would see.
"""
from __future__ import annotations

import math
import os
import threading
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from .ui_text import Text

SEASONS = ("spring", "summer", "autumn", "winter")
SEASON_WORDS = {"spring": Text("spring"), "summer": Text("summer"), "autumn": Text("autumn"),
                "winter": Text("winter")}
#: The other hemisphere's season at the same time of year.
OPPOSITE = {"spring": "autumn", "summer": "winter", "autumn": "spring", "winter": "summer"}
#: What a people may see in a figure's stars: (the words its name is made
#: from, other words it may be made from instead, the English said only by a
#: world with no tongue to say it in).
MOTIFS = (
    (("hunter",), ("bow",), "The Hunter"),
    (("crown",), ("king",), "The Crown"),
    (("serpent",), ("snake",), "The Serpent"),
    (("ship",), ("boat",), "The Ship"),
    (("wolf",), ("hound",), "The Wolf"),
    (("bear",), ("beast",), "The Bear"),
    (("plough",), ("field",), "The Plough"),
    (("spear",), ("sword",), "The Spear"),
    (("swan",), ("bird",), "The Swan"),
    (("twin",), ("brother",), "The Twins"),
    (("river",), ("water",), "The River"),
    (("harp",), ("song",), "The Harp"),
    (("tree",), ("oak",), "The Tree"),
    (("horse",), ("rider",), "The Horse"),
    (("fish",), ("sea",), "The Fish"),
    (("eagle",), ("hawk",), "The Eagle"),
    (("maiden",), ("woman",), "The Maiden"),
    (("hammer",), ("smith",), "The Hammer"),
    (("dragon",), ("fire",), "The Dragon"),
    (("mother",), ("old",), "The Mother"),
    (("wheel",), ("cart",), "The Wheel"),
    (("gate",), ("door",), "The Gate"),
    (("lamp",), ("light",), "The Lamp"),
    (("ram",), ("horn",), "The Ram"),
)
#: The sun this far below the horizon is the dawn a rising is looked for
#: in, and a figure this high above it in the east is seen.
DAWN_SUN_DEG = -10.0
SEEN_ALTITUDE_DEG = 5.0
#: A figure this high at midnight is up tonight.
TONIGHT_ALTITUDE_DEG = 10.0
#: The middle of each northern season: its equinox or solstice.
MID_SEASON_DEG = {"spring": 0.0, "summer": 90.0, "autumn": 180.0, "winter": 270.0}
#: The vault's folder for the sky, inside ``codex/_generated``.
VAULT_DIR = "Sky"
OVERVIEW_PAGE = "Night sky"
CHART_FILE = "star-chart.png"
STORY_EXCERPT = 280
#: How many of the brightest stars the overview names.
BRIGHTEST = 12

#: What is held while its files are unchanged, by world: the sky's geometry,
#: the names the peoples made, and the faiths and events a lore may name.
#: Each on its own files, so a lore save (which writes the summary and the
#: lore again) neither draws the sky nor makes the names again.
_SKY: Dict[str, tuple] = {}
_NAMES: Dict[str, tuple] = {}
_LINKS: Dict[str, tuple] = {}
_LOCK = threading.Lock()


# --- Reading the author's sky -----------------------------------------------


def _stamps(world_dir: str, names: Sequence[str]) -> tuple:
    from .freshness import stat_stamp
    return tuple(stat_stamp(os.path.join(world_dir, name)) for name in names)


def sky_inputs(world_dir: str) -> tuple:
    """The files the sky itself is drawn from (its stars, figures and their
    generated names, and the tongues the peoples name them in), by stamp."""
    from .calendar import ORBITAL_FORCING_FILE
    from .sky_constellations import FILE as EDITS
    from .sky_observatory import FILE as SETUP
    return _stamps(world_dir, ("world_config.json", "world_data.npz", ORBITAL_FORCING_FILE, SETUP, EDITS,
                               "world_names.generated.json", "world_brief.json", "lexicon.json"))


def _held(cache: Dict[str, tuple], root: str, key: Any, make):
    with _LOCK:
        held = cache.get(root)
        if held and held[0] == key:
            return held[1]
    value = make()
    with _LOCK:
        cache.pop(root, None)
        cache[root] = (key, value)
        while len(cache) > 8:
            cache.pop(next(iter(cache)))
    return value


def _radec(vector: np.ndarray):
    ra = math.degrees(math.atan2(float(vector[1]), float(vector[0]))) % 360.0
    dec = math.degrees(math.asin(max(-1.0, min(1.0, float(vector[2])))))
    return ra, dec


def _culture_rows(world_dir: str) -> List[Dict[str, Any]]:
    from .calendar_designer import cultures
    try:
        return [row for row in cultures(world_dir) if row.get("name")]
    except (OSError, ValueError, TypeError):
        return []


def _links(world_dir: str) -> Dict[str, List[Dict[str, Any]]]:
    """The faiths (lore ids) and Chronicle events (event ids) a lore may name."""
    root = os.path.realpath(world_dir)
    return _held(_LINKS, root, _stamps(root, ("world_lore.json", "historical_map.json", "calendar_eras.json")),
                 lambda: {"faiths": _faith_rows(root), "events": _event_rows(root)})


def _faith_rows(world_dir: str) -> List[Dict[str, str]]:
    from .manifest import read_json
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    out = []
    for row in lore.get("religions") or []:
        if isinstance(row, Mapping) and row.get("id") and row.get("name"):
            out.append({"id": str(row["id"]), "name": str(row["name"])})
    return out


def _event_rows(world_dir: str) -> List[Dict[str, Any]]:
    from .historical_maps import chronicle_eras
    from .history_years import reader_eras
    try:
        eras = reader_eras(world_dir, chronicle_eras(world_dir)[1])
    except (OSError, ValueError, KeyError, TypeError):
        return []
    out = []
    for era in eras:
        for event in era.get("events") or []:
            if event.get("id") and event.get("title"):
                out.append({"id": str(event["id"]), "title": str(event["title"]),
                            "year": event.get("year") if isinstance(event.get("year"), int) else None,
                            "era": str(era.get("title") or "")})
    return out


def _motif(culture_id: str, key: str) -> int:
    from .names import _stable_hash
    return _stable_hash(("sky motif", culture_id, key)) % len(MOTIFS)


def figure_key(figure: Mapping[str, Any]) -> str:
    """What a figure is to the peoples who name it: a generated figure by its
    place in the catalogue (whoever redrew it), an author's by its id."""
    source = figure.get("from")
    return f"g{int(source)}" if source is not None else str(figure["id"])


def _made_names(world_dir: str, cultures: Sequence[Mapping[str, Any]],
                figures: Sequence[Mapping[str, Any]]) -> Dict[str, Dict[str, Dict[str, str]]]:
    """Each culture's name for each figure, in its tongue: ``{figure id:
    {culture id: {name, meaning}}}``. One namer a culture, so no culture
    gives two figures one name."""
    from .calendar_designer import _Namer
    out: Dict[str, Dict[str, Dict[str, str]]] = {str(figure["id"]): {} for figure in figures}
    for culture in cultures:
        try:
            with _Namer(world_dir, culture.get("language"), ("sky", culture["id"])) as namer:
                for figure in figures:
                    words, others, english = MOTIFS[_motif(culture["id"], figure_key(figure))]
                    made = namer.word(list(words), english, list(others))
                    out[str(figure["id"])][culture["id"]] = {"name": made["name"],
                                                             "meaning": english}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def _sun(longitude_deg: float, tilt_rad: float):
    """The sun's right ascension and declination, degrees, at a solar longitude."""
    lam = math.radians(longitude_deg)
    ra = math.degrees(math.atan2(math.sin(lam) * math.cos(tilt_rad), math.cos(lam))) % 360.0
    dec = math.degrees(math.asin(math.sin(tilt_rad) * math.sin(lam)))
    return ra, dec


def altitude_deg(lat: float, dec: float, hour_angle: float) -> float:
    la, de, h = math.radians(lat), math.radians(dec), math.radians(hour_angle)
    value = math.sin(la) * math.sin(de) + math.cos(la) * math.cos(de) * math.cos(h)
    return math.degrees(math.asin(max(-1.0, min(1.0, value))))


def highest_longitude(ra_deg: float, tilt_rad: float) -> float:
    """The solar longitude at which a place in the sky stands on the meridian
    at midnight: the sun is opposite it."""
    opposite = math.radians((ra_deg + 180.0) % 360.0)
    return math.degrees(math.atan2(math.sin(opposite), math.cos(opposite) * math.cos(tilt_rad))) % 360.0


def season_of(longitude_deg: float, southern: bool = False) -> str:
    """The season a solar longitude falls in: each centred on its equinox or
    solstice, as midsummer is the solstice (northern spring about 0)."""
    season = SEASONS[int(((longitude_deg + 45.0) % 360.0) // 90.0)]
    return OPPOSITE[season] if southern else season


def rising_longitude(ra_deg: float, dec_deg: float, lat: float, tilt_rad: float) -> Optional[float]:
    """The solar longitude of a figure's first dawn of the year: seen low in
    the east in the morning twilight after a run of dawns it was not. None
    for a figure always seen at dawn here, or never."""
    lowest = abs(lat + dec_deg) - 90.0 if lat * dec_deg > 0 else -90.0
    highest = 90.0 - abs(lat - dec_deg)
    if lowest >= SEEN_ALTITUDE_DEG or highest < SEEN_ALTITUDE_DEG:
        # Never sets here, or never climbs clear of the horizon.
        return None
    seen = []
    for step in range(360):
        sun_ra, sun_dec = _sun(float(step), tilt_rad)
        la, de = math.radians(lat), math.radians(sun_dec)
        denominator = math.cos(la) * math.cos(de)
        if abs(denominator) < 1e-9:
            seen.append(False)
            continue
        cos_h = (math.sin(math.radians(DAWN_SUN_DEG)) - math.sin(la) * math.sin(de)) / denominator
        if not -1.0 <= cos_h <= 1.0:
            # No dawn twilight that day: the sun never sets, or never rises.
            seen.append(False)
            continue
        dawn_sidereal = sun_ra - math.degrees(math.acos(cos_h))
        hour_angle = ((dawn_sidereal - ra_deg + 180.0) % 360.0) - 180.0
        seen.append(hour_angle < 0 and altitude_deg(lat, dec_deg, hour_angle) >= SEEN_ALTITUDE_DEG)
    if all(seen) or not any(seen):
        return None
    # The rising that ends the longest run of dawns without it.
    best, best_gap = None, -1
    for step in range(360):
        if seen[step] and not seen[step - 1]:
            gap, back = 0, step - 1
            while not seen[back % 360] and gap < 360:
                gap += 1
                back -= 1
            if gap > best_gap:
                best, best_gap = float(step), gap
    return best


def _sky_part(root: str) -> Dict[str, Any]:
    """The author's sky in this year's frame: each figure's stars, brightest
    star, centre and the solar longitude it rides highest at, and the
    brightest stars."""
    from .orbit import precessed_periapsis_phase_deg
    from .sky_constellations import _world_sky, merge, read
    from .sky_observatory import _saved_sky, axis_of
    generated, frame = _world_sky(root)
    merged = merge(generated, read(root))
    cfg, _setup = _saved_sky(root)
    axis = axis_of(root, cfg)
    tilt = math.radians(float(axis["tilt_deg"])) if axis is not None else 0.
    now = np.asarray(merged["vectors"], dtype=float).reshape(-1, 3) @ frame
    index = {ref: i for i, ref in enumerate(merged["ids"])}
    mags = merged["magnitudes"]
    figures = []
    for figure in merged["figures"]:
        stars = []
        for edge in figure["edges"]:
            for ref in edge:
                if ref in index and ref not in stars:
                    stars.append(ref)
        row = {key: figure[key] for key in ("id", "name", "edges") if key in figure}
        for key in ("from", "colour"):
            if figure.get(key) is not None:
                row[key] = figure[key]
        row["lore"] = dict(figure.get("lore") or {})
        row["stars"] = stars
        if stars:
            brightest = min(stars, key=lambda ref: float(mags[index[ref]]))
            centre = now[[index[ref] for ref in stars]].mean(axis=0)
            centre = centre / max(np.linalg.norm(centre), 1e-12)
            ra, dec = _radec(centre)
            star_ra, star_dec = _radec(now[index[brightest]])
            named = merged["named"].get(brightest) or {}
            row.update(brightest={"id": brightest, "name": named.get("name"), "meaning": named.get("meaning"),
                                  "magnitude": round(float(mags[index[brightest]]), 2),
                                  "ra_deg": round(star_ra, 3), "dec_deg": round(star_dec, 3)},
                       ra_deg=round(ra, 3), dec_deg=round(dec, 3),
                       highest_longitude_deg=round(highest_longitude(ra, tilt), 2) if axis is not None else None)
        figures.append(row)
    brightest = sorted(((float(mags[i]), ref) for i, ref in enumerate(merged["ids"])),
                       key=lambda pair: pair[0])[:BRIGHTEST]
    stars = []
    for magnitude, ref in brightest:
        named = merged["named"].get(ref) or {}
        ra, dec = _radec(now[index[ref]])
        stars.append({"id": ref, "name": named.get("name") or "", "meaning": named.get("meaning") or "",
                      "magnitude": round(magnitude, 2), "ra_deg": round(ra, 3), "dec_deg": round(dec, 3)})
    # Risings are dated by the calendar's days (world/calendar.py).
    from .calendar import counted_per_turn
    return {"figures": figures, "stars": stars, "tilt_rad": tilt,
            "flat_sheet": cfg.world_shape == "flat",
            "year_days": float(cfg.year_length_days) * counted_per_turn(cfg.day_length_hours),
            "eccentricity": float(cfg.orbital_eccentricity),
            "periapsis": float(precessed_periapsis_phase_deg(cfg))}


def _state(world_dir: str) -> Dict[str, Any]:
    """The author's sky and what the peoples call it. The sky is held while
    its files are unchanged, the names while the peoples and their tongues
    are; the rest is laid over them on each read."""
    import copy
    root = os.path.realpath(world_dir)
    key = sky_inputs(root)
    sky = _held(_SKY, root, key, lambda: _sky_part(root))
    cultures = _culture_rows(root)
    said = tuple((row["id"], row["name"], row.get("language")) for row in cultures)
    made = _held(_NAMES, root, (key, said), lambda: _made_names(root, cultures, sky["figures"]))
    by_id = {row["id"]: row for row in cultures}
    figures = copy.deepcopy(sky["figures"])
    for row in figures:
        names = []
        authored = row["lore"].get("names") or {}
        for culture in cultures:
            given = authored.get(culture["id"])
            own = made.get(str(row["id"]), {}).get(culture["id"]) or {}
            names.append({"culture": culture["id"], "culture_name": culture["name"],
                          "language": culture.get("language"),
                          "name": given or own.get("name") or row["name"],
                          "meaning": "" if given else own.get("meaning", ""),
                          "made": own.get("name") or "", "authored": bool(given)})
        row["names"] = names
        teller = by_id.get(row["lore"].get("culture") or "")
        row["teller"] = {"id": teller["id"], "name": teller["name"]} if teller else None
        if row.get("highest_longitude_deg") is not None:
            southern = bool(teller and teller.get("lat") is not None and float(teller["lat"]) < 0)
            row["season_made"] = season_of(row["highest_longitude_deg"], southern)
        row["season"] = row["lore"].get("season") or row.get("season_made")
    return {**{name: sky[name] for name in ("tilt_rad", "year_days", "eccentricity", "periapsis", "flat_sheet")},
            "figures": figures, "stars": copy.deepcopy(sky["stars"]), "cultures": cultures}


# --- The names a library search reads ----------------------------------------

#: Every figure's name and the names the peoples give it, for the library's
#: search (world/search_index.py). Written when a world is built or opened,
#: and read without drawing the sky; one whose sky files changed since is
#: not read until it is written again.
NAMES_INDEX = "sky_names.json"
NAMES_INDEX_VERSION = 1


def _names_key(world_dir: str) -> str:
    from .freshness import digest
    return digest([NAMES_INDEX_VERSION, sky_inputs(world_dir)], default=str)


def write_names_index(world_dir: str) -> bool:
    """Write :data:`NAMES_INDEX` when it is missing or stale (this draws
    the sky once); True when it was written."""
    from .manifest import atomic_write_json, load_json
    target = os.path.join(world_dir, NAMES_INDEX)
    key = _names_key(world_dir)
    held = load_json(target) if os.path.isfile(target) else None
    if isinstance(held, dict) and held.get("inputs") == key:
        return False
    figures = []
    for row in constellations(world_dir):
        said = sorted({str(item["name"]) for item in row.get("names") or []
                       if item.get("name") and item["name"] != row["name"]})
        figures.append({"id": str(row["id"]), "name": str(row["name"]), "names": said})
    atomic_write_json(target, {"schema_version": NAMES_INDEX_VERSION, "inputs": key, "figures": figures})
    return True


def names_index(world_dir: str) -> List[Dict[str, Any]]:
    """The figures :data:`NAMES_INDEX` holds while it is current, else none."""
    from .manifest import load_json
    target = os.path.join(world_dir, NAMES_INDEX)
    if not os.path.isfile(target):
        return []
    try:
        held = load_json(target)
    except (OSError, ValueError):
        return []
    if not isinstance(held, dict) or held.get("inputs") != _names_key(world_dir):
        return []
    return [row for row in held.get("figures") or [] if isinstance(row, dict) and row.get("name")]


def refresh_names_index(world_dir: str) -> None:
    """Bring :data:`NAMES_INDEX` up to date in the background (a world just
    opened or built), and let the library's search read it next time. A
    world without a sky to draw is passed over."""
    def run():
        try:
            if write_names_index(world_dir):
                from .manager import invalidate_search_index
                invalidate_search_index(os.path.dirname(os.path.realpath(world_dir)))
        except Exception:  # noqa: BLE001 - a search index is never worth a failed open
            pass
    threading.Thread(target=run, name="sky-names-index", daemon=True).start()


def day_of(state: Mapping[str, Any], longitude_deg: float) -> float:
    """The day of the year (0-based) the sun reaches a solar longitude."""
    from .calendar import day_for_solar_longitude
    return day_for_solar_longitude(longitude_deg, state["year_days"], state["eccentricity"],
                                   state["periapsis"])


# --- What readers ask ---------------------------------------------------------


def constellations(world_dir: str) -> List[Dict[str, Any]]:
    """Every figure of the author's sky with its lore, names and seasons."""
    return _state(world_dir)["figures"]


def overview(world_dir: str) -> Dict[str, Any]:
    """The figures, the brightest stars, and the world's peoples, faiths and
    Chronicle events."""
    import copy
    state = _state(world_dir)
    return {**{key: state[key] for key in ("figures", "stars", "cultures")},
            **copy.deepcopy(_links(world_dir))}


def find(world_dir: str, figure_id: str) -> Optional[Dict[str, Any]]:
    return next((row for row in constellations(world_dir) if str(row["id"]) == str(figure_id)), None)


def editor_lore(world_dir: str) -> Dict[str, Any]:
    """What the constellation editor offers beside a figure's lore: the
    cultures, faiths and events it may name, the seasons, and each figure's
    made names and season (the placeholders of its boxes)."""
    state = _state(world_dir)
    links = _links(world_dir)
    return {"cultures": [{"id": row["id"], "name": row["name"]} for row in state["cultures"]],
            "faiths": [dict(row) for row in links["faiths"]],
            "events": [{"id": row["id"], "title": row["title"]} for row in links["events"]],
            "seasons": list(SEASONS),
            "figures": {str(row["id"]): {"names": {name["culture"]: name["made"] for name in row["names"]
                                                   if name["made"]},
                                         "season": row.get("season_made")}
                        for row in state["figures"]}}


def risings(world_dir: str, lat: float, culture: Optional[str] = None) -> List[Dict[str, Any]]:
    """Each figure's first dawn of the year at a latitude, as a day of the
    year (0-based), by the name ``culture`` gives it when one is asked for."""
    state = _state(world_dir)
    if state["flat_sheet"]:
        return []  # The fixed backdrop has no annual first rising.
    out = []
    for row in state["figures"]:
        if row.get("brightest") is None:
            continue
        star = row["brightest"]
        longitude = rising_longitude(star["ra_deg"], star["dec_deg"], float(lat), state["tilt_rad"])
        name = next((item["name"] for item in row["names"] if item["culture"] == culture), row["name"])
        out.append({"id": str(row["id"]), "name": name,
                    "day_of_year": None if longitude is None else round(day_of(state, longitude), 2)})
    return out


def tonight(world_dir: str, lat: float, culture: Optional[str] = None) -> List[Dict[str, Any]]:
    """The figures up at midnight in the middle of each season at a
    latitude, in the season's words where the observer stands."""
    state = _state(world_dir)
    southern = float(lat) < 0
    out = []
    for season in SEASONS:
        longitude = MID_SEASON_DEG[season]
        sun_ra, _sun_dec = _sun(longitude, state["tilt_rad"])
        midnight = (sun_ra + 180.0) % 360.0
        up = []
        for row in state["figures"]:
            if row.get("ra_deg") is None:
                continue
            hour_angle = ((midnight - row["ra_deg"] + 180.0) % 360.0) - 180.0
            height = altitude_deg(float(lat), row["dec_deg"], hour_angle)
            if height >= TONIGHT_ALTITUDE_DEG:
                name = next((item["name"] for item in row["names"] if item["culture"] == culture), row["name"])
                up.append({"id": str(row["id"]), "name": name, "altitude_deg": round(height, 1),
                           "high": bool(row.get("season") == (OPPOSITE[season] if southern else season))})
        up.sort(key=lambda item: -item["altitude_deg"])
        local = OPPOSITE[season] if southern else season
        out.append({"season": local, "label": SEASON_WORDS[local],
                    "day": round(day_of(state, longitude) + 1, 1), "constellations": up})
    return out


def names_in(world_dir: str, culture: Optional[str]) -> Dict[str, str]:
    """Each figure's name in one culture's tongue (its own name without one)."""
    out = {}
    for row in _state(world_dir)["figures"]:
        name = next((item["name"] for item in row["names"] if item["culture"] == culture), row["name"])
        out[str(row["id"])] = name
    return out


def excerpt(story: str, limit: int = STORY_EXCERPT) -> str:
    text = " ".join(str(story or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


# --- The vault ----------------------------------------------------------------


def _safe(name: str, fallback: str) -> str:
    from .windows_safe import windows_safe_name
    text = "".join(ch for ch in str(name or "") if ch not in '\\/:*?"<>|#^[]').strip()
    return windows_safe_name(text or fallback)


def page_titles(figures: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    """Each figure's page title: its name, told apart from another of the
    same name, and from the overview."""
    taken = {OVERVIEW_PAGE.casefold()}
    out = {}
    for row in figures:
        base = _safe(row["name"], "Constellation")
        title, number = base, 2
        while title.casefold() in taken:
            title, number = f"{base} ({number})", number + 1
        taken.add(title.casefold())
        out[str(row["id"])] = title
    return out


def _say(value: Any) -> str:
    from .ui_text import say
    return say(value, "en") if isinstance(value, Text) else str(value)


def vault_pages(world_dir: str) -> Dict[str, bytes]:
    """The Sky folder's pages (path inside it to bytes): one a figure and
    the Night sky overview, which embeds the star chart."""
    from . import calendar_eras
    from .codex import properties_lines
    state = _state(world_dir)
    # The faiths and events are read only when a lore names some.
    linked = any(row["lore"].get("faiths") or row["lore"].get("events") for row in state["figures"])
    links = _links(world_dir) if linked else {"faiths": [], "events": []}
    # The history's years as the world's calendar writes them ("Year 1204
    # TA", world/calendar_eras.py, FK-12), read when a page dates an event.
    reckoning: Any = False
    faiths = {row["id"]: row["name"] for row in links["faiths"]}
    events = {row["id"]: row for row in links["events"]}
    titles = page_titles(state["figures"])
    files: Dict[str, bytes] = {}
    for row in state["figures"]:
        lore = row["lore"]
        lines = properties_lines({"type": "constellation", "tags": ["cartovox/constellation"],
                                  "aliases": sorted({item["name"] for item in row["names"]
                                                     if item["name"] != row["name"]})})
        lines += ["", f"# {row['name']}", ""]
        if row.get("season"):
            lines.append(f"Rides highest in {_say(SEASON_WORDS[row['season']])}, at midnight.")
        star = row.get("brightest") or {}
        if star:
            lines.append(f"Brightest star: {star.get('name') or 'unnamed'}, magnitude {star['magnitude']:.1f}.")
        lines.append(f"Stars drawn: {len(row['stars'])}. See [[{OVERVIEW_PAGE}]].")
        lines.append("")
        if lore.get("story"):
            told = f" (told by the [[{row['teller']['name']}]])" if row.get("teller") else ""
            lines += [f"## Its story{told}", "", lore["story"], ""]
        if row["names"]:
            lines += ["## Names among the peoples", ""]
            for item in row["names"]:
                meaning = f", “{item['meaning']}”" if item["meaning"] else ""
                lines.append(f"- [[{item['culture_name']}]]: {item['name']}{meaning}")
            lines.append("")
        linked = [faiths[key] for key in lore.get("faiths") or [] if key in faiths]
        if linked:
            lines += ["## Faiths", "", *(f"- [[{name}]]" for name in linked), ""]
        dated = [events[key] for key in lore.get("events") or [] if key in events]
        if dated:
            lines += ["## In the Chronicle", ""]
            if reckoning is False:
                reckoning = calendar_eras.load(world_dir)
            for event in dated:
                when = (f"Year {calendar_eras.label(reckoning, event['year'])}: "
                        if event.get("year") is not None else "")
                lines.append(f"- {when}{event['title']}")
            lines.append("")
        files[f"{titles[str(row['id'])]}.md"] = ("\n".join(lines).rstrip() + "\n").encode("utf-8")
    lines = properties_lines({"type": "sky", "tags": ["cartovox/sky"]})
    lines += ["", f"# {OVERVIEW_PAGE}", "", f"![[{CHART_FILE}]]", "", "## The constellations", ""]
    for row in state["figures"]:
        season = f" — rides highest in {_say(SEASON_WORDS[row['season']])}" if row.get("season") else ""
        lines.append(f"- [[{titles[str(row['id'])]}]]{season}")
    lines += ["", "## The brightest stars", ""]
    for star in state["stars"]:
        meaning = f" (“{star['meaning']}”)" if star["meaning"] else ""
        lines.append(f"- {star['name'] or 'Unnamed star'}{meaning}: magnitude {star['magnitude']:.1f}")
    told = [row for row in state["figures"] if row["lore"].get("story")]
    if told:
        lines += ["", "## Stories", ""]
        for row in told:
            lines += [f"### [[{titles[str(row['id'])]}]]", "", excerpt(row["lore"]["story"]), ""]
    files[f"{OVERVIEW_PAGE}.md"] = ("\n".join(lines).rstrip() + "\n").encode("utf-8")
    return files


def write_vault_pages(world_dir: str, *, pages_only: bool = False) -> List[str]:
    """The Sky folder of ``codex/_generated``: a page each figure, the Night
    sky page and its chart; a page for a figure since deleted goes. A file
    is written only where it changed, and the chart drawn only when the sky
    it is drawn from did (a lore save draws nothing). ``pages_only`` leaves
    the chart alone: a world calendar save rewrites only the pages' years.
    Returns the files the folder holds; none for a world whose sky cannot
    be read."""
    from .codex import finish_asset
    folder = os.path.join(world_dir, "codex", "_generated", VAULT_DIR)
    if not os.path.isdir(os.path.dirname(folder)):
        return []
    try:
        files = vault_pages(world_dir)
    except Exception:  # noqa: BLE001 - a sky that cannot be read leaves the rest of the vault
        return []
    os.makedirs(folder, exist_ok=True)
    chart = os.path.join(folder, CHART_FILE)
    relative = os.path.relpath(chart, world_dir)
    receipt = None
    if not pages_only:
        try:
            import matplotlib
            from . import star_chart
            from .publication_cache import input_digest
            from .publication_reuse import PublicationReuse
            data = star_chart.catalogue(world_dir)
            months = star_chart._month_ticks(data["cfg"])
            title = star_chart._world_name(world_dir)
            options = ("both", "png", "night", "en", 150.0, None)
            reuse = PublicationReuse(world_dir, name="vault-star-chart")
            # These are the exact inputs passed to the renderer. In particular,
            # ground-only changes to world_data.npz need not redraw the sky.
            # Use the existing product receipt to verify the PNG on disk.
            # Constellation prose belongs to the Markdown page, not to its ink.
            figures = [(row["name"], row["edges"], row.get("colour"))
                       for row in data["figures"]]
            rendering = {name: str(value) for name, value in matplotlib.rcParams.items()}
            key = reuse.key(input_digest((title, months, options, data["stars"], figures,
                                          data["ecliptic"], data["moon_path"], rendering)))
            if not reuse.can_keep("sky chart", key, [relative]):
                files[CHART_FILE] = star_chart._draw_catalogue(data, months, title, *options)
                receipt = reuse, key
        except (OSError, ValueError, KeyError, TypeError):
            pass
    for name in os.listdir(folder):
        if name.endswith(".md") and name not in files:
            os.remove(os.path.join(folder, name))
    for name, body in files.items():
        target = os.path.join(folder, name)
        try:
            with open(target, "rb") as handle:
                if handle.read() == body:
                    continue
        except OSError:
            pass
        finish_asset(target, body)
    if receipt is not None:
        reuse, key = receipt
        reuse.record("sky chart", key, [relative])
        reuse.save()
    return sorted({*files, *([CHART_FILE] if os.path.isfile(chart) else [])})

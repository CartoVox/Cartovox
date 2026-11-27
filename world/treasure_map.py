"""A treasure map handout: a small torn sheet with a trail to an X.

A game master hands the players a prop, and a novelist prints one in the
book. This draws one from the saved world, so the X is somewhere real: a
hoard the landmarks overlay proposes (world/route_sites.py), any named
place, or a point the author gives.

* **The ground** is the book map's line art (world/book_map.py): coasts,
  lakes, rivers, the land's symbols and the names that fit, cropped to the
  spot and the landmark the trail starts from.
* **The trail** is a dashed line from the nearest named place to the X,
  wavering a little the way a hand draws, with a ring where it starts.
* **The clues** are written from what is really there: how many days' walk
  and in which direction from that place, the river beside the spot (where
  two rivers meet, the fork), the ground it lies in, and the sea when it is
  near. Nothing is invented.
* **The look**: clean ink, or old paper with stains, and torn or burnt
  edges. The title can also be written in the script of a tongue the world
  speaks (world/tongue_script.py) when that is there to read; without it
  the map simply goes without.
* **Two copies**: the game master's carries the spot's coordinates and what
  is buried there; the players' copy has neither.

Everything is seeded, by the request's seed and the spot, so the same
request draws the same map. Nothing in the world is changed.
"""
from __future__ import annotations

import io
import json
import math
import os
import random
import zlib
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

STYLES = ("paper", "ink")
EDGES = ("torn", "burnt", "clean")
FORMATS = {"png": "image/png", "pdf": "application/pdf"}
#: The sheet, inches, and the map inside its margin.
SHEET_IN = (7.0, 5.0)
MARGIN_IN = 0.45
DPI = 300
#: A day's walk on open ground, km (world/hex_key.py's foot pace for eight hours).
DAY_KM = 36.0
#: The trail starts from a named place no farther than this, km.
LANDMARK_KM = 600.0
#: The smallest stretch of ground a sheet shows, km across.
MIN_SPAN_KM = 120.0
#: A river this close to the spot is "beside" it, km.
RIVER_KM = 18.0
#: The sea this close is "within sound of" it, km.
SEA_KM = 12.0
#: Places a trail may start from: what a traveller can find and name.
LANDMARK_CATEGORIES = {"settlements", "capitals", "cities", "towns", "villages", "peaks", "mountains",
                       "landmarks", "caves", "lakes", "passes", "ruins", "springs", "volcanoes",
                       "monuments", "shrines", "forts", "castles", "ports", "waterfalls", "active_volcanoes",
                       "hot_springs", "wonders", "coastal_landforms", "markets", "mines", "route_sites"}
#: Sites the overlay proposes that are no place to start a trail from: what is lost or buried.
UNMARKED_SITES = {"hoard", "wreck", "battlefield"}
INK = (56, 38, 22)
PAPER_RGB = (236, 221, 184)
TRAIL_RGB = "#3a2412"
NUMBERS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven",
           8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve"}
POINTS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")


class TreasureMapError(ValueError):
    pass


def clean_request(values: Mapping[str, Any]) -> Dict[str, Any]:
    """A treasure map request, checked: the spot (``site`` or ``lat``/``lon``),
    the look, the copy and the file."""
    def pick(name, allowed, default):
        value = str(values.get(name) or default).strip().lower()
        if value not in allowed:
            raise TreasureMapError(f"{name} must be one of {', '.join(allowed)}")
        return value

    site = str(values.get("site") or "").strip()[:200]
    lat = lon = None
    if not site:
        try:
            lat, lon = float(values.get("lat")), float(values.get("lon"))
        except (TypeError, ValueError) as exc:
            raise TreasureMapError("Choose a hoard or a place, or give the spot's latitude and longitude") from exc
        if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 360):
            raise TreasureMapError("The spot's latitude is -90 to 90 and its longitude -180 to 360")
    try:
        seed = int(values.get("seed") or 1)
    except (TypeError, ValueError) as exc:
        raise TreasureMapError("The seed is a whole number") from exc
    flag = lambda name, default: str(values.get(name, default)).strip().lower() in ("1", "true", "yes", "on")
    return {"site": site, "lat": lat, "lon": lon, "style": pick("style", STYLES, "paper"),
            "edges": pick("edges", EDGES, "torn"), "stains": flag("stains", True),
            "script": flag("script", True), "players": flag("players", False),
            "format": pick("format", tuple(FORMATS), "png"), "seed": seed % (2 ** 31)}


# ---------------------------------------------------------------------------
# What is there
# ---------------------------------------------------------------------------

def _overlay(world_dir: str) -> List[Dict[str, Any]]:
    from .lore_map import build_lore_overlay
    try:
        return list(build_lore_overlay(world_dir, prepare=False).get("features") or [])
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _landmark(row: Mapping[str, Any]) -> bool:
    """A named place a traveller can find, not something lost or buried."""
    return (row.get("category") in LANDMARK_CATEGORIES and bool(row.get("name"))
            and row.get("site_kind") not in UNMARKED_SITES)


def spots(world_dir: str) -> Dict[str, Any]:
    """What a treasure map can mark: the overlay's hoards first, then the
    named places, by name."""
    features = _overlay(world_dir)
    hoards = [dict(id=row["id"], name=row["name"], lat=row["lat"], lon=row["lon"], summary=row.get("summary", ""))
              for row in features if row.get("site_kind") == "hoard"]
    places = sorted((dict(id=row["id"], name=row["name"], lat=row["lat"], lon=row["lon"])
                     for row in features if _landmark(row)),
                    key=lambda row: row["name"])
    return {"hoards": hoards, "places": places[:400], "script": _script_tongue(world_dir) is not None}


def _km(radius_km: float, lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius_km * math.asin(min(1.0, math.sqrt(a)))


def _bearing(lat1, lon1, lat2, lon2) -> str:
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    angle = math.degrees(math.atan2(math.sin(dl) * math.cos(p2),
                                    math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)))
    return POINTS[int(((angle % 360) + 22.5) // 45) % 8]


def _walk(km: float) -> str:
    days = km / DAY_KM
    if days < 0.4:
        return "A few hours' walk"
    if days < 0.75:
        return "Half a day's walk"
    count = max(1, round(days))
    if count == 1:
        return "A day's walk"
    return f"{NUMBERS.get(count, str(count)).capitalize()} days' walk"


def _named(name: str) -> str:
    """A place's name inside a sentence: "the Isthmus of Thingefjordr"."""
    return "the " + name[4:] if name.startswith("The ") else name


def _river(name: str) -> str:
    """A river's name as a clue says it: "the Ashwater", "River Dun"."""
    return name if name.lower().startswith(("the ", "river ")) else "the " + name


def _rivers(world_dir: str) -> List[Tuple[str, np.ndarray]]:
    """Named and unnamed river lines from the saved features: (name, lon/lat points)."""
    try:
        with open(os.path.join(world_dir, "world_features.geojson"), encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError):
        return []
    out = []
    for feature in (document.get("features") or []) if isinstance(document, Mapping) else []:
        properties = feature.get("properties") or {}
        kind = " ".join(str(properties.get(key) or "") for key in ("type", "kind", "feature_type")).lower()
        if "river" not in kind:
            continue
        geometry = feature.get("geometry") or {}
        lines = ([geometry.get("coordinates")] if geometry.get("type") == "LineString"
                 else geometry.get("coordinates") if geometry.get("type") == "MultiLineString" else [])
        for line in lines or []:
            points = np.asarray(line, dtype=float)
            if points.ndim == 2 and points.shape[1] >= 2 and len(points) >= 2:
                out.append((str(properties.get("name") or ""), points[:, :2]))
    return out


def _near_line(radius_km, lat, lon, points: np.ndarray) -> float:
    """The distance from the spot to a line's nearest vertex, km."""
    lats, lons = np.radians(points[:, 1]), np.radians(points[:, 0])
    p, l = math.radians(lat), math.radians(lon)
    a = np.sin((lats - p) / 2) ** 2 + math.cos(p) * np.cos(lats) * np.sin((lons - l) / 2) ** 2
    return float(2 * radius_km * np.arcsin(np.sqrt(np.clip(a, 0, 1))).min())


def clues(world_dir: str, lat: float, lon: float, features: Optional[List[Mapping[str, Any]]] = None,
          exclude: str = "", radius_km: Optional[float] = None) -> Dict[str, Any]:
    """The clue lines for a spot, and the landmark the trail starts from."""
    from .book_map import _World
    world = _World(world_dir)
    radius_km = radius_km or world.radius_km
    features = _overlay(world_dir) if features is None else features
    landmark, best = None, LANDMARK_KM
    for row in features:
        if row.get("id") == exclude or not _landmark(row):
            continue
        distance = _km(radius_km, row["lat"], row["lon"], lat, lon)
        if 2.0 <= distance < best:
            landmark, best = row, distance
    lines = []
    if landmark is not None:
        lines.append(f"{_walk(best)} {_bearing(landmark['lat'], landmark['lon'], lat, lon)} "
                     f"of {_named(landmark['name'])}.")
    near = [(name, _near_line(radius_km, lat, lon, points)) for name, points in _rivers(world_dir)]
    near = sorted((row for row in near if row[1] <= RIVER_KM), key=lambda row: row[1])
    named = []
    for name, _distance in near:
        if name and name not in named:
            named.append(name)
    if len(named) >= 2:
        lines.append(f"Where {_river(named[0])} meets {_river(named[1])}.")
    elif len(near) >= 2:
        lines.append("Where the river forks." if not named else f"Where {_river(named[0])} forks.")
    elif near:
        lines.append(f"Beside {_river(named[0])}." if named else "Beside the river.")
    ground = _ground(world_dir, world, lat, lon)
    if ground:
        lines.append(ground)
    return {"lines": lines[:4], "landmark": landmark, "landmark_km": round(best, 1) if landmark else None}


def _ground(world_dir, world, lat, lon) -> str:
    """What the ground is at the spot, and the sea when it is near."""
    from .biomes import BIOMES
    row = min(world.height - 1, max(0, int((90 - lat) / 180 * world.height)))
    col = int((lon + 180) % 360 / 360 * world.width) % world.width
    words = ""
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            biome = int(data["biome_id"][row, col]) if "biome_id" in data.files else -1
            height = float(data["elevation"][row, col]) if "elevation" in data.files else 0.0
    except (OSError, ValueError, KeyError):
        biome, height = -1, 0.0
    if 0 <= biome < len(BIOMES):
        words = f"In the {BIOMES[biome][1].lower()}"
        if height > 1800:
            words += ", high among the peaks"
        elif height > 900:
            words += ", up in the hills"
    km_per_cell = 2 * math.pi * world.radius_km / world.width
    reach = max(1, int(math.ceil(SEA_KM / km_per_cell)))
    rows = slice(max(0, row - reach), min(world.height, row + reach + 1))
    cols = [(col + offset) % world.width for offset in range(-reach, reach + 1)]
    if world.land[row, col] and not world.land[rows][:, cols].all():
        words = (words + ", within sound of the sea") if words else "Within sound of the sea"
    return words + "." if words else ""


# ---------------------------------------------------------------------------
# A script for the title, when the world speaks a tongue with one
# ---------------------------------------------------------------------------

def _script_tongue(world_dir: str):
    """The first tongue the world speaks and its script's signs, or None
    when the script module or the tongue is not there to read."""
    try:
        from .manifest import read_json
        from .names import family_specs, installed_tongues
        from .tongue_script import alphabet, hand, script_key, spell_out  # noqa: F401
        from .tongues import specs_from_world_dir
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        spoken = ((summary.get("names") or {}).get("tongues") or {}) if isinstance(summary, Mapping) else {}
        if not isinstance(spoken, Mapping) or not spoken:
            return None
        with installed_tongues(specs_from_world_dir(world_dir)):
            specs = dict(family_specs())
        tongue = next((key for key in sorted(spoken) if specs.get(key)), None)
        if tongue is None:
            return None
        return tongue, specs[tongue], script_key(tongue, specs)
    except (ImportError, AttributeError, OSError, KeyError, TypeError, ValueError):
        return None


def _script_strokes(world_dir: str, text: str) -> List[np.ndarray]:
    """The text written in the tongue's script, as polylines in sign units
    (16 tall, reading left to right), or none."""
    found = _script_tongue(world_dir)
    if not found:
        return []
    try:
        from .tongue_script import _XS, _YS, alphabet, hand, spell_out
        _tongue, spec, key = found
        signs = alphabet(spec, key, [text])
        style = hand(key)
        written = spell_out(text, signs)
    except (ImportError, AttributeError, KeyError, TypeError, ValueError):
        return []
    lines, at = [], 0.0
    slant = math.tan(math.radians(float(style.get("slant") or 0)))
    for row in written:
        if row is None:
            at += 10.0
            continue
        parts = []
        if not row["vowel"]:
            if style.get("stem"):
                parts.append([(6.0, 0.0), (6.0, 16.0)])
            for a, b in row["strokes"]:
                parts.append([(_XS[a[0]], _YS[a[1]]), (_XS[b[0]], _YS[b[1]])])
            at_advance = 16.0
        else:
            for _kind, place in row["marks"]:
                x = (3.0, 6.0, 9.0)[place]
                parts.append([(x - 2.0, 9.0), (x + 2.0, 7.0)])
            at_advance = 11.0
        for part in parts:
            points = np.asarray(part, dtype=float)
            points[:, 0] += at - slant * (points[:, 1] - 8.0)
            lines.append(points)
        at += at_advance
    return lines


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _view(world, lat, lon, landmark, aspect) -> Dict[str, float]:
    """A window holding the spot and the landmark, in the book map's terms."""
    deg_km = math.pi * world.radius_km / 180.0
    points = [(lat, lon)] + ([(landmark["lat"], landmark["lon"])] if landmark else [])
    lat0 = sum(p[0] for p in points) / len(points)
    lons = [lon] + [((p[1] - lon + 180) % 360) - 180 + lon for p in points[1:]]
    lon_c = sum(lons) / len(lons)
    k = max(0.15, math.cos(math.radians(lat0)))
    tall = max(MIN_SPAN_KM / deg_km, (max(p[0] for p in points) - min(p[0] for p in points)) * 1.5)
    wide = max(MIN_SPAN_KM / deg_km, (max(lons) - min(lons)) * k * 1.5)
    if wide / tall < aspect:
        wide = tall * aspect
    else:
        tall = wide / aspect
    tall = min(tall, 160.0)
    north, south = min(84.0, lat0 + tall / 2), max(-84.0, lat0 - tall / 2)
    return {"west": lon_c - wide / k / 2, "east": lon_c + wide / k / 2, "south": south, "north": north,
            "lat0": lat0, "lon0": lon_c, "k": k, "height_share": min(1.0, (north - south) / tall),
            "width_share": 1.0}


def _trail(rand, x1, y1, x2, y2, steps=7) -> np.ndarray:
    """A hand-drawn trail: the straight line, pushed a little off it."""
    t = np.linspace(0, 1, steps + 2)
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    wobble = np.array([0.0] + [rand.uniform(-.07, .07) for _ in range(steps)] + [0.0]) * length
    return np.stack([x1 + dx * t + nx * wobble, y1 + dy * t + ny * wobble], axis=1)


def _resolve(world_dir, request, features):
    """The spot: its latitude, longitude, name, what lies there, and its id."""
    if request["site"]:
        row = next((row for row in features if row.get("id") == request["site"]), None)
        if row is None:
            raise TreasureMapError("That hoard or place is no longer on this world's map")
        return float(row["lat"]), float(row["lon"]), row["name"], row.get("summary", ""), row["id"]
    return float(request["lat"]), ((float(request["lon"]) + 180) % 360) - 180, "", "", ""


def render(world_dir: str, request: Mapping[str, Any]) -> bytes:
    """The treasure map as the file the request asks for."""
    from PIL import Image
    from matplotlib import patheffects
    from .book_map import _World, _page, clean_request as book_request
    from .climograph import figure_bytes

    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        raise FileNotFoundError("This world has no saved map data to draw a treasure map from")
    features = _overlay(world_dir)
    lat, lon, name, buried, site = _resolve(world_dir, request, features)
    world = _World(world_dir)
    found = clues(world_dir, lat, lon, features, exclude=site, radius_km=world.radius_km)
    landmark = found["landmark"]
    title = name or "Here lies the treasure"
    rand = random.Random(zlib.crc32(f"{request['seed']}:{lat:.4f}:{lon:.4f}".encode()))

    sheet_w, sheet_h = SHEET_IN
    layout = {"trim_w": sheet_w, "trim_h": sheet_h, "pages": 1, "sheet_w": sheet_w, "sheet_h": sheet_h,
              "map": (MARGIN_IN, MARGIN_IN, sheet_w - 2 * MARGIN_IN, sheet_h - 2 * MARGIN_IN),
              "fold": None, "label": ""}
    mx, my, mw, mh = layout["map"]
    book = book_request({"trim": "a5", "dpi": DPI, "ink": "black", "labels": True, "borders": False,
                         "roads": True, "title": title})
    view = _view(world, lat, lon, landmark, mw / mh)
    figure = _page(world_dir, world, book, layout, view, 0.0, sheet_w, "en")
    axes = figure.axes[0]
    k, lon0 = view["k"], view["lon0"]

    def at(point_lat, point_lon):
        return ((((point_lon - lon0 + 180) % 360) - 180) * k, point_lat)

    x2, y2 = at(lat, lon)
    span = (view["east"] - view["west"]) * k
    mark = span * 0.018
    if landmark is not None:
        x1, y1 = at(landmark["lat"], landmark["lon"])
        line = _trail(rand, x1, y1, x2, y2)
        axes.plot(line[:, 0], line[:, 1], color=TRAIL_RGB, linewidth=1.6, linestyle=(0, (4, 3)),
                  solid_capstyle="round", zorder=8)
        axes.plot([x1], [y1], marker="o", markersize=9, markerfacecolor="none", markeredgecolor=TRAIL_RGB,
                  markeredgewidth=1.4, zorder=8)
    for sign in (1, -1):
        axes.plot([x2 - mark, x2 + mark], [y2 - mark * sign, y2 + mark * sign], color=TRAIL_RGB,
                  linewidth=3.2, solid_capstyle="round", zorder=9)

    # The clues, the script and, on the game master's copy, the spot itself,
    # in the sheet's own inches.
    sheet = figure.add_axes((0, 0, 1, 1))
    sheet.axis("off")
    sheet.set_xlim(0, sheet_w)
    sheet.set_ylim(0, sheet_h)
    halo = [patheffects.withStroke(linewidth=3, foreground="white")]
    for index, text in enumerate(found["lines"]):
        sheet.text(MARGIN_IN + 0.15, MARGIN_IN + 0.85 + 0.2 * (len(found["lines"]) - 1 - index), text,
                   fontsize=9.5, family="DejaVu Serif", style="italic", color="#2b2118", path_effects=halo,
                   zorder=20)
    if request["script"]:
        strokes = _script_strokes(world_dir, title)
        if strokes:
            width = max(float(line[:, 0].max()) for line in strokes)
            scale = min(0.012, 2.4 / max(width, 1.0))
            left, top = sheet_w - MARGIN_IN - 0.15 - width * scale, sheet_h - MARGIN_IN - 0.55
            for line in strokes:
                # Haloed like the clues: drawn bare over the hills' ink
                # the script could not be told from the mountains.
                sheet.plot(left + line[:, 0] * scale, top - line[:, 1] * scale, color="#2b2118",
                           linewidth=1.3, solid_capstyle="round", zorder=20, path_effects=halo)
    if not request["players"]:
        where = f"{abs(lat):.2f}° {'N' if lat >= 0 else 'S'}, {abs(lon):.2f}° {'E' if lon >= 0 else 'W'}"
        note = where + (f" · {buried}" if buried else "")
        sheet.text(sheet_w - MARGIN_IN - 0.1, MARGIN_IN + 0.12, note[:140], fontsize=6.5, ha="right",
                   family="DejaVu Sans", color="#2b2118", path_effects=halo, zorder=20)
    image = Image.open(io.BytesIO(figure_bytes(figure, "png", DPI))).convert("L")
    picture = _age(image, request, rand)
    out = io.BytesIO()
    if request["format"] == "pdf":
        flat = Image.new("RGB", picture.size, "white")
        flat.paste(picture, mask=picture.getchannel("A"))
        flat.save(out, format="PDF", resolution=DPI)
    else:
        picture.save(out, format="PNG", dpi=(DPI, DPI), optimize=True)
    return out.getvalue()


def _age(image, request, rand):
    """Ink on old paper, stained and torn or burnt, as RGBA."""
    from PIL import Image, ImageFilter
    grey = np.asarray(image, dtype=np.float32) / 255.0
    h, w = grey.shape
    seed = rand.randrange(2 ** 31)
    noise = np.random.default_rng(seed)
    if request["style"] == "paper":
        # Mottled paper: low-frequency noise under the ink.
        small = noise.normal(0, 1, (max(2, h // 250), max(2, w // 250))).astype(np.float32)
        mottle = np.asarray(Image.fromarray(small).resize((w, h), Image.BICUBIC), dtype=np.float32)
        tone = 1.0 - 0.03 * mottle - 0.02 * noise.random((h, w), dtype=np.float32)
        if request["stains"]:
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            for _ in range(rand.randint(2, 4)):
                cx, cy, r = rand.uniform(.1, .9) * w, rand.uniform(.1, .9) * h, rand.uniform(.05, .14) * w
                d = np.hypot(xx - cx, yy - cy) / r
                # A cup ring: darker at its rim, faint inside.
                tone -= 0.07 * np.exp(-((d - 1.0) / 0.06) ** 2) + 0.025 * (d < 1.0)
        paper = np.asarray(PAPER_RGB, dtype=np.float32) / 255.0
        ink = np.asarray(INK, dtype=np.float32) / 255.0
        rgb = (grey[..., None] * paper + (1 - grey[..., None]) * ink) * np.clip(tone, .6, 1.05)[..., None]
    else:
        rgb = np.repeat(grey[..., None], 3, axis=2)
    alpha = np.ones((h, w), dtype=np.float32)
    if request["edges"] != "clean":
        # The sheet's own edge, a seeded random walk inside its border.
        depth = int(0.035 * min(w, h))

        def edge(length):
            steps = noise.normal(0, depth * 0.03, length).cumsum()
            steps -= np.linspace(steps[0], steps[-1], length)
            # Smoothed over a few pixels, so the edge frays rather than streaks.
            steps = np.convolve(steps + noise.normal(0, depth * 0.12, length), np.ones(5) / 5, mode="same")
            return np.clip(depth * 0.5 + steps, 1, depth)

        top, bottom, left, right = edge(w), edge(w), edge(h), edge(h)
        rows = np.arange(h)[:, None]
        cols = np.arange(w)[None, :]
        distance = np.minimum.reduce([rows - top[None, :], (h - 1 - rows) - bottom[None, :],
                                      cols - left[:, None], (w - 1 - cols) - right[:, None]]).astype(np.float32)
        alpha = np.clip(distance / 2.0, 0, 1)
        if request["edges"] == "burnt":
            char = np.clip(1 - distance / (depth * 0.9), 0, 1) ** 1.5
            rgb = rgb * (1 - 0.85 * char[..., None]) + np.array([0.18, 0.09, 0.03]) * 0.85 * char[..., None]
    out = np.dstack([np.clip(rgb, 0, 1), alpha]) * 255.0
    picture = Image.fromarray(out.astype(np.uint8), "RGBA")
    return picture.filter(ImageFilter.SMOOTH) if request["style"] == "paper" else picture


def download_name(request: Mapping[str, Any]) -> str:
    return f"treasure-map{'-players' if request['players'] else ''}.{request['format']}"

"""Publish a bounded, offline tile pyramid with no Studio runtime or URLs."""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import numpy as np
from PIL import Image

from . import campaign_fog, map_tiles
from .manifest import read_json
from .player_handout import _campaign, campaign_features, visible
from .region_share import features as region_features, home_map
from .ui_text import Text
from .web_assets import WebAssets

LAYERS = {
    "relief": ("Physical relief", "Terrain height and seafloor relief."),
    "realms": ("Realms", "Colours distinguish the world's realms."),
    "biomes": ("Biomes", "Colours distinguish the world's biomes."),
    "koppen": ("Köppen climate", "Colours distinguish Köppen climate classes."),
    "precipitation": ("Annual precipitation", "Colours show annual rainfall bands."),
    "natural_colour": ("Natural colour", "The terrain and vegetation seen from above."),
}
# In player copies avoid tiles with political, settlement or annotation data.
PLAYER_LAYERS = {"relief", "biomes", "koppen", "precipitation", "natural_colour"}
MAX_LEVEL = 4
#: The map's categories that are towns.
TOWN_CATEGORIES = ("capitals", "settlements", "ports", "drawn_cities")
#: The author is looking at the map if it asked for a tile this lately.
AUTHOR_LOOKING_S = 3.0
#: What a fogged pixel is, in a player's copy.
FOGGED = (11, 12, 15)
UI_TEXT = (
    "Search places", "Layer", "Compendium", "Timeline", "Legend", "Zoom in", "Zoom out",
    "Fit map", "No matching places.", "No events to show.", "Show on map", "Made with CartoVox",
    "Offline web map", "Use the arrow keys to pan the map, plus or minus to zoom.",
    "Covered by campaign fog", "Overview", "World map",
    "Appearance", "Follow system", "Atlas Day", "Atlas Dark",
)


def _asset(assets, name):
    payload = assets.read(name)
    if payload is None:
        raise FileNotFoundError(name)
    return payload[0]


def _layers(world_dir, campaign):
    available = LAYERS if campaign is None else (
        set(campaign.get("visible_map_views") or ()) & PLAYER_LAYERS)
    layers = {}
    home = home_map(world_dir)
    if home is not None:
        # A region world's web map is its region's own map.
        from .region_views import describe, revision
        drawn = {row["id"] for row in describe(world_dir, home.rid, home.level)["views"]}
        layers = {key: revision(world_dir, home.rid, home.level)
                  for key in LAYERS if key in available and key in drawn}
        available = ()
    for key in LAYERS:
        if key in available:
            capability = map_tiles.capability("offline", world_dir, key)
            if capability:
                layers[key] = capability["revision"]
    if not layers:
        raise ValueError(Text("Show a supported map layer to players before exporting."))
    return layers


def _clamped_level(max_level=None):
    if max_level is None:
        return MAX_LEVEL
    try:
        value = int(max_level)
    except (TypeError, ValueError):
        return MAX_LEVEL
    return max(0, min(MAX_LEVEL, value))


def estimate(world_dir, for_players=False, campaign_id=None, *, max_level=None):
    campaign = _campaign(world_dir, campaign_id) if for_players else None
    layers = _layers(world_dir, campaign)
    top = _clamped_level(max_level)
    home = home_map(world_dir)
    if home is not None:
        levels = home.levels(top)
        top, count = len(levels) - 1, len(layers) * sum(row["columns"] * row["rows"] for row in levels)
    else:
        count = len(layers) * sum(2 * 4 ** level for level in range(top + 1))
    from .web_exports import seconds_for
    return {"layers": len(layers), "tiles": count, "max_level": top,
            **seconds_for(world_dir, layers, top),
            "low_mib": max(.1, round(count * 1.5 / 1024, 1)),
            "high_mib": max(2, round(count * 96 / 1024)),
            **({"campaign": campaign["id"]} if campaign is not None else {})}


def _places(world_dir, campaign, *, ids=False):
    """The places the map lists, and the planet's radius. In a region world
    those of its region alone, each with where it stands on the region's
    sheet (``at``, fractions from its north-west corner). ``ids`` adds what
    each is (``id``: its Compendium entry's, a town's ``cities:`` one for
    players) and the vault ``folder`` its page is in, which no page carries."""
    home = home_map(world_dir)
    if campaign is None:
        from .gazetteer import build_gazetteer_index
        index = build_gazetteer_index(world_dir, write_cache=False)
        root = (Path(world_dir) / "codex" / "_generated").resolve()
        places = []
        for row in index.get("entries", ()):
            if home is not None and (row.get("in_region") is False or row.get("kind") == "cities" or (
                    row.get("lat") is not None and not home.holds(row["lon"], row["lat"]))):
                continue
            place = {key: row.get(key) for key in ("name", "subtitle", "kind_label", "lat", "lon", "search")}
            if row.get("page"):
                note = (Path(world_dir) / row["page"]).resolve()
                if note.is_relative_to(root) and note.suffix.lower() == ".md" and note.is_file():
                    with note.open(encoding="utf-8", errors="replace") as stream:
                        # The offline map shows a page's opening, the website the whole page.
                        place["description"] = stream.read(-1 if ids else 2400)
                    if ids:
                        place["folder"] = note.parent.relative_to(Path(world_dir).resolve()).as_posix()
            if home is not None and row.get("lat") is not None:
                place["at"] = _at(home, row)
            if ids:
                place["id"] = str(row.get("id") or "")
            places.append(place)
        return places, 6371.0
    from .lore_map import build_lore_overlay
    overlay = build_lore_overlay(world_dir, prepare=False)
    radius = float((overlay.get("planet") or {}).get("radius_km") or 6371)
    categories = {row["id"]: row["label"] for row in overlay.get("categories", ())}
    rows = []
    features = overlay.get("features", ())
    if home is not None:
        features = campaign_features({"features": region_features(world_dir, overlay, home)}, campaign)
    for row in features:
        if visible(row, campaign) and campaign_fog.visible(campaign["fog"], row["lon"], row["lat"], radius):
            rows.append({"name": row["name"], "kind_label": categories.get(row["category"], ""),
                         "lon": row["lon"], "lat": row["lat"],
                         **({"at": _at(home, row)} if home is not None else {}),
                         **({"id": ("cities:" if row["category"] in TOWN_CATEGORIES else "") + str(row["id"])}
                            if ids else {})})
    return rows, radius


def _at(home, row):
    return [round(value, 5) for value in home.at(row["lon"], row["lat"])]


def _timeline(world_dir, campaign):
    if campaign is not None:
        from .living_world import player_news
        return [{"title": news} for news in player_news(campaign)]
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {})
    return [{"title": str(event["event"]), "date": str(event.get("year", "")),
             "context": str(era.get("era", ""))}
            for era in lore.get("timeline", ()) if isinstance(era, dict)
            for event in era.get("events", ()) if isinstance(event, dict) and event.get("event")]


def _seen(level, x, y, fog, radius):
    """Which of a tile's pixels the party has seen; None without fog."""
    if not fog:
        return None
    size = map_tiles.TILE_SIZE
    bounds = map_tiles.tile_bounds(level, x, y)
    centres = np.arange(size) + .5
    lon = -180 + (bounds["x"] + centres) * 360 / bounds["width"]
    lat = 90 - (bounds["y"] + centres) * 180 / bounds["height"]
    return campaign_fog.raster_visibility(fog, size, size, radius, longitudes=lon, latitudes=lat)


def _raster(path, seen):
    with Image.open(path) as source:
        bleed = (source.width - map_tiles.TILE_SIZE) // 2
        size = map_tiles.TILE_SIZE
        image = source.crop((bleed, bleed, bleed + size, bleed + size)).convert("RGB")
    if seen is not None:
        pixels = np.asarray(image).copy()
        pixels[~seen] = FOGGED
        image = Image.fromarray(pixels)
    return _encoded(image, seen is not None)


def _encoded(image, fogged):
    output = io.BytesIO()
    # A fresh encoding drops metadata, including all tile source references.
    if fogged:
        image.save(output, "PNG", compress_level=3)
    else:
        image.save(output, "JPEG", quality=86, optimize=True)
    return output.getvalue()


def _workers(world_dir):
    """Places drawn at once: one for each of the map's worker processes;
    without them, as many as the server draws itself."""
    from . import map_tile_pool
    pool = map_tile_pool.active()
    if pool is not None and pool.target(world_dir) and pool.size > 1:
        return pool.size
    return max(1, map_tiles.RENDER_WORKERS)


class _Turns:
    """While the author moves the open map, an export leaves two of the map's
    workers to it, so its tiles never wait behind the archive's."""

    def __init__(self, workers):
        self.workers, self.busy = workers, 0
        self.lock = threading.Lock()

    def _room(self):
        from . import map_tile_pool
        pool = map_tile_pool.active()
        looking = pool is not None and pool.asked_lately(AUTHOR_LOOKING_S)
        return max(1, self.workers - 2) if looking else self.workers

    def __enter__(self):
        while True:
            with self.lock:
                if self.busy < self._room():
                    self.busy += 1
                    return self
            time.sleep(.05)

    def __exit__(self, *_error):
        with self.lock:
            self.busy -= 1


def tile_files(world_dir, layers, top, fog, radius, suffix, watch=None):
    """Every tile of the pyramid, as (path in the archive, encoded bytes),
    in a fixed order.

    A place is drawn in all its layers together (map_tiles.render_place) and
    places side by side, handed back in order, so the archive is the same
    whichever finishes first. Under fog, a place the party has seen nothing
    of is one black tile, and is not drawn at all. ``watch`` is told of each
    place drawn (:class:`world.web_exports.Watch`) and may stop the work.
    """
    places = [(level, x, y) for level in range(top + 1)
              for y in range(2 ** level) for x in range(2 ** (level + 1))]
    if watch is not None:
        from .web_exports import undrawn
        watch.begin(len(places), len(layers), -(-undrawn(world_dir, layers, top) // len(layers)))
    size = map_tiles.TILE_SIZE
    hidden = _encoded(Image.new("RGB", (size, size), FOGGED), True) if fog else b""

    def draw(place):
        level, x, y = place
        names = [f"tiles/{layer}/{level}/{x}/{y}.{suffix}" for layer in layers]
        seen = _seen(level, x, y, fog, radius)
        if seen is not None and not seen.any():
            return [(name, hidden) for name in names], None
        drawn = []
        with turns:
            started = time.monotonic()
            paths = map_tiles.render_place(world_dir, layers, level, x, y, before=lambda: drawn.append(True))
        rows = [(name, _raster(path, seen)) for name, path in zip(names, paths)]
        return rows, time.monotonic() - started if drawn else None

    workers = _workers(world_dir)
    turns = _Turns(workers)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # A bounded window ahead of the writer, so finished tiles do not
        # pile up in memory while the archive catches up.
        pending = deque()

        def next_place():
            future = pending.popleft()
            while watch is not None and not wait([future], timeout=1).done:
                watch.waiting()
            rows, seconds = future.result()
            if watch is not None:
                watch.place(seconds, workers)
            return rows
        try:
            for place in places:
                pending.append(pool.submit(draw, place))
                if len(pending) >= workers * 3:
                    yield from next_place()
            while pending:
                yield from next_place()
        finally:
            for future in pending:
                future.cancel()


def build(world_dir, *, for_players=False, campaign_id=None, language="en", assets=None, max_level=None,
          watch=None):
    assets = assets or WebAssets.default()
    campaign = _campaign(world_dir, campaign_id) if for_players else None
    layers = _layers(world_dir, campaign)
    top = _clamped_level(max_level)
    places, radius = _places(world_dir, campaign)
    fog = campaign["fog"] if campaign is not None and campaign["fog"].get("enabled") else None
    if fog and len(fog["steps"]) > 100:
        # Bound this offline render's repeated per-pixel visibility work.
        raise ValueError(Text("This campaign’s fog is too complex for an offline web map."))
    if campaign is None:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {})
        manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
        title = manifest.get("name") or summary.get("world_name") or summary.get("name") or Path(world_dir).name
    else:
        title = campaign["player_title"]
    lang = language if language in {"de", "fr", "es", "pt", "pl"} else "en"
    locale = json.loads(_asset(assets, f"locales/{lang}.json"))
    words = locale.get("messages", locale)
    if campaign is not None and title == "The known world":
        title = words.get(title, title)
    labels = {key: words.get(key, key) for key in UI_TEXT}
    from .dynamic_map_controls import dynamic_map_spec
    layer_rows = []
    for key in layers:
        swatches = []
        if key in {"biomes", "realms", "koppen", "precipitation"}:
            spec = dynamic_map_spec(world_dir, key) or {}
            swatches = [{"colour": row["color"], "label": words.get(row["label"], row["label"])}
                        for row in spec.get("categories", ()) if row.get("color") and row.get("label")]
        layer_rows.append({"id": key, "name": words.get(LAYERS[key][0], LAYERS[key][0]),
                           "legend": words.get(LAYERS[key][1], LAYERS[key][1]), "swatches": swatches})
    suffix = "png" if fog else "jpg"
    data = {"title": title, "language": lang, "ui": labels, "places": places,
            "timeline": _timeline(world_dir, campaign), "fog": bool(fog),
            "defaultLayer": ((campaign or {}).get("base_map_view") if
                             (campaign or {}).get("base_map_view") in layers else next(iter(layers))),
            "layers": layer_rows, "suffix": suffix, "maxLevel": top, "tileSize": map_tiles.TILE_SIZE}
    home = home_map(world_dir)
    if home is not None:
        data["levels"] = home.levels(top)
        data["maxLevel"] = top = len(data["levels"]) - 1
    # The data file is a classic script because file:// browsers restrict
    # fetch() of sibling JSON. No content is interpolated into HTML.
    encoded = json.dumps(data, ensure_ascii=True).replace("<", "\\u003c")
    fd, filename = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    try:
        with ZipFile(filename, "w", ZIP_DEFLATED) as archive:
            for name in ("index.html", "viewer.js", "viewer.css"):
                archive.writestr(name, _asset(assets, f"offline-web-map/{name}"))
            archive.writestr("map-data.js", f"globalThis.cartovoxMap = {encoded};\n")
            for name, body in (tile_files(world_dir, layers, top, fog, radius, suffix, watch) if home is None
                               else home.tiles(layers, top, campaign, suffix, watch)):
                archive.writestr(name, body, ZIP_STORED)
        if campaign is not None:
            current = _campaign(world_dir, campaign["id"])
            if current != campaign or _places(world_dir, current)[0] != places:
                raise ValueError(Text("Player visibility changed during export. Try again."))
        return filename
    except BaseException:
        Path(filename).unlink(missing_ok=True)
        raise

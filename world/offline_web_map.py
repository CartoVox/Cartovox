"""Publish a bounded, offline tile pyramid with no Studio runtime or URLs."""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import numpy as np
from PIL import Image

from . import campaign_fog, map_tiles
from .manifest import read_json
from .player_handout import _campaign, visible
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
    count = len(layers) * sum(2 * 4 ** level for level in range(top + 1))
    return {"layers": len(layers), "tiles": count, "max_level": top,
            "low_mib": max(.1, round(count * 1.5 / 1024, 1)),
            "high_mib": max(2, round(count * 96 / 1024)),
            **({"campaign": campaign["id"]} if campaign is not None else {})}


def _places(world_dir, campaign):
    if campaign is None:
        from .gazetteer import build_gazetteer_index
        index = build_gazetteer_index(world_dir, write_cache=False)
        root = (Path(world_dir) / "codex" / "_generated").resolve()
        places = []
        for row in index.get("entries", ()):
            place = {key: row.get(key) for key in ("name", "subtitle", "kind_label", "lat", "lon", "search")}
            if row.get("page"):
                note = (Path(world_dir) / row["page"]).resolve()
                if note.is_relative_to(root) and note.suffix.lower() == ".md" and note.is_file():
                    with note.open(encoding="utf-8", errors="replace") as stream:
                        place["description"] = stream.read(2400)
            places.append(place)
        return places, 6371.0
    from .lore_map import build_lore_overlay
    overlay = build_lore_overlay(world_dir, prepare=False)
    radius = float((overlay.get("planet") or {}).get("radius_km") or 6371)
    categories = {row["id"]: row["label"] for row in overlay.get("categories", ())}
    rows = []
    for row in overlay.get("features", ()):
        if visible(row, campaign) and campaign_fog.visible(campaign["fog"], row["lon"], row["lat"], radius):
            rows.append({"name": row["name"], "kind_label": categories.get(row["category"], ""),
                         "lon": row["lon"], "lat": row["lat"]})
    return rows, radius


def _timeline(world_dir, campaign):
    if campaign is not None:
        from .living_world import player_news
        return [{"title": news} for news in player_news(campaign)]
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {})
    return [{"title": str(event["event"]), "date": str(event.get("year", "")),
             "context": str(era.get("era", ""))}
            for era in lore.get("timeline", ()) if isinstance(era, dict)
            for event in era.get("events", ()) if isinstance(event, dict) and event.get("event")]


def _raster(path, level, x, y, fog, radius):
    with Image.open(path) as source:
        bleed = (source.width - map_tiles.TILE_SIZE) // 2
        size = map_tiles.TILE_SIZE
        image = source.crop((bleed, bleed, bleed + size, bleed + size)).convert("RGB")
    if fog:
        bounds = map_tiles.tile_bounds(level, x, y)
        centres = np.arange(size) + .5
        lon = -180 + (bounds["x"] + centres) * 360 / bounds["width"]
        lat = 90 - (bounds["y"] + centres) * 180 / bounds["height"]
        seen = campaign_fog.raster_visibility(fog, size, size, radius, longitudes=lon, latitudes=lat)
        pixels = np.asarray(image).copy()
        pixels[~seen] = (11, 12, 15)
        image = Image.fromarray(pixels)
    output = io.BytesIO()
    # A fresh encoding drops metadata, including all tile source references.
    if fog:
        image.save(output, "PNG", compress_level=3)
    else:
        image.save(output, "JPEG", quality=86, optimize=True)
    return output.getvalue()


def tile_files(world_dir, layers, top, fog, radius, suffix):
    """Every tile of the pyramid, as (path in the archive, encoded bytes),
    in a fixed order.

    Tiles are drawn side by side, as many as the live map draws
    (map_tiles.RENDER_WORKERS), and handed back in order, so the archive is
    the same whichever finishes first. Drawn one at a time, a Sketch world's
    4,092 tiles took over ten minutes.
    """
    jobs = [(layer, revision, level, x, y)
            for layer, revision in layers.items()
            for level in range(top + 1)
            for y in range(2 ** level)
            for x in range(2 ** (level + 1))]

    def draw(job):
        layer, revision, level, x, y = job
        path = map_tiles.render_tile(world_dir, layer, level, x, y,
                                     expected_revision=revision, projection="equirectangular")
        return f"tiles/{layer}/{level}/{x}/{y}.{suffix}", _raster(path, level, x, y, fog, radius)

    workers = max(1, map_tiles.RENDER_WORKERS)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # A bounded window ahead of the writer, so finished tiles do not
        # pile up in memory while the archive catches up.
        pending = deque()
        for job in jobs:
            pending.append(pool.submit(draw, job))
            if len(pending) >= workers * 4:
                yield pending.popleft().result()
        while pending:
            yield pending.popleft().result()


def build(world_dir, *, for_players=False, campaign_id=None, language="en", assets=None, max_level=None):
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
        title = summary.get("world_name") or summary.get("name") or Path(world_dir).name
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
            for name, body in tile_files(world_dir, layers, top, fog, radius, suffix):
                archive.writestr(name, body, ZIP_STORED)
        if campaign is not None:
            current = _campaign(world_dir, campaign["id"])
            if current != campaign or _places(world_dir, current)[0] != places:
                raise ValueError(Text("Player visibility changed during export. Try again."))
        return filename
    except BaseException:
        Path(filename).unlink(missing_ok=True)
        raise

"""A world tour: the author's saved map views played in order, with captions.

A game master opening session zero, or a novelist putting a map on a website,
wants to walk an audience round the world: the whole continent, then the
capital, then the pass the story begins at. A tour is that walk: an ordered
list of stops, each a saved World-map view (world/map_views.py) with a
caption, optional notes and a time to stay. Notes and whole stops can be
marked for the game master alone; the players' copy leaves them out.

The tour is kept in ``world_tour.json`` beside the views it names, with
revision-checked saves like theirs. A stop whose view was deleted is kept
and reported, so a deleted view never silently empties the tour.

It plays in the app over the live map, and exports as one offline HTML page
built on the world's clean relief or biome sheet (the interactive map's,
world/interactive_map.py): it pans and zooms to each stop in turn, steps on
the arrow keys, the space bar, a click or a game controller's buttons, and
needs nothing installed and no connection.
"""

from __future__ import annotations

import base64
import html
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping

from .manifest import atomic_write_json
from .map_documents import DocumentConflict, synchronized
from .presentation import normalise_projection
from .ui_text import Text

FILENAME = "world_tour.json"
#: The page's background (#0d2231), round a projection that is not a rectangle.
PAGE_GROUND = (13, 34, 49)
MAX_STOPS = 60
MAX_BYTES = 256 * 1024
MIN_SECONDS, MAX_SECONDS = 2, 120


def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    printable = "".join(" " if ord(char) < 32 or ord(char) == 127 else char for char in value)
    return " ".join(printable.split())[:limit] if limit <= 200 else printable.strip()[:limit]


def clean_stop(value: Any) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(Text("Each stop of a tour is a saved view with a caption"))
    view_id = value.get("view_id")
    if not isinstance(view_id, str) or not view_id or len(view_id) > 64:
        raise ValueError(Text("Each stop of a tour is a saved view with a caption"))
    try:
        seconds = int(value.get("seconds", 8))
    except (TypeError, ValueError):
        seconds = 8
    return {
        "view_id": view_id,
        "caption": _text(value.get("caption"), 160),
        "notes": _text(value.get("notes"), 2000),
        "seconds": max(MIN_SECONDS, min(MAX_SECONDS, seconds)),
        "gm_only": value.get("gm_only") is True,
    }


def _path(world_dir: str) -> Path:
    path = Path(world_dir) / FILENAME
    if path.is_symlink():
        raise ValueError("A world tour must be stored inside its project")
    return path


@synchronized
def read(world_dir: str) -> Dict[str, Any]:
    """The tour as saved, each stop told whether its view is still there."""
    from . import map_views

    path = _path(world_dir)
    tour = {"version": 1, "revision": 0, "title": "", "stops": []}
    if path.exists():
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("The saved world tour exceeds 256 KiB")
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not isinstance(raw.get("stops"), list):
            raise ValueError("The saved world tour is damaged")
        tour = {"version": 1, "revision": int(raw.get("revision") or 0),
                "title": _text(raw.get("title"), 120),
                "stops": [clean_stop(row) for row in raw["stops"][:MAX_STOPS]]}
    views = {row["id"]: row for row in map_views.read(world_dir)["views"]}
    for stop in tour["stops"]:
        stop["missing"] = stop["view_id"] not in views
    return tour


@synchronized
def save(world_dir: str, command: Mapping[str, Any]) -> Dict[str, Any]:
    """Replace the tour, refused when it changed since ``revision`` was read."""
    before = read(world_dir)
    if not isinstance(command, Mapping) or command.get("revision") != before["revision"]:
        raise DocumentConflict("The world tour changed in another window. Reload it before saving again.")
    stops = command.get("stops")
    if not isinstance(stops, list) or len(stops) > MAX_STOPS:
        raise ValueError(Text("A tour has at most {count} stops", count=MAX_STOPS))
    result = {"version": 1, "revision": before["revision"] + 1,
              "title": _text(command.get("title"), 120),
              "stops": [clean_stop(row) for row in stops]}
    if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
        raise ValueError("The saved world tour exceeds 256 KiB")
    atomic_write_json(str(_path(world_dir)), result)
    return read(world_dir)


def stops_for_page(world_dir: str, *, players: bool) -> List[Dict[str, Any]]:
    """The stops a page plays: each with its view's camera, in order."""
    from . import map_views

    views = {row["id"]: row for row in map_views.read(world_dir)["views"]}
    rows = []
    for stop in read(world_dir)["stops"]:
        view = views.get(stop["view_id"])
        if view is None or (players and stop["gm_only"]):
            continue
        # Each stop is shown in its view's own projection. The camera is a
        # fraction of that projection's sheet, as on the World map. Only the
        # plain grid turns there, and the page's grid is unturned: a view
        # saved with the world turned to centre on longitude ``turn`` has its
        # centre that far east on it.
        projection = normalise_projection((view.get("presentation") or {}).get("projection"))
        camera = dict(view["camera"])
        if projection == "equirectangular":
            camera["x"] = (camera["x"] + float(view.get("turn") or 0.0) / 360.0) % 1.0
        rows.append({"title": view["name"], "caption": stop["caption"] or view["name"],
                     "notes": "" if players else stop["notes"], "seconds": stop["seconds"],
                     "camera": camera, "projection": projection})
    return rows


def _projected(sheet, projection: str):
    """The flat sheet in ``projection``, on the page's sea-dark ground (a
    JPEG keeps no transparency for the space round a rounded projection)."""
    from PIL import Image

    from .projection import reproject_compromise_image

    if projection == "equirectangular":
        return sheet
    drawn = reproject_compromise_image(sheet, projection, width=sheet.width)
    ground = Image.new("RGB", drawn.size, PAGE_GROUND)
    ground.paste(drawn, mask=drawn.getchannel("A"))
    return ground


def _jpeg(image) -> str:
    stream = io.BytesIO()
    image.save(stream, format="JPEG", quality=85, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def build(world_dir: str, *, source: str = "relief", players: bool = False) -> Dict[str, Any]:
    """The tour as one offline HTML page."""
    from .interactive_map import SOURCES, _sheet

    stops = stops_for_page(world_dir, players=players)
    if not stops:
        raise ValueError(Text("Add a stop to the tour first"))
    sheet, _relative = _sheet(world_dir, source)
    # One picture per projection the stops use, drawn once each.
    sheets: List[Dict[str, Any]] = []
    index: Dict[str, int] = {}
    for stop in stops:
        projection = stop.pop("projection")
        if projection not in index:
            drawn = _projected(sheet, projection)
            index[projection] = len(sheets)
            sheets.append({"projection": projection, "width": drawn.width,
                           "height": drawn.height, "src": _jpeg(drawn)})
        stop["sheet"] = index[projection]
    image = sheets[stops[0]["sheet"]]["src"]
    world = _world_name(world_dir)
    title = read(world_dir)["title"] or f"A tour of {world}"
    data = {"title": title, "world": world, "map": SOURCES[source][0], "stops": stops,
            "sheets": [{key: row[key] for key in ("projection", "width", "height")} for row in sheets],
            "players": players}
    # The first stop's picture is the page's <img>; the others ride along as
    # data, so no picture is in the page twice.
    pictures = [None if number == stops[0]["sheet"] else row["src"]
                for number, row in enumerate(sheets)]
    # JSON inside a <script> ends at the first "</"; escaped, a caption
    # called "</script>" stays words.
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = (TEMPLATE.replace("{{TITLE}}", html.escape(title)).replace("{{IMAGE}}", image)
            .replace("{{PICTURES}}", json.dumps(pictures)).replace("{{DATA}}", payload))
    return {"html": page, "stops": len(stops), "bytes": len(page.encode("utf-8"))}


def _world_name(world_dir: str) -> str:
    from .manifest import read_json
    world = read_json(str(Path(world_dir) / "world.json"), {}) or {}
    return str(world.get("name") or Path(world_dir).name) if isinstance(world, dict) else Path(world_dir).name


TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="CartoVox">
<title>{{TITLE}}</title>
<style>
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; overflow: hidden; background: #0d2231; color: #f4efe4;
    font: 16px/1.45 Georgia, "Times New Roman", serif; }
  #stage { position: fixed; inset: 0; overflow: hidden; }
  #layer { position: absolute; left: 0; top: 0; transform-origin: 0 0;
    transition: transform 1.6s cubic-bezier(.45, .05, .25, 1); }
  #layer img { display: block; user-select: none; -webkit-user-drag: none; transition: opacity .5s ease; }
  #card { position: fixed; left: 50%; bottom: 28px; transform: translateX(-50%); width: min(720px, calc(100% - 32px));
    padding: 16px 20px; background: rgba(15, 18, 22, .82); border: 1px solid rgba(244, 239, 228, .25);
    border-radius: 6px; backdrop-filter: blur(6px); }
  #card h1 { margin: 0 0 4px; font-size: 1.35rem; font-weight: 600; }
  #card p { margin: 0; white-space: pre-wrap; color: #ddd6c7; }
  #card p:empty { display: none; }
  #bar { display: flex; gap: 8px; align-items: center; margin-top: 12px; font: 13px system-ui, sans-serif; }
  #bar button { font: inherit; color: inherit; background: rgba(244, 239, 228, .1); border: 1px solid rgba(244, 239, 228, .3);
    border-radius: 4px; padding: 4px 12px; cursor: pointer; }
  #bar button:focus-visible { outline: 2px solid #e0a95f; outline-offset: 2px; }
  #count { margin-left: auto; opacity: .75; }
  @media (prefers-reduced-motion: reduce) { #layer { transition: none; } }
</style>
</head>
<body>
<div id="stage"><div id="layer"><img id="sheet" alt="" src="{{IMAGE}}"></div></div>
<section id="card" aria-live="polite">
  <h1 id="caption"></h1>
  <p id="notes"></p>
  <div id="bar">
    <button type="button" id="prev" aria-label="Previous stop">&larr;</button>
    <button type="button" id="play" aria-label="Play or pause">&#9658;</button>
    <button type="button" id="next" aria-label="Next stop">&rarr;</button>
    <span id="count"></span>
  </div>
</section>
<script id="pictures" type="application/json">{{PICTURES}}</script>
<script id="tour" type="application/json">{{DATA}}</script>
<script>
(function () {
  'use strict';
  var data = JSON.parse(document.getElementById('tour').textContent);
  var pictures = JSON.parse(document.getElementById('pictures').textContent);
  var layer = document.getElementById('layer');
  var img = document.getElementById('sheet');
  var index = 0, playing = false, timer = null, shown = data.stops[0].sheet;
  pictures[shown] = img.src;
  document.title = data.title;
  function fit(sheet) { return Math.min(window.innerWidth / sheet.width, window.innerHeight / sheet.height); }
  // Each stop is drawn in its view's projection: a stop in another one
  // swaps the picture, faded out and back in rather than flown across.
  function picture(stop) {
    if (stop.sheet === shown) return false;
    shown = stop.sheet;
    layer.style.transition = 'none';
    img.style.opacity = '0';
    img.src = pictures[shown];
    requestAnimationFrame(function () {
      layer.style.transition = '';
      img.style.opacity = '1';
    });
    return true;
  }
  // A saved view keeps the point of the sheet at the screen's centre, as a
  // fraction of the sheet, and its zoom over the sheet fitted to the screen.
  function show(stop) {
    picture(stop);
    var sheet = data.sheets[stop.sheet];
    var scale = fit(sheet) * stop.camera.zoom;
    var x = window.innerWidth / 2 - stop.camera.x * sheet.width * scale;
    var y = window.innerHeight / 2 - stop.camera.y * sheet.height * scale;
    layer.style.transform = 'translate(' + x + 'px,' + y + 'px) scale(' + scale + ')';
    document.getElementById('caption').textContent = stop.caption;
    document.getElementById('notes').textContent = stop.notes || '';
    document.getElementById('count').textContent = (index + 1) + ' / ' + data.stops.length;
  }
  function go(step) {
    index = (index + step + data.stops.length) % data.stops.length;
    show(data.stops[index]);
    if (playing) schedule();
  }
  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(function () { go(1); }, data.stops[index].seconds * 1000);
  }
  function toggle() {
    playing = !playing;
    document.getElementById('play').innerHTML = playing ? '&#10074;&#10074;' : '&#9658;';
    if (playing) schedule(); else clearTimeout(timer);
  }
  document.getElementById('prev').addEventListener('click', function () { go(-1); });
  document.getElementById('next').addEventListener('click', function () { go(1); });
  document.getElementById('play').addEventListener('click', toggle);
  document.getElementById('stage').addEventListener('click', function () { go(1); });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'ArrowRight' || event.key === 'PageDown' || event.key === ' ') { event.preventDefault(); go(1); }
    else if (event.key === 'ArrowLeft' || event.key === 'PageUp') { event.preventDefault(); go(-1); }
    else if (event.key === 'p' || event.key === 'P') toggle();
    else if (event.key === 'f' || event.key === 'F') {
      if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen();
    }
  });
  // A game controller: A or right shoulder forward, B or left shoulder back.
  var held = {};
  function poll() {
    var pads = navigator.getGamepads ? navigator.getGamepads() : [];
    for (var i = 0; i < pads.length; i++) {
      var pad = pads[i];
      if (!pad) continue;
      [[0, 1], [5, 1], [1, -1], [4, -1], [15, 1], [14, -1]].forEach(function (pair) {
        var pressed = pad.buttons[pair[0]] && pad.buttons[pair[0]].pressed;
        var key = i + ':' + pair[0];
        if (pressed && !held[key]) go(pair[1]);
        held[key] = pressed;
      });
    }
    requestAnimationFrame(poll);
  }
  window.addEventListener('gamepadconnected', function () { requestAnimationFrame(poll); }, { once: true });
  window.addEventListener('resize', function () { show(data.stops[index]); });
  layer.style.transition = 'none';
  show(data.stops[0]);
  requestAnimationFrame(function () { layer.style.transition = ''; });
}());
</script>
</body>
</html>
"""

"""The world map as one HTML file whose places can be clicked.

A game master wants to hand players a map they can open anywhere, pan, zoom
and click, without installing anything and without an internet connection.
This writes exactly that: a single self-contained page holding the saved
world sheet (embedded as a JPEG) and every positioned place the gazetteer
lists -- settlements, realms, ranges, rivers, lakes, seas, deserts, places of
power and continents -- as buttons over it. Clicking one shows its name, what
it is, the one-line summary the gazetteer gives it and its whole dossier, the
same sections the World panel shows, with its related places and neighbours
as links to their own pins.

The page has no external requests, no framework and no build step. Place data
is embedded as JSON and only ever written into the page with ``textContent``,
so a name cannot become markup. It lists what the gazetteer lists, story
material included; an author preparing a player copy should know that nothing
is hidden from it (a campaign's player handout, world/player_handout.py, is
the copy for players, and carries no dossiers at all).

The author's hotspots come too, pins and drawn areas alike, the World map's
and every regional map's. Clicking one opens what it names as far as a page
can: a Compendium article's own text, and a scene or a chapter as a reference to
look up in CartoVox, since neither can travel inside one file.
"""

from __future__ import annotations

import base64
import html
import io
import json
import math
import os
import re
from typing import Any, Dict, List, Tuple

from PIL import Image

from . import gazetteer as gz
from .inline_text import plain_text
from .region_share import FRAME_JS

#: Saved whole-world sheets a page can be built on, clean of caption bands so
#: that a place's longitude and latitude fall where the sheet draws them.
SOURCES = {
    "relief": ("Physical relief", "01_relief.png"),
    "biomes": ("Biomes", "02_biomes.png"),
}
#: Gazetteer kinds that are places on the map. Natural regions and biomes
#: are areas, hundreds of them; a pin at their centre would bury the rest.
KINDS = ("cities", "realms", "powers", "ranges", "rivers", "lakes", "deserts",
         "waters", "oceans", "continents")
#: Settlements split by the prefix of their id, so a page can open with the
#: towns hidden and still show every capital.
SETTLEMENT_GROUPS = (("C", "capital", "Capitals"), ("s", "seat", "Seats"),
                     ("t", "town", "Towns"))
GROUP_LABELS = {
    "hotspots": "Hotspots", "realms": "Realms", "powers": "Places of power", "ranges": "Mountain ranges",
    "rivers": "Rivers", "lakes": "Lakes", "deserts": "Deserts",
    "waters": "Seas and bays", "oceans": "Oceans", "continents": "Continents",
}
#: Groups shown when the page opens; the rest are one tick away.
OPEN_GROUPS = ("hotspots", "capital", "seat", "realms", "powers", "ranges", "oceans",
               "continents")
#: The widest sheet embedded. Wider buys little on a laptop screen and makes
#: a file too large to pass around.
MAX_WIDTH = 4096
JPEG_QUALITY = 85
#: The most the dossiers of one page may weigh, as UTF-8 JSON. Measured on
#: seed 991: every place's dossier comes to 1.9 MB at Sketch and 2.0 MB at
#: Quick (a town about 3.4 KB, a realm about 8 KB), so a normal world fits
#: whole; past this the rest of the places keep their summary alone.
DOSSIER_BUDGET = 4_000_000
#: One dossier's most. A realm with every section is well under it; the cap
#: is for a page an author has filled with imported notes.
MAX_DOSSIER_BYTES = 24_000
#: Who keeps a full entry first when the budget runs out: the places a reader
#: looks up before the hundreds of towns.
DOSSIER_ORDER = ("capital", "seat", "realms", "powers", "continents", "oceans",
                 "ranges", "waters", "rivers", "lakes", "deserts", "town")
#: Neighbours listed per place, nearest first.
MAX_NEIGHBOURS = 6


def _on_a_globe(world_dir: str) -> bool:
    """Whether the world's saved fields can draw its globe's sheet again."""
    from .planar_grid import sheet_of
    return (all(os.path.isfile(os.path.join(world_dir, name)) for name in ("world_data.npz", "world_config.json"))
            and sheet_of(world_dir) is None)


def _sheet(world_dir: str, source: str,
           max_width: int = MAX_WIDTH, *, transform=None) -> Tuple[Image.Image, str]:
    """The clean sheet, as sharp as this world can draw it up to ``max_width``."""
    if source not in SOURCES:
        raise ValueError(f"Choose a map for the page: {', '.join(SOURCES)}")
    from .data_sheets import ensure
    ensure(world_dir, SOURCES[source][1])
    stem, ext = os.path.splitext(SOURCES[source][1])
    folder = os.path.join(world_dir, "projection_sources")
    from .presentation import load_presentation
    redrawable = source in {"relief", "biomes"}
    follow_look = redrawable and "planet_palette" in load_presentation(world_dir)
    for scale in ("@4x", "@3x", "@2x", "@1x", ""):
        path = os.path.join(folder, f"{stem}{scale}{ext}")
        if os.path.isfile(path):
            break
    else:
        if not follow_look:
            raise FileNotFoundError(
                "This world has no clean copy of that map to build a page on. "
                "Redraw its maps from saved fields first.")
    if redrawable:
        from .upsample import _read_scaled_metadata, render_scaled_source, sharp_source
        records = _read_scaled_metadata(path).get("dependencies", []) if scale else []
        follow_look |= any("planet_palette" in record for record in records)
    if redrawable and _on_a_globe(world_dir):
        # Drawn as sharp as the page can use, whatever was saved before.
        try:
            path = sharp_source(world_dir, source, max_width)
        except (OSError, KeyError, ValueError):
            # Fields too old to draw: the copy saved with the world.
            if not os.path.isfile(path):
                raise
    elif follow_look:
        path = render_scaled_source(world_dir, source, int(scale[1]) if scale else 1)
    with Image.open(path) as image:
        image.load()
        sheet = image.convert("RGB")
    if transform is not None:
        sheet = transform(sheet)
    if sheet.width > max_width:
        sheet = sheet.resize((max_width, round(sheet.height * max_width / sheet.width)),
                             Image.Resampling.LANCZOS)
    return sheet, os.path.relpath(path, world_dir)


def places(world_dir: str) -> Tuple[str, List[Dict[str, Any]]]:
    """The world's name and every place with a position, ready for the page."""
    index = gz.build_gazetteer_index(world_dir)
    out: List[Dict[str, Any]] = []
    for entry in index.get("entries") or []:
        kind = entry.get("kind")
        if kind not in KINDS:
            continue
        try:
            lat, lon = float(entry.get("lat")), float(entry.get("lon"))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lat) and math.isfinite(lon)):
            continue
        group, label = kind, str(entry.get("kind_label") or kind)
        if kind == "cities":
            ident = str(entry.get("id") or "").split(":", 1)[-1]
            for prefix, key, _title in SETTLEMENT_GROUPS:
                if ident.startswith(prefix):
                    group = key
                    break
        out.append({"id": str(entry.get("id")), "name": str(entry.get("name") or ""),
                    "group": group, "label": label,
                    "summary": str(entry.get("subtitle") or ""),
                    "lat": round(lat, 4), "lon": round(lon, 4)})
    return str(index.get("world") or "World"), out


def _bytes(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def _dossier(dossier: Dict[str, Any], ids: set) -> Dict[str, Any]:
    """A dossier as the page carries it: short keys, words only, links in the page.

    ``s`` holds sections as ``t`` (title), ``f`` ([label, value] facts),
    ``p`` (paragraphs) and ``i`` ([title, text] items); ``r`` related places
    and ``n`` neighbours, as [id, words] where the id is a pin on the page.
    """
    words = gz._clean_markdown_links
    out: Dict[str, Any] = {}
    said = dossier.get("pronunciation") or {}
    if said.get("say"):
        out["say"] = str(said["say"])
        if said.get("gloss"):
            out["means"] = str(said["gloss"])
    sections: List[Dict[str, Any]] = []
    for section in dossier.get("sections") or []:
        row: Dict[str, Any] = {"t": str(section.get("title") or "")}
        facts = [[words(fact.get("label")), words(fact.get("value"))]
                 for fact in section.get("facts") or [] if isinstance(fact, dict)]
        paragraphs = [words(text) for text in section.get("paragraphs") or [] if text]
        items = [[words(item.get("title")), words(item.get("text") or "")] if isinstance(item, dict)
                 else [words(item), ""] for item in section.get("items") or [] if item]
        for key, value in (("f", facts), ("p", paragraphs), ("i", items)):
            if value:
                row[key] = value
        sections.append(row)
    out["s"] = sections
    related = [[row["id"], str(row.get("relation") or "related")]
               for row in dossier.get("related") or [] if row.get("id") in ids]
    if related:
        out["r"] = related
    near = []
    for row in dossier.get("neighbours") or []:
        if row.get("id") not in ids or len(near) >= MAX_NEIGHBOURS:
            continue
        distance = row.get("distance_km")
        reach = " ".join(bit for bit in (
            f"{distance:,.0f} km" if isinstance(distance, (int, float)) else "",
            str(row.get("bearing") or "")) if bit)
        near.append([row["id"], reach])
    if near:
        out["n"] = near
    # A dossier past its cap keeps its first sections, which are the place
    # itself, and says it was cut.
    while len(out["s"]) > 1 and _bytes(out) > MAX_DOSSIER_BYTES:
        out["s"].pop()
        out["cut"] = True
    return out


def dossiers(world_dir: str, rows: List[Dict[str, Any]],
             budget: int = DOSSIER_BUDGET) -> Dict[str, int]:
    """Give each place its dossier, most looked-up first, within ``budget`` bytes.

    One pinned reading of the world serves every dossier (gazetteer.bulk_world),
    which is what makes hundreds of them cost about a second rather than a
    minute. A dossier that cannot be built leaves its place with the summary.
    """
    ids = {row["id"] for row in rows}
    rank = {group: order for order, group in enumerate(DOSSIER_ORDER)}
    ordered = sorted((row for row in rows if row["group"] != "hotspots"),
                     key=lambda row: rank.get(row["group"], len(rank)))
    spent = kept = 0
    with gz.bulk_world(world_dir) as world:
        for row in ordered:
            if spent >= budget:
                break
            try:
                entry = _dossier(gz.build_gazetteer_entry(world_dir, row["id"], world=world), ids)
            except (KeyError, ValueError, TypeError, IndexError, OSError):
                continue
            size = _bytes(entry)
            if spent + size > budget:
                break
            row["dossier"] = entry
            spent += size
            kept += 1
    return {"dossiers": kept, "left_out": len(ordered) - kept, "bytes": spent}


#: The most of one article a page carries; a hotspot is a way in, not the Compendium.
MAX_ARTICLE_CHARS = 20_000
TARGET_LABELS = {"article": "Compendium article", "scene": "Scene", "chapter": "Manuscript chapter",
                 "attachment": "File", "view": "Scene viewpoint"}


def _article_text(world_dir: str, path: str) -> List[str]:
    """A Compendium page as plain paragraphs: no front matter, links as their words."""
    root = os.path.realpath(os.path.join(world_dir, "codex"))
    full = os.path.realpath(os.path.join(world_dir, path))
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        return []
    with open(full, encoding="utf-8", errors="replace") as handle:
        text = handle.read(MAX_ARTICLE_CHARS + 1)
    clipped = len(text) > MAX_ARTICLE_CHARS
    text = text[:MAX_ARTICLE_CHARS]
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        text = text[end + 4:] if end >= 0 else text
    text = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        lines = [re.sub(r"^\s*(#{1,6}\s+|[-*+]\s+|>\s?)", "", line) for line in block.splitlines()]
        words = " ".join(line.strip() for line in lines if line.strip())
        words = plain_text(words).strip()
        if words:
            paragraphs.append(words)
    if clipped:
        paragraphs.append("… (the article continues in the Compendium)")
    return paragraphs


def hotspots(world_dir: str) -> List[Dict[str, Any]]:
    """The author's hotspots as places, each saying what it opens."""
    from .world_hotspots import describe, read_file, regional_maps
    try:
        pins = describe(world_dir, read_file(world_dir), choices=False)["pins"]
    except (OSError, ValueError, KeyError):
        return []
    maps = regional_maps(world_dir) if any(pin.get("map") for pin in pins) else {}
    rows = []
    for pin in pins:
        target = pin["target"]
        opens: Dict[str, Any] = {"kind": target["kind"], "label": TARGET_LABELS[target["kind"]],
                                 "title": str(target.get("title") or target.get("name") or "")}
        if not pin.get("available"):
            opens["gone"] = True
        elif target["kind"] == "article":
            opens["text"] = _article_text(world_dir, target["path"])
        else:
            opens["reference"] = (f"Open the scene “{opens['title']}” in CartoVox's Scene Studio."
                                  if target["kind"] == "scene" else
                                  f"Open the view “{opens['title']}” of the scene “{target['scene']['name']}” "
                                  "in CartoVox's Scene Studio." if target["kind"] == "view" else
                                  f"Open the file “{opens['title']}” kept with the Compendium."
                                  if target["kind"] == "attachment" else
                                  f"Read “{opens['title']}” in the Write workspace.")
        where = maps.get(pin.get("map") or "")
        row = {"id": f"hotspot:{pin['id']}", "name": pin["label"], "group": "hotspots",
               "label": "Hotspot area" if pin.get("area") else "Hotspot",
               "summary": pin.get("note") or (f"On the regional map {where}." if where else ""),
               "lat": round(float(pin["lat"]), 4), "lon": round(float(pin["lon"]), 4),
               "opens": opens}
        if pin.get("area"):
            row["area"] = pin["area"]
        rows.append(row)
    return rows


def _groups(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    titles = {key: title for _p, key, title in SETTLEMENT_GROUPS}
    titles.update(GROUP_LABELS)
    order = (["hotspots"] + [key for _p, key, _t in SETTLEMENT_GROUPS]
             + [key for key in GROUP_LABELS if key != "hotspots"])
    counts: Dict[str, int] = {}
    for row in rows:
        counts[row["group"]] = counts.get(row["group"], 0) + 1
    return [{"id": key, "title": titles[key], "count": counts[key],
             "open": key in OPEN_GROUPS} for key in order if counts.get(key)]


#: The script's last lines, and what a page that opens on part of its sheet
#: (``data["start"]``, pixels: left, top, right, bottom) says instead.
_OPEN_JS = "  filter(); fit();\n}());"
_START_JS = """  function start() {
    var b = data.start, k = Math.min(stage.clientWidth / (b[2] - b[0]), stage.clientHeight / (b[3] - b[1]), 2);
    view = { k: k, x: (stage.clientWidth - (b[0] + b[2]) * k) / 2, y: (stage.clientHeight - (b[1] + b[3]) * k) / 2 };
    apply();
  }
  window.removeEventListener('resize', fit); window.addEventListener('resize', start);
  filter(); start();
}());"""


def render_page(title: str, sheet: Image.Image, data: Dict[str, Any], overlay: str = "") -> str:
    """The page for a sheet and its places; ``overlay`` is SVG drawn over the sheet."""
    stream = io.BytesIO()
    sheet.save(stream, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    image = "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode("ascii")
    # JSON inside a <script> element ends at the first "</"; escape it so a
    # place called "</script>" stays a name.
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    template = TEMPLATE.replace(_OPEN_JS, _START_JS) if data.get("start") else TEMPLATE
    return (template.replace("{{TITLE}}", html.escape(title))
            .replace("{{FRAME_JS}}", FRAME_JS)
            .replace("{{IMAGE}}", image).replace("{{OVERLAY}}", overlay)
            .replace("{{DATA}}", payload))


def _region_places(world_dir: str, rows: List[Dict[str, Any]], home: Any) -> List[Dict[str, Any]]:
    """A region world's places: its own capital, towns and castles, and of the
    planet's rivers, ranges and other features those that lie in it."""
    from .region_share import GROUPS, own_places
    own = [{"id": f"regionplaces:{row['id']}", "name": row["name"], "group": GROUPS[row["class"]],
            "label": {"capital": "Capital", "city": "City", "castle": "Castle"}.get(row["class"], "Town"),
            "summary": f"{row['population']:,} people" if row["population"] else "",
            "lat": round(row["lat"], 4), "lon": round(row["lon"], 4)} for row in own_places(world_dir)]
    return own + [row for row in rows if row["group"] not in ("capital", "seat", "town", "realms", "cities")
                  and home.holds(row["lon"], row["lat"])]


def build(world_dir: str, source: str = "relief") -> Dict[str, Any]:
    """The page, and what went into it."""
    from .region_share import home_map
    home = home_map(world_dir)
    if home is not None:
        if source not in SOURCES:
            raise ValueError(f"Choose a map for the page: {', '.join(SOURCES)}")
        sheet, relative = home.picture(source, MAX_WIDTH, home.marks()), f"regions/{home.rid}"
    else:
        sheet, relative = _sheet(world_dir, source)
    world, rows = places(world_dir)
    spots = hotspots(world_dir)
    if home is not None:
        rows = _region_places(world_dir, rows, home)
        spots = [row for row in spots if home.holds(row["lon"], row["lat"])]
    rows = spots + rows
    carried = dossiers(world_dir, rows)
    data = {"world": world, "map": SOURCES[source][0], "places": rows,
            "groups": _groups(rows), "width": sheet.width, "height": sheet.height,
            "dossiers_left_out": carried["left_out"],
            **({"frame": home.record()} if home is not None else {})}
    page = render_page(f"{world} — interactive map", sheet, data)
    return {"html": page, "places": len(rows), "hotspots": len(spots), "source": relative,
            "size": [sheet.width, sheet.height], "bytes": len(page.encode("utf-8")),
            "world": world, "dossiers": carried["dossiers"],
            "dossiers_left_out": carried["left_out"], "dossier_bytes": carried["bytes"]}


TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="CartoVox">
<title>{{TITLE}}</title>
<style>
  :root { color-scheme: light dark; --ink: #1f2328; --paper: #f4efe4; --line: #c9bfa9; --accent: #a4412e; }
  @media (prefers-color-scheme: dark) { :root { --ink: #e8e3d8; --paper: #1d1f22; --line: #3d4046; --accent: #e07a5f; } }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; font: 14px/1.45 system-ui, sans-serif; color: var(--ink); background: var(--paper); }
  body { display: grid; grid-template-columns: minmax(0, 1fr) 300px; grid-template-rows: 100%; }
  #stage { position: relative; overflow: hidden; cursor: grab; background: #0d2231; touch-action: none; }
  #stage.dragging { cursor: grabbing; }
  #layer { position: absolute; left: 0; top: 0; transform-origin: 0 0; }
  #layer img { display: block; user-select: none; -webkit-user-drag: none; }
  #layer svg { position: absolute; left: 0; top: 0; pointer-events: none; }
  .track { fill: none; stroke-width: 3; stroke-linecap: round; stroke-linejoin: round; stroke-dasharray: 8 5; }
  .region { fill: #ffd16622; stroke: #ffd166; stroke-width: 2; }
  /* A pin keeps its size on screen however far the map is zoomed: it is
     sized by --pin (one over the zoom), not shrunk with a transform, because
     a browser stops hit-testing a pin scaled down past about a tenth. Its
     ring is an inset shadow for the same reason: a border rounds up to a
     whole pixel and would swell the pin. */
  .pin { --size: 12px; --ring: 2px; position: absolute; padding: 0; border: 0;
         width: calc(var(--size) * var(--pin, 1)); height: calc(var(--size) * var(--pin, 1));
         margin: calc(var(--size) * var(--pin, 1) / -2) 0 0 calc(var(--size) * var(--pin, 1) / -2);
         box-shadow: inset 0 0 0 calc(var(--ring) * var(--pin, 1)) var(--ring-colour, #fff);
         border-radius: 50%; background: var(--accent); cursor: pointer; }
  .pin[data-group="town"] { --size: 8px; --ring: 1px; }
  .pin[data-group="capital"] { background: #7a1f12; --size: 14px; }
  .pin:not([data-group="capital"]):not([data-group="seat"]):not([data-group="town"]) { background: #2b5f75; border-radius: calc(2px * var(--pin, 1)); }
  .pin { z-index: 1; } .pin[data-group="town"] { z-index: 0; }
  .pin[data-group="seat"] { z-index: 2; } .pin[data-group="capital"] { z-index: 3; }
  #layer .pin[data-group="hotspots"] { background: #f2c14e; --ring-colour: #3a2a05; border-radius: calc(2px * var(--pin, 1)); transform: rotate(45deg); z-index: 3; }
  #areas { position: absolute; left: 0; top: 0; overflow: visible; }
  #areas polygon { fill: #f2c14e33; stroke: #f2c14e; stroke-width: calc(2px * var(--pin, 1)); cursor: pointer; pointer-events: visiblePainted; }
  #areas polygon.chosen { fill: #f2c14e66; }
  #areas polygon.hidden { display: none; }
  .opens { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--line); max-height: 45vh; overflow: auto; }
  .opens h3 { margin: 0 0 4px; font-size: .95rem; }
  .opens p { opacity: 1; font-size: .85rem; }
  .dossier details { margin-top: 6px; }
  .dossier summary { cursor: pointer; font-weight: 600; font-size: .9rem; }
  .dossier dl { display: grid; grid-template-columns: minmax(0, 38%) minmax(0, 1fr); gap: 2px 8px; margin: 4px 0 0; font-size: .82rem; }
  .dossier dt { opacity: .75; } .dossier dd { margin: 0; }
  .dossier ul { margin: 4px 0 0; padding-left: 18px; font-size: .82rem; }
  .dossier p { opacity: 1; font-size: .82rem; }
  .dossier .link { padding: 0; font: inherit; color: var(--accent); background: none; border: 0; text-decoration: underline; cursor: pointer; }
  .pin.hidden { display: none; }
  .pin.match, .pin:focus-visible, .pin.chosen {
    outline: 0; box-shadow: inset 0 0 0 calc(var(--ring) * var(--pin, 1)) var(--ring-colour, #fff),
                            0 0 0 calc(3px * var(--pin, 1)) #ffd166; }
  .pin:focus-visible, .pin.chosen { z-index: 4; }
  aside { display: flex; flex-direction: column; min-height: 0; border-left: 1px solid var(--line); }
  header, #detail, #filters { padding: 12px 14px; border-bottom: 1px solid var(--line); }
  #detail { flex: 0 1 auto; min-height: 0; max-height: 60%; overflow: auto; }
  h1 { margin: 0; font-size: 1.1rem; }
  header p, #detail p, footer { margin: 4px 0 0; font-size: .8rem; opacity: .8; }
  #detail h2 { margin: 0; font-size: 1.05rem; }
  #filters label { display: flex; gap: 6px; align-items: center; font-size: .85rem; }
  input[type=search] { width: 100%; padding: 6px 8px; font: inherit; color: inherit; background: transparent; border: 1px solid var(--line); }
  #list { flex: 1; min-height: 0; overflow: auto; margin: 0; padding: 6px 0; list-style: none; }
  #list button { display: block; width: 100%; padding: 4px 14px; text-align: left; font: inherit; color: inherit;
                 background: none; border: 0; cursor: pointer; }
  #list button:hover, #list button:focus-visible { background: rgba(127,127,127,.15); }
  #list small { opacity: .7; }
  .zoom { position: absolute; right: 10px; top: 10px; display: grid; gap: 4px; }
  .zoom button { width: 32px; height: 32px; font: 600 18px/1 system-ui; color: #1f2328; background: #fffc; border: 1px solid #0004; cursor: pointer; }
  footer { padding: 8px 14px; border-top: 1px solid var(--line); }
  #board, #battles { flex: 0 1 auto; min-height: 0; max-height: 40%; overflow: auto; padding: 12px 14px; border-bottom: 1px solid var(--line); }
  #board summary, #battles summary { cursor: pointer; font-weight: 600; }
  #board h3, #battles h3 { margin: 10px 0 0; font-size: .95rem; }
  #board small { opacity: .75; }
  #board p, #battles p { margin: 4px 0 0; font-size: .85rem; white-space: pre-wrap; overflow-wrap: anywhere; }
  @media (max-width: 720px) { body { grid-template-columns: 1fr; grid-template-rows: 60% 40%; } aside { border-left: 0; border-top: 1px solid var(--line); } }
</style>
</head>
<body>
<main id="stage" aria-label="Map. Drag to pan, scroll or use the buttons to zoom.">
  <div id="layer"><img id="sheet" alt="" src="{{IMAGE}}">{{OVERLAY}}<svg id="areas" aria-hidden="true"></svg></div>
  <div class="zoom"><button type="button" id="zoom-in" aria-label="Zoom in">+</button><button type="button" id="zoom-out" aria-label="Zoom out">−</button><button type="button" id="zoom-fit" aria-label="Fit the map">⤢</button></div>
</main>
<aside>
  <header><h1 id="title"></h1><p id="subtitle"></p></header>
  <section id="detail" aria-live="polite"><h2>Click a place</h2><p>Every pin on the map is a named place. Pick one, or search below.</p></section>
  <details id="board" hidden><summary>Campaign board</summary></details>
  <details id="battles" hidden><summary>Battles</summary></details>
  <section id="filters"><input type="search" id="search" placeholder="Search places" aria-label="Search places"><div id="groups"></div></section>
  <ul id="list"></ul>
  <footer>Made with CartoVox. Positions are this world's own latitude and longitude.</footer>
</aside>
<script id="places" type="application/json">{{DATA}}</script>
<script>
(function () {
  'use strict';
  var data = JSON.parse(document.getElementById('places').textContent);
  var stage = document.getElementById('stage'), layer = document.getElementById('layer');
  var sheet = document.getElementById('sheet'), list = document.getElementById('list');
  var detail = document.getElementById('detail'), search = document.getElementById('search');
  var view = { x: 0, y: 0, k: 1 }, pins = [], shown = {}, chosen = null, byId = {};
  document.getElementById('title').textContent = data.world;
  document.getElementById('subtitle').textContent = data.subtitle || (data.map + ' · ' + data.places.length + ' places');
  if (data.intro) detail.querySelector('p').textContent = data.intro;
  // A player handout's campaign-board cards: written as text, never markup.
  if (data.board && data.board.length) {
    var board = document.getElementById('board');
    data.board.forEach(function (card) {
      var item = document.createElement('article'), heading = document.createElement('h3');
      var meta = document.createElement('small'), body = document.createElement('p');
      heading.textContent = card.title;
      meta.textContent = [card.lane, card.kind, card.date].filter(Boolean).join(' · ');
      body.textContent = card.body || '';
      item.appendChild(heading); item.appendChild(meta);
      if (card.body) item.appendChild(body);
      board.appendChild(item);
    });
    board.hidden = false;
  }
  // Battles shown to players: their summaries only, written as text.
  if (data.battles && data.battles.length) {
    var battles = document.getElementById('battles');
    data.battles.forEach(function (battle) {
      var item = document.createElement('article'), heading = document.createElement('h3');
      var body = document.createElement('p');
      heading.textContent = battle.title;
      body.textContent = battle.summary || '';
      item.appendChild(heading); item.appendChild(body);
      battles.appendChild(item);
    });
    battles.hidden = false;
  }
  sheet.width = data.width; sheet.height = data.height;
  function place(p) {
    var at = cvxAt(p.lon, p.lat, data.frame);
    return { x: at[0] * data.width, y: at[1] * data.height };
  }
{{FRAME_JS}}
  function apply() {
    layer.style.transform = 'translate(' + view.x + 'px,' + view.y + 'px) scale(' + view.k + ')';
    layer.style.setProperty('--pin', String(1 / view.k));
  }
  function fit() {
    var k = Math.min(stage.clientWidth / data.width, stage.clientHeight / data.height);
    view = { k: k, x: (stage.clientWidth - data.width * k) / 2, y: (stage.clientHeight - data.height * k) / 2 };
    apply();
  }
  function zoom(factor, cx, cy) {
    var k = Math.max(0.05, Math.min(16, view.k * factor));
    cx = cx === undefined ? stage.clientWidth / 2 : cx; cy = cy === undefined ? stage.clientHeight / 2 : cy;
    view.x = cx - (cx - view.x) * (k / view.k); view.y = cy - (cy - view.y) * (k / view.k); view.k = k; apply();
  }
  function centre(p) {
    var at = place(p), k = Math.max(view.k, Math.min(4, 2 * stage.clientWidth / data.width * 4));
    view = { k: k, x: stage.clientWidth / 2 - at.x * k, y: stage.clientHeight / 2 - at.y * k }; apply();
  }
  function show(p, pin) {
    if (chosen) chosen.classList.remove('chosen');
    Array.prototype.forEach.call(areas.querySelectorAll('.chosen'), function (s) { s.classList.remove('chosen'); });
    chosen = pin; if (pin) pin.classList.add('chosen');
    var row = pins.filter(function (r) { return r.place === p; })[0];
    if (row && row.shape) row.shape.classList.add('chosen');
    detail.textContent = '';
    var h = document.createElement('h2'); h.textContent = p.name;
    var kind = document.createElement('p'); kind.textContent = p.label;
    var about = document.createElement('p'); about.textContent = p.summary;
    var where = document.createElement('p');
    where.textContent = Math.abs(p.lat).toFixed(1) + '°' + (p.lat < 0 ? 'S' : 'N') + ' ' +
      Math.abs(p.lon).toFixed(1) + '°' + (p.lon < 0 ? 'W' : 'E');
    detail.append(h, kind); if (p.summary) detail.append(about); detail.append(where);
    if (p.opens) detail.append(opened(p.opens));
    if (p.dossier) detail.append(dossier(p.dossier));
    else if (data.dossiers_left_out && p.group !== 'hotspots') {
      var short = document.createElement('p');
      short.textContent = 'Its full entry was left out to keep this file small; CartoVox has it.';
      detail.append(short);
    }
    detail.scrollTop = 0;
  }
  function para(text, tag) {
    var node = document.createElement(tag || 'p'); node.textContent = text; return node;
  }
  // Another pin on the page, as a link that goes to it.
  function link(id, words) {
    var row = byId[id], item = document.createElement('li');
    if (!row) return null;
    var go = document.createElement('button');
    go.type = 'button'; go.className = 'link'; go.textContent = row.place.name;
    go.addEventListener('click', function () { centre(row.place); show(row.place, row.pin); });
    item.append(go); if (words) item.append(document.createTextNode(' \u2014 ' + words));
    return item;
  }
  // The place's whole dossier: the World panel's sections, folded after the first two.
  function dossier(d) {
    var box = document.createElement('div'); box.className = 'dossier';
    if (d.say) box.append(para('Said ' + d.say + (d.means ? ' \u2014 \u201c' + d.means + '\u201d' : '')));
    function fold(title, open) {
      var part = document.createElement('details'), head = document.createElement('summary');
      head.textContent = title; part.append(head); part.open = open; box.append(part); return part;
    }
    (d.s || []).forEach(function (s, n) {
      var part = fold(s.t, n < 2);
      if (s.f) {
        var dl = document.createElement('dl');
        s.f.forEach(function (f) { dl.append(para(f[0], 'dt'), para(f[1], 'dd')); });
        part.append(dl);
      }
      (s.p || []).forEach(function (text) { part.append(para(text)); });
      if (s.i) {
        var ul = document.createElement('ul');
        s.i.forEach(function (i) { ul.append(para(i[1] ? i[0] + ' \u2014 ' + i[1] : i[0], 'li')); });
        part.append(ul);
      }
    });
    [['r', 'Related'], ['n', 'Neighbours']].forEach(function (pair) {
      var rows = (d[pair[0]] || []).map(function (r) { return link(r[0], r[1]); }).filter(Boolean);
      if (!rows.length) return;
      var ul = document.createElement('ul'); rows.forEach(function (li) { ul.append(li); });
      fold(pair[1], true).append(ul);
    });
    if (d.cut) box.append(para('The rest of this entry is in CartoVox.'));
    return box;
  }
  // What a hotspot opens: an article's own words, or a scene or chapter by name.
  function opened(o) {
    var box = document.createElement('div'), head = document.createElement('h3');
    box.className = 'opens'; head.textContent = o.label + ': ' + o.title; box.append(head);
    var lines = o.gone ? ['This hotspot\u2019s destination is no longer in the world.']
      : (o.text && o.text.length ? o.text : [o.reference || '']);
    lines.forEach(function (line) {
      if (!line) return;
      var para = document.createElement('p'); para.textContent = line; box.append(para);
    });
    return box;
  }
  data.groups.forEach(function (g) {
    shown[g.id] = g.open;
    var label = document.createElement('label'), box = document.createElement('input');
    box.type = 'checkbox'; box.checked = g.open;
    box.addEventListener('change', function () { shown[g.id] = box.checked; filter(); });
    label.append(box, document.createTextNode(g.title + ' (' + g.count + ')'));
    document.getElementById('groups').append(label);
  });
  var areas = document.getElementById('areas'), SVG = 'http://www.w3.org/2000/svg';
  areas.setAttribute('width', data.width); areas.setAttribute('height', data.height);
  areas.setAttribute('viewBox', '0 0 ' + data.width + ' ' + data.height);
  data.places.forEach(function (p) {
    var at = place(p), pin = document.createElement('button'), shape = null;
    if (p.area) {
      shape = document.createElementNS(SVG, 'polygon');
      shape.setAttribute('points', p.area.map(function (q) {
        var xy = place({ lon: q[0], lat: q[1] }); return xy.x.toFixed(1) + ',' + xy.y.toFixed(1);
      }).join(' '));
      shape.dataset.group = p.group;
      var tip = document.createElementNS(SVG, 'title'); tip.textContent = p.name; shape.append(tip);
      shape.addEventListener('click', function (event) { event.stopPropagation(); show(p, pin); });
      areas.append(shape);
    }
    pin.type = 'button'; pin.className = 'pin'; pin.dataset.group = p.group;
    pin.style.left = at.x + 'px'; pin.style.top = at.y + 'px';
    pin.setAttribute('aria-label', p.name + ', ' + p.label); pin.title = p.name;
    pin.addEventListener('click', function (event) { event.stopPropagation(); show(p, pin); });
    layer.append(pin);
    var item = document.createElement('li'), button = document.createElement('button');
    var small = document.createElement('small');
    button.type = 'button'; button.append(document.createTextNode(p.name + ' '));
    small.textContent = p.label; button.append(small);
    button.addEventListener('click', function () { centre(p); show(p, pin); });
    item.append(button); list.append(item);
    pins.push({ place: p, pin: pin, item: item, shape: shape });
    byId[p.id] = pins[pins.length - 1];
  });
  function filter() {
    var q = search.value.trim().toLowerCase();
    pins.forEach(function (row) {
      var hit = !q || row.place.name.toLowerCase().indexOf(q) >= 0;
      var visible = hit && (shown[row.place.group] || (q && hit));
      row.pin.classList.toggle('hidden', !visible);
      if (row.shape) row.shape.classList.toggle('hidden', !visible);
      row.pin.classList.toggle('match', Boolean(q) && hit);
      row.item.hidden = !visible;
    });
  }
  search.addEventListener('input', filter);
  var drag = null;
  stage.addEventListener('pointerdown', function (e) {
    if (e.target.closest('.pin, .zoom, #areas polygon')) return;
    drag = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y };
    stage.setPointerCapture(e.pointerId); stage.classList.add('dragging');
  });
  stage.addEventListener('pointermove', function (e) {
    if (!drag) return; view.x = drag.vx + e.clientX - drag.x; view.y = drag.vy + e.clientY - drag.y; apply();
  });
  stage.addEventListener('pointerup', function () { drag = null; stage.classList.remove('dragging'); });
  stage.addEventListener('wheel', function (e) {
    e.preventDefault(); var box = stage.getBoundingClientRect();
    zoom(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX - box.left, e.clientY - box.top);
  }, { passive: false });
  document.getElementById('zoom-in').addEventListener('click', function () { zoom(1.4); });
  document.getElementById('zoom-out').addEventListener('click', function () { zoom(1 / 1.4); });
  document.getElementById('zoom-fit').addEventListener('click', fit);
  window.addEventListener('resize', fit);
  filter(); fit();
}());
</script>
</body>
</html>
"""

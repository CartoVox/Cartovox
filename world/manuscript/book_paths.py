"""Paths through the book: where each character goes, chapter by chapter.

A scene's place (its Place in the Plan tab) and the people in it (its
point of view and its listed characters) are all the book says about who
is where. Read in story order, they give each character a path: one stop
per run of scenes in one place, numbered by chapter, a flashback marked as
such (it is told here but happened before). Every located scene also adds
to a heat of where the book happens.

The result draws as a figure saved beside the chapter figures
(world/manuscript/chapter_figures.py, whose code this leaves alone) and
feeds the World panel's animated replay. Nothing in the book is changed.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional, Sequence

from ..glyph_fallback import ScriptDraw
from .. import gazetteer as gz
from .base import ManuscriptError
from .chapter_figures import _font, _save
from .scene_map import SHEETS, figure_slug
from .storage import _book_dir, _load_manifest, _read_text

#: One colour per character, in the order they are drawn.
COLOURS = ("#7a2620", "#2f5d7c", "#5b7a2a", "#8a5a14", "#5c3b78", "#1f6f68", "#a0442c", "#3d4a5c")

#: How many characters a figure shows unless asked.
DEFAULT_PEOPLE = 4


def _people(scene: Dict[str, Any]) -> List[str]:
    names = [str(scene.get("pov") or "").strip()] + [str(name).strip() for name in scene.get("characters") or []]
    return [name for name in dict.fromkeys(names) if name]


def _scenes(world_dir: str, book: Any):
    """The book's scenes in story order, each with its chapter."""
    from .scenes import scene_rows
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    for number, chapter in enumerate(manifest.get("chapters") or [], 1):
        try:
            text = _read_text(os.path.join(book_dir, chapter["file"] + ".md"))
        except OSError:
            text = ""
        for scene in scene_rows(text, chapter.get("scenes")):
            yield number, chapter, scene


def book_paths(world_dir: str, book: Any, characters: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Each chosen character's stops in story order, and where the book happens."""
    by_id = {entry["id"]: entry for entry in gz.build_gazetteer_index(world_dir)["entries"]}
    located = []
    for number, chapter, scene in _scenes(world_dir, book):
        entry = by_id.get(str(scene.get("location_id") or ""))
        if entry is None or entry.get("lat") is None or entry.get("lon") is None:
            continue
        located.append({"order": len(located), "chapter": number,
                        "chapter_title": chapter.get("title") or chapter["file"], "scene": scene.get("id"), "title": scene.get("title") or "",
                        "place": entry["id"], "name": entry["name"],
                        "lat": float(entry["lat"]), "lon": float(entry["lon"]),
                        "day": scene.get("day"), "flashback": scene.get("chronology") == "flashback",
                        "people": _people(scene)})
    counts: Dict[str, int] = {}
    for row in located:
        for name in row["people"]:
            counts[name] = counts.get(name, 0) + 1
    available = sorted(counts, key=lambda name: (-counts[name], name))
    chosen = [name for name in (characters or []) if name in counts] or available[:DEFAULT_PEOPLE]
    paths = []
    for index, name in enumerate(chosen):
        stops: List[Dict[str, Any]] = []
        for row in located:
            if name not in row["people"]:
                continue
            last = stops[-1] if stops else None
            if last and last["place"] == row["place"] and last["flashback"] == row["flashback"]:
                last["scenes"] += 1
                last["chapters"] = sorted(set(last["chapters"]) | {row["chapter"]})
                continue
            stops.append({key: row[key] for key in ("order", "place", "name", "lat", "lon", "day", "flashback",
                                                     "chapter", "chapter_title", "scene", "title")}
                         | {"scenes": 1, "chapters": [row["chapter"]]})
        paths.append({"name": name, "colour": COLOURS[index % len(COLOURS)], "scenes": counts[name],
                      "stops": stops})
    places: Dict[str, Dict[str, Any]] = {}
    for row in located:
        place = places.setdefault(row["place"], {"id": row["place"], "name": row["name"],
                                                 "lat": row["lat"], "lon": row["lon"], "scenes": 0})
        place["scenes"] += 1
    return {
        "book": str(book),
        "characters": [{"name": name, "scenes": counts[name]} for name in available],
        "paths": paths,
        "places": sorted(places.values(), key=lambda row: -row["scenes"]),
        "located_scenes": len(located),
    }


def _frame(points):
    """A lat/lon box around the points with a margin, between 2:1 and 1:2."""
    lats = [lat for lat, _lon in points]
    lons = [lon for _lat, lon in points]
    if max(lons) - min(lons) > 180.0:
        return 90.0, -90.0, -180.0, 180.0
    margin_lat = max(3.0, (max(lats) - min(lats)) * 0.2)
    margin_lon = max(3.0, (max(lons) - min(lons)) * 0.2)
    north, south = max(lats) + margin_lat, min(lats) - margin_lat
    west, east = min(lons) - margin_lon, max(lons) + margin_lon
    middle = math.cos(math.radians((north + south) / 2.0))
    ground_width = (east - west) * middle
    if ground_width > 2.0 * (north - south):
        grow = (ground_width / 2.0 - (north - south)) / 2.0
        north, south = north + grow, south - grow
    elif (north - south) > 2.0 * ground_width:
        grow = ((north - south) / 2.0 - ground_width) / 2.0 / max(0.2, middle)
        west, east = west - grow, east + grow
    return min(90.0, north), max(-90.0, south), max(-180.0, west), min(180.0, east)


def draw_figure(world_dir: str, book: Any, characters: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """The paths on a crop of the relief sheet, saved as an embeddable figure."""
    from PIL import Image, ImageDraw
    result = book_paths(world_dir, book, characters)
    stops = [stop for path in result["paths"] for stop in path["stops"]]
    if not stops:
        raise ManuscriptError("No chosen character has a scene with a Place yet: set each scene's Place "
                              "and its point of view or characters in the Plan tab first.")
    root = os.path.realpath(world_dir)
    source = next((os.path.join(root, name) for name in SHEETS if os.path.isfile(os.path.join(root, name))), None)
    if source is None:
        raise ManuscriptError("This world has no relief sheet to draw on")
    north, south, west, east = _frame([(stop["lat"], stop["lon"]) for stop in stops])
    with Image.open(source) as sheet:
        sheet = sheet.convert("RGB")
        width, height = sheet.size
        box = (int((west + 180.0) / 360.0 * width), int((90.0 - north) / 180.0 * height),
               int(math.ceil((east + 180.0) / 360.0 * width)), int(math.ceil((90.0 - south) / 180.0 * height)))
        crop = sheet.crop(box)
    scale = max(1.0, 1400.0 / max(crop.size))
    crop = crop.resize((int(crop.size[0] * scale), int(crop.size[1] * scale)), Image.LANCZOS)
    draw = ScriptDraw(ImageDraw.Draw(crop, "RGBA"))

    def xy(row):
        return (((row["lon"] + 180.0) / 360.0 * width - box[0]) * scale,
                ((90.0 - row["lat"]) / 180.0 * height - box[1]) * scale)

    # Where the book happens: a soft round per place, larger for more scenes.
    most = max((place["scenes"] for place in result["places"]), default=1)
    for place in result["places"]:
        x, y = xy(place)
        r = 10 + 34 * math.sqrt(place["scenes"] / most)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(255, 220, 120, 70))
    font = _font(max(13, int(min(crop.size) / 48)))
    for lane, path in enumerate(result["paths"]):
        colour = tuple(int(path["colour"][i:i + 2], 16) for i in (1, 3, 5))
        # Each character a little aside from the others, so shared roads show every path.
        offset = (lane - (len(result["paths"]) - 1) / 2.0) * 4.0
        points = [(x + offset, y + offset) for x, y in (xy(stop) for stop in path["stops"])]
        for (a, stop_a), (b, stop_b) in zip(zip(points, path["stops"]), zip(points[1:], path["stops"][1:])):
            if stop_b["flashback"] or stop_a["flashback"]:
                _dashed(draw, a, b, colour + (230,))
            else:
                draw.line((a, b), fill=(255, 255, 255, 200), width=6)
                draw.line((a, b), fill=colour + (255,), width=3)
        for (x, y), stop in zip(points, path["stops"]):
            r = 7
            fill = (255, 255, 255, 255) if stop["flashback"] else colour + (255,)
            draw.ellipse((x - r, y - r, x + r, y + r), fill=fill, outline=colour + (255,), width=2)
            draw.text((x + r + 2, y - r - 2), str(stop["chapters"][0]), font=font, fill=colour + (255,),
                      anchor="ls", stroke_width=2, stroke_fill=(255, 255, 255))
    # The key: each character's colour and name.
    y = 12
    for path in result["paths"]:
        colour = tuple(int(path["colour"][i:i + 2], 16) for i in (1, 3, 5))
        draw.rectangle((12, y, 34, y + 14), fill=colour + (255,))
        draw.text((40, y + 7), path["name"], font=font, fill=(20, 20, 20), anchor="lm",
                  stroke_width=3, stroke_fill=(255, 255, 255))
        y += 22
    saved = _save(world_dir, crop, f"paths-{figure_slug(book, 'book')}.png")
    names = ", ".join(path["name"] for path in result["paths"])
    return {**saved, "caption": f"Paths through the book: {names}. Numbers are chapters; hollow rounds and "
                                f"dashed legs are flashbacks.", "characters": len(result["paths"])}


def _dashed(draw, a, b, fill, dash=9.0):
    length = math.hypot(b[0] - a[0], b[1] - a[1])
    if length <= 0:
        return
    steps = int(length // dash)
    for index in range(0, steps, 2):
        t0, t1 = index * dash / length, min(1.0, (index + 1) * dash / length)
        draw.line(((a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                   (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)), fill=fill, width=3)

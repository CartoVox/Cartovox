"""Figures drawn for a whole chapter: its journey, its days on the year, its weather.

All three read only what the chapter already says -- each scene's place and day in
the manuscript -- and the saved world. They are saved beside the scene map
crops under ``renders/manuscript/figures/`` and embedded like any figure, so
the chapter file keeps only a link and the image can be redrawn at will.
"""

from __future__ import annotations

import math
import os
import re
from typing import Any, Dict, List

from ..glyph_fallback import ScriptDraw
from .. import gazetteer as gz
from .base import ManuscriptError
from .scene_map import FIGURES_DIR, SHEETS
from .storage import _book_dir, _find_chapter, _inside, _load_manifest, _read_text

KINDS = ("journey", "calendar", "weather")


def _slug(value: Any) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", str(value or "")).strip("-").lower() or "chapter"


def _chapter_scenes(world_dir: str, book: Any, chapter: Any):
    from .scenes import scene_rows
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    try:
        text = _read_text(os.path.join(book_dir, row["file"] + ".md"))
    except OSError:
        text = ""
    return row, scene_rows(text, row.get("scenes"))


def _save(world_dir: str, image, name: str) -> Dict[str, Any]:
    root = os.path.realpath(world_dir)
    folder = os.path.join(root, FIGURES_DIR)
    os.makedirs(folder, exist_ok=True)
    target = os.path.realpath(os.path.join(folder, name))
    if not _inside(root, target):
        raise ManuscriptError("Figure path is outside the world")
    image.save(target)
    return {"path": f"{FIGURES_DIR.replace(os.sep, '/')}/{name}", "size": list(image.size)}


def _font(size: int):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow 10.0
        return ImageFont.load_default()


def journey_figure(world_dir: str, book: Any, chapter: Any) -> Dict[str, Any]:
    """The chapter's places joined in scene order on a crop of the relief sheet."""
    from PIL import Image, ImageDraw
    row, scenes = _chapter_scenes(world_dir, book, chapter)
    by_id = {entry["id"]: entry for entry in gz.build_gazetteer_index(world_dir)["entries"]}
    stops: List[Dict[str, Any]] = []
    for scene in scenes:
        entry = by_id.get(str(scene.get("location_id") or ""))
        if entry is None or entry.get("lat") is None or entry.get("lon") is None:
            continue
        if stops and stops[-1]["id"] == entry["id"]:
            stops[-1]["scenes"].append(scene)
            continue
        stops.append({"id": entry["id"], "name": entry["name"], "lat": float(entry["lat"]),
                      "lon": float(entry["lon"]), "scenes": [scene]})
    if len(stops) < 2:
        raise ManuscriptError("A journey needs scenes in at least two places: set each scene's "
                              "Place in the Plan tab first.")
    lons = [stop["lon"] for stop in stops]
    if max(lons) - min(lons) > 180.0:
        raise ManuscriptError("This journey crosses the date line; draw it from the travel planner instead.")
    root = os.path.realpath(world_dir)
    source = next((os.path.join(root, name) for name in SHEETS if os.path.isfile(os.path.join(root, name))), None)
    if source is None:
        raise ManuscriptError("This world has no relief sheet to draw on")
    lats = [stop["lat"] for stop in stops]
    margin_lat = max(2.0, (max(lats) - min(lats)) * 0.2)
    margin_lon = max(2.0, (max(lons) - min(lons)) * 0.2)
    north, south = max(lats) + margin_lat, min(lats) - margin_lat
    west, east = min(lons) - margin_lon, max(lons) + margin_lon
    # Keep the figure between 2:1 and 1:2 on the ground, so a journey along
    # one parallel is not drawn as a ribbon.
    ground_width = (east - west) * math.cos(math.radians((north + south) / 2.0))
    if ground_width > 2.0 * (north - south):
        grow = (ground_width / 2.0 - (north - south)) / 2.0
        north, south = north + grow, south - grow
    elif (north - south) > 2.0 * ground_width:
        grow = ((north - south) / 2.0 - ground_width) / 2.0 / max(0.2, math.cos(math.radians((north + south) / 2.0)))
        west, east = west - grow, east + grow
    north, south = min(90.0, north), max(-90.0, south)
    west, east = max(-180.0, west), min(180.0, east)
    with Image.open(source) as sheet:
        sheet = sheet.convert("RGB")
        width, height = sheet.size
        box = (int((west + 180.0) / 360.0 * width), int((90.0 - north) / 180.0 * height),
               int(math.ceil((east + 180.0) / 360.0 * width)), int(math.ceil((90.0 - south) / 180.0 * height)))
        if box[2] - box[0] < 4 or box[3] - box[1] < 4:
            raise ManuscriptError("The journey is too short to draw at this sheet's resolution")
        crop = sheet.crop(box)
    scale = max(1.0, 1100.0 / max(crop.size))
    crop = crop.resize((int(crop.size[0] * scale), int(crop.size[1] * scale)), Image.LANCZOS)
    draw = ScriptDraw(ImageDraw.Draw(crop))

    def xy(stop):
        return (((stop["lon"] + 180.0) / 360.0 * width - box[0]) * scale,
                ((90.0 - stop["lat"]) / 180.0 * height - box[1]) * scale)

    points = [xy(stop) for stop in stops]
    draw.line(points, fill=(255, 255, 255), width=7, joint="curve")
    draw.line(points, fill=(122, 38, 32), width=3, joint="curve")
    font = _font(max(14, int(min(crop.size) / 40)))
    for number, (stop, (x, y)) in enumerate(zip(stops, points), 1):
        r = max(7, int(min(crop.size) / 90))
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(122, 38, 32), outline=(255, 255, 255), width=2)
        days = [int(scene["day"]) for scene in stop["scenes"] if scene.get("day") is not None]
        label = f"{number}. {stop['name']}" + (f" · day {days[0]}" if days else "")
        # A stop near the right edge is labelled on its left, so the name stays on the figure.
        right = x + r + 4 + draw.textlength(label, font=font) <= crop.size[0] - 4
        draw.text((x + r + 4, y) if right else (x - r - 4, y), label, font=font, fill=(20, 20, 20),
                  anchor="lm" if right else "rm", stroke_width=3, stroke_fill=(255, 255, 255))
    saved = _save(world_dir, crop, f"journey-{_slug(row['file'])}.png")
    route = " → ".join(stop["name"] for stop in stops)
    all_days = [int(scene["day"]) for stop in stops for scene in stop["scenes"] if scene.get("day") is not None]
    span = f", days {min(all_days)}–{max(all_days)}" if len(set(all_days)) > 1 else ""
    return {**saved, "caption": f"The journey of {row['title']}: {route}{span}", "stops": len(stops)}


def calendar_figure(world_dir: str, book: Any, chapter: Any) -> Dict[str, Any]:
    """The world's year as a strip -- its seasons and moons -- with the chapter's days marked."""
    from PIL import Image, ImageDraw
    from ..calendar import date_for_day
    row, scenes = _chapter_scenes(world_dir, book, chapter)
    days = [(index + 1, int(scene["day"])) for index, scene in enumerate(scenes) if scene.get("day") is not None]
    if not days:
        raise ManuscriptError("Set a Day of year on at least one scene in the Plan tab first.")
    world = gz._World(world_dir)
    calendar = world.calendar or {}
    year_days = float((calendar.get("year") or {}).get("days") or 365.0)
    width, left, right = 1200, 30, 30
    strip_top, strip_h = 70, 44
    image = Image.new("RGB", (width, 200), (250, 247, 240))
    draw = ScriptDraw(ImageDraw.Draw(image))
    font, small = _font(16), _font(12)
    span = width - left - right

    def x_of(day: float) -> float:
        return left + (day - 1) / year_days * span

    colours = {"spring": (178, 214, 160), "summer": (240, 206, 120), "autumn": (221, 162, 110),
               "winter": (170, 196, 222)}
    seasons = calendar.get("seasons") or []
    for season in seasons:
        start = float(season.get("starts_on_day", 0.0)) + 1.0
        length = float(season.get("length_days", 0.0))
        colour = colours.get(str(season.get("id")), (220, 220, 220))
        for a, b in ((start, min(start + length, year_days + 1.0)),
                     (1.0, start + length - year_days) if start + length > year_days + 1.0 else (0, 0)):
            if b > a:
                draw.rectangle((x_of(a), strip_top, x_of(b), strip_top + strip_h), fill=colour)
        draw.text((x_of(start) + 4, strip_top + 4), str(season.get("label") or season.get("id") or "").title(),
                  font=small, fill=(40, 40, 40))
    if not seasons:
        draw.rectangle((left, strip_top, width - right, strip_top + strip_h), fill=(220, 220, 220))
    month = calendar.get("month")
    if month:
        synodic = float(month["synodic_days"])
        day = synodic
        while day < year_days:
            x = x_of(day + 1)
            draw.line((x, strip_top - 6, x, strip_top), fill=(90, 90, 90), width=1)
            day += synodic
        for full in range(int(year_days)):
            phase = date_for_day(calendar, float(full)).get("moon_phase")
            if phase is not None and abs(phase - 0.5) < 0.5 / synodic:
                x = x_of(full + 1)
                draw.ellipse((x - 4, strip_top - 22, x + 4, strip_top - 14), fill=(250, 247, 240), outline=(60, 60, 60))
    draw.rectangle((left, strip_top, width - right, strip_top + strip_h), outline=(60, 60, 60))
    for number, day in days:
        x = x_of(day)
        draw.line((x, strip_top - 2, x, strip_top + strip_h + 18), fill=(122, 38, 32), width=3)
        draw.text((x, strip_top + strip_h + 22), f"{number}", font=font, fill=(122, 38, 32), anchor="mt")
    draw.text((left, 16), f"The year, {int(year_days)} days, with the scenes of {row['title']}"
              + (" · circles mark full moons" if month else " · no moon"), font=font, fill=(30, 30, 30))
    draw.text((left, 172), "Numbers are scenes of the chapter, at their day of the year.", font=small, fill=(90, 90, 90))
    saved = _save(world_dir, image, f"calendar-{_slug(row['file'])}.png")
    marked = sorted({day for _number, day in days})
    return {**saved, "caption": f"{row['title']} on the year: days " + ", ".join(str(d) for d in marked),
            "scenes": len(days)}


def weather_rows(world_dir: str, book: Any, chapter: Any) -> Dict[str, Any]:
    """Each scene's weather at its place on its day, as the scene card reads it."""
    from ..calendar import date_for_day
    from .scene_context import _weather, book_storms
    row, scenes = _chapter_scenes(world_dir, book, chapter)
    by_id = {entry["id"]: entry for entry in gz.build_gazetteer_index(world_dir)["entries"]}
    world = gz._World(world_dir)
    calendar = world.calendar or {}
    year_days = (gz._num((calendar.get("year") or {}).get("days"))
                 or gz._num(world.config.get("year_length_days")) or 365.0)
    rows: List[Dict[str, Any]] = []
    skipped = 0
    for number, scene in enumerate(scenes, 1):
        entry = by_id.get(str(scene.get("location_id") or ""))
        if scene.get("day") is None or entry is None or entry.get("lat") is None:
            skipped += 1
            continue
        day = int(scene["day"])
        lat, lon = float(entry["lat"]), float(entry["lon"])
        weather = _weather(world_dir, lat, lon, day - 1, world.radius_km, world, year_days,
                           storms=book_storms(world_dir, book, scene.get("year")))
        if not weather:
            skipped += 1
            continue
        season = date_for_day(calendar, day - 1).get("season") if calendar else None
        if lat < 0 and season:
            season = {"spring": "autumn", "summer": "winter", "autumn": "spring", "winter": "summer"}.get(season, season)
        rows.append({"scene": number, "place": entry["name"], "day": day, "season": season,
                     "sky": weather["sky"], "water": weather["water"],
                     "temperature_c": weather["temperature_c"], "wind_ms": weather["wind_ms"],
                     "wind": weather["wind"], "wind_from": weather["wind_from"],
                     "storms": [storm.get("name") or storm["kind"] for storm in weather.get("storms") or []],
                     "source": weather.get("source")})
    return {"chapter": row, "rows": rows, "skipped": skipped}


def weather_figure(world_dir: str, book: Any, chapter: Any) -> Dict[str, Any]:
    """The chapter's scenes as a weather sheet: one row a scene, at its place and day."""
    from PIL import Image, ImageDraw
    table = weather_rows(world_dir, book, chapter)
    row, rows = table["chapter"], table["rows"]
    if not rows:
        raise ManuscriptError("Set a Place and a Day of year on at least one scene in the Plan tab first.")
    headers = ("Scene", "Place", "Day", "Season", "Sky", "Temperature", "Wind", "Storms nearby")
    cells = [[str(item["scene"]), item["place"], str(item["day"]), (item["season"] or "").title(),
              f"{item['sky'].capitalize()}, {item['water']}", f"{item['temperature_c']:.1f} °C",
              f"{item['wind_ms']:.1f} m/s from the {item['wind_from']}", ", ".join(item["storms"]) or "none"]
             for item in rows]
    font, bold, small = _font(15), _font(15), _font(12)
    width, pad, line_h, top = 1200, 10, 32, 56
    probe = ScriptDraw(ImageDraw.Draw(Image.new("RGB", (1, 1))))
    natural = [max(probe.textlength(text, font=font) for text in [header] + [cell[i] for cell in cells]) + 2 * pad
               for i, header in enumerate(headers)]
    # Squeeze only the wide text columns (place, sky, wind, storms) when the
    # sheet would overflow; figures keep their natural width.
    widths = list(natural)
    squeeze = [1, 4, 6, 7]
    excess = sum(widths) - (width - 40)
    if excess > 0:
        room = sum(widths[i] for i in squeeze)
        for i in squeeze:
            widths[i] = max(60.0, widths[i] - excess * widths[i] / room)
    height = top + line_h * (len(cells) + 1) + 44
    image = Image.new("RGB", (width, height), (250, 247, 240))
    draw = ScriptDraw(ImageDraw.Draw(image))
    source = "the saved weather year" if all(item["source"] == "frames" for item in rows) else "the four saved seasons"
    draw.text((20, 18), f"Weather in {row['title']}, at each scene's place and day", font=font, fill=(30, 30, 30))

    def fit(text: str, room: float, face) -> str:
        if draw.textlength(text, font=face) <= room:
            return text
        # The default face has no ellipsis glyph.
        while text and draw.textlength(text + "...", font=face) > room:
            text = text[:-1]
        return text + "..."

    y = top
    for index, values in enumerate([list(headers)] + cells):
        if index == 0:
            draw.rectangle((20, y, width - 20, y + line_h), fill=(122, 38, 32))
        elif index % 2 == 0:
            draw.rectangle((20, y, width - 20, y + line_h), fill=(238, 232, 220))
        x = 20.0
        for column, text in enumerate(values):
            face = bold if index == 0 else font
            draw.text((x + pad, y + line_h / 2), fit(text, widths[column] - 2 * pad, face), font=face,
                      fill=(255, 255, 255) if index == 0 else (30, 30, 30), anchor="lm")
            x += widths[column]
        y += line_h
    draw.line((20, y, width - 20, y), fill=(122, 38, 32), width=2)
    note = f"From {source}. The scene card inserts the same weather as prose."
    if table["skipped"]:
        note += f" {table['skipped']} scene{'s' if table['skipped'] != 1 else ''} without a Place and Day left out."
    draw.text((20, y + 14), note, font=small, fill=(90, 90, 90))
    saved = _save(world_dir, image, f"weather-{_slug(row['file'])}.png")
    temperatures = [item["temperature_c"] for item in rows]
    span = (f"{min(temperatures):.0f} to {max(temperatures):.0f} °C" if len(set(temperatures)) > 1
            else f"{temperatures[0]:.0f} °C")
    return {**saved, "caption": f"Weather in {row['title']}: {len(rows)} scene{'s' if len(rows) != 1 else ''}, {span}",
            "scenes": len(rows), "rows": rows}


def chapter_figure(world_dir: str, kind: Any, book: Any, chapter: Any) -> Dict[str, Any]:
    makers = {"journey": journey_figure, "calendar": calendar_figure, "weather": weather_figure}
    if kind not in makers:
        raise ManuscriptError("Choose a journey, calendar or weather figure")
    figure = makers[kind](world_dir, book, chapter)
    # How it was made, so it can be drawn again when the world changes.
    from .figure_refresh import remember
    remember(world_dir, figure["path"], {"kind": kind, "book": str(book or ""), "chapter": str(chapter or "")})
    return figure

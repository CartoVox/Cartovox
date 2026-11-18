#!/usr/bin/env python3
"""Bake the welcome's first panel: a finished map you can ask "why?".

The welcome used to open by *saying* that CartoVox is a world rather than a
picture of one. This panel demonstrates it instead: a piece of the example
world, and wherever the reader clicks on its land, the reason that place is
wet or dry -- in the words the app itself uses. Nothing is written by hand.
For every sampled cell the tool asks the cell inspector
(`world.cell_inspector.inspect_world_cell`) for its Köppen class, biome and
rainfall, and the inspector's "Why is the climate here?" section
(`world.climate_explain.explain`) for the measured causes, summarised with
that module's own sentences.

It is baked, not computed live, so the first thing a newcomer sees has no
wait and needs no world in their library: a 960x840 crop of the biome map as
the World map draws it (`world.map_tiles`: smooth class edges, relief shading,
traced coasts and rivers) and a small JSON of readings beside it. The world is the generated example
(`world.example_world.RECIPE`), the same one the welcome's last panel offers
to build, so what the reader questioned on panel one is what they can open.

    # Build the example world in a sandbox library first (Create's
    # "Build the example world", or POST /api/example-world), then:
    python3 -m tools.build_tour_why --world /tmp/sandbox/worlds/world_<id>

Rebuild whenever the simulation changes what the example world looks like.
The tool refuses a world that is not the example, and fails if the saved
name no longer matches `world.example_world.NAME`, because the welcome and
the Create screen call it by that name.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from world import climate_explain, example_world  # noqa: E402
from world.cell_inspector import inspect_world_cell  # noqa: E402
from world.cell_scope import cell_scope  # noqa: E402
from world.climate_lab import moisture_path  # noqa: E402
from world import map_tiles  # noqa: E402

OUT = ROOT / "web" / "tour"
WIDTH, HEIGHT = 960, 840          # the welcome's plate: 8:7, twice its 420px frame
COLUMNS, ROWS = 24, 21            # sample blocks across the crop, also 8:7
VIEW = "biomes"                   # deserts read as deserts, forests as forests
FRAME_CSS_PX = 420                # the plate's width on the welcome card
#: The window is drawn at least this many times the plate's width before it
#: is reduced, so the biome edges, coasts and rivers arrive anti-aliased.
SUPERSAMPLE = 1.8
#: Ink is stroked this many times finer than the plate, then reduced.
INK_SUPERSAMPLE = 3
#: The biome classes are rounded over a window this many cells wide before
#: the plate is reduced (a mode filter: each pixel takes its neighbourhood's
#: commonest class). The tiles fill each class to the cell's edge, so at the
#: plate's zoom every border was a staircase and the plate read as
#: nearest-neighbour pixels. A little over one cell rounds the steps off
#: without losing the small lakes and woods.
CLASS_SMOOTH_CELLS = 1.15
SCHEMA_VERSION = 1


def _fields(world_dir: str) -> dict:
    with np.load(os.path.join(world_dir, "world_data.npz")) as data:
        return {name: np.asarray(data[name]) for name in (
            "elevation", "land", "precip_annual")}


def choose_window(fields: dict) -> tuple[int, int, int, int]:
    """The 8:7 window with the most of both deserts and rainforest on land.

    Scored on the saved fields only: enough land to click on, little ice,
    and a real contrast between dry ground (< 350 mm) and wet (> 1400 mm),
    so the first click has two kinds of answer to find.
    """
    land = fields["land"].astype(bool)
    rain = fields["precip_annual"].astype(float)
    height, width = land.shape
    window_h = int(round(height * 0.43))
    window_w = int(round(window_h * 8 / 7))
    best, chosen = -1.0, (0, 0, window_h, window_w)
    step = max(2, height // 60)
    for top in range(0, height - window_h + 1, step):
        centre_lat = 90.0 - (top + window_h / 2) * 180.0 / height
        if abs(centre_lat) > 45.0:
            continue
        for left in range(0, width - window_w + 1, step):
            here = land[top:top + window_h, left:left + window_w]
            share = float(here.mean())
            if not 0.35 <= share <= 0.8:
                continue
            wet = rain[top:top + window_h, left:left + window_w]
            dry_share = float((here & (wet < 350)).sum()) / here.sum()
            wet_share = float((here & (wet > 1400)).sum()) / here.sum()
            score = min(dry_share, wet_share) * share
            if score > best:
                best, chosen = score, (top, left, window_h, window_w)
    return chosen


def _points(d: str) -> list:
    """A tile path's "Mx,y Lx,y ..." as (x, y) pairs (map_tiles._path)."""
    return [tuple(float(value) for value in step[1:].split(","))
            for step in d.split()]


def _level(window_w: int, columns: int, pixels: float) -> int:
    """The first tile level that draws the window at least `pixels` wide."""
    level = 0
    while (level < map_tiles.MAX_LEVEL and window_w * 2 ** (level + 1)
           * map_tiles.TILE_SIZE / columns < pixels):
        level += 1
    return level


def _tiles(window, columns: int, level: int):
    """The tiles under the window at `level`, and the window in its pixels."""
    top, left, window_h, window_w = window
    size = map_tiles.TILE_SIZE
    scale = 2 ** (level + 1) * size / columns
    box = (left * scale, top * scale,
           (left + window_w) * scale, (top + window_h) * scale)
    tiles = [(tx, ty)
             for ty in range(int(box[1] // size), int(math.ceil(box[3] / size)))
             for tx in range(int(box[0] // size), int(math.ceil(box[2] / size)))]
    return tiles, box


def draw_plate(world_dir: str, window, shape) -> Image.Image:
    """The window as the World map draws it, at the plate's size.

    The interactive map's tiles (world/map_tiles.py) are the app's sharpest
    drawing of the biomes: class edges smoothed between cell centres, relief
    shading, a coast traced from a smoothed land sign. They are drawn here
    finer than the plate and reduced, so every edge arrives anti-aliased.
    Their coast, lake and river ink is vector, which the map strokes in the
    browser (web/map-tiles.js). It is taken from the level the map would
    show the plate at on a Retina screen, so the rivers are the ones chosen
    for that size, and stroked as the map strokes them: rivers cased in
    the same dark line, widths in screen pixels at the plate's 420px.
    """
    columns = shape[1]
    size = map_tiles.TILE_SIZE
    level = _level(window[3], columns, WIDTH * SUPERSAMPLE)
    tiles, box = _tiles(window, columns, level)
    origin = (min(tx for tx, _ in tiles) * size, min(ty for _, ty in tiles) * size)
    canvas = Image.new("RGB", (
        max(tx for tx, _ in tiles) * size + size - origin[0],
        max(ty for _, ty in tiles) * size + size - origin[1]))
    for tx, ty in tiles:
        picture = map_tiles.render_tile(world_dir, VIEW, level, tx, ty)
        with Image.open(picture) as tile:
            bleed = (tile.width - size) // 2
            canvas.paste(tile.convert("RGB").crop(
                (bleed, bleed, bleed + size, bleed + size)),
                (tx * size - origin[0], ty * size - origin[1]))
    cell_px = 2 ** (level + 1) * size / columns
    window_px = max(3, int(round(cell_px * CLASS_SMOOTH_CELLS)) | 1)
    canvas = canvas.filter(ImageFilter.ModeFilter(window_px))
    plate = canvas.resize((WIDTH, HEIGHT), Image.LANCZOS, box=(
        box[0] - origin[0], box[1] - origin[1], box[2] - origin[0], box[3] - origin[1]))

    # Each kind of ink is one mask over the whole plate, so a river's casing
    # is laid under every river's core and confluences do not cut one
    # another, and a line two tiles both carry past their seam is inked once.
    level = _level(window[3], columns, FRAME_CSS_PX * 2)
    tiles, box = _tiles(window, columns, level)
    fine = (WIDTH * INK_SUPERSAMPLE, HEIGHT * INK_SUPERSAMPLE)
    to_plate = fine[0] / (box[2] - box[0])
    css_px = fine[0] / FRAME_CSS_PX
    masks: dict = {}
    for tx, ty in tiles:
        ink = json.loads(map_tiles.render_tile(
            world_dir, VIEW, level, tx, ty, geography=True).read_text())
        paths = ink.get("paths") or []
        rivers = [path for path in paths if path["kind"] == "rivers"]
        layers = [(path, False) for path in paths if path["kind"] != "rivers"]
        layers += [(path, True) for path in rivers] + [(path, False) for path in rivers]
        for path, casing in layers:
            colour = "#244354" if casing else path["colour"]
            opacity = 0.65 if casing else float(path.get("opacity", 1) or 1)
            width = min(4.0, max(0.35, float(path.get("width") or 0.7))
                        + (0.65 if casing else 0.0))
            # Drawn in stages: coasts and lakes, casings, river cores.
            stage = 0 if path["kind"] != "rivers" else 1 if casing else 2
            key = stage, colour, opacity
            if key not in masks:
                masks[key] = Image.new("L", fine)
            points = [((tx * size + x - box[0]) * to_plate,
                       (ty * size + y - box[1]) * to_plate)
                      for x, y in _points(path["d"])]
            stroke = max(1, round(width * css_px))
            pen = ImageDraw.Draw(masks[key])
            pen.line(points, fill=255, width=stroke, joint="curve")
            # Round caps, as the map's strokes have.
            for x, y in (points[0], points[-1]):
                pen.ellipse((x - stroke / 2, y - stroke / 2,
                             x + stroke / 2, y + stroke / 2), fill=255)
    for (_stage, colour, opacity), mask in sorted(masks.items(), key=lambda item: item[0][0]):
        alpha = mask.resize(plate.size, Image.BOX)
        if opacity < 1:
            alpha = alpha.point(lambda value: round(value * opacity))
        plate.paste(Image.new("RGB", plate.size, colour), (0, 0), alpha)
    return plate


def _cell_centre(row: int, col: int, shape) -> tuple[float, float]:
    height, width = shape
    return (90.0 - (row + 0.5) * 180.0 / height,
            -180.0 + (col + 0.5) * 360.0 / width)


def _sample_cells(land: np.ndarray, window) -> list:
    """One cell per block: its centre, or the land cell nearest it.

    A block that touches a coast should answer a click on its land, so a
    water centre gives way to the nearest land cell in the block.
    """
    top, left, window_h, window_w = window
    cells = []
    for block_row in range(ROWS):
        r0 = top + block_row * window_h // ROWS
        r1 = top + (block_row + 1) * window_h // ROWS
        for block_col in range(COLUMNS):
            c0 = left + block_col * window_w // COLUMNS
            c1 = left + (block_col + 1) * window_w // COLUMNS
            centre = ((r0 + r1 - 1) / 2.0, (c0 + c1 - 1) / 2.0)
            block = land[r0:r1, c0:c1]
            if not block.any():
                cells.append(None)
                continue
            rows, cols = np.nonzero(block)
            distance = (rows + r0 - centre[0]) ** 2 + (cols + c0 - centre[1]) ** 2
            pick = int(np.argmin(distance))
            cells.append((int(rows[pick] + r0), int(cols[pick] + c0)))
    return cells


def _whole(block: dict) -> dict:
    """The precipitation block with millimetres rounded, as a reader wants."""
    rounded = dict(block)
    for key in ("value", "latitude_average", "unexplained"):
        rounded[key] = int(round(float(block[key])))
    rounded["attribution"] = [
        {**term, "effect": int(round(float(term["effect"])))}
        for term in block["attribution"]]
    return rounded


def reading(world_dir: str, scope, row: int, col: int, shape) -> dict:
    latitude, longitude = _cell_centre(row, col, shape)
    cell = inspect_world_cell(world_dir, latitude, longitude, scope=scope)
    why = climate_explain.explain(world_dir, latitude, longitude)
    rain = why.get("precipitation")
    if not rain:
        raise ValueError(f"no rainfall explanation at {latitude}, {longitude}")
    rain = _whole(rain)
    # The inspector's own sentences: "Annual rainfall is ... against ...",
    # then the strongest causes with their notes, then what is unexplained.
    lines = [line.strip() for line in climate_explain._summarise(
        {"precipitation": rain})]
    koppen = (cell.get("climate") or {}).get("koppen") or {}
    region = cell.get("natural_region") or {}
    # The inspector's "Where the air came from" rows, from the same trace.
    path = moisture_path(world_dir, latitude, longitude)
    air = None
    if path.get("available"):
        air = {"from_deg": int(round(float(path["from_bearing_deg"]))),
               "over_water": int(round(100 * float(path["ocean_fetch_share"] or 0)))}
        if (path.get("shortfall_mm") or 0) > 1:
            air["gave_up_mm"] = int(round(float(path["shortfall_mm"])))
        if (path.get("barrier_above_m") or 0) > 1:
            air["above_m"] = int(round(float(path["barrier_above_m"])))
    named = sum(term["effect"] for term in rain["attribution"])
    # The strongest cause, the second line, as the pieces its sentence is
    # said from in the reader's language (web/first-run-tour.js): the cause,
    # its effect, its note's message and that note's figure.
    strongest = sorted(rain["attribution"], key=lambda term: -abs(term["effect"]))[:1]
    said = None
    if strongest and abs(strongest[0]["effect"]) >= 0.05 and hasattr(strongest[0]["note"], "key"):
        term = strongest[0]
        said = [term["cause"].capitalize(), f"{'+' if term['effect'] >= 0 else ''}{term['effect']}",
                term["note"].key, term["note"].values["value"]]
        assert lines[1] == f"{said[0]}: {said[1]} mm. {term['note']}"
    return {
        "lat": round(latitude, 2), "lon": round(longitude, 2),
        "rain": rain["value"], "average": rain["latitude_average"],
        "named_mm": int(named),
        "koppen": (f"{koppen['code']} · {koppen['name']}"
                   if koppen.get("code") else None),
        "biome": (cell.get("ecology") or {}).get("biome"),
        "region": region.get("name") if isinstance(region, dict) else None,
        "lines": lines,
        "said": said,
        "air": air,
    }


def _strongest(cells: list, sign: int) -> int:
    """The clearest example to suggest: far from its latitude's rainfall in
    the direction asked, with most of that departure carried by named causes
    rather than left unexplained. A suggestion whose answer is mostly
    "unexplained" would teach the opposite of the panel's point."""
    best, index = 0.0, -1
    for position, cell in enumerate(cells):
        if not cell or not cell["average"] or len(cell["lines"]) < 2:
            continue
        departure = cell["rain"] - cell["average"]
        if departure * sign <= 0:
            continue
        explained = max(0.0, min(1.0, cell["named_mm"] / departure))
        score = abs(departure) / cell["average"] * explained
        if score > best:
            best, index = score, position
    return index


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--world", required=True,
                        help="the generated example world's folder")
    args = parser.parse_args(argv)
    world_dir = os.path.realpath(args.world)
    with open(os.path.join(world_dir, "world.json"), encoding="utf-8") as handle:
        manifest = json.load(handle)
    if not manifest.get(example_world.MANIFEST_KEY) or int(
            manifest.get("seed", -1)) != int(example_world.RECIPE["seed"]):
        parser.error("that folder is not the generated example world")
    if manifest.get("name") != example_world.NAME:
        parser.error(f"the example world is now called {manifest.get('name')!r}; "
                     f"update world.example_world.NAME, which says "
                     f"{example_world.NAME!r}")

    started = time.perf_counter()
    fields = _fields(world_dir)
    shape = fields["land"].shape
    window = choose_window(fields)
    top, left, window_h, window_w = window

    crop = draw_plate(world_dir, window, shape)
    OUT.mkdir(parents=True, exist_ok=True)
    plate = OUT / "why.webp"
    # Quality 80: at 70 the thin river cores smeared into their casing.
    crop.save(plate, "WEBP", quality=80, method=6)

    climate_explain.cached_model(world_dir)
    samples = _sample_cells(fields["land"].astype(bool), window)
    with cell_scope(world_dir) as scope:
        cells = [reading(world_dir, scope, *cell, shape) if cell else None
                 for cell in samples]

    suggested = {"dry": _strongest(cells, -1), "wet": _strongest(cells, 1)}
    # Names repeat across hundreds of cells; each is written once.
    names: list = []
    messages: list = []
    for cell in cells:
        if not cell:
            continue
        for key in ("koppen", "biome", "region"):
            value = cell.pop(key)
            if value not in names:
                names.append(value)
            cell[{"koppen": "k", "biome": "b", "region": "g"}[key]] = names.index(value)
        for key in ("lat", "lon", "named_mm"):
            cell.pop(key)
        # The panel says two lines (web/first-run-tour.js whyLines): the
        # rainfall against its latitude's and the strongest cause. The
        # weaker causes and the unexplained rest were shipped unread.
        cell["lines"] = cell["lines"][:2]
        said = cell.pop("said")
        if said:
            for place in (0, 2):
                if said[place] not in messages:
                    messages.append(said[place])
                said[place] = messages.index(said[place])
            cell["said"] = said

    north, west = _cell_centre(top, left, shape)
    south, east = _cell_centre(top + window_h - 1, left + window_w - 1, shape)
    half_lat, half_lon = 90.0 / shape[0], 180.0 / shape[1]
    payload = {
        "schema_version": SCHEMA_VERSION,
        "world": {"name": manifest.get("name"), "seed": manifest.get("seed"),
                  "recipe": dict(example_world.RECIPE)},
        "bounds": {"north": round(north + half_lat, 3),
                   "south": round(south - half_lat, 3),
                   "west": round(west - half_lon, 3),
                   "east": round(east + half_lon, 3)},
        "columns": COLUMNS, "rows": ROWS,
        "suggested": suggested,
        # Each land cell's k, b and g index this list: its Köppen class,
        # biome and natural region as the inspector names them.
        "names": names,
        # A cell's said cause and note index this list of catalog messages
        # (tools/localisation/messages.tsv): its second line, said in the
        # reader's language as [cause, effect, note, the note's {value}].
        "messages": messages,
        "cells": cells,
    }
    data = OUT / "why.json"
    data.write_text(json.dumps(payload, ensure_ascii=False,
                               separators=(",", ":")) + "\n", encoding="utf-8")
    land = sum(1 for cell in cells if cell)
    print(f"  window rows {top}-{top + window_h} cols {left}-{left + window_w}"
          f" of {shape[0]}x{shape[1]}")
    print(f"  {plate.relative_to(ROOT)}  {plate.stat().st_size // 1024} KB")
    print(f"  {data.relative_to(ROOT)}  {data.stat().st_size // 1024} KB,"
          f" {land} land readings of {len(cells)}")
    print(f"  baked in {time.perf_counter() - started:.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

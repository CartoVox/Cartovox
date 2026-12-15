"""The Underworld map view (world/underworld.py).

Its own style, not a tint over the relief: the rock is dark, the sea above is
an abyss, and the surface's coast is a faint pale line so a reader can find
where they stand. Over the rock lie the subterranean biomes, the geothermal
heat zones as a warm glow, the underground seas, the tunnels (pale dashes),
the underground rivers (cyan lines from the sink to the outlet), the
mega-caverns (glowing halls sized by their span) and the portals that lead up
to the surface, each with the symbol of its kind. Names stand beside the
caverns, seas and portals when names are on.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import underworld
from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_bbox as fallback_text_bbox

ROCK = np.array((26, 23, 29), dtype=float)
ABYSS = np.array((8, 10, 15), dtype=float)
COAST = (150, 144, 162)
INK = (10, 9, 12)
PALE = (232, 224, 206)
TUNNEL = (214, 190, 132)
RIVER = (96, 214, 232)
CAVERN = (246, 222, 150)
HEAT = ((214, 96, 40), (255, 150, 60))
#: Portal symbol colours.
PORTAL_COLOURS = {"cenote": (96, 214, 232), "sinkhole": (170, 156, 214), "cave_mouth": (232, 214, 170),
                  "lava_tube": (232, 112, 63), "caldera_vent": (240, 72, 48), "mine": (200, 200, 190)}


def _rgb(colour: str) -> np.ndarray:
    value = colour.lstrip("#")
    return np.array([int(value[i:i + 2], 16) for i in (0, 2, 4)], dtype=float)


def categories() -> List[Dict[str, Any]]:
    """The view's classes: the subterranean biomes, every one on every world
    so a chosen filter never names a class the renderer does not know."""
    return [{"key": key, "label": label, "color": colour, "value": value, "default": True,
             "description": note} for value, key, label, colour, note in underworld.BIOMES]


def native_biomes(world_dir: str, shape: Tuple[int, int]) -> np.ndarray:
    """The biome values on the world's own grid."""
    _records, grids = underworld.world_underworld(world_dir)
    biome = grids["biome"]
    rows, cols = shape
    if biome.shape == (rows, cols):
        return biome
    return np.repeat(np.repeat(biome, rows // biome.shape[0], axis=0),
                     cols // biome.shape[1], axis=1)[:rows, :cols]


def _spread(grid: np.ndarray, shape: Tuple[int, int]) -> np.ndarray:
    rows, cols = shape
    if grid.shape == (rows, cols):
        return grid
    return np.repeat(np.repeat(grid, max(1, rows // grid.shape[0]), axis=0),
                     max(1, cols // grid.shape[1]), axis=1)[:rows, :cols]


def _font(size: int):
    from world.dynamic_map_paint import _region_label_font
    return _region_label_font(size)


def paint(world_dir: str, render_data, selected: Iterable[str], scale: int, *, frame,
          labels: bool = True, tunnels: bool = True, rivers: bool = True,
          graticule: bool = False) -> Image.Image:
    """The Underworld map at ``scale`` times the world's grid."""
    records, grids = underworld.world_underworld(world_dir)
    land = np.asarray(render_data["land"], dtype=bool)
    height, width = land.shape
    biome = _spread(grids["biome"], land.shape)
    heat = _spread(grids["heat"], land.shape)
    tier = _spread(grids["tier"], land.shape)
    rgb = np.where(land[..., None], ROCK, ABYSS)
    chosen = set(selected)
    for value, key, _label, colour, _note in underworld.BIOMES:
        if key not in chosen:
            continue
        mask = biome == value
        if not mask.any():
            continue
        # Deeper realms read darker, so the tiers show through the biomes.
        depth = np.where(tier == 3, 0.62, np.where(tier == 2, 0.78, 0.95))[mask]
        rgb[mask] = ROCK * 0.35 + _rgb(colour) * 0.65 * depth[:, None]
    # The geothermal heat zones as a warm glow over whatever lies there.
    warm, searing = heat == 1, heat >= 2
    rgb[warm] = rgb[warm] * 0.72 + np.array(HEAT[0]) * 0.28
    rgb[searing] = rgb[searing] * 0.55 + np.array(HEAT[1]) * 0.45
    # The surface's coast, faint, so a reader knows where they stand.
    edge = land ^ np.roll(land, 1, axis=1)
    edge[1:] |= land[1:] ^ land[:-1]
    rgb[edge] = rgb[edge] * 0.35 + np.array(COAST) * 0.65
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    unit = max(1.0, float(scale))

    def at(lat, lon) -> Tuple[float, float]:
        fx, fy = frame.fractions(float(lat), float(lon))
        return float(fx) * width, float(fy) * height

    def line(points: Sequence[Sequence[float]]) -> List[List[Tuple[float, float]]]:
        """Pixel runs of a [lon, lat] line, broken where it crosses the seam."""
        runs: List[List[Tuple[float, float]]] = [[]]
        last = None
        for point in points:
            if isinstance(point, Mapping):
                lon, lat = float(point["lon"]), float(point["lat"])
            else:
                lon, lat = point
            x, y = at(lat, lon)
            if not (math.isfinite(x) and math.isfinite(y)):
                continue
            if last is not None and abs(x - last[0]) > width / 2:
                runs.append([])
            runs[-1].append((x, y))
            last = (x, y)
        return [run for run in runs if len(run) >= 2]

    def polygon(points: Sequence[Sequence[float]]) -> List[List[Tuple[float, float]]]:
        """Pixel copies of an author polygon, unwrapped across the seam."""
        ring: List[Tuple[float, float]] = []
        for point in points or []:
            if isinstance(point, Mapping):
                lon, lat = float(point["lon"]), float(point["lat"])
            else:
                lon, lat = point
            x, y = at(lat, lon)
            if not (math.isfinite(x) and math.isfinite(y)):
                continue
            if ring:
                previous = ring[-1][0]
                while x - previous > width / 2:
                    x -= width
                while x - previous < -width / 2:
                    x += width
            ring.append((x, y))
        if len(ring) < 3:
            return []
        left = min(x for x, _y in ring)
        right = max(x for x, _y in ring)
        copies = []
        for shift in (-width, 0.0, width):
            if right + shift >= 0 and left + shift <= width:
                copies.append([(x + shift, y) for x, y in ring])
        return copies

    glow = Image.new("RGB", image.size, (0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    for row in records.get("caverns") or []:
        x, y = at(row["lat"], row["lon"])
        r = max(3.0, 2.2 * unit + float(row.get("span_km") or 10.0) / 12.0 * unit)
        glow_draw.ellipse((x - 2.2 * r, y - 2.2 * r, x + 2.2 * r, y + 2.2 * r), fill=(120, 100, 60))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(2.0, 3.0 * unit)))
    image = Image.fromarray(np.clip(np.asarray(image, dtype=float) + np.asarray(glow, dtype=float) * 0.8,
                                    0, 255).astype(np.uint8), "RGB")
    draw = ImageDraw.Draw(image)
    if tunnels:
        for row in records.get("tunnels") or []:
            for run in line(row.get("points") or []):
                draw.line(run, fill=INK, width=max(2, int(round(2.6 * unit))))
                # Dashes: every other leg of the run.
                for k in range(len(run) - 1):
                    if k % 2 == 0:
                        draw.line(run[k:k + 2], fill=TUNNEL, width=max(1, int(round(1.3 * unit))))
    if rivers:
        for row in records.get("rivers") or []:
            for run in line(row.get("points") or []):
                draw.line(run, fill=INK, width=max(3, int(round(3.2 * unit))))
                draw.line(run, fill=RIVER, width=max(1, int(round(1.8 * unit))))
            # Where it comes out: a small bright ring.
            x, y = at(row["outlet_lat"], row["outlet_lon"])
            s = 1.8 * unit + 1.0
            draw.ellipse((x - s, y - s, x + s, y + s), outline=RIVER, width=1)
    # A sea's mark grows with it: a tenth of the width its area would span.
    px_per_km = height / (math.pi * float(records.get("radius_km") or 6100.0))
    for row in records.get("seas") or []:
        rings = polygon(row["polygon"]) if row.get("polygon") else []
        if rings:
            for ring in rings:
                draw.polygon(ring, fill=(47, 111, 168), outline=PALE)
            continue
        x, y = at(row["lat"], row["lon"])
        s = max(2.4 * unit + 1.5, 0.1 * math.sqrt(float(row.get("area_km2") or 0.0)) * px_per_km)
        draw.ellipse((x - s, y - s, x + s, y + s), fill=(47, 111, 168), outline=PALE, width=1)
    for row in records.get("caverns") or []:
        rings = polygon(row["polygon"]) if row.get("polygon") else []
        if rings:
            for ring in rings:
                draw.polygon(ring, fill=CAVERN, outline=INK)
            continue
        x, y = at(row["lat"], row["lon"])
        r = max(2.5, 1.6 * unit + float(row.get("span_km") or 10.0) / 18.0 * unit)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=CAVERN, outline=INK, width=1)
        draw.ellipse((x - 0.45 * r, y - 0.45 * r, x + 0.45 * r, y + 0.45 * r), fill=(255, 246, 214))
    for row in records.get("portals") or []:
        x, y = at(row["lat"], row["lon"])
        _portal(draw, row["kind"], x, y, max(3.0, 3.2 * unit))
    if graticule:
        for lat in range(-60, 61, 30):
            run = line([[lon, lat] for lon in range(-180, 181, 5)])
            for part in run:
                draw.line(part, fill=(60, 56, 66), width=1)
        for lon in range(-180, 180, 30):
            for part in line([[lon, lat] for lat in range(-90, 91, 5)]):
                draw.line(part, fill=(60, 56, 66), width=1)
    if labels:
        _labels(draw, records, at, unit, width)
    return image


def _portal(draw: ImageDraw.ImageDraw, kind: str, x: float, y: float, r: float) -> None:
    colour = PORTAL_COLOURS.get(kind, PALE)
    if kind == "cenote":
        draw.ellipse((x - r, y - r, x + r, y + r), fill=INK, outline=colour, width=max(1, int(r / 3)))
    elif kind == "sinkhole":
        draw.ellipse((x - r, y - r, x + r, y + r), outline=colour, width=1, fill=INK)
        draw.ellipse((x - 0.4 * r, y - 0.4 * r, x + 0.4 * r, y + 0.4 * r), fill=colour)
    elif kind in ("cave_mouth", "lava_tube"):
        draw.chord((x - r, y - r, x + r, y + r), 180, 360, fill=colour, outline=INK, width=1)
        draw.chord((x - 0.45 * r, y - 0.45 * r, x + 0.45 * r, y + 0.45 * r), 180, 360, fill=INK)
        draw.line([(x - r, y), (x + r, y)], fill=INK, width=1)
    elif kind == "caldera_vent":
        draw.polygon([(x, y - r), (x + r, y + 0.8 * r), (x - r, y + 0.8 * r)], fill=colour, outline=INK)
        draw.ellipse((x - 0.3 * r, y - 0.2 * r, x + 0.3 * r, y + 0.4 * r), fill=INK)
    else:  # mine: a square shaft head with its crossed beams
        draw.rectangle((x - 0.8 * r, y - 0.8 * r, x + 0.8 * r, y + 0.8 * r), fill=INK, outline=colour, width=1)
        draw.line([(x - 0.8 * r, y - 0.8 * r), (x + 0.8 * r, y + 0.8 * r)], fill=colour, width=1)
        draw.line([(x - 0.8 * r, y + 0.8 * r), (x + 0.8 * r, y - 0.8 * r)], fill=colour, width=1)


def _labels(draw, records: Mapping[str, Any], at, unit: float, width: int) -> None:
    rows: List[Tuple[int, Mapping[str, Any]]] = []
    for rank, group in enumerate(("seas", "caverns", "rivers", "portals")):
        for row in records.get(group) or []:
            if row.get("name"):
                rows.append((rank, row))
    font = _font(max(9, int(round(9.5 * unit))))
    small = _font(max(8, int(round(8.0 * unit))))
    boxes: List[Tuple[float, float, float, float]] = []
    for rank, row in rows:
        text = str(row["name"])
        x, y = at(row["lat"], row["lon"])
        use = font if rank < 2 else small
        x, y = x + 4 * unit + 2, y - 6 * unit
        box = fallback_text_bbox(draw, (x, y), text, use)
        if box[2] > width:
            x -= (box[2] - box[0]) + 8 * unit + 4
            box = fallback_text_bbox(draw, (x, y), text, use)
        if box[0] < 0 or any(box[0] < b[2] + 2 and box[2] > b[0] - 2 and box[1] < b[3] + 1
                                 and box[3] > b[1] - 1 for b in boxes):
            continue
        boxes.append(box)
        fill = {0: (150, 200, 240), 1: CAVERN, 2: RIVER, 3: PALE}[rank]
        draw_fallback_text(draw, (x, y), text, use, fill,
                           stroke_width=max(1, int(round(unit))), stroke_fill=INK)

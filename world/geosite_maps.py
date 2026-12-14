"""The Volcanoes, Karst and Coastal landforms map views (world/geosites.py).

Each is a dynamic view drawn from the saved fields like the rest of the
catalogue: the plain relief underneath, a faint tint of the ground that makes
the sites (an arc's volcanic front, a hotspot's swell, a rift, a geothermal
province; for karst the sinkhole or cave-forming potential), and over it a
symbol per site -- its shape the kind, its tone the state -- with the site's
name beside it when names are on.

Symbols, by kind: stratovolcano a cone, caldera a ring, shield a low dome,
fissure field a cracked line, cinder cones three small cones, geyser field a
spout, seamount a cone drawn in outline under the sea, guyot a flat-topped
cone, atoll a broken ring; cave an arch, sinkhole field a ringed pit, lava tube
a rust arch; fjord a notch, sound a channel, lagoon a filled oval, barrier
islands a dashed line, cays a scatter of dots, drowned valley a branching
inlet, estuary a funnel, headland a point, sea cliffs a hachured line,
isthmus two bodies and their neck, island arc a curve of islands, spit a
hooked ridge, reefs a broken line (fringing reefs under a stroke of shore); hot spring
a steaming pool (paler warm, darker boiling), vent field a smoking chimney (a
dark plume for black smokers, a pale one for white), cold seep a string of
bubbles. The landforms read from rock, water, climate and ice
(world/geosite_landforms.py) are each a small drawing of their own shape: a
cenote a dark-rimmed pool, tower karst three steep towers, a blue hole a dark
hole in a pale bank, sea stacks pillars off a cliff, a sea arch a bridge of
rock, a tombolo an island tied by its bar, a tepui a sheer-walled block, an
inselberg a lone dome, mesa country tables and a butte, badlands a saw of
gullies, a canyon two walls and the river between, a salt flat a cracked
white pan, a moraine a ridge of boulders, drumlins a swarm of ovals, an esker
a winding ridge, a cirque a hollow with its tarn, a crater lake a rimmed
lake, a maar a wide low ring, a mud volcano a mound with its bubble. State: active filled and inked, dormant filled pale, extinct in
outline only. Headlands and sea cliffs are named only on a closer map
(:data:`CLOSE_KINDS`).
"""

from __future__ import annotations

import math
import threading
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_bbox as fallback_text_bbox
import numpy as np

from . import geosites
from world import geosite_caves, geosite_inputs, geosite_specs

#: view id -> the site families it draws
VIEW_FAMILIES = {
    "volcanoes": ("volcano",),
    "karst": ("cave",),
    "coastal_landforms": ("coast",),
    "landmark_sites": ("landmark", "glacial"),
}
#: The kinds each categorical view offers as classes. Atolls are coastal
#: landforms but sit on a hotspot track, so the volcano view draws them too.
VIEW_KINDS = {
    "volcanoes": geosite_specs.VOLCANO_VIEW_KINDS,
    "coastal_landforms": geosite_specs.COAST_KINDS,
    "karst": geosite_specs.CAVE_KINDS,
    # The marine zones view marks the sea-floor vents as habitats.
    "marine_zones": geosite_specs.VENT_KINDS,
    # The ice-carved land is drawn with the landmarks it stands among.
    "landmark_sites": geosite_specs.LANDMARK_KINDS + geosite_specs.GLACIAL_KINDS,
}
STATE_NOTE = "Filled: active · pale: dormant · outline: extinct."
#: Landforms a few cells across, whose names stand only on a closer map (a
#: render at least CLOSE_SCALE times the world grid); the symbol is always drawn.
CLOSE_KINDS = frozenset({"headland", "sea_cliffs"})
CLOSE_SCALE = 2

_INK = (38, 34, 30)
_PAPER = (244, 238, 224)

_LOCK = threading.Lock()
_GROUND: Dict[Tuple[str, str], np.ndarray] = {}


def _rgb(colour: str) -> Tuple[int, int, int]:
    value = colour.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def categories(world_dir: str, view_id: str) -> List[Dict[str, Any]]:
    """The classes a view offers, in catalogue order, each with its colour
    and a one-line note for the chip's hover."""
    # Every kind, whether or not this world has one: the list must not change
    # once the sites are measured, or a filter chosen before would name a
    # class the renderer no longer knows (and listing the catalogue must not
    # wait for the measuring).
    del world_dir
    rows = []
    for index, kind in enumerate(VIEW_KINDS[view_id], 1):
        rows.append({"key": kind, "label": geosite_specs.KIND_LABELS[kind],
                     "color": geosite_specs.KIND_COLOURS[kind], "value": index,
                     "default": True, "description": geosite_specs.KIND_NOTES[kind]})
    return rows


def ground_classes(world_dir: str, view_id: str) -> np.ndarray:
    """The faint ground tint under the symbols, as class values on the
    native grid (0 = no tint); measured with the sites and cached beside
    them (world/geosites.py volcanic_ground). The coastal view has none."""
    if view_id == "volcanoes":
        return geosites.cached_volcanic_ground(world_dir)
    rows, cols = geosites.world_geosites(world_dir)["shape"]
    return np.zeros((rows, cols), dtype=np.int16)


def paint_ground(rgb: np.ndarray, values: np.ndarray, categories_: Sequence[Mapping[str, Any]],
                 selected: Iterable[str]) -> np.ndarray:
    """Tint the chosen classes' ground lightly, so the relief still reads."""
    chosen = set(selected)
    for row in categories_:
        if row["key"] not in chosen:
            continue
        mask = values == int(row["value"])
        if not mask.any():
            continue
        colour = np.array(_rgb(row["color"]), dtype=float)
        rgb = np.where(mask[..., None], rgb * 0.62 + colour * 0.38, rgb)
    return rgb


def karst_native(world_dir: str) -> Dict[str, np.ndarray]:
    """Sinkhole and cave-forming potential on the native grid."""
    import os
    key = (world_dir, "karst:" + geosite_inputs.fingerprint(world_dir))
    with _LOCK:
        held = _GROUND.get(key)
    if held is not None:
        return held
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        fields = {name: data[name] for name in geosite_specs.FIELDS if name in data.files}
    config = geosite_inputs._read_json(os.path.join(world_dir, "world_config.json")) or {}
    out = geosite_caves.karst_fields(fields, radius_km=float(config.get("radius_km", 6100.0) or 6100.0))
    with _LOCK:
        _GROUND[key] = out
    return out


# ---------------------------------------------------------------------------
# Symbols
# ---------------------------------------------------------------------------

def _mix(a: Tuple[int, int, int], b: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    return tuple(int(round(a[i] * (1.0 - t) + b[i] * t)) for i in range(3))


def _symbol(draw: ImageDraw.ImageDraw, kind: str, status: Optional[str], x: float, y: float,
            r: float, width: int, *, temperature_class: Optional[str] = None,
            vent_type: Optional[str] = None) -> None:
    colour = _rgb(geosite_specs.KIND_COLOURS[kind])
    if status == "active" or status is None:
        fill, outline = colour, _INK
    elif status == "dormant":
        fill, outline = _mix(colour, _PAPER, 0.55), _mix(colour, _INK, 0.35)
    else:
        fill, outline = None, colour
    line = max(1, width)
    if kind == "stratovolcano":
        draw.polygon([(x, y - r), (x + r, y + 0.8 * r), (x - r, y + 0.8 * r)],
                     fill=fill, outline=outline, width=line)
    elif kind == "caldera":
        draw.ellipse((x - r, y - r, x + r, y + r), fill=None, outline=fill or outline,
                     width=max(2, int(round(r * 0.45))))
        if status != "extinct":
            draw.ellipse((x - r, y - r, x + r, y + r), outline=outline, width=1)
    elif kind == "shield":
        draw.chord((x - 1.3 * r, y - 0.55 * r, x + 1.3 * r, y + 1.15 * r), 180, 360,
                   fill=fill, outline=outline, width=line)
    elif kind == "fissure":
        pts = [(x - r, y + 0.5 * r), (x - 0.3 * r, y - 0.2 * r), (x + 0.2 * r, y + 0.3 * r),
               (x + r, y - 0.5 * r)]
        draw.line(pts, fill=outline if fill is None else _INK, width=line + 2)
        draw.line(pts, fill=fill or outline, width=max(1, line))
    elif kind == "cinder":
        for dx, dy in ((-0.7, 0.35), (0.7, 0.35), (0.0, -0.45)):
            cx, cy, s = x + dx * r, y + dy * r, 0.55 * r
            draw.polygon([(cx, cy - s), (cx + s, cy + 0.8 * s), (cx - s, cy + 0.8 * s)],
                         fill=fill, outline=outline, width=1)
    elif kind == "geyser":
        draw.ellipse((x - 0.5 * r, y, x + 0.5 * r, y + r), fill=fill, outline=outline, width=1)
        for dx in (-0.55, 0.0, 0.55):
            draw.line([(x + dx * 0.4 * r, y), (x + dx * r, y - r)], fill=outline if fill is None else fill,
                      width=max(1, line))
    elif kind == "seamount":
        draw.polygon([(x, y - r), (x + r, y + 0.8 * r), (x - r, y + 0.8 * r)],
                     fill=None if status != "active" else fill, outline=colour, width=line)
    elif kind == "guyot":
        draw.polygon([(x - 0.45 * r, y - 0.6 * r), (x + 0.45 * r, y - 0.6 * r),
                      (x + r, y + 0.8 * r), (x - r, y + 0.8 * r)], fill=None, outline=colour, width=line)
    elif kind == "atoll":
        draw.arc((x - r, y - r, x + r, y + r), 30, 330, fill=colour, width=max(2, line + 1))
    elif kind == "hot_spring":
        tone = {"warm": _mix(colour, _PAPER, 0.45), "boiling": _mix(colour, _INK, 0.3)}.get(
            temperature_class, colour)
        draw.ellipse((x - r, y - 0.15 * r, x + r, y + 0.85 * r), fill=tone, outline=_INK, width=1)
        for dx in (-0.4, 0.4):
            draw.line([(x + dx * r, y - 0.3 * r), (x + (dx + 0.2) * r, y - 0.75 * r),
                       (x + dx * r, y - 1.2 * r)], fill=_INK, width=1)
    elif kind == "vent_field":
        draw.polygon([(x - 0.6 * r, y + r), (x - 0.3 * r, y - 0.1 * r), (x + 0.3 * r, y - 0.1 * r),
                      (x + 0.6 * r, y + r)], fill=colour, outline=_INK, width=1)
        white = vent_type == "white smokers"
        draw.ellipse((x - 0.55 * r, y - 1.25 * r, x + 0.55 * r, y - 0.2 * r),
                     fill=_PAPER if white else _INK, outline=_INK if white else colour, width=1)
    elif kind == "cold_seep":
        for dx, dy, s in ((-0.35, 0.5, 0.45), (0.3, -0.05, 0.36), (-0.1, -0.6, 0.28)):
            cx, cy, rr = x + dx * r, y + dy * r, s * r
            draw.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=colour, outline=_INK, width=1)
    elif kind in ("karst_cave", "lava_tube"):
        ink = colour if kind == "karst_cave" else _rgb(geosite_specs.KIND_COLOURS["lava_tube"])
        draw.chord((x - r, y - r, x + r, y + r), 180, 360, fill=_mix(ink, _PAPER, 0.25), outline=_INK, width=1)
        draw.chord((x - 0.45 * r, y - 0.45 * r, x + 0.45 * r, y + 0.45 * r), 180, 360, fill=_INK)
        draw.line([(x - r, y), (x + r, y)], fill=_INK, width=1)
    elif kind == "sinkholes":
        draw.ellipse((x - r, y - r, x + r, y + r), fill=_mix(colour, _PAPER, 0.3), outline=_INK, width=1)
        draw.ellipse((x - 0.4 * r, y - 0.4 * r, x + 0.4 * r, y + 0.4 * r), fill=_INK)
    elif kind == "fjord":
        draw.line([(x - 0.8 * r, y - r), (x, y + r), (x + 0.8 * r, y - r)], fill=_INK, width=line + 2)
        draw.line([(x - 0.8 * r, y - r), (x, y + r), (x + 0.8 * r, y - r)], fill=colour, width=line)
    elif kind == "sound":
        draw.line([(x - r, y), (x + r, y)], fill=_INK, width=line + 2)
        draw.line([(x - r, y), (x + r, y)], fill=colour, width=line)
        for end in (-1, 1):
            draw.line([(x + end * r, y - 0.5 * r), (x + end * r, y + 0.5 * r)], fill=_INK, width=line)
    elif kind == "lagoon":
        draw.ellipse((x - r, y - 0.6 * r, x + r, y + 0.6 * r), fill=colour, outline=_INK, width=1)
    elif kind == "barrier":
        for dx in (-0.9, -0.15, 0.6):
            draw.line([(x + dx * r, y), (x + (dx + 0.45) * r, y - 0.15 * r)], fill=_INK, width=line + 2)
            draw.line([(x + dx * r, y), (x + (dx + 0.45) * r, y - 0.15 * r)], fill=colour, width=line)
    elif kind == "cay":
        for dx, dy in ((-0.6, 0.2), (0.1, -0.4), (0.6, 0.35)):
            s = 0.3 * r
            draw.ellipse((x + dx * r - s, y + dy * r - s, x + dx * r + s, y + dy * r + s),
                         fill=colour, outline=_INK, width=1)
    elif kind == "peak":
        draw.polygon([(x, y - r), (x + r, y + r), (x - r, y + r)], fill=colour, outline=_INK, width=line)
        draw.line([(x - .4 * r, y), (x, y - r), (x + .4 * r, y)], fill=_PAPER, width=line)
    elif kind == "waterfall":
        draw.line([(x - r, y - r), (x + r, y - r)], fill=_INK, width=line)
        for dx in (-.6, 0, .6):
            draw.line([(x + dx * r, y - r), (x + dx * r, y + r)], fill=colour, width=line)
        draw.arc((x - r, y, x + r, y + 1.5 * r), 0, 180, fill=colour, width=line)
    elif kind == "oasis":
        draw.ellipse((x - r, y, x + r, y + .7 * r), fill="#73c5d7", outline=_INK)
        draw.line([(x, y), (x, y - r)], fill=_INK, width=line)
        draw.line([(x - r, y - .5 * r), (x, y - r), (x + r, y - .5 * r)], fill=colour, width=line)
    elif kind == "depression":
        # A hollow: a downward wedge under a datum line.
        draw.line([(x - r, y - .6 * r), (x + r, y - .6 * r)], fill=_INK, width=line)
        draw.polygon([(x - .8 * r, y - .3 * r), (x + .8 * r, y - .3 * r), (x, y + r)],
                     fill=colour, outline=_INK, width=line)
    elif kind == "ria":
        # A valley branching inland from the sea.
        for pts in ([(x, y + r), (x, y - 0.1 * r)], [(x, y - 0.1 * r), (x - 0.7 * r, y - r)],
                    [(x, y - 0.1 * r), (x + 0.7 * r, y - r)]):
            draw.line(pts, fill=_INK, width=line + 2)
            draw.line(pts, fill=colour, width=line)
    elif kind == "estuary":
        # A funnel narrowing inland.
        draw.polygon([(x - r, y + 0.8 * r), (x + r, y + 0.8 * r), (x + 0.2 * r, y - r),
                      (x - 0.2 * r, y - r)], fill=colour, outline=_INK, width=1)
    elif kind == "headland":
        # A point of land standing out into the sea.
        draw.polygon([(x - r, y - 0.6 * r), (x + r, y), (x - r, y + 0.6 * r)],
                     fill=colour, outline=_INK, width=line)
    elif kind == "sea_cliffs":
        # A cliff line with its hachures falling seaward.
        draw.line([(x - r, y - 0.3 * r), (x + r, y - 0.3 * r)], fill=_INK, width=line + 1)
        for dx in (-0.7, 0.0, 0.7):
            draw.line([(x + dx * r, y - 0.3 * r), (x + dx * r, y + 0.6 * r)], fill=colour, width=line)
    elif kind == "isthmus":
        # Two bodies of land and the neck between them.
        draw.line([(x - 0.6 * r, y), (x + 0.6 * r, y)], fill=_INK, width=line + 2)
        for dx in (-0.65, 0.65):
            s = 0.42 * r
            draw.ellipse((x + dx * r - s, y - s, x + dx * r + s, y + s), fill=colour, outline=_INK, width=1)
    elif kind == "island_arc":
        # Islands strung along a curve.
        for t in (-0.9, -0.3, 0.3, 0.9):
            cx, cy, s = x + t * r, y + 0.6 * r * (t * t) - 0.3 * r, 0.26 * r
            draw.ellipse((cx - s, cy - s, cx + s, cy + s), fill=colour, outline=_INK, width=1)
    elif kind == "spit":
        # A ridge of sand hooking on past the coast.
        draw.line([(x - r, y + 0.6 * r), (x, y), (x + 0.6 * r, y - 0.4 * r), (x + 0.4 * r, y - r)],
                  fill=_INK, width=line + 2)
        draw.line([(x - r, y + 0.6 * r), (x, y), (x + 0.6 * r, y - 0.4 * r), (x + 0.4 * r, y - r)],
                  fill=colour, width=line)
    elif kind in ("barrier_reef", "fringing_reef"):
        # A broken line of coral; the fringing reef's hugs a stroke of shore.
        if kind == "fringing_reef":
            draw.line([(x - r, y - 0.5 * r), (x + r, y - 0.5 * r)], fill=_INK, width=line + 1)
        for dx in (-0.8, -0.1, 0.6):
            draw.line([(x + dx * r, y + 0.1 * r), (x + (dx + 0.4) * r, y + 0.1 * r)],
                      fill=_INK, width=line + 2)
            draw.line([(x + dx * r, y + 0.1 * r), (x + (dx + 0.4) * r, y + 0.1 * r)],
                      fill=colour, width=line)
    elif kind in _LANDFORM_SYMBOLS:
        _LANDFORM_SYMBOLS[kind](draw, x, y, r, line, colour)
    else:  # pragma: no cover - every kind has a symbol
        draw.ellipse((x - r, y - r, x + r, y + r), fill=fill, outline=outline)


# The landforms read from the rock, water, climate and ice
# (world/geosite_landforms.py): each a small drawing of its own shape.

def _cenote(draw, x, y, r, line, colour):
    # A pit holding water: a dark rim round a pool.
    draw.ellipse((x - r, y - r, x + r, y + r), fill=_INK)
    draw.ellipse((x - 0.65 * r, y - 0.65 * r, x + 0.65 * r, y + 0.65 * r), fill=colour)


def _karst_towers(draw, x, y, r, line, colour):
    # Three steep, rounded towers.
    for dx, h in ((-0.65, 0.8), (0.0, 1.2), (0.65, 0.9)):
        cx = x + dx * r
        draw.rounded_rectangle((cx - 0.3 * r, y + r - 2 * h * r, cx + 0.3 * r, y + r),
                               radius=max(1, int(0.25 * r)), fill=colour, outline=_INK, width=1)


def _blue_hole(draw, x, y, r, line, colour):
    # A dark round hole in a pale bank.
    draw.ellipse((x - r, y - r, x + r, y + r), fill=_mix(colour, _PAPER, 0.7), outline=_INK, width=1)
    draw.ellipse((x - 0.55 * r, y - 0.55 * r, x + 0.55 * r, y + 0.55 * r), fill=colour)


def _sea_stacks(draw, x, y, r, line, colour):
    # Pillars standing off a stroke of cliff.
    draw.line([(x - r, y - 0.8 * r), (x + r, y - 0.8 * r)], fill=_INK, width=line + 1)
    for dx, h in ((-0.6, 0.9), (0.05, 1.3), (0.65, 0.7)):
        cx = x + dx * r
        draw.rectangle((cx - 0.17 * r, y + r - h * r, cx + 0.17 * r, y + r), fill=colour,
                       outline=_INK, width=1)


def _natural_arch(draw, x, y, r, line, colour):
    # A bridge of rock over the water.
    draw.chord((x - r, y - r, x + r, y + r), 180, 360, fill=colour, outline=_INK, width=1)
    draw.chord((x - 0.5 * r, y - 0.5 * r, x + 0.5 * r, y + 0.5 * r), 180, 360, fill=_PAPER)
    draw.line([(x - r, y), (x + r, y)], fill=_INK, width=1)


def _tombolo(draw, x, y, r, line, colour):
    # An island tied to the shore by a bar.
    draw.line([(x - r, y + r), (x + r, y + r)], fill=_INK, width=line + 1)
    draw.line([(x, y + r), (x, y - 0.2 * r)], fill=colour, width=line + 2)
    s = 0.45 * r
    draw.ellipse((x - s, y - 0.2 * r - 2 * s, x + s, y - 0.2 * r), fill=colour, outline=_INK, width=1)


def _tepui(draw, x, y, r, line, colour):
    # A flat-topped block with sheer walls.
    draw.rectangle((x - 0.85 * r, y - 0.5 * r, x + 0.85 * r, y + 0.8 * r), fill=colour,
                   outline=_INK, width=line)
    draw.line([(x - 0.85 * r, y - 0.5 * r), (x + 0.85 * r, y - 0.5 * r)], fill=_PAPER, width=line)


def _inselberg(draw, x, y, r, line, colour):
    # A lone dome on a level line.
    draw.chord((x - 0.8 * r, y - 0.7 * r, x + 0.8 * r, y + 0.9 * r), 180, 360, fill=colour,
               outline=_INK, width=line)
    draw.line([(x - r, y + 0.1 * r), (x + r, y + 0.1 * r)], fill=_INK, width=line)


def _mesa_country(draw, x, y, r, line, colour):
    # Two tables of rock, a butte beside them.
    draw.polygon([(x - r, y + 0.7 * r), (x - 0.8 * r, y - 0.3 * r), (x - 0.1 * r, y - 0.3 * r),
                  (x + 0.1 * r, y + 0.7 * r)], fill=colour, outline=_INK, width=1)
    draw.polygon([(x + 0.25 * r, y + 0.7 * r), (x + 0.4 * r, y - 0.7 * r), (x + 0.75 * r, y - 0.7 * r),
                  (x + 0.95 * r, y + 0.7 * r)], fill=colour, outline=_INK, width=1)


def _badlands(draw, x, y, r, line, colour):
    # A saw of gullied ridges.
    pts = [(x - r, y + 0.6 * r), (x - 0.6 * r, y - 0.5 * r), (x - 0.25 * r, y + 0.3 * r),
           (x + 0.1 * r, y - 0.7 * r), (x + 0.45 * r, y + 0.3 * r), (x + 0.75 * r, y - 0.4 * r),
           (x + r, y + 0.6 * r)]
    draw.polygon(pts, fill=colour, outline=_INK, width=1)


def _canyon(draw, x, y, r, line, colour):
    # Two walls and the river deep between them.
    draw.polygon([(x - r, y - 0.7 * r), (x - 0.25 * r, y - 0.7 * r), (x - 0.1 * r, y + 0.8 * r),
                  (x - r, y + 0.8 * r)], fill=colour, outline=_INK, width=1)
    draw.polygon([(x + r, y - 0.7 * r), (x + 0.25 * r, y - 0.7 * r), (x + 0.1 * r, y + 0.8 * r),
                  (x + r, y + 0.8 * r)], fill=colour, outline=_INK, width=1)
    draw.line([(x, y - 0.6 * r), (x, y + 0.8 * r)], fill="#3f8fd0", width=line)


def _salt_flat(draw, x, y, r, line, colour):
    # A white pan with its crust's cracks.
    draw.ellipse((x - r, y - 0.6 * r, x + r, y + 0.6 * r), fill=colour, outline=_INK, width=1)
    for dx in (-0.45, 0.1, 0.55):
        draw.line([(x + dx * r, y - 0.35 * r), (x + (dx - 0.15) * r, y + 0.35 * r)], fill=_INK, width=1)


def _moraine(draw, x, y, r, line, colour):
    # A curved ridge of rubble, its boulders dotted on it.
    draw.arc((x - r, y - 0.6 * r, x + r, y + 1.4 * r), 200, 340, fill=_INK, width=line + 2)
    draw.arc((x - r, y - 0.6 * r, x + r, y + 1.4 * r), 200, 340, fill=colour, width=line + 1)
    for dx in (-0.5, 0.0, 0.5):
        s = 0.16 * r
        draw.ellipse((x + dx * r - s, y + 0.5 * r - s, x + dx * r + s, y + 0.5 * r + s), fill=_INK)


def _drumlins(draw, x, y, r, line, colour):
    # A swarm of streamlined hills, all one way.
    for dx, dy in ((-0.55, -0.4), (0.35, -0.5), (-0.2, 0.35), (0.65, 0.4)):
        cx, cy = x + dx * r, y + dy * r
        draw.ellipse((cx - 0.42 * r, cy - 0.2 * r, cx + 0.42 * r, cy + 0.2 * r), fill=colour,
                     outline=_INK, width=1)


def _esker(draw, x, y, r, line, colour):
    # A winding ridge.
    pts = [(x - r, y + 0.6 * r), (x - 0.5 * r, y - 0.2 * r), (x, y + 0.3 * r),
           (x + 0.5 * r, y - 0.4 * r), (x + r, y + 0.1 * r)]
    draw.line(pts, fill=_INK, width=line + 3)
    draw.line(pts, fill=colour, width=line + 1)


def _cirque(draw, x, y, r, line, colour):
    # An armchair hollow under a crest, a tarn in it.
    draw.arc((x - r, y - r, x + r, y + r), 160, 380, fill=_INK, width=line + 2)
    s = 0.35 * r
    draw.ellipse((x - s, y - s * 0.6, x + s, y + s * 0.6), fill=colour, outline=_INK, width=1)


def _crater_lake(draw, x, y, r, line, colour):
    # A ring of crater rim round a lake.
    draw.ellipse((x - 0.85 * r, y - 0.85 * r, x + 0.85 * r, y + 0.85 * r), fill=colour,
                 outline=_INK, width=max(2, line + 1))


def _maar(draw, x, y, r, line, colour):
    # A wide, low ring of ejecta round a flat floor.
    draw.ellipse((x - r, y - 0.6 * r, x + r, y + 0.6 * r), fill=_PAPER, outline=colour,
                 width=max(2, int(round(r * 0.35))))
    draw.ellipse((x - r, y - 0.6 * r, x + r, y + 0.6 * r), outline=_INK, width=1)


def _mud_volcano(draw, x, y, r, line, colour):
    # A low mound with a bubble of mud at its vent.
    draw.chord((x - r, y - 0.3 * r, x + r, y + 1.1 * r), 180, 360, fill=colour, outline=_INK, width=1)
    s = 0.28 * r
    draw.ellipse((x - s, y - 0.3 * r - 1.6 * s, x + s, y - 0.3 * r + 0.4 * s), fill=_mix(colour, _INK, 0.3),
                 outline=_INK, width=1)


_LANDFORM_SYMBOLS = {
    "cenote": _cenote, "karst_towers": _karst_towers, "blue_hole": _blue_hole,
    "sea_stacks": _sea_stacks, "natural_arch": _natural_arch, "tombolo": _tombolo,
    "tepui": _tepui, "inselberg": _inselberg, "mesa_country": _mesa_country,
    "badlands": _badlands, "canyon": _canyon, "salt_flat": _salt_flat, "moraine": _moraine,
    "drumlins": _drumlins, "esker": _esker, "cirque": _cirque, "crater_lake": _crater_lake,
    "maar": _maar, "mud_volcano": _mud_volcano,
}


def _font(size: int):
    from world.dynamic_map_paint import _region_label_font
    return _region_label_font(size)


def draw_sites(image: Image.Image, world_dir: str, view_id: str, selected: Iterable[str],
               scale: int, *, labels: bool = True, tracks: bool = False,
               active_only: bool = False, frame=None,
               sites: Optional[Sequence[Mapping[str, Any]]] = None) -> None:
    """Symbols (and, with ``labels``, names) for the chosen kinds, and the
    plumes' hotspot tracks with ``tracks``. ``active_only`` leaves out the
    dormant and the extinct; sites with no state (springs, vents) stay.

    Sites are cells of the world's grid and a hotspot track a line of
    latitudes and longitudes; both are placed through ``frame``, the map's
    (world/frames.py; the world's own grid when None, where a site sits on
    its cell as it always has). Only on a frame that wraps does a leg across
    the date line break. ``sites`` stands for the world's when given: each
    placed at its own latitude and longitude on ``frame`` (a continent's or
    region's sites where its own ground puts them).
    """
    from world.dynamic_map_paint import _world_placer
    result = geosites.world_geosites(world_dir)
    rows, cols = result["shape"]
    width, height = image.size
    sx, sy = width / float(cols), height / float(rows)
    frame, place = _world_placer(world_dir, image.size, (sx, sy), frame)
    by_place = sites is not None
    if by_place:
        result = {**result, "sites": list(sites)}

    def where(row):
        if by_place:
            fx, fy = frame.fractions(float(row["lat"]), float(row["lon"]))
            return float(fx) * width, float(fy) * height
        return place((row["col"] + 0.5) * sx, (row["row"] + 0.5) * sy)
    draw = ImageDraw.Draw(image)
    chosen = set(selected)
    unit = max(1.0, sx)
    if tracks and view_id == "volcanoes":
        for track in result.get("tracks") or []:
            pts = []
            for lon, lat in track.get("points") or []:
                fx, fy = frame.fractions(lat, lon)
                pts.append((fx * width, fy * height))
            for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
                if not all(np.isfinite((x0, y0, x1, y1))):
                    continue
                if frame.wraps and abs(x1 - x0) > width / 2:
                    continue
                steps = max(2, int(math.hypot(x1 - x0, y1 - y0) / (4.0 * unit)))
                for k in range(0, steps, 2):
                    t0, t1 = k / steps, min((k + 1) / steps, 1.0)
                    dash = [(x0 + (x1 - x0) * t0, y0 + (y1 - y0) * t0),
                            (x0 + (x1 - x0) * t1, y0 + (y1 - y0) * t1)]
                    # A pale dash on a dark casing reads on land and sea alike.
                    draw.line(dash, fill=_INK, width=max(2, int(round(3 * unit))))
                    draw.line(dash, fill=_PAPER, width=max(1, int(round(1.4 * unit))))
    kinds = set(VIEW_KINDS[view_id]) & chosen
    sites = [row for row in result.get("sites") or [] if row["kind"] in kinds
             and not (active_only and row.get("status") in ("dormant", "extinct"))]
    # Live volcanoes over dead ones, so a crowded arc shows what still erupts.
    order = {"active": 0, "dormant": 1, "extinct": 2, None: 1}
    sites.sort(key=lambda row: (-order.get(row.get("status"), 1), row["id"]))
    r = max(3.2, 3.6 * unit)
    for row in sites:
        x, y = where(row)
        _symbol(draw, row["kind"], row.get("status"), x, y, r, max(1, int(round(unit))),
                temperature_class=row.get("temperature_class"), vent_type=row.get("vent_type"))
    if not labels:
        return
    font = _font(max(9, int(round(9.5 * unit))))
    boxes: List[Tuple[float, float, float, float]] = []
    for row in sorted(sites, key=lambda row: (order.get(row.get("status"), 1), row["id"])):
        text = row.get("name")
        if not text or (row["kind"] in CLOSE_KINDS and scale < CLOSE_SCALE):
            continue
        x, y = where(row)
        x = x + r + 2 * unit
        y = y - 6 * unit
        box = fallback_text_bbox(draw, (x, y), text, font)
        if box[2] > width:   # no room to the right of the symbol: set it left
            x -= (box[2] - box[0]) + 2 * r + 4 * unit
            box = fallback_text_bbox(draw, (x, y), text, font)
        if box[0] < 0 or any(box[0] < b[2] + 2 and box[2] > b[0] - 2 and box[1] < b[3] + 1
                                 and box[3] > b[1] - 1 for b in boxes):
            continue
        boxes.append(box)
        draw_fallback_text(draw, (x, y), text, font, _INK,
                           stroke_width=max(1, int(round(unit))), stroke_fill=_PAPER)

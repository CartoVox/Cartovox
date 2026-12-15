"""The kinds of route an author can draw: roads by kind, and railways.

One table, read by everything that lays, draws, exports or travels a route,
so a causeway is a causeway on the relief map, the atlas plate, the vector
file and the Travel planner alike.

A road has a *rank* and a *kind*. The rank (trunk, spur, track) is what the
generated network has always had: which places a road joins, and so how
heavily the maps draw it and whether a world sheet shows it. The kind is what
the road is on the ground -- a paved royal road, a cart road, a footpath, a
road over a pass, a causeway over a marsh, a ruined old road -- and carries
its own map symbol and its own pace. The three ranks are kinds too and draw
exactly as they always have, so every saved road keeps its look.

A railway is its own route, never generated: the author draws it with the
Road tool and it is laid by the same rule as a drawn road (ends join towns
within :func:`world.settlement.author_route_join_km`).

A wall is drawn the same way, with the Wall tool, and kept in the same
record, but it is not a route: it joins no town, has no pace and no traveller
takes it. It runs over sea and land alike, exactly where it was drawn
(world/walls.py), and every map draws it as one stone line with teeth on
the side to the left of the way it was drawn.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, Optional, Sequence, Tuple

#: A road's rank, as the generated network gives it (world/settlement.py).
ROAD_RANKS = ("trunk", "spur", "track")

#: Every road kind: (id, label, rank). The ranks come first, in rank order.
ROAD_KIND_ROWS: Tuple[Tuple[str, str, str], ...] = (
    ("trunk", "Trunk road", "trunk"),
    ("spur", "Road", "spur"),
    ("track", "Track", "track"),
    ("royal", "Royal road", "trunk"),
    ("cart", "Cart road", "spur"),
    ("pass", "Pass road", "spur"),
    ("causeway", "Causeway", "spur"),
    ("footpath", "Footpath", "track"),
    ("old", "Old road", "track"),
)
ROAD_KINDS = tuple(row[0] for row in ROAD_KIND_ROWS)
ROAD_KIND_LABELS = {row[0]: row[1] for row in ROAD_KIND_ROWS}
ROAD_KIND_RANK = {row[0]: row[2] for row in ROAD_KIND_ROWS}

#: Railways: (id, label, pace in km a day).
RAIL_KIND_ROWS: Tuple[Tuple[str, str, float], ...] = (
    ("mainline", "Main line", 480.0),
    ("branch", "Branch line", 300.0),
)
RAIL_KINDS = tuple(row[0] for row in RAIL_KIND_ROWS)
RAIL_KIND_LABELS = {row[0]: row[1] for row in RAIL_KIND_ROWS}
RAIL_SPEED_KM_DAY = {row[0]: row[2] for row in RAIL_KIND_ROWS}

#: Walls: (id, label). A great wall across a frontier, a sea wall out into
#: the water, an earthwork's bank and ditch.
WALL_KIND_ROWS: Tuple[Tuple[str, str], ...] = (
    ("great_wall", "Great wall"),
    ("sea_wall", "Sea wall"),
    ("earthwork", "Earthwork"),
)
WALL_KINDS = tuple(row[0] for row in WALL_KIND_ROWS)
WALL_KIND_LABELS = {row[0]: row[1] for row in WALL_KIND_ROWS}

#: River services: (id, label, nominal downstream km/day, nominal upstream km/day).
RIVER_SERVICE_KIND_ROWS: Tuple[Tuple[str, str, float, float], ...] = (
    ("river_service", "River service", 72.0, 28.0),
)
RIVER_SERVICE_KINDS = tuple(row[0] for row in RIVER_SERVICE_KIND_ROWS)
RIVER_SERVICE_LABELS = {row[0]: row[1] for row in RIVER_SERVICE_KIND_ROWS}

#: Every value a drawn route's ``road_class`` may hold.
ROUTE_CLASSES = ROAD_KINDS + RAIL_KINDS + ("sea_lane", "river_service")

#: The nouns a route goes by, by feature type.
ROUTE_NOUNS = {"road": ("road", "roads"), "sea_lane": ("sea lane", "sea lanes"),
               "railway": ("railway", "railways"),
               "river_service": ("river service", "river services"),
               "wall": ("wall", "walls")}


def road_kind(value: Any, default: Optional[str] = "spur") -> Optional[str]:
    """A road kind from a record's ``road_class``; ``default`` if it is none."""
    text = str(value or "").strip().lower()
    return text if text in ROAD_KINDS else default


def rail_kind(value: Any, default: Optional[str] = "mainline") -> Optional[str]:
    """A railway kind from a record's ``road_class``; ``default`` if it is none."""
    text = str(value or "").strip().lower()
    return text if text in RAIL_KINDS else default


def wall_kind(value: Any, default: Optional[str] = "great_wall") -> Optional[str]:
    """A wall's kind from a record's ``road_class``; ``default`` if it is none."""
    text = str(value or "").strip().lower()
    return text if text in WALL_KINDS else default


def river_service_kind(value: Any, default: Optional[str] = "river_service") -> Optional[str]:
    """A river service's kind from a record's ``road_class``; ``default`` if none."""
    text = str(value or "").strip().lower()
    return text if text in RIVER_SERVICE_KINDS else default


def rank_of(kind: Any) -> str:
    """The rank a road kind is drawn and filtered at."""
    return ROAD_KIND_RANK.get(str(kind or ""), "spur")


def route_noun(feature_type: Any, plural: bool = False) -> str:
    one, many = ROUTE_NOUNS.get(str(feature_type or "road"), ROUTE_NOUNS["road"])
    return many if plural else one


def route_label(feature_type: Any, kind: Any) -> str:
    """What the maps' keys call a route of this type and kind."""
    if feature_type == "railway":
        return RAIL_KIND_LABELS.get(str(kind or ""), "Railway")
    if feature_type == "sea_lane":
        return "Sea lane"
    if feature_type == "river_service":
        return RIVER_SERVICE_LABELS.get(str(kind or ""), "River service")
    if feature_type == "wall":
        return WALL_KIND_LABELS.get(str(kind or ""), "Wall")
    return ROAD_KIND_LABELS.get(str(kind or ""), "Road")


def kinds_of(classes: Sequence[Any], kinds: Optional[Sequence[Any]]) -> list:
    """Each road's kind: the saved kinds where a world has them, else its rank."""
    kinds = list(kinds or [])
    return [road_kind(kinds[index] if index < len(kinds) and kinds[index] else cls)
            for index, cls in enumerate(classes)]


# ---------------------------------------------------------------------------
# Travel
# ---------------------------------------------------------------------------

#: How much of a made road's saving each kind gives, by how the party moves:
#: (walking, riding, hauling). The three ranks give a made road's whole
#: saving, as every road always has.
ROAD_KIND_TRAVEL: Dict[str, Tuple[float, float, float]] = {
    "trunk": (1.0, 1.0, 1.0),
    "spur": (1.0, 1.0, 1.0),
    "track": (1.0, 1.0, 1.0),
    # Paved, with posts: the fastest road there is.
    "royal": (1.1, 1.25, 1.25),
    "cart": (1.0, 0.9, 0.9),
    # Graded up the slope; see ROAD_KIND_SLOPE_RELIEF.
    "pass": (1.0, 1.0, 1.0),
    # Raised over the wet; see ROAD_KIND_WET_RELIEF.
    "causeway": (1.0, 1.0, 1.0),
    # Fine on foot, poor on a horse, no use to a cart.
    "footpath": (0.8, 0.4, 0.0),
    # Broken paving and lost bridges.
    "old": (0.6, 0.5, 0.4),
}
#: How a travel mode moves, for ROAD_KIND_TRAVEL.
MODE_GAIT = {"foot": 0, "march": 0, "horse": 1, "courier": 1, "caravan": 2, "wagon": 2}
#: Share of the climb's cost a pass road takes off.
ROAD_KIND_SLOPE_RELIEF = {"pass": 0.5}
#: Share of the wet ground's cost a causeway takes off.
ROAD_KIND_WET_RELIEF = {"causeway": 1.0}
#: When two roads share a cell, the better one counts.
ROAD_KIND_PRIORITY = ("royal", "trunk", "spur", "causeway", "pass", "cart",
                      "track", "footpath", "old")


def road_factor(mode: str, road_factor_for_mode: float, kind: str) -> float:
    """A cell's going on a road of this kind, as a share of the open ground's.

    ``road_factor_for_mode`` is the mode's made-road factor (world/travel.MODES);
    a kind gives some share of that saving, or a little more for a royal road.
    """
    gait = MODE_GAIT.get(mode, 0)
    benefit = ROAD_KIND_TRAVEL.get(kind, (1.0, 1.0, 1.0))[gait]
    return max(0.3, 1.0 - (1.0 - float(road_factor_for_mode)) * benefit)


# ---------------------------------------------------------------------------
# Map symbols
# ---------------------------------------------------------------------------

#: Matplotlib lines for the kinds that are not ranks: (width, style, colour,
#: alpha). The ranks keep each map's own table.
MPL_STYLE = {
    "royal": (1.9, "-", "#4a2c18", 0.92),
    "cart": (0.85, "-", "#86684a", 0.78),
    "pass": (1.1, "-.", "#8a3f2a", 0.86),
    "causeway": (1.35, "-", "#59656b", 0.88),
    "footpath": (0.75, ":", "#5e4a36", 0.85),
    "old": (0.85, (0, (6, 4)), "#8f8578", 0.62),
}
RAIL_INK = "#24201c"
#: Railway symbol, as (line width, tie width, tie length, tie spacing) in the
#: unit each renderer gives it: the line, and the sleepers across it.
RAIL_SYMBOL = {"mainline": (0.9, 0.7, 3.4, 4.2), "branch": (0.65, 0.55, 2.6, 6.0)}


def mpl_rail(ax, xs, ys, kind: str, zorder: int = 2) -> None:
    """A railway on a matplotlib map: the line, and ties across it (a short,
    wide, square-ended dash is a tie)."""
    line, tie, length, gap = RAIL_SYMBOL.get(kind, RAIL_SYMBOL["mainline"])
    ax.plot(xs, ys, color=RAIL_INK, linewidth=line, alpha=0.92, zorder=zorder)
    ax.plot(xs, ys, color=RAIL_INK, linewidth=length, alpha=0.92, zorder=zorder,
            linestyle=(0, (tie / length, gap / length)), solid_capstyle="butt",
            dash_capstyle="butt")


#: River service symbol: dashed teal-navy navigation line with subtle chevrons
#: along its course so it reads unmistakably over rivers without blending into
#: roads, railways (perpendicular sleepers) or sea lanes (open-ocean dashes).
RIVER_SERVICE_INK = "#135d6e"
RIVER_SERVICE_HALO = "#eef6f7"
PIL_RIVER_SERVICE_INK = (19, 93, 110, 235)
PIL_RIVER_SERVICE_HALO = (238, 246, 247, 195)


def river_service_ink(palette: Optional[dict] = None) -> Tuple[str, str]:
    """(stroke_hex, halo_hex) for a river service adapted to a look/art direction."""
    if not isinstance(palette, dict):
        return RIVER_SERVICE_INK, RIVER_SERVICE_HALO
    ink = str(palette.get("river_service") or palette.get("water_deep") or palette.get("water_ink") or "").strip()
    halo = str(palette.get("river_service_halo") or palette.get("paper") or palette.get("land") or "").strip()
    if ink.startswith("#") and len(ink) in (4, 7):
        return ink, (halo if halo.startswith("#") and len(halo) in (4, 7) else RIVER_SERVICE_HALO)
    return RIVER_SERVICE_INK, RIVER_SERVICE_HALO


def river_service_chevrons(pts: Sequence[Tuple[float, float]], spacing: float,
                           arm: float, direction: str = "both") -> list:
    """Chevron segments along a river-service polyline (y-down or y-up coordinates)."""
    if spacing <= 0 or arm <= 0 or len(pts) < 2:
        return []
    out = []
    # 35 deg chevron wings swept back against travel direction (or diamond ticks for 'both').
    c, s = math.cos(math.radians(145.0)), math.sin(math.radians(145.0))
    for x, y, ux, uy in _walk(pts, spacing):
        if direction == "upstream":
            ux, uy = -ux, -uy
        wx1, wy1 = ux * c - uy * s, ux * s + uy * c
        wx2, wy2 = ux * c + uy * s, -ux * s + uy * c
        tip = (x, y)
        out.append(((x + wx1 * arm, y + wy1 * arm), tip))
        out.append(((x + wx2 * arm, y + wy2 * arm), tip))
    return out


def mpl_river_service(ax, xs, ys, direction: str = "both", zorder: int = 2.6,
                      ink: Optional[str] = None, halo: Optional[str] = None) -> None:
    """Draw a river service on a matplotlib map: haloed teal dashed line + chevrons."""
    stroke = ink or RIVER_SERVICE_INK
    back = halo or RIVER_SERVICE_HALO
    ax.plot(xs, ys, color=back, linewidth=2.4, alpha=0.72, zorder=zorder - 0.05,
            solid_capstyle="round")
    ax.plot(xs, ys, color=stroke, linewidth=1.25, alpha=0.92, zorder=zorder,
            linestyle=(0, (4.2, 2.2)), solid_capstyle="round", dash_capstyle="round")
    pts = list(zip(xs, ys))
    if len(pts) >= 2:
        total = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        step = max(total / 12.0, 2.5)
        arm = min(step * 0.28, max(0.8, total * 0.018))
        for p0, p1 in river_service_chevrons(pts, step, arm, direction):
            ax.plot([p0[0], p1[0]], [p0[1], p1[1]], color=stroke, linewidth=1.05,
                    alpha=0.9, zorder=zorder + 0.05, solid_capstyle="round")


def _pil_dashed(draw, pts, fill, width: int, dash: float, gap: float) -> None:
    """Draw a dashed polyline directly on a PIL ImageDraw."""
    if len(pts) < 2 or dash <= 0:
        return
    period = dash + max(0.0, gap)
    dist = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        seg = math.hypot(x1 - x0, y1 - y0)
        if seg <= 1e-9:
            continue
        ux, uy = (x1 - x0) / seg, (y1 - y0) / seg
        pos = 0.0
        while pos < seg - 1e-9:
            phase = (dist + pos) % period
            if phase < dash:
                run = min(dash - phase, seg - pos)
                p0 = (x0 + ux * pos, y0 + uy * pos)
                p1 = (x0 + ux * (pos + run), y0 + uy * (pos + run))
                draw.line([p0, p1], fill=fill, width=width)
                pos += run
            else:
                pos += min(period - phase, seg - pos)
        dist += seg


def pil_river_service(draw, pts, scale: float, dashed=None, direction: str = "both",
                      ink=None, halo=None) -> None:
    """Draw a river service on a PIL plate or legend swatch."""
    if len(pts) < 2:
        return
    stroke = ink or PIL_RIVER_SERVICE_INK
    back = halo or PIL_RIVER_SERVICE_HALO
    w = max(2, int(round(scale * 0.08)))
    draw.line(pts, fill=back, width=w + 2)
    dash_px = max(4, int(round(scale * 0.28)))
    gap_px = max(2, int(round(scale * 0.14)))
    if dashed is not None:
        dashed(draw, pts, stroke, w, dash=dash_px, gap=gap_px)
    else:
        _pil_dashed(draw, pts, stroke, w, dash_px, gap_px)
    spacing = max(8.0, scale * 0.85)
    arm = max(2.5, scale * 0.18)
    for p0, p1 in river_service_chevrons(pts, spacing, arm, direction):
        draw.line([p0, p1], fill=stroke, width=max(1, w - 1))


#: Vector-map lines for the kinds that are not ranks: (width pt, dash, ink,
#: opacity); the ranks draw as every road always has.
VECTOR_STYLE = {
    "royal": (0.85, None, "#5a3017", 0.95),
    "cart": (0.42, None, "#86684a", 0.9),
    "pass": (0.55, (2.4, 0.9, 0.6, 0.9), "#8a3f2a", 0.92),
    "causeway": (0.7, None, "#59656b", 0.92),
    "footpath": (0.35, (0.5, 0.9), "#5e4a36", 0.9),
    "old": (0.45, (3.0, 2.0), "#8f8578", 0.65),
}


def _walk(pts: Sequence[Tuple[float, float]], spacing: float, window=None) -> Iterable[Tuple[float, float, float, float]]:
    """Points every ``spacing`` along a polyline, with the unit direction there."""
    carry = spacing * 0.5
    for a, b in zip(pts[:-1], pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length < 1e-9:
            continue
        ux, uy = dx / length, dy / length
        if window is not None:
            # At street scale the remainder of a wall may be millions of
            # screen pixels long. Jump to its first tick in the viewport,
            # keeping the tick phase inherited from the preceding segment.
            lo, hi = 0.0, length
            for pos, direction, lower, upper in zip(a, (ux, uy), window[:2], window[2:]):
                if direction:
                    near, far = sorted(((lower - pos) / direction, (upper - pos) / direction))
                    lo, hi = max(lo, near), min(hi, far)
                elif not lower <= pos <= upper:
                    hi = -1.0
                    break
            first = max(0, math.ceil((lo - carry) / spacing))
            last = math.floor((hi - carry) / spacing)
            for tick in range(first, last + 1):
                at = carry + tick * spacing
                yield a[0] + ux * at, a[1] + uy * at, ux, uy
            carry += (math.floor((length - carry) / spacing) + 1) * spacing - length
            continue
        at = carry
        while at <= length:
            yield a[0] + ux * at, a[1] + uy * at, ux, uy
            at += spacing
        carry = at - length


def pil_ties(draw, pts, fill, width: int, half: float, spacing: float) -> None:
    """Sleepers across a polyline drawn with PIL."""
    if spacing <= 0:
        return
    for x, y, ux, uy in _walk(pts, spacing):
        draw.line([(x - uy * half, y + ux * half), (x + uy * half, y - ux * half)],
                  fill=fill, width=max(1, int(width)))


#: PIL symbols for plates and their keys, as fractions of the symbol scale:
#: ("cased", casing, fill, casing colour, fill colour) or ("line", width,
#: colour, dash, gap) where a dash of 0 is a solid line.
PIL_ROAD = {
    "royal": ("cased", 0.24, 0.14, (60, 38, 24, 230), (236, 198, 122, 240)),
    "cart": ("line", 0.07, (122, 88, 58, 230), 0.0, 0.0),
    "pass": ("cased", 0.14, 0.075, (138, 56, 38, 230), (226, 208, 170, 235)),
    "causeway": ("cased", 0.18, 0.11, (70, 74, 78, 225), (214, 212, 200, 240)),
    "footpath": ("line", 0.045, (96, 72, 50, 235), 0.05, 0.11),
    "old": ("line", 0.08, (110, 96, 82, 175), 0.30, 0.20),
}
#: Railways on plates: line width, tie width, tie half-length, tie spacing.
PIL_RAIL = {"mainline": (0.06, 0.035, 0.11, 0.30), "branch": (0.045, 0.03, 0.08, 0.42)}
PIL_RAIL_INK = (34, 30, 28, 235)


def pil_road(draw, pts, kind: str, scale: float, dashed) -> bool:
    """Draw one road of a non-rank kind; False for a rank (the caller's own)."""
    spec = PIL_ROAD.get(kind)
    if spec is None:
        return False
    if spec[0] == "cased":
        _shape, casing, fill, case_ink, fill_ink = spec
        draw.line(pts, fill=case_ink, width=max(2, int(scale * casing)))
        draw.line(pts, fill=fill_ink, width=max(1, int(scale * fill)))
        return True
    _shape, width, ink, dash, gap = spec
    if dash <= 0:
        draw.line(pts, fill=ink, width=max(1, int(scale * width)))
    else:
        dashed(draw, pts, ink, max(1, int(scale * width)),
               dash=max(2, int(scale * dash)), gap=max(2, int(scale * gap)))
    return True


def pil_rail(draw, pts, kind: str, scale: float) -> None:
    """Draw one railway: the line and its ties."""
    line, tie, half, spacing = PIL_RAIL.get(kind, PIL_RAIL["mainline"])
    draw.line(pts, fill=PIL_RAIL_INK, width=max(1, int(scale * line)))
    pil_ties(draw, pts, PIL_RAIL_INK, max(1, int(scale * tie)),
             max(1.5, scale * half), max(3.0, scale * spacing))


# ---------------------------------------------------------------------------
# Walls
# ---------------------------------------------------------------------------

#: A wall's symbol, in units of the width each renderer gives a wall: (line
#: width, tooth length, tooth width, tooth spacing). The teeth stand on the
#: side to the left of the way the wall was drawn, so a wall never reads as a
#: road, a coast or a border: square merlons on a great wall, long thin
#: groynes on a sea wall, short close ticks on an earthwork's bank.
WALL_SYMBOL = {
    "great_wall": (1.0, 1.25, 1.25, 2.6),
    "sea_wall": (1.0, 2.0, 0.45, 1.9),
    "earthwork": (0.6, 1.0, 0.6, 1.4),
}
#: A wall's ink, by kind: dressed stone, wet slate, turned earth.
WALL_INK = {"great_wall": "#4a3f37", "sea_wall": "#2e4350", "earthwork": "#6b4d2c"}
PIL_WALL_INK = {kind: tuple(int(ink[i:i + 2], 16) for i in (1, 3, 5)) + (235,)
                for kind, ink in WALL_INK.items()}
#: A pale edge under a wall's line, the pale of a road's fill: the inks are
#: dark, and a sea wall's slate all but vanished on a blue sea. It reaches
#: this many units past the line on either side.
WALL_HALO = "#e2d0aa"
PIL_WALL_HALO = (226, 208, 170, 190)
WALL_HALO_REACH = 0.3
#: The width a plate gives a wall, as a share of its symbol scale.
PIL_WALL_UNIT = 0.15


def wall_symbol(kind: Any) -> Tuple[float, float, float, float]:
    return WALL_SYMBOL.get(str(kind or ""), WALL_SYMBOL["great_wall"])


def wall_ticks(pts: Sequence[Tuple[float, float]], kind: Any, unit: float, *, window=None) -> list:
    """A wall's teeth along a polyline drawn with y downwards (a picture's
    pixels, a sheet's points): one ``(start, end)`` segment per tooth, from
    the line's edge out to the left of the way it runs, ``unit`` being the
    width the renderer gives a wall. A window limits the tick centres in picture coordinates."""
    line, length, _width, spacing = wall_symbol(kind)
    if unit <= 0 or len(pts) < 2:
        return []
    edge, reach = line * unit * 0.5, (line * 0.5 + length) * unit
    # Left of the way the line runs, with y downwards, is (uy, -ux).
    return [((x + uy * edge, y - ux * edge), (x + uy * reach, y - ux * reach))
            for x, y, ux, uy in _walk(pts, spacing * unit, window)]


def pil_wall(draw, pts, kind: str, scale: float) -> None:
    """Draw one wall on a plate or its key: the line and its teeth."""
    line, _length, width, _spacing = wall_symbol(kind)
    unit = max(1.5, scale * PIL_WALL_UNIT)
    ink = PIL_WALL_INK.get(kind, PIL_WALL_INK["great_wall"])
    stroke = max(2, int(round(unit * line)))
    draw.line(pts, fill=PIL_WALL_HALO, width=stroke + 2 * max(1, int(round(unit * WALL_HALO_REACH))))
    draw.line(pts, fill=ink, width=stroke)
    for start, end in wall_ticks(pts, kind, unit):
        draw.line([start, end], fill=ink, width=max(1, int(round(unit * width))))


def mpl_wall(ax, xs, ys, kind: str, unit: float = 1.4, zorder: int = 3) -> None:
    """A wall on a matplotlib map, ``unit`` points wide: the line, and its
    teeth to the left of the way it was drawn (the ticked stroke measures
    that side in the picture, as the other renderers do)."""
    from matplotlib import patheffects
    line, length, width, spacing = wall_symbol(kind)
    ink = WALL_INK.get(kind, WALL_INK["great_wall"])
    ax.plot(xs, ys, color=ink, linewidth=line * unit, alpha=0.95, zorder=zorder,
            solid_capstyle="butt", path_effects=[
                patheffects.Stroke(linewidth=(line + 2 * WALL_HALO_REACH) * unit,
                                   foreground=WALL_HALO, alpha=0.75),
                patheffects.Normal(),
                patheffects.TickedStroke(angle=90, spacing=spacing * unit,
                                         length=(line * 0.5 + length) / spacing,
                                         linewidth=width * unit, foreground=ink)])

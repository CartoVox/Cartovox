"""The saved system at one moment, on a landscape vector sheet."""
from __future__ import annotations

import math
import textwrap

import numpy as np

from .climograph import figure_bytes, new_figure, plain
from .planetary_system import _home, orrery_layout, sibling_position
from .sky_observatory import bodies, equatorial, number
from .ui_text import Figure, Text, say
from .vector_map import PAPER_MM

FORMATS = {"svg": "image/svg+xml", "pdf": "application/pdf"}
# The map export publishes long edges. A chart uses the full landscape sheet.
_SHORT_EDGES = {
    "a4": 210, "a3": 297, "a2": 420, "a1": 594, "a0": 841,
    "letter": 215.9, "tabloid": 279.4, "poster-24": 457.2, "poster-36": 609.6,
}
_STOCK = {
    "letter": "US Letter, 11 in", "tabloid": "US Tabloid, 17 in",
    "poster-24": "Poster, 24 in", "poster-36": "Poster, 36 in",
}
INK = "#262d38"
LINE = "#a7afba"
HOME = "#4784a6"
MOON = "#8794a5"
SUN = "#e5ac43"
BELT = "#9a8f7f"


def paper_choices():
    return [{"id": key, "label": Text(_STOCK[key]) if key in _STOCK else key.upper()}
            for key in _SHORT_EDGES]


def _axes(figure, rect):
    axes = figure.add_axes(rect)
    axes.set(xlim=(-1.12, 1.12), ylim=(-1.12, 1.12), aspect="equal")
    axes.set_axis_off()
    return axes


def _scaled(point, reach):
    distance = math.hypot(*point)
    return np.asarray(point) / math.sqrt(distance * reach) if distance else np.zeros(2)


def _orbit(axes, xy, scale, colour=LINE):
    axes.plot(*xy, color=colour, lw=.55 * scale, zorder=1)


def _circle(axes, radius, scale, colour=LINE):
    angle = np.linspace(0, math.tau, 181)
    _orbit(axes, (radius * np.cos(angle), radius * np.sin(angle)), scale, colour)


def _dot(axes, point, colour, radius, scale):
    axes.plot(*point, marker="o", linestyle="none", ms=2 * radius * scale, color=colour,
              markeredgecolor=INK, markeredgewidth=.45 * scale, zorder=3)


def _numbered_bodies(axes, rows, scale, *, compact=False):
    """Give each body its own numbered tag, even when their positions agree."""
    spacing = .23 if compact else .12
    # Use a grid outside a small exclusion circle around each plotted body.
    extent = np.arange(-.98, 1.02, spacing)
    candidates = [(x, y) for x in extent for y in extent
                  if all(math.hypot(x - point[0], y - point[1]) > spacing / 2
                         for point, *_ in rows)]
    for index, (point, colour, radius) in enumerate(rows, 1):
        _dot(axes, point, colour, radius, scale)
        slot = min(candidates, key=lambda cell: math.dist(cell, point))
        candidates.remove(slot)
        axes.annotate(str(index), point, xytext=slot, ha="center", va="center",
                      fontsize=(6.2 if compact else 8) * scale, color=INK, zorder=4,
                      bbox={"boxstyle": "round,pad=0.12", "fc": "white", "ec": LINE,
                            "lw": .4 * scale},
                      arrowprops={"arrowstyle": "-", "color": LINE, "lw": .5 * scale})


def _key_lines(text, line_length):
    """A key entry's lines. One that will not fit breaks at its " · " first,
    so the separator never hangs at the end of a line."""
    if len(text) <= line_length:
        return [text]
    return [line for part in text.split(" · ") for line in textwrap.wrap(part, line_length)]


def _table(figure, rows, x, top, width, height, scale, *, columns=1):
    """Set all the names and distances in the key, wrapping long names."""
    physical_width = width * figure.get_figwidth() * 72 / columns
    font_size = 8.7 * scale
    line_length = max(12, int((physical_width - 19 * scale) / (.92 * font_size)))
    per_column = math.ceil(len(rows) / columns)
    blocks = [rows[start:start + per_column] for start in range(0, len(rows), per_column)]
    columns_with_lines = [[(index, colour, _key_lines(name, line_length))
                           for index, colour, name in column] for column in blocks]
    max_lines = max(sum(len(lines) + .34 for _, _, lines in column)
                    for column in columns_with_lines)
    line_height = min(1.28 * font_size / (figure.get_figheight() * 72), height / max_lines)
    font_size = min(font_size, line_height * figure.get_figheight() * 72 / 1.18)
    for i, column in enumerate(columns_with_lines):
        left = x + i * width / columns
        y = top
        for index, colour, lines in column:
            figure.text(left, y, str(index), va="top", fontsize=font_size,
                        weight="bold", color=INK,
                        bbox={"boxstyle": "round,pad=0.14", "fc": "white", "ec": colour,
                              "lw": .65 * scale})
            for line in lines:
                figure.text(left + 16 * scale / (figure.get_figwidth() * 72), y, plain(line),
                            va="top", fontsize=font_size, color=INK)
                y -= line_height
            y -= .34 * line_height


def _system(figure, cfg, layout, day, scale, *, rect=(.032, .28, .55, .59), compact=False):
    # A separate inset leaves enough room for a large system's complete key.
    axes = _axes(figure, rect)
    planets, belt = layout["planets"], layout["belt"]
    home_au = cfg.orbital_distance_au
    reach = max((layout.get("habitable_zone") or {}).get("outer_au") or 0., home_au * (1 + cfg.orbital_eccentricity),
                *(row["distance_au"] for row in planets),
                *(row.get("orbit_au", 0.) for row in layout["stars"]),
                belt["outer_au"] if belt else 0.) * 1.08
    zone = layout.get("habitable_zone")
    if zone and zone["inner_au"] and zone["inner_au"] < reach:
        from matplotlib.patches import Wedge
        inner = math.sqrt(zone["inner_au"]/reach)
        outer = math.sqrt(min(zone["outer_au"] or reach, reach)/reach)
        axes.add_patch(Wedge((0,0), outer, 0, 360, width=outer-inner, color=HOME, alpha=.12, lw=0))
    home_at = _home(cfg)
    path = [_scaled(home_at(d)[1], reach)
            for d in np.linspace(0, cfg.year_length_days, 241)]
    _orbit(axes, np.asarray(path).T, scale, HOME)
    for row in planets:
        _circle(axes, math.sqrt(row["distance_au"] / reach), scale)

    if belt:
        random = np.random.default_rng(611)
        radius = np.sqrt(random.uniform(belt["inner_au"], belt["outer_au"], 320) / reach)
        angle = random.uniform(0, math.tau, radius.size)
        axes.plot(radius * np.cos(angle), radius * np.sin(angle), ".", color=BELT,
                  ms=1.2 * scale, zorder=2)

    for star in layout["stars"]:
        if "distance_au" in star:
            angle = math.radians(star["longitude_deg"])
            axes.annotate("", xy=(math.cos(angle), math.sin(angle)),
                          xytext=(.82 * math.cos(angle), .82 * math.sin(angle)),
                          arrowprops={"arrowstyle": "->", "color": SUN, "lw": 1.5 * scale})
        elif "orbit_au" in star:
            angle = math.radians(star["phase_deg"]) + math.tau * day / star["period_local_days"]
            radius = math.sqrt(star["orbit_au"] / reach)
            _circle(axes, radius, scale)
            _dot(axes, (radius * math.cos(angle), radius * math.sin(angle)), SUN, 4.8, scale)
        else:
            _dot(axes, (0, 0), SUN, 6., scale)

    # The star pair is an orrery edit. Only sibling periods use its mass.
    rows = [(_scaled(home_at(day)[1], reach), HOME, 4.8)]
    rows.extend((_scaled(sibling_position(cfg, row, day), reach), row["colour"],
                 min(6.5, 2. + math.sqrt(row["radius_earth"]))) for row in planets)
    _numbered_bodies(axes, rows, scale, compact=compact)


def _moons(figure, cfg, setup, day, scale, language):
    _, _, moons, _, _, tilt = bodies(cfg, setup, day)
    if not moons:
        return
    heading = say(Text("Moons orbiting this world"), language)
    figure.text(.045, .266, heading, va="top", fontsize=10.5 * scale, weight="bold", color=INK)
    axes = _axes(figure, (.037, .064, .155, .172))
    reach = 1.1 * max(row["distance_km"] for row in moons)
    _dot(axes, (0, 0), HOME, 4.8, scale)
    markers, keys = [], []
    for index, row in enumerate(moons, 1):
        _circle(axes, math.sqrt(row["distance_km"] / reach), scale)
        point = equatorial(row["position"], -tilt)[:2]
        markers.append((_scaled(point, reach), MOON, min(4, 1.6 + math.sqrt(row["radius_km"]) / 35)))
        name = (say(Text("Dominant moon"), language)
                if index == 1 and cfg.moon_mass_lunar > 0 else row["name"])
        keys.append((index, MOON, say(Text("{name} · {distance} km", name=name,
                                          distance=Figure(row["distance_km"], ",.0f")), language)))
    _numbered_bodies(axes, markers, scale, compact=True)
    _table(figure, keys, .21, .228, .37, .166, scale, columns=2)


def _planet_key(cfg, layout, language):
    planets = [(say(Text("This world"), language), HOME, cfg.orbital_distance_au)]
    planets.extend((row["name"], row["colour"], row["distance_au"]) for row in layout["planets"])
    return [(index, colour, say(Text("{name} · {distance} AU", name=name,
                                     distance=Figure(distance, ".4g")), language))
            for index, (name, colour, distance) in enumerate(planets, 1)]


def poster_inset(figure, cfg, setup, day, language, scale):
    """The wall chart's compact version of the same vector orrery."""
    layout = orrery_layout(cfg, setup)
    figure.text(.65, .248, say(Text("Orrery"), language), fontsize=10 * scale,
                weight="bold", color=INK)
    _system(figure, cfg, layout, day, scale * .63, rect=(.619, .056, .15, .17), compact=True)
    _table(figure, _planet_key(cfg, layout, language), .771, .224, .201, .163,
           scale * .72, columns=2)
    if layout["belt"]:
        figure.text(.775, .042, say(Text("Asteroid belt"), language), fontsize=6.5 * scale, color=BELT)


def draw(world_dir, cfg, setup, *, fmt, size="a3", day=0, language="en"):
    """Render the orrery as SVG or PDF, with the body's name kept as text."""
    from .star_chart import _world_name

    if fmt not in FORMATS:
        raise ValueError(say(Text("The orrery downloads as SVG or PDF."), language))
    if size not in _SHORT_EDGES:
        raise ValueError(say(Text("Choose a paper size for the orrery."), language))
    day = number(day, 0, math.ceil(12 * cfg.year_length_days), "day")
    figure = new_figure(PAPER_MM[size] / 25.4, _SHORT_EDGES[size] / 25.4)
    figure.set_facecolor("white")
    scale = _SHORT_EDGES[size] / 210
    layout = orrery_layout(cfg, setup)

    title = plain(say(Text("Orrery of {world}", world=_world_name(world_dir)), language))
    figure.text(.045, .95, title, va="top",
                fontsize=min(22, 810 / len(title)) * scale, weight="bold", color=INK)
    date = say(Text("Year {year}, day {day}", year=int(day // cfg.year_length_days) + 1,
                    day=Figure(day % cfg.year_length_days + 1, ".1f")), language)
    figure.text(.045, .893, date, va="top", fontsize=10 * scale, color=INK)
    _system(figure, cfg, layout, day, scale)
    _moons(figure, cfg, setup, day, scale, language)

    figure.text(.62, .863, say(Text("Planet orbits"), language), va="top",
                fontsize=11 * scale, weight="bold", color=INK)
    _table(figure, _planet_key(cfg, layout, language), .62, .819, .335, .665, scale)
    if layout["belt"]:
        belt = layout["belt"]
        heading = say(Text("Asteroid belt"), language)
        figure.text(.62, .111, f'{heading} · {belt["inner_au"]:g}–{belt["outer_au"]:g} AU',
                    va="top", fontsize=8.7 * scale, color=INK)
    figure.text(.045, .058, say(Text("Distances use a square-root scale. Body sizes are enlarged."),
                                 language), fontsize=8.4 * scale, color=INK)
    return figure_bytes(figure, fmt)

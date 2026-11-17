"""Star charts of a world's own sky, drawn for print.

The Sky observatory (world/sky_observatory.py) keeps a fictional catalogue of
stars and twelve figures for every world, seeded from the world and the
author's sky seed, and shows the stars above an observer as a picture in the
app; until now the catalogue left only as JSON. This module draws it:

* **A planisphere** for each celestial hemisphere: the pole at the centre and
  the sky out to 30 degrees past the equator, on an azimuthal equidistant
  projection, as a printed star wheel lays it out. Stars are sized by
  magnitude; the figures are joined and named; the ecliptic (the sun's path,
  tilted by the planet's obliquity) and the dominant moon's path (tilted
  again by its inclination) are drawn through the stars; the pole star is
  named where a bright star stands within a few degrees of the pole; and the
  rim carries the months on the day the sun crosses each right ascension, so
  the wheel can be set for a date. Right ascension is in degrees: a world
  whose day is not Earth's has no reason to count it in hours.
* **Tonight's sky** for a place, a day and an hour: the stars above the
  horizon as the observer sees them looking up, the zenith at the centre and
  north at the top, from the same reading the observatory's Night sky draws.

Charts are SVG (text kept as text), PNG or PDF, in print ink on paper or as a
night sky. Nothing is written.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

from .ui_text import Figure, Text, say

KINDS = ("north", "south", "both", "tonight")
STYLES = ("print", "night")
FORMATS = {"svg": "image/svg+xml", "png": "image/png", "pdf": "application/pdf"}
#: How far past the celestial equator a hemisphere's chart reaches, degrees.
CHART_REACH_DEG = 30.0
#: A star this close to a pole, and this bright, is that pole's star.
POLE_STAR_DEG = 4.0
POLE_STAR_MAGNITUDE = 3.5
#: Magnitudes drawn, and how a star's dot shrinks with them.
FAINTEST = 6.0
INKS = {
    "print": {"paper": "#ffffff", "star": "#111111", "line": "#6b6b6b", "text": "#1d1d1d",
              "grid": "#c8c8c8", "ecliptic": "#b8562a", "moon": "#3f6fa8", "rim": "#111111"},
    "night": {"paper": "#0d1526", "star": "#f4f1e6", "line": "#7d93b5", "text": "#e6e9f2",
              "grid": "#2c3a57", "ecliptic": "#e2a04a", "moon": "#9fc3ea", "rim": "#e6e9f2"},
}


def catalogue(world_dir: str) -> Dict[str, Any]:
    """The world's stars and figures in its equatorial frame, and the paths
    the sun and the dominant moon trace through them."""
    from .sky_observatory import _saved_sky, _star_chart, axis_of, equatorial, named_setup, rz
    from .sky_constellations import read as read_edits
    from .orbit import effective_obliquity
    cfg, setup = _saved_sky(world_dir)
    # The sky of the simulated year: the wobble has carried the pole on. The
    # stars and figures are the author's where they edited them
    # (world/sky_constellations.py).
    _points, figures, stars, _zenith = _star_chart(cfg, named_setup(world_dir, cfg, setup),
                                                   0.0, 0.0, 0.0, axis_of(world_dir, cfg),
                                                   read_edits(world_dir))
    tilt = math.radians(effective_obliquity(cfg.axial_tilt_deg))
    turns = np.linspace(0.0, 2.0 * math.pi, 361)
    ecliptic = equatorial(np.stack([np.cos(turns), np.sin(turns), np.zeros_like(turns)], -1), tilt)
    moon = None
    if cfg.moon_mass_lunar and cfg.moon_mass_lunar > 0:
        orbit = equatorial(np.stack([np.cos(turns), np.sin(turns), np.zeros_like(turns)], -1),
                           math.radians(float(cfg.moon_inclination_deg)))
        moon = equatorial(rz(orbit, math.radians(float(setup["primary_node_deg"]))), tilt)
    return {"cfg": cfg, "setup": setup, "stars": stars, "figures": figures,
            "ecliptic": ecliptic, "moon_path": moon}


def _radec(vectors: np.ndarray):
    vectors = np.asarray(vectors, dtype=float)
    ra = np.degrees(np.arctan2(vectors[..., 1], vectors[..., 0])) % 360.0
    dec = np.degrees(np.arcsin(np.clip(vectors[..., 2], -1.0, 1.0)))
    return ra, dec


def pole_star(stars: List[Mapping[str, Any]], north: bool) -> Optional[Dict[str, Any]]:
    """The bright star nearest a pole, if one stands close enough to steer by."""
    sign = 1.0 if north else -1.0
    best = None
    for star in stars:
        away = 90.0 - sign * float(star["declination_deg"])
        if away <= POLE_STAR_DEG and float(star["magnitude"]) <= POLE_STAR_MAGNITUDE:
            if best is None or away < best[0]:
                best = (away, star)
    if best is None:
        return None
    return {**best[1], "pole_distance_deg": round(best[0], 2)}


def _project(ra, dec, north: bool):
    """Azimuthal equidistant about a pole: radius in degrees from it; right
    ascension runs anticlockwise round the north pole and clockwise round
    the south, as each looks from under the sky."""
    ra = np.radians(np.asarray(ra, dtype=float))
    distance = 90.0 - np.asarray(dec, dtype=float) if north else 90.0 + np.asarray(dec, dtype=float)
    turn = ra if north else -ra
    return distance * np.cos(turn), distance * np.sin(turn), distance


def _size(magnitude) -> np.ndarray:
    return np.clip((FAINTEST + 0.6 - np.asarray(magnitude, dtype=float)) ** 1.9 * 0.9, 0.4, 38.0)


def _figure_ink(figure: Mapping[str, Any], ink: Mapping[str, str]) -> str:
    """A figure's line: the colour the author gave it, else the chart's."""
    return figure.get("colour") or ink["line"]


def _star_ink(star: Mapping[str, Any], ink: Mapping[str, str]) -> str:
    """A star's dot: the colour the author gave it, else the chart's."""
    return star.get("colour") or ink["star"]


def _month_ticks(cfg) -> List[Dict[str, Any]]:
    """The day each month begins, at the right ascension the sun has then."""
    from .calendar import build_calendar
    from .climograph import month_spans
    from .sky_observatory import solar_longitude
    from .orbit import effective_obliquity, precessed_periapsis_phase_deg
    calendar = build_calendar(cfg)
    year = float(cfg.year_length_days)
    spans = month_spans(year, calendar)
    tilt = math.radians(effective_obliquity(cfg.axial_tilt_deg))
    out = []
    for index in range(spans["count"]):
        day = index * spans["days"]
        longitude = solar_longitude(day, year, cfg.orbital_eccentricity, precessed_periapsis_phase_deg(cfg))
        ra = math.degrees(math.atan2(math.sin(longitude) * math.cos(tilt), math.cos(longitude))) % 360.0
        out.append({"label": str(index + 1), "ra": ra, "day": round(day + 1, 1)})
    return out


def _hemisphere(axes, data: Mapping[str, Any], north: bool, ink: Mapping[str, str], language: str,
                months: List[Mapping[str, Any]]):
    from .climograph import plain
    reach = 90.0 + CHART_REACH_DEG
    stars = data["stars"]
    ra = np.array([s["ra_deg"] for s in stars])
    dec = np.array([s["declination_deg"] for s in stars])
    mag = np.array([s["magnitude"] for s in stars])
    x, y, distance = _project(ra, dec, north)
    shown = (distance <= reach) & (mag <= FAINTEST)
    axes.set_aspect("equal")
    axes.set_xlim(-reach - 14, reach + 14)
    axes.set_ylim(-reach - 14, reach + 14)
    axes.axis("off")
    from matplotlib.patches import Circle
    axes.add_patch(Circle((0, 0), reach, facecolor=ink["paper"], edgecolor=ink["rim"], linewidth=1.2, zorder=0))
    # The grid: declination every 30 degrees, right ascension every 30.
    for ring in (30.0, 60.0, 90.0, 120.0):
        if ring <= reach:
            axes.add_patch(Circle((0, 0), ring, facecolor="none", edgecolor=ink["grid"],
                                  linewidth=0.6 if ring != 90.0 else 1.0, zorder=1))
    for step in range(0, 360, 30):
        gx, gy, _ = _project([step, step], [90.0 if north else -90.0, -CHART_REACH_DEG if north else CHART_REACH_DEG], north)
        axes.plot(gx, gy, color=ink["grid"], linewidth=0.5, zorder=1)
        lx, ly, _ = _project([step], [-(CHART_REACH_DEG + 4.0) if north else CHART_REACH_DEG + 4.0], north)
        axes.text(lx[0], ly[0], f"{step}°", ha="center", va="center", fontsize=6, color=ink["text"])
    # The months on the rim, where the sun stands on their first day.
    for month in months:
        mx, my, _ = _project([month["ra"]], [-(CHART_REACH_DEG + 10.0) if north else CHART_REACH_DEG + 10.0], north)
        tx, ty, _ = _project([month["ra"]] * 2, [-(CHART_REACH_DEG - 1.0), -CHART_REACH_DEG] if north
                             else [CHART_REACH_DEG - 1.0, CHART_REACH_DEG], north)
        axes.plot(tx, ty, color=ink["ecliptic"], linewidth=1.0, zorder=2)
        axes.text(mx[0], my[0], month["label"], ha="center", va="center", fontsize=6.5,
                  color=ink["ecliptic"], weight="bold")
    for key, colour, style in (("ecliptic", ink["ecliptic"], "-"), ("moon_path", ink["moon"], (0, (4, 3)))):
        path = data.get(key)
        if path is None:
            continue
        pra, pdec = _radec(path)
        px, py, pd = _project(pra, pdec, north)
        px = np.where(pd <= reach, px, np.nan)
        py = np.where(pd <= reach, py, np.nan)
        axes.plot(px, py, color=colour, linewidth=0.9, linestyle=style, zorder=2)
    # The figures: their lines, and each name beside its brightest star.
    index = {s["id"]: i for i, s in enumerate(stars)}
    for figure in data["figures"]:
        anchor = None
        line = _figure_ink(figure, ink)
        for a, b in figure["edges"]:
            ia, ib = index[a], index[b]
            if distance[ia] > reach or distance[ib] > reach:
                continue
            axes.plot([x[ia], x[ib]], [y[ia], y[ib]], color=line, linewidth=0.7, zorder=3)
            anchor = ia
        if anchor is None and figure["edges"]:
            first = index[figure["edges"][0][0]]
            anchor = first if distance[first] <= reach else None
        if anchor is not None:
            axes.text(x[anchor], y[anchor] - 4.0, plain(figure["name"]), ha="center", va="top", fontsize=6.5,
                      color=ink["text"], style="italic", zorder=5)
    colours = np.array([_star_ink(s, ink) for s in stars], dtype=object)
    axes.scatter(x[shown], y[shown], s=_size(mag[shown]), color=list(colours[shown]), linewidths=0, zorder=4)
    # The brightest stars by their own names, beside them (the figure's
    # name sits below its brightest star).
    for i, row in enumerate(stars):
        if row.get("name") and distance[i] <= reach:
            axes.text(x[i] + 2.5, y[i] + 1.0, plain(row["name"]), ha="left", va="bottom", fontsize=5.5,
                      color=ink["text"], zorder=5)
    star = pole_star(stars, north)
    if star is not None:
        i = index[star["id"]]
        axes.text(x[i] + 3.0, y[i] + 3.0, say(Text("Pole star"), language), fontsize=7, color=ink["text"],
                  weight="bold", zorder=5)
    title = Text("Northern sky") if north else Text("Southern sky")
    axes.text(0, reach + 9, say(title, language), ha="center", va="bottom", fontsize=11,
              color=ink["text"], weight="bold")


def _tonight(axes, world_dir: str, ink: Mapping[str, str], language: str, *, day, hour, lat, lon):
    from matplotlib.patches import Circle
    from .climograph import plain
    from .sky_observatory import view
    reading = view(world_dir, day=day, hour=hour, lat=lat, lon=lon, layer="stars")
    axes.set_aspect("equal")
    axes.set_xlim(-104, 104)
    axes.set_ylim(-104, 104)
    axes.axis("off")
    axes.add_patch(Circle((0, 0), 90, facecolor=ink["paper"], edgecolor=ink["rim"], linewidth=1.2, zorder=0))
    for ring in (30.0, 60.0):
        axes.add_patch(Circle((0, 0), ring, facecolor="none", edgecolor=ink["grid"], linewidth=0.5, zorder=1))
    # Looking up, north at the top and east to the left.
    def place(azimuth, altitude):
        r = 90.0 - np.degrees(np.asarray(altitude, dtype=float))
        a = np.asarray(azimuth, dtype=float)
        return -r * np.sin(a), r * np.cos(a)
    for word, azimuth in ((Text("N"), 0.0), (Text("E"), math.pi / 2), (Text("S"), math.pi), (Text("W"), 1.5 * math.pi)):
        px, py = place([azimuth], [math.radians(-8.0)])
        axes.text(px[0], py[0], say(word, language), ha="center", va="center", fontsize=9,
                  color=ink["text"], weight="bold")
    stars = {p["id"]: p for p in reading["stars"]}
    for figure in reading["constellations"]:
        drawn = None
        line = _figure_ink(figure, ink)
        for a, b in figure["edges"]:
            if a in stars and b in stars:
                ax_, ay_ = place([stars[a]["azimuth"], stars[b]["azimuth"]],
                                 [stars[a]["altitude"], stars[b]["altitude"]])
                axes.plot(ax_, ay_, color=line, linewidth=0.7, zorder=3)
                drawn = a
        if drawn is not None:
            nx, ny = place([stars[drawn]["azimuth"]], [stars[drawn]["altitude"]])
            axes.text(nx[0], ny[0] - 3.5, plain(figure["name"]), ha="center", va="top", fontsize=6.5,
                      color=ink["text"], style="italic", zorder=5)
    if stars:
        rows = [p for p in stars.values() if p["magnitude"] <= FAINTEST]
        sx, sy = place([p["azimuth"] for p in rows], [p["altitude"] for p in rows])
        axes.scatter(sx, sy, s=_size([p["magnitude"] for p in rows]), color=[_star_ink(p, ink) for p in rows],
                     linewidths=0, zorder=4)
    for moon in reading.get("moons") or []:
        if moon.get("altitude_deg", -1) > 0 and moon.get("azimuth") is not None:
            mx, my = place([moon["azimuth"]], [math.radians(moon["altitude_deg"])])
            axes.scatter(mx, my, s=90, color=ink["moon"], zorder=5)
            axes.text(mx[0] + 4, my[0], plain(moon.get("name") or ""), fontsize=7, color=ink["text"], zorder=5)
    if reading.get("local_sun_altitude_deg", -90) > -6:
        axes.text(0, -100, say(Text("The sun is up or the sky is still light at this hour; the stars are "
                                    "drawn as if it were dark."), language),
                  ha="center", va="top", fontsize=6.5, color=ink["text"])


def draw(world_dir: str, kind: str = "north", fmt: str = "svg", *, style: str = "print",
         language: str = "en", place: Optional[Mapping[str, Any]] = None, dpi: float = 200.0) -> bytes:
    """A star chart as SVG, PNG or PDF."""
    from .climograph import figure_bytes, new_figure, plain
    if kind not in KINDS:
        raise ValueError("A star chart is of the northern or southern sky, both, or tonight's sky")
    if style not in STYLES:
        raise ValueError("A star chart is drawn for print or as a night sky")
    if fmt not in FORMATS:
        raise ValueError("A star chart downloads as SVG, PNG or PDF")
    ink = INKS[style]
    world_name = _world_name(world_dir)
    if kind == "tonight":
        place = dict(place or {})
        figure = new_figure(6.0, 6.6)
        figure.set_facecolor(ink["paper"] if style == "night" else "#ffffff")
        axes = figure.add_axes((0.04, 0.06, 0.92, 0.82))
        _tonight(axes, world_dir, ink, language, day=place.get("day", 0), hour=place.get("hour", 0),
                 lat=place.get("lat", 0), lon=place.get("lon", 0))
        where = place.get("name") or (f"{abs(float(place.get('lat', 0))):.1f}°{'N' if float(place.get('lat', 0)) >= 0 else 'S'} "
                                      f"{abs(float(place.get('lon', 0))):.1f}°{'E' if float(place.get('lon', 0)) >= 0 else 'W'}")
        figure.text(0.5, 0.95, plain(say(Text("The sky over {place}", place=where), language)),
                    ha="center", fontsize=12, weight="bold", color=ink["text"])
        figure.text(0.5, 0.915, plain(say(Text("Day {day}, hour {hour} · {world}",
                                               day=int(float(place.get("day", 0))) + 1,
                                               hour=Figure(float(place.get('hour', 0)), ".1f"), world=world_name), language)),
                    ha="center", fontsize=8, color=ink["text"])
        return figure_bytes(figure, fmt, dpi)
    data = catalogue(world_dir)
    months = _month_ticks(data["cfg"])
    both = kind == "both"
    figure = new_figure(11.0 if both else 6.0, 6.6)
    figure.set_facecolor(ink["paper"] if style == "night" else "#ffffff")
    if both:
        _hemisphere(figure.add_axes((0.02, 0.08, 0.47, 0.82)), data, True, ink, language, months)
        _hemisphere(figure.add_axes((0.51, 0.08, 0.47, 0.82)), data, False, ink, language, months)
    else:
        _hemisphere(figure.add_axes((0.04, 0.08, 0.92, 0.82)), data, kind == "north", ink, language, months)
    figure.text(0.5, 0.955, plain(say(Text("Star chart of {world}", world=world_name), language)),
                ha="center", fontsize=12, weight="bold", color=ink["text"])
    figure.text(0.5, 0.045, say(Text("Right ascension in degrees round the rim; the numbered ticks are the "
                                     "months, where the sun stands on their first day."), language),
                ha="center", fontsize=6.5, color=ink["text"])
    figure.text(0.5, 0.02, say(Text("Solid line: the sun's path. Dashed line: the moon's."), language),
                ha="center", fontsize=6.5, color=ink["text"])
    return figure_bytes(figure, fmt, dpi)


def _world_name(world_dir: str) -> str:
    import os
    from .manifest import read_json
    try:
        name = (read_json(os.path.join(world_dir, "world.json")) or {}).get("name")
    except (OSError, ValueError):
        name = None
    if not name:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        name = ((summary.get("names") or {}).get("world")) if isinstance(summary.get("names"), Mapping) else None
    return " ".join(str(name or "this world").split())[:80]

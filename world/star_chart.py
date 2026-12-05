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
* **A wall poster** for a print shop: both hemispheres, a magnitude scale,
  a constellation key, and an optional inset with the system from above.
* **A handout** for the table: both skies with the author's constellations,
  named as one culture names them in its tongue (world/sky_lore.py), and
  their stories on the back.

A chart may name its figures as one culture does (``culture``), and may
pick one figure out (``figure``): it is drawn bold and named, the rest
faint, as the Compendium's page for a constellation shows it.

Charts are SVG (text kept as text), PNG or PDF, in print ink on paper or as a
night sky. Nothing is written.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

from .ui_text import Figure, Text, say

KINDS = ("north", "south", "both", "tonight", "handout")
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
              "grid": "#c8c8c8", "ecliptic": "#b8562a", "moon": "#3f6fa8", "rim": "#111111",
              "chosen": "#a3322a"},
    "night": {"paper": "#0d1526", "star": "#f4f1e6", "line": "#7d93b5", "text": "#e6e9f2",
              "grid": "#2c3a57", "ecliptic": "#e2a04a", "moon": "#9fc3ea", "rim": "#e6e9f2",
              "chosen": "#ffd37a"},
}
#: How long a story on a handout's back may run before it is cut, and how
#: many lines of story one page of the back holds.
HANDOUT_STORY_CHARACTERS = 900
HANDOUT_LINES_PER_PAGE = 64


def catalogue(world_dir: str, culture: Optional[str] = None) -> Dict[str, Any]:
    """The world's stars and figures in its equatorial frame, and the paths
    the sun and the dominant moon trace through them. With ``culture`` the
    figures are named as that culture names them."""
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
    if culture:
        from .sky_lore import names_in
        names = names_in(world_dir, culture)
        figures = [{**row, "name": names.get(str(row.get("id")), row["name"])} for row in figures]
    if cfg.world_shape == "flat":
        return {"cfg": cfg, "setup": setup, "stars": stars, "figures": figures,
                "ecliptic": None, "moon_path": None}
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
    if cfg.world_shape == "flat":
        return []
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
                months: List[Mapping[str, Any]], chosen: Optional[str] = None,
                *, poster_scale: Optional[float] = None):
    from .climograph import plain
    scale = poster_scale or 1.0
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
    axes.add_patch(Circle((0, 0), reach, facecolor=ink["paper"], edgecolor=ink["rim"], linewidth=1.2 * scale, zorder=0))
    # The grid: declination every 30 degrees, right ascension every 30.
    for ring in (30.0, 60.0, 90.0, 120.0):
        if ring <= reach:
            axes.add_patch(Circle((0, 0), ring, facecolor="none", edgecolor=ink["grid"],
                                  linewidth=(0.6 if ring != 90.0 else 1.0) * scale, zorder=1))
    # The degrees of right ascension stand just inside the rim and the
    # months outside it, as a printed planisphere sets its two scales: side
    # by side outside the rim, a month falling near a 30-degree mark printed
    # its number over the degrees ("8" on "180°").
    from matplotlib import patheffects
    halo = [patheffects.withStroke(linewidth=2.0 * scale, foreground=ink["paper"])]
    for step in range(0, 360, 30):
        gx, gy, _ = _project([step, step], [90.0 if north else -90.0, -CHART_REACH_DEG if north else CHART_REACH_DEG], north)
        axes.plot(gx, gy, color=ink["grid"], linewidth=0.5 * scale, zorder=1)
        lx, ly, _ = _project([step], [-(CHART_REACH_DEG - 6.0) if north else CHART_REACH_DEG - 6.0], north)
        axes.text(lx[0], ly[0], f"{step}°", ha="center", va="center", fontsize=5.5 * scale, color=ink["text"],
                  path_effects=halo, zorder=4.5)
    # The months on the rim, where the sun stands on their first day.
    for month in months:
        mx, my, _ = _project([month["ra"]], [-(CHART_REACH_DEG + 6.0) if north else CHART_REACH_DEG + 6.0], north)
        tx, ty, _ = _project([month["ra"]] * 2, [-(CHART_REACH_DEG - 1.0), -CHART_REACH_DEG] if north
                             else [CHART_REACH_DEG - 1.0, CHART_REACH_DEG], north)
        axes.plot(tx, ty, color=ink["ecliptic"], linewidth=1.0 * scale, zorder=2)
        axes.text(mx[0], my[0], month["label"], ha="center", va="center", fontsize=6.5 * scale,
                  color=ink["ecliptic"], weight="bold")
    for key, colour, style in (("ecliptic", ink["ecliptic"], "-"), ("moon_path", ink["moon"], (0, (4, 3)))):
        path = data.get(key)
        if path is None:
            continue
        pra, pdec = _radec(path)
        px, py, pd = _project(pra, pdec, north)
        px = np.where(pd <= reach, px, np.nan)
        py = np.where(pd <= reach, py, np.nan)
        axes.plot(px, py, color=colour, linewidth=0.9 * scale, linestyle=style, zorder=2)
    # The figures: their lines, and each name beside its brightest star.
    index = {s["id"]: i for i, s in enumerate(stars)}
    numbers = []
    for number, figure in enumerate(data["figures"], 1):
        anchor = None
        picked = chosen is not None and str(figure.get("id")) == str(chosen)
        faint = chosen is not None and not picked
        line = ink["chosen"] if picked else _figure_ink(figure, ink)
        for a, b in figure["edges"]:
            ia, ib = index[a], index[b]
            if distance[ia] > reach or distance[ib] > reach:
                continue
            axes.plot([x[ia], x[ib]], [y[ia], y[ib]], color=line, linewidth=(1.8 if picked else 0.7) * scale,
                      alpha=0.35 if faint else 1.0, zorder=3.5 if picked else 3)
            anchor = ia
        if anchor is None and figure["edges"]:
            first = index[figure["edges"][0][0]]
            anchor = first if distance[first] <= reach else None
        if anchor is not None and poster_scale is not None:
            numbers.append((number, x[anchor], y[anchor]))
        elif anchor is not None and not faint:
            axes.text(x[anchor], y[anchor] - 4.0, plain(figure["name"]), ha="center", va="top",
                      fontsize=8.5 if picked else 6.5, color=ink["chosen"] if picked else ink["text"],
                      style="italic", weight="bold" if picked else "normal", zorder=5)
    colours = np.array([_star_ink(s, ink) for s in stars], dtype=object)
    axes.scatter(x[shown], y[shown], s=_size(mag[shown]) * scale ** 2, color=list(colours[shown]), linewidths=0, zorder=4)
    # The brightest stars by their own names, beside them (the figure's
    # name sits below its brightest star).
    for i, row in enumerate(stars):
        if poster_scale is None and row.get("name") and distance[i] <= reach:
            axes.text(x[i] + 2.5, y[i] + 1.0, plain(row["name"]), ha="left", va="bottom", fontsize=5.5 * scale,
                      color=ink["text"], zorder=5)
    star = pole_star(stars, north)
    if star is not None and poster_scale is None:
        i = index[star["id"]]
        axes.text(x[i] + 3.0, y[i] + 3.0, say(Text("Pole star"), language), fontsize=7, color=ink["text"],
                  weight="bold", zorder=5)
    if poster_scale is not None:
        _poster_numbers(axes, numbers, ink, scale)
    title = Text("Northern sky") if north else Text("Southern sky")
    axes.text(0, reach + 9, say(title, language), ha="center", va="bottom", fontsize=11 * scale,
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
    flat = reading.get("flat_sheet")
    if (any(sun["visible"] for sun in flat["suns"]) if flat
            else reading.get("local_sun_altitude_deg", -90) > -6):
        axes.text(0, -100, say(Text("The sun is up or the sky is still light at this hour; the stars are "
                                    "drawn as if it were dark."), language),
                  ha="center", va="top", fontsize=6.5, color=ink["text"])


def draw(world_dir: str, kind: str = "north", fmt: str = "svg", *, style: str = "print",
         language: str = "en", place: Optional[Mapping[str, Any]] = None, dpi: float = 200.0,
         figure: Optional[str] = None, culture: Optional[str] = None, stories: bool = False) -> bytes:
    """A star chart as SVG, PNG or PDF. ``figure`` picks one constellation
    out; ``culture`` names the figures as it does; a ``handout`` carries the
    stories on its back when ``stories`` is asked for."""
    from .climograph import figure_bytes, new_figure, plain
    if kind == "handout":
        return _handout(world_dir, fmt, style=style, language=language, culture=culture, stories=stories,
                        dpi=dpi)
    chosen = figure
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
    data = catalogue(world_dir, culture)
    return _draw_catalogue(data, _month_ticks(data["cfg"]), world_name,
                           kind, fmt, style, language, dpi, chosen)


def _draw_catalogue(data, months, world_name, kind, fmt, style, language, dpi, chosen):
    from .climograph import figure_bytes, new_figure, plain
    ink = INKS[style]
    both = kind == "both"
    figure = new_figure(11.0 if both else 6.0, 6.6)
    figure.set_facecolor(ink["paper"] if style == "night" else "#ffffff")
    if both:
        _hemisphere(figure.add_axes((0.02, 0.08, 0.47, 0.82)), data, True, ink, language, months, chosen)
        _hemisphere(figure.add_axes((0.51, 0.08, 0.47, 0.82)), data, False, ink, language, months, chosen)
    else:
        _hemisphere(figure.add_axes((0.04, 0.08, 0.92, 0.82)), data, kind == "north", ink, language, months,
                    chosen)
    figure.text(0.5, 0.955, plain(say(Text("Star chart of {world}", world=world_name), language)),
                ha="center", fontsize=12, weight="bold", color=ink["text"])
    if months:
        figure.text(0.5, 0.045, say(Text("Right ascension in degrees round the rim; the numbered ticks are the "
                                     "months, where the sun stands on their first day."), language),
                ha="center", fontsize=6.5, color=ink["text"])
        figure.text(0.5, 0.02, say(Text("Solid line: the sun's path. Dashed line: the moon's."), language),
                ha="center", fontsize=6.5, color=ink["text"])
    return figure_bytes(figure, fmt, dpi)


def _story_pages(world_dir: str, culture: Optional[str], language: str) -> List[List[Dict[str, Any]]]:
    """The handout's back: each told constellation's name as the culture
    says it, what it means and its season, and its story, wrapped and laid
    over as many pages as it takes."""
    import textwrap
    from .sky_lore import SEASON_WORDS, constellations, excerpt
    lines: List[Dict[str, Any]] = []
    for row in constellations(world_dir):
        story = (row.get("lore") or {}).get("story")
        if not story:
            continue
        said = next((item for item in row["names"] if item["culture"] == culture), None)
        name = said["name"] if said else row["name"]
        heading = [name]
        if said and said.get("meaning"):
            heading.append(f"“{said['meaning']}”")
        if row.get("season"):
            heading.append(say(Text("rides highest in {season}", season=SEASON_WORDS[row["season"]]), language))
        block = [{"text": " · ".join(heading), "head": True}]
        for paragraph in excerpt(story, HANDOUT_STORY_CHARACTERS).split("\n"):
            block += [{"text": text, "head": False} for text in textwrap.wrap(paragraph, 96) or [""]]
        block.append({"text": "", "head": False})
        lines += block
    pages, page = [], []
    for line in lines:
        if len(page) >= HANDOUT_LINES_PER_PAGE:
            pages.append(page)
            page = []
        page.append(line)
    if page:
        pages.append(page)
    return pages


def _story_figure(page: List[Mapping[str, Any]], ink: Mapping[str, str], title: str):
    from .climograph import new_figure, plain
    sheet = new_figure(8.27, 11.69)
    sheet.set_facecolor(ink["paper"])
    sheet.text(0.5, 0.955, plain(title), ha="center", fontsize=13, weight="bold", color=ink["text"])
    y = 0.915
    for line in page:
        sheet.text(0.08, y, plain(line["text"]), ha="left", va="top", fontsize=9.5 if line["head"] else 8.2,
                   weight="bold" if line["head"] else "normal", color=ink["text"])
        y -= 0.0135
    return sheet


def _handout(world_dir: str, fmt: str, *, style: str, language: str, culture: Optional[str],
             stories: bool, dpi: float) -> bytes:
    """Both skies with the figures named as ``culture`` names them, and, when
    ``stories``, their stories on the back: further pages of a PDF, or below
    the chart in a PNG or SVG."""
    from .climograph import figure_bytes, new_figure, plain
    if style not in STYLES:
        raise ValueError("A star chart is drawn for print or as a night sky")
    if fmt not in FORMATS:
        raise ValueError("A star chart downloads as SVG, PNG or PDF")
    ink = INKS[style]
    world_name = _world_name(world_dir)
    data = catalogue(world_dir, culture)
    months = _month_ticks(data["cfg"])
    people = None
    if culture:
        from .calendar_designer import cultures
        people = next((row["name"] for row in cultures(world_dir) if row["id"] == culture), None)
    title = plain(say(Text("The night sky of {world}", world=world_name), language))
    subtitle = (say(Text("The constellations as the {people} name them", people=people), language) if people
                else say(Text("The constellations of {world}", world=world_name), language))
    pages = _story_pages(world_dir, culture, language) if stories else []
    back_title = say(Text("Stories in the stars"), language)
    if fmt == "pdf":
        import io
        import matplotlib
        from matplotlib.backends.backend_pdf import PdfPages
        front = _handout_front(data, months, ink, language, title, subtitle)
        buffer = io.BytesIO()
        with matplotlib.rc_context({"pdf.fonttype": 42}):
            with PdfPages(buffer, metadata={"Creator": "CartoVox"}) as pdf:
                pdf.savefig(front, facecolor=front.get_facecolor())
                for page in pages:
                    sheet = _story_figure(page, ink, back_title)
                    pdf.savefig(sheet, facecolor=sheet.get_facecolor())
        return buffer.getvalue()
    if not pages:
        return figure_bytes(_handout_front(data, months, ink, language, title, subtitle), fmt, dpi)
    # One picture: the chart above, the stories beneath it, a page's lines a block.
    lines = [line for page in pages for line in page]
    story_height = 0.16 * len(lines) + 0.8
    sheet = new_figure(11.0, 6.6 + story_height)
    sheet.set_facecolor(ink["paper"] if style == "night" else "#ffffff")
    total = 6.6 + story_height
    top = story_height / total
    _hemisphere(sheet.add_axes((0.02, top + 0.08 * 6.6 / total, 0.47, 0.82 * 6.6 / total)), data, True, ink,
                language, months)
    _hemisphere(sheet.add_axes((0.51, top + 0.08 * 6.6 / total, 0.47, 0.82 * 6.6 / total)), data, False, ink,
                language, months)
    sheet.text(0.5, 1 - 0.3 / total, title, ha="center", va="top", fontsize=12, weight="bold", color=ink["text"])
    sheet.text(0.5, 1 - 0.62 / total, plain(subtitle), ha="center", va="top", fontsize=8.5, color=ink["text"])
    y = top - 0.2 / total
    sheet.text(0.06, y, plain(back_title), ha="left", va="top", fontsize=11, weight="bold", color=ink["text"])
    y -= 0.4 / total
    for line in lines:
        sheet.text(0.06, y, plain(line["text"]), ha="left", va="top", fontsize=9 if line["head"] else 8,
                   weight="bold" if line["head"] else "normal", color=ink["text"])
        y -= 0.16 / total
    return figure_bytes(sheet, fmt, dpi)


def _handout_front(data, months, ink, language, title, subtitle):
    from .climograph import new_figure, plain
    sheet = new_figure(11.0, 6.6)
    sheet.set_facecolor(ink["paper"])
    _hemisphere(sheet.add_axes((0.02, 0.08, 0.47, 0.8)), data, True, ink, language, months)
    _hemisphere(sheet.add_axes((0.51, 0.08, 0.47, 0.8)), data, False, ink, language, months)
    sheet.text(0.5, 0.965, title, ha="center", va="top", fontsize=12, weight="bold", color=ink["text"])
    sheet.text(0.5, 0.925, plain(subtitle), ha="center", va="top", fontsize=8.5, color=ink["text"])
    if months:
        sheet.text(0.5, 0.03, say(Text("The numbered ticks are the months, where the sun stands on their first day."),
                              language), ha="center", fontsize=6.5, color=ink["text"])
    return sheet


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


def _poster_numbers(axes, numbers, ink, scale):
    """Space the printed constellation numbers and point back to their stars."""
    grid = np.arange(-108., 109., 12.)
    slots = [(x, y) for x in grid for y in grid if math.hypot(x, y) <= 105.]
    for number, x, y in numbers:
        xy = min(slots, key=lambda at: math.hypot(at[0] - x, at[1] - y))
        slots.remove(xy)
        axes.annotate(str(number), (x, y), xytext=xy, ha="center", va="center",
                      fontsize=6.1 * scale, weight="bold", color=ink["text"], zorder=6,
                      bbox={"boxstyle": "round,pad=0.11", "fc": ink["paper"],
                            "ec": ink["grid"], "lw": .3 * scale},
                      arrowprops={"arrowstyle": "-", "color": ink["line"], "lw": .4 * scale})


def _poster_details(world_dir, *, size="poster-24x36", page_width=None, page_height=None,
                    page_unit=None, colour="cmyk", language="en", orrery=False, day=0):
    from pathlib import Path

    from . import pdf_cmyk
    from .config import load_saved_config
    from .freshness import digest, input_stamp
    from .manifest import read_json
    from .sky_observatory import number, revision
    from .vector_map import clean_options, sheet_layout, vector_file_suffix

    options = clean_options(fmt="pdf", size=size, page_width=page_width, page_height=page_height,
                            page_unit=page_unit, colour=colour)
    if not options["page_mm"]:
        raise ValueError(Text("Choose an exact poster size."))
    root = Path(world_dir)
    config_file = root / "world_config.json"
    if not config_file.is_file() or not (root / "world_data.npz").is_file():
        raise FileNotFoundError(Text("A star chart needs a saved world."))
    year_day = 0.
    if orrery:
        cfg, _ = load_saved_config(read_json(config_file))
        if cfg.world_shape != "globe":
            raise ValueError(Text("Only a globe has an orrery: its sun does not circle a plane or a disc."))
        year_day = number(day, 0, cfg.year_length_days - 1e-9, "day")
    stamp = digest((revision(world_dir), input_stamp(world_dir, ("world.json", "world_summary.json"))))
    options.update(language=language, orrery=orrery, day=year_day, sky_stamp=stamp)
    layout = sheet_layout(options, 1.6, True)
    suffix = vector_file_suffix("pdf", options["edges"], options["colour"])
    target = root / "exports" / f"star_poster{suffix}.pdf"
    return options, layout, target, pdf_cmyk.available()


def poster_plan(world_dir, **options):
    """Use the same sheet plan and measured record as the vector map."""
    from .vector_map import sheet_preflight

    cleaned, layout, target, cmyk_available = _poster_details(world_dir, **options)
    predicted = {
        "format": "pdf", "size": cleaned["size"], "exact": True, "unit": cleaned["page_unit"],
        "edges": cleaned["edges"], "colour": cleaned["colour"], "vector_artwork": True,
        "width_in": round(layout["width"] / 72.0, 3), "height_in": round(layout["height"] / 72.0, 3),
        "orientation": layout["orientation"], "relief_dpi": None,
    }
    return {"predicted": predicted, "measured": sheet_preflight(target, cleaned),
            "cmyk_available": cmyk_available}


def _poster_figure(world_dir, options, layout):
    from matplotlib.lines import Line2D
    from .climograph import new_figure, plain
    from .orrery_chart import _table, poster_inset

    data = catalogue(world_dir)
    language = options["language"]
    ink = INKS["print"]
    width, height = layout["width"], layout["height"]
    scale = min(width / 800, height / 530)
    figure = new_figure(width / 72, height / 72)
    figure.set_facecolor(ink["paper"])
    title = plain(say(Text("Star chart of {world}", world=_world_name(world_dir)), language))
    figure.text(.035, .954, title, va="top", fontsize=min(25 * scale, width * .70 / len(title)),
                weight="bold", color=ink["text"])
    legend = [Line2D([0], [0], linestyle="none", marker="o", markeredgewidth=0,
                     markersize=float(np.sqrt(_size(magnitude))) * scale,
                     color=ink["star"], label=str(magnitude)) for magnitude in (0, 2, 4, 6)]
    guide = figure.legend(handles=legend, title=say(Text("Apparent magnitude"), language),
                          loc="upper right", bbox_to_anchor=(.969, .96), ncol=4,
                          frameon=False, borderaxespad=0, fontsize=9 * scale)
    guide.get_title().set_fontsize(9 * scale)

    upper_key = .251 if options["orrery"] else .201
    chart_bottom = upper_key + .036
    chart_height = .891 - chart_bottom
    months = _month_ticks(data["cfg"])
    for left, north in ((.026, True), (.508, False)):
        _hemisphere(figure.add_axes((left, chart_bottom, .466, chart_height)), data, north,
                    ink, language, months, poster_scale=scale)

    figure.text(.035, upper_key, say(Text("Constellations"), language), fontsize=11 * scale,
                weight="bold", color=ink["text"])
    labels = [(index, _figure_ink(row, ink), row["name"])
              for index, row in enumerate(data["figures"], 1)]
    if labels:
        _table(figure, labels, .035, upper_key - .021, .577 if options["orrery"] else .934,
               upper_key - .09, scale, columns=3 if options["orrery"] else 4)
    if options["orrery"]:
        poster_inset(figure, data["cfg"], data["setup"], options["day"], language, scale)
    line = Text("Right ascension is marked in degrees. The circles show declination.")
    if months:
        line = Text("Right ascension is marked in degrees. The circles show declination. Rim numbers mark the months.")
        figure.text(.035, .027, say(Text("Solid line: the sun's path. Dashed line: the moon's."), language),
                    fontsize=7.4 * scale, color=ink["text"])
    figure.text(.035, .048, say(line, language), fontsize=7.4 * scale, color=ink["text"])
    return figure


def export_poster(world_dir, **options):
    """Write the all-sky poster as a flat vector PDF and prove the finished file."""
    from .climograph import figure_bytes
    from .pdf_cmyk import UNAVAILABLE
    from .vector_map import PRINT_DPI, write_sheet_file

    cleaned, layout, target, cmyk_available = _poster_details(world_dir, **options)
    if cleaned["colour"] == "cmyk" and not cmyk_available:
        raise ValueError(UNAVAILABLE)
    payload = figure_bytes(_poster_figure(world_dir, cleaned, layout), "pdf", PRINT_DPI)
    facts = write_sheet_file(target, payload, cleaned, {
        "exact": True, "orientation": layout["orientation"], "unit": cleaned["page_unit"],
        "vector_artwork": True,
    })
    return {"path": str(target), "colour": cleaned["colour"], "preflight": facts}

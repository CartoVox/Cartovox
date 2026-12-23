"""A region world's own atlas book, and its players' copy.

The PDF atlas (world/pdf_atlas.py) binds the illustrated plates of a planet.
A region world lies on a planet nobody asked for, so its book is its own:

* the plates of its region (world/region_atlas.py): the whole region, each of
  its divisions and of the author's own regions marked for a plate, and the
  surroundings of its major towns;
* its climate: the region in climates, warmth, rainfall and what grows, each
  with its key under the map, and the year of its towns month by month;
* a gazetteer of the places, divisions and features on the region itself.

Nothing of the planet outside the region is on any page.

The players' copy (world/player_atlas.py) is the same book by the campaign's
rules. Places the party does not know, borders and roads whose category is
off, author landmarks and the author's own regions are left out of what is
drawn, and every pixel under the fog is covered whole before a sheet reaches
the disk, as the live player view covers it (world/region_share.py).

:func:`author_book` and :func:`player_book` say which sheets there are and
where each is kept; :meth:`Book.draw` draws the ones that are missing.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np

from . import campaign_fog
from . import large_maps as lm
from . import region_atlas as ra
from .region_share import HomeMap, home_map
from .ui_text import Joined, Text
from .windows_safe import replace_file

#: Names the book's own sheets' rules; a change draws them again.
ALGORITHM = "region-book-4"
#: The climate sheets in order: the view drawn and the sheet's title.
CLIMATE = (("koppen", Text("Climate")), ("temperature", Text("Warmth")),
           ("precipitation", Text("Rainfall")), ("biomes", Text("What grows")))
CLIMATE_SUBTITLES = {
    "koppen": Text("The climates of the region"),
    "temperature": Text("The mean temperature of the year"),
    "precipitation": Text("Rain and snow in a year"),
    "biomes": Text("Forest, field, marsh and bare ground"),
}
#: The towns whose year is charted, capital first.
MAX_CHARTS = 6
#: The players' whole sheets are framed on the ground they know: this many
#: times its extent, and only while that is less than this share of the region.
KNOWN_ROOM, KNOWN_MOST = 1.5, 0.8
#: Layers of a climate sheet: the ground's own colours, and where the towns are.
CLIMATE_LAYERS = ("coast", "rivers", "places", "furniture")
UNLETTERED = ("coast", "rivers", "borders", "symbols", "furniture")
#: Never on a players' plate: the author's pins.
PLAYER_LAYERS = tuple(name for name in lm.DEFAULT_LAYERS if name != "pins")
#: The paper of the key and of the ground under the fog: the atlas's own.
PAPER = (238, 228, 202)
INK, QUIET = (36, 28, 20), (109, 90, 69)
#: What a division is called in the running head of its plates.
SECTIONS = {"barony": "Baronies", "shire": "Shires", "province": "Provinces"}

_LOCKS: Dict[str, threading.Lock] = {}
_GUARD = threading.Lock()


class Stopped(Exception):
    """The drawing was stopped between two sheets, or inside one."""


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class Window:
    """Which places a plate of the region holds, for the gazetteer: its cells
    of the region's frame, clear of the plate's own edge."""

    INSET = 0.01

    def __init__(self, sheet: HomeMap, window: Sequence[int], shape: Tuple[int, int]):
        self.sheet = sheet
        r0, r1, c0, c1 = window
        self.box = (r0 / shape[0], r1 / shape[0], c0 / shape[1], c1 / shape[1])

    def holds(self, lat: float, lon: float) -> bool:
        u, v = self.sheet.at(float(lon), float(lat))
        top, bottom, left, right = self.box
        down, across = self.INSET * (bottom - top), self.INSET * (right - left)
        return (top + down <= v <= bottom - down) and (left + across <= u <= right - across)


class _Subject(ra.RegionWindow):
    """A window of the region that draws and letters only ``record``."""

    def __init__(self, book: "Book", plate: Mapping[str, Any], *, climate: bool = False):
        super().__init__(book.world_dir, book.sheet.rid, book.sheet.level, plate["window"],
                         name=str(plate["title"]))
        self._peoples = book.record
        self.book, self.climate = book, climate
        if book.campaign is not None:
            self.world_title = book.title

    def roads(self):
        return [] if self.climate else super().roads()

    def shown_names(self, names, layout):
        """Every name whose place the party has seen: a town by its own
        ground (it is on the plate only when they know it), a sea, a river or
        a province when all of its lettering stands on seen ground."""
        fog = self.book.fog
        if fog is None:
            return names
        kept = []
        for name in names:
            if name["kind"] == "place":
                kept.append(name)
                continue
            points = [((x, y)) for x0, y0, x1, y1 in name["boxes"]
                      for x in (x0, (x0 + x1) / 2, x1) for y in (y0, y1)]
            u = np.array([p[0] for p in points]) / layout.width
            v = np.array([p[1] for p in points]) / layout.height
            if self.book.seen_at(self.window_fractions, u, v).all():
                kept.append(name)
        return kept

    @property
    def window_fractions(self) -> Tuple[float, float, float, float]:
        base = self.finest.frame
        r0, c0 = self.offset
        return (r0 / base.h, (r0 + self.frame.h) / base.h, c0 / base.w, (c0 + self.frame.w) / base.w)


class Book:
    """The sheets of a region world's atlas, for its author or a campaign's
    players."""

    def __init__(self, sheet: HomeMap, *, campaign: Optional[Mapping[str, Any]] = None,
                 labelled: bool = True, folder: Optional[str] = None):
        from . import region_peoples as rp
        self.sheet, self.world_dir, self.campaign = sheet, sheet.dir, campaign
        self.labelled, self.folder = labelled, folder
        record = rp.read(sheet.dir, sheet.rid, sheet.level)
        self.region = ra.region_name(sheet.dir, sheet.rid)
        self.fog = None
        if campaign is not None:
            fog = campaign_fog.clean(campaign.get("fog") or campaign_fog.empty())
            self.fog = fog if fog.get("enabled") else None
            record = _known(sheet, record, campaign)
        self.title = self.region if campaign is None else str(campaign.get("player_title") or self.region)
        self.record = record
        self.shape = (int(record["frame"]["height"]), int(record["frame"]["width"]))
        from .region_views import revision
        self.stamp = _digest([ALGORITHM, revision(sheet.dir, sheet.rid, sheet.level),
                              lm._map_style(sheet.dir), ra.PLATE_PX, ra.TEXT_SCALE, self.title,
                              {key: record.get(key) for key in (
                                  "places", "roads", "divisions", "earth_features",
                                  "natural_regions", "own_regions")},
                              # The author's sheets name the world in the
                              # cartouche and carry their own pins.
                              None if campaign is not None else [lm._world_name(sheet.dir), _pins(sheet.dir)],
                              self.fog])
        self._sheets = self._list()

    # -- what is in it -------------------------------------------------------

    def _list(self) -> List[Dict[str, Any]]:
        out = []
        known = self._known_window()
        for row in ra.series(self.record, self.title):
            if self.fog is not None and not self._any_seen(row):
                continue
            kind = "home" if row["kind"] == "region" else row["kind"]
            section = {"home": "The region", "own_region": "Regions", "town": "Towns"}.get(
                kind, SECTIONS.get(str(self.record.get("term")), "Divisions"))
            row = dict(row)
            if kind == "home" and known is not None:
                row.update(window=known, subtitle=Text("The ground the party knows"))
            out.append({**row, "kind": kind, "section": section, "plate": row})
        whole = known or [0, self.shape[0], 0, self.shape[1]]
        for view, title in CLIMATE:
            out.append({"id": f"climate-{view}", "kind": "climate", "view": view, "title": title,
                        "subtitle": CLIMATE_SUBTITLES[view], "window": whole, "section": "Climate"})
        if self.labelled and self.chart_places():
            out.append({"id": "climate-year", "kind": "climate", "view": None, "window": whole,
                        "title": Text("The year in the towns"), "subtitle": "", "section": "Climate"})
        for number, row in enumerate(out):
            row["slug"] = f"{number:02d}-{row['id']}"
            row["path"] = self._path(row)
            row["file"] = os.path.basename(row["path"])
        return out

    def _known_window(self) -> Optional[List[int]]:
        """The part of the region its players' whole sheets show: the ground
        they know with room about it, rather than a small circle on an empty
        page. None without fog, with nothing known, or with most of it."""
        if self.fog is None:
            return None
        tall, wide = self.shape
        scale = min(1.0, 512 / max(tall, wide))
        seen = self.seen_pixels((0.0, 1.0, 0.0, 1.0), max(1, round(wide * scale)), max(1, round(tall * scale)))
        rows, cols = np.flatnonzero(seen.any(axis=1)), np.flatnonzero(seen.any(axis=0))
        if not rows.size:
            return None
        r0, r1 = rows[0] / seen.shape[0] * tall, (rows[-1] + 1) / seen.shape[0] * tall
        c0, c1 = cols[0] / seen.shape[1] * wide, (cols[-1] + 1) / seen.shape[1] * wide
        # Never closer than a town's own plate, and square, so the page is
        # used; at the map's edge it moves inward instead of being cut.
        side = max(KNOWN_ROOM * max(r1 - r0, c1 - c0), ra.TOWN_MIN_CELLS)
        if side >= KNOWN_MOST * min(tall, wide):
            return None
        side = int(round(side))
        top = int(round(min(max((r0 + r1 - side) / 2, 0), tall - side)))
        left = int(round(min(max((c0 + c1 - side) / 2, 0), wide - side)))
        return [top, top + side, left, left + side]

    def _path(self, row: Mapping[str, Any]) -> str:
        if self.campaign is None and self.labelled and row["kind"] != "climate":
            # The region atlas on the World tab shows the same plates, so
            # one picture serves both.
            return ra.plate_file(self.world_dir, self.sheet.rid, self.sheet.level, self.record, row["plate"])
        if self.folder is not None:
            return os.path.join(self.folder, f"{row['slug']}-{self.stamp}.png")
        folder = os.path.join(ra.atlas_dir(self.world_dir, self.sheet.rid, self.sheet.level),
                              "book" if self.labelled else "book-unlabelled")
        return os.path.join(folder, f"{row['id']}-{self.stamp}.png")

    def sheets(self) -> List[Dict[str, Any]]:
        """The book's sheets in order, as ``pdf_atlas.plate_sequence`` lists
        a planet's: with a numeral, and the size of one not drawn yet."""
        from .atlas_legend import roman
        rows = []
        for number, row in enumerate(self._sheets, 1):
            r0, r1, c0, c1 = row["window"]
            tall, wide = r1 - r0, c1 - c0
            k = ra.PLATE_PX / max(tall, wide)
            rows.append({**row, "title": str(row["title"]), "subtitle": str(row["subtitle"]),
                         "number": number, "numeral": roman(number),
                         "size": [max(1, round(wide * k)), max(1, round(tall * k))]})
        return rows

    def missing(self) -> List[Dict[str, Any]]:
        return [row for row in self._sheets if not os.path.isfile(row["path"])]

    def windows(self) -> Dict[str, Window]:
        """Each map sheet's window by file; a climate sheet is not cited."""
        return {row["file"]: Window(self.sheet, row["window"], self.shape)
                for row in self._sheets if row["kind"] != "climate"}

    def facts(self) -> Dict[str, Any]:
        """What the cover and the colophon say in place of the planet's."""
        from .manifest import read_json
        from .region_maps import spec_path
        spec = read_json(spec_path(self.world_dir, self.sheet.rid), {}) or {}
        return {"name": self.title, "grid": (self.shape[1], self.shape[0]), "region": True,
                "measured": bool(spec.get("earth_ground"))}

    def places(self) -> List[Dict[str, Any]]:
        """Every named place, division and feature on the region, in the
        gazetteer's own form, the largest first."""
        words = {"capital": "capital", "city": "city", "town": "town", "castle": "castle",
                 "village": "village", "hamlet": "hamlet"}
        rows = []

        def add(row, kind, source, at=None):
            lat, lon = row.get("lat"), row.get("lon")
            if lat is None or lon is None:
                u, v = at or row.get("at") or (None, None)
                if u is None:
                    return
                lons, lats = self.sheet.ground(np.array([u]), np.array([v]))
                lat, lon = float(np.ravel(lats)[0]), float(np.ravel(lons)[0])
            if not self.sheet.holds(lon, lat) or not self._seen_place(lon, lat):
                return
            rows.append({"id": str(row.get("id")), "source": source, "name": str(row["name"]).strip(),
                         "kind": kind, "lat": float(lat), "lon": float(lon), "priority": (len(rows), 0)})

        record = self.record
        for row in record.get("divisions") or []:
            add(row, str(record.get("term") or "division"), "divisions", row.get("label_at"))
        for key in ("own_regions", "natural_regions"):
            for row in record.get(key) or []:
                cell = row.get("label_cell")
                add(row, "region", "regions",
                    None if cell is None else ((cell[1] + 0.5) / self.shape[1], (cell[0] + 0.5) / self.shape[0]))
        for row in record.get("earth_features") or []:
            cell = row.get("cell")
            add(row, str(row.get("feature_kind") or row.get("kind") or "feature").replace("_", " "), "features",
                None if cell is None else ((cell[1] + 0.5) / self.shape[1], (cell[0] + 0.5) / self.shape[0]))
        for row in sorted(record.get("places") or [], key=lambda p: (int(p.get("rank") or 0), str(p["id"]))):
            add(row, words.get(row.get("class"), "settlement"), "cities")
        return [row for row in rows if row["name"]]

    def chart_places(self) -> List[Mapping[str, Any]]:
        order = ra.MAJOR_CLASSES
        towns = sorted((p for p in self.record.get("places") or [] if p.get("class") in order),
                       key=lambda p: (order.index(p["class"]), int(p.get("rank") or 0), p["id"]))
        return towns[:MAX_CHARTS]

    # -- the fog -------------------------------------------------------------

    def seen_at(self, box: Sequence[float], u: np.ndarray, v: np.ndarray) -> np.ndarray:
        """Whether the party sees each point ``(u, v)`` of a plate, given as
        fractions of the plate, which shows ``box`` of the region."""
        if self.fog is None:
            return np.ones(len(u), dtype=bool)
        top, bottom, left, right = box
        out = np.zeros(len(u), dtype=bool)
        for index, (across, down) in enumerate(zip(left + np.asarray(u) * (right - left),
                                                   top + np.asarray(v) * (bottom - top))):
            lon, lat = self.sheet.ground(np.array([across]), np.array([down]))
            out[index] = campaign_fog.visible(self.fog, float(np.ravel(lon)[0]), float(np.ravel(lat)[0]),
                                              self.sheet.radius_km)
        return out

    def _seen_place(self, lon: float, lat: float) -> bool:
        return self.fog is None or campaign_fog.visible(self.fog, lon, lat, self.sheet.radius_km)

    def seen_pixels(self, box: Sequence[float], width: int, height: int, y0: int = 0,
                    rows: Optional[int] = None) -> np.ndarray:
        """Which pixels of a plate ``width`` by ``height`` the party sees, for
        ``rows`` of them from ``y0``: each by the ground at its centre."""
        rows = height - y0 if rows is None else rows
        top, bottom, left, right = box
        lon, lat = self.sheet.ground(left + (np.arange(width) + 0.5) / width * (right - left),
                                     top + (np.arange(y0, y0 + rows) + 0.5) / height * (bottom - top))
        return campaign_fog.raster_visibility(self.fog, width, rows, self.sheet.radius_km,
                                              longitudes=lon, latitudes=lat)

    def _any_seen(self, row: Mapping[str, Any]) -> bool:
        """Whether any of a plate's own ground is out of the fog: a province
        by its outline, not by the corner of a neighbour its frame shows."""
        r0, r1, c0, c1 = row["window"]
        box = (r0 / self.shape[0], r1 / self.shape[0], c0 / self.shape[1], c1 / self.shape[1])
        seen = self.seen_pixels(box, 96, 96)
        if row["kind"] == "division":
            from matplotlib.path import Path
            outline = next(d for d in self.record["divisions"] if d["id"] == row["feature"])["outline"]
            u = box[2] + (np.arange(96) + 0.5) / 96 * (box[3] - box[2])
            v = box[0] + (np.arange(96) + 0.5) / 96 * (box[1] - box[0])
            points = np.stack(np.meshgrid(u, v), axis=-1).reshape(-1, 2)
            inside = np.zeros(len(points), dtype=bool)
            for ring in outline:
                if len(ring) >= 3:
                    inside |= Path(np.asarray(ring, dtype=float)).contains_points(points)
            seen = seen & inside.reshape(96, 96)
        return bool(seen.any())

    def _veil(self, box: Sequence[float]) -> Optional[Callable]:
        if self.fog is None:
            return None

        def veil(band: np.ndarray, y0: int, layout) -> None:
            band[~self.seen_pixels(box, layout.width, layout.height, y0, band.shape[0])] = PAPER
        return veil

    # -- drawing -------------------------------------------------------------

    def draw(self, *, progress: Callable[[float, Any], None] = lambda *_a: None,
             stop: Callable[[], bool] = lambda: False,
             done: Callable[[Mapping[str, Any]], None] = lambda _row: None,
             only: Optional[str] = None) -> int:
        """Draw every sheet that is not kept yet (or the one named ``only``);
        how many were drawn."""
        rows = [row for row in self.missing() if only in (None, row["id"])]
        for index, row in enumerate(rows):
            if stop():
                raise Stopped("Stopped")
            words = Text("Drawing atlas sheet {number} of {total}: {title}",
                         number=index + 1, total=len(rows), title=row["title"])
            progress(index / len(rows), words)
            with _GUARD:
                lock = _LOCKS.setdefault(row["path"], threading.Lock())
            with lock:
                if not os.path.isfile(row["path"]):
                    try:
                        self._draw(row, lambda f, _w: progress((index + f) / len(rows), words), stop)
                    except lm.LargeMapStopped as exc:
                        raise Stopped("Stopped") from exc
            done(row)
        self._prune(rows)
        return len(rows)

    def _prune(self, drawn: Sequence[Mapping[str, Any]]) -> None:
        """Remove the book's older pictures of the sheets drawn now."""
        if self.folder is not None:
            return
        for row in drawn:
            folder, name = os.path.split(row["path"])
            if os.path.basename(folder) not in ("book", "book-unlabelled"):
                continue
            for other in os.listdir(folder):
                if other.startswith(f"{row['id']}-") and other != name:
                    try:
                        os.remove(os.path.join(folder, other))
                    except OSError:
                        pass

    def _draw(self, row: Mapping[str, Any], progress, stop) -> None:
        if row["id"] == "climate-year":
            self._draw_year(row["path"])
            return
        plate = {**row, "kind": "region" if row["kind"] in ("home", "climate") else row["kind"]}
        if self.campaign is None and self.labelled and row["kind"] != "climate":
            ra.plate_png(self.world_dir, self.sheet.rid, self.sheet.level, row["id"], progress=progress)
            return
        climate = row["kind"] == "climate"
        subject = _Subject(self, plate, climate=climate)
        layers = CLIMATE_LAYERS if climate else PLAYER_LAYERS if self.campaign is not None else None
        if not self.labelled:
            layers = [name for name in layers or UNLETTERED if name in UNLETTERED]
        temporary = f"{row['path']}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            ra._draw(self.world_dir, self.sheet.rid, self.sheet.level, self.record, plate, temporary,
                     progress, subject=subject, view=row.get("view"), layers=layers,
                     veil=self._veil(subject.window_fractions), stop=stop)
            if climate:
                self._add_key(temporary, row["view"])
            replace_file(temporary, row["path"])
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)

    def _fonts(self):
        from PIL import ImageFont
        from .pdf_atlas import _font_properties
        faces = _font_properties(self.world_dir, enforce_embed=False)
        held: Dict[Tuple[str, int], Any] = {}

        def font(face: str, size: int):
            if (face, size) not in held:
                held[face, size] = ImageFont.truetype(faces[face].get_file(), size)
            return held[face, size]
        return font

    def key(self, view: str) -> Dict[str, Any]:
        """A climate sheet's key: for the players, only what lies on ground
        they have seen."""
        from . import continent_views as cv
        from . import region_views as rv
        rid, level = self.sheet.rid, self.sheet.level
        if view == "precipitation":
            fields = rv._whole_first_step(self.world_dir, rid, level, ("precip_annual", "land"))
            land = np.asarray(fields["land"], dtype=bool)
            if self.fog is not None:
                land = land & self.seen_pixels((0.0, 1.0, 0.0, 1.0), land.shape[1], land.shape[0])
            rain = np.asarray(fields["precip_annual"])[land]
            # A little beyond what the first step holds: the finer ones vary.
            return {**rv.region_key(self.world_dir, rid, level, view),
                    "rain_mm": [float(rain.min()) * 0.95, float(rain.max()) * 1.05] if rain.size else None}
        if self.fog is None or view in cv.STRETCHED:
            return rv.region_key(self.world_dir, rid, level, view)
        names = cv.key_fields(view, None)
        fields = dict(rv._whole_first_step(self.world_dir, rid, level, list(
            rv._view_names(view, None, world_dir=self.world_dir)) if any(n.startswith("_") for n in names) else names))
        land = np.asarray(fields["land"], dtype=bool)
        seen = self.seen_pixels((0.0, 1.0, 0.0, 1.0), land.shape[1], land.shape[0])
        return cv.native_key(view, None, {**fields, "land": land & seen})

    def _add_key(self, path: str, view: str) -> None:
        """Set the sheet's key under its map, on the atlas's paper."""
        from PIL import Image, ImageDraw
        with Image.open(path) as opened:
            sheet = opened.convert("RGB")
        band = key_band(sheet.width, self.key(view), self._fonts())
        if band is None:
            return
        image = Image.new("RGB", (sheet.width, sheet.height + band.height), PAPER)
        image.paste(sheet, (0, 0))
        image.paste(band, (0, sheet.height))
        ImageDraw.Draw(image).line([(0, sheet.height), (sheet.width, sheet.height)], fill=QUIET, width=2)
        image.save(path, format="PNG")

    def _draw_year(self, path: str) -> None:
        """The towns' months: a climate chart each, two across."""
        import io
        from PIL import Image
        from .climograph import draw
        charts = []
        for place in self.chart_places():
            chart = town_year(self.sheet, place)
            if chart is not None:
                charts.append(Image.open(io.BytesIO(draw(chart, "png", dpi=182.0))).convert("RGB"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        gap = 40
        if not charts:
            image = Image.new("RGB", (ra.PLATE_PX, ra.PLATE_PX // 2), PAPER)
        else:
            across = 1 if len(charts) == 1 else 2
            wide, tall = charts[0].size
            down = (len(charts) + across - 1) // across
            image = Image.new("RGB", (across * wide + (across + 1) * gap, down * tall + (down + 1) * gap), PAPER)
            for index, chart in enumerate(charts):
                image.paste(chart, (gap + index % across * (wide + gap), gap + index // across * (tall + gap)))
        temporary = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        image.save(temporary, format="PNG")
        replace_file(temporary, path)


def town_year(sheet: HomeMap, place: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """A town's months (world/climograph.py) at the temperature and rainfall
    its own ground has on the region map, which is finer than the planet's."""
    from .climograph import climograph
    from .region_views import read_cell
    chart = climograph(sheet.dir, place["lat"], place["lon"], str(place["name"]))
    if not chart.get("available"):
        return None
    cell = read_cell(sheet.dir, sheet.rid, sheet.level, *place["at"])
    if not cell.get("land"):
        return chart
    shift = cell["temperature_c"] - chart["year"]["temperature_c"]
    rain = cell["precipitation_mm"] / chart["year"]["rain_mm"] if chart["year"]["rain_mm"] > 0 else 1.0
    months = [{**month, "rain_mm": round(month["rain_mm"] * rain, 1),
               **{key: round(month[key] + shift, 1) for key in (
                   "temperature_c", "high_c", "low_c", "warmest_day_c", "coldest_night_c")}}
              for month in chart["months"]]
    for month in months:
        month["dry"] = month["rain_mm"] < 2.0 * month["temperature_c"]
    year = {**chart["year"], "temperature_c": cell["temperature_c"], "rain_mm": cell["precipitation_mm"],
            "dry_months": sum(1 for month in months if month["dry"])}
    return {**chart, "months": months, "year": year, "koppen": cell.get("koppen") or chart.get("koppen")}


def key_rows(key: Mapping[str, Any]) -> List[Tuple[str, str]]:
    """A key's swatches as (colour, words)."""
    if key.get("legend") == "precipitation":
        from .render import PRECIPITATION_BOUNDS_MM, PRECIPITATION_COLORS, PRECIPITATION_OVER_COLOR
        bounds = [int(value) for value in PRECIPITATION_BOUNDS_MM]
        rows = [(colour, f"{low:,}–{high:,} mm", low, high)
                for colour, low, high in zip(PRECIPITATION_COLORS, bounds, bounds[1:])]
        rows.append((PRECIPITATION_OVER_COLOR, f"over {bounds[-1]:,} mm", bounds[-1], float("inf")))
        least, most = key.get("rain_mm") or (0.0, float("inf"))
        return [(colour, words) for colour, words, low, high in rows if high > least and low <= most]
    rows = []
    for colour, label, *values in key.get("entries") or []:
        words = str(label)
        if values and isinstance(values[0], Mapping):
            words = words.format(**values[0])
        rows.append((str(colour), words))
    scale = key.get("value_scale") or {}
    rows += [(str(row["colour"]), str(row["label"])) for row in scale.get("swatches") or []]
    return rows


def _ticks(low: float, high: float) -> List[float]:
    """Round values along a scale, about six of them."""
    span = high - low
    if span <= 0:
        return [low]
    power = 10.0 ** np.floor(np.log10(span / 6.0))
    step = next(power * k for k in (1, 2, 5, 10) if span / (power * k) <= 7)
    return [round(k * step, 10) for k in range(int(np.ceil(low / step - 1e-9)),
                                               int(np.floor(high / step + 1e-9)) + 1)]


def key_band(width: int, key: Mapping[str, Any], font):
    """The key as a strip of paper ``width`` pixels wide, or None when the
    view has none."""
    from PIL import Image, ImageDraw
    rows, scale = key_rows(key), key.get("value_scale")
    if not rows and not scale:
        return None
    size, line, pad = 34, 58, 44
    face = font("body", size)
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    column = max([int(probe.textlength(words, font=face)) for _c, words in rows] or [0]) + 74 + pad
    columns = max(1, min(4, (width - 2 * pad) // max(column, 1)))
    down = (len(rows) + columns - 1) // columns
    bar = 112 if scale else 0
    band = Image.new("RGB", (width, 2 * pad + bar + down * line), PAPER)
    pen = ImageDraw.Draw(band)
    if scale:
        colours = [tuple(int(str(c).lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) for c in scale["gradient"]]
        length = min(width - 2 * pad, 1400)
        stops = np.linspace(0.0, 1.0, len(colours))
        at = np.linspace(0.0, 1.0, length)
        strip = np.stack([np.interp(at, stops, [c[i] for c in colours]) for i in range(3)], axis=-1)
        band.paste(Image.fromarray(np.broadcast_to(strip.astype(np.uint8), (40, length, 3)).copy()), (pad, pad))
        pen.rectangle([pad, pad, pad + length - 1, pad + 39], outline=QUIET, width=2)
        low, high = float(scale["minimum"]), float(scale["maximum"])
        unit = str(scale.get("unit") or "")
        for value in _ticks(low, high):
            x = pad + (value - low) / max(high - low, 1e-9) * (length - 1)
            pen.line([(x, pad + 40), (x, pad + 50)], fill=QUIET, width=2)
            words = f"{value:,.10g} {unit}".strip().replace("-", "−")
            half = probe.textlength(words, font=face) / 2
            pen.text((min(max(x, pad + half), width - pad - half), pad + 56), words,
                     font=face, fill=INK, anchor="ma")
    wide = (width - 2 * pad) // columns
    for index, (colour, words) in enumerate(rows):
        x, y = pad + index // down * wide, pad + bar + index % down * line
        pen.rectangle([x, y, x + 54, y + 36], fill=colour, outline=QUIET, width=2)
        pen.text((x + 74, y + 18), words, font=face, fill=INK, anchor="lm")
    return band


def _pins(world_dir: str) -> Any:
    """What the author's plates draw besides the region's own record."""
    from .manifest import read_json
    return _digest(read_json(os.path.join(world_dir, "overrides.json"), {}))


def _known(sheet: HomeMap, record: Mapping[str, Any], campaign: Mapping[str, Any]) -> Dict[str, Any]:
    """The region's record with only what the campaign shows its players,
    its names placed again for what is left."""
    from .region_peoples import _labels
    marks = sheet.marks(campaign)
    known: Set[str] = {str(row["id"]) for row in marks["places"]}
    names = {str(row["name"]) for row in marks["places"]}
    divisions = [{**row, "seat_name": row.get("seat_name") if (
        str(row.get("seat")) in known or row.get("seat_name") in names) else None} for row in marks["divisions"] or []]
    out = {**record, "places": list(marks["places"]), "roads": list(marks["roads"] or []),
           "crossings": list(marks["crossings"] or []), "divisions": divisions,
           # The author's own regions and what lies underground are theirs.
           "own_regions": [], "underworld_features": []}
    out["labels"] = _labels(out)
    return out


# ---------------------------------------------------------------------------
# The two books
# ---------------------------------------------------------------------------

def author_book(world_dir: str, *, labelled: bool = True) -> Optional[Book]:
    """The atlas of a region world, or None for every other world, whose
    book is its planet's plates."""
    sheet = home_map(world_dir)
    if sheet is None:
        return None
    from .region_peoples import PeoplesNotBuilt
    try:
        return Book(sheet, labelled=labelled)
    except (PeoplesNotBuilt, OSError, ValueError, KeyError):
        return None


def player_book(world_dir: str, campaign: Mapping[str, Any], folder: str) -> Optional[Book]:
    """The same atlas with only what a campaign shows its players, its
    sheets kept in ``folder``; None for a world that is not a region."""
    sheet = home_map(world_dir)
    return None if sheet is None else Book(sheet, campaign=campaign, folder=folder)


def sheet_path(world_dir: str, name: str) -> Optional[str]:
    """The picture of the author's sheet kept under ``name``, drawn first if
    need be; None when the atlas of now has no such sheet."""
    for labelled in (True, False):
        book = author_book(world_dir, labelled=labelled)
        if book is None:
            return None
        row = next((row for row in book.sheets() if row["file"] == name), None)
        if row is not None:
            book.draw(only=row["id"])
            return row["path"]
    return None


def freshness(sheets: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The book's sheets as ``atlas_freshness.freshness`` tells a planet's.
    A sheet is kept under what it is drawn from, so it is current or not
    drawn yet, never older."""
    rows = [{"file": row["file"], "title": row["title"], "saved_at": None, "revision": None,
             **({"status": "current", "reason": "Matches the saved drawing inputs."}
                if os.path.isfile(row["path"]) else
                {"status": "not_drawn", "reason": "Drawn when the atlas is exported."})} for row in sheets]
    waiting = sum(row["status"] == "not_drawn" for row in rows)
    return {"status": "current", "plates": rows, "current": True, "not_drawn": waiting,
            "can_refresh": False,
            "message": ("The atlas shows this region: its sheets are drawn as the PDF is made." if waiting
                        else "Saved sheets match the current drawing inputs.")}


def contents(sheets: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """What the book holds and whether it is drawn, for the Print dialog."""
    def count(kinds, one, many):
        number = sum(row["kind"] in kinds for row in sheets)
        return [one if number == 1 else Text(many, count=number)] if number else []

    waiting = sum(not os.path.isfile(row["path"]) for row in sheets)
    return {
        "sheets": Joined([Text("the whole region"),
                          *count(("division", "own_region"), Text("1 division"), "{count} divisions"),
                          *count(("town",), Text("1 town"), "{count} towns"),
                          *count(("climate",), Text("1 climate sheet"), "{count} climate sheets")], " · "),
        "to_draw": waiting,
        "message": Text("This atlas is of your region. Its sheets are drawn and up to date.") if not waiting else
        Text("This atlas is of your region. 1 sheet still has to be drawn, so the download takes a little longer.")
        if waiting == 1 else
        Text("This atlas is of your region. {count} sheets still have to be drawn, so the first download takes a "
             "few minutes.", count=waiting)}

"""Atlas plates of a region map (docs/region-worlds.md, phase R5).

A region world's atlas is a series of plates of its own region, in this
order: the whole region; each of its divisions (its baronies, shires or
provinces, world/region_peoples.py); and the surroundings of each of its
major towns. Each plate is drawn by the very-large-map renderer
(world/large_maps.py) over a window of the region's finest frame, so it
has the same cartography as a large map export of the region: its fields
in their own colours, the coast, rivers, the divisions' borders, roads,
map symbols, the region's names, a title cartouche with scale bars and a
north arrow. A division's plate outlines the division in the atlas's
carmine, as the world atlas outlines a regional plate's realm.

* :func:`series` -- the plates and their windows, a pure function of the
  region's frame and its peoples record;
* :func:`plate_png` -- one plate drawn (or read back), and its thumbnail.

The pictures are a derived cache, ``regions/<id>/<level>/atlas/``, named by
everything they are drawn from; nothing else is written.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import large_maps as lm
from .ui_text import Text, language as interface_language, messages, say
from .windows_safe import replace_file

#: Names the plates' rules; a change redraws every plate.
ALGORITHM = "region-atlas-2"  # 2: a disc's coast and reefs stop at its rim
ATLAS_DIR = "atlas"
#: A plate's long side and its thumbnail's, pixels.
PLATE_PX = 2400
THUMB_PX = 480
#: Names and symbols twice their size on screen: a plate is read whole.
TEXT_SCALE = 2.0
#: Margin round a division, as a share of its larger side; the narrowest a
#: plate may be against its long side.
DIVISION_MARGIN = 0.08
MIN_ASPECT = 0.62
#: A town's surroundings: about this many km across, but never fewer than
#: :data:`TOWN_MIN_CELLS` cells nor more than :data:`TOWN_MAX_SHARE` of the
#: region's side.
TOWN_KM = 12.0
TOWN_MIN_CELLS = 96
TOWN_MAX_SHARE = 0.5
#: The classes that are a region's major towns, and how many get a plate.
MAJOR_CLASSES = ("capital", "city", "town")
MAX_TOWNS = 12
#: The view plates are drawn in, the first the region has.
VIEWS = ("natural_colour", "relief")
#: The division outline: ink and width (pixels at a 1,000-pixel plate).
SUBJECT_INK = "rgba(176, 28, 46, 0.9)"
SUBJECT_WIDTH = 2.6

_LOCKS: Dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
#: The symbol fields of the region drawn last, kept for its next plates.
_SYMBOLS: Dict[str, Any] = {}
_SYMBOLS_LOCK = threading.Lock()


class PlateNotFound(KeyError):
    """No plate of that id in this region's atlas."""


# ---------------------------------------------------------------------------
# The series and its windows
# ---------------------------------------------------------------------------

def _fit(window: Sequence[float], width: int, height: int,
         min_aspect: float = MIN_ASPECT) -> Tuple[int, int, int, int]:
    """A window ``[r0, r1, c0, c1]`` (cells, floats) grown about its centre
    to at least ``min_aspect`` of its long side, then moved inside the frame
    (and cut to it when larger), as whole cells."""
    r0, r1, c0, c1 = (float(v) for v in window)
    rows, cols = max(r1 - r0, 1.0), max(c1 - c0, 1.0)
    long_side = max(rows, cols)
    rows, cols = max(rows, long_side * min_aspect), max(cols, long_side * min_aspect)
    rows = min(max(int(math.ceil(rows)), 1), int(height))
    cols = min(max(int(math.ceil(cols)), 1), int(width))
    top = int(round((r0 + r1) / 2.0 - rows / 2.0))
    left = int(round((c0 + c1) / 2.0 - cols / 2.0))
    top = min(max(top, 0), int(height) - rows)
    left = min(max(left, 0), int(width) - cols)
    return top, top + rows, left, left + cols


def division_window(division: Mapping[str, Any], width: int, height: int
                    ) -> Tuple[int, int, int, int]:
    """The cells a division's plate shows: its outline's box with a margin."""
    points = np.asarray([p for ring in division.get("outline") or [] for p in ring], dtype=float)
    if not len(points):
        raise ValueError(f"{division.get('id')} has no outline")
    x0, y0 = points.min(axis=0)
    x1, y1 = points.max(axis=0)
    pad = DIVISION_MARGIN * max((x1 - x0) * width, (y1 - y0) * height)
    return _fit((y0 * height - pad, y1 * height + pad, x0 * width - pad, x1 * width + pad),
                width, height)


def town_window(place: Mapping[str, Any], width: int, height: int, cell_km: float
                ) -> Tuple[int, int, int, int]:
    """The cells a town's plate shows: a square of its surroundings."""
    side = max(TOWN_KM / cell_km, TOWN_MIN_CELLS)
    side = min(side, TOWN_MAX_SHARE * max(width, height))
    fx, fy = place["at"]
    r, c = fy * height, fx * width
    return _fit((r - side / 2, r + side / 2, c - side / 2, c + side / 2), width, height, 1.0)


def _division_subtitle(term: str, name: str, seat: Optional[str]) -> Text:
    """"A barony of Elsmere, held from Hollin", said in any interface
    language (world/ui_text.py): one message per kind of division, so each
    language can give the noun its own grammar."""
    of = {"barony": Text("A barony of {name}", name=name),
          "shire": Text("A shire of {name}", name=name),
          "province": Text("A province of {name}", name=name)}.get(term)
    if of is None:
        of = Text("A division of {name}", name=name)
    return Text("{division}, held from {seat}", division=of, seat=seat) if seat else of


#: What a town's plate is of, by its class.
_TOWN_SUBTITLES = {"capital": Text("The capital and its surroundings"),
                   "city": Text("The city and its surroundings"),
                   "town": Text("The town and its surroundings")}


def series(record: Mapping[str, Any], name: str) -> List[Dict[str, Any]]:
    """The region's plates in order, each with its window of the finest
    frame (``[r0, r1, c0, c1]``) and what it is of. A subtitle is English
    that remembers its message, so it is said in the reader's language."""
    width, height = int(record["frame"]["width"]), int(record["frame"]["height"])
    cell_km = float(record["frame"]["cell_km"])
    term = str(record.get("term") or "division")
    # A wild land (Create's None/wild) has no divisions or towns of its
    # own: its atlas is the one plate, and says why.
    whole = Text("The whole region, a wild land with no towns") if record.get("wild") \
        else Text("The whole region")
    plates = [{"id": "region", "kind": "region", "title": name,
               "subtitle": whole, "window": [0, height, 0, width]}]
    for division in record.get("divisions") or []:
        if not division.get("outline"):
            continue
        plates.append({"id": f"division-{division['id']}", "kind": "division",
                       "title": division["name"],
                       "subtitle": _division_subtitle(term, name, division.get("seat_name")),
                       "feature": division["id"],
                       "window": list(division_window(division, width, height))})
    # A plate for each region of the author's own they marked for one
    # (world/own_region_maps.py), framed on its ground here and outlined.
    for row in record.get("own_regions") or []:
        if not row.get("plate") or not row.get("outline"):
            continue
        plates.append({"id": f"own-{row['id']}", "kind": "own_region", "title": row["name"],
                       "subtitle": Text("A region of your own in {name}", name=name),
                       "feature": row["id"], "shape": row.get("digest"),
                       "window": list(division_window(row, width, height))})
    towns = sorted((p for p in record.get("places") or [] if p.get("class") in MAJOR_CLASSES),
                   key=lambda p: (MAJOR_CLASSES.index(p["class"]), int(p.get("rank") or 0), p["id"]))
    for place in towns[:MAX_TOWNS]:
        plates.append({"id": f"town-{place['id']}", "kind": "town", "title": place["name"],
                       "subtitle": _TOWN_SUBTITLES[place["class"]],
                       "feature": place["id"],
                       "window": list(town_window(place, width, height, cell_km))})
    for plate in plates:
        r0, r1, c0, c1 = plate["window"]
        plate["size_km"] = [round((c1 - c0) * cell_km, 2), round((r1 - r0) * cell_km, 2)]
    return plates


# ---------------------------------------------------------------------------
# Drawing a plate
# ---------------------------------------------------------------------------

class RegionWindow(lm.RegionSubject):
    """A window of a region map's finest frame, exported as a map of its
    own: the same fields, rivers, borders, roads, symbols and names, on a
    frame that is that part of the region's (the same projection)."""

    #: Symbols are placed on the finest step no larger than this: a plate is
    #: a few thousand pixels, and the fields stay small enough to keep.
    VECTOR_CELLS = 1024

    def __init__(self, world_dir: str, rid: str, level: str, window: Sequence[int],
                 name: Optional[str] = None):
        from .frames import LAEAFrame
        super().__init__(world_dir, rid, level)
        r0, r1, c0, c1 = (int(v) for v in window)
        base = self.finest.frame
        if not (0 <= r0 < r1 <= base.h and 0 <= c0 < c1 <= base.w):
            raise ValueError("A plate's window lies inside its region")
        self.offset = (r0, c0)
        self.frame = LAEAFrame(base.lat0, base.lon0, base.cell_km, c1 - c0, r1 - r0,
                               base.radius_km, x_min_km=base.x_min_km + c0 * base.cell_km,
                               y_max_km=base.y_max_km - r0 * base.cell_km)
        if name:
            self.name = name

    def symbol_fields(self):
        """The region's symbol fields, read once for all its plates (most of
        a plate's drawing time is reading them)."""
        from .region_views import revision
        key = (self.world_dir, self.rid, self.level, revision(self.world_dir, self.rid, self.level))
        with _SYMBOLS_LOCK:
            if _SYMBOLS.get("key") != key:
                _SYMBOLS.clear()
                _SYMBOLS.update(key=key, fields=super().symbol_fields())
            return _SYMBOLS["fields"]

    def cells(self, names, window):
        r0, r1, c0, c1 = window
        dr, dc = self.offset
        return super().cells(names, (r0 + dr, r1 + dr, c0 + dc, c1 + dc))

    def labels(self):
        placed = super().labels()
        if placed is not None:
            placed["origin"] = self.offset
        return placed


def _view(subject: lm.Subject) -> str:
    ids = [row["id"] for row in subject.views()]
    return next((view for view in VIEWS if view in ids), ids[0] if ids else "relief")


def _outline_layer(record: Mapping[str, Any], division_id: str, subject: RegionWindow
                   ) -> Callable[[Any, Any], None]:
    """Adds a division's or an own region's outline to a plate's scene,
    under its names."""
    from .large_map_draw import Line, rgba
    division = next(d for d in [*record["divisions"], *(record.get("own_regions") or [])]
                    if d["id"] == division_id)

    def decorate(scene, layout):
        width = SUBJECT_WIDTH * layout.long_px / 1000.0
        lines = []
        for ring in division.get("outline") or []:
            if len(ring) < 3:
                continue
            points = layout.px(subject._plane_of([*ring, ring[0]]))
            lines.append(Line(lm._chaikin(points, 2), rgba(SUBJECT_INK), width))
        names = [name for name, _items in scene.layers]
        at = names.index("place-marks") if "place-marks" in names else len(names)
        scene.layers.insert(at, ("subject", lines))
    return decorate


def atlas_dir(world_dir: str, rid: str, level: str, code: str = "en") -> str:
    """Where a region's plates are kept: English ones in ``atlas/``, those
    lettered in another interface language in ``atlas/<language>/``."""
    from .region_generation import level_dir
    folder = os.path.join(level_dir(world_dir, rid, level), ATLAS_DIR)
    code = interface_language(code)
    return folder if code == "en" else os.path.join(folder, code)


def _key(world_dir: str, rid: str, level: str, record: Mapping[str, Any],
         plate: Mapping[str, Any], code: str = "en") -> str:
    from .region_views import revision
    parts = [ALGORITHM, revision(world_dir, rid, level), record.get("inputs"),
             lm._map_style(world_dir),
             lm._world_name(world_dir), PLATE_PX, TEXT_SCALE, plate]
    code = interface_language(code)
    if code != "en":
        parts.append(code)
    key = json.dumps(parts, sort_keys=True)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _lock(path: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(path, threading.Lock())


def region_name(world_dir: str, rid: str) -> str:
    from .region_maps import read_spec
    return str(read_spec(world_dir, rid).get("name") or "Region")


def plates(world_dir: str, rid: str, level: str, code: str = "en") -> Dict[str, Any]:
    """The region's atlas: its plates in order, settled first if need be.
    Each row's ``revision`` names its picture lettered in ``code``, and its
    ``i18n`` lets the client say its subtitle in the reader's language."""
    from . import region_peoples as rp
    record = rp.read(world_dir, rid, level)
    name = region_name(world_dir, rid)
    rows = series(record, name)
    for row in rows:
        row["revision"] = _key(world_dir, rid, level, record, row, code)
        row["i18n"] = messages(row, ("subtitle",))
    return {"region": rid, "level": level, "name": name, "term": record.get("term"),
            "algorithm": ALGORITHM, "plate_px": PLATE_PX, "plates": rows}


def plate_file(world_dir: str, rid: str, level: str, record: Mapping[str, Any],
               plate: Mapping[str, Any], code: str = "en") -> str:
    """Where a plate's picture is kept for what it is drawn from now."""
    key = _key(world_dir, rid, level, record, plate, code)
    return os.path.join(atlas_dir(world_dir, rid, level, code), f"{plate['id']}-{key}.png")


def plate_png(world_dir: str, rid: str, level: str, plate_id: str, *, thumb: bool = False,
              code: str = "en",
              progress: Callable[[float, str], None] = lambda *_a: None) -> str:
    """The path of one plate's picture (or its thumbnail) lettered in
    interface language ``code``, drawn first when it is not kept for what it
    is drawn from now. Author names are drawn as the author wrote them."""
    from . import region_peoples as rp
    code = interface_language(code)
    record = rp.read(world_dir, rid, level)
    name = region_name(world_dir, rid)
    plate = next((row for row in series(record, name) if row["id"] == str(plate_id)), None)
    if plate is None:
        raise PlateNotFound(f"This region's atlas has no plate {plate_id}")
    folder = atlas_dir(world_dir, rid, level, code)
    key = _key(world_dir, rid, level, record, plate, code)
    full = plate_file(world_dir, rid, level, record, plate, code)
    small = os.path.join(folder, f"{plate['id']}-{key}-thumb.png")
    wanted = small if thumb else full
    with _lock(full):
        if os.path.isfile(wanted):
            return wanted
        if not os.path.isfile(full):
            _draw(world_dir, rid, level, record, plate, full, progress, code)
        if not os.path.isfile(small):
            _thumbnail(full, small)
        # Older pictures of this plate are of what it was drawn from before.
        for other in os.listdir(folder):
            if (other.startswith(f"{plate['id']}-") and key not in other
                    and os.path.isfile(os.path.join(folder, other))):
                try:
                    os.remove(os.path.join(folder, other))
                except OSError:
                    pass
    return wanted


def _draw(world_dir: str, rid: str, level: str, record: Mapping[str, Any],
          plate: Mapping[str, Any], target: str, progress, code: str = "en", *,
          subject: Optional[RegionWindow] = None, view: Optional[str] = None,
          layers: Optional[Sequence[str]] = None, veil=None,
          stop: Callable[[], bool] = lambda: False) -> Dict[str, Any]:
    """Draw one plate into ``target``. The region's PDF atlas and its players'
    copy (world/region_book.py) draw theirs here too: with a ``subject`` that
    holds only what may be shown, another ``view`` or fewer ``layers``, and
    the campaign's fog as a ``veil`` (``large_maps.export``)."""
    os.makedirs(os.path.dirname(target), exist_ok=True)
    subject = subject or RegionWindow(world_dir, rid, level, plate["window"], name=plate["title"])
    request = lm.clean_request({"subject": {"kind": "region", "id": rid, "level": level},
                                "size": PLATE_PX, "format": "png", "view": view or _view(subject),
                                "layers": layers, "title": plate["title"], "text_scale": TEXT_SCALE})
    request["subtitle"] = say(plate["subtitle"], code)
    # The cartouche's own words (projection, scale units) in that language.
    request["language"] = code
    decorate = (_outline_layer(record, plate["feature"], subject)
                if plate["kind"] in ("division", "own_region") else None)
    return lm.export(world_dir, request, target, subject=subject, decorate=decorate,
                     progress=progress, veil=veil, stop=stop)


def _thumbnail(source: str, target: str) -> None:
    from PIL import Image
    with Image.open(source) as image:
        image.thumbnail((THUMB_PX, THUMB_PX), Image.LANCZOS)
        temporary = f"{target}.{os.getpid()}.{threading.get_ident()}.tmp"
        image.convert("RGB").save(temporary, format="PNG", optimize=True)
    replace_file(temporary, target)

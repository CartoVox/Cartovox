"""Atlas plates of a continent map (docs/continent-maps.md, C7).

A continent's atlas is a series of plates of its own map, in this order:
the whole continent, then each of its realms. Each plate is drawn by the
very-large-map renderer (world/large_maps.py) over a window of the
continent's frame, as a region's plates are (world/region_atlas.py, the
model): its fields in their own colours, the coast, rivers, borders,
roads, map symbols, the continent's names, a title cartouche with scale
bars and a north arrow.

A realm's plate is framed on the whole realm, as the world atlas's
regional plates are: every cell of it on the continent, with a margin, and
its outline drawn in the atlas's carmine, so what is and is not the realm
reads at a glance.

* :func:`series` -- the plates and their windows, from the continent's
  realms (world/continent_gazetteer.py);
* :func:`plate_png` -- one plate drawn (or read back), and its thumbnail.

The pictures are a derived cache, ``continents/<n>/atlas/``, named by
everything they are drawn from; nothing else is written.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import large_maps as lm
from .region_atlas import (PLATE_PX, SUBJECT_INK, SUBJECT_WIDTH, TEXT_SCALE, THUMB_PX, VIEWS,
                           _fit, _thumbnail)
from .ui_text import Text, language as interface_language, messages, say

#: Names the plates' rules; a change redraws every plate.
ALGORITHM = "continent-atlas-1"
ATLAS_DIR = "atlas"
#: Margin round a realm, as a share of its larger side.
REALM_MARGIN = 0.08
#: A realm smaller than this many cells of the continent gets no plate (a
#: sliver of a realm that lies mostly on another landmass), and at most
#: this many realms do, the largest first.
MIN_REALM_CELLS = 64
MAX_REALMS = 24

_LOCKS: Dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class PlateNotFound(KeyError):
    """No plate of that id in this continent's atlas."""


# ---------------------------------------------------------------------------
# The series and its windows
# ---------------------------------------------------------------------------

def _name(feature: Mapping[str, Any]) -> str:
    name = feature.get("name")
    if isinstance(name, Mapping):
        name = name.get("name")
    return str(name or feature.get("id") or "")


def realm_window(cells: np.ndarray, width: int, height: int) -> Tuple[int, int, int, int]:
    """The cells a realm's plate shows: the box of every cell of the realm
    on the continent, with a margin."""
    rows, cols = np.divmod(np.asarray(cells, dtype=np.int64), int(width))
    r0, r1 = float(rows.min()), float(rows.max()) + 1.0
    c0, c1 = float(cols.min()), float(cols.max()) + 1.0
    pad = REALM_MARGIN * max(r1 - r0, c1 - c0)
    return _fit((r0 - pad, r1 + pad, c0 - pad, c1 + pad), width, height)


def series(catalogue: Mapping[str, Any], name: str) -> List[Dict[str, Any]]:
    """The continent's plates in order, each with its window of the frame
    (``[r0, r1, c0, c1]``) and what it is of. A subtitle is English that
    remembers its message, so it is said in the reader's language."""
    height, width = (int(v) for v in catalogue["shape"])
    plates = [{"id": "continent", "kind": "continent", "title": name,
               "subtitle": Text("The whole continent"), "window": [0, height, 0, width]}]
    realms = sorted((f for f in catalogue.get("features") or []
                     if f.get("kind") == "realm" and len(f.get("cells", ())) >= MIN_REALM_CELLS),
                    key=lambda f: (-len(f["cells"]), str(f["id"])))
    for feature in realms[:MAX_REALMS]:
        plates.append({"id": str(feature["id"]), "kind": "realm", "title": _name(feature),
                       "subtitle": Text("A realm of {name}", name=name),
                       "realm": int(feature["realm_index"]),
                       "window": list(realm_window(feature["cells"], width, height))})
    # A plate for each region of the author's own they marked for one
    # (world/own_regions.py), framed on its ground here and outlined.
    for feature in catalogue.get("features") or []:
        if feature.get("kind") == "author_region" and feature.get("plate"):
            plates.append({"id": str(feature["id"]), "kind": "own_region", "title": _name(feature),
                           "subtitle": Text("A region of your own on {name}", name=name),
                           "shape": feature.get("digest"),
                           "window": list(realm_window(feature["cells"], width, height))})
    return plates


# ---------------------------------------------------------------------------
# Drawing a plate
# ---------------------------------------------------------------------------

class ContinentWindow(lm.ContinentSubject):
    """A window of a continent map's frame, exported as a map of its own:
    the same fields, rivers, borders, roads, symbols and names, on a frame
    that is that part of the continent's (the same projection)."""

    def __init__(self, world_dir: str, number: int, window: Sequence[int],
                 name: Optional[str] = None):
        from .frames import LAEAFrame
        super().__init__(world_dir, number)
        r0, r1, c0, c1 = (int(v) for v in window)
        base = self.frame
        if not (0 <= r0 < r1 <= base.h and 0 <= c0 < c1 <= base.w):
            raise ValueError("A plate's window lies inside its continent")
        self.whole = base
        self.offset = (r0, c0)
        self.frame = LAEAFrame(base.lat0, base.lon0, base.cell_km, c1 - c0, r1 - r0,
                               base.radius_km, x_min_km=base.x_min_km + c0 * base.cell_km,
                               y_max_km=base.y_max_km - r0 * base.cell_km)
        # Plates are drawn in the continent's own views only: the World
        # map's painters read the whole frame (world/continent_catalog.py).
        self._views = [row for row in self._views if row["id"] in VIEWS + ("biomes",)]
        if name:
            self.name = name

    def cells(self, names, window):
        r0, r1, c0, c1 = window
        dr, dc = self.offset
        return super().cells(names, (r0 + dr, r1 + dr, c0 + dc, c1 + dc))

    def _on_whole(self, rows, cols):
        dr, dc = self.offset
        return rows + dr, cols + dc

    def _plane_of(self, points) -> np.ndarray:
        """Fractions of the whole continent's frame as plane km."""
        f = self.whole
        p = np.asarray(points, dtype=float).reshape(-1, 2)
        return np.stack([f.x_min_km + p[:, 0] * f.w * f.cell_km,
                         f.y_max_km - p[:, 1] * f.h * f.cell_km], axis=1)

    def rivers(self, km_per_px=0.0):
        """The continent's rivers, traced on its whole frame."""
        window, self.frame = self.frame, self.whole
        try:
            return super().rivers(km_per_px)
        finally:
            self.frame = window

    def labels(self):
        placed = super().labels()
        if placed is not None:
            placed = {**placed, "origin": self.offset}
        return placed


def _view(subject: lm.Subject) -> str:
    ids = [row["id"] for row in subject.views()]
    return next((view for view in VIEWS if view in ids), ids[0] if ids else "relief")


def realm_outline(world_dir: str, number: int, realm: int) -> List[np.ndarray]:
    """A realm's outline on the continent, as rings in fractions of its
    frame (x across, y down): the edge of its settled cells."""
    import contourpy
    from .field_source import ContinentFieldSource, WorldFieldSource
    source = ContinentFieldSource(WorldFieldSource(world_dir), number)
    grid = np.asarray(source.fields(("realm",))["realm"])
    mask = np.pad((grid == int(realm)).astype(float), 1)
    height, width = grid.shape
    rings = []
    for points in contourpy.contour_generator(z=mask).lines(0.5):
        if len(points) < 4:
            continue
        # contourpy gives (x, y) in padded cell indices, centres at whole numbers.
        xy = np.asarray(points, dtype=float) - 1.0
        rings.append(np.stack([(xy[:, 0] + 0.5) / width, (xy[:, 1] + 0.5) / height], axis=1))
    return rings


def own_outline(world_dir: str, number: int, region_id: str) -> List[np.ndarray]:
    """An own region's outline on the continent, as rings in fractions of
    its frame: the edge of its cells there."""
    import contourpy
    from .continent_gazetteer import catalogue
    cat = catalogue(world_dir, number)
    feature = cat["by_id"].get(region_id)
    if feature is None:
        return []
    height, width = cat["shape"]
    grid = np.zeros(height * width, dtype=float)
    grid[feature["cells"]] = 1.0
    mask = np.pad(grid.reshape(height, width), 1)
    rings = []
    for points in contourpy.contour_generator(z=mask).lines(0.5):
        if len(points) < 4:
            continue
        xy = np.asarray(points, dtype=float) - 1.0
        rings.append(np.stack([(xy[:, 0] + 0.5) / width, (xy[:, 1] + 0.5) / height], axis=1))
    return rings


def _outline_layer(world_dir: str, number: int, plate: Mapping[str, Any], subject: ContinentWindow
                   ) -> Callable[[Any, Any], None]:
    """Adds a realm's or an own region's outline to a plate's scene, under
    its names."""
    from .large_map_draw import Line, rgba
    rings = (realm_outline(world_dir, number, plate["realm"]) if plate["kind"] == "realm"
             else own_outline(world_dir, number, plate["id"]))

    def decorate(scene, layout):
        width = SUBJECT_WIDTH * layout.long_px / 1000.0
        lines = [Line(lm._chaikin(layout.px(subject._plane_of(ring)), 2), rgba(SUBJECT_INK), width)
                 for ring in rings]
        names = [name for name, _items in scene.layers]
        at = names.index("place-marks") if "place-marks" in names else len(names)
        scene.layers.insert(at, ("subject", lines))
    return decorate


def atlas_dir(world_dir: str, number: int, code: str = "en") -> str:
    """Where a continent's plates are kept: English ones in ``atlas/``,
    those lettered in another interface language in ``atlas/<language>/``."""
    from .continent_generation import continent_dir
    folder = os.path.join(continent_dir(world_dir, number), ATLAS_DIR)
    code = interface_language(code)
    return folder if code == "en" else os.path.join(folder, code)


def _key(world_dir: str, number: int, plate: Mapping[str, Any], code: str = "en") -> str:
    from .continent_views import _detail, revision
    # A plate is drawn from the finer detail built under it: drawn again
    # once more is built, or freed.
    detail = _detail(world_dir, number)
    parts = [ALGORITHM, revision(world_dir, number), detail and detail["revision"],
             lm._map_style(world_dir),
             lm._world_name(world_dir), PLATE_PX, TEXT_SCALE, plate]
    code = interface_language(code)
    if code != "en":
        parts.append(code)
    key = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _lock(path: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(path, threading.Lock())


def _series(world_dir: str, number: int) -> Tuple[str, List[Dict[str, Any]]]:
    from .continent_gazetteer import catalogue
    from .continents import _find, analyse
    name = _find(analyse(world_dir), number).get("name") or f"Continent {int(number)}"
    return name, series(catalogue(world_dir, number), name)


def plates(world_dir: str, number: int, code: str = "en") -> Dict[str, Any]:
    """The continent's atlas: its plates in order. Each row's ``revision``
    names its picture lettered in ``code``, and its ``i18n`` lets the
    client say its subtitle in the reader's language."""
    name, rows = _series(world_dir, number)
    for row in rows:
        row["revision"] = _key(world_dir, number, row, code)
        row["i18n"] = messages(row, ("subtitle",))
    return {"number": int(number), "name": name, "algorithm": ALGORITHM,
            "plate_px": PLATE_PX, "plates": rows}


def plate_png(world_dir: str, number: int, plate_id: str, *, thumb: bool = False,
              code: str = "en",
              progress: Callable[[float, str], None] = lambda *_a: None) -> str:
    """The path of one plate's picture (or its thumbnail) lettered in
    interface language ``code``, drawn first when it is not kept for what it
    is drawn from now. Author names are drawn as the author wrote them."""
    code = interface_language(code)
    _name, rows = _series(world_dir, number)
    plate = next((row for row in rows if row["id"] == str(plate_id)), None)
    if plate is None:
        raise PlateNotFound(f"This continent's atlas has no plate {plate_id}")
    folder = atlas_dir(world_dir, number, code)
    key = _key(world_dir, number, plate, code)
    full = os.path.join(folder, f"{plate['id']}-{key}.png")
    small = os.path.join(folder, f"{plate['id']}-{key}-thumb.png")
    wanted = small if thumb else full
    with _lock(full):
        if os.path.isfile(wanted):
            return wanted
        if not os.path.isfile(full):
            _draw(world_dir, number, plate, full, progress, code)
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


def _draw(world_dir: str, number: int, plate: Mapping[str, Any], target: str, progress,
          code: str = "en") -> Dict[str, Any]:
    os.makedirs(os.path.dirname(target), exist_ok=True)
    subject = ContinentWindow(world_dir, number, plate["window"], name=plate["title"])
    request = lm.clean_request({"subject": {"kind": "continent", "number": int(number)},
                                "size": PLATE_PX, "format": "png", "view": _view(subject),
                                "title": plate["title"], "text_scale": TEXT_SCALE})
    request["subtitle"] = say(plate["subtitle"], code)
    # The cartouche's own words (projection, scale units) in that language.
    request["language"] = code
    decorate = (_outline_layer(world_dir, number, plate, subject)
                if plate["kind"] in ("realm", "own_region") else None)
    return lm.export(world_dir, request, target, subject=subject, decorate=decorate,
                     progress=progress)

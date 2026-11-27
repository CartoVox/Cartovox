"""The author's edits to an atlas's plates themselves, kept with the world.

The lettering has its own editor (world/atlas_label_edits.py). This holds
the rest of what an author wants to change on a plate after it is drawn,
in ``atlas_plate_edits.json``:

* **Stamps**, per plate: a mountain, forest, settlement or landmark stamp
  hidden, moved (``at``, latitude and longitude), resized (``size``) or
  swapped for another of the plate's stamps (``kind``); and stamps the
  author added anywhere (``added``), each picked from the catalogue
  (:data:`STAMPS`) and optionally linked to a place, which it then follows.
* **Framing**, per plate: the frame's centre, extent and turn (``frame``),
  the title and subtitle of the cartouche, and the layers it shows
  (:data:`LAYERS`; only the ones turned off are kept).
* **The plates list**: plates the author added (``added_plates``), each
  framed on a drawn rectangle or on a place -- a continent, a realm, a
  region of their own, a natural region or a city -- and framed again on
  that place's ground when a rebuild moves it; generated plates the author
  deleted (``removed``); and the order the Atlas and the bound atlas list
  them in (``order``).

The keying rules are the label editor's: plates by file stem
(:func:`world.atlas_label_edits.plate_stem`), places by their own id
(``<bucket>:<id>``), which naming keeps through a rebuild, so an edit
follows its place (:func:`carry`, from world/name_continuity
``carry_author_data``). A settlement's stamp is keyed by its settlement;
every other stamp by its kind and where it stands on the ground
(``mountain@12.345,-45.678``), so a redraw finds it again and a rebuild
that moved the ground a little gives the edit to the nearest stamp of the
same kind; an edit no stamp is near any more is reported, not moved onto
something else.

Every redraw honours the edits -- the plate on the Atlas screen, the
exported sheets and the bound atlas -- because the renderer reads them
(world/atlas.py ``render_atlas``) and the plate lists are planned through
:func:`plan` and :func:`dress`.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import zlib
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .atlas_label_edits import plate_stem, valid_ref

FILENAME = "atlas_plate_edits.json"
SCHEMA_VERSION = 1
#: The sidecar a drawn plate's stamps are listed in, beside its sheet.
STAMPS_SUFFIX = ".stamps.json"

#: What a plate can be asked not to show.
LAYERS = ("realms", "borders", "roads", "rivers", "grid", "magic", "own_regions")

#: The stamps a plate may carry: the stamp library's kinds
#: (world/brushes.py ``BrushLibrary``), their group, the arguments a new or
#: swapped stamp is drawn with, and their size in plate symbol units.
STAMPS: Dict[str, Dict[str, Any]] = {
    "mountain": {"group": "mountain", "args": (0.0, False), "size": 2.2},
    "snowy_mountain": {"group": "mountain", "kind": "mountain", "args": (1.0, False), "size": 2.6},
    "hill": {"group": "mountain", "args": (), "size": 1.35},
    "volcano": {"group": "mountain", "args": (), "size": 2.6},
    "conifer": {"group": "forest", "args": ((84, 114, 96),), "size": 1.1},
    "broad": {"group": "forest", "args": ((100, 140, 80),), "size": 1.1},
    "palm": {"group": "forest", "args": ((90, 126, 88),), "size": 1.0},
    "marsh": {"group": "forest", "args": ((120, 144, 102),), "size": 1.0},
    "city": {"group": "settlement", "args": (2,), "size": 2.6},
    "capital": {"group": "settlement", "kind": "city", "args": (3,), "size": 3.4},
    "town": {"group": "settlement", "kind": "city", "args": (1,), "size": 1.9},
    "port": {"group": "settlement", "args": (2,), "size": 2.6},
    "fort": {"group": "settlement", "args": (), "size": 2.4},
    "ruin": {"group": "landmark", "args": (), "size": 1.4},
    "dune": {"group": "landmark", "args": (), "size": 1.55},
    "ice_floe": {"group": "landmark", "args": (), "size": 1.4},
    "mushroom": {"group": "landmark", "args": ((196, 104, 188),), "size": 1.0},
    "deadtree": {"group": "landmark", "args": ((74, 64, 68),), "size": 1.1},
    "crystal": {"group": "landmark", "args": ((206, 214, 236),), "size": 1.05},
    "ice_spire": {"group": "landmark", "args": (), "size": 1.1},
    "lava": {"group": "landmark", "args": (), "size": 1.6},
    "floating": {"group": "landmark", "args": ((128, 158, 116),), "size": 1.9},
    "whirl": {"group": "landmark", "args": (), "size": 2.6},
}
GROUPS = ("mountain", "forest", "settlement", "landmark")
#: The group of a stamp the plate drew, by the library's kind.
KIND_GROUP = {"mountain": "mountain", "hill": "mountain", "volcano": "mountain",
              "conifer": "forest", "broad": "forest", "palm": "forest", "marsh": "forest",
              "city": "settlement", "port": "settlement", "fort": "settlement"}

STAMP_SIZE_RANGE = (0.25, 4.0)
#: The most stamps an author may add to one plate.
MAX_ADDED_STAMPS = 400
MAX_ADDED_PLATES = 48
TITLE_LIMIT = 120
#: The widest and narrowest frame, in degrees of latitude and longitude.
FRAME_SPAN = (0.2, 180.0)
#: Added plates' stems: ``50-<slug>-<id>``, after every generated regional
#: plate, so a bound atlas that was never reordered puts them last.
ADDED_PREFIX = "50"
_ADDED = re.compile(r"^50-[a-z0-9-]{0,80}-[0-9a-f]{6}$")
_PLATE = re.compile(r"^[^/\\\x00-\x1f]{1,160}$")
_STAMP_KEY = re.compile(r"^(?P<kind>[a-z_]{2,24})@(?P<lat>-?\d{1,2}(\.\d+)?),(?P<lon>-?\d{1,3}(\.\d+)?)(~\d+)?$")
_CITY = re.compile(r"^cities:[Cst][1-9][0-9]*$")
_ADDED_ID = re.compile(r"^[0-9a-f]{6,12}$")
#: Place sources a plate may be framed on, and the buckets naming keeps.
SOURCES = ("rectangle", "continent", "realm", "own", "natural", "city")
_SOURCE_REF = {"continent": "continents", "realm": "realms", "city": "cities",
               "natural": "regions", "own": "own"}


def empty() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "plates": {}, "added_plates": [],
            "removed": [], "order": []}


def _number(value: Any, low: float, high: float) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(min(high, max(low, number)), 4)


def _point(value: Any) -> Optional[List[float]]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    lat, lon = _number(value[0], -90.0, 90.0), _number(value[1], -1080.0, 1080.0)
    if lat is None or lon is None:
        return None
    return [lat, round(((lon + 180.0) % 360.0) - 180.0, 4)]


def _text(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())[:TITLE_LIMIT]
    return text or None


def valid_stamp_key(key: Any) -> bool:
    if not isinstance(key, str):
        return False
    if key.startswith("cities:"):
        return bool(_CITY.match(key))
    match = _STAMP_KEY.match(key)
    kind = match.group("kind") if match else None
    return kind in KIND_GROUP or kind in STAMPS


def stamp_key(kind: str, lat: float, lon: float) -> str:
    """A natural stamp's key: its kind and where it stands, to a few metres
    of a planet's degree."""
    lon = ((float(lon) + 180.0) % 360.0) - 180.0
    return f"{kind}@{float(lat):.3f},{lon:.3f}"


def _stamp_edit(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    out: Dict[str, Any] = {}
    if raw.get("hidden") is True:
        return {"hidden": True}
    at = _point(raw.get("at"))
    if at is not None:
        out["at"] = at
    size = _number(raw.get("size"), *STAMP_SIZE_RANGE)
    if size is not None and abs(size - 1.0) > 1e-6:
        out["size"] = size
    if raw.get("kind") in STAMPS:
        out["kind"] = raw["kind"]
    return out


def _link(value: Any) -> Optional[str]:
    """A place a stamp follows: a settlement or a realm (its seat)."""
    if isinstance(value, str) and (_CITY.match(value) or re.fullmatch(r"realms:C[1-9][0-9]*", value)):
        return value
    return None


def _added_stamp(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping) or raw.get("kind") not in STAMPS:
        return None
    ident = str(raw.get("id") or "")
    at = _point(raw.get("at"))
    if not _ADDED_ID.match(ident) or at is None:
        return None
    out: Dict[str, Any] = {"id": ident, "kind": raw["kind"], "at": at}
    size = _number(raw.get("size"), *STAMP_SIZE_RANGE)
    if size is not None and abs(size - 1.0) > 1e-6:
        out["size"] = size
    ref = _link(raw.get("ref"))
    ref_at = _point(raw.get("ref_at"))
    if ref is not None:
        out["ref"] = ref
        if ref_at is not None:
            out["ref_at"] = ref_at
    return out


def _frame(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    centre = _point(raw.get("centre"))
    extent = raw.get("extent")
    if centre is None or not isinstance(extent, (list, tuple)) or len(extent) != 2:
        return {}
    height = _number(extent[0], *FRAME_SPAN)
    width = _number(extent[1], FRAME_SPAN[0], 360.0)
    if height is None or width is None:
        return {}
    out: Dict[str, Any] = {"centre": centre, "extent": [height, width]}
    rotation = _number(raw.get("rotation"), -180.0, 180.0)
    if rotation is not None and abs(rotation) > 1e-6:
        out["rotation"] = rotation
    return out


def _layers(raw: Any) -> Dict[str, bool]:
    if not isinstance(raw, Mapping):
        return {}
    return {name: False for name in LAYERS if raw.get(name) is False}


def _plate(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    out: Dict[str, Any] = {}
    stamps = raw.get("stamps")
    if isinstance(stamps, Mapping):
        kept = {key: edit for key, edit in ((key, _stamp_edit(row)) for key, row in stamps.items())
                if valid_stamp_key(key) and edit}
        if kept:
            out["stamps"] = dict(sorted(kept.items()))
    added = raw.get("added")
    if isinstance(added, list):
        rows, seen = [], set()
        for row in added[:MAX_ADDED_STAMPS]:
            clean = _added_stamp(row)
            if clean and clean["id"] not in seen:
                seen.add(clean["id"])
                rows.append(clean)
        if rows:
            out["added"] = rows
    if raw.get("compass_scale") is True:
        out["compass_scale"] = True
    if isinstance(raw.get("compass_rose"), dict):
        # The author's own rose (world/furniture_designs.py) for the plate's
        # compass; a damaged one is left out and the plate keeps its own.
        from .furniture_designs import clean_params
        try:
            out["compass_rose"] = clean_params("compass", raw["compass_rose"])
        except ValueError:
            pass
    if isinstance(raw.get("plate_border"), dict):
        from .furniture_designs import clean_params
        try:
            out["plate_border"] = clean_params("border", raw["plate_border"])
        except ValueError:
            pass
    if isinstance(raw.get("cartouche"), dict):
        from .furniture_designs import clean_params
        try:
            out["cartouche"] = clean_params("cartouche", raw["cartouche"])
        except ValueError:
            pass
    frame = _frame(raw.get("frame"))
    if frame:
        out["frame"] = frame
    for name in ("title", "subtitle"):
        text = _text(raw.get(name))
        if text:
            out[name] = text
    layers = _layers(raw.get("layers"))
    if layers:
        out["layers"] = layers
    look = _look(raw.get("look"))
    if look:
        out["look"] = look
    realm_palette = _realm_palette(raw.get("realm_palette"))
    if realm_palette:
        out["realm_palette"] = realm_palette
    return out


def _realm_palette(raw: Any) -> str:
    """A plate's own realm palette id (world/colour_ramps.py), ``"default"``
    for the built-in colours, or ``""`` to follow the world."""
    if not isinstance(raw, str) or not raw.strip():
        return ""
    from .colour_ramps import clean_realm_palette_id
    try:
        return clean_realm_palette_id(raw)
    except ValueError:
        return ""


def _look(raw: Any) -> str:
    """A plate's own look: one of the atlas looks (world/config.py
    ``palette`` choices), or "" for the atlas's own."""
    from .config import SETTING_CHOICES
    return raw if isinstance(raw, str) and raw in {key for key, _label in SETTING_CHOICES["palette"]} else ""


def _source(raw: Any) -> Optional[Dict[str, Any]]:
    """Where an added plate is framed: a rectangle, or a place by its id."""
    if not isinstance(raw, Mapping) or raw.get("kind") not in SOURCES:
        return None
    kind = raw["kind"]
    if kind == "rectangle":
        return {"kind": kind}
    ref = raw.get("ref")
    if kind == "own":
        if isinstance(ref, str) and re.fullmatch(r"own:[A-Za-z0-9_-]{1,40}", ref):
            return {"kind": kind, "ref": ref}
        return None
    if kind == "natural":
        if isinstance(ref, str) and re.fullmatch(r"regions:phys_[0-9]{4}", ref):
            return {"kind": kind, "ref": ref}
        return None
    bucket = _SOURCE_REF[kind]
    if isinstance(ref, str) and valid_ref(ref) and ref.split(":", 1)[0] == bucket:
        return {"kind": kind, "ref": ref}
    return None


def _region(value: Any) -> Optional[List[float]]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    south, north = _number(value[0], -90.0, 90.0), _number(value[1], -90.0, 90.0)
    west, east = _number(value[2], -540.0, 540.0), _number(value[3], -540.0, 540.0)
    if None in (south, north, west, east) or north - south < FRAME_SPAN[0] or west == east:
        return None
    return [south, north, west, east]


def _added_plate(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    stem = str(raw.get("file") or "")
    region = _region(raw.get("region"))
    source = _source(raw.get("source"))
    if not _ADDED.match(stem) or region is None or source is None:
        return None
    out: Dict[str, Any] = {"file": stem, "title": _text(raw.get("title")) or "Atlas plate",
                           "region": region, "source": source}
    if raw.get("kind") in ("continent", "region"):
        out["kind"] = raw["kind"]
    if raw.get("mode") in ("continent", "region"):
        out["mode"] = raw["mode"]
    return out


def normalise(raw: Any) -> Dict[str, Any]:
    """A well-formed edit document; anything malformed is dropped, not fixed."""
    out = empty()
    if not isinstance(raw, Mapping):
        return out
    plates = raw.get("plates")
    if isinstance(plates, Mapping):
        for stem, row in plates.items():
            if isinstance(stem, str) and _PLATE.match(stem):
                clean = _plate(row)
                if clean:
                    out["plates"][stem] = clean
    out["plates"] = dict(sorted(out["plates"].items()))
    added = raw.get("added_plates")
    if isinstance(added, list):
        seen = set()
        for row in added[:MAX_ADDED_PLATES]:
            clean = _added_plate(row)
            if clean and clean["file"] not in seen:
                seen.add(clean["file"])
                out["added_plates"].append(clean)
    for name in ("removed", "order"):
        rows = raw.get(name)
        if isinstance(rows, list):
            kept: List[str] = []
            for stem in rows:
                stem = plate_stem(stem) if isinstance(stem, str) and _PLATE.match(stem) else ""
                if stem and stem not in kept:
                    kept.append(stem)
            out[name] = kept[:512]
    out["removed"] = sorted(set(out["removed"]))
    return out


def is_empty(doc: Mapping[str, Any]) -> bool:
    return not any(doc.get(name) for name in ("plates", "added_plates", "removed", "order"))


def load(world_dir: Optional[str]) -> Dict[str, Any]:
    """The world's plate edits, normalised; a world without any has none."""
    if not world_dir:
        return empty()
    from .manifest import read_json
    return normalise(read_json(os.path.join(world_dir, FILENAME), {}))


def save(world_dir: str, raw: Any) -> Dict[str, Any]:
    """Write the edits (normalised), or remove the file when none are left."""
    doc = normalise(raw)
    path = os.path.join(world_dir, FILENAME)
    if is_empty(doc):
        if os.path.isfile(path):
            os.remove(path)
        return doc
    from .manifest import atomic_write_json
    atomic_write_json(path, doc)
    return doc


def plate_digest(doc: Mapping[str, Any], stem: str) -> Optional[str]:
    """What one plate's sheet depends on in the edits: its own entry and, for
    an added plate, its framing. None for a plate the author never edited,
    so a world without edits keeps its sheets' records as they were."""
    stem = plate_stem(stem)
    row = (doc.get("plates") or {}).get(stem)
    added = next((plate for plate in doc.get("added_plates") or [] if plate["file"] == stem), None)
    if not row and not added:
        return None
    payload = json.dumps({"plate": row or {}, "added": added or {}}, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Frames
# ---------------------------------------------------------------------------

def frame_region(frame: Mapping[str, Any]) -> Tuple[float, float, float, float]:
    """``(south, north, west, east)`` of a frame edit, kept off the poles;
    the east past 180 degrees for a frame across the date line."""
    lat, lon = frame["centre"]
    height, width = frame["extent"]
    south, north = lat - height / 2.0, lat + height / 2.0
    if north > 89.5:
        south, north = max(-89.5, 89.5 - height), 89.5
    if south < -89.5:
        south, north = -89.5, min(89.5, -89.5 + height)
    width = min(width, 360.0)
    west = lon - width / 2.0
    if west < -180.0:
        west += 360.0
    return (round(south, 4), round(north, 4), round(west, 4), round(west + width, 4))


def frame_of_region(region: Sequence[float], rotation: float = 0.0) -> Dict[str, Any]:
    """The frame edit that draws ``region``: its centre and extent."""
    south, north, west, east = (float(v) for v in region)
    if east < west:
        east += 360.0
    out = {"centre": [round((south + north) / 2.0, 4),
                      round(((west + east) / 2.0 + 180.0) % 360.0 - 180.0, 4)],
           "extent": [round(north - south, 4), round(east - west, 4)]}
    if rotation:
        out["rotation"] = round(float(rotation), 4)
    return out


class TurnedSheet:
    """A plate turned in its frame: drawn over a larger window, turned, and
    cut back to the frame the author asked for.

    ``big`` is the drawn picture's size, ``size`` the frame's; ``degrees``
    turn the picture anticlockwise, as Pillow's ``rotate`` does. The
    mapping between the two is the one the Atlas screen uses
    (web/atlas-plate-editor.js ``turnedToDrawn``).
    """

    def __init__(self, big: Tuple[int, int], size: Tuple[int, int], degrees: float):
        self.big_w, self.big_h = int(big[0]), int(big[1])
        self.w, self.h = int(size[0]), int(size[1])
        self.degrees = float(degrees)
        theta = math.radians(self.degrees)
        self.cos, self.sin = math.cos(theta), math.sin(theta)
        self.left = (self.big_w - self.w) // 2
        self.top = (self.big_h - self.h) // 2

    @staticmethod
    def drawn_extent(height: float, width: float, degrees: float) -> Tuple[float, float]:
        """The window, as a multiple of the frame, that a turned frame cuts from."""
        theta = math.radians(float(degrees))
        c, s = abs(math.cos(theta)), abs(math.sin(theta))
        return (width * s + height * c, width * c + height * s)

    def to_sheet(self, x, y):
        """Drawn pixels to the turned frame's."""
        import numpy as np
        dx = np.asarray(x, dtype=float) - self.big_w / 2.0
        dy = np.asarray(y, dtype=float) - self.big_h / 2.0
        tx = dx * self.cos + dy * self.sin
        ty = -dx * self.sin + dy * self.cos
        return tx + self.big_w / 2.0 - self.left, ty + self.big_h / 2.0 - self.top

    def to_drawn(self, x, y):
        """The turned frame's pixels back to the drawn picture's."""
        import numpy as np
        tx = np.asarray(x, dtype=float) + self.left - self.big_w / 2.0
        ty = np.asarray(y, dtype=float) + self.top - self.big_h / 2.0
        dx = tx * self.cos - ty * self.sin
        dy = tx * self.sin + ty * self.cos
        return dx + self.big_w / 2.0, dy + self.big_h / 2.0

    def image(self, picture):
        from PIL import Image
        turned = picture.convert("RGB").rotate(self.degrees, resample=Image.BICUBIC,
                                               center=(self.big_w / 2.0, self.big_h / 2.0),
                                               fillcolor=(238, 228, 202))
        return turned.crop((self.left, self.top, self.left + self.w, self.top + self.h))

    def label_frame(self, ppc_drawn: float, r0: int, r1: int, c0: int, c1: int, grid_w: int):
        """Where a cell lies on the turned sheet, and the cells under it, as
        world/atlas.py ``_projected_label_frame`` gives a curved sheet."""
        import numpy as np
        from .atlas_stages import PlateWindow
        window = PlateWindow(int(r0), int(r1), int(c0), int(c1), int(grid_w))

        def xy(row, col):
            bx = (window.col(np.asarray(col)) - c0 + 0.5) * ppc_drawn
            by = (np.asarray(row) - r0 + 0.5) * ppc_drawn
            x, y = self.to_sheet(bx, by)
            return float(x), float(y)

        nrow, ncol = r1 - r0, c1 - c0
        mw = min(self.w, max(720, int(ncol * self.w / max(self.big_w, 1))))
        mh = max(1, int(math.ceil(self.h * mw / self.w)))
        ppc = self.w / mw
        yy, xx = np.mgrid[:mh, :mw]
        bx, by = self.to_drawn((xx + 0.5) * ppc, (yy + 0.5) * ppc)
        cols = np.floor(bx / ppc_drawn).astype(int)
        rows = np.floor(by / ppc_drawn).astype(int)
        valid = (rows >= 0) & (rows < nrow) & (cols >= 0) & (cols < ncol)
        return xy, (np.clip(rows, 0, nrow - 1), np.clip(cols, 0, ncol - 1), valid), ppc


# ---------------------------------------------------------------------------
# One plate's view of the edits, for the renderer
# ---------------------------------------------------------------------------

class PlateLook:
    """What the renderer asks of one plate's edits."""

    def __init__(self, doc: Optional[Mapping[str, Any]] = None, plate: Any = ""):
        doc = normalise(doc or {})
        self.stem = plate_stem(plate)
        self.row: Dict[str, Any] = doc["plates"].get(self.stem, {})

    @classmethod
    def for_plate(cls, world_dir: Optional[str], plate: Any) -> "PlateLook":
        return cls(load(world_dir), plate)

    def shows(self, layer: str) -> bool:
        return (self.row.get("layers") or {}).get(layer) is not False

    @property
    def hidden_layers(self) -> frozenset:
        return frozenset(self.row.get("layers") or {})

    @property
    def title(self) -> Optional[str]:
        return self.row.get("title")

    @property
    def subtitle(self) -> Optional[str]:
        return self.row.get("subtitle")

    @property
    def compass_scale(self) -> bool:
        return self.row.get("compass_scale") is True

    @property
    def compass_rose(self) -> Optional[dict]:
        """The author's own rose for the plate's compass, or None for the atlas's."""
        return self.row.get("compass_rose")

    @property
    def plate_border(self) -> Optional[dict]:
        """The author's own border design for the plate's neatline, or None for the atlas's."""
        return self.row.get("plate_border")

    @property
    def cartouche(self) -> Optional[dict]:
        """The author's own parametric cartouche for the plate's title, or None for plain lettering."""
        return self.row.get("cartouche")

    @property
    def realm_palette(self) -> str:
        """The plate's chosen realm palette id, ``"default"``, or ``""`` to follow the world."""
        return str(self.row.get("realm_palette") or "")

    @property
    def palette(self) -> Optional[str]:
        """The plate's own look, or None for the atlas's."""
        return self.row.get("look")

    @property
    def stamps(self) -> Dict[str, Dict[str, Any]]:
        return self.row.get("stamps") or {}

    @property
    def added(self) -> List[Dict[str, Any]]:
        return self.row.get("added") or []

    def __bool__(self) -> bool:
        return bool(self.row)


def _variant(ident: str) -> int:
    return zlib.crc32(ident.encode("utf-8")) % 999


def _swap_args(new_kind: str, old_kind: str, old_args: tuple) -> Tuple[str, tuple]:
    """The library kind and arguments a stamp swapped to ``new_kind`` is drawn
    with: the stamp's own colour or tier where the new kind takes one."""
    spec = STAMPS[new_kind]
    kind = spec.get("kind", new_kind)
    args = tuple(spec["args"])
    if kind == old_kind and old_args and new_kind == kind:
        return kind, tuple(old_args)
    if (kind in ("conifer", "broad", "palm", "marsh") and old_args and len(old_args) == 1
            and isinstance(old_args[0], tuple)):
        return kind, (old_args[0],)
    return kind, args


def _catalogue_size(kind: str, args: tuple) -> float:
    for name, spec in STAMPS.items():
        if spec.get("kind", name) == kind and tuple(spec["args"]) == tuple(args):
            return float(spec["size"])
    return float(STAMPS.get(kind, {"size": 1.5})["size"])


def apply_stamps(stamps: Sequence[tuple], look: PlateLook, *,
                 to_ground: Callable[[float, float], Tuple[float, float]],
                 to_px: Callable[[float, float], Optional[Tuple[float, float]]],
                 unit: float, places: Optional[Mapping[str, Tuple[float, float]]] = None
                 ) -> Tuple[List[tuple], List[str]]:
    """The plate's stamps with the author's edits, and the edits no stamp met.

    ``stamps`` are the renderer's ``(y, x, kind, args, size, variant, flip,
    ref, source)`` in working pixels; ``to_ground(y, x)`` gives a working
    pixel's latitude and longitude and ``to_px(lat, lon)`` the pixel back
    (None off the plate); ``unit`` is the plate's symbol size in working
    pixels, the reach within which a rebuilt plate's stamp still takes the
    edit of the stamp it replaced; ``places`` where each linked place
    stands now. Returns ``(y, x, kind, args, size, variant, flip, key,
    flags)`` rows, ``flags`` ``"e"`` for an edited stamp and ``"a"`` for an
    added one, and the keys of the edits that found no stamp.
    """
    import numpy as np
    edits = look.stamps
    shows_magic = look.shows("magic")
    rows = []
    keys: List[str] = []
    seen: Dict[str, int] = {}
    for stamp in stamps:
        y, x, kind, args, size, variant, flip = stamp[:7]
        ref = stamp[7] if len(stamp) > 7 else None
        source = stamp[8] if len(stamp) > 8 else "natural"
        if source == "magic" and not shows_magic:
            continue
        if ref:
            key = ref
        else:
            lat, lon = to_ground(y, x)
            key = stamp_key(kind, lat, lon)
            if key in seen:
                seen[key] += 1
                key = f"{key}~{seen[key]}"
            else:
                seen[key] = 1
        rows.append([y, x, kind, args, size, variant, flip, key])
        keys.append(key)

    # Each edit goes to its own stamp; one a rebuild moved goes to the
    # nearest stamp of the same kind within reach that has no edit of its own.
    by_key = {key: i for i, key in enumerate(keys)}
    assigned: Dict[int, Dict[str, Any]] = {}
    unmatched = []
    for key, edit in edits.items():
        if key in by_key:
            assigned[by_key[key]] = edit
        else:
            unmatched.append((key, edit))
    missing: List[str] = []
    if unmatched:
        pts = np.array([(row[0], row[1]) for row in rows], dtype=float).reshape(-1, 2)
        for key, edit in unmatched:
            match = _STAMP_KEY.match(key)
            if match is None or not len(pts):
                missing.append(key)
                continue
            where = to_px(float(match.group("lat")), float(match.group("lon")))
            if where is None:
                missing.append(key)
                continue
            kind = match.group("kind")
            dist = np.hypot(pts[:, 0] - where[0], pts[:, 1] - where[1])
            order = np.argsort(dist)
            hit = next((int(i) for i in order[:12] if dist[i] <= unit
                        and rows[int(i)][2] == kind and int(i) not in assigned), None)
            if hit is None:
                missing.append(key)
            else:
                assigned[hit] = edit

    out: List[tuple] = []
    for i, row in enumerate(rows):
        y, x, kind, args, size, variant, flip, key = row
        edit = assigned.get(i)
        flags = ""
        if edit:
            if edit.get("hidden"):
                continue
            flags = "e"
            if edit.get("at"):
                moved = to_px(*edit["at"])
                if moved is None:
                    continue
                y, x = moved
            if edit.get("kind"):
                new_kind, new_args = _swap_args(edit["kind"], kind, tuple(args))
                size = size * _catalogue_size(new_kind, new_args) / max(_catalogue_size(kind, tuple(args)), 1e-6)
                kind, args = new_kind, new_args
            size = size * float(edit.get("size", 1.0))
        out.append((int(round(y)), int(round(x)), kind, tuple(args), float(size), int(variant),
                    bool(flip), key, flags))

    for stamp in look.added:
        lat, lon = stamp["at"]
        if stamp.get("ref") and stamp.get("ref_at") and places and stamp["ref"] in places:
            # A linked stamp keeps its place beside the place it follows.
            now = places[stamp["ref"]]
            lat += now[0] - stamp["ref_at"][0]
            lon += now[1] - stamp["ref_at"][1]
        where = to_px(lat, lon)
        if where is None:
            continue
        spec = STAMPS[stamp["kind"]]
        out.append((int(round(where[0])), int(round(where[1])), spec.get("kind", stamp["kind"]),
                    tuple(spec["args"]), unit * float(spec["size"]) * float(stamp.get("size", 1.0)),
                    _variant(stamp["id"]), False, "added:" + stamp["id"], "a"))
    out.sort(key=lambda row: row[0])
    return out, missing


def stamp_records(drawn: Iterable[tuple]) -> List[list]:
    """The sidecar's rows: ``[key, kind, group, x, y, w, h, flags]``, the
    stamp's foot and its box in the delivered plate's pixels."""
    return [list(row) for row in drawn]


def stamps_path(sheet_path: str) -> str:
    """The sidecar beside a plate's sheet, shared by both letterings."""
    folder = os.path.dirname(str(sheet_path))
    return os.path.join(folder, plate_stem(sheet_path) + STAMPS_SUFFIX)


def write_stamps(sheet_path: str, stamps: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json
    atomic_write_json(stamps_path(sheet_path), {"version": 1, "plate": plate_stem(sheet_path),
                                               **dict(stamps)})


def read_stamps(world_dir: str, stem: str) -> Dict[str, Any]:
    from .manifest import read_json
    data = read_json(os.path.join(world_dir, "plates", plate_stem(stem) + STAMPS_SUFFIX), {}) or {}
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# Changes from the Atlas screen
# ---------------------------------------------------------------------------

def _new_id(seed: Any, taken: Iterable[str], length: int = 6) -> str:
    taken = set(taken)
    for salt in range(1000):
        ident = hashlib.sha256(f"{seed}|{salt}".encode("utf-8")).hexdigest()[:length]
        if ident not in taken:
            return ident
    raise ValueError("No free id")


def added_stem(title: str, taken: Iterable[str], seed: Any = "") -> str:
    from .plates import _slugify
    slug = _slugify(str(title or ""), "plate")[:60].strip("-") or "plate"
    taken = set(taken)
    ident = _new_id(f"{title}|{seed}", (stem.rsplit("-", 1)[-1] for stem in taken))
    return f"{ADDED_PREFIX}-{slug}-{ident}"


def _plate_row(out: Dict[str, Any], stem: str) -> Dict[str, Any]:
    return dict(out["plates"].get(stem) or {})


def _put_plate(out: Dict[str, Any], stem: str, row: Mapping[str, Any]) -> None:
    clean = _plate(row)
    if clean:
        out["plates"][stem] = clean
    else:
        out["plates"].pop(stem, None)
    out["plates"] = dict(sorted(out["plates"].items()))


def apply_change(doc: Mapping[str, Any], change: Mapping[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """One edit from the Atlas screen, applied to the saved document.

    Returns the document and what the change made (``{"file": stem}`` for a
    plate added or duplicated, ``{"id": id}`` for a stamp added). Raises
    ValueError for a change it cannot read, so nothing half-applied is
    written. The changes:

    * ``{"plate", "stamp": key, "edit"}`` -- one stamp hidden, moved,
      resized or swapped (an empty edit resets it);
    * ``{"plate", "add_stamp": {kind, at, size?, ref?, ref_at?}}`` and
      ``{"plate", "added_stamp": id, "edit"}`` (an empty edit removes it);
    * ``{"plate", "frame": {centre, extent, rotation?}}`` (empty resets);
    * ``{"plate", "title"}``, ``{"plate", "subtitle"}``, ``{"plate",
      "layers": {name: bool}}``, ``{"plate", "look"}`` ("" for the atlas's);
    * ``{"plate", "reset": true | "stamps" | "frame" | "layers" | "titles" | "look"}``;
    * ``{"add_plate": {title, region, source, kind?, mode?}}``;
    * ``{"duplicate": stem, "from": {title, region, kind?, mode?}}`` -- the
      route fills ``from`` in from the plate's record;
    * ``{"remove": stem}``, ``{"restore": stem}``, ``{"order": [stems]}``.
    """
    out = normalise(doc)
    if not isinstance(change, Mapping):
        raise ValueError("A plate change must be an object")
    made: Dict[str, Any] = {}
    taken = {plate["file"] for plate in out["added_plates"]}

    if "order" in change:
        rows = change.get("order")
        if not isinstance(rows, list) or not all(isinstance(row, str) for row in rows):
            raise ValueError("The plate order must be a list of plates")
        out["order"] = rows
        return normalise(out), made
    if "add_plate" in change:
        if len(out["added_plates"]) >= MAX_ADDED_PLATES:
            raise ValueError("This atlas already has as many added plates as it can hold")
        raw = dict(change.get("add_plate") or {})
        raw["file"] = added_stem(raw.get("title") or "plate", taken, len(taken))
        if not raw.get("title"):
            raw["title"] = "Atlas plate"
        plate = _added_plate(raw)
        if plate is None:
            raise ValueError("A new plate needs a frame and a source")
        out["added_plates"].append(plate)
        made["file"] = plate["file"]
        return normalise(out), made
    if "duplicate" in change:
        if len(out["added_plates"]) >= MAX_ADDED_PLATES:
            raise ValueError("This atlas already has as many added plates as it can hold")
        source_stem = plate_stem(change.get("duplicate"))
        base = dict(change.get("from") or {})
        original = next((row for row in out["added_plates"] if row["file"] == source_stem), None)
        title = _text(base.get("title")) or (original or {}).get("title") or "Atlas plate"
        raw = {"title": f"{title} (copy)"[:TITLE_LIMIT],
               "region": base.get("region") or (original or {}).get("region"),
               "source": (original or {}).get("source") or {"kind": "rectangle"},
               "kind": base.get("kind") or (original or {}).get("kind"),
               "mode": base.get("mode") or (original or {}).get("mode")}
        raw["file"] = added_stem(raw["title"], taken, source_stem)
        plate = _added_plate(raw)
        if plate is None:
            raise ValueError("This plate has no frame to copy")
        out["added_plates"].append(plate)
        # The copy starts as the original looks now, edits and all.
        row = _plate_row(out, source_stem)
        row.pop("title", None)
        if row:
            out["plates"][plate["file"]] = row
        order = list(out["order"])
        if source_stem in order:
            order.insert(order.index(source_stem) + 1, plate["file"])
            out["order"] = order
        made["file"] = plate["file"]
        return normalise(out), made
    if "remove" in change:
        stem = plate_stem(change.get("remove"))
        if not stem or not _PLATE.match(stem):
            raise ValueError("Name the plate to delete")
        if stem in taken:
            out["added_plates"] = [row for row in out["added_plates"] if row["file"] != stem]
        else:
            out["removed"] = sorted(set(out["removed"]) | {stem})
        out["plates"].pop(stem, None)
        out["order"] = [row for row in out["order"] if row != stem]
        return normalise(out), made
    if "restore" in change:
        stem = plate_stem(change.get("restore"))
        out["removed"] = [row for row in out["removed"] if row != stem]
        return normalise(out), made

    stem = plate_stem(change.get("plate"))
    if not stem or not _PLATE.match(stem):
        raise ValueError("A plate change must name its plate")
    row = _plate_row(out, stem)
    reset = change.get("reset")
    if reset is True:
        out["plates"].pop(stem, None)
        return normalise(out), made
    if reset in ("stamps", "frame", "layers", "titles", "look"):
        for name in {"stamps": ("stamps", "added"), "frame": ("frame",),
                     "layers": ("layers",), "titles": ("title", "subtitle"),
                     "look": ("look",)}[reset]:
            row.pop(name, None)
    elif "stamp" in change:
        key = change.get("stamp")
        if not valid_stamp_key(key):
            raise ValueError("A stamp change must name the stamp")
        stamps = dict(row.get("stamps") or {})
        edit = _stamp_edit(change.get("edit"))
        if edit:
            stamps[key] = edit
        else:
            stamps.pop(key, None)
        row["stamps"] = stamps
    elif "add_stamp" in change:
        added = list(row.get("added") or [])
        if len(added) >= MAX_ADDED_STAMPS:
            raise ValueError("This plate already has as many added stamps as it can hold")
        raw = dict(change.get("add_stamp") or {})
        raw["id"] = _new_id(json.dumps(raw, sort_keys=True, default=str), (s["id"] for s in added))
        stamp = _added_stamp(raw)
        if stamp is None:
            raise ValueError("A new stamp needs a kind from the catalogue and a place on the plate")
        added.append(stamp)
        row["added"] = added
        made["id"] = stamp["id"]
    elif "added_stamp" in change:
        ident = str(change.get("added_stamp") or "")
        added = list(row.get("added") or [])
        index = next((i for i, stamp in enumerate(added) if stamp["id"] == ident), None)
        if index is None:
            raise ValueError("That added stamp is not on this plate")
        edit = change.get("edit")
        if not edit or (isinstance(edit, Mapping) and edit.get("hidden")):
            del added[index]
        else:
            merged = dict(added[index])
            for name in ("at", "size", "kind", "ref", "ref_at"):
                if isinstance(edit, Mapping) and name in edit:
                    if edit[name] is None:
                        merged.pop(name, None)
                    else:
                        merged[name] = edit[name]
            stamp = _added_stamp(merged)
            if stamp is None:
                raise ValueError("That stamp edit could not be read")
            added[index] = stamp
        row["added"] = added
    elif "frame" in change:
        frame = _frame(change.get("frame"))
        if change.get("frame") and not frame:
            raise ValueError("A frame needs a centre and an extent")
        if frame:
            row["frame"] = frame
        else:
            row.pop("frame", None)
    elif "title" in change or "subtitle" in change:
        for name in ("title", "subtitle"):
            if name in change:
                text = _text(change.get(name))
                if text:
                    row[name] = text
                else:
                    row.pop(name, None)
    elif "compass_rose" in change:
        from .furniture_designs import clean_params
        if change["compass_rose"] is None:
            row.pop("compass_rose", None)
        else:
            row["compass_rose"] = clean_params("compass", change["compass_rose"])
    elif "plate_border" in change:
        from .furniture_designs import clean_params
        if change["plate_border"] is None:
            row.pop("plate_border", None)
        else:
            row["plate_border"] = clean_params("border", change["plate_border"])
    elif "cartouche" in change:
        from .furniture_designs import clean_params
        if change["cartouche"] is None:
            row.pop("cartouche", None)
        else:
            row["cartouche"] = clean_params("cartouche", change["cartouche"])
    elif "compass_scale" in change:
        if type(change["compass_scale"]) is not bool:
            raise ValueError("Compass and scale bar must be on or off")
        if change["compass_scale"]:
            row["compass_scale"] = True
        else:
            row.pop("compass_scale", None)
    elif "look" in change:
        look = _look(change.get("look"))
        if change.get("look") and not look:
            raise ValueError("Unknown plate look")
        if look:
            row["look"] = look
        else:
            row.pop("look", None)
    elif "realm_palette" in change:
        raw_pal = change.get("realm_palette")
        if raw_pal in (None, ""):
            row.pop("realm_palette", None)
        else:
            pal = _realm_palette(raw_pal)
            if not pal:
                raise ValueError("Unknown realm palette")
            row["realm_palette"] = pal
    elif "layers" in change:
        if not isinstance(change.get("layers"), Mapping):
            raise ValueError("Layers must be named with on or off")
        layers = dict(row.get("layers") or {})
        for name, on in change["layers"].items():
            if name not in LAYERS:
                raise ValueError("Unknown plate layer")
            if on is False:
                layers[name] = False
            else:
                layers.pop(name, None)
        row["layers"] = layers
    else:
        raise ValueError("This plate change could not be read")
    _put_plate(out, stem, row)
    return normalise(out), made


# ---------------------------------------------------------------------------
# Rebuilds
# ---------------------------------------------------------------------------

def carry(doc: Mapping[str, Any],
          fate_of: Callable[[str, str], Tuple[str, Optional[str]]]
          ) -> Tuple[Dict[str, Any], List[Tuple[str, str, Optional[str]]]]:
    """Re-key the edits keyed to places to the ids those places have now.

    ``fate_of(bucket, ident)`` answers ``("keep" | "move" | "release", id
    now)`` (world/name_continuity ``Fates.of``). A settlement stamp's edit
    moves with its settlement or is let go; an added stamp linked to a place
    the rebuild did not find stays where it was put, unlinked; a plate
    framed on such a place keeps its last frame as a rectangle. Returns the
    carried document and ``(fate, ref, ref now)`` for every change.
    """
    doc = normalise(doc)
    changes: List[Tuple[str, str, Optional[str]]] = []

    def follow(ref: str) -> Tuple[str, Optional[str]]:
        bucket, _, ident = ref.partition(":")
        fate, new = fate_of(bucket, ident)
        if fate == "move" and new is not None:
            changes.append(("move", ref, f"{bucket}:{new}"))
            return "move", f"{bucket}:{new}"
        if fate == "release":
            changes.append(("release", ref, None))
            return "release", None
        return "keep", ref

    for stem, row in list(doc["plates"].items()):
        stamps = {}
        moving = {}
        for key, edit in (row.get("stamps") or {}).items():
            if not key.startswith("cities:"):
                stamps[key] = edit
                continue
            fate, now = follow(key)
            if fate == "keep":
                stamps[key] = edit
            elif fate == "move":
                moving[now] = edit
        if row.get("stamps"):
            row["stamps"] = {**stamps, **moving}
        for stamp in row.get("added") or []:
            if stamp.get("ref"):
                fate, now = follow(stamp["ref"])
                if fate == "release":
                    stamp.pop("ref", None)
                    stamp.pop("ref_at", None)
                elif now:
                    stamp["ref"] = now
        doc["plates"][stem] = row
    for plate in doc["added_plates"]:
        ref = plate["source"].get("ref")
        if not ref or plate["source"]["kind"] == "own":
            continue
        fate, now = follow(ref)
        if fate == "release":
            plate["source"] = {"kind": "rectangle"}
        elif now:
            plate["source"]["ref"] = now
    return normalise(doc), changes


# ---------------------------------------------------------------------------
# Plans: which plates there are, framed how
# ---------------------------------------------------------------------------

def _cells_of(source: Mapping[str, Any], ctx: Mapping[str, Any]):
    """The cells of the place a plate is framed on, or None."""
    import numpy as np
    kind, ref = source.get("kind"), str(source.get("ref") or "")
    grid, land = ctx["grid"], np.asarray(ctx["land"], dtype=bool)
    _bucket, _, ident = ref.partition(":")
    if kind == "realm":
        realm = getattr(ctx.get("settle"), "realm", None)
        if realm is None or np.shape(realm) != land.shape or not ident.startswith("C"):
            return None
        return np.argwhere(land & (np.asarray(realm) == int(ident[1:]) - 1))
    if kind == "continent":
        from .analysis import CONTINENT_MIN_AREA_KM2, label_components, numbered
        _, comps = label_components(grid, land, min_area_km2=CONTINENT_MIN_AREA_KM2)
        order = ((ctx.get("names") or {}).get("feature_order") or {}).get("continents")
        for number, comp in numbered(comps, order):
            if f"L{number}" == ident:
                return np.asarray(comp["cells"])
        return None
    if kind == "own":
        from .own_regions import own_masks
        try:
            mask = own_masks(ctx["world_dir"]).get(ident)
        except (OSError, ValueError, KeyError):
            return None
        return None if mask is None or np.shape(mask) != land.shape else np.argwhere(mask)
    if kind == "natural":
        from .own_regions import natural_map
        try:
            natural = natural_map(ctx["world_dir"])
            number = int(ident.split("_", 1)[1])
        except (OSError, ValueError, KeyError, IndexError):
            return None
        if np.shape(natural) != land.shape:
            return None
        return np.argwhere(np.asarray(natural) == number)
    if kind == "city":
        place = city_place(ctx.get("civ"), ref)
        return None if place is None else np.array([[int(place["row"]), int(place["col"])]])
    return None


def city_place(civ: Any, ref: str) -> Optional[Mapping[str, Any]]:
    """The settlement record a ``cities:`` (or a realm's seat, ``realms:``) id names."""
    if civ is None:
        return None
    bucket, _, ident = str(ref).partition(":")
    lists = {"C": getattr(civ, "cradles", None), "s": getattr(civ, "secondary", None),
             "t": getattr(civ, "towns", None)}
    if bucket == "realms":
        ident = ident if ident.startswith("C") else ""
    if not ident or ident[0] not in lists or not ident[1:].isdigit():
        return None
    rows = lists[ident[0]] or []
    index = int(ident[1:]) - 1
    return rows[index] if 0 <= index < len(rows) else None


def place_region(source: Mapping[str, Any], ctx: Mapping[str, Any]) -> Optional[Tuple[float, ...]]:
    """A plate's window framed on its place's ground now, or None."""
    from .plates import _whole_window, _window_from_km
    cells = _cells_of(source, ctx)
    if cells is None or not len(cells):
        return None
    grid, cfg = ctx["grid"], ctx["cfg"]
    if source.get("kind") == "city":
        row, col = cells[0]
        lat = 90.0 - (row + 0.5) * 180.0 / grid.h
        lon = -180.0 + (col + 0.5) * 360.0 / grid.w
        return tuple(_window_from_km(grid, lat, lon, float(cfg.plate_region_km) * 0.6, wrap=True))
    return tuple(_whole_window(grid, cells, float(cfg.plate_region_km) * 0.6))


def plan(plates: Sequence[Mapping[str, Any]], doc: Mapping[str, Any], cfg: Any,
         ctx: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """The plate list as the author left it: deleted plates gone, added ones
    in, each added plate framed on its place's ground when ``ctx`` (grid,
    cfg, land, settle, civ, names, world_dir) can find it there."""
    doc = normalise(doc)
    removed = set(doc["removed"])
    out = [dict(plate) for plate in plates if plate_stem(plate.get("file")) not in removed]
    present = {plate_stem(plate.get("file")) for plate in out}
    for added in doc["added_plates"]:
        if added["file"] in present:
            continue
        region = tuple(added["region"])
        if ctx is not None and added["source"]["kind"] != "rectangle":
            region = place_region(added["source"], ctx) or region
        kind = added.get("kind") or "region"
        out.append({
            "kind": kind, "file": added["file"], "title": added["title"],
            "mode": added.get("mode"), "region": region, "added_plate": True,
            "width_px": int(getattr(cfg, "plate_width_continent" if kind == "continent"
                                    else "plate_width_region")),
            "why": "a plate you added",
        })
    return out


def dress(plate: Mapping[str, Any], doc: Mapping[str, Any]) -> Dict[str, Any]:
    """One plate as the author framed and titled it, for the renderer.

    A frame edit replaces the plate's window; the planned window is kept as
    ``planned_region`` so a reset frame goes back to it
    (world/deferred_atlas.py ``_authored_completed_plates``). A world sheet
    keeps its frame: only its title is the author's.
    """
    plate = dict(plate)
    if plate.get("planned_region") is not None:
        plate["region"] = plate.pop("planned_region")
    plate.pop("rotation", None)
    plate.pop("plate_edits", None)
    doc = normalise(doc)
    stem = plate_stem(plate.get("file"))
    digest = plate_digest(doc, stem)
    if digest:
        # A plate kept by a rebuild is kept only while its edits are the same.
        plate["plate_edits"] = digest
    row = doc["plates"].get(stem, {})
    if row.get("title"):
        plate["title"] = row["title"]
        plate.pop("title_ref", None)
    frame = row.get("frame")
    if frame and plate.get("kind") != "world":
        if plate.get("region") is not None:
            plate["planned_region"] = list(plate["region"])
        plate["region"] = frame_region(frame)
        if frame.get("rotation"):
            plate["rotation"] = float(frame["rotation"])
    return plate


def ordered(rows: Sequence[Any], doc: Mapping[str, Any],
            stem_of: Callable[[Any], str] = lambda row: str(row)) -> List[Any]:
    """``rows`` in the author's plate order; unlisted plates keep their own
    order, after the listed plates before them."""
    order = {stem: i for i, stem in enumerate(normalise(doc)["order"])}
    if not order:
        return list(rows)
    keyed = []
    last = -1.0
    for index, row in enumerate(rows):
        stem = plate_stem(stem_of(row))
        if stem in order:
            last = float(order[stem])
            keyed.append((last, 0, index, row))
        else:
            keyed.append((last, 1, index, row))
    return [row for *_key, row in sorted(keyed, key=lambda item: item[:3])]


def is_added(stem: str) -> bool:
    return bool(_ADDED.match(plate_stem(stem)))


def title_for(doc: Mapping[str, Any], stem: str) -> Optional[str]:
    """The title the author gave a plate, or an added plate's own."""
    doc = normalise(doc)
    stem = plate_stem(stem)
    row = doc["plates"].get(stem) or {}
    if row.get("title"):
        return row["title"]
    added = next((plate for plate in doc["added_plates"] if plate["file"] == stem), None)
    return added["title"] if added else None


# ---------------------------------------------------------------------------
# The Atlas screen's editor
# ---------------------------------------------------------------------------

#: How many settlements the editor offers to frame a plate on or link to.
MAX_PLACE_CITIES = 400


def places(world_dir: str) -> List[Dict[str, Any]]:
    """The places a plate may be framed on and a stamp linked to, by id."""
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names") if isinstance(summary.get("names"), dict) else {}
    out: List[Dict[str, Any]] = []
    for ident, name in sorted((names.get("continents") or {}).items()):
        if re.fullmatch(r"L\d+", str(ident)) and name:
            out.append({"kind": "continent", "ref": f"continents:{ident}", "name": str(name)})
    for ident, name in sorted((names.get("realms") or {}).items(),
                              key=lambda item: int(str(item[0])[1:] or 0)
                              if str(item[0])[1:].isdigit() else 0):
        if re.fullmatch(r"C\d+", str(ident)) and name:
            out.append({"kind": "realm", "ref": f"realms:{ident}", "name": str(name)})
    try:
        from .own_regions import effective_natural_regions, own_regions
        for row in own_regions(world_dir):
            if row.get("name"):
                out.append({"kind": "own", "ref": f"own:{row['id']}", "name": str(row["name"])})
        for row in effective_natural_regions(world_dir):
            if row.get("name"):
                out.append({"kind": "natural", "ref": f"regions:{row['id']}", "name": str(row["name"])})
    except (OSError, ValueError, KeyError):
        pass
    cities = names.get("cities") or {}
    tier = {"C": 0, "s": 1, "t": 2}
    rows = sorted(((ident, name) for ident, name in cities.items()
                   if re.fullmatch(r"[Cst]\d+", str(ident)) and name),
                  key=lambda item: (tier[item[0][0]], int(item[0][1:])))
    for ident, name in rows[:MAX_PLACE_CITIES]:
        out.append({"kind": "city", "ref": f"cities:{ident}", "name": str(name),
                    "capital": ident.startswith("C")})
    return out


def plate_records(world_dir: str) -> Dict[str, Dict[str, Any]]:
    """Each drawn plate's record by stem, the named one first."""
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    out: Dict[str, Dict[str, Any]] = {}
    for row in summary.get("atlas_plates") or []:
        if not isinstance(row, dict):
            continue
        stem = plate_stem(row.get("source_file") or row.get("file"))
        if stem not in out or str(row.get("variant") or "named") == "named":
            out[stem] = row
    return out


def _fallback_frame(world_dir: str, record: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """A plate's frame from its record, for a sheet drawn without names."""
    try:
        import numpy as np
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
            height, width = (int(v) for v in saved["land"].shape)
    except (OSError, KeyError, ValueError):
        return None
    from .atlas import plate_window
    from .plate_memory import plate_height
    from .sphere import Grid
    grid = Grid(width, height, 1.0)
    region = record.get("region")
    r0, r1, c0, c1 = plate_window(grid, tuple(region) if region else None)
    plate_w = int(record.get("width_px") or 0)
    if plate_w <= 0:
        return None
    plate_h = plate_height(plate_w, r1 - r0, c1 - c0)
    return {"width": plate_w, "height": plate_h, "sheet_height": plate_h,
            "projection": "equirectangular",
            "north": round(90.0 - r0 * 180.0 / grid.h, 5),
            "south": round(90.0 - r1 * 180.0 / grid.h, 5),
            "west": round(-180.0 + c0 * 360.0 / grid.w, 5),
            "east": round(-180.0 + c1 * 360.0 / grid.w, 5)}


def editor_state(world_dir: str, stem: str = "") -> Dict[str, Any]:
    """What the Atlas screen's plate editor shows: the edits, one plate's
    record, frame and stamps, the stamp catalogue, the layers and the places
    a plate or stamp may follow, and the plates list."""
    doc = load(world_dir)
    stem = plate_stem(stem)
    records = plate_records(world_dir)
    record = records.get(stem) or {}
    audit = record.get("label_audit") if isinstance(record.get("label_audit"), dict) else {}
    frame = audit.get("frame") or (_fallback_frame(world_dir, record) if record else None)
    stamps = read_stamps(world_dir, stem) if stem else {}
    listed = []
    for row_stem, row in records.items():
        listed.append({"file": row_stem, "title": title_for(doc, row_stem) or row.get("title") or row_stem,
                       "kind": row.get("kind") or "region", "added": is_added(row_stem),
                       "removed": row_stem in doc["removed"]})
    for added in doc["added_plates"]:
        if added["file"] not in records:
            listed.append({"file": added["file"], "title": added["title"], "kind": added.get("kind") or "region",
                           "added": True, "removed": False, "not_drawn": True})
    listed.sort(key=lambda row: row["file"])
    from .planar_grid import sheet_of
    sheet = sheet_of(world_dir)
    return {
        # A flat world's sheet, km across and down: the editor frames its
        # plates in km (a frame degree is a fixed number of km on a sheet).
        **({"sheet_km": [sheet.width_km, sheet.height_km]} if sheet is not None else {}),
        "edits": doc,
        "plate": stem,
        "record": {key: record.get(key) for key in ("kind", "title", "mode", "region", "planned_region",
                                                     "rotation", "projection", "width_px")
                   if record.get(key) is not None},
        "frame": frame,
        "stamps": stamps.get("rows") or [],
        "missing_stamps": stamps.get("missing") or [],
        "catalogue": [{"kind": kind, "group": spec["group"]} for kind, spec in STAMPS.items()],
        "groups": list(GROUPS),
        "layers": list(LAYERS),
        "places": places(world_dir),
        "plates": ordered(listed, doc, lambda row: row["file"]),
    }


def retire_plate(world_dir: str, stem: str) -> None:
    """Put a deleted added plate's sheets aside and drop its records."""
    from .manifest import atomic_write_json, read_json
    from .sheet_files import find_sheet
    from .windows_safe import replace_file
    plates_dir = os.path.join(world_dir, "plates")
    stem = plate_stem(stem)
    for name in (stem, f"{stem}-unlabelled"):
        path = find_sheet(os.path.join(plates_dir, name))
        if path:
            retired = os.path.join(plates_dir, "retired")
            os.makedirs(retired, exist_ok=True)
            replace_file(path, os.path.join(retired, os.path.basename(path)))
    sidecar = os.path.join(plates_dir, stem + STAMPS_SUFFIX)
    if os.path.isfile(sidecar):
        os.remove(sidecar)
    summary_path = os.path.join(world_dir, "world_summary.json")
    summary = read_json(summary_path, {}) or {}
    rows = summary.get("atlas_plates") or []
    kept = [row for row in rows if not (isinstance(row, dict) and plate_stem(
        row.get("source_file") or row.get("file")) == stem)]
    if len(kept) != len(rows):
        summary["atlas_plates"] = kept
        atomic_write_json(summary_path, summary)

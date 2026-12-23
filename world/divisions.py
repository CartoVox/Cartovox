"""Divisions within divisions: a realm's provinces cut into counties, the
counties into baronies, the baronies into domains.

world/provinces.py divides each realm among its towns. An author who wants to
go further in -- a duchy's counties, a county's baronies -- chooses how many
levels below the realm the world is divided (``lore_overrides.provinces.depth``,
1 to 4), and may give one realm a depth of its own
(``lore_overrides.provinces.realm_depths``, by realm id): a great kingdom
counted down to its baronies beside a city state left in its provinces. One
is the provinces alone; new worlds default to two levels. Each deeper level
divides every division of the level above
the way the provinces divide a realm. The parent's own seat is always one of
the seats and its other settlements come next, the greatest first; the parts
are grown from the seats over the ground by travel cost, so a county's border
falls on a ridge or a great river, and every cell of a duchy is in exactly one
of its counties. A division with fewer settlements than parts seats the rest
at manors, placed on low ground as far from the other seats as the division
reaches and named in the realm's own tongue.

Each level is named in the realm's own words, one step down a ladder from its
word for a province: a Duchy's parts are Counties, a County's Baronies, a
Barony's Domains; a Wilayat's are Sanjaks, a Theme's Tourmai.

Only a world divided deeper than its provinces has the files:
``divisions.json`` (every level's rows and the borders between divisions of one
realm, as lines) and ``divisions.npz`` (which division of each level every cell
is in). They are not copied into the lore: four levels deep a world has
thousands of divisions, and the lore is written twice and read by the browser
whole. Readers ask :func:`current`, which names the rows as they are read and
divides the world again first if a rebuild moved the provinces or the ground
under them. A division's id is its level and its seat (``d2_t23``, or
``d3_x40_512`` for a manor at row 40, column 512), so a name an author gives it
holds for as long as that seat still seats it; the names live with the
provinces' in ``lore_overrides.provinces.edits``.

Cost, measured on seed 991 at Full (1440 x 720, 140 provinces): two levels
0.4 s, three 1.1 s, four 3.7 s, for 560, 2,213 and 7,757 divisions below the
provinces; the four-level files are 5.7 MB of JSON and 0.16 MB of rasters.
"""
from __future__ import annotations


import copy
import functools
import heapq
import json
import math
import os
import re
import zlib
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import provinces
from .freshness import input_stamp
from .manifest import read_shared_json

SCHEMA_VERSION = 1
FILE = "divisions.json"
RASTER = "divisions.npz"

MAX_DEPTH = 4
DEFAULT_DEPTH = 2
DEPTH_LABELS = {1: "Provinces only", 2: "Two levels", 3: "Three levels", 4: "Four levels"}
#: How many parts a division is cut into, at each of the provinces' sizes.
CHILDREN = {"fewer": 3, "balanced": 4, "more": 5}
#: A part holds at least this many cells; a division too small for two such
#: parts is not divided further.
MIN_CELLS = 4
#: At most this many divisions at each level, the whole world over. The
#: largest divisions are divided first; the rest stay whole.
LEVEL_CAP = {2: 1500, 3: 4000, 4: 9000}

#: Each language's words for its divisions, from the greatest down. A rank
#: holds the words of one size; a realm's province word finds its rank, and
#: each level below takes the first word of the next rank. ``{}`` is the seat.
LADDERS: Dict[str, Tuple[Tuple[str, ...], ...]] = {
    "default": (("Province of {}", "March of {}"), ("County of {}",), ("Barony of {}",),
                ("Domain of {}",), ("Manor of {}",)),
    "vahlen": (("{} Shire", "{} March"), ("Hundred of {}",), ("Tithing of {}",),
               ("Township of {}",), ("Steading of {}",)),
    "aeloria": (("Duchy of {}", "Vale of {}"), ("County of {}",), ("Barony of {}",),
                ("Domain of {}",), ("Manor of {}",)),
    "qadir": (("Wilayat of {}", "Emirate of {}", "Province of {}"), ("Sanjak of {}",),
              ("Qada of {}",), ("Nahiya of {}",), ("Qarya of {}",)),
    "shen": (("{} Province", "{} Domain"), ("Prefecture of {}",), ("{} County",),
             ("{} Township",), ("{} Village",)),
    "motu": (("{} District", "Lands of {}", "{} Reach"), ("{} Kin-lands",), ("{} Strand",),
             ("{} Garden",), ("{} Homestead",)),
    "khorash": (("Hold of {}", "Fastness of {}"), ("Barony of {}",), ("Delving of {}",),
                ("Hall of {}",), ("Hearth of {}",)),
    "french": (("Duchy of {}", "Province of {}"), ("Comté of {}",), ("Vicomté of {}",),
               ("Barony of {}",), ("Seigneurie of {}",), ("Fief of {}",)),
    "russian": (("Governorate of {}", "Oblast of {}"), ("Uezd of {}",), ("Volost of {}",),
                ("Selo of {}",), ("Derevnya of {}",), ("Khutor of {}",)),
    "latin": (("Diocese of {}",), ("Provincia {}", "Province of {}"), ("Civitas {}",),
              ("Pagus {}",), ("Vicus {}",), ("Villa {}",)),
    "old_english": (("Earldom of {}",), ("{} Shire",), ("Hundred of {}",), ("Tithing of {}",),
                    ("Vill of {}",), ("Hide of {}",)),
    "spanish": (("Province of {}",), ("Marquesado of {}",), ("County of {}",),
                ("Señorío of {}",), ("Villa of {}",), ("Aldea of {}",)),
    "cherokee": (("{} District", "Lands of {}", "Towns of {}"), ("{} Town",), ("{} Village",),
                 ("{} Fields",), ("{} Homestead",)),
    "greek": (("Satrapy of {}",), ("Theme of {}", "Nome of {}"), ("Tourma of {}",),
              ("Droungos of {}",), ("Bandon of {}",), ("Chorion of {}",)),
    "norse": (("Jarldom of {}",), ("{} Fylke",), ("Hundred of {}",), ("Skipreide of {}",),
              ("Bygd of {}",), ("Garth of {}",)),
    "arabic": (("Wilayat of {}", "Emirate of {}", "Province of {}"), ("Sanjak of {}",),
               ("Qada of {}",), ("Nahiya of {}",), ("Qarya of {}",)),
    "japanese": (("{} Province", "{} Domain", "Prefecture of {}"), ("{} District",),
                 ("{} Township",), ("{} Village",), ("{} Hamlet",)),
}


# ---------------------------------------------------------------------------
# The author's part
# ---------------------------------------------------------------------------

def clean_depth(value: Any) -> int:
    try:
        depth = int(value)
    except (TypeError, ValueError):
        return 1
    return max(1, min(MAX_DEPTH, depth))


def depth_of(overrides: Any) -> int:
    return clean_depth((overrides or {}).get("depth") if isinstance(overrides, Mapping) else 1)


def settings_for(world_dir: str, overrides: Any) -> Dict[str, Any]:
    """Use explicit hierarchy choices, then saved divisions, then defaults.

    A legacy world may have divisions without a corresponding override key.
    Reading it must retain that depth and size rather than replace its data.
    """
    settings = dict(overrides) if isinstance(overrides, Mapping) else {}
    saved = _saved_settings(world_dir)
    settings.setdefault("depth", saved["depth"])
    settings.setdefault("size", saved["size"])
    if ((not isinstance(overrides, Mapping) or "depth" not in overrides)
            and "realm_depths" not in settings and saved["realm_depths"]):
        settings["realm_depths"] = dict(saved["realm_depths"])
    return settings


#: What ``settings_for`` reads from each world's saved divisions and
#: provinces, by the two files' stamps. Every read of the lore overrides
#: asks for it, six times in a lore save, and each parsed both files whole.
_SETTINGS: Dict[str, Tuple[tuple, Dict[str, Any]]] = {}


def _saved_settings(world_dir: str) -> Dict[str, Any]:
    from .freshness import stat_stamp
    root = os.path.abspath(world_dir)
    stamps = tuple(stat_stamp(os.path.join(root, name)) for name in (FILE, provinces.FILE))
    # Without the files the divisions may be held in memory (``HELD``),
    # which no stamp follows: read them afresh.
    kept = all(stamp[0] not in ("missing", "unreadable") for stamp in stamps)
    held = _SETTINGS.get(root) if kept else None
    if held is not None and held[0] == stamps:
        return held[1]
    saved = read(world_dir) or {}
    first = provinces.read(world_dir) or {}
    facts = {"depth": clean_depth(saved.get("world_depth", saved.get("depth", DEFAULT_DEPTH))),
             "size": first.get("size") or saved.get("size") or "balanced",
             "realm_depths": copy.deepcopy(saved.get("realm_depths"))}
    if kept:
        _SETTINGS.pop(root, None)
        _SETTINGS[root] = (stamps, facts)
        while len(_SETTINGS) > 8:
            _SETTINGS.pop(next(iter(_SETTINGS)))
    return facts


def realm_depths_of(overrides: Any) -> Dict[str, int]:
    """The realms the author gave a depth of their own, by realm id; a realm
    at the world's depth is not listed."""
    value = (overrides or {}).get("realm_depths") if isinstance(overrides, Mapping) else None
    world = depth_of(overrides)
    out = {}
    for key, depth in (value.items() if isinstance(value, Mapping) else ()):
        depth = clean_depth(depth)
        if str(key) and depth != world:
            out[str(key)] = depth
    return dict(sorted(out.items()))


def deepest(overrides: Any) -> int:
    """How many levels the deepest realm goes: the world's depth, or deeper
    where one realm asks for more."""
    return max([depth_of(overrides), *realm_depths_of(overrides).values()])


def options() -> Dict[str, Any]:
    return {"depths": [{"id": depth, "label": label} for depth, label in DEPTH_LABELS.items()]}


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------

def _ladder_for(family: Optional[str], specs: Mapping[str, Mapping[str, Any]]):
    """The ladder a realm speaking ``family`` names its divisions by, found the
    way world/provinces.py finds its word for a province."""
    if family in LADDERS:
        return LADDERS[str(family)]
    spec = specs.get(str(family)) or {}
    if spec.get("sounds"):
        return LADDERS["default"]
    flavours = (spec.get("tongue") or {}).get("flavours") or {}
    if flavours:
        dominant = sorted(flavours.items(), key=lambda kv: (-float(kv[1]), kv[0]))[0][0]
        return LADDERS.get(dominant, LADDERS["default"])
    return LADDERS["default"]


def level_terms(province_term: str, family: Optional[str],
                specs: Mapping[str, Mapping[str, Any]]) -> Dict[int, str]:
    """The realm's word for each level below its provinces (2..MAX_DEPTH).

    A province word the ladder does not hold stands at its top rank, so its
    parts take the next rank's word; the smallest word repeats past the end.
    """
    ladder = _ladder_for(family, specs)
    rank = next((index for index, words in enumerate(ladder) if province_term in words), 0)
    return {level: ladder[min(len(ladder) - 1, rank + level - 1)][0]
            for level in range(2, MAX_DEPTH + 1)}


def term_word(term: str) -> str:
    """The word a term names a division by: "County of {}" is a County."""
    word = str(term or "").replace("{}", " ").split()
    word = [part for part in word if part.lower() != "of"]
    return " ".join(word) or "Division"


def plural(word: str) -> str:
    if word.endswith("y") and len(word) > 1 and word[-2].lower() not in "aeiou":
        return word[:-1] + "ies"
    # A word that is already plural ("Lands of {}", "{} Kin-lands") stays as it
    # is: the Landmarks overlay listed "Kin-landses and the like".
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word
    if word.endswith(("s", "sh", "ch", "x")):
        return word + "es"
    return word + "s"


class _Manors:
    """Names for seats that are not settlements, in the realm's own tongue."""

    def __init__(self, seed: int, specs: Mapping[str, Mapping[str, Any]], taken: Sequence[str],
                 spoken: Sequence[str] = ()):
        self.seed = int(seed)
        self.specs = dict(specs or {})
        # A seat whose realm has no recorded tongue is named in one the world
        # speaks, never in a family its brief left out.
        self.spoken = [str(key) for key in spoken if key]
        self.languages: Dict[str, Any] = {}
        self.taken = {str(name).casefold() for name in taken}

    def name(self, family: Optional[str], key: str) -> str:
        from .names import FAMILIES, Language, installed_tongues
        rng = np.random.default_rng(zlib.crc32(f"{self.seed}:manor:{key}".encode()))
        with installed_tongues(self.specs):
            fallback = next((key for key in self.spoken if key in FAMILIES or key in self.specs),
                            next(iter(FAMILIES)))
            chosen = str(family) if family in FAMILIES or family in self.specs else fallback
            language = self.languages.get(chosen)
            if language is None:
                language = self.languages[chosen] = Language(
                    chosen, zlib.crc32(f"{self.seed}:manors:{chosen}".encode()))
            name = ""
            for _ in range(8):
                name = str(language.draft(rng, "city")[1] or "").strip()
                if name and name.casefold() not in self.taken:
                    break
        name = name or f"Manor {key}"
        self.taken.add(name.casefold())
        return name


# ---------------------------------------------------------------------------
# The division
# ---------------------------------------------------------------------------

def _window(mask: np.ndarray) -> Tuple[int, int, int, int, bool]:
    """(r0, r1, shift, width, wraps): the rows a division spans, and how far
    to roll its columns so it sits in one run of ``width`` columns from 0.
    ``wraps`` is a division that goes all the way round, whose window keeps
    the whole sheet and its seam."""
    rows = np.flatnonzero(mask.any(axis=1))
    cols = mask[rows[0]:rows[-1] + 1].any(axis=0)
    w = mask.shape[1]
    filled = np.flatnonzero(cols)
    if filled.size == w:
        return int(rows[0]), int(rows[-1]) + 1, 0, w, True
    # The widest run of empty columns, walking round the seam, is where the
    # window is cut.
    gaps = np.diff(np.concatenate([filled, [filled[0] + w]]))
    widest = int(np.argmax(gaps))
    start = int(filled[(widest + 1) % filled.size])
    width = int(w - (gaps[widest] - 1))
    return int(rows[0]), int(rows[-1]) + 1, -start, width, False


def _flood(sub: np.ndarray, seats: Sequence[Mapping[str, Any]], elevation: np.ndarray,
           drainage: np.ndarray, lat: np.ndarray, *, radius_km: float, grid_w: int,
           grid_h: int, wraps: bool, sheet=None) -> np.ndarray:
    """Which seat governs each cell of one window: -1 outside the division.

    The provinces' flood (world/provinces.py) on a window cut round one
    division: the same costs -- steep ground dear, a great river a border --
    at the grid's own resolution, since a division is small enough to walk
    cell by cell."""
    H, W = sub.shape
    ok = sub.ravel().tolist()
    mult = (1.0 + 2.0 * np.clip((elevation - 900.0) / 1800.0, 0.0, 1.5)).ravel().tolist()
    river = (drainage >= provinces.RIVER_KM2).ravel().tolist()
    if sheet is None:
        dy = math.pi * radius_km / grid_h
        dx = np.maximum(2.0 * math.pi * radius_km / grid_w * np.cos(np.radians(lat)), 0.05 * dy).tolist()
    else:
        # A flat world's sheet: every cell the same size, and its east and
        # west edges meet only on a torus.
        dy = sheet.dy_km(grid_h)
        dx = [sheet.dx_km(grid_w)] * H
        wraps = wraps and sheet.wraps
    n = H * W
    dist = [math.inf] * n
    owner = [-1] * n
    heap: List[Tuple[float, int, int]] = []
    weights = [provinces.SEAT_WEIGHT[min(int(seat["tier"]), 2)] for seat in seats]
    for index, seat in enumerate(seats):
        f = seat["wr"] * W + seat["wc"]
        if ok[f] and owner[f] < 0:
            dist[f], owner[f] = 0.0, index
            heap.append((0.0, f, index))
    heapq.heapify(heap)
    river_step = provinces.RIVER_PENALTY * dy
    hypot = math.hypot
    # Latitude fixes each neighbour's length for the entire row. Reuse the
    # same scalar calculation, in the same neighbour order, instead of
    # repeating it for every reached cell. Costs and heap ties stay exact.
    neighbours = [
        [(dj, (i + di) * W,
          hypot(dj * 0.5 * (dx[i] + dx[i + di]), di * dy))
         for di, dj in provinces._NEIGHBOURS if 0 <= i + di < H]
        for i in range(H)
    ]
    while heap:
        d, f, s = heapq.heappop(heap)
        if d > dist[f] or owner[f] != s:
            continue
        i, j = divmod(f, W)
        weight = weights[s]
        for dj, row_start, length in neighbours[i]:
            nj = j + dj
            if nj < 0 or nj >= W:
                if not wraps:
                    continue
                nj %= W
            g = row_start + nj
            if not ok[g]:
                continue
            step = length * mult[g] * weight
            if river[g] and not river[f]:
                step += river_step
            nd = d + step
            if nd < dist[g]:
                dist[g], owner[g] = nd, s
                heapq.heappush(heap, (nd, g, s))
    labels = np.asarray(owner, dtype=np.int32).reshape(H, W)
    # Ground the flood cannot walk to (an island of the division) goes to
    # the nearest seat as the crow flies.
    stray = sub & (labels < 0)
    if stray.any() and sheet is not None:
        si, sj = np.nonzero(stray)
        near = np.stack([np.hypot((si - seat["wr"]) * dy, (sj - seat["wc"]) * dx[0])
                         for seat in seats])
        labels[si, sj] = np.argmin(near, axis=0).astype(np.int32)
    elif stray.any():
        si, sj = np.nonzero(stray)
        slat = np.radians(lat[si])
        best = np.full(si.shape, np.inf)
        pick = np.zeros(si.shape, np.int32)
        for index, seat in enumerate(seats):
            la = math.radians(lat[seat["wr"]])
            dlon = np.radians((sj - seat["wc"]) * 360.0 / grid_w)
            cos = np.sin(slat) * math.sin(la) + np.cos(slat) * math.cos(la) * np.cos(dlon)
            angle = np.arccos(np.clip(cos, -1.0, 1.0))
            nearer = angle < best
            best[nearer], pick[nearer] = angle[nearer], index
        labels[si, sj] = pick
    return labels


def _seats(sub: np.ndarray, elevation: np.ndarray, lat: np.ndarray, cands: Sequence[Dict[str, Any]],
           want: int, *, radius_km: float, grid_w: int, grid_h: int,
           sheet=None) -> List[Dict[str, Any]]:
    """Up to ``want`` seats in one window: the parent's own seat (the first
    candidate) and then, one at a time, whatever stands farthest from every
    seat so far. A settlement that far out takes the seat, the greatest first;
    where none does, a manor is placed at the farthest cell, discounted on
    high ground so it stands in a valley rather than on a peak. A town under
    another seat's walls is never taken just to make up the count, so the
    parts come out near one size."""
    rr, cc = np.nonzero(sub)
    if not rr.size:
        return []
    if sheet is None:
        km_y = rr * (math.pi * radius_km / grid_h)
        km_x = cc * (2.0 * math.pi * radius_km / grid_w) * np.cos(np.radians(lat[rr]))
    else:
        km_y = rr * sheet.dy_km(grid_h)
        km_x = cc * sheet.dx_km(grid_w)
    ease = 1.0 / (1.0 + 2.0 * np.clip((elevation[rr, cc] - 900.0) / 1800.0, 0.0, 1.5))
    position = np.full(sub.shape, -1, np.int64)
    position[rr, cc] = np.arange(rr.size)

    def manor(at: int) -> Dict[str, Any]:
        return {"tier": 2, "wr": int(rr[at]), "wc": int(cc[at]), "manor": True}

    if cands:
        chosen = [cands[0]]
    else:
        # No seat to start from: the cell nearest the middle of the ground.
        middle = int(np.argmin(np.hypot(km_y - km_y.mean(), km_x - km_x.mean())))
        chosen = [manor(middle)]
    first = position[chosen[0]["wr"], chosen[0]["wc"]]
    nearest = np.hypot(km_y - km_y[first], km_x - km_x[first])
    waiting = list(cands[1:])
    while len(chosen) < want:
        score = nearest * ease
        far = int(np.argmax(score))
        if not nearest[far] > 0:
            break
        reach = float(nearest.max())
        pick = next((row for row in waiting if nearest[position[row["wr"], row["wc"]]] >= 0.45 * reach), None)
        if pick is not None:
            waiting.remove(pick)
            at = int(position[pick["wr"], pick["wc"]])
        else:
            pick, at = manor(far), far
        chosen.append(pick)
        nearest = np.minimum(nearest, np.hypot(km_y - km_y[at], km_x - km_x[at]))
    return chosen


def _basis(raster: np.ndarray, rows: Sequence[Mapping[str, Any]], elevation: np.ndarray) -> str:
    """What the divisions were made from: the provinces cell for cell, and
    the ground. A rebuild that changes either divides them again."""
    crc = zlib.crc32(np.ascontiguousarray(raster, dtype=np.int16).tobytes())
    crc = zlib.crc32(json.dumps([[row.get("id"), row.get("seat_id")] for row in rows]).encode(), crc)
    crc = zlib.crc32(np.ascontiguousarray(elevation, dtype=np.float32).tobytes(), crc)
    return f"{crc:08x}"


def divide(province_raster: np.ndarray, province_rows: Sequence[Mapping[str, Any]],
           elevation: np.ndarray, drainage: Optional[np.ndarray], summary: Mapping[str, Any], *,
           radius_km: float, seed: int, depth: int, size: str = "balanced",
           names: Optional[Mapping[str, Any]] = None,
           specs: Optional[Mapping[str, Mapping[str, Any]]] = None,
           realm_depths: Optional[Mapping[str, int]] = None,
           saved: Optional[Mapping[str, Any]] = None,
           seats_of: Optional[Mapping[str, Sequence[str]]] = None, sheet=None
           ) -> Tuple[Dict[str, Any], Dict[str, np.ndarray]]:
    """Divide every province ``depth - 1`` levels further; returns (geometry, rasters).

    ``sheet`` (world/planar_grid.py ``Sheet``) is a flat world's: areas,
    seat spacing and floods measured straight on it. None is a globe.

    ``realm_depths`` gives a realm (by id) a depth of its own in place of
    ``depth``, deeper or shallower. ``geometry`` is what ``divisions.json``
    holds; ``rasters["level<n>"]`` says which division of level n (an index
    into that level's rows) each cell is in.

    ``saved`` is the geometry the world was last divided into, for a world
    divided again with the same names (a rebuild that continues them, a new
    depth): a manor that still seats its division keeps the name it was
    given. Manor names are drawn in turn, each avoiding every town's name
    and every manor's before it, so a name freed or taken anywhere -- a town
    near an edit named again, a manor seated afresh -- renamed manors on the
    far side of the world (local-rebuilds-4: a far hundred's seat Wicefjordr
    became Knarreford, the name of a town placed again near the edit). The
    name is drawn from the seat alone, so a seat that stands is the test; a
    held name a town now bears is drawn again.

    ``seats_of`` (parent id -> its parts' seats, :func:`saved_seats`, a
    local rebuild's saved divisions followed through the towns it moved or
    renumbered) offers each province or division the seats its parts had
    first, so a province whose seat moved keeps its counties and baronies
    where their seats still stand on its ground.
    """
    province_raster = np.asarray(province_raster)
    h, w = province_raster.shape
    elevation = np.asarray(elevation, dtype=np.float32)
    drainage = (np.zeros((h, w), np.float32) if drainage is None
                else np.asarray(drainage, dtype=np.float32))
    depth = clean_depth(depth)
    realm_depths = {str(key): clean_depth(value) for key, value in (realm_depths or {}).items()
                    if clean_depth(value) != depth}
    size = size if size in CHILDREN else "balanced"
    radius_km = float(radius_km)
    names = names if names is not None else (summary.get("names") or {})
    languages = names.get("languages") or {}
    specs = dict(specs or {})
    lat_rows = 90.0 - (np.arange(h) + 0.5) * 180.0 / h
    cell_km2 = (2.0 * math.pi * radius_km / w) * (math.pi * radius_km / h) * np.cos(np.radians(lat_rows))
    if sheet is not None:
        cell_km2 = np.full(h, sheet.cell_km2(h, w))
    places = {row["id"]: row for row in provinces.settlements(summary, names)}
    manors = _Manors(seed, specs, [row["name"] for row in places.values()],
                     spoken=list(dict.fromkeys(languages.values())))
    kept: Dict[str, str] = {}
    if saved and list(saved.get("shape") or []) == [h, w]:
        for row in rows_of(saved):
            name = str(row.get("seat") or "").strip() if row.get("manor") else ""
            if name and name.casefold() not in manors.taken:
                kept[str(row.get("id"))] = name
        # Reserved first, so no manor seated afresh draws one of them.
        manors.taken.update(name.casefold() for name in kept.values())
    capitals = {str(row.get("realm_id")): row.get("seat_id") for row in province_rows if row.get("capital")}
    realm_keys = {str(row.get("realm_id")): str(row.get("realm_key") or "") for row in province_rows}
    terms = {}
    for row in province_rows:
        key = str(row.get("realm_key") or "")
        if key not in terms:
            terms[key] = level_terms(str(row.get("term") or ""), languages.get(key), specs)

    deepest_level = max([depth, *realm_depths.values()])
    geometry: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "depth": deepest_level, "size": size, "shape": [h, w],
        "basis": _basis(province_raster, province_rows, elevation), "levels": []}
    if realm_depths:
        # Only a world that set one says so, so the rest write what they did.
        geometry["world_depth"] = depth
        geometry["realm_depths"] = dict(sorted(realm_depths.items()))
    rasters: Dict[str, np.ndarray] = {}
    parents: List[Mapping[str, Any]] = list(province_rows)
    parent_raster = province_raster.astype(np.int32)
    for level in range(2, deepest_level + 1):
        raster = np.full((h, w), -1, np.int32)
        rows: List[Dict[str, Any]] = []
        # How many parts each parent could take, the largest divided first
        # while the level stays under its cap. A realm divided less deeply
        # than this level takes none.
        counts = np.bincount(parent_raster[parent_raster >= 0].ravel(), minlength=len(parents))
        plan: Dict[int, int] = {}
        total = 0
        for index in sorted(range(len(parents)), key=lambda i: (-int(counts[i]), i)):
            if realm_depths.get(str(parents[index].get("realm_id")), depth) < level:
                continue
            want = min(CHILDREN[size], int(counts[index]) // MIN_CELLS)
            if want >= 2 and total + want <= LEVEL_CAP[level]:
                plan[index] = want
                total += want
        for index, parent in enumerate(parents):
            want = plan.get(index)
            if not want:
                continue
            mask = parent_raster == index
            r0, r1, shift, width, wraps = _window(mask)
            sub = np.roll(mask[r0:r1], shift, axis=1)[:, :width]
            elev = np.roll(elevation[r0:r1], shift, axis=1)[:, :width]
            drain = np.roll(drainage[r0:r1], shift, axis=1)[:, :width]
            lat = lat_rows[r0:r1]

            def local(row):
                return int(row["row"]) - r0, (int(row["col"]) + shift) % w

            # The parent's seat first, then its settlements, the greatest first.
            seat_id = str(parent.get("seat_id") or "")
            held = {}
            for sid in parent.get("settlements") or []:
                if sid in places:
                    wr, wc = local(places[sid])
                    if 0 <= wr < sub.shape[0] and wc < width and sub[wr, wc]:
                        held[sid] = (wr, wc)
            cands = [{**places[sid], "wr": wr, "wc": wc} for sid, (wr, wc) in held.items()]
            cands.sort(key=lambda row: (row["id"] != seat_id, row["tier"], -row["score"], row["id"]))
            if parent.get("manor"):
                wr, wc = local(parent["seat_cell"])
                if 0 <= wr < sub.shape[0] and wc < width and sub[wr, wc]:
                    cands.insert(0, {"id": seat_id, "tier": 2, "name": parent.get("seat") or "",
                                     "row": parent["seat_cell"]["row"], "col": parent["seat_cell"]["col"],
                                     "wr": wr, "wc": wc, "manor": True})
            kept_seats = list((seats_of or {}).get(str(parent["id"])) or ())
            if kept_seats:
                # A rebuild offers a division the seats its parts had first,
                # in their order, so its borders hold where the edit did not
                # reach; a manor that seated one is offered at its cell.
                for ident in kept_seats:
                    cell = _manor_cell(ident)
                    if cell is None or ident in held or ident == seat_id:
                        continue
                    wr, wc = local({"row": cell[0], "col": cell[1]})
                    if 0 <= wr < sub.shape[0] and wc < width and sub[wr, wc]:
                        cands.append({"id": ident, "tier": 2, "name": "", "row": cell[0],
                                      "col": cell[1], "wr": wr, "wc": wc, "manor": True})
                order = {ident: index for index, ident in enumerate(kept_seats)}
                cands = cands[:1] + sorted(cands[1:], key=lambda row: order.get(row["id"], len(order)))
            area = float((sub.sum(axis=1) * cell_km2[r0:r1]).sum())
            seats = _seats(sub, elev, lat, cands, want, radius_km=radius_km, grid_w=w, grid_h=h,
                           sheet=sheet)
            for seat in seats:
                if seat.get("manor") and "id" not in seat:
                    seat["row"], seat["col"] = seat["wr"] + r0, (seat["wc"] - shift) % w
                    seat["id"] = f"x{seat['row']}_{seat['col']}"
            if len(seats) < 2:
                continue
            labels = _flood(sub, seats, elev, drain, lat, radius_km=radius_km, grid_w=w, grid_h=h, wraps=wraps,
                            sheet=sheet)
            realm_key = realm_keys.get(str(parent.get("realm_id")), "")
            term = terms.get(realm_key, {}).get(level) or "Division of {}"
            base = len(rows)
            rolled = np.full((r1 - r0, w), -1, np.int32)
            for seat_index, seat in enumerate(seats):
                cells = labels == seat_index
                if not cells.any():
                    continue
                rolled[:, :width][cells] = len(rows)
                wr_all, wc_all = np.nonzero(cells)
                rr, cc = wr_all + r0, (wc_all - shift) % w
                division_area = float(cell_km2[rr].sum())
                manor = bool(seat.get("manor"))
                key = seat["id"]
                if manor and not seat.get("name"):
                    seat["name"] = (kept.get(f"d{level}_{key}")
                                    or manors.name(languages.get(realm_key), f"{level}:{key}"))
                inside = [sid for sid, cell in held.items() if labels[cell] == seat_index]
                seat_name = str(seat.get("name") or key)
                # Kept lean, since a world four levels deep has thousands:
                # the name is the term and the seat's, put together when
                # read (apply), so a renamed town renames its division.
                row = {
                    "id": f"d{level}_{key}", "level": level, "parent_id": str(parent["id"]),
                    "realm_id": str(parent.get("realm_id")), "seat_id": key, "seat": seat_name,
                    "term": term, "area_km2": int(round(division_area)),
                    "share_pct": round(100.0 * division_area / max(area, 1e-9), 1),
                    "label": provinces._label_point(rr, cc, h, w),
                }
                if inside:
                    row["settlements"] = inside
                if key == capitals.get(str(parent.get("realm_id"))):
                    row["capital"] = True
                if manor:
                    row["manor"] = True
                    row["seat_cell"] = {"row": int(seat["row"]), "col": int(seat["col"])}
                rows.append(row)
            if len(rows) - base < 2:
                del rows[base:]
                continue
            # Every cell of the parent is one part's, and no cell outside it.
            raster[r0:r1] = np.where(np.roll(rolled, -shift, axis=1) >= 0,
                                     np.roll(rolled, -shift, axis=1), raster[r0:r1])
        dtype = np.int16 if len(rows) < 32000 else np.int32
        rasters[f"level{level}"] = raster.astype(dtype)
        geometry["levels"].append({"level": level, "divisions": rows,
                                   "borders": provinces.borders(raster, rows)})
        if not rows:
            break
        parents, parent_raster = rows, raster
    return geometry, rasters


def _manor_cell(ident: str) -> Optional[Tuple[int, int]]:
    """A manor seat's cell from its id (``x40_512``: row 40, column 512)."""
    match = re.fullmatch(r"x(\d+)_(\d+)", str(ident))
    return (int(match.group(1)), int(match.group(2))) if match else None


def saved_seats(geometry: Optional[Mapping[str, Any]],
                renamed: Optional[Mapping[str, str]] = None) -> Dict[str, List[str]]:
    """Each divided province's or division's parts' seats in saved
    divisions, by the parent's id, in their order.

    ``renamed`` (previous town id -> its id now, a rebuild's continuity
    pairs) follows a town seat, and a parent named for one (``province_t4``,
    ``d2_t4``), to the town it is now; a town seat the rebuild did not find
    is left out. A manor's seat is its cell and keeps its id."""
    def now(ident: str) -> Optional[str]:
        if renamed is None or _manor_cell(ident) is not None:
            return ident
        return renamed.get(ident)

    def parent_now(ident: str) -> Optional[str]:
        match = re.fullmatch(r"(province_|d\d+_)(.+)", ident)
        if not match:
            return ident
        seat = now(match.group(2))
        return match.group(1) + seat if seat else None

    out: Dict[str, List[str]] = {}
    for row in rows_of(geometry):
        parent, seat = parent_now(str(row.get("parent_id") or "")), now(str(row.get("seat_id") or ""))
        if parent and seat:
            out.setdefault(parent, []).append(seat)
    return out


def rows_of(geometry: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Every division of every level below the provinces, the greatest first."""
    return [row for level in (geometry or {}).get("levels") or [] for row in level.get("divisions") or []]


def apply(rows: Sequence[Mapping[str, Any]], overrides: Any, names: Optional[Mapping[str, Any]] = None,
          lore: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """The divisions with their final names: the author's where they gave one,
    else the level's word and the seat's current name.

    ``lore`` is the applied lore, for the names of the realms and provinces
    above them."""
    edits = provinces.clean_overrides(overrides)["edits"]
    cities = (names or {}).get("cities") or {}
    lore = lore or {}
    named = {str(row.get("id")): str(row.get("name") or "") for row in lore.get("provinces") or []
             if isinstance(row, Mapping)}
    realm_names = {str(row.get("id")): str(row.get("name") or "") for row in lore.get("realms") or []
                   if isinstance(row, Mapping)}
    out = []
    for source in sorted(rows, key=lambda row: int(row.get("level") or 0)):
        row = dict(source)
        seat = str(row.get("seat") or "") if row.get("manor") else str(
            cities.get(row.get("seat_id")) or row.get("seat") or row.get("seat_id") or "")
        row["seat"] = seat
        row["generated_term"] = row.get("generated_term") or row.get("term") or "Division of {}"
        row["term"] = provinces.term_for(overrides, str(row.get("realm_id")),
                                          int(row.get("level") or 2), row["generated_term"])
        row["generated_name"] = provinces.name_for(row.get("term"), seat)
        edit = edits.get(str(row.get("id"))) or {}
        row["name"] = edit.get("name") or row["generated_name"]
        row["description"] = edit.get("description") or ""
        row["authored"] = bool(edit)
        row["realm_name"] = realm_names.get(str(row.get("realm_id")), "")
        row["parent_name"] = named.get(str(row.get("parent_id")), "")
        row.setdefault("settlements", [])
        row["capital"] = bool(row.get("capital"))
        named[str(row["id"])] = row["name"]
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# A world's divisions on disk
# ---------------------------------------------------------------------------

#: Deeper divisions held for a world whose folder did not take the files,
#: exactly as `provinces.HELD` holds its provinces: real path -> (inputs,
#: geometry, rasters).
HELD: Dict[str, Tuple[Any, Mapping[str, Any], Mapping[str, np.ndarray]]] = {}


def write(world_dir: str, geometry: Mapping[str, Any], rasters: Mapping[str, np.ndarray]) -> None:
    from .manifest import atomic_savez_compressed, atomic_write_json
    root = os.path.realpath(world_dir)
    rasters = {key: np.asarray(value) for key, value in rasters.items()}
    # Held until both files are down, like the provinces under them.
    HELD[root] = (input_stamp(root, provinces.HELD_INPUTS), geometry, rasters)
    # A temporary file of its own: a read dividing a world for the first time
    # and an edit dividing it again may write at once.
    atomic_savez_compressed(os.path.join(world_dir, RASTER), **rasters)
    # Machine-read and several megabytes four levels deep: no indentation.
    atomic_write_json(os.path.join(world_dir, FILE), dict(geometry), compact=True)
    HELD.pop(root, None)


def save_held(world_dir: str) -> bool:
    """Write the deeper divisions held for this world; False when none are."""
    kept = provinces.held(world_dir, HELD)
    if kept is not None:
        write(world_dir, *kept)
    return kept is not None


def remove(world_dir: str) -> None:
    """A world divided only into provinces keeps no files of deeper levels."""
    HELD.pop(os.path.realpath(world_dir), None)
    for name in (FILE, RASTER):
        try:
            os.remove(os.path.join(world_dir, name))
        except FileNotFoundError:
            pass


def read(world_dir: str) -> Optional[Dict[str, Any]]:
    geometry = provinces._read(os.path.join(world_dir, FILE), None)
    if geometry is None:
        kept = provinces.held(world_dir, HELD)
        geometry = copy.deepcopy(dict(kept[0])) if kept else None
    if not isinstance(geometry, dict) or geometry.get("schema_version") != SCHEMA_VERSION:
        return None
    return geometry


def read_rasters(world_dir: str) -> Dict[str, np.ndarray]:
    try:
        with np.load(os.path.join(world_dir, RASTER), allow_pickle=False) as data:
            return {key: np.asarray(data[key]) for key in data.files}
    except FileNotFoundError:
        kept = provinces.held(world_dir, HELD)
        return dict(kept[1]) if kept else {}
    except (OSError, ValueError):
        return {}


def _rasters_saved(world_dir: str) -> bool:
    return os.path.isfile(os.path.join(world_dir, RASTER)) or provinces.held(world_dir, HELD) is not None


def _province_raster(world_dir: str) -> Optional[np.ndarray]:
    return provinces.read_raster(world_dir)


def _ground(world_dir: str):
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            if "elevation" not in data.files:
                return None, None
            return (np.asarray(data["elevation"]),
                    np.asarray(data["drainage_km2"]) if "drainage_km2" in data.files else None)
    except (OSError, ValueError):
        return None, None


def geometry_for(world_dir: str, overrides: Any, province_geometry: Optional[Mapping[str, Any]],
                 *, solve: bool = True) -> Optional[Dict[str, Any]]:
    """The world's deeper divisions as on disk, divided again first when the
    depth or size the author asked for, the provinces under them, or the
    ground changed. None for a world divided only into provinces, whose
    files, if it had any, are removed.

    ``solve=False`` answers from what is already saved, for a caller that is
    only listing divisions to offer them and must not write to the world to do
    it (`cartography.division_entries`, used by the Render Studio picker).
    Nothing saved means nothing offered.
    """
    overrides = settings_for(world_dir, overrides)
    depth = depth_of(overrides)
    realm_depths = realm_depths_of(overrides)
    size = provinces.clean_overrides(overrides)["size"]
    rows = (province_geometry or {}).get("provinces") or []
    if deepest(overrides) <= 1 or not rows:
        if solve:
            remove(world_dir)
        return None
    raster = _province_raster(world_dir)
    elevation, drainage = _ground(world_dir)
    if raster is None or elevation is None or elevation.shape != raster.shape:
        return None
    geometry = read(world_dir)
    if (geometry is None or not _rasters_saved(world_dir)
            or geometry.get("depth") != deepest(overrides) or geometry.get("size") != size
            or geometry.get("world_depth", geometry.get("depth")) != depth
            or (geometry.get("realm_depths") or {}) != realm_depths
            or geometry.get("basis") != _basis(raster, rows, elevation)):
        if not solve:
            return None
        summary = provinces._read(os.path.join(world_dir, "world_summary.json"), {}) or {}
        config = provinces._read(os.path.join(world_dir, "world_config.json"), {}) or {}
        from .planar_grid import sheet_of
        from .tongues import specs_from_world_dir
        geometry, rasters = divide(
            raster, rows, elevation, drainage, summary,
            radius_km=float(config.get("radius_km") or 6100.0), seed=int(config.get("seed") or 0),
            depth=depth, size=size, names=summary.get("names") or {},
            specs=specs_from_world_dir(world_dir), realm_depths=realm_depths,
            saved=geometry, sheet=sheet_of(config))
        write(world_dir, geometry, rasters)
    return geometry


_CURRENT: Dict[str, Tuple[Any, Any]] = {}


def current(world_dir: str, *, solve: bool = True) -> Optional[Dict[str, Any]]:
    """The saved world's divisions below its provinces, named as they now
    are, or None for a world divided only into provinces.

    Divided on first read after the world changed under them (a rebuild
    re-divides the provinces and moves the ground); remembered for as long
    as the files it was read from are unchanged.

    ``solve=False`` lists only what is already saved, so a caller that is
    merely offering the divisions to choose from does not divide the world to
    do it.
    """
    root = os.path.realpath(world_dir)
    watched = ("lore_overrides.json", provinces.RASTER, provinces.FILE, "world_data.npz",
               FILE, RASTER, "world_summary.json", "world_lore.json")
    stamp = input_stamp(root, watched)
    cached = _CURRENT.get(root)
    if cached and cached[0] == stamp:
        return cached[1]
    overrides = (provinces._read(os.path.join(root, "lore_overrides.json"), {}) or {}).get("provinces") or {}
    try:
        geometry = geometry_for(root, overrides, provinces.read(root), solve=solve)
    except OSError:
        # The folder did not take what was divided: it is held (`HELD`), so
        # the reader still gets it, and world/political_maps.py saves it later.
        geometry = read(root)
    result = None
    if geometry is not None:
        # Only read (apply copies every row): the shared, frozen parses.
        summary = read_shared_json(os.path.join(root, "world_summary.json"), {}) or {}
        lore = read_shared_json(os.path.join(root, "world_lore.json"), {}) or {}
        named = {row["id"]: row for row in apply(rows_of(geometry), overrides, summary.get("names") or {}, lore)}
        levels = []
        for entry in geometry.get("levels") or []:
            levels.append({"level": entry["level"],
                           "divisions": [named[row["id"]] for row in entry.get("divisions") or []],
                           "borders": entry.get("borders") or []})
        result = {"depth": geometry.get("depth"), "size": geometry.get("size"),
                  "shape": geometry.get("shape"), "levels": levels,
                  "by_id": {row_id: row for row_id, row in named.items()}}
    # An unsolved read that found nothing current is not the answer for these
    # files: remembered, it would be every later reader's, solving or not.
    if solve or result is not None:
        _CURRENT[root] = (input_stamp(root, watched), result)
    return result


def named_rows(world_dir: str) -> List[Dict[str, Any]]:
    """Every division below the provinces, named, the greatest level first."""
    divided = current(world_dir)
    return [row for entry in (divided or {}).get("levels") or [] for row in entry["divisions"]]


def children(world_dir: str, parent_id: str, lore: Optional[Mapping[str, Any]] = None
             ) -> List[Dict[str, Any]]:
    """The parts one realm or division is divided into: a realm's provinces
    (from the applied ``lore``), a province's or division's own parts."""
    parent_id = str(parent_id or "")
    if parent_id.startswith("realm"):
        return [dict(row) for row in (lore or {}).get("provinces") or []
                if isinstance(row, Mapping) and str(row.get("realm_id")) == parent_id]
    return [row for row in named_rows(world_dir) if row.get("parent_id") == parent_id]


def describe(world_dir: str, parent_id: str = "") -> Dict[str, Any]:
    """What the lore editor shows of one division's parts: the depth the
    world is divided to, and each part with its name and what it holds."""
    # Only read: a realm's rows are copied before they are added to.
    lore = read_shared_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    divided = current(world_dir)
    rows = children(world_dir, parent_id, lore) if parent_id else []
    parent = None
    if parent_id.startswith("province_"):
        parent = next((row for row in lore.get("provinces") or [] if row.get("id") == parent_id), None)
    elif parent_id:
        parent = ((divided or {}).get("by_id") or {}).get(parent_id)
    below: Dict[str, List[Mapping[str, Any]]] = {}
    for other in named_rows(world_dir):
        below.setdefault(str(other.get("parent_id")), []).append(other)
    for row in rows:
        inner = below.get(str(row.get("id"))) or []
        row["children"] = len(inner)
        if inner:
            row["child_word"] = plural(term_word(str(inner[0].get("term") or ""))).lower()
    return {"depth": (divided or {}).get("depth") or 1, "parent": parent, "rows": rows,
            "counts": [len(entry["divisions"]) for entry in (divided or {}).get("levels") or []],
            **options()}


# ---------------------------------------------------------------------------
# Regions: a realm or a division as one piece of ground
# ---------------------------------------------------------------------------

def _applied_lore(world_dir: str) -> Dict[str, Any]:
    lore = provinces._read(os.path.join(world_dir, "world_lore.json"), {}) or {}
    return lore if isinstance(lore, dict) else {}


def region_mask(world_dir: str, region_id: str) -> Tuple[np.ndarray, Dict[str, Any]]:
    """The cells of ``realm:<id>`` or ``division:<id>`` (a province or a
    deeper division), and its lore row; KeyError when the world has no such
    region."""
    text = str(region_id or "")
    kind, _, fid = text.partition(":")
    lore = _applied_lore(world_dir)
    if kind == "realm":
        owners = {str(row["id"]): value for value, row in provinces._realm_rows(lore).items()}
        if fid not in owners:
            raise KeyError(f"No realm {fid!r} in this world")
        try:
            with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
                mask = np.asarray(data["realm"]) == owners[fid]
        except (OSError, ValueError, KeyError) as exc:
            raise KeyError("This world has no saved realm map") from exc
        row = next(row for row in lore.get("realms") or [] if str(row.get("id")) == fid)
        return mask, {"id": fid, "kind": "realm", "name": str(row.get("name") or fid), "level": 0}
    if kind != "division" or not fid:
        raise KeyError("A region is realm:<id> or division:<id>")
    if fid.startswith("province_"):
        geometry = provinces.read(world_dir) or {}
        order = [str(row.get("id")) for row in geometry.get("provinces") or []]
        raster = _province_raster(world_dir)
        level = 1
    else:
        divided = current(world_dir) or {}
        row = (divided.get("by_id") or {}).get(fid)
        if row is None:
            raise KeyError(f"No division {fid!r} in this world")
        level = int(row["level"])
        entry = next((entry for entry in divided.get("levels") or [] if entry["level"] == level), {})
        order = [str(item.get("id")) for item in entry.get("divisions") or []]
        raster = read_rasters(world_dir).get(f"level{level}")
    if raster is None or fid not in order:
        raise KeyError(f"No division {fid!r} in this world")
    if level == 1:
        row = next((item for item in lore.get("provinces") or [] if str(item.get("id")) == fid), {})
    return raster == order.index(fid), {"id": fid, "kind": "division", "level": level,
                                        "name": str(row.get("name") or fid), "row": row}


def region_frame(world_dir: str, region_id: str) -> Dict[str, Any]:
    """Where a regional child map of this region looks: its centre and the
    radius that takes it all in, in the regional lens's own measure
    (world/regions.py)."""
    mask, info = region_mask(world_dir, region_id)
    if not mask.any():
        raise KeyError("That region holds no ground")
    h, w = mask.shape
    r0, r1, shift, width, wraps = _window(mask)
    cols = np.flatnonzero(np.roll(mask[r0:r1], shift, axis=1)[:, :width].any(axis=0))
    north = 90.0 - r0 * 180.0 / h
    south = 90.0 - r1 * 180.0 / h
    west = -180.0 + (int(cols[0]) - shift) * 360.0 / w
    east = -180.0 + (int(cols[-1]) + 1 - shift) * 360.0 / w
    if wraps:
        west, east = -180.0, 180.0
    lat = (north + south) / 2.0
    lon = ((west + east) / 2.0 + 180.0) % 360.0 - 180.0
    from .planar_grid import sheet_of
    from .regions import globe_radius_km, km_per_degree
    sheet = sheet_of(world_dir)
    if sheet is None:
        north_km = km_per_degree(globe_radius_km(world_dir))
        east_km = north_km * max(0.15, math.cos(math.radians(lat)))
    else:
        north_km, east_km = sheet.height_km / 180.0, sheet.width_km / 360.0
    half = max((north - south) / 2.0 * north_km, (east - west) / 2.0 * east_km)
    return {"region_id": f"{info['kind']}:{info['id']}", "title": info["name"], "level": info["level"],
            "center": {"lat": round(lat, 5), "lon": round(lon, 5)},
            "radius_km": round(max(250.0, min(5000.0, half * 1.12)))}


def region_outline(world_dir: str, region_id: str) -> Optional[Dict[str, Any]]:
    """A region's outline as rings, and the borders of the parts it is
    divided into, as [lon, lat] lines for a child map to draw; None when the
    world no longer has the region."""
    try:
        mask, info = region_mask(world_dir, region_id)
    except KeyError:
        return None
    if not mask.any():
        return None
    rings = _mask_rings(mask)
    # The borders between its own parts: a realm's provinces, a province's
    # counties, and so on.
    fid = info["id"]
    if info["kind"] == "realm":
        parts = {str(row.get("id")) for row in (provinces.read(world_dir) or {}).get("provinces") or []
                 if str(row.get("realm_id")) == fid}
        borders = (provinces.read(world_dir) or {}).get("borders") or []
    else:
        entry = next((row for row in (current(world_dir) or {}).get("levels") or []
                      if row.get("level") == info["level"] + 1), {})
        parts = {str(row.get("id")) for row in entry.get("divisions") or [] if str(row.get("parent_id")) == fid}
        borders = entry.get("borders") or []
    inner = [line for border in borders if border.get("a") in parts and border.get("b") in parts
             for line in border.get("lines") or []]
    return {"region_id": region_id, "name": info["name"], "rings": rings, "inner": inner,
            "parts": len(parts)}


def _mask_rings(mask: np.ndarray, row0: int = 0, rows: Optional[int] = None) -> List[List[List[float]]]:
    """The outline of the cells of ``mask`` as [lon, lat] rings. ``mask``
    may be a band of a grid ``rows`` tall, starting at its row ``row0``."""
    from .realm_shapes import _rings, _simplify
    h, w = rows or mask.shape[0], mask.shape[1]
    r0, r1, shift, width, _wraps = _window(mask)
    sub = np.roll(mask[r0:r1], shift, axis=1)[:, :width]
    rings = []
    for ring in _rings(sub):
        simple = _simplify([(float(y), float(x)) for y, x in ring], 0.3)
        if len(simple) >= 3:
            rings.append([[round(-180.0 + (x - shift) * 360.0 / w, 3),
                           round(90.0 - (y + r0 + row0) * 180.0 / h, 3)] for y, x in simple])
    return rings


def outlines(world_dir: str, ids) -> Dict[str, List[List[List[float]]]]:
    """The outline rings of the named provinces and deeper divisions, as
    `region_outline` draws each one, for a sheet that fills several: every
    raster is read once and each division traced within its own rows, rather
    than everything read again and the whole grid compared per division.
    Provinces come first and each deeper level after, in map order."""
    wanted = {str(ident) for ident in ids}
    levels = [((provinces.read(world_dir) or {}).get("provinces") or [], _province_raster(world_dir))]
    divided = current(world_dir) or {}
    rasters = read_rasters(world_dir) if divided.get("levels") else {}
    for entry in divided.get("levels") or []:
        levels.append((entry.get("divisions") or [], rasters.get(f"level{entry['level']}")))
    found: Dict[str, List[List[List[float]]]] = {}
    for rows, raster in levels:
        order = [str(row.get("id")) for row in rows]
        chosen = [index for index, ident in enumerate(order) if ident in wanted]
        if raster is None or raster.ndim != 2 or not chosen:
            continue
        # The first and last row each chosen division holds, in one pass.
        cells = np.flatnonzero(np.isin(raster, chosen))
        owner = raster.ravel()[cells].astype(np.int64)
        first = np.full(len(order), raster.shape[0])
        last = np.full(len(order), -1)
        np.minimum.at(first, owner, cells // raster.shape[1])
        np.maximum.at(last, owner, cells // raster.shape[1])
        for index in chosen:
            if last[index] >= 0:
                band = raster[first[index]:last[index] + 1] == index
                found[order[index]] = _mask_rings(band, int(first[index]), raster.shape[0])
    return found


# ---------------------------------------------------------------------------
# Realm borders as lines, for the map overlay
# ---------------------------------------------------------------------------

@functools.lru_cache(maxsize=16)
def _realm_lines(path: str, stamp: Tuple[int, int]) -> Dict[str, Any]:
    with np.load(path, allow_pickle=False) as data:
        realm = np.asarray(data["realm"]).astype(np.int32)
        land = np.asarray(data["land"]).astype(bool) if "land" in data.files else realm >= 0
    h, w = realm.shape
    step = max(1, w // 1440)
    grid = np.where(land, realm, -2)[::step, ::step]
    hq, wq = grid.shape
    pairs: Dict[Tuple[int, int], List[Tuple[Tuple[int, int], Tuple[int, int]]]] = {}

    def collect(a, b, edge):
        # A border is where two realms meet, or a realm meets land nobody
        # holds; the coast is the map's own.
        differ = (a != b) & (a > -2) & (b > -2) & ((a >= 0) | (b >= 0))
        for r, c in zip(*np.nonzero(differ)):
            first, second = int(a[r, c]), int(b[r, c])
            pairs.setdefault((min(first, second), max(first, second)), []).append(edge(int(r), int(c)))

    collect(grid, np.roll(grid, -1, axis=1), lambda r, c: ((r, c + 1), (r + 1, c + 1)))
    collect(grid[:-1], grid[1:], lambda r, c: ((r + 1, c), (r + 1, c + 1)))
    lines = []
    for (a, b), segments in sorted(pairs.items()):
        polylines = []
        for chain in provinces._chains(segments):
            points = provinces._simplify(provinces._smooth([(float(y), float(x)) for y, x in chain]), 0.2)
            polylines.append([[round(-180.0 + x * 360.0 / wq, 3), round(90.0 - y * 180.0 / hq, 3)]
                              for y, x in points])
        lines.append({"a": a, "b": b, "lines": polylines})
    labels = {}
    for value in np.unique(grid[grid >= 0]).tolist():
        rr, cc = np.nonzero(grid == value)
        labels[int(value)] = {**provinces._label_point(rr, cc, hq, wq), "cells": int(rr.size)}
    return {"borders": lines, "labels": labels}


def realm_borders(world_dir: str) -> Dict[str, Any]:
    """Lines between realms (and between a realm and unclaimed land), keyed by
    the realm map's values, and where each realm's name goes; remembered for
    as long as the world's data file is unchanged."""
    path = os.path.join(world_dir, "world_data.npz")
    try:
        stat = os.stat(path)
        with np.load(path, allow_pickle=False) as data:
            if "realm" not in data.files:
                return {"borders": [], "labels": {}}
    except (OSError, ValueError):
        return {"borders": [], "labels": {}}
    return _realm_lines(path, (int(stat.st_mtime_ns), int(stat.st_size)))


# ---------------------------------------------------------------------------
# The map overlay's political layers
# ---------------------------------------------------------------------------

REALM_BORDERS = {"id": "realm_borders", "label": "Realm borders", "colour": "#f2d488",
                 "default": False, "geometry": "line"}
LEVEL_COLOURS = {2: "#d8c7a0", 3: "#c8b894", 4: "#b8a987"}
#: The most names one level sets on the map. A level with more divisions
#: names only its largest this many: thousands of names would bury the map
#: and each other, and the map's own declutter gives way to the larger name
#: wherever two meet, so the smaller ones show as the map is zoomed in.
LABEL_CAP = 800


def _level_word(rows: Sequence[Mapping[str, Any]]) -> Tuple[Optional[str], bool]:
    """The word most realms on a level call their divisions (None for no
    rows), and whether some call theirs something else."""
    counts: Dict[str, int] = {}
    for row in rows:
        word = term_word(str(row.get("term") or ""))
        counts[word] = counts.get(word, 0) + 1
    if not counts:
        return None, False
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0], len(counts) > 1


def _level_words(rows: Sequence[Mapping[str, Any]]) -> str:
    """What a level's divisions are called, for its layer's name: the word
    most realms use, and "and the like" where they differ."""
    word, mixed = _level_word(rows)
    if word is None:
        return "Divisions"
    return plural(word) + (" and the like" if mixed else "")


def level_label(level: int, rows: Sequence[Mapping[str, Any]], named: Optional[int] = None):
    """A division level's layer name, "Level 2: counties and the like", as
    interface text (world/ui_text.py): the German View menu read it in
    English. The division word is the world's own term and stays as it is;
    ``named`` below the level's count adds how many are named on the map."""
    from .ui_text import Figure, Joined, Text

    word, mixed = _level_word(rows)
    kinds: Any = plural(word).lower() if word is not None else "divisions"
    if mixed:
        kinds = Text("{divisions} and the like", divisions=kinds)
    label = Text("Level {level}: {divisions}", level=int(level), divisions=kinds)
    if named is not None and named < len(rows):
        return Joined([label, Text("(the {count} largest named)", count=Figure(int(named), ",d"))])
    return label


def said_label(category: Dict[str, Any], label: Any) -> Dict[str, Any]:
    """``category`` with ``label`` and the message the client says it from."""
    from .ui_text import message

    category["label"] = label
    if not isinstance(message(label), str):
        category["i18n"] = {**(category.get("i18n") or {}), "label": message(label)}
    return category


def overlay_layers(world_dir: str, lore: Mapping[str, Any], segments_of, feature) -> Dict[str, Any]:
    """Realm borders and every division level below the provinces as overlay
    routes and name labels, and the categories that switch them.

    ``segments_of`` and ``feature`` are world/lore_map.py's own builders, so
    these rows are the shape every other overlay row is."""
    routes: List[Dict[str, Any]] = []
    features: List[Dict[str, Any]] = []
    realm_rows = provinces._realm_rows(lore)
    names = {value: str(row.get("name") or row.get("id")) for value, row in realm_rows.items()}
    drawn = realm_borders(world_dir)
    for border in drawn.get("borders") or []:
        a, b = int(border["a"]), int(border["b"])
        if a not in names and b not in names:
            continue
        lines = [segment for line in border.get("lines") or []
                 for segment in segments_of({"type": "LineString", "coordinates": line})]
        if lines:
            routes.append({"id": f"realm_border_{a}_{b}", "category": "realm_borders",
                           "name": " | ".join(names.get(value, "unclaimed land") for value in (a, b)),
                           "kind": "realm border", "segments": lines, "source": "realms"})
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            h, w = data["realm"].shape
    except (OSError, ValueError, KeyError):
        h, w = 0, 0
    config = provinces._read(os.path.join(world_dir, "world_config.json"), {}) or {}
    radius = float(config.get("radius_km") or 6100.0)
    from .planar_grid import sheet_of
    sheet = sheet_of(config)
    step = max(1, w // 1440) if w else 1
    settings = (provinces._read(os.path.join(world_dir, "lore_overrides.json"), {}) or {}).get("provinces")
    for value, point in (drawn.get("labels") or {}).items():
        row = realm_rows.get(int(value))
        if row is None:
            continue
        title = term_word(provinces.term_for(settings, str(row["id"]), 0, "Realm of {}"))
        label = feature(f"realm_label_{row['id']}", names[int(value)], "realm_borders",
                        point["lat"], point["lon"], source="realms",
                        properties={"kind": title.lower(), "realm": names[int(value)]},
                        lore={"summary": str(row.get("government_type") or "A realm")
                              + (f", its capital {row['capital']}." if row.get("capital") else "."),
                              "codex_view": "realms"})
        label["label_kind"] = "realm"
        label["region_id"] = f"realm:{row['id']}"
        label["gazetteer_id"] = f"realms:C{int(value) + 1}"
        # The realm's rough extent, so its name outranks its provinces'.
        cell = (2.0 * math.pi * radius / max(w, 1)) * (math.pi * radius / max(h, 1)) * step * step
        if sheet is not None:
            cell = sheet.cell_km2(h, w) * step * step
        label["area_km2"] = int(point.get("cells", 0) * cell)
        features.append(label)
    categories = [dict(REALM_BORDERS, count=sum(1 for row in features if row["category"] == "realm_borders"))]

    divided = current(world_dir)
    for entry in (divided or {}).get("levels") or []:
        level, rows = int(entry["level"]), entry["divisions"]
        if not rows:
            continue
        category = f"divisions_{level}"
        by_id = {row["id"]: row for row in rows}
        per_realm: Dict[str, List[List[List[float]]]] = {}
        for border in entry.get("borders") or []:
            first = by_id.get(border.get("a"))
            if first is None:
                continue
            per_realm.setdefault(str(first.get("realm_id")), []).extend(
                segment for line in border.get("lines") or []
                for segment in segments_of({"type": "LineString", "coordinates": line}))
        for realm_id, lines in sorted(per_realm.items()):
            sample = next(row for row in rows if str(row.get("realm_id")) == realm_id)
            routes.append({"id": f"division_border_{level}_{realm_id}", "category": category,
                           "name": f"{term_word(sample.get('term'))} borders in {sample.get('realm_name') or 'the realm'}",
                           "kind": "division border", "segments": lines, "source": "divisions"})
        labelled = rows
        if len(rows) > LABEL_CAP:
            largest = sorted(rows, key=lambda row: (-int(row.get("area_km2") or 0), str(row["id"])))
            keep = {row["id"] for row in largest[:LABEL_CAP]}
            labelled = [row for row in rows if row["id"] in keep]
        for row in labelled:
            point = row.get("label") or {}
            count = len(row.get("settlements") or [])
            word = term_word(str(row.get("term") or "")).lower()
            label = feature(
                str(row["id"]), str(row.get("name")), category, float(point["lat"]), float(point["lon"]),
                source="divisions", properties={"kind": word, "realm": row.get("realm_name")},
                lore={"summary": (f"A {word} of {row.get('parent_name') or 'its province'}, "
                                  f"{row.get('realm_name') or 'its realm'}, seated at {row.get('seat')}"
                                  + (" (a manor)" if row.get("manor") else "")
                                  + f": {count} settlement{'' if count == 1 else 's'}, "
                                  f"{int(row.get('area_km2') or 0):,} km²."
                                  + (f" {row['description']}" if row.get("description") else "")),
                      "canon_status": "author_canon" if row.get("authored") else "generated",
                      "codex_view": "realms"})
            label["label_kind"] = "division"
            label["level"] = level
            label["area_km2"] = int(row.get("area_km2") or 0)
            label["region_id"] = f"division:{row['id']}"
            label["gazetteer_id"] = f"divisions:{row['id']}"
            features.append(label)
        categories.append(said_label({"id": category,
                                      "colour": LEVEL_COLOURS.get(level, "#b8a987"), "default": False,
                                      "geometry": "line", "count": len(rows), "level": level,
                                      "named": len(labelled)},
                                     level_label(level, rows, len(labelled))))
    return {"routes": routes, "features": features, "categories": categories}

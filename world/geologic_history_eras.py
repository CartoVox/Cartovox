"""Read one saved Deep Time era back for the viewer: its plates and how fast
they move, what a single piece of its ground is and what last shaped it, and
the era drawn as rock age, height or plates.

Everything here reads the history's own numeric archive (``history_data.npz``)
and nothing writes to it, so the history, its foundation and every world built
from it are untouched. A plate's motion is the rotation the run recorded for
it: a velocity at a point is the plate's Euler vector crossed with that point,
the same rotation that carried the crust from the previous step.
"""

from __future__ import annotations

import math
import os
from typing import Dict, List, Optional
import zlib

import numpy as np
from PIL import Image, ImageDraw
from PIL.PngImagePlugin import PngInfo

from .analysis import label_components
from .geologic_history import (
    CONTINENTAL, EVENT_ARC, EVENT_COLLISION, EVENT_HOTSPOT, EVENT_NAMES,
    EVENT_RIFTING, EVENT_STABLE, EVENT_SUBDUCTION, EVENT_SUTURE,
    HISTORY_FRAME_BANNER_HEIGHT, RECORD_FIELDS,
    FOSSIL_SHELF_MYR, HISTORY_FRAME_RENDER_SCALE, ORE_BELTS,
    _history_frame_font, empty_record, history_from_json, ore_belts)
from .sphere import Grid
from .ui_text import Text
from .windows_safe import replacing

#: The views a saved era can be drawn as, besides its climate frame.
ERA_VIEWS = ("rock-age", "elevation", "plates", "shaped-by", "fossils", "ores")
ERA_VIEW_VERSION = "3"

#: One colour per plate, as the painting editor shows them
#: (web/geologic-history.js PLATE_COLOURS), so plate 3 is the same plate
#: in the editor, on the overlay and in this view.
PLATE_COLOURS = (
    (230, 25, 75), (60, 180, 75), (255, 225, 25), (67, 99, 216),
    (245, 130, 49), (145, 30, 180), (66, 212, 244), (240, 50, 230),
    (191, 239, 69), (250, 190, 212), (70, 153, 144), (220, 190, 255),
    (154, 99, 36), (255, 250, 200), (128, 0, 0), (170, 255, 195),
    (128, 128, 0), (255, 216, 177), (0, 0, 117), (169, 169, 169),
    (255, 105, 180), (0, 128, 255), (210, 180, 140), (124, 252, 0),
)

_STATE = ("plate_id", "crust_kind", "terrane_id", "crust_age_myr",
          "crust_thickness_km", "elevation_m", "last_event", "last_event_myr",
          "temperature_c", "precipitation_mm")
_PLATES = ("plate_euler_xyz", "plate_speed_deg_myr", "plate_group_id")


def _manifest(history_dir: str) -> Dict[str, object]:
    return history_from_json(os.path.join(history_dir, "history.json"))


def _era_row(manifest: Dict[str, object], index: int) -> Dict[str, object]:
    rows = manifest.get("snapshots") or []
    if not isinstance(index, int) or not 0 <= index < len(rows):
        raise IndexError("no such era in this history")
    return rows[index]


def load_era(history_dir: str, index: int) -> Dict[str, object]:
    """One era's arrays, row and grid, read from the saved archive."""
    manifest = _manifest(history_dir)
    row = _era_row(manifest, index)
    prefix = str(row.get("array_prefix") or "")
    if not prefix:
        raise ValueError("this era has no saved arrays")
    data_name = os.path.basename(str(
        manifest.get("history_data_file") or "history_data.npz"))
    arrays: Dict[str, np.ndarray] = {}
    with np.load(os.path.join(history_dir, data_name)) as data:
        for name in _STATE + _PLATES:
            key = f"{prefix}_{name}"
            if key not in data.files:
                raise ValueError(f"saved era is missing {name}")
            arrays[name] = np.asarray(data[key])
        key = f"{prefix}_ice_thickness_m"
        if key in data.files:
            arrays["ice_thickness_m"] = np.asarray(data[key])
        # What the crust went through, when the run kept it.
        empty = empty_record(arrays["plate_id"].shape)
        for name in RECORD_FIELDS:
            key = f"{prefix}_{name}"
            arrays[name] = np.asarray(data[key]) if key in data.files else empty[name]
    config = manifest.get("config") or {}
    height, width = arrays["plate_id"].shape
    grid = Grid(width, height, float(config.get("radius_km") or 6371.0))
    sea_level = float((row.get("metrics") or {}).get("sea_level_m") or 0.0)
    return {"manifest": manifest, "row": row, "arrays": arrays, "grid": grid,
            "sea_level_m": sea_level, "age_myr": float(row.get("age_myr") or 0.0)}


def _velocity_cm_yr(era: Dict[str, object], plate: int,
                    xyz: np.ndarray) -> np.ndarray:
    """East and north velocity, in cm/yr, of a plate at unit points."""
    arrays = era["arrays"]
    axis = np.asarray(arrays["plate_euler_xyz"][plate], dtype=np.float64)
    rate = np.deg2rad(float(arrays["plate_speed_deg_myr"][plate]))
    radius = float(era["grid"].radius_km)
    # km per Myr is mm per year; a tenth of it is cm per year.
    velocity = np.cross(axis * rate, xyz) * radius / 10.0
    x, y, z = xyz[..., 0], xyz[..., 1], xyz[..., 2]
    lon = np.arctan2(y, x)
    lat = np.arcsin(np.clip(z, -1.0, 1.0))
    east = -np.sin(lon) * velocity[..., 0] + np.cos(lon) * velocity[..., 1]
    north = (-np.sin(lat) * np.cos(lon) * velocity[..., 0]
             - np.sin(lat) * np.sin(lon) * velocity[..., 1]
             + np.cos(lat) * velocity[..., 2])
    return np.stack([east, north], axis=-1)


def _land(era: Dict[str, object]) -> np.ndarray:
    arrays = era["arrays"]
    land = arrays["elevation_m"] - np.float32(era["sea_level_m"]) > 0.0
    if "ice_thickness_m" in arrays:
        land = land | (arrays["ice_thickness_m"] > 0.0)
    return land


def era_plates(era: Dict[str, object], *, lattice_deg: float = 20.0) -> Dict[str, object]:
    """Every plate of the era: where it sits, how big it is, how it moves,
    which plates it is welded to; and a lattice of motion arrows."""
    arrays, grid = era["arrays"], era["grid"]
    plate_id = arrays["plate_id"]
    area = grid.cell_area_km2
    xyz = grid.xyz
    continental = arrays["crust_kind"] == CONTINENTAL
    land = _land(era)
    groups = np.asarray(arrays["plate_group_id"])
    total = float(area.sum())
    plates: List[Dict[str, object]] = []
    for plate in (int(value) for value in np.unique(plate_id)):
        cells = plate_id == plate
        weight = area[cells]
        plate_area = float(weight.sum())
        centre = (xyz[cells] * weight[:, None]).sum(axis=0)
        norm = float(np.linalg.norm(centre))
        if norm < 1e-9:
            centre = xyz[cells][0]
        else:
            centre = centre / norm
        # Label the plate on its own ground: the centroid of a crescent can
        # fall on a neighbour, so the label goes to its cell nearest it.
        nearest = int(np.argmax(xyz[cells] @ centre))
        anchor = xyz[cells][nearest]
        east, north = _velocity_cm_yr(era, plate, anchor)
        lat = float(np.degrees(np.arcsin(np.clip(anchor[2], -1.0, 1.0))))
        lon = float(np.degrees(np.arctan2(anchor[1], anchor[0])))
        welded = [int(other) + 1 for other in np.flatnonzero(groups == groups[plate])
                  if int(other) != plate and np.any(plate_id == other)]
        plates.append({
            "number": plate + 1,
            "lat": round(lat, 3), "lon": round(lon, 3),
            "area_share": round(plate_area / total, 4),
            "continental_share": round(float(area[cells & continental].sum())
                                       / max(plate_area, 1e-9), 4),
            "land_share": round(float(area[cells & land].sum())
                                / max(plate_area, 1e-9), 4),
            "east_cm_yr": round(float(east), 3),
            "north_cm_yr": round(float(north), 3),
            "speed_cm_yr": round(float(np.hypot(east, north)), 3),
            "welded_with": welded,
        })
    # Arrows on a regular lattice of the map, each in the plate under it,
    # as GPlates draws a velocity field: longer is faster.
    arrows = []
    step = max(5.0, float(lattice_deg))
    for lat in np.arange(-90.0 + step / 2, 90.0, step):
        # Fewer arrows towards the poles, where a degree of longitude is short.
        lon_step = min(180.0, step / max(np.cos(np.radians(lat)), 0.2))
        for lon in np.arange(-180.0 + lon_step / 2, 180.0, lon_step):
            row = int(np.clip((90.0 - lat) / 180.0 * grid.h, 0, grid.h - 1))
            col = int(np.clip((lon + 180.0) / 360.0 * grid.w, 0, grid.w - 1))
            plate = int(plate_id[row, col])
            point = xyz[row, col]
            east, north = _velocity_cm_yr(era, plate, point)
            arrows.append({"lat": round(float(grid.lat_deg[row]), 3),
                           "lon": round(float(grid.lon_deg[col]), 3),
                           "plate": plate + 1,
                           "east_cm_yr": round(float(east), 3),
                           "north_cm_yr": round(float(north), 3)})
    return {"plates": plates, "arrows": arrows}


def era_probe(era: Dict[str, object], x_fraction: float,
              y_fraction: float) -> Dict[str, object]:
    """What one piece of the era's ground is, and what last shaped it.

    The crust carries its last event and the age it happened at with it as
    the plates move it (``GeologicCycle._transport``), so a range that rose
    in a collision 200 million years ago still says so wherever it has
    drifted since -- unless something newer has happened to it.
    """
    arrays, grid = era["arrays"], era["grid"]
    row = int(np.clip(float(y_fraction), 0.0, 0.999999) * grid.h)
    col = int(np.clip(float(x_fraction), 0.0, 0.999999) * grid.w) % grid.w
    plate = int(arrays["plate_id"][row, col])
    continental = int(arrays["crust_kind"][row, col]) == CONTINENTAL
    relative = float(arrays["elevation_m"][row, col]) - era["sea_level_m"]
    ice = float(arrays["ice_thickness_m"][row, col]) if "ice_thickness_m" in arrays else 0.0
    if ice > 0.0:
        surface = "ice"
    elif relative > 0.0:
        surface = "land"
    elif continental:
        surface = "shelf sea"
    else:
        surface = "deep ocean"
    code = int(arrays["last_event"][row, col])
    when = float(arrays["last_event_myr"][row, col])
    event = None
    if code != EVENT_STABLE and when >= 0.0:
        event = {"kind": EVENT_NAMES.get(code, "stable crust"),
                 "age_myr": round(when, 3),
                 "before_era_myr": round(max(0.0, era["age_myr"] - when), 3)}
    east, north = _velocity_cm_yr(era, plate, grid.xyz[row, col])
    groups = np.asarray(arrays["plate_group_id"])
    welded = [int(other) + 1 for other in np.flatnonzero(groups == groups[plate])
              if int(other) != plate]
    terrane = int(arrays["terrane_id"][row, col])
    # Every episode the crust remembers, oldest first: the whole story of
    # this ground, as far back as its record goes (``_record_events``).
    codes = arrays["event_codes"][row, col]
    history = [{"kind": EVENT_NAMES.get(int(code), "stable crust"),
                "from_myr": round(float(arrays["event_from_myr"][row, col, slot]), 3),
                "to_myr": round(float(arrays["event_to_myr"][row, col, slot]), 3),
                "began_before_era_myr": round(max(0.0, era["age_myr"]
                                                  - float(arrays["event_from_myr"][row, col, slot])), 3),
                "before_era_myr": round(max(0.0, era["age_myr"]
                                            - float(arrays["event_to_myr"][row, col, slot])), 3)}
               for slot, code in enumerate(codes) if int(code)]
    belts = ore_belts(arrays["event_mask"][row:row + 1, col:col + 1],
                      np.array([[continental]]))
    return {
        "lat": round(float(grid.lat_deg[row]), 3),
        "lon": round(float(grid.lon_deg[col]), 3),
        "crust": "continental" if continental else "oceanic",
        "surface": surface,
        "elevation_m": round(relative, 1),
        "ice_m": round(ice, 1),
        "rock_age_myr": round(float(arrays["crust_age_myr"][row, col]), 1),
        "thickness_km": round(float(arrays["crust_thickness_km"][row, col]), 2),
        "plate": plate + 1,
        "welded_with": welded,
        "speed_cm_yr": round(float(np.hypot(east, north)), 3),
        # Fragments of the first supercontinent are numbered from one; crust
        # the run made itself belongs to none of them.
        "fragment": terrane + 1 if continental and terrane >= 0 else None,
        "last_event": event,
        "history": history,
        # A full record has forgotten what came before its oldest episode.
        "history_complete": len(history) < len(codes),
        "shelf_sea_myr": round(float(arrays["shelf_sea_myr"][row, col]), 1),
        "warm_shelf_myr": round(float(arrays["warm_shelf_myr"][row, col]), 1),
        "ore_belts": [key for key, _, _ in ORE_BELTS if bool(belts[key][0, 0])],
        "temperature_c": round(float(arrays["temperature_c"][row, col]), 1),
        "precipitation_mm": round(float(arrays["precipitation_mm"][row, col]), 0),
    }


def _supercontinent_number(manifest: Dict[str, object], index: int) -> int:
    """How many supercontinents the history has held up to this era: each
    run of eras with at least 75% of the land in one mass is one."""
    count, inside = 0, False
    for row in (manifest.get("snapshots") or [])[:index + 1]:
        metrics = row.get("metrics") or {}
        share = metrics.get("largest_land_component_share",
                            metrics.get("largest_continental_component_share"))
        assembled = isinstance(share, (int, float)) and float(share) >= 0.75
        if assembled and not inside:
            count += 1
        inside = assembled
    return count


def _key_words(key) -> List[int]:
    """A region key as seed words: numbers as they are, words by checksum."""
    words: List[int] = []
    for part in key:
        if isinstance(part, tuple):
            words.extend(_key_words(part))
        elif isinstance(part, str):
            words.append(zlib.crc32(part.encode("utf-8")))
        else:
            words.append(abs(int(part)))
    return words


def _past_name(seed: int, key, kind: str) -> str:
    """A name for a past landmass or ocean, the same for the same key in
    every era of the history: its draws are seeded by the history's seed and
    the key, in one old tongue the seed chooses (world/names.py)."""
    from .names import Language, family_order

    order = family_order()
    language = Language(order[abs(int(seed)) % len(order)], [abs(int(seed)), 4242])
    words = [abs(int(seed)), 1 if kind == "sea" else 0, *_key_words(key)]
    return language.stem(np.random.default_rng(words), kind)[0]


def _anchor(grid: Grid, cells: np.ndarray) -> Dict[str, float]:
    """The cell of a region nearest its centre, as latitude and longitude."""
    xyz = grid.xyz[cells[:, 0], cells[:, 1]]
    weight = grid.cell_area_km2[cells[:, 0], cells[:, 1]]
    centre = (xyz * weight[:, None]).sum(axis=0)
    row, col = cells[int(np.argmax(xyz @ centre))]
    return {"lat": round(float(grid.lat_deg[row]), 3), "lon": round(float(grid.lon_deg[col]), 3)}


def era_land(era: Dict[str, object], index: int) -> tuple:
    """The label map, named landmasses and names by component."""
    arrays, grid = era["arrays"], era["grid"]
    manifest = era["manifest"]
    seed = int((manifest.get("config") or {}).get("seed") or 0)
    land = _land(era)
    terrane = arrays["terrane_id"]
    continental = arrays["crust_kind"] == CONTINENTAL
    area = grid.cell_area_km2
    land_area = float(area[land].sum())
    labels, bodies = label_components(grid, land, min_area_km2=max(float(area.sum()) * .004, land_area * .02))
    keys: Dict[int, tuple] = {}
    names: Dict[int, str] = {}
    landmasses = []
    for body in bodies:
        cells = body["cells"]
        share = body["area_km2"] / max(land_area, 1e-9)
        if share >= 0.75:
            key = ("super", _supercontinent_number(manifest, index))
        else:
            fragments = terrane[cells[:, 0], cells[:, 1]]
            fragments = fragments[continental[cells[:, 0], cells[:, 1]] & (fragments >= 0)]
            if fragments.size:
                key = ("land", int(np.bincount(fragments).argmax()))
            else:
                # Land the history raised itself, an arc or a plateau: known
                # by where it stands, to the nearest ten degrees.
                at = _anchor(grid, cells)
                key = ("isle", int(round(at["lat"] / 10)) + 9, int(round(at["lon"] / 10)) + 18)
        name = _past_name(seed, key, "continent")
        names[body["id"]] = name
        if key in keys.values():
            continue
        keys[body["id"]] = key
        landmasses.append({"name": name,
                           "supercontinent": key[0] == "super",
                           "share_of_land": round(share, 4),
                           **_anchor(grid, cells)})
    return land, labels, keys, names, landmasses


def era_geography(era: Dict[str, object], index: int) -> Dict[str, object]:
    """The era's landmasses and oceans, each with a name that follows it.

    A landmass is known by the fragment of the first supercontinent that
    holds most of its crust, so the continent that drifts off with fragment
    3 is called the same in every era it lasts; the supercontinent itself is
    known by its number in the history (the first, the reassembled one...).
    An ocean is known by the two largest landmasses that border it, so the
    ocean that opens between two continents keeps its name while it divides
    them. Regions too small to name at the run's grid stay unnamed.
    """
    arrays, grid = era["arrays"], era["grid"]
    seed = int((era["manifest"].get("config") or {}).get("seed") or 0)
    continental = arrays["crust_kind"] == CONTINENTAL
    land, labels, keys, names, landmasses = era_land(era, index)
    total = float(grid.cell_area_km2.sum())
    oceans = []
    water = ~land & ~continental
    basin_labels, basins = label_components(grid, water, min_area_km2=total * 0.03)
    basin_names: Dict[int, str] = {}
    for basin in basins:
        cells = basin["cells"]
        # Which named landmasses the basin touches, and along how much coast.
        touching: Dict[tuple, int] = {}
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            rows = np.clip(cells[:, 0] + dy, 0, grid.h - 1)
            cols = (cells[:, 1] + dx) % grid.w
            for label in labels[rows, cols]:
                if int(label) in keys:
                    touching[keys[int(label)]] = touching.get(keys[int(label)], 0) + 1
        sides = tuple(sorted(sorted(touching, key=touching.get, reverse=True)[:2]))
        key = ("ocean", *sides) if sides else ("ocean", int(basin["id"]))
        basin_names[basin["id"]] = _past_name(seed, key, "sea")
        oceans.append({"name": basin_names[basin["id"]],
                       "share_of_planet": round(basin["area_km2"] / total, 4),
                       **_anchor(grid, cells)})
    def named(row: int, col: int) -> Dict[str, str]:
        """The landmass or ocean a cell lies in, by name, for the probe."""
        found = {}
        if int(labels[row, col]) in keys:
            found["landmass"] = names[int(labels[row, col])]
        if int(basin_labels[row, col]) in basin_names:
            found["ocean"] = basin_names[int(basin_labels[row, col])]
        return found

    return {"landmasses": landmasses, "oceans": oceans, "named": named}


def past_geography(history_dir: str, kept_age_myr: float) -> Dict[str, object]:
    """The supercontinents a history held before its kept era, named as the
    viewer names them, for the world built from that era to remember.

    Each run of eras with at least 75% of the land in one mass is one
    supercontinent; it is dated by its first era and by the first era after
    the run, and every date is also given relative to the kept era (the
    world's present). Only eras up to the kept one count: the look-ahead is
    a future the world has not had. The kept era's own landmasses and
    oceans come too, named and placed, so the world's continents and oceans
    can be offered the names the history gave them, and each supercontinent
    names the world ocean round it (the largest ocean of its first era).
    """
    manifest = _manifest(history_dir)
    rows = manifest.get("snapshots") or []
    kept = float(kept_age_myr)
    shares = []
    for row in rows:
        metrics = row.get("metrics") or {}
        share = metrics.get("largest_land_component_share",
                            metrics.get("largest_continental_component_share"))
        shares.append(float(share) if isinstance(share, (int, float)) else None)
    supercontinents = []
    index = 0
    while index < len(rows) and float(rows[index].get("age_myr") or 0.0) <= kept + 1e-6:
        if shares[index] is None or shares[index] < 0.75:
            index += 1
            continue
        start = index
        while (index < len(rows) and shares[index] is not None and shares[index] >= 0.75
               and float(rows[index].get("age_myr") or 0.0) <= kept + 1e-6):
            index += 1
        era = load_era(history_dir, start)
        geography = era_geography(era, start)
        name = next((row["name"] for row in geography["landmasses"] if row["supercontinent"]), None)
        if not name:
            continue
        # The world ocean round it: the largest of its first era's oceans.
        ocean = max(geography["oceans"], key=lambda row: row["share_of_planet"], default=None)
        assembled = float(rows[start].get("age_myr") or 0.0)
        broke = (float(rows[index].get("age_myr") or 0.0)
                 if index < len(rows) and float(rows[index].get("age_myr") or 0.0) <= kept + 1e-6
                 else None)
        supercontinents.append({
            "name": name,
            "share_of_land": round(float(shares[start]), 4),
            "assembled_myr": assembled,
            "assembled_before_present_myr": round(kept - assembled, 3),
            "broke_apart_myr": broke,
            "broke_apart_before_present_myr": (round(kept - broke, 3)
                                               if broke is not None else None),
            **({"ocean": ocean["name"]} if ocean else {}),
        })
    landmasses, oceans = [], []
    if rows:
        index = min(range(len(rows)), key=lambda at: abs(float(rows[at].get("age_myr") or 0.0) - kept))
        if abs(float(rows[index].get("age_myr") or 0.0) - kept) <= 1e-6:
            geography = era_geography(load_era(history_dir, index), index)
            landmasses = [{key: row[key] for key in ("name", "lat", "lon", "share_of_land", "supercontinent")}
                          for row in geography["landmasses"]]
            oceans = [{key: row[key] for key in ("name", "lat", "lon", "share_of_planet")}
                      for row in geography["oceans"]]
    return {"kept_age_myr": kept, "supercontinents": supercontinents,
            **({"landmasses": landmasses} if landmasses else {}),
            **({"oceans": oceans} if oceans else {})}


#: The named supercontinents of each saved history, while its manifest is
#: unchanged: naming one reads its first era's archive.
_CYCLE_NAMES: Dict[tuple, List[Dict[str, object]]] = {}


def cycle_supercontinents(history_dir: str) -> List[Dict[str, object]]:
    """Every supercontinent the whole history holds, the look-ahead too,
    named as the viewer names it, with the era it gathered the land in and
    the first era after it (None while it lasts), for the cycle's story."""
    path = os.path.join(history_dir, "history.json")
    try:
        stat = os.stat(path)
    except OSError:
        return []
    key = (os.path.realpath(history_dir), stat.st_size, stat.st_mtime_ns)
    if key not in _CYCLE_NAMES:
        try:
            rows = past_geography(history_dir, math.inf)["supercontinents"]
        except (OSError, ValueError, KeyError, IndexError):
            rows = []
        if len(_CYCLE_NAMES) >= 8:
            _CYCLE_NAMES.clear()
        _CYCLE_NAMES[key] = [{"name": row["name"], "assembled_myr": row["assembled_myr"],
                              "broke_apart_myr": row["broke_apart_myr"]} for row in rows]
    return _CYCLE_NAMES[key]


def _ramp(values: np.ndarray, stops) -> np.ndarray:
    """Piecewise-linear colours through ``stops`` of (value, (r, g, b))."""
    keys = np.array([value for value, _ in stops], dtype=np.float32)
    colours = np.array([colour for _, colour in stops], dtype=np.float32)
    return np.stack([np.interp(values, keys, colours[:, channel])
                     for channel in range(3)], axis=-1)


def _view_colours(era: Dict[str, object], view: str) -> np.ndarray:
    arrays = era["arrays"]
    continental = arrays["crust_kind"] == CONTINENTAL
    if view == "rock-age":
        # Seafloor as the familiar age map: young red at the ridges through
        # yellow and green to old blue; continents in greys by their age.
        age = arrays["crust_age_myr"].astype(np.float32)
        ocean = _ramp(age, [(0, (214, 48, 39)), (20, (252, 141, 89)),
                            (50, (254, 224, 139)), (90, (145, 207, 96)),
                            (140, (69, 117, 180)), (200, (49, 54, 149))])
        land = _ramp(age, [(0, (250, 236, 210)), (150, (222, 204, 176)),
                           (600, (168, 158, 148)), (3000, (128, 120, 114))])
        image = np.where(continental[..., None], land, ocean)
    elif view == "elevation":
        relative = arrays["elevation_m"].astype(np.float32) - np.float32(era["sea_level_m"])
        sea = _ramp(relative, [(-6500, (8, 29, 88)), (-4000, (34, 94, 168)),
                               (-1500, (65, 152, 196)), (0, (158, 212, 230))])
        ground = _ramp(relative, [(0, (78, 142, 76)), (500, (168, 186, 104)),
                                  (1500, (204, 170, 112)), (3000, (150, 104, 72)),
                                  (5000, (240, 240, 240))])
        image = np.where((relative > 0.0)[..., None], ground, sea)
    elif view == "plates":
        plate_id = arrays["plate_id"].astype(np.int64)
        palette = np.array(PLATE_COLOURS, dtype=np.float32)
        image = palette[plate_id % len(palette)]
        # Continents a shade lighter, so the crust each plate carries reads.
        image = np.where(continental[..., None], image * 0.55 + 255 * 0.45, image * 0.8)
    elif view == "shaped-by":
        # Every piece of crust in the colour of the last event that shaped
        # it, which it carries as it drifts: the belts of old collisions,
        # arcs and rifts read as provinces long after their boundary has
        # gone. Paler is longer ago; untouched crust stays grey or dark sea.
        # Ocean floor is all made at ridges, so spreading is its background.
        palette = {
            EVENT_RIFTING: (255, 195, 74),
            EVENT_SUBDUCTION: (112, 71, 170), EVENT_ARC: (255, 128, 46),
            EVENT_HOTSPOT: (255, 92, 138), EVENT_COLLISION: (238, 75, 62),
            EVENT_SUTURE: (255, 236, 168),
        }
        event = arrays["last_event"]
        before = np.clip((era["age_myr"] - arrays["last_event_myr"]) / 300.0, 0.0, 1.0)
        image = np.where(continental[..., None],
                         np.array([118, 112, 106], dtype=np.float32),
                         np.array([22, 40, 66], dtype=np.float32))
        for code, colour in palette.items():
            mask = (event == code) & (arrays["last_event_myr"] >= 0.0)
            faded = (np.array(colour, dtype=np.float32) * (1.0 - 0.55 * before[..., None])
                     + image * 0.55 * before[..., None])
            image = np.where(mask[..., None], faded, image)
    elif view == "fossils":
        # Where the sea lay over the continents long enough to leave a
        # record (``_lay_down_shelf``): fossil-bearing beds in blue-green,
        # deeper the longer the sea stood there, and the limestone of warm
        # seas in cream. Land the sea never covered stays grey.
        shelf = arrays["shelf_sea_myr"].astype(np.float32)
        warm = arrays["warm_shelf_myr"].astype(np.float32)
        image = np.where(continental[..., None],
                         np.array([118, 112, 106], dtype=np.float32),
                         np.array([22, 40, 66], dtype=np.float32))
        beds = _ramp(shelf, [(FOSSIL_SHELF_MYR, (128, 196, 186)), (60, (58, 150, 150)),
                             (200, (26, 104, 120))])
        limestone = _ramp(warm, [(FOSSIL_SHELF_MYR, (236, 222, 176)), (60, (246, 236, 200)),
                                 (200, (255, 250, 230))])
        image = np.where((continental & (shelf >= FOSSIL_SHELF_MYR))[..., None], beds, image)
        image = np.where((continental & (warm >= FOSSIL_SHELF_MYR))[..., None], limestone, image)
    elif view == "ores":
        # The belts the continents' past left in them (``ORE_BELTS``), each
        # in its own colour; where several overlap, the first listed shows.
        palette = {"suture": (79, 174, 125), "collision": (224, 180, 58),
                   "arc": (194, 107, 60), "rift": (70, 153, 160), "plume": (210, 70, 157)}
        belts = ore_belts(arrays["event_mask"], continental)
        image = np.where(continental[..., None],
                         np.array([118, 112, 106], dtype=np.float32),
                         np.array([22, 40, 66], dtype=np.float32))
        for key, _, _ in reversed(ORE_BELTS):
            image = np.where(belts[key][..., None],
                             np.array(palette[key], dtype=np.float32), image)
    else:
        raise ValueError(f"unknown era view: {view}")
    return np.clip(image, 0, 255).astype(np.uint8)


def render_era_view(era: Dict[str, object], view: str, output_path: str) -> str:
    """Draw the era as ``view`` at exactly the size of its climate frame,
    banner included, so the viewer can swap or compare them in place."""
    scale = HISTORY_FRAME_RENDER_SCALE
    raster = Image.fromarray(_view_colours(era, view), mode="RGB")
    resample = Image.Resampling.NEAREST if view == "plates" else Image.Resampling.LANCZOS
    raster = raster.resize((raster.width * scale, raster.height * scale), resample)
    banner = HISTORY_FRAME_BANNER_HEIGHT
    canvas = Image.new("RGB", (raster.width, raster.height + banner), "#11151b")
    canvas.paste(raster, (0, banner))
    label = {"rock-age": "rock age", "elevation": "height",
             "plates": "plates", "shaped-by": "last shaped by",
             "fossils": "fossils and limestone", "ores": "ore belts"}[view]
    age = Text("{age} million years", age=round(era["age_myr"]))
    ImageDraw.Draw(canvas).text(
        (18, 18), f"{age}  |  {label}",
        fill="#e8edf3", font=_history_frame_font())
    metadata = PngInfo()
    metadata.add_text("cartovox-era-view", ERA_VIEW_VERSION)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    canvas.save(output_path, format="PNG", compress_level=4, pnginfo=metadata)
    return output_path


def ensure_era_view(history_dir: str, index: int, view: str) -> str:
    """The era's view image, drawn once and kept beside its frames."""
    if view not in ERA_VIEWS:
        raise ValueError(f"unknown era view: {view}")
    path = os.path.join(history_dir, "frames", f"view_{view}_{int(index):03d}.png")
    try:
        with Image.open(path) as existing:
            if existing.info.get("cartovox-era-view") == ERA_VIEW_VERSION:
                return path
    except (FileNotFoundError, OSError):
        pass
    era = load_era(history_dir, int(index))
    with replacing(path, ".png") as temporary_path:
        render_era_view(era, view, temporary_path)
    return path


def era_summary(history_dir: str, index: int, x_fraction: Optional[float] = None,
                y_fraction: Optional[float] = None) -> Dict[str, object]:
    """The viewer's one read of an era: its plates, and a probe if asked."""
    era = load_era(history_dir, int(index))
    geography = era_geography(era, int(index))
    named = geography.pop("named")
    result = {"index": int(index), "age_myr": era["age_myr"], **era_plates(era), **geography}
    if x_fraction is not None and y_fraction is not None:
        probe = era_probe(era, x_fraction, y_fraction)
        grid = era["grid"]
        row = int(np.clip(float(y_fraction), 0.0, 0.999999) * grid.h)
        col = int(np.clip(float(x_fraction), 0.0, 0.999999) * grid.w) % grid.w
        result["probe"] = {**probe, **named(row, col)}
    return result

"""The bound atlas's legend: what the plates' marks mean, read from the plates.

A key printed from a list would explain sea lanes to a world without a ship
and leave out the fungal forest a reader is staring at. So this one is
measured: every bound plate's saved window is cut out of the saved fields,
and a row is printed only for what the renderer (world/atlas_stages.py) draws
in that window at that plate's scale -- towns and stamped terrain only on the
continental and regional plates, tracks never on the world plate, ley lines
only on the regional ones -- with the plates it appears on beside it when it
is not on all of them.

The swatches are the plates' own marks. Symbols are the very stamps the
renderer pastes (`world.brushes.BrushLibrary`, at this world's seed); lines
and ground colours are drawn with the colours and relative weights the
stages use, on the plates' paper.

Scale and projection are measured the same way. A plate's scale is the
width of ground it shows over the width it prints at on this paper, the
basis its own scale bar uses (the equator, and every meridian on a
plate-carrée sheet); the projection is the one the world plate was drawn in
and the plate carrée every closer sheet is cropped from.

The player edition passes inputs already filtered by the campaign's rules
(world/player_atlas.py), so a hidden place of power is not keyed and a road
the party has not been shown is not explained.
"""

from __future__ import annotations

import math
import os
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .atlas_key import min_patch_cells, visible_kinds
from .atlas_stages import PlateWindow, window_of

#: Swatch size on the page, and the density its picture is drawn at.
CHIP_W_IN = 0.44
CHIP_H_IN = 0.22
CHIP_GAP_IN = 0.05
CHIP_DPI = 300

#: The plates' paper, as the renderer lays it (world/atlas.py ``PAPER``).
PLATE_PAPER = (232, 219, 190)

#: Ground colours below this share of the land the plates show are summed
#: into one closing note rather than given a row each.
GROUND_MIN_SHARE = 0.005
GROUND_MAX_ROWS = 14

SECTIONS = (
    ("settlements", "Settlements and works"),
    ("lines", "Lines"),
    ("terrain", "Terrain symbols"),
    ("powers", "Places of power"),
    ("ground", "Ground colour"),
    ("water", "Water"),
    ("projection", "Projection"),
    ("scale", "Scale"),
)

#: Sea depth stops, from the base paint (atlas_stages.stage_base_paint): the
#: shallow colour holds to 100 m, the open-sea colour is reached at 520 m and
#: the deep colour at 4,000 m.
SEA_STOPS_M = (100, 520, 4000)

#: Biomes that are water, keyed in the water section rather than as ground.
WATER_BIOMES = ("Lake",)

_TREES = {
    "Boreal forest": ("conifer", (84, 114, 96)),
    "Temperate rainforest": ("conifer", (70, 114, 92)),
    "Temperate broadleaf forest": ("broad", (100, 140, 80)),
    "Monsoon forest": ("broad", (108, 148, 72)),
    "Tropical rainforest": ("broad", (76, 126, 70)),
    "Mangrove coast": ("palm", (90, 126, 88)),
    "Mediterranean woodland": ("broad", (138, 148, 82)),
    "Tropical savanna": ("broad", (148, 154, 76)),
    "Flooded grassland": ("marsh", (114, 160, 128)),
    "Marsh": ("marsh", (120, 144, 102)),
    "Swamp forest": ("broad", (84, 122, 92)),
    "Bog and fen": ("marsh", (138, 126, 112)),
    "Salt marsh": ("marsh", (132, 156, 136)),
    "Tundra": ("conifer", (138, 148, 128)),
}
_TREE_WORDS = {"conifer": "Needleleaf trees", "broad": "Broadleaf trees",
               "palm": "Mangrove", "marsh": "Marsh, bog and fen"}
_DESERTS = ("Subtropical desert", "Semi-arid scrub", "Cold desert")
_ICE = ("Ice cap", "Polar desert")

#: Fantasy kinds the close-in plates stamp, with the stamp they use.
_FANTASY_STAMPS = {
    "fungal": ("mushroom", ((196, 104, 188),)),
    "blightland": ("deadtree", ((74, 64, 68),)),
    "ashland": ("deadtree", ((92, 88, 86),)),
    "glasswaste": ("crystal", ((206, 214, 236),)),
    "feywood": ("conifer", ((158, 208, 196),)),
    "frostbound": ("ice_spire", ()),
    "firelands": ("lava", ()),
    "skyland": ("floating", ((128, 158, 116),)),
    "maelstrom": ("whirl", ()),
    "sunken": ("ruin", ()),
}


# --------------------------------------------------------------------------
# Plate numerals
# --------------------------------------------------------------------------

_ROMAN = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
          (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"),
          (4, "IV"), (1, "I"))


def roman(number: int) -> str:
    """``4`` -> ``IV``; the numeral a plate is cited by."""
    number = int(number)
    if number <= 0:
        raise ValueError("Plates are numbered from one")
    out = []
    for value, letters in _ROMAN:
        while number >= value:
            out.append(letters)
            number -= value
    return "".join(out)


def numeral_list(numbers: Sequence[int]) -> str:
    """``[2, 3, 4, 7]`` -> ``II–IV, VII``: runs of three or more as a range."""
    ordered = sorted(set(int(n) for n in numbers))
    parts, start = [], 0
    while start < len(ordered):
        end = start
        while end + 1 < len(ordered) and ordered[end + 1] == ordered[end] + 1:
            end += 1
        if end - start >= 2:
            parts.append(f"{roman(ordered[start])}–{roman(ordered[end])}")
        else:
            parts.extend(roman(n) for n in ordered[start:end + 1])
        start = end + 1
    return ", ".join(parts)


# --------------------------------------------------------------------------
# What the legend reads
# --------------------------------------------------------------------------

def legend_inputs(world_dir: str) -> Optional[Dict[str, Any]]:
    """The saved fields the legend measures, or None if the world keeps none.

    The renderer's source (``atlas_source.json``) and the numerical fields,
    shaped as `world.deferred_atlas._saved_atlas_inputs` shapes them so the
    player edition's filter (`world.player_atlas.player_inputs`) applies to
    them unchanged, but without the river re-routing that loader does for
    drawing, which the key does not need and which costs seconds.
    """
    from .config import CONFIG, apply_dict_overrides
    from .manifest import read_json
    from .grid_for import grid_for

    source = read_json(os.path.join(world_dir, "atlas_source.json"), {}) or {}
    data_path = os.path.join(world_dir, "world_data.npz")
    if not source or not os.path.isfile(data_path):
        return None
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    try:
        cfg = apply_dict_overrides(CONFIG, config)
    except (TypeError, ValueError):
        cfg = CONFIG
    try:
        with np.load(data_path, allow_pickle=False) as saved:
            land = np.asarray(saved["land"], dtype=bool)
            fields = {name: np.asarray(saved[name]) for name in (
                "elevation", "biome_id", "realm", "fantasy_id",
                "fantasy_intensity", "is_river", "lake", "boundary_type")
                if name in saved.files}
    except (OSError, ValueError, KeyError):
        return None
    if "elevation" not in fields or "biome_id" not in fields:
        return None
    height, width = land.shape
    grid = grid_for(config, width, height, float(config.get("radius_km", cfg.radius_km)))
    shape = land.shape
    civ = source.get("civilization") or {}
    settle = source.get("settlement") or {}
    fantasy = source.get("fantasy") or {}
    from .walls import saved_settlement_walls
    return {
        "cfg": cfg, "grid": grid, "land": land,
        "elevation": fields["elevation"].astype(np.float32),
        "biome_id": fields["biome_id"],
        "names": dict(summary.get("names") or {}),
        "hydrology": SimpleNamespace(
            is_river=fields.get("is_river", np.zeros(shape, bool)).astype(bool),
            lake=fields.get("lake", np.zeros(shape, bool)).astype(bool)),
        "civilization": SimpleNamespace(
            cradles=list(civ.get("cradles") or []),
            secondary=list(civ.get("secondary") or []),
            towns=list(civ.get("towns") or [])),
        "settlement": SimpleNamespace(
            # The author's walls, saved beside the atlas source (world/walls.py).
            **saved_settlement_walls(world_dir),
            realm=fields.get("realm", np.full(shape, -1)),
            roads=[np.asarray(row) for row in settle.get("roads") or []],
            road_class=list(settle.get("road_class") or []),
            road_ends=list(settle.get("road_ends") or []),
            road_drawn=list(settle.get("road_drawn") or []),
            road_names=list(settle.get("road_names") or []),
            road_kind=list(settle.get("road_kind") or []),
            railways=[np.asarray(row) for row in settle.get("railways") or []],
            railway_class=list(settle.get("railway_class") or []),
            river_services=[np.asarray(row) for row in settle.get("river_services") or []],
            river_service_direction=list(settle.get("river_service_direction") or []),
            sea_lanes=[np.asarray(row) for row in settle.get("sea_lanes") or []],
            sea_lane_drawn=list(settle.get("sea_lane_drawn") or []),
            sea_lane_names=list(settle.get("sea_lane_names") or []),
            sea_lane_ends=list(settle.get("sea_lane_ends") or []),
            sea_lane_roles=list(settle.get("sea_lane_roles") or []),
            forts=list(settle.get("forts") or [])),
        "fantasy": SimpleNamespace(
            id_map=fields.get("fantasy_id", np.zeros(shape, np.int16)),
            intensity=fields.get("fantasy_intensity", np.zeros(shape, np.float32)),
            regions=list(fantasy.get("regions") or []),
            leylines=list(fantasy.get("leylines") or [])),
        "tectonics": SimpleNamespace(btype=fields.get("boundary_type")),
    }


def _grid_shape(world_dir: str, inputs: Optional[Mapping[str, Any]]
                ) -> Optional[Tuple[int, int, float]]:
    """The grid's width, height and radius: the scale needs nothing more."""
    if inputs is not None:
        grid = inputs["grid"]
        return int(grid.w), int(grid.h), float(grid.radius_km)
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    try:
        width, height = int(config["width"]), int(config["height"])
    except (KeyError, TypeError, ValueError):
        return None
    if str(config.get("world_shape") or "globe") == "flat":
        # A flat world's sheet has its own cells, not the config's globe grid.
        from .planar_grid import saved_planar_grid
        grid = saved_planar_grid(config)
        return int(grid.w), int(grid.h), float(grid.radius_km)
    radius = (config.get("radius_km")
              or (summary.get("planet") or {}).get("radius_km") or 6371.0)
    return width, height, float(radius)


def _window(shape: Tuple[int, int, float], region: Sequence[float]) -> PlateWindow:
    """The plate's cell window, counting on past the date line if it crosses it."""
    from .atlas import plate_window
    width, height, _radius = shape
    grid = SimpleNamespace(w=width, h=height)
    return window_of(grid, plate_window(grid, tuple(region)))


def _in(rec: Mapping[str, Any], window: PlateWindow) -> bool:
    try:
        return window.contains(int(rec["row"]), int(rec["col"]))
    except (KeyError, TypeError, ValueError):
        return False


def _path_in(path: Any, window: PlateWindow) -> bool:
    """Whether a route runs through a window far enough to be drawn (3 points)."""
    inside = 0
    for point in path:
        try:
            ry, rx = int(point[0]), int(point[1])
        except (TypeError, ValueError, IndexError):
            continue
        if window.contains(ry, rx):
            inside += 1
            if inside >= 3:
                return True
    return False


def _line_in(line: Any, window: PlateWindow, shape) -> bool:
    width, height, _radius = shape
    inside = 0
    for lat, lon in line or []:
        x = (float(lon) + 180.0) / 360.0 * width
        y = (90.0 - float(lat)) / 180.0 * height
        if window.contains(y, x):
            inside += 1
            if inside >= 3:
                return True
    return False


def plate_mode(plate: Mapping[str, Any]) -> str:
    """The drawing language a plate was rendered in (world, continent, region)."""
    mode = str(plate.get("mode") or plate.get("kind") or "region")
    return mode if mode in ("world", "continent", "region") else "region"


def measure(world_dir: str, plates: Sequence[Mapping[str, Any]],
            regions: Mapping[str, Sequence[float]],
            printed_width_in: Mapping[str, float], *,
            inputs: Optional[Mapping[str, Any]] = None,
            projection: Optional[str] = None,
            fogged: bool = False) -> Dict[str, Any]:
    """Every row the legend prints, read from the bound plates' windows.

    ``plates`` carry ``file``, ``number`` (the plate's numeral as an int),
    ``title`` and ``mode``; ``regions`` and ``printed_width_in`` are keyed by
    file. With no ``inputs`` (a world that keeps no renderer source) only
    the projection and the scales are measured.
    """
    shape = _grid_shape(world_dir, inputs)
    windows = {}
    if shape is not None:
        for plate in plates:
            region = regions.get(plate["file"])
            try:
                windows[plate["file"]] = _window(shape, [float(v) for v in region])
            except (TypeError, ValueError):
                continue
    rows: Dict[str, Dict[str, Any]] = {}

    def mark(section, key, label, plate, chips, note=""):
        row = rows.setdefault(key, {"section": section, "id": key, "label": label,
                                    "plates": [], "chips": [], "note": note,
                                    "modes": set()})
        if plate["number"] not in row["plates"]:
            row["plates"].append(plate["number"])
        row["modes"].add(plate_mode(plate))
        # A mark drawn one way on the world plate and another closer in (a
        # town's dot and its stamp, a place's tint and its symbols) shows
        # both, the close-in one first.
        # One swatch a way of drawing: the forest kinds share a stamp in
        # several greens, and the first met stands for them all.
        for chip in chips:
            if all((chip.get("type"), chip.get("kind")) != (held.get("type"), held.get("kind"))
                   for held in row["chips"]):
                row["chips"].append(chip)
        row["chips"].sort(key=lambda chip: chip.get("type") in ("dot", "fill"))

    ground_cells: Dict[str, int] = {}
    land_total = 0
    if inputs is not None and shape is not None:
        land_total = _measure_marks(inputs, plates, windows, mark, ground_cells,
                                    projection="equirectangular" if fogged else projection)
    if fogged:
        for plate in plates:
            mark("ground", "veil", "Not yet explored: the map lies under a veil",
                 plate, [{"type": "fill", "color": (238, 228, 202), "under": (120, 140, 110)}])

    result_rows = _finish_rows(rows, plates, ground_cells, land_total)
    from .planar_grid import sheet_of
    sheet = sheet_of(world_dir)
    if sheet is not None:
        # A flat world's plates are cut from its sheet as it lies.
        projections = _sheet_projection_rows(plates, windows, shape, sheet)
        scales = _sheet_scale_rows(plates, windows, shape, printed_width_in, sheet)
    else:
        projections = _projection_rows(plates, windows, shape, projection)
        scales = _scale_rows(plates, windows, shape, printed_width_in, projection)
    return {
        "source": "measured" if inputs is not None else "scales",
        "rows": result_rows + projections + scales,
        "scales": [row["scale"] for row in scales],
        "projections": [row["projection"] for row in projections],
    }


def _visible_powers(grid, plate, window, fantasy_ids, projection):
    """Apply the plate key's area and minimum-thickness rule at printed scale.

    The book fits each plate uniformly, so the ratio to plate width is the
    same in print as in delivered pixels. Use the same cell-edge geometry
    as the plate's key, including the world projection's squeeze.
    """
    from .plate_memory import plate_height
    from .presentation import normalise_projection

    projection = normalise_projection(projection)
    width = plate.get("pixel_width") or 2600
    height = plate_height(width, window.nrow, window.ncol)
    if projection != "equirectangular" and plate_mode(plate) == "world" and not getattr(grid, "plane", False):
        from .atlas import projected_cell_positions, projected_sheet

        south = 90.0 - window.r1 * 180.0 / grid.h
        north = 90.0 - window.r0 * 180.0 / grid.h
        to_sheet, _ = projected_sheet(projection, width, height, south, north)
        position = projected_cell_positions(grid, projection, to_sheet)

        def to_px(row, col):
            return position(row + window.r0 - 0.5, col + window.c0 - 0.5)
    else:
        def to_px(row, col):
            return col * width / window.ncol, row * height / window.nrow

    return visible_kinds(fantasy_ids, min_patch_cells(window.ncol), to_px, width)


def _measure_marks(inputs, plates, windows, mark, ground_cells, *, projection) -> int:
    from .biomes import BIOME_NAMES
    from .fantasy import FANTASY_COLOR, FANTASY_INDEX, FANTASY_NAME
    from .tectonics import ARC, SUBDUCT

    cfg = inputs["cfg"]
    land = inputs["land"]
    elevation = inputs["elevation"]
    biome = inputs["biome_id"]
    hydro = inputs["hydrology"]
    civ = inputs["civilization"]
    settle = inputs["settlement"]
    fantasy = inputs["fantasy"]
    tec = inputs.get("tectonics")
    btype = getattr(tec, "btype", None) if tec is not None else None
    shape = (int(inputs["grid"].w), int(inputs["grid"].h), float(inputs["grid"].radius_km))
    name_of = {name: index for index, name in enumerate(BIOME_NAMES)}
    kind_of = {index: key for key, index in FANTASY_INDEX.items()}
    classes = list(getattr(settle, "road_class", None) or [])
    from .route_kinds import (ROAD_KIND_LABELS, kinds_of, rail_kind, RAIL_KIND_LABELS,
                              WALL_KIND_LABELS, wall_kind)
    kinds = kinds_of(classes, getattr(settle, "road_kind", None))
    from .nations import civilisation_places, settlement_roles
    roles = settlement_roles(inputs.get("names") or {})
    settlements = {"Capital": [], "City": [], "Town": []}
    for key, site in civilisation_places(civ):
        default = {"C": "Capital", "s": "City", "t": "Town"}[key[0]]
        settlements[roles.get(key, default)].append(site)
    land_total = 0

    for plate in plates:
        window = windows.get(plate["file"])
        if window is None:
            continue
        crop = window.crop
        mode = plate_mode(plate)
        stamped = mode in ("continent", "region")
        L = crop(land)
        E = crop(elevation)
        B = crop(biome)
        FID = crop(np.asarray(fantasy.id_map))

        # -- settlements and works
        tiers = [("capital", "Seat of a realm", 3, settlements["Capital"]),
                 ("city", "City", 2, settlements["City"])]
        if stamped:
            tiers.append(("town", "Town", 1, settlements["Town"]))
        for key, label, tier, records in tiers:
            inside = [rec for rec in records if _in(rec, window)]
            if not inside:
                continue
            if stamped:
                mark("settlements", key, label, plate,
                     [{"type": "sprite", "kind": "city", "args": (tier,)}])
                if any(rec.get("port") for rec in inside):
                    mark("settlements", "port", "Port", plate,
                         [{"type": "sprite", "kind": "port", "args": (2,)}])
            else:
                mark("settlements", key, label, plate, [{"type": "dot", "tier": tier}])
        if stamped and any(_in(fort, window) for fort in getattr(settle, "forts", []) or []):
            mark("settlements", "fort", "Fortress holding a pass", plate,
                 [{"type": "sprite", "kind": "fort", "args": ()}])

        # -- lines
        if crop(np.asarray(hydro.is_river)).any():
            mark("lines", "river", "River", plate, [{"type": "river"}])
        realm = crop(np.asarray(settle.realm))
        if ((realm >= 0) & L).any():
            mark("lines", "frontier", "Realm frontier; a realm's land is washed in its colour",
                 plate, [{"type": "frontier"}])
        for index, road in enumerate(getattr(settle, "roads", []) or []):
            cls = classes[index] if index < len(classes) else "spur"
            if mode == "world" and cls == "track":
                continue
            if _path_in(road, window):
                kind = kinds[index] if index < len(kinds) else cls
                if kind not in ("trunk", "spur", "track"):
                    # A kind beyond the ranks keys under its own symbol.
                    mark("lines", f"road_{kind}", ROAD_KIND_LABELS[kind], plate,
                         [{"type": "road", "class": kind}])
                    continue
                key = {"trunk": "road_trunk", "track": "road_track"}.get(cls, "road_spur")
                label = {"road_trunk": "Trunk road, carrying the most traffic",
                         "road_spur": "Road", "road_track": "Track"}[key]
                mark("lines", key, label, plate, [{"type": "road", "class": cls}])
        rail_lines = list(getattr(settle, "railway_class", None) or [])
        for index, rail in enumerate(getattr(settle, "railways", None) or []):
            if _path_in(rail, window):
                kind = rail_kind(rail_lines[index] if index < len(rail_lines) else None)
                mark("lines", f"railway_{kind}", RAIL_KIND_LABELS[kind], plate,
                     [{"type": "railway", "class": kind}])
        if any(_path_in(lane, window) for lane in getattr(settle, "sea_lanes", []) or []):
            mark("lines", "sea_lane", "Sea lane", plate, [{"type": "sea_lane"}])
        if any(_path_in(svc, window) for svc in getattr(settle, "river_services", []) or []):
            mark("lines", "river_service", "River service", plate, [{"type": "river_service"}])
        # The author's walls, each kind under its own symbol (world/walls.py).
        wall_kinds = list(getattr(settle, "wall_class", None) or [])
        for index, cells in enumerate(getattr(settle, "walls", None) or []):
            if any(window.contains(int(row), int(col))
                   for row, col in np.asarray(cells, dtype=int).reshape(-1, 2)):
                kind = wall_kind(wall_kinds[index] if index < len(wall_kinds) else None)
                mark("lines", f"wall_{kind}", WALL_KIND_LABELS[kind], plate,
                     [{"type": "wall", "class": kind}])
        if (bool(getattr(cfg, "draw_leylines", False)) and mode == "region"
                and any(_line_in(line, window, shape)
                        for line in getattr(fantasy, "leylines", []) or [])):
            mark("lines", "leyline", "Ley line between places of power", plate,
                 [{"type": "leyline"}])
        if getattr(inputs["grid"], "plane", False):
            # A flat world's plates, its world sheet too, carry a km grid.
            mark("lines", "graticule", "Grid of round km from the sheet's middle, marked at the edges",
                 plate, [{"type": "graticule"}])
        elif mode != "world":
            mark("lines", "graticule", "Graticule, degrees marked at the edges", plate,
                 [{"type": "graticule"}])

        # -- terrain stamps, close-in plates only
        if stamped:
            plain = L & (FID == 0)
            if (plain & (E > 1500.0)).any():
                mark("terrain", "mountain", "Mountains", plate,
                     [{"type": "sprite", "kind": "mountain", "args": (0.6, False)}])
                if (plain & (E > 220.0) & (E <= 1150.0)).any():
                    mark("terrain", "hill", "Hills", plate,
                         [{"type": "sprite", "kind": "hill", "args": ()}])
            if btype is not None:
                volcanic = np.isin(crop(np.asarray(btype)), (ARC, SUBDUCT))
                if (plain & volcanic & (E > 900.0)).any():
                    mark("terrain", "volcano", "Volcanoes", plate,
                         [{"type": "sprite", "kind": "volcano", "args": ()}])
            for bname, (kind, colour) in _TREES.items():
                index = name_of.get(bname)
                if index is not None and (plain & (B == index)).any():
                    mark("terrain", f"tree_{kind}", _TREE_WORDS[kind], plate,
                         [{"type": "sprite", "kind": kind, "args": (colour,)}])
            for bname in _DESERTS:
                index = name_of.get(bname)
                if index is not None and (plain & (B == index) & (E < 900.0)).any():
                    mark("terrain", "dune", "Sand sea", plate,
                         [{"type": "sprite", "kind": "dune", "args": ()}])
                    break
            for bname in _ICE:
                index = name_of.get(bname)
                if index is not None and (L & (B == index) & (FID == 0)).any():
                    mark("terrain", "ice", "Ice sheet", plate,
                         [{"type": "sprite", "kind": "ice_floe", "args": ()}])
                    break

        # -- places of power: their ground is repainted in their colour. Only
        # ground a reader can see at the plate's scale is keyed, by the rule
        # the plate's own key follows (world/atlas_key.py).
        for fid in _visible_powers(inputs["grid"], plate, window, FID, projection):
            key = kind_of.get(fid)
            if key is None:
                continue
            chips = [{"type": "fill", "color": tuple(FANTASY_COLOR.get(fid, (128, 128, 128)))}]
            if stamped and key in _FANTASY_STAMPS:
                stamp, args = _FANTASY_STAMPS[key]
                chips = [{"type": "sprite", "kind": stamp, "args": args,
                          "under": tuple(FANTASY_COLOR.get(fid, (128, 128, 128)))}]
            mark("powers", f"power_{key}", FANTASY_NAME.get(fid, key), plate, chips)

        # -- ground and water
        values, counts = np.unique(B[L & (FID == 0)], return_counts=True)
        for value, count in zip(values, counts):
            index = int(value)
            # Lakes are keyed under water, with the colour they are drawn in.
            if 0 <= index < len(BIOME_NAMES) and BIOME_NAMES[index] not in WATER_BIOMES:
                ground_cells[BIOME_NAMES[index]] = ground_cells.get(BIOME_NAMES[index], 0) + int(count)
                land_total += int(count)
        if (~L).any():
            mark("water", "sea", "Sea: shallows to 100 m, open sea from 520 m, "
                 "deep from 4,000 m", plate, [{"type": "sea"}])
        if crop(np.asarray(hydro.lake)).any():
            mark("water", "lake", "Lake", plate, [{"type": "lake"}])
    return land_total


def _finish_rows(rows, plates, ground_cells, land_total) -> List[Dict[str, Any]]:
    everything = sorted(plate["number"] for plate in plates)
    out = []
    for row in rows.values():
        numbers = sorted(row["plates"])
        note = row["note"]
        if len(row["chips"]) > 1 and row["chips"][-1].get("type") == "dot":
            note = (note + "; " if note else "") + "a dot on the world plate"
        elif len(row["chips"]) > 1 and row["chips"][-1].get("type") == "fill":
            note = (note + "; " if note else "") + "colour only on the world plate"
        if numbers != everything:
            where = "Plate" if len(numbers) == 1 else "Plates"
            note = (note + "; " if note else "") + f"{where} {numeral_list(numbers)}"
        out.append({**{k: v for k, v in row.items() if k != "modes"},
                    "plates": numbers, "note": note})
    if land_total:
        ranked = sorted(ground_cells.items(), key=lambda item: (-item[1], item[0]))
        kept = [(name, cells) for name, cells in ranked
                if cells / land_total >= GROUND_MIN_SHARE][:GROUND_MAX_ROWS]
        rest = land_total - sum(cells for _name, cells in kept)
        for position, (name, cells) in enumerate(kept):
            share = cells / land_total
            note = f"{share * 100:.0f}% of the land shown" if share >= 0.01 else "under 1% of the land shown"
            if position == len(kept) - 1 and rest > 0:
                note += f"; {rest / land_total * 100:.1f}% is rarer ground"
            out.append({"section": "ground", "id": f"ground:{name}", "label": name,
                        "plates": everything, "note": note,
                        "chips": [{"type": "ground", "biome": name}],
                        "share": round(share, 4)})
    order = {key: index for index, (key, _title) in enumerate(SECTIONS)}
    return sorted(out, key=lambda row: (order[row["section"]], _row_rank(row)))


_RANK = ["capital", "city", "town", "port", "fort", "river", "frontier", "road_royal",
         "road_trunk", "road_spur", "road_cart", "road_pass", "road_causeway",
         "road_track", "road_footpath", "road_old", "railway_mainline", "railway_branch",
         "sea_lane", "wall_great_wall", "wall_sea_wall", "wall_earthwork", "leyline", "graticule", "mountain",
         "hill", "volcano", "tree_conifer", "tree_broad", "tree_palm", "tree_marsh",
         "dune", "ice", "veil", "sea", "lake"]


def _row_rank(row) -> Tuple[int, float, str]:
    if row["section"] == "ground" and row["id"] != "veil":
        return (len(_RANK), -float(row.get("share") or 0), row["label"])
    key = row["id"]
    return (_RANK.index(key) if key in _RANK else len(_RANK) - 1, 0.0, row["label"])


def _projection_name(projection: str) -> Tuple[str, str]:
    from .presentation import PROJECTIONS, projection_base
    # A sheet about another meridian is still its projection by name.
    key = projection_base(projection)
    spec = PROJECTIONS[key]
    return key, spec["short"]


#: World-plate projections whose equator runs the sheet's full width, so the
#: scale at the equator can be read off the plate's width. The butterflies
#: and the double disk fold the equator, and their scale varies across the
#: sheet too much for one number.
EQUATOR_SPANS_WIDTH = ("equirectangular", "equal-earth", "robinson", "mollweide", "mercator")


def _projection_rows(plates, windows, shape, projection) -> List[Dict[str, Any]]:
    from .atlas import _graticule_step

    rows = []
    # Only plates whose saved window is known: one without (a plate added by
    # hand) was not necessarily drawn by the renderer at all.
    plates = [plate for plate in plates if plate["file"] in windows]
    world = [plate for plate in plates if plate_mode(plate) == "world"]
    close = [plate for plate in plates if plate_mode(plate) != "world"]
    world_key = _projection_name(projection or "equirectangular")[0]
    if world and world_key == "equirectangular":
        # The world plate is a plate carrée like the rest: one row says so.
        close, world = sorted(world + close, key=lambda plate: plate["number"]), []
    if world:
        key, name = _projection_name(projection or "equirectangular")
        from .presentation import PROJECTIONS
        note = PROJECTIONS[key]["note"]
        rows.append({"section": "projection", "id": f"projection:{key}", "label": name,
                     "plates": [p["number"] for p in world],
                     "note": f"Plate {numeral_list([p['number'] for p in world])}: {note}",
                     "chips": [], "projection": {"id": key, "name": name,
                                                 "plates": [p["number"] for p in world]}})
    if close:
        steps = set()
        if shape is not None:
            width, height, _radius = shape
            for plate in close:
                window = windows.get(plate["file"])
                if window is None or plate_mode(plate) == "world":
                    continue
                r0, r1, c0, c1 = window
                lat_span = (r1 - r0) * 180.0 / height
                lon_span = (c1 - c0) * 360.0 / width
                steps.add(_graticule_step(min(lat_span, lon_span * 0.7)))
        numbers = [p["number"] for p in close]
        grid_words = ""
        if steps:
            ordered = sorted(steps)
            grid_words = ("; graticule every " + ", ".join(f"{s:g}°" for s in ordered))
        rows.append({"section": "projection", "id": "projection:plate-carree",
                     "label": "Plate carrée (equirectangular)", "plates": numbers,
                     "note": (f"{'Plate' if len(numbers) == 1 else 'Plates'} "
                              f"{numeral_list(numbers)}: cut from the simulation's own "
                              f"grid, north up; true along the meridians, east–west "
                              f"stretched by 1/cos(latitude){grid_words}"),
                     "chips": [], "projection": {"id": "plate-carree",
                                                 "name": "Plate carrée (equirectangular)",
                                                 "plates": numbers,
                                                 "graticule_deg": sorted(steps)}})
    return rows


def _sheet_projection_rows(plates, windows, shape, sheet) -> List[Dict[str, Any]]:
    """A flat world's one projection row: its plates are its sheet's square
    cells, north up, the same scale everywhere, lettered on a km grid."""
    from .map_furniture import _nice
    plates = [plate for plate in plates if plate["file"] in windows]
    if not plates or shape is None:
        return []
    width, height, _radius = shape
    steps = set()
    for plate in plates:
        r0, r1, c0, c1 = windows[plate["file"]]
        span_x = (c1 - c0) * sheet.width_km / width
        span_y = (r1 - r0) * sheet.height_km / height
        steps.add(_nice(min(span_x, span_y * 1.4) / 5.0))
    numbers = [p["number"] for p in plates]
    grid_words = "; grid every " + ", ".join(f"{s:,.0f} km" for s in sorted(steps))
    return [{"section": "projection", "id": "projection:flat-sheet",
             "label": "Flat sheet (no projection)", "plates": numbers,
             "note": (f"{'Plate' if len(numbers) == 1 else 'Plates'} "
                      f"{numeral_list(numbers)}: cut from the flat world's own square cells, "
                      f"north the top of the sheet; true to scale everywhere, "
                      f"{sheet.width_km:,.0f} by {sheet.height_km:,.0f} km{grid_words}"),
             "chips": [], "projection": {"id": "flat-sheet", "name": "Flat sheet (no projection)",
                                         "plates": numbers, "grid_km": sorted(steps)}}]


def _sheet_scale_rows(plates, windows, shape, printed_width_in, sheet) -> List[Dict[str, Any]]:
    """Each plate's scale on a flat world: one figure, true everywhere."""
    rows = []
    if shape is None:
        return rows
    width = shape[0]
    for plate in plates:
        window = windows.get(plate["file"])
        printed = printed_width_in.get(plate["file"])
        if window is None or not printed:
            continue
        _r0, _r1, c0, c1 = window
        ground_km = (c1 - c0) * sheet.width_km / width
        km_per_cm = ground_km / (float(printed) * 2.54)
        denominator = _round_scale(km_per_cm * 100_000)
        numeral = roman(plate["number"])
        rows.append({"section": "scale", "id": f"scale:{plate['file']}",
                     "label": f"{numeral}  {plate['title']}", "plates": [plate["number"]],
                     "note": f"1 : {denominator:,} · 1 cm to {km_per_cm:,.0f} km everywhere",
                     "chips": [],
                     "scale": {"plate": numeral, "file": plate["file"],
                               "km_per_cm": round(km_per_cm, 2), "denominator": denominator,
                               "basis": "everywhere"}})
    return rows


def _round_scale(denominator: float) -> int:
    """A representative fraction to two significant figures, as atlases print it."""
    if denominator <= 0:
        return 0
    digits = int(math.floor(math.log10(denominator))) - 1
    return int(round(denominator / 10 ** digits) * 10 ** digits)


def _scale_rows(plates, windows, shape, printed_width_in, projection) -> List[Dict[str, Any]]:
    rows = []
    if shape is None:
        return rows
    width, _height, radius = shape
    from .presentation import normalise_projection
    world_projection = normalise_projection(projection or "equirectangular")
    for plate in plates:
        window = windows.get(plate["file"])
        printed = printed_width_in.get(plate["file"])
        if window is None or not printed:
            continue
        _r0, _r1, c0, c1 = window
        ground_km = (c1 - c0) * 2.0 * math.pi * radius / width
        km_per_cm = ground_km / (float(printed) * 2.54)
        world = plate_mode(plate) == "world"
        varies = world and world_projection not in EQUATOR_SPANS_WIDTH
        where = "at the equator" if world else "along the meridians"
        denominator = _round_scale(km_per_cm * 100_000)
        numeral = roman(plate["number"])
        if varies:
            note = "scale varies across this projection"
        else:
            note = f"1 : {denominator:,} · 1 cm to {km_per_cm:,.0f} km {where}"
        rows.append({"section": "scale", "id": f"scale:{plate['file']}",
                     "label": f"{numeral}  {plate['title']}", "plates": [plate["number"]],
                     "note": note, "chips": [],
                     "scale": {"plate": numeral, "file": plate["file"],
                               "km_per_cm": round(km_per_cm, 2),
                               "denominator": None if varies else denominator,
                               "basis": None if varies else where}})
    return rows


# --------------------------------------------------------------------------
# Swatches
# --------------------------------------------------------------------------

def chip_image(chips: Sequence[Mapping[str, Any]], *, seed: int = 0,
               variants: int = 6, palette: str = "atlas"):
    """One swatch as an RGBA picture, the plates' marks on the plates' paper."""
    from PIL import Image, ImageDraw

    width = int(round(CHIP_W_IN * CHIP_DPI))
    height = int(round(CHIP_H_IN * CHIP_DPI))
    pictures = []
    for chip in chips:
        image = Image.new("RGBA", (width, height), (*PLATE_PAPER, 255))
        draw = ImageDraw.Draw(image, "RGBA")
        _draw_chip(image, draw, chip, width, height, seed, variants, palette)
        pictures.append(image)
    return pictures


def _dashes(draw, points, fill, width, dash, gap):
    (x0, y0), (x1, y1) = points
    length = math.hypot(x1 - x0, y1 - y0)
    position = 0.0
    while position < length:
        end = min(length, position + dash)
        a, b = position / length, end / length
        draw.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a),
                   (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)], fill=fill, width=width)
        position = end + gap


def _draw_chip(image, draw, chip, width, height, seed, variants, palette):
    from . import atlas

    kind = chip.get("type")
    mid = height / 2
    span = [(width * 0.08, mid), (width * 0.92, mid)]
    unit = height / 6.0                    # about one plate symbol's height
    paint, _fallback, deep, middle, shallow = atlas.PALETTES.get(palette, atlas.PALETTES["atlas"])
    if chip.get("under"):
        draw.rectangle([0, 0, width, height], fill=(*chip["under"], 255))
    if kind == "fill" and chip.get("under"):
        # A veil over ground: the ground shows at the left, as the veil's
        # edge does on a plate, so the swatch is not a blank chip.
        draw.rectangle([width * 0.35, 0, width, height], fill=(*chip["color"], 240))
    elif kind == "fill":
        draw.rectangle([0, 0, width, height], fill=(*chip["color"], 255))
    elif kind == "ground":
        draw.rectangle([0, 0, width, height],
                       fill=(*paint.get(chip["biome"], _fallback), 255))
    elif kind == "sea":
        stops = (shallow, middle, deep)
        for x in range(width):
            t = x / max(1, width - 1) * 2
            low = stops[min(1, int(t))]
            high = stops[min(2, int(t) + 1)]
            f = t - int(t) if t < 2 else 1.0
            colour = tuple(int(low[k] + (high[k] - low[k]) * f) for k in range(3))
            draw.line([(x, 0), (x, height)], fill=(*colour, 255))
    elif kind == "lake":
        draw.rectangle([0, 0, width, height], fill=(*paint.get("Temperate grassland", _fallback), 255))
        draw.ellipse([width * 0.15, height * 0.18, width * 0.85, height * 0.82],
                     fill=(132, 174, 192, 255), outline=(58, 104, 134, 255),
                     width=max(1, int(unit * 0.25)))
    elif kind == "river":
        draw.line(span, fill=atlas.RIVER_CASE, width=max(2, int(unit * 0.9)))
        draw.line(span, fill=atlas.RIVER_INK, width=max(1, int(unit * 0.55)))
    elif kind == "frontier":
        colour = (158, 62, 54)
        draw.rectangle([0, 0, width, mid], fill=(*colour, 40))
        _dashes(draw, span, (*colour, 205), max(2, int(unit * 0.5)), unit * 1.6, unit * 0.7)
    elif kind == "railway":
        from .route_kinds import pil_rail
        pil_rail(draw, span, chip.get("class") or "mainline", unit * 6.0)
    elif kind == "river_service":
        from .route_kinds import pil_river_service
        pil_river_service(draw, span, unit * 6.0, direction="both")
    elif kind == "wall":
        from .route_kinds import pil_wall
        pil_wall(draw, span, chip.get("class") or "great_wall", unit * 6.0)
    elif kind == "road" and (chip.get("class") or "spur") not in ("trunk", "spur", "track"):
        from .route_kinds import pil_road
        pil_road(draw, span, chip["class"], unit * 6.0,
                 lambda d, pts, fill, width, dash, gap: _dashes(d, pts, fill, width, dash, gap))
    elif kind == "road":
        cls = chip.get("class") or "spur"
        casing, fill = {"trunk": (0.20, 0.115), "spur": (0.14, 0.075),
                        "track": (0.09, 0.040)}.get(cls, (0.14, 0.075))
        scale = unit * 6.0
        draw.line(span, fill=(74, 56, 40, 220), width=max(2, int(scale * casing)))
        if cls == "track":
            _dashes(draw, span, (222, 204, 166, 210), max(1, int(scale * fill)),
                    scale * 0.22, scale * 0.16)
        else:
            draw.line(span, fill=(226, 208, 170, 235), width=max(2, int(scale * fill)))
    elif kind == "sea_lane":
        draw.rectangle([0, 0, width, height], fill=(*middle, 255))
        _dashes(draw, span, (196, 168, 96, 220), max(2, int(unit * 0.66)),
                unit * 3.3, unit * 2.1)
    elif kind == "leyline":
        draw.line(span, fill=(150, 120, 210, 160), width=max(2, int(unit * 0.6)))
        draw.line(span, fill=(220, 200, 255, 200), width=max(1, int(unit * 0.21)))
    elif kind == "graticule":
        ink = (*atlas.INK, 90)
        for x in (width * 0.33, width * 0.67):
            draw.line([(x, 0), (x, height)], fill=ink, width=2)
        draw.line([(0, mid), (width, mid)], fill=ink, width=2)
    elif kind == "dot":
        tier = int(chip.get("tier") or 2)
        r = unit * (0.62 if tier >= 3 else 0.42)
        cx, cy = width / 2, mid
        draw.ellipse([cx - r * 1.9, cy - r * 1.9, cx + r * 1.9, cy + r * 1.9],
                     fill=(250, 244, 226, 210))
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(58, 46, 34, 255))
        if tier >= 3:
            draw.ellipse([cx - r * 2.6, cy - r * 2.6, cx + r * 2.6, cy + r * 2.6],
                         outline=(58, 46, 34, 220), width=max(1, int(unit * 0.18)))
    elif kind == "sprite":
        library = atlas._library(seed, variants)
        sprite = library.get(chip["kind"], *tuple(chip.get("args") or ()),
                             size=int(height * 0.9), variant=0)
        if sprite is not None:
            fit = min((height * 0.88) / sprite.height, (width * 0.9) / sprite.width)
            if fit < 1.0:
                sprite = sprite.resize((max(1, int(sprite.width * fit)),
                                        max(1, int(sprite.height * fit))))
            image.alpha_composite(sprite, (int((width - sprite.width) / 2),
                                           int((height - sprite.height) / 2)))


# --------------------------------------------------------------------------
# Setting the legend in type
# --------------------------------------------------------------------------

def intro_text(facts: Mapping[str, Any], *, player: bool = False) -> str:
    if facts.get("source") != "measured":
        return ("This world keeps no record of what its plates were drawn from, "
                "so the legend gives each plate's projection and scale only.")
    text = ("What the marks on these plates mean, read from the plates themselves: "
            "a row is printed only for what the plates show, with the plates it "
            "appears on when it is not on all of them.")
    if player:
        text += " Only what the party has been shown is keyed."
    return text


def typeset(facts: Mapping[str, Any], page: str, faces: Mapping[str, Any], *,
            player: bool = False) -> Dict[str, Any]:
    """The legend set for one paper: blocks in columns, paged as needed."""
    from .pdf_atlas import _gazetteer_style, _measurer, _paginate, _wrap, _mm_to_inch

    style = _gazetteer_style(page)
    measure = _measurer(faces)
    size = style["size"] + 0.5
    note_size = round(size * 0.9, 2)
    line = size * 1.3 / 72.0
    note_line = note_size * 1.28 / 72.0
    text_x = CHIP_W_IN + 0.09
    blocks: List[Dict[str, Any]] = []
    section = None
    for row in facts.get("rows") or []:
        if row["section"] != section:
            section = row["section"]
            title = dict(SECTIONS)[section]
            blocks.append({"type": "head", "title": title, "height": 2.0 * line})
        chips = list(row.get("chips") or [])
        indent = (text_x + (len(chips) - 1) * (CHIP_W_IN + CHIP_GAP_IN)) if chips else 0.0
        room = (style["col_w"] - indent) * 72.0
        label = _wrap([(word, "body", size) for word in str(row["label"]).split()],
                      room, 0.0, measure)
        note = (_wrap([(word, "italic", note_size) for word in str(row["note"]).split()],
                      room, 0.0, measure) if row.get("note") else [])
        text_h = len(label) * line + len(note) * note_line
        height = max(text_h, CHIP_H_IN if chips else 0.0) + 0.07
        blocks.append({"type": "row", "row": row, "label": label, "note": note,
                       "indent": indent, "line": line, "note_line": note_line,
                       "height": height})
    if not blocks:
        return {"style": style, "pages": [], "intro": [], "blocks": []}
    intro_size = style["intro_size"]
    intro = _wrap([(word, "italic", intro_size)
                   for word in intro_text(facts, player=player).split()],
                  style["text_w"] * 72.0, 0.0, measure)
    intro_line = intro_size * 1.4 / 72.0
    heading_y = style["height"] * 0.92
    intro_top = heading_y - 0.42
    rule_y = intro_top - (len(intro) - 1) * intro_line - 0.16
    first_top = rule_y - 0.12
    later_top = style["running_top"]
    spans = _paginate(blocks, style["columns"], first_top - style["bottom"],
                      later_top - style["bottom"], line)
    pages = [{"columns": [blocks[start:end] for start, end in columns],
              "top": first_top if number == 0 else later_top}
             for number, columns in enumerate(spans)]
    return {"style": style, "pages": pages, "intro": intro, "blocks": blocks,
            "heading_y": heading_y, "intro_top": intro_top, "intro_line": intro_line,
            "rule_y": rule_y, "size": size, "note_size": note_size,
            "running_head_y": style["height"] - _mm_to_inch(14.0)}


def record(facts: Mapping[str, Any], layout: Mapping[str, Any], first_page: int) -> Dict[str, Any]:
    """What the plan says of the legend: the keyed rows, scales and projections."""
    rows = [row for row in facts.get("rows") or []
            if row["section"] not in ("projection", "scale")]
    return {
        "pages": len(layout.get("pages") or []),
        "first_page": first_page if layout.get("pages") else None,
        "source": facts.get("source"),
        "keyed": [row["id"] for row in rows],
        "sections": [key for key, _title in SECTIONS
                     if any(row["section"] == key for row in facts.get("rows") or [])],
        "scales": list(facts.get("scales") or []),
        "projections": list(facts.get("projections") or []),
    }


def draw_pages(pdf, page: str, faces: Mapping[str, Any], layout: Mapping[str, Any],
               first_number: int, world: str, edges: str, sheets, *,
               seed: int = 0, variants: int = 6, palette: str = "atlas") -> None:
    """Draw the set legend, one figure a page, numbered with the book."""
    from .pdf_atlas import _QUIET_INK, _RULE, _INK, MARGIN_MM, _mm_to_inch, _text_page
    from .glyph_fallback import matplotlib_face_for_text

    style = layout["style"]
    cache: Dict[int, Any] = {}

    def pictures(row):
        key = id(row)
        if key not in cache:
            cache[key] = [np.asarray(image) for image in chip_image(
                row["chips"], seed=seed, variants=variants, palette=palette)]
        return cache[key]

    for index, laid in enumerate(layout["pages"]):
        number = first_number + index

        def draw(figure, axes, width, height, laid=laid, index=index, number=number):
            box = axes.get_position()

            def put(x, y, text, face, size, color=_INK, ha="left", va="baseline"):
                axes.text(x / width, y / height, text, ha=ha, va=va,
                          fontproperties=matplotlib_face_for_text(
                              faces[face], text, italic=face == "italic"),
                          fontsize=size, color=color)

            def rule(x0, x1, y, weight=0.4):
                axes.plot([x0 / width, x1 / width], [y / height, y / height],
                          color=_RULE, linewidth=weight)

            side, text_w = style["side"], style["text_w"]
            if index == 0:
                axes.text(0.5, layout["heading_y"] / height, "Legend", ha="center",
                          va="center", fontproperties=faces["display"], fontsize=20,
                          color="#241c14")
                for row_number, runs in enumerate(layout["intro"]):
                    y = layout["intro_top"] - row_number * layout["intro_line"]
                    for text, face, size, x in runs:
                        put(side + x / 72.0, y, text, face, size, _QUIET_INK)
                rule(side, side + text_w, layout["rule_y"], 0.6)
            else:
                head_y = layout["running_head_y"]
                put(side, head_y, world, "display", 8.5, _QUIET_INK)
                put(side + text_w, head_y, "Legend", "display", 8.5, _QUIET_INK, ha="right")
                rule(side, side + text_w, head_y - _mm_to_inch(2.5), 0.6)

            for column, blocks in enumerate(laid["columns"]):
                left = side + column * (style["col_w"] + style["gutter"])
                right = left + style["col_w"]
                y = laid["top"]
                for block in blocks:
                    if block["type"] == "head":
                        base = y - 1.4 * block["height"] / 2.0
                        put(left, base, block["title"], "display", style["size"] + 1.5,
                            "#241c14")
                        rule(left, right, base - 0.05)
                    else:
                        row = block["row"]
                        top = y - 0.035
                        for chip_index, image in enumerate(pictures(row)):
                            x0 = left + chip_index * (CHIP_W_IN + CHIP_GAP_IN)
                            chip_axes = figure.add_axes([
                                box.x0 + x0 / width * box.width,
                                box.y0 + (top - CHIP_H_IN) / height * box.height,
                                CHIP_W_IN / width * box.width,
                                CHIP_H_IN / height * box.height])
                            chip_axes.imshow(image, interpolation="none", aspect="auto")
                            chip_axes.set_axis_off()
                        text_left = left + block["indent"]
                        base = top - block["line"] * 0.78
                        for runs in block["label"]:
                            for text, face, size, x in runs:
                                put(text_left + x / 72.0, base, text, face, size, _INK)
                            base -= block["line"]
                        # The note follows the label at its own, closer leading.
                        base += block["line"] - block["note_line"]
                        for runs in block["note"]:
                            for text, face, size, x in runs:
                                put(text_left + x / 72.0, base, text, face, size, _QUIET_INK)
                            base -= block["note_line"]
                    y -= block["height"]

            foot = (_mm_to_inch(MARGIN_MM) * 0.45) / height
            axes.text(0.5, foot, str(number), ha="center", va="top",
                      fontproperties=faces["body"], fontsize=8, color="#8a7355")

        _text_page(pdf, page, draw, edges, sheets, dpi=CHIP_DPI)

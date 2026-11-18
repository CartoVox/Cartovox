"""Map symbols: the vector library, and placement that holds at every zoom."""
import hashlib
import json
import re

import numpy as np
import pytest

from world import map_symbols, symbol_placement as sp
from world.biomes import BIOME_INDEX as B
from world.field_source import MemoryFieldSource, WorldFieldSource
from world.frames import GlobalFrame, LAEAFrame


def _arrays(h=120, w=240):
    """A world of every kind of ground: a high range, forests, taiga, a
    desert, marsh, farmland, an ice cap, a reef, a lake and open sea."""
    yy, xx = np.mgrid[:h, :w]
    elevation = (300 + 2600 * np.exp(-((xx - 70) ** 2 + (yy - 60) ** 2) / 120.0)
                 + 500 * np.sin(xx / 7.0) * np.cos(yy / 5.0)).astype(np.float32)
    elevation[:, 150:170] = -400.0           # an ocean strait
    elevation[(xx - 40) ** 2 + (yy - 90) ** 2 < 30] = -50.0
    land = elevation > 0
    lake = ((xx - 110) ** 2 + (yy - 40) ** 2 < 25) & land
    biome = np.full((h, w), B["temperate_forest"])
    biome[yy < 25] = B["taiga"]
    biome[yy < 8] = B["ice_cap"]
    biome[(xx > 175) & (xx < 215)] = B["hot_desert"]
    biome[(xx >= 215)] = B["temperate_grass"]
    biome[(xx > 95) & (xx < 125) & (yy > 70)] = B["marsh"]
    biome[~land] = B["ocean"]
    biome[(~land) & (xx >= 150) & (xx < 153)] = B["reef"]
    biome[lake] = B["lake"]
    canopy = np.where(np.isin(biome, [B["temperate_forest"], B["taiga"]]), 0.75, 0.05).astype(np.float32)
    farming = np.where(biome == B["temperate_grass"], 0.85, 0.2).astype(np.float32)
    return {"elevation": elevation, "land": land, "lake": lake, "salt_pan": np.zeros_like(land),
            "biome_id": biome, "canopy": canopy, "farming_potential": farming,
            "ice_thickness_m": np.where(biome == B["ice_cap"], 800.0, 0.0).astype(np.float32)}


@pytest.fixture(scope="module")
def fields():
    arrays = _arrays()
    h, w = arrays["elevation"].shape
    return sp.SymbolFields(MemoryFieldSource(arrays, GlobalFrame(w, h, 6371.0)), seed=11)


def _key(symbol):
    return (symbol["id"], symbol["x"], symbol["y"], symbol["s"], symbol["l"])


def _children(fields, level, x, y, depth):
    out = []
    for dy in range(2 ** depth):
        for dx in range(2 ** depth):
            out += sp.place_tile(fields, level + depth, x * 2 ** depth + dx, y * 2 ** depth + dy)
    return out


@pytest.mark.parametrize("level,x,y", [(1, 0, 0), (2, 1, 1), (3, 7, 3), (4, 5, 9)])
def test_a_symbol_keeps_its_place_two_levels_finer(fields, level, x, y):
    parent = sp.place_tile(fields, level, x, y)
    assert parent, "the tile should hold symbols"
    for depth in (1, 2):
        finer = _children(fields, level, x, y, depth)
        coarse = {_key(s) for s in finer if s["l"] <= level}
        # Every symbol present at level n is at n+1 and n+2, unchanged, and
        # no coarse symbol appears that was not there.
        assert coarse == {_key(s) for s in parent}
        added = [s for s in finer if s["l"] > level]
        assert added, "a finer level adds symbols"


def test_finer_levels_only_add_smaller_symbols(fields):
    symbols = _children(fields, 2, 1, 0, 2)
    largest = {}
    for symbol in symbols:
        largest[symbol["l"]] = max(largest.get(symbol["l"], 0.0), symbol["s"])
    levels = sorted(largest)
    assert len(levels) >= 3
    for coarse, fine in zip(levels, levels[1:]):
        assert largest[fine] < largest[coarse]


def test_placement_is_the_same_whichever_tile_asks_first(fields):
    arrays = _arrays()
    h, w = arrays["elevation"].shape
    fresh = sp.SymbolFields(MemoryFieldSource(arrays, GlobalFrame(w, h, 6371.0)), seed=11)
    sp.place_tile(fresh, 5, 3, 3)
    assert sp.place_tile(fresh, 2, 1, 1) == sp.place_tile(fields, 2, 1, 1)
    other = sp.SymbolFields(MemoryFieldSource(arrays, GlobalFrame(w, h, 6371.0)), seed=12)
    assert sp.place_tile(other, 2, 1, 1) != sp.place_tile(fields, 2, 1, 1)


def _footprint_cells(symbol, w, h):
    """The saved cells under a symbol and either side of them, as the
    coastline is drawn between cell centres."""
    radius = symbol["s"] * 0.5
    cx, cy = symbol["x"] * w, symbol["y"] * h
    rx, ry = radius * w, radius * w     # square cells: a frame-width share across and down
    cols = np.arange(int(np.floor(cx - rx - 0.5)), int(np.floor(cx + rx + 0.5)) + 1) % w
    rows = np.clip(np.arange(int(np.floor(cy - ry - 0.5)), int(np.floor(cy + ry + 0.5)) + 1), 0, h - 1)
    return rows, cols


def test_no_land_symbol_stands_on_water_or_across_a_coast(fields):
    arrays = _arrays()
    h, w = arrays["elevation"].shape
    water = ~arrays["land"] | arrays["lake"]
    seen = {"reef": 0, "land": 0}
    for level, columns in ((0, 2), (2, 8), (4, 32)):
        for x in range(columns):
            for y in range(columns // 2):
                for symbol in sp.place_tile(fields, level, x, y):
                    rows, cols = _footprint_cells(symbol, w, h)
                    under = water[np.ix_(rows, cols)]
                    if symbol["id"].startswith("reef."):
                        seen["reef"] += 1
                        assert under.all(), symbol
                    else:
                        seen["land"] += 1
                        assert not under.any(), symbol
    assert seen["land"] > 200 and seen["reef"] > 0


def test_a_river_keeps_its_corridor_clear_of_symbols():
    """A river running through a forest and over a range: no tree or
    mountain stands on its channel; a first-order creek may be crossed."""
    arrays = _arrays()
    h, w = arrays["elevation"].shape
    river = np.zeros((h, w), bool)
    river[30:100, 60] = True                 # down through the range and the forest
    creek = np.zeros((h, w), bool)
    creek[40:90, 100] = True
    arrays["is_river"] = river | creek
    arrays["stream_order"] = np.where(river, 3, np.where(creek, 1, 0))
    fields = sp.SymbolFields(MemoryFieldSource(arrays, GlobalFrame(w, h, 6371.0)), seed=11)
    near_river = near_creek = 0
    for level, columns in ((2, 8), (4, 32)):
        for x in range(columns):
            for y in range(columns // 2):
                for symbol in sp.place_tile(fields, level, x, y):
                    if symbol["id"].split(".")[0] in ("marsh", "reeds", "reef"):
                        continue
                    cx, cy = symbol["x"] * w, symbol["y"] * h
                    inner = max(symbol["s"] * 0.5 * w * sp.RIVER_CLEAR, 0.5)
                    if 30 <= cy < 100 and abs(cx - 60.5) <= inner:
                        near_river += 1
                    if 40 <= cy < 90 and abs(cx - 100.5) <= inner:
                        near_creek += 1
    assert near_river == 0
    assert near_creek > 0


def test_symbols_follow_the_ground(fields):
    kinds = set()
    for x in range(16):
        for y in range(8):
            kinds |= {s["id"].split(".")[0] for s in sp.place_tile(fields, 3, x, y)}
    for kind in ("mountain", "broadleaf", "taiga", "dunes", "marsh", "farmland", "glacier", "reef"):
        assert kind in kinds, kind


def test_placement_works_on_a_frame_that_does_not_wrap():
    arrays = _arrays(96, 96)
    frame = LAEAFrame(45.0, 10.0, 20.0, 96, 96, radius_km=6371.0)
    fields = sp.SymbolFields(MemoryFieldSource(arrays, frame), seed=3)
    assert sp.base_tiles(frame) == (1, 1)
    parent = sp.place_tile(fields, 1, 0, 1)
    finer = _children(fields, 1, 0, 1, 1)
    assert {_key(s) for s in finer if s["l"] <= 1} == {_key(s) for s in parent}
    for symbol in parent:
        assert 0.0 <= symbol["x"] < 1.0 and 0.0 <= symbol["y"] < 1.0
    with pytest.raises(ValueError):
        sp.place_tile(fields, 1, 2, 0)


PATH = re.compile(r"(?:[MLaZ][-0-9. ]*)+")


@pytest.mark.parametrize("name", sorted(map_symbols.SETS))
def test_every_symbol_is_vector_paths_in_levels_of_detail(name):
    library = map_symbols.library(name)
    symbols = library["symbols"]
    assert set(s["kind"] for s in symbols.values()) == set(map_symbols.KINDS)
    for symbol_id, drawing in symbols.items():
        lods = {layer["lod"] for layer in drawing["layers"]}
        assert 0 in lods and lods <= set(range(map_symbols.LODS)), symbol_id
        for layer in drawing["layers"]:
            assert PATH.fullmatch(layer["d"]), (symbol_id, layer["d"][:60])
            assert layer["role"] in library["paint"], (symbol_id, layer["role"])
            assert re.fullmatch(r"#[0-9a-f]{6}", library["paint"][layer["role"]])
            numbers = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", layer["d"])]
            assert all(abs(v) <= 1.0 for v in numbers), symbol_id
    # Every symbol placement can choose is in the library.
    for kind in map_symbols.KINDS:
        for variant in range(map_symbols.variants(kind)):
            for snow in range(map_symbols.SNOW_LEVELS):
                assert map_symbols.symbol_id(kind, variant, snow) in symbols
    assert json.dumps(library) == json.dumps(map_symbols.library(name))


def test_each_look_draws_with_its_set():
    assert map_symbols.set_for_style("illustrated") == "illustrated"
    assert map_symbols.set_for_style("natural") == "relief"
    assert map_symbols.set_for_style("parchment") == "relief"
    with pytest.raises(ValueError):
        map_symbols.library("watercolour")


def _save_world(root):
    root.mkdir()
    arrays = _arrays(48, 96)
    np.savez_compressed(root / "world_data.npz", **arrays)
    (root / "world_config.json").write_text(json.dumps({"width": 96, "height": 48, "seed": 5}))
    (root / "world_summary.json").write_text("{}")
    return root


def _hashes(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and ".map-tiles" not in p.parts}


def test_a_world_tile_is_kept_in_the_tile_cache_and_the_world_is_unchanged(tmp_path, monkeypatch):
    from studio_routes.map_symbols import get_map_symbols
    root = _save_world(tmp_path / "world")
    before = _hashes(root)
    library = get_map_symbols("w", str(root), {"kind": ["library"]}, {})
    body = library.body
    assert body["set"] == "relief" and body["library"]["symbols"]
    response = get_map_symbols("w", str(root), {"kind": ["tile"], "level": ["2"], "x": ["1"], "y": ["1"],
                                                "rev": [body["revision"]]}, {})
    path = tmp_path / "world" / ".map-tiles" / "symbols"
    kept = list(path.glob("*.json"))
    assert len(kept) == 1
    assert json.loads(kept[0].read_text())["symbols"]
    assert "immutable" in response.cache_control
    # A kept tile is read back, not placed again.
    monkeypatch.setattr(sp, "place_tile", lambda *a, **k: pytest.fail("placed twice"))
    get_map_symbols("w", str(root), {"kind": ["tile"], "level": ["2"], "x": ["1"], "y": ["1"]}, {})
    assert _hashes(root) == before
    stale = get_map_symbols("w", str(root), {"kind": ["tile"], "level": ["2"], "x": ["1"], "y": ["1"],
                                             "rev": ["old"]}, {})
    assert stale.status == 409
    for bad in ({"level": ["12"]}, {"level": ["1"], "x": ["9"]}, {"kind": ["other"]}):
        assert get_map_symbols("w", str(root), {"kind": ["tile"], **bad}, {}).status == 400


@pytest.mark.parametrize("edge,wraps", [("sea", False), ("wrap", True)])
def test_symbol_placement_on_a_square_sheet_obeys_its_footprint_and_edges(tmp_path, edge, wraps):
    root = tmp_path / "sheet"
    root.mkdir()
    arrays = _arrays(96, 96)
    inside = np.ones((96, 96), dtype=bool)
    inside[25:36, 32:44] = False
    np.savez(root / "world_data.npz", **arrays, flat_inside=inside)
    (root / "world_config.json").write_text(json.dumps({
        "world_shape": "flat", "flat_width_km": 4800, "flat_height_km": 4800,
        "flat_edge": edge, "seed": 11}))
    fields = sp.SymbolFields(WorldFieldSource(str(root)))
    assert sp.capability(str(root))["base_tiles"] == [1, 1]
    assert fields.wraps == fields.wraps_y == wraps
    # A footprint on the void cannot host either a reef or a land symbol.
    x, y = np.array([38.5 / 96]), np.array([30.5 / 96])
    for kind in ("water", "land"):
        assert not fields.clear(x, y, 0, 0, of=kind).item()
    mask = np.zeros((96, 96), dtype=bool)
    mask[-1, -1] = True
    corners = np.array([-1]), np.array([0])
    assert bool(fields._count(sp._summed(mask), *corners, *corners, off_frame=False).item()) == wraps
    tile = sp.place_tile(fields, 0, 0, 0)
    assert tile and len({_key(mark) for mark in tile}) == len(tile)
    assert all(inside[int(mark["y"] * 96), int(mark["x"] * 96)] for mark in tile)

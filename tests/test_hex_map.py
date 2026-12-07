"""The illustrated hex map: the hexcrawl's hexes painted as a picture."""

from __future__ import annotations

import hashlib
import io
import json
import math

import numpy as np
import pytest
from PIL import Image

from world import hex_map, hexcrawl

REGION = {"north": 40, "south": -20, "west": -20, "east": 80}


@pytest.fixture
def world(tmp_path):
    """A continent with a mountain spine, a wet south, a lake and a river."""
    height, width = 90, 180
    lat = 90.0 - (np.arange(height) + 0.5) * 2.0
    lon = -180.0 + (np.arange(width) + 0.5) * 2.0
    lon2, lat2 = np.meshgrid(lon, lat)
    land = (lon2 > 0) & (lon2 < 60) & (lat2 > -20) & (lat2 < 40)
    spine = land & (np.abs(lon2 - 50) < 3)
    elevation = np.where(land, 300.0, -3000.0)
    elevation = np.where(spine, 4200.0, elevation)
    biome = np.where(land, 12, 0)                                   # temperate forest
    biome = np.where(land & (lat2 < 0), 23, biome)                  # swamp forest in the south
    biome = np.where(land & (lat2 > 20) & (lon2 < 20), 16, biome)   # desert in the north-west
    lake = land & (np.abs(lat2 - 30) < 3) & (np.abs(lon2 - 30) < 3)
    biome = np.where(lake, 3, biome)
    river_row = (np.abs(lat2 - 11) < 1.0)
    river = land & river_row & (lon2 < 49)
    realm = np.where(land, np.where(lon2 < 30, 0, 1), -1)
    np.savez(tmp_path / "world_data.npz", elevation=elevation, land=land, biome_id=biome, is_river=river,
             lake=lake, realm=realm, canopy=np.where(land, 0.8, 0.0),
             farming_potential=np.where(land, 0.5, 0.0))
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0, "seed": 4242}))
    (tmp_path / "world_summary.json").write_text(json.dumps({"world_name": "Testland", "names": {
        "world": "Testland", "realms": {"C1": "Westmark", "C2": "Eastmark"}, "cities": {"C1": "Hightown"}},
        "cradles": [{"lat": 11.0, "lon": 21.0, "row": 39, "col": 100, "realm_id": 0}]}))
    # The river runs east to west along 11° N and reaches the sea west of 0°.
    rows = np.full(27, 39)
    cols = np.arange(114, 87, -1)
    cells = (rows * width + cols).tolist()
    reaches = [{"id": 0, "cells": cells[:12], "downstream_reach": 1, "mean_discharge_m3s": 300.0},
               {"id": 1, "cells": cells[11:], "downstream_reach": -1, "mean_discharge_m3s": 900.0}]
    (tmp_path / "hydrology_graph.json").write_text(json.dumps({"river_reaches": reaches}))
    return tmp_path


def test_biomes_fold_onto_hex_terrains_and_relief_decides_hills_and_mountains():
    assert hex_map.terrain_of("temperate_forest", 1.0, 400, 100) == "forest"
    assert hex_map.terrain_of("tropical_rain", 1.0, 400, 100) == "jungle"
    assert hex_map.terrain_of("taiga", 1.0, 400, 100) == "taiga"
    assert hex_map.terrain_of("temperate_grass", 1.0, 400, 100) == "grassland"
    assert hex_map.terrain_of("bog", 1.0, 400, 100) == "marsh"
    assert hex_map.terrain_of("mangrove", 1.0, 400, 100) == "swamp"
    assert hex_map.terrain_of("hot_desert", 1.0, 400, 100) == "desert"
    assert hex_map.terrain_of("ice_cap", 1.0, 400, 100) == "snow"
    # Relief: mountains where the ground is high and rough, hills where it
    # is merely rough, badlands where rough ground is dry.
    assert hex_map.terrain_of("temperate_forest", 1.0, 3000, 1200) == "mountains"
    assert hex_map.terrain_of("temperate_forest", 1.0, 800, 500) == "hills"
    assert hex_map.terrain_of("semi_arid", 1.0, 800, 500) == "badlands"
    assert hex_map.terrain_of("temperate_grass", 1.0, 3600, 0) == "mountains"
    assert hex_map.terrain_of("alpine", 1.0, 1500, 100) == "mountains"
    # Ice and wetlands keep their ground however high or rough.
    assert hex_map.terrain_of("ice_cap", 1.0, 4200, 1500) == "snow"
    assert hex_map.terrain_of("swamp", 1.0, 1500, 600) == "swamp"
    # Water: the sea, and a lake that fills most of its hex.
    assert hex_map.terrain_of("ocean", 0.1, -3000, 0) == "sea"
    assert hex_map.terrain_of("lake", 0.2, 100, 0) == "lake"
    assert hex_map.terrain_of("lake", 0.9, 100, 0) == "lake"
    assert set(hex_map.BIOME_TERRAIN.values()) <= set(hex_map.TERRAINS)
    from world.biomes import BIOMES
    # Authors' own biome slots read through the built-in biome they stand for.
    assert {key for key, _name, _rgb in BIOMES if not key.startswith("custom_")} <= set(hex_map.BIOME_TERRAIN)


def test_the_reading_names_every_hex_from_the_hexcrawl(world):
    read = hex_map.Reading(str(world), 400, REGION)
    kinds = {cell["kind"] for cell in read.sheet["hexes"]}
    assert {"sea", "forest", "mountains", "swamp"} <= kinds
    # Rings of sea grow outward from the coast.
    sea = read.sea_ring[~read.land & read.present]
    assert sea.min() == 1 and sea.max() >= 2
    # Good ground round the town is farmed; the town has its hex.
    assert any(place["kind"] == "capital" and place["name"] == "Hightown" for place in read.places.values())
    assert any(cell["kind"] == "farmland" for cell in read.sheet["hexes"])


def test_rivers_run_hex_to_hex_without_a_gap(world):
    for size in (150, 300, 400):
        read = hex_map.Reading(str(world), size, REGION)
        rivers = read.rivers()
        assert rivers, size
        for river in rivers:
            hexes = river["hexes"]
            assert len(hexes) >= hex_map.MIN_RIVER_HEXES
            for a, b in zip(hexes, hexes[1:]):
                assert hex_map.hex_distance(a, b) == 1, (size, a, b)
            # Water only at the ends: a lake it leaves, the sea or lake it
            # ends on. A river never runs on across the sea.
            assert all(read.land[row, column] for column, row in hexes[1:-1])
            assert read.terrain_at(hexes[0]) != "sea"
        trunk = rivers[0]
        # The mouth is on the sea to the west, and the river widens down to it.
        assert not read.land[trunk["hexes"][-1][1], trunk["hexes"][-1][0]]
        assert trunk["flow"][-2] >= trunk["flow"][0]


def test_every_landmass_keeps_its_largest_river(world):
    """A world's largest rivers once used up the share of every other
    landmass, so an island whose river the map draws had none on the hex map."""
    height, width = 90, 180
    with np.load(world / "world_data.npz") as saved:
        data = {key: np.asarray(saved[key]) for key in saved.files}
    lat = 90.0 - (np.arange(height) + 0.5) * 2.0
    lon = -180.0 + (np.arange(width) + 0.5) * 2.0
    lon2, lat2 = np.meshgrid(lon, lat)
    island = (lon2 > 66) & (lon2 < 78) & (lat2 > 16) & (lat2 < 32)
    data["land"] = data["land"] | island
    data["elevation"] = np.where(island, 200.0, data["elevation"])
    data["biome_id"] = np.where(island, 12, data["biome_id"])
    np.savez(world / "world_data.npz", **data)
    graph = json.loads((world / "hydrology_graph.json").read_text())
    reaches = graph["river_reaches"]
    # Five large rivers across the continent, west to the sea ...
    for index, row in enumerate((27, 32, 42, 45, 48)):
        cells = (row * width + np.arange(114, 88, -1)).tolist()
        reaches.append({"id": 10 + index, "cells": cells, "downstream_reach": -1,
                        "mean_discharge_m3s": 500.0 + 50 * index})
    # ... and a small one across the island, west to the sea.
    reaches.append({"id": 20, "cells": (33 * width + np.arange(128, 121, -1)).tolist(),
                    "downstream_reach": -1, "mean_discharge_m3s": 5.0})
    (world / "hydrology_graph.json").write_text(json.dumps(graph))
    read = hex_map.Reading(str(world), 400, REGION)
    landmass, sizes = read._landmasses()
    assert len(sizes) == 2
    small = min(sizes, key=sizes.get)
    rivers = read.rivers()
    assert any(landmass.get(key) == small for river in rivers for key in river["hexes"])
    # The continent still has its share, not more.
    large = max(sizes, key=sizes.get)
    on_large = {key for river in rivers for key in river["hexes"] if landmass.get(key) == large}
    assert len(on_large) <= int(sizes[large] * hex_map.RIVER_SHARE) + 30
    # One share for the whole sheet, as before, left the island dry.
    read._landmasses = lambda: ({key: 0 for key in landmass}, {0: sum(sizes.values())})
    read._rivers = None  # Recompute after replacing the selection's landmass input.
    assert not any(landmass.get(key) == small for river in read.rivers() for key in river["hexes"])


def test_hex_lines_step_between_neighbours():
    for a, b in (((0, 0), (5, 3)), ((4, 7), (1, 1)), ((3, 3), (3, 3)), ((2, 1), (9, 1))):
        line = hex_map.hex_line(a, b)
        assert line[0] == a and line[-1] == b
        assert all(hex_map.hex_distance(p, q) == 1 for p, q in zip(line, line[1:]))
    for column, row in ((3, 4), (3, 5)):
        assert all(hex_map.hex_distance((column, row), (c, r)) == 1 for _d, c, r in hex_map.neighbours(column, row))


def test_the_picture_is_the_planned_size_with_the_grid_in_its_metadata(world):
    data, meta = hex_map.png(str(world), 400, REGION, long_side=2048)
    image = Image.open(io.BytesIO(data))
    sheet = hexcrawl.plan(6371.0, 400, REGION)
    shape = hex_map.pixel_plan(sheet["columns"], sheet["rows"], 2048)
    assert image.size == (shape["width"], shape["height"]) == (meta["width_px"], meta["height_px"])
    assert max(image.size) <= 2048 and meta["hex_width_px"] == shape["hex_px"] >= hex_map.MIN_HEX_PX
    stored = json.loads(image.text["cartovox:hexmap"])
    assert stored["hex_width_px"] == int(image.text["cartovox:hex_width_px"]) == meta["hex_width_px"]
    assert stored["orientation"] == "pointy-top" and stored["size_km"] == 400.0


def test_a_picture_that_cannot_be_painted_is_refused():
    assert not hex_map.pixel_plan(400, 300, 2048)["ok"]          # hexes of 5 px
    assert "px across" in hex_map.pixel_plan(400, 300, 2048)["reason"]
    square = hex_map.pixel_plan(150, 170, 16384)
    assert not square["ok"] and "million pixels" in square["reason"]
    assert hex_map.pixel_plan(150, 170, 12288)["ok"]
    with pytest.raises(ValueError):
        hex_map.pixel_plan(10, 10, 5000)


def test_the_same_world_paints_the_same_picture(world, tmp_path):
    first, _ = hex_map.png(str(world), 400, REGION, long_side=2048, stamp_style="painted")
    again, _ = hex_map.png(str(world), 400, REGION, long_side=2048, stamp_style="painted")
    assert hashlib.sha256(first).hexdigest() == hashlib.sha256(again).hexdigest()
    config = json.loads((world / "world_config.json").read_text())
    (world / "world_config.json").write_text(json.dumps({**config, "seed": 4243}))
    other, _ = hex_map.png(str(world), 400, REGION, long_side=2048, stamp_style="painted")
    assert np.asarray(Image.open(io.BytesIO(other))).tobytes() != np.asarray(Image.open(io.BytesIO(first))).tobytes()


def test_the_picture_follows_the_map_look_and_the_stamp_style(world):
    plan = {"map_style": "illustrated", "appearance": {}}
    native = hex_map.colours(plan)
    assert native["forest"] == hex_map.PALETTE["forest"]
    paper = hex_map.colours({"map_style": "paper", "appearance": {}})
    assert paper["forest"] != native["forest"] and paper["rings"] != native["rings"]
    looks = {}
    for style in ("illustrated", "paper"):
        image, meta = hex_map.render(str(world), 400, REGION, long_side=2048, map_style=style)
        looks[style] = np.asarray(image)
        assert meta["map_look"] == style
    assert (looks["illustrated"] != looks["paper"]).mean() > 0.3
    # The world's saved look is the default.
    (world / "presentation.json").write_text(json.dumps({"map_style": "paper"}))
    saved, _ = hex_map.render(str(world), 400, REGION, long_side=2048)
    assert np.array_equal(np.asarray(saved), looks["paper"])
    drawn, _ = hex_map.render(str(world), 400, REGION, long_side=2048, stamp_style="drawn")
    painted, meta = hex_map.render(str(world), 400, REGION, long_side=2048, stamp_style="painted")
    assert meta["stamp_style"] == "painted" and not np.array_equal(np.asarray(drawn), np.asarray(painted))
    with pytest.raises(ValueError):
        hex_map.render(str(world), 400, REGION, long_side=2048, stamp_style="glitter")


def test_the_route_serves_the_picture_and_leaves_the_sheet_alone(world):
    from studio_routes.parsers import BinaryResponse, FileResponse, JsonResponse
    from studio_routes.world_exports import dispatch_world_export_route
    folder = world / "world_hex"
    folder.mkdir()
    for name in ("world_data.npz", "world_config.json", "world_summary.json", "hydrology_graph.json"):
        (folder / name).write_bytes((world / name).read_bytes())
    before = {name: (folder / name).read_bytes() for name in ("world_data.npz", "world_summary.json")}
    bounds = {key: [str(value)] for key, value in REGION.items()}
    sheet = dispatch_world_export_route("/api/worlds/world_hex/export/hexcrawl",
                                        query={"size_km": ["400"], **bounds}, worlds_root=str(world))
    assert isinstance(sheet, FileResponse) and sheet.content_type == "application/zip"
    picture = dispatch_world_export_route(
        "/api/worlds/world_hex/export/hexcrawl",
        query={"size_km": ["400"], "format": ["png"], "px": ["2048"], "stamps": ["painted"], "borders": ["1"],
               **bounds}, worlds_root=str(world))
    assert isinstance(picture, FileResponse) and picture.download_name == "world_hex_hexmap_400km.png"
    with Image.open(picture.path) as image:
        assert max(image.size) <= 2048 and json.loads(image.text["cartovox:hexmap"])["stamp_style"] == "painted"
    preview = dispatch_world_export_route(
        "/api/worlds/world_hex/export/hexcrawl",
        query={"size_km": ["400"], "format": ["png"], "preview": ["1"], **bounds}, worlds_root=str(world))
    assert isinstance(preview, BinaryResponse) and preview.content_type == "image/png"
    assert max(Image.open(io.BytesIO(preview.body)).size) <= hex_map.PREVIEW_LONG_SIDE
    refused = dispatch_world_export_route(
        "/api/worlds/world_hex/export/hexcrawl",
        query={"size_km": ["60"], "format": ["png"], "px": ["2048"]}, worlds_root=str(world))
    assert isinstance(refused, JsonResponse) and refused.status == 400
    assert {name: (folder / name).read_bytes() for name in before} == before



def test_running_out_of_memory_is_explained_not_a_crash(world, monkeypatch):
    from studio_routes.parsers import JsonResponse
    from studio_routes.world_exports import dispatch_world_export_route
    folder = world / "world_hex_oom"
    folder.mkdir()
    for name in ("world_data.npz", "world_config.json", "world_summary.json", "hydrology_graph.json"):
        (folder / name).write_bytes((world / name).read_bytes())

    def out_of_memory(*args, **kwargs):
        raise MemoryError

    monkeypatch.setattr(hex_map, "png", out_of_memory)
    monkeypatch.setattr(hex_map, "write_png", out_of_memory)
    bounds = {key: [str(value)] for key, value in REGION.items()}
    for extra in ({"preview": ["1"]}, {"px": ["2048"]}):
        answer = dispatch_world_export_route(
            "/api/worlds/world_hex_oom/export/hexcrawl",
            query={"size_km": ["400"], "format": ["png"], **extra, **bounds}, worlds_root=str(world))
        assert isinstance(answer, JsonResponse) and answer.status == 409
        assert "more memory" in answer.body["error"]
    assert not [name for name in (folder / "exports").iterdir() if name.suffix == ".tmp"]

def test_the_setup_sizes_the_picture_as_the_server_does():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    module = (Path(__file__).resolve().parents[1] / "web" / "map-exports.js").as_posix()
    cases = [(161, 118, 4096), (161, 118, 16384), (99, 91, 8192), (108, 116, 16384), (400, 300, 2048),
             (12, 9, 2048), (51, 26, 12288)]
    for (columns, rows, side), grid in [(case, grid) for case in cases for grid in ("pointy", "flat", "square")]:
        script = (f"const m=require({json.dumps(module)});"
                  f"process.stdout.write(JSON.stringify(m.hexMapPlan({columns},{rows},{side},24,'{grid}')))")
        browser = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        server = hex_map.pixel_plan(columns, rows, side, grid=grid)
        assert (browser["hex_px"], browser["width"], browser["height"], browser["ok"]) == \
            (server["hex_px"], server["width"], server["height"], server["ok"])
        assert browser["reason"] == server["reason"]


def test_a_hex_larger_than_the_ground_texture_is_painted_all_over(world):
    """Ground textures stop at 1024 px a side; a hex taller than that was
    cut past the texture's edge and came out mostly black."""
    region = {"north": 14, "south": 8, "west": 20, "east": 26}
    image, meta = hex_map.render(str(world), 400, region, long_side=4096, stamp_style="drawn",
                                 names=False, compass=False)
    assert meta["hex_width_px"] > 1100
    pixels = np.asarray(image.convert("RGB")).astype(int)
    assert int((pixels.sum(axis=2) < 15).sum()) == 0


def test_the_texture_cover_repeats_only_when_it_must():
    rng = np.random.default_rng(1)
    tile = Image.fromarray(rng.integers(0, 255, (64, 64, 3), dtype=np.uint8), "RGB")
    assert hex_map._cover(tile, 60, 64) is tile
    big = hex_map._cover(tile, 150, 200)
    assert big.width >= 150 + 32 and big.height >= 200 + 32
    ground = np.asarray(big)
    assert np.array_equal(ground[:64, :64], np.asarray(tile))
    # Mirrored, so the repeat has no seam: the row past the edge repeats it.
    assert np.array_equal(ground[64], ground[63])


# ---------------------------------------------------------------------------
# Child maps, refined rivers and pins (Delta V9 tester round)
# ---------------------------------------------------------------------------

FACTOR = 4
#: The refinement's window over REGION: world rows 25-55 and columns 80-130
#: of the fixture's 2-degree grid, refined four times.
WINDOW = {"row0": 25, "row1": 55, "col0": 80, "col1": 130, "factor": FACTOR, "dlat": 2.0, "dlon": 2.0}


def _fine_lat_lon(rows, cols):
    return (90.0 - (WINDOW["row0"] + (np.asarray(rows) + 0.5) / FACTOR) * WINDOW["dlat"],
            -180.0 + (WINDOW["col0"] + (np.asarray(cols) + 0.5) / FACTOR) * WINDOW["dlon"])


def _refinement(brooks=False):
    """A refined child map's arrays: a trunk river west along 25° N (the
    world's own river is at 11° N), a tributary from the north, and, with
    ``brooks``, a brook in every second fine cell of the land."""
    height, width = (WINDOW["row1"] - WINDOW["row0"]) * FACTOR, (WINDOW["col1"] - WINDOW["col0"]) * FACTOR
    rows, cols = np.mgrid[0:height, 0:width]
    lat, lon = _fine_lat_lon(rows, cols)
    land = (lon > 0) & (lon < 60) & (lat > -20) & (lat < 40)
    river = np.zeros((height, width), bool)
    receiver = np.full((height, width), -1, np.int64)
    drainage = np.full((height, width), 5.0)
    trunk_row = 29                                              # 25.25° N
    for col in range(150, 0, -1):                               # 55° E down to the sea west of 0°
        river[trunk_row, col] = land[trunk_row, col]
        receiver[trunk_row, col] = trunk_row * width + col - 1
        drainage[trunk_row, col] = 2000.0 + (150 - col) * 400.0
    for row in range(4, trunk_row):                             # a tributary down 40° E
        river[row, 120] = True
        receiver[row, 120] = (row + 1) * width + 120
        drainage[row, 120] = 100.0 + row * 50.0
    drainage[trunk_row, :121] += drainage[trunk_row - 1, 120]
    if brooks:
        # A brook in every second fine cell of the land, each three cells
        # long, as a refinement's dense network has them.
        for row in range(0, height - 3, 2):
            for col in range(0, width, 2):
                if land[row:row + 3, col].all() and not river[row:row + 3, col].any() \
                        and not river[row + 3, col]:
                    for step in range(3):
                        river[row + step, col] = True
                        receiver[row + step, col] = (row + step + 1) * width + col
                        drainage[row + step, col] = 20.0 + step + (row * width + col) % 7 * 0.1
    # Its own ground, finer than the world's: the world's 6-degree square
    # lake is a round one 2 degrees across the middle; a round meadow lies
    # in the world's southern swamp; the spine is a narrow ridge.
    lake = land & ((lat - 30.0) ** 2 + (lon - 30.0) ** 2 < 2.0 ** 2)
    meadow = land & ((lat + 10.0) ** 2 + (lon - 40.0) ** 2 < 4.0 ** 2)
    elevation = np.where(land, 300.0, -3000.0)
    elevation = np.where(land & (np.abs(lon - 50.25) < 0.5), 4200.0, elevation)
    biome = np.where(land, 12, 0)
    biome = np.where(meadow, 14, biome)
    biome = np.where(lake, 3, biome)
    realm = np.where(land, np.where(lon < 30, 0, 1), -1)
    return {"window": dict(WINDOW), "factor": FACTOR, "land": land, "river_drawn": river,
            "is_river": river, "receiver": receiver.astype(np.int64), "drainage_km2": drainage,
            "discharge_m3s": (drainage * 0.01).astype(np.float32), "elevation": elevation,
            "biome_id": biome, "lake": lake, "realm": realm, "canopy": np.where(land, 0.8, 0.0),
            "sea_level": 0.0}


def _child(monkeypatch, project, arrays=None, others=()):
    projects = {row["id"]: row for row in (project, *others)}
    monkeypatch.setattr(hex_map, "child_map", lambda _world, project_id: (projects[project_id], projects, arrays))


def test_a_refined_child_map_draws_its_own_rivers_not_the_worlds(world, monkeypatch):
    project = {"id": "north", "title": "North shore", "pins": [], "refinement": {"settlements": {}}}
    _child(monkeypatch, project, _refinement())
    for size in (150, 300):
        world_read = hex_map.Reading(str(world), size, REGION)
        read = hex_map.Reading(str(world), size, REGION, project_id="north")
        assert read.refined is not None
        rivers = read.rivers()
        assert rivers and len(rivers) <= 2
        for river in rivers:
            for a, b in zip(river["hexes"], river["hexes"][1:]):
                assert hex_map.hex_distance(a, b) == 1, (size, a, b)
            # It runs where the refinement's channels run: along 25° N, or
            # down 40° E to join it.
            for key in river["hexes"]:
                cell = read.sheet["hexes"][read.index[key]]
                assert abs(cell["latitude"] - 25.25) <= size / 111.2 or abs(cell["longitude"] - 40.25) <= size / 111.2
        trunk = rivers[0]
        # The first drawn runs on down to the sea in the west, widening.
        assert not read.land[trunk["hexes"][-1][1], trunk["hexes"][-1][0]]
        assert read.sheet["hexes"][read.index[trunk["hexes"][-1]]]["longitude"] < 2
        assert trunk["flow"][-2] >= trunk["flow"][0]
        # The world's own river at 11° N is not this map's.
        world_rows = {key[1] for river in world_read.rivers() for key in river["hexes"]}
        assert world_rows and not world_rows & {key[1] for river in rivers for key in river["hexes"]}
    # Painted and labelled as the child map's.
    image, meta = hex_map.render(str(world), 300, REGION, long_side=2048, project_id="north")
    assert meta["child_map"] == "North shore" and meta["rivers_from"] == "refined child map"


def test_a_dense_refined_network_keeps_its_largest_channels(world, monkeypatch):
    project = {"id": "north", "title": "North shore", "pins": [], "refinement": {"settlements": {}}}
    _child(monkeypatch, project, _refinement(brooks=True))
    read = hex_map.Reading(str(world), 150, REGION, project_id="north")
    land = int((read.land & read.present).sum())
    segments = read._refined_segments()
    kept = {path[0] for path, _q in segments}
    assert len(kept) == max(4, int(land * hex_map.FINE_RIVER_SHARE))
    # The trunk and its tributary are kept whole; brooks are what gave way.
    arrays = read.refined
    rows, cols = np.nonzero(arrays["river_drawn"] & (arrays["drainage_km2"] >= 100.0))
    lat, lon = _fine_lat_lon(rows, cols)
    trunk_hexes = {key for key in zip(*(v.tolist() for v in read.hex_of(lat, lon))) if read.inside(*key)}
    assert trunk_hexes and trunk_hexes <= kept
    rivers = read.rivers()
    drawn = sum(len(river["hexes"]) for river in rivers)
    assert drawn < land * 0.5
    # A child map without a fresh refinement reads the world's rivers, as its map does.
    _child(monkeypatch, project, None)
    plain = hex_map.Reading(str(world), 150, REGION, project_id="north")
    assert plain.rivers() == hex_map.Reading(str(world), 150, REGION).rivers()
    _image, meta = hex_map.render(str(world), 300, REGION, long_side=2048, project_id="north")
    assert meta["rivers_from"] == "world river graph"


def test_a_town_on_a_refined_child_map_stands_where_the_refinement_put_it(world, monkeypatch):
    from world.gazetteer import build_gazetteer_index
    capital = next(entry for entry in build_gazetteer_index(str(world))["entries"] if entry.get("kind") == "cities")
    key = capital["id"].split(":", 1)[-1]
    before = hex_map.Reading(str(world), 150, REGION)
    old = next(hex_key for hex_key, place in before.places.items() if place["name"] == capital["name"])
    project = {"id": "north", "title": "North shore", "pins": [],
               "refinement": {"settlements": {key: {"lat": capital["lat"] + 6.0, "lon": capital["lon"] + 6.0}}}}
    _child(monkeypatch, project, _refinement())
    read = hex_map.Reading(str(world), 150, REGION, project_id="north")
    new = next(hex_key for hex_key, place in read.places.items() if place["name"] == capital["name"])
    assert new != old and new == tuple(int(v) for v in read.hex_of(capital["lat"] + 6.0, capital["lon"] + 6.0))
    # The sheet (and so a VTT's hex notes) lists it in the hex it is drawn in.
    listed = [(cell["column"] - 1, cell["row"] - 1) for cell in read.sheet["hexes"]
              if capital["name"] in cell["settlements"]]
    assert listed == [new]


def _kinds(reading):
    return {(cell["column"] - 1, cell["row"] - 1): cell["kind"] for cell in reading.sheet["hexes"]}


def test_a_refined_child_maps_ground_and_lakes_are_its_refinements(world, monkeypatch):
    """A 6 km-hex map of a refined child map painted the world's cells:
    blocks of biome and rectangular lakes. Its hexes read the refinement's
    own cells (Delta V9: hex terrain and lakes from the refinement)."""
    project = {"id": "north", "title": "North shore", "pins": [], "refinement": {"settlements": {}}}
    _child(monkeypatch, project, _refinement())
    # Hexes a little smaller than the refinement's cells: each reads one.
    lakes = {"north": 34.0, "south": 26.0, "west": 26.0, "east": 34.0}
    world_read = hex_map.Reading(str(world), 50, lakes)
    read = hex_map.Reading(str(world), 50, lakes, project_id="north")

    def lake_hexes(reading):
        return [cell for cell in reading.sheet["hexes"] if cell["kind"] == "lake"]

    def off_middle(cell):
        return math.hypot(cell["latitude"] - 30.0, (cell["longitude"] - 30.0) * math.cos(math.radians(30.0)))

    # The world's lake is a square four degrees a side; the refinement's is
    # round, two degrees from its middle, and the hexes follow each.
    assert max(off_middle(cell) for cell in lake_hexes(world_read)) > 2.5
    refined_lakes = lake_hexes(read)
    assert refined_lakes and max(off_middle(cell) for cell in refined_lakes) < 2.3
    assert len(refined_lakes) < len(lake_hexes(world_read))
    # A lake is lake in the sheet, in the picture and in the notes alike.
    assert all(cell["lake"] and cell["terrain"] == "Lake" for cell in refined_lakes)
    assert not read.land[[c["row"] - 1 for c in refined_lakes], [c["column"] - 1 for c in refined_lakes]].any()

    # The refinement's meadow lies in the world's southern swamp; its forest
    # covers the world's north-western desert.
    world_kinds = _kinds(hex_map.Reading(str(world), 150, REGION))
    kinds = _kinds(hex_map.Reading(str(world), 150, REGION, project_id="north"))
    meadow = tuple(int(v) for v in hex_map.Reading(str(world), 150, REGION).hex_of(-10.0, 40.0))
    assert world_kinds[meadow] == "swamp" and kinds[meadow] == "grassland"
    assert "desert" in world_kinds.values() and "desert" not in kinds.values()
    # Its narrow ridge is a line of mountain hexes, not the world's broad spine.
    full = hex_map.Reading(str(world), 150, REGION, project_id="north")
    ridge = [cell["longitude"] for cell in full.sheet["hexes"] if cell["kind"] == "mountains"]
    world_ridge = [cell["longitude"] for cell in hex_map.Reading(str(world), 150, REGION).sheet["hexes"]
                   if cell["kind"] == "mountains"]
    assert ridge and max(abs(lon - 50.25) for lon in ridge) < 1.0
    assert max(abs(lon - 50.25) for lon in world_ridge) > 1.0
    assert len(ridge) < len(world_ridge)


def test_a_refined_child_maps_relief_is_measured_over_a_world_cell(world, monkeypatch):
    """The refinement keeps the valley floors and peaks a world cell
    averages away; its relief is read over a round window with the area of a
    world cell, so hills mean what they mean on the world's hex map."""
    project = {"id": "north", "title": "North shore", "pins": [], "refinement": {"settlements": {}}}
    _child(monkeypatch, project, _refinement())
    read = hex_map.Reading(str(world), 150, REGION, project_id="north")
    # Four refined cells to a world cell: a round window two cells each way.
    assert read._world_reach() == 2
    # One deep hollow in flat ground reaches about that far, round, not square.
    ground = np.full((21, 21), 500.0, dtype=np.float32)
    ground[10, 10] = 100.0
    rough = hex_map._reach_range(ground, 4) > 0
    assert rough[10, 6] and rough[10, 14] and rough[6, 10] and rough[14, 10]
    assert not rough[10, 5] and not rough[6, 6] and not rough[14, 14]
    assert rough[7, 7] and rough[13, 13]
    # The window stops at the edge of the refinement; it does not wrap.
    edge = np.full((21, 21), 500.0, dtype=np.float32)
    edge[10, 0] = 100.0
    assert not (hex_map._reach_range(edge, 4)[:, 15:] > 0).any()
    # Sea is not ground: a coast is not a cliff.
    coast = np.full((21, 21), 200.0, dtype=np.float32)
    coast[:, :10] = -3000.0
    assert hex_map._reach_range(coast, 4)[10, 12] == 0


def test_a_hex_smaller_than_a_refined_cell_reads_the_cell_under_its_middle(world):
    arrays = _refinement()
    sheet = hexcrawl.build(str(world), 10, {"north": -8.0, "south": -12.0, "west": 38.0, "east": 42.0},
                           refined=arrays)
    assert sheet["hexes"] and {cell["terrain"] for cell in sheet["hexes"]} == {"Temperate grassland"}
    # A window that crosses the date line counts its columns round the world.
    window = {"row0": 10, "row1": 20, "col0": 358, "col1": 364, "factor": 2, "dlat": 1.0, "dlon": 1.0}
    rows, cols = hexcrawl.fine_cells(window, (20, 12), [79.75, 79.75], [178.25, -179.25])
    assert rows.tolist() == [0, 0] and cols.tolist() == [0, 5]


def test_every_hex_output_of_a_refined_child_map_has_the_rivers_its_picture_draws(world, monkeypatch):
    """The illustrated hex map of a refined child map drew its refinement's
    rivers while the hexcrawl table and the VTT bundles' hex notes still
    described the world's (Delta V9). Every hex output of one child map now
    agrees: a river on the picture is in that hex's notes, and only there."""
    import csv
    import re
    import zipfile
    from world import vtt_maps
    project = {"id": "north", "title": "North shore", "pins": [], "refinement": {"settlements": {}}}
    arrays = _refinement(brooks=True)
    _child(monkeypatch, project, arrays)
    (world / "world.json").write_text(json.dumps({"id": "testland", "name": "Testland", "created_at": 1,
                                                  "active_revision": "r1", "project_status": "completed"}))
    size = 200
    # The picture's rivers, from a reading of its own.
    read = hex_map.Reading(str(world), size, REGION, project_id="north")
    number = {(cell["column"] - 1, cell["row"] - 1): cell["hex"] for cell in read.sheet["hexes"]}
    drawn = {number[key] for river in read.rivers() for key in river["hexes"]}
    # The refinement has brooks in far more hexes than a hex board can draw.
    rows, cols = np.nonzero(arrays["river_drawn"])
    lat, lon = _fine_lat_lon(rows, cols)
    brooks = {number[key] for key in zip(*(v.tolist() for v in read.hex_of(lat, lon))) if key in number}
    assert drawn and brooks - drawn

    def flagged(rows):
        return {row["hex"] for row in rows if row["river"] in (True, "True")}

    # Foundry and Atlas VTT hex notes.
    data, _meta = vtt_maps.build(str(world), "foundry", size, REGION, project_id="north",
                                 options=dict(long_side=4096, compass=False))
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        prefix = next(name for name in bundle.namelist() if name.endswith("/content.json"))
        journals = json.loads(bundle.read(prefix))["journals"]
    noted = {number for journal in journals if journal['key'].startswith('hex:')
             for number, section in re.findall(r'<h3>([^<]+)</h3>(.*?)(?=<h3>|$)',
                 journal['pages'][0]['text']['content'], flags=re.S)
             if '<dt>river</dt><dd>True</dd>' in section}
    assert noted == drawn
    # Universal VTT's hex table.
    data, _meta = vtt_maps.build(str(world), "dd2vtt", size, REGION, project_id="north",
                                 options=dict(long_side=4096, compass=False))
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        assert flagged(json.loads(bundle.read("hexes.json"))["hexes"]) == drawn
    # The hexcrawl sheet: its table, its JSON and its flat hex map.
    blob, sheet = hexcrawl.archive(str(world), size, REGION, project_id="north")
    with zipfile.ZipFile(io.BytesIO(blob)) as bundle:
        table = list(csv.DictReader(io.StringIO(bundle.read("hexes.csv").decode())))
        saved = json.loads(bundle.read("hexes.json"))
        drawing = bundle.read("hexmap.svg").decode()
        note = bundle.read("README.txt").decode()
    assert flagged(table) == flagged(saved["hexes"]) == drawn
    assert drawing.count('stroke="#2f6fa3"') == len(drawn)
    assert saved["child_map"] == "North shore" and saved["read_from"] == "refined child map"
    assert "working map's refinement" in note and "North shore" in note
    # Terrain and lakes agree with the picture too: the refinement's lake,
    # not the world's square one.
    kinds = {cell["hex"]: cell["kind"] for cell in read.sheet["hexes"]}
    assert {row["hex"] for row in table if row["terrain"] == "Lake"} == \
        {key for key, kind in kinds.items() if kind == "lake"}


def test_the_sheet_route_reads_a_child_map(world, monkeypatch):
    import zipfile
    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_exports import dispatch_world_export_route
    folder = world / "child_sheet"
    folder.mkdir()
    for name in ("world_data.npz", "world_config.json", "world_summary.json", "hydrology_graph.json"):
        (folder / name).write_bytes((world / name).read_bytes())
    query = {"size_km": ["300"], **{key: [str(value)] for key, value in REGION.items()}}

    def note(extra):
        answer = dispatch_world_export_route("/api/worlds/child_sheet/export/hexcrawl", query={**query, **extra},
                                             worlds_root=str(world))
        assert isinstance(answer, FileResponse), getattr(answer, "body", answer)
        with zipfile.ZipFile(answer.path) as bundle:
            return bundle.read("README.txt").decode()

    plain = note({})
    assert "Working map" not in plain and "read from the saved world" in plain
    project = {"id": "north", "title": "North shore", "pins": [], "refinement": {"settlements": {}}}
    _child(monkeypatch, project, _refinement())
    assert "North shore" in note({"project": ["north"]}) and "refinement" in note({"project": ["north"]})
    _child(monkeypatch, project, None)
    assert "It is not refined" in note({"project": ["north"]})
    monkeypatch.undo()
    gone = dispatch_world_export_route("/api/worlds/child_sheet/export/hexcrawl",
                                       query={**query, "project": ["gone"]}, worlds_root=str(world))
    assert isinstance(gone, JsonResponse) and gone.status == 400 and "working map" in gone.body["error"]


def test_an_unrefined_child_map_reads_the_worlds_ground_as_before(world, monkeypatch):
    project = {"id": "north", "title": "North shore", "pins": []}
    _child(monkeypatch, project, None)
    plain = hex_map.Reading(str(world), 150, REGION)
    child = hex_map.Reading(str(world), 150, REGION, project_id="north")
    assert child.sheet == plain.sheet
    image, _ = hex_map.render(str(world), 150, REGION, long_side=2048, reading=child)
    same, _ = hex_map.render(str(world), 150, REGION, long_side=2048, reading=plain)
    assert np.array_equal(np.asarray(image), np.asarray(same))


def _pinned(world):
    """The world map's pins: an author landmark and a hotspot, and a hotspot
    drawn on a child map only."""
    (world / "overrides.json").write_text(json.dumps({"custom_pois": [
        {"id": "p1", "name": "Old Watchtower", "lat": 20.0, "lon": 40.0}]}))
    target = {"kind": "article", "title": "Hightown", "path": "codex/_generated/cities/Hightown.md"}
    (world / "world_hotspots.json").write_text(json.dumps({"version": 1, "revision": 1, "pins": [
        {"id": "h1", "label": "Ferry", "lat": 0.0, "lon": 10.0, "target": target},
        {"id": "h2", "label": "Hidden cove", "lat": -10.0, "lon": 30.0, "target": target, "map": "north"}]}))


def test_pins_off_leave_the_picture_as_it_was(world):
    before, _ = hex_map.png(str(world), 300, REGION, long_side=2048)
    _pinned(world)
    unchanged, meta = hex_map.png(str(world), 300, REGION, long_side=2048, pins=False)
    assert hashlib.sha256(unchanged).hexdigest() == hashlib.sha256(before).hexdigest()
    assert "pins" not in meta and "child_map" not in meta
    pinned, meta = hex_map.png(str(world), 300, REGION, long_side=2048, pins=True)
    assert pinned != before
    assert {(pin["name"], pin["kind"]) for pin in meta["pins"] if pin["kind"] != "landmark"} == \
        {("Old Watchtower", "pin"), ("Ferry", "hotspot")}
    # The springs the map shows by Hightown are landmarks there too.
    assert any(pin["kind"] == "landmark" and "Hightown" in pin["name"] for pin in meta["pins"])
    stored = json.loads(Image.open(io.BytesIO(pinned)).text["cartovox:hexmap"])
    assert stored["pins"] == meta["pins"]


def test_pins_are_marked_in_their_own_hexes_and_named_on_request(world):
    _pinned(world)
    read = hex_map.Reading(str(world), 300, REGION)
    pins = read.pins()
    tower = next(pin for pin in pins if pin["name"] == "Old Watchtower")
    assert (tower["column"], tower["row"]) == tuple(int(v) for v in read.hex_of(20.0, 40.0))
    named, meta = hex_map.render(str(world), 300, REGION, long_side=2048, pins=True, reading=read)
    plain, _ = hex_map.render(str(world), 300, REGION, long_side=2048, pins=True, pin_names=False, reading=read)
    off, _ = hex_map.render(str(world), 300, REGION, long_side=2048, reading=read)
    named, plain, off = (np.asarray(image).astype(int) for image in (named, plain, off))
    # The marker sits on the pin's own place: the point of the pin is there.
    hex_w = meta["hex_width_px"]
    x0, y0 = meta["first_hex_centre_px"]
    x = x0 + (40.0 - read.west) * read.km_per_degree * read.squeeze / read.size_km * hex_w
    y = y0 + (read.north - 20.0) * read.km_per_degree / read.size_km * hex_w
    marker = np.abs(plain - off).sum(axis=2) > 30
    near = marker[int(y) - hex_w // 2:int(y) + 2, int(x) - hex_w // 4:int(x) + hex_w // 4]
    assert near.mean() > 0.05
    assert marker.sum() < near.size * 4
    # Its name is written above it, and inside the frame.
    lettering = np.abs(named - plain).sum(axis=2) > 30
    assert lettering[:int(y), :].sum() > 30
    preview, _ = hex_map.png(str(world), 300, REGION, preview=True, pins=True)
    assert max(Image.open(io.BytesIO(preview)).size) <= hex_map.PREVIEW_LONG_SIDE


def test_a_child_maps_pins_include_its_own_its_parents_and_its_hotspots(world, monkeypatch):
    _pinned(world)
    parent = {"id": "east", "title": "East", "pins": [
        {"id": "a", "title": "Narzenhaun", "lat": 5.0, "lon": 35.0, "colour": "#ffffff"}]}
    child = {"id": "north", "title": "North shore", "parent_project_id": "east", "pins": [
        {"id": "b", "title": "Ford", "lat": 15.0, "lon": 25.0, "colour": "#3366cc"},
        {"id": "c", "title": "Far away", "lat": 70.0, "lon": 150.0, "colour": "#3366cc"}]}
    _child(monkeypatch, child, None, others=(parent,))
    read = hex_map.Reading(str(world), 300, REGION, project_id="north")
    pins = {pin["name"]: pin for pin in read.pins() if pin["kind"] != "landmark"}
    assert set(pins) == {"Old Watchtower", "Ferry", "Hidden cove", "Narzenhaun", "Ford"}
    assert pins["Ford"]["colour"] == (0x33, 0x66, 0xcc) and pins["Hidden cove"]["kind"] == "hotspot"
    # The world map does not show a child map's own hotspot.
    assert "Hidden cove" not in {pin["name"] for pin in hex_map.Reading(str(world), 300, REGION).pins()}


def test_the_route_reads_a_child_map_and_its_pin_toggles(world, monkeypatch):
    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_exports import dispatch_world_export_route
    folder = world / "world_pins"
    folder.mkdir()
    for name in ("world_data.npz", "world_config.json", "world_summary.json", "hydrology_graph.json"):
        (folder / name).write_bytes((world / name).read_bytes())
    _pinned(folder)
    bounds = {key: [str(value)] for key, value in REGION.items()}
    query = {"size_km": ["300"], "format": ["png"], "px": ["2048"], **bounds}

    def stored(extra):
        answer = dispatch_world_export_route("/api/worlds/world_pins/export/hexcrawl",
                                             query={**query, **extra}, worlds_root=str(world))
        assert isinstance(answer, FileResponse), getattr(answer, "body", answer)
        with Image.open(answer.path) as image:
            return json.loads(image.text["cartovox:hexmap"])

    assert {pin["name"] for pin in stored({})["pins"] if pin["kind"] != "landmark"} == {"Old Watchtower", "Ferry"}
    assert "pins" not in stored({"pins": ["0"]})
    gone = dispatch_world_export_route("/api/worlds/world_pins/export/hexcrawl",
                                       query={**query, "project": ["gone"]}, worlds_root=str(world))
    assert isinstance(gone, JsonResponse) and gone.status == 400 and "working map" in gone.body["error"]
    project = {"id": "north", "title": "North shore", "pins": [], "refinement": {"settlements": {}}}
    _child(monkeypatch, project, _refinement())
    meta = stored({"project": ["north"]})
    assert meta["child_map"] == "North shore" and meta["rivers_from"] == "refined child map"


# ---------------------------------------------------------------------------
# A players' copy (Delta V9: pins respect player visibility)
# ---------------------------------------------------------------------------

def _secrets(world, monkeypatch):
    """Pins of every kind, some for players and some not, and a place of
    power: the GM's copy shows them all."""
    _pinned(world)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["places_of_power"] = [{"name": "Weeping Spire", "lat": 25.0, "lon": 15.0, "kind": "ley well"}]
    (world / "world_summary.json").write_text(json.dumps(summary))
    # The features file has the same place under its own name and id, as a
    # generated world's does; the lore layer (and a campaign) has both.
    (world / "world_features.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [15.0, 25.0]},
         "properties": {"id": "P1", "name": "The Shade of Eldra", "type": "place of power"}}]}))
    parent = {"id": "east", "title": "East", "pins": [
        {"id": "a", "title": "Dragon lair", "lat": 5.0, "lon": 35.0, "player_visible": False}]}
    child = {"id": "north", "title": "North shore", "parent_project_id": "east", "pins": [
        {"id": "b", "title": "Ford", "lat": 15.0, "lon": 25.0, "player_visible": True},
        {"id": "c", "title": "Smugglers' den", "lat": 12.0, "lon": 45.0, "player_visible": False},
        {"id": "d", "title": "Old pin", "lat": 18.0, "lon": 35.0}]}
    _child(monkeypatch, child, None, others=(parent,))


def _reveal(world, *ids):
    from world.campaign import save_campaigns
    save_campaigns(str(world), {"active_id": "c1", "campaigns": [
        {"id": "c1", "name": "The long road", "revealed_feature_ids": list(ids)}]})


def _named(reading):
    return {pin["name"] for pin in reading.pins() if pin["kind"] != "landmark"}


def test_a_players_copy_leaves_out_what_player_mode_keeps_from_players(world, monkeypatch):
    _secrets(world, monkeypatch)
    gm = hex_map.Reading(str(world), 300, REGION, project_id="north")
    assert _named(gm) == {"Old Watchtower", "Ferry", "Hidden cove", "Dragon lair", "Ford", "Smugglers' den",
                          "Old pin"}
    assert any(place["kind"] == "tower" for place in gm.places.values())
    # No campaign has revealed anything: hotspots never show, story pins
    # and places of power wait for a campaign, child-map pins marked GM only
    # (here or on the child map it was opened from) stay with the GM. Pins
    # that say nothing are for players, as a child map's pins always were.
    players = hex_map.Reading(str(world), 300, REGION, project_id="north", players=True)
    assert _named(players) == {"Ford", "Old pin"}
    assert not any(place["kind"] == "tower" for place in players.places.values())
    # The springs and volcanoes the map shows everyone stay.
    landmarks = {pin["name"] for pin in gm.pins() if pin["kind"] == "landmark"}
    assert landmarks and landmarks == {pin["name"] for pin in players.pins() if pin["kind"] == "landmark"}
    # The active campaign reveals the story pin and the place of power, by
    # the ids its reveal list gives them.
    _reveal(world, "p1", "power_1")
    revealed = hex_map.Reading(str(world), 300, REGION, project_id="north", players=True)
    assert _named(revealed) == {"Ford", "Old pin", "Old Watchtower"}
    assert any(place["name"] == "Weeping Spire" for place in revealed.places.values())
    # Revealed under the features file's id, the place of power shows too.
    _reveal(world, "P1")
    revealed = hex_map.Reading(str(world), 300, REGION, project_id="north", players=True)
    assert any(place["name"] == "Weeping Spire" for place in revealed.places.values())
    assert _named(revealed) == {"Ford", "Old pin"}
    from world.lore_map import build_lore_overlay
    ids = {feature["id"] for feature in build_lore_overlay(str(world))["features"]
           if feature.get("category") in ("wonders", "story_pins")}
    assert {"P1", "power_1", "p1"} <= ids


#: A story pin's id as a saved world has it (world/edit_schema.py).
PIN = "edit_watchtower"


def _edit_ids(world):
    (world / "overrides.json").write_text(json.dumps({"custom_pois": [
        {"id": PIN, "name": "Old Watchtower", "lat": 20.0, "lon": 40.0}]}))


def test_a_story_pins_players_box_shows_it_whatever_the_campaign_revealed(world, monkeypatch):
    from world.lore_map import build_lore_overlay
    from world.override import get_world_overrides, set_story_pin_players
    from world.player_handout import visible

    _secrets(world, monkeypatch)
    _edit_ids(world)
    campaign = {"visible_lore_categories": ["story_pins"], "revealed_feature_ids": []}

    def pin():
        return next(feature for feature in build_lore_overlay(str(world))["features"] if feature["id"] == PIN)

    # Unticked, the default: the campaign's reveal rule decides, as before.
    assert "show_players" not in get_world_overrides(str(world))["custom_pois"][0]
    assert "Old Watchtower" not in _named(hex_map.Reading(str(world), 300, REGION, project_id="north", players=True))
    assert "show_players" not in pin() and not visible(pin(), campaign)
    # Ticked: players' copies and player mode show it with nothing revealed.
    assert set_story_pin_players(str(world), PIN, True) == {"id": PIN, "show_players": True}
    assert get_world_overrides(str(world))["custom_pois"][0]["show_players"] is True
    assert _named(hex_map.Reading(str(world), 300, REGION, project_id="north", players=True)) == \
        {"Ford", "Old pin", "Old Watchtower"}
    assert visible(pin(), campaign)
    # A layer the campaign keeps from players still keeps it.
    assert not visible(pin(), {"visible_lore_categories": [], "revealed_feature_ids": []})
    # Unticked again, the box leaves no trace in the saved edit.
    set_story_pin_players(str(world), PIN, False)
    assert "show_players" not in get_world_overrides(str(world))["custom_pois"][0]
    assert "Old Watchtower" not in _named(hex_map.Reading(str(world), 300, REGION, project_id="north", players=True))
    with pytest.raises(KeyError):
        set_story_pin_players(str(world), "nope", True)
    with pytest.raises(ValueError):
        set_story_pin_players(str(world), PIN, "yes")


def test_the_players_box_route_saves_without_a_rebuild(world, monkeypatch):
    from studio_routes.world_mutations import WORLD_MUTATION_ROUTES

    _pinned(world)
    _edit_ids(world)
    route = next(row for row in WORLD_MUTATION_ROUTES if row.pattern.endswith("/story-pins/players"))
    assert route.expression.match("/api/worlds/w1/story-pins/players")
    answer = route.adapter("w1", str(world), {"id": PIN, "show_players": True}, {})
    assert answer.status == 200 and answer.body == {"id": PIN, "show_players": True}
    assert route.adapter("w1", str(world), {"id": "edit_somewhere", "show_players": True}, {}).status == 404
    assert route.adapter("w1", str(world), {"id": PIN}, {}).status == 400


def test_a_players_copy_picture_says_so_and_the_gms_is_unchanged(world, monkeypatch):
    _secrets(world, monkeypatch)
    before, _ = hex_map.png(str(world), 300, REGION, long_side=2048, pins=True, project_id="north")
    gm, meta = hex_map.png(str(world), 300, REGION, long_side=2048, pins=True, project_id="north", players=False)
    assert gm == before and "players_copy" not in meta
    copy, meta = hex_map.png(str(world), 300, REGION, long_side=2048, pins=True, project_id="north", players=True)
    assert copy != gm and meta["players_copy"] == hex_map.PLAYERS_COPY
    assert {pin["name"] for pin in meta["pins"] if pin["kind"] != "landmark"} == {"Ford", "Old pin"}
    stored = json.loads(Image.open(io.BytesIO(copy)).text["cartovox:hexmap"])
    assert stored["players_copy"] and "Smugglers' den" not in json.dumps(stored)


def test_a_players_copy_vtt_bundle_leaves_gm_pins_out_of_its_hex_notes(world, monkeypatch):
    import zipfile
    from world import vtt_maps
    _secrets(world, monkeypatch)
    (world / "world.json").write_text(json.dumps({"id": "testland", "name": "Testland", "created_at": 1,
                                                  "active_revision": "r1", "project_status": "completed"}))

    def notes(players):
        data, meta = vtt_maps.build(str(world), "foundry", 300, REGION, project_id="north",
                                    options=dict(long_side=4096, compass=False, pins=True, players=players))
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            prefix = next(name for name in bundle.namelist() if name.endswith("/content.json"))
            content = json.loads(bundle.read(prefix))
            readme = bundle.read(prefix.replace("content.json", "README.txt")).decode()
        text = {journal["key"]: journal["pages"][0]["text"]["content"] for journal in content["journals"]}
        return text, readme, meta

    text, readme, meta = notes(False)
    # The GM's copy: each pin is in the notes of the hex it is marked in.
    hexes = {pin["name"]: pin["hex"] for pin in meta["pins"]}
    assert "Smugglers&#x27; den" in text["hex:" + hexes["Smugglers' den"]]
    assert "Ferry" in text["hex:" + hexes["Ferry"]] and "Players' copy" not in readme
    text, readme, meta = notes(True)
    everything = json.dumps(text)
    for secret in ("Smugglers", "Dragon lair", "Ferry", "Hidden cove", "Old Watchtower", "Weeping Spire"):
        assert secret not in everything
    assert "Ford" in text["hex:" + hexes["Ford"]]
    assert "Players' copy" in readme and "Players&#x27; copy" in text["map"]
    # Universal VTT's hex table carries the same pins.
    data, _meta = vtt_maps.build(str(world), "dd2vtt", 300, REGION, project_id="north",
                                 options=dict(long_side=4096, compass=False, pins=True, players=True))
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        hexes_json = bundle.read("hexes.json").decode()
    assert "Ford" in hexes_json and "Smugglers" not in hexes_json


def test_the_routes_pass_the_players_copy_through(world, monkeypatch):
    from studio_routes.parsers import FileResponse
    from studio_routes.world_exports import dispatch_world_export_route
    folder = world / "world_players"
    folder.mkdir()
    for name in ("world_data.npz", "world_config.json", "world_summary.json", "hydrology_graph.json"):
        (folder / name).write_bytes((world / name).read_bytes())
    _pinned(folder)
    query = {"size_km": ["300"], "format": ["png"], "px": ["2048"],
             **{key: [str(value)] for key, value in REGION.items()}}

    def stored(extra):
        answer = dispatch_world_export_route("/api/worlds/world_players/export/hexcrawl",
                                             query={**query, **extra}, worlds_root=str(world))
        assert isinstance(answer, FileResponse), getattr(answer, "body", answer)
        with Image.open(answer.path) as image:
            return json.loads(image.text["cartovox:hexmap"])

    assert "players_copy" not in stored({})
    meta = stored({"players": ["1"]})
    assert meta["players_copy"] and not {pin["name"] for pin in meta["pins"]} & {"Old Watchtower", "Ferry"}
    # The sheet's grid goes through to the picture.
    assert stored({"grid": ["flat"]})["orientation"] == "flat-top"


@pytest.mark.parametrize("grid", ["flat", "square"])
def test_a_flat_top_or_square_sheet_paints_in_its_own_grid(world, grid):
    """The hexcrawl's grid carries into the picture: its cells are the
    sheet's, numbered as the sheet numbers them, and rivers still step from
    each cell to one beside it."""
    read = hex_map.Reading(str(world), 300, REGION, grid=grid, numbering="letters")
    sheet = hexcrawl.build(str(world), 300, REGION, grid=grid, numbering="letters")
    assert [cell["hex"] for cell in read.sheet["hexes"]] == [cell["hex"] for cell in sheet["hexes"]]
    rivers = read.rivers()
    assert rivers
    for river in rivers:
        for a, b in zip(river["hexes"], river["hexes"][1:]):
            assert read.layout.distance(a, b) == 1, (grid, a, b)
    image, meta = hex_map.render(str(world), 300, REGION, long_side=2048, grid=grid, numbering="letters")
    plan = hexcrawl.plan(6371.0, 300, REGION, grid)
    shape = hex_map.pixel_plan(plan["columns"], plan["rows"], 2048, grid=grid)
    assert image.size == (shape["width"], shape["height"])
    assert meta["grid"] == grid and meta["orientation"] == {"flat": "flat-top", "square": "square"}[grid]
    assert (meta["columns"], meta["rows"]) == (plan["columns"], plan["rows"])
    # The first cell's middle is where the metadata says, on painted ground.
    x, y = (int(round(v)) for v in meta["first_hex_centre_px"])
    assert image.getpixel((x, y)) != hex_map.PAPER


def test_square_lines_step_edge_to_edge():
    layout = hex_map.Layout("square")
    for a, b in (((0, 0), (5, 2)), ((3, 7), (0, 0)), ((2, 2), (2, 6)), ((1, 1), (1, 1))):
        line = layout.line(a, b)
        assert line[0] == a and line[-1] == b
        assert all(layout.distance(p, q) == 1 for p, q in zip(line, line[1:]))
    assert len(layout.neighbours(4, 4)) == 4
    with pytest.raises(ValueError):
        hex_map.Layout("triangle")


def test_a_flat_top_picture_is_a_pointy_top_one_turned():
    for columns, rows in ((20, 31), (7, 4)):
        pointy = hex_map.pixel_plan(rows, columns, 4096)
        flat = hex_map.pixel_plan(columns, rows, 4096, grid="flat")
        assert (flat["width"], flat["height"], flat["hex_px"]) == (pointy["height"], pointy["width"], pointy["hex_px"])
    assert hex_map.cell_centre("flat", 1, 0, 60) == pytest.approx((60 / math.sqrt(3) * 2.5, 60.0))
    assert hex_map.cell_centre("square", 2, 3, 40) == (100.0, 140.0)


@pytest.mark.parametrize('size', [1.609344, 2, 4.828032, 38.624256, 40])
def test_playable_hex_width_reaches_png_and_vtt(world, size):
    import zipfile

    from world import vtt_maps

    from world.manifest import ensure_manifest, record_revision

    ensure_manifest(str(world), world_id="testland", seed=4242, name="Testland", project_status="completed")
    record_revision(str(world), kind="generate", label="Hex map test", resolved_config={"seed": 4242})
    bounds = {"north": 11.43, "south": 10.62, "west": 20.56, "east": 21.41}
    options = {"long_side": 2048, "compass": False}
    png, metadata = hex_map.png(str(world), size, bounds, **options)
    data, native = vtt_maps.build(str(world), "dd2vtt", size, bounds, options=options)
    assert metadata["size_km"] == native["size_km"] == size
    assert metadata["grid"] == native["grid"] == "pointy"
    assert metadata["hex_width_px"] == native["hex_width_px"]
    with Image.open(io.BytesIO(png)) as image, zipfile.ZipFile(io.BytesIO(data)) as bundle:
        assert json.loads(image.text["cartovox:hexmap"])["size_km"] == size
        sheet = json.loads(bundle.read("hexes.json"))
        assert sheet["size_km"] == size and sheet["region"] == bounds
        assert len(sheet["hexes"]) == hexcrawl.plan(6371, size, bounds)["hexes"]

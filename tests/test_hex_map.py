"""The illustrated hex map: the hexcrawl's hexes painted as a picture."""

from __future__ import annotations

import hashlib
import io
import json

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
    assert {key for key, _name, _rgb in BIOMES} <= set(hex_map.BIOME_TERRAIN)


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
    for columns, rows, side in cases:
        script = (f"const m=require({json.dumps(module)});"
                  f"process.stdout.write(JSON.stringify(m.hexMapPlan({columns},{rows},{side})))")
        browser = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        server = hex_map.pixel_plan(columns, rows, side)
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

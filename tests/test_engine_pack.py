"""The game-engine terrain pack (world/engine_pack.py): RAW byte order and
size, splat weights that sum to 255, river splines in the heightmap's own
pixels, Unreal's shared-edge tiles, and the README's honesty about detail."""

from __future__ import annotations

import csv
import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image

from world import engine_pack as ep


def _ground(**extra) -> ep.Ground:
    """A 60 x 40 grid, a ramp rising east 10 m a column, sea in its west
    third, a steep wall at column 50 and snow on its north rows."""
    h, w = 40, 60
    rows, cols = np.indices((h, w))
    elevation = (cols * 10.0 - 200.0).astype(np.float32)
    elevation[:, 50:] += 3000.0
    land = elevation > 0
    snow = np.where(rows < 5, 400.0, 0.0).astype(np.float32)
    return ep.Ground(name="Testmark", scope=extra.pop("scope", "continent"), elevation=elevation,
                     land=land, cell_m=1000.0, snow_mm=snow,
                     canopy=np.where(land, 0.5, 0.0).astype(np.float32),
                     rivers=[{"id": "r1", "cols": [30.0, 35.5, 41.0], "rows": [5.0, 20.0, 35.0],
                              "discharge_m3s": 120.0}],
                     places=[{"id": "t1", "name": "Kell", "class": "town", "col": 40.0, "row": 10.0,
                              "population": 3000}],
                     detail_notes=extra.pop("notes", ["Drawn, not simulated."]), **extra)


def _zip(pack):
    return zipfile.ZipFile(io.BytesIO(ep.zip_bytes(pack)))


def test_the_raw_is_little_endian_at_the_engine_size_and_matches_its_png():
    for engine, size in (("unreal", 505), ("unity", 513), ("godot", 1024)):
        archive = _zip(ep.build(_ground(), engine, size))
        raw = archive.read("heightmap.r16")
        assert len(raw) == size * size * 2
        samples = np.frombuffer(raw, dtype="<u2").reshape(size, size)
        png = np.asarray(Image.open(io.BytesIO(archive.read("heightmap_16bit.png"))))
        facts = json.loads(archive.read("terrain.json"))
        assert png.shape == (size, size) and facts["raw"]["byte_order"] == "little-endian"
        # Unity's importer lays the first row at the south edge; the others north.
        expected = png[::-1] if engine == "unity" else png
        assert facts["raw"]["first_row"] == ("south" if engine == "unity" else "north")
        assert np.array_equal(samples, expected)
        assert samples.min() == 0 and samples.max() == 65535
        # Little-endian, byte for byte: the low byte first.
        first = int(samples.flat[1])
        assert raw[2:4] == bytes((first & 0xFF, first >> 8))


def test_the_square_keeps_the_maps_shape_and_scale():
    pack = ep.build(_ground(), "unity", 513)
    facts = pack["facts"]
    # 60 columns across the square's 513 samples: 59 cells of 1 km over 512 steps.
    assert facts["metres_per_pixel"] == pytest.approx(59000.0 / 512, rel=1e-6)
    box = facts["occupied_px"]
    assert box["x0"] == 0.0 and box["x1"] == 512.0
    assert box["y1"] - box["y0"] == pytest.approx(39 * 512 / 59, abs=1e-3)
    assert facts["low_m"] == -200.0 and facts["high_m"] == pytest.approx(3390.0)


def test_splat_weights_sum_to_255_and_follow_the_ground():
    pack = ep.build(_ground(), "unreal", 1009)
    archive = _zip(pack)
    splat = np.asarray(Image.open(io.BytesIO(archive.read("splatmap.png"))))
    assert splat.shape == (1009, 1009, 4) and splat.dtype == np.uint8
    assert (splat.astype(np.int32).sum(axis=-1) == 255).all()
    layers = {name: np.asarray(Image.open(io.BytesIO(archive.read(f"weight_{name}.png"))))
              for name in ep.LAYERS}
    for index, name in enumerate(ep.LAYERS):
        assert np.array_equal(layers[name], splat[..., index])
    box = pack["facts"]["occupied_px"]
    middle = int((box["y0"] + box["y1"]) / 2)
    # West of the shore: sea floor, all sand. The wall: rock. Low land: grass.
    assert splat[middle, 20, 2] == 255
    wall = int(round(50 * 1008 / 59))
    assert splat[middle, wall - 2:wall + 3, 0].max() > 200
    assert splat[middle, 700, 1] == 255
    # The snowy north rows of the land.
    north = int(round(box["y0"] + 1))
    assert splat[north, 700, 3] == 255


def test_quantised_weights_always_sum_to_255():
    rng = np.random.default_rng(3)
    shares = rng.random((4, 64, 64)).astype(np.float32)
    shares /= shares.sum(axis=0, keepdims=True)
    weights = ep.quantise(shares)
    assert (weights.astype(np.int32).sum(axis=0) == 255).all()
    assert np.abs(weights - shares * 255).max() <= 1.0
    assert (ep.quantise(np.zeros((4, 3, 3), np.float32))[1] == 255).all()


def test_river_splines_and_settlements_are_in_the_heightmaps_pixels():
    ground = _ground()
    pack = ep.build(ground, "godot", 1024)
    archive = _zip(pack)
    facts = pack["facts"]
    river = json.loads(archive.read("rivers.json"))["rivers"][0]
    heights = np.asarray(Image.open(io.BytesIO(archive.read("heightmap_16bit.png")))).astype(float)
    metres = facts["low_m"] + heights * facts["metres_per_step"]
    for (x, y), col in zip(river["points"], (30.0, 35.5, 41.0)):
        # The ramp rises 10 m a column: the height under the point says its column.
        assert metres[int(round(y)), int(round(x))] == pytest.approx(col * 10.0 - 200.0, abs=25.0)
    assert river["width_m"][0] == pytest.approx(4.0 * np.sqrt(120.0), rel=1e-3)
    assert river["width_px"][0] == pytest.approx(river["width_m"][0] / facts["metres_per_pixel"], rel=1e-3)
    rows = list(csv.DictReader(io.StringIO(archive.read("settlements.csv").decode())))
    assert rows[0]["name"] == "Kell" and rows[0]["population"] == "3000"
    x, y = float(rows[0]["x_px"]), float(rows[0]["y_px"])
    assert metres[int(round(y)), int(round(x))] == pytest.approx(200.0, abs=25.0)
    assert float(rows[0]["height_m"]) == pytest.approx(200.0, abs=25.0)


def test_unreal_tiles_share_their_edges_and_only_unreal_is_tiled():
    windows = ep.tile_windows(2017, 2)
    assert [(x, y) for x, y, *_ in windows] == [(0, 0), (1, 0), (0, 1), (1, 1)]
    assert all(r1 - r0 == 1009 and c1 - c0 == 1009 for _x, _y, r0, r1, c0, c1 in windows)
    archive = _zip(ep.build(_ground(), "unreal", 505, 2))
    whole = np.frombuffer(archive.read("heightmap.r16"), "<u2").reshape(505, 505)
    left = np.frombuffer(archive.read("tiles/heightmap_x0_y0.r16"), "<u2").reshape(253, 253)
    right = np.frombuffer(archive.read("tiles/heightmap_x1_y0.r16"), "<u2").reshape(253, 253)
    assert np.array_equal(left[:, -1], right[:, 0])
    assert np.array_equal(right, whole[:253, 252:])
    with pytest.raises(ValueError):
        ep.choose("unity", 513, 2)
    with pytest.raises(ValueError):
        ep.choose("unity", 512)
    with pytest.raises(ValueError):
        ep.choose("cryengine", 513)


def test_the_readme_gives_the_scale_and_says_what_is_drawn():
    notes = ["Region detail finer than the simulated step is drawn, not simulated."]
    for engine, size in (("unity", 513), ("unreal", 505), ("godot", 1024)):
        pack = ep.build(_ground(scope="region", notes=notes), engine, size)
        text = pack["files"]["README.md"].decode()
        assert notes[0] in text and "add no relief" in text
        assert f"{size} x {size}" in text
    unreal = ep.build(_ground(), "unreal", 505)["files"]["README.md"].decode()
    # Unreal's Z scale: the range over its 512 m at scale 100.
    assert f"Scale Z: {3590.0 / 512.0 * 100.0:,.4g}" in unreal


def test_a_discs_pack_and_its_dialog_name_the_disc():
    """The owner's disc offered "This region's ground" and its pack said it
    came from a region map: a disc world's own map is a region map, but the
    disc is the world."""
    from pathlib import Path
    from source_helpers import code_between
    pack = ep.build(_ground(scope="disc"), "godot", 1024)
    assert "Exported by CartoVox from a disc world's map." in pack["files"]["README.md"].decode()
    root = Path(__file__).resolve().parents[1]
    dialog = (root / "web" / "engine-pack.js").read_text(encoding="utf-8")
    assert "target.disc ? t('This disc’s ground, for Unity, Unreal Engine or Godot.')" in dialog
    maps = (root / "web" / "continent-maps.js").read_text(encoding="utf-8")
    assert "disc: Boolean(open.info?.disc)" in code_between(maps, "function openEnginePack", "function onStageClick")


def test_world_ground_reads_a_saved_world(tmp_path):
    """The World map's own grid: its towns at their sites, its traced rivers
    cell by cell with their discharge, and the scale at the equator."""
    world = tmp_path / "w"
    world.mkdir()
    h, w = 36, 72
    rows, cols = np.indices((h, w))
    land = (cols > 20) & (cols < 50) & (rows > 8) & (rows < 28)
    elevation = np.where(land, 50.0 + 20.0 * (cols - 20), -3000.0).astype(np.float32)
    river = [18 * w + c for c in range(45, 21, -1)]
    discharge = np.zeros(h * w, np.float32)
    discharge[river] = np.linspace(5, 300, len(river))
    np.savez(world / "world_data.npz", elevation=elevation, land=land,
             biome_id=np.where(land, 14, 0).astype(np.int16), canopy=np.zeros((h, w), np.float32),
             discharge_mean_m3s=discharge.reshape(h, w))
    (world / "world_summary.json").write_text(json.dumps({
        "planet": {"radius_km": 6000.0}, "names": {"world": "Testmark", "cities": {"t1": "Kell"},
                                                   "rivers": {"R1": "The Long"}},
        "towns": [{"row": 12, "col": 30, "site_row": 12.25, "site_col": 30.5, "population": 900}]}))
    (world / "hydrology_graph.json").write_text(json.dumps({
        "river_reaches": [{"id": 1, "cells": river, "upstream_reaches": [], "downstream_reach": -1}],
        "main_rivers": [{"head": river[0], "mouth": river[-1], "drainage_km2": 1000.0}],
        "river_courses": []}))
    ground = ep.world_ground(str(world))
    assert ground.cell_m == pytest.approx(2 * np.pi * 6000e3 / w)
    assert ground.places == [{"id": "t1", "name": "Kell", "class": "town", "col": 30.5, "row": 12.25,
                              "population": 900}]
    assert ground.rivers[0]["name"] == "The Long" and ground.rivers[0]["cols"][0] == 45
    assert ground.rivers[0]["discharge_m3s"] == pytest.approx(300.0)
    pack = ep.build(ground, "unity", 513)
    assert pack["facts"]["rivers"] == 1 and pack["facts"]["settlements"] == 1
    assert "equirectangular" in pack["files"]["README.md"].decode()


def test_the_world_route_sends_the_pack_and_refuses_an_unknown_engine(tmp_path):
    from studio_routes.parsers import FileResponse
    from studio_routes.world_exports import dispatch_world_export_route
    world = tmp_path / "packed"
    world.mkdir()
    elevation = np.linspace(-1000.0, 2000.0, 12 * 24, dtype=np.float32).reshape(12, 24)
    np.savez(world / "world_data.npz", elevation=elevation, land=elevation > 0)
    response = dispatch_world_export_route(
        "/api/worlds/packed/export/engine-pack", query={"engine": ["godot"], "size": ["1024"]},
        worlds_root=str(tmp_path))
    assert isinstance(response, FileResponse) and response.remove_after
    assert response.content_type == "application/zip"
    assert response.download_name.endswith("_godot_terrain_1024.zip")
    with zipfile.ZipFile(response.path) as archive:
        assert len(archive.read("heightmap.r16")) == 1024 * 1024 * 2
    refused = dispatch_world_export_route(
        "/api/worlds/packed/export/engine-pack", query={"engine": ["cryengine"]},
        worlds_root=str(tmp_path))
    assert refused.status == 400 and refused.body["i18n"]["error"]


def test_a_river_over_the_date_line_is_not_drawn_across_the_world(tmp_path):
    """Its two ends lie at the sheet's two edges: joined, they were a river
    the width of the world. And a town in the outer half of an edge cell is
    on the sheet, not left out."""
    world = tmp_path / "w"
    world.mkdir()
    h, w = 36, 72
    cells = [10 * w + c for c in (4, 3, 2, 1, 0, 71, 70, 69)]
    np.savez(world / "world_data.npz", elevation=np.full((h, w), 90.0, np.float32), land=np.ones((h, w), bool),
             discharge_mean_m3s=np.full((h, w), 40.0, np.float32))
    (world / "world_summary.json").write_text(json.dumps({
        "names": {"rivers": {"R1": "Seam Water"}, "cities": {"t1": "Edge"}},
        "towns": [{"row": 12, "col": 71, "site_row": 12.0, "site_col": 71.4}]}))
    (world / "hydrology_graph.json").write_text(json.dumps({
        "river_reaches": [{"id": 1, "cells": cells, "upstream_reaches": [], "downstream_reach": -1}],
        "main_rivers": [{"head": cells[0], "mouth": cells[-1], "drainage_km2": 10.0}], "river_courses": []}))
    archive = _zip(ep.build(ep.world_ground(str(world)), "godot", 1024))
    rivers = json.loads(archive.read("rivers.json"))["rivers"]
    assert sorted(river["id"] for river in rivers) == ["R1", "R1-2"]
    assert {river["name"] for river in rivers} == {"Seam Water"}
    assert max(abs(a[0] - b[0]) for river in rivers for a, b in zip(river["points"], river["points"][1:])) < 20
    row, = csv.DictReader(io.StringIO(archive.read("settlements.csv").decode()))
    assert (row["name"], float(row["x_px"])) == ("Edge", 1023.0)


def test_a_length_in_the_readme_is_never_in_powers_of_ten():
    from world.engine_pack import _km
    assert [_km(m) for m in (7_732_026.8, 999_600.0, 13_308.0, 400.0)] == ["7,732 km", "1,000 km", "13.3 km", "400 m"]


def test_continent_reaches_take_the_names_the_map_shows():
    """A World pack names rivers from ``names.rivers``. A continent pack
    listed the same water with no name, though the continent map letters it."""
    rivers = [
        {"id": "reach-0", "cols": [2.0, 3.0, 4.0, 5.0], "rows": [5.0, 5.0, 5.0, 5.0],
         "discharge_m3s": 40.0},
        {"id": "reach-1", "cols": [8.0, 9.0], "rows": [1.0, 1.0], "discharge_m3s": 2.0},
    ]
    features = [
        {"kind": "river", "name": {"name": "The Long"},
         "path": [[5.0, 2.0], [5.0, 3.0], [5.0, 4.0], [5.0, 5.0]]},
        {"kind": "lake", "name": {"name": "Still"}, "path": [[1.0, 8.0], [1.0, 9.0]]},
    ]
    named = ep._name_continent_rivers(rivers, features)
    assert named[0]["name"] == "The Long"
    assert named[1].get("name") in (None, "")
    ground = _ground()
    ground.rivers = named
    pack = ep.build(ground, "godot", 1024)
    drawn = json.loads(pack["files"]["rivers.json"])["rivers"]
    assert {row["name"] for row in drawn} == {"The Long", None}
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "world" / "engine_pack.py").read_text(encoding="utf-8")
    start = source.index("def continent_ground")
    end = source.index("def region_ground")
    assert "_name_continent_rivers" in source[start:end]


def test_region_reaches_take_the_names_the_map_shows():
    """A region pack listed its reaches with no name, though the region map
    letters the river."""
    river = np.zeros((12, 12), dtype=bool)
    river[5, 2:6] = True
    discharge = np.zeros((12, 12), dtype=np.float32)
    discharge[5, 2:6] = [10.0, 20.0, 30.0, 40.0]
    flow = np.full((12, 12), -1, dtype=np.int8)
    flow[5, 2:5] = 4
    record = {
        "frame": {"height": 12, "width": 12},
        "earth_features": [
            {"kind": "river", "name": "The Long", "cell": [5, 3]},
            {"kind": "lake", "name": "Still", "cell": [1, 8]},
        ],
    }
    frame = type("Frame", (), {"h": 12, "w": 12})()
    fields = {"is_river": river, "discharge_mean_m3s": discharge, "flow_direction": flow}
    features = ep._region_river_features("/no/such/world", record, frame, fields)
    rivers = [
        {"id": "reach-0", "cols": [2.0, 3.0, 4.0, 5.0], "rows": [5.0, 5.0, 5.0, 5.0],
         "discharge_m3s": 40.0},
        {"id": "reach-1", "cols": [8.0, 9.0], "rows": [1.0, 1.0], "discharge_m3s": 2.0},
    ]
    named = ep._name_region_rivers(rivers, "/no/such/world", record, frame, fields)
    assert features and features[0]["name"] == "The Long"
    assert named[0]["name"] == "The Long"
    assert named[1].get("name") in (None, "")
    ground = _ground()
    ground.rivers = named
    pack = ep.build(ground, "godot", 1024)
    drawn = json.loads(pack["files"]["rivers.json"])["rivers"]
    assert {row["name"] for row in drawn} == {"The Long", None}
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "world" / "engine_pack.py").read_text(encoding="utf-8")
    start = source.index("def region_ground")
    end = source.index("def file_stem")
    body = source[start:end]
    assert "_name_region_rivers" in body
    assert "_river_cells_from" not in source


def test_region_river_names_follow_each_course_not_the_whole_network():
    """A connected network used to give every reach the first name. Main
    down column 15, a named tributary joining at row 15, and a second
    tributary with no name of its own."""
    river = np.zeros((30, 30), dtype=bool)
    discharge = np.zeros((30, 30), dtype=np.float32)
    flow = np.full((30, 30), -1, dtype=np.int8)
    river[0:30, 15] = True
    discharge[0:15, 15] = 10.0
    discharge[15:30, 15] = 18.0
    flow[0:29, 15] = 6
    for step in range(7):
        river[8 + step, 8 + step] = True
        discharge[8 + step, 8 + step] = 5.0
        flow[8 + step, 8 + step] = 7
    river[15, 15] = True
    discharge[15, 15] = 18.0
    flow[15, 15] = 6
    for step in range(7):
        river[8 + step, 22 - step] = True
        discharge[8 + step, 22 - step] = 3.0
        flow[8 + step, 22 - step] = 5
    record = {
        "frame": {"height": 30, "width": 30},
        "earth_features": [
            {"kind": "river", "name": "Main", "cell": [25, 15]},
            {"kind": "river", "name": "Trib", "cell": [8, 8]},
        ],
    }
    frame = type("Frame", (), {"h": 30, "w": 30})()
    fields = {"is_river": river, "discharge_mean_m3s": discharge, "flow_direction": flow}
    reaches = ep._reaches_from_fields(fields)
    rivers = []
    for reach in reaches:
        rivers.append({
            "id": f"reach-{reach['index']}",
            "cols": [float(col) for _row, col in reach["cells"]],
            "rows": [float(row) for row, _col in reach["cells"]],
            "discharge_m3s": reach["discharge_m3s"],
        })
    named = ep._name_region_rivers(rivers, "/no/such/world", record, frame, fields)

    def reach_at(row, col):
        hits = [river_row for river_row, reach in zip(named, reaches)
                if (row, col) in set(reach["cells"])]
        assert hits, (row, col)
        return max(hits, key=lambda river_row: river_row["discharge_m3s"])

    assert reach_at(5, 15)["name"] == "Main"
    assert reach_at(25, 15)["name"] == "Main"
    assert reach_at(8, 8)["name"] == "Trib"
    unnamed = reach_at(8, 22)
    assert unnamed.get("name") in (None, "")
    assert {reach_at(5, 15)["id"], reach_at(25, 15)["id"], reach_at(8, 8)["id"]} == {
        river_row["id"] for river_row in named if river_row.get("name") in ("Main", "Trib")}


def test_a_drawn_town_that_stands_is_listed_once(tmp_path):
    """Its mark on the drawing is a layer of the World map; a continent's own
    places and its files would hold the same town twice."""
    import json
    from types import SimpleNamespace
    from world.continent_places import _seated_marks
    (tmp_path / "drawn_placement.json").write_text(json.dumps({"cities": [
        {"name": "Ash", "drawn": {"lat": -12.2501, "lon": -1.4923}, "at": {"lat": -12.5, "lon": -1.5}, "placed": True},
        {"name": "Moved", "drawn": {"lat": 10.0, "lon": 10.0}, "at": {"lat": 20.5, "lon": 30.5}, "placed": True},
        {"name": "Drowned", "drawn": {"lat": 0.0, "lon": 0.0}, "placed": False}]}))
    grid = SimpleNamespace(h=180, w=360)
    assert _seated_marks(str(tmp_path), {(102, 178), (5, 5)}, grid) == {("Ash", -12.25, -1.492)}
    assert _seated_marks(str(tmp_path / "none"), {(102, 178)}, grid) == set()

"""A saved sheet as an MBTiles pyramid: the right tiles in the right places."""

from __future__ import annotations

import io
import sqlite3

import numpy as np
import pytest
from PIL import Image

from world import mbtiles


def _world(tmp_path, width=1024):
    folder = tmp_path / "projection_sources"
    folder.mkdir()
    # North half red, south half blue, the western half of the north green:
    # every tile's colour says where it came from.
    sheet = np.zeros((width // 2, width, 3), dtype=np.uint8)
    sheet[: width // 4] = (220, 30, 30)
    sheet[width // 4:] = (30, 30, 220)
    sheet[: width // 4, : width // 2] = (30, 200, 30)
    Image.fromarray(sheet).save(folder / "01_relief.png")
    return tmp_path


def _tile(path, zoom, column, row):
    with sqlite3.connect(path) as db:
        data = db.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? "
                          "AND tile_row=?", (zoom, column, row)).fetchone()[0]
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).reshape(-1, 3).mean(axis=0)


def test_the_pyramid_stops_where_the_sheet_stops(tmp_path):
    assert mbtiles.plan(255) == {"min_zoom": 0, "max_zoom": 0, "tiles": 1}
    assert mbtiles.plan(1024) == {"min_zoom": 0, "max_zoom": 2, "tiles": 21}
    assert mbtiles.plan(10 ** 6)["max_zoom"] == mbtiles.MAX_ZOOM
    result = mbtiles.build(str(_world(tmp_path)), str(tmp_path / "w.mbtiles"), world_name="Dulbar")
    assert result["max_zoom"] == 2 and result["tiles"] == 21
    with sqlite3.connect(tmp_path / "w.mbtiles") as db:
        meta = dict(db.execute("SELECT name, value FROM metadata"))
        levels = dict(db.execute("SELECT zoom_level, COUNT(*) FROM tiles GROUP BY zoom_level"))
    assert levels == {0: 1, 1: 4, 2: 16}
    assert meta["format"] == "jpg" and meta["minzoom"] == "0" and meta["maxzoom"] == "2"
    assert meta["bounds"].startswith("-180,-85.05") and "Dulbar" in meta["name"]
    assert "this world's own degrees" in meta["description"]


def test_rows_count_from_the_south_as_mbtiles_requires(tmp_path):
    path = tmp_path / "w.mbtiles"
    mbtiles.build(str(_world(tmp_path)), str(path))
    # Zoom 1: XYZ (0, 0) is the north-west quarter, stored as TMS row 1.
    north_west, south_west = _tile(path, 1, 0, 1), _tile(path, 1, 0, 0)
    north_east = _tile(path, 1, 1, 1)
    assert north_west[1] > 150 and north_west[0] < 80           # green
    assert south_west[2] > 150 and south_west[0] < 80           # blue
    assert north_east[0] > 150 and north_east[2] < 80           # red


def test_an_unknown_sheet_is_refused(tmp_path):
    with pytest.raises(ValueError):
        mbtiles.build(str(_world(tmp_path)), str(tmp_path / "x.mbtiles"), "political")
    assert not (tmp_path / "x.mbtiles").exists()


def test_the_tile_folders_hold_the_same_tiles_counted_from_the_north(tmp_path):
    import json
    import zipfile
    world = _world(tmp_path)
    mbtiles.build(str(world), str(tmp_path / "w.mbtiles"))
    result = mbtiles.build_xyz(str(world), str(tmp_path / "w.zip"), world_name="Dulbar")
    assert result["max_zoom"] == 2 and result["tiles"] == 21
    with zipfile.ZipFile(tmp_path / "w.zip") as archive:
        names = set(archive.namelist())
        tiles = {name for name in names if name.startswith("tiles/")}
        assert len(tiles) == 21 and "tiles/2/3/3.jpg" in tiles
        meta = json.loads(archive.read("tiles.json"))
        assert meta["scheme"] == "xyz" and meta["tiles"] == ["tiles/{z}/{x}/{y}.jpg"]
        assert meta["maxzoom"] == 2 and "Dulbar" in meta["name"]
        assert "{z}/{x}/{y}.jpg" in archive.read("README.txt").decode("utf-8")
        # XYZ (0, 0) at zoom 1 is the north-west quarter, the MBTiles' TMS row 1,
        # byte for byte.
        with sqlite3.connect(tmp_path / "w.mbtiles") as db:
            for zoom, column, row in ((1, 0, 0), (1, 1, 1), (2, 3, 0)):
                stored = db.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? "
                                    "AND tile_row=?", (zoom, column, 2 ** zoom - 1 - row)).fetchone()[0]
                assert archive.read(f"tiles/{zoom}/{column}/{row}.jpg") == stored


def test_flat_pyramids_keep_the_full_sheet_and_register_its_kilometres(tmp_path):
    import json
    import zipfile
    from studio_routes.world_exports import dispatch_world_export_route
    world = tmp_path / "world_test"
    world.mkdir()
    _world(world, width=512)
    (world / "world_config.json").write_text(json.dumps({
        "world_shape": "flat", "flat_width_km": 6000, "flat_height_km": 3000,
        "flat_edge": "wrap"}))
    def export(kind):
        return dispatch_world_export_route("/api/worlds/world_test/export/" + kind,
                                           query={}, worlds_root=str(tmp_path)).path

    db_path, zip_path = export("mbtiles"), export("xyz-tiles")
    with sqlite3.connect(db_path) as db, zipfile.ZipFile(zip_path) as archive:
        meta = dict(db.execute("SELECT name, value FROM metadata"))
        frame = json.loads(meta["cartovox:sheet"])
        assert frame == {"width_km": 6000, "height_km": 3000, "wraps": True,
                         "tile_bounds": [0, .25, 1, .75]}
        assert json.loads(archive.read("tiles.json"))["cartovox:sheet"] == frame
        assert "Flat sheet" in archive.read("README.txt").decode()
        for zoom, col, row, data in db.execute("SELECT zoom_level,tile_column,tile_row,tile_data FROM tiles"):
            assert archive.read(f"tiles/{zoom}/{col}/{2 ** zoom - 1 - row}.jpg") == data
        jpg = archive.read("tiles/0/0/0.jpg")
        assert jpg == db.execute("SELECT tile_data FROM tiles WHERE zoom_level=0").fetchone()[0]
        pixels = np.asarray(Image.open(io.BytesIO(jpg)).convert("RGB"))
        assert max(pixels[10, 10]) < 40 and max(pixels[245, 10]) < 40
        assert pixels[66, 10, 1] > 150 and pixels[189, 245, 2] > 150


def test_an_export_draws_the_sheet_as_sharp_as_it_needs(tmp_path, monkeypatch):
    """A Sketch world's tiles were one tile of 256 pixels: the saved sheet has
    one pixel a cell. A sheet drawn sharper was used only if someone had
    looked at the map that close before."""
    import json
    from world import upsample
    asked = []

    def drawn(world_dir, source, scale=1, variant=None):
        asked.append(scale)
        path = tmp_path / f"drawn{scale}.png"
        Image.new("RGB", (360 * scale, 180 * scale), (90, 140, 80)).save(path)
        return str(path)
    monkeypatch.setattr(upsample, "render_scaled_source", drawn)
    world = _world(tmp_path, width=360)
    (world / "world_data.npz").write_bytes(b"")

    def scale(width, height, limit=None):
        (world / "world_config.json").write_text(json.dumps({"width": width, "height": height}))
        upsample.sharp_source(str(world), "relief", limit)
        return asked[-1]
    # A picture of ten million pixels at most, and no wider than was asked for.
    assert [scale(1440, 720), scale(2880, 1440), scale(8640, 4320)] == [3, 1, 1]
    assert [scale(360, 180), scale(360, 180, 700), scale(360, 180, 300)] == [4, 2, 1]
    # A world saved without its size has its picture as it is, and no refusal.
    (world / "world_config.json").write_text("{}")
    upsample.sharp_source(str(world), "relief")
    assert asked[-1] == 1
    assert scale(360, 180) == 4
    assert mbtiles.build(str(world), str(tmp_path / "w.mbtiles"))["max_zoom"] == 2

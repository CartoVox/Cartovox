"""The picture an author imported stays one of the world's maps."""

from __future__ import annotations

import json

import numpy as np
from PIL import Image

from world import imported_map
from world.map_catalog import build_map_catalog


def _world(tmp_path, recipe, size=(400, 200)):
    Image.new("RGB", size, (200, 30, 30)).save(tmp_path / "source_map_original.png")
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(recipe), encoding="utf-8")
    (tmp_path / "projection_sources").mkdir()
    Image.new("RGB", (360, 180), (20, 60, 140)).save(tmp_path / "projection_sources" / "01_relief.png")
    return tmp_path


def test_a_whole_planet_picture_becomes_the_whole_sheet(tmp_path):
    world = _world(tmp_path, {"world_completion": {"enabled": False}})
    sheet = imported_map.compose(str(world))
    assert sheet.size == (1024, 512)
    assert tuple(np.asarray(sheet)[256, 512]) == (200, 30, 30)


def test_a_regional_picture_lands_where_the_import_placed_it(tmp_path):
    recipe = {"world_completion": {"enabled": True, "canvas_shape": [512, 1024],
                                   "placed_bounds_pixels": [128, 256, 256, 512],
                                   "source_trim_box": None}}
    world = _world(tmp_path, recipe)
    sheet = np.asarray(imported_map.compose(str(world))).astype(int)
    height, width = sheet.shape[:2]
    assert (width, height) == (1600, 800)          # the picture keeps its detail
    inside = sheet[int(0.25 * height) + 4:int(0.5 * height) - 4, int(0.25 * width) + 4:int(0.5 * width) - 4]
    outside = sheet[int(0.75 * height), int(0.75 * width)]
    assert (inside == [200, 30, 30]).all()
    # Around it, the simulated world, washed toward paper.
    assert tuple(outside) != (200, 30, 30) and outside[2] > outside[0]


def test_the_frame_and_the_ocean_trim_are_cropped_as_the_import_cropped_them(tmp_path):
    picture = Image.new("RGB", (400, 200), (255, 255, 255))
    picture.paste((10, 200, 10), (100, 50, 300, 150))
    recipe = {"source_frame": {"bounds": [100, 50, 300, 150], "applied": True},
              "world_completion": {"enabled": False}}
    world = _world(tmp_path, recipe)
    picture.save(world / "source_map_original.png")
    sheet = np.asarray(imported_map.compose(str(world)))
    assert (sheet[10:-10, 10:-10] == [10, 200, 10]).all()


def test_no_picture_means_no_sheet_and_a_stale_one_is_removed(tmp_path):
    (tmp_path / "terrain_import_recipe.json").write_text("{}", encoding="utf-8")
    (tmp_path / "imported_map.png").write_bytes(b"old")
    assert imported_map.write(str(tmp_path)) is None
    assert not (tmp_path / "imported_map.png").exists()
    geojson = tmp_path / "source_map_original.geojson"
    geojson.write_text("{}", encoding="utf-8")
    assert imported_map.compose(str(tmp_path)) is None


def test_the_maps_list_offers_it(tmp_path):
    world = _world(tmp_path, {"world_completion": {"enabled": False}})
    assert imported_map.write(str(world)).endswith("imported_map.png")
    views = {view["id"]: view for view in build_map_catalog("w", str(world))["views"]}
    assert views["imported_map"]["title"] == "Your map, as imported"
    assert views["imported_map"]["layout"] == "world-map"

"""The picture an author imported stays one of the world's maps."""

from __future__ import annotations

import json

import numpy as np
import pytest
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


def test_a_picture_over_80_megapixels_is_read_in_bands_and_cropped_at_its_own_scale(tmp_path, monkeypatch):
    """IM-1 build cap: the sheet once decoded the original whole after the
    world had finished, over a gigabyte at 134 MP and Pillow's bomb error past
    179 MP, which failed the build. A big picture is read in bands now."""
    from tests.test_import_picture import _NoWholeAllocation, _write_big_png
    width, height = 16384, 6000                        # 98 MP
    _write_big_png(str(tmp_path / "source_map_original.png"), width, height)
    recipe = {"world_completion": {"enabled": False},
              # The detected frame, in the picture's own pixels: its left half.
              "source_frame": {"applied": True, "bounds": [0, 0, width // 2, height]}}
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(recipe), encoding="utf-8")
    _NoWholeAllocation(monkeypatch, width * height)
    sheet = imported_map.compose(str(tmp_path))
    assert sheet.size == (4096, 2048)                  # the frame's 8192 pixels, capped
    # The crop took the frame's half of the reduced read: the sheet matches
    # the left half of a whole-picture read, not the whole picture.
    monkeypatch.undo()
    from world.import_picture import open_picture
    whole = open_picture(str(tmp_path / "source_map_original.png")).thumbnail(
        (2048, 2048), Image.Resampling.LANCZOS).convert("RGB")
    left = np.asarray(whole.crop((0, 0, whole.width // 2, whole.height)).resize(
        (4096, 2048), Image.Resampling.LANCZOS)).astype(int)
    assert np.abs(np.asarray(sheet).astype(int) - left).mean() < 8


def test_a_jpeg_over_80_megapixels_is_read_at_a_scale_it_can_decode(tmp_path):
    Image.new("RGB", (10_000, 8_200), (200, 30, 30)).save(tmp_path / "source_map_original.jpg", quality=90)
    (tmp_path / "terrain_import_recipe.json").write_text(
        json.dumps({"world_completion": {"enabled": False}}), encoding="utf-8")
    sheet = imported_map.compose(str(tmp_path))
    assert sheet.size == (4096, 2048)
    assert np.abs(np.asarray(sheet)[1024, 2048].astype(int) - (200, 30, 30)).max() <= 3


def _picture(mode, size=(1203, 611)):
    rng = np.random.default_rng(3)
    rgb = rng.integers(0, 256, (size[1], size[0], 3), dtype=np.uint8)
    rgb[: size[1] // 2, : size[0] // 3] = (30, 90, 180)
    image = Image.fromarray(rgb)
    if mode == "RGBA":
        image.putalpha(Image.fromarray(rng.integers(0, 256, (size[1], size[0]), dtype=np.uint8)))
    elif mode == "P":
        image = image.quantize(64)
    elif mode == "L":
        image = image.convert("L")
    return image


@pytest.mark.parametrize("mode, fmt", [("RGB", "PNG"), ("RGBA", "PNG"), ("P", "PNG"), ("L", "PNG"),
                                       ("RGB", "TIFF")])
@pytest.mark.parametrize("recipe", [
    {"world_completion": {"enabled": False}},
    {"world_completion": {"enabled": False}, "source_frame": {"applied": True, "bounds": [17, 9, 1190, 600]}},
    {"world_completion": {"enabled": True, "canvas_shape": [512, 1024], "placed_bounds_pixels": [100, 200, 300, 650],
                          "source_trim_box": [0.05, 0.1, 0.9, 0.97]},
     "source_frame": {"applied": True, "bounds": [3, 5, 1200, 607]}},
    {"world_completion": {"enabled": True, "canvas_shape": [512, 1024], "placed_bounds_pixels": [0, 0, 512, 1024],
                          "source_trim_box": None}},
], ids=["whole", "framed", "regional", "filling"])
def test_the_band_read_sheet_is_the_whole_read_sheet_byte_for_byte(tmp_path, monkeypatch, mode, fmt, recipe):
    """Under the whole-decode size the sheet is band-read now (IM-1 build cap),
    and must not change by one byte."""
    name = "source_map_original." + ("png" if fmt == "PNG" else "tif")
    options = {"compression": "tiff_lzw", "rowsperstrip": 32} if fmt == "TIFF" else {}
    _picture(mode).save(tmp_path / name, fmt, **options)
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(recipe), encoding="utf-8")
    (tmp_path / "projection_sources").mkdir()
    Image.new("RGB", (360, 180), (20, 60, 140)).save(tmp_path / "projection_sources" / "01_relief.png")
    assert isinstance(imported_map._region(str(tmp_path / name))[0], imported_map._Bands)
    banded = imported_map.compose(str(tmp_path))
    monkeypatch.setattr(imported_map, "_region", imported_map._read)
    whole = imported_map.compose(str(tmp_path))
    assert banded.mode == whole.mode and banded.size == whole.size
    assert banded.tobytes() == whole.tobytes()

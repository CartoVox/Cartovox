"""The layer ZIP uses the saved grid and round-trips its numeric rasters."""

import io
import json
from pathlib import Path
import zipfile

import numpy as np
from PIL import Image
import pytest

from studio_routes.world_exports import dispatch_world_export_route
from world import export_layers
from world.ice_sheets import ice_surface


@pytest.fixture
def saved_world(tmp_path):
    root = tmp_path / "test-world"
    root.mkdir()
    rows, cols = np.indices((12, 24))
    elevation = (500 * cols + 30 * rows - 1000).astype(np.float32)
    land = cols >= 1  # The first land column is a below-datum basin.
    fields = {
        "elevation": elevation, "land": land,
        "lake": (rows == 3) & (cols == 1),
        "is_river": (rows == 4) & (cols > 1) & (cols < 12),
        "ice_thickness_m": np.where((rows == 5) & (cols == 23), 900.0, 0.0),
        "biome_id": np.where(land, 7, 0),
        "temp_annual": 24 - 3.1 * rows,
        "precip_annual": 20.75 * cols,
    }
    np.savez(root / "world_data.npz", **fields)
    (root / "world_config.json").write_text('{"radius_km": 6200, "sea_level_m": 0}')
    return root, fields


def _get(root, *layers):
    return dispatch_world_export_route(f"/api/worlds/{root.name}/export/layers",
                                       query={"layer": layers}, worlds_root=str(root.parent))


def _image(bundle, name):
    return Image.open(io.BytesIO(bundle.read(name)))


def test_layer_zip_has_aligned_assets_and_exact_scale(saved_world, monkeypatch):
    root, fields = saved_world
    from world import satellite_overlays
    monkeypatch.setattr(satellite_overlays, "town_lights", lambda *_: [
        {"lat": 0, "lon": 0, "residents": 100000},
    ])
    original = (root / "world_data.npz").read_bytes()
    response = _get(root, *export_layers.LAYERS)
    assert response.status == 200
    assert response.content_type == "application/zip"
    assert response.download_name.endswith("_layers.zip") and response.remove_after
    path = Path(response.path)
    try:
        with zipfile.ZipFile(path) as archive:
            metadata = json.loads(archive.read("layers.json"))
            assert metadata["missing_layers"] == []
            assert set(archive.namelist()) == {*export_layers.LAYERS.values(),
                                               "heightmap_16bit.json", "layers.json"}
            for filename in metadata["files"]:
                assert _image(archive, filename).size == (24, 12)

            heightmap = _image(archive, "heightmap_16bit.png")
            scale = json.loads(archive.read("heightmap_16bit.json"))
            assert scale == json.loads(heightmap.text["cartovox:heightmap"])
            assert heightmap.mode == "I;16" and scale["ground"] == "surface"
            assert scale["projection"] == "equirectangular"
            assert scale["extent_degrees"] == [-180, -90, 180, 90]
            assert scale["metres_per_pixel"] == pytest.approx(2 * np.pi * 6200_000 / 24)
            assert scale["metres_per_pixel_x_by_row"][0] < scale["metres_per_pixel_x_by_row"][5]
            elevation = ice_surface(fields["elevation"], fields["land"], fields["ice_thickness_m"])
            assert scale["low_m"] == elevation.min() and scale["high_m"] == elevation.max()
            decoded = scale["low_m"] + np.asarray(heightmap) * scale["metres_per_step"]
            np.testing.assert_allclose(decoded, elevation, rtol=0, atol=scale["metres_per_step"] / 2)

            land = fields["land"]
            np.testing.assert_array_equal(np.asarray(_image(archive, "land_mask.png")), land * 255)
            np.testing.assert_array_equal(np.asarray(_image(archive, "sea_mask.png")), ~land * 255)
            water = ~land | fields["is_river"] | fields["lake"]
            np.testing.assert_array_equal(np.asarray(_image(archive, "water_mask.png")), water * 255)
            biome = _image(archive, "biome_mask.png")
            assert biome.mode == "P" and metadata["files"]["biome_mask.png"]["classes"]["7"]["key"] == "tundra"
            np.testing.assert_array_equal(np.asarray(biome), fields["biome_id"])

            for layer, key in (("rainfall", "precip_annual"), ("temperature", "temp_annual")):
                image = _image(archive, layer + ".png")
                coding = metadata["files"][layer + ".png"]
                assert image.mode == "I;16"
                restored = coding["offset"] + np.asarray(image) * coding["units_per_step"]
                np.testing.assert_allclose(restored, fields[key], rtol=0, atol=coding["units_per_step"] / 2 + 1e-10)
            assert np.asarray(_image(archive, "night_lights.png")).max() > 0

            river = _image(archive, "river_overlay.png")
            assert river.mode == "RGBA"
            np.testing.assert_array_equal(np.asarray(river)[..., 3], fields["is_river"] * 255)
            for name in ("contour_overlay.png", "hillshade_overlay.png"):
                image = _image(archive, name)
                assert image.mode == "RGBA"
                minimum, maximum = image.getchannel("A").getextrema()
                assert minimum == 0 < maximum
        assert (root / "world_data.npz").read_bytes() == original
    finally:
        path.unlink()


def test_flat_layers_use_sheet_metres_and_keep_void_out_of_water(saved_world):
    root, fields = saved_world
    inside = np.ones(fields["land"].shape, dtype=bool)
    inside[0, 0] = inside[0, 1] = False
    np.savez(root / "world_data.npz", **fields, flat_inside=inside)
    (root / "world_config.json").write_text(json.dumps({
        "world_shape": "flat", "flat_width_km": 240, "flat_height_km": 120, "flat_edge": "walled",
    }))
    path = Path(export_layers.export(str(root), ("heightmap", "sea", "water")))
    try:
        with zipfile.ZipFile(path) as archive:
            scale = json.loads(archive.read("heightmap_16bit.json"))
            assert scale["projection"] == "flat_sheet"
            assert scale["metres_per_pixel_x"] == scale["metres_per_pixel_y"] == 10_000
            assert not scale["wrap_x"] and not scale["wrap_y"]
            assert _image(archive, "sea_mask.png").getpixel((0, 0)) == 0
            assert _image(archive, "water_mask.png").getpixel((0, 0)) == 0
            assert _image(archive, "sea_mask.png").getpixel((0, 1)) == 255
    finally:
        path.unlink()


def test_zip_honours_selection_and_reports_old_worlds_missing_fields(saved_world):
    root, fields = saved_world
    np.savez(root / "world_data.npz", elevation=fields["elevation"], land=fields["land"])
    path = Path(export_layers.export(str(root), ["land", "land", "temperature", "rivers"]))
    try:
        with zipfile.ZipFile(path) as archive:
            assert archive.namelist() == ["land_mask.png", "layers.json"]
            assert json.loads(archive.read("layers.json"))["missing_layers"] == ["temperature", "rivers"]
    finally:
        path.unlink()


@pytest.mark.parametrize("selection", [(), ("../../world_config.json",), ("land", "bogus")])
def test_export_route_rejects_invalid_selection(saved_world, selection):
    root, _fields = saved_world
    response = _get(root, *selection)
    assert response.status == 400
    assert "error" in response.body["i18n"]


def test_export_rejects_snapshot_change_and_removes_partial_zip(saved_world, monkeypatch):
    root, _fields = saved_world
    from tempfile import NamedTemporaryFile
    monkeypatch.setattr(export_layers.tempfile, "NamedTemporaryFile",
                        lambda **kwargs: NamedTemporaryFile(dir=root.parent, **kwargs))
    write_layers = export_layers._write_layers

    def change_after_write(*args):
        write_layers(*args)
        (root / "world_config.json").write_text('{"radius_km": 6300}')

    monkeypatch.setattr(export_layers, "_write_layers", change_after_write)
    assert _get(root, "land").status == 409
    assert not list(root.parent.glob("cartovox-layers-*.zip"))

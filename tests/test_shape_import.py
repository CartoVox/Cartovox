"""Read one authored land/water picture across the shape placements."""

from base64 import b64encode
from io import BytesIO
import json

import numpy as np
from PIL import Image
import pytest

from studio_routes.jobs import _terrain_upload
from world.imported_map import compose
from world.shape_import import build_settings, map_point, plan


def coastline(shape: str) -> bytes:
    # Different marks in each half distinguish the two faces. The bars
    # continue across the joins of the two periodic surfaces.
    image = np.full((128, 256, 3), (24, 72, 156), dtype=np.uint8)
    image[39:88, 24:94] = 255
    image[18:55, 149:228] = 255
    if shape in ("ringworld", "torus"):
        image[66:88, :12] = image[66:88, -12:] = 255
    if shape == "torus":
        image[:12, 98:144] = image[-12:, 98:144] = 255
    out = BytesIO()
    Image.fromarray(image).save(out, format="PNG")
    return out.getvalue()


def on_grid(land, lon, lat):
    row = min(land.shape[0] - 1, int((90 - lat) * land.shape[0] / 180))
    column = min(land.shape[1] - 1, int((lon + 180) * land.shape[1] / 360))
    return bool(land[row, column])


@pytest.mark.parametrize("shape, edge", [("flat", "sea"), ("ringworld", "ring"), ("torus", "torus")])
def test_planar_settings_derive_the_shape_from_the_map_ratio(shape, edge):
    placement = plan(shape, 100, 400)
    settings = build_settings(placement)
    assert settings["flat_outline"] == "rectangle"
    assert settings["flat_edge"] == edge
    assert settings["flat_width_km"] / settings["flat_height_km"] == pytest.approx(4.0)


def test_unsupported_aspects_say_where_the_image_pads_or_stretches():
    assert plan("flat", 8, 1000).fit == "pad"
    assert plan("ringworld", 80, 80).fit == "stretch"
    assert plan("torus", 8, 120).fit == "stretch"
    assert plan("disc", 100, 200).fit == "pad"


@pytest.mark.parametrize("shape", ["flat", "ringworld", "torus", "disc", "disc-two"])
def test_prepared_foundation_uses_the_same_placement_for_pixels_and_points(tmp_path, shape):
    original = coastline(shape)
    upload = {"data_url": "data:image/png;base64," + b64encode(original).decode(), "name": "original.png",
              "interpretation": {"confirmed": True, "kind": "land-water", "shape": shape,
                                 "crop_frame": False, "complete_world": True}}
    heightfield = _terrain_upload(upload, str(tmp_path))
    prepared = heightfield["preparation"]
    placement = prepared["shape_placement"]
    assert not prepared["report"]["world_completion"]["enabled"]
    assert heightfield["source_bytes"] == original
    with Image.open(BytesIO(heightfield["bytes"])) as image:
        land = np.asarray(image)[..., 0] > 200
    (tmp_path / "source_map_original.png").write_bytes(original)
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(prepared["report"]))
    picture = np.asarray(compose(str(tmp_path)))[..., 0] > 200
    for x, y, expected in ((55, 60, True), (184, 34, True), (162, 97, False)):
        lon, lat = map_point(placement, x / 256 * 360 - 180, 90 - y / 128 * 180)
        assert on_grid(land, lon, lat) == on_grid(picture, lon, lat) == expected
    if shape == "disc-two":
        assert map_point(placement, -90, 0)[1] > 0
        assert map_point(placement, 90, 0)[1] < 0

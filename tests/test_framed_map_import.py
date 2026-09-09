"""Painted-map coastlines survive frame removal, review and terrain transfer."""
import base64
import io
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from world.config import CONFIG
from tests.map_fixtures import framed_painted_map, _png
from world import import_workshop as iw
from world.sphere import Grid
from world.outline_detection import map_content_bounds, segment_land
from world.terrain_import import import_heightfield


def test_detected_frame_is_conservative_and_optional():
    framed, _, bounds = framed_painted_map()
    assert map_content_bounds(framed) == bounds
    assert map_content_bounds(framed[24:280, 32:544]) is None
    ocean_margin = framed.copy()
    ocean_margin[:24] = ocean_margin[280:] = (30, 80, 150)
    assert map_content_bounds(ocean_margin) is None
    assert map_content_bounds(np.full_like(framed, 100)) is None
    raw = _png(framed)
    source = iw.read_source(raw, "painted.png")
    assert source["rgb"].shape[:2] == (256, 512)
    assert source["frame"] == {"bounds": list(bounds), "applied": True}
    full = iw.read_source(raw, "painted.png", crop_frame=False)
    assert full["rgb"].shape == framed.shape
    assert full["frame"]["applied"] is False
    rgba = np.dstack([framed, np.full(framed.shape[:2], 254, np.uint8)])
    assert iw.read_source(_png(rgba), "alpha.png")["rgb"].shape == framed.shape


@pytest.mark.parametrize("with_frame", [False, True])
def test_shaded_water_and_edge_continents_keep_their_geography(with_frame):
    framed, expected, _ = framed_painted_map()
    pixels = framed if with_frame else framed[24:280, 32:544]
    actual, _ = segment_land(pixels)
    if with_frame:
        assert not actual[:20].any()
        assert not actual[:, :28].any()
        actual = actual[24:280, 32:544]
    assert (actual & expected).sum() / expected.sum() > .98
    assert (~actual & ~expected).sum() / (~expected).sum() > .98
    assert actual[10, 190] and actual[245, 190]
    assert not actual[85, 190]  # The lake is water, despite enclosing land.


@pytest.mark.parametrize("crop_frame", [True, False])
def test_preview_source_and_generated_foundation_use_the_same_map_area(tmp_path, crop_frame):
    framed, _, bounds = framed_painted_map()
    raw = _png(framed)
    options = dict(crop_frame=crop_frame, operations=[{"op": "despeckle", "min_cells": 8}],
                   complete_world=False)
    review = iw.inspect(raw, "painted.png", **options)
    assert review["source"]["frame"] == {"bounds": list(bounds), "applied": crop_frame}
    if crop_frame:
        source_raw = base64.b64decode(review["source_data_url"].split(",", 1)[1])
        source = np.asarray(Image.open(io.BytesIO(source_raw)))
        assert np.array_equal(source, framed[24:280, 32:544])
    else:
        assert "source_data_url" not in review
    prepared = iw.prepare_generation(raw, "painted.png", **options)
    assert prepared["report"]["source_frame"] == review["source"]["frame"]
    foundation = tmp_path / "prepared.png"
    foundation.write_bytes(prepared["data"])
    pixels = np.asarray(Image.open(foundation).convert("L"))
    mask_raw = base64.b64decode(review["land_mask_data_url"].split(",", 1)[1])
    mask = np.asarray(Image.open(io.BytesIO(mask_raw)).convert("L")) > 127
    assert np.array_equal(pixels > 127, mask)
    height, width = mask.shape
    cfg = replace(CONFIG, width=width, height=height, out_dir=str(tmp_path),
                  terrain_heightmap_path=str(foundation), terrain_image_mode="heightfield",
                  terrain_sea_level_fraction=.5)
    imported = import_heightfield(cfg, Grid(width, height, cfg.radius_km),
                                  reference_elevation=np.zeros(mask.shape))
    assert np.array_equal(imported.land, mask)

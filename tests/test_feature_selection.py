"""Full-footprint highlights for feature-aware world editing."""

from __future__ import annotations

import base64
import io
import json

import numpy as np
import pytest
from PIL import Image

from world.feature_selection import render_feature_selection
from studio_routes.world_map_reads import get_feature_selection


def _world(tmp_path):
    shape = (5, 8)
    land = np.zeros(shape, dtype=bool)
    land[1:4, 1:4] = True
    land[2, 2:6] = True
    biome = np.zeros(shape, dtype=np.int16)
    biome[land] = 7
    river = np.zeros(shape, dtype=bool)
    river[2, 1:4] = True
    basin = np.zeros(shape, dtype=np.int16)
    basin[river] = 9
    lake_id = np.full(shape, -1, dtype=np.int16)
    lake_id[1, 6:8] = 3
    regions = np.full(shape, -1, dtype=np.int16)
    regions[land] = 0
    np.savez_compressed(
        tmp_path / "world_data.npz",
        elevation=np.zeros(shape, dtype=np.float32), land=land,
        biome_id=biome, is_river=river, drainage_basin_id=basin,
        lake_id=lake_id, physiographic_region=regions,
    )
    (tmp_path / "physiography.json").write_text(json.dumps({
        "regions": [{"id": "phys_0000", "name": "Green March"}],
    }))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "cradles": [{"row": 2, "col": 2}],
        "names": {"cities": {"C1": "Namar"}},
    }))
    return shape


def _pixels(data_url: str):
    header, payload = data_url.split(",", 1)
    assert header == "data:image/png;base64"
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(payload))))


@pytest.mark.parametrize("feature_id,expected", [
    ("hydrology:river:9", 3),
    ("hydrology:lake:3", 2),
    ("terrain:region:phys_0000", 11),
    ("ecology:biome:7:2-2", 11),
    ("terrain:surface:2-2", 11),
    ("civilization:settlement:C1", 1),
])
def test_feature_highlight_selects_the_full_saved_footprint(
        tmp_path, feature_id, expected):
    shape = _world(tmp_path)
    result = render_feature_selection(str(tmp_path), feature_id)
    pixels = _pixels(result["overlay"])
    assert result["feature_id"] == feature_id
    assert result["cell_count"] == expected
    assert pixels.shape == (*shape, 4)
    assert int((pixels[:, :, 3] > 0).sum()) == expected


def test_biome_highlight_uses_anchor_component_not_every_matching_cell(tmp_path):
    _world(tmp_path)
    with np.load(tmp_path / "world_data.npz") as source:
        arrays = {name: source[name] for name in source.files}
    arrays["biome_id"][4, 7] = 7
    np.savez_compressed(tmp_path / "world_data.npz", **arrays)
    result = render_feature_selection(
        str(tmp_path), "ecology:biome:7:2-2")
    assert result["cell_count"] == 11


def test_unknown_or_stale_feature_is_rejected(tmp_path):
    _world(tmp_path)
    with pytest.raises(ValueError, match="cannot be highlighted"):
        render_feature_selection(str(tmp_path), "civilization:realm:2")
    with pytest.raises(ValueError, match="no longer present"):
        render_feature_selection(str(tmp_path), "hydrology:lake:99")


def test_polar_feature_highlight_follows_the_selected_map_projection(tmp_path):
    _world(tmp_path)
    response = get_feature_selection("world", str(tmp_path), {
        "feature_id": ["terrain:region:phys_0000"],
        "projection": ["gott"],
    }, {})
    assert response.status == 200
    pixels = _pixels(response.body["overlay"])
    assert pixels.shape == (4, 8, 4)
    assert pixels[0, 0, 3] == 0
    assert np.count_nonzero(pixels[:, :, 3]) > 0

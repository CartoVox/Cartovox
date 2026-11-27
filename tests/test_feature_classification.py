"""Previewable connected-patch classification edits."""

from __future__ import annotations

import base64
import io
import json

import numpy as np
import pytest
from PIL import Image

from world.feature_classification import build_biome_feature_operation
from world.ui_text import error_body


def _world(tmp_path):
    shape = (5, 8)
    land = np.ones(shape, dtype=bool)
    biomes = np.full(shape, 2, dtype=np.int16)
    biomes[1:4, 2:5] = 7
    np.savez_compressed(
        tmp_path / "world_data.npz", elevation=np.zeros(shape),
        land=land, biome_id=biomes)
    (tmp_path / "world.json").write_text(json.dumps({
        "active_revision": "r0004",
    }))
    return biomes


def _pixels(data_url):
    header, payload = data_url.split(",", 1)
    assert header == "data:image/png;base64"
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(payload))))


@pytest.mark.parametrize("action,changed", [("expand", 12), ("shrink", 8)])
def test_biome_operation_previews_exact_changed_cells(tmp_path, action, changed):
    _world(tmp_path)
    result = build_biome_feature_operation(
        str(tmp_path), "ecology:biome:7:2-3", action,
        expected_revision="r0004")
    operation = result["operation"]
    pixels = _pixels(result["preview_overlay"])
    assert operation["action"] == action
    assert operation["feature_type"] == "biome"
    assert operation["source_biome_id"] == 7
    assert result["summary"]["changed_cells"] == changed
    assert int((pixels[:, :, 3] > 200).sum()) == changed


def test_biome_operation_rejects_stale_revision_and_stale_anchor(tmp_path):
    biomes = _world(tmp_path)
    with pytest.raises(RuntimeError, match="active revision changed"):
        build_biome_feature_operation(
            str(tmp_path), "ecology:biome:7:2-3", "expand",
            expected_revision="r0003")
    biomes[2, 3] = 2
    np.savez_compressed(
        tmp_path / "world_data.npz", elevation=np.zeros(biomes.shape),
        land=np.ones(biomes.shape, dtype=bool), biome_id=biomes)
    with pytest.raises(ValueError, match="no longer present") as raised:
        build_biome_feature_operation(
            str(tmp_path), "ecology:biome:7:2-3", "shrink")
    # The refusal reaches the author in their language.
    assert error_body(raised.value)["i18n"]["error"]["key"] == (
        "The selected biome is no longer present at its anchor")

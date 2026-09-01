"""Durable generated-settlement removal and relocation."""

from __future__ import annotations

import base64
import io
import json

import numpy as np
import pytest
from PIL import Image

from world.feature_civilization import build_settlement_feature_operation
from world.feature_edits import apply_civilization_feature_changes
from world.sphere import Grid


def _world(tmp_path):
    shape = (5, 8)
    land = np.ones(shape, dtype=bool)
    land[4, 7] = False
    suitability = np.linspace(0.1, 0.9, np.prod(shape)).reshape(shape)
    np.savez_compressed(
        tmp_path / "world_data.npz", elevation=np.zeros(shape), land=land,
        suitability=suitability)
    (tmp_path / "world.json").write_text(json.dumps({
        "active_revision": "r0004",
    }))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "cradles": [{"row": 1, "col": 2, "kind": "river valley"}],
        "secondary_centres": [{"row": 2, "col": 3}],
        "towns": [{"row": 1, "col": 6}],
        "names": {"cities": {"C1": "Namar", "s1": "Orda"}},
    }))
    return land


def _pixels(data_url):
    _header, payload = data_url.split(",", 1)
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(payload))))


def test_settlement_move_builds_an_exact_revision_guarded_preview(tmp_path):
    _world(tmp_path)
    result = build_settlement_feature_operation(
        str(tmp_path), "civilization:settlement:C1", "move",
        target_latitude=-36.0, target_longitude=67.5,
        expected_revision="r0004")
    operation = result["operation"]
    assert operation["feature_name"] == "Namar"
    assert operation["feature_role"] == "C1"
    assert (operation["source_row"], operation["source_col"]) == (1, 2)
    assert (operation["target_row"], operation["target_col"]) == (3, 5)
    assert result["summary"]["target_suitability"] is not None
    assert int((_pixels(result["preview_overlay"])[:, :, 3] > 0).sum()) > 2


def test_settlement_move_rejects_stale_water_and_occupied_destinations(tmp_path):
    _world(tmp_path)
    with pytest.raises(RuntimeError, match="active revision changed"):
        build_settlement_feature_operation(
            str(tmp_path), "civilization:settlement:C1", "move",
            target_latitude=-36.0, target_longitude=67.5,
            expected_revision="r0003")
    with pytest.raises(ValueError, match="only be placed on land"):
        build_settlement_feature_operation(
            str(tmp_path), "civilization:settlement:C1", "move",
            target_latitude=-72.0, target_longitude=157.5)
    with pytest.raises(ValueError, match="already occupies"):
        build_settlement_feature_operation(
            str(tmp_path), "civilization:settlement:C1", "move",
            target_latitude=0.0, target_longitude=-22.5)


def test_author_can_place_ranked_settlement_only_on_viable_land(tmp_path):
    _world(tmp_path)
    result = build_settlement_feature_operation(
        str(tmp_path), None, "add", settlement_tier="regional",
        settlement_name="Merewatch",
        target_latitude=-36.0, target_longitude=67.5,
        expected_revision="r0004")
    operation = result["operation"]
    assert operation["action"] == "add"
    assert operation["feature_role"] == "s"
    assert operation["settlement_tier"] == "regional"
    assert operation["author_name"] == "Merewatch"
    assert operation["feature_action_label"] == "Place Merewatch"
    assert result["summary"]["source"] is None
    assert result["summary"]["target_suitability"] >= 0.2
    assert int((_pixels(result["preview_overlay"])[:, :, 3] > 0).sum()) > 1

    with pytest.raises(ValueError, match="at least 20%"):
        build_settlement_feature_operation(
            str(tmp_path), None, "add", settlement_tier="town",
            target_latitude=72.0, target_longitude=-157.5)


def test_auto_rank_uses_suitability_and_major_centre_spacing(tmp_path):
    _world(tmp_path)
    result = build_settlement_feature_operation(
        str(tmp_path), None, "add", settlement_tier="auto",
        target_latitude=-36.0, target_longitude=67.5)
    operation = result["operation"]
    basis = result["summary"]["placement_basis"]
    assert operation["settlement_tier"] == "regional"
    assert operation["feature_role"] == "s"
    assert basis["rule"] == "suitability_and_major_centre_spacing"
    assert basis["resolved_tier"] == "regional"
    assert basis["nearest_major_centre_degrees"] > 0


class _Civilization:
    def __init__(self, land):
        self.land = land
        self.cradles = [{
            "row": 1, "col": 2, "primary": True,
            "nation_realm_id": "brief-1", "port": False,
        }]
        self.secondary = [{"row": 2, "col": 3, "primary": False}]
        self.towns = [{"row": 1, "col": 6, "primary": False}]
        self.port_refreshes = 0

    def _describe(self, index, primary):
        row, col = divmod(index, self.land.shape[1])
        return {"row": row, "col": col, "primary": primary, "port": False}

    def _mark_ports(self):
        self.port_refreshes += 1


def test_civilization_changes_move_and_remove_before_settlement_build(tmp_path):
    land = _world(tmp_path)
    civilization = _Civilization(land)
    grid = Grid(8, 5, 1000.0)
    operations = [{
        "domain": "civilization", "action": "move",
        "feature_type": "settlement",
        "feature_id": "civilization:settlement:C1",
        "feature_role": "C1", "lat": 36.0, "lon": -67.5,
        "target_lat": -36.0, "target_lon": 67.5,
    }, {
        "domain": "civilization", "action": "remove",
        "feature_type": "settlement",
        "feature_id": "civilization:settlement:s1",
        "feature_role": "s1", "lat": 0.0, "lon": -22.5,
    }, {
        "domain": "civilization", "action": "add",
        "feature_type": "settlement",
        "feature_id": "civilization:settlement:author",
        "feature_role": "s", "settlement_tier": "regional",
        "author_name": "Merewatch",
        "lat": -36.0, "lon": 22.5,
        "target_lat": -36.0, "target_lon": 22.5,
    }]
    reports = apply_civilization_feature_changes(
        grid, civilization, operations)
    assert [report["status"] for report in reports] == [
        "applied", "applied", "applied"]
    assert (civilization.cradles[0]["row"],
            civilization.cradles[0]["col"]) == (3, 5)
    assert civilization.cradles[0]["nation_realm_id"] == "brief-1"
    assert len(civilization.secondary) == 1
    assert civilization.secondary[0]["author_placed"] is True
    assert civilization.secondary[0]["author_tier"] == "regional"
    assert civilization.secondary[0]["author_name"] == "Merewatch"
    assert civilization.port_refreshes == 1

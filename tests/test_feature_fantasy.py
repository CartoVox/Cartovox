"""Generated magical regions are first-class, simulation-aware edit targets."""

from __future__ import annotations

import base64
import io
import json
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world.cell_inspector import (
    CELL_RESPONSE_SCHEMA_VERSION, FEATURE_EDIT_ACTIONS, inspect_world_cell,
)
from world.edit_plan import plan
from world.feature_edits import apply_fantasy_feature_changes
from world.feature_fantasy import build_fantasy_feature_operation
from world.feature_selection import render_feature_selection
from world.sphere import Grid
from world.tester_report import _strip_names


def _world(tmp_path):
    shape = (6, 12)
    land = np.ones(shape, dtype=bool)
    values = np.zeros(shape, dtype=np.int16)
    # One generated place can have fragmented geometry (for example floating
    # isles), and all of it must remain one target.
    values[2:4, 2:4] = 4
    values[2, 9] = 4
    intensity = np.zeros(shape, dtype=np.float32)
    intensity[values == 4] = 0.8
    np.savez_compressed(
        tmp_path / "world_data.npz",
        elevation=np.zeros(shape, dtype=np.float32), land=land,
        biome_id=np.ones(shape, dtype=np.int16), fantasy_id=values,
        fantasy_intensity=intensity)
    (tmp_path / "world.json").write_text(json.dumps({
        "active_revision": "r0013",
    }))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "names": {"powers": {"P1": "Aelwen"}},
    }))
    (tmp_path / "atlas_source.json").write_text(json.dumps({
        "schema_version": 2,
        "fantasy": {"regions": [{
            "kind": "feywood", "fantasy_id": 4,
            "name": "Silverwood", "lat": 15.0, "lon": -90.0,
            "area_km2": 500.0, "theme": "fey",
            "why": "deep old forest",
        }], "leylines": []},
    }))
    return shape, land, values, intensity


def _pixels(data_url):
    header, payload = data_url.split(",", 1)
    assert header == "data:image/png;base64"
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(payload))))


def test_magical_region_is_named_selectable_and_highlights_all_fragments(tmp_path):
    shape, _land, _values, _intensity = _world(tmp_path)
    reading = inspect_world_cell(str(tmp_path), 15.0, -105.0)
    feature = next(row for row in reading["editable_features"]
                   if row["type"] == "magical_region")
    assert reading["schema_version"] == CELL_RESPONSE_SCHEMA_VERSION
    assert feature == {
        "id": "fantasy:magical_region:4:2-2",
        "domain": "fantasy",
        "type": "magical_region",
        "name": "Aelwen",
        "detail": "Silverwood",
        "anchor": feature["anchor"],
        "actions": ["select", "remove", "reshape"],
    }
    selected = render_feature_selection(str(tmp_path), feature["id"])
    assert selected["cell_count"] == 5
    assert _pixels(selected["overlay"]).shape == (*shape, 4)


@pytest.mark.parametrize("action", ["remove", "expand", "shrink"])
def test_magical_region_operation_is_revision_guarded_and_exact(tmp_path, action):
    _world(tmp_path)
    result = build_fantasy_feature_operation(
        str(tmp_path), "fantasy:magical_region:4:2-2", action,
        expected_revision="r0013")
    assert result["operation"]["feature_name"] == "Aelwen"
    assert result["operation"]["action"] == action
    assert result["summary"]["selected_cells"] == 5
    assert result["summary"]["changed_cells"] > 0
    assert int((_pixels(result["preview_overlay"])[:, :, 3] > 200).sum()) \
        == result["summary"]["changed_cells"]
    with pytest.raises(RuntimeError, match="active revision changed"):
        build_fantasy_feature_operation(
            str(tmp_path), "fantasy:magical_region:4:2-2", action,
            expected_revision="r0012")


class _Fantasy(SimpleNamespace):
    def _leylines(self):
        self.leyline_refreshes += 1
        return [[self.leyline_refreshes]] if len(self.regions) > 1 else []


def _fantasy(values, intensity):
    return _Fantasy(
        id_map=values.copy(), intensity=intensity.copy(),
        regions=[{
            "kind": "feywood", "fantasy_id": 4,
            "name": "Silverwood", "lat": 15.0, "lon": -90.0,
            "area_km2": 500.0, "radius_km": 100.0, "theme": "fey",
        }],
        themes=["a fey hinterland and the isles above it"],
        leylines=[], leyline_refreshes=0)


def _operation(action):
    return {
        "id": f"edit_fantasy_{action}_123456",
        "domain": "fantasy", "action": action,
        "feature_type": "magical_region",
        "feature_id": "fantasy:magical_region:4:2-2",
        "lat": 15.0, "lon": -105.0,
    }


def test_fantasy_edits_refresh_metadata_and_the_derived_leyline_network(tmp_path):
    shape, land, values, intensity = _world(tmp_path)
    grid = Grid(shape[1], shape[0], 1000.0)
    fantasy = _fantasy(values, intensity)
    before = int((fantasy.id_map == 4).sum())
    report = apply_fantasy_feature_changes(
        grid, land, fantasy, [_operation("expand")])
    assert report[0]["status"] == "applied"
    assert int((fantasy.id_map == 4).sum()) > before
    assert fantasy.regions[0]["area_km2"] > 500.0
    assert fantasy.leyline_refreshes == 1

    fantasy = _fantasy(values, intensity)
    report = apply_fantasy_feature_changes(
        grid, land, fantasy, [_operation("remove")])
    assert report[0]["affected_cells"] == 5
    assert not fantasy.id_map.any()
    assert fantasy.regions == []
    assert fantasy.themes == []
    assert fantasy.leyline_refreshes == 1


def test_edit_capability_matrix_covers_every_generated_feature_family():
    assert FEATURE_EDIT_ACTIONS == {
        # A settlement can also be kept in place through rebuilds.
        "settlement": ("select", "rename", "remove", "reshape", "keep"),
        # A road can be kept on its line through rebuilds.
        "route": ("select", "remove", "reshape", "keep"),
        # A road the author drew (the Road tool): removed as the applied edit
        # it is, reshaped by drawing it again; it is canon, so never "kept".
        "drawn_road": ("select", "remove", "reshape"),
        # A realm can be removed: its capital stops raising a flag.
        "realm": ("select", "rename", "remove", "reshape"),
        "river": ("select", "remove", "reshape", "keep"),
        "lake": ("select", "remove", "reshape", "keep"),
        "natural_region": ("select", "reshape"),
        "relief_region": ("select", "reshape", "remove"),
        "land_biome": ("select", "remove", "reshape"),
        "classification": ("select",),
        "island": ("select", "remove", "reshape"),
        "surface": ("select",),
        "magical_region": ("select", "remove", "reshape"),
        # Landmarks (2026-09-26): a place of power is its region under its
        # name; a story pin is withdrawn as an applied edit; a pass is shown.
        "place_of_power": ("select", "rename", "remove", "reshape"),
        "story_pin": ("select", "remove"),
        # A built island (31c4fb1b): named, or withdrawn as the applied edit
        # it is; it is moved and resized in Edits, not reshaped.
        "built_island": ("select", "rename", "remove"),
        "pass": ("select",),
    }


def test_magical_edit_enters_before_routes_and_is_private_in_reports(tmp_path):
    _world(tmp_path)
    source = open("world/override.py", encoding="utf-8").read()
    apply_at = source.index('feature_edit_report["fantasy"] = apply_fantasy_feature_changes(')
    assert source.index("fant = Fantasy(") < apply_at
    assert apply_at < source.index("settle = Settlements(", apply_at)
    assert plan({"feature_removals": [{
        "domain": "fantasy", "feature_type": "magical_region",
    }]})["needs"]["stage"] == "fantasy"

    reading = inspect_world_cell(str(tmp_path), 15.0, -105.0)
    cleaned = _strip_names(reading)
    feature = next(row for row in cleaned["editable_features"]
                   if row["type"] == "magical_region")
    assert feature["name"] == "Generated magical region"
    assert feature["name_withheld"] is True


def test_dashboard_wires_the_magical_region_preview_endpoint():
    editor = open("web/editor.js", encoding="utf-8").read()
    server = open("studio_routes/world_actions.py", encoding="utf-8").read()
    assert "/feature-fantasy-operation`" in editor
    assert ('"feature-fantasy-operation", post_feature_fantasy_operation'
            in server)
    route = server[server.index("def post_feature_fantasy_operation"):
                   server.index("def post_feature_route_operation")]
    assert "build_fantasy_feature_operation" in route
    assert "record_revision" not in route

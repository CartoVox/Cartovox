"""Height targets share their semantics across the sculptors."""

import numpy as np
import pytest

from studio_routes.world_actions import post_sculpt_levels
from world import flat_world, regional_sculpt, sculpt_height
from tests.node_helpers import run_node
from tests.test_sculpt_engine_parity import STROKE, _assert_same
from tests.test_sculpt_ground_live_parity import STROKE as FINE_PATH
from tests.test_sculpt_ground_live_parity import test_every_painted_continent_tool_matches_the_measurement as check_fine


@pytest.mark.parametrize("mode,expected", [
    ("set", [250, 250, 250]),
    ("raise-to", [250, 250, 500]),
    ("lower-to", [100, 250, 250]),
])
def test_target_applies_on_the_correct_side_and_respects_weight(mode, expected):
    ground = np.array([100.0, 250.0, 500.0])
    delta = sculpt_height.height_gap(ground, mode, 250)
    np.testing.assert_array_equal(ground + delta, expected)
    np.testing.assert_array_equal(ground + delta / 2, (ground + expected) / 2)


@pytest.mark.parametrize("mode", sculpt_height.TARGET_MODES)
def test_target_strokes_match_in_both_live_engines(mode):
    _assert_same([dict(STROKE, tool="raise", height_mode=mode, target_m=-2400)])
    check_fine(dict(tool="lower", path=FINE_PATH, radius_km=70, strength=0.8,
                    height_mode=mode, target_m=250))


def test_new_target_fields_round_trip_and_relative_records_keep_their_shape():
    from world.planar_grid import PlanarGrid

    grid = PlanarGrid(5, 5, 10.0)
    ground = np.full((5, 5), 800.0)
    mark = flat_world.clean_mark({"mode": "raise", "x_km": 0, "y_km": 0,
                                 "radius_km": 10, "height_mode": "lower-to", "target_m": 150})
    assert flat_world.apply_sculpt(grid, ground, [mark])[2, 2] == 150.0
    relative = {"tool": "lower", "path": [[0, 0]], "radius_km": 40}
    before = regional_sculpt.normalise_edit(relative)
    assert regional_sculpt.normalise_edit(dict(relative, height_mode="relative")) == before
    target = regional_sculpt.normalise_edit(dict(relative, height_mode="raise-to", target_m=449.65))
    assert target["height_mode"] == "raise-to" and target["target_m"] == 449.65
    window = {"row0": 88, "col0": 178, "row1": 93, "col1": 183, "factor": 1,
              "dlat": 1, "dlon": 1}
    z = np.full((5, 5), 150.0)
    result = regional_sculpt.apply_edits(z, [target], window, 10, np.full(5, 10.0))
    assert np.max(result) > 150.0
    assert np.min(result) >= 150.0
    assert np.max(result) <= target["target_m"]
    with pytest.raises(ValueError):
        regional_sculpt.normalise_edit(dict(relative, height_mode="set", target_m=float("nan")))


def test_palette_is_bounded_world_author_data_and_reads_do_not_create_it(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()

    def request(folder, **body):
        return post_sculpt_levels(folder.name, str(folder), body, {})

    assert request(first).body == {"levels_m": []}
    assert not list(first.iterdir())
    for level in [0, 100, -20, 100, 200, 300, 400]:
        assert request(first, action="add", level_m=level).status == 200
    assert request(first).body == {"levels_m": [-20, 0, 100, 200, 300, 400]}
    assert request(first, action="add", level_m=500).status == 400
    assert request(first, action="add", level_m="NaN").status == 400
    assert request(second).body == {"levels_m": []}
    assert request(first, action="remove", level_m=0).body == {
        "levels_m": [-20, 100, 200, 300, 400]}


def test_miles_are_only_a_display_conversion_and_river_width_is_opt_in():
    sizes = run_node("""
        const preview = require('./web/sculpt-preview.js');
        const units = require('./web/units.js');
        globalThis.AtlasUnits = {
          convert: (kind, x) => units.convert(kind, x, 'imperial'),
          unit: kind => units.unit(kind, 'imperial'),
        };
        const unit = {};
        const input = {parentElement: {querySelector: () => unit}, dataset: {}};
        preview.measureInput(input, 'distance-km', 16.09344, 0.1, 1500);
        const continent = require('./web/continent-sculpt.js');
        const nodes = [{lat: 0, lon: 0}, {lat: 1, lon: 1}];
        const plain = continent.drawnRecord('river', nodes, {size: 50});
        const valley = continent.drawnRecord('river', nodes,
          {size: 50, riverWidth: preview.readMeasure(input), riverDepth: 12});
        process.stdout.write(JSON.stringify([input.value, unit.textContent, plain.record, valley.record]));
    """)
    assert sizes[:2] == ["10", "mi"]
    assert "valley_width_km" not in sizes[2]
    assert sizes[3]["valley_width_km"] == pytest.approx(16.09344)
    assert sizes[3]["cut_depth_m"] == 12

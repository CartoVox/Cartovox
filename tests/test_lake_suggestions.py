import json
from types import SimpleNamespace

import numpy as np
import pytest

from test_lake_equilibrium import bowls, forcing, rim_runoff
from world.edit_schema import normalise_overrides
from world.feature_edits import configure_hydrology_feature_removals
from world.lake_suggestions import candidates, levels_for_ground, survey
from world.settled_water import solve_with_author_constraints
from world.sphere import Grid


def _saved_world(tmp_path, ground):
    np.savez_compressed(tmp_path / "world_data.npz", elevation=ground.elevation,
                        land=ground.land, lake=np.zeros_like(ground.land),
                        precip_annual=np.full(ground.land.shape, 500.))


def test_suggestions_rank_real_non_overlapping_basins():
    from world.depression_hierarchy import build_hierarchy
    grid = Grid(20, 12, 100.)
    grid.cell_area_km2[:] = 1e-6
    z = np.full((12, 20), -10.)
    z[2:10, 2:18] = 130.
    z[4:7, 4:7] = 10.
    z[4:6, 11:13] = 110.
    z[7:9, 13:15] = 110.
    land = z > 0
    hierarchy = build_hierarchy(grid, z, land)
    rain = np.zeros_like(z)
    rain[7:9, 13:15] = 1500.
    ranked = candidates(hierarchy, z, rain)
    assert [(node.pit, level, len(cells)) for node, level, _, cells in ranked] == [
        (84, 130., 9), (153, 130., 4), (91, 130., 4)]
    assert [score for _, _, score, _ in ranked] == sorted(
        (score for _, _, score, _ in ranked), reverse=True)
    for node, _, _, cells in ranked:
        assert node.spill_to not in cells


def test_fill_record_clamps_round_trips_and_replays(tmp_path):
    ground = bowls()
    _saved_world(tmp_path, ground)
    survey_result = survey(tmp_path)
    (basin,) = survey_result["basins"]
    assert basin["floor_m"] == 1. and basin["max_m"] == 9.
    assert not basin["overflowing"]
    assert basin["overlay"].startswith("data:image/png;base64,")
    (tmp_path / "hydrology_graph.json").write_text(json.dumps({"lakes": [{
        "pit": {"cell": 3 * 16 + 5}, "level_m": 9., "hydrologically_open": True,
    }]}))
    (overflowing,) = survey(tmp_path)["basins"]
    assert overflowing["id"] == basin["id"] and overflowing["overflowing"]
    with pytest.raises(RuntimeError, match="saved world changed"):
        survey(tmp_path, "old", basin["id"], 100.)
    with pytest.raises(ValueError, match="above the basin floor"):
        survey(tmp_path, "legacy", basin["id"], 0.)
    operation = survey(tmp_path, "legacy", basin["id"], 100.)["operation"]
    overrides = normalise_overrides({"feature_removals": [operation]})
    assert normalise_overrides(json.loads(json.dumps(overrides))) == overrides
    (saved,) = overrides["feature_removals"]
    assert saved["level_m"] == 9.
    assert saved["domain"] == "hydrology" and saved["action"] == "fill"
    assert saved["feature_type"] == "lake" and saved["geometry"]["type"] == "Point"
    grid = Grid(16, 8, 100.)
    grid.cell_area_km2[:] = 1e-6

    def solve(operations, source, geometry=ground):
        hydrology = SimpleNamespace()
        configure_hydrology_feature_removals(grid, hydrology, operations)
        assert not hydrology.lake_exclusion_mask.any()
        held = levels_for_ground(grid, geometry.hierarchy, geometry.elevation,
                                 getattr(hydrology, "authored_lake_fills", ()))
        return solve_with_author_constraints(hydrology, geometry, source, held_levels=held)[0]

    dry = forcing(ground)
    filled = solve([saved], dry)
    (pool,) = [p for p in filled.pools if p.painted]
    assert pool.authored_level and pool.level_m == 9. and pool.cells.size == 12
    assert pool.author_exchange_m3 == pytest.approx(12.)
    assert not solve([{**saved, "enabled": False}], dry).depth_m.any()
    assert not solve([], dry).depth_m.any()
    wet = forcing(ground, runoff=rim_runoff(ground, 20.))
    overflows = solve([saved], wet)
    assert overflows.ocean_spill_m3 == pytest.approx(8.)
    held_low = solve([{**saved, "level_m": 3.}], wet)
    assert held_low.depth_m[3, 5] == 2. and held_low.depth_m[3, 9] == 0.
    (pool,) = [p for p in held_low.pools if p.painted]
    assert pool.author_exchange_m3 == pytest.approx(-16.)

    from world.depression_storage import StorageGeometry
    z = ground.elevation.copy()
    z[z == 9.] = 7.
    lowered = StorageGeometry(grid, z, ground.land)
    clamped = solve([saved], dry, lowered)
    (pool,) = [p for p in clamped.pools if p.painted]
    assert pool.level_m == 7.

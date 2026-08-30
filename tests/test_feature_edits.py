"""Author removals modify solved feature state rather than rendered pixels."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from world.feature_edits import (
    anchor_cell,
    apply_biome_feature_removals,
    apply_hydrology_feature_removals,
    plan_biome_feature_change,
    configure_hydrology_feature_removals,
)
from world.sphere import Grid


GRID = Grid(8, 4, 6100.0)


def _operation(domain, feature_type, row, col, **extra):
    return {
        "id": f"edit_{domain}_{feature_type}_1234",
        "domain": domain,
        "feature_type": feature_type,
        "lat": float(GRID.lat_deg[row]),
        "lon": float(GRID.lon_deg[col]),
        **extra,
    }


def test_anchor_replays_on_the_current_grid_and_wraps_longitude():
    assert anchor_cell(GRID, {
        "geometry": {"type": "Point", "coordinates": [382.5, -22.5]},
    }) == (2, 4)


def test_lake_exclusions_are_installed_before_hydrology_routes_flux():
    hydrology = SimpleNamespace()
    operation = _operation("hydrology", "lake", 1, 2)
    configure_hydrology_feature_removals(GRID, hydrology, [operation])
    assert hydrology.lake_exclusion_mask[1, 2]
    hydrology.lake_exclusion_counts[(1, 2)] = 9
    hydrology.is_river = np.zeros((4, 8), dtype=bool)
    hydrology.land = np.ones((4, 8), dtype=bool)
    hydrology.trace_rivers = lambda: None
    report = apply_hydrology_feature_removals(GRID, hydrology, [operation])
    assert report[0]["status"] == "applied"
    assert report[0]["affected_cells"] == 9


def test_river_removal_excludes_only_the_anchored_channel_component():
    river = np.zeros((4, 8), dtype=bool)
    river[1, 1:4] = True
    river[2, 5:7] = True

    class FakeHydrology(SimpleNamespace):
        def trace_rivers(self):
            self.trace_count += 1
            self.is_river = self.is_river & ~self.channel_exclusion_mask

    hydrology = FakeHydrology(
        is_river=river.copy(), land=np.ones_like(river),
        trace_count=0,
    )
    report = apply_hydrology_feature_removals(
        GRID, hydrology, [_operation("hydrology", "river", 1, 2)])
    assert report[0]["status"] == "applied"
    assert report[0]["affected_cells"] == 3
    assert not hydrology.is_river[1, 1:4].any()
    assert hydrology.is_river[2, 5:7].all()
    assert hydrology.trace_count == 1


def test_biome_removal_replaces_only_the_connected_patch_from_its_boundary():
    land = np.ones((4, 8), dtype=bool)
    biomes = np.full((4, 8), 2, dtype=np.int16)
    biomes[1, 2:4] = 7
    biomes[3, 7] = 7  # disconnected patch of the same biome
    biomes[0, 2:4] = 5
    result, report = apply_biome_feature_removals(
        GRID, land, biomes, [_operation("ecology", "biome", 1, 2)])
    assert report[0]["status"] == "applied"
    assert report[0]["previous_biome_id"] == 7
    assert report[0]["replacement_biome_id"] == 2
    assert (result[1, 2:4] == 2).all()
    assert result[3, 7] == 7


def test_biome_patch_can_expand_one_exact_land_ring():
    land = np.ones((4, 8), dtype=bool)
    biomes = np.full((4, 8), 2, dtype=np.int16)
    biomes[1, 2:4] = 7
    operation = _operation(
        "ecology", "biome", 1, 2, action="expand",
        feature_id="ecology:biome:7:1-2")
    planned = plan_biome_feature_change(land, biomes, 1, 2, "expand", 7)
    result, report = apply_biome_feature_removals(
        GRID, land, biomes, [operation])
    assert report[0]["action"] == "expand"
    assert report[0]["affected_cells"] == int(planned["changed"].sum()) == 6
    assert (result[planned["changed"]] == 7).all()


def test_biome_patch_shrink_replaces_only_its_outer_edge():
    land = np.ones((4, 8), dtype=bool)
    biomes = np.full((4, 8), 2, dtype=np.int16)
    biomes[0:3, 2:5] = 7
    operation = _operation(
        "ecology", "biome", 1, 3, action="shrink",
        feature_id="ecology:biome:7:1-3")
    result, report = apply_biome_feature_removals(
        GRID, land, biomes, [operation])
    assert report[0]["action"] == "shrink"
    assert report[0]["affected_cells"] == 8
    assert result[1, 3] == 7
    assert (result[0, 2:5] == 2).all()


def test_biome_patch_edit_does_not_move_to_a_new_anchor_classification():
    land = np.ones((4, 8), dtype=bool)
    biomes = np.full((4, 8), 2, dtype=np.int16)
    operation = _operation(
        "ecology", "biome", 1, 2, action="expand",
        feature_id="ecology:biome:7:1-2")
    result, report = apply_biome_feature_removals(
        GRID, land, biomes, [operation])
    np.testing.assert_array_equal(result, biomes)
    assert report[0]["status"] == "unmatched"


def test_disabled_and_stale_operations_leave_feature_state_unchanged():
    river = np.zeros((4, 8), dtype=bool)

    class FakeHydrology(SimpleNamespace):
        def trace_rivers(self):
            raise AssertionError("unchanged features must not be retraced")

    disabled = _operation("hydrology", "river", 1, 1, enabled=False)
    stale = _operation("hydrology", "river", 1, 1)
    reports = apply_hydrology_feature_removals(
        GRID, FakeHydrology(is_river=river, land=np.ones_like(river)),
        [disabled, stale])
    assert len(reports) == 1
    assert reports[0]["status"] == "unmatched"

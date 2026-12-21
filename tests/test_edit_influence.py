"""How far an edit reaches (world/edit_influence.py), on a small saved world drawn by hand.

Eight river systems share one continent side by side, each a band of ten
columns draining to the coast; the seventh holds a lake. The winds blow
steadily from the west. Water is followed exactly, whole basins at a time; climate is followed
downwind to the decay length and no farther; and the decision is "local"
only for an edit that reaches a small part of the land.
"""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from world import edit_influence
from world.edit_influence import CLIMATE_DECAY_KM, LOCAL_LAND_SHARE, analyse
from world.sphere import Grid, jump_flood_distance

W, H, RADIUS = 144, 72, 6371.0


def _lat(row):
    return 90.0 - (row + 0.5) * 180.0 / H


def _lon(col):
    return -180.0 + (col + 0.5) * 360.0 / W


@pytest.fixture
def world(tmp_path):
    rows, cols = np.indices((H, W))
    land = (rows >= 16) & (rows < 40) & (cols >= 30) & (cols < 110)
    elevation = np.where(land, 300.0 + 4.0 * np.minimum(cols - 30, 110 - cols), -3000.0)
    basin = np.where(land, (cols - 30) // 10 + 1, 0).astype(np.int32)
    # Lakes and hollows are numbered from 0, as the hydrology numbers them;
    # -1 is none. The one lake is lake 0.
    lake = np.full((H, W), -1, dtype=np.int32)
    lake[26:29, 90:94] = 0
    wind_u = np.full((H // 2, W // 2), 8.0, dtype=np.float16)
    wind_v = np.zeros((H // 2, W // 2), dtype=np.float16)
    fields = {
        "elevation": elevation.astype(np.float32), "land": land,
        "drainage_basin_id": basin, "lake_id": lake, "depression_id": lake.copy(),
        "temp_warmest": np.where(land, 24.0, 18.0).astype(np.float32),
        "ice_fraction": np.zeros((H, W), dtype=np.float32),
    }
    for season in ("midwinter", "spring", "midsummer", "autumn"):
        fields[f"season_{season}_wind_u"] = wind_u
        fields[f"season_{season}_wind_v"] = wind_v
    np.savez(tmp_path / "world_data.npz", **fields)
    (tmp_path / "world_config.json").write_text(json.dumps({
        "radius_km": RADIUS, "lapse_rate_c_per_km": 6.5, "width": W, "height": H}))
    (tmp_path / "overrides.json").write_text(json.dumps({}))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "towns": [{"row": 27, "col": 50, "lat": _lat(27), "lon": _lon(50)},
                  {"row": 27, "col": 100, "lat": _lat(27), "lon": _lon(100)}]}))
    return tmp_path


def _hill(row, col, *, delta=800.0, radius=150.0, **extra):
    return {"elevation_nudges": [{"id": f"edit_hill_{row}_{col}", "lat": _lat(row),
                                  "lon": _lon(col), "radius_km": radius, "mode": "delta",
                                  "delta_m": delta, "strength": 1.0, **extra}]}


def _influence(world, edits):
    return analyse(str(world), {}, edits, check_saved_ground=False)


def _basins(world):
    with np.load(world / "world_data.npz") as saved:
        return saved["land"], saved["drainage_basin_id"]


def test_water_is_the_whole_basins_the_edit_and_its_rain_reach(world):
    result = _influence(world, _hill(27, 45, radius=80.0))
    land, basin = _basins(world)
    reached = result.masks["height"] | result.masks["climate"]
    grown = reached.copy()
    for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
        grown |= np.roll(reached, shift, axis=axis)
    expected = np.isin(basin, np.unique(basin[grown & land & (basin > 0)])) & land
    # Whole basins, each down to its coast; none the edit and its rain miss.
    assert np.array_equal(result.masks["water"] & land, expected)
    assert not result.masks["water"][:, :40].any()


def test_a_valley_cut_across_a_divide_reaches_both_basins(world):
    result = _influence(world, {"region_briefs": [{
        "id": "region_cut", "shape": "rect", "lat": _lat(27), "lon": _lon(70),
        "lat_span_deg": 3.0, "lon_span_deg": 4.0, "text": "a walled town"}]})
    land, basin = _basins(world)
    assert np.array_equal(result.masks["water"] & land, (basin == 4) | (basin == 5))
    assert result.report["components"]["water"]["basins"] == 2


def test_a_hollow_in_a_lake_brings_in_the_lake(world):
    result = _influence(world, _hill(27, 91, delta=-200.0, radius=60.0))
    assert result.masks["water"][26:29, 90:94].all()
    assert any("lake" in reason for reason in result.report["components"]["water"]["reasons"])


def test_a_wide_high_barrier_cannot_hold_the_climate_beyond_the_plume(world):
    # The same height on a single coarse cell still uses the window.
    assert _influence(world, _hill(27, 103, delta=1500., radius=60.)).local
    ridge = _hill(27, 103, delta=1500., radius=180.)
    ridge["elevation_nudges"][0].update(
        mode="stroke", tool="raise",
        path=[dict(lat=_lat(r), lon=_lon(103)) for r in (24, 30)])
    result = _influence(world, ridge)
    assert "climate_barrier" in {row["code"] for row in result.report["blockers"]}
    assert not result.local


def test_climate_reaches_downwind_to_the_decay_length_and_no_farther(world):
    result = _influence(world, _hill(27, 45, radius=60.0))
    grid = Grid(W, H, RADIUS)
    climate = result.masks["climate"]
    changed = np.abs(result.delta) >= edit_influence.CLIMATE_MIN_HEIGHT_M
    distance, _ = jump_flood_distance(grid, changed)
    cell_km = math.pi * RADIUS / H
    # The plume, the fan of the storm tracks and its one dilation stay inside
    # the decay length plus the dilation's reach and a cell of rounding.
    assert distance[climate].max() <= CLIMATE_DECAY_KM + 200.0 + 2 * cell_km
    cols = np.nonzero(climate.any(axis=0))[0]
    centre = 45
    # Downwind (east) it reaches far; upwind only the cells beside the hill.
    assert cols.max() - centre > 0.8 * CLIMATE_DECAY_KM / (2 * math.pi * RADIUS / W
                                                         * math.cos(math.radians(_lat(27))))
    assert centre - cols.min() < 0.5 * (cols.max() - centre)


def test_towns_in_the_footprint_are_named_and_the_rest_are_not(world):
    result = _influence(world, _hill(27, 45, radius=80.0))
    towns = result.report["components"]["settlements"]["places"]
    assert [(town["row"], town["col"]) for town in towns] == [(27, 50)]


def test_a_small_edit_is_local_and_a_large_one_is_full(world):
    small = _influence(world, {"region_briefs": [{
        "id": "region_town", "shape": "circle", "lat": _lat(27), "lon": _lon(35),
        "radius_km": 100.0, "text": "a walled town"}]})
    assert small.report["decision"] == "local"
    assert small.report["share_of_land"] < LOCAL_LAND_SHARE
    large = _influence(world, _hill(27, 70, delta=-400.0, radius=120.0, aspect=3,
                                    bearing_deg=90))
    assert large.report["decision"] == "full"
    assert [row["code"] for row in large.report["blockers"]] == ["too_large"]


def test_the_sea_floor_a_sculpt_moves_is_in_the_water_footprint(world):
    # The local rebuild wears the edit inside the water footprint and keeps
    # the saved ground outside it: sea floor the sculpt raises far offshore
    # must be in it, or the rebuild loses it and falls back to a whole one.
    result = _influence(world, _hill(17, 45, delta=800.0, radius=700.0))
    land, _basin = _basins(world)
    offshore = result.masks["height"] & ~land
    offshore[14:] = False
    assert offshore.any()
    assert not (result.masks["height"] & ~result.masks["water"]).any()


def test_an_edit_that_moves_the_coast_far_is_full(world):
    result = _influence(world, _hill(16, 45, delta=-2500.0, radius=700.0))
    assert result.report["decision"] == "full"
    assert "coast" in [row["code"] for row in result.report["blockers"]]


def test_a_bay_cut_into_the_coast_does_not_need_the_whole_planet(world):
    # The coast moves on a cell or two and no landmass or sea is made or
    # closed: the ocean currents a local rebuild holds stand
    # (docs/scientific-evidence/local-coasts-2-2026-11-11).
    result = _influence(world, _hill(16, 45, delta=-2500.0, radius=150.0))
    assert "coast" not in [row["code"] for row in result.report["blockers"]]
    assert any("the coast moves on" in reason
               for reason in result.report["components"]["water"]["reasons"])


def test_an_earlier_terrain_edit_changed_is_full(world):
    stored = _hill(27, 45, radius=60.0)
    changed = json.loads(json.dumps(stored))
    changed["elevation_nudges"][0]["delta_m"] = 900.0
    result = analyse(str(world), stored, changed, check_saved_ground=False)
    assert [row["code"] for row in result.report["blockers"]] == ["replay"]


def test_a_built_ground_region_reaches_its_basin_and_no_climate(world):
    edits = {"region_briefs": [{"id": "region_city", "shape": "circle", "lat": _lat(27),
                                "lon": _lon(95), "radius_km": 150.0,
                                "text": "a great walled city"}]}
    result = _influence(world, edits)
    land, basin = _basins(world)
    assert not result.masks["climate"].any()
    assert np.array_equal(result.masks["water"] & land, basin == 7)
    assert result.masks["built"].any()


def test_living_history_is_marked_out_of_date_not_run(world):
    (world / "history_run.json").write_text("{}")
    result = _influence(world, _hill(27, 45, radius=60.0))
    assert result.report["components"]["living_history"]["out_of_date"] is True


def test_a_new_river_line_rebuilds_locally_and_a_moved_one_in_full(world):
    line = {"id": "edit_line_0001", "domain": "hydrology", "action": "draw",
            "feature_type": "river", "points": [[_lon(60), _lat(20)], [_lon(60), _lat(36)]]}
    # A local rebuild runs the erosion passes, so a new line cuts its valley.
    added = _influence(world, {"feature_removals": [line]})
    assert "valley" not in {row["code"] for row in added.report.get("blockers", [])}
    assert added.masks["water"][20:36, 60].all()
    # A renamed line cuts the same valley.
    renamed = analyse(str(world), {"feature_removals": [line]},
                      {"feature_removals": [dict(line, feature_name="Silverrun")]},
                      check_saved_ground=False)
    assert "valley" not in {row["code"] for row in renamed.report.get("blockers", [])}
    # A moved, switched-off or removed line left its valley in the saved ground.
    moved = dict(line, points=[[_lon(62), _lat(20)], [_lon(62), _lat(36)]])
    for effective in ([moved], [dict(line, enabled=False)], []):
        blocked = analyse(str(world), {"feature_removals": [line]},
                          {"feature_removals": effective}, check_saved_ground=False)
        assert "valley" in {row["code"] for row in blocked.report["blockers"]}
    # With no erosion passes there is no valley.
    config = json.loads((world / "world_config.json").read_text())
    (world / "world_config.json").write_text(json.dumps(dict(config, erosion_passes=0)))
    still = analyse(str(world), {"feature_removals": [line]}, {"feature_removals": [moved]},
                    check_saved_ground=False)
    assert "valley" not in {row["code"] for row in still.report.get("blockers", [])}


def test_a_captured_river_brings_in_its_old_and_new_course_and_the_lakes_on_them():
    from world.edit_influence import captured_courses
    shape = (6, 8)
    index = np.arange(48).reshape(shape)
    # Two rivers run east to the sea, in rows 1 and 4; a lake lies on row 4.
    saved = np.full(shape, -1, dtype=np.int64)
    for row in (1, 4):
        saved[row, :-1] = index[row, 1:]
    lakes = np.full(shape, -1, dtype=np.int64)
    lakes[4, 5:7] = lakes[5, 6] = 0
    # The edit turns the first river south at column 2, into the second.
    rebuilt = saved.copy()
    rebuilt[1, 2], rebuilt[2, 2], rebuilt[3, 2] = index[2, 2], index[3, 2], index[4, 2]
    courses = captured_courses(saved, rebuilt, (lakes, lakes))
    expected = np.zeros(shape, dtype=bool)
    expected[1, 2:] = True                   # the old course, down to the sea
    expected[2:4, 2] = True                  # the new channel
    expected[4, 2:] = True                   # and on down the river it joined
    expected[5, 6] = True                    # the whole lake on it
    assert np.array_equal(courses, expected)
    # Upstream of the turn, and the second river above the join, are not reached.
    assert not courses[1, :2].any() and not courses[4, :2].any()
    # A tributary sized down to its confluence on the captured river is taken
    # whole; a reach elsewhere is not.
    tributary = {"path": np.array([index[5, 0], index[5, 1], index[4, 2]])}
    elsewhere = {"path": np.array([index[0, 0], index[0, 1]])}
    with_reaches = captured_courses(saved, rebuilt, (lakes, lakes), ([elsewhere], [tributary]))
    assert np.array_equal(with_reaches & ~expected, np.isin(index, tributary["path"]) & ~expected)
    assert with_reaches[5, 0] and with_reaches[5, 1] and not with_reaches[0, :2].any()
    # Nothing turned, nothing captured.
    assert not captured_courses(saved, saved, (lakes, lakes), ([tributary],)).any()


def test_a_captured_course_widens_the_footprint_and_its_towns(world):
    result = _influence(world, _hill(27, 45, radius=80.0))
    land, _basin = _basins(world)
    grid = Grid(W, H, RADIUS)
    before = {key: mask.copy() for key, mask in result.masks.items()}
    share = result.report["share_of_land"]
    # Nothing new: nothing changes.
    assert not result.widen(str(world), grid, land, before["ground"]).any()
    assert result.report["share_of_land"] == share
    course = np.zeros((H, W), dtype=bool)
    course[27, 95:110] = True                # a river turned into the far basin
    added = result.widen(str(world), grid, land, course)
    assert np.array_equal(added, course & ~before["ground"]) and added.any()
    for key in ("water", "ground"):
        assert np.array_equal(result.masks[key], before[key] | course), key
    assert np.array_equal(result.masks["climate"], before["climate"])
    report = result.report
    assert report["share_of_land"] > share
    assert report["share_of_land"] == report["components"]["ground"]["share_of_land"]
    assert report["components"]["water"]["captured"]["cells"] == int(added.sum())
    towns = report["components"]["settlements"]["places"]
    assert [(town["row"], town["col"]) for town in towns] == [(27, 50), (27, 100)]
    # A second widening (the ground a repair moved) adds to the record; it
    # held only the last one's cells, 3 where the rebuild took in 7.
    beside = np.zeros((H, W), dtype=bool)
    beside[30, 95:98] = True
    more = result.widen(str(world), grid, land, beside, reason="the ground the repair moved")
    assert more.any() and not (more & added).any()
    assert report["components"]["water"]["captured"]["cells"] == int((added | more).sum())


def test_a_plate_motion_refuses_a_local_rebuild_and_says_why(world):
    """A plate turned with the Plate motion tool reaches every boundary of
    the plate: it moves no ground the sculpt pass reads, and the rebuild runs
    from the tectonics, never locally (world/plate_motion.py)."""
    result = _influence(world, {"elevation_nudges": [{
        "id": "edit_plate_turn_01", "mode": "plate_motion", "plate": 0,
        "bearing_deg": 90.0, "speed_cm_yr": 5.0, "lat": _lat(27), "lon": _lon(50)}]})
    assert result.report["decision"] == "full"
    (blocker,) = [row for row in result.report["blockers"] if row["code"] == "plate_motion"]
    assert "every boundary of that plate" in blocker["reason"]
    assert not result.masks["height"].any()


def test_a_described_mountain_range_is_built_from_the_plates_up(world):
    """A region brief's mountains are a mountain guide's marks
    (world/region_briefs.py): the tectonics build them, never a local rebuild."""
    result = _influence(world, {"region_briefs": [{
        "id": "spine", "shape": "circle", "lat": _lat(27), "lon": _lon(50),
        "radius_km": 300.0, "text": "a range of mountains"}]})
    assert result.report["decision"] == "full"
    assert "mountain_guide" in {row["code"] for row in result.report["blockers"]}


def test_barrier_preflight_requires_persistent_trades_and_limits_their_reach():
    grid = Grid(720, 360, 6371.)
    height = np.zeros((360, 720))
    height[170:180, 20:24] = 1500.
    easterlies = np.full_like(height, -4.)
    winds = [(easterlies, np.zeros_like(height))] * 4
    config = dict(hadley_edge_deg=31., world_shape="globe", spin_orbit_resonance="none")

    def blocked(year=winds, **changes):
        return edit_influence._needs_global_rain(grid, height, year, {**config, **changes})

    assert not blocked()
    westerlies = np.full_like(height, 4.)
    assert not blocked([(westerlies, np.zeros_like(height))] * 4)
    assert blocked(winds[:1])
    assert blocked(winds[:3] + [(-easterlies, winds[0][1])])
    assert blocked(spin_orbit_resonance="1:1")
    assert blocked(rotation_direction="retrograde")
    height[170:180, 24:28] = 1500.
    assert blocked()
    height[:, 24:] = 0.
    height *= 2
    assert blocked()
    height[:] = 0.
    height[90:100, 20:26] = 1500.
    assert blocked()

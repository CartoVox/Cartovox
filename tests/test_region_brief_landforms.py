"""New description words act through existing authoring tools, with honest water limits."""
import numpy as np
import pytest

from world.override import apply_elevation_nudges
from world.region_briefs import (
    describe_regions, explain, read_description, region_mask, terrain_operations,
    wetland_field,
)
from world.sphere import Grid


def region(text, **extra):
    return dict(id="landform", shape="circle", lat=0., lon=20., radius_km=1200.,
                text=text, **extra)


@pytest.mark.parametrize("words,kind,terrain", [
    ("rolling hills", "Hills", "hills"), ("hilly", "Hills", "hills"),
    ("a lake", "Lake", "lake"), ("a deep lake", "Lake", "deep_lake"),
    ("a great inland sea", "Inland sea", "lake"),
    ("inland seas", "Inland sea", "lake"), ("a river delta", "Delta", "lowland"),
])
def test_landform_words_are_read_and_explain_their_actual_effect(words, kind, terrain):
    reading = read_description(words)
    assert reading["kind"] == kind and reading["terrain"] == terrain
    assert not reading["unread"]
    if kind in {"Lake", "Inland sea"}:
        assert "water still depends" in explain(reading)
    if kind == "Delta":
        assert "delta built out into the sea" in explain(reading)
        assert "distributaries" in explain(reading) and reading["delta"]


@pytest.mark.parametrize("text", ["hills", "lake", "deep lake", "great inland sea", "delta"])
def test_new_landforms_preserve_the_sea_coast_and_ground_outside_the_shape(text):
    grid = Grid(360, 180, 6371.)
    before = np.where(grid.lon2d_deg < 20., -1200., 2000.)
    brief = region(text)
    # Hills are a mountain guide's marks; the brush that stamps them, for
    # ground a guide cannot build on, keeps the coast too.
    operations = terrain_operations([brief], mountain_guide=False)
    after = apply_elevation_nudges(grid, before, operations)
    inside = region_mask(grid, brief)
    np.testing.assert_array_equal(after[~inside], before[~inside])
    np.testing.assert_array_equal(after[before < 0.], before[before < 0.])
    assert (after[before > 0.] > 0.).all()
    assert np.isfinite(after).all() and np.any(after != before)
    if text == "hills":
        assert 0. < (after - before).max() <= 250.
    else:
        assert (after[before > 0.] <= before[before > 0.]).all()


def test_a_deep_lake_cuts_a_deeper_basin_without_turning_it_into_ocean():
    grid = Grid(180, 90, 6371.)
    before = np.full((grid.h, grid.w), 2000.)
    shallow = apply_elevation_nudges(grid, before, terrain_operations([region("lake")]))
    deep = apply_elevation_nudges(grid, before, terrain_operations([region("deep lake")]))
    assert deep.min() == pytest.approx(800.)
    assert shallow.min() == pytest.approx(1600.)
    low = np.full(before.shape, 100.)
    after = apply_elevation_nudges(grid, low, terrain_operations([region("deep lake")]))
    assert after.min() > 0.


@pytest.mark.parametrize("text", ["hills", "lake", "deep lake", "delta"])
def test_polygon_landforms_follow_concave_corners_across_the_seam(text):
    grid = Grid(360, 180, 6371.)
    points = [{"lat": 8., "lon": 170.}, {"lat": 8., "lon": -170.},
              {"lat": 0., "lon": -170.}, {"lat": 0., "lon": 180.},
              {"lat": -8., "lon": 180.}, {"lat": -8., "lon": 170.}]
    brief = dict(id="seam", shape="polygon", lat=0., lon=180., points=points, text=text)
    before = np.full((grid.h, grid.w), 2000.)
    after = apply_elevation_nudges(grid, before, terrain_operations([brief], mountain_guide=False))
    inside = region_mask(grid, brief)
    assert inside[:, :10].any() and inside[:, -10:].any()
    np.testing.assert_array_equal(after[~inside], before[~inside])
    assert (after[inside] != before[inside]).all()


def test_a_delta_requests_marsh_inside_the_shape_and_is_kept_as_authored_canon():
    from world.biomes import WETLAND_WISHES
    grid = Grid(180, 90, 6371.)
    brief = region("a delta where old ships rest")
    wishes = wetland_field(grid, [brief])
    inside = region_mask(grid, brief)
    assert np.all(wishes[inside] == WETLAND_WISHES.index("marsh") + 1)
    assert not wishes[~inside].any()
    entry, = describe_regions(grid, [brief])
    assert entry["kind"] == "Delta" and entry["custom_lore"] == brief["text"]
    assert "ships" in entry["region_brief"]["unread"]


def test_disabled_regions_and_unrecognised_words_do_not_move_ground():
    assert terrain_operations([dict(region("deep lake"), enabled=False)]) == []
    assert terrain_operations([region("old sorrow")]) == []
    reading = read_description("a hillock beside lakewood")
    assert not reading["understood"] and "lakewood" in reading["unread"]


@pytest.mark.parametrize("text,tool", [("hills", "mountain_guide"), ("deep lake", "canyon"),
                                       ("great inland sea", "canyon"), ("delta", "flatten")])
def test_the_reading_endpoint_returns_the_same_edits_the_rebuild_will_apply(text, tool):
    from studio_routes.create import post_described_region_reading
    brief = region(text)
    result = post_described_region_reading({"text": text, "region": brief})
    assert result.status == 200
    assert result.body["terrain_operations"] == terrain_operations([brief])
    operation = result.body["terrain_operations"][0]
    assert operation.get("tool", operation["mode"]) == tool
    assert result.body["reading"] == explain(read_description(text), brief)


@pytest.mark.parametrize("text,tool,unused_promise", [
    ("hills around a deep lake", "mountain_guide", "a deeper inland basin"),
    ("a lake among hills", "canyon", "hill country the plates raise"),
    ("a mountain lake", "mountain_guide", "an inland basin"),
])
def test_competing_landforms_say_only_the_first_terrain_is_shaped(text, tool, unused_promise):
    reading = read_description(text)
    said = explain(reading)
    assert "only the first terrain instruction" in said
    assert unused_promise not in said
    operation, = terrain_operations([region(text)])
    assert operation.get("tool", operation["mode"]) == tool


def test_a_delta_polygon_keeps_its_corners_when_another_kind_is_named_first():
    points = [{"lat": 0., "lon": 0.}, {"lat": 10., "lon": 0.},
              {"lat": 0., "lon": 10.}]
    brief = dict(id="delta", shape="polygon", lat=0., lon=0., points=points,
                 text="forest on a delta")
    reading = read_description(brief["text"])
    assert reading["kind"] == "Forest" and reading["terrain"] == "lowland"
    operation, = terrain_operations([brief])
    assert operation["fill"] == "polygon" and operation["path"] == points


def test_the_new_basin_can_hold_solved_water_but_does_not_invent_it():
    from world.depression_storage import StorageGeometry
    from world.lake_equilibrium import AnnualForcing, solve_equilibrium
    grid = Grid(72, 36, 6371.)
    before = np.where(np.abs(grid.lat2d_deg) < 45., 2000., -1000.)
    after = apply_elevation_nudges(grid, before, terrain_operations([region("deep lake")]))
    land = after > 0.
    geometry = StorageGeometry(grid, after, land)
    zeros = np.zeros(after.size)
    dry = solve_equilibrium(geometry, AnnualForcing(zeros, zeros, zeros, zeros))
    assert not dry.depth_m.any()
    runoff = np.where(land, 1., 0.).ravel()
    wet = solve_equilibrium(geometry, AnnualForcing(runoff, zeros, zeros, zeros))
    assert (wet.depth_m > 0.).any()
    assert not wet.depth_m[~land].any()

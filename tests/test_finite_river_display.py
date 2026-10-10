"""Native river ink is a reversible policy over unchanged water evidence."""
from dataclasses import replace
from types import SimpleNamespace
import hashlib
import numpy as np
import pytest

from tests.test_finite_water_state import session
from world.finite_channel_graph import channel_graph_water_cycle
from world.finite_river_display import select_river_display, finite_river_overlay, _edge_segments, _shore_fraction
from world.render import _river_overlay
from world.sphere import Grid


def inputs():
    s = session(); state, _ = s.advance(s.start(), steps=12)
    return s, state, channel_graph_water_cycle(s, state)


def all_ink(s, graph, interval=11, **kwargs):
    return select_river_display(s, graph, interval, minimum_drainage_km2=0.,
        minimum_source_cells=0., minimum_convergence=0., minimum_mean_discharge_m3s=0., **kwargs)


def grid_for(s):
    shape = s.geometry.land.shape; grid = Grid(shape[1], shape[0], s.geometry.grid_inputs['radius_km'])
    for name, value in s.geometry.grid_inputs.items(): setattr(grid, name, value)
    return grid


def hydro_for(s, display):
    water = display.endpoint_depth_m > 0
    return SimpleNamespace(elev=s.geometry.elevation, land=s.geometry.land, water=water,
        lake=water.copy(), salt_pan=np.zeros(water.shape, dtype=bool),
        finite_river_display=display, finite_water_context_sha256=s.context_sha256,
        channel_exclusion_mask=display.excluded_mask)


def test_display_preserves_source_arrays_and_actual_rates_with_endpoint_clips():
    s, state, graph = inputs(); before = graph.runoff_volume_m3.copy(); spills = graph.spill_volume_m3.copy()
    display = all_ink(s, graph)
    assert len(display.edges) > 0
    np.testing.assert_array_equal(display.edges, graph.edges[display.edge_indices])
    np.testing.assert_array_equal(display.mean_discharge_m3s, graph.edge_discharge_m3s(11)[display.edge_indices])
    first, second = display.edges.T
    assert not display.endpoint_depth_m.ravel()[first].any()
    assert (display.end_fraction > 0).all() and (display.end_fraction <= 1).all()
    for a, b, fraction in zip(first, second, display.end_fraction):
        if display.endpoint_depth_m.ravel()[b] > 0:
            head = s.geometry.elevation.ravel()[b] + display.endpoint_depth_m.ravel()[b]
            endpoint = s.geometry.elevation.ravel()[a] + (s.geometry.elevation.ravel()[b] - s.geometry.elevation.ravel()[a]) * fraction
            assert endpoint == pytest.approx(head, rel=1e-14, abs=1e-14)
    np.testing.assert_array_equal(graph.runoff_volume_m3, before)
    np.testing.assert_array_equal(graph.spill_volume_m3, spills)
    np.testing.assert_array_equal(state.depth_m, display.endpoint_depth_m)
    for name in ('edge_indices', 'edges', 'end_fraction', 'mean_discharge_m3s',
                 'drawing_source_area_m2', 'drawing_source_cells', 'drawing_convergence', 'excluded_mask'):
        assert not getattr(display, name).flags.writeable


def test_thresholds_change_ink_without_altering_physical_graph():
    s, _, graph = inputs(); low = all_ink(s, graph)
    high = select_river_display(s, graph, 11, minimum_mean_discharge_m3s=1e20)
    assert low.edges.size and not high.edges.size
    assert graph.edges.size and graph.spill_volume_m3.any()
    assert high.selection_policy['minimum_mean_discharge_m3s'] == 1e20


def test_excluded_ground_only_hides_ink_and_copies_the_author_mask():
    s, _, graph = inputs(); full = all_ink(s, graph)
    blocked = np.zeros(s.geometry.land.shape, dtype=bool)
    blocked.ravel()[full.edges[0, 0]] = True
    hidden = all_ink(s, graph, excluded=blocked)
    expected = full.edge_indices[~blocked.ravel()[full.edges[:, 0]] & ~blocked.ravel()[full.edges[:, 1]]]
    np.testing.assert_array_equal(hidden.edge_indices, expected)
    assert hidden.selection_policy['excluded_sha256'] == hashlib.sha256(blocked.tobytes()).hexdigest()
    blocked[:] = True
    assert not hidden.excluded_mask.all()


def test_shoreline_fraction_uses_actual_head_and_datum_without_water_paint():
    s, _, _ = inputs(); g = s.geometry
    # Native dry floor9m -> lake floor1m at head5m has half its sampled segment dry.
    depth = np.zeros(g.land.shape); depth[3:5, 5:7] = 4.
    fractions = _shore_fraction(g, depth, np.array([[2 * 16 + 5, 3 * 16 + 5]], dtype='<i8'))
    np.testing.assert_array_equal(fractions, [.5])
    # Ocean bathymetry-10m, prescribed surface0m, dry shore9m.
    ocean = _shore_fraction(g, depth, np.array([[1 * 16 + 3, 0 * 16 + 3]], dtype='<i8'))
    assert ocean[0] == pytest.approx(9 / 19)


@pytest.mark.parametrize('first,second', [(8, 15), (15, 8), (0, 4), (32, 36)])
def test_seam_and_polar_segments_never_draw_across_the_world(first, second):
    pieces = _edge_segments(first, second, 1., 8, 5)
    assert len(pieces) == 2
    for start, end in pieces:
        assert abs(start[0] - end[0]) <= 1.
        assert 0 <= start[0] <= 8 and 0 <= end[0] <= 8
        assert 0 <= start[1] <= 5 and 0 <= end[1] <= 5


def test_native_renderer_consumes_display_and_refuses_mixed_legacy_water():
    s, _, graph = inputs(); display = all_ink(s, graph); grid = grid_for(s); hydro = hydro_for(s, display)
    expected = finite_river_overlay(grid, display, target=(320, 160))
    actual = _river_overlay(grid, hydro, SimpleNamespace(), target=(320, 160))
    np.testing.assert_array_equal(np.asarray(actual), np.asarray(expected))
    assert np.asarray(actual)[..., 3].any()
    hydro.water = ~hydro.water
    with pytest.raises(ValueError, match='matching terrain, water endpoint and context'):
        _river_overlay(grid, hydro, SimpleNamespace())


@pytest.mark.parametrize('field', ['elev', 'land', 'lake', 'context', 'excluded'])
def test_renderer_refuses_stale_terrain_lake_context_or_author_exclusions(field):
    s, _, graph = inputs(); display = all_ink(s, graph); grid = grid_for(s); hydro = hydro_for(s, display)
    if field == 'elev': hydro.elev = hydro.elev + 1.
    elif field == 'land': hydro.land = ~hydro.land
    elif field == 'lake': hydro.lake = ~hydro.lake
    elif field == 'context': hydro.finite_water_context_sha256 = 'another source clock'
    else: hydro.channel_exclusion_mask = ~hydro.channel_exclusion_mask
    with pytest.raises(ValueError, match='matching terrain, water endpoint and context'):
        _river_overlay(grid, hydro, SimpleNamespace())


def test_renderer_refuses_same_shape_grid_with_different_native_metrics():
    s, _, graph = inputs(); display = all_ink(s, graph); grid = grid_for(s)
    grid.dlat_km += 1.
    with pytest.raises(ValueError, match='native grid metrics'):
        finite_river_overlay(grid, display)


def test_display_budget_includes_native_sources_and_selected_field_payloads():
    s, _, graph = inputs(); result = all_ink(s, graph)
    with pytest.raises(ValueError, match='drawing arrays.*byte budget'):
        all_ink(s, graph, max_record_bytes=result.recorded_array_bytes - 1)
    assert all_ink(s, graph, max_record_bytes=result.recorded_array_bytes).recorded_array_bytes == result.recorded_array_bytes


@pytest.mark.parametrize('field,value', [('minimum_drainage_km2', True), ('minimum_drainage_km2', 1e308),
    ('minimum_source_cells', -1), ('minimum_convergence', np.nan), ('minimum_mean_discharge_m3s', np.inf)])
def test_invalid_policy_values_refuse(field, value):
    s, _, graph = inputs()
    with pytest.raises(ValueError): select_river_display(s, graph, 11, **{field:value})


def test_foreign_context_and_forged_interval_duration_refuse():
    s, _, graph = inputs(); other = session(year_seconds=s.year_seconds * 2)
    with pytest.raises(ValueError, match='native water context'):
        select_river_display(other, graph, 11)
    frame = replace(graph.catalogue.recovery.frames[11], duration_seconds=1.)
    recovery = replace(graph.catalogue.recovery, frames=(*graph.catalogue.recovery.frames[:11], frame))
    bad = replace(graph, catalogue=replace(graph.catalogue, recovery=recovery))
    with pytest.raises(ValueError, match='observed water clock'):
        select_river_display(s, bad, 11)


def test_recorded_spill_tail_can_draw_when_its_local_source_area_is_small():
    s, _, graph = inputs()
    display = select_river_display(s, graph, 11, minimum_drainage_km2=1e20,
        minimum_source_cells=1e20, minimum_convergence=1e20, minimum_mean_discharge_m3s=0.)
    assert display.edges.size
    assert graph.spill_volume_m3[11, display.edge_indices].any()
    assert (display.drawing_source_cells < 1e20).all()


def test_zero_length_datum_contact_is_not_extended_into_ocean_water():
    s, _, _ = inputs(); g = s.geometry
    # A renderer has no dry segment when both sampled endpoints meet datum.
    geometry = SimpleNamespace(elevation=np.zeros((1, 2)), land=np.array([[True, False]]), ocean_level_m=0.)
    fractions = _shore_fraction(geometry, np.zeros((1, 2)), np.array([[0, 1]], dtype='<i8'))
    np.testing.assert_array_equal(fractions, [0.])

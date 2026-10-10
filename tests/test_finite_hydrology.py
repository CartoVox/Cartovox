"""One elapsed product feeds native facts, graph export and actual relief."""
from dataclasses import replace
import json
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_finite_water_state import session
from tests.test_finite_river_display import grid_for
from tests.test_production_storage_forcing import production
from world.config import CONFIG
from world.finite_hydrology import FiniteHydrologyObservation
from world.hydrology_export import build_hydrology_graph
from world.lake_display import select_lakes_for_display
from world.render import render_relief, _river_overlay


def observe(cut=5, *, drawing_policy=None):
    s = session(); state = s.start()
    if cut: state = s.advance(state, steps=cut)[0]
    return FiniteHydrologyObservation.from_state(s, state, drawing_policy=drawing_policy)


@pytest.mark.parametrize('cut', [0, 1, 5, 12, 13, 24])
def test_public_endpoint_and_elapsed_window_keep_actual_native_time(cut):
    view = observe(cut); fields = view.export_fields(); manifest = build_hydrology_graph(view)
    assert manifest['schema_version'] == 3
    assert manifest['summary']['clock']['completed_steps'] == cut
    window = manifest['observed_window']
    count = 0 if cut == 0 else cut % 12 or 12
    assert window['end_step'] == cut and window['start_step'] == cut - count
    assert window['complete_cycle'] == (count == 12)
    assert len(fields['finite_interval_duration_seconds']) == count
    np.testing.assert_array_equal(fields['finite_water'], view.state.depth_m > 0)
    np.testing.assert_array_equal(fields['finite_lake_id'] > 0, fields['finite_water'])
    assert fields['finite_water_depth_m'].dtype == np.dtype('<f8')
    assert all(not value.flags.writeable for value in fields.values())
    assert {'discharge_mean_m3s', 'lake_regime_id', 'permanence_index'}.isdisjoint(fields)
    assert 'lake salinity' in manifest['missing_evidence']
    if cut == 0:
        assert view.finite_river_display is None and not view.is_river.any()
        assert manifest['river_display']['policy'] is None
    else:
        display = view.finite_river_display
        np.testing.assert_array_equal(display.mean_discharge_m3s,
            (fields['finite_runoff_volume_m3'][-1] + fields['finite_spill_volume_m3'][-1])
            [display.edge_indices] / fields['finite_interval_duration_seconds'][-1])


def test_csr_graph_preserves_every_path_edge_and_reciprocal_fork_link():
    view = observe(12); fields = view.export_fields()
    for index, reach in enumerate(view.graph.reaches):
        for name, expected in (('cells', reach.cells), ('edges', reach.edge_indices),
                               ('upstream', reach.upstream_reaches), ('downstream', reach.downstream_reaches)):
            offsets = fields[f'finite_reach_{name}_offsets']
            np.testing.assert_array_equal(fields[f'finite_reach_{name}'][offsets[index]:offsets[index + 1]], expected)
    np.testing.assert_array_equal(np.sort(fields['finite_reach_edges']), np.arange(len(view.graph.edges)))


def test_export_round_trip_retains_lossless_arrays_and_detached_metadata(tmp_path):
    view = observe(); fields = view.export_fields(); manifest = view.manifest()
    path = tmp_path / 'observation.npz'; np.savez_compressed(path, **fields)
    with np.load(path, allow_pickle=False) as stored:
        for name, value in fields.items(): np.testing.assert_array_equal(stored[name], value)
        decoded = json.loads(stored['finite_metadata'].tobytes())
    assert decoded == manifest
    manifest['lake_snapshot']['pools'].clear()
    fields.clear()
    assert view.manifest()['lake_snapshot']['pools'] and view.export_fields()


def test_checkpoint_observation_retains_explicit_exclusions_and_exact_receipt(tmp_path):
    s = session(); state, _ = s.advance(s.start(), steps=12)
    excluded = np.zeros(s.geometry.land.shape, dtype=bool); excluded[2, 5] = True
    original = FiniteHydrologyObservation.from_state(s, state, excluded=excluded)
    path = tmp_path / 'water.npz'; s.save(path, state)
    restored = FiniteHydrologyObservation.from_checkpoint(path, excluded=excluded)
    assert restored.manifest() == original.manifest()
    for name, value in original.export_fields().items():
        np.testing.assert_array_equal(restored.export_fields()[name], value)
    with pytest.raises(TypeError): FiniteHydrologyObservation.from_checkpoint(path)


def test_actual_production_factory_requires_origin_and_matches_direct_session():
    _, hyd, _ = production(seasonal=True)
    old_depth = hyd.lake_depth.copy(); old_rivers = hyd.is_river.copy()
    view = hyd.observe_finite_water(completed_steps=5, initial_depth_m=0.)
    s = view.session; direct, _ = s.advance(s.start(), steps=5)
    np.testing.assert_array_equal(view.state.depth_m, direct.depth_m)
    np.testing.assert_array_equal(view.state.totals_m3, direct.totals_m3)
    np.testing.assert_array_equal(hyd.lake_depth, old_depth)
    np.testing.assert_array_equal(hyd.is_river, old_rivers)
    with pytest.raises(TypeError): hyd.observe_finite_water(completed_steps=5)
    with pytest.raises(ValueError): hyd.observe_finite_water(completed_steps=True, initial_depth_m=0.)
    # Source capture precedes compaction/caller mutations, never rounded reconstruction.
    hyd.surface_liquid_seasonal_mm[:] = 0.
    view.validate()


def test_warm_initial_lake_is_observed_without_a_minimum_pool_floor():
    s = session(); initial = np.zeros(s.geometry.land.shape, dtype='<f8')
    initial[3:5, 5:7] = 1e-7
    view = FiniteHydrologyObservation.from_state(s, s.start(initial_depth_m=initial))
    chosen = select_lakes_for_display(grid_for(s), view, profile='major')
    np.testing.assert_array_equal(chosen.lake, initial > 0)
    assert chosen.provenance['profile'] == 'finite-observed' and chosen.provenance['hidden_count'] == 0
    assert view.manifest()['summary']['initial_condition'] == 'explicit-level-pools'


@pytest.mark.parametrize('style', ['natural', 'classic', 'graphical', 'tints'])
def test_real_relief_renderer_uses_the_same_observed_lakes_and_channels(tmp_path, style):
    view = observe(drawing_policy=dict(minimum_drainage_km2=0., minimum_source_cells=0.,
                   minimum_convergence=0., minimum_mean_discharge_m3s=0.))
    grid = grid_for(view.session)
    cfg = replace(CONFIG, width=grid.w, height=grid.h, draw_titles=False, draw_graticule=False,
                  data_map_detail_scale=1, data_map_coast_detail=0.)
    before = view.manifest()['public_fields_sha256']
    image = render_relief(grid, cfg, view.elev, view.land, view, str(tmp_path / (style + '.png')), map_style=style)
    assert image.size == (grid.w, grid.h)
    assert (tmp_path / (style + '.png')).is_file()
    assert view.manifest()['public_fields_sha256'] == before
    assert np.asarray(_river_overlay(grid, view, cfg))[..., 3].any()


def test_zero_elapsed_render_has_no_invented_channel(tmp_path):
    view = observe(0); grid = grid_for(view.session)
    overlay = _river_overlay(grid, view, CONFIG)
    assert not np.asarray(overlay)[..., 3].any()


@pytest.mark.parametrize('kind', ['elevation', 'land', 'grid'])
def test_relief_rejects_mixed_inputs_even_when_geography_is_hidden(tmp_path, kind):
    view = observe(); grid = grid_for(view.session); elev = view.elev; land = view.land
    if kind == 'elevation': elev = elev + 1.
    elif kind == 'land': land = ~land
    else: grid.radius_km += 1.
    with pytest.raises(ValueError, match='rendered'):
        render_relief(grid, CONFIG, elev, land, view, str(tmp_path / 'mixed.png'), draw_geography=False)
    assert not (tmp_path / 'mixed.png').exists()


def test_stale_display_or_graph_cannot_be_attached_to_a_different_endpoint():
    early = observe(5); later = observe(12)
    with pytest.raises(ValueError, match='graph and endpoint'):
        replace(early, graph=later.graph).validate()
    with pytest.raises(ValueError, match='display and endpoint'):
        replace(early, finite_river_display=later.finite_river_display).validate()


def test_public_alias_mutation_is_detected_before_graph_or_map_output(tmp_path):
    view = observe(); fields = view.export_fields(); values = fields['finite_runoff_volume_m3']
    values.setflags(write=True); values[0, 0] += 1.; values.setflags(write=False)
    with pytest.raises(ValueError, match='public fields changed'): build_hydrology_graph(view)
    with pytest.raises(ValueError, match='public fields changed'):
        select_lakes_for_display(grid_for(view.session), view)


def test_untyped_finite_marker_refuses_in_existing_public_consumers():
    fake = SimpleNamespace(finite_hydrology_schema=1)
    with pytest.raises(ValueError, match='typed'): build_hydrology_graph(fake)
    with pytest.raises(ValueError, match='typed'): select_lakes_for_display(None, fake)


def test_observation_cap_includes_public_csr_and_origin_arrays():
    view = observe()
    assert view.recorded_array_bytes > view.finite_river_display.recorded_array_bytes
    with pytest.raises(ValueError, match='observation arrays.*byte budget'):
        FiniteHydrologyObservation.from_state(view.session, view.state,
                                              max_record_bytes=view.recorded_array_bytes - 1)

"""Public native facts remain lossless, bounded and revision-safe after saving."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import zipfile

import numpy as np
import pytest

from tests.test_finite_hydrology import observe
from world.config import CONFIG
from world.finite_hydrology import _identity
from world.finite_observation_archive import load_observation, save_observation
from world.finite_water_state import WaterStateConflict, _json
from world.hydrology_export import build_hydrology_graph
from world.lake_display import select_lakes_for_display
from world.render import render_relief

POLICY = dict(minimum_drainage_km2=0., minimum_source_cells=0.,
              minimum_convergence=0., minimum_mean_discharge_m3s=0.)


def product(tmp_path, cut=5):
    original = observe(cut, drawing_policy=POLICY)
    path = tmp_path / 'observation.npz'
    revision = save_observation(path, original)
    saved, token = load_observation(path)
    assert token == revision
    return original, saved, path, revision


def rewrite(path, mutate, *, resign=False):
    with np.load(path, allow_pickle=False) as data:
        fields = {name: data[name] for name in data.files}
    meta = json.loads(fields.pop('finite_metadata').tobytes())
    mutate(fields, meta)
    if resign:
        meta['fields'] = {name: dict(shape=list(value.shape), dtype=value.dtype.str) for name, value in fields.items()}
        descriptor = _json({key: value for key, value in meta.items()
                            if key not in ('public_fields_sha256', 'recorded_array_bytes')})
        meta['public_fields_sha256'] = _identity(descriptor, fields)
    fields['finite_metadata'] = np.frombuffer(_json(meta).encode(), dtype='uint8')
    np.savez_compressed(path, **fields)


@pytest.mark.parametrize('cut', [0, 1, 5, 12, 13, 24])
def test_exact_round_trip_and_real_consumers_without_replay(tmp_path, monkeypatch, cut):
    original, saved, path, revision = product(tmp_path, cut)
    expected = original.export_fields(); receipt = original.manifest()
    grid = saved.grid()
    cfg = replace(CONFIG, width=grid.w, height=grid.h, draw_titles=False, draw_graticule=False,
                  data_map_detail_scale=1, data_map_coast_detail=0.)
    before = render_relief(grid, cfg, original.elev, original.land, original, str(tmp_path / 'live.png'))
    from world.finite_water_state import FiniteWaterSession
    def forbidden(*args, **kwargs): raise AssertionError('Saved reader must not replay water')
    monkeypatch.setattr(FiniteWaterSession, 'restore', forbidden)
    monkeypatch.setattr(FiniteWaterSession, 'advance', forbidden)
    saved, token = load_observation(path)
    assert token == revision and saved.manifest() == receipt and build_hydrology_graph(saved) == receipt
    for name, value in expected.items():
        np.testing.assert_array_equal(saved.export_fields()[name], value)
    after = render_relief(grid, cfg, saved.elev, saved.land, saved, str(tmp_path / 'saved.png'))
    np.testing.assert_array_equal(np.asarray(before), np.asarray(after))
    selected = select_lakes_for_display(grid, saved, profile='major')
    np.testing.assert_array_equal(selected.lake, saved.water)
    assert selected.provenance['hidden_count'] == 0
    receipt['lake_snapshot']['pools'].clear()
    assert saved.manifest() == original.manifest()


@pytest.mark.parametrize('style', ['natural', 'classic', 'graphical', 'tints'])
def test_saved_styles_are_exact_live_pixels(tmp_path, style):
    live, saved, _, _ = product(tmp_path)
    grid = saved.grid(); cfg = replace(CONFIG, draw_titles=False, draw_graticule=False, data_map_detail_scale=1)
    a = render_relief(grid, cfg, live.elev, live.land, live, str(tmp_path / 'a.png'), map_style=style)
    b = render_relief(grid, cfg, saved.elev, saved.land, saved, str(tmp_path / 'b.png'), map_style=style)
    np.testing.assert_array_equal(np.asarray(a), np.asarray(b))


@pytest.mark.parametrize('kind', ['elevation', 'land', 'grid'])
def test_mixed_render_refuses_even_without_geographic_ink(tmp_path, kind):
    _, saved, _, _ = product(tmp_path)
    grid = saved.grid(); elev = saved.elev; land = saved.land
    if kind == 'elevation': elev = elev + 1.
    elif kind == 'land': land = ~land
    else: grid.radius_km += 1.
    with pytest.raises(ValueError, match='rendered'):
        render_relief(grid, CONFIG, elev, land, saved, str(tmp_path / 'bad.png'), draw_geography=False)
    assert not (tmp_path / 'bad.png').exists()


@pytest.mark.parametrize('kind', ['writable', 'changed', 'display', 'policy', 'schema'])
def test_saved_alias_or_replaced_display_refuses(tmp_path, kind):
    _, saved, _, _ = product(tmp_path)
    if kind in ('writable', 'changed'):
        values = saved.export_fields()['finite_runoff_volume_m3']; values.setflags(write=True)
        if kind == 'changed': values[0, 0] += 1.; values.setflags(write=False)
    elif kind == 'display':
        saved = replace(saved, finite_river_display=replace(saved.finite_river_display,
                                                          endpoint_depth_m=saved.lake_depth + 1.))
    elif kind == 'policy':
        saved = replace(saved, finite_river_display=replace(saved.finite_river_display, selection_policy={}))
    else: saved = replace(saved, finite_hydrology_schema=1)
    with pytest.raises(ValueError): build_hydrology_graph(saved)


@pytest.mark.parametrize('kind', ['mask', 'pool', 'rate', 'path', 'budget', 'duration', 'exclusion', 'proxy'])
def test_independent_fact_validation_rejects_resigned_contradictions(tmp_path, kind):
    _, _, path, _ = product(tmp_path)
    def mutate(fields, meta):
        if kind == 'mask': fields['finite_water'][3, 5] = ~fields['finite_water'][3, 5]
        elif kind == 'pool': meta['lake_snapshot']['pools'][0]['volume_m3'] += 100.
        elif kind == 'rate': fields['finite_display_mean_discharge_m3s'][0] += 1.
        elif kind == 'path': fields['finite_reach_cells'][0] = (fields['finite_reach_cells'][0] + 1) % fields['finite_land'].size
        elif kind == 'budget': fields['finite_budget_totals_m3'][0, 0] += 1e6
        elif kind == 'duration': fields['finite_interval_duration_seconds'][0] = 0.
        elif kind == 'exclusion': fields['finite_channel_exclusion'][0, 0] = True
        elif kind == 'proxy': fields['finite_display_drawing_source_cells'][0] = -1.
    rewrite(path, mutate, resign=True)
    with pytest.raises(ValueError): load_observation(path)


@pytest.mark.parametrize('kind', ['missing', 'extra', 'shape', 'object', 'dtype', 'nan', 'checksum', 'schema', 'source'])
def test_malformed_archive_refuses(tmp_path, kind):
    _, _, path, _ = product(tmp_path)
    def mutate(fields, meta):
        if kind == 'missing': del fields['finite_land']
        elif kind == 'extra': fields['bonus'] = np.zeros(1)
        elif kind == 'shape': fields['finite_land'] = fields['finite_land'][:-1]
        elif kind == 'object': fields['finite_land'] = fields['finite_land'].astype(object)
        elif kind == 'dtype': fields['finite_water_depth_m'] = fields['finite_water_depth_m'].astype('f4')
        elif kind == 'nan': fields['finite_water_depth_m'][0, 0] = np.nan
        elif kind == 'checksum': fields['finite_runoff_volume_m3'][0, 0] += 1.
        elif kind == 'schema': meta['observation_schema'] = 1
        elif kind == 'source': meta['numerical_sources'] = {}
    rewrite(path, mutate)
    with pytest.raises(ValueError): load_observation(path)


def test_header_and_byte_budget_preflight_precedes_np_load(tmp_path, monkeypatch):
    _, _, path, _ = product(tmp_path)
    def forbidden(*args, **kwargs): raise AssertionError('Large allocation before bound validation')
    monkeypatch.setattr(np, 'load', forbidden)
    with pytest.raises(ValueError, match='byte budget'): load_observation(path, max_bytes=1)
    original = path.read_bytes()
    with zipfile.ZipFile(io.BytesIO(original)) as old, zipfile.ZipFile(path, 'w') as new:
        for name in old.namelist(): new.writestr(name, old.read(name))
        with pytest.warns(UserWarning): new.writestr('finite_land.npy', old.read('finite_land.npy'))
    with pytest.raises(ValueError, match='entries'): load_observation(path)


def test_expected_context_symlink_and_separate_world_archive_guard(tmp_path):
    live, _, path, _ = product(tmp_path)
    with pytest.raises(ValueError, match='different water context'):
        load_observation(path, expected_context_sha256='0' * 64)
    link = tmp_path / 'link.npz'; link.symlink_to(path)
    with pytest.raises(ValueError, match='symbolic link'): load_observation(link)
    for name in ('world_data.npz', 'water.txt', 'link.npz'):
        with pytest.raises(ValueError, match='separate'): save_observation(tmp_path / name, live)
    with pytest.raises(ValueError, match='typed'): save_observation(tmp_path / 'untyped.npz', object())
    with pytest.raises(ValueError, match='byte budget'): save_observation(tmp_path / 'bounded.npz', live, max_bytes=1)
    assert not (tmp_path / 'bounded.npz').exists()


def test_revision_conflict_missing_revision_and_saved_resave(tmp_path):
    _, saved, path, token = product(tmp_path)
    original = path.read_bytes()
    with pytest.raises(WaterStateConflict): save_observation(path, saved)
    with pytest.raises(WaterStateConflict): save_observation(path, saved, expected_sha256='0' * 64)
    with pytest.raises(WaterStateConflict): save_observation(tmp_path / 'missing.npz', saved, expected_sha256=token)
    assert path.read_bytes() == original
    new_token = save_observation(path, saved, expected_sha256=token)
    reread, revision = load_observation(path)
    assert revision == new_token and reread.manifest() == saved.manifest()


def test_corrupt_written_product_preserves_previous_archive(tmp_path, monkeypatch):
    live, _, path, token = product(tmp_path); original = path.read_bytes()
    import world.finite_observation_archive as module
    writer = module.np.savez_compressed
    def corrupt(handle, **fields):
        damaged = dict(fields); damaged['finite_land'] = fields['finite_land'].astype('i1')
        writer(handle, **damaged)
    monkeypatch.setattr(module.np, 'savez_compressed', corrupt)
    with pytest.raises(ValueError): save_observation(path, live, expected_sha256=token)
    assert path.read_bytes() == original and not list(tmp_path.glob('.water-observation-*'))


def test_competing_new_writers_publish_at_most_one(tmp_path):
    live = observe(); path = tmp_path / 'water.npz'
    def attempt(_):
        try: return save_observation(path, live)
        except WaterStateConflict: return None
    with ThreadPoolExecutor(max_workers=2) as pool: results = list(pool.map(attempt, range(2)))
    assert sum(value is not None for value in results) == 1
    saved, revision = load_observation(path)
    assert revision in results and saved.manifest() == live.manifest()


def test_replaced_receipt_cannot_disagree_with_bound_fields(tmp_path):
    _, saved, _, _ = product(tmp_path)
    metadata = saved.manifest(); metadata['lake_snapshot']['pools'][0]['volume_m3'] += 100.
    stale = replace(saved, _metadata_json=_json(metadata))
    with pytest.raises(ValueError, match='fields changed'): build_hydrology_graph(stale)


def test_nonzero_ocean_datum_retains_exact_shore_clipping(tmp_path):
    from tests.test_finite_water_state import session
    from tests.test_finite_river_display import grid_for
    from world.depression_storage import StorageGeometry
    from world.finite_water_state import FiniteWaterSession
    from world.finite_hydrology import FiniteHydrologyObservation
    baseline = session()
    geometry = StorageGeometry(grid_for(baseline), baseline.geometry.elevation + 20.,
                               baseline.geometry.land, ocean_level_m=20.)
    moved = FiniteWaterSession(geometry, baseline.cycle, year_seconds=baseline.year_seconds)
    state, _ = moved.advance(moved.start(), steps=12)
    live = FiniteHydrologyObservation.from_state(moved, state, drawing_policy=POLICY)
    path = tmp_path / 'shifted.npz'; save_observation(path, live)
    saved, _ = load_observation(path)
    assert float(saved.export_fields()['finite_ocean_level_m']) == 20.
    assert saved.manifest() == live.manifest()
    np.testing.assert_array_equal(saved.finite_river_display.end_fraction, live.finite_river_display.end_fraction)


def test_resigned_equal_head_channel_cycle_refuses(tmp_path):
    _, _, path, _ = product(tmp_path)
    def mutate(fields, meta):
        # Two adjacent dry shelf cells have equal elevation; a reverse pair
        # satisfies simple downhill checks, so the independent DAG check matters.
        fields['finite_channel_edges'] = np.array([[19, 20], [20, 19]], dtype='<i8')
    rewrite(path, mutate, resign=True)
    # Adapt all edge-header dimensions; the cyclic graph must fail before paths.
    with np.load(path, allow_pickle=False) as data: fields = {name: data[name] for name in data.files}
    meta = json.loads(fields.pop('finite_metadata').tobytes())
    length = len(fields['finite_interval_duration_seconds'])
    for name in ('finite_runoff_volume_m3', 'finite_spill_volume_m3'): fields[name] = np.ones((length, 2), dtype='<f8')
    for name in ('cells', 'edges', 'upstream', 'downstream'):
        fields['finite_reach_' + name + '_offsets'] = np.zeros(1, dtype='<i8')
        fields['finite_reach_' + name] = np.zeros(0, dtype='<i8')
    for name in ('edge_indices', 'edges', 'end_fraction', 'mean_discharge_m3s',
                 'drawing_source_area_m2', 'drawing_source_cells', 'drawing_convergence'):
        dtype = '<i8' if name in ('edge_indices', 'edges') else '<f8'
        fields['finite_display_' + name] = np.zeros((0, 2) if name == 'edges' else (0,), dtype=dtype)
    # Shelf pair is on land: native row1, columns3 and4.
    fields['finite_metadata'] = np.frombuffer(_json(meta).encode(), dtype='uint8')
    np.savez_compressed(path, **fields)
    rewrite(path, lambda *_: None, resign=True)
    with pytest.raises(ValueError, match='cycle'): load_observation(path)

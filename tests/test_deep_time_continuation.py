"""Persisted split-run equivalence includes all solver and random state."""
import dataclasses
import json

import numpy as np
import pytest

from world.geologic_checkpoint import (save_checkpoint, load_checkpoint,
    continue_checkpoint, _encode)
from world.geologic_history import CycleConfig, GeologicCycle


def assert_same(left, right):
    arrays_l, arrays_r = {}, {}
    assert _encode(left, arrays_l) == _encode(right, arrays_r)
    assert arrays_l.keys() == arrays_r.keys()
    for key in arrays_l:
        np.testing.assert_array_equal(arrays_l[key], arrays_r[key])


@pytest.mark.parametrize('painted', [False, True])
@pytest.mark.parametrize('mantle', ['convection_v1', 'scripted'])
def test_persisted_split_run_matches_uninterrupted(tmp_path, painted, mantle):
    cfg = dataclasses.replace(CycleConfig(), seed=7, width=48, height=24,
        duration_myr=40, step_myr=5, snapshot_interval_myr=20,
        breakup_end_myr=10, convergence_start_myr=20,
        mantle_model=mantle, feedback_model='ice_isostasy_v1')
    plates = None
    if painted:
        plates = np.repeat(np.arange(1, 5), 12)[None, :].repeat(24, axis=0)
        cfg = dataclasses.replace(cfg, n_plates=4, plate_mask=True)
    original = GeologicCycle(cfg, initial_plate_mask=plates)
    first = original.run()
    old = first.snapshots[0].state.elevation_m.copy()
    assert save_checkpoint(original, first, tmp_path)['available']
    cycle, history = continue_checkpoint(tmp_path, 40)
    direct = GeologicCycle(cfg, initial_plate_mask=plates)
    expected = direct.run(end_myr=80)
    assert_same(history, expected)
    assert_same(cycle.state, direct.state)
    # Includes mantle coefficients, plume lifecycle/markers, collision memory,
    # cumulative rotations, carbon/weathering and every RNG stream.
    save_checkpoint(cycle, history, tmp_path)
    restored, restored_history = load_checkpoint(tmp_path)
    assert_same(restored_history, history)
    for key in ('rng', '_plume_life_rng'):
        if hasattr(cycle, key):
            assert getattr(restored, key).bit_generator.state == getattr(direct, key).bit_generator.state
    if cycle.mantle:
        assert restored.mantle.rng.bit_generator.state == direct.mantle.rng.bit_generator.state
        assert_same(restored.mantle.hot, direct.mantle.hot)
        assert_same(restored.mantle.cold, direct.mantle.cold)
        assert_same(restored.mantle.background, direct.mantle.background)
    for key, value in vars(cycle).items():
        # The warped grid is a cache, drawn again on the first step.
        if key not in {'grid', 'noise', 'rng', '_plume_life_rng', 'mantle', '_warped_grid'}:
            assert_same(value, getattr(restored, key))
    np.testing.assert_array_equal(history.snapshots[0].state.elevation_m, old)
    assert cycle.cfg.duration_myr == 40  # original CO2 forcing clock
    assert history.config.duration_myr == 80


def test_missing_incompatible_corrupt_and_cancelled_checkpoints(tmp_path):
    with pytest.raises(ValueError, match='no continuation checkpoint'):
        load_checkpoint(tmp_path)
    cfg = dataclasses.replace(CycleConfig(), width=48, height=24,
        duration_myr=20, step_myr=5, snapshot_interval_myr=20)
    cycle = GeologicCycle(cfg)
    history = cycle.run()
    save_checkpoint(cycle, history, tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    def cancel():
        raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError, match='cancelled'):
        continue_checkpoint(tmp_path, 20, cancel_callback=cancel)
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(ValueError, match='whole snapshot'):
        continue_checkpoint(tmp_path, 21)
    metadata_path = tmp_path / 'continuation.json'
    metadata = json.loads(metadata_path.read_text())
    metadata['source'] = 'older-solver'
    metadata_path.write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match='different solver'):
        load_checkpoint(tmp_path)
    metadata['source'] = json.loads(before['continuation.json'])['source']
    metadata_path.write_text(json.dumps(metadata))
    (tmp_path / 'continuation.npz').write_bytes(b'bad data')
    with pytest.raises(ValueError, match='do not match'):
        load_checkpoint(tmp_path)


def test_long_continuation_preserves_plume_turnover_and_feedback_memory(tmp_path):
    from world.geologic_checkpoint import CYCLE_FIELDS
    cfg = dataclasses.replace(CycleConfig(), seed=7, width=48, height=24,
        duration_myr=200, step_myr=10, snapshot_interval_myr=20,
        breakup_end_myr=60, convergence_start_myr=90,
        feedback_model='ice_isostasy_v1')
    split = GeologicCycle(cfg)
    history = split.run()
    save_checkpoint(split, history, tmp_path)
    resumed, history = continue_checkpoint(tmp_path, 200)
    direct = GeologicCycle(cfg)
    expected = direct.run(end_myr=400)
    assert resumed._plume_births > 0
    assert resumed._weathering_reference is not None
    assert_same(history, expected)
    for key in CYCLE_FIELDS:
        if hasattr(direct, key):
            assert_same(getattr(resumed, key), getattr(direct, key))


def test_checkpoint_refuses_oversized_declared_npy_allocation(tmp_path):
    import hashlib
    import io
    import zipfile
    cfg = dataclasses.replace(CycleConfig(), width=48, height=24,
        duration_myr=20, step_myr=5, snapshot_interval_myr=20)
    cycle = GeologicCycle(cfg)
    save_checkpoint(cycle, cycle.run(), tmp_path)
    header = io.BytesIO()
    np.lib.format.write_array_header_1_0(header, {
        'descr': '<f8', 'fortran_order': False, 'shape': (10**12,)})
    target = tmp_path / 'continuation.npz'
    with zipfile.ZipFile(target, 'w') as archive:
        archive.writestr('a0.npy', header.getvalue())
    path = tmp_path / 'continuation.json'
    metadata = json.loads(path.read_text())
    metadata['arrays_sha256'] = hashlib.sha256(target.read_bytes()).hexdigest()
    path.write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match='size or type'):
        load_checkpoint(tmp_path)


def test_frozen_loader_signature_works_without_loose_python_sources(tmp_path, monkeypatch):
    from world import geologic_checkpoint as checkpoints
    expected = checkpoints.source_signature()
    code = checkpoints.__spec__.loader.get_code(checkpoints.__name__)
    class FrozenLoader:
        def get_code(self, fullname):
            assert fullname == checkpoints.__name__
            return code
    monkeypatch.setattr(checkpoints.__spec__, 'loader', FrozenLoader())
    monkeypatch.setattr(checkpoints, '__file__', '/unavailable/frozen/PYZ/world/geologic_checkpoint.pyc')
    assert checkpoints.source_signature() == expected
    cfg = dataclasses.replace(CycleConfig(), width=48, height=24,
        duration_myr=20, step_myr=5, snapshot_interval_myr=20)
    cycle = GeologicCycle(cfg)
    assert save_checkpoint(cycle, cycle.run(), tmp_path)['available']
    restored, history = load_checkpoint(tmp_path)
    assert restored.state.time_myr == history.snapshots[-1].age_myr == 20


def test_missing_code_identity_keeps_completed_history_without_checkpoint(tmp_path, monkeypatch):
    from world import geologic_checkpoint as checkpoints
    monkeypatch.setattr(checkpoints.__spec__, 'loader', object())
    cfg = dataclasses.replace(CycleConfig(), width=48, height=24,
        duration_myr=20, step_myr=5, snapshot_interval_myr=20)
    cycle = GeologicCycle(cfg)
    result = save_checkpoint(cycle, cycle.run(), tmp_path)
    assert result['available'] is False
    assert 'code signature' in result['reason']


def test_repeated_array_reference_cannot_amplify_decoded_allocations():
    from world.geologic_checkpoint import _decode
    arrays = {'a0': np.zeros((24, 48))}
    with pytest.raises(ValueError, match='repeats an array reference'):
        _decode({'list': [{'array': 'a0'}, {'array': 'a0'}]}, arrays)

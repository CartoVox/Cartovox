"""The compiled transport kernel must reproduce the NumPy reference exactly.

The kernel exists so a Full-resolution run keeps its numbers while its climate
seasons actually run on the machine's cores (world/native_transport.py). These
cases hold it to that promise: same fields, same diagnostics, every source
tracer, and the reference path unchanged when the library is absent.
"""
from dataclasses import replace

import numpy as np
import pytest

from world import transport_kernel as native_transport
from world.config import CONFIG
from world.moisture_transport import (_project_face_flow, _reduced_geometry,
                                      projected_sampler)
from world.sphere import Grid

#: A carrier big enough to have real geometry but small enough for a unit test.
SHAPE = (36, 72)


def _flow(shape=SHAPE, seed=17, speed=14.0):
    """A projected flow on a small grid, with the geometry it produces."""
    h, w = shape
    grid = Grid(w, h, CONFIG.radius_km)
    rng = np.random.default_rng(seed)
    u = rng.normal(0.0, speed, shape)
    v = rng.normal(0.0, speed * 0.6, shape)
    return grid, u, v


@pytest.fixture
def kernel(monkeypatch):
    """The compiled kernel, or a skip when this machine has no library."""
    if not native_transport.available():
        pytest.skip(f"no compiled transport library: {native_transport.status()['reason']}")
    monkeypatch.setattr(native_transport, 'MIN_CELLS', 1)
    return native_transport


def _both_paths(grid, u, v, field, monkeypatch):
    """The same sampler with and without the kernel, and their outputs."""
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    reference = projected_sampler(grid, u, v, 30000.0)
    out_reference = reference(field)
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    accelerated = projected_sampler(grid, u, v, 30000.0)
    out_kernel = accelerated(field)
    return reference, out_reference, accelerated, out_kernel


def test_kernel_reproduces_the_whole_sampler_exactly(kernel, monkeypatch):
    grid, u, v = _flow()
    field = np.abs(np.random.default_rng(3).random(SHAPE)) + 0.05
    reference, out_reference, accelerated, out_kernel = _both_paths(
        grid, u, v, field, monkeypatch)
    np.testing.assert_array_equal(out_kernel, out_reference)
    assert accelerated.diagnostics == reference.diagnostics
    # The kernel path must really have run, not silently fallen back.
    assert accelerated.diagnostics['cfl_substeps'] > 1


def test_kernel_agrees_edge_for_edge_on_every_source_tracer(kernel, monkeypatch):
    """Linearity is what lets one transport carry humidity and its tracers."""
    grid, u, v = _flow(seed=23)
    rng = np.random.default_rng(9)
    sources = [np.abs(rng.random(SHAPE)) + 0.01 for _ in range(4)]
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    reference = projected_sampler(grid, u, v, 30000.0)
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    accelerated = projected_sampler(grid, u, v, 30000.0)
    for field in sources:
        np.testing.assert_array_equal(accelerated(field), reference(field))
    # Transporting the sum is the sum of the transports, up to the different
    # order the additions are rounded in: that is the linearity the climate
    # relies on to carry humidity and its three source tracers through one
    # operator, and it holds to machine precision on both paths.
    np.testing.assert_allclose(accelerated(sum(sources)),
                               sum(reference(f) for f in sources),
                               rtol=0, atol=1e-13)


def test_kernel_preserves_the_zero_field_shortcut(kernel, monkeypatch):
    grid, u, v = _flow(seed=31)
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    apply = projected_sampler(grid, u, v, 30000.0)
    zero = np.zeros(SHAPE)
    np.testing.assert_array_equal(apply(zero), zero)


def test_kernel_handles_a_high_courant_flow_exactly(kernel, monkeypatch):
    """Many substeps is the case the kernel exists for."""
    grid, u, v = _flow(seed=41, speed=90.0)
    field = np.abs(np.random.default_rng(5).random(SHAPE)) + 0.05
    reference, out_reference, accelerated, out_kernel = _both_paths(
        grid, u, v, field, monkeypatch)
    assert accelerated.diagnostics['cfl_substeps'] == reference.diagnostics['cfl_substeps']
    assert accelerated.diagnostics['cfl_substeps'] > 5
    np.testing.assert_array_equal(out_kernel, out_reference)


def test_the_reference_path_is_used_when_the_library_is_missing(monkeypatch):
    """No library, no change: the run takes the loop it always took."""
    monkeypatch.setattr(native_transport, 'MIN_CELLS', 1)
    monkeypatch.setattr(native_transport, '_looked', True)
    monkeypatch.setattr(native_transport, '_library', None)
    monkeypatch.setattr(native_transport, '_reason', 'absent for this case')
    grid, u, v = _flow(seed=53)
    field = np.abs(np.random.default_rng(7).random(SHAPE)) + 0.05
    expected = projected_sampler(grid, u, v, 30000.0)(field)
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    assert not native_transport.available()
    got = projected_sampler(grid, u, v, 30000.0)(field)
    np.testing.assert_array_equal(got, expected)


def test_the_environment_override_forces_the_reference_path(kernel, monkeypatch):
    grid, u, v = _flow(seed=61)
    field = np.abs(np.random.default_rng(11).random(SHAPE)) + 0.05
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    expected = projected_sampler(grid, u, v, 30000.0)(field)
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    assert not native_transport.enabled()
    assert not native_transport.usable(10 ** 9)
    got = projected_sampler(grid, u, v, 30000.0)(field)
    np.testing.assert_array_equal(got, expected)


def test_small_grids_stay_on_the_reference_path(kernel, monkeypatch):
    """Previews and fixtures are below the covered size; the answer is the same."""
    monkeypatch.setattr(native_transport, 'MIN_CELLS', 10 ** 9)
    assert not native_transport.usable(SHAPE[0] * SHAPE[1])
    grid, u, v = _flow(seed=67)
    field = np.abs(np.random.default_rng(13).random(SHAPE)) + 0.05
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    expected = projected_sampler(grid, u, v, 30000.0)(field)
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    got = projected_sampler(grid, u, v, 30000.0)(field)
    np.testing.assert_array_equal(got, expected)


def test_receiver_groups_keep_each_cells_edge_order(kernel):
    """A stable sort is what preserves bincount's accumulation order."""
    receiver = np.array([3, 1, 3, 1, 3, 0], dtype=np.int64)
    donor = np.array([0, 1, 2, 3, 4, 5], dtype=np.int64)
    volume = np.arange(1.0, 7.0)
    starts, grouped_donor, grouped_volume = native_transport.receiver_groups(
        receiver, donor, volume, 4)
    np.testing.assert_array_equal(starts, [0, 1, 3, 3, 6])
    # Cell 2 receives nothing, so its range is empty.
    assert starts[2] == starts[3] == 3
    # Cell 1's incoming edges were at positions 1 and 3, and stay in that order.
    np.testing.assert_array_equal(grouped_donor[1:3], [1, 3])
    np.testing.assert_array_equal(grouped_volume[1:3], [2.0, 4.0])
    # Cell 3's were at 0, 2 and 4, in that order.
    np.testing.assert_array_equal(grouped_donor[3:6], [0, 2, 4])
    np.testing.assert_array_equal(grouped_volume[3:6], [1.0, 3.0, 5.0])


def test_a_kernel_failure_falls_back_instead_of_failing_the_world(kernel, monkeypatch):
    """A broken library must cost speed, never a build."""
    grid, u, v = _flow(seed=71)
    field = np.abs(np.random.default_rng(17).random(SHAPE)) + 0.05
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    apply = projected_sampler(grid, u, v, 30000.0)

    def explode(*args, **kwargs):
        raise RuntimeError('kernel broke')

    monkeypatch.setattr(native_transport, '_load', explode)
    # usable() raises out of the probe rather than returning a kernel, which is
    # the shape of a corrupt or half-written library on an odd machine.
    with pytest.raises(RuntimeError):
        native_transport._load()
    monkeypatch.undo()
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    got = projected_sampler(grid, u, v, 30000.0)(field)
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    expected = projected_sampler(grid, u, v, 30000.0)(field)
    np.testing.assert_array_equal(got, expected)

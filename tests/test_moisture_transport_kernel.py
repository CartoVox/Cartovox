"""The compiled transport kernel must reproduce the NumPy reference exactly.

The kernel exists so a Full-resolution run keeps its numbers while its climate
seasons actually run on the machine's cores (world/transport_kernel.py). These
cases hold it to that promise: same fields, same diagnostics, every source
tracer, and the reference path unchanged when the library is absent.
"""
from dataclasses import replace
import json
import subprocess
import sys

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


def _fresh_loader(monkeypatch):
    """Make the loader look again, as a new process would."""
    monkeypatch.setattr(native_transport, '_looked', False)
    monkeypatch.setattr(native_transport, '_library', None)
    monkeypatch.setattr(native_transport, '_reason', 'not looked for yet')
    monkeypatch.setattr(native_transport, '_path', None)


@pytest.fixture(scope='module')
def compiled_library(tmp_path_factory):
    """The kernel, compiled here with the release build's own step and flags.

    A checkout does not carry the library (it is built per host), so these
    cases build it rather than skip; only a machine with no C compiler skips.
    """
    from desktop.build import build as desktop_build
    library = desktop_build.build_transport_kernel(tmp_path_factory.mktemp('transport-kernel'))
    if library is None:
        pytest.skip(f"cannot build the transport kernel here: {desktop_build.TRANSPORT_KERNEL_NOTE}")
    return library


@pytest.fixture
def kernel(compiled_library, monkeypatch):
    """The freshly compiled kernel, loaded the way the app loads it."""
    monkeypatch.setenv('ATLAS_TRANSPORT_LIBRARY', str(compiled_library))
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    _fresh_loader(monkeypatch)
    assert native_transport.available(), native_transport.status()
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
    # The flow's indices are held at the width the kernel reads, half int64's.
    assert starts.dtype == grouped_donor.dtype == np.int32
    assert grouped_donor.flags.c_contiguous and starts.flags.c_contiguous


def test_a_kernel_failure_falls_back_instead_of_failing_the_world(monkeypatch):
    """A broken library must cost speed, never a build."""
    grid, u, v = _flow(seed=71)
    field = np.abs(np.random.default_rng(17).random(SHAPE)) + 0.05
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    expected = projected_sampler(grid, u, v, 30000.0)(field)

    calls = []

    class Broken:
        """A library that loads and then fails inside whichever call comes first."""

        def __getattr__(self, name):
            def fail(*args):
                calls.append((name, len(args)))
                raise OSError('exception: access violation reading 0x0000000000000000')
            return fail

    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    monkeypatch.setattr(native_transport, 'MIN_CELLS', 1)
    monkeypatch.setattr(native_transport, '_looked', True)
    monkeypatch.setattr(native_transport, '_library', Broken())
    monkeypatch.setattr(native_transport, '_reason', 'loaded')
    before = native_transport.applied()
    got = projected_sampler(grid, u, v, 30000.0)(field)
    assert calls, 'the kernel path must really have been tried'
    np.testing.assert_array_equal(got, expected)
    # The failure retires the kernel for the rest of the process and says why.
    assert not native_transport.available()
    assert 'a call failed' in native_transport.status()['reason']
    assert native_transport.applied() == before
    assert native_transport.build_line(False).startswith('climate transport: NumPy path (a call failed')


def test_a_library_without_the_kernels_entry_points_is_not_used(monkeypatch):
    """What an MSVC build without exports was: it loads and has no symbols."""
    import ctypes.util
    import sys
    name = ctypes.util.find_library('c') or ('msvcrt' if sys.platform.startswith('win') else None)
    if name is None:
        pytest.skip('no C library to stand in for an export-less build')
    monkeypatch.setenv('ATLAS_TRANSPORT_LIBRARY', name)
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    _fresh_loader(monkeypatch)
    monkeypatch.setattr(native_transport.Path, 'is_file', lambda self: True)
    assert not native_transport.available()
    assert native_transport.status()['reason'].startswith('could not be loaded')
    check = native_transport.self_check()
    assert check['ok'] is False and check['reason'].startswith('could not be loaded')
    assert native_transport.summary().startswith('not loaded (could not be loaded')


def test_the_compiled_kernel_passes_its_self_check_and_reports_it(kernel):
    # Earlier tests can already have resolved other native modules' libraries.
    # Verify the full set in a fresh process with this fixture's library.
    check = subprocess.run([sys.executable, '-c',
                            'import json; from world import transport_kernel; '
                            'print(json.dumps(transport_kernel.self_check()))'],
                           check=True, capture_output=True, text=True, timeout=30)
    assert json.loads(check.stdout) == {'ok': True, 'path': kernel.status()['path'],
                                      'reason': 'loaded', 'threads': kernel.CHECK_THREADS}
    assert kernel.summary().startswith('loaded from ')
    assert '(threaded, up to ' in kernel.summary()
    assert kernel.build_line(True).startswith('climate transport: compiled kernel')


def test_a_build_says_once_whether_the_kernel_moved_its_moisture(kernel, monkeypatch):
    grid, u, v = _flow(seed=73)
    field = np.abs(np.random.default_rng(19).random(SHAPE)) + 0.05
    before = kernel.applied()
    projected_sampler(grid, u, v, 30000.0)(field)
    assert kernel.applied() == before + 1
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    assert kernel.build_line(False) == 'climate transport: NumPy path (the kernel is off (ATLAS_TRANSPORT=0))'


def test_tracers_carried_together_match_each_carried_alone(kernel, monkeypatch):
    """The pair kernel reads each edge once for two tracers, nothing else."""
    grid, u, v = _flow(seed=29, speed=40.0)
    rng = np.random.default_rng(13)
    fields = [np.abs(rng.random(SHAPE)) + 0.01, np.zeros(SHAPE),
              np.abs(rng.random(SHAPE)), np.abs(rng.random(SHAPE)) + 0.2]
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    reference = projected_sampler(grid, u, v, 30000.0)
    expected = [reference(field) for field in fields]
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    accelerated = projected_sampler(grid, u, v, 30000.0)
    before = native_transport.applied()
    together = accelerated.many(fields)
    assert native_transport.applied() - before == 3
    for got, want in zip(together, expected):
        np.testing.assert_array_equal(got, want)


@pytest.mark.parametrize('shape', [SHAPE, (48, 96), (7, 20)])
@pytest.mark.parametrize('strength,offsets', [
    (0.55, (1,)), (0.10, (1,)), (0.45, (16, 8, 4, 2)), (1 - 0.6**3, (1, 1, 1)),
    (0.3, (25,)), (0.3, (10,)), (0.3, (36,))])
def test_compiled_exchange_mix_is_the_numpy_exchange_bit_for_bit(
        kernel, monkeypatch, shape, strength, offsets):
    """Including offsets wider than the grid's rows or its whole height."""
    from world.moisture_transport import exchange_mix
    h, w = shape
    grid = Grid(w, h, CONFIG.radius_km)
    field = np.random.default_rng(h * w).random(shape) * 3.0
    field[0, :3] = 0.0
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    expected = exchange_mix(grid, field, strength, offsets)
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    compiled = []
    original = native_transport.exchange_offset

    def counted(*args):
        out = original(*args)
        compiled.append(out is not None)
        return out

    monkeypatch.setattr(native_transport, 'exchange_offset', counted)
    got = exchange_mix(grid, field, strength, offsets)
    assert compiled == [True] * len(offsets)
    assert got.tobytes() == expected.tobytes()
    # Built once per grid and reused, never rebuilt per call.
    cached = dict(grid._exchange_terms_cache)
    exchange_mix(grid, field, strength, offsets)
    assert all(grid._exchange_terms_cache[key] is value
               for key, value in cached.items())


def test_a_window_carrier_runs_on_the_kernel_exactly(kernel, monkeypatch):
    """A window keeps its cells' incoming edges and feeds them from outside."""
    from world.climate_window import ClimateWindow, MoistureCrop
    shape = (48, 96)
    grid, u, v = _flow(shape=shape, seed=7, speed=20.0)
    crop = MoistureCrop(grid, ClimateWindow((14, 30), (80, 110)), 6)
    rng = np.random.default_rng(21)
    boundary = {"ocean": rng.random(shape) + 0.1, "recycled": rng.random(shape)}
    planes = {key: crop.take(value) for key, value in boundary.items()}
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    expected = crop.sampler(projected_sampler(grid, u, v, 30000.0, whole=False),
                            boundary)(planes)
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    before = native_transport.applied()
    got = crop.sampler(projected_sampler(grid, u, v, 30000.0, whole=False),
                       boundary)(planes)
    assert native_transport.applied() - before == 2
    for key in boundary:
        assert got[key].tobytes() == expected[key].tobytes()
        assert not np.array_equal(got[key], planes[key])


#: A carrier and grid big enough that a call really splits into bands (the
#: kernel will not give a thread fewer than 8,192 cells).
BANDED = (180, 360)


@pytest.mark.parametrize('count', ['3', '7'])
def test_split_calls_give_one_threads_bytes_and_the_numpy_ones(kernel, monkeypatch, count):
    """Every thread count gives the same bytes: no cell's sum is ever split."""
    from world.moisture_transport import exchange_mix
    grid, u, v = _flow(shape=BANDED, seed=41, speed=30.0)
    rng = np.random.default_rng(43)
    fields = [rng.random(BANDED) + 0.05 for _ in range(3)]
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    reference = projected_sampler(grid, u, v, 30000.0)
    assert len(reference.flow['area']) >= 4 * 8192
    expected = [reference(field) for field in fields]
    expected_mix = exchange_mix(grid, fields[0], 0.45, (16, 8, 4, 2))
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    for threads in ('1', count):
        monkeypatch.setenv('ATLAS_TRANSPORT_THREADS', threads)
        assert kernel.threads() == int(threads)
        got = projected_sampler(grid, u, v, 30000.0).many(fields)
        for moved, want in zip(got, expected):
            assert moved.tobytes() == want.tobytes()
        assert exchange_mix(grid, fields[0], 0.45,
                            (16, 8, 4, 2)).tobytes() == expected_mix.tobytes()


def test_a_cancellation_inside_a_threaded_transport_stops_it(kernel, monkeypatch):
    """The threads live for one call; Cancel between substeps still stops it."""
    from world.jobs import GenerationCancelled
    grid, u, v = _flow(shape=BANDED, seed=47, speed=30.0)
    field = np.random.default_rng(53).random(BANDED) + 0.05
    monkeypatch.setenv('ATLAS_TRANSPORT_THREADS', '4')
    seen = []

    def pace(fraction):
        seen.append(fraction)
        if len(seen) == 2:
            raise GenerationCancelled('stop')

    sampler = projected_sampler(grid, u, v, 30000.0, pace=pace)
    assert sampler.diagnostics['cfl_substeps'] > 2
    with pytest.raises(GenerationCancelled):
        sampler(field)
    assert len(seen) == 2
    # Cancelling is not a kernel failure: the next solve still uses it.
    assert kernel.available()
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    expected = projected_sampler(grid, u, v, 30000.0)(field)
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    before = kernel.applied()
    assert projected_sampler(grid, u, v, 30000.0)(field).tobytes() == expected.tobytes()
    assert kernel.applied() == before + 1


def test_the_kernel_thread_count_follows_the_runs_limits(monkeypatch):
    from world import generation_performance as performance
    monkeypatch.delenv('ATLAS_TRANSPORT_THREADS', raising=False)
    # The cores are shared out between the seasons in flight, within the cap.
    assert performance.kernel_threads(4, cpus=18) == 4
    assert performance.kernel_threads(1, cpus=18) == performance.MAX_KERNEL_THREADS
    assert performance.kernel_threads(4, cpus=2) == 1
    # Low memory, and any run held to one season at a time, stays on one.
    with performance.worker_limit(1):
        assert performance.kernel_threads(1, cpus=18) == 1
        assert native_transport.threads() == 1
    with native_transport.thread_scope(3):
        assert native_transport.threads() == 3
        monkeypatch.setenv('ATLAS_TRANSPORT_THREADS', '5')
        assert native_transport.threads() == 5
        monkeypatch.setenv('ATLAS_TRANSPORT_THREADS', '1000')
        assert native_transport.threads() == native_transport.MAX_THREADS


def test_seasons_on_worker_threads_get_the_runs_share_of_threads(monkeypatch):
    """A season worker sees none of the run's thread-locals; it is handed them."""
    import threading
    from dataclasses import replace
    import world.generation_performance as performance
    from world.climate import Climate

    monkeypatch.delenv('ATLAS_TRANSPORT_THREADS', raising=False)
    monkeypatch.setattr(performance, 'workers_for', lambda *_a, **_k: 2)
    monkeypatch.setattr(performance, 'kernel_threads',
                        lambda seasons=1, **_k: 10 + seasons)
    seen = []
    original = Climate.precipitation

    def recorded(self, *args, **kwargs):
        seen.append((threading.current_thread().name, native_transport.threads()))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Climate, 'precipitation', recorded)
    w, h = 144, 72
    grid = Grid(w, h, CONFIG.radius_km)
    elevation = np.random.default_rng(11).random((h, w)) * 3000.0 - 500.0
    cfg = replace(CONFIG, width=w, height=h, seed=60613, moisture_iterations=4,
                  current_iterations=10)
    Climate(grid, cfg, elevation, elevation > 0.0).run()
    seasons = [threads for name, threads in seen if name.startswith('climate-season')]
    assert seasons and set(seasons) == {12}


def test_fields_mixed_together_match_each_mixed_alone(kernel, monkeypatch):
    """Eddy mixing and grid smoothing carry the tracers in one pass per offset."""
    from world.moisture_transport import exchange_many, exchange_mix, weighted_exchange
    h, w = BANDED
    grid = Grid(w, h, CONFIG.radius_km)
    rng = np.random.default_rng(59)
    fields = [rng.random(BANDED) * 2.0 for _ in range(3)]
    weight = 1.0 + rng.random(BANDED)
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    smooth = [exchange_mix(grid, field, 0.10) for field in fields]
    eddy = weighted_exchange(grid, 0.45, (16, 8, 4, 2), weight)
    eddied = [eddy(field) for field in fields]
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    monkeypatch.setenv('ATLAS_TRANSPORT_THREADS', '5')
    compiled = weighted_exchange(grid, 0.45, (16, 8, 4, 2), weight)
    for got, want in zip(exchange_many(grid, fields, 0.10), smooth):
        assert got.tobytes() == want.tobytes()
    for got, want in zip(compiled.many(fields), eddied):
        assert got.tobytes() == want.tobytes()


def test_a_grouped_flow_that_falls_back_keeps_the_reference_numbers(kernel, monkeypatch):
    """A flow grouped for the kernel holds only its grouped edges; if the
    kernel then refuses a call, the reference loop reads those and must sum
    every cell's bin in the order the ungrouped edges did."""
    grid, u, v = _flow(seed=53, speed=40.0)
    field = np.abs(np.random.default_rng(7).random(SHAPE)) + 0.05
    monkeypatch.setenv('ATLAS_TRANSPORT', '0')
    reference = projected_sampler(grid, u, v, 30000.0)
    monkeypatch.setenv('ATLAS_TRANSPORT', '1')
    grouped = projected_sampler(grid, u, v, 30000.0)
    assert grouped.flow['receiver'] is None and grouped.flow['starts'] is not None
    monkeypatch.setattr(native_transport, 'run_substeps_many', lambda *a, **k: None)
    np.testing.assert_array_equal(grouped(field), reference(field))
    assert grouped.diagnostics == reference.diagnostics

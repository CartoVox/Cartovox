"""Cache hits must be exact, current and bounded, including adversarial rewrites."""
from concurrent.futures import ThreadPoolExecutor
import os
from unittest.mock import patch

import numpy as np
import pytest

from world import cell_data, cell_inspector


@pytest.fixture(autouse=True)
def empty_cache():
    cell_data.clear_cache()
    yield
    cell_data.clear_cache()


def write(path, value=0):
    rng = np.random.default_rng(value)
    elevation = rng.normal(100, 1000, (37, 65)).astype(np.float32)
    fields = dict(elevation=elevation, land=elevation > 0,
                  temp_annual=rng.normal(15, 20, elevation.shape),
                  biome_id=np.full(elevation.shape, value % 4, np.int16))
    np.savez(path, **fields)  # equal file sizes permit timestamp-preserving edits
    return fields


def test_exact_values_across_tiles_edges_dtypes_and_repeated_reads(tmp_path):
    path = tmp_path / 'world_data.npz'
    fields = write(path, 17)
    with cell_data.open_cell_data(path) as data:
        for name, array in fields.items():
            assert data[name].shape == array.shape
            for row, col in [(0,0), (31,31), (32,32), (36,64), (5,50)]:
                a, b = data[name][row,col], array[row,col]
                assert a.dtype == b.dtype and a.tobytes() == b.tobytes()
    with patch.object(np.lib.npyio.NpzFile, '__getitem__', side_effect=AssertionError('decompressed a cache hit')):
        with cell_data.open_cell_data(path) as data:
            for name, array in fields.items():
                assert data[name][36,64] == array[36,64]


@pytest.mark.parametrize('replace', [False, True])
def test_same_size_and_mtime_edits_never_reuse_old_data(tmp_path, replace):
    path = tmp_path / 'world_data.npz'
    write(path, 2)
    with cell_data.open_cell_data(path) as data:
        old = data['elevation'][5,5]
    stamp = path.stat()
    if replace:
        other = tmp_path / 'next.npz'
        expected = write(other, 3)
        os.replace(other, path)
    else:
        expected = write(path, 3)
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert path.stat().st_size == stamp.st_size
    with cell_data.open_cell_data(path) as data:
        assert data['elevation'][5,5] != old
        assert data['elevation'][5,5] == expected['elevation'][5,5]


@pytest.mark.parametrize('change', ['archive', 'revision', 'delete'])
def test_mid_read_changes_are_refused(tmp_path, change):
    path = tmp_path / 'world_data.npz'
    write(path)
    with pytest.raises(ValueError, match='world changed'):
        with cell_data.open_cell_data(path) as data:
            data['elevation'][0,0]
            if change == 'archive':
                with path.open('ab') as stream:
                    stream.write(b'changed')
            elif change == 'revision':
                (tmp_path / 'world.json').write_text('{"active_revision":"new"}')
            else:
                try:
                    path.unlink()
                except PermissionError:
                    pytest.skip('The OS prevents deletion of this open archive')


def test_bounded_eviction_concurrent_worlds_and_recreation(tmp_path, monkeypatch):
    monkeypatch.setattr(cell_data, 'MAX_CACHE_BYTES', 5000)
    monkeypatch.setattr(cell_data, 'MAX_CACHE_ENTRIES', 3)
    paths = [tmp_path / f'{i}.npz' for i in range(4)]
    fields = [write(p, i) for i,p in enumerate(paths)]
    def read(i):
        for row,col in [(2,3),(33,64),(2,3)]:
            with cell_data.open_cell_data(paths[i]) as data:
                assert data['temp_annual'][row,col] == fields[i]['temp_annual'][row,col]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(read, range(4)))
    info = cell_data.cache_info()
    assert info['bytes'] <= 5000 and info['entries'] <= 3
    paths[0].unlink()
    with pytest.raises(FileNotFoundError):
        with cell_data.open_cell_data(paths[0]):
            pass
    changed = write(paths[0], 28)
    with cell_data.open_cell_data(paths[0]) as data:
        assert data['elevation'][2,3] == changed['elevation'][2,3]


@pytest.mark.parametrize('ground_metrics',[False,True])
def test_cell_response_equals_uncached_reader_and_independent_report_edits(tmp_path,ground_metrics):
    path = tmp_path / 'world_data.npz'
    fields = write(path, 9)
    fields['realm'] = np.zeros(fields['elevation'].shape, dtype=np.int16)
    if ground_metrics:
        from world.sphere import Grid
        from world.terrain_metrics import maximum_descent
        fields['terrain_slope_schema']=np.asarray(1,np.int16)
        fields['terrain_slope_m_m']=maximum_descent(
            Grid(65,37,3200.),fields['elevation']).astype('f4')
    np.savez(path, **fields)
    for latitude, longitude in [(0,0),(90,-180),(-90,180),(40,-50)]:
        actual = cell_inspector.inspect_world_cell(str(tmp_path), latitude, longitude)
        with patch.object(cell_inspector, 'open_cell_data', lambda p: np.load(p, allow_pickle=False)):
            expected = cell_inspector.inspect_world_cell(str(tmp_path), latitude, longitude)
        assert actual == expected
    # A revision need not change for independently edited display metadata.
    (tmp_path/'world_summary.json').write_text('{"names":{"realms":{"C1":"Fresh"}}}')
    result = cell_inspector.inspect_world_cell(str(tmp_path), 0,0)
    assert result['civilization']['realm'] == 'Fresh'
    (tmp_path/'world_summary.json').write_text('{"names":{"realms":{"C1":"Again"}}}')
    assert cell_inspector.inspect_world_cell(str(tmp_path), 0,0)['civilization']['realm'] == 'Again'


def test_nan_and_infinity_are_not_replaced_with_neighbouring_values(tmp_path):
    path = tmp_path/'world_data.npz'
    field = np.array([[np.nan, np.inf],[-np.inf, -0.]], dtype=np.float64)
    np.savez(path, elevation=field)
    for _ in range(2):
        with cell_data.open_cell_data(path) as data:
            for y in range(2):
                for x in range(2):
                    assert data['elevation'][y,x].tobytes() == field[y,x].tobytes()


def test_aborted_reads_do_not_publish_tiles_under_old_content_key(tmp_path):
    path = tmp_path/'world_data.npz'
    original = write(path, 9)
    with pytest.raises(ValueError):
        with cell_data.open_cell_data(path) as data:
            data['elevation'][1,1]
            (tmp_path/'world.json').write_text('{"active_revision":"changed"}')
    assert cell_data.cache_info() == {'bytes':0, 'entries':0}
    with cell_data.open_cell_data(path) as data:
        assert data['elevation'][1,1] == original['elevation'][1,1]


@pytest.mark.parametrize('dtype', ['>f8', '<f4', 'i8', 'u1'])
def test_fortran_fields_keep_dtype_order_and_values(tmp_path, dtype):
    path = tmp_path/'world_data.npz'
    array = np.asfortranarray(np.arange(35*67).reshape(35,67).astype(dtype))
    np.savez_compressed(path, elevation=array)
    for _ in range(2):
        with cell_data.open_cell_data(path) as data:
            for y,x in [(0,0),(32,33),(34,66)]:
                assert data['elevation'][y,x].tobytes() == array[y,x].tobytes()


def test_timestamp_blind_mid_read_rewrite_is_detected_by_content(tmp_path, monkeypatch):
    path = tmp_path/'world_data.npz'
    write(path, 4)
    monkeypatch.setattr(cell_data, '_stamp', lambda stat: 'unchanged')
    with pytest.raises(ValueError, match='world changed'):
        with cell_data.open_cell_data(path) as data:
            data['elevation'][1,1]
            with path.open('r+b') as stream:
                stream.seek(-1, 2)
                old = stream.read(1)
                stream.seek(-1, 2)
                stream.write(bytes([old[0] ^ 1]))
    assert cell_data.cache_info()['entries'] == 0


def test_path_and_handle_metadata_are_checked_separately(tmp_path, monkeypatch):
    path = tmp_path / 'world_data.npz'
    expected = write(path, 12)
    actual_path_stamp = cell_data._path_stamp
    # Simulate a Windows filesystem where pathname stat differs consistently
    # from descriptor stat for the same file, without changing its contents.
    monkeypatch.setattr(cell_data, '_path_stamp',
                        lambda p: ('path-only', *actual_path_stamp(p)))
    with cell_data.open_cell_data(path) as data:
        assert data['elevation'][1, 1] == expected['elevation'][1, 1]
    assert cell_data.cache_info()['entries'] > 0


def test_path_replacement_still_aborts_read(tmp_path, monkeypatch):
    path = tmp_path / 'world_data.npz'
    write(path)
    actual_path_stamp = cell_data._path_stamp
    calls = 0

    def changed_path_stamp(p):
        nonlocal calls
        calls += 1
        return (calls, *actual_path_stamp(p))

    monkeypatch.setattr(cell_data, '_path_stamp', changed_path_stamp)
    with pytest.raises(cell_data.WorldChangedError):
        with cell_data.open_cell_data(path) as data:
            data['elevation'][1, 1]
    assert calls == 2
    assert cell_data.cache_info()['entries'] == 0


def test_linked_archive_uses_selected_world_revision(tmp_path):
    source=tmp_path/'source';source.mkdir()
    world=tmp_path/'world';world.mkdir()
    write(source/'world_data.npz', 1)
    try:
        (world/'world_data.npz').symlink_to(source/'world_data.npz')
    except OSError:
        pytest.skip('File symlinks unavailable on this machine')
    with pytest.raises(ValueError, match='world changed'):
        with cell_data.open_cell_data(world/'world_data.npz') as data:
            data['elevation'][1,1]
            (world/'world.json').write_text('{"active_revision":"new"}')


def test_project_metadata_edits_do_not_invalidate_saved_cells(tmp_path):
    path = tmp_path / 'world_data.npz'
    expected = write(path, 6)
    manifest = tmp_path / 'world.json'
    manifest.write_text('{"active_revision":"r0001","name":"Before"}')
    with cell_data.open_cell_data(path) as data:
        assert data['elevation'][1, 1] == expected['elevation'][1, 1]
        manifest.write_text('{"name":"After","notes":"New notes",'
                            '"updated_at":123,"active_revision":"r0001"}')
    assert cell_data.cache_info()['entries'] > 0


def test_stacked_fields_read_one_cell_through_every_layer(tmp_path):
    # ZM1c: an Observed Earth world's lake bits (4, h, w) and the monthly
    # fields (12, h, w) raised "too many values to unpack": inspecting any
    # cell of an Observed Earth world failed.
    path = tmp_path / 'world_data.npz'
    rng = np.random.default_rng(3)
    bits = rng.integers(0, 2 ** 63, (4, 37, 65), dtype=np.uint64)
    months = rng.normal(10, 5, (12, 37, 65)).astype(np.float32)
    np.savez(path, observed_lake_subcells=bits, temp_monthly=months,
             elevation=np.zeros((37, 65), np.float32))
    with cell_data.open_cell_data(path) as data:
        for row, col in [(0, 0), (31, 33), (36, 64)]:
            assert int(data['observed_lake_subcells'][2, row, col]) == int(bits[2, row, col])
            np.testing.assert_array_equal(data['temp_monthly'][:, row, col], months[:, row, col])
            assert float(data['elevation'][row, col]) == 0.0
        with pytest.raises(IndexError):
            data['temp_monthly'][:, 37, 0]


def test_named_cells_reuse_exact_values_across_tiles_and_expire_on_rewrite(tmp_path):
    path = tmp_path / 'world_data.npz'
    fields = write(path)
    points = [(2, 64), (36, 1), (7, 2), (7, 2)]
    cell_data.warm_points(path, fields['land'].shape, points)
    with patch.object(np.lib.npyio.NpzFile, '__getitem__', side_effect=AssertionError('decoded twice')):
        with cell_data.open_cell_data(path) as data:
            for name, field in fields.items():
                for point in points:
                    assert data[name][point].tobytes() == field[point].tobytes()
    with cell_data.open_cell_data(path) as data:
        assert data['elevation'][2, 63] == fields['elevation'][2, 63]
    stamp = path.stat()
    new = write(path, 5)
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    with cell_data.open_cell_data(path) as data:
        assert data['elevation'][7, 2] == new['elevation'][7, 2]

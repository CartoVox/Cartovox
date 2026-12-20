"""A selected folder must be the missing world and cannot replace another."""
import io
import json

import pytest

from world.project_backup import pack_located_folder, import_project_backup


def _folder(entries):
    files = [('world.json', b'{"id":"original","name":"Moved"}'),
             ('world_summary.json', b'{}'), ('world_data.npz', b'original'), *entries]
    return (json.dumps([(name, len(data)) for name, data in files]).encode()
            + b'\n' + b''.join(data for _, data in files))


@pytest.mark.parametrize("extra", ['../outside', 'C:/outside', 'a\\b', 'a/../b', '/a', 'world.json', 'WORLD.JSON'])
def test_rejects_unsafe_or_repeated_member(extra):
    data = _folder([(extra, b'bad')])
    with pytest.raises(ValueError):
        pack_located_folder(io.BytesIO(data), len(data), io.BytesIO(), 'original')


def test_recovery_requires_the_matching_world_and_all_bytes():
    data = _folder([])
    for key, raw in [('other', data), ('../original', data), ('original', data[:-1]), ('original', data + b'x')]:
        with pytest.raises(ValueError):
            pack_located_folder(io.BytesIO(raw), len(raw), io.BytesIO(), key)


def test_wrong_case_or_oversize_zip_name_rejected_before_import():
    for data in (_folder([]).replace(b'world.json', b'WORLD.JSON'), _folder([('x' * 65536, b'')])):
        with pytest.raises(ValueError):
            pack_located_folder(io.BytesIO(data), len(data), io.BytesIO(), 'original')


def test_preserves_world_id_and_leaves_occupied_destination_alone(tmp_path):
    worlds = tmp_path / 'worlds'
    worlds.mkdir()
    upload = tmp_path / 'upload'
    data = _folder([('writing/notes.txt', b'kept')])
    with upload.open('w+b') as target:
        pack_located_folder(io.BytesIO(data), len(data), target, 'original')
    import_project_backup(str(upload), str(worlds), restore_id='original')
    restored = worlds / 'original'
    assert (restored / 'writing/notes.txt').read_bytes() == b'kept'
    assert json.loads((restored / 'world.json').read_text())['name'] == 'Moved'
    (restored / 'writing/notes.txt').write_bytes(b'edited')
    with pytest.raises(ValueError, match='occupied'):
        import_project_backup(str(upload), str(worlds), restore_id='original')
    assert (restored / 'writing/notes.txt').read_bytes() == b'edited'

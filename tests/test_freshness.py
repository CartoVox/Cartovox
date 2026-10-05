"""Derived metadata never substitutes for canonical simulation inputs."""
import json

import pytest

from world.freshness import file_hash, source_record


def test_summary_bookkeeping_and_formatting_are_neutral(tmp_path):
    path = tmp_path / 'world_summary.json'
    original = {'names': {'world': 'Home'}, 'cradles': [{'lat': 12}]}
    path.write_text(json.dumps(original))
    before = source_record(str(tmp_path), path.name)
    changed = {**original, 'atlas_render': {'completed': 2}, 'atlas_plates': [{'path': 'new.png'}],
               'atlas_edition': {'page': 'a4'}, 'build_timings': {'seconds': 3}}
    path.write_text(json.dumps(changed, indent=2))
    assert source_record(str(tmp_path), path.name) == before
    changed['cradles'][0]['lat'] = 13
    path.write_text(json.dumps(changed))
    assert source_record(str(tmp_path), path.name) != before


@pytest.mark.parametrize('content', ['broken', '[]'])
def test_damaged_canonical_summary_cannot_reuse_healthy_identity(tmp_path, content):
    path = tmp_path / 'world_summary.json'
    path.write_text('{}')
    healthy = source_record(str(tmp_path), path.name)
    path.write_text(content)
    damaged = source_record(str(tmp_path), path.name)
    assert damaged != healthy and damaged['unreadable']


def test_portable_hash_tracks_content_and_missing_inputs(tmp_path):
    path = tmp_path / 'world_data.npz'
    assert file_hash(path) == 'missing'
    path.write_bytes(b'fields')
    before = file_hash(path)
    path.write_bytes(b'fields')
    assert file_hash(path) == before
    path.write_bytes(b'changed')
    assert file_hash(path) != before


def test_equal_size_and_mtime_replacement_changes_interactive_identity(tmp_path):
    import os
    path = tmp_path / 'world_data.npz'
    path.write_bytes(b'first')
    before = source_record(str(tmp_path), path.name)
    old = path.stat()
    replacement = tmp_path / 'replacement'
    replacement.write_bytes(b'later')
    os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
    os.replace(replacement, path)
    assert source_record(str(tmp_path), path.name) != before


def test_shared_digest_preserves_portable_serialization_conventions():
    import hashlib
    from world.freshness import digest
    value = {'place': 'São', 'distance': 4.5}
    for ensure_ascii in (False, True):
        old = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                       ensure_ascii=ensure_ascii).encode()).hexdigest()
        assert digest(value, ensure_ascii=ensure_ascii) == old
    with pytest.raises(ValueError):
        digest({'bad': float('nan')}, allow_nan=False)


@pytest.mark.parametrize('name', ['world_summary.json', 'world_data.npz'])
def test_symlinked_input_identity_tracks_retargeting_and_damage(tmp_path, name):
    from world.freshness import input_stamp
    first, second = tmp_path / 'first', tmp_path / 'second'
    first.mkdir(); second.mkdir()
    content = '{"names":{"world":"North"}}' if name.endswith('.json') else 'first fields'
    (first / name).write_text(content)
    (second / name).write_text(content.replace('North', 'South').replace('first', 'other'))
    alias = tmp_path / 'alias'
    try:
        alias.symlink_to(first, target_is_directory=True)
    except OSError as error:
        pytest.skip(f'Test host cannot create directory symlinks: {error}')
    original = input_stamp(alias, [name])
    assert original == input_stamp(first, [name])
    assert file_hash(alias / name) == file_hash(first / name)
    alias.unlink(); alias.symlink_to(second, target_is_directory=True)
    assert input_stamp(alias, [name]) != original
    assert file_hash(alias / name) == file_hash(second / name)
    if name.endswith('.json'):
        (second / name).write_text('{broken')
        assert source_record(alias, name)['unreadable']
    (second / name).unlink()
    assert source_record(alias, name)['missing']

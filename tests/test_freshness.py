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


def test_what_a_build_writes_late_moves_only_the_drawings_that_read_it(tmp_path):
    """Lore, arms, flags and city plans land minutes after a map is ready.
    Counted in every drawing's revision, they redrew a new world's tiles and
    pictures under its author."""
    from world.freshness import SUMMARY_WRITTEN_LATE, input_stamp
    from world.map_tiles import revision, window_revision
    from world.render_cache import view_revision
    from world.upsample import SCALED_VIEW_REGISTRY, unread_summary_parts
    path = tmp_path / 'world_summary.json'
    summary = {'names': {'world': 'Home'}, 'cradles': [{'lat': 12}]}
    path.write_text(json.dumps(summary))
    world = str(tmp_path)
    readers = [view for view in SCALED_VIEW_REGISTRY if not unread_summary_parts(view)]
    others = [view for view in SCALED_VIEW_REGISTRY if unread_summary_parts(view)]
    assert readers and others

    def marks():
        return ([revision(world), *(view_revision(world, view) for view in others)],
                [window_revision(world), input_stamp(world),
                 *(view_revision(world, view) for view in readers)])

    ground, whole = marks()
    path.write_text(json.dumps({**summary, **{key: [1] for key in SUMMARY_WRITTEN_LATE}}))
    later_ground, later_whole = marks()
    assert later_ground == ground
    assert all(a != b for a, b in zip(whole, later_whole, strict=True))
    path.write_text(json.dumps({**summary, 'names': {'world': 'Away'}}))
    assert all(a != b for a, b in zip(ground, marks()[0], strict=True))

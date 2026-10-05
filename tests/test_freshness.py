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

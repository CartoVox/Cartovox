"""Disk drawing recovery, immutable saved copies, and failed-save preservation."""
import base64
import json

import numpy as np
import pytest

from studio_routes.actions import dispatch_action_route
from world import drawing_drafts, paths


def drawing():
    heights = np.full((8, 16), .612345, dtype='<f4')
    return json.dumps(dict(version=4, width=16, height=8,
                          field=base64.b64encode(np.full(128, 156, dtype=np.uint8)).decode(),
                          field_float32=base64.b64encode(heights.tobytes()).decode(),
                          labels=[dict(x=4, y=3, text='Keep this name', kind='place')],
                          pending=dict(activeOutline=dict(points=[[1, 2], [3, 4]]))))


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(drawing_drafts, 'data_root', lambda: tmp_path)
    return tmp_path


def call(**body):
    return dispatch_action_route('/api/drawing-drafts', body=body, context={})


def test_saved_copy_and_draft_survive_an_independent_read(root):
    text = drawing()
    assert call(action='save', id='a' * 32, revision=0, text=text).status == 200
    assert call(action='save', id='b' * 32, revision=0, kind='saved', name='My first map', text=text).status == 200
    rows = call(action='list').body['drafts']
    assert {row['kind'] for row in rows} == {'draft', 'saved'}
    read = call(action='read', id='b' * 32).body['draft']
    assert read['text'] == text and read['name'] == 'My first map'
    parsed = drawing_drafts.validate_text(read['text'])
    assert parsed['pending']['activeOutline']['points'] == [[1, 2], [3, 4]]
    assert np.frombuffer(base64.b64decode(parsed['field_float32']), dtype='<f4')[0] == np.float32(.612345)


def test_stale_saves_and_saved_copy_overwrites_are_refused(root):
    text = drawing()
    assert call(action='save', id='a' * 32, text=text).status == 200
    path = root / 'drawing-drafts' / ('a' * 32 + '.json')
    before = path.read_bytes()
    assert call(action='save', id='a' * 32, revision=0, text=text).status == 409
    assert path.read_bytes() == before
    assert call(action='save', id='b' * 32, kind='saved', text=text).status == 200
    assert call(action='save', id='b' * 32, revision=1, text=text).status == 400


def test_corrupt_drafts_are_reported_without_overwriting(root):
    folder = root / 'drawing-drafts'; folder.mkdir()
    path = folder / ('a' * 32 + '.json'); path.write_text('damaged author file')
    assert call(action='list').body == {'drafts': [], 'damaged': 1}
    assert call(action='save', id='a' * 32, text=drawing()).status == 400
    assert path.read_text() == 'damaged author file'


@pytest.mark.parametrize('change', [dict(width=4000), dict(field='broken'),
                                  dict(field_float32=base64.b64encode(np.full(128, np.nan, dtype='<f4')).decode()),
                                  dict(pending=dict(activeOutline='not an outline'))])
def test_invalid_drafts_cannot_replace_a_good_save(root, change):
    text = drawing(); call(action='save', id='a' * 32, text=text)
    path = root / 'drawing-drafts' / ('a' * 32 + '.json'); before = path.read_bytes()
    invalid = json.dumps(dict(json.loads(text), **change))
    assert call(action='save', id='a' * 32, revision=1, text=invalid).status == 400
    assert path.read_bytes() == before


def test_disk_error_keeps_the_previous_saved_drawing(root, monkeypatch):
    call(action='save', id='a' * 32, text=drawing())
    path = root / 'drawing-drafts' / ('a' * 32 + '.json'); before = path.read_bytes()
    def fail(*args, **kwargs):
        raise OSError('disk full')
    monkeypatch.setattr(drawing_drafts, 'atomic_write_json', fail)
    response = call(action='save', id='a' * 32, revision=1, text=drawing())
    assert response.status == 500 and 'not saved' in response.body['error']
    assert path.read_bytes() == before


def test_trace_draft_keeps_a_portable_exact_original_drawing(root):
    original = drawing()
    traced = json.dumps(dict(json.loads(drawing()), drawing_before_trace=original))
    assert call(action='save', id='c' * 32, text=traced).status == 200
    restored = call(action='read', id='c' * 32).body['draft']['text']
    assert json.loads(restored)['drawing_before_trace'] == original
    assert drawing_drafts.validate_text(restored)['drawing_before_trace'] == original


@pytest.mark.parametrize('previous', ['broken', 42, json.dumps(dict(json.loads(drawing()),
                                                                 drawing_before_trace=drawing()))])
def test_invalid_or_nested_trace_recovery_cannot_replace_a_good_drawing(root, previous):
    call(action='save', id='c' * 32, text=drawing())
    path = root / 'drawing-drafts' / ('c' * 32 + '.json'); before = path.read_bytes()
    traced = json.dumps(dict(json.loads(drawing()), drawing_before_trace=previous))
    assert call(action='save', id='c' * 32, revision=1, text=traced).status == 400
    assert path.read_bytes() == before


def test_drawing_and_tracing_drafts_move_with_the_save_folder(tmp_path):
    source, destination = tmp_path / 'old', tmp_path / 'new'
    for category in ('drawing-drafts', 'tracing-drafts'):
        folder = source / category; folder.mkdir(parents=True)
        (folder / 'author.json').write_text('keep my progress')
    paths._copy_world_library(source, destination)
    for category in ('drawing-drafts', 'tracing-drafts'):
        assert (destination / category / 'author.json').read_text() == 'keep my progress'


def test_mesh_limit_explains_that_no_file_was_saved(monkeypatch):
    import io
    from PIL import Image
    from world import terrain_interchange
    stream = io.BytesIO(); Image.new('L', (32, 16), 160).save(stream, format='PNG')
    def refuse(*args):
        raise ValueError('That mesh would exceed 2,200,000 triangles. Choose a lower detail.')
    monkeypatch.setattr(terrain_interchange, 'mesh_bytes', refuse)
    for kind in ('stl', 'obj'):
        result = dispatch_action_route('/api/world-canvas/export', body=dict(format=kind,
            data_url='data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()), context={})
        assert result.status == 400 and result.body['code'] == 'drawing_mesh_limit'
        assert 'file was not saved' in result.body['error'] and 'Heightmap PNG' in result.body['error']

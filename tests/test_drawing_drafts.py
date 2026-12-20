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
    text = json.dumps(dict(json.loads(drawing()), source_name='Coast.png'))
    assert call(action='save', id='a' * 32, revision=0, text=text).status == 200
    assert call(action='save', id='b' * 32, revision=0, kind='saved', name='My first map', text=text).status == 200
    rows = call(action='list').body['drafts']
    assert {row['kind'] for row in rows} == {'draft', 'saved'}
    assert all(row['thumbnail'].startswith('data:image/png;base64,') and row['source_name'] == 'Coast.png' for row in rows)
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


def test_a_drawing_can_be_deleted_and_a_missing_one_says_so(root):
    assert call(action='save', id='a' * 32, text=drawing()).status == 200
    assert call(action='delete', id='a' * 32).body == {'id': 'a' * 32, 'deleted': True}
    assert call(action='list').body == {'drafts': [], 'damaged': 0}
    assert call(action='delete', id='a' * 32).status == 404
    assert call(action='read', id='a' * 32).status == 404


def test_saving_a_deleted_draft_is_missing_not_a_conflict(root):
    # Deleted on disk since it was opened: nothing newer exists to protect.
    assert call(action='save', id='a' * 32, revision=3, text=drawing()).status == 404
    assert call(action='save', id='a' * 32, revision=0, text=drawing()).status == 200
    assert call(action='save', id='a' * 32, revision=0, text=drawing()).status == 409


def test_only_the_newest_automatic_copies_are_kept(root, monkeypatch):
    from datetime import datetime, timedelta, timezone

    class Clock:
        ticks = iter(range(1000))

        @classmethod
        def now(cls, zone):
            return datetime(2026, 10, 15, tzinfo=zone) + timedelta(seconds=next(cls.ticks))
    monkeypatch.setattr(drawing_drafts, 'datetime', Clock)
    for index in range(3):
        assert call(action='save', id=f'{index:032x}', text=drawing()).status == 200
        assert call(action='save', id=f'{index + 16:032x}', kind='saved', text=drawing()).status == 200
    kept = drawing_drafts.BACKUPS_KEPT
    for index in range(kept + 3):
        assert call(action='save', id=f'{index + 32:032x}', kind='backup', name=f'copy {index}',
                    text=drawing()).status == 200
    rows = call(action='list').body['drafts']
    kinds = [row['kind'] for row in rows]
    # Drafts and copies the author saved are never pruned.
    assert kinds.count('draft') == 3 and kinds.count('saved') == 3
    assert [row['name'] for row in rows if row['kind'] == 'backup'] == [
        f'copy {index}' for index in reversed(range(3, kept + 3))]
    # A backup is a copy: it cannot be overwritten.
    assert call(action='save', id=f'{kept + 34:032x}', revision=1, text=drawing()).status == 400


def test_listing_and_reading_do_not_wait_for_the_save_lock(root):
    import threading
    call(action='save', id='a' * 32, text=drawing())
    # A save in progress writes a temporary file: it is not a damaged drawing.
    (root / 'drawing-drafts' / '.tmp-unfinished.json').write_text('partial')
    held, release, done = threading.Event(), threading.Event(), {}

    def hold():
        with drawing_drafts._LOCK:
            held.set()
            release.wait(5)

    def browse():
        done['list'] = call(action='list').body
        done['read'] = call(action='read', id='a' * 32).status
    holder = threading.Thread(target=hold)
    holder.start()
    held.wait(5)
    reader = threading.Thread(target=browse)
    reader.start()
    reader.join(5)
    finished = not reader.is_alive()
    release.set()
    holder.join(5)
    reader.join(5)
    assert finished
    assert done['list']['damaged'] == 0 and len(done['list']['drafts']) == 1 and done['read'] == 200


def test_painted_biomes_survive_autosave_and_a_rejected_short_raster(root):
    width, height = 100, 50
    cells = width * height
    paint = bytearray([255]) * cells
    paint[cells // 2] = 16
    draft = dict(version=4, width=width, height=height,
                 field=base64.b64encode(bytes(cells)).decode(),
                 biomes=base64.b64encode(paint).decode())
    saved = call(action='save', id='f' * 32, revision=0, text=json.dumps(draft))
    assert saved.status == 200
    for invalid in ('???', base64.b64encode(paint[:-1]).decode()):
        rejected = call(action='save', id='f' * 32, revision=1,
                        text=json.dumps({**draft, 'biomes': invalid}))
        assert rejected.status == 400
    restored = json.loads(call(action='read', id='f' * 32).body['draft']['text'])
    assert base64.b64decode(restored['biomes']) == paint

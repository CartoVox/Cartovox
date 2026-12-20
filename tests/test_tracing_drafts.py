"""Disk durability, portable tracing files, corruption and concurrent-edit recovery."""
import base64
import copy
import io
import json

import pytest
from PIL import Image

from world import tracing_drafts as td
from studio_routes.actions import dispatch_action_route


def draft():
    stream = io.BytesIO()
    Image.new('RGB', (64, 32), (70, 110, 150)).save(stream, format='PNG')
    return dict(format='cartovox-tracing-draft', version=1, name='Map with an unfinished coast',
                source_width=64, source_height=32,
                source_data_url='data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode(),
                land_mask_data_url='', polygons=[{'kind': 'land', 'points': [[1, 2], [20, 2], [20, 25]]}],
                active={'kind': 'water', 'points': [[5, 6], [8, 9]]},
                history=[{'polygons': []}], future=[], tool='pan', opacity=.4,
                view={'zoom': 3, 'x': -45, 'y': -25}, magnetic=True, smoothing=.25, min_area=3)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(td, 'data_root', lambda: tmp_path)
    return tmp_path / 'tracing-drafts'


def save(raw, revision=0, identifier='a' * 32):
    return td.draft_action(dict(action='save', id=identifier, revision=revision, draft=raw))


def test_restart_round_trip_includes_open_outline_image_view_and_undo(store):
    original = draft()
    saved = save(original)
    assert saved['revision'] == 1
    assert td.draft_action({'action': 'list'})['drafts'][0]['thumbnail'].startswith('data:image/png;base64,')
    assert len(td.draft_action({'action': 'list'})['drafts']) == 1
    loaded = td.draft_action({'action': 'read', 'id': saved['id']})['draft']
    assert td.validate_draft(loaded) == td.validate_draft(original)
    # Subsequent edits omit the large immutable reference image from requests.
    updated = copy.deepcopy(original)
    updated.pop('source_data_url'); updated.pop('land_mask_data_url')
    updated['active']['points'].append([10, 12])
    updated['land_mask_data_url'] = original['source_data_url']
    assert save(updated, revision=1)['revision'] == 2
    persisted = json.loads((store / ('a' * 32 + '.json')).read_text())
    assert persisted['source_data_url'] == original['source_data_url']
    assert persisted['active']['points'][-1] == [10, 12]
    assert persisted['land_mask_data_url'] == updated['land_mask_data_url']
    # Portable JSON needs no matching local file or draft identity.
    assert td.draft_action({'action': 'validate', 'draft': persisted})['draft']['active'] == updated['active']


def test_stale_client_and_failed_disk_write_leave_last_good_draft(store, monkeypatch):
    original = draft(); save(original)
    path = store / ('a' * 32 + '.json')
    previous = path.read_bytes()
    with pytest.raises(td.DraftConflict):
        save(draft())
    assert path.read_bytes() == previous
    def fail(*args, **kwargs):
        raise OSError('disk full')
    monkeypatch.setattr(td, 'atomic_write_json', fail)
    with pytest.raises(OSError):
        save(draft(), revision=1)
    assert path.read_bytes() == previous


@pytest.mark.parametrize('corrupt', ['version', 'nan', 'image', 'dimensions', 'outline', 'history', 'external'])
def test_malformed_portable_file_is_rejected_without_overwriting_work(store, corrupt):
    original = draft(); save(original)
    broken = copy.deepcopy(original)
    if corrupt == 'version': broken['version'] = 999
    if corrupt == 'nan': broken['active']['points'][0][0] = float('nan')
    if corrupt == 'image': broken['source_data_url'] = 'data:image/png;base64,YQ=='
    if corrupt == 'dimensions': broken['source_width'] = 80
    if corrupt == 'outline': broken['polygons'][0]['points'] = []
    if corrupt == 'history': broken['history'] = [None]
    if corrupt == 'external': broken['source_data_url'] = 'https://example.com/map.png'
    with pytest.raises(ValueError): td.validate_draft(broken)
    assert td.draft_action({'action': 'read', 'id': 'a' * 32})['draft']['active'] == original['active']


def test_corrupt_files_are_reported_and_preserved_and_ids_cannot_escape(store):
    store.mkdir()
    path = store / ('b' * 32 + '.json'); path.write_text('{truncated')
    assert td.draft_action({'action': 'list'}) == {'drafts': [], 'damaged': 1}
    assert path.read_text() == '{truncated'
    path.write_text('[]')
    assert td.draft_action({'action': 'list'})['damaged'] == 1
    with pytest.raises(ValueError): td.draft_action({'action': 'read', 'id': '../outside'})


def test_route_saves_reads_and_reports_conflicts(store):
    def request(body):
        return dispatch_action_route('/api/tracing-drafts', body=body, context={})
    body = dict(action='save', id='c' * 32, revision=0, draft=draft())
    assert request(body).status == 200
    assert request(body).status == 409
    response = request({'action': 'read', 'id': 'c' * 32})
    assert response.body['draft']['active'] == draft()['active']
    assert request({'action': 'read', 'id': 'd' * 32}).status == 404


def corrections(width=32, height=16, size=None):
    """Painted corrections as the coastline panel encodes them."""
    stream = io.BytesIO()
    image = Image.new('RGB', size or (width, height), (128, 0, 0))
    image.putpixel((3, 4), (0, 0, 0))        # painted water
    image.putpixel((5, 6), (255, 255, 0))    # painted land, protected
    image.save(stream, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()


def detection(**changes):
    return dict(dict(mode='dark-land', sensitivity=60, close_gaps=0, min_area=1, invert=True, cleanup=False,
                     samples=[{'x': .25, 'y': .5, 'kind': 'water'}], width=32, height=16,
                     corrections_data_url=corrections()), **changes)


def test_painted_corrections_and_detection_settings_survive_save_read_and_list(store):
    """The tester painted the detection and pressed Save now; reopening lost it.

    Painting corrects only the detection preview, and the draft kept outlines
    alone. An empty draft also listed exactly like a full one, so Load draft
    looked like a button that did nothing.
    """
    painted = dict(draft(), polygons=[], active=None, detection=detection())
    saved = save(painted)
    loaded = td.draft_action({'action': 'read', 'id': saved['id']})['draft']
    assert loaded['detection'] == detection()
    # Later autosaves send the corrections again; they replace the old ones.
    repainted = dict(painted, detection=detection(corrections_data_url='', samples=[]))
    repainted.pop('source_data_url')
    save(repainted, revision=1)
    assert td.draft_action({'action': 'read', 'id': saved['id']})['draft']['detection']['corrections_data_url'] == ''
    save(dict(repainted, detection=detection()), revision=2)
    other = save(dict(draft(), detection=None), identifier='e' * 32)
    rows = {row['id']: row['contents'] for row in td.draft_action({'action': 'list'})['drafts']}
    assert rows[saved['id']] == {'land': 0, 'water': 0, 'open': False, 'corrections': True, 'marks': 1}
    assert rows[other['id']] == {'land': 1, 'water': 0, 'open': True, 'corrections': False, 'marks': 0}
    # A draft from before corrections were kept still opens, with none.
    assert 'detection' not in td.draft_action({'action': 'read', 'id': other['id']})['draft']


@pytest.mark.parametrize('broken', [
    {'mode': 'guess'}, {'width': 31.5}, {'close_gaps': 9}, {'sensitivity': float('nan')},
    {'samples': [{'x': 2, 'y': .5, 'kind': 'water'}]}, {'samples': [{'x': .1, 'y': .1, 'kind': 'lava'}]},
    {'samples': [{'x': .1, 'y': .1, 'kind': 'land'}] * 65},
    {'corrections_data_url': corrections(size=(30, 16))},
    {'corrections_data_url': 'data:image/jpeg;base64,' + corrections().split(',')[1]},
    {'corrections_data_url': 'data:image/png;base64,YQ=='},
])
def test_damaged_detection_is_refused_before_any_draft_changes(store, broken):
    original = dict(draft(), detection=detection())
    save(original)
    with pytest.raises(ValueError):
        save(dict(original, detection=detection(**broken)), revision=1)
    assert td.draft_action({'action': 'read', 'id': 'a' * 32})['draft']['detection'] == detection()
    with pytest.raises(ValueError):
        td.validate_draft(dict(original, detection='painted'))


def test_a_combined_pictures_gaps_survive_save_and_read(store):
    """A trace of several files combined reads its gaps as no part of the map
    when it is resumed; any other draft carries nothing new."""
    assert 'gaps' not in td.validate_draft(draft())
    assert 'gaps' not in td.validate_draft(dict(draft(), gaps='yes'))
    saved = save(dict(draft(), gaps=True))
    loaded = td.draft_action({'action': 'read', 'id': saved['id']})['draft']
    assert loaded['gaps'] is True


def test_a_picture_over_the_old_96_mb_cap_saves_as_a_draft(store):
    # The draft was capped at 96 MB in all while the importer took 256 MB
    # files: tracing any map over about 70 MB could never be kept, and every
    # autosave was refused. A 75 MB picture (100 MB as base64) now saves.
    from world.import_limits import MAX_SOURCE_BYTES
    from studio_routes.request import MAX_DRAWING_DRAFT_BODY_BYTES, MAX_TRACING_DRAFT_BODY_BYTES
    assert td.MAX_DRAFT_BYTES >= 4 * MAX_SOURCE_BYTES / 3 + 96 * 1024 * 1024
    assert MAX_TRACING_DRAFT_BODY_BYTES > td.MAX_DRAFT_BYTES
    assert MAX_DRAWING_DRAFT_BODY_BYTES == 96 * 1024 * 1024
    stream = io.BytesIO()
    Image.new('RGB', (64, 32), (70, 110, 150)).save(stream, format='PNG')
    # A PNG reads to its end chunk; what follows stands in for a big picture.
    big = stream.getvalue() + bytes(75 * 1024 * 1024)
    raw = dict(draft(), source_data_url='data:image/png;base64,' + base64.b64encode(big).decode())
    assert len(raw['source_data_url']) > 96 * 1024 * 1024
    assert save(raw)['revision'] == 1
    assert td.draft_action({'action': 'read', 'id': 'a' * 32})['draft']['source_data_url'] == raw['source_data_url']


def test_a_body_over_the_limit_is_read_before_its_413_is_sent():
    # A 413 sent with the body unread, on a connection then closed, is a
    # reset: WebView2 reported it as "Failed to fetch" with no status at all.
    import studio

    class Handler(studio.StudioHandler):
        def __init__(self, body):  # noqa: D401 - no socket
            self.sent = {}
            self.rfile = io.BytesIO(body)
            self.wfile = io.BytesIO()
            self.headers = {'Content-Length': str(len(body))}

        def send_response(self, code, message=None):
            self.sent['status'] = code

        def send_header(self, key, value):
            self.sent[key] = value

        def end_headers(self):
            pass

    handler = Handler(b'{"x": "' + b'A' * 5_000_000 + b'"}')
    body, ok = handler._read_json_body(1024 * 1024)
    assert (body, ok) == (None, False)
    assert handler.sent['status'] == 413
    assert handler.sent['Connection'] == 'close' and handler.close_connection
    assert handler.rfile.read() == b''
    answer = json.loads(handler.wfile.getvalue())
    assert answer['reason'] == 'too_large' and answer['limit_bytes'] == 1024 * 1024

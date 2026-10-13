"""Prepare first-open geometry outside the document snapshot transaction."""
from concurrent.futures import ThreadPoolExecutor
import json
import threading

from studio_routes.world_read import dispatch_world_read_route
from tests.test_divisions import _saved_world
from world import divisions, political_maps
from world.document_lock import document_lock
from world.manifest import atomic_write_json


def read_overlay(path):
    return dispatch_world_read_route(f'/api/worlds/{path.name}/lore-map',
                                    query={}, worlds_root=str(path.parent))


def test_first_open_geometry_allows_saves_and_overlay_uses_latest_documents(tmp_path, monkeypatch):
    path = _saved_world(tmp_path)
    other = tmp_path/'other-project'
    other.mkdir()
    divided, finish = threading.Event(), threading.Event()
    original = divisions.geometry_for

    def paused(*args, **kwargs):
        result = original(*args, **kwargs)
        divided.set()
        assert finish.wait(15)
        return result

    monkeypatch.setattr(divisions, 'geometry_for', paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(read_overlay, path)
        try:
            assert divided.wait(10)
            # The actual first-open division is paused, rather than merely
            # delaying a precomputed or fake route response.
            with document_lock(other, timeout=.1):
                atomic_write_json(other/'note.json', {'saved': True})
            with document_lock(path, timeout=.1):
                summary = json.loads((path/'world_summary.json').read_text())
                lore = json.loads((path/'world_lore.json').read_text())
                summary['names']['cities']['C1'] = 'Bellcast'
                lore['realms'][0]['capital'] = 'Bellcast'
                atomic_write_json(path/'world_summary.json', summary)
                atomic_write_json(path/'world_lore.json', lore)
            assert not request.done()
        finally:
            finish.set()
        response = request.result(timeout=15)
    assert response.status == 200
    assert any(row['name'] == 'Bellcast' for row in response.body['features'])
    lore = json.loads((path/'world_lore.json').read_text())
    assert lore['realms'][0]['capital'] == 'Bellcast'
    assert lore['provinces'] and divisions.named_rows(str(path))
    assert (path/'codex/_generated/Divisions.md').is_file()


def test_snapshot_finishes_publication_deferred_by_an_active_save(tmp_path, monkeypatch):
    path = _saved_world(tmp_path)
    holding, finish_save, prepared = threading.Event(), threading.Event(), threading.Event()
    original_prepare = political_maps.ensure_saved

    def observed_prepare(world_dir, **kwargs):
        result = original_prepare(world_dir, **kwargs)
        if kwargs.get('prepare', True):
            prepared.set()
        return result

    # Keep this contention probe short while retaining the same bounded-save
    # versus indefinitely waiting snapshot distinction as the real server.
    def short_lock(directory, **kwargs):
        return document_lock(directory, **({'timeout': .05} if not kwargs else kwargs))

    monkeypatch.setattr(political_maps, 'ensure_saved', observed_prepare)
    monkeypatch.setattr('world.document_lock.document_lock', short_lock)

    def save():
        with document_lock(path):
            holding.set()
            assert finish_save.wait(15)

    with ThreadPoolExecutor(max_workers=2) as pool:
        saving = pool.submit(save)
        try:
            assert holding.wait(5)
            request = pool.submit(read_overlay, path)
            assert prepared.wait(10)
            assert str(path.resolve()) in political_maps._PENDING
            assert not request.done()
        finally:
            finish_save.set()
        saving.result(timeout=5)
        response = request.result(timeout=15)
    assert response.status == 200
    assert str(path.resolve()) not in political_maps._PENDING
    assert json.loads((path/'world_lore.json').read_text())['provinces']
    assert (path/'codex/_generated/Divisions.md').is_file()

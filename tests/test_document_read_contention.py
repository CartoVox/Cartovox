"""Reference endpoints wait for a complete save without becoming writers."""
from concurrent.futures import ThreadPoolExecutor
import json
import threading

import pytest

from studio_routes.world_read import dispatch_world_read_route
from tests.test_divisions import _saved_world
from world import political_maps
from world.document_lock import DocumentBusy, TIMEOUT, document_lock
from world.manifest import atomic_write_json


def test_reference_reads_wait_past_write_timeout_and_see_complete_save(tmp_path):
    path = _saved_world(tmp_path)
    political_maps.ensure_saved(str(path))
    summary = json.loads((path / 'world_summary.json').read_text())
    lore = json.loads((path / 'world_lore.json').read_text())
    summary['names']['cities']['C1'] = 'Bellcast'
    lore['realms'][0]['capital'] = 'Bellcast'
    # Gazetteer and dossiers join the summary's names to the lore's realms;
    # the lore-map also reads the generated pages in the same transaction.
    written, finish = threading.Event(), threading.Event()
    errors = []

    def save():
        try:
            with document_lock(path):
                atomic_write_json(path / 'world_summary.json', summary)
                written.set()
                assert finish.wait(15)
                from world.codex import build_codex_vault
                build_codex_vault(str(path), lore, summary)
        except BaseException as error:
            errors.append(error)

    saver = threading.Thread(target=save)
    saver.start()
    assert written.wait(5)
    started = [threading.Event() for _ in range(3)]

    def read(index, suffix, query):
        started[index].set()
        return dispatch_world_read_route(
            f'/api/worlds/{path.name}/{suffix}', query=query,
            worlds_root=str(path.parent))

    with ThreadPoolExecutor(max_workers=3) as pool:
        requests = [pool.submit(read, index, suffix, query) for index, (suffix, query) in enumerate([
            ('gazetteer', {}),
            ('gazetteer/entry', {'id': ['cities:C1']}),
            ('lore-map', {}),
        ])]
        try:
            assert all(event.wait(5) for event in started)
            # Actual write contention keeps its bounded conflict protection.
            with pytest.raises(DocumentBusy):
                with document_lock(path, timeout=.05):
                    pass
            # All three readers must survive the existing five-second save
            # timeout, without returning partial results or losing characters.
            threading.Event().wait(TIMEOUT + .15)
            assert not any(request.done() for request in requests)
        finally:
            finish.set()
        responses = [request.result(timeout=15) for request in requests]
    saver.join(5)
    assert not saver.is_alive() and not errors
    assert all(response.status == 200 for response in responses)
    city = next(row for row in responses[0].body['entries'] if row['id'] == 'cities:C1')
    assert city['name'] == responses[1].body['name'] == 'Bellcast'
    assert any(row['name'] == 'Bellcast' for row in responses[2].body['features'])
    assert json.loads((path / 'world_lore.json').read_text())['realms'][0]['capital'] == 'Bellcast'
    # A read must not claim a project mutation lease.
    from world.edit_session import FILENAME as EDIT_SESSION_FILE
    assert not (path / EDIT_SESSION_FILE).exists()
    with document_lock(path, timeout=0):
        pass


def test_snapshot_reads_run_beside_each_other_and_still_wait_for_saves(tmp_path):
    """Two snapshot reads hold the lock together; a save waits for both,
    and a save that is waiting goes before a read that has not started."""
    project = tmp_path / 'project'
    project.mkdir()
    both_inside = threading.Barrier(3, timeout=5)
    leave = threading.Event()

    def read():
        with document_lock(project, timeout=None, shared=True):
            # Both readers must be in here at once to pass the barrier.
            both_inside.wait()
            assert leave.wait(5)

    saved = threading.Event()
    late = []

    def save():
        with document_lock(project, timeout=5):
            saved.set()

    def late_read():
        with document_lock(project, timeout=None, shared=True):
            late.append(saved.is_set())

    with ThreadPoolExecutor(max_workers=4) as pool:
        readers = [pool.submit(read) for _ in range(2)]
        both_inside.wait()
        with pytest.raises(DocumentBusy):
            with document_lock(project, timeout=.05):
                pass
        writer = pool.submit(save)
        threading.Event().wait(.1)
        # A new read queues behind the waiting save rather than joining in.
        late_reader = pool.submit(late_read)
        threading.Event().wait(.1)
        assert not saved.is_set() and not late
        leave.set()
        for future in (*readers, writer, late_reader):
            future.result(timeout=5)
    assert late == [True]


def test_a_lock_asked_for_inside_a_shared_read_is_a_read(tmp_path):
    from world.document_lock import TRANSACTIONS
    project = tmp_path / 'project'
    project.mkdir()
    other = tmp_path / 'other'
    other.mkdir()
    with document_lock(project, timeout=None, shared=True):
        # Nested locks (map_documents' synchronized readers take them) are
        # granted, on this project and on another, without waiting.
        with document_lock(project, timeout=0), document_lock(other, timeout=0), TRANSACTIONS:
            assert TRANSACTIONS.reading()
        assert TRANSACTIONS.reading()
    assert not TRANSACTIONS.reading()
    with document_lock(project, timeout=0), document_lock(other, timeout=0):
        pass


def test_map_lore_and_gazetteer_reads_overlap(tmp_path, monkeypatch):
    """At world open the map lore and the gazetteer are read together. Each
    used to hold the whole process's document lock, so the second waited for
    the first; here each read waits until the other has started."""
    path = _saved_world(tmp_path)
    political_maps.ensure_saved(str(path))
    from world import gazetteer, lore_map
    started = {'lore-map': threading.Event(), 'gazetteer': threading.Event()}
    build_overlay, build_index = lore_map.build_lore_overlay, gazetteer.build_gazetteer_index

    def overlay(*args, **kwargs):
        started['lore-map'].set()
        assert started['gazetteer'].wait(5), 'the gazetteer read waited for the map lore'
        return build_overlay(*args, **kwargs)

    def index(*args, **kwargs):
        started['gazetteer'].set()
        assert started['lore-map'].wait(5), 'the map lore waited for the gazetteer read'
        return build_index(*args, **kwargs)

    monkeypatch.setattr(lore_map, 'build_lore_overlay', overlay)
    monkeypatch.setattr(gazetteer, 'build_gazetteer_index', index)

    def read(suffix):
        return dispatch_world_read_route(
            f'/api/worlds/{path.name}/{suffix}', query={}, worlds_root=str(path.parent))

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(read, ['lore-map', 'gazetteer']))
    assert [response.status for response in responses] == [200, 200]


def test_an_edit_waits_for_the_save_before_it(tmp_path, monkeypatch):
    """Giving a second city its name was refused with "Another CartoVox
    request is saving project documents" while the first was still saved."""
    import studio
    from world import document_lock as locks
    assert locks.EDIT_TIMEOUT >= 30
    path = _saved_world(tmp_path)
    monkeypatch.setattr(locks, 'TIMEOUT', 0.05)
    asked = []
    real = locks.document_lock

    def watched(directory, *, timeout=0.05, shared=False):
        asked.append(timeout)
        return real(directory, timeout=timeout, shared=shared)

    monkeypatch.setattr(locks, 'document_lock', watched)
    held, release = threading.Event(), threading.Event()

    def saving():
        with real(path):
            held.set()
            release.wait(10)

    first = threading.Thread(target=saving, daemon=True)
    first.start()
    assert held.wait(5)
    threading.Timer(0.4, release.set).start()
    handler = type('Handler', (), {'command': 'PATCH', 'log_message': lambda *_: None})()
    handler._resolve_world_dir = lambda world_id, must_exist=False: str(path)
    assert studio.StudioHandler._with_project_edit(
        handler, f'/api/worlds/{path.name}/names', {}, lambda: 'saved') == 'saved'
    assert asked[0] == locks.EDIT_TIMEOUT


def test_a_search_source_met_while_busy_is_read_again(tmp_path, monkeypatch):
    from world import omni_search
    path = _saved_world(tmp_path)
    busy = [True]

    def build(_root):
        if busy.pop() if busy else False:
            raise DocumentBusy('busy')
        return [omni_search.record('view', 'views', 'view:1', 'Harbour view', '', kind_label='Saved view',
                                   open={'type': 'view', 'id': '1'})]

    monkeypatch.setattr(omni_search, 'SOURCES', (('views', lambda _root: 1, build),))
    omni_search.forget(str(path))
    assert not omni_search.search(str(path), 'harbour')['groups']
    assert omni_search.search(str(path), 'harbour')['groups']
    omni_search.forget(str(path))

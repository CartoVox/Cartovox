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

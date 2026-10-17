"""Actual competing processes exercise scene membership and recovery ownership."""
import base64
import json
import multiprocessing
import os
from pathlib import Path

import pytest

from world import scene_projects as scenes, scene_tree, project_backup
from world.document_lock import document_lock, lock_path
from world.scene_library_lock import SceneLibraryBusy, library_lock

WAIT = 15


def worker(data, operation, argument, entered, release, done, results, *, pause=False, crash=False, baseline_file=None):
    """All operations run through production entrypoints in a spawned process."""
    if baseline_file:
        exec(compile(Path(baseline_file).read_text(), baseline_file, 'exec'), scenes.__dict__)
    scenes.data_root = lambda: Path(data)
    try:
        if operation == 'hold':
            with library_lock():
                entered.set()
                assert release.wait(WAIT)
            value = 'released'
        else:
            if pause and operation == 'create':
                original = scenes.require_capacity

                def after_capacity():
                    original()
                    entered.set()
                    assert release.wait(WAIT)
                scenes.require_capacity = after_capacity
            elif pause and operation == 'tree':
                original = os.rename
                paused = False

                def after_first_publish(path, destination):
                    nonlocal paused
                    result = original(path, destination)
                    if not paused and Path(path).parent.name == 'ready' and Path(destination).parent == scenes.root():
                        paused = True
                        entered.set()
                        if crash:
                            os._exit(73)
                        assert release.wait(WAIT)
                    return result
                os.rename = after_first_publish
            elif pause and operation == 'world':
                from world import world_scene_import
                original = world_scene_import.publish

                def after_scene_publish(*args):
                    original(*args)
                    entered.set()
                    if crash:
                        os._exit(73)
                    assert release.wait(WAIT)
                world_scene_import.publish = after_scene_publish
            elif pause and operation == 'set-location':
                from world import paths
                paths.data_root = lambda: Path(data)
                paths.storage_preference_path = lambda: Path(data) / 'preference.json'
                original = paths.shutil.copytree
                paused = False

                def after_first_scene(source, destination, *args, **kwargs):
                    nonlocal paused
                    result = original(source, destination, *args, **kwargs)
                    if not paused and Path(source).parent.name == 'scenes':
                        paused = True
                        entered.set()
                        assert release.wait(WAIT)
                    return result
                paths.shutil.copytree = after_first_scene
            elif pause and operation in ('save-map', 'save-link'):
                from world import map_documents, scene_links
                module = map_documents if operation == 'save-map' else scene_links
                original = module.atomic_write_json
                filename = 'map-composition.json' if operation == 'save-map' else 'scene.json'

                def before_manifest(path, *args, **kwargs):
                    if Path(path).name == filename:
                        entered.set()
                        assert release.wait(WAIT)
                    return original(path, *args, **kwargs)
                module.atomic_write_json = before_manifest
            if operation in ('export-world', 'export-folder'):
                from contextlib import contextmanager
                from world import scene_library_lock
                original_library_lock = scene_library_lock.library_lock

                @contextmanager
                def attempted_library(*args, **kwargs):
                    entered.set()
                    with original_library_lock(*args, **kwargs):
                        yield
                scene_library_lock.library_lock = attempted_library
            elif not pause:
                entered.set()
            if operation == 'create':
                value = scenes.create(argument)['id']
            elif operation == 'restore':
                scenes.move(argument, restore=True)
                value = argument
            elif operation == 'trash':
                scenes.move(argument)
                value = argument
            elif operation == 'import':
                value = scenes.import_backup(Path(argument).read_text())['id']
            elif operation == 'tree':
                value = scene_tree.import_backup(Path(argument).read_text())['count']
            elif operation == 'world':
                value = project_backup.import_project_backup(argument, str(Path(data) / 'worlds'))
            elif operation == 'export-world':
                value = project_backup.export_project_backup(argument)
            elif operation == 'export-folder':
                value = len(scenes.export_folder(scenes.resolve(argument)))
            elif operation == 'set-location':
                value = paths.set_data_root_preference(Path(argument))
            elif operation == 'save-map':
                from world import map_documents
                current = map_documents.read_document(scenes.resolve(argument), 'composition')
                value = map_documents.save_document(scenes.resolve(argument), {**current, 'name': 'Author saved before trash'})['revision']
            elif operation == 'save-link':
                from world import scene_links
                value = scene_links.save(argument, {'revision': 0, 'world_id': ''})['revision']
            elif operation == 'listing':
                value = scenes.listing()
            else:
                raise AssertionError(operation)
        results.put({'status': 'ok', 'value': value})
    except BaseException as error:
        results.put({'status': type(error).__name__, 'message': str(error)})
    finally:
        done.set()


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    return tmp_path


@pytest.fixture
def processes():
    context = multiprocessing.get_context('spawn')
    running = []

    def start(data, operation, argument=None, **options):
        entered, release, done, results = context.Event(), context.Event(), context.Event(), context.Queue()
        child = context.Process(target=worker, args=(str(data), operation, argument, entered, release, done, results), kwargs=options)
        child.start()
        running.append((child, release))
        assert entered.wait(WAIT), f'{operation} process did not reach its transaction'
        return child, release, done, results
    yield start
    for child, release in running:
        release.set()
        child.join(WAIT)
        if child.is_alive():
            child.terminate()
            child.join(WAIT)
        child.close()


def receipt(child, result):
    destination = os.environ.get('SCENE_LIBRARY_LOCK_RECEIPTS')
    if destination:
        with Path(destination).open('a') as handle:
            handle.write(json.dumps({'case': os.environ.get('PYTEST_CURRENT_TEST'),
                                     'pid': child.pid, 'exit_code': child.exitcode, 'result': result}) + '\n')


def finish(child, done, results):
    assert done.wait(WAIT)
    child.join(WAIT)
    assert child.exitcode == 0
    result = results.get(timeout=2)
    receipt(child, result)
    return result


def bytes_of(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob('*') if path.is_file()}


@pytest.mark.parametrize('second_operation', ['create', 'restore', 'import'])
def test_capacity_check_and_publication_are_one_cross_process_transaction(library, processes, second_operation):
    original = scenes.create('Keep authored map')
    before = bytes_of(scenes.resolve(original['id']))
    encoded = library / 'scene-backup.txt'
    encoded.write_text(base64.b64encode(scenes.export_backup(original['id'])).decode())
    scenes.move(original['id'])
    for index in range(99):
        (scenes.root() / ('scene_' + f'{index:032x}')).mkdir()
    first, release, first_done, first_results = processes(library, 'create', 'Last allowed scene', pause=True)
    argument = {'create': 'One too many', 'restore': original['id'], 'import': str(encoded)}[second_operation]
    second, _, second_done, second_results = processes(library, second_operation, argument)
    # The first process has checked 99 but has not published. A rival must not
    # pass its own check or restore/import into that last slot meanwhile.
    assert not second_done.wait(.2)
    release.set()
    assert finish(first, first_done, first_results)['status'] == 'ok'
    failed = finish(second, second_done, second_results)
    assert failed['status'] == 'ValueError' and '100' in failed['message']
    assert len(list(scenes.root().glob('scene_*'))) == 100
    assert bytes_of(scenes.resolve(original['id'], trashed=True)) == before


def tree_archive(library):
    parent = scenes.create('Village')
    child = scenes.create('Private room', parent_id=parent['id'])
    packed = library / 'tree-backup.txt'
    packed.write_text(base64.b64encode(scene_tree.export_backup(parent['id'])).decode())
    return packed, {row['id']: bytes_of(scenes.resolve(row['id'])) for row in (parent, child)}


def test_listing_cannot_recover_a_live_partly_published_tree(library, processes):
    packed, originals = tree_archive(library)
    writer, release, writer_done, writer_results = processes(library, 'tree', str(packed), pause=True)
    assert len(list(scenes.root().glob('scene_*'))) == 3
    reader, _, reader_done, reader_results = processes(library, 'listing')
    assert not reader_done.wait(.2)
    release.set()
    assert finish(writer, writer_done, writer_results) == {'status': 'ok', 'value': 2}
    read = finish(reader, reader_done, reader_results)
    assert read['status'] == 'ok' and len(read['value']['scenes']) == 4
    assert not read['value']['damaged'] and not list(scenes.root().glob('.tree-import-*'))
    assert all(bytes_of(scenes.resolve(key)) == value for key, value in originals.items())


def test_process_exit_releases_tree_lock_and_recovery_removes_only_owned_partial_copy(library, processes):
    packed, originals = tree_archive(library)
    writer, _, _, _ = processes(library, 'tree', str(packed), pause=True, crash=True)
    writer.join(WAIT)
    assert writer.exitcode == 73
    receipt(writer, {'interrupted': 'after first owned scene publication'})
    inode = lock_path(scenes.root()).stat().st_ino
    reader, _, done, results = processes(library, 'listing')
    result = finish(reader, done, results)
    assert {row['id'] for row in result['value']['scenes']} == set(originals)
    assert not result['value']['damaged'] and not list(scenes.root().glob('.tree-import-*'))
    assert all(bytes_of(scenes.resolve(key)) == value for key, value in originals.items())
    assert lock_path(scenes.root()).stat().st_ino == inode


def world_archive(library):
    from world.manifest import atomic_write_json
    from world import scene_links
    world = library / 'worlds' / 'world_test'
    world.mkdir(parents=True)
    atomic_write_json(str(world / 'world.json'), {'id': world.name, 'name': 'Original', 'created_at': 123,
                      'active_revision': 'r0001', 'project_status': 'completed'})
    atomic_write_json(str(world / 'world_summary.json'), {'planet': {'name': 'Original'}})
    (world / 'world_data.npz').write_bytes(b'unchanged opaque archive fixture')
    (world / 'author-notes.md').write_text('Keep the authored world byte for byte.')
    parent = scenes.create('Linked village')
    scene_links.save(parent['id'], {'revision': 0, 'world_id': world.name})
    child = scenes.create('Linked tavern', parent_id=parent['id'])
    archive = project_backup.export_project_backup(str(world))
    originals = {row['id']: bytes_of(scenes.resolve(row['id'])) for row in (parent, child)}
    return world, archive, originals


@pytest.mark.parametrize('crash', [False, True])
def test_linked_world_scene_transaction_is_not_recovered_until_owner_finishes_or_exits(library, processes, crash):
    world, archive, originals = world_archive(library)
    world_before = bytes_of(world)
    writer, release, writer_done, writer_results = processes(library, 'world', archive, pause=True, crash=crash)
    reader, _, reader_done, reader_results = processes(library, 'listing')
    if crash:
        writer.join(WAIT)
        assert writer.exitcode == 73
        receipt(writer, {'interrupted': 'after scenes published, before world rename'})
    else:
        assert not reader_done.wait(.2)
        release.set()
        result = finish(writer, writer_done, writer_results)
        assert result['status'] == 'ok' and len(result['value']['scene_ids']) == 2
    listed = finish(reader, reader_done, reader_results)['value']
    assert len(listed['scenes']) == (2 if crash else 4) and not listed['damaged']
    assert all(bytes_of(scenes.resolve(key)) == value for key, value in originals.items())
    assert bytes_of(world) == world_before
    assert not list(scenes.root().glob('.world-scene-import-*'))
    assert not list((library / 'worlds').glob('.import-*'))
    assert not list(scenes.root().glob('scene_*/.world-import-owner'))


def test_reentrancy_exception_exit_and_different_library_do_not_delete_lock_inode(library, tmp_path, processes):
    child, release, done, results = processes(library, 'hold')
    inode = lock_path(scenes.root()).stat().st_ino
    with pytest.raises(SceneLibraryBusy):
        with library_lock(timeout=.05):
            pass
    with library_lock(tmp_path / 'other-library', timeout=.05):
        with library_lock(tmp_path / 'other-library', timeout=0):
            pass
    release.set()
    assert finish(child, done, results)['status'] == 'ok'
    with pytest.raises(RuntimeError, match='interrupted'):
        with library_lock(timeout=0):
            with library_lock(timeout=0):
                raise RuntimeError('interrupted')
    with library_lock(timeout=0):
        pass
    assert lock_path(scenes.root()).stat().st_ino == inode


def test_library_and_lock_file_symlinks_are_refused_without_outside_writes(library):
    outside = library / 'outside'
    outside.mkdir()
    library_path = library / 'scenes'
    library_path.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match='symbolic|library'):
        scenes.create('Never created')
    assert not list(outside.iterdir())
    library_path.unlink()
    scenes.root().mkdir()
    target = outside / 'keep.txt'
    target.write_text('keep')
    with library_lock():
        pass
    mutex = lock_path(scenes.root())
    mutex.unlink()
    mutex.symlink_to(target)
    try:
        with pytest.raises(ValueError, match='symbolic link'):
            with library_lock():
                pass
        assert target.read_text() == 'keep'
    finally:
        mutex.unlink()


def test_busy_scene_route_returns_retryable_409_and_unrelated_plan_remains_available(library, processes, monkeypatch):
    from world import map_documents, scene_library_lock
    from studio_routes.scenes import dispatch_scene_route
    scene = scenes.create('Existing scene')
    document = map_documents.read_document(scenes.resolve(scene['id']), 'composition')
    owner, release, done, results = processes(library, 'hold')
    # Exercise the actual competing OS lock with a short test timeout.
    monkeypatch.setattr(scene_library_lock, 'document_lock', lambda folder, timeout: document_lock(folder, timeout=.05))
    response = dispatch_scene_route('POST', '/api/scenes', body={'name': 'Retry me'})
    assert response.status == 409 and 'Retry' in response.body['error']
    plan = dispatch_scene_route('POST', f"/api/scenes/{scene['id']}/render-studio/plan", body=document['settings'])
    assert plan.status == 200 and not release.is_set()
    release.set()
    assert finish(owner, done, results)['status'] == 'ok'
    assert dispatch_scene_route('POST', '/api/scenes', body={'name': 'Retry me'}).status == 201


def test_world_backup_waits_for_library_before_acquiring_world_lock(library, processes):
    world, _, _ = world_archive(library)
    owner, release, owner_done, owner_results = processes(library, 'hold')
    backup, _, backup_done, backup_results = processes(library, 'export-world', str(world))
    assert not backup_done.wait(.2)
    # Scene creation can need a world document while holding the library. A
    # waiting backup must not hold that world lock and invert this order.
    with document_lock(world, timeout=.1):
        pass
    release.set()
    assert finish(owner, owner_done, owner_results)['status'] == 'ok'
    assert finish(backup, backup_done, backup_results)['status'] == 'ok'


@pytest.mark.parametrize('competing_root', ['source', 'destination'])
def test_save_folder_copy_lets_scenes_change_and_settles_them_at_the_switch(library, processes, competing_root):
    """A long copy holds no scene or document lock: a scene made meanwhile
    is saved at once, and the switch brings the source's changes along."""
    first, second = scenes.create('Authored scene'), scenes.create('Hidden scene')
    scenes.move(second['id'])
    originals = {key: bytes_of(library / 'scenes' / key) for key in (first['id'], '.trash/' + second['id'])}
    destination = library / 'selected-data'
    copier, release, copier_done, copier_results = processes(library, 'set-location', str(destination), pause=True)
    assert not (library / 'preference.json').exists()
    rival_root = library if competing_root == 'source' else destination
    rival, _, rival_done, rival_results = processes(rival_root, 'create', 'After the snapshot')
    created = finish(rival, rival_done, rival_results)
    assert created['status'] == 'ok' and not copier_done.is_set()
    release.set()
    assert finish(copier, copier_done, copier_results)['status'] == 'ok'
    assert json.loads((library / 'preference.json').read_text())['data_root'] == str(destination.resolve())
    assert all(bytes_of(library / 'scenes' / key) == value for key, value in originals.items())
    assert all(bytes_of(destination / 'scenes' / key) == value for key, value in originals.items())
    assert bytes_of(destination / 'scenes' / created['value']) == bytes_of(rival_root / 'scenes' / created['value'])


def test_namespace_is_pinned_and_old_waiting_request_refuses_changed_save_folder(library, monkeypatch):
    from contextlib import contextmanager
    from world import scene_library_lock
    selected = library / 'selected-data'
    with library_lock():
        monkeypatch.setattr(scenes, 'data_root', lambda: selected)
        assert scenes.root() == library / 'scenes'
        with library_lock():
            assert scenes.root() == library / 'scenes'
    assert scenes.root() == selected / 'scenes'
    monkeypatch.setattr(scenes, 'data_root', lambda: library)

    @contextmanager
    def location_changed_while_waiting(folder, *, timeout):
        with document_lock(folder, timeout=timeout):
            monkeypatch.setattr(scenes, 'data_root', lambda: selected)
            yield
    monkeypatch.setattr(scene_library_lock, 'document_lock', location_changed_while_waiting)
    with pytest.raises(SceneLibraryBusy):
        scenes.create('Must retry in new location')
    assert not list((library / 'scenes').glob('scene_*'))
    assert not list((selected / 'scenes').glob('scene_*'))


@pytest.mark.parametrize('operation', ['save-map', 'save-link'])
def test_scene_trash_waits_for_author_save_and_preserves_completed_bytes(library, processes, operation):
    from world import map_documents
    item = scenes.create('Author scene')
    writer, release, writer_done, writer_results = processes(library, operation, item['id'], pause=True)
    mover, _, mover_done, mover_results = processes(library, 'trash', item['id'])
    assert not mover_done.wait(.2)
    release.set()
    assert finish(writer, writer_done, writer_results)['status'] == 'ok'
    assert finish(mover, mover_done, mover_results)['status'] == 'ok'
    folder = scenes.resolve(item['id'], trashed=True)
    if operation == 'save-map':
        saved = map_documents.read_document(folder, 'composition')
        assert saved['revision'] == 2 and saved['name'] == 'Author saved before trash'
    else:
        assert scenes.metadata(folder)['link_revision'] == 1
    before = bytes_of(folder)
    scenes.move(item['id'], restore=True)
    assert bytes_of(scenes.resolve(item['id'])) == before


def test_actual_stale_scene_document_route_cannot_recreate_a_trashed_directory(library, monkeypatch):
    from world import map_documents
    from studio_routes import scenes as routes
    item = scenes.create('Saved source')
    folder = scenes.resolve(item['id'])
    document = map_documents.read_document(folder, 'composition')
    before = bytes_of(folder)
    original = routes.POST['map-documents']

    def trash_after_route_resolves(identifier, world_dir, body, context):
        assert Path(world_dir) == folder
        scenes.move(identifier)
        return original(identifier, world_dir, body, context)
    monkeypatch.setitem(routes.POST, 'map-documents', trash_after_route_resolves)
    result = routes.dispatch_scene_route('POST', f"/api/scenes/{item['id']}/map-documents",
        body={'id': 'newdraft', 'revision': 0, 'name': 'Stale unsaved map', 'settings': document['settings']})
    assert result.status == 400 and 'moved or removed' in result.body['error']
    assert not folder.exists()
    assert bytes_of(scenes.resolve(item['id'], trashed=True)) == before


@pytest.mark.parametrize('reused', [False, True])
def test_waiting_cave_publisher_refuses_changed_default_library(library, monkeypatch, reused):
    from contextlib import contextmanager
    from world import cave_scenes, scene_library_lock
    from world.manifest import atomic_write_json
    item = scenes.create('Existing source')
    folder = scenes.resolve(item['id'])
    atomic_write_json(str(folder / 'scene.json'), {**scenes.metadata(folder), 'cave_fingerprint': 'reviewed-token'})
    before = bytes_of(folder)
    selected = library / 'selected-data'

    @contextmanager
    def changed_while_waiting(directory, *, timeout):
        with document_lock(directory, timeout=timeout):
            monkeypatch.setattr(scenes, 'data_root', lambda: selected)
            yield
    monkeypatch.setattr(scene_library_lock, 'document_lock', changed_while_waiting)
    monkeypatch.setattr(cave_scenes, 'preview', lambda *_: {'token': 'reviewed-token'})
    with pytest.raises(SceneLibraryBusy, match='save folder changed'):
        cave_scenes.publish('/unused-world', {'token': 'reviewed-token', 'request_id': item['id'][6:] if reused else 'a' * 32})
    assert bytes_of(folder) == before
    assert not list((selected / 'scenes').glob('scene_*'))


def test_committed_map_save_keeps_200_with_propagation_busy_warning(library, monkeypatch):
    from world import map_documents, scene_inherit
    from studio_routes.scenes import dispatch_scene_route
    item = scenes.create('Author scene')
    folder = scenes.resolve(item['id'])
    document = map_documents.read_document(folder, 'composition')

    def busy_after_save(*args, **kwargs):
        raise SceneLibraryBusy('Another process is updating the library; following is deferred.')
    monkeypatch.setattr(scene_inherit, 'settle', busy_after_save)
    response = dispatch_scene_route('POST', f"/api/scenes/{item['id']}/map-documents",
                                    body={**document, 'name': 'Committed author edit'})
    assert response.status == 200 and 'following is deferred' in response.body['following_error']
    assert response.body['document']['revision'] == 2
    saved = map_documents.read_document(folder, 'composition')
    assert saved['revision'] == 2 and saved['name'] == 'Committed author edit'


def test_direct_scene_export_helper_claims_namespace_before_project(library, processes):
    item = scenes.create('Private saved scene')
    folder = scenes.resolve(item['id'])
    owner, release, owner_done, owner_results = processes(library, 'hold')
    exporter, _, export_done, export_results = processes(library, 'export-folder', item['id'])
    assert not export_done.wait(.2)
    with document_lock(folder, timeout=.1):
        pass
    release.set()
    assert finish(owner, owner_done, owner_results)['status'] == 'ok'
    assert finish(exporter, export_done, export_results)['status'] == 'ok'

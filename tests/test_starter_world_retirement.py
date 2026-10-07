"""Retiring the bundled pack must not retire an author's saved starter copy."""
import hashlib
from professionalization_world import build_professionalization_world
from world import manager
from world.manifest import load_manifest, record_revision, update_manifest
from world.project_backup import export_project_backup, import_project_backup


def test_previously_adopted_world_still_lists_opens_and_round_trips(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    root = tmp_path / 'worlds'
    folder = build_professionalization_world(root)
    record_revision(str(folder), kind='generate', label='Previously adopted world')
    origin = {'id': 'epic', 'sha256': 'historical-source-checksum',
              'built_from_commit': 'v6-original-source'}
    update_manifest(str(folder), {'starter_world': origin,
                                 'name': 'My edited world',
                                 'notes': 'Author notes after adoption'})
    digest = hashlib.sha256((folder / 'world_data.npz').read_bytes()).hexdigest()

    assert [item['id'] for item in manager.list_worlds()] == [folder.name]
    opened = manager.get_world(folder.name)
    assert opened['name'] == 'My edited world'
    assert opened['has_numerical_archive']
    assert opened['ready']
    assert load_manifest(str(folder))['starter_world'] == origin

    backup = export_project_backup(str(folder))
    imported = import_project_backup(backup, str(root))
    restored = root / imported['world_id']
    assert restored != folder
    manifest = load_manifest(str(restored))
    assert manifest['starter_world'] == origin
    assert manifest['notes'] == 'Author notes after adoption'
    assert manifest['name'] == 'My edited world (Imported)'
    assert manager.get_world(restored.name)['ready']
    assert {item['id'] for item in manager.list_worlds()} == {folder.name, restored.name}
    for saved in (folder, restored):
        assert hashlib.sha256((saved / 'world_data.npz').read_bytes()).hexdigest() == digest


def test_retired_routes_are_unavailable():
    from studio_routes.library import dispatch_library_route
    from studio_routes.registry import route_inventory

    assert not [row for row in route_inventory()
                if row['pattern'].startswith('/api/starter-worlds')]
    for path in ('/api/starter-worlds', '/api/starter-worlds/preview'):
        assert dispatch_library_route('GET', path, query={}, worlds_root='unused', context={}) is None

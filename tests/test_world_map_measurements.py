"""Portable authored measures keep source bytes and reject stale/damaged writes."""
import copy
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import zipfile

import pytest

from world import map_measurements as measures
from world.map_documents import DocumentConflict
from world.manifest import atomic_write_json, AUTHORITATIVE_FILES
from world.precommit_hold import PreCommitHold
from world import project_backup, storage
from studio_routes.world_mutations import dispatch_world_mutation_route
from studio_routes.map_measurements import get_map_measurements


def record():
    return {'id': 'm1', 'number': 1, 'name': '跨海 route', 'colour': 2,
            'closed': False, 'hidden': False,
            'points': [{'lat': 12.34567, 'lon': 179.99}, {'lat': -20.25, 'lon': -179.75}]}


def command():
    return {'version': 1, 'revision': 0, 'sequence': 1, 'items': [record()]}


@pytest.fixture
def world(tmp_path):
    folder = tmp_path / 'worlds' / 'world_test'
    folder.mkdir(parents=True)
    atomic_write_json(str(folder / 'world.json'), {'id': folder.name, 'name': 'Measured world',
                      'active_revision': 'r0001', 'project_status': 'completed'})
    (folder / 'world_data.npz').write_bytes(b'opaque original saved archive')
    atomic_write_json(str(folder / 'world_summary.json'), {'planet': {'radius_km': 3000}})
    atomic_write_json(str(folder / 'world_config.json'), {'radius_km': 3000})
    return folder


def test_restoring_an_older_revision_keeps_measurements_made_since(world):
    from world.manifest import record_revision, restore_revision_files
    older = record_revision(str(world), kind='checkpoint', label='Before measuring')
    first = measures.save(str(world), command())
    middle = record_revision(str(world), kind='checkpoint', label='Measured once')
    later = copy.deepcopy(command())
    later.update(revision=first['revision'], sequence=2,
                 items=[record(), {**record(), 'id': 'm2', 'number': 2}])
    kept = measures.save(str(world), later)
    for revision in (older['id'], middle['id']):
        restore_revision_files(str(world), revision)
        assert measures.read(str(world)) == kept
    # The open map saves on from its revision: no conflict appears.
    assert measures.save(str(world), {**later, 'revision': kept['revision']})['revision'] == kept['revision'] + 1


def source_bytes(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file() and p.name != measures.FILENAME}


def test_missing_read_does_not_write_and_save_keeps_exact_source_geometry(world):
    before = source_bytes(world)
    assert measures.read(str(world)) == {'version': 1, 'revision': 0, 'sequence': 0, 'items': [], 'exists': False}
    assert not (world / measures.FILENAME).exists()
    saved = measures.save(str(world), command())
    assert saved['revision'] == 1 and saved['exists']
    assert saved['items'] == command()['items']
    assert measures.read(str(world)) == saved
    assert source_bytes(world) == before
    assert 'distance' not in json.dumps(saved)  # totals depend on the current planet, not stale stored values


@pytest.mark.parametrize('fault', ['bool_version', 'bool_revision', 'future', 'extra', 'duplicate', 'lat',
                                  'lon', 'nonfinite', 'bool_point', 'too_many', 'too_few', 'closed',
                                  'colour', 'name', 'identity', 'sequence', 'unsafe_number'])
def test_invalid_body_cannot_replace_previous_author_file(world, fault):
    saved = measures.save(str(world), command())
    before = (world / measures.FILENAME).read_bytes()
    body = copy.deepcopy({k: v for k, v in saved.items() if k != 'exists'})
    row = body['items'][0]
    if fault == 'bool_version': body['version'] = True
    elif fault == 'bool_revision': body['revision'] = True
    elif fault == 'future': body['version'] = 2
    elif fault == 'extra': body['world'] = 'another'
    elif fault == 'duplicate': body['items'].append(copy.deepcopy(row))
    elif fault == 'lat': row['points'][0]['lat'] = 91
    elif fault == 'lon': row['points'][0]['lon'] = 181
    elif fault == 'nonfinite': row['points'][0]['lon'] = float('nan')
    elif fault == 'bool_point': row['points'][0]['lon'] = True
    elif fault == 'too_many': row['points'] *= 201
    elif fault == 'too_few': row['points'] = row['points'][:1]
    elif fault == 'closed': row['closed'] = True
    elif fault == 'colour': row['colour'] = 6
    elif fault == 'name': row['name'] = '\u0000bad'
    elif fault == 'identity': row['id'] = '../escape'
    elif fault == 'sequence': body['sequence'] = 0
    else: body['sequence'] = row['number'] = 2 ** 53
    with pytest.raises(ValueError): measures.save(str(world), body)
    assert (world / measures.FILENAME).read_bytes() == before


@pytest.mark.parametrize('raw', ['{bad', '{"version":2}', '{"version":true}', '[]'])
def test_unreadable_saved_evidence_refuses_empty_replacement(world, raw):
    (world / measures.FILENAME).write_text(raw)
    assert get_map_measurements('', str(world), {}, {}).status == 400
    with pytest.raises(ValueError): measures.save(str(world), command())
    assert (world / measures.FILENAME).read_text() == raw


def test_concurrent_same_revision_saves_have_one_winner_and_real_route_conflict(world):
    def save():
        try: return measures.save(str(world), command())
        except DocumentConflict: return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as pool: results = list(pool.map(lambda _: save(), range(2)))
    assert results.count('conflict') == 1
    before = (world / measures.FILENAME).read_bytes()
    response = dispatch_world_mutation_route('PATCH', '/api/worlds/world_test/map-measurements',
        body=command(), worlds_root=str(world.parent))
    assert response.status == 409 and 'another window' in response.body['error']
    assert (world / measures.FILENAME).read_bytes() == before


def test_explicit_clear_keeps_tombstone_sequence_and_rebuild_putback_keeps_later_author_save(world):
    first = measures.save(str(world), command())
    hold = PreCommitHold(str(world))
    second = measures.save(str(world), {**command(), 'revision': first['revision'], 'items': []})
    hold.restore()
    assert measures.read(str(world)) == second
    assert second['sequence'] == 1 and second['exists']
    assert measures.FILENAME in AUTHORITATIVE_FILES and measures.FILENAME in storage.AUTHORED_FILES
    hold.close()


def test_actual_project_backup_import_preserves_measurement_bytes(world):
    measures.save(str(world), command())
    before = (world / measures.FILENAME).read_bytes()
    archive = project_backup.export_project_backup(str(world))
    with zipfile.ZipFile(archive) as packed:
        assert packed.read('project/' + measures.FILENAME) == before
    imported = project_backup.import_project_backup(archive, str(world.parent))
    assert (world.parent / imported['world_id'] / measures.FILENAME).read_bytes() == before


def test_symlink_refused_without_replacing_outside_source(world, tmp_path):
    outside = tmp_path / 'keep.json'; outside.write_text('Keep me')
    (world / measures.FILENAME).symlink_to(outside)
    with pytest.raises(ValueError): measures.read(str(world))
    with pytest.raises(ValueError): measures.save(str(world), command())
    assert outside.read_text() == 'Keep me'

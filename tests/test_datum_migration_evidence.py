"""Migration history stays checked, portable and distinct from current edits."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import zipfile

import numpy as np
import pytest

from world.config import CONFIG
from world.datum_migration_validation import FILE, saved_check, validate_record
from world.terrain_datum_migration import prepare
from world.scientific_export import export_scientific_bundle
from world.scientific_validation import validate_saved_world
from world import publication
from tests.test_publication_recovery import saved_world, seal


def record(level=1000.):
    cfg = replace(CONFIG, terrain_heightmap_path='source.npy', sea_level_m=level)
    return prepare(cfg, {'elevation_nudges': [
        {'mode': 'flatten', 'target_m': 1400., 'id': 'private-draft-title'},
        {'mode': 'footprint_delta', 'floor_m': 300., 'ceiling_m': 2100.},
    ]}, '.', capture_inputs=False).record


def write(root, value=None):
    (root / FILE).write_text(json.dumps(record() if value is None else value))
    (root / 'world_config.json').write_text(json.dumps({'sea_level_m': 0., 'radius_km': 6371.}))


@pytest.mark.parametrize('level', [1000., -1000., .1, 1e9])
def test_actual_producer_record_survives_json_and_checks_exact_subtraction(level):
    original = record(level)
    public = validate_record(json.loads(json.dumps(original)))
    assert len(public['changes']) == 3
    for change in public['changes']:
        assert change['after_m'] == change['before_m']-level
    assert 'private-draft-title' not in json.dumps(public)
    assert original == record(level)


@pytest.mark.parametrize('key,value', [
    ('schema_version', True), ('schema_version', 2), ('schema_version', 1.),
    ('method', 'silently shift saved rasters'), ('source_world_sea_level_m', 0.),
    ('source_world_sea_level_m', True), ('source_world_sea_level_m', '1000'),
    ('source_world_sea_level_m', float('nan')), ('source_world_sea_level_m', float('inf')),
    ('source_world_sea_level_m', 10**500), ('world_sea_level_m', 1000.),
    ('original_overrides_sha256', 'not-a-hash'), ('converted_overrides_sha256', None),
    ('changes', {}), ('changes', [None]),
])
def test_malformed_report_cannot_be_exported_as_consistent_history(key, value):
    bad = record(); bad[key] = value
    with pytest.raises(ValueError):
        validate_record(bad)


@pytest.mark.parametrize('key,value', [
    ('index', True), ('index', -1), ('index', 1.), ('field', 'height'), ('field', []),
    ('before_m', True), ('before_m', '1400'), ('after_m', float('nan')),
    ('after_m', 400.000000000001),
])
def test_bad_or_numerically_different_translation_is_rejected(key, value):
    bad = record(); bad['changes'][0][key] = value
    with pytest.raises(ValueError):
        validate_record(bad)


def test_duplicate_translation_does_not_get_counted_twice():
    bad = record(); bad['changes'].append(deepcopy(bad['changes'][0]))
    with pytest.raises(ValueError, match='repeats'):
        validate_record(bad)


def test_no_absolute_height_changes_is_a_valid_record_not_an_invented_edit():
    cfg = replace(CONFIG, terrain_heightmap_path='source.npy', sea_level_m=1000.)
    actual = prepare(cfg, {}, '.', capture_inputs=False).record
    assert validate_record(actual)['changes'] == []


def test_saved_validation_checks_present_report_and_current_datum_without_mutation(tmp_path):
    root = saved_world(tmp_path); write(root)
    before = {name: (root/name).read_bytes() for name in (FILE, 'world_data.npz', 'world_config.json')}
    check = next(c for c in validate_saved_world(root)['checks'] if c['id'] == 'terrain.datum_migration')
    assert check['status'] == 'pass'
    assert check['evidence']['translated_height_count'] == 3
    assert 'does not prove current terrain replay' in check['evidence']['scope']
    assert all((root/name).read_bytes() == data for name, data in before.items())
    bad = record(); bad['changes'][0]['after_m'] = 401.; write(root, bad)
    result = validate_saved_world(root)
    assert not result['passed'] and not result['integrity_passed']
    assert next(c for c in result['checks'] if c['id'] == 'terrain.datum_migration')['status'] == 'error'


def test_history_is_not_falsely_compared_to_later_author_edits_or_source_recipe(tmp_path):
    write(tmp_path)
    (tmp_path/'overrides.json').write_text('{"elevation_nudges":[{"target_m":9000}]}')
    (tmp_path/'world_config.json').write_text(json.dumps({'sea_level_m': 0., 'terrain_source_sea_level_m': 2000.}))
    assert saved_check(tmp_path).status == 'pass'
    assert (tmp_path/'overrides.json').read_text() == '{"elevation_nudges":[{"target_m":9000}]}'


def test_authoritative_revision_keeps_exact_local_migration_history(tmp_path):
    from world.manifest import record_revision, restore_revision_files, revision_file
    root = saved_world(tmp_path); write(root)
    before = (root/FILE).read_bytes()
    revision = record_revision(str(root), kind='sculpt')
    assert FILE in revision['files']
    # Revision content lives once in the revision object store (dfeccf6a).
    with open(revision_file(str(root), revision['id'], FILE), 'rb') as kept:
        assert kept.read() == before
    (root/FILE).write_text('{broken')
    restore_revision_files(str(root), revision['id'])
    assert (root/FILE).read_bytes() == before


def test_legacy_absence_is_not_claimed_as_migration_and_missing_current_datum_is_explicit(tmp_path):
    assert saved_check(tmp_path) is None
    write(tmp_path)
    (tmp_path/'world_config.json').unlink()
    assert saved_check(tmp_path).status == 'warning'
    (tmp_path/'world_config.json').write_text('{"sea_level_m":1000}')
    assert saved_check(tmp_path).status == 'error'


@pytest.mark.parametrize('text', ['{broken', '[]', 'null'])
def test_corrupt_companion_is_actionable_instead_of_crashing(text, tmp_path):
    (tmp_path/FILE).write_text(text)
    assert saved_check(tmp_path).status == 'error'
    with pytest.raises(ValueError):
        from world.datum_migration_validation import read_public_record
        read_public_record(tmp_path)


def test_scientific_export_shares_only_numeric_translation_evidence(tmp_path):
    write(tmp_path)
    original = json.loads((tmp_path/FILE).read_text())
    original['private_note'] = 'Private correspondence'
    original['changes'][0]['private_path'] = '/private/author/notebook'
    (tmp_path/FILE).write_text(json.dumps(original))
    np.savez(tmp_path/'world_data.npz', elevation=np.zeros((4,8)))
    before = {name: (tmp_path/name).read_bytes() for name in (FILE, 'world_data.npz', 'world_config.json')}
    with zipfile.ZipFile(export_scientific_bundle(str(tmp_path))) as bundle:
        public = json.loads(bundle.read(f'metadata/{FILE}'))
        assert public == validate_record(original)
        assert 'original_overrides_sha256' not in public
        assert 'converted_overrides_sha256' not in public
        assert 'edit_id' not in public['changes'][0]
        assert 'private' not in json.dumps(public)
        assert json.loads(bundle.read('data_dictionary.json'))['schema_version'] == 11
        assert json.loads(bundle.read('metadata/export_manifest.json'))['schema_version'] == 11
        assert bundle.read('native/world_data.npz') == before['world_data.npz']
    assert all((tmp_path/name).read_bytes() == data for name, data in before.items())


def test_bad_history_cannot_replace_a_previous_download(tmp_path):
    write(tmp_path); np.savez(tmp_path/'world_data.npz', elevation=np.zeros((4,8)))
    output = export_scientific_bundle(str(tmp_path)); before = open(output, 'rb').read()
    (tmp_path/FILE).write_text('{broken')
    with pytest.raises(ValueError):
        export_scientific_bundle(str(tmp_path))
    assert open(output, 'rb').read() == before
    assert not list(tmp_path.glob('.scientific-data-*'))


@pytest.mark.parametrize('datum', [1000., True, '0', float('nan')])
def test_export_refuses_conflicting_or_malformed_current_datum(tmp_path, datum):
    write(tmp_path); np.savez(tmp_path/'world_data.npz', elevation=np.zeros((4,8)))
    (tmp_path/'world_config.json').write_text(json.dumps({'sea_level_m': datum}))
    with pytest.raises(ValueError):
        export_scientific_bundle(str(tmp_path))


@pytest.mark.parametrize('settings', ['{broken', 'null', '[]'])
def test_export_cannot_turn_unreadable_current_settings_into_unknown_legacy_datum(tmp_path, settings):
    write(tmp_path); np.savez(tmp_path/'world_data.npz', elevation=np.zeros((4,8)))
    output = export_scientific_bundle(str(tmp_path)); before = open(output, 'rb').read()
    (tmp_path/'world_config.json').write_text(settings)
    with pytest.raises(ValueError):
        export_scientific_bundle(str(tmp_path))
    assert open(output, 'rb').read() == before


@pytest.mark.parametrize('mutation', ['change', 'remove', 'add'])
def test_completion_receipt_detects_migration_evidence_mutations(tmp_path, mutation):
    root = saved_world(tmp_path)
    if mutation != 'add': write(root)
    completed = seal(root)
    if mutation != 'add':
        assert completed['files'][FILE] == hashlib.sha256((root/FILE).read_bytes()).hexdigest()
    else:
        assert FILE not in completed['files']
    assert publication.verify(root)['verified']
    if mutation == 'remove': (root/FILE).unlink()
    else: write(root, {**record(), 'method': 'changed'})
    result = publication.verify(root)
    assert not result['verified']
    assert FILE in result[{'change':'changed','remove':'missing','add':'added'}[mutation]]


@pytest.mark.parametrize('numerical', [True, False])
def test_publication_cannot_seal_malformed_history_with_or_without_native_archive(tmp_path, numerical):
    root = saved_world(tmp_path); write(root)
    (root/FILE).write_text('{broken')
    publication.begin(root); publication.writing(root)
    publication.retire_disabled_outputs(root, numerical=numerical, summary=True)
    with pytest.raises(ValueError, match='terrain.datum_migration'):
        publication.finish(root, numerical=numerical)


def test_symlink_is_neither_trusted_nor_shared_even_when_dangling(tmp_path):
    root = tmp_path/'world'; root.mkdir()
    outside = tmp_path/'outside.json'; outside.write_text(json.dumps(record()))
    (root/FILE).symlink_to(outside)
    assert saved_check(root).status == 'error'
    np.savez(root/'world_data.npz', elevation=np.zeros((4,8)))
    with pytest.raises(ValueError, match='symlink'):
        export_scientific_bundle(str(root))
    outside.unlink()
    assert saved_check(root).status == 'error'

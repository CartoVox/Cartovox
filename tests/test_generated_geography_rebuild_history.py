"""Accepted named-site comparisons feed read-only manuscript advisories."""
import json

import pytest

from tests.test_rebuild_drafts import source, ready
from tests.test_rebuild_continuity import summary
from tests.test_generated_settlement_rebuild_history import _bytes, removed
from world import rebuild_drafts as drafts
from world.rebuild_geography_history import BUCKETS, compare, inventory
from world.rebuild_place_history import FILE, read_history
from world.manuscript import create_book, create_chapter
from world.manuscript.links import continuity_report


def geography(directory, values):
    """Save explicit complete named inventories, including empty kinds."""
    path = directory / 'world_summary.json'
    data = json.loads(path.read_text())
    sites = {bucket: {} for bucket in BUCKETS}
    for bucket in BUCKETS:
        data['names'][bucket] = {}
        for ident, name, lat, lon in values.get(bucket, []):
            sites[bucket][ident] = [lat, lon]
            data['names'][bucket][ident] = name
    path.write_text(json.dumps(data))
    (directory / 'name_sites.json').write_text(json.dumps({'schema_version': 2, 'story_seed': 1, 'sites': sites}))


def prepared_geography(source, monkeypatch):
    (source / 'world_summary.json').write_text(json.dumps(summary([('Survivor', 5, 5)])))
    geography(source, {'rivers': [('R1', 'Silverthread', 0, 0), ('R2', 'Renamed River', 20, 20)],
                       'lakes': [('K1', 'Ambermere', -20, -20)]})
    create_book(str(source), 'Book')
    create_chapter(str(source), 'Book', 'Arrival', markdown='They crossed Silverthread at dawn. They reached Ambermere by night. Renamed River flowed.')
    folder, state = ready(source, monkeypatch)
    geography(folder / 'world', {'rivers': [('R1', 'Replacement River', 60, 60), ('R9', 'New River Name', 20, 20)],
                                'lakes': [('K1', 'Replacement Lake', -60, -60)]})
    state = drafts._read(folder)
    state['report'] = drafts.compare(folder / 'before', folder / 'world')
    drafts._write(folder, state)
    return folder, state


def accept(source, state):
    return source.parent / drafts.act(source, state['id'], 'accept')['target_id']


def test_real_accepted_comparison_retains_reused_ids_and_rename_exclusion(source, monkeypatch):
    folder, state = prepared_geography(source, monkeypatch)
    baseline = _bytes(source)
    assert not (source / FILE).exists()
    assert not removed(continuity_report(str(source), 'Book'))
    numeric = (folder / 'world' / 'world_data.npz').read_bytes()
    target = accept(source, state)
    assert _bytes(source) == baseline
    assert (target / 'world_data.npz').read_bytes() == numeric
    assert (target / 'codex/novels/Book/Arrival.md').read_bytes() == baseline['codex/novels/Book/Arrival.md']
    event = read_history(target)['events'][0]
    assert event['geography']['buckets']['rivers']['unpaired'] == ['R1']
    findings = removed(continuity_report(str(target), 'Book'))
    assert [row['quote'] for row in findings] == ['Ambermere', 'Silverthread']
    river = next(row for row in findings if row['quote'] == 'Silverthread')['released_places'][0]
    assert river['bucket'] == 'rivers' and river['feature_id'] == 'R1'
    assert river['provenance']['kind'] == 'generated-geography'
    assert river['provenance']['source_revision'] == 'r0003'
    assert 'not a claim' in findings[0]['world']
    saved = _bytes(target)
    assert removed(continuity_report(str(target), 'Book')) == findings
    assert _bytes(target) == saved
    drafts.act(source, state['id'], 'accept')
    assert _bytes(target) == saved and len(read_history(target)['events']) == 1


@pytest.mark.parametrize('bucket,ident', [('continents', 'L1'), ('ranges', 'M1'), ('rivers', 'R1'),
    ('lakes', 'K1'), ('waters', 'W1'), ('oceans', 'O1'), ('deserts', 'D1')])
def test_each_covered_measured_kind_has_bound_release(source, monkeypatch, bucket, ident):
    (source / 'world_summary.json').write_text(json.dumps(summary([])))
    geography(source, {bucket: [(ident, 'Faraway Named Place', 0, 0)]})
    folder, state = ready(source, monkeypatch)
    geography(folder / 'world', {})
    state = drafts._read(folder); state['report'] = drafts.compare(folder / 'before', folder / 'world')
    drafts._write(folder, state)
    event = read_history(accept(source, state))['events'][0]['geography']['buckets'][bucket]
    assert event['status'] == 'recorded' and event['unpaired'] == [ident]
    assert len(event['before'][ident]['source_identity']['entity_id']) == 32


def test_nearby_ambiguous_candidate_and_current_reused_authored_label_stay_quiet(source, monkeypatch):
    folder, state = prepared_geography(source, monkeypatch)
    # Multiple possible nearby river counterparts suppress disappearance;
    # a manually given old lake label on an unrelated current lake also stays quiet.
    geography(folder / 'world', {'rivers': [('R3', 'East Fork', 0, .1), ('R4', 'West Fork', 0, -.1), ('R9', 'New River Name', 20, 20)],
                                'lakes': [('K8', 'Ambermere', 60, 60)]})
    state['report'] = drafts.compare(folder / 'before', folder / 'world'); drafts._write(folder, state)
    target = accept(source, state)
    event = read_history(target)['events'][0]['geography']['buckets']
    assert 'R1' not in event['rivers']['unpaired']
    assert removed(continuity_report(str(target), 'Book')) == []


@pytest.mark.parametrize('damage', ['missing-sites', 'missing-bucket', 'partial-names', 'invalid-point', 'legacy-version'])
@pytest.mark.parametrize('side', ['before', 'world'])
def test_incomplete_old_or_new_inventories_never_infer_missing_places(source, monkeypatch, damage, side):
    folder, state = prepared_geography(source, monkeypatch)
    target = folder / side
    sites = json.loads((target / 'name_sites.json').read_text())
    if damage == 'missing-sites':
        (target / 'name_sites.json').unlink()
    else:
        if damage == 'missing-bucket': sites['sites'].pop('rivers')
        if damage == 'partial-names': sites['sites']['rivers']['R10'] = [0, 0]
        if damage == 'invalid-point': sites['sites']['rivers']['R1'] = [100, 0]
        if damage == 'legacy-version': sites['schema_version'] = 1
        (target / 'name_sites.json').write_text(json.dumps(sites))
    state['report'] = drafts.compare(folder / 'before', folder / 'world'); drafts._write(folder, state)
    target = accept(source, state)
    assert read_history(target)['events'][0]['geography']['buckets']['rivers']['unpaired'] == []
    report = continuity_report(str(target), 'Book')
    assert 'Silverthread' not in [row['quote'] for row in removed(report)]
    coverage = next(row for row in report['coverage']['checks'] if row['id'] == 'removed_places')
    assert 'coverage unavailable' in coverage['reason']


def test_a_comparison_from_an_earlier_version_asks_for_a_fresh_draft(source, monkeypatch):
    folder, state = prepared_geography(source, monkeypatch)
    original = _bytes(source)
    state['report'].pop('geography'); drafts._write(folder, state)
    with pytest.raises(RuntimeError, match='Build a fresh draft'):
        accept(source, state)
    assert _bytes(source) == original and not (folder / 'world' / FILE).exists()


def test_changed_final_named_inventory_blocks_publish_and_preserves_bytes(source, monkeypatch):
    folder, state = prepared_geography(source, monkeypatch)
    target = folder / 'world'; original = _bytes(source)
    data = json.loads((target / 'world_summary.json').read_text())
    data['names']['rivers']['R1'] = 'Changed after comparison'
    (target / 'world_summary.json').write_text(json.dumps(data))
    with pytest.raises(RuntimeError, match='named geography evidence changed'):
        accept(source, state)
    assert _bytes(source) == original
    assert not (source.parent / state['target_id']).exists() and not (target / FILE).exists()


def test_adoption_undo_backup_and_damaged_evidence_are_bounded(source, monkeypatch, tmp_path):
    import shutil
    import zipfile
    from world.project_backup import export_project_backup
    folder, state = prepared_geography(source, monkeypatch)
    original = _bytes(source)
    drafts.act(source, state['id'], 'adopt')
    saved = (source / FILE).read_bytes()
    event = read_history(source)['events'][0]
    assert event['source_world_id'] == event['target_world_id'] == source.name
    probe = tmp_path / 'read-probe'; shutil.copytree(source, probe)
    with zipfile.ZipFile(export_project_backup(str(probe))) as archive:
        assert archive.read('project/' + FILE) == saved
    corrupted = json.loads(saved); corrupted['events'][0]['geography']['buckets']['rivers']['unpaired'] = ['R99']
    (probe / FILE).write_text(json.dumps(corrupted))
    report = continuity_report(str(probe), 'Book')
    assert not removed(report)
    assert next(row for row in report['coverage']['checks'] if row['id'] == 'removed_places')['status'] == 'unavailable'
    drafts.act(source, state['id'], 'restore-original')
    assert not (source / FILE).exists()
    assert (source / 'codex/novels/Book/Arrival.md').read_bytes() == original['codex/novels/Book/Arrival.md']


def test_pair_budget_and_subject_bound_are_explicit_unavailable(source, monkeypatch):
    from world import rebuild_geography_history as history
    folder, state = prepared_geography(source, monkeypatch)
    monkeypatch.setattr(history, 'MAX_PAIR_CHECKS', 1)
    result = compare(folder / 'before', folder / 'world')
    assert result['buckets']['rivers']['status'] == 'unavailable'
    assert not result['buckets']['rivers']['unpaired']
    monkeypatch.setattr(history, 'MAX_SUBJECTS', 1)
    assert inventory(folder / 'before')['rivers'] is None


def test_geography_retention_bound_failure_and_conflicting_retry_preserve_ledger(source, monkeypatch):
    import copy
    from world import rebuild_place_history as history
    from world.freshness import digest
    folder, state = prepared_geography(source, monkeypatch)
    target = accept(source, state); state = drafts._read(folder)
    monkeypatch.setattr(history, 'MAX_EVENTS', 2)
    for ident in ('b', 'd'):
        extra = copy.deepcopy(state); extra['id'] = ident * 32
        history.capture(target, extra)
    saved = (target / FILE).read_bytes()
    ledger = read_history(target)
    assert len(ledger['events']) == 2 and ledger['discarded_events'] == 1
    assert all(row['geography']['buckets']['rivers']['unpaired'] == ['R1'] for row in ledger['events'])
    extra['report']['geography']['buckets']['rivers']['before']['R1']['subject']['name'] = 'Changed prior evidence'
    record = extra['report']['geography']['buckets']['rivers']['before']['R1']
    record['binding'] = record['source_identity']['binding'] = digest(record['subject'])
    evidence = extra['report']['geography']; evidence['evidence_digest'] = digest({k: v for k, v in evidence.items() if k != 'evidence_digest'})
    with pytest.raises(RuntimeError, match='different evidence'):
        history.capture(target, extra)
    assert (target / FILE).read_bytes() == saved

    monkeypatch.setattr(history, 'MAX_BYTES', len(saved))
    extra['id'] = 'e' * 32
    # Pad only source names through many valid records so one event exceeds
    # the byte limit. The existing ledger must never be truncated on failure.
    before = evidence['buckets']['rivers']['before']
    for index in range(10, 150):
        subject = dict(id=f'R{index}', name='Long generated name ' + 'x' * 150, bucket='rivers', position=[0, 0])
        before[f'R{index}'] = dict(subject=subject, binding=digest(subject), source_identity=dict(entity_id=f'{index:032x}', binding=digest(subject)))
    evidence['evidence_digest'] = digest({k: v for k, v in evidence.items() if k != 'evidence_digest'})
    with pytest.raises(ValueError, match='size bound'):
        history.capture(target, extra)
    assert (target / FILE).read_bytes() == saved


def test_actual_reviewed_settlement_name_transfer_preserves_geography_evidence(source, monkeypatch):
    from tests.test_rebuild_name_apply import fixture, refresh, LOCATION
    from tests.test_rebuild_reference_apply import select
    # Exercise the current authorized name application, which supports
    # settlements and reserves other named display buckets from rewriting.
    folder, state = fixture(source, monkeypatch)
    for directory in (folder / 'before', folder / 'world'):
        geography(directory, {'rivers': [('R1', 'Silverthread', 0, 0)]})
    state = drafts._read(folder)
    state['report'] = drafts.compare(folder / 'before', folder / 'world')
    drafts._write(folder, state)
    refresh(folder)
    select(source, state, LOCATION)
    target = accept(source, state)
    assert json.loads((target / 'world_summary.json').read_text())['names']['cities']['C3'] == 'Alpha'
    event = read_history(target)['events'][0]['geography']['buckets']['rivers']
    assert event['status'] == 'recorded' and event['unpaired'] == []
    assert event['after']['R1']['subject']['name'] == 'Silverthread'


def test_actual_accept_checks_geography_when_settlement_coverage_is_unavailable(source, monkeypatch):
    folder, state = prepared_geography(source, monkeypatch)
    # A missing original settlement tier has no bearing on complete named
    # river/lake inventories. Neither kind should acquire inferred settlements.
    baseline = folder / 'before' / 'world_summary.json'
    data = json.loads(baseline.read_text()); data.pop('towns'); baseline.write_text(json.dumps(data))
    state['report'] = drafts.compare(folder / 'before', folder / 'world'); drafts._write(folder, state)
    original = _bytes(source)
    target = accept(source, state)
    assert _bytes(source) == original
    event = read_history(target)['events'][0]
    assert event['status'] == 'unavailable' and event['unpaired'] == []
    assert event['geography']['buckets']['rivers']['status'] == 'recorded'
    report = continuity_report(str(target), 'Book')
    assert sorted(row['quote'] for row in removed(report)) == ['Ambermere', 'Silverthread']
    coverage = next(row for row in report['coverage']['checks'] if row['id'] == 'removed_places')
    assert coverage['status'] == 'checked'
    assert 'Settlement comparison coverage is unavailable for 1 retained events' in coverage['reason']
    assert 'no settlement disappearance is inferred' in coverage['reason']
    # An earlier legacy event without geography cannot hide the later usable
    # geography event either; its settlement gap is disclosed independently.
    import copy
    from world.freshness import digest
    ledger = read_history(target); legacy = copy.deepcopy(event)
    legacy['draft_id'] = 'b' * 32; legacy.pop('geography')
    legacy['evidence_digest'] = digest({key: value for key, value in legacy.items() if key != 'evidence_digest'})
    ledger['events'].insert(0, legacy); (target / FILE).write_text(json.dumps(ledger))
    report = continuity_report(str(target), 'Book')
    assert sorted(row['quote'] for row in removed(report)) == ['Ambermere', 'Silverthread']
    assert 'coverage is unavailable for 2 retained events' in next(
        row for row in report['coverage']['checks'] if row['id'] == 'removed_places')['reason']


@pytest.mark.parametrize('field,bad', [('before', None), ('before', 7), ('after', False),
    ('after', []), ('reach_km', {}), ('unpaired', [None]), ('status', []), ('status', {})])
def test_malformed_comparison_container_is_a_controlled_value_error(source, monkeypatch, field, bad):
    from world.rebuild_geography_history import validate
    from world.freshness import digest
    folder, state = prepared_geography(source, monkeypatch)
    evidence = state['report']['geography']
    evidence['buckets']['rivers'][field] = bad
    evidence['evidence_digest'] = digest({k: v for k, v in evidence.items() if k != 'evidence_digest'})
    with pytest.raises(ValueError, match='named-geography coverage'):
        validate(evidence)


def test_nonstring_saved_subject_id_is_a_controlled_value_error(source, monkeypatch):
    from world.rebuild_geography_history import validate
    from world.freshness import digest
    folder, state = prepared_geography(source, monkeypatch)
    evidence = state['report']['geography']
    evidence['buckets']['rivers']['after'] = {17: {'subject': {'id': 17, 'bucket': 'rivers'}}}
    evidence['evidence_digest'] = digest({k: v for k, v in evidence.items() if k != 'evidence_digest'})
    with pytest.raises(ValueError, match='named-geography subject'):
        validate(evidence)

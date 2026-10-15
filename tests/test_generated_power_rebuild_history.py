"""Generated powers require complete independent saved model/site coverage."""
import copy
import json

import pytest

from tests.test_rebuild_drafts import source, ready
from tests.test_rebuild_continuity import summary
from tests.test_generated_geography_rebuild_history import geography, accept
from tests.test_generated_settlement_rebuild_history import _bytes, removed
from world import rebuild_drafts as drafts, rebuild_power_history as powers
from world.freshness import digest
from world.manuscript import create_book, create_chapter
from world.manuscript.links import continuity_report
from world.rebuild_place_history import FILE, read_history


def save_powers(directory, values):
    """Save the complete producer shapes, including explicit zero coverage."""
    path = directory / 'world_summary.json'
    data = json.loads(path.read_text())
    rows, labels, sites = [], {}, {}
    for i, value in enumerate(values, 1):
        name, lat, lon, *authored = value
        row = dict(name='Feywood', kind='feywood', lat=lat, lon=lon, area_km2=100)
        if authored: row.update(custom_lore='Author words', author_named=True)
        rows.append(row); labels[f'P{i}'] = name
        if not authored: sites[f'P{i}'] = [round(lat, 4), round(lon, 4)]
    data['places_of_power'] = rows; data['names']['powers'] = labels
    path.write_text(json.dumps(data))
    model_path = directory / 'atlas_source.json'
    model = json.loads(model_path.read_text()) if model_path.exists() else {'schema_version': 2}
    model['schema_version'] = 2
    model['fantasy'] = dict(regions=rows, leylines=[])
    model_path.write_text(json.dumps(model))
    path = directory / 'name_sites.json'
    saved = json.loads(path.read_text()); saved['sites']['powers'] = sites
    path.write_text(json.dumps(saved))


def prepared(source, monkeypatch):
    (source / 'world_summary.json').write_text(json.dumps(summary([])))
    geography(source, {})
    save_powers(source, [('Amberwell', 0, 0), ('Stillspire', 20, 20), ('Authorpoint', -20, -20, True)])
    create_book(str(source), 'Book')
    create_chapter(str(source), 'Book', 'Arrival', markdown='They reached Amberwell. Stillspire shone. Authorpoint waited.')
    folder, state = ready(source, monkeypatch)
    save_powers(folder / 'world', [('Replacement', 60, 60), ('Renamed Spire', 20, 20)])
    state = drafts._read(folder)
    refresh(folder, state)
    return folder, state


def refresh(folder, state):
    state['report'] = drafts.compare(folder / 'before', folder / 'world')
    drafts._write(folder, state)


def test_accepted_rank_reuse_proves_generated_power_advisory_and_preserves_bytes(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    original = _bytes(source); numeric = (folder / 'world/world_data.npz').read_bytes()
    target = accept(source, state)
    assert _bytes(source) == original and (target / 'world_data.npz').read_bytes() == numeric
    assert (target / 'codex/novels/Book/Arrival.md').read_bytes() == original['codex/novels/Book/Arrival.md']
    evidence = read_history(target)['events'][0]['geography']['powers']
    assert evidence['status'] == 'recorded' and evidence['unpaired'] == ['P1']
    assert 'P3' not in evidence['before']
    finding, = removed(continuity_report(str(target), 'Book'))
    assert finding['quote'] == 'Amberwell' and finding['released_places'][0]['bucket'] == 'powers'
    assert finding['released_places'][0]['provenance']['kind'] == 'generated-geography'
    assert 'not a claim' in finding['world']
    saved = _bytes(target)
    assert removed(continuity_report(str(target), 'Book')) == [finding] and _bytes(target) == saved
    drafts.act(source, state['id'], 'accept'); assert _bytes(target) == saved
    scope = next(row for row in continuity_report(str(target), 'Book')['coverage']['checks'] if row['id'] == 'removed_places')['reason']
    assert 'Power evidence is present in 1 of 1' in scope


@pytest.mark.parametrize('rows', [
    [('New Name', 0, 0)], [('Nearby', 0, .1)], [('East', 0, .1), ('West', 0, -.1)],
    [('Amberwell', 60, 60)],
])
def test_same_near_ambiguous_rename_and_current_name_reuse_are_quiet(source, monkeypatch, rows):
    folder, state = prepared(source, monkeypatch); save_powers(folder / 'world', rows); refresh(folder, state)
    assert 'Amberwell' not in [row['quote'] for row in removed(continuity_report(str(accept(source, state)), 'Book'))]


@pytest.mark.parametrize('side', ['before', 'world'])
@pytest.mark.parametrize('damage', ['missing-model', 'legacy-model', 'missing-regions', 'partial-summary', 'partial-labels', 'partial-sites', 'extra-sites', 'bad-position', 'bad-authored', 'site-mismatch'])
def test_missing_malformed_partial_inventories_are_unavailable(source, monkeypatch, side, damage):
    folder, state = prepared(source, monkeypatch); directory = folder / side
    model = json.loads((directory / 'atlas_source.json').read_text())
    summary = json.loads((directory / 'world_summary.json').read_text())
    sites = json.loads((directory / 'name_sites.json').read_text())
    if damage == 'missing-model': (directory / 'atlas_source.json').unlink()
    else:
        if damage == 'legacy-model': model['schema_version'] = 1
        if damage == 'missing-regions': model['fantasy'].pop('regions')
        if damage == 'partial-summary': summary['places_of_power'].pop()
        if damage == 'partial-labels': summary['names']['powers'].pop('P1')
        if damage == 'partial-sites': sites['sites']['powers'].pop('P1')
        if damage == 'extra-sites': sites['sites']['powers']['P9'] = [0, 0]
        if damage == 'bad-position': model['fantasy']['regions'][0]['lat'] = 100
        if damage == 'bad-authored': model['fantasy']['regions'][0]['custom_lore'] = []
        if damage == 'site-mismatch': sites['sites']['powers']['P1'] = [5, 5]
        (directory / 'atlas_source.json').write_text(json.dumps(model))
    (directory / 'world_summary.json').write_text(json.dumps(summary))
    (directory / 'name_sites.json').write_text(json.dumps(sites)); refresh(folder, state)
    assert state['report']['geography']['powers']['status'] == 'unavailable'
    target = accept(source, state)
    assert not removed(continuity_report(str(target), 'Book'))


def test_explicit_empty_model_proves_zero_and_bounded_pair_work(source, monkeypatch):
    folder, state = prepared(source, monkeypatch); save_powers(folder / 'world', [])
    evidence = powers.compare(folder / 'before', folder / 'world'); powers.validate(evidence)
    assert evidence['status'] == 'recorded' and evidence['unpaired'] == ['P1', 'P2']
    summary = json.loads((folder / 'world/world_summary.json').read_text()); summary.pop('places_of_power')
    (folder / 'world/world_summary.json').write_text(json.dumps(summary))
    assert powers.inventory(folder / 'world') == {}
    monkeypatch.setattr(powers, 'MAX_SUBJECTS', 1); assert powers.inventory(folder / 'before') is None


def test_independent_power_coverage_with_missing_settlement_sites_and_legacy_events(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    path = folder / 'before/world_summary.json'; data = json.loads(path.read_text()); data.pop('towns'); path.write_text(json.dumps(data))
    path = folder / 'before/name_sites.json'; data = json.loads(path.read_text()); data['sites'].pop('rivers'); path.write_text(json.dumps(data))
    refresh(folder, state); target = accept(source, state)
    event = read_history(target)['events'][0]
    assert event['status'] == 'unavailable' and event['geography']['buckets']['rivers']['status'] == 'unavailable'
    assert [row['quote'] for row in removed(continuity_report(str(target), 'Book'))] == ['Amberwell']


def test_old_events_cannot_acquire_retroactive_power_coverage(source, monkeypatch):
    folder, state = prepared(source, monkeypatch); geography = state['report']['geography']; geography.pop('powers')
    geography['evidence_digest'] = digest({k: v for k, v in geography.items() if k != 'evidence_digest'}); drafts._write(folder, state)
    target = accept(source, state)
    assert 'powers' not in read_history(target)['events'][0]['geography']
    assert not removed(continuity_report(str(target), 'Book'))


@pytest.mark.parametrize('change', ['model', 'sites', 'label', 'extra'])
def test_final_inventory_drift_blocks_publish_without_author_mutation(source, monkeypatch, change):
    folder, state = prepared(source, monkeypatch); original = _bytes(source)
    if change == 'extra': save_powers(folder / 'world', [('Replacement', 60, 60), ('Renamed Spire', 20, 20), ('Extra', 0, 0)])
    else:
        filename = {'model': 'atlas_source.json', 'sites': 'name_sites.json', 'label': 'world_summary.json'}[change]
        path = folder / 'world' / filename; data = json.loads(path.read_text())
        if change == 'model': data['fantasy']['regions'][0]['lat'] = 50
        if change == 'sites': data['sites']['powers']['P1'] = [50, 60]
        if change == 'label': data['names']['powers']['P1'] = 'Changed'
        path.write_text(json.dumps(data))
    with pytest.raises(RuntimeError, match='power evidence changed'): accept(source, state)
    assert _bytes(source) == original and not (folder / 'world' / FILE).exists()


@pytest.mark.parametrize('field,bad', [('status', []), ('before', None), ('unpaired', ['P9']), ('unpaired', []), ('reach_km', True), ('radius_km', 0)])
def test_saved_power_evidence_validates_before_use(source, monkeypatch, field, bad):
    folder, state = prepared(source, monkeypatch); evidence = copy.deepcopy(state['report']['geography']['powers']); evidence[field] = bad
    evidence['evidence_digest'] = digest({k: v for k, v in evidence.items() if k != 'evidence_digest'})
    with pytest.raises(ValueError, match='power'): powers.validate(evidence)


def test_empty_custom_author_note_is_not_generated_and_raw_notes_preserve_bytes(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    directory = folder / 'before'
    model = json.loads((directory / 'atlas_source.json').read_text())
    model['fantasy']['regions'][2]['custom_lore'] = ''
    model['fantasy']['regions'][2].pop('author_named')
    (directory / 'atlas_source.json').write_text(json.dumps(model))
    summary = json.loads((directory / 'world_summary.json').read_text()); summary['places_of_power'] = model['fantasy']['regions']
    (directory / 'world_summary.json').write_text(json.dumps(summary))
    sites = json.loads((directory / 'name_sites.json').read_text()); sites['sites']['powers']['P3'] = [-20, -20]
    (directory / 'name_sites.json').write_text(json.dumps(sites))
    assert set(powers.inventory(directory)) == {'P1', 'P2'}
    # Raw author lore is not a position/identity and cannot complete coverage.
    notes = {'places_of_power': {'P1': {'history': 'The author remembers Amberwell.'}}}
    for side in ('before', 'world'):
        (folder / side / 'lore_overrides.json').write_text(json.dumps(notes))
    refresh(folder, state)
    raw = (folder / 'world/lore_overrides.json').read_bytes()
    target = accept(source, state)
    assert (target / 'lore_overrides.json').read_bytes() == raw
    # Current authored lore keeps its label live; generated history must not
    # override the existing raw-author-note guard.
    assert removed(continuity_report(str(target), 'Book')) == []


def test_power_input_and_pair_bounds_are_unavailable(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    monkeypatch.setattr(powers, 'MAX_PAIR_CHECKS', 1)
    evidence = powers.compare(folder / 'before', folder / 'world'); powers.validate(evidence)
    assert evidence['status'] == 'unavailable' and evidence['unpaired'] == []
    monkeypatch.setattr('world.rebuild_geography_history.MAX_INPUT_BYTES', 1)
    assert powers.inventory(folder / 'before') is None


def test_power_model_symlink_and_invalid_subject_binding_are_controlled(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    model = folder / 'before/atlas_source.json'; model.unlink(); model.symlink_to(source / 'atlas_source.json')
    assert powers.inventory(folder / 'before') is None
    evidence = copy.deepcopy(state['report']['geography']['powers'])
    evidence['before']['P1']['source_identity']['binding'] = '0' * 64
    evidence['evidence_digest'] = digest({k: v for k, v in evidence.items() if k != 'evidence_digest'})
    with pytest.raises(ValueError, match='power identity'): powers.validate(evidence)


def test_site_rounding_across_date_line_preserves_complete_inventory(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    save_powers(folder / 'world', [('Seam Site', .123456, 179.99999)])
    inventory = powers.inventory(folder / 'world')
    assert inventory['P1']['position'] == [.123456, 179.99999]
    save_powers(folder / 'before', [('Former Label', .123456, -180)])
    evidence = powers.compare(folder / 'before', folder / 'world'); powers.validate(evidence)
    assert evidence['status'] == 'recorded' and evidence['unpaired'] == []


@pytest.mark.parametrize('field', ['name', 'custom_lore'])
def test_a_name_transfer_into_power_prose_still_accepts(source, monkeypatch, field):
    """Transferring a town's name relabels a power's words in the summary but
    not in the model; the power still sits where it was compared."""
    from tests.test_rebuild_name_apply import fixture, refresh as capture_names, LOCATION
    from tests.test_rebuild_reference_apply import select
    folder, state = fixture(source, monkeypatch)
    for directory in (folder / 'before', folder / 'world'):
        geography(directory, {})
        save_powers(directory, [('Amberwell', 0, 0), ('Authorpoint', -20, -20, True)])
        for filename, rows in (('world_summary.json', ('places_of_power',)), ('atlas_source.json', ('fantasy', 'regions'))):
            data = json.loads((directory / filename).read_text())
            place = data[rows[0]] if len(rows) == 1 else data[rows[0]][rows[1]]
            place[0 if field == 'name' else 1][field] = 'The witches of Copper and Alpha tend this wood'
            (directory / filename).write_text(json.dumps(data))
    refresh(folder, drafts._read(folder))
    capture_names(folder)
    state = drafts._read(folder)
    assert state['report']['geography']['powers']['status'] == 'recorded'
    select(source, state, LOCATION)
    target = accept(source, state)
    summary = json.loads((target / 'world_summary.json').read_text())
    assert summary['places_of_power'] != json.loads((target / 'atlas_source.json').read_text())['fantasy']['regions']
    assert read_history(target)['events'][0]['geography']['powers']['status'] == 'recorded'


def _next_draft(target, monkeypatch):
    import tests.test_rebuild_drafts as fixtures
    from world.manifest import load_manifest
    original, revision = fixtures.submission, load_manifest(str(target))['active_revision']
    monkeypatch.setattr(fixtures, 'submission', lambda: {**original(), 'active_revision': revision})
    return fixtures.ready(target, monkeypatch, identifier='b' * 32)


@pytest.mark.parametrize('damage', ['{', '{}', 'tuned'])
def test_a_damaged_or_retuned_history_never_blocks_the_next_accept(source, monkeypatch, damage):
    folder, state = prepared(source, monkeypatch)
    target = accept(source, state)
    first = read_history(target)['events'][0]
    if damage == 'tuned':
        # A later release retunes the reach and the shared-ground share; saved
        # events keep the ones they were compared with.
        monkeypatch.setattr(powers, 'REACH', powers.REACH + 1.0)
        monkeypatch.setattr('world.rebuild_region_history.REGION_OVERLAP', .25)
        assert read_history(target)['events'] == [first]
    else:
        (target / FILE).write_text(damage)
    folder, state = _next_draft(target, monkeypatch)
    final = target.parent / drafts.act(target, state['id'], 'accept')['target_id']
    events = read_history(final)['events']
    assert [event['draft_id'] for event in events] == [first['draft_id']] * (damage == 'tuned') + [state['id']]
    if damage == 'tuned':
        assert events[1]['geography']['powers']['reach_km'] == powers.REACH
    aside = list(final.glob(FILE + '.unreadable-*'))
    assert [path.read_text() for path in aside] == ([] if damage == 'tuned' else [damage])


def test_a_default_size_world_summary_keeps_geography_and_powers_available(source, monkeypatch):
    """A 1440x720 world's summary is 12-15 MB (its lore travels in it); the
    comparison reads it rather than calling every bucket unavailable."""
    from world.rebuild_geography_history import inventory as geography_inventory
    folder, state = prepared(source, monkeypatch)
    for side in ('before', 'world'):
        path = folder / side / 'world_summary.json'
        data = json.loads(path.read_text()); data['lore'] = {'text': 'x' * (14 * 1024 * 1024)}
        path.write_text(json.dumps(data))
    assert (folder / 'world/world_summary.json').stat().st_size > 14 * 1024 * 1024
    assert all(rows is not None for rows in geography_inventory(folder / 'world').values())
    evidence = powers.compare(folder / 'before', folder / 'world'); powers.validate(evidence)
    assert evidence['status'] == 'recorded' and evidence['unpaired'] == ['P1']

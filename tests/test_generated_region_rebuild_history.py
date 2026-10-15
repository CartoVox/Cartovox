"""Natural-region advisories need complete saved ground, not reused ranks."""
import copy
import json

import numpy as np
import pytest

from tests.test_rebuild_drafts import source, ready
from tests.test_generated_geography_rebuild_history import accept, geography
from tests.test_generated_settlement_rebuild_history import _bytes, removed
from tests.test_rebuild_continuity import summary
from world import rebuild_drafts as drafts
from world.freshness import digest
from world.manuscript import create_book, create_chapter
from world.manuscript.check_coverage import input_fingerprint
from world.manuscript.links import continuity_report
from world.rebuild_place_history import FILE, read_history
from world import rebuild_region_history as regions


def save_regions(directory, rows, *, shape=None):
    """Replace only explicit synthetic region/land fields in a test world."""
    path = directory / 'world_data.npz'
    with np.load(path, allow_pickle=False) as archive:
        fields = {name: archive[name] for name in archive.files}
    shape = shape or fields['land'].shape
    raster = np.full(shape, -1, dtype=np.int32)
    records = []
    for index, (name, cells) in enumerate(rows):
        raster.reshape(-1)[cells] = index
        records.append(dict(id=f'phys_{index:04d}', name=name, cells=len(cells),
            centroid=dict(latitude_deg=0, longitude_deg=index * 10), label='plain'))
    fields.update(land=raster >= 0, physiographic_region=raster)
    np.savez_compressed(path, **fields)
    (directory / 'physiography.json').write_text(json.dumps(dict(schema_version=1, region_count=len(rows), regions=records)))


def prepared(source, monkeypatch):
    (source / 'world_summary.json').write_text(json.dumps(summary([])))
    geography(source, {})
    save_regions(source, [('Amberplain', list(range(6))), ('Stillvale', list(range(20, 28)))])
    create_book(str(source), 'Book')
    create_chapter(str(source), 'Book', 'Arrival', markdown='They crossed Amberplain. Stillvale slept.')
    folder, state = ready(source, monkeypatch)
    save_regions(folder / 'world', [('Replacement', list(range(100, 106))), ('Renamed Vale', list(range(20, 28)))])
    state = drafts._read(folder)
    state['report'] = drafts.compare(folder / 'before', folder / 'world')
    drafts._write(folder, state)
    return folder, state


def test_accepted_region_rank_reuse_is_bound_read_only_and_fresh(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    original = _bytes(source)
    numeric = (folder / 'world' / 'world_data.npz').read_bytes()
    sidecar = (folder / 'world' / 'physiography.json').read_bytes()
    target = accept(source, state)
    assert _bytes(source) == original
    assert (target / 'world_data.npz').read_bytes() == numeric
    assert (target / 'physiography.json').read_bytes() == sidecar
    assert (target / 'codex/novels/Book/Arrival.md').read_bytes() == original['codex/novels/Book/Arrival.md']
    event = read_history(target)['events'][0]['geography']['natural_regions']
    assert event['status'] == 'recorded' and event['unpaired'] == ['phys_0000']
    report = continuity_report(str(target), 'Book')
    finding, = removed(report)
    assert finding['quote'] == 'Amberplain'
    place, = finding['released_places']
    assert place['bucket'] == 'physiography' and place['feature_id'] == 'phys_0000'
    assert place['provenance']['kind'] == 'generated-geography'
    assert len(place['provenance']['entity_id']) == 32
    assert 'not a claim' in finding['world']
    assert 'Natural-region evidence is present in 1 of 1' in next(row for row in report['coverage']['checks'] if row['id'] == 'removed_places')['reason']
    saved = _bytes(target)
    assert removed(continuity_report(str(target), 'Book')) == [finding]
    assert _bytes(target) == saved
    drafts.act(source, state['id'], 'accept')
    assert _bytes(target) == saved
    fingerprint = input_fingerprint(str(target), 'Book')
    data = json.loads((target / 'physiography.json').read_text())
    data['regions'][0]['name'] = 'Amberplain'
    (target / 'physiography.json').write_text(json.dumps(data))
    assert input_fingerprint(str(target), 'Book') != fingerprint
    assert removed(continuity_report(str(target), 'Book')) == []


def test_a_retuned_overlap_share_keeps_saved_events_and_drafts_valid(source, monkeypatch):
    """Each event is checked against the share it was compared with."""
    folder, state = prepared(source, monkeypatch)
    monkeypatch.setattr(regions, 'REGION_OVERLAP', .9)
    regions.validate(state['report']['geography']['natural_regions'])
    target = accept(source, state)
    event = read_history(target)['events'][0]['geography']['natural_regions']
    assert event['overlap_fraction'] == .5 and event['unpaired'] == ['phys_0000']
    forged = copy.deepcopy(event); forged['unpaired'] = []
    forged['evidence_digest'] = digest({k: v for k, v in forged.items() if k != 'evidence_digest'})
    with pytest.raises(ValueError, match='correspondence'): regions.validate(forged)


@pytest.mark.parametrize('rows', [
    [('Split East', [0, 1, 2]), ('Split West', [3, 4, 5])],
    [('Merged Vale', list(range(6)) + list(range(20, 28)))],
    [('Amberplain', list(range(100, 106)))],
])
def test_split_merge_rename_and_current_reuse_stay_quiet(source, monkeypatch, rows):
    folder, state = prepared(source, monkeypatch)
    save_regions(folder / 'world', rows)
    state['report'] = drafts.compare(folder / 'before', folder / 'world'); drafts._write(folder, state)
    findings = removed(continuity_report(str(accept(source, state)), 'Book'))
    assert 'Amberplain' not in [row['quote'] for row in findings]


@pytest.mark.parametrize('side', ['before', 'world'])
@pytest.mark.parametrize('damage', ['missing-json', 'missing-raster', 'partial-records', 'partial-land', 'bad-cells', 'duplicate-id', 'bad-position', 'different-grid', 'legacy-version'])
def test_absent_partial_malformed_and_resolution_inputs_infer_nothing(source, monkeypatch, side, damage):
    folder, state = prepared(source, monkeypatch)
    directory = folder / side
    data = json.loads((directory / 'physiography.json').read_text())
    if damage == 'missing-json':
        (directory / 'physiography.json').unlink()
    elif damage in {'missing-raster', 'partial-land'}:
        with np.load(directory / 'world_data.npz') as archive:
            fields = {key: archive[key] for key in archive.files}
        if damage == 'missing-raster': fields.pop('physiographic_region')
        else: fields['physiographic_region'].reshape(-1)[np.flatnonzero(fields['land'].reshape(-1))[0]] = -1
        np.savez_compressed(directory / 'world_data.npz', **fields)
    elif damage == 'different-grid':
        save_regions(directory, [('Elsewhere', [0])], shape=(2, 4))
    else:
        if damage == 'partial-records': data['regions'].pop()
        if damage == 'bad-cells': data['regions'][0]['cells'] += 1
        if damage == 'duplicate-id': data['regions'][1]['id'] = data['regions'][0]['id']
        if damage == 'bad-position': data['regions'][0]['centroid']['latitude_deg'] = 100
        if damage == 'legacy-version': data['schema_version'] = 0
        (directory / 'physiography.json').write_text(json.dumps(data))
    state['report'] = drafts.compare(folder / 'before', folder / 'world'); drafts._write(folder, state)
    assert state['report']['geography']['natural_regions']['status'] == 'unavailable'
    target = accept(source, state)
    assert not removed(continuity_report(str(target), 'Book'))
    scope = next(row for row in continuity_report(str(target), 'Book')['coverage']['checks'] if row['id'] == 'removed_places')['reason']
    assert 'physiography' in scope and 'no disappearance is inferred' in scope


def test_region_coverage_independent_of_missing_settlements_and_sites(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    (folder / 'before' / 'name_sites.json').unlink()
    data = json.loads((folder / 'before' / 'world_summary.json').read_text()); data.pop('towns')
    (folder / 'before' / 'world_summary.json').write_text(json.dumps(data))
    state['report'] = drafts.compare(folder / 'before', folder / 'world'); drafts._write(folder, state)
    target = accept(source, state)
    event = read_history(target)['events'][0]
    assert event['status'] == 'unavailable' and event['unpaired'] == []
    assert event['geography']['buckets']['rivers']['status'] == 'unavailable'
    finding, = removed(continuity_report(str(target), 'Book'))
    assert finding['quote'] == 'Amberplain'


def test_old_geography_events_have_no_retroactive_region_coverage(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    evidence = state['report']['geography']; evidence.pop('natural_regions')
    evidence['evidence_digest'] = digest({key: value for key, value in evidence.items() if key != 'evidence_digest'})
    drafts._write(folder, state)
    target = accept(source, state)
    assert 'natural_regions' not in read_history(target)['events'][0]['geography']
    assert not removed(continuity_report(str(target), 'Book'))


@pytest.mark.parametrize('change', ['rename', 'footprint', 'land'])
def test_final_name_or_footprint_drift_blocks_publish(source, monkeypatch, change):
    folder, state = prepared(source, monkeypatch)
    target = folder / 'world'
    original = _bytes(source)
    rows = [('Replacement', list(range(100, 106))), ('Renamed Vale', list(range(20, 28)))]
    if change == 'rename': rows[0] = ('Changed', rows[0][1])
    if change == 'footprint': rows[0] = ('Replacement', list(range(101, 107)))
    save_regions(target, rows)
    if change == 'land':
        with np.load(target / 'world_data.npz') as archive: fields = {key: archive[key] for key in archive.files}
        fields['land'].reshape(-1)[0] = True
        np.savez_compressed(target / 'world_data.npz', **fields)
    with pytest.raises(RuntimeError, match='natural-region evidence changed'):
        accept(source, state)
    assert _bytes(source) == original and not (target / FILE).exists()


@pytest.mark.parametrize('field,bad', [('unpaired', ['phys_9999']), ('status', []), ('shapes', []),
    ('before', None), ('overlaps', [['phys_0001', 'phys_0001', 1000]]), ('overlap_fraction', True)])
def test_corrupt_saved_region_evidence_is_controlled_unavailable(source, monkeypatch, field, bad):
    folder, state = prepared(source, monkeypatch)
    evidence = copy.deepcopy(state['report']['geography']['natural_regions'])
    evidence[field] = bad
    evidence['evidence_digest'] = digest({key: value for key, value in evidence.items() if key != 'evidence_digest'})
    with pytest.raises(ValueError, match='natural-region'):
        regions.validate(evidence)


def test_bounds_explicit_empty_inventory_and_unnamed_regions(source, monkeypatch):
    folder, state = prepared(source, monkeypatch)
    save_regions(folder / 'world', [])
    evidence = regions.compare(folder / 'before', folder / 'world')
    regions.validate(evidence)
    assert evidence['status'] == 'recorded' and evidence['unpaired'] == ['phys_0000', 'phys_0001']
    save_regions(folder / 'before', [(None, [0, 1])])
    evidence = regions.compare(folder / 'before', folder / 'world'); regions.validate(evidence)
    assert evidence['before']['phys_0000']['subject']['name'] is None
    monkeypatch.setattr(regions, 'MAX_CELLS', 1)
    assert regions.inventory(folder / 'before') == (None, None)


def test_corrupt_compressed_raster_is_unavailable(source, monkeypatch):
    import struct
    import zipfile
    folder, _state = prepared(source, monkeypatch)
    path = folder / 'before' / 'world_data.npz'
    raw = bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as archive:
        member = archive.getinfo('physiographic_region.npy')
    name_size, extra_size = struct.unpack_from('<HH', raw, member.header_offset + 26)
    start = member.header_offset + 30 + name_size + extra_size
    raw[start:start + 4] = b'\xff\xff\xff\xff'
    path.write_bytes(raw)
    assert regions.inventory(folder / 'before') == (None, None)
    evidence = regions.compare(folder / 'before', folder / 'world')
    regions.validate(evidence)
    assert evidence['status'] == 'unavailable' and evidence['unpaired'] == []


def test_region_history_retention_backup_adoption_and_restore(source, monkeypatch, tmp_path):
    import shutil
    import zipfile
    from world import rebuild_place_history as history
    from world.project_backup import export_project_backup
    folder, state = prepared(source, monkeypatch)
    original = _bytes(source)
    drafts.act(source, state['id'], 'adopt')
    state = drafts._read(folder)
    probe = tmp_path / 'backup-probe'; shutil.copytree(source, probe)
    monkeypatch.setattr(history, 'MAX_EVENTS', 2)
    for value in ('b', 'c'):
        extra = copy.deepcopy(state); extra['id'] = value * 32
        history.capture(probe, extra)
    ledger = read_history(probe)
    assert len(ledger['events']) == 2 and ledger['discarded_events'] == 1
    assert all(event['geography']['natural_regions']['unpaired'] == ['phys_0000'] for event in ledger['events'])
    saved = (probe / FILE).read_bytes()
    with zipfile.ZipFile(export_project_backup(str(probe))) as archive:
        assert archive.read('project/' + FILE) == saved
    monkeypatch.setattr(history, 'MAX_BYTES', 100)
    extra['id'] = 'd' * 32
    with pytest.raises(ValueError, match='size bound'): history.capture(probe, extra)
    assert (probe / FILE).read_bytes() == saved
    drafts.act(source, state['id'], 'restore-original')
    assert not (source / FILE).exists()
    assert (source / 'codex/novels/Book/Arrival.md').read_bytes() == original['codex/novels/Book/Arrival.md']

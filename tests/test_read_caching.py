"""Repeated reads save work without hiding edits or sharing mutable state."""
from collections import Counter
import json
import os
from pathlib import Path

import numpy as np
import pytest

from test_gazetteer import build_world
from test_historical_state import event, saved_run
from test_pdf_atlas import _world as atlas_world
from world import atlas_freshness, environment_maps, historical_cache, history_ground
from world.historical_state import HistoricalState, STATE_DIR
from world.living_history import apply_to_chronicle
from world.manuscript import create_book, create_chapter, update_manuscript
from world.manuscript.journeys import TIMELINES, book_predecessor
from world.manuscript.links import continuity_report
from world.pdf_atlas import export_pdf_atlas, plate_sequence
from world.read_cache import ReadCache


@pytest.fixture
def world(tmp_path):
    return build_world(tmp_path)


def rewrite(path, change):
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def test_cache_copies_inputs_and_outputs_and_obeys_memory_limit():
    cache = ReadCache(20_000, max_entries=2)
    value = {'array': np.arange(100), 'rows': [{'name': 'Saved'}]}
    cache.put('first', value)
    value['array'][0] = 999
    value['rows'][0]['name'] = 'Changed'
    first = cache.get('first')
    assert first['array'][0] == 0 and first['rows'][0]['name'] == 'Saved'
    first['rows'].clear()
    assert cache.get('first')['rows'] == [{'name': 'Saved'}]
    cache.put('second', value)
    cache.get('first')
    cache.put('third', value)
    assert cache.get('second') is None and cache.get('first') is not None
    cache.put('oversized', np.zeros(100_000))
    assert cache.get('oversized') is None and cache.bytes <= cache.max_bytes
    cache.put('first', np.zeros(100_000))
    assert cache.get('first') is None
    cache.clear()
    assert cache.bytes == 0 and cache.get('first') is None


def test_byte_budget_evicts_without_exceeding_entry_limit():
    cache = ReadCache(5_000, max_entries=50)
    for key in range(8):
        cache.put(key, np.zeros(200))
    assert cache.bytes <= 5_000 and cache.get(0) is None
    assert cache.get(7) is not None


@pytest.mark.parametrize('rows', [[], [
    {'id': -5, 'terminal_kind': 'closed_sink'},
    {'id': 10**12, 'terminal_kind': 'closed_lake'},
    {'id': 2, 'terminal_kind': 'ocean'},
    {'id': 2, 'terminal_kind': 'closed_sink'},
    {'id': 2, 'terminal_kind': 'unknown'},
    {'id': 10**40, 'terminal_kind': 'ocean'},
]])
def test_vectorized_basins_match_loop_for_sparse_unknown_and_duplicate_ids(tmp_path, rows):
    basin = np.array([[-5, 2, 10**12, 99], [2, 99, -5, 10**12]], dtype=np.int64)
    land = np.array([[True, True, True, True], [False, True, False, True]])
    fields = {'land': land, 'elevation': np.zeros(land.shape), 'drainage_basin_id': basin}
    (tmp_path / 'hydrology_graph.json').write_text(json.dumps({'drainage_basins': rows}))
    expected = np.where(land, 3, 0).astype(np.int16)
    for row in rows:
        if row['terminal_kind'] in {'ocean', 'closed_lake', 'closed_sink'}:
            expected[land & (basin == row['id'])] = 1 if row['terminal_kind'] == 'ocean' else 2
    actual = environment_maps.calculate('endorheic_basins', fields, str(tmp_path))['endorheic_basins_class']
    np.testing.assert_array_equal(actual, expected)
    assert actual.dtype == expected.dtype


def test_fingerprint_reads_only_required_arrays_and_reuses_unchanged_inputs(world, monkeypatch):
    expected = history_ground.fingerprint(history_ground.read_world(str(world)))
    accessed = []
    with np.load(world / 'world_data.npz') as archive:
        archive_type = type(archive)
    original = archive_type.__getitem__
    def read(archive, key):
        accessed.append(key)
        return original(archive, key)
    monkeypatch.setattr(archive_type, '__getitem__', read)
    with np.load(world / 'world_data.npz') as archive:
        present = set(archive.files)
    # The proof reads every field a history run consumes, food beyond the fields included, once.
    required = [key for key in history_ground.HISTORY_FIELDS if key in present]
    assert {'land', 'realm', 'suitability'} <= set(required)
    # An unchanged archive's history fields are kept in memory once read
    # (history_ground._FIELDS, keyed by its stamp); clear them to measure.
    history_ground._FIELDS.clear()
    history_ground._saved_fingerprint.cache_clear()
    assert history_ground.saved_fingerprint(str(world)) == expected
    # Route ownership re-reads the realm map; nothing outside the list but
    # the winds, which this legacy fixture's lore overlay (it predates
    # transport_source.json) reads to place its wrecks along the sea lanes.
    assert set(accessed) - {'wind_u', 'wind_v'} == set(required)
    accessed.clear()
    assert history_ground.saved_fingerprint(str(world)) == expected
    rewrite(world / 'world_summary.json', lambda row: row.update(atlas_render={'deferred': []}))
    assert history_ground.saved_fingerprint(str(world)) == expected and not accessed
    history_ground._FIELDS.clear()
    rewrite(world / 'world_summary.json', lambda row: row['names']['cities'].update(C1='Another name'))
    assert history_ground.saved_fingerprint(str(world)) != expected
    # This fixture predates transport_source.json, so its routes come from the
    # lore overlay, which a rename rebuilds; modern worlds read the compact source.
    assert not (world / 'transport_source.json').exists()
    assert set(required) <= set(accessed)


def test_dated_state_hit_is_private_and_authored_event_invalidates_it(world, monkeypatch):
    event(world, 'rename', 15, target='cities:C1', name='Old Harbour')
    loads = []
    original = HistoricalState._load
    def load(state):
        loads.append(state.year)
        return original(state)
    monkeypatch.setattr(HistoricalState, '_load', load)
    historical_cache.STATES.clear()
    first = historical_cache.state_at(str(world), 20)
    assert first.place('C1')['name'] == 'Old Harbour'
    first.places['C1']['name'] = 'Private edit'
    assert historical_cache.state_at(str(world), 20).place('C1')['name'] == 'Old Harbour'
    assert loads == [20]
    event(world, 'rename', 18, target='cities:C1', name='Later Harbour')
    assert historical_cache.state_at(str(world), 20).place('C1')['name'] == 'Later Harbour'
    assert loads == [20, 20]


def test_accepted_snapshot_damage_invalidates_warm_state_with_preserved_mtime(world):
    saved_run(world)
    key = apply_to_chronicle(str(world))['state_key']
    historical_cache.STATES.clear()
    assert historical_cache.state_at(str(world), 60).metadata['status'] == 'known'
    path = world / STATE_DIR / f'{key}.json'
    info = path.stat()
    source = path.read_text()
    assert 'New Town' in source
    replacement = path.with_suffix('.new')
    replacement.write_text(source.replace('New Town', 'Bad Town'))
    os.utime(replacement, ns=(info.st_atime_ns, info.st_mtime_ns))
    os.replace(replacement, path)
    result = historical_cache.state_at(str(world), 60)
    assert result.metadata['status'] == 'unavailable' and 'damaged' in result.metadata['note']


def test_travel_captures_dated_state_once_and_reuses_it_for_endpoints(world, monkeypatch):
    from world.travel import solve_travel_route
    saved_run(world)
    apply_to_chronicle(str(world))
    loads = []
    original = HistoricalState._load
    def load(state):
        loads.append(state.year)
        return original(state)
    monkeypatch.setattr(HistoricalState, '_load', load)
    historical_cache.STATES.clear()
    first = solve_travel_route(str(world), 'C1', 's1', year=60)
    second = solve_travel_route(str(world), 'C1', 's1', year=60)
    assert loads == [60] and first == second


def test_snapshot_verification_is_reused_but_parsed_values_are_private(world, monkeypatch):
    saved_run(world)
    key = apply_to_chronicle(str(world))['state_key']
    path = world / STATE_DIR / f'{key}.json'
    historical_cache.VERIFIED.clear()
    hashes = []
    original = historical_cache.digest
    def digest(value, **options):
        hashes.append(True)
        return original(value, **options)
    monkeypatch.setattr(historical_cache, 'digest', digest)
    first = historical_cache.accepted_snapshot(path, key)
    first.clear()
    assert historical_cache.accepted_snapshot(path, key) and hashes == [True]


@pytest.fixture
def manuscript(world):
    create_book(str(world), 'Journey')
    for title in ('Departure', 'Arrival'):
        create_chapter(str(world), 'Journey', title, markdown=f'{title} prose.\n')
        update_manuscript(str(world), {'action': 'set_scene', 'book': 'Journey', 'chapter': title,
                                     'scene': 'open', 'details': {'pov': 'Mara', 'day': 10}})
    return world


def test_predecessor_reuses_book_reads_and_keeps_provisional_details_private(manuscript, monkeypatch):
    from world.manuscript import storage
    reads = []
    original = storage._read_text
    def read(path):
        reads.append(path)
        return original(path)
    monkeypatch.setattr(storage, '_read_text', read)
    TIMELINES.clear()
    current, previous = book_predecessor(str(manuscript), 'Journey', 'Arrival', 'open')
    assert previous['chapter'] == 'Departure'
    reads.clear()
    current, previous = book_predecessor(str(manuscript), 'Journey', 'Arrival', 'open', {'pov': 'Someone else'})
    assert current['pov'] == 'Someone else' and previous is None and not reads
    assert book_predecessor(str(manuscript), 'Journey', 'Arrival', 'open')[0]['pov'] == 'Mara'
    assert not reads
    update_manuscript(str(manuscript), {'action': 'set_scene', 'book': 'Journey', 'chapter': 'Departure',
                                      'scene': 'open', 'details': {'pov': 'Someone else'}})
    assert book_predecessor(str(manuscript), 'Journey', 'Arrival', 'open')[1] is None
    assert reads


def test_external_chapter_edit_invalidates_book_timeline(manuscript):
    book_predecessor(str(manuscript), 'Journey', 'Arrival', 'open')
    folder = manuscript / 'codex' / 'novels' / 'Journey'
    path = folder / 'Arrival.md'
    path.write_text(path.read_text() + '\n<!-- atlas:scene id=external -->\nAn added scene.\n')
    current, _ = book_predecessor(str(manuscript), 'Journey', 'Arrival', 'external')
    assert current['id'] == 'external' and current['words'] == 3


def test_continuity_parses_each_chapter_once_after_manifest_measurement(manuscript, monkeypatch):
    from world.manuscript import scenes
    continuity_report(str(manuscript), 'Journey')
    splits = []
    original = scenes.split_scenes
    def split(text):
        splits.append(text)
        return original(text)
    monkeypatch.setattr(scenes, 'split_scenes', split)
    report = continuity_report(str(manuscript), 'Journey')
    assert len(report['chapters']) == 2
    assert Counter(splits) == Counter({'Departure prose.\n': 1, 'Arrival prose.\n': 1})


def test_pdf_binding_hashes_unchanged_sources_once_through_publication(tmp_path, monkeypatch):
    root = atlas_world(tmp_path)
    hashes = []
    original = atlas_freshness.binding_fingerprint
    def fingerprint(world, plates):
        hashes.append(True)
        return original(world, plates)
    monkeypatch.setattr(atlas_freshness, 'binding_fingerprint', fingerprint)
    result = export_pdf_atlas(root)
    assert Path(result['path']).read_bytes().startswith(b'%PDF') and hashes == [True]


def test_binding_proof_ignores_bookkeeping_but_detects_replaced_plate(tmp_path):
    root = atlas_world(tmp_path)
    plates = plate_sequence(root)
    proof = atlas_freshness.BindingProof(root, plates)
    rewrite(Path(root) / 'world.json', lambda row: row.update(updated_at='later'))
    assert proof.check(plate_sequence(root))
    path = Path(plates[0]['path'])
    info = path.stat()
    replacement = path.with_suffix('.new')
    replacement.write_bytes(b'different plate')
    os.utime(replacement, ns=(info.st_atime_ns, info.st_mtime_ns))
    os.replace(replacement, path)
    assert not proof.check(plate_sequence(root))


def test_dated_cache_aliases_share_reads_and_retarget_without_stale_places(world, tmp_path, monkeypatch):
    import shutil
    event(world, 'rename', 15, target='cities:C1', name='First Harbour')
    other = tmp_path / 'another-world'
    shutil.copytree(world, other)
    event(other, 'rename', 15, target='cities:C1', name='Other Harbour')
    alias = tmp_path / 'linked-world'
    try:
        alias.symlink_to(world, target_is_directory=True)
    except OSError as error:
        pytest.skip(f'Test host cannot create directory symlinks: {error}')
    loads = []
    original = HistoricalState._load
    def load(state):
        loads.append(state.year)
        return original(state)
    monkeypatch.setattr(HistoricalState, '_load', load)
    historical_cache.STATES.clear()
    assert historical_cache.state_at(str(world), 20).place('C1')['name'] == 'First Harbour'
    aliased = historical_cache.state_at(str(alias), 20)
    assert aliased.place('C1')['name'] == 'First Harbour' and loads == [20]
    aliased.places['C1']['name'] = 'Private edit'
    assert historical_cache.state_at(str(world), 20).place('C1')['name'] == 'First Harbour'
    alias.unlink(); alias.symlink_to(other, target_is_directory=True)
    assert historical_cache.state_at(str(alias), 20).place('C1')['name'] == 'Other Harbour'
    assert loads == [20, 20]

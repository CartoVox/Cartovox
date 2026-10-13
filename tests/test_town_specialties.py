"""Per-settlement authored narrative stays separate from economic evidence."""
import copy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from world import markets
from world.lore_override import (apply_lore_overrides, get_lore_overrides,
                                 reapply_to_world, save_lore_overrides)
from tests.test_markets import marketed

ENTRY = {'name': 'Clockwork birds', 'description': 'A story told at the autumn fair.'}


def test_author_specialty_does_not_change_any_generated_economic_row_and_survives_membership_change():
    summary, base = marketed()
    names = summary['names']
    baseline = apply_lore_overrides(base, {}, names=copy.deepcopy(names))
    edits = {'markets': {'town_specialties': {'t1': ENTRY, 'C1': ENTRY, 't99': ENTRY}}}
    original = copy.deepcopy(edits)
    authored = apply_lore_overrides(base, edits, names=copy.deepcopy(names))
    assert edits == original
    assert authored['markets'] == baseline['markets']
    assert authored['trade'] == baseline['trade']
    assert markets.specialty_of(authored, 't99')['name'] == ENTRY['name']  # no market
    assert markets.specialty_of(authored, 't1')['field_status']['name'] == 'author'
    assert 'does not establish' in markets.specialty_of(authored, 't1')['provenance']['limits']
    # Fresh market membership and labels can change, stable identity does not.
    rebuilt = copy.deepcopy(base)
    for row in rebuilt['markets']:
        row['towns'] = [key for key in row['towns'] if key != 't1']
    renamed = copy.deepcopy(names)
    renamed['cities']['t1'] = 'New Town Name'
    fresh = apply_lore_overrides(rebuilt, edits, names=renamed)
    assert fresh['town_specialties']['t1']['settlement_name'] == 'New Town Name'
    assert fresh['town_specialties']['t1']['name'] == ENTRY['name']
    assert apply_lore_overrides(authored, edits, names=copy.deepcopy(names)) == authored
    restored = apply_lore_overrides(authored, {}, names=copy.deepcopy(names))
    assert 'town_specialties' not in restored
    assert restored['markets'] == baseline['markets']
    assert restored['trade'] == baseline['trade']


@pytest.mark.parametrize('specialties', [None, [], {'Town name': ENTRY}, {'t0': ENTRY},
    {'t1': {'name': ' '}}, {'t1': {'name': 'x' * 201}}, {'t1': {'name': 4}},
    {'t1': {'name': 'X', 'description': []}}, {'t1': {'name': 'X', 'description': 'x' * 2001}},
    {'t1': {'name': 'X', 'good': 'gold'}}, {'t1': {'name': 'X\x00'}}, {'t999': ENTRY}])
def test_invalid_author_input_is_rejected_before_saved_bytes_change(tmp_path, specialties):
    (tmp_path / 'world_summary.json').write_text(json.dumps({'names': {'cities': {'t1': 'Town'}}}))
    save_lore_overrides(str(tmp_path), {'markets': {'town_specialties': {'t1': ENTRY}}, 'notes': {'kept': 'private'}})
    before = (tmp_path / 'lore_overrides.json').read_bytes()
    with pytest.raises(ValueError):
        save_lore_overrides(str(tmp_path), {'markets': {'town_specialties': specialties}})
    assert (tmp_path / 'lore_overrides.json').read_bytes() == before


def test_old_saves_read_without_migration_and_retired_author_ids_remain(tmp_path):
    path = tmp_path / 'lore_overrides.json'
    path.write_text('{"markets":{"edits":{}},"notes":{"kept":"private"}}\n')
    before = path.read_bytes()
    assert 'town_specialties' not in get_lore_overrides(str(tmp_path))['markets']
    assert path.read_bytes() == before
    save_lore_overrides(str(tmp_path), {'markets': {'town_specialties': {'t1': ENTRY}}})
    (tmp_path / 'world_summary.json').write_text(json.dumps({'names': {'cities': {'C1': 'Capital'}}}))
    value = get_lore_overrides(str(tmp_path))
    save_lore_overrides(str(tmp_path), value)
    assert get_lore_overrides(str(tmp_path))['markets']['town_specialties']['t1'] == ENTRY


def test_saved_reapply_reload_rename_restore_and_exports_keep_source_bytes(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    world = build_professionalization_world(tmp_path)
    path = world / 'world_summary.json'
    summary = json.loads(path.read_text())
    summary['towns'] = [{'row': 7, 'col': 6, 'lat': 33.75, 'lon': -131.25,
                         'suitability': .6, 'kind': 'steppe margin / pastoral', 'biome': 'Temperate grassland'}]
    summary['names']['cities']['t1'] = 'Northwick'
    path.write_text(json.dumps(summary))
    reapply_to_world(str(world))
    baseline = json.loads((world / 'world_lore.json').read_text())
    before_override = (world / 'lore_overrides.json').read_bytes() if (world / 'lore_overrides.json').exists() else b''
    immutable_files = ['world_data.npz', 'world_config.json', 'world_lore.generated.json', 'world_names.generated.json']
    source_bytes = {name: (world / name).read_bytes() for name in immutable_files if (world / name).exists()}
    overrides = {'markets': {'town_specialties': {'t1': ENTRY}}, 'notes': {'kept': 'A private note'}}
    save_lore_overrides(str(world), overrides)
    author_override = (world / 'lore_overrides.json').read_bytes()
    reapply_to_world(str(world))
    saved = get_lore_overrides(str(world))
    assert saved['markets']['town_specialties']['t1'] == ENTRY
    applied = json.loads((world / 'world_lore.json').read_text())
    assert applied['markets'] == baseline['markets']
    assert applied['trade'] == baseline['trade']
    page = build_gazetteer_entry(str(world), 'cities:t1')
    facts = next(part for part in page['sections'] if part['id'] == 'market')['facts']
    assert next(row for row in facts if row['label'] == 'Author specialty')['status'] == 'authored'
    codex = (world / 'codex/_generated/Trade_and_Economy.md').read_text()
    assert 'Authored town specialties' in codex and ENTRY['name'] in codex
    saved.setdefault('renames', {}).setdefault('cities', {})['t1'] = 'New Northwick'
    save_lore_overrides(str(world), saved)
    reapply_to_world(str(world))
    renamed = json.loads((world / 'world_lore.json').read_text())
    assert renamed['town_specialties']['t1']['name'] == ENTRY['name']
    assert renamed['town_specialties']['t1']['settlement_name'] == 'New Northwick'
    saved['markets'].pop('town_specialties')
    save_lore_overrides(str(world), saved)
    reapply_to_world(str(world))
    restored = json.loads((world / 'world_lore.json').read_text())
    assert 'town_specialties' not in restored and saved['notes']['kept'] == 'A private note'
    assert {name: (world / name).read_bytes() for name in source_bytes} == source_bytes
    evidence = os.environ.get('TOWN_SPECIALTY_EVIDENCE')
    if evidence:
        target = Path(evidence)
        target.mkdir(parents=True, exist_ok=True)
        (target / 'saved-input-before.json').write_bytes(before_override or b'{}')
        (target / 'saved-input-authored.json').write_bytes(author_override)
        (target / 'saved-input-restored.json').write_bytes((world / 'lore_overrides.json').read_bytes())
        (target / 'saved-results.json').write_text(json.dumps({
            'source_files_unchanged': {name: hashlib.sha256(value).hexdigest() for name, value in source_bytes.items()},
            'before': {'market_ids': [row['id'] for row in baseline['markets']], 'town_specialties': baseline.get('town_specialties')},
            'authored': applied['town_specialties'], 'renamed': renamed['town_specialties'],
            'restored': restored.get('town_specialties'), 'market_rows_unchanged_on_specialty_save': applied['markets'] == baseline['markets'],
            'trade_unchanged_on_specialty_save': applied['trade'] == baseline['trade'],
            'scope': 'isolated saved professionalization fixture; real save, reapply, name edit, codex and dossier'}, indent=2))


def test_no_market_dossier_shows_author_narrative_without_economic_claims():
    from world.gazetteer import _market_section
    lore = {'markets': []}
    markets.apply(lore, {'town_specialties': {'t1': ENTRY}}, {'cities': {'t1': 'Town'}})
    part = _market_section(SimpleNamespace(lore=lore, names={'cities': {'t1': 'Town'}}), 't1')
    assert len(part['facts']) == 1
    assert part['facts'][0]['label'] == 'Author specialty'
    assert part['facts'][0]['status'] == 'authored'


def test_rebuild_carry_swaps_ids_releases_missing_town_and_cancel_restores_author_bytes(tmp_path):
    from tests.test_name_continuity import _sites
    from world.name_continuity import carry_author_data, write_released
    from world.name_reconciliation import released_entries
    from world.precommit_hold import PreCommitHold
    one = {'name': 'One specialty', 'description': 'Only the first town.'}
    two = {'name': 'Two specialty', 'description': 'Only the second town.'}
    lost = {'name': 'Vanished specialty', 'description': 'Keep this prose in review.'}
    authored = {'markets': {'edits': {'market_C1': {'notes': 'Market note'}}, 'town_specialties': {'t1': one, 't2': two, 't3': lost}},
                'notes': {'private': 'Kept'}}
    path = tmp_path / 'lore_overrides.json'
    path.write_text(json.dumps(authored))
    before_bytes = path.read_bytes()
    old = _sites(cities=['C1', 't1', 't2', 't3'])
    hold = PreCommitHold(str(tmp_path))
    # IDs are recycled: t1 now refers to old t2 and t2 to old t1. Old t3 is gone.
    pairs = {'cities': {'C1': 'C1', 't1': 't2', 't2': 't1'}}
    report = carry_author_data(str(tmp_path), pairs, old, hold=hold)
    moved = json.loads(path.read_text())
    assert moved['markets']['town_specialties'] == {'t1': two, 't2': one}
    assert moved['markets']['edits'] == authored['markets']['edits']
    assert moved['notes'] == authored['notes']
    assert report['released_entries'][0]['entry'] == lost
    assert report['released_entries'][0]['feature_id'] == 't3'
    assert report['released_entries'][0]['section'] == 'markets.town_specialties'
    write_released(str(tmp_path), report, {'cities': {'t1': 'New One', 't2': 'New Two'}})
    assert released_entries(str(tmp_path))[0]['entry'] == lost
    assert released_entries(str(tmp_path))[0]['held_by'] is None
    # Giving the released prose explicitly to a new town is recognized in review.
    moved['markets']['town_specialties']['t4'] = lost
    path.write_text(json.dumps(moved))
    assert released_entries(str(tmp_path))[0]['held_by'] == 't4'
    # The rebuild's rollback cannot overwrite a later author edit.
    assert 'lore_overrides.json' not in hold.restore()
    assert json.loads(path.read_text())['markets']['town_specialties']['t4'] == lost
    path.write_bytes(before_bytes)
    hold = PreCommitHold(str(tmp_path))
    carry_author_data(str(tmp_path), pairs, old, hold=hold)
    assert 'lore_overrides.json' in hold.restore()
    assert path.read_bytes() == before_bytes
    # No identity movement is a read-only carry, byte-for-byte.
    report = carry_author_data(str(tmp_path), {'cities': {key:key for key in ('C1','t1','t2','t3')}}, old)
    assert not report['moved'] and not report['released_entries']
    assert path.read_bytes() == before_bytes


def test_released_specialty_browser_restore_keeps_nested_map_and_existing_author_choice():
    from tests.test_codex_content_module import _run, NODE
    if not NODE:
        pytest.skip('node is required')
    result = _run('''
      const old = {name:'Old canon', description:'Existing author words'};
      const entry = {name:'Released canon', description:'Full released prose'};
      const original = {notes:{private:'Kept'}, markets:{edits:{market_C1:{notes:'Market canon'}}, town_specialties:{t1:old,t2:{name:'Other',description:''}}}};
      const state = {activeWorldId:'w', activeWorldData:{summary:{names:{cities:{t1:'Town'}}}, released_entries:[
        {index:0, section:'markets.town_specialties', bucket:'cities', released_from:'t7', entry, held_by:null}]}};
      const writes = [], confirmations = []; let allow = false;
      const controller = content.create({document:{}, state, requestTextInput: async()=> 'Town',
        requestConfirmation: async options => { confirmations.push(options.title); return allow; },
        fetch: async (url, options) => {
          if(options) writes.push(JSON.parse(options.body));
          return {ok:true,json:async()=>({overrides:original})};
        }});
      return (async()=> {await controller.restoreReleasedEntry('0'); const denied = writes.length;
        allow=true; await controller.restoreReleasedEntry('0');
        return {denied, writes, original, confirmations};})();
    ''')
    assert result['denied'] == 0
    assert len(result['writes']) == 1
    updated = result['writes'][0]['overrides']
    assert updated['markets']['town_specialties']['t1'] == {'name': 'Released canon', 'description': 'Full released prose'}
    assert updated['markets']['town_specialties']['t2'] == result['original']['markets']['town_specialties']['t2']
    assert updated['markets']['edits'] == result['original']['markets']['edits']
    assert updated['notes'] == result['original']['notes']
    assert 'markets.town_specialties' not in updated
    assert result['original']['markets']['town_specialties']['t1']['name'] == 'Old canon'
    assert result['confirmations'] == ['Replace this town specialty?'] * 2

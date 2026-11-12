"""Lore sets and Add several (world/lore_starters.py): first Compendium pages
seeded from the world, previewed and chosen, never over the author's own."""
import json

import pytest

from studio_routes.world_actions import post_lore_import
from world import lore_import, lore_scope, lore_starters as starters
from world.manuscript.characters import create_character, list_characters


@pytest.fixture
def world(tmp_path):
    root = tmp_path / 'world'
    (root / 'codex').mkdir(parents=True)
    (root / 'world_lore.json').write_text(json.dumps({
        'world_name': 'Testland',
        'realms': [{'id': 'realm_1', 'name': 'Realm One', 'capital': 'Ashford', 'culture_name': 'The Ash',
                    'government_type': 'Kingdom'},
                   {'id': 'realm_2', 'name': 'Realm Two', 'capital': 'Brightwater'}],
        'realm_settlements': {'realm_1': [{'id': 'C1', 'name': 'Ashford'}, {'id': 't1', 'name': 'Elmstead'}],
                              'realm_2': [{'id': 'C2', 'name': 'Brightwater'}]},
        'diplomacy': {'stances': [{'id': 'rivalry', 'label': 'Rivals'}],
                      'pairs': [{'a': 'realm_1', 'b': 'realm_2', 'stance': 'rivalry'}]},
        'timeline': [{'era': 'I. Before the hearths', 'summary': 'The plates and the rain.',
                      'events': [{'year': 'Deep time', 'event': 'The continents take shape.'}]},
                     {'era': 'II. The present', 'events': [{'year': 'Present', 'event': '[[Realm One]] holds [[Ashford]].'}]}],
        'author_questions': [{'question': 'Who shares the water of Ashford?', 'realm_name': 'Realm One'}],
        'story_hooks': [{'title': 'The claim on Ashford', 'synopsis': '[[Ashford]] is contested.'}],
        'places_of_power': [{'name': 'The Weeping Stone', 'kind': 'standing stone',
                             'supernatural_phenomenon': 'it weeps at midwinter'}],
    }))
    return str(root)


def keys(plan):
    return [row['key'] for row in plan['items']]


def test_a_writers_bible_is_seeded_from_the_worlds_realms_towns_and_eras(world):
    plan = starters.plan_set(world, 'writers_bible')
    assert keys(plan) == ['contents', 'character:protagonist', 'character:rival', 'character:mentor',
                          'era:0', 'era:1', 'themes']
    protagonist = plan['items'][1]
    assert protagonist['fields'] == {'home': 'Ashford', 'realm': 'Realm One', 'culture': 'The Ash',
                                     'role': 'Protagonist'}
    assert '[[Ashford]]' in protagonist['summary'] and '[[Realm One]]' in protagonist['summary']
    assert plan['items'][2]['fields']['home'] == 'Brightwater'
    assert plan['items'][3]['fields']['home'] == 'Elmstead'
    assert '[[Realm One]] holds [[Ashford]].' in plan['items'][5]['markdown']
    assert 'Who shares the water of Ashford? ([[Realm One]])' in plan['items'][6]['markdown']
    assert not any(row['exists'] for row in plan['items'])


def test_only_the_ticked_pages_are_made_and_the_contents_links_them(world):
    plan = starters.plan_set(world, 'writers_bible')
    chosen = ['contents', 'character:protagonist', 'era:1']
    result = starters.make_set(world, 'writers_bible', plan['token'], chosen)
    assert result['made'] == 3 and len(result['characters']) == 1
    character, = list_characters(world)
    assert character['fields']['home'] == 'Ashford' and character['fields']['role'] == 'Protagonist'
    rows = {row['title']: row for row in lore_scope.catalog(world, text=True)['entries']}
    assert set(rows) == {"Writer's bible", 'II. The present'}
    assert rows['II. The present']['category'] == 'era' and rows['II. The present']['scope']['kind'] == 'world'
    contents = rows["Writer's bible"]['text']
    assert f"[[{character['name']}]]" in contents and '[[II. The present]]' in contents
    assert '[[I. Before the hearths]]' not in contents and '[[Themes of Testland]]' not in contents
    # Made pages are shown as already there, and are never made again.
    again = starters.plan_set(world, 'writers_bible')
    assert {row['key'] for row in again['items'] if row['exists']} == {'contents', 'character:protagonist', 'era:1'}
    with pytest.raises(ValueError, match='not already there'):
        starters.make_set(world, 'writers_bible', again['token'], ['contents', 'era:1'])


def test_a_gm_world_book_files_each_faction_under_its_realm(world, monkeypatch):
    # The gazetteer has the first realm only: the second's faction is left unfiled.
    monkeypatch.setattr(lore_scope, '_entries_by_id',
                        lambda _dir: {'realms:C1': {'id': 'realms:C1', 'name': 'Realm One', 'kind': 'realms'}})
    plan = starters.plan_set(world, 'gm_world_book')
    assert keys(plan) == ['contents', 'faction:realm_1', 'faction:realm_2', 'rumours', 'secrets']
    court = plan['items'][1]
    assert court['title'] == 'The court at Ashford'
    assert 'Rivals: [[Realm Two]]' in court['markdown']
    assert court['scope'] == {'entries': [{'id': 'realms:C1', 'name': 'Realm One'}]}
    assert 'Folk speak of [[The Weeping Stone]]: it weeps at midwinter.' in plan['items'][3]['markdown']
    starters.make_set(world, 'gm_world_book', plan['token'], keys(plan))
    rows = {row['title']: row for row in lore_scope.catalog(world)['entries']}
    assert rows['The court at Ashford']['category'] == 'faction'
    assert [entry['id'] for entry in rows['The court at Ashford']['saved_scope']['entries']] == ['realms:C1']
    assert rows['The court at Brightwater']['saved_scope'] is None
    batch, = lore_import.list_batches(world)['batches']
    assert batch['title'] == "GM's world book.md" and batch['count'] == 5


def test_an_authors_own_page_is_never_overwritten(world):
    create_character(world, 'Mara', {'role': 'Smith'}, 'My own words.')
    plan = starters.plan_several(world, 'Mara\nTobin\n\n- Mara\n', 'character')
    assert [(row['title'], row['exists']) for row in plan['items']] == [('Mara', True), ('Tobin', False)]
    result = starters.make_several(world, 'Mara\nTobin\n\n- Mara\n', 'character', plan['token'],
                                   ['name:0', 'name:1'])
    assert result['characters'] == ['Tobin']
    mara = next(row for row in list_characters(world) if row['name'] == 'Mara')
    assert mara['fields']['role'] == 'Smith'


def test_add_several_places_become_place_records_in_one_batch(world):
    plan = starters.plan_several(world, 'Grey Tower\nRed Mill', 'place')
    result = starters.make_several(world, 'Grey Tower\nRed Mill', 'place', plan['token'], ['name:1'])
    assert result['made'] == 1 and result['batch']
    rows = lore_scope.catalog(world)['entries']
    assert [(row['title'], row['category']) for row in rows] == [('Red Mill', 'place')]
    with pytest.raises(ValueError):
        starters.plan_several(world, '\n\n', 'place')
    with pytest.raises(ValueError):
        starters.plan_several(world, 'A', 'spaceship')


def test_a_preview_older_than_the_vault_is_refused_with_409(world):
    plan = starters.plan_set(world, 'gm_world_book')
    create_character(world, 'Secrets', {}, '')
    with pytest.raises(lore_import.Conflict):
        starters.make_set(world, 'gm_world_book', plan['token'], keys(plan))
    answer = post_lore_import('w', world, {'action': 'set-make', 'set': 'gm_world_book', 'token': plan['token'],
                                           'selected': keys(plan)}, {})
    assert answer.status == 409 and 'changed' in answer.body['error']
    assert answer.body['i18n']['error']['key'].startswith('The world or its lore changed')
    assert lore_import.list_batches(world)['batches'] == []
    fresh = post_lore_import('w', world, {'action': 'set-preview', 'set': 'gm_world_book'}, {})
    assert fresh.status == 200 and [row['exists'] for row in fresh.body['items']][-1] is True


def test_the_bibles_characters_take_a_form_and_pronouns_once_the_world_gives_them(world):
    from pathlib import Path
    from world.given_forms import PRONOUNS, cast_forms, set_cast
    (Path(world) / 'world_summary.json').write_text(json.dumps({'seed': 7, 'names': {
        'languages': {'C1': 'vahlen', 'C2': 'motu'}, 'tongues': {'vahlen': {}, 'motu': {}}}}))
    characters = lambda: [row for row in starters.plan_set(world, 'writers_bible')['items']
                          if row['kind'] == 'character']
    before = characters()
    assert all('pronouns' not in row['fields'] for row in before)
    set_cast(world, True)
    after = characters()
    for index, row in enumerate(after):
        assert row['fields']['pronouns'] == PRONOUNS[cast_forms(f'writers-bible-{index}', 1)[0]]
    assert [row['title'] for row in after] != [row['title'] for row in before]

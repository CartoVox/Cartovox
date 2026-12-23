"""Event connections retain exact history references without altering world data."""
import pytest

from test_gazetteer import build_world
from test_scene_handoff import command, files
from world.chronicle_connections import event_connections, find_event
from world.gazetteer import build_gazetteer_index
from world.historical_maps import load_historical_map, update_historical_map
from world.manuscript import create_book, create_chapter, read_chapter, update_manuscript
from world.manuscript.base import ManuscriptNotFound


@pytest.fixture
def world(tmp_path):
    root = build_world(tmp_path)
    create_book(str(root), 'Journey')
    create_chapter(str(root), 'Journey', 'One', markdown='The original prose stays.\n')
    update_historical_map(str(root), {'action': 'add_era', 'era': {'title': 'Founding', 'start_year': 1}})
    era = load_historical_map(str(root))['eras'][0]['id']
    update_historical_map(str(root), {'action': 'save_event', 'era_id': era, 'event': {
        'id': 'event_charter', 'title': 'The charter', 'year': 20, 'day_of_year': 3,
        'participants': ['Highport'], 'geometry': {'type': 'point', 'coordinates': [10, 10]}}})
    return root


def test_connections_read_only_use_recorded_names_and_do_not_mutate_the_gazetteer(world):
    cached = build_gazetteer_index(str(world))
    before = files(world)
    result = event_connections(str(world), 'event_charter')
    assert result['year'] == 20 and result['branch']['id'] == 'canon'
    assert next(row for row in result['places'] if row['id'] == 'cities:C1')['relation'] == 'Named in this event'
    assert all('relation' not in row for row in cached['entries'])
    assert files(world) == before


def test_saved_scene_keeps_event_branch_when_its_setting_changes_and_unlinks_without_losing_prose(world):
    branch = update_historical_map(str(world), {'action': 'create_branch', 'title': 'Another charter'})['branch_id']
    details = {'year': 20, 'chronicle_event_id': 'event_charter', 'chronicle_event_branch': branch}
    made = update_manuscript(str(world), command(world, details=details))['handoff']
    scene = made['scene']
    before = read_chapter(str(world), 'Journey', 'One')['markdown']
    update_manuscript(str(world), {'action': 'set_scene', 'book': 'Journey', 'chapter': 'One',
                                  'scene': scene, 'details': {'year': 25, 'history_branch': 'canon'}})
    assert event_connections(str(world), 'event_charter', 'canon')['scenes'] == []
    assert event_connections(str(world), 'event_charter', branch)['scenes'][0]['scene'] == scene
    card = read_chapter(str(world), 'Journey', 'One')['scenes'][-1]
    assert card['chronicle_event_branch'] == branch and card['history_branch'] == 'canon'
    update_manuscript(str(world), {'action': 'set_scene', 'book': 'Journey', 'chapter': 'One',
                                  'scene': scene, 'details': {'chronicle_event_id': ''}})
    chapter = read_chapter(str(world), 'Journey', 'One')
    assert chapter['markdown'] == before
    assert 'chronicle_event_branch' not in chapter['scenes'][-1]
    assert event_connections(str(world), 'event_charter', branch)['scenes'] == []


@pytest.mark.parametrize('event,branch', [('missing', 'canon'), ('event_charter', 'missing')])
def test_missing_exact_reference_does_not_fall_back_or_create_writing(world, event, branch):
    before = files(world)
    with pytest.raises(KeyError):
        find_event(str(world), event, branch)
    with pytest.raises(ManuscriptNotFound):
        update_manuscript(str(world), command(world, details={
            'year': 20, 'chronicle_event_id': event, 'chronicle_event_branch': branch}))
    assert files(world) == before


def test_deleted_event_keeps_its_scene_reference_for_review(world):
    made = update_manuscript(str(world), command(world, details={
        'year': 20, 'chronicle_event_id': 'event_charter', 'chronicle_event_branch': 'canon'}))['handoff']
    era = load_historical_map(str(world))['eras'][0]['id']
    update_historical_map(str(world), {'action': 'delete_event', 'era_id': era, 'event_id': 'event_charter'})
    with pytest.raises(KeyError):
        event_connections(str(world), 'event_charter')
    scene = next(row for row in read_chapter(str(world), 'Journey', 'One')['scenes'] if row['id'] == made['scene'])
    assert scene['chronicle_event_id'] == 'event_charter'


def test_an_event_still_leads_to_a_place_renamed_since_it_was_written(world):
    """The event keeps the author's own words; its link follows the place."""
    from world.naming import choose_name
    (world / 'name_registry.json').write_text('{"records": [{"id": "cities:C1", "canonical": "Highport"}]}', encoding='utf-8')
    choose_name(str(world), 'cities:C1', 'Newport', locked=True)
    for name in ('world_summary.json', 'world_lore.json', 'names.json'):
        page = world / name
        if page.is_file():
            page.write_text(page.read_text(encoding='utf-8').replace('Highport', 'Newport'), encoding='utf-8')
    event = event_connections(str(world), 'event_charter')
    row = next(row for row in event['places'] if row['id'] == 'cities:C1')
    assert row['relation'] == 'Named in this event'
    assert row['name'] == 'Newport'

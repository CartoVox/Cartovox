"""A place handoff creates only the reviewed destination and keeps drafts safe."""
import json
from pathlib import Path

import pytest

from test_gazetteer import build_world
from world.manuscript import create_book, create_chapter, update_manuscript, read_chapter, list_manuscript
from world.manuscript.base import ManuscriptConflict, ManuscriptError, ManuscriptNotFound
from world.manuscript.handoff import review_scene_start


@pytest.fixture
def world(tmp_path):
    root = build_world(tmp_path)
    create_book(str(root), 'Journey')
    create_chapter(str(root), 'Journey', 'One', markdown='The original prose stays.\n')
    return root


def command(root, **change):
    details = change.get('details', {'year':400})
    reviewed_year = details.get('year') if isinstance(details, dict) else None
    if reviewed_year == 'nonsense':
        reviewed_year = None
    review = review_scene_start(str(root), 'cities:C1', year=reviewed_year)
    book = next(row for row in review['books'] if row['id'] == 'Journey')
    return {'action':'start_scene', 'place_id':'cities:C1', 'place_fingerprint':review['place_fingerprint'],
            'book':'Journey', 'chapter':'One', 'new_book':False, 'new_chapter':False,
            'manifest_version':book['manifest_version'], 'base_version':book['chapters'][0]['version'],
            'details':{'title':'The arrival', 'pov':'Mara', 'day':150,'hour':4, 'year':400,
                       'travel_mode':'courier','journey_from_id':'cities:s1',
                       'travel_profile':'safer','travel_party_size':17,'travel_season':'midwinter'}, **change}


def files(root):
    # Derived caches a read may fill (world/storage.py CACHE_DIRS) are not the world's data.
    from world.storage import CACHE_DIRS
    return {str(path.relative_to(root)):path.read_bytes() for path in root.rglob('*')
            if path.is_file() and not CACHE_DIRS.intersection(path.relative_to(root).parts)}


def test_review_is_read_only_and_lists_existing_scene_destinations(world):
    before = files(world)
    review = review_scene_start(str(world), 'cities:C1')
    assert review['place']['id'] == 'cities:C1' and review['books'][0]['chapters'][0]['scenes'][0]['id'] == 'open'
    assert files(world) == before


def test_new_scene_keeps_prose_and_card_and_history(world):
    result = update_manuscript(str(world), command(world))['handoff']
    chapter = read_chapter(str(world), 'Journey', 'One')
    assert chapter['markdown'].startswith('The original prose stays.\n')
    assert result['scene'] == 's1' and chapter['words'] == 4
    assert chapter['scenes'][1]['location_id'] == 'cities:C1' and chapter['scenes'][1]['pov'] == 'Mara'
    assert chapter['scenes'][1]['travel_mode'] == 'courier' and chapter['history']
    assert (chapter['scenes'][1]['travel_profile'], chapter['scenes'][1]['travel_party_size'],
            chapter['scenes'][1]['travel_season']) == ('safer', 17, 'midwinter')


def test_new_book_and_chapter_are_one_complete_blank_linked_scene(world):
    result = update_manuscript(str(world), command(world, book='New book',chapter='Arrival',new_book=True,new_chapter=True))['handoff']
    chapter = read_chapter(str(world), 'New book', 'Arrival')
    assert result['scene'] == 's1' and chapter['words'] == 0
    assert chapter['markdown'] == '<!-- atlas:scene id=s1 -->\n\n'
    assert chapter['scenes'][0]['location_id'] == 'cities:C1'


def test_existing_scene_gets_the_place_without_changing_its_prose(world):
    before = read_chapter(str(world), 'Journey','One')['markdown']
    result = update_manuscript(str(world), command(world, scene='open'))['handoff']
    chapter = read_chapter(str(world), 'Journey','One')
    assert result['scene'] == 'open' and chapter['markdown'] == before
    assert chapter['scenes'][0]['location_id'] == 'cities:C1'


@pytest.mark.parametrize('details', [{'day':999}, {'hour':999}, {'year':'nonsense'}, {'travel_mode':'flight'}, {'journey_from_id':'cities:gone'},
                                   {'travel_profile':'wrong'}, {'travel_party_size':4.001}, {'travel_party_size':True}, {'travel_season':'monsoon'}])
def test_invalid_details_create_nothing(world, details):
    before = files(world)
    with pytest.raises((ManuscriptError, ManuscriptNotFound)):
        update_manuscript(str(world), command(world, book='New book', chapter='Arrival', new_book=True,new_chapter=True,details=details))
    assert files(world) == before


def test_external_chapter_change_refuses_a_stale_destination(world):
    request = command(world)
    path = world / 'codex' / 'novels' / 'Journey' / 'One.md'
    path.write_text('External edit\n')
    before = files(world)
    with pytest.raises(ManuscriptConflict):
        update_manuscript(str(world), request)
    assert files(world) == before


def test_missing_scene_or_place_is_not_replaced_by_another(world):
    before = files(world)
    for change in ({'scene':'gone'}, {'place_id':'cities:gone'}):
        with pytest.raises(ManuscriptNotFound):
            update_manuscript(str(world), command(world, **change))
        assert files(world) == before


def test_rename_after_review_requires_new_identity_review(world):
    request = command(world)
    path = world / 'world_summary.json'
    data = json.loads(path.read_text())
    data['names']['cities']['C1'] = 'Changed name'
    path.write_text(json.dumps(data))
    before = files(world)
    with pytest.raises(ManuscriptConflict, match='place changed'):
        update_manuscript(str(world), request)
    assert files(world) == before


def test_failed_manifest_publication_restores_existing_prose_and_has_no_new_scene(world, monkeypatch):
    from world.manuscript import handoff
    target = world / 'codex' / 'novels' / 'Journey' / 'manuscript.json'
    text = (target.parent / 'One.md').read_text()
    manifest = target.read_bytes()
    replace = handoff.os.replace
    def failed(source, destination):
        if Path(destination) == target:
            raise OSError('Cannot publish scene metadata')
        return replace(source, destination)
    monkeypatch.setattr(handoff.os, 'replace', failed)
    with pytest.raises(OSError, match='Cannot publish'):
        update_manuscript(str(world), command(world))
    assert (target.parent / 'One.md').read_text() == text and target.read_bytes() == manifest
    assert len(read_chapter(str(world),'Journey','One')['scenes']) == 1


def test_failed_new_book_publication_leaves_no_empty_destination(world, monkeypatch):
    from world.manuscript import handoff
    target = world / 'codex' / 'novels' / 'New book'
    replace = handoff.os.replace
    def failed(source, destination):
        if Path(destination) == target / 'manuscript.json':
            raise OSError('Cannot publish new book')
        return replace(source, destination)
    monkeypatch.setattr(handoff.os, 'replace', failed)
    with pytest.raises(OSError):
        update_manuscript(str(world), command(world, book='New book',chapter='Arrival',new_book=True,new_chapter=True))
    assert not target.exists()
    assert [row['id'] for row in list_manuscript(str(world))['books']] == ['Journey']


@pytest.mark.parametrize('loop', [False, True])
def test_a_scene_keeps_the_line_drawn_for_its_journey(world, loop):
    from world.manuscript.links import continuity_report
    from world.manuscript.scene_context import scene_context
    from world.travel import solve_travel_route
    from world.travel_inputs import travel_places
    origin = 'C1' if loop else 's1'
    at = {row['id']: [row['lon'], row['lat']] for row in travel_places(str(world))['places']}
    (west, south), end = at[origin], at['C1']
    points = [at[origin], [(west + end[0]) / 2 + 3, (south + end[1]) / 2 + 4], end]
    line = {'points': points, 'from': f'cities:{origin}', 'to': 'cities:C1'}
    details = {'pov': 'Mara', 'day': 150, 'travel_mode': 'foot', 'travel_season': 'midsummer',
               'journey_from_id': f'cities:{origin}', 'journey_drawn': line}
    update_manuscript(str(world), command(world, details=details))
    scene = read_chapter(str(world), 'Journey', 'One')['scenes'][1]
    assert scene['journey_drawn']['points'] == [pytest.approx(point, abs=1e-6) for point in points]

    solved = solve_travel_route(str(world), '', '', 'foot', season='midsummer', drawn=points)
    assert solved['end']['nearest'] == {'id': 'C1', 'name': solved['end']['name'], 'km': 0.0, 'at': True}

    def card():
        return scene_context(str(world), 'cities:C1', day=150, book='Journey', chapter='One', scene='s1')
    travel = card()['travel']
    assert travel['distance_km'] == solved['distance_km']
    assert travel['estimates'][0]['days'] == solved['travel_days']
    assert travel['route']['drawn'] == scene['journey_drawn']['points']
    assert travel['drawn']['crossings'] == solved['drawn']['crossings']
    measured = [row for row in continuity_report(str(world), 'Journey')['chapters'][0]['journeys'] if row['scene'] == 's1']
    assert measured[0]['distance_km'] == solved['distance_km']

    # Saving another field keeps the line; leaving from elsewhere does without it.
    for change in ({'title': 'Renamed'}, {'journey_from_id': 'cities:s1' if loop else ''}):
        update_manuscript(str(world), {'action': 'set_scene', 'book': 'Journey', 'chapter': 'One', 'scene': 's1', 'details': change})
        assert read_chapter(str(world), 'Journey', 'One')['scenes'][1]['journey_drawn']['points']
        assert ('drawn' in (card()['travel'] or {})) == ('title' in change)


def test_a_line_that_cannot_be_read_starts_no_scene(world):
    before = files(world)
    for line in ({'points': [[0, 0]], 'from': 'cities:s1', 'to': 'cities:C1'}, {'points': [[0, 0], [5, 5]]}, 'north'):
        with pytest.raises(ManuscriptError):
            update_manuscript(str(world), command(world, details={'journey_drawn': line}))
    assert files(world) == before

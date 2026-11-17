"""A built city fed back into its world (CartoVox 1.0, city builder round two).

The maps draw a city the author built as the city builder left it: its built area,
walls, main streets, quarters, docks and bridges, placed on the world's sphere from
the city's frame (world/city_world.py map_drawing). And one figure everywhere: the
place's dossier, its hover card, the lore map's row and the city builder all give
the people the city holds and the quarters it has.
"""
import copy
import math

import pytest

from city_node import run
from studio_routes.cities import dispatch_city_route
from tests.professionalization_world import build_professionalization_world
from world import city_document, city_world, gazetteer
from world.lore_map import build_lore_overlay

K = math.pi * 6371 * 1000 / 180


def _header(**plan):
    """A city's header as the maps read it: a frame round [10, 20], north up."""
    base = {
        'footprint': [[[-500, -500], [500, -500], [500, 500], [-500, 500]]],
        'arterials': {'nodes': [], 'ports': [], 'edges': [
            {'id': 'a', 'class': 'royal', 'points': [[0, 0], [1000, 0]]},
            {'id': 'ring', 'class': 'main', 'points': [[0, -300], [300, 0], [0, 300]]},
            {'id': 'out', 'class': 'trail', 'points': [[1000, 0], [3000, 0]]}]},
        'districts': [
            {'id': 'arterials', 'type': 'network', 'pattern': 'network', 'counts': {'buildings': 0}, 'people': 0,
             'bbox': [0, 0, 1000, 1000]},
            {'id': 'd1', 'type': 'docks', 'pattern': 'grid', 'counts': {'buildings': 30}, 'people': 600,
             'bbox': [0, -500, 500, 0], 'boundary': [[0, -500], [500, -500], [500, 0], [0, 0]]},
            {'id': 'd2', 'type': 'old-town', 'pattern': 'organic', 'counts': {'buildings': 50}, 'people': 1400,
             'bbox': [-500, -500, 0, 0], 'boundary': [[-500, -500], [0, -500], [0, 0], [-500, 0]]},
            {'id': 'sq', 'type': 'town', 'place': 'square', 'counts': {'buildings': 0}, 'people': 0,
             'bbox': [-50, -50, 50, 50], 'boundary': [[-50, -50], [50, -50], [50, 50], [-50, 50]]}],
        'walls': [{'id': 'w1', 'ring': [[-400, -400], [400, -400], [400, 400], [-400, 400]],
                   'gates': [{'point': [400, 0]}]}],
        'harbours': [{'id': 'harbour-1', 'moles': [[[500, 100], [700, 100]]], 'quays': [[[500, -100], [500, 100]]],
                      'piers': [[[500, 0], [560, 0]], [[500, 50], [560, 50]]]}],
        'bridges': [{'id': 'd1:bridge:0', 'a': [200, -200], 'b': [260, -200], 'width': 6}],
    }
    base.update(plan)
    return {'name': 'Westhaven', 'population': {'target': 2000, 'placed': 2000},
            'frame': {'extent': [-1000, -1000, 2000, 2000],
                      'site': {'lonlat': [10, 20], 'north_rad': 0.0, 'place_id': 'C1'}},
            'plan': base, 'intent': {}, 'stats': {'districts': 2, 'buildings': 80}}


def test_the_drawing_places_every_part_of_the_city_round_its_site():
    drawing = city_world.map_drawing(_header(), {'d1': 'Saltgate'}, 6371)
    coslat = math.cos(math.radians(20))
    # The main streets: the high road and the ring road, not the country road past the gate.
    assert [row['rank'] for row in drawing['streets']] == ['high', 'main']
    east = drawing['streets'][0]['line'][-1]
    assert east[0] == pytest.approx(10 + 1000 / (K * coslat), abs=1e-6) and east[1] == pytest.approx(20)
    # A frame's y runs south: the docks quarter, north of the market, lies at higher latitudes.
    docks = next(row for row in drawing['quarters'] if row['id'] == 'd1')
    assert docks['type'] == 'docks' and docks['name'] == 'Saltgate'
    assert min(p[1] for p in docks['ring']) == pytest.approx(20, abs=1e-6)
    assert max(p[1] for p in docks['ring']) == pytest.approx(20 + 500 / K, abs=1e-6)
    assert min(p[0] for p in docks['ring']) == pytest.approx(10, abs=1e-6)
    # Neither the road network nor a placed square is a quarter of the city.
    assert {row['id'] for row in drawing['quarters']} == {'d1', 'd2'}
    # One mole, one quay and two piers; one bridge from bank to bank, 60 m long.
    assert len(drawing['docks']) == 4 and len(drawing['bridges']) == 1
    (a, b), = drawing['bridges']
    assert (b[0] - a[0]) * K * coslat == pytest.approx(60, abs=0.05)
    assert drawing['footprint'] and drawing['walls']
    assert drawing['figures'] == {'people': 2000, 'quarters': 2, 'area_km2': 1.0, 'wall_circuits': 1,
                                  'wall_km': 3.2, 'gates': 1, 'bridges': 1, 'harbours': 1}


def test_a_turned_frame_turns_its_streets_on_the_world():
    header = _header()
    header['frame']['site']['north_rad'] = math.pi / 2
    east_end = city_world.map_drawing(header, {}, 6371)['streets'][0]['line'][-1]
    # True north a quarter turn clockwise of the frame's up: its up is true west, its east true north.
    assert east_end[0] == pytest.approx(10, abs=1e-6) and east_end[1] == pytest.approx(20 + 1000 / K, abs=1e-6)


def test_a_metropolis_of_many_quarters_keeps_its_streets_not_each_quarter(monkeypatch):
    monkeypatch.setattr(city_world, 'MAP_QUARTERS', 1)
    drawing = city_world.map_drawing(_header(), {}, 6371)
    assert drawing['quarters'] == [] and drawing['figures']['quarters'] == 2 and drawing['streets']


def test_a_city_with_no_site_on_the_world_has_no_drawing():
    header = _header()
    header['frame']['site'] = {}
    assert city_world.map_drawing(header, {}, 6371) == {}


def test_the_city_figures_count_quarters_as_the_builder_does():
    figures = city_world.stats(_header(), {})
    assert [row['id'] for row in figures['districts']] == ['d1', 'd2']
    assert sum(row['people'] for row in figures['districts']) == 2000
    # A quarter's area is its own outline's, not its box's.
    assert figures['districts'][0]['area_km2'] == 0.25


@pytest.fixture(scope='module')
def body():
    return run("""
const generated=await city.generateCity({version:1,recipe:recipeFor(2500),name:'Westhaven',
 site:{world_id:'w',place_id:'C1',region_id:null,level:'world',lonlat:[10,20],north_rad:0,source_cell_m:null}});
out(await doc.packForSave(generated));
""")


@pytest.fixture
def world(tmp_path, monkeypatch, body):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    folder = build_professionalization_world(tmp_path)
    saved = dispatch_city_route('POST', '/api/cities', worlds_root=str(folder.parent),
                                body={**copy.deepcopy(body), 'world_id': folder.name, 'place_id': 'C1'})
    assert saved.status == 201, saved.body
    return folder


def test_the_dossier_the_card_and_the_map_give_one_figure(world):
    header = city_document.read_header(city_world.city_folder(str(world), 'C1'))
    placed = header['population']['placed']
    quarters = header['stats']['districts']
    dossier = gazetteer.build_gazetteer_entry(str(world), 'cities:C1')
    place = next(row for row in dossier['sections'] if row and row['id'] == 'place')
    people = next(row for row in place['facts'] if row['label'] == 'People')
    assert people['value'] == f'{placed:,}' and people['status'] == 'authored'
    # The world's own sketch of a plan gives way to the city the author built.
    assert not any(row['label'] == 'Plan' for row in place['facts'])
    assert not any(row.get('kind') == 'city plan' for row in dossier.get('figures') or [])
    city = next(row for row in dossier['sections'] if row and row['id'] == 'city')
    facts = {row['label']: row['value'] for row in city['facts']}
    assert facts['Quarters'] == f'{quarters:,}'

    card = gazetteer.build_gazetteer_cards(str(world))['cards']['cities:C1']
    shown = next(row for row in card['facts'] if row['label'] == 'Population')
    assert shown['value'] == f'{placed:,} people'

    overlay = build_lore_overlay(str(world), prepare=False)
    town = next(row for row in overlay['features'] if row['id'] == 'C1')
    assert town['city']['people'] == town['city']['figures']['people'] == placed
    assert town['city']['figures']['quarters'] == quarters


def test_a_save_in_the_city_builder_reaches_the_map_with_no_rebuild(world):
    before = city_world.map_marks(str(world))['C1']
    header = city_document.read_header(city_world.city_folder(str(world), 'C1'))
    grown = copy.deepcopy(header)
    grown['population'] = {**header['population'], 'placed': header['population']['placed'] + 500}
    city_document.save('C1', {'document': grown, 'base_revision': header['revision']}, world_dir=str(world))
    after = city_world.map_marks(str(world))['C1']
    assert after['people'] == before['people'] + 500 == after['figures']['people']
    town = next(row for row in build_lore_overlay(str(world), prepare=False)['features'] if row['id'] == 'C1')
    assert town['city']['people'] == after['people']

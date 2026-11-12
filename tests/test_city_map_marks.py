"""A built city on the world's maps (Delta V15, city builder round two): the town takes
its city's name and the size its people make it on the World map's overlay, on
continent maps and on region maps, and its outline and walls are read in [lon, lat]
for the maps that can show them (world/city_world.py map_marks)."""
import copy
import math

import pytest

from city_node import run
from studio_routes.cities import dispatch_city_route
from tests.professionalization_world import build_professionalization_world
from world import city_document, city_world, region_peoples
from world.lore_map import build_lore_overlay
from tests.test_region_maps import small_levels  # noqa: F401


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


def _rename(world, name, place='C1'):
    header = city_document.read_header(city_world.city_folder(str(world), place))
    city_document.save(place, {'document': {**header, 'name': name}, 'base_revision': header['revision']},
                       world_dir=str(world))


def test_sizes_follow_the_builders_presets():
    assert [city_world.size_class(n) for n in (800, 8_000, 60_000, 250_000, 1_000_000)] == \
        ['village', 'town', 'city', 'metropolis', 'metropolis']


def test_frame_metres_become_lon_lat_round_the_town():
    east, north = city_world.frame_lonlat([[1000, 0], [0, -1000]], [10, 20], 0.0, 6371)
    k = math.pi * 6371 * 1000 / 180
    assert east[1] == pytest.approx(20) and east[0] == pytest.approx(10 + 1000 / (k * math.cos(math.radians(20))), abs=1e-6)
    assert north[0] == pytest.approx(10) and north[1] == pytest.approx(20 + 1000 / k, abs=1e-6)
    # True north a quarter turn clockwise of the frame's up (world/city_site.py): its up is true west.
    turned = city_world.frame_lonlat([[0, -1000]], [10, 20], math.pi / 2, 6371)[0]
    assert turned[1] == pytest.approx(20, abs=1e-6) and turned[0] < 10


def test_the_marks_hold_the_citys_name_people_outline_and_walls(world):
    marks = city_world.map_marks(str(world))
    mark = marks['C1']
    assert mark['name'] == 'Westhaven' and mark['people'] > 0
    assert mark['size'] == city_world.size_class(mark['people'])
    assert mark['footprint'] and all(len(ring) >= 3 for ring in mark['footprint'])
    lons = [p[0] for ring in mark['footprint'] for p in ring]
    lats = [p[1] for ring in mark['footprint'] for p in ring]
    # A town of 2,500 people is a kilometre or two across, round its site.
    assert 9.9 < min(lons) < 10 < max(lons) < 10.1 and 19.9 < min(lats) < 20 < max(lats) < 20.1
    assert isinstance(mark['walls'], list)
    # Read once for each state of the world's cities.
    assert city_world.map_marks(str(world)) is marks


def test_the_world_maps_overlay_draws_the_town_by_its_city(world):
    _rename(world, 'Greater Westhaven')
    overlay = build_lore_overlay(str(world), prepare=False)
    named = [f for f in overlay['features'] if f['id'] == 'C1']
    assert len(named) == 1, named
    town = named[0]
    assert town['name'] == 'Greater Westhaven'
    assert town['city']['size'] == city_world.size_class(town['city']['people'])
    assert town['city']['footprint']
    # A place without a city is drawn as the world made it.
    assert all('city' not in f for f in overlay['features'] if f['id'] != 'C1')


def test_the_satellite_night_lights_the_town_for_its_citys_people(world):
    from world import satellite_overlays
    from world.settlement_context import settlement_records
    _summary, rows = settlement_records(str(world))
    town = next(row for row in rows if row['id'] == 'C1')
    people = city_world.map_marks(str(world))['C1']['people']
    lit = next(light for light in satellite_overlays.town_lights(str(world))
               if (light['lat'], light['lon']) == (float(town['lat']), float(town['lon'])))
    assert lit['source'] == 'city plan' and lit['residents'] == people
    # Saving the city again draws the night again.
    before = satellite_overlays.revision(str(world))
    _rename(world, 'Greater Westhaven')
    assert satellite_overlays.revision(str(world)) != before


def test_a_region_map_reads_its_towns_by_their_cities_and_keeps_its_record(world, monkeypatch):
    monkeypatch.setattr(region_peoples, '_labels', lambda record: {'placed': [p['name'] for p in record['places']]})
    record = {'places': [{'id': 'C1', 'name': 'Old Name', 'class': 'town', 'rank': 1, 'population': 800},
                         {'id': 'r-v1', 'name': 'Thornby', 'class': 'village', 'rank': 1}],
              'labels': {'placed': ['Old Name', 'Thornby']}}
    view = region_peoples._with_cities(str(world), record)
    assert view['places'][0]['name'] == 'Westhaven' and view['places'][0]['city']['people'] > 800
    assert view['places'][0]['population'] == view['places'][0]['city']['people']
    assert view['labels'] == {'placed': ['Westhaven', 'Thornby']}
    # The settled record is the region as it was settled.
    assert record['places'][0]['name'] == 'Old Name' and record['labels'] == {'placed': ['Old Name', 'Thornby']}
    assert region_peoples._with_cities(str(world), record) is view
    # A region with none of the author's cities is its record.
    alone = {'places': [{'id': 'r-v1', 'name': 'Thornby', 'class': 'village', 'rank': 1}], 'labels': {}}
    assert region_peoples._with_cities(str(world), alone) is alone


def test_a_settled_region_letters_its_town_by_the_city_built_for_it(tmp_path, monkeypatch, body, small_levels):  # noqa: F811
    from tests.test_region_peoples import _settled_world
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    world, rid = _settled_world(tmp_path)
    record = region_peoples.read(str(world), rid, 'standard')
    path = region_peoples.peoples_path(str(world), rid, 'standard')
    with open(path, 'rb') as handle:
        settled = handle.read()
    assert region_peoples.place_of(record, 't1')['name'] == 'Oldbridge'
    packed = copy.deepcopy(body)
    packed['document']['frame']['site']['place_id'] = 't1'
    saved = dispatch_city_route('POST', '/api/cities', worlds_root=str(world.parent),
                                body={**packed, 'world_id': world.name, 'place_id': 't1'})
    assert saved.status == 201, saved.body
    _rename(world, 'Westhaven', 't1')
    view = region_peoples.read(str(world), rid, 'standard')
    town = region_peoples.place_of(view, 't1')
    assert town['name'] == 'Westhaven' and town['city']['people'] > 0
    assert town['class'] == region_peoples.CITY_CLASSES[town['city']['size']]
    texts = {label['text'] for label in view['labels']['labels']}
    assert any('Westhaven' in text for text in texts) and not any('Oldbridge' in text for text in texts)
    # Read, never settled again or written.
    with open(path, 'rb') as handle:
        assert handle.read() == settled


def test_a_river_towns_dot_is_drawn_at_its_city_on_the_drawn_river(world):
    """A river town's city is sited on its drawn river, off the cell centre the place is
    recorded at (world/settlement_context.py): the World map draws its dot at the city's
    centre, and the place's own position stays as the world recorded it."""
    assert 'centre' not in city_world.map_marks(str(world))['C1']
    header = city_document.read_header(city_world.city_folder(str(world), 'C1'))
    site = {**header['frame']['site'], 'lonlat': [10.02, 20.01], 'recorded_lonlat': [10, 20]}
    city_document.save('C1', {'document': {**header, 'frame': {**header['frame'], 'site': site}},
                              'base_revision': header['revision']}, world_dir=str(world))
    assert city_world.map_marks(str(world))['C1']['centre'] == [10.02, 20.01]
    overlay = build_lore_overlay(str(world), prepare=False)
    town = next(f for f in overlay['features'] if f['id'] == 'C1')
    assert town['city']['centre'] == [10.02, 20.01]
    assert (town['lon'], town['lat']) != (10.02, 20.01)


class _PlainFrame:
    """A frame whose plane is degrees times 100 km, 10 km cells, 40 by 30 of them."""
    x_min_km, y_max_km, cell_km, w, h = 0.0, 300.0, 10.0, 40, 30

    def forward_km(self, lat, lon):
        return lon * 100.0, lat * 100.0


def test_a_closer_map_draws_a_river_town_where_its_city_stands():
    """Continent and region maps draw a river town's dot, cell and name where its built
    city stands on the drawn river, as the World map does; a city with no centre of its
    own, or one off the map, leaves the place where the world recorded it."""
    from world.continent_places import at_city
    place = {'id': 'C1', 'lat': 1.0, 'lon': 1.0, 'cell': [20, 10], 'at': [0.2625, 0.6833]}
    moved = at_city(place, {'centre': [2.05, 1.5]}, _PlainFrame())
    assert (moved['lon'], moved['lat']) == (2.05, 1.5)
    assert moved['cell'] == [15, 20] and moved['at'] == [0.5125, 0.5]
    assert at_city(place, {'people': 900}, _PlainFrame()) == place
    assert at_city(place, None, _PlainFrame()) == place
    assert at_city(place, {'centre': [9.0, 1.0]}, _PlainFrame()) == place


def test_a_settled_regions_river_town_stands_at_its_city(tmp_path, monkeypatch, body, small_levels):  # noqa: F811
    from tests.test_region_peoples import _settled_world
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    world, rid = _settled_world(tmp_path)
    record = region_peoples.read(str(world), rid, 'standard')
    path = region_peoples.peoples_path(str(world), rid, 'standard')
    with open(path, 'rb') as handle:
        settled = handle.read()
    town = region_peoples.place_of(record, 't1')
    centre = [round(town['lon'] + 0.01, 6), round(town['lat'] + 0.01, 6)]
    packed = copy.deepcopy(body)
    site = {**packed['document']['frame']['site'], 'place_id': 't1', 'lonlat': centre,
            'recorded_lonlat': [town['lon'], town['lat']]}
    packed['document']['frame']['site'] = site
    saved = dispatch_city_route('POST', '/api/cities', worlds_root=str(world.parent),
                                body={**packed, 'world_id': world.name, 'place_id': 't1'})
    assert saved.status == 201, saved.body
    view = region_peoples.place_of(region_peoples.read(str(world), rid, 'standard'), 't1')
    assert (view['lon'], view['lat']) == (centre[0], centre[1])
    assert view['at'] != town['at']
    # Read, never settled again or written.
    with open(path, 'rb') as handle:
        assert handle.read() == settled

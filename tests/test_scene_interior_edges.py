"""Step inside: the footprints, choices and failures the first release missed."""
import tracemalloc
from uuid import uuid4

import pytest

from studio_routes.scenes import dispatch_scene_route
from test_scene_interior_furnishing import check_furnishing, shape  # noqa: F401
from test_scene_interiors import HOUSE, library, picture, settlement, town  # noqa: F401
from world.floorplan import interiors as kit_plan
from world import map_documents as docs, scene_hotspots as hotspots, scene_interiors as interiors
from world import scene_projects as scenes
from world.map_objects import DEFAULT, clean_objects, transform_points


def town_with(ring, **properties):
    """``town()``, its one building given this footprint (and properties)."""
    source = settlement()
    feature = source['geojson']['features'][0]
    feature['geometry']['coordinates'] = [ring + [ring[0]]]
    if properties:
        feature['properties'] = properties
    return scenes.create('Ashford', settlement_source=source, image=picture(), request_id=uuid4().hex)


def step_inside(parent, **body):
    return dispatch_scene_route('POST', f"/api/scenes/{parent['id']}/interior", body={'x': 50, 'y': 50, **body})


def names():
    return sorted(row['name'] for row in scenes.listing()['scenes'])


@pytest.mark.parametrize('ring', [
    [[45, 40], [55, 40], [55, 60], [45, 60]],          # twice as deep as wide
    [[46, 35], [54, 35], [54, 65], [46, 65]],          # nearly four times
    [[48, 30], [52, 30], [52, 70], [48, 70]],          # ten times: an alley of a house
])
def test_a_building_deeper_than_wide_can_be_stepped_into(library, ring):
    # Every one of these was refused with "object size must be between
    # 0.25 and 100": its floor reached past what one unturned shape can.
    response = step_inside(town_with(ring))
    assert response.status == 201, response.body
    child = scenes.resolve(response.body['scene']['id'])
    appearance = docs.read_document(child, 'composition')['settings']['appearance']
    across, down = map(int, appearance['scene']['canvas'].split(':'))
    height = 1000 * down / across
    floor = next({**DEFAULT, **item} for item in appearance['objects'] if item['name'] == 'Floor')
    drawn = transform_points(floor, floor['points'], 1000, height)
    # The floor is the footprint, at the sheet's scale, in the middle of it.
    per_m = 1000 / response.body['building']['sheet_m'][0]
    width, depth = ring[1][0] - ring[0][0], ring[2][1] - ring[1][1]
    assert max(p[0] for p in drawn) - min(p[0] for p in drawn) == pytest.approx(width * per_m, rel=1e-3)
    assert max(p[1] for p in drawn) - min(p[1] for p in drawn) == pytest.approx(depth * per_m, rel=1e-3)
    assert (min(p[1] for p in drawn) + max(p[1] for p in drawn)) / 2 == pytest.approx(height / 2, abs=.05)
    built = {'canvas': appearance['scene']['canvas'], 'objects': appearance['objects']}
    for storey in range(response.body['building']['storeys']):
        check_furnishing(built, 'base' if storey == 0 else f'floor-{storey}')


def test_a_plain_house_is_drawn_as_it_always_was():
    built = interiors.plan({'scene': {'canvas': '1:1'}, 'reference': {
        'data': 'x', 'x': 50, 'y': 50, 'width_percent': 100, 'width': 2048, 'height': 2048, 'rotation': 0}},
        settlement(), 50, 50, 1)
    floor = next(item for item in built['objects'] if item['name'] == 'Floor')
    assert 'angle' not in floor and floor['aspect'] == 1


def test_a_failed_step_inside_leaves_no_scene_behind(library, monkeypatch):
    parent = town()
    before = names()
    # Fails once the child is made: its way back cannot be saved.
    real = hotspots.save

    def refuse(identifier, command):
        if identifier != parent['id']:
            raise ValueError('The way back could not be saved')
        return real(identifier, command)
    monkeypatch.setattr(hotspots, 'save', refuse)
    response = step_inside(parent)
    assert response.status == 400
    assert names() == before
    assert hotspots.read_folder(scenes.resolve(parent['id']))['pins'] == []
    # And once the parent's pin cannot be saved, after everything else was.
    monkeypatch.setattr(hotspots, 'save', lambda identifier, command: (
        real(identifier, command) if identifier != parent['id'] else (_ for _ in ()).throw(OSError('disk full'))))
    assert step_inside(parent).status == 400
    assert names() == before
    monkeypatch.setattr(hotspots, 'save', real)
    assert step_inside(parent).status == 201
    assert len(names()) == len(before) + 1


def test_the_route_passes_the_floors_choice(library):
    tavern = town_with(HOUSE, kind='tavern', name='The Crooked Oar')     # two floors, as built
    assert step_inside(tavern).body['building']['storeys'] == 2
    for chosen in (1, 3):
        assert step_inside(tavern, storeys=chosen).body['building']['storeys'] == chosen
    refused = step_inside(tavern, storeys=9)
    assert refused.status == 400 and 'floors' in refused.body['error']


def test_a_vast_hall_is_planned_in_bounded_memory():
    # 400 m square took 2.6 GB of floor rasters; a house is untouched.
    ring = [[0, 0], [400, 0], [400, 400], [0, 400]]
    tracemalloc.start()
    try:
        built = interiors._interior(ring, [[[-100, 450], [500, 450]]], 'hall', 'Hall', (50, 50), 2)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 200 * 1024 * 1024
    assert built['scene']['cell_size'] == 5 and built['scene']['columns'] == 266
    assert built['building']['furniture'] > 0
    clean_objects(built['objects'], [])


def test_the_floor_raster_is_full_detail_below_the_cap():
    square = [[0, 0], [20, 0], [20, 10], [0, 10]]
    plan = kit_plan.InteriorFloor(square, 1.0, [square + square[:1]], [])
    assert plan.cells == kit_plan.PX
    huge = [[0, 0], [400, 0], [400, 400], [0, 400]]
    plan = kit_plan.InteriorFloor(huge, 1.0, [huge + huge[:1]], [])
    assert plan.labels.size <= kit_plan.MAX_FLOOR_CELLS * 1.01


def test_a_drawn_building_works_when_the_settlement_picture_is_gone(library):
    parent = town()
    folder = scenes.resolve(parent['id'])
    current = docs.read_document(folder, 'composition')
    settings = dict(current['settings'])
    appearance = dict(settings['appearance'])
    appearance.pop('reference')                                        # the picture was removed
    appearance['scene'] = {**appearance['scene'], 'grid': 'square', 'columns': 40, 'cell_size': 5, 'unit': 'ft'}
    appearance['objects'] = [shape('Smithy', 30, 30, 10)]
    settings['appearance'] = appearance
    docs.save_document(folder, {'id': 'composition', 'revision': current['revision'], 'name': current['name'],
                                'settings': settings})
    made = step_inside(parent, x=30, y=30)
    assert made.status == 201, made.body
    assert made.body['building']['kind'] == 'forge'
    # Away from anything drawn it still says what is missing.
    missing = step_inside(parent, x=80, y=80)
    assert missing.status == 400 and 'settlement picture' in missing.body['error']


@pytest.mark.parametrize('svg, status', [
    ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'></svg>", 201),
    ('<svg xmlns="http://www.w3.org/2000/svg" viewBox = "0,0,100,100"></svg>', 201),
    ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"></svg>', 400),
    ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 nan 100"></svg>', 400),
])
def test_the_settlement_viewbox_is_read_in_either_quote_style(library, monkeypatch, svg, status):
    from world import settlement_source
    parent = town()
    real = settlement_source.read
    monkeypatch.setattr(settlement_source, 'read', lambda folder: {**real(folder), 'svg': svg})
    response = step_inside(parent)
    assert response.status == status, response.body
    if status == 201:
        assert response.body['building']['kind'] == 'house'
    else:
        assert 'viewBox' in response.body['error']


@pytest.mark.parametrize('side', [4, 180])
def test_small_and_large_interiors_reopen_at_five_feet_per_square(library, side):
    a, b = 50 - side / 2, 50 + side / 2
    result = step_inside(town_with([[a, a], [b, a], [b, b], [a, b]], kind='hall'), storeys=1)
    assert result.status == 201, result.body
    child = scenes.resolve(result.body['scene']['id'])
    saved = docs.read_document(child, 'composition')['settings']['appearance']['scene']
    assert (saved['grid'], saved['cell_size'], saved['unit']) == ('square', 5, 'ft')
    assert saved['columns'] >= 10
    assert saved['columns'] * 5 * interiors.FEET == pytest.approx(result.body['building']['sheet_m'][0], abs=.01)


def test_a_building_beyond_the_sheet_limit_never_silently_changes_scale(library):
    parent = town_with([[-300, -300], [400, -300], [400, 400], [-300, 400]], kind='hall')
    before = names()
    result = step_inside(parent)
    assert result.status == 400
    assert result.body['i18n']['error']['values']['limit'] == interiors.MAX_SHEET_SQUARES
    assert names() == before

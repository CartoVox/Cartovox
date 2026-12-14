"""The occupied sheet, stamp footprints, routes and rendering across site variants."""
import math

import pytest

from world import floorplan, map_lighting, map_objects
from world.floorplan import program, shapes
from world.floorplan.layout import cells, thresholds


@pytest.mark.parametrize('kind', ['keep', 'tower', 'prison', 'catacombs', 'temple', 'mine'])
@pytest.mark.parametrize('seed', range(20))
def test_site_plans_fill_the_sheet_without_blocking_openings(kind, seed):
    proposal = floorplan.plan(program.site(kind), seed=seed)
    assert proposal['metrics']['empty_share'] < .55
    for purpose, fraction in proposal['metrics']['coverage'].items():
        low, high = {
            'nave': (.23, .30), 'shrine': (.22, .27),
            'cell': (.12, .18), 'cellar_cells': (.12, .18),
            'storeroom': (.35, .45), 'wine_cellar': (.35, .45),
            'great_hall': (.25, .35), 'mess': (.25, .35),
            'passage': (0, 0), 'roof': (.04, .08), 'observatory': (.10, .14),
        }.get(purpose, (.17, .25))
        assert low <= fraction <= high, (purpose, fraction)
    for level in proposal['levels']:
        scene = floorplan.to_scene(proposal, level, look=kind)
        objects = map_objects.clean_objects(scene['objects'])
        map_lighting.clean(scene['lighting'])
        assert len([o for o in objects if o['kind'] == 'door']) == sum(
            edge['state'] != 'open' for edge in level['edges'])
        # Compare what was actually drawn with the analytic envelope.
        room_area = sum(r['area_sq'] for r in level['rooms'])
        if kind == 'tower':
            assert 'arc' in level['outline'][0]
            assert math.isclose(room_area, math.pi * 8**2, rel_tol=.002)
            assert any(len(o['points']) > 24 for o in objects if o['id'].startswith('roomwall-'))
        else:
            outline = [s['line'][0] for s in level['outline']]
            assert room_area == shapes.area(dict(type='poly', points=outline))
        for room in level['rooms']:
            if room['purpose'] == 'passage':
                continue
            focal = [item for item in level['furniture']
                     if item['room'] == room['id'] and item['prop'] == room['focal']]
            assert focal
            if room['focal'] in ('throne', 'fireplace', 'altar'):
                assert len(focal) == 1
        grid = cells(level)
        busy = thresholds(level)
        for end in level['stairs']:
            key = (int(end['x']), int(end['y']))
            assert key in grid and key not in busy
            busy.add(key)
        for prop in level['furniture']:
            x, y, r = prop['x'], prop['y'], prop['size_sq']/2
            width = r * prop.get('aspect', 1)
            for i in range(math.floor(x-width), math.ceil(x+width)):
                for j in range(math.floor(y-r), math.ceil(y+r)):
                    assert grid[i, j] == prop['room'] and (i, j) not in busy
                    busy.add((i, j))


def test_footprint_heights_and_circulation_choices():
    outline = [[1, 1], [21, 1], [21, 21], [1, 21]]
    for width in (1, 2, 3):
        plan = floorplan.plan('keep', seed=2, storeys=3, cellar=True, outline=outline,
                              brief={'corridor_width': width, 'loops': False, 'dead_ends': True})
        assert [l['elevation_ft'] for l in plan['levels']] == [20, 10, 0, -10]
        hall = plan['levels'][2]
        rooms = hall['rooms']
        xs = [x for x, _ in rooms[-1]['shape']['points']]
        assert max(xs)-min(xs) == width
        assert all(r['area_sq'] > 0 for r in rooms)
        assert any('pillared' in r['tags'] for r in rooms)
        assert any(p['prop'] == 'pillar' for p in hall['furniture'])
        inside = [e for e in hall['edges'] if e['b'] != 'outside']
        assert len(inside) == len(rooms)-1
        assert any('hall' not in (e['a'], e['b']) for e in inside)
        loopy = floorplan.plan('keep', seed=2, outline=outline, brief={'corridor_width': width, 'loops': True})
        assert len(loopy['levels'][0]['edges']) > len(hall['edges'])
        assert loopy == floorplan.plan('keep', seed=2, outline=outline, brief={'corridor_width': width, 'loops': True})


def test_profiles_and_architecture():
    shapes_seen = set()
    for seed in range(8):
        for level in floorplan.plan(program.site('keep'), seed=seed)['levels']:
            for room in level['rooms']:
                poly = room['shape']['points']
                shapes_seen.add(len(poly))
    assert {4, 6, 8} <= shapes_seen
    for kind, opening in [('mine', 'timbered'), ('temple', 'arch')]:
        layout = dict(kind=kind, entry=0, columns=20, floors=[program.floor('Hall', 'taproom', ['east'], ['west'])])
        proposal = floorplan.plan(layout, seed=4)
        assert .25 <= proposal['metrics']['coverage']['taproom'] <= .35
        assert all(e['kind'] == opening for e in proposal['levels'][0]['edges'] if e['b'] != 'outside')


@pytest.mark.parametrize('kind', ['keep', 'tower', 'prison'])
def test_seeds_change_the_room_splits_on_every_storey(kind):
    proposals = [floorplan.plan(program.site(kind), seed=seed) for seed in range(1, 9)]
    counts = []
    for layers in zip(*(p['levels'] for p in proposals)):
        # Ignore furniture, purpose, vertex order, door positions and wall ids.
        layouts = {frozenset(frozenset(map(tuple, shapes.points(r['shape']))) for r in layer['rooms'])
                   for layer in layers}
        counts.append(len(layouts))
    assert min(counts) >= 6, counts


def test_nave_has_an_aisle_and_rows_and_ruin_dresses_only_free_floor():
    spec = dict(kind='temple', columns=18, entry=0, floors=[program.floor('Nave', 'nave')])
    clean, worn, fallen = [floorplan.plan(spec, seed=42, ruin=r)['levels'][0] for r in (0, .3, 1)]
    assert clean['furniture'] == fallen['furniture']
    assert not clean['clutter'] and 0 < len(worn['clutter']) < len(fallen['clutter'])
    benches = [p for p in clean['furniture'] if p.get('name') == 'Bench']
    assert len({p['y'] for p in benches}) >= 4
    assert all(abs(p['x']-9) >= 2 for p in benches)
    assert all(sum(other['y'] == p['y'] for other in benches) == 2 for p in benches)
    for debris in fallen['clutter']:
        for item in fallen['furniture']:
            assert (abs(debris['x']-item['x']) >= (.85+item['size_sq']*item.get('aspect', 1))/2
                    or abs(debris['y']-item['y']) >= (.85+item['size_sq'])/2)


def test_bed_has_its_back_against_a_wall():
    spec = dict(kind='house', columns=14, entry=0, floors=[program.floor('Bed', 'bedroom')])
    for seed in range(8):
        level = floorplan.plan(spec, seed=seed)['levels'][0]
        bed = level['furniture'][0]
        assert bed['prop'] == 'bed'
        assert {0: bed['y'], 90: 14-bed['x'], 180: 14-bed['y'], -90: bed['x']}[bed['angle']] == 3


def test_sites_keep_their_architecture_and_fittings():
    from world import site_builder
    for kind in site_builder.KINDS:
        site = site_builder.plan(dict(kind=kind, seed=5))
        for level in site['levels']:
            row = level.proposal['levels'][level.plan_index]
            objects = site_builder.level_objects(level, site_builder.look_of(kind))
            if kind == 'mine':
                assert all(edge['kind'] == 'timbered' for edge in row['edges'])
                assert not any(o['kind'] == 'door' for o in objects)
            if row['name'] == 'Flooded nave':
                benches = [o for o in objects if o['name'] == 'Bench']
                assert len({o['y'] for o in benches}) >= 2
                assert any(o['name'] == 'Shallow water' for o in objects)
            if kind in site_builder.VESSELS:
                assert row['rows']*2 == row['columns']
                assert len(row['hull']) == 98
                assert any(item['id'] == 'ship-hull' for item in objects)


@pytest.mark.parametrize('kind', ['galleon', 'airship', 'barge', 'caravel', 'longship'])
def test_deck_fittings_leave_doorways_clear_and_rows_are_paired(kind):
    proposal = floorplan.plan(program.site(kind), seed=5)
    for level in proposal['levels']:
        hull = shapes.area(dict(type='poly', points=level['hull']))
        assert sum(r['area_sq'] for r in level['rooms']) == pytest.approx(hull)
        reserved = thresholds(level)
        for fitting in level['furniture']:
            x, y = fitting['x'], fitting['y']
            assert (int(x), int(y)) not in reserved, fitting
        for room in level['rooms']:
            pieces = [f for f in level['furniture'] if f['room'] == room['id']]
            assert any(f['prop'] == room['focal'] for f in pieces)
            if room['purpose'] in ('rowing', 'gundeck'):
                row = [f for f in pieces if f['prop'] != 'pillar']
                assert len(row) >= 4
                assert all(sum(other['x'] == f['x'] for other in row) == 2 for f in row)


@pytest.mark.parametrize('kind', ['galleon', 'airship', 'barge', 'caravel', 'longship'])
def test_deck_fittings_and_wall_ends_stay_on_the_drawn_floor(kind):
    import cv2
    from world import site_builder

    for seed in range(1, 9):
        for level in site_builder.plan(dict(kind=kind, seed=seed))['levels']:
            objects = map_objects.clean_objects(site_builder.level_objects(level, site_builder.look_of(kind)))
            # Origins are percentages of each axis. A stamp's size and both
            # path offsets are relative to sheet width, even on a 2:1 deck.
            _, height = site_builder.sheet_of(level)
            assert height == 500

            def project(item, vertices):
                return map_objects.transform_points(item, vertices, 1000, height).astype('float32')

            rail = next(o for o in objects if o['id'] == 'ship-hull')
            hull = project(rail, rail['points'])
            floors = [project(o, o['points']) for o in objects if o['id'].startswith('roomfloor-')]
            for item in objects:
                if item['id'].startswith('site-prop-'):
                    clearance = rail['width'] / 2
                    points = project(item, [[0, 0], [-1, -1], [-1, 1], [1, 1], [1, -1]])
                elif item['id'].startswith('roomwall-'):
                    clearance = 0
                    points = project(item, [item['points'][0], item['points'][-1]])
                else:
                    continue
                for x, y in points:
                    point = float(x), float(y)
                    where = kind, seed, level.name, item['id'], point
                    assert cv2.pointPolygonTest(hull, point, True) >= clearance, where
                    assert any(cv2.pointPolygonTest(f, point, False) >= 0 for f in floors), where

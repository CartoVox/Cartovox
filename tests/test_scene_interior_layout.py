"""Interiors sit square on five-foot squares, and are furnished by purpose.

The town turns its buildings every which way; an interior is a battle map,
so its walls run along the grid (CS-3). A small house gets more paper round
it, never smaller squares. A temple is a nave (an altar at the far end from
the door, pews in rows facing it), a hall a feast (a high table, long tables
down it), and nothing anywhere stands on anything else. Fires come lit.
"""
import math

import pytest

from test_scene_interior_furnishing import check_furnishing, pieces, sheet
from test_scene_interiors import APPEARANCE, library, outline_source, picture, settlement  # noqa: F401
from world.floorplan import interiors as kit_plan
from world import map_documents as docs, map_lighting, scene_interiors as interiors
from world import scene_projects as scenes
from world.map_objects import DEFAULT, geometry, transform_points


def turned(ring, degrees, about=(50, 50)):
    a = math.radians(degrees)
    cx, cy = about
    return [[cx + (x - cx) * math.cos(a) - (y - cy) * math.sin(a), cy + (x - cx) * math.sin(a) + (y - cy) * math.cos(a)]
            for x, y in ring]


def build(ring, kind, storeys='auto', at=None):
    source = outline_source(ring)
    source['geojson']['features'][0]['properties'] = {'kind': kind}
    if at is None:
        # A point inside it: the middle of its vertices, or of its first
        # corner's two neighbours (an L's middle may be on its inner corner).
        middle = [sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)]
        corner = [(ring[0][0] * 2 + ring[1][0] + ring[-1][0]) / 4, (ring[0][1] * 2 + ring[1][1] + ring[-1][1]) / 4]
        at = next(p for p in (middle, corner) if interiors._inside(p, ring))
    return interiors.plan(APPEARANCE, source, *at, storeys)


def wall_segments(built):
    height = sheet(built)
    for raw in built['objects']:
        item = {**DEFAULT, **raw}
        if item['name'] in ('Walls', 'Floor', 'Inner wall'):
            for points, _ in geometry(item, 1000, height):
                yield from zip(points, points[1:])


def off_grid(a, b):
    """Degrees a segment runs off the nearest grid line."""
    angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 90
    return min(angle, 90 - angle)


RECT = [[38, 42], [62, 42], [62, 56], [38, 56]]
ELL = [[35, 35], [65, 35], [65, 50], [50, 50], [50, 65], [35, 65]]
CROSS = [[44, 30], [56, 30], [56, 42], [70, 42], [70, 54], [56, 54], [56, 70], [44, 70], [44, 54], [30, 54],
         [30, 42], [44, 42]]


@pytest.mark.parametrize('degrees', [0, 7, 20, 38, 45, 61, 90, 133, 200])
@pytest.mark.parametrize('ring,kind', [(RECT, 'house'), (ELL, 'tavern'), (CROSS, 'temple')])
def test_every_wall_runs_along_the_grid_however_the_town_turned_it(ring, kind, degrees):
    built = build(turned(ring, degrees), kind, 1)
    segments = [(a, b) for a, b in wall_segments(built) if math.dist(a, b) > 1]
    assert segments
    assert max(off_grid(a, b) for a, b in segments) <= .5
    # And a door still stands in the wall's gap, turned with it.
    door = next({**DEFAULT, **raw} for raw in built['objects'] if raw['name'] == 'Door')
    assert min(abs(door['angle'] - q) for q in (-180, -90, 0, 90, 180)) <= .5
    check_furnishing(built)


@pytest.mark.parametrize('size', [(3, 3), (4.5, 5), (6, 4), (8, 6), (14, 9), (30, 22), (60, 40), (95, 70)])
def test_interiors_are_always_on_five_foot_squares(size):
    w, d = size
    ring = [[50 - w / 2, 50 - d / 2], [50 + w / 2, 50 - d / 2], [50 + w / 2, 50 + d / 2], [50 - w / 2, 50 + d / 2]]
    built = build(turned(ring, 23), 'house', 1)
    scene = built['scene']
    assert (scene['cell_size'], scene['unit']) == (5, 'ft')
    assert interiors.MIN_SHEET_SQUARES <= scene['columns'] <= interiors.MAX_SHEET_SQUARES
    # The sheet is its squares exactly, and the building fits on it.
    sheet_w, sheet_h = built['building']['sheet_m']
    assert sheet_w == pytest.approx(scene['columns'] * 5 * interiors.FEET, abs=.01)
    assert built['building']['width_m'] < sheet_w and built['building']['depth_m'] < sheet_h + .01


def test_a_small_house_gets_paper_not_two_foot_squares():
    built = build([[48, 47], [52, 47], [52, 52], [48, 52]], 'house', 1)
    assert built['scene']['cell_size'] == 5 and built['scene']['columns'] == interiors.MIN_SHEET_SQUARES


def nave(built):
    """The altar, the pews and the door, as middles in sheet units."""
    height = sheet(built)

    def middle(raw):
        return tuple(transform_points({**DEFAULT, **raw}, [[0, 0]], 1000, height)[0])
    altar = [({**DEFAULT, **raw}, middle(raw)) for raw in built['objects'] if raw['name'] == 'Altar']
    benches = [({**DEFAULT, **raw}, middle(raw)) for raw in built['objects'] if raw['name'] == 'Bench']
    door = next(middle(raw) for raw in built['objects'] if raw['name'] == 'Door')
    return altar, benches, door


@pytest.mark.parametrize('degrees', [0, 20, 110])
@pytest.mark.parametrize('ring,end_door', [(CROSS, True), ([[30, 40], [70, 40], [70, 58], [30, 58]], False),
                                           ([[41, 30], [59, 30], [59, 70], [41, 70]], True)])
def test_a_temple_is_a_nave_of_pews_facing_its_altar(ring, end_door, degrees):
    built = build(turned(ring, degrees), 'temple')
    check_furnishing(built)
    altar, benches, door = nave(built)
    assert len(altar) == 1 and len(benches) >= 8
    item, at = altar[0]
    # The nave runs square to the altar's long side, from the altar into the
    # temple: every pew is in front of it, none behind or beside it.
    side = (math.cos(math.radians(item['angle'])), math.sin(math.radians(item['angle'])))
    unit = (-side[1], side[0])
    if sum((p[0] - at[0]) * unit[0] + (p[1] - at[1]) * unit[1] for _, p in benches) < 0:
        unit = (-unit[0], -unit[1])
    along = [(p[0] - at[0]) * unit[0] + (p[1] - at[1]) * unit[1] for _, p in benches]
    per_m = 1000 / built['building']['sheet_m'][0]
    assert min(along) > kit_plan.PEW_FRONT_M * per_m
    # The altar stands at the end of the temple's length: a door at an end
    # faces it down the nave; a door in a long side opens onto the nave.
    door_along = (door[0] - at[0]) * unit[0] + (door[1] - at[1]) * unit[1]
    if end_door:
        assert door_along > max(along)
    # Every pew lies across the nave, parallel to the altar, in rows.
    for bench, _ in benches:
        assert abs(math.sin(math.radians(bench['angle'] - item['angle']))) < .02
    rows = sorted({round(t / per_m, 1) for t in along})
    assert len(rows) >= 3
    assert all(b - a == pytest.approx(kit_plan.PEW_ROW_M, abs=.15) for a, b in zip(rows, rows[1:]))
    # An aisle down the middle: no pew sits on the line from the altar.
    across = [abs((p[0] - at[0]) * side[0] + (p[1] - at[1]) * side[1]) for _, p in benches]
    assert min(across) > kit_plan.AISLE_M / 2 * per_m
    # Braziers flank the altar, and the altar and its fires are lit.
    assert sum(raw['kind'] == 'brazier' for raw in built['objects']) == 2
    assert {light['name'] for light in built['lights']} == {'Altar candles', 'Brazier'}


def test_a_great_hall_is_laid_out_by_purpose_across_its_whole_floor():
    # 27 by 32 m, two storeys: the audit's hall had seven pieces in a corner.
    hall = [[36, 34], [63, 34], [63, 66], [36, 66]]
    built = build(turned(hall, 12), 'hall')
    assert built['building']['storeys'] == 2
    for layer in ('base', 'floor-1'):
        check_furnishing(built, layer)
    placed = pieces(built)
    names = [(raw.get('group_names') or [raw['name']])[0] for raw in built['objects']
             if raw.get('layer', 'base') == 'base' and raw.get('group')]
    groups = {raw['group']: (raw.get('group_names') or [''])[0] for raw in built['objects']
              if raw.get('layer', 'base') == 'base' and raw.get('group')}
    tables = sum(name == 'Dining table and benches' for name in groups.values())
    assert tables >= 5 and 'Stone hearth' in names and 'Round table and stools' in names
    assert len(placed) >= 14
    # Spread over the floor: every quarter of the hall has furniture in it.
    xs = [p[0] for poly in placed.values() for p in poly]
    ys = [p[1] for poly in placed.values() for p in poly]
    mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    middles = [(sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)) for poly in placed.values()]
    assert {(x > mx, y > my) for x, y in middles} == {(False, False), (False, True), (True, False), (True, True)}
    floor = [p for raw in built['objects'] if raw['name'] == 'Floor' and raw.get('layer', 'base') == 'base'
             for p in geometry({**DEFAULT, **raw}, 1000, sheet(built))[0][0]]
    span = max(p[0] for p in floor) - min(p[0] for p in floor)
    assert max(xs) - min(xs) > .7 * span
    upstairs = {raw['group'] for raw in built['objects'] if raw.get('layer') == 'floor-1' and raw.get('group')}
    assert len(upstairs) >= 5


@pytest.mark.parametrize('kind,light', [('house', 'Hearth'), ('tavern', 'Hearth'), ('forge', 'Hearth'),
                                        ('keep', 'Brazier'), ('barn', 'Lantern'), ('market', 'Lantern')])
def test_each_kind_of_building_comes_with_its_own_lights(kind, light):
    built = build([[40, 42], [60, 42], [60, 56], [40, 56]], kind)
    names = [row['name'] for row in built['lights']]
    assert light in names and built['building']['lights'] == len(names)
    assert map_lighting.clean({'lights': built['lights']})['lights'] == built['lights']
    height = sheet(built)
    if light in ('Hearth', 'Brazier'):
        # A fire's light stands on the fire.
        fire = next(raw for raw in built['objects']
                    if (raw.get('group_names') or [raw['name']])[0] in ('Stone hearth', 'Brazier'))
        spot = next(row for row in built['lights'] if row['name'] == light)
        fires = [tuple(transform_points({**DEFAULT, **raw}, [[0, 0]], 1000, height)[0]) for raw in built['objects']
                 if (raw.get('group_names') or [raw['name']])[0] == (fire.get('group_names') or [fire['name']])[0]]
        assert min(math.dist((spot['x'] * 10, spot['y'] / 100 * height), f) for f in fires) < 40
    # A hearth reaches forty feet: the radius is that share of the sheet.
    feet = interiors.LIGHTS[{'Hearth': 'hearth', 'Brazier': 'brazier', 'Lantern': 'lantern'}[light]][2]
    spot = next(row for row in built['lights'] if row['name'] == light)
    assert spot['radius'] == pytest.approx(feet / (built['scene']['columns'] * 5) * 100, abs=.01)


def test_the_floor_is_locked_and_the_lights_reach_the_saved_interior(library):
    parent = scenes.create('Ashford', settlement_source=settlement(), image=picture(), request_id='a' * 32)
    made = interiors.create(parent['id'], 50, 50)
    appearance = docs.read_document(scenes.resolve(made['scene']['id']), 'composition')['settings']['appearance']
    floors = [item for item in appearance['objects'] if item['name'] == 'Floor']
    assert floors and all(item['locked'] for item in floors)
    assert [row['name'] for row in appearance['lighting']['lights']] == ['Hearth']
    # How dark it is stays the town's: lighting is off until the author (or
    # the time of day) turns it on.
    assert appearance['lighting']['enabled'] is False
    assert made['building']['lights'] == 1

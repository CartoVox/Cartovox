"""A sea journey door to door: the harbour approaches walked, the passage sailed.

Sailing time leaves out the overland approach to each port. The door-to-door
figure adds it back with the land travel model, so each land leg must be the
same journey an overland route between those cells is, and the whole must be
the sum of the legs and the passage the sailing estimate already shows.
"""
import json
from pathlib import Path

import numpy as np
import pytest

from world.travel import solve_travel_route


def _world(root, places):
    """Land each side of a sea from column 10 to 19, rough to the west."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    land = np.ones((18, 36), bool)
    land[:, 10:20] = False
    h, w = land.shape
    elevation = np.where(land, 100., -100.).astype(np.float32)
    # A ridge across the western approach, so the walk is not a straight line.
    elevation[6:11, 6] = 900.
    np.savez_compressed(root / 'world_data.npz', land=land, lake=np.zeros_like(land),
        elevation=elevation,
        biome_id=np.where(land, 6, 0).astype(np.int16),
        temp_annual=np.full(land.shape, 18., np.float32),
        temp_warmest=np.full(land.shape, 25., np.float32),
        temp_coldest=np.full(land.shape, 5., np.float32),
        precip_annual=np.full(land.shape, 1000., np.float32))
    rows = [{'row': r, 'col': c, 'lat': 90 - (r + .5) * 180 / h,
             'lon': -180 + (c + .5) * 360 / w, 'port': False, 'coast_distance_km': 500.}
            for r, c in places]
    (root / 'world_summary.json').write_text(json.dumps({'cradles': rows, 'secondary_centres': [],
        'towns': [], 'names': {'cities': {f'C{i+1}': f'Town {i+1}' for i in range(len(rows))}}}))
    (root / 'world_config.json').write_text(json.dumps({'radius_km': 1000., 'port_max_coast_km': 2000.}))
    return root


def _cell(point, shape=(18, 36)):
    lon, lat = point
    return (int((90 - lat) / 180 * shape[0]), int((lon + 180) / 360 * shape[1]) % shape[1])


def test_door_to_door_is_the_sum_of_its_legs_and_the_sailing_passage(tmp_path):
    root = _world(tmp_path, [(8, 4), (8, 24)])
    result = solve_travel_route(str(root), 'C1', 'C2', mode='ship')
    whole = result['door_to_door']
    assert [leg['kind'] for leg in whole['legs']] == ['land', 'sea', 'land']
    first, sea, last = whole['legs']
    # The passage is the sailing estimate, exactly as the result states it.
    assert (sea['distance_km'], sea['travel_days']) == (result['distance_km'], result['travel_days'])
    assert first['from'] == 'Town 1' and last['to'] == 'Town 2'
    assert all(leg['mode'] == 'foot' and leg['travel_days'] > 0 for leg in (first, last))
    assert whole['distance_km'] == pytest.approx(sum(leg['distance_km'] for leg in whole['legs']), abs=1e-9)
    assert whole['travel_days'] == pytest.approx(sum(leg['travel_days'] for leg in whole['legs']), abs=1e-9)
    # Each approach walks from the town to where the sea lane begins.
    approaches = result['endpoint_access']
    assert _cell(first['route']['coordinates'][0]) == (8, 4)
    assert first['route']['coordinates'][-1] == approaches[0]['route']['coordinates'][-1]
    assert last['route']['coordinates'][0] == approaches[1]['route']['coordinates'][-1]
    assert _cell(last['route']['coordinates'][-1]) == (8, 24)
    # A walked approach is never shorter than the shortest one to its quay.
    for leg, access in zip((first, last), approaches):
        assert leg['distance_km'] >= access['distance_km'] - 0.05


def test_each_land_leg_is_the_overland_journey_to_the_quay(tmp_path):
    root = _world(tmp_path, [(8, 4), (8, 24)])
    result = solve_travel_route(str(root), 'C1', 'C2', mode='ship', season='spring', profile='safer')
    first, _sea, last = result['door_to_door']['legs']
    quays = [_cell(first['route']['coordinates'][-2]), _cell(last['route']['coordinates'][1])]
    waters = [_cell(first['route']['coordinates'][-1]), _cell(last['route']['coordinates'][0])]
    # The same towns, with a third and fourth town standing on the quays.
    root = _world(tmp_path / 'quays', [(8, 4), (8, 24), *quays])
    from world.travel_geometry import TravelGrid
    grid = TravelGrid(36, 18, 1000.)
    for leg, ends, quay, water in zip((first, last), (('C1', 'C3'), ('C4', 'C2')), quays, waters):
        overland = solve_travel_route(str(root), *ends, mode='foot', season='spring', profile='safer')
        step = float(grid.great_circle_km(grid.xyz[quay], grid.xyz[water]))
        assert leg['distance_km'] == pytest.approx(overland['distance_km'] + step, abs=0.11)
        # The step onto the water is timed at the quay's going: flat open
        # ground in spring's mud here, a walker's 27 km a day slowed by 8%.
        assert leg['travel_days'] == pytest.approx(overland['travel_days'] + step * 1.08 / 27.0, abs=0.11)


def test_overland_journeys_carry_no_door_to_door_figure(tmp_path):
    root = _world(tmp_path, [(8, 4), (8, 7)])
    assert solve_travel_route(str(root), 'C1', 'C2', mode='foot')['door_to_door'] is None

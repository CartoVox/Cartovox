"""Travel's physical connections must survive the saved world's resolution."""
import json
from pathlib import Path

import numpy as np
import pytest

from world.travel import solve_travel_route


def saved_world(root, land, lake, places, *, port=False):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    h, w = land.shape
    np.savez_compressed(root / 'world_data.npz', land=land, lake=lake,
        elevation=np.where(land, 100., -100.).astype(np.float32),
        biome_id=np.where(land, 6, 0).astype(np.int16),
        temp_annual=np.full(land.shape, 18., np.float32),
        temp_warmest=np.full(land.shape, 25., np.float32),
        temp_coldest=np.full(land.shape, 5., np.float32),
        precip_annual=np.full(land.shape, 1000., np.float32))
    rows = [{'row': r, 'col': c, 'lat': 90 - (r + .5) * 180 / h,
             'lon': -180 + (c + .5) * 360 / w, 'port': port, 'coast_distance_km': 0. if port else 1e6}
            for r, c in places]
    (root / 'world_summary.json').write_text(json.dumps({'cradles': rows, 'secondary_centres': [],
        'towns': [], 'names': {'cities': {f'C{i+1}': f'Town {i+1}' for i in range(len(rows))}}}))
    (root / 'world_config.json').write_text(json.dumps({'radius_km': 1000.}))
    return root


def test_an_unreachable_globe_suggestion_preserves_explicit_errors(tmp_path):
    from studio_routes.world_actions import post_travel_route

    land = np.zeros((24, 48), dtype=bool)
    land[8:15, 8:16] = True
    land[8:15, 28:36] = True
    world = saved_world(tmp_path, land, np.zeros_like(land), [(11, 11), (11, 31)])
    body = {"start_id": "C1", "end_id": "C2", "mode": "foot"}
    automatic = post_travel_route("world", str(world), {**body, "suggested": True}, {})
    assert automatic.status == 200 and automatic.body == {"suggestion_unavailable": True}
    explicit = post_travel_route("world", str(world), body, {})
    assert explicit.status == 400
    assert explicit.body["error"] == "No route connects those places in this travel mode"
    invalid = post_travel_route("world", str(world),
                                {**body, "suggested": True, "end_id": "missing"}, {})
    assert invalid.status == 400 and invalid.body["error"] == "Unknown route endpoint"


def test_a_one_cell_strait_never_becomes_a_land_bridge(tmp_path):
    land = np.ones((720, 1440), bool)
    land[:, 0] = land[:, 720] = False
    root = saved_world(tmp_path, land, np.zeros_like(land), [(360, 718), (360, 722)])
    with pytest.raises(ValueError, match='No route connects'):
        solve_travel_route(str(root), 'C1', 'C2')


def test_a_one_cell_land_corridor_through_lakes_survives_routing(tmp_path):
    land = np.ones((720, 1440), bool)
    lake = np.zeros_like(land)
    lake[:, :4] = lake[:, 718:722] = True
    lake[360, 718:722] = False
    root = saved_world(tmp_path, land, lake, [(360, 710), (360, 730)])
    result = solve_travel_route(str(root), 'C1', 'C2')
    coordinates = result['route']['coordinates']
    cells = [(int((90 - lat) / 180 * 720), int((lon + 180) / 360 * 1440) % 1440)
             for lon, lat in coordinates]
    assert cells[0] == (360, 710) and cells[-1] == (360, 730)
    assert all(not lake[cell] for cell in cells)
    assert all(max(abs(a[0]-b[0]), min(abs(a[1]-b[1]), 1440-abs(a[1]-b[1]))) == 1
               for a, b in zip(cells, cells[1:]))


def test_land_endpoints_are_not_silently_moved_out_of_water(tmp_path):
    land = np.ones((12, 24), bool)
    land[5, 5] = False
    root = saved_world(tmp_path, land, np.zeros_like(land), [(5, 5), (5, 8)])
    with pytest.raises(ValueError, match='endpoint|settlement'):
        solve_travel_route(str(root), 'C1', 'C2')


def test_diagonally_touching_islands_do_not_establish_a_walking_crossing(tmp_path):
    land = np.zeros((12, 24), bool)
    land[5, 5] = land[6, 6] = True
    root = saved_world(tmp_path, land, np.zeros_like(land), [(5, 5), (6, 6)])
    with pytest.raises(ValueError, match='No route connects'):
        solve_travel_route(str(root), 'C1', 'C2')


def test_displayed_route_keeps_every_solved_bend():
    from world.sphere import Grid
    from world.travel_reading import _display_coordinates
    grid = Grid(1024, 512, 1000.)
    path = [(100 + i % 2, 100 + i) for i in range(600)]
    coordinates = _display_coordinates(grid, path)
    assert len(coordinates) == len(path)
    np.testing.assert_allclose(coordinates,
        [[float(grid.lon_deg[c]), float(grid.lat_deg[r])] for r, c in path], atol=1e-12, rtol=0)


def test_light_geometry_matches_spherical_cells_and_keeps_coordinate_views():
    from world.sphere import Grid
    from world.travel_geometry import TravelGrid
    full, light = Grid(72, 36, 3200.), TravelGrid(72, 36, 3200.)
    cells = np.array([(0, 0), (35, 71), (17, 35), (17, 71), (17, 0)])
    np.testing.assert_allclose(light.xyz[cells[:, 0], cells[:, 1]],
        full.xyz[cells[:, 0], cells[:, 1]], atol=2e-15)
    assert light.lat2d.strides[1] == 0 and light.lon2d_deg.strides[0] == 0
    assert light.great_circle_km(light.xyz[0, 0], -light.xyz[0, 0]) == pytest.approx(np.pi * 3200.)
    assert light.great_circle_km(light.xyz[17, 71], light.xyz[17, 0]) == pytest.approx(
        full.great_circle_km(full.xyz[17, 71], full.xyz[17, 0]), abs=1e-9)


@pytest.mark.parametrize('seed', [1, 7, 42])
def test_fastest_directed_route_matches_independent_exhaustive_relaxation(seed):
    # Bellman-Ford on a small spherical graph is independent of A*'s heuristic,
    # component labels and precomputed edge distances. Include cheaper-than-.5
    # road costs and strong current assistance, the old overestimate cases.
    from world.travel_geometry import TravelGrid
    from world.travel_ground import _astar, _edge_cost_km
    rng = np.random.default_rng(seed)
    shape = (6, 12)
    grid = TravelGrid(12, 6, 100.)
    mask = rng.random(shape) > .15
    start, goal = (2, 0), (3, 7)
    mask[start] = mask[goal] = True
    costs = rng.uniform(.18, 1.4, shape)
    u, v = rng.normal(size=shape), rng.normal(size=shape)
    distances = np.full(shape, np.inf)
    distances[start] = 0.
    for _ in range(mask.size - 1):
        updated = False
        for r, c in zip(*np.nonzero(mask)):
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    rr, cc = r + dr, (c + dc) % 12
                    if not (dr or dc) or not 0 <= rr < 6 or not mask[rr, cc]:
                        continue
                    if dr and dc and not (mask[r, cc] and mask[rr, c]):
                        continue
                    # Independent bearing and edge formula.
                    dl = grid.lon[cc] - grid.lon[c]
                    east = np.cos(grid.lat[rr]) * np.sin(dl)
                    north = np.cos(grid.lat[r]) * np.sin(grid.lat[rr]) - np.sin(grid.lat[r]) * np.cos(grid.lat[rr]) * np.cos(dl)
                    alignment = (u[r,c]*east + v[r,c]*north) / np.hypot(u[r,c],v[r,c]) / np.hypot(east,north)
                    km = grid.great_circle_km(grid.xyz[r,c], grid.xyz[rr,cc])
                    proposed = distances[r,c] + km * (costs[r,c]+costs[rr,cc]) / 2 * (1-.23*alignment)
                    if proposed < distances[rr,cc]:
                        distances[rr,cc], updated = proposed, True
        if not updated:
            break
    path, actual = _astar(mask, costs, grid, start, goal, u, v)
    assert actual == pytest.approx(distances[goal], rel=1e-12)
    assert actual == pytest.approx(sum(_edge_cost_km(grid,a,b,costs,u,v) for a,b in zip(path,path[1:])))


def test_an_explicit_diagonal_railway_can_bridge_water_without_enabling_walking():
    from world.transport_routing import NativeRouter
    mask = np.zeros((8,16), bool)
    mask[3,3] = mask[4,4] = True
    assert NativeRouter(mask,100.).solve(np.ones_like(mask,float),(3,3),(4,4)) is None
    assert NativeRouter(mask,100.,diagonal_links=mask).solve(np.ones_like(mask,float),(3,3),(4,4)) == [(3,3),(4,4)]


def test_currents_report_the_speed_change_actually_applied_to_elapsed_time():
    from world.travel_geometry import TravelGrid
    from world.travel_ground import _physical_edge_costs
    from world.travel_reading import _current_advantage, _wind_advantage
    grid = TravelGrid(24,12,100.)
    path = [(2,2),(2,3),(3,4)]
    cost = np.ones((12,24)); cost[2,3] = 2.
    u,v = np.zeros_like(cost),np.zeros_like(cost)
    for a,b in zip(path,path[1:]):
        u[a],v[a] = grid.bearing(a,b)
    assisted = _physical_edge_costs(grid,path,cost,u,v).sum()
    unaided = _physical_edge_costs(grid,path,cost).sum()
    reading = _current_advantage(path,u,v,'ship',24,grid=grid,cell_cost=cost)
    assert reading['estimated_speed_effect_pct'] == round((unaided/assisted-1)*100,1) == 29.9
    assert reading['applied_to_time'] is True
    wind = _wind_advantage(path,u,v,'ship',24,grid=grid)
    assert wind['estimated_speed_effect_pct'] is None and wind['applied_to_time'] is False
    calm = np.full_like(u,1e-12)
    assert _physical_edge_costs(grid,path,cost,calm,calm).sum() == pytest.approx(unaided)
    assert _current_advantage(path,calm,calm,'ship',24,grid=grid,cell_cost=cost)['estimated_speed_effect_pct'] == 0.
    mixed_path = [(5,4),(5,5),(5,6),(5,7)]
    mixed_cost = np.ones_like(cost); mixed_cost[mixed_path[-1]] = 100.
    for i,(a,b) in enumerate(zip(mixed_path,mixed_path[1:])):
        east,north = grid.bearing(a,b)
        u[a],v[a] = (1. if i<2 else -1.)*east,(1. if i<2 else -1.)*north
    mixed = _current_advantage(mixed_path,u,v,'ship',24,grid=grid,cell_cost=mixed_cost)
    assert mixed['mean_alignment'] > 0 and mixed['estimated_speed_effect_pct'] < 0
    assert mixed['interpretation'] == 'currents increase the estimated sailing time'
    u[path[0]] = np.nan
    with pytest.raises(ValueError,match='finite'):
        _current_advantage(path,u,v,'ship',24,grid=grid)


def test_exposure_uses_half_edges_and_actual_time_in_either_direction():
    from world.travel_reading import _exposure_runs
    # First/last half edges matter; time is not distance divided by a base pace.
    flags, km, days = [True,True,False,True], [10.,20.,30.], [1.,8.,3.]
    assert _exposure_runs(flags,km,days) == (35.,20.,5.)
    assert _exposure_runs(flags[::-1],km[::-1],days[::-1]) == (35.,20.,5.)


def test_supply_and_nautical_reports_use_the_solved_edge_days():
    from world.travel_geometry import TravelGrid
    from world.travel_reading import _supply_plan, _nautical_plan
    from world.travel_ground import _route_distance
    grid = TravelGrid(24,12,100.)
    path = [(5,5),(5,6),(5,7)]
    zeros = np.zeros((12,24))
    supplies = _supply_plan(path,grid,'foot',4,8.,np.full(zeros.shape,6),zeros,edge_days=[1.,7.])
    assert supplies['longest_dry_stretch_days'] == 8.
    assert supplies['water_required_for_dry_stretch_l'] == 4*4.5*8
    assert supplies['resupply_warning']
    # Deliberately place the start name nearest the end of the water route:
    # an embarkation endpoint must still remain at elapsed day zero.
    start = {'id':'A','name':'Start','row':5,'col':7,'port':True}
    end = {'id':'B','name':'End','row':5,'col':7,'port':True}
    sea = _nautical_plan(path,grid,zeros,np.full(zeros.shape,18.),zeros,zeros,zeros,
        {'places':[start,end],'_start':start,'_end':end},1,4,8.,_route_distance(grid,path),edge_days=[1.,7.])
    assert sea['longest_open_water_leg_days'] == sea['longest_port_interval_days'] == 8.
    assert sea['open_water_share'] == 1.
    assert [(p['id'],p['days_along_route']) for p in sea['port_calls']] == [('A',0.),('B',8.)]


def test_journal_allocates_distance_by_elapsed_time_even_with_nearby_places():
    from world.travel_geometry import TravelGrid
    from world.travel_reading import _journal
    from world.travel_ground import _edge_distances
    grid = TravelGrid(24,12,100.)
    path = [(5,5),(5,6),(5,7)]
    shape = (12,24)
    biome = np.full(shape,6)
    zeros,land = np.zeros(shape),np.ones(shape,bool)
    entries = _journal(path,grid,mode='foot',days=3.,biome=biome,elevation=zeros,
        rivers=zeros,realm=np.full(shape,-1),roads=zeros,runoff=np.ones(shape),land=land,
        places=[{'name':'A nearby town','row':5,'col':6}],factor=1,realm_name=str,edge_days=[.5,2.5])
    km = _edge_distances(grid,path)
    assert [entry['distance_km'] for entry in entries] == [round(km[0]+km[1]*.2,1),round(km[1]*.4,1),round(km[1]*.4,1)]
    assert sum(entry['distance_km'] for entry in entries) == pytest.approx(km.sum(),abs=.15)


def test_ship_route_retains_its_ground_approaches_and_rejects_a_lake_port(tmp_path):
    land = np.ones((18,36),bool)
    land[:,10:20] = False
    lake = np.zeros_like(land)
    root = saved_world(tmp_path,land,lake,[(8,9),(8,20)],port=True)
    result = solve_travel_route(str(root),'C1','C2',mode='ship')
    assert len(result['endpoint_access']) == 2
    assert all(row['distance_km'] > 0 and not row['included_in_travel_days'] for row in result['endpoint_access'])
    assert result['endpoint_access'][0]['route']['coordinates'][0] == pytest.approx([-85.,5.])
    lake[:,10:20] = True
    saved_world(tmp_path,land,lake,[(8,9),(8,20)],port=True)
    with pytest.raises(ValueError,match='marine shore access'):
        solve_travel_route(str(root),'C1','C2',mode='ship')


def test_travel_does_not_mutate_a_cached_historical_place(tmp_path):
    from types import SimpleNamespace
    from copy import deepcopy
    from world.travel_inputs import travel_places
    land = np.ones((12,24),bool)
    saved_world(tmp_path,land,np.zeros_like(land),[(5,5),(5,8)])
    places = {'C1':{'id':'C1','name':'Town','presence':'present','modes':['foot','rail'],'realm':'Original'}}
    prior = deepcopy(places)
    history = SimpleNamespace(metadata={'status':'accepted'},places=places,routes=[],place_facts=lambda _: {'realm':'Dated'})
    result = travel_places(str(tmp_path),year=10,_history=history)
    assert result['places'][0]['realm'] == 'Dated'
    assert places == prior

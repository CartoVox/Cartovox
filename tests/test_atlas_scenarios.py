"""Scenario controls must preserve geography, reachability and evidence limits."""
import io
import json

import numpy as np
import pytest
from PIL import Image

from world import atlas_scenarios as scenarios
from world import environment_maps
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map


@pytest.fixture
def saved(tmp_path):
    rows, cols = np.indices((24, 48))
    land = cols >= 24
    latitude = 90 - (rows + .5) * 180 / 24
    fields = dict(land=land, elevation=np.where(land, 400., -3000.),
                  temp_annual=30 - np.abs(latitude) * .65,
                  aridity=np.full(land.shape, 1.2),
                  canopy=np.full(land.shape, .5), ice_fraction=np.zeros(land.shape),
                  soil_fertility=np.full(land.shape, .8),
                  realm=np.where(land, np.where(cols > 35, 1, 0), -1))
    np.savez_compressed(tmp_path / "world_data.npz", **fields)
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371, "seed": 2}))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "cradles": [{"lat": 0, "lon": 20}], "towns": [{"lat": 20, "lon": 100}],
        "names": {"cities": {"C1": "Chosen origin", "t1": "Authored destination"},
                  "realms": {"C1": "First power", "C2": "Second power"}}}))
    return tmp_path, fields


def test_land_and_ocean_graphs_cannot_cut_a_diagonal_corner():
    mask = np.zeros((4, 8), bool)
    mask[1, 2] = mask[2, 3] = True
    seeds = np.zeros(mask.shape, bool); seeds[1, 2] = True
    distance, _ = scenarios.solve(mask, np.ones(mask.shape), seeds, 6371)
    assert distance[1, 2] == 0 and np.isinf(distance[2, 3])


def test_longitude_route_wraps_and_spherical_distance_scales_with_radius():
    mask = np.ones((12, 24), bool)
    seeds = np.zeros(mask.shape, bool); seeds[6, 0] = True
    distance, previous = scenarios.solve(mask, np.ones(mask.shape), seeds, 6371)
    doubled, _ = scenarios.solve(mask, np.ones(mask.shape), seeds, 12742)
    np.testing.assert_allclose(doubled, distance * 2)
    path = scenarios.path_to(previous, (6, 23))
    assert path == [(6, 0), (6, 23)]
    assert distance[6, 23] < distance[6, 12]


def test_graph_reduction_preserves_thin_land_and_water_barriers():
    land = np.zeros((240, 480), bool); land[:, 240] = True
    reduced, rows, cols = scenarios.graph_fields(dict(land=land, elevation=land * 100))
    assert reduced["all_ocean"].shape == (120, 240)
    assert not reduced["all_ocean"][:, cols[240]].any()
    land = ~land
    reduced, _, cols = scenarios.graph_fields(dict(land=land, elevation=land * 100))
    assert not reduced["all_land"][:, cols[240]].any()
    assert rows.shape == (240,) and cols.shape == (480,)


@pytest.mark.parametrize('view', ['human_migration', 'stone_age'])
def test_coastal_origins_snap_to_nearby_passable_land(saved, view):
    directory, small = saved
    fields = {key: np.repeat(np.repeat(value, 10, axis=0), 10, axis=1)
              for key, value in small.items()}
    fields['land'][:, 240] = False
    summary = {'cradles': [{'lat': 0, 'lon': 1.125}], 'names': {'cities': {'C1': 'Port'}}}
    (directory / 'world_summary.json').write_text(json.dumps(summary))
    result = scenarios.calculate(view, fields, str(directory), 6371, 'C1')
    assert np.isfinite(result[view + '_index']).any()
    assert np.isnan(result[view + '_index'][~fields['land']]).all()


def test_tiny_realm_still_seeds_influence_on_its_continent(saved):
    directory, small = saved
    fields = {key: np.repeat(np.repeat(value, 15, axis=0), 15, axis=1)
              for key, value in small.items()}
    fields['realm'][:] = -1
    fields['realm'][179:182, 400:403] = 7
    result = scenarios.calculate('spheres_of_influence', fields, str(directory), 6371, '7')
    assert np.isfinite(result['spheres_of_influence_index']).any()


def test_origin_with_no_passable_land_nearby_has_readable_failure(saved):
    directory, fields = saved
    (directory / 'world_summary.json').write_text(json.dumps({'cradles': [{'lat': 0, 'lon': -90}]}))
    with pytest.raises(ValueError, match='Origin unreachable.*nearby land'):
        scenarios.calculate('human_migration', fields, str(directory), 6371, 'C1')
    from studio_routes.world_map_reads import get_dynamic_map
    response = get_dynamic_map('scenario', str(directory), {'view': ['human_migration'], 'origin': ['C1']}, {})
    assert response.status == 400
    assert 'Origin unreachable' in response.body['error']


def test_seed_snapping_wraps_longitude_and_has_a_bounded_radius():
    land = np.zeros((12, 24), bool)
    land[0, -1] = True
    seeds = np.zeros_like(land)
    seeds[0, 0] = True
    assert scenarios.snap_seeds(land, seeds)[0, -1]
    seeds[:] = False
    seeds[-1, 0] = True
    assert not scenarios.snap_seeds(land, seeds).any()


def test_origin_controls_use_names_and_change_reach_without_changing_canon(saved):
    directory, fields = saved
    before = {name: path.read_bytes() for name, path in
              (("data", directory / "world_data.npz"), ("summary", directory / "world_summary.json"))}
    spec = dynamic_map_spec(str(directory), "human_migration")
    assert spec["parameters"][0]["options"][0] == {"key": "C1", "label": "Chosen origin"}
    assert not spec["scenario_contract"]["dated_history"]
    first = scenarios.calculate("human_migration", fields, str(directory), 6371, "C1")
    second = scenarios.calculate("human_migration", fields, str(directory), 6371, "t1")
    assert not np.array_equal(first["human_migration_index"], second["human_migration_index"], equal_nan=True)
    assert np.isnan(first["human_migration_index"][~fields["land"]]).all()
    assert len(first["atlas_routes"]) >= 2
    a = render_dynamic_map(str(directory), "human_migration", origin="C1")
    b = render_dynamic_map(str(directory), "human_migration", origin="t1")
    assert a != b
    with Image.open(io.BytesIO(a)) as image:
        assert image.size == (48, 24)
    with pytest.raises(ValueError, match="origin must be"):
        render_dynamic_map(str(directory), "human_migration", origin="invented")
    assert (directory / "world_data.npz").read_bytes() == before["data"]
    assert (directory / "world_summary.json").read_bytes() == before["summary"]


@pytest.mark.parametrize("summary", ["{}", "[]"])
def test_origin_scenarios_are_unavailable_without_settlements(saved, summary):
    directory, _ = saved
    (directory / "world_summary.json").write_text(summary)
    assert dynamic_map_spec(str(directory), "human_migration") is None
    assert dynamic_map_spec(str(directory), "stone_age") is None
    assert dynamic_map_spec(str(directory), "bird_migration") is not None


def test_bronze_requires_both_copper_and_tin_and_iron_requires_iron(saved, monkeypatch):
    directory, fields = saved
    deposits = [{"mineral": "copper", "lat": 0, "lon": 20}]
    monkeypatch.setattr("world.deposits.world_deposits", lambda *a, **k: {"deposits": deposits})
    def values(view):
        return scenarios.calculate(view, fields, str(directory), 6371, "C1")[view + "_index"]
    assert np.nanmax(values("stone_age")) > 0
    assert np.nanmax(values("bronze_age")) == 0
    assert np.nanmax(values("iron_age")) == 0
    deposits.append({"mineral": "tin", "lat": 0, "lon": 20})
    assert np.nanmax(values("bronze_age")) > 0
    deposits.append({"mineral": "iron", "lat": 0, "lon": 20})
    assert np.nanmax(values("iron_age")) > 0


def test_influence_can_cross_a_border_without_reassigning_ownership(saved):
    directory, fields = saved
    before = fields["realm"].copy()
    values = scenarios.calculate("spheres_of_influence", fields, str(directory), 6371, "0")["spheres_of_influence_index"]
    assert np.all(values[fields["realm"] == 0] == 1)
    assert np.nanmax(values[fields["realm"] == 1]) > 0
    assert np.nanmax(values[fields["realm"] == 1]) < 1
    np.testing.assert_array_equal(fields["realm"], before)


@pytest.mark.parametrize("view", ["bird_migration", "whale_migration"])
def test_migration_direction_reverses_and_no_habitat_means_no_route(saved, view):
    directory, fields = saved
    spring = scenarios.calculate(view, fields, str(directory), 6371, season="spring")
    autumn = scenarios.calculate(view, fields, str(directory), 6371, season="autumn")
    assert spring["atlas_routes"]
    assert autumn["atlas_routes"] == [list(reversed(route)) for route in spring["atlas_routes"]]
    for route in spring["atlas_routes"]:
        assert route[-1][0] > route[0][0]
        if view == "whale_migration":
            for lat, lon in route:
                assert not fields["land"][scenarios.cells(lat, lon, fields["land"].shape)]
    fields["temp_annual"][:] = -20
    assert not scenarios.calculate(view, fields, str(directory), 6371)["atlas_routes"]


def test_whale_route_cannot_connect_across_a_continental_barrier(saved):
    directory, fields = saved
    # Full latitude belt splits tropical from higher-latitude water in both hemispheres.
    fields["land"][7, :] = fields["land"][16, :] = True
    fields["elevation"][fields["land"]] = 400
    assert not scenarios.calculate("whale_migration", fields, str(directory), 6371)["atlas_routes"]


def test_biogeographic_regions_wrap_but_do_not_join_opposite_poles():
    land = np.zeros((12, 24), bool)
    land[0, :2] = land[0, -2:] = land[-1, :2] = True
    fields = dict(land=land, elevation=np.zeros(land.shape),
                  temp_annual=np.full(land.shape, 20), aridity=np.ones(land.shape))
    result, categories = scenarios.biogeographic_regions(fields)
    assert result[0, 0] == result[0, -1]
    assert result[0, 0] != result[-1, 0]
    assert len(categories) == 2 and not result[~land].any()


def test_bioluminescence_excludes_land_and_separates_water_column_from_surface(saved):
    _, fields = saved
    result = environment_maps.calculate("bioluminescence", fields)
    assert np.isnan(result["biolum_surface"][fields["land"]]).all()
    assert np.all(result["biolum_deep"][~fields["land"]] == 1)
    fields["ice_fraction"][:] = 1
    result = environment_maps.calculate("bioluminescence", fields)
    assert np.nanmax(result["biolum_surface"]) == 0


def test_arrows_do_not_draw_a_false_route_across_the_middle_of_the_map():
    image = Image.new("RGB", (720, 360), "black")
    scenarios.draw_routes(image, [[(0, 179), (0, -179)]], 1)
    assert not np.asarray(image)[:, 100:600].any()


@pytest.mark.parametrize('shape', [(1, 1), (1, 2), (2, 1)])
@pytest.mark.parametrize('passable', [False, True])
def test_single_row_column_and_cell_graphs_remain_bounded(shape, passable):
    ground = np.full(shape, passable, dtype=bool)
    seed = np.zeros(shape, dtype=bool)
    seed[0, 0] = True
    reduced, rows, cols = scenarios.graph_fields({'land': ground})
    np.testing.assert_array_equal(reduced['land'], ground)
    assert len(rows) == shape[0] and len(cols) == shape[1]
    distance, previous = scenarios.solve(ground, np.ones(shape), seed, 6371)
    assert distance.shape == previous.shape == shape
    if passable:
        assert np.isfinite(distance).all() and distance[0, 0] == 0
        for destination in np.ndindex(shape):
            route = scenarios.path_to(previous, destination)
            assert route[0] == (0, 0) and route[-1] == destination
            assert len(route) <= ground.size
    else:
        assert np.isinf(distance).all() and (previous == -9999).all()

"""A flat world's peoples published and read (world/flat_publish.py;
docs/design/flat-worlds.md section 11)."""

import dataclasses
import json
import math
import os
import shutil

import numpy as np
import pytest

from world.config import PlanetConfig


def _cfg(folder, **kw):
    # The smallest size the saved config keeps, so a rebuild reads the same grid.
    values = dict(width=180, height=90, world_shape="flat", seed=5, out_dir=str(folder))
    values.update(kw)
    return PlanetConfig(**values)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from world.flat_world import build
    root = tmp_path_factory.mktemp("flat-publish")
    cfg = _cfg(root / "flat-one")
    lines = []
    summary = build(cfg, log_callback=lines.append)
    return cfg, str(root), cfg.out_dir, summary, lines


def _read(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8") as handle:
        return json.load(handle)


def test_the_build_publishes_places_realms_routes_names_and_lore(built):
    _cfg_, _root, folder, summary, lines = built
    saved = _read(folder, "world_summary.json")
    names = saved["names"]
    assert saved["cradles"] and saved["secondary_centres"] and saved["towns"]
    assert names["world"] and saved["world_name"] == names["world"]
    for index, _rec in enumerate(saved["cradles"], 1):
        assert names["cities"][f"C{index}"] and names["realms"][f"C{index}"]
    with np.load(os.path.join(folder, "world_data.npz")) as data:
        realm = data["realm"]
        land = data["land"].astype(bool)
        for name in ("suitability", "realm_growth_km", "fantasy_id"):
            assert data[name].shape == land.shape, name
    assert (realm[land] >= 0).mean() > 0.3 and not (realm[~land] >= 0).any()
    for name in ("name_registry.json", "name_sites.json", "world_names.generated.json",
                 "world_features.geojson", "world_lore.json", "provinces.json"):
        assert os.path.isfile(os.path.join(folder, name)), name
    transport = _read(folder, "transport_source.json")
    assert transport["grid"]["plane"]["cell_km"] > 0
    assert len(transport["settlement"]["roads"]) == saved["peoples"]["roads"]
    lore = saved["lore"]
    assert len(lore["realms"]) == saved["peoples"]["realms"] and lore["religions"]
    # The lore says where a people lives by the part of the sheet, never a latitude.
    prose = json.dumps(lore["cultures"])
    assert "of the world" in prose and "° north" not in prose and "° south" not in prose
    # The impossible layer on the sheet: named places of power, their ground
    # in the archive, and the lore placing them in km.
    if names.get("powers"):
        with np.load(os.path.join(folder, "world_data.npz")) as data:
            assert (data["fantasy_id"] > 0).any()
        located = [place.get("location") for place in lore.get("places_of_power") or []]
        assert located and all("km" in str(where) and "°" not in str(where) for where in located)
    assert os.path.isfile(os.path.join(folder, "maps", "realms.png"))
    assert summary["flat_world"]["peoples"]["counts"]["capitals"] == len(saved["cradles"])
    assert any("realms' histories" in line for line in lines)


def test_routes_are_measured_straight_across_the_sheet(built):
    from types import SimpleNamespace
    from world.measurements import route_length_km
    from world.flat_library import saved_grid
    _cfg_, _root, folder, _summary, _lines = built
    grid = saved_grid(folder)
    path = np.array([[10, 10], [11, 11], [11, 12], [14, 16]])
    expected = (math.sqrt(2) + 1 + 5) * grid.cell_km
    assert route_length_km(grid, path) == pytest.approx(expected)
    torus = SimpleNamespace(plane=True, wraps=True, w=20, h=10, cell_km=10.0, radius_km=1.0)
    assert route_length_km(torus, np.array([[0, 0], [0, 19]])) == pytest.approx(10.0)


def test_the_readers_open_on_the_peoples(built):
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_read import WORLD_READ_ROUTES
    from world.flat_library import cell, geojson, places
    from world.gazetteer import build_gazetteer_entry
    _cfg_, root, folder, _summary, _lines = built
    saved = _read(folder, "world_summary.json")
    capital = saved["cradles"][0]
    with np.load(os.path.join(folder, "world_data.npz")) as data:
        h, w = data["land"].shape
    lat = 90.0 - (capital["row"] + 0.5) * 180.0 / h
    lon = -180.0 + (capital["col"] + 0.5) * 360.0 / w
    people = cell(folder, lat, lon)["civilization"]
    assert people["settlement"]["id"] == "C1"
    assert people["realm"] == saved["names"]["realms"]["C1"]
    assert people["nearest_settlement"]["distance_km"] == 0
    found = places(folder)["entries"]
    towns = [entry for entry in found if entry["kind"] == "cities"]
    assert len(towns) == len(saved["cradles"]) + len(saved["secondary_centres"]) + len(saved["towns"])
    assert all("x_km" in entry for entry in found)
    document = geojson(folder)
    kinds = {feature["properties"]["kind"] for feature in document["features"]}
    assert {"realm", "road", "place"} <= kinds
    sheet_w, sheet_h = saved["planet"]["sheet_km"]
    for feature in document["features"]:
        if feature["properties"]["kind"] == "place":
            x, y = feature["geometry"]["coordinates"]
            assert abs(x) <= sheet_w / 2 and abs(y) <= sheet_h / 2
    json.dumps(document, allow_nan=False)
    # The gazetteer says where a town is in km from the sheet's middle.
    entry = build_gazetteer_entry(folder, "cities:C1")
    where = next(fact for section in entry["sections"] for fact in section["facts"]
                 if fact["label"] == "Where")
    assert "km" in where["value"] and "°" not in where["value"]
    world_id = os.path.basename(folder)
    for tail in ("gazetteer", "lore-map", "map-names", "name-forge"):
        assert intercept("world_read", WORLD_READ_ROUTES, f"/api/worlds/{world_id}/{tail}",
                         None, root) is None, tail


def test_a_rebuild_keeps_the_places_and_the_authors_names(built, tmp_path):
    from world.flat_world import build
    from world.manifest import atomic_write_json
    from world.naming import choose_name
    cfg, _root, folder, _summary, _lines = built
    copy = tmp_path / "rebuilt"
    shutil.copytree(folder, copy)
    before = _read(copy, "world_summary.json")
    choose_name(str(copy), "cities:t3", "Authorsford", True)
    # A mark across the sheet from the town the author named.
    town = before["towns"][2]
    with np.load(os.path.join(copy, "world_data.npz")) as data:
        width = data["land"].shape[1]
    sheet_w, sheet_h = before["planet"]["sheet_km"]
    x = 0.4 * sheet_w if town["col"] < width / 2 else -0.4 * sheet_w
    atomic_write_json(os.path.join(copy, "overrides.json"), {"flat_sculpt": [
        {"mode": "raise", "x_km": x, "y_km": 0.3 * sheet_h, "radius_km": 200, "amount_m": 400}]})
    lines = []
    build(dataclasses.replace(cfg, out_dir=str(copy)), log_callback=lines.append)
    after = _read(copy, "world_summary.json")
    old, new = before["names"]["cities"], after["names"]["cities"]
    kept = sum(1 for key, name in old.items() if new.get(key) == name)
    assert kept >= 0.9 * len(old)
    assert new["t3"] == "Authorsford"
    assert after["names"]["world"] == before["names"]["world"]
    assert any("names kept where their places stayed" in line for line in lines)


def test_name_continuity_measures_straight_on_a_sheet_only():
    from world import name_continuity
    from world.planar_grid import PlanarGrid
    a, b = [0.0, 0.0], [0.0, 36.0]
    globe = name_continuity._km(a, b, 6371.0)
    assert globe == pytest.approx(6371.0 * math.radians(36.0))
    sheet = PlanarGrid(100, 50, 40.0)
    with name_continuity.on_sheet(sheet):
        # A tenth of the frame's width is a tenth of the sheet's 4,000 km.
        assert name_continuity._km(a, b, 6371.0) == pytest.approx(400.0)
    assert name_continuity._km(a, b, 6371.0) == pytest.approx(globe)
    torus = PlanarGrid(100, 50, 40.0, edge="wrap")
    with name_continuity.on_sheet(torus):
        assert name_continuity._km([0.0, -170.0], [0.0, 170.0], 1.0) == pytest.approx(222.2, abs=0.1)


def test_the_impossible_layer_reads_the_sheet():
    from types import SimpleNamespace
    from world.fantasy import Fantasy
    from world.planar_grid import PlanarGrid
    grid = PlanarGrid(60, 40, 50.0)
    cfg = SimpleNamespace(seed=3, leyline_max_km=1.0e9)
    shape = (grid.h, grid.w)
    fant = Fantasy(grid, cfg, np.zeros(shape), np.ones(shape, bool), None, None, None, None,
                   None, None, np.random.default_rng(1))
    row, col = 20, 30
    blob = fant._blob(grid.xyz[row, col], 400.0, warp_km=0.0)
    # Round about its anchor in straight km, and nothing far across the sheet.
    assert blob[row, col] == pytest.approx(1.0)
    assert blob[row, col + 4] == pytest.approx(blob[row - 4, col], abs=1e-9)
    assert not blob[:, :10].any()
    distance = fant._dist_from((row, col))
    assert distance[row, col + 3] == pytest.approx(150.0)
    fant.regions = [{"lat": 0.0, "lon": 0.0}, {"lat": 45.0, "lon": 90.0}]
    line = fant._leylines()[0]
    assert line[0].tolist() == [0.0, 0.0] and line[-1].tolist() == [45.0, 90.0]



def build_sheet_waterworks(folder):
    from world import flat_world
    cfg = _cfg(folder)
    os.makedirs(cfg.out_dir, exist_ok=True)
    # Two shores opposite one another and the banks of a river on seed 5.
    draws = []
    for kind, points in (('dam', [[35.7692, 47.5962], [45.0, 47.5962]]),
                         ('canal', [[-98.0769, 12.9808], [-88.8462, 12.9808]])):
        draws.append(dict(id='edit_sheet_'+kind, domain='settlement', action='draw', feature_type=kind,
                          lon=points[0][0], lat=points[0][1], points=points))
    with open(os.path.join(cfg.out_dir, 'overrides.json'), 'w') as handle:
        json.dump({'feature_removals': draws}, handle)
    flat_world.build(cfg, log_callback=lambda _line: None)
    return cfg


def test_dam_and_canal_are_published_on_the_flat_sheet(tmp_path):
    from world import dams
    cfg = build_sheet_waterworks(tmp_path / 'flat')
    dam = dams.saved_dams(cfg.out_dir)[0]
    assert dam['status'] == 'applied' and dam['reservoir_cells'] == 3
    assert len(dam['flow']['before_m3s']) == 12
    summary = _read(cfg.out_dir, 'world_summary.json')
    places = {(p['row'], p['col']) for key in ('cradles', 'secondary_centres', 'towns') for p in summary[key]}
    assert places.isdisjoint(map(tuple, dam['reservoir']))
    assert _read(cfg.out_dir, 'canals.json')['canals'][0]['status'] == 'applied'
    assert {op['id'] for op in summary['feature_edits']['settlement'] if op['status'] == 'applied'} >= {
        'edit_sheet_dam', 'edit_sheet_canal'}

"""ES-1, from authoritative saved seats and route records to dated freight."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import zipfile

import numpy as np
import pytest

from tests.test_history_transport import modern_world
from world import trade_ground as survey
from world.field_source import MemoryFieldSource
from world.frames import LAEAFrame
from world.history_engine import RunParams, Stopped
from world.trade_exchange import Links, ROLES, exchange, fund, renew, role
from world.trade_history import TradeEngine, simulate
from world.transport_facts import write_transport_source

PARAMS = {"span": 100, "start_year": 150}
SEED = 17


def richer_world(tmp_path):
    folder = modern_world(tmp_path)
    with np.load(folder/"world_data.npz") as data:
        arrays = dict(data)
    for i, name in enumerate(("canopy", "resource_precious", "resource_iron", "resource_coal")):
        arrays[name] = np.random.default_rng(i).random(arrays["land"].shape, dtype=np.float32)**3
    np.savez_compressed(folder/"world_data.npz", **arrays)
    return folder


def snapshot(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).digest() for p in folder.rglob("*") if p.is_file()}


def test_real_seats_and_saved_routes_repeat_across_input_order_resume_and_cancellation(tmp_path, monkeypatch):
    root = richer_world(tmp_path)
    before = snapshot(root)
    first = simulate(root, PARAMS, SEED)
    assert snapshot(root) == before
    assert json.loads(json.dumps(first, allow_nan=False)) == first
    assert len(first["yearly_digests"]) == 100
    assert {e[2] for e in first["edges"]} >= {2, 3}
    towns = {r["id"]: r for r in first["final"]["towns"]}
    assert towns["C1"]["name"] == "SeatA" and towns["t1"]["name"] == "Town1"
    assert any(t["founded"] is not None for t in towns.values())
    assert first["max_relative_error"] < 1e-9
    assert first["changes"][0]["year"] == 150
    record = root/"world_lore.json"
    lore = json.loads(record.read_text())
    lore["realms"].reverse()
    record.write_text(json.dumps(lore))
    routes = survey.hg.history_routes
    monkeypatch.setattr(survey.hg, "history_routes", lambda *a, **kw: list(reversed(routes(*a, **kw))))
    assert simulate(root, PARAMS, SEED, resume_digests=first["yearly_digests"][:36]) == first
    with pytest.raises(ValueError, match="no longer matches"):
        simulate(root, PARAMS, SEED+1, resume_digests=first["yearly_digests"])
    with pytest.raises(Stopped):
        simulate(root, PARAMS, SEED, stop=lambda: True)


def test_one_ledger_every_year_and_bounded_reserves(tmp_path):
    g = survey.survey(richer_world(tmp_path))
    engine = TradeEngine(g, SEED, RunParams.read(PARAMS))
    assert engine.seat_name(engine.realms[0]["capital"]) == "SeatA"
    assert engine.realms[0]["culture_id"] == "culture_1"
    assert np.any(engine.stock[3:])
    for year in range(150, 250):
        previous = engine.stock.copy()
        stores = np.vstack((engine.food_store, engine.stores))
        engine.tick(year)
        book = engine.accounts
        assert np.all(engine.stock >= 0) and np.all(engine.stock <= engine.ceiling)
        assert np.all(engine.stock[3:] <= previous[3:])
        assert np.all(engine.last_sources[1] <= previous[1])
        np.testing.assert_allclose(book["opening"], stores, atol=1e-7)
        np.testing.assert_allclose(book["closing"][0], engine.food_store)
        np.testing.assert_allclose(book["net_transfer"].sum(axis=1), 0, atol=1e-6)
        np.testing.assert_allclose(book["opening"]+book["production"]+book["net_transfer"],
                                   book["consumed"]+book["discarded"]+book["closing"], atol=1e-7)
        for key in ("production", "consumed", "unmet", "closing", "discarded"):
            assert np.all(book[key] >= 0)
            np.testing.assert_array_equal(engine.last_food[key], book[key][0])
    assert engine.stock[3:].sum() < engine.ceiling[3:].sum()


def test_finite_renewal_and_one_withdrawal():
    stock, taken = renew(np.array([3.]), np.array([10.]), np.array([7.]), .2)
    assert taken[0] == 3 and stock[0] == 2
    assert renew(stock, np.array([10.]), np.array([0.]), .2)[0][0] == pytest.approx(3.6)
    assert renew(stock, np.array([10.]), np.array([7.]), 0.)[0][0] == 0
    with pytest.raises(ValueError):
        renew(stock, stock, stock, 1.1)


def link(mode):
    return Links([(0, 1)], np.array([50.]), np.array([mode]), np.array([mode == 2]),
                 np.zeros(1), np.array([False]))


def test_fuel_failure_disconnection_and_shared_route_capacity():
    rail = link(3)
    full = np.array([10., 10.])
    empty = np.zeros(2)
    own = np.zeros(2, int)
    assert rail.capacity(own, empty, full, 3, full)[1][0] == 0
    assert rail.capacity(own, full, full, 3, full)[1][0] > 0
    assert link(0).capacity(np.array([0, 1]), full, full, 3, full)[1][0] == 0
    assert not fund(np.array([0, 0]), np.array([1, 2]), full, np.array([8., 5., 5.]))[0].any()
    production = np.tile([100., 0., 0.], (5, 1))
    need = np.tile([0., 100., 100.], (5, 1))
    for capacity in (0., 10.):
        result, flow = exchange(production*0, production, need, need, rail.a, rail.b,
                                np.ones(1), np.array([capacity]))
        assert abs(flow).sum() == pytest.approx(capacity)
        assert not result["consumed"][:, 2].any()
        assert result["unmet"][:, 1].sum() == pytest.approx(500-capacity)


def test_thresholds_technology_and_upkeep():
    links = link(0)
    rich = np.full(2, 20.)
    for year in range(3):
        links.reinforce(np.ones(1), np.ones(1), 0, rich, rich, rich)
        assert links.mode[0] == int(year == 2)
    links.reinforce(np.ones(1), np.ones(1), 2, rich, rich*0, rich)
    assert links.mode[0] == 1
    links.reinforce(np.ones(1), np.ones(1), 2, rich, rich, rich)
    assert links.mode[0] == 1
    for _ in range(2):
        links.reinforce(np.ones(1), np.ones(1), 2, rich, rich, rich)
    assert links.mode[0] == 3
    assert not links.capacity(np.ones(2), rich, rich*0, 3, rich)[1].any()
    for year in range(5):
        links.reinforce(np.zeros(1), np.ones(1), 2, rich, rich, rich)
        assert links.mode[0] == (3 if year < 4 else 0)


def test_nine_roles_have_one_precedence_and_need_evidence():
    keys = "capital port transfer checkpoint frontier extraction processing market stage".split()
    assert [role(**dict.fromkeys(keys[i:], True)) for i in range(len(keys))] == list(ROLES)
    assert role() is None


def test_only_connected_fed_unpinned_town_can_split(tmp_path, monkeypatch):
    g = survey.survey(modern_world(tmp_path))
    e = TradeEngine(g, SEED, RunParams.read(PARAMS))
    capital = e.realms[0]["capital"]
    seat = next(p for p in e.parcels_of(0).tolist() if p != capital and e.seat_town(p))
    e.last_food = {"unmet": np.zeros(e.P)}
    e.activity[seat] = 4
    e.dcap[e.parcels_of(0)] = 1
    e.dcap[seat] = 2*e.comfort_km
    e.realms[0]["stability"] = 0.
    monkeypatch.setattr(e, "_nearest_seat", lambda ps, seats: (ps == seat).astype(int))
    far = next(p for p in e.parcels_of(0) if p != seat and p not in g.neighbours[seat])
    assert not e._allow_secession(0, seat, np.array([seat, far]), 150)
    rng = SimpleNamespace(random=lambda: 0.)
    e.pins = [dict(kind="settlement_endures", realm=None, settlement=e.seat_town(seat)["id"])]
    e._secession(150, rng, e._sums())
    assert e.owner[seat] == 0
    e.pins = [dict(kind="realm_endures", realm=e.realms[0]["id"])]
    e._secession(150, rng, e._sums())
    assert e.owner[seat] == 0
    e.pins.clear()
    e._secession(150, rng, e._sums())
    assert e.owner[seat] != 0 and e.owner[capital] == 0
    assert e.realms[e.owner[seat]]["origin"] == "secession"


def test_region_round_trip_near_date_line_with_local_road(tmp_path, monkeypatch):
    root = modern_world(tmp_path)
    frame = LAEAFrame(70, 179, 10, 100, 80, 3400)
    land = np.ones(frame.shape, bool)
    source = MemoryFieldSource(dict(land=land, realm=land.astype(int)*0,
                                    suitability=.8*land, elevation=land*50.), frame)
    class Region(survey.tg.Geometry):
        kind = "region"
        world_dir = str(root)
        def field_names(self, owner_field):
            return ("land", "realm") if owner_field else ("land",)
        def bands(self, names, rows, cols, block_rows):
            for i in range(*rows, block_rows):
                j = min(rows[1], i+block_rows)
                yield i, j, source.fields(names, window=(slice(i,j),slice(*cols)))
        def row_area_km2(self, rows):
            return np.full(np.shape(rows), frame.cell_km**2)
    geo = Region()
    geo.frame, geo.source = frame, source
    monkeypatch.setattr(survey.tg, "open_geometry", lambda obj, scope: obj if isinstance(obj, Region) else geo)
    points = [[.2, .5], [.8, .5]]
    def people(folder, rid, level, build_missing):
        assert (rid, level, build_missing) == ("delta", "fine", False)
        return dict(places=[dict(id=f"local{i}", name=f"Town <{i}>", at=p, suitability=.8)
                            for i, p in enumerate(points)], roads=[dict(id="across", path=points)])
    monkeypatch.setattr(survey.region_peoples, "read", people)
    result = simulate(root, PARAMS, SEED, region=("delta", "fine"))
    towns = {r["id"]: r for r in result["final"]["towns"]}
    for i, point in enumerate(points):
        lon, lat = towns[f"local{i}"]["at"]
        assert frame.fractions(lat, lon) == pytest.approx(point)
    assert any(row[2] == 1 for row in result["edges"])
    assert result["region"] == ["delta", "fine"]


def test_oversized_globe_refused_before_field_decode(tmp_path, monkeypatch):
    root = modern_world(tmp_path)
    survey.admit((8192, 16384))
    monkeypatch.setattr(survey.tg, "open_geometry", lambda *_: SimpleNamespace(
        world_dir=str(root), h=8192, w=16385))
    with pytest.raises(ValueError, match="smaller"):
        survey.survey(root)


@pytest.mark.skipif(not os.environ.get("CVX_TRADE_BUDGET"), reason="opt-in isolated RSS and wall time")
@pytest.mark.parametrize("width,seconds,mib", [(512, 10, 256), (4096, 45, 768), (16384, 180, 1536)])
def test_saved_grid_budgets(tmp_path, width, seconds, mib):
    root = richer_world(tmp_path)
    height = width//2
    path = root/"world_summary.json"
    summary = json.loads(path.read_text())
    for key in ("cradles", "towns"):
        for t in summary[key]:
            t.update(row=int(height*(90-t["lat"])/180), col=int(width*(t["lon"]+180)/360))
    path.write_text(json.dumps(summary))
    points = [[t["row"], t["col"]] for t in summary["cradles"][:2]]
    transport = SimpleNamespace(roads=[], sea_lanes=[points], sea_lane_roles=[["C1", "C2"]],
                                railways=[points], railway_ends=[["C1", "C2"]])
    grid = SimpleNamespace(h=height, w=width, radius_km=summary["planet"]["radius_km"])
    write_transport_source(root, transport, grid, summary["names"])
    with np.load(root/"world_data.npz") as data:
        fields = dict(data)
    with zipfile.ZipFile(root/"world_data.npz", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, values in fields.items():
            h, w = values.shape
            ix = np.ix_(((np.arange(height)+.5)*h/height).astype(int),
                        ((np.arange(width)+.5)*w/width).astype(int))
            with archive.open(name+".npy", "w") as f:
                np.lib.format.write_array_header_1_0(f, dict(
                    descr=values.dtype.str, fortran_order=False, shape=(height, width)))
                for start in range(0, height, 64):
                    f.write(values[ix[0][start:start+64], ix[1]].tobytes())
    script = """
import json, resource, sys, time
start = time.monotonic()
from world.trade_history import simulate
result = simulate(sys.argv[1], dict(span=100), 17)
json.dumps(result, allow_nan=False)
rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print(time.monotonic()-start, rss/(1024**2 if sys.platform == 'darwin' else 1024))
"""
    report = subprocess.check_output([sys.executable, "-c", script, str(root)], text=True,
                                     cwd=Path(__file__).resolve().parents[1])
    elapsed, peak = map(float, report.split())
    print(width, elapsed, peak)
    assert elapsed <= seconds and peak <= mib


def test_small_region_does_not_list_rounded_away_wild_food():
    ground = SimpleNamespace(last_sources=np.full((4, 1), .2))
    assert TradeEngine._wild_cause(ground, np.array([0])) is None


def test_restart_really_skips_years_and_refuses_changed_seed(tmp_path):
    root = richer_world(tmp_path)
    first = simulate(root, PARAMS, SEED)
    done = []
    points = first["checkpoints"]
    assert [p["year"] for p in points] == [174, 199, 224]
    restored = simulate(root, PARAMS, SEED, checkpoints=points[:2], progress=lambda k, n: done.append(k))
    assert done == list(range(51, 101))
    assert restored == first
    with pytest.raises(ValueError):
        simulate(root, PARAMS, SEED+1, checkpoints=points)


def test_scout_capacity_cannot_build_and_sustained_trade_upgrades_in_place():
    rich = np.full(2, 100.)
    owners = np.zeros(2, int)
    trial = link(0)
    recorded = link(1)
    for _ in range(6):
        _, load, _, _, limit = trial.capacity(owners, rich, rich, 3, rich)
        trial.reinforce(load, limit, 3, rich, rich, rich)
        recorded.reinforce(limit, limit, 1, rich, rich, rich)
    assert not trial.mode.any() and not trial.funded.any()
    assert recorded.upgraded[0] and recorded.mode[0] == recorded.recorded[0] == 1


@pytest.mark.parametrize("kind", ["sheet", "torus", "disc", "ring"])
def test_native_geometry_drives_the_engine(tmp_path, kind):
    from tests import es1_worlds
    template = tmp_path/"template"
    if kind == "torus":
        es1_worlds.sheet(template, torus=True)
    else:
        getattr(es1_worlds, kind)(template)
    root = richer_world(tmp_path)
    cfg = json.loads((template/"world_config.json").read_text())
    cfg.update(seed=42)
    (root/"world_config.json").write_text(json.dumps(cfg))
    result = simulate(root, PARAMS, 11)
    assert result["geometry"]["kind"] == kind
    assert result["geometry"]["digest"]
    assert result["max_relative_error"] < 1e-9


def test_construction_needs_three_consecutive_paid_years_even_at_rail_tech():
    route = link(0)
    rich = np.full(2, 100.)
    for year, cash in enumerate((rich, rich, np.zeros(2), rich, rich, rich)):
        route.reinforce(np.array([1.]), np.array([1.]), 3, cash, rich, rich)
        assert route.mode[0] == (3 if year == 5 else 0)
    river = link(0)
    river.service[:] = True
    for _ in range(3):
        river.reinforce(np.array([1.]), np.array([1.]), 3, rich, rich, rich)
    assert river.mode[0] == 4

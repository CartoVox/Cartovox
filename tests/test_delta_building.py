"""Deltas that build land: fans sized by the river's load and its shelf, a
sane coast, and distributaries that share all of the river's water."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from world import delta_building as db
from world.analysis import label_components
from world.config import CONFIG
from world.hydrology import Hydrology
from world.sphere import Grid

W, H = 360, 180
APEX = (89, 180)
MOUTH = (90, 180)
ISLAND = (91, 184)


def _coast(depth_m):
    """Land north of the equator rising inland, a sea of one depth south of it,
    and a one-cell island off the coast just east of the mouth."""
    grid = Grid(W, H, 6371.0)
    rows = np.arange(H)[:, None] + np.zeros((1, W), dtype=int)
    land = rows < 90
    elev = np.where(land, 50.0 + (89 - rows) * 10.0, -float(depth_m))
    land[ISLAND] = True
    elev[ISLAND] = 30.0
    return grid, elev, land


def _flat(cell):
    return cell[0] * W + cell[1]


def _components(grid, mask):
    return len(label_components(grid, mask)[1])


def test_the_load_follows_bqart_and_builds_rhone_and_mississippi_sized_fans():
    # Mississippi: 490 km³/yr, 3.2M km², 3.7 km of relief, 12 °C.
    mississippi = db.sediment_load_mt_yr(490, 3.2e6, 3.7, 12.0)
    rhone = db.sediment_load_mt_yr(54, 98000, 4.8, 10.0)
    assert 250 < mississippi < 450 and 20 < rhone < 60
    # Spread at the depth of their shelves they cover their real deltas' scale.
    assert 15000 < db.potential_area_km2(db.fan_volume_m3(mississippi), 25.0) < 40000
    assert 1000 < db.potential_area_km2(db.fan_volume_m3(rhone), 25.0) < 4000
    # A cold basin still yields (BQART's 2w branch below 2 °C).
    assert db.sediment_load_mt_yr(100, 1e6, 2.0, -5.0) > 0


def test_a_fan_grows_on_a_shallow_shelf_lobate_low_and_attached():
    grid, elev, land = _coast(20.0)
    volume = 12 * grid.cell_area_km2[90, 180] * 1e6 * (20.0 + db.TOP_M)
    grown = db.grow_fan(grid, elev, land, _flat(APEX), _flat(MOUTH), volume)
    cells = np.asarray(grown["cells"])
    assert len(cells) >= 8
    assert cells[0] == _flat(MOUTH)
    assert not land.reshape(-1)[cells].any()                 # all of it was sea
    assert grown["volume_m3"] <= volume * (1 + 1e-9)
    rows, cols = np.divmod(cells, W)
    assert rows.mean() > MOUTH[0]                              # it faces the sea
    heights = db.fan_heights(grid, elev, land, cells)
    assert (heights > 0).all() and (heights <= db.TOP_M).all()
    # Below every old shore cell it touches, so no old coast loses its descent.
    assert heights.max() < 0.8 * 50.0 + 1e-9

    after = land.copy()
    after.reshape(-1)[cells] = True
    # The coast stays one coast: no fan joins the island, no bay is closed off.
    assert _components(grid, after) == _components(grid, land) == 2
    assert _components(grid, ~after) == _components(grid, ~land) == 1
    island_ring = set(np.ravel(grid.neighbors8(np.arange(W * H).reshape(H, W))[:, ISLAND[0], ISLAND[1]]))
    assert not island_ring & set(cells.tolist())


def test_no_fan_off_a_steep_margin():
    grid, elev, land = _coast(2000.0)
    volume = 12 * grid.cell_area_km2[90, 180] * 1e6 * 24.0
    assert db.grow_fan(grid, elev, land, _flat(APEX), _flat(MOUTH), volume)["cells"] == []
    hydro = SimpleNamespace(deltas=[{"row": MOUTH[0], "col": MOUTH[1], "apex": _flat(APEX),
                                     "volume_m3": volume, "drainage_km2": 1e6,
                                     "reach_km": 190.0, "sediment_mt_yr": 100.0}])
    built = db.build_deltas(grid, hydro, elev, land)
    assert built["fans"] == [] and (built["elevation"] == elev).all()


def test_a_small_load_builds_nothing_unless_an_author_asked():
    grid, elev, land = _coast(20.0)
    tiny = 0.2 * grid.cell_area_km2[90, 180] * 1e6 * 24.0
    assert db.grow_fan(grid, elev, land, _flat(APEX), _flat(MOUTH), tiny)["cells"] == []
    asked = db.grow_fan(grid, elev, land, _flat(APEX), _flat(MOUTH), tiny, at_least_one=True)
    assert asked["cells"] == [_flat(MOUTH)]


def _built_world():
    grid, elev, land = _coast(20.0)
    volume = 14 * grid.cell_area_km2[90, 180] * 1e6 * 24.0
    hydro = SimpleNamespace(deltas=[{"row": MOUTH[0], "col": MOUTH[1], "apex": _flat(APEX),
                                     "volume_m3": volume, "drainage_km2": 2e6,
                                     "reach_km": 190.0, "sediment_mt_yr": 500.0}])
    built = db.build_deltas(grid, hydro, elev, land)
    assert len(built["fans"]) == 1
    return grid, built


def test_distributaries_conserve_the_river_and_run_downhill_to_the_sea():
    from world.surface_flow import split_drainage
    grid, built = _built_world()
    elev, land = built["elevation"], built["land"]
    plan = db.plan_distributaries(grid, elev, land, built["fans"])
    arms = plan["arms"]
    assert len(arms) >= 2 and arms[0]["trunk"]
    assert sum(arm["share"] for arm in arms) == pytest.approx(1.0, abs=1e-12)
    assert arms[0]["share"] > max(arm["share"] for arm in arms[1:])
    ends = [arm["cells"][-1] for arm in arms]
    assert len(set(ends)) == len(ends) and not land.reshape(-1)[ends].any()

    flow = split_drainage(grid, elev, land, bifurcations=plan)
    source = np.zeros((1, H, W))
    source[0][APEX] = 1.0
    arrived = flow.accumulate(source).reshape(-1)
    # Everything that reaches the apex leaves through the arms, in their shares.
    assert sum(arrived[end] for end in ends) == pytest.approx(1.0, abs=1e-12)
    for arm in arms:
        assert arrived[arm["cells"][-1]] == pytest.approx(arm["share"], abs=1e-12)

    hydro = SimpleNamespace(g=grid, land=land, elev=elev,
                            flow_receiver_b=flow.receiver_b, flow_fraction_b=flow.fraction_b,
                            discharge_m3yr=arrived.reshape(H, W))
    found = db.check_distributaries(hydro, plan)
    assert found["problems"] == [] and found["arms"] == len(arms)


def test_the_check_catches_a_split_that_loses_water():
    from world.surface_flow import split_drainage
    grid, built = _built_world()
    elev, land = built["elevation"], built["land"]
    plan = db.plan_distributaries(grid, elev, land, built["fans"])
    flow = split_drainage(grid, elev, land, bifurcations=plan)
    broken = dict(plan, arms=[dict(arm, share=arm["share"] * 0.5) for arm in plan["arms"]])
    hydro = SimpleNamespace(g=grid, land=land, elev=elev,
                            flow_receiver_b=flow.receiver_b, flow_fraction_b=flow.fraction_b,
                            discharge_m3yr=np.ones((H, W)))
    assert db.check_distributaries(hydro, broken)["problems"]
    with pytest.raises(ValueError, match="share all of its water"):
        split_drainage(grid, elev, land, bifurcations=dict(plan, fraction_a=plan["fraction_a"] * 0.5))


def _hydrology(depth_m, requests=()):
    """A bare hydrology with one small river (20,000 km², under the threshold)."""
    grid, elev, land = _coast(depth_m)
    path = np.array([r * W + 180 for r in range(80, 91)], dtype=np.int64)
    hydro = Hydrology.__new__(Hydrology)
    hydro.g, hydro.cfg = grid, CONFIG
    hydro.land, hydro.elev = land, elev
    hydro.routing_land = land
    hydro.temp = np.full((H, W), 15.0)
    hydro.channel_step_km = np.full((H, W), float(grid.dlat_km))
    hydro.drainage_basin_id = np.where(land, 1, 0)
    hydro.delta_requests = list(requests)
    rivers = [{"path": path, "drainage_km2": 20000.0, "discharge_m3yr": 4e10,
               "terminal_kind": "ocean"}]
    return grid, hydro, rivers


def test_a_described_delta_relaxes_the_threshold_at_the_main_mouth():
    grid, hydro, rivers = _hydrology(20.0)
    assert hydro.find_deltas(rivers) == []
    mask = np.zeros((H, W), dtype=bool)
    mask[85:95, 175:186] = True
    grid, hydro, rivers = _hydrology(20.0, [{"id": "r1", "mask": mask}])
    found = hydro.find_deltas(rivers)
    assert len(found) == 1 and found[0]["requested"] == "r1"
    assert found[0]["apex"] == _flat(APEX) and not found[0]["built"]
    # The build gives it at least a cell, and says so.
    built = db.build_deltas(grid, SimpleNamespace(deltas=found, delta_request_outcomes={}),
                            hydro.elev, hydro.land)
    assert built["requests"]["r1"]["built"] and len(built["fans"]) == 1


def test_a_described_delta_over_deep_water_is_reported_unbuilt():
    mask = np.zeros((H, W), dtype=bool)
    mask[85:95, 175:186] = True
    grid, hydro, rivers = _hydrology(3000.0, [{"id": "r1", "mask": mask}])
    assert hydro.find_deltas(rivers) == []
    assert hydro.delta_request_outcomes["r1"]["built"] is False
    elsewhere = np.zeros((H, W), dtype=bool)
    elsewhere[10:20, 10:20] = True
    grid, hydro, rivers = _hydrology(20.0, [{"id": "r2", "mask": elsewhere}])
    hydro.find_deltas(rivers)
    assert "no river reaches the sea" in hydro.delta_request_outcomes["r2"]["reason"]


def test_region_words_ask_for_a_delta_and_the_reading_says_what_came_of_it():
    from world.region_briefs import delta_requests, delta_sentence, read_description
    reading = read_description("a great delta of reed beds")
    assert reading["delta"] and reading["kind"] == "Delta" and "great" not in reading["unread"]
    assert not read_description("rolling hills")["delta"]
    grid = Grid(W, H, 6371.0)
    region = {"id": "d1", "shape": "circle", "lat": 0.0, "lon": 0.0, "radius_km": 300.0,
              "text": "a river delta"}
    requests = delta_requests(grid, [region])
    assert [row["id"] for row in requests] == ["d1"] and requests[0]["mask"].any()
    assert "was built" in delta_sentence({"built": True, "area_km2": 12000.0})
    assert "No delta was built: too deep" in delta_sentence({"built": False, "reason": "too deep"})
    assert delta_sentence(None) == ""


def _coastal_lake_valley(requests=(), rain_mm=1800.0, temperature_c=15.0):
    """A valley down to the sea with a lake on its axis two cells from the coast."""
    from dataclasses import replace
    width, height = 72, 36
    coast, axis = height // 2 - 1, width // 2
    rows, cols = np.mgrid[0:height, 0:width]
    land = rows <= coast
    across = np.minimum(np.abs(cols - axis), width - np.abs(cols - axis))
    elev = np.where(land, 50.0 + (coast - rows) * 100.0 + across * 30.0, -20.0)
    elev[coast - 2, axis] = 100.0  # the hollow the lake stands in
    cfg = replace(CONFIG, width=width, height=height, erosion_passes=0)
    # 1,800 mm runs off the 961 mm 1,500 mm did before the rivers ran on the
    # soil-water balance (a9df3f70); with less, the lake-free control's river
    # no longer builds a fan to compare the trapped one with.
    model = Hydrology(Grid(width, height, cfg.radius_km), cfg, elev, land,
                      np.full(land.shape, rain_mm), np.full(land.shape, temperature_c))
    model.delta_requests = list(requests)
    return model.run(erosion_passes=0), (coast, axis)


def test_a_river_leaving_a_coastal_lake_reaches_the_sea_and_can_build_its_delta():
    # Seeds 22 and 33 asked for "a great delta": the largest flow in each
    # region left a lake a few cells from the coast, a stretch too short to
    # trace as a river, and the reading said no river reached the sea there.
    from world.deltas import sites
    from world.river_courses import ranked
    mask = np.zeros((36, 72), dtype=bool)
    mask[14:21, 33:40] = True
    # The lake lies at 7.5 N and the coast at 2.5 N: an equatorial year,
    # 4,000 mm at 26 C. The soil's demand reads each latitude's sun
    # (world/soil_water.py): under 1,800 mm at 15 C the valley ran off 340 mm
    # by its coast and 1,800 at the pole, so the parallel streams of the
    # coastal plain beside it gathered into one of 14.9 million km2 that
    # outranked the river through the lake. From 3,000 mm up the river
    # through the lake is the largest again, as it was when the demand
    # ignored the sun.
    wet = dict(rain_mm=4000.0, temperature_c=26.0)
    model, (coast, axis) = _coastal_lake_valley([{"id": "r1", "mask": mask}], **wet)
    width = model.land.shape[1]
    lake = model.lake_id[coast - 2, axis]
    assert lake >= 0
    main = model.rivers[0]
    assert main["terminal_kind"] == "lake" and main["terminal_lake_id"] == lake
    course = model.river_courses[0]
    assert course["members"] == [0] and course["terminal_kind"] == "ocean"
    assert not any(int(r["path"][-1]) == course["mouth"] for r in model.rivers)
    # The course runs on past the lake to the sea, and its mouth is a delta.
    (found,) = [d for d in model.deltas if d["row"] * width + d["col"] == course["mouth"]]
    assert found["requested"] == "r1" and found["drainage_km2"] == pytest.approx(course["drainage_km2"])
    assert "r1" not in model.delta_request_outcomes
    # It is named under the river that runs through the lake.
    (site,) = [s for s in sites(model.g, model) if s["row"] * width + s["col"] == course["mouth"]]
    assert site["river_rank"] == ranked(model.rivers).index(0)
    built = db.build_deltas(model.g, model, model.elev, model.land)
    assert built["requests"]["r1"]["built"]
    # Unasked, the mouth is judged like any other.
    model, _ = _coastal_lake_valley(**wet)
    assert any(d["row"] * width + d["col"] == course["mouth"] for d in model.deltas)


def test_a_routing_read_for_its_mouths_finds_them_without_drawing_its_rivers(monkeypatch):
    # The routing the deltas and drowned coasts are read from is let go
    # without its rivers drawn (world/override.py): it must find the same
    # mouths and channels as one that draws them. Since f08675554 it builds
    # no reach graph at all (nothing reading the mouths reads the reaches),
    # so the reach-derived grids (stream order, channel width) stay empty.
    import world.hydrology as hydrology
    wet = dict(rain_mm=4000.0, temperature_c=26.0)
    drawn, _ = _coastal_lake_valley(**wet)
    monkeypatch.setattr(hydrology.Hydrology, "draw_courses", False)
    undrawn, _ = _coastal_lake_valley(**wet)
    assert drawn.river_reaches and all(r["geometry_xy"] is not None for r in drawn.river_reaches)
    assert undrawn.river_reaches == []
    assert drawn.deltas == undrawn.deltas
    assert [list(r["path"]) for r in drawn.rivers] == [list(r["path"]) for r in undrawn.rivers]
    for name in ("is_river", "drainage_km2", "channel_downstream", "lake_id"):
        assert np.array_equal(getattr(drawn, name), getattr(undrawn, name)), name
    built = db.build_deltas(drawn.g, drawn, drawn.elev, drawn.land)
    again = db.build_deltas(undrawn.g, undrawn, undrawn.elev, undrawn.land)
    assert np.array_equal(built["elevation"], again["elevation"])


def test_a_lake_upstream_traps_its_catchments_load_and_shrinks_the_fan(monkeypatch):
    # Brune's (1953) curve: a lake holding a year of its inflow keeps ~97%.
    assert db.trap_efficiency(0.0) == 0.0
    assert 0.4 < db.trap_efficiency(0.01) < 0.5
    assert 0.8 < db.trap_efficiency(0.1) < 0.9
    assert 0.96 < db.trap_efficiency(1.0) < db.trap_efficiency(10.0) < 1.0

    def mouths(model):
        return {d["apex"]: d for d in model.deltas}

    model, _ = _coastal_lake_valley()
    (lake,) = model.lake_nodes
    below = max(model.deltas, key=lambda d: d["drainage_km2"])
    share = model.channel_drainage_km2.reshape(-1)[lake.outlet_cell] / below["drainage_km2"]
    assert 0.9 < share < 1.0
    kept = db.lake_trapped_share(model, below["apex"], below["drainage_km2"])
    assert kept == pytest.approx(share * db.trap_efficiency(lake.residence_time_years))
    trapped = db.build_deltas(model.g, model, model.elev, model.land)["fans"]

    monkeypatch.setattr(db, "trap_efficiency", lambda years: 0.0)
    untrapped, _ = _coastal_lake_valley()
    free = db.build_deltas(untrapped.g, untrapped, untrapped.elev, untrapped.land)["fans"]
    # The river below the lake carries what the lake lets through, under a
    # tenth of what its whole basin would, and its fan shrinks (here to
    # nothing); rivers with no lake on their way carry exactly what they did.
    # Since 21e264f22 (LK-B1) the lake spills down its native steepest
    # receiver to the mouth on the valley axis, which gathers more of the
    # coastal plain beside it: 96% of the mouth's basin lies behind the lake,
    # not the 98.6% of the old off-axis mouth, so its share passed is ~8%.
    before, after = mouths(untrapped), mouths(model)
    assert after[below["apex"]]["sediment_mt_yr"] == pytest.approx(
        (1.0 - kept) * before[below["apex"]]["sediment_mt_yr"])
    assert after[below["apex"]]["sediment_mt_yr"] < 0.1 * before[below["apex"]]["sediment_mt_yr"]
    assert all(after[apex]["sediment_mt_yr"] == before[apex]["sediment_mt_yr"]
               for apex in before if apex != below["apex"])
    area = {f["apex"]: f["area_km2"] for f in trapped}
    assert area.get(below["apex"], 0.0) < {f["apex"]: f["area_km2"] for f in free}[below["apex"]]


def test_a_chain_of_lakes_passes_on_only_what_each_lets_through():
    # Sea at cell 9. Lake A (cell 1) spills at 2 into lake B (cell 4), which
    # spills at 5 and runs on to the coast at 8.
    lake = lambda id_, outlet, years: SimpleNamespace(
        id=id_, outlet_cell=outlet, residence_time_years=years)
    hydro = SimpleNamespace(
        lake_nodes=[lake(0, 2, 1.0), lake(1, 5, 10.0)],
        channel_downstream=np.array([1, 2, 3, 4, 5, 6, 7, 8, 9, -1]),
        routing_land=np.arange(10) < 9, land=np.arange(10) < 9,
        water=np.isin(np.arange(10), [1, 4]),
        lake_id=np.array([-1, 0, -1, -1, 1, -1, -1, -1, -1, -1]),
        channel_drainage_km2=np.array([10, 90, 100, 110, 390, 400, 500, 600, 1000, 0.0]))
    te_a, te_b = db.trap_efficiency(1.0), db.trap_efficiency(10.0)
    leaves_b = (1.0 - te_b) * (1.0 - 0.25 * te_a)
    assert db.lake_trapped_share(hydro, 8, 1000.0) == pytest.approx(0.4 * (1.0 - leaves_b))
    # Above lake B nothing on the coast is trapped by it.
    assert db.lake_trapped_share(hydro, 3, 110.0) == 0.0


def test_an_unbuilt_described_delta_says_why():
    assert db.grow_fan(*_coast(200.0), _flat(APEX), _flat(MOUTH), 1e12)["reason"] == "deep"
    grid, elev, land = _coast(20.0)
    assert db.grow_fan(grid, elev, land, _flat(APEX), _flat(MOUTH), 1.0)["reason"] == "small"
    mask = np.zeros((H, W), dtype=bool)
    mask[85:95, 175:186] = True
    grid, hydro, rivers = _hydrology(200.0, [{"id": "r1", "mask": mask}])
    found = hydro.find_deltas(rivers)
    built = db.build_deltas(grid, SimpleNamespace(deltas=found, delta_request_outcomes={}),
                            hydro.elev, hydro.land)
    assert built["requests"]["r1"] == {"built": False, "river_drainage_km2": 20000.0,
                                       "reason": db.REFUSALS["deep"]}
    # A river whose mouth a larger river's fan already fills is told so.
    grid, elev, land = _coast(20.0)
    first = dict(found[0], requested=None, volume_m3=1e13)
    built = db.build_deltas(grid, SimpleNamespace(deltas=[first, dict(found[0], requested="r2")],
                                                  delta_request_outcomes={}), elev, land)
    assert built["requests"]["r2"]["reason"] == db.REFUSALS["beside"]

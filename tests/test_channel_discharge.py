"""Discharge carried on the channel forest the rivers follow, lakes solved on it."""
from dataclasses import replace

import numpy as np
import pytest

from world.config import CONFIG
from world.depression_storage import StorageGeometry
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from world.lake_equilibrium import AnnualForcing, solve_equilibrium
from world.lake_validation import check_lake_routing
from world.scientific_validation import discharge_continuity
from world.sphere import Grid
from world.surface_flow import forest_accumulate, forest_layers


def test_forest_accumulation_hands_everything_on_and_holds_at_stops():
    #  0 -> 1 -> 2 -> 3,  4 -> 2,  5 alone; 3 and 5 are ends.
    down = np.array([1, 2, 3, -1, 2, -1])
    sources = np.array([[1., 2., 3., 4., 5., 6.], [0., 0., 1., 0., 0., 0.]])
    moved = forest_accumulate(down, sources)
    assert moved[0].tolist() == [1., 3., 11., 15., 5., 6.]
    assert moved[1].tolist() == [0., 0., 1., 1., 0., 0.]
    held = forest_accumulate(down, sources[0], stop=np.array([0, 0, 1, 0, 0, 0], bool))
    assert held.tolist() == [1., 3., 11., 4., 5., 6.]
    with pytest.raises(ValueError, match="cycle"):
        forest_layers(np.array([1, 0, -1]))


def bowls():
    """Two bowls (floors 1 m and 2 m, one-m2 cells) joined by a 5 m saddle."""
    grid = Grid(16, 8, 100.)
    grid.cell_area_km2[:] = 1e-6
    z = np.full((8, 16), -10.)
    land = np.zeros(z.shape, bool)
    land[1:7, 3:13] = True
    z[land] = 9.
    z[3:5, 5:7] = 1.
    z[3:5, 9:11] = 2.
    z[3:5, 7:9] = 5.
    return StorageGeometry(grid, z, land)


def test_the_lake_balance_follows_the_one_course_each_cell_takes():
    geometry = bowls()
    shape = geometry.land.shape
    runoff = np.zeros(shape)
    runoff[2, 8] = 3.       # above the saddle, between the two bowls
    runoff[2, 5] = 1.       # above the left bowl only
    forcing = AnnualForcing(runoff.ravel(), np.zeros(runoff.size), np.full(runoff.size, 1.),
                            np.zeros(runoff.size))
    native = np.asarray(geometry.flow.receiver).ravel().copy()
    cell = 2 * 16 + 8
    assert native[cell] == 3 * 16 + 9      # steepest descent: the right bowl
    turned = native.copy()
    turned[cell] = 3 * 16 + 7              # down onto the saddle and into the left bowl
    left_node = int(geometry.hierarchy.owner[3, 5])
    right_node = int(geometry.hierarchy.owner[3, 9])

    def arrivals(receiver):
        result = solve_equilibrium(geometry, forcing, receiver=receiver)
        found = {}
        for node in (left_node, right_node):
            pool = result.pool(int(result.node_pool[node]))
            found[node] = pool.runoff_in_m3 + pool.liquid_m3
        return result, found

    first, native_in = arrivals(native)
    second, turned_in = arrivals(turned)
    assert native_in[right_node] == pytest.approx(3.) and native_in[left_node] == pytest.approx(1.)
    assert turned_in[right_node] == pytest.approx(0.) and turned_in[left_node] == pytest.approx(4.)
    for result in (first, second):
        assert result.runoff_m3 == pytest.approx(4.)
    with pytest.raises(ValueError, match="native sinks"):
        cut = native.copy()
        cut[cell] = -1
        solve_equilibrium(geometry, forcing, receiver=cut)


def hollow_world(evaporation_scale, rain_mm=700., **overrides):
    """A one-cell hollow on a sloping plateau that spills to the sea."""
    cfg = replace(CONFIG, width=12, height=6, radius_km=20., erosion_passes=0,
                  lake_evaporation_scale=evaporation_scale, lake_seepage_mm_yr=0., **overrides)
    rows, columns = np.mgrid[0:6, 0:12]
    z = 400. + 60. * columns + 5. * np.abs(rows - 3)
    z[:, 0] = -10.
    z[3, 5] = 150.
    land = z > 0
    model = Hydrology(Grid(12, 6, cfg.radius_km), cfg, z, land, np.full(land.shape, rain_mm),
                      np.full(land.shape, 25.)).run()
    fields = model.export_fields() | {"land": land, "elevation": z.astype(np.float32)}
    return model, fields, build_hydrology_graph(model), cfg


@pytest.mark.parametrize("evaporation_scale", [0., 1.5])
def test_a_lake_passes_on_what_reaches_it_less_its_own_losses(evaporation_scale):
    # Since the rivers run on the soil-water balance (a9df3f70) the soil keeps
    # what a 25 C year's demand takes first, and 700 mm ran off 9 mm: an
    # evaporating lake took it all and closed. 2,100 mm runs off about the
    # 465 mm the 700 mm of before did, so the lake stays open.
    model, fields, graph, cfg = hollow_world(evaporation_scale, rain_mm=2100.)
    (node,) = [n for n in model.lake_nodes if (n.cells == [3, 5]).all(axis=1).any()]
    assert node.hydrologically_open
    seconds = model.lake_routing["seconds_per_year"]
    down = fields["channel_receiver"].reshape(-1)
    q = model.discharge_m3yr.reshape(-1)
    lake = model.lake_id.reshape(-1)
    dry = model.land.reshape(-1) & (lake < 0)
    # What the rivers bring the lake is its recorded inflow ...
    feeding = np.flatnonzero(dry & (down >= 0) & (lake[np.maximum(down, 0)] == node.id))
    assert q[feeding].sum() <= node.inflow_m3yr * (1 + 1e-9)
    # ... and its outlet carries the balance on, nothing more or less.
    assert node.outflow_m3yr == pytest.approx(
        node.inflow_m3yr + node.precipitation_m3yr - node.evaporation_m3yr - node.seepage_m3yr, rel=1e-9)
    assert q[node.outlet_cell] == pytest.approx(node.outflow_m3yr, rel=1e-6)
    if evaporation_scale:
        assert node.evaporation_m3yr > 0
    # Everywhere else on dry ground the water only grows downstream.
    steps = np.flatnonzero(dry & (down >= 0))
    steps = steps[dry[down[steps]]]
    assert (q[down[steps]] >= q[steps] * (1 - 1e-9)).all()
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"
    assert seconds > 0


@pytest.mark.parametrize("terrain", ["tilted_plane", "cone", "two_sided_ridge", "closed_bowl",
                                     "saddle_pass"])
def test_reference_terrains_conserve_water_down_every_channel(terrain):
    from world import reference_worlds
    z = np.asarray(getattr(reference_worlds, terrain)(65, 33).fields["elevation"], dtype=float)
    cfg = replace(CONFIG, width=65, height=33, erosion_passes=0)
    land = z > 0
    model = Hydrology(Grid(65, 33, cfg.radius_km), cfg, z, land, np.full(land.shape, 900.),
                      np.full(land.shape, 15.)).run()
    fields = model.export_fields() | {"land": land, "elevation": z.astype(np.float32)}
    graph = build_hydrology_graph(model)
    report = discharge_continuity(fields, graph)
    assert report.status == "pass", report
    assert report.evidence["channel_steps"] > 0
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"
    # A river's recorded discharge is the saved discharge where it ends.
    q = model.discharge_m3yr.reshape(-1)
    for river in model.rivers:
        path = river["path"]
        last = int(path[-1]) if model.land.reshape(-1)[int(path[-1])] else int(path[-2])
        assert river["discharge_m3yr"] == pytest.approx(q[last], rel=1e-9)


def test_continuity_rejects_water_lost_on_dry_ground():
    model, fields, graph, _cfg = hollow_world(0.)
    down = fields["channel_receiver"].reshape(-1)
    lake = model.lake_id.reshape(-1)
    dry = model.land.reshape(-1) & (lake < 0)
    entries = {item["cell"] for item in model.lake_routing["outlet_entries"]}
    q = fields["discharge_mean_m3s"].reshape(-1)
    steps = [cell for cell in np.flatnonzero(dry & (down >= 0))
             if dry[down[cell]] and down[cell] not in entries and q[cell] > 0]
    # Halve the water below the step that brings its cell the most of it, so
    # the forged cell holds less than that step alone carries in. The last
    # step by cell number was that step while the soil's demand ignored the
    # sun; under each latitude's sun it is a polar cell crossing the pole
    # into a cell that also takes as much again from its own row.
    step = max(steps, key=lambda cell: q[cell] / q[down[cell]])
    target = int(down[step])
    forged = dict(fields)
    for key in [k for k in fields if k.startswith("discharge_") and k.endswith("_m3s")]:
        values = np.array(fields[key], dtype=float).reshape(-1)
        values[target] *= .5
        forged[key] = values.reshape(fields[key].shape).astype(np.float32)
    report = discharge_continuity(forged, graph)
    assert report.status == "error" and report.evidence["falling_steps"] >= 1
    missing = {k: v for k, v in fields.items() if k != "channel_receiver"}
    assert discharge_continuity(missing, graph).status == "warning"


def rough_world(seed):
    """A rough coastal slope full of hollows that fill, spill and chain."""
    rng = np.random.default_rng(seed)
    z = 400 + rng.normal(0, 150, (24, 48)).cumsum(axis=1) * .3 + rng.normal(0, 120, (24, 48))
    z[:, :2] = -50.
    cfg = replace(CONFIG, width=48, height=24, radius_km=300., erosion_passes=0)
    land = z > 0
    model = Hydrology(Grid(48, 24, cfg.radius_km), cfg, z, land, np.full(land.shape, 900.),
                      np.full(land.shape, 15.)).run()
    fields = model.export_fields() | {"land": land, "elevation": z.astype(np.float32)}
    return model, fields, build_hydrology_graph(model), cfg


# 0 left this list under the Priestley-Taylor demand (ed8cd944): its slope
# gathers 16 lake transfers, not over 20. 1, 2 and 3 are the first terrains
# that chain more than 20.
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_chained_lakes_agree_with_the_channels_they_sit_on(seed):
    model, fields, graph, cfg = rough_world(seed)
    routing = model.lake_routing["channel_routing"]
    assert routing["agreed"]
    assert len(model.lake_routing["transfers"]) > 20
    for node in model.lake_nodes:
        scale = max(node.inflow_m3yr + node.precipitation_m3yr, 1.)
        assert abs(node.storage_change_m3yr) <= 1e-9 * scale
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"


def test_a_built_delta_splits_its_river_by_its_shares_and_loses_nothing():
    from world import delta_building as db
    from test_delta_building import _built_world
    grid, built = _built_world()
    elev, land = built["elevation"], built["land"]
    height, width = land.shape
    cfg = replace(CONFIG, width=width, height=height, radius_km=6371., erosion_passes=0)
    model = Hydrology(grid, cfg, elev, land, np.full(land.shape, 900.), np.full(land.shape, 15.))
    model.built_deltas = built["fans"]
    model.run()
    fields = model.export_fields() | {"land": land, "elevation": np.asarray(elev, dtype=np.float32)}
    graph = build_hydrology_graph(model)
    splits = model.lake_routing["distributary_splits"]
    assert splits and all(0. < item["share"] < 1. for item in splits)
    # The channel forest keeps the trunk; the arms take their shares.
    down = fields["channel_receiver"].reshape(-1)
    plan = model.delta_routing
    for item in splits:
        assert down[item["cell"]] != item["arm"]
    assert db.check_distributaries(model, plan)["problems"] == []
    q = model.discharge_m3yr.reshape(-1)
    apex = plan["arms"][0]["cells"][0]
    mouths = sum(q[arm["cells"][-2]] for arm in plan["arms"])
    assert mouths >= q[apex] * (1 - 1e-9)
    report = discharge_continuity(fields, graph)
    assert report.status == "pass", report
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"


@pytest.mark.parametrize("above", [1, 4])
def test_a_lake_brimming_at_a_delta_apex_overflows_down_the_split(above):
    # Seed 12 at 360x180: a lake's overflow crossed its crest at lake level
    # right down to the delta's apex, so the apex was the lake's outlet
    # entry, and its spill path turned the apex down an arm instead of the
    # trunk. The world failed publication with an invalid split.
    from world import delta_building as db
    from test_delta_building import APEX, _built_world
    grid, built = _built_world()
    elev, land = np.array(built["elevation"], dtype=float), built["land"]
    row, col = APEX
    level = elev[APEX]
    elev[row - above + 1:row, col] = level  # a crest at lake level down to the apex
    elev[row - above, col] = level - 10.  # the hollow the lake stands in
    elev[row, col - 1] = elev[row, col + 1] = level + 5.  # the crest runs through the apex
    height, width = land.shape
    cfg = replace(CONFIG, width=width, height=height, radius_km=6371., erosion_passes=0)
    # Wet enough that the hollow fills to its crest: since channels swing on
    # even ground (world/channel_wander.py) less of the slope above drains
    # into it, and at 900 mm it no longer brimmed.
    model = Hydrology(grid, cfg, elev, land, np.full(land.shape, 3000.), np.full(land.shape, 15.))
    model.built_deltas = built["fans"]
    model.run()
    fields = model.export_fields() | {"land": land, "elevation": np.asarray(elev, dtype=np.float32)}
    graph = build_hydrology_graph(model)
    apex = row * width + col
    routing = model.lake_routing
    assert apex in {item["cell"] for item in routing["outlet_entries"]}
    split = {item["cell"]: item for item in routing["distributary_splits"]}[apex]
    plan = model.delta_routing
    trunk = plan["arms"][0]["cells"]
    assert trunk[0] == apex
    down = fields["channel_receiver"].reshape(-1)
    assert down[apex] == trunk[1] != split["arm"]
    assert db.check_distributaries(model, plan)["problems"] == []
    # The overflow leaving the lake divides at the apex by the recorded share.
    q = model.discharge_m3yr.reshape(-1)
    assert q[split["arm"]] >= q[apex] * split["share"] * (1 - 1e-9)
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"


def terraced_world(seed):
    """Ground in 50 m steps: many lakes at one level sharing saddles."""
    rng = np.random.default_rng(seed)
    height, width = (24, 48) if seed % 3 else (36, 72)
    rough = rng.uniform(40, 200)
    z = (300 + rng.normal(0, rough, (height, width)).cumsum(axis=1) * rng.uniform(.1, .4)
         + rng.normal(0, rough, (height, width)))
    z = np.round(z / 50.) * 50.
    z[:, :2] = -50.
    cfg = replace(CONFIG, width=width, height=height, radius_km=300., erosion_passes=0)
    land = z > 0
    model = Hydrology(Grid(width, height, cfg.radius_km), cfg, z, land,
                      np.full(land.shape, float(rng.uniform(150, 1500))), np.full(land.shape, 15.)).run()
    fields = model.export_fields() | {"land": land, "elevation": z.astype(np.float32)}
    return model, fields, build_hydrology_graph(model), cfg


@pytest.mark.parametrize("seed", [8, 12, 32, 44, 132, 244])
def test_lakes_at_one_level_sharing_saddles_still_route_and_conserve(seed):
    # These terrains once gave loops in the channels, lakes that never
    # agreed with them and spills into the middle of a merging lake.
    model, fields, graph, cfg = terraced_world(seed)
    order = np.sort(np.asarray(model.channel_order))
    assert order.tolist() == list(range(model.land.size))
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"


# 44 left this list when the rivers came to run on the soil-water balance
# (a9df3f70): with less water its lakes agree within the first rounds. 12
# and 29 left it under the Priestley-Taylor demand (ed8cd944), agreeing in 3
# and 7 solves. 2, 32 and 65 are the first terrains among 300 whose lakes
# need more than the routing rounds and whose overflow joins a lake at its
# brim (a transfer with ``joins_at``), so the forged graph below is checked.
# Since lakes touching at one level are one body (lake-bodies-2026-11-06)
# 2, 32 and 65 agree in the first pass; 36 and 376 were the first two among
# 700 that still needed the second. Since the rainforest evaporates at its
# own coefficient (97a50da4d) 36 agrees in the first pass, and 376 and 724
# are the first two among 1,501. Since overflow on a flat saddle goes to the
# hollow it reaches (LK-B1, epoch 245) 724 agrees in three solves; 376 is the
# only one among the first 600 that still needs more than the routing rounds.
@pytest.mark.parametrize("seed", [376])
def test_overflow_reaching_a_lake_at_its_brim_lets_lakes_at_one_level_agree(seed):
    # Seeds 106 and 108 kept at their 420 Myr ice ages: on flat, lowered
    # polar ground, overflow sent into a lake crossed the ground at that
    # lake's level its own outflow runs over, and ran on with it. The lake
    # it should have filled dried, gave up its crest and took it back on the
    # next solve, so the lakes never agreed, and a lake that nothing reached
    # drained 5.5 km3/yr from storage. These stepped terrains did the same.
    import copy
    import world.settled_water as settled_water
    model, fields, graph, cfg = terraced_world(seed)
    routing = model.lake_routing["channel_routing"]
    assert routing["agreed"] and routing["solves"] > settled_water.ROUTING_ROUNDS
    assert not routing["storage_change_lakes"]
    for node in model.lake_nodes:
        scale = max(node.inflow_m3yr + node.precipitation_m3yr, 1.)
        assert abs(node.storage_change_m3yr) <= 1e-9 * scale
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"
    joined = [record for record in graph["lake_routing"]["transfers"] if "joins_at" in record]
    if joined:
        # Followed on past the brim, the overflow never reaches its lake.
        forged = copy.deepcopy(graph)
        for record in forged["lake_routing"]["transfers"]:
            record.pop("joins_at", None)
        assert check_lake_routing(fields, forged, radius_km=cfg.radius_km).status != "pass"


def two_hollows_at_one_saddle(runoff_a=1e10, runoff_b=1e10):
    """Two hollows whose overflow meets on one crest that runs on to the sea.

    Each hollow's nearest way out is the other; the crest's far end drops
    down a valley to the sea. Runoff falls on the wall above each hollow.
    """
    height, width = 12, 24
    z = np.full((height, width), 1000.)
    z[:, 0] = -50.
    z[4, 11] = z[4, 13] = 50.
    z[5:8, 12] = 100.
    z[8, 1:13] = np.linspace(10., 90., 12)
    geometry = StorageGeometry(Grid(width, height, 300.), z, z > 0)
    runoff = np.zeros(z.size)
    runoff[3 * width + 11], runoff[3 * width + 13] = runoff_a, runoff_b
    return geometry, AnnualForcing(runoff, np.zeros(z.size), np.full(z.size, .5), np.zeros(z.size))


@pytest.fixture
def lakes_apart(monkeypatch):
    """Lakes at one level kept apart, as a lake holding authored-dry ground
    is: the pour's own rules between them, without level bodies."""
    import world.lake_equilibrium as lake_equilibrium
    monkeypatch.setattr(lake_equilibrium, "_level_bodies", lambda pools, ground: [])


def test_lakes_full_at_one_saddle_are_one_body_with_one_way_out():
    # Both hollows brim at the crest they share: one surface at one level,
    # one lake whose outflow leaves for the sea, whichever filled first or
    # whichever way round their overflow is asked to go.
    geometry, forcing = two_hollows_at_one_saddle()
    a, b = (node.id for node in geometry.hierarchy.nodes)
    first = solve_equilibrium(geometry, forcing)
    (pool,) = [pool for pool in first.pools if pool.full]
    assert pool.members == (a, b) and pool.cells.size == 2
    assert {(transfer.source, transfer.receiving) for transfer in first.transfers} == {(a, 0)}
    assert first.node_pool[a] == first.node_pool[b] == a
    for turned in (solve_equilibrium(geometry, forcing, prefer={(b, a)}),
                   solve_equilibrium(geometry, forcing, exits=first.exits),
                   solve_equilibrium(*two_hollows_at_one_saddle(runoff_a=1e9))):
        assert {(transfer.source, transfer.receiving) for transfer in turned.transfers} == {(a, 0)}
    assert turned.ocean_spill_m3 < first.ocean_spill_m3
    assert solve_equilibrium(geometry, forcing, exits=first.exits).ocean_spill_m3 == pytest.approx(
        first.ocean_spill_m3, rel=1e-12)
    # The one lake's budget closes over both hollows.
    assert pool.inflow_m3 + pool.liquid_m3 - pool.evaporation_m3 - pool.seepage_m3 == pytest.approx(
        pool.outflow_m3, rel=1e-9)


def test_lakes_at_one_saddle_overflow_the_way_asked_where_both_can(lakes_apart):
    geometry, forcing = two_hollows_at_one_saddle()
    a, b = (node.id for node in geometry.hierarchy.nodes)
    assert geometry.hierarchy.nodes[a - 1].junction == geometry.hierarchy.nodes[b - 1].junction

    def ways(result):
        assert all(pool.full for pool in result.pools)
        return {(transfer.source, transfer.receiving) for transfer in result.transfers}
    # The one that fills first overflows into the other, whose overflow
    # leaves for the sea; either way round the same water reaches the sea.
    first = solve_equilibrium(geometry, forcing)
    turned = solve_equilibrium(geometry, forcing, prefer={(b, a)})
    assert ways(first) == {(a, b), (b, 0)} and ways(turned) == {(b, a), (a, 0)}
    assert turned.ocean_spill_m3 == pytest.approx(first.ocean_spill_m3, rel=1e-12)
    # A hollow that cannot fill on its own is filled by the other, whatever
    # direction is asked for.
    geometry, forcing = two_hollows_at_one_saddle(runoff_a=1e9)
    assert ways(solve_equilibrium(geometry, forcing, prefer={(a, b)})) == {(b, a), (a, 0)}


@pytest.mark.parametrize("seed", [3, 173, 198])
def test_lakes_at_one_level_stop_trading_their_saddle(seed, monkeypatch):
    # On main before 16 October seeds 157, 187 and 442 took the storage
    # fallback after 16 solves. Which of two lakes at one saddle overflows
    # into the other was set by which filled first, so by the water on the
    # ground between them, and that went to whichever lake's outflow crossed
    # it: the direction turned round every solve. The solve now keeps the
    # direction once it has turned. In seed 442 the receiving lake's crest
    # also ran on past the crest the other lake keeps, over ground at their
    # level. Those three are rain-poor terrains that run off almost nothing
    # since the rivers run on the soil-water balance (a9df3f70); 99, 188 and
    # 239 were the terrains among the first 300 that still traded without
    # it. Under the Priestley-Taylor demand (ed8cd944) 239 agrees without it
    # and 188 agreed neither way until the held pass (the test below); 6, 81
    # and 99 were the first three that still traded without it and agreed
    # with it. Since channels swing on even ground (world/channel_wander.py)
    # 81 and 99 agree without it, and 6, 29 and 70 were the first three;
    # with the swing's shorter, wider turns (valley-courses, 29 October) 29
    # and 70 agree without it, and 6, 65 and 90 were; since the swing reads
    # headings in the grid's measure and overflow on a shore enters the sea
    # (river-straights, 30 October) 6 and 90 agree without it, 65 needs the
    # held pass, and 70, 133 and 222 are. Since lakes touching at one level
    # are one body (lake-bodies-2026-11-06) they agree without it too, and
    # kept apart they agree with it. Since the rainforest evaporates at its
    # own coefficient (97a50da4d) 70 and 222 agree kept apart without it as
    # well, and 133, 198 and 304 are the first three among 400 that do not.
    # Since water is shared by the neighbours' true bearings (GR4, 10 Dec
    # 2026) 304 agrees kept apart; 173 takes its place.
    # Since overflow on a flat saddle goes to the hollow it reaches (LK-B1,
    # epoch 245) 133 agrees kept apart too; 3 takes its place.
    import world.lake_equilibrium as lake_equilibrium
    import world.settled_water as settled_water
    model, fields, graph, cfg = terraced_world(seed)
    routing = model.lake_routing["channel_routing"]
    assert routing["agreed"] and not routing["storage_change_lakes"]
    for node in model.lake_nodes:
        scale = max(node.inflow_m3yr + node.precipitation_m3yr, 1.)
        assert abs(node.storage_change_m3yr) <= 1e-9 * scale
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"
    # Without the kept direction they still agree as one body; kept apart
    # as well, they trade it.
    monkeypatch.setattr(settled_water, "_level_spills", lambda result, hierarchy: set())
    assert terraced_world(seed)[0].lake_routing["channel_routing"]["agreed"]
    monkeypatch.setattr(lake_equilibrium, "_level_bodies", lambda pools, ground: [])
    model = terraced_world(seed)[0]
    assert not model.lake_routing["channel_routing"]["agreed"]


# Under the Delta V12 climate (f0fda6e4) 19 of the 301 stepped terrains
# 0-300 never agreed in both passes, against 9 before it. 188 is three lakes
# brimming at 300 m that touch through ground at 300 m: the channels across
# that ground ran to whichever lake let the water out last, and that sent the
# next solve's water the other way, so it recorded storage on 17 lakes. 95
# is a lake whose outflow course is the way another lake's overflow comes in:
# filled, its outflow took the course and the overflow passed it by; dry,
# the course led the overflow into it. 150 is overflow the forest carried
# into a full lake at the same saddle that the solve sent on to a lower side.
# Since 30 October (river-straights) 95 agrees in the first two passes and
# 65, the first held terrain, takes its place. Since lakes touching at one
# level are one body (lake-bodies-2026-11-06) 65, 150 and 188 agree in the
# first pass; 173 was the one terrain among 700 that needed the held pass.
# Since the rainforest evaporates at its own coefficient (97a50da4d) 173
# agrees in the first pass, and 643 is the first among 1,501 that needs it.
# Since water is shared by the neighbours' true bearings (GR4, 10 Dec 2026)
# 643 agrees in the first pass and 892 is the first among 1,600.
@pytest.mark.parametrize("seed", [892])
def test_lakes_trading_water_at_one_level_agree_once_their_channels_are_held(seed):
    import world.settled_water as settled_water
    model, fields, graph, cfg = terraced_world(seed)
    routing = model.lake_routing["channel_routing"]
    assert routing["agreed"] and not routing["storage_change_lakes"]
    assert routing["solves"] > 2 * settled_water.ROUTING_ROUNDS  # in the held pass
    for node in model.lake_nodes:
        scale = max(node.inflow_m3yr + node.precipitation_m3yr, 1.)
        assert abs(node.storage_change_m3yr) <= 1e-9 * scale
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"


# Main before 6 November left 6 of the 301 stepped terrains with lakes and
# channels that never agreed: clusters of 40 or more full lakes that kept
# changing (34, 173, 230) and cycles the holds did not break (3, 53, 127).
# The lakes that traded water there brimmed at one level and touched across
# ground at that level. As one body each, with one way out, they agree.
# Since the rainforest evaporates at its own coefficient (97a50da4d) 53 and
# 127 agree kept apart too; 12 and 65 are the others among 0-300 that do not.
# Since overflow on a flat saddle goes to the hollow it reaches (LK-B1,
# epoch 245) 65 and 173 agree kept apart; 29 and 126 take their places.
@pytest.mark.parametrize("seed", [3, 12, 29, 34, 126, 230])
def test_lakes_touching_at_one_level_settle_as_one_body(seed, monkeypatch):
    import world.lake_equilibrium as lake_equilibrium
    model, fields, graph, cfg = terraced_world(seed)
    routing = model.lake_routing["channel_routing"]
    assert routing["agreed"] and not routing["storage_change_lakes"]
    for node in model.lake_nodes:
        scale = max(node.inflow_m3yr + node.precipitation_m3yr, 1.)
        assert abs(node.storage_change_m3yr) <= 1e-9 * scale
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"
    # Kept apart, they never agree.
    monkeypatch.setattr(lake_equilibrium, "_level_bodies", lambda pools, ground: [])
    assert not terraced_world(seed)[0].lake_routing["channel_routing"]["agreed"]


@pytest.mark.parametrize("seed", [53, 127, 132, 164])
def test_historical_stepped_lakes_close_without_storage_fallback(seed):
    # Earlier stepped cohorts recorded different holdouts before and after
    # runoff changes. These complement the current mechanism-witness seeds.
    model, fields, graph, cfg = terraced_world(seed)
    routing = model.lake_routing["channel_routing"]
    assert routing["agreed"] and not routing["storage_change_lakes"]
    for node in model.lake_nodes:
        scale = max(node.inflow_m3yr + node.precipitation_m3yr, 1.)
        assert abs(node.storage_change_m3yr) <= 1e-9 * scale
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"


# Seed 892 was the one terrain among 1,501 that never agreed: a body at 250 m
# with two hollows below its level ground, each fed by the body's overflow.
# Its water left before the hollow it passed filled, and the channels drawn
# over each state sent the water so that the next solve filled the other
# hollow instead (stepped-lake-fill-order-2026-11-11). Filled first, both
# join the body, in the last pass.
def test_a_level_body_fills_the_hollows_beside_it_before_its_water_leaves(monkeypatch):
    import world.settled_water as settled_water
    model, fields, graph, cfg = terraced_world(892)
    routing = model.lake_routing["channel_routing"]
    assert routing["agreed"] and not routing["storage_change_lakes"]
    assert routing["solves"] > 3 * settled_water.ROUTING_ROUNDS
    for node in model.lake_nodes:
        scale = max(node.inflow_m3yr + node.precipitation_m3yr, 1.)
        assert abs(node.storage_change_m3yr) <= 1e-9 * scale
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"
    # Its water leaving first, it never agrees.
    solve = settled_water.solve_with_author_constraints
    monkeypatch.setattr(settled_water, "solve_with_author_constraints",
                        lambda *args, fill_beside=False, **kwargs: solve(*args, **kwargs))
    assert not terraced_world(892)[0].lake_routing["channel_routing"]["agreed"]


def test_overflow_sent_into_a_lake_at_its_level_never_comes_round(lakes_apart):
    # The held pass sends overflow the forest carries into a full lake at the
    # same saddle there, but not into one whose own overflow comes this way:
    # the water would run round between them. b fills alone and overflows
    # into a; a's overflow, sent to b, leaves for the sea.
    geometry, forcing = two_hollows_at_one_saddle(runoff_a=1e9)
    a, b = (node.id for node in geometry.hierarchy.nodes)
    path = next(route for route in geometry.spill_routes(a)
                if geometry.hierarchy.owner.ravel()[route.terminal] == b)
    for level in (False, True):
        result = solve_equilibrium(geometry, forcing, spill_targets={path.cells: path.terminal},
                                   level_targets=level)
        assert {(transfer.source, transfer.receiving) for transfer in result.transfers} == {(b, a), (a, 0)}


def test_one_spill_path_can_carry_overflow_to_two_lakes(lakes_apart):
    # Stepped terrain 261 on main: a lake's overflow went first to where the
    # drawn course took it, a hollow that then filled and overflowed back
    # into the lake, and after that down the path to its own end. Both were
    # added up as one transfer to the last lake reached, whose budget took
    # in water that never reached it, and settling the water failed.
    geometry, forcing = two_hollows_at_one_saddle(runoff_a=3e10, runoff_b=0.)
    height, width = geometry.elevation.shape
    z = np.array(geometry.elevation)
    z[6, 10], z[5, 10] = 600., 700.  # a higher hollow that overflows into the first
    geometry = StorageGeometry(Grid(width, height, 300.), z, z > 0)
    owner = geometry.hierarchy.owner
    a, b, high = int(owner[4, 11]), int(owner[4, 13]), int(owner[6, 10])
    path = geometry.spill_routes(a)[0]
    routes = geometry.spill_routes
    geometry.spill_routes = lambda node: (path,) if node == a else routes(node)
    result = solve_equilibrium(geometry, forcing, spill_targets={path.cells: 6 * width + 10})
    sent = {transfer.receiving: transfer.rate_m3 for transfer in result.transfers
            if transfer.source == a}
    assert set(sent) == {b, high} and all(transfer.cells == path.cells for transfer in result.transfers
                                          if transfer.source == a)
    for pool in result.pools:
        if pool.node in (b, high):  # no runoff of their own: all they hold came over
            assert pool.runoff_in_m3 == pytest.approx(0., abs=1e-3)


def test_lakes_that_cannot_agree_record_the_difference_as_storage(monkeypatch):
    import world.settled_water as settled_water
    monkeypatch.setattr(settled_water, "ROUTING_ROUNDS", 1)
    model, fields, graph, cfg = rough_world(0)
    routing = model.lake_routing["channel_routing"]
    assert not routing["agreed"] and routing["storage_change_lakes"]
    # Still routed whole on the forest: every check of the saved world holds.
    assert discharge_continuity(fields, graph).status == "pass"
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "pass"


def shared_crest_world(crest_m3=70.):
    """Three lakes at one level, two of them sharing an outlet crest.

    Cells in a row: lake C, C's crest, a dry step, the shared crest X, lake
    A, lake B, a dry reach, the sea. C overflows into A and A into B, each
    brimming at the same saddle, so both overflows join the outflow that
    leaves B across X: the step onto X carries C's overflow, which A and B
    both lose water from before it leaves.
    """
    fields = {
        "channel_receiver": np.array([[-1, 2, 3, 6, -1, -1, 7, -1]]),
        "discharge_mean_m3s": np.array([[0., 100., 100., crest_m3, 0., 0., crest_m3, 0.]]),
        "lake_id": np.array([[2, -1, -1, -1, 0, 1, -1, -1]]),
        "land": np.array([[1, 1, 1, 1, 1, 1, 1, 0]], dtype=bool),
    }

    def lake(lid, inflow, rain, evaporation, outflow):
        return {"id": lid, "annual_water_balance_m3": {
            "inflow": inflow, "direct_precipitation": rain, "evaporation": evaporation,
            "seepage": 0., "outflow": outflow, "storage_change": 0.}}

    def transfer(cells, source, receiving, amount, joins):
        return {"cells": cells, "source_lake": source, "receiving_lake": receiving,
                "to_ocean": receiving < 0, "joins_outflow": joins, "seasonal_m3": [amount]}

    graph = {"lakes": [lake(2, 100., 0., 0., 100.), lake(0, 100., 0., 25., 75.), lake(1, 75., 5., 10., 70.)],
             "lake_routing": {"season_weights": [1.], "seconds_per_year": 1.,
                              "outlet_entries": [{"cell": 1, "lake": 2}, {"cell": 3, "lake": 1}],
                              "transfers": [transfer([0, 1, 2, 3], 2, 0, 100., True),
                                            transfer([4, 3, 6], 0, 1, 75., True),
                                            transfer([5, 3, 6, 7], 1, -1, 70., False)]}}
    return fields, graph


def test_a_step_onto_a_shared_crest_may_fall_by_every_lake_leaving_across_it():
    # Seeds 103 and 108 kept at their 420 Myr ice-age eras failed
    # publication near the south pole: overflow sent into a lake brimming at
    # another's saddle reached the crest they share, and the step onto it
    # fell by both lakes' losses where only the crest owner's were allowed.
    fields, graph = shared_crest_world()
    assert discharge_continuity(fields, graph).status == "pass"
    # More than both lakes lose is still a loss on dry ground.
    fields, graph = shared_crest_world(crest_m3=60.)
    report = discharge_continuity(fields, graph)
    assert report.status == "error" and report.evidence["falling_steps"] == 1


def test_a_lake_draining_its_own_storage_closes_its_budget():
    # Seed 106 kept at its 420 Myr ice age: the lakes never agreed with the
    # channels, and one near the south pole was left with nothing reaching
    # it, draining its storage. Each term is saved to 1e-3 m3, and the
    # closure measured against an inflow side of zero failed publication.
    from world.lake_validation import _budget_closes
    budget = {"inflow": 0.0, "direct_precipitation": 0.0, "evaporation": 667231444.776,
              "seepage": 162834298.272, "outflow": 3212383754.453, "storage_change": -4042449497.5}
    assert _budget_closes(budget)
    assert not _budget_closes(budget | {"outflow": 3212383754.453 + 1e5})


def test_reach_medians_keep_missing_samples_and_half_cell_ties():
    from world.hydrology import _reach_median
    rng = np.random.default_rng(702)
    for n in (1, 2, 3, 4, 17, 32, 33, 98):
        a = rng.standard_normal(n)
        assert _reach_median(a) == np.nanmedian(a)
        if n > 1:
            a[0] = np.nan
            assert _reach_median(a) == np.nanmedian(a)

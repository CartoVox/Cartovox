"""Production lake routing model 2: settled lakes on actual-ground routing."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world.channel_validation import channel_height_check
from world.config import CONFIG
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from world.lake_validation import check_lake_routing
from world.sphere import Grid


def one_cell_hollow(**overrides):
    settings = dict(width=12, height=6, radius_km=20., erosion_passes=0,
                    lake_evaporation_scale=0., lake_seepage_mm_yr=0.)
    cfg = replace(CONFIG, **(settings | overrides))
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    elevation = np.full((6, 12), 1000.)
    elevation[:, 0] = -10.
    elevation[:, 1] = 500.
    elevation[3, 5] = 100.
    return cfg, grid, elevation, elevation > 0


def saved(model, land):
    """The archive fields a validator reads: hydrology export plus ground."""
    return model.export_fields() | {'land': land, 'elevation': model.elev.astype(np.float32)}


def audit(model, land, cfg):
    return check_lake_routing(saved(model, land), build_hydrology_graph(model),
                              radius_km=cfg.radius_km)


def test_small_deep_hollow_fills_spills_and_its_outflow_is_replayed():
    cfg, grid, elevation, land = one_cell_hollow()
    model = Hydrology(grid, cfg, elevation, land, np.full(land.shape, 1000.),
                      np.full(land.shape, 20.)).run()
    (node,) = [n for n in model.lake_nodes if (n.cells == [3, 5]).all(axis=1).any()]
    assert node.hydrologically_open and node.outflow_m3yr > 0
    assert model.water[3, 5] and not model.is_river[3, 5]
    assert node.inflow_m3yr + node.precipitation_m3yr == pytest.approx(node.outflow_m3yr)
    (transfer,) = [t for t in model.lake_routing['transfers'] if t['source_lake'] == node.id]
    assert transfer['cells'][0] == 3 * 12 + 5 and node.outlet_cell == transfer['cells'][1]
    assert model.lake_outlet.reshape(-1)[node.outlet_cell]
    report = audit(model, land, cfg)
    assert report.status == 'pass', report
    # Runoff is saved as float32, so the replay closes to its precision.
    assert report.evidence['global_relative_closure'] < 1e-7


def test_saved_audit_rejects_discharge_corruption_and_needs_its_marker():
    cfg, grid, elevation, land = one_cell_hollow(lake_evaporation_scale=.2)
    climate = SimpleNamespace(season_weights=np.array([.1, .2, .3, .4]), seasons={
        name: {'precip_mm': np.full(land.shape, rain), 'temperature': np.full(land.shape, temp)}
        for name, rain, temp in zip(cfg.seasons, [500, 1000, 1500, 800], [5, 15, 25, 15])})
    model = Hydrology(grid, cfg, elevation, land, np.full(land.shape, 1000.),
                      np.full(land.shape, 15.), climate=climate).run()
    fields = saved(model, land)
    graph = build_hydrology_graph(model)
    report = check_lake_routing(fields, graph, radius_km=cfg.radius_km)
    assert report.status == 'pass', report
    fields['discharge_spring_m3s'] = fields['discharge_spring_m3s'].copy()
    fields['discharge_spring_m3s'][2, 3] += 1
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == 'error'
    del fields['lake_routing_schema']
    with pytest.raises(ValueError, match='archive model marker'):
        check_lake_routing(fields, graph, radius_km=cfg.radius_km)


@pytest.mark.parametrize("precipitation, sign", [(0., 1), (1000., -1)])
def test_saved_audit_counts_the_water_used_to_hold_a_lake_level(precipitation, sign):
    from world.feature_edits import configure_hydrology_feature_removals

    cfg, grid, elevation, land = one_cell_hollow(lake_seepage_mm_yr=20.)
    model = Hydrology(grid, cfg, elevation, land, np.full(land.shape, precipitation),
                      np.full(land.shape, 20.))
    configure_hydrology_feature_removals(grid, model, [{
        "domain": "hydrology", "feature_type": "lake", "action": "fill",
        "lat": grid.lat_deg[3], "lon": grid.lon_deg[5], "level_m": 200.,
    }])
    model.run()
    graph = build_hydrology_graph(model)
    (lake,) = [row for row in graph["lakes"] if row["routing"].get("authored_level")]
    assert lake["level_m"] == 200.
    budget = lake["annual_water_balance_m3"]
    assert budget["author_exchange"] * sign > 0.
    fields = saved(model, land)
    report = check_lake_routing(fields, graph, radius_km=cfg.radius_km)
    assert report.status == "pass", report
    del budget["author_exchange"]
    assert check_lake_routing(fields, graph, radius_km=cfg.radius_km).status == "error"


def test_a_forged_spill_path_that_climbs_is_rejected():
    cfg, grid, elevation, land = one_cell_hollow()
    model = Hydrology(grid, cfg, elevation, land, np.full(land.shape, 1000.),
                      np.full(land.shape, 20.)).run()
    graph = build_hydrology_graph(model)
    record = graph['lake_routing']['transfers'][0]
    # Swap the crest for an inner hollow cell: the path would leave the lake
    # uphill through dry ground instead of at its level.
    record['cells'] = [record['cells'][0], 3 * 12 + 6, *record['cells'][2:]]
    report = check_lake_routing(saved(model, land), graph, radius_km=cfg.radius_km)
    assert report.status == 'error' and report.evidence['spill_path_failures']


@pytest.mark.parametrize('mode', ['sealed', 'authored_land', 'excluded_lake'])
def test_author_masks_keep_the_hollow_dry_and_pass_its_water_on(mode):
    cfg, grid, elevation, land = one_cell_hollow()
    mask = np.zeros_like(land)
    mask[3, 5] = True
    model = Hydrology(grid, cfg, elevation, land, np.full(land.shape, 1000.),
                      np.full(land.shape, 15.), sealed=mask if mode == 'sealed' else None)
    if mode == 'authored_land':
        model.authored_land_mask = mask
    if mode == 'excluded_lake':
        model.lake_exclusion_mask = mask
    model.run()
    report = audit(model, land, cfg)
    assert report.status == 'pass', report
    fields = model.export_fields()
    if mode == 'sealed':
        assert fields['hydrology_runoff_source'][3, 5]
    assert not model.water[3, 5] and model.lake_id[3, 5] == -1
    (hollow,) = model.lake_routing['authored_dry_hollows']
    assert hollow['reason'] == ('lake removal' if mode == 'excluded_lake' else
                                'sealed ground' if mode == 'sealed' else 'authored land')
    records = model.lake_routing['terminal_hollow_records']
    assert any(r['kind'] == 'authored_dry' and r['outflow_m3yr'] > 0 for r in records)
    if mode == 'excluded_lake':
        assert model.lake_exclusion_counts[(3, 5)] == 1


@pytest.mark.parametrize('terrain', ['tilted_plane', 'cone', 'two_sided_ridge', 'closed_bowl',
                                     'island_chain', 'saddle_pass', 'all_ocean', 'flat_land'])
def test_analytical_terrain_accounts_close_and_no_dry_channel_climbs(terrain):
    from world import reference_worlds
    cfg = replace(CONFIG, width=65, height=33, erosion_passes=0)
    if terrain in ('all_ocean', 'flat_land'):
        z = np.full((33, 65), -100. if terrain == 'all_ocean' else 100.)
        land = z > 0
    else:
        fields = getattr(reference_worlds, terrain)(65, 33).fields
        z, land = fields['elevation'], fields['land']
    model = Hydrology(Grid(65, 33, cfg.radius_km), cfg, z, land, np.full(z.shape, 1000.),
                      np.full(z.shape, 15.)).run()
    report = audit(model, land, cfg)
    assert report.status == 'pass', report
    graph = build_hydrology_graph(model)
    climb = channel_height_check(model.elev, land, model.lake, graph['river_reaches'])
    assert climb.status != 'error', climb


def bowl_with_side_pit(rain_mm, temperature_c, evaporation_scale=1.):
    """An island with a broad main hollow and a smaller pit on its rim slope.

    The island fills the northern half of a 40x40 globe, from 79 to 11 N,
    with its hollow at 43 N, the Great Basin's latitude; the southern half
    is sea. The soil's demand is read from each latitude's sunlight
    (Priestley and Taylor's, world/soil_water.py), so a Great Basin year
    needs the Great Basin's sun: on a 40x20 globe the hollow sat at 4.5 S.
    """
    cfg = replace(CONFIG, width=40, height=40, radius_km=600., erosion_passes=0,
                  lake_evaporation_scale=evaporation_scale, river_threshold_km2=1.,
                  river_convergence_min=0.)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    yy, xx = np.mgrid[:40, :40]
    z = np.full((40, 40), -50.)
    land = (yy > 1) & (yy < 18) & (xx > 1) & (xx < 38)
    distance = np.hypot((xx - 20) / 9., (yy - 10) / 5.)
    z[land] = 400. + 300. * np.clip(distance[land], 0, 2)
    z[(distance < 1) & land] = 200. + 250. * distance[(distance < 1) & land]
    z[10, 13] = 330.                     # a side pit in the hollow's dry rim
    return cfg, grid, z, land, np.full(z.shape, rain_mm), np.full(z.shape, temperature_c)


def winter_wet(cfg, land, rain_mm, temperature_c):
    """A desert whose year's rain falls in a cool midwinter (8 C), as the
    Great Basin's does, and the rest of the year at ``temperature_c``.

    Since a9df3f70 the rivers run on the soil's Thornthwaite-Mather balance,
    which passes nothing on in a month whose rain the demand can take, so
    the same rain spread evenly through a hot year runs nothing off and no
    hollow holds water. A cool wet season fills the hollows; the hot rest
    of the year evaporates them.

    Each season has its own sun (the planet's declination; midwinter is the
    northern winter), so the wet season is a winter at the hollow's 43 N: a
    low sun whose demand leaves the winter rain to the soil, as the Great
    Basin's does, where an equinox sun all year would take it.
    """
    from world.orbit import solar_declination
    rates = (rain_mm / .25, 0., 0., 0.)
    temperatures = (8., temperature_c, temperature_c, temperature_c)
    declinations = [float(np.rad2deg(solar_declination(cfg.axial_tilt_deg, phase)))
                    for phase in (0., .25, .5, .75)]
    return SimpleNamespace(season_weights=np.full(4, .25), seasons={
        name: {'precip_mm': np.full(land.shape, rate), 'temperature': np.full(land.shape, t),
               'declination_deg': declination}
        for name, rate, t, declination in zip(cfg.seasons, rates, temperatures, declinations)})


def test_dry_rim_of_a_closed_lake_drains_down_to_it_never_over_the_saddle():
    cfg, grid, z, land, rain, temp = bowl_with_side_pit(120., 28.)
    model = Hydrology(grid, cfg, z, land, rain, temp,
                      climate=winter_wet(cfg, land, 120., 28.)).run()
    closed = [n for n in model.lake_nodes if not n.hydrologically_open]
    assert closed, 'arid hollow should hold a closed lake'
    graph = build_hydrology_graph(model)
    climb = channel_height_check(model.elev, land, model.lake, graph['river_reaches'])
    assert climb.evidence.get('uphill_dry_edges', 0) == 0
    down = model.channel_downstream
    dry = land.reshape(-1) & ~model.water.reshape(-1) & (down >= 0)
    assert (model.elev.reshape(-1)[down[dry]] <= model.elev.reshape(-1)[dry] + 1e-9).all()
    assert audit(model, land, cfg).status == 'pass'


def test_a_basin_that_cannot_wet_one_cell_paints_no_minimum_pool():
    cfg, grid, z, land, rain, temp = bowl_with_side_pit(0., -30.)
    model = Hydrology(grid, cfg, z, land, rain, temp).run()
    assert not model.water.any() and not model.lake_nodes
    assert all(r['kind'] != 'authored_dry' for r in model.lake_routing['terminal_hollow_records'])


def test_side_pit_fills_and_spills_in_wet_climates_and_holds_its_own_water_in_dry_ones():
    wet_cfg, grid, z, land, rain, temp = bowl_with_side_pit(2400., 8.)
    wet = Hydrology(grid, wet_cfg, z, land, rain, temp).run()
    side = int(wet.lake_id[10, 13])
    assert side >= 0 and next(node for node in wet.lake_nodes if node.id == side).hydrologically_open
    dry_cfg, grid, z, land, rain, temp = bowl_with_side_pit(60., 35., evaporation_scale=3.)
    dry = Hydrology(grid, dry_cfg, z, land, rain, temp,
                    climate=winter_wet(dry_cfg, land, 60., 35.)).run()
    pit = 10 * 40 + 13
    side_records = [r for r in dry.lake_routing['terminal_hollow_records'] if r['pit'] == pit]
    side_lakes = [n for n in dry.lake_nodes if n.pit == pit]
    # Either a separate closed pool or an unpainted subgrid terminal; never
    # water silently credited to the main hollow's lake.
    assert side_records or (side_lakes and not side_lakes[0].hydrologically_open)
    for model, cfg in ((wet, wet_cfg), (dry, dry_cfg)):
        assert audit(model, land, cfg).status == 'pass'


def test_an_arid_hollow_that_evaporates_its_water_shows_a_playa_not_a_lake():
    cfg, grid, z, land, rain, temp = bowl_with_side_pit(30., 35., evaporation_scale=4.)
    model = Hydrology(grid, cfg, z, land, rain, temp,
                      climate=winter_wet(cfg, land, 30., 35.)).run()
    playas = [r for r in model.lake_routing['terminal_hollow_records'] if r['kind'] == 'playa']
    assert playas
    floor = np.asarray(playas[0]['shoreline_cells'])
    assert model.salt_pan.reshape(-1)[floor].all()
    assert (model.lake_id.reshape(-1)[floor] == -1).all()
    assert (model.lake_depth.reshape(-1)[floor] == 0).all()
    assert (model.lake_regime_id.reshape(-1)[floor] == 5).all()
    # Its own closed basin, never merged with a lake's.
    basins = model.drainage_basin_id.reshape(-1)
    for node in model.lake_nodes:
        assert basins[node.pit] != basins[floor[0]]
    assert audit(model, land, cfg).status == 'pass'


@pytest.mark.parametrize("outlet", ["west", "east"])
def test_a_spill_arriving_across_a_full_lakes_level_neck_leaves_the_neck_to_the_lake(outlet):
    # Two hollows merge into one full lake whose level is exactly the height
    # of the three-cell neck between them. An upstream lake's spill path
    # descends onto that neck. The neck is the lake's own surface: claiming
    # it for the incoming path split the lake (a small-planet default build
    # failed with "standing water must be one connected surface").
    z = np.full((12, 20), 1000.)
    z[:, 0] = z[:, -1] = -10.
    z[7, 6] = z[7, 10] = 100.
    z[7, 7:10] = 300.
    course, drop = (range(5, 0, -1), 40.) if outlet == "west" else (range(11, 19), 25.)
    for step, col in enumerate(course):
        z[7, col] = 300. - drop * step
    z[2, 8], z[3, 8], z[4, 8], z[5, 8], z[6, 8] = 500., 600., 500., 400., 300.
    cfg = replace(CONFIG, width=20, height=12, radius_km=20., erosion_passes=0,
                  lake_evaporation_scale=0., lake_seepage_mm_yr=0.)
    land = z > 0
    model = Hydrology(Grid(20, 12, 20.), cfg, z, land, np.full(land.shape, 1000.),
                      np.full(land.shape, 20.)).run()
    (merged,) = [n for n in model.lake_nodes if len(n.cells) == 2 and n.level_m == 300.]
    assert {tuple(c) for c in merged.cells} == {(7, 6), (7, 10)}
    assert any(t["receiving_lake"] == merged.id for t in model.lake_routing["transfers"])
    report = audit(model, land, cfg)
    assert report.status == "pass", report


def test_a_lake_spilling_into_a_neighbour_at_its_own_level_leaves_over_its_crest():
    # Two hollows and the outside meet at one two-cell saddle at 300 m. The
    # lower hollow fills first and spills into its neighbour while that one
    # is still filling; then both brim at the saddle, an equal head. The
    # arriving spill stopped at the receiving level, which is the source's
    # own crest, so its outlet was never claimed and the source's surface
    # folded its crest back into itself (thin_cold quick builds failed with
    # "Channel routing contains a cycle"). Brimming at one level and touching
    # across the saddle, the two are now one lake, which leaves over the
    # crest to the sea.
    z = np.full((12, 20), 1000.)
    z[:, 0] = z[:, -1] = -10.
    z[8, 11] = 100.                      # the lower hollow, filled first
    z[5, 10] = 200.                      # its neighbour across the saddle
    z[7, 10] = z[6, 9] = 300.            # the crest; only (6, 9) meets the outside
    for col in range(1, 9):
        z[6, col] = 300. - 10. * (9 - col)
    cfg = replace(CONFIG, width=20, height=12, radius_km=20., erosion_passes=0,
                  lake_evaporation_scale=0., lake_seepage_mm_yr=0.)
    land = z > 0
    model = Hydrology(Grid(20, 12, 20.), cfg, z, land, np.full(land.shape, 1000.),
                      np.full(land.shape, 20.)).run()
    lake = model.lake_id[8, 11]
    assert model.lake_id[5, 10] == lake
    assert next(node for node in model.lake_nodes if node.id == lake).level_m == 300.
    (transfer,) = [t for t in model.lake_routing['transfers'] if t['source_lake'] == lake]
    assert transfer['to_ocean']
    down = model.channel_downstream
    assert np.sort(model.channel_order).tolist() == list(range(z.size))
    # Out over the crest to the sea.
    cell, course = 8 * 20 + 11, []
    while down[cell] >= 0:
        cell = int(down[cell])
        course.append(cell)
    assert course[:3] == [7 * 20 + 10, 6 * 20 + 9, 6 * 20 + 8] and not land.reshape(-1)[cell]
    report = audit(model, land, cfg)
    assert report.status == 'pass', report


def test_only_standing_water_holds_a_seasons_overflow_back():
    """A pool that brims with no wet cell passes its inflow on in the seasons
    it arrived; a lake buffers part of it toward the seasons' lengths."""
    from world.settled_water import OUTFLOW_SEASON_SHARE, outflow_allocation
    net = np.array([60., 20., 5., 15.])
    weights = np.full(4, .25)
    dry = outflow_allocation(net, weights, standing=False)
    np.testing.assert_allclose(dry, net / net.sum())
    lake = outflow_allocation(net, weights, standing=True)
    np.testing.assert_allclose(lake, OUTFLOW_SEASON_SHARE * weights + (1 - OUTFLOW_SEASON_SHARE) * net / net.sum())
    # Each season the dry pool passes on at least the share that reached it,
    # which is what keeps the channel past its saddle from losing water.
    assert (dry * net.sum() >= net - 1e-9).all()
    assert (lake * net.sum() < net).any()
    np.testing.assert_allclose(outflow_allocation(np.zeros(4), weights, standing=False), weights)

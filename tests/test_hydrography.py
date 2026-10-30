"""Synthetic acceptance cases for Hydrology V2 terrain conditioning."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from world.config import CONFIG
from world.hydrography import condition_terrain, priority_flood
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from world.health import build_simulation_health
from world.feature_edits import (apply_hydrology_feature_removals,
                                 configure_hydrology_feature_removals)
from world.sphere import Grid
from world.surface_topology import neighbours


def _island_grid(width=64, height=32):
    grid = Grid(width, height, CONFIG.radius_km)
    yy, xx = np.mgrid[:height, :width]
    cy, cx = height // 2, width // 2
    r2 = ((yy - cy) / 11.0) ** 2 + ((xx - cx) / 18.0) ** 2
    land = r2 < 1.0
    elevation = np.where(land, 120.0 + (1.0 - r2) * 900.0, -3000.0)
    return grid, elevation, land


def test_priority_flood_routes_a_crater_to_the_ocean_without_loops():
    grid, elevation, land = _island_grid()
    cy, cx = grid.h // 2, grid.w // 2
    elevation[cy - 2:cy + 3, cx - 3:cx + 4] -= 900.0
    filled, parent = priority_flood(grid, elevation, land)
    assert filled[cy, cx] > elevation[cy, cx]

    parent = parent.reshape(-1)
    cursor = cy * grid.w + cx
    seen = set()
    for _ in range(grid.h * grid.w):
        assert cursor not in seen
        seen.add(cursor)
        if not land.reshape(-1)[cursor]:
            break
        cursor = int(parent[cursor])
    assert not land.reshape(-1)[cursor]


def test_conditioning_inventory_records_spill_and_preserves_deep_basin():
    grid, elevation, land = _island_grid()
    cy, cx = grid.h // 2, grid.w // 2
    elevation[cy - 3:cy + 4, cx - 5:cx + 6] -= 1200.0
    cfg = replace(
        CONFIG, width=grid.w, height=grid.h,
        hydro_micro_depression_area_km2=1.0,
        hydro_breach_max_depth_m=10.0)
    result = condition_terrain(grid, cfg, elevation, land, propose_repairs=True)
    assert result.basins
    basin = max(result.basins, key=lambda item: item.maximum_depth_m)
    assert basin.conditioning == "preserve"
    assert basin.spill_elevation_m > basin.pit_elevation_m
    assert basin.outlet_cell != basin.pit
    assert result.depression_id[cy, cx] >= 0
    assert result.diagnostics["preserved_basins"] >= 1


def test_micro_depression_is_classified_for_fill():
    grid, elevation, land = _island_grid()
    cy, cx = grid.h // 2, grid.w // 2
    elevation[cy, cx] -= 40.0
    cfg = replace(
        CONFIG, width=grid.w, height=grid.h,
        hydro_micro_depression_area_km2=1.0e9,
        hydro_micro_depression_depth_m=100.0)
    result = condition_terrain(grid, cfg, elevation, land, propose_repairs=True)
    target = [b for b in result.basins if b.pit == cy * grid.w + cx]
    assert target and target[0].conditioning == "fill"


def test_continuous_flow_splits_runoff_between_bracketing_receivers():
    grid, elevation, land = _island_grid(80, 40)
    # Tilt the island toward a direction deliberately between E and SE.
    yy, xx = np.mgrid[:grid.h, :grid.w]
    elevation = np.where(land, elevation - xx * 8.0 - yy * 3.0, elevation)
    cfg = replace(CONFIG, width=grid.w, height=grid.h, erosion_passes=0)
    hydro = Hydrology(
        grid, cfg, elevation, land,
        np.full(elevation.shape, 1000.0), np.full(elevation.shape, 15.0))
    hydro.run()
    # Coastal land the sea surface floods is sea for water: no receivers.
    interior = hydro.routing_land & (hydro.max_slope > 1e-8) & ~hydro.water
    assert (land & ~hydro.routing_land).any()
    assert hydro.lake_routing['sea_boundary']['flooded_coastal_land_cells'] > 0
    weights = hydro.flow_fraction_a + hydro.flow_fraction_b
    np.testing.assert_allclose(weights[interior], 1.0, atol=1e-9)
    assert (hydro.flow_fraction_a[interior] > 0.0).any()
    assert (hydro.flow_fraction_b[interior] > 0.0).any()


def test_channel_graph_has_one_downstream_reach_and_no_loops():
    grid, elevation, land = _island_grid(80, 40)
    # The synthetic island's tributaries are all a cell or two long, which
    # is exactly what model version 3's convergence rule leaves undrawn; this
    # test is about the graph contract, so that rule is switched off here.
    cfg = replace(
        CONFIG, width=grid.w, height=grid.h, erosion_passes=0,
        river_threshold_km2=1.0, river_convergence_min=0.0)
    # The island straddles the equator (47 N to 50 S): an equatorial
    # lowland's year, Borneo's, 3,000 mm at 26 C. The soil's demand reads
    # each latitude's sun (world/soil_water.py): 1,600 mm at 12 C, a
    # mid-latitude coast's year, ran off 143 mm at the equator and 660 at
    # 47 N, where the network below was drawn when the demand ignored the
    # sun and that year ran off 845 mm everywhere.
    hydro = Hydrology(
        grid, cfg, elevation, land,
        np.full(elevation.shape, 3000.0), np.full(elevation.shape, 26.0)).run()
    assert hydro.river_reaches
    down = hydro.channel_downstream.reshape(hydro.land.shape)
    spill_steps = {(cells[i], cells[i + 1])
                   for record in hydro.lake_routing["transfers"]
                   for cells in [record["cells"]] for i in range(len(cells) - 1)}
    flat = np.arange(hydro.land.size).reshape(hydro.land.shape)
    # On even ground a channel may be swung onto another lower neighbour
    # (world/channel_wander.py).
    adjacent = neighbours(grid)
    lower_neighbour = (
        np.any(adjacent == down.reshape(1, -1), axis=0).reshape(down.shape)
        & (hydro.elev.reshape(-1)[np.maximum(down, 0)] < hydro.elev))
    allowed_receiver = (
        ((down == hydro.flow_receiver_a) & (hydro.flow_fraction_a > 0.0))
        | ((down == hydro.flow_receiver_b) & (hydro.flow_fraction_b > 0.0))
        | (down < 0) | hydro.water | lower_neighbour
        | np.vectorize(lambda cell, target: (int(cell), int(target)) in spill_steps)(flat, down))
    assert allowed_receiver[land].all()
    # A dry channel step never climbs the delivered ground.
    dry = land & ~hydro.water & (down >= 0)
    rise = hydro.elev.reshape(-1)[down[dry]] - hydro.elev[dry]
    assert (rise <= 1e-9).all()
    assert all(branch["terminal_kind"] != "loop"
               for branch in hydro.river_branches)
    for reach in hydro.river_reaches:
        assert isinstance(reach["downstream_reach"], int)
        path = reach["path"]
        assert path.size == np.unique(path).size
        assert reach["bankfull_width_m"] > 0.0
        assert reach["bankfull_depth_m"] > 0.0
        assert reach["geometry_xy"].shape[1] == 2
    # The cone's rivers run straight down its flanks and never meet: its
    # only confluences were two rivers running along the shore into one
    # another, which they no longer do (world/settled_water._shore_mouths).
    # A valley across the island gathers its flanks into trunks, and the
    # graph orders them.
    _, valley, _ = _island_grid(80, 40)
    rows = np.abs(np.arange(grid.h) - grid.h // 2)[:, None]
    valley = np.where(land, valley + 200.0 * rows, valley)
    gathered = Hydrology(
        grid, cfg, valley, land,
        np.full(elevation.shape, 3000.0), np.full(elevation.shape, 26.0)).run()
    order = {reach["id"]: reach["stream_order"] for reach in gathered.river_reaches}
    assert max(order.values()) > 1
    for reach in gathered.river_reaches:
        assert all(order[up] <= reach["stream_order"] for up in reach["upstream_reaches"])
    # 18 of 1,400 turns since d61ad19a seeds each river's drawn bends by
    # where it runs (14 before, 13 when reaches took the trunk's flow); 18
    # of 1,177 since channels swing on even ground (world/channel_wander.py).
    # The health check warns past 4.5%; this island is held well inside it.
    assert hydro.river_geometry_diagnostics["orthogonal_turn_share"] <= 0.02
    assert hydro.drainage_basin_id.shape == land.shape
    assert (hydro.drainage_basin_id[land] > 0).all()
    fields = hydro.export_fields()
    assert fields["groundwater_model_version"].shape == ()
    assert fields["groundwater_model_version"].dtype == np.int16
    assert fields["groundwater_model_version"] == 2
    assert fields["hydrology_routing_elevation_m"].dtype == np.float64
    np.testing.assert_array_equal(fields["hydrology_routing_elevation_m"], hydro.routing_elevation)
    np.testing.assert_array_equal(fields["hydrology_filled_elevation_m"], hydro.filled)
    for field in (
            "flow_angle_rad", "drainage_basin_id", "discharge_mean_m3s",
            "channel_regime_id", "stream_order", "channel_width_m"):
        assert field in fields
        assert fields[field].shape == land.shape
    graph = build_hydrology_graph(hydro)
    assert graph["model"] == "Hydrology V2"
    assert graph["groundwater"]["model_version"] == 2
    assert graph["groundwater"]["initialization"] == "periodic final-year recharge"
    assert fields['snow_model_version'] == 2
    assert fields['snowpack_initial_mm'].shape == land.shape
    assert fields['snow_accumulation_mm_yr'].shape == land.shape
    assert graph['snow']['model_version'] == 2
    assert 'annual surplus retained' in graph['snow']['initialization']
    assert fields['snow_reflection_model_version'] == 1
    assert fields['snow_reflection_annual_fraction'].dtype == np.float32
    assert fields['snow_reflection_annual_fraction'].shape == land.shape
    assert not fields['snow_reflection_annual_fraction'].any()
    assert graph['snow']['reflection']['model_version'] == 1
    assert graph['snow']['reflection']['seasons'] == ['annual']
    assert graph['snow']['reflection']['season_weights'] == [1.]
    del hydro.snow_reflection_model_version
    del hydro.snow_reflection_season_names
    del hydro.snow_reflection_seasonal_fraction
    assert 'snow_reflection_model_version' not in hydro.export_fields()
    assert 'snow_reflection_annual_fraction' not in hydro.export_fields()
    assert build_hydrology_graph(hydro)['snow']['reflection']['model_version'] is None
    del hydro.snow_model_version
    del hydro.snowpack_initial_mm
    del hydro.snow_accumulation_mm_yr
    assert hydro.export_fields()['snow_model_version'] == 1
    assert 'snowpack_initial_mm' not in hydro.export_fields()
    assert build_hydrology_graph(hydro)['snow']['model_version'] == 1
    del hydro.groundwater_model_version
    assert hydro.export_fields()["groundwater_model_version"] == 1
    assert build_hydrology_graph(hydro)["groundwater"]["model_version"] == 1
    assert graph["river_reaches"]
    assert graph["drainage_basins"]


def test_solved_lakes_are_nodes_and_channels_do_not_cross_them():
    grid, elevation, land = _island_grid(96, 48)
    cy, cx = grid.h // 2, grid.w // 2
    elevation[cy - 4:cy + 5, cx - 7:cx + 8] -= 1500.0
    cfg = replace(
        CONFIG, width=grid.w, height=grid.h, erosion_passes=0,
        river_threshold_km2=1.0, lake_min_area_km2=1.0,
        lake_min_depth_m=1.0, hydro_breach_max_depth_m=5.0,
        lake_evaporation_scale=0.2, lake_seepage_mm_yr=0.0)
    hydro = Hydrology(
        grid, cfg, elevation, land,
        np.full(elevation.shape, 2200.0), np.full(elevation.shape, 12.0)).run()
    assert hydro.lake_nodes
    assert hydro.lake.any()
    assert not (hydro.is_river & hydro.water).any()
    for node in hydro.lake_nodes:
        residual = (
            node.inflow_m3yr + node.precipitation_m3yr
            - node.evaporation_m3yr - node.seepage_m3yr
            - node.outflow_m3yr - node.storage_change_m3yr)
        assert abs(residual) < max(node.inflow_m3yr, 1.0) * 1e-10
        if node.hydrologically_open:
            assert node.outlet_cell >= 0
            assert node.outflow_m3yr > 0.0
        else:
            assert node.outlet_cell == -1
            assert node.outflow_m3yr == 0.0
    for branch in hydro.river_branches:
        path = branch["path"]
        assert not hydro.water.reshape(-1)[path].any()


def test_author_lake_exclusion_participates_in_the_flux_solve():
    grid, elevation, land = _island_grid(96, 48)
    cy, cx = grid.h // 2, grid.w // 2
    elevation[cy - 4:cy + 5, cx - 7:cx + 8] -= 1500.0
    cfg = replace(
        CONFIG, width=grid.w, height=grid.h, erosion_passes=0,
        river_threshold_km2=1.0, lake_min_area_km2=1.0,
        lake_min_depth_m=1.0, hydro_breach_max_depth_m=5.0,
        lake_evaporation_scale=0.2, lake_seepage_mm_yr=0.0)
    precipitation = np.full(elevation.shape, 2200.0)
    temperature = np.full(elevation.shape, 12.0)
    baseline = Hydrology(
        grid, cfg, elevation, land, precipitation, temperature).run()
    row, col = map(int, baseline.lake_nodes[0].cells[0])
    operation = {
        "id": "edit_lake_exclusion_1234", "enabled": True,
        "domain": "hydrology", "feature_type": "lake",
        "lat": float(grid.lat_deg[row]), "lon": float(grid.lon_deg[col]),
    }
    rebuilt = Hydrology(
        grid, cfg, elevation, land, precipitation, temperature)
    configure_hydrology_feature_removals(grid, rebuilt, [operation])
    rebuilt.run()
    report = apply_hydrology_feature_removals(grid, rebuilt, [operation])
    assert report[0]["status"] == "applied"
    assert report[0]["affected_cells"] > 0
    assert not rebuilt.water[row, col]
    assert rebuilt.lake_id[row, col] == -1


def test_small_open_lake_keeps_its_solved_outlet():
    grid, elevation, land = _island_grid(96, 48)
    cy, cx = grid.h // 2, grid.w // 2
    elevation[cy - 4:cy + 5, cx - 7:cx + 8] -= 1500.0
    cfg = replace(
        CONFIG, width=grid.w, height=grid.h, erosion_passes=0,
        river_threshold_km2=1.0, lake_min_area_km2=1.0e12,
        lake_min_depth_m=1.0e9, hydro_breach_max_depth_m=5.0,
        lake_evaporation_scale=0.2, lake_seepage_mm_yr=0.0)
    hydro = Hydrology(
        grid, cfg, elevation, land,
        np.full(elevation.shape, 2200.0), np.full(elevation.shape, 12.0)).run()
    small_open = [
        node for node in hydro.lake_nodes
        if node.regime == "small_freshwater_lake" and node.hydrologically_open
    ]
    assert small_open
    assert all(node.outlet_cell >= 0 for node in small_open)
    assert all(node.outflow_m3yr > 0.0 for node in small_open)
    assert hydro.river_diagnostics["open_lakes"] >= len(small_open)


def test_invalid_lake_topology_health_error_has_a_view_location():
    grid, elevation, land = _island_grid(96, 48)
    cy, cx = grid.h // 2, grid.w // 2
    elevation[cy - 4:cy + 5, cx - 7:cx + 8] -= 1500.0
    cfg = replace(
        CONFIG, width=grid.w, height=grid.h, erosion_passes=0,
        river_threshold_km2=1.0, lake_min_area_km2=1.0,
        lake_min_depth_m=1.0, hydro_breach_max_depth_m=5.0,
        lake_evaporation_scale=0.2, lake_seepage_mm_yr=0.0)
    hydro = Hydrology(
        grid, cfg, elevation, land,
        np.full(elevation.shape, 2200.0), np.full(elevation.shape, 12.0)).run()
    hydro.lake_nodes[0] = replace(
        hydro.lake_nodes[0], hydrologically_open=True, outlet_cell=-1)
    report = build_simulation_health(
        grid, cfg, elevation=elevation, land=land, hydrology=hydro)
    finding = next(check for check in report["checks"]
                   if check["id"] == "hydrology.lake_outlets")
    assert finding["status"] == "error"
    assert finding["location"]["layer"] == "drainage"


def test_snow_storage_and_melt_create_seasonal_discharge():
    grid, elevation, land = _island_grid(80, 40)
    shape = elevation.shape
    names = ("winter", "spring", "summer", "autumn")
    temps = (-12.0, 7.0, 18.0, 3.0)
    rains = (700.0, 900.0, 500.0, 650.0)
    seasons = {
        name: {
            "temperature": np.full(shape, temp),
            "precip_mm": np.full(shape, rain),
        }
        for name, temp, rain in zip(names, temps, rains)
    }
    climate = SimpleNamespace(
        seasons=seasons, season_weights=np.full(4, 0.25))
    cfg = replace(
        CONFIG, width=grid.w, height=grid.h, erosion_passes=0,
        river_threshold_km2=1.0)
    hydro = Hydrology(
        grid, cfg, elevation, land,
        np.full(shape, 687.5), np.full(shape, 4.0), climate=climate).run()
    assert hydro.discharge_seasonal_m3yr.shape[0] == 4
    assert float(hydro.snowmelt_fraction[land].max()) > 0.0
    assert float(hydro.discharge_peak_m3s[land].max()) > float(
        hydro.discharge_min_m3s[land].max())
    assert np.isin(hydro.channel_regime_id, (0, 1, 2, 3)).all()


def test_imported_land_cannot_be_flooded_by_a_new_lake():
    grid, elevation, land = _island_grid(96, 48)
    cy, cx = grid.h // 2, grid.w // 2
    elevation[cy - 4:cy + 5, cx - 7:cx + 8] -= 1500.0
    cfg = replace(CONFIG, width=grid.w, height=grid.h, erosion_passes=0,
                  river_threshold_km2=1.0, lake_min_area_km2=1.0,
                  lake_min_depth_m=1.0, hydro_breach_max_depth_m=5.0,
                  lake_evaporation_scale=0.2, lake_seepage_mm_yr=0.0)
    rain, temp = np.full(land.shape, 2200.0), np.full(land.shape, 12.0)
    baseline = Hydrology(grid, cfg, elevation.copy(), land, rain, temp).run()
    assert baseline.lake.any()
    hydro = Hydrology(grid, cfg, elevation.copy(), land, rain, temp)
    hydro.authored_land_mask = land.copy()
    hydro.run()
    assert not hydro.water.any()
    assert not hydro.lake_nodes
    assert not (hydro.is_river & hydro.water).any()
    # Uncovered surroundings of a regional import still solve their own lakes.
    outside = Hydrology(grid, cfg, elevation.copy(), land, rain, temp)
    outside.authored_land_mask = np.zeros_like(land)
    outside.run()
    np.testing.assert_array_equal(outside.lake, baseline.lake)


def test_river_records_keep_each_channel_to_one_sea_cell_and_branches_keep_their_paths():
    """Two channels reaching one sea cell from different shores are two rivers,
    and collapsing tributaries never rewrites a headwater branch's own path."""
    from dataclasses import replace
    from world.config import CONFIG
    from world.hydrology import Hydrology
    from world.sphere import Grid
    h, w = 24, 24
    rows, cols = np.mgrid[:h, :w]
    # The sea touches the land at one cell, (12, 0); two valleys reach it
    # from (11, 1) and (13, 1) on either side of a ridge along row 12.
    z = 40. + 6. * cols + 10. * np.abs(rows - 12)
    z[:, 0] = 600.
    z[12, 0] = -100.
    z[11, 1:], z[13, 1:] = 20. + 4. * np.arange(1, w), 20. + 4. * np.arange(1, w)
    z[12, 1:] = 400.
    cfg = replace(CONFIG, width=w, height=h, radius_km=400., erosion_passes=0,
                  river_threshold_km2=1.0, major_river_threshold_km2=1.0)
    land = z > 0
    model = Hydrology(Grid(w, h, 400.), cfg, z, land, np.full(land.shape, 2000.),
                      np.full(land.shape, 15.)).run()
    ends = {}
    for river in model.rivers:
        path = river["path"]
        last = int(path[-1]) if land.reshape(-1)[int(path[-1])] else int(path[-2])
        ends.setdefault(last, []).append(river)
    assert all(len(group) == 1 for group in ends.values())
    # Every channel end the branches reach is some river's own mouth.
    branch_ends = {int(b["path"][-1]) if land.reshape(-1)[int(b["path"][-1])] else int(b["path"][-2])
                   for b in model.river_branches}
    assert branch_ends == set(ends)
    sea_cells = [int(r["mouth"]) for r in model.rivers if not land.reshape(-1)[int(r["mouth"])]]
    assert len(sea_cells) > len(set(sea_cells))      # two rivers share a sea cell here
    paths = [tuple(map(int, branch["path"])) for branch in model.river_branches]
    assert len(set(paths)) == len(paths)
    assert all(river is not branch for river in model.rivers for branch in model.river_branches)

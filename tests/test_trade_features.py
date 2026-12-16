"""Replay trade edits through the same people and transport builders as drawn features."""
import numpy as np
import pytest

from tests.test_feature_civilization import _Civilization
from tests.test_recipe_roads import _lane_world
from tests.test_region_peoples import settled, small_levels  # noqa: F401
from tests.test_route_kinds_railways import _world
from tests.test_trade_history import richer_world, snapshot
from world.feature_edits import apply_civilization_feature_changes, configure_author_roads, report_author_roads
from world.override import get_world_overrides, save_world_overrides
from world.trade_features import feature_operations
from world.trade_ground import MODES
from world.trade_history import simulate


def planned(points, mode):
    return dict(schema_version=1, run_id="f"*32, region=None, modes=list(MODES),
                points=points, edges=[[0, 1, 0], [0, 2, 1], [1, 2, 0]],
                final=dict(modes=[mode, 1, 0], towns=[
                    dict(id="C1", name="North", parcel=0, founded=None, ended=None),
                    dict(id="s1", name="East", parcel=1, founded=None, ended=None),
                    dict(id="lh20_2", name="South", parcel=2, at=points[2],
                         role="frontier", founded=20, ended=None),
                    dict(id="lh10_4", name="Lost", parcel=4, founded=10, ended=30)]))


@pytest.mark.parametrize("mode", [1, 2, 3])
def test_projection_round_trips_rebuild_and_disable(tmp_path, mode):
    grid, routes = _world(build_roads=False)
    if mode == 2:
        routes, _ = _lane_world()
    points = [[float(grid.lon_deg[c]), float(grid.lat_deg[r])] for r, c in [(3, 2), (3, 11), (4, 3)]]
    run = planned(points, mode)
    operations = feature_operations(run)
    assert len(operations) == 2
    assert operations == feature_operations(run)
    save_world_overrides(str(tmp_path), {"feature_removals": operations})
    saved = get_world_overrides(str(tmp_path))["feature_removals"]
    assert saved == operations
    people = _Civilization(np.ones((8, 24), bool))
    report, = apply_civilization_feature_changes(grid, people, saved)
    assert report["status"] == "applied" and people.towns[-1]["author_name"] == "South"
    assert saved[0]["trade_role"] == "frontier"
    configure_author_roads(routes, saved)
    routes.build_routes()
    if mode == 2:
        routes.build_sea_lanes()
    if mode == 3:
        routes.build_author_railways()
    receipt, = report_author_roads(routes, saved)
    assert receipt["status"] == "applied" and receipt["ends"] == ["C1", "s1"]
    for op in saved:
        op["enabled"] = False
    assert not apply_civilization_feature_changes(grid, people, saved)
    configure_author_roads(routes, saved)
    assert not (routes.author_roads or routes.author_railways or routes.author_sea_lanes)


def test_live_run_collects_only_new_survivors_and_never_writes(tmp_path):
    root = richer_world(tmp_path)
    before = snapshot(root)
    run = simulate(root, {"span": 100}, 7)
    run["run_id"] = "a"*32
    ops = feature_operations(run)
    assert {op["action"] for op in ops} >= {"add", "draw"}
    assert len({op["id"] for op in ops}) == len(ops)
    run["region"] = ["r0123456789", "standard"]
    with pytest.raises(ValueError, match="Region"):
        feature_operations(run)
    assert snapshot(root) == before


def test_accept_refuses_busy_world_stale_preview_or_different_run(tmp_path, monkeypatch):
    from world import trade_preview
    from world.jobs import REGISTRY
    from studio_routes.jobs import post_living_history
    from world.manifest import atomic_write_json
    from world.storage import classify_path

    root = richer_world(tmp_path)
    (root/"world_config.json").write_text('{"seed": 42}')
    run = simulate(root, {"span": 100}, 7)
    run.update(run_id="e"*32, stamp=trade_preview._stamp(root))
    assert classify_path("history/trade/"+run["run_id"]+".json") == "authored"
    with trade_preview._lock:
        atomic_write_json(str(trade_preview._slot(root)), run)
    before = snapshot(root)
    send = lambda key: post_living_history("id", str(root), dict(mode="trade_apply", run_id=key), {})
    monkeypatch.setattr(REGISTRY, "live_world_ids", lambda: {"id"})
    busy = send(run["run_id"])
    assert busy.status == 409 and "current job" in str(busy.body)
    monkeypatch.setattr(REGISTRY, "live_world_ids", set)
    assert send("wrong").status == 409
    assert snapshot(root) == before
    (root/"overrides.json").write_text("{}")
    assert send(run["run_id"]).status == 409


def test_short_trade_link_keeps_distinct_cells_next_to_a_capital():
    grid, routes = _world(build_roads=False)
    points = [[float(grid.lon_deg[c]), float(grid.lat_deg[r])] for r, c in [(3, 2), (3, 3), (4, 3)]]
    edits = feature_operations(planned(points, 1))
    configure_author_roads(routes, edits)
    routes.build_routes()
    receipt, = report_author_roads(routes, edits)
    assert receipt["status"] == "applied"
    assert receipt["ends"] == ["C1", ""]


def test_region_town_and_link_reopen_only_on_their_own_grid(settled):  # noqa: F811
    from world import publication_journal as pj
    from world import region_gazetteer, region_peoples, trade_preview
    from world.manifest import atomic_write_json
    from world.trade_publish import accept
    from world.manifest import ensure_manifest, record_revision
    from world.trade_regions import frame_key

    root, rid, people, _ = settled
    folder = str(root)
    ground = region_peoples.Ground(folder, rid, "standard")
    frame = ground.finest.frame
    occupied = {tuple(p["cell"]) for p in people["places"]}
    cells = [ground.fraction(*pt) for pt in np.argwhere(ground.dry & ground.inside)[:100]
             if tuple(ground.finest_cell(*pt)) not in occupied][:3]
    points = [list(map(float, reversed(frame.lonlat_at(*p)))) for p in cells]
    scope = [rid, "standard"]
    run = planned(points, 1)
    site = dict(height_m=100, temp_annual_c=19, precip_mm=674, suitability=.8, port=False, population=250)
    ensure_manifest(folder, world_id=root.name, name="Delta", seed=11, project_status="completed")
    record_revision(folder, kind="generate", label="Delta")
    run.update(params=dict(span=100, start_year=0, tempo="steady"), realms=[], region=scope, local=dict(frame=frame_key(frame), sites={"lh20_2": site}),
               stamp=trade_preview._stamp(root, scope))
    with trade_preview._lock:
        atomic_write_json(str(trade_preview._slot(root)), run)
    accept(root, run["run_id"], "Delta trade")
    assert trade_preview.load(root) is None
    with pytest.raises(ValueError):
        accept(root, run["run_id"], "Delta trade")
    overrides = get_world_overrides(folder)
    town, link = overrides["feature_removals"]
    card = region_gazetteer.dossier(folder, rid, town["id"])
    assert card["place"]["at"] == pytest.approx(cells[2])
    assert card["place"]["name"] == "South"
    assert region_gazetteer.roads(folder, rid)["roads"][-1]["id"] == link["id"]
    grid, parent = _world(build_roads=False)
    edits = overrides["feature_removals"]
    configure_author_roads(parent, edits)
    assert not parent.author_roads
    assert not apply_civilization_feature_changes(grid, _Civilization(np.ones((8, 24), bool)), edits)
    pj.undo(root)
    restored = region_peoples.read(folder, *scope)
    assert restored["places"] == people["places"] and restored["roads"] == people["roads"]
    pj.redo(root)
    assert region_gazetteer.dossier(folder, rid, town["id"])["place"]["name"] == "South"


def test_river_proposal_replays_the_navigable_reaches_between_saved_landings():
    grid, routes = _world(build_roads=False)
    cells = [[3, c] for c in range(2, 12)]
    points = [[float(grid.lon_deg[c]), float(grid.lat_deg[r])] for r, c in cells]
    routes.hyd.river_reaches = [dict(id=7, cells=cells, mean_discharge_m3s=100,
                                    minimum_discharge_m3s=30, bankfull_width_m=24,
                                    bankfull_depth_m=2, channel_gradient=.0003)]
    run = planned([points[0], points[-1], [0, 0]], 4)
    run["courses"] = {"0": dict(points=points, ends=["C1", "s1"], reaches=[7], direction="both")}
    edits = feature_operations(run)
    configure_author_roads(routes, edits)
    routes.build_routes()
    routes.build_author_river_services()
    receipt, = report_author_roads(routes, edits)
    assert receipt["status"] == "applied"
    assert routes.river_service_reaches == [[7]]
    assert routes.river_service_ends == [["C1", "s1"]]
    assert not routes.roads


def test_a_busier_road_keeps_its_place_and_changes_rank():
    from world.trade_features import apply_promotions
    _, settlement = _world()
    settlement.build_routes()
    ends = settlement.road_ends[0]
    settlement.road_kind = list(settlement.road_class)
    settlement.road_kind[0] = settlement.road_class[0] = "track"
    settlement.route_feature_changes = {settlement._route_key("road", *ends):
                                        dict(action="keep", trade_upgrade="spur")}
    old = list(settlement.roads)
    apply_promotions(settlement)
    apply_promotions(settlement)
    assert settlement.road_kind[0] == settlement.road_class[0] == "spur"
    assert old == settlement.roads


def test_continent_edits_keep_their_frame_and_all_river_bends(tmp_path):
    from world.frames import LAEAFrame
    from world import trade_regions
    frame = LAEAFrame(70, 179, 10, 100, 80, 3400)
    cells = [[.3, .4], [.6, .5], [.35, .7], [.4, .54]]
    points = [list(map(float, reversed(frame.lonlat_at(*u)))) for u in cells]
    run = planned(points, 4)
    site = dict(height_m=100, temp_annual_c=19, precip_mm=674, port=False, population=250)
    run.update(local=dict(frame=trade_regions.frame_key(frame), sites={"lh20_2": site}),
               geometry=dict(scope={"continent": 3}),
               courses={"0": dict(points=[points[i] for i in (0, 3, 1)], ends=["C1", "s1"],
                                   reaches=[7, 8], direction="both")})
    edits = feature_operations(run)
    save_world_overrides(str(tmp_path), {"feature_removals": edits})
    town, route = trade_regions.continent_edits(str(tmp_path), 3, frame)
    assert town["author_name"] == "South"
    assert route["feature_type"] == "river_service"
    np.testing.assert_allclose(route["local_path"], [cells[i] for i in (0, 3, 1)])
    assert not trade_regions.continent_edits(str(tmp_path), 4, frame)

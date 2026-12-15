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


def test_two_steps_are_independently_undoable_and_cannot_replay_stale_ids(tmp_path):
    from world import trade_preview
    from world.trade_features import application, file_in_chronicle, state
    from world.historical_maps import update_historical_map
    from world.manifest import atomic_write_json, read_json

    root = richer_world(tmp_path)
    run = simulate(root, {"span": 100}, 7)
    run.update(run_id="e"*32, stamp=trade_preview._stamp(root))
    with trade_preview._lock:
        atomic_write_json(str(trade_preview._slot(root)), run)
    assert state(root, trade_preview.load(root)) == "apply"
    with pytest.raises(ValueError):
        application(root, "wrong")
    with pytest.raises(ValueError):
        file_in_chronicle(root, run["run_id"], "Trade")
    submission = application(root, run["run_id"])
    save_world_overrides(str(root), submission["overrides"])
    assert state(root, trade_preview.load(root)) == "incomplete"
    summary = read_json(str(root/"world_summary.json"), {})
    summary["feature_edits"] = {group: [dict(id=op["id"], status="applied")
                                      for op in submission["overrides"]["feature_removals"] if op["domain"] == group]
                                for group in ("civilization", "settlement")}
    atomic_write_json(str(root/"world_summary.json"), summary)
    assert state(root, trade_preview.load(root)) == "file"
    with pytest.raises(ValueError):
        application(root, run["run_id"])
    saved = snapshot(root)
    file_in_chronicle(root, run["run_id"], "Meridian trade")
    assert trade_preview.load(root) is None
    assert read_json(str(root/"history"/"trade"/(run["run_id"]+".json")), None) == run
    assert read_json(str(root/"historical_map.json"), {})["eras"][-1]["events"][0]["year"] == 99
    update_historical_map(str(root), dict(action="undo"))
    assert not (read_json(str(root/"historical_map.json"), {}) or {}).get("eras")
    assert snapshot(root)["overrides.json"] == saved["overrides.json"]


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
    from studio_routes.world_mutations import patch_trade_preview
    from world import region_gazetteer, region_peoples, trade_preview
    from world.manifest import atomic_write_json
    from world.trade_features import application, state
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
    run.update(region=scope, local=dict(frame=frame_key(frame), sites={"lh20_2": site}),
               stamp=trade_preview._stamp(root, scope))
    with trade_preview._lock:
        atomic_write_json(str(trade_preview._slot(root)), run)
    with pytest.raises(ValueError):
        application(root, run["run_id"])
    request = dict(action="add_to_region", run_id=run["run_id"])
    assert patch_trade_preview("id", folder, request, {}).status == 200
    assert state(folder, trade_preview.load(root)) == "file"
    assert patch_trade_preview("id", folder, request, {}).status == 409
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
    for edit in edits:
        edit["enabled"] = False
    save_world_overrides(folder, overrides)
    restored = region_peoples.read(folder, *scope)
    assert restored["places"] == people["places"] and restored["roads"] == people["roads"]

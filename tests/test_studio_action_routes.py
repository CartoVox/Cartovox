"""Phase 5.2 synchronous POST and geological-history route extraction."""

from __future__ import annotations

import json
import pytest
from pathlib import Path
from unittest.mock import patch

from studio_routes.actions import (
    ACTION_ROUTES, dispatch_action_route, import_project_backup_upload,
)
from studio_routes.geologic_history import (
    HISTORY_ROUTES, dispatch_history_route, history_dir,
)
from studio_routes.parsers import BinaryResponse, FileResponse, JsonResponse
from studio_routes.registry import route_inventory
from world.ui_text import Text, error_body
from studio_routes.world_actions import (
    WORLD_ACTION_ROUTES, dispatch_world_action_route,
)


WORLD_ID = "world_actions"


def _world(root: Path) -> Path:
    world = root / WORLD_ID
    world.mkdir()
    return world


def _action(path: str, body=None, **context):
    return dispatch_action_route(path, body=body or {}, context=context)


def _world_action(root: Path, suffix: str, body=None):
    return dispatch_world_action_route(
        f"/api/worlds/{WORLD_ID}/{suffix}", body=body or {},
        worlds_root=str(root))


def test_registries_are_unique_governed_and_match_examples():
    patterns = [route.pattern for route in ACTION_ROUTES]
    assert len(patterns) == len(set(patterns))
    assert '/api/starter-worlds/open' not in patterns
    world_patterns = [route.pattern for route in WORLD_ACTION_ROUTES]
    # 25 before the oblique camera, 26 before the sculpt quick look, 27
    # before a settlement could be kept in place through rebuilds, 28 before
    # a realm's arms could be previewed, 29 before an edited Obsidian vault
    # could come back; 31 adds durable geology, 32 sync safety, 33 cave scenes.
    # Flag-artwork preview is 34; named map views 35; place shortlists 36;
    # the Nations panel's staged nation operation 37; the River line tool's
    # divide check 38; 40 with its branch check; Sculpt review is 41; the
    # Nations panel's strength and reach preview is 42. Region maps (R1),
    # region-world candidates (R2), a region world's campaign table (R5) and
    # continent sculpting (C9) make 46; region sculpting 47. A world city's
    # names in its tongue and its Refresh ground from the map (333a45ca4) 49.
    # Delta V16 retired the legacy-world migrate route: 48; the world tour
    # of saved views (4b906d548) is 49; the Sculptor's Erode measure
    # (sculpt-measure) 50; a journey's road rolls and stops on the way
    # (travel/roll, travel/itinerary) 52; Render Studio's Decorate the seas 53;
    # its live preview's layers (render-studio/preview-layers) 54; the
    # author's deposit edits (deposits, 6633fe3c8) 55; Render Studio's sheet of
    # a continent, region or disc map (large-map/preview, 44c30166d) 56; 1.0's
    # closer-map sheet and its tilt (large-map/sheet, large-map/oblique) and
    # regions of your own (own-regions) 59; 1.0.2's campaign war animator
    # (campaign-war, f7c5c505a) 62; the Cataclysm Lab's Chronicle entry
    # (cataclysm/chronicle) 63; story canvases (story-canvases, 81ff08f7f) 64;
    # river suggestions from saved drainage (28c550169) 65; lake suggestions
    # (e775e83d3) 66; measured sculpt sizes and saved height targets
    # (sculpt-levels, refined-sculpt-height, 7d1a38aaa) 68; imported arms and
    # flags pictures (arms/import, flags/import, 3ae201821) 70; painted biome
    # names (biome-names, ca504a5d8) 71. Detail sections (detail-sections) 72.
    # A ruined or recovering home (home-fate) 73.
    # Picking a generated river as an editable spline (river-pick, RV2b) 74.
    # Live river-source tracing (river-source-trace, RV3) 75.
    # Previewing a river service between two landings (river-services/preview) 76.
    # The planet what-if preview (planet-whatif, PW-1, 0ec377bbf) 77.
    # 78 adds pause/resume for the second part of a world build.
    # Saving an Empire Builder run (empire-lore, FK-13) 79.
    # The Slope Detail Curve on the World map and its curve preview (FK-15) 81.
    # Renaming a tongue's generated names: preview and apply (LEXICON-RENAME) 83.
    assert len(world_patterns) == len(set(world_patterns)) == 83
    assert "/api/worlds/{world_id}/river-pick" in world_patterns
    assert "/api/worlds/{world_id}/river-source-trace" in world_patterns
    assert "/api/worlds/{world_id}/river-services/preview" in world_patterns
    assert "/api/worlds/{world_id}/story-canvases" in world_patterns
    assert "/api/worlds/{world_id}/campaign-war" in world_patterns
    assert "/api/worlds/{world_id}/map-sketches" in world_patterns
    assert "/api/worlds/{world_id}/render-studio/flyover" in world_patterns
    assert "/api/worlds/{world_id}/deposits" in world_patterns
    assert "/api/worlds/{world_id}/world-tour" in world_patterns
    assert "/api/worlds/{world_id}/city-names" in world_patterns
    assert "/api/worlds/{world_id}/city-ground" in world_patterns
    assert "/api/worlds/{world_id}/region-sculpt" in world_patterns
    assert "/api/worlds/{world_id}/region-maps" in world_patterns
    assert "/api/worlds/{world_id}/region-world/candidates" in world_patterns
    assert "/api/worlds/{world_id}/campaigns/region-table" in world_patterns
    assert "/api/worlds/{world_id}/continent-sculpt" in world_patterns
    assert "/api/worlds/{world_id}/nations/preview" in world_patterns
    assert "/api/worlds/{world_id}/sculpt-review" in world_patterns
    assert "/api/worlds/{world_id}/river-branch-check" in world_patterns
    assert "/api/worlds/{world_id}/nation-operation" in world_patterns
    assert "/api/worlds/{world_id}/river-line-check" in world_patterns
    assert "/api/worlds/{world_id}/map-views" in world_patterns
    assert "/api/worlds/{world_id}/place-shortlists" in world_patterns
    assert "/api/worlds/{world_id}/flags/preview" in world_patterns
    assert "/api/worlds/{world_id}/detail-sections" in world_patterns
    assert "/api/worlds/{world_id}/home-fate" in world_patterns
    assert "/api/worlds/{world_id}/geology" in world_patterns
    history = [(route.method, route.pattern) for route in HISTORY_ROUTES]
    # 6 before the editor could show the plates a run would seed.
    # A terminal checkpoint can now continue without restarting its solver.
    # Deep Time reading its eras back (an era, and an era's view) makes 12.
    # The printed history booklet (eb5c52500) makes 13.
    # Following a continent across eras (era lineage, 6803119f8) makes 14;
    # Age my world's sources and its run from a world (bc70c269e) make 16.
    assert len(history) == len(set(history)) == 16
    assert ("GET", "/api/geologic-history/{history_id}/era/{index}/lineage") in history
    assert ("GET", "/api/geologic-history/world-sources") in history
    assert ("POST", "/api/geologic-history/from-world") in history
    assert ("GET", "/api/geologic-history/{history_id}/booklet") in history
    assert ("GET", "/api/geologic-history/{history_id}/era/{index}") in history
    assert ("POST", "/api/geologic-history/{history_id}/continue") in history
    inventory = {(row["method"], row["pattern"]) for row in route_inventory()}
    assert {("POST", p) for p in patterns + world_patterns} <= inventory
    assert set(history) <= inventory
    for route in WORLD_ACTION_ROUTES:
        assert route.expression.fullmatch(
            route.pattern.replace("{world_id}", WORLD_ID)), route.pattern


def test_global_actions_validate_numbers_and_delegate(tmp_path):
    assert _action("/api/not-an-action") is None
    bad = _action("/api/variations", {"parent_seed": "x"})
    assert bad.status == 400
    assert bad.body == {"error": "parent_seed must be a number"}
    bad = _action("/api/preview", {"seed": float("inf")})
    assert bad.status == 400

    with patch("world.preview.scan_batch", return_value=[{"seed": 1}]) as scan:
        response = _action("/api/scan", {"seeds": [1], "width": 60})
    scan.assert_called_once_with(
        [1], preset="balanced", width=60, height=120, overrides=None)
    assert response.body == {"results": [{"seed": 1}]}

    with patch("world.preview.generate_preview",
               return_value={"metrics": {}}) as preview:
        response = _action("/api/preview", {"seed": "7", "preset": "pangaea"})
    preview.assert_called_once_with(
        # The composed overrides (world/composition.py): empty, not absent,
        # when neither a planet nor Advanced sets anything.
        7, preset="pangaea", width=720, height=360, overrides={},
        tectonic_intent=None)
    # Stamped with the hash of the inputs it was drawn from, as a card is.
    assert response.body["metrics"] == {} and set(response.body) == {"metrics", "inputs_hash"}

    with patch("world.tectonic_director.preflight",
               return_value={"ok": True}) as preflight:
        response = _action("/api/tectonic-director/preflight",
                           {"n_plates": "bad", "n_cratons": 3})
    preflight.assert_called_once_with(
        None, n_plates=0, n_cratons=3, n_hotspots=0)
    assert response.body == {"ok": True}

    response = _action("/api/tectonic-intent/check", {"tectonic_intent": {}})
    assert response.body["empty"] is True


def test_edit_plan_validates_shapes_and_import_inspect_uses_limits(tmp_path):
    bad = _action("/api/edit-plan", {"edits": []})
    assert bad.status == 400 and "object" in bad.body["error"]
    bad = _action("/api/edit-plan", {"settings_fields": "x"})
    assert bad.status == 400 and "list" in bad.body["error"]
    with patch("world.edit_plan.plan", return_value={"plan": True}) as plan, \
            patch("world.build_history.load", return_value=[]):
        response = _action("/api/edit-plan", {"tier": "quick", "atlas": True})
    # Without a world to price against, nothing can resume.
    assert response.body == {"plan": True,
                             "resume": {"available": False, "reason": "no world was named",
                                        "at_peoples": False}}
    assert plan.call_args.kwargs["resumes"] is False
    assert plan.call_args.kwargs["tier"] == "quick"
    assert plan.call_args.kwargs["width"] == 720

    bad = _action("/api/edit-plan", {
        "edits": {"future_bucket": [{"id": "edit_future_123456"}]},
    })
    assert bad.status == 400
    assert "does not recognise" in bad.body["error"]

    bad = _action("/api/import-workshop/inspect", {"data_url": "data:x,%%%"},
                  worlds_root=lambda: str(tmp_path))
    assert bad.status in (200, 400)
    with patch("world.import_workshop.inspect",
               return_value={"kind": "heightfield"}) as inspect, \
            patch("world.import_limits.import_limit",
                  return_value={"source_bytes": 1234}):
        response = _action(
            "/api/import-workshop/inspect",
            {"data_url": "data:image/png;base64,QUJD", "filename": "a.png"},
            worlds_root=lambda: str(tmp_path))
    assert response.body == {"kind": "heightfield"}
    assert inspect.call_args.kwargs["max_source_bytes"] == 1234


def test_edit_plan_says_when_another_generator_made_the_world(tmp_path):
    from world.build_stamp import STAMP_FIELD, current_stamp
    world = _world(tmp_path)
    config = world / "world_config.json"
    edits = {"elevation_nudges": [{"id": "edit_raise_000001", "mode": "raise",
                                   "lat": 10.0, "lon": 20.0, "radius_km": 300.0,
                                   "delta_m": 400.0}]}

    def priced():
        with patch("world.edit_plan.plan", return_value={"plan": True}), \
                patch("world.build_history.load", return_value=[]):
            return _action("/api/edit-plan", {"world_id": WORLD_ID, "edits": edits},
                           worlds_root=lambda: str(tmp_path)).body

    # Saved before worlds were stamped: a full rebuild comes out elsewhere.
    config.write_text(json.dumps({"seed": 5}), encoding="utf-8")
    body = priced()
    assert body["resume"]["available"] is False
    assert body["generator"]["title"] == "Made with an earlier CartoVox build"
    # Stamped by this generator: nothing to say.
    config.write_text(json.dumps({"seed": 5, STAMP_FIELD: current_stamp()}),
                      encoding="utf-8")
    assert priced()["generator"] is None
    # A batch that starts at the names keeps the ground, whoever made it.
    config.write_text(json.dumps({"seed": 5}), encoding="utf-8")
    with patch("world.stage_checkpoint.would_resume", return_value=(True, "")):
        assert priced()["generator"] is None


def test_edit_plan_prices_the_world_on_its_own_grid_and_says_why_it_is_whole(tmp_path):
    from types import SimpleNamespace
    from world.ui_text import Text
    world = _world(tmp_path)
    (world / "world_config.json").write_text(
        json.dumps({"seed": 5, "width": 720, "height": 360}), encoding="utf-8")
    edits = {"elevation_nudges": [{"id": "edit_raise_000001", "mode": "raise",
                                   "lat": 10.0, "lon": 20.0, "radius_km": 300.0,
                                   "delta_m": 400.0}]}
    reason = Text("the edit moves the coast, which reaches the ocean currents "
                  "and the planet's air")
    whole = SimpleNamespace(local=False, report={"decision": "full", "blockers": [
        {"code": "coast", "reason": reason}]})
    with patch("world.edit_plan.plan",
               return_value={"applied_via": "resimulation"}) as plan, \
            patch("world.build_history.load", return_value=[]), \
            patch("world.stage_checkpoint.would_resume", return_value=(False, "")), \
            patch("world.stage_checkpoint.would_resume_terrain", return_value=(False, "")), \
            patch("world.edit_influence.analyse", return_value=whole):
        # Create's header still says Full with plates: the world is Quick.
        body = _action("/api/edit-plan", {"world_id": WORLD_ID, "edits": edits,
                                          "tier": "full", "atlas": True},
                       worlds_root=lambda: str(tmp_path)).body
    kwargs = plan.call_args.kwargs
    assert (kwargs["width"], kwargs["height"], kwargs["tier"]) == (720, 360, "quick")
    assert kwargs["atlas"] is False
    assert body["whole_reason"] == reason
    assert body["i18n"]["whole_reason"]["key"] == reason.key


def test_trash_and_cancel_actions_keep_their_status_semantics(tmp_path):
    unknown = _action("/api/trash/shred", {"entry_id": "x"})
    assert unknown.status == 404 and unknown.body == error_body(Text("Unknown trash action"))
    with patch("world.trash.delete_trash_entry",
               side_effect=KeyError("Trash entry not found")):
        response = _action("/api/trash/delete", {"entry_id": "e1"})
    assert response.status == 404
    assert response.body == {"error": "Trash entry not found"}
    with patch("world.trash.empty_trash", return_value={"removed": 2}), \
            patch("world.trash.trash_state", return_value={"entries": []}):
        response = _action("/api/trash/empty")
    assert response.body == {"removed": 2, "trash": {"entries": []}}

    calls = []

    def request_cancel(world_id, *, mode=None):
        calls.append((world_id, mode))
        return {"status": "cancelling", "world_id": world_id}, 200

    response = _action("/api/generate/cancel",
                       {"world_id": "world_a", "mode": "atlas"},
                       request_cancel=request_cancel)
    assert calls == [("world_a", "atlas")]
    assert response.body["status"] == "cancelling"


def test_project_backup_upload_adopts_or_reports(tmp_path):
    with patch("world.project_backup.import_project_backup",
               return_value={"world_id": "world_new"}), \
            patch("world.manager.rebuild_index"), \
            patch("world.manager.invalidate_search_index"), \
            patch("world.manager.get_world", return_value={"id": "world_new"}):
        response = import_project_backup_upload(
            str(tmp_path / "upload.atlas"), str(tmp_path))
    assert response.status == 201
    assert response.body == {"world": {"id": "world_new"},
                             "world_id": "world_new"}
    with patch("world.project_backup.import_project_backup",
               side_effect=ValueError("not an archive")):
        response = import_project_backup_upload(
            str(tmp_path / "upload.atlas"), str(tmp_path))
    assert response.status == 400 and response.body == {"error": "not an archive"}


def test_world_actions_validate_the_world_and_keep_error_contracts(tmp_path):
    missing = _world_action(tmp_path, "travel/route")
    assert missing.status == 404 and missing.body == error_body(Text("World not found"))
    assert dispatch_world_action_route(
        "/api/worlds/x/unknown-action", body={},
        worlds_root=str(tmp_path)) is None
    world = _world(tmp_path)

    with patch("world.travel.solve_travel_route",
               side_effect=FileNotFoundError("no travel graph")):
        response = _world_action(tmp_path, "travel/route", {"start_id": "a"})
    assert response.status == 404
    with patch("world.travel.solve_travel_route",
               return_value={"legs": []}) as solve:
        response = _world_action(
            tmp_path, "travel/route",
            {"start_id": "a", "end_id": "b", "mode": "ship", "party_size": 2})
    solve.assert_called_once_with(
        str(world), "a", "b", mode="ship", season="annual",
        profile="balanced", party_size=2, departure_day=None)
    assert response.body == {"legs": []}

    bad = _world_action(tmp_path, "sculpt-preview", {"nudges": []})
    assert bad.status == 400 and bad.body["received"] == ["nudges"]
    with patch("world.sculpt_preview.preview_world",
               side_effect=RuntimeError("stale revision")):
        response = _world_action(
            tmp_path, "sculpt-preview", {"elevation_nudges": []})
    assert response.status == 409

    with patch("world.feature_terrain.build_feature_terrain_operation",
               side_effect=KeyError("Feature not found")):
        response = _world_action(
            tmp_path, "feature-terrain-operation", {"feature_id": "f1"})
    assert response.status == 400
    assert response.body == {"error": "Feature not found"}

    with patch("world.climate_lab.review_bundle",
               return_value={"locations": []}):
        response = _world_action(tmp_path, "climate-review", {"note": "n"})
    assert response.body["written"] == "climate_review.json"
    assert (world / "climate_review.json").is_file()

    from world.nation_brief import roster_revision
    with patch("world.nation_brief.save_roster", return_value={"realms": []}):
        response = _world_action(tmp_path, "nation-brief", {
            "brief": {"realms": []}, "revision": roster_revision(str(world))})
    assert response.body["saved"] is True



def test_render_studio_and_tester_report_sync_actions(tmp_path):
    world = _world(tmp_path)
    plan = {"base": "full", "_private": 1, "honesty": {"statement": "s"},
            "resolution": {"width": 2048, "height": 1024}, "layers": []}
    with patch("world.render_studio.plan", return_value=plan), \
            patch("world.job_costs.render_cost", return_value={"fits": True}):
        response = _world_action(tmp_path, "render-studio/plan", {})
    assert response.body == {**{key: value for key, value in plan.items() if key != "_private"},
                             "cost": {"fits": True}}
    with patch("world.render_studio.plan",
               side_effect=FileNotFoundError("no archive")):
        response = _world_action(tmp_path, "render-studio/plan", {})
    assert response.status == 404

    renders = world / "renders"
    with patch("world.render_studio.plan", return_value=plan), \
            patch("world.render_studio.renders_dir",
                  return_value=str(renders)), \
            patch("world.render_studio.preview", side_effect=lambda _world,target,**_kwargs: Path(target).write_bytes(b"png preview")) as preview:
        response = _world_action(tmp_path, "render-studio/preview",
                                 {"resolution": "2k", "width": 1800})
    assert isinstance(response, BinaryResponse)
    assert response.body == b"png preview"
    assert not Path(preview.call_args.args[1]).exists()
    assert response.content_type == "image/png"
    assert preview.call_args.kwargs["resolution"] == "2k"
    assert preview.call_args.kwargs["width"] == 1800

    with patch("world.tester_report.build",
               return_value={"expected": "x"}) as build, \
            patch("world.tester_report.to_markdown", return_value="# r"):
        response = _world_action(
            tmp_path, "tester-report/preview",
            {"expected": "x", "latitude": "12.5", "longitude": "bad",
             "share": {"screenshot": 1}})
    assert build.call_args.kwargs["latitude"] == 12.5
    assert build.call_args.kwargs["longitude"] is None
    assert build.call_args.kwargs["share"] == {"screenshot": True}
    assert response.body == {"report": {"expected": "x"}, "markdown": "# r"}


def test_history_routes_validate_ids_and_report_missing(tmp_path):
    root = str(tmp_path)
    listing = dispatch_history_route("GET", "/api/geologic-histories",
                                     worlds_root=root)
    assert listing.body == {"histories": []}
    bad = dispatch_history_route(
        "GET", "/api/geologic-history/../etc", worlds_root=root)
    assert bad.status == 400
    missing = dispatch_history_route(
        "GET", "/api/geologic-history/history_abc123", worlds_root=root)
    assert missing.status == 404
    assert missing.body == error_body(Text("Geological history not found"))
    odd = dispatch_history_route(
        "GET", "/api/geologic-history/history_abc123/other", worlds_root=root)
    assert odd.status == 404
    assert odd.body == error_body(Text("Geological history route not found"))
    frame = dispatch_history_route(
        "GET", "/api/geologic-history/history_abc123/frame/..%2Fx",
        worlds_root=root)
    assert frame.status == 400 and frame.body == error_body(Text("Invalid frame path"))

    directory = Path(history_dir(root, "history_abc123"))
    directory.mkdir(parents=True)
    (directory / "history.json").write_text(json.dumps({
        "kind": "geologic-cycle-history", "config": {"seed": 3,
                                                     "duration_myr": 400},
        "snapshots": [{"frame": "frames/f1.png", "age_myr": 10}],
    }), encoding="utf-8")
    listing = dispatch_history_route("GET", "/api/geologic-histories",
                                     worlds_root=root)
    assert listing.body["histories"][0]["id"] == "history_abc123"
    detail = dispatch_history_route(
        "GET", "/api/geologic-history/history_abc123", worlds_root=root)
    assert detail.body["snapshots"][0]["frame_url"] == (
        "/api/geologic-history/history_abc123/frame/f1.png")
    with patch("world.geologic_history.select_saved_foundation",
               return_value={"age_myr": 10}):
        selected = dispatch_history_route(
            "POST", "/api/geologic-history/history_abc123/select",
            worlds_root=root, body={"age_myr": 10})
    assert selected.body["foundation"] == {"age_myr": 10}
    assert selected.body["history"]["id"] == "history_abc123"
    assert dispatch_history_route(
        "POST", "/api/geologic-history/run/select", worlds_root=root,
        body={}).status == 400
    assert dispatch_history_route(
        "GET", "/api/other", worlds_root=root) is None

    with patch("world.geologic_history.render_initial_continent_preview",
               return_value=b"png") as render:
        preview = dispatch_history_route(
            "GET", "/api/geologic-history/initial-continent", worlds_root=root,
            query={"seed": ["99"], "height": ["900"]})
    assert preview.body == b"png" and preview.body_etag is True
    assert render.call_args.args[0].height == 180
    assert isinstance(preview, JsonResponse) is False


def test_preview_memory_cap_applies_to_the_whole_live_stack():
    from studio_routes.world_actions import _preview_width

    plan = {"resolution": {"width": 4096, "height": 2048}, "layers": [None] * 32}
    width = _preview_width({"width": 12000}, plan)
    assert 1024 < width < 4096
    assert (width ** 2 // 2) * (64 + 12 * 32) <= 512 * 1024 ** 2
    assert _preview_width({"width": 12000, "only": ["land"]}, plan) == width
    assert _preview_width({}, plan) == 1024
    assert _preview_width({"width": 777}, plan) == 776
    for invalid in (True, -1, 0, 1.2, "256", None):
        with pytest.raises(ValueError, match="positive whole number"):
            _preview_width({"width": invalid}, plan)


def test_render_previews_do_not_share_files_between_concurrent_requests(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    _world(tmp_path)
    barrier=Barrier(2)
    targets=[]
    def preview(_world,target,**options):
        targets.append(target)
        Path(target).write_bytes(options['base'].encode())
        barrier.wait(timeout=10)
    plan = {'resolution': {'width': 4096, 'height': 2048}, 'layers': []}
    with patch('world.render_studio.plan',return_value=plan), patch('world.render_studio.preview',side_effect=preview), ThreadPoolExecutor(2) as pool:
        first=pool.submit(_world_action,tmp_path,'render-studio/preview',{'base':'full'})
        second=pool.submit(_world_action,tmp_path,'render-studio/preview',{'base':'mono'})
        assert first.result().body==b'full'
        assert second.result().body==b'mono'
    assert len(set(targets))==2
    assert all(not Path(target).exists() for target in targets)

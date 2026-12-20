"""Phase 5.2 background-job route extraction: validate, then launch."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from studio_routes.jobs import (
    GLOBAL_JOB_ROUTES, WORLD_JOB_ROUTES, dispatch_job_route,
)
from studio_routes.registry import route_inventory
from world.jobs import JobLaunch
from world.manifest import ensure_manifest, update_manifest
from world.ui_text import Text, error_body


WORLD_ID = "world_jobs"


class Launcher:
    """Records every launch instead of starting a thread."""

    def __init__(self, status: int = 200, payload=None):
        self.launches: list[JobLaunch] = []
        self.status = status
        self.payload = payload

    def __call__(self, spec: JobLaunch):
        self.launches.append(spec)
        if self.payload is not None:
            return dict(self.payload), self.status
        response = {"status": "started", "world_id": spec.world_id}
        response.update(spec.started_response)
        return response, self.status


def _world(root: Path, *, seed: int = 991, atlas_source: bool = True) -> Path:
    world = root / WORLD_ID
    world.mkdir()
    (world / "world_config.json").write_text(
        json.dumps({"seed": seed, "width": 720, "height": 360}),
        encoding="utf-8")
    if atlas_source:
        (world / "atlas_source.json").write_text("{}", encoding="utf-8")
    return world


def _dispatch(root: Path, path: str, body=None, launcher=None, **context):
    launcher = launcher or Launcher()
    response = dispatch_job_route(
        path, body=body or {}, worlds_root=str(root),
        context={"worlds_root": lambda: str(root), "launch": launcher,
                 **context})
    return response, launcher


def _drawn_world_plate(world: Path) -> None:
    (world / "plates").mkdir()
    (world / "plates" / "00-world.png").write_bytes(b"finished plate")
    (world / "world_summary.json").write_text(
        json.dumps({"atlas_plates": [{"file": "00-world", "variant": "named"}]}),
        encoding="utf-8")


def test_job_registry_is_unique_governed_and_matches_examples():
    keys = [route.pattern for route in (*GLOBAL_JOB_ROUTES, *WORLD_JOB_ROUTES)]
    # 12 before `/api/example-world`, which launches an ordinary
    # generation from a fixed recipe; 13 before a saved world could take its
    # generated lore out (`/generated-lore`, a story rebuild); 15 with a
    # campaign's player atlas; 16 since a saved world chooses its realms and
    # settlements (`/civilisation`, a rebuild from the peoples onward); 17
    # since it chooses the language families it names in
    # (`/naming-families`, a rebuild from the names onward); 18 since a
    # world's history can be run (`/history/run`, Living History); 19 since
    # a world an older build made can be updated to this one
    # (`/version-update`, a full rebuild after keeping a copy); 20 since a
    # Climate Lab comparison can be applied (`/climate-apply`, a full rebuild).
    # A reviewed atlas can now refresh and bind as a cancellable job.
    assert len(keys) == len(set(keys))
    assert '/api/animations' in keys
    inventory = {row["pattern"] for row in route_inventory()
                 if row["method"] == "POST"}
    assert set(keys) <= inventory
    for route in WORLD_JOB_ROUTES:
        path = route.pattern.replace("{world_id}", WORLD_ID).replace(
            "{path}", "r0001")
        assert route.expression.fullmatch(path), route.pattern


def test_dispatch_validates_the_world_before_any_adapter_runs(tmp_path):
    response, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/resimulate")
    assert response.status == 404 and response.body == error_body(Text("World not found"))
    traversal, _ = _dispatch(tmp_path, "/api/worlds/../resimulate")
    assert traversal.status == 400
    assert launcher.launches == []
    assert dispatch_job_route(
        "/api/not-a-job", body={}, worlds_root=str(tmp_path)) is None


def test_later_plate_routes_refuse_before_launching(tmp_path):
    _world(tmp_path, atlas_source=False)
    for suffix in ("atlas/render-variants", "atlas/render-unlabelled",
                   "atlas/render-deferred", "player-atlas/render"):
        response, launcher = _dispatch(
            tmp_path, f"/api/worlds/{WORLD_ID}/{suffix}")
        assert response.status == 409, suffix
        assert response.body["reason"] == "no_atlas_source"
        assert launcher.launches == []

    world = tmp_path / WORLD_ID
    (world / "atlas_source.json").write_text("{}", encoding="utf-8")
    (world / "world_config.json").write_text(
        json.dumps({"seed": "not a number"}), encoding="utf-8")
    response, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/atlas/render-deferred")
    assert response.status == 409 and response.body["reason"] == "no_seed"
    assert launcher.launches == []


def test_atlas_variant_launch_carries_validated_options(tmp_path):
    _world(tmp_path)
    bad, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/atlas/render-variants",
        {"label_output": "sideways"})
    assert bad.status == 400 and launcher.launches == []

    response, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/atlas/render-variants",
        {"refresh_labels": True, "missing_only": True, "quality": "draft"})
    assert response.status == 200
    assert response.body == {"status": "started", "world_id": WORLD_ID}
    spec = launcher.launches[0]
    assert spec.kind == "atlas_variants"
    assert spec.cancellable is True
    assert spec.seed == 991 and spec.preset == "balanced"
    assert spec.world_dir == str(tmp_path / WORLD_ID)
    assert spec.memory_estimate_bytes > 0
    with patch("world.atlas_job_runners.run_atlas_variants") as run:
        spec.runner("handle")
    variants = run.call_args.args[1]
    assert variants.label_output == "named"
    assert variants.missing_only is False  # refresh wins over missing_only
    assert variants.quality == "draft"

    deferred, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/atlas/render-deferred",
        {"quality": "draft", "label_output": "both"})
    assert deferred.status == 200
    assert "draft quality" in launcher.launches[0].first_line
    unlabelled, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/atlas/render-unlabelled")
    assert unlabelled.status == 200
    assert launcher.launches[0].cancellable is False


def test_saved_atlas_validates_and_passes_selected_sheet_formats(tmp_path):
    _world(tmp_path)
    for options in ([], {"world_format": "unknown"},
                    {"include_world": False, "include_continents": False,
                     "include_regions": False}):
        response, launcher = _dispatch(
            tmp_path, f"/api/worlds/{WORLD_ID}/atlas/render-variants",
            {"atlas_options": options})
        assert response.status == 400
        assert launcher.launches == []
    response, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/atlas/render-variants",
        {"label_output": "both", "atlas_options": {
            "world_format": "both", "projection": "robinson",
            "include_world": True, "include_continents": False,
            "include_regions": False}})
    assert response.status == 200
    with patch("world.atlas_job_runners.run_atlas_variants") as run:
        launcher.launches[0].runner("handle")
    spec = run.call_args.args[1]
    assert spec.atlas_options["world_format"] == "both"
    assert spec.atlas_options["projection"] == "robinson"
    assert spec.atlas_options["include_continents"] is False


def test_generation_validates_options_and_mints_its_own_identity(tmp_path):
    bad, launcher = _dispatch(tmp_path, "/api/generate", {"seed": "x"})
    assert bad.status == 400 and bad.body == {"error": "seed must be a number"}
    for name in [42, 'x' * 121]:
        bad, _ = _dispatch(tmp_path, '/api/generate', {'name': name})
        assert bad.status == 400 and 'World name' in bad.body['error']
    bad, _ = _dispatch(tmp_path, "/api/generate", {
        "atlas_options": {"label_profile": "loud"}})
    assert bad.status == 400 and "label profile" in bad.body["error"]
    bad, _ = _dispatch(tmp_path, "/api/generate", {
        "atlas_options": {"include_world": False, "include_continents": False,
                          "include_regions": False}})
    assert bad.status == 400 and "at least one atlas sheet" in bad.body["error"]
    bad, _ = _dispatch(tmp_path, "/api/generate", {
        "foundation_history_id": "history_missing00"})
    assert bad.status == 400 and "Select an era" in bad.body["error"]
    bad, _ = _dispatch(tmp_path, "/api/generate", {
        "foundation_history_id": "history_x", "terrain_import": {"data_url": "d"}})
    assert bad.status == 400 and "not both" in bad.body["error"]

    with patch("studio_routes.jobs.create_world_identity",
               return_value="world_minted"):
        response, launcher = _dispatch(
            tmp_path, "/api/generate",
            {"seed": 42, "preset": "pangaea", "tier": "quick",
             "name": "  The Glass Sea  ",
             "overrides": {"n_plates": 9},
             "atlas_options": {"village_label_density": 0.9,
                               "lake_profile": "major"}})
    assert response.status == 200
    assert response.body == {"status": "started", "world_id": "world_minted",
                             "seed": 42}
    spec = launcher.launches[0]
    assert spec.exclusive is True and spec.kind == "generation"
    assert spec.world_dir == str(tmp_path / "world_minted")
    assert "1 custom setting" in spec.first_line and "quick" in spec.first_line
    conflict = spec.exclusive_conflict("world_other", {"progress": 5})
    assert conflict["status"] == "generation_in_progress"
    assert "CartoVox builds one world at a time" in conflict["error"]
    with patch("world.job_runners.run_generation") as run:
        spec.runner("handle")
    generation = run.call_args.args[1]
    assert generation.atlas_options["label_profile"] == "reference"
    assert generation.atlas_options["lake_profile"] == "major"
    assert generation.user_overrides == {"n_plates": 9}
    assert generation.world_name == 'The Glass Sea'


def test_resimulate_and_erosion_validate_before_launching(tmp_path):
    world = _world(tmp_path)
    update_manifest(str(world), {"active_revision": "r0002"})
    stale, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/resimulate",
        {"override_strategy": "replace", "active_revision": "r0001",
         "overrides": {}})
    assert stale.status == 409 and stale.body["active_revision"] == "r0002"
    assert launcher.launches == []
    bad, _ = _dispatch(tmp_path, f"/api/worlds/{WORLD_ID}/resimulate",
                       {"seed": "many"})
    assert bad.status == 400 and bad.body["error"] == "Seed must be a whole number"

    # A client whose seed disagrees with the world's is stale, not right.
    stale_seed, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/resimulate",
        {"seed": 5, "overrides": {"elevation_nudges": [1, 2]},
         "active_revision": "r0002"})
    assert stale_seed.status == 409
    assert stale_seed.body["reason"] == "seed_mismatch"
    assert stale_seed.body["seed"] == 991 and launcher.launches == []

    response, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/resimulate",
        {"seed": 991, "overrides": {"elevation_nudges": [1, 2]},
         "active_revision": "r0002"})
    assert response.status == 200
    assert response.body["override_strategy"] == "append"
    assert response.body["seed"] == 991
    assert launcher.launches[0].seed == 991
    assert launcher.launches[0].cancellable is True
    assert launcher.launches[0].world_conflict["status"] == (
        "generation_in_progress")
    # A re-simulation says what its own grid needs, not "could not be estimated".
    from world.generation_preflight import saved_world_estimate_bytes
    assert launcher.launches[0].memory_estimate_bytes == (
        saved_world_estimate_bytes(world)) > 0

    # Omitting the seed uses the world's own, never a default.
    omitted, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/resimulate",
        {"overrides": {}, "active_revision": "r0002"})
    assert omitted.status == 200 and launcher.launches[0].seed == 991

    bad, _ = _dispatch(tmp_path, f"/api/worlds/{WORLD_ID}/erosion-lab/accept",
                       {"settings": "loud"})
    assert bad.status == 400
    with patch("world.erosion_lab.revision_label", return_value=Text("Erosion x")), \
            patch("world.erosion_lab.overrides_for",
                  return_value={"erosion_strength": 2.0}):
        response, launcher = _dispatch(
            tmp_path, f"/api/worlds/{WORLD_ID}/erosion-lab/accept",
            {"settings": {"strength": 2.0}})
    assert response.status == 200
    assert response.body["settings"] == {"erosion_strength": 2.0}
    spec = launcher.launches[0]
    assert spec.kind == "erosion" and spec.first_step == "Erosion x"
    # The saved recipe is untouched until the worker runs.
    assert "erosion_strength" not in json.loads(
        (world / "world_config.json").read_text(encoding="utf-8"))
    with patch("world.world_update_job_runners.run_erosion_accept") as run:
        spec.runner("handle")
    assert run.call_args.args[1].updated_config["erosion_strength"] == 2.0


def test_an_erosion_change_is_named_from_the_world_and_priced_before_it_runs(tmp_path):
    """The Erosion Lab's apply reads from the world's own settings: a world
    built with three rounds is not rebuilt with the catalogue's two, and the
    preview names the change and prices it without launching anything."""
    world = _world(tmp_path)
    config = json.loads((world / "world_config.json").read_text(encoding="utf-8"))
    config["erosion_passes"] = 3
    (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    path = f"/api/worlds/{WORLD_ID}/erosion-lab/accept"
    preview, launcher = _dispatch(tmp_path, path, {"settings": {"fluvial": 2.0}, "preview": True})
    assert preview.status == 200 and launcher.launches == []
    assert preview.body["current"]["passes"] == 3
    assert preview.body["label"] == "Erosion: river incision x1 → x2"
    # The name's message rides beside it, for the reader's language.
    assert preview.body["i18n"]["label"]["key"] == "Erosion: {changes}"
    assert preview.body["unchanged"] is False
    assert preview.body["estimate"]["text"]
    same, _ = _dispatch(tmp_path, path, {"settings": {"passes": 3}, "preview": True})
    assert same.body["unchanged"] is True
    response, launcher = _dispatch(tmp_path, path, {"settings": {"fluvial": 2.0}})
    assert response.status == 200
    # The untouched rounds keep the world's three.
    assert response.body["settings"]["erosion_passes"] == 3
    assert response.body["settings"]["fluvial_erosion_scale"] == 2.0


@pytest.mark.parametrize(("scope", "recovery", "local", "require_whole_ground"), [
    (None, False, True, False),
    ("local", False, True, False),
    ("whole", False, False, True),
    ("whole", True, False, False),
])
def test_sculpt_scope_reaches_the_actual_rebuild_job(
        tmp_path, monkeypatch, scope, recovery, local, require_whole_ground):
    world = _world(tmp_path)
    ensure_manifest(str(world), world_id=WORLD_ID, seed=991,
                    project_status="incomplete" if recovery else "completed")
    body = {"recovery": recovery}
    if scope is not None:
        body["rebuild_scope"] = scope
    response, launcher = _dispatch(tmp_path, f"/api/worlds/{WORLD_ID}/resimulate", body)
    assert response.status == 200
    assert response.body["rebuild_scope"] == (scope or "local")
    launch, = launcher.launches
    assert launch.kind == ("world_recovery" if recovery else "resimulate")
    assert bool(launch.runner.while_starting) is local
    assert launch.cancellable

    build = Mock(return_value={})
    monkeypatch.setattr("world.override.resimulate_with_overrides", build)
    monkeypatch.setattr("world.world_update_job_runners.record_revision", Mock())
    monkeypatch.setattr("world.kept_answers.warm_in_background", Mock())
    monkeypatch.setattr("world.diff.diff_world", lambda _path: "")
    handle = Mock()
    launch.runner(handle)
    handle.complete.assert_called_once()
    handle.fail.assert_not_called()
    options = build.call_args.kwargs
    assert options["local"] is local
    assert options["require_whole_ground"] is require_whole_ground
    assert options.get("reuse_checkpoint", True) is True
    assert options["cancel_callback"] is handle.cancel
    assert callable(options["commit_callback"])


@pytest.mark.parametrize(("slot", "method"), [
    (0, "resume"), (2, "resume_terrain"), (4, "resume_climate_ground"),
])
def test_explicit_whole_rejects_a_checkpoint_only_if_its_ground_was_local(monkeypatch, slot, method):
    from world import stage_checkpoint
    from world.override import _rebuild_checkpoints

    ctx = SimpleNamespace(cfg=SimpleNamespace(terrain_heightmap_path=""))
    local = SimpleNamespace(published={"local_rebuild": {"solves": [{}]}})
    whole = SimpleNamespace(published={})
    readers = ("resume", "resume_terrain", "resume_climate_ground")
    for reader in readers:
        monkeypatch.setattr(stage_checkpoint, reader, Mock(return_value=(None, "")))
    selected = Mock(return_value=(local, ""))
    monkeypatch.setattr(stage_checkpoint, method, selected)

    def choose(require_whole_ground):
        return _rebuild_checkpoints(ctx, reuse_checkpoint=True,
                                    require_whole_ground=require_whole_ground, datum_migration=None)

    assert choose(False)[slot] is local
    checkpoint = choose(True)
    assert all(checkpoint[index] is None for index in (0, 2, 4))
    assert checkpoint[1] == "the saved ground was rebuilt locally"
    selected.return_value = (whole, "")
    assert choose(True)[slot] is whole


def test_a_climate_change_is_previewed_then_applied_as_a_whole_rebuild(tmp_path):
    """The Climate Lab's apply mirrors the Erosion Lab's accept: validated
    before launch, the saved recipe untouched until the worker runs, and a
    preview that prices it without launching anything."""
    world = _world(tmp_path)
    path = f"/api/worlds/{WORLD_ID}/climate-apply"
    for body in ({"changes": "warmer"}, {"changes": {}},
                 {"changes": {"biome_count": 3}},
                 {"changes": {"global_temperature_change_c": "lots"}},
                 {"changes": {"global_temperature_change_c": 0}}):
        bad, launcher = _dispatch(tmp_path, path, body)
        assert bad.status == 400, body
        assert launcher.launches == []

    preview, launcher = _dispatch(
        tmp_path, path, {"changes": {"global_temperature_change_c": 5}, "preview": True})
    assert preview.status == 200 and launcher.launches == []
    assert preview.body["label"] == "Climate: global temperature +5 °C"
    assert preview.body["i18n"]["label"]["key"] == "Climate: {changes}"
    changed = preview.body["changed"]["global_temperature_change_c"]
    assert (changed["field"], changed["from"], changed["to"]) == (
        "atmospheric_greenhouse_c", 0.0, 5.0)
    # The rebuild review's figure: the band a whole rebuild opens with.
    assert "About" in preview.body["estimate"]["text"]

    response, launcher = _dispatch(
        tmp_path, path, {"changes": {"global_temperature_change_c": 5}})
    assert response.status == 200
    assert response.body["label"] == "Climate: global temperature +5 °C"
    spec = launcher.launches[0]
    assert spec.kind == "climate" and spec.first_step == response.body["label"]
    assert spec.cancellable is False and spec.memory_estimate_bytes > 0
    assert "atmospheric_greenhouse_c" not in json.loads(
        (world / "world_config.json").read_text(encoding="utf-8"))
    with patch("world.world_update_job_runners.run_erosion_accept") as run:
        spec.runner("handle")
    accepted = run.call_args.args[1]
    assert accepted.updated_config["atmospheric_greenhouse_c"] == 5.0
    assert accepted.updated_config["seed"] == 991
    assert (accepted.revision_kind, accepted.subject) == ("climate", "climate")
    assert accepted.label == "Climate: global temperature +5 °C"


def test_a_revision_that_cannot_be_restored_whole_is_refused_before_launch(tmp_path):
    from world.manifest import load_manifest, record_revision, revision_file

    world = _world(tmp_path)
    ensure_manifest(str(world), world_id=WORLD_ID, seed=991,
                    project_status="completed")
    record_revision(str(world), kind="generation")
    with open(revision_file(str(world), "r0001", "world_config.json"), "w") as handle:
        handle.write('{"seed": 7}')
    before = load_manifest(str(world))
    response, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/revisions/r0001/restore")
    assert response.status == 409
    assert response.body["reason"] == "revision_incomplete"
    assert "world_config.json has changed" in response.body["error"]
    assert not launcher.launches
    assert load_manifest(str(world)) == before


def test_restore_checks_revision_and_seed_and_upgrade_mints_identity(tmp_path):
    world = _world(tmp_path)
    ensure_manifest(str(world), world_id=WORLD_ID, seed=991,
                    project_status="completed")
    missing, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/revisions/r0009/restore")
    assert missing.status == 404 and missing.body == error_body(Text("Revision not found"))
    manifest = json.loads((world / "world.json").read_text(encoding="utf-8"))
    manifest["revisions"] = [{"id": "r0001"}]
    (world / "world.json").write_text(json.dumps(manifest), encoding="utf-8")
    with patch("studio_routes.jobs.check_revision"):
        response, launcher = _dispatch(
            tmp_path, f"/api/worlds/{WORLD_ID}/revisions/r0001/restore")
    assert response.status == 200
    assert response.body["revision"] == "r0001"
    assert launcher.launches[0].kind == "restore"

    with patch("studio_routes.jobs.create_world_identity",
               return_value="world_full"), \
            patch("world.resolution_upgrade.resolution_upgrade_plan",
                  return_value={"target": {"width": 1440}}):
        response, launcher = _dispatch(
            tmp_path, f"/api/worlds/{WORLD_ID}/upgrade-resolution")
    assert response.status == 200
    assert response.body["world_id"] == "world_full"
    assert response.body["source_world_id"] == WORLD_ID
    spec = launcher.launches[0]
    assert spec.exclusive is True and spec.world_id == "world_full"
    assert spec.world_dir == str(tmp_path / "world_full")


def test_render_studio_launch_goes_through_the_render_registry(tmp_path):
    _world(tmp_path)
    calls = []

    def launch_render(world_id, name, statement, runner, *,
                      memory_estimate_bytes=None):
        calls.append((world_id, name, statement, memory_estimate_bytes))
        return {"status": "started", "name": name}, 200

    plan = {"base": "full", "resolution": {"width": 4096, "height": 2048},
            "honesty": {"statement": "honest", "simulation": None}, "tiles": [[0, 0]],
            "empty_layers": [], "uncompressed_bytes": 12345,
            "tile_size": 2048, "layer_ids": ["land"], "detail": 0}
    with patch("world.render_studio.plan", return_value=plan), \
            patch("world.render_studio.render_dirname",
                  return_value="full-4096"), \
            patch("world.render_studio.resolve_render",
                  return_value=str(tmp_path / WORLD_ID / "renders" / "x")):
        response, _ = _dispatch(
            tmp_path, f"/api/worlds/{WORLD_ID}/render-studio/render",
            {"resolution": "4k"}, launch_render=launch_render)
    assert response.status == 200
    assert response.body["status"] == "started"
    assert response.body["tiles"] == [[0, 0]]
    assert response.body["honesty"]["statement"] == "honest"
    from world.job_costs import render_cost
    assert calls == [(WORLD_ID, "full-4096", "honest", render_cost(plan)["peak_bytes"])]

    with patch("world.render_studio.plan", return_value=plan), \
            patch("world.job_costs.machine_room", return_value=(380 * 1024 ** 2, 8 * 1024 ** 3)):
        refused, _ = _dispatch(
            tmp_path, f"/api/worlds/{WORLD_ID}/render-studio/render",
            {"resolution": "4k"}, launch_render=launch_render)
    assert refused.status == 409 and refused.body["refused"]
    assert "2048 × 1024" in refused.body["error"]
    assert len(calls) == 1


def test_launch_conflicts_are_passed_through_verbatim(tmp_path):
    _world(tmp_path)
    launcher = Launcher(status=409, payload={"error": "busy"})
    response, _ = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/atlas/render-deferred",
        launcher=launcher)
    assert response.status == 409 and response.body == {"error": "busy"}
    queued = Launcher(status=202, payload={"status": "queued",
                                           "queued_behind": "world_z"})
    response, _ = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/atlas/render-deferred",
        launcher=queued)
    assert response.status == 202 and response.body["status"] == "queued"


def test_city_plans_need_saved_fields_and_a_seed_then_launch_lightly(tmp_path):
    import numpy as np

    world = _world(tmp_path, atlas_source=False)
    response, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/city-plans/render")
    assert response.status == 409
    assert response.body["status"] == "city_plans_unavailable"
    assert launcher.launches == []

    np.savez_compressed(world / "world_data.npz", land=np.ones((4, 8), dtype=bool))
    response, launcher = _dispatch(
        tmp_path, f"/api/worlds/{WORLD_ID}/city-plans/render")
    assert response.status == 200, response.body
    assert len(launcher.launches) == 1
    launch = launcher.launches[0]
    assert launch.kind == "city_plans" and launch.cancellable is True
    assert launch.memory_class == "light"
    assert launch.world_dir == str(world) and launch.seed == 991



def test_repeated_render_launches_get_distinct_outputs_before_queueing(tmp_path):
    _world(tmp_path)
    launches = []
    specs = []

    def launch(world_id, name, statement, runner, **kwargs):
        launches.append(name)
        return {'status': 'queued', 'name': name}, 200

    plan = {'base': 'full', 'resolution': {'width': 4096, 'height': 2048},
            'honesty': {'statement': 'honest', 'simulation': None}, 'tiles': 1, 'empty_layers': [],
            'tile_size': 2048, 'layer_ids': ['land'], 'detail': 0}
    old = tmp_path / WORLD_ID / 'renders' / 'full-4096px'
    old.mkdir(parents=True)
    old.joinpath('sentinel').write_text('existing render')
    with patch('world.render_studio.plan', return_value=plan), \
            patch('world.render_job_runner.render_studio_runner', side_effect=lambda spec: specs.append(spec)):
        for _ in range(3):
            response, _ = _dispatch(tmp_path, f'/api/worlds/{WORLD_ID}/render-studio/render',
                                    {'resolution': '4k'}, launch_render=launch)
            assert response.status == 200
            assert response.body['name'] == launches[-1]
    assert len(set(launches)) == 3
    assert all(name.startswith('full-4096px-') for name in launches)
    assert len({spec.out_dir for spec in specs}) == 3
    assert all(Path(spec.out_dir).name == name for spec, name in zip(specs, launches))
    assert old.joinpath('sentinel').read_text() == 'existing render'


def test_the_player_atlas_is_a_stoppable_job_for_one_campaign(tmp_path):
    world = _world(tmp_path)
    (world / "campaigns.json").write_text(json.dumps(
        {"active_id": "c1", "campaigns": [{"id": "c1", "name": "Table"}]}), encoding="utf-8")
    missing, launcher = _dispatch(tmp_path, f"/api/worlds/{WORLD_ID}/player-atlas/render",
                                  {"campaign": "nobody"})
    assert missing.status == 404 and launcher.launches == []
    response, launcher = _dispatch(tmp_path, f"/api/worlds/{WORLD_ID}/player-atlas/render",
                                   {"campaign": "c1"})
    assert response.status == 200
    spec = launcher.launches[0]
    assert spec.kind == "player_atlas" and spec.cancellable is True
    assert spec.memory_estimate_bytes > 0
    with patch("world.atlas_job_runners.run_player_atlas") as run:
        spec.runner("handle")
    assert run.call_args.args[1].campaign_id == "c1"


def test_plates_already_drawn_need_no_job(tmp_path, monkeypatch):
    world = _world(tmp_path)
    (world / "campaigns.json").write_text(json.dumps(
        {"active_id": "c1", "campaigns": [{"id": "c1", "name": "Table"}]}), encoding="utf-8")
    monkeypatch.setattr("world.player_atlas.current_record", lambda _w, _c: {"state": "complete"})
    response, launcher = _dispatch(tmp_path, f"/api/worlds/{WORLD_ID}/player-atlas/render",
                                   {"campaign": "c1"})
    assert response.status == 200 and response.body["status"] == "ready"
    assert launcher.launches == []


def test_a_rename_starts_its_label_redraw_on_the_server(tmp_path, monkeypatch):
    """The page started the label redraw after a rename, so a window closed
    a few seconds after saving never started it. A save that moves the
    world's labels-changed stamp starts the job itself, and the page's own
    request then follows the redraw already under way."""
    from studio_routes import jobs
    world = _world(tmp_path)
    _drawn_world_plate(world)
    ensure_manifest(str(world), world_id=WORLD_ID, seed=991, preset="balanced")
    launcher = Launcher()
    context = {"worlds_root": lambda: str(tmp_path), "launch": launcher}
    running = {}
    monkeypatch.setattr("world.jobs.REGISTRY.describe", lambda key: running.get(key))
    # A save that changed no drawn name starts nothing.
    assert jobs.refresh_labels_after_edit(WORLD_ID, str(world), None, context) is None
    assert launcher.launches == []
    update_manifest(str(world), {"health": {"maps_stale": True, "labels_changed": 12.5}})
    assert jobs.refresh_labels_after_edit(WORLD_ID, str(world), 12.5, context) is None
    assert launcher.launches == []
    assert jobs.refresh_labels_after_edit(WORLD_ID, str(world), None, context) == WORLD_ID
    [spec] = launcher.launches
    assert spec.kind == "atlas_variants"
    with patch("world.atlas_job_runners.run_atlas_variants") as run:
        spec.runner("handle")
    planned = run.call_args.args[1]
    assert planned.refresh_labels and planned.select_changed_labels
    assert planned.plates == ("00-world",)
    # Under way: another save is drawn by it, and the page attaches.
    running[WORLD_ID] = {"kind": "atlas_variants", "status": "running"}
    update_manifest(str(world), {"health": {"maps_stale": True, "labels_changed": 13.0}})
    assert jobs.refresh_labels_after_edit(WORLD_ID, str(world), 12.5, context) == WORLD_ID
    assert len(launcher.launches) == 1
    response, page = _dispatch(tmp_path, f"/api/worlds/{WORLD_ID}/atlas/render-variants",
                               {"refresh_labels": True})
    assert response.status == 200
    assert response.body == {"status": "running", "world_id": WORLD_ID}
    assert page.launches == []


def test_a_world_rename_that_moves_its_folder_starts_the_redraw_there(tmp_path, monkeypatch):
    """Renaming the world moves its folder to the new name before the Studio
    looks for the labels-changed stamp; it read the old folder, found
    nothing and started no redraw. It follows the move, under the new id."""
    from studio_routes import jobs
    from world.world_move import _record_alias
    world = _world(tmp_path)
    _drawn_world_plate(world)
    ensure_manifest(str(world), world_id=WORLD_ID, seed=991, preset="balanced")
    launcher = Launcher()
    context = {"worlds_root": lambda: str(tmp_path), "launch": launcher}
    monkeypatch.setattr("world.jobs.REGISTRY.describe", lambda key: None)
    update_manifest(str(world), {"health": {"maps_stale": True, "labels_changed": 12.5}})
    moved = tmp_path / "renamed-reach"
    world.rename(moved)
    _record_alias(str(tmp_path), WORLD_ID, moved.name)
    assert jobs.refresh_labels_after_edit(WORLD_ID, str(world), None, context) == moved.name
    [spec] = launcher.launches
    assert spec.kind == "atlas_variants" and spec.world_id == moved.name
    # A folder that is gone with no forwarding record starts nothing.
    jobs.refresh_labels_after_edit("world-gone", str(tmp_path / "world-gone"), None, context)
    assert len(launcher.launches) == 1


def test_canon_http_response_carries_the_job_started_on_the_moved_folder(tmp_path, monkeypatch):
    import studio
    from studio_routes.parsers import JsonResponse
    from world.world_move import _record_alias

    world = _world(tmp_path)
    _drawn_world_plate(world)
    ensure_manifest(str(world), world_id=WORLD_ID, seed=991, preset="balanced")
    canonical = tmp_path / "new-name"
    launcher = Launcher()
    monkeypatch.setattr(studio, "worlds_dir", lambda: str(tmp_path))
    monkeypatch.setattr(studio, "_launch_job", launcher)
    monkeypatch.setattr("world.jobs.REGISTRY.describe", lambda key: None)
    monkeypatch.setattr("world.world_collection.issue_missing", lambda _path: None)

    def patch(method, path, **_kwargs):
        assert method == "PATCH" and path.endswith("/lore_overrides")
        update_manifest(str(world), {"health": {"maps_stale": True, "labels_changed": 12.5}})
        world.rename(canonical)
        _record_alias(str(tmp_path), WORLD_ID, canonical.name)
        return JsonResponse({"folder": {"world_id": canonical.name, "moved_from": WORLD_ID}},
                            headers={"X-Test-Move": canonical.name})

    monkeypatch.setattr(studio, "dispatch_world_mutation_route", patch)
    handler = object.__new__(studio.StudioHandler)
    handler.command = "PATCH"
    handler.path = f"/api/worlds/{WORLD_ID}/lore_overrides"
    handler._authorize_mutation = lambda: True
    handler._read_json_body = lambda: ({}, True)

    def send(response):
        [spec] = launcher.launches
        assert spec.world_id == canonical.name
        assert response.body["atlas_label_job"] == canonical.name
        assert response.headers == {"X-Test-Move": canonical.name}
        return response.status

    handler._send_registered_response = send
    assert handler._dispatch_patch() == 200

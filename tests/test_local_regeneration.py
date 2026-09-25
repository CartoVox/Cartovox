"""Selective regeneration boundaries are explicit, conservative and read-only."""

from world.override import save_world_overrides
from world.sculpt_review import review_world
from tests.test_sculpt_preview import _fingerprints, _world


def _review(world, overrides, strategy="append"):
    return review_world(
        str(world), world.name, overrides, strategy, "r0003"
    )["local_regeneration"]


def _brush(identifier="edit_boundary_peak", **values):
    return {
        "id": identifier,
        "mode": "delta",
        "lat": 0,
        "lon": 0,
        "radius_km": 500,
        "delta_m": 1200,
        **values,
    }


def test_dateline_boundary_uses_small_wrapped_window_and_real_dependencies(tmp_path):
    world = _world(tmp_path)
    before = _fingerprints(world)
    result = _review(world, {
        "elevation_nudges": [_brush(lon=179, radius_km=800)]})
    footprint = result["requested_footprint"]
    assert footprint["cells"] > 0
    assert footprint["bounds"]["crosses_antimeridian"] is True
    assert footprint["bounds"]["longitude_span_deg"] < 90
    assert result["dependency_boundary"]["earliest_stage"] == "climate"
    assert result["dependency_boundary"]["systems"][0]["id"] == "climate"
    assert result["execution"]["selective_available"] is False
    assert {row["code"] for row in result["execution"]["blockers"]} >= {
        "partial_pipeline_runner", "climate_boundary_conditions",
        "drainage_boundary_conditions", "boundary_blending"}
    assert result["provenance"]["read_only"] is True
    assert result["provenance"]["world_data_snapshot"]["relative_path"] == (
        "world_data.npz")
    assert result["provenance"]["world_data_snapshot"]["size_bytes"] > 0
    assert _fingerprints(world) == before


def test_changed_edit_boundary_contains_before_and_after_locations(tmp_path):
    world = _world(tmp_path)
    save_world_overrides(str(world), {
        "elevation_nudges": [_brush(lat=-32, lon=-40)]})
    result = _review(world, {
        "elevation_nudges": [_brush(lat=34, lon=52)]}, "replace")
    operation = result["operations"][0]
    bounds = operation["bounds"]
    assert operation["change"] == "changed"
    assert bounds["south"] < -20 and bounds["north"] > 20
    assert bounds["west"] < -30 and bounds["east"] > 40
    assert result["requested_footprint"]["operation_count"] == 1


def test_protection_overlap_and_limit_are_reported(tmp_path):
    world = _world(tmp_path)
    preserve = {
        "id": "edit_boundary_preserve", "mode": "protect",
        "protection_scope": "terrain", "lat": 0, "lon": 0,
        "radius_km": 500,
    }
    result = _review(world, {
        "elevation_nudges": [_brush(), preserve]})
    terrain = result["protections"]["terrain"]
    assert terrain["cells"] > 0
    assert terrain["overlap_cells"] == terrain["cells"]
    assert "elevation" in result["protections"]["statement"]
    assert "downstream_feature_locks" in {
        row["code"] for row in result["execution"]["blockers"]}


def test_story_pin_has_targeted_output_boundary_but_no_fake_partial_apply(tmp_path):
    world = _world(tmp_path)
    result = _review(world, {"custom_pois": [{
        "id": "edit_boundary_story", "name": "Ash Gate",
        "lat": 12, "lon": 25,
    }]})
    assert result["requested_footprint"]["cells"] == 1
    assert result["requested_footprint"]["geometry_complete"] is True
    assert result["dependency_boundary"]["scope"] == "targeted_outputs"
    assert result["dependency_boundary"]["earliest_stage"] == "lore"
    assert [row["id"] for row in result["dependency_boundary"]["systems"]] == [
        "lore"]
    assert [row["code"] for row in result["execution"]["blockers"]] == [
        "partial_pipeline_runner"]


def test_missing_geometry_is_visible_and_blocks_local_coverage(tmp_path):
    world = _world(tmp_path)
    result = _review(world, {"custom_pois": [{
        "id": "edit_boundary_missing", "name": "Unplaced note"}]})
    assert result["requested_footprint"]["cells"] == 0
    assert result["requested_footprint"]["geometry_complete"] is False
    assert result["operations"][0]["geometry_error"]
    assert result["execution"]["blockers"][0]["code"] == (
        "unresolved_edit_geometry")


def test_same_revision_and_batch_produce_same_provenance(tmp_path):
    world = _world(tmp_path)
    overrides = {"elevation_nudges": [_brush(lat=7, lon=11)]}
    first = _review(world, overrides)
    second = _review(world, overrides)
    assert first["review_id"] == second["review_id"]
    assert (first["provenance"]["edit_digest_sha256"]
            == second["provenance"]["edit_digest_sha256"])


def test_a_pin_the_saved_simulation_answers_starts_at_the_names(tmp_path, monkeypatch):
    # The world's checkpoint is judged by world.stage_checkpoint; here it says yes.
    monkeypatch.setattr("world.stage_checkpoint.would_resume", lambda *_args: (True, ""))
    world = _world(tmp_path)
    before = _fingerprints(world)
    review = review_world(str(world), world.name, {"custom_pois": [{
        "id": "edit_boundary_story", "name": "Ash Gate", "lat": 12, "lon": 25}]},
        "append", "r0003")
    execution = review["local_regeneration"]["execution"]
    assert execution["selective_available"] is True
    assert execution["current_mode"] == "resume_after_simulation"
    assert execution["blockers"] == []
    assert review["plan"]["applied_via"] == "resume"
    assert review["scope"].startswith("Apply starts at the names")
    assert _fingerprints(world) == before

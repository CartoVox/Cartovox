"""Phase 5.2 parameterized saved-world read route extraction."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from professionalization_world import build_professionalization_world
from studio_routes.parsers import BinaryResponse, FileResponse
from studio_routes.registry import route_inventory
from studio_routes.world_read import WORLD_READ_ROUTES, dispatch_world_read_route
from world.ui_text import Text, error_body


WORLD_ID = "world_professionalization"


def _dispatch(root: Path, suffix: str, query=None):
    return dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/{suffix}",
        query=query or {}, worlds_root=str(root))


def test_parameterized_world_registry_is_unique_and_governed():
    patterns = [route.pattern for route in WORLD_READ_ROUTES]
    # 65 before a chapter's journey and calendar figures gained their GET;
    # 67 once the live Sculptor loads the saved elevation as one packed body;
    # 68 once World-map hotspots gained their GET; 69 once realms' arms did;
    # 70 once the realms' outlines did (the map tinted by relations); 71 once
    # the web of relations did; 72 once a name could be asked for by meaning;
    # 73 once a province's counties (and their parts) could be read; 74 once
    # a world's mineral and gem deposits could be pinpointed; 75 once the
    # Lexicon could be read; 76 once the World panel could ask what a world
    # means (GET meaning); 79 once Living History could be read (GET history,
    # history/eras for the scrubber, history/why for the border tracer); 80
    # once volcanoes, caves and coastal landforms could be read (GET geosites);
    # 81 adds the read-only place-to-manuscript destination review;
    # 82 adds the saved geology authoring state and preview.
    assert len(patterns) == len(set(patterns))
    assert "/api/worlds/{world_id}/map-tile" in patterns
    assert "/api/worlds/{world_id}/geology" in patterns
    assert "/api/worlds/{world_id}/deposits" in patterns
    assert "/api/worlds/{world_id}/geosites" in patterns
    assert "/api/worlds/{world_id}/manuscript/scene-start" in patterns
    assert "/api/worlds/{world_id}/manuscript/chapter-figure" in patterns
    assert "/api/worlds/{world_id}/sculpt-field" in patterns
    inventory = {
        row["pattern"] for row in route_inventory() if row["method"] == "GET"
    }
    assert set(patterns) <= inventory
    assert {
        "/api/worlds/{world_id}/maps",
        "/api/worlds/{world_id}/cell",
        "/api/worlds/{world_id}/campaigns",
        "/api/worlds/{world_id}/physiography/{path}",
        "/api/worlds/{world_id}/region/image",
        "/api/worlds/{world_id}/downscale/image",
        "/api/worlds/{world_id}/rainfall-bands",
        "/api/worlds/{world_id}/dynamic-map",
        "/api/worlds/{world_id}/scaled-map",
        "/api/worlds/{world_id}/classification",
        "/api/worlds/{world_id}/climate-profiles",
        "/api/worlds/{world_id}/feature-selection",
        "/api/worlds/{world_id}/render-studio/feature-labels",
        "/api/worlds/{world_id}/file/{path}",
        "/api/worlds/{world_id}/plates",
        "/api/worlds/{world_id}/styles/{path}",
    } <= set(patterns)


def test_parameterized_dispatch_validates_one_immediate_world_child(tmp_path):
    assert dispatch_world_read_route(
        "/api/not-a-world-route", query={}, worlds_root=str(tmp_path)) is None
    missing = dispatch_world_read_route(
        "/api/worlds/missing/maps", query={}, worlds_root=str(tmp_path))
    assert missing.status == 404 and missing.body == error_body(Text("World not found"))
    traversal = dispatch_world_read_route(
        "/api/worlds/../maps", query={}, worlds_root=str(tmp_path))
    assert traversal.status == 400
    assert traversal.body == {"error": "Invalid world"}


def test_fixture_exercises_saved_reports_maps_and_cell_inspection(tmp_path):
    world = build_professionalization_world(tmp_path)
    assert world.name == WORLD_ID

    assert _dispatch(tmp_path, "domestication").body["schema_version"] == 1
    assert _dispatch(tmp_path, "aquifers").body["aquifers"][0]["name"] == (
        "Meridian Basin Aquifer")
    physiography = _dispatch(tmp_path, "physiography")
    assert physiography.body["regions"][0]["name"] == "Western Lowlands"
    detail = _dispatch(tmp_path, "physiography/land_0")
    assert detail.status == 200
    assert detail.body_etag is True
    assert detail.cache_control == "private, no-cache, must-revalidate"

    maps = _dispatch(tmp_path, "maps")
    assert maps.status == 200
    assert any(view["id"] == "relief" for view in maps.body["views"])
    cell = _dispatch(tmp_path, "cell", {"lat": ["-3.75"], "lon": ["-116.25"]})
    assert cell.status == 200
    assert cell.body["coordinates"]["cell_center_latitude"] == -3.75


def test_every_registered_world_read_pattern_matches_its_example_path():
    for route in WORLD_READ_ROUTES:
        path = route.pattern.replace("{world_id}", WORLD_ID).replace(
            "{path}", "land_0")
        assert route.expression.fullmatch(path), route.pattern


def test_cell_retries_only_a_source_change_with_a_bounded_settle_window(tmp_path):
    from world.cell_data import WorldChangedError
    build_professionalization_world(tmp_path)
    query = {"lat": ["0"], "lon": ["0"]}
    with (
        patch("world.cell_inspector.inspect_world_cell", side_effect=[
            WorldChangedError(), WorldChangedError(), {"fresh": True}
        ]) as inspect,
        patch("time.sleep") as sleep,
    ):
        response = _dispatch(tmp_path, "cell", query)
        assert response.status == 200 and response.body == {"fresh": True}
        assert inspect.call_count == 3
        assert [call.args for call in sleep.call_args_list] == [(0.05,), (0.1,)]
    with (
        patch("world.cell_inspector.inspect_world_cell",
              side_effect=WorldChangedError()) as inspect,
        patch("time.sleep") as sleep,
    ):
        # Retries are bounded by three seconds, not by a count: a read hashes
        # the archive twice, which on a slow disk outlasts short fixed pauses.
        assert _dispatch(tmp_path, "cell", query).status == 400
        pauses = [call.args[0] for call in sleep.call_args_list]
        assert pauses[:4] == [0.05, 0.1, 0.2, 0.4]
        assert all(pause <= 0.5 for pause in pauses)
        assert 2.0 <= sum(pauses) <= 3.0
        assert inspect.call_count == len(pauses) + 1
    with (
        patch("world.cell_inspector.inspect_world_cell",
              side_effect=ValueError("invalid coordinates")) as inspect,
        patch("time.sleep") as sleep,
    ):
        assert _dispatch(tmp_path, "cell", query).status == 400
        assert inspect.call_count == 1
        sleep.assert_not_called()


def test_render_routes_publish_typed_transport_and_preserve_defaults(tmp_path):
    build_professionalization_world(tmp_path)
    control_spec = {
        "parameters": [{"key": "sea_level_delta", "default": 0}],
        "overlays": [{"key": "cradles", "default": True}],
    }
    with (
        patch("world.dynamic_map_controls.dynamic_map_spec",
              return_value=control_spec),
        patch("world.dynamic_maps.render_dynamic_map",
              return_value=b"rendered-png") as render,
    ):
        response = _dispatch(
            tmp_path, "dynamic-map", {"view": ["domestication"]})
    assert isinstance(response, BinaryResponse)
    assert response.body == b"rendered-png"
    assert response.content_type == "image/png"
    # A validator named by the picture's inputs (world/render_cache.py).
    assert response.etag.startswith('"cv-') and response.body_etag is False
    assert render.call_args.kwargs["sea_level_delta"] == 0
    assert render.call_args.kwargs["cradles"] is True

    with (
        patch("world.upsample.render_scaled_source",
              return_value=str(tmp_path / "relief_2x.png")),
        patch("world.upsample.scaled_source_etag", return_value='"saved-etag"'),
    ):
        response = _dispatch(
            tmp_path, "scaled-map", {"view": ["relief"], "scale": ["2"]})
    assert isinstance(response, FileResponse)
    assert response.path.endswith("relief_2x.png")
    assert response.content_type == "image/png"
    assert response.cache_control == "private, no-cache, must-revalidate"
    assert response.etag == '"saved-etag"'



def test_projected_relief_re_resolves_a_vanished_scaled_source(tmp_path):
    import io
    import numpy as np
    from PIL import Image
    from world.upsample import scaled_view_required_fields

    world = tmp_path / WORLD_ID
    source = world / "projection_sources" / "01_relief@1x.png"
    source.parent.mkdir(parents=True)
    np.savez(world / "world_data.npz",
             **{key: np.zeros((2, 2)) for key in scaled_view_required_fields("relief")})
    calls = []

    def source_after_rebuild(*args):
        calls.append(args)
        if len(calls) == 2:
            Image.new("RGB", (72, 36), (40, 80, 120)).save(source)
        return str(source)

    with patch("world.upsample.render_scaled_source", side_effect=source_after_rebuild):
        response = _dispatch(tmp_path, "file/01_relief.png",
                             {"projection": ["equal-earth"], "caption": ["0"]})

    assert calls == [(str(world), "relief", 1)] * 2
    assert isinstance(response, BinaryResponse)
    with Image.open(io.BytesIO(response.body)) as image:
        assert image.getpixel((image.width // 2, image.height // 2))[:3] == (40, 80, 120)


def test_fixture_exercises_authoring_and_explanation_reads(tmp_path):
    build_professionalization_world(tmp_path)

    campaigns = _dispatch(tmp_path, "campaigns")
    assert campaigns.body["active_id"] == "campaign_fixture"
    chronicle = _dispatch(tmp_path, "historical-map")
    assert chronicle.body["active_era_id"] == "era_fixture"
    projects = _dispatch(tmp_path, "regional-projects")
    assert projects.body["projects"] == []
    lore = _dispatch(tmp_path, "lore-map")
    assert lore.status == 200 and lore.body["features"]
    names = _dispatch(tmp_path, "names")
    assert names.body["registry"]["records"]
    edits = _dispatch(tmp_path, "edits")
    assert edits.body["world_id"] == WORLD_ID
    assert edits.body["operations"] == []

    calendar = _dispatch(tmp_path, "calendar", {"day": ["42.5"]})
    assert calendar.status == 200 and "date" in calendar.body
    climate = _dispatch(
        tmp_path, "climate-why", {"lat": ["-3.75"], "lon": ["-116.25"]})
    assert climate.status == 200 and climate.body["method"]


def test_historical_map_reads_inside_the_document_snapshot(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from world import historical_maps

    world = build_professionalization_world(tmp_path)
    held = []

    @contextmanager
    def snapshot(directory, *, timeout, shared):
        assert Path(directory) == world
        assert timeout is None
        held.append(shared)
        try:
            yield
        finally:
            held.pop()

    def historical_map(directory, *, draft):
        assert Path(directory) == world and draft
        assert held
        return {"active_era_id": "snapshot"}

    monkeypatch.setattr("world.document_lock.document_lock", snapshot)
    monkeypatch.setattr("world.political_maps.publication_pending", lambda _world: False)
    monkeypatch.setattr(historical_maps, "load_historical_map", historical_map)
    assert _dispatch(tmp_path, "historical-map").body == {"active_era_id": "snapshot"}
    assert not held


def test_extracted_routes_keep_actionable_error_shapes(tmp_path):
    build_professionalization_world(tmp_path)
    bad_day = _dispatch(tmp_path, "calendar", {"day": ["tomorrow"]})
    assert bad_day.status == 400
    assert bad_day.body == {"error": "day must be a number"}


def test_downscale_accepts_a_rectangle_and_a_drawing_style(tmp_path):
    build_professionalization_world(tmp_path)
    box = {"north": ["20"], "south": ["0"], "west": ["-30"], "east": ["0"],
           "scale": ["2"]}
    summary = _dispatch(tmp_path, "downscale", box)
    assert summary.status == 200
    assert summary.body["scale"] == 2
    assert summary.body["bounds"] == [20.0, 0.0, -30.0, 0.0]

    image = _dispatch(tmp_path, "downscale/image", {**box, "style": ["rainfall"]})
    assert isinstance(image, FileResponse)
    assert image.path.endswith("_2x_rainfall.png") and "box_" in image.path
    relief = _dispatch(tmp_path, "downscale/image", box)
    assert relief.path.endswith("_2x.png")
    # Drawn into the rebuildable tile cache, never beside the saved files,
    # and served from there on the next visit without re-simulating.
    from world.storage import classify_path
    world_dir = Path(relief.path).parents[1]
    assert classify_path(str(Path(relief.path).relative_to(world_dir))) == "derived_cache"
    assert not list(world_dir.glob("downscale_*"))
    import world.downscale as downscale
    downscale._RECENT.clear()
    again = _dispatch(tmp_path, "downscale/image", box)
    assert again.path == relief.path and not downscale._RECENT
    assert _dispatch(tmp_path, "downscale", box).body == summary.body
    assert not downscale._RECENT

    bad = _dispatch(tmp_path, "downscale/image", {**box, "style": ["sepia"]})
    assert bad.status == 400 and "style" in bad.body["error"]
    # The centre-and-span form still works unchanged.
    legacy = _dispatch(tmp_path, "downscale",
                       {"lat": ["10"], "lon": ["-15"], "span": ["12"], "scale": ["2"]})
    assert legacy.status == 200 and legacy.body["scale"] == 2

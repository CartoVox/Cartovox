"""Contracts for the extracted specialist saved-world GET routes."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from studio_routes.parsers import BinaryResponse, FileResponse
from studio_routes.world_read import dispatch_world_read_route
from world.ui_text import Text, error_body


WORLD_ID = "world_special_reads"


def _world(root: Path) -> Path:
    world = root / WORLD_ID
    world.mkdir()
    return world


def _dispatch(root: Path, suffix: str, query=None):
    return dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/{suffix}", query=query or {},
        worlds_root=str(root))


def test_travel_classification_and_audit_reads_delegate(tmp_path):
    world = _world(tmp_path)
    with patch("world.travel_inputs.travel_places", return_value={"places": [1]}) as read:
        response = _dispatch(tmp_path, "travel/places")
    read.assert_called_once_with(str(world))
    assert response.body == {"places": [1]}

    (world / "world_config.json").write_text(
        json.dumps({"seed": 42}), encoding="utf-8")
    with patch(
            "world.planet_classes.classify_planet",
            return_value={"class_id": "terrestrial"}) as classify:
        response = _dispatch(tmp_path, "classification")
    classify.assert_called_once_with({"seed": 42})
    assert response.body == {"class_id": "terrestrial"}

    with patch(
            "world.tectonic_director.audit",
            return_value={"verdict": "coherent"}) as audit:
        response = _dispatch(tmp_path, "tectonic-director/audit")
    audit.assert_called_once_with(str(world))
    assert response.body == {"verdict": "coherent"}


def test_climate_reads_preserve_coordinates_layers_and_error_shapes(tmp_path):
    world = _world(tmp_path)
    with (
        patch("world.climate_lab.profiles",
              return_value={"profiles": []}) as profiles,
        patch("world.climate_lab.moisture_path",
              return_value={"steps": []}) as moisture,
        patch("world.climate_lab.seasonal_frames",
              return_value={"frames": []}) as seasons,
        patch("world.climate_lab.plausibility",
              return_value={"verdict": "pass"}) as plausibility,
    ):
        assert _dispatch(
            tmp_path, "climate-profiles",
            {"lat": ["12.5"], "lon": ["-41"]}).body == {"profiles": []}
        assert _dispatch(
            tmp_path, "climate-moisture-path",
            {"lat": ["12.5"], "lon": ["-41"]}).body == {"steps": []}
        seasons_body = _dispatch(
            tmp_path, "climate-seasons",
            {"layer": ["rainfall"], "lat": ["12.5"], "lon": ["-41"]}).body
        assert seasons_body["frames"] == []
        # The Climate Lab's field starts from the world's own value.
        assert isinstance(seasons_body["settings"]["axial_tilt_deg"], float)
        assert _dispatch(tmp_path, "climate-plausibility").body == {
            "verdict": "pass"}
    profiles.assert_called_once_with(str(world), 12.5, -41.0)
    moisture.assert_called_once_with(str(world), 12.5, -41.0)
    seasons.assert_called_once_with(
        str(world), "rainfall", at={"lat": 12.5, "lon": -41.0})
    plausibility.assert_called_once_with(str(world))

    invalid = _dispatch(
        tmp_path, "climate-profiles", {"lat": ["north"]})
    assert invalid.status == 400
    assert invalid.body == {"error": "lat must be a number"}


def test_feature_and_erosion_reads_publish_typed_outputs(tmp_path):
    world = _world(tmp_path)
    with patch(
            "world.feature_selection.render_feature_selection",
            return_value={"feature_id": "land:1"}) as render:
        response = _dispatch(
            tmp_path, "feature-selection", {"feature_id": ["land:1"]})
    render.assert_called_once_with(str(world), "land:1")
    assert response.body == {"feature_id": "land:1"}

    with (
        patch("world.erosion_lab.overlay_field",
              return_value=[[0.5]]) as overlay,
        patch("world.erosion_lab.overlay_image") as overlay_image,
    ):
        from PIL import Image
        overlay_image.return_value = Image.new('RGBA', (16, 8), (255, 100, 0, 120))
        response = _dispatch(
            tmp_path, "erosion-lab/overlay",
            {"key": ["incision"], "divisor": ["4"]})
    assert isinstance(response, BinaryResponse)
    assert response.body.startswith(b'\x89PNG')
    assert not list(world.glob('erosion_overlay_*.png'))
    assert response.content_type == "image/png"
    assert overlay.call_args.kwargs["divisor"] == 4
    overlay_image.assert_called_once_with([[0.5]])


def test_file_plate_and_style_reads_keep_path_and_catalog_contracts(tmp_path):
    world = _world(tmp_path)
    plates = world / "plates"
    styles = world / "styles"
    plates.mkdir()
    styles.mkdir()
    (plates / "01-testland.png").write_bytes(b"png")
    (plates / "01-testland-unlabelled.png").write_bytes(b"png")
    (styles / "style_ink.png").write_bytes(b"png")
    (world / "world_summary.json").write_text(
        json.dumps({"atlas_render": {"status": "complete"}}),
        encoding="utf-8")

    catalog = _dispatch(tmp_path, "plates")
    assert {row["variant"] for row in catalog.body["plates"]} == {
        "named", "unlabelled"}
    assert catalog.body["styles"][0]["key"] == "ink"
    assert catalog.body["atlas_render"] == {"status": "complete"}

    file_response = _dispatch(tmp_path, "file/plates/01-testland.png")
    assert isinstance(file_response, FileResponse)
    assert file_response.path == str(plates / "01-testland.png")
    traversal = _dispatch(tmp_path, "file/../world_summary.json")
    assert traversal.status == 400
    assert traversal.body == error_body(Text("Invalid path"))

    with patch(
            "world.styles.saved_derived_style_needs_refresh",
            return_value=False):
        style = _dispatch(tmp_path, "styles/ink")
    assert isinstance(style, FileResponse)
    assert style.path == str(styles / "style_ink.png")
    invalid = _dispatch(tmp_path, "styles/Ink!")
    assert invalid.status == 400 and invalid.body == error_body(Text("Invalid style"))

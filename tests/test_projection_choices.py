"""Projection choices are distinct, labelled, and reproducible."""

from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from world.projection import (
    PROJECTION_SPECS,
    export_projection_image,
    projection_spec,
    reproject_compromise_image,
)


def _coordinate_image(width=120, height=60):
    yy, xx = np.mgrid[0:height, 0:width]
    pixels = np.zeros((height, width, 4), dtype=np.uint8)
    pixels[..., 0] = np.rint(xx / (width - 1) * 255).astype(np.uint8)
    pixels[..., 1] = np.rint(yy / (height - 1) * 255).astype(np.uint8)
    pixels[..., 2] = 80
    pixels[..., 3] = 255
    return Image.fromarray(pixels, "RGBA")


@pytest.mark.parametrize("projection", ["equal-earth", "mollweide", "robinson"])
def test_full_world_projections_are_deterministic_and_keep_a_transparent_frame(
        projection):
    source = _coordinate_image()
    first = reproject_compromise_image(source, projection)
    second = reproject_compromise_image(source, projection)

    assert first.mode == "RGBA"
    assert first.size == second.size
    assert first.tobytes() == second.tobytes()
    assert first.width == source.width
    assert abs(first.width / first.height
               - PROJECTION_SPECS[projection]["aspect"]) < 0.05
    assert first.getpixel((0, 0))[3] == 0
    centre = first.getpixel((first.width // 2, first.height // 2))
    assert centre[3] == 255
    assert abs(centre[0] - 128) < 8
    assert abs(centre[1] - 128) < 8


def test_projection_export_embeds_identity_and_distortion_metadata(tmp_path):
    source = tmp_path / "source.png"
    output = tmp_path / "projections" / "equal-earth" / "relief.png"
    _coordinate_image().save(source)

    metadata = export_projection_image(
        str(source), str(output), projection="equal-earth")
    with Image.open(output) as rendered:
        embedded = dict(rendered.info)

    assert metadata["projection_id"] == "equal-earth"
    assert metadata["property"] == "equal-area"
    assert embedded["Projection"] == "Equal Earth"
    assert embedded["Projection property"] == "equal-area"
    assert "preserved" in embedded["Projection distortion"]


def test_projection_registry_is_deliberate_and_rejects_unknown_names():
    assert set(PROJECTION_SPECS) == {
        "mercator", "equal-earth", "mollweide", "robinson"}
    assert projection_spec("equal_earth")["id"] == "equal-earth"
    with pytest.raises(ValueError, match="Projection must be"):
        projection_spec("invented")


def test_projection_endpoint_is_governed_as_a_binary_derived_export():
    from world.endpoint_contract import endpoint_contracts

    rows = {row["id"]: row for row in endpoint_contracts()}
    row = rows["GET /api/worlds/{world_id}/export/projection"]
    assert row["owner"]["service"] == "world.projection"
    assert row["response"]["media_type"] == "image/png"
    assert row["side_effect"] == "derived-artifact-write"

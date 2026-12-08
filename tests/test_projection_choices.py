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


@pytest.mark.parametrize("projection", ["equal-earth", "mollweide", "robinson", "gott"])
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


def test_the_gott_disk_puts_north_on_the_left_and_meets_itself_at_the_rim():
    """Gott, Goldberg and Vanderbei's double-sided disk, as the paper lays it out.

    The left disk is the northern hemisphere centred on its pole, the right the
    southern. The southern face is mirrored so a coastline crossing the
    equator continues across the point where the disks touch; the four
    corners and the hollows above and below that point are sky.
    """
    source = _coordinate_image(width=360, height=180)
    out = reproject_compromise_image(source, "gott", width=720)
    assert out.size == (720, 360)
    pixels = np.asarray(out)
    # Disk centres are the poles: the top row of the source on the left,
    # the bottom row on the right.
    north_centre = pixels[180, 180]
    south_centre = pixels[180, 540]
    assert north_centre[3] == 255 and south_centre[3] == 255
    assert north_centre[1] < 4 and south_centre[1] > 251
    # Sky: the corners and the pinch above the point where the disks meet.
    assert pixels[0, 0, 3] == 0 and pixels[359, 719, 3] == 0
    assert pixels[20, 360, 3] == 0
    # Both disks are the same size and reach the full sheet height.
    assert pixels[2, 180, 3] == 255 and pixels[357, 540, 3] == 255
    assert pixels[180, 2, 3] == 255 and pixels[180, 717, 3] == 255
    # The prime meridian is the horizontal midline (red channel = longitude,
    # so 0 degrees east reads mid-grey); it runs through both centres toward
    # the touching point. 180 degrees runs from each centre to the outer rim.
    assert abs(int(pixels[180, 300, 0]) - 128) <= 3
    assert abs(int(pixels[180, 420, 0]) - 128) <= 3
    # 90W reads a quarter of the way across the source: at the bottom of
    # the left disk, and (mirrored) at the bottom of the right disk too.
    assert abs(int(pixels[353, 180, 0]) - 64) <= 4
    assert abs(int(pixels[353, 540, 0]) - 64) <= 4
    # The southern face is mirrored: a point just above the equator at 90E
    # (top of the left disk) continues just below it at the top of the right.
    top_north = pixels[6, 180]
    top_south = pixels[6, 540]
    assert abs(int(top_north[0]) - int(top_south[0])) <= 3
    assert abs(int(top_north[0]) - 191) <= 4  # 90E is three quarters across
    assert abs(int(top_north[1]) - 128) <= 6 and abs(int(top_south[1]) - 128) <= 6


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
        "equirectangular", "mercator", "equal-earth", "mollweide", "robinson", "gott",
        "cahill", "waterman", "icosahedron", "orthographic", "winkel-tripel", "sinusoidal",
        "goode-homolosine", "dymaxion"}
    assert projection_spec("equal_earth")["id"] == "equal-earth"
    # The View menu calls the simulation's own sheet Stretched.
    assert projection_spec("stretched")["id"] == "equirectangular"
    assert projection_spec("plate_carree")["id"] == "equirectangular"
    with pytest.raises(ValueError, match="Projection must be"):
        projection_spec("invented")


def test_projection_endpoint_is_governed_as_a_binary_derived_export():
    from world.endpoint_contract import endpoint_contracts

    rows = {row["id"]: row for row in endpoint_contracts()}
    row = rows["GET /api/worlds/{world_id}/export/projection"]
    assert row["owner"]["service"] == "world.projection"
    assert row["response"]["media_type"] == "image/png"
    assert row["side_effect"] == "derived-artifact-write"

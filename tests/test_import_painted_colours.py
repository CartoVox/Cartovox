"""Maps filled with flat colours: ground covers are read as ground, and a
violet realm is land."""
import base64
import io

import numpy as np
import pytest
from PIL import Image

from import_sheets import HEIGHT, WIDTH, heights, overlap, painted, png
from world import import_workshop as iw

LAND = heights() > 0
ROW, COLUMN = np.mgrid[:HEIGHT, :WIDTH]
COVERS = painted(LAND, [(ROW < 60, (236, 240, 242)), ((ROW >= 60) & (ROW < 110), (70, 125, 60)),
                        (ROW >= 110, (220, 200, 130))], (120, 170, 205))
REALMS = painted(LAND, [(COLUMN < 100, (200, 180, 225)), ((COLUMN >= 100) & (COLUMN < 180), (240, 200, 205)),
                        ((COLUMN >= 180) & (ROW < 100), (205, 230, 200)),
                        ((COLUMN >= 180) & (ROW >= 100), (245, 235, 190))], (170, 205, 235))


def confirmed(result):
    picture = Image.open(io.BytesIO(base64.b64decode(
        result["land_mask_data_url"].split(",")[1]))).convert("L")
    return np.asarray(picture.resize((WIDTH, HEIGHT), Image.Resampling.NEAREST)) > 127


def test_a_flat_coloured_ground_map_is_read_for_its_covers():
    result = iw.inspect(png(COVERS), "biomes.png")
    assert result["using_kind"] == "colour-map"
    assert overlap(confirmed(result), LAND) > 0.99


def test_a_political_map_keeps_its_violet_realm_and_steers_no_climate():
    result = iw.inspect(png(REALMS), "realms.png")
    # A realm's colour says nothing about its ground.
    assert result["using_kind"] == "land-water"
    assert overlap(confirmed(result), LAND) > 0.99


def test_a_sea_painted_violet_is_still_the_sea():
    violet = painted(LAND, [(ROW < 90, (90, 150, 70)), (ROW >= 90, (210, 190, 120))], (150, 130, 215))
    result = iw.inspect(png(violet), "violet.png")
    assert overlap(confirmed(result), LAND) > 0.98


@pytest.mark.parametrize("quality", [35, 75])
def test_a_jpeg_of_a_ground_map_is_not_taken_for_relief(quality):
    """Compression speckle passed for shading, so a desert became a plateau."""
    buffer = io.BytesIO()
    Image.fromarray(COVERS).resize((WIDTH * 4, HEIGHT * 4), 0).save(buffer, "JPEG", quality=quality)
    result = iw.inspect(buffer.getvalue(), "biomes.jpg")
    assert result["using_kind"] == "colour-map"
    assert overlap(confirmed(result), LAND) > 0.98


def test_a_relief_ramp_is_still_relief():
    """Tints that run into each other are heights, speckled or not."""
    metres = heights()
    stops = [-4100, -1, 0, 300, 900, 1800, 3500]
    ramp = [(40, 80, 150), (150, 200, 235), (90, 150, 80), (200, 205, 130), (220, 190, 120),
            (160, 110, 70), (240, 240, 240)]
    rgb = np.uint8(np.dstack([np.interp(metres, stops, [c[i] for c in ramp]) for i in range(3)]))
    for style in ("PNG", "JPEG"):
        buffer = io.BytesIO()
        Image.fromarray(rgb).resize((WIDTH * 4, HEIGHT * 4), Image.Resampling.BICUBIC).save(buffer, style)
        assert iw.inspect(buffer.getvalue(), "relief." + style.lower())["using_kind"] == "hypsometric-map"

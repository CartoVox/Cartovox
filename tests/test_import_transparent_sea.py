"""A map saved with its sea transparent keeps what is drawn on its land."""
import base64
import io

import numpy as np
import pytest
from PIL import Image

from import_sheets import HEIGHT, WIDTH, eight_bit, greys, heights, overlap, painted, png
from world import import_workshop as iw

METRES = heights()
LAND = METRES > 0
GREY = eight_bit(greys(METRES))
ROW, _COLUMN = np.mgrid[:HEIGHT, :WIDTH]


def layered(rgb, hidden):
    """RGBA with the sea fully transparent over the ``hidden`` colour."""
    pixels = np.dstack([rgb, np.uint8(LAND * 255)])
    pixels[~LAND, :3] = hidden
    return png(pixels)


def confirmed(result):
    picture = Image.open(io.BytesIO(base64.b64decode(
        result["land_mask_data_url"].split(",")[1]))).convert("L")
    return np.asarray(picture.resize((WIDTH, HEIGHT), Image.Resampling.NEAREST)) > 127


@pytest.mark.parametrize("hidden", [0, 255])
def test_heights_under_a_transparent_sea_are_kept(hidden):
    data = layered(np.dstack([GREY] * 3), hidden)
    result = iw.inspect(data, "heights.png")
    assert result["using_kind"] == "heightfield"
    assert overlap(confirmed(result), LAND) > 0.99
    prepared = iw.prepare_generation(data, "heights.png", kind="heightfield")
    tones = np.asarray(Image.open(io.BytesIO(prepared["data"])).convert("F").resize(
        (WIDTH, HEIGHT), Image.Resampling.BILINEAR))
    assert np.corrcoef(tones[LAND], METRES[LAND])[0, 1] > 0.9


@pytest.mark.parametrize("hidden", [0, 255])
def test_ground_colours_under_a_transparent_sea_are_read(hidden):
    covers = painted(LAND, [(ROW < 60, (236, 240, 242)), ((ROW >= 60) & (ROW < 110), (70, 125, 60)),
                            (ROW >= 110, (220, 200, 130))], (0, 0, 0))
    result = iw.inspect(layered(covers, hidden), "biomes.png")
    assert result["using_kind"] == "colour-map"
    assert overlap(confirmed(result), LAND) > 0.99


def test_a_plain_silhouette_is_still_only_a_coastline():
    result = iw.inspect(layered(np.full((HEIGHT, WIDTH, 3), 160, np.uint8), 0), "land.png")
    assert result["using_kind"] == "transparent-mask"
    assert overlap(confirmed(result), LAND) > 0.99

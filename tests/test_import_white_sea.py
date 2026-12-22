"""A heightmap whose sea is white is read with the white as water.

Every such sheet came back as its own negative: the ocean became one flat
highland and every continent lay on the sea bed.
"""
import base64
import io

import numpy as np
import pytest
from PIL import Image

from import_sheets import HEIGHT, WIDTH, eight_bit, greys, heights, overlap, png
from world import import_workshop as iw
from world import import_white_sea

METRES = heights()
LAND = METRES > 0
TONES = greys(METRES)
#: Light side down: the highest summit is the darkest tone.
UPSIDE_DOWN = png(eight_bit(np.where(LAND, 1.0 - 0.95 * TONES, 1.0)))
#: The usual way up, with only the water filled in white.
WHITE_WATER = png(eight_bit(np.where(LAND, 0.05 + 0.8 * TONES, 1.0)))


def confirmed(result):
    picture = Image.open(io.BytesIO(base64.b64decode(
        result["land_mask_data_url"].split(",")[1]))).convert("L")
    return np.asarray(picture.resize((WIDTH, HEIGHT), Image.Resampling.NEAREST)) > 127


@pytest.mark.parametrize("data", [UPSIDE_DOWN, WHITE_WATER])
def test_the_white_is_water_and_the_review_says_so(data):
    result = iw.inspect(data, "heights.png")
    assert result["using_kind"] == "heightfield" and result["white_sea"] is True
    assert overlap(confirmed(result), LAND) > 0.99
    assert import_white_sea.NOTE in result["interpretation"]["warnings"]


@pytest.mark.parametrize("data", [UPSIDE_DOWN, WHITE_WATER])
def test_the_world_is_built_from_the_same_reading_and_mountains_stay_high(data):
    prepared = iw.prepare_generation(data, "heights.png", [{"op": "white_sea"}],
                                     kind="heightfield")
    tones = np.asarray(Image.open(io.BytesIO(prepared["data"])).convert("F").resize(
        (WIDTH, HEIGHT), Image.Resampling.BILINEAR))
    ranks = lambda values: np.argsort(np.argsort(values))
    assert np.corrcoef(ranks(tones[LAND]), ranks(METRES[LAND]))[0, 1] > 0.97
    assert tones[LAND].min() > tones[~LAND].max() - 1e-6 or \
        np.median(tones[LAND]) > np.median(tones[~LAND])


def test_a_black_sea_a_snowfield_and_the_authors_own_word_are_left_alone():
    black = iw.read_source(png(eight_bit(TONES)), "h.png")
    assert import_white_sea.with_white_sea(black, [], "", None) == []
    white = iw.read_source(UPSIDE_DOWN, "h.png")
    assert import_white_sea.with_white_sea(white, [], "", None) == [{"op": "white_sea"}]
    invert = [{"op": "invert"}]
    assert import_white_sea.with_white_sea(white, invert, "", None) == invert
    assert import_white_sea.with_white_sea(white, [], "", 0.4) == []
    assert import_white_sea.with_white_sea(white, [], "land-water", None) == []
    # White only on the summits, far from the edge, is snow.
    snow = np.where(TONES > 0.7, 1.0, 0.3 + 0.4 * TONES)
    assert import_white_sea.with_white_sea(
        iw.read_source(png(eight_bit(snow)), "h.png"), [], "", None) == []


@pytest.mark.parametrize("data", [UPSIDE_DOWN, WHITE_WATER])
def test_invert_takes_the_reading_back_when_the_white_is_land(data):
    steps = [{"op": "white_sea"}, {"op": "invert"}]
    result = iw.inspect(data, "heights.png", steps)
    assert not result.get("white_sea")
    assert overlap(confirmed(result), ~LAND) > 0.5
    prepared = iw.prepare_generation(data, "heights.png", steps, kind="heightfield")
    field = np.asarray(Image.open(io.BytesIO(prepared["data"])).convert("F"))
    original = np.asarray(Image.open(io.BytesIO(data)).convert("F"))
    assert np.corrcoef(field.ravel(), original.ravel())[0, 1] > 0.99

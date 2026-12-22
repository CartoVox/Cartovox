"""A map that cannot be read says so in words a map-maker can act on.

Before Delta V16 a file that was not a picture reached the author as the
decoder's own words -- "cannot identify image file <_io.BytesIO object at
0x112e15210>" -- and a picture cut short as "Truncated File Read".
"""

import io

import numpy as np
import pytest
from PIL import Image

from world import import_workshop as workshop


def _png(array):
    stream = io.BytesIO()
    Image.fromarray(array).save(stream, format="PNG")
    return stream.getvalue()


@pytest.mark.parametrize("name,data,expected", [
    ("garbage.png", b"\x89PNG\r\n\x1a\nnotreally", "ends early"),
    ("map.tif", b"II*\x00garbage", "not a picture CartoVox can read"),
    ("photo.heic", b"\x00\x00\x00\x18ftypheic", "Export the photo as a JPEG or PNG"),
    ("cut.png", _png(np.random.default_rng(1).integers(
        0, 255, (300, 600, 3), dtype=np.uint8))[:5000], "ends early"),
])
def test_unreadable_pictures_are_named_plainly(name, data, expected):
    with pytest.raises(ValueError) as caught:
        workshop.inspect(data, name)
    message = str(caught.value)
    assert expected in message
    assert "object at 0x" not in message and "BytesIO" not in message


def test_our_own_refusals_pass_through_unchanged():
    refusal = ValueError("That image has too many pixels to decode safely; resize it below 80 megapixels first")
    assert workshop.unreadable_image_message(refusal, ".png") == str(refusal)


def test_unknown_decoder_errors_get_advice_not_internals():
    message = workshop.unreadable_image_message(OSError("decoder jpeg2k not available"), ".jp2")
    assert message.startswith("Could not read that picture.")


@pytest.mark.parametrize("name,advice", [
    ("Realm 2026.map", "Export to JSON"),
    ("coast.wonderdraft_map", "Export and save the map as a PNG"),
    ("terrain.r16", "16-bit PNG"),
    ("borders.kml", "GeoJSON"),
    ("layers.kra", "Krita"),
])
def test_a_map_makers_own_project_file_says_which_export_to_use(name, advice):
    with pytest.raises(ValueError) as caught:
        workshop.inspect(b"1.99|not a picture|\x00\x01\x02 of any kind" * 40, name)
    assert advice in str(caught.value)

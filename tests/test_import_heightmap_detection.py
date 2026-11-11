"""A smooth greyscale heightmap is read as height, not as a land mask.

The detector counted tones that each hold more than 8% of the picture and
called anything with three or fewer a flat mask. A heightmap from Gaea or
World Machine spreads its pixels evenly over the whole range, so no tone
holds 8% and it had *zero* such tones: every smooth heightmap was read as
"Nearly greyscale but only 0 tones carry the image", a land and water mask,
and its heights were thrown away.
"""

import io

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from world import import_workshop as workshop


def _png(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _smooth_field(width=512, height=256):
    y, x = np.mgrid[0:height, 0:width] / np.array([height, width])[:, None, None]
    field = (np.sin(x * 9.0) * np.cos(y * 7.0) + np.sin(x * 23.0 + y * 5.0) * 0.4)
    return (field - field.min()) / (field.max() - field.min())


def test_a_sixteen_bit_heightmap_reads_as_height():
    field = _smooth_field()
    data = _png(Image.fromarray((field * 65535).astype(np.uint16)))
    detected = workshop.detect_kind(workshop.read_source(data, "terrain.png"))
    assert detected["kind"] == "heightfield", detected


def test_an_eight_bit_heightmap_reads_as_height():
    field = _smooth_field()
    data = _png(Image.fromarray((field * 255).astype(np.uint8)))
    detected = workshop.detect_kind(workshop.read_source(data, "terrain.png"))
    assert detected["kind"] == "heightfield", detected


def test_an_antialiased_black_and_white_mask_is_still_a_mask():
    image = Image.new("L", (512, 256), 0)
    ImageDraw.Draw(image).ellipse((120, 50, 380, 210), fill=255)
    image = image.filter(ImageFilter.GaussianBlur(1.2))
    detected = workshop.detect_kind(workshop.read_source(_png(image), "mask.png"))
    assert detected["kind"] == "land-water", detected

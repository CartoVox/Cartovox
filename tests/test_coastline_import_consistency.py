"""The preview, trace and generation foundation must share one coastline."""
import base64
import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from tests.map_fixtures import polar_world_sheet
from world import import_workshop as iw
from world.outline_detection import detect_outline


def png(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def decode(url):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(url.split(",")[1]))).convert("L")) >= 128


@pytest.mark.parametrize("sea,land", [((170, 210, 230), (210, 180, 100)),
                                     ("white", "black"), ("black", "white"),
                                     ((225, 205, 170), (120, 85, 50))])
def test_import_draw_and_prepared_foundation_agree_on_simple_maps(sea, land):
    image = Image.new("RGB", (1024, 512), sea)
    ImageDraw.Draw(image).ellipse((300, 140, 620, 400), fill=land)
    raw = png(image)
    imported = iw.inspect(raw, "coast.png")
    drawn = detect_outline(raw, {"min_area": 1})
    trace = decode(imported["land_mask_data_url"])
    assert trace.shape == (512, 1024)
    assert np.array_equal(trace, decode(drawn["mask_data_url"]))
    assert trace[260, 450] and not trace[50, 50]
    prepared = iw.prepare_generation(raw, "coast.png")
    pixels = np.asarray(Image.open(io.BytesIO(prepared["data"])))
    assert np.array_equal(pixels[..., 0] == 255, trace)


def test_a_polar_world_sheet_imports_the_sea_it_was_drawn_with():
    # An exported world comes back with ice on its top and bottom rows. Reading
    # that ice as the sea leaves the ocean as one continent-sized landmass, so
    # the import review reports almost a whole planet of land.
    raw = png(Image.fromarray(polar_world_sheet()))
    imported = iw.inspect(raw, "world-sheet.png")
    trace = decode(imported["land_mask_data_url"])
    assert np.array_equal(trace, decode(detect_outline(raw, {"min_area": 1})["mask_data_url"]))
    assert trace[265, 350] and trace[250, 810]
    assert not trace[100, 512] and not trace[430, 512]
    assert 0.15 < imported["before"]["land_share"] < 0.30
    # The share of the planet the review reports is placement's to set exactly;
    # this only holds it away from the whole-planet reading the bug produced.
    assert imported["placement"]["imported_land_fraction"] < 0.5


def test_trace_uses_working_resolution_and_preserves_small_islands():
    image = Image.new("L", (2048, 1024))
    pen = ImageDraw.Draw(image)
    pen.ellipse((300, 140, 620, 400), fill=255)
    pen.rectangle((1400, 500, 1402, 502), fill=255)
    result = iw.inspect(png(image), "mask.png", kind="land-water")
    trace = decode(result["land_mask_data_url"])
    assert trace.shape == (1024, 2048)
    assert trace[501, 1401] and not trace[501, 1399]
    assert result["_land"].shape == (240, 480)


def test_explicit_mask_and_inversion_keep_the_authors_polarity():
    image = Image.new("L", (128, 64), 255)
    ImageDraw.Draw(image).rectangle((50, 20, 70, 40), fill=0)
    raw = png(image)
    direct = decode(iw.inspect(raw, "mask.png", kind="land-water")["land_mask_data_url"])
    inverted = decode(iw.inspect(raw, "mask.png", kind="land-water", operations=[{"op": "invert"}])["land_mask_data_url"])
    assert direct[0, 0] and not direct[30, 60]
    assert np.array_equal(inverted, ~direct)


def test_generation_upload_retains_auto_polarity_after_the_preview_is_confirmed(tmp_path):
    from studio_routes.jobs import _terrain_upload
    image = Image.new("RGB", (256, 128), "white")
    ImageDraw.Draw(image).ellipse((70, 30, 160, 100), fill="black")
    raw = png(image)
    inspected = iw.inspect(raw, "dark-continent.png")
    upload = {
        "name": "dark-continent.png",
        "data_url": "data:image/png;base64," + base64.b64encode(raw).decode(),
        "interpretation": {"kind": inspected["using_kind"], "requested_kind": "auto",
                           "confirmed": True, "sea_level": 0.5, "operations": []},
    }
    prepared = _terrain_upload(upload, str(tmp_path))
    pixels = np.asarray(Image.open(io.BytesIO(prepared["bytes"])))
    assert np.array_equal(pixels[..., 0] == 255, decode(inspected["land_mask_data_url"]))

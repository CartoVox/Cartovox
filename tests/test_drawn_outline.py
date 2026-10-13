"""Photographed hand-drawn maps: the sheet, the lighting and the drawn coast.

Scored by IoU against the coastline the fixtures were drawn from
(tests/handdrawn_fixtures.py), never by eye.
"""

import base64
import io

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from tests.handdrawn_fixtures import ink_cream_photo, iou, pencil_notebook_photo
from tests.test_import_mosaic import relief_map
from world import drawn_outline
from world import import_workshop as iw
from world import outline_detection as detector
from world.map_text import sheet_point


def encoded(array):
    stream = io.BytesIO()
    Image.fromarray(np.asarray(array, np.uint8)).save(stream, format="PNG")
    return stream.getvalue()


def decode(url, mode="L"):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(url.split(",")[1]))).convert(mode))


@pytest.fixture(scope="module")
def pencil():
    return pencil_notebook_photo()


@pytest.fixture(scope="module")
def ink():
    return ink_cream_photo()


def test_pencil_on_ruled_punched_paper_reads_its_countries_and_islands(pencil):
    photo = pencil["photo"]
    result = detector.detect_outline(encoded(photo), {"min_area": 1, "width": photo.shape[1],
                                                      "height": photo.shape[0]})
    land = decode(result["mask_data_url"]) > 127
    assert result["method"] == "drawn-outline"
    assert iou(land, pencil["land"]) >= 0.9
    # The table, the holes and the paper beyond the coasts are not land.
    assert not land[~pencil["sheet"]].any()
    assert result["land_regions"] == 4          # continent and three islands
    assert result["lakes"] >= 1                 # the empty loop inside the continent
    assert any("drawn outline map" in note for note in result["warnings"])


def test_ink_on_cream_with_glare_red_borders_and_land_off_the_sheet(ink):
    photo = ink["photo"]
    land, details = detector.segment_land(photo, None, {"min_area": 1, "regions": True})
    assert details["method"] == "drawn-outline"
    assert details["sheet"]["found"]
    assert iou(land, ink["land"]) >= 0.85
    # The old reading took the whole sheet for land and only the cloth for sea.
    assert land[ink["sheet"]].mean() < 0.5
    regions = details["_regions"]
    assert regions.shape == land.shape
    assert not regions[~ink["sheet"]].any()
    # Every region is one class, so a click can swap it whole.
    for region in np.unique(regions[regions > 0]):
        share = land[regions == region].mean()
        assert share < 0.02 or share > 0.98


@pytest.mark.parametrize("make", [pencil_notebook_photo, ink_cream_photo])
def test_the_import_squares_the_sheet_up_and_reads_it_as_drawn(make):
    fixture = make()
    review = iw.inspect(fixture["jpeg"], "photo.jpg", complete_world=False)
    assert review["detected"]["reading"] == "drawn-outline"
    assert review["reading_label"] == "Read as a drawn outline map"
    frame = review["source"]["frame"]
    assert frame["kind"] == "sheet" and frame["applied"]
    assert any(row["what"] == "Sheet" for row in review["report"]["transformed"])
    land = decode(review["land_mask_data_url"]) > 127
    # Back onto the photograph through the recorded homography.
    height, width = fixture["photo"].shape[:2]
    to_mask = np.diag([land.shape[1], land.shape[0], 1.0]) @ np.asarray(frame["homography"])
    back = cv2.warpPerspective(land.astype(np.uint8), np.linalg.inv(to_mask), (width, height),
                               flags=cv2.INTER_NEAREST).astype(bool)
    assert iou(back, fixture["land"]) >= 0.9
    regions = decode(review["regions_data_url"], "RGB").astype(np.int64)
    ids = regions[..., 0] | (regions[..., 1] << 8) | (regions[..., 2] << 16)
    assert ids.shape == land.shape and ids.max() >= 4
    # A name read on the photograph lands where it was written on the sheet:
    # the sheet's middle is the middle, and near a corner is near that corner.
    corners = np.asarray(frame["corners"])
    shape, working = review["source"]["shape"], review["source"]["working_shape"]
    for weight, expected in ((0.0, 0.5), (0.9, 0.05)):
        point = corners.mean(axis=0) * (1 - weight) + corners[0] * weight
        x, y = sheet_point(point[0] / shape[1], point[1] / shape[0], frame, shape, working)
        assert abs(x - expected) < 0.03 and abs(y - expected) < 0.03


def test_a_scanned_sheet_without_a_backdrop_is_still_read_as_drawn(pencil):
    prepared = drawn_outline.prepare_photo(pencil["photo"])
    truth = cv2.warpPerspective(pencil["land"].astype(np.uint8), prepared["matrix"],
                                prepared["size"], flags=cv2.INTER_NEAREST).astype(bool)
    assert drawn_outline.find_sheet(prepared["rgb"]) is None
    land, details = detector.segment_land(prepared["rgb"], None, {"min_area": 1})
    assert details["method"] == "drawn-outline"
    assert iou(land, truth) >= 0.9


def test_sea_names_and_ruled_lines_do_not_become_land(pencil):
    prepared = drawn_outline.prepare_photo(pencil["photo"])
    land, regions, info = drawn_outline.read_outline_map(prepared["rgb"], prepared["excluded"])
    assert info["ruled_lines"] >= 20
    assert info["sea_regions"] >= 1
    # Most of the sheet is ruled paper sea, whatever is written on it.
    assert land[~prepared["excluded"]].mean() < 0.35


def test_a_marked_region_overrides_the_reading(ink):
    prepared = drawn_outline.prepare_photo(ink["photo"])
    land, regions, _ = drawn_outline.read_outline_map(prepared["rgb"], prepared["excluded"])
    ys, xs = np.nonzero(land)
    x, y = int(xs[len(xs) // 2]), int(ys[len(ys) // 2])
    marked, _, _ = drawn_outline.read_outline_map(prepared["rgb"], prepared["excluded"],
                                                  [(x, y, "water")])
    region = regions == regions[y, x]
    assert land[region].all() and not marked[region].any()


def _flat_pictures():
    mask = np.zeros((256, 512), np.uint8)
    cv2.ellipse(mask, (250, 130), (120, 80), 0, 0, 360, 255, -1)
    yield np.dstack([mask] * 3)                                     # a traced land mask
    painted = Image.new("RGB", (512, 256), (52, 104, 176))
    ImageDraw.Draw(painted).ellipse((60, 40, 440, 220), fill=(150, 186, 88))
    yield np.asarray(painted)                                       # a painted colour map
    square = Image.new("RGB", (512, 256), (40, 60, 90))
    ImageDraw.Draw(square).rectangle((100, 50, 400, 210), fill=(222, 206, 170))
    yield np.asarray(square)                                        # a parchment block on flat sea
    line = Image.new("RGB", (512, 256), "white")
    ImageDraw.Draw(line).ellipse((120, 40, 400, 220), outline="black", width=3)
    yield np.asarray(line)                                          # a clean digital line drawing


def _textured_heightmap():
    """A greyscale continent with grain (tests/e2e/test_import_outcomes_flow.py)."""
    from PIL import ImageFilter
    rows = np.linspace(-1.0, 1.0, 180)[:, None]
    cols = np.linspace(-1.0, 1.0, 360)[None, :]
    shape = np.exp(-((cols + 0.3) ** 2 + rows ** 2) / 0.12)
    grain = np.asarray(Image.fromarray(
        (np.random.default_rng(3).normal(0.0, 1.0, (180, 360)) * 40 + 128)
        .clip(0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(3)), dtype=float)
    grain = (grain - grain.mean()) / grain.std()
    tone = np.rint(np.clip(0.3 + 0.6 * shape + 0.05 * grain, 0.0, 1.0) * 255).astype(np.uint8)
    return np.dstack([tone] * 3)


def test_a_greyscale_heightmap_is_never_a_drawn_outline_map():
    heights = _textured_heightmap()
    assert not drawn_outline.drawn_evidence(heights)["drawn"]
    stream = io.BytesIO()
    Image.fromarray(heights[..., 0], "L").save(stream, format="PNG")
    detected = iw.detect_kind(iw.read_source(stream.getvalue(), "heights.png"))
    assert detected["kind"] == "heightfield" and "reading" not in detected


@pytest.mark.parametrize("picture", list(_flat_pictures()))
def test_digital_pictures_are_not_mistaken_for_photographed_sheets(picture):
    assert drawn_outline.find_sheet(picture) is None
    assert drawn_outline.prepare_photo(picture) is None
    assert not drawn_outline.drawn_evidence(picture)["drawn"]


def test_cropped_relief_highlands_are_not_rectified_as_paper():
    rgb, _ = relief_map(1200, 800, seed=11)
    cropped = rgb[:400, :600].copy()
    before = cropped.copy()
    # This crop has a bright, nearly rectangular highland: geometry alone
    # accepts it. Surrounding sea and terrain distinguish it from a table.
    candidate = drawn_outline.find_sheet(cropped)
    assert candidate is not None and candidate["rectify"]
    assert drawn_outline.prepare_photo(cropped) is None
    np.testing.assert_array_equal(cropped, before)
    source = iw.read_source(encoded(cropped), "cropped-relief.png")
    assert source["frame"] is None
    assert source["shape"] == source["working_shape"] == [400, 600]
    np.testing.assert_array_equal(np.rint(source["rgb"] * 255).astype(np.uint8), cropped)
    review = iw.inspect(encoded(cropped), "cropped-relief.png", complete_world=False)
    assert review["source"]["frame"] is None
    assert not any(row["what"] == "Sheet" for row in review["report"]["transformed"])
    # Auto and the explicitly chosen drawn reading both keep the whole map.
    # Disabling sheet discovery should make no difference to their masks.
    for mode in ("auto", "drawn-outline", "colour"):
        land, details = detector.segment_land(cropped, None, {"mode": mode})
        unframed, _ = detector.segment_land(cropped, None, {"mode": mode, "sheet": False})
        assert "sheet" not in details
        np.testing.assert_array_equal(land, unframed)


@pytest.mark.parametrize("name", ["pencil", "ink"])
def test_skewed_shadowed_paper_still_rectifies_with_its_holes(name, request):
    fixture = request.getfixturevalue(name)
    photo = fixture["photo"]
    prepared = drawn_outline.prepare_photo(photo)
    assert prepared is not None
    assert iou(prepared["sheet_mask"], fixture["sheet"]) > 0.95
    assert prepared["rgb"].shape[:2] != photo.shape[:2]
    if name == "pencil":
        assert prepared["holes"] == 3
        assert prepared["excluded"].any()


def test_a_ruled_frame_around_the_map_is_not_a_coast():
    rng = np.random.default_rng(3)
    image = Image.new("RGB", (900, 640), (238, 230, 208))
    pen = ImageDraw.Draw(image)
    pen.rectangle((20, 20, 879, 619), outline=(40, 38, 36), width=3)       # the frame
    pen.ellipse((250, 160, 620, 470), outline=(40, 38, 36), width=3)       # the island
    for x in range(330, 540, 30):                                           # its name
        pen.line((x, 310, x + 12, 296), fill=(40, 38, 36), width=2)
        pen.line((x + 12, 296, x + 24, 310), fill=(40, 38, 36), width=2)
    pixels = np.asarray(image).astype(np.float32)
    shade = np.linspace(0.85, 1.05, pixels.shape[1])[None, :, None]
    pixels = np.clip(pixels * shade + rng.normal(0, 2, pixels.shape), 0, 255).astype(np.uint8)
    land, details = detector.segment_land(pixels, None, {"min_area": 1})
    truth = np.zeros(land.shape, np.uint8)
    cv2.ellipse(truth, (435, 315), (185, 155), 0, 0, 360, 1, -1)
    assert details["method"] == "drawn-outline"
    assert iou(land, truth.astype(bool)) >= 0.9

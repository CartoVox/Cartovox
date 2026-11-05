"""Coastline accuracy, topology and input bounds on independently made maps."""

import base64
import io

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from studio_routes.actions import dispatch_action_route
from tests.map_fixtures import polar_world_sheet
from world import outline_detection as detector


def encoded(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def mask_of(result):
    data = base64.b64decode(result["mask_data_url"].split(",")[1])
    return np.asarray(Image.open(io.BytesIO(data))) > 127


def geography():
    mask = np.zeros((512, 1024), np.uint8)
    cv2.ellipse(mask, (350, 250), (160, 135), 20, 0, 360, 1, -1)
    cv2.ellipse(mask, (480, 350), (60, 75), -25, 0, 360, 1, -1)
    cv2.circle(mask, (370, 250), 24, 0, -1)
    for x, y, radius in [(680, 180, 30), (760, 350, 12), (760, 100, 3), (890, 420, 1)]:
        cv2.circle(mask, (x, y), radius, 1, -1)
    return mask.astype(bool)


@pytest.mark.parametrize("mode", ["light-land", "dark-land", "alpha"])
def test_explicit_masks_preserve_every_island_lake_and_one_pixel_channel(mode):
    expected = geography()
    expected[210:290, 440] = False
    if mode == "alpha":
        pixels = np.full((*expected.shape, 4), 210, np.uint8)
        pixels[..., 3] = expected * 255
    else:
        pixels = (expected if mode == "light-land" else ~expected).astype(np.uint8) * 255
    result = detector.detect_outline(encoded(Image.fromarray(pixels)), {"mode": mode, "min_area": 1})
    assert np.array_equal(mask_of(result), expected)
    assert result["land_regions"] >= 5
    assert result["lakes"] >= 1


@pytest.mark.parametrize("dark_land", [True, False])
def test_auto_understands_solid_masks_in_both_polarities(dark_land):
    expected = geography()
    image = Image.fromarray((~expected if dark_land else expected).astype(np.uint8) * 255)
    result = detector.detect_outline(encoded(image), {"min_area": 1})
    assert np.array_equal(mask_of(result), expected)


@pytest.mark.parametrize("sea,land", [((60, 105, 155), (162, 177, 72)),
                                     ((127, 153, 148), (193, 136, 101)),
                                     ((144, 161, 199), (222, 206, 187))])
def test_colour_maps_keep_coasts_and_coloured_islets_with_ocean_texture(sea, land):
    expected = geography()
    pixels = np.zeros((*expected.shape, 3), np.uint8)
    pixels[:] = sea
    rng = np.random.default_rng(52)
    # Value-only waves and coastal shading must not turn into islands.
    modulation = rng.normal(1, 0.055, expected.shape)
    pixels = np.clip(pixels.astype(float) * modulation[..., None], 0, 255).astype(np.uint8)
    pixels[expected] = land
    result = detector.detect_outline(encoded(Image.fromarray(pixels)), {"min_area": 1, "cleanup": False})
    actual = mask_of(result)
    iou = np.count_nonzero(actual & expected) / np.count_nonzero(actual | expected)
    assert iou > 0.98
    for x, y in [(680, 180), (760, 350), (760, 100), (890, 420)]:
        assert actual[y, x], "small coloured islands must survive"


def test_line_drawing_closes_continents_and_keeps_separate_islands():
    image = Image.new("RGB", (1024, 512), "white")
    pen = ImageDraw.Draw(image)
    pen.ellipse((220, 100, 520, 390), outline="black", width=3)
    pen.ellipse((650, 200, 680, 230), outline="black", width=2)
    pen.line((10, 450, 200, 450), fill="black", width=2)
    result = detector.detect_outline(encoded(image), {"mode": "auto", "min_area": 1})
    mask = mask_of(result)
    assert result["method"] == "line-art"
    assert mask[240, 350] and mask[215, 665]
    assert not mask[450, 100] and not mask[20, 20]
    assert result["land_regions"] == 2


def test_marks_correct_an_ambiguous_political_fill_and_respect_its_ink_border():
    image = Image.new("RGB", (1024, 512), (80, 130, 160))
    pen = ImageDraw.Draw(image)
    pen.rectangle((300, 160, 500, 340), fill=(80, 130, 160), outline="black", width=5)
    result = detector.detect_outline(encoded(image), {
        "mode": "colour", "samples": [{"x": 0.39, "y": 0.49, "kind": "land"}], "min_area": 1})
    mask = mask_of(result)
    assert mask[250, 400] and not mask[250, 100]


def test_more_than_64_islands_are_not_lost_to_the_manual_outline_limit():
    image = Image.new("L", (1024, 512))
    pen = ImageDraw.Draw(image)
    for y in range(30, 490, 40):
        for x in range(30, 990, 40):
            pen.ellipse((x, y, x + 6, y + 6), fill=255)
    result = detector.detect_outline(encoded(image), {"mode": "light-land", "min_area": 1})
    assert result["land_regions"] == 12 * 24


def test_one_pixel_island_survives_resolution_reduction():
    mask = np.zeros((1024, 2048), np.uint8)
    mask[400, 400] = 255
    result = detector.detect_outline(encoded(Image.fromarray(mask)), {"mode": "light-land", "min_area": 1})
    assert mask_of(result)[200, 200]
    assert result["preserved_features"] == 1


def test_cleanup_removes_page_frame_ocean_labels_and_scale_but_keeps_islands():
    image = Image.new("RGB", (1024, 512), (237, 224, 188))
    pen = ImageDraw.Draw(image)
    pen.rectangle((12, 12, 1011, 490), fill=(127, 153, 148))
    pen.ellipse((240, 90, 600, 430), fill=(193, 136, 101))
    pen.ellipse((780, 220, 792, 232), fill=(193, 136, 101))
    pen.text((750, 110), "OCEAN", fill="black", font_size=30)
    pen.rectangle((840, 480, 995, 489), fill="white")
    result = detector.detect_outline(encoded(image))
    mask = mask_of(result)
    assert result["land_regions"] == 2
    assert mask[260, 410] and mask[226, 786]
    assert not mask[0, 0] and not mask[483, 940]
    assert not mask[100:150, 740:900].any()


def test_water_mark_keeps_a_small_lake_when_cleanup_is_enabled():
    image = Image.new("RGB", (1024, 512), (60, 105, 155))
    pen = ImageDraw.Draw(image)
    pen.ellipse((200, 50, 700, 450), fill=(190, 160, 90))
    pen.ellipse((397, 247, 403, 253), fill=(60, 105, 155))
    result = detector.detect_outline(encoded(image), {"samples": [
        {"x": 400 / 1024, "y": 250 / 512, "kind": "water"}]})
    assert not mask_of(result)[250, 400]


def test_exif_orientation_matches_reference_display():
    image = Image.new("RGB", (32, 64), "black")
    ImageDraw.Draw(image).rectangle((2, 2, 14, 20), fill="white")
    exif = Image.Exif()
    exif[274] = 6
    stream = io.BytesIO()
    image.save(stream, format="JPEG", exif=exif)
    result = detector.detect_outline(stream.getvalue(), {"mode": "light-land"})
    assert result["source_size"] == [64, 32]
    assert result["working_size"] == [64, 32]
    mask = mask_of(result)
    assert mask[150, 850] and not mask[150, 150]


@pytest.mark.parametrize("options", [{"sensitivity": float("nan")}, {"width": 4097},
                                     {"min_area": -1}, {"samples": [{"x": 2, "y": 0, "kind": "water"}]},
                                     {"mode": "imaginary"}])
def test_invalid_options_are_rejected(options):
    with pytest.raises(ValueError):
        detector.detect_outline(encoded(Image.new("RGB", (64, 32))), options)


def test_api_rejects_bad_upload_and_returns_a_local_preview():
    for data in ["file:///tmp/map.png", "data:image/png;base64,not-base64!", "data:image/png;base64,"]:
        response = dispatch_action_route("/api/world-canvas/detect-outline", body={"data_url": data}, context={})
        assert response.status == 400
    image = Image.fromarray(geography().astype(np.uint8) * 255)
    response = dispatch_action_route("/api/world-canvas/detect-outline", body={
        "data_url": "data:image/png;base64," + base64.b64encode(encoded(image)).decode(),
        "options": {"mode": "light-land"}}, context={})
    assert response.status == 200
    assert response.body["mask_data_url"].startswith("data:image/png;base64,")


def test_api_explains_missing_coastline_dependency(monkeypatch):
    import builtins

    original_import = builtins.__import__

    def without_opencv(name, *args, **kwargs):
        if name == "world.outline_detection":
            raise ModuleNotFoundError("No module named 'cv2'", name="cv2")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_opencv)
    response = dispatch_action_route("/api/world-canvas/detect-outline", body={}, context={})
    assert response.status == 503
    assert "OpenCV" in response.body["error"]
    assert "requirements.txt" in response.body["error"]


def test_marking_a_line_art_lake_preserves_the_outside_ocean():
    image = Image.new("RGB", (1024, 512), "white")
    pen = ImageDraw.Draw(image)
    pen.ellipse((250, 90, 650, 430), outline="black", width=3)
    pen.ellipse((400, 180, 500, 280), outline="black", width=3)
    result = detector.detect_outline(encoded(image), {"mode": "line-art", "samples": [
        {"x": 450 / 1024, "y": 230 / 512, "kind": "water"}]})
    mask = mask_of(result)
    assert not mask[50, 50] and not mask[230, 450]
    assert mask[150, 450]
    assert 0.15 < result["land_share"] < 0.25


def test_solid_dark_continent_with_a_lake_is_not_mistaken_for_ink():
    image = Image.new("RGB", (1024, 512), "white")
    pen = ImageDraw.Draw(image)
    pen.ellipse((300, 140, 620, 400), fill="black")
    pen.ellipse((400, 210, 520, 310), fill="white")
    result = detector.detect_outline(encoded(image))
    assert result["method"] == "dark-land"
    mask = mask_of(result)
    assert mask[175, 450] and not mask[260, 450] and not mask[50, 50]


def test_whole_world_sheet_reads_its_ocean_through_the_polar_ice():
    # Perimeter prominence cannot name the sea on a sheet whose top and bottom
    # rows are ice: the ocean fills the middle of the picture and the ice looks
    # like the margin. The coast belongs to the body of water, wherever it sits.
    result = detector.detect_outline(encoded(Image.fromarray(polar_world_sheet())), {"min_area": 1})
    mask = mask_of(result)
    assert result["method"] == "colour"
    assert mask[265, 350] and mask[250, 810] and mask[238, 68]
    assert not mask[100, 512] and not mask[430, 512]
    assert 0.15 < result["land_share"] < 0.30


def test_a_landlocked_map_is_not_read_inside_out():
    # Nothing blue reaches the edge of a kingdom map. Taking the colour that
    # does to be the sea leaves the page as ocean and the lake as the only
    # land; the blue the map actually carries is the better evidence.
    image = Image.new("RGB", (1024, 512), (222, 206, 170))
    pen = ImageDraw.Draw(image)
    pen.ellipse((430, 210, 590, 310), fill=(66, 118, 180))
    pen.line([(140, 40), (200, 180), (120, 320), (180, 470)], fill=(66, 118, 180), width=5)
    result = detector.detect_outline(encoded(image), {"min_area": 1})
    mask = mask_of(result)
    assert mask[100, 100] and mask[430, 800]
    assert not mask[260, 510]
    assert result["land_share"] > 0.9
    assert any("reaches the edge" in warning for warning in result["warnings"])


def test_land_painted_close_to_the_sea_colour_keeps_its_coast():
    # A blue-green island in a blue sea is a colour of its own, not a deeper
    # part of the water. The hue family has to be learned from the water the
    # map paints at its edge; learned from every blue the sea touches, it
    # widens until it swallows the island it was meant to draw.
    image = Image.new("RGB", (1024, 512), (40, 110, 150))
    ImageDraw.Draw(image).ellipse((230, 100, 790, 410), fill=(70, 140, 150))
    result = detector.detect_outline(encoded(image), {"min_area": 1})
    mask = mask_of(result)
    assert mask[255, 510] and not mask[60, 60] and not mask[450, 900]
    assert 0.2 < result["land_share"] < 0.35
    # Raising the water tolerance is how an author folds such shallows in.
    wide = detector.detect_outline(encoded(image), {"min_area": 1, "sensitivity": 90})
    assert not mask_of(wide)[255, 510]


def test_a_pale_province_drawn_out_to_the_coast_is_not_swallowed_by_the_sea():
    # A tinted country shares the sea's hue and touches it, so nothing about
    # where it sits separates them — only how washed out it is beside the water
    # the map actually paints. Its lake stays water, so the limit is a limit
    # and not a rule against pale water.
    image = Image.new("RGB", (1024, 512), (46, 92, 160))
    pen = ImageDraw.Draw(image)
    pen.ellipse((140, 60, 890, 450), fill=(232, 216, 176))
    pen.polygon([(170, 260), (490, 150), (540, 340), (230, 410)], fill=(168, 198, 232))
    pen.ellipse((640, 180, 720, 250), fill=(46, 92, 160))
    mask = mask_of(detector.detect_outline(encoded(image), {"min_area": 1}))
    assert mask[270, 350] and mask[256, 700]
    assert not mask[256, 40] and not mask[215, 680]


def test_a_sea_coloured_margin_outranks_an_inland_blue_mark():
    # A slate-green margin is water even when the only blue on the sheet is a
    # compass rose inland. Only a page that could not be water gives way.
    image = Image.new("RGB", (1024, 512), (127, 153, 148))
    pen = ImageDraw.Draw(image)
    pen.ellipse((170, 90, 850, 430), fill=(214, 198, 160))
    pen.ellipse((700, 130, 790, 220), fill=(70, 110, 190))
    mask = mask_of(detector.detect_outline(encoded(image), {"min_area": 1}))
    assert not mask[250, 40] and mask[250, 450] and mask[175, 745]


def test_sepia_land_and_water_are_distinguished_by_more_than_hue():
    image = Image.new("RGB", (1024, 512), (225, 205, 170))
    ImageDraw.Draw(image).ellipse((300, 140, 620, 400), fill=(120, 85, 50))
    mask = mask_of(detector.detect_outline(encoded(image)))
    assert mask[260, 450] and not mask[50, 50]


def test_reference_detection_keeps_portrait_aspect_and_rejects_unbounded_output():
    raw = encoded(Image.new("RGB", (80, 120), "white"))
    result = detector.detect_outline(raw, {"width": 80, "height": 120})
    assert mask_of(result).shape == (120, 80)
    with pytest.raises(ValueError, match="million pixels"):
        detector.detect_outline(raw, {"width": 4096, "height": 4096})


def polar_sheet(frame=None):
    """White land on a slate sea with a polar landmass along the top edge.

    The polar coast wanders, as a drawn one does; a ruler or a page strip
    lying along the same edge would be straight.
    """
    width, height = 1024, 512
    image = Image.new("RGB", (width, height), (134, 162, 182))
    pen = ImageDraw.Draw(image)
    shore = [(x, int(36 + 18 * np.sin(x / 47) + 9 * np.sin(x / 13))) for x in range(0, width + 1, 4)]
    pen.polygon([(0, 0), *shore, (width, 0)], fill="white")
    pen.ellipse((300, 180, 640, 400), fill="white")
    truth = np.asarray(image).min(axis=2) > 200
    if frame is None:
        return image, truth
    framed = Image.new("RGB", (width + 2 * frame, height + 2 * frame), (90, 85, 105))
    framed.paste(image, (frame, frame))
    return framed, truth


@pytest.mark.parametrize("pole", ["north", "south"])
def test_polar_land_along_the_top_or_bottom_edge_is_kept(pole):
    # White polar land running off a whole-world sheet is as long and thin as
    # a neutral ruler beside the page edge, but its coast wanders.
    image, truth = polar_sheet()
    if pole == "south":
        image, truth = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM), truth[::-1]
    mask = mask_of(detector.detect_outline(encoded(image), {"min_area": 1}))
    assert (mask & truth).sum() / (mask | truth).sum() > 0.97
    assert mask[0 if pole == "north" else -1].mean() > 0.99
    # A straight neutral strip along the same edge is still a page strip.
    strip = np.where(truth[..., None], (134, 162, 182), np.asarray(image)).astype(np.uint8)
    strip[:10] = strip[-10:] = 255
    ruled = mask_of(detector.detect_outline(encoded(Image.fromarray(strip)), {"min_area": 1}))
    assert not ruled[:10].any() and not ruled[-10:].any()


def test_a_uniform_grey_frame_is_cut_away_and_the_polar_land_inside_kept():
    from world import import_workshop as iw

    image, truth = polar_sheet(frame=28)
    pixels = np.asarray(image)
    assert detector.map_content_bounds(pixels) == (28, 28, 1052, 540)
    assert detector.map_content_bounds(pixels[28:540, 28:1052]) is None
    land, _ = detector.segment_land(pixels)
    assert not land[:28].any() and not land[-28:].any()
    assert not land[:, :28].any() and not land[:, -28:].any()
    inner = land[28:540, 28:1052]
    assert (inner & truth).sum() / (inner | truth).sum() > 0.97
    source = iw.read_source(encoded(image), "framed.png")
    assert source["frame"] == {"bounds": [28, 28, 1052, 540], "applied": True}

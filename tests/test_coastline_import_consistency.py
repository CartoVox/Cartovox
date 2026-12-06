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
    preview = Image.open(io.BytesIO(base64.b64decode(result["preview_data_url"].split(",")[1])))
    assert preview.size == image.size
    np.testing.assert_array_equal(np.asarray(preview) != 0, trace)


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


@pytest.mark.parametrize("kind,land_tone,sea_tone", [
    ("heightfield", 224, 125), ("heightfield", 130, 31), ("land-water", 255, 0),
])
@pytest.mark.parametrize("placed", [False, True])
def test_image_coast_keeps_the_reviewed_cell_centres(tmp_path, kind, land_tone, sea_tone, placed):
    from dataclasses import replace
    from world.config import CONFIG
    from world.sphere import Grid
    from world.terrain_import import import_heightfield

    mask = np.zeros((88, 156), dtype=bool)
    mask[18:64, 29:103] = True
    mask[18:37, 55:60] = False  # a narrow inlet still open to sea
    mask[44:53, 121:128] = True  # a separate island
    pixels = np.where(mask, land_tone, sea_tone).astype(np.uint8)
    if kind == "land-water":
        pixels = np.where(mask[..., None], [255, 255, 255], [24, 72, 156]).astype(np.uint8)
    prepared = iw.prepare_generation(png(Image.fromarray(pixels)), "drawing.png", kind=kind, sea_level=0.5,
                                  complete_world=placed, coverage_fraction=0.23, ocean_margin=1.0,
                                  centre_latitude=24, crop_frame=False)
    source = tmp_path / "prepared.png"
    source.write_bytes(prepared["data"])
    world_mask = Image.fromarray(mask)
    if placed:
        record = prepared["report"]["world_completion"]
        top, left, bottom, right = record["placed_bounds_pixels"]
        patch = world_mask.resize((right - left, bottom - top), Image.Resampling.NEAREST)
        world_mask = Image.new("1", tuple(reversed(record["canvas_shape"])))
        world_mask.paste(patch, (left, top))
        with Image.open(source) as saved:
            np.testing.assert_array_equal(np.asarray(saved.convert("L")) > 127, np.asarray(world_mask))
    cfg = replace(CONFIG, width=120, height=60, out_dir=str(tmp_path / "world"),
                  terrain_heightmap_path=str(source), terrain_image_mode=prepared["terrain_image_mode"],
                  terrain_sea_level_auto=False, terrain_sea_level_fraction=0.5,
                  terrain_complete_world=placed, terrain_completion_fill="ocean")
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    expected = np.asarray(world_mask.resize((grid.w, grid.h), Image.Resampling.NEAREST))
    imported = import_heightfield(cfg, grid, reference_elevation=np.where(expected, 400.0, -500.0))
    np.testing.assert_array_equal(imported.land, expected)
    np.testing.assert_array_equal(imported.elevation > 0.0, expected)


def test_bounding_a_large_sheet_keeps_source_pixels_for_coast_review(monkeypatch):
    monkeypatch.setattr(iw, "MAX_WORKING_WIDTH", 80)
    monkeypatch.setattr(iw, "MAX_WORKING_HEIGHT", 40)
    mask = np.zeros((80, 160), dtype=bool)
    mask[13:52, 37:101] = True
    pixels = np.where(mask, 224, 125).astype(np.uint8)
    data = png(Image.fromarray(pixels))
    source = iw.read_source(data, "low-shore.png", crop_frame=False)
    expected = np.asarray(Image.fromarray(mask).resize((80, 40), Image.Resampling.NEAREST))
    np.testing.assert_array_equal(source["field"] > 0.5, expected)
    # A height guide supplies relief inside the main map's coast and keeps
    # its filtered tones between the two original levels.
    guide = iw.read_source(data, "guide.png", crop_frame=False, categorical=False)
    assert np.unique(guide["field"]).size > 2


def test_heightfield_keeps_filtered_relief_inside_the_reviewed_coast(tmp_path):
    from dataclasses import replace
    from world.config import CONFIG
    from world.sphere import Grid
    from world.terrain_import import import_heightfield

    y, x = np.indices((64, 128))
    greys = np.where(x < 64, 40, np.where((x + y) % 2, 168, 242)).astype(np.uint8)
    image = Image.fromarray(greys)
    grid = Grid(64, 32, CONFIG.radius_km)
    source = tmp_path / "relief.png"
    image.save(source)
    cfg = replace(CONFIG, width=grid.w, height=grid.h, terrain_heightmap_path=str(source),
                  terrain_image_mode="heightfield", terrain_sea_level_auto=False,
                  terrain_height_range="raw", terrain_ground="as_supplied", out_dir=str(tmp_path))
    imported = import_heightfield(cfg, grid)
    filtered = image.resize((grid.w, grid.h), Image.Resampling.BILINEAR)
    filtered.save(source)
    reference = import_heightfield(cfg, grid)
    np.testing.assert_array_equal(imported.elevation[:, 35:60], reference.elevation[:, 35:60])
    assert np.asarray(filtered)[10, 40] not in (168, 242)

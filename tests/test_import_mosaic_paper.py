"""Photographs of paper maps combined into one import (world/import_mosaic.py).

Tester report (Delta V8): three photographed sheets combined came back as
three solid rectangles of land. The combined picture skipped everything a
single photographed sheet gets -- the table left behind, the paper read as
paper and the drawn line as the coast -- and was read as brightness, so every
sheet was land edge to edge. Scored by IoU against the coastline the fixtures
were drawn from (tests/handdrawn_fixtures.py), never by eye.
"""
from __future__ import annotations

import base64
import io

import numpy as np
import pytest
from PIL import Image

from tests.handdrawn_fixtures import (ink_cream_photo, iou, paper_sheet_photos,
                                      pencil_notebook_photo)
from tests.test_import_mosaic import encode, relief_map, section
from world import drawn_outline
from world import import_mosaic as mosaic
from world import import_workshop as workshop
from world import outline_detection as detector


def _mask(url):
    raw = base64.b64decode(url.split(",", 1)[1])
    return np.asarray(Image.open(io.BytesIO(raw)).convert("L")) >= 128


def _resized(mask, shape):
    return np.asarray(Image.fromarray(np.asarray(mask, np.uint8) * 255).resize(
        (shape[1], shape[0]), Image.Resampling.NEAREST)) >= 128


def _combined(photos):
    """The photos side by side, as "Arrange as a grid" with one row lays them."""
    sizes = [(p["photo"].shape[1], p["photo"].shape[0]) for p in photos]
    grid = mosaic.grid_arrangement(sizes, 1, len(photos))
    sections = [section(i, p["jpeg"], p.get("name") or f"sheet-{i + 1}.jpg", t)
                for i, (p, t) in enumerate(zip(photos, grid))]
    return mosaic.build_mosaic(sections)


@pytest.fixture(scope="module")
def sheets():
    return paper_sheet_photos()


@pytest.fixture(scope="module")
def built(sheets):
    return _combined(sheets)


@pytest.fixture(scope="module")
def review(built):
    return workshop.inspect(built["png"], "combined-map.png")


def test_the_table_around_each_photographed_sheet_is_left_out(sheets, built):
    picture = np.asarray(Image.open(io.BytesIO(built["png"])).convert("RGBA"))
    known = picture[..., 3] >= 128
    truth_sheet = np.hstack([p["sheet"] for p in sheets])
    assert known.shape == truth_sheet.shape
    # The paper is kept, a sliver of its edge aside; the table is not.
    assert (known & truth_sheet).sum() / truth_sheet.sum() > 0.93
    assert (known & ~truth_sheet).sum() / max((~truth_sheet).sum(), 1) < 0.002
    assert all(part.get("paper_sheet") for part in built["sections"])
    assert mosaic.photographed_sheets(built) == 3


def test_each_sheet_is_read_as_a_drawn_outline_map(sheets, review):
    assert review["detected"]["kind"] == "land-water"
    assert review["detected"]["reading"] == "drawn-outline"
    assert review["detected"]["sheets"] == 3
    assert review["interpretation"]["method"] == "drawn-outline"
    assert review["interpretation"]["drawn_outline"]["sheets"] == 3
    assert "Each of the 3 sheets was read on its own" in " ".join(review["interpretation"]["warnings"])
    land = _mask(review["land_mask_data_url"])
    truth = _resized(np.hstack([p["land"] for p in sheets]), land.shape)
    # Before: every sheet was land (IoU 0.18, 63% of the picture land).
    assert iou(land, truth) > 0.93
    assert review["after"]["land_share"] < 0.16
    # Two islands and a continent's part on each sheet, and an island beside it.
    assert review["after"]["landmasses"] == 7


def test_a_sheet_reads_the_same_combined_as_on_its_own(sheets, review):
    """Single-file behaviour is the yardstick: the same land, sheet by sheet."""
    combined = _mask(review["land_mask_data_url"])
    widths = [p["photo"].shape[1] for p in sheets]
    scale = combined.shape[1] / sum(widths)
    left = 0
    for photo, width in zip(sheets, widths):
        alone = workshop.inspect(photo["jpeg"], photo["name"])
        assert alone["detected"]["reading"] == "drawn-outline"
        part = combined[:, round(left * scale):round((left + width) * scale)]
        truth = _resized(photo["land"], part.shape)
        assert iou(part, truth) > 0.9
        # The share of its own paper that is land agrees with the sheet alone.
        paper = _resized(photo["sheet"], part.shape)
        share = (part & paper).sum() / paper.sum()
        assert abs(share - alone["after"]["land_share"]) < 0.03
        left += width


def test_swappable_regions_are_numbered_across_every_sheet(review):
    raw = base64.b64decode(review["regions_data_url"].split(",", 1)[1])
    pixels = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB")).astype(np.int64)
    regions = pixels[..., 0] | (pixels[..., 1] << 8) | (pixels[..., 2] << 16)
    land = _mask(review["land_mask_data_url"])
    assert regions.shape == land.shape
    # Every region is wholly land or wholly sea, and nothing between the sheets is one.
    ids = np.unique(regions[regions > 0])
    assert len(ids) == review["interpretation"]["drawn_outline"]["regions"]
    for value in ids:
        inside = land[regions == value]
        assert inside.mean() in (0.0, 1.0) or min(inside.mean(), 1 - inside.mean()) < 0.02
    assert not regions[:, :5].any()


def test_generation_receives_the_drawn_coast(sheets, built):
    prepared = workshop.prepare_generation(built["png"], "combined-map.png", complete_world=True)
    assert prepared["report"]["interpretation"]["method"] == "drawn-outline"
    assert prepared["report"]["realized_land_fraction"] < 0.16


def test_a_mixed_set_of_photographed_sheets_reads_each_its_own_way():
    """Ruled notebook paper and an ink map on cream with glare across the cloth."""
    photos = [dict(pencil_notebook_photo(), name="pencil.jpg"), dict(ink_cream_photo(), name="ink.jpg")]
    built = _combined(photos)
    review = workshop.inspect(built["png"], "combined-map.png")
    assert review["detected"]["reading"] == "drawn-outline"
    land = _mask(review["land_mask_data_url"])
    truth = _resized(np.hstack([p["land"] for p in photos]), land.shape)
    assert iou(land, truth) > 0.9


def test_the_trace_windows_reading_honours_the_gaps(built, sheets):
    """The trace window sends the combined picture through a canvas: the
    marker is gone and the colours under the gaps are black."""
    picture = np.asarray(Image.open(io.BytesIO(built["png"])).convert("RGBA")).copy()
    picture[picture[..., 3] == 0, :3] = 0
    raw = encode(picture)
    height, width = picture.shape[:2]
    # Without being told, transparency is a land silhouette: every sheet is land.
    plain = detector.detect_outline(raw, {"width": width // 4, "height": height // 4})
    assert plain["method"] == "alpha" and plain["land_share"] > 0.5
    truth = _resized(np.hstack([p["land"] for p in sheets]), (height // 4, width // 4))
    for mode in ("auto", "drawn-outline"):
        told = detector.detect_outline(raw, {"width": width // 4, "height": height // 4,
                                             "mode": mode, "gaps": True})
        assert told["method"] == "drawn-outline"
        assert iou(_mask(told["mask_data_url"]), truth) > 0.9
    # Other readings read the sheets' pixels only, never the gaps.
    line = detector.detect_outline(raw, {"width": width // 4, "height": height // 4,
                                         "mode": "line-art", "gaps": True})
    gaps = _resized(picture[..., 3] < 128, (height // 4, width // 4))
    assert not (_mask(line["mask_data_url"]) & gaps).any()
    # Transparency, chosen on purpose, still reads the transparency.
    alpha = detector.detect_outline(raw, {"width": width // 4, "height": height // 4,
                                          "mode": "alpha", "gaps": True})
    assert alpha["method"] == "alpha" and alpha["land_share"] > 0.5


def test_maps_that_are_not_photographs_keep_their_pixels():
    """A cropped relief map with a pale highland passes find_sheet's tests;
    what surrounds it is not one table, so nothing is cut away."""
    rgb, _land = relief_map(1200, 800, seed=11)
    quarter = rgb[:400, :600]
    assert drawn_outline.find_sheet(quarter) is not None
    assert drawn_outline.sheet_backdrop(quarter) is None
    rgba = np.dstack([quarter, np.full(quarter.shape[:2], 255, np.uint8)])
    assert mosaic.trim_backdrop(rgba)[1] is None
    trimmed, sheet = mosaic.trim_section(rgba)
    assert sheet is None and (trimmed[..., 3] == 255).all()


def patterned_sheet_photo():
    photo = paper_sheet_photos(1)[0]
    rgb = photo['photo'].copy()
    y, x = np.indices(rgb.shape[:2])
    check = (x // 22 + y // 22) % 2 == 0
    rgb[check & ~photo['sheet']] = [20, 30, 80]
    rgb[~check & ~photo['sheet']] = [180, 70, 30]
    return {**photo, 'photo': rgb, 'jpeg': encode(rgb, 'JPEG')}


def test_patterned_tablecloth_requires_drawn_paper_and_keeps_original_plane():
    photo = patterned_sheet_photo()
    source = section(0, photo['jpeg'], photo['name'])
    prepared = mosaic.prepared_sections([source])['sections'][0]
    pixels = np.asarray(Image.open(io.BytesIO(base64.b64decode(
        prepared['preview_data_url'].split(',')[1]))))
    assert (prepared['width'], prepared['height']) == (photo['photo'].shape[1], photo['photo'].shape[0])
    known = pixels[..., 3] >= 128
    assert iou(known, photo['sheet']) > .94
    assert (known & ~photo['sheet']).sum() / (~photo['sheet']).sum() < .002
    assert source['data'] == photo['jpeg']
    combined = _combined([photo])
    assert combined['sections'][0]['paper_sheet']
    assert drawn_outline.prepare_photo(photo['photo']) is None


@pytest.mark.parametrize('mode', ['unknown', 'sea'])
def test_traced_mosaic_preserves_gap_mode_alpha_and_provenance(sheets, mode):
    parts = [section(i, p['jpeg'], p['name'], {'x': i * p['photo'].shape[1]})
             for i, p in enumerate(sheets)]
    built = mosaic.build_mosaic(parts, gaps=mode)
    original = Image.open(io.BytesIO(built['png']))
    mask = np.full((original.height // 2, original.width // 2, 3), 255, np.uint8)
    saved = mosaic.preserve_traced_gaps(built['png'], encode(mask))
    traced = Image.open(io.BytesIO(saved))
    assert mosaic.read_marker(traced.info) == mosaic.read_marker(original.info)
    expected = original.getchannel('A').resize(traced.size, Image.Resampling.NEAREST)
    assert np.array_equal(traced.getchannel('A'), expected)
    review = workshop.inspect(saved, 'traced.png', kind='land-water')
    assert review['mosaic']['gaps'] == mode
    for fill in ('generated', 'ocean'):
        rebuilt = workshop.prepare_generation(saved, 'traced.png', kind='land-water',
            complete_world=True, completion_fill=fill)
        record = rebuilt['report']['mosaic']
        assert record['uncovered_read_as'] == ('sea' if mode == 'sea' else fill)
        assert record['sections'] == mosaic.read_marker(original.info)['sections']

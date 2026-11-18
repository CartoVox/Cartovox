"""Regional coastlines keep their shape, gain relief and join a larger world."""

import base64
from dataclasses import replace
import io

import numpy as np
from PIL import Image, ImageDraw
import pytest

from world.config import CONFIG
from world.import_workshop import inspect, prepare_generation, _place_on_world_canvas
from world.sphere import Grid
from world.terrain_import import complete_terrain, import_heightfield


def drawing():
    image = Image.new("L", (256, 128), 76)
    ImageDraw.Draw(image).ellipse((75, 30, 170, 105), fill=148)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_transition_preserves_author_heights_and_removes_boundary_step():
    h, w = 128, 256
    y, x = np.mgrid[:h, :w]
    reference = (2500 + x * 2 + y).astype(np.float32)
    coverage = np.zeros((h, w), bool)
    coverage[32:96, 60:196] = True
    imported = np.full((h, w), -3200, np.float32)
    imported[48:80, 100:150] = 800
    result, report = complete_terrain(imported, coverage, reference)
    assert np.array_equal(result[coverage], imported[coverage])
    assert np.array_equal(result[:, :30], reference[:, :30])
    old_jump = abs(reference[64, 196] - imported[64, 195])
    assert abs(result[64, 196] - result[64, 195]) < old_jump * 0.05
    assert np.max(np.abs(np.diff(result[64, 195:]))) < old_jump * 0.2
    assert report["protected_cells_unchanged"]


def test_transition_does_not_extrude_the_sheet_edge_into_a_ruled_strip():
    """A tester's imported world: "a rectangle with balls".

    The belt used to copy each outside cell's height difference from its
    nearest edge cell, which beside a straight edge of the placed sheet is
    the edge cell in the same row. A peninsula that met the edge ran on into
    the generated ocean as a flat-ended strip exactly its own width, with
    ruled north and south shores; a generated seamount beside it came up as
    a round island; deep author sea at the edge was pushed out as a pit with
    a row-straight wall.
    """
    import cv2

    h, w, edge = 360, 720, 200
    y, x = np.mgrid[:h, :w]
    reference = np.full((h, w), -4000.0, np.float32)
    # A generated seamount a few cells off the sheet, beside the peninsula.
    reference += (3900 * np.exp(-((y - 150) ** 2 + (x - (edge - 9)) ** 2)
                                / 8.0)).astype(np.float32)
    coverage = np.zeros((h, w), bool)
    coverage[60:300, edge:600] = True
    imported = np.full((h, w), -150.0, np.float32)
    imported[100:220, 260:560] = 900.0
    imported[130:140, edge:260] = 2500.0      # a peninsula meeting the west edge
    imported[180:195, edge:230] = -9000.0     # deep author sea at the edge
    result, _ = complete_terrain(imported, coverage, reference)
    land = result > 0

    assert np.array_equal(result[coverage], imported[coverage])
    assert np.array_equal(result[:, :100], reference[:, :100])

    # Columns west of the edge whose land is exactly the peninsula's rows:
    # the old belt made eighteen of them, a 10 x 18 rectangle.
    ruled = 0
    for column in range(edge - 1, -1, -1):
        rows = 120 + np.nonzero(land[120:146, column])[0]
        if not (rows.size and np.array_equal(rows, np.arange(130, 140))):
            break
        ruled += 1
    assert ruled <= 3
    # The coast still carries on past the edge rather than stopping at it.
    assert land[130:140, edge - 3].any()

    # No island of the belt's own: every piece of land outside the sheet
    # joins land that was there already (the old belt raised 48 cells).
    existing = (coverage & (imported > 0)) | (~coverage & (reference > 0))
    count, labels = cv2.connectedComponents(land.astype(np.uint8), connectivity=4)
    joined = set(np.unique(labels[existing & land]).tolist()) - {0}
    stray = sum(int((labels == k).sum()) for k in range(1, count) if k not in joined)
    assert stray == 0

    # A few cells out, the deep water has no wall along a grid row (8,635 m
    # between two rows before).
    step = np.abs(np.diff(result[170:205, edge - 8:edge - 3], axis=0)).max()
    assert step < 2500


@pytest.mark.parametrize("mode", ["land-water", "heightfield"])
def test_coastline_gets_relief_but_keep_elevations_is_exact(mode, tmp_path):
    prepared = prepare_generation(drawing(), "drawing.png", kind=mode)
    path = tmp_path / "source.png"
    path.write_bytes(prepared["data"])
    cfg = replace(CONFIG, out_dir=str(tmp_path), width=256, height=128,
                  terrain_heightmap_path=str(path), terrain_image_mode=mode)
    grid = Grid(256, 128, cfg.radius_km)
    y, x = np.mgrid[:128, :256]
    reference = 2800 * np.sin(x / 13) * np.cos(y / 19) - 500
    result = import_heightfield(cfg, grid, reference)
    expected = np.asarray(Image.open(io.BytesIO(drawing()))) > 127
    assert np.array_equal(result.land, expected)
    # Both sides of this heightfield are one flat tone, so neither has
    # heights to read: like the mask, it gains relief on each side ("it made
    # beautifully sculpted ocean depths, but the land stayed flat").
    assert np.std(result.elevation[expected]) > 300
    assert np.std(result.elevation[~expected]) > 300
    if mode == "heightfield":
        sources = result.report["mapping"]["height_sources"]
        assert {side: row["source"] for side, row in sources.items()} == {
            "land": "generated", "sea": "generated"}
        # An author who wants the picture's tones read as they stand is obeyed.
        exact = import_heightfield(replace(cfg, terrain_land_heights="picture",
                                           terrain_sea_floor="picture"), grid, reference)
        assert np.ptp(exact.elevation[expected]) < 0.01
        assert np.ptp(exact.elevation[~expected]) < 0.01


def test_size_preview_matches_prepared_mask_and_ocean_only_has_no_extra_land(tmp_path):
    shares = []
    for fraction in (0.68, 0.15, 0.05):
        seen = inspect(drawing(), kind="land-water", complete_world=True,
                       coverage_fraction=fraction, completion_fill="ocean", centre_latitude=35)
        prepared = prepare_generation(drawing(), kind="land-water", complete_world=True,
                                      coverage_fraction=fraction, completion_fill="ocean", centre_latitude=35)
        pixels = np.asarray(Image.open(io.BytesIO(prepared["data"])))
        mask = (pixels[..., 0] > 127) & (pixels[..., 3] > 127)
        weights = np.cos(np.pi * ((np.arange(512) + 0.5) / 512 - 0.5))[:, None]
        share = float((mask * weights).sum() / (weights.sum() * 1024))
        assert seen["placement"]["imported_land_fraction"] == pytest.approx(share, abs=1e-6)
        preview = np.asarray(Image.open(io.BytesIO(base64.b64decode(
            seen["placement"]["preview_data_url"].split(",")[1]))))
        assert np.array_equal(preview[..., 0] > 127, mask)
        shares.append(share)
        if fraction == 0.05:
            path = tmp_path / "small-map.png"
            path.write_bytes(prepared["data"])
            cfg = replace(CONFIG, out_dir=str(tmp_path), width=1024, height=512,
                          terrain_heightmap_path=str(path), terrain_image_mode="land-water",
                          terrain_complete_world=True, terrain_completion_fill="ocean")
            y, x = np.mgrid[:512, :1024]
            result = import_heightfield(cfg, Grid(1024, 512, cfg.radius_km),
                                        3000 * np.sin(x / 41) * np.cos(y / 37))
            assert np.array_equal(result.land, mask)
            assert result.report["realized_land_fraction"] < 0.005
    assert shares[0] > shares[1] > shares[2] > 0


def test_regional_annotations_follow_the_same_placement():
    from studio_routes.jobs import _place_drawn_geometry
    _, _, placement = _place_on_world_canvas(np.ones((128, 256), bool), 0.15,
                                            categorical=True, centre_latitude=30)
    placement["enabled"] = True
    source = {"labels": [{"text": "Port", "lon": 0, "lat": 0}],
              "rivers": [{"points": [[-90, 45], [0, 0]]}]}
    result = _place_drawn_geometry(source, {"report": {"world_completion": placement}})
    top, left, bottom, right = placement["placed_bounds_pixels"]
    assert result["labels"][0]["lon"] == pytest.approx((left + right) / 2 / 1024 * 360 - 180)
    assert result["labels"][0]["lat"] == pytest.approx(90 - (top + bottom) / 2 / 512 * 180)
    assert result["rivers"][0]["points"][-1] == [result["labels"][0]["lon"], result["labels"][0]["lat"]]
    assert source["labels"][0]["lat"] == 0


@pytest.mark.parametrize("fill", ["generated", "ocean"])
def test_resized_transparent_placement_never_reinterprets_the_confirmed_water(fill, tmp_path):
    prepared = prepare_generation(drawing(), kind="land-water", complete_world=True,
                                  coverage_fraction=0.68, completion_fill=fill)
    path = tmp_path / "prepared.png"
    path.write_bytes(prepared["data"])
    with Image.open(path) as image:
        pixels = np.asarray(image.convert("RGBA"))
    on_sheet = pixels[..., 3] >= 128
    drawn_land = (pixels[..., :3] @ np.array([.299, .587, .114])) > 127.5
    coverage = np.asarray(Image.fromarray(on_sheet).resize((256, 128), Image.Resampling.NEAREST))
    expected = np.asarray(Image.fromarray(drawn_land).resize((256, 128), Image.Resampling.NEAREST))
    cfg = replace(CONFIG, out_dir=str(tmp_path), width=256, height=128,
                  terrain_heightmap_path=str(path), terrain_image_mode="land-water",
                  terrain_complete_world=True, terrain_completion_fill=fill)
    y, x = np.mgrid[:128, :256]
    result = import_heightfield(cfg, Grid(256, 128, cfg.radius_km),
                                3500 * np.sin(x / 19) * np.cos(y / 15))
    np.testing.assert_array_equal(result.coverage, coverage)
    np.testing.assert_array_equal(result.land[coverage], expected[coverage])
    assert (coverage & ~result.land).sum() > coverage.sum() * 0.7


@pytest.mark.parametrize("options", [
    {"completion_fill": "invalid"},
    {"coverage_fraction": float("nan")},
    {"ocean_margin": float("nan")},
])
def test_invalid_placement_is_rejected(options):
    with pytest.raises(ValueError):
        prepare_generation(drawing(), kind="land-water", complete_world=True, **options)


def test_trimming_the_sheets_own_ocean_spends_the_map_width_on_land():
    """The width control resizes the sheet; the trim decides what is in it.

    A drawn continent floats in the author's own painted sea, so at a fixed
    map width most of the world they buy is that sea. Keeping less of it must
    put more land on the planet, monotonically, and must leave the coastline
    itself alone.
    """
    shares, removed = [], []
    for margin in (1.0, 0.75, 0.5, 0.25, 0.0):
        seen = inspect(drawing(), kind="land-water", complete_world=True,
                       coverage_fraction=0.4, ocean_margin=margin)
        shares.append(seen["placement"]["imported_land_fraction"])
        removed.append(seen["placement"]["ocean_trim"]["water_removed"])
        # The reading of the sheet itself never moves: only its framing does.
        assert seen["after"]["land_share"] == pytest.approx(
            inspect(drawing(), kind="land-water")["after"]["land_share"])
    assert shares == sorted(shares), shares
    assert shares[-1] > shares[0] * 2
    assert removed[0] == 0.0 and removed[-1] > 0.85
    assert removed == sorted(removed)


def test_the_trimmed_sheet_is_what_generation_receives():
    """The preview's trim is the prepared foundation's trim, cell for cell."""
    seen = inspect(drawing(), kind="land-water", complete_world=True,
                   coverage_fraction=0.4, ocean_margin=0.2, centre_latitude=20)
    prepared = prepare_generation(drawing(), kind="land-water", complete_world=True,
                                  coverage_fraction=0.4, ocean_margin=0.2,
                                  centre_latitude=20)
    pixels = np.asarray(Image.open(io.BytesIO(prepared["data"])))
    mask = (pixels[..., 0] > 127) & (pixels[..., 3] > 127)
    weights = np.cos(np.pi * ((np.arange(512) + 0.5) / 512 - 0.5))[:, None]
    share = float((mask * weights).sum() / (weights.sum() * 1024))
    assert seen["placement"]["imported_land_fraction"] == pytest.approx(share, abs=1e-6)
    trim = prepared["report"]["world_completion"]["ocean_trim"]
    assert trim["applied"] and trim["ocean_margin"] == 0.2
    assert "water was trimmed away" in prepared["report"]["world_completion"]["outside_import"]
    # An untrimmed import says so rather than claiming a trim of nothing.
    plain = prepare_generation(drawing(), kind="land-water", complete_world=True,
                               coverage_fraction=0.4)
    assert plain["report"]["world_completion"]["ocean_trim"]["applied"] is False
    assert "trimmed" not in plain["report"]["world_completion"]["outside_import"]


def test_a_target_share_of_the_planet_resolves_to_the_width_that_reaches_it():
    """Authors ask "how big is my continent"; the solver answers in widths."""
    from world.import_workshop import MIN_COVERAGE_FRACTION

    for target in (0.01, 0.03, 0.06):
        seen = inspect(drawing(), kind="land-water", complete_world=True,
                       target_land_fraction=target)
        assert seen["placement"]["imported_land_fraction"] == pytest.approx(
            target, rel=0.02)
        # The resolved width is reported, so the control can follow it.
        resolved = seen["placement"]["requested_longitude_fraction"]
        assert MIN_COVERAGE_FRACTION <= resolved <= seen["placement"]["max_coverage_fraction"]
        echoed = inspect(drawing(), kind="land-water", complete_world=True,
                         coverage_fraction=resolved)
        assert echoed["placement"]["imported_land_fraction"] == pytest.approx(
            seen["placement"]["imported_land_fraction"], abs=1e-6)


def test_an_unreachable_share_stops_at_the_reach_it_reports():
    seen = inspect(drawing(), kind="land-water", complete_world=True,
                   target_land_fraction=0.9)
    low, high = seen["placement"]["land_fraction_reach"]
    assert low < high < 0.9
    assert seen["placement"]["imported_land_fraction"] == pytest.approx(high, abs=1e-6)
    # Trimming the ocean raises the ceiling rather than leaving it stuck.
    trimmed = inspect(drawing(), kind="land-water", complete_world=True,
                      target_land_fraction=0.9, ocean_margin=0.0)
    assert trimmed["placement"]["land_fraction_reach"][1] > high


def test_the_width_control_stops_where_the_pole_ceiling_does():
    """Past the ceiling the old control moved and the world did not change."""
    from world.import_workshop import max_coverage_fraction

    ceiling = max_coverage_fraction((128, 256))
    assert 0.05 < ceiling <= 0.90
    at_ceiling, past_ceiling = (
        inspect(drawing(), kind="land-water", complete_world=True,
                coverage_fraction=fraction)["placement"]
        for fraction in (ceiling, 0.90))
    assert past_ceiling["requested_longitude_fraction"] == pytest.approx(
        at_ceiling["requested_longitude_fraction"])
    assert past_ceiling["imported_land_fraction"] == pytest.approx(
        at_ceiling["imported_land_fraction"])
    # A tall sheet is capped; a 2:1 sheet is not.
    assert max_coverage_fraction((256, 256)) < max_coverage_fraction((128, 256))
    assert max_coverage_fraction((128, 256)) == pytest.approx(0.86)

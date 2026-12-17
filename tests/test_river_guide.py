"""A river guide: the author's rivers and lakes, and the ground graded under them.

The fixture is a continent on a coastline map and, beside it, a transparent
picture of its rivers: a trunk to the west coast with two tributaries, and a
river through a lake to the south coast (tests/fixtures/river_guide).
"""

import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import import_workshop as iw
from world import recipe_rivers, river_guide
from world.river_inclusion import line_cells
from world.sphere import Grid

FIXTURES = Path(__file__).parent / "fixtures" / "river_guide"


def _bytes(name):
    return (FIXTURES / name).read_bytes()


def _guide(**settings):
    return {"rivers": {"data": _bytes("rivers.png"), "filename": "rivers.png", **settings}}


def _png(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_the_guide_reads_rivers_lakes_and_its_colours_by_itself():
    review = iw.inspect(_bytes("coast.png"), "coast.png", kind="land-water", guides=_guide())
    assert not review["guides"]["errors"]
    report = review["guides"]["layers"]["rivers"]
    # A trunk, two tributaries, one river into the lake and one out of it.
    assert report["river_count"] == 5 and report["lake_count"] == 1
    assert report["river_colour_source"] == "detected" and report["river_colour"] != "none"
    assert report["lake_colour_source"] == "detected"
    assert report["basin_colour"] == "none"
    assert report["inland_networks"] == 0 and report["open_ends"] == []
    assert report["mode"] == "only-mine"
    assert report["preview_data_url"].startswith("data:image/png;base64,")
    assert "Rivers and lakes follow rivers.png" in review["guides"]["summary"]


def test_preparation_carries_the_rivers_and_lakes_in_sheet_fractions():
    prepared = iw.prepare_generation(_bytes("coast.png"), "coast.png", kind="land-water",
                                     guides=_guide(mode="with-tributaries"))
    record = prepared["report"]["river_guide"]
    assert record["mode"] == "with-tributaries"
    assert len(record["rivers"]) == 5 and len(record["lakes"]) == 1
    for row in record["rivers"] + record["lakes"]:
        assert all(0.0 <= v <= 1.0 for point in row["points"] for v in point)
    # The guide's file is kept with the world, and the coastline is the main map's.
    assert any(name.startswith("source_guide_rivers") for name, _ in prepared["guide_files"])
    plain = iw.prepare_generation(_bytes("coast.png"), "coast.png", kind="land-water")
    assert "river_guide" not in plain["report"]
    assert prepared["data"] == plain["data"]


def test_lakes_and_basins_can_be_switched_off_and_colours_picked():
    report = iw.inspect(_bytes("coast.png"), "coast.png", kind="land-water",
                        guides=_guide(lake_colour="none", river_colour="#143cdc",
                                      tolerance=60))["guides"]["layers"]["rivers"]
    assert report["lake_count"] == 0 and report["lake_colour"] == "none"
    assert report["river_colour"] == "#143cdc" and report["river_colour_source"] == "chosen"
    assert river_guide.options({"mode": "nonsense", "tolerance": 5000, "gap": -1}) == {
        "tolerance": 220, "gap": 0.0}


def test_a_network_that_reaches_no_coast_or_lake_is_ringed():
    picture = Image.new("RGBA", (360, 240), (0, 0, 0, 0))
    ImageDraw.Draw(picture).line([(140, 100), (220, 120)], fill=(20, 60, 220, 255), width=3)
    report = iw.inspect(_bytes("coast.png"), "coast.png", kind="land-water",
                        guides={"rivers": {"data": _png(picture), "filename": "r.png"}}
                        )["guides"]["layers"]["rivers"]
    assert report["inland_networks"] == 1 and report["open_end_count"] == 2
    assert any("ringed in red" in note for note in report["notes"])


def test_basin_outlines_in_a_picked_colour_become_basins():
    picture = Image.open(FIXTURES / "rivers.png").convert("RGBA")
    ImageDraw.Draw(picture).line([(180, 10), (180, 230)], fill=(230, 40, 40, 255), width=2)
    report = iw.inspect(_bytes("coast.png"), "coast.png", kind="land-water",
                        guides={"rivers": {"data": _png(picture), "filename": "r.png",
                                           "basin_colour": "#e62828"}})["guides"]["layers"]["rivers"]
    assert report["basin_count"] == 2


def _two_blue_map(*, sea=None, lake=(60, 130, 210), lake_as_water=False, jpeg=False):
    """A coastline map and a river map whose rivers and lake are two shades
    of blue (drawn large and scaled down, so every edge is antialiased),
    optionally with the sea painted and the main map showing the lake."""
    width, height, s = 720, 480, 4
    coast = Image.new("RGB", (width, height), (40, 90, 160))
    draw = ImageDraw.Draw(coast)
    draw.ellipse([120, 60, 600, 420], fill=(255, 255, 255))
    if lake_as_water:
        draw.ellipse([330, 200, 420, 260], fill=(40, 90, 160))
    picture = Image.new("RGBA", (width * s, height * s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(picture)
    if sea is not None:
        draw.rectangle([0, 0, width * s, height * s], fill=sea + (255,))
        draw.ellipse([120 * s, 60 * s, 600 * s, 420 * s], fill=(200, 190, 150, 255))
    river = (30, 90, 200, 255)
    draw.line([(330 * s, 230 * s), (240 * s, 240 * s), (125 * s, 240 * s)], fill=river, width=3 * s)
    draw.line([(375 * s, 258 * s), (380 * s, 340 * s), (370 * s, 418 * s)], fill=river, width=3 * s)
    draw.line([(240 * s, 240 * s), (250 * s, 140 * s)], fill=river, width=2 * s)
    draw.ellipse([330 * s, 200 * s, 420 * s, 260 * s], fill=lake + (255,))
    picture = picture.resize((width, height), Image.Resampling.LANCZOS)
    stream = io.BytesIO()
    if jpeg:
        picture.convert("RGB").save(stream, format="JPEG", quality=88)
    else:
        picture.save(stream, format="PNG")
    return _png(coast), stream.getvalue()


def _read_two_blue(guide_settings=None, **picture):
    coast, data = _two_blue_map(**picture)
    review = iw.inspect(coast, "coast.png", kind="land-water",
                        guides={"rivers": {"data": data, "filename": "rivers.png", **(guide_settings or {})}})
    assert not review["guides"]["errors"]
    return review["guides"]["layers"]["rivers"]


@pytest.mark.parametrize("picture", [
    {},
    {"lake": (50, 110, 210)},
    {"lake_as_water": True},
    {"sea": (70, 120, 190)},
    {"sea": (60, 130, 210)},
    {"sea": (60, 130, 210), "lake_as_water": True},
    {"sea": (70, 120, 190), "jpeg": True},
], ids=["transparent", "close-shades", "main-map-lake", "painted-sea", "sea-in-lake-blue",
        "sea-in-lake-blue-main-map-lake", "jpeg"])
def test_a_lake_in_another_shade_of_the_rivers_blue_is_found(picture):
    # Before: the river and lake were one hue to the reader, so neither was
    # detected, and a lake the main map shows as water was dropped.
    report = _read_two_blue(**picture)
    assert report["river_count"] == 3 and report["lake_count"] == 1
    assert report["river_colour_source"] == "detected"
    assert report["lake_colour_source"] == "detected"
    from world.tectonic_painted import parse_colour
    assert np.linalg.norm(np.subtract(parse_colour(report["lake_colour"]),
                                      picture.get("lake", (60, 130, 210)))) < 12


@pytest.mark.parametrize("lake_colour", ["#3c82d2", "#4a8ad8", "#3278c8"])
def test_a_picked_lake_colour_near_the_paint_takes_the_lake_not_the_rivers(lake_colour):
    # An eyedropper lands a few shades off the paint; with the old plain
    # tolerance that colour also claimed the rivers' blue, and every river
    # became a lake.
    report = _read_two_blue({"lake_colour": lake_colour, "river_colour": "#1e5ac8"},
                            sea=(70, 120, 190))
    assert report["river_count"] == 3 and report["lake_count"] == 1
    assert report["lake_colour"] == lake_colour and report["lake_colour_source"] == "chosen"


def test_the_pictures_own_colours_are_offered_for_picking():
    report = _read_two_blue(sea=(70, 120, 190))
    hexes = [row["hex"] for row in report["candidates"]]
    assert report["river_colour"] in hexes and report["lake_colour"] in hexes
    assert all({"line_like", "filled", "inland_fill"} <= set(row) for row in report["candidates"])


def test_the_colour_count_and_legend_control_the_poster_and_reading():
    import base64

    automatic = _read_two_blue({"colour_count": 3})
    rows = automatic["palette"]["rows"]
    assert len(rows) == 3
    assert sum(row["share"] for row in rows) == pytest.approx(1)
    assert {row["role"] for row in rows} == {"river", "lake", "ignore"}
    data_url = automatic["palette"]["posterised_data_url"]
    poster = Image.open(io.BytesIO(base64.b64decode(data_url.split(",")[1])))
    assert {"#%02x%02x%02x" % rgb for _, rgb in poster.getcolors(12)} == {row["hex"] for row in rows}
    legend = {row["hex"]: "ignore" if row["role"] == "lake" else row["role"] for row in rows}
    applied = _read_two_blue({"colour_count": 3, "legend": legend})
    assert applied["lake_count"] == 0 and applied["river_count"] > 0
    assert {row["hex"]: row["role"] for row in applied["palette"]["rows"]} == legend


def test_black_lines_are_in_the_palette_and_can_be_read_as_rivers():
    image = Image.new("RGB", (360, 240), "white")
    ImageDraw.Draw(image).line([(98, 118), (170, 105), (222, 113)], fill="black", width=3)
    review = iw.inspect(_bytes("coast.png"), "coast.png", kind="land-water", guides={
        "rivers": {"data": _png(image), "filename": "ink.png", "colour_count": 2},
    })
    assert not review["guides"]["errors"]
    report = review["guides"]["layers"]["rivers"]
    assert report["river_count"] > 0
    assert next(row for row in report["palette"]["rows"] if row["hex"] == "#000000")["role"] == "river"


def test_an_unreadable_guide_is_reported_not_built_around():
    blank = _png(Image.new("RGBA", (360, 240), (0, 0, 0, 0)))
    review = iw.inspect(_bytes("coast.png"), "coast.png", kind="land-water",
                        guides={"rivers": {"data": blank, "filename": "blank.png"}})
    assert "river colour" in review["guides"]["errors"]["rivers"]
    assert review["guides"]["river_palette"]["rows"][0]["role"] == "ignore"
    with pytest.raises(ValueError):
        iw.prepare_generation(_bytes("coast.png"), "coast.png", kind="land-water",
                              guides={"rivers": {"data": blank, "filename": "blank.png"}})


def test_the_guide_rivers_are_held_as_lines_and_the_map_reading_steps_aside(tmp_path):
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({
        "map_rivers": {"enabled": True, "count": 1, "rivers": [
            {"cells": 20, "points": [[0.2, 0.3], [0.4, 0.5]]}]},
        "river_guide": {"mode": "only-mine", "rivers": [
            {"cells": 20, "points": [[0.2, 0.3], [0.5, 0.5]]},
            {"cells": 10, "points": [[0.6, 0.3], [0.5, 0.5]]}],
            "lakes": [{"points": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]}]},
    }), encoding="utf-8")
    rivers = recipe_rivers.recorded(str(tmp_path))
    assert [row["origin"] for row in rivers] == ["river-guide", "river-guide"]
    assert [row["id"] for row in recipe_rivers.pending(str(tmp_path))] == [
        "edit_guide_river_001", "edit_guide_river_002"]
    recipe_rivers.mark_adopted(str(tmp_path))
    assert recipe_rivers.pending(str(tmp_path)) == []
    guide = river_guide.guide_from_recipe(str(tmp_path))
    assert guide["mode"] == "only-mine" and len(guide["lakes"]) == 1


def _ground(width=96, height=48):
    """A continent falling west to the sea with a high ridge across it."""
    grid = Grid(width, height, 6371.0)
    rows, columns = np.mgrid[0:height, 0:width]
    land = (columns >= 16) & (columns < 80) & (rows >= 8) & (rows < 40)
    z = np.where(land, 150.0 + 6.0 * (columns - 16), -2000.0)
    z = np.where(land & (np.abs(columns - 40) <= 1), 1800.0, z)  # the ridge
    z = np.where(land & (columns > 60), 140.0, z)  # a lowland head
    return grid, z, land


def _point(column, row, width=96, height=48):
    return [(column + .5) / width * 360 - 180, 90 - (row + .5) / height * 180]


def test_a_drawn_river_is_graded_to_the_coast_it_reaches_and_nothing_rises():
    grid, z, land = _ground()
    line = {"domain": "hydrology", "action": "draw", "feature_type": "river",
            "origin": "river-guide", "points": [_point(76, 24), _point(45, 24), _point(14, 24)]}
    out, report = river_guide.shape_ground(grid, z, land, [line])
    cells = [cell for cell in line_cells(line, 96, 48) if land.ravel()[cell]]
    heights = out.ravel()[cells]
    # Upstream (east) to the mouth (west): falling all the way, over the ridge.
    assert np.all(np.diff(heights) < 0)
    assert report["to_sea"] == 1 and report["max_raised_m"] == 0.0
    assert np.all(out <= z) and np.array_equal(out[~land], z[~land])
    assert np.all(out[land] > 0)


def test_a_drawn_lake_is_cut_to_its_extent_and_overflows_down_the_river():
    grid, z, land = _ground()
    line = {"domain": "hydrology", "action": "draw", "feature_type": "river",
            "origin": "river-guide", "points": [_point(76, 24), _point(45, 24), _point(14, 24)]}
    lake = {"points": [_point(52, 20), _point(58, 20), _point(58, 28), _point(52, 28)]}
    out, report = river_guide.shape_ground(grid, z, land, [line], {"lakes": [lake], "basins": []})
    (row,) = report["lakes"]
    level = row["level_m"]
    from world.drawn_rivers import polygon_mask
    inside = polygon_mask(lake["points"], 96, 48) & land
    assert np.all(out[inside] < level)
    ring = np.zeros_like(inside)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            ring |= np.roll(np.roll(inside, dy, 0), dx, 1)
    ring &= ~inside & land
    on_line = np.zeros(96 * 48, bool)
    on_line[line_cells(line, 96, 48)] = True
    on_line = on_line.reshape(48, 96)
    # The rim holds the lake everywhere but where the river leaves it, west.
    assert np.all(out[ring & ~on_line] >= level - .05)
    assert row["outlet"]["lon"] < -180 + 53 * 3.75  # west of the lake


def test_drains_to_follows_receivers_to_a_target():
    downstream = np.array([1, 2, 3, -1, 3, -1])
    targets = np.array([False, False, True, False, False, False])
    assert river_guide.drains_to(downstream, targets).tolist() == [
        True, True, True, False, False, False]


def test_a_build_holds_the_guide_rivers_and_lake_and_only_mine_clears_the_rest(tmp_path):
    from dataclasses import replace
    from types import SimpleNamespace
    from world.config import CONFIG
    from world.generation_policy import story_config
    from world.override import _simulate_terrain
    from world.progress import FULL_PIPELINE, Progress

    grid, z, land = _ground()
    np.save(tmp_path / "source.npy", z)
    fraction = lambda column, row: [(column + .5) / 96, (row + .5) / 48]  # noqa: E731
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({"river_guide": {
        "mode": "only-mine",
        "rivers": [{"cells": 60, "points": [fraction(76, 24), fraction(45, 24), fraction(14, 24)]},
                   {"cells": 12, "points": [fraction(66, 14), fraction(64, 24)]}],
        "lakes": [{"points": [fraction(53, 22), fraction(56, 22), fraction(56, 26),
                              fraction(53, 26)]}]}}))
    cfg = replace(CONFIG, seed=60613, width=96, height=48, out_dir=str(tmp_path),
                  terrain_heightmap_path=str(tmp_path / "source.npy"),
                  moisture_iterations=20, current_iterations=40,
                  erosion_passes=2, glaciation_enabled=False)
    edits, added = recipe_rivers.adopt(str(tmp_path), {})
    assert [row["id"] for row in added] == ["edit_guide_river_001", "edit_guide_river_002"]
    ctx = SimpleNamespace(cfg=cfg, grid=grid, seed=cfg.seed, out_dir=str(tmp_path),
        overrides_data=edits, terrain_protection=None, previous_summary={},
        names_before=None, name_continuity=False, step=lambda *_a, **_k: None,
        prog=Progress(FULL_PIPELINE, None), local_paths={}, emit_preview=None,
        generation=True, story_cfg=story_config(cfg))
    ctx.story_seed = ctx.story_cfg.seed
    terrain = _simulate_terrain(ctx)
    rows = terrain.feature_edit_report["hydrology"]
    assert all(sum(row["blocked"].values()) == 0 for row in rows)
    assert rows[0]["mouth"]["ends_in"] == "the sea"
    report = json.loads((tmp_path / "terrain_import.json").read_text())["author_river_ground"]
    assert report["to_sea"] >= 1 and report["mode"] == "only-mine"
    # Shaped at its drawn extent on both passes; at cells this large (400 km)
    # the dry test climate leaves it a playa, so its water is not asserted.
    assert report["lakes"][0]["outlet"] and report["after_erosion"]["lakes"][0]["outlet"]
    # Held at its level through the erosion passes.
    assert report["after_erosion"]["lakes"][0]["level_m"] == report["lakes"][0]["level_m"]
    assert report["lakes_kept"]["lakes"][0]["cells"] == report["lakes"][0]["cells"]
    assert "generated_channel_cells_removed" in report["channels"]


def test_worlds_without_author_rivers_are_left_alone():
    grid, z, land = _ground()
    out, report = river_guide.shape_ground(grid, z, land, [], {"lakes": [], "basins": []})
    assert np.array_equal(out, z) and report["networks"] == 0


def _hairline_guide():
    """Black one-pixel rivers, red basin outlines and small blue lakes on
    white land in a grey sea, drawn large and reduced so every line is
    antialiased, then compressed: a river map exported from another tool."""
    scale, width, height = 4, 480, 320
    sea, land = (111, 111, 111), (255, 255, 255)
    big = Image.new("RGB", (width * scale, height * scale), sea)
    draw = ImageDraw.Draw(big)
    draw.ellipse([60 * scale, 40 * scale, 420 * scale, 290 * scale], fill=land)
    trunks = [[(70, 165), (140, 160), (210, 150), (260, 120), (300, 90)],
              [(140, 160), (150, 210), (175, 250)],
              [(210, 150), (230, 200), (280, 230), (330, 250)],
              [(260, 120), (330, 140), (380, 170)]]
    for line in trunks:
        draw.line([(x * scale, y * scale) for x, y in line], fill=(0, 0, 0), width=scale)
    for line in ([(240, 30), (240, 300)], [(50, 110), (430, 110)]):
        draw.line([(x * scale, y * scale) for x, y in line], fill=(220, 30, 30), width=scale)
    for x, y in ((300, 90), (380, 170)):
        draw.ellipse([(x - 6) * scale, (y - 4) * scale, (x + 6) * scale, (y + 4) * scale], fill=(0, 0, 255))
    small = big.resize((width, height), Image.Resampling.LANCZOS)
    stream = io.BytesIO()
    small.save(stream, format="WEBP", quality=80)
    coast = Image.new("RGB", (width, height), (30, 60, 140))
    ImageDraw.Draw(coast).ellipse([60, 40, 420, 290], fill=(230, 220, 190))
    return _png(coast), stream.getvalue()


def test_hairline_black_rivers_with_red_basins_and_small_lakes_are_read_by_themselves():
    coast, guide = _hairline_guide()
    review = iw.inspect(coast, "coast.png", kind="land-water",
                        guides={"rivers": {"data": guide, "filename": "rivers.webp"}})
    assert not review["guides"]["errors"]
    report = review["guides"]["layers"]["rivers"]
    river = [int(report["river_colour"][i:i + 2], 16) for i in (1, 3, 5)]
    lake = [int(report["lake_colour"][i:i + 2], 16) for i in (1, 3, 5)]
    basin = [int(report["basin_colour"][i:i + 2], 16) for i in (1, 3, 5)]
    assert max(river) < 110 and max(river) - min(river) < 30          # black
    assert lake[2] > 150 and lake[2] > lake[0] + 60                    # blue
    assert basin[0] > 120 and basin[0] > basin[1] + 50                 # red
    assert report["river_count"] >= 3 and report["lake_count"] == 2
    assert report["basin_count"] >= 3

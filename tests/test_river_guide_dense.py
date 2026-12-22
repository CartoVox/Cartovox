"""A guide with hundreds of rivers and small lakes, on the author's own heights.

The fixture is drawn here, so no author's file is kept: a black sea, a white
continent, red rivers down both flanks of a range and cyan ponds along its
top, as a clean PNG and as the smeared WebP a chat app makes of it.
"""

import io
import json
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import author_drainage as ad
from world import import_workshop as iw
from world import map_rivers, region_drawing, river_display, river_guide
from world.sphere import Grid

WIDTH, HEIGHT = 1400, 700
RIVERS, PONDS = 300, 90


def _picture():
    image = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((90, 100, 1310, 600), fill=(255, 255, 255))
    for index in range(RIVERS // 2):
        x = 104 + index * 8
        draw.line([(x, 99), (x + 2, 200), (x - 1, 300)], fill=(230, 40, 20), width=2)
        draw.line([(x, 601), (x - 2, 500), (x + 1, 400)], fill=(230, 40, 20), width=2)
    for index in range(PONDS):
        x, y = 110 + (index % 45) * 26, 330 + (index // 45) * 36
        draw.ellipse((x, y, x + 6, y + 5), fill=(0, 255, 255))
    return image


def _encoded(kind):
    stream = io.BytesIO()
    _picture().save(stream, **({"format": "PNG"} if kind == "png" else {"format": "WEBP", "quality": 80}))
    return stream.getvalue()


def _coast():
    image = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
    ImageDraw.Draw(image).rectangle((90, 100, 1310, 600), fill=(255, 255, 255))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _read(kind, **settings):
    name = f"dense.{kind}"
    review = iw.inspect(_coast(), "coast.png", kind="land-water",
                        guides={"rivers": {"data": _encoded(kind), "filename": name, **settings}})
    assert not review["guides"]["errors"]
    return review["guides"]["layers"]["rivers"]


@pytest.mark.parametrize("kind", ["png", "webp"])
def test_every_river_and_pond_of_a_dense_guide_is_read(kind):
    report = _read(kind)
    assert report["river_count"] == RIVERS
    assert report["lake_count"] == PONDS
    assert not any((report.get("left_out") or {}).values())
    # The review says what each detail holds, and never less at a finer one.
    fit = report["fit"]
    assert [row["detail"] for row in fit] == ["sketch", "quick", "full"]
    assert all(row["rivers"] == RIVERS and row["lakes"] == PONDS for row in fit)
    for name in ("rivers_apart", "lakes_held"):
        assert fit[0][name] <= fit[1][name] <= fit[2][name]
    assert fit[2]["rivers_apart"] == RIVERS and fit[2]["lakes_held"] == PONDS
    assert fit[0]["lakes_held"] < PONDS


@pytest.mark.parametrize("kind", ["png", "webp"])
def test_a_picked_lake_colour_reads_the_same_ponds(kind):
    report = _read(kind, lake_colour="#00ffff")
    assert (report["river_count"], report["lake_count"]) == (RIVERS, PONDS)


def test_a_legend_that_leaves_smeared_shades_unset_still_reads_every_mark():
    found = _read("webp")
    legend = {row["hex"]: row["role"] for row in found["palette"]["rows"]}
    report = _read("webp", legend=legend)
    assert (report["river_count"], report["lake_count"]) == (RIVERS, PONDS)


def test_the_picture_reader_keeps_as_many_rivers_as_the_guide():
    assert map_rivers.MAX_RIVERS >= river_guide.MAX_RIVERS >= 5000


def _range(width=120, height=60):
    """Land between two coasts with a 3 km range along its middle."""
    rows, columns = np.mgrid[0:height, 0:width]
    land = (rows >= 10) & (rows < 50) & (columns >= 10) & (columns < 110)
    z = np.where(land, 3000.0 - 140.0 * np.abs(rows - 29.5), -2000.0)
    return Grid(width, height, 6371.0), np.where(land, np.maximum(z, 20.0), z), land


def _line(points, width=120, height=60):
    return {"domain": "hydrology", "action": "draw", "feature_type": "river", "origin": "river-guide",
            "points": [[(c + .5) / width * 360 - 180, 90 - (r + .5) / height * 180] for c, r in points]}


def test_springs_that_meet_on_a_divide_drain_to_their_own_coasts():
    grid, z, land = _range()
    lines = [_line([(40, 29), (40, 9)]), _line([(41, 50), (41, 30)])]
    network = river_guide.author_network(grid, z, land, lines, heights_win=True)
    assert network.to_sea == 2 and not network.parted
    out, report = river_guide.shape_ground(grid, z, land, lines, network=network)
    # Nothing is cut through the range, whichever end each was drawn from.
    assert report["max_cut_m"] < 5.0
    assert np.array_equal(out[~land], z[~land])


def test_a_river_drawn_over_a_range_ends_before_it_on_the_authors_heights():
    grid, z, land = _range()
    # From a hollow in the range's north flank over its top to the south coast.
    z = z.copy()
    z[18:21, 58:63] = 600.0
    line = _line([(60, 19), (60, 50)])
    network = river_guide.author_network(grid, z, land, [line], heights_win=True)
    assert len(network.parted) == 1
    out, report = river_guide.shape_ground(grid, z, land, [line], network=network)
    assert report["ended_short"] == 1 and report["max_cut_m"] <= river_guide.CLIMB_M
    # The same line on relief the world made opens the range instead.
    _out, made = river_guide.shape_ground(grid, z, land, [line])
    assert made["ended_short"] == 0 and made["max_cut_m"] > 1500


def test_a_lake_of_half_a_cell_has_a_cell_and_a_smaller_one_is_counted():
    _grid, _z, land = _range()
    land = land.copy()
    land[4:6, 20:22] = True  # an islet: nowhere on it is off the shore

    def pond(column, row, side):
        ring = [(column, row), (column + side, row), (column + side, row + side), (column, row + side)]
        return {"points": [[c / 120 * 360 - 180, 90 - r / 60 * 180] for c, r in ring]}

    numbers, status = ad.lake_numbers([pond(30.6, 20.6, .75), pond(50.6, 20.6, .4), pond(20.6, 4.6, .8),
                                       pond(70, 20, 3)], land.ravel(), 120)
    assert [row["status"] for row in status] == ["held", "small", "shore", "held"]
    assert np.count_nonzero(numbers) == 1 + 9


def test_only_mine_leaves_no_other_channel_on_the_authors_map():
    land = np.ones((6, 8), bool)
    mine = np.zeros_like(land)
    mine[2] = True
    covered = np.ones_like(land)
    covered[:, 6:] = False
    water = SimpleNamespace(land=land, is_river=land.copy())
    water.trace_rivers = lambda: setattr(water, "is_river", land & ~water.channel_exclusion_mask)
    river_guide.only_mine(water, mine, covered)
    assert np.array_equal(water.is_river[:, :6], mine[:, :6])
    # Land the world added round a smaller map keeps its own rivers.
    assert water.is_river[:, 6:].all()


def test_the_worlds_report_says_what_the_ground_did_not_hold(tmp_path):
    (tmp_path / "terrain_import.json").write_text(json.dumps({
        "drawn_rivers": {"count": 300, "followed_count": 300, "followed_share": 1.0},
        "author_river_ground": {"max_cut_m": 280.0, "mean_cut_on_lines_m": 12.0, "ended_short": 2,
                                "lakes_kept": {"drawn": 90, "status": {"held": 80, "small": 10},
                                               "lakes": [{"wet_share": 1.0}] * 79 + [{"wet_share": 0.0}]}}}))
    text = river_guide.ground_section(str(tmp_path))
    assert "300 of 300" in text and "2 stretches" in text
    assert "80 of 90" in text and "10 left out, smaller than half a cell" in text
    (tmp_path / "terrain_import.json").write_text("{}")
    assert river_guide.ground_section(str(tmp_path)) == ""


def test_the_authors_rivers_are_drawn_before_the_worlds_own():
    reach = {"id": 0, "path": [0, 1], "geometry_xy": [[0, 0], [1, 0]], "downstream_reach": -1,
             "path_drainage_km2": np.array([100.0, 100.0]), "basin_km2": 100.0}
    assert river_display.drawn_reaches([reach], 400.0) == []
    assert len(river_display.drawn_reaches([{**reach, "authored": True}], 400.0)) == 1


# -- the same map as a region ------------------------------------------------

def _region(rivers, lakes=(), only_mine=True, height=None):
    v = (np.arange(120) + .5) / 120
    land = np.ones((120, 240), bool)
    land[:10] = land[-10:] = False
    ridge = np.repeat((1.0 - np.abs(v - .5) * 2)[:, None], 240, axis=1)
    sheet = {"land": land, "relative": np.where(land, ridge, 0.0).astype(np.float32) if height is None
             else height, "metres": None, "classes": None, "class_ids": None, "rivers": list(rivers),
             "lakes": [{"points": points} for points in lakes], "cities": [],
             "only_mine": only_mine, "source_shape": [120, 240]}
    sheet["digest"] = region_drawing.digest(sheet)
    return region_drawing.variant(sheet, 0, width_km=200.0, height_km=100.0, peak_m=2000.0)


def test_a_region_river_drawn_from_its_mouth_still_runs_to_the_sea():
    up = [[.3, .05], [.3, .45]]
    one, other = _region([up]), _region([up[::-1]])
    assert np.allclose(one["height_m"], other["height_m"])
    levels = [row[2] for row in one["river_beds"][0]]
    assert levels[-1] > 1500 and levels[0] < 400  # its source stays high
    assert all(a <= b for a, b in zip(levels, levels[1:]))


def test_a_regions_tile_holds_the_drawn_waters_and_only_them(monkeypatch):
    pond = [[.6, .3], [.62, .3], [.62, .34], [.6, .34]]
    sheet = _region([[[.3, .45], [.3, .05]]], [pond])
    monkeypatch.setitem(region_drawing._CACHE, ("memory", "d"), sheet)
    drawing = {"path": "memory", "digest": "d"}
    cell = .5
    window = SimpleNamespace(x_km=(np.arange(400) + .5) * cell - 100, y_km=50 - (np.arange(200) + .5) * cell,
                             cell_km=cell, factor=4)
    noise = np.random.default_rng(1).normal(0, 120, (200, 400)) + 500
    z, land, _moved = region_drawing.hold_tile(noise, noise > 0, window, drawing, sea_level=0.0)
    invented = np.zeros(land.shape, bool)
    invented[60, :] = True
    fields = {"elevation": z, "is_river": invented & land, "lake": np.zeros_like(land),
              "sealed_runoff_mask": np.zeros_like(land), "lake_id": np.full(land.shape, -1),
              "lake_depth_m": np.zeros(land.shape), "flow_direction": np.full(land.shape, -1),
              "drainage_km2": np.where(invented, 50.0, 0.0),
              "discharge_mean_m3s": np.where(invented, 5.0, 0.0)}
    region_drawing.hold_water(fields, drawing, window, land, 0.0)
    river, lake, z = fields["is_river"], fields["lake"], fields["elevation"]
    column = int(.3 * 400)
    assert river.any() and np.all(np.abs(np.nonzero(river)[1] - column) <= 1)
    # Down the bed all the way, with the water it found on its way.
    rows = np.nonzero(river[:, column] | river[:, column - 1])[0]
    bed = np.where(river, z, np.inf).min(axis=1)[rows]
    assert np.all(np.diff(bed) >= 0)
    assert (fields["flow_direction"][river] >= 0).all()
    assert fields["discharge_mean_m3s"][rows[0]].max() == 5.0
    # The pond, level, where it was drawn, inside its rim.
    assert lake.sum() == pytest.approx(.02 * 400 * .04 * 200, abs=10)
    level = (z + fields["lake_depth_m"])[lake]
    assert np.ptp(level) < .01 and len(np.unique(fields["lake_id"][lake])) == 1
    import cv2
    shore = (cv2.dilate(lake.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~lake
    assert np.all(z[shore] >= level.min())


def test_a_lake_the_author_drew_is_on_the_map_however_small():
    from world.lake_display import select_lakes_for_display
    grid = Grid(48, 24, 6371.0)
    lake_id = np.full((24, 48), -1)
    lake_id[10, 10], lake_id[10, 20] = 0, 1
    nodes = [SimpleNamespace(id=index, area_km2=900.0, maximum_depth_m=5.0, regime="small_freshwater_lake",
                             hydrologically_open=True, residence_time_years=.1, outlet_cell=0)
             for index in (0, 1)]
    water = SimpleNamespace(lake=lake_id >= 0, lake_id=lake_id, lake_nodes=nodes)
    shown = select_lakes_for_display(grid, water, names={"drawn_lake_sites": [{"row": 10, "col": 20}]})
    assert shown.lake[10, 20] and not shown.lake[10, 10]

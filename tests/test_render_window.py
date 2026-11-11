"""A sheet can cover a region instead of a planet.

Render Studio drew whole worlds and nothing else. The showcase brief called
"coastal region" was `"context": "world"` -- the entire planet at 1,024 pixels,
with the word "region" doing work the renderer could not. That is why the
cohort review asked for regional relief depth and why there was none to be had.

The window is expressed as source cells rather than as a special case, so every
layer has one transform: ``sheet_x = (cell_x - x0) * fx``. For a whole-world
sheet x0 is zero and fx is what it always was, which is the property these tests
care about most -- an existing sheet must not move because the renderer learned
to crop.
"""

from __future__ import annotations

import hashlib

import numpy as np
import pytest

from world import render_studio as rs
from test_render_studio import world  # shared small saved-world fixture


LAYERS = ["ocean", "land", "biomes", "lakes", "rivers", "coastline"]


def _window(north=50.0, south=34.0, west=-20.0, east=-4.0):
    return {"north": north, "south": south, "west": west, "east": east}


# --- the box ----------------------------------------------------------------

def test_no_window_is_the_whole_world_expressed_the_same_way():
    degrees = rs.window_degrees(None)
    assert degrees == {"north": 90.0, "south": -90.0,
                       "west": -180.0, "east": 180.0}
    assert rs.whole_world(degrees) is True


def test_a_window_must_name_all_four_edges():
    for bad in ({"north": 10}, {"north": 10, "south": 0}, "everything", 42):
        with pytest.raises(ValueError):
            rs.window_degrees(bad)


def test_a_window_outside_the_world_is_refused():
    for bad in (_window(north=120.0), _window(south=-120.0),
                _window(west=-400.0), _window(east=400.0)):
        with pytest.raises(ValueError, match="degrees"):
            rs.window_degrees(bad)


def test_a_window_too_small_to_mean_anything_is_refused():
    """Below a degree a sheet is drawing more than the simulation knows."""
    with pytest.raises(ValueError, match="at least"):
        rs.window_degrees(_window(north=10.0, south=9.5))
    with pytest.raises(ValueError, match="at least"):
        rs.window_degrees(_window(west=0.0, east=0.5))


def test_the_window_becomes_source_cells_the_layers_already_speak(world):
    source = rs.Source(world)
    resolved = rs.resolve_window(source, _window(50.0, 34.0, -20.0, -4.0))
    x0, y0, x1, y1 = resolved["cells"]
    columns, rows = float(source.columns), float(source.rows)
    assert x0 == pytest.approx((-20.0 + 180.0) / 360.0 * columns)
    assert x1 == pytest.approx((-4.0 + 180.0) / 360.0 * columns)
    assert y0 == pytest.approx((90.0 - 50.0) / 180.0 * rows)
    assert y1 == pytest.approx((90.0 - 34.0) / 180.0 * rows)
    assert resolved["whole_world"] is False


def test_the_whole_world_is_the_full_cell_box_and_the_old_scaling(world):
    source = rs.Source(world)
    resolved = rs.resolve_window(source, None)
    assert resolved["cells"] == [0.0, 0.0, float(source.columns),
                                 float(source.rows)]
    plan = rs.plan(world, resolution=512, layers=["ocean", "land"])
    fx, fy, x0, y0 = rs.sheet_factors(plan)
    assert (x0, y0) == (0.0, 0.0)
    assert fx == pytest.approx(512 / float(source.columns))


# --- the sheet --------------------------------------------------------------

def test_a_window_gives_the_sheet_its_own_shape(world):
    """A sixteen-degree square drawn on a 2:1 sheet would be a letterbox."""
    square = rs.plan(world, resolution=256, layers=["ocean", "land"],
                     window=_window(50.0, 34.0, -20.0, -4.0))
    assert square["resolution"] == {"width": 256, "height": 256}
    wide = rs.plan(world, resolution=256, layers=["ocean", "land"],
                   window=_window(50.0, 42.0, -20.0, -4.0))
    assert wide["resolution"] == {"width": 256, "height": 128}
    whole = rs.plan(world, resolution=256, layers=["ocean", "land"])
    assert whole["resolution"] == {"width": 256, "height": 128}


def test_ground_per_pixel_follows_the_window(world):
    """Everything downstream -- scale bars, stroke widths, relief depth --
    reads this, so a regional sheet that claimed a planet's worth of ground
    per pixel would get all three wrong."""
    whole = rs.plan(world, resolution=256, layers=["ocean", "land"])
    region = rs.plan(world, resolution=256, layers=["ocean", "land"],
                     window=_window(50.0, 34.0, -20.0, -4.0))
    source = rs.Source(world)
    tile = {"x": 0, "y": 0, "width": 64, "height": 64, "column": 0, "row": 0}
    wide = rs._Window(source, whole, tile, None)
    tight = rs._Window(source, region, tile, None)
    assert tight.km_per_pixel_y < wide.km_per_pixel_y
    # 16 of 180 degrees over the same pixels.
    assert tight.km_per_pixel_y == pytest.approx(
        wide.km_per_pixel_y * (16.0 / 180.0) * (128 / 256), rel=0.02)


def test_a_window_samples_the_ground_it_names(world):
    source = rs.Source(world)
    plan = rs.plan(world, resolution=256, layers=["ocean", "land"],
                   window=_window(50.0, 34.0, -20.0, -4.0))
    tile = {"x": 0, "y": 0, "width": 64, "height": 64, "column": 0, "row": 0}
    window = rs._Window(source, plan, tile, None)
    x0, y0, _x1, _y1 = plan["window"]["cells"]
    assert window.box[0] == pytest.approx(x0)
    assert window.box[1] == pytest.approx(y0)


# --- what it draws ----------------------------------------------------------

def test_a_regional_sheet_is_the_same_ground_as_that_part_of_a_world_sheet(
        world, tmp_path):
    """The decisive check: crop a whole-world sheet to the window, render the
    window on its own, and the two must be the same place."""
    source = rs.Source(world)
    columns, rows = int(source.columns), int(source.rows)
    # A quarter of the world across, which on the 96-cell fixture is 24 cells.
    c0, c1 = columns // 4, columns // 2
    r0, r1 = rows // 4, rows // 2
    box = {"north": 90.0 - r0 / rows * 180.0,
           "south": 90.0 - r1 / rows * 180.0,
           "west": -180.0 + c0 / columns * 360.0,
           "east": -180.0 + c1 / columns * 360.0}

    # Enough pixels a cell that the regional sheet clears the 256 px minimum.
    scale = 16
    whole = rs.render(world, str(tmp_path / "whole"), resolution=columns * scale,
                      layers=["ocean", "land"])
    sheet = np.asarray(
        rs.flatten(whole, str(tmp_path / "whole")).convert("RGB"), dtype=int)
    crop = sheet[r0 * scale:r1 * scale, c0 * scale:c1 * scale]

    region = rs.render(world, str(tmp_path / "region"),
                       resolution=(c1 - c0) * scale, layers=["ocean", "land"],
                       window=box)
    drawn = np.asarray(
        rs.flatten(region, str(tmp_path / "region")).convert("RGB"), dtype=int)

    assert drawn.shape == crop.shape
    # Land and sea must agree; stroke weights scale with sheet width, so this
    # compares the fills rather than demanding identical pixels.
    assert np.abs(crop - drawn).mean() < 12.0


def test_a_regional_sheet_keeps_its_rivers(world, tmp_path):
    """The bug this pins: the channel thinning asked how many pixels a source
    cell got on a *whole-world* sheet, so a window arrived with every river
    dropped as too small to draw."""
    box = _window(50.0, 34.0, -20.0, -4.0)
    plan = rs.plan(world, resolution=512, layers=["rivers"], window=box)
    fx, _fy, _x0, _y0 = rs.sheet_factors(plan)
    whole = rs.plan(world, resolution=512, layers=["rivers"])
    assert fx > rs.sheet_factors(whole)[0], (
        "a window gives each source cell more pixels, and the river density "
        "has to know that")


# --- what it records --------------------------------------------------------

def test_the_sheet_says_what_ground_it_covers(world, tmp_path):
    box = _window(50.0, 34.0, -20.0, -4.0)
    manifest = rs.render(world, str(tmp_path / "out"), resolution=256,
                         layers=["ocean", "land"], window=box)
    assert manifest["window"]["degrees"] == box
    assert manifest["window"]["whole_world"] is False
    georeferencing = manifest["georeferencing"]
    assert georeferencing["west_deg"] == -20.0
    assert georeferencing["north_deg"] == 50.0
    assert georeferencing["south_deg"] == 34.0


def test_a_regional_world_file_places_it_where_it_belongs():
    """Opened in QGIS a regional sheet must land on its own window, not
    stretched across the planet it was cut from."""
    whole = rs.world_file_text(100, 50).splitlines()
    region = rs.world_file_text(
        100, 50, {"west": -20.0, "east": 20.0,
                  "north": 40.0, "south": 10.0}).splitlines()
    assert float(whole[0]) == pytest.approx(3.6)      # 360 degrees / 100 px
    assert float(region[0]) == pytest.approx(0.4)     # 40 degrees / 100 px
    assert float(region[4]) == pytest.approx(-20.0 + 0.2)   # top-left centre
    assert float(region[5]) == pytest.approx(40.0 - 0.3)


# --- and the promise that matters -------------------------------------------

def test_a_whole_world_sheet_does_not_move_because_the_renderer_can_crop(
        world, tmp_path):
    """Every existing render is a whole-world render. The window is a strict
    generalisation, and this is the test that says so."""
    layers = ["ocean", "land", "biomes", "lakes", "rivers", "coastline",
              "graticule"]
    first = rs.render(world, str(tmp_path / "a"), resolution=512, layers=layers)
    second = rs.render(world, str(tmp_path / "b"), resolution=512,
                       layers=layers, window=None)
    left = rs.flatten(first, str(tmp_path / "a")).tobytes()
    right = rs.flatten(second, str(tmp_path / "b")).tobytes()
    assert hashlib.sha256(left).digest() == hashlib.sha256(right).digest()
    assert first["window"]["whole_world"] is True


def test_a_regional_sheet_draws_only_the_places_inside_it(world):
    """A whole-world sheet draws a place by one edge at the other too. A
    regional window has no far edge: the copy shifted by the sheet's width
    put a capital from beyond the west edge in the middle of the sea."""
    from world import cartography

    source = rs.Source(world)
    columns, rows = int(source.columns), int(source.rows)
    # Harrowmoot (column 20) lies ten cells west of a twenty-cell window, so
    # a copy shifted by the window's width would land well inside it.
    c0, c1, r0, r1 = 30, 50, 8, 28
    box = {"north": 90.0 - r0 / rows * 180.0, "south": 90.0 - r1 / rows * 180.0,
           "west": -180.0 + c0 / columns * 360.0, "east": -180.0 + c1 / columns * 360.0}
    plan = rs.plan(world, resolution=512, layers=["settlements", "labels"], window=box)
    width, height = plan["resolution"]["width"], plan["resolution"]["height"]
    kept, _ = cartography.settlement_records(source, width, 1, 1, plan)
    assert kept and all(c0 <= record["column"] < c1 and r0 <= record["row"] < r1
                        for record in kept)
    records, _dropped = rs._label_records(source)
    placed, _ = rs.place_labels(records, {}, columns=columns, rows=rows,
                                sheet_width=width, sheet_height=height,
                                window_cells=plan["window"]["cells"])
    assert "Harrowmoot" not in {record["name"] for record in placed}
    assert all(0 <= record["x"] <= width for record in placed)


def test_a_regional_sheet_names_the_towns_inside_it_within_its_edges(world):
    """The towns a sheet has room to name are chosen among those it shows, and
    no name runs off its side edges."""
    from world import cartography

    source = rs.Source(world)
    columns, rows = int(source.columns), int(source.rows)
    c0, c1, r0, r1 = 30, 50, 8, 28
    box = {"north": 90.0 - r0 / rows * 180.0, "south": 90.0 - r1 / rows * 180.0,
           "west": -180.0 + c0 / columns * 360.0, "east": -180.0 + c1 / columns * 360.0}
    plan = rs.plan(world, resolution=512, layers=["labels"], window=box)
    records, _dropped, _editor = cartography.label_context(
        source, plan["appearance"], 512, plan["window"]["cells"])
    towns = [record for record in records if record["id"].startswith("t")]
    assert towns and all(c0 <= record["column"] + .5 <= c1 for record in towns)
    width, height = plan["resolution"]["width"], plan["resolution"]["height"]
    placed, _ = rs.place_labels(records, {}, columns=columns, rows=rows,
                                sheet_width=width, sheet_height=height,
                                window_cells=plan["window"]["cells"])
    assert placed and all(0 <= record["box"][0] and record["box"][2] <= width for record in placed)

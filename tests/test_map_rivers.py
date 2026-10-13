"""Rivers read off an imported map, and forced into the world built on it.

The defect these hold against: a river drawn on somebody's map is blue, the
coastline detector calls every blue pixel water, and the drawn line became a
sea-level inlet slicing their continent. On the sheet these tests build, 94%
of the drawn river read as ocean and not one cell of it reached the simulation
as a river.
"""

import io
import json

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import author_rivers, import_workshop as iw, map_rivers

RIVER = (58, 124, 196)
SEA = (28, 74, 140)
LAND = (150, 186, 88)

#: A trunk to the west coast with two tributaries, in sheet fractions.
LINES = (
    ([(0.64, 0.42), (0.52, 0.48), (0.38, 0.55), (0.22, 0.62), (0.15, 0.64)], 4),
    ([(0.58, 0.28), (0.55, 0.36), (0.52, 0.48)], 3),
    ([(0.30, 0.74), (0.34, 0.65), (0.38, 0.55)], 3),
)


def sheet(width=900, height=600, *, lake=True, rivers=True):
    """A continent with a dendritic river system and one real lake."""
    image = Image.new("RGB", (width, height), SEA)
    pen = ImageDraw.Draw(image)
    pen.ellipse((0.14 * width, 0.14 * height, 0.86 * width, 0.86 * height),
                fill=LAND)
    if lake:
        pen.ellipse((0.60 * width, 0.60 * height, 0.74 * width, 0.74 * height),
                    fill=RIVER)
    if rivers:
        for line, thickness in LINES:
            pen.line([(fx * width, fy * height) for fx, fy in line],
                     fill=RIVER, width=thickness, joint="curve")
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _read(data, **options):
    source = iw.read_source(data, "map.png")
    operations = [{"op": "despeckle", "min_cells": 8}]
    cleaned = iw.apply_operations(source, operations)
    land, _interpretation, _specks = iw._confirmed_land(
        cleaned, "land-water", 0.5, 0.22, operations, auto_mask=True)
    return cleaned, land, map_rivers.read_from_map(
        land, cleaned.get("rgb"), **options)


def test_a_drawn_river_is_read_as_a_river_and_not_as_a_bay():
    _cleaned, land, reading = _read(sheet())
    assert reading["count"] >= 3, reading["count"]
    # The line was water before and is ground now: the continent is whole.
    repaired = map_rivers.repaired_land(land, reading)
    assert repaired.sum() > land.sum()
    assert not (repaired & ~land & ~reading["river_mask"]).any()
    for river in reading["rivers"]:
        assert len(river["points"]) >= 2
        for fx, fy in river["points"]:
            assert 0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0


def test_the_read_network_reaches_the_coast_the_author_drew_it_to():
    """A river that stops inland is a pit; the trunk has to make the sea."""
    _cleaned, land, reading = _read(sheet())
    height, width = land.shape
    mouth = np.zeros(land.shape, dtype=bool)
    mouth[int(0.58 * height):int(0.70 * height), :int(0.22 * width)] = True
    assert (reading["river_mask"] & mouth).any(), "the trunk never reached the coast"


def test_a_lake_stays_a_lake_and_the_ocean_stays_the_ocean():
    """Width is the whole distinction, so it has to hold at both ends."""
    _cleaned, land, reading = _read(sheet())
    height, width = land.shape
    yy, xx = np.mgrid[0:height, 0:width]
    lake = (((xx - 0.67 * width) / (0.06 * width)) ** 2
            + ((yy - 0.67 * height) / (0.06 * height)) ** 2) < 0.5
    assert not reading["river_mask"][lake].any(), "a lake was read as a river"
    assert not reading["river_mask"][:4, :].any(), "the ocean edge read as a river"
    assert reading["open_water"][2, 2], "the ocean stopped being water"


def test_a_sheet_with_no_rivers_reads_none_and_changes_nothing():
    _cleaned, land, reading = _read(sheet(rivers=False, lake=False))
    assert reading["count"] == 0
    assert np.array_equal(map_rivers.repaired_land(land, reading), land)


def test_the_reading_is_json_safe_and_carries_no_rasters():
    _cleaned, _land, reading = _read(sheet())
    safe = map_rivers.json_safe(reading)
    assert "river_mask" not in safe and "open_water" not in safe
    json.dumps(safe)


def test_thinning_reduces_a_drawn_stroke_to_one_cell():
    stroke = np.zeros((40, 40), dtype=bool)
    stroke[18:23, 5:35] = True
    thinned = map_rivers.thin(stroke)
    assert thinned.sum() < stroke.sum() / 3
    for column in range(12, 28):
        assert thinned[:, column].sum() == 1, column


OPERATIONS = [{"op": "despeckle", "min_cells": 8}]


def test_the_author_chooses_whose_rivers_the_world_gets():
    """Three answers, and only one of them leaves the blue in the coastline.

    Keeping the author's rivers and letting CartoVox put its own are both
    river readings: the lines come out of the coastline either way, so the
    continent is whole either way. They differ only in whether the world is
    cut to carry them. Calling the blue "not a river" is the third answer,
    and the only one where a narrow inlet stays an inlet.
    """
    data = sheet()
    modes = {mode: iw.inspect(data, "map.png", OPERATIONS, kind="land-water",
                              import_rivers=mode)
             for mode in ("author", "generated", "water")}
    author, generated, water = (modes[key] for key in
                                ("author", "generated", "water"))

    assert author["map_rivers"]["count"] >= 3
    assert author["map_rivers"]["mode"] == "author"
    assert author["map_rivers"]["forced"] is True
    assert author["map_rivers"]["overlay_data_url"].startswith("data:image/png")

    # Simulated rivers still read and still repair: the same coastline, the
    # same count, the same overlay -- only the forcing is given up.
    assert generated["map_rivers"]["count"] == author["map_rivers"]["count"]
    assert generated["map_rivers"]["forced"] is False
    assert generated["after"]["land_share"] == author["after"]["land_share"]

    # And the blue kept as water is the one reading that cuts the continent.
    assert water["map_rivers"]["mode"] == "water"
    assert water["map_rivers"]["count"] == 0
    assert water["after"]["land_share"] < author["after"]["land_share"]


def test_the_chosen_mode_is_what_generation_is_prepared_with():
    data = sheet()
    for mode, forced in (("author", True), ("generated", False)):
        prepared = iw.prepare_generation(data, "map.png", OPERATIONS,
                                         kind="land-water", import_rivers=mode)
        report = prepared["report"]["map_rivers"]
        assert report["mode"] == mode and report["forced"] is forced
        assert report["count"] >= 3
        seen = iw.inspect(data, "map.png", OPERATIONS, kind="land-water",
                          import_rivers=mode)
        assert prepared["report"]["realized_land_fraction"] == pytest.approx(
            seen["after"]["land_share"], abs=0.01)
    # An unknown answer is the safe one, not a crash.
    assert iw.river_mode("nonsense") == "author"
    assert iw.river_mode(None) == "author"
    assert iw.river_mode(False) == "water"


def test_simulated_rivers_are_recorded_but_never_cut_for(tmp_path):
    """The lines are kept so the world can measure itself against them."""
    recipe = {"map_rivers": {"enabled": True, "mode": "generated", "count": 1,
                             "rivers": [{"cells": 20,
                                         "points": [[0.2, 0.3], [0.4, 0.5]]}]}}
    path = tmp_path / "terrain_import_recipe.json"
    path.write_text(json.dumps(recipe), encoding="utf-8")
    rivers = author_rivers.author_rivers_from_recipe(str(tmp_path))
    assert len(rivers) == 1 and rivers[0]["forced"] is False
    # Nothing is cut for them.
    assert author_rivers.forced_rivers(rivers) == []
    # Choosing to keep them puts them straight back into the cutting.
    recipe["map_rivers"]["mode"] = "author"
    path.write_text(json.dumps(recipe), encoding="utf-8")
    kept = author_rivers.author_rivers_from_recipe(str(tmp_path))
    assert len(author_rivers.forced_rivers(kept)) == 1


def test_the_world_says_which_kind_of_river_it_is_reporting():
    """A simulated river must not be reported as a line the world was cut for."""
    from world.drawn_rivers import evaluate

    channel = np.zeros((18, 36), dtype=bool)
    channel[9, 0:18] = True
    line = {"points": [[-180.0, 0.0], [0.0, 0.0]]}
    forced = evaluate([{**line, "forced": True}], channel)
    simulated = evaluate([{**line, "forced": False}], channel)
    mixed = evaluate([{**line, "forced": True},
                      {**line, "forced": False}], channel)
    assert "cut into the surface" in forced["note"]
    assert forced["rivers"][0]["forced"] is True
    assert "nothing was cut" in simulated["note"]
    assert "measurement rather than a promise" in simulated["note"]
    assert simulated["rivers"][0]["forced"] is False
    assert "both kinds" in mixed["note"]
    # The measurement itself is the same either way: only its meaning differs.
    assert forced["followed_share"] == simulated["followed_share"]


# ---------------------------------------------------------------------------
# Forcing
# ---------------------------------------------------------------------------

def _slope(height=48, width=96, peak=1400.0):
    """Ground falling from a ridge in the east to a sea in the west."""
    _yy, xx = np.mgrid[0:height, 0:width]
    elevation = ((xx / width) * peak - 220.0).astype(float)
    return elevation, elevation > 0


def _line_across(height, width, row=24):
    """One river along a row, from the eastern ridge to the western sea."""
    return [{"points": [
        [x / width * 360 - 180, 90 - (row + 0.5) / height * 180]
        for x in range(width - 8, 2, -4)]}]


def test_forcing_cuts_a_channel_that_descends_to_the_sea():
    elevation, land = _slope()
    height, width = land.shape
    original = elevation.copy()
    rivers = _line_across(height, width)
    report = author_rivers.force_channels(elevation, land, rivers, sea_level_m=0.0)
    assert report["forced"] and report["cells"] > 10
    assert report["descends_everywhere"], report
    # Cut only, and bounded.
    cut = original - elevation
    assert cut.min() >= -1e-6
    assert cut.max() <= author_rivers.MAX_CUT_M + 1e-6
    # Wherever the channel runs, it is the lowest thing on its own row.
    carved_here = cut[24] > 1.0
    assert carved_here.sum() > 10
    banks = np.minimum(elevation[21], elevation[27])
    assert (elevation[24][carved_here] < banks[carved_here]).all()


def test_a_forced_channel_is_the_path_the_solver_then_takes():
    """The point of forcing: the ground decides, and the ground now agrees."""
    elevation, land = _slope()
    height, width = land.shape
    rivers = _line_across(height, width)
    author_rivers.force_channels(elevation, land, rivers, sea_level_m=0.0)
    # Steepest descent from a cell on the line stays on the line, all the way
    # down. This is the whole claim: the solver is not told anything, and the
    # ground it reads sends the water along the author's river.
    row, column = 24, width - 12
    for _step in range(width * 2):
        if elevation[row, column] <= 0.0:
            break
        best = None
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if not (dy or dx):
                    continue
                ny, nx = row + dy, (column + dx) % width
                if 0 <= ny < height and (best is None
                                         or elevation[ny, nx] < elevation[best]):
                    best = (ny, nx)
        assert elevation[best] < elevation[row, column], (
            f"the channel stopped descending at {(row, column)}")
        assert abs(best[0] - 24) <= 1, f"flow left the channel at {(row, column)}"
        row, column = best
    assert elevation[row, column] <= 0.0, "the forced channel never reached the sea"


def test_a_river_that_reaches_the_sea_is_never_cut_below_it():
    """The mouth meets the sea at sea level, and the water routing accepts it.

    Delta V7's surface-water routing refuses land below the sea beside the
    ocean (it would flood), and forced mouths were cut 8 m under it, so every
    imported world whose rivers reached the sea failed to build or update
    with "Below-sea coastal land requires inundation or an explicit barrier"
    (tester report, 12 October 2026).
    """
    from world.erosion_flow import contributing_area
    from world.sphere import Grid
    elevation, land = _slope()
    height, width = land.shape
    report = author_rivers.force_channels(
        elevation, land, _line_across(height, width), sea_level_m=0.0)
    assert report["forced"]
    assert elevation[land].min() >= 0.0
    area = contributing_area(Grid(width, height, 100.), elevation, land)
    mouth = int(np.argmax(land[24]))
    # The line's whole catchment arrives at its own mouth, not beside it.
    assert int(np.argmax(area[:, mouth])) == 24
    assert area[24, mouth] > 20 * float(np.median(area[land]))


def test_a_river_run_into_the_polar_row_is_not_cut_below_the_sea_across_the_pole():
    """The routing counts the cells across the pole as neighbours; the river
    network did not, so a river drawn up to the top row beside a polar sea
    was cut as a basin's river, 8 m under that sea, and the world failed
    with the below-sea coastal land error (found by a fuzzed sweep)."""
    from world.sphere import Grid
    from world.surface_water_boundary import surface_heads
    width, height = 36, 18
    yy, _xx = np.mgrid[0:height, 0:width]
    land = np.ones((height, width), dtype=bool)
    land[0:3, 14:32] = False
    elevation = np.where(land, 2.0 + yy * 40.0, -800.0)
    river = [{"points": [[5.5 / width * 360 - 180, 90 - (row + 0.5) / height * 180]
                         for row in range(12, -1, -1)]}]
    report = author_rivers.force_channels(elevation, land, river, sea_level_m=0.0)
    assert report["coast_cells_held_at_sea_level"] >= 1
    surface_heads(Grid(width, height, 100.), elevation, land)


def test_a_river_may_cut_a_valley_through_a_peak_but_not_delete_it():
    """The bound is on the corridor too, not only on the channel.

    Found by building one map twice, forcing the rivers in one and not the
    other: the only difference should have been a bounded trench, and a cell
    beside the river had been cut 3.85 km to the height of its bank.
    """
    elevation, land = _slope()
    height, width = land.shape
    # A peak standing right beside the river's course.
    elevation[26, width // 2] += 3000.0
    elevation[22, width // 2] += 3000.0
    original = elevation.copy()
    report = author_rivers.force_channels(
        elevation, land, _line_across(height, width), sea_level_m=0.0)
    cut = original - elevation
    assert report["max_cut_anywhere_m"] <= author_rivers.MAX_CUT_M + 1e-6
    assert cut.max() <= author_rivers.MAX_CUT_M + 1e-6
    # The peak is still a peak: lowered, not levelled.
    assert elevation[26, width // 2] > original[26, width // 2] - 500
    assert elevation[26, width // 2] > elevation[24, width // 2]


def test_a_river_drawn_to_nowhere_still_gets_a_channel_and_is_counted():
    elevation, land = _slope()
    height, width = land.shape
    # A line entirely inland, ending in a basin rather than at a coast.
    rivers = [{"points": [
        [x / width * 360 - 180, 90 - 12.5 / height * 180]
        for x in range(width - 8, width // 2, -4)]}]
    report = author_rivers.force_channels(elevation, land, rivers, sea_level_m=0.0)
    assert report["forced"]
    assert report["stranded_networks"] == 1, report["stranded_networks"]


def test_forcing_leaves_a_world_with_no_author_rivers_untouched():
    elevation, land = _slope()
    original = elevation.copy()
    report = author_rivers.force_channels(elevation, land, [], sea_level_m=0.0)
    assert report["forced"] is False and report["count"] == 0
    assert np.array_equal(elevation, original)


def test_imported_and_drawn_rivers_arrive_as_one_list(tmp_path):
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({
        "drawn_canvas": {"rivers": [{"points": [[0, 0], [10, 10]]}]},
        "map_rivers": {"enabled": True, "count": 1, "rivers": [
            {"cells": 20, "points": [[0.2, 0.3], [0.4, 0.5]]}]},
    }), encoding="utf-8")
    rivers = author_rivers.author_rivers_from_recipe(str(tmp_path))
    assert [river["origin"] for river in rivers] == ["drawn", "imported-map"]
    # A reading the author switched off is not carried into the world.
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({
        "map_rivers": {"enabled": False, "count": 1, "rivers": [
            {"cells": 20, "points": [[0.2, 0.3], [0.4, 0.5]]}]},
    }), encoding="utf-8")
    assert author_rivers.author_rivers_from_recipe(str(tmp_path)) == []


def test_a_drawing_chooses_whose_rivers_its_world_gets_too(tmp_path):
    """The canvas answer reaches generation by the same road the map's does."""
    drawn = {"rivers": [{"points": [[-10.0, 5.0], [0.0, 0.0]]}]}
    path = tmp_path / "terrain_import_recipe.json"

    path.write_text(json.dumps({"drawn_canvas": drawn}), encoding="utf-8")
    # A drawing made before the choice existed had its rivers carved, so
    # that is the answer it keeps.
    older = author_rivers.author_rivers_from_recipe(str(tmp_path))
    assert len(author_rivers.forced_rivers(older)) == 1

    for mode, cut in (("author", 1), ("generated", 0)):
        path.write_text(json.dumps({"drawn_canvas": {**drawn, "rivers_mode": mode}}),
                        encoding="utf-8")
        rivers = author_rivers.author_rivers_from_recipe(str(tmp_path))
        assert len(rivers) == 1 and rivers[0]["origin"] == "drawn"
        assert len(author_rivers.forced_rivers(rivers)) == cut


def test_a_drawing_and_a_map_may_answer_differently_in_one_world(tmp_path):
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({
        "drawn_canvas": {"rivers_mode": "generated",
                         "rivers": [{"points": [[-10.0, 5.0], [0.0, 0.0]]}]},
        "map_rivers": {"enabled": True, "mode": "author", "count": 1,
                       "rivers": [{"cells": 8, "points": [[0.2, 0.3], [0.4, 0.5]]}]},
    }), encoding="utf-8")
    rivers = author_rivers.author_rivers_from_recipe(str(tmp_path))
    assert {(river["origin"], river["forced"]) for river in rivers} == {
        ("drawn", False), ("imported-map", True)}
    assert [river["origin"] for river in author_rivers.forced_rivers(rivers)] \
        == ["imported-map"]


def test_a_rebuild_cuts_the_authors_rivers_as_the_first_build_did():
    # Measured on 2026-09-25: one rebuild of an imported world with a drawn
    # river raised the drawn line by the whole 119 m channel and dropped both
    # river reports, because only the first build cut the channels.
    import inspect
    from world import override
    # The ground half of the simulation since Delta V4 split it from the peoples.
    source = inspect.getsource(override._simulate_terrain)
    assert "force_channels(" in source and "evaluate_from_recipe(" in source
    assert source.index("force_channels(") < source.index("water = Hydrology(")
    # Preserved ground keeps the channel it was saved with.
    assert "~terrain_protection.mask" in source


def test_forced_geojson_river_cuts_low_reaches_instead_of_filling_them(tmp_path):
    """A low headwater before a ridge used to become a raised river bed."""
    elevation, land = _slope()
    height, width = land.shape
    elevation[24, 60:82] = 80.0
    elevation[24, 40:60] = 1100.0
    original = elevation.copy()
    from world.geojson_geometry import read_bytes
    upload = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"waterway": "river", "name": "Low River"},
        "geometry": {"type": "LineString",
                     "coordinates": _line_across(height, width)[0]["points"]}}]}
    drawing = read_bytes(json.dumps(upload).encode("utf-8"))
    assert len(drawing["rivers"]) == 1
    recipe = {"drawn_canvas": {**drawing, "source": "geojson", "rivers_mode": "author"}}
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(recipe))
    rivers = author_rivers.forced_rivers(
        author_rivers.author_rivers_from_recipe(str(tmp_path)))
    assert rivers[0]["origin"] == "geojson"
    report = author_rivers.force_channels(elevation, land, rivers)
    assert np.all(elevation <= original), "neither bed nor banks may be raised"
    assert np.any(elevation[24, 60:82] < original[24, 60:82])
    assert report["mean_cut_m"] > 0
    assert report["max_cut_anywhere_m"] <= author_rivers.MAX_CUT_M
    assert report["bounded_cells"] > 0
    assert not report["descends_everywhere"], "a ridge exceeding the cap is reported"
    # Keeping supplied heights suppresses forcing on the same import recipe.
    assert author_rivers.forced_rivers(author_rivers.author_rivers_from_recipe(
        str(tmp_path), ground_kept=True)) == []


def test_channel_bridging_and_banks_do_not_escape_the_import_or_protected_scope():
    elevation, land = _slope()
    height, width = land.shape
    within = land.copy()
    # A preserved cell in the channel and a preserved bank cell. Morphological
    # bridging must not put either back after the footprint was removed.
    within[24, 50] = False
    within[23, 51] = False
    within[:, 70:] = False
    original = elevation.copy()
    report = author_rivers.force_channels(
        elevation, land, _line_across(height, width), within=within)
    assert report["forced"]
    assert np.array_equal(elevation[~within], original[~within])
    assert np.any(elevation[within] < original[within])
    assert np.all(elevation <= original)


def test_forced_seam_river_stays_cut_only_and_meets_a_nonzero_sea_level():
    from world.sphere import Grid
    from world.surface_water_boundary import surface_heads
    height, width = 18, 36
    land = np.ones((height, width), dtype=bool)
    land[:, 3:14] = False
    elevation = np.full((height, width), 350.0)
    elevation[~land] = -500.0
    elevation[9, 34:36] = 90.0
    original = elevation.copy()
    river = [{"points": [[x / width * 360 - 180, -5.0]
                          for x in (32, 34, 35, 0, 1, 2, 3)]}]
    report = author_rivers.force_channels(elevation, land, river, sea_level_m=50.0)
    assert report["forced"] and report["stranded_networks"] == 0
    assert np.all(elevation <= original)
    assert np.array_equal(elevation[~land], original[~land])
    assert elevation[9, 2] >= 50.0
    assert elevation[9, 35] < original[9, 35]
    surface_heads(Grid(width, height, 100.), elevation, land, ocean_level_m=50.0)


@pytest.mark.parametrize("mode", ["generation", "protected_rebuild", "as_supplied"])
def test_production_import_and_rebuild_keep_forced_rivers_cut_only(tmp_path, monkeypatch, mode):
    from dataclasses import replace
    from types import SimpleNamespace
    from world.config import CONFIG
    from world.generation_policy import story_config
    from world.override import _simulate_terrain
    from world.progress import FULL_PIPELINE, Progress
    from world.sphere import Grid
    from world.terrain_protection import TerrainProtection

    source, _land = _slope()
    height, width = source.shape
    source[24, 60:82] = 80.0
    source[24, 40:60] = 1100.0
    np.save(tmp_path / "source.npy", source)
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({
        "drawn_canvas": {"source": "geojson", "rivers_mode": "author",
                         "rivers": _line_across(height, width)}}))
    cfg = replace(CONFIG, seed=60613, width=width, height=height, out_dir=str(tmp_path),
                  terrain_heightmap_path=str(tmp_path / "source.npy"),
                  terrain_ground="as_supplied" if mode == "as_supplied" else "reconstruct",
                  moisture_iterations=20, current_iterations=40,
                  erosion_passes=0, glaciation_enabled=False)
    grid = Grid(width, height, cfg.radius_km)
    mask = np.zeros(source.shape, dtype=bool)
    mask[24, 50] = mask[23, 51] = True
    protection = (TerrainProtection(mask, source[mask].copy())
                  if mode == "protected_rebuild" else None)
    reports = []
    force = author_rivers.force_channels

    def observe_cut(elevation, land, rivers, **kwargs):
        before = elevation.copy()
        report = force(elevation, land, rivers, **kwargs)
        assert np.all(elevation <= before)
        assert elevation[land].min() >= 0.0
        assert report["max_cut_anywhere_m"] <= author_rivers.MAX_CUT_M
        if protection is not None:
            np.testing.assert_array_equal(elevation[mask], before[mask])
        reports.append(report)
        return report

    monkeypatch.setattr(author_rivers, "force_channels", observe_cut)
    ctx = SimpleNamespace(cfg=cfg, grid=grid, seed=cfg.seed, out_dir=str(tmp_path),
        overrides_data={}, terrain_protection=protection, previous_summary={},
        names_before=None, name_continuity=False, step=lambda *_a, **_k: None,
        prog=Progress(FULL_PIPELINE, None), local_paths={}, emit_preview=None,
        generation=mode == "generation", story_cfg=story_config(cfg))
    ctx.story_seed = ctx.story_cfg.seed
    terrain = _simulate_terrain(ctx)
    if mode == "as_supplied":
        assert reports == [], "supplied heights must suppress river carving"
        # Numeric imports convert to the canonical float32 heightfield.
        np.testing.assert_array_equal(terrain.elev, source.astype(np.float32))
    else:
        assert len(reports) == 1 and reports[0]["forced"]
        assert reports[0]["bounded_cells"] > 0
        assert not reports[0]["descends_everywhere"]
    if protection is not None:
        np.testing.assert_array_equal(terrain.elev[mask], source[mask])
    np.testing.assert_array_equal(terrain.elev, terrain.clim.elev)
    np.testing.assert_array_equal(terrain.hyd.precip, terrain.clim.precip_annual)
    assert terrain.hyd.rivers

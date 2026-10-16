"""Rivers read off an imported map, and held as river lines in the world built on it.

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

from world import import_workshop as iw, map_rivers, recipe_rivers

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



def test_simulated_rivers_are_recorded_but_never_held(tmp_path):
    """The lines are kept so the world can measure itself against them."""
    recipe = {"map_rivers": {"enabled": True, "mode": "generated", "count": 1,
                             "rivers": [{"cells": 20,
                                         "points": [[0.2, 0.3], [0.4, 0.5]]}]}}
    path = tmp_path / "terrain_import_recipe.json"
    path.write_text(json.dumps(recipe), encoding="utf-8")
    rivers = recipe_rivers.recorded(str(tmp_path))
    assert len(rivers) == 1 and rivers[0]["forced"] is False
    # None is handed to the world as a river line.
    assert recipe_rivers.pending(str(tmp_path)) == []
    # Choosing to keep them hands them over.
    recipe["map_rivers"]["mode"] = "author"
    path.write_text(json.dumps(recipe), encoding="utf-8")
    (line,) = recipe_rivers.pending(str(tmp_path))
    assert line["id"] == "edit_map_river_001" and line["origin"] == "imported-map"
    assert recipe_rivers.recorded(str(tmp_path))[0]["id"] == line["id"]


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
    assert "held as a river line" in forced["note"]
    assert forced["rivers"][0]["forced"] is True
    assert "nothing was cut" in simulated["note"]
    assert "measurement rather than a promise" in simulated["note"]
    assert simulated["rivers"][0]["forced"] is False
    assert "both kinds" in mixed["note"]
    # The measurement itself is the same either way: only its meaning differs.
    assert forced["followed_share"] == simulated["followed_share"]


# ---------------------------------------------------------------------------
# Author rivers become river lines (world/recipe_rivers.py)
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


def test_imported_and_drawn_rivers_arrive_as_one_list(tmp_path):
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({
        "drawn_canvas": {"rivers": [{"points": [[0, 0], [10, 10]]}]},
        "map_rivers": {"enabled": True, "count": 1, "rivers": [
            {"cells": 20, "points": [[0.2, 0.3], [0.4, 0.5]]}]},
    }), encoding="utf-8")
    rivers = recipe_rivers.recorded(str(tmp_path))
    assert [river["origin"] for river in rivers] == ["blank_canvas", "imported-map"]
    assert [river["id"] for river in recipe_rivers.pending(str(tmp_path))] == [
        "edit_canvas_river_001", "edit_map_river_001"]
    # A reading the author switched off is not carried into the world.
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({
        "map_rivers": {"enabled": False, "count": 1, "rivers": [
            {"cells": 20, "points": [[0.2, 0.3], [0.4, 0.5]]}]},
    }), encoding="utf-8")
    assert recipe_rivers.recorded(str(tmp_path)) == []
    assert recipe_rivers.pending(str(tmp_path)) == []


def test_a_drawing_chooses_whose_rivers_its_world_gets_too(tmp_path):
    """The canvas answer reaches generation by the same road the map's does."""
    drawn = {"rivers": [{"points": [[-10.0, 5.0], [0.0, 0.0]]}]}
    path = tmp_path / "terrain_import_recipe.json"
    # A drawing made before the choice existed kept its rivers, so that is
    # the answer it keeps.
    path.write_text(json.dumps({"drawn_canvas": drawn}), encoding="utf-8")
    assert len(recipe_rivers.pending(str(tmp_path))) == 1
    for mode, held in (("author", 1), ("generated", 0)):
        path.write_text(json.dumps({"drawn_canvas": {**drawn, "rivers_mode": mode}}),
                        encoding="utf-8")
        assert len(recipe_rivers.recorded(str(tmp_path))) == 1
        assert len(recipe_rivers.pending(str(tmp_path))) == held


def test_a_drawing_and_a_map_may_answer_differently_in_one_world(tmp_path):
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({
        "drawn_canvas": {"rivers_mode": "generated",
                         "rivers": [{"points": [[-10.0, 5.0], [0.0, 0.0]]}]},
        "map_rivers": {"enabled": True, "mode": "author", "count": 1,
                       "rivers": [{"cells": 8, "points": [[0.2, 0.3], [0.4, 0.5]]}]},
    }), encoding="utf-8")
    rivers = recipe_rivers.recorded(str(tmp_path))
    assert {(river["origin"], river["forced"]) for river in rivers} == {
        ("blank_canvas", False), ("imported-map", True)}
    assert [river["origin"] for river in recipe_rivers.pending(str(tmp_path))] \
        == ["imported-map"]


def test_author_rivers_become_river_lines_once(tmp_path):
    """Handed over as the River line tool's records, and not again after the
    author deletes one."""
    from world.river_inclusion import is_line
    from world.river_lines import clean_points
    elevation, _land = _slope()
    height, width = elevation.shape
    path = tmp_path / "terrain_import_recipe.json"
    path.write_text(json.dumps({"drawn_canvas": {
        "source": "geojson", "rivers_mode": "author",
        "rivers": _line_across(height, width)}}), encoding="utf-8")
    edits, added = recipe_rivers.adopt(str(tmp_path), {})
    (line,) = added
    assert is_line(line) and recipe_rivers.is_recipe_river(line)
    assert line["id"] == "edit_geojson_river_001" and line["origin"] == "geojson"
    assert line["feature_name"] == "River 1 from your imported GeoJSON"
    assert clean_points(line["points"]) == line["points"]
    assert [row["id"] for row in edits["feature_removals"]] == [line["id"]]
    assert "River line tool" in recipe_rivers.describe(added)
    # A second build before the commit does not add it twice.
    again, more = recipe_rivers.adopt(str(tmp_path), edits)
    assert more == [] and again["feature_removals"] == edits["feature_removals"]
    # Once handed over, a line the author deletes stays deleted.
    recipe_rivers.mark_adopted(str(tmp_path))
    assert json.loads(path.read_text())["drawn_canvas"]["rivers_adopted"] is True
    assert recipe_rivers.adopt(str(tmp_path), {})[1] == []
    # It stays a record the world is measured against.
    assert recipe_rivers.recorded(str(tmp_path))[0]["forced"] is True


def test_ground_kept_as_supplied_holds_no_line(tmp_path):
    elevation, _land = _slope()
    height, width = elevation.shape
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({"drawn_canvas": {
        "rivers_mode": "author", "rivers": _line_across(height, width)}}))
    assert recipe_rivers.adopt(str(tmp_path), {}, ground_kept=True)[1] == []
    (river,) = recipe_rivers.recorded(str(tmp_path), ground_kept=True)
    assert river["forced"] is False and river["ground_kept"] is True


def test_a_deleted_line_is_measured_as_a_record(tmp_path):
    from types import SimpleNamespace
    from world.drawn_rivers import evaluate_from_recipe
    elevation, land = _slope()
    height, width = elevation.shape
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({"drawn_canvas": {
        "rivers_mode": "author", "rivers": _line_across(height, width)}}))
    (line,) = recipe_rivers.pending(str(tmp_path))
    channel = np.zeros(land.shape, dtype=bool)
    channel[24, 4:88] = True
    hydrology = SimpleNamespace(is_river=channel, lake=None)
    held = evaluate_from_recipe(str(tmp_path), hydrology, edits=[line])
    assert held["rivers"][0]["forced"] is True and "held as a river line" in held["note"]
    gone = evaluate_from_recipe(str(tmp_path), hydrology, edits=[])
    assert gone["rivers"][0]["forced"] is False
    off = evaluate_from_recipe(str(tmp_path), hydrology, edits=[{**line, "enabled": False}])
    assert off["rivers"][0]["forced"] is False
    assert held["followed_share"] == gone["followed_share"] > 0.9


def test_every_build_hands_the_rivers_over_and_nothing_cuts_trenches():
    # Measured on 2026-09-25: one rebuild of an imported world with a drawn
    # river dropped its channel, because only the first build cut it. Now
    # both builds hand the rivers to the edits, and the edits hold them.
    import inspect
    from world import override
    for function in (override.generate_world, override._resimulate_with_overrides):
        source = inspect.getsource(function)
        assert "recipe_rivers.adopt(" in source and "recipe_rivers.mark_adopted(" in source
    assert "force_channels" not in inspect.getsource(override)
    with pytest.raises(ImportError):
        __import__("world.author_rivers")


@pytest.mark.parametrize("mode", ["generation", "as_supplied"])
def test_production_import_holds_author_rivers_as_lines(tmp_path, mode):
    from dataclasses import replace
    from types import SimpleNamespace
    from world.config import CONFIG
    from world.generation_policy import story_config
    from world.override import _simulate_terrain
    from world.progress import FULL_PIPELINE, Progress
    from world.sphere import Grid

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
                  erosion_passes=2, glaciation_enabled=False)
    edits, added = recipe_rivers.adopt(str(tmp_path), {},
                                       ground_kept=mode == "as_supplied")
    grid = Grid(width, height, cfg.radius_km)
    ctx = SimpleNamespace(cfg=cfg, grid=grid, seed=cfg.seed, out_dir=str(tmp_path),
        overrides_data=edits, terrain_protection=None, previous_summary={},
        names_before=None, name_continuity=False, step=lambda *_a, **_k: None,
        prog=Progress(FULL_PIPELINE, None), local_paths={}, emit_preview=None,
        generation=mode == "generation", story_cfg=story_config(cfg))
    ctx.story_seed = ctx.story_cfg.seed
    terrain = _simulate_terrain(ctx)
    rows = terrain.feature_edit_report["hydrology"]
    if mode == "as_supplied":
        assert added == [] and rows == []
        np.testing.assert_array_equal(terrain.elev, source.astype(np.float32))
        report = json.loads((tmp_path / "terrain_import.json").read_text())
        assert report["drawn_rivers"]["rivers"][0]["forced"] is False
    else:
        (row,) = rows
        assert row["id"] == "edit_geojson_river_001" and row["routed_cells"] > 0
        assert row["valley_cut_m"]["max"] > 0.
        report = json.loads((tmp_path / "terrain_import.json").read_text())
        assert report["drawn_rivers"]["rivers"][0]["forced"] is True
        assert "forced_rivers" not in report
    np.testing.assert_array_equal(terrain.elev, terrain.clim.elev)
    assert terrain.hyd.rivers

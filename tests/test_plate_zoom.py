"""Closer looks at an atlas plate: levels, blocks and the cells they show
(world/plate_zoom.py), and the browser's copy of the same arithmetic
(web/atlas-plate-zoom.js)."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from world import plate_zoom as pz
from world.atlas import plate_window
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

# A continent plate: 3,600 px over 300 x 200 cells.
FIELD = pz.PlateField(3600, 2400, (100.0, 300.0, 400.0, 700.0), 2)


def test_levels_double_the_cells_until_they_reach_the_finest_size():
    assert pz.deepest_level(3.3, pz.ATLAS_CELL_PX) == 4
    assert pz.deepest_level(12.0, pz.ATLAS_CELL_PX) == 2
    assert pz.deepest_level(40.0, pz.ATLAS_CELL_PX) == 1
    # Every plate gets one closer level, for its stamps and names.
    assert pz.deepest_level(90.0, pz.ATLAS_CELL_PX) == 1
    assert pz.deepest_level(90.0, None) == pz.MAX_LEVEL


def test_a_block_is_whole_tiles_and_never_more_than_its_level():
    assert pz.level_size(FIELD, 2) == (14400, 9600)
    assert pz.block_size(FIELD, 1, 2600, 1500) == (3072, 1536)
    assert pz.block_size(FIELD, 1, 300, 200) == (pz.MIN_BLOCK_PX, pz.MIN_BLOCK_PX)
    assert pz.block_size(FIELD, 1, 9000, 9000) == (pz.MAX_BLOCK_PX, pz.MAX_BLOCK_PX)
    small = pz.PlateField(1200, 600, (0.0, 90.0, 0.0, 180.0), 3)
    # Level 1 of a small plate is narrower than the largest block.
    assert pz.block_size(small, 1, 5000, 5000) == (2400, 1200)


def test_a_block_sits_on_the_tile_lattice_inside_its_level():
    size = (3072, 1536)
    x, y = pz.block_origin(FIELD, 1, size, 3600, 2400)
    assert (x % pz.TILE_PX, y % pz.TILE_PX) == (0, 0)
    assert abs(x + size[0] / 2 - 3600) <= pz.TILE_PX / 2
    # Against the far edge it is pushed back inside, off the lattice.
    x, y = pz.block_origin(FIELD, 1, size, 7190, 4790)
    assert (x + size[0], y + size[1]) == pz.level_size(FIELD, 1)
    assert pz.block_origin(FIELD, 1, size, -50, -50) == (0, 0)


def test_only_blocks_the_lattice_could_give_are_drawn():
    pz.check_block(FIELD, 1, 1024, 512, 3072, 1536)
    pz.check_block(FIELD, 1, 7200 - 3072, 4800 - 1536, 3072, 1536)
    for bad in ((3, 0, 0, 1024, 1024), (1, 100, 0, 1024, 1024), (1, 0, 0, 1000, 1024),
                (1, 7168, 0, 1024, 1024), (1, 0, 0, 8192, 1024), (0, 0, 0, 1024, 1024)):
        with pytest.raises(ValueError):
            pz.check_block(FIELD, *bad)


def test_a_block_shows_its_share_of_the_plates_cells():
    r0, r1, c0, c1 = pz.block_cells(FIELD, 1, 1024, 512, 3072, 1536)
    # Level 1 draws 24 px a cell (12 on the plate).
    assert (r0, r1, c0, c1) == pytest.approx((100 + 512 / 24, 100 + 2048 / 24,
                                               400 + 1024 / 24, 400 + 4096 / 24))
    whole = pz.enclosing((r0, r1, c0, c1), 720, 1440)
    assert whole == (121, 186, 442, 571)
    picture = ((whole[3] - whole[2]) * 24, (whole[1] - whole[0]) * 24)
    left, top, right, bottom = pz.crop_box((r0, r1, c0, c1), whole, picture)
    assert (right - left, bottom - top) == pytest.approx((3072, 1536))
    assert left >= 0 and top >= 0
    # A picture a pixel short on one side still holds the box.
    box = pz.crop_box((r0, r1, c0, c1), whole, (picture[0], picture[1] - 1))
    assert box[3] <= picture[1] - 1


def test_whole_cells_are_at_least_two_and_stay_on_the_grid():
    assert pz.enclosing((10.2, 10.4, 5.5, 5.6), 20, 40) == (10, 12, 5, 7)
    assert pz.enclosing((19.5, 19.9, 39.1, 39.9), 20, 40) == (18, 20, 38, 40)
    # A world that runs on round may count past its last column.
    assert pz.enclosing((0.0, 4.0, 38.5, 42.5), 20, None) == (0, 4, 38, 43)


def test_the_region_asked_for_is_the_cells_the_renderer_draws():
    grid = Grid(1440, 720, 6371.0)
    for whole in ((121, 186, 442, 571), (0, 720, 0, 1440), (700, 720, 1430, 1440),
                  (300, 302, 1435, 1450)):
        assert plate_window(grid, pz._cells_region(grid, whole)) == whole


def _node(script):
    module = (ROOT / "web" / "atlas-plate-zoom.js").as_posix()
    source = textwrap.dedent(f"""
        const zoom = require({json.dumps(module)});
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required for the viewer's arithmetic")
def test_the_viewer_asks_for_the_blocks_the_server_draws():
    info = {**FIELD.as_dict()}
    cases = [(1, 2600, 1500, 3600, 2400), (2, 900, 700, 8000, 100), (1, 300, 200, 7190, 4790)]
    result = _node(f"""
      const info = {json.dumps(info)};
      return {json.dumps(cases)}.map(([level, w, h, cx, cy]) => {{
        const size = zoom.blockSize(info, level, w, h);
        return [size, zoom.blockOrigin(info, level, size, cx, cy)];
      }});
    """)
    for (level, w, h, cx, cy), (size, origin) in zip(cases, result):
        expected = pz.block_size(FIELD, level, w, h)
        assert tuple(size) == expected
        assert tuple(origin) == pz.block_origin(FIELD, level, expected, cx, cy)


@pytest.mark.skipif(NODE is None, reason="node is required for the viewer's arithmetic")
def test_the_viewer_picks_a_level_once_the_plates_pixels_would_show():
    info = FIELD.as_dict()
    result = _node(f"""
      const info = {json.dumps(info)};
      const view = {{left: 1000, top: 800, right: 2300, bottom: 1550}};
      const block = zoom.blockFor(info, 1.6, view);
      return {{
        levels: [0.6, 1.0, 1.2, 1.3, 2.6, 5.5, 40].map(scale => zoom.levelFor(info, scale)),
        none: zoom.levelFor({{levels: 0}}, 4),
        block, holds: zoom.holds(block, view, info),
        away: zoom.holds(block, {{left: 3000, top: 0, right: 3600, bottom: 400}}, info),
        sheet: zoom.sourceOf('/api/worlds/w1/file/plates/03-the-north.webp?v=2'),
        absolute: zoom.sourceOf('http://127.0.0.1:8143/api/worlds/w1/file/plates/03-the-north.webp'),
        region: zoom.sourceOf('/api/worlds/w1/region-atlas/plate?region=rabc&level=fine&id=d2&rev=9'),
        plan: zoom.sourceOf('/api/worlds/w1/file/city_plans/7.webp'),
      }};
    """)
    assert result["levels"] == [0, 0, 1, 1, 2, 2, 2]
    assert result["none"] == 0
    block = result["block"]
    assert block["level"] == 1 and pz.check_block(FIELD, 1, block["x"], block["y"],
                                                  block["w"], block["h"]) is None
    assert result["holds"] is True and result["away"] is False
    assert result["sheet"] == {"world": "w1", "query": "path=plates%2F03-the-north.webp"}
    assert result["absolute"] == result["sheet"]
    assert result["region"] == {"world": "w1", "query": "region=rabc&level=fine&id=d2"}
    assert result["plan"] is None


def test_a_sheet_without_closer_looks_says_so_without_failing(tmp_path):
    from studio_routes.plate_zoom_reads import get_plate_zoom, get_plate_zoom_block
    for asked in ({"path": ["plates/01-north.webp"]}, {"path": ["city_plans/7.webp"]}):
        answer = get_plate_zoom("w1", str(tmp_path), asked, {})
        assert answer.status == 200 and answer.body["levels"] == 0
    # A block of it is refused rather than drawn.
    answer = get_plate_zoom_block("w1", str(tmp_path), {"path": ["city_plans/7.webp"], "zoom": ["1"]}, {})
    assert answer.status == 404 and answer.body["levels"] == 0


# ---------------------------------------------------------------------------
# A curved world sheet's closer looks
# ---------------------------------------------------------------------------

# A whole Equal Earth world sheet, 1,440 px over a 360 x 180 world.
CURVED = pz.PlateField(1440, 720, (0.0, 180.0, 0.0, 360.0), 4, "equal-earth", (180, 360))


def test_a_curved_sheets_pixels_find_their_ground_and_back():
    import numpy as np
    sheet = pz.CurvedSheet(CURVED)
    rows, cols = np.array([30.0, 90.0, 150.0, 170.5]), np.array([20.0, 180.0, 300.0, 359.0])
    x, y = sheet.plate_at(rows, cols)
    back_rows, back_cols, valid = sheet.ground_at(x, y)
    assert valid.all()
    assert back_rows == pytest.approx(rows, abs=1e-6)
    assert back_cols == pytest.approx(cols, abs=1e-6)
    # The sheet's corners are paper, not world.
    assert not sheet.ground_at(np.array([2.0, 1438.0]), np.array([2.0, 717.0]))[2].any()
    # The middle of the sheet is the equator on the prime meridian.
    assert sheet.at(720.0, 360.0) == pytest.approx((0.0, 0.0), abs=1e-6)
    assert sheet.at(1.0, 1.0) is None
    assert CURVED.as_dict()["projection"] == "equal-earth" and CURVED.curved
    assert not FIELD.curved


def test_a_curved_block_is_painted_on_the_cells_under_it_finely_enough():
    import numpy as np
    # Level 2 (5,760 px across), a block over western Europe's latitudes.
    look = pz.CurvedBlock(pz.CurvedSheet(CURVED), 2, 2560, 512, 1024, 1024)
    whole, cell_px = look.plan()
    centre_row, centre_col, valid = look.ground_at(512.0, 512.0)
    assert bool(valid)
    top, bottom, left, right = whole
    assert top <= centre_row <= bottom and left <= centre_col <= right
    # A saved cell is 16 px on the level near the equator; the curve asks a
    # little more where it squeezes the cells, never less.
    assert 14.0 <= cell_px <= 40.0
    assert max(bottom - top, right - left) * cell_px <= pz.CURVED_PX
    # A block of paper beyond the world's edge shows nothing.
    assert pz.CurvedBlock(pz.CurvedSheet(CURVED), 4, 0, 0, 1024, 1024).plan() is None


def test_a_curved_block_lays_its_painted_cells_onto_the_curve():
    import numpy as np
    from PIL import Image
    look = pz.CurvedBlock(pz.CurvedSheet(CURVED), 1, 0, 256, 1024, 1024)
    look.whole, cell_px = look.plan()
    top, bottom, left, right = look.whole
    # Each saved cell painted its own colour: red its column, green its row.
    rows, cols = bottom - top, right - left
    cells = np.zeros((rows, cols, 3), np.uint8)
    cells[..., 0] = (np.arange(left, right) % 256)[None, :]
    cells[..., 1] = (np.arange(top, bottom) % 256)[:, None]
    picture = Image.fromarray(cells, "RGB").resize((cols * 8, rows * 8), Image.NEAREST)
    block = np.asarray(look.image(picture))
    assert block.shape == (1024, 1024, 3)
    # The far west of the sheet's top is paper; the world shows its own cell.
    assert tuple(block[2, 2]) == pz.PAPER
    row, col, valid = look.ground_at(800.5, 600.5)
    assert bool(valid)
    red, green = int(block[600, 800, 0]), int(block[600, 800, 1])
    assert abs(red - int(col) % 256) <= 1 and abs(green - int(row) % 256) <= 1
    # Names are set where their cells lie on the block.
    xy, (lookup_rows, lookup_cols, held), ppc = look.label_frame(top, bottom, left, right)
    x, y = xy(row - 0.5, col - 0.5)
    assert (x, y) == pytest.approx((800.5, 600.5), abs=1e-3)
    assert held.any() and ppc >= 1.0


def test_a_plates_own_edits_letter_its_closer_looks_where_they_stand(tmp_path):
    from world import atlas_label_edits as ale
    ale.save(str(tmp_path), {
        "categories": {"river": {"size": 1.2}},
        "plates": {"00-world": {"labels": {
            "cities:C1": {"xy": [0.5, 0.5], "angle": 15.0},
            "rivers:R2": {"hidden": True},
            "realms:C3": {"at": [10.0, 20.0]}}},
                   "01-elsewhere": {"labels": {"cities:C9": {"hidden": True}}}}})
    record = {"path": "plates/00-world.webp", "kind": "world"}
    edits = pz.look_edits(str(tmp_path), record, CURVED)
    # A name put at a share of the curved sheet stands where that share
    # shows the world: the equator on the prime meridian.
    assert edits.label("cities:C1")["at"] == pytest.approx([0.0, 0.0], abs=1e-4)
    assert "xy" not in edits.label("cities:C1") and edits.label("cities:C1")["angle"] == 15.0
    assert edits.hidden("river", "rivers:R2") and edits.size("river") == 1.2
    assert edits.label("realms:C3")["at"] == [10.0, 20.0]
    # Another plate's edits stay its own.
    assert not edits.hidden("city", "cities:C9")
    flat = pz.look_edits(str(tmp_path), record, FIELD)
    assert flat.label("cities:C1")["xy"] == [0.5, 0.5]


def test_a_closer_looks_names_are_given_in_the_plates_pixels():
    audit = {"labels": [{"ref": "cities:C1", "text": "Ost", "box": [100.0, 200.0, 140.0, 220.0]},
                        {"ref": "cities:C2", "text": "Far", "box": [5000.0, 0.0, 5040.0, 10.0]}],
             "hidden_labels": [{"ref": "rivers:R1", "text": "Iss", "at": [20.0, 40.0]}],
             "unplaced_labels": []}
    # A level-2 block at (1024, 512): a block pixel is a quarter plate pixel.
    to_plate = lambda x, y: ((1024 + x) / 4.0, (512 + y) / 4.0)
    shown = pz.look_labels(audit, to_plate, (256.0, 128.0, 512.0, 384.0))
    assert [row["ref"] for row in shown["labels"]] == ["cities:C1"]
    assert shown["labels"][0]["box"] == [281.0, 178.0, 291.0, 183.0]
    assert shown["hidden_labels"][0]["at"] == [261.0, 138.0]
    assert pz.look_labels(None, to_plate, (0, 0, 1, 1)) == {
        "labels": [], "hidden_labels": [], "unplaced_labels": []}


def test_a_missing_plates_closer_look_names_are_refused(tmp_path):
    from studio_routes.plate_zoom_reads import get_plate_zoom_labels
    answer = get_plate_zoom_labels("w1", str(tmp_path), {"path": ["city_plans/7.webp"]}, {})
    assert answer.status == 404 and answer.body["levels"] == 0


def test_a_curved_sheets_closer_look_is_drawn_onto_its_curve_with_the_plates_edits():
    import numpy as np
    from dataclasses import replace
    from tests.test_atlas_stage_parity import _rich_plate_inputs
    from world import atlas
    from world.atlas_label_edits import PlateEdits

    (grid, cfg, elevation, land, hydrology, biome, canopy, civ, settle, fantasy,
     tectonics, names) = _rich_plate_inputs()
    field = pz.PlateField(720, 360, (0.0, 36.0, 0.0, 72.0), 4, "equal-earth", (36, 72))
    look = pz.CurvedBlock(pz.CurvedSheet(field), 1, 0, 0, 1024, 720)
    look.whole, cell_px = look.plan()
    # Westmark moved to 20 N 10 W on the plate.
    edits = PlateEdits({"plates": {"p": {"labels": {"realms:C1": {"at": [20.0, -10.0]}}}}}, "p")
    target = "zoom:curved-test"
    picture = atlas.render_atlas(
        grid, replace(cfg, atlas_margin=False), elevation, land, hydrology, biome, canopy,
        target, civ=civ, fantasy=fantasy, settle=settle, tec=tectonics, names=names,
        region=pz._cells_region(grid, look.whole),
        width_px=int(round((look.whole[3] - look.whole[2]) * cell_px)), seed=3,
        source_grid_limit=False, furniture=False, projection="equirectangular",
        label_edits=edits, warp=look)
    audit = atlas.PLATE_AUDITS.pop(target)
    assert picture.size == (1024, 720)
    # The sheet's north-western corner is paper beyond the world's edge.
    assert tuple(np.asarray(picture)[3, 3]) == pz.PAPER
    moved = next(row for row in audit["labels"] if row["ref"] == "realms:C1")
    x, y = look.block_at((90.0 - 20.0) / 180.0 * 36, (-10.0 + 180.0) / 360.0 * 72)
    box = moved["box"]
    assert abs((box[0] + box[2]) / 2 - float(x)) < 2 and abs((box[1] + box[3]) / 2 - float(y)) < 2

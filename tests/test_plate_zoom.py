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

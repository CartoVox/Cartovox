"""A scene canvas may be any whole-number ratio between 1:2 and 2:1."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world import map_scene

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("canvas,parts", [("wide", (2, 1)), ("tall", (1, 2)), ("16:9", (16, 9)),
                                          ("4:3", (4, 3)), ("9:16", (9, 16)), ("2:1", (2, 1)), ("1:2", (1, 2))])
def test_named_and_ratio_canvases_resolve(canvas, parts):
    assert map_scene.ratio(canvas) == parts
    assert map_scene.clean({"canvas": canvas})["canvas"] == canvas


@pytest.mark.parametrize("canvas", ["5:1", "1:5", "16x9", "0:3", "3:0", "100:99", "", "cinema", 16])
def test_ratios_outside_the_range_or_malformed_are_refused(canvas):
    with pytest.raises(ValueError):
        map_scene.clean({"canvas": canvas})


def test_a_ratio_canvas_sets_the_rendered_proportions():
    assert map_scene.dimensions({"canvas": "16:9"}, 1600) == (1600, 900)
    assert map_scene.dimensions({"canvas": "9:16"}, 1600) == (900, 1600)
    assert map_scene.dimensions({"canvas": "wide"}, 1600) == (1600, 800)


def test_the_browser_accepts_exactly_what_the_server_does():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    cases = ["wide", "16:9", "4:3", "9:16", "5:1", "16x9", "0:3", "100:99", "cinema"]
    script = f"""
      const scenes=require({json.dumps((ROOT / 'web' / 'render-scenes.js').as_posix())});
      const out={{}};
      for(const c of {json.dumps(cases)}){{try{{out[c]=scenes.ratio(c);}}catch(e){{out[c]=null;}}}}
      process.stdout.write(JSON.stringify(out));
    """
    browser = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    for case in cases:
        try:
            server = list(map_scene.ratio(case))
        except ValueError:
            server = None
        assert browser[case] == server, case

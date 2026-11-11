"""Scene lights stop at walls and closed doors, in the editor, the picture and the SVG."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world import map_lighting
from world.map_objects import DEFAULT

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")


def _item(**values):
    return {**DEFAULT, **values}


# A wall across the middle of a 1000 x 500 sheet, with a gap at x 450-550.
LEFT = _item(kind="path", points=[[-1, 0], [1, 0]], x=22.5, y=50, size=45, height=10)
RIGHT = _item(kind="path", points=[[-1, 0], [1, 0]], x=77.5, y=50, size=45, height=10)


def _door(state):
    return _item(kind="door", x=50, y=50 - .89 * 50 / 5, size=10, door_state=state)


def _appearance(objects, lights):
    return {"scene": {"unit": "ft", "level": 0}, "objects": objects,
            "lighting": {**map_lighting.DEFAULT, "enabled": True, "darkness": .8,
                         "lights": [{**map_lighting.LIGHT_DEFAULT, "id": f"l{index}", **light}
                                    for index, light in enumerate(lights)]}}


def _render(appearance, width=1000, height=500):
    plan = {"appearance": appearance, "resolution": {"width": width, "height": height}}
    return map_lighting.render(SimpleNamespace(plan=plan, origin=(0, 0), size=(width, height)))


def test_a_light_does_not_reach_past_a_wall():
    lights = [{"x": 30, "y": 40, "radius": 20, "softness": 0, "intensity": 1}]
    open_room = _render(_appearance([], lights))
    walled = _render(_appearance([LEFT, RIGHT], lights))
    # Above the wall the light falls as before; below it the dark stays dark.
    assert walled[150, 300, 3] == open_room[150, 300, 3] < 100
    assert open_room[300, 300, 3] < 100
    assert walled[300, 300, 3] == round(.8 * 255)


def test_an_open_door_lets_light_through_and_a_closed_one_does_not():
    lights = [{"x": 50, "y": 40, "radius": 20, "softness": 0, "intensity": 1}]
    below = (300, 500)
    gap = _render(_appearance([LEFT, RIGHT], lights))
    closed = _render(_appearance([LEFT, RIGHT, _door("closed")], lights))
    opened = _render(_appearance([LEFT, RIGHT, _door("open")], lights))
    assert gap[below][3] < 100
    assert closed[below][3] == round(.8 * 255)
    assert opened[below][3] == gap[below][3]


def test_a_light_far_from_every_wall_reads_no_wall():
    segments = map_lighting.sight_segments(_appearance([LEFT, RIGHT], []), 1000, 500)
    assert len(segments) == 2
    assert map_lighting.reach(100, 50, 40, segments, 1000, 500) is None
    polygon = map_lighting.reach(300, 200, 100, segments, 1000, 500)
    assert polygon is not None and polygon[:, 1].max() <= 250 + 1e-6


def test_the_svg_overlay_clips_each_light_to_its_reach():
    appearance = _appearance([LEFT, RIGHT], [{"x": 30, "y": 40, "radius": 20}, {"x": 10, "y": 10, "radius": 3}])
    document = map_lighting.svg_document(appearance["lighting"], 1000, 500, appearance)
    assert document.count("<clipPath") == 1
    assert 'clip-path="url(#lighting-reach-0)"' in document


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_editor_and_the_picture_cut_the_same_shadow():
    script = """
      const sight=require(process.argv[1]),data=JSON.parse(process.argv[2]);
      const walls=sight.blockers(data.items,{height:500,unit:'ft'});
      process.stdout.write(JSON.stringify(sight.lit(300,200,100,walls,1000,500)));
    """
    payload = json.dumps({"items": [LEFT, RIGHT, _door("closed")]})
    result = subprocess.run([NODE, "-e", script, str(WEB / "render-sight.js"), payload],
                            capture_output=True, text=True, check=True)
    browser = np.asarray(json.loads(result.stdout))
    segments = map_lighting.sight_segments(_appearance([LEFT, RIGHT, _door("closed")], []), 1000, 500)
    server = map_lighting.reach(300, 200, 100, segments, 1000, 500)
    assert browser.shape == server.shape
    assert np.allclose(browser, server, atol=1e-6)


def test_a_big_dungeon_lights_quickly():
    import time
    # A 40 x 20 grid of wall stubs: 800 walls, 32 lights.
    walls = [_item(kind="path", points=[[-1, 0], [1, 0]], x=1 + col * 2.5, y=2 + row * 5, size=1.5, height=10)
             for row in range(20) for col in range(40)]
    lights = [{"x": 5 + (index % 8) * 12, "y": 10 + (index // 8) * 22, "radius": 8} for index in range(32)]
    started = time.perf_counter()
    _render(_appearance(walls, lights), width=1000, height=500)
    assert time.perf_counter() - started < 5

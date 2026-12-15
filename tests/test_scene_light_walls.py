"""Scene lights stop at walls and closed doors, in the editor, the picture and the SVG."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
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


def test_all_256_lights_render_in_one_tile_under_two_seconds():
    lights = [{"x": (i % 16 + .5) * 6.25, "y": (i // 16 + .5) * 6.25,
               "radius": 3, "intensity": 1} for i in range(256)]
    appearance = _appearance([LEFT, RIGHT, _door("closed")], lights)
    start = time.perf_counter()
    pixels = _render(appearance, width=512, height=512)
    elapsed = time.perf_counter() - start
    # Sample every lamp including the last one, plus an unlit corner.
    assert pixels[16::32, 16::32, 3].max() < 100
    assert pixels[0, 0, 3] == round(.8 * 255)
    assert elapsed < 2, elapsed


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


def test_clipped_lamp_footprints_match_full_window_compositing(monkeypatch):
    # Offset crop, overlapping colours, soft and hard shadows, an empty
    # intersection, and a lamp smaller than one pixel.
    lights = [dict(x=x, y=y, radius=r, color=c, softness=s)
              for x, y, r, c, s in [(34, 51, 12, "#713cff", .73), (48, 44, 8, "#efd95a", 0),
                                     (40.25, 46.5, .02, "#00ffff", 1), (90, 75, 9, "#f66144", .5)]]
    plan = {"appearance": _appearance([LEFT, RIGHT, _door("closed")], lights),
            "resolution": {"width": 1000, "height": 500}}
    window = SimpleNamespace(plan=plan, origin=(287, 149), size=(218, 165))
    clipped = map_lighting.render(window)
    monkeypatch.setattr(map_lighting, "_footprint", lambda *_: (slice(0, 165), slice(0, 218)))
    np.testing.assert_array_equal(clipped, map_lighting.render(window))


def test_a_big_dungeon_lights_quickly():
    # A 40 x 20 grid of wall stubs: 800 walls, 256 overlapping lights.
    walls = [_item(kind="path", points=[[-1, 0], [1, 0]], x=1 + col * 2.5, y=2 + row * 5, size=1.5, height=10)
             for row in range(20) for col in range(40)]
    lights = [{"x": 3 + (i % 16) * 6, "y": 3 + (i // 16) * 6, "radius": 8} for i in range(256)]
    started = time.perf_counter()
    _render(_appearance(walls, lights), width=1000, height=500)
    assert time.perf_counter() - started < 2


@pytest.mark.skipif(not NODE, reason="node is required")
def test_soft_light_and_glow_share_the_five_ray_fans_even_on_a_smart_wall():
    wall = _item(id="house", kind="path", points=[[-1, 0], [1, 0]], size=90, height=10,
                 wall={"thickness_ft": 2, "openings": [{"kind": "door", "start": .45, "end": .55}]})
    appearance = _appearance([wall], [{"x": 50, "y": 40, "radius": 20, "softness": .8}])
    script = """
      const light=require(process.argv[1]+'/render-lighting.js'), sight=require(process.argv[1]+'/render-sight.js');
      const a=JSON.parse(process.argv[2]), segments=sight.blockers(a.objects,{height:500});
      const reach=(x,y,r)=>sight.lit(x,y,r,segments,1000,500);
      const rows=[],svg=(name,attrs)=>{rows.push({name,...attrs});return attrs;};
      light.render(svg,{}, {},a.lighting,500,{reach});
      const discs=rows.filter(r=>r.name==='circle');
      const result=light.coverage(a.lighting.lights[0],reach,500);
      console.log(JSON.stringify({discs,...result}));
    """
    editor = json.loads(subprocess.check_output([NODE, "-e", script, str(WEB), json.dumps(appearance)]))
    assert len(editor["discs"]) == 2
    for disc in editor["discs"]:
        assert disc["clip-path"] == "url(#preview-lighting-reach-0)"
        assert disc["mask"] == "url(#preview-lighting-penumbra-0)"
    segments = map_lighting.sight_segments(appearance, 1000, 500)
    centre, samples = map_lighting._coverage(appearance["lighting"]["lights"][0], segments, 1000, 500)
    assert len(samples) == 4
    np.testing.assert_allclose(editor["polygon"], centre, atol=1e-6)
    for actual, expected in zip(editor["samples"], samples, strict=True):
        np.testing.assert_allclose(actual, expected, atol=1e-6)
    overlay = map_lighting.svg_document(appearance["lighting"], 1000, 500, appearance)
    assert overlay.count('clip-path="url(#lighting-reach-0)"') == 2
    assert overlay.count('mask="url(#lighting-penumbra-0)"') == 2
    pixels = _render(appearance)
    assert pixels[315, 500, 3] < pixels[315, 630, 3] == round(.8 * 255)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_kit_brazier_has_one_light_and_static_exports_keep_its_temperature():
    appearance = _appearance([_item(kind="brazier", id="fire")], [])
    appearance["scene"].update(columns=20, cell_size=5)
    script = """
      const light=require(process.argv[1]+'/render-lighting.js'),a=JSON.parse(process.argv[2]);
      const spec=light.emitters(a.lighting,a);
      function animated(reduce){
        global.matchMedia=()=>({matches:reduce});
        const rows=[],svg=(name,attrs)=>{rows.push(name);return attrs;};
        light.render(svg,{}, {},a.lighting,500,{appearance:a});
        return rows.filter(k=>k==='animate').length;
      }
      console.log(JSON.stringify([spec,light.lightColor(spec.lights[0]),animated(false),animated(true)]));
    """
    browser, color, moving, reduced = json.loads(subprocess.check_output(
        [NODE, "-e", script, str(WEB), json.dumps(appearance)]))
    rig = appearance["lighting"]
    spec = map_lighting.emitters(rig, appearance)
    assert rig["lights"] == [] and spec == browser
    assert len(spec["lights"]) == 1 and spec["lights"][0]["radius"] == 25
    assert color == map_lighting.light_color(spec["lights"][0])
    assert moving == 2 and reduced == 0
    svg = map_lighting.svg_document(rig, 1000, 500, appearance)
    assert color in svg and 'animate' not in svg
    assert _render(appearance)[250, 500, 3] < 120
    appearance["objects"][0]["visible"] = False
    assert map_lighting.emitters(rig, appearance)["lights"] == []
    appearance["objects"][0]["visible"] = True
    assert map_lighting.emitters(spec, appearance) == spec


def test_overlapping_lamps_follow_svg_order_and_their_soft_edges_cross_tiles():
    # Two opaque cores in drawing order. Each warm wash is 24%, even where
    # two lamps coincide. The second lamp covers 24% of the first.
    lights = [dict(x=47.1, y=43, radius=21, softness=.65, intensity=1, color=c)
              for c in ("#ff0000", "#0000ff")]
    appearance = _appearance([LEFT, RIGHT], lights)
    sheet = _render(appearance)
    np.testing.assert_array_equal(sheet[215, 471], [110, 0, 145, 108])
    plan = {"appearance": appearance, "resolution": {"width": 1000, "height": 500}}
    tiles = [map_lighting.render(SimpleNamespace(plan=plan, origin=(x, 0), size=(500, 500))) for x in (0, 500)]
    np.testing.assert_array_equal(sheet, np.hstack(tiles))

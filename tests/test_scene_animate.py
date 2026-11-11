"""An animated battle map: what moves, the seamless loop, and its Foundry background."""
import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from test_vtt_export import _scene_appearance, _shape

ROOT = Path(__file__).resolve().parents[1]


def test_lamps_fire_stamps_and_water_are_what_moves():
    from world.vtt_export import scene_motion, scene_plan
    square = [[-1, -1], [1, -1], [1, 1], [-1, 1]]
    pool = _shape(id="pool", kind="polygon", name="Shallow water", points=square, x=25, y=50, size=5,
                  fill="#8cb7c2", texture="scene-texture-water")
    brazier = _shape(id="fire", kind="brazier", name="Brazier", x=60, y=40, size=1)
    hidden = _shape(id="cold", kind="campfire", name="Campfire", x=10, y=10, size=1, visible=False)
    lamp = {"id": "lamp", "name": "Lantern", "x": 50, "y": 25, "radius": 10, "intensity": .8,
            "softness": .7, "color": "#ffaa33"}
    motion = scene_motion(_scene_appearance([pool, brazier, hidden], [lamp], lighting=True))
    assert [(row["x"], row["y"]) for row in motion["flames"]] == [(50, 25), (60, 40)]
    (ring,) = motion["water"]
    xs = [point[0] for point in ring]
    assert min(xs) < 25 < max(xs) and all(0 <= point[1] <= 100 for point in ring)
    # With the lighting off its lamps are dark; the fire still burns.
    dark = scene_motion(_scene_appearance([brazier], [lamp], lighting=False))
    assert [row["color"] for row in dark["flames"]] == ["#ffb060"]
    assert scene_plan(_scene_appearance([brazier]))["animate"]["flames"]


def test_the_loop_is_seamless_and_the_plan_is_checked():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is needed for the animation module")
    script = r"""
      const animate = require(process.argv[1]);
      const assert = require('assert/strict');
      for (const t of [0, 1.3, 4.7, 7.99]) {
        const a = animate.flicker(t, 'lamp'), b = animate.flicker(t + animate.LOOP_SECONDS, 'lamp');
        assert.ok(Math.abs(a - b) < 1e-9, 'the loop must close');
        assert.ok(a > 0.8 && a < 1.2);
      }
      assert.notEqual(animate.flicker(1, 'a'), animate.flicker(1, 'b'));
      const plan = animate.validate({flames: [{x: 10, y: 20, radius: 5, color: '#ffaa33'}, {x: 'no', y: 1, radius: 1, color: '#000000'}],
        water: [[[0, 0], [10, 0], [10, 10]], [[0, 0], [1, 1]]]});
      assert.equal(plan.flames.length, 1);
      assert.equal(plan.water.length, 1);
      assert.deepEqual(animate.validate(undefined), {flames: [], water: []});
      console.log('passed');
    """
    result = subprocess.run([node, "-e", script, str(ROOT / "web" / "scene-animate.js")],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "passed"


def test_an_animated_map_is_the_foundry_scenes_background():
    from world.vtt_export import foundry_bundle, foundry_scene
    geojson = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[0, 0], [10, 0]]},
         "properties": {"kind": "wall"}}]}
    document = foundry_scene(geojson, name="Yard", extent=(0, 0, 10, 10))
    archive = zipfile.ZipFile(io.BytesIO(foundry_bundle(document, b"picture", "Yard", "scene-1", video=b"webm")))
    module_id = archive.namelist()[0].split("/", 1)[0]
    scene = json.loads(archive.read(f"{module_id}/content.json"))["scenes"][0]["document"]
    assert scene["background"]["src"].endswith(".webm")
    assert archive.read(scene["background"]["src"].removeprefix("modules/")) == b"webm"
    assert archive.read(scene["thumb"].removeprefix("modules/")) == b"picture"
    still = zipfile.ZipFile(io.BytesIO(foundry_bundle(document, b"picture", "Yard", "scene-1")))
    plain = json.loads(still.read(f"{module_id}/content.json"))["scenes"][0]["document"]
    assert plain["background"]["src"].endswith(".png") and "thumb" not in plain

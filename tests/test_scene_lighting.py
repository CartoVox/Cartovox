"""Portable scene lighting matches recipes, tiles, SVG and browser validation."""
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from world import cartography, map_lighting, render_studio as rs
from test_render_studio import world


def light(identifier="lamp", **values):
    return {**map_lighting.LIGHT_DEFAULT, "id": identifier, **values}


def rig(**values):
    return {**map_lighting.DEFAULT, "enabled": True, "lights": [light()], **values}


def test_old_appearance_gains_lighting_defaults_without_aliasing():
    first = cartography.clean_appearance({}, rs.LAYER_IDS)
    second = cartography.clean_appearance({}, rs.LAYER_IDS)
    assert first["lighting"] == map_lighting.DEFAULT
    first["lighting"]["lights"].append(light())
    assert second["lighting"]["lights"] == []


@pytest.mark.parametrize("value", [
    [], {"enabled": "yes"}, {"darkness": 1}, {"shade": "blue"},
    {"lights": None}, {"lights": [light("../lamp")]},
    {"lights": [light("same"), light("same")]},
    {"lights": [light(name="\n")]}, {"lights": [light(radius=0)]},
    {"lights": [light(intensity=True)]}, {"lights": [light(kelvin=500)]}, {"lights": [light(flicker=1.1)]},
    {"lights": [light(str(index)) for index in range(257)]},
])
def test_invalid_lighting_is_rejected_by_server_and_browser(value):
    with pytest.raises(ValueError):
        map_lighting.clean(value)
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    script = "const api=require(process.argv[1]);try{api.validate(JSON.parse(process.argv[2]));process.exit(1)}catch(_){}"
    subprocess.run([node, "-e", script, str(Path(__file__).parents[1] / "web/render-lighting.js"), json.dumps(value)], check=True)


def test_browser_and_server_normalize_the_same_lighting_rig():
    value = rig(darkness="0.6", lights=[light(x="25", softness="0.5", kelvin="2200", flicker=.27)])
    value['lights'].extend(light(f'l{i}') for i in range(255))
    expected = map_lighting.clean(value)
    assert len(expected['lights']) == map_lighting.MAX_LIGHTS == 256
    script = "const api=require(process.argv[1]);process.stdout.write(JSON.stringify(api.validate(JSON.parse(process.argv[2]))))"
    result = subprocess.run([shutil.which("node"), "-e", script,
        str(Path(__file__).parents[1] / "web/render-lighting.js"), json.dumps(value)],
        check=True, text=True, capture_output=True)
    assert json.loads(result.stdout) == expected


def test_lighting_is_circular_brightens_its_center_and_tiles_exactly(world):
    appearance = {"scene": {"space": "local", "canvas": "square"}, "lighting": rig()}
    plan = rs.plan(world, resolution=512, layers=["lighting"], appearance=appearance)
    whole = rs.render_tile(None, plan, "lighting", rs.tile_grid(512, 512, height=512, geographic=False)[0])
    tiled = np.zeros_like(whole)
    for tile in rs.tile_grid(512, 128, height=512, geographic=False):
        pixels = rs.render_tile(None, plan, "lighting", tile)
        tiled[tile["y"]:tile["y"] + tile["height"], tile["x"]:tile["x"] + tile["width"]] = pixels
    assert np.array_equal(whole, tiled)
    assert whole[256, 256, 3] < whole[40, 40, 3]
    assert whole[256, 256, :3].mean() > whole[40, 40, :3].mean()
    assert whole[256, 256 + 60, 3] == whole[256 + 60, 256, 3]


def test_lighting_round_trips_in_bundle_recipe_and_editable_svg(world, tmp_path):
    value = rig(darkness=.62, lights=[light("hearth", name="Hearth", x=35, y=60),
                                      light("moon", name="Moon", x=78, y=20, radius=22,
                                            color="#aaccff", intensity=.5)])
    appearance = {"scene": {"space": "local", "canvas": "square", "background": "#8f806d"},
                  "lighting": value}
    output = tmp_path / "lit-scene"
    manifest = rs.render(world, str(output), resolution=512,
                         layers=["scene", "lighting", "scene_grid"], appearance=appearance)
    assert manifest["appearance"]["lighting"] == map_lighting.clean(value)
    assert manifest["lighting_svg"] == "lighting.svg"
    assert manifest["composite_order"] == ["scene", "lighting", "scene_grid"]
    root = ET.parse(output / "lighting.svg").getroot()
    assert root.attrib["data-light-count"] == "2"
    assert len(root.findall("{http://www.w3.org/2000/svg}circle")) == 2
    flattened = np.asarray(rs.flatten(manifest, str(output)))
    assert flattened[40, 40, :3].mean() < flattened[307, 179, :3].mean()
    restored = rs.render(world, str(tmp_path / "restored"), resolution=512,
                         layers=manifest["composite_order"], appearance=manifest["appearance"])
    assert np.array_equal(flattened, np.asarray(rs.flatten(restored, str(tmp_path / "restored"))))

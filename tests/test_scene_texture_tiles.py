"""Tiling textures repeat on the sheet's grid; the procedural scene textures are original and seamless."""
from __future__ import annotations

import base64
import io
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import map_objects
from world.map_objects import DEFAULT, clean_object, png_size, tiled_art

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")


def _png(size=(8, 4)):
    image = Image.new("RGBA", size)
    pixels = np.zeros((size[1], size[0], 4), dtype=np.uint8)
    pixels[..., 0] = np.arange(size[0])[None, :] * 30
    pixels[..., 1] = np.arange(size[1])[:, None] * 60
    pixels[..., 3] = 255
    image = Image.fromarray(pixels)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return image, "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def test_a_texture_tile_is_zero_or_at_least_half_a_percent():
    asset = [{"id": "stone"}]
    assert clean_object({**DEFAULT, "id": "a", "kind": "rectangle", "texture": "stone"}, set(), asset)["texture_tile"] == 0
    assert clean_object({**DEFAULT, "id": "a", "kind": "rectangle", "texture": "stone", "texture_tile": 5},
                        set(), asset)["texture_tile"] == 5
    with pytest.raises(ValueError):
        clean_object({**DEFAULT, "id": "a", "kind": "rectangle", "texture_tile": .2}, set(), asset)


def test_tiles_repeat_on_the_sheet_grid_so_neighbours_meet_without_a_seam():
    art, data = _png()
    assert png_size(data) == (8, 4)
    whole = np.asarray(tiled_art(art, (64, 32), (0, 0), 16))
    # Exactly one tile every 16 pixels across, eight down (the picture is 2:1).
    assert np.array_equal(whole[:, :16], whole[:, 16:32])
    assert np.array_equal(whole[:8], whole[8:16])
    # A sprite that starts elsewhere on the sheet reads the same pixels there.
    part = np.asarray(tiled_art(art, (20, 10), (13, 7), 16))
    assert np.array_equal(part, whole[7:17, 13:33])


def test_the_svg_pattern_tiles_in_sheet_space():
    _, data = _png()
    item = {**DEFAULT, "id": "floor", "kind": "rectangle", "texture": "stone", "texture_tile": 5, "x": 30, "size": 10}
    appearance = {"objects": [item], "assets": [{"id": "stone", "name": "Stone", "pack": "", "tags": "", "data": data}],
                  "object_layers": map_objects.DEFAULT_LAYERS}
    document = map_objects.svg_document(appearance, 1000, 500)
    assert 'id="texture-floor"' in document
    assert 'width="50.0000" height="25.0000"' in document
    pattern = document.split('id="texture-floor"')[1].split("</pattern>")[0]
    assert "patternTransform" not in pattern


@pytest.mark.skipif(not NODE, reason="node is required")
def test_every_procedural_texture_draws_the_same_each_time_and_wraps_its_edges():
    script = """
      const textures=require(process.argv[1]);
      const out={};
      for(const kind of Object.keys(textures.KINDS)){
        const one=JSON.stringify(textures.shapes(kind,1)),again=JSON.stringify(textures.shapes(kind,1));
        const calls=[];const context=new Proxy({},{get:(_,name)=>name==='save'?()=>calls.push('save'):()=>{},set:()=>true});
        textures.paint(context,textures.shapes(kind,1));
        out[kind]={same:one===again,shapes:textures.shapes(kind,1).length,drawn:calls.length,tile:textures.tile(kind,30)};
      }
      process.stdout.write(JSON.stringify(out));
    """
    result = subprocess.run([NODE, "-e", script, str(WEB / "scene-textures.js")],
                            capture_output=True, text=True, check=True)
    kinds = json.loads(result.stdout)
    assert set(kinds) >= {"cobbles", "flagstones", "planks", "grass", "sand", "water"}
    for kind, facts in kinds.items():
        assert facts["same"], kind
        # Shapes near an edge are drawn again on the far side.
        assert facts["drawn"] > facts["shapes"], kind
        assert .5 <= facts["tile"] <= 100

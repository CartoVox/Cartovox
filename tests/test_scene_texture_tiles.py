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


@pytest.mark.skipif(not NODE, reason='node is required')
def test_material_wash_uses_the_paper_lattice_at_negative_and_positive_frame_coordinates():
    from world import paper_texture

    xs = np.array([-1024.125, -1., 0., 16.5, 2071.75])
    ys = np.array([-9.25, 3., 123.75])
    result = subprocess.run([NODE, '-e', """
      const m=require('./web/cartovox-materials.js');
      const [xs,ys]=JSON.parse(process.argv[1]);
      console.log(JSON.stringify(['valueNoise','fbm'].map(k=>ys.map(y=>xs.map(x=>m[k](x,y,6.75,17))))));
    """, json.dumps([xs.tolist(), ys.tolist()])], capture_output=True, text=True, check=True)
    noise, fbm = json.loads(result.stdout)
    np.testing.assert_array_equal(noise, paper_texture.value_noise(xs, ys, 6.75, 17))
    np.testing.assert_array_equal(fbm, paper_texture.fbm(xs, ys, 6.75, 17))


def _lab(pixels):
    """sRGB to CIE Lab, D65 white."""
    value = pixels.astype(float) / 255
    linear = np.where(value <= .04045, value / 12.92, ((value + .055) / 1.055) ** 2.4)
    xyz = (linear @ np.array([[.4124564, .2126729, .0193339], [.3575761, .7151522, .119192],
                              [.1804375, .072175, .9503041]])) / [.95047, 1, 1.08883]
    x, y, z = np.moveaxis(np.where(xyz > .008856, xyz ** (1/3), 7.787 * xyz + 16/116), -1, 0)
    return np.stack((116 * y - 16, 500 * (x - y), 200 * (y - z)), axis=-1)


def test_material_seams_and_repetition_in_the_saved_png(playwright_browser):
    """Each PNG spans 4×4 physical repeats. Score the larger normalised
    luminance autocorrelation at one repeat along x or y, with wrap.
    Edge error is mean CIE76 across each opposite pair of pixel centres.
    """
    from world import looks, materials

    page = playwright_browser.new_page()
    try:
        page.add_script_tag(path=WEB / 'cartovox-materials.js')
        page.evaluate('rows=>CartoVoxMaterials.register(rows)', list(materials.catalogue().values()))
        page.evaluate('s=>window.look=s', looks.resolve('adventure'))
        for key, row in materials.catalogue().items():
            data = page.evaluate("""id=>CartoVoxMaterials.bake(id,{look,seed:1,cells:8}).png""", key)
            assert png_size(data)[0] in (256, 512)
            image = np.asarray(Image.open(io.BytesIO(base64.b64decode(data.split(',')[1]))).convert('RGB'))
            for axis in (0, 1):
                sides = _lab(np.take(image, [0, -1], axis=axis))
                error = np.linalg.norm(np.diff(sides, axis=axis), axis=-1).mean()
                assert error < 1, (key, axis, error)
            if 'scene' in row['legacy']:
                # A single-pigment indexed PNG keeps full detail under
                # map_art's per-asset limit, including in WebKit.
                assert image.shape[:2] == (512, 512), key
                original = page.evaluate("""id=>{
                    const m=CartoVoxMaterials, period=m.list().find(r=>r.id===id).period_m;
                    return m.raster(id,{look,seed:1,span:4,pxPerM:128/period}).canvas.toDataURL();
                }""", key)
                rgb = Image.open(io.BytesIO(base64.b64decode(original.split(',')[1]))).convert('RGB')
                lab = _lab(image)
                assert np.linalg.norm(lab - _lab(np.asarray(rgb)), axis=-1).mean() < 2, key
                light = lab[..., 0].ravel()
                assert light.std() > 1, key
                for axis in (0, 1):
                    shifted = np.roll(light.reshape(image.shape[:2]), image.shape[0] // 4, axis)
                    assert abs(np.corrcoef(light, shifted.ravel())[0, 1]) < .15, (key, axis)
    finally:
        page.close()

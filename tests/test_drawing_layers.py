"""Drawing layer migration, validation and reproducible rendering."""
import json
import shutil
import subprocess
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from world import cartography as cart, map_objects as objects, render_studio as rs
from test_map_objects import item
from test_render_studio import world


def layers():
    return [*objects.DEFAULT_LAYERS, {"id": "roof", "name": "Roofs", "visible": True, "locked": False,
                                      "opacity": 1, "blend": "normal", "masks": [], "level": 0}]


def test_legacy_maps_gain_base_without_changing_objects():
    result = cart.clean_appearance({'objects': [{'id': 'legacy'}]}, rs.LAYER_IDS)
    assert result['object_layers'] == objects.DEFAULT_LAYERS
    assert result['objects'][0]['layer'] == 'base'


def test_legacy_layer_records_gain_compositing_defaults_in_client_and_server():
    legacy = [{"id": "base", "name": "Base", "visible": True, "locked": False}]
    expected = objects.DEFAULT_LAYERS
    assert objects.clean_layers(legacy, []) == expected
    script = "const a=require(process.argv[1]);process.stdout.write(JSON.stringify(a.validateLayers(JSON.parse(process.argv[2]))))"
    result = subprocess.run([shutil.which('node'), '-e', script, str(Path(__file__).parents[1]/'web/render-objects.js'), json.dumps(legacy)],
                            check=True, text=True, capture_output=True)
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize('value', [[], {}, layers()*2, [layers()[1]],
    [dict(layers()[0], visible='yes')], [dict(layers()[0], name='\n')],
    [dict(layers()[0], surprise=True)], [dict(layers()[0], id='../base')],
    [dict(layers()[0], opacity=2)], [dict(layers()[0], blend='erase')],
    [dict(layers()[0], masks=None)],
    [dict(layers()[0], masks=[{'points': [[101, 50]], 'width': 5, 'feather': .5, 'opacity': 1, 'mode': 'erase'}])],
    [*layers(), *[dict(layers()[1], id=f'layer-{i}') for i in range(31)]]])
def test_bad_layers_rejected_by_both_validators(value):
    with pytest.raises(ValueError): objects.clean_layers(value, [])
    script = "const a=require(process.argv[1]);try{a.validateLayers(JSON.parse(process.argv[2]));process.exit(1)}catch(e){}"
    subprocess.run([shutil.which('node'), '-e', script, str(Path(__file__).parents[1]/'web/render-objects.js'), json.dumps(value)], check=True)


def test_missing_layer_rejected_by_recipe_and_server():
    with pytest.raises(ValueError, match='missing layer'):
        cart.clean_appearance({'objects': [item(layer='missing')]}, rs.LAYER_IDS)
    script = "const a=require(process.argv[1]);try{a.validateLayers(a.DEFAULT_LAYERS,[{layer:'missing'}]);process.exit(1)}catch(e){}"
    subprocess.run([shutil.which('node'), '-e', script, str(Path(__file__).parents[1]/'web/render-objects.js')], check=True)


def test_layer_mask_aggregate_limits_and_copy_independence():
    stroke = {'points': [[50, 50]], 'width': 5, 'feather': .5, 'opacity': 1, 'mode': 'erase'}
    raw = [{"id": "base", "name": "Base", "visible": True, "locked": False, "opacity": 1,
            "blend": "normal", "masks": [stroke]}]
    cleaned = objects.clean_layers(raw, [])
    cleaned[0]['masks'][0]['points'][0][0] = 25
    assert raw[0]['masks'][0]['points'][0][0] == 50
    too_many = [dict(raw[0], id='base' if i == 0 else f'layer-{i}', masks=[stroke] * 32) for i in range(9)]
    too_dense = [dict(raw[0], id='base' if i == 0 else f'layer-{i}',
                      masks=[dict(stroke, points=[[50, 50]] * 128)] * 32) for i in range(3)]
    module = str(Path(__file__).parents[1]/'web/render-objects.js')
    script = """
        const api = require(process.argv[1]);
        for (const value of JSON.parse(require('node:fs').readFileSync(0, 'utf8'))) {
            try { api.validateLayers(value); } catch (error) { continue; }
            throw new Error('Accepted an oversized mask');
        }
    """
    for value in (too_many, too_dense):
        with pytest.raises(ValueError, match='256 strokes and 8192 points'):
            objects.clean_layers(value, [])
    subprocess.run([shutil.which('node'), '-e', script, module],
                   input=json.dumps([too_many, too_dense]), text=True, check=True)


def test_order_flags_and_browser_server_parity():
    spec = layers(); spec[1].update(visible=False, locked=True)
    authored = [item(id='roof', layer='roof'), item(id='base'), item(id='hidden', visible=False)]
    appearance = {'objects': authored, 'object_layers': spec}
    resolved = list(objects.layered_objects(appearance))
    assert [o['id'] for o in resolved] == ['base', 'hidden', 'roof']
    assert not resolved[-1]['visible'] and resolved[-1]['locked']
    assert authored[0]['visible'] and not authored[0]['locked']
    script = "const a=require(process.argv[1]),v=JSON.parse(process.argv[2]);process.stdout.write(JSON.stringify(a.layeredObjects(v.objects,a.validateLayers(v.object_layers,v.objects))))"
    result = subprocess.run([shutil.which('node'), '-e', script, str(Path(__file__).parents[1]/'web/render-objects.js'), json.dumps(appearance)], check=True, text=True, capture_output=True)
    assert json.loads(result.stdout) == resolved


def test_layers_raster_svg_manifest_and_tiling(world, tmp_path):
    red = item(kind='rectangle', fill='#ff0000', stroke='#ff0000', size=25)
    blue = item(id='blue', layer='roof', kind='rectangle', fill='#0000ff', stroke='#0000ff', size=20)
    authored = [blue, red]  # layer order overrides interleaved object array order
    spec = layers()
    def draw(spec, authored=authored):
        plan = rs.plan(world, resolution=512, layers=['objects'], appearance={'objects': authored, 'object_layers': spec})
        source = rs.Source(world)
        whole = rs.render_tile(source, plan, 'objects', rs.tile_grid(512)[0])
        tiled = np.zeros_like(whole); cache = {}
        for tile in rs.tile_grid(512,128):
            pixels = rs.render_tile(source,plan,'objects',tile,cache=cache)
            tiled[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']] = pixels
        assert np.array_equal(whole, tiled)
        return whole
    assert tuple(draw(spec)[128,256,:3]) == (0,0,255)
    assert tuple(draw(spec[::-1])[128,256,:3]) == (255,0,0)
    hidden = [spec[0], dict(spec[1], visible=False, locked=True)]
    assert tuple(draw(hidden)[128,256,:3]) == (255,0,0)
    eraser = dict(blue, blend='erase')
    # Erasers are isolated to their own layer and cannot cut the Base artwork.
    assert tuple(draw(spec, [red, eraser])[128,256]) == (255,0,0,255)
    assert draw(spec, [red, dict(eraser, layer='base')])[128,256,3] == 0
    assert draw(hidden, [red, eraser])[128,256,3] == 255
    translucent = [spec[0], dict(spec[1], opacity=.5)]
    assert tuple(draw(translucent)[128,256]) == (127,0,128,255)
    multiplied = [spec[0], dict(spec[1], blend='multiply')]
    assert tuple(draw(multiplied)[128,256]) == (0,0,0,255)
    stroke = {'points': [[50, 50]], 'width': 20, 'feather': 0, 'opacity': 1, 'mode': 'erase'}
    masked = [spec[0], dict(spec[1], masks=[stroke])]
    assert tuple(draw(masked)[128,256]) == (255,0,0,255)
    manifest = rs.render(world, str(tmp_path/'bundle'), resolution=512, layers=['objects'], appearance={'objects':authored,'object_layers':masked})
    assert manifest['appearance']['object_layers'] == masked
    assert manifest['appearance']['objects'][0]['visible']  # own preference retained
    svg = ET.parse(tmp_path/'bundle/objects.svg'); ns={'s':'http://www.w3.org/2000/svg'}
    groups = svg.findall('.//s:g[@data-layer]',ns)
    assert [g.attrib['data-layer'] for g in groups] == ['base','roof']
    assert groups[-1].attrib['mask'] == 'url(#layer-mask-roof)' and groups[-1].attrib['data-mask-strokes'] == '1'
    assert svg.find('.//s:mask[@id="layer-mask-roof"]',ns) is not None
    assert svg.find('.//s:g[@id="object-blue"]',ns).attrib['data-object-layer'] == 'roof'
    restored = rs.render(world,str(tmp_path/'restored'),resolution=512,layers=['objects'],appearance=manifest['appearance'])
    assert np.array_equal(np.asarray(rs.flatten(manifest,str(tmp_path/'bundle'))),np.asarray(rs.flatten(restored,str(tmp_path/'restored'))))


def test_layers_survive_scene_backup_and_version_recovery(tmp_path, monkeypatch):
    import base64
    from world import scene_projects as scenes, map_documents as docs
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    scene = scenes.create('Layered keep'); folder = scenes.resolve(scene['id'])
    doc = docs.read_document(folder, 'composition')
    spec = layers(); spec[1].update(visible=False, locked=True)
    doc['settings']['appearance'].update(object_layers=spec, objects=[item(layer='roof')])
    saved = docs.save_document(folder, doc)
    changed = json.loads(json.dumps(saved)); changed['settings']['appearance']['object_layers'].reverse()
    docs.save_document(folder, changed)
    copied = scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    target = scenes.resolve(copied['id'])
    recovered = docs.read_document(target, 'composition', saved['revision'])
    assert recovered['settings'] == saved['settings']
    assert docs.read_document(target, 'composition')['settings']['appearance']['object_layers'] == spec[::-1]

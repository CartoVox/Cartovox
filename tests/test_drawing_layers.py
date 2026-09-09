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
    return [*objects.DEFAULT_LAYERS, {"id": "roof", "name": "Roofs", "visible": True, "locked": False}]


def test_legacy_maps_gain_base_without_changing_objects():
    result = cart.clean_appearance({'objects': [{'id': 'legacy'}]}, rs.LAYER_IDS)
    assert result['object_layers'] == objects.DEFAULT_LAYERS
    assert result['objects'][0]['layer'] == 'base'


@pytest.mark.parametrize('value', [[], {}, layers()*2, [layers()[1]],
    [dict(layers()[0], visible='yes')], [dict(layers()[0], name='\n')],
    [dict(layers()[0], surprise=True)], [dict(layers()[0], id='../base')],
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
    assert draw(spec, [red, eraser])[128,256,3] == 0
    assert draw(hidden, [red, eraser])[128,256,3] == 255
    manifest = rs.render(world, str(tmp_path/'bundle'), resolution=512, layers=['objects'], appearance={'objects':authored,'object_layers':hidden})
    assert manifest['appearance']['object_layers'] == hidden
    assert manifest['appearance']['objects'][0]['visible']  # own preference retained
    svg = ET.parse(tmp_path/'bundle/objects.svg'); ns={'s':'http://www.w3.org/2000/svg'}
    groups = svg.findall('.//s:g[@data-layer]',ns)
    assert [g.attrib['data-layer'] for g in groups] == ['base','roof']
    assert groups[-1].attrib['display'] == 'none' and groups[-1].attrib['data-locked'] == 'true'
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

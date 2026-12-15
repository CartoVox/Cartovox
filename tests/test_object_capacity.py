"""The larger object contract stays portable and bounded."""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest
import numpy as np
from test_render_studio import world
from world import map_objects, map_documents as docs, scene_projects as scenes, render_studio
from test_map_objects import item


def objects_at_cap():
    """As many objects as a composition holds (50,000 since CS-14)."""
    return [item(id=f'many-{i}', name=f'Tree {i}', kind='tree', x=i % 100, y=i // 100 % 100, size=.5)
            for i in range(map_objects.MAX_OBJECTS)]


def thousand_objects():
    return [item(id=f'object-{i}', name=f'Tree {i}', kind='tree',
                 x=2+i%40*2.4, y=2+i//40*3.8, size=.5,
                 group='grove' if i in (0,999) else '', visible=i!=5, locked=i==6)
            for i in range(1000)]


def test_thousand_objects_survive_document_versions_backup_and_svg(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    scene = scenes.create('Thousand objects')
    folder = scenes.resolve(scene['id'])
    value = docs.read_document(folder, 'composition')
    value['settings']['appearance']['objects'] = thousand_objects()
    saved = docs.save_document(folder, value)
    copied = scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    recovered = docs.read_document(scenes.resolve(copied['id']), 'composition')
    assert recovered['settings']['appearance']['objects'] == saved['settings']['appearance']['objects']
    svg = ET.fromstring(map_objects.svg_document(recovered['settings']['appearance'], 1000, 1000))
    ns = {'s':'http://www.w3.org/2000/svg'}
    groups = [g for g in svg.findall('.//s:g',ns) if g.get('id','').startswith('object-')]
    assert len(groups) == 1000
    assert len({g.get('id') for g in groups}) == 1000
    assert groups[5].get('display') == 'none'
    assert groups[0].get('data-group') == groups[-1].get('data-group') == 'grove'


@pytest.mark.skipif(not shutil.which('node'), reason='Node required')
def test_browser_server_capacity_and_aggregate_mask_caps_agree(tmp_path):
    value=tmp_path/'objects.json';value.write_text(json.dumps(thousand_objects()))
    full=tmp_path/'full.json';full.write_text(json.dumps(objects_at_cap()))
    catalog=tmp_path/'catalog.json';catalog.write_text(json.dumps(render_studio.catalog()))
    module=Path(__file__).resolve().parents[1]/'web/render-objects.js'
    result=subprocess.run([shutil.which('node'),'-e', """
      const fs=require('fs'), api=require(process.argv[1]);
      const objects=JSON.parse(fs.readFileSync(process.argv[2])), catalog=JSON.parse(fs.readFileSync(process.argv[3]));
      const clean=api.validate(objects,catalog,[]);
      function rejects(rows){try{api.validate(rows,catalog,[]);}catch(_){return;}throw Error('Expected rejection');}
      const full=JSON.parse(fs.readFileSync(process.argv[4]));
      const crowded=api.validate(full,catalog,[]);
      const settings={appearance:{objects:crowded}};
      const packed=api.packSettings(settings,catalog.object_defaults);
      if(packed===settings || packed.appearance.objects.some(item=>'opacity' in item)) throw Error('Defaults retained');
      const read=api.validate(packed.appearance.objects,catalog,[]);
      if(JSON.stringify(read)!==JSON.stringify(crowded))throw Error('The wire format lost a field');
      if(api.PAGE_SIZE>=1000)throw Error('Unbounded object picker');
      rejects([...full,{...full[0],id:'overflow'}]);
      const stroke={mode:'erase',points:[[0,0]],width:.2,feather:0,opacity:1};
      rejects(objects.map((o,i)=>({...o,masks:i<513?[stroke]:[]})));
      process.stdout.write(JSON.stringify({limit:api.MAX_OBJECTS,clean}));
    """,str(module),str(value),str(catalog),str(full)],text=True,capture_output=True,check=True)
    result=json.loads(result.stdout)
    assert result['limit'] == map_objects.MAX_OBJECTS == 50000
    assert result['clean'] == map_objects.clean_objects(thousand_objects(),[])
    assert len(map_objects.clean_objects(objects_at_cap(),[])) == 50000
    with pytest.raises(ValueError,match='50000'):
        map_objects.clean_objects([*objects_at_cap(),item(id='overflow')])
    stroke=dict(mode='erase',points=[[0,0]],width=.2,feather=0,opacity=1)
    with pytest.raises(ValueError,match='512 strokes'):
        map_objects.clean_objects([{**o,'masks':[stroke] if i<513 else []} for i,o in enumerate(thousand_objects())])


def test_thousand_objects_render_identically_across_tiles(world):
    plan=render_studio.plan(world,resolution=256,layers=['objects'],appearance={'objects':thousand_objects()})
    source=render_studio.Source(world)
    whole=render_studio.render_tile(source,plan,'objects',render_studio.tile_grid(256,256)[0])
    tiled=np.zeros_like(whole)
    cache={}
    for tile in render_studio.tile_grid(256,128):
        pixels=render_studio.render_tile(source,plan,'objects',tile,cache=cache)
        tiled[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=pixels
    assert whole[...,3].any()
    assert np.array_equal(whole,tiled)


def test_deep_eraser_svg_does_not_exhaust_serializer_stack():
    objects=[item(id=f'erase-{i}',blend='erase',name='Ink <cut> & restore') for i in range(1000)]
    svg=map_objects.svg_document({'objects':map_objects.clean_objects(objects)},256,256)
    root=ET.fromstring(svg)
    masks=list(root.iter('{http://www.w3.org/2000/svg}mask'))
    assert len(masks)==1000
    assert next(root.iter('{http://www.w3.org/2000/svg}title')).text=='Ink <cut> & restore'

"""Scene proportions agree across tiles, saved documents, SVG and previews."""
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import render_studio as rs, map_scene, map_documents
from test_map_objects import item, png_asset
from test_render_studio import world


@pytest.mark.parametrize('canvas,size', [('wide',(512,256)),('square',(512,512)),
    ('landscape',(512,341)),('portrait',(341,512)),('tall',(256,512))])
def test_scene_dimensions_tiles_and_coordinates(world, canvas, size):
    appearance={'scene':{'canvas':canvas,'columns':20,'cell_size':10,'unit':'m'},
        'assets':[png_asset()], 'objects':[item(kind='art',asset='art-1',size=60,y=75,
        angle=34,masks=[{'points':[[-.8,0],[.8,.3]],'width':.5,'feather':.2,'opacity':1,'mode':'erase'}])]}
    plan=rs.plan(world,resolution=512,layers=['scene_grid','objects'],appearance=appearance)
    assert tuple(plan['resolution'][k] for k in ('width','height'))==size
    assert plan['coordinates']=={'space':'local','origin':'top-left','x_direction':'right',
        'y_direction':'down','unit':'m','width':200,'height':200*size[1]/size[0]}
    source=rs.Source(world)
    for layer in ('scene_grid','objects'):
        whole=rs.render_tile(source,plan,layer,rs.tile_grid(size[0],1024,height=size[1],geographic=False)[0])
        tiled=np.zeros_like(whole)
        for tile in rs.tile_grid(size[0],128,height=size[1],geographic=False):
            assert not any(key.endswith('_deg') for key in tile)
            pixels=rs.render_tile(source,plan,layer,tile)
            tiled[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=pixels
        assert np.array_equal(whole,tiled)
        assert whole[...,3].any()


def test_portrait_document_preview_and_export_preserve_proportions(world,tmp_path,monkeypatch):
    root=tmp_path/'world';shutil.copytree(world,root)
    settings=dict(base='full',resolution='1k',layers=['scene','objects','captions'],
        appearance={'scene':{'canvas':'tall'},'objects':[item(y=75)]})
    doc=map_documents.save_document(root,dict(id='portrait',revision=0,name='Tower',settings=settings))
    restored=map_documents.read_document(root,'portrait')['settings']
    assert restored['appearance']['scene']['canvas']=='tall'
    rs.preview(str(root),str(tmp_path/'preview.png'),width=512,
        **{k:v for k,v in restored.items() if k!='resolution'})
    assert Image.open(tmp_path/'preview.png').size==(256,512)
    manifest=rs.render(str(root),str(tmp_path/'bundle'),**restored)
    assert manifest['resolution']=={'width':512,'height':1024}
    assert manifest['coordinates']['space']=='local'
    assert not list((tmp_path/'bundle').rglob('*.pgw'))
    for filename in ('objects.svg','captions.svg'):
        assert ET.parse(tmp_path/'bundle'/filename).getroot().get('viewBox')=='0 0 512 1024'
    assert rs.flatten(manifest,str(tmp_path/'bundle')).size==(512,1024)
    monkeypatch.setattr(rs,'SINGLE_IMAGE_MAX_WIDTH',256)
    tiled=rs.render(str(root),str(tmp_path/'tiles'),resolution=512,
        **{k:v for k,v in restored.items() if k!='resolution'})
    assert tiled['tiled'] and all('west_deg' not in tile for tile in tiled['tiles'])


def test_geographic_maps_keep_the_world_ratio_and_reject_mixed_portraits(world):
    plan=rs.plan(world,resolution=512,layers=['land'],appearance={'scene':{'canvas':'tall'}})
    assert plan['resolution']=={'width':512,'height':256}
    assert plan['coordinates']['space']=='geographic'
    with pytest.raises(ValueError,match='geographic layers'):
        rs.plan(world,layers=['scene','land'],appearance={'scene':{'canvas':'square'}})


def test_transparent_local_canvas_keeps_its_proportions_and_units(world,tmp_path):
    manifest=rs.render(world,str(tmp_path/'transparent'),resolution=512,layers=['objects'],
        appearance={'scene':{'canvas':'tall','space':'local'},'objects':[item()]})
    assert manifest['resolution']=={'width':256,'height':512}
    assert manifest['honesty']['simulation'] is None
    assert manifest['coordinates']['space']=='local'
    assert not list((tmp_path/'transparent').rglob('*.pgw'))
    pixels=np.asarray(rs.flatten(manifest,str(tmp_path/'transparent')))
    assert pixels[0,0,3]==0 and pixels[...,3].any()


def test_browser_canvas_and_mask_geometry_match_output_contract():
    node=shutil.which('node')
    if not node:pytest.skip('node required')
    web=Path(__file__).resolve().parents[1]/'web'
    script='''const assert=require('node:assert/strict'),path=require('node:path');
      const scenes=require(path.join(process.argv[1],'render-scenes.js'));
      const paint=require(path.join(process.argv[1],'render-paint.js'));
      const defaults=JSON.parse(process.argv[2]);
      for(const [canvas,ratio] of [['wide',2],['square',1],['portrait',2/3],['tall',.5]]){
        const spec=scenes.validate({canvas},defaults),height=1000/scenes.aspect(spec);
        assert.equal(scenes.aspect(spec),ratio);
        const item={x:30,y:70,size:20,aspect:1.3,angle:34,flip:true};
        const position={x:35,y:75},local=paint.local(item,position,height);
        const [point]=paint.geometry(item,{points:[local]},height);
        assert.ok(Math.abs(point[0]-350)<1e-8);assert.ok(Math.abs(point[1]-height*.75)<1e-8);
      }
      assert.equal(scenes.validate({space:'local',columns:400},defaults).columns,400);
      assert.throws(()=>scenes.validate({space:'local',columns:401},defaults));
      assert.throws(()=>scenes.validate({space:'local',grid:'hex',columns:101},defaults));
      assert.throws(()=>scenes.validate({columns:101},defaults));
      assert.throws(()=>scenes.validate({canvas:'unknown'},defaults));
      assert.equal(scenes.validate({},defaults).canvas,'wide');
    '''
    subprocess.run([node,'-e',script,str(web),json.dumps(map_scene.DEFAULT)],check=True,capture_output=True,text=True)


def test_a_local_scene_carries_map_furniture_measured_in_its_own_grid(world, tmp_path):
    from world import map_furniture as mf
    furniture = ['compass', 'scale_bar', 'cartouche', 'border']
    appearance = {'scene': {'space': 'local', 'canvas': 'square', 'columns': 20, 'cell_size': 5, 'unit': 'ft'},
                  'layer_styles': {'scale_bar': {'design': 'dual'}, 'border': {'design': 'atlas'},
                                   'cartouche': {'title': 'The Drowned Crypt'}}}
    plan = rs.plan(world, resolution=1000, layers=['scene', 'scene_grid', *furniture], appearance=appearance)
    assert plan['coordinates']['space'] == 'local'
    assert set(plan['furniture_extents']) == {'compass', 'scale_bar', 'cartouche'}
    cache = {}
    # The bar measures the scene's 100 ft across 1000 px, in feet and metres,
    # and says nothing of latitude.
    words = [op['text'] for op in mf.operations(plan, None, 'scale_bar', cache) if op['kind'] == 'text']
    assert 'ft' in words and 'm' in words
    assert not any('Scale true' in word for word in words)
    bar = [op for op in mf.operations(plan, None, 'scale_bar', {}) if op['kind'] == 'line']
    assert bar
    # The atlas border counts cells: a chequered band and no degree figures.
    border = mf.operations(plan, None, 'border', {})
    assert not any(op['kind'] == 'text' for op in border)
    title = [op['text'] for op in mf.operations(plan, None, 'cartouche', {}) if op['kind'] == 'text']
    assert 'The Drowned Crypt' in title
    manifest = rs.render(world, str(tmp_path / 'scene'), resolution=512, layers=['scene', *furniture],
                         appearance=appearance)
    assert manifest['coordinates']['space'] == 'local'
    assert (tmp_path / 'scene' / 'furniture.svg').is_file()
    for layer in manifest['layers']:
        pixels = np.asarray(Image.open(tmp_path / 'scene' / layer['file']))
        assert pixels[..., 3].any(), layer['id']
    assert {layer['id'] for layer in manifest['layers']} == {'scene', *furniture}
    # Game squares have no second unit: the dual bar draws as a plain one.
    squares = rs.plan(world, resolution=1000, layers=['scene', 'scale_bar'],
                      appearance={**appearance, 'scene': {**appearance['scene'], 'unit': 'squares'}})
    words = [op['text'] for op in mf.operations(squares, None, 'scale_bar', {}) if op['kind'] == 'text']
    assert 'squares' in words
    with pytest.raises(ValueError, match='geographic layers'):
        rs.plan(world, layers=['scene', 'legend'], appearance=appearance)


def test_starting_layouts_keep_their_shape_on_every_canvas():
    """The keep's walls enclose its beds and its door on a square or upright
    canvas as on the wide sheet they were drawn on."""
    node=shutil.which('node')
    if not node:pytest.skip('node required')
    web=Path(__file__).resolve().parents[1]/'web'
    script='''const assert=require('node:assert/strict'),path=require('node:path');
      globalThis.crypto??=require('node:crypto');
      const scenes=require(path.join(process.argv[1],'render-scenes.js'));
      const defaults=JSON.parse(process.argv[2]);
      for(const [canvas,ratio] of [['wide',2],['square',1],['portrait',2/3],['tall',.5]]){
        const height=1000/ratio,items=scenes.layout('hall',defaults,ratio);
        const walls=items.find(o=>o.name==='Outer walls'),bed=items.find(o=>o.name==='Bed');
        const sheet=o=>({x:o.x*10,y:o.y*height/100});
        const turned=Math.abs(Math.abs(walls.angle)-90)<1e-9;
        const half={x:walls.size*5*(turned?1:walls.aspect),y:walls.size*5*(turned?walls.aspect:1)};
        const w=sheet(walls),b=sheet(bed);
        assert.ok(Math.abs(b.x-w.x)<half.x&&Math.abs(b.y-w.y)<half.y,canvas+': the bed lies inside the walls');
        assert.ok(w.x-half.x>=-1e-6&&w.x+half.x<=1000+1e-6&&w.y-half.y>=-1e-6&&w.y+half.y<=height+1e-6,canvas+': the walls stay on the canvas');
        assert.equal(turned,ratio<1,canvas+': upright canvases turn the keep');
      }
      const road={kind:'path',x:50,y:50,size:100,angle:90,points:[[-1,0],[1,0]]};
      assert.equal(scenes.fromGround({objects:[road]},defaults,.5)[0].aspect,2);
      assert.equal(scenes.fromGround({objects:[road]},defaults,2)[0].aspect,defaults.aspect);
    '''
    from world import map_objects
    subprocess.run([node,'-e',script,str(web),json.dumps(map_objects.DEFAULT)],check=True,capture_output=True,text=True)

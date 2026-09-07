"""Reversible paint changes survive transforms, recipe exports and tiled rendering."""
import json
import subprocess
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PIL import Image

from world import map_objects as objects, map_paint as paint, render_studio as rs
from test_map_objects import item, png_asset
from test_render_studio import world


def stroke(**kw):
    return {'points':[[-.7,-.4],[.1,.3],[.9,-.2]],'width':.8,'feather':.3,'opacity':.8,'mode':'erase',**kw}


@pytest.mark.parametrize('mode,expected', [('normal',(200,100,50,255)),('multiply',(78,59,39,255)),('screen',(222,191,211,255)),('erase',(0,0,0,0))])
def test_blending_known_opaque_colors(mode,expected):
    base=Image.new('RGBA',(1,1),(100,150,200,255))
    paint.composite(base,Image.new('RGBA',(1,1),(200,100,50,255)),(0,0),mode)
    assert base.getpixel((0,0))==expected


def test_transparent_backdrop_and_partial_erasure():
    for mode in ['normal','multiply','screen']:
        base=Image.new('RGBA',(2,1))
        paint.composite(base,Image.new('RGBA',(2,1),(80,100,200,128)),(-1,0),mode)
        assert base.getpixel((0,0))==(80,100,200,128)
        assert base.getpixel((1,0))==(0,0,0,0)
    paint.composite(base,Image.new('RGBA',(1,1),(255,0,0,128)),(0,0),'erase')
    assert base.getpixel((0,0))==(80,100,200,64)


@pytest.mark.parametrize('kind', ['rectangle','path','art'])
@pytest.mark.parametrize('blend',['normal','multiply','screen','erase'])
def test_masked_soft_artwork_is_identical_across_tile_boundaries(world,kind,blend):
    art=item(kind=kind,asset='art-1' if kind=='art' else '',size=85,angle=37,aspect=1.4,flip=True,blur=7,
             points=[[-1,-.6],[.2,.8],[1,-.3]],fill='#e89b27',stroke='#e89b27',width=25,opacity=.7,
             masks=[stroke(),stroke(points=[[0,0]],mode='restore',width=.4,feather=.12)],blend=blend,
             shadow=.7,shadow_blur=9,shadow_x=-15,shadow_y=12)
    plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':[item(id='base',kind='rectangle',size=100,fill='#3054c0'),art],'assets':[png_asset()]})
    source=rs.Source(world)
    whole=rs.render_tile(source,plan,'objects',rs.tile_grid(512,512)[0])
    tiled=np.zeros_like(whole);cache={}
    for tile in rs.tile_grid(512,128):
        tiled[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=rs.render_tile(source,plan,'objects',tile,cache=cache)
    assert np.array_equal(whole,tiled), (np.abs(whole.astype(int)-tiled.astype(int)).max(),np.count_nonzero(whole!=tiled))


def test_mask_restore_never_creates_pixels_and_tracks_transforms():
    original=Image.new('RGBA',(100,50),(230,30,10,150))
    original.putpixel((50,25),(0,0,0,0))
    spec=item(kind='rectangle',size=100,masks=[stroke(points=[[0,0]],width=1,feather=0,opacity=1)])
    erased=paint.apply_masks(original.copy(),spec,(0,0),100,50)
    assert erased.getpixel((52,25))[3]==0
    spec['masks'].append(stroke(points=[[0,0]],width=.5,feather=0,opacity=1,mode='restore'))
    restored=paint.apply_masks(original.copy(),spec,(0,0),100,50)
    assert restored.getpixel((52,25))[3]==150
    assert restored.getpixel((50,25))[3]==0
    assert restored.getpixel((70,25))[3]==0
    spec.update(x=20,y=40,size=20,angle=90,flip=True,aspect=2)
    points,_,_=paint.mask_geometry(spec,stroke(points=[[1,0]]),100,50)
    assert np.allclose(points,[[20,0]])


def test_eraser_only_removes_earlier_art_and_can_be_hidden(world):
    source=rs.Source(world);tile=rs.tile_grid(512)[0]
    red=item(kind='rectangle',size=70,fill='#ff0000',stroke='#ff0000')
    eraser=item(id='erase',kind='ellipse',size=30,blend='erase',fill='#000000')
    blue=item(id='later',kind='rectangle',size=4,fill='#0000ff',stroke='#0000ff')
    def draw(items):return rs.render_tile(source,rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':items}),'objects',tile)
    assert draw([red,eraser])[128,256,3]==0
    assert tuple(draw([red,eraser,blue])[128,256])==(0,0,255,255)
    assert tuple(draw([red,{**eraser,'visible':False}])[128,256])==(255,0,0,255)
    assert tuple(draw([eraser,red])[128,256])==(255,0,0,255)


@pytest.mark.parametrize('masks', [None,[{}],[stroke(width=True)],[stroke(width=3)],[stroke(feather=-1)],
    [stroke(points=[])],[stroke(points=[[float('nan'),0]])],[stroke(points=[[5,0]])],
    [stroke(points=[[0,0]]*129)],[stroke(mode='paint')],[stroke(extra=1)],[stroke()]*33])
def test_invalid_masks_rejected_by_client_and_server(masks):
    with pytest.raises(ValueError):objects.clean_objects([item(masks=masks)])
    module=Path(__file__).parents[1]/'web/render-paint.js'
    script="try{require(process.argv[1]).validateMasks(JSON.parse(process.argv[2]));process.exit(1);}catch(e){}"
    subprocess.run(['node','-e',script,str(module),json.dumps(masks)],check=True)


def test_aggregate_caps_and_copy_independence():
    raw=item(masks=[stroke()]);clean=objects.clean_objects([raw])[0]
    clean['masks'][0]['points'][0][0]=0
    assert raw['masks'][0]['points'][0][0]==-.7
    with pytest.raises(ValueError,match='512 strokes'):objects.clean_objects([item(id=f'o{i}',masks=[stroke()]*32) for i in range(17)])
    with pytest.raises(ValueError,match='8192 points'):objects.clean_objects([item(id=f'o{i}',masks=[stroke(points=[[0,0]]*128)]*32) for i in range(3)])


def test_svg_preserves_mask_order_softness_blending_and_eraser_stack(world,tmp_path):
    authored=[item(kind='rectangle',size=60,blur=3,blend='multiply',masks=[stroke(),stroke(mode='restore')],shadow=.6),item(id='eraser',kind='ellipse',blend='erase'),item(id='later')]
    manifest=rs.render(world,str(tmp_path/'paint'),resolution=512,layers=['objects'],appearance={'objects':authored})
    assert manifest['appearance']['objects']==objects.clean_objects(authored)
    root=ET.parse(tmp_path/'paint/objects.svg');ns={'s':'http://www.w3.org/2000/svg'}
    eraser=root.find('.//s:mask[@id="erase-eraser"]',ns)
    assert eraser.find('.//s:g[@id="object-eraser"]',ns) is not None
    earlier=root.find('.//s:g[@mask="url(#erase-eraser)"]',ns)
    assert earlier.find('.//s:g[@id="object-stamp-1"]',ns) is not None
    assert earlier.find('.//s:g[@id="object-later"]',ns) is None
    assert root.find('.//s:g[@id="object-stamp-1"]',ns).get('style')=='mix-blend-mode:multiply'
    mask=root.find('.//s:mask[@id="mask-stamp-1"]',ns)
    assert len(mask.findall('./s:g',ns))==2
    assert root.find('.//s:filter[@id="soft-stamp-1"]/s:feGaussianBlur',ns).get('stdDeviation')=='1.536'


def test_client_matches_transformed_mask_and_rejects_composition_limits():
    spec=item(x=23,y=61,size=17,aspect=2.3,angle=-63,flip=True,masks=[stroke()])
    module=Path(__file__).parents[1]/'web/render-paint.js'
    script="""
      const api=require(process.argv[1]),item=JSON.parse(process.argv[2]);
      for(const items of [Array.from({length:17},()=>({masks:Array(32).fill(item.masks[0])})),Array.from({length:3},()=>({masks:Array.from({length:32},()=>({...item.masks[0],points:Array(128).fill([0,0])}))}))]){
        let rejected=false;try{api.checkLimits(items);}catch(_){rejected=true;}if(!rejected)throw Error('Accepted excessive masks');
      }
      const points=api.geometry(item,item.masks[0]);
      const inverse=points.map(([x,y])=>api.local(item,{x:x/10,y:y/5}));
      process.stdout.write(JSON.stringify({points,inverse}));
    """
    result=json.loads(subprocess.run(['node','-e',script,str(module),json.dumps(spec)],check=True,capture_output=True,text=True).stdout)
    assert np.allclose(result['points'],paint.mask_geometry(spec,spec['masks'][0],1000,500)[0])
    assert np.allclose(result['inverse'],spec['masks'][0]['points'])

"""Compound clipping masks preserve even-odd sheet windows across all backends."""
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
from world import map_clips, map_objects as objects, render_studio as rs
from test_clipping_masks import clean, square, alpha, world, SVG
from test_boolean_shapes import rect

ROOT=Path(__file__).parents[1]
MASK={'id':'window','name':'Nested window','rings':[rect(10,10,80,80),rect(30,30,40,40),rect(45,45,10,10)]}


def call(method,*args):
    script="const m=require('./web/render-clips.js');try{console.log(JSON.stringify({result:m[process.argv[1]](...JSON.parse(process.argv[2]))}));}catch(e){console.log(JSON.stringify({error:e.message}));}"
    return json.loads(subprocess.run(['node','-e',script,method,json.dumps(args)],cwd=ROOT,capture_output=True,text=True,check=True).stdout)


def test_canonical_schema_and_reversed_nested_disjoint_rings():
    mask={**MASK,'rings':[r[::-1] for r in MASK['rings'][::-1]]+[rect(-20,-20,10,10)]}
    assert call('validate',[mask])['result']==map_clips.clean_clip_masks([mask])==[mask]
    assert clean({'clip_masks':[mask],'objects':[square(clip='window')]})['clip_masks']==[mask]


@pytest.mark.parametrize('change',['both','extra','empty','touch','cross','self','duplicate','boolean','nan','hex','unicode','overflow','many_rings','many_points','mask_budget','composition_budget','zero_area'])
def test_strict_refusal_parity_and_no_input_mutation(change):
    mask=json.loads(json.dumps(MASK));value=[mask]
    if change=='both':mask['points']=rect(0,0,1,1)
    elif change=='extra':mask['fill_rule']='evenodd'
    elif change=='empty':mask['rings']=[]
    elif change=='touch':mask['rings'][1]=rect(10,30,40,40)
    elif change=='cross':mask['rings'][1]=rect(0,30,40,40)
    elif change=='self':mask['rings'][1]=[[30,30],[70,70],[30,70],[70,30]]
    elif change=='duplicate':mask['rings'][1][1]=mask['rings'][1][0]
    elif change in ('boolean','nan','hex','unicode','overflow'):mask['rings'][0][0][0]={'boolean':True,'nan':float('nan'),'hex':'0x10','unicode':'\u00a010\u00a0','overflow':10**400}[change]
    elif change=='many_rings':mask['rings']=[rect(0,0,1,1)]*33
    elif change=='many_points':mask['rings']=[[[0,0]]*257]
    elif change=='mask_budget':mask['rings']=[[[0,0]]*256]*5
    elif change=='composition_budget':value=[{**mask,'id':f'm{i}','rings':[[[0,0]]*256]*4} for i in range(9)]
    else:mask['rings']=[[[10,10],[20,20],[30,30]]]
    before=json.dumps(value,sort_keys=True)
    with pytest.raises(ValueError):map_clips.clean_clip_masks(value)
    assert 'error' in call('validate',value)
    assert json.dumps(value,sort_keys=True)==before


@pytest.mark.parametrize('number',['1e1',' +10. ','\t10\n','-0'])
def test_decimal_coordinates_canonicalize_identically(number):
    mask={**MASK,'rings':[rect(10,10,80,80)]};mask['rings'][0][0][0]=number
    assert call('validate',[mask])['result']==map_clips.clean_clip_masks([mask])


def test_geometry_conversion_transforms_all_rings_and_keeps_source():
    shape=square(kind='polygon',points=[],rings=[rect(-1,-1,2,2),rect(-.3,-.3,.6,.6)],size=30,angle=37,shear_x=12,shear_y=-9,flip=True)
    before=json.loads(json.dumps(shape))
    script="const c=require('./web/render-clips.js'),t=require('./web/render-transforms.js');console.log(JSON.stringify(c.geometryOf(JSON.parse(process.argv[1]),()=>[],t.toSheet,500)));"
    actual=json.loads(subprocess.run(['node','-e',script,json.dumps(shape)],cwd=ROOT,capture_output=True,text=True,check=True).stdout)
    expected=[objects.transform_points(shape,r,1000,500)/[10,5] for r in shape['rings']]
    for a,b in zip(actual['rings'],expected):np.testing.assert_allclose(a,b,atol=1e-12)
    assert shape==before and len(actual['rings'])==2


def test_coverage_even_odd_islands_winding_and_absolute_tiles():
    whole=np.asarray(map_clips.coverage(MASK,(0,0),(400,200),400,200))
    assert [int(whole[y,x]) for x,y in [(80,100),(140,100),(200,100),(380,100)]]==[255,0,255,0]
    other={**MASK,'rings':[r[::-1] for r in MASK['rings'][::-1]]}
    np.testing.assert_array_equal(whole,map_clips.coverage(other,(0,0),(400,200),400,200))
    tiled=np.zeros_like(whole)
    for y in range(0,200,50):
        for x in range(0,400,100):tiled[y:y+50,x:x+100]=map_clips.coverage(MASK,(x,y),(100,50),400,200)
    np.testing.assert_array_equal(whole,tiled)
    # Cache distinguishes the same shell with and without its hole.
    solid={**MASK,'rings':MASK['rings'][:1]}
    assert map_clips._inside(solid,(0,0),(400,200),400,200)[100,140]==255
    assert map_clips._inside(MASK,(0,0),(400,200),400,200)[100,140]==0


@pytest.mark.parametrize('group',[False,True])
def test_actual_object_group_transformed_opacity_export_and_tiles(world,tmp_path,group):
    artwork=square(clip='' if group else 'window',group='g' if group else '',angle=37,shear_x=12,shear_y=-9,flip=True,opacity=.6,size=100)
    appearance={'clip_masks':[MASK],'objects':[artwork]}
    if group:appearance['object_groups']={'g':{'clip':'window','opacity':.5}}
    whole=alpha(world,appearance);np.testing.assert_array_equal(whole,alpha(world,appearance,tile=128))
    assert whole[128,256]>0 and whole[128,200]==0 and whole[128,90]>0
    assert int(whole.max())== (76 if group else 153)
    manifest=rs.render(world,str(tmp_path/'render'),resolution=512,layers=['objects'],appearance=appearance)
    assert manifest['appearance']['clip_masks']==[MASK]
    svg=ET.parse(tmp_path/'render/objects.svg');path=svg.find(f'.//{SVG}clipPath/{SVG}path')
    assert path.get('fill-rule')==path.get('clip-rule')=='evenodd' and path.get('d').count(' Z')==3
    assert svg.find(f'.//{SVG}clipPath/{SVG}polygon') is None
    if group:assert svg.find(".//*[@data-composite-group='g']").get('clip-path')=='url(#clip-window)'
    else:assert svg.find(".//*[@id='object-stamp-1']").get('clip-path')=='url(#clip-window)'


@pytest.mark.parametrize('name',['🐚'*80,'\x85 coast \x85','\ufeff','\u00a0shell\u00a0'])
def test_compound_unicode_names_match_python_codepoints_and_strip(name):
    mask={**MASK,'name':name}
    assert call('validate',[mask])['result']==map_clips.clean_clip_masks([mask])


@pytest.mark.parametrize('name',['🐚'*81,'\x85','\x1cshell','\x00shell'])
def test_compound_invalid_unicode_names_refuse(name):
    mask={**MASK,'name':name}
    with pytest.raises(ValueError):map_clips.clean_clip_masks([mask])
    assert 'error' in call('validate',[mask])


def test_compound_identifier_newline_refuses():
    mask={**MASK,'id':'clip\n'}
    with pytest.raises(ValueError):map_clips.clean_clip_masks([mask])
    assert 'error' in call('validate',[mask])


def test_long_ring_and_small_positive_part_keep_every_vertex_in_svg_and_conversion():
    circle=[[float(np.cos(t)),float(np.sin(t))] for t in np.linspace(0,2*np.pi,200,endpoint=False)]
    shape=square(kind='polygon',points=[],rings=[circle,rect(-.3,-.3,.6,.6),rect(.6,.6,2e-6,.02)],size=40)
    script="const c=require('./web/render-clips.js'),t=require('./web/render-transforms.js');console.log(JSON.stringify(c.geometryOf(JSON.parse(process.argv[1]),()=>[],t.toSheet,500)));"
    geometry=json.loads(subprocess.run(['node','-e',script,json.dumps(shape)],cwd=ROOT,capture_output=True,text=True,check=True).stdout)
    assert [len(r) for r in geometry['rings']]==[200,4,4]
    mask={'id':'fine','name':'Fine ring',**geometry};assert call('validate',[mask])['result']==map_clips.clean_clip_masks([mask])
    svg=ET.fromstring(objects.svg_document(clean({'clip_masks':[mask],'objects':[square(clip='fine')]}),1000,500))
    path=svg.find(f'.//{SVG}clipPath/{SVG}path');assert path.get('d').count(' L ')==205 and path.get('d').count(' Z')==3
    from world.map_compound import area
    fine=path.get('d').split(' Z')[2].strip().removeprefix('M ')
    coordinates=[[float(v) for v in p.split(',')] for p in fine.split(' L ')]
    assert abs(area(coordinates))>0

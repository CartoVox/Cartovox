"""Compound artwork retains holes through schema, transforms and real exports."""
import json
import subprocess
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PIL import Image
from world import map_objects as objects, render_studio as rs
from test_map_objects import item
from test_render_studio import world
from test_boolean_shapes import js, rect

ROOT=Path(__file__).parents[1]


def donut(**values):
    return item(kind='polygon', points=[], rings=[rect(-1,-1,2,2),rect(-.25,-.25,.5,.5)], **values)


def module_call(name, method, *args):
    script = """
        const mod = require(process.argv[1]);
        try {
            const args = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
            console.log(JSON.stringify({result: mod[process.argv[2]](...args)}));
        } catch (error) {
            console.log(JSON.stringify({error: error.message}));
        }
    """
    result = subprocess.run(
        ['node', '-e', script, str(ROOT / 'web' / name), method],
        input=json.dumps(args), capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def validate_js(value):
    catalog={'object_defaults':objects.DEFAULT,'object_symbols':objects.SYMBOLS}
    return module_call('render-objects.js','validate',value,catalog,[])


def test_nested_rings_winding_and_multiple_positive_parts_survive():
    # A shell with a hole and an island in that hole, plus another disjoint part.
    rings=[rect(-1,-1,1.5,2),rect(-.8,-.8,.9,1.6),rect(-.6,-.2,.3,.4),rect(.7,-.3,.3,.6)]
    shape=item(kind='polygon',points=[],rings=rings)
    assert objects.clean_objects([shape])[0]['rings']==rings
    assert validate_js([shape])['result'][0]['rings']==rings
    reversed_shape={**shape,'rings':[r[::-1] for r in rings[::-1]]}
    assert objects.clean_objects([reversed_shape])
    for p,expected in [([-.9,0],True),([-.7,0],False),([-.5,0],True),([.6,0],False),([.8,0],True)]:
        at=module_call('render-transforms.js','toSheet',shape,p,500)['result']
        assert module_call('render-spatial.js','hits',shape,at['x'],at['y'],500)['result']==expected


@pytest.mark.parametrize('change', ['points','handles','kind','touch','cross','self','nan','boolean','duplicate','too_many','too_many_vertices'])
def test_strict_python_js_import_refusal_matches(change):
    shape=donut()
    if change=='points':shape['points']=rect(-1,-1,2,2)
    elif change=='handles':shape['handles']=[[[0,0],[0,0]]]
    elif change=='kind':shape['kind']='path'
    elif change=='touch':shape['rings'][1]=rect(-1,-.5,.4,1)
    elif change=='cross':shape['rings'][1]=rect(-1.2,-.5,.4,1)
    elif change=='self':shape['rings'][1]=[[0,0],[.4,.4],[0,.4],[.4,0]]
    elif change=='nan':shape['rings'][1][0][0]=float('nan')
    elif change=='boolean':shape['rings'][1][0][0]=True
    elif change=='duplicate':shape['rings'][1][1]=shape['rings'][1][0]
    elif change=='too_many':shape['rings']=[rect(-1,-1,.1,.1)]*33
    else:shape['rings']=[[[np.cos(t),np.sin(t)] for t in np.linspace(0,6,256)] for _ in range(5)]
    with pytest.raises(ValueError):objects.clean_objects([shape])
    assert 'error' in validate_js([shape])


def test_empty_optional_rings_keep_exact_legacy_serialization():
    shape=item(kind='polygon',points=rect(-1,-1,2,2))
    assert objects.clean_objects([{**shape,'rings':[]}])==objects.clean_objects([shape])
    assert validate_js([{**shape,'rings':[]}])['result']==validate_js([shape])['result']


@pytest.mark.parametrize('value',['0x0','0b1','0_1','０','٠','\u00a00\u00a0','\x1c0\x1c',10**400])
def test_compound_nondecimal_and_overflow_coordinates_refuse_consistently(value):
    shape=item(kind='polygon',points=[],rings=[[[-.8,-.8],[value,-.8],[-.8,.8]]])
    with pytest.raises(ValueError):objects.clean_objects([shape])
    assert 'error' in validate_js([shape])


@pytest.mark.parametrize('value',['1e-3',' +.5 ','\t-.5\n','0.','-0'])
def test_compound_decimal_string_coordinates_canonicalize_identically(value):
    shape=item(kind='polygon',points=[],rings=[[[-.8,-.8],[value,-.8],[-.8,.8]]])
    assert validate_js([shape])['result']==objects.clean_objects([shape])


def test_composition_and_boolean_work_preflight_limits():
    huge=[item(id=f'obj-{i}',kind='polygon',points=[],rings=[[[0,0]]*256]*4) for i in range(9)]
    with pytest.raises(ValueError,match='8192'):objects.clean_objects(huge)
    assert '8192' in validate_js(huge)['error']
    circle=[[np.cos(t),np.sin(t)] for t in np.linspace(0,2*np.pi,256,endpoint=False)]
    result=js('booleanRings',[circle,circle],rect(3,0,1,1),'union')
    assert '512 input-edge' in result['error']


def test_compound_boolean_operations_preserve_hole_and_disjoint_positive_part():
    first=donut(size=30)
    extra=item(id='extra',kind='polygon',points=rect(-1,-1,2,2),size=5,x=80)
    original=json.loads(json.dumps([first,extra]))
    result=js('booleanObjects',[first,extra],'union',500)['result']
    assert len(result)==1 and len(result[0]['rings'])==3
    assert [first,extra]==original
    result[0]['id']='combined'
    cleaned=objects.clean_objects(result)[0]
    assert len(cleaned['rings'])==3
    # The smaller polygon inside the original hole can refill it.
    filler=item(id='filler',kind='polygon',points=rect(-1,-1,2,2),size=7.5)
    filled=js('booleanObjects',[first,filler],'union',500)['result']
    assert len(filled)==1 and 'rings' not in filled[0]


@pytest.mark.parametrize('angle,flip,sx,sy',[(0,False,0,0),(37,True,12,-9),(-123,False,-25,18)])
def test_transformed_compound_point_and_box_selection_excludes_holes(angle,flip,sx,sy):
    shape=donut(size=30,angle=angle,flip=flip,shear_x=sx,shear_y=sy)
    for point,expected in [([0,0],False),([.7,0],True),([1.3,0],False)]:
        at=module_call('render-transforms.js','toSheet',shape,point,500)['result']
        assert module_call('render-spatial.js','hits',shape,at['x'],at['y'],500)['result']==expected
    assert module_call('render-spatial.js','meets',shape,{'left':499,'right':501,'top':249,'bottom':251},500)['result'] is False
    resized=module_call('render-transforms.js','resize',[shape],{'x':500,'y':250},1.1,500)['result']['objects'][0]
    assert resized['rings']==shape['rings']
    rotated=module_call('render-transforms.js','rotate',[shape],{'x':500,'y':250},10,500)['result'][0]
    assert rotated['rings']==shape['rings']


def test_svg_and_raster_have_transparent_holes_and_retained_positive_fill(world,tmp_path):
    shape=donut(size=40,fill='#ff0000',stroke='#ff0000',opacity=.4)
    result=objects.clean_objects([shape])
    manifest=rs.render(world,str(tmp_path/'compound'),resolution=512,layers=['objects'],appearance={'objects':result})
    assert manifest['appearance']['objects']==result
    svg=ET.parse(tmp_path/'compound/objects.svg')
    paths=svg.findall('.//{http://www.w3.org/2000/svg}path')
    assert len(paths)==1 and paths[0].get('fill-rule')=='evenodd' and paths[0].get('d').count(' Z')==2
    source=rs.Source(world);plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':result})
    rendered=rs.render_tile(source,plan,'objects',rs.tile_grid(512,512)[0])
    assert rendered[128,256,3]==0
    assert rendered[128,326,3]==102
    # A transparent hole reveals previous artwork without erasing it.
    below=item(id='below',kind='rectangle',size=60,fill='#0000ff',stroke='#0000ff')
    plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':[below,shape]})
    layered=rs.render_tile(source,plan,'objects',rs.tile_grid(512,512)[0])
    np.testing.assert_array_equal(layered[128,256], [0,0,255,255])
    np.testing.assert_array_equal(layered[128,326], [102,0,153,255])


def test_single_outline_consumers_refuse_compound_without_mutation():
    shape=donut();before=json.loads(json.dumps(shape))
    assert 'cannot be flattened' in module_call('render-lettering.js','copyPath',shape,{'object_symbols':objects.SYMBOLS})['error']
    assert 'cannot be flattened' in js('sample',shape)['error']
    script="const c=require('./web/render-clips.js'),t=require('./web/render-transforms.js');const x=JSON.parse(process.argv[1]);try{c.outlineOf(x,()=>[],t.toSheet,500);console.log('{}')}catch(e){console.log(JSON.stringify({error:e.message}))}"
    checked=json.loads(subprocess.run(['node','-e',script,json.dumps(shape)],cwd=ROOT,capture_output=True,text=True,check=True).stdout)
    assert 'need rings' in checked['error']
    assert shape==before


@pytest.mark.parametrize('angle,flip,sx,sy',[(0,False,0,0),(37,True,12,-9)])
def test_compound_raster_is_exact_across_tile_seams(world,angle,flip,sx,sy):
    shape=donut(size=40,opacity=.6,angle=angle,flip=flip,shear_x=sx,shear_y=sy)
    shape['rings'].append(rect(-.1,-.1,.2,.2))  # positive island within the hole
    plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':[shape]})
    source=rs.Source(world)
    whole=rs.render_tile(source,plan,'objects',rs.tile_grid(512,512)[0])
    tiled=np.zeros_like(whole)
    for tile in rs.tile_grid(512,128):
        pixels=rs.render_tile(source,plan,'objects',tile)
        tiled[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=pixels
    np.testing.assert_array_equal(tiled,whole)
    assert 0<whole[...,3].max()<=153


def test_export_keeps_over_128_anchors_and_small_positive_ring():
    circle=[[float(np.cos(t)),float(np.sin(t))] for t in np.linspace(0,2*np.pi,200,endpoint=False)]
    # Small but safely positive: rounding to the old .4f SVG precision would
    # collapse its two distinct x coordinates on a 1,000 pixel export.
    tiny=rect(.6,.6,2e-8,.02)
    shape=item(kind='polygon',points=[],rings=[circle,rect(-.3,-.3,.6,.6),tiny],size=10)
    clean=objects.clean_objects([shape])[0]
    assert [len(r) for r in clean['rings']]==[200,4,4]
    svg=ET.fromstring(objects.svg_document({'objects':[clean]},1000,500))
    path=svg.find('.//{http://www.w3.org/2000/svg}path')
    assert path.get('d').count(' L ')==205 and path.get('d').count(' Z')==3
    from world.map_compound import area
    exported=path.get('d').split(' Z')[2].strip().removeprefix('M ')
    ring=[[float(v) for v in p.split(',')] for p in exported.split(' L ')]
    assert area(ring)>0


@pytest.mark.parametrize('operation', ['union','intersection','subtract'])
def test_compound_kernel_matches_independent_analytic_point_truth(operation):
    from world.map_compound import inside
    a=[rect(0,0,10,10),rect(2,2,6,6),rect(4,4,2,2)]
    b=[rect(5,-1,7,12),rect(6,1,4,8)]
    result=js('booleanRings',a,b,operation)['result']
    for x in np.arange(-.75,12,.5):
        for y in np.arange(-.75,11,.5):
            # Quarter-offset samples avoid all authored integral boundaries.
            av=(0<x<10 and 0<y<10) and (not (2<x<8 and 2<y<8) or (4<x<6 and 4<y<6))
            bv=(5<x<12 and -1<y<11) and not (6<x<10 and 1<y<9)
            expected=av or bv if operation=='union' else av and bv if operation=='intersection' else av and not bv
            assert bool(sum(inside([x,y],r) for r in result)%2)==expected


def test_authored_compound_erase_mask_uses_brush_path_not_first_ring(world,tmp_path):
    from world import map_paint
    shape=donut(size=40,fill='#ff0000',stroke='#ff0000')
    stroke={'points':[[.7,-.3],[.7,.3]],'width':.2,'feather':0,'opacity':1,'mode':'erase'}
    points,_,_=map_paint.mask_geometry(shape,stroke,512,256)
    np.testing.assert_array_equal(points,objects.transform_points(shape,stroke['points'],512,256))
    source=rs.Source(world)
    shape['masks']=[stroke]
    plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':[shape]})
    pixels=rs.render_tile(source,plan,'objects',rs.tile_grid(512,512)[0])
    assert pixels[128,326,3]==0  # brush erases only this filled strip
    assert pixels[128,185,3]==255  # opposite shell remains
    assert pixels[128,256,3]==0  # original hole remains transparent
    manifest=rs.render(world,str(tmp_path/'masked-compound'),resolution=512,layers=['objects'],appearance={'objects':[shape]})
    assert manifest['appearance']['objects'][0]['masks']==[stroke]
    svg=ET.parse(tmp_path/'masked-compound/objects.svg')
    assert svg.find('.//{http://www.w3.org/2000/svg}path[@fill-rule="evenodd"]') is not None
    brush=svg.find('.//{http://www.w3.org/2000/svg}mask//{http://www.w3.org/2000/svg}polyline')
    exported=[[float(v) for v in p.split(',')] for p in brush.get('points').split()]
    np.testing.assert_array_equal(exported,points)

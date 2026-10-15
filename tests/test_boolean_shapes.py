"""Bounded Boolean author drawings keep separate parts and preserve holes."""
import json
import subprocess
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from world import map_objects as objects, render_studio as rs
from test_map_objects import item
from test_render_studio import world

MODULE = Path(__file__).parents[1] / 'web/render-curves.js'


def js(method, *args):
    script = "const c=require(process.argv[1]);try{console.log(JSON.stringify({result:c[process.argv[2]](...JSON.parse(process.argv[3]))}));}catch(e){console.log(JSON.stringify({error:e.message}));}"
    return json.loads(subprocess.run(['node', '-e', script, str(MODULE), method, json.dumps(args)], capture_output=True, text=True, check=True).stdout)


def rect(x, y, w, h):
    return [[x,y],[x+w,y],[x+w,y+h],[x,y+h]]


def area(rings):
    return sum(abs(sum(p[0]*q[1]-p[1]*q[0] for p,q in zip(r,r[1:]+r[:1]))/2) for r in rings)


@pytest.mark.parametrize('operation,expected', [('union',150), ('intersection',50), ('subtract',50)])
def test_overlap_shared_edges_and_winding(operation, expected):
    a,b=rect(0,0,10,10),rect(5,0,10,10)
    result=js('booleanRings',a,b,operation)['result']
    assert area(result)==expected
    assert result==js('booleanRings',a,b,operation)['result']
    assert area(js('booleanRings',a[::-1],b[::-1],operation)['result'])==expected


def test_separate_parts_empty_identical_and_holes():
    a,b=rect(0,0,10,10),rect(20,0,10,10)
    assert len(js('booleanRings',a,b,'union')['result'])==2
    assert js('booleanRings',a,b,'intersection')['result']==[]
    assert js('booleanRings',a,a,'subtract')['result']==[]
    assert area(js('booleanRings',a,a,'union')['result'])==100
    hole=js('booleanRings',a,rect(2,2,3,3),'subtract')['result']
    assert len(hole)==2
    assert sum(sum(p[0]*q[1]-p[1]*q[0] for p,q in zip(r,r[1:]+r[:1]))/2 for r in hole)==91
    # A crossing strip splits subtraction into two separately saved shapes.
    result=js('booleanRings',a,rect(4,-2,2,14),'subtract')['result']
    assert len(result)==2 and area(result)==80


@pytest.mark.parametrize('a,b',[
    ([[0,0],[10,10],[0,10],[10,0]],rect(0,0,10,10)),
    ([[0,0],[1,0],[2,0]],rect(0,0,10,10)),
    (rect(0,0,10,10),rect(10,10,10,10)),
])
def test_unsupported_geometry_is_refused(a,b):
    assert 'error' in js('booleanRings',a,b,'union')


def test_a_result_wider_than_four_to_one_is_encoded_and_kept_exactly():
    # Two 300 x 20 sheet-unit bars: their union is 400 x 20.
    bar=lambda identity,x:item(id=identity,kind='polygon',x=x,y=5,size=7.5,aspect=4,
                              points=[[-1,-10/37.5],[1,-10/37.5],[1,10/37.5],[-1,10/37.5]])
    a,b=bar('a',40),bar('b',50)
    union=js('booleanObjects',[a,b],'union',500)['result']
    assert len(union)==1 and union[0]['aspect']==4
    union[0]['id']='union'
    cleaned=objects.clean_objects(union)[0]
    corners=objects.transform_points(cleaned,cleaned['points'],1000,500)
    assert np.allclose(sorted(map(tuple,np.round(corners,6))),[(250,15),(250,35),(650,15),(650,35)])


@pytest.mark.parametrize('operation,offset',[('intersection',60),('subtract',20)])
def test_an_empty_result_is_refused_and_keeps_both_originals(operation,offset):
    square=lambda identity,x,size:item(id=identity,kind='polygon',x=x,y=50,size=size,points=rect(-1,-1,2,2))
    result=js('booleanObjects',[square('a',20,2),square('b',offset,5)],operation,500)
    assert 'The originals were kept' in result['error']


def test_frames_multipart_schema_and_no_mutation():
    a=item(kind='polygon',points=rect(-1,-1,2,2),size=20,angle=37,shear_x=12,flip=True)
    b={**a,'id':'second','x':80,'angle':-23}
    originals=json.loads(json.dumps([a,b]))
    result=js('booleanObjects',[a,b],'union',500)['result']
    assert len(result)==2 and [a,b]==originals
    for n,r in enumerate(result):r['id']=f'boolean-{n}'
    cleaned=objects.clean_objects(result)
    for source,output in zip([a,b],cleaned):
        before=objects.transform_points(source,source['points'],1000,500)
        after=objects.transform_points(output,output['points'],1000,500)
        # Either winding and a cyclic starting vertex are legitimate.
        assert all(np.min(np.linalg.norm(after-p,axis=1))<1e-8 for p in before)
        assert not output['handles'] and not output.get('linked_handles')
    assert 'error' in js('booleanObjects',[a,{**b,'clip':'mask'}],'union',500)
    assert 'error' in js('booleanObjects',[{**a,'origin':'terrain'},b],'union',500)
    styled=js('booleanObjects',[{**a,'opacity':.4,'fill':'#aabbcc'},b],'union',500)['result']
    assert all(r['opacity']==.4 and r['fill']=='#aabbcc' for r in styled)


def test_boolean_multipart_saved_svg_and_raster(world,tmp_path):
    a=item(kind='polygon',points=rect(-1,-1,2,2),size=20,x=25)
    b={**a,'id':'second','x':75}
    result=js('booleanObjects',[a,b],'union',500)['result']
    for i,r in enumerate(result):r['id']=f'boolean-{i}'
    manifest=rs.render(world,str(tmp_path/'boolean'),resolution=512,layers=['objects'],appearance={'objects':result})
    assert manifest['appearance']['objects']==objects.clean_objects(result)
    root=ET.parse(tmp_path/'boolean/objects.svg')
    assert len(root.findall('.//{http://www.w3.org/2000/svg}polygon'))==2
    source=rs.Source(world)
    plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':result})
    rendered=rs.render_tile(source,plan,'objects',rs.tile_grid(512,512)[0])
    assert rendered[...,3].any()


def test_concave_results_and_curve_sampling_are_bounded():
    a=[[0,0],[10,0],[10,3],[3,3],[3,10],[0,10]]
    b=rect(2,2,6,6)
    assert area(js('booleanRings',a,b,'intersection')['result'])==11
    assert area(js('booleanRings',a,b,'union')['result'])==76
    shape=item(kind='polygon',size=20,points=[[-1,0],[0,-1],[1,0],[0,1]])
    script="const c=require(process.argv[1]),v=JSON.parse(process.argv[2]);v.handles=c.smooth(v);const b={...v,id:'second',x:80};console.log(JSON.stringify(c.booleanObjects([v,b],'union',500)));"
    result=json.loads(subprocess.run(['node','-e',script,str(MODULE),json.dumps(shape)],capture_output=True,text=True,check=True).stdout)
    assert len(result)==2
    assert all(4<len(r['points'])<=128 and r['handles']==[] for r in result)
    for i,r in enumerate(result):r['id']=f'sampled-{i}'
    assert objects.clean_objects(result)


def test_geometry_limits_and_refusal_leave_operands_unchanged():
    a=item(kind='polygon',points=rect(-1,-1,2,2),size=40)
    b={**a,'id':'second','size':10}
    original=json.loads(json.dumps([a,b]))
    compound=js('booleanObjects',[a,b],'subtract',500)['result']
    assert len(compound)==1 and len(compound[0]['rings'])==2 and compound[0]['points']==[]
    assert [a,b]==original
    assert 'error' in js('booleanRings',[[0,0]]*257,rect(0,0,10,10),'union')
    assert 'error' in js('booleanRings',rect(1e9,0,10,10),rect(0,0,10,10),'union')


@pytest.mark.parametrize('width',[1e-11,1e-8,1e-7])
def test_positive_narrow_intersection_is_refused_not_erased(width):
    a=rect(0,0,10,10);b=rect(10-width,0,10+width,10)
    assert 'too close' in js('booleanRings',a,b,'intersection')['error']
    # Exact coincidence still has a well-defined, supported boundary.
    assert area(js('booleanRings',a,a,'intersection')['result'])==100


def test_pathological_simple_comb_crossings_have_preflight_budget():
    def comb(n=32):
        points=[[0,0],[100,0]]
        for i in range(n):
            points.extend([[100,2*i+1],[1,2*i+1]])
            if i<n-1:points.extend([[1,2*i+2],[100,2*i+2]])
        points.append([0,2*n-1])
        return points
    a=comb();b=[[y,x] for x,y in a]
    result=js('booleanRings',a,b,'intersection')
    assert 'too complex' in result['error']


def test_sixty_four_cubic_anchors_keep_handle_bulges():
    points=[[.5*np.cos(t),.5*np.sin(t)] for t in np.linspace(0,2*np.pi,64,endpoint=False)]
    shape=item(kind='polygon',size=20,points=points,handles=[[[1.5*x,1.5*y],[1.5*x,1.5*y]] for x,y in points])
    second={**shape,'id':'second','x':85}
    result=js('booleanObjects',[shape,second],'union',500)['result']
    assert len(result)==2
    assert all(len(r['points'])<=128 for r in result)
    # In sheet units source anchors span 100 units. Cubic midpoint bulges
    # must survive the disclosed straight-edge approximation.
    assert result[0]['size']>12

"""Cubic drawings preserve geometry, masks, text paths and editable exports."""
import json
import subprocess
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from world import map_objects as objects, map_curves as curves, render_studio as rs
from test_map_objects import item, png_asset
from test_map_paint import stroke
from test_render_studio import world


def curve(**kw):
    return item(kind='path',size=80,points=[[-1,0],[0,.3],[1,0]],handles=[[[-1,0],[-.8,-1]],[[-.4,.9],[.5,-.8]],[[.7,1],[1,0]]],**kw)


def browser(code,value):
    script="const api=require(process.argv[1]),value=JSON.parse(process.argv[2]);"+code
    return json.loads(subprocess.run(['node','-e',script,str(Path(__file__).parents[1]/'web/render-curves.js'),json.dumps(value)],text=True,capture_output=True,check=True).stdout)


@pytest.mark.parametrize('kind',['path','polygon'])
@pytest.mark.parametrize('dash',['solid','dashed','dotted'])
def test_transformed_curves_with_textures_masks_and_shadows_have_exact_tile_joins(world,kind,dash):
    spec=curve(angle=43,aspect=2,flip=True,texture='art-1',dash=dash,blur=2,shadow=.7,masks=[stroke()],width=10)
    spec['kind']=kind
    plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':[spec],'assets':[png_asset()]})
    source=rs.Source(world);whole=rs.render_tile(source,plan,'objects',rs.tile_grid(512,512)[0]);stitched=np.zeros_like(whole);cache={}
    for tile in rs.tile_grid(512,128):stitched[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=rs.render_tile(source,plan,'objects',tile,cache=cache)
    assert whole[...,3].any()
    assert np.array_equal(whole,stitched)
    # Mask paths never inherit the drawing's cubic handles.
    from world.map_paint import mask_geometry
    assert len(mask_geometry(spec,spec['masks'][0],512,256)[0])==3


def test_subdivision_retains_curve_shape_and_closed_edge():
    def evaluate(s,t):
        u=1-t;return u**3*s[0]+3*u*u*t*s[1]+3*u*t*t*s[2]+t**3*s[3]
    for kind,index in [('path',0),('polygon',2)]:
        original=curve();original['kind']=kind
        divided=browser('api.split(value,'+str(index)+');process.stdout.write(JSON.stringify(value));',original)
        before=list(curves.segments(original['points'],original['handles'],kind=='polygon'))[index]
        after=list(curves.segments(divided['points'],divided['handles'],kind=='polygon'))[index:index+2]
        assert len(divided['points'])==4
        for t in np.linspace(0,1,41):
            actual=evaluate(after[0] if t<=.5 else after[1],t*2 if t<=.5 else (t-.5)*2)
            assert np.allclose(evaluate(before,t),actual,atol=1e-12)


def test_flatten_preserves_loop_with_coincident_endpoints_and_accuracy():
    points=[[0,0],[0,0]];handles=[[[0,0],[100,200]],[[-100,200],[0,0]]]
    path=curves.flatten(points,handles)
    assert len(path)>20 and path[:,1].max()>140
    assert np.array_equal(path[0],path[-1])
    dense=[]
    s=list(curves.segments(points,handles))[0]
    for t in np.linspace(0,1,500):
        u=1-t;p=u**3*s[0]+3*u*u*t*s[1]+3*u*t*t*s[2]+t**3*s[3]
        a=path[:-1];d=np.diff(path,axis=0);f=np.clip(np.sum((p-a)*d,axis=1)/np.sum(d*d,axis=1),0,1)
        dense.append(np.linalg.norm(p-(a+f[:,None]*d),axis=1).min())
    assert max(dense)<.25


@pytest.mark.parametrize('change',[
    {'handles':None},{'handles':[[[0,0],[0,0]]]},
    {'handles':[[[True,0],[0,0]]]*3},{'handles':[[[2,0],[0,0]]]*3},
    {'handles':[[[0,'NaN'],[0,0]]]*3},{'kind':'tree'},
    {'points':[[0,0]]*65,'handles':[[[0,0],[0,0]]]*65},
])
def test_malformed_curves_are_rejected_on_both_sides(change):
    spec={**curve(),**change}
    with pytest.raises(ValueError):objects.clean_objects([spec])
    result=browser("let rejected=false;try{api.validate(value.handles,value.kind,value.points);}catch(_){rejected=true;}process.stdout.write(JSON.stringify(rejected));",spec)
    assert result


def test_smoothing_validation_and_caption_sampling():
    spec=item(kind='polygon',points=[[-1,0],[0,-1],[1,0],[0,1]])
    smooth=browser('value.handles=api.smooth(value);process.stdout.write(JSON.stringify(value));',spec)
    assert objects.clean_objects([smooth])[0]==smooth
    path=browser('process.stdout.write(JSON.stringify(api.sample(value)));',smooth)
    assert 100<len(path)<=256 and path[0]==path[-1]
    module=Path(__file__).parents[1]/'web/render-lettering.js'
    script="const api=require(process.argv[1]),o=JSON.parse(process.argv[2]);process.stdout.write(JSON.stringify(api.copyPath(o,{})));"
    copied=json.loads(subprocess.run(['node','-e',script,str(module),json.dumps(smooth)],text=True,capture_output=True,check=True).stdout)
    assert len(copied)==len(path)
    assert np.allclose(copied,np.asarray(path)*spec['size']/2)


def test_svg_keeps_native_cubic_handles_and_recipe_roundtrip(world,tmp_path):
    spec=curve(angle=31,flip=True)
    manifest=rs.render(world,str(tmp_path/'curve'),resolution=512,layers=['objects'],appearance={'objects':[spec]})
    assert manifest['appearance']['objects']==objects.clean_objects([spec])
    root=ET.parse(tmp_path/'curve/objects.svg');ns={'s':'http://www.w3.org/2000/svg'}
    path=root.find('.//s:path',ns)
    assert path is not None and path.get('d').count('C')==2
    assert root.find('.//s:polyline',ns) is None
    restored=rs.render(world,str(tmp_path/'again'),resolution=512,layers=['objects'],appearance=manifest['appearance'])
    assert np.array_equal(rs.flatten(manifest,str(tmp_path/'curve')),rs.flatten(restored,str(tmp_path/'again')))

"""Continuous cubic hull certificates retain holes, portable geometry and refusals."""
import copy
import hashlib
import json
import os
import subprocess
from pathlib import Path
import types
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from world import map_objects, render_studio as rs
from test_map_objects import item
from test_boolean_shapes import rect
from test_compound_booleans import validate_js, module_call
from test_curve_numeric_handles import node
from test_compound_ring_anchors import legacy_shape
from test_render_studio import world

ROOT=Path(__file__).resolve().parents[1]
BASELINE=ROOT/'tests/fixtures/delta-v9/compound-handles-21b24bfc'


def compound_curves(**kwargs):
    return item(kind='polygon',points=[],rings=[rect(-.9,-.9,1.5,1.8),rect(-.4,-.4,.8,.8),rect(-.1,-.1,.2,.2),rect(.65,-.1,.15,.2)],**kwargs)


def run(value,code):
    return node("let error='';try{"+code+"}catch(e){error=e.message;}console.log(JSON.stringify({value,error}));",value)


def curved(**kwargs):
    result=run(compound_curves(**kwargs),'api.curveRing(value,1);')
    assert not result['error']
    return result['value']


def test_smooth_active_ring_preserves_every_ring_and_both_reader_contracts():
    original=compound_curves(angle=31,aspect=1.5,flip=True,shear_x=12,shear_y=-9)
    edited=run(original,'api.curveRing(value,1);')['value']
    assert edited['rings']==original['rings'] and edited['points']==edited['handles']==[]
    assert [len(h) for h in edited['ring_handles']]==[0,4,0,0]
    assert map_objects.clean_objects([edited])==validate_js([edited])['result']==[edited]
    assert 'ring_linked_handles' not in edited
    assert module_call('render-curves.js','ringsPath',edited['rings'],edited['ring_handles'])['result'].count('C ')==4


def test_numeric_linked_and_anchor_moves_keep_precision_length_and_atomic_geometry():
    value=curved()
    value['ring_linked_handles']=[[],[True,False,False,False],[],[]]
    target=[-.254321098765432,-.554321098765432]
    result=run(value,f'api.setRingHandle(value,1,0,1,{json.dumps(target)});')
    assert not result['error']
    edited=result['value'];anchor=np.asarray(value['rings'][1][0])
    out=np.asarray(edited['ring_handles'][1][0][1])-anchor
    incoming=np.asarray(edited['ring_handles'][1][0][0])-anchor
    assert np.linalg.norm(incoming)==pytest.approx(np.linalg.norm(np.asarray(value['ring_handles'][1][0][0])-anchor))
    assert out[0]*incoming[1]-out[1]*incoming[0]==pytest.approx(0,abs=1e-14)
    assert edited['ring_handles'][1][0][1]==target
    assert edited['rings']==value['rings']
    before=copy.deepcopy(edited)
    moved=run(edited,'api.setRingAnchor(value,1,0,[-.39,-.39]);')
    assert not moved['error']
    np.testing.assert_allclose(np.asarray(moved['value']['ring_handles'][1][0])-np.asarray(before['ring_handles'][1][0]),[[.01,.01],[.01,.01]],atol=1e-15)
    assert map_objects.clean_objects([moved['value']])==validate_js([moved['value']])['result']


@pytest.mark.parametrize('point',[[2,0],['',0],[True,0],[None,0],['0x1',0],['1_0',0],['NaN',0],[-.6,-.8],[.8,-.8]])
def test_invalid_loop_crossing_and_touching_handle_edits_refuse_atomically(point):
    before=curved()
    result=run(before,f'api.setRingHandle(value,1,0,1,{json.dumps(point)});')
    assert result['error'] and result['value']==before


def test_zero_handle_link_policy_and_straight_ring_edits_beside_curves_have_explicit_contracts():
    value=curved();value['ring_linked_handles']=[[],[True,False,False,False],[],[]]
    result=run(value,'api.setRingHandle(value,1,0,1,value.rings[1][0]);')
    assert not result['error']
    assert result['value']['ring_handles'][1][0][0]==value['ring_handles'][1][0][0]
    # Straight rings beside a curved one split and lose anchors as straight rings.
    for code in ['api.splitRing(value,0,0);','api.removeRingAnchor(value,2,0);']:
        result=run(value,code);assert not result['error'] and result['value']['ring_handles']==value['ring_handles']
        assert map_objects.clean_objects([result['value']])==validate_js([result['value']])['result']==[result['value']]
    result=run(value,'api.curveRing(value,1,true);')
    assert not result['error'] and 'ring_handles' not in result['value'] and 'ring_linked_handles' not in result['value']


@pytest.mark.parametrize('key,value',[('ring_handles',None),('ring_handles',[[]]),('ring_handles',[[[[0,0],[0,0]]]]),('ring_linked_handles',None),('ring_linked_handles',[[True]]),('ring_linked_handles',[[],[1,False,False,False],[],[]])])
def test_both_readers_reject_orphan_malformed_and_nonboolean_rows(key,value):
    authored=curved();authored[key]=value
    with pytest.raises(ValueError):map_objects.clean_objects([authored])
    assert validate_js([authored])['error']
    orphan=item(**{key:value})
    with pytest.raises(ValueError):map_objects.clean_objects([orphan])
    assert validate_js([orphan])['error']


def test_control_hull_certificate_catches_short_crossings_and_uncertain_near_touch():
    value=curved()
    # Both endpoints stay unchanged; the control polygon would enter the island.
    value['ring_handles'][1][0][1]=[-.2,0]
    value['ring_handles'][1][1][0]=[.2,0]
    with pytest.raises(ValueError,match='hulls'):map_objects.clean_objects([value])
    assert 'hulls' in validate_js([value])['error']


def test_ring_checks_compare_only_edges_that_come_near_each_other(monkeypatch):
    # Comparing every edge with every other made a capped compound take
    # seconds on every plan and save; a sweep compares only near neighbours.
    from test_compound_ring_edits import circle
    from world import map_compound
    counts={'touch':0,'separated':0}
    touch,separated=map_compound._touch,map_compound._separated
    def counted_touch(*args):
        counts['touch']+=1
        return touch(*args)
    def counted_separated(*args):
        counts['separated']+=1
        return separated(*args)
    monkeypatch.setattr(map_compound,'_touch',counted_touch)
    monkeypatch.setattr(map_compound,'_separated',counted_separated)
    straight=[circle(.2+i*.2,256) for i in range(4)]
    assert map_compound.clean_rings(straight,'polygon',[],[])==straight
    curved=[circle(.1+i*.2,64) for i in range(4)]
    handles=[[[p,p] for p in r] for r in curved]
    assert map_compound.clean_ring_handles(handles,curved)==handles
    # Every pair would be about 524,000 and 32,600 comparisons.
    assert counts['touch']<5_000 and counts['separated']<2_000
    # The same refusals as before, at the same first fault.
    touching=[r[:] for r in straight]
    touching[1][5]=list(straight[0][5])
    with pytest.raises(ValueError,match='cannot cross or touch'):map_compound.clean_rings(touching,'polygon',[],[])
    assert 'cannot cross or touch' in node("let error='';try{api.validateRings(value,'polygon',[],[]);}catch(e){error=e.message;}console.log(JSON.stringify({error}));",touching)['error']


def test_budget_64_per_ring_256_curved_total_and_all_straight_limits_retained():
    from test_compound_ring_edits import circle
    rings=[circle(.1+i*.2,64) for i in range(4)]
    accepted=item(kind='polygon',points=[],rings=rings,ring_handles=[[[p,p] for p in r] for r in rings])
    assert map_objects.clean_objects([accepted])==validate_js([accepted])['result']==[accepted]
    for n,rings in [(65,[circle(.9,65)]),(320,[circle(.1+i*.15,64) for i in range(5)])]:
        authored=item(kind='polygon',points=[],rings=rings,ring_handles=[[[p,p] for p in r] for r in rings])
        with pytest.raises(ValueError,match='64|256'):map_objects.clean_objects([authored])
        assert validate_js([authored])['error']


def test_curved_fill_hit_caption_copy_svg_and_saved_pixel_reload(world,tmp_path):
    authored=curved(size=30,fill='#ff0000',stroke='#ff0000',opacity=.4,angle=17,aspect=1.1,flip=True,shear_x=8)
    source=Path(world);before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir() if p.is_file()}
    first=rs.render(world,str(tmp_path/'first'),resolution=512,layers=['objects'],appearance={'objects':[authored]})
    second=rs.render(world,str(tmp_path/'again'),resolution=512,layers=['objects'],appearance=first['appearance'])
    assert first['appearance']['objects']==second['appearance']['objects']==[authored]
    np.testing.assert_array_equal(rs.flatten(first,str(tmp_path/'first')),rs.flatten(second,str(tmp_path/'again')))
    tree=ET.parse(tmp_path/'first/objects.svg');paths=tree.findall('.//{http://www.w3.org/2000/svg}path')
    assert len(paths)==1 and paths[0].get('fill-rule')=='evenodd' and paths[0].get('d').count('C ')==4 and paths[0].get('d').count('Z')==4
    for p,truth in [([-.8,0],True),([-.3,0],False),([0,0],True),([.7,0],True),([0,-.48],False)]:
        at=module_call('render-transforms.js','toSheet',authored,p,750)['result']
        assert module_call('render-spatial.js','hits',authored,at['x'],at['y'],750)['result']==truth
    copied=module_call('render-lettering.js','copyPath',authored,{'object_symbols':map_objects.SYMBOLS},1)
    assert not copied.get('error') and len(copied['result'])>5
    from test_compound_curved_edits import clip_geometry
    assert all(len(r)>4 for r in clip_geometry(authored)['result']['rings'][1:2])
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir() if p.is_file()}
    if os.environ.get('ATLAS_COMPOUND_HANDLES_EVIDENCE'):
        import shutil
        folder=Path(os.environ['ATLAS_COMPOUND_HANDLES_EVIDENCE'])/'source';folder.mkdir(parents=True,exist_ok=True)
        for name in ['objects.svg','render_manifest.json']:shutil.copyfile(tmp_path/'first'/name,folder/name)
        raster=next(layer['file'] for layer in first['layers'] if layer['id']=='objects')
        shutil.copyfile(tmp_path/'first'/raster,folder/'objects.png')
        (folder/'receipt.json').write_text(json.dumps({'authored':authored,'exact_save_reload':True,'exact_rgba_pixels':True,'unchanged_world_sources':before,'caption_points':len(copied['result']),'evenodd_paths':4,'cubic_segments':4},indent=2)+'\n')


def test_ordinary_and_straight_compound_svg_pixels_schema_match_pinned_baseline(world,tmp_path):
    from test_curve_numeric_handles import drawing
    pinned=BASELINE
    old=types.ModuleType('world._compound_handles_baseline');old.__package__='world'
    exec(compile((pinned/'map_objects.py').read_text(),str(pinned/'map_objects.py'),'exec'),old.__dict__)
    authored=[item(id='default'),drawing(id='curve'),compound_curves(id='straight')]
    legacy=legacy_shape(old,authored)
    assert old.clean_objects(legacy)==legacy and map_objects.clean_objects(legacy)==map_objects.clean_objects(authored)==authored
    assert old.svg_document({'objects':legacy},512,256)==map_objects.svg_document({'objects':authored},512,256)
    plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':authored})
    window=rs._Window(None,plan,rs.tile_grid(512,512)[0],None)
    np.testing.assert_array_equal(old.render_objects(window,{}),map_objects.render_objects(window,{}))
    code="""const fs=require('fs'),Module=require('module'),path=require('path');const base=process.argv[1],values=JSON.parse(process.argv[2]),catalog=JSON.parse(process.argv[3]);function load(file,filename){const m=new Module(filename);m.filename=filename;m.paths=Module._nodeModulePaths(path.dirname(filename));m._compile(fs.readFileSync(file,'utf8'),filename);return m.exports;}const old=load(base+'/render-objects.js',process.cwd()+'/web/render-objects.js'),current=require('./web/render-objects.js');if(JSON.stringify(old.validate(values,catalog))!==JSON.stringify(current.validate(values,catalog)))throw Error('legacy schema changed');console.log('exact');"""
    code=code.replace("console.log('exact');", """const oldC=load(base+'/render-curves.js',process.cwd()+'/web/render-curves.js'),currentC=require('./web/render-curves.js');
      for(const op of ['smooth','split','remove','setHandle','path','sample','setRingAnchor','splitRing','removeRingAnchor']){
        const run=api=>{const v=structuredClone(values[op.includes('Ring')?2:1]);let result;
          if(op==='smooth'||op==='path'||op==='sample')result=api[op](v);
          else if(op==='setHandle')result=api[op](v,1,1,[.3,.4]);
          else if(op==='setRingAnchor')result=api[op](v,1,0,[-.39,-.39]);
          else if(op==='splitRing'||op==='removeRingAnchor')result=api[op](v,2,0);
          else result=api[op](v,1);return JSON.stringify({v,result});};
        if(run(oldC)!==run(currentC))throw Error('legacy operation changed: '+op);
      }console.log('exact');""")
    assert subprocess.run(['node','-e',code,str(pinned),json.dumps(authored),json.dumps({'object_defaults':map_objects.DEFAULT,'object_symbols':map_objects.SYMBOLS})],cwd=ROOT,text=True,capture_output=True,check=True).stdout.strip()=='exact'
    if os.environ.get('ATLAS_COMPOUND_HANDLES_EVIDENCE'):
        folder=Path(os.environ['ATLAS_COMPOUND_HANDLES_EVIDENCE'])/'source';folder.mkdir(parents=True,exist_ok=True)
        svg=map_objects.svg_document({'objects':authored},512,256)
        pixels=map_objects.render_objects(window,{})
        (folder/'legacy-receipt.json').write_text(json.dumps({'baseline':'21b24bfc607d499d414b8ddf28914bc9251f26e1','authored':authored,
            'exact_backend_and_frontend_schema':True,'exact_svg':True,'exact_rgba_pixels':True,'exact_curve_and_ring_operations':True,
            'svg_sha256':hashlib.sha256(svg.encode()).hexdigest(),'rgba_sha256':hashlib.sha256(pixels.tobytes()).hexdigest(),
            'baseline_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in pinned.iterdir()}},indent=2)+'\n')
        (folder/'legacy.svg').write_text(svg)
        from PIL import Image
        Image.fromarray(pixels).save(folder/'legacy.png')


def test_live_sight_reader_uses_curved_ring_boundaries_and_pinned_straight_control():
    authored=curved(height=10)
    code=r'''const fs=require('fs'),Module=require('module'),path=require('path');
      const filename=process.cwd()+'/web/render-objects.js',m=new Module(filename);m.filename=filename;m.paths=Module._nodeModulePaths(path.dirname(filename));
      m._compile(fs.readFileSync(filename,'utf8').replace('return {validate, validateLayers','return {paths, validate, validateLayers'),filename);
      const value=JSON.parse(process.argv[1]),sight=require('./web/render-sight.js');
      const outlines=m.exports.paths(value,{}),curves=sight.blockers([value],{height:1000,paths:item=>m.exports.paths(item,{})});
      delete value.ring_handles;const straight=sight.blockers([value],{height:1000,paths:item=>m.exports.paths(item,{})});
      console.log(JSON.stringify({outlines:outlines.map(p=>p.points.length),curves:curves.length,straight:straight.length}));'''
    checked=json.loads(subprocess.run(['node','-e',code,json.dumps(authored)],cwd=ROOT,text=True,capture_output=True,check=True).stdout)
    assert checked=={'outlines':[4,128,4,4],'curves':140,'straight':16}


@pytest.mark.parametrize('text',['\u00a0-.25\u00a0','\u2003-.25','0x1','1_0','Infinity','NaN'])
def test_compound_decimal_strings_match_readers_and_edit_refusals(text):
    before=curved();authored=copy.deepcopy(before);authored['ring_handles'][1][0][1][0]=text
    with pytest.raises(ValueError):map_objects.clean_objects([authored])
    assert validate_js([authored])['error']
    result=run(before,f'api.setRingHandle(value,1,0,1,[{json.dumps(text)},-.55]);')
    assert result['error'] and result['value']==before


@pytest.mark.parametrize('key',['ring_handles','ring_linked_handles'])
def test_direct_ring_geometry_helpers_reject_invalid_existing_optional_rows_atomically(key):
    for code in ['api.setRingAnchor(value,1,0,[-.39,-.39]);','api.curveRing(value,1);','api.splitRing(value,0,0);']:
        authored=compound_curves();authored[key]=None
        result=run(authored,code)
        assert result['error'] and result['value']==authored

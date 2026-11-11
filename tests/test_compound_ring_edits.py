"""Bounded straight midpoint insertion and topology-preserving ring removal."""
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
from world import map_objects, render_studio as rs
from test_render_studio import world
from test_map_objects import item
from test_compound_ring_anchors import compound, legacy_shape
from test_compound_booleans import validate_js, module_call
from test_boolean_shapes import rect
from test_curve_numeric_handles import node

ROOT = Path(__file__).resolve().parents[1]


def operation(value, action, ring, index):
    return node(f"let error='';try{{api[{json.dumps(action)}](value,{json.dumps(ring)},{json.dumps(index)});}}catch(e){{error=e.message;}}console.log(JSON.stringify({{value,error}}));", value)


def circle(radius, count=256):
    return [[float(radius*np.cos(t)),float(radius*np.sin(t))] for t in np.linspace(0,2*np.pi,count,endpoint=False)]


@pytest.mark.parametrize('ring',range(4))
@pytest.mark.parametrize('index',[0,3])
def test_midpoint_including_closed_seam_retains_every_boundary_and_exact_schema(ring,index):
    before=compound(angle=31,aspect=1.75,flip=True,shear_x=12,shear_y=-9)
    before['rings'][ring].reverse()  # Both orientations remain authored.
    result=operation(before,'splitRing',ring,index)
    expected=copy.deepcopy(before)
    p,q=before['rings'][ring][index],before['rings'][ring][(index+1)%4]
    expected['rings'][ring].insert(index+1,[x+(y-x)/2 for x,y in zip(p,q)])
    assert not result['error'] and result['value']==expected
    assert map_objects.clean_objects([expected])==validate_js([expected])['result']==[expected]
    restored=operation(expected,'removeRingAnchor',ring,index+1)
    assert not restored['error'] and restored['value']==before


@pytest.mark.parametrize('ring',[2,3])
@pytest.mark.parametrize('index',range(4))
def test_remove_existing_selected_anchor_retains_sibling_rings(ring,index):
    before=compound();expected=copy.deepcopy(before);expected['rings'][ring].pop(index)
    result=operation(before,'removeRingAnchor',ring,index)
    assert not result['error'] and result['value']==expected
    assert map_objects.clean_objects([expected])==validate_js([expected])['result']==[expected]
    minimum=operation(expected,'removeRingAnchor',ring,0)
    assert 'three anchors' in minimum['error'] and minimum['value']==expected


@pytest.mark.parametrize('action',['splitRing','removeRingAnchor'])
@pytest.mark.parametrize('ring,index',[(-1,0),(4,0),(1,4),(1,-1),(True,0),(0,.5),(0,True)])
def test_indices_are_bounded_and_atomic(action,ring,index):
    before=compound();result=operation(before,action,ring,index)
    assert 'existing ring anchor' in result['error'] and result['value']==before


@pytest.mark.parametrize('value,ring,index',[
    (compound(),0,0),  # New shell edge crosses its hole.
    (compound(),1,0),  # New hole edge crosses its island.
    (item(kind='polygon',points=[],rings=[rect(-1,-1,2,2),rect(-.9,-.9,.1,.1)]),0,0), # Hole would leave shell without touching.
    (item(kind='polygon',points=[],rings=[[[-1,-1],[1,-1],[1,1],[0,0],[-1,1]]]),0,1), # New edge touches another anchor.
])
def test_topology_changes_refuse_without_mutation(value,ring,index):
    result=operation(value,'removeRingAnchor',ring,index)
    assert result['error'] and result['value']==value


def test_ring_polygon_and_composition_limits_remain_strict():
    for rings,ring,match in [([circle(1)],0,'3–256'),([circle(r) for r in [.2,.4,.6,.8]],0,'3–256')]:
        before=item(kind='polygon',points=[],rings=rings)
        result=operation(before,'splitRing',ring,0)
        assert match in result['error'] and result['value']==before
    # The ring has room; only the 1024 object budget rejects the insertion.
    before=item(kind='polygon',points=[],rings=[circle(r,32) for r in np.linspace(.05,1,32)])
    result=operation(before,'splitRing',0,0)
    assert '1024' in result['error'] and result['value']==before
    removed=operation(before,'removeRingAnchor',0,0)['value']
    inserted=operation(removed,'splitRing',0,0)['value']
    assert sum(map(len,inserted['rings']))==1024
    ring=item(kind='polygon',points=[],rings=[circle(1,255)])
    assert len(operation(ring,'splitRing',0,0)['value']['rings'][0])==256
    full=[item(id=f'full{i}',kind='polygon',points=[],rings=[circle(r,255) for r in [.2,.4,.6,.8]]) for i in range(8)]
    full.append(item(id='extra',kind='polygon',points=[],rings=[circle(1,32)]))
    assert map_objects.clean_objects(full)==validate_js(full)['result']==full
    too_many=copy.deepcopy(full);too_many[-1]=operation(full[-1],'splitRing',0,0)['value']
    with pytest.raises(ValueError,match='8192'):map_objects.clean_objects(too_many)
    assert '8192' in validate_js(too_many)['error']


def test_unresolved_straight_midpoint_is_refused_atomically():
    before=item(kind='polygon',points=[],rings=[[[-1,-1],[-1+1.5e-10,-1],[1,-1],[1,1],[-1,1]]])
    result=operation(before,'splitRing',0,0)
    assert 'coincident' in result['error'] and result['value']==before


def test_edited_geometry_exact_render_reload_source_files_and_exports(world,tmp_path):
    before=compound(size=30,fill='#ff0000',stroke='#ff0000',opacity=.4)
    edited=operation(before,'splitRing',1,3)['value']
    edited=operation(edited,'removeRingAnchor',2,0)['value']
    root=Path(world);hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.is_file()}
    first=rs.render(world,str(tmp_path/'first'),resolution=512,layers=['objects'],appearance={'objects':[edited]})
    second=rs.render(world,str(tmp_path/'second'),resolution=512,layers=['objects'],appearance=first['appearance'])
    assert first['appearance']['objects']==second['appearance']['objects']==[edited]
    np.testing.assert_array_equal(rs.flatten(first,str(tmp_path/'first')),rs.flatten(second,str(tmp_path/'second')))
    svg=(tmp_path/'first/objects.svg').read_text()
    assert svg.count(' Z')==4 and 'fill-rule="evenodd"' in svg
    assert hashes=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.is_file()}
    assert 'cannot be flattened' in module_call('render-curves.js','sample',edited)['error']
    assert 'cannot be flattened' in module_call('render-lettering.js','copyPath',edited,{'object_symbols':map_objects.SYMBOLS})['error']
    evidence=os.environ.get('ATLAS_RING_EDITS_EVIDENCE')
    if evidence:
        folder=Path(evidence)/'source';folder.mkdir(parents=True,exist_ok=True)
        for name in ['objects.svg','render_manifest.json']:shutil.copyfile(tmp_path/'first'/name,folder/name)
        raster=next(layer['file'] for layer in first['layers'] if layer['id']=='objects')
        shutil.copyfile(tmp_path/'first'/raster,folder/'objects.png')
        files=['web/render-curves.js','web/render-objects.js','world/map_objects.py','world/map_compound.py','tests/test_compound_ring_edits.py','tests/e2e/test_compound_ring_edits_flow.py','tests/e2e/test_compound_ring_anchors_flow.py']
        (folder/'receipt.json').write_text(json.dumps({'original':before,'edited':edited,'exact_render_reload':True,
            'unchanged_synthetic_world_sources':hashes,'source_sha256':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in files}},indent=2)+'\n')


def test_legacy_defaults_points_curves_svg_and_pixels_match_pinned_baseline(world,tmp_path):
    import subprocess
    import types
    from test_curve_numeric_handles import drawing
    root=Path(__file__).resolve().parents[1]
    pinned=root/'tests/fixtures/delta-v9/ring-edits-314185d6'
    old=types.ModuleType('world._ring_baseline_objects');old.__package__='world'
    exec(compile((pinned/'map_objects.py').read_text(),str(pinned/'map_objects.py'),'exec'),old.__dict__)
    authored=[item(id='default'),item(id='ordinary',kind='polygon',points=rect(-1,-1,2,2),angle=31,flip=True,shear_x=12),drawing(id='cubic')]
    legacy=legacy_shape(old,authored)
    assert old.clean_objects(legacy)==legacy and map_objects.clean_objects(legacy)==map_objects.clean_objects(authored)==authored
    code=r'''const fs=require('fs'),Module=require('module'),path=require('path');
      const root=process.cwd(),base=process.argv[1],values=JSON.parse(process.argv[2]),catalog=JSON.parse(process.argv[3]);
      function load(file,filename){const m=new Module(filename);m.filename=filename;m.paths=Module._nodeModulePaths(path.dirname(filename));m._compile(fs.readFileSync(file,'utf8'),filename);return m.exports;}
      const oldO=load(base+'/render-objects.js',root+'/web/render-objects.js'),newO=require('./web/render-objects.js');
      const oldC=load(base+'/render-curves.js',root+'/web/render-curves.js'),newC=require('./web/render-curves.js');
      const a=JSON.stringify(oldO.validate(values,catalog)),b=JSON.stringify(newO.validate(values,catalog));if(a!==b)throw Error('legacy object schema changed');
      const checks=[];for(const operation of ['smooth','split','remove','setHandle','path','sample']){
        const run=api=>{const value=structuredClone(values[2]);let output;
          if(operation==='smooth')output=api.smooth(value);else if(operation==='split'||operation==='remove')output=api[operation](value,1);
          else if(operation==='setHandle')output=api.setHandle(value,1,1,[.3,.4]);else output=api[operation](value);
          return JSON.stringify({value,output});};
        if(run(oldC)!==run(newC))throw Error('legacy curve behavior changed: '+operation);checks.push(operation);
      }
      console.log(JSON.stringify({exact_schema:true,exact_curve_operations:checks,legacy:a}));'''
    checked=json.loads(subprocess.run(['node','-e',code,str(pinned),json.dumps(authored),json.dumps({'object_defaults':map_objects.DEFAULT,'object_symbols':map_objects.SYMBOLS})],
        cwd=root,capture_output=True,text=True,check=True).stdout)
    appearance={'objects':authored}
    old_svg=old.svg_document({'objects':legacy},512,256);new_svg=map_objects.svg_document(appearance,512,256)
    assert old_svg==new_svg
    plan=rs.plan(world,resolution=512,layers=['objects'],appearance=appearance)
    window=rs._Window(None,plan,rs.tile_grid(512,512)[0],None)
    before=old.render_objects(window,{});after=map_objects.render_objects(window,{})
    np.testing.assert_array_equal(before,after)
    receipt={'baseline':'314185d6','frontend':checked,'exact_svg':True,'exact_rgba_pixels':True,
        'rgba_sha256':hashlib.sha256(after.tobytes()).hexdigest(),'svg_sha256':hashlib.sha256(new_svg.encode()).hexdigest(),
        'pinned_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in pinned.iterdir()},
        'current_backend_sha256':hashlib.sha256((root/'world/map_objects.py').read_bytes()).hexdigest()}
    evidence=os.environ.get('ATLAS_RING_EDITS_EVIDENCE')
    if evidence:
        from PIL import Image
        folder=Path(evidence)/'source';folder.mkdir(parents=True,exist_ok=True)
        (folder/'legacy-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
        (folder/'legacy.svg').write_text(new_svg)
        Image.fromarray(after).save(folder/'legacy.png')

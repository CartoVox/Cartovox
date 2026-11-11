"""Straight ring moves retain bounded topology and exact portable artwork."""
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from world import map_objects, render_studio as rs
from test_map_objects import item
from test_render_studio import world
from test_compound_booleans import module_call, validate_js
from test_boolean_shapes import rect
from test_curve_numeric_handles import node


def compound(**options):
    return item(kind='polygon', points=[], rings=[rect(-1,-1,1.5,2),rect(-.8,-.8,.9,1.6),
        rect(-.6,-.2,.3,.4),rect(.7,-.3,.3,.6)], **options)


def edit(value, ring, index, point):
    return node(f"let error='';try{{api.setRingAnchor(value,{json.dumps(ring)},{json.dumps(index)},{json.dumps(point)});}}catch(e){{error=e.message;}}console.log(JSON.stringify({{value,error}}));",value)


def test_existing_ring_edit_changes_only_the_chosen_point_with_precision():
    before=compound(angle=31,aspect=1.75,flip=True,shear_x=12,shear_y=-9)
    point=[-.754321098765432,-.765432109876543]
    after=edit(before,1,0,point)
    expected=copy.deepcopy(before);expected['rings'][1][0]=point
    assert not after['error'] and after['value']==expected
    assert map_objects.clean_objects([expected])==validate_js([expected])['result']==[expected]
    assert 'linked_handles' not in expected and expected['points']==expected['handles']==[]
    for p,truth in [([-.9,0],True),([-.7,0],False),([-.5,0],True),([.8,0],True)]:
        at=module_call('render-transforms.js','toSheet',expected,p,750)['result']
        assert module_call('render-spatial.js','hits',expected,at['x'],at['y'],750)['result']==truth


@pytest.mark.parametrize('point',[[1.1,0],['',0],[True,0],[None,0],['NaN',0],['0x1',0],[[-.5],0],[-1,-.8],[-.6,-.2],[-.8,.8],[-.1,.9]])
def test_invalid_coordinate_touch_cross_degenerate_changes_never_partly_mutate(point):
    before=compound();after=edit(before,1,0,point)
    assert after['error'] and after['value']==before


@pytest.mark.parametrize('ring,index',[(-1,0),(4,0),(1,4),(1,-1),(True,0),(0,.5)])
def test_ring_and_anchor_indices_are_bounded(ring,index):
    before=compound();after=edit(before,ring,index,[0,0])
    assert 'existing ring anchor' in after['error'] and after['value']==before


def test_endpoint_valid_triangle_cannot_reverse_or_jump_out_of_its_hole():
    before=item(kind='polygon',points=[],rings=[rect(-1,-1,2,2),[[-.4,-.4],[.4,-.4],[0,.4]]])
    # Still a simple triangle, but reversed after jumping across the base.
    result=edit(before,1,2,[0,-.8]);assert 'orientation' in result['error'] and result['value']==before
    # A triangular shell may move across a separate part without endpoint
    # intersections; its retained nesting relation must still forbid the jump.
    before=item(kind='polygon',points=[],rings=[[[-1,-1],[1,-1],[0,1]],rect(-.1,-.2,.2,.2)])
    result=edit(before,0,2,[0,-.8]);assert result['error'] and result['value']==before


def test_budgets_and_schema_validation_precede_ring_edit():
    for modify in [lambda x:x.update(points=rect(-1,-1,2,2)),lambda x:x.update(handles=[[[0,0],[0,0]]]),
                   lambda x:x.update(rings=[rect(-1,-1,.1,.1)]*33),
                   lambda x:x.update(rings=[[[0,0]]*257]),lambda x:x.update(rings=[[[0,0]]*256]*5)]:
        before=compound();modify(before);result=edit(before,0,0,[0,0])
        assert result['error'] and result['value']==before


def test_edited_nested_fill_source_hash_svg_pixels_and_exact_reload(world,tmp_path):
    before=compound(size=30,fill='#ff0000',stroke='#ff0000',opacity=.4)
    after=edit(before,1,0,[-.75,-.75])['value']
    root=Path(world);hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.is_file()}
    first=rs.render(world,str(tmp_path/'first'),resolution=512,layers=['objects'],appearance={'objects':[after]})
    second=rs.render(world,str(tmp_path/'second'),resolution=512,layers=['objects'],appearance=first['appearance'])
    assert first['appearance']['objects']==second['appearance']['objects']==[after]
    np.testing.assert_array_equal(rs.flatten(first,str(tmp_path/'first')),rs.flatten(second,str(tmp_path/'second')))
    tree=ET.parse(tmp_path/'first/objects.svg');paths=tree.findall('.//{http://www.w3.org/2000/svg}path')
    assert len(paths)==1 and paths[0].get('fill-rule')=='evenodd' and paths[0].get('d').count(' Z')==4
    source=rs.Source(world);plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':[after]})
    pixels=rs.render_tile(source,plan,'objects',rs.tile_grid(512,512)[0])
    for local,alpha in [([-.9,0],102),([-.7,0],0),([-.45,0],102),([.6,0],0),([.85,0],102)]:
        at=map_objects.transform_points(after,[local],512,256)[0]
        assert pixels[round(at[1]),round(at[0]),3]==alpha
    assert hashes=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.is_file()}
    evidence=os.environ.get('ATLAS_RING_SOURCE_EVIDENCE')
    if evidence:
        folder=Path(evidence)/'source';folder.mkdir(parents=True,exist_ok=True)
        for name in ['objects.svg','render_manifest.json']:
            shutil.copyfile(tmp_path/'first'/name,folder/name)
        raster=next(layer['file'] for layer in first['layers'] if layer['id']=='objects')
        shutil.copyfile(tmp_path/'first'/raster,folder/'objects.png')
        source_files=['web/render-objects.js','web/render-curves.js','world/map_compound.py','world/map_objects.py','world/render_studio.py','tests/test_compound_ring_anchors.py','tests/e2e/test_compound_ring_anchors_flow.py']
        repository=Path(__file__).resolve().parents[1]
        (folder/'receipt.json').write_text(json.dumps({'before':before,'edited':after,'unchanged_synthetic_world_sources':hashes,
            'exact_render_reload':True,'evenodd_paths':4,'source_sha256':{p:hashlib.sha256((repository/p).read_bytes()).hexdigest() for p in source_files}},indent=2)+'\n')
    assert 'cannot be flattened' in module_call('render-curves.js','sample',after)['error']
    assert 'cannot be flattened' in module_call('render-lettering.js','copyPath',after,{'object_symbols':map_objects.SYMBOLS})['error']


def test_maximum_bounded_ring_collection_retains_all_1024_anchors():
    rings=[[[float(radius*np.cos(t)),float(radius*np.sin(t))] for t in np.linspace(0,2*np.pi,32,endpoint=False)]
           for radius in np.linspace(.05,1,32)]
    before=item(kind='polygon',points=[],rings=rings)
    result=edit(before,0,0,[.051,0])
    assert not result['error'] and sum(map(len,result['value']['rings']))==1024
    assert result['value']['rings'][1:]==before['rings'][1:]
    assert map_objects.clean_objects([result['value']])[0]==result['value']


def legacy_shape(old, authored):
    """The objects as a pinned baseline knew them. Options added to the
    drawing schema since (a texture's tile, a stair's partner floor) are
    dropped, and each must stand at its default, which draws nothing new."""
    added = set(map_objects.DEFAULT) - set(old.DEFAULT)
    assert all(a.get(k, map_objects.DEFAULT[k]) == map_objects.DEFAULT[k] for a in authored for k in added)
    return [{k: v for k, v in a.items() if k not in added} for a in authored]


def test_legacy_defaults_points_curves_svg_and_pixels_match_pinned_baseline(world,tmp_path):
    import subprocess
    import types
    from test_curve_numeric_handles import drawing
    root=Path(__file__).resolve().parents[1]
    pinned=root/'tests/fixtures/delta-v9/ring-anchors-7f91d76d'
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
    receipt={'baseline':'7f91d76d','frontend':checked,'exact_svg':True,'exact_rgba_pixels':True,
        'rgba_sha256':hashlib.sha256(after.tobytes()).hexdigest(),'svg_sha256':hashlib.sha256(new_svg.encode()).hexdigest(),
        'pinned_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in pinned.iterdir()},
        'current_backend_sha256':hashlib.sha256((root/'world/map_objects.py').read_bytes()).hexdigest()}
    evidence=os.environ.get('ATLAS_RING_SOURCE_EVIDENCE')
    if evidence:
        from PIL import Image
        folder=Path(evidence)/'source';folder.mkdir(parents=True,exist_ok=True)
        (folder/'legacy-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
        (folder/'legacy.svg').write_text(new_svg)
        Image.fromarray(after).save(folder/'legacy.png')

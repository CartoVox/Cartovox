"""Explicit one-boundary caption copies retain closure, transforms and budgets."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import types

import numpy as np
import pytest
from world import map_objects, map_lettering, render_studio as rs
from test_compound_booleans import module_call
from test_compound_ring_anchors import compound
from test_compound_ring_edits import circle
from test_curve_numeric_handles import drawing
from test_map_objects import item
from test_map_lettering import caption
from test_render_studio import world

ROOT=Path(__file__).resolve().parents[1]
CATALOG={'object_symbols':map_objects.SYMBOLS}


def copied(value,ring=None):
    return module_call('render-lettering.js','copyPath',value,CATALOG,ring)


@pytest.mark.parametrize('ring',range(4))
@pytest.mark.parametrize('reverse',[False,True])
def test_explicit_boundary_keeps_exact_authored_order_closure_and_sheet_coordinates(ring,reverse):
    value=compound(angle=31,aspect=1.75,flip=True,shear_x=12,shear_y=-9,size=30)
    if reverse:value['rings'][ring].reverse()
    before=copy.deepcopy(value);path=copied(value,ring)['result']
    assert value==before and len(path)==len(value['rings'][ring])+1 and path[0]==path[-1]
    for width,height in [(1200,600),(600,900),(900,900)]:
        actual=np.asarray(path)*width/100+[value['x']*width/100,value['y']*height/100]
        expected=map_objects.transform_points(value,value['rings'][ring]+[value['rings'][ring][0]],width,height)
        np.testing.assert_allclose(actual,expected,rtol=1e-14,atol=1e-12)
    assert map_lettering.clean_captions([caption(path=path)])==[caption(path=path)]


@pytest.mark.parametrize('ring',[None,-1,4,True,'1',.5])
def test_compound_requires_explicit_valid_ring_and_stays_unchanged(ring):
    value=compound();before=copy.deepcopy(value)
    assert 'cannot be flattened' in copied(value,ring)['error'] and value==before
    assert 'cannot be flattened' in module_call('render-curves.js','sample',value)['error']


def test_closing_segment_uses_existing_caption_budget_without_simplification():
    full=item(kind='polygon',points=[],rings=[circle(1,256)])
    # Refused before the caption is built, with what to change.
    assert 'needs 257 with its closing point' in copied(full,0)['error']
    fits=item(kind='polygon',points=[],rings=[circle(1,255)])
    result=copied(fits,0)['result'];assert len(result)==256 and result[0]==result[-1]
    assert len(full['rings'][0])==256 and len(fits['rings'][0])==255
    large=compound(size=100,aspect=4,shear_x=45,shear_y=45)
    assert map_objects.clean_objects([large])==[large]
    assert 'path coordinate' in copied(large,0)['error']
    assert len(copied(large,2)['result'])==5  # Smaller chosen boundary still fits.
    invalid=compound(handles=[[[0,0],[0,0]]])
    assert 'without single-ring points or cubic handles' in copied(invalid,0)['error']


def test_boundary_caption_bundle_render_reload_and_source_files(world,tmp_path):
    value=compound(angle=17,aspect=1.1,flip=True,shear_x=8,size=30)
    records=[caption(text=f'Boundary {i+1}',x=value['x'],y=value['y'],path=copied(value,i)['result']) for i in range(4)]
    source=Path(world);hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir() if p.is_file()}
    appearance={'objects':[value],'page_labels':records}
    first=rs.render(world,str(tmp_path/'first'),resolution=512,layers=['objects','captions'],appearance=appearance)
    second=rs.render(world,str(tmp_path/'second'),resolution=512,layers=['objects','captions'],appearance=first['appearance'])
    assert first['appearance']['objects']==[value] and first['appearance']['page_labels']==records
    assert second['appearance']==first['appearance']
    np.testing.assert_array_equal(rs.flatten(first,str(tmp_path/'first')),rs.flatten(second,str(tmp_path/'second')))
    svg=(tmp_path/'first/captions.svg').read_text();assert all(f'Boundary {i+1}' in svg for i in range(4))
    assert hashes=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir() if p.is_file()}
    evidence=os.environ.get('ATLAS_RING_CAPTIONS_EVIDENCE')
    if evidence:
        folder=Path(evidence)/'source';folder.mkdir(parents=True,exist_ok=True)
        for name in ['captions.svg','objects.svg','render_manifest.json']:shutil.copyfile(tmp_path/'first'/name,folder/name)
        for layer in first['layers']:shutil.copyfile(tmp_path/'first'/layer['file'],folder/(layer['id']+'.png'))
        files=['web/render-lettering.js','web/render-recipes.js','web/render-objects.js','tests/test_compound_ring_captions.py','tests/e2e/test_compound_ring_captions_flow.py']
        (folder/'receipt.json').write_text(json.dumps({'exact_render_reload':True,'closed_boundary_copies':4,'authored_object':value,'caption_paths':records,'source_sha256':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in files},'unchanged_synthetic_world_sources':hashes},indent=2)+'\n')


def test_ordinary_copies_captions_svg_pixels_match_exact_baseline(world,tmp_path):
    pinned=ROOT/'tests/fixtures/delta-v9/ring-captions-008971ce'
    old=types.ModuleType('world._caption_baseline_lettering');old.__package__='world'
    exec(compile((pinned/'map_lettering.py').read_text(),str(pinned/'map_lettering.py'),'exec'),old.__dict__)
    values=[item(kind='line'),item(kind='ellipse'),item(kind='polygon',points=[[-1,-1],[1,-1],[1,1],[-1,1]]),drawing(angle=31,aspect=1.75,flip=True,shear_x=12,shear_y=-9)]
    script="""const fs=require('fs'),Module=require('module'),path=require('path');
    const root=process.cwd(),file=process.argv[1],values=JSON.parse(process.argv[2]),catalog=JSON.parse(process.argv[3]);
    const m=new Module(root+'/web/render-lettering.js');m.filename=root+'/web/render-lettering.js';m.paths=Module._nodeModulePaths(root+'/web');m._compile(fs.readFileSync(file,'utf8'),m.filename);
    const fresh=require('./web/render-lettering.js');const paths=values.map(value=>{const a=m.exports.copyPath(value,catalog),b=fresh.copyPath(value,catalog);if(JSON.stringify(a)!==JSON.stringify(b))throw Error('ordinary copy changed');return b;});console.log(JSON.stringify(paths));"""
    paths=json.loads(subprocess.run(['node','-e',script,str(pinned/'render-lettering.js'),json.dumps(values),json.dumps(CATALOG)],cwd=ROOT,capture_output=True,text=True,check=True).stdout)
    records=[caption(text='Ordinary title'),caption(text='Curved title',curve=100,angle=-15,spacing=.1)]+[caption(text=f'Ordinary path {i}',path=path) for i,path in enumerate(paths)]
    appearance={'page_labels':records};assert old.clean_captions(records)==map_lettering.clean_captions(records)
    before=old.svg_document(appearance,512,256);after=map_lettering.svg_document(appearance,512,256)
    # Your fonts (f2e7cfd1e) embeds imported faces, and the sheet's note says so; nothing else may move.
    note=('Fonts must be available in the receiving editor; PNG layers',
          'Imported fonts are embedded as subsets; built-in faces must be available in the receiving editor. PNG layers')
    assert before.count(note[0])==1 and before.replace(*note)==after
    plan=rs.plan(world,resolution=512,layers=['captions'],appearance=appearance)
    window=rs._Window(None,plan,rs.tile_grid(512,512)[0],None)
    pixels=map_lettering.render(window,{});np.testing.assert_array_equal(old.render(window,{}),pixels)
    evidence=os.environ.get('ATLAS_RING_CAPTIONS_EVIDENCE')
    if evidence:
        from PIL import Image
        folder=Path(evidence)/'source';folder.mkdir(parents=True,exist_ok=True)
        (folder/'ordinary.svg').write_text(after);Image.fromarray(pixels).save(folder/'ordinary.png')
        (folder/'ordinary-receipt.json').write_text(json.dumps({'baseline':'008971ce','exact_ordinary_path_copies':paths,'exact_caption_schema':True,'exact_svg':True,'exact_rgba':True,'svg_sha256':hashlib.sha256(after.encode()).hexdigest(),'rgba_sha256':hashlib.sha256(pixels.tobytes()).hexdigest(),'pinned_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in pinned.iterdir()}},indent=2)+'\n')

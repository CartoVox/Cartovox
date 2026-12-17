"""Portable selection placement shares the existing server object contract."""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET
import pytest
from world import render_studio, map_objects, map_art, map_documents as docs, scene_projects as scenes
from test_map_objects import item, png_asset

NODE=shutil.which('node')
MODULE=Path(__file__).resolve().parents[1]/'web/render-structures.js'
pytestmark=pytest.mark.skipif(not NODE,reason='Node required')


def structure():
    return dict(format='atlas-map-structure',version=1,name='Tower courtyard',canvas_height=2000,
      assets=[png_asset()],objects=[
        item(id='floor',kind='rectangle',texture='art-1',x=40,y=40,size=10,group='source',
             masks=[dict(mode='erase',points=[[0,0]],width=.2,feather=.1,opacity=.8)]),
        item(id='roof',kind='art',asset='art-1',x=60,y=60,size=5,angle=30,locked=True,visible=False,group='source')])


def run(tmp_path,script,value=None):
    source=tmp_path/'input.json';source.write_text(json.dumps(dict(spec=value or structure(),catalog=render_studio.catalog())))
    output=subprocess.run([NODE,'-e',"""
      const fs=require('fs'),assert=require('node:assert/strict'),api=require(process.argv[1]);
      const {spec,catalog}=JSON.parse(fs.readFileSync(process.argv[2]));
      let serial=0;const uuid=()=>`fresh-${++serial}`;
    """+script,str(MODULE),str(source)],text=True,capture_output=True,timeout=30)
    assert output.returncode==0,output.stderr
    return json.loads(output.stdout) if output.stdout else None


def test_capture_references_and_placement_spacing_identity_and_independence(tmp_path):
    result=run(tmp_path,"""
      const unrelated={...spec.assets[0],id:'unused'};
      const captured=api.capture(' My structure ',spec.objects,[...spec.assets,unrelated],2000,catalog);
      assert.equal(captured.name,'My structure');assert.equal(captured.assets.length,1);
      const destination=[{...spec.assets[0],id:'destination-art'}];
      const first=api.place(captured,[],destination,{x:50,y:50,height:500,group:false},catalog,uuid);
      assert.equal(first.assets.length,1);assert.equal(first.objects[0].texture,'destination-art');
      assert.equal(first.objects[1].asset,'destination-art');
      assert.equal(first.objects[0].y,10);assert.equal(first.objects[1].y,90);
      assert.equal(first.objects[1].locked,true);assert.equal(first.objects[1].visible,false);
      assert.notEqual(first.objects[0].group,'source');assert.equal(first.objects[0].group,first.objects[1].group);
      const second=api.place(captured,first.objects,first.assets,{x:1,y:1,height:1000,scale:.5},catalog,uuid);
      assert.equal(second.adjusted,true);assert.equal(second.objects.length,4);
      assert.equal(new Set(second.objects.map(o=>o.id)).size,4);
      assert.notEqual(second.objects[2].group,second.objects[0].group);
      second.objects[2].masks[0].points[0][0]=.5;
      assert.equal(first.objects[0].masks[0].points[0][0],0);
      assert.equal(captured.objects[0].masks[0].points[0][0],0);
      process.stdout.write(JSON.stringify(first));
    """)
    assert map_objects.clean_objects(result['objects'],map_art.clean_assets(result['assets']))==result['objects']


@pytest.mark.parametrize('change',[
    "spec.version=2", "spec.extra=true", "spec.name=''", "spec.canvas_height=Infinity",
    "spec.objects=[]", "spec.objects[0].asset='missing';spec.objects[0].kind='art'",
    "spec.objects[0].blend='erase'", "spec.assets.push({...spec.assets[0],id:'unused'})",
    "spec.objects[0].fill='url(https://invalid.test)'", "spec.objects.push(spec.objects[0])",
])
def test_invalid_structures_rejected_without_destination_changes(tmp_path,change):
    run(tmp_path,change+";assert.throws(()=>api.place(spec,[],[],{x:50,y:50,height:1000},catalog,uuid));")


def test_placement_limits_are_atomic(tmp_path):
    run(tmp_path,"""
      const full=Array.from({length:50000},(_,i)=>({...spec.objects[0],id:'old-'+i,masks:[]}));
      const before=JSON.stringify(full);
      assert.throws(()=>api.place(spec,full,spec.assets,{x:50,y:50,height:1000},catalog,uuid),/50,?000/);
      assert.equal(JSON.stringify(full),before);
      assert.throws(()=>api.place(spec,[],[],{x:50,y:50,height:500,scale:2},catalog,uuid),/too large/);
      assert.throws(()=>api.place(spec,[],[],{x:50,y:50,height:1000,scale:.01},catalog,uuid),/10%/);
      spec.objects[0].size=.25;
      assert.throws(()=>api.place(spec,[],[],{x:50,y:50,height:1000,scale:.5},catalog,uuid),/size/);
      const masks=Array.from({length:16},(_,i)=>({...spec.objects[0],id:'masked-'+i,masks:Array(32).fill(spec.objects[0].masks[0])}));
      assert.throws(()=>api.place(spec,masks,spec.assets,{x:50,y:50,height:1000},catalog,uuid),/512/);
      assert.throws(()=>api.encode({data:'x'.repeat(api.FILE_BYTES)}),/16 MiB/);
    """)


def test_placed_structure_roundtrips_scene_backup_and_svg(tmp_path,monkeypatch):
    placed=run(tmp_path,"process.stdout.write(JSON.stringify(api.place(spec,[],[],{x:50,y:50,height:1000},catalog,uuid)));")
    monkeypatch.setattr(scenes,'data_root',lambda:tmp_path)
    scene=scenes.create('Placed structure');folder=scenes.resolve(scene['id'])
    value=docs.read_document(folder,'composition');value['settings']['appearance'].update(objects=placed['objects'],assets=placed['assets'])
    saved=docs.save_document(folder,value)
    restored=scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    recovered=docs.read_document(scenes.resolve(restored['id']),'composition')
    appearance=recovered['settings']['appearance']
    assert appearance==saved['settings']['appearance']
    svg=ET.fromstring(map_objects.svg_document(appearance,1000,1000))
    assert len(list(svg.iter('{http://www.w3.org/2000/svg}image')))==1
    assert len(list(svg.iter('{http://www.w3.org/2000/svg}mask')))==1

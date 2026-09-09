"""Canvas transforms preserve author geometry across proportions and saved exports."""
import json
from pathlib import Path
import shutil
import subprocess
import pytest
from world import cartography, map_objects, render_studio, map_documents as docs, scene_projects as scenes
from test_map_objects import item, png_asset

NODE=shutil.which('node')
pytestmark=pytest.mark.skipif(not NODE,reason='Node required')
MODULE=Path(__file__).parents[1]/'web/render-transforms.js'

def run(script,items):
    result=subprocess.run([NODE,'-e',"const assert=require('node:assert/strict'),api=require(process.argv[1]),items=JSON.parse(process.argv[2]);const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-7,`${a} != ${b}`);"+script,str(MODULE),json.dumps(items)],capture_output=True,text=True,check=True)
    return json.loads(result.stdout) if result.stdout else None

@pytest.mark.parametrize('height',[500,1000,1500,2000])
def test_rotated_bounds_and_resize_opposite_corner_keep_spacing_and_metadata(height):
    objects=[item(id='one',x=40,y=40,size=8,aspect=2,angle=30,flip=True,group='room',texture='art-1',masks=[dict(mode='erase',points=[[0,0]],width=.2,feather=0,opacity=1)]),item(id='two',x=60,y=55,size=5,group='room')]
    run(f"""
      const h={height},b=api.bounds(items,h),pivot={{x:b.left,y:b.top}};
      const expectedX=40*10-(Math.abs(80*Math.cos(Math.PI/6))+Math.abs(40*Math.sin(Math.PI/6)));
      close(b.left,expectedX);
      const result=api.resize(items,pivot,1.3,h);assert.equal(result.limited,false);
      result.objects.forEach((v,i)=>{{close(v.size/items[i].size,1.3);assert.equal(v.angle,items[i].angle);assert.equal(v.aspect,items[i].aspect);assert.deepEqual(v.masks,items[i].masks);assert.equal(v.group,items[i].group);}});
      close((result.objects[1].x-result.objects[0].x)/(items[1].x-items[0].x),1.3);
      close((result.objects[1].y-result.objects[0].y)/(items[1].y-items[0].y),1.3);
      const after=api.bounds(result.objects,h);close(after.left,b.left);close(after.top,b.top);
      assert.equal(items[0].size,8);
    """,objects)

@pytest.mark.parametrize('height',[500,1500,2000])
def test_rotation_uses_physical_canvas_units_and_snaps(height):
    run(f"""
      const h={height},pivot={{x:500,y:h/2}},before=Math.hypot((items[0].x-items[1].x)*10,(items[0].y-items[1].y)*h/100);
      const result=api.rotate(items,pivot,90,h);
      close(Math.hypot((result[0].x-result[1].x)*10,(result[0].y-result[1].y)*h/100),before);
      close(result[0].x,50);close(result[0].y,(h/2-100)/h*100);assert.equal(result[0].angle,110);
      const back=api.rotate(result,pivot,-90,h);back.forEach((v,i)=>{{close(v.x,items[i].x);close(v.y,items[i].y);close(v.angle,items[i].angle);}});
      const frame={{cx:500,cy:h/2}},start={{x:500,y:h/2-100}},a=22*Math.PI/180;
      const snapped=api.gesture(items,frame,'rotate',start,{{x:500+100*Math.sin(a),y:h/2-100*Math.cos(a)}},h,true);
      assert.equal(snapped.degrees,15);assert.equal(snapped.objects[0].angle,35);
    """,[item(id='a',x=40,y=50,angle=20),item(id='b',x=60,y=50,angle=-160)])

def test_size_center_limits_and_rotation_rejection_do_not_distort_groups():
    run("""
      const pivot={x:500,y:500};
      let result=api.resize(items,pivot,1000,1000);assert.ok(result.limited);close(result.scale,1.25);
      close(result.objects[0].x,0);close(result.objects[1].x,100);
      result=api.resize(items,pivot,-5,1000);close(result.objects[0].size,.25);assert.ok(result.scale>0);
      assert.throws(()=>api.rotate([{...items[0],x:0,y:0}],{x:500,y:250},90,500),/outside/);
      assert.throws(()=>api.resize(items,pivot,NaN,1000),/Invalid/);
      assert.throws(()=>api.rotate(items,pivot,Infinity,1000),/Invalid/);
      assert.deepEqual(items.map(v=>v.x),[10,90]);
    """,[item(id='a',x=10,y=50,size=1),item(id='b',x=90,y=50,size=2)])

def test_transformed_masks_art_and_curves_survive_document_and_svg(tmp_path,monkeypatch):
    objects=[item(id='a',kind='polygon',points=[[-1,-1],[1,-1],[0,1]],handles=[[[-1,-1],[-.4,-1]],[[.4,-1],[1,-.4]],[[.4,1],[-.4,1]]],x=45,y=45,texture='art-1',group='room',masks=[dict(mode='erase',points=[[0,0]],width=.2,feather=.1,opacity=.5)]),item(id='b',kind='art',asset='art-1',x=60,y=55,group='room')]
    result=run("const pivot={x:500,y:750};process.stdout.write(JSON.stringify(api.rotate(api.resize(items,pivot,1.2,1500).objects,pivot,25,1500)));",objects)
    appearance=cartography.clean_appearance(dict(objects=result,assets=[png_asset()],scene=dict(space='local',canvas='portrait')),render_studio.LAYER_IDS)
    assert appearance['objects'][0]['masks']==objects[0]['masks'] and appearance['objects'][0]['handles']==objects[0]['handles']
    monkeypatch.setattr(scenes,'data_root',lambda:tmp_path)
    scene=scenes.create('Transformed');folder=scenes.resolve(scene['id'])
    document=docs.read_document(folder,'composition');document['settings']['appearance']=appearance
    acknowledged=docs.save_document(folder,document)
    assert docs.read_document(folder,'composition')==acknowledged
    svg=map_objects.svg_document(appearance,400,600)
    assert 'data-transform-handle' not in svg and 'data-transform-overlay' not in svg
    assert 'rotate(25' in svg and 'data:image/png;base64,' in svg

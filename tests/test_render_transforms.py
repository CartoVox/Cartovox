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


@pytest.mark.parametrize('height,angle',[(500,0),(1000,37),(1500,-73),(2000,160)])
@pytest.mark.parametrize('handle',['n','s','e','w'])
def test_side_resize_is_exact_affine_for_rotated_quarter_turn_members(height,angle,handle):
    objects=[item(id='a',x=45,y=45,size=8,aspect=1.2,angle=angle,flip=True,group='room'),
             item(id='b',x=55,y=55,size=6,aspect=.8,angle=angle-90,group='room')]
    run(f"""
      const h={height},frame=api.frame(items,h),handle='{handle}',factor=1.2;
      assert.equal(frame.stretchable,true);
      const result=api.stretch(items,frame,handle,factor,h);assert.equal(result.limited,false);
      const horizontal=['e','w'].includes(handle),axis=horizontal?'x':'y';
      const pivot=horizontal?(handle==='w'?frame.right:frame.left):(handle==='n'?frame.bottom:frame.top);
      function localPoint(item,p){{const a=item.angle*Math.PI/180,x=p[0]*item.size*5*item.aspect*(item.flip?-1:1),y=p[1]*item.size*5;
        return {{x:item.x*10+x*Math.cos(a)-y*Math.sin(a),y:item.y*h/100+x*Math.sin(a)+y*Math.cos(a)}};}}
      for(let i=0;i<items.length;i++)for(const sample of [[0,0],[-1,-1],[.7,-.2],[1,1]]){{
        const before=localPoint(items[i],sample),local=api.worldPoint({{angle:-frame.angle}},before);
        local[axis]=pivot+(local[axis]-pivot)*factor;
        const expected=api.worldPoint(frame,local),actual=localPoint(result.objects[i],sample);
        close(actual.x,expected.x);close(actual.y,expected.y);
      }}
      result.objects.forEach((item,i)=>{{assert.equal(item.angle,items[i].angle);assert.equal(item.flip,items[i].flip);assert.equal(item.group,'room');}});
      const restored=api.stretch(result.objects,api.frame(result.objects,h),handle,1/factor,h);
      restored.objects.forEach((item,i)=>{{for(const key of ['x','y','size','aspect'])close(item[key],items[i][key]);}});
    """,objects)


def test_side_limits_use_one_factor_and_mixed_axes_are_rejected():
    run("""
      let frame=api.frame(items,1000),result=api.stretch(items,frame,'e',20,1000);
      close(result.scale,2);assert.ok(result.limited);close(result.objects[0].aspect,4);
      const mixed=[items[0],{...items[1],angle:22}];
      assert.equal(api.frame(mixed,1000).stretchable,false);
      assert.throws(()=>api.stretch(mixed,api.frame(mixed,1000),'e',1.2,1000),/shared axes/);
      assert.throws(()=>api.stretch(items,frame,'e',NaN,1000),/Invalid/);
      result=api.stretch(items,frame,'s',-5,1000);assert.ok(result.scale>0);assert.ok(result.objects.every(v=>v.aspect<=4&&v.size>=.25));
      assert.deepEqual(api.stretch(items,frame,'e',1,1000).objects,items);
      const edge=[{...items[0],x:98,size:1,aspect:1}];
      result=api.stretch(edge,api.frame(edge,1000),'e',1000,1000);
      assert.ok(result.limited);assert.ok(result.objects[0].x<=100);assert.ok(result.objects[0].aspect<=4);
    """,[item(id='a',x=45,size=8,aspect=2),item(id='b',x=55,size=6,aspect=1)])


def test_side_geometry_survives_saved_document_recipe_and_scene_backup(tmp_path,monkeypatch):
    import base64
    objects=[item(id='a',kind='polygon',points=[[-1,-1],[1,-1],[0,1]],
      handles=[[[-1,-1],[-.4,-1]],[[.4,-1],[1,-.4]],[[.4,1],[-.4,1]]],
      x=45,y=45,size=8,aspect=1.2,angle=33,texture='art-1',group='room',
      masks=[dict(mode='erase',points=[[0,0]],width=.2,feather=.1,opacity=.5)]),
      item(id='b',kind='art',asset='art-1',x=55,y=55,size=6,angle=123,flip=True,group='room')]
    result=run("process.stdout.write(JSON.stringify(api.stretch(items,api.frame(items,1500),'e',1.3,1500).objects));",objects)
    appearance=cartography.clean_appearance(dict(objects=result,assets=[png_asset()],scene=dict(space='local',canvas='portrait')),render_studio.LAYER_IDS)
    for before,after in zip(objects,appearance['objects']):
        for key in ['handles','masks','points','angle','flip','group','asset','texture']:assert before[key]==after[key]
    monkeypatch.setattr(scenes,'data_root',lambda:tmp_path)
    scene=scenes.create('Stretched');folder=scenes.resolve(scene['id'])
    document=docs.read_document(folder,'composition');document['settings']['appearance']=appearance
    saved=docs.save_document(folder,document)
    imported=scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    assert docs.read_document(scenes.resolve(imported['id']),'composition')==saved
    svg=map_objects.svg_document(appearance,400,600)
    assert 'rotate(33' in svg and 'rotate(123' in svg and 'data:image/png;base64,' in svg
    assert 'data-transform-handle' not in svg
    output=tmp_path/'side-render'
    rendered=render_studio.render(str(folder),str(output),**saved['settings'])
    assert render_studio.flatten(rendered,str(output)).getbbox() is not None


def test_oriented_side_and_corner_gestures_keep_their_opposite_anchor():
    run("""
      const h=1500,frame=api.frame(items,h);
      const start=api.worldPoint(frame,{x:frame.right,y:frame.cy});
      const point=api.worldPoint(frame,{x:frame.left+(frame.right-frame.left)*1.2,y:frame.cy+100});
      const result=api.gesture(items,frame,'e',start,point,h);
      close(result.scale,1.2);const after=api.frame(result.objects,h);close(after.left,frame.left);close(after.top,frame.top);close(after.bottom,frame.bottom);
      const corner=api.worldPoint(frame,{x:frame.right,y:frame.bottom});
      const moved=api.worldPoint(frame,{x:frame.left+(frame.right-frame.left)*1.1,y:frame.top+(frame.bottom-frame.top)*1.1});
      const scaled=api.gesture(items,frame,'se',corner,moved,h);close(scaled.scale,1.1);
      const bounds=api.frame(scaled.objects,h);close(bounds.left,frame.left);close(bounds.top,frame.top);
      assert.deepEqual(items.map(row=>row.size),[8,6]);
    """,[item(id='a',x=45,y=45,size=8,angle=33),item(id='b',x=55,y=55,size=6,angle=123)])


@pytest.mark.parametrize('height',[500,1000,1500,2000])
def test_custom_pivot_rotation_corner_and_side_geometry(height):
    run(f"""
      const h={height},frame=api.frame(items,h),pivot={{x:350,y:h*.4}};
      let start={{x:pivot.x+100,y:pivot.y}},point={{x:pivot.x,y:pivot.y+100}};
      let result=api.gesture(items,frame,'rotate',start,point,h,false,pivot);
      close(result.degrees,90);assert.deepEqual(result.objects,api.rotate(items,pivot,90,h));
      start={{x:pivot.x+200,y:pivot.y+200}};point={{x:pivot.x+240,y:pivot.y+240}};
      result=api.gesture(items,frame,'se',start,point,h,false,pivot);
      close(result.scale,1.2);result.objects.forEach((item,i)=>{{const expected=api.resize(items,pivot,1.2,h).objects[i];for(const key of ['x','y','size','aspect'])close(item[key],expected[key]);}});
      const local=api.worldPoint({{angle:-frame.angle}},pivot);
      start=api.worldPoint(frame,{{x:local.x+200,y:local.y+100}});
      point=api.worldPoint(frame,{{x:local.x+240,y:local.y-70}});
      result=api.gesture(items,frame,'e',start,point,h,false,pivot);
      close(result.scale,1.2);result.objects.forEach((item,i)=>{{const expected=api.stretch(items,frame,'e',1.2,h,pivot).objects[i];for(const key of ['x','y','size','aspect'])close(item[key],expected[key]);}});
      const original=api.stretch(result.objects,api.frame(result.objects,h),'e',1/1.2,h,pivot).objects;
      original.forEach((item,i)=>{{for(const key of ['x','y','size','aspect'])close(item[key],items[i][key]);}});
    """,[item(id='a',x=45,y=45,size=8,angle=30),item(id='b',x=55,y=50,size=6,angle=120)])


def test_custom_pivot_rejects_invalid_or_singular_gestures():
    run("""
      const frame=api.frame(items,1000),pivot={x:500,y:500};
      // A pivot may sit up to one sheet off the canvas; beyond that, or not a number, it is refused.
      for(const invalid of [{x:-1001,y:500},{x:0,y:2001},{x:NaN,y:1},{x:1,y:Infinity}]){
        assert.throws(()=>api.gesture(items,frame,'se',{x:600,y:600},{x:700,y:700},1000,false,invalid),/within one sheet/);
      }
      assert.throws(()=>api.gesture(items,frame,'se',pivot,{x:700,y:700},1000,false,pivot),/on the pivot/);
      assert.throws(()=>api.gesture(items,frame,'rotate',pivot,{x:700,y:700},1000,false,pivot),/on the pivot/);
      assert.throws(()=>api.gesture(items,frame,'e',{x:500,y:600},{x:600,y:600},1000,false,pivot),/pivot axis/);
      const bounded=api.stretch(items,frame,'e',1000,1000,{x:0,y:500});assert.ok(bounded.limited);
      assert.ok(bounded.objects.every(item=>item.x<=100&&item.aspect<=4));
      assert.deepEqual(api.resize(items,pivot,1,1000).objects,items);
      assert.deepEqual(api.rotate(items,pivot,0,1000),items);
      assert.equal(items[0].x,50);
    """,[item(id='a',kind='rectangle',x=50,y=50,size=8)])


@pytest.mark.parametrize('height',[500,1000,1500,2000])
def test_artwork_snap_translation_edges_centers_bounds_and_no_mutation(height):
    values=[item(id='a',x=20,y=20,size=8,group='g'),item(id='b',x=30,y=20,size=8,group='g')]
    run(f"""
      const h={height},before=JSON.stringify(items),box=api.bounds(items,h);
      const target={{left:600,right:680,cx:640,top:box.top+100,bottom:box.bottom+100,cy:box.cy+100}};
      const result=api.snapTranslation(items,[target],h,640-box.cx-3,97,6);
      close(result.dx,640-box.cx);close(result.dy,100);assert.equal(result.guides.length,2);
      assert.equal(JSON.stringify(items),before);
      const edge=api.snapTranslation(items,[target],h,600-box.right+4,300,6);close(edge.dx,600-box.right);
      const free=api.snapTranslation(items,[target],h,640-box.cx-3,97,0);close(free.dx,640-box.cx-3);assert.equal(free.guides.length,0);
      const limit=api.snapTranslation(items,[{{left:2000,right:2100,cx:2050,top:0,bottom:0,cy:0}}],h,2000,0,6);close(limit.dx,700);assert(!limit.guides.some(g=>g.axis==='x'));
    """,values)


def test_snap_uses_rotated_frames_and_stable_nearest_target():
    run("""
      const box=api.bounds(items,1500),target={left:500,right:600,cx:550,top:600,bottom:700,cy:650};
      const result=api.snapTranslation(items,[target,{...target,cx:552}],1500,550-box.cx+1,650-box.cy-2,6);
      close(result.dx,550-box.cx);close(result.dy,650-box.cy);assert.equal(result.guides.length,2);
      close(result.guides[0].at,550);close(result.guides[1].at,650);
      assert.deepEqual(api.snapTranslation([],[],1000,4,5,6),{dx:0,dy:0,guides:[]});
    """,[item(id='a',x=30,y=30,size=8,aspect=2,angle=45)])


def test_a_drag_between_two_neighbours_settles_at_equal_gaps_with_two_markers():
    run("""
      const h=1000,box=api.bounds(items,h),w=box.right-box.left;
      const left={left:100,right:200,cx:150,top:box.top,bottom:box.bottom,cy:box.cy};
      const right={left:600,right:700,cx:650,top:box.top,bottom:box.bottom,cy:box.cy};
      const even=(600+200-w)/2-box.left;                     // box.left after the move
      const result=api.snapTranslation(items,[left,right],h,even+4,0,6);
      close(result.dx,even);
      const gaps=result.guides.filter(g=>g.kind==='gap');assert.equal(gaps.length,2);
      close(gaps[0].to-gaps[0].from,gaps[1].to-gaps[1].from);
      const far=api.snapTranslation(items,[left,right],h,even+20,0,6);close(far.dx,even+20);
      const off=api.snapTranslation(items,[left,{...right,top:box.bottom+50,bottom:box.bottom+90}],h,even+4,0,6);
      assert(!off.guides.some(g=>g.kind==='gap'),'a neighbour in another row does not count');
    """,[item(id='a',x=30,y=50,size=6)])


def test_a_side_handle_settles_on_a_neighbours_edge_and_corners_stay_free():
    run("""
      const frame={left:100,right:200,top:100,bottom:180,cx:150,cy:140,angle:0,stretchable:true};
      const target={left:300,right:400,cx:350,top:0,bottom:60,cy:30};
      const grip={x:200,y:140};
      const east=api.snapHandle(frame,'e',grip,{x:303,y:140},[target],6);
      close(east.point.x,300);close(east.point.y,140);assert.equal(east.guides.length,1);close(east.guides[0].at,300);
      // Pressed 4 units outside the edge: the stretched edge, not the pointer, lands on the target.
      const off=api.snapHandle(frame,'e',{x:204,y:140},{x:309,y:140},[target],6);
      close(100+(off.point.x-100)*(200-100)/(204-100),300);
      const south=api.snapHandle(frame,'s',{x:150,y:180},{x:150,y:57},[target],6);close(south.point.y,60);
      assert.deepEqual(api.snapHandle(frame,'se',grip,{x:303,y:57},[target],6),{point:{x:303,y:57},guides:[]});
      assert.deepEqual(api.snapHandle({...frame,angle:30},'e',grip,{x:303,y:140},[target],6).guides,[]);
      assert.deepEqual(api.snapHandle(frame,'e',grip,{x:303,y:140},[target],0).guides,[]);
      assert.deepEqual(api.snapHandle(frame,'e',grip,{x:320,y:140},[target],6).point,{x:320,y:140});
    """,[])


def test_a_pivot_may_sit_off_the_sheet_but_not_far_off_it():
    run("""
      assert.deepEqual(api.checkPivot({x:-1000,y:-500},500),{x:-1000,y:-500});
      assert.deepEqual(api.checkPivot({x:2000,y:1000},500),{x:2000,y:1000});
      assert.throws(()=>api.checkPivot({x:-1001,y:0},500),/within one sheet/);
      assert.throws(()=>api.checkPivot({x:0,y:1001},500),/within one sheet/);
      assert.throws(()=>api.checkPivot({x:NaN,y:0},500),/within one sheet/);
      // Rotating about a point off the sheet moves an object as well as turning it.
      const [turned]=api.rotate(items,{x:-500,y:250},10,500);
      assert.ok(Math.abs(turned.y-items[0].y)>1);
    """,[item(id='a',x=60,y=50,size=6)])


def test_a_dragged_vertex_settles_on_a_vertex_first_then_on_frame_edges():
    run("""
      const targets={points:[{x:300,y:200},{x:305,y:260}],frames:[{left:600,right:700,cx:650,top:100,bottom:180,cy:140}]};
      let r=api.snapPoint({x:303,y:204},targets,6);
      assert.deepEqual(r.point,{x:300,y:200});assert.equal(r.vertex,true);assert.equal(r.guides[0].kind,'point');
      r=api.snapPoint({x:648,y:400},targets,6);
      assert.deepEqual(r.point,{x:650,y:400});assert.equal(r.vertex,undefined);
      assert.equal(r.guides.length,1);assert.equal(r.guides[0].axis,'x');assert.equal(r.guides[0].at,650);
      r=api.snapPoint({x:403,y:178},targets,6);
      assert.deepEqual(r.point,{x:403,y:180});
      r=api.snapPoint({x:303,y:204},targets,0);
      assert.deepEqual(r.point,{x:303,y:204});assert.equal(r.guides.length,0);
    """,[])


def test_a_caption_aligns_above_below_or_on_artwork_and_stays_on_the_sheet():
    script = """
      const api=require(process.argv[1]),assert=require('node:assert/strict');
      const frame={left:40,right:60,cx:50,top:30,bottom:50,cy:40};
      assert.deepEqual(api.alignTo(frame,'center'),{x:50,y:40});
      assert.deepEqual(api.alignTo(frame,'above',1),{x:50,y:27});
      assert.deepEqual(api.alignTo(frame,'below',2),{x:50,y:56});
      assert.deepEqual(api.alignTo({...frame,top:1},'above',1),{x:50,y:0});
      assert.throws(()=>api.alignTo(null,'above'));assert.throws(()=>api.alignTo(frame,'beside'));
      assert.deepEqual(Object.keys(api.ALIGNMENTS),['center','above','below','left','right']);
      // Left and right need the caption's measured width: its centre sits
      // half a letter plus half its width clear of the artwork.
      assert.throws(()=>api.alignTo(frame,'left'),/not been measured/);
      const extent={width:12,em:2};
      assert.deepEqual(api.alignTo(frame,'left',1,extent),{x:33,y:40});
      assert.deepEqual(api.alignTo(frame,'right',1,extent),{x:67,y:40});
      assert.throws(()=>api.alignTo({...frame,left:10},'left',1,extent),/no room on the sheet left/);
      assert.throws(()=>api.alignTo({...frame,right:90},'right',1,extent),/no room on the sheet right/);
      // A measurement is used only for the caption as it is now.
      const caption={text:'Tor',size:1,font:'layer',spacing:0};
      const made={text:'Tor',size:1,font:'layer',spacing:0,width:3,em:1.3};
      assert.equal(api.measured(caption,made),made);
      assert.equal(api.measured({...caption,text:'Tor Hill'},made),null);
      assert.equal(api.measured({...caption,size:2},made),null);
      assert.equal(api.measured({...caption,angle:10},made),null);
      assert.equal(api.measured(caption,null),null);
    """
    subprocess.run([NODE, '-e', script, str(Path(__file__).parents[1] / 'web/render-lettering.js')],
                   capture_output=True, text=True, check=True)


def test_the_plan_measures_level_captions_with_the_renderers_own_faces():
    from world import map_lettering
    captions = map_lettering.clean_captions([
        {'text': 'Tor'}, {'text': 'Tor of the Long Hill'}, {'text': 'Tor', 'size': 2},
        {'text': 'Bent', 'curve': 20}, {'text': 'Turned', 'angle': 15}])
    appearance = {'page_labels': captions, 'layer_styles': {}}
    small, long, big, bent, turned = map_lettering.extents(appearance, 2000, 1000)
    assert bent is None and turned is None, 'a turned or bent caption has no one width across'
    assert 0 < small['width'] < long['width'] < 100
    assert big['width'] > small['width'] * 1.8 and big['em'] > small['em'] * 1.8
    assert small['text'] == 'Tor' and small['size'] == 1 and small['font'] == 'layer'
    # The same caption on a larger sheet is the same share of it.
    again = map_lettering.extents(appearance, 4000, 2000)[0]
    assert abs(again['width'] - small['width']) < small['width'] * 0.08
    layout = map_lettering.layout(captions[1], appearance, 2000, 1000, {})
    assert abs(long['width'] - layout['length'] / 2000 * 100) < 1e-3

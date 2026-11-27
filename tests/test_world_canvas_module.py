"""Executable contracts for the blank canvas: brushes, drafts, and the hand-off
to the import workshop."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from app_composition_probe import run_app_section


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


def _run(script):
    canvas = (WEB / "world-canvas.js").as_posix()
    workshop = (WEB / "import-workshop.js").as_posix()
    source = textwrap.dedent(f"""
      const canvasModule=require({json.dumps(canvas)});
      const workshopModule=require({json.dumps(workshop)});
      function classList(initial=[]){{return {{values:new Set(initial),
        add(name){{this.values.add(name);}},remove(name){{this.values.delete(name);}},
        toggle(name,on){{if(on===undefined)on=!this.values.has(name);
          if(on)this.values.add(name);else this.values.delete(name);}},
        contains(name){{return this.values.has(name);}}}};}}
      function fakeContext(canvas){{return {{
        createImageData(w,h){{return {{width:w,height:h,data:new Uint8ClampedArray(w*h*4)}};}},
        putImageData(image){{canvas.pixels=image.data;}},
        getImageData(x,y,w,h){{return {{width:w,height:h,data:canvas.pixels||new Uint8ClampedArray(w*h*4)}};}},
        drawImage(){{}},setTransform(){{}},clearRect(){{}},fillRect(){{}},strokeRect(){{}},
        beginPath(){{}},arc(){{}},stroke(){{}},fill(){{}},moveTo(){{}},lineTo(){{}},
        setLineDash(){{}},strokeText(){{}},fillText(){{}},save(){{}},restore(){{}},
        closePath(){{}},rect(){{}}}};}}
      function fakeCanvas(){{const canvas={{width:0,height:0,pixels:null,style:{{}},
        getContext(){{return fakeContext(canvas);}},
        toDataURL(){{const p=canvas.pixels||[];
          return 'data:image/png;base64,'+Buffer.from([p[0],p[1],p[2],p[3],
            p[(canvas.width*canvas.height-1)*4]]).toString('base64');}}}};return canvas;}}
      const nodes={{}};
      function node(id){{return nodes[id]||(nodes[id]={{id,value:'',files:[],disabled:false,
        title:'',textContent:'',innerHTML:'',checked:true,dataset:{{}},style:{{}},
        classList:classList(id==='world-canvas'?['hidden']:[]),listeners:{{}},
        attributes:{{}},
        addEventListener(name,handler){{this.listeners[name]=handler;}},
        removeEventListener(name,handler){{if(this.listeners[name]===handler)delete this.listeners[name];}},
        setAttribute(name,value){{this.attributes[name]=String(value);}},
        getBoundingClientRect(){{return {{left:0,top:0,width:800,height:400}};}},
        focus(){{}},click(){{this.clicked=(this.clicked||0)+1;}},
        querySelector:()=>null,getContext(){{return fakeContext(this);}}}});}}
      const document={{getElementById:node,listeners:{{}},
        addEventListener(name,handler){{this.listeners[name]=handler;}},
        removeEventListener(name,handler){{if(this.listeners[name]===handler)delete this.listeners[name];}},
        createElement(){{return fakeCanvas();}}}};
      const stored=new Map();const storage={{getItem:key=>stored.get(key)??null,
        setItem:(key,value)=>stored.set(key,value),removeItem:key=>stored.delete(key)}};
      const frames=[];const raf=callback=>{{frames.push(callback);return frames.length;}};
      function flush(){{while(frames.length)frames.shift()();}}
      let timerId=0;const timers=new Map();
      const base={{document,storage,createCanvas:fakeCanvas,requestAnimationFrame:raf,
        devicePixelRatio:1,window:{{addEventListener(){{}},removeEventListener(){{}}}},
        setTimeout:(callback,delay)=>{{const id=++timerId;timers.set(id,{{callback,delay}});return id;}},
        clearTimeout:id=>timers.delete(id)}};
      function runTimers(){{for(const [id,timer] of [...timers.entries()]){{timers.delete(id);timer.callback();}}}}
      (async()=>{{
        {script}
      }})().catch(error=>{{console.error(error);process.exitCode=1;}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=120)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_clearing_kept_history_clears_open_canvas_and_releases_its_subscription():
    result = _run("""
      const listeners=new Set();
      const keptHistory={onCleared(listener){listeners.add(listener);return()=>listeners.delete(listener);}};
      const controller=canvasModule.create({...base,keptHistory});
      controller.init();controller.init();
      const subscribed=listeners.size;
      const s=controller.state;s.history=[{test:1}];s.future=[{test:2}];
      for(const listener of listeners)listener({world:'other-world'});
      const scoped=s.history.length;
      s.hd={parent:{history:[{test:3}],future:[{test:4}]}};
      for(const listener of listeners)listener({world:null});
      const cleared=[s.history.length,s.future.length,s.hd.parent.history.length,s.hd.parent.future.length];
      controller.dispose();const disposed=listeners.size;
      controller.init();const reopened=listeners.size;controller.dispose();
      process.stdout.write(JSON.stringify({subscribed,scoped,cleared,disposed,reopened}));
    """)
    assert result == {'subscribed': 1, 'scoped': 1, 'cleared': [0, 0, 0, 0],
                      'disposed': 0, 'reopened': 1}


def test_disk_autosave_survives_browser_quota_failure_and_keeps_exact_heights():
    result = _run("""
      const calls=[];const saves=new Map();
      const controller=canvasModule.create({...base,durableDrafts:true,
        storage:{...storage,setItem(){throw Error('quota exceeded');}},
        window:{...base.window,crypto:require('node:crypto').webcrypto},
        fetch:async(url,options)=>{const b=JSON.parse(options.body);calls.push(b.action);
          if(b.action==='list')return {ok:true,json:async()=>({drafts:[]})};
          saves.set(b.id,b);return {ok:true,json:async()=>({revision:b.revision+1})};}});
      controller.open();await new Promise(resolve=>setTimeout(resolve,0));
      controller.state.field[7]=0.612345;controller.state.strokes=1;
      controller.state.activeOutline={points:[[1,2],[3,4]]};
      const ok=await controller.flushDraft();
      const draft=JSON.parse([...saves.values()].at(-1).text);
      const reopened=canvasModule.deserializeDraft(JSON.stringify(draft));
      process.stdout.write(JSON.stringify({ok,pending:reopened.pending,
        height:reopened.field[7],expected:controller.state.field[7],calls,
        status:node('world-canvas-save-status').textContent,local:stored.has(canvasModule.DRAFT_KEY)}));
    """)
    assert result['ok'] and result['height'] == result['expected']
    assert result['pending']['activeOutline']['points'] == [[1, 2], [3, 4]]
    assert result['calls'].count('save') == 1 and not result['local']
    assert 'Draft saved' in result['status']


@pytest.mark.parametrize('kind', ['stl', 'obj'])
def test_mesh_export_failure_offers_png_without_attempting_a_download(kind):
    result = _run("""
      let downloads=0;
      const controller=canvasModule.create({...base,download:()=>downloads++,
        fetch:async()=>({ok:false,json:async()=>({error:'That mesh would exceed 2,200,000 triangles'})})});
      controller.open();node('world-canvas-save-format').value=FORMAT;
      const ok=await controller.download();
      process.stdout.write(JSON.stringify({ok,downloads,text:node('world-canvas-export-text').textContent,
        hidden:node('world-canvas-export-message').hidden,draft:stored.has(canvasModule.DRAFT_KEY)}));
    """.replace('FORMAT', json.dumps(kind)))
    assert result['ok'] is False and result['downloads'] == 0 and result['hidden'] is False
    assert 'file was not saved' in result['text'] and 'Heightmap PNG' in result['text']
    assert result['draft']


@pytest.mark.parametrize('kind', ['stl', 'obj'])
@pytest.mark.parametrize('succeeds', [True, False])
def test_close_waits_for_drawing_export_and_does_not_start_duplicate_downloads(kind, succeeds):
    result = _run("""
      let finish,downloads=0,requests=0;
      const wait=new Promise(resolve=>finish=resolve);
      const controller=canvasModule.create({...base,download:()=>downloads++,
        fetch:async()=>{requests++;await wait;return {ok:SUCCESS,
          json:async()=>SUCCESS ? {name:'drawn-world.'+FORMAT,data_url:'data:text/plain;base64,dmVy'}
            : {error:'That mesh would exceed 2,200,000 triangles'}};}});
      controller.open();node('world-canvas-save-format').value=FORMAT;
      const exported=controller.download();const duplicate=controller.download();
      let finished=false;
      const closing=controller.flushBeforeClose().then(ok=>{finished=true;return ok;});
      await new Promise(resolve=>setTimeout(resolve,0));
      const waited=!finished;finish();
      const closed=await closing;await exported;await duplicate;
      const retry=await controller.flushBeforeClose();
      process.stdout.write(JSON.stringify({waited,closed,retry,downloads,requests}));
    """.replace('FORMAT', json.dumps(kind)).replace('SUCCESS', json.dumps(succeeds)))
    assert result == {'waited': True, 'closed': succeeds, 'retry': True,
                      'downloads': int(succeeds), 'requests': 1}


def test_close_keeps_pending_names_until_saved_or_cancelled():
    result = _run("""
      const notices=[];
      const controller=canvasModule.create({...base,notifySaveFailure:text=>notices.push(text)});
      controller.open();controller.openLabelEditor({x:20,y:20});
      const untouched=await controller.flushBeforeClose();
      node('world-canvas-label-text').value='Unfinished town';
      const pending=await controller.flushBeforeClose();
      controller.saveLabel();const saved=await controller.flushBeforeClose();
      controller.openLabelEditor({index:0});node('world-canvas-label-kind').value='water';
      const kindPending=await controller.flushBeforeClose();
      controller.closeLabelEditor();const cancelled=await controller.flushBeforeClose();
      process.stdout.write(JSON.stringify({untouched,pending,saved,kindPending,cancelled,
        text:controller.state.labels[0].text,notices}));
    """)
    assert result['untouched'] and result['saved'] and result['cancelled']
    assert not result['pending'] and not result['kindPending']
    assert result['text'] == 'Unfinished town'
    assert len(result['notices']) == 2 and 'Save or cancel' in result['notices'][0]


def test_close_refuses_failed_disk_save_and_allows_retry():
    result = _run("""
      let failing=true;const records=[];
      const controller=canvasModule.create({...base,durableDrafts:true,
        window:{...base.window,crypto:require('node:crypto').webcrypto},
        fetch:async(url,options)=>{const body=JSON.parse(options.body);
          if(body.action==='list')return {ok:true,json:async()=>({drafts:[]})};
          if(failing)return {ok:false,json:async()=>({error:'disk full'})};
          records.push(body);return {ok:true,json:async()=>({revision:body.revision+1})};}});
      controller.open();await new Promise(resolve=>setTimeout(resolve,0));
      controller.state.field[7]=0.612345;controller.state.strokes=1;
      const refused=await controller.flushBeforeClose();const expected=controller.state.field[7];
      const warning=node('world-canvas-save-status').textContent;
      failing=false;const saved=await controller.flushBeforeClose();
      const restored=canvasModule.deserializeDraft(records.at(-1).text);
      process.stdout.write(JSON.stringify({refused,saved,warning,expected,height:restored.field[7]}));
    """)
    assert result['refused'] is False and result['saved'] is True
    assert 'Draft not saved' in result['warning'] and result['height'] == result['expected']


TRACE_FIXTURE = """
  class TraceReader {readAsDataURL(file){this.result=file.data;
    queueMicrotask(()=>file.bad ? this.onerror() : this.onload());}}
  class TraceImage {set src(value){this.source=value;queueMicrotask(()=>this.onload());}
    get src(){return this.source;}}
  const records=new Map();let failing=false;let onSave=()=>{};
  const setup={...base,Image:TraceImage,FileReader:TraceReader,durableDrafts:true,
    window:{...base.window,crypto:require('node:crypto').webcrypto},
    fetch:async(url,options)=>{const body=JSON.parse(options.body);
      if(body.action==='list')return {ok:true,json:async()=>({drafts:[...records.values()].reverse()})};
      if(body.action==='read')return {ok:true,json:async()=>({draft:records.get(body.id)})};
      if(failing)return {ok:false,json:async()=>({error:'disk full'})};
      const row={...body,revision:body.revision+1};records.set(body.id,row);
      onSave(body);
      return {ok:true,json:async()=>row};}};
  const controller=canvasModule.create(setup);controller.open();
  await new Promise(resolve=>setTimeout(resolve,0));
  const s=controller.state;s.width=64;s.height=32;s.field=new Float32Array(2048).fill(.3);
  s.field[7]=.612345;s.strokes=2;s.starterSeed=17;s.shown=null;s.surface=null;
  s.labels=[{x:12,y:8,text:'Old city',kind:'place'}];s.cover=new Uint8Array(2048).fill(255);s.cover[7]=0;
  controller.setTool('outline');s.activeOutline={points:[[1,2],[3,4]]};
  s.history=[{field:new Float32Array(2048).fill(.3),width:64,height:32,starterSeed:null}];
  const original=controller.draftText(true);
  const firstImage={size:3,data:'data:image/png;base64,Zmlyc3Q='};
  const secondImage={size:3,data:'data:image/png;base64,c2Vjb25k'};
"""


def test_tracing_uses_fresh_terrain_and_restores_the_original_after_replacing_images():
    result = _run(TRACE_FIXTURE + """
      const started=await controller.openTraceFile(firstImage);
      const fresh={land:s.field.some(value=>value>.5),labels:s.labels.length,
        pending:s.activeOutline,cover:s.cover,undo:s.history.length};
      s.field[9]=.75;s.labels=[{x:15,y:9,text:'Traced city',kind:'place'}];s.strokes=1;
      const replaced=await controller.openTraceFile(secondImage);
      const secondFresh=!s.field.some(value=>value>.5)&&!s.labels.length;
      const sameOriginal=s.drawingBeforeTrace===original;
      s.field[11]=.85;s.strokes=1;
      const restored=await controller.removeTrace();await controller.flushBeforeClose();
      const copies=[...records.values()].filter(row=>row.kind==='backup');
      process.stdout.write(JSON.stringify({started,fresh,replaced,secondFresh,sameOriginal,restored,
        exact:controller.draftText(true)===original,trace:s.trace,undo:s.history.length,
        copies:copies.map(row=>({name:row.name,text:row.text}))}));
    """)
    assert result['started'] and result['replaced'] and result['restored']
    assert result['fresh'] == {'land': False, 'labels': 0, 'pending': None, 'cover': None, 'undo': 0}
    assert result['secondFresh'] and result['sameOriginal'] and result['exact']
    assert result['trace'] is None and result['undo'] == 1
    traces = [json.loads(row['text']) for row in result['copies'] if row['name'] == 'Traced drawing']
    assert any(trace['labels'] and trace['labels'][0]['text'] == 'Traced city' for trace in traces)


def test_trace_original_survives_disk_recovery_without_browser_cache():
    result = _run(TRACE_FIXTURE + """
      await controller.openTraceFile(firstImage);s.field[9]=.75;s.strokes=1;
      await controller.flushBeforeClose();stored.clear();
      const reopened=canvasModule.create(setup);reopened.open();
      await reopened.flushDraft();
      const hadReference=Boolean(reopened.state.trace);
      const heldOriginal=reopened.state.drawingBeforeTrace===original;
      const ok=await reopened.removeTrace();
      process.stdout.write(JSON.stringify({hadReference,heldOriginal,ok,
        exact:reopened.draftText(true)===original}));
    """)
    assert result == {'hadReference': True, 'heldOriginal': True, 'ok': True, 'exact': True}


def test_trace_switch_captures_edits_made_while_the_original_save_finishes():
    result = _run(TRACE_FIXTURE + """
      let draftSaves=0;
      onSave=body=>{
        if(body.kind==='backup')s.field[5]=.72;
        if(body.kind==='draft'&&++draftSaves===2)queueMicrotask(()=>{
          s.field[6]=.82;controller.saveDraft();});
      };
      const ok=await controller.openTraceFile(firstImage);onSave=()=>{};
      const returned=canvasModule.deserializeDraft(s.drawingBeforeTrace);
      await controller.removeTrace();
      process.stdout.write(JSON.stringify({ok,first:returned.field[5],last:returned.field[6],
        expectedFirst:Math.fround(.72),expectedLast:Math.fround(.82),restored:s.field[6]}));
    """)
    assert result['ok'] and result['first'] == result['expectedFirst']
    assert result['last'] == result['expectedLast'] == result['restored']


@pytest.mark.parametrize('failure', ['image', 'save', 'name'])
def test_a_failed_trace_switch_keeps_the_original_drawing(failure):
    result = _run(TRACE_FIXTURE + """
      if(FAILURE==='save')failing=true;
      if(FAILURE==='name'){controller.openLabelEditor({x:10,y:10});node('world-canvas-label-text').value='Pending name';}
      const ok=await controller.openTraceFile({...firstImage,bad:FAILURE==='image'});
      process.stdout.write(JSON.stringify({ok,exact:controller.draftText(true)===original,
        trace:s.trace,background:s.drawingBeforeTrace}));
    """.replace('FAILURE', json.dumps(failure)))
    assert result == {'ok': False, 'exact': True, 'trace': None, 'background': None}


def test_failed_save_when_removing_trace_keeps_both_drawings_available():
    result = _run(TRACE_FIXTURE + """
      await controller.openTraceFile(firstImage);s.field[9]=.75;s.strokes=1;
      const traced=controller.draftText(true);failing=true;
      const refused=await controller.removeTrace();const kept=controller.draftText(true)===traced;
      failing=false;const restored=await controller.removeTrace();
      process.stdout.write(JSON.stringify({refused,kept,restored,exact:controller.draftText(true)===original}));
    """)
    assert result == {'refused': False, 'kept': True, 'restored': True, 'exact': True}


def test_keys_pressed_in_drawings_and_drafts_belong_to_that_shelf():
    result = _run("""
      const controller=canvasModule.create(base);controller.open();
      controller.state.activeOutline={points:[[1,2],[3,4],[5,6]]};
      const inside=id=>({tagName:'BUTTON',closest:selector=>selector==='[role="dialog"]'?{id}:null});
      let pressed=0;const press=(key,id)=>document.listeners.keydown({key,target:inside(id),
        preventDefault(){pressed+=1;}});
      press('Enter','drawing-drafts-modal');press('Escape','drawing-drafts-modal');
      const shelf={outline:Boolean(controller.state.activeOutline),pressed,
        open:!nodes['world-canvas'].classList.contains('hidden')};
      press('Escape','world-canvas');
      process.stdout.write(JSON.stringify({shelf,canvasOutline:Boolean(controller.state.activeOutline)}));
    """)
    # Enter presses the shelf's own button and Escape closes only the shelf.
    assert result['shelf'] == {'outline': True, 'pressed': 0, 'open': True}
    assert result['canvasOutline'] is False


def test_a_trace_is_only_removed_by_returning_to_the_drawing_it_set_aside():
    result = _run(TRACE_FIXTURE + """
      s.trace={src:'data:image/png;base64,Zmlyc3Q='};s.drawingBeforeTrace=null;
      const before=controller.draftText(true);
      const removed=await controller.removeTrace();
      process.stdout.write(JSON.stringify({removed,kept:Boolean(s.trace),same:controller.draftText(true)===before}));
    """)
    assert result == {'removed': False, 'kept': True, 'same': True}


def test_a_large_canvas_leaves_room_in_its_autosave_for_the_reference_image():
    result = _run(TRACE_FIXTURE + """
      const image={size:20*1024*1024,data:'data:image/png;base64,Zmlyc3Q='};
      const small=await controller.openTraceFile(image);
      const oversized=await controller.openTraceFile({...image,size:33*1024*1024});
      const smallNotice=s.notice?.text||'';
      // A traced draft holds the drawing twice; at full size that leaves
      // about 15 MB of the 96 MB autosave for the image.
      s.width=3072;s.height=1536;
      const large=await controller.openTraceFile(image);
      process.stdout.write(JSON.stringify({small,oversized,smallNotice,large,notice:s.notice?.text||''}));
    """)
    assert result['small'] is True and result['oversized'] is False and result['large'] is False
    assert result['smallNotice'] == 'Choose a reference image smaller than 32 MB.'
    assert result['notice'].startswith('Choose a reference image smaller than 15 MB for a canvas this large')


@pytest.mark.parametrize('edit_during_restore', [False, True])
def test_a_browser_copy_that_cannot_be_written_never_stays_behind_as_stale(edit_during_restore):
    result = _run("""
      const records=new Map();let quota=false;
      const cache={...storage,setItem(key,text){
        if(quota && key===canvasModule.DRAFT_KEY)throw Error('quota');storage.setItem(key,text);}};
      const setup={...base,storage:cache,durableDrafts:true,
        window:{...base.window,crypto:require('node:crypto').webcrypto},
        fetch:async(url,options)=>{
          const b=JSON.parse(options.body);let value;
          if(b.action==='list')value={drafts:[...records.values()]};
          if(b.action==='read')value={draft:records.get(b.id)};
          if(b.action==='save'){
            const held=records.get(b.id);
            if((held?.revision||0)!==b.revision)return {ok:false,status:409,json:async()=>({error:'changed elsewhere'})};
            const row={...b,revision:b.revision+1};records.set(b.id,row);value=row;
          }
          return {ok:true,json:async()=>value};}};
      const first=canvasModule.create(setup);first.open();
      await new Promise(resolve=>setTimeout(resolve,0));
      first.state.field[3]=0.612345;first.state.strokes=1;await first.flushDraft();
      const originalId=[...records.keys()][0];
      quota=true;first.state.field[3]=0.712345;await first.flushDraft();
      const expected=first.state.field[3];const cacheLeft=stored.has(canvasModule.DRAFT_KEY);
      const second=canvasModule.create(setup);second.open();
      if(EDIT_DURING_RESTORE){second.state.field[3]=0.812345;second.state.strokes=1;}
      const foreground=second.state.field[3];await second.flushDraft();
      const original=canvasModule.deserializeDraft(records.get(originalId).text);
      const copies=[...records.values()].filter(row=>row.kind!=='draft');
      process.stdout.write(JSON.stringify({height:second.state.field[3],expected,foreground,cacheLeft,
        disk:original.field[3],drafts:[...records.values()].filter(row=>row.kind==='draft').length,
        copies:copies.map(row=>row.name)}));
    """.replace('EDIT_DURING_RESTORE', json.dumps(edit_during_restore)))
    # The older browser copy is removed when the newer one cannot be written,
    # so the newer disk draft is what comes back and nothing is filed twice.
    assert result['cacheLeft'] is False and result['copies'] == []
    assert result['disk'] == result['expected']
    if edit_during_restore:
        # Strokes made while the disk read was pending become their own draft.
        assert result['height'] == result['foreground'] and result['height'] > result['disk']
        assert result['drafts'] == 2
    else:
        assert result['height'] == result['disk'] and result['drafts'] == 1


def test_the_land_brush_raises_ocean_to_lowland_and_wraps_across_the_seam():
    result = _run("""
      const m=canvasModule;const w=64,h=32;const field=m.createField(w,h);
      const rect=m.stamp(field,w,h,{tool:'land',x:1,y:16,radius:5,strength:1,hardness:1});
      const centre=field[16*w+1];const farSide=field[16*w+(w-2)];const untouched=field[16*w+32];
      const summary=m.fieldSummary(field);
      const soft=m.createField(w,h);
      m.stamp(soft,w,h,{tool:'land',x:32,y:16,radius:8,strength:1,hardness:0});
      const rim=soft[16*w+38];
      process.stdout.write(JSON.stringify({rect,centre,farSide,untouched,summary,rim,
        ocean:m.OCEAN_LEVEL,land:m.LAND_LEVEL,sea:m.SEA_LEVEL,
        falloff:[m.falloff(0,0.5),m.falloff(0.5,0.5),m.falloff(0.99,0.5),m.falloff(1,0.5)]}));
    """)
    assert result["rect"]["x0"] < 0 and result["rect"]["changed"] is True
    assert result["centre"] == pytest.approx(result["land"], abs=1e-6)
    assert result["farSide"] == pytest.approx(result["land"], abs=1e-6), \
        "a dab at the western edge must land on the eastern edge too"
    assert result["untouched"] == pytest.approx(result["ocean"], abs=1e-6)
    assert 0 < result["summary"]["land_share"] < 0.1
    assert result["ocean"] < result["rim"] < result["land"], \
        "a soft brush leaves a shelf between ocean floor and lowland"
    assert result["falloff"] == [1, 1, pytest.approx(0.0012, abs=1e-3), 0]


def test_detected_coastline_keeps_land_height_and_undoes_as_one_edit():
    result = _run("""
      const controller=canvasModule.create({...base,createCanvas(){
        const c=fakeCanvas();c.pixels=new Uint8ClampedArray(1024*512*4);
        c.pixels[100*4]=255;c.pixels[101*4]=255;return c;
      }});
      controller.open();flush();
      controller.state.field[100]=0.9;controller.state.field[200]=0.8;
      controller.state.labels=[{x:10,y:10,text:'Keep me'}];
      const applied=controller.applyDetectedCoastline({}, {width:1024,height:512});
      const after=[100,101,200].map(i=>controller.state.field[i]);
      const labels=controller.state.labels;
      controller.undo();const undone=[100,101,200].map(i=>controller.state.field[i]);
      const wrong=controller.applyDetectedCoastline({}, {width:2048,height:1024});
      process.stdout.write(JSON.stringify({applied,after,undone,labels,wrong}));
    """)
    assert result["applied"] is True and result["wrong"] is False
    assert result["after"] == pytest.approx([0.9, 0.58, 0.3])
    assert result["undone"] == pytest.approx([0.9, 0.3, 0.8])
    assert result["labels"][0]["text"] == "Keep me"


def test_water_raise_lower_smooth_and_flatten_do_what_they_say():
    result = _run("""
      const m=canvasModule;const w=48,h=24;const field=m.createField(w,h,m.LAND_LEVEL);
      const at=(x,y)=>field[y*w+x];
      m.stamp(field,w,h,{tool:'water',x:8,y:12,radius:4,strength:1,hardness:1});
      const water=at(8,12);
      for(let i=0;i<30;i++)m.stamp(field,w,h,{tool:'raise',x:24,y:12,radius:4,strength:1,hardness:1});
      const peak=at(24,12);
      for(let i=0;i<60;i++)m.stamp(field,w,h,{tool:'raise',x:24,y:12,radius:4,strength:1,hardness:1});
      const clamped=at(24,12);
      m.stamp(field,w,h,{tool:'lower',x:40,y:12,radius:4,strength:1,hardness:1});
      const valley=at(40,12);
      const before=Math.abs(at(24,12)-at(24,17));
      for(let i=0;i<6;i++)m.stamp(field,w,h,{tool:'smooth',x:24,y:15,radius:6,strength:1,hardness:1});
      const after=Math.abs(at(24,12)-at(24,17));
      m.stamp(field,w,h,{tool:'flatten',x:8,y:12,radius:4,strength:1,hardness:1,target:0.75});
      const plateau=at(8,12);
      const seg=m.createField(w,h);
      const dirty=m.strokeSegment(seg,w,h,[4,12],[44,12],{tool:'land',radius:3,strength:1,hardness:1});
      const gaps=[];for(let x=4;x<=44;x++)if(seg[12*w+x]<m.SEA_LEVEL)gaps.push(x);
      process.stdout.write(JSON.stringify({water,peak,clamped,valley,before,after,plateau,dirty,gaps,
        land:m.LAND_LEVEL,ocean:m.OCEAN_LEVEL}));
    """)
    assert result["water"] == pytest.approx(result["ocean"], abs=1e-6)
    assert result["peak"] > result["land"] + 0.3
    assert result["clamped"] == 1, "relief is clamped at the top of the range"
    assert result["valley"] < result["land"]
    assert result["after"] < result["before"], "smoothing reduces local contrast"
    assert result["plateau"] == pytest.approx(0.75, abs=1e-6)
    assert result["dirty"]["x0"] <= 4 and result["dirty"]["x1"] >= 47
    assert result["gaps"] == [], "a fast drag still leaves a continuous stroke"


def test_starter_continents_are_seeded_seamless_and_hit_the_requested_land_share():
    result = _run("""
      const m=canvasModule;const w=256,h=128;
      const a=m.starterField(w,h,4471,{landShare:0.3});
      const b=m.starterField(w,h,4471,{landShare:0.3});
      const c=m.starterField(w,h,4472,{landShare:0.3});
      let same=true,different=false;
      for(let i=0;i<a.length;i++){if(a[i]!==b[i])same=false;if(a[i]!==c[i])different=true;}
      let seam=0;for(let y=0;y<h;y++)seam=Math.max(seam,Math.abs(a[y*w]-a[y*w+w-1]));
      let interior=0;for(let y=0;y<h;y++)interior=Math.max(interior,Math.abs(a[y*w+100]-a[y*w+101]));
      const summary=m.fieldSummary(a);
      const wet=m.fieldSummary(m.starterField(w,h,9,{landShare:0.1})).land_share;
      process.stdout.write(JSON.stringify({same,different,seam,interior,summary,wet}));
    """)
    assert result["same"] is True and result["different"] is True
    assert result["summary"]["land_share"] == pytest.approx(0.3, abs=0.01)
    assert result["wet"] == pytest.approx(0.1, abs=0.01)
    assert result["summary"]["highest"] > 0.85 and result["summary"]["lowest"] < 0.2
    assert result["seam"] <= result["interior"] * 3 + 0.02, \
        "the eastern and western edges must meet: the planet wraps"


def test_drafts_round_trip_and_the_export_is_a_grayscale_heightfield():
    result = _run("""
      const m=canvasModule;const w=32,h=16;const field=m.createField(w,h);
      m.stamp(field,w,h,{tool:'land',x:10,y:8,radius:5,strength:1,hardness:1});
      field[0]=1;field[field.length-1]=0.25;
      const text=m.serializeDraft(field,w,h,{strokes:3,tools:['land','bogus'],starterSeed:12});
      const draft=m.deserializeDraft(text);
      let maxError=0;for(let i=0;i<field.length;i++)maxError=Math.max(maxError,Math.abs(draft.field[i]-field[i]));
      const rejected=[m.deserializeDraft('nope'),m.deserializeDraft('{"version":1,"width":4,"height":4,"field":"AAAA"}'),
        m.deserializeDraft(JSON.stringify({version:99,width:w,height:h,field:''}))];
      const url=m.heightfieldDataUrl(field,w,h,fakeCanvas);
      const bytes=[...Buffer.from(url.split(',')[1],'base64')];
      const pixels=m.fieldFromPixels(new Uint8ClampedArray([255,255,255,255,0,0,0,255]),2,1);
      process.stdout.write(JSON.stringify({width:draft.width,height:draft.height,strokes:draft.strokes,
        tools:draft.tools,seed:draft.starterSeed,maxError,rejected,url:url.slice(0,22),bytes,
        pixels:[...pixels],key:m.DRAFT_KEY}));
    """)
    assert (result["width"], result["height"], result["strokes"]) == (32, 16, 3)
    assert result["tools"] == ["land"], "unknown tools are dropped on the way back in"
    assert result["seed"] == 12
    assert result["maxError"] < 1 / 254
    assert result["rejected"] == [None, None, None]
    assert result["url"] == "data:image/png;base64,"
    # First pixel is height 1.0 in every channel, opaque; the last is 0.25.
    assert result["bytes"] == [255, 255, 255, 255, 64]
    assert result["pixels"] == [1, 0]
    assert result["key"] == "cartovox.worldCanvasDraft"


def test_the_controller_paints_undoes_persists_and_hands_a_heightfield_to_the_workshop():
    result = _run("""
      const m=canvasModule;const applied=[];
      const controller=m.create({...base,onApply:result=>applied.push(result)});
      const opened=controller.open();flush();
      const stage=nodes['world-canvas-stage'];
      const hiddenAfterOpen=nodes['world-canvas'].classList.contains('hidden');
      const emptyApply={disabled:nodes['world-canvas-apply'].disabled,
        text:nodes['world-canvas-apply'].textContent};
      controller.setTool('land');controller.setRadius(60);
      stage.listeners.pointerdown({button:0,clientX:200,clientY:200,preventDefault(){}});
      stage.listeners.pointermove({clientX:420,clientY:210});
      stage.listeners.pointerup({});flush();
      const afterStroke={strokes:controller.state.strokes,tools:[...controller.state.tools],
        land:m.fieldSummary(controller.state.field).land_share,
        undo:nodes['world-canvas-undo'].disabled,redo:nodes['world-canvas-redo'].disabled,
        status:nodes['world-canvas-status'].textContent,
        apply:nodes['world-canvas-apply'].textContent,
        hint:nodes['world-canvas-hint'].textContent};
      // A stroke that changes nothing is not an undo step.
      controller.setTool('water');
      stage.listeners.pointerdown({button:0,clientX:700,clientY:60,preventDefault(){}});
      stage.listeners.pointerup({});flush();
      const idleHistory=controller.state.history.length;
      controller.undo();flush();
      const afterUndo=m.fieldSummary(controller.state.field).land_share;
      controller.redo();flush();
      const afterRedo=m.fieldSummary(controller.state.field).land_share;
      // Pan does not paint.
      controller.setTool('pan');
      stage.listeners.pointerdown({button:0,clientX:100,clientY:100,preventDefault(){}});
      stage.listeners.pointermove({clientX:150,clientY:120});stage.listeners.pointerup({});flush();
      const panned={x:controller.state.view.x,strokes:controller.state.strokes};
      // Keyboard: tool keys, bracket sizing, and Escape closes.
      document.listeners.keydown({key:'3',target:{tagName:'DIV'},preventDefault(){}});
      document.listeners.keydown({key:']',target:{tagName:'DIV'},preventDefault(){}});
      const keyed={tool:controller.state.tool,radius:controller.state.radius};
      document.listeners.keydown({key:'1',target:{tagName:'INPUT'},preventDefault(){}});
      const typingIgnored=controller.state.tool;
      runTimers();
      const persisted=JSON.parse(stored.get(m.DRAFT_KEY));
      // A second controller restores the draft from storage.
      const again=m.create({...base,onApply:()=>{}});again.open();flush();
      const restored={strokes:again.state.strokes,land:m.fieldSummary(again.state.field).land_share};
      again.dispose();
      const seed=controller.scatterContinents(77);flush();
      const scattered={seed,input:nodes['world-canvas-seed'].value,
        land:m.fieldSummary(controller.state.field).land_share,history:controller.state.history.length};
      controller.undo();flush();
      const appliedOk=controller.apply();flush();
      const cleared=controller.clearDraft();
      process.stdout.write(JSON.stringify({opened,hiddenAfterOpen,emptyApply,afterStroke,idleHistory,
        afterUndo,afterRedo,panned,keyed,typingIgnored,
        persisted:{width:persisted.width,height:persisted.height,strokes:persisted.strokes,tools:persisted.tools},
        restored,scattered,appliedOk,applied:applied.map(r=>({name:r.name,width:r.width,height:r.height,
          strokes:r.strokes,tools:r.tools,seed:r.starter_seed,land:r.land_share,url:r.data_url.slice(0,22)})),
        closed:nodes['world-canvas'].classList.contains('hidden'),cleared,
        draftGone:!stored.has(m.DRAFT_KEY),fieldGone:controller.state.field===null}));
    """)
    assert result["opened"] is True and result["hiddenAfterOpen"] is False
    assert result["emptyApply"]["disabled"] is True
    assert result["emptyApply"]["text"] == "Raise some land first"
    stroke = result["afterStroke"]
    assert stroke["strokes"] == 1 and stroke["tools"] == ["land"]
    assert 0.02 < stroke["land"] < 0.3
    assert stroke["undo"] is False and stroke["redo"] is True
    assert stroke["status"].startswith(f"{stroke['land'] * 100:.1f}% of the picture is land · 1 stroke")
    assert stroke["apply"].startswith("Use this drawing (")
    # A brush says only its keys; the tool's own tooltip names it.
    assert stroke["hint"] == "[ ] brush size"
    assert result["idleHistory"] == 1, "a stroke that changed nothing costs no undo step"
    assert result["afterUndo"] == 0
    assert result["afterRedo"] == pytest.approx(stroke["land"])
    assert result["panned"]["x"] != 0 and result["panned"]["strokes"] == 1
    assert result["keyed"] == {"tool": "raise", "radius": 75}
    assert result["typingIgnored"] == "raise", "tool keys must not fire while typing a seed"
    assert result["persisted"] == {
        "width": 1024, "height": 512, "strokes": 1, "tools": ["land"]}
    assert result["restored"]["strokes"] == 1
    assert result["restored"]["land"] == pytest.approx(stroke["land"], abs=0.002)
    assert result["scattered"]["seed"] == 77 and result["scattered"]["input"] == "77"
    assert result["scattered"]["land"] == pytest.approx(0.3, abs=0.01)
    assert result["appliedOk"] is True and result["closed"] is True
    (applied,) = result["applied"]
    assert applied["name"] == "drawn-world.png"
    assert (applied["width"], applied["height"]) == (1024, 512)
    assert applied["strokes"] == 1 and applied["tools"] == ["land"]
    assert applied["seed"] is None, "an undone starter shape leaves no seed claim"
    assert applied["land"] == pytest.approx(stroke["land"])
    assert applied["url"] == "data:image/png;base64,"
    assert result["cleared"] is True and result["draftGone"] is True
    assert result["fieldGone"] is True


def test_the_workshop_reads_a_drawing_as_a_heightfield_at_sea_level_half():
    result = _run("""
      const calls=[];const opens=[];
      const state={terrainImportUpload:null,settingsValues:{terrain_sea_level_fraction:0.42}};
      const readiness=node('readiness');
      node('import-workshop').querySelector=selector=>({'.import-uncommitted':readiness}[selector]||null);
      let overrides=0;
      const controller=workshopModule.create({document,state,
        openCanvas:()=>{opens.push('open');return true;},
        updateOverrideCount:()=>overrides++,
        setTimeout:base.setTimeout,clearTimeout:base.clearTimeout,
        escapeHtml:value=>String(value),
        fetch:async(url,options)=>{calls.push({url,body:JSON.parse(options.body)});
          return {ok:true,json:async()=>({using_kind:'heightfield',preview_data_url:'data:preview',
            detected:{kind:'heightfield',confidence:.9,reason:'grey'},
            after:{land_share:.31,landmasses:2},applied:[]})};}});
      controller.init();
      nodes['btn-draw-world'].listeners.click({});
      const refused=controller.applyDrawing({data_url:'data:image/png;base64,AAAA',land_share:0});
      const applied=controller.applyDrawing({name:'drawn-world.png',data_url:'data:image/png;base64,AAAA',
        width:1024,height:512,land_share:.31,strokes:4,tools:['land','raise'],starter_seed:77,
        exact_coasts:[{points:[[-90,45],[0,45],[0,0]],overwrite:true},{points:[[1,1],['x',2]]}]});
      await new Promise(resolve=>setTimeout(resolve,0));
      const html=nodes['import-workshop'].innerHTML;
      nodes['import-workshop'].listeners.click({target:{closest:selector=>
        selector==='[data-import-draw]'?{}:null}});
      process.stdout.write(JSON.stringify({refused,applied,opens,calls,overrides,
        upload:state.terrainImportUpload,
        status:nodes['terrain-heightfield-status'].textContent,
        clearHidden:nodes['btn-clear-heightfield'].classList.contains('hidden'),
        html:{drawn:html.includes('Drawn on the blank canvas'),seed:html.includes('starter seed 77'),
          back:html.includes('Back to the canvas'),edit:html.includes('Edit the drawing'),
          trace:html.includes('Trace the coastline yourself'),caption:html.includes('Your drawing')}}));
    """)
    assert result["refused"] is False and result["applied"] is True
    assert result["opens"] == ["open", "open"], \
        "the sidebar button and the panel's edit link both reopen the canvas"
    (call,) = result["calls"]
    assert call["url"] == "/api/import-workshop/inspect"
    assert call["body"]["kind"] == "heightfield"
    assert call["body"]["sea_level"] == 0.5, \
        "a drawing's sea level is its own, not the preset's fraction"
    assert call["body"]["operations"] == []
    upload = result["upload"]
    assert upload["name"] == "drawn-world.png"
    assert upload["drawn"] == {
        "width": 1024, "height": 512, "strokes": 4, "tools": ["land", "raise"],
        "starter_seed": 77, "land_share": 0.31, "rivers": [], "labels": [],
        "realms": [], "cities": [], "roads": [], "sea_lanes": [], "cover": None,
        "exact_coasts": [{"points": [[-90, 45], [0, 45], [0, 0]], "overwrite": True}]}
    assert upload["interpretation"]["kind"] == "heightfield"
    assert upload["interpretation"]["sea_level"] == 0.5
    assert upload["interpretation"]["confirmed"] is False
    assert result["clearHidden"] is False
    assert result["overrides"] >= 1
    assert result["html"] == {"drawn": True, "seed": True, "back": True,
                              "edit": True, "trace": False, "caption": True}


def test_the_canvas_loads_before_the_workshop_and_the_surface_exists():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert index.index('src="import-viewer.js"') < index.index('src="world-canvas.js"')
    assert index.index('src="world-canvas.js"') < index.index('src="import-workshop.js"')
    for identifier in ("btn-draw-world", "world-canvas", "world-canvas-stage",
                       "world-canvas-canvas", "world-canvas-tool-land",
                       "world-canvas-tool-water", "world-canvas-tool-raise",
                       "world-canvas-tool-lower", "world-canvas-tool-smooth",
                       "world-canvas-tool-flatten", "world-canvas-tool-pan",
                       "world-canvas-radius", "world-canvas-strength",
                       "world-canvas-hardness", "world-canvas-undo",
                       "world-canvas-redo", "world-canvas-clear",
                       "world-canvas-seed", "world-canvas-starter",
                       "world-canvas-grid", "world-canvas-apply",
                       "world-canvas-download", "world-canvas-open",
                       "world-canvas-file", "world-canvas-tool-river",
                       "world-canvas-tool-label", "world-canvas-label-editor",
                       "world-canvas-label-text", "world-canvas-label-kind",
                       "world-canvas-label-save", "world-canvas-label-delete",
                       "world-canvas-label-cancel"):
        assert f'id="{identifier}"' in index, identifier
    result = run_app_section('create-drawing', """
      const calls=[];let canvas,workshop;global.localStorage={};
      window.AtlasWorldCanvas={create:options=>{canvas=options;return {open:()=>calls.push(['open'])};}};
      window.AtlasImportWorkshop={create:options=>{workshop=options;return {applyDrawing:result=>calls.push(['apply',result])};}};
      services.worldCanvasDomain=section.composeWorldCanvasDomain();
      services.importWorkshopDomain=section.composeImportWorkshopDomain();
      workshop.openCanvas();canvas.onApply({id:'drawing'});return calls;
    """)
    assert result == [['open'], ['apply', {'id': 'drawing'}]]
    # The complete Create-reset probe covers clearing the saved canvas draft.



def test_a_drawn_river_carves_a_descending_valley_and_leaves_the_sea_alone():
    result = _run("""
      const m=canvasModule;const w=160,h=64;const field=m.createField(w,h,m.LAND_LEVEL);
      for(let y=0;y<h;y++)for(let x=40;x<90;x++)field[y*w+x]=0.8;      // a plateau
      for(let y=0;y<h;y++)for(let x=130;x<w;x++)field[y*w+x]=m.OCEAN_LEVEL; // the sea
      const before=Float32Array.from(field);
      const rect=m.carveRiver(field,w,h,[[45,32],[100,32],[150,32]]);
      const bed=[];for(let x=45;x<=150;x++)bed.push(field[32*w+x]);
      let climbs=0;for(let i=1;i<bed.length&&bed[i]>m.SEA_LEVEL;i++)if(bed[i]>bed[i-1]+1e-6)climbs++;
      const plateau=field[32*w+60], lowland=field[32*w+110], sea=field[32*w+140];
      const bank=field[33*w+60], farBank=field[36*w+60];
      const seaChanged=[...Array(20).keys()].some(i=>field[32*w+131+i]!==before[32*w+131+i]);
      const none=m.carveRiver(field,w,h,[[5,5]]);
      process.stdout.write(JSON.stringify({rect,climbs,plateau,lowland,sea,bank,farBank,seaChanged,none,
        land:m.LAND_LEVEL,ocean:m.OCEAN_LEVEL,sea_level:m.SEA_LEVEL}));
    """)
    assert result["rect"]["changed"] is True
    assert result["climbs"] == 0, "the bed never rises between source and sea"
    assert result["plateau"] < 0.8 and result["lowland"] < result["land"]
    assert result["plateau"] > result["lowland"] > result["sea_level"]
    assert result["sea"] == pytest.approx(result["ocean"], abs=1e-6)
    assert result["seaChanged"] is False
    assert result["bank"] < 0.8 and result["farBank"] == pytest.approx(0.8, abs=1e-6), \
        "the valley is a few pixels wide, not a trench across the map"
    assert result["none"] is None


def test_rivers_and_labels_are_drawn_edited_undone_persisted_and_exported():
    result = _run("""
      const m=canvasModule;const applied=[];
      const controller=m.create({...base,onApply:result=>applied.push(result)});
      controller.open();flush();controller.scatterContinents(4471);flush();
      const stage=nodes['world-canvas-stage'];
      // Ground to carve: a land stroke along the river's path.
      controller.setTool('land');controller.setRadius(60);
      stage.listeners.pointerdown({button:0,clientX:200,clientY:120,preventDefault(){}});
      stage.listeners.pointermove({clientX:330,clientY:200});stage.listeners.pointerup({});flush();
      const sumBefore=controller.shownField().reduce((a,b)=>a+b,0);
      // A river: click, drag freehand, Enter finishes and carves.
      controller.setTool('river');
      stage.listeners.pointerdown({button:0,clientX:200,clientY:120,preventDefault(){}});
      stage.listeners.pointermove({clientX:260,clientY:150});
      stage.listeners.pointermove({clientX:330,clientY:200});
      stage.listeners.pointerup({});
      const drawing={active:controller.state.activeRiver?.points.length,rivers:controller.state.rivers.length};
      document.listeners.keydown({key:'Enter',target:{tagName:'DIV'},preventDefault(){}});flush();
      const sumAfter=controller.shownField().reduce((a,b)=>a+b,0);
      const afterRiver={rivers:controller.state.rivers.length,points:controller.state.rivers[0]?.points.length,
        carved:sumAfter<sumBefore,
        selected:controller.state.selected,status:nodes['world-canvas-status'].textContent,
        history:controller.state.history.length,tools:[...controller.state.tools]};
      // Two points only is refused; Escape cancels an unfinished one.
      stage.listeners.pointerdown({button:0,clientX:500,clientY:300,preventDefault(){}});
      stage.listeners.pointerup({});
      document.listeners.keydown({key:'Escape',target:{tagName:'DIV'},preventDefault(){}});
      const cancelled={active:controller.state.activeRiver,open:!nodes['world-canvas'].classList.contains('hidden')};
      // Click the river to select it, Delete removes the line.
      stage.listeners.pointerdown({button:0,clientX:260,clientY:150,preventDefault(){}});
      stage.listeners.pointerup({});
      const selectedRiver=controller.state.selected;
      document.listeners.keydown({key:'Delete',target:{tagName:'DIV'},preventDefault(){}});flush();
      const afterDelete=controller.state.rivers.length;
      controller.undo();flush();
      const afterUndo=controller.state.rivers.length;
      // Labels: click empty ground opens the editor; save adds; click again edits.
      controller.setTool('label');
      stage.listeners.pointerdown({button:0,clientX:400,clientY:100,preventDefault(){}});
      stage.listeners.pointerup({});
      const editorOpen=!nodes['world-canvas-label-editor'].classList.contains('hidden');
      nodes['world-canvas-label-text'].value='  Ashford ';nodes['world-canvas-label-kind'].value='region';
      nodes['world-canvas-label-editor'].listeners.submit({preventDefault(){}});flush();
      const afterLabel={labels:JSON.parse(JSON.stringify(controller.state.labels)),
        closed:nodes['world-canvas-label-editor'].classList.contains('hidden'),
        status:nodes['world-canvas-status'].textContent};
      // Drag the label east: it moves and costs one undo step.
      stage.listeners.pointerdown({button:0,clientX:400,clientY:100,preventDefault(){}});
      stage.listeners.pointermove({clientX:440,clientY:100});stage.listeners.pointerup({});flush();
      const moved={x:controller.state.labels[0].x,y:controller.state.labels[0].y,
        editorClosed:nodes['world-canvas-label-editor'].classList.contains('hidden')};
      // A plain click on it reopens the editor prefilled; empty text deletes.
      stage.listeners.pointerdown({button:0,clientX:440,clientY:100,preventDefault(){}});
      stage.listeners.pointerup({});
      const prefilled={text:nodes['world-canvas-label-text'].value,kind:nodes['world-canvas-label-kind'].value,
        deleteShown:!nodes['world-canvas-label-delete'].classList.contains('hidden')};
      nodes['world-canvas-label-text'].value='';
      nodes['world-canvas-label-editor'].listeners.submit({preventDefault(){}});flush();
      const afterEmpty=controller.state.labels.length;
      controller.undo();flush();
      const restored=controller.state.labels.length;
      // Draft round trip through storage carries both.
      runTimers();
      const again=m.create({...base,onApply:()=>{}});again.open();flush();
      const persisted={rivers:again.state.rivers.length,labels:again.state.labels.map(l=>l.text)};
      again.dispose();
      // Export: rivers as canvas and geo polylines, labels with lon/lat.
      controller.apply();flush();
      const out=applied[0];
      process.stdout.write(JSON.stringify({drawing,afterRiver,cancelled,selectedRiver,afterDelete,
        afterUndo,editorOpen,afterLabel,moved,prefilled,afterEmpty,restored,persisted,
        exported:{rivers:out.rivers.length,points:out.rivers[0].points.length,geo:out.rivers[0].geo[0],
          labels:out.labels,tools:out.tools,drawnLand:out.land_share}}));
    """)
    assert result["drawing"] == {"active": 3, "rivers": 0}
    river = result["afterRiver"]
    assert river["rivers"] == 1 and river["points"] == 3
    assert river["selected"] == {"kind": "river", "index": 0}
    assert "1 river" in river["status"] and river["history"] == 3
    assert river["carved"] is True, "finishing a river lowers the ground beneath it"
    assert "river" in river["tools"]
    assert result["cancelled"] == {"active": None, "open": True}, \
        "Escape cancels the unfinished river, not the whole canvas"
    assert result["selectedRiver"] == {"kind": "river", "index": 0}
    assert result["afterDelete"] == 0 and result["afterUndo"] == 1
    assert result["editorOpen"] is True
    assert result["afterLabel"]["labels"] == [
        {"text": "Ashford", "kind": "region", "x": 512, "y": 128}]
    assert result["afterLabel"]["closed"] is True
    assert "1 label" in result["afterLabel"]["status"]
    assert result["moved"] == {"x": 563.2, "y": 128, "editorClosed": True}
    assert result["prefilled"] == {"text": "Ashford", "kind": "region", "deleteShown": True}
    assert result["afterEmpty"] == 0 and result["restored"] == 1
    assert result["persisted"] == {"rivers": 1, "labels": ["Ashford"]}
    exported = result["exported"]
    assert exported["rivers"] == 1 and exported["points"] == 3
    assert exported["geo"] == [-90, 36]
    assert exported["labels"] == [{"text": "Ashford", "kind": "region", "x": 563.2,
                                   "y": 128, "lon": 18, "lat": 45}]
    assert set(exported["tools"]) >= {"river", "label"}
    assert 0 < exported["drawnLand"] < 1


def test_realms_cities_roads_and_cover_are_drawn_named_persisted_and_exported():
    result = _run("""
      const m=canvasModule;const applied=[];
      const controller=m.create({...base,onApply:result=>applied.push(result)});
      controller.open();flush();
      const stage=nodes['world-canvas-stage'];
      // Ground: a broad land stroke across the middle.
      controller.setTool('land');controller.setRadius(120);
      stage.listeners.pointerdown({button:0,clientX:200,clientY:200,preventDefault(){}});
      stage.listeners.pointermove({clientX:600,clientY:200});stage.listeners.pointerup({});flush();
      // A realm border: three clicks, Enter closes it and opens the naming form.
      controller.setTool('realm');
      const groupAfterTool=controller.state.group;
      for(const [x,y] of [[250,120],[550,120],[550,280],[250,280]]){
        stage.listeners.pointerdown({button:0,clientX:x,clientY:y,preventDefault(){}});stage.listeners.pointerup({});}
      const drawing=controller.state.activeRealm?.points.length;
      document.listeners.keydown({key:'Enter',target:{tagName:'DIV'},preventDefault(){}});flush();
      const editor=nodes['world-canvas-label-editor'];
      const realmForm={open:!editor.classList.contains('hidden'),eyebrow:nodes['world-canvas-label-eyebrow'].textContent,
        text:nodes['world-canvas-label-text'].value,colourShown:!nodes['world-canvas-label-colour'].classList.contains('hidden'),
        kindHidden:nodes['world-canvas-label-kind'].classList.contains('hidden')};
      nodes['world-canvas-label-text'].value=' Kingdom of Vael ';nodes['world-canvas-label-colour'].value='#123456';
      editor.listeners.submit({preventDefault(){}});flush();
      const realm=JSON.parse(JSON.stringify(controller.state.realms[0]));
      // A capital inside the border: the form pre-selects the realm that contains it.
      controller.setTool('city');
      stage.listeners.pointerdown({button:0,clientX:400,clientY:200,preventDefault(){}});stage.listeners.pointerup({});flush();
      const cityForm={eyebrow:nodes['world-canvas-label-eyebrow'].textContent,realm:nodes['world-canvas-city-realm'].value,
        kindShown:!nodes['world-canvas-city-kind'].classList.contains('hidden')};
      nodes['world-canvas-label-text'].value='Aurum';nodes['world-canvas-city-kind'].value='capital';
      editor.listeners.submit({preventDefault(){}});flush();
      // A town outside it belongs to no realm unless the author says so.
      stage.listeners.pointerdown({button:0,clientX:120,clientY:200,preventDefault(){}});stage.listeners.pointerup({});flush();
      const outsideRealm=nodes['world-canvas-city-realm'].value;
      nodes['world-canvas-label-text'].value='Brack';nodes['world-canvas-city-kind'].value='town';
      editor.listeners.submit({preventDefault(){}});flush();
      const cities=JSON.parse(JSON.stringify(controller.state.cities));
      // Renaming the realm follows through to its cities.
      controller.setTool('realm');
      stage.listeners.pointerdown({button:0,clientX:550,clientY:200,preventDefault(){}});stage.listeners.pointerup({});flush();
      const reopened={open:!editor.classList.contains('hidden'),text:nodes['world-canvas-label-text'].value};
      nodes['world-canvas-label-text'].value='Vael';editor.listeners.submit({preventDefault(){}});flush();
      const renamed=controller.state.cities.map(c=>c.realm);
      // Forest over the land; the sea takes no cover.
      controller.setTool('forest');controller.setRadius(40);flush();
      const brushShown=nodes['world-canvas-brush'].classList.contains('is-active');
      stage.listeners.pointerdown({button:0,clientX:300,clientY:200,preventDefault(){}});
      stage.listeners.pointermove({clientX:500,clientY:200});stage.listeners.pointerup({});flush();
      stage.listeners.pointerdown({button:0,clientX:400,clientY:30,preventDefault(){}});stage.listeners.pointerup({});flush();
      const cover=m.coverSummary(controller.state.cover,controller.state.field);
      // A road, finished by Enter, from beside Aurum: its end is put on the
      // city, and the form asks for its name and rank.
      controller.setTool('road');
      for(const [x,y] of [[404,203],[450,240],[500,200]]){
        stage.listeners.pointerdown({button:0,clientX:x,clientY:y,preventDefault(){}});stage.listeners.pointerup({});}
      document.listeners.keydown({key:'Enter',target:{tagName:'DIV'},preventDefault(){}});flush();
      const roads=controller.state.roads.length;
      const roadForm={open:!editor.classList.contains('hidden'),eyebrow:nodes['world-canvas-label-eyebrow'].textContent,
        rankShown:!nodes['world-canvas-road-class'].classList.contains('hidden'),
        rank:nodes['world-canvas-road-class'].value,
        cityKindHidden:nodes['world-canvas-city-kind'].classList.contains('hidden')};
      nodes['world-canvas-label-text'].value=' The Salt Road ';nodes['world-canvas-road-class'].value='trunk';
      editor.listeners.submit({preventDefault(){}});flush();
      const named=JSON.parse(JSON.stringify(controller.state.roads[0]));
      const aurum=controller.state.cities.find(c=>c.name==='Aurum');
      const onAurum=named.points[0][0]===aurum.x&&named.points[0][1]===aurum.y;
      // Undo takes back the name, then the road; the draft round trip keeps everything else.
      controller.undo();flush();
      const unnamed=controller.state.roads[0]&&!controller.state.roads[0].name;
      controller.undo();flush();
      const undone=controller.state.roads.length;
      // A sea lane: the same tool, ranked Sea lane, exported apart from the roads.
      for(const [x,y] of [[200,60],[300,40],[420,60]]){
        stage.listeners.pointerdown({button:0,clientX:x,clientY:y,preventDefault(){}});stage.listeners.pointerup({});}
      document.listeners.keydown({key:'Enter',target:{tagName:'DIV'},preventDefault(){}});flush();
      nodes['world-canvas-label-text'].value='Grey Passage';nodes['world-canvas-road-class'].value='sea_lane';
      editor.listeners.submit({preventDefault(){}});flush();
      runTimers();
      const again=m.create({...base,onApply:()=>{}});again.open();flush();
      const persisted={realms:again.state.realms.map(r=>[r.name,r.colour,r.points.length]),
        cities:again.state.cities.map(c=>[c.name,c.kind,c.realm]),
        cover:m.coverSummary(again.state.cover,again.state.field).counts};
      again.dispose();
      // The rail: a group fronts the tool last used there.
      controller.setGroup('territory');const backToTerritory=controller.state.tool;
      controller.setGroup('cover');const backToCover=controller.state.tool;
      controller.setGroup('world');flush();const worldKeepsTool=controller.state.tool;
      const railActive=nodes['world-canvas-rail-world'].classList.contains('is-active');
      const stripActive=nodes['world-canvas-strip-world'].classList.contains('is-active');
      controller.apply();flush();
      const out=applied[0];
      process.stdout.write(JSON.stringify({groupAfterTool,drawing,realmForm,realm,cityForm,outsideRealm,cities,
        reopened,renamed,brushShown,cover,roads,roadForm,named,onAurum,unnamed,undone,persisted,
        backToTerritory,backToCover,worldKeepsTool,
        railActive,stripActive,
        exported:{realms:out.realms.map(r=>[r.name,r.colour,r.points.length,r.geo.length]),
          cities:out.cities.map(c=>[c.name,c.kind,c.realm,Math.round(c.lon),Math.round(c.lat)]),
          roads:out.roads.length,lanes:out.sea_lanes.map(r=>[r.name,r.road_class||null,r.geo.length]),
          cover:out.cover&&{classes:out.cover.classes,summary:out.cover.summary,
            url:String(out.cover.data_url).slice(0,14)},tools:out.tools}}));
    """)
    assert result["groupAfterTool"] == "territory"
    assert result["drawing"] == 4
    assert result["realmForm"] == {"open": True, "eyebrow": "Realm", "text": "Realm 1",
                                   "colourShown": True, "kindHidden": True}
    assert result["realm"]["name"] == "Kingdom of Vael"
    assert result["realm"]["colour"] == "#123456"
    assert len(result["realm"]["points"]) == 4
    assert result["cityForm"] == {"eyebrow": "City", "realm": "Kingdom of Vael", "kindShown": True}
    assert result["outsideRealm"] == ""
    assert [(c["name"], c["kind"], c["realm"]) for c in result["cities"]] == [
        ("Aurum", "capital", "Kingdom of Vael"), ("Brack", "town", "")]
    assert result["reopened"] == {"open": True, "text": "Kingdom of Vael"}
    assert result["renamed"] == ["Vael", ""]
    assert result["brushShown"] is True
    assert result["cover"]["counts"] == {"forest": result["cover"]["counts"]["forest"]}
    assert result["cover"]["counts"]["forest"] > 0
    assert 0 < result["cover"]["painted_share"] < 0.2, "cover stays on land and off the sea"
    assert result["roads"] == 1 and result["undone"] == 0
    assert result["roadForm"] == {"open": True, "eyebrow": "Road", "rankShown": True,
                                  "rank": "spur", "cityKindHidden": True}
    assert (result["named"]["name"], result["named"]["road_class"]) == ("The Salt Road", "trunk")
    assert result["onAurum"] is True, "an end drawn on a city is put on the city"
    assert result["unnamed"] is True
    assert result["persisted"]["realms"] == [["Vael", "#123456", 4]]
    assert result["persisted"]["cities"] == [["Aurum", "capital", "Vael"], ["Brack", "town", ""]]
    assert result["persisted"]["cover"] == result["cover"]["counts"]
    assert result["backToTerritory"] == "road"
    assert result["backToCover"] == "forest"
    assert result["worldKeepsTool"] == "forest"
    assert result["railActive"] is True and result["stripActive"] is True
    exported = result["exported"]
    assert exported["realms"] == [["Vael", "#123456", 4, 4]]
    assert exported["cities"][0][:3] == ["Aurum", "capital", "Vael"]
    assert exported["cities"][0][3:] == [0, 0], "the capital at the stage centre is at 0°, 0°"
    assert exported["roads"] == 0
    assert exported["lanes"] == [["Grey Passage", None, 3]]
    assert exported["cover"]["classes"] == ["forest", "grassland", "desert", "wetland", "tundra", "ice"]
    assert exported["cover"]["summary"]["counts"] == result["cover"]["counts"]
    assert exported["cover"]["url"] == "data:image/png"
    assert set(exported["tools"]) >= {"realm", "city", "forest", "road"}


def test_pan_pauses_an_outline_or_river_and_a_freehand_outline_closes_where_it_began():
    # Choosing Pan used to finish whatever was being drawn, so moving the
    # map to reach a hidden stretch of coast closed the outline early. Pan
    # now pauses it; the tool continues it. A freehand outline that comes
    # back to its first point closes on release.
    result = _run("""
      const m=canvasModule;
      const controller=m.create({...base,onApply:()=>{}});
      controller.open();flush();
      const stage=nodes['world-canvas-stage'];
      const down=(x,y)=>stage.listeners.pointerdown({button:0,clientX:x,clientY:y,preventDefault(){}});
      const move=(x,y)=>stage.listeners.pointermove({clientX:x,clientY:y});
      const up=()=>stage.listeners.pointerup({});
      controller.setTool('outline');
      down(100,100);up();down(200,100);up();down(200,200);up();
      const before=controller.state.activeOutline.points.length;
      controller.setTool('pan');flush();
      const paused={active:controller.state.activeOutline?.points.length,outlines:controller.state.outlines.length,
        hint:nodes['world-canvas-hint'].textContent};
      const viewBefore={...controller.state.view};
      down(400,300);move(440,320);up();
      const panned=[controller.state.view.x-viewBefore.x,controller.state.view.y-viewBefore.y];
      controller.setTool('outline');
      down(100,200);up();
      const continued=controller.state.activeOutline?.points.length;
      document.listeners.keydown({key:'Enter',target:{tagName:'DIV'},preventDefault(){}});flush();
      const finished={outlines:controller.state.outlines.length,points:controller.state.outlines[0]?.points.length};
      // Another drawing tool still finishes an outline in progress.
      down(500,100);up();down(560,100);up();down(560,160);up();
      controller.setTool('land');
      const viaLand={outlines:controller.state.outlines.length,active:controller.state.activeOutline};
      // Freehand back to the start closes on release; a wiggle does not.
      controller.setTool('outline');
      down(300,300);move(360,300);move(400,340);move(360,390);move(300,350);move(303,302);up();
      const freehand={outlines:controller.state.outlines.length,active:controller.state.activeOutline};
      down(600,300);move(604,300);move(606,303);move(601,301);up();
      const wiggle={outlines:controller.state.outlines.length,active:controller.state.activeOutline?.points.length};
      document.listeners.keydown({key:'Escape',target:{tagName:'DIV'},preventDefault(){}});
      // Rivers pause the same way.
      controller.setTool('river');
      down(100,300);up();down(150,320);up();
      controller.setTool('pan');
      const riverPaused=controller.state.activeRiver?.points.length;
      controller.setTool('river');
      down(200,340);up();
      const riverContinued=controller.state.activeRiver?.points.length;
      process.stdout.write(JSON.stringify({before,paused,panned,continued,finished,viaLand,freehand,wiggle,
        riverPaused,riverContinued}));
    """)
    assert result["before"] == 3
    assert result["paused"]["active"] == 3 and result["paused"]["outlines"] == 0
    assert result["paused"]["hint"] == "Outline paused · Esc discards"
    assert result["panned"] == [40, 20]
    assert result["continued"] == 4
    assert result["finished"] == {"outlines": 1, "points": 4}
    assert result["viaLand"] == {"outlines": 2, "active": None}
    assert result["freehand"]["outlines"] == 3 and result["freehand"]["active"] is None
    assert result["wiggle"] == {"outlines": 3, "active": 4}
    assert result["riverPaused"] == 2 and result["riverContinued"] == 3


def test_ranges_and_rivers_stay_movable_over_the_sculpted_ground():
    # A raised range is a vector with its own layer, drawn over the ground
    # rather than baked into it; a river carves the picture, not the
    # ground. So both can be picked up, moved, reshaped and deleted, and
    # the ground beneath their old place is still there.
    result = _run("""
      const m=canvasModule;
      const controller=m.create({...base,onApply:()=>{}});
      controller.open();flush();
      const s=controller.state;const stage=nodes['world-canvas-stage'];
      const down=(x,y,extra={})=>stage.listeners.pointerdown({button:0,clientX:x,clientY:y,preventDefault(){},...extra});
      const move=(x,y)=>stage.listeners.pointermove({clientX:x,clientY:y});
      const up=()=>stage.listeners.pointerup({});
      const key=(k,extra={})=>document.listeners.keydown({key:k,target:{tagName:'DIV'},preventDefault(){},...extra});
      const toScreen=(x,y)=>m.canvasToScreen(s.view,x,y);
      const at=(x,y)=>{const i=Math.floor(y)*s.width+Math.floor(x);return [s.field[i],controller.shownField()[i]];};
      // Flat lowland to build on. The base coat asks for a brush far wider
      // than the canvas allows and takes whatever ceiling it is given, so the
      // fixture does not depend on where that ceiling sits; two rows of dabs
      // then leave every probe below on saturated lowland rather than on the
      // partly-raised ground between two dabs.
      controller.setTool('land');controller.setRadius(10000);
      for(let y=150;y<=200;y+=50){
        for(let x=100;x<=700;x+=100){const [sx,sy]=toScreen(x,y);down(sx,sy);up();}
      }
      flush();
      const groundBefore=at(300,200);
      // A range from (200,200) to (400,200), breadth 30, full strength.
      controller.setRadius(30);s.strength=1;
      controller.setTool('range');
      let [sx,sy]=toScreen(200,200);down(sx,sy);up();[sx,sy]=toScreen(400,200);down(sx,sy);up();
      key('Enter');flush();
      const finished=s.selected;
      // A finished range is left unselected (the next press on it draws a
      // branch); a click selects it for reshaping.
      [sx,sy]=toScreen(250,200);down(sx,sy);up();flush();
      const raised={ranges:s.ranges.length,selected:s.selected,finished,at:at(300,200),
        badge:nodes['world-canvas-range-count'].textContent,hint:nodes['world-canvas-hint'].textContent};
      // Drag the whole spine 200 cells south: the old place returns to lowland, the new rises.
      // Grab the spine away from its midpoint (a midpoint pulls a new point out).
      [sx,sy]=toScreen(250,200);down(sx,sy);move(sx+2,sy+2);const [tx,ty]=toScreen(250,400);move(tx,ty);up();flush();
      const moved={points:s.ranges[0].points.map(p=>[...p]),old:at(300,200),now:at(300,400)};
      // Lengthen it: Shift+click past its east end.
      const [ex,ey]=toScreen(520,400);down(ex,ey,{shiftKey:true});up();flush();
      const longer={points:s.ranges[0].points.length,end:s.ranges[0].points[s.ranges[0].points.length-1],at:at(470,400)};
      // Brush size reshapes the selected range once the slider rests.
      const narrow=at(300,430);
      controller.setRadius(60);runTimers();flush();
      const wider={halfWidth:s.ranges[0].halfWidth,at:at(300,430),narrow};
      // Delete it: the ground is as it was.
      key('Delete');flush();
      const deleted={ranges:s.ranges.length,at:at(300,400),layer:s.rangeLayer};
      controller.undo();flush();
      const undone={ranges:s.ranges.length,at:at(300,400)};
      // A river across the lowland carves the picture, not the ground.
      controller.setTool('river');
      [sx,sy]=toScreen(100,150);down(sx,sy);up();[sx,sy]=toScreen(600,150);down(sx,sy);up();key('Enter');flush();
      const river={rivers:s.rivers.length,at:at(350,150)};
      // Move the river 40 cells north: the old bed heals, the new one is carved.
      [sx,sy]=toScreen(250,150);down(sx,sy);move(sx+2,sy+2);const [rx,ry]=toScreen(250,110);move(rx,ry);up();flush();
      const riverMoved={points:s.rivers[0].points.map(p=>[...p]),old:at(350,150),now:at(350,110)};
      process.stdout.write(JSON.stringify({groundBefore,raised,moved,longer,wider,deleted,undone,river,riverMoved,
        land:m.LAND_LEVEL,sea:m.SEA_LEVEL}));
    """)
    land = result["land"]
    ground, shown = result["groundBefore"]
    assert ground > result["sea"] and shown == pytest.approx(ground)
    assert result["raised"]["finished"] is None
    assert result["raised"]["ranges"] == 1 and result["raised"]["selected"] == {"kind": "range", "index": 0}
    assert result["raised"]["at"][0] == pytest.approx(ground), "the ground is untouched"
    assert result["raised"]["at"][1] > ground + 0.1, "the picture shows the range"
    assert result["raised"]["badge"] == "1" and result["raised"]["hint"] == "2 points · Delete removes it"
    assert result["moved"]["points"] == [[200, 400], [400, 400]]
    assert result["moved"]["old"][1] == pytest.approx(ground), "the old place is lowland again"
    assert result["moved"]["now"][1] > ground + 0.1
    assert result["longer"]["points"] == 3 and result["longer"]["end"] == [520, 400]
    assert result["longer"]["at"][1] > ground + 0.1, "the new stretch is raised too"
    # A range is uplift over whatever ground is there (open ocean, 30 cells
    # off this spine): widening it reaches farther than the narrow one did.
    assert result["wider"]["halfWidth"] == 60
    assert result["wider"]["at"][1] > result["wider"]["narrow"][1] + 0.02
    assert result["deleted"]["ranges"] == 0 and result["deleted"]["layer"] is None
    assert result["deleted"]["at"][1] == pytest.approx(result["deleted"]["at"][0]), "the picture is the bare ground again"
    assert result["undone"]["ranges"] == 1 and result["undone"]["at"][1] > result["deleted"]["at"][0] + 0.1
    assert result["river"]["rivers"] == 1
    assert result["river"]["at"][0] == pytest.approx(ground) and result["river"]["at"][1] < ground - 0.005
    assert result["riverMoved"]["points"][0][1] == 110
    assert result["riverMoved"]["old"][1] == pytest.approx(ground), "the old bed heals"
    assert result["riverMoved"]["now"][1] < ground - 0.005


def test_ranges_run_out_to_sea_join_cleanly_and_bake_into_the_ground():
    """Tester round 2026-09-23: a range drawn into the ocean "extends any land
    in an ugly circle" that nothing could edit, and ranges that meet dip into
    "a local minimum". A range is uplift over the ground now: it tapers at a
    free end, never at a joined one, combines by the higher crest, and can be
    baked into the ground for the brushes."""
    result = _run("""
      const m=canvasModule;
      const w=512,h=256;
      // Open ocean: a range over it may raise islands along its crest, but
      // may not stamp land around its end.
      const ocean=m.createField(w,h,m.OCEAN_LEVEL);
      const layer=new Float32Array(w*h);
      m.raiseRange(layer,w,h,[[100,128],[300,128]],{halfWidth:30,strength:1,seed:3});
      const shown=i=>Math.min(1,ocean[i]+layer[i]);
      const at=(x,y)=>Math.floor(y)*w+Math.floor(x);
      const beyondEnd=shown(at(318,128));        // past the free east end
      const nearEnd=shown(at(296,128));          // on the tapering crest
      const midCrest=Math.max(...Array.from({length:40},(_,k)=>shown(at(180+k,128))));
      // A trunk and a branch that starts on it: the joined end keeps its
      // height, where a free end at the same place would fade out.
      const trunk=[[100,60],[400,60]];
      const joinedLayer=new Float32Array(w*h);
      m.raiseRange(joinedLayer,w,h,trunk,{halfWidth:25,strength:1,seed:5});
      const freeLayer=Float32Array.from(joinedLayer);
      m.raiseRange(joinedLayer,w,h,[[250,60],[250,200]],{halfWidth:25,strength:1,seed:7,joinStart:true});
      m.raiseRange(freeLayer,w,h,[[250,60],[250,200]],{halfWidth:25,strength:1,seed:7});
      const junctionJoined=joinedLayer[at(250,72)];
      const junctionFree=freeLayer[at(250,72)];
      const trunkOnly=new Float32Array(w*h);
      m.raiseRange(trunkOnly,w,h,trunk,{halfWidth:25,strength:1,seed:5});
      // Where two ranges overlap the layer is the higher crest, not the sum.
      let summed=0;
      const branchOnly=new Float32Array(w*h);
      m.raiseRange(branchOnly,w,h,[[250,60],[250,200]],{halfWidth:25,strength:1,seed:7,joinStart:true});
      for(let i=0;i<w*h;i+=1){
        if(Math.abs(joinedLayer[i]-Math.max(trunkOnly[i],branchOnly[i]))>1e-6) summed+=1;
      }
      const snap=m.rangeSnapPoint([{points:trunk}],[252,63],10);
      process.stdout.write(JSON.stringify({beyondEnd,nearEnd,midCrest,junctionJoined,junctionFree,
        trunkAt:trunkOnly[at(250,72)],summed,snap,sea:m.SEA_LEVEL,ocean:m.OCEAN_LEVEL}));
    """)
    assert result["beyondEnd"] == pytest.approx(result["ocean"]), "no disc of land past the end"
    assert result["nearEnd"] < result["midCrest"], "the free end tapers"
    assert result["midCrest"] > result["sea"], "the crest still breaks the surface as islands"
    assert result["junctionJoined"] >= result["trunkAt"] - 1e-6
    assert result["junctionJoined"] > result["junctionFree"], "a joined end does not taper"
    assert result["summed"] == 0
    assert result["snap"] == [252, 60]


def test_baking_ranges_folds_them_into_the_ground_the_brushes_edit():
    result = _run("""
      const m=canvasModule;
      const controller=m.create({...base,onApply:()=>{}});
      controller.open();flush();
      const s=controller.state;
      s.ranges=m.normaliseRanges([{points:[[200,200],[500,220]],halfWidth:30,strength:1,seed:4}],s.width,s.height);
      s.rangeLayer=m.buildRangeLayer(s.ranges,s.width,s.height);s.shown=null;
      const i=205*s.width+350;
      const before={field:s.field[i],shown:controller.shownField()[i]};
      controller.bakeRanges();flush();
      const after={field:s.field[i],shown:controller.shownField()[i],ranges:s.ranges.length,layer:s.rangeLayer};
      controller.undo();flush();
      const undone={ranges:s.ranges.length,field:s.field[i]};
      process.stdout.write(JSON.stringify({before,after,undone}));
    """)
    before, after, undone = result["before"], result["after"], result["undone"]
    assert before["shown"] > before["field"] + 0.1
    assert after["ranges"] == 0 and after["layer"] is None
    assert after["field"] == pytest.approx(before["shown"], abs=1e-6)
    assert after["shown"] == pytest.approx(before["shown"], abs=1e-6)
    assert undone["ranges"] == 1 and undone["field"] == pytest.approx(before["field"])


def test_relief_brushes_can_leave_one_side_of_the_coast_alone():
    """"Be able to raise and lower either JUST the land and JUST the water"."""
    result = _run("""
      const m=canvasModule;
      const w=128,h=64;
      const field=m.createField(w,h,m.OCEAN_LEVEL);
      for(let y=0;y<h;y+=1){for(let x=64;x<w;x+=1){field[y*w+x]=m.LAND_LEVEL;}}
      const before=Float32Array.from(field);
      m.stamp(field,w,h,{tool:'raise',x:64,y:32,radius:30,strength:1,hardness:1,affect:'land'});
      let seaChanged=0,landRaised=0;
      for(let i=0;i<w*h;i+=1){
        if(before[i]<m.SEA_LEVEL&&field[i]!==before[i]) seaChanged+=1;
        if(before[i]>=m.SEA_LEVEL&&field[i]>before[i]) landRaised+=1;
      }
      const lowered=Float32Array.from(before);
      for(let k=0;k<400;k+=1) m.stamp(lowered,w,h,{tool:'lower',x:80,y:32,radius:20,strength:1,hardness:1,keepCoast:true});
      let crossed=0;
      for(let i=0;i<w*h;i+=1){ if(before[i]>=m.SEA_LEVEL&&lowered[i]<m.SEA_LEVEL) crossed+=1; }
      const water=Float32Array.from(before);
      m.stamp(water,w,h,{tool:'raise',x:64,y:32,radius:30,strength:1,hardness:1,affect:'water'});
      let landChanged=0;
      for(let i=0;i<w*h;i+=1){ if(before[i]>=m.SEA_LEVEL&&water[i]!==before[i]) landChanged+=1; }
      // A rough edge frays the rim: the same dab reaches cells a clean one
      // leaves alone and misses cells it would have touched.
      const clean=m.createField(w,h,m.OCEAN_LEVEL);const rough=m.createField(w,h,m.OCEAN_LEVEL);
      m.stamp(clean,w,h,{tool:'land',x:64,y:32,radius:20,strength:1,hardness:0.9});
      m.stamp(rough,w,h,{tool:'land',x:64,y:32,radius:20,strength:1,hardness:0.9,rough:1,seed:9});
      let differs=0;
      for(let i=0;i<w*h;i+=1){ if((clean[i]>m.SEA_LEVEL)!==(rough[i]>m.SEA_LEVEL)) differs+=1; }
      process.stdout.write(JSON.stringify({seaChanged,landRaised,crossed,landChanged,differs}));
    """)
    assert result["seaChanged"] == 0 and result["landRaised"] > 100
    assert result["crossed"] == 0
    assert result["landChanged"] == 0
    assert result["differs"] > 20


def test_outline_fills_and_islets_blend_without_halos_or_coins():
    """"Removing land with the outline tool leaves marks behind, adding land
    leaves an extra line... islands placed on existing land don't blend"."""
    result = _run("""
      const m=canvasModule;
      const w=256,h=128;
      const field=m.createField(w,h,m.OCEAN_LEVEL);
      const square=[{points:[[80,40],[176,40],[176,88],[80,88]]}];
      m.fillOutlines(field,w,h,square,'land',3,4);
      const at=(x,y)=>field[Math.floor(y)*w+Math.floor(x)];
      const farOutside=at(60,64);              // 20 cells west of the line
      const inside=at(128,64);
      // Sea level is crossed on the drawn line itself.
      const westCoast=[76,78,80,82,84].map(x=>at(x,64)>m.SEA_LEVEL);
      // Cutting water returns land to the open ocean's own depth.
      const cut=m.createField(w,h,m.LAND_LEVEL);
      m.fillOutlines(cut,w,h,square,'water',3,4);
      const cutInside=cut[64*w+128];
      const cutFarOutside=cut[64*w+50];
      // Islets over high ground do nothing; over the sea they make land.
      const high=m.createField(w,h,0.75);
      const highBefore=Float32Array.from(high);
      m.sprinkleIslands(high,w,h,128,64,40,1,11);
      let highChanged=0;
      for(let i=0;i<w*h;i+=1){ if(high[i]!==highBefore[i]) highChanged+=1; }
      const sea=m.createField(w,h,m.OCEAN_LEVEL);
      m.sprinkleIslands(sea,w,h,128,64,40,1,11);
      let land=0;
      for(let i=0;i<w*h;i+=1){ if(sea[i]>m.SEA_LEVEL) land+=1; }
      process.stdout.write(JSON.stringify({farOutside,inside,westCoast,cutInside,cutFarOutside,
        highChanged,land,ocean:m.OCEAN_LEVEL,landLevel:m.LAND_LEVEL,sea:m.SEA_LEVEL}));
    """)
    assert result["farOutside"] == pytest.approx(result["ocean"]), "no shelf halo"
    assert result["inside"] > result["sea"]
    assert result["westCoast"][0] is False and result["westCoast"][-1] is True
    assert result["cutInside"] == pytest.approx(result["ocean"], abs=0.01)
    assert result["cutFarOutside"] == pytest.approx(result["landLevel"]), "no flattened ring"
    assert result["highChanged"] == 0
    assert result["land"] > 0


def test_cover_regions_are_outlined_reclassed_moved_and_kept_in_drafts():
    result = _run("""
      const m=canvasModule;
      const controller=m.create({...base,onApply:()=>{}});
      controller.open();flush();
      const s=controller.state;const stage=nodes['world-canvas-stage'];
      const down=(x,y,extra={})=>stage.listeners.pointerdown({button:0,clientX:x,clientY:y,preventDefault(){},...extra});
      const move=(x,y)=>stage.listeners.pointermove({clientX:x,clientY:y});
      const up=()=>stage.listeners.pointerup({});
      const key=(k,extra={})=>document.listeners.keydown({key:k,target:{tagName:'DIV'},preventDefault(){},...extra});
      const dbl=(x,y)=>stage.listeners.dblclick({clientX:x,clientY:y,preventDefault(){}});
      const toScreen=(x,y)=>m.canvasToScreen(s.view,x,y);
      const cls=(x,y)=>{const c=s.coverShown;if(!c)return null;const v=c[Math.floor(y)*s.width+Math.floor(x)];return v===m.COVER_NONE?null:m.COVER_TOOLS[v];};
      controller.setTool('land');controller.setRadius(150);
      for(const y of [150,250,350])for(let x=100;x<=700;x+=100){const [sx,sy]=toScreen(x,y);down(sx,sy);up();}
      flush();
      // Desert brush chosen, then a region: it takes desert. A square (200,100)-(400,300).
      controller.setTool('desert');controller.setTool('region');
      for(const [x,y] of [[200,100],[400,100],[400,300],[200,300]]){const [sx,sy]=toScreen(x,y);down(sx,sy);up();}
      key('Enter');flush();
      const made={regions:s.regions.length,cover:s.regions[0].cover,inside:cls(300,200),outside:cls(600,200),
        sea:cls(300,20),selected:s.selected,badge:nodes['world-canvas-region-count'].textContent,tool:s.tools.has('region')};
      // The picker reclasses the selected region.
      controller.setRegionCover('forest');flush();
      const reclassed={cover:s.regions[0].cover,inside:cls(300,200)};
      // A painted brush stroke elsewhere keeps its own class; the region wins where they overlap.
      controller.setTool('tundra');controller.setRadius(40);
      let [sx,sy]=toScreen(600,200);down(sx,sy);up();[sx,sy]=toScreen(380,200);down(sx,sy);up();flush();
      const layered={painted:cls(600,200),overlap:cls(380,200)};
      // Pull a midpoint out, then remove that point, then move the region east.
      controller.setTool('region');[sx,sy]=toScreen(300,200);down(sx,sy);up();
      const reselected=s.selected;
      [sx,sy]=toScreen(300,300);down(sx,sy);const [px,py]=toScreen(300,340);move(px,py);up();flush();
      const pulled={points:s.regions[0].points.length,inside:cls(300,320)};
      dbl(px,py);flush();
      const removed={points:s.regions[0].points.length,inside:cls(300,320)};
      [sx,sy]=toScreen(300,200);down(sx,sy);move(sx+3,sy);const [mx,my]=toScreen(500,200);move(mx,my);up();flush();
      const movedRegion={first:s.regions[0].points[0],old:cls(250,200),now:cls(550,200)};
      // The export carries the composed cover; the draft keeps the region and reopens it.
      const exported=controller.state.coverShown?m.coverSummary(controller.state.coverShown).counts:null;
      runTimers();
      const draft=JSON.parse(stored.get(m.DRAFT_KEY));
      const again=m.create({...base,onApply:()=>{}});again.open();flush();
      const reopened={version:draft.version,regions:again.state.regions.length,cover:again.state.regions[0]?.cover,
        inside:(()=>{const c=again.state.coverShown;const v=c[200*again.state.width+550];return m.COVER_TOOLS[v]||null;})()};
      // An old draft without ranges or regions still opens.
      const old=JSON.parse(stored.get(m.DRAFT_KEY));old.version=3;delete old.ranges;delete old.regions;
      const legacy=m.deserializeDraft(JSON.stringify(old));
      process.stdout.write(JSON.stringify({made,reclassed,layered,reselected,pulled,removed,movedRegion,exported,reopened,
        legacy:{ok:Boolean(legacy),ranges:legacy?.ranges,regions:legacy?.regions}}));
    """)
    assert result["made"]["regions"] == 1 and result["made"]["cover"] == "desert"
    assert result["made"]["inside"] == "desert" and result["made"]["outside"] is None and result["made"]["sea"] is None
    assert result["made"]["selected"] == {"kind": "region", "index": 0} and result["made"]["badge"] == "1"
    assert result["made"]["tool"] is True
    assert result["reclassed"] == {"cover": "forest", "inside": "forest"}
    assert result["layered"] == {"painted": "tundra", "overlap": "forest"}
    assert result["reselected"] == {"kind": "region", "index": 0}
    assert result["pulled"]["points"] == 5 and result["pulled"]["inside"] == "forest"
    assert result["removed"]["points"] == 4 and result["removed"]["inside"] is None
    assert result["movedRegion"]["first"] == [400, 100]
    assert result["movedRegion"]["old"] is None and result["movedRegion"]["now"] == "forest"
    assert result["exported"]["forest"] > 0 and result["exported"]["tundra"] > 0
    assert result["reopened"] == {"version": 4, "regions": 1, "cover": "forest", "inside": "forest"}
    assert result["legacy"] == {"ok": True, "ranges": [], "regions": []}


def test_clear_and_discard_buttons_ask_first_and_a_no_keeps_the_drawing():
    # Every button that throws work away asks through the app's dialog; a
    # refusal changes nothing, and without a dialog (headless) it just runs.
    result = _run("""
      const m=canvasModule;const asked=[];let answer=false;
      const controller=m.create({...base,onApply:()=>{},
        requestConfirmation:async options=>{asked.push(options.title);return answer;}});
      controller.open();flush();controller.scatterContinents(7);flush();
      const s=controller.state;const stage=nodes['world-canvas-stage'];
      const down=(x,y)=>stage.listeners.pointerdown({button:0,clientX:x,clientY:y,preventDefault(){}});
      const up=()=>stage.listeners.pointerup({});
      controller.setTool('outline');down(100,100);up();down(200,100);up();down(200,200);up();
      document.listeners.keydown({key:'Enter',target:{tagName:'DIV'},preventDefault(){}});
      const before={strokes:s.strokes,outlines:s.outlines.length,land:m.fieldSummary(s.field).land_share};
      nodes['world-canvas-outline-clear'].listeners.click();await new Promise(r=>setImmediate(r));
      nodes['world-canvas-clear'].listeners.click();await new Promise(r=>setImmediate(r));
      const refused={outlines:s.outlines.length,land:m.fieldSummary(s.field).land_share};
      answer=true;
      nodes['world-canvas-outline-clear'].listeners.click();await new Promise(r=>setImmediate(r));
      const discarded=s.outlines.length;
      nodes['world-canvas-clear'].listeners.click();await new Promise(r=>setImmediate(r));
      const cleared=m.fieldSummary(s.field).land_share;
      // Headless: no dialog in the context, the button acts at once.
      const plain=m.create({...base,onApply:()=>{}});plain.open();flush();plain.scatterContinents(7);flush();
      nodes['world-canvas-clear'].listeners.click();
      const headless=m.fieldSummary(plain.state.field).land_share;
      process.stdout.write(JSON.stringify({asked,before,refused,discarded,cleared,headless}));
    """)
    assert result["before"]["outlines"] == 1 and result["before"]["land"] > 0.05
    assert result["asked"][:2] == ["Discard 1 outline?", "Return the whole canvas to open ocean?"]
    assert result["refused"] == {"outlines": 1, "land": pytest.approx(result["before"]["land"])}
    assert result["discarded"] == 0 and result["cleared"] == 0
    assert result["headless"] == 0


def test_the_desk_puts_every_tool_on_the_rail_and_names_it_on_hover():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    styles = (WEB / "styles.css").read_text(encoding="utf-8")
    survey = (WEB / "survey-sheet.css").read_text(encoding="utf-8")
    assert 'class="modal-content world-canvas-content wc-desk"' in index
    groups = ["navigate", "land", "relief", "cover", "water", "territory", "annotate", "world", "reference"]
    for group in groups:
        assert f'id="world-canvas-rail-{group}" data-wc-group="{group}"' in index, group
        assert f'id="world-canvas-strip-{group}" data-wc-group="{group}"' in index, group
        assert f'<symbol id="i-wc-{group}"' in index, group
    # Every rail button explains itself on hover, which is what keeps the rail compact.
    import re
    for match in re.finditer(r'<button[^>]*class="wc-rail-btn"[^>]*>', index):
        assert 'title="' in match.group(0), match.group(0)
    for tool in ("forest", "grassland", "desert", "wetland", "tundra", "ice", "uncover",
                 "realm", "city", "road", "land", "water", "islands", "outline", "raise",
                 "lower", "smooth", "flatten", "range", "river", "label", "pan", "region"):
        assert f'id="world-canvas-tool-{tool}"' in index, tool
    for control in ("world-canvas-radius", "world-canvas-strength", "world-canvas-hardness",
                    "world-canvas-template", "world-canvas-seed", "world-canvas-size",
                    "world-canvas-grid", "world-canvas-hd", "world-canvas-trace-file",
                    "world-canvas-trace-opacity", "world-canvas-trace-clear", "world-canvas-undo",
                    "world-canvas-redo", "world-canvas-clear", "world-canvas-apply",
                    "world-canvas-download", "world-canvas-open", "world-canvas-hint",
                    "world-canvas-status", "world-canvas-readout", "world-canvas-city-kind",
                    "world-canvas-city-realm", "world-canvas-label-colour",
                    "world-canvas-region-cover", "world-canvas-region-count",
                    "world-canvas-range-count", "world-canvas-rivers-mode"):
        assert index.count(f'id="{control}"') == 1, control
    assert '<option value="landmark"' in index
    assert ".wc-rail-btn.is-active" in styles and ".wc-strip-group.is-active" in styles
    assert ".wc-brush.is-active" in styles
    assert "#app #world-canvas.modal { padding: 0; }" in survey
    assert "100vw" in survey and "100dvh" in survey


def test_the_options_bar_speaks_for_the_tool_in_hand_and_the_drawing_follows_a_moved_stage():
    result = _run("""
      let fire=null;const observed=[];
      class Observer{constructor(callback){fire=callback;}observe(target){observed.push(target.id);}disconnect(){}}
      const controller=canvasModule.create({...base,window:{...base.window,ResizeObserver:Observer}});
      node('world-canvas-tool-realm').getAttribute=name=>name==='data-tip'
        ?"Realm (K): draw a kingdom's border; land inside belongs to it":null;
      controller.open();flush();
      const options=nodes['world-canvas-options'],note=nodes['world-canvas-options-note'];
      controller.setTool('raise');flush();
      const brush={bar:options.classList.contains('has-brush'),note:note.hidden};
      controller.setTool('realm');flush();
      const pen={bar:options.classList.contains('has-brush'),note:note.hidden,text:note.textContent};
      // The bars above grow by 120 px: the stage's top edge comes down that
      // far and the drawing follows it half way, keeping the centre centred.
      const stage=nodes['world-canvas-stage'];
      const before={...controller.state.view};
      stage.getBoundingClientRect=()=>({left:0,top:120,width:800,height:280});
      fire();flush();
      const followed={...controller.state.view};
      // Only the foot moved: the drawing stays where it is.
      stage.getBoundingClientRect=()=>({left:0,top:120,width:800,height:240});
      fire();flush();
      const footOnly={...controller.state.view};
      // Closed, the stage is not laid out and nothing follows.
      controller.close();
      stage.getBoundingClientRect=()=>({left:0,top:0,width:0,height:0});
      fire();flush();
      const closed={...controller.state.view};
      process.stdout.write(JSON.stringify({observed,brush,pen,before,followed,footOnly,closed}));
    """)
    assert {"world-canvas-stage", "world-canvas-options"} <= set(result["observed"])
    assert result["brush"] == {"bar": True, "note": True}
    assert result["pen"]["bar"] is False and result["pen"]["note"] is False
    assert "kingdom's border" in result["pen"]["text"]
    before, followed = result["before"], result["followed"]
    assert followed["zoom"] == before["zoom"] and followed["x"] == before["x"]
    assert followed["y"] == pytest.approx(before["y"] - 60)
    assert result["footOnly"] == followed
    assert result["closed"] == followed


def test_old_surface_only_drafts_still_open():
    result = _run("""
      const m=canvasModule;const field=m.createField(32,16);
      const v1=JSON.stringify({version:1,width:32,height:16,strokes:2,tools:['land'],starter_seed:null,
        field:Buffer.from(new Uint8Array(32*16).fill(77)).toString('base64')});
      const draft=m.deserializeDraft(v1);
      process.stdout.write(JSON.stringify({ok:!!draft,rivers:draft?.rivers,labels:draft?.labels,strokes:draft?.strokes}));
    """)
    assert result == {"ok": True, "rivers": [], "labels": [], "strokes": 2}


def test_labels_and_drawn_rivers_reach_the_world_map_overlay():
    exploration = (WEB / "world-exploration.js").read_text(encoding="utf-8")
    styles = (WEB / "styles.css").read_text(encoding="utf-8")
    assert "feature.category === 'author_labels'" in exploration
    assert 'class="lore-label-text"' in exploration
    assert ".lore-label-text" in styles
    assert ".lore-route.is-drawn_rivers" in styles


def test_hd_region_maths_refine_a_patch_and_fold_it_back_without_moving_the_coast():
    result = _run("""
      const m=canvasModule;const w=16,h=8,f=4;
      // A gentle east-west ramp with a coast down the middle and a ridge on land.
      const coarse=new Float32Array(w*h);
      for(let y=0;y<h;y++)for(let x=0;x<w;x++){coarse[y*w+x]=x<8?0.3+x*0.02:0.6+((x===12)?0.25:0);}
      const cropped=m.cropField(coarse,w,0,0,w,h);
      const fine=m.enlargeField(cropped,w,h,f);
      const before=Float32Array.from(fine);
      const changed=m.amplifyDetail(fine,w*f,h*f,cropped,w,h,f,11);
      // Coast cells (within the guard band of sea level) are untouched.
      let coastMoved=0,ridgeMoved=0,seaMoved=0;
      for(let i=0;i<fine.length;i++){const v=before[i];
        if(Math.abs(v-m.SEA_LEVEL)<0.015&&fine[i]!==v)coastMoved++;
        const x=(i%(w*f))/f;if(x>=11.5&&x<13.5&&fine[i]!==v)ridgeMoved++;
        if(v<0.4&&Math.abs(fine[i]-v)>0.01)seaMoved++;}
      m.conserveBlocks(fine,cropped,w,h,f);
      const folded=new Float32Array(w*h);m.foldRegion(folded,w,fine,0,0,w,h,f);
      let maxErr=0;for(let i=0;i<w*h;i++)maxErr=Math.max(maxErr,Math.abs(folded[i]-coarse[i]));
      const noWrap=m.createField(32,16);
      m.stamp(noWrap,32,16,{tool:'land',x:1,y:8,radius:4,strength:1,hardness:1,wrap:false});
      process.stdout.write(JSON.stringify({len:fine.length,changed,coastMoved,ridgeMoved,seaMoved,maxErr,
        farSide:noWrap[8*32+31],near:noWrap[8*32+1],
        factors:[m.hdFactor(300,150),m.hdFactor(1000,500),m.hdFactor(100,50),m.hdFactor(2049,10)]}));
    """)
    assert result["len"] == 16 * 8 * 16
    assert result["changed"] > 0 and result["coastMoved"] == 0
    assert result["ridgeMoved"] > 0, "a ridge gains crags"
    assert result["seaMoved"] == 0, "the sea floor barely moves"
    assert result["maxErr"] < 1e-4, "folding back returns exactly the ground it came from"
    assert result["near"] > 0.5 and result["farSide"] < 0.31, \
        "inside an HD patch a dab at the west edge must not land on the east edge"
    assert result["factors"] == [6, 2, 8, 0]


def test_hd_region_refines_the_zoomed_view_and_folds_edits_back_into_the_world():
    result = _run("""
      const m=canvasModule;
      const controller=m.create({...base});
      controller.open();flush();controller.scatterContinents(9021);flush();
      const s=controller.state;
      const whole={w:s.width,h:s.height};
      const refusedFlat=controller.enterHd();
      const flatNotice=nodes['world-canvas-status'];flush();
      const refusedText=String(s.notice?.text||'');
      // Zoom in around the middle of the stage, then HD it.
      for(let i=0;i<6;i++)controller.setZoom(1.5,400,200);
      const entered=controller.enterHd();flush();
      const inside={w:s.width,h:s.height,factor:s.hd?.factor,history:s.history.length,
        button:nodes['world-canvas-hd'].textContent,banner:nodes['world-canvas-hd-banner'].hidden,
        sizeDisabled:nodes['world-canvas-size'].disabled};
      const parentSum=s.hd.parent.snapshot.field.reduce((a,b)=>a+b,0);
      // Raise a hill in the middle of the patch.
      controller.setTool('raise');controller.setRadius(40);
      for(let i=0;i<20;i++)m.stamp(s.field,s.width,s.height,{tool:'raise',x:s.width/2,y:s.height/2,radius:40,strength:1,hardness:1,wrap:false});
      // A draft saved inside the region is the whole world, not the patch.
      controller.saveDraft();
      const draft=m.deserializeDraft(storage.getItem('cartovox.worldCanvasDraft.v2')||storage.getItem([...stored.keys()].find(k=>/draft/i.test(k))));
      const draftSize=draft?[draft.width,draft.height]:null;
      const left=controller.leaveHd();flush();
      const after={w:s.width,h:s.height,hd:s.hd,history:s.history.length,button:nodes['world-canvas-hd'].textContent,
        sum:s.field.reduce((a,b)=>a+b,0)};
      controller.undo();flush();
      const undone=s.field.reduce((a,b)=>a+b,0);
      process.stdout.write(JSON.stringify({refusedFlat,refusedText,entered,inside,whole,left,after,parentSum,undone,draftSize}));
    """)
    assert result["refusedFlat"] is False and "Zoom into a region" in result["refusedText"]
    assert result["entered"] is True
    inside = result["inside"]
    assert inside["factor"] >= 2
    assert inside["w"] < result["whole"]["w"] * inside["factor"], "only the visible patch is refined"
    assert inside["w"] % inside["factor"] == 0 and inside["h"] % inside["factor"] == 0
    assert inside["history"] == 0 and inside["button"] == "Fold back"
    assert inside["banner"] is False and inside["sizeDisabled"] is True
    assert result["draftSize"] == [result["whole"]["w"], result["whole"]["h"]]
    assert result["left"] is True
    after = result["after"]
    assert [after["w"], after["h"]] == [result["whole"]["w"], result["whole"]["h"]]
    assert after["hd"] is None and after["button"] == "Sculpt finer"
    assert after["sum"] > result["parentSum"], "the hill raised inside the patch is in the world"
    assert after["history"] >= 1
    assert abs(result["undone"] - result["parentSum"]) < 1e-3, "undo restores the world as it was"


def test_use_this_drawing_counts_the_whole_world_while_sculpting_finer():
    """Use this drawing folds the patch back and takes the whole world, so
    its land share stays the world's: a patch of interior read "Leave some
    ocean first" and refused a world mostly sea."""
    result = _run("""
      const m=canvasModule;
      const controller=m.create({...base});
      controller.open();flush();controller.scatterContinents(9021);flush();
      const s=controller.state;
      const share=()=>m.fieldSummary(s.field).land_share;
      const before=share();
      const label=()=>nodes['world-canvas-apply'].textContent;
      const outside=label();
      for(let i=0;i<6;i++)controller.setZoom(1.5,400,200);
      controller.enterHd();
      // Make the whole patch land, as an interior patch would read.
      s.field.fill(0.8);s.shown=null;flush();
      const patchLabel=label();
      const disabled=nodes['world-canvas-apply'].disabled;
      controller.leaveHd();flush();
      process.stdout.write(JSON.stringify({before,outside,patchLabel,disabled,after:share(),afterLabel:label()}));
    """)
    assert "Leave some ocean" not in result["patchLabel"], result["patchLabel"]
    assert result["disabled"] is False
    # What the button promised inside the patch is what the folded world holds.
    assert result["patchLabel"] == result["afterLabel"]


def test_the_canvas_chooses_whose_rivers_its_world_gets():
    """The choice the map import offers, on the drawing surface too.

    It changes the ground, not only the payload: the exported surface carries
    the drawn valleys only when the author asked to keep their own rivers.
    An author who asked CartoVox to put the rivers and still got valleys
    would have been given the choice and then overruled.
    """
    result = _run("""
      const m=canvasModule;const applied=[];
      const controller=m.create({...base,onApply:result=>applied.push(result)});
      controller.open();flush();controller.scatterContinents(4471);flush();
      const stage=nodes['world-canvas-stage'];
      controller.setTool('land');controller.setRadius(60);
      stage.listeners.pointerdown({button:0,clientX:200,clientY:120,preventDefault(){}});
      stage.listeners.pointermove({clientX:330,clientY:200});stage.listeners.pointerup({});flush();
      const bare=controller.shownField().reduce((a,b)=>a+b,0);
      controller.setTool('river');
      stage.listeners.pointerdown({button:0,clientX:200,clientY:120,preventDefault(){}});
      stage.listeners.pointermove({clientX:260,clientY:150});
      stage.listeners.pointermove({clientX:330,clientY:200});
      stage.listeners.pointerup({});
      document.listeners.keydown({key:'Enter',target:{tagName:'DIV'},preventDefault(){}});flush();
      const carved=controller.shownField().reduce((a,b)=>a+b,0);
      const select=nodes['world-canvas-rivers-mode'];
      const chose=value=>{select.value=value;
        select.listeners.change({target:{value}});flush();
        return controller.shownField().reduce((a,b)=>a+b,0);};
      const simulated=chose('generated');
      nodes['world-canvas-apply'].listeners.click({});flush();
      const sentSimulated=applied[applied.length-1]?.rivers_mode;
      controller.open();flush();
      const kept=chose('author');
      nodes['world-canvas-apply'].listeners.click({});flush();
      const sentKept=applied[applied.length-1]?.rivers_mode;
      process.stdout.write(JSON.stringify({
        bare,carved,simulated,kept,sentSimulated,sentKept,
        rivers:controller.state.rivers.length,
        control:select.value,
      }));
    """)
    # Drawing the river cuts its valley into the surface.
    assert result["carved"] < result["bare"]
    # Handing the rivers to CartoVox gives that ground back, exactly.
    assert result["simulated"] == pytest.approx(result["bare"])
    # And taking them back cuts it again.
    assert result["kept"] == pytest.approx(result["carved"])
    # The line itself is never deleted: only the valley under it.
    assert result["rivers"] == 1
    assert result["control"] == "author"
    # And the answer travels with the drawing, so the world agrees with the
    # surface it was handed.
    assert result["sentSimulated"] == "generated"
    assert result["sentKept"] == "author"


def test_islands_rough_edge_frays_their_coasts():
    """Delta V1 tester: "adjusting the rough edges strength has little to no
    noticeable impact on the island tool" -- it was never passed to it."""
    result = _run("""
      const m=canvasModule;const w=256,h=128;
      const paint=rough=>{const f=m.createField(w,h,m.OCEAN_LEVEL);
        m.sprinkleIslands(f,w,h,128,64,40,0.8,11,{rough});return f;};
      const smooth=paint(0),ragged=paint(1);
      let differs=0,landSmooth=0,landRagged=0,coastSmooth=0,coastRagged=0;
      const coast=(f,i)=>{const x=i%w;if(x===0||x===w-1||i<w||i>=w*(h-1))return 0;
        const l=f[i]>m.SEA_LEVEL;return (l!==(f[i-1]>m.SEA_LEVEL)||l!==(f[i+w]>m.SEA_LEVEL))?1:0;};
      for(let i=0;i<w*h;i+=1){const a=smooth[i]>m.SEA_LEVEL,b=ragged[i]>m.SEA_LEVEL;
        if(a!==b)differs+=1;landSmooth+=a;landRagged+=b;
        coastSmooth+=coast(smooth,i);coastRagged+=coast(ragged,i);}
      process.stdout.write(JSON.stringify({differs,landSmooth,landRagged,
        ratioSmooth:coastSmooth/landSmooth,ratioRagged:coastRagged/landRagged}));
    """)
    assert result["landSmooth"] > 0 and result["landRagged"] > 0
    assert result["differs"] > 0.3 * result["landSmooth"]
    assert result["ratioRagged"] > 1.3 * result["ratioSmooth"], \
        "a rough island has more coast for its area"


def test_overlapping_island_strokes_merge_into_one_land():
    """Delta V1 tester: overlapping Islands strokes "stack as patchy layers on
    top of each other rather than seamlessly merging into a single land"."""
    result = _run("""
      const m=canvasModule;const w=512,h=256;
      const f=m.createField(w,h,m.OCEAN_LEVEL);let seed=1;
      for(let k=0;k<8;k+=1){
        const base=Float32Array.from(f),mass=new Float32Array(w*h);
        for(let j=0;j<6;j+=1){seed=(seed*9301+49297)%233280;
          m.sprinkleIslands(f,w,h,200+Math.sin(k*1.7+j)*60+j*8,128+Math.cos(k*2.3+j*0.7)*50,
            45,0.8,seed+k,{base,mass,rough:0.3,noiseSeed:k*131+29});}
      }
      // Size of the largest connected piece of land against all land.
      const seen=new Uint8Array(w*h);let land=0,largest=0,highest=0;
      for(let i=0;i<w*h;i+=1){if(f[i]>m.SEA_LEVEL)land+=1;if(f[i]>highest)highest=f[i];}
      for(let i=0;i<w*h;i+=1){if(seen[i]||!(f[i]>m.SEA_LEVEL))continue;
        let size=0;const stack=[i];seen[i]=1;
        while(stack.length){const c=stack.pop();size+=1;const x=c%w;
          for(const n of [c-w,c+w,x>0?c-1:-1,x<w-1?c+1:-1]){
            if(n>=0&&n<w*h&&!seen[n]&&f[n]>m.SEA_LEVEL){seen[n]=1;stack.push(n);}}}
        largest=Math.max(largest,size);}
      process.stdout.write(JSON.stringify({land,largest,highest,sea:m.SEA_LEVEL}));
    """)
    assert result["largest"] > 0.85 * result["land"], "the strokes make one island"
    assert result["highest"] < result["sea"] + 0.16, "painting over it builds hills, not towers"


def test_brushes_stop_at_the_canvas_edge_unless_wrap_is_on():
    """Delta V1 tester: painting near the left or right edge "draws onto the
    opposite edge of the map canvas"."""
    result = _run("""
      const m=canvasModule;
      const controller=m.create({...base,onApply:()=>{}});
      controller.open();flush();
      const s=controller.state;const stage=nodes['world-canvas-stage'];
      const toScreen=(x,y)=>m.canvasToScreen(s.view,x,y);
      const dab=(tool)=>{controller.setTool(tool);controller.setRadius(40);
        const [sx,sy]=toScreen(4,256);
        stage.listeners.pointerdown({button:0,clientX:sx,clientY:sy,preventDefault(){}});
        stage.listeners.pointerup({});};
      const eastEdge=()=>{let n=0;for(let y=0;y<s.height;y+=1)
        for(let x=s.width-20;x<s.width;x+=1)if(s.field[y*s.width+x]>m.SEA_LEVEL)n+=1;return n;};
      const westEdge=()=>{let n=0;for(let y=0;y<s.height;y+=1)
        for(let x=0;x<20;x+=1)if(s.field[y*s.width+x]>m.SEA_LEVEL)n+=1;return n;};
      dab('land');dab('islands');
      const clipped={west:westEdge(),east:eastEdge()};
      nodes['world-canvas-wrap'].listeners.change({target:{checked:true}});
      dab('land');
      process.stdout.write(JSON.stringify({clipped,wrapped:eastEdge()}));
    """)
    assert result["clipped"]["west"] > 0
    assert result["clipped"]["east"] == 0
    assert result["wrapped"] > 0, "Wrap east-west still carries a brush across the seam"


def test_a_lost_alt_key_up_does_not_leave_the_brush_inverted():
    """Delta V1 tester: "the land and water brush behaviors are swapped
    sometimes (at the start it was fine)". Alt inverts them, and a key-up
    the page never saw (Alt+Tab, Windows' menu key) left Alt held."""
    result = _run("""
      const m=canvasModule;
      const controller=m.create({...base,onApply:()=>{}});
      controller.open();flush();
      const s=controller.state;const stage=nodes['world-canvas-stage'];
      document.listeners.keydown({key:'Alt',target:{tagName:'DIV'},preventDefault(){}});
      const held=s.altHeld;
      controller.setTool('land');controller.setRadius(30);
      const [sx,sy]=m.canvasToScreen(s.view,512,256);
      const before=s.field[256*s.width+512];
      stage.listeners.pointerdown({button:0,clientX:sx,clientY:sy,altKey:false,preventDefault(){}});
      stage.listeners.pointerup({});
      const after=s.field[256*s.width+512];
      // A real Alt on the pointer still inverts.
      stage.listeners.pointerdown({button:0,clientX:sx,clientY:sy,altKey:true,preventDefault(){}});
      stage.listeners.pointerup({});
      const inverted=s.field[256*s.width+512];
      process.stdout.write(JSON.stringify({held,before,after,inverted,sea:m.SEA_LEVEL}));
    """)
    assert result["held"] is True
    assert result["before"] < result["sea"] < result["after"], "Land paints land"
    assert result["inverted"] < result["after"], "Alt held on the pointer paints water"


def test_removing_land_removes_the_cover_painted_on_it():
    """Delta V1 tester: "removing land where used a cover like ice and forest
    won't remove the cover, so after removing the land it stays"."""
    result = _run("""
      const m=canvasModule;
      const controller=m.create({...base,onApply:()=>{}});
      controller.open();flush();
      const s=controller.state;const stage=nodes['world-canvas-stage'];
      const [sx,sy]=m.canvasToScreen(s.view,512,256);
      const dab=tool=>{controller.setTool(tool);controller.setRadius(60);
        stage.listeners.pointerdown({button:0,clientX:sx,clientY:sy,preventDefault(){}});
        stage.listeners.pointerup({});flush();};
      const painted=()=>{let n=0;for(const v of s.cover||[])if(v!==m.COVER_NONE)n+=1;return n;};
      const shown=()=>{let n=0;for(const v of s.coverShown||[])if(v!==m.COVER_NONE)n+=1;return n;};
      dab('land');dab('forest');
      const before={painted:painted(),shown:shown()};
      dab('water');
      const after={painted:painted(),shown:shown(),centreSea:s.field[256*s.width+512]<m.SEA_LEVEL};
      controller.undo();flush();
      const undone={painted:painted()};
      process.stdout.write(JSON.stringify({before,after,undone}));
    """)
    assert result["before"]["painted"] > 0 and result["before"]["shown"] > 0
    assert result["after"]["centreSea"] is True
    assert result["after"]["painted"] < result["before"]["painted"] * 0.2, "the sea keeps no forest"
    assert result["after"]["shown"] == result["after"]["painted"]
    assert result["undone"]["painted"] == result["before"]["painted"], "undo brings the forest back"


def test_classic_script_dependencies_match_commonjs_and_keep_editors_independent():
    result = _run("""
      const fs=require('fs'),vm=require('vm');
      const folder=require('path').dirname(require.resolve('./web/world-canvas.js'));
      const html=fs.readFileSync(folder+'/index.html','utf8');
      const files=[...html.matchAll(/<script[^>]+src="([^"]+)"/g)].map(m=>m[1])
        .filter(name=>name==='shared-helpers.js'||/^world-canvas(?:-.*)?\\.js$/.test(name));
      const sandbox=vm.createContext({setTimeout,clearTimeout,console,btoa,atob});
      for(const file of files)vm.runInContext(fs.readFileSync(folder+'/'+file,'utf8'),sandbox,{filename:file});
      const classic=sandbox.AtlasWorldCanvas;
      const a=classic.create(base),b=classic.create(base);
      a.open();flush();a.scatterContinents(7);flush();
      const initial=classic.serializeDraft(a.state.field,a.state.width,a.state.height);
      a.clear();a.undo();flush();
      const restored=classic.serializeDraft(a.state.field,a.state.width,a.state.height);
      b.open();flush();
      const separate=a.state!==b.state && a.state.field!==b.state.field;
      a.dispose();b.dispose();
      process.stdout.write(JSON.stringify({keys:Object.keys(classic),
        commonKeys:Object.keys(canvasModule),separate,restored:restored===initial,
        closed:!a.state.open&&!b.state.open,files:files.length}));
    """)
    assert result["keys"] == result["commonKeys"]
    assert result["separate"] and result["restored"] and result["closed"]
    assert result["files"] > 2


def test_flatten_levels_to_its_level_and_ctrl_click_picks_it():
    result = _run("""
      const controller=canvasModule.create({...base});
      controller.open();flush();
      const stage=nodes['world-canvas-stage'];
      controller.setTool('flatten');controller.setRadius(60);flush();
      const shown=nodes['world-canvas-brush'].classList.contains('is-flatten');
      const stroke=()=>{
        stage.listeners.pointerdown({button:0,clientX:200,clientY:200,preventDefault(){}});
        stage.listeners.pointermove({clientX:260,clientY:200});
        stage.listeners.pointerup({});flush();
      };
      const lowest=()=>controller.state.field.reduce((a,b)=>Math.min(a,b),1);
      // A raised plateau: from its own start a stroke would change nothing.
      controller.state.field.fill(0.8);controller.state.shown=null;
      stroke();
      const toLevel=lowest();
      controller.state.field.fill(0.8);controller.state.shown=null;
      const level=nodes['world-canvas-flatten-level'];
      const listed=level.value;
      level.listeners.change({target:{value:'start'}});
      const startListed=level.value;
      stroke();
      const fromStart=lowest();
      // Ctrl-click picks the level and paints nothing.
      controller.state.field.fill(0.7);controller.state.shown=null;
      const history=controller.state.history.length;
      stage.listeners.pointerdown({button:0,ctrlKey:true,clientX:200,clientY:200,preventDefault(){}});
      stage.listeners.pointerup({});flush();
      process.stdout.write(JSON.stringify({shown,listed,startListed,toLevel,fromStart,
        picked:controller.state.flattenLevel,start:controller.state.flattenFromStart,
        input:nodes['world-canvas-flatten-level'].value,painted:controller.state.history.length-history}));
    """)
    assert result["shown"] is True
    assert result["listed"] == "0.58" and result["startListed"] == "start"
    assert result["toLevel"] == pytest.approx(0.58, abs=0.01), "Flatten levels a plateau to lowland"
    assert result["fromStart"] == pytest.approx(0.8), "from its start a plateau stays as it is"
    assert result["picked"] == pytest.approx(0.7) and result["start"] is False
    assert result["input"] == "0.70" and result["painted"] == 0


def test_overwrite_replaces_the_ground_and_exact_shape_keeps_the_drawn_line():
    """The Sculptor's Overwrite and Exact shape on the blank canvas: new
    ground replaces what is under it, and an exact outline is the coast."""
    result = _run("""
      const m=canvasModule;
      const w=256,h=128;
      const at=(field,x,y)=>field[Math.floor(y)*w+Math.floor(x)];
      // Land over mountains: building on them leaves them; Overwrite brings
      // them down to lowland. Water over the abyss likewise.
      const kept=m.createField(w,h,0.85);
      m.stamp(kept,w,h,{tool:'land',x:128,y:64,radius:10,strength:1,hardness:1});
      const levelled=m.createField(w,h,0.85);
      m.stamp(levelled,w,h,{tool:'land',x:128,y:64,radius:10,strength:1,hardness:1,overwrite:true});
      const deep=m.createField(w,h,0.12);
      m.stamp(deep,w,h,{tool:'water',x:128,y:64,radius:10,strength:1,hardness:1,overwrite:true});
      // An exact square: every pixel inside at lowland, none outside touched.
      const square=[{points:[[80,40],[176,40],[176,88],[80,88]]}];
      const exact=m.createField(w,h,m.OCEAN_LEVEL);
      m.fillOutlines(exact,w,h,square,'land',3,4,{exact:true});
      const exactRow=[78,79,80,81,128,175,176,177].map(x=>at(exact,x,64));
      // Overwrite over old land: mountains inside come down, the old land
      // just outside goes under the sea, land far away is left alone.
      const old=m.createField(w,h,0.8);
      m.fillOutlines(old,w,h,square,'land',3,4,{exact:true,overwrite:true});
      const overwritten={inside:at(old,128,64),beside:at(old,76,64),far:at(old,20,64)};
      const built=m.createField(w,h,0.8);
      m.fillOutlines(built,w,h,square,'land',3,4,{exact:true});
      // Islands with Overwrite over a continent: the ground under the brush
      // is cleared to the sea first, so the islets stand alone.
      const plain=m.createField(w,h,m.LAND_LEVEL);
      m.sprinkleIslands(plain,w,h,128,64,40,1,11);
      const cleared=m.createField(w,h,m.LAND_LEVEL);
      m.sprinkleIslands(cleared,w,h,128,64,40,1,11,{overwrite:true});
      let sea=0,plainSea=0;
      for(let y=40;y<88;y+=1)for(let x=104;x<152;x+=1){
        if(at(cleared,x,y)<m.SEA_LEVEL)sea+=1;if(at(plain,x,y)<m.SEA_LEVEL)plainSea+=1;}
      // The boxes are kept with the drawing.
      const field=m.createField(32,16);
      const text=m.serializeDraft(field,32,16,{shapeOptions:{overwrite:{land:true,islands:false,outline:true,bogus:true},exactOutline:true}});
      const draft=m.deserializeDraft(text);
      const bare=m.deserializeDraft(m.serializeDraft(field,32,16,{}));
      process.stdout.write(JSON.stringify({kept:at(kept,128,64),levelled:at(levelled,128,64),
        deep:at(deep,128,64),exactRow,overwritten,builtInside:at(built,128,64),
        builtBeside:at(built,76,64),sea,plainSea,farIsland:at(cleared,20,64),
        saved:JSON.parse(text).shape_options,draft:draft.shapeOptions,bare:bare.shapeOptions,
        ocean:m.OCEAN_LEVEL,landLevel:m.LAND_LEVEL,seaLevel:m.SEA_LEVEL}));
    """)
    assert result["kept"] == pytest.approx(0.85)
    assert result["levelled"] == pytest.approx(result["landLevel"], abs=1e-6)
    assert result["deep"] == pytest.approx(result["ocean"], abs=1e-6)
    ocean, land = result["ocean"], result["landLevel"]
    assert result["exactRow"] == pytest.approx([ocean, ocean, land, land, land, land, ocean, ocean])
    assert result["overwritten"]["inside"] == pytest.approx(land)
    assert result["overwritten"]["beside"] < result["seaLevel"]
    assert result["overwritten"]["far"] == pytest.approx(0.8)
    assert result["builtInside"] == pytest.approx(0.8), "without Overwrite the fill builds on the ground"
    assert result["builtBeside"] == pytest.approx(0.8)
    assert result["plainSea"] == 0 and result["sea"] > 500
    assert result["farIsland"] == pytest.approx(land)
    assert result["saved"] == {"overwrite": ["land", "outline"], "exact_outline": True}
    assert result["draft"] == {"overwrite": {"land": True, "water": False, "islands": False,
                                             "outline": True}, "exactOutline": True}
    assert result["bare"] == {"overwrite": {"land": False, "water": False, "islands": False,
                                            "outline": False}, "exactOutline": False}


def test_the_options_bar_offers_overwrite_and_exact_shape_for_their_tools():
    result = _run("""
      const controller=canvasModule.create({...base});
      controller.open();flush();
      const brush=nodes['world-canvas-brush'],group=nodes['world-canvas-outline-options'];
      controller.setTool('islands');flush();
      nodes['world-canvas-overwrite'].listeners.change({target:{checked:true}});
      const islands={bar:brush.classList.contains('is-overwrite'),tip:nodes['world-canvas-overwrite-field'].title,
        state:{...controller.state.overwrite}};
      controller.setTool('raise');flush();
      const raise=brush.classList.contains('is-overwrite');
      controller.setTool('land');flush();
      const land={checked:nodes['world-canvas-overwrite'].checked,tip:nodes['world-canvas-overwrite-field'].title,
        hidden:group.hidden};
      controller.setTool('outline');flush();
      nodes['world-canvas-outline-exact'].listeners.change({target:{checked:true}});
      nodes['world-canvas-outline-overwrite'].listeners.change({target:{checked:true}});
      const outline={hidden:group.hidden,exact:controller.state.exactOutline,
        overwrite:controller.state.overwrite.outline,
        shape:nodes['world-canvas-options'].classList.contains('has-shape-options')};
      process.stdout.write(JSON.stringify({islands,raise,land,outline}));
    """)
    assert result["islands"]["bar"] is True
    assert "islets stand alone" in result["islands"]["tip"]
    assert result["islands"]["state"]["islands"] is True and result["islands"]["state"]["land"] is False
    assert result["raise"] is False
    assert result["land"]["checked"] is False, "each tool keeps its own answer"
    assert "lowland" in result["land"]["tip"] and result["land"]["hidden"] is True
    assert result["outline"] == {"hidden": False, "exact": True, "overwrite": True, "shape": True}


def test_exact_water_and_land_outlines_travel_with_the_drawing_into_the_build():
    """A water cut retains its id when refilled with land, undone, or reopened."""
    result = _run("""
      const m=canvasModule;const applied=[];
      const controller=m.create({...base,onApply:result=>applied.push(result)});
      controller.open();flush();
      const s=controller.state;
      const square=()=>[{points:[[s.width*0.25,s.height*0.25],[s.width*0.5,s.height*0.25],
        [s.width*0.5,s.height*0.5],[s.width*0.25,s.height*0.5]]}];
      const fill=id=>nodes[id].listeners.click();
      s.outlines=square();fill('world-canvas-fill-land');flush();
      const plain=s.exactCoasts.length;
      nodes['world-canvas-outline-exact'].listeners.change({target:{checked:true}});
      s.outlines=square();fill('world-canvas-fill-water');flush();
      const cut=controller.drawingResult().exact_coasts;
      nodes['world-canvas-outline-overwrite'].listeners.change({target:{checked:true}});
      s.outlines=square();fill('world-canvas-fill-land');flush();
      const kept=JSON.parse(JSON.stringify(s.exactCoasts));
      controller.undo();flush();
      const undone=controller.drawingResult().exact_coasts;
      controller.redo();flush();
      const redone=s.exactCoasts.length;
      runTimers();
      const draft=JSON.parse(stored.get(m.DRAFT_KEY));
      // A second exact square far out at sea, and plain land drawn against
      // the first one's east side.
      nodes['world-canvas-outline-overwrite'].listeners.change({target:{checked:false}});
      s.outlines=[{points:[[s.width*0.7,s.height*0.6],[s.width*0.8,s.height*0.6],
        [s.width*0.8,s.height*0.7],[s.width*0.7,s.height*0.7]]}];
      fill('world-canvas-fill-land');flush();
      nodes['world-canvas-outline-exact'].listeners.change({target:{checked:false}});
      s.outlines=[{points:[[s.width*0.5,s.height*0.3],[s.width*0.55,s.height*0.3],
        [s.width*0.55,s.height*0.45],[s.width*0.5,s.height*0.45]]}];
      fill('world-canvas-fill-land');flush();
      controller.apply();flush();
      const all=JSON.parse(JSON.stringify(s.exactCoasts));
      const again=m.create({...base,onApply:()=>{}});again.open();flush();
      const reopened=again.state.exactCoasts;
      const state=again.state;
      state.exactOutline=false;
      state.outlines=[{points:[[state.width*0.2,state.height*0.3],[state.width*0.3,state.height*0.3],
        [state.width*0.3,state.height*0.4],[state.width*0.2,state.height*0.4]]}];
      nodes['world-canvas-fill-water'].listeners.click();flush();
      const repainted=again.drawingResult().exact_coasts;
      again.dispose();
      process.stdout.write(JSON.stringify({plain,cut,kept,undone,redone,all,repainted,
        saved:draft.exact_coasts,reopened,sent:applied[0]?.exact_coasts}));
    """)
    assert result["plain"] == 0 and len(result["cut"]) == 1
    cut = result["cut"][0]
    assert cut["water"] and cut == result["undone"][0]
    corners = [[-90.0, 45.0], [0.0, 45.0], [0.0, 0.0], [-90.0, 0.0]]
    assert cut["points"] == corners
    assert result["kept"] == [{"geo": corners, "overwrite": True, "coastId": cut["coast_id"]}]
    assert result["redone"] == 1
    assert result["saved"] == result["kept"] and result["reopened"] == result["all"]
    assert [c["coast_id"] for c in result["repainted"]] == [result["all"][1]["coastId"]]
    # Sea all round the square at sea, land against the other: only the
    # first says so (the build puts the cells beside it under the sea).
    assert result["sent"] == [
        {"points": corners, "overwrite": True, "coast_id": cut["coast_id"]},
        {"coast_id": result["all"][1]["coastId"], "points": [[72.0, -18.0], [108.0, -18.0], [108.0, -36.0], [72.0, -36.0]],
         "overwrite": False, "open_sea": True}]

def test_an_exact_diagonal_outline_survives_coordinate_rounding():
    result = _run("""
      const ctl=canvasModule.create({...base,onApply:()=>{}});
      ctl.open();flush();
      const s=ctl.state;
      s.exactOutline=true;
      s.outlines=[{points:[[110,100],[112,102],[100,110]]}];
      nodes['world-canvas-fill-land'].listeners.click();flush();
      process.stdout.write(JSON.stringify(ctl.drawingResult().exact_coasts));
    """)
    assert len(result) == 1 and len(result[0]["points"]) == 3

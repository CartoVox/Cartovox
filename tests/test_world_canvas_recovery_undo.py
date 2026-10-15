"""Disk recovery binds kept undo to the drawing and ignores delayed stale reads."""
import pytest

from test_world_canvas_module import _run, pytestmark


RECOVERY = """
  globalThis.AtlasPersistentUndo=require('./web/persistent-undo.js');
  const undo=globalThis.AtlasPersistentUndo;
  const backend=undo.memoryBackend();
  const keptHistory=undo.create({backend,setTimeout:base.setTimeout,clearTimeout:base.clearTimeout});
  const records=new Map();const saves=[];
  let readGate=null;
  const setup={...base,keptHistory,durableDrafts:true,
    window:{...base.window,crypto:require('node:crypto').webcrypto},
    fetch:async(url,options)=>{const body=JSON.parse(options.body);
      if(body.action==='list')return {ok:true,json:async()=>({drafts:[...records.values()].filter(r=>r.kind==='draft')})};
      if(body.action==='read'){
        if(readGate)await readGate;
        return {ok:true,json:async()=>({draft:records.get(body.id)})};
      }
      const row={...body,revision:body.revision+1};records.set(body.id,row);saves.push(row);
      return {ok:true,json:async()=>row};}};
  const original=canvasModule.create(setup);original.open();await original.flushDraft();
  const s=original.state;s.width=32;s.height=16;s.field=new Float32Array(512).fill(.3);
  s.surface=null;s.shown=null;s.cover=new Uint8Array(512).fill(255);
  original.scatterContinents(17);original.scatterContinents(23);original.undo();
  s.field[7]=.612345;s.labels=[{x:12,y:8,text:'Harbour',kind:'place'}];
  await original.flushDraft();
  const metadata=await keptHistory.take('world-canvas:draft',undo.hashText(original.draftText()));
  const identity=JSON.parse(stored.get('cartovox.worldCanvasDraft.identity'));
  const disk=records.get(identity.id);
"""


def test_matching_disk_draft_restores_exact_heights_and_both_undo_stacks():
    result = _run(RECOVERY + """
      const expected=original.draftText(true);
      const reopened=canvasModule.create(setup);reopened.open();await reopened.flushDraft();
      const restored={exact:reopened.draftText(true)===expected,undo:reopened.state.history.length,
        redo:reopened.state.future.length,height:reopened.state.field[7]};
      const undoOK=reopened.undo();const redoOK=reopened.redo();
      process.stdout.write(JSON.stringify({restored,undoOK,redoOK,height:reopened.state.field[7],expected:s.field[7]}));
    """)
    assert result['restored']['exact']
    assert result['restored']['undo'] == result['restored']['redo'] == 1
    assert result['undoOK'] and result['redoOK']
    assert result['height'] == result['expected'] == result['restored']['height']


@pytest.mark.parametrize('change', ['metadata', 'coordinates', 'subquantized_height', 'cover'])
def test_changed_disk_draft_sets_history_aside_without_replacing_authority(change):
    mutations = {
        'metadata': 'value.strokes += 7;',
        'coordinates': 'value.labels[0].x += 1;',
        'subquantized_height': """
          const floats=canvasModule.deserializeDraft(disk.text).field;floats[7]+=.00001;
          value.field_float32=Buffer.from(floats.buffer).toString('base64');
        """,
        'cover': """
          const cover=new Uint8Array(512).fill(255);cover[7]=0;
          value.cover=Buffer.from(cover).toString('base64');
        """,
    }
    result = _run(RECOVERY + """
      const value=JSON.parse(disk.text);
      MUTATION
      disk.text=JSON.stringify(value);disk.revision++;
      const changed=canvasModule.deserializeDraft(disk.text);
      const reopened=canvasModule.create(setup);reopened.open();await reopened.flushDraft();
      process.stdout.write(JSON.stringify({undo:reopened.state.history.length,redo:reopened.state.future.length,
        notice:reopened.state.notice?.text,field:reopened.state.field[7],expected:changed.field[7],
        x:reopened.state.labels[0].x,expectedX:changed.labels[0].x,strokes:reopened.state.strokes,
        expectedStrokes:changed.strokes,cover:reopened.state.cover?.[7]??null,expectedCover:changed.cover?.[7]??null}));
    """.replace('MUTATION', mutations[change]))
    assert result['undo'] == result['redo'] == 0
    assert 'set aside' in result['notice']
    assert result['field'] == result['expected']
    assert result['x'] == result['expectedX']
    assert result['strokes'] == result['expectedStrokes']
    assert result['cover'] == result['expectedCover']


def test_a_disk_draft_saved_since_elsewhere_wins_and_the_browser_version_is_kept_once():
    result = _run(RECOVERY + """
      // Another window saved this drawing again after this browser's copy.
      disk.revision+=1;
      const older=JSON.parse(stored.get(canvasModule.DRAFT_KEY));older.strokes+=9;
      stored.set(canvasModule.DRAFT_KEY,JSON.stringify(older));
      const reopened=canvasModule.create(setup);reopened.open();await reopened.flushDraft();
      const first={undo:reopened.state.history.length,redo:reopened.state.future.length,
        height:reopened.state.field[7],strokes:reopened.state.strokes,status:node('drawing-drafts-status').textContent};
      const again=canvasModule.create(setup);again.open();await again.flushDraft();
      const copies=saves.filter(row=>row.kind!=='draft');
      process.stdout.write(JSON.stringify({first,expected:s.field[7],expectedStrokes:s.strokes,
        copies:copies.map(row=>row.name),copiedStrokes:copies.map(row=>JSON.parse(row.text).strokes)}));
    """)
    first = result['first']
    assert first['height'] == result['expected'] and first['strokes'] == result['expectedStrokes']
    assert first['undo'] == first['redo'] == 1
    assert 'newer version saved on disk' in first['status']
    # Filed once, not again on the next launch.
    assert result['copies'] == ['Recovered browser draft']
    assert result['copiedStrokes'] == [result['expectedStrokes'] + 9]


def test_newer_browser_edits_win_over_the_older_disk_draft_after_a_failed_save():
    result = _run(RECOVERY + """
      s.trace={src:'data:image/png;base64,AAAA'};s.drawingBeforeTrace=canvasModule.serializeDraft(
        new Float32Array(512).fill(.2),32,16,{lossless:true});
      await original.flushDraft();const diskBefore=records.get(identity.id).revision;
      class Picture {set src(value){this.source=value;queueMicrotask(()=>this.onload());}get src(){return this.source;}}
      setup.Image=Picture;
      const realFetch=setup.fetch;let failSaves=true;
      const failing={...setup,fetch:async(url,options)=>{const body=JSON.parse(options.body);
        if(body.action==='save'&&failSaves)return {ok:false,status:500,json:async()=>({error:'Check free space'})};
        return realFetch(url,options);}};
      const session=canvasModule.create(failing);session.open();await session.flushDraft();
      session.state.field[5]=.95;session.state.labels.push({x:3,y:3,text:'Newest name',kind:'place'});
      session.saveDraft();await session.flushDraft();const newest=session.draftText();
      failSaves=false;
      const reopened=canvasModule.create(setup);reopened.open();await reopened.flushDraft();
      const saved=JSON.parse(records.get(identity.id).text);
      process.stdout.write(JSON.stringify({shows:reopened.draftText()===newest,
        labels:reopened.state.labels.map(label=>label.text),diskBefore,diskAfter:records.get(identity.id).revision,
        savedLabels:saved.labels.map(label=>label.text),reference:saved.reference,
        beforeTrace:typeof saved.drawing_before_trace,copies:saves.filter(row=>row.kind!=='draft').length,
        status:node('drawing-drafts-status').textContent}));
    """)
    assert result['shows'] and result['labels'] == ['Harbour', 'Newest name']
    # Saved over the older draft, keeping its reference and its original.
    assert result['diskAfter'] == result['diskBefore'] + 1
    assert result['savedLabels'] == ['Harbour', 'Newest name']
    assert result['reference'] == 'data:image/png;base64,AAAA' and result['beforeTrace'] == 'string'
    assert result['copies'] == 0 and 'saved' in result['status'].lower()


@pytest.mark.parametrize('failure', ['missing', 'transient'])
def test_a_missing_or_briefly_unreadable_disk_draft_is_not_a_conflict(failure):
    result = _run(RECOVERY + """
      const realFetch=setup.fetch;let failures=FAILURE==='transient'?1:0;
      if(FAILURE==='missing')records.clear();
      const notices=[];
      const flaky={...setup,notifySaveFailure:message=>notices.push(message),
        fetch:async(url,options)=>{const body=JSON.parse(options.body);
          if(body.action==='read'&&!records.has(body.id))
            return {ok:false,status:404,json:async()=>({error:'That drawing is no longer available'})};
          if(body.action==='read'&&failures>0){failures-=1;
            return {ok:false,status:500,json:async()=>({error:'Could not read'})};}
          return realFetch(url,options);}};
      const reopened=canvasModule.create(flaky);reopened.open();
      const savesBefore=saves.length;
      reopened.state.field[3]=.9;reopened.state.strokes+=1;reopened.saveDraft();
      const flushed=await reopened.flushDraft();
      const closed=await reopened.flushBeforeClose();
      const now=JSON.parse(stored.get('cartovox.worldCanvasDraft.identity'));
      process.stdout.write(JSON.stringify({flushed,closed,notices,newSaves:saves.length-savesBefore,
        height:canvasModule.deserializeDraft(records.get(now.id).text).field[3],expected:reopened.state.field[3],
        status:node('drawing-drafts-status').textContent}));
    """.replace('FAILURE', repr(failure)))
    assert result['flushed'] is True and result['closed'] is True and result['notices'] == []
    assert result['newSaves'] >= 1 and result['height'] == result['expected']
    assert 'another version' not in result['status']


def test_an_unreadable_disk_draft_is_kept_and_the_canvas_saves_beside_it():
    result = _run(RECOVERY + """
      const realFetch=setup.fetch;const held=disk.text;
      const broken={...setup,fetch:async(url,options)=>{const body=JSON.parse(options.body);
        if(body.action==='read')return {ok:false,status:500,json:async()=>({error:'Could not read'})};
        return realFetch(url,options);}};
      const reopened=canvasModule.create(broken);reopened.open();await reopened.flushDraft();
      reopened.state.field[3]=.9;reopened.state.strokes+=1;reopened.saveDraft();
      const flushed=await reopened.flushDraft();
      const now=JSON.parse(stored.get('cartovox.worldCanvasDraft.identity'));
      process.stdout.write(JSON.stringify({flushed,forked:now.id!==identity.id,untouched:records.get(identity.id).text===held,
        saved:Boolean(records.get(now.id)),notice:reopened.state.notice?.text||''}));
    """)
    assert result['flushed'] and result['forked'] and result['untouched'] and result['saved']
    assert 'Could not read saved drawings' in result['notice'] and 'separate draft' in result['notice']


def test_a_drawing_too_large_for_the_browser_keeps_undo_and_files_no_stale_copies():
    result = _run(RECOVERY.replace("const setup={...base,keptHistory,durableDrafts:true,",
        "let quota=Infinity;const small={...storage,setItem(key,value){"
        "if(key===canvasModule.DRAFT_KEY&&value.length>quota)throw Error('QuotaExceededError');stored.set(key,value);}};\n"
        "  const setup={...base,storage:small,keptHistory,durableDrafts:true,") + """
      quota=stored.get(canvasModule.DRAFT_KEY).length-1;
      const traced=canvasModule.create(setup);traced.open();await traced.flushDraft();
      traced.scatterContinents(31);traced.state.field[9]=.77;traced.saveDraft();await traced.flushDraft();
      const expected=traced.draftText(true);const cacheLeft=stored.has(canvasModule.DRAFT_KEY);
      const launches=[];
      for(let i=0;i<3;i++){
        const again=canvasModule.create(setup);again.open();await again.flushDraft();
        launches.push({exact:again.draftText(true)===expected,undo:again.state.history.length});
      }
      process.stdout.write(JSON.stringify({cacheLeft,launches,copies:saves.filter(row=>row.kind!=='draft').length}));
    """)
    assert result['cacheLeft'] is False
    assert all(launch['exact'] and launch['undo'] >= 1 for launch in result['launches'])
    assert result['copies'] == 0


def test_the_browser_copy_leaves_out_the_drawing_before_tracing():
    result = _run(RECOVERY + """
      s.drawingBeforeTrace=canvasModule.serializeDraft(new Float32Array(512).fill(.2),32,16,{lossless:true});
      process.stdout.write(JSON.stringify({browser:'drawing_before_trace' in JSON.parse(original.draftText()),
        disk:'drawing_before_trace' in JSON.parse(original.draftText(true))}));
    """)
    assert result == {'browser': False, 'disk': True}


@pytest.mark.parametrize('action', ['edit', 'replace', 'clear', 'dispose'])
def test_delayed_history_read_never_attaches_to_a_changed_or_disposed_drawing(action):
    mutations = {
        'edit': 'reopened.state.field[7]=.812345;reopened.state.activeOutline={points:[[1,2],[4,5]]};reopened.saveDraft();',
        'replace': 'reopened.restoreDraft(canvasModule.serializeDraft(new Float32Array(512).fill(.7),32,16));',
        'clear': 'await keptHistory.clear();',
        'dispose': 'reopened.dispose();',
    }
    result = _run(RECOVERY + """
      let release,entered;
      const blocked=new Promise(resolve=>release=resolve),taking=new Promise(resolve=>entered=resolve);
      const delayed={...keptHistory,take:async(...args)=>{const result=await keptHistory.take(...args);entered();await blocked;return result;}};
      const reopened=canvasModule.create({...setup,keptHistory:delayed});reopened.open();
      await taking;
      MUTATION
      const expected=reopened.state.field[7];const pending=reopened.state.activeOutline;
      release();await reopened.flushDraft();
      process.stdout.write(JSON.stringify({undo:reopened.state.history.length,redo:reopened.state.future.length,
        height:reopened.state.field[7],expected,pending:reopened.state.activeOutline,expectedPending:pending}));
    """.replace('MUTATION', mutations[action]))
    assert result['undo'] == result['redo'] == 0
    assert result['height'] == result['expected']
    assert result['pending'] == result['expectedPending']


def test_edits_during_pending_disk_read_fork_and_save_without_overwriting_disk():
    result = _run(RECOVERY + """
      let release;readGate=new Promise(resolve=>release=resolve);
      const heldDisk=disk.text;
      const reopened=canvasModule.create(setup);reopened.open();
      reopened.state.field[7]=.812345;reopened.state.activeOutline={points:[[1,2],[4,5]]};
      reopened.saveDraft();const expected=reopened.state.field[7];
      release();await reopened.flushDraft();
      const identityNow=JSON.parse(stored.get('cartovox.worldCanvasDraft.identity'));
      const saved=canvasModule.deserializeDraft(records.get(identityNow.id).text);
      process.stdout.write(JSON.stringify({originalUnchanged:records.get(identity.id).text===heldDisk,
        forked:identityNow.id!==identity.id,height:reopened.state.field[7],saved:saved.field[7],expected,
        pending:saved.pending.activeOutline,undo:reopened.state.history.length}));
    """)
    assert result['originalUnchanged'] and result['forked']
    assert result['height'] == result['saved'] == result['expected']
    assert result['pending']['points'] == [[1, 2], [4, 5]]
    assert result['undo'] == 0


@pytest.mark.parametrize('legacy', [False, True])
def test_disk_recovery_without_browser_cache_and_legacy_quantized_drafts(legacy):
    result = _run(RECOVERY + """
      if (LEGACY) {const value=JSON.parse(disk.text);delete value.field_float32;disk.text=JSON.stringify(value);}
      const expected=canvasModule.deserializeDraft(disk.text).field[7];
      stored.delete(canvasModule.DRAFT_KEY);
      const reopened=canvasModule.create(setup);reopened.open();await reopened.flushDraft();
      process.stdout.write(JSON.stringify({undo:reopened.state.history.length,redo:reopened.state.future.length,
        height:reopened.state.field[7],expected}));
    """.replace('LEGACY', 'true' if legacy else 'false'))
    assert result['undo'] == result['redo'] == 1
    assert result['height'] == result['expected']


def test_edits_while_reference_loads_are_saved_after_recovery_finishes():
    result = _run(RECOVERY + """
      s.trace={src:'data:image/png;base64,AAAA'};await original.flushDraft();
      await keptHistory.take('world-canvas:draft',undo.hashText(original.draftText()));
      let releaseImage,started;
      const loading=new Promise(resolve=>started=resolve);
      class DelayedImage {set src(value){this.source=value;releaseImage=()=>this.onload();started();}get src(){return this.source;}}
      stored.delete(canvasModule.DRAFT_KEY);
      const reopened=canvasModule.create({...setup,Image:DelayedImage});reopened.open();await loading;
      reopened.state.field[7]=.812345;reopened.state.activeOutline={points:[[1,2],[4,5]]};
      reopened.saveDraft();const expected=reopened.state.field[7];releaseImage();await reopened.flushDraft();
      const now=JSON.parse(stored.get('cartovox.worldCanvasDraft.identity'));
      const value=JSON.parse(records.get(now.id).text),saved=canvasModule.deserializeDraft(records.get(now.id).text);
      process.stdout.write(JSON.stringify({height:reopened.state.field[7],saved:saved.field[7],expected,
        pending:saved.pending.activeOutline,reference:value.reference,undo:reopened.state.history.length}));
    """)
    assert result['height'] == result['saved'] == result['expected']
    assert result['pending']['points'] == [[1, 2], [4, 5]]
    assert result['reference'] == 'data:image/png;base64,AAAA'
    assert result['undo'] == 0


def test_dispose_while_disk_read_is_pending_does_not_reopen_or_replace_canvas():
    result = _run(RECOVERY + """
      let release;readGate=new Promise(resolve=>release=resolve);
      const reopened=canvasModule.create(setup);reopened.open();
      const before=reopened.draftText(true);reopened.dispose();const savesBefore=saves.length;
      release();await new Promise(resolve=>setImmediate(resolve));
      process.stdout.write(JSON.stringify({open:reopened.state.open,unchanged:reopened.draftText(true)===before,
        savesBefore,savesAfter:saves.length,undo:reopened.state.history.length}));
    """)
    assert not result['open'] and result['unchanged']
    assert result['savesBefore'] == result['savesAfter']
    assert result['undo'] == 0

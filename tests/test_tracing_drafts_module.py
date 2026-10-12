"""Autosave ordering, failure visibility and validation before editor replacement."""
import json
import subprocess
from pathlib import Path

from tests.test_import_viewer_module import NODE, pytestmark


def run(script):
    module = Path(__file__).resolve().parents[1] / 'web/tracing-drafts.js'
    prelude = '''
      const nodes={};const handlers={};const calls=[];const downloads=[];const restored=[];
      const node=id=>nodes[id]||(nodes[id]={textContent:'',value:'',classList:{add(){},remove(){}},
        addEventListener(){},replaceChildren(){},append(){}});
      const doc={getElementById:node,querySelectorAll:()=>[],addEventListener(){},
        createElement:()=>({click(){downloads.push(this.download);}})};
      const win={crypto:{randomUUID:()=> '12345678-1234-1234-1234-123456789abc'},Blob,
        URL:{createObjectURL:blob=>{globalThis.downloadBlob=blob;return 'blob:local';},revokeObjectURL(){}},
        addEventListener:(name,fn)=>handlers[name]=fn};
      let draft={format:'cartovox-tracing-draft',version:1,name:'Coast.png',polygons:[],active:null,
        source_data_url:'data:image/png;base64,AAAA',land_mask_data_url:''};
      const getDraft=images=>{const result=JSON.parse(JSON.stringify(draft));
        if(!images){delete result.source_data_url;delete result.land_mask_data_url;}return result;};
      const base={document:doc,window:win,getDraft,setTimeout:()=>1,clearTimeout(){},
        restoreDraft:async value=>{restored.push(value);return true;}};
    '''
    code = f"const moduleApi=require({json.dumps(str(module))}); (async()=>{{{prelude}\n{script}\n}})().catch(e=>{{console.error(e);process.exitCode=1;}});"
    result = subprocess.run([NODE, '-e', code], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_edits_during_save_are_serialized_and_images_only_upload_once():
    result = run('''
      let release;let revision=0;
      const store=moduleApi.create({...base,fetch:async(url,opts)=>{
        calls.push(JSON.parse(opts.body));if(calls.length===1)await new Promise(r=>release=r);
        return {ok:true,json:async()=>({revision:++revision})};}});
      store.start();const saving=store.flush();
      draft.active={kind:'land',points:[[1,2]]};store.changed();release();await saving;
      process.stdout.write(JSON.stringify({calls,dirty:store.dirty(),status:node('tracing-draft-status').textContent}));
    ''')
    assert len(result['calls']) == 2
    assert result['calls'][0]['draft']['source_data_url']
    assert 'source_data_url' not in result['calls'][1]['draft']
    assert result['calls'][1]['revision'] == 1
    assert result['calls'][1]['draft']['active']['points'] == [[1, 2]]
    assert result['dirty'] is False
    assert result['status'] == 'Tracing draft saved on this device'


def test_failed_save_keeps_dirty_work_downloadable_and_warns_before_exit():
    result = run('''
      let failure=false;let revision=0;
      const store=moduleApi.create({...base,fetch:async(url,opts)=>{
        calls.push(JSON.parse(opts.body));return {ok:!failure,
          json:async()=>failure?{error:'Disk full'}:{revision:++revision}};}});
      store.init();store.start();await store.flush();
      draft.active={kind:'water',points:[[2,3],[4,5]]};failure=true;
      const failed=await store.flush();const dirty=store.dirty();
      const status=node('tracing-draft-status').textContent;
      store.download();const portable=JSON.parse(await globalThis.downloadBlob.text());
      let prevented=false;handlers.beforeunload({preventDefault(){prevented=true;}});
      await new Promise(r=>setImmediate(r));failure=false;await store.flush();
      process.stdout.write(JSON.stringify({failed,dirty,status,portable,downloads,prevented,recovered:!store.dirty()}));
    ''')
    assert result['failed'] is False and result['dirty'] is True
    assert 'Disk full' in result['status'] and 'not saved' in result['status']
    assert result['portable']['active']['points'] == [[2, 3], [4, 5]]
    assert result['portable']['source_data_url']
    assert result['downloads'] == ['Coast.cartovox-trace.json']
    assert result['prevented'] and result['recovered']


def test_invalid_file_never_replaces_current_editor_or_recovery_copy():
    result = run('''
      const store=moduleApi.create({...base,fetch:async()=>({ok:false,json:async()=>({error:'Invalid image'})})});
      const jsonBad=await store.loadFile({size:3,text:async()=>'{broken'});
      const invalid=await store.loadFile({size:99,text:async()=>JSON.stringify(draft)});
      const huge=await store.loadFile({size:moduleApi.MAX_BYTES+1,text:()=>{throw Error('must not read');}});
      process.stdout.write(JSON.stringify({jsonBad,invalid,huge,restored,message:node('tracing-drafts-message').textContent}));
    ''')
    assert not result['jsonBad'] and not result['invalid'] and not result['huge']
    assert result['restored'] == []
    assert 'unchanged' in result['message']


def test_editing_autosaves_without_pressing_save_now():
    result = run('''
      const timers=[];
      const store=moduleApi.create({...base,setTimeout:fn=>{timers.push(fn);return timers.length;},
        fetch:async(url,opts)=>{calls.push(JSON.parse(opts.body));return {ok:true,json:async()=>({revision:1})};}});
      store.start();draft.active={kind:'land',points:[[5,6],[7,8]]};store.changed();
      const scheduled=timers.length;timers.shift()();
      await new Promise(r=>setImmediate(r));
      process.stdout.write(JSON.stringify({scheduled,calls,dirty:store.dirty()}));
    ''')
    assert result['scheduled'] == 1
    assert result['calls'][0]['draft']['active']['points'] == [[5, 6], [7, 8]]
    assert result['dirty'] is False


def test_settle_gives_up_instead_of_spinning_forever():
    """`settle()` -- the store's exported `flush` -- recursed with no floor.

    `flush()` has a path that returns true without clearing it, and the two
    together are an unbounded async loop: the press that called it never
    returns, no error is thrown and no message is shown, which is exactly
    what a dead button looks like from the outside.

    Here every read of the draft differs from the last, so `dirty()` never
    clears and the old code would not have come back at all.
    """
    result = run('''
      let revision=0;let n=0;
      const store=moduleApi.create({...base,
        getDraft:images=>{const copy=JSON.parse(JSON.stringify(draft));
          copy.polygons=[{kind:'land',points:[[n++,0],[1,1],[0,1]]}];
          if(!images){delete copy.source_data_url;delete copy.land_mask_data_url;}
          return copy;},
        fetch:async(url,opts)=>{calls.push(JSON.parse(opts.body));
          return {ok:true,json:async()=>({revision:++revision})};}});
      store.init();store.start();
      const settled=await store.flush();   // exported name for settle()
      process.stdout.write(JSON.stringify({settled,saves:calls.length,
        status:node('tracing-draft-status').textContent}));
    ''')
    assert result["settled"] is False, "it has to come back, and say no"
    assert "Save draft file" in result["status"], (
        "giving up silently is the failure this replaces")
    # Bounded: it tried a handful of times, not thousands.
    assert 1 < result["saves"] <= 8, result["saves"]


def test_opening_a_draft_says_what_came_back_even_when_it_is_empty():
    """Load draft looked like a dead button: the draft it opened held nothing.

    Each opened draft now says what it brought back, and the list says what
    each draft holds before it is opened.
    """
    result = run('''
      const fetched=[];
      const store=moduleApi.create({...base,fetch:async(url,opts)=>{const body=JSON.parse(opts.body);
        fetched.push(body);
        return {ok:true,json:async()=>body.action==='validate'?{draft:body.draft}:{revision:1}};}});
      store.start();
      const painted={...draft,detection:{corrections_data_url:'data:image/png;base64,AA',samples:[{x:.1,y:.1,kind:'land'}]}};
      await store.flush();
      const listed=moduleApi.describe(moduleApi.contents(painted));
      // restore() is reached through Load draft and Load draft file.
      await store.loadFile({size:9,text:async()=>JSON.stringify(painted)});
      const said=node('tracing-draft-status').textContent;
      await store.loadFile({size:9,text:async()=>JSON.stringify(draft)});
      const empty=node('tracing-draft-status').textContent;
      process.stdout.write(JSON.stringify({listed,said,empty,
        outlines:moduleApi.describe({land:2,water:1,open:true})}));
    ''')
    assert result['listed'] == 'painted corrections, 1 detection mark'
    assert result['said'] == 'Opened Coast.png: painted corrections, 1 detection mark.'
    assert 'no outlines or corrections yet' in result['empty']
    assert result['outlines'] == '2 land and 1 water outlines, an unfinished outline'

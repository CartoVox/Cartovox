"""Exercise the draft panel's real buttons across a saved-world file swap."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest


NODE = shutil.which("node")
SCRIPT = Path(__file__).resolve().parents[1] / "web" / "rebuild-drafts.js"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("action", ["adopt", "restore-original"])
@pytest.mark.parametrize("outcome", ["success", "failure", "switch", "queued", "queued-failure", "queued-switch"])
def test_file_swap_pauses_tiles_until_reload_and_releases_on_every_exit(action, outcome):
    probe = r"""
      const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
      const [filename,action,outcome]=process.argv.slice(1);
      const queued=outcome.startsWith('queued');
      function element(id='') {
        return {id,children:[],dataset:{},textContent:'',open:true,listeners:{},
          classList:{add(){}},contains(){return false;},
          addEventListener(event,handler){this.listeners[event]=handler;},
          append(...items){for(const item of items)this.children.push(...(item.fragment?item.children:[item]));},
          replaceChildren(...items){this.children=[];this.append(...items);}};
      }
      const nodes=Object.fromEntries(['rebuild-drafts-panel','rebuild-draft-status',
        'rebuild-draft-list','btn-build-draft','btn-refresh-drafts'].map(id=>[id,element(id)]));
      const document={getElementById:id=>nodes[id],createElement:()=>element(),
        createDocumentFragment:()=>Object.assign(element(),{fragment:true})};
      const row={id:'draft',name:'Draft',created_at:1,status:action==='adopt'?'ready':'accepted',
        adopted:action==='restore-original',original_kept:true};
      const events=[];let paused=false,mutated=false,reloadStarted=false,finishReload;
      const reloadGate=new Promise(resolve=>{finishReload=resolve;});
      const window={mapEditor:{currentWorldId:'original'},
        AtlasHelpers:{trackWork:task=>task()},AtlasEditorBridge:{
          requestConfirmation:async()=>true,
          pauseMapDrawing(){assert.equal(paused,false);paused=true;events.push('pause');
            return ()=>{assert.equal(paused,true);paused=false;events.push('resume');};},
          async reloadWorld(world){assert.equal(world,'original');assert.equal(paused,true);
            reloadStarted=true;events.push('reload');await reloadGate;events.push('loaded');}}};
      async function fetch(url,options) {
        if(options.method==='GET') {
          assert.equal(options.body,undefined);
          assert.match(url,/\/rebuild-drafts$/);
          if(mutated){assert.equal(paused,true);events.push('refresh');}
          return {ok:true,json:async()=>({drafts:mutated && !queued?[]:[row]})};
        }
        assert.equal(options.method,'POST');
        const body=JSON.parse(options.body);
        assert.equal(body.action,action);assert.equal(paused,true,'tiles must stop before files swap');
        mutated=true;events.push('swap');
        if(outcome==='failure')throw Error('Controlled swap failure');
        if(queued)row.status='saving';
        return {ok:true,json:async()=>({status:queued?'queued':'accepted'})};
      }
      vm.runInNewContext(fs.readFileSync(filename,'utf8'),
        {window,document,fetch,AbortSignal,setTimeout:()=>1,clearTimeout:()=>{},console});
      function findButton(host,name) {
        if(host.textContent===name && host.listeners.click)return host;
        for(const child of host.children){const found=findButton(child,name);if(found)return found;}
      }
      (async()=>{
        await nodes['btn-refresh-drafts'].listeners.click();
        const control=findButton(nodes['rebuild-draft-list'],
          action==='adopt'?'Replace this world':'Put the original back');
        assert.ok(control);
        let settled=false;
        const operation=control.listeners.click({currentTarget:control}).then(()=>{settled=true;});
        await new Promise(resolve=>setImmediate(resolve));
        if(['success','switch'].includes(outcome)) {
          assert.equal(reloadStarted,true);assert.equal(settled,false,'handover must await the new catalogue');
          assert.equal(paused,true);
          if(outcome==='switch') {
            window.mapEditor.currentWorldId='another';window.AtlasRebuildDrafts.worldChanged();
            nodes['rebuild-draft-status'].textContent='Another world';
          }
          finishReload();
        }
        await operation;
        if(queued) {
          assert.equal(paused,true,'background replacement must retain the old-tile pause');
          nodes['rebuild-drafts-panel'].open=false;
          if(outcome==='queued-switch') {
            window.mapEditor.currentWorldId='another';window.AtlasRebuildDrafts.worldChanged();
            nodes['rebuild-draft-status'].textContent='Another world';
            assert.equal(reloadStarted,false);
          } else {
            row.status=outcome==='queued-failure'?'ready':'accepted';row.adopted=true;
            if(outcome==='queued-failure')row.error='Controlled background failure';
            const completion=nodes['btn-refresh-drafts'].listeners.click();
            await new Promise(resolve=>setImmediate(resolve));
            assert.equal(reloadStarted,outcome!=='queued-failure');
            if(outcome!=='queued-failure'){assert.equal(paused,true);finishReload();}
            await completion;
          }
        }
        assert.equal(paused,false);assert.equal(events.filter(e=>e==='resume').length,1);
        if(outcome==='success')assert.deepEqual(events,['pause','swap','reload','loaded','refresh','resume']);
        if(outcome==='failure')assert.match(nodes['rebuild-draft-status'].textContent,/Controlled swap failure/);
        if(outcome==='switch')assert.equal(nodes['rebuild-draft-status'].textContent,'Another world');
        if(outcome==='queued')assert.deepEqual(events,
          ['pause','swap','refresh','refresh','reload','loaded','resume']);
        if(outcome==='queued-failure')assert.match(nodes['rebuild-draft-status'].textContent,/Controlled background failure/);
        if(outcome==='queued-switch')assert.equal(nodes['rebuild-draft-status'].textContent,'Another world');
        console.log(JSON.stringify(events));
      })().catch(error=>{console.error(error);process.exitCode=1;});
    """
    result = subprocess.run(
        [NODE, "-e", probe, str(SCRIPT), action, outcome],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)[-1] == "resume"

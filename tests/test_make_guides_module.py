"""Guide handoffs must respect pending saves, changed worlds and cancellation."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='Node is required')


def run(body):
    script = r'''
    const assert = require('node:assert/strict');
    const guides = require(CONTROLLER);
    const nodes = new Map();
    const node = id => {
      if (!nodes.has(id)) nodes.set(id, {id, listeners:new Map(), dataset:{}, open:false,
        addEventListener(type, handler){this.listeners.set(type, handler);},
        removeEventListener(type){this.listeners.delete(type);},
        querySelectorAll(){return [];}, showModal(){this.open=true;}, close(){this.open=false;}, focus(){this.focused=true;}});
      return nodes.get(id);
    };
    const state = {activeWorldId:'one',activeWorldData:{name:'First'}};
    let flush=async()=>true, opening=async()=>{};
    const targets=[];
    const controller=guides.create({document:{getElementById:node},state,escapeHtml:String,
      flush:()=>flush(), openTarget:async(...args)=>{targets.push(args.slice(0,2));await opening(args[2]);}});
    controller.init();controller.open();
    const follow = action => node('make-guides').listeners.get('click')({target:{closest:selector=>
      selector==='[data-make-action]'?{dataset:{makeAction:action}}:null}});
    '''.replace('CONTROLLER', json.dumps(str(ROOT / 'web/make-guides.js')))
    result = subprocess.run([NODE,'-e',script+'\n(async()=>{'+body+'})().catch(error=>{console.error(error);process.exit(1);});'],
                            text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_failed_flush_keeps_guide_open_and_does_not_navigate():
    run('''flush=async()=>false;await follow('region-pick');
      assert.equal(targets.length,0);assert.equal(node('make-guides').open,true);
      assert.match(node('make-notice').textContent,/resolve the open draft/);
      flush=async()=>true;await follow('region-pick');
      assert.deepEqual(targets,[['region-pick','one']]);assert.equal(node('make-guides').open,false);''')


@pytest.mark.parametrize('change', ['close', 'world', 'reopen'])
def test_late_flush_cannot_follow_an_obsolete_guide(change):
    run('''let finish;flush=()=>new Promise(resolve=>{finish=resolve;});
      const pending=follow('chapter-map');CHANGE
      finish(true);await pending;assert.equal(targets.length,0);
    '''.replace('CHANGE', {
        'close':"controller.close();assert.equal(node('make-open').focused,true);",
        'world':"state.activeWorldId='two';",
        'reopen':"controller.close();state.activeWorldId='two';controller.open();",
    }[change]))


def test_single_handoff_failure_retries_and_lifecycle_removes_handlers():
    run('''let finish;flush=()=>new Promise(resolve=>{finish=resolve;});
      const pending=follow('artwork-export');await follow('region-pick');
      opening=async()=>{throw Error('Could not load the editor');};finish(true);await pending;
      assert.equal(targets.length,1);assert.equal(node('make-guides').open,true);
      assert.match(node('make-notice').textContent,/Could not load/);
      opening=async()=>{};flush=async()=>true;await follow('artwork-export');assert.equal(targets.length,2);
      controller.dispose();controller.dispose();assert.ok([...nodes.values()].every(row=>row.listeners.size===0));''')


def test_newer_navigation_is_not_interrupted_by_a_late_handoff():
    run('''opening=async()=>{const error=Error('Superseded');error.name='AbortError';throw error;};
      await follow('artwork-look');assert.equal(node('make-guides').open,false);''')


def test_reopening_make_invalidates_an_inflight_workspace_handoff():
    run('''opening=async isCurrent=>{
      assert.equal(isCurrent(),true);controller.open();assert.equal(isCurrent(),false);
      const error=Error('Superseded');error.name='AbortError';throw error;
    };await follow('chapter-map');assert.equal(node('make-guides').open,true);
      assert.equal(node('make-notice').textContent,'');''')


@pytest.mark.parametrize('stage', ['assets', 'book'])
@pytest.mark.parametrize('change', ['world', 'workspace', 'guide'])
def test_delayed_workspace_loading_cannot_steal_newer_navigation(stage, change):
    script = r'''
    const assert = require('node:assert/strict');
    const composition = require(CONTROLLER);
    global.document = {getElementById(){throw Error('Obsolete handoff touched the UI');}};
    global.window = {AtlasMakeGuides:{create:options=>options}};
    const state = {activeWorldId:'one', primaryNavigationRevision:0};
    let finish, entered;
    const started = new Promise(resolve=>{entered=resolve;});
    const delayed = () => {entered();return new Promise(resolve=>{finish=resolve;});};
    const services = {workspaceAssets:{ensure:STAGE==='assets'?delayed:async()=>{}},
      manuscriptDomain:{load:STAGE==='book'?delayed:async()=>({books:[]})}};
    const actions = {switchTab(){throw Error('Obsolete handoff switched workspace');}};
    (async()=>{
      const guide=composition.create({state,services,actions}).composeMakeGuidesDomain();
      let valid=true;
      const pending=guide.openTarget('chapter-map','one',()=>valid);
      const rejected=assert.rejects(pending,{name:'AbortError'});
      await started;
      if (CHANGE==='world') state.activeWorldId='two';
      else if (CHANGE==='workspace') state.primaryNavigationRevision++;
      else valid=false;
      finish({books:[]});await rejected;
    })().catch(error=>{console.error(error);process.exit(1);});
    '''.replace('CONTROLLER', json.dumps(str(ROOT/'web/app-make-guides.js')))
    script = script.replace('STAGE',json.dumps(stage)).replace('CHANGE',json.dumps(change))
    result = subprocess.run([NODE,'-e',script],text=True,capture_output=True,timeout=20)
    assert result.returncode == 0, result.stderr

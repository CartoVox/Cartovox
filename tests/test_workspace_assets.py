"""Ordered workspace loading preserves retries and controller ownership."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
HARNESS = """
const source = (name, group) => ({dataset:{workspaceAsset:group},getAttribute:() => name});
const sources = [source('first.js','write'), source('second.js','write'), source('world.js','world')];
const appended = [], live = [], preloaded = [], hints = [];
const doc = {baseURI:'http://localhost:1234/', querySelectorAll:() => sources,
  createElement:() => ({remove(){this.removed=true;}}),
  head:{appendChild(tag){
    if (tag.rel === 'preload') { preloaded.push(new URL(tag.href).pathname); hints.push(tag); return; }
    appended.push(new URL(tag.src).pathname); live.push(tag);}}};
const assets = library.create({document:doc,tabGroups:{manuscript:'write'}});
const tick = () => new Promise(resolve => setImmediate(resolve));
"""


def run(script):
    source = f"const library = require({json.dumps(str(ROOT / 'web/workspace-assets.js'))});\n" + HARNESS
    source += f"\n(async () => {{ {script} }})().then(result => process.stdout.write(JSON.stringify(result)));"
    done = subprocess.run([NODE, '-e', source], capture_output=True, text=True, timeout=10)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_dependencies_and_simultaneous_loads_initialize_once():
    result = run("""
      let made=0, initialized=0;
      const controller=assets.defer('write',()=>{made++; return {init(){initialized++;}, load:x=>x+1};});
      controller.init();
      const first=controller.load(4), second=controller.load(8);
      const before={made,initialized,appended:[...appended]};
      live[0].onload(); await tick();
      const middle=[...appended]; live[1].onload();
      return {before,middle,results:await Promise.all([first,second]),made,initialized,
        loaded:assets.isLoaded('write'),ready:assets.prepareTab('manuscript')};
    """)
    assert result == {'before': {'made':0, 'initialized':0, 'appended':['/first.js']},
                      'middle':['/first.js','/second.js'], 'results':[5,9],
                      'made':1,'initialized':1,'loaded':True,'ready':None}


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_failed_load_retries_only_missing_assets():
    result=run("""
      const first=assets.ensure('write').catch(error=>error.message);
      live[0].onload(); await tick(); live[1].onerror(); await tick(); live[2].onerror();
      const failure=await first;
      const second=assets.ensure('write'); await tick();
      live[3].onload(); await second;
      return {failure,appended,removed:live[1].removed,loaded:assets.isLoaded('write')};
    """)
    assert 'retry' in result['failure']
    assert result['appended'] == ['/first.js','/second.js','/second.js','/second.js']
    assert result['removed'] and result['loaded']


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_one_dropped_script_is_asked_for_again_before_the_workspace_fails():
    """One dropped answer among Manuscript's files stopped the workspace and
    asked the reader to open it again."""
    result=run("""
      const opening=assets.ensure('write');
      live[0].onload(); await tick(); live[1].onerror(); await tick();
      const retried=live[2].src; live[2].onload(); await opening;
      return {appended, retried:new URL(retried).search, loaded:assets.isLoaded('write')};
    """)
    assert result == {'appended': ['/first.js', '/second.js', '/second.js'],
                      'retried': '?retry=1', 'loaded': True}


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_passive_flush_and_view_do_not_start_an_unopened_workspace():
    result=run("""
      let made=0;
      const controller=assets.defer('write',()=>{made++;return {init(){},view:{book:'loaded'},flush:()=>false};},
        {view:{book:null},flush:()=>Promise.resolve(true)});
      controller.init();
      const before={view:controller.view,flushed:await controller.flush(),made,appended:[...appended]};
      const ready=controller.ensure(); live[0].onload(); await tick(); live[1].onload(); await ready;
      return {before,view:controller.view,flushed:await controller.flush(),made};
    """)
    assert result == {'before':{'view':{'book':None},'flushed':True,'made':0,'appended':[]},
                      'view':{'book':'loaded'},'flushed':False,'made':1}


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_foreign_assets_are_rejected_without_a_request():
    result=run("""
      sources.splice(0,sources.length,source('https://elsewhere.invalid/code.js','write'));
      const error=await assets.ensure('write').catch(error=>error.message);
      return {error,appended,loaded:assets.isLoaded('write')};
    """)
    assert 'belong to this application' in result['error']
    assert result['appended'] == [] and not result['loaded']


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_shared_dependency_loads_once_before_both_workspaces():
    result = run("""
      sources.unshift(source('three.js','planet'));
      const shared=library.create({document:doc,
        dependencies:{world:['planet'],write:['planet']}});
      const first=shared.ensure('world'), second=shared.ensure('write');
      const before=[...appended];live[0].onload();await tick();
      const after=[...appended];
      live[1].onload();live[2].onload();await tick();live[3].onload();
      await Promise.all([first,second]);
      return {before,after,appended,world:shared.isLoaded('world'),write:shared.isLoaded('write')};
    """)
    assert result == {'before':['/three.js'],
                      'after':['/three.js','/world.js','/first.js'],
                      'appended':['/three.js','/world.js','/first.js','/second.js'],
                      'world':True,'write':True}


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_async_initialization_waits_for_dom_and_late_first_use_still_initializes():
    result = run("""
      const listeners={},readyDoc={...doc,readyState:'interactive',
        addEventListener:(name,callback)=>{listeners[name]=callback;}};
      const late=library.create({document:readyDoc});let made=0;
      late.register('empty',async()=>{await late.ready();made++;});
      const pending=late.ensure('empty');await tick();
      const before={made,loaded:late.isLoaded('empty')};
      listeners.DOMContentLoaded();await pending;
      late.register('later',async()=>{await late.ready();made++;});
      await late.ensure('later');
      return {before,made,loaded:late.isLoaded('empty'),later:late.isLoaded('later')};
    """)
    assert result == {'before':{'made':0,'loaded':False},'made':2,'loaded':True,'later':True}


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_initializer_failure_can_retry_without_refetching_successful_assets():
    result = run("""
      let attempts=0,made=0;
      assets.register('write',async()=>{if(++attempts===1)throw new Error('initializer failed');});
      assets.defer('write',()=>{made++;return {};});
      const pending=assets.ensure('write').catch(error=>error.message);
      live[0].onload();await tick();live[1].onload();const error=await pending;
      const before={made,loaded:assets.isLoaded('write')};
      await assets.ensure('write');
      return {error,before,made,attempts,appended,loaded:assets.isLoaded('write')};
    """)
    assert result == {'error':'initializer failed','before':{'made':0,'loaded':False},
                      'made':1,'attempts':2,'appended':['/first.js','/second.js'],'loaded':True}


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_deferred_init_keeps_its_dom_mount_argument():
    result=run("""
      const mounted=[];
      const controller=assets.defer('write',()=>({init:host=>mounted.push(host.id)}));
      controller.init({id:'chapter'});
      const pending=controller.ensure();live[0].onload();await tick();live[1].onload();await pending;
      controller.init({id:'article'});
      return mounted;
    """)
    assert result == ['chapter','article']


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_a_workspace_asks_for_every_script_at_once_and_runs_them_in_order():
    result = run("""
      const ready = assets.ensure('write');
      const before = {preloaded:[...preloaded], appended:[...appended]};
      live[0].onload(); await tick(); live[1].onload(); await ready;
      assets.ensure('write');
      return {before, preloaded, appended};
    """)
    # Both downloads start before the first script has run; the scripts are
    # still added one at a time, and nothing is asked for twice.
    assert result['before'] == {'preloaded': ['/first.js', '/second.js'], 'appended': ['/first.js']}
    assert result['preloaded'] == ['/first.js', '/second.js']
    assert result['appended'] == ['/first.js', '/second.js']


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_a_large_workspace_asks_only_a_few_scripts_ahead_of_the_one_running():
    """Create asked for its sixty-odd scripts at once and the browser warned
    of forty of them as preloaded but not used: eight are asked for ahead."""
    result = run("""
      sources.splice(0, sources.length, ...Array.from({length: 12}, (_, i) => source(`s${i}.js`, 'create')));
      const ready = assets.ensure('create');
      const before = [...preloaded];
      for (let i = 0; i < 12; i += 1) { live[i].onload(); await tick(); }
      await ready;
      return {before, preloaded, appended};
    """)
    assert result['before'] == [f'/s{i}.js' for i in range(8)]
    assert result['preloaded'] == result['appended'] == [f'/s{i}.js' for i in range(12)]


@pytest.mark.skipif(not NODE, reason='node is required for workspace loader checks')
def test_explicit_preparation_queues_ordered_scripts_after_all_downloads_succeed():
    result = run("""
      const pending = assets.prepareGroup('write');
      hints[1].onload(); await tick();
      const before = [...appended];
      hints[0].onload(); await tick();
      const ordered = live.every(tag => tag.async === false);
      const during = [...appended];
      live.forEach(tag => tag.onload());
      await pending;
      return {before, during, ordered, loaded: assets.isLoaded('write')};
    """)
    assert result == {'before': [], 'during': ['/first.js', '/second.js'],
                      'ordered': True, 'loaded': True}

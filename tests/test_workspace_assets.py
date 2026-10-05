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
const appended = [], live = [];
const doc = {baseURI:'http://localhost:1234/', querySelectorAll:() => sources,
  createElement:() => ({remove(){this.removed=true;}}),
  head:{appendChild(tag){appended.push(new URL(tag.src).pathname); live.push(tag);}}};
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
      live[0].onload(); await tick(); live[1].onerror();
      const failure=await first;
      const second=assets.ensure('write'); await tick();
      live[2].onload(); await second;
      return {failure,appended,removed:live[1].removed,loaded:assets.isLoaded('write')};
    """)
    assert 'retry' in result['failure']
    assert result['appended'] == ['/first.js','/second.js','/second.js']
    assert result['removed'] and result['loaded']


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

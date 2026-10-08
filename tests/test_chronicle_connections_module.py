"""Connections never paint another world's response or swallow action errors."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which('node')
MODULE = Path(__file__).resolve().parents[1] / 'web' / 'chronicle-connections.js'
pytestmark = pytest.mark.skipif(not NODE, reason='node is required')


def run(body):
    source = r"""
    const state = {activeWorldId:'world-a', historicalMapData:{branch_id:'canon'}};
    const nodes = new Map(), events = {};
    const node = name => {
      if (!nodes.has(name)) nodes.set(name, {value:'cities:C1', textContent:'', focus(){this.focused=true;}});
      return nodes.get(name);
    };
    const host = {hidden:true,innerHTML:'',querySelector:node, scrollIntoView(){},
      addEventListener(type, fn){events[type]=fn;}, removeEventListener(type){delete events[type];}};
    const opener = {isConnected:true,closest(){return true;},focus(){this.focused=true;}};
    const doc = {getElementById:()=>host,activeElement:opener};
    const result = {event:{id:'event-a',title:'The charter',geometry:{}},
      branch:{id:'canon',title:'Canon'}, era:{title:'Founding'},year:20,history:{},
      places:[{id:'cities:C1',name:'Highport',relation:'Named in this event',can_start:true}],scenes:[]};
    const ctx = {document:doc,state,escapeHtml:String,provenance:()=>({label:'Canon'}),
      fetch:async()=>({ok:true,json:async()=>result})};
    """
    completed = subprocess.run([NODE, '-e', f"const moduleApi=require({json.dumps(str(MODULE))});\n"
        + source + '\n(async()=>{' + body + '})().then(x=>process.stdout.write(JSON.stringify(x)));'],
        capture_output=True, text=True, check=True, timeout=30)
    return json.loads(completed.stdout)


def test_late_response_after_world_change_is_discarded():
    out = run("""
      let resolve;
      ctx.fetch = () => new Promise(done => {resolve=done;});
      const c=moduleApi.create(ctx);c.init();
      const request=c.open('event-a');
      state.activeWorldId='world-b'; c.reconcile();
      resolve({ok:true,json:async()=>result});
      return {opened:await request,hidden:host.hidden,html:host.innerHTML};
    """)
    assert out == {'opened': False, 'hidden': True, 'html': ''}


def test_action_failure_remains_visible_and_escape_restores_the_opener():
    out = run("""
      ctx.onWrite=async()=>{throw Error('The chapter changed; review its destination.');};
      const c=moduleApi.create(ctx);c.init();await c.open('event-a');
      await events.click({target:{closest:selector=>selector==='[data-connection-write]'}});
      const status=node('#chronicle-connection-status').textContent;
      events.keydown({key:'Escape',preventDefault(){},stopPropagation(){}});
      c.dispose();
      return {status,hidden:host.hidden,focused:opener.focused,listeners:Object.keys(events)};
    """)
    assert out == {'status': 'The chapter changed; review its destination.', 'hidden': True,
                   'focused': True, 'listeners': []}

"""Exercise the real animation controller's job ownership and recovery."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

NODE = shutil.which('node')
WEB = Path(__file__).resolve().parents[1] / 'web'
pytestmark = pytest.mark.skipif(not NODE, reason='node is required')

HARNESS = """
const nodes = Object.fromEntries(['format','width','frames','fps','start','stop','status','download','info'].map(name=>[name,{
  value: {format:'gif',width:'640',frames:'4',fps:'6'}[name], hidden:false, disabled:false,
  handlers: {}, textContent:'', href:'',
  addEventListener(type,handler){this.handlers[type]=handler;},
  removeEventListener(type){delete this.handlers[type];}
}]));
const root = {open:true, handlers:{}, querySelector: selector=>nodes[selector.match(/data-animation-(.+)\\]/)[1]],
  addEventListener(type,handler){this.handlers[type]=handler;},removeEventListener(type){delete this.handlers[type];}};
const values = new Map(), timers = new Map(), calls = [];
let source = {kind:'weather-year',world_id:'world_a',layer:'rain',ice:true};
let answer = {status:'queued',cancellable:true};
const id='animation_'+'1'.repeat(32);
const request=async(url,options)=>{
 calls.push({url,body:options?.body ? JSON.parse(options.body):null});
 return {ok:true,json:async()=>url==='/api/animations'?{world_id:id}:url==='/api/generate/cancel'?{cancelled:true}:answer};
};
const environment = {document:{getElementById:()=>root}, id:'weather-animation-export', source:()=>source,
  storage:{getItem:key=>values.get(key),setItem:(key,value)=>values.set(key,value)},fetch:request,
  setTimeout:callback=>{timers.set(1,callback);return 1;},clearTimeout:key=>timers.delete(key)};
"""


def run(body):
    script = f"const Animations=require({json.dumps(str(WEB / 'animation-exports.js'))});\n" + HARNESS
    script += "\n(async()=>{" + body + "})().then(value=>process.stdout.write(JSON.stringify(value)));"
    result = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_start_captures_options_stop_is_exact_and_verified_download_is_recoverable():
    result = run("""
      const controller=Animations.create(environment);controller.init();controller.init();
      await controller.start();
      const captured=calls.find(row=>row.url==='/api/animations').body;
      const queued={text:nodes.status.textContent,disabled:nodes.start.disabled,timers:timers.size};
      await controller.stop();
      answer={status:'completed',outputs:{animation:'/api/animations/download?id='+id+'&file=animation.gif',
       animation_info:'/api/animations/download?id='+id+'&file=animation.json',frames:4,codec:'gif'}};
      await timers.get(1)();
      const ready={href:nodes.download.href,hidden:nodes.download.hidden,text:nodes.status.textContent};
      controller.dispose();controller.dispose();
      const disposed={timers:timers.size,listeners:Object.values(nodes).reduce((n,node)=>n+Object.keys(node.handlers).length,0)+Object.keys(root.handlers).length};
      answer={status:'idle'};const restored=Animations.create(environment);restored.init();
      await new Promise(resolve=>setImmediate(resolve));
      const recovery=nodes.download.href,recovered=nodes.status.textContent;restored.dispose();
      return {captured,queued,ready,disposed,recovery,recovered,cancel:calls.find(row=>row.url==='/api/generate/cancel').body};
    """)
    assert result['captured'] == {'kind': 'weather-year', 'world_id': 'world_a', 'layer': 'rain',
                                  'ice': True, 'format': 'gif', 'width': 640, 'frames': 4, 'fps': 6}
    assert result['queued'] == {'text': 'Queued; starts when other work finishes.', 'disabled': True, 'timers': 1}
    assert result['disposed'] == {'timers': 0, 'listeners': 0}
    assert result['cancel']['world_id'] == 'animation_' + '1' * 32
    assert result['ready']['hidden'] is False and result['ready']['text'] == 'Ready · 4 frames'
    assert result['recovery'] == result['ready']['href']
    assert result['recovered'] == 'Saved animation recovered.'


def test_late_start_from_another_world_cannot_publish_a_link_or_keep_controls_busy():
    result = run("""
      let resolve;
      environment.fetch=async()=>{await new Promise(done=>resolve=done);return {ok:true,json:async()=>({world_id:id})};};
      const controller=Animations.create(environment);controller.init();
      const pending=controller.start(); source={...source,world_id:'world_b'};resolve();await pending;
      const result={hidden:nodes.download.hidden,href:nodes.download.href,disabled:nodes.start.disabled,timers:timers.size};
      controller.dispose();return result;
    """)
    assert result == {'hidden': True, 'href': '', 'disabled': False, 'timers': 0}


@pytest.mark.parametrize('job', [
    {'status': 'idle'},
    {'status': 'failed', 'error': 'Saved seasons are missing.'},
    {'status': 'cancelled', 'current_step': 'Stopped; previous exports are kept.'},
    {'status': 'completed', 'outputs': {'animation': 'https://example.test/untrusted.mp4'}},
])
def test_failure_cancel_and_bad_download_allow_retry_without_a_link(job):
    result = run("answer=" + json.dumps(job) + ";" + """
      const controller=Animations.create(environment);controller.init();await controller.start();
      const result={hidden:nodes.download.hidden,disabled:nodes.start.disabled,text:nodes.status.textContent};
      controller.dispose();return result;
    """)
    assert result['hidden'] is True and result['disabled'] is False
    assert result['text']

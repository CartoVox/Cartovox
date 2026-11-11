"""Oblique requests own their dialog, world, settings and downloadable picture."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

MODULE = Path(__file__).resolve().parents[1] / 'web/render-oblique.js'
pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='node is required')


def run(body):
    fixture = r"""
    const nodes = new Map(), calls = [], revoked = [], shown = [], deferred = [];
    const node = name => {
      if (!nodes.has(name)) nodes.set(name, {value:'', hidden:false, disabled:false,
        open:false, textContent:'', handlers:{}, isConnected:true,
        addEventListener(type, fn){this.handlers[type]=fn;},
        removeEventListener(type){delete this.handlers[type];},
        setAttribute(){}, removeAttribute(name){delete this[name];},
        focus(){focused=name;}, showModal(){this.open=true;}, close(){this.open=false;},
      });
      return nodes.get(name);
    };
    let focused='', delayed=false, fail=false, urlCount=0;
    const state={activeWorldId:'world-a'};
    const request=async (url, options={})=>{
      calls.push({url,body:options.body?JSON.parse(options.body):null});
      if (options.method==='POST') {
        if (delayed) await new Promise(resolve=>deferred.push(resolve));
        return {ok:!fail,json:async()=>fail?{error:'Could not draw'}:{size:{width:64,height:32},statement:'Camera details'}};
      }
      return {ok:true,blob:async()=>({})};
    };
    const controller=api.create({document:{getElementById:id=>node(id.replace('oblique-',''))},
      state,fetch:request,showOnMap:(...args)=>shown.push(args),
      URL:{createObjectURL:()=>`blob:${++urlCount}`,revokeObjectURL:value=>revoked.push(value)}});
    controller.init();
    const entry={name:'Painted coast',tiltable:true};
    const opener={isConnected:true,focus(){focused='opener';}};
    const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();};
    """
    script = f"const api=require({json.dumps(str(MODULE))});\n(async()=>{{{fixture}\n{body}\n}})().then(value=>process.stdout.write(JSON.stringify(value))).catch(error=>{{console.error(error);process.exit(1);}});"
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_settings_change_invalidates_download_and_actual_request_uses_selected_camera():
    result = run("""
      await controller.open(entry,opener);
      node('height').value='2.5';node('pitch').value='42';node('shade').value='65';
      node('height').handlers.input();
      const stale={hidden:node('download').hidden,disabled:node('map').disabled};
      await node('update').handlers.click();
      const drawn={src:node('image').src,hidden:node('download').hidden};
      node('map').handlers.click();
      return {stale,drawn,calls,shown,revoked,open:node('dialog').open};
    """)
    assert result['stale'] == {'hidden': True, 'disabled': True}
    assert result['drawn'] == {'src': 'blob:2', 'hidden': False}
    assert result['calls'][2]['body'] == {
        'name': 'Painted coast', 'pitch': 42, 'relief': .55, 'shade': .35}
    assert result['shown'][0][2] == 'world-a'
    assert result['revoked'] == ['blob:1', 'blob:2']
    assert not result['open']


@pytest.mark.parametrize('change', ["node('close').handlers.click();", "state.activeWorldId='world-b';", "controller.dispose();"])
def test_late_response_cannot_reopen_closed_or_replaced_work(change):
    result = run("""
      delayed=true;const draw=controller.open(entry,opener);await flush();
    """ + change + """
      deferred.shift()();await draw;
      return {calls,shown,src:node('image').src||null};
    """)
    assert len(result['calls']) == 1  # no image read after the owner went away
    assert not result['shown']
    assert result['src'] is None


def test_reopening_serializes_draws_and_remembers_each_bundles_settings():
    result = run("""
      delayed=true;const first=controller.open(entry,opener);await flush();
      node('height').value='3';node('height').handlers.input();
      node('close').handlers.click();
      const second=controller.open(entry,opener);await flush();
      const before=calls.length;deferred.shift()();await first;await flush();
      deferred.shift()();await second;
      return {before,calls,height:node('height').value,src:node('image').src};
    """)
    assert result['before'] == 1
    assert result['calls'][1]['body']['relief'] == pytest.approx(.66)
    assert result['height'] == 3
    assert result['src'] == 'blob:1'


def test_failed_request_can_retry_and_reset_does_not_reuse_old_preview():
    result = run("""
      fail=true;await controller.open(entry,opener);
      const error=node('status').textContent,disabled=node('update').disabled;
      fail=false;node('height').value='2';node('height').handlers.input();
      await node('update').handlers.click();node('reset').handlers.click();
      return {error,disabled,hidden:node('download').hidden,height:node('height').value};
    """)
    assert 'Could not draw' in result['error']
    assert result['disabled'] is False
    assert result['hidden'] is True
    assert result['height'] == 1


def test_names_stand_upright_only_when_asked_and_the_choice_is_remembered():
    result = run("""
      await controller.open(entry,opener);
      const lying=calls[0].body;
      node('upright').checked=true;node('upright').handlers.change();
      const stale={hidden:node('download').hidden,disabled:node('map').disabled};
      await node('update').handlers.click();
      const standing=calls[2].body;
      node('close').handlers.click();node('upright').checked=false;
      await controller.open(entry,opener);
      const remembered=node('upright').checked;
      node('reset').handlers.click();
      return {lying,standing,stale,remembered,reset:node('upright').checked};
    """)
    assert 'upright_labels' not in result['lying']
    assert result['standing']['upright_labels'] is True
    assert result['stale'] == {'hidden': True, 'disabled': True}
    assert result['remembered'] is True
    assert result['reset'] is False

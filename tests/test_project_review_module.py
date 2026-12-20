"""Review snapshots and handoffs must respect worlds, pending saves and failures."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

NODE = shutil.which('node')
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not NODE, reason='Node is required')


def run(body):
    script = '''
      const assert=require('assert/strict');
      const {create}=require(CONTROLLER), model=require(MODEL);
      const nodes=new Map();
      const node=id=>{
        if(!nodes.has(id)) nodes.set(id,{id,disabled:false,hidden:false,value:'',innerHTML:'',textContent:'',open:false,
          listeners:new Map(),attrs:new Map(),addEventListener(type,fn){this.listeners.set(type,fn);},
          removeEventListener(type){this.listeners.delete(type);}, focus(){this.focused=true;},
          showModal(){this.open=true;},close(){this.open=false;},setAttribute(k,v){this.attrs.set(k,v);}});
        return nodes.get(id);
      };
      const state={activeWorldId:'one',activeWorldData:{name:'First'}};
      let request, flush=async()=>true, targets=[];
      const ok=value=>({ok:true,json:async()=>value});
      const fixture=url=>url.endsWith('/plates') ? {atlas_freshness_by_lettering:{named:{plates:[]},unlabelled:{plates:[]}}}
        : url.endsWith('/names') ? {registry:{records:[]}} : url.endsWith('/manuscript') ? {books:[]}
        : url.endsWith('/climate-plausibility') ? {checks:[]}
        : {lore:{author_questions:[{id:'q1',question:'Who rules?'}]}};
      const controller=create({document:{getElementById:node},state,model,fetch:(...args)=>request(...args),
        escapeHtml:String,flush:()=>flush(),openTarget:async(...args)=>targets.push(args)});
      controller.init();controller.init();
      const showQuestions=()=>node('review-sources').listeners.get('click')({target:{closest:()=>({dataset:{reviewSource:'questions'}})}});
      const follow=()=>node('review-results').listeners.get('click')({target:{closest:()=>({dataset:{reviewItem:JSON.stringify(['questions',{id:'q1'}])}})}});
    '''.replace('CONTROLLER', json.dumps(str(ROOT / 'web/project-review.js'))).replace('MODEL', json.dumps(str(ROOT / 'web/project-review-model.js')))
    result = subprocess.run([NODE, '-e', script + '\n(async()=>{\n' + body + '\n})().catch(e=>{console.error(e);process.exit(1);});'], text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_old_world_results_cannot_replace_the_reopened_review():
    run('''
      const pending=[];request=()=>new Promise(resolve=>pending.push(resolve));
      const first=controller.open(); await Promise.resolve();
      node('review-close').listeners.get('click')();state.activeWorldId='two';state.activeWorldData={name:'Second'};
      request=async url=>ok(fixture(url));await controller.open();
      for(const resolve of pending) resolve(ok({}));await first;
      assert.equal(node('review-world').textContent,'Second');
      assert.doesNotMatch(node('review-results').innerHTML,/Who rules/);
      showQuestions();assert.match(node('review-results').innerHTML,/Who rules/);
      assert.equal(node('review-source-naming-count').textContent,'0 items');
      node('project-review').listeners.get('cancel')({preventDefault(){}});
      assert.equal(node('review-open').focused,true);
      controller.dispose();controller.dispose();assert.ok([...nodes.values()].every(row=>row.listeners.size===0));
    ''')


def test_failed_source_is_visible_and_flush_failure_blocks_only_continuity_and_navigation():
    run('''
      request=async url=>url.endsWith('/names') ? {ok:false,json:async()=>({error:'Registry unavailable'})} : ok(fixture(url));
      flush=async()=>false;await controller.open();
      assert.match(node('review-coverage').innerHTML,/Registry unavailable/);
      assert.match(node('review-coverage').innerHTML,/resolve the open manuscript/);
      assert.doesNotMatch(node('review-results').innerHTML,/Who rules/);
      showQuestions();assert.match(node('review-results').innerHTML,/Who rules/);
      await follow();assert.equal(targets.length,0);assert.equal(node('project-review').open,true);
      assert.match(node('review-notice').textContent,/resolve the open manuscript/);
      assert.equal(node('review-reload').disabled,false);
    ''')


def test_closing_while_flush_is_pending_cancels_the_handoff():
    run('''
      request=async url=>ok(fixture(url));await controller.open();
      showQuestions();let finish;flush=()=>new Promise(resolve=>{finish=resolve;});const handoff=follow();
      node('review-close').listeners.get('click')();finish(true);await handoff;
      assert.equal(targets.length,0);assert.equal(node('project-review').open,false);
    ''')


def test_book_failures_leave_other_books_visible_and_checks_have_bounded_concurrency():
    run('''
      let active=0,maximum=0;
      request=async url=>{
        if(url.endsWith('/manuscript')) return ok({books:[{id:'a',title:'A'},{id:'b',title:'B'},{id:'c',title:'C'}],unavailable_books:[{id:'Damaged',reason:'Cannot read metadata'}]});
        if(url.includes('/continuity?')) {
          active++;maximum=Math.max(maximum,active);await new Promise(resolve=>setTimeout(resolve,5));active--;
          const book=url.split('book=')[1];
          return book==='b' ? {ok:false,json:async()=>({error:'Missing chapter'})}
            : ok({book,title:book,coverage:{complete:true},chapters:[{file:'One',unresolved_links:[{target:'Lost '+book}]}]});
        }
        return ok(fixture(url));
      };
      await controller.open();assert.equal(maximum,2);
      assert.match(node('review-results').innerHTML,/Lost a/);assert.match(node('review-results').innerHTML,/Lost c/);
      assert.match(node('review-coverage').innerHTML,/Missing chapter/);assert.match(node('review-coverage').innerHTML,/Damaged/);
      assert.match(node('review-source-continuity-count').textContent,/partial/);
    ''')


def test_refresh_can_pick_up_a_world_that_finished_opening_after_the_desk():
    run('''
      state.activeWorldId=null;state.activeWorldData=null;
      request=async()=>{throw new Error('No world should be requested');};
      await controller.open();assert.equal(node('review-reload').disabled,false);
      state.activeWorldId='arrived';state.activeWorldData={name:'Arrived'};
      request=async url=>{assert.match(url,/worlds\\/arrived/);return ok(fixture(url));};
      await controller.reload();assert.equal(node('review-world').textContent,'Arrived');
      assert.doesNotMatch(node('review-results').innerHTML,/Who rules/);
      showQuestions();assert.match(node('review-results').innerHTML,/Who rules/);
    ''')


def test_generated_prompts_and_optional_sheets_are_discoverable_outside_the_decision_list():
    run('''
      request = async url => {
        const data = fixture(url);
        if (url.endsWith('/plates')) data.atlas_freshness_by_lettering.named.plates = [
          {file:'islands', title:'Island chart', status:'not_drawn'}];
        return ok(data);
      };
      await controller.open();
      assert.equal(node('review-all').textContent, 'Your decisions · 0');
      assert.equal(node('review-possibilities').textContent, 'Possibilities · 2');
      assert.doesNotMatch(node('review-results').innerHTML, /Island chart/);
      node('review-possibilities').listeners.get('click')();
      assert.match(node('review-results').innerHTML, /Island chart/);
      assert.match(node('review-results').innerHTML, /Who rules/);
    ''')

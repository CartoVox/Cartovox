"""Finder request lifetimes must not mix worlds or erase an unsaved shortlist."""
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
        if(!nodes.has(id)) nodes.set(id,{id,disabled:false,hidden:false,value:'',innerHTML:'',textContent:'',open:false,dataset:{},
          listeners:new Map(),attrs:new Map(),addEventListener(type,fn){this.listeners.set(type,fn);},
          removeEventListener(type){this.listeners.delete(type);},
          focus(){this.focused=true;},showModal(){this.open=true;},close(){this.open=false;},
          setAttribute(key,value){this.attrs.set(key,value);},getAttribute(key){return this.attrs.get(key);},
          querySelectorAll(){return [];}});
        return nodes.get(id);
      };
      const state={activeWorldId:'one'};
      let request;
      const empty={version:1,world_name:'Second world',entries:[],coverage:{},warnings:[]};
      const ok=value=>({ok:true,json:async()=>value});
      const controller=create({document:{getElementById:node},state,model,
        fetch:(...args)=>request(...args),escapeHtml:String,focusMap:async()=>{},openDossier:async()=>{}});
      controller.init();controller.init();
    '''.replace('CONTROLLER', json.dumps(str(ROOT / 'web/place-finder.js'))).replace('MODEL', json.dumps(str(ROOT / 'web/place-finder-model.js')))
    result = subprocess.run([NODE, '-e', script + '\n(async()=>{\n' + body + '\n})().catch(e=>{console.error(e);process.exit(1);});'], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_old_world_reads_are_ignored_after_close_and_reopen():
    run('''
      const pending=[];request=()=>new Promise(resolve=>pending.push(resolve));
      const first=controller.open();
      node('finder-close').listeners.get('click')();state.activeWorldId='two';
      request=async url=>ok(url.endsWith('place-finder') ? empty : {version:1,revision:8,shortlists:[]});
      await controller.open();
      pending[0](ok({...empty,world_name:'Old world'}));
      pending[1](ok({version:1,revision:0,shortlists:[{id:'old',name:'Wrong list',places:[]}]}));await first;
      assert.equal(node('finder-world').textContent,'Second world');
      assert.ok(!node('finder-saved').innerHTML.includes('Wrong list'));
      controller.dispose();controller.dispose();
      assert.ok([...nodes.values()].every(row=>row.listeners.size===0));
    ''')


def test_damaged_lists_leave_geographic_search_available_and_escape_returns_focus():
    run('''
      request=async url=>url.endsWith('place-finder') ? ok(empty)
        : {ok:false,json:async()=>({error:'Shortlists are damaged. Recover the saved file.'})};
      await controller.open();
      assert.match(node('finder-status').textContent,/named places/);
      assert.match(node('finder-save-status').textContent,/damaged/);
      assert.equal(node('finder-save-new').disabled,true);
      assert.equal(node('finder-reload-lists').disabled,false);
      node('place-finder').listeners.get('cancel')({preventDefault(){}});
      assert.equal(node('place-finder').open,false);assert.equal(node('btn-place-finder').focused,true);
    ''')


def test_old_world_write_response_does_not_replace_new_world_lists():
    run('''
      const place={id:'cities:C1',name:'Town',kind:'cities',kind_label:'Settlement',lat:0,lon:0,facts:{},sources:{}};
      request=async url=>ok(url.endsWith('place-finder') ? {...empty,entries:[place]} : {version:1,revision:0,shortlists:[]});
      await controller.open();
      node('finder-results').listeners.get('change')({target:{dataset:{selectPlace:'cities:C1'},checked:true}});
      node('finder-name').value='My draft';let finish;
      request=()=>new Promise(resolve=>{finish=resolve;});
      const write=node('finder-save-new').listeners.get('click')();
      node('finder-close').listeners.get('click')();state.activeWorldId='two';
      request=async url=>ok(url.endsWith('place-finder') ? empty : {version:1,revision:0,shortlists:[]});
      await controller.open();
      finish(ok({version:1,revision:1,shortlists:[{id:'old',name:'Wrong world',places:[place]}]}));await write;
      assert.ok(!node('finder-saved').innerHTML.includes('Wrong world'));
      assert.equal(node('finder-shortlist-tab').textContent,'Shortlist · 0');
    ''')


def test_typing_before_opening_a_shortlist_keeps_the_shortlist_open():
    run('''
      request=async url=>ok(url.endsWith('place-finder') ? empty : {version:1,revision:0,shortlists:[]});
      await controller.open();
      const timers=new Map();
      globalThis.setTimeout=fn=>{timers.set(1,fn);return 1;};
      globalThis.clearTimeout=id=>timers.delete(id);
      node('finder-filters').listeners.get('input')();
      assert.equal(timers.size,1);
      node('finder-shortlist-tab').listeners.get('click')();
      for(const fn of timers.values()) fn();
      assert.equal(node('finder-shortlist-tools').hidden,false);
      assert.equal(node('finder-shortlist-tab').getAttribute('aria-pressed'),'true');
    ''')


def test_catalogue_arrival_keeps_text_entered_during_the_debounce():
    run('''
      const query=node('finder-query');
      query.dataset.criterion='q';
      node('finder-filters').querySelectorAll=()=>[query];
      const place={id:'cities:C1',name:'Burnawold',kind:'cities',kind_label:'Settlement',lat:0,lon:0,facts:{},sources:{}};
      const other={...place,id:'cities:C2',name:'Eastmere'};
      let finish;
      const catalogue=new Promise(resolve=>{finish=resolve;});
      request=url=>url.endsWith('place-finder') ? catalogue
        : Promise.resolve(ok({version:1,revision:0,shortlists:[]}));
      globalThis.setTimeout=()=>1;
      const opening=controller.open();
      query.value='Burnawold';
      node('finder-filters').listeners.get('input')();
      finish(ok({...empty,entries:[place,other]}));
      await opening;
      assert.equal(query.value,'Burnawold');
      assert.match(node('finder-results').innerHTML,/Burnawold/);
      assert.doesNotMatch(node('finder-results').innerHTML,/Eastmere/);
    ''')


def test_the_match_count_reads_like_the_counts_beside_it():
    """A new world's finder said "2,357 named places" and "2357 matches";
    one match read "1 matches"."""
    run('''
      const places=Array.from({length:2357},(_,i)=>({id:`cities:C${i}`,name:i?'Town':'Harbour',kind:'cities',
        kind_label:'Settlement',lat:0,lon:0,facts:{},sources:{}}));
      let entries=places;
      request=async url=>ok(url.endsWith('place-finder') ? {...empty,entries} : {version:1,revision:0,shortlists:[]});
      await controller.open();
      assert.equal(node('finder-count').textContent,'2,357 matches');
      node('finder-close').listeners.get('click')();
      entries=places.slice(0,1);state.activeWorldId='two';
      await controller.open();
      assert.equal(node('finder-count').textContent,'1 match');
    ''')


def test_kinds_and_biomes_read_in_the_interface_language():
    """A German finder listed "Settlement · Temperate broadleaf forest"."""
    run('''
      globalThis.AtlasInterfaceLanguage={t:(key,values={})=>key.replace(/\\{(\\w+)\\}/g,(_,name)=>values[name])
        .replace('Settlement','Siedlung').replace('Bog','Moor')};
      const place={id:'cities:C1',name:'Harbour',kind:'cities',kind_label:'Settlement',lat:0,lon:0,facts:{biome:'Bog'},sources:{}};
      request=async url=>ok(url.endsWith('place-finder') ? {...empty,entries:[place]} : {version:1,revision:0,shortlists:[]});
      await controller.open();
      assert.match(node('finder-results').innerHTML,/Siedlung · Moor/);
      assert.match(node('finder-kind').innerHTML,/value="cities">Siedlung/);
      assert.match(node('finder-biome').innerHTML,/value="Bog">Moor/);
    ''')

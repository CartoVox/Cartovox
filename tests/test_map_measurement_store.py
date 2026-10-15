"""Executable delayed-response and multi-window author-persistence boundaries."""
import json
import subprocess
from pathlib import Path


def run(script):
    module = Path(__file__).resolve().parents[1] / 'web/map-measurement-store.js'
    result = subprocess.run(['node', '-e', f"const Store=require({json.dumps(str(module))});\n" + script],
                            text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


SETUP = """
const memory=new Map(), storage={getItem:k=>memory.get(k)||null,setItem:(k,v)=>memory.set(k,v),removeItem:k=>memory.delete(k)};
const key=w=>'legacy.'+w, clean=v=>v||{sequence:0,items:[]};
const reply=data=>({ok:true,json:async()=>data});
const base={version:1,revision:0,sequence:0,items:[],exists:false};
let state={sequence:0,items:[]}, applied=[];
const args={storage,key,clean,snapshot:()=>state,apply:value=>{state={sequence:value.sequence,items:value.items};applied.push(value);},changed:()=>{}};
const item=id=>({id,points:[{lat:0,lon:0},{lat:1,lon:1}]});
"""


def test_legacy_import_only_when_file_missing_and_exact_empty_tombstone_wins():
    result = run(SETUP + """
(async()=>{
 memory.set(key('a'),JSON.stringify({sequence:1,items:[item('old')]}));
 const calls=[];const store=Store.create({...args,request:async(url,options)=>{calls.push([url,options]);return reply(options?.body?{...JSON.parse(options.body),revision:1,exists:true}:base);}});
 await store.ensure('a');await store.flush();
 const migrated={state,calls:calls.length,backup:memory.has(key('a'))};
 memory.set(key('b'),JSON.stringify({sequence:9,items:[item('old')]}));
 const other=Store.create({...args,request:async()=>reply({...base,revision:4,sequence:10,exists:true})});
 await other.ensure('b');
 console.log(JSON.stringify({migrated,canonical:state,recovery:other.status().recovery}));
})();
""")
    assert result['migrated']['calls'] == 2 and not result['migrated']['backup']
    assert result['migrated']['state']['items'][0]['id'] == 'old'
    assert result['canonical'] == {'sequence': 10, 'items': []} and result['recovery']


def test_delayed_load_and_save_cannot_bleed_into_another_world_or_erase_newer_backup():
    result = run(SETUP + """
(async()=>{
 let resolveA,finishSave;const bodies=[];let loads=0;
 const store=Store.create({...args,request:(url,options)=>{
   if(options?.body){bodies.push([url,JSON.parse(options.body)]);return new Promise(resolve=>finishSave=()=>resolve(reply({...JSON.parse(options.body),revision:1,exists:true})));}
   if(url.includes('/a/')&&loads++===0)return new Promise(resolve=>resolveA=()=>resolve(reply(base)));
   return Promise.resolve(reply({...base,exists:true}));}});
 const loading=store.ensure('a');await store.ensure('b');resolveA();await loading;
 const afterLoad=state;
 await store.ensure('a');state={sequence:1,items:[item('a-saved')]};store.save('a');
 await store.ensure('b');state={sequence:2,items:[item('b-draft')]};
 memory.set(key('a'),JSON.stringify({sequence:3,items:[item('newer-a-backup')]}));
 finishSave();await new Promise(resolve=>setImmediate(resolve));
 console.log(JSON.stringify({afterLoad,state,bodies,backup:JSON.parse(memory.get(key('a')))}));
})();
""")
    assert result['afterLoad']['items'] == []
    assert result['state']['items'][0]['id'] == 'b-draft'
    assert result['bodies'][0][0].endswith('/a/map-measurements')
    assert result['backup']['items'][0]['id'] == 'newer-a-backup'


def test_conflict_retains_latest_local_copy_and_requires_explicit_recovery():
    result = run(SETUP + """
(async()=>{
 let conflict=true;const bodies=[];
 const store=Store.create({...args,request:async(url,options)=>{
   if(!options?.body)return reply({...base,revision:7,exists:true});
   const body=JSON.parse(options.body);bodies.push(body);
   return conflict?{ok:false,status:409,json:async()=>({error:'changed elsewhere'})}:reply({...body,revision:8,exists:true});}});
 await store.ensure('a');state={sequence:1,items:[item('local')]};store.save('a');
 try{await store.flush();}catch(_){}
 const failed={status:store.status(),backup:JSON.parse(memory.get(key('a')))};
 await store.reload('a');const remote=state;
 conflict=false;store.recover();await store.flush();
 console.log(JSON.stringify({failed,remote,final:state,bodies,backup:memory.has(key('a'))}));
})();
""")
    assert result['failed']['status']['error'] == 'changed elsewhere'
    assert result['failed']['backup']['items'][0]['id'] == 'local'
    assert result['remote']['items'] == []
    assert result['final']['items'][0]['id'] == 'local' and not result['backup']
    assert all(body['revision'] == 7 for body in result['bodies'])


def test_serial_autosave_coalesces_latest_changes_after_inflight_write():
    result = run(SETUP + """
(async()=>{
 let release;const bodies=[];
 const store=Store.create({...args,request:async(url,options)=>{
   if(!options?.body)return reply(base);
   const body=JSON.parse(options.body);bodies.push(body);
   if(bodies.length===1)await new Promise(resolve=>release=resolve);
   return reply({...body,revision:body.revision+1,exists:true});}});
 await store.ensure('a');state={sequence:1,items:[item('first')]};store.save('a');
 state={sequence:2,items:[item('second')]};store.save('a');state={sequence:3,items:[item('third')]};store.save('a');
 release();await store.flush();console.log(JSON.stringify({bodies,status:store.status(),backup:memory.has(key('a'))}));
})();
""")
    assert [body['revision'] for body in result['bodies']] == [0, 1]
    assert result['bodies'][-1]['items'][0]['id'] == 'third'
    assert not result['status']['pending'] and not result['backup']


def test_reload_waiting_on_save_cannot_reopen_old_world_or_disposed_controller():
    result = run(SETUP + """
(async()=>{
 let release;const store=Store.create({...args,request:async(url,options)=>{
  if(options?.body){await new Promise(resolve=>release=resolve);return reply({...JSON.parse(options.body),revision:1,exists:true});}
  return reply({...base,exists:true,items:[item(url.includes('/b/')?'remote-b':'remote-a')]});}});
 await store.ensure('a');state={sequence:1,items:[item('edited-a')]};store.save('a');
 const reload=store.reload('a');await store.ensure('b');release();await reload;
 const switched={state,status:store.status()};
 state={sequence:2,items:[item('edited-b')]};store.save('b');const disposing=store.reload('b');store.dispose();release();await disposing;
 console.log(JSON.stringify({switched,disposed:store.status(),state}));
})();
""")
    assert result['switched']['status']['world'] == 'b'
    assert result['switched']['state']['items'][0]['id'] == 'remote-b'
    assert result['disposed'] is None and result['state']['items'][0]['id'] == 'edited-b'


def test_failed_latest_edit_and_empty_clear_recovery_survive_storage_quota():
    result = run(SETUP + """
(async()=>{
 let failing=true;storage.setItem=()=>{throw Error('quota');};
 const calls=[];const store=Store.create({...args,request:async(url,options)=>{
  if(!options?.body)return reply({...base,exists:true,items:[item('remote')]});
  const body=JSON.parse(options.body);calls.push(body);
  return failing?{ok:false,status:409,json:async()=>({error:'changed'})}:reply({...body,revision:1,exists:true});}});
 await store.ensure('a');state={sequence:1,items:[item('first-local')]};store.save('a');try{await store.flush();}catch(_){}
 state={sequence:2,items:[item('latest-local')]};store.save('a');store.recover();try{await store.flush();}catch(_){}
 const latest=state;
 state={sequence:2,items:[]};store.save('a');await store.reload('a');const recovered=store.status();
 failing=false;store.recover();await store.flush();console.log(JSON.stringify({latest,recovered,final:state,calls}));
})();
""")
    assert result['latest']['items'][0]['id'] == 'latest-local'
    assert result['recovered']['recovery'] and not result['recovered']['durable']
    assert result['final'] == {'sequence': 2, 'items': []}
    assert result['calls'][-1]['items'] == []


def test_pasted_control_characters_in_names_become_spaces_the_world_file_accepts(tmp_path):
    from world import map_measurements
    result = run("""
const Measure=require('./web/map-measurement.js');
const data=Measure.cleanSaved({sequence:2,items:[
 {id:'m1',number:1,name:'Coast\\troad\\r\\nnorth',colour:0,closed:false,hidden:false,points:[{lat:0,lon:0},{lat:1,lon:1}]},
 {id:'m2',number:2,name:'Broken \\ud83d pair \\ud83c\\udf0a',colour:1,closed:false,hidden:false,points:[{lat:0,lon:0},{lat:1,lon:2}]}]});
console.log(JSON.stringify(data));
""")
    assert [item['name'] for item in result['items']] == ['Coast road north', 'Broken pair \U0001f30a']
    # The cleaned names save; a raw tab was refused and stalled every later save.
    saved = map_measurements.save(str(tmp_path), {'version': 1, 'revision': 0, **result})
    assert saved['revision'] == 1


def test_existing_precise_coordinates_are_not_rounded_by_migration_reader():
    result = run("""
const Measure=require('./web/map-measurement.js');
const data=Measure.cleanSaved({sequence:1,items:[{id:'m1',number:1,name:'Precise',colour:0,
 closed:false,hidden:false,points:[{lat:12.345678901,lon:-179.987654321},{lat:0,lon:1}]}]});
console.log(JSON.stringify(data));
""")
    assert result['items'][0]['points'][0] == {'lat': 12.345678901, 'lon': -179.987654321}

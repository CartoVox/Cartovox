"""The city builder's editor state (Delta V15, workstream C): commands, their inverses,
the history, snapping and regenerating one district."""
from city_node import run

EDITOR = """
const editor=await import('./web/city-editor.js');
const {CityHistory}=await import('./web/city-history.js');
const generated=await city.generateCity(inputFor(4000));
const header=generated.header;
// JSON with sorted keys: an undo may put a key back at the end of its object.
const canon=v=>Array.isArray(v)?'['+v.map(canon).join(',')+']':v&&typeof v==='object'?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canon(v[k])).join(',')+'}':JSON.stringify(v);
"""


def test_every_intent_command_round_trips_through_its_inverse():
    result = run(EDITOR + """
const commands=[
 {type:'intent.add',collection:'districts',item:{id:'p1',polygon:[[0,0],[300,0],[300,200],[0,200]],type:'docks',pattern:'grid',density:1,era:null,locked:false}},
 {type:'intent.add',collection:'arterials',item:{id:'a1',points:[[-500,0],[0,0],[500,40]],class:'high',crossing:'none',locked:true}},
 {type:'intent.add',collection:'walls',item:{id:'w1',era:'e1',circuit:'auto',gates:'auto',towers_m:60}},
 {type:'intent.add',collection:'plazas',item:{id:'s1',point:[10,10],side:70,name:'Hay Square'}},
 {type:'intent.add',collection:'landmarks',item:{id:'l1',kind:'cathedral',point:[40,-30],name:''}},
 {type:'intent.add',collection:'eras',item:{id:'e1',name:'Founding',share:.2,walled:true,ringRoad:true}},
 {type:'intent.add',collection:'terrainEdits',item:{id:'t1',op:'hill',point:[0,0],radius:300,height:40}},
 {type:'feature.lock',ids:['d1:street:3','d1:street:4'],locked:true},
 {type:'city.set',changes:{name:'Harrow',population:9000}},
];
let cur={header,chunks:generated.chunks,names:generated.names};
const states=[canon(cur.header)+canon(cur.names)];
const inverses=[];
for(const command of commands){
 const done=await editor.applyCommand(cur,command);
 cur=done.doc;inverses.push(done.inverse);states.push(canon(cur.header)+canon(cur.names));
}
// Edits after the adds: move, rename, retype, unset.
const later=[
 {type:'intent.set',collection:'plazas',id:'s1',changes:{point:[90,15],name:'New Square'}},
 {type:'intent.set',collection:'districts',id:'p1',changes:{type:'industry',density:.7},unset:['era']},
 {type:'intent.remove',collection:'landmarks',id:'l1'},
 {type:'feature.name',id:'d1:street:3',name:'Mill Lane'},
];
for(const command of later){
 const done=await editor.applyCommand(cur,command);
 cur=done.doc;inverses.push(done.inverse);states.push(canon(cur.header)+canon(cur.names));
}
assert.equal(cur.names.names['d1:street:3'],'Mill Lane');
assert.equal(editor.fullIntent(cur.header.intent).districts[0].era,undefined);
// Undo everything, newest first: each step lands on the state before it.
for(let i=inverses.length-1;i>=0;i--){
 const done=await editor.applyCommand(cur,inverses[i]);
 cur=done.doc;
 const want=states[i];
 const got=canon(cur.header)+canon(cur.names);
 // The first edit fills in the intent's empty lists; past that every undo is exact.
 if(i>0)assert.equal(got,want,'undo of '+JSON.stringify([...commands,...later][i]));
}
const intent=editor.fullIntent(cur.header.intent);
for(const key of editor.COLLECTIONS)assert.equal(intent[key].length,0,key);
assert.equal(intent.locks.features.length,0);
assert.equal(cur.header.name,header.name);
assert.equal(cur.header.population.target,header.population.target);
assert.ok(!cur.names.names['d1:street:3']);
out({ok:true});
""")
    assert result == {'ok': True}


def test_a_stubbed_edit_reports_the_districts_it_would_replan():
    result = run(EDITOR + """
const cur={header,chunks:generated.chunks,names:generated.names};
const inside=await editor.applyCommand(cur,{type:'intent.add',collection:'arterials',item:{id:'a1',points:[[0,0],[200,0]],class:'avenue'}});
const outside=await editor.applyCommand(cur,{type:'intent.add',collection:'plazas',item:{id:'s1',point:[90000,90000],side:40}});
const lock=await editor.applyCommand(cur,{type:'feature.lock',ids:['d1:street:1'],locked:true});
// The chunks are never touched by an intent edit.
assert.equal(inside.doc.chunks,cur.chunks);
out({inside:inside.patch,insideStub:inside.stubbed,outside:outside.patch.districts,outsideStub:outside.stubbed,lock:lock.patch.districts});
""")
    assert result['inside'] == {'districts': ['d1'], 'terrain': False, 'arterials': True}
    assert result['insideStub'] is True
    assert result['outside'] == [] and result['outsideStub'] is False
    assert result['lock'] == ['d1']


def test_history_undoes_redoes_and_keeps_sixty_steps():
    result = run(EDITOR + """
const history=new CityHistory();
const ed=new editor.CityEditor({history});
ed.open({header,chunks:generated.chunks,names:generated.names});
const changes=[];
ed.addEventListener('change',e=>changes.push(e.detail.label));
for(let i=1;i<=3;i++)await ed.run({type:'intent.add',collection:'plazas',item:{id:'s'+i,point:[i*10,0],side:40}},'Place square '+i);
assert.equal(ed.intent.plazas.length,3);
ed.select({kind:'plazas',id:'s3'});
await ed.undo();
assert.equal(ed.intent.plazas.length,2);
assert.equal(ed.selection,null,'a selection whose item is gone is dropped');
await ed.redo();
assert.equal(ed.intent.plazas.length,3);
await ed.undo();await ed.undo();
assert.deepEqual(history.list().map(e=>e.state),['done','undone','undone']);
// A new edit clears what could be redone.
await ed.run({type:'intent.add',collection:'plazas',item:{id:'s9',point:[0,0],side:40}},'Place square 9');
assert.equal(history.canRedo,false);
for(let i=0;i<70;i++)await ed.run({type:'intent.set',collection:'plazas',id:'s9',changes:{side:40+i}},'Resize');
assert.equal(history.done.length,60);
assert.equal(ed.pending.has('d1'),true,'a stubbed edit leaves its district waiting for a replan');
out({changes:changes.length});
""")
    assert result['changes'] > 70


def test_regenerating_one_district_changes_only_its_chunk_and_undoes():
    result = run(EDITOR + """
// Two districts, the second a separate town far to the east, so one can change alone.
const recipe=recipeFor(3000);
const planned={input:plan.validateCityInput({version:1,recipe}),intent:plan.emptyIntent(),districts:[
 {district:'d1',type:'town',seed:42,recipe,boundary:null,pattern:'auto',density:1,ports:[]},
 {district:'d2',type:'town',seed:77,recipe,boundary:null,pattern:'auto',density:1,ports:[]}]};
const fills=[];
for(const spec of planned.districts)fills.push(await fill.fillDistrictBytes(spec));
const two=city.assembleCity(planned,fills);
const shaOf=async d=>doc.sha256Hex(d.chunks.get('d2'));
const before={d1:two.header.plan.districts[0].sha256,d2:two.header.plan.districts[1].sha256,d2bytes:[...two.chunks.get('d2')]};
const history=new CityHistory();
const ed=new editor.CityEditor({history,runner:city.inlineRunner,generate:city.generateCity});
ed.open(two);
await ed.run({type:'intent.add',collection:'districts',item:{id:'d1',polygon:null,type:'docks',pattern:'grid',density:1}},'Docks');
const done=await ed.run({type:'district.regenerate',id:'d1',seed:991},'Regenerate district');
assert.deepEqual(done.patch.replaced,['d1']);
const after=ed.doc.header.plan.districts;
assert.notEqual(after[0].sha256,before.d1);
assert.equal(after[0].sha256,await doc.sha256Hex(ed.doc.chunks.get('d1')));
assert.equal(after[0].revision,1);
assert.equal(after[0].type,'docks');
assert.equal(after[0].pattern,'crossroads');
assert.equal(after[1].sha256,before.d2);
assert.equal(after[1].revision,0);
assert.deepEqual([...ed.doc.chunks.get('d2')],before.d2bytes);
doc.validateHeader(ed.doc.header);
assert.equal(ed.pending.has('d1'),false,'a regenerated district is no longer waiting');
await ed.undo();
assert.equal(ed.doc.header.plan.districts[0].sha256,before.d1);
assert.equal(await doc.sha256Hex(ed.doc.chunks.get('d1')),before.d1);
await ed.redo();
assert.equal(ed.doc.header.plan.districts[0].sha256,after[0].sha256);
// Locked districts are left alone by "regenerate everything unlocked".
await ed.run({type:'intent.add',collection:'districts',item:{id:'d2',polygon:null,type:'town',locked:true}},'Lock');
const all=await ed.run({type:'city.regenerate_unlocked',seed:5},'Regenerate unlocked');
assert.deepEqual(all.patch.replaced,['d1']);
assert.equal(ed.doc.header.plan.districts[1].sha256,before.d2);
out({ok:true});
""")
    assert result == {'ok': True}


def test_snapping_prefers_gates_and_ends_and_the_slider_is_logarithmic():
    result = run(EDITOR + """
const h={...header,intent:{...editor.fullIntent(header.intent),
 walls:[{id:'w1',circuit:'auto',gates:[[100,100]]}],
 arterials:[{id:'a1',points:[[0,0],[400,0]],class:'high'}]}};
const gate=editor.snapPoint([104,97],h,10);
const end=editor.snapPoint([397,4],h,10);
const line=editor.snapPoint([200,6],h,10);
const free=editor.snapPoint([200,60],h,10);
const self=editor.snapPoint([397,4],h,10,{skip:'a1'});
out({gate,end,line,free:free.kind,self:self.kind,
 lo:editor.populationFromSlider(0),hi:editor.populationFromSlider(1000),
 mid:editor.populationFromSlider(editor.sliderFromPopulation(1000000)),
 keys:[editor.shortcutFor({key:'z',ctrlKey:true}),editor.shortcutFor({key:'Z',metaKey:true,shiftKey:true}),editor.shortcutFor({key:'a'}),editor.shortcutFor({key:'a',ctrlKey:true})]});
""")
    assert result['gate'] == {'point': [100, 100], 'kind': 'gate'}
    assert result['end'] == {'point': [400, 0], 'kind': 'end'}
    assert result['line'] == {'point': [200, 0], 'kind': 'line'}
    assert result['free'] is None and result['self'] is None
    assert (result['lo'], result['hi']) == (100, 2000000)
    assert abs(result['mid'] - 1000000) <= 50000
    assert result['keys'] == [{'kind': 'undo'}, {'kind': 'redo'}, {'kind': 'tool', 'tool': 'arterial'}, None]

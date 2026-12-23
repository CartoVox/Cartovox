"""The city builder's editor state (Delta V15, workstream C): commands through the
engine's apply with exact undo, one history, the names a city asks for, snapping, and
drawing on blank ground before the first plan."""
from city_node import run

EDITOR = """
const editor=await import('./web/city-editor.js');
const {CityHistory,HISTORY_LIMIT,HISTORY_BYTES,inverseBytes}=await import('./web/city-history.js');
const generated=await city.generateCity(inputFor(4000));
const header=generated.header;
const shas=d=>Object.fromEntries(d.header.plan.districts.map(x=>[x.id,x.sha256]));
// JSON with sorted keys: an undo may put a key back at the end of its object.
const canon=v=>Array.isArray(v)?'['+v.map(canon).join(',')+']':v&&typeof v==='object'?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canon(v[k])).join(',')+'}':JSON.stringify(v);
"""

# A city planned by districts, small enough to plan quickly.
CITY = EDITOR + """
const big=await city.generateCity(inputFor(60000));
const start={...big,names:editor.namesTable(null)};
const target=big.header.plan.districts.find(d=>d.type!=='network');
const [x0,y0,x1,y1]=target.bbox,cx=(x0+x1)/2,cy=(y0+y1)/2;
// The district furthest from it, which the edits drawn round the first never reach.
const centreOf=d=>[(d.bbox[0]+d.bbox[2])/2,(d.bbox[1]+d.bbox[3])/2];
const far=big.header.plan.districts.filter(d=>d.type!=='network')
 .sort((a,b)=>Math.hypot(...centreOf(b).map((v,i)=>v-[cx,cy][i]))-Math.hypot(...centreOf(a).map((v,i)=>v-[cx,cy][i])))[0];
"""


def test_every_command_reaches_the_engine_and_undoes_exactly():
    result = run(CITY + """
const steps=[
 {type:'intent.add',collection:'districts',item:{id:'p1',polygon:[[cx-150,cy-150],[cx+150,cy-150],[cx+150,cy+150],[cx-150,cy+150]],type:'docks',pattern:'grid',density:1,locked:false}},
 {type:'intent.add',collection:'arterials',item:{id:'a1',points:[[cx-700,cy],[cx+700,cy+40]],class:'high',crossing:'none',locked:true}},
 {type:'intent.add',collection:'districts',item:{id:far.id,type:'market',locked:true}},
 {type:'feature.lock',ids:[far.id+':street:1'],locked:true},
 {type:'feature.name',id:far.id,name:'Hay Ward'},
 {type:'intent.set',collection:'districts',id:far.id,changes:{locked:false}},
 // The districts a plan has are the engine's: regenerate one the city has now.
 doc=>({type:'district.regenerate',id:doc.header.plan.districts.find(d=>d.type!=='network').id}),
 {type:'intent.add',collection:'plazas',item:{id:'s1',point:[cx,cy-300],size:70}},
 {type:'intent.add',collection:'landmarks',item:{id:'l1',kind:'cathedral',point:[cx+200,cy-200]}},
 {type:'intent.add',collection:'terrainEdits',item:{id:'t1',op:'raise',centre:[cx,cy],radius:300,amount_m:30}},
 {type:'batch',commands:[{type:'intent.add',collection:'eras',item:{id:'founding',name:'Founding',share:.3,walled:true}},
  {type:'intent.add',collection:'eras',item:{id:'later',name:'Later',share:.7,walled:false}}]},
 {type:'intent.add',collection:'walls',item:{id:'w1',era:'founding',circuit:'auto',gates:'auto'}},
 {type:'city.set',changes:{name:'Harrow'}},
];
let cur=start;
const states=[canon(cur.header)+canon(cur.names)],chunkStates=[shas(cur)];
const inverses=[],kept=[];
const types=[];
for(const step of steps){
 const command=typeof step==='function'?step(cur):step;
 types.push(command.type);
 const done=await editor.applyCommand(cur,command);
 // Every district the patch does not name keeps its chunk, byte for byte.
 for(const [id,bytes] of cur.chunks)if(!done.patch.districts.includes(id))assert.deepEqual(done.doc.chunks.get(id),bytes,command.type+' '+id);
 kept.push(cur.header.plan.districts.length-done.patch.replaced.length);
 cur=done.doc;inverses.push(done.inverse);
 states.push(canon(cur.header)+canon(cur.names));chunkStates.push(shas(cur));
}
// The eras redrew the districts and the far one is gone: its locked street went, where
// it stands, into the district that stands over it, still locked.
const lock=editor.featureLocks(cur.header).find(id=>id.endsWith(':street:1'));
assert.ok(lock&&cur.chunks.has(lock.split(':')[0]));
assert.ok(doc.decodeChunk(cur.chunks.get(lock.split(':')[0])).streets.serial.includes(1));
assert.equal(cur.names.names[far.id],'Hay Ward');
assert.deepEqual(cur.names.locked,[far.id]);
assert.equal(cur.header.name,'Harrow');
// Undo everything, newest first: each step lands exactly on the state before it.
for(let i=inverses.length-1;i>=0;i--){
 const done=await editor.applyCommand(cur,inverses[i]);
 cur=done.doc;
 assert.equal(canon(cur.header)+canon(cur.names),states[i],"undo of "+types[i]);
 assert.deepEqual(shas(cur),chunkStates[i]);
}
for(const [id,bytes] of start.chunks)assert.deepEqual([...cur.chunks.get(id)],[...bytes]);
out({kept});
""")
    # The painted district and the drawn road leave most of the city's chunks alone.
    assert result['kept'][0] > 0 and result['kept'][1] > 0


def test_a_rename_or_a_lock_never_replans_and_a_hill_keeps_the_towns_streets():
    result = run(EDITOR + """
let cur={...generated,names:editor.namesTable(null)};
let calls=0;
const {apply}=await import('./web/cartovox-city-commands.js');
editor.setEngineApply(async(...args)=>{calls++;return apply(...args);});
const [district,bytes]=cur.chunks.entries().next().value;
const streets=[...doc.decodeChunk(bytes).streets.serial].map(n=>doc.featureId(district,'streets',n));
const named=await editor.applyCommand(cur,{type:'feature.name',id:streets[0],name:'Mill Lane'});
const locked=await editor.applyCommand(named.doc,{type:'feature.lock',ids:[streets[0]],locked:true});
const kept=await editor.applyCommand(locked.doc,{type:'feature.name',id:streets[1],locked:true});
assert.equal(calls,0);
assert.equal(named.doc.chunks,cur.chunks);
assert.deepEqual(locked.doc.header.author.locks,[streets[0]]);
// Keeping a name it does not have yet keeps nothing; the inverse frees it again.
assert.deepEqual(kept.doc.names.locked,[streets[0]]);
const back=await editor.applyCommand(named.doc,named.inverse);
assert.equal(back.doc.names.names[streets[0]],undefined);
// A hill changes the height field, leaving every dry block in place.
const hill=await editor.applyCommand(cur,{type:'intent.add',collection:'terrainEdits',item:{id:'t1',op:'raise',centre:[50,0],radius:250,amount_m:30}});
assert.equal(calls,1);
assert.deepEqual(hill.patch.replaced,[]);
assert.equal(hill.patch.terrain,true);
const undone=await editor.applyCommand(hill.doc,hill.inverse);
assert.deepEqual(shas(undone.doc),shas(cur));
assert.equal(undone.doc.terrainFiles.height,cur.terrainFiles.height);
editor.setEngineApply(null);
out({ok:true});
""")
    assert result == {'ok': True}


def test_one_history_with_the_engines_limit_and_budget_and_redo_puts_back_the_same_chunks():
    result = run(CITY + """
const engine=await import('./web/cartovox-city-commands.js');
assert.equal(HISTORY_LIMIT,engine.HISTORY_LIMIT);
assert.equal(HISTORY_BYTES,new engine.CityHistory().maxBytes);
const history=new CityHistory();
const ed=new editor.CityEditor({history});
ed.open(start);
const changes=[];
ed.addEventListener('change',e=>changes.push(e.detail.label));
await ed.run({type:'intent.add',collection:'arterials',item:{id:'a1',points:[[cx-600,cy],[cx+600,cy+30]],class:'high',locked:true}},'Draw a road');
const drawn=shas(ed.doc);
assert.ok(inverseBytes(history.last.inverse)>0,'a replan holds the chunks it replaced');
assert.equal(history.bytes,inverseBytes(history.last.inverse));
ed.select({kind:'arterials',id:'a1'});
await ed.undo();
assert.equal(ed.intent.arterials.length,0);
assert.equal(ed.selection,null,'a selection whose item is gone is dropped');
assert.deepEqual(shas(ed.doc),shas(start));
assert.ok(history.next.redo,'the undo keeps the inverse that puts the edit back');
await ed.redo();
assert.deepEqual(shas(ed.doc),drawn);
assert.equal(history.next,null);
// A new edit clears what could be redone; past the limit the oldest step falls off.
await ed.undo();
await ed.run({type:'feature.name',id:'d1',name:'Old Ward'},'Name');
assert.equal(history.canRedo,false);
for(let i=0;i<70;i++)await ed.run({type:'feature.name',id:'d1',name:'Ward '+i},'Name');
assert.equal(history.done.length,HISTORY_LIMIT);
// Past the byte budget too: a small budget keeps only the newest structural steps.
const small=new CityHistory({maxBytes:1});
small.push({label:'a',command:{},inverse:{type:'engine.restore',restore:{chunks:{d1:new Uint8Array(10)}}}});
small.push({label:'b',command:{},inverse:{type:'engine.restore',restore:{chunks:{d1:new Uint8Array(10)}}}});
assert.equal(small.done.length,1);
out({changes:changes.length});
""")
    assert result['changes'] > 70


def test_a_sketch_is_drawn_on_before_the_first_plan_and_generates_on_what_was_drawn():
    result = run(EDITOR + """
const recipe={version:1,engine:'auto',seed:7,settlement:{name:'Spurhaven',population:300000}};
let sk=editor.sketchCity(recipe);
doc.validateHeader(sk.header);
assert.ok(editor.isSketch(sk));
const half=-sk.header.frame.extent[0];
const sea=await editor.applyCommand(sk,{type:'intent.add',collection:'terrainEdits',item:{id:'t1',op:'water',kind:'sea',polygon:[[-half,-half/2],[half,-half/2],[half,half],[-half,half]]}});
assert.equal(sea.patch.terrain,true);
assert.ok(sea.doc.terrainFiles.water.bodies.some(b=>b.kind==='sea'&&b.source==='authored'));
const spit=await editor.applyCommand(sea.doc,{type:'intent.add',collection:'terrainEdits',item:{id:'t2',op:'land',polygon:[[-400,-half/2-200],[400,-half/2-200],[300,half/3],[-300,half/3]]}});
const road=await editor.applyCommand(spit.doc,{type:'intent.add',collection:'arterials',item:{id:'a1',points:[[0,-half/2-100],[0,half/4]],class:'high'}});
assert.equal(road.patch.terrain,false);
// Undo on a sketch is the plan's own inverse.
const back=await editor.applyCommand(road.doc,road.inverse);
assert.equal(editor.fullIntent(back.doc.header.intent).arterials.length,0);
let threw=false;
try{await editor.applyCommand(road.doc,{type:'district.regenerate',id:'d1'});}catch{threw=true;}
assert.ok(threw,'nothing is planned yet to regenerate');
const built=await city.generateCity(editor.sketchInput(road.doc,recipe));
out({placed:built.header.population.placed,edits:built.header.intent.terrainEdits.map(e=>e.op),
 arterials:built.header.intent.arterials.length,authored:built.terrainFiles.water.bodies.filter(b=>b.source==='authored').length});
""")
    assert result['placed'] > 200000
    assert result['edits'] == ['water', 'land'] and result['arterials'] == 1
    assert result['authored'] >= 1


def test_names_ask_only_for_what_is_unnamed_and_keep_the_authors_own():
    result = run(CITY + """
const names=await import('./web/city-names.js');
const features=names.namedFeatures(start);
const kinds=new Set(features.map(f=>f.kind));
const ids=new Set(features.map(f=>f.id));
assert.equal(ids.size,features.length,'every feature once');
// Every planned district and every street of every chunk is named.
for(const d of start.header.plan.districts)if(d.type!=='network')assert.ok(ids.has(d.id));
const streets=start.header.plan.districts.reduce((n,d)=>n+d.counts.streets,0);
assert.equal(features.filter(f=>f.kind==='street').length,streets);
const one=names.namedFeatures(start,{districts:[target.id]});
assert.ok(one.every(f=>f.id===target.id||f.id.startsWith(target.id+':')||!f.id.includes(':')||/:gate:/.test(f.id)||f.kind!=='street'));
// Named once, nothing is asked again; a regenerated district's new features are.
const answer=Object.fromEntries(features.map(f=>[f.id,'N '+f.id]));
let table=names.mergeNames(start.names,answer);
assert.equal(names.toName(features,table).length,0);
table=(await editor.applyCommand({...start,names:table},{type:'feature.name',id:target.id,name:'Hay Ward'})).doc.names;
// Drawing every name again (a blank city's new tongue) keeps the author's own.
const again=names.toName(features,table,{everything:true});
assert.ok(!again.some(f=>f.id===target.id));
table=names.mergeNames(table,{[target.id]:'Other',[features[1].id]:'Fresh'},{tongue:'aeloria'});
assert.equal(table.names[target.id],'Hay Ward');
assert.equal(table.names[features[1].id],'Fresh');
assert.equal(table.tongue,'aeloria');
out({kinds:[...kinds].sort()});
""")
    assert {'district', 'street'} <= set(result['kinds'])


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
 keys:[editor.shortcutFor({key:'z',ctrlKey:true}),editor.shortcutFor({key:'Z',metaKey:true,shiftKey:true}),editor.shortcutFor({key:'a'}),editor.shortcutFor({key:'a',ctrlKey:true}),editor.shortcutFor({key:'i'})]});
""")
    assert result['gate'] == {'point': [100, 100], 'kind': 'gate'}
    assert result['end'] == {'point': [400, 0], 'kind': 'end'}
    assert result['line'] == {'point': [200, 0], 'kind': 'line'}
    assert result['free'] is None and result['self'] is None
    assert (result['lo'], result['hi']) == (100, 2000000)
    assert abs(result['mid'] - 1000000) <= 50000
    assert result['keys'] == [{'kind': 'undo'}, {'kind': 'redo'}, {'kind': 'tool', 'tool': 'arterial'}, None, {'kind': 'inspector'}]


def test_a_town_planned_whole_asks_its_tongue_to_name_its_quarters():
    result = run("""
const names=await import('./web/city-names.js');
const labels=await import('./web/cartovox-city-labels.js');
const tiles=await import('./web/cartovox-city-tiles.js');
// Pin the multi-quarter grid. Seed 42 now grows organically, with only
// one special quarter, so it cannot prove that labels keep distinct names.
const town=await city.generateCity(inputFor(9000,{layout:'grid'}));
const asked=names.namedFeatures(town).filter(f=>f.kind==='district'&&f.id.includes(':block:'));
// Named as the world would name them, the quarter labels carry those names.
const table={version:1,names:Object.fromEntries(asked.map(f=>[f.id,'Q'+f.id.split(':').pop()])),locked:[]};
const view=tiles.loadDocView(town.header,{terrain:{height:town.terrainFiles.height,water:town.terrainFiles.water},chunks:Object.fromEntries(town.chunks),names:table});
const [x,y,w,h]=town.header.frame.extent;
const shown=labels.placeLabels(view,Math.max(w,h)/1200,'plan').filter(l=>l.kind==='district').map(l=>l.text);
out({asked:asked.length,shown});
""")
    assert result['asked'] >= 2
    # Every quarter label shown is one the world named (upper-cased by the style's caps).
    assert result['shown'] and all(text.startswith('Q') for text in result['shown']), result


def test_every_district_type_the_editor_offers_is_one_the_engine_plans_and_fills():
    result = run("""
const editor=await import('./web/city-editor.js');
const districts=await import('./web/cartovox-city-districts.js');
// Each type the district tool offers has the engine's meaning: people, a street pattern,
// a block size and storeys. A new editor type without one fails here.
const missing=editor.DISTRICT_TYPES.map(x=>x.id).filter(id=>!districts.DISTRICT_TYPES.includes(id)
 ||!Number.isFinite(districts.TYPE_PEOPLE[id])||!fill.BLOCK_M2[id]||!fill.STOREY_RANGE[id]);
// Painted on a city's districts, the types the editor once spelt its own way keep them.
const input=inputFor(60000);
const first=await city.generateCity(input);
const homes=first.header.plan.districts.filter(d=>d.type==='residential').slice(0,3);
const asked=['old-town','slums','craft'];
const painted=await city.generateCity({...input,intent:{...plan.emptyIntent(),districts:homes.map((d,i)=>({id:d.id,type:asked[i]}))}});
const types=homes.map(d=>painted.header.plan.districts.find(x=>x.id===d.id)?.type);
// A craft quarter is filled with workshops.
const craft=doc.decodeChunk(painted.chunks.get(homes[2].id)),wards=craft.enums['blocks.ward'];
const tally={};for(let i=0;i<craft.blocks.count;i++){const w=wards[craft.blocks.ward[i]];tally[w]=(tally[w]||0)+1;}
out({missing,types,asked,tally,labels:asked.map(type=>editor.districtTypeLabel({type}))});
""")
    assert result['missing'] == [], result['missing']
    assert result['types'] == result['asked'], result
    assert result['labels'] == ['Old town', 'Slums', 'Craft quarter']
    tally = result['tally']
    assert tally.get('craft', 0) > sum(tally.values()) / 2, tally


def test_a_water_fill_on_a_sketch_undoes_exactly_and_plans_a_coast():
    result = run(EDITOR + """
const recipe={version:1,engine:'auto',seed:5,settlement:{name:'Holm',population:3000}};
const sk=editor.sketchCity(recipe);
const [x,y,w,h]=sk.header.frame.extent;
// A heightmap rising to an island in the middle of the sheet, then the sea filled to 20 m.
const values=[];
for(let r=0;r<32;r++)for(let c=0;c<32;c++)values.push(Math.max(0,255-Math.round(Math.hypot(c-15.5,r-15.5)*24)));
const hm=await editor.applyCommand(sk,{type:'intent.add',collection:'terrainEdits',item:{id:'t1',op:'heightmap',extent:[x,y,w,h],cols:32,rows:32,values,low_m:0,high_m:120}});
const filled=await editor.applyCommand(hm.doc,{type:'intent.add',collection:'terrainEdits',item:{id:'t2',op:'fill',mode:'sea',level_m:20,kind:'sea'}});
const sea=filled.doc.terrainFiles.water.bodies.filter(b=>b.id==='t2');
const back=await editor.applyCommand(filled.doc,filled.inverse);
const built=await city.generateCity(editor.sketchInput(filled.doc,recipe));
out({patch:filled.patch.terrain,sea:sea.length,kind:sea[0]?.kind,island:filled.doc.terrain.isWet([x+w/2,y+h/2]),
 undone:canon([...back.doc.terrain.height])===canon([...hm.doc.terrain.height]),changed:canon([...filled.doc.terrain.height])!==canon([...hm.doc.terrain.height]),
 water:canon(back.doc.terrainFiles.water)===canon(hm.doc.terrainFiles.water),edits:editor.fullIntent(back.doc.header.intent).terrainEdits.length,
 placed:built.header.population.placed,builtSea:built.terrain.water.filter(b=>b.kind==='sea').length});
""")
    assert result['patch'] and result['sea'] == 1 and result['kind'] == 'sea' and not result['island']
    assert result['changed'] and result['undone'] and result['water'] and result['edits'] == 1
    assert result['placed'] > 1500 and result['builtSea'] >= 1


# Drawn ground on a sketch: a lake with an island in it, a river, a hill, a valley
# flooded from a point.
GROUND = EDITOR + """
const recipe={version:1,engine:'auto',seed:5,settlement:{name:'Holm',population:3000}};
let sheet=editor.sketchCity(recipe);
const sq=(cx,cy,r)=>[[cx-r,cy-r],[cx+r,cy-r],[cx+r,cy+r],[cx-r,cy+r]];
const add=async item=>{sheet=(await editor.applyCommand(sheet,{type:'intent.add',collection:'terrainEdits',item})).doc;};
await add({id:'t1',op:'water',kind:'lake',polygon:sq(0,0,400)});
await add({id:'t2',op:'land',polygon:sq(0,0,100)});
await add({id:'t3',op:'river',width_m:40,line:[[-900,600],[900,600]]});
await add({id:'t4',op:'raise',centre:[700,-700],radius:150,amount_m:20});
await add({id:'t5',op:'lower',centre:[-600,-600],radius:200,amount_m:20});
await add({id:'t6',op:'fill',mode:'flood',point:[-600,-600],level_m:-5,kind:'pond'});
const at=(d,p,reach=5)=>editor.terrainEditAt(p,d.header.intent,{field:d.terrain,reach})?.id??null;
"""


def test_drawn_ground_is_picked_where_it_lies_latest_first():
    result = run(GROUND + """
// Water the place came with, or the engine made, is no edit: a fill only owns its own bodies.
const world={water:[{id:'lake-of-the-world',kind:'lake',polygon:sq(600,600,150)}],salt:[]};
const fillOnly={terrainEdits:[{id:'t9',op:'fill',mode:'sea',level_m:5}]};
out({lake:at(sheet,[300,300]),island:at(sheet,[0,0]),river:at(sheet,[0,615]),riverEdge:at(sheet,[0,618]),off:at(sheet,[0,630]),
 reach:at(sheet,[0,628],30),hill:at(sheet,[700,-600]),fill:at(sheet,[-600,-600]),valleyRim:at(sheet,[-600,-420]),
 nothing:at(sheet,[900,-200]),world:editor.terrainEditAt([600,600],fillOnly,{field:world}),
 noField:editor.terrainEditAt([-600,-600],sheet.header.intent,{field:null})?.id,
 water:editor.WATER_OPS.has('water')&&editor.WATER_OPS.has('fill')&&editor.WATER_OPS.has('river')&&!editor.WATER_OPS.has('land')});
""")
    # The island drawn after the lake lies on it; the flood in the valley over the valley.
    assert result == {'lake': 't1', 'island': 't2', 'river': 't3', 'riverEdge': 't3', 'off': None, 'reach': 't3',
                      'hill': 't4', 'fill': 't6', 'valleyRim': 't5', 'nothing': None, 'world': None,
                      'noField': 't5', 'water': True}, result


def test_drawn_water_moves_changes_kind_and_deletes_with_exact_undo():
    result = run(GROUND + """
const intentOf=d=>editor.fullIntent(d.header.intent).terrainEdits;
const lake=intentOf(sheet).find(e=>e.id==='t1');
const state=d=>canon(d.header)+canon([...d.terrain.height])+canon(d.terrainFiles.water);
const start=state(sheet);
const steps={};
// Moved 50 m east and 20 m north: one terrain edit, its ground replanned.
const moved=await editor.applyCommand(sheet,{type:'intent.set',collection:'terrainEdits',id:'t1',changes:editor.movedTerrainEdit(lake,50,-20)});
steps.move={patch:moved.patch.terrain,there:at(moved.doc,[430,0]),before:at(sheet,[430,0]),
 wet:moved.doc.terrain.isWet([430,0]),undone:state((await editor.applyCommand(moved.doc,moved.inverse)).doc)===start};
const pond=await editor.applyCommand(sheet,{type:'intent.set',collection:'terrainEdits',id:'t1',changes:{kind:'pond'}});
steps.kind={kind:pond.doc.terrainFiles.water.bodies.find(b=>b.id==='t1')?.kind,
 undone:state((await editor.applyCommand(pond.doc,pond.inverse)).doc)===start};
const river=await editor.applyCommand(sheet,{type:'intent.set',collection:'terrainEdits',id:'t3',changes:{width_m:80}});
steps.width={wide:at(river.doc,[0,635]),narrow:at(sheet,[0,635]),undone:state((await editor.applyCommand(river.doc,river.inverse)).doc)===start};
const gone=await editor.applyCommand(sheet,{type:'intent.remove',collection:'terrainEdits',id:'t1'});
steps.remove={left:intentOf(gone.doc).length,there:at(gone.doc,[300,300]),dry:!gone.doc.terrain.isWet([300,300]),
 undone:state((await editor.applyCommand(gone.doc,gone.inverse)).doc)===start};
const of=id=>intentOf(sheet).find(e=>e.id===id);
steps.moves={hill:editor.movedTerrainEdit(of('t4'),10,5),flood:editor.movedTerrainEdit(of('t6'),10,5),
 sea:editor.movedTerrainEdit({id:'t9',op:'fill',mode:'sea',level_m:5},10,5),river:editor.movedTerrainEdit(of('t3'),1,1).line};
out(steps);
""")
    assert result['move'] == {'patch': True, 'there': 't1', 'before': None, 'wet': True, 'undone': True}, result['move']
    assert result['kind'] == {'kind': 'pond', 'undone': True}, result['kind']
    assert result['width'] == {'wide': 't3', 'narrow': None, 'undone': True}, result['width']
    assert result['remove'] == {'left': 5, 'there': None, 'dry': True, 'undone': True}, result['remove']
    moves = result['moves']
    assert moves['hill'] == {'centre': [710, -695]} and moves['flood'] == {'point': [-590, -595]}
    assert moves['sea'] is None and moves['river'] == [[-899, 601], [901, 601]]


def test_a_metropolis_sketch_keeps_its_sheet_but_not_a_copy_of_its_grid_or_half_a_million_fields():
    # After a million-person city, Draw the ground first opened a 21.6 km sheet whose
    # countryside was half a million fields in each tile worker: the page ran out of memory.
    result = run(EDITOR + """
const veg=await import('./web/cartovox-city-art-vegetation.js');
const {flatField}=await import('./web/cartovox-city-terrain.js');
const recipe={version:1,engine:'auto',seed:42,settlement:{name:'Vastholm',population:1000000}};
const sk=editor.sketchCity(recipe);
const m=sk.header.terrain;
// The sheet is the room the city will need, and nothing drawn yet means no copies of it.
const shared=sk.terrainFiles.height===sk.sketch.base.height;
const half=-m.origin[0];
const field=flatField({extent:[-half,-half,2*half,2*half],cellM:m.cell_m,heightM:0,water:[]});
const open=veg.countryside(field,[],field.extent,42,[],'temperate',0,false);
// A town's sheet is farmed as it always was, faded edges and all.
const small=flatField({extent:[-1500,-1500,3000,3000],cellM:5,heightM:0,water:[]});
const town=veg.countryside(small,[],small.extent,42,[],'temperate',0,false);
out({cols:m.cols,rows:m.rows,cell:m.cell_m,shared,parcels:open.parcels.length,plots:open.plots.length,
 townParcels:town.parcels.length,townWash:(town.wash?.steps||[]).filter(step=>step.rings.length).length,washSteps:veg.WASH_STEPS});
""")
    assert (result['cols'], result['rows'], result['cell']) == (2160, 2160, 10)
    assert result['shared'] is True
    assert result['parcels'] <= 1700 and result['plots'] < 20000, result
    # Its faded edge is the country's wash over the fields, every step of it (CS-2: the
    # 30 m fray squares it was before stepped along the edge).
    assert result['townParcels'] == 262 and result['townWash'] == result['washSteps'], result


def test_a_metropolis_on_a_small_machine_is_asked_about_first():
    result = run(EDITOR + """
const ask=(people,memory)=>editor.askBeforePlanning(people,memory);
out({gb1m:+editor.pageMemoryGB(1e6).toFixed(2),gb2m:+editor.pageMemoryGB(2e6).toFixed(2),
 small:ask(1e6,{deviceGB:2}),roomy:ask(1e6,{deviceGB:8}),unknown:ask(2e6,{}),none:ask(2e6),
 town:ask(50000,{deviceGB:0.5}),edge:ask(2e6,{deviceGB:4}),
 freeRoomy:ask(2e6,{availableGB:6,deviceGB:2}),freeTight:ask(1e6,{availableGB:2.5,deviceGB:8}),
 freeEdge:ask(1e6,{availableGB:2.7}),freeTown:ask(50000,{availableGB:0.2}),
 missing:ask(2e6,{availableGB:null,deviceGB:4}),zero:ask(1e6,{availableGB:0,deviceGB:8})});
""")
    # Without the server's reading the browser's rough total decides (half of it).
    assert {k: result[k] for k in ('gb1m', 'gb2m', 'small', 'roomy', 'unknown', 'none', 'town', 'edge')} == {
        'gb1m': 1.65, 'gb2m': 2.7, 'small': True, 'roomy': False, 'unknown': False, 'none': False,
        'town': False, 'edge': True}
    # The server's free memory, when it has one, decides instead: what the page needs
    # plus a gigabyte for the rest of the machine. A 32 GB machine is no longer read as
    # the browser's capped 8, and a busy 8 GB one is asked.
    assert (result['freeRoomy'], result['freeTight'], result['freeEdge'], result['freeTown']) == (
        False, True, False, False), result
    assert (result['missing'], result['zero']) == (True, False), result


def test_generate_city_keeps_the_ground_drawn_on_a_planned_city_and_under_a_castle():
    # Discord (25 Nov): ground drawn with the Terrain tool on a planned city went back to
    # plain ground when Generate city was pressed again; a castle dropped a drawn sketch.
    result = run(EDITOR + """
const castle=await import('./web/city-castle.js');
const recipe={version:1,engine:'auto',seed:9,settlement:{name:'Fenmoor',population:3000}};
const planned={...(await city.generateCity({version:1,recipe})),names:editor.namesTable(null)};
const lake={id:'t1',op:'water',kind:'lake',polygon:[[300,-200],[700,-200],[700,200],[300,200]]};
const drawn=(await editor.applyCommand(planned,{type:'intent.add',collection:'terrainEdits',item:lake})).doc;
assert.deepEqual(editor.drawnEdits(planned),null);
assert.ok(editor.drawnOnBlank(drawn)&&!editor.drawnOnBlank(planned));
// Generate city again with a new seed and size: the lake is still there.
const again={...recipe,seed:10,settlement:{...recipe.settlement,population:5000}};
const input=editor.planInput(drawn,again);
const rebuilt=await city.generateCity(input);
// Laid on a world place's ground read again, the edits come too.
const site={meta:rebuilt.header.terrain,height:rebuilt.terrainFiles.height,water:{bodies:[],cliffs:[]}};
const onSite=editor.planInput(drawn,again,{terrain:site});
// A castle on a sketch stands on what was drawn there, and keeps it when planned again.
const sk=editor.sketchCity(recipe);
const sketched=(await editor.applyCommand(sk,{type:'intent.add',collection:'terrainEdits',item:lake})).doc;
const castleRecipe=castle.castleRecipe(recipe,{style:'auto',moat:'none',people:60});
const keep=await castle.castleCity({recipe:castleRecipe,terrain:editor.castleGround(sketched,castleRecipe)});
const replanned=await castle.replanCastle(keep,{seed:11});
out({edits:rebuilt.header.intent.terrainEdits.map(e=>e.id),lake:rebuilt.terrain.isWet([500,0]),dry:!rebuilt.terrain.isWet([-600,0]),
 placed:rebuilt.header.population.placed,siteEdits:onSite.intent.terrainEdits.length,siteGround:onSite.terrain===site,
 plain:editor.planInput(planned,again).intent===undefined,sketchInput:!!editor.planInput(sketched,again).intent,
 picked:editor.terrainEditAt([500,0],rebuilt.header.intent,{field:rebuilt.terrain})?.id??null,
 castleLake:keep.terrain.isWet([500,0]),replannedLake:replanned.terrain.isWet([500,0]),noDrawing:editor.castleGround(planned,castleRecipe)===null});
""")
    assert result['edits'] == ['t1'] and result['lake'] and result['dry']
    # The kept lake is still the author's shape: the Select tool picks it to move or delete.
    assert result['picked'] == 't1'
    assert result['placed'] > 2500
    assert result['siteEdits'] == 1 and result['siteGround']
    assert result['plain'] and result['sketchInput']
    assert result['castleLake'] and result['replannedLake'] and result['noDrawing']


def test_vertex_snaps_to_edges_before_angles_and_adopts_a_wall_circuit():
    result = run("""
const {snapVertex,vertexEdit}=await import('./web/city-tools-overlay.js');
const ring=[[0,0],[50,0],[50,50],[0,50]];
const header={intent:{walls:[{id:'w',circuit:'auto'}]},plan:{walls:[{id:'w',ring}]}};
const move=vertexEdit(header,'walls','w',1,[40,3]);
const kinds=['street','wall','shore'].map(kind=>snapVertex([40,1],[0,0],3,[{kind,points:ring}]));
console.log(JSON.stringify([move.changes.circuit,kinds.map(k=>k.kind),kinds[0].point,
 snapVertex([100,27],[0,0],3,[]).kind,snapVertex([100,10],[0,0],3,[]).kind]));
""")
    assert result == [[[0, 0], [40, 3], [50, 50], [0, 50]],
                      ['street', 'wall', 'shore'], [40, 0], 'angle', None]


def test_author_transforms_keep_gates_on_walls_and_use_native_geometry():
    assert run("""
const {transformIntent:move}=await import('./web/city-tools-overlay.js');
const p=[[0,0],[10,0],[10,10],[0,10]];
const wall=move({circuit:p,gates:[[5,0]]},0,0,90);
console.log(JSON.stringify([wall.gates,wall.circuit[0],move({point:[0,1]},2,3).point,
 move({polygon:p},4,5).polygon[2],move({points:p},0,0,90).points[1]]));
""") == [[[10, 5]], [10, 0], [2, 4], [14, 15], [10, 10]]


def test_gripping_one_dense_generated_wall_carries_samples_and_keeps_the_other_wall():
    assert run("""
const {vertexEdit}=await import('./web/city-tools-overlay.js');
const ring=Array.from({length:100},(_,i)=>[100*Math.cos(i*Math.PI/50),100*Math.sin(i*Math.PI/50)]);
const walls=['w-e1','w-e2'].map((id,i)=>({id,era:'e'+(i+1),ring}));
const header={intent:{walls:[]},plan:{walls}};
const command=vertexEdit(header,'walls','w-e1',0,[120,0],1);
const [first,second]=command.commands.map(c=>c.item);
console.log(JSON.stringify([command.type,first.id,first.circuit.length,first.circuit[0],
 first.circuit[1][0]>ring[1][0],first.circuit.at(-1)[0]>ring.at(-1)[0],
 first.circuit[50]===ring[50],second.id,second.circuit===ring,ring[0]]));
""") == ['batch', 'w-e1', 100, [120, 0], True, True, True, 'w-e2', True, [100, 0]]


def test_a_wall_the_planner_laid_out_is_counted_by_its_planned_line():
    """A walled city from a style (circuit 'rect') or round an era ('auto') read
    "1 wall circuit · 0.0 km" and "Gates 0" beside a wall kilometres long."""
    result = run(EDITOR + """
const intent=editor.fullIntent(header.intent);
const walled={...header,intent:{...intent,walls:[{id:'w1',era:null,circuit:'rect',gates:'auto'},
  {id:'w2',era:null,circuit:[[0,0],[100,0],[100,100],[0,100]],gates:[[0,50]]}]},
 plan:{...header.plan,walls:[{id:'w1',ring:[[0,0],[900,0],[900,900],[0,900]],length_m:3600,gates:[{point:[450,0]},{point:[0,450]}]},
  {id:'citadel-wall-1',line:[[0,0],[9,0]],gates:[]}]}};
const s=editor.cityStats(walled);
out({walls:s.walls,wallLength:s.wallLength,gates:s.gates});
""")
    assert result == {'walls': 2, 'wallLength': 4000, 'gates': 3}

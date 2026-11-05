"""Edits to a city document (web/cartovox-city-commands.js): apply, patch, inverse, undo."""
from city_node import run

SETUP = """
const base=await city.generateCity(inputFor(200000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:60}}));
const shas=d=>Object.fromEntries(d.header.plan.districts.map(x=>[x.id,x.sha256]));
const same=(a,b)=>a.length===b.length&&a.every((v,i)=>v===b[i]);
const biggest=base.header.plan.districts.filter(d=>d.type!=='network').sort((a,b)=>b.people-a.people||a.id.localeCompare(b.id))[0];
const middle=biggest.boundary.reduce((s,p)=>[s[0]+p[0]/biggest.boundary.length,s[1]+p[1]/biggest.boundary.length],[0,0]);
"""


def test_regenerating_one_district_leaves_every_other_chunk_byte_identical():
    result = run(SETUP + """
const before=shas(base);
const started=performance.now();
const {doc:next,patch,inverse}=await commands.apply(base,{type:'regenerate-district',district:biggest.id});
const ms=performance.now()-started;
const after=shas(next);
const others=Object.keys(before).filter(id=>id!==biggest.id);
for(const id of others)assert.ok(same(next.chunks.get(id),base.chunks.get(id)),id);
const entry=next.header.plan.districts.find(d=>d.id===biggest.id);
// The same command with the same seed gives the same district again.
const again=await commands.apply(base,{type:'regenerate-district',district:biggest.id,seed:entry.seed});
out({ms,patch,others:others.every(id=>before[id]===after[id]),changed:before[biggest.id]!==after[biggest.id],revision:entry.revision,
 people:biggest.people,placed:[base.header.population.placed,next.header.population.placed],repeat:again.doc.header.plan.districts.find(d=>d.id===biggest.id).sha256===entry.sha256,
 inverse:Object.keys(inverse.chunks)});
""")
    assert result['patch'] == {'districts': [result['inverse'][0]], 'terrain': False, 'arterials': False}
    assert result['others'] and result['changed'] and result['revision'] == 1 and result['repeat']
    assert result['people'] <= 30000
    # §4: one district of up to 30,000 people in 1.5 s; 1.5x headroom for a busy machine.
    assert result['ms'] < 2250
    assert abs(result['placed'][1] - result['placed'][0]) <= 0.03 * result['placed'][0]


def test_undo_puts_the_city_back_exactly_and_redo_repeats_the_edit():
    result = run(SETUP + """
const history=new commands.CityHistory();
let current=base;
current=(await history.apply(current,{type:'set-district',district:biggest.id,district_type:'park'})).doc;
const parked=current;
current=(await history.apply(current,{type:'add-plaza',point:[middle[0]+40,middle[1]],size:70})).doc;
const undone=(await history.undo(current)).doc;
const first=(await history.undo(undone)).doc;
const redone=(await history.redo(first)).doc;
const chunksSame=(a,b)=>[...a.chunks.keys()].every(id=>same(a.chunks.get(id),b.chunks.get(id)))&&a.chunks.size===b.chunks.size;
out({back:JSON.stringify(first.header)===JSON.stringify(base.header)&&chunksSame(first,base),
 redo:JSON.stringify(redone.header)===JSON.stringify(parked.header)&&chunksSame(redone,parked),
 parkPeople:parked.header.plan.districts.find(d=>d.id===biggest.id).people,canRedo:history.canRedo,canUndo:history.canUndo});
""")
    assert result['back'] and result['redo']
    assert result['parkPeople'] == 0
    assert result['canRedo'] and result['canUndo']


def test_structural_edits_replan_only_the_districts_they_reach():
    result = run(SETUP + """
const total=base.header.plan.districts.length;
const plaza=await commands.apply(base,{type:'add-plaza',point:middle,size:80});
const pattern=await commands.apply(base,{type:'set-pattern',district:biggest.id,pattern:'grid'});
const road=await commands.apply(base,{type:'draw-arterial',points:[[middle[0]-300,middle[1]-40],[middle[0]+300,middle[1]+40]],class:'avenue'});
const landmark=await commands.apply(base,{type:'add-landmark',point:middle,kind:'cathedral'});
const wall=await commands.apply(base,{type:'add-wall',era:base.header.plan.eras[0].id});
const removed=await commands.apply(road.doc,{type:'delete',id:road.doc.header.intent.arterials[0].id});
out({total,plaza:plaza.patch,pattern:pattern.patch,road:road.patch,landmark:landmark.patch.districts,
 roadIntent:road.doc.header.intent.arterials.length,removedSame:JSON.stringify(shas(removed.doc))===JSON.stringify(shas(base)),
 walls:[base.header.plan.walls.length,wall.doc.header.plan.walls.length]});
""")
    assert result['plaza']['districts'] == result['pattern']['districts'] and len(result['plaza']['districts']) == 1
    assert result['landmark'] == result['plaza']['districts']
    # A new road cuts the districts it crosses and joins the network; the rest stay.
    assert result['road']['arterials'] and 'arterials' in result['road']['districts']
    assert 2 <= len(result['road']['districts']) < result['total'] / 2
    assert result['roadIntent'] == 1
    # Deleting the road gives back the very city it was drawn on.
    assert result['removedSame']
    assert result['walls'][1] >= result['walls'][0]


def test_a_locked_district_keeps_its_chunk_through_regenerate_all():
    result = run(SETUP + """
const locked=await commands.apply(base,{type:'lock-district',district:biggest.id});
const all=await commands.apply(locked.doc,{type:'regenerate-all'});
const entry=all.doc.header.plan.districts.find(d=>d.id===biggest.id);
// Open ground (a park, a cemetery) is the same whatever its seed.
const built=base.header.plan.districts.filter(d=>d.type!=='network'&&d.id!==biggest.id&&d.counts.buildings>0).map(d=>d.id);
out({lockPatch:locked.patch.districts,locked:entry.locked===true,kept:entry.sha256===biggest.sha256,
 refilled:built.every(id=>all.patch.districts.includes(id)),network:all.patch.districts.includes('arterials')});
""")
    assert result['lockPatch'] == [] and result['locked'] and result['kept']
    # Every built district but the locked one is filled again; the roads stay.
    assert result['refilled'] and not result['network']


def test_deleting_a_feature_moves_no_other_id():
    result = run(SETUP + """
const id=biggest.id+':building:7';
const {doc:next,patch,inverse}=await commands.apply(base,{type:'delete-feature',id});
const before=doc.decodeChunk(base.chunks.get(biggest.id)),after=doc.decodeChunk(next.chunks.get(biggest.id));
const serials=c=>[...c.buildings.serial];
const kept=serials(before).filter(s=>s!==7);
const entry=next.header.plan.districts.find(d=>d.id===biggest.id);
const people=after.extra.find(([n])=>n==='buildings.people')[2].reduce((n,v)=>n+v,0);
const restored=await commands.apply(next,inverse);
let refused='';
try{await commands.apply(next,{type:'delete-feature',id});}catch(error){refused=error.message;}
out({patch,serials:same(serials(after),kept),next:after.next_serial.buildings===before.next_serial.buildings,
 counts:[before.buildings.count,after.buildings.count],revision:entry.revision,people:[entry.people,people],
 placed:next.header.population.placed===next.header.plan.districts.reduce((n,d)=>n+d.people,0),
 restored:same(restored.doc.chunks.get(biggest.id),base.chunks.get(biggest.id)),refused});
""")
    assert result['patch']['districts'] == [result['patch']['districts'][0]] and len(result['patch']['districts']) == 1
    assert result['serials'] and result['next']
    assert result['counts'][1] == result['counts'][0] - 1 and result['revision'] == 1
    assert result['people'][0] == result['people'][1] and result['placed']
    assert result['restored'] and 'no longer' in result['refused']


def test_unknown_commands_and_districts_are_refused():
    result = run(SETUP + """
const refused=[];
for(const command of [{type:'explode'},{type:'regenerate-district',district:'nowhere'},{type:'delete',id:'never-drawn'},
 {type:'draw-arterial',points:[[0,0]]},{type:'paint-district',polygon:[[0,0],[1,1]]}]){
 try{await commands.apply(base,command);refused.push('');}catch(error){refused.push(error.message);}
}
out({refused});
""")
    assert all(result['refused']), result['refused']

"""Edits to a city document (web/cartovox-city-commands.js): apply, patch, inverse, undo."""
import json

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
// A palace, not a cathedral: the block at the district's middle may already be its
// principal church, and a cathedral there changes nothing to replan.
const landmark=await commands.apply(base,{type:'add-landmark',point:middle,kind:'palace'});
const wall=await commands.apply(base,{type:'add-wall',era:base.header.plan.eras[0].id});
const removed=await commands.apply(road.doc,{type:'delete',id:road.doc.header.intent.arterials[0].id});
out({total,plaza:plaza.patch,pattern:pattern.patch,road:road.patch,landmark:landmark.patch.districts,
 roadIntent:road.doc.header.intent.arterials.length,removedSame:JSON.stringify(shas(removed.doc))===JSON.stringify(shas(base)),
 walls:[base.header.plan.walls.length,wall.doc.header.plan.walls.length]});
""")
    # A plaza also cuts the arterial network where its works would cross, so the
    # network's own chunk changes with the district that owns the square.
    plaza_districts = [d for d in result['plaza']['districts'] if d != 'arterials']
    assert len(result['pattern']['districts']) == 1
    assert result['pattern']['districts'][0] in plaza_districts
    assert result['pattern']['districts'][0] in result['landmark']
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
// Open ground (a park, a cemetery, an open place between the roads with its church) is
// the same whatever its seed.
const built=base.header.plan.districts.filter(d=>d.type!=='network'&&!d.place&&d.id!==biggest.id&&d.counts.buildings>0).map(d=>d.id);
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


GROUND = """
const editsOn=(hill)=>({terrainEdits:[
 {op:'water',kind:'lake',polygon:[[300,-200],[700,-200],[700,200],[300,200]],name:'Mere'},
 ...(hill?[{op:'raise',centre:[-600,300],radius:150,amount_m:80}]:[])]});
const flat=terrain.flatField({extent:[-5000,-5000,10000,10000],cellM:10,heightM:20});
const files=terrain.fieldToDocument(flat);
const start=await city.generateCity({...inputFor(60000),terrain:{meta:files.meta,height:files.height,water:files.water},intent:editsOn(false)});
const sameDoc=(a,b)=>same(a.terrainFiles.height,b.terrainFiles.height)&&JSON.stringify(a.terrainFiles.water)===JSON.stringify(b.terrainFiles.water)
 &&a.chunks.size===b.chunks.size&&[...a.chunks.keys()].every(id=>b.chunks.has(id)&&same(a.chunks.get(id),b.chunks.get(id)));
"""


def test_terrain_edits_are_applied_to_the_unedited_ground_at_every_replan():
    """Two replans with the same edits give the same ground and chunks, byte for byte."""
    result = run(SETUP + GROUND + """
const once=await commands.apply(start,{type:'set-intent',intent:start.header.intent});
const twice=await commands.apply(once.doc,{type:'set-intent',intent:once.doc.header.intent});
// A page that replans through generateCity from the document's own input does the same,
// and so does one that sends the edited ground without the ground under it.
const regenerated=await city.generateCity(commands.cityInput(twice.doc));
const {base:_,...noBase}=twice.doc.terrainFiles;
const bare=await city.generateCity(commands.cityInput({...twice.doc,terrainFiles:noBase}));
const lake=start.terrain.water.find(w=>w.name==='Mere');
out({commands:commands.COMMANDS.includes('set-intent'),base:start.header.terrain.base,hasBase:!!start.terrainFiles.base,
 lake:!!lake,lakes:start.terrain.water.filter(w=>w.name==='Mere').length,
 stable:sameDoc(start,once.doc)&&sameDoc(once.doc,twice.doc)&&sameDoc(twice.doc,regenerated),
 bare:same(bare.terrainFiles.height,start.terrainFiles.height),
 patches:[once.patch,twice.patch],
 baseFlat:new Int16Array(start.terrainFiles.base.height.slice().buffer).every(v=>v===200),
 edited:new Int16Array(start.terrainFiles.height.slice().buffer).some(v=>v<200)});
""")
    assert result['commands'] and result['base'] == 'terrain/base.i16.gz' and result['hasBase']
    assert result['lake'] and result['lakes'] == 1
    assert result['stable'] and result['bare']
    assert result['patches'] == [{'districts': [], 'terrain': False, 'arterials': False}] * 2
    assert result['baseFlat'] and result['edited']


def test_a_drawn_hill_replans_the_districts_it_reaches_and_undo_restores_the_ground():
    result = run(SETUP + GROUND + """
const history=new commands.CityHistory();
const hill=await history.apply(start,{type:'set-intent',intent:editsOn(true)});
const back=(await history.undo(hill.doc)).doc;
const peak=hill.doc.terrain.heightAt([-600,300]),before=start.terrain.heightAt([-600,300]);
// A hill out in the country beyond the city's reach changes the ground and nothing else.
const far=await commands.apply(start,{type:'set-intent',intent:{terrainEdits:[...editsOn(false).terrainEdits,{op:'raise',centre:[4200,4200],radius:300,amount_m:40}]}});
out({terrain:hill.patch.terrain,changed:hill.patch.districts.length,rise:peak-before,far:far.patch,
 back:sameDoc(back,start)&&JSON.stringify(back.header)===JSON.stringify(start.header),
 provenance:hill.doc.header.terrain.provenance.filter(r=>r.source==='authored').map(r=>r.op)});
""")
    assert result['terrain'] and result['changed'] > 0
    assert result['far'] == {'districts': [], 'terrain': True, 'arterials': False}
    assert 79 <= result['rise'] <= 81
    assert result['back']
    assert result['provenance'] == ['water', 'raise']


def test_a_local_terrain_edit_replans_only_the_districts_it_reaches():
    """A hill, a pond or a cliff drawn in a 60,000-person city once replanned most of it."""
    result = run(SETUP + GROUND + """
const rows=[];
for(const edit of [{op:'raise',centre:[-600,300],radius:150,amount_m:80},{op:'raise',centre:[-600,300],radius:300,amount_m:40},
 {op:'water',kind:'lake',polygon:[[-700,200],[-500,200],[-500,400],[-700,400]],name:'Pond'},{op:'cliff',line:[[-800,200],[-500,400]],drop_m:12}]){
 const {doc:next,patch}=await commands.apply(start,{type:'set-intent',intent:{terrainEdits:[...editsOn(false).terrainEdits,edit]}});
 const before=new Set(start.header.plan.districts.map(d=>d.id)),after=new Set(next.header.plan.districts.map(d=>d.id));
 // The open places left between the roads where the edit cut its ground count with it.
 const places=new Set([...start.header.plan.districts,...next.header.plan.districts].filter(d=>d.place).map(d=>d.id));
 const changed=patch.districts.filter(id=>id!=='arterials'&&!places.has(id));
 const kept=[...before].filter(id=>id!=='arterials'&&!changed.includes(id));
 rows.push({op:edit.op,changed:changed.length,gone:changed.filter(id=>!after.has(id)).length,made:changed.filter(id=>!before.has(id)).length,
  identical:kept.every(id=>same(start.chunks.get(id),next.chunks.get(id))),people:[start.header.population.placed,next.header.population.placed],
  sheet:JSON.stringify(next.header.frame.extent)===JSON.stringify(start.header.frame.extent)});
}
// Taking the edit away again gives back the city it was drawn on.
const pond=await commands.apply(start,{type:'set-intent',intent:{terrainEdits:[...editsOn(false).terrainEdits,{op:'water',kind:'lake',polygon:[[-700,200],[-500,200],[-500,400],[-700,400]]}]}});
const back=await commands.apply(pond.doc,{type:'set-intent',intent:start.header.intent});
out({rows,total:start.header.plan.districts.length,back:back.doc.header.plan.districts.filter(d=>d.sha256!==start.header.plan.districts.find(x=>x.id===d.id)?.sha256).length});
""")
    for row in result['rows']:
        # The districts the edit stands in (a district cut in two counts once), and only those.
        assert row['changed'] - min(row['gone'], row['made']) <= 4, row
        assert row['identical'] and row['sheet'], json.dumps(row)
        # The people the edit's ground held are housed beside it.
        assert abs(row['people'][1] - row['people'][0]) <= 0.005 * row['people'][0], row
    assert result['total'] >= 12
    assert result['back'] == 0


def test_ground_drawn_before_the_first_plan_shapes_a_blank_city():
    """No site: the page sketches on flat ground, then generates with the edits."""
    result = run("""
const geom=await import('./web/cartovox-settlement-geom.js');
const intent={terrainEdits:[{op:'water',kind:'lake',polygon:[[-2000,-300],[2000,-300],[2000,-150],[-2000,-150]],name:'Long Water'}],
 arterials:[],districts:[]};
const made=await city.generateCity({...inputFor(45000),terrain:null,intent});
let wet=0,n=0;
for(const bytes of made.chunks.values()){
 const c=doc.decodeChunk(bytes),t=c.buildings;
 for(let i=0;i<t.count;i++){
  const ring=[];for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v]+c.origin[0],t.coords[2*v+1]+c.origin[1]]);
  n++;if(made.terrain.isWet(geom.centroid(ring)))wet++;
 }
}
// A sketch: the frame, the flat ground and the intent, with no districts planned yet.
const sketch={...made.header,plan:{...made.header.plan,districts:[]},index:{tile_m:512,tiles:{}},stats:{districts:0}};
doc.validateHeader(sketch);
out({n,wet,base:made.header.terrain.base,water:made.terrain.water.map(w=>w.name),sketch});
""")
    assert result['n'] > 2000 and result['wet'] == 0
    assert result['base'] == 'terrain/base.i16.gz' and result['water'] == ['Long Water']
    from world import city_document
    city_document.validate_header(result['sketch'])


def test_the_header_keeps_the_places_tongue_realm_and_the_authors_locks():
    result = run("""
const recipe=recipeFor(40000,{worldContext:{version:1,design:{forest_fraction:.2,farm_fraction:.3},
 culture:{tongue_id:'t-3',tongue:'Old Varric',realm_id:'r-7',realm:'Varr',people:'Varri'}}});
const made=await city.generateCity({version:1,recipe,author:{locks:['d1:building:4']}});
const next=await commands.apply(made,{type:'add-plaza',point:[0,0],size:60});
out({culture:made.header.culture,author:made.header.author,kept:next.doc.header.author});
""")
    assert result['culture'] == {'people': 'Varri', 'tongue_id': 't-3', 'tongue': 'Old Varric', 'realm_id': 'r-7', 'realm': 'Varr'}
    assert result['author'] == result['kept'] == {'locks': ['d1:building:4']}


def test_a_new_population_is_a_whole_new_plan():
    result = run(SETUP + """
const grown={...base,header:{...base.header,recipe:{...base.header.recipe,settlement:{...base.header.recipe.settlement,population:260000}},
 population:{...base.header.population,target:260000}}};
const {doc:next,patch}=await commands.apply(grown,{type:'set-intent',intent:base.header.intent});
out({target:next.header.population.target,placed:next.header.population.placed,changed:patch.districts.length,
 total:base.header.plan.districts.length});
""")
    assert result['target'] == 260000 and abs(result['placed'] - 260000) <= 0.03 * 260000
    assert result['changed'] >= result['total'] * .9


LOCKS = """
const geom=await import('./web/cartovox-settlement-geom.js');
const featureRing=(chunk,cls,serial)=>{const t=chunk[cls],k=t.serial.indexOf(serial);if(k<0)return null;const out=[];for(let v=t.offsets[k];v<t.offsets[k+1];v++)out.push([+(t.coords[2*v]+chunk.origin[0]).toFixed(2),+(t.coords[2*v+1]+chunk.origin[1]).toFixed(2)]);return out;};
async function lockAndRegenerate(start,district){
 const chunk=doc.decodeChunk(start.chunks.get(district)),b=chunk.buildings,st=chunk.streets;
 const picks=[b.serial[Math.floor(b.count/3)],b.serial[Math.floor(2*b.count/3)]],street=st.serial[Math.floor(st.count/2)];
 const locks=[...picks.map(s=>`${district}:building:${s}`),`${district}:street:${street}`];
 const locked={...start,header:{...start.header,author:{locks}}};
 const {doc:next,patch}=await commands.apply(locked,{type:'regenerate-district',district});
 const after=doc.decodeChunk(next.chunks.get(district));
 const same=(cls,s)=>JSON.stringify(featureRing(chunk,cls,s))===JSON.stringify(featureRing(after,cls,s));
 // No planned building stands on a locked one.
 const lockedRings=picks.map(s=>featureRing(after,'buildings',s));
 let clashes=0;
 for(let i=0;i<after.buildings.count;i++){
  if(picks.includes(after.buildings.serial[i]))continue;
  const ring=featureRing(after,'buildings',after.buildings.serial[i]),c=geom.centroid(ring);
  if(lockedRings.some(r=>r&&geom.pointInRing(c,r)))clashes++;
 }
 const serials=[...after.buildings.serial];
 return {districts:next.header.plan.districts.length,changed:patch.districts.includes(district),kept:picks.every(s=>same('buildings',s))&&same('streets',street),clashes,
  unique:new Set(serials).size===serials.length,next:after.next_serial.buildings>Math.max(...serials),
  others:[...after.buildings.serial].filter(s=>!picks.includes(s)).some(s=>JSON.stringify(featureRing(after,'buildings',s))!==JSON.stringify(featureRing(chunk,'buildings',s))),
  stale:(await commands.apply(next,{type:'add-plaza',point:[1e5,1e5],size:60}).catch(()=>null))===null};
}
"""


def test_locked_streets_and_buildings_keep_their_place_and_ids_through_a_replan():
    result = run(SETUP + LOCKS + """
const bounded=await lockAndRegenerate(base,biggest.id);
const town=await city.generateCity(inputFor(20000));
const whole=await lockAndRegenerate(town,'d1');
// A lock alone does not make the district stale: an edit elsewhere keeps its chunk.
const lockedBase={...base,header:{...base.header,author:{locks:[`${biggest.id}:building:3`]}}};
const elsewhere=await commands.apply(lockedBase,{type:'set-pattern',district:base.header.plan.districts.find(d=>d.type!=='network'&&d.id!==biggest.id).id,pattern:'grid'});
out({bounded,whole,untouched:!elsewhere.patch.districts.includes(biggest.id)});
""")
    for name in ('bounded', 'whole'):
        row = result[name]
        assert row['changed'] and row['others'], row
        assert row['kept'] and row['clashes'] == 0 and row['unique'] and row['next'], row
    assert result['untouched']
    # Regenerating a town planned whole regenerates it whole: it does not become a city of districts.
    assert result['whole']['districts'] == 1


CANYON = """
const canyon=(line,seed=81)=>({version:1,recipe:{...recipeFor(3000),seed},intent:{terrainEdits:[
 {op:'valley',line,radius:260,amount_m:140},{op:'river',line,width_m:14}]}});
"""


def test_a_canyon_towns_floor_holds_its_people_and_a_replan_keeps_where_they_moved():
    result = run(CANYON + """
// A canyon closed at both ends: its floor is a hole in the steep ground round it.
const closed=await city.generateCity(canyon([[-1500,0],[1500,0]]));
// A canyon running off the sheet, one of whose floor districts has no room for its share.
const open=await city.generateCity(canyon([[-5000,0],[5000,0]]));
const row=d=>({id:d.id,asked:d.people_asked,placed:d.people,extra:d.people_extra||0,sha:d.sha256});
const rows=open.header.plan.districts.filter(d=>d.boundary).map(row);
const other=rows.filter(r=>!r.extra).sort((a,b)=>b.asked-a.asked)[0];
const {doc:next}=await commands.apply(open,{type:'set-pattern',district:other.id,pattern:'grid'});
out({closed:closed.header.population.placed,closedRows:closed.header.plan.districts.filter(d=>d.boundary).map(row),
 open:open.header.population.placed,rows,other:other.id,after:next.header.plan.districts.filter(d=>d.boundary).map(row)});
""", timeout=300)
    # The closed canyon's floor district (1,752 people) built nothing: the steep sides'
    # outline had no hole for the floor they ring, so all of it read as steep.
    assert result['closed'] >= 2995, result
    assert all(r['placed'] == r['asked'] for r in result['closedRows']), result
    # The open canyon placed 2,768 of 3,000; the people its narrow floor district had no
    # room for live in the nearest district with room, which records them as moved.
    assert result['open'] >= 2995, result
    moved = [r for r in result['rows'] if r['extra']]
    short = sum(r['asked'] - r['placed'] for r in result['rows'])
    assert moved and short > 100 and sum(r['extra'] for r in moved) == short, result
    # Redrawing another district moves nobody again: the moved-into district is kept byte
    # for byte with its extra, and the city still houses everyone.
    after = {r['id']: r for r in result['after']}
    for r in moved:
        assert after[r['id']]['sha'] == r['sha'] and after[r['id']]['extra'] == r['extra'], result
    before = {r['id']: r for r in result['rows']}
    assert after[result['other']]['sha'] != before[result['other']]['sha'], result


def test_a_district_redrawn_with_less_room_is_offered_a_rebalance_never_made_unasked():
    result = run(CANYON + """
const open=await city.generateCity(canyon([[-5000,0],[5000,0]]));
// The canyon's largest floor district drawn again with a seed that builds far fewer houses.
const big=open.header.plan.districts.filter(d=>d.boundary&&!d.place).sort((a,b)=>b.people_asked-a.people_asked)[0];
// (The first seed from 13 up that does: which seeds build poorly depends on the footprint.)
let lost=null;
for(let seed=13;seed<60&&!lost;seed++){
 const {doc}=await commands.apply(open,{type:'regenerate-district',district:big.id,seed});
 if(open.header.population.placed-doc.header.population.placed>=300)lost=doc;
}
const offer=commands.townShortfall(lost.header);
const {doc:fixed,patch}=await commands.apply(lost,{type:'rebalance-town'});
const shas=d=>Object.fromEntries(d.header.plan.districts.map(x=>[x.id,x.sha256]));
const before=shas(lost),after=shas(fixed);
let refused=null;
try{await commands.apply(fixed,{type:'rebalance-town'});}catch(error){refused=error.message;}
out({placed:[open.header.population.placed,lost.header.population.placed,fixed.header.population.placed],offer,refilled:patch.districts,
 big:big.id,kept:Object.keys(before).filter(id=>!patch.districts.includes(id)).every(id=>before[id]===after[id]),
 after:commands.townShortfall(fixed.header),refused,
 extras:Object.fromEntries(fixed.header.plan.districts.filter(d=>d.people_extra).map(d=>[d.id,d.people_extra]))});
""", timeout=300)
    first, lost, fixed = result['placed']
    # A district drawn again with a new seed lost hundreds of people, and they were not
    # moved anywhere: the town is offered the move, which is not made until asked.
    assert first - lost >= 300 and result['offer']['short'] == 3000 - lost, result
    assert result['offer']['moved'] > 0 and result['big'] not in result['offer']['moves'], result
    # Rebalancing fills again only the districts that take people; the short district and
    # every other keep their chunks byte for byte, and the moves are kept as extras.
    assert fixed == lost + result['offer']['moved'], result
    assert sorted(result['refilled']) == sorted(result['offer']['moves']) and result['kept'], result
    assert result['after']['moved'] == 0 and result['refused'], result


def test_undo_a_cathedral_in_an_eight_thousand_person_town():
    result = run("""
const base=await city.generateCity(inputFor(8000));
const history=new commands.CityHistory();
const church=await history.apply(base,{type:'add-landmark',kind:'cathedral',point:[35,40]});
const back=await history.undo(church.doc);
assert.equal(church.doc.header.intent.landmarks.length,1);
assert.deepEqual(back.doc.header,base.header);
assert.deepEqual(back.doc.chunks,base.chunks);
out(true);
""")
    assert result

"""A small edit must not trade the whole-town plan for another town."""
import pytest

from city_node import run


def test_a_cathedral_does_not_rebuild_the_town():
    row = run("""
const {measure}=await import('./tools/city_edit_locality.mjs');
out((await measure(8000,'none',{only:'add-landmark'}))[0]);
""")
    assert row['same'] >= .90, row
    assert row['anchors'] >= .90 and row['ids'] >= .90
    assert row['after'] <= row['before'] * 1.08
    assert not row['walls'] and row['restored']


def test_first_wards_preserve_town_buildings_and_links():
    run("""
const input=inputFor(8000),first=plan.planCity(input);
const whole=fill.fillDistrict(first.districts[0]).chunk;
const made=await city.generateCity(input);
assert.ok(made.chunks.size>=3&&made.chunks.size<=12);
const seen=new Set(),roads=new Set();
let seams=0;
for(const d of made.header.plan.districts){
 assert.ok(d.boundary.length>=3);
 const c=doc.decodeChunk(made.chunks.get(d.id));
 const t=c.buildings,u=whole.buildings;
 for(let i=0;i<t.count;i++){
  const j=t.serial[i];
  assert.ok(!seen.has(j));seen.add(j);
  for(const [key] of doc.CLASSES.buildings.columns){
   if(['coords','offsets','ranges','range_offsets'].includes(key))continue;
   if(key==='lot')assert.equal(c.lots.serial[t.lot[i]],whole.lots.serial[u.lot[j]]);
   else assert.equal(t[key][i],u[key][j]);
  }
  for(const [key,offsets,n] of [['coords','offsets',2],['ranges','range_offsets',4]])
   assert.deepEqual(t[key].slice(n*t[offsets][i],n*t[offsets][i+1]),u[key].slice(n*u[offsets][j],n*u[offsets][j+1]));
 }
 for(const i of c.streets.serial){assert.ok(!roads.has(i));roads.add(i);}
 seams+=c.extra.find(([key])=>key==='streets.locked_id')?.[2].filter(Boolean).length||0;
}
assert.equal(seen.size,whole.buildings.count);
assert.equal(roads.size,whole.streets.count);
assert.ok(seams>0);
out({});
""")


@pytest.mark.parametrize('water', ['none', 'river', 'coast'])
def test_cathedral_changes_only_its_site_and_a_district_refill_holds_the_through_streets(water):
    run(f"const surface='{water}';" + """
const input=inputFor(8000,surface==='none'?{}:{waterSystem:{version:1,basis:'authored',surface,bearingDeg:30}});
const made=await city.generateCity(input);
const ward=made.header.plan.districts.find(d=>d.counts.buildings>20);
const old=doc.decodeChunk(made.chunks.get(ward.id)),point=doc.buildingPlace(old,5).at;
const runner={...city.inlineRunner,plan:()=>assert.fail('local changes cannot plan the city again')};
const church=await commands.apply(made,{type:'add-landmark',point,kind:'cathedral'},{runner});
assert.ok(church.patch.districts.length<made.chunks.size);
const loc=doc.parseFeatureId(Object.values(church.doc.header.plan.placements)[0]);
const c=doc.decodeChunk(church.doc.chunks.get(loc.district));
assert.equal(c.enums['buildings.kind'][c.buildings.kind[c.buildings.serial.indexOf(loc.serial)]],'church');
for(const [key,bytes] of made.chunks)if(!church.patch.districts.includes(key))assert.equal(church.doc.chunks.get(key),bytes);
const changed=await commands.apply(made,{type:'regenerate-district',district:ward.id},{runner});
const fresh=doc.decodeChunk(changed.doc.chunks.get(ward.id));
assert.deepEqual(changed.patch.districts,[ward.id]);
let held=0;
for(let i=0;i<old.streets.count;i++){
 if(!['royal','main'].includes(old.enums['streets.class'][old.streets.class[i]]))continue;
 const k=fresh.streets.serial.indexOf(old.streets.serial[i]);
 assert.ok(k>=0);
 const a=doc.ringOf(old,'streets',i),b=doc.ringOf(fresh,'streets',k);
 assert.equal(a.length,b.length);
 assert.ok(a.flat().every((x,j)=>Math.abs(x-b.flat()[j])<.001));held++;
}
assert.ok(held>0);
out({});
""")


def test_a_painted_park_only_clears_its_own_outline():
    rows = run("""
const {measure}=await import('./tools/city_edit_locality.mjs');
out(await Promise.all(['none','river','coast'].map(async w=>(await measure(8000,w,{only:'paint-district'}))[0])));
""")
    for row in rows:
        assert row['same'] > .9 and row['after'] >= row['before'], row
        assert row['restored']


def test_enclosures_are_remembered_and_only_added_on_request():
    run("""
for(const population of [8000,60000]){
 const base=await city.generateCity(inputFor(population));
 const {intent,plan:layout}=base.header;
 assert.ok(intent.eras.length);
 if(population===8000){
  assert.ok(!intent.eras.some(e=>e.walled));
  assert.deepEqual(intent.walls,[]);
 }else assert.ok(intent.walls.length);
 const ring=[[-700,-700],[700,-700],[700,700],[-700,700]];
 const changed=await commands.apply(base,{type:'add-wall',id:'outer',circuit:ring});
 assert.ok(changed.doc.header.plan.walls.some(w=>w.id==='outer'));
 const cleared=await commands.apply(changed.doc,{type:'set-intent',intent:{...intent,walls:[]}});
 assert.equal(cleared.doc.header.plan.walls.length,0);
 const road=await commands.apply(cleared.doc,{type:'draw-arterial',points:[[0,0],[100,100]]});
 assert.equal(road.doc.header.plan.walls.length,0);
}
out({});
""")


def test_named_house_and_its_trade_survive_ten_edits_from_a_legacy_single_chunk():
    run("""
const editor=await import('./web/city-editor.js');
const old=await wholeTown(inputFor(8000)),c=doc.decodeChunk(old.chunks.get('d1'));
const i=Array.from(c.buildings.serial,(_,i)=>i).sort((a,b)=>{
 const radius=i=>doc.buildingPlace(c,i).at.reduce((sum,x)=>sum+x*x,0);
 return radius(b)-radius(a);
})[0];
const house=doc.buildingPlace(c,i),id=doc.featureId('d1','buildings',c.buildings.serial[i]);
old.names={version:1,names:{[id]:'Rose House',[id+':keeper']:'Edith',[id+':sign']:'Thistle'},locked:[id]};
let cur=old,seed=493;
const random=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296);
const undo=[];
for(let k=0;k<10;k++){
 const [x,y]=[random()*260-130,random()*260-130],kind=Math.floor(random()*3);
 const command={type:'intent.add',collection:['landmarks','plazas','arterials'][kind],
  item:{id:'f'+k,...[{point:[x,y],kind:'cathedral'},{point:[x,y],size:32},
   {points:[[x-20,y],[x+25,y+5]],class:'avenue'}][kind]}};
 const change=await editor.applyCommand(cur,command);
 cur=change.doc;undo.push(change.inverse);
 const key=cur.names.locked[0];
 assert.ok(!key.startsWith('d1:'));
 assert.deepEqual(cur.names.names,{[key]:'Rose House',[key+':keeper']:'Edith',[key+':sign']:'Thistle'});
 const ref=doc.parseFeatureId(key),now=doc.decodeChunk(cur.chunks.get(ref.district));
 assert.deepEqual(doc.buildingPlace(now,now.buildings.serial.indexOf(ref.serial)),house);
 assert.equal(doc.namesForSave(cur).names[house.anchor],'Rose House');
}
while(undo.length)cur=(await editor.applyCommand(cur,undo.pop())).doc;
assert.deepEqual(cur.names,old.names);
assert.deepEqual(cur.chunks,old.chunks);
out({});
""")


def test_a_ward_refill_keeps_a_locked_buildings_extra_columns_and_author_entry():
    run("""
const made=await city.generateCity(inputFor(8000));
const [id,bytes]=made.chunks.entries().next().value,c=doc.decodeChunk(bytes);
const {anchor,at}=doc.buildingPlace(c,0),serial=c.buildings.serial[0];
const details={at,name:'The Swan',use:'inn',occupants:{},scenes:{plans:'scene_123'}};
const lock=doc.featureId(id,'buildings',serial);
made.header.author={locks:[lock],buildings:{[anchor]:details}};
const uses=new Uint8Array(c.buildings.count);uses[0]=1;
c.extra.push(['buildings.use','u8',uses],['buildings.anchor','u32',Uint32Array.from(uses,x=>x*parseInt(anchor,16))]);
c.enums['buildings.use']=['home','inn'];
made.chunks.set(id,doc.encodeChunk(c));
const {doc:next}=await commands.apply(made,{type:'regenerate-district',district:id});
const fresh=doc.decodeChunk(next.chunks.get(id));
const i=fresh.buildings.serial.indexOf(serial);
assert.ok(i>=0);
assert.equal(fresh.extra.find(([key])=>key==='buildings.anchor')[2][i],parseInt(anchor,16));
assert.equal(fresh.enums['buildings.use'][fresh.extra.find(([key])=>key==='buildings.use')[2][i]],'inn');
assert.deepEqual(next.header.author.buildings[anchor],details);
out({});
""")


def test_ward_traversal_keeps_the_river_outfalls_at_equal_elevations():
    run("""
const ug=await import('./web/cartovox-city-underground.js');
const input=inputFor(3000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:22}});
const source=ug.planUnderground(await wholeTown(input));
const split=ug.planUnderground(await city.generateCity(input));
assert.deepEqual(split.outfalls.map(o=>o.into),source.outfalls.map(o=>o.into));
assert.ok(ug.sewersFall(split));
out({});
""")


def test_a_placed_landmark_survives_regenerating_its_district_and_can_still_be_deleted():
    run("""
const base=await city.generateCity(inputFor(60000));
const ward=base.header.plan.districts.find(d=>d.counts.buildings>20);
const c=doc.decodeChunk(base.chunks.get(ward.id)),point=doc.buildingPlace(c,4).at;
const site=await commands.apply(base,{type:'add-landmark',point,id:'spire',kind:'cathedral'});
const {district}=doc.parseFeatureId(site.doc.header.plan.placements.spire);
const {doc:changed}=await commands.apply(site.doc,{type:'regenerate-district',district});
const ref=doc.parseFeatureId(changed.header.plan.placements.spire);
const check=d=>doc.decodeChunk(d.chunks.get(ref.district)).buildings.serial.includes(ref.serial);
assert.ok(check(changed));
const {doc:removed}=await commands.apply(changed,{type:'delete',id:'spire'});
assert.ok(!check(removed));
out({});
""")


def test_rehousing_and_a_square_stay_local_to_an_existing_town():
    run("""
const base=await city.generateCity(inputFor(8000));
const runner={...city.inlineRunner,plan:()=>assert.fail('cannot replace the town plan')};
const road=await commands.apply(base,{type:'draw-arterial',points:[[-120,0],[120,0]]},{runner});
const square=await commands.apply(road.doc,{type:'add-plaza',point:[0,0],size:40},{runner});
const streets=square.doc.header.plan.arterials.edges.filter(e=>e.kind==='author');
assert.equal(streets.length,2);
assert.ok(streets[0].points.at(-1)[0]<0&&streets[1].points[0][0]>0);
const [a,b]=base.header.plan.districts;
a.people_asked+=15;b.people_room=40;
base.header.population.placed-=15;
const housed=await commands.apply(base,{type:'rebalance-town'},{runner});
assert.deepEqual(housed.patch.districts,[b.id]);
assert.equal(housed.doc.header.plan.districts.find(d=>d.id===b.id).people_extra,15);
out({});
""")


def test_painting_a_water_stroke_only_replans_touched_wards_and_undo_restores_the_ground():
    run("""
const editor=await import('./web/city-editor.js');
for(const population of [8000,30000]){
 const base=await city.generateCity(inputFor(population));
 const ward=base.header.plan.districts.filter(d=>d.type!=='network'&&d.counts.buildings>=5).at(-1);
 const [x,y]=doc.buildingPlace(doc.decodeChunk(base.chunks.get(ward.id)),4).at;
 const item={op:'stroke',id:'t1',line:[[x,y],[x+30,y]],brush:'water',radius:25,strength:.5,hardness:.5,seed:42};
 const result=await editor.applyCommand(base,{type:'intent.add',collection:'terrainEdits',item});
 assert.ok(result.doc.terrain.isWet([x,y]));
 assert.ok(result.patch.districts.length>0&&result.patch.districts.length<base.chunks.size);
 for(const [id,bytes] of base.chunks)if(!result.patch.districts.includes(id))assert.deepEqual(result.doc.chunks.get(id),bytes);
 const undo=await editor.applyCommand(result.doc,result.inverse);
 assert.deepEqual(undo.doc.terrainFiles.height,base.terrainFiles.height);
 assert.deepEqual(undo.doc.terrainFiles.water,base.terrainFiles.water);
 assert.deepEqual(undo.doc.header.plan,base.header.plan);
}
out({});
""")


def test_a_road_on_a_city_of_an_earlier_version_leaves_the_city_as_it_was():
    """An earlier version planned a town of 8,000 in districts, this one as a
    whole. The first road drawn on such a city, opened from its file, gave it
    other walls, another castle and other quarters."""
    run("""
const made=await city.generateCity(inputFor(8000));
const old={...made,header:structuredClone(made.header)};
delete old.header.plan.town_wards;
delete old.terrain;
const lay=old.header.plan;
const known=lay.arterials.edges.length;
lay.arterials.edges.push({id:'r1-2',points:[[-300,900],[300,900]],class:'royal',width:9,kind:'radial'});
const points=[[-60,700],[0,640],[80,700]];
const drawn=await commands.apply(old,{type:'draw-arterial',id:'mine',points,class:'avenue'},{});
const at=h=>h.plan.districts.filter(d=>d.type!=='network').map(d=>[d.id,JSON.stringify(d.boundary)]);
assert.deepEqual(at(drawn.doc.header),at(old.header));
assert.deepEqual(drawn.doc.header.plan.walls,old.header.plan.walls);
const kept=at(old.header).filter(([id])=>drawn.doc.chunks.get(id)===old.chunks.get(id)).length;
assert.ok(kept>=at(old.header).length/2,'most quarters are untouched');
const edges=drawn.doc.header.plan.arterials.edges;
assert.ok(edges.some(e=>e.id==='r1-2'),'its own main roads stay');
assert.equal(edges.filter(e=>e.id==='mine').length,1);
// Moved and drawn again, the author's road is there once.
const again=await commands.apply(drawn.doc,{type:'draw-arterial',id:'mine',points:points.map(p=>[p[0],p[1]+20]),class:'avenue'},{});
assert.equal(again.doc.header.plan.arterials.edges.filter(e=>e.id==='mine').length,1);
const back=await commands.apply(drawn.doc,drawn.inverse,{});
assert.deepEqual(back.doc.header,old.header);
// Regenerating it is still a new city.
const fresh=await commands.apply(old,{type:'regenerate-all',seed:7},{});
assert.notDeepEqual(at(fresh.doc.header),at(old.header));
out({});
""")


def test_a_road_drawn_through_the_wall_has_a_gate():
    """Drawn through a town's own wall, a high street ended at the stones."""
    run("""
const made=await city.generateCity(inputFor(8000,{settlement:{name:'Walled',population:8000,walls:true}}));
const wall=made.header.plan.walls.find(w=>!w.citadel);
const far=wall.ring.reduce((a,b)=>Math.hypot(...b)>Math.hypot(...a)?b:a);
const points=[far.map(v=>v*1.3),far.map(v=>v*.7)];
const drawn=await commands.apply(made,{type:'draw-arterial',id:'mine',points,class:'high'},{});
const gates=h=>h.plan.walls.find(w=>w.id===wall.id).gates;
const near=g=>Math.hypot(g.point[0]-far[0],g.point[1]-far[1])<30;
assert.ok(gates(drawn.doc.header).some(near));
const gone=await commands.apply(drawn.doc,{type:'delete',id:'mine'},{});
assert.ok(!gates(gone.doc.header).some(g=>g.arterial==='mine'));
out({});
""")

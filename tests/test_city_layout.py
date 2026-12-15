"""TT-3. Layout controls must affect the saved geometry."""
from city_node import run


def test_main_square_shapes_reserve_their_actual_ground():
    run("""
const {area,centroid,pointInRing}=await import('./web/cartovox-settlement-geom.js');
const areas=[];
for(const [square,n] of Object.entries({square:4,round:40,rectangle:4,oval:40,octagon:8,diamond:4})){
 const input=inputFor(8000);
 input.recipe.settlement.layoutOptions={square};
 const made=await city.generateCity(input);
 const {ring}=made.header.plan.squares.find(s=>s.id==='layout-square');
 assert.equal(ring.length,n,square);
 areas.push(Math.round(area(ring)));
 for(const bytes of made.chunks.values()){
  const c=doc.decodeChunk(bytes);
  for(let i=0;i<c.buildings.count;i++)
   assert.ok(!pointInRing(centroid(doc.ringOf(c,'buildings',i)),ring),square);
 }
}
assert.equal(new Set(areas).size,6);
""")


def test_inside_and_outside_follow_real_wall_and_local_overrides_win():
    run("""
const {pointInRing}=await import('./web/cartovox-settlement-geom.js');
const input=inputFor(30000);
input.recipe.settlement.layoutOptions={inside:'avenues',outside:'mixed'};
input.intent={walls:[{id:'wall',circuit:[[-210,-210],[210,-210],[210,210],[-210,210],[-210,-210]],gates:'auto'}]};
const p=plan.planCity(input);
const wards=p.districts.filter(d=>d.boundary&&!d.shanty);
const wall=p.layout.walls.find(w=>w.id==='wall');
const seen=new Set();
for(const d of wards){
 const pattern=pointInRing(d.centre,wall.ring)?'avenues':'mixed';
 assert.equal(d.pattern,pattern,d.district);
 seen.add(pattern);
}
assert.equal(seen.size,2);
input.intent.districts=[{id:wards[0].district,pattern:'linear'}];
assert.equal(plan.planCity(input).districts.find(d=>d.district===wards[0].district).pattern,'linear');
""")


def test_block_size_and_density_change_different_parts_of_the_plan():
    run("""
const {fabricStats}=await import('./tools/city_fabric_stats.mjs');
const stats=async options=>{
 const input=inputFor(8000);
 input.recipe.settlement.layoutOptions={inside:'grid',...options};
 const made=await city.generateCity(input);
 return fabricStats(made).all;
};
const small=await stats({blocks:'small'}),large=await stats({blocks:'large'});
assert.ok(small.blocks>large.blocks,[small.blocks,large.blocks]);
const dense=await stats({density:'tight'}),loose=await stats({density:'loose'});
assert.equal(dense.blocks,loose.blocks);
assert.ok(dense.coverage>loose.coverage+.06,[dense.coverage,loose.coverage]);
""")


def test_requested_edge_roads_include_zero_and_leave_the_drawn_road():
    run("""
for(let n=0;n<=12;n++){
 const input=inputFor(8000);
 input.recipe.settlement.layoutOptions={roads:String(n)};
 const p=plan.planCity(input);
 assert.equal(p.districts.find(d=>d.network).network.filter(l=>l.kind==='country').length,n);
}
const drawn=inputFor(8000);
drawn.recipe.settlement.layoutOptions={roads:'0'};
drawn.intent={arterials:[{id:'own',points:[[-40,0],[40,0]],class:'street'}]};
assert.ok(plan.planCity(drawn).layout.arterials.edges.some(e=>e.id==='own'));
drawn.recipe.settlement.layoutOptions.roads='13';
assert.throws(()=>plan.planCity(drawn));
""")


def test_house_families_change_the_stored_outlines_and_keep_the_cultural_roofs():
    run("""
const {orientedBox}=await import('./web/cartovox-settlement-geom.js');
for(const [buildings,n] of Object.entries({long:4,rect:4,'round-hut':16,warped:8,wing:6,court:4,varied:0})){
 const input=inputFor(8000);
 Object.assign(input.recipe.settlement,{culture:'norse',layoutOptions:{buildings}});
 const made=await city.generateCity(input);
 let total=0,match=0,turf=0;
 const kinds=new Set();
 for(const bytes of made.chunks.values()){
  const c=doc.decodeChunk(bytes),t=c.buildings;
  const forms=c.extra.find(([key])=>key==='buildings.form')?.[2];
  if(!forms)continue;
  for(let i=0;i<t.count;i++){
   total++;
   if(c.enums['buildings.roof'][t.roof[i]]==='turf')turf++;
   const form=c.enums['buildings.form'][forms[i]];
   kinds.add(form);
   if(form!==buildings)continue;
   const ring=doc.ringOf(c,'buildings',i);
   if(ring.length!==n)continue;
   const box=orientedBox(ring);
   if(form==='long'&&box.long/box.short<2)continue;
   match++;
  }
 }
 assert.ok(total>100&&turf>total*.1);
 if(n)assert.ok(match>total*.88,[buildings,match,total]);else assert.ok(kinds.size>=4);
}
""")


def test_street_details_survive_the_binary_city_and_reach_the_print_ops():
    run("""
const tiles=await import('./web/cartovox-city-tiles.js'),paint=await import('./web/cartovox-city-paint.js');
const {yardTrees}=await import('./web/cartovox-city-art-vegetation.js');
const counts=async (level,paving)=>{
 const input=inputFor(8000);
 input.recipe.settlement.layoutOptions={gardens:level,greenery:level,paving,steps:'off',scenery:level};
 const made=await city.generateCity(input);
 const view=tiles.loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
 const ops=paint.paint(view.chunks.get('arterials'),'plan','full',[-4000,-4000,4000,4000],{});
 assert.ok(ops.some(o=>o.texture===paving));
 assert.equal(ops.some(o=>o.role==='benches'),level==='more');
 let trees=0,gardens=0;
 for(const {chunk:c} of view.chunks.values()){
  const share=c.extra.find(([key])=>key==='yardPlanting')[2][0]/100;
  trees+=yardTrees(c,share).length;
  for(const w of c.blocks.ward)if(['garden','farm'].includes(c.enums['blocks.ward'][w]))gardens++;
 }
 return {trees,gardens,lamps:ops.filter(o=>o.width===.18&&o.source.points).length};
};
const many=await counts('more','cobbles'),none=await counts('off','dirt');
assert.ok(many.trees>0&&many.lamps>0&&many.gardens>none.gardens,JSON.stringify([many,none]));
assert.equal(none.trees+none.lamps,0);
""")


def test_a_drawn_crossing_has_one_deck_per_leg_and_a_causeway_has_none():
    run("""
const {bridgeList}=await import('./web/cartovox-city-art-works.js');
const points=[[-100,5],[5,10],[100,20]];
for(const crossing of ['bridge','causeway','none']){
 const input=inputFor(8000);
 input.intent={arterials:[{id:'mine',points,class:'avenue',crossing}]};
 const made=await city.generateCity(input);
 const spans=bridgeList(made.header).filter(b=>b.id.startsWith('span:mine:'));
 assert.deepEqual(spans.map(b=>[b.a,b.b]),crossing==='bridge'?[[points[0],points[1]],[points[1],points[2]]]:[]);
 const edge=made.header.plan.arterials.edges.find(a=>a.id==='mine');
 assert.equal(edge.kind,'author');
 assert.equal(edge.crossing||'none',crossing);
}
""")


def test_erase_crosses_drawn_lines_and_restores_every_placement_in_one_undo():
    run("""
const {applyIntent,eraseDrawings,fullIntent}=await import('./web/city-editor.js');
const points=[[0,-80],[0,80]];
const intent=fullIntent({
 arterials:[{id:'a1',points},{id:'a2',points,locked:true},{id:'style-road-1',points}],
 plazas:[{id:'layout-square',point:[0,0]},{id:'s1',point:[3,4]}],
 terrainEdits:[{id:'t1',op:'stroke',line:[[35,16]],radius:12},{id:'t2',op:'stroke',line:[[0,50]],radius:12}]
});
const command=eraseDrawings(intent,[[-50,0],[50,0]],5);
assert.deepEqual(command.commands.map(c=>c.id).sort(),['a1','s1','t1']);
const {header,inverse}=applyIntent({intent,plan:{districts:[]}},command);
assert.deepEqual(applyIntent(header,inverse).header.intent,intent);
""")


def test_draw_and_remove_a_bridge_on_an_already_grown_town():
    run("""
const made=await city.generateCity(inputFor(8000));
const road={id:'a1',points:[[-50,0],[50,5]],crossing:'bridge'};
const after=await commands.apply(made,{type:'set-intent',intent:{...made.header.intent,arterials:[road]}});
assert.ok(after.doc.header.plan.bridges.some(b=>b.arterial==='a1'));
const removed=await commands.apply(after.doc,{type:'delete',id:'a1'});
assert.ok(!removed.doc.header.plan.bridges.some(b=>b.arterial==='a1'));
""")


def test_placing_small_objects_adds_no_buildings_and_does_not_rezone_a_ward():
    run("""
const {paintWorks}=await import('./web/cartovox-city-art-works.js');
const {styleFor}=await import('./web/cartovox-city-art-styles.js');
const made=await city.generateCity(inputFor(8000));
const landmarks=['tree','well','pond'].map((kind,i)=>({id:'l'+i,kind,point:[40*i,0]}));
const {doc:after}=await commands.apply(made,{type:'set-intent',intent:{...made.header.intent,landmarks}});
assert.deepEqual(after.chunks,made.chunks);
const ops=paintWorks({header:after.header,chunks:new Map()},styleFor('plan'),'full',[-100,-100,100,100]);
for(const role of ['well','pond'])assert.ok(ops.some(o=>o.role===role));
assert.ok(!ops.some(o=>o.symbol==='landmark'));
""")


def test_quick_placement_builds_two_quarters_and_reserves_a_market_and_track():
    run("""
const {placeChoice}=await import('./web/city-tools-place.js');
const {paintWorks}=await import('./web/cartovox-city-art-works.js');
const {styleFor}=await import('./web/cartovox-city-art-styles.js');
const made=await city.generateCity(inputFor(8000));
const intent=structuredClone(made.header.intent);
for(const [kind,x,y] of [['village',-200,0],['town',200,0],['stadium',0,100],['market',0,-100]]){
 const {collection,item}=placeChoice(kind,[x,y]);
 intent[collection].push({...item,id:kind});
}
const {doc:after}=await commands.apply(made,{type:'set-intent',intent});
for(const id of ['village','town'])assert.ok(doc.decodeChunk(after.chunks.get(id)).buildings.count>0,id);
const ops=paintWorks({header:after.header,chunks:new Map()},styleFor('plan'),'full',[-300,-300,300,300]);
assert.equal(ops.filter(o=>o.role==='stadium').length,2);
assert.ok(ops.some(o=>o.role==='square-stalls'));
""")


def test_styled_standalone_towns_can_be_edited_even_with_the_old_orientation_stub():
    run("""
const input=inputFor(8000,{cityStyle:'castle-town'});
const made=await city.generateCity(input);
assert.ok(!made.header.recipe.worldContext);
made.header.recipe.worldContext={design:{orientation_rad:0}};
const changed=await commands.apply(made,{type:'add-plaza',point:[130,120],id:'market'});
assert.ok(changed.doc.header.plan.squares.some(s=>s.id==='market'));
assert.ok(!changed.doc.header.recipe.worldContext);
input.recipe.worldContext={version:2,design:{orientation_rad:0}};
assert.throws(()=>plan.planCity(input),/world context version/);
""")


def test_quick_places_are_named_for_their_purpose():
    from world.city_names import blank_city_names

    features = run("""
const {namedFeatures}=await import('./web/city-names.js');
const made=await city.generateCity(inputFor(8000));
made.header.intent.plazas=[{id:'s1',kind:'stadium',point:[5,0]},{id:'s2',kind:'market',point:[100,0]}];
made.header.intent.landmarks=[{id:'l1',kind:'barracks',point:[110,50]}];
out(namedFeatures(made).filter(r=>['s1','s2','l1'].includes(r.id)));
""")
    names = blank_city_names(features, seed=4)['names']
    for key, label in [('s1', 'Stadium'), ('s2', 'Market'), ('l1', 'Barracks')]:
        assert label in names[key]


def test_steep_street_can_use_a_ramp_without_changing_its_route():
    run("""
const recipe=recipeFor(8000);
const points=[[0,0],[25,0],[50,10],[75,10]];
const network=[{points,kind:'radial',width:7,class:'town',steps:[1]}];
const render=()=>fill.fillDistrict({district:'arterials',recipe,network}).chunk.streets;
const stepped=render();
assert.equal(stepped.count,3);
assert.ok(stepped.flags[1]&doc.STREET_FLAGS.stepped);
recipe.settlement.layoutOptions={steps:'off'};
const ramp=render();
assert.equal(ramp.count,1);
assert.equal(ramp.flags[0],0);
assert.equal(ramp.coords.length,points.length*2);
""")

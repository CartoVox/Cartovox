"""Rules the city planner keeps (web/cartovox-city-plan.js, -arterials.js, -districts.js, -fill.js)."""
from city_node import run

WALL_GAP = """
const arterials=await import('./web/cartovox-city-arterials.js');
const segDist=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const lineDist=(p,line)=>{let d=Infinity;for(let i=1;i<line.length;i++)d=Math.min(d,segDist(p,line[i-1],line[i]));return d;};
const along=(line,step)=>{const out=[];for(let i=1;i<line.length;i++){const a=line[i-1],b=line[i],n=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/step));for(let k=0;k<n;k++)out.push([a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n]);}return out;};
/* Metres of a newer wall built within `tol` of an older one, away from where the two meet. */
function besideOlder(walls,tol){
 let metres=0;
 walls.forEach((wall,j)=>{
  const older=walls.slice(0,j).filter(w=>w.era!==wall.era).flatMap(w=>w.runs||[[...w.ring,w.ring[0]]]);
  for(const run of wall.runs||[[...wall.ring,wall.ring[0]]]){
   const pts=along(run,5),inner=wall.runs?pts.slice(Math.ceil(3*tol/5),-Math.ceil(3*tol/5)):pts;
   for(const p of inner)if(older.some(line=>lineDist(p,line)<tol))metres+=5;
  }
 });
 return metres;
}
"""


def test_a_newer_wall_joins_an_older_one_where_their_circuits_meet():
    result = run(WALL_GAP + """
// An old square and a newer circuit sharing its left side and part of its top and bottom
// (a circuit has a point every few metres, as a traced wall does).
const circuit=along([[0,0],[300,0],[300,100],[0,100],[0,0]],5);
const runs=arterials.freeRuns(circuit,[[[0,0],[100,0],[100,100],[0,100]]],10);
const length=runs.reduce((s,r)=>s+r.slice(1).reduce((t,p,i)=>t+Math.hypot(p[0]-r[i][0],p[1]-r[i][1]),0),0);
const apart=arterials.freeRuns(circuit,[[[1000,0],[1100,0],[1100,100]]],10);
const inside=arterials.freeRuns(along([[0,0],[100,0],[100,100],[0,100],[0,0]],5),[[[0,0],[100,0],[100,100],[0,100]]],10);
// A city on a valley floor walls each era along the same steep sides.
const engine=await import('./tests/fixtures/city-shapes/engine.mjs');
const shapes=await import('./tests/fixtures/city-shapes/shapes.mjs');
const made=await city.generateCity(engine.shapeInput(shapes.load('valley'),300000));
const walls=made.header.plan.walls;
const ring=made.header.plan.arterials.edges.filter(e=>e.kind==='ring');
out({runs:runs.length,ends:[runs[0][0],runs[0].at(-1)],length,apart,inside,walls:walls.length,shared:walls.filter(w=>w.runs).length,
 beside:besideOlder(walls,24),roads:ring.length,closedRoads:ring.filter(e=>e.points.length>2&&Math.hypot(e.points[0][0]-e.points.at(-1)[0],e.points[0][1]-e.points.at(-1)[1])<1e-6).length});
""", timeout=300)
    assert result['runs'] == 1 and abs(result['length'] - 500) < 15
    # It starts and ends on the old wall, where the two part.
    assert sorted(round(y) for _, y in result['ends']) == [0, 100] and all(abs(x - 100) < 1 for x, _ in result['ends'])
    assert result['apart'] is None and result['inside'] == []
    assert result['walls'] >= 3 and result['shared'] >= 1
    # No newer wall runs beside an older one; where they share a side the newer one's
    # ring road stops at the older wall too (open lines, not a second closed ring).
    assert result['beside'] == 0
    assert result['roads'] > result['closedRoads']


def test_a_small_town_houses_its_people_in_households_whichever_way_it_is_planned():
    """An 800-person river town planned by districts once came out as 39 tall buildings."""
    result = run("""
const rows=[];
const waters={dry:null,river:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:30},coast:{version:1,basis:'authored',surface:'coast',bearingDeg:120}};
for(const [population,water,path] of [[300,'dry','districts'],[800,'river','districts'],[800,'river','whole'],[5000,'dry','districts'],[12000,'coast','districts'],[30000,'river','districts']]){
 const recipe=recipeFor(population,waters[water]?{waterSystem:waters[water]}:{});
 // Anything drawn (a square here) plans a town by districts.
 const made=await city.generateCity({version:1,recipe,...(path==='districts'?{intent:{plazas:[{id:'square-1',point:[0,0],size:40}]}}:{})});
 let buildings=0,top=0;
 for(const bytes of made.chunks.values()){const c=doc.decodeChunk(bytes);buildings+=c.buildings.count;for(const s of c.buildings.storeys)top=Math.max(top,s);}
 rows.push({population,water,path,whole:!!made.header.plan.town_wards,buildings,placed:made.header.population.placed,top});
}
out(rows);
""", timeout=300)
    for row in result:
        per = row['placed'] / row['buildings']
        assert 3 <= per <= 8.5, row
        assert row['placed'] >= .9 * row['population'], row
        # Cottages in a village, two or three floors in a market town.
        assert row['top'] <= (2 if row['population'] < 3000 else 3 if row['population'] < 12000 else 4 if row['population'] < 30000 else 6), row
    assert [r['path'] for r in result if not r['whole']] == ['districts'] * 5


def test_a_town_planned_whole_draws_no_lane_running_on_into_the_fields():
    """The planner rules its lanes past the last back street; a lane end that meets no
    other street is cut back to within 15 m of the town's blocks and houses (Delta V16).
    A coastal town of 4,000 drew lanes up to 386 m long into the fields before."""
    result = run("""
const loose=[];
for(const [population,surface,seed] of [[4000,'coast',11],[2000,'lake',9],[800,null,5]]){
 const recipe=recipeFor(population,{seed,...(surface?{waterSystem:{version:1,basis:'authored',surface,bearingDeg:30}}:{})});
 const made=await city.generateCity({version:1,recipe});
 const key=p=>`${Math.round(p[0])},${Math.round(p[1])}`,ends=new Map(),lines=[],rings=[];
 for(const bytes of made.chunks.values()){
  const c=doc.decodeChunk(bytes),s=c.streets;
  for(let i=0;i<s.count;i++){const r=doc.ringOf(c,'streets',i);if(c.enums['streets.role'][s.role[i]]==='lane')lines.push(r);for(const p of [r[0],r.at(-1)])ends.set(key(p),(ends.get(key(p))||0)+1);}
  for(const cls of ['blocks','buildings'])for(let i=0;i<c[cls].count;i++)rings.push(doc.ringOf(c,cls,i));
 }
  const gap=p=>Math.min(...rings.map(r=>Math.min(...r.map((a,j)=>{const b=r[(j+1)%r.length],dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(a[0]+dx*t-p[0],a[1]+dy*t-p[1]);}))));
  lines.forEach(r=>{
   for(const p of [r[0],r.at(-1)])if(ends.get(key(p))===1&&gap(p)>16)loose.push([population,Math.round(gap(p))]);
  });
}
out({loose});
""")
    assert result['loose'] == []


def test_a_city_s_high_roads_run_on_over_the_fields_to_the_sheet_edge():
    """The arterials stop where the built ground does; from each gate a country road runs
    on over the fields to the edge of the sheet, kept off the water (Delta V16)."""
    result = run("""
const made=await city.generateCity(inputFor(40000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}}));
const [x,y,w,h]=made.header.frame.extent;
const roads=made.header.plan.arterials.edges.filter(e=>e.kind==='country');
const edge=p=>Math.min(p[0]-x,p[1]-y,x+w-p[0],y+h-p[1]);
const terrainField=terrain.fieldFromDocument(made.header.terrain,made.terrainFiles.height,made.terrainFiles.water);
const net=doc.decodeChunk(made.chunks.get('arterials'));
const approach=net.enums['streets.role'].indexOf('approach');
out({count:roads.length,ends:roads.map(r=>Math.round(edge(r.points.at(-1)))),wet:roads.flatMap(r=>r.points).filter(p=>terrainField.isWet(p)).length,
 tracks:[...net.streets.role].filter(r=>r===approach).length});
""")
    assert result['count'] >= 3
    assert all(e <= 30 for e in result['ends'])
    assert result['wet'] == 0
    assert result['tracks'] == result['count']


def test_a_town_on_open_ground_has_roads_out_to_the_edge_of_its_sheet():
    """With no world to say where its roads go, a town planned whole on blank ground still
    has country roads out over its fields to the sheet's edge, none over its water, and
    its sheet is laid round the town, not round the roads (Delta V16)."""
    result = run("""
const rows=[];
for(const [population,surface,seed] of [[4000,'coast',11],[800,null,5],[300,'river',7]]){
 const recipe=recipeFor(population,{seed,...(surface?{waterSystem:{version:1,basis:'authored',surface,bearingDeg:30}}:{})});
 const made=await city.generateCity({version:1,recipe});
 const [x,y,w,h]=made.header.frame.extent,c=doc.decodeChunk([...made.chunks.values()][0]);
 const approach=c.enums['streets.role'].indexOf('approach'),edges=[];
 for(let i=0;i<c.streets.count;i++)if(c.streets.role[i]===approach){const r=doc.ringOf(c,'streets',i),p=r.at(-1);edges.push(Math.round(Math.min(p[0]-x,p[1]-y,x+w-p[0],y+h-p[1])));}
 rows.push({population,roads:edges.length,edges});
}
out(rows);
""")
    for row in result:
        assert row['roads'] >= 1, row
        assert all(e <= 30 for e in row['edges']), row


def test_a_village_whose_plans_jump_past_its_number_is_gardened_down_not_left_short():
    """A plan's houses jump with its radius; past the band the outer blocks become gardens.
    The planner now prefers a plan with too many houses to one with far too few: a river
    village of 300 (seeds 7 and 1) was planned for 172 and 160 people (Delta V16)."""
    result = run("""
const rows=[];
for(const seed of [7,1])rows.push((await city.generateCity({version:1,recipe:recipeFor(300,{seed,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:10}})})).header.population.placed);
out(rows);
""")
    assert all(placed >= 255 for placed in result), result


def test_a_citys_trades_keep_their_own_quarters():
    """Tanners and dyers on the river's bank downstream, smiths and wheelwrights by the
    gates, the butchers' shambles away from the market square, the guild halls by it (Delta
    V16); the same seed places them the same, and a whole town keeps them too."""
    result = run("""
const TRADES=['tannery','smithy','shambles','guild'];
async function trades(population,seed){
 const recipe=recipeFor(population,{seed,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}});
 const made=await city.generateCity({version:1,recipe});
 const flow=[Math.sin(Math.PI/6),-Math.cos(Math.PI/6)],out={all:[]};
 for(const [,bytes] of made.chunks){
  const c=doc.decodeChunk(bytes),e=c.enums['blocks.ward'];
  if(!e)continue;
  for(let i=0;i<c.blocks.count;i++){
   let x=0,y=0,n=0;
   for(let v=c.blocks.offsets[i];v<c.blocks.offsets[i+1];v++){x+=c.blocks.coords[2*v]+c.origin[0];y+=c.blocks.coords[2*v+1]+c.origin[1];n++;}
   const p=[x/n,y/n],w=e[c.blocks.ward[i]];
   out.all.push(p[0]*flow[0]+p[1]*flow[1]);
   if(TRADES.includes(w))(out[w]||(out[w]=[])).push(p);
  }
 }
 const walls=made.header.plan.walls||[],gates=walls.flatMap(w=>(w.gates||[]).map(g=>g.point||g));
 const country=(made.header.plan.arterials?.edges||[]).filter(l=>l.kind==='country').map(l=>l.points[0]);
 const near=(p,list)=>Math.min(...list.map(q=>Math.hypot(p[0]-q[0],p[1]-q[1])));
 return {count:Object.fromEntries(TRADES.map(t=>[t,(out[t]||[]).length])),
  downstream:(out.tannery||[]).map(p=>(p[0]*flow[0]+p[1]*flow[1])/Math.max(...out.all)),
  smithyGate:(out.smithy||[]).map(p=>near(p,[...gates,...country])),
  guildMarket:(out.guild||[]).map(p=>Math.hypot(p[0],p[1])),
  shamblesMarket:(out.shambles||[]).map(p=>Math.hypot(p[0],p[1])),
  sha:made.header.plan.districts.map(d=>d.sha256).join()};
}
const city40=await trades(40000,42),again=await trades(40000,42),town=await trades(4000,7);
out({city40,same:city40.sha===again.sha,town});
""")
    city40, town = result['city40'], result['town']
    assert result['same']
    assert all(city40['count'][t] for t in ('tannery', 'smithy', 'shambles', 'guild')), city40['count']
    # The tanyards stand on the last reach of the river through the city.
    assert min(city40['downstream']) > .7
    assert max(city40['smithyGate']) < 200
    assert max(city40['guildMarket']) < 300 < min(city40['shamblesMarket'])
    # A whole town of 4,000 on its river: its guild hall, smiths, shambles and tanyard.
    assert all(town['count'][t] for t in ('tannery', 'smithy', 'shambles', 'guild')), town['count']
    assert min(town['downstream']) > .5


def test_a_citys_old_town_is_built_in_rows_of_town_houses():
    """A city's old town is built wall to wall (Delta V16): its ordinary houses are town
    houses in rows, all but at its outer edge, where a metropolis's old town was planned
    as a market town's detached houses and roofed over a third of its ground."""
    result = run("""
const made=await city.generateCity(inputFor(60000));
const types=new Map(made.header.plan.districts.map(d=>[d.id,d.type]));
const wards={};
for(const [id,bytes] of made.chunks){
 if(types.get(id)!=='old-town')continue;
 const c=doc.decodeChunk(bytes),e=c.enums['blocks.ward'];
 for(let i=0;i<c.blocks.count;i++){const w=e[c.blocks.ward[i]];wards[w]=(wards[w]||0)+1;}
}
out(wards);
""")
    assert result.get('townhouse', 0) > 3 * result.get('residential', 0), result


def test_a_port_on_blank_ground_has_its_harbour_and_docks():
    """Blank ground stands above the sea (Delta V16): level with it, every shore of a blank
    coastal city read as marsh, and a city of 40,000 on the coast had no harbour, no docks
    and no warehouses."""
    result = run("""
const made=await city.generateCity(inputFor(40000,{waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:30}}));
out({harbours:made.header.plan.harbours.length,moles:made.header.plan.harbours.flatMap(h=>h.moles||[]).length,
 types:made.header.plan.districts.map(d=>d.type)});
""")
    assert result['harbours'] >= 1 and result['moles'] >= 1
    assert 'docks' in result['types']


def test_a_fjord_ports_harbour_lies_at_the_head_of_its_fjord():
    result = run("""
const made=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:71,settlement:{name:'Skarvik',population:4000,port:true,temple:true,plaza:true,trade:true,roadBearings:[0]}},
 intent:{terrainEdits:[
  {op:'water',kind:'sea',polygon:[[-260,-120],[260,-160],[330,600],[420,1600],[600,3200],[-500,3200],[-330,1600],[-300,600]]},
  {op:'ridge',line:[[-900,-1400],[-800,0],[-850,1600],[-1000,3200]],radius:520,amount_m:420},
  {op:'ridge',line:[[900,-1400],[820,0],[900,1600],[1100,3200]],radius:520,amount_m:460}]}});
out({harbours:made.header.plan.harbours.map(h=>({shore:h.shore,shelter:h.shelter})),placed:made.header.population.placed});
""")
    # Walk: a fjord port of 4,000 had its harbour at the corner where the drawn head of the
    # fjord turned, 300 m from its market at the town's far edge: the shore was read for
    # harbours only every 600 m. The head's middle, more sheltered, has it now.
    h = result['harbours'][0]
    assert abs(h['shore'][0]) < 120 and h['shore'][1] < 0 and h['shelter'] >= 0.94, result
    assert result['placed'] == 4000


def test_a_capital_port_has_a_walled_basin_with_piers_a_lighthouse_and_warehouses():
    """A coastal capital of 80,000's harbour was two moles 90 m out from its shore, read as
    two short jetties: no quays along its basin, no piers, no light and houses down to the
    water. Its basin is a few hundred metres across now, closed by moles, with stone piers
    in proportion to the city, a lighthouse on a mole head and warehouses behind it."""
    result = run("""
const recipe={version:1,engine:'auto',seed:21,settlement:{name:'Testford',population:80000,capital:true,port:true,walls:true,temple:true,plaza:true},
 waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:90}};
const made=await city.generateCity({version:1,recipe});
const h=made.header.plan.harbours[0];
const len=line=>line.reduce((s,p,i)=>i?s+Math.hypot(p[0]-line[i-1][0],p[1]-line[i-1][1]):s,0);
let warehouses=0;
for(const [id,bytes] of made.chunks){
 const c=doc.decodeChunk(bytes);
 if(!c.blocks||!c.enums['blocks.ward'])continue;
 const e=c.enums['blocks.ward'];
 for(let i=0;i<c.blocks.count;i++)if(e[c.blocks.ward[i]]==='warehouse')warehouses++;
}
const heads=h.moles.map(m=>m.at(-1));
out({span:h.span,moles:h.moles.length,moleLength:Math.min(...h.moles.map(len)),piers:h.piers.length,quay:h.quays?len(h.quays[0]):0,
 atHead:heads.some(p=>Math.hypot(p[0]-h.light[0],p[1]-h.light[1])<1),warehouses,placed:made.header.population.placed});
""")
    assert result['span'] >= 150 and result['moles'] == 2 and result['moleLength'] >= 200, result
    assert result['piers'] >= 5 and result['quay'] >= 300, result
    assert result['atHead'], result
    # (160 before CB2; the eras now split the docks a little differently, 153 at seed 21.)
    # (Each district rounds its own people: a person either way is rounding, not a loss.)
    assert result['warehouses'] >= 150 and abs(result['placed'] - 80000) <= 1, result


def test_a_ports_waterfront_districts_have_quays_along_the_water():
    """A port's docks met the sea along their outline, where a district's edge was a lane,
    so a city of 40,000 on a blank coast had 411 m of quay in its docks. Its docks, its
    warehouses and its old town are quayed along the water now, with bollards, jetties
    and boats along them."""
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const works=await import('./web/cartovox-city-art-works.js');
const made=await city.generateCity(inputFor(40000,{waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:30}}));
const view=tiles.loadDocView(made.header,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
const quays={},waterLanes={},harbour={bollards:0,jetties:0};
for(const d of made.header.plan.districts){
 const chunk=doc.decodeChunk(made.chunks.get(d.id)),t=chunk.streets,roles=chunk.enums['streets.role'],[ox,oy]=chunk.origin;
 for(let i=0;i<t.count;i++)for(let v=t.offsets[i];v+1<t.offsets[i+1];v++){
  const a=[t.coords[2*v]+ox,t.coords[2*v+1]+oy],b=[t.coords[2*v+2]+ox,t.coords[2*v+3]+oy],l=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if(l<1)continue;
  const role=roles[t.role[i]];
  if(role==='quay')quays[d.type]=(quays[d.type]||0)+l;
  // A lane with the sea a few metres beside it is waterfront left without its quay.
  const n=[-(b[1]-a[1])/l,(b[0]-a[0])/l],m=[(a[0]+b[0])/2,(a[1]+b[1])/2];
  if(role==='lane'&&[1,-1].some(s=>view.field.isWet([m[0]+s*n[0]*8,m[1]+s*n[1]*8])))waterLanes[d.type]=(waterLanes[d.type]||0)+l;
 }
 const h=works.chunkHarbour(chunk,view.field);
 harbour.bollards+=h.bollards.length/3;harbour.jetties+=h.jetties.length;
}
out({quays,waterLanes,harbour});
""")
    quays, lanes = result['quays'], result['waterLanes']
    # Over twice the quay the docks had, and the warehouses and the old town quayed too.
    assert quays.get('docks', 0) > 800 and quays.get('warehouse', 0) > 150 and quays.get('old-town', 0) > 150, quays
    assert sum(lanes.get(t, 0) for t in ('docks', 'warehouse', 'old-town')) < 200, lanes
    assert result['harbour']['bollards'] > 120 and result['harbour']['jetties'] > 25, result['harbour']


def test_a_city_s_world_roads_each_leave_it_the_way_the_world_s_road_goes():
    """Every road the world brings to a city leaves the sheet near the world's bearing,
    over a bridge where water stands in its way: a capital hemmed in on one side by a
    river kept none of the world roads that came from that side (Delta V16)."""
    result = run("""
const rows=[];
for(const [population,bearings] of [[40000,[120,300,210]],[98000,[193,322,241,354]]]){
 const recipe=recipeFor(population,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30},
  settlement:{name:'Testford',population,temple:true,plaza:true,roadBearings:bearings.map(b=>({bearing_deg:b,kind:'trunk'}))}});
 const made=await city.generateCity({version:1,recipe});
 const edges=made.header.plan.arterials.edges,c=[0,0];
 const brg=p=>((Math.atan2(p[0]-c[0],-(p[1]-c[1]))*180/Math.PI)+360)%360;
 const leave=edges.filter(e=>e.kind==='country').map(e=>brg(e.points.at(-1)));
 const off=b=>Math.min(...leave.map(a=>Math.abs(((a-b)%360+540)%360-180)));
 rows.push({population,off:bearings.map(off),bridges:edges.filter(e=>e.kind==='bridge'&&e.class==='trail').length});
}
out(rows);
""", timeout=300)
    for row in result:
        assert max(row['off']) <= 30, row


def test_a_citys_trades_follow_the_goods_its_market_credits_it_with():
    """The goods a town's market credits it with (recipe.settlement.goods, the lore's
    Markets) set its trades' quarters: no tanyard where no hides, furs or dyes come to
    market, more smithies where metal is worked, more guild halls for crafted goods;
    without goods (blank ground) the trades are as before (Delta V16)."""
    result = run("""
const blocks=await import('./web/cartovox-settlement-blocks.js');
async function trades(population,goods){
 const recipe=recipeFor(population,{seed:7,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}});
 if(goods)recipe.settlement.goods=goods;
 const made=await city.generateCity({version:1,recipe}),count={};
 for(const [,bytes] of made.chunks){const c=doc.decodeChunk(bytes),e=c.enums['blocks.ward'];if(!e)continue;
  for(let i=0;i<c.blocks.count;i++){const w=e[c.blocks.ward[i]];if(blocks.TRADES.includes(w))count[w]=(count[w]||0)+1;}}
 return count;
}
out({none:blocks.goodsTrades(null),ironWool:blocks.goodsTrades(['iron','copper','wool','linen','beer','hides']),
 plain:await trades(4000),grain:await trades(4000,['grain','fruit']),smiths:await trades(4000,['iron','copper','livestock','wool','linen','beer']),tanners:await trades(4000,['hides','furs','dyes']),
 cityPlain:await trades(40000),citySmiths:await trades(40000,['iron','copper','hides','livestock','wool','linen','beer','silk','wine'])});
""", timeout=300)
    assert result['none'] == {'tannery': 0, 'smithy': 0, 'shambles': 0, 'guild': 0}
    assert result['ironWool']['smithy'] == 2 and result['ironWool']['guild'] == 1
    # Grain and fruit alone: no tanyard and no shambles.
    assert result['plain'].get('tannery') and not result['grain'].get('tannery') and not result['grain'].get('shambles')
    # A town's smiths stand by its roads in (as many as there is room for between them);
    # its crafts' guild halls by the market.
    assert result['smiths']['smithy'] >= result['plain']['smithy'] and result['smiths']['guild'] > result['plain']['guild']
    # Tanners and dyers where hides, furs and dyes come to market (the edge blocks are
    # shared: a town of tanners has less room for its smiths).
    assert result['tanners']['tannery'] > result['plain']['tannery']
    assert result['citySmiths']['smithy'] > result['cityPlain']['smithy']
    assert result['citySmiths']['guild'] > result['cityPlain']['guild']


def test_a_shore_town_whose_market_sells_hides_or_dyes_has_its_tanners_at_the_water():
    """With no river to carry its waste downstream, a coast town or city whose market sells
    hides or dyes keeps its tanners and dyers at the shore furthest from its market; a
    coast town on blank ground, with no goods, has none, as before (Delta V16)."""
    result = run("""
const rows={};
for(const people of [6000,40000])for(const goods of [null,['hides','dyes','purple_dye']]){
 const recipe=recipeFor(people,{seed:11,waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:200}});
 recipe.settlement.port=true;if(goods)recipe.settlement.goods=goods;
 const made=await city.generateCity({version:1,recipe});let n=0;
 for(const [,bytes] of made.chunks){const c=doc.decodeChunk(bytes),e=c.enums['blocks.ward'];if(!e)continue;for(let i=0;i<c.blocks.count;i++)if(e[c.blocks.ward[i]]==='tannery')n++;}
 rows[`${people}-${goods?'goods':'none'}`]=n;
}
out(rows);
""", timeout=300)
    assert result['6000-none'] == 0 and result['40000-none'] == 0
    assert result['6000-goods'] > 0 and result['40000-goods'] > 0, result


def test_a_town_planned_whole_on_a_worlds_ground_reads_its_water():
    """A whole town on a world's own ground had no site water of its own (the field holds
    it), so its wards never saw the sea a street off: a port selling hides and dyes had no
    tanyard. Its wards now read the field's shores (Delta V16)."""
    result = run("""
const sea=[[-2000,250],[2000,250],[2000,2000],[-2000,2000]];
const f=terrain.flatField({extent:[-1500,-1500,3000,3000],cellM:5,heightM:6,water:[{id:'sea-1',kind:'sea',source:'world',polygon:sea}]});
const files=terrain.fieldToDocument(f);
const rows={};
for(const goods of [null,['hides','dyes','purple_dye']]){
 const recipe=recipeFor(9000,{seed:5});
 if(goods)recipe.settlement.goods=goods;
 const made=await city.generateCity({version:1,recipe,terrain:{meta:files.meta,height:files.height,water:files.water}});let n=0;
 for(const [,bytes] of made.chunks){const c=doc.decodeChunk(bytes),e=c.enums['blocks.ward'];if(!e)continue;for(let i=0;i<c.blocks.count;i++)if(e[c.blocks.ward[i]]==='tannery')n++;}
 rows[goods?'goods':'none']=n;
}
out(rows);
""", timeout=300)
    assert result['goods'] > 0 and result['none'] == 0, result


def test_a_river_city_has_more_than_one_bridge_each_with_its_roads_on():
    result = run("""
const input=inputFor(50000,{seed:103,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:80,riverWidthM:50}});
input.recipe.settlement.roadBearings=[0,90,180,270];
const g=await city.generateCity(input),bridges=g.header.plan.bridges.filter(b=>String(b.id).startsWith('arterials:bridge'));
const lines=g.header.plan.arterials.edges||[];
out({bridges:bridges.length,gap:Math.min(...bridges.flatMap((b,i)=>bridges.filter((_,j)=>j>i).map(c=>Math.hypot(b.a[0]-c.a[0],b.a[1]-c.a[1])))),
 people:g.header.population.placed});
""", timeout=300)
    # A city of 50,000 astride a river had one bridge, every road from the far bank
    # brought back to it; now one more for about every 20,000 people, far apart.
    assert result['bridges'] >= 3 and result['gap'] >= 450, result
    assert result['people'] >= 45000, result


def test_a_river_city_of_40000_bridges_its_main_river_with_roads_into_both_banks():
    result = run("""
const art=await import('./web/cartovox-city-arterials.js');
const input=inputFor(40000,{seed:11,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:100,riverWidthM:40}});
const p=plan.planCity(input),net=p.districts.find(d=>d.district==='arterials').network;
const bridges=net.filter(l=>l.kind==='bridge'),radials=net.filter(l=>l.kind==='radial');
const meets=q=>radials.some(r=>[r.points[0],r.points.at(-1)].some(e=>Math.hypot(e[0]-q[0],e[1]-q[1])<1));
out({spans:bridges.map(b=>Math.round(Math.hypot(b.points[1][0]-b.points[0][0],b.points[1][1]-b.points[0][1]))),
 roads:bridges.map(b=>meets(b.points[0])&&meets(b.points.at(-1))),
 gap:Math.min(...bridges.flatMap((b,i)=>bridges.filter((_,j)=>j>i).map(c=>Math.hypot(b.points[0][0]-c.points[0][0],b.points[0][1]-c.points[0][1])))),
 spacing:art.BRIDGE_SPACING_M});
""", timeout=300)
    # It had one bridge: its crossing search found only 11 m hops over notches in one bank
    # of its 40 m river, and they filled every slot. Now its crossings span the river,
    # three bridges for 40,000 people, spaced along it, each with a road on into either bank.
    assert len(result['spans']) >= 3 and min(result['spans']) >= 30, result
    assert all(result['roads']) and result['gap'] >= result['spacing'], result


def test_no_two_high_road_bridges_cross_one_channel_side_by_side():
    result = run("""
const art=await import('./web/cartovox-city-arterials.js');
const rows=[];
for(const [population,seed,riverForm,bearingDeg,riverWidthM] of [[60000,206,'braided',160,90],[60000,7,'braided',30,90],[60000,206,'meandering',160,90],[40000,5,'braided',120,60]]){
 const input=inputFor(population,{seed,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg,riverWidthM,riverForm}});
 input.recipe.settlement.port=true;input.recipe.settlement.roadBearings=[0,120,240];
 const g=await city.generateCity(input),bridges=g.header.plan.bridges;
 // Two bridges the same way over, over the same stretch of water, side by side.
 let twins=0;
 for(let i=0;i<bridges.length;i++)for(let j=i+1;j<bridges.length;j++){
  const p=bridges[i],q=bridges[j],L=Math.hypot(p.b[0]-p.a[0],p.b[1]-p.a[1])||1,l=Math.hypot(q.b[0]-q.a[0],q.b[1]-q.a[1])||1;
  const u=[(p.b[0]-p.a[0])/L,(p.b[1]-p.a[1])/L],v=[(q.b[0]-q.a[0])/l,(q.b[1]-q.a[1])/l];
  const o=[(q.a[0]+q.b[0]-p.a[0]-p.b[0])/2,(q.a[1]+q.b[1]-p.a[1]-p.b[1])/2];
  if(Math.abs(u[0]*v[0]+u[1]*v[1])>=.85&&Math.abs(o[0]*u[0]+o[1]*u[1])<Math.max(L,l)/2&&Math.abs(o[0]*u[1]-o[1]*u[0])<art.BRIDGE_GAP_M)twins++;
 }
 rows.push({population,seed,riverForm,bridges:bridges.length,twins,people:g.header.population.placed});
}
out(rows);
""", timeout=300)
    # A delta city of 60,000 had two high-road bridges 63 m apart over one channel, and
    # three other river cities a pair 14 to 108 m apart: the later road now runs along
    # its bank to the first bridge.
    for row in result:
        assert row['bridges'] >= 1 and row['twins'] == 0, row
        assert row['people'] >= 0.9 * row['population'], row


def test_a_road_rasterised_onto_the_city_grid_stops_at_its_ends():
    result = run("""
const fp=await import('./web/cartovox-city-footprint.js');
const grid={cell:36,cols:200,rows:200,origin:[-3600,-3600]};
let far=0;
for(let s=0;s<20000;s++){
 const r=k=>Math.round(Math.sin(s*12.9898+k*78.233)*43758.5453%1*1000);
 const a=[r(1)*2,r(2)*2],b=[a[0]+r(3)/5,a[1]+r(4)/5];
 // Half the ends on a cell's edge, where a walk could miss the end's cell.
 if(s%2)b[0]=grid.origin[0]+Math.round((b[0]-grid.origin[0])/grid.cell)*grid.cell;
 let out=false;
 fp.rasterLine(grid,[a,b],4,i=>{const c=i%grid.cols,row=(i-c)/grid.cols,x=grid.origin[0]+(c+.5)*grid.cell,y=grid.origin[1]+(row+.5)*grid.cell,m=grid.cell*1.5;
  if(x<Math.min(a[0],b[0])-m||x>Math.max(a[0],b[0])+m||y<Math.min(a[1],b[1])-m||y>Math.max(a[1],b[1])+m)out=true;});
 if(out)far++;
}
out({far});
""")
    # A walk that missed its end's cell ran on across the whole grid (30 of these 20,000
    # segments), cutting a city of a million with empty strips where no road ran.
    assert result['far'] == 0, result


def test_a_port_at_a_rivers_mouth_on_a_long_coast_has_its_harbour():
    result = run("""
const input={version:1,recipe:{...recipeFor(9000),seed:52,settlement:{name:'Estmouth',population:9000,temple:true,plaza:true,port:true,trade:true}},
 intent:{terrainEdits:[{op:'water',kind:'sea',polygon:[[500,-3000],[3000,-3000],[3000,3000],[500,3000],[420,1000],[460,0],[420,-1000]]},
  {op:'river',line:[[-3000,-200],[-1200,-60],[0,0],[520,20]],width_m:45}]}};
const g=await city.generateCity(input);
const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
const h=g.header.plan.harbours[0];
const river=field.water.find(w=>w.kind==='river');
// A quay segment whose middle stands in the river.
const across=(h?.quays||[]).flatMap(q=>q.slice(1).map((p,k)=>[(p[0]+q[k][0])/2,(p[1]+q[k][1])/2])).filter(m=>Math.abs(m[1])<15&&field.isWet(m)).length;
out({harbours:g.header.plan.harbours.length,shore:h?.shore,moles:h?.moles.length,piers:h?.piers.length,light:!!h?.light,across,placed:g.header.population.placed});
""", timeout=300)
    # Its coast runs 17 km; the forty most sheltered harbour sites along it were all
    # kilometres from the town, so a port of 9,000 at a river's mouth had none.
    assert result['harbours'] == 1 and abs(result['shore'][1]) < 300, result
    assert result['moles'] == 2 and result['piers'] >= 1 and result['light'], result
    # Its quay breaks at the river's mouth rather than running across it. (Each district's
    # people are rounded on their own, so a plan may house one or two short of 9,000.)
    assert result['across'] == 0 and result['placed'] >= 8995, result


def test_a_town_whose_road_comes_over_its_river_stands_on_both_banks():
    result = run("""
const g=await city.generateCity({version:1,recipe:{...recipeFor(9000),seed:88,settlement:{name:'Twainbridge',population:9000,temple:true,plaza:true,trade:true,walls:true,roadBearings:[0,180]},
 waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:90,riverWidthM:90}},
 intent:{plazas:[{id:'north-market',point:[0,-420],size:70},{id:'south-market',point:[60,430],size:70}]}});
const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
// A district is over the river when the way from its middle to the town's centre crosses water.
const over=c=>{for(let t=.02;t<1;t+=.02)if(field.isWet([c[0]*(1-t),c[1]*(1-t)]))return 1;return 0;};
const people=[0,0];
for(const d of g.header.plan.districts.filter(d=>d.boundary&&!d.place)){const n=d.boundary.length,c=d.boundary.reduce((m,p)=>[m[0]+p[0]/n,m[1]+p[1]/n],[0,0]);people[over(c)]+=d.people||0;}
const [ex,ey,ew,eh]=g.header.frame.extent;
const south=g.header.plan.arterials.edges.some(e=>e.points.some(p=>p[1]>ey+eh-60));
out({bridges:g.header.plan.bridges.length,people,south,placed:g.header.population.placed});
""", timeout=300)
    # A twin town of 9,000 whose road from the south came over a 90 m river stood wholly on
    # the north bank, with no bridge and its south road dropped. It has a bridgehead on the
    # far bank now: a bridge, the road on to the sheet's south edge, and people on both banks.
    assert result['bridges'] >= 1 and result['south'], result
    near, far = result['people']
    assert far >= 0.2 * (near + far), result
    assert result['placed'] >= 8995, result


def test_surveyed_streets_river_neighbourhoods_and_slope_patterns():
    result = run("""
const {validateRecipe}=await import('./web/cartovox-settlement.js');
const {planSeed}=await import('./web/cartovox-settlement-plan.js');
const {autoPattern}=await import('./web/cartovox-city-districts.js');
const recipe=validateRecipe(recipeFor(3000,{layout:'grid'}));
const grid=planSeed(recipe.layout,200,()=>.5,{axis:0,block:50});
const axes=grid.lines.map(({pts:[a,b]})=>a[0]===b[0]?'vertical':a[1]===b[1]?'horizontal':'diagonal');
const river={version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:12};
const crossed=Array.from({length:12},(_,seed)=>fill.townOptions(recipeFor(4500,{waterSystem:river,seed}))).find(site=>site.archetype==='twin');
const district={id:'d1',era:1,slope:.11};
// Market streets respond to converging approaches. Changing the seed
// alone no longer turns the same quarter into a different plan.
const market={...district,slope:.01,boundary:[[0,0],[100,0],[50,80]]};
const styles=new Set([[1,0,0],[1,1,1]].map(edges=>autoPattern('market',{...market,edges},[0,1],recipeFor(3000))));
for(let seed=0;seed<16;seed++)assert.equal(autoPattern('market',market,[0,1],{seed}),'radial');
out({axes:[...new Set(axes)].sort(),roads:axes.length,crossed:!!crossed,
 terrace:autoPattern('suburb',district,[0,1],recipe),styles:styles.size});
""")
    assert result['axes'] == ['horizontal', 'vertical'] and result['roads'] >= 8
    assert result['crossed'] and result['terrace'] == 'contour' and result['styles'] == 2

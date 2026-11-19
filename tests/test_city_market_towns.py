"""Market towns in the city builder (Delta V16): burgage plots on the high street, a
market place of a fair size on it with its market house, and coaching inns."""
from city_node import run


def test_a_market_town_has_burgage_plots_a_market_place_on_its_high_street_and_its_inns():
    result = run("""
const town=await import('./web/cartovox-settlement-town.js');
const look=async(population,settlement,extra={})=>{
 const recipe=recipeFor(population,{seed:15,...extra});
 Object.assign(recipe.settlement,{walls:false},settlement);
 const plan=town.planTown(recipe,fill.townOptions(recipe));
 // The burgage plots: long strips, each fronting its high street.
 const strips=plan.lots.filter(l=>l.burgage).map(l=>{
  const r=l.ring,e=r.map((p,k)=>Math.hypot(r[(k+1)%r.length][0]-p[0],r[(k+1)%r.length][1]-p[1])).sort((a,b)=>b-a);
  return {long:e[0]/Math.max(1,e[Math.min(2,e.length-1)]),cls:l.frontage?.street.cls||0};
 });
 const market=plan.blocks.find(b=>b.ward==='market');
 const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const kinds=chunk.enums['buildings.kind'],count={};
 for(let i=0;i<chunk.buildings.count;i++){const k=kinds[chunk.buildings.kind[i]];count[k]=(count[k]||0)+1;}
 return {strips:strips.length,long:strips.filter(s=>s.long>=2.5).length,high:strips.filter(s=>s.cls>=4).length,
  market:Math.round(market.area),marketOnHigh:market.streets.some(s=>s.cls>=5),inns:count.inn||0,halls:count.hall||0};
};
out({street:await look(2000,{roadBearings:[10,190]}),coast:await look(3500,{roadBearings:[0,180,250]},{seed:13,waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:90}})});
""", timeout=300)
    street, coast = result['street'], result['coast']
    # The high street's blocks are cut in long strips from the street to the lane behind,
    # each fronting the high street.
    assert street['strips'] >= 15 and street['long'] >= street['strips'] * .7, street
    assert street['high'] == street['strips'], street
    # The market place is a good-sized open place on the high street, not a scrap of a
    # square at a junction (a coastal town of 3,500 had one of 422 square metres).
    for v in (street, coast):
        assert v['market'] >= 1400 and v['marketOnHigh'], result
        # Its coaching inns, and its market house beside the guild halls.
        assert v['inns'] >= 1 and v['halls'] >= 1, result
    assert coast['inns'] >= 2, coast


def test_a_ring_town_has_its_market_place_in_its_middle_with_the_houses_on_its_ring_fronting_it():
    result = run("""
const town=await import('./web/cartovox-settlement-town.js');
const rows=[];
for(const [population,seed] of [[1800,22],[3000,21]]){
 const recipe=recipeFor(population,{seed,layout:'radial'});
 const plan=town.planTown(recipe,fill.townOptions(recipe));
 const market=plan.blocks.find(b=>b.ward==='market');
 const ids=new Set(plan.lots.filter(l=>l.frontage?.street.role==='market-ring').map(l=>l.id));
 rows.push({market:Math.round(market.area),ring:market.ring.reduce((n,p,k)=>n+(market.streets[k].role==='market-ring'?Math.hypot(...market.ring[(k+1)%market.ring.length].map((q,j)=>q-p[j])):0),0)/market.ring.reduce((n,p,k)=>n+Math.hypot(...market.ring[(k+1)%market.ring.length].map((q,j)=>q-p[j])),0),
  middle:Math.round(Math.hypot(...market.centroid)),fronting:plan.buildings.filter(b=>ids.has(b.lot)).length});
}
out(rows);
""", timeout=300)
    for row in result:
        # One open place in the middle inside its own ring street, of a market town's size,
        # not a wedge between two spokes; the houses round it front it. (Where two spokes
        # meet the ring close together the place may take in the corner between them.)
        assert row['ring'] >= .6 and row['middle'] < 15, row
        assert row['market'] >= 1400, row
        # (At 1,800 people the row round it holds its churchyard too.)
        assert row['fronting'] >= 5, row


def test_every_road_into_a_river_town_runs_on_to_the_sheets_edge():
    result = run("""
const recipe=recipeFor(1500,{seed:11,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:100,riverWidthM:14}});
Object.assign(recipe.settlement,{walls:false,roadBearings:[20,200,110]});
const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
const [ex,ey,ew,eh]=g.header.frame.extent,roles=chunk.enums['streets.role'];
// The bearing (degrees from north) of each road in that ends at the sheet's edge.
const out_=[];
for(let i=0;i<chunk.streets.count;i++){
 if(roles[chunk.streets.role[i]]!=='approach')continue;
 const r=doc.ringOf(chunk,'streets',i);
 for(const [x,y] of [r[0],r.at(-1)])if(Math.min(x-ex,ex+ew-x,y-ey,ey+eh-y)<30)out_.push(Math.round((Math.atan2(y,x)*180/Math.PI+450)%360));
}
out(out_);
""", timeout=300)
    # Its three roads, the one across its bridge and the one along its river among them:
    # it had only the one from the north (Delta V16).
    for bearing in (20, 200, 110):
        assert any(abs((b - bearing + 180) % 360 - 180) < 35 for b in result), result


def test_a_ports_sheet_is_laid_round_the_town_not_round_the_planners_roads_in():
    result = run("""
const recipe=recipeFor(6000,{seed:71,waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:110}});
Object.assign(recipe.settlement,{port:true,roadBearings:[200,290,340]});
const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity;
for(let i=0;i<chunk.blocks.count;i++)for(const [x,y] of doc.ringOf(chunk,'blocks',i)){x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);}
out({sheet:g.header.frame.extent,town:[x1-x0,y1-y0],middle:(x0+x1)/2});
""", timeout=300)
    # A port drawn out along its shore is 400 m wide; its sheet was 1.6 km wide, laid
    # round the planner's roads in, with its fields a patch in one corner (Delta V16).
    # It is as wide as the town and its margin, or a long sheet's 1/1.25 of its length
    # (cartovox-city-terrain.js townSheet), laid round the town either way.
    pad = max(200, .15 * max(result['town']))
    sheet = result['sheet']
    assert sheet[2] <= max(result['town'][0] + 2 * pad + 200, sheet[3] / 1.25 + 2), result
    assert abs(sheet[0] + sheet[2] / 2 - result['middle']) < 120, result


def test_a_town_whose_plan_kept_none_of_its_roads_has_them_on_its_own_bearings():
    result = run("""
const recipe=recipeFor(3000,{seed:72,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:80,riverWidthM:24}});
Object.assign(recipe.settlement,{roadBearings:[0,180,90]});
const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
const [ex,ey,ew,eh]=g.header.frame.extent,roles=chunk.enums['streets.role'],out_=[];
for(let i=0;i<chunk.streets.count;i++){
 if(roles[chunk.streets.role[i]]!=='approach')continue;
 const r=doc.ringOf(chunk,'streets',i);
 for(const [x,y] of [r[0],r.at(-1)])if(Math.min(x-ex,ex+ew-x,y-ey,ey+eh-y)<30)out_.push(Math.round((Math.atan2(y,x)*180/Math.PI+450)%360));
}
out(out_);
""", timeout=300)
    # Its roads from the north, the east and the south, not two on bearings of its seed's.
    for bearing in (0, 90, 180):
        assert any(abs((b - bearing + 180) % 360 - 180) < 35 for b in result), result


def test_an_island_capital_stands_on_an_island_that_holds_it():
    result = run("""
const g=await city.generateCity({version:1,recipe:recipeFor(60000,{seed:105,waterSystem:{version:1,basis:'authored',surface:'coast',shoreForm:'island',bearingDeg:30},
 settlement:{name:'Kerys',population:60000,capital:true,port:true,temple:true,plaza:true,trade:true}})});
const foot=g.header.plan.footprint,[ex,ey,ew,eh]=g.header.frame.extent;
let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
for(const r of foot)for(const p of r){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
out({placed:g.header.population.placed,span:Math.max(x1-x0,y1-y0),sheet:Math.max(ew,eh),ranOut:g.header.diagnostics.some(d=>/ran out/.test(d))});
""", timeout=300)
    # Walk: an island capital of 60,000 had an island laid as a coast's water is, room for
    # 49,686, and strung the rest along its causeway: a footprint 9 km long and a sheet of
    # 7 by 9.8 km with the city in one corner. Its island now holds it.
    assert not result['ranOut'] and result['placed'] >= 59900, result
    assert result['span'] < 3000 and result['sheet'] < 3500, result


def test_an_island_town_is_built_down_to_its_shore_all_round_with_a_causeway_in():
    result = run("""
const geom=await import('./web/cartovox-settlement-geom.js'),tiles=await import('./web/cartovox-city-tiles.js');
const rows=[];
for(const [population,seed,port] of [[2000,78,false],[3000,79,true]]){
 const recipe=recipeFor(population,{seed,waterSystem:{version:1,basis:'authored',surface:'coast',shoreForm:'island',bearingDeg:30}});
 Object.assign(recipe.settlement,{port,roadBearings:[210]});
 const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const view=tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
 const sea=view.field.water.filter(w=>w.kind==='sea');
 const streets=[];for(let i=0;i<chunk.streets.count;i++)streets.push(doc.ringOf(chunk,'streets',i));
 const houses=[];for(let i=0;i<chunk.buildings.count;i++)houses.push(doc.ringOf(chunk,'buildings',i));
 // The island's shore within reach of the town, every few metres, and how much of it
 // has a street within 25 m (the quay or strand along it).
 const ring=sea[0].polygon,near=[];
 for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length],n=Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/5);for(let k=0;k<n;k++){const p=[a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n];if(Math.hypot(...p)<600)near.push(p);}}
 const gap=(p,line)=>Math.min(...line.slice(1).map((q,j)=>{const a=line[j],dx=q[0]-a[0],dy=q[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);}));
 const met=near.filter(p=>streets.some(line=>gap(p,line)<=25)).length;
 const dryHouses=houses.filter(h=>!sea.some(w=>geom.pointInRing(geom.centroid(h),w.polygon))).length;
 // Round the island: the sea on every side of the town but the causeway's.
 const round=[0,90,180,270].map(d=>[Math.cos(d*Math.PI/180)*500,Math.sin(d*Math.PI/180)*500]).filter(p=>geom.pointInRing(p,ring)).length;
 rows.push({population,people:g.header.population.placed,bodies:sea.length,round,shore:near.length,met:met/near.length,houses:houses.length,dryHouses});
}
out(rows);
""", timeout=300)
    for row in result:
        # One sea round the island (a causeway keeps it one ring, not a ring with a hole).
        assert row['bodies'] == 1 and row['round'] >= 3, row
        # The town holds its people, every house on dry ground, and its streets run along
        # its shore all round: before, a town on a drawn island stood in its fields with
        # the shore hundreds of metres off, and a blank recipe offered no island at all.
        assert row['people'] >= row['population'] * .8, row
        assert row['dryHouses'] == row['houses'], row
        assert row['met'] >= .8, row


def test_island_towns_line_their_shore_whatever_the_seed():
    """The island town of 3,000 on seed 79 once met its shore at 0.51 and fell under its
    houses' band, and a floor that lifted it sank seed 80; the quay laid round the whole
    island holds every seed near them, a port of 3,000 and a town of 2,000 alike (seeds 60
    to 100 measured 0.83 to 0.91)."""
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const rows=[];
for(let seed=74;seed<=86;seed++)for(const [population,port] of [[3000,true],[2000,false]]){
 const recipe=recipeFor(population,{seed,waterSystem:{version:1,basis:'authored',surface:'coast',shoreForm:'island',bearingDeg:30}});
 Object.assign(recipe.settlement,{port,roadBearings:[210]});
 const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const view=tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
 const ring=view.field.water.find(w=>w.kind==='sea').polygon,near=[];
 const streets=[];for(let i=0;i<chunk.streets.count;i++)streets.push(doc.ringOf(chunk,'streets',i));
 for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length],n=Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/5);for(let k=0;k<n;k++){const p=[a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n];if(Math.hypot(...p)<600)near.push(p);}}
 const gap=(p,line)=>Math.min(...line.slice(1).map((q,j)=>{const a=line[j],dx=q[0]-a[0],dy=q[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);}));
 rows.push({seed,population,people:g.header.population.placed,met:near.filter(p=>streets.some(line=>gap(p,line)<=25)).length/near.length});
}
out(rows);
""", timeout=300)
    for row in result:
        assert row['people'] >= row['population'] * .85 and row['met'] >= .8, row


def test_a_town_on_a_drawn_shore_is_built_down_to_it_where_it_was_drawn():
    """A coastline the author drew stays where it was drawn; the town is moved down to it
    and meets it at its quays (Delta V16). Before, a town of 2,500 stood 236 m back from
    a shore drawn 300 to 400 m from its marker, and one of 1,200 stood 158 m back."""
    result = run("""
const geom=await import('./web/cartovox-settlement-geom.js');
const seg=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const rows=[];
for(const [population,seed,settlement] of [
 [2500,71,{port:true,roadBearings:[200,290,340],coastlineGeometry:[[[380,-3000],[3000,-3000],[3000,3000],[300,3000],[330,600],[420,250],[360,-200],[410,-700]]]}],
 [1200,72,{roadBearings:[200,290],coastlineGeometry:[[[-3000,-300],[3000,-260],[3000,-3000],[-3000,-3000]]]}]]){
 const recipe=recipeFor(population,{seed});
 Object.assign(recipe.settlement,settlement);
 const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const shore=settlement.coastlineGeometry[0];
 let gap=Infinity,wet=0;
 for(let i=0;i<chunk.buildings.count;i++){
  const ring=doc.ringOf(chunk,'buildings',i);
  if(geom.pointInRing(geom.centroid(ring),shore))wet++;
  for(const p of ring)for(let k=0;k<shore.length;k++)gap=Math.min(gap,seg(p,shore[k],shore[(k+1)%shore.length]));
 }
 const roles=chunk.enums['streets.role'];
 const quays=[...Array(chunk.streets.count).keys()].filter(i=>roles[chunk.streets.role[i]]==='quay').length;
 rows.push({population,people:g.header.population.placed,gap,wet,quays});
}
out(rows);
""", timeout=300)
    for row in result:
        assert row['people'] >= row['population'] * .85, row
        assert row['wet'] == 0 and row['quays'] > 0, row
        assert row['gap'] <= 25, row


def test_a_town_spreads_along_its_drawn_shore_and_rings_a_small_island():
    """A town on a drawn shore meets it the width of the town, not at its nearest stretch,
    and one with houses enough to line a small drawn island's shore rings it (Delta V16).
    Before, a port of 2,500 on a diagonal shore lined 170 m of it, and a town of 3,000 on
    an island of 800 by 690 m stood on its north shore, 13% of the shore built."""
    result = run("""
const rows=[];
const isle=(x0,y0,x1,y1,B=4000)=>[[[-B,-B],[B,-B],[B,y0],[-B,y0]],[[-B,y1],[B,y1],[B,B],[-B,B]],[[-B,y0],[x0,y0],[x0,y1],[-B,y1]],[[x1,y0],[B,y0],[B,y1],[x1,y1]]];
const inRing=(p,r)=>{let c=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])c=!c;}return c;};
for(const [name,population,seed,settlement,reach] of [
 ['diagonal',2500,81,{port:true,roadBearings:[200,250],coastlineGeometry:[[[-3000,3450],[3450,-3000],[3450,3450]]]},null],
 ['island',3000,79,{port:true,coastlineGeometry:isle(-390,-330,410,360)},650]]){
 const recipe=recipeFor(population,{seed});
 Object.assign(recipe.settlement,settlement);
 const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const houses=[];
 for(let i=0;i<chunk.buildings.count;i++){const r=doc.ringOf(chunk,'buildings',i);houses.push([r.reduce((s,p)=>s+p[0],0)/r.length,r.reduce((s,p)=>s+p[1],0)/r.length]);}
 const rings=settlement.coastlineGeometry;
 let n=0,built=0;
 for(const ring of rings)for(let k=0;k<ring.length;k++){
  const a=ring[k],b=ring[(k+1)%ring.length],L=Math.hypot(b[0]-a[0],b[1]-a[1]),m=Math.ceil(L/10);
  for(let i=0;i<m;i++){
   const p=[a[0]+(b[0]-a[0])*(i+.5)/m,a[1]+(b[1]-a[1])*(i+.5)/m];
   if(reach&&Math.hypot(p[0],p[1])>reach)continue;
   const nx=-(b[1]-a[1])/L*3,ny=(b[0]-a[0])/L*3;
   if(rings.some(r=>inRing([p[0]+nx,p[1]+ny],r))&&rings.some(r=>inRing([p[0]-nx,p[1]-ny],r)))continue;
   n++;if(houses.some(q=>Math.hypot(q[0]-p[0],q[1]-p[1])<45))built++;
  }
 }
 rows.push({name,population,people:g.header.population.placed,built,n,wet:houses.filter(p=>rings.some(r=>inRing(p,r))).length});
}
out(rows);
""", timeout=300)
    diagonal, island = result
    for row in result:
        assert row['people'] >= row['population'] * .85 and row['wet'] == 0, row
    # Metres of shore with a house within 45 m.
    assert diagonal['built'] * 10 >= 260, diagonal
    assert island['built'] >= .6 * island['n'], island


def test_a_braided_river_city_keeps_its_bars_and_no_farm_district_among_its_houses():
    """Round fourteen: a river city of 60,000 on a braided river drew it as one smooth
    channel, and a farm district of 140 hectares stood among its newest quarters."""
    result = run("""
const districts=await import('./web/cartovox-city-districts.js'),ground=await import('./web/cartovox-city-art-ground.js');
const recipe=recipeFor(60000,{seed:206,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:160,riverWidthM:90,riverForm:'braided'}});
Object.assign(recipe.settlement,{port:true,roadBearings:[0,120,240]});
const g=await city.generateCity({version:1,recipe});
const river=g.terrain.water.find(b=>b.kind==='river');
const again=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water).water.find(b=>b.kind==='river');
const plain=await city.generateCity({version:1,recipe:{...recipe,waterSystem:{...recipe.waterSystem,riverForm:'meandering'}}});
// A big district in the newest ring is never a farm.
let id=null;for(let n=0;n<5000&&!id;n++){const t=`d${n.toString(36)}`;if(districts.autoType({id:t,era:2,edge:.5,upwind:0,upslope:0,downwind:0,downstream:0,shoreShare:0,area_m2:200000},{eras:[{},{},{}],lastWalled:-1,population:60000,industryAllowed:true})==='farm')id=t;}
const ctx={id,era:2,upwind:0,upslope:0,downwind:0,downstream:0,shoreShare:0};
const type=(edge,area)=>districts.autoType({...ctx,edge,area_m2:area},{eras:[{},{},{}],lastWalled:-1,population:60000,industryAllowed:true});
out({bars:(river.bars||[]).length+(river.islands||[]).length,kept:(again.bars||[]).length+(again.islands||[]).length,
 plain:plain.terrain.water.filter(b=>b.bars||b.islands).length,farms:g.header.plan.districts.filter(d=>d.type==='farm').map(d=>d.area_m2),
 rim:type(.5,200000),inner:type(.05,200000),large:type(.5,1400000)});
""", timeout=300)
    assert result['bars'] >= 4 and result['kept'] == result['bars'] and result['plain'] == 0, result
    assert all(a <= 400000 for a in result['farms']), result
    assert result['rim'] == 'farm' and result['inner'] == 'suburb' and result['large'] == 'suburb', result


def test_a_crossroads_towns_lanes_all_pass_its_houses():
    """Round fourteen: a crossroads town of 4,000 kept a stretch of its outer ring street
    running through the fields on one side, a lane passing no block and no house."""
    result = run("""
const recipe=recipeFor(4000,{seed:203});
Object.assign(recipe.settlement,{goods:['wool','livestock','grain'],roadBearings:[0,90,180,270]});
const g=await city.generateCity({version:1,recipe}),ch=doc.decodeChunk(g.chunks.get('d1')),e=ch.enums;
const rings=[...Array(ch.blocks.count).keys()].map(i=>doc.ringOf(ch,'blocks',i)).concat([...Array(ch.buildings.count).keys()].map(i=>doc.ringOf(ch,'buildings',i)));
const seg=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const near=p=>rings.some(r=>r.some((q,j)=>seg(p,q,r[(j+1)%r.length])<=16));
let lanes=0,lost=0;
for(let i=0;i<ch.streets.count;i++){
 if(e['streets.role'][ch.streets.role[i]]!=='lane')continue;
 lanes++;
 const pts=doc.ringOf(ch,'streets',i);
 if(!pts.some(near))lost++;
}
out({lanes,lost});
""", timeout=300)
    assert result['lanes'] > 0 and result['lost'] == 0, result


def test_a_ports_jetties_stand_at_the_water_spaced_along_its_quays():
    result = run("""
const works=await import('./web/cartovox-city-art-works.js'),tiles=await import('./web/cartovox-city-tiles.js');
const rows=[];
for(const [population,seed,water] of [[6000,71,{surface:'coast',bearingDeg:110}],[3000,79,{surface:'coast',shoreForm:'island',bearingDeg:30}],[5000,91,{surface:'river',bearingDeg:80,riverWidthM:40}]]){
 const recipe=recipeFor(population,{seed,waterSystem:{version:1,basis:'authored',...water}});
 Object.assign(recipe.settlement,{port:true});
 const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1')),[ox,oy]=chunk.origin;
 const view=tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
 const h=works.chunkHarbour(chunk,view.field);
 // Each jetty's long axis, sampled: the share of it over water, and its root.
 const axes=h.jetties.map(r=>{const e=[[r[0],r[1]],[r[1],r[2]]].map(([a,b])=>Math.hypot(b[0]-a[0],b[1]-a[1]));const [p,q]=e[0]>=e[1]?[[(r[0][0]+r[3][0])/2,(r[0][1]+r[3][1])/2],[(r[1][0]+r[2][0])/2,(r[1][1]+r[2][1])/2]]:[[(r[0][0]+r[1][0])/2,(r[0][1]+r[1][1])/2],[(r[2][0]+r[3][0])/2,(r[2][1]+r[3][1])/2]];return [p,q];});
 const wet=axes.map(([p,q])=>{let n=0;for(let k=0;k<=10;k++)n+=view.field.isWet([p[0]+(q[0]-p[0])*k/10+ox,p[1]+(q[1]-p[1])*k/10+oy])?1:0;return n/11;});
 const mids=axes.map(([p,q])=>[(p[0]+q[0])/2,(p[1]+q[1])/2]);
 const spacing=mids.map((m,i)=>Math.min(...mids.filter((_,j)=>j!==i).map(o=>Math.hypot(o[0]-m[0],o[1]-m[1]))));
 rows.push({population,jetties:h.jetties.length,leastWet:Math.min(...wet),closest:Math.min(...spacing)});
}
out(rows);
""", timeout=300)
    for row in result:
        # A port has its jetties (a sea port had none: they were looked for just past the
        # quay's edge, short of the strand), each standing out in the water from the
        # water's edge, and spaced along its quays rather than by their corners.
        assert row['jetties'] >= 8, row
        assert row['leastWet'] >= .8, row
        assert row['closest'] >= 20, row


def test_a_river_towns_wall_hugs_it_and_takes_the_river_for_its_defence_where_it_bounds_it():
    result = run("""
const geom=await import('./web/cartovox-settlement-geom.js'),tiles=await import('./web/cartovox-city-tiles.js');
const rows=[];
for(const [name,population,seed,width,bearings,capital] of [['one bank',8000,31,30,[0,90,180,270],true],['both banks',14000,75,30,[10,100,190,280],true]]){
 const recipe=recipeFor(population,{seed,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:name==='one bank'?100:40,riverWidthM:width}});
 Object.assign(recipe.settlement,{walls:true,capital,roadBearings:bearings});
 const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const view=tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
 const wall=g.header.plan.walls.find(w=>w.name==='Town wall'),gates=g.header.plan.walls.filter(w=>w.name==='Bridge gate');
 const blocks=[];for(let i=0;i<chunk.blocks.count;i++)blocks.push(doc.ringOf(chunk,'blocks',i));
 // Inside the wall's circuit, on dry ground, the share more than 40 m from any block.
 const box=geom.bbox(wall.ring);let dry=0,empty=0;
 for(let x=box.x0;x<box.x1;x+=10)for(let y=box.y0;y<box.y1;y+=10){
  const p=[x,y];if(!geom.pointInRing(p,wall.ring)||view.field.isWet(p))continue;dry++;
  if(!blocks.some(b=>geom.pointInRing(p,b)||b.some((a,i)=>{const q=b[(i+1)%b.length],dx=q[0]-a[0],dy=q[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)<40;})))empty++;
 }
 const built=(wall.runs||[[...wall.ring,wall.ring[0]]]).flat();
 rows.push({name,empty:empty/dry,runs:wall.runs?.length??0,wetPoints:built.filter(p=>view.field.isWet(p)).length,bridgeGates:gates.length,bridges:g.header.plan.bridges.length});
}
out(rows);
""", timeout=300)
    one, both = result
    # The wall stands off the built town, not round fields: a capital's took in the empty
    # ground round its castle and across the river.
    for row in result:
        assert row['empty'] < .05, row
    # On one bank the wall is built on dry ground only, ending at the river, with a gate at
    # the foot of each bridge; round both banks it is one circuit.
    assert one['runs'] >= 1 and one['wetPoints'] == 0 and one['bridgeGates'] == one['bridges'] >= 1, one
    assert both['runs'] == 0 and both['bridgeGates'] == 0, both


def test_a_desert_towns_houses_are_roofed_flat():
    result = run("""
const rows={};
for(const biome of ['desert','temperate']){
 const recipe=recipeFor(3000,{seed:106});
 Object.assign(recipe.settlement,{biome,temperature:biome==='desert'?28:12});
 const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1')),roofs=chunk.enums['buildings.roof'],kinds=chunk.enums['buildings.kind'];
 let houses=0,flat=0,churches=0,flatChurches=0;
 for(let i=0;i<chunk.buildings.count;i++){
  const roof=roofs[chunk.buildings.roof[i]],kind=kinds[chunk.buildings.kind[i]];
  if(kind==='house'){houses++;if(roof==='flat')flat++;}
  if(kind==='church'){churches++;if(roof==='flat')flatChurches++;}
 }
 rows[biome]={houses,flat,churches,flatChurches};
}
out(rows);
""", timeout=300)
    # The dry lands roof their houses flat; a church keeps its own roof, and a town in a
    # temperate land is gabled as before.
    assert result['desert']['flat'] == result['desert']['houses'] > 100, result
    assert result['desert']['flatChurches'] == 0 and result['desert']['churches'] >= 1, result
    assert result['temperate']['flat'] == 0, result


def test_six_settlements_walked_in_round_thirteen():
    """Delta V16 round thirteen's walk: a mountain town's sheet draws the hill its streets
    climb; a crossroads town's roads run on into its market as its main spokes; a border
    fortress's castle stands inside its town wall (and, round fourteen, on the town's high
    point, its top kept for it before the streets were laid); a fishing village has more than one
    landing; an abbey's precinct carries no quarter's name; and a city's cemetery is a
    few hectares, not a whole outer district."""
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js'),labels=await import('./web/cartovox-city-labels.js');
const plans=await import('./web/cartovox-settlement-plan.js'),districts=await import('./web/cartovox-city-districts.js');
const geom=await import('./web/cartovox-settlement-geom.js'),works=await import('./web/cartovox-city-art-works.js');
const make=async(population,seed,settlement,extra={})=>{const recipe=recipeFor(population,{seed,...extra});Object.assign(recipe.settlement,settlement);return city.generateCity({version:1,recipe});};
const viewOf=g=>tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
const hills={version:1,design:{forest_fraction:.5,farm_fraction:.2,orientation_rad:0},evidence:{regional_relief_m:900,uphill_angle_rad:1.2}};
// The mountain town: its sheet's middle stands well above its edge.
const mine=await make(2500,201,{goods:['iron','silver'],roadBearings:[40,250]},{worldContext:hills});
const rise=mine.terrain.heightAt([0,0])-mine.terrain.heightAt([mine.header.frame.extent[0]+5,0]);
const flat=await make(2500,201,{roadBearings:[40,250]});
// The crossroads: a ring plan's main spokes on the roads' lines.
const axis=.7,{lines}=plans.planSeed('radial',300,(()=>{let a=7;return()=>{a=(Math.imul(a,1664525)+1013904223)>>>0;return a/4294967296;};})(),{axis,roads:[0,90,180,270]});
const mainAngles=lines.filter(l=>l.role==='spoke'&&l.cls===4).map(l=>Math.atan2(l.pts[1][1]-l.pts[0][1],l.pts[1][0]-l.pts[0][0]));
const missed=[0,90,180,270].map(b=>(b-90)*Math.PI/180).filter(a=>!mainAngles.some(m=>Math.abs(((m-a)%(2*Math.PI)+3*Math.PI)%(2*Math.PI)-Math.PI)<.02)).length;
// The fortress: its castle inside its wall.
const fort=await make(5000,205,{walls:true,citadel:true,roadBearings:[10,170]},{layout:'hilltop',worldContext:{version:1,design:{forest_fraction:.2,farm_fraction:.5,orientation_rad:0},evidence:{regional_relief_m:300,uphill_angle_rad:.4}}});
const wall=fort.header.plan.walls.find(w=>w.name==='Town wall'),keep=fort.header.plan.citadel;
const inside=!!(wall&&keep)&&keep.footprint.every(p=>geom.pointInRing(p,wall.ring));
// (Round fourteen: on the town's high point, no house standing higher.)
const fc=fort.chunks.get('d1'),fchunk=doc.decodeChunk(fc),kinds=fchunk.enums['buildings.kind'];
let highest=-Infinity;for(let i=0;i<fchunk.buildings.count;i++){if(kinds[fchunk.buildings.kind[i]]!=='house')continue;const r=doc.ringOf(fchunk,'buildings',i);highest=Math.max(highest,fort.terrain.heightAt([r.reduce((s,p)=>s+p[0],0)/r.length,r.reduce((s,p)=>s+p[1],0)/r.length]));}
const keepHeight=fort.terrain.heightAt(keep.at);
// The fishing village: landings along its shore.
const fjord=await make(500,202,{port:true,goods:['fish'],roadBearings:[300]},{waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:90}});
const fv=viewOf(fjord),chunk=fv.chunks.get('d1').chunk;
const one=works.chunkHarbour(chunk,fv.field,{village:true,landings:1}).jetties.length,many=works.chunkHarbour(chunk,fv.field,{village:true,landings:fv.ctx.landings}).jetties.length;
// The abbey village: no quarter label over the precinct.
const abbey=await make(250,204,{roadBearings:[120]},{worldContext:{version:1,design:{forest_fraction:.3,farm_fraction:.6},faith_seat:{faith:'The Lantern',seat:'Holyford',distance_km:12}}});
const av=viewOf(abbey),ac=av.chunks.get('d1'),k=ac.chunk.enums['buildings.kind'].indexOf('abbey');
const lot=ac.chunk.buildings.lot[[...ac.chunk.buildings.kind].indexOf(k)],block=ac.chunk.lots.block[lot];
const [ox,oy]=ac.chunk.origin,ring=[];for(let v=ac.chunk.blocks.offsets[block];v<ac.chunk.blocks.offsets[block+1];v++)ring.push([ac.chunk.blocks.coords[2*v]+ox,ac.chunk.blocks.coords[2*v+1]+oy]);
const overPrecinct=labels.quarters(ac).filter(q=>geom.pointInRing(q.at,ring)).length;
// The cemetery: an outer district of fifty hectares is not one.
let id=null;for(let n=0;n<5000&&!id;n++){const t=`d${n.toString(36)}`;const x=districts.autoType({id:t,era:2,edge:.3,upwind:0,upslope:0,downwind:0,downstream:0,shoreShare:0,area_m2:50000},{eras:[{},{},{},{}],lastWalled:-1,population:60000,industryAllowed:true});if(x==='cemetery')id=t;}
const big=districts.autoType({id,era:2,edge:.3,upwind:0,upslope:0,downwind:0,downstream:0,shoreShare:0,area_m2:500000},{eras:[{},{},{},{}],lastWalled:-1,population:60000,industryAllowed:true});
out({rise,flatRise:flat.terrain.heightAt([0,0])-flat.terrain.heightAt([flat.header.frame.extent[0]+5,0]),missed,inside,keepHeight,highest,one,many,landings:fv.ctx.landings,overPrecinct,abbeys:k>=0,id,big});
""", timeout=300)
    assert result['rise'] > 30 and result['flatRise'] == 0, result
    assert result['missed'] == 0, result
    assert result['inside'] and result['keepHeight'] >= result['highest'], result
    assert result['landings'] >= 2 and result['many'] > result['one'], result
    assert result['abbeys'] and result['overPrecinct'] == 0, result
    assert result['id'] and result['big'] != 'cemetery', result


def test_a_hill_towns_houses_stand_on_their_streets_building_line():
    result = run("""
const town=await import('./web/cartovox-settlement-town.js');
const recipe=recipeFor(5000,{seed:7,layout:'hilltop'});
recipe.settlement.walls=false;
const made=town.planTown(recipe,fill.townOptions(recipe)),lots=new Map(made.lots.map(l=>[l.id,l]));
const seg=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],d=dx*dx+dy*dy,t=d<1e-12?0:Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/d));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
// How far each house on a street plot stands back from the plot's front, and how far its
// walls turn off the street it fronts (degrees).
const back=[],turn=[];
for(const b of made.buildings){
 const lot=lots.get(b.lot);
 if(b.church||!lot?.frontage||lot.ward!=='residential')continue;
 back.push(Math.min(...b.ring.map(p=>seg(p,lot.frontage.a,lot.frontage.b))));
 const t=lot.frontage.tangent,u=[Math.cos(b.angle),Math.sin(b.angle)];
 turn.push(Math.acos(Math.min(1,Math.abs(t[0]*u[0]+t[1]*u[1])))*180/Math.PI);
}
out({houses:back.length,near:back.filter(x=>x<=1).length,square:turn.filter(x=>x<=5).length,buildings:made.buildings.length});
""", timeout=300)
    # Its houses stood a metre and a half and more back from their curving streets, each
    # by its own jitter (72% of the town's houses within 3 m of a street, a market town's
    # 81%); now a town house stands on its street's building line, square to the street.
    assert result['houses'] >= 250, result
    assert result['near'] >= .9 * result['houses'], result
    assert result['square'] >= .97 * result['houses'], result


def test_a_market_towns_manor_and_smithy_blocks_are_built_up_round_their_use():
    result = run("""
const town=await import('./web/cartovox-settlement-town.js');
const recipe=recipeFor(3000,{seed:15});
recipe.settlement.walls=false;
const made=town.planTown(recipe,fill.townOptions(recipe));
const rows=made.blocks.filter(b=>b.ward==='manor'||b.ward==='smithy').map(b=>{
 const lots=made.lots.filter(l=>l.block===b.id);
 return {ward:b.ward,area:Math.round(b.area),use:lots.filter(l=>l.ward===b.ward).reduce((s,l)=>s+l.area,0),
  houses:lots.filter(l=>l.ward==='residential').length,biggest:Math.max(...lots.map(l=>l.area))};
});
const g=await city.generateCity({version:1,recipe});
out({rows,placed:g.header.population.placed});
""", timeout=300)
    # Its manor's block of 3,838 m2 held two manor houses, and a smithy block of 3,101 m2
    # five plots, one of 2,650 m2 round a 122 m2 forge, and the town placed 2,616 of its
    # 3,000 people. A big block's manor or smithy now takes the end of it on its best
    # street and houses are built round the rest.
    big = [r for r in result['rows'] if r['area'] >= 3000]
    assert big and all(r['houses'] >= 3 and r['use'] <= .6 * r['area'] and r['biggest'] <= 2400 for r in big), result
    assert result['placed'] == 3000, result


def test_a_three_cornered_block_is_built_round_all_its_streets():
    """The rest of a market town's smithy block, a three-cornered block of 1,800 m2 with a
    stub of a side where two lanes met, came out as three house plots of 400 to 700 m2:
    the all-sides cut found no inset (none exists 18 m into such a block, and the stub
    broke it at any depth), so the comb cut it from one side. Triangles and stubbed
    blocks are cut round every street now, and the town's smithy block with them."""
    result = run("""
const lots=await import('./web/cartovox-settlement-lots.js'),rng=await import('./web/cartovox-settlement-rng.js'),geom=await import('./web/cartovox-settlement-geom.js');
const shapes={equilateral:[[0,0],[64,0],[32,55.4]],right:[[0,0],[70,0],[0,52]],stubbed:[[0,0],[64,0],[64.6,.5],[32,55.4]]};
const rows={};
for(const [name,ring] of Object.entries(shapes)){
 const block={id:7,ring,ward:'residential',area:geom.area(ring),streets:ring.map(()=>({cls:2,role:'lane'})),box:geom.orientedBox(ring),dCore:.8};
 const cut=lots.subdivideBlock(block,rng.streams(11),{});
 rows[name]={plots:cut.length,fronting:cut.filter(l=>l.frontage).length,largest:Math.max(...cut.map(l=>l.area))};
}
const town=await import('./web/cartovox-settlement-town.js');
// The large smithy block used by this regression is on the organic plan.
const recipe=recipeFor(3000,{seed:15,layout:'organic'});
recipe.settlement.walls=false;
const made=town.planTown(recipe,fill.townOptions(recipe));
const smithy=made.blocks.filter(b=>b.ward==='smithy'&&b.area>3000).map(b=>made.lots.filter(l=>l.block===b.id&&l.ward==='residential'));
out({rows,smithy:smithy.map(list=>({houses:list.length,largest:Math.max(...list.map(l=>l.area))}))});
""", timeout=300)
    for name, row in result['rows'].items():
        assert row['plots'] >= 9 and row['fronting'] == row['plots'] and row['largest'] <= 350, (name, row)
    assert result['smithy'] and all(r['houses'] >= 8 and r['largest'] <= 300 for r in result['smithy']), result


def test_a_city_park_is_a_few_hectares_not_a_whole_outer_district():
    result = run("""
const districts=await import('./web/cartovox-city-districts.js');
const at=(id,area_m2)=>districts.autoType({id,era:2,edge:.3,upwind:0,upslope:0,downwind:0,downstream:0,shoreShare:0,area_m2},{eras:[{},{},{},{}],lastWalled:-1,population:80000,industryAllowed:true});
let id=null;for(let n=0;n<5000&&!id;n++){const t=`d${n.toString(36)}`;if(at(t,60000)==='park')id=t;}
out({id,big:id&&at(id,800000),cap:districts.PARK_MAX_M2});
""")
    # A coastal capital of 80,000 had an outer district of 80 hectares laid out as one
    # wood with paths, more ground than its old town: a park now takes a district of up
    # to twenty hectares, and a bigger one is houses.
    assert result['id'] and result['big'] not in (None, 'park') and result['cap'] == 200000, result


def test_the_recipes_wells_and_springs_are_each_drawn_where_they_belong():
    """A town's water plan asked for wells and springs (a world's town of 5,000 has a dozen
    wells) and the sheet drew one well in its market. Each is drawn now: wells in the
    open places and then the yards, spread over the town; springs where the ground that
    climbs behind levels out or at the water's edge, clear of the houses and streets."""
    result = run("""
const recipe={version:1,engine:'auto',seed:7,layout:'hilltop',settlement:{name:'Testford',population:5000},
 waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:40,springCount:3,wellCount:12}};
const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
const kinds=chunk.enums['props.kind'],[ox,oy]=chunk.origin,wells=[],springs=[];
for(let i=0;i<chunk.props.count;i++){
 const p=[chunk.props.coords[2*i]+ox,chunk.props.coords[2*i+1]+oy],k=kinds[chunk.props.kind[i]];
 if(k==='well')wells.push(p);else if(k==='spring')springs.push(p);
}
const t=chunk.buildings,rings=[];
for(let i=0;i<t.count;i++){const r=[];for(let v=t.offsets[i];v<t.offsets[i+1];v++)r.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);rings.push(r);}
const inRing=(p,r)=>{let c=false;for(let a=0,b=r.length-1;a<r.length;b=a++)if((r[a][1]>p[1])!==(r[b][1]>p[1])&&p[0]<r[a][0]+(r[b][0]-r[a][0])*(p[1]-r[a][1])/(r[b][1]-r[a][1]))c=!c;return c;};
const gap=list=>Math.min(...list.flatMap((p,i)=>list.slice(i+1).map(q=>Math.hypot(p[0]-q[0],p[1]-q[1]))));
const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
const all=[...wells,...springs];
out({wells:wells.length,springs:springs.length,wellGap:gap(wells),springGap:gap(springs),inside:all.filter(p=>rings.some(r=>inRing(p,r))).length,
 wet:all.filter(p=>field.isWet(p)).length,placed:g.header.population.placed});
""", timeout=300)
    assert result['wells'] == 12 and result['springs'] == 3, result
    assert result['wellGap'] >= 20 and result['springGap'] >= 60, result
    assert result['inside'] == 0 and result['wet'] == 0 and result['placed'] == 5000, result


def test_a_city_planned_by_districts_draws_its_springs_too():
    result = run("""
const recipe={version:1,engine:'auto',seed:24,settlement:{name:'Fontaine',population:40000},
 waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:40,springCount:3,wellCount:24}};
const g=await city.generateCity({version:1,recipe,intent:{terrainEdits:[{op:'raise',centre:[700,-300],radius:500,amount_m:70}]}});
const springs=[],wells=[],rings=[];
for(const [id,bytes] of g.chunks){
 const chunk=doc.decodeChunk(bytes),[ox,oy]=chunk.origin;
 const kinds=chunk.enums['props.kind']||[];
 for(let i=0;i<(chunk.props?.count||0);i++){
  const p=[chunk.props.coords[2*i]+ox,chunk.props.coords[2*i+1]+oy],k=kinds[chunk.props.kind[i]];
  if(k==='spring')springs.push(p);else if(k==='well')wells.push(p);
 }
 const t=chunk.buildings;
 for(let i=0;i<(t?.count||0);i++){const r=[];for(let v=t.offsets[i];v<t.offsets[i+1];v++)r.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);rings.push(r);}
}
const inRing=(p,r)=>{let c=false;for(let a=0,b=r.length-1;a<r.length;b=a++)if((r[a][1]>p[1])!==(r[b][1]>p[1])&&p[0]<r[a][0]+(r[b][0]-r[a][0])*(p[1]-r[a][1])/(r[b][1]-r[a][1]))c=!c;return c;};
const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
const gap=Math.min(...springs.flatMap((p,i)=>springs.slice(i+1).map(q=>Math.hypot(p[0]-q[0],p[1]-q[1]))));
out({springs:springs.length,wells:wells.length,gap,inside:springs.filter(p=>rings.some(r=>inRing(p,r))).length,wet:springs.filter(p=>field.isWet(p)).length});
""", timeout=300)
    # A city's districts shared its wells but drew none of its springs.
    assert result['springs'] == 3 and result['wells'] == 24, result
    assert result['gap'] >= 60 and result['inside'] == 0 and result['wet'] == 0, result


def test_a_town_has_a_well_in_its_market_and_an_oasis_town_its_pool():
    result = run("""
const props=async(settlement,extra={})=>{
 const recipe=recipeFor(4000,{seed:31,...extra});
 Object.assign(recipe.settlement,{walls:true},settlement);
 const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const kinds=chunk.enums['props.kind'],out_=[];
 for(let i=0;i<(chunk.props?.count||0);i++)if(kinds[chunk.props.kind[i]]!=='tree')out_.push([kinds[chunk.props.kind[i]],chunk.props.size?.[i]]);
 return out_;
};
out({town:await props({}),oasis:await props({biome:'desert'},{waterSystem:{version:1,basis:'authored',surface:'none',springCount:2}}),
 river:await props({biome:'desert'},{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:100,riverWidthM:20}})});
""", timeout=300)
    # A desert oasis town of 4,000 had no water anywhere on its sheet, and no town had a
    # well. A town's market place has its well; an oasis town's (a desert town with no
    # river, lake or sea) has the pool its springs fill; a desert town on a river its well.
    assert [k for k, _ in result['town']] == ['well'], result
    # Its pool is one of its two springs; the other rises on its own, and its well (the
    # recipe's one) stands in a square or a yard.
    assert sorted(k for k, _ in result['oasis']) == ['pond', 'spring', 'well'], result
    assert result['oasis'][0][0] == 'pond' and result['oasis'][0][1] >= 8, result
    assert [k for k, _ in result['river']] in (['well'], []), result

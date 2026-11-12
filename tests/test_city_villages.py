"""Villages in the city builder (Delta V16): a street village along its road, a green
with its pond or well, crofts at the edge, a mill on the stream, fields in strips."""
from xml.etree import ElementTree

from city_node import run


def test_a_village_has_its_heart_its_crofts_its_mill_and_its_strips():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const village=async(population,settlement,extra={})=>{
 const input=inputFor(population,extra);
 Object.assign(input.recipe.settlement,{walls:false},settlement);
 return city.generateCity(input);
};
const look=async(population,settlement,extra)=>{
 const g=await village(population,settlement,extra),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const props=chunk.enums['props.kind'],kinds=chunk.enums['buildings.kind'],wards=chunk.enums['blocks.ward'];
 const count=(t,names,word)=>{let n=0;for(let i=0;i<t.count;i++)if(names[t.kind?.[i]??t.ward[i]]===word)n++;return n;};
 // The main street's line: the longest 'main' street piece.
 let main=null,length=0;
 for(let i=0;i<chunk.streets.count;i++){
  if(chunk.enums['streets.class'][chunk.streets.class[i]]!=='main'||chunk.enums['streets.role'][chunk.streets.role[i]]==='approach')continue;
  const ring=doc.ringOf(chunk,'streets',i),a=ring[0],b=ring.at(-1),l=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if(l>length){length=l;main=Math.abs(Math.atan2(b[0]-a[0],-(b[1]-a[1]))*180/Math.PI)%180;}
 }
 const land=veg.countryside(terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water),g.header.plan.footprint,g.header.frame.extent,g.header.seed,[]);
 const parcels=land.parcels.filter(p=>p.fade<veg.FADED);
 return {heart:count(chunk.props,props,'pond')+count(chunk.props,props,'well'),mill:count(chunk.buildings,kinds,'mill'),
  tofts:count(chunk.blocks,wards,'toft'),craft:count(chunk.blocks,wards,'craft')+count(chunk.blocks,wards,'docks'),main,
  strips:parcels.filter(p=>p.kind==='strips').length/Math.max(1,parcels.length)};
};
const street=await look(150,{roadBearings:[0,180]});
const river=await look(400,{roadBearings:[40,220]},{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:120,riverWidthM:8}});
const cross=await look(300,{roadBearings:[0,90,180,270]});
out({street,river,cross});
""", timeout=300)
    street, river, cross = result['street'], result['river'], result['cross']
    # A street village lies along the road through it (bearings 0 and 180: north-south).
    assert min(street['main'], 180 - street['main']) < 25, street
    for v in (street, river, cross):
        # A pond on the green or a well, and no craftsmen's rows or warehouses.
        assert v['heart'] == 1 and v['craft'] == 0, v
    # A village's open fields are farmed mostly in strips, up to the backs of its crofts.
    assert sum(v['strips'] for v in (street, river, cross)) / 3 > .5, result
    # Crofts at the street village's edge.
    assert street['tofts'] >= 1
    # The village on the stream has its mill; the others have none.
    assert river['mill'] == 1 and street['mill'] == 0 and cross['mill'] == 0


def test_cottages_stand_apart_crofts_are_long_strips_and_a_hamlet_is_its_farmsteads():
    result = run("""
const look=async(population,bearings,seed=42)=>{
 const input=inputFor(population);
 input.recipe.seed=seed;
 Object.assign(input.recipe.settlement,{walls:false,roadBearings:bearings});
 const g=await city.generateCity(input),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const kinds=chunk.enums['buildings.kind'],wards=chunk.enums['blocks.ward'],roles=chunk.enums['streets.role'];
 const rings=[],count={};
 for(let i=0;i<chunk.buildings.count;i++){const k=kinds[chunk.buildings.kind[i]];count[k]=(count[k]||0)+1;if(k==='house')rings.push(doc.ringOf(chunk,'buildings',i));}
 // Houses that stand wall to wall with another (a corner within half a metre of it).
 const gap=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
 const touching=rings.filter((r,i)=>rings.some((s,j)=>j!==i&&r.some(p=>s.some((q,k)=>gap(p,q,s[(k+1)%s.length])<.5)))).length;
 // The crofts' plots: long over wide.
 const toft=wards.indexOf('toft'),long=[];
 for(let i=0;i<chunk.lots.count;i++){
  if(chunk.blocks.ward[chunk.lots.block[i]]!==toft)continue;
  const r=doc.ringOf(chunk,'lots',i),e=r.map((p,k)=>Math.hypot(r[(k+1)%r.length][0]-p[0],r[(k+1)%r.length][1]-p[1])).sort((a,b)=>b-a);
  long.push(e[0]/Math.max(1,e[Math.min(2,e.length-1)]));
 }
 const streetRoles=new Set();for(let i=0;i<chunk.streets.count;i++)streetRoles.add(roles[chunk.streets.role[i]]);
 const props=chunk.enums['props.kind'],wells=[...Array(chunk.props.count).keys()].filter(i=>props[chunk.props.kind[i]]==='well').length;
 return {count,houses:rings.length,touching,crofts:long.length,long:long.filter(x=>x>=2.5).length,roles:[...streetRoles],wells,people:g.header.population.placed};
};
out({village:await look(300,[0,90,180,270]),street:await look(150,[0,180]),hamlet:await look(60,[0,180]),cross:await look(90,[0,120,240],5)});
""", timeout=300)
    village, street, hamlet, cross = result['village'], result['street'], result['hamlet'], result['cross']
    # A village's cottages stand apart, each in its garden: hardly one wall to wall.
    assert village['touching'] <= village['houses'] * .1, village
    # Its crofts are long strips back from the street, each farmhouse with its barn.
    assert street['crofts'] >= 4 and street['long'] >= street['crofts'] * .7, street
    assert street['count'].get('barn', 0) >= 2, street
    for h in (hamlet, cross):
        # A hamlet is its farmsteads along its road: no church, a barn to most farmhouses,
        # a well, and no ring of back lanes round them.
        assert 'church' not in h['count'] and h['count'].get('barn', 0) >= h['houses'] * .6, h
        assert 5 <= h['houses'] <= 16 and h['wells'] == 1, h
        assert set(h['roles']) <= {'main', 'approach', 'bridge', 'quay'}, h


def test_a_village_in_the_forest_stands_in_its_clearing_with_assarts_in_the_woods():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const look=async biome=>{
 const input=inputFor(250);
 Object.assign(input.recipe.settlement,{walls:false,roadBearings:[20,200]},biome?{biome}:{});
 const g=await city.generateCity(input);
 const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
 const land=veg.countryside(field,g.header.plan.footprint,g.header.frame.extent,g.header.seed,[],'temperate',veg.forestFor(g.header));
 const area=r=>Math.abs(r.reduce((s,p,i)=>{const q=r[(i+1)%r.length];return s+p[0]*q[1]-q[0]*p[1];},0))/2;
 const total=land.plots.reduce((s,p)=>s+area(p.ring),0),wood=land.plots.filter(p=>p.kind==='wood').reduce((s,p)=>s+area(p.ring),0);
 const fp=g.header.plan.footprint.flat(),mid=[fp.reduce((s,p)=>s+p[0],0)/fp.length,fp.reduce((s,p)=>s+p[1],0)/fp.length];
 // A field out in the woods: one with woods on every side of it, well clear of the village.
 // (75 m each way: an assart is 45 to 95 m across its middle, so a field off its middle can
 // have only its own clearing's far side beyond it at 90 m.)
 const centre=r=>[r.reduce((s,p)=>s+p[0],0)/r.length,r.reduce((s,p)=>s+p[1],0)/r.length];
 const inside=(p,r)=>{let s=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])s=!s;}return s;};
 const woods=land.plots.filter(p=>p.kind==='wood');
 const assarts=land.parcels.filter(p=>p.kind!=='wood').map(p=>centre(p.ring)).filter(c=>[[75,0],[-75,0],[0,75],[0,-75]].every(([dx,dy])=>woods.some(w=>inside([c[0]+dx,c[1]+dy],w.ring)))).length;
 return {wood:wood/Math.max(1,total),assarts,forest:veg.forestFor(g.header)};
};
out({forest:await look('forest'),open:await look(null)});
""", timeout=300)
    forest, open_ = result['forest'], result['open']
    # The forest village's fields are a clearing in the woods; an open village's are not.
    assert forest['forest'] > .5 and open_['forest'] == 0
    assert forest['wood'] > .35 and open_['wood'] < .15, result
    # Fields cut out of the woods beyond the clearing.
    assert forest['assarts'] >= 1, result


def test_a_village_near_its_faiths_seat_has_its_abbey_by_it():
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const labels=await import('./web/cartovox-city-labels.js');
const look=async seat=>{
 const input=inputFor(300,seat?{worldContext:{version:1,design:{forest_fraction:.2,farm_fraction:.6},faith_seat:{faith:'The Lantern',seat:'Holyford',distance_km:12}}}:{});
 Object.assign(input.recipe.settlement,{walls:false,roadBearings:[0,180]});
 const g=await city.generateCity(input),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const kinds=chunk.enums['buildings.kind'],count={};
 for(let i=0;i<chunk.buildings.count;i++){const k=kinds[chunk.buildings.kind[i]];count[k]=(count[k]||0)+1;}
 const view=tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
 const named=labels.placeLabels({...view,labelCache:{}},.5,'plan').filter(l=>/Abbey$/.test(l.text)).length;
 return {count,named,people:g.header.population.placed};
};
out({seat:await look(true),none:await look(false)});
""", timeout=300)
    seat, none = result['seat'], result['none']
    # The abbey church, its cloister ranges and its barn, named on the map; none without a seat.
    assert seat['count'].get('abbey') == 1 and seat['count'].get('hall', 0) >= 3, seat
    assert seat['named'] == 1, seat
    assert 'abbey' not in none['count'] and none['named'] == 0, none
    # The monks are not counted among the village's people.
    assert seat['people'] == none['people'], result


def test_the_faith_seat_nearest_a_place_within_a_days_ride():
    from world.settlement_context import faith_seat_near
    rows = [{'name': 'Holyford', 'lat': 10.0, 'lon': 20.0}, {'name': 'Farshrine', 'lat': 14.0, 'lon': 20.0}]
    lore = {'religions': [{'name': 'The Lantern', 'sacred_site': 'Holyford'},
                          {'name': 'Faith question for Arn', 'sacred_site': 'Farshrine'}]}
    seat = faith_seat_near(lore, rows, 10.2, 20.0)
    assert seat['seat'] == 'Holyford' and seat['faith'] == 'The Lantern' and 20 < seat['distance_km'] < 25
    # Four degrees off is far past a day's ride; an unwritten faith keeps no name.
    assert faith_seat_near(lore, rows, 12.0, 20.0) is None
    assert faith_seat_near(lore, rows, 14.1, 20.0)['faith'] == ''
    assert faith_seat_near({}, rows, 10.0, 20.0) is None


def test_a_villages_roads_run_to_the_sheets_edge_and_a_dry_village_has_its_well():
    result = run("""
const look=async(settlement)=>{
 const input=inputFor(250);
 Object.assign(input.recipe.settlement,{walls:false,roadBearings:[30,210]},settlement);
 const g=await city.generateCity(input),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const [ex,ey,ew,eh]=g.header.frame.extent,roles=chunk.enums['streets.role'],props=chunk.enums['props.kind'];
 // How near the sheet's edge each road in ends.
 const gaps=[];
 for(let i=0;i<chunk.streets.count;i++){
  if(roles[chunk.streets.role[i]]!=='approach')continue;
  const r=doc.ringOf(chunk,'streets',i);
  gaps.push(Math.min(...[r[0],r.at(-1)].map(([x,y])=>Math.min(x-ex,ex+ew-x,y-ey,ey+eh-y))));
 }
 const kinds=[...Array(chunk.props.count).keys()].map(i=>props[chunk.props.kind[i]]);
 return {gaps,ponds:kinds.filter(k=>k==='pond').length,wells:kinds.filter(k=>k==='well').length};
};
out({open:await look({}),desert:await look({biome:'desert',temperature:24})});
""", timeout=300)
    # Both roads in reach the sheet's edge, not a field two hundred metres short of it.
    assert sum(gap < 30 for gap in result['open']['gaps']) >= 2, result
    # A village in dry country draws its water from a well, not a pond on its green.
    assert result['desert']['ponds'] == 0 and result['desert']['wells'] == 1, result


def test_a_lake_or_shore_village_is_built_down_to_its_water_with_a_landing_and_boats():
    result = run("""
const works=await import('./web/cartovox-city-art-works.js');
const look=async(population,surface,bearings,extra={})=>{
 const input=inputFor(population,{waterSystem:{version:1,basis:'authored',surface,bearingDeg:90},...extra});
 Object.assign(input.recipe.settlement,{walls:false,roadBearings:bearings});
 const g=await city.generateCity(input),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
 const rings=field.water.filter(w=>w.polygon).map(w=>w.polygon);
 const seg=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
 // How far the nearest block stands from the water, and the blocks on the water's side
 // of the village (east of its middle: the water lies on bearing 90).
 let gap=Infinity,east=0;
 for(let i=0;i<chunk.blocks.count;i++){
  const r=doc.ringOf(chunk,'blocks',i);
  if(r.reduce((s,q)=>s+q[0],0)/r.length>20)east++;
  for(const q of r)for(const ring of rings)for(let k=0;k<ring.length;k++)gap=Math.min(gap,seg(q,ring[k],ring[(k+1)%ring.length]));
 }
 const harbour=works.chunkHarbour(chunk,field,{village:true});
 return {gap,east,blocks:chunk.blocks.count,jetties:harbour.jetties.length,boats:harbour.hulls.length,people:g.header.population.placed};
};
out({lake:await look(300,'lake',[0,180]),green:await look(400,'lake',[],{layout:'green'}),shore:await look(500,'coast',[0,120,240],{layout:'green'})});
""", timeout=300)
    for v in result.values():
        # Down to the water: its lakeside lane runs along the shore, not across a field
        # thirty to a hundred metres short of it, and it keeps its blocks on that side.
        assert v['gap'] < 25 and v['east'] >= 2, result
        # A landing (a slipway and a stage) with its boats, not a port's row of jetties.
        assert 1 <= v["jetties"] <= 2 and v["boats"] >= 2, result


def test_a_town_in_the_forest_stands_in_its_clearing_too():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const input=inputFor(1800,{seed:77});
Object.assign(input.recipe.settlement,{walls:false,roadBearings:[70,250],biome:'forest'});
const g=await city.generateCity(input);
const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
const land=veg.countryside(field,g.header.plan.footprint,g.header.frame.extent,g.header.seed,[],'temperate',veg.forestFor(g.header),veg.villageFor(g.header));
const area=r=>Math.abs(r.reduce((s,p,i)=>{const q=r[(i+1)%r.length];return s+p[0]*q[1]-q[0]*p[1];},0))/2;
const total=land.plots.reduce((s,p)=>s+area(p.ring),0),wood=land.plots.filter(p=>p.kind==='wood').reduce((s,p)=>s+area(p.ring),0);
out({wood:wood/Math.max(1,total)});
""", timeout=300)
    # A forest town of 1,800 was farmed to its sheet's edges with one copse (Delta V16).
    assert result['wood'] > .3, result  # wood share of the sheet's ground


def test_a_villages_blocks_between_its_lanes_are_built_along_their_back_lane():
    result = run("""
const town=await import('./web/cartovox-settlement-town.js');
const recipe=recipeFor(300,{seed:41,worldContext:{version:1,design:{forest_fraction:.85,farm_fraction:.25}}});
recipe.settlement.roadBearings=[30,200];
const made=town.planTown(recipe,fill.townOptions(recipe));
out(made.blocks.filter(b=>b.ward==='residential').map(b=>({area:Math.round(b.area),plots:made.lots.filter(l=>l.block===b.id).length})));
""", timeout=300)
    # A forest village of 300 had two blocks of 5,700 m2 in its middle, between its back
    # lane and the next lane in, with two and three cottages at their short ends: their
    # only streets "in front" were those ends. They now face their back lane too.
    assert all(row['plots'] >= 6 for row in result), result


def test_a_mountain_place_is_grazed_round_a_few_fields():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const f=s=>veg.farmingFor({recipe:{settlement:s}});
out([f({elevation:1800,temperature:4}),f({elevation:1800}),f({temperature:5}),f({temperature:6}),f({elevation:1800,temperature:13}),f({elevation:900,temperature:8}),f({elevation:1500,temperature:6,biome:'mountain'}),f({elevation:1500,temperature:6})]);
""")
    # A mountain fortress at 1,800 m and 4 degrees was farmed in a lowland's strips and
    # orchards to its sheet's edge.
    # A mining camp in the mountains at 1,500 m is upland too; 1,500 m elsewhere is not.
    assert result == ['cold', 'cold', 'cold', 'temperate', 'temperate', 'temperate', 'cold', 'temperate'], result


def test_a_jungle_river_town_stands_in_its_clearing():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const g=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:83,settlement:{name:'Itzamal',population:5000,temple:true,plaza:true,trade:true,
 goods:['timber','spice'],biome:'tropical',temperature:26,elevation:60,roadBearings:[45,225]},waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:120,riverWidthM:70}}});
const h=g.header,roads=veg.fieldRoads(h,id=>doc.decodeChunk(g.chunks.get(id)));
const land=veg.countryside(g.terrain,h.plan.footprint,h.frame.extent,h.seed,roads,veg.farmingFor(h),veg.forestFor(h),veg.villageFor(h));
const world=veg.forestFor({recipe:{settlement:{biome:'tropical'},worldContext:{design:{forest_fraction:.1}}}});
out({forest:veg.forestFor(h),woods:land.plots.filter(p=>p.kind==='wood').length,trees:land.trees.length,world});
""", timeout=300)
    # Walk: a jungle river town of 5,000 stood in open fields and plantations to its sheet's
    # edge. A tropical town with no world to say otherwise stands in its clearing in the
    # jungle; a world's own canopy still decides for a world's town.
    assert result['forest'] >= .55 and result['woods'] > 20 and result['trees'] > 0, result
    assert result['world'] == .1, result


def test_a_walled_village_has_its_palisade_and_a_delta_its_islands():
    """A frontier fort's village of 800 asked for walls and had none: a village is closed
    with a palisade now, with no towers, gated where its road crosses. A delta village's
    anastomosing river was drawn as one channel, and a town dropped its river's bars and
    islands: it runs in several channels round long islands now."""
    result = run("""
const fort=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:91,settlement:{name:'Fort Vigil',population:800,castle:true,citadel:true,walls:true,temple:true,biome:'steppe',temperature:9,roadBearings:[250]}}});
const open=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:91,settlement:{name:'Fort Vigil',population:800,temple:true,roadBearings:[250]}}});
const delta=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:71,settlement:{name:'Deltham',population:400,temple:true,plaza:true},
 waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:160,riverWidthM:30,riverForm:'anastomosing',floodplainWidthM:900}}});
const field=terrain.fieldFromDocument(delta.header.terrain,delta.terrainFiles.height,delta.terrainFiles.water);
const river=field.water.find(w=>w.kind==='river');
out({walls:fort.header.plan.walls.map(w=>({name:w.name,width:w.width_m,towers:w.towers})),open:open.header.plan.walls.length,
 islands:(river?.islands||[]).length,placed:[fort.header.population.placed,delta.header.population.placed]});
""", timeout=300)
    assert result['walls'] and result['walls'][0] == {'name': 'Palisade', 'width': 1.5, 'towers': False}, result
    assert result['open'] == 0, result
    assert result['islands'] >= 2 and result['placed'] == [800, 400], result


def test_a_delta_villages_bridge_leads_on_and_no_empty_wharf_is_drawn():
    result = run("""
const g=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:71,settlement:{name:'Fenmouth',population:400},
 waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:20,riverWidthM:30,riverForm:'anastomosing',floodplainWidthM:900}}});
const chunk=doc.decodeChunk(g.chunks.get('d1')),[ox,oy]=chunk.origin,roles=chunk.enums['streets.role'];
const line=(t,k)=>{const r=[];for(let v=t.offsets[k];v<t.offsets[k+1];v++)r.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);return r;};
const seg=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],L=dx*dx+dy*dy,t=L?Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L)):0;return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const houses=[];for(let k=0;k<chunk.buildings.count;k++)houses.push(line(chunk.buildings,k));
const streets=[];for(let k=0;k<chunk.streets.count;k++)streets.push({role:roles[chunk.streets.role[k]],pts:line(chunk.streets,k)});
const near=p=>houses.some(r=>r.some((q,j)=>seg(p,q,r[(j+1)%r.length])<=45));
let empty=0;
for(const s of streets)if(s.role==='quay'){
 const [a,b]=[s.pts[0],s.pts.at(-1)],n=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/8));
 let any=false;for(let k=0;k<=n&&!any;k++)any=near([a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n]);
 if(!any)empty+=Math.hypot(b[0]-a[0],b[1]-a[1]);
}
const meets=p=>streets.filter(s=>s.role!=='bridge'&&s.pts.some(q=>Math.hypot(q[0]-p[0],q[1]-p[1])<.5));
const bridges=streets.filter(s=>s.role==='bridge').map(s=>[s.pts[0],s.pts.at(-1)].map(p=>meets(p).map(s=>s.role)));
const road=streets.filter(s=>s.role==='approach').map(s=>s.pts.reduce((sum,p,i)=>i?sum+Math.hypot(p[0]-s.pts[i-1][0],p[1]-s.pts[i-1][1]):0,0));
out({empty:Math.round(empty),bridges,road,placed:g.header.population.placed});
""", timeout=300)
    # Its far bank had a wharf 120 m long with nothing on it, the bridge's only landing.
    # The bridge now carries a road on over the floodplain from its far end.
    assert result['empty'] == 0 and result['placed'] == 400, result
    assert result['bridges'] and all(all(ends) for ends in result['bridges']), result
    assert any('approach' in roles for ends in result['bridges'] for roles in ends), result
    assert max(result['road']) >= 150, result


def test_a_mining_village_has_its_smithy():
    result = run("""
const wards=async goods=>{
 const g=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:44,settlement:{name:'Silverdelve',population:600,goods,elevation:1500,temperature:6,biome:'mountain',roadBearings:[200]}}});
 const chunk=doc.decodeChunk(g.chunks.get('d1')),names=chunk.enums['blocks.ward'],out_={};
 for(let i=0;i<chunk.blocks.count;i++){const w=names[chunk.blocks.ward[i]];out_[w]=(out_[w]||0)+1;}
 return {wards:out_,placed:g.header.population.placed};
};
out({mine:await wards(['silver','iron','lead']),farm:await wards(['grain','wool'])});
""", timeout=300)
    # A mining camp of 600 whose market sells silver, iron and lead had no forge: only a
    # town of 1,500 had smithies. A farming village of the same size still has none.
    assert result['mine']['wards'].get('smithy') == 2 and result['mine']['placed'] == 600, result
    assert 'smithy' not in result['farm']['wards'], result



def test_a_mining_camp_stands_among_mountains_with_its_workings():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const upland=await import('./web/cartovox-city-upland.js');
const make=goods=>city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:44,settlement:{name:'Silverdelve',population:600,goods,elevation:1500,temperature:6,biome:'mountain',roadBearings:[200]}}});
const mine=await make(['silver','iron','lead']),farm=await make(['grain','wool']);
const field=terrain.fieldFromDocument(mine.header.terrain,mine.terrainFiles.height,mine.terrainFiles.water);
const foot=mine.header.plan.footprint,[ex,ey,ew,eh]=mine.header.frame.extent;
const inside=p=>foot.some(r=>veg.pointInRing(p[0],p[1],r));
const hs=[];for(let y=ey+20;y<ey+eh;y+=40)for(let x=ex+20;x<ex+ew;x+=40)hs.push({p:[x,y],h:field.heightAt([x,y]),in:inside([x,y])});
const town=hs.filter(s=>s.in).map(s=>s.h),rim=hs.filter(s=>!s.in).map(s=>s.h);
const roads=veg.fieldRoads(mine.header,id=>doc.decodeChunk(mine.chunks.get(id)));
const works=upland.mineWorkings(mine.header,field,foot,roads);
const land=veg.countryside(field,foot,mine.header.frame.extent,mine.header.seed,roads,veg.farmingFor(mine.header),0,true);
const ffield=terrain.fieldFromDocument(farm.header.terrain,farm.terrainFiles.height,farm.terrainFiles.water);
const crossing=works.tracks.filter(line=>line.some((p,i)=>i&&[.25,.5,.75].some(t=>inside([line[i-1][0]+(p[0]-line[i-1][0])*t,line[i-1][1]+(p[1]-line[i-1][1])*t])))).length;
out({farming:veg.farmingFor(mine.header),townSpread:Math.max(...town)-Math.min(...town),rise:Math.max(...rim)-Math.min(...town),
 sites:works.sites.map(s=>s.kind),yard:!!works.yard,mills:works.mills.map(m=>m.kind).sort(),tracks:works.tracks.length,crossing,
 slopes:works.sites.map(s=>field.slopeAt(s.at)),terraces:land.plots.filter(p=>p.kind==='terrace').length,
 placed:mine.header.population.placed,farmWorks:upland.mineWorkings(farm.header,ffield,farm.header.plan.footprint,[])});
""", timeout=300)
    # A mining camp at 1,500 m stood on a level plain among a lowland's strips, with no
    # trace of its silver, iron and lead. Its own ground stays level (its plan is as it
    # was); the mountains rise round it, farmed as upland, terraced on the slopes.
    assert result['farming'] == 'cold' and result['placed'] == 600, result
    assert result['townSpread'] < 2 and result['rise'] > 100, result
    assert result['terraces'] > 0, result
    # Adits in the hillsides near the town, each with its track, none across the town; an
    # ore yard with a smelter for the iron and lead and a stamp mill for the silver.
    assert len(result['sites']) >= 3 and 'adit' in result['sites'], result
    assert all(s >= 0.1 for k, s in zip(result['sites'], result['slopes']) if k == 'adit'), result
    assert result['yard'] and result['mills'] == ['smelter', 'stamp'], result
    assert result['tracks'] == len(result['sites']) + 1 and result['crossing'] == 0, result
    # A farming village of the same size has no workings.
    assert result['farmWorks'] is None, result


def test_a_mountain_city_planned_by_districts_stands_among_mountains_too():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const make=elevation=>city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:61,settlement:{name:'Highhold',population:40000,
 goods:['silver','wool'],elevation,temperature:5,biome:'mountain',roadBearings:[30,200]}}});
const look=g=>{
 const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
 const foot=g.header.plan.footprint,[ex,ey,ew,eh]=g.header.frame.extent,base=g.header.recipe.settlement.elevation;
 const town=[],rim=[];
 for(let y=ey+25;y<ey+eh;y+=50)for(let x=ex+25;x<ex+ew;x+=50)(foot.some(r=>veg.pointInRing(x,y,r))?town:rim).push(field.heightAt([x,y])-base);
 return {districts:g.header.plan.districts.length,plan:g.header.plan.districts.map(d=>d.sha256),footprint:g.header.plan.footprint,
  townSpread:Math.max(...town)-Math.min(...town),rise:Math.max(...rim)};
};
// 1,100 m in the mountains is below the upland line: the same plan on level ground.
out({high:look(await make(1700)),low:look(await make(1100))});
""", timeout=300)
    high, low = result['high'], result['low']
    # A city of 40,000 at 1,700 m, planned district by district, stood on a level plain to
    # its sheet's edge. Its plan reads its ground, so the mountain sides are laid past its
    # footprint once it is planned: the plan is the one level ground gave, the town's own
    # ground stays level, and the sides rise round it.
    assert high['districts'] > 1 and high['plan'] == low['plan'] and high['footprint'] == low['footprint']
    assert high['townSpread'] < 1 and high['rise'] > 100 and low['rise'] < 1, (high['rise'], low['rise'])


def test_a_walled_mining_towns_tracks_go_round_to_its_gates():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const upland=await import('./web/cartovox-city-upland.js');
const g=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:67,settlement:{name:'Emberfold',population:3500,temple:true,plaza:true,walls:true,
 goods:['sulphur','obsidian'],temperature:15,elevation:700,roadBearings:[200,300]}},
 intent:{terrainEdits:[{op:'raise',centre:[1500,-1200],radius:2200,amount_m:900,falloff:'smooth'}]}});
const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
const foot=g.header.plan.footprint,roads=veg.fieldRoads(g.header,id=>doc.decodeChunk(g.chunks.get(id)));
const works=upland.mineWorkings(g.header,field,foot,roads);
const inside=p=>foot.some(r=>veg.pointInRing(p[0],p[1],r));
const crossing=works.tracks.filter(line=>line.some((p,i)=>i&&[.25,.5,.75].some(t=>inside([line[i-1][0]+(p[0]-line[i-1][0])*t,line[i-1][1]+(p[1]-line[i-1][1])*t])))).length;
const onRoad=p=>Math.min(...roads.map(l=>l.slice(1).reduce((m,q,i)=>{const a=l[i],dx=q[0]-a[0],dy=q[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.min(m,Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy));},Infinity)));
out({tracks:works.tracks.length,crossing,ends:works.tracks.map(l=>onRoad(l.at(-1)))});
""", timeout=300)
    # A walled mining town's tracks ran to the foot of its wall, or across the town to a
    # road on its far side: they go round outside the wall to a road out of a gate now.
    assert result['tracks'] >= 2 and result['crossing'] == 0, result
    assert all(d < 1 for d in result['ends']), result


def test_a_tundra_trading_post_has_paddocks_not_fields():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const g=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:79,settlement:{name:'Frostgate',population:350,trade:true,goods:['furs','hides','fish'],
 biome:'tundra',temperature:-6,elevation:120,roadBearings:[40,220]},waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:130,riverWidthM:40}}});
const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
const roads=veg.fieldRoads(g.header,id=>doc.decodeChunk(g.chunks.get(id)));
const farming=veg.farmingFor(g.header);
const land=veg.countryside(field,g.header.plan.footprint,g.header.frame.extent,g.header.seed,roads,farming,0,true);
const kinds={};for(const p of land.plots)kinds[p.kind]=(kinds[p.kind]||0)+1;
out({farming,kinds,trees:land.trees.length,cold:veg.farmingFor({recipe:{settlement:{biome:'tundra',temperature:1}}}),placed:g.header.population.placed});
""", timeout=300)
    # A trading post of 350 at -6 degrees was farmed in a lowland's hedged strips with a
    # wood beside it: the herds' paddocks and kitchen gardens lie by its houses now, and
    # the open tundra beyond. A tundra's edge at 1 degree is still farmed as cold country.
    assert result['farming'] == 'tundra' and result['placed'] == 350, result
    assert set(result['kinds']) <= {'pasture', 'allotments'} and result['kinds'], result
    assert result['trees'] == 0, result
    assert result['cold'] == 'cold', result


def test_a_salt_town_has_its_salt_pans_by_the_water():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const upland=await import('./web/cartovox-city-upland.js');
const g=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:53,settlement:{name:'Saltmere',population:2500,temple:true,plaza:true,trade:true,
 goods:['salt','dates','livestock'],biome:'desert',temperature:27,elevation:-20,roadBearings:[100,280]}},
 intent:{terrainEdits:[{op:'water',kind:'lake',name:'The Salt Pan',polygon:[[350,-900],[1600,-1000],[1900,-200],[1700,700],[700,900],[380,300]]}]}});
const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
const foot=g.header.plan.footprint,roads=veg.fieldRoads(g.header,id=>doc.decodeChunk(g.chunks.get(id)));
const works=upland.mineWorkings(g.header,field,foot,roads);
const pans=works?.pans?.rings||[];
const corners=pans.flat();
const shore=p=>{for(let r=10;r<=200;r+=10)for(let k=0;k<16;k++)if(field.isWet([p[0]+Math.cos(k*Math.PI/8)*r,p[1]+Math.sin(k*Math.PI/8)*r]))return r;return Infinity;};
out({pans:pans.length,sites:works?.sites.length,dry:corners.every(p=>!field.isWet(p)),out:corners.every(p=>!foot.some(r=>veg.pointInRing(p[0],p[1],r))),
 shore:Math.min(...corners.map(shore)),tracks:works?.tracks.length});
""", timeout=300)
    # A desert town whose market sells salt, by a salt lake, showed no trace of how it
    # won its salt: its pans lie by the shore now, on dry level ground outside the town,
    # with their salt house and a track to the town. It digs nothing, so it has no mines.
    assert result['pans'] == 12 and result['sites'] == 0, result
    assert result['dry'] and result['out'] and result['shore'] <= 150, result
    assert result['tracks'] == 1, result


def test_a_salt_flat_is_crossed_but_never_built_on_or_moored_at():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const upland=await import('./web/cartovox-city-upland.js');
const ground=await import('./web/cartovox-city-art-ground.js');
const check=g=>{
 const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
 const foot=g.header.plan.footprint,roads=veg.fieldRoads(g.header,id=>doc.decodeChunk(g.chunks.get(id)));
 let onSalt=0,crossing=0;
 for(const d of g.header.plan.districts){
  const c=doc.decodeChunk(g.chunks.get(d.id)),[ox,oy]=c.origin;
  const at=(t,i)=>{let x=0,y=0,n=0;for(let v=t.offsets[i];v<t.offsets[i+1];v++){x+=t.coords[2*v]+ox;y+=t.coords[2*v+1]+oy;n++;}return [x/n,y/n];};
  for(let i=0;i<c.buildings.count;i++)if(field.isSalt(at(c.buildings,i)))onSalt++;
 }
 const works=upland.mineWorkings(g.header,field,foot,roads);
 const land=veg.countryside(field,foot,g.header.frame.extent,g.header.seed,roads,veg.farmingFor(g.header));
 const ops=ground.paintGround(field,foot,'plan','full',[-3000,-3000,3000,3000],{header:g.header,chunks:new Map(),mpp:.5});
 const flat=field.salt[0]?.polygon||[];
 const c=flat.reduce((s,p)=>[s[0]+p[0]/flat.length,s[1]+p[1]/flat.length],[0,0]);
 return {kinds:g.terrainFiles.water.bodies.map(b=>b.kind),wet:field.water.length,onSalt,placed:g.header.population.placed,
  harbours:(g.header.plan.harbours||[]).length,cost:Number.isFinite(field.cost([c[0]-30,c[1]],[c[0]+30,c[1]])),
  buildable:field.buildable(c),pans:works?.pans?.rings.length||0,onFlat:(works?.pans?.rings||[]).flat().every(p=>field.isSalt(p)),
  house:(works?.pans?.house||[]).every(p=>!field.isSalt(p)&&!field.isWet(p)),fields:land.plots.filter(p=>p.ring.some(q=>field.isSalt(q))).length,
  legend:ops.some(op=>op.legend==='salt'),cracks:ops.some(op=>op.layer===2&&op.kind==='lines')};
};
const menu=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:53,settlement:{name:'Saltmere',population:2500,temple:true,plaza:true,
 goods:['dates','livestock'],biome:'desert',temperature:27,elevation:120,roadBearings:[100,280]},
 waterSystem:{version:1,basis:'authored',surface:'lake',lakeRegime:'seasonal_salt_pan',bearingDeg:90}}});
const drawn=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:9,settlement:{name:'Crustwell',population:1200,temple:true,plaza:true,roadBearings:[90]}},
 intent:{terrainEdits:[{op:'water',kind:'salt',name:'The White Pan',polygon:[[150,-500],[1200,-600],[1300,400],[200,500]]}]}});
out({menu:check(menu),drawn:check(drawn)});
""", timeout=300)
    # A salt flat, from the Water menu (a recipe's seasonal salt pan) or drawn: white crust
    # beside the town, not water. The town builds round it, its roads may cross it, no
    # harbour comes to it, no field is laid on it, and its pans are cut in its crust at the
    # edge with the salt house on the shore beside them, though the town sells no salt.
    for case in ('menu', 'drawn'):
        r = result[case]
        assert r['kinds'] == ['salt'] and r['wet'] == 0, r
        assert r['onSalt'] == 0 and r['harbours'] == 0 and r['placed'] >= 1100, r
        assert r['cost'] and not r['buildable'], r
        assert r['pans'] == 12 and r['onFlat'] and r['house'], r
        assert r['fields'] == 0 and r['legend'] and r['cracks'], r


def test_the_workings_are_named_keyed_and_exported():
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const sheet=await import('./web/city-sheet.js');
const labels=await import('./web/cartovox-city-labels.js');
const look=async g=>{
 const view=tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
 const [ex,ey,ew,eh]=g.header.frame.extent,area=[ex,ey,ex+ew,ey+eh];
 const gj=tiles.areaFeatures(view,area),kinds={};
 for(const f of gj.features)kinds[f.properties.kind]=(kinds[f.properties.kind]||0)+1;
 const scene=sheet.illustratedScene(g,area,{});
 return {legend:tiles.legendFor(view,area,1.5,'plan'),kinds,names:gj.features.filter(f=>/^mine_(adit|shaft)$/.test(f.properties.kind)).map(f=>f.properties.name),
  labels:labels.placeLabels(view,.4,'plan').map(l=>l.text),sheetKeys:sheet.sheetLegendKeys(scene),
  svg:await tiles.areaSvg(view,{area,width:900,height:Math.round(900*eh/ew)})};
};
const mine=await look(await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:44,settlement:{name:'Silverdelve',population:600,goods:['silver','iron','lead'],elevation:1500,temperature:6,biome:'mountain',roadBearings:[200]}}}));
const salt=await look(await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:53,settlement:{name:'Saltmere',population:2500,temple:true,plaza:true,
 goods:['salt','dates','livestock'],biome:'desert',temperature:27,elevation:120,roadBearings:[100,280]},
 waterSystem:{version:1,basis:'authored',surface:'lake',lakeRegime:'seasonal_salt_pan',bearingDeg:90}}}));
out({mine,salt});
""", timeout=300)
    mine, salt = result['mine'], result['salt']
    # A mining camp's adits are named for what they dig, on the map and in the GeoJSON; its
    # workings have a key entry on the map and on the illustrated sheet; the vector drawing
    # holds them as one class, in layer groups.
    assert 'mines' in mine['legend'] and 'mines' in mine['sheetKeys'], mine['legend']
    assert mine['kinds'].get('mine_adit', 0) + mine['kinds'].get('mine_shaft', 0) >= 3 and mine['kinds']['ore_yard'] == 1, mine['kinds']
    assert mine['kinds']['smelter'] == 1 and mine['kinds']['stamp_mill'] == 1 and mine['kinds']['track'] >= 3, mine['kinds']
    assert len(set(mine['names'])) == len(mine['names']) and all(n.endswith(('Adit', 'Shaft')) for n in mine['names']), mine['names']
    assert any(n in mine['labels'] for n in mine['names']) and 'Smelter' in mine['labels'], mine['labels']
    root = ElementTree.fromstring(mine['svg'])
    groups = [g.get('id') for g in root.iter('{http://www.w3.org/2000/svg}g')]
    assert 'layer-buildings' in groups and 'layer-streets' in groups and 'class="workings"' in mine['svg']
    # A salt town by its salt flat: the flat and its pans keyed, its salt house named.
    assert {'salt', 'saltpans'} <= set(salt['legend']) and {'salt', 'saltpans'} <= set(salt['sheetKeys']), salt['legend']
    assert salt['kinds']['salt_flat'] == 1 and salt['kinds']['salt_pan'] == 12 and salt['kinds']['salt_house'] == 1, salt['kinds']
    assert 'Salt House' in salt['labels'], salt['labels']


def test_a_crossroads_fair_town_holds_its_fair_beside_a_road_out():
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const ground=await import('./web/cartovox-city-art-ground.js');
const labels=await import('./web/cartovox-city-labels.js');
const veg=await import('./web/cartovox-city-art-vegetation.js');
const look=async roadBearings=>{
 const g=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:97,settlement:{name:'Fairhaven Cross',population:3000,temple:true,plaza:true,trade:true,
  goods:['wool','cloth','livestock'],roadBearings}}});
 const view=tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
 const fair=ground.fairOf(g.header,view.field,g.header.plan.footprint,view.cache,view.chunks);
 const inTown=p=>g.header.plan.footprint.some(r=>veg.pointInRing(p[0],p[1],r));
 return {fair:!!fair,booths:fair?.booths.length,pens:fair?.pens.length,clear:fair?fair.ring.every(p=>!inTown(p)&&!view.field.isWet(p)):null,
  named:labels.placeLabels(view,.4,'plan').some(l=>l.text==='Fair Field')};
};
out({cross:await look([0,90,180,270]),road:await look([0,180])});
""", timeout=300)
    # Walk: a crossroads fair town of 3,000 had no ground for its fair. Where three roads or
    # more meet at a market town, its fair field lies beside a road out: booths down its
    # sides, pens at its far end, outside the town, named. A town on one road has none.
    cross = result['cross']
    assert cross['fair'] and cross['booths'] == 22 and cross['pens'] == 5 and cross['clear'] and cross['named'], cross
    assert not result['road']['fair'], result['road']

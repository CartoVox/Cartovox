"""Streets, plots and water laid to the ground (F-4d): contour streets and switchback
approaches on a hill, the main street along the contour on a regional slope, stepped
lanes, terraced plots with their retaining walls, braided rivers with bars that the
bridges hop between, and lakes traced from their basin. Level towns keep their plans."""
from test_settlement_generator import worker

# The recipes these tests stand on: a hill town, a crag, a street village on a steep
# regional slope, a braided river and two lakes.
TOWNS = """
const water=(surface,extra={})=>({version:1,basis:'authored',surface,bearingDeg:120,riverWidthM:14,riverRegime:'unknown',lakeRegime:'unknown',pondCount:1,pondKind:'pond',springCount:0,wellCount:2,cisternCount:0,showAquifer:false,aquiferId:null,aquiferName:null,groundwaterDepthM:null,groundwaterYieldM3Day:null,renewable:null,dailyLitresPerPerson:90,notes:[],...extra});
const ctx=(relief,uphill)=>({version:1,design:{forest_fraction:.2,farm_fraction:.5,orientation_rad:0},evidence:{regional_relief_m:relief,uphill_angle_rad:uphill,grid_cell_km:{north_south:27.8,east_west:22}}});
const town=(name,population,seed,rest={})=>({version:1,engine:'auto',seed,settlement:{name,population,port:false,citadel:false,walls:true,plaza:true,temple:true,shanty:false,capital:false,biome:'temperate',roadBearings:[0,180]},...rest});
const HILL=town('Hillburg',4000,9,{layout:'hilltop',waterSystem:water('none',{springCount:2,cisternCount:2}),worldContext:ctx(400,.7)});
const CRAG=town('Crag',600,45,{layout:'hilltop',waterSystem:water('none',{springCount:1}),worldContext:ctx(320,1.1)});
const SLOPE=town('Steepside',3000,41,{layout:'linear',waterSystem:water('none',{springCount:2}),worldContext:ctx(3000,.4)});
const BRAIDED=town('Braidford',3000,49,{waterSystem:water('river',{riverForm:'braided',riverWidthM:40})});
const LAKE=town('Tarn',900,53,{waterSystem:water('lake',{springCount:1}),worldContext:ctx(600,.3)});
const LOWLAKE=town('Meerhaven',5000,55,{waterSystem:water('lake')});
import {siteTerrain,stretchGrade,slopeAt,MAX_ROAD_GRADE,LANE_GRADE} from './web/cartovox-settlement-terrain.js';
const groundOf=(r,out)=>{const m=out.source.geojson.metadata.town;return siteTerrain(r,{radius:m.plan_radius_m,archetype:m.archetype,hillRadius:Math.max(60,m.plan_radius_m*1.5)});};
const legs=f=>f.geometry.coordinates.slice(1).map((q,i)=>[f.geometry.coordinates[i],q]);
"""


def test_level_ground_leaves_the_plan_as_it_was_drawn():
    result = worker(TOWNS + """
import {conformStreets} from './web/cartovox-settlement-terrain.js';
const lines=[{pts:[[0,0],[300,0]],cls:5,width:9,role:'main'}];
const level=siteTerrain(recipe,{radius:200,archetype:'hilltop'}),tilted=siteTerrain(SLOPE,{radius:200,archetype:'linear'});
const out=await generate(),f=out.semantic.features;
console.log(JSON.stringify({level:conformStreets(lines,level)===lines,tilted:conformStreets(lines,tilted)===lines,
  tags:f.filter(x=>x.properties.stepped||x.properties.follows_contour||['terrace-wall','terrace','bar'].includes(x.properties.kind)).length,
  report:out.source.geojson.metadata.terraces===undefined}));
""")
    # A regional slope is never steeper than a cart road, so its streets are not re-laid;
    # its main axis is turned along the contour instead (the next test).
    assert result == {"level": True, "tilted": True, "tags": 0, "report": True}


def test_a_large_hill_towns_main_streets_wind_up_its_hill_at_a_carts_grade_between_its_ring_streets():
    result = worker(TOWNS + """
// A hill town of over about 5,000 keeps its rings on the contours (a smaller one winds up
// its hill in one street, below), and its main streets wind up the hill across them.
const rows=[];
for(const [population,seed] of [[8000,9],[6000,73],[14000,73]]){
const BIG={...HILL,seed,settlement:{...HILL.settlement,population,roadBearings:[0,120,240]}};
const out=await generate(BIG),f=out.semantic.features,g=groundOf(BIG,out),R=out.source.geojson.metadata.town.built_radius_m;
const roads=f.filter(x=>x.properties.kind==='road'&&x.properties.bearing_deg===undefined);
const inside=([a,b])=>Math.hypot(...a)<R&&Math.hypot(...b)<R;
const main=roads.filter(x=>['main','town','royal'].includes(x.properties.class));
const winding=roads.filter(x=>x.properties.role==='main');
const rings=roads.filter(x=>x.properties.role==='ring'&&x.properties.class==='town');
const stepped=roads.filter(x=>x.properties.stepped);
// What the houses stand on: no street of the town runs through a block.
const blocks=f.filter(x=>x.properties.kind==='block').map(x=>x.geometry.coordinates[0]);
const within=(p,ring)=>{let hit=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])hit=!hit;}return hit;};
const edge=(p,ring)=>Math.min(...ring.slice(1).map((b,i)=>{const a=ring[i],dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);}));
let through=0;
for(const [a,b] of roads.flatMap(legs)){const n=Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/2);for(let k=1;k<n;k++){const p=[a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n];if(blocks.some(ring=>within(p,ring)&&edge(p,ring)>2))through++;}}
rows.push({population,mainLegs:main.flatMap(legs).filter(inside).length,
  steepest:Math.max(...main.flatMap(legs).filter(inside).map(l=>stretchGrade(g.height,...l))),
  winding:winding.length,reach:Math.max(...winding.flatMap(x=>x.geometry.coordinates).map(p=>Math.hypot(...p)))/R,
  ringsLevel:rings.every(x=>legs(x).every(([a,b])=>stretchGrade(g.height,a,b)<=MAX_ROAD_GRADE*1.05+.005)),
  straight:stretchGrade(g.height,[0,-R*.9],[0,-R*.3]),through,
  steppedSteep:stepped.every(x=>legs(x).some(([a,b])=>stretchGrade(g.height,a,b)>LANE_GRADE)),
  steppedMain:stepped.filter(x=>['main','town','royal'].includes(x.properties.class)).length,stepped:stepped.length,
  report:out.source.geojson.metadata.terraces});
}
console.log(JSON.stringify(rows));
""")
    for row in result:
        # Straight up the hill a cart would climb more steeply than it can.
        assert row["straight"] > 0.1, row
        # Its main streets wind from the top out past the town's edge, and no main street
        # (they, the ring streets, the roads in) is steeper than a cart's 1 in 12. Before,
        # the road in was laid in ramps over the blocks between the rings at up to 1 in 6.
        assert row["mainLegs"] > 50 and row["winding"] >= 3 and row["reach"] > 0.9, row
        assert row["steepest"] <= 0.08 * 1.05 + 0.005, row
        assert row["ringsLevel"], row
        # No street runs through a block.
        assert row["through"] == 0, row
        # Its hill is no steeper than its main streets can wind up (about 1 in 6.5 at
        # most), so a lane straight up it is rarely stairs; any that is, is a lane.
        assert row["steppedSteep"] and row["steppedMain"] == 0, row
        assert (row["report"] or {}).get("stepped_lanes", 0) == row["stepped"], row


def test_a_hill_town_winds_up_its_hill_in_one_street_to_its_market_with_back_streets_between():
    result = worker(TOWNS + """
const out=await generate(HILL),f=out.semantic.features,g=groundOf(HILL,out),R=out.source.geojson.metadata.town.built_radius_m;
const roads=f.filter(x=>x.properties.kind==='road'&&x.properties.bearing_deg===undefined);
const main=roads.filter(x=>x.properties.role==='main').flatMap(legs),back=roads.filter(x=>x.properties.role==='back').flatMap(legs);
let swept=0;for(const [a,b] of main){let d=Math.atan2(b[1],b[0])-Math.atan2(a[1],a[0]);d=((d+3*Math.PI)%(2*Math.PI))-Math.PI;swept+=Math.abs(d);}
const steps=roads.filter(x=>x.properties.role==='steps');
const market=roads.filter(x=>x.properties.role==='market-ring').flatMap(x=>x.geometry.coordinates).map(p=>Math.hypot(...p));
console.log(JSON.stringify({rings:roads.filter(x=>x.properties.role==='ring').length,turns:swept/(2*Math.PI),slope:g.maxSlope,
  steepest:Math.max(...main.map(l=>stretchGrade(g.height,...l))),backSteepest:Math.max(...back.map(l=>stretchGrade(g.height,...l))),
  back:back.length,steps:steps.length,stepped:steps.filter(x=>x.properties.stepped).length,market:market.length?Math.max(...market):null,R,
  approachIn:roads.filter(x=>x.properties.role==='approach').flatMap(legs).filter(([a,b])=>Math.hypot(...a)<R*.8||Math.hypot(...b)<R*.8).length}));
""")
    # A town of 4,000 on a hill of about 1 in 4 winds up it in one street to its market
    # place on the top, as a hill village does, not rings with its road ramped across
    # them through the blocks; the street climbs no steeper than a hill village's.
    assert result["slope"] > 0.2 and result["rings"] == 0, result
    assert result["turns"] > 1.2 and result["steepest"] <= 0.05, result
    # Back streets along the contours between its turns, and lanes straight up the slope,
    # most of them in steps; the road in ends at the foot of the town.
    assert result["back"] > 20 and result["backSteepest"] <= 0.06, result
    assert result["steps"] >= 8 and result["stepped"] >= result["steps"] // 2, result
    assert result["market"] is not None and result["market"] < result["R"] * .3, result
    assert result["approachIn"] == 0, result


def test_a_hill_village_winds_up_its_hill_in_one_street_with_steps_between_its_turns():
    result = worker(TOWNS + """
const out=await generate(CRAG),f=out.semantic.features,g=groundOf(CRAG,out),R=out.source.geojson.metadata.town.built_radius_m;
const roads=f.filter(x=>x.properties.kind==='road');
const main=roads.filter(x=>x.properties.role==='main').flatMap(legs);
// How far round the hill's top the main street goes, in turns.
let swept=0;for(const [a,b] of main){let d=Math.atan2(b[1],b[0])-Math.atan2(a[1],a[0]);d=((d+3*Math.PI)%(2*Math.PI))-Math.PI;swept+=Math.abs(d);}
const steps=roads.filter(x=>x.properties.role==='steps');
console.log(JSON.stringify({rings:roads.filter(x=>x.properties.role==='ring').length,turns:swept/(2*Math.PI),
  steepest:Math.max(...main.map(l=>stretchGrade(g.height,...l))),slope:g.maxSlope,
  steps:steps.length,stepped:steps.filter(x=>x.properties.stepped).length,
  approachIn:roads.filter(x=>x.properties.role==='approach').flatMap(legs).filter(([a,b])=>Math.hypot(...a)<R*.8||Math.hypot(...b)<R*.8).length}));
""")
    # A village on a crag (ground about 1 in 4) is one street winding up round its hill
    # to the green on top, not a hill town's rings with its road ramped across them.
    assert result["slope"] > 0.2 and result["rings"] == 0
    assert result["turns"] > 1.5 and result["steepest"] <= 0.08
    # The road in ends at the foot of the village, and lanes run straight up the slope
    # between the turns, most of them in steps.
    assert result["approachIn"] == 0
    assert result["steps"] >= 6 and result["stepped"] >= result["steps"] // 2


def test_a_regional_slope_lays_the_main_street_along_the_contour():
    result = worker(TOWNS + """
const out=await generate(SLOPE),g=siteTerrain(SLOPE,{radius:300,archetype:'linear'});
const spine=out.semantic.features.filter(x=>x.properties.kind==='road'&&x.properties.role==='main');
// The main street's run, as the principal axis of its points, against the contour. The
// street itself wanders, as a street village's does.
const pts=spine.flatMap(f=>f.geometry.coordinates),mx=pts.reduce((s,p)=>s+p[0],0)/pts.length,my=pts.reduce((s,p)=>s+p[1],0)/pts.length;
let xx=0,xy=0,yy=0;for(const [x,y] of pts){xx+=(x-mx)**2;xy+=(x-mx)*(y-my);yy+=(y-my)**2;}
const axis=Math.atan2(2*xy,xx-yy)/2,dir=[Math.cos(axis),Math.sin(axis)];
console.log(JSON.stringify({tilt:g.tilt,legs:spine.length,angle:Math.asin(Math.min(1,Math.abs(dir[0]*g.uphill[0]+dir[1]*g.uphill[1])))*180/Math.PI}));
""")
    assert result["tilt"] > 0.05 and result["legs"] > 5
    # It runs across the slope, along the contour.
    assert result["angle"] < 12


def test_steep_plots_are_terraced_and_every_house_stands_on_its_terrace():
    result = worker(TOWNS + """
const rows=[];
for(const r of [HILL,CRAG]){
 const out=await generate(r),f=out.semantic.features,g=groundOf(r,out);
 const walls=f.filter(x=>x.properties.kind==='terrace-wall');
 const built=f.filter(x=>['house','shanty','temple','hall','citadel','granary','fountain','well','cistern','spring','tower','gate','market'].includes(x.properties.kind)&&x.geometry.type==='Polygon').map(x=>x.geometry.coordinates[0]);
 const inside=([x,y],ring)=>{let s=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])s=!s;}return s;};
 // Points along each wall inside a house or anything else standing on the plots.
 let through=0,legsTotal=0,downhillRight=0,alongContour=0;
 for(const w of walls)for(const [a,b] of legs(w)){const l=Math.hypot(b[0]-a[0],b[1]-a[1]);if(l<1)continue;legsTotal++;
  for(let t=.05;t<1;t+=.1){const p=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];if(built.some(ring=>inside(p,ring)))through++;}
  const m=[(a[0]+b[0])/2,(a[1]+b[1])/2],right=[(b[1]-a[1])/l,-(b[0]-a[0])/l];if(g.height([m[0]+right[0],m[1]+right[1]])<g.height([m[0]-right[0],m[1]-right[1]]))downhillRight++;
  const gx=g.height([m[0]+1,m[1]])-g.height([m[0]-1,m[1]]),gy=g.height([m[0],m[1]+1])-g.height([m[0],m[1]-1]),gl=Math.hypot(gx,gy)||1;
  if(Math.abs(((b[0]-a[0])*gx+(b[1]-a[1])*gy)/(l*gl))<=Math.sin(40*Math.PI/180))alongContour++;}
 rows.push({walls:walls.length,through,legsTotal,downhillRight,alongContour,drops:walls.every(w=>w.properties.drop_m>=.7)});
}
console.log(JSON.stringify(rows));
""")
    for row in result:
        assert row["walls"] > 50
        # A wall never runs through a house, a landmark or a well: each house stands
        # wholly on its own terrace.
        assert row["through"] == 0
        # Walls are drawn along the contour with the lower terrace on their ticked side.
        assert row["alongContour"] >= row["legsTotal"] * 0.9
        assert row["downhillRight"] >= row["legsTotal"] * 0.95
        assert row["drops"]


def test_each_terrace_is_cut_into_the_hill_and_filled_below_and_the_earth_is_counted():
    result = worker(TOWNS + """
import {terraceReport,terraceSummary} from './web/cartovox-settlement-terraces.js';
const rows=[];
for(const r of [HILL,CRAG]){
 const out=await generate(r),f=out.semantic.features,g=groundOf(r,out),meta=out.source.geojson.metadata.terraces;
 const works=f.filter(x=>x.properties.kind==='terrace');
 const centroid=ring=>{const pts=ring.slice(0,-1);return [pts.reduce((s,p)=>s+p[0],0)/pts.length,pts.reduce((s,p)=>s+p[1],0)/pts.length];};
 // A cut stands where the ground is above its terrace's level, a fill where it is below.
 const wrongSide=works.filter(x=>{const h=g.height(centroid(x.geometry.coordinates[0]))-x.properties.level_m;return x.properties.role==='cut'?h<0:h>0;}).length;
 const sum=role=>works.filter(x=>x.properties.role===role).reduce((s,x)=>s+x.properties.volume_m3,0);
 // Earthworks are appended after everything else: nothing earlier moves for them.
 const first=f.findIndex(x=>x.properties.kind==='terrace');
 rows.push({works:works.length,roles:[...new Set(works.map(x=>x.properties.role))].sort(),wrongSide,cut:sum('cut'),fill:sum('fill'),
  report:meta,again:terraceReport(f),last:f.slice(first).every(x=>x.properties.kind==='terrace'),
  depths:works.every(x=>x.properties.depth_m>=.25&&x.properties.volume_m3>0),summary:terraceSummary(meta)});
}
console.log(JSON.stringify(rows));
""")
    for row in result:
        assert row["works"] > 100 and row["roles"] == ["cut", "fill"] and row["last"] and row["depths"]
        assert row["wrongSide"] <= row["works"] * 0.02
        # Each terrace is levelled where cut and fill meet, so the earth dug out of the
        # hill about makes up the ground below it.
        assert 0.8 < row["cut"] / row["fill"] < 1.25
        assert row["report"]["cut_m3"] == row["cut"] and row["report"]["fill_m3"] == row["fill"]
        assert row["again"] == row["report"]
        assert "m³ cut from the hill" in row["summary"]


def test_steep_braided_and_lake_towns_stay_navigable_with_no_street_through_a_building():
    result = worker(TOWNS + """
import {navigabilityReport} from './web/cartovox-settlement-navigability.js';
const rows=[];
for(const r of [HILL,CRAG,SLOPE,BRAIDED,LAKE,LOWLAKE]){const out=await generate(r),rep=navigabilityReport(out.semantic);
 rows.push({name:r.settlement.name,unreachable:rep.unreachable.length,crossings:rep.crossings.length,checked:rep.checked});}
console.log(JSON.stringify(rows));
""")
    assert all(row["checked"] > 100 for row in result)
    assert [row for row in result if row["unreachable"] or row["crossings"]] == []


def test_a_braided_river_has_bars_and_its_bridges_hop_between_them():
    result = worker(TOWNS + """
import {riverChannel,riverBanks} from './web/cartovox-settlement-banks.js';
const single=riverChannel({half:600,width:30,bearingDeg:90,form:'wandering',seed:4}),braid=riverChannel({half:600,width:30,bearingDeg:90,form:'braided',seed:4});
const inside=([x,y],ring)=>{let s=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])s=!s;}return s;};
const out=await generate(BRAIDED),f=out.semantic.features,bars=f.filter(x=>x.properties.kind==='bar'),river=f.find(x=>x.properties.water_kind==='river').geometry.coordinates[0];
const bridges=f.filter(x=>x.properties.kind==='bridge');
console.log(JSON.stringify({singleBars:single.bars.length,sameRing:JSON.stringify(riverBanks({half:600,width:30,bearingDeg:90,form:'wandering',seed:4}))===JSON.stringify(single.ring),
  braidBars:braid.bars.length,barsInWater:braid.bars.every(b=>b.points.every(p=>inside(p,braid.ring))),
  scene:bars.length,islands:bars.filter(x=>x.properties.bar_kind==='island').length,sceneInRiver:bars.every(x=>x.geometry.coordinates[0].every(p=>inside(p,river))),
  causeways:bridges.filter(x=>x.properties.role==='causeway').length,spans:bridges.filter(x=>x.properties.span).length,
  again:JSON.stringify(riverChannel({half:600,width:30,bearingDeg:90,form:'braided',seed:4}))===JSON.stringify(braid)}));
""")
    # Only a braided reach has bars, and a single-thread river is the river it was.
    assert result["singleBars"] == 0 and result["sameRing"]
    assert result["braidBars"] >= 6 and result["barsInWater"] and result["again"]
    assert result["scene"] >= 4 and result["sceneInRiver"]
    # A bridge across it rests on a bar: spans over the threads, a causeway between.
    assert result["causeways"] >= 1 and result["spans"] >= 2


def test_a_braided_river_on_a_sand_bed_has_sand_bars():
    result = worker(TOWNS + """
const bars=out=>out.semantic.features.filter(x=>x.properties.kind==='bar'&&x.properties.bar_kind!=='island');
const gravel=bars(await generate(BRAIDED));
const sandy=town('Braidford',3000,49,{waterSystem:water('river',{riverForm:'braided',riverWidthM:40,riverBed:'sand'})});
const sand=bars(await generate(sandy));
const refused=(await call('generate',{recipe:town('Mud',300,3,{waterSystem:water('river',{riverForm:'braided',riverBed:'mud'})})})).error;
console.log(JSON.stringify({gravel:gravel.map(x=>x.properties.name),sand:sand.map(x=>x.properties.name),
  same:JSON.stringify(gravel.map(x=>x.geometry))===JSON.stringify(sand.map(x=>x.geometry)),refused:String(refused||'')}));
""")
    # The same bars in the same places; only what they are made of differs.
    assert result["gravel"] and set(result["gravel"]) == {"Gravel bar"}
    assert set(result["sand"]) == {"Sand bar"} and result["same"]
    assert "gravel or sand" in result["refused"]


def test_a_lake_shore_is_where_its_basin_meets_the_water():
    result = worker(TOWNS + """
import {lakeShore} from './web/cartovox-settlement-banks.js';
const inside=([x,y],ring)=>{let s=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])s=!s;}return s;};
const perimeter=r=>r.reduce((s,p,i)=>{const q=r[(i+1)%r.length];return s+Math.hypot(q[0]-p[0],q[1]-p[1]);},0);
const lakes=relief=>[1,2,3,4,5,6].map(seed=>lakeShore({radius:300,bearingDeg:120,relief,seed}));
const high=lakes(600),low=lakes(20);
// Just inside the shore the basin is under water, just outside it is dry ground.
let agree=0,total=0;
for(const lake of [...high,...low]){const r=lake.ring;const cx=r.reduce((s,p)=>s+p[0],0)/r.length,cy=r.reduce((s,p)=>s+p[1],0)/r.length;
 for(let i=0;i<r.length;i+=3){const p=r[i],q=r[(i+1)%r.length],l=Math.hypot(q[0]-p[0],q[1]-p[1])||1,n=[(q[1]-p[1])/l,-(q[0]-p[0])/l],m=[(p[0]+q[0])/2,(p[1]+q[1])/2];
  const a=[m[0]+n[0]*4,m[1]+n[1]*4],b=[m[0]-n[0]*4,m[1]-n[1]*4],[wet,dry]=inside(a,r)?[a,b]:[b,a];total++;if(lake.basin(wet)<0&&lake.basin(dry)>0)agree++;}}
const mean=list=>list.reduce((s,v)=>s+v,0)/list.length;
const out=await generate(LAKE),f=out.semantic.features,shore=f.find(x=>x.properties.water_kind==='lake').geometry.coordinates[0];
console.log(JSON.stringify({agree:agree/total,townDry:[...high,...low].every(l=>!inside([0,0],l.ring)&&l.basin([0,0])>0),
  rugged:mean(high.map(l=>perimeter(l.ring))),smooth:mean(low.map(l=>perimeter(l.ring))),
  islandsDry:[...high,...low].every(l=>l.islands.every(r=>{const c=[r.reduce((s,p)=>s+p[0],0)/r.length,r.reduce((s,p)=>s+p[1],0)/r.length];return l.basin(c)>0;})),
  scene:shore.length>20,sceneIslands:f.filter(x=>x.properties.kind==='bar').every(x=>x.properties.bar_kind==='island')}));
""")
    assert result["agree"] > 0.95 and result["townDry"] and result["islandsDry"]
    # Where the land is high the shore is indented: markedly longer round the same lake.
    assert result["rugged"] > result["smooth"] * 1.1
    assert result["scene"] and result["sceneIslands"]

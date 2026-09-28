"""Banks traced at settlement scale (F-4e) and roads that keep to a cart's grade on a
steep hill (F-4d): river courses from the channel's own form, coasts with bays and
headlands, and approach roads across the slope rather than down it."""
from test_settlement_generator import worker

HELPERS = """
import {riverBanks,coastShore,meanderAngle,FORM_SINUOSITY} from './web/cartovox-settlement-banks.js';
const area=r=>Math.abs(r.reduce((s,p,i)=>{const q=r[(i+1)%r.length];return s+p[0]*q[1]-q[0]*p[1];},0)/2);
const perimeter=r=>r.reduce((s,p,i)=>{const q=r[(i+1)%r.length];return s+Math.hypot(q[0]-p[0],q[1]-p[1]);},0);
const inside=([x,y],r)=>{let s=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])s=!s;}return s;};
// Width across the valley axis (x here, bearing 90), measured every 5 m along it.
const widths=(r,from,to)=>{const out=[];for(let x=from;x<=to;x+=5){let n=0;for(let y=-400;y<=400;y+=.5)if(inside([x,y],r))n++;out.push(n*.5);}return out;};
"""


def test_a_river_bends_by_its_form_and_its_banks_are_not_a_constant_offset():
    result = worker(HELPERS + """
const k=1.5,omega=meanderAngle(k),n=20000;let x=0;for(let i=0;i<n;i++)x+=Math.cos(omega*Math.sin(2*Math.PI*(i+.5)/n))/n;
const straight=riverBanks({half:600,width:14,bearingDeg:90,form:'confined',seed:4}),bendy=riverBanks({half:600,width:14,bearingDeg:90,form:'meandering',seed:4});
const tight=riverBanks({half:600,width:14,bearingDeg:90,form:'meandering',floodplainM:60,seed:4});
const across=r=>{const ys=r.filter(p=>Math.abs(p[0])<500).map(p=>p[1]);return Math.max(...ys)-Math.min(...ys);};
const w=widths(bendy,-400,400).filter(v=>v>0);
console.log(JSON.stringify({sinuosity:1/x,straightBank:perimeter(straight),bendyBank:perimeter(bendy),beltConfined:across(straight),beltMeander:across(bendy),beltCapped:across(tight),
  minWidth:Math.min(...w),maxWidth:Math.max(...w),again:JSON.stringify(riverBanks({half:600,width:14,bearingDeg:90,form:'meandering',seed:4}))===JSON.stringify(bendy)}));
""")
    # The sine-generated curve at the solved angle has the sinuosity asked for.
    assert abs(result["sinuosity"] - 1.5) < 0.01
    assert result["bendyBank"] > result["straightBank"] * 1.2
    assert result["beltMeander"] > result["beltConfined"] * 2
    # The meander belt stays inside the world's floodplain.
    assert result["beltCapped"] <= 60 + 14 * 1.5
    # Wider at the bends than between them: not one width either side of a line.
    assert result["maxWidth"] > result["minWidth"] * 1.3 and result["again"]


def test_a_coast_has_bays_and_headlands_where_the_land_is_high():
    result = worker(HELPERS + """
const coasts=relief=>[1,2,3,4,5,6].map(seed=>coastShore({half:800,radius:400,shore:290,bearingDeg:90,relief,seed}));
const rockyAll=coasts(400),lowAll=coasts(20),rocky=rockyAll[0],low=lowAll[0];
// The shoreline's own length inside the sheet: the ring minus the far edges off the sheet.
const shoreLength=r=>r.reduce((s,p,i)=>{const q=r[(i+1)%r.length];return Math.abs(p[1])<700&&Math.abs(q[1])<700&&p[0]<1000&&q[0]<1000?s+Math.hypot(q[0]-p[0],q[1]-p[1]):s;},0);
const mean=list=>list.reduce((s,v)=>s+v,0)/list.length;
console.log(JSON.stringify({rocky:mean(rockyAll.map(shoreLength)),low:mean(lowAll.map(shoreLength)),
  townDry:[...rockyAll,...lowAll].every(r=>!inside([0,0],r)),seaWet:[...rockyAll,...lowAll].every(r=>inside([1200,0],r))}));
""")
    assert result["townDry"] and result["seaWet"]
    # Across six seeds a high coast's shoreline is markedly longer: it is indented.
    assert result["rocky"] > result["low"] * 1.15


def test_approach_roads_cross_a_steep_hill_at_a_cart_s_grade():
    result = worker("""
import {siteTerrain,MAX_ROAD_GRADE} from './web/cartovox-settlement-terrain.js';
const hill=structuredClone(recipe);hill.settlement.population=4000;hill.seed=9;hill.layout='hilltop';
hill.worldContext={version:1,design:{forest_fraction:.2,farm_fraction:.5,orientation_rad:0},evidence:{regional_relief_m:400,uphill_angle_rad:.7,grid_cell_km:{north_south:27.8,east_west:22}}};
const out=await generate(hill),meta=out.source.geojson.metadata,features=out.semantic.features;
// The sheet's own ground: the hill the street plan was laid on, sized from the plan's radius.
const ground=siteTerrain(hill,{radius:meta.town.built_radius_m,archetype:meta.town.archetype,hillRadius:Math.max(60,meta.town.plan_radius_m*1.5),waters:features.filter(f=>f.properties.kind==='water').map(f=>({points:f.geometry.coordinates[0],water_kind:f.properties.water_kind}))});
const approaches=features.filter(f=>f.properties.kind==='road'&&f.properties.bearing_deg!==undefined);
// Beyond the built edge only: inside it the town's own streets climb the hill.
const steepest=f=>{const all=f.geometry.coordinates,from=all.findIndex(q=>Math.hypot(q[0],q[1])>meta.town.built_radius_m*1.05),c=from<0?[]:all.slice(from);let g=0;for(let i=1;i<c.length;i++){const a=c[i-1],b=c[i],n=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/2));for(let s=1;s<=n;s++){const u=[a[0]+(b[0]-a[0])*(s-1)/n,a[1]+(b[1]-a[1])*(s-1)/n],v=[a[0]+(b[0]-a[0])*s/n,a[1]+(b[1]-a[1])*s/n];g=Math.max(g,Math.abs(ground.height(v)-ground.height(u))/Math.hypot(v[0]-u[0],v[1]-u[1]));}}return g;};
const level=structuredClone(recipe);level.settlement.population=4000;
const flat=(await generate(level)).semantic.features.filter(f=>f.properties.kind==='road'&&f.properties.bearing_deg!==undefined);
console.log(JSON.stringify({hill:ground.hill_m,winding:approaches.filter(f=>f.properties.follows_contour).length,grades:approaches.filter(f=>f.properties.follows_contour).map(steepest),
  flat:flat.map(f=>!!f.properties.follows_contour),max:MAX_ROAD_GRADE}));
""")
    assert result["hill"] == 60 and result["winding"] >= 1
    # Beyond the built edge a winding road never climbs more than 1 in 12 (5% slack for sampling).
    assert all(grade <= result["max"] * 1.06 for grade in result["grades"]), result["grades"]
    # On level ground no approach winds.
    assert result["flat"] and not any(result["flat"])


def test_a_river_wider_than_a_street_segment_is_bridged_along_the_chain():
    result = worker("""
import {selectBridgeCrossings,pathLength} from './web/cartovox-settlement-paths.js';
const river=[[[-30,-300],[30,-300],[30,300],[-30,300]]];
// The town's graph splits the street at junctions, one of them in the water.
const roads=[{id:'west',class:'town',width:6,points:[[-80,0],[-10,0]]},{id:'mid',class:'town',width:6,points:[[-10,0],[10,2]]},{id:'east',class:'town',width:6,points:[[10,2],[80,2]]},
 {id:'bent',class:'local',width:4,points:[[-80,120],[0,120]]},{id:'away',class:'local',width:4,points:[[0,120],[0,200]]}];
const picked=selectBridgeCrossings(roads,river,{limit:4,minSeparation:40});
console.log(JSON.stringify(picked.map(c=>({road:c.road.id,length:Math.round(pathLength(c.points)),start:c.points[0],end:c.points.at(-1)}))));
""")
    # One bridge, bank to bank along the chain; a street that turns away in the water is not one.
    assert len(result) == 1
    assert result[0]["road"] in ("west", "east") and result[0]["length"] == 60
    assert sorted([result[0]["start"][0], result[0]["end"][0]]) == [-30, 30]

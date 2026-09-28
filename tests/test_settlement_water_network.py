"""Public water inside the town (F-4i water networks): fountains and wells in the
squares and at street corners, fed downhill by conduits; the ground model under them."""
from test_settlement_generator import STRICT_OVERLAP, worker

WATER = """const water=(s,extra={})=>({version:1,basis:'authored',surface:s,bearingDeg:120,riverWidthM:14,riverRegime:'unknown',lakeRegime:'unknown',pondCount:1,pondKind:'pond',springCount:0,wellCount:2,cisternCount:0,showAquifer:false,aquiferId:null,aquiferName:null,groundwaterDepthM:null,groundwaterYieldM3Day:null,renewable:null,dailyLitresPerPerson:90,notes:[],...extra});
const context=(relief,uphill)=>({version:1,design:{forest_fraction:.2,farm_fraction:.5,orientation_rad:0},evidence:{regional_relief_m:relief,uphill_angle_rad:uphill,grid_cell_km:{north_south:27.8,east_west:22}}});
const NETWORK=f=>['conduit','fountain'].includes(f.properties.kind)||['square-well','conduit-head'].includes(f.properties.role);
"""


def test_outlets_follow_the_town_s_daily_demand():
    result = worker(WATER + """
import {waterNetworkPlan} from './web/cartovox-settlement-conduits.js';
const at=(population,litres=90)=>{const r=structuredClone(recipe);r.settlement.population=population;r.waterSystem=water('none',{dailyLitresPerPerson:litres});return waterNetworkPlan(r,{village:population<=1000}).outlets;};
console.log(JSON.stringify({village:at(900),town:at(4000),thirsty:at(4000,180),city:at(30000)}));
""")
    # 4,000 people at 90 L a day is 360 m³, five spouts running a litre a second.
    assert result == {"village": 0, "town": 5, "thirsty": 9, "city": 24}


def test_a_river_town_is_watered_downhill_and_nothing_earlier_moves():
    result = worker(STRICT_OVERLAP + WATER + """
import {siteTerrain} from './web/cartovox-settlement-terrain.js';
import {HEAD_LOSS} from './web/cartovox-settlement-conduits.js';
import {segmentIntersect} from './web/cartovox-settlement-geom.js';
const town=structuredClone(recipe);town.settlement.population=4000;town.seed=21;town.waterSystem=water('river');
const out=await generate(town),features=out.semantic.features,meta=out.source.geojson.metadata;
const first=features.findIndex(NETWORK),network=features.slice(first);
const solid=features.slice(0,first).filter(f=>f.geometry.type==='Polygon'&&['house','shanty','temple','hall','citadel','market','granary','windmill','watermill','well','spring','cistern','tree'].includes(f.properties.kind));
const outlets=network.filter(f=>f.geometry.type==='Polygon');
const clashes=outlets.flatMap(f=>solid.filter(o=>overlap(ring(f),ring(o))).map(o=>o.properties.kind));
// Pipes stay out of the river except where a bridge carries the street across.
const waters=features.filter(f=>f.properties.kind==='water').map(f=>f.geometry.coordinates[0]);
const bridges=features.filter(f=>f.properties.kind==='bridge').map(f=>f.geometry.coordinates);
const onBridge=(a,b)=>bridges.some(line=>line.every(q=>gap(q,a,b)<=1.5));
const wetRuns=network.filter(f=>f.properties.kind==='conduit').flatMap(f=>{const c=f.geometry.coordinates;return c.slice(1).map((q,i)=>[c[i],q]);})
 .filter(([a,b])=>waters.some(w=>w.slice(1).some((q,j)=>(x=>x.kind==='point'&&x.t>1e-3&&x.t<1-1e-3)(segmentIntersect(a,b,w[j],q))))&&!onBridge(a,b)).length;
const fountains=network.filter(f=>f.properties.kind==='fountain');
// Each fountain falls from its source at least as much as the pipe's friction costs.
const fallsEnough=fountains.every(f=>f.properties.fall_m>=HEAD_LOSS*f.properties.pipe_m-.05);
const alone=structuredClone(recipe);alone.settlement.population=4000;alone.seed=7;
const flat=(await generate(alone)).semantic.features.filter(NETWORK);
console.log(JSON.stringify({
  appended:network.every(NETWORK),clashes,wetRuns,fallsEnough,
  lift:network.filter(f=>f.properties.role==='conduit-head').length,
  fountains:fountains.length,sources:[...new Set(fountains.map(f=>f.properties.source))].length,
  report:meta.water_network,
  flatKinds:[...new Set(flat.map(f=>f.properties.kind+':'+(f.properties.role||'')))],
  diagnostics:meta.diagnostics.filter(d=>d.startsWith('Public water'))}));
""")
    assert result["appended"] and result["clashes"] == [] and result["wetRuns"] == 0
    assert result["fallsEnough"] and result["fountains"] >= 3
    # Level ground beside a river: a water wheel lifts it into the town's mains.
    assert result["lift"] == 1 and result["sources"] == 1
    report = result["report"]
    assert report["outlets_needed"] == 5 and report["fountains"] == result["fountains"] and report["lifts"] == 1
    assert report["conduits"] > 0 and report["pipe_m"] > 0
    # A level town with no spring, cistern or river: no pipe can run, so its squares get wells.
    assert result["flatKinds"] == ["well:square-well"]


def test_springs_feed_only_what_lies_below_them():
    result = worker(WATER + """
import {siteTerrain} from './web/cartovox-settlement-terrain.js';
import {HEAD_LOSS} from './web/cartovox-settlement-conduits.js';
const town=structuredClone(recipe);town.settlement.population=4000;town.seed=9;
town.waterSystem=water('none',{springCount:3,cisternCount:0});town.worldContext=context(600,.7);
const out=await generate(town),features=out.semantic.features,byId=new Map(features.map(f=>[f.id,f]));
const terrain=siteTerrain(town,{radius:out.source.geojson.metadata.town.built_radius_m,archetype:out.source.geojson.metadata.town.archetype,waters:[]});
const centre=f=>{const c=f.geometry.coordinates[0].slice(0,-1),xs=c.map(p=>p[0]),ys=c.map(p=>p[1]);return [(Math.min(...xs)+Math.max(...xs))/2,(Math.min(...ys)+Math.max(...ys))/2];};
const fountains=features.filter(f=>f.properties.kind==='fountain');
const rows=fountains.map(f=>{const source=byId.get(f.properties.source);return {kind:source.properties.kind,drop:terrain.height(centre(source))-terrain.height(centre(f)),need:HEAD_LOSS*f.properties.pipe_m};});
// Every vertex of a pipe from a spring stays below the spring.
const pipes=features.filter(f=>f.properties.kind==='conduit'&&byId.get(f.properties.source)?.properties.kind==='spring');
const climbs=pipes.filter(f=>{const top=terrain.height(centre(byId.get(f.properties.source)));return f.geometry.coordinates.some(p=>terrain.height(p)>top+1e-6);}).length;
console.log(JSON.stringify({rows,climbs,tilt:terrain.tilt}));
""")
    assert result["tilt"] > 0.005
    assert result["rows"] and all(row["kind"] == "spring" for row in result["rows"])
    assert all(row["drop"] >= row["need"] - 1e-6 for row in result["rows"])
    assert result["climbs"] == 0


def test_the_ground_rises_uphill_onto_a_hill_and_away_from_the_river():
    result = worker(WATER + """
import {siteTerrain} from './web/cartovox-settlement-terrain.js';
const tilted=siteTerrain({worldContext:context(500,0)},{radius:300});
const hill=siteTerrain({},{radius:300,archetype:'hilltop'});
const river=[[-500,-10],[500,-10],[500,10],[-500,10]];
const valley=siteTerrain({waterSystem:water('river',{bearingDeg:90})},{radius:300,waters:[{points:river,water_kind:'river'}]});
const level=siteTerrain({},{radius:300});
console.log(JSON.stringify({
  east:tilted.height([100,0])-tilted.height([-100,0]),north:tilted.height([0,100])-tilted.height([0,-100]),
  top:hill.height([0,0]),foot:hill.height([600,0]),
  bank:valley.height([0,0]),side:valley.height([0,110]),upstream:valley.height([-200,0])-valley.height([200,0]),
  level:[level.height([0,0]),level.height([300,-200])],basis:level.basis}));
""")
    # Uphill is east (angle 0): 500 m of relief across two ~25 km cells is 1%.
    assert abs(result["east"] - 2.0) < 0.05 and abs(result["north"]) < 1e-9
    assert result["top"] == 20 and result["foot"] == 0
    # The river is the low ground and falls downstream (a bearing of 90° flows east).
    assert result["bank"] == 0 and abs(result["side"] - 3.0) < 1e-6 and result["upstream"] > 0.7
    assert result["level"] == [0, 0] and "level ground" in result["basis"][0]


def test_edits_are_counted_again():
    result = worker(WATER + """
const town=structuredClone(recipe);town.settlement.population=4000;town.seed=21;town.waterSystem=water('river');
const out=await generate(town),scene=structuredClone(out.semantic);
scene.features=scene.features.filter(f=>f.properties.kind!=='fountain');
const after=await call('edit-scene',{scene,metadata:out.source.geojson.metadata});
const {waterNetworkSummary}=await import('./web/cartovox-settlement-conduits.js');
console.log(JSON.stringify({before:out.source.geojson.metadata.water_network.fountains,after:after.source.geojson.metadata.water_network.fountains,
  summary:waterNetworkSummary(out.source.geojson.metadata.water_network)}));
""")
    assert result["before"] > 0 and result["after"] == 0
    assert "public fountain" in result["summary"] and "a litre a second" in result["summary"]

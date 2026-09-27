"""How the town grew (F-4h): a plan read back as four stages, from its market out."""
from test_settlement_generator import worker


def test_a_town_grows_out_from_its_market_and_walls_itself_last():
    result = worker("""
import {growthPhases,sceneAtPhase,townHeart} from './web/cartovox-settlement-growth.js';
import {renderScene} from './web/cartovox-settlement.js';
const town=structuredClone(recipe);town.settlement.population=4000;town.settlement.walls=true;town.settlement.shanty=true;town.seed=9;
const out=await generate(town),scene=out.semantic,g=growthPhases(scene),again=growthPhases(scene);
const heart=townHeart(scene),at=f=>{const r=f.geometry.type==='Polygon'?f.geometry.coordinates[0]:f.geometry.coordinates;return [r.reduce((s,p)=>s+p[0],0)/r.length,r.reduce((s,p)=>s+p[1],0)/r.length];};
const far=f=>{const c=at(f);return Math.hypot(c[0]-heart[0],c[1]-heart[1]);};
const buildings=scene.features.filter(f=>f.properties.roof);
const mean=p=>{const rows=buildings.filter(f=>g.phases.get(f.id)===p);return rows.reduce((s,f)=>s+far(f),0)/rows.length;};
const kind=k=>scene.features.filter(f=>f.properties.kind===k).map(f=>g.phases.get(f.id));
const early=sceneAtPhase(scene,1,g.phases);
console.log(JSON.stringify({
  every:scene.features.every(f=>[1,2,3,4].includes(g.phases.get(f.id))),
  same:[...g.phases].every(([id,p])=>again.phases.get(id)===p),
  counts:g.counts,total:g.total,buildings:buildings.length,
  means:[1,2,3,4].map(mean),
  late:scene.features.filter(f=>f.properties.ward==='slum'||f.properties.kind==='shanty').map(f=>g.phases.get(f.id)),
  perimeter:[...kind('wall'),...kind('tower'),...kind('gate')],market:kind('market'),
  mainRoads:scene.features.filter(f=>f.properties.kind==='road'&&(f.properties.class==='main'||f.properties.role==='approach')).map(f=>g.phases.get(f.id)),
  fields:kind('field'),
  whole:sceneAtPhase(scene,4,g.phases)===scene,
  early:early.features.length,earlyOk:early.features.every(f=>g.phases.get(f.id)===1),
  drawn:renderScene(early).length>1000}));
""")
    assert result["every"] and result["same"]
    counts = result["counts"]
    assert counts == sorted(counts) and counts[3] == result["total"] == result["buildings"] and 0 < counts[0] < counts[1] < counts[2] < counts[3]
    # Each stage lies farther out than the one before.
    assert result["means"] == sorted(result["means"])
    assert result["late"] and min(result["late"]) >= 3
    assert result["perimeter"] and set(result["perimeter"]) == {4}
    assert result["market"] == [1] and set(result["mainRoads"]) == {1} and set(result["fields"]) == {1}
    assert result["whole"] and result["earlyOk"] and result["drawn"]


def test_growth_follows_the_main_road_before_a_lane():
    result = worker("""
import {growthPhases} from './web/cartovox-settlement-growth.js';
const square=(x,y,s=6)=>[[x,y],[x+s,y],[x+s,y+s],[x,y+s],[x,y]];
const f=(id,kind,geometry,properties={})=>({type:'Feature',id,properties:{kind,...properties},geometry});
const scene={format:'cartovox-settlement-scene',version:1,features:[
  f('market','market',{type:'Polygon',coordinates:[square(-10,-10,20)]}),
  f('main','road',{type:'LineString',coordinates:[[0,0],[200,0],[400,0]]},{class:'main'}),
  f('lane','road',{type:'LineString',coordinates:[[0,0],[0,200],[0,400]]},{class:'local',role:'lane'}),
  f('by-main','house',{type:'Polygon',coordinates:[square(300,4)]},{roof:{}}),
  f('by-lane','house',{type:'Polygon',coordinates:[square(4,300)]},{roof:{}}),
  f('cart','cart',{type:'Polygon',coordinates:[square(4,290,2)]}),
  f('far-cart','cart',{type:'Polygon',coordinates:[square(900,900,2)]})]};
const g=growthPhases(scene);
console.log(JSON.stringify(Object.fromEntries([...g.phases])));
""")
    assert result["by-main"] < result["by-lane"]
    # A cart by a house is as old as the house; one out in the fields is the countryside's.
    assert result["cart"] == result["by-lane"] and result["far-cart"] == 1
    assert result["main"] == 1 and result["market"] == 1

"""Locked landmarks and streets are kept through a new settlement plan (F-4f)."""
from test_settlement_generator import worker


def test_a_locked_temple_and_street_survive_a_new_plan_and_the_new_town_makes_room():
    result = worker("""
import {keepLocked} from './web/cartovox-settlement-keep.js';
import {SettlementEdits,validateEditableScene} from './web/cartovox-settlement-edit.js';
import {ringsOverlap} from './web/cartovox-settlement-geom.js';
import {navigabilityReport} from './web/cartovox-settlement-navigability.js';
const town=structuredClone(recipe);town.settlement.population=4000;town.settlement.name='Kept';
const first=await generate(town),model=new SettlementEdits(first.semantic);
const temple=model.scene.features.find(f=>f.properties.kind==='temple');
const road=model.scene.features.find(f=>f.properties.kind==='road'&&f.properties.class==='main')||model.scene.features.find(f=>f.properties.kind==='road');
model.proposeMany({action:'properties-many',ids:[temple.id,road.id],properties:{locked:true}}).commit();
const again=structuredClone(town);again.seed=4242;
const second=await generate(again);
const merged=keepLocked(model.scene,second.semantic);
validateEditableScene(merged.scene);
const keptTemple=merged.scene.features.find(f=>f.id===temple.id),keptRoad=merged.scene.features.find(f=>f.id===road.id);
const COVER=new Set(['aquifer','woodland','meadow','field','water','plaza','yard','wall','road','bridge']);
const clash=merged.scene.features.filter(f=>f.id!==temple.id&&f.geometry.type==='Polygon'&&!COVER.has(f.properties.kind)
  &&ringsOverlap(f.geometry.coordinates[0],keptTemple.geometry.coordinates[0]));
const reach=navigabilityReport(merged.scene);
console.log(JSON.stringify({kept:merged.kept,gaveWay:merged.gaveWay,lanes:merged.lanes,
  sameTemple:JSON.stringify(keptTemple.geometry)===JSON.stringify(temple.geometry)&&keptTemple.properties.locked===true,
  sameRoad:JSON.stringify(keptRoad.geometry)===JSON.stringify(road.geometry),clash:clash.map(f=>f.id),
  templeCutOff:reach.unreachable.some(row=>row.id===temple.id),
  unique:new Set(merged.scene.features.map(f=>f.id)).size===merged.scene.features.length,
  differs:second.semantic.features.length!==first.semantic.features.length||second.semantic.features[5]?.id!==first.semantic.features[5]?.id}));
""")
    assert result["kept"] == 2 and result["sameTemple"] and result["sameRoad"]
    assert result["gaveWay"] > 0 and result["clash"] == []
    assert result["unique"] and not result["templeCutOff"]


def test_ground_cover_and_walls_stay_and_a_shared_id_is_renamed():
    result = worker("""
import {keepLocked} from './web/cartovox-settlement-keep.js';
const square=(x,y,s)=>[[x,y],[x+s,y],[x+s,y+s],[x,y+s],[x,y]];
const f=(id,kind,geometry,properties={})=>({type:'Feature',id,properties:{kind,...properties},geometry});
const before={features:[f('house:1','house',{type:'Polygon',coordinates:[square(0,0,10)]},{locked:true}),
                        f('house:2','house',{type:'Polygon',coordinates:[square(50,50,10)]})]};
const after={format:'cartovox-settlement-scene',version:1,features:[
  f('house:1','house',{type:'Polygon',coordinates:[square(100,0,10)]}),
  f('house:9','house',{type:'Polygon',coordinates:[square(5,5,10)]}),
  f('field:1','field',{type:'Polygon',coordinates:[square(-20,-20,60)]}),
  f('wall:1','wall',{type:'LineString',coordinates:[[-30,5],[40,5]]}),
  f('road:1','road',{type:'LineString',coordinates:[[-30,8],[40,8]]},{class:'local',width:4}),
  f('road:2','road',{type:'LineString',coordinates:[[-30,40],[40,40]]},{class:'main',width:8})]};
const merged=keepLocked(before,after,{reconnect:false});
console.log(JSON.stringify({ids:merged.scene.features.map(row=>row.id),gaveWay:merged.gaveWay,kept:merged.kept,
  none:keepLocked({features:[]},after).scene===after}));
""")
    # The house on the kept one and the street through it give way; the field and the wall stay.
    assert result["ids"] == ["house:1~new", "field:1", "wall:1", "road:2", "house:1"]
    assert result["gaveWay"] == 2 and result["kept"] == 1 and result["none"]

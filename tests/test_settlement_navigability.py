"""Can every building in an edited settlement still be reached?"""
import json

from test_settlement_generator import worker


def test_a_generated_settlement_leaves_only_landlocked_lots_unreached():
    result = worker("""
import {navigabilityReport} from './web/cartovox-settlement-navigability.js';
const rows=[];
for(const population of [250,4000,20000]){
 const town=structuredClone(recipe);town.settlement.population=population;town.settlement.name='Town '+population;
 const generated=await generate(town),scene=generated.semantic,report=navigabilityReport(scene);
 const landlocked=new Set(scene.features.filter(f=>f.properties.frontage===false).map(f=>f.id));
 rows.push({population,checked:report.checked,unreachable:report.unreachable.length,
   outside:report.unreachable.filter(row=>!landlocked.has(row.id)).map(row=>row.id),anchored:report.anchored});
}
console.log(JSON.stringify(rows));
""")
    for row in result:
        assert row["checked"] > 0 and row["anchored"] >= 1
        # Generation fronts every lot on a street; a hand edit is what cuts one off.
        assert row["outside"] == [], row


def test_a_deleted_street_cuts_off_its_houses_and_undo_restores_them():
    result = worker("""
import {navigabilityReport} from './web/cartovox-settlement-navigability.js';
import {SettlementEdits} from './web/cartovox-settlement-edit.js';
const town=structuredClone(recipe);town.settlement.population=4000;
const generated=await generate(town),model=new SettlementEdits(generated.semantic);
const before=navigabilityReport(model.scene).unreachable.length;
// Every street within 40 m of one house goes.
const house=model.scene.features.find(f=>f.properties.kind==='house'&&f.properties.frontage!==false);
const [hx,hy]=house.geometry.coordinates[0][0];
const near=model.scene.features.filter(f=>f.properties.kind==='road'&&f.geometry.coordinates.some(([x,y])=>Math.hypot(x-hx,y-hy)<60)).map(f=>f.id);
model.proposeMany({action:'delete-many',ids:near}).commit();
const cut=navigabilityReport(model.scene);
model.undo().commit();
const after=navigabilityReport(model.scene).unreachable.length;
console.log(JSON.stringify({before,cut:cut.unreachable.length,house:cut.unreachable.find(r=>r.id===house.id)||null,after,roads:near.length}));
""")
    assert result["roads"] > 0
    assert result["cut"] > result["before"] and result["house"] is not None
    assert result["house"]["reason"] in ("no-street", "cut-off")
    assert result["after"] == result["before"]


def test_a_lane_moved_away_from_the_network_is_cut_off_not_missing():
    result = worker("""
import {navigabilityReport} from './web/cartovox-settlement-navigability.js';
const scene={format:'cartovox-settlement-scene',version:1,name:'T',seed:1,population:10,bounds:{x:-500,y:-500,width:1000,height:1000},recipe:{},features:[
 {type:'Feature',id:'r1',properties:{kind:'road',class:'main',width:8},geometry:{type:'LineString',coordinates:[[-400,0],[400,0]]}},
 {type:'Feature',id:'r2',properties:{kind:'road',class:'local',width:4},geometry:{type:'LineString',coordinates:[[0,200],[100,200]]}},
 {type:'Feature',id:'h1',properties:{kind:'house'},geometry:{type:'Polygon',coordinates:[[[0,6],[10,6],[10,16],[0,16],[0,6]]]}},
 {type:'Feature',id:'h2',properties:{kind:'house'},geometry:{type:'Polygon',coordinates:[[[20,206],[30,206],[30,216],[20,216],[20,206]]]}},
 {type:'Feature',id:'h3',properties:{kind:'house'},geometry:{type:'Polygon',coordinates:[[[300,300],[310,300],[310,310],[300,310],[300,300]]]}},
 {type:'Feature',id:'m1',properties:{kind:'windmill'},geometry:{type:'Polygon',coordinates:[[[-300,300],[-290,300],[-290,310],[-300,310],[-300,300]]]}},
]};
console.log(JSON.stringify(navigabilityReport(scene)));
""")
    assert result["unreachable"] == [{"id": "h2", "kind": "house", "reason": "cut-off"},
                                     {"id": "h3", "kind": "house", "reason": "no-street"}]
    assert (result["components"], result["anchored"], result["checked"]) == (2, 1, 3)

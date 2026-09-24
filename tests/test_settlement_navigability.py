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
    assert result["unreachable"] == [{"id": "h2", "kind": "house", "reason": "cut-off", "group": "r2"},
                                     {"id": "h3", "kind": "house", "reason": "no-street"}]
    assert (result["components"], result["anchored"], result["checked"]) == (2, 1, 3)


def test_reconnecting_joins_what_was_cut_off_without_crossing_a_building():
    result = worker("""
import {navigabilityReport,reconnectLanes} from './web/cartovox-settlement-navigability.js';
const road=(id,coordinates,extra={})=>({type:'Feature',id,properties:{kind:'road',class:'local',width:4,...extra},geometry:{type:'LineString',coordinates}});
const box=(id,x,y,s=10,kind='house')=>({type:'Feature',id,properties:{kind},geometry:{type:'Polygon',coordinates:[[[x,y],[x+s,y],[x+s,y+s],[x,y+s],[x,y]]]}});
const scene={format:'cartovox-settlement-scene',version:1,name:'T',seed:1,population:10,bounds:{x:-500,y:-500,width:1000,height:1000},recipe:{},features:[
 road('main',[[-400,0],[400,0]],{class:'main',width:8}),
 road('lane',[[0,100],[120,100]]),box('h1',30,106),
 // A mill sits squarely between the lane's west end and the main road.
 box('mill',-8,40,20,'windmill'),
 box('lonely',300,200),
]};
const before=navigabilityReport(scene);
const repair=reconnectLanes(scene);
const after=navigabilityReport({...scene,features:[...scene.features,...repair.features]});
console.log(JSON.stringify({before:before.unreachable.map(r=>r.id),links:repair.features.map(f=>f.geometry.coordinates),
  unjoined:repair.unjoined,after:after.unreachable.map(r=>r.id),kinds:repair.features.map(f=>f.properties.kind+'/'+f.properties.role)}));
""")
    assert result["before"] == ["h1", "lonely"]
    assert result["after"] == [] and result["unjoined"] == []
    assert result["kinds"] == ["road/lane", "road/lane"]
    # The lane's link does not run straight down through the mill.
    lane_link = result["links"][0]
    for (x0, y0), (x1, y1) in [lane_link]:
        for t in [i / 20 for i in range(21)]:
            x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            assert not (-8 < x < 12 and 40 < y < 60), (x, y)


def test_a_deleted_quarter_is_reconnected_in_a_real_town():
    result = worker("""
import {navigabilityReport,reconnectLanes} from './web/cartovox-settlement-navigability.js';
import {SettlementEdits} from './web/cartovox-settlement-edit.js';
const town=structuredClone(recipe);town.settlement.population=4000;
const model=new SettlementEdits((await generate(town)).semantic);
const house=model.scene.features.find(f=>f.properties.kind==='house'&&f.properties.frontage!==false);
const [hx,hy]=house.geometry.coordinates[0][0];
const near=model.scene.features.filter(f=>f.properties.kind==='road'&&f.geometry.coordinates.some(([x,y])=>Math.hypot(x-hx,y-hy)<60)).map(f=>f.id);
model.proposeMany({action:'delete-many',ids:near}).commit();
const cut=navigabilityReport(model.scene).unreachable.length;
const repair=reconnectLanes(model.scene);
model.propose({action:'add-many',features:repair.features}).commit();
const left=navigabilityReport(model.scene).unreachable.length;
model.undo().commit();
console.log(JSON.stringify({cut,links:repair.features.length,left,unjoined:repair.unjoined.length,
  back:navigabilityReport(model.scene).unreachable.length}));
""")
    assert result["cut"] > 0 and result["links"] > 0
    assert result["left"] < result["cut"]
    assert result["back"] == result["cut"]

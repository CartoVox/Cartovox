"""Re-routing streets after hand edits (F-4b): round a building an edit put in the
way, stopped at it where there is no short way round, a deleted street brought back
round what was built over it, and a broken street carried on to the town."""
from test_settlement_generator import worker

SCENE = """
import {rerouteStreets,blockedStreets,blockedPairs,builtOverStreets} from './web/cartovox-settlement-reroute.js';
import {navigabilityReport} from './web/cartovox-settlement-navigability.js';
import {SettlementEdits} from './web/cartovox-settlement-edit.js';
import {segmentIntersect} from './web/cartovox-settlement-geom.js';
const road=(id,coordinates,extra={})=>({type:'Feature',id,properties:{kind:'road',class:'local',width:4,...extra},geometry:{type:'LineString',coordinates}});
const box=(id,x,y,w,h=w,kind='house')=>({type:'Feature',id,properties:{kind},geometry:{type:'Polygon',coordinates:[[[x,y],[x+w,y],[x+w,y+h],[x,y+h],[x,y]]]}});
const scene=features=>({format:'cartovox-settlement-scene',version:1,name:'T',seed:1,population:10,bounds:{x:-500,y:-500,width:1000,height:1000},recipe:{version:1,engine:'auto',seed:1,settlement:{name:'T',population:10}},features});
const ring=f=>f.geometry.coordinates[0].slice(0,-1);
const inside=([x,y],r)=>{let s=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])s=!s;}return s;};
const through=(line,poly)=>line.slice(1).some((q,i)=>inside([(line[i][0]+q[0])/2,(line[i][1]+q[1])/2],poly)||poly.some((p,k)=>{const s=segmentIntersect(line[i],q,p,poly[(k+1)%poly.length]);return s.kind==='point'&&s.t>1e-6&&s.t<1-1e-6&&s.u>1e-6&&s.u<1-1e-6;}));
"""


def test_a_street_steps_round_a_building_set_across_it_as_one_undo_step():
    result = worker(SCENE + """
const hall=box('hall',-6,-5,12,10,'hall');
const base=scene([road('main',[[-200,-60],[200,-60]],{class:'main',width:8}),road('street',[[-100,-60],[-100,0],[100,0],[100,-60]]),box('h1',-40,8,10),hall]);
const found=blockedStreets(base),{changes,adds,unresolved}=rerouteStreets(base);
const model=new SettlementEdits(base);model.propose({action:'reroute',changes,adds}).commit();
const moved=model.scene.features.find(f=>f.id==='street').geometry.coordinates;
const after=blockedStreets(model.scene).length;
model.undo().commit();
console.log(JSON.stringify({found,changes:changes.map(c=>c.reason),adds:adds.length,unresolved,
  clear:!through(moved,ring(hall))&&!through(moved,ring(base.features[2])),ends:[moved[0],moved.at(-1)],after,
  length:moved.slice(1).reduce((s,q,i)=>s+Math.hypot(q[0]-moved[i][0],q[1]-moved[i][1]),0),
  undone:JSON.stringify(model.scene.features.find(f=>f.id==='street').geometry.coordinates)}));
""")
    assert result["found"] == [{"id": "street", "obstacles": ["hall"]}]
    assert result["changes"] == ["blocked"] and result["adds"] == 0 and result["unresolved"] == []
    assert result["clear"] and result["after"] == 0
    # The street still starts and ends where it did, and the way round is short.
    assert result["ends"] == [[-100, -60], [100, -60]] and result["length"] < 360 + 40
    assert result["undone"] == "[[-100,-60],[-100,0],[100,0],[100,-60]]"


def test_with_no_short_way_round_the_street_stops_at_the_building():
    result = worker(SCENE + """
// A terrace on both sides: nothing gets past the hall but the street along the block.
const terrace=[];for(let x=-60;x<60;x+=10){terrace.push(box('n'+x,x,-12,9,8),box('s'+x,x,4,9,8));}
const hall=box('hall',-5,-5,10,10,'hall');
const base=scene([road('main',[[-200,-80],[200,-80]],{class:'main',width:8}),road('west',[[-80,-80],[-80,0]]),road('east',[[80,-80],[80,0]]),road('street',[[-80,0],[80,0]]),...terrace,hall]);
const {changes,adds}=rerouteStreets(base);
const model=new SettlementEdits(base);model.propose({action:'reroute',changes,adds}).commit();
const pieces=model.scene.features.filter(f=>f.id.startsWith('street')).map(f=>[f.id,f.geometry.coordinates[0],f.geometry.coordinates.at(-1)]);
console.log(JSON.stringify({reasons:changes.map(c=>c.reason),pieces,blocked:blockedStreets(model.scene).length,
  cut:navigabilityReport(model.scene).unreachable.filter(r=>r.reason==='cut-off').length}));
""")
    assert result["reasons"] == ["stopped"]
    (first, a0, a1), (second, b0, b1) = result["pieces"]
    assert first == "street" and second == "street~2"
    # Each piece keeps its far end at the side street, and stops short of the hall.
    assert a0 == [-80, 0] and a1[0] < -5 and b1 == [80, 0] and b0[0] > 5
    assert result["blocked"] == 0 and result["cut"] == 0


def test_a_deleted_street_built_over_comes_back_round_the_building():
    result = worker(SCENE + """
const base=scene([road('main',[[-200,-60],[200,-60]],{class:'main',width:8}),road('street',[[-100,-60],[-100,40]]),road('cross',[[-100,40],[100,40]])]);
const model=new SettlementEdits(base),loaded=model.scene.features.filter(f=>f.properties.kind==='road');
model.propose({action:'delete',id:'street'}).commit();
model.propose({action:'add',feature:box('well',-103,-12,6,6,'well')}).commit();
const deleted=loaded.filter(f=>!model.scene.features.some(g=>g.id===f.id));
const over=builtOverStreets(model.scene,deleted).map(f=>f.id);
const {changes,adds}=rerouteStreets(model.scene,{deleted});
model.propose({action:'reroute',changes,adds}).commit();
const back=model.scene.features.find(f=>f.id==='street');
console.log(JSON.stringify({over,changes:changes.length,back:!!back,clear:back&&!through(back.geometry.coordinates,[[-103,-12],[-97,-12],[-97,-6],[-103,-6]]),
  ends:back&&[back.geometry.coordinates[0],back.geometry.coordinates.at(-1)],freeform:back?.properties.freeform}));
model.undo().commit();
""")
    assert result["over"] == ["street"] and result["changes"] == 0 and result["back"] and result["clear"]
    assert result["ends"] == [[-100, -60], [-100, 40]] and result["freeform"] is True


def test_a_broken_street_is_carried_on_round_the_block_not_across_it():
    result = worker(SCENE + """
// The lane's link to the main road was deleted, and a mill stands on its line.
const mill=box('mill',-10,-45,20,20,'windmill');
const base=scene([road('main',[[-200,-60],[200,-60]],{class:'main',width:8}),road('lane',[[0,-10],[0,80]]),box('h1',4,20,10),box('h2',4,50,10),mill]);
const before=navigabilityReport(base);
const {changes,adds}=rerouteStreets(base);
const model=new SettlementEdits(base);model.propose({action:'reroute',changes,adds}).commit();
const lane=model.scene.features.find(f=>f.id==='lane').geometry.coordinates;
const after=navigabilityReport(model.scene);
console.log(JSON.stringify({cut:before.unreachable.map(r=>r.reason),reasons:changes.map(c=>c.reason),
  start:lane[0],end:lane.at(-1),clear:!through(lane,ring(mill)),after:after.unreachable.length}));
""")
    assert result["cut"] == ["cut-off", "cut-off"] and result["reasons"] == ["rejoined"]
    # The lane now begins on the main road, having gone round the mill.
    assert abs(result["start"][1] - (-60)) < 1.6 and result["end"] == [0, 80]
    assert result["clear"] and result["after"] == 0


def test_a_generated_town_offers_nothing_until_an_edit_gets_in_the_way():
    result = worker(SCENE + """
const town=structuredClone(recipe);town.settlement.population=4000;
const generated=(await generate(town)).semantic,except=blockedPairs(generated);
const model=new SettlementEdits(generated);
const quiet=rerouteStreets(model.scene,{except});
// A hall dropped across a town street.
const street=model.scene.features.find(f=>f.properties.kind==='road'&&f.properties.class==='local'&&f.properties.role!=='lane'&&Math.hypot(...f.geometry.coordinates[0])<150);
const [a,b]=[street.geometry.coordinates[0],street.geometry.coordinates.at(-1)],m=[(a[0]+b[0])/2,(a[1]+b[1])/2];
model.propose({action:'add',feature:box('author:hall',m[0]-4,m[1]-4,8,8,'hall')}).commit();
const t=performance.now(),fix=rerouteStreets(model.scene,{except}),ms=performance.now()-t;
model.propose({action:'reroute',changes:fix.changes,adds:fix.adds}).commit();
console.log(JSON.stringify({generatorOwn:except.size,quiet:quiet.changes.length+quiet.adds.length,fixed:fix.changes.length,left:blockedStreets(model.scene,{except}).length,ms}));
""")
    # The generator's own few (lanes under wall towers) are not the author's to fix.
    assert result["quiet"] == 0 and result["fixed"] >= 1 and result["left"] == 0
    assert result["ms"] < 1500

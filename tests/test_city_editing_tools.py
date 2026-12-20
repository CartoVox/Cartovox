"""City catch-up batch 2: painted lakes of any liquid, drawn rivers with their bridges,
the measure, copy and paste of places, and the layouts of great houses and temples."""
from city_node import run


def test_a_lake_keeps_its_liquid_depth_and_shore_and_old_lakes_read_as_before():
    result = run("""
const edit=await import('./web/cartovox-city-terrain-edit.js');
const ring=[[0,0],[200,0],[200,150],[0,150]];
const lake=edit.cleanTerrainEdit({id:'t1',op:'water',kind:'lake',polygon:ring,liquid:'lava',depth_m:12,spread:.4,sand:true,docks:false});
const plain=edit.cleanTerrainEdit({id:'t2',op:'water',kind:'lake',polygon:ring});
const bad=[{liquid:'tea'},{depth_m:-1},{spread:2}].map(x=>{try{edit.cleanTerrainEdit({id:'t3',op:'water',kind:'lake',polygon:ring,...x});return 'kept';}catch(e){return 'refused';}});
const body=terrain.cleanWaterBody?terrain.cleanWaterBody({id:'t1',kind:'lake',polygon:ring,liquid:'lava',spread:.4,sand:true,docks:true}):null;
out([lake.liquid,lake.depth_m,lake.spread,lake.sand,'liquid' in plain,'depth_m' in plain,bad,
 body&&[body.liquid,body.spread,body.sand,body.docks]]);
""")
    assert result[:6] == ['lava', 12, 0.4, True, False, False]
    assert result[6] == ['refused', 'refused', 'refused']
    assert result[7] in (None, ['lava', 0.4, True, True])


def test_a_lake_bed_is_deepest_in_the_middle_and_shallow_at_the_shore():
    result = run("""
const {lakeBed}=await import('./web/cartovox-city-terrain-edit.js');
const cols=40,rows=30,inside=new Uint8Array(cols*rows);
for(let r=2;r<rows-2;r++)for(let c=2;c<cols-2;c++)inside[r*cols+c]=1;
const wide=lakeBed(inside,{cols,rows,cellM:5},12,0);
const steep=lakeBed(inside,{cols,rows,cellM:5},12,1);
const at=(bed,c,r)=>bed[r*cols+c];
out([at(wide,20,15),at(wide,2,15)<at(wide,20,15),at(steep,5,15)>=at(wide,5,15),at(wide,0,0)]);
""")
    centre, shore_shallower, steep_deeper, outside = result
    assert abs(centre - 12) < 0.5
    assert shore_shallower and steep_deeper and outside == 0


def test_docks_reach_out_from_the_shore_nearest_the_town():
    result = run("""
const {lakeDocks}=await import('./web/cartovox-city-art-ground.js');
const ring=[[0,0],[200,0],[200,150],[0,150]];
const docks=lakeDocks(ring,[100,-400]);
const heads=docks.flatMap(r=>r).map(p=>p[1]);
out([docks.length>0,docks.length<=16,Math.min(...heads)>=-2.5,Math.max(...heads)<75]);
""")
    assert result == [True, True, True, True]


def test_drawn_rivers_bridge_the_streets_they_cross_and_districts_keep_off_them():
    result = run("""
const {riverCrossings}=await import('./web/cartovox-city-art-works.js');
const {indexChunk}=await import('./web/cartovox-city-index.js');
const town=await city.generateCity(inputFor(3000));
const raw=id=>town.chunks instanceof Map?town.chunks.get(id):town.chunks[id];
const chunks=new Map(town.header.plan.districts.map(d=>[d.id,indexChunk(doc.decodeChunk(raw(d.id)))]));
const river={id:'r1',kind:'river',source:'authored',width_m:20,centreline:[[0,-2000],[0,2000]]};
const bridges=riverCrossings({header:town.header,chunks,field:{water:[river]}});
const rings=commands.waterRings([river,{polygon:[[0,0],[1,0],[1,1]]}]);
out([bridges.length>0,bridges.every(b=>Math.abs(b.a[0])>=10&&Math.abs(b.b[0])>=10&&Math.sign(b.a[0])!==Math.sign(b.b[0])),
 rings.length,rings[0].length,Math.min(...rings[0].map(p=>p[0])),Math.max(...rings[0].map(p=>p[0]))]);
""")
    assert result == [True, True, 2, 4, -10, 10]


def test_measure_goes_along_a_street_and_the_short_way_round_a_wall():
    result = run("""
const m=await import('./web/city-tools-measure.js');
const square=[[0,0],[100,0],[100,100],[0,100]];
const on=(points,closed,station,point)=>({point,line:{key:'w',points,closed,station}});
const round=m.legBetween(on(square,true,10,[10,0]),on(square,true,390,[0,10]));
const road=[[0,0],[100,0],[100,100]];
const along=m.legBetween(on(road,false,50,[50,0]),on(road,false,150,[100,50]));
const straight=m.legBetween({point:[0,0]},{point:[30,40]});
const units={convert:(k,v)=>k==='length-m'?v*3.28084:v*0.621371,unit:k=>k==='length-m'?'ft':'mi',current:()=>'imperial'};
out([round.length,along.length,along.path.length,straight.length,m.lengthText(100),m.distanceText(2500),m.distanceText(1000,units)]);
""")
    assert result[:4] == [20, 100, 3, 50]
    assert result[4] == '100 m' and result[5] == '2.50 km' and result[6] == '0.62 mi'


def test_frame_handles_resize_stretch_and_turn_a_lake():
    result = run("""
const {transformRing,ringBox}=await import('./web/city-tools-overlay.js');
const ring=[[0,0],[100,0],[100,50],[0,50]];
out([ringBox(transformRing(ring,'se',[200,100])),ringBox(transformRing(ring,'e',[150,10])),
 ringBox(transformRing(ring,'rotate',[150,25])).map(Math.round)]);
""")
    assert result[0] == [0, 0, 200, 100]
    assert result[1] == [0, 0, 150, 50]
    assert result[2] == [25, -25, 75, 75]


def test_great_houses_and_temples_have_six_layouts_of_separate_buildings():
    result = run("""
const c=await import('./web/cartovox-city-compounds.js');
const plots=await import('./web/cartovox-city-plots.js');
const area=r=>Math.abs(r.reduce((s,p,i)=>{const q=r[(i+1)%r.length];return s+p[0]*q[1]-q[0]*p[1];},0)/2);
const rows=[];
for(const kind of ['mansion','temple']){
 const ids=c.layoutsFor(kind).map(l=>l.id),shapes=new Set();
 for(const layout of ids){
  const parts=c.compoundParts({kind,point:[10,20],angle:30,layout},36);
  shapes.add(JSON.stringify(parts.map(p=>Math.round(area(p.ring)))));
  rows.push(parts.every(p=>p.ring.length>=3&&area(p.ring)>4));
 }
 rows.push(ids.length,shapes.size,c.layoutIcon(kind,ids[1]).length>0);
}
// No layout chosen: the one footprint every older city stands on.
const old=c.compoundParts({kind:'mansion',point:[0,0]},36);
out([rows,old.length,JSON.stringify(old[0].ring)===JSON.stringify(plots.stampFootprint('ell',[0,0],36,0)),
 c.validLayout('church','cloister'),c.validLayout('mansion','cloister'),c.layoutsFor('inn').length]);
""")
    rows, old_count, old_same, church_ok, mansion_bad, inn = result
    assert all(r is True for r in rows if isinstance(r, bool))
    counts = [r for r in rows if isinstance(r, int) and not isinstance(r, bool)]
    assert counts == [6, 6, 6, 6]
    assert old_count == 1 and old_same and church_ok and not mansion_bad and inn == 0


def test_a_layout_stamps_every_part_and_old_cities_keep_one_building():
    result = run("""
const editor=await import('./web/city-editor.js');
const town=await city.generateCity(inputFor(3000));
const start={...town,names:editor.namesTable(null)};
const place=async (doc,cmd)=>(await editor.applyCommand(doc,cmd)).doc;
let d=await place(start,{type:'intent.add',collection:'landmarks',item:{id:'m1',kind:'mansion',point:[-120,40]}});
const one=d.header.plan.placements.m1;
d=await place(d,{type:'intent.set',collection:'landmarks',id:'m1',changes:{layout:'courtyard'}});
const four=d.header.plan.placements.m1;
out([typeof one,Array.isArray(four)&&four.length]);
""")
    assert result[0] == 'string' and result[1] >= 3


def test_the_new_tools_have_their_keys():
    result = run("""
const {TOOL_KEYS}=await import('./web/city-editor.js');
out([TOOL_KEYS.k,TOOL_KEYS.r,TOOL_KEYS.m]);
""")
    assert result == ['lake', 'river', 'measure']

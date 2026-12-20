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


# ---- 1.3.1 city limits: drawn water and the town already there -------------------------

SHORE_PRELUDE = """
const editor=await import('./web/city-editor.js');
const shore=await import('./web/cartovox-city-shore.js');
const {roundLake}=await import('./web/city-tools-water.js');
const {streetClearance}=await import('./web/cartovox-settlement-locked-streets.js');
const town=await city.generateCity(inputFor(3000));
let d={...town,names:editor.namesTable(null)};
const apply=async cmd=>{const r=await editor.applyCommand(d,cmd);d=r.doc;return r;};
const chunks=()=>[...d.chunks].map(([k,raw])=>[k,doc.decodeChunk(raw)]);
const ward=d.header.plan.districts.find(x=>x.type!=='network'),bb=ward.bbox;
const segDist=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],l=dx*dx+dy*dy,t=l?Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/l)):0;return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const ringDist=(p,r)=>Math.min(...r.map((a,i)=>segDist(p,a,r[(i+1)%r.length])));
// Street pieces (not bridges) whose line runs more than a metre into any drawn lake.
const wetStreets=()=>{
 const lakes=shore.drawnStanding(d.terrainFiles.water.bodies),wet=shore.waterTest(lakes.map(l=>l.polygon)),out=[];
 for(const [k,c] of chunks()){const roles=c.enums['streets.role'];
  for(let i=0;i<c.streets.count;i++){if(roles[c.streets.role[i]]==='bridge')continue;const l=doc.ringOf(c,'streets',i);
   for(let j=1;j<l.length;j++)for(let t=.05;t<1;t+=.1){const p=[l[j-1][0]+(l[j][0]-l[j-1][0])*t,l[j-1][1]+(l[j][1]-l[j-1][1])*t],w=wet(p);
    if(w>=0&&ringDist(p,lakes[w].polygon)>1){out.push([k,roles[c.streets.role[i]]]);j=l.length;break;}}}}
 return out;
};
const streetOf=role=>{let best=null;for(const [k,c] of chunks()){const roles=c.enums['streets.role'];for(let i=0;i<c.streets.count;i++){if(roles[c.streets.role[i]]!==role)continue;const l=doc.ringOf(c,'streets',i);let len=0;for(let j=1;j<l.length;j++)len+=Math.hypot(l[j][0]-l[j-1][0],l[j][1]-l[j-1][1]);if(!best||len>best.len)best={l,len,k};}}return best;};
"""


def test_streets_and_country_roads_bridge_go_round_or_stop_at_a_drawn_lake():
    result = run(SHORE_PRELUDE + """
const before=wetStreets().length;
// A narrow lake across the longest street: bridged.
const main=streetOf('main')||streetOf('street');
const k=Math.floor(main.l.length/2),a=main.l[k-1],b=main.l[k],m=[(a[0]+b[0])/2,(a[1]+b[1])/2];
const L=Math.hypot(b[0]-a[0],b[1]-a[1]),u=[(b[0]-a[0])/L,(b[1]-a[1])/L],n=[-u[1],u[0]];
const strip=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([s,t])=>[Math.round((m[0]+u[0]*s*9+n[0]*t*120)*10)/10,Math.round((m[1]+u[1]*s*9+n[1]*t*120)*10)/10]);
const crossedBefore=main.l.some((p,i)=>i&&shore.waterTest([strip])([(p[0]+main.l[i-1][0])/2,(p[1]+main.l[i-1][1])/2])>=0)||shore.waterTest([strip])(m)>=0;
await apply({type:'intent.add',collection:'terrainEdits',item:{id:'t1',op:'water',kind:'lake',polygon:strip,depth_m:4,spread:.5}});
// A round lake over a country road out in the fields: led round it.
const road=streetOf('approach'),q=road.l[Math.floor(road.l.length*.6)];
await apply({type:'intent.add',collection:'terrainEdits',item:{id:'t2',op:'water',kind:'lake',polygon:roundLake(q,60,0),depth_m:6,spread:.5}});
let bridges=0,round=0;
const lake2=d.terrainFiles.water.bodies.find(x=>x.id==='t2').polygon;
for(const [,c] of chunks()){const roles=c.enums['streets.role'];for(let i=0;i<c.streets.count;i++){const l=doc.ringOf(c,'streets',i),role=roles[c.streets.role[i]];
 if(role==='bridge'&&shore.waterTest([strip])([(l[0][0]+l.at(-1)[0])/2,(l[0][1]+l.at(-1)[1])/2])>=0)bridges++;
 if(role==='approach'&&l.filter(p=>{const g=ringDist(p,lake2);return g>2&&g<16;}).length>=4)round++;}}
const works=await import('./web/cartovox-city-art-works.js'),ix=await import('./web/cartovox-city-index.js');
const views=new Map(chunks().map(([k,c])=>[k,ix.indexChunk(c)]));
const decks=works.lakeCrossings({header:d.header,chunks:views,field:{water:d.terrainFiles.water.bodies}}).length;
out([crossedBefore,before,wetStreets(),bridges,round,decks]);
""")
    crossed, before, wet, bridges, round_, decks = result
    assert crossed and before == 0
    assert wet == [], wet
    assert bridges >= 1 and decks == bridges
    assert round_ >= 1


def test_a_lake_with_docks_gets_a_quay_warehouses_and_docks_blocks_and_takes_them_when_moved():
    result = run(SHORE_PRELUDE + """
const works=await import('./web/cartovox-city-art-works.js');
const lake=roundLake([bb[2],(bb[1]+bb[3])/2],90,0);
await apply({type:'intent.add',collection:'terrainEdits',item:{id:'t1',op:'water',kind:'lake',polygon:lake,depth_m:6,spread:.5,docks:true}});
const look=()=>{
 const e=(d.header.plan.lakeDocks||[])[0];
 if(!e)return null;
 const c=doc.decodeChunk(d.chunks.get(e.district)),roles=c.enums['streets.role'],kinds=c.enums['buildings.kind'],wards=c.enums['blocks.ward'],use=c.extra.find(x=>x[0]==='buildings.use');
 const quay=c.streets.serial.indexOf(e.streets[0]),stores=e.buildings.map(s=>c.buildings.serial.indexOf(s));
 const blocks=[...c.blocks.ward].map(w=>wards[w]).filter(w=>w==='docks'||w==='warehouse').length;
 return {serial:e.streets[0],role:quay>=0?roles[c.streets.role[quay]]:null,stores:stores.filter(i=>i>=0&&kinds[c.buildings.kind[i]]==='warehouse').length,
  uses:stores.map(i=>use?c.enums['buildings.use'][use[2][i]]:'warehouse'),blocks,jetties:works.chunkHarbour(c,d.terrain,{}).jetties.length};
};
const first=look();
// Moved 40 m: the docks follow it.
await apply({type:'intent.set',collection:'terrainEdits',id:'t1',changes:{polygon:lake.map(p=>[p[0]+40,p[1]])}});
const moved=look(),oldGone=!chunks().some(([,c])=>{const i=c.streets.serial.indexOf(first.serial);return i>=0&&c.enums['streets.role'][c.streets.role[i]]==='quay';});
// Docks unticked: no quay, no warehouses.
await apply({type:'intent.set',collection:'terrainEdits',id:'t1',changes:{},unset:['docks']});
const none=[look(),chunks().reduce((n,[,c])=>n+[...c.streets.role].filter(r=>c.enums['streets.role'][r]==='quay').length,0)];
// A lava lake is never given docks; a painted coast is.
await apply({type:'intent.add',collection:'terrainEdits',item:{id:'t2',op:'water',kind:'lake',polygon:roundLake([bb[0],(bb[1]+bb[3])/2],80,1),liquid:'lava',docks:true}});
const lava=(d.header.plan.lakeDocks||[]).length;
await apply({type:'intent.add',collection:'terrainEdits',item:{id:'t3',op:'water',kind:'sea',polygon:[[bb[0]-50,bb[3]-30],[bb[2]+50,bb[3]-30],[bb[2]+50,bb[3]+600],[bb[0]-50,bb[3]+600]]}});
const sea=(d.header.plan.lakeDocks||[]).map(e=>e.id);
out([first,moved,oldGone,none,lava,sea]);
""")
    first, moved, old_gone, none, lava, sea = result
    for docks in (first, moved):
        assert docks['role'] == 'quay'
        assert 1 <= docks['stores'] <= 5 and set(docks['uses']) == {'warehouse'}
        assert docks['blocks'] >= 1 and docks['jetties'] >= 1
    assert moved['serial'] != first['serial'] and old_gone
    assert none == [None, 0]
    assert lava == 0
    assert sea == ['t3']


def test_a_layout_is_fitted_off_the_streets_round_it():
    result = run(SHORE_PRELUDE + """
const comp=await import('./web/cartovox-city-compounds.js');
// One street straight through where a courtyard house would stand.
const street={properties:{width:8},geometry:{coordinates:[[0,-200],[0,200]]}};
const clear=ring=>streetClearance(ring,street)>=.5;
const fit=comp.fitCompound({kind:'mansion',layout:'courtyard',point:[14,0],angle:0},36,clear,{angle:Math.PI/2,away:[1,0]});
const fitted=[fit.parts.length,fit.parts.every(p=>clear(p.ring)),fit.scale<1||fit.shift[0]>0];
// In the town: a point a few metres off a street, and one in the middle of its widest block.
let cramped=null,roomy=null,big=0;
for(const [,c] of chunks()){
 for(let i=0;i<c.streets.count&&!cramped;i++){const l=doc.ringOf(c,'streets',i);if(c.streets.width[i]>=5&&Math.hypot(l[1][0]-l[0][0],l[1][1]-l[0][1])>40){const a=l[0],b=l[1],L=Math.hypot(b[0]-a[0],b[1]-a[1]);cramped=[(a[0]+b[0])/2-(b[1]-a[1])/L*10,(a[1]+b[1])/2+(b[0]-a[0])/L*10];}}
 for(let i=0;i<c.blocks.count;i++){const r=doc.ringOf(c,'blocks',i),A=Math.abs(r.reduce((s,p,j)=>{const q=r[(j+1)%r.length];return s+p[0]*q[1]-q[0]*p[1];},0)/2);if(A>big){big=A;roomy=[r.reduce((s,p)=>s+p[0],0)/r.length,r.reduce((s,p)=>s+p[1],0)/r.length];}}
}
const onStreets=async(point,layout)=>{
 await apply({type:'intent.add',collection:'landmarks',item:{id:'m1',kind:'mansion',point,layout}});
 const ids=[d.header.plan.placements.m1].flat(),rings=ids.map(id=>{const ref=doc.parseFeatureId(id),c=doc.decodeChunk(d.chunks.get(ref.district));return doc.ringOf(c,'buildings',c.buildings.serial.indexOf(ref.serial));});
 let hits=0;
 for(const [,c] of chunks())for(let i=0;i<c.streets.count;i++){const l=doc.ringOf(c,'streets',i);for(const r of rings)if(streetClearance(r,{properties:{width:c.streets.width[i]},geometry:{coordinates:l}})<0)hits++;}
 await apply({type:'intent.remove',collection:'landmarks',id:'m1'});
 return [ids.length,hits];
};
out([fitted,await onStreets(cramped,'courtyard'),await onStreets(cramped,'pavilions'),await onStreets(roomy,'courtyard')]);
""")
    fitted, cramped_court, cramped_pav, roomy = result
    assert fitted == [4, True, True]
    assert cramped_court[0] >= 1 and cramped_court[1] == 0
    assert cramped_pav[0] >= 1 and cramped_pav[1] == 0
    assert roomy == [4, 0]


def test_undo_takes_a_lake_resize_and_turn_back_exactly_and_a_drawn_river_cuts_the_ground():
    result = run(SHORE_PRELUDE + """
const o=await import('./web/city-tools-overlay.js');
const key=x=>JSON.stringify(x.header)+[...x.chunks].map(([k,v])=>k+Array.from(v).join(',')).join('|')+JSON.stringify(x.terrainFiles.water)+Array.from(x.terrainFiles.height).join(',');
await apply({type:'intent.add',collection:'terrainEdits',item:{id:'t1',op:'water',kind:'lake',polygon:roundLake([bb[2],bb[1]],80,0),depth_m:6,spread:.5,docks:true}});
const start=key(d),ring=d.header.intent.terrainEdits[0].polygon,box=o.ringBox(ring);
const steps=[];
for(const polygon of [o.transformRing(ring,'se',[box[2]+40,box[3]+30]),o.transformRing(ring,'rotate',[box[2]+60,(box[1]+box[3])/2])]){
 const before=key(d),r=await apply({type:'intent.set',collection:'terrainEdits',id:'t1',changes:{polygon}}),after=key(d);
 const undone=(await editor.applyCommand(d,r.inverse)).doc;
 steps.push([before!==after,key(undone)===before]);
 d=undone;
}
// A river drawn across the town: its bed lies below its banks, and its water is the
// field's, which the tilted view reads.
const c=[(bb[0]+bb[2])/2,(bb[1]+bb[3])/2];
await apply({type:'intent.add',collection:'terrainEdits',item:{id:'t2',op:'river',line:[[c[0]-30,c[1]-500],[c[0],c[1]],[c[0]-20,c[1]+500]],width_m:24}});
const river=d.terrain.water.find(b=>b.id==='t2');
out([steps,key(d)!==start,river.source,river.centreline.length>=2,d.terrain.heightAt(c)<d.terrain.heightAt([c[0]+90,c[1]])-1,d.terrain.isWet(c)]);
""")
    steps, changed, source, line, carved, wet = result
    assert steps == [[True, True], [True, True]]
    assert changed and source == 'authored' and line and carved and wet

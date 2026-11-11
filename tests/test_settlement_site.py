"""A settlement fitted to its site (Delta V4): the river, lake or sea is laid down before
the streets, at the town's own scale; the town crosses it only at bridges that land on a
street on both banks; walls close on themselves or end at the water; ponds, fields and
labels keep their places; and the town is built up round its blocks.

Every defect these pin was in a tester's world-derived towns: rivers a fifth of the
sheet wide, a bridge from the open fields into the water, a wall on each bank with no
bridge between, ponds drawn inside the river, farmland over everything, labels a few
pixels high, and a walled core of scattered slivers."""
import json
import math

from test_settlement_generator import worker

RECIPES = """
const river=(extra={})=>({version:1,basis:'world-evidence',surface:'river',bearingDeg:35,riverWidthM:250,riverRegime:'perennial',riverForm:'meandering',floodplainWidthM:null,lakeRegime:'none',pondCount:0,pondKind:'pond',springCount:0,wellCount:2,cisternCount:0,showAquifer:false,aquiferId:null,aquiferName:null,groundwaterDepthM:null,groundwaterYieldM3Day:null,renewable:null,dailyLitresPerPerson:90,notes:[],...extra});
const roads=[{bearing_deg:20,kind:'main'},{bearing_deg:200,kind:'main'},{bearing_deg:110,kind:'main'}];
const place=(name,population,seed,settlement={},rest={})=>({version:1,engine:'auto',seed,settlement:{name,population,port:false,citadel:false,walls:population>=3000,plaza:true,temple:true,shanty:false,capital:false,biome:'temperate',roadBearings:roads,...settlement},waterSystem:river(),...rest});
const RIVER_TOWNS=[
 place('Ford hamlet',120,5,{},{layout:'linear'}),
 place('Mill village',800,11),
 place('Bridge town',800,23,{},{layout:'crossroads'}),
 place('Market town',3000,7,{walls:true}),
 place('Shire town',3000,31,{walls:true},{layout:'organic'}),
 place('River city',12000,13,{walls:true,citadel:true,capital:true}),
];
const inside=(p,poly)=>{let yes=false;for(let i=0,j=poly.length-1;i<poly.length;j=i++){const a=poly[i],b=poly[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])yes=!yes;}return yes;};
const gap=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const cross=(o,a,b)=>(a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0]);
const crosses=(a,b,c,d)=>{const d1=cross(a,b,c),d2=cross(a,b,d),d3=cross(c,d,a),d4=cross(c,d,b);return (d1>1e-9&&d2<-1e-9||d1<-1e-9&&d2>1e-9)&&(d3>1e-9&&d4<-1e-9||d3<-1e-9&&d4>1e-9);};
const ring=f=>f.geometry.coordinates[0].slice(0,-1);
const touches=(A,B)=>A.some(p=>inside(p,B))||B.some(p=>inside(p,A))||A.some((p,i)=>B.some((q,j)=>crosses(p,A[(i+1)%A.length],q,B[(j+1)%B.length])));
const lineHits=(L,P)=>L.some(p=>inside(p,P))||L.slice(1).some((z,i)=>P.some((q,j)=>crosses(L[i],z,q,P[(j+1)%P.length])));
const centre=r=>[r.reduce((s,p)=>s+p[0],0)/r.length,r.reduce((s,p)=>s+p[1],0)/r.length];
const kind=(out,k)=>out.semantic.features.filter(f=>f.properties.kind===k);
const waterOf=(out,kinds)=>kind(out,'water').filter(f=>kinds.includes(f.properties.water_kind)).map(ring);
"""


def test_a_river_from_the_world_is_drawn_at_the_town_s_scale():
    from world.settlement_context import _local_river_width
    # Hydraulic geometry on mean flow, not the widest bankfull channel in a 26 km cell.
    assert _local_river_width({'discharge_mean_m3s': 100, 'channel_width_m': 402}) == 40
    assert _local_river_width({'discharge_mean_m3s': 5000}) == round(4 * 5000 ** .5, 2)
    assert _local_river_width({'discharge_mean_m3s': None, 'channel_width_m': 60}) == 30
    rows = worker(RECIPES + """
import {firstRadius} from './web/cartovox-settlement-site.js';
const rows=[];
for(const r of RIVER_TOWNS){
 const out=await generate(r),f=kind(out,'water').find(x=>x.properties.water_kind==='river'),meta=out.source.geojson.metadata;
 // Measured across the flow, every ten metres along the town's reach.
 const poly=ring(f),a=(35-90)*Math.PI/180,u=[Math.cos(a),Math.sin(a)],n=[-u[1],u[0]],R=meta.town.built_radius_m,widths=[];
 for(let s=-R;s<=R;s+=10){let run=0,best=0;for(let t=-R*3;t<=R*3;t+=1){const p=[u[0]*s+n[0]*t,u[1]*s+n[1]*t];if(inside(p,poly)){run++;best=Math.max(best,run);}else run=0;}if(best)widths.push(best);}
 widths.sort((x,y)=>x-y);
 rows.push({name:r.settlement.name,width:f.properties.width_m,regional:f.properties.regional_width_m,first:firstRadius(r),built:R,median:widths[widths.length>>1]});
}
const authored=structuredClone(RIVER_TOWNS[1]);authored.waterSystem=river({basis:'authored',riverWidthM:30});
rows.push({name:'authored',width:kind(await generate(authored),'water').find(x=>x.properties.water_kind==='river').properties.width_m});
console.log(JSON.stringify(rows));
""")
    for row in rows[:-1]:
        # Never wider than three tenths of the town's first radius, nor than half the
        # finished town: a village's river is not wider than the village.
        assert row['width'] <= row['first'] * .3 + .01, row
        assert row['median'] < row['built'] * .6, row
        assert row['regional'] == 250, 'the world\'s own width is kept on the feature'
    # A width the author typed is the author's.
    assert rows[-1]['width'] == 30


def test_bridges_are_short_square_crossings_from_a_street_to_a_street():
    rows = worker(RECIPES + """
const rows=[];
for(const r of RIVER_TOWNS){
 const out=await generate(r),water=waterOf(out,['river']),streets=kind(out,'road').filter(f=>f.properties.role!=='bridge');
 const ends=new Set(streets.flatMap(f=>f.geometry.coordinates).map(p=>p.join(',')));
 const near=p=>streets.some(f=>f.geometry.coordinates.some(q=>Math.hypot(q[0]-p[0],q[1]-p[1])<.6));
 const bank=p=>{let best=Infinity,t=null;for(const w of water)for(let i=0;i<w.length;i++){const d=gap(p,w[i],w[(i+1)%w.length]);if(d<best){best=d;t=[w[(i+1)%w.length][0]-w[i][0],w[(i+1)%w.length][1]-w[i][1]];}}return t;};
 for(const b of kind(out,'bridge')){
  const c=b.geometry.coordinates,a=c[0],z=c.at(-1),mid=[(a[0]+z[0])/2,(a[1]+z[1])/2],d=[z[0]-a[0],z[1]-a[1]],len=Math.hypot(...d);
  const angle=[a,z].map(p=>{const t=bank(p),tl=Math.hypot(...t);return Math.acos(Math.min(1,Math.abs(t[0]*d[0]+t[1]*d[1])/(tl*len)))*180/Math.PI;});
  rows.push({name:r.settlement.name,len,width:kind(out,'water').find(x=>x.properties.water_kind==='river').properties.width_m,
   dryEnds:[a,z].every(p=>!water.some(w=>inside(p,w))),overWater:water.some(w=>inside(mid,w)),onStreets:[a,z].every(near),angle:Math.min(...angle),
   road:streets.length>0&&kind(out,'road').some(f=>f.id===b.properties.source_road)});
 }
 rows.push({name:r.settlement.name,bridges:kind(out,'bridge').length});
}
console.log(JSON.stringify(rows));
""")
    counts = [row for row in rows if 'bridges' in row]
    decks = [row for row in rows if 'bridges' not in row]
    # Every town beside its river is bridged.
    assert all(row['bridges'] >= 1 for row in counts), counts
    for row in decks:
        # Abutments on dry ground at both ends, the deck over the water, each end on a
        # street; square to the banks and no longer than the river and its two quays.
        assert row['dryEnds'] and row['overWater'] and row['onStreets'] and row['road'], row
        assert row['angle'] >= 60, row
        assert row['len'] <= row['width'] * 1.6 + 2 * 7 + 12, row


def test_no_street_runs_on_under_the_water():
    rows = worker(RECIPES + """
const lake=(extra={})=>river({surface:'lake',lakeRegime:'open',...extra});
const cases=[...RIVER_TOWNS,place('Lakeside',2500,17,{},{waterSystem:lake()}),place('Seaport',2500,19,{oceanBearing:120},{waterSystem:river({surface:'none'})})];
const rows=[];
for(const r of cases){
 const out=await generate(r),water=waterOf(out,['river','lake','coast']);let wet=0;
 for(const f of kind(out,'road')){if(f.properties.role==='bridge')continue;const c=f.geometry.coordinates;for(let i=1;i<c.length;i++)for(const t of [.25,.5,.75]){const p=[c[i-1][0]+(c[i][0]-c[i-1][0])*t,c[i-1][1]+(c[i][1]-c[i-1][1])*t];if(water.some(w=>inside(p,w)))wet++;}}
 rows.push({name:r.settlement.name,wet,houses:kind(out,'house').length});
}
console.log(JSON.stringify(rows));
""")
    assert [row for row in rows if row['wet']] == []
    assert all(row['houses'] > 20 for row in rows)


def test_a_wall_is_one_circuit_that_ends_only_at_its_gates_and_the_water():
    rows = worker(RECIPES + """
const inland=place('Inland town',3000,9,{walls:true},{waterSystem:river({surface:'none'})});
const rows=[];
for(const r of [...RIVER_TOWNS.filter(x=>x.settlement.walls),inland]){
 const out=await generate(r),water=kind(out,'water').map(ring),walls=kind(out,'wall').map(f=>f.geometry.coordinates);
 const gates=kind(out,'gate').map(f=>{const g=ring(f);return {c:centre(g),w:Math.max(...g.map((p,i)=>Math.hypot(g[(i+1)%g.length][0]-p[0],g[(i+1)%g.length][1]-p[1])))};});
 const towers=kind(out,'tower').map(f=>centre(ring(f)));
 const houses=out.semantic.features.filter(f=>['house','shanty','temple','hall','citadel'].includes(f.properties.kind)&&!f.properties.farm_id).map(ring);
 const loose=[];let wetRuns=0,throughHouses=0;
 for(const w of walls){
  for(const end of [w[0],w.at(-1)]){
   const atGate=gates.some(g=>Math.hypot(g.c[0]-end[0],g.c[1]-end[1])<=g.w/2+1);
   const atWater=water.some(p=>p.some((q,i)=>gap(end,q,p[(i+1)%p.length])<.6))&&towers.some(t=>Math.hypot(t[0]-end[0],t[1]-end[1])<12);
   const closed=walls.some(o=>o!==w&&[o[0],o.at(-1)].some(q=>Math.hypot(q[0]-end[0],q[1]-end[1])<.01))||Math.hypot(w[0][0]-w.at(-1)[0],w[0][1]-w.at(-1)[1])<.01;
   if(!atGate&&!atWater&&!closed)loose.push(end);
  }
  for(let i=1;i<w.length;i++){const m=[(w[i-1][0]+w[i][0])/2,(w[i-1][1]+w[i][1])/2];if(water.some(p=>inside(m,p)))wetRuns++;}
  throughHouses+=houses.filter(h=>lineHits(w,h)).length;
 }
 rows.push({name:r.settlement.name,walls:walls.length,gates:gates.length,loose:loose.length,wetRuns,throughHouses});
}
console.log(JSON.stringify(rows));
""")
    for row in rows:
        assert row['walls'] >= 1 and row['gates'] >= 2, row
        # No wall hangs in the open, runs in the river, or cuts through a house.
        assert row['loose'] == 0 and row['wetRuns'] == 0 and row['throughHouses'] == 0, row


def test_ponds_lie_out_in_the_fields_clear_of_rivers_walls_and_houses():
    rows = worker(RECIPES + """
const dry=place('Pond village',900,29,{},{waterSystem:river({surface:'none',pondCount:3})});
const walled=place('Pond town',4000,41,{walls:true},{waterSystem:river({surface:'none',pondCount:4})});
const riverside=place('River ponds',900,43,{},{waterSystem:river({pondCount:3})});
const rows=[];
for(const r of [dry,walled,riverside]){
 const out=await generate(r),ponds=kind(out,'water').filter(f=>['pond','reservoir'].includes(f.properties.water_kind)).map(ring);
 const rivers=waterOf(out,['river']),walls=kind(out,'wall').map(f=>f.geometry.coordinates);
 const houses=out.semantic.features.filter(f=>['house','shanty','temple','market'].includes(f.properties.kind)).map(ring);
 const grown=p=>{const c=centre(p);return p.map(q=>{const d=Math.hypot(q[0]-c[0],q[1]-c[1])||1;return [q[0]+(q[0]-c[0])/d*20,q[1]+(q[1]-c[1])/d*20];});};
 rows.push({name:r.settlement.name,ponds:ponds.length,inRiver:ponds.filter(p=>rivers.some(w=>touches(grown(p),w))).length,onWall:ponds.filter(p=>walls.some(w=>lineHits(w,p))).length,
  onHouse:ponds.filter(p=>houses.some(h=>touches(p,h))).length,names:kind(out,'water').filter(f=>f.properties.water_kind==='pond').map(f=>f.properties.name)});
}
console.log(JSON.stringify(rows));
""")
    assert sum(row['ponds'] for row in rows) >= 3
    for row in rows:
        assert row['inRiver'] == 0 and row['onWall'] == 0 and row['onHouse'] == 0, row
        assert not any(name.endswith(' 1') for name in row['names']), row


def test_fields_stay_dry_off_the_town_and_along_its_roads():
    rows = worker(RECIPES + """
const rows=[];
for(const r of [...RIVER_TOWNS,place('Inland village',600,3,{},{waterSystem:river({surface:'none'})})]){
 const out=await generate(r),water=kind(out,'water').map(ring),fields=kind(out,'field').map(ring);
 const segs=kind(out,'road').flatMap(f=>f.geometry.coordinates.slice(1).map((q,i)=>[f.geometry.coordinates[i],q]));
 const houses=out.semantic.features.filter(f=>['house','shanty'].includes(f.properties.kind)&&!f.properties.farm_id).map(ring);
 const far=fields.map(f=>{const c=centre(f);return Math.min(...segs.map(([a,b])=>gap(c,a,b)));}).sort((a,b)=>a-b);
 rows.push({name:r.settlement.name,fields:fields.length,wet:fields.filter(f=>water.some(w=>touches(f,w))).length,
  onTown:fields.filter(f=>houses.some(h=>touches(f,h))).length,p90:far[Math.floor(far.length*.9)]??0});
}
console.log(JSON.stringify(rows));
""")
    for row in rows:
        assert row['fields'] >= 6 and row['wet'] == 0 and row['onTown'] == 0, row
        # Fields hang off a lane or a road, not scattered over the country. Enclosed
        # fields beyond the open field run deeper from their lane than its strips
        # (up to about 75 m), so their middles stand further off it than 70 m.
        assert row['p90'] <= 85, row


def test_labels_are_sized_to_the_sheet():
    # Water is named with the world's own name for it and nothing else: a river the world
    # has not named carries no label ("perennial river" is how it flows, not what it is
    # called), and generic "Spring" and "Fish pond" labels are gone with it.
    rows = worker(RECIPES + """
const rows=[];
const named=r=>({...r,waterSystem:{...r.waterSystem,waterName:'The Long Water of Tanboshima'}});
for(const r of [RIVER_TOWNS[0],named(RIVER_TOWNS[3]),named(RIVER_TOWNS[5]),RIVER_TOWNS[1]]){
 const out=await generate(r),width=out.semantic.bounds.width,svg=out.source.svg;
 const labels=[...svg.matchAll(/<text[^>]*font-size="([\\d.]+)"[^>]*>([^<]*)</g)].map(m=>({size:+m[1],text:m[2]}));
 rows.push({name:r.settlement.name,width,labels,named:!!r.waterSystem.waterName,river:kind(out,'water').find(f=>f.properties.water_kind==='river').properties.name});
}
console.log(JSON.stringify(rows));
""")
    for row in rows:
        for label in row['labels']:
            # Readable when the whole sheet is on screen: about a hundredth of its width.
            assert label['size'] >= 3.5 and label['size'] >= row['width'] * .009, (row['name'], label)
        assert not [label for label in row['labels'] if label['text'].endswith('river') or label['text'] in ('Spring', 'Fish pond', 'Coast')], row
        river = [label for label in row['labels'] if label['text'] == 'The Long Water of Tanboshima']
        if row['named']:
            assert river and river[0]['size'] >= row['width'] * .015, row
            assert row['river'] == 'The Long Water of Tanboshima'
        else:
            assert not river, row


def test_a_town_is_built_up_round_its_blocks():
    rows = worker(RECIPES + """
const inland=r=>({...r,waterSystem:river({surface:'none'})});
const rows=[];
for(const r of [RIVER_TOWNS[1],RIVER_TOWNS[3],RIVER_TOWNS[5],inland(place('Crossroads town',2500,61,{},{layout:'crossroads'})),inland(place('Ring town',6000,63,{walls:true},{layout:'radial'}))]){
 const out=await generate(r),meta=out.source.geojson.metadata.town,water=waterOf(out,['river','lake','coast']);
 const houses=out.semantic.features.filter(f=>['house','shanty','temple','hall','citadel'].includes(f.properties.kind)&&!f.properties.farm_id).map(ring);
 const area=p=>Math.abs(p.reduce((s,q,i)=>{const z=p[(i+1)%p.length];return s+q[0]*z[1]-z[0]*q[1];},0))/2;
 const aspect=p=>{const e=p.map((q,i)=>Math.hypot(p[(i+1)%p.length][0]-q[0],p[(i+1)%p.length][1]-q[1]));return Math.max(...e)/Math.max(.1,Math.min(...e));};
 // Coverage within half the built radius of the market, on dry ground.
 const market=kind(out,'market')[0],m=market?centre(ring(market)):[0,0],R=meta.built_radius_m*.5;
 let dry=0,total=0;for(let x=-R;x<=R;x+=R/25)for(let y=-R;y<=R;y+=R/25){if(x*x+y*y>R*R)continue;total++;if(!water.some(w=>inside([m[0]+x,m[1]+y],w)))dry++;}
 const core=houses.filter(h=>{const c=centre(h);return Math.hypot(c[0]-m[0],c[1]-m[1])<R;}).reduce((s,h)=>s+area(h),0);
 // And how much of the town's own building ground (its blocks, not the squares) is roofed.
 const {planTown}=await import('./web/cartovox-settlement-town.js'),{validateRecipe}=await import('./web/cartovox-settlement.js'),{WARDS}=await import('./web/cartovox-settlement-blocks.js');
 const plan=planTown(validateRecipe(r),{});const blocks=plan.blocks.filter(b=>!WARDS[b.ward]?.open&&!['toft','manor','gentry','temple'].includes(b.ward));
 const ids=new Set(blocks.map(b=>b.id)),lotBlock=new Map(plan.lots.map(l=>[l.id,l.block]));
 const roofed=plan.buildings.filter(b=>ids.has(lotBlock.get(b.lot))).reduce((s,b)=>s+area(b.ring),0),ground=blocks.reduce((s,b)=>s+b.area,0);
 rows.push({name:r.settlement.name,coverage:core/(Math.PI*R*R*dry/total),blocks:roofed/ground,slivers:houses.filter(h=>aspect(h)>3.3).length/houses.length,
  empty:meta.empty_blocks/meta.blocks,frontage:meta.frontage_share,buildings:meta.buildings,target:meta.target});
}
console.log(JSON.stringify(rows));
""")
    for row in rows:
        # A continuous row of houses round every block: a real share of the core under
        # roofs, few buildings drawn as slivers, and hardly a block left empty.
        # A village is a looser place than a town: cottages detached in their gardens, crofts
        # at its edge, a green in its middle (Delta V16), so a tenth of its ground or less
        # is roofed, where a town's is a third or more.
        if row['name'] == 'Mill village':
            assert .03 <= row['coverage'] and .04 <= row['blocks'] <= .12, row
        else:
            assert row['coverage'] >= .1 and row['blocks'] >= .3, row
        assert row['slivers'] <= .08, row
        assert row['empty'] <= .1 and row['frontage'] >= .9, row
        assert row['buildings'] >= row['target'] * .8, row


def test_a_wide_river_the_author_drew_is_bridged_whatever_the_seed():
    # A 180 m river typed into the form: the far bank lies beyond the town's own radius,
    # and at half of these seeds no bridge could land there, or the town's streets met the
    # quay so obliquely that the graph cut them off from it.
    rows = worker(RECIPES + """
const rows=[];
for(const seed of [1,2,3,42,123,1234]){
 const r=place('Wide river city',12000,seed,{walls:true,roadBearings:[0,180]},{waterSystem:river({basis:'authored',bearingDeg:40,riverWidthM:180,riverForm:'unknown'})});
 const out=await generate(r);rows.push({seed,bridges:kind(out,'bridge').length,houses:kind(out,'house').length});
}
console.log(JSON.stringify(rows));
""")
    assert all(row['bridges'] >= 1 and row['houses'] > 500 for row in rows), rows


# Round two (engine 4.0.0): the town grows at its crossing, the river keeps its bends,
# walls hug the town, the housing matches the people, the core is built up, farmland
# varies, and a seaport has a harbour.

def test_a_river_town_grows_at_its_crossing_along_its_bank():
    # 7786 t10: a ring town stood as a disc a third of its radius back from its river,
    # with the bridge off to one side. Now the market is by the bridgehead, the town is
    # built on its own bank (a bridgehead suburb across), and it runs along the water.
    rows = worker(RECIPES + """
const rows=[];
for(const r of [RIVER_TOWNS[1],RIVER_TOWNS[2],RIVER_TOWNS[3],place('Ring town',800,10,{},{layout:'radial'})]){
 const out=await generate(r),meta=out.source.geojson.metadata.town,river=waterOf(out,['river'])[0];
 const market=kind(out,'market').find(f=>f.properties.role==='market-place')||kind(out,'market')[0],m=centre(ring(market));
 const decks=kind(out,'bridge').map(f=>f.geometry.coordinates).flat();
 const toBridge=Math.min(...decks.map(p=>Math.hypot(p[0]-m[0],p[1]-m[1])));
 const houses=out.semantic.features.filter(f=>['house','shanty'].includes(f.properties.kind)&&!f.properties.farm_id).map(f=>centre(ring(f)));
 // Which bank: an even number of crossings of the river's edge between a house and the market.
 const side=p=>{let k=0;for(let i=0;i<river.length;i++)if(crosses(p,m,river[i],river[(i+1)%river.length]))k++;return k%2;};
 const home=houses.filter(h=>side(h)===0).length/houses.length;
 // Extent along the valley (bearing 35) over extent across it, of the market's bank.
 const a=(35-90)*Math.PI/180,u=[Math.cos(a),Math.sin(a)],along=houses.filter(h=>side(h)===0).map(h=>h[0]*u[0]+h[1]*u[1]),across=houses.filter(h=>side(h)===0).map(h=>-h[0]*u[1]+h[1]*u[0]);
 rows.push({name:r.settlement.name,toBridge,R:meta.built_radius_m,home,elong:(Math.max(...along)-Math.min(...along))/(Math.max(...across)-Math.min(...across))});
}
console.log(JSON.stringify(rows));
""")
    for row in rows:
        assert row['toBridge'] <= row['R'] * .4, row
        assert row['home'] >= .75, row
    assert sum(row['elong'] for row in rows) / len(rows) >= 1.1, rows


def test_a_river_keeps_its_bends_through_and_beyond_the_town():
    # efc4 C4: the reach through a town it straddles was ruler-straight, because the belt
    # limit that kept a loop off the town squeezed every bend out of it.
    rows = worker(RECIPES + """
import {riverChannel} from './web/cartovox-settlement-banks.js';
const rows=[];
for(const [form,calm] of [['meandering',300],['wandering',300],['meandering',null]]){
 const c=riverChannel({half:1500,width:40,bearingDeg:90,form,seed:5,quay:7,reach:2400,beltMax:100,calmHalf:calm});
 const pts=c.centre.map(q=>q.p),len=(lo,hi)=>{const s=pts.filter(p=>p[0]>=lo&&p[0]<=hi);let L=0;for(let i=1;i<s.length;i++)L+=Math.hypot(s[i][0]-s[i-1][0],s[i][1]-s[i-1][1]);return L/Math.max(1,s.at(-1)[0]-s[0][0]);};
 rows.push({form,calm,near:len(-300,300),far:len(700,1400)});
}
console.log(JSON.stringify(rows));
""")
    calm_meander, calm_wander, uniform = rows
    # Beside the town a gentle sinuosity, never straight; beyond it the form's own bends.
    assert calm_meander['near'] >= 1.02 and calm_wander['near'] >= 1.01, rows
    assert calm_meander['far'] > calm_meander['near'] + .05, rows
    assert calm_meander['far'] > uniform['far'], rows


def test_walls_hug_the_built_town():
    # efc4 C4: a wall closed over 140 m and then hulled took in empty ground half the size
    # of the town on its north bank. No point inside the wall is far from a building.
    rows = worker(RECIPES + """
const rows=[];
for(const r of [RIVER_TOWNS[3],RIVER_TOWNS[5],place('Inland town',3000,9,{walls:true},{waterSystem:river({surface:'none'})})]){
 const out=await generate(r),walls=kind(out,'wall').map(f=>f.geometry.coordinates),water=waterOf(out,['river']);
 const houses=out.semantic.features.filter(f=>['house','shanty','temple','hall','citadel'].includes(f.properties.kind)&&!f.properties.farm_id).map(f=>centre(ring(f)));
 const pts=walls.flat(),xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]),circuit=pts;
 const grid=new Map();for(const h of houses){const k=Math.floor(h[0]/40)+','+Math.floor(h[1]/40);if(!grid.has(k))grid.set(k,[]);grid.get(k).push(h);}
 const near=(p,d)=>{const i=Math.floor(p[0]/40),j=Math.floor(p[1]/40);for(let a=-2;a<=2;a++)for(let b=-2;b<=2;b++)for(const h of grid.get((i+a)+','+(j+b))||[])if(Math.hypot(h[0]-p[0],h[1]-p[1])<d)return true;return false;};
 // Points inside the walled circuit (closed through the water) and on dry ground.
 let inside2=0,empty=0;const x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys),step=Math.max(4,(x1-x0)/60);
 const hull=(()=>{const P=[...circuit].sort((a,b)=>a[0]-b[0]||a[1]-b[1]),c=(o,a,b)=>(a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0]),lo=[],up=[];for(const p of P){while(lo.length>1&&c(lo.at(-2),lo.at(-1),p)<=0)lo.pop();lo.push(p);}for(const p of P.reverse()){while(up.length>1&&c(up.at(-2),up.at(-1),p)<=0)up.pop();up.push(p);}return lo.slice(0,-1).concat(up.slice(0,-1));})();
 for(let x=x0;x<=x1;x+=step)for(let y=y0;y<=y1;y+=step){const p=[x,y];if(!inside(p,hull)||water.some(w=>inside(p,w)))continue;inside2++;if(!near(p,55))empty++;}
 rows.push({name:r.settlement.name,share:empty/Math.max(1,inside2)});
}
console.log(JSON.stringify(rows));
""")
    for row in rows:
        # The hull of the wall stands for its circuit; a little open ground (a green, a
        # churchyard, the glacis) is a town's, whole fields are not.
        assert row['share'] <= .18, row


def test_housing_matches_the_people_and_the_core_is_built_up():
    # efc4 C4 drew 2,124 buildings for a 1,500 target: one more street reaching the river
    # joined a whole quarter to the plan between two radii. Past the band, the outermost
    # blocks become gardens. And a core used to be roofed over a third of its ground,
    # the same as the town's edge.
    rows = worker(RECIPES + """
const {WARDS}=await import('./web/cartovox-settlement-blocks.js');
const {area}=await import('./web/cartovox-settlement-geom.js');
const rows=[];
for(const r of [RIVER_TOWNS[3],RIVER_TOWNS[5],place('Capital',12000,4,{walls:true,capital:true,citadel:true},{waterSystem:river({surface:'none'}),layout:'radial'})]){
 const out=await generate(r),meta=out.source.geojson.metadata.town;
 rows.push({name:r.settlement.name,buildings:meta.buildings,target:meta.target});
}
console.log(JSON.stringify(rows));
""")
    for row in rows:
        assert row['target'] * .8 <= row['buildings'] <= row['target'] * 1.2, row


def test_farmland_has_belts_and_keeps_off_the_floodplain():
    rows = worker(RECIPES + """
const rows=[];
for(const r of [RIVER_TOWNS[1],RIVER_TOWNS[3],place('Dry town',3000,77,{},{waterSystem:river({surface:'none'})})]){
 const out=await generate(r),fields=kind(out,'field').filter(f=>f.properties.farm_id);
 const meadows=kind(out,'meadow').filter(f=>f.properties.role==='water-meadow').map(ring);
 const channels=kind(out,'channel').map(f=>f.geometry.coordinates),fieldRings=fields.map(ring);
 rows.push({name:r.settlement.name,assets:[...new Set(fields.map(f=>f.properties.asset))],meadows:meadows.length,river:!!waterOf(out,['river']).length,
  onMeadow:fields.filter(f=>meadows.some(m=>ring(f).some(p=>inside(p,m)))).length,
  channelsThroughFields:channels.filter(c=>fieldRings.some(f=>lineHits(c,f))).length,
  corners:[...new Set(fields.map(f=>ring(f).length))]});
}
console.log(JSON.stringify(rows));
""")
    for row in rows:
        # Gardens and orchards, strips, and enclosures with pasture: not one pattern.
        assert len(row['assets']) >= 3, row
        assert row['onMeadow'] == 0 and row['channelsThroughFields'] == 0, row
        if row['river']:
            assert row['meadows'] >= 1, row


def test_a_seaport_has_a_harbour_on_its_own_waterfront():
    rows = worker(RECIPES + """
const coast=(extra={})=>river({surface:'coast',bearingDeg:120,...extra});
const rows=[];
for(const [pop,size,seed] of [[800,'small',3],[3000,'large',8],[12000,'large',21]]){
 const r=place('Port',pop,seed,{port:true,harbourSize:size,walls:pop>=3000},{waterSystem:coast()});
 const out=await generate(r),sea=waterOf(out,['coast']),meta=out.source.geojson.metadata.town;
 const piers=kind(out,'dock').filter(f=>f.properties.role==='pier').map(ring),mole=kind(out,'breakwater').map(f=>f.geometry.coordinates);
 const market=kind(out,'market').find(f=>f.properties.role==='market-place'),m=centre(ring(market));
 const shore=Math.min(...sea.flatMap(w=>w.map((p,i)=>gap(m,p,w[(i+1)%w.length]))));
 const houses=out.semantic.features.filter(f=>['house','shanty','temple'].includes(f.properties.kind)).map(ring);
 rows.push({pop,piers:piers.length,outerWet:piers.every(p=>{const far=[(p[1][0]+p[2][0])/2,(p[1][1]+p[2][1])/2];return sea.some(w=>inside(far,w));}),
  mole:mole.length,moleWet:mole.every(c=>sea.some(w=>inside(c.at(-1),w))),shore,R:meta.built_radius_m,wetHouses:houses.filter(h=>sea.some(w=>inside(centre(h),w))).length,
  ponds:kind(out,'water').filter(f=>f.properties.water_kind==='pond').length});
}
console.log(JSON.stringify(rows));
""")
    for row in rows:
        assert row['piers'] >= 2 and row['outerWet'], row
        assert row['mole'] == 1 and row['moleWet'], row
        # The market stands near its waterfront, not a whole radius back from it.
        assert row['shore'] <= row['R'] * .6, row
        assert row['wetHouses'] == 0 and row['ponds'] == 0, row

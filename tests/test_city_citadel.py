"""A capital's citadel in a city planned by districts (web/cartovox-city-citadel.js)."""
from city_node import run

CASTLE_KINDS = {'keep', 'tower', 'gatehouse', 'hall', 'kitchen', 'chapel', 'stable', 'barracks', 'forge', 'granary'}


def test_a_realms_seat_raises_its_castle_on_cleared_ground_by_its_old_town():
    result = run("""
const river={waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:40}};
const made=async capital=>{
 const input=inputFor(60000,river);
 Object.assign(input.recipe.settlement,{walls:true,capital,citadel:capital});
 return city.generateCity(input);
};
const seat=await made(true),plain=await made(false);
const c=seat.header.plan.citadel;
const chunks=d=>[...d.chunks].map(([id,bytes])=>[id,doc.decodeChunk(bytes)]);
const kinds={},under=[];
const inside=(p,ring)=>{let yes=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])yes=!yes;}return yes;};
for(const [id,chunk] of chunks(seat)){
 const names=chunk.enums['buildings.kind']||[];
 for(let i=0;i<chunk.buildings.count;i++){
  const kind=names[chunk.buildings.kind[i]];
  if(id===c.district)kinds[kind]=(kinds[kind]||0)+1;
  if(!['keep','tower','gatehouse','hall','kitchen','chapel','stable','barracks','forge','granary'].includes(kind)&&doc.ringOf(chunk,'buildings',i).some(p=>inside(p,c.footprint)))under.push(id);
 }
}
// Districts the castle does not reach are planned exactly as in the city without one.
const reached=new Set(seat.header.plan.districts.filter(d=>d.id!=='arterials').map(d=>d.id).filter(id=>{
 const a=seat.header.plan.districts.find(d=>d.id===id),b=plain.header.plan.districts.find(d=>d.id===id);return !b||a.sha256!==b.sha256;}));
out({citadel:{...c,footprint:c.footprint.length},kinds,under:under.length,walls:seat.header.plan.walls.filter(w=>w.citadel).length,
 plainCitadel:plain.header.plan.citadel??null,plainWalls:plain.header.plan.walls.filter(w=>w.citadel).length,
 changed:[...reached],districts:seat.header.plan.districts.length,people:[seat.header.population.placed,plain.header.population.placed]});
""", timeout=300)
    c = result['citadel']
    # The realm's seat builds a concentric castle by its old town, with its gate toward the market.
    assert c['style'] == 'concentric' and c['reason'] in ('hill', 'river-bend', 'high-point', 'old-town')
    assert c['name'] == 'Testford Castle' and c['district']
    # The round six castle shapes: a keep, drum towers and a gatehouse, with halls in the baileys.
    assert result['kinds'].get('keep', 0) >= 1 and result['kinds'].get('tower', 0) >= 8 and result['kinds'].get('gatehouse', 0) >= 1
    assert result['kinds'].get('hall', 0) >= 1
    # No house stands inside the castle, its curtain is drawn as plan walls, and its dry ditch is kept.
    assert result['under'] == 0
    assert result['walls'] >= 2 and c['moat'] in ('dry', 'none')
    assert c['moat'] == 'none' or len(c['ditches']) >= 1
    # A city that is no seat has none, and only the districts the castle reaches change.
    assert result['plainCitadel'] is None and result['plainWalls'] == 0
    assert 1 <= len(result['changed']) <= 4, result['changed']
    assert result['people'][0] == result['people'][1]


def test_a_small_capital_planned_whole_raises_a_castle_sized_to_it_at_its_edge():
    result = run("""
const river={waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:20}};
const made=async(population,capital,extra={})=>{
 const input=inputFor(population,extra);
 Object.assign(input.recipe.settlement,{walls:true,capital,citadel:capital});
 return city.generateCity(input);
};
const inside=(p,ring)=>{let yes=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])yes=!yes;}return yes;};
const rows=[];
for(const [population,extra] of [[300,{}],[2500,river],[14000,{}]]){
 const seat=await made(population,true,extra),plain=await made(population,false,extra);
 const c=seat.header.plan.citadel,chunk=doc.decodeChunk(seat.chunks.get('d1')),names=chunk.enums['buildings.kind'];
 const kinds={};let under=0;
 for(let i=0;i<chunk.buildings.count;i++){
  const kind=names[chunk.buildings.kind[i]];kinds[kind]=(kinds[kind]||0)+1;
  if(kind==='house'&&doc.ringOf(chunk,'buildings',i).some(p=>inside(p,c.footprint)))under++;
 }
 const [x,y,w,h]=seat.header.frame.extent;
 rows.push({population,style:c.style,district:c.district,keep:kinds.keep||0,gatehouse:kinds.gatehouse||0,under,
  curtain:seat.header.plan.walls.filter(w=>w.citadel).length,onSheet:c.footprint.every(p=>p[0]>x&&p[1]>y&&p[0]<x+w&&p[1]<y+h),
  people:[seat.header.population.placed,plain.header.population.placed],plain:plain.header.plan.citadel??null,plainWalls:plain.header.plan.walls.filter(w=>w.citadel).length,townWalls:plain.header.plan.walls.filter(w=>!w.citadel&&w.name==='Town wall').length});
}
out(rows);
""", timeout=300)
    # A motte over a hamlet, a stone keep over a market town, a concentric castle over a
    # realm's seat of 12,000 or more.
    assert [r['style'] for r in result] == ['motte', 'keep', 'concentric']
    for r in result:
        assert r['district'] == 'd1' and r['keep'] >= 1 and r['gatehouse'] >= 1 and r['under'] == 0, r
        assert r['curtain'] >= 1 and r['onSheet'], r
        # A town that is no seat has none; the seat still houses its people.
        assert r['plain'] is None and r['plainWalls'] == 0
        assert r['people'][0] >= r['people'][1] * .95, r
    # A walled town has its town wall, a walled village none (Delta V16): a town the city
    # builder planned whole had only its castle's curtain.
    assert [r['townWalls'] for r in result] == [0, 1, 1], result


def test_the_citadel_is_named_beside_its_walls_and_no_name_sits_on_it():
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const labels=await import('./web/cartovox-city-labels.js');
const input=inputFor(60000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:30}});
Object.assign(input.recipe.settlement,{walls:true,capital:true,citadel:true});
const g=await city.generateCity(input);
const view=tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
const c=g.header.plan.citadel,own=labels.districtNames(g.header,{})[c.district].toUpperCase();
const rows=[];
for(const mpp of [1.5,.5]){
 const placed=labels.placeLabels({...view,labelCache:{}},mpp,'plan');
 rows.push({over:placed.filter(l=>labels.boxesOverlap(l.corners,c.footprint)).length,
  castle:placed.filter(l=>l.text===c.name).length,district:placed.filter(l=>l.text===own).length});
}
out(rows);
""", timeout=300)
    for row in result:
        # The castle's own name beside it; its district's name moved off it, not dropped.
        assert row == {'over': 0, 'castle': 1, 'district': 1}, row

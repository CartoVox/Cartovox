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

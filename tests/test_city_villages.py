"""Villages in the city builder (Delta V16): a street village along its road, a green
with its pond or well, crofts at the edge, a mill on the stream, fields in strips."""
from city_node import run


def test_a_village_has_its_heart_its_crofts_its_mill_and_its_strips():
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const village=async(population,settlement,extra={})=>{
 const input=inputFor(population,extra);
 Object.assign(input.recipe.settlement,{walls:false},settlement);
 return city.generateCity(input);
};
const look=async(population,settlement,extra)=>{
 const g=await village(population,settlement,extra),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const props=chunk.enums['props.kind'],kinds=chunk.enums['buildings.kind'],wards=chunk.enums['blocks.ward'];
 const count=(t,names,word)=>{let n=0;for(let i=0;i<t.count;i++)if(names[t.kind?.[i]??t.ward[i]]===word)n++;return n;};
 // The main street's line: the longest 'main' street piece.
 let main=null,length=0;
 for(let i=0;i<chunk.streets.count;i++){
  if(chunk.enums['streets.class'][chunk.streets.class[i]]!=='main'||chunk.enums['streets.role'][chunk.streets.role[i]]==='approach')continue;
  const ring=doc.ringOf(chunk,'streets',i),a=ring[0],b=ring.at(-1),l=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if(l>length){length=l;main=Math.abs(Math.atan2(b[0]-a[0],-(b[1]-a[1]))*180/Math.PI)%180;}
 }
 const land=veg.countryside(terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water),g.header.plan.footprint,g.header.frame.extent,g.header.seed,[]);
 const parcels=land.parcels.filter(p=>p.fade<veg.FADED);
 return {heart:count(chunk.props,props,'pond')+count(chunk.props,props,'well'),mill:count(chunk.buildings,kinds,'mill'),
  tofts:count(chunk.blocks,wards,'toft'),craft:count(chunk.blocks,wards,'craft')+count(chunk.blocks,wards,'docks'),main,
  strips:parcels.filter(p=>p.kind==='strips').length/Math.max(1,parcels.length)};
};
const street=await look(150,{roadBearings:[0,180]});
const river=await look(400,{roadBearings:[40,220]},{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:120,riverWidthM:8}});
const cross=await look(300,{roadBearings:[0,90,180,270]});
out({street,river,cross});
""", timeout=300)
    street, river, cross = result['street'], result['river'], result['cross']
    # A street village lies along the road through it (bearings 0 and 180: north-south).
    assert min(street['main'], 180 - street['main']) < 25, street
    for v in (street, river, cross):
        # A pond on the green or a well, and no craftsmen's rows or warehouses.
        assert v['heart'] == 1 and v['craft'] == 0, v
    # A village's open fields are farmed mostly in strips, up to the backs of its crofts.
    assert sum(v['strips'] for v in (street, river, cross)) / 3 > .5, result
    # Crofts at the street village's edge.
    assert street['tofts'] >= 1
    # The village on the stream has its mill; the others have none.
    assert river['mill'] == 1 and street['mill'] == 0 and cross['mill'] == 0

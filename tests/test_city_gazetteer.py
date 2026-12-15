"""The street and address gazetteer (web/cartovox-city-gazetteer.js): every building numbered
along the street it fronts, odd numbers on one side and even on the other, and a search."""
from city_node import run

SETUP = """
const gz=await import('./web/cartovox-city-gazetteer.js');
const {fieldFromDocument}=await import('./web/cartovox-city-terrain.js');
const town=await city.generateCity(inputFor(3000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:60}}));
const view={header:town.header,names:{},field:fieldFromDocument(town.header.terrain,town.terrainFiles.height,town.terrainFiles.water),
 chunks:new Map([...town.chunks].map(([id,b])=>[id,{chunk:doc.decodeChunk(b)}]))};
"""


def test_houses_are_numbered_odd_on_one_side_and_even_on_the_other():
    result = run(SETUP + """
const {streets,addresses}=gz.numberStreets(view,[0,0]);
let sides=true,runs=true;
for(const s of streets){
 const odd=s.houses.filter(h=>h.odd),even=s.houses.filter(h=>!h.odd);
 const nums=list=>list.map(h=>addresses.get(h.id).number);
 // Each side counts up in twos from its first number, in the order the doors come.
 if(nums(odd).some((n,i)=>n!==1+2*i)||nums(even).some((n,i)=>n!==2+2*i))runs=false;
 if(odd.some(h=>addresses.get(h.id).number%2!==1)||even.some(h=>addresses.get(h.id).number%2!==0))sides=false;
}
const buildings=[...view.chunks.values()].reduce((n,v)=>n+v.chunk.buildings.count,0);
const again=gz.numberStreets({...view,labelCache:{}},[0,0]).addresses;
out({sides,runs,share:addresses.size/buildings,same:[...addresses].every(([id,a])=>again.get(id)?.number===a.number&&again.get(id)?.street===a.street)});
""")
    assert result['sides'] and result['runs'] and result['same']
    assert result['share'] > 0.85


def test_the_gazetteer_lists_streets_places_inns_and_shops_and_searches_them():
    result = run(SETUP + """
const names={};
for(const v of view.chunks.values())for(const t of gz.tradeBuildings(v.chunk)){names[`${t.id}:keeper`]='Aldra Venmoth';if(t.kind==='inn')names[`${t.id}:sign`]='The Crooked Oar';}
const g=gz.cityGazetteer({...view,names});
const inn=g.entries.find(e=>e.kind==='inn'),shop=g.entries.find(e=>e.kind==='shop'),street=g.entries.find(e=>e.kind==='street'&&e.numbers.odd>3);
const address=`${shop.address.number} ${shop.address.street}`;
out({counts:g.counts,inn:inn.name,keeper:inn.keeper,refs:g.entries.every(e=>/^[A-Z]+\\d+$/.test(e.ref||'')),
 byAddress:g.entries.filter(e=>gz.entryMatches(e,address)).some(e=>e.id===shop.id),
 byKeeper:g.entries.filter(e=>gz.entryMatches(e,'venmoth')).length,byTrade:gz.entryMatches(shop,shop.trade,k=>k.toLowerCase()),
 none:g.entries.filter(e=>gz.entryMatches(e,'zzqx')).length,street:street.numbers,rows:[...view.chunks.values()].reduce((n,c)=>n+gz.tradeNameRows(c.chunk).length,0)});
""")
    counts = result['counts']
    assert counts['street'] >= 10 and counts['inn'] >= 1 and counts['shop'] >= 3 and counts['temple'] >= 1
    assert result['inn'] == 'The Crooked Oar' and result['keeper'] == 'Aldra Venmoth'
    assert result['refs'] and result['byAddress'] and result['byTrade']
    assert result['byKeeper'] == counts['inn'] + counts['shop'] + counts.get('guild', 0)
    assert result['none'] == 0
    assert result['rows'] >= counts['inn'] + counts['shop']


def test_a_kept_roster_assigns_each_business_and_person_once_by_trade():
    result = run("""
const {rosterNames}=await import('./web/city-names.js');
const features=['smith','inn','baker','guild'].map((type,i)=>({id:i+':keeper',kind:'keeper',type}));
const roster={inns:[{name:'The Bell'}],smithies:['West Forge'],guilds:[{name:'Salt Guild'}],
 notables:[{name:'Ash',trade:'innkeeper'},{name:'Oda',trade:'smith'}],townsfolk:[{name:'Reed',trade:'carter'}]};
out(rosterNames(features,roster));
""")
    assert result == {'1:sign': 'The Bell', '0': 'West Forge', '3': 'Salt Guild',
                      '1:keeper': 'Ash', '0:keeper': 'Oda', '2:keeper': 'Reed'}


def test_kept_residents_are_found_at_their_building():
    assert run(SETUP + """
const {chunk}=view.chunks.values().next().value;
const place=doc.buildingPlace(chunk,0);
const id=doc.featureId(chunk.district,'buildings',chunk.buildings.serial[0]);
view.header.author={buildings:{[place.anchor]:{at:place.at,occupants:{
 'household-0':{keep:true,name:'Ivy Turnstone'},'household-1':{keep:false,name:'Unused'}
}}}};
const rows=gz.cityGazetteer(view).entries;
assert.ok(rows.some(row=>row.id===id&&gz.entryMatches(row,'Turnstone')));
assert.ok(!rows.some(row=>gz.entryMatches(row,'Unused')));
out(true);
""")

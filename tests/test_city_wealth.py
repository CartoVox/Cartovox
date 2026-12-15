"""Wealth, plots and the edges of town (CB1 Phase C)."""
from city_node import run


def test_the_wealth_field_is_deterministic_and_falls_from_the_centre():
    result = run("""
const styles=await import('./web/cartovox-city-styles.js');
const W=await import('./web/cartovox-city-wealth.js');
const made=plan.planCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const again=plan.planCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const w=made.layout.wealth;
out({same:JSON.stringify(w)===JSON.stringify(again.layout.wealth),
 values:[0,20,40,80,120,160].map(d=>W.wealthAt(w,[d,0])),
 centre:W.wealthAt(w,[0,0])});
""")
    assert result['same'] is True
    assert result['values'][0] > result['values'][1] > result['values'][2]
    assert result['values'][0] > .8 and result['values'][2] < result['values'][0]


def test_rich_blocks_get_fewer_larger_lots_with_more_open_ground():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const W=await import('./web/cartovox-city-wealth.js');
const area=ring=>{let s=0;for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length];s+=a[0]*b[1]-b[0]*a[1];}return Math.abs(s)/2;};
const rows={estate:[],slum:[]};
for(const bytes of made.chunks.values()){
 const c=doc.decodeChunk(bytes),[ox,oy]=c.origin;
 if(String(c.district||'').startsWith('shanty'))continue;
 const bw=c.enums['blocks.ward']||[],lm=new Map(),bm=new Map();
 for(let i=0;i<c.lots.count;i++){const b=c.lots.block[i];(lm.get(b)||lm.set(b,[]).get(b)).push(i);}
 for(let i=0;i<c.buildings.count;i++){const l=c.buildings.lot[i];(bm.get(l)||bm.set(l,[]).get(l)).push(i);}
 for(let i=0;i<c.blocks.count;i++){
  const ward=bw[c.blocks.ward[i]];
  if(ward!=='estate'&&ward!=='slum')continue;
  const lots=lm.get(i)||[];if(!lots.length)continue;
  const br=doc.ringOf(c,'blocks',i);let cx=0,cy=0;for(const p of br){cx+=p[0]+ox;cy+=p[1]+oy;}cx/=br.length;cy/=br.length;
  for(const l of lots){
   const lot=doc.ringOf(c,'lots',l),lotA=area(lot);
   let buildA=0;for(const b of bm.get(l)||[])buildA+=area(doc.ringOf(c,'buildings',b));
   rows[ward].push({lot:lotA,open:lotA-buildA,wealth:W.wealthAt(made.header.plan.wealth,[cx,cy])});
  }
 }
}
const mean=(list,key)=>list.length?list.reduce((s,x)=>s+x[key],0)/list.length:0;
out({estate:rows.estate.length,slum:rows.slum.length,
 estateLot:mean(rows.estate,'lot'),slumLot:mean(rows.slum,'lot'),
 estateOpen:mean(rows.estate,'open'),slumOpen:mean(rows.slum,'open'),
 estateWealth:mean(rows.estate,'wealth'),slumWealth:mean(rows.slum,'wealth')});
""")
    assert result['estate'] > 0 and result['slum'] > 0
    assert result['estateLot'] > result['slumLot'] * 2
    assert result['estateOpen'] > result['slumOpen']
    assert result['estateWealth'] > result['slumWealth']


def test_shanties_stay_outside_the_wall_moat_and_glacis():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const wall=(made.header.plan.walls||[]).find(w=>w.id==='style-star-fort-wall');
const inside=(p,ring)=>{let odd=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
const shanties=made.header.plan.shanties||[];
out({count:shanties.length,
 clear:shanties.every(s=>s.boundary.every(p=>!inside(p,wall.ring)&&!inside(p,wall.glacis.outer)&&!inside(p,wall.ditch.outer))),
 districts:made.header.plan.districts.filter(d=>d.id.startsWith('shanty')).length});
""")
    assert result['count'] >= 1
    assert result['clear'] is True
    assert result['districts'] >= result['count']


# Strip only the five optional CB1 columns to keep hashing the complete
# pre-CB1 save, including chunk lengths and digests, against the old pins.
PRE_CB1 = """
async function beforePurposes(made){
 for(const d of made.header.plan.districts){
  const c=doc.decodeChunk(made.chunks.get(d.id));
  c.extra=c.extra.filter(([key])=>!['buildings.use','buildings.trade','buildings.anchor','buildings.use_flags','buildings.people'].includes(key));
  delete c.enums['buildings.use'];delete c.enums['buildings.trade'];
  const raw=doc.encodeChunk(c);
  made.chunks.set(d.id,raw);
  d.sha256=await doc.sha256Hex(raw);d.bytes=raw.length;
 }
 return made;
}
"""


def test_as_grown_is_unchanged_and_has_no_wealth_field_or_shanties():
    result = run(PRE_CB1 + """
const made=await wholeTown({version:1,recipe:recipeFor(3000,{})});
await beforePurposes(made);
const enc=new TextEncoder();let h=0x811c9dc5;
const add=bytes=>{h=parseInt(plan.bytesHash(bytes,h),16);};
add(enc.encode(JSON.stringify(made.header)));
for(const raw of made.chunks.values())add(raw);
add(new Uint8Array(made.terrainFiles.height.buffer,made.terrainFiles.height.byteOffset,made.terrainFiles.height.byteLength));
add(enc.encode(JSON.stringify(made.terrainFiles.water)));
add(enc.encode(JSON.stringify(made.names||null)));
out({wealth:!!made.header.plan.wealth,shanties:made.header.plan.shanties||0,
 style:made.header.recipe.cityStyle||null,hash:h.toString(16).padStart(8,'0')});
""")
    assert result['style'] is None
    assert result['wealth'] is False
    assert result['shanties'] == 0
    # CS-5 C2 removed the unrequested grid for seed 42. Wealth stays off.
    assert result['hash'] == '65823408'

def test_shanty_clusters_grow_with_the_town():
    result = run("""
const small=plan.planCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const large=plan.planCity({version:1,recipe:recipeFor(80000,{cityStyle:'star-fort'})});
out({small:(small.layout.shanties||[]).length,large:(large.layout.shanties||[]).length,
 smallPeople:(small.layout.shanties||[]).reduce((s,x)=>s+x.people,0),
 largePeople:(large.layout.shanties||[]).reduce((s,x)=>s+x.people,0)});
""")
    assert result['large'] > result['small']
    assert result['largePeople'] > result['smallPeople']

def test_as_grown_five_seed_hashes_are_unchanged():
    result = run(PRE_CB1 + """
const enc=new TextEncoder();
const hashDoc=made=>{let h=0x811c9dc5;const add=bytes=>{h=parseInt(plan.bytesHash(bytes,h),16);};add(enc.encode(JSON.stringify(made.header)));for(const raw of made.chunks.values())add(raw);add(new Uint8Array(made.terrainFiles.height.buffer,made.terrainFiles.height.byteOffset,made.terrainFiles.height.byteLength));add(enc.encode(JSON.stringify(made.terrainFiles.water)));add(enc.encode(JSON.stringify(made.names||null)));return h.toString(16).padStart(8,'0');};
const rows=[];
for(const seed of [3,17,42,991,20260914]){
 const made=await wholeTown({version:1,recipe:{version:1,engine:'auto',seed,settlement:{name:'Proofford',population:3000,temple:true,plaza:true}}});
 rows.push({seed,cb1:hashDoc(made),hash:hashDoc(await beforePurposes(made))});
}
out(rows);
""")
    assert [(r['seed'], r['hash']) for r in result] == [
        (3, '3d43ca19'), (17, 'bc5245e1'), (42, '3e6af08b'),
        (991, '4a02d2de'), (20260914, 'acbae23e')]
    assert [r['cb1'] for r in result] == [
        '06d052c4', 'bf8fb0e9', 'f50c3b77', '132e857f', '6ad1722d']

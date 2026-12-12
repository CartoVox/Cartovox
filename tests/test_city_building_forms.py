"""Building forms and roofs (CB1 Phase D)."""
from city_node import run


def test_footprints_stay_inside_lots_and_do_not_overlap():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const inside=(p,ring)=>{let odd=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
const near=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],L=dx*dx+dy*dy||1;const t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L));return Math.hypot(p[0]-a[0]-dx*t,p[1]-a[1]-dy*t);};
const edge=(p,ring)=>ring.some((q,i)=>near(p,q,ring[(i+1)%ring.length])<.05);
const cross=(a,b,c,d)=>{const r=[b[0]-a[0],b[1]-a[1]],s=[d[0]-c[0],d[1]-c[1]],den=r[0]*s[1]-r[1]*s[0];if(Math.abs(den)<1e-9)return false;const t=((c[0]-a[0])*s[1]-(c[1]-a[1])*s[0])/den,u=((c[0]-a[0])*r[1]-(c[1]-a[1])*r[0])/den;return t>.001&&t<.999&&u>.001&&u<.999;};
let buildings=0,outside=0,overlaps=0;
for(const bytes of made.chunks.values()){
 const c=doc.decodeChunk(bytes);
 for(let i=0;i<c.buildings.count;i++){
  const ring=doc.ringOf(c,'buildings',i),lot=c.buildings.lot[i];
  if(lot>=c.lots.count)continue;
  buildings++;
  const lr=doc.ringOf(c,'lots',lot);
  if(!ring.every(p=>inside(p,lr)||edge(p,lr)))outside++;
  const extra=c.extra.find(([n])=>n==='buildings.hole_offsets');
  if(extra&&extra[2][i+1]>extra[2][i]){const h=c.extra.find(([n])=>n==='buildings.hole_coords');for(let v=extra[2][i];v<extra[2][i+1];v++){const p=[h[2][2*v]+c.origin[0],h[2][2*v+1]+c.origin[1]];if(!inside(p,ring)&&!edge(p,ring))outside++;}}
  for(let j=0;j<i;j++){
   const other=doc.ringOf(c,'buildings',j),a=ring,b=other;
   if(a.some(p=>inside(p,b)&&!edge(p,b))||b.some(p=>inside(p,a)&&!edge(p,a))||
     a.some((p,k)=>b.some((q,m)=>cross(p,a[(k+1)%a.length],q,b[(m+1)%b.length]))))overlaps++;
  }
 }
}
out({buildings,outside,overlaps});
""")
    assert result['buildings'] > 100
    assert result['outside'] == 0
    assert result['overlaps'] == 0


def test_rich_blocks_get_courtyard_and_joined_houses():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const counts={estate:{court:0,hip:0,n:0},slum:{court:0,hip:0,n:0}};
for(const bytes of made.chunks.values()){
 const c=doc.decodeChunk(bytes);
 if(String(c.district||'').startsWith('shanty'))continue;
 const wards=c.enums['blocks.ward'],roofs=c.enums['buildings.roof'];
 const h=c.extra.find(([n])=>n==='buildings.hole_offsets');
 for(let i=0;i<c.buildings.count;i++){
  const lot=c.buildings.lot[i];if(lot>=c.lots.count)continue;
  const block=c.lots.block[lot],ward=block<c.blocks.count?wards[c.blocks.ward[block]]:null;
  const group=ward==='estate'||ward==='gentry'||ward==='manor'?'estate':ward==='slum'?'slum':null;
  if(!group)continue;
  const court=!!h&&h[2][i+1]>h[2][i];
  counts[group].n++;if(court)counts[group].court++;if(roofs[c.buildings.roof[i]]==='hip'&&!court)counts[group].hip++;
 }
}
out(counts);
""")
    assert result['estate']['n'] > 0 and result['slum']['n'] > 0
    assert result['estate']['court'] > 0
    assert (result['estate']['court'] + result['estate']['hip']) / result['estate']['n'] > (
        result['slum']['court'] + result['slum']['hip']) / result['slum']['n']


def test_roof_material_is_deterministic_and_follows_climate():
    result = run("""
const roll=async recipe=>{
 const made=await city.generateCity({version:1,recipe});
 const mats=[],roofs=[],holes=[];
 for(const bytes of made.chunks.values()){
  const c=doc.decodeChunk(bytes),m=c.enums['buildings.material'],r=c.enums['buildings.roof'],h=c.extra.find(([n])=>n==='buildings.hole_offsets');
  for(let i=0;i<c.buildings.count;i++){mats.push(m[c.buildings.material[i]]);roofs.push(r[c.buildings.roof[i]]);holes.push(!!h&&h[2][i+1]>h[2][i]);}
 }
 return {mats,roofs,holes};
};
const star=recipeFor(3000,{cityStyle:'star-fort'}),again=structuredClone(star);
const a=await roll(star),b=await roll(again);
const desert=recipeFor(3000,{cityStyle:'walled-medina'});desert.settlement.biome='desert';
const d=await roll(desert);
out({same:JSON.stringify(a)===JSON.stringify(b),starFlat:a.roofs.filter(r=>r==='flat').length,
 desertFlat:d.roofs.filter(r=>r==='flat').length,courtyards:d.holes.filter(Boolean).length,
 desertMaterials:[...new Set(d.mats)].filter(m=>m!=='default'),thatch:d.mats.includes('thatch')});
""")
    assert result['same'] is True
    assert result['desertFlat'] > 0 and result['courtyards'] > 0
    assert result['thatch'] is False
    assert 'plaster' in result['desertMaterials']


def test_canvas_ops_show_courtyards_as_holes():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const {loadDocView,opsForBox}=await import('./web/cartovox-city-tiles.js');
const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const {ops,lod}=opsForBox(view,[-300,-300,300,300],.2,'plan',{labels:false,relief:false});
const holes=ops.filter(op=>op.holes?.length);
out({lod,holes:holes.length,rings:holes[0]?.source?.rings?.length,hole:holes[0]?.holes?.[0]?.length});
""")
    assert result['lod'] == 'full'
    assert result['holes'] > 0
    assert result['rings'] == 1 and result['hole'] >= 3


def test_glb_draws_a_courtyard_as_an_open_hole():
    result = run("""
const glb=await import('./web/cartovox-city-glb.js');
const outer=[[0,0],[20,0],[20,14],[0,14]],hole=[[6,4],[14,4],[14,10],[6,10]];
const open=glb.buildingMesh(outer,0,9,'courtyard',{hole,ranges:[{cx:10,cy:2,w:20,d:4},{cx:10,cy:12,w:20,d:4},{cx:2,cy:7,w:4,d:6},{cx:18,cy:7,w:4,d:6}],angle:0});
const solid=glb.buildingMesh(outer,0,9,'gable',{});
const covers=(mesh,p)=>{
 for(const list of Object.values(mesh.tris))for(let k=0;k<list.length;k+=3){
  const a=list[k],b=list[k+1],c=list[k+2],A=[mesh.pos[3*a],mesh.pos[3*a+2]],B=[mesh.pos[3*b],mesh.pos[3*b+2]],C=[mesh.pos[3*c],mesh.pos[3*c+2]];
  const d1=(B[0]-A[0])*(p[1]-A[1])-(B[1]-A[1])*(p[0]-A[0]),d2=(C[0]-B[0])*(p[1]-B[1])-(C[1]-B[1])*(p[0]-B[0]),d3=(A[0]-C[0])*(p[1]-C[1])-(A[1]-C[1])*(p[0]-C[0]);
  if((d1>=0&&d2>=0&&d3>=0)||(d1<=0&&d2<=0&&d3<=0))return true;
 }
 return false;
};
out({openTriangles:Object.values(open.tris).reduce((s,x)=>s+x.length/3,0),openHole:covers(open,[10,7]),solidHole:covers(solid,[10,7])});
""")
    assert result['openTriangles'] > 0
    assert result['openHole'] is False
    assert result['solidHole'] is True


def test_district_overlap_checks_visit_only_nearby_accepted_footprints():
    result = run("""
const {keepSeparateBuildings, ringsOverlap} = await import('./web/cartovox-settlement-buildings.js');
const house = (x, y = 0) => ({ring: [[x,y],[x+10,y],[x+10,y+10],[x,y+10]]});
const rows = Array.from({length: 1000}, (_, i) => house(i * 40 - 20000));
rows.splice(1, 0, house(-19992, 2), house(-19984));
let checks = 0;
const kept = keepSeparateBuildings(rows, (a, b) => { checks++; return ringsOverlap(a, b); });
out({checks, correct: kept.length === 1001 && kept[0] === rows[0] && kept[1] === rows[2]});
""")
    assert result['correct']
    assert result['checks'] < 10

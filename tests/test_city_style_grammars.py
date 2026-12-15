"""CS-7. Measure the actual street ends and axes in the saved wards."""
import pytest

from city_node import run


@pytest.mark.parametrize("seed", [3, 17, 42])
def test_different_street_grammars_on_the_same_ground(seed):
    run("""
const {centroid,pointInRing}=await import('./web/cartovox-settlement-geom.js');
for(const cityStyle of ['star-fort','walled-medina','roman-castrum','castle-town','grid-capital']){
 const made=await city.generateCity(inputFor(8000,{cityStyle,seed:%d}));
 const edges=made.header.plan.arterials.edges;
 const degrees=new Map();
 let cardinal=0,total=0;
 for(const [id,bytes] of made.chunks){
  if(id==='arterials')continue;
  const c=doc.decodeChunk(bytes);
  for(const group of ['blocks','lots']){
   for(let i=0;i<c[group].count;i++){
    const centre=centroid(doc.ringOf(c,group,i));
    assert.ok(!made.header.plan.squares.some(q=>pointInRing(centre,q.ring)),cityStyle+' '+group);
   }
  }
  for(let i=0;i<c.streets.count;i++){
   const pts=doc.ringOf(c,'streets',i),a=pts[0],b=pts.at(-1);
   for(const p of [a,b])degrees.set(String(p),(degrees.get(String(p))||0)+1);
   const x=Math.abs(b[0]-a[0]),y=Math.abs(b[1]-a[1]);
   if(x+y>8){total++;if(Math.min(x,y)<.09*Math.max(x,y))cardinal++;}
  }
 }
 const length=(a,b)=>Math.hypot(b[0]-a[0],b[1]-a[1]);
 const closed=edges.filter(e=>e.kind==='ring'&&length(e.points[0],e.points.at(-1))<.1);
 const path=e=>e.points.slice(1).reduce((s,p,i)=>s+length(e.points[i],p),0);
 const spokes=edges.filter(e=>e.kind==='radial');
 if(cityStyle==='walled-medina'){
  const share=[...degrees.values()].filter(d=>d===1).length/degrees.size;
  assert.ok(share>.25,share);
  assert.ok(spokes.length>=2&&spokes.every(e=>path(e)>1.02*length(e.points[0],e.points.at(-1))));
 }else if(cityStyle==='roman-castrum'){
  assert.ok(cardinal/total>.94);
  assert.equal(spokes.length,4);
 }else if(cityStyle==='castle-town'){
  assert.equal(closed.filter(e=>path(e)>450).length,2);
 }else if(cityStyle==='star-fort'){
  assert.ok(edges.filter(e=>e.kind==='avenue'&&path(e)>90).length>=6);
 }else{
  assert.ok(closed.filter(e=>path(e)>100&&path(e)<250).length>=2);
  assert.ok(spokes.filter(e=>e.width>=16).reduce((n,e)=>n+path(e),0)>700);
 }
}
""" % seed)

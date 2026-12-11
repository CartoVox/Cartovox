"""Planned squares (CB1 Phase E): a paved square with no building or street through it."""
from city_node import run

STYLES = ['star-fort', 'walled-medina', 'castle-town', 'roman-castrum', 'grid-capital']
SEEDS = [3, 17, 42, 991, 20260914]


def test_no_building_or_street_centre_lies_in_a_planned_square():
    result = run("""
const styles=%s,seeds=%s,rows=[];
const inside=(p,r)=>{let odd=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
for(const style of styles)for(const seed of seeds){
 const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:style,seed})});
 const squares=made.header.plan.squares||[];
 let buildings=0,streets=0;
 for(const bytes of made.chunks.values()){
  const c=doc.decodeChunk(bytes);
  for(let i=0;i<c.buildings.count;i++){
   const ring=doc.ringOf(c,'buildings',i),p=[ring.reduce((s,q)=>s+q[0],0)/ring.length,ring.reduce((s,q)=>s+q[1],0)/ring.length];
   if(squares.some(s=>inside(p,s.ring)))buildings++;
  }
  for(let i=0;i<c.streets.count;i++){
   const ring=doc.ringOf(c,'streets',i);
   for(let k=1;k<ring.length;k++){const p=[(ring[k-1][0]+ring[k][0])/2,(ring[k-1][1]+ring[k][1])/2];if(squares.some(s=>inside(p,s.ring)))streets++;}
  }
 }
 rows.push({style,seed,squares:squares.length,buildings,streets});
}
out(rows);
""" % (STYLES, SEEDS))
    assert len(result) == len(STYLES) * len(SEEDS)
    for row in result:
        assert row['squares'] >= 1, row
        assert row['buildings'] == 0 and row['streets'] == 0, row


def test_as_grown_author_square_is_cleared_like_a_style_square():
    result = run("""
const recipe=recipeFor(3000,{});
const intent={eras:[],arterials:[],districts:[],walls:[],plazas:[{id:'p1',point:[30,0],size:70}],landmarks:[],terrainEdits:[]};
const made=await city.generateCity({version:1,recipe,intent});
const square=(made.header.plan.squares||[])[0];
const inside=(p,r)=>{let odd=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
let buildings=0,streets=0;
for(const bytes of made.chunks.values()){
 const c=doc.decodeChunk(bytes);
 for(let i=0;i<c.buildings.count;i++){const ring=doc.ringOf(c,'buildings',i),p=[ring.reduce((s,q)=>s+q[0],0)/ring.length,ring.reduce((s,q)=>s+q[1],0)/ring.length];if(inside(p,square.ring))buildings++;}
 for(let i=0;i<c.streets.count;i++){const ring=doc.ringOf(c,'streets',i);for(let k=1;k<ring.length;k++){const p=[(ring[k-1][0]+ring[k][0])/2,(ring[k-1][1]+ring[k][1])/2];if(inside(p,square.ring))streets++;}}
}
out({square:square.ring.length,buildings,streets});
""")
    assert result['square'] >= 3
    assert result['buildings'] == 0 and result['streets'] == 0

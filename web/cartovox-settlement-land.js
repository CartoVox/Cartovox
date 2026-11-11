/* SPDX-License-Identifier: MIT. Atlas countryside planning assumptions and accounting. */
import {mix, artworkUse} from './cartovox-settlement-art.js';
import * as Det from './cartovox-settlement-math.js';
export const polygonArea=points=>Math.abs(points.reduce((n,p,i)=>{const q=points[(i+1)%points.length];return n+p[0]*q[1]-q[0]*p[1];},0))/2;
/* The area covered by a set of simple polygons, shared ground counted once.
   Exact: the plane is cut into vertical slabs at every vertex and every
   crossing of two edges, and inside a slab the union's height changes
   linearly, so its value at the slab's middle times the slab's width is the
   slab's area. Hand-edited fields can overlap; drawn ones do not, and then
   this equals the plain sum to the last bit because the caller keeps it. */
export function unionArea(polygons){
 const edges=[];
 for(const ring of polygons){for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length];if(a[0]!==b[0])edges.push([a,b]);}}
 const xs=new Set();for(const ring of polygons)for(const p of ring)xs.add(p[0]);
 for(let i=0;i<edges.length;i++){const [a,b]=edges[i];
  for(let j=i+1;j<edges.length;j++){const [c,d]=edges[j];
   const den=(b[0]-a[0])*(d[1]-c[1])-(b[1]-a[1])*(d[0]-c[0]);if(!den)continue;
   const t=((c[0]-a[0])*(d[1]-c[1])-(c[1]-a[1])*(d[0]-c[0]))/den,u=((c[0]-a[0])*(b[1]-a[1])-(c[1]-a[1])*(b[0]-a[0]))/den;
   if(t>0&&t<1&&u>0&&u<1)xs.add(a[0]+t*(b[0]-a[0]));}}
 const cuts=[...xs].sort((p,q)=>p-q);let area=0;
 for(let k=0;k+1<cuts.length;k++){
  const x0=cuts[k],x1=cuts[k+1];if(x1-x0<=0)continue;const x=(x0+x1)/2,spans=[];
  for(const ring of polygons){const ys=[];
   for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length];
    if((a[0]<=x&&b[0]>x)||(b[0]<=x&&a[0]>x))ys.push(a[1]+(x-a[0])*(b[1]-a[1])/(b[0]-a[0]));}
   ys.sort((p,q)=>p-q);for(let i=0;i+1<ys.length;i+=2)spans.push([ys[i],ys[i+1]]);}
  spans.sort((p,q)=>p[0]-q[0]);let covered=0,lo=-Infinity,hi=-Infinity;
  for(const [a,b] of spans){if(a>hi){if(hi>lo)covered+=hi-lo;lo=a;hi=b;}else if(b>hi)hi=b;}
  if(hi>lo)covered+=hi-lo;area+=covered*(x1-x0);
 }
 return area;
}
export function landPlan(recipe){
 const biome=recipe.skin?.biomes?.[recipe.svg?.skinBiome||recipe.settlement.biome]?.base||recipe.villageTheme||recipe.settlement.biome||'temperate';
 const suitability=recipe.worldContext?.design?.farm_fraction??({desert:.12,tundra:.1,steppe:.45,tropical:.7,coastal:.6}[biome]??.7);
 const forest=recipe.worldContext?.design?.forest_fraction??({desert:.03,tundra:.12,steppe:.09,tropical:.85,coastal:.5}[biome]??.65);
 // These are explicit art-direction assumptions, not a measured food simulation.
 const hectaresPerPerson=recipe.agriculture?.hectaresPerPerson??.6,localShare=recipe.agriculture?.localShare??1;
 const productivity=.35+.65*suitability,requiredHa=recipe.settlement.population*hectaresPerPerson*localShare/productivity;
 return {biome,suitability,forest,hectaresPerPerson,localShare,productivity,requiredHa};
}
export function agricultureReport(recipe,features){
 const plan=landPlan(recipe),fields=features.filter(f=>f.properties.kind==='field'&&!f.properties.hidden&&f.geometry.type==='Polygon');
 const gross=fields.reduce((n,f)=>n+polygonArea(f.geometry.coordinates[0])/10000,0);
 // Ground two hand-edited fields share is farmed once. Only a real overlap
 // changes the figure; touching or separate fields keep the plain sum.
 const union=fields.length>1?unionArea(fields.map(f=>f.geometry.coordinates[0]))/10000:gross;
 const overlap=gross-union>gross*1e-9?gross-union:0,hectares=overlap?union:gross;
 const supported=Math.floor(hectares*plan.productivity/plan.hectaresPerPerson),population=recipe.settlement.population;
 return {model:'illustrative-land-budget-v1',population,local_share:plan.localShare,hectares_per_person:plan.hectaresPerPerson,productivity:plan.productivity,required_hectares:plan.requiredHa,drawn_hectares:hectares,gross_field_hectares:gross,overlapping_hectares:overlap,estimated_supported_people:supported,regional_supply_people:Math.max(0,population-supported),target_met:hectares>=plan.requiredHa,drawn_fraction_of_catchment:plan.requiredHa>0?Math.min(1,hectares/plan.requiredHa):1,beyond_sheet_hectares:Math.max(0,plan.requiredHa-hectares),scope:'The sheet draws the working fringe belt around the settlement. Hectares beyond it are counted in required_hectares but not drawn.',plots:fields.length,assumptions:'Gross visible field area in local metres. Default 0.6 hectares per person at full productivity; world suitability adjusts productivity. Annual land budget, not measured yields, diet, livestock, water rights or seasonal harvest. Where hand-edited fields overlap, the shared ground is counted once.'};
}
export function woodlandDefinitions(p,symbols,prefix='cartovox-art'){
 const forest=mix(p.land,p.ink,.24),items=[];
 for(const asset of ['oak','pine','palm','acacia','birch']){
  const uses=[],centres=[];let seed=172991;
  const random=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296;};
  for(let trial=0;trial<1200&&centres.length<130;trial++){
   const x=10+random()*220,y=10+random()*220,size=16+random()*12,angle=random()*Math.PI*2;
   if(centres.some(p=>Det.hypot(p[0]-x,p[1]-y)<13))continue;centres.push([x,y]);
   const c=Det.cos(angle)*size/64,s=Det.sin(angle)*size/64;uses.push(artworkUse(asset,centres.length%3,[c,s,-s,c,x,y],prefix));
  }
  items.push(`<pattern id="cartovox-wood-${asset}" patternUnits="userSpaceOnUse" width="240" height="240"><rect width="240" height="240" fill="${forest}"/>${symbols?uses.join(''):''}</pattern>`);
 }
 return items.join('');
}

/* SPDX-License-Identifier: MIT. Atlas countryside planning assumptions and accounting. */
import {mix, artworkUse} from './cartovox-settlement-art.js';
export const polygonArea=points=>Math.abs(points.reduce((n,p,i)=>{const q=points[(i+1)%points.length];return n+p[0]*q[1]-q[0]*p[1];},0))/2;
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
 const hectares=fields.reduce((n,f)=>n+polygonArea(f.geometry.coordinates[0])/10000,0),supported=Math.floor(hectares*plan.productivity/plan.hectaresPerPerson),population=recipe.settlement.population;
 return {model:'illustrative-land-budget-v1',population,local_share:plan.localShare,hectares_per_person:plan.hectaresPerPerson,productivity:plan.productivity,required_hectares:plan.requiredHa,drawn_hectares:hectares,estimated_supported_people:supported,regional_supply_people:Math.max(0,population-supported),target_met:hectares>=plan.requiredHa,drawn_fraction_of_catchment:plan.requiredHa>0?Math.min(1,hectares/plan.requiredHa):1,beyond_sheet_hectares:Math.max(0,plan.requiredHa-hectares),scope:'The sheet draws the working fringe belt around the settlement. Hectares beyond it are counted in required_hectares but not drawn.',plots:fields.length,assumptions:'Gross visible field area in local metres. Default 0.6 hectares per person at full productivity; world suitability adjusts productivity. Annual land budget, not measured yields, diet, livestock, water rights or seasonal harvest. Hand-edited overlapping fields are counted separately.'};
}
export function woodlandDefinitions(p,symbols,prefix='cartovox-art'){
 const forest=mix(p.land,p.ink,.24),items=[];
 for(const asset of ['oak','pine','palm','acacia','birch']){
  const uses=[],centres=[];let seed=172991;
  const random=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296;};
  for(let trial=0;trial<1200&&centres.length<130;trial++){
   const x=10+random()*220,y=10+random()*220,size=16+random()*12,angle=random()*Math.PI*2;
   if(centres.some(p=>Math.hypot(p[0]-x,p[1]-y)<13))continue;centres.push([x,y]);
   const c=Math.cos(angle)*size/64,s=Math.sin(angle)*size/64;uses.push(artworkUse(asset,centres.length%3,[c,s,-s,c,x,y],prefix));
  }
  items.push(`<pattern id="cartovox-wood-${asset}" patternUnits="userSpaceOnUse" width="240" height="240"><rect width="240" height="240" fill="${forest}"/>${symbols?uses.join(''):''}</pattern>`);
 }
 return items.join('');
}

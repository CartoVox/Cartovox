/* SPDX-License-Identifier: MIT
 * Give an earlier plan purposes on open. The worker uses only the streets,
 * blocks and lots in the save. No regeneration and no write on open. */
import {decodeChunk,encodeChunk,ringOf,sha256Hex} from './cartovox-city-doc.js';
import {centroid} from './cartovox-settlement-geom.js';
import {apportionServices,assignUses} from './cartovox-city-purpose.js';
import {tradeBuildings} from './cartovox-city-gazetteer.js';
import {useColumns} from './cartovox-city-premises.js';

export async function upgradeUses({header,chunks,names,water}){
 const districts=header.plan.districts.filter(d=>d.counts.buildings).map(d=>{
  const [x0,y0,x1,y1]=d.bbox;
  return {...d,centre:[(x0+x1)/2,(y0+y1)/2],people:d.people??header.population.placed};
 });
 const river=water.find(r=>r.kind==='river')?.centreline;
 const flow=river?.length?[river.at(-1)[0]-river[0][0],river.at(-1)[1]-river[0][1]]:null;
 const market=districts.find(d=>d.type==='market')?.centre||[0,0];
 apportionServices(districts,{recipe:header.recipe,market,gates:[],flow});
 const upgraded=[];
 for(const d of districts){
  const raw=chunks.get(d.id);
  if(!raw)continue;
  const chunk=decodeChunk(raw);
  if(useColumns(chunk))continue;
  const prior=tradeBuildings(chunk),b=chunk.blocks;
  const blocks=Array.from({length:b.count},(_,i)=>({
   centroid:centroid(ringOf(chunk,'blocks',i)),ward:chunk.enums['blocks.ward'][b.ward[i]]
  }));
  const lots=Array.from(chunk.lots.flags,f=>f&1?{frontage:{street:{cls:3}}}:null);
  const spec={...d,boundary:true,recipe:header.recipe,water:water.map(w=>w.polygon).filter(Boolean)};
  assignUses(chunk,{spec,town:{blocks,lots},streets:[],people:d.people});
  const c=useColumns(chunk);
  // An old sign or keeper already belongs to its premises. Keep it there.
  for(const {id,index,kind,trade} of prior){
   if(!names[id+':sign']&&!names[id+':keeper']&&!names[id])continue;
   c.use[index]=c.roles.indexOf(kind==='guild'?'guildhall':kind);
   c.trade[index]=Math.max(0,c.jobs.indexOf(trade));
   c.flags[index]=4;
  }
  const bytes=encodeChunk(chunk);
  upgraded.push({id:d.id,bytes,sha256:await sha256Hex(bytes)});
 }
 return upgraded;
}

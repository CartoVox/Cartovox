/* SPDX-License-Identifier: MIT
 * Purpose edits travel with the same place as signs and keepers. */
import {chunkPeople} from './cartovox-city-plots.js';
import {buildingPlace,decodeChunk,encodeChunk,sha256Hex,followPlaces} from './cartovox-city-doc.js';

export function useColumns(chunk){
 const get=name=>chunk.extra.find(([k])=>k==='buildings.'+name)?.[2];
 const use=get('use');
 if(!use)return null;
 return {use,trade:get('trade'),people:get('people'),flags:get('use_flags'),
  roles:chunk.enums['buildings.use'],jobs:chunk.enums['buildings.trade']};
}

function write(chunk,i,row){
 const c=useColumns(chunk);
 if(!c||!c.trade||!c.flags)return;
 const code=(table,value)=>{
  const n=table.indexOf(value);
  return n<0?table.push(value)-1:n;
 };
 const vacant=['empty','ruin'].includes(row.use);
 c.use[i]=code(c.roles,row.use);
 c.trade[i]=code(c.jobs,row.trade||'');
 c.flags[i]=(c.flags[i]&2)|1|(vacant?8:0);
 if(vacant&&c.people)c.people[i]=0;
}

export async function editUse(header,chunk,i,{use,trade=null}){
 const api=globalThis.CartoVoxCityUses;
 await api.ready();
 const {anchor,at}=buildingPlace(chunk,i);
 const buildings=header.author?.buildings||{};
 const row={...buildings[anchor],at,use,trade};
 api.validateBuildings({[anchor]:row});
 write(chunk,i,row);
 api.validateChunk(chunk);
 header.author={...header.author,buildings:{...buildings,[anchor]:row}};
}

// followPlaces resolves containment, then a six-metre search. Use its
// actual matches, never a separate nearest-neighbour pass over the city.
export async function followPremises(before,after,districts){
 const edits=new Map();
 followPlaces(before,after,districts,(district,index,row)=>{
  if(!row.use)return;
  if(!edits.has(district))edits.set(district,decodeChunk(after.chunks.get(district)));
  write(edits.get(district),index,row);
 });
 for(const [id,chunk] of edits){
  const raw=encodeChunk(chunk),entry=after.header.plan.districts.find(d=>d.id===id);
  entry.sha256=await sha256Hex(raw);
  entry.bytes=raw.byteLength;
  entry.people=chunkPeople(chunk)??entry.people;
  after.chunks.set(id,raw);
 }
 if(edits.size){
  const h=after.header;
  const residents=h.plan.districts.reduce((n,d)=>n+(d.people||0),0);
  h.stats.people=h.population.placed=Math.min(residents,h.population.target);
 }
}

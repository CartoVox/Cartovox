/* SPDX-License-Identifier: MIT
 * Bind a town's roster to its actual buildings, before the name forge.
 * The address order matches world/city_services.py. */
import {decodeChunk,featureId} from './cartovox-city-doc.js';

const bindings=new WeakMap();
export function boundServices(doc){
 const roster=doc.header.recipe.worldContext?.town_roster;
 const names={},byFeature=new Map(),result={names,byFeature};
 if(!roster)return result;
 const seen=bindings.get(doc.chunks);
 if(seen?.roster===roster)return seen.result;
 const places={inn:[],smith:[],temple:[],guildhall:[]};
 for(const [district,raw] of doc.chunks){
  const c=decodeChunk(raw),b=c.buildings;
  const col=k=>c.extra.find(([key])=>key==='buildings.'+k)?.[2];
  const use=col('use'),trade=col('trade'),anchor=col('anchor');
  if(!use||!anchor)continue;
  const uses=c.enums['buildings.use'],trades=c.enums['buildings.trade'];
  for(let i=0;i<b.count;i++){
   const key=trade&&trades[trade[i]]==='smith'?'smith':uses[use[i]];
   if(Object.hasOwn(places,key))places[key].push({anchor:anchor[i],id:featureId(district,'buildings',b.serial[i])});
  }
 }
 const temples=roster.services?.find(r=>r.kind==='temples')?.names;
 const signs={inn:roster.inns,smith:roster.smithies,temple:temples,guildhall:roster.guilds};
 const jobs={inn:'innkeeper',smith:'smith',temple:'priest'};
 for(const [kind,list] of Object.entries(places)){
  const staff=(roster.notables||[]).filter(row=>jobs[kind]&&row.trade===jobs[kind]);
  list.sort((a,b)=>a.anchor-b.anchor||(a.id<b.id?-1:a.id>b.id?1:0));
  for(let i=0;i<list.length;i++){
   const {id,anchor}=list[i],record=signs[kind]?.[i];
   const name=typeof record==='string'?record:record?.name;
   const keeper=record?.keeper||staff[i]?.name;
   if(name)names[kind==='inn'?id+':sign':id]=name;
   if(keeper)names[id+':keeper']=keeper;
   if(name||keeper)byFeature.set(id,{kind,name,keeper,index:i,anchor});
  }
 }
 bindings.set(doc.chunks,{result,roster});
 return result;
}

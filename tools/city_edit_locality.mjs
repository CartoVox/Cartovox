#!/usr/bin/env node
/* SPDX-License-Identifier: MIT
 * node tools/city_edit_locality.mjs [population ...] [--seed N] [--only add-landmark]
 * Each edit starts from the same plan. Delete removes the just-added cathedral.
 */
import {pathToFileURL} from 'node:url';
import {generateCity} from '../web/cartovox-city.js';
import {apply} from '../web/cartovox-city-commands.js';
import {decodeChunk,featureId,ringOf} from '../web/cartovox-city-doc.js';
import {centroid} from '../web/cartovox-settlement-geom.js';
import '../web/cartovox-city-uses.js';

function inventory(doc){
 const buildings=new Map(),anchors=new Map();
 let nearest,dist=Infinity,streets=0;
 for(const [district,bytes] of doc.chunks){
  const chunk=decodeChunk(bytes),table=chunk.buildings;
  streets+=chunk.streets.count;
  for(let i=0;i<table.count;i++){
   const point=centroid(ringOf(chunk,'buildings',i)),[x,y]=point,d=x*x+y*y;
   if(d<dist){dist=d;nearest={point,district};}
   const key=CartoVoxCityUses.anchor(point);
   buildings.set(featureId(district,'buildings',table.serial[i]),key);
   anchors.set(key,(anchors.get(key)||0)+1);
  }
 }
 return {buildings,anchors,streets,nearest};
}

export async function measure(population,water='none',{seed=42,only}={}){
 const recipe={version:1,engine:'auto',seed,settlement:{name:'Bench',population,temple:true,plaza:true}};
 if(water!=='none')recipe.waterSystem={version:1,basis:'authored',surface:water,bearingDeg:30,riverWidthM:water==='river'?60:8};
 const base=await generateCity({version:1,recipe}),initial=inventory(base);
 const {point,district}=initial.nearest,[x,y]=point;
 const commands=[
  {type:'add-landmark',point,kind:'cathedral',id:'audit'},
  {type:'add-plaza',point,size:44},
  {type:'paint-district',polygon:[[-65,-50],[65,-50],[65,50],[-65,50]].map(([a,b])=>[x+a,y+b]),district_type:'park'},
  {type:'set-district',district,district_type:'park'},
  {type:'draw-arterial',points:[[x-90,y-30],[x+90,y+30]]},
  {type:'add-wall',era:base.header.plan.eras?.[0]?.id},
  {type:'delete',id:'audit'}
 ];
 const rows=[];
 let church;
 for(const command of commands){
  const edit=command.type;
  if(only&&edit!==only)continue;
  const doc=edit==='delete'?church||(await apply(base,commands[0])).doc:base;
  const before=doc===base?initial:inventory(doc);
  const start=performance.now();
  const {doc:next,inverse,patch}=await apply(doc,command);
  const ms=Math.round(performance.now()-start);
  if(edit==='add-landmark')church=next;
  const after=inventory(next),undo=(await apply(next,inverse)).doc;
  const restored=undo.chunks.size===doc.chunks.size&&[...doc.chunks].every(([id,bytes])=>
   undo.chunks.has(id)&&Buffer.from(bytes).equals(undo.chunks.get(id)));
  let ids=0,anchors=0,same=0;
  for(const [id,key] of before.buildings){
   if(after.buildings.has(id))ids++;
   if(after.buildings.get(id)===key)same++;
  }
  for(const [key,n] of before.anchors)anchors+=Math.min(n,after.anchors.get(key)||0);
  const share=n=>+(n/before.buildings.size).toFixed(4);
  const prior=new Set((doc.header.plan.walls||[]).map(w=>w.id));
  rows.push({population,water,seed,edit,before:before.streets,after:after.streets,ids:share(ids),anchors:share(anchors),same:share(same),
   walls:(next.header.plan.walls||[]).filter(w=>!prior.has(w.id)).length,changed:patch.districts.length,ms,restored});
 }
 return rows;
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 const args=process.argv.slice(2),opt=k=>args.includes(k)?args[args.indexOf(k)+1]:undefined;
 const sizes=args.filter((s,i)=>/^\d+$/.test(s)&&args[i-1]!=='--seed').map(Number);
 for(const size of sizes.length?sizes:[3000,8000,30000,60000]){
  for(const water of ['none','river','coast']){
   for(const row of await measure(size,water,{only:opt('--only'),seed:Number(opt('--seed')??42)}))console.log(JSON.stringify(row));
  }
 }
}

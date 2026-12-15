#!/usr/bin/env node
/* SPDX-License-Identifier: MIT
 * Measure the saved fabric rather than the planner's intended coverage.
 * node tools/city_fabric_stats.mjs [population ...] [style ...] [--seeds 1,2,3]
 * One JSON line per city. No arguments runs all six styles at all four sizes.
 */
import {pathToFileURL} from 'node:url';
import {generateCity} from '../web/cartovox-city.js';
import {decodeChunk} from '../web/cartovox-city-doc.js';
import {CITY_STYLE_IDS} from '../web/cartovox-city-styles.js';

function area(table,i){
 const {offsets,coords}=table;
 let twice=0;
 for(let k=offsets[i],j=offsets[i+1]-1;k<offsets[i+1];j=k++){
  twice+=coords[2*j]*coords[2*k+1]-coords[2*k]*coords[2*j+1];
 }
 return Math.abs(twice)/2;
}

function bucket(){
 return {blocks:0,area:0,built:0,lots:0,filled:0,buildings:0,kinds:{}};
}

export function fabricStats(doc){
 const all=bucket(),wards={},eras={},districts={},rows={},kinds={},uses={},trades={};
 let unplotted=0;
 for(const district of doc.header.plan.districts){
  const c=decodeChunk(doc.chunks.get(district.id));
  const {blocks,lots,buildings:b}=c,era=district.era??'unphased';
  const extras=new Map(c.extra.map(([name,,column])=>[name,column]));
  const use=extras.get('buildings.use'),trade=extras.get('buildings.trade');
  const holes={offsets:extras.get('buildings.hole_offsets'),coords:extras.get('buildings.hole_coords')};
  const groups=[];
  for(let i=0;i<blocks.count;i++){
   const ward=c.enums['blocks.ward'][blocks.ward[i]];
   const group=[all,wards[ward]??=bucket(),eras[era]??=bucket(),districts[district.type]??=bucket(),
    rows[era+'/'+ward]??=bucket()];
   groups.push(group);
   const a=area(blocks,i);
   for(const g of group){g.blocks++;g.area+=a;}
  }
  const used=new Uint8Array(lots.count);
  for(let i=0;i<b.count;i++){
   const kind=c.enums['buildings.kind'][b.kind[i]],lot=b.lot[i],group=groups[lots.block[lot]];
   kinds[kind]=(kinds[kind]||0)+1;
   const role=use&&c.enums['buildings.use'][use[i]],job=trade&&c.enums['buildings.trade'][trade[i]];
   if(role)uses[role]=(uses[role]||0)+1;
   if(job)trades[job]=(trades[job]||0)+1;
   // Detached landmarks, walls and stalls have no block to charge.
   if(!group){unplotted++;continue;}
   used[lot]=1;
   const a=area(b,i)-(holes.offsets?area(holes,i):0);
   for(const g of group){
    g.built+=a;g.buildings++;g.kinds[kind]=(g.kinds[kind]||0)+1;
   }
  }
  for(let i=0;i<lots.count;i++){
   for(const g of groups[lots.block[i]]||[]){g.lots++;g.filled+=used[i];}
  }
 }
 for(const g of [all,...Object.values(wards),...Object.values(eras),...Object.values(districts),...Object.values(rows)]){
  g.coverage=g.area?g.built/g.area:null;
  g.lotFill=g.lots?g.filled/g.lots:null;
 }
 return {all,wards,eras,districts,rows,kinds,uses,trades,unplotted};
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 const args=process.argv.slice(2),at=args.indexOf('--seeds');
 const seeds=at<0?[42]:args.splice(at,2)[1]?.split(',').map(Number);
 const sizes=args.filter(arg=>/^\d+$/.test(arg)).map(Number);
 const styles=args.filter(arg=>!/^\d+$/.test(arg));
 if(!seeds?.every(Number.isSafeInteger)||!styles.every(s=>CITY_STYLE_IDS.includes(s)))throw Error('Invalid seeds or city styles');
 for(const population of sizes.length?sizes:[3000,8000,60000,1000000]){
  for(const style of styles.length?styles:CITY_STYLE_IDS){
   for(const seed of seeds){
    const recipe={version:1,engine:'auto',seed,settlement:{name:'Bench',population,temple:true,plaza:true}};
    if(style!=='as-grown')recipe.cityStyle=style;
    const doc=await generateCity({version:1,recipe});
    console.log(JSON.stringify({population,style,seed,fillMs:doc.report.timings_ms.fill,...fabricStats(doc)}));
   }
  }
 }
}

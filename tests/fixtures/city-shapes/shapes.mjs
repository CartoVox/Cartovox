// SPDX-License-Identifier: MIT
// The city shape suite (docs/design/city-builder-v15.md §4, §8): each fixture JSON here
// draws one terrain shape as author terrain edits on a flat field, and names its pass
// rules. This module builds a fixture's field and checks the rules the field itself
// can answer; `checkFootprint` takes any footprint mask (a stand-in today, the
// engine's footprint once it lands) and checks the footprint rules.
//
//   const shapes=await import('./tests/fixtures/city-shapes/shapes.mjs');
//   const fixture=shapes.load('peninsula'), field=shapes.field(fixture);
//   shapes.checkField(fixture,field);                    // field rules
//   shapes.checkFootprint(fixture,field,mask,{people});  // footprint rules
import {readFileSync,readdirSync} from 'node:fs';
import {dirname,join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {flatField,scanRing,travelField,siteForm} from '../../../web/cartovox-city-terrain.js';
import {applyTerrainEdits,cleanTerrainEdit} from '../../../web/cartovox-city-terrain-edit.js';
import {landmasses,bridgeSites,shoreSegments,harbourSites} from '../../../web/cartovox-city-water.js';

const HERE=dirname(fileURLToPath(import.meta.url));
/** People per square kilometre of built ground the stand-in footprint assumes (§1.3). */
export const STAND_IN_DENSITY=25000;

export function names(){return readdirSync(HERE).filter(f=>f.endsWith('.json')).map(f=>f.slice(0,-5)).sort();}
export function load(name){return JSON.parse(readFileSync(join(HERE,name+'.json'),'utf8'));}

/** The fixture's field: a flat field at its ground height with its edits applied. */
export function field(fixture,{cellM=null}={}){
 const base=flatField({extent:fixture.extent,cellM:cellM??fixture.cell_m,heightM:fixture.ground_m});
 return applyTerrainEdits(base,fixture.edits);
}

/** The drawn water, replayed exactly at every cell centre (the IoU reference). */
export function drawnWater(fixture,f){
 const {cols,rows,cellM}=f,[ox,oy]=f.origin,mask=new Uint8Array(cols*rows);
 for(const raw of fixture.edits){
  const e=cleanTerrainEdit(raw);
  if(e.op==='water'||e.op==='land'){
   const inside=scanRing(e.polygon,cols,rows,ox,oy,cellM);
   for(let i=0;i<mask.length;i++)if(inside[i])mask[i]=e.op==='water'?1:0;
  }else if(e.op==='river'||e.op==='canal'){
   const half=e.width_m/2;
   for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
    const p=[ox+(c+.5)*cellM,oy+(r+.5)*cellM];
    for(let k=1;k<e.line.length;k++){
     const a=e.line[k-1],b=e.line[k],dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));
     if(Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)<=half){mask[r*cols+c]=1;break;}
    }
   }
  }
 }
 return mask;
}

export function iou(a,b){let i=0,u=0;for(let k=0;k<a.length;k++){const x=a[k]>0,y=b[k]>0;if(x&&y)i++;if(x||y)u++;}return u?i/u:1;}

/**
 * A stand-in footprint until the engine's lands: buildable cells taken in order of
 * travel cost from the centre (bridges offered by bridgeSites) until they hold
 * `people` at STAND_IN_DENSITY. Uint8Array over the field's cells.
 */
export function standInFootprint(f,centre,people,{density=STAND_IN_DENSITY,bridges=null}={}){
 const sites=bridges??bridgeSites(f);
 const travel=travelField(f,[centre],{bridges:sites});
 const build=f.buildableGrid(),cells=[];
 for(let i=0;i<travel.length;i++)if(build[i]&&Number.isFinite(travel[i]))cells.push(i);
 cells.sort((a,b)=>travel[a]-travel[b]);
 const want=Math.ceil(people/density*1e6/(f.cellM*f.cellM)),mask=new Uint8Array(travel.length);
 for(let k=0;k<Math.min(want,cells.length);k++)mask[cells[k]]=1;
 return {mask,cells:Math.min(want,cells.length),wanted:want,bridges:sites,
  reach_m:cells.length?travel[cells[Math.min(want,cells.length)-1]]:0};
}

function regionMask(f,ring){return scanRing(ring,f.cols,f.rows,f.origin[0],f.origin[1],f.cellM);}
function count(mask,also=null){let n=0;for(let i=0;i<mask.length;i++)if(mask[i]&&(!also||also[i]))n++;return n;}
const ha=(cells,f)=>cells*f.cellM*f.cellM/1e4;
function inMask(f,mask,p){const c=f.cellOf(p);return !!c&&!!mask[c[1]*f.cols+c[0]];}
function nearMask(f,mask,p,reach){
 for(let dy=-reach;dy<=reach;dy+=f.cellM)for(let dx=-reach;dx<=reach;dx+=f.cellM)if(inMask(f,mask,[p[0]+dx,p[1]+dy]))return true;
 return false;
}

/**
 * The rules a field answers on its own, per fixture: returns {metrics, failures}.
 * Always: the drawn water's IoU against the field's wet cells (≥ 0.995, §4).
 */
export function checkField(fixture,f){
 const metrics={},failures=[];
 const wet=f.waterGrid(),fieldWet=Uint8Array.from(wet,v=>v>=0?1:0);
 metrics.authored_water_iou=iou(fieldWet,drawnWater(fixture,f));
 if(metrics.authored_water_iou<.995)failures.push(`authored water IoU ${metrics.authored_water_iou.toFixed(4)} < 0.995`);
 const rules=fixture.checks.field,{pieces}=landmasses(f);
 if(rules.site_form||rules.site_form_not){
  const form=siteForm(f,fixture.centre,{radius:500});
  metrics.site_form=form.form;metrics.site_relief_m=form.relief_m;
  if(rules.site_form&&form.form!==rules.site_form)failures.push(`site form ${form.form}, not ${rules.site_form}`);
  if(rules.site_form_not?.includes(form.form))failures.push(`site form ${form.form}`);
 }
 if(rules.relief_min_m!==undefined){
  let lo=Infinity,hi=-Infinity;for(const v of f.height){if(v<lo)lo=v;if(v>hi)hi=v;}
  metrics.relief_m=(hi-lo)/10;
  if(metrics.relief_m<rules.relief_min_m)failures.push(`relief ${metrics.relief_m} m`);
 }
 if(rules.steep_wall_share_min!==undefined){
  const slope=f.slopeGrid();let steep=0;for(const s of slope)if(s>.35)steep++;
  metrics.steep_share=steep/slope.length;
  if(metrics.steep_share<rules.steep_wall_share_min)failures.push(`steep share ${metrics.steep_share.toFixed(3)}`);
 }
 if(rules.islands_min_ha!==undefined||rules.landmasses_min!==undefined){
  metrics.landmasses=pieces.filter(p=>p.buildable_m2>=1e4).length;
  if(rules.landmasses_min!==undefined&&metrics.landmasses<rules.landmasses_min)failures.push(`${metrics.landmasses} landmasses`);
 }
 if(rules.every_island_bridged){
  const sites=bridgeSites(f),big=pieces.filter(p=>p.buildable_m2>=rules.islands_min_ha*1e4);
  const linked=new Set(sites.flatMap(s=>s.landmasses[0]!==s.landmasses[1]?s.landmasses:[]));
  metrics.islands=big.length;metrics.islands_bridgeable=big.filter(p=>linked.has(p.id)).length;metrics.bridge_sites=sites.length;
  if(metrics.islands_bridgeable<metrics.islands)failures.push(`${metrics.islands-metrics.islands_bridgeable} islands without a bridge site`);
 }
 if(rules.bridges_on_rivers){
  const sites=bridgeSites(f);
  for(const name of rules.bridges_on_rivers){
   const ids=new Set(f.water.filter(b=>b.name===name).map(b=>b.id));
   const n=sites.filter(s=>ids.has(s.body)).length;
   metrics[`bridges_${name}`]=n;
   if(!n)failures.push(`no bridge site on ${name}`);
  }
 }
 if(rules.bay_frontable_share_min!==undefined){
  const bay=regionMask(f,fixture.regions.bay);let front=0,total=0;
  for(const seg of shoreSegments(f))for(let i=1;i<seg.points.length;i++){
   const p=seg.points[i];if(!inMask(f,bay,p)||p[1]>1990)continue;
   const len=Math.hypot(p[0]-seg.points[i-1][0],p[1]-seg.points[i-1][1]);total+=len;if(seg.cls==='quay'||seg.cls==='beach')front+=len;
  }
  metrics.bay_shore_m=Math.round(total);metrics.bay_frontable_share=total?front/total:0;
  if(metrics.bay_frontable_share<rules.bay_frontable_share_min)failures.push(`bay frontable share ${metrics.bay_frontable_share.toFixed(3)}`);
 }
 if(rules.harbour_in_bay){
  const bay=regionMask(f,fixture.regions.bay),sites=harbourSites(f,{count:6});
  metrics.harbours_in_bay=sites.filter(s=>inMask(f,bay,s.water)).length;
  metrics.best_harbour_shelter=sites[0]?.shelter??0;
  if(!metrics.harbours_in_bay)failures.push('no harbour site in the bay');
 }
 if(rules.harbours_min!==undefined){
  metrics.harbours=harbourSites(f,{count:6}).length;
  if(metrics.harbours<rules.harbours_min)failures.push(`${metrics.harbours} harbour sites`);
 }
 if(rules.cliff_cuts_travel){
  metrics.cliffs=f.cliffs.length;
  metrics.cost_over_cliff=f.cost(fixture.centre,[fixture.centre[0],520]);
  if(Number.isFinite(metrics.cost_over_cliff))failures.push('a road crosses the cliff');
 }
 if(rules.harbour_below_cliff){
  const sites=harbourSites(f,{count:4});
  metrics.harbours_below_cliff=sites.filter(s=>s.water[1]>300).length;
  if(!metrics.harbours_below_cliff)failures.push('no harbour below the cliff');
 }
 if(rules.causeway_max_span_m!==undefined){
  const sites=bridgeSites(f,{maxSpan:rules.causeway_max_span_m,kinds:['lake']});
  const island=regionMask(f,fixture.regions.island),{labels}=landmasses(f);
  const ids=new Set();for(let i=0;i<island.length;i++)if(island[i]&&labels[i]>=0)ids.add(labels[i]);
  const causeways=sites.filter(s=>s.landmasses[0]!==s.landmasses[1]&&(ids.has(s.landmasses[0])||ids.has(s.landmasses[1])));
  metrics.causeways=causeways.length;metrics.causeway_span_m=causeways[0]?.span??null;
  if(!causeways.length)failures.push('no causeway site to the island');
 }
 return {metrics,failures};
}

/**
 * The footprint rules for `mask` (Uint8Array over the field's cells, 1 inside the
 * city): returns {metrics, failures}. Rules the footprint alone cannot answer
 * (buildings on the spit, bridges built, quays drawn) stay with the engine and are
 * listed in the fixture's `checks.engine`.
 */
export function checkFootprint(fixture,f,mask,{people,bridges=null}={}){
 const metrics={footprint_ha:ha(count(mask),f)},failures=[],rules=fixture.checks.field,build=f.buildableGrid();
 if(rules.stand_in_on_spit_share){
  const spit=regionMask(f,fixture.regions.spit),capacity=ha(count(spit,build),f),need=people/STAND_IN_DENSITY*100;
  metrics.spit_capacity_ha=Math.round(capacity);metrics.need_ha=Math.round(need);
  if(capacity>=need){
   metrics.on_spit_share=count(mask,spit)/Math.max(1,count(mask));
   if(metrics.on_spit_share<rules.stand_in_on_spit_share.min)failures.push(`on the spit ${metrics.on_spit_share.toFixed(3)}`);
  }else{
   metrics.spit_filled_share=count(Uint8Array.from(mask,(v,i)=>v&&build[i]),spit)/Math.max(1,count(spit,build));
   if(metrics.spit_filled_share<rules.stand_in_spit_filled_share.min)failures.push(`spit filled ${metrics.spit_filled_share.toFixed(3)}`);
  }
 }
 if(rules.stand_in_on_island_share){
  const island=regionMask(f,fixture.regions.island);
  metrics.on_island_share=count(mask,island)/Math.max(1,count(mask));
  if(metrics.on_island_share<rules.stand_in_on_island_share.min)failures.push(`on the island ${metrics.on_island_share.toFixed(3)}`);
 }
 const {labels,pieces}=landmasses(f),reached=new Map();
 for(let i=0;i<mask.length;i++)if(mask[i]&&labels[i]>=0)reached.set(labels[i],(reached.get(labels[i])||0)+1);
 const big=[...reached].filter(([,n])=>ha(n,f)>=20).map(([id])=>id);
 metrics.landmasses_reached=big.length;
 // A rule with `from_people` holds only for a city that large: a small town fits on
 // one bank or one island, and should.
 const holds=rule=>rule&&(rule.from_people===undefined||people>=rule.from_people);
 if(holds(rules.stand_in_crosses_channels)&&big.length<2)failures.push('the footprint stays on one island');
 if(holds(rules.stand_in_landmasses_min)&&big.length<rules.stand_in_landmasses_min.min)failures.push(`footprint on ${big.length} landmasses`);
 if(rules.every_island_bridged&&big.length>1){
  // Every island the footprint builds on joins the rest through offered bridges.
  const sites=bridges??bridgeSites(f),adj=new Map(big.map(id=>[id,new Set()]));
  for(const s of sites){const [a,b]=s.landmasses;if(adj.has(a)&&adj.has(b)&&a!==b&&inMask(f,mask,s.a)||adj.has(a)&&adj.has(b)&&a!==b&&inMask(f,mask,s.b)){adj.get(a).add(b);adj.get(b).add(a);}}
  const seen=new Set([big[0]]),queue=[big[0]];
  while(queue.length){for(const n of adj.get(queue.pop())){if(!seen.has(n)){seen.add(n);queue.push(n);}}}
  metrics.islands_joined=seen.size;
  if(seen.size<big.length)failures.push(`${big.length-seen.size} built islands not joined by a bridge`);
 }
 if(rules.stand_in_wraps_bay_share_min!==undefined){
  const bay=regionMask(f,fixture.regions.bay);let inside=0,front=0;
  for(const seg of shoreSegments(f))for(let i=1;i<seg.points.length;i++){
   const p=seg.points[i];if(!inMask(f,bay,p)||p[1]>1990||!nearMask(f,mask,p,3*f.cellM))continue;
   const len=Math.hypot(p[0]-seg.points[i-1][0],p[1]-seg.points[i-1][1]);inside+=len;if(seg.cls==='quay'||seg.cls==='beach')front+=len;
  }
  metrics.bay_shore_in_footprint_m=Math.round(inside);metrics.bay_shore_frontable_share=inside?front/inside:0;
  if(metrics.bay_shore_frontable_share<rules.stand_in_wraps_bay_share_min)failures.push(`bay shore in the footprint frontable ${metrics.bay_shore_frontable_share.toFixed(3)}`);
 }
 metrics.pieces=pieces.length;
 return {metrics,failures};
}

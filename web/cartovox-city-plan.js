/* SPDX-License-Identifier: MIT
 * CartoVox city planning stage (Delta V15): a city input in, the districts to fill out.
 *
 * A small town is one district, the whole town. A city is planned by districts: the
 * footprint, arterial and district stages (cartovox-city-footprint.js, -arterials.js,
 * -districts.js). planCity's input and output shapes are the frozen v1 interface; what
 * the metropolis engine adds to them (layout, terrain, a spec's outline and people) is
 * additive.
 */
import {validateRecipe} from './cartovox-settlement.js';
import {validateWaterSystem} from './cartovox-settlement-water.js';
import {planSite} from './cartovox-settlement-site.js';
import {LIMITS} from './cartovox-city-doc.js';
import {TerrainField,flatField,fieldToDocument,fieldFromDocument} from './cartovox-city-terrain.js';
import {siteGrid,growFootprint,resolveEras,traceLoops,loopArea,simplifyRing} from './cartovox-city-footprint.js';
import {planArterials} from './cartovox-city-arterials.js';
import {planDistricts,MEAN_TYPE_PEOPLE} from './cartovox-city-districts.js';

/* The recipe validator caps population at today's Settlement Studio limit; the city's own
   cap is checked here and the rest of the recipe is checked by that validator. */
const STUDIO_POPULATION=200000;

const isObject=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);

/** A short, deterministic hash of a string, for district seeds. */
export function hash32(text){
 let h=0x811c9dc5;
 for(let i=0;i<text.length;i++){h^=text.charCodeAt(i);h=Math.imul(h,0x01000193)>>>0;}
 return h>>>0;
}
const points=(list,min,label)=>{
 if(!Array.isArray(list)||list.length<min||list.length>20000)throw Error(`${label} needs ${min} to 20,000 points.`);
 for(const p of list)if(!Array.isArray(p)||p.length<2||!Number.isFinite(p[0])||!Number.isFinite(p[1])||Math.abs(p[0])>1e6||Math.abs(p[1])>1e6)throw Error(`${label} points are two numbers in metres.`);
};
const shortId=(v,label)=>{if(typeof v!=='string'||!/^[A-Za-z0-9_-]{1,40}$/.test(v))throw Error(`${label} has an id of 1-40 letters, digits, - or _.`);};
/** Check the author's intent: what they drew, painted and placed (§5.2 `intent`). */
export function validateIntent(intent){
 for(const key of Object.keys(intent))if(!['eras','arterials','districts','walls','plazas','landmarks','terrainEdits'].includes(key))throw Error('Unknown city intent: '+key);
 for(const key of Object.keys(intent))if(!Array.isArray(intent[key])||intent[key].length>4096)throw Error(`City ${key} are a list.`);
 for(const era of intent.eras||[]){shortId(era.id,'An era');if(!(Number(era.share)>0))throw Error('An era holds a share of the people.');}
 for(const a of intent.arterials||[]){shortId(a.id,'An arterial');points(a.points,2,'An arterial');}
 for(const d of intent.districts||[]){
  shortId(d.id,'A district');
  if(d.id==='arterials')throw Error('A district cannot be called arterials.');
  if(d.polygon!==undefined)points(d.polygon,3,'A district outline');
 }
 for(const w of intent.walls||[]){shortId(w.id,'A wall');if(Array.isArray(w.circuit))points(w.circuit,3,'A wall circuit');}
 for(const p of intent.plazas||[]){shortId(p.id,'A square');points([p.point],1,'A square');}
 for(const m of intent.landmarks||[]){shortId(m.id,'A landmark');points([m.point],1,'A landmark');}
 return intent;
}

/** A district's seed: hash(city seed, district id), below 2^31 like every seed. */
export function districtSeed(citySeed,district){return hash32(`${citySeed>>>0}:${district}`)%2147483648;}

/**
 * Check a city input and return a clean copy.
 * {version: 1, recipe, id?, name?, site?, terrain?, intent?, style?}
 *  - recipe: today's settlement recipe v1, population 1 to 2,000,000;
 *  - site: the frame.site the city-site endpoint returns, or null for a blank city;
 *  - terrain: a field in document form ({meta, height, water}, cartovox-city-terrain.js), or null;
 *  - state: what a replan keeps from the city's first plan ({people_scale}), so that
 *    redrawing one district leaves the others' people alone.
 */
export function validateCityInput(input){
 if(!isObject(input)||input.version!==1)throw Error('Use city input version 1.');
 for(const key of Object.keys(input))if(!['version','recipe','id','name','site','terrain','intent','style','state'].includes(key))throw Error('Unknown city option: '+key);
 if(!isObject(input.recipe)||!isObject(input.recipe.settlement))throw Error('A city input carries a settlement recipe.');
 const population=input.recipe.settlement.population;
 if(!Number.isInteger(population)||population<1||population>LIMITS.population)throw Error(`Population must be a whole number from 1 to ${LIMITS.population.toLocaleString('en')}.`);
 const checked=validateRecipe({...input.recipe,settlement:{...input.recipe.settlement,population:Math.min(population,STUDIO_POPULATION)}});
 if(checked.engine==='castle')throw Error('A castle on its own is planned in Settlement Studio.');
 if((checked.planner??'blocks')!=='blocks')throw Error('Cities use the blocks street planner.');
 const recipe={...checked,settlement:{...checked.settlement,population}};
 for(const polygon of recipe.settlement.coastlineGeometry||[]){
  if(!Array.isArray(polygon)||polygon.length<3||polygon.length>10000)throw Error('A water polygon needs 3-10,000 points.');
  for(const p of polygon){const x=Array.isArray(p)?p[0]:p?.x,y=Array.isArray(p)?p[1]:p?.y;if(!Number.isFinite(x)||!Number.isFinite(y))throw Error('A water point is two numbers.');}
 }
 const name=input.name??recipe.settlement.name;
 if(typeof name!=='string'||!name.trim()||name.length>LIMITS.name)throw Error('A city name is 1-80 characters.');
 if(input.id!==undefined&&(typeof input.id!=='string'||!/^[A-Za-z0-9_.-]{1,80}$/.test(input.id)))throw Error('A city id is 1-80 letters, digits, ., - or _.');
 if(input.site!==undefined&&input.site!==null&&!isObject(input.site))throw Error('A city site is an object.');
 if(input.terrain!==undefined&&input.terrain!==null&&!(isObject(input.terrain)&&isObject(input.terrain.meta)))throw Error('City terrain is a field in document form.');
 if(input.intent!==undefined&&!isObject(input.intent))throw Error('City intent is an object.');
 if(input.style!==undefined&&!isObject(input.style))throw Error('City style is an object.');
 if(input.state!==undefined&&input.state!==null&&!isObject(input.state))throw Error('City state is an object.');
 if(input.intent)validateIntent(input.intent);
 return {version:1,recipe,id:input.id??'unsaved',name:name.trim(),site:input.site??null,terrain:input.terrain??null,
  intent:input.intent??null,style:input.style??{palette:'plan'},...(input.state?{state:{...input.state}}:{})};
}

/** The empty intent a city starts from (§5.2). */
export function emptyIntent(){
 return {eras:[],arterials:[],districts:[],walls:[],plazas:[],landmarks:[],terrainEdits:[]};
}

/** A town this size, with nothing drawn, is planned whole as Settlement Studio plans it. */
export const WHOLE_TOWN_MAX=30000;
const structured=intent=>['eras','arterials','districts','walls','plazas','landmarks'].some(key=>intent[key]?.length);

/** Whether a city is planned by districts (the metropolis engine) or as one town. */
export function usesDistricts(input,intent){return input.recipe.settlement.population>WHOLE_TOWN_MAX||structured(intent);}

const round2=v=>Math.round(v*100)/100;
const roundPoints=points=>points.map(p=>[round2(p[0]),round2(p[1])]);

/* The water the recipe lays at its site (river, lake or coast), drawn once at the scale
   of the whole city, as frame water bodies. */
function siteWater(recipe,half,radius){
 const b=recipe.settlement,waterPlan=validateWaterSystem(recipe.waterSystem);
 const surface=waterPlan.surface!=='none'?waterPlan.surface:(b.oceanBearing!==undefined&&!b.coastlineGeometry?.length&&!b.waterContext?'coast':'none');
 if(surface==='none')return [];
 const bearing=surface==='coast'&&waterPlan.surface!=='coast'?b.oceanBearing:waterPlan.bearingDeg;
 const relief=Number(recipe.worldContext?.evidence?.regional_relief_m);
 const site=planSite(recipe,{...waterPlan,surface,bearingDeg:bearing},{seed:recipe.seed,relief:Number.isFinite(relief)?relief:null,sheetHalf:half});
 const at=site?.at(radius,'organic');
 return (at?.bodies||[]).filter(body=>body.ring?.length>=3).map((body,i)=>({id:`site-${i+1}`,kind:body.kind==='coast'?'sea':body.kind==='lake'?'lake':'river',
  polygon:body.ring.map(p=>[p[0],p[1]]),source:'site',...(body.name?{name:String(body.name).slice(0,80)}:{})}));
}

/* A water body as a polygon (a river line becomes its two banks). */
function bodyRing(body){
 if(body.polygon)return body.polygon;
 const line=body.centreline,h=body.width_m/2,left=[],right=[];
 for(let i=0;i<line.length;i++){
  const a=line[Math.max(0,i-1)],b=line[Math.min(line.length-1,i+1)],L=Math.hypot(b[0]-a[0],b[1]-a[1])||1,n=[-(b[1]-a[1])/L,(b[0]-a[0])/L];
  left.push([line[i][0]+n[0]*h,line[i][1]+n[1]*h]);right.push([line[i][0]-n[0]*h,line[i][1]-n[1]*h]);
 }
 return [...left,...right.reverse()];
}

/* A ring cut to a box (Sutherland-Hodgman): a district needs only the water near it. */
function clipRing(ring,[x0,y0,x1,y1]){
 let out=ring;
 for(const [axis,limit,keepAbove] of [[0,x0,true],[0,x1,false],[1,y0,true],[1,y1,false]]){
  const input=out;out=[];
  if(!input.length)break;
  const inside=p=>keepAbove?p[axis]>=limit:p[axis]<=limit;
  for(let i=0;i<input.length;i++){
   const a=input[i],b=input[(i+1)%input.length],ia=inside(a),ib=inside(b);
   if(ia)out.push(a);
   if(ia!==ib){const t=(limit-a[axis])/(b[axis]-a[axis]);out.push([a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t]);}
  }
 }
 return out;
}

/* Satellite villages a large city grew round: bearing and distance from its seed. */
function satellitesFor(population,seed,radius){
 if(population<200000)return [];
 const count=Math.min(4,1+Math.floor(population/400000)),out=[];
 for(let k=0;k<count;k++){
  const bearing=(hash32(`${seed}:satellite:${k}`)%360+k*360/count)%360,d=radius*(.55+(hash32(`${seed}:satellite-d:${k}`)%200)/1000);
  out.push([Math.sin(bearing*Math.PI/180)*d,-Math.cos(bearing*Math.PI/180)*d]);
 }
 return out;
}

/**
 * Plan a city: which districts to fill and with what.
 *
 * A town of up to WHOLE_TOWN_MAX people with nothing drawn is one district, `d1`, the
 * whole town, filled with the city seed so it is the town Settlement Studio plans.
 * Anything larger, or any city the author has drawn structure on, is planned by
 * districts: the footprint grows from the centre over the ground
 * (cartovox-city-footprint.js), the arterials and walls are laid on it
 * (cartovox-city-arterials.js), and their faces are the districts
 * (cartovox-city-districts.js), each a fill spec with its own outline, pattern, density,
 * ports and people. One more spec, `arterials`, carries the network itself.
 * Returns {input, intent, districts: [fill spec], terrain?, layout?}: `terrain` is the
 * field in document form (with the site's water) and `layout` the city-wide plan.
 */
export function planCity(raw){
 const input=validateCityInput(raw);
 const intent=input.intent?{...emptyIntent(),...input.intent}:emptyIntent();
 if(!usesDistricts(input,intent)){
  const districts=[{district:'d1',type:'town',seed:input.recipe.seed>>>0,recipe:input.recipe,boundary:null,pattern:input.recipe.layout||'auto',density:1,ports:[]}];
  return {input,intent,districts};
 }
 const started=Date.now();
 const recipe=input.recipe,population=recipe.settlement.population,citySeed=recipe.seed>>>0;
 const eras=resolveEras(intent.eras,population);
 const builtHa=eras.reduce((sum,era)=>sum+era.share*population/era.density,0)/MEAN_TYPE_PEOPLE;
 const radius=Math.sqrt(builtHa*10000/Math.PI);
 const given=input.terrain?fieldFromDocument(input.terrain.meta,input.terrain.height,input.terrain.water):null;
 const authored=(recipe.settlement.coastlineGeometry||[]).map((polygon,i)=>({id:`authored-${i+1}`,kind:'lake',source:'authored',
  polygon:polygon.map(p=>Array.isArray(p)?[p[0],p[1]]:[p.x,p.y])}));
 const fieldFor=half=>{
  const known=new Set((given?.water||[]).map(w=>w.id));
  const extra=[...(given?.water.some(w=>w.source==='site')?[]:siteWater(recipe,half,radius*.9)),...authored].filter(w=>!known.has(w.id));
  if(given)return extra.length?new TerrainField({cellM:given.cellM,cols:given.cols,rows:given.rows,origin:given.origin,height:given.height,
   water:[...given.water,...extra],cliffs:given.cliffs,provenance:given.provenance}):given;
  // Owner decision D4: 10 m cells, 5 m for a city under 50,000 people.
  return flatField({extent:[-half,-half,2*half,2*half],cellM:population<50000?5:10,heightM:recipe.settlement.elevation??0,water:extra});
 };
 const satellites=satellitesFor(population,citySeed,radius);
 const centres=[{point:[0,0],start:0},...satellites.map(p=>({point:p,start:Math.hypot(p[0],p[1])*.55}))];
 let half=Math.max(1500,radius*1.9),field,grid,foot;
 // A city the ground hems in (a spit, a delta) grows further than a round one; a
 // blank city's sheet widens until the footprint fits.
 for(let attempt=0;attempt<4;attempt++){
  field=fieldFor(half);
  grid=siteGrid(field);
  foot=growFootprint(grid,{centres,population,eras,gross:1/MEAN_TYPE_PEOPLE});
  if(foot.reached||given||half>=20000)break;
  half=Math.min(20000,half*1.6);
 }
 const diagnostics=[];
 if(!foot.reached)diagnostics.push(`The ground ran out: the land within reach holds about ${Math.round(foot.placed*MEAN_TYPE_PEOPLE).toLocaleString('en')} of ${population.toLocaleString('en')} people.`);
 const net=planArterials(grid,foot,{centre:[0,0],satellites,population,eras,recipe,intent});
 const parts=planDistricts(grid,foot,net,{eras,population,intent,centre:[0,0],satellites,field,recipe});
 const rawPeople=parts.districts.reduce((sum,d)=>sum+d.raw,0)||1;
 // People per unit of capacity: set when the city is first planned, then kept, so a
 // district redrawn later neither takes people from the others nor gives them any.
 const scale=Number.isFinite(input.state?.people_scale)&&input.state.people_scale>0?input.state.people_scale:population/rawPeople;
 const waterRings=field.water.map(bodyRing);
 const waterBoxes=waterRings.map(ring=>{let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;for(const p of ring){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}return [x0,y0,x1,y1];});
 const specs=parts.districts.map(d=>{
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const p of d.boundary){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
  const water=waterRings.filter((ring,i)=>{const b=waterBoxes[i];return b[0]<=x1+50&&b[2]>=x0-50&&b[1]<=y1+50&&b[3]>=y0-50;})
   .map(ring=>clipRing(ring,[x0-60,y0-60,x1+60,y1+60])).filter(ring=>ring.length>=3).map(roundPoints);
  const g=[field.heightAt([d.centroid[0]+20,d.centroid[1]])-field.heightAt([d.centroid[0]-20,d.centroid[1]]),field.heightAt([d.centroid[0],d.centroid[1]+20])-field.heightAt([d.centroid[0],d.centroid[1]-20])];
  return {district:d.id,type:d.type,seed:d.seed??districtSeed(citySeed,d.id),recipe,boundary:roundPoints(d.boundary),edges:d.edges,
   pattern:d.pattern,density:d.density,ports:d.ports.map(p=>({id:p.id,point:[round2(p.point[0]),round2(p.point[1])],dir:[round2(p.dir[0]*1000)/1000,round2(p.dir[1]*1000)/1000]})),
   people:Math.round(d.raw*scale),era:d.era,centre:[round2(d.centroid[0]),round2(d.centroid[1])],
   uphill:Math.hypot(g[0],g[1])>.4?round2(Math.atan2(g[1],g[0])):null,water,plazas:d.plazas,landmarks:d.landmarks,
   ...(d.name?{name:d.name}:{})};
 });
 const network=net.lines.map(line=>({id:line.id,points:roundPoints(line.points),class:line.class,width:line.width,kind:line.kind,...(line.locked?{locked:true}:{})}));
 specs.unshift({district:'arterials',type:'network',seed:districtSeed(citySeed,'arterials'),recipe,boundary:null,pattern:'network',density:1,ports:[],people:0,network});
 // The footprint's outline and the sheet round it, from the plan alone, so a district
 // redrawn later never moves the sheet.
 const cells=[];for(let i=0;i<grid.n;i++)if(foot.inside[i])cells.push(i);
 const footprint=traceLoops(grid,i=>foot.inside[i]===1,cells).filter(loop=>loopArea(loop)>=10000).map(loop=>roundPoints(simplifyRing(loop,grid.cell*.5)));
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const ring of [...footprint,...network.map(l=>l.points)])for(const p of ring){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
 const pad=Math.max(300,.08*Math.max(x1-x0,y1-y0)),[fx,fy,fw,fh]=field.extent;
 const ex0=Math.max(fx,Math.floor(x0-pad)),ey0=Math.max(fy,Math.floor(y0-pad)),ex1=Math.min(fx+fw,Math.ceil(x1+pad)),ey1=Math.min(fy+fh,Math.ceil(y1+pad));
 const layout={
  eras,people_scale:scale,extent:[ex0,ey0,ex1-ex0,ey1-ey0],footprint,
  arterials:{nodes:net.nodes.map(n=>({...n,point:[round2(n.point[0]),round2(n.point[1])]})),edges:network,
   ports:parts.ports.map(p=>({id:p.id,arterial:p.arterial,s:p.s,point:[round2(p.point[0]),round2(p.point[1])],districts:p.districts}))},
  walls:net.walls.map(w=>({id:w.id,era:w.era,ring:roundPoints(w.ring),gates:w.gates.map(g=>({point:[round2(g.point[0]),round2(g.point[1])],arterial:g.arterial})),length_m:w.length_m,demolished:w.demolished,arterial:w.arterial})),
  bridges:net.bridges.map(b=>({id:b.id,a:[round2(b.a[0]),round2(b.a[1])],b:[round2(b.b[0]),round2(b.b[1])],width:b.width,arterial:b.arterial})),
  harbours:net.harbour?[{id:'harbour-1',point:[round2(net.harbour[0]),round2(net.harbour[1])]}]:[],
  centres:[[0,0],...satellites.map(p=>[round2(p[0]),round2(p[1])])],
  grid:{cell_m:grid.cell,cols:grid.cols,rows:grid.rows},
  // Kept out of the fill specs: locking a district must not change what it is filled with.
  districts:Object.fromEntries(parts.districts.map(d=>[d.id,{area_m2:Math.round(d.area_m2),era:eras[d.era]?.id??null,...(d.locked?{locked:true}:{})}])),
  diagnostics,plan_ms:Date.now()-started,
 };
 return {input,intent,districts:specs,terrain:fieldToDocument(field),layout};
}

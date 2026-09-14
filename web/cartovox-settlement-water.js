/* SPDX-License-Identifier: MIT. Atlas local water-system planning, September 2026. */
const copy=value=>structuredClone(value);
const finite=(value,min,max,label)=>{if(!Number.isFinite(value)||value<min||value>max)throw Error(`${label} must be between ${min} and ${max}.`);return value;};
const integer=(value,min,max,label)=>{finite(value,min,max,label);if(!Number.isInteger(value))throw Error(`${label} must be a whole number.`);return value;};
const round=value=>Math.round(value*1000)/1000;
const random=seed=>{let a=(seed^0xa71a5e3)>>>0;return()=>{a=(Math.imul(a,1664525)+1013904223)>>>0;return a/4294967296;};};
const rotate=(point,angle)=>[round(point[0]*Math.cos(angle)-point[1]*Math.sin(angle)),round(point[0]*Math.sin(angle)+point[1]*Math.cos(angle))];
const blob=(cx,cy,rx,ry,phase,count=40)=>Array.from({length:count},(_,i)=>{const a=i/count*Math.PI*2,f=1+.11*Math.sin(a*3+phase)+.06*Math.cos(a*7-phase);return [round(cx+Math.cos(a)*rx*f),round(cy+Math.sin(a)*ry*f)];});

export const DEFAULT_WATER_SYSTEM={version:1,basis:'authored',surface:'none',bearingDeg:180,riverWidthM:8,riverRegime:'unknown',lakeRegime:'unknown',pondCount:1,pondKind:'pond',springCount:0,wellCount:1,cisternCount:0,showAquifer:false,aquiferId:null,aquiferName:null,groundwaterDepthM:null,groundwaterYieldM3Day:null,renewable:null,dailyLitresPerPerson:90,notes:['Authored local water plan; replace these assumptions with setting evidence where available.']};

export function validateWaterSystem(input){
 const value=input===undefined?DEFAULT_WATER_SYSTEM:input;
 if(!value||typeof value!=='object'||Array.isArray(value))throw Error('Water system must be an object.');
 const plan={...copy(DEFAULT_WATER_SYSTEM),...copy(value)};
 const allowed=['version','basis','surface','bearingDeg','riverWidthM','riverRegime','lakeRegime','pondCount','pondKind','springCount','wellCount','cisternCount','showAquifer','aquiferId','aquiferName','groundwaterDepthM','groundwaterYieldM3Day','renewable','dailyLitresPerPerson','notes'];
 for(const key of Object.keys(value))if(!allowed.includes(key))throw Error('Unknown water-system option: '+key);
 if(plan.version!==1)throw Error('Use water-system version 1.');
 if(!['authored','world-evidence'].includes(plan.basis))throw Error('Water-system basis must be authored or world-evidence.');
 if(!['none','river','lake','coast'].includes(plan.surface))throw Error('Choose no surface water, river, lake or coast.');
 finite(plan.bearingDeg,-36000,36000,'Water direction');finite(plan.riverWidthM,.5,500,'River width');
 for(const [key,label,max] of [['pondCount','Pond count',20],['springCount','Spring count',20],['wellCount','Well count',40],['cisternCount','Cistern count',40]])integer(plan[key],0,max,label);
 if(!['pond','reservoir'].includes(plan.pondKind))throw Error('Small water bodies must be ponds or reservoirs.');
 if(typeof plan.showAquifer!=='boolean')throw Error('Groundwater visibility must be a checkbox.');
 if(plan.groundwaterDepthM!==null)finite(plan.groundwaterDepthM,0,100000,'Groundwater depth');
 if(plan.groundwaterYieldM3Day!==null)finite(plan.groundwaterYieldM3Day,0,1e9,'Groundwater yield');
 if(plan.renewable!==null&&typeof plan.renewable!=='boolean')throw Error('Aquifer renewability must be true, false or unknown.');
 finite(plan.dailyLitresPerPerson,1,1000,'Daily water demand per person');
 for(const key of ['riverRegime','lakeRegime'])if(typeof plan[key]!=='string'||plan[key].length>80)throw Error('Water regime labels must be short text.');
 for(const key of ['aquiferId','aquiferName'])if(plan[key]!==null&&['string','number'].includes(typeof plan[key])===false)throw Error('Aquifer identity must be text, a number or empty.');
 if(!Array.isArray(plan.notes)||plan.notes.length>30||plan.notes.some(note=>typeof note!=='string'||note.length>500))throw Error('Water-system notes must be a short text list.');
 return plan;
}

function riverRibbon(half,width,bearing,rng){
 const angle=bearing*Math.PI/180-Math.PI/2,centres=[];
 for(let i=0;i<=28;i++){
  const t=i/28*2-1,along=t*half*1.42,wave=Math.sin(t*Math.PI*2+rng()*0.18)*Math.min(half*.12,width*4)+Math.sin(t*Math.PI*5+.8)*width*.7;
  centres.push(rotate([along,wave],angle));
 }
 const side=(index,direction)=>{const here=centres[index],prior=centres[Math.max(0,index-1)],next=centres[Math.min(centres.length-1,index+1)],dx=next[0]-prior[0],dy=next[1]-prior[1],length=Math.hypot(dx,dy)||1;return [round(here[0]-dy/length*width/2*direction),round(here[1]+dx/length*width/2*direction)];};
 return [...centres.map((_,i)=>side(i,1)),...centres.map((_,i)=>side(i,-1)).reverse()];
}

export function waterGeometry(input,{half,radius,seed}){
 const plan=validateWaterSystem(input),rng=random(seed),waters=[],utilities=[],zones=[];
 const addWater=(points,waterKind,name,properties={})=>waters.push({points,properties:{water_kind:waterKind,name,source_basis:plan.basis,...properties}});
 if(plan.showAquifer){
  const phase=rng()*Math.PI*2;
  zones.push({points:blob(0,0,half*.82,half*.68,phase,56),properties:{name:plan.aquiferName||'Groundwater-bearing area',water_kind:'aquifer',aquifer_id:plan.aquiferId,depth_m:plan.groundwaterDepthM,renewable:plan.renewable,source_basis:plan.basis,opacity:.34,notes:'Indicative groundwater extent within this local plan. The saved world does not provide a street-scale aquifer boundary.'}});
 }
 if(plan.surface==='river')addWater(riverRibbon(half,plan.riverWidthM,plan.bearingDeg,rng),'river',`${plan.riverRegime==='none'?'':plan.riverRegime+' '}river`.trim(),{regime:plan.riverRegime,width_m:plan.riverWidthM,showLabel:true,notes:'Local river course inferred or authored from the water-system plan; reshape it to match a site survey.'});
 if(plan.surface==='lake'){
  const angle=plan.bearingDeg*Math.PI/180-Math.PI/2,centre=rotate([radius*.82,0],angle);
  addWater(blob(centre[0],centre[1],radius*.78,radius*.5,rng()*6,52),'lake',`${plan.lakeRegime==='none'?'':plan.lakeRegime+' '}lake`.trim(),{regime:plan.lakeRegime,showLabel:true,notes:'Indicative local lakeshore inferred or authored from the water-system plan.'});
 }
 if(plan.surface==='coast'){
  const angle=plan.bearingDeg*Math.PI/180-Math.PI/2,c=Math.cos(angle),s=Math.sin(angle),at=(x,y)=>[round(x*c-y*s),round(x*s+y*c)],shore=radius*.72;
  addWater([at(shore,-half*1.6),at(half*1.7,-half*1.6),at(half*1.7,half*1.6),at(shore,half*1.6)],'coast','Coast',{showLabel:true,notes:'Authored local shoreline; reshape it to match a site survey.'});
 }
 const pondCentres=[];
 for(let index=0;index<plan.pondCount;index++){
  let centre;
  for(let attempt=0;attempt<40;attempt++){
   const angle=rng()*Math.PI*2,distance=radius*(.75+rng()*.95),candidate=[Math.cos(angle)*distance,Math.sin(angle)*distance];
   if(pondCentres.every(other=>Math.hypot(candidate[0]-other[0],candidate[1]-other[1])>radius*.22)){centre=candidate;break;}
  }
  if(!centre)continue;pondCentres.push(centre);
  const size=Math.max(9,Math.min(radius*.13,14+Math.sqrt(radius)*2))*(.7+rng()*.55);
  addWater(blob(centre[0],centre[1],size*(1.1+rng()*.65),size,rng()*6,28),plan.pondKind,`${plan.pondKind==='reservoir'?'Storage reservoir':'Pond'} ${index+1}`,{showLabel:index<2,managed:plan.pondKind==='reservoir',notes:plan.pondKind==='reservoir'?'Authored water storage; capacity is not simulated.':'Climate-informed local pond; exact shoreline and persistence are design choices.'});
 }
 const utility=(kind,count,distance,name,properties={})=>{for(let index=0;index<count;index++){const angle=(index/Math.max(1,count))*Math.PI*2+rng()*.7,spread=distance*(.72+rng()*.45);utilities.push({kind,point:[round(Math.cos(angle)*spread),round(Math.sin(angle)*spread)],size:kind==='spring'?10:kind==='cistern'?8:6,properties:{asset:kind,name:`${name} ${index+1}`,water_source:kind,source_basis:plan.basis,showLabel:index<3,...properties}});}};
 utility('spring',plan.springCount,radius*.9,'Spring',{depth_m:plan.groundwaterDepthM,notes:'A likely groundwater outcrop placed from relief and water-table evidence; verify in a local survey.'});
 utility('well',plan.wellCount,radius*.42,'Public well',{depth_m:plan.groundwaterDepthM,aquifer_id:plan.aquiferId,renewable:plan.renewable,estimated_yield_m3_day:plan.groundwaterYieldM3Day,notes:'Public groundwater access. Depth and yield come from saved regional evidence when available.'});
 utility('cistern',plan.cisternCount,radius*.6,'Cistern',{notes:'Rainwater or hauled-water storage. Capacity and roof catchment are not simulated.'});
 return {plan,waters,zones,utilities};
}

export function waterReport(recipe,features){
 const plan=validateWaterSystem(recipe.waterSystem),counts={river:0,lake:0,coast:0,pond:0,reservoir:0,other_surface:0,spring:0,well:0,cistern:0,aquifer:0};
 for(const feature of features){if(feature.properties?.hidden)continue;const kind=feature.properties?.kind,type=kind==='water'?feature.properties.water_kind:kind;if(Object.hasOwn(counts,type))counts[type]++;else if(kind==='water')counts.other_surface++;}
 const demand=round(recipe.settlement.population*plan.dailyLitresPerPerson/1000);
 const groundwaterCapacity=plan.groundwaterYieldM3Day===null?null:round(counts.well*plan.groundwaterYieldM3Day);
 const surface=counts.river+counts.lake+counts.coast+counts.other_surface,stored=counts.pond+counts.reservoir+counts.cistern,sources=surface+stored+counts.spring+counts.well;
 let status='sources-mapped-capacity-unmodelled';
 if(!sources)status='no-visible-source';
 else if(!surface&&!stored&&!counts.spring&&groundwaterCapacity!==null)status=groundwaterCapacity>=demand?'groundwater-plan-meets-demand':'groundwater-capacity-gap';
 const notes=[...plan.notes];
 if(plan.renewable===false)notes.push('Fossil or weakly recharged groundwater is marked as a long-term risk.');
 if(status==='no-visible-source')notes.push('No visible water source supports this settlement; add or author one before treating the plan as viable.');
 if(status==='groundwater-capacity-gap')notes.push('The estimated groundwater capacity is below the planning demand; add storage, surface supply or more supported wells.');
 return {version:1,basis:plan.basis,status,daily_demand_m3:demand,daily_litres_per_person:plan.dailyLitresPerPerson,estimated_groundwater_capacity_m3_day:groundwaterCapacity,groundwater:{shown:counts.aquifer>0,aquifer_id:plan.aquiferId,name:plan.aquiferName,depth_m:plan.groundwaterDepthM,yield_per_well_m3_day:plan.groundwaterYieldM3Day,renewable:plan.renewable},features:counts,notes:[...new Set(notes)]};
}

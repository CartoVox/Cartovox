/* SPDX-License-Identifier: MIT. Atlas local water-system planning, September 2026. */
import {riverChannel,coastShore,lakeShore,FORM_SINUOSITY} from './cartovox-settlement-banks.js';
import * as Det from './cartovox-settlement-math.js';
import {note} from './cartovox-settlement-notes.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
const copy=value=>structuredClone(value);
const finite=(value,min,max,label)=>{if(!Number.isFinite(value)||value<min||value>max)throw Error(t('{label} must be between {min} and {max}.',{label,min,max}));return value;};
const integer=(value,min,max,label)=>{finite(value,min,max,label);if(!Number.isInteger(value))throw Error(t('{label} must be a whole number.',{label}));return value;};
const round=value=>Math.round(value*1000)/1000;
const random=seed=>{let a=(seed^0xa71a5e3)>>>0;return()=>{a=(Math.imul(a,1664525)+1013904223)>>>0;return a/4294967296;};};
const blob=(cx,cy,rx,ry,phase,count=40)=>Array.from({length:count},(_,i)=>{const a=i/count*Math.PI*2,f=1+.11*Det.sin(a*3+phase)+.06*Det.cos(a*7-phase);return [round(cx+Det.cos(a)*rx*f),round(cy+Det.sin(a)*ry*f)];});

export const DEFAULT_WATER_SYSTEM={version:1,basis:'authored',surface:'none',bearingDeg:180,riverWidthM:8,riverRegime:'unknown',riverForm:'unknown',floodplainWidthM:null,lakeRegime:'unknown',waterName:null,pondCount:1,pondKind:'pond',springCount:0,wellCount:1,cisternCount:0,showAquifer:false,aquiferId:null,aquiferName:null,groundwaterDepthM:null,groundwaterYieldM3Day:null,renewable:null,dailyLitresPerPerson:90,notes:['Authored local water plan; replace these assumptions with setting evidence where available.']};

// A braided river's bars: gravel, or sand where the world's reach runs on a sand bed;
// grown over as islands when they are old enough.
export function barProperties(bar,plan){
 if(bar.island)return {bar_kind:'island',name:'River island',source_basis:plan.basis,notes:'A bar old enough to be grown over, in a braided channel.'};
 const sand=plan.riverBed==='sand';
 return {bar_kind:sand?'sand':'gravel',name:sand?'Sand bar':'Gravel bar',source_basis:plan.basis,notes:`Bare ${sand?'sand':'gravel'} between the threads of a braided channel; it shifts with every flood.`};
}

export function validateWaterSystem(input){
 const value=input===undefined?DEFAULT_WATER_SYSTEM:input;
 if(!value||typeof value!=='object'||Array.isArray(value))throw Error(t('Water system must be an object.'));
 const plan={...copy(DEFAULT_WATER_SYSTEM),...copy(value)};
 const allowed=['version','basis','surface','bearingDeg','riverWidthM','riverRegime','riverForm','floodplainWidthM','lakeRegime','waterName','pondCount','pondKind','springCount','wellCount','cisternCount','showAquifer','aquiferId','aquiferName','groundwaterDepthM','groundwaterYieldM3Day','renewable','dailyLitresPerPerson','notes','course','shoreDistanceM','riverBed','shoreForm'];
 for(const key of Object.keys(value))if(!allowed.includes(key))throw Error(t('Unknown water-system option: {key}',{key}));
 if(plan.version!==1)throw Error(t('Use water-system version 1.'));
 if(!['authored','world-evidence'].includes(plan.basis))throw Error(t('Water-system basis must be authored or world-evidence.'));
 if(!['none','river','lake','coast'].includes(plan.surface))throw Error(t('Choose no surface water, river, lake or coast.'));
 finite(plan.bearingDeg,-36000,36000,t('Water direction'));finite(plan.riverWidthM,.5,500,t('River width'));
 for(const [key,label,max] of [['pondCount',t('Pond count'),20],['springCount',t('Spring count'),20],['wellCount',t('Well count'),40],['cisternCount',t('Cistern count'),40]])integer(plan[key],0,max,label);
 if(!Object.hasOwn(FORM_SINUOSITY,plan.riverForm))throw Error(t('Choose a confined, wandering, meandering, braided or anastomosing river, or unknown.'));
 if(plan.floodplainWidthM!==null)finite(plan.floodplainWidthM,0,1e6,t('Floodplain width'));
 if(plan.riverBed!==undefined&&!['gravel','sand'].includes(plan.riverBed))throw Error(t('A river bed must be gravel or sand.'));
 if(!['pond','reservoir'].includes(plan.pondKind))throw Error(t('Small water bodies must be ponds or reservoirs.'));
 if(typeof plan.showAquifer!=='boolean')throw Error(t('Groundwater visibility must be a checkbox.'));
 if(plan.groundwaterDepthM!==null)finite(plan.groundwaterDepthM,0,100000,t('Groundwater depth'));
 if(plan.groundwaterYieldM3Day!==null)finite(plan.groundwaterYieldM3Day,0,1e9,t('Groundwater yield'));
 if(plan.renewable!==null&&typeof plan.renewable!=='boolean')throw Error(t('Aquifer renewability must be true, false or unknown.'));
 finite(plan.dailyLitresPerPerson,1,1000,t('Daily water demand per person'));
 for(const key of ['riverRegime','lakeRegime'])if(typeof plan[key]!=='string'||plan[key].length>80)throw Error(t('Water regime labels must be short text.'));
 if(plan.waterName!==null&&(typeof plan.waterName!=='string'||!plan.waterName.trim()||plan.waterName.length>80))throw Error(t('A river, lake or sea name must be short text, or empty.'));
 for(const key of ['aquiferId','aquiferName'])if(plan[key]!==null&&['string','number'].includes(typeof plan[key])===false)throw Error(t('Aquifer identity must be text, a number or empty.'));
 if(!Array.isArray(plan.notes)||plan.notes.length>30||plan.notes.some(note=>typeof note!=='string'||note.length>500))throw Error(t('Water-system notes must be a short text list.'));
 // Where a saved world draws its water (world/settlement_surroundings.py): a river's course
 // in the town's metres, downstream; a shore's distance from the town's centre.
 if(plan.course!==undefined&&(!Array.isArray(plan.course)||plan.course.length<2||plan.course.length>400||plan.course.some(p=>!Array.isArray(p)||p.length!==2||p.some(v=>!Number.isFinite(v)||Math.abs(v)>1e6))))throw Error(t('A river course is a list of 2 to 400 points in metres.'));
 if(plan.shoreDistanceM!==undefined)finite(plan.shoreDistanceM,0,1e6,t('Shore distance'));
 // A coast town may stand on an island (cartovox-settlement-site.js planSite).
 if(plan.shoreForm!==undefined&&!(plan.shoreForm==='island'&&plan.surface==='coast'))throw Error(t('Only a coast town may stand on an island.'));
 return plan;
}

export function waterGeometry(input,{half,radius,seed,relief=null,surface=true,pondFits=null}){
 const plan=validateWaterSystem(input),rng=random(seed),waters=[],utilities=[],zones=[],bars=[];
 const addWater=(points,waterKind,name,properties={})=>waters.push({points,properties:{water_kind:waterKind,name,source_basis:plan.basis,...properties}});
 if(plan.showAquifer){
  const phase=rng()*Math.PI*2;
  zones.push({points:blob(0,0,half*.82,half*.68,phase,56),properties:{name:plan.aquiferName||'Groundwater-bearing area',water_kind:'aquifer',aquifer_id:plan.aquiferId,depth_m:plan.groundwaterDepthM,renewable:plan.renewable,source_basis:plan.basis,opacity:.34,notes:'Indicative groundwater extent within this local plan. The saved world does not provide a street-scale aquifer boundary.'}});
 }
 // Banks are traced from a water mask at the sheet's own scale (cartovox-settlement-banks.js).
 // The old ribbon's 29 draws are still taken, so ponds, springs and wells beside a river
 // keep their places.
 // With `surface` false the plan's site (cartovox-settlement-site.js) has laid the river,
 // lake or coast already; only the small water and the wells are placed here.
 if(surface&&plan.surface==='river'){
  for(let i=0;i<=28;i++)rng();
  const channel=riverChannel({half,width:plan.riverWidthM,bearingDeg:plan.bearingDeg,form:plan.riverForm,floodplainM:plan.floodplainWidthM,seed});
  // A braided river's bars stand in its channel: gravel, or grown over as islands.
  for(const bar of channel.bars)bars.push({points:bar.points,properties:barProperties(bar,plan)});
  addWater(channel.ring,'river',plan.waterName||`${plan.riverRegime==='none'?'':plan.riverRegime+' '}river`.trim(),{regime:plan.riverRegime,width_m:plan.riverWidthM,channel_form:plan.riverForm,showLabel:!!plan.waterName,notes:'Banks traced from a water mask at this scale: bends from the channel form, wider and cut back on the outside of each bend. Reshape them to match a site survey.'});
 }
 let basin=null;
 if(surface&&plan.surface==='lake'){
  // The shore is traced from the lake's basin (cartovox-settlement-banks.js). The old
  // outline's draw is still taken, so ponds, springs and wells keep their places.
  rng();
  const lake=lakeShore({radius,bearingDeg:plan.bearingDeg,relief,seed});
  basin=lake.basin;
  addWater(lake.ring,'lake',plan.waterName||`${plan.lakeRegime==='none'?'':plan.lakeRegime+' '}lake`.trim(),{regime:plan.lakeRegime,showLabel:!!plan.waterName,notes:'Shore traced where the ground of the lake basin meets the water: bays up the low ground, headlands on the spurs. Reshape it to match a site survey.'});
  for(const points of lake.islands)bars.push({points,properties:{bar_kind:'island',name:'Lake island',source_basis:plan.basis,notes:'High ground in the lake basin standing out of the water.'}});
 }
 if(surface&&plan.surface==='coast'){
  // The shore keeps its distance from the town; its line is traced with bays and headlands.
  addWater(coastShore({half,radius,shore:radius*.72,bearingDeg:plan.bearingDeg,relief,seed}),'coast',plan.waterName||'Coast',{showLabel:!!plan.waterName,notes:'Shoreline traced at this scale, indented where the land has relief; reshape it to match a site survey.'});
 }
 const pondCentres=[];
 // Ponds lie out beyond the houses. Given `pondFits`, a pond is only dug where that says
 // the ground is clear: never in a river, a quay, the town or another pond's banks.
 const pondNames=plan.pondKind==='reservoir'?['Storage reservoir','Upper reservoir','Lower reservoir']:radius>220?['Fish pond','Mill pond','Stew pond']:['Village pond','Fish pond','Mill pond'];
 for(let index=0;index<plan.pondCount;index++){
  let body=null;
  for(let attempt=0;attempt<40&&!body;attempt++){
   const angle=rng()*Math.PI*2,distance=radius*(pondFits?1.05+rng()*.75:.75+rng()*.95),candidate=[Det.cos(angle)*distance,Det.sin(angle)*distance];
   const size=Math.max(9,Math.min(radius*.1,12+Math.sqrt(radius)*1.6))*(.7+rng()*.55),stretch=1.1+rng()*.65,phase=rng()*6;
   if(!pondCentres.every(other=>Det.hypot(candidate[0]-other[0],candidate[1]-other[1])>radius*.3))continue;
   const points=blob(candidate[0],candidate[1],size*stretch,size,phase,28);
   if(pondFits&&!pondFits(points))continue;
   body={centre:candidate,points};
  }
  if(!body)continue;pondCentres.push(body.centre);
  const name=pondNames[Math.min(pondNames.length-1,pondCentres.length-1)];
  addWater(body.points,plan.pondKind,name,{showLabel:false,managed:plan.pondKind==='reservoir',notes:plan.pondKind==='reservoir'?'Authored water storage; capacity is not simulated.':'Climate-informed local pond; exact shoreline and persistence are design choices.'});
 }
 const utility=(kind,count,distance,name,properties={})=>{for(let index=0;index<count;index++){const angle=(index/Math.max(1,count))*Math.PI*2+rng()*.7,spread=distance*(.72+rng()*.45);utilities.push({kind,point:[round(Det.cos(angle)*spread),round(Det.sin(angle)*spread)],size:kind==='spring'?10:kind==='cistern'?8:6,properties:{asset:kind,name:count>1?`${name} ${index+1}`:name,water_source:kind,source_basis:plan.basis,showLabel:false,...properties}});}};
 utility('spring',plan.springCount,radius*.9,'Spring',{depth_m:plan.groundwaterDepthM,notes:'A likely groundwater outcrop placed from relief and water-table evidence; verify in a local survey.'});
 utility('well',plan.wellCount,radius*.42,'Public well',{depth_m:plan.groundwaterDepthM,aquifer_id:plan.aquiferId,renewable:plan.renewable,estimated_yield_m3_day:plan.groundwaterYieldM3Day,notes:'Public groundwater access. Depth and yield come from saved regional evidence when available.'});
 utility('cistern',plan.cisternCount,radius*.6,'Cistern',{notes:'Rainwater or hauled-water storage. Capacity and roof catchment are not simulated.'});
 return {plan,waters,zones,utilities,bars,basin};
}

export function waterReport(recipe,features){
 const plan=validateWaterSystem(recipe.waterSystem),counts={river:0,lake:0,coast:0,pond:0,reservoir:0,other_surface:0,spring:0,well:0,cistern:0,aquifer:0};
 // Sources as planned: the town's own public water (a wheel's tank, a well in a square)
 // is distribution, reported by cartovox-settlement-conduits.js.
 for(const feature of features){if(feature.properties?.hidden||['conduit-head','square-well'].includes(feature.properties?.role))continue;const kind=feature.properties?.kind,type=kind==='water'?feature.properties.water_kind:kind;if(Object.hasOwn(counts,type))counts[type]++;else if(kind==='water')counts.other_surface++;}
 const demand=round(recipe.settlement.population*plan.dailyLitresPerPerson/1000);
 const groundwaterCapacity=plan.groundwaterYieldM3Day===null?null:round(counts.well*plan.groundwaterYieldM3Day);
 const surface=counts.river+counts.lake+counts.coast+counts.other_surface,stored=counts.pond+counts.reservoir+counts.cistern,sources=surface+stored+counts.spring+counts.well;
 let status='sources-mapped-capacity-unmodelled';
 if(!sources)status='no-visible-source';
 else if(!surface&&!stored&&!counts.spring&&groundwaterCapacity!==null)status=groundwaterCapacity>=demand?'groundwater-plan-meets-demand':'groundwater-capacity-gap';
 const notes=[...plan.notes];
 if(plan.renewable===false)notes.push(note('Fossil or weakly recharged groundwater is marked as a long-term risk.'));
 if(status==='no-visible-source')notes.push(note('No visible water source supports this settlement; add or author one before treating the plan as viable.'));
 if(status==='groundwater-capacity-gap')notes.push(note('The estimated groundwater capacity is below the planning demand; add storage, surface supply or more supported wells.'));
 return {version:1,basis:plan.basis,status,daily_demand_m3:demand,daily_litres_per_person:plan.dailyLitresPerPerson,estimated_groundwater_capacity_m3_day:groundwaterCapacity,groundwater:{shown:counts.aquifer>0,aquifer_id:plan.aquiferId,name:plan.aquiferName,depth_m:plan.groundwaterDepthM,yield_per_well_m3_day:plan.groundwaterYieldM3Day,renewable:plan.renewable},features:counts,notes:[...new Set(notes)]};
}

/* SPDX-License-Identifier: MIT
 * CartoVox city builder: a castle or keep on its own (Delta V15).
 *
 * A small fortified site (a keep on its crag, a motte over a river crossing, a fort an
 * author wants as a castle rather than a garrison town) is planned by the settlement
 * maker's castle planner (cartovox-settlement-castle.js): its curtain first, towers at
 * the turns, the gate where the road comes in, the ditch or moat, then the buildings of
 * its baileys. This module puts that plan into a city document, so the city builder
 * draws it with its tiles, saves it, names it and exports it like any city:
 *
 *  - the keep, towers, gatehouses, hall, chapel, kitchens, stables, barracks, forge and
 *    granary are the district's buildings, each its own kind;
 *  - the baileys, the motte or crag and the gardens are its blocks;
 *  - the bailey paths, drawbridges and the approach road are its streets;
 *  - the curtain walls, palisades and cross walls are the plan's walls;
 *  - a wet moat is the city's water.
 *
 * The chunk is written with the engine's own chunkFrom (cartovox-city-fill.js) and the
 * document put together by its assembleCity (cartovox-city.js). A castle's recipe is the
 * settlement maker's castle recipe (engine 'castle', castle {style, moat, town: false}),
 * kept in the header, so the same castle is planned again from it: castleParts(header)
 * gives its parts back for the illustrated sheet and for scenes.
 */
import {CASTLE_STYLES,CASTLE_MOATS,resolveCastle,planCastle} from './cartovox-settlement-castle.js';
import {garrisonScale} from './cartovox-city-citadel.js';
import {chunkFrom} from './cartovox-city-fill.js';
import {assembleCity} from './cartovox-city.js';
import {emptyIntent} from './cartovox-city-plan.js';
import {encodeChunk,sha256Hex,specHash,chunkCounts,validateHeader} from './cartovox-city-doc.js';
import * as Det from './cartovox-settlement-math.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

export {CASTLE_STYLES,CASTLE_MOATS};
/** A castle's household and garrison when the author gives no number. */
export const CASTLE_PEOPLE=120;
/** The most people a castle holds: past this it is a garrison town. */
export const CASTLE_MAX_PEOPLE=1000;

/** Whether a city document (or its header) is a castle on its own. */
export function isCastle(docOrHeader){
 const recipe=(docOrHeader?.header||docOrHeader)?.recipe;
 return recipe?.engine==='castle'&&recipe.castle?.town===false;
}

/**
 * A castle recipe from a city's recipe (a world place's, or the form's): the settlement
 * maker's castle planner, standing alone, its household the population.
 */
export function castleRecipe(recipe,{style='auto',moat='auto',people=null}={}){
 const relief=Number(recipe?.worldContext?.evidence?.regional_relief_m);
 const population=Math.max(1,Math.min(CASTLE_MAX_PEOPLE,Math.round(Number(people??recipe?.settlement?.population)||CASTLE_PEOPLE)));
 const settlement={...recipe.settlement,population,walls:false,temple:false,plaza:false,trade:false,capital:false,citadel:false,port:false};
 delete settlement.harbourSize;delete settlement.castle;delete settlement.targetAreaKm2;
 const out={version:1,engine:'castle',seed:recipe.seed>>>0,settlement,
  castle:{style:style==='auto'&&Number.isFinite(relief)&&relief>300?'spur':style,moat,town:false}};
 for(const key of ['worldContext','waterSystem'])if(recipe[key])out[key]=recipe[key];
 return out;
}

/* The castle a recipe comes to: its style and moat resolved, planned at the middle. */
function plannedCastle(recipe,scale){
 const relief=Number(recipe.worldContext?.evidence?.regional_relief_m);
 const water=!!recipe.waterSystem&&recipe.waterSystem.surface&&recipe.waterSystem.surface!=='none';
 const chosen=resolveCastle({style:recipe.castle?.style||'auto',moat:recipe.castle?.moat||'auto',town:false,lord:false},
  {population:recipe.settlement.population,relief:Number.isFinite(relief)?relief:0,water,seed:recipe.seed});
 // The gate faces the world's first road where the place has one, else east.
 const bearing=Number(recipe.settlement.roadBearings?.[0]?.bearingDeg??recipe.settlement.roadBearings?.[0]);
 const facing=Number.isFinite(bearing)?bearing*Math.PI/180:0;
 const castle=planCastle({...chosen,scale,seed:recipe.seed,at:[0,0],facing,name:recipe.settlement.name});
 return {castle,facing};
}

/** The castle's parts, as the settlement maker's features (frame metres), for the sheet and scenes. */
export function castleParts(header){
 // The illustrated sheet must match the stored walls. Earlier saves
 // used full size regardless of the number of people.
 const {castle}=plannedCastle(header.recipe,header.plan.castle?.scale??1);
 const parts=castle.parts.map((part,i)=>({type:'Feature',id:`castle:${part.kind}:${i}`,
  geometry:part.polygon?{type:'Polygon',coordinates:[[...part.polygon,part.polygon[0]]]}:{type:'LineString',coordinates:part.line},
  properties:{...part.props,kind:part.kind}}));
 parts.push({type:'Feature',id:'castle:road:approach',geometry:{type:'LineString',coordinates:approach(castle)},
  properties:{kind:'road',class:'main',role:'approach',width:5}});
 return parts;
}

/* The road in, from the gate out across the countryside. */
function approach(castle){
 const [ux,uy]=castle.out,reach=castle.radius+150;
 return [castle.gate,[castle.gate[0]+ux*reach,castle.gate[1]+uy*reach]];
}

const BUILDING_KINDS=new Set(['keep','tower','gatehouse','hall','kitchen','chapel','stable','barracks','forge','granary']);
const BLOCK_WARD={yard:'manor',motte:'green',garden:'garden'};
const STOREY_M=3.5;

/* The rectangle a building's roof covers, along its own angle. */
function roofRange(ring,angle){
 const c=Det.cos(angle),s=Det.sin(angle);
 let a0=Infinity,a1=-Infinity,b0=Infinity,b1=-Infinity;
 for(const [x,y] of ring){const u=x*c+y*s,v=-x*s+y*c;a0=Math.min(a0,u);a1=Math.max(a1,u);b0=Math.min(b0,v);b1=Math.max(b1,v);}
 const mu=(a0+a1)/2,mv=(b0+b1)/2;
 return {cx:mu*c-mv*s,cy:mu*s+mv*c,w:a1-a0,d:b1-b0};
}

/**
 * Plan a castle into a city document. input: {recipe (castleRecipe's), name?, site?,
 * terrain? ({meta, height, water}, a world place's ground), style?, author?}. Resolves
 * to a CityDocument (cartovox-city.js), one district `d1` of type 'castle'.
 */
export async function castleCity({recipe,name=null,site=null,terrain=null,style=null,author=null}){
 if(!isCastle({recipe}))throw Error(t('A castle plan needs a castle recipe.'));
 const scale=garrisonScale(recipe.settlement.population);
 const {castle,facing}=plannedCastle(recipe,scale);
 const streets=[],blocks=[],buildings=[],walls=[],water=[],ditches=[];
 castle.parts.forEach((part,i)=>{
  const props=part.props||{};
  if(part.kind==='wall'&&part.line){
   // The castle planner stands its own towers on the curtain (buildings below), so
   // the painter adds none of its own along it.
   walls.push({id:`castle-wall-${walls.length+1}`,line:part.line,width_m:Number(props.width)||3,gates:[],era:null,name:props.name||'Wall',towers:false});
  }else if(part.kind==='moat'&&part.line&&props.wet){
   water.push({id:`moat-${water.length+1}`,kind:'canal',centreline:part.line,width_m:Number(props.width_m||props.width)||8,name:props.name||'Moat',source:'castle'});
  }else if(part.kind==='moat'&&part.line){
   ditches.push({line:part.line,width_m:Number(props.width_m||props.width)||9});
  }else if((part.kind==='road'||part.kind==='bridge')&&part.line){
   streets.push({points:part.line,cls:part.kind==='bridge'?'local':'alley',role:part.kind==='bridge'?'bridge':'lane',width:part.kind==='bridge'?4:3,flags:0});
  }else if(BLOCK_WARD[part.kind]&&part.polygon){
   blocks.push({id:i,ring:part.polygon,ward:BLOCK_WARD[part.kind]});
  }else if(BUILDING_KINDS.has(part.kind)&&part.polygon){
   const angle=Number(props.angle)||0;
   // A castle in a city with no temples (Temples and churches: none) keeps no chapel: a hall.
   buildings.push({ring:part.polygon,ranges:[roofRange(part.polygon,angle)],angle,kind:part.kind==='chapel'&&recipe.settlement?.faith==='none'?'hall':part.kind,
    storeys:Math.max(1,Math.min(8,Math.round((Number(props.height_m)||STOREY_M*2)/STOREY_M))),roof:part.kind==='tower'||part.kind==='keep'?'flat':'gable'});
  }
 });
 streets.push({points:approach(castle),cls:'main',role:'approach',width:5,flags:4});
 const chunk=chunkFrom('d1',[0,0],{streets,blocks,lots:[],buildings},{kind:b=>b.kind,storeys:b=>b.storeys});
 const bytes=encodeChunk(chunk);
 const spec={district:'d1',type:'castle',seed:recipe.seed>>>0,recipe};
 const fabric=[castle.footprint,...streets.map(s=>s.points)].flat();
 // The sheet is centred on the castle: its road runs out to the edge of it.
 const reach=Math.max(...fabric.map(p=>Math.max(Math.abs(p[0]),Math.abs(p[1])))),bbox=[-reach,-reach,reach,reach];
 const fill={district:'d1',bytes,sha256:await sha256Hex(bytes),input_hash:await specHash(spec),counts:chunkCounts(chunk),
  bbox,water,bridges:[],footprint:castle.footprint,
  people:recipe.settlement.population,report:{archetype:'castle',castle_style:castle.style,moat:castle.moat,facing_rad:facing,notes:[]}};
 const input={version:1,recipe,id:'unsaved',name:name||recipe.settlement.name,site,terrain,style:style||{palette:'plan'},...(author?{author}:{})};
 const doc=assembleCity({input,intent:emptyIntent(),districts:[spec]},[fill]);
 doc.header.plan.walls=walls;
 doc.header.plan.districts[0].pattern='castle';
 validateHeader(doc.header);
 doc.header.plan.castle={scale,style:castle.style,moat:castle.moat,...(ditches.length?{ditches}:{})};
 doc.report.castle=doc.header.plan.castle;
 return doc;
}

/** The castle's own choices, as the header keeps them. */
export function castleChoices(header){
 const c=header.recipe?.castle||{};
 return {style:c.style||'auto',moat:c.moat||'auto'};
}

/**
 * A castle document planned again with new choices (`style`, `moat`, `seed`,
 * `population`), on the same site and ground, keeping the author's settings.
 */
export async function replanCastle(doc,changes={}){
 const header=doc.header,recipe=structuredClone(header.recipe);
 if('style' in changes){if(changes.style!=='auto'&&!CASTLE_STYLES.includes(changes.style))throw Error(t('Choose a supported castle style.'));recipe.castle.style=changes.style;}
 if('moat' in changes){if(changes.moat!=='auto'&&!CASTLE_MOATS.includes(changes.moat))throw Error(t('Choose no moat, a dry ditch or a wet moat.'));recipe.castle.moat=changes.moat;}
 if(Number.isInteger(changes.seed))recipe.seed=changes.seed>>>0;
 if('population' in changes)recipe.settlement.population=Math.max(1,Math.min(CASTLE_MAX_PEOPLE,Math.round(Number(changes.population)||CASTLE_PEOPLE)));
 // The ground it stood on: a world place's site, ground the author drew (it carries
 // their terrain edits), or the flat ground of a blank castle, which a new plan lays
 // again round the castle it plans.
 // The old moat is the old castle's, not the site's: the new plan digs its own.
 const files=doc.terrainFiles,ground=files.water||{};
 const drawn=(header.terrain?.provenance||[]).some(row=>row.source==='authored');
 const terrain=header.frame.site||drawn?{meta:header.terrain,height:files.height,
  water:{...ground,bodies:(ground.bodies||[]).filter(body=>body.source!=='castle')}}:null;
 const next=await castleCity({recipe,name:header.name,site:header.frame.site,terrain,style:header.style,author:header.author||null});
 next.header={...next.header,id:header.id,revision:header.revision};
 return {...next,names:doc.names};
}

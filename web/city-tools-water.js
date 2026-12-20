/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the Lake and River tools (1.3.1). A city's water is the
 * author's to draw wherever they like: it is local to the city and need not match the
 * world it came from.
 *
 * Lake (K): press and drag to paint a lake's shore, or click open ground to drop a
 * round lake there; click a lake to select it. A lake is one terrain edit in the
 * engine's own form (cartovox-city-terrain-edit.js): {op: 'water', kind: 'lake',
 * polygon, liquid?, depth_m, spread, sand?, docks?}, so the ground is cut to its bed,
 * the plan builds round it and rivers end on its shore.
 *
 * River (R): click points along a river from its source; double-click or Enter ends it
 * at its mouth. {op: 'river', line, width_m}: it carves its channel, the roads bridge
 * it and the houses keep off it.
 */
import {nextId,terrainEditAt,ringArea,thinLine} from './city-editor.js';
import {Pen,ui} from './city-tools-overlay.js';
import {LIQUIDS} from './cartovox-city-terrain-edit.js';
import {LIQUID_INKS} from './cartovox-city-art-ground.js';
import {lengthText} from './city-tools-measure.js';

const at=p=>[Math.round(p[0]*10)/10,Math.round(p[1]*10)/10];

/** What each liquid is called, and the swatch its choice wears (map content). */
export const LIQUID_CHOICES=[
 {id:'water',label:'Water',title:'Fill the lake with water',swatch:'#3f86b8'},
 {id:'lava',label:'Lava',title:'Fill the lake with glowing lava',swatch:LIQUID_INKS.lava.deep},
 {id:'acid',label:'Acid',title:'Fill the lake with green acid',swatch:LIQUID_INKS.acid.deep},
 {id:'magic',label:'Magic',title:'Fill the lake with shimmering magic',swatch:LIQUID_INKS.magic.deep},
].filter(l=>LIQUIDS.includes(l.id));

/** A new lake's figures until the author changes them. */
export const LAKE_DEFAULTS={liquid:'water',depth_m:6,spread:.5,sand:false,docks:false};
export const RIVER_WIDTH={min:4,max:200,value:24};

/** Whether a terrain edit is a lake or pond the Lake tool and its panel edit. */
export const isLake=item=>item?.op==='water'&&(item.kind==='lake'||item.kind==='pond')&&Array.isArray(item.polygon);
export const isRiver=item=>(item?.op==='river'||item?.op==='canal')&&Array.isArray(item.line);

/* A shore smoothed once (Chaikin), so a painted lake reads as water, not a polygon. */
function smoothRing(ring){
 const out=[];
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length];
  out.push([a[0]*.75+b[0]*.25,a[1]*.75+b[1]*.25],[a[0]*.25+b[0]*.75,a[1]*.25+b[1]*.75]);
 }
 return out;
}
/* At most `max` points, evenly picked round the ring. */
function fewer(ring,max){
 if(ring.length<=max)return ring;
 const step=ring.length/max;
 return Array.from({length:max},(_,i)=>ring[Math.floor(i*step)]);
}

/** A lake dropped by a click: a round shore with a little wander, `radius` metres. */
export function roundLake(centre,radius,seed=0){
 const n=28;
 return Array.from({length:n},(_,i)=>{
  const a=i*2*Math.PI/n,wobble=1+.08*Math.sin(3*a+seed)+.05*Math.sin(5*a+2*seed);
  return at([centre[0]+radius*wobble*Math.cos(a),centre[1]+radius*wobble*Math.sin(a)]);
 });
}

/** A painted shore made ready to keep: thinned, smoothed, at most 64 points, or null. */
export function paintedShore(points,mpp){
 const thin=thinLine(points,Math.max(2,4*mpp));
 if(thin.length<4)return null;
 const ring=fewer(smoothRing(fewer(thin,48)),64).map(at);
 return ringArea(ring)>=150?ring:null;
}

/** The figures of one lake as controls: used by the tool (a new lake's) and the panel. */
export function lakeControls(ctx,values,change){
 const {t}=ctx,box=document.createDocumentFragment();
 const liquid=document.createElement('div');
 liquid.className='city-field';
 liquid.append(Object.assign(document.createElement('span'),{textContent:t('Liquid')}),
  ui.choices(LIQUID_CHOICES.map(l=>({id:l.id,label:t(l.label),swatch:l.swatch,title:t(l.title)})),
   values.liquid||'water',v=>change({liquid:v}),{label:t('Liquid'),cls:'city-choices city-liquids'}));
 box.append(liquid);
 const length=m=>lengthText(m);
 const slider=(label,hint,{min,max,step,value,show,key,scale=1})=>{
  const track=document.createElement('span'),out=document.createElement('output');
  track.className='city-fill-height';
  out.textContent=show(value);
  const range=ui.range({min,max,step,value,label,onInput:v=>{out.textContent=show(v);},onChange:v=>change({[key]:Math.round(v*scale)/scale})});
  range.title=hint;
  track.append(range,out);
  return ui.field(label,track);
 };
 box.append(slider(t('Maximum depth'),t('How deep the lake is at its deepest'),{min:1,max:60,step:1,value:values.depth_m??LAKE_DEFAULTS.depth_m,show:length,key:'depth_m'}));
 box.append(slider(t('Depth spread'),t('How far from the shore the lake keeps its full depth'),{min:0,max:1,step:.05,value:values.spread??LAKE_DEFAULTS.spread,
  show:v=>ctx.number(Math.round(v*100))+'%',key:'spread',scale:100}));
 const sand=ui.check(t('Sand banks'),!!values.sand,v=>change({sand:v}));
 sand.title=t('A sandy beach round the shore');
 const docks=ui.check(t('Allow docks'),!!values.docks,v=>change({docks:v}));
 const holdsWater=(values.liquid||'water')==='water';
 docks.title=holdsWater?t('Jetties on the shore nearest the town'):t('Only a lake of water has docks');
 docks.querySelector('input').disabled=(values.liquid||'water')!=='water';
 box.append(sand,docks);
 return box;
}

/* A lake's figures as the terrain edit keeps them: water and the defaults' false
   switches are not written down. */
export function lakeFields(values){
 const out={depth_m:values.depth_m??LAKE_DEFAULTS.depth_m,spread:values.spread??LAKE_DEFAULTS.spread};
 if(values.liquid&&values.liquid!=='water')out.liquid=values.liquid;
 if(values.sand)out.sand=true;
 if(values.docks&&(values.liquid||'water')==='water')out.docks=true;
 return out;
}
/** The changes that set `patch` on a lake, with what the patch clears to unset. */
export function lakeChange(item,patch){
 const next=lakeFields({...item,...patch}),changes={},unset=[];
 for(const key of ['liquid','depth_m','spread','sand','docks']){
  if(key in next){if(next[key]!==item[key])changes[key]=next[key];}
  else if(key in item)unset.push(key);
 }
 return {changes,unset};
}

export function createLakeTool(ctx){
 const {t,settings}=ctx;
 const values=settings.lake??={...LAKE_DEFAULTS};
 let lasso=null;
 const lakeAt=p=>{
  const hit=terrainEditAt(p,ctx.editor.doc?.header?.intent,{field:ctx.ground?.()});
  return isLake(hit)?hit:null;
 };
 async function add(polygon,label){
  const header=ctx.editor.doc.header,id=nextId(header,'terrainEdits');
  const result=await ctx.run({type:'intent.add',collection:'terrainEdits',item:{id,op:'water',kind:'lake',polygon,...lakeFields(values)}},label);
  if(result)ctx.editor.select({kind:'terrainEdits',id});
 }
 return {
  id:'lake',
  /* A press on the selected lake moves it (or a handle reshapes it); anywhere else a
     drag paints a new one. */
  dragDraws(event){return !event.target.closest?.('.city-ov-handle,.city-ov-body,.city-ov-body-line');},
  movesSelection:true,
  tapsWhenStill:true,
  dragStart(p){lasso=[p];},
  dragMove(p){if(lasso){lasso.push(p);lasso=thinLine(lasso,2*ctx.view.mpp);}},
  async dragEnd(p){
   if(!lasso)return;
   const ring=paintedShore([...lasso,p],ctx.view.mpp);lasso=null;
   if(ring)await add(ring,t('Paint a lake'));
   else ctx.say(t('Drag a wider shore, or click to drop a round lake.'));
  },
  dragCancel(){lasso=null;},
  draft(){return lasso?{points:lasso,hover:null,closed:true}:null;},
  async tap(p){
   const hit=lakeAt(p);
   if(hit){ctx.editor.select({kind:'terrainEdits',id:hit.id});return;}
   const radius=Math.max(30,Math.min(400,60*Math.max(1,ctx.view.mpp)));
   await add(roundLake(at(p),radius,ctx.editor.doc.header.intent?.terrainEdits?.length||0),t('Drop a lake'));
  },
  cancel(){const had=!!lasso;lasso=null;return had;},
  options(){
   const box=document.createDocumentFragment();
   box.append(ui.note(t('Drag to paint a lake anywhere, on any ground; click open ground to drop a round one, or a lake to select it.')));
   box.append(lakeControls(ctx,values,patch=>{Object.assign(values,patch);ctx.refreshOptions();}));
   return box;
  },
 };
}

export function createRiverTool(ctx){
 const {t,settings}=ctx;
 settings.riverWidth??=RIVER_WIDTH.value;
 const pen=new Pen({closed:false});
 const riverAt=p=>{
  const hit=terrainEditAt(p,ctx.editor.doc?.header?.intent,{reach:6*ctx.view.mpp});
  return isRiver(hit)?hit:null;
 };
 return {
  id:'river',
  movesSelection:true,
  draft(){return pen.draft({width:settings.riverWidth});},
  hover(p){pen.move(p);},
  async tap(p){
   if(!pen.points.length){
    const hit=riverAt(p);
    if(hit){ctx.editor.select({kind:'terrainEdits',id:hit.id});return;}
   }
   pen.tap(p,0);
  },
  async finish(){
   if(!pen.ready)return;
   // A double-click's two taps land on one spot: a point is kept once.
   const line=pen.points.map(at).filter((p,i,all)=>!i||Math.hypot(p[0]-all[i-1][0],p[1]-all[i-1][1])>=1);
   pen.clear();
   if(line.length<2)return;
   const id=nextId(ctx.editor.doc.header,'terrainEdits');
   const result=await ctx.run({type:'intent.add',collection:'terrainEdits',item:{id,op:'river',line,width_m:settings.riverWidth}},t('Draw a river'));
   if(result)ctx.editor.select({kind:'terrainEdits',id});
  },
  async finishShape(){if(pen.ready)await this.finish();},
  back(){pen.back();},
  cancel(){const had=!!pen.points.length;pen.clear();return had;},
  options(){
   const box=document.createDocumentFragment();
   box.append(ui.note(t('Click points from the river’s source; double-click or press Enter at its mouth. Roads bridge it and houses keep off it.')));
   const track=document.createElement('span'),out=document.createElement('output');
   track.className='city-fill-height';
   const length=m=>lengthText(m);
   out.textContent=length(settings.riverWidth);
   const range=ui.range({min:RIVER_WIDTH.min,max:RIVER_WIDTH.max,step:1,value:settings.riverWidth,label:t('Width'),
    onInput:v=>{settings.riverWidth=v;out.textContent=length(v);ctx.overlay.drawDraft();}});
   range.title=t('How wide the river is');
   track.append(range,out);
   box.append(ui.field(t('Width'),track));
   return box;
  },
 };
}

/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the district tool (Delta V15). Paint a district of a type by
 * dragging round it (lasso), by placing its corners (outline), or by clicking a district
 * the city already has (fill), with its street pattern, density and era.
 *
 * A painted district is an intent item: {id, polygon, type, pattern, density, era,
 * locked, name}. Filling a planned district writes an item with the planned district's
 * id and no polygon, which is how the engine keeps that district's place and changes
 * what it is.
 */
import {DISTRICT_TYPES,DISTRICT_TYPE,PATTERNS,nextId,fullIntent,thinLine,ringArea} from './city-editor.js';
import {Pen,ui} from './city-tools-overlay.js';
// A figure from toFixed in the reader's decimal mark (web/formatting.js).
const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

export function createDistrictTool(ctx){
 const {t,settings}=ctx;
 let pen=new Pen({closed:true}),lasso=null;
 const mode=()=>settings.districtMode;

 function properties(){
  const type=DISTRICT_TYPE[settings.districtType];
  return {type:type.id,pattern:settings.pattern||type.pattern,density:settings.density??type.density,era:settings.era||null};
 }
 async function finishPolygon(points){
  // A ring smaller than a house is a slip of the hand, not a district.
  if(points.length<3||ringArea(points)<400){ctx.say(t('Draw round a larger area to make a district.'));return;}
  const header=ctx.editor.doc.header,id=nextId(header,'districts');
  const type=DISTRICT_TYPE[settings.districtType];
  await ctx.run({type:'intent.add',collection:'districts',item:{id,polygon:points.map(p=>[Math.round(p[0]*10)/10,Math.round(p[1]*10)/10]),...properties(),locked:false}},
   t('Paint {type} district',{type:t(type.label)}));
  ctx.editor.select({kind:'districts',id});
 }
 async function fill(p){
  const hit=ctx.overlay.districtAt(p);
  if(!hit){ctx.say(t('Click inside a district to give it this type.'));return;}
  const type=DISTRICT_TYPE[settings.districtType],label=t('Make it {type}',{type:t(type.label)});
  if(hit.kind==='planned'){
   await ctx.run({type:'intent.add',collection:'districts',item:{id:hit.id,...properties(),locked:false}},label);
  }else{
   await ctx.run({type:'intent.set',collection:'districts',id:hit.id,changes:properties()},label);
  }
  ctx.editor.select({kind:'districts',id:hit.id});
 }

 return {
  id:'district',
  draft(){
   if(lasso)return {points:lasso,closed:true};
   return mode()==='outline'?pen.draft():null;
  },
  dragDraws(){return mode()==='lasso';},
  dragStart(p){lasso=[p];},
  dragMove(p){lasso.push(p);lasso=thinLine(lasso,3*ctx.view.mpp);},
  async dragEnd(p){const ring=thinLine([...lasso,p],3*ctx.view.mpp);lasso=null;await finishPolygon(ring);},
  dragCancel(){lasso=null;},
  async tap(p){
   if(mode()==='fill')return fill(p);
   if(mode()==='lasso'){ctx.say(t('Press and drag round the area to paint it.'));return;}
   if(pen.tap(p,10*ctx.view.mpp))await this.finish();
  },
  hover(p){if(mode()==='outline')pen.move(p);},
  async finish(){
   if(mode()!=='outline'||!pen.ready)return;
   const points=pen.points.slice();
   pen.clear();
   await finishPolygon(points);
  },
  back(){pen.back();},
  cancel(){const had=pen.points.length>0||!!lasso;pen.clear();lasso=null;return had;},
  options(){
   const box=document.createDocumentFragment();
   box.append(ui.choices([
    {id:'lasso',label:t('Lasso'),title:t('Press and drag round the area')},
    {id:'outline',label:t('Corner by corner'),title:t('Click each corner; double-click or Enter to finish')},
    {id:'fill',label:t('Fill'),title:t('Click a district to give it this type')},
   ],mode(),value=>{settings.districtMode=value;pen.clear();lasso=null;ctx.refreshOptions();},{label:t('How to paint')}));
   box.append(ui.choices(DISTRICT_TYPES.map(type=>({id:type.id,label:t(type.label),swatch:type.colour})),settings.districtType,value=>{
    settings.districtType=value;settings.pattern=null;settings.density=null;ctx.refreshOptions();
   },{label:t('District type'),cls:'city-choices city-palette'}));
   const props=properties();
   box.append(ui.field(t('Street pattern'),ui.select(PATTERNS.map(p=>({...p,label:t(p.label)})),props.pattern,value=>{settings.pattern=value;})));
   const density=ui.range({min:0,max:2,step:.05,value:props.density,label:t('Density'),onInput:v=>{settings.density=v;out.textContent=decimalText(v.toFixed(2));}});
   const out=document.createElement('output');out.textContent=decimalText(props.density.toFixed(2));
   const row=document.createElement('span');row.className='city-range';row.append(density,out);
   box.append(ui.field(t('Density'),row));
   const eras=fullIntent(ctx.editor.doc?.header?.intent).eras;
   box.append(ui.field(t('Era'),ui.select([{id:'',label:t('Any era')},...eras.map(e=>({id:e.id,label:e.name}))],settings.era||'',value=>{settings.era=value;}),{depth:'advanced'}));
   return box;
  },
 };
}

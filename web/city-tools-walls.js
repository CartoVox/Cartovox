/* SPDX-License-Identifier: MIT
 * CartoVox city builder: wall circuits (Delta V15). A city may have several, one per era:
 * let the planner lay one round that era's city ("auto"), or draw it. With a drawn wall
 * selected, a click on its line places a gate there and a click on a gate removes it.
 * A wall is an intent item: {id, era, circuit: 'auto' | ring, gates: 'auto' | [point],
 * towers_m, ringRoad, demolished}. A demolished wall leaves its line as a boulevard.
 */
import {nextId,fullIntent} from './city-editor.js';
import {Pen,ui} from './city-tools-overlay.js';

const GATE_PX=10;

export function createWallsTool(ctx){
 const {t,settings}=ctx;
 const pen=new Pen({closed:true});
 const intent=()=>fullIntent(ctx.editor.doc?.header?.intent);
 const eraName=id=>intent().eras.find(e=>e.id===id)?.name;
 function label(){const name=eraName(settings.era);return name?t('Wall of the {era} city',{era:name}):t('City wall');}

 async function add(circuit){
  const id=nextId(ctx.editor.doc.header,'walls');
  await ctx.run({type:'intent.add',collection:'walls',item:{id,era:settings.era||null,circuit,gates:'auto',towers_m:settings.towers,ringRoad:true,demolished:false}},
   circuit==='auto'?t('Plan a wall circuit'):t('Draw a wall circuit'));
  ctx.editor.select({kind:'walls',id});
 }
 /* A click near the selected wall's line: a gate there, or off if one is already there. */
 async function gateAt(p){
  const sel=ctx.editor.selection;
  if(sel?.kind!=='walls')return false;
  const wall=intent().walls.find(w=>w.id===sel.id);
  if(!wall||!Array.isArray(wall.circuit))return false;
  const reach=GATE_PX*ctx.view.mpp,gates=Array.isArray(wall.gates)?wall.gates:[];
  const near=gates.findIndex(g=>Math.hypot(g[0]-p[0],g[1]-p[1])<=reach);
  if(near>=0){
   await ctx.run({type:'intent.set',collection:'walls',id:wall.id,changes:{gates:gates.filter((_,i)=>i!==near)}},t('Remove a gate'));
   return true;
  }
  const on=ctx.overlay.wallPointNear(wall,p,reach);
  if(!on)return false;
  await ctx.run({type:'intent.set',collection:'walls',id:wall.id,changes:{gates:[...gates,[Math.round(on[0]*10)/10,Math.round(on[1]*10)/10]]}},t('Place a gate'));
  return true;
 }

 return {
  id:'walls',
  draft(){return pen.draft();},
  async tap(p){
   if(!pen.points.length&&await gateAt(p))return;
   if(pen.tap(p,10*ctx.view.mpp))await this.finish();
  },
  hover(p){pen.move(p);},
  async finish(){
   if(!pen.ready)return;
   const ring=pen.points.map(p=>[Math.round(p[0]*10)/10,Math.round(p[1]*10)/10]);
   pen.clear();
   await add(ring);
  },
  back(){pen.back();},
  cancel(){const had=pen.points.length>0;pen.clear();return had;},
  options(){
   const box=document.createDocumentFragment();
   const eras=intent().eras;
   box.append(ui.field(t('Era'),ui.select([{id:'',label:t('No era')},...eras.map(e=>({id:e.id,label:e.name}))],settings.era||'',value=>{settings.era=value;})));
   box.append(ui.field(t('Towers every'),ui.number({min:0,max:500,step:5,value:settings.towers,label:t('Towers every'),onChange:v=>{settings.towers=v;}}),{hint:t('metres; 0 for none')}));
   box.append(ui.button(t('Plan a circuit for me'),()=>add('auto'),{kind:'btn-secondary',title:label()}));
   box.append(ui.note(t('Or click the corners of the wall; click the first corner or press Enter to close it. Select a drawn wall, then click its line to place a gate.')));
   return box;
  },
 };
}

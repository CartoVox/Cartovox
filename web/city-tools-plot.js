/* SPDX-License-Identifier: MIT
 * CartoVox city builder: one plot or building changed by hand (1.0.2).
 *
 * The inspector of a plot or a building offers the edits (city-inspector.js); those that
 * need the map hand it to this tool for one gesture:
 *  - split:  two clicks draw the line the plot is cut along;
 *  - merge:  a click on the plot beside it joins the two;
 *  - draw:   clicks draw a landmark's own outline, Enter or a click on its first corner
 *            closes it, and it is stamped with the name and kind chosen.
 * Reshaping drags the selected plot's corners (city-tools-overlay.js handles, `lot:`).
 * Every edit is one undoable plot command (cartovox-city-plots.js), and the tool goes back
 * to selecting when it is done.
 */
import {Pen,ui} from './city-tools-overlay.js';
import {STAMP_KINDS} from './cartovox-city-plots.js';

/** What a stamped landmark can be, in the inspector's words. */
export const STAMP_KIND_LABELS={church:'Temple or church',hall:'Hall or guildhall',inn:'Inn',warehouse:'Warehouse',works:'Workshop',house:'House'};
export const STAMP_SHAPE_LABELS={rectangle:'Rectangle',round:'Round',cross:'Cross',ell:'L-shaped',octagon:'Octagon',draw:'Draw its outline'};

const at=p=>[Math.round(p[0]*100)/100,Math.round(p[1]*100)/100];

/**
 * ctx: the tools' context, plus lotAt(point) → lot feature id | null (the plot under a
 * point, on the page's decoded chunks) and done() to go back to selecting.
 */
export function createPlotTool(ctx){
 const {t,settings}=ctx;
 let pen=new Pen({closed:false,min:2});
 const plot=()=>settings.plot||{};
 function begin(){pen=new Pen(plot().mode==='draw'?{closed:true}:{closed:false,min:2});}
 async function finishSplit(){
  const line=pen.points.map(at);
  pen.clear();
  const {lot}=plot();
  await ctx.run({type:'plot.edit',edit:{type:'split-lot',id:lot,line}},t('Split a plot'));
  ctx.done(lot);
 }
 async function finishDraw(){
  if(!pen.ready)return;
  const ring=pen.points.map(at);
  pen.clear();
  const {lot,kind,name,storeys}=plot();
  const result=await ctx.run({type:'plot.edit',edit:{type:'stamp-building',lot,ring,kind:STAMP_KINDS.includes(kind)?kind:'hall',shape:'drawn',...(storeys?{storeys}:{})},
   ...(name?{name}:{})},t('Stamp a landmark'));
  ctx.done(result?.created?.at(-1)||lot);
 }
 return {
  id:'plot',
  begin,
  draft(){return pen.draft();},
  async tap(p){
   const mode=plot().mode;
   if(mode==='merge'){
    const other=ctx.lotAt(p);
    const {lot}=plot();
    if(!other||other===lot){ctx.say(t('Click the plot beside this one to join them.'));return;}
    await ctx.run({type:'plot.edit',edit:{type:'merge-lots',id:lot,with:other}},t('Join two plots'));
    ctx.done(lot);
    return;
   }
   if(mode==='split'){
    pen.tap(p,0);
    if(pen.points.length>=2)await finishSplit();
    return;
   }
   if(pen.tap(p,10*ctx.view.mpp))await finishDraw();
  },
  hover(p){pen.move(p);},
  async finish(){if(plot().mode==='draw')await finishDraw();},
  back(){pen.back();},
  // Esc takes back what is drawn; a second Esc goes back to selecting (city-builder.js).
  cancel(){const had=pen.points.length>0;pen.clear();return had;},
  options(){
   const box=document.createDocumentFragment(),mode=plot().mode;
   box.append(ui.note(mode==='split'?t('Click two points on the map: the plot is cut along the line between them.')
    :mode==='merge'?t('Click the plot beside this one: the two become one plot.')
    :t('Click the corners of the landmark’s outline, then press Enter or click its first corner.')));
   box.append(ui.button(t('Cancel'),()=>{pen.clear();ctx.done(plot().lot);},{kind:'btn-ghost'}));
   return box;
  },
 };
}

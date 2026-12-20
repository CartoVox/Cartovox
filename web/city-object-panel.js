/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the small panel over the map for selected water (1.3.1). Click
 * a lake and its panel opens over the map, in the corner away from it: what it holds (water, lava, acid or
 * magic), how deep it is and how far that depth spreads, sand banks, docks; a river's
 * panel holds its width. Its icons duplicate, paste and delete; × closes it (the
 * selection is put down). Every change is one command, so Undo takes it back.
 */
import {ui} from './city-tools-overlay.js';
import {isLake,isRiver,lakeControls,lakeChange,RIVER_WIDTH} from './city-tools-water.js';
import {lengthText} from './city-tools-measure.js';

export function createObjectPanel(host,ctx){
 const {t,editor}=ctx;
 const panel=document.createElement('section');
 panel.id='city-object-panel';
 panel.className='city-object-panel';
 panel.hidden=true;
 panel.setAttribute('aria-labelledby','city-object-title');
 host.append(panel);
 // Escape in the panel puts the selection down, as it does on the map, and the keyboard
 // goes back to the map.
 panel.addEventListener('keydown',event=>{
  if(event.key!=='Escape'||event.defaultPrevented)return;
  event.preventDefault();
  editor.select(null);
  document.getElementById('city-view')?.focus();
 });

 function iconButton(icon,label,onClick,{disabled=false}={}){
  const button=document.createElement('button');
  button.type='button';button.className='icon-btn city-icon-btn';
  button.dataset.icon=icon;
  button.setAttribute('aria-label',label);button.title=label;
  button.disabled=disabled;
  button.addEventListener('click',onClick);
  return button;
 }
 function render(){
  const sel=editor.selection,item=sel?.kind==='terrainEdits'?editor.selected():null;
  const lake=isLake(item),river=isRiver(item);
  // The measure has its own panel: the water's is put away while it is in hand.
  panel.hidden=!(lake||river)||editor.tool==='measure';
  if(panel.hidden){panel.replaceChildren();return;}
  const head=document.createElement('div');head.className='city-object-head';
  const title=document.createElement('h2');title.id='city-object-title';
  title.textContent=ctx.nameOf(item.id)||(lake?t(item.kind==='pond'?'Pond':'Lake'):t('River'));
  const tools=document.createElement('div');tools.className='city-object-tools';tools.setAttribute('role','group');tools.setAttribute('aria-label',t('Edit'));
  const commands=ctx.commands();
  tools.append(
   iconButton('copy',lake?t('Duplicate this lake (Ctrl+D)'):t('Duplicate this river (Ctrl+D)'),()=>commands.duplicate()),
   iconButton('paste',t('Paste a copy of what you copied (Ctrl+V)'),()=>commands.paste(),{disabled:!ctx.canPaste()}),
   iconButton('trash',lake?t('Delete this lake (Delete)'):t('Delete this river (Delete)'),()=>commands.remove()),
   iconButton('clear',t('Close'),()=>editor.select(null)),
  );
  head.append(title,tools);
  const body=document.createElement('div');body.className='city-object-body';
  if(lake){
   body.append(lakeControls(ctx,item,patch=>{
    const {changes,unset}=lakeChange(item,patch);
    if(Object.keys(changes).length||unset.length)ctx.run({type:'intent.set',collection:'terrainEdits',id:item.id,changes,unset},t('Change a lake'));
   }));
   // How to move it is the title's tooltip: the panel stays short on a small screen.
   title.title=t('Drag the lake to move it, a corner or a side of its frame to resize or stretch it, the round knob to turn it. Alt+drag makes a copy.');
  }else{
   const track=document.createElement('span'),out=document.createElement('output');
   track.className='city-fill-height';
   const length=m=>lengthText(m);
   out.textContent=length(item.width_m);
   const range=ui.range({min:RIVER_WIDTH.min,max:Math.max(RIVER_WIDTH.max,item.width_m),step:1,value:item.width_m,label:t('Width'),
    onInput:v=>{out.textContent=length(v);},onChange:v=>ctx.run({type:'intent.set',collection:'terrainEdits',id:item.id,changes:{width_m:v}},t('Change a river’s width'))});
   range.title=t('How wide the river is');
   track.append(range,out);
   body.append(ui.field(t('Width'),track));
   title.title=t('Drag the river to move it, or a point to reshape it.');
  }
  // Drawn again after each change: the keyboard stays on the control it was on (a
  // slider stepped with the arrow keys keeps stepping).
  const focused=panel.contains(document.activeElement)?[...panel.querySelectorAll('button,input')].indexOf(document.activeElement):-1;
  panel.replaceChildren(head,body);
  if(focused>=0)panel.querySelectorAll('button,input')[focused]?.focus();
  place();
 }
 /* The panel stands in the corner of the map it covers least of: away from the selected
    lake or river (one dropped by the tools, top left, was hidden under it), off the map's
    own controls, and wholly inside the part of the map on screen. Placed again as the
    map is panned or zoomed and as the shape is moved. */
 const CORNERS=['start start','start end','end start','end end'];
 function place(){
  if(panel.hidden)return;
  const item=editor.selected(),points=item?.polygon||item?.line;
  const view=ctx.view,host=view?.host?.getBoundingClientRect?.();
  if(!points?.length||!host)return;
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const p of points){const [x,y]=view.toScreen(p);x0=Math.min(x0,x);y0=Math.min(y0,y);x1=Math.max(x1,x);y1=Math.max(y1,y);}
  const shape={left:host.left+x0,top:host.top+y0,right:host.left+x1,bottom:host.top+y1};
  const shown={left:Math.max(host.left,0),top:Math.max(host.top,0),right:Math.min(host.right,innerWidth),bottom:Math.min(host.bottom,innerHeight)};
  const cover=(a,b)=>Math.max(0,Math.min(a.right,b.right)-Math.max(a.left,b.left))*Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top));
  const chrome=[...document.querySelectorAll('.city-stage .city-zoom, .city-stage .city-tools, #city-inspection-panel, #city-measure')]
   .filter(el=>!el.hidden&&el.offsetParent!==null).map(el=>el.getBoundingClientRect());
  let best=null;
  for(const corner of CORNERS){
   panel.dataset.corner=corner;
   const r=panel.getBoundingClientRect(),area=r.width*r.height||1;
   const outside=area-cover(r,shown);
   const score=(outside>1?1e6:0)+4*cover(r,shape)/area+chrome.reduce((s,c)=>s+cover(r,c),0)/area;
   if(!best||score<best.score-1e-6)best={corner,score};
  }
  panel.dataset.corner=best.corner;
 }
 let queued=false;
 const later=()=>{if(queued||panel.hidden)return;queued=true;requestAnimationFrame(()=>{queued=false;place();});};
 editor.addEventListener('select',render);
 editor.addEventListener('change',render);
 editor.addEventListener('tool',render);
 editor.addEventListener('preview',later);
 ctx.view?.addEventListener?.('viewport',later);
 addEventListener('resize',later);
 return {render,panel,place};
}

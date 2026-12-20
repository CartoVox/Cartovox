/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the small panel over the map for selected water (1.3.1). Click
 * a lake and its panel opens beside the tools: what it holds (water, lava, acid or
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
 }
 editor.addEventListener('select',render);
 editor.addEventListener('change',render);
 editor.addEventListener('tool',render);
 return {render,panel};
}

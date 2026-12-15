/* SPDX-License-Identifier: MIT
 * The optional CB1 columns are authoritative in the inspector and the key.
 * All colour data is supplied by the catalogue on the page, never fetched
 * synchronously or imported as a JSON module by a tile worker. */
import {TRADE_LABELS} from './cartovox-city-gazetteer.js';
import {useColumns} from './cartovox-city-premises.js';
import {ui} from './city-tools-overlay.js';

const classes={dwelling:'Homes',trade:'Trade',storage:'Storehouses',civic:'Civic',religious:'Religion',
 military:'Military',industry:'Industry',farm:'Farms',other:'Other'};
const craft={tannery:'tanner',dyeworks:'dyer',shipyard:'shipwright',ropewalk:'ropemaker',hospital:'apothecary'};
const word=row=>['keep','mint','house'].includes(row.id)?row.label+'|building':row.label;
const tradeWord=id=>TRADE_LABELS[id]||id;
const uses=()=>globalThis.CartoVoxCityUses.BUILDING_USES;
const jobs=()=>globalThis.CartoVoxCityUses.TRADES;

export function purposeOf(c,i,t){
 const columns=useColumns(c);
 if(!columns)return null;
 const use=columns.roles[columns.use[i]],trade=columns.jobs?.[columns.trade?.[i]]||'';
 const row=uses().find(item=>item.id===use);
 if(!row)return null;
 return {use,trade,label:trade==='smith'?t('Smithy'):t(word(row))};
}

export function purposeFields(container,id,{use,trade},{editor,t}){
 const change=(use,trade)=>editor.run({type:'plot.edit',edit:{type:'building-use',id,use,trade:trade||null}},t('Change building purpose'));
 const purpose=ui.select(uses().map(row=>({id:row.id,label:t(word(row))})),use,
  role=>change(role,craft[role]),{name:'building-use'});
 purpose.title=t('Choose what this building is used for. The choice stays with this place.');
 container.append(ui.field(t('Purpose'),purpose));
 if(['workshop','shop','works'].includes(use)){
  const options=[{id:'',label:t('No trade')},...jobs().map(id=>({id,label:t(tradeWord(id))}))];
  const job=ui.select(options,trade,value=>change(use,value),{name:'building-trade'});
  job.title=t('Choose the craft or business at this address.');
  container.append(ui.field(t('Trade|craft'),job));
 }else if(trade)container.append(ui.note(t(tradeWord(trade))));
}

// A view filter, like Streets and Buildings. The active overlay also
// travels to the image, SVG and PDF jobs for this view.
export function purposeLayer(t){
 let active=false,filter='',controls=null,colours=null;
 const redraw=view=>{
  view.clearCache();
  if(view.header)view.refresh(view.header);
  view.host.dispatchEvent(new Event('canvas-filter'));
 };
 return {
  reset(typed){
   colours=typed?Object.fromEntries(uses().map(row=>[row.id,row.layerColour])):null;
   active=false;filter='';
  },
  style(){return active?{filter,colours}:null;},
  layers(view){
   if(!colours)return [];
   return [{
    id:'purposes',name:t('Building purposes'),visible:active,
    toggle(value){active=value;controls.hidden=!active;redraw(view);},
    controls(){
     controls=document.createElement('div');
     controls.className='city-purpose-key';
     controls.hidden=!active;
     const options=[{id:'',label:t('All purposes')},
      ...jobs().map(id=>({id:'trade:'+id,label:t(tradeWord(id))})),
      ...uses().map(row=>({id:'use:'+row.id,label:t(word(row))}))];
     const select=ui.select(options,filter,value=>{filter=value;redraw(view);},{name:'purpose-filter'});
     select.title=t('Highlight all buildings with this purpose or trade, including on exports.');
     controls.append(ui.field(t('Highlight'),select));
     for(const [key,label] of Object.entries(classes)){
      const row=document.createElement('span'),chip=document.createElement('i');
      chip.style.backgroundColor=uses().find(u=>u.class===key).layerColour;
      row.append(chip,t(label));controls.append(row);
     }
     return controls;
    }
   }];
  }
 };
}

/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the eras strip (Delta V15). A city grows in eras (founding,
 * medieval, early modern…), each holding a share of the people, each perhaps walled. The
 * footprint is built ring by ring from them, and "show the city in this era" fades what
 * came later and shows the city as it stood then (the growth view, city-panels.js). An era is an intent item: {id, name, share, walled, ringRoad}; a walled
 * era owns a wall circuit (city-tools-walls.js) with its era id.
 */
import {defaultEras,eraStats,fullIntent,nextId} from './city-editor.js';
import {ui} from './city-tools-overlay.js';
import {stepYears,yearText} from './city-growth.js';

export function createEraStrip(container,ctx){
 const {t,editor}=ctx;
 let open=null;

 const percent=share=>Math.round(share*100);
 function walledCommands(era,walled){
  const intent=fullIntent(editor.doc.header.intent);
  const own=intent.walls.filter(w=>w.era===era.id);
  const commands=[{type:'intent.set',collection:'eras',id:era.id,changes:{walled}}];
  if(walled&&!own.length){
   commands.push({type:'intent.add',collection:'walls',item:{id:nextId(editor.doc.header,'walls'),era:era.id,circuit:'auto',gates:'auto',towers_m:60,ringRoad:era.ringRoad!==false,demolished:false}});
  }
  if(!walled)for(const wall of own)commands.push({type:'intent.remove',collection:'walls',id:wall.id});
  return {type:'batch',commands};
 }

 function render(){
  container.replaceChildren();
  const doc=editor.doc;
  container.hidden=!doc;
  if(!doc)return;
  const intent=fullIntent(doc.header.intent),stats=new Map(eraStats(doc.header).map(s=>[s.id,s]));
  const head=document.createElement('div');head.className='city-eras-head';
  const title=document.createElement('h3');title.textContent=t('Eras');
  head.append(title);
  if(!intent.eras.length){
   head.append(ui.button(t('Start with three eras'),()=>{
    editor.run({type:'batch',commands:defaultEras().map(era=>({type:'intent.add',collection:'eras',item:era}))},t('Add eras'));
   },{kind:'btn-secondary'}));
  }
  head.append(ui.button(t('Add an era'),()=>{
   const id=nextId(doc.header,'eras');
   editor.run({type:'intent.add',collection:'eras',item:{id,name:t('Era {n}',{n:intent.eras.length+1}),share:.2,walled:false,ringRoad:false}},t('Add an era')).then(()=>{open=id;render();});
  }));
  container.append(head);
  // The years of each era, where the world's history dates the city (city-growth.js).
  const years=stepYears(doc.header.recipe?.worldContext?.chronicle,intent.eras.length);
  const span=k=>{
   const y=years?.[k];
   if(!y)return '';
   if(y.from!==null&&y.to!==null)return ' · '+t('From {from} to {to}.',{from:yearText(y.from),to:yearText(y.to)});
   if(y.from!==null)return ' · '+t('From {from}.',{from:yearText(y.from)});
   return y.to!==null?' · '+t('Before {to}.',{to:yearText(y.to)}):'';
  };
  const strip=document.createElement('ol');strip.className='city-eras-strip';
  intent.eras.forEach((era,k)=>{
   const item=document.createElement('li');
   const chip=document.createElement('button');
   chip.type='button';chip.className='city-era';
   chip.setAttribute('aria-pressed',String(open===era.id));
   const s=stats.get(era.id);
   const name=document.createElement('strong');name.textContent=era.name;
   const meta=document.createElement('span');
   meta.textContent=t('{share}% · {people} {people|one:person|other:people}',{share:percent(s.share),people:ctx.number(s.people)})+(era.walled?' · '+t('walled'):'')+span(k);
   chip.append(name,meta);
   chip.addEventListener('click',()=>{open=open===era.id?null:era.id;render();});
   const show=document.createElement('button');
   show.type='button';show.className='city-era-show';
   show.setAttribute('aria-pressed',String(editor.eraView===k));
   show.textContent=t('Show the city then');
   show.addEventListener('click',()=>{
    editor.eraView=editor.eraView===k?null:k;
    // The growth view (city-panels.js) shows the city as it stood then, walls and all.
    ctx.showEra?.(editor.eraView);
    ctx.redraw();render();
   });
   item.append(chip,show);
   strip.append(item);
  });
  container.append(strip);
  const era=intent.eras.find(e=>e.id===open);
  if(era){
   const edit=document.createElement('div');edit.className='city-era-edit';
   const set=(changes,label)=>editor.run({type:'intent.set',collection:'eras',id:era.id,changes},label);
   edit.append(ui.field(t('Name'),ui.text({value:era.name,label:t('Era name'),onChange:v=>{if(v)set({name:v},t('Rename an era'));}})));
   edit.append(ui.field(t('Share of the people'),ui.number({min:1,max:100,step:1,value:percent(era.share||0),label:t('Share of the people'),onChange:v=>set({share:v/100},t('Change an era’s share'))}),{hint:t('per cent, against the other eras')}));
   edit.append(ui.check(t('Walled'),era.walled,v=>editor.run(walledCommands(era,v),v?t('Wall an era'):t('Take down an era’s wall'))));
   edit.append(ui.check(t('Its wall becomes a ring road when the city outgrows it'),era.ringRoad!==false,v=>set({ringRoad:v},t('Change an era’s ring road'))));
   edit.append(ui.button(t('Remove this era'),()=>{
    const walls=fullIntent(editor.doc.header.intent).walls.filter(w=>w.era===era.id);
    open=null;
    editor.run({type:'batch',commands:[...walls.map(w=>({type:'intent.remove',collection:'walls',id:w.id})),{type:'intent.remove',collection:'eras',id:era.id}]},t('Remove an era'));
   },{kind:'btn-ghost city-danger'}));
   container.append(edit);
  }
 }
 editor.addEventListener('change',render);
 return {render};
}

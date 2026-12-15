/* SPDX-License-Identifier: MIT
 * One address on demand. Only an explicit keep or edit enters the city file. */
import {buildingOccupants} from './cartovox-city-store.js';
import {TRADE_LABELS} from './cartovox-city-gazetteer.js';
import {ui} from './city-tools-overlay.js';

function text(tag,value){
 const el=document.createElement(tag);
 el.textContent=value;
 return el;
}

export function occupantsButton(ctx,id,title){
 const {editor,state,t}=ctx;
 const help=t('Save the city and show who lives or works in this building.');
 return ui.button(t('People here'),async event=>{
  const trigger=event.currentTarget,shape=ctx.featureShape(id);
  if(!shape?.place||trigger.disabled)return;
  trigger.disabled=true;
  try{
   if(!state.saved)await ctx.save();
   if(!state.saved||editor.selection?.id!==id)return;
   const options={worldId:state.placeId?state.worldId:null,district:shape.district};
   const city=editor.doc.header.id,anchor=shape.place.anchor;
   const card=await buildingOccupants(city,anchor,options);
   if(editor.doc.header.id!==city||editor.selection?.id!==id)return;
   showCard(ctx,title,card,shape.place,options);
  }catch(error){ctx.say(error.message||String(error));}
  finally{trigger.disabled=false;}
 },{title:help,kind:'btn-secondary'});
}

function showCard(ctx,title,card,place,options){
 const {editor,t}=ctx;
 const dialog=document.createElement('dialog');
 dialog.className='city-dialog city-people-sheet';
 const head=document.createElement('header');
 const label=card.title===card.city?title:card.title;
 dialog.setAttribute('aria-label',label);
 const pdf=text('a',t('Handout (PDF)'));
 pdf.className='btn btn-secondary';
 pdf.title=t('Download a printable card for this building and its people.');
 const filename=`people-${place.anchor}.pdf`;
 pdf.download=filename;
 pdf.href=card.pdf;
 head.append(text('h2',label),pdf,ui.button(t('Close'),()=>dialog.close(),{title:t('Close')}));
 const message=text('p','');
 message.setAttribute('role','status');
 dialog.append(head,text('p',card.city),message);
 const sections={household:t('Household'),staff:t('Staff'),members:t('Members'),garrison:t('Garrison')};
 const group=Object.keys(sections).find(k=>card[k]);
 const people=card[group]||[];
 const kin=new Map(people.map(p=>[p.key,p]));
 dialog.append(people.length?text('h3',sections[group]):text('p',t('No one lives or works here.')));
 const renderers=[];
 const token=()=>document.querySelector('meta[name="atlas-session-token"]')?.content||'';
 let busy=false;
 async function perform(button,task){
  if(busy)return;
  busy=button.disabled=true;
  message.textContent='';
  try{await task();}
  catch(error){message.textContent=error.message||String(error);message.scrollIntoView({block:'nearest'});}
  finally{busy=button.disabled=false;}
 }
 for(const p of people){
  const article=document.createElement('article');
  article.dataset.person=p.key;
  dialog.append(article);
  function render(){
   const relations=(p.kin||[]).map(k=>kin.get(k)?.name).filter(Boolean);
   const trade=p.trade?t(TRADE_LABELS[p.trade]||p.trade):'';
   const facts=[t(p.label),p.age,trade,p.faith,relations.length?t('Kin')+' · '+relations.join(', '):''];
   const actions=document.createElement('div');
   actions.className='city-actions';
   article.replaceChildren(text('strong',p.name),text('p',facts.filter(Boolean).join(' · ')),actions);
   const save=(button,name,age)=>perform(button,async()=>{
    const person={keep:true,name,edits:{...p.edits,age}};
    await editor.run({type:'building.person',place,slot:p.key,person},t('Save person'));
    await ctx.save();
    if(!ctx.state.saved)throw Error(t('Save changes'));
    Object.assign(p,person,{age});
    for(const refresh of renderers)refresh();
    message.textContent=t('Saved.');
    article.querySelector('button')?.focus({preventScroll:true});
   });
   if(!p.keep)actions.append(ui.button(t('Keep this person'),e=>save(e.currentTarget,p.name,p.age),
    {title:t('Keep this person at this address when the city is rebuilt.')}));
   actions.append(ui.button(t('Edit'),()=>{
    const name=ui.text({value:p.name,label:t('Name'),onChange:()=>{}});
    const age=ui.number({value:p.age||1,min:1,max:999,step:1,label:t('Age'),onChange:()=>{}});
    name.required=age.required=true;
    name.title=age.title=t('Edit this person’s name and age.');
    const commit=ui.button(t('Save person'),()=>{
     if(name.reportValidity()&&name.value.trim()&&age.reportValidity())save(commit,name.value.trim(),Number(age.value));
    },{kind:'btn-secondary',title:t('Save the name and age and keep this person at this address.')});
    actions.replaceChildren(ui.field(t('Name'),name),ui.field(t('Age'),age),commit,
     ui.button(t('Cancel'),render,{title:t('Cancel')}));
    name.focus();
   },{title:t('Edit this person’s name and age.')}));
   if(options.worldId)actions.append(ui.button(t('Make a character page'),e=>{
    const button=e.currentTarget;
    perform(button,async()=>{
     const response=await fetch(`/api/worlds/${encodeURIComponent(options.worldId)}/manuscript`,{
      method:'PATCH',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},
      body:JSON.stringify({action:'create_character',name:p.name,fields:{home:card.city,role:trade||t(p.label)}})});
     const body=await response.json();
     if(!response.ok||!body.character)throw Error(body.error||t('The character page could not be made.'));
     button.replaceWith(text('span',t('{name} now has a character page in the Compendium.',{name:body.character.name})));
    });
   },{title:t('Make a character page for this person in the Compendium')}));
  }
  renderers.push(render);
  render();
 }
 for(const [key,heading] of [['menu',t('Food and drink')],['rooms',t('Rooms')],['rites',t('Rites')]]){
  if(!card[key]?.length)continue;
  dialog.append(text('h3',heading));
  for(const row of card[key])dialog.append(text('p',[t(row.what),row.price].filter(Boolean).join(' · ')));
  if(key==='menu')for(const line of card.kitchen||[])dialog.append(text('p',line));
 }
 dialog.addEventListener('close',()=>dialog.remove(),{once:true});
 document.body.append(dialog);
 dialog.showModal();
}

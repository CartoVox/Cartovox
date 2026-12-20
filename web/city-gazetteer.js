/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the street and address gazetteer (1.0.2).
 *
 * The Gazetteer panel lists every named street (with its house numbers, odd on one side
 * and even on the other), square, market place, bridge, gate, harbour, landmark, temple,
 * inn, guild hall and shop of the open city (cartovox-city-gazetteer.js, read on a tile
 * worker), each inn and shop with its keeper named in the city's tongue. A search finds a
 * name, an address ("12 Mill Street"), a keeper or a trade; a click flies the map to it
 * and selects it. The list is written as Markdown or CSV, and saved with the city as its
 * gazetteer.md, which the World Bible binds into its Cities chapter.
 */
import {TRADE_LABELS,entryMatches} from './cartovox-city-gazetteer.js';
import {isSketch,isCastleDoc} from './city-editor.js';
import {parseFeatureId} from './cartovox-city-doc.js';
import {cityAbout} from './city-about.js';

/** What each kind of entry is called in the list. */
export const KIND_LABELS={street:'Street',square:'Square',market:'Market place',bridge:'Bridge',gate:'Gate',harbour:'Harbour',water:'Water',
 landmark:'Landmark',temple:'Temple',inn:'Inn',guild:'Guild hall',shop:'Shop'};
/** The headings of the Markdown file, by kind, in its order. */
const SECTION_LABELS={street:'Streets',square:'Squares|town',market:'Market places',bridge:'Bridges',gate:'Gates',harbour:'Harbours',water:'Waters',
 landmark:'Landmarks',temple:'Temples',inn:'Inns',guild:'Guild halls',shop:'Shops'};
/* The most rows the panel lists at once: a metropolis is searched, not scrolled. */
const SHOWN_MAX=400;

/** An entry's title in the list: its name, or a shop by its trade. */
export function entryTitle(entry,t){
 if(entry.kind==='shop')return t(TRADE_LABELS[entry.trade]||'Shop');
 return entry.name||t(KIND_LABELS[entry.kind]||'Place');
}
/** "12 Mill Street", in the reader's order of number and street. */
export function addressText(address,t){
 return address?t('{number} {street}',{number:address.number,street:address.street}):'';
}
/** What a list row says under its title. */
export function entryDetail(entry,t,number){
 const parts=[t(KIND_LABELS[entry.kind]||'Place')];
 if(entry.kind==='street'){
  const {odd,even}=entry.numbers||{};
  const range=(first,last)=>last===first?t('No. {number}',{number:first}):t('Nos. {first}–{last}',{first,last});
  if(odd&&even)parts.push(t('{odd} and {even}',{odd:range(1,odd),even:range(2,even)}));
  else if(odd||even)parts.push(odd?range(1,odd):range(2,even));
  parts.push(t('{m} m',{m:number(entry.length_m)}));
 }
 if(entry.address)parts.push(addressText(entry.address,t));
 if(entry.people)parts.push(...entry.people.filter(name=>name!==entry.name&&name!==entry.keeper));
 if(entry.keeper)parts.push(t('kept by {name}',{name:entry.keeper}));
 if(entry.ref)parts.push(t('square {ref}',{ref:entry.ref}));
 return parts.join(' · ');
}

/** The gazetteer as Markdown: a heading for the city, one section a kind, one line an entry. */
export function gazetteerMarkdown(result,cityName,t,number,about=''){
 const out=[`# ${t('{name}: gazetteer',{name:cityName})}`,''];
 // "About this city", the author's own lines, as they wrote them.
 if(about)out.push(...about.split('\n').map(line=>line?`> ${mdEscape(line)}`:'>'),'');
 out.push(t('{count} streets and places, {addresses} numbered buildings. Squares are the reference grid’s: columns A, B, C from the west, rows 1, 2, 3 from the north, {cell} m a side.',
  {count:number(result.entries.length),addresses:number(result.addresses),cell:number(result.grid.cell)}),'');
 for(const kind of Object.keys(SECTION_LABELS)){
  const rows=result.entries.filter(e=>e.kind===kind);
  if(!rows.length)continue;
  out.push(`## ${t(SECTION_LABELS[kind])}`,'');
  for(const e of rows)out.push(`- **${mdEscape(entryTitle(e,t))}** — ${mdEscape(entryDetail(e,t,number))}`);
  out.push('');
 }
 return out.join('\n');
}
const mdEscape=text=>String(text).replace(/([\\*_`[\]#|<>])/g,'\\$1');

/** The gazetteer as CSV, one row an entry: kind, name, address, keeper, trade, square, x, y. */
export function gazetteerCsv(result,t){
 const cell=v=>{const s=String(v??'');return /[",\n\r]/.test(s)||/^[=+\-@]/.test(s)?'"'+s.replace(/^([=+\-@])/,"'$1").replace(/"/g,'""')+'"':s;};
 const head=[t('Kind'),t('Name'),t('Address'),t('Keeper'),t('Trade'),t('Numbers'),t('Grid square'),'x','y'];
 const rows=result.entries.map(e=>[t(KIND_LABELS[e.kind]||e.kind),entryTitle(e,t),addressText(e.address,t),e.keeper||'',e.trade?t(TRADE_LABELS[e.trade]||e.trade):'',
  e.kind==='street'?[e.numbers?.odd?`1–${e.numbers.odd}`:'',e.numbers?.even?`2–${e.numbers.even}`:''].filter(Boolean).join(' '):'',e.ref||'',e.x,e.y]);
 return [head,...rows].map(r=>r.map(cell).join(',')).join('\r\n')+'\r\n';
}

function saveBlob(blob,filename){
 const url=URL.createObjectURL(blob),link=document.createElement('a');
 link.href=url;link.download=filename;
 document.body.append(link);link.click();link.remove();
 setTimeout(()=>URL.revokeObjectURL(url),1000);
}
const safeName=name=>(String(name||'City').replace(/[\\/:*?"<>|]+/g,' ').trim().slice(0,80))||'City';

/**
 * The Gazetteer panel. ctx: {t, number, editor, view, state, status}. Read again after
 * every change to the city and whenever its names arrive.
 */
export function createGazetteer(ctx){
 const {t,number,editor,view,state}=ctx;
 const node=id=>document.getElementById(id);
 const panel=node('city-gazetteer'),search=node('city-gazetteer-search'),list=node('city-gazetteer-list'),note=node('city-gazetteer-note');
 let result=null,asked=0,stale=true;

 /** The gazetteer of the open city, read once a version of it. */
 async function read(){
  const doc=editor.doc;
  if(!doc||isSketch(doc)||isCastleDoc(doc))return null;
  if(result&&!stale)return result;
  const ticket=++asked;
  const answer=await view.pool.run('gazetteer',{},{priority:4});
  if(ticket===asked){result=answer;stale=false;}
  return answer;
 }
 function render(){
  list.replaceChildren();
  if(!result){note.textContent='';return;}
  const query=search.value.trim();
  const found=result.entries.filter(e=>entryMatches(e,query,key=>t(key)));
  note.textContent=query?t('{count} of {total} match.',{count:number(found.length),total:number(result.entries.length)})
   :t('{count} streets and places, {addresses} numbered buildings.',{count:number(result.entries.length),addresses:number(result.addresses)});
  for(const entry of found.slice(0,SHOWN_MAX)){
   const li=document.createElement('li'),button=document.createElement('button');
   button.type='button';button.className='city-district-pick city-gazetteer-entry';button.dataset.gazetteer=entry.id;
   const name=document.createElement('span');name.textContent=entryTitle(entry,t);
   const meta=document.createElement('small');meta.textContent=entryDetail(entry,t,number);
   button.append(name,meta);
   button.addEventListener('click',()=>flyTo(entry));
   li.append(button);list.append(li);
  }
  if(found.length>SHOWN_MAX){
   const li=document.createElement('li');li.className='city-note';
   li.textContent=t('{count} more: search to narrow the list.',{count:number(found.length-SHOWN_MAX)});
   list.append(li);
  }
 }
 /** Fly the map to an entry and select what it names. */
 function flyTo(entry){
  if(entry.box){
   const [x0,y0,x1,y1]=entry.box,[w,h]=view.size;
   view.centre=[(x0+x1)/2,(y0+y1)/2];
   view.mpp=Math.max(.15,Math.min(8,1.3*Math.max((x1-x0)/w,(y1-y0)/h,.3)));
  }else{
   view.centre=[entry.x,entry.y];
   view.mpp=Math.min(view.mpp,.45);
  }
  view.zoomBy(1);
  const ref=parseFeatureId(entry.id);
  if(ref&&(ref.cls==='buildings'||ref.cls==='streets'||ref.cls==='blocks'))editor.select({kind:'feature',id:entry.id,point:[entry.x,entry.y]});
  else if(editor.intent.plazas.some(p=>p.id===entry.id))editor.select({kind:'plazas',id:entry.id});
  else if(editor.intent.landmarks.some(p=>p.id===entry.id))editor.select({kind:'landmarks',id:entry.id});
  ctx.status(t('Showing {name}.',{name:entryTitle(entry,t)}));
 }
 async function refresh(){
  const doc=editor.doc;
  panel.hidden=!doc||isSketch(doc)||isCastleDoc(doc);
  stale=true;
  if(panel.hidden||!panel.open){result=panel.hidden?null:result;render();return;}
  try{await read();render();}catch(error){note.textContent=error.message||String(error);}
 }
 async function download(kind){
  const doc=editor.doc;
  if(!doc)return;
  await ctx.work(async()=>{
   const answer=await read();
   if(!answer)return;
   const name=`${safeName(doc.header.name)} (${t('Gazetteer')})`;
   if(kind==='csv')saveBlob(new Blob(['﻿'+gazetteerCsv(answer,t)],{type:'text/csv'}),`${name}.csv`);
   else saveBlob(new Blob([gazetteerMarkdown(answer,doc.header.name,t,number,cityAbout(doc.header))],{type:'text/markdown'}),`${name}.md`);
   ctx.status(t('Saved {name}.',{name:`${name}.${kind}`}));
  });
 }
 /** The Markdown kept with a save (gazetteer.md), or null when it could not be read. */
 async function forSave(){
  try{const answer=await read();return answer?gazetteerMarkdown(answer,editor.doc.header.name,t,number,cityAbout(editor.doc.header)):null;}
  catch{return null;}
 }
 /** Open the panel searched for one name and fly to it: the entry of that title whose line is
  `near` (its line as the saved gazetteer.md wrote it), else the first of that title, else the
  first match. The command palette's world search opens a street, inn or shop this way. */
 async function show(name,near=''){
  const query=String(name||'').trim();
  if(!query||panel.hidden)return false;
  search.value=query;
  panel.open=true;
  try{await read();}catch{return false;}
  render();
  const found=(result?.entries||[]).filter(e=>entryMatches(e,query,key=>t(key)));
  const titled=found.filter(e=>entryTitle(e,t)===query);
  const pick=titled.find(e=>entryDetail(e,t,number)===near)||titled[0]||found[0];
  if(pick)flyTo(pick);
  return Boolean(pick);
 }
 let typing=null;
 search.addEventListener('input',()=>{clearTimeout(typing);typing=setTimeout(render,120);});
 panel.addEventListener('toggle',()=>{if(panel.open)refresh();});
 node('city-gazetteer-md').addEventListener('click',()=>download('md'));
 node('city-gazetteer-csv').addEventListener('click',()=>download('csv'));
 return {refresh,read,forSave,flyTo,show,get result(){return result;},markStale(){stale=true;}};
}

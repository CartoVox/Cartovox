/* SPDX-License-Identifier: MIT
 * The City builder's Showcase (City catch-up batch 3): finished example cities that ship
 * with CartoVox, each a standalone city (cartovox-city-doc.js, as a Discover share
 * carries one) with its picture and facts in web/assets/city-showcase/catalogue.json
 * (tools/build_city_showcase.py makes all three from the city builder itself).
 *
 * The dialog shows one city at a time: its picture, name and About text, what its map
 * holds and what its town holds, in the reader's units (web/units.js). The arrows and
 * the arrow keys step between them, and "Open a copy" makes a new standalone city the
 * reader owns, which opens for them to edit.
 */
export const SHOWCASE_CATALOGUE='/assets/city-showcase/catalogue.json';
const PLACES_SHOWN=4;

const units=()=>globalThis.AtlasUnits;
/* A figure to `digits` places in the reader's language: the city page loads no
   formatting module of its own (city-builder.html), so the browser's own is used. */
const figure=(value,digits=0)=>Number(value).toLocaleString(globalThis.document?.documentElement.lang||undefined,
 {minimumFractionDigits:digits,maximumFractionDigits:digits});

/* A length in the reader's units: metres or feet below a kilometre or mile, else
   kilometres or miles to one place. */
function lengthText(metres,t){
 const u=units();
 const far=u.convert('distance-km',metres/1000);
 if(far>=1)return `${figure(far,1)} ${t(u.unit('distance-km'))}`;
 return `${figure(u.convert('length-m',metres))} ${t(u.unit('length-m'))}`;
}
function areaText(km2,t){
 const u=units();
 return `${figure(u.convert('area-km2',km2),2)} ${t(u.areaSymbol())}`;
}
/** "2 × Old town, Market" from [{label, count}]. */
function tally(rows,t,number){
 return rows.map(row=>row.count>1?t('{count} × {thing}',{count:number(row.count),thing:t(row.label)}):t(row.label)).join(', ');
}

/**
 * The facts a showcase city's dialog lists: {map: [[label, value]], town: [[label, value]]}.
 * `facts` are the catalogue's, in metres and counts (tools/build_city_showcase.py); every
 * figure is shown in the reader's units and language.
 */
export function showcaseFacts(facts,t,number=value=>Number(value).toLocaleString()){
 const f=facts||{},grid=f.grid||{};
 const land=Math.round(100*(1-(f.water_share||0)));
 const style=[f.plan_style,f.culture,f.look].filter(Boolean).map(label=>t(label)).join(' · ');
 const map=[
  [t('Size'),t('{width} × {height}',{width:lengthText(f.width_m,t),height:lengthText(f.height_m,t)})],
  [t('Area'),areaText(f.area_km2,t)],
  [t('Terrain grid'),t('{cols} × {rows} squares, {cell} each',{cols:number(grid.cols),rows:number(grid.rows),cell:lengthText(grid.cell_m,t)})],
  [t('Land and water'),t('{land}% land, {water}% water',{land:number(land),water:number(100-land)})],
  [t('Rivers'),number(f.rivers||0)],
  ...(style?[[t('Style'),style]]:[]),
 ];
 const places=f.places||{count:0,names:[]};
 // A place's own name is the town's; a plain one (Market place) is said in the reader's words.
 const named=(places.names||[]).slice(0,PLACES_SHOWN).map(name=>t(name));
 const more=places.count-named.length;
 const town=[
  [t('People'),number(f.people)],
  [t('Buildings'),number(f.buildings)],
  [t('Streets and roads'),lengthText(f.streets_m,t)],
  [t('Bridges'),number(f.bridges||0)],
  [t('Fields'),number(f.fields||0)],
  [t('Places'),named.length?(more>0?t('{places} and {count} more',{places:named.join(', '),count:number(more)}):named.join(', ')):number(places.count||0)],
  [t('Districts'),tally(f.districts||[],t,number)||number(0)],
 ];
 return {map,town};
}

/**
 * Wire the Showcase dialog. `openCopy(entry)` makes the reader's own copy of a city and
 * opens it (city-builder.js); it resolves true when the copy opened.
 */
export function createShowcase({node,t,number,openCopy}){
 const dialog=node('city-showcase'),picture=node('city-showcase-picture'),count=node('city-showcase-count');
 const name=node('city-showcase-name'),about=node('city-showcase-about');
 const mapFacts=node('city-showcase-map'),townFacts=node('city-showcase-town');
 const previous=node('city-showcase-prev'),next=node('city-showcase-next'),copy=node('city-showcase-copy');
 const note=node('city-showcase-note');
 let catalogue=null,index=0,busy=false;
 async function load(){
  if(catalogue)return catalogue;
  const response=await fetch(SHOWCASE_CATALOGUE,{cache:'no-cache'});
  if(!response.ok)throw Error(t('The showcase could not be read.'));
  const read=await response.json();
  catalogue=(read.cities||[]).filter(entry=>entry&&entry.id&&entry.city);
  return catalogue;
 }
 const list=(target,rows)=>target.replaceChildren(...rows.flatMap(([label,value])=>{
  const dt=document.createElement('dt'),dd=document.createElement('dd');
  dt.textContent=label;dd.textContent=value;
  return [dt,dd];
 }));
 function render(){
  const entry=catalogue?.[index];
  if(!entry)return;
  dialog.dataset.city=entry.id;
  count.textContent=t('{number} of {count}',{number:number(index+1),count:number(catalogue.length)});
  name.textContent=entry.name;
  about.textContent=entry.about?t(entry.about):'';
  picture.src='/'+entry.picture;
  picture.alt=t('The map of {name}',{name:entry.name});
  const facts=showcaseFacts(entry.facts,t,number);
  list(mapFacts,facts.map);
  list(townFacts,facts.town);
  const single=catalogue.length<2;
  previous.disabled=next.disabled=single;
  copy.disabled=busy;
  previous.title=t('Previous city (←)');next.title=t('Next city (→)');
  previous.setAttribute('aria-label',t('Previous city'));next.setAttribute('aria-label',t('Next city'));
 }
 function step(by){
  if(!catalogue?.length)return;
  index=(index+by+catalogue.length)%catalogue.length;
  note.textContent='';
  render();
 }
 previous.addEventListener('click',()=>step(-1));
 next.addEventListener('click',()=>step(1));
 dialog.addEventListener('keydown',event=>{
  if(event.target.closest?.('input, textarea, select'))return;
  if(event.key==='ArrowLeft'){step(-1);event.preventDefault();}
  else if(event.key==='ArrowRight'){step(1);event.preventDefault();}
 });
 dialog.querySelector('[data-panel-close]').addEventListener('click',()=>dialog.close());
 copy.addEventListener('click',async()=>{
  const entry=catalogue?.[index];
  if(!entry||busy)return;
  busy=true;copy.disabled=true;copy.setAttribute('aria-busy','true');
  note.textContent=t('Making your copy of {name}…',{name:entry.name});
  try{
   if(await openCopy(entry))dialog.close();
   else note.textContent='';
  }catch(error){
   note.textContent=t('The copy could not be made: {error}',{error:error.message||String(error)});
  }finally{
   busy=false;copy.disabled=false;copy.removeAttribute('aria-busy');
  }
 });
 addEventListener('atlas:interface-language-changed',()=>{if(dialog.open)render();});
 /** Open the dialog at the city `id` (the first when none or unknown). */
 async function show(id=null){
  try{await load();}
  catch(error){note.textContent=error.message;}
  if(id){const at=catalogue?.findIndex(entry=>entry.id===id);if(at>=0)index=at;}
  note.textContent='';
  render();
  if(!dialog.open)dialog.showModal();
  copy.focus();
 }
 return {show,load,get index(){return index;}};
}

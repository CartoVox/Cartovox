/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the city key and the street directory, as printed sheets
 * (Delta V16).
 *
 * Both are a PDF: the plan of the whole city on the first page, with a lettered and
 * numbered grid of squares over it, then pages of text.
 *
 *  - The city key: the plan with its numbered places, then the places with their
 *    squares, the districts with what is made in them, the town's services and its
 *    notable people (from the world's town-services sheet, world/town_services.py, for
 *    a world's city), and its history by era (the eras and the world's chronicle,
 *    recipe.worldContext.chronicle).
 *  - The street directory: the plan, then every named street in alphabetical order with
 *    the squares it passes through.
 *
 * The lists come from the tile workers ('key', cartovox-city-key.js); the pages are laid
 * out here, where the words are translated, and written by the workers' PDF sink.
 * Loaded by the export dialog (city-export.js) only when one of them is asked for.
 */
import {measureEm} from './cartovox-city-labels.js';
import {LAYERS,styleFor} from './cartovox-city-art-styles.js';
import {PAGE_SIZES,PX_PT} from './cartovox-city-art-pdf.js';
import {posterLayout} from './cartovox-city-tiles.js';
import {stepYears,stepEvents,yearText,yearSpan,eventTitle} from './city-growth.js';
import {districtTypeLabel} from './city-editor.js';
import {LEGEND_LABELS} from './city-view.js';
import {furnitureFor,furnitureAvoid,shift} from './city-export.js';

const t=(key,values={})=>{
 const live=globalThis.__atlasInterfaceLanguage;
 return live?live.t(key,values):key.replace(/\{(\w+)\}/g,(whole,name)=>name in values?String(values[name]):whole);
};
const number=v=>Math.round(v).toLocaleString(document.documentElement.lang||undefined);
const INK='#1f1d1a',SOFT='#5d574f';
const MARGIN=28;

/* A text item for the PDF sink, starting at (x, y) (its middle line). */
function item(text,x,y,size,{weight=400,italic=false,fill=INK,align='left'}={}){
 const width=measureEm(text,{italic})*size;
 return {text,x,y,angle:0,size,width,weight,italic,tracking:0,fill,halo:null,align};
}

/* Words of `text` broken into lines no wider than `width` at `size`. */
function wrap(text,width,size,italic=false){
 const words=String(text).split(/\s+/).filter(Boolean),lines=[];
 let line='';
 for(const word of words){
  if(measureEm(word,{italic})*size>width){
   if(line){lines.push(line);line='';}
   for(const char of word){
    if(line&&measureEm(line+char,{italic})*size>width){lines.push(line);line='';}
    line+=char;
   }
   continue;
  }
  const next=line?`${line} ${word}`:word;
  if(line&&measureEm(next,{italic})*size>width){lines.push(line);line=word;}
  else line=next;
 }
 if(line)lines.push(line);
 return lines.length?lines:[''];
}

/**
 * Text flowed down columns and over pages: a page is `size` points; each holds `cols`
 * columns between margins. Returns pages of furniture operations for areaPdf's
 * `extraPages`.
 */
class Flow{
 constructor(size,{cols=2,margin=42,gap=22}={}){
  this.size=size;this.cols=cols;this.margin=margin;this.gap=gap;
  this.colW=(size[0]-2*margin-(cols-1)*gap)/cols;
  this.pages=[];this.page();
 }
 page(){
  this.items=[];this.rules=[];
  this.pages.push({size:this.size,items:this.items,rules:this.rules});
  this.col=0;this.y=this.margin;this.top=this.margin;
 }
 /* Room for `h` points in this column, or the next column, or a new page. */
 room(h){
  if(this.y+h<=this.size[1]-this.margin)return;
  this.col++;this.y=this.top;
  if(this.col>=this.cols)this.page();
 }
 get x(){return this.margin+this.col*(this.colW+this.gap);}
 /** A title across the page's whole width, over its columns. */
 title(text,sub=''){
  for(const line of wrap(text,this.size[0]-2*this.margin,18)){
   this.items.push(item(line,this.margin,this.y+10,18,{weight:700}));
   this.y+=26;
  }
  if(sub){for(const line of wrap(sub,this.size[0]-2*this.margin,10,true)){this.items.push(item(line,this.margin,this.y+6,10,{italic:true,fill:SOFT}));this.y+=13;}}
  this.y+=6;
  this.rules.push([[this.margin,this.y],[this.size[0]-this.margin,this.y]]);
  this.y+=12;this.top=this.y;
 }
 heading(text){
  this.room(44);
  if(this.y>this.top)this.y+=8;
  this.items.push(item(text,this.x,this.y+7,12,{weight:700}));
  this.y+=14;
  this.rules.push([[this.x,this.y],[this.x+this.colW,this.y]]);
  this.y+=8;
 }
 /** A paragraph, wrapped to the column. */
 para(text,{size=9,italic=false,fill=INK,indent=0,weight=400}={}){
  for(const line of wrap(text,this.colW-indent,size,italic)){
   this.room(size+3);
   this.items.push(item(line,this.x+indent,this.y+size*.55,size,{italic,fill,weight}));
   this.y+=size+3;
  }
 }
 /** A row: a figure, a name wrapped to the column, and a reference at its right. */
 row(figure,name,ref='',{size=9}={}){
  const fig=figure?22:0,refW=ref?Math.min(this.colW*.42,measureEm(ref)*size+6):0;
  const nameLines=wrap(name,this.colW-fig-refW-4,size);
  const refLines=ref?wrap(ref,this.colW*.42,size):[];
  const n=Math.max(nameLines.length,refLines.length);
  this.room(n*(size+3));
  const x=this.x,y=this.y;
  if(figure)this.items.push(item(String(figure),x,y+size*.55,size,{weight:700}));
  nameLines.forEach((line,k)=>this.items.push(item(line,x+fig,y+size*.55+k*(size+3),size)));
  refLines.forEach((line,k)=>{const w=measureEm(line)*size;this.items.push(item(line,x+this.colW-w,y+size*.55+k*(size+3),size,{fill:SOFT}));});
  this.y+=n*(size+3);
 }
 gapLine(h=4){this.y+=h;}
 ops(){
  return this.pages.map(p=>({size:p.size,ops:[
   {layer:LAYERS.labels,kind:'lines',stroke:INK,width:.6,source:{rings:p.rules}},
   {layer:LAYERS.labels,kind:'text',items:p.items,source:{rings:[]}},
  ]}));
 }
}

/* The grid over the plan, in the map's own units (points from its top left). */
function gridOps(grid,area,mw,mh,style){
 const s=mw/(area[2]-area[0]),lines=[],items=[];
 const W=Math.min(mw,grid.cols*grid.cell*s),H=Math.min(mh,grid.rows*grid.cell*s);
 for(let c=0;c<=grid.cols;c++){const x=Math.min(W,c*grid.cell*s);lines.push([[x,0],[x,H]]);}
 for(let r=0;r<=grid.rows;r++){const y=Math.min(H,r*grid.cell*s);lines.push([[0,y],[W,y]]);}
 const label=(text,x,y)=>{const i=item(text,x,y,8,{weight:700,fill:style.ink,align:'centre'});i.halo=style.paper;i.haloPx=2;return i;};
 for(let c=0;c<grid.cols;c++){
  const x=Math.min(W,(c+.5)*grid.cell*s);
  if(x>=W-4)continue;
  const letters=columnName(c);
  items.push(label(letters,x,7),label(letters,x,H-7));
 }
 for(let r=0;r<grid.rows;r++){
  const y=Math.min(H,(r+.5)*grid.cell*s);
  if(y>=H-4)continue;
  items.push(label(String(r+1),8,y),label(String(r+1),W-8,y));
 }
 return [{layer:LAYERS.grid,kind:'lines',stroke:style.ink,width:.4,alpha:.45,source:{rings:lines}},
  {layer:LAYERS.labels,kind:'text',items,source:{rings:[]}}];
}
function columnName(k){let out='',n=k+1;while(n>0){const r=(n-1)%26;out=String.fromCharCode(65+r)+out;n=Math.floor((n-1)/26);}return out;}

/* What a district is called by its type (the district tool's own words). */
function typeName(d){
 return t(districtTypeLabel(d)||String(d.type).replace(/[-_]/g,' '));
}

/* The world's services sheet for the city's place, or null (a blank city, or none). */
async function servicesSheet(header){
 const roster=header.recipe?.worldContext?.town_roster;
 if(roster){
  const captured={...roster,saved:true,people:header.recipe.settlement.population};
  return globalThis.AtlasInterfaceLanguage?.sayAll?.(captured)??captured;
 }
 const site=header.frame?.site;
 if(!site?.world_id||!site?.place_id)return null;
 try{
  const response=await fetch(`/api/worlds/${encodeURIComponent(site.world_id)}/town-services?${new URLSearchParams({place:String(site.place_id),roll:'0'})}`);
  if(!response.ok)return null;
  const sheet=await response.json();
  return globalThis.AtlasInterfaceLanguage?.sayAll?.(sheet)??sheet;
 }catch{return null;}
}

/* The plan page: the whole city on one sheet, its grid, and its furniture. */
async function planPage(view,{area,sheet,grid,places}){
 const {map}=posterLayout(area,{sheet,margin:MARGIN});
 const [left,top,mw,mh]=map,mpp=(area[2]-area[0])/mw;
 const show={title:true,legend:!places,scale:true,compass:true,places};
 const furniture=await furnitureFor(view,area,mw,mh,mpp,show,Math.max(PX_PT,Math.min(mw,mh)/1100));
 const style=styleFor(view.style);
 const ops=[...gridOps(grid,area,mw,mh,style),...furniture];
 return {furniture:ops.map(op=>shift(op,left,top)),avoid:furnitureAvoid(furniture,area,mpp)};
}

const sheetSize=(paper,landscape)=>{const [a,b]=PAGE_SIZES[paper]||PAGE_SIZES.A3;return landscape?[Math.max(a,b),Math.min(a,b)]:[Math.min(a,b),Math.max(a,b)];};

/* A district's trades and working grounds in the map key's words: "Tanners and dyers (3)". */
function tradesLine(wards){
 return Object.entries(wards).sort((a,b)=>b[1]-a[1]||(a[0]<b[0]?-1:1))
  .map(([ward,n])=>`${t(LEGEND_LABELS['ward:'+ward]||ward)} (${number(n)})`).join(', ');
}

/** The city key as a PDF. Resolves to {parts, type, ext, label, pages}. */
export async function exportCityKey(view,{area,paper='A3',landscape=true}){
 const header=view.header,sheet=sheetSize(paper,landscape);
 const [key,services]=await Promise.all([view.pool.run('key',{area},{priority:5}),servicesSheet(header)]);
 const {furniture,avoid}=await planPage(view,{area,sheet,grid:key.grid,places:true});
 const flow=new Flow(sheetSize(paper,false),{cols:2});
 flow.title(t('{name}: city key',{name:header.name||t('City')}),
  t('Squares of {metres} m on the plan, lettered from the west and numbered from the north.',{metres:number(key.grid.cell)}));
 if(key.places.length){
  flow.heading(t('Places'));
  for(const p of key.places)flow.row(p.n,p.name,p.ref||'');
 }
 if(key.districts.length){
  flow.heading(t('Districts and their trades'));
  for(const d of key.districts){
   flow.row('',`${d.name}`,d.ref||'');
   // A square, a green or a churchyard between the roads houses no one.
   flow.para(d.place?typeName(d):t('{type}, about {people} {people|one:person|other:people}',{type:typeName(d),people:number(d.people)}),{size:8.5,italic:true,fill:SOFT,indent:8});
   const trades=tradesLine(d.wards);
   if(trades)flow.para(trades,{size:8.5,indent:8});
   flow.gapLine(3);
  }
 }
 if(services){
  flow.heading(t('Town services'));
  flow.para(`${services.size?services.size+', ':''}${t('about {count} people',{count:number(services.people||0)})}${services.realm?.name?` · ${services.realm.name}`:''}`,{italic:true,fill:SOFT});
  for(const line of services.services||[])flow.row(line.count>1?line.count:'',String(line.what||''));
  if(services.inns?.length){flow.gapLine();flow.para(t('Inns and taverns'),{weight:700});flow.para(services.inns.map(inn=>inn.name).join(' · '));}
  if(services.smithies?.length){flow.gapLine();flow.para(t('Smithies'),{weight:700});flow.para(services.smithies.join(' · '));}
  if(services.saved && services.guilds?.length){flow.gapLine();flow.para(t('Guilds'),{weight:700});flow.para(services.guilds.map(guild=>guild.name).join(' · '));}
  for(const [heading,people] of [['Notable people',services.notables],['Townsfolk',services.saved&&services.townsfolk]]){
   if(!people?.length)continue;
   flow.heading(t(heading));
   for(const person of people){
    flow.para(`${person.name}, ${person.role}`,{weight:700});
    if(person.trait)flow.para(person.trait,{size:8.5,italic:true,fill:SOFT,indent:8});
   }
  }
 }
 // The world's calendar is read before its years are written.
 await globalThis.AtlasWorldCalendar?.load?.();
 const history=historyRows(header);
 if(history.length){
  flow.heading(t('History by era'));
  for(const era of history){
   flow.para(era.years?`${era.title} (${era.years})`:era.title,{weight:700});
   for(const e of era.events)flow.para(`${yearText(e.year)}  ${eventTitle(e)}`,{size:8.5,indent:8});
   flow.gapLine(3);
  }
 }
 const {bytes}=await view.pool.run('pdf',{area,sheet,margin:MARGIN,cols:1,rows:1,style:view.style,furniture,avoid,
  title:header.name||'',extraPages:flow.ops()},{priority:5});
 return {parts:[bytes],type:'application/pdf',ext:'pdf',label:t('City key'),pages:1+flow.pages.length};
}

/** The street directory as a PDF. Resolves to {parts, type, ext, label, pages, streets}. */
export async function exportStreetDirectory(view,{area,paper='A3',landscape=true}){
 const header=view.header,sheet=sheetSize(paper,landscape);
 const key=await view.pool.run('key',{area},{priority:5});
 const {furniture,avoid}=await planPage(view,{area,sheet,grid:key.grid,places:false});
 const flow=new Flow(sheetSize(paper,false),{cols:paper==='A4'||paper==='Letter'?2:3});
 flow.title(t('{name}: street directory',{name:header.name||t('City')}),
  t('Squares of {metres} m on the plan, lettered from the west and numbered from the north.',{metres:number(key.grid.cell)}));
 let letter='';
 for(const street of key.streets){
  const first=street.name.normalize('NFD').replace(/[̀-ͯ]/g,'').charAt(0).toUpperCase();
  if(first!==letter){letter=first;flow.heading(letter);}
  flow.row('',street.name,street.refs.join(', '),{size:8.5});
 }
 if(!key.streets.length)flow.para(t('No street on the plan has a name yet.'),{italic:true,fill:SOFT});
 const {bytes}=await view.pool.run('pdf',{area,sheet,margin:MARGIN,cols:1,rows:1,style:view.style,furniture,avoid,
  title:header.name||'',extraPages:flow.ops()},{priority:5});
 return {parts:[bytes],type:'application/pdf',ext:'pdf',label:t('Street directory'),pages:1+flow.pages.length,streets:key.streets.length};
}

/**
 * The city's history by era: each era's name and years, with the world's chronicle's
 * events in them. A city planned whole (no eras) has its chronicle as one list.
 */
export function historyRows(header){
 const chronicle=header.recipe?.worldContext?.chronicle||null,eras=header.plan?.eras||[];
 const span=y=>!y?'':y.from!=null&&y.to!=null?yearSpan(y.from,y.to):y.from!=null?t('from {year}',{year:yearText(y.from)}):y.to!=null?t('to {year}',{year:yearText(y.to)}):'';
 if(eras.length){
  const years=stepYears(chronicle,eras.length);
  return eras.map((era,k)=>({title:String(era.name||era.id||''),years:years?span(years[k]):'',events:years?stepEvents(chronicle,years,k):[]}));
 }
 const events=chronicle?.events||[];
 return events.length?[{title:t('The town'),years:span({from:chronicle.founded??null,to:chronicle.present??null}),events}]:[];
}

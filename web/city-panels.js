/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the panels that carry Settlement Studio's work on (Delta V15).
 *
 *  - Illustrated sheet and scenes: the settlement maker's illustrated drawing of what is
 *    on screen or the whole city, as SVG or PNG (city-sheet.js), and "Save as a scene":
 *    a Scene Studio scene of that area that refers back to the city and its view, in
 *    which every building can be stepped inside (world/scene_interiors.py). A building
 *    selected on the map goes straight in: "Step inside a building" makes the scene of
 *    its street and the scene of its rooms.
 *  - Food and water: the land budget and grain of the city, and its water network, with
 *    its fields and its springs, wells, cisterns, fountains and conduits on the map
 *    (city-supply.js, city-layers.js).
 *  - How the city grew: its eras (or, for a town planned whole, the four phases read out
 *    of its plan) stepped or played through, with the walls of each (city-growth.js).
 *
 * Every reading is made from the open document when it is asked for and again when the
 * document changes, food and water on a worker of their own (city-supply-worker.js) so
 * a million-person city's map keeps moving; nothing here is saved in the city.
 */
import {buildingOccupants} from './cartovox-city-store.js';
import {EXPORT_LIMITS,illustratedScene,sceneSvg,sheetPixels,sheetStyle,sheetLegendKeys,sheetLabels,sheetOverlay,
 cityFeatures,settlementSource,squareBox,buildingScenePoint,scenePercent,sceneSheetMetres} from './city-sheet.js';
import {furnitureOps,MARKER_PX} from './cartovox-city-furniture.js';
import {legendEntries} from './city-view.js';
import {growthSteps,GrowthMask,yearText,eventTitle} from './city-growth.js';
import {SupplyLayer} from './city-layers.js';
import {isCastleDoc,isSketch} from './city-editor.js';
import {addExportFormat,furnitureAvoid} from './city-export.js';
import {pngWriter} from './cartovox-city-art-png.js';
// A figure from toFixed in the reader's decimal mark (web/formatting.js).
const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

/** The side of a scene's picture. */
const SCENE_PX=2048;
/** What the illustrated sheet carries when the side panel draws it: the export dialog's
    own first choices. */
const SHEET_SHOW={title:true,legend:true,scale:true,compass:true,places:false};
/** Past this a side, the illustrated PNG is drawn a band of rows at a time: a 16K square
    canvas is a gigabyte, more than WebKit will give one picture. */
const ONE_CANVAS_PX=4096,BAND_PX=1024;
/** The ground round a building its scene shows, at least. */
const BUILDING_SCENE_M=120;
/** A step of the growth view, played. */
const PLAY_MS=1400;

function token(){return document.querySelector('meta[name="atlas-session-token"]')?.content||'';}
function safeName(name){return (String(name||'City').replace(/[\\/:*?"<>|]+/g,' ').trim().slice(0,80))||'City';}
function saveBlob(blob,filename){
 const url=URL.createObjectURL(blob),link=document.createElement('a');
 link.href=url;link.download=filename;
 document.body.append(link);link.click();link.remove();
 setTimeout(()=>URL.revokeObjectURL(url),1000);
}
const nextFrame=()=>new Promise(resolve=>requestAnimationFrame(()=>setTimeout(resolve,0)));

/* The illustrated sheet's SVG as a picture `size` pixels a side, loaded once. */
async function sheetPicture(svg,size,use){
 const sized=svg.replace(/^<svg([^>]*?) width="[^"]*" height="[^"]*"/,(m,head)=>`<svg${head} width="${size}" height="${size}"`);
 const url=URL.createObjectURL(new Blob([sized],{type:'image/svg+xml'}));
 try{
  const picture=new Image();
  picture.decoding='async';
  await new Promise((resolve,reject)=>{picture.onload=resolve;picture.onerror=()=>reject(Error(t('The illustrated sheet could not be drawn.')));picture.src=url;});
  return await use(picture);
 }finally{URL.revokeObjectURL(url);}
}

/* Rows [y, y + rows) of the picture drawn onto paper, in a canvas of their own. */
function drawRows(picture,size,y,rows){
 const canvas=document.createElement('canvas');
 canvas.width=size;canvas.height=rows;
 const context=canvas.getContext('2d');
 context.fillStyle='#e8e0ce';context.fillRect(0,0,size,rows);
 // The picture is vector: each band is drawn from its own part of the drawing, not cut
 // from a smaller picture, so a 16K sheet is as sharp at the bottom as at the top.
 context.drawImage(picture,0,y,size,rows,0,0,size,rows);
 return canvas;
}

/* An SVG drawn into a canvas of `size` pixels a side: the illustrated sheet as a picture. */
const rasterise=(svg,size)=>sheetPicture(svg,size,picture=>drawRows(picture,size,0,size));

const toBlob=canvas=>new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(Error(t('The picture could not be made.'))),'image/png'));

/* The illustrated sheet as a PNG `size` pixels a side. Past one canvas it is drawn a
   band of rows at a time and written straight into the file, as the map's own PNG export
   writes past the canvas limit (city-export.js). onBand(done, total) after each band. */
async function sheetPng(svg,size,onBand=()=>{}){
 if(size<=ONE_CANVAS_PX)return toBlob(await rasterise(svg,size));
 return sheetPicture(svg,size,async picture=>{
  const writer=pngWriter(size,size),bands=Math.ceil(size/BAND_PX);
  for(let b=0;b<bands;b++){
   const y=b*BAND_PX,rows=Math.min(BAND_PX,size-y);
   const pixels=drawRows(picture,size,y,rows).getContext('2d').getImageData(0,0,size,rows).data;
   await writer.writeRows(new Uint8Array(pixels.buffer,pixels.byteOffset,pixels.byteLength),rows);
   onBand(b+1,bands);
   await nextFrame();
  }
  return new Blob(await writer.finish(),{type:'image/png'});
 });
}

export function createPanels(ctx){
 const {t,number,editor,view,state,status,ask:askAuthor}=ctx;
 const node=id=>document.getElementById(id);
 const cache=new Map();
 const supplyLayer=new SupplyLayer(view),mask=new GrowthMask(view);
 let food=null,water=null,growth=null,step=null,timer=null,castleParts=null;

 const names=()=>editor.doc?.names?.names||{};
 const fail=(note,error)=>{node(note).textContent=error.message||String(error);};

 /* ---- illustrated sheet and scenes ------------------------------------------ */

 const perspective=node('city-sheet-perspective');


 function area(){
  const [x,y,w,h]=editor.doc.header.frame.extent;
  return node('city-sheet-area').value==='city'?[x,y,x+w,y+h]:view.viewport.box;
 }
 /* A castle on its own is drawn from its own parts, as the castle planner made them. */
 async function castleOf(doc){
  if(!isCastleDoc(doc))return null;
  if(castleParts?.header!==doc.header){
   const {castleParts:parts}=await import('./city-castle.js');
   castleParts={header:doc.header,parts:parts(doc.header)};
  }
  return castleParts.parts;
 }
 /* The illustrated sheet's title cartouche, key, scale, compass, numbered places and names,
    laid out as the map's own exports lay theirs (city-export.js furnitureFor) on its page
    of `size` pixels, in its palette. The names keep off the furniture and the walls. */
 async function sheetFurniture(scene,square,size,paletteId,show){
  const mpp=(square[2]-square[0])/size,unit=Math.max(1,size/1100);
  let places=[],inset=null;
  if(show.places){try{({places,inset}=await view.pool.run('places',{area:square,marker:MARKER_PX*unit*mpp},{priority:5}));}catch{places=[];}}
  const project=p=>[(p[0]-square[0])/mpp,(p[1]-square[1])/mpp];
  const spec={...view.furnitureSpec({unit,show,places,inset,project}),legend:show.legend?legendEntries(sheetLegendKeys(scene)):[]};
  const furniture=furnitureOps(spec,sheetStyle(paletteId),size,size,mpp);
  let labels=[];
  try{labels=await view.pool.run('sheet-labels',{area:square,mpp,avoid:furnitureAvoid(furniture,square,mpp)},{priority:5});}catch{labels=[];}
  state.lastSheetFurniture={labels:labels.length,pieces:furniture.length};
  return sheetOverlay({square,size,labels:sheetLabels(labels,paletteId),furniture});
 }
 /* The illustrated sheet of `box` (made square) as an SVG or PNG file: {blob, size}. */
 async function drawSheet(kind,box,drawn,onBand,show=SHEET_SHOW){
  const doc=editor.doc;
  if(!doc||isSketch(doc))throw Error(t('Generate the city first.'));
  const square=squareBox(box),size=sheetPixels(square[2]-square[0]);
  const paletteId=view.style;
  const scene=illustratedScene(doc,square,{palette:paletteId,perspective:drawn,names:names(),castle:await castleOf(doc),cache,limit:EXPORT_LIMITS.features});
  const overlay=Object.values(show).some(Boolean)?await sheetFurniture(scene,square,size,paletteId,show):'';
  const svg=sceneSvg(scene,{limits:EXPORT_LIMITS,overlay});
  state.lastSheet={kind,bytes:svg.length};
  if(kind==='svg')return {blob:new Blob([svg],{type:'image/svg+xml'}),size:null};
  return {blob:await sheetPng(svg,size,onBand),size};
 }
 async function sheet(kind){
  const doc=editor.doc,note=node('city-sheet-note');
  if(!doc||isSketch(doc))return;
  await ctx.work(async()=>{
   try{
    note.textContent=t('Drawing the illustrated sheet…');
    await nextFrame();
    const {blob,size}=await drawSheet(kind,area(),perspective.checked,
     (done,total)=>{note.textContent=t('Drawing the illustrated sheet: {done} of {total} bands…',{done:number(done),total:number(total)});});
    const name=`${safeName(doc.header.name)} (${t('Illustrated')})`;
    saveBlob(blob,`${name}.${kind}`);
    note.textContent=kind==='svg'?t('Saved {name}.',{name:`${name}.svg`}):t('Saved {name}, {size} pixels a side.',{name:`${name}.png`,size:number(size)});
   }catch(error){fail('city-sheet-note',error);}
  });
 }
 // The same sheets from the map's Export dialog, in the style this panel has chosen.
 for(const kind of ['svg','png']){
  addExportFormat({id:`illustrated-${kind}`,label:kind==='svg'?'Illustrated SVG':'Illustrated PNG',
   choiceLabel:'Drawing mode',choices:[{value:'drawn',label:'Drawn in perspective'},{value:'flat',label:'Flat plan'}],
   get choice(){return perspective.checked?'drawn':'flat';},
   note:()=>t('The illustrated sheet of the area, drawn square as a printed town plan.'),
   furniture:true,
   run:async(_view,{area:box,choice,show})=>{
    const {blob}=await drawSheet(kind,box,choice==='drawn',undefined,show);
    return {parts:[blob],type:blob.type,ext:kind,label:t('Illustrated')};
   }});
 }

 /* The scene's reference to its city: a world's city by its place (the scene's link), a
    blank city by its id; and the view, in frame metres and metres a pixel. */
 function cityReference(box){
  const header=editor.doc.header,side=box[2]-box[0];
  const viewport={centre:[Math.round((box[0]+box[2])/2*100)/100,Math.round((box[1]+box[3])/2*100)/100],
   mpp:Math.max(.005,Math.min(1000,Math.round(side/Math.max(1,Math.min(...view.size))*10000)/10000))};
  if(state.worldId&&state.placeId)return {city:{viewport},link:{world_id:state.worldId,feature_id:state.placeId}};
  return {city:{city_id:header.id,viewport},link:null};
 }
 /* A Scene Studio scene of `box`. Resolves to the scene's metadata. */
 async function makeScene(box,name){
  const doc=editor.doc;
  // The scene refers to the saved city, so a city not yet saved is saved first.
  if(!state.saved||doc.header.id==='unsaved'||!doc.header.revision){
   await ctx.save();
   if(!state.saved)throw Error(t('Save the city first, then save it as a scene.'));
  }
  const source=settlementSource(editor.doc,box,{palette:view.style,perspective:perspective.checked,names:names(),castle:await castleOf(editor.doc),cache});
  const image=(await rasterise(source.svg,SCENE_PX)).toDataURL('image/png');
  const {city,link}=cityReference(box);
  const request_id=crypto.randomUUID().replaceAll('-','');
  const response=await fetch('/api/scenes',{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},
   body:JSON.stringify({name:String(name).slice(0,80),canvas:'square',settlement_source:source,image,request_id,city,...(link?{link}:{})})});
  const answer=await response.json().catch(()=>({}));
  if(!response.ok)throw Error(answer.error||t('The scene could not be saved.'));
  return answer.scene;
 }
 async function saveScene(){
  const doc=editor.doc,note=node('city-sheet-note'),open=node('city-scene-open');
  if(!doc||isSketch(doc))return;
  open.hidden=true;
  await ctx.work(async()=>{
   try{
    note.textContent=t('Saving the scene…');
    const box=squareBox(area());
    const scene=await makeScene(box,doc.header.name);
    open.href='/scene-studio.html?scene='+encodeURIComponent(scene.id);
    open.hidden=false;
    state.lastScene=scene.id;
    note.textContent=t('Saved {name} as a scene. Open it to add labels and hotspots, and to step inside its buildings.',{name:scene.name});
   }catch(error){fail('city-sheet-note',error);}
  });
 }
 // A scene may have been removed independently in the library. In that
 // case make its replacement and remember the new id on the same premises.
 async function openLinked(place,slot){
  const id=editor.doc.header.author?.buildings?.[place.anchor]?.scenes?.[slot];
  if(!id)return false;
  if(!state.saved)await ctx.save();
  if(!state.saved)return true;
  try{
   const response=await fetch('/api/scenes',{headers:{'X-Atlas-Session':token()}});
   if(!response.ok)throw Error(response.statusText);
   if(!(await response.json()).scenes.some(row=>row.id===id))return false;
  }catch(error){status(t('Something went wrong: {error}',{error:error.message||String(error)}));return true;}
  const href='/scene-studio.html?scene='+encodeURIComponent(id);
  if(globalThis.CartoVoxPage)CartoVoxPage.go(href);else location.href=href;
  return true;
 }
 async function linkScene(place,slot,id,label){
  await editor.run({type:'building.scene',place,slot,scene:id},label);
  await ctx.save();
  if(!state.saved)throw Error(t('The scene is saved. Save the city to keep the link to this building.'));
 }
 async function streetMap(id){
  const shape=ctx.featureShape(id);
  if(!shape?.place||await openLinked(shape.place,'street'))return;
  if(!state.saved)await ctx.save();
  if(!state.saved)return;
  const open=node('city-scene-open'),note=node('city-sheet-note');
  open.hidden=true;
  await ctx.work(async()=>{
   const [x,y]=shape.place.at,half=100*.3048;
   const box=[x-half,y-half,x+half,y+half];
   const {city,link}=cityReference(box);
   const features=cityFeatures(editor.doc,box,{names:names(),cache,battle:true});
   const name=`${editor.doc.header.name} · ${t('Street battle map')}`.slice(0,80);
   status(t('Saving the scene…'));
   const response=await fetch('/api/scenes/street',{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},
    body:JSON.stringify({city,link,look:view.style,name,geojson:{type:'FeatureCollection',features}})});
   const answer=await response.json().catch(()=>({}));
   if(!response.ok)throw Error(answer.error||t('The scene could not be saved.'));
   const scene=answer.scene;
   open.href='/scene-studio.html?scene='+encodeURIComponent(scene.id);
   open.hidden=false;
   state.lastScene=scene.id;
   await linkScene(shape.place,'street',scene.id,t('Street battle map here'));
   note.textContent=t('Made {inside}.',{inside:scene.name});
   status(note.textContent);
  });
 }
 /** A building's street as a scene, and its rooms as the scene inside it. */
 async function stepInside(id){
  const shape=ctx.featureShape(id),doc=editor.doc,note=node('city-sheet-note'),open=node('city-scene-open');
  if(!shape?.place||!doc)return;
  if(await openLinked(shape.place,'plans'))return;
  open.hidden=true;
  await ctx.work(async()=>{
   try{
    note.textContent=t('Making the scenes of this building…');
    status(note.textContent);
    const xs=shape.ring.map(p=>p[0]),ys=shape.ring.map(p=>p[1]);
    const centre=[(Math.min(...xs)+Math.max(...xs))/2,(Math.min(...ys)+Math.max(...ys))/2];
    const half=Math.max(BUILDING_SCENE_M,4*Math.max(Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys)))/2;
    const box=[centre[0]-half,centre[1]-half,centre[0]+half,centre[1]+half];
    const label=names()[id]||t('Building');
    // Load the shared material catalogue only when stepping inside.
    await import('./scene-textures.js');
    await globalThis.AtlasSceneTextures.ready();
    const floor_asset=globalThis.AtlasSceneTextures.asset('planks',undefined,{art_direction:view.style});
    const scene=await makeScene(box,`${doc.header.name} · ${label}`);
    const card=shape.typed?await buildingOccupants(editor.doc.header.id,shape.place.anchor,
     {district:shape.district,format:'names',worldId:state.placeId?state.worldId:null}):{};
    const residents=(card.household||card.staff||card.members||card.garrison||[]).slice(0,120)
     .map(p=>String(p.name||'').trim().slice(0,80)).filter(Boolean);
    const [x,y]=scenePercent(buildingScenePoint(shape.ring,centre),box,sceneSheetMetres(2*half));
    const response=await fetch(`/api/scenes/${encodeURIComponent(scene.id)}/interior`,{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},
     body:JSON.stringify({x,y,document:'composition',storeys:'auto',floor_asset,building_id:id,residents})});
    const answer=await response.json().catch(()=>({}));
    if(!response.ok)throw Error(answer.error||t('The building’s rooms could not be made.'));
    open.href='/scene-studio.html?scene='+encodeURIComponent(answer.scene.id);
    open.hidden=false;
    state.lastScene=answer.scene.id;
    await linkScene(shape.place,'plans',answer.scene.id,t('Step inside a building'));
    note.textContent=t('Made {inside}, inside {name}: open it, or its street, from Scene Studio.',{inside:answer.scene.name,name:scene.name});
    status(note.textContent);
   }catch(error){fail('city-sheet-note',error);status(error.message||String(error));}
  });
 }
 node('city-sheet-svg').addEventListener('click',()=>sheet('svg'));
 node('city-sheet-png').addEventListener('click',()=>sheet('png'));
 node('city-scene-save').addEventListener('click',saveScene);

 /* ---- food and water ------------------------------------------------------- */

 function rows(list,entries){
  list.replaceChildren();
  for(const [label,value] of entries){
   if(value===null||value===undefined)continue;
   const dt=document.createElement('dt'),dd=document.createElement('dd');
   dt.textContent=label;dd.textContent=value;list.append(dt,dd);
  }
 }
 const ha=v=>t('{ha} ha',{ha:number(Math.round(v))});
 /* Food and water are read on their own worker; an answer for a document that has
    since changed is dropped. */
 let worker=null,asked=0;
 const waiting=new Map();
 function ask(what,doc){
  if(!worker){
   worker=new Worker(new URL('./city-supply-worker.js',import.meta.url),{type:'module',name:'city-supply'});
   worker.onmessage=({data})=>{const job=waiting.get(data.id);if(!job)return;waiting.delete(data.id);data.error?job.reject(Error(data.error)):job.resolve(data.result);};
  }
  const id=++asked;
  return new Promise((resolve,reject)=>{
   waiting.set(id,{resolve,reject});
   worker.postMessage({id,what,doc:{header:doc.header,chunks:doc.chunks,height:doc.terrainFiles.height,water:doc.terrainFiles.water}});
  });
 }
 function showFood(){
  if(!food){rows(node('city-food-stats'),[]);return;}
  const {land,food:grain}=food;
  rows(node('city-food-stats'),[
   [t('People to feed'),number(land.population)],
   [t('Fields needed'),ha(land.required_hectares)],
   [t('Fields on the map'),ha(land.drawn_hectares)],
   [t('Fed from the map’s fields'),t('{people} {people|one:person|other:people}',{people:number(land.estimated_supported_people)})],
   [t('Fed from the wider region'),t('{people} {people|one:person|other:people}',{people:number(land.regional_supply_people)})],
   [t('Grain reserve'),t('{tonnes} t, six months',{tonnes:number(Math.round(grain.reserve_tonnes))})],
   [t('Granaries it needs'),number(grain.granaries_needed)],
   [t('Warehouses holding grain'),number(grain.granaries)],
   [t('Bread they hold'),t('{months} months',{months:decimalText(grain.months_stored.toFixed(1))})],
   [t('Mills to grind it'),number(grain.mills_needed)],
  ]);
  const parts=[t('A person eats from about {ha} ha of fields at full yield; this land yields {share}% of that.',{ha:land.hectares_per_person,share:Math.round(land.productivity*100)})];
  if(grain.dry)parts.push(t('The land is dry: its fields are watered by channels from the city’s water.'));
  parts.push(t('Planning assumptions, not measured yields.'));
  node('city-food-note').textContent=parts.join(' ');
 }
 function showWater(){
  if(!water){rows(node('city-water-stats'),[]);return;}
  const r=water.report;
  rows(node('city-water-stats'),[
   [t('Water needed'),t('{m3} m³ a day',{m3:number(Math.round(r.demand_m3_day))})],
   [t('Springs'),number(r.springs)],
   [t('Wells'),number(r.wells)],
   [t('Cisterns'),number(r.cisterns)],
   [t('Public fountains'),number(r.fountains)],
   [t('Wells in the squares'),number(r.square_wells)],
   [t('Water-wheel lifts'),number(r.lifts)],
   [t('Conduits'),t('{metres} m',{metres:number(r.pipe_m)})],
   [t('Aqueducts'),t('{metres} m',{metres:number(r.aqueduct_m)})],
   [t('People to an outlet'),r.people_per_outlet?number(r.people_per_outlet):'—'],
  ]);
  const notes=[t('Water runs downhill from its source to each fountain; where none stands high enough, the square has a well.')];
  if(water.warnings.length)notes.push(t('{count} {count|one:outlet|other:outlets} could not be fed or sited.',{count:water.warnings.length}));
  node('city-water-note').textContent=notes.join(' ');
 }
 function drawSupply(){
  supplyLayer.show({fields:node('city-food-show').checked&&food?food.fields:null,water:node('city-water-show').checked&&water?water.features:null});
 }
 async function readSupply(){
  const doc=editor.doc;
  const foodOpen=node('city-food').open||node('city-food-show').checked,waterOpen=node('city-water-network').open||node('city-water-show').checked;
  if(!doc||isSketch(doc)||!foodOpen&&!waterOpen){drawSupply();return;}
  const read=async(what,note,show)=>{
   node(note).textContent=what==='food'?t('Reading the city’s fields…'):t('Laying the city’s water network…');
   try{
    const result=await ask(what,doc);
    if(editor.doc!==doc)return;
    if(what==='food')food=result;else water=result;
    show();
   }catch(error){fail(note,error);}
   drawSupply();
  };
  await Promise.all([foodOpen?read('food','city-food-note',showFood):null,waterOpen?read('water','city-water-note',showWater):null]);
 }
 for(const id of ['city-food','city-water-network'])node(id).addEventListener('toggle',()=>{if(node(id).open)readSupply();});
 for(const id of ['city-food-show','city-water-show'])node(id).addEventListener('change',()=>{
  if((id==='city-food-show'&&!food)||(id==='city-water-show'&&!water))readSupply();else drawSupply();
 });

 /* ---- how the city grew ------------------------------------------------------ */

 const range=node('city-growth-step');
 function showStep(k,{fromStrip=false}={}){
  if(!growth)return;
  step=Math.max(0,Math.min(growth.steps.length-1,k));
  range.value=String(step+1);
  const s=growth.steps[step],last=step===growth.steps.length-1;
  node('city-growth-title').textContent=t('{n} of {count} · {title}',{n:step+1,count:growth.steps.length,title:growth.kind==='eras'?s.title:t(s.title)});
  // "About" reads as a round figure: 97,001 people was the sum of every
  // house's share, said to the person.
  const about=Math.abs(s.people)>=1000?Number(Number(s.people).toPrecision(3)):Math.round(s.people);
  const parts=[t('{standing} of {total} buildings standing, about {people} {people|one:person|other:people}.',{standing:number(s.buildings),total:number(growth.total),people:number(about)})];
  if(s.walls.length)parts.push(s.walls.length===1?t('1 wall circuit stands.'):t('{count} {count|one:wall circuit stands|other:wall circuits stand}.',{count:s.walls.length}));
  if(growth.kind==='stages'&&step===0&&growth.nucleus){
   const began={harbour:t('It began as a hamlet on the shore where boats put in.'),ford:t('It began as a hamlet where its road crossed the river.'),
    castle:t('It began as a hamlet under a castle on the high ground.'),temple:t('It began as a hamlet round a holy place.'),
    crossroads:t('It began as a hamlet where its roads met.')}[growth.nucleus.kind];
   if(began)parts.push(began);
   if(growth.planned)parts.push(t('It was laid out as a grid on its main road.'));
  }
  if(growth.kind==='stages'&&step>0&&s.built)parts.push(t('{count} of them raised in this stage.',{count:number(s.built)}));
  if(s.fire)parts.push(t('{count} buildings burnt in {year} ({title}): the burnt quarter, rebuilt by the next stage.',{count:number(s.burnt),year:yearText(s.fire.year),title:eventTitle(s.fire)}));
  // The years the world's history gives the step, and the history's events in them.
  if(s.years){
   const {from,to}=s.years,founded=growth.chronicle?.founded;
   const span=from!==null&&to!==null?t('From {from} to {to}.',{from:yearText(from),to:yearText(to)})
    :from!==null?t('From {from}.',{from:yearText(from)}):to!==null?t('Before {to}.',{to:yearText(to)}):null;
   const lead=[];
   if(step===0&&Number.isFinite(founded))lead.push(growth.kind==='stages'?t('Founded in {year}.',{year:yearText(founded)}):t('Founded in {year}: the old town stands where it was first settled.',{year:yearText(founded)}));
   if(span)lead.push(span);
   parts.unshift(...lead);
   if(s.events?.length)parts.push(t('In its history: {events}.',{events:s.events.slice(0,4).map(e=>`${yearText(e.year)} ${eventTitle(e)}`).join('; ')}));
  }
  if(growth.inferred)parts.push(t('Read from the plan: every building’s age is the walk to it from the market. Not simulated.'));
  node('city-growth-note').textContent=parts.join(' ');
  node('city-growth-keep').hidden=last;
  view.host.classList.toggle('is-past',!last);
  mask.show(growth,last?null:step);
  // The eras strip and the author's plan show the same era.
  if(growth.kind==='eras'&&!fromStrip){editor.eraView=last?null:step;ctx.redraw();ctx.renderEras?.();}
  else if(growth.kind==='stages'&&!fromStrip&&Number.isInteger(s.era)){editor.eraView=last?null:s.era;ctx.redraw();ctx.renderEras?.();}
 }
 function readGrowth(){
  const doc=editor.doc;
  stop();
  // The city as it stands now stays the city as it stands now: a town grown from 800
  // to 40,000 people gains eras, and the step it showed (its last of two) became the
  // second of three, masking every new district as built later.
  const wasLast=!!growth&&step===growth.steps.length-1;
  growth=null;
  const section=node('city-growth');
  section.hidden=!doc||isSketch(doc)||isCastleDoc(doc);
  if(section.hidden){mask.show(null);view.host.classList.remove('is-past');return;}
  try{growth=growthSteps(doc,{cache});}catch(error){node('city-growth-note').textContent=error.message||String(error);mask.show(null);return;}
  range.max=String(growth.steps.length);
  showStep(step===null||wasLast?growth.steps.length-1:Math.min(step,growth.steps.length-1));
 }
 function stop(){
  if(timer){clearTimeout(timer);timer=null;}
  const play=node('city-growth-play');
  play.setAttribute('aria-pressed','false');play.textContent=t('Play');
 }
 function play(){
  if(timer){stop();return;}
  if(!growth)return;
  const playButton=node('city-growth-play');
  playButton.setAttribute('aria-pressed','true');playButton.textContent=t('Stop');
  let k=step>=growth.steps.length-1?0:step;
  const tick=()=>{
   showStep(k);
   if(k>=growth.steps.length-1){stop();return;}
   k+=1;timer=setTimeout(tick,PLAY_MS);
  };
  tick();
 }
 range.addEventListener('input',()=>{stop();showStep(Number(range.value)-1);});
 node('city-growth-play').addEventListener('click',play);
 node('city-growth-keep').addEventListener('click',async()=>{
  if(!growth||step===null)return;
  const people=Math.max(1,growth.steps[step].people);
  if(!await askAuthor(t('Plan the city again for {people} {people|one:person|other:people}, the city as it stood then? Undo puts it back.',{people:number(people)})))return;
  step=null;
  ctx.run({type:'city.set',changes:{population:people}},t('Plan for {people} {people|one:person|other:people}',{people:number(people)}));
 });

 /* ---- the open document ------------------------------------------------------ */

 let pending=null;
 /** The document changed (opened, edited, undone): its readings are made again. */
 function refresh({opened=false}={}){
  const doc=editor.doc,planned=!!doc&&!isSketch(doc);
  node('city-supply').hidden=!planned;
  node('city-sheets').hidden=!planned;
  if(opened){
   step=null;food=null;water=null;castleParts=null;
   node('city-scene-open').hidden=true;node('city-sheet-note').textContent='';
   node('city-food-show').checked=false;node('city-water-show').checked=false;
   supplyLayer.show({fields:null,water:null});
  }
  clearTimeout(pending);
  // Readings wait for the edit to settle, so dragging a slider does not read the city at every step.
  pending=setTimeout(()=>{readGrowth();if(planned)readSupply();else{food=null;water=null;drawSupply();}},opened?0:250);
 }
 /** "Show the city then" on the eras strip: the growth view goes to that era. */
 function showEra(k){
  if(!growth||(growth.kind!=='eras'&&growth.kind!=='stages'))return false;
  // A city grown in stages shows an era as it stood at the era's last stage.
  const at=k===null?growth.steps.length-1:growth.kind==='stages'?growth.steps.reduce((j,st,i)=>st.era===k?i:j,growth.steps.length-1):k;
  showStep(at,{fromStrip:true});
  return true;
 }
 return {refresh,stepInside,streetMap,showEra,makeScene,area,get growth(){return growth;},get step(){return step;},get food(){return food;},get water(){return water;}};
}

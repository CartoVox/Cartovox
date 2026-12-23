/* SPDX-License-Identifier: MIT
 * CartoVox city builder page (Delta V15): plan a city, shape it, and explore it.
 *
 * The engine runs on a pool of city-worker.js workers and the tiles on a pool of
 * city-tile-worker.js workers; this page orchestrates (cartovox-city.js), composites
 * (city-view.js), and edits through commands (city-editor.js): the tools
 * (city-tools-*.js) draw the author's plan over the map, the inspector
 * (city-inspector.js) shows and changes what is selected, the eras strip (city-eras.js)
 * sets out how the city grew, and every change can be undone (city-history.js). Every
 * change the author makes is planned by the engine at once, district by district; the
 * city's names come from the world (city-names.js).
 *
 * This page is the entry for every settlement: a world's place (?world_id&place, its
 * saved city when it has one, on its region map's ground with &region), a saved city
 * (?city), a blank city (drawn on before its first plan, or generated from the form), or
 * a scene made with the earlier settlement maker (?scene), planned again from its recipe.
 * &view=x,y,mpp opens the map there (a scene's view of its city).
 *
 * What Settlement Studio gave city builders carries on here: a castle or keep on its own
 * (city-castle.js), the illustrated sheet, "Save as a scene" and "Step inside a
 * building", the food and fields and the water network, and how the city grew
 * (city-panels.js).
 */
import {WorkerPool,poolRunner,defaultPoolSize} from './cartovox-city-pool.js';
import {generateCity,DEADLINE_MS} from './cartovox-city.js';
import {fieldToDocument,fieldFromSite,fieldFromDocument,SALT_REGIME} from './cartovox-city-terrain.js';
import {looksLikeTownsmith,importTownsmith} from './cartovox-city-townsmith.js';
import {listCities,loadCity,createCity,saveCity,citySite} from './cartovox-city-store.js';
import {namedFeatures,toName,mergeNames,requestNames,rosterNames,tongueFits,headlineFeatures,oldTownCore} from './city-names.js';
import {districtNames} from './cartovox-city-labels.js';
import {buildingPlace,decodeChunk,parseFeatureId,ringOf} from './cartovox-city-doc.js';
import {CityView} from './city-view.js';
import {CityHistory} from './city-history.js';
import {CityEditor,nextId,DISTRICT_TYPE,POPULATION_PRESETS,POPULATION_MAX,populationFromSlider,sliderFromPopulation,
 districtRing,fullIntent,cityStats,unusualDensity,siteExtentFor,plannedDistrictStats,districtTypeLabel,shortcutFor,ringArea,lineLength,isSketch,isCastleDoc,sketchCity,planInput,castleGround,drawnOnBlank,namesTable,widerGround,askBeforePlanning,pageMemoryGB,ASK_FROM_PEOPLE,
 terrainEditAt,movedTerrainEdit,WATER_OPS} from './city-editor.js';
import {quickTown} from './city-quick.js';
import {siteEditsFor,sitePort,siteOf} from './city-tools-sites.js';
import {layoutControls} from './city-layout.js';
import {CITY_STYLES,CITY_STYLE_IDS,CITY_CULTURES,architecture} from './cartovox-city-styles.js';
import {cityLayers} from './city-layers-panel.js';
import {resolveEras} from './cartovox-city-footprint.js';
import {cityOverview} from './city-minimap.js';
import {CityOverlay,vertexEdit,authorCommands,transformRing,transformIntent} from './city-tools-overlay.js';
import {createDistrictTool} from './city-tools-district.js';
import {createArterialTool} from './city-tools-arterial.js';
import {createWallsTool} from './city-tools-walls.js';
import {createPlazaTool,createLandmarkTool} from './city-tools-place.js';
import {createTerrainTool} from './city-tools-terrain.js';
import {createLakeTool,createRiverTool} from './city-tools-water.js';
import {createMeasureTool} from './city-tools-measure.js';
import {createObjectPanel} from './city-object-panel.js';
import {purposeOf} from './city-purposes.js';
import {followPremises,useColumns} from './cartovox-city-premises.js';
import {boundServices} from './city-services.js';
import {createInspector} from './city-inspector.js';
import {createEraStrip} from './city-eras.js';
import {createPanels} from './city-panels.js';
import {createPlotTool} from './city-tools-plot.js';
import {createUnderground} from './city-underground.js';
import {createGazetteer,addressText} from './city-gazetteer.js';
import {chunkPeople} from './cartovox-city-plots.js';
import {sayNote} from './cartovox-settlement-notes.js';
import {townShortfall} from './cartovox-city-commands.js';
import {createAbout} from './city-about.js';
import {createShowcase} from './city-showcase.js';
// A figure from toFixed in the reader's decimal mark (web/formatting.js).
const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

/* The castle planner's styles, by name (cartovox-settlement-castle.js CASTLE_STYLES). */
const CASTLE_STYLE_NAMES={motte:'Motte and bailey',keep:'Stone keep castle',concentric:'Concentric castle',spur:'Hill or spur castle'};

const node=id=>document.getElementById(id);
const t=(key,values={})=>{
 const live=globalThis.__atlasInterfaceLanguage;
 // A key's |context is never shown: a context of any words ("Lane|street-rank" read as
 // that whole text before the page's language had loaded).
 return live?live.t(key,values):key.replace(/\|[^|{}]*$/,'').replace(/\{(\w+)\}/g,(whole,name)=>name in values?String(values[name]):whole);
};
const number=value=>Number(value).toLocaleString(document.documentElement.lang||undefined);
const status=text=>{
 node('city-status').textContent=text;
 // Mirrored on the map while work runs (the chip is hidden from readers: the status line speaks).
 node('city-busy').textContent=text;
};
function ask(question){
 const dialog=node('city-ask');
 node('city-ask-text').textContent=question;
 dialog.returnValue='cancel';
 return new Promise(resolve=>{
  dialog.addEventListener('close',()=>resolve(dialog.returnValue==='ok'),{once:true});
  dialog.showModal();
 });
}

const params=new URLSearchParams(location.search);
/* `view=x,y,mpp`: where to open the map, in frame metres and metres a pixel. */
function viewParam(text){
 const parts=String(text||'').split(',').map(Number);
 return parts.length===3&&parts.every(Number.isFinite)&&parts[2]>0?{centre:[parts[0],parts[1]],mpp:parts[2]}:null;
}
const layoutForm=layoutControls(node('city-layout'),t);
const state={doc:null,worldId:params.get('world_id')||null,placeId:params.get('site')||params.get('place')||null,
 region:params.get('region')||null,openAt:viewParam(params.get('view')),site:null,busy:false,saved:true,timings:null,storedBytes:null,
 // While a great many names are on their way: what the status line says meanwhile, and
 // what it says once they are in.
 naming:null,afterNaming:'',ranAt:0,shownTarget:null,
 // Districts whose chunk changed since the last save; a save sends only these.
 dirty:new Set(),wholeDirty:false,
 // The tongue the city's names are in ({id, label, source}); a blank city's families to choose from.
 tongue:null,families:[]};
const INSPECTOR_KEY='cartovox.cityInspectorOpen';
function savedInspectorOpen(){
 try{
  const raw=localStorage.getItem(INSPECTOR_KEY);
  if(raw==='true')return true;
  if(raw==='false')return false;
 }catch(_error){}
 return null;
}
function rememberInspectorOpen(open){
 try{localStorage.setItem(INSPECTOR_KEY,String(Boolean(open)));}catch(_error){}
}
// The top-left title and current rail link carry no redundant "City builder" tooltip.
const headingEl=document.querySelector('.studio-head h1');
if(headingEl)headingEl.title='';
const currentRail=document.querySelector('.city-rail-hierarchy');
if(currentRail)currentRail.title='';

const compactPanels=matchMedia('(max-width: 1280px)');
const settingsPanel=node('city-settings-panel'),settingsButton=node('city-settings-toggle');
const inspectPanel=node('city-inspection-panel'),inspectReopen=node('city-inspection-reopen');
let syncViewClearance=()=>{};
function showSettings(open){
 if(open&&!state.doc&&compactPanels.matches&&!inspectPanel.hidden)autoInspector(false);
 settingsPanel.hidden=!open;
 settingsPanel.closest('.city-builder-layout')?.classList.toggle('settings-open', open);
 settingsButton.setAttribute('aria-expanded',String(open));
 if(!open&&settingsPanel.contains(document.activeElement))settingsButton.focus();
}
const quick=quickTown(node,t,showSettings);
settingsButton.addEventListener('click',()=>showSettings(settingsPanel.hidden));
node('city-view').addEventListener('pointerdown',()=>showSettings(false));
node('city-settings-close').addEventListener('click',()=>showSettings(false));
let rememberDock=true;
const showInspector=globalThis.CartoVoxCanvasDesk.dock({
 panel:inspectPanel,toggle:node('city-inspection-toggle'),reopen:inspectReopen,close:node('city-inspection-close'),
 change(open){
  if(open&&!state.doc&&compactPanels.matches)showSettings(false);
  if(rememberDock)rememberInspectorOpen(open);
  syncViewClearance();
 }
});
function toggleInspector(){showInspector(inspectPanel.hidden);}
function autoInspector(open){
 rememberDock=false;
 showInspector(open);
 rememberDock=true;
}
function fitPanels(){autoInspector(savedInspectorOpen()??!compactPanels.matches);}
compactPanels.addEventListener('change',fitPanels);
fitPanels();
const tabs=inspectPanel.querySelector('[role="tablist"]');
function activateTab(tab,open=true){
 for(const button of tabs.children){
  const active=button===tab;
  button.tabIndex=active?0:-1;
  button.setAttribute('aria-selected',String(active));
  node(button.getAttribute('aria-controls')).hidden=!active||!state.doc;
 }
 inspectPanel.scrollTop=0;
 if(open)autoInspector(true);
}
for(const tab of tabs.children)tab.addEventListener('click',()=>activateTab(tab));
globalThis.CartoVoxCanvasDesk.tabKeys(tabs,activateTab);
node('city-roll-seed').addEventListener('click',()=>{
 const seed=node('city-seed');
 seed.value=String(crypto.getRandomValues(new Uint32Array(1))[0]>>>1);
 seed.dispatchEvent(new Event('input',{bubbles:true}));
});
if(state.worldId){
 const rail=document.querySelector('.city-app-rail');
 rail.querySelector('.city-rail-layers').search=new URLSearchParams({world_id:state.worldId});
 rail.querySelector('.city-rail-grid').search=new URLSearchParams({world_id:state.worldId});
}
/* The engine's workers are stopped once they have been idle a few seconds: each keeps
   what its last plan left until its heap is collected, and a metropolis's left some
   600 MB across them, enough with the tiles to run a small machine's page out of memory. */
const ENGINE_IDLE_MS=4000;
const newEngine=()=>new WorkerPool(new URL('./city-worker.js',import.meta.url),{name:'city-engine',idleMs:ENGINE_IDLE_MS});
let engine=newEngine();
const tiles=new WorkerPool(new URL('./city-tile-worker.js',import.meta.url),{name:'city-tiles',size:Math.max(1,Math.min(defaultPoolSize(),4))});
const layerPool=cityLayers(tiles,t);
const view=new CityView(node('city-view'),{pool:layerPool,toolsHost:node('city-map-bar')});
view.addEventListener('choose-style',({detail:palette})=>runCommand({type:'city.look',palette},t('City look')));
for(const field of document.querySelectorAll('[data-city-furniture]')){
 field.addEventListener('change',()=>view.setFurniture({[field.dataset.cityFurniture]:field.checked}));
}
syncViewClearance=()=>{
 const panel=node('city-inspection-panel'),host=node('city-view');
 if(!panel||!host)return view.setRightClearance(0);
 if(panel.hidden){
  // Put away, the panel leaves its handle on the map's right edge: the key, compass
  // and title keep clear of it (on a phone it sat on the key or a long city name).
  const tab=inspectReopen&&!inspectReopen.hidden?inspectReopen.getBoundingClientRect():null;
  const h=host.getBoundingClientRect();
  view.setRightClearance(tab&&tab.width>0?Math.max(0,h.right-tab.left)+8:0);
  return;
 }
 const p=panel.getBoundingClientRect(),h=host.getBoundingClientRect();
 const overlap=p.width>0&&p.height>0?Math.max(0,h.right-p.left):0;
 // A panel covering most of a narrow view lies over the map: the furniture keeps its own
 // places under it (whole, and back in sight when the panel closes) rather than being
 // crowded into the sliver beside it, over the key's left edge and onto the title.
 const overlays=overlap>h.width/2;
 view.setRightClearance(overlap>0&&!overlays?overlap+8:0);
};
if(typeof ResizeObserver==='function'){
 const clearObserver=new ResizeObserver(syncViewClearance);
 clearObserver.observe(node('city-inspection-panel'));
 clearObserver.observe(node('city-view'));
}
syncViewClearance();
const history=new CityHistory({onChange:()=>{renderHistory();controls();}});
const editor=new CityEditor({history,runner:poolRunner(engine),generate:generateCity});
globalThis.CartoVoxCanvasDesk.editing(view.input,{
 rail:node('city-tools'),layers:()=>layerPool.layers(view),overview:cityOverview(view,editor),
 dismissMenu(){
  const more=view.moreMenu;
  if(more&&!more.items.hidden){more.open(false);more.button.focus();}
  else if(!node('city-quick').hidden)quick.dismiss();
  else if(!settingsPanel.hidden)showSettings(false);
  else return false;
  return true;
 },
 target({kind,id}){
  const doc=editor.doc,item=doc.header.intent?.[kind]?.find(row=>row.id===id);
  const editable=!!item&&['districts','landmarks','plazas','walls','arterials'].includes(kind)
   &&(kind!=='districts'||item.polygon);
  return {editable,rotatable:editable&&kind!=='landmarks'&&item.shape!=='round',select(){
   if(editor.doc!==doc||editor.busy)return false;
   const feature=['buildings','streets','blocks','lots','trees'].includes(kind);
   editor.select({kind:feature?'feature':kind,id});
   return true;
  }};
 }
});
// The districts being filled, while they are: once the change is made the line says what
// was done, whoever ran it (the Inspector, the eras, the lake panel run the editor
// directly), and an edit that failed leaves it Ready, not on "Filling districts: 1 of 1".
let filling=null;
const fillingShown=()=>filling!==null&&node('city-status').textContent===filling;
editor.onProgress=({stage,done,total})=>{if(stage==='fill')status(filling=t('Filling districts: {done} of {total}',{done,total}));};
editor.addEventListener('change',({detail:{label}})=>{if(fillingShown())say(label?t('{change}.',{change:label}):t('Ready.'));filling=null;});
editor.addEventListener('idle',()=>setTimeout(()=>{if(fillingShown())status(t('Ready.'));filling=null;},0));

const LOD_NAMES={overview:()=>t('Overview'),blocks:()=>t('Blocks'),buildings:()=>t('Buildings'),full:()=>t('Full detail')};

/* ---- chunk features on the page: decoded once per district revision ------ */

const decoded=new Map();// district id → {sha, chunk}
function chunkOf(district){
 const doc=editor.doc,entry=doc?.header.plan.districts.find(d=>d.id===district);
 if(!entry)return null;
 const hit=decoded.get(district);
 if(hit&&hit.sha===entry.sha256)return hit.chunk;
 const bytes=doc.chunks.get(district);
 if(!bytes)return null;
 const chunk=decodeChunk(bytes);
 decoded.set(district,{sha:entry.sha256,chunk});
 return chunk;
}
function featureIndex(chunk,cls,serial){
 const t=chunk[cls];
 if(serial<t.count&&t.serial[serial]===serial)return serial;
 return t.serial.indexOf(serial);
}
function featureShape(id){
 const parsed=parseFeatureId(id);
 if(!parsed)return null;
 const chunk=chunkOf(parsed.district);
 if(!chunk)return null;
 const i=featureIndex(chunk,parsed.cls,parsed.serial);
 if(i<0||parsed.cls==='props')return null;
 return {cls:parsed.cls,ring:ringOf(chunk,parsed.cls,i),
  ...(parsed.cls==='buildings'?{place:buildingPlace(chunk,i),typed:!!useColumns(chunk),district:parsed.district}:{})};
}
/* A street's class in the words its rank goes by: high road, main street, street, lane,
   alley, and the country track the roads in run on as. */
const STREET_RANK={royal:'High road',main:'Main street|street-rank',town:'Street',local:'Lane|street-rank',alley:'Alley|street-rank',trail:'Track'};
/* What a piece of street does, in the Inspector's words: the engine's own roles (a lane,
   a bridge, a road in) were shown as they are stored ("lane", "approach"). */
const STREET_ROLE={street:'Street',lane:'Lane',quay:'Quay',bridge:'Bridge',approach:'Road into the town',main:'Main street|street-rank',
 loop:'Loop',back:'Back lane','outer-ring':'Ring road'};
/* A building's kind, a block's ward, a roof's form and its material, in words. */
const BUILDING_KIND_LABEL={house:'House',church:'Church',stall:'Market stall',barn:'Barn',mill:'Mill',inn:'Inn',hall:'Hall',warehouse:'Warehouse',
 works:'Works',tower:'Tower',gatehouse:'Gatehouse',keep:'Keep',kitchen:'Kitchen',chapel:'Chapel',stable:'Stable',forge:'Forge',granary:'Granary',abbey:'Abbey'};
const WARD_LABEL={residential:'Houses',market:'Market',green:'Green',garden:'Garden',craft:'Craftsmen',townhouse:'Town houses',gentry:'Gentry',manor:'Manor',
 temple:'Temple',docks:'Docks',slum:'Slum',toft:'Crofts',smithy:'Forge',shambles:'Shambles',guild:'Guild hall',warehouse:'Warehouse',industry:'Industry',
 farm:'Farm',tannery:'Tannery',suburb:'Suburb',cemetery:'Cemetery',estate:'Estate',barracks:'Barracks',civic:'Civic buildings',university:'University',park:'Park'};
const ROOF_FORM_LABEL={gable:'Gabled',rect:'Gabled',hip:'Hipped',flat:'Flat',courtyard:'Round a courtyard'};
const MATERIAL_LABEL={thatch:'Thatch',tile:'Clay tile',shingle:'Wooden shingle',slate:'Slate',plaster:'Plaster',lead:'Lead',copper:'Copper',canvas:'Canvas|roof-material'};
/* A stored word the Inspector has no label for, readable: "salt-house" as "Salt house". */
const readable=word=>{const text=String(word??'').replace(/[-_]+/g,' ').trim();return text?text[0].toUpperCase()+text.slice(1):'';};
const labelled=(table,word)=>table[word]?t(table[word]):readable(word);
/* A house of prayer in the words of the city's tradition: a medina's is a mosque. */
const worshipWord=()=>editor.doc?.header?.recipe?.cityStyle==='walled-medina'?'Mosque':'Church';
let districtTitles=null;
/** A district as the map names it: its name, else the name its label shows, never its id. */
function districtTitle(id){
 const doc=editor.doc;
 if(!doc)return '';
 const own=nameOf(id);
 if(own)return own;
 if(districtTitles?.header!==doc.header||districtTitles.names!==doc.names){
  let titles={};
  try{titles=districtNames(doc.header,doc.names?.names||{},groundField());}catch{titles={};}
  districtTitles={header:doc.header,names:doc.names,titles};
 }
 const entry=doc.header.plan.districts.find(d=>d.id===id);
 if(entry?.type==='castle')return doc.header.name;
 // The city's own main roads are drawn as one network of their own.
 if(entry?.type==='network')return t('Arterial roads');
 return districtTitles.titles[id]||t(districtTypeLabel(entry)||'District');
}
function featureDetails(id){
 const parsed=parseFeatureId(id);
 const chunk=parsed&&chunkOf(parsed.district);
 if(!chunk)return null;
 const i=featureIndex(chunk,parsed.cls,parsed.serial);
 if(i<0)return null;
 const table=chunk[parsed.cls],en=(name,code)=>chunk.enums[name]?.[code]??String(code);
 const ring=parsed.cls==='props'?null:ringOf(chunk,parsed.cls,i);
 const out={cls:parsed.cls,district:parsed.district,lockable:parsed.cls==='streets'||parsed.cls==='buildings',rows:[]};
 const people=chunk.extra.find(([name])=>name==='buildings.people')?.[2]||null;
 const castle=editor.doc?.header.plan.districts.find(d=>d.id===parsed.district)?.type==='castle';
 if(parsed.cls==='buildings'){
  const kind=en('buildings.kind',table.kind[i]),worship=kind==='church'||kind==='abbey'||kind==='chapel';
  const kindLabel=kind==='church'?t(worshipWord()):labelled(BUILDING_KIND_LABEL,kind);
  out.purpose=purposeOf(chunk,i,t);
  out.scenes=editor.doc.header.author?.buildings?.[buildingPlace(chunk,i).anchor]?.scenes;
  out.title=out.purpose?.label||kindLabel||t('Building');
  const address=gazetteer.result?gazetteerAddress(id):null;
  const holes=chunk.extra.find(([name])=>name==='buildings.hole_offsets');
  const courtyard=!!holes&&holes[2][i+1]>holes[2][i];
  const forms=chunk.extra.find(([name])=>name==='buildings.form');
  const form=forms?chunk.enums['buildings.form']?.[forms[2][i]]:null;
  const material=en('buildings.material',table.material[i]);
  // A church's roof is its nave's: what the planner calls its house forms says nothing of it.
  const roof=worship?null:courtyard?'courtyard':form||en('buildings.roof',table.roof[i]);
  out.rows=[[t('Kind'),kindLabel],[t('Storeys'),table.storeys[i]],
   [t('Roof'),roof?labelled(ROOF_FORM_LABEL,roof):null],
   [t('Roof material'),material==='default'?t('By climate'):labelled(MATERIAL_LABEL,material)],
   [t('Footprint'),t('{m} m²',{m:number(Math.round(ringArea(ring)))})],
   [t('People'),people?number(people[i]):null],[t('Address'),address?addressText(address,t):null]];
  const service=boundServices(editor.doc).byFeature.get(id);
  if(out.purpose?.use==='inn'){
   out.nameId=id+':sign';
   out.title=nameOf(out.nameId)||out.title;
  }
  if(service){
   const inn=service.kind==='inn';
   out.nameId=inn?id+':sign':id;
   out.title=nameOf(out.nameId)||service.name||out.title;
   out.rows.unshift([t('Keeper'),nameOf(id+':keeper')||service.keeper]);
   if(inn&&service.name&&state.worldId&&state.placeId&&!state.region){
    out.openInn=async ()=>{
     await import('./town-services.js');
     globalThis.AtlasTownServices.open({worldId:state.worldId,place:{id:state.placeId,name:editor.doc.header.name},inn:service.index});
    };
   }
  }
  const lot=table.lot[i];
  if(lot<chunk.lots.count)out.lot=`${parsed.district}:lot:${chunk.lots.serial[lot]}`;
 }else if(parsed.cls==='streets'){
  out.title=nameOf(id)||t('Street');
  const cls=en('streets.class',table.class[i]),role=en('streets.role',table.role[i]);
  // A castle's ways run from its gate through its baileys: no alley of a town.
  const rank=castle&&role!=='approach'?(role==='bridge'?'Bridge':'Way through the castle'):STREET_RANK[cls];
  const roleLabel=labelled(STREET_ROLE,role);
  out.rows=[[t('Class'),rank?t(rank):readable(cls)],[t('Role'),!castle&&role!=='street'&&roleLabel&&roleLabel!==(rank?t(rank):'')?roleLabel:null],
   [t('Width'),t('{m} m',{m:decimalText(table.width[i].toFixed(1))})],[t('Length'),t('{m} m',{m:number(Math.round(lineLength(ring)))})],
   [t('Stepped'),table.flags[i]&1?t('Yes'):null]];
 }else if(parsed.cls==='lots'){
  out.title=t('Plot');
  out.rows=[[t('Area'),t('{m} m²',{m:number(Math.round(ringArea(ring)))})],[t('Street front'),table.flags[i]&1?t('Yes'):t('No')]];
  // The people of the houses on the plot, when the district counts them house by house.
  if(people){let n=0;for(let b=0;b<chunk.buildings.count;b++)if(chunk.buildings.lot[b]===i)n+=people[b];out.people=n;}
 }else if(parsed.cls==='blocks'){
  out.title=t('Block');
  out.rows=[[t('Ward'),labelled(WARD_LABEL,en('blocks.ward',table.ward[i]))],[t('Area'),t('{m} m²',{m:number(Math.round(ringArea(ring)))})]];
 }else{
  out.title=t('Feature');
 }
 out.districtName=districtTitle(parsed.district);
 out.rows.push([t('District'),out.districtName]);
 return out;
}
let groundCache=null;
/* The open city's ground, read once a terrain. */
function groundField(){
 const doc=editor.doc;
 if(!doc)return null;
 if(!groundCache||groundCache.doc!==doc.terrainFiles){
  const field=doc.terrain||fieldFromDocument(doc.header.terrain,doc.terrainFiles.height,doc.terrainFiles.water);
  groundCache={doc:doc.terrainFiles,field};
 }
 return groundCache.field;
}
function groundAt(p){
 const field=groundField();
 if(!field)return null;
 const [x,y,w,h]=field.extent;
 if(p[0]<x||p[1]<y||p[0]>x+w||p[1]>y+h)return null;
 return {height:field.heightAt(p),slope:field.slopeAt(p),buildable:field.buildable(p)};
}

/* The plot under a frame point, as a feature id, or null: read from the page's decoded
   chunks of the districts whose box holds it. */
function lotAt(p){
 const doc=editor.doc;
 if(!doc)return null;
 for(const d of doc.header.plan.districts){
  const b=d.bbox;
  if(d.type==='network'||!b||p[0]<b[0]||p[0]>b[2]||p[1]<b[1]||p[1]>b[3])continue;
  const chunk=chunkOf(d.id);
  if(!chunk)continue;
  const lots=chunk.lots;
  for(let i=0;i<lots.count;i++){
   const ring=ringOf(chunk,'lots',i);
   if(insideRing(p,ring))return `${d.id}:lot:${lots.serial[i]}`;
  }
 }
 return null;
}
function insideRing(p,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}
/* A building's address from the gazetteer last read ("12 Mill Street"), or null. */
function gazetteerAddress(id){
 return gazetteer.result?.book?.[id]||gazetteer.result?.entries.find(e=>e.id===id)?.address||null;
}

/* ---- tools ------------------------------------------------------------ */

const nameOf=id=>editor.doc?.names?.names?.[id]||'';
const overlay=new CityOverlay(node('city-view'),{view,editor,featureShape,chunkOf,nameOf,ground:groundField,outline:()=>settings.districtMode==='outline'});
const author=authorCommands({editor,view,run:runCommand,nextId,t});
Object.assign(view.input.adapter.commands,author);
view.input.adapter.selectionBox=()=>{
 const layer=overlay.layers.selection;
 if(!layer.childElementCount)return null;
 const {x,y,width,height}=layer.getBBox();
 return [x,y,x+width,y+height];
};
const settings={districtType:'docks',pattern:null,density:null,era:'',districtMode:'lasso',roadClass:'high',crossing:'none',roadLocked:true,
 towers:60,plazaSize:'medium',plazaShape:'square',landmarkKind:'cathedral',terrainOp:'raise',waterKind:'sea',terrainWidth:{river:40,canal:14},terrainRadius:400,terrainHeight:40,
 contourLevel:20,heightmapLow:0,heightmapHigh:200,fillMode:'sea',fillLevel:null,fillKind:{sea:'sea',flood:'lake'}};
const toolContext={t,editor,overlay,view,settings,number,
 say:status,
 run(command,label){
  // The planner resolves automatic circuits by era id. Blank means the
  // current footprint, including when the town uses implicit growth eras.
  if(command.collection==='walls'&&command.item?.circuit==='auto'&&!command.item.era){
   const h=editor.doc.header;
   const era=resolveEras(h.intent?.eras,h.recipe.settlement.population).at(-1).id;
   command={...command,item:{...command.item,era}};
  }
  return runCommand(command,label);
 },
 refreshOptions:()=>renderOptions(),
 redraw:()=>overlay.draw(),
 ground:groundField,
 showEra:k=>panels.showEra(k),
 lockedName:id=>(editor.doc?.names?.locked||[]).includes(id),
 newName:row=>newFeatureName(row),
};
const tools={
 district:createDistrictTool(toolContext),
 arterial:createArterialTool(toolContext),
 walls:createWallsTool(toolContext),
 plaza:createPlazaTool(toolContext),
 landmark:createLandmarkTool(toolContext),
 terrain:createTerrainTool(toolContext),
 lake:createLakeTool(toolContext),
 river:createRiverTool(toolContext),
 measure:createMeasureTool(toolContext),
 plot:createPlotTool({...toolContext,lotAt,done:id=>{setTool('select');if(id&&featureShape(id))editor.select({kind:'feature',id});}}),
};
/* A plot edit that needs the map (a line to split along, the plot to join, an outline to
   stamp): the plot tool takes the pointer for it. */
function plotMode(options){
 settings.plot=options;
 tools.plot.begin();
 setTool('plot');
 overlay.drawDraft();
}
const TOOL_NAMES={select:()=>t('Select'),district:()=>t('Districts'),arterial:()=>t('Arterials'),walls:()=>t('Walls'),plaza:()=>t('Squares|town'),landmark:()=>t('Landmarks'),terrain:()=>t('Terrain'),lake:()=>t('Lake'),river:()=>t('River'),measure:()=>t('Measure'),plot:()=>t('Plot')};
const TOOL_HINTS={
 select:()=>t('Click anything to inspect it, drawn water and ground too. Drag a square, a landmark, a selected point or selected ground to move it.'),
};

function setTool(id){
 if(!tools[id]&&id!=='select')return;
 tools[editor.tool]?.cancel?.();
 tools[editor.tool]?.deactivate?.();
 editor.setTool(id);
 tools[id]?.activate?.();
 node('city-measure-toggle')?.setAttribute('aria-pressed',String(id==='measure'));
 if(state.doc){
  showSettings(false);
  activateTab(node(id==='select'?'city-tab-inspect':'city-tab-tool'),id!=='select');
 }
 overlay.setTool(id==='select'?null:tools[id]);
 for(const button of document.querySelectorAll('[data-tool]'))button.setAttribute('aria-pressed',String(button.dataset.tool===id));
 renderOptions();
}
function renderOptions(){
 const box=node('city-tool-options'),tool=tools[editor.tool];
 node('city-tool-title').textContent=TOOL_NAMES[editor.tool]();
 box.replaceChildren();
 // No tool works before there is a city: no heading over nothing.
 node('city-tool-title').hidden=!editor.doc;
 if(!editor.doc){return;}
 if(tool)box.append(tool.options());
 else box.append(Object.assign(document.createElement('p'),{className:'city-note',textContent:TOOL_HINTS.select()}));
 depthCount();
}

/* ---- commands ----------------------------------------------------------- */

/* Edits are made one after another: one asked for while the engine still plans the last
   (a road finished as a painted district is planned) waits its turn rather than being
   lost. */
let commands=Promise.resolve(), queued=0;
function runCommand(command,label){
 queued++;
 const turn=commands.then(()=>runNow(command,label)).finally(()=>{queued--;});
 commands=turn.catch(()=>{});
 return turn;
}
async function runNow(command,label){
 // A regeneration or an undo run outside the queue holds the editor too.
 while(editor.busy)await new Promise(resolve=>setTimeout(resolve,40));
 if(!editor.doc)return null;
 try{
  if(!isSketch(editor.doc))status(t('Planning the change: {change}…',{change:label}));
  const result=await editor.run(command,label);
  // When the plan was done, before its names (setPeople's Generated in).
  state.ranAt=performance.now();
  say(t('{change}.',{change:label}));
  return result;
 }catch(error){
  if(!error.cancelled)status(t('That change could not be made: {error}',{error:error.message||String(error)}));
  return null;
 }
}
async function undo(){
 if(editor.busy||!history.canUndo)return;
 const label=history.last.label;
 try{await editor.undo();status(t('Undid: {change}',{change:label}));}
 catch(error){status(t('That change could not be undone: {error}',{error:error.message||String(error)}));}
}
async function redo(){
 if(editor.busy||!history.canRedo)return;
 const label=history.next.label;
 try{await editor.redo();status(t('Redid: {change}',{change:label}));}
 catch(error){status(t('That change could not be redone: {error}',{error:error.message||String(error)}));}
}
async function regenerateDistrict(id){
 await work(async()=>{
  status(t('Planning district {id} again…',{id}));
  const started=performance.now();
  const result=await editor.run({type:'district.regenerate',id},t('Regenerate district {id}',{id}));
  if(result)say(t('Planned district {id} again in {seconds} s; the rest of the city is unchanged.',{id,seconds:decimalText(((performance.now()-started)/1000).toFixed(2))}));
 });
}
function deleteSelection(){
 const sel=editor.selection;
 if(!sel||!['districts','arterials','walls','plazas','landmarks','terrainEdits'].includes(sel.kind))return;
 if(sel.kind==='districts'&&!editor.selected()?.polygon)return;
 runCommand({type:'intent.remove',collection:sel.kind,id:sel.id},t('Delete'));
}

editor.addEventListener('change',async({detail:{patch}})=>{
 const doc=editor.doc;
 state.doc=doc;state.saved=false;
 for(const id of patch.replaced){state.dirty.add(id);decoded.delete(id);}
 // A plan that changed with no district redrawn (a wall that crosses no street) still
 // reaches the tile workers: its walls and gates are drawn and keyed from the plan.
 const planOnly=!patch.whole&&!patch.replaced.length&&!!view.header&&doc.header.plan!==view.header.plan;
 const shown=(async()=>{
  if(patch.whole||planOnly){
   // New ground, a new sheet or a district gone: the tile workers take the city again.
   groundCache=null;
   await view.loadTiles(doc);
   view.clearCache();
   view.refresh(doc.header);
  }else if(patch.replaced.length){
   // Only the districts the edit reached are sent again; every other tile stays cached.
   for(const id of patch.replaced){
    const entry=doc.header.plan.districts.find(d=>d.id===id);
    await view.updateDistrict({districtId:id,bytes:doc.chunks.get(id),sha256:entry.sha256,header:doc.header});
   }
  }else view.refresh(doc.header);
  if(patch.names)await view.setNames(doc.names);
 })();
 // What the edit made (a grown city's new districts, streets and shore) is named by the
 // world while the tiles take the new plan; the names are shown once they hold it.
 if(patch.replaced.length&&!isSketch(doc))refreshNames({districts:patch.replaced,after:shown.catch(()=>{})});
 await shown;
 overlay.draw();
 showStats();
 controls();
 panels.refresh();
 underground.refresh();
 gazetteer.refresh();
});
editor.addEventListener('select',()=>overlay.draw());
editor.addEventListener('preview',()=>overlay.draw());

/* Every place the Places key may list, asked of the tile workers once per header. */
let candidateCache=null;
function placeCandidates(){
 const header=editor.doc?.header;
 if(!header||!view.pool)return Promise.resolve([]);
 if(candidateCache?.header!==header)candidateCache={header,list:view.pool.run('place-candidates',{},{priority:4})};
 return candidateCache.list;
}
const inspector=createInspector(node('city-inspector'),{...toolContext,state,save,regenerate:regenerateDistrict,featureDetails,groundAt,names:()=>editor.doc?.names?.names,
 stepInside:id=>panels.stepInside(id),streetMap:id=>panels.streetMap(id),featureShape,plotMode,placeCandidates});
// Selected water's own panel, over the map beside the tools.
createObjectPanel(document.querySelector('.city-stage'),{...toolContext,nameOf,commands:()=>author,canPaste:()=>author.canPaste()});
const eras=createEraStrip(node('city-eras'),toolContext);
const panels=createPanels({...toolContext,state,status,work,save,featureShape,ask,renderEras:()=>eras.render()});
const underground=createUnderground({...toolContext,state,status,work,chunkOf,panels,run:(command,label)=>runCommand(command,label)});
const gazetteer=createGazetteer({...toolContext,state,status,work});
const about=createAbout({node,t,run:runCommand,doc:()=>editor.doc});

function renderHistory(){
 const list=node('city-history');
 list.replaceChildren();
 const entries=history.list();
 if(!entries.length){
  const empty=document.createElement('li');empty.className='city-note';empty.textContent=t('Nothing changed yet.');
  list.append(empty);
 }
 for(const entry of entries.slice(-30)){
  const item=document.createElement('li');
  item.textContent=entry.label;
  if(entry.state==='undone')item.className='is-undone';
  list.append(item);
 }
}

/* ---- the map's own events ---------------------------------------------- */

// The same hit order as Select: the author's SVG features first, then
// the worker's building/street/plot and finally the containing district.
view.input.adapter.hit=async(x,y,{reachPx})=>{
 const doc=editor.doc;
 if(!doc||state.busy||editor.tool!=='select')return null;
 const point=[x,y],rect=view.host.getBoundingClientRect(),[sx,sy]=view.toScreen(point);
 const target=document.elementFromPoint(rect.left+sx,rect.top+sy)?.closest('[data-pick]');
 if(target&&view.host.contains(target)){
  const pick=target.dataset.pick,at=pick.indexOf(':'),kind=pick.slice(0,at),id=pick.slice(at+1);
  const item=doc.header.intent[kind]?.find(i=>String(i.id)===id);
  const labels={districts:t('District'),walls:t('Wall'),arterials:t('Street'),plazas:t('Town square'),
   landmarks:t('Landmark'),terrainEdits:t('Terrain')};
  const outline=item?.polygon||item?.points||item?.line||(Array.isArray(item?.circuit)?item.circuit:null)
   ||globalThis.CartoVoxCanvas.svgOutline(target,view.input.adapter,rect);
  return globalThis.CartoVoxCanvas.hitShape(id,kind,nameOf(id)||labels[kind],outline,
   kind!=='arterials'&&!item?.line);
 }
 let feature;
 try{
  feature=await view.pool.run('pick',{point,reach:Math.max(1,reachPx*view.mpp)},{priority:1});
 }catch(error){
  if(!error.cancelled)view.dispatchEvent(new CustomEvent('error',{detail:error}));
  return null;
 }
 if(doc!==editor.doc||editor.tool!=='select')return null;
 const shape=feature&&featureShape(feature.id);
 if(shape){
  const label=nameOf(feature.id)||featureDetails(feature.id)?.title;
  return globalThis.CartoVoxCanvas.hitShape(feature.id,feature.cls,label,shape.ring,shape.cls!=='streets',
   districtTitle(feature.district));
 }
 const district=overlay.districtAt(point);
 if(!district)return null;
 const planned=doc.header.plan.districts.find(d=>d.id===district.id);
 const outline=doc.header.intent.districts?.find(d=>d.id===district.id)?.polygon||(planned&&districtRing(planned));
 return globalThis.CartoVoxCanvas.hitShape(district.id,district.kind,districtTitle(district.id),outline);
};
view.addEventListener('viewport',view.input.clearHover);
editor.addEventListener('change',view.input.clearHover);

editor.addEventListener('select',({detail})=>{
 // Planned districts are picked explicitly. Painting an author feature also
 // selects it, but must leave the active brush settings in reach.
 if(detail.selection&&(editor.tool==='select'||detail.selection.kind==='planned'))activateTab(node('city-tab-inspect'));
});
view.addEventListener('lettering',({detail})=>{
 editor.run({type:'lettering.set',lettering:detail},t('Lettering'));
});
view.addEventListener('pick',({detail:{point,feature}})=>{
 if(editor.tool!=='select'||!editor.doc)return;
 const label=view.labelAt(point);
 if(label?.anchor){
  editor.select({kind:'label',id:label.anchor,point:[label.x,label.y],text:label.text,labelKind:label.kind,role:label.role||label.kind,along:label.along??null,curved:!!label.path,...(label.feature?{feature:label.feature}:{})});
  return;
 }
 // A street or a building first; then water the author drew (a lake under a block or a
 // district is still theirs to pick); then the plan's districts; then the land, hills
 // and other ground they drew. Water the place came with is no edit.
 const edit=terrainEditAt(point,editor.doc.header.intent,{field:groundField(),reach:8*view.mpp});
 const ground=edit?{kind:'terrainEdits',id:edit.id,point}:null;
 if(feature&&(feature.cls==='streets'||feature.cls==='buildings')){editor.select({kind:'feature',id:feature.id,point});return;}
 if(ground&&WATER_OPS.has(edit.op)){editor.select(ground);return;}
 if(feature){editor.select({kind:'feature',id:feature.id,point});return;}
 const district=overlay.districtAt(point);
 editor.select(district?{...district,point}:ground);
});
overlay.addEventListener('choose',({detail:{pick,point}})=>{
 const at=pick.indexOf(':');
 editor.select({kind:pick.slice(0,at),id:pick.slice(at+1),point});
});
overlay.addEventListener('moving',({detail:{target,from,to}})=>overlay.showMove(target,to,from));
/* Where a place lands when dragged by (dx, dy): a point, a shape, a line or a hill. */
function movedPlace(collection,item,dx,dy){
 if(collection==='terrainEdits')return movedTerrainEdit(item,dx,dy);
 if(collection==='plazas'||collection==='landmarks')return {point:[Math.round((item.point[0]+dx)*10)/10,Math.round((item.point[1]+dy)*10)/10]};
 if(collection==='districts'&&Array.isArray(item?.polygon))return transformIntent(item,dx,dy);
 return null;
}
// Alt+drag: a copy of the place where it was dropped; the place itself stays.
overlay.addEventListener('copied',({detail:{target,from,to}})=>{
 const at=target.pick.indexOf(':'),collection=target.pick.slice(0,at),id=target.pick.slice(at+1);
 const item=fullIntent(editor.doc.header.intent)[collection]?.find(x=>x.id===id);
 const changes=item&&movedPlace(collection,item,to[0]-from[0],to[1]-from[1]);
 if(changes)author.copyTo(collection,item,changes);
 else overlay.draw();
});
overlay.addEventListener('moved',({detail:{target,from,to}})=>{
 const rounded=[Math.round(to[0]*10)/10,Math.round(to[1]*10)/10];
 if(target.handle?.startsWith('xform|')){
  // A lake's frame dragged: resized from a corner, stretched from a side, or turned.
  const [,id,mode]=target.handle.split('|');
  const item=fullIntent(editor.doc.header.intent).terrainEdits.find(x=>x.id===id);
  if(!item?.polygon){overlay.draw();return;}
  runCommand({type:'intent.set',collection:'terrainEdits',id,changes:{polygon:transformRing(item.polygon,mode,to)}},
   mode==='rotate'?t('Turn a lake'):mode.length===2?t('Resize a lake'):t('Stretch a lake')).then(result=>{if(!result)overlay.draw();});
  return;
 }
 if(target.pick){
  const at=target.pick.indexOf(':'),collection=target.pick.slice(0,at),id=target.pick.slice(at+1);
  if(collection==='districts'){
   const item=fullIntent(editor.doc.header.intent).districts.find(x=>x.id===id),changes=movedPlace(collection,item,to[0]-from[0],to[1]-from[1]);
   if(changes)runCommand({type:'intent.set',collection,id,changes},t('Move a district'));
   else overlay.draw();
   return;
  }
  if(collection==='terrainEdits'){
   // The whole edit moves by the drag: a shape, a line, a hill, a flood's point.
   const changes=movedTerrainEdit(fullIntent(editor.doc.header.intent).terrainEdits.find(x=>x.id===id),to[0]-from[0],to[1]-from[1]);
   if(changes)runCommand({type:'intent.set',collection,id,changes},t('Move a terrain change'));
   else overlay.draw();
   return;
  }
  runCommand({type:'intent.set',collection,id,changes:{point:rounded}},collection==='plazas'?t('Move a square'):t('Move a landmark'));
  return;
 }
 if(target.handle.startsWith('lot|')){
  // A plot's corner dragged: the plot takes the new outline.
  const [,id,index]=target.handle.split('|'),shape=featureShape(id);
  if(!shape)return;
  const ring=shape.ring.map((p,i)=>i===Number(index)?[Math.round(to[0]*100)/100,Math.round(to[1]*100)/100]:p);
  runCommand({type:'plot.edit',edit:{type:'reshape-lot',id,ring}},t('Reshape a plot')).then(()=>{if(featureShape(id))editor.select({kind:'feature',id});else overlay.draw();});
  return;
 }
 const [collection,id,index]=target.handle.split(':');
 const command=vertexEdit(editor.doc.header,collection,id,+index,to,view.mpp);
 if(command)runCommand(command,t('Move a point')).then(result=>{
  if(result&&collection==='planned')editor.select({kind:'districts',id});
  else if(result&&collection==='walls')editor.select({kind:'walls',id});
  else if(!result)overlay.draw();
 });
});

/* ---- page ------------------------------------------------------------- */

/* Working disables the form, and a disabled control drops the keyboard's
   focus to the page. The control that had it hands it to Cancel while the
   work runs and gets it back when it is done, as a city export does. */
let busyFocus=null;
function keepBusyFocus(busy){
 const active=document.activeElement,lost=!active||active===document.body;
 if(busy&&busyFocus?.disabled&&(lost||active===busyFocus))node('city-cancel').focus();
 if(busy||!busyFocus)return;
 const back=busyFocus;busyFocus=null;
 if(!back.isConnected||back.disabled||!(lost||active===node('city-cancel')||active===back))return;
 back.focus();
 // A welcome size is hidden once its city stands: Generate takes the focus instead.
 if(document.activeElement!==back)node('city-generate').focus();
}
function controls(){
 const busy=state.busy||editor.busy,open=!!state.doc,sketch=isSketch(state.doc),planned=open&&!sketch;
 const active=document.activeElement;
 if(busy&&!busyFocus&&active&&active!==document.body&&active!==node('city-cancel'))busyFocus=active;
 for(const id of ['city-generate','city-name','city-name-new','city-population','city-population-scale','city-seed','city-water','city-farming','city-faith'])node(id).disabled=busy||(id==='city-name-new'&&!!state.nameBusy);
 node('city-area-row').hidden=node('city-kind').value==='castle';
 node('city-area').disabled=busy||node('city-area-row').hidden;
 showAreaHint();
 node('city-cancel').disabled=!busy;
 node('city-cancel').hidden=!busy;
 node('city-roll-seed').disabled=busy;
 node('city-save').disabled=busy||!planned;
 node('city-save').hidden=!planned;
 node('city-retry').hidden=!planned||state.saved||!state.saveFailed;
 node('city-retry').disabled=busy;
 const generateButton=node('city-generate');
 generateButton.classList.toggle('btn-primary',!planned);
 generateButton.classList.toggle('btn-secondary',planned);
 if(planned)generateButton.setAttribute('aria-haspopup','dialog');
 else generateButton.removeAttribute('aria-haspopup');
 const saveState=node('city-save-state');
 saveState.hidden=!planned;
 saveState.dataset.saveState=state.saved?'saved':'pending';
 saveState.textContent=planned?[state.doc.header.name,state.saved?t('Saved'):t('Unsaved city')].filter(Boolean).join(' · '):'';
 node('city-sketch').disabled=busy;
 node('city-open').disabled=busy||!node('city-saved').value;
 node('city-fit').disabled=!open;
 node('city-measure-toggle').disabled=!open;
 node('city-undo').disabled=busy||!history.canUndo;
 node('city-redo').disabled=busy||!history.canRedo;
 node('city-generate').setAttribute('aria-busy',String(busy));
 node('city-busy').hidden=!busy;
 // While the first city is planned its progress stands on the sheet alone.
 quick.update(state,busy);
 showKeyPlaces();
 // The button says what it makes: a castle on its own is no city.
 const label=planned?'Regenerate':node('city-kind').value==='castle'?'Generate castle':'Generate city';
 if(node('city-generate').dataset.i18n!==label){node('city-generate').dataset.i18n=label;node('city-generate').textContent=t(label);}
 for(const id of ['city-regenerate-unlocked','city-target-apply'])node(id).disabled=busy||!planned;
 // A castle on its own is planned from its walls inward: the city's drawing tools do not reach it.
 const castle=isCastleDoc(state.doc);
 node('city-discover-share').disabled=busy||!open||sketch;
 for(const button of document.querySelectorAll('[data-tool]'))button.disabled=!open||(castle&&button.dataset.tool!=='select');
 node('city-plan').hidden=!planned;
 about.render({planned,busy});
 node('city-castle-plan').hidden=!castle;
 node('city-castle-replan').disabled=busy;
 node('city-castle-options').hidden=node('city-kind').value!=='castle';
 const styleSelect=node('city-plan-style');
 if(styleSelect)styleSelect.disabled=busy;
 node('city-culture').disabled=busy;
 layoutForm.sync(node('city-kind').value==='castle',busy);
 syncCityStyle();
 // The note says Generate city plans what was drawn, so it shows only while it will.
 node('city-sketch-note').hidden=!sketch||startsFromWorld();
 node('city-sketch-aside').hidden=!sketch||!startsFromWorld();
 const backLabel=state.worldId?'Back to the world':'Back to Library';
 if(node('city-back').dataset.i18n!==backLabel){
  node('city-back').dataset.i18n=backLabel;
  node('city-back').textContent=t(backLabel);
 }
 node('city-tongue-row').hidden=!!state.worldId||!state.families.length;
 // A world's place is farmed as its own climate farms it.
 node('city-farming-row').hidden=!!state.worldId;
 node('city-eras').hidden=!open||castle;
 // Before there is a city the column says what the page is for, not what an empty
 // inspector and history hold; a world's own place is planned from the form alone.
 node('city-welcome').hidden=open;
 for(const id of ['city-tool-section','city-inspector-section','city-history-section'])node(id).hidden=!open;
 keepBusyFocus(busy);
}

function showStats(){
 const list=node('city-stats');
 list.replaceChildren();
 const doc=state.doc;
 node('city-districts').hidden=!doc;
 if(!doc){node('city-plan-notes').hidden=true;return;}
 const header=doc.header,s=header.stats,[,,w,h]=header.frame.extent,more=cityStats(header);
 const rows=[
  [t('People'),number(header.population.placed)],
  [t('Districts'),number(s.districts)],
  ...(s.places?[[t('Squares and greens'),number(s.places)]]:[]),
  [t('Buildings'),number(s.buildings)],
  [t('Plots'),number(s.lots)],
  [t('Blocks'),number(s.blocks)],
  [t('Streets'),number(s.streets)],
  [t('Map size'),t('{width} × {height} km',{width:decimalText((w/1000).toFixed(1)),height:decimalText((h/1000).toFixed(1))})],
  [t('Bridges'),number(more.bridges)],
 ];
 const targetArea=header.recipe.settlement.targetAreaKm2;
 if(targetArea&&!isSketch(doc)&&!isCastleDoc(doc)){
  const built=header.plan.area_km2??header.plan.footprint.reduce((sum,ring)=>sum+ringArea(ring)/1e6,0);
  rows.splice(1,0,[t('Area'),t('Aimed {target}, built {built}',{target:areaText(targetArea),built:areaText(built)})]);
  if(built)rows.splice(2,0,[t('Density'),densityText(header.population.placed,built)]);
 }
 if(more.arterials)rows.push([t('Arterial roads'),t('{count} · {km} km',{count:more.arterials,km:decimalText((more.arterialLength/1000).toFixed(1))})]);
 if(more.walls)rows.push([t('Wall circuits'),t('{count} · {km} km',{count:more.walls,km:decimalText((more.wallLength/1000).toFixed(1))})],[t('Gates'),number(more.gates)]);
 rows.push([t('Water needed'),t('{m3} m³ a day',{m3:number(Math.round(more.waterM3))})]);
 if(isCastleDoc(doc)){
  const castle=header.plan.castle||{},moat={none:'No moat',dry:'Dry ditch',wet:'Wet moat'}[castle.moat];
  if(castle.style)rows.unshift([t('Castle'),[t(CASTLE_STYLE_NAMES[castle.style]||castle.style),moat?t(moat):null].filter(Boolean).join(' · ')]);
  node('city-castle-plan-style').value=header.recipe.castle?.style||'auto';
  node('city-castle-plan-moat').value=header.recipe.castle?.moat||'auto';
 }
 if(state.timings)rows.push([t('Generated in'),t('{seconds} s',{seconds:decimalText((state.timings.total/1000).toFixed(2))})]);
 if(state.storedBytes)rows.push([t('Stored size'),t('{size} MB',{size:decimalText((state.storedBytes/1e6).toFixed(1))})]);
 for(const [label,value] of rows){
  const dt=document.createElement('dt'),dd=document.createElement('dd');
  dt.textContent=label;dd.textContent=value;
  list.append(dt,dd);
 }
 // People a district redrawn by hand had no room for (a new seed can build fewer houses):
 // offered, never done unasked, to the districts with room to spare.
 const shortfall=isCastleDoc(doc)||!header.plan.districts.some(d=>d.boundary)?null:townShortfall(header);
 node('city-rebalance').hidden=!(shortfall?.short>=10);
 if(shortfall?.short>=10){
  node('city-rebalance-note').textContent=shortfall.moved
   ?t('{people} {people|one:person has|other:people have} no home in this town: a district drawn again has less room than before. Rebalancing moves {moved} of them to the districts with room to spare.',{people:number(shortfall.short),moved:number(shortfall.moved)})
   :t('{people} {people|one:person has|other:people have} no home in this town: a district drawn again has less room than before, and no other district has room for them. Draw that district again with another seed, or paint more ground.',{people:number(shortfall.short)});
  node('city-rebalance-apply').hidden=!shortfall.moved;
 }
 // What the planners could not do, saved in English with the plan and said here in the
 // reader's language (cartovox-settlement-notes.js).
 const notes=[...new Set(header.diagnostics||[])];
 node('city-plan-notes').hidden=!notes.length;
 node('city-plan-note-list').replaceChildren(...notes.map(text=>{const li=document.createElement('li');li.textContent=sayNote(text,t);return li;}));
 // Every district, planned and painted, with its people: click one to select it.
 const districts=node('city-district-list');
 districts.replaceChildren();
 const intent=fullIntent(header.intent),authored=new Map(intent.districts.map(d=>[d.id,d]));
 const entry=(kind,id,label,detail)=>{
  const li=document.createElement('li'),button=document.createElement('button');
  button.type='button';button.className='city-district-pick';
  const name=document.createElement('span');name.textContent=label;
  const meta=document.createElement('small');meta.textContent=detail;
  button.append(name,meta);
  button.addEventListener('click',()=>editor.select({kind,id}));
  li.append(button);districts.append(li);
 };
 const planned=new Set(header.plan.districts.map(d=>d.id));
 for(const d of header.plan.districts){
  if(d.type==='network')continue;
  const a=authored.get(d.id),stats=plannedDistrictStats(header,d),label=a?DISTRICT_TYPE[a.type]?.label:districtTypeLabel(d);
  entry(a?'districts':'planned',d.id,nameOf(d.id)||(label?t(label):t('District {id}',{id:d.id})),
   t('{people} {people|one:person|other:people} · {area} km²',{people:number(stats.people),area:decimalText((stats.area/1e6).toFixed(2))}));
 }
 for(const d of intent.districts)if(Array.isArray(d.polygon)&&!planned.has(d.id))entry('districts',d.id,nameOf(d.id)||t(DISTRICT_TYPE[d.type]?.label||'District'),t('Painted · {area} km²',{area:decimalText((ringArea(d.polygon)/1e6).toFixed(2))}));
 // The city's own target, when it changes: a number the author is typing stays while
 // the stats are drawn again (names arriving, a save).
 if(state.shownTarget!==header.population.target){
  state.shownTarget=header.population.target;
  node('city-target').value=String(header.population.target);
  // The form's Population says the city's too: a town grown to 40,000 still read 800.
  setPopulation(header.population.target);
 }
}

function showScale(){
 if(!state.doc){node('city-scale').textContent='';return;}
 const {mpp,lod}=view.viewport;
 node('city-scale').textContent=t('{metres} m a pixel · {detail}',{metres:mpp<1?decimalText(mpp.toFixed(2)):decimalText(mpp.toFixed(1)),detail:LOD_NAMES[lod]()});
}
view.addEventListener('viewport',showScale);

/** Hand a document to the tile workers and show it. `keepHistory` makes a Generate
    one undoable step: the previous document is kept as the inverse. */
async function show(doc,{keepHistory=false,historyLabel=null}={}){
 const typed=doc.header.plan.districts.some(d=>d.counts.buildings&&doc.chunks.has(d.id)&&
  decodeChunk(doc.chunks.get(d.id)).enums['buildings.use']);
 if(typed)await globalThis.CartoVoxCityUses.ready();
 layerPool.purposes.reset(typed);
 // Outstanding name requests belong to the city they were made for.
 pendingNames=new Set();
 state.naming=null;
 doc={...doc,names:namesTable(doc.names)};
 const previous=editor.doc;
 showSettings(false);
 state.doc=doc;state.saveFailed=false;
 // Keep the form controls and their listeners, including the world's place
 // chooser. A loaded recipe must not regenerate from the blank defaults.
 const current=!isSketch(doc);
 const form=node(current?'city-current':'city-new');
 const fields=settingsPanel.querySelector('fieldset');
 if(fields.parentElement!==form)form.append(fields);
 node('city-current').hidden=!current;
 node('city-new').hidden=current;
 node('city-generate').setAttribute('form',form.id);
 const legend=fields.querySelector('legend');
 legend.dataset.i18n=current?'This city':'New city';
 legend.textContent=t(legend.dataset.i18n);
 if(current){
  const {recipe,plan}=doc.header;
  restoreRecipe(recipe);
  node('city-kind').value=isCastleDoc(doc)?'castle':'city';
  if(plan.castle&&isCastleDoc(doc)){
   node('city-castle-style').value=plan.castle.style||'auto';
   node('city-castle-moat').value=plan.castle.moat||'auto';
  }
 }
 settingsPanel.scrollTop=0;
 tabs.hidden=false;
 activateTab(node('city-tab-inspect'),false);
 setArea(doc.header.recipe.settlement.targetAreaKm2);
 layoutForm.restore(doc.header.recipe);
 node('city-culture').value=architecture(doc.header.recipe)?.id||'';
 const chosenStyle=doc.header.recipe?.cityStyle;
 node('city-plan-style').value=CITY_STYLE_IDS.includes(chosenStyle)?chosenStyle:'as-grown';
 syncCityStyle();
 // The open city's Temples and churches, so its next Generate plans with the same.
 const faith=doc.header.recipe?.settlement?.faith;
 node('city-faith').value=faith==='few'||faith==='none'?faith:'auto';
 state.dirty.clear();state.wholeDirty=false;state.shownTarget=null;
 decoded.clear();groundCache=null;
 await view.loadTiles(doc);
 node('city-empty').hidden=true;
 editor.open(doc,{keepHistory});
 if(keepHistory&&previous&&historyLabel)history.push({
  label:historyLabel,snapshot:true,
  command:{type:'city.restore',doc,exact:true},
  inverse:{type:'city.restore',doc:previous,exact:true},
 });
 view.open(doc.header);
 if(state.openAt){
  // A scene's view of its city: the map opens where the scene looks.
  view.centre=[...state.openAt.centre];view.mpp=state.openAt.mpp;
  state.openAt=null;
  view.zoomBy(1);
 }
 overlay.draw();
 showStats();
 showScale();
 renderOptions();
 eras.render();
 inspector.render();
 controls();
 panels.refresh({opened:true});
 underground.refresh();
 gazetteer.refresh();
}

async function work(task){
 state.busy=true;controls();
 try{await task();}
 catch(error){if(!error.cancelled)status(t('Something went wrong: {error}',{error:error.message||String(error)}));}
 finally{state.busy=false;controls();}
}

/* The climate a city on blank ground is farmed in (Farming): the landscape and warmth a
   world would give its place, so its fields, and its roofs, follow them
   (cartovox-city-art-vegetation.js farmingFor). Temperate asks for neither. */
const FARMING_CLIMATE={mediterranean:{biome:'temperate',temperature:18},tropical:{biome:'tropical',temperature:26},
 desert:{biome:'desert',temperature:24},steppe:{biome:'steppe',temperature:10},cold:{biome:'tundra',temperature:1},
 // A village in the forest stands in its clearing, the woods round its fields
 // (cartovox-city-art-vegetation.js forestFor).
 forest:{biome:'forest'}};

/* The city styles the form offers: As grown first, then the named plans. The style's
   description and its plan note say what the preset does and what Phase A only
   approximates. */
function fillCityStyles(){
 const select=node('city-plan-style');
 if(!select)return;
 // A catalogue may arrive after the options. Keep their message keys
 // so the live translator can relabel them in place, retaining the IDs.
 const option=(key,id)=>{
  const item=new Option(t(key),id);
  item.dataset.i18n=key;
  return item;
 };
 node('city-culture').replaceChildren(option('No preference',''),
  ...CITY_CULTURES.map(row=>option(row.label,row.id)));
 select.replaceChildren(...CITY_STYLES.map(style=>option(style.name,style.id)));
}
function cityStyleChoice(){
 const id=node('city-plan-style')?.value;
 return CITY_STYLES.find(style=>style.id===id)||CITY_STYLES[0];
}
function syncCityStyle(){
 const row=node('city-plan-style-row'),note=node('city-plan-style-note'),select=node('city-plan-style');
 if(!row||!note)return;
 const castle=node('city-kind')?.value==='castle';
 row.hidden=castle;
 node('city-culture-row').hidden=castle||!!state.worldId;
 node('city-layout').hidden=castle;
 note.hidden=castle;
 if(castle)return;
 const style=cityStyleChoice();
 if(select)select.title=t(style.description);
 note.textContent=[t(style.description),style.note?t(style.note):''].filter(Boolean).join(' ');
}

/* Temples and churches: 'auto' (as the city would have them), 'few' or 'none'
   (recipe.settlement.faith; cartovox-city-districts.js faithOf). */
function faithChoice(){
 const value=node('city-faith')?.value;
 return value==='few'||value==='none'?value:'auto';
}

function restoreRecipe(recipe){
 node('city-name').value=recipe.settlement.name;
 setPopulation(recipe.settlement.population);
 node('city-seed').value=String(recipe.seed);
 // The water the world gives the place, as the form's Water says it: a river town
 // read "None" there while its river ran through the map.
 const surface=recipe.waterSystem?.surface;
 node('city-water').value=recipe.waterSystem?.shoreForm==='island'?'island':surface==='lake'&&recipe.waterSystem?.lakeRegime===SALT_REGIME?'salt'
  :['river','coast','lake'].includes(surface)?surface:'none';
 const {biome,temperature}=recipe.settlement;
 node('city-farming').value=Object.keys(FARMING_CLIMATE).find(k=>{
  const climate=FARMING_CLIMATE[k];
  return climate.biome===biome&&climate.temperature===temperature;
 })||'temperate';
}

function recipeFromForm(){
 const water=node('city-water').value;
 const population=Math.round(Number(node('city-population').value));
 const seed=Math.round(Number(node('city-seed').value));
 const name=node('city-name').value.trim()||'City';
 const faith=faithChoice();
 const recipe={version:1,engine:'auto',seed,settlement:{name,population,temple:faith!=='none',plaza:true,...FARMING_CLIMATE[node('city-farming').value],
  ...(faith!=='auto'?{faith}:{})}};
 const cityStyle=node('city-plan-style')?.value||'as-grown';
 if(node('city-kind').value!=='castle')layoutForm.apply(recipe);
 const culture=node('city-culture').value;
 if(!state.worldId&&node('city-kind').value!=='castle'&&culture)recipe.settlement.culture=culture;
 if(node('city-kind').value!=='castle'&&cityStyle!=='as-grown')recipe.cityStyle=cityStyle;
 if(formArea!==null&&node('city-kind').value!=='castle')recipe.settlement.targetAreaKm2=formArea;
 if(water==='island'){
  // The sea all round, but for the causeway its one road comes in over, from the
  // mainland on the far side from the open sea.
  recipe.waterSystem={version:1,basis:'authored',surface:'coast',shoreForm:'island',bearingDeg:30};
  recipe.settlement.roadBearings=[210];
 }else if(water==='salt'){
  // A salt flat where a lake would lie: the lake regime a world gives a seasonal salt pan.
  recipe.waterSystem={version:1,basis:'authored',surface:'lake',lakeRegime:SALT_REGIME,bearingDeg:30};
 }else if(water!=='none'){
  recipe.waterSystem={version:1,basis:'authored',surface:water,bearingDeg:30};
  // A river the size of the place on it: a stream by a village, a broad river through
  // a city (the settlement maker's 8 m stream ran under a city's quays).
  if(water==='river')recipe.waterSystem.riverWidthM=Math.round(Math.max(10,Math.min(120,6*Math.log2(Math.max(1,population)/250))));
 }
 return recipe;
}

/* What this machine says of its memory: the server's reading of free memory (the page
   runs on the same machine), and the browser's own rough total, which browsers cap at
   8 GB, for when the server cannot tell. */
async function machineMemory(){
 const deviceGB=globalThis.navigator?.deviceMemory;
 try{
  const response=await fetch('/api/performance',{cache:'no-store'});
  const reading=response.ok?await response.json():{};
  return {availableGB:reading.available_gb??null,deviceGB};
 }catch{
  return {deviceGB};
 }
}

function memoryQuestion(population,{availableGB,deviceGB}){
 const values={people:number(population),needed:decimalText(pageMemoryGB(population).toFixed(1))};
 if(Number(availableGB)>0)return t('A city of {people} people needs about {needed} GB of memory to plan and show, and this computer has {memory} GB free. The window may go dark partway through. Plan it anyway?',
  {...values,memory:decimalText(Number(availableGB).toFixed(1))});
 return t('A city of {people} people needs about {needed} GB of memory to plan and show, and this computer reports {memory} GB. The window may go dark partway through. Plan it anyway?',
  {...values,memory:decimalText(String(deviceGB))});
}

/* A city planned from a recipe: on a world's ground (site, terrain), on a sketch the
   author drew (its sheet and plan), or on open ground. `notice` is said after it. */
async function generate(recipe,{site=null,terrain=null,from=null,notice=null,palette=null,townSite=null}={}){
 // `from` is the open document whose drawn ground the new plan keeps (city-editor.js
 // planInput): a sketch with all that was drawn on it, a planned city its terrain edits.
 const sketch=isSketch(from)&&!terrain?from:null;
 await work(async()=>{
  const population=recipe.settlement.population;
  if(!Number.isInteger(population)||population<1||population>POPULATION_MAX){status(t('Choose a population from 1 to 2,000,000.'));return;}
  // A metropolis on a machine with little memory can run the window's page out of it,
  // and the window then goes dark: the author is told first and chooses.
  const memory=population>=ASK_FROM_PEOPLE?await machineMemory():{};
  if(askBeforePlanning(population,memory)&&!await ask(memoryQuestion(population,memory))){status(t('Stopped.'));return;}
  status(t('Planning the city…'));
  const timer=setTimeout(()=>cancel(t('Planning took longer than two minutes, so it was stopped.')),DEADLINE_MS);
  try{
   // A quick town's site: laid as editable terrain the Terrain tool's Town site replaces.
   let siteEdits=null;
   if(townSite&&!terrain){
    const prefs=settings.townSite??={id:townSite,seaSide:'south',roughness:.45,river:false};
    prefs.id=townSite;
    siteEdits=siteEditsFor(recipe,townSite,{seaSide:prefs.seaSide,roughness:prefs.roughness,river:prefs.river,sea:prefs.sea||'water'});
    if(sitePort(townSite))recipe={...recipe,settlement:{...recipe.settlement,port:true}};
   }
   const input=planInput(from,recipe,{site,terrain,siteEdits});
   if(from?.header.style)input.style={...from.header.style};
   if(palette)input.style={...input.style,palette};
   if(input.style&&architecture(from?.header.recipe)&&!architecture(recipe)){
    // Keep the artist's look, season and mood when clearing a tradition.
    const look=globalThis.CartoVoxLook;
    input.style.palette=look.key({...look.parseKey(input.style.palette),culture:null});
    delete input.style.forms;
   }
   const doc=await generateCity(input,{runner:poolRunner(engine),
    onProgress:({stage,done,total})=>{if(stage==='fill')status(t('Filling districts: {done} of {total}',{done,total}));}});
   // What the plan left in the engine's workers goes before the tiles draw the city.
   engine.trim();
   if(sketch?.header.author)doc.header.author=structuredClone(sketch.header.author);
   if(sketch)doc.names=sketch.names;
   // "About this city" is the author's, whatever the plan: a new plan keeps it.
   if(from?.header.author?.about&&!doc.header.author?.about)doc.header.author={...doc.header.author,about:from.header.author.about};
   if(from?.header.author?.buildings){
    doc.header.author={...doc.header.author,buildings:structuredClone(from.header.author.buildings)};
    await followPremises(from,doc,doc.header.plan.districts.map(d=>d.id));
   }
   if(recipe.worldContext?.town_roster){
    const bindings=boundServices(doc),roster=recipe.worldContext.town_roster;
    // A shop may still have a named resident even if it has no sign.
    // Reserve the roster addresses before placing other townsfolk.
    const open=namedFeatures(doc).filter(row=>row.kind==='keeper'&&!bindings.byFeature.has(row.id.slice(0,-7))&&row.type!=='inn');
    const others=rosterNames(open,{townsfolk:roster.townsfolk,
     notables:roster.notables?.filter(p=>!['innkeeper','smith','priest'].includes(p.trade))});
    doc.names=mergeNames(doc.names,{...others,...bindings.names});
   }
   state.timings=doc.report.timings_ms;state.storedBytes=null;
   status(t('Drawing the city…'));
   await show(doc,{keepHistory:true,historyLabel:t('Generate city')});
   if(palette)quick.remember(state.doc.header);
   // The ground drawn first is now the city's: the map is put down with the Select tool,
   // so the drawn outlines the Terrain tool shows are not dashed over the finished city.
   if(sketch||input.intent)setTool('select');
   state.saved=false;
   // A town planned whole stops near its number rather than stretching its plan to hit
   // it exactly; when it stops well short, say so, so the author knows to ask again.
   const {placed,target}=doc.header.population,seconds=decimalText((doc.report.timings_ms.total/1000).toFixed(2));
   // A plan with no one in it says why rather than reading as a finished town.
   status(notice||(placed<1?t('There was no room for houses on this ground, so no one was placed. Draw more land or ask for fewer people.')
    :placed<target*.97
    ?t('Planned {people} of the {asked} people asked for in {seconds} s. Save the city to keep it.',{people:number(placed),asked:number(target),seconds})
    :t('Planned {people} {people|one:person|other:people} in {seconds} s. Save the city to keep it.',{people:number(placed),seconds})));
  }finally{clearTimeout(timer);}
 });
 if(state.doc&&!isSketch(state.doc))await refreshNames();
}

/* A castle or keep on its own, planned by the castle planner (city-castle.js): on a world
   place's ground when it came from one, else on open ground. */
async function generateCastle(recipe,{site=null,terrain=null,from=null}={}){
 // The ground the author drew stays under the castle (city-editor.js castleGround).
 terrain=castleGround(from,recipe,terrain);
 await work(async()=>{
  status(t('Planning the castle…'));
  const {castleCity,castleRecipe,CASTLE_MAX_PEOPLE,CASTLE_PEOPLE}=await import('./city-castle.js');
  const asked=Number(recipe.settlement.population);
  const people=asked>=1&&asked<=CASTLE_MAX_PEOPLE?asked:CASTLE_PEOPLE;
  const doc=await castleCity({recipe:castleRecipe(recipe,{style:node('city-castle-style').value,moat:node('city-castle-moat').value,people}),site,terrain});
  state.timings=null;state.storedBytes=null;
  await show(doc,{keepHistory:true,historyLabel:t('Generate castle')});
  state.saved=false;
  status(t('Planned {name}, a castle of {people} {people|one:person|other:people}. Save the city to keep it.',{name:doc.header.name,people:number(doc.header.population.placed)}));
 });
 if(state.doc)await refreshNames();
}

/* ---- blank ground first --------------------------------------------------- */

/** Whether Generate city plans a world's settlement rather than Blank ground. */
function startsFromWorld(){return node('city-start-world').checked&&!node('city-start-world').disabled;}
function startBlank(){
 const blank=document.querySelector('input[name="city-start"][value="blank"]');
 if(blank.checked)return;
 blank.checked=true;
 placeAboutShown();
}

/** A Town & Terrain save, planned on its own ground as an editable town. */
async function openTownsmithText(text,fileName){
 let parsed;
 try{parsed=JSON.parse(text);}catch{status(t('That file is not a Town & Terrain map.'));return;}
 if(!looksLikeTownsmith(parsed)){status(t('That file is not a Town & Terrain map.'));return;}
 const stem=String(fileName||'').replace(/\.json$/i,'').replace(/[_-]+/g,' ').trim();
 await work(async()=>{
  status(t('Planning the city…'));
  const {input,report}=importTownsmith(parsed,{name:stem||undefined});
  const timer=setTimeout(()=>cancel(t('Planning took longer than two minutes, so it was stopped.')),DEADLINE_MS);
  try{
   const doc=await generateCity(input,{runner:poolRunner(engine),
    onProgress:({stage,done,total})=>{if(stage==='fill')status(t('Filling districts: {done} of {total}',{done,total}));}});
   engine.trim();
   state.timings=doc.report.timings_ms;state.storedBytes=null;
   status(t('Drawing the city…'));
   await show(doc,{keepHistory:true,historyLabel:t('Open from another app')});
   node('city-name').value=doc.header.name;
   node('city-seed').value=String(doc.header.recipe.seed);
   setPopulation(doc.header.recipe.settlement.population);
   setTool('select');
   state.saved=false;
   status(t('Opened {name}. {kept} kept, {dropped} set aside.',{name:doc.header.name,kept:report.kept.length,dropped:report.dropped.length}));
  }finally{clearTimeout(timer);}
 });
}

/** The Library hands a chosen file across in session storage, then opens this page. */
async function openStoredTownsmith(){
 let packed=null;
 try{packed=JSON.parse(sessionStorage.getItem('cartovox.townsmith.v1')||'null');}catch{packed=null;}
 sessionStorage.removeItem('cartovox.townsmith.v1');
 if(!packed?.text){status(t('That file is not a Town & Terrain map.'));return;}
 await openTownsmithText(packed.text,packed.name);
}

/** Open a blank sheet to draw coasts, rivers, hills and roads on before the first plan. */
async function startSketch(){
 // Drawn ground is planned as Blank ground. Opened on a world's settlement, the form
 // still said "A settlement in a world", and Generate city planned that place's own
 // ground, setting the drawing aside: the map seemed to go back to how it was.
 startBlank();
 const recipe=recipeFromForm();
 if(!Number.isInteger(recipe.settlement.population)||recipe.settlement.population<1||recipe.settlement.population>POPULATION_MAX){status(t('Choose a population from 1 to 2,000,000.'));return;}
 await work(async()=>{
  state.timings=null;state.storedBytes=null;
  await show(sketchCity(recipe));
  state.saved=true;
  setTool('terrain');
  status(t('Draw the ground first: coasts, rivers, hills and roads. Then Generate city builds on it.'));
 });
}

/* ---- names ----------------------------------------------------------------- */

let pendingNames=new Set();

/**
 * Name what the city has no names for yet (or, with `everything`, all but the names the
 * author keeps), from the world's names in the place's tongue, or a blank city's chosen
 * family. `districts` limits the reading to the districts an edit replaced; `after` (a
 * promise) holds the names back until the tiles show the plan they name. Resolves to
 * false when the names could not be read.
 */
async function refreshNames(options){
 const pending=pendingNames,task=nameFeatures(pending,options);
 pending.add(task);
 try{return await task;}
 finally{pending.delete(task);}
}

async function nameFeatures(pending,{districts=null,everything=false,after=null}={}){
 const doc=editor.doc;
 if(!doc||isSketch(doc))return true;
 const features=toName(namedFeatures(doc,{districts}),doc.names,{everything});
 if(!features.length&&state.tongue)return true;
 const tongue=doc.names?.tongue||null;
 // A blank city's first names are in the tongue its style and climate fit, which is then
 // kept as its own; a city named before keeps the family it was named in.
 const fresh=!state.worldId&&!tongue&&!Object.keys(doc.names?.names||{}).length;
 const where=state.worldId&&state.placeId
  ?{worldId:state.worldId,placeId:state.placeId,region:state.region}
  :{seed:doc.header.seed,tongue:tongue||architecture(doc.header.recipe)?.tongue_hint,...(fresh?{fits:tongueFits(doc.header.recipe)}:{})};
 // A grown city's thousands of new streets take the world some seconds to name: the
 // status line says so, and says what the page said before (or since, say()) once they
 // are in.
 const naming=t('Naming {count} streets and places…',{count:number(features.length)});
 if(features.length>=1000){
  state.afterNaming=node('city-status').textContent;state.naming=naming;
  status(naming);
 }
 // A great city's quarters, squares and landmarks are named before its streets.
 const first=features.length>=1000&&!everything?headlineFeatures(features):[];
 if(first.length&&first.length<features.length){
  try{
   const early=await requestNames(first,where);
   if(pending!==pendingNames)return false;
   if(Object.keys(early.names).length&&editor.doc){
    const names=mergeNames(editor.doc.names,early.names,fresh&&early.tongue?.id?{tongue:early.tongue.id}:{});
    editor.doc={...editor.doc,names};state.doc=editor.doc;
    await view.setNames(names);overlay.draw();
   }
   if(fresh&&early.tongue?.id){where.tongue=early.tongue.id;delete where.fits;}
  }catch{/* asked again with the rest below */}
 }
 if(pending!==pendingNames)return false;
 let answer;
 try{
  const named=new Set(Object.keys(editor.doc?.names?.names||{}));
  answer=await requestNames(first.length?features.filter(row=>!named.has(row.id)):features,where);
 }catch(error){
  if(pending!==pendingNames)return false;
  if(state.naming===naming)state.naming=null;
  status(t('The city’s names could not be read: {error}',{error:error.message||String(error)}));
  return false;
 }
 try{
  if(after)await after;
  if(pending!==pendingNames)return false;
  state.tongue=answer.tongue;
  if(answer.families)state.families=answer.families;
  showTongue();
  // The document may have moved on while the names were asked for: merge into the latest.
  if(!Object.keys(answer.names).length)return true;
  const names=mergeNames(editor.doc.names,answer.names,everything&&!state.worldId?{tongue}:fresh&&answer.tongue?.id?{tongue:answer.tongue.id}:{});
  editor.doc={...editor.doc,names};
  state.doc=editor.doc;state.saved=false;
  await view.setNames(names);
  overlay.draw();showStats();inspector.render();
  gazetteer.refresh();
  return true;
 }finally{
  if(pending===pendingNames&&state.naming===naming){
   state.naming=null;
   if(node('city-status').textContent===naming)status(state.afterNaming);
  }
 }
}

/* ---- a new name (New name, beside the city's Name and a district's) ------- */

let nameDraws=0,forged={key:'',batch:0,names:[],at:0};
const SYLLABLES=['al','bar','cor','dun','el','fen','gar','hal','is','kel','lor','mar','nor','or','pen','ros','sel','tor','ul','ver','wen','yr'];
/* A name of a few syllables when no tongue can be asked: never an empty one. */
function localName(draw){
 let h=(Math.imul((Number(node('city-seed').value)>>>0)^0x9e3779b1,draw+1)>>>0)||1,name='';
 for(let k=0,n=2+(h%2);k<n;k++){h=Math.imul(h^(h>>>15),2246822507)>>>0;name+=SYLLABLES[h%SYLLABLES.length];}
 return name[0].toUpperCase()+name.slice(1);
}
/* The tongue a world's place speaks, as far as the page knows it yet. */
function worldTongue(){
 return state.tongue?.id||editor.doc?.header?.culture?.tongue_id||state.site?.recipe?.worldContext?.culture?.tongue_id||'';
}
/* A world's town name from its name forge (world/name_forge.py), in the place's tongue
   and never one the world already has: a batch at a time, each click the next. */
async function forgeTownName(current){
 const tongue=worldTongue(),key=`${state.worldId}|${tongue}`;
 if(forged.key!==key)forged={key,batch:0,names:[],at:0};
 for(let tries=0;tries<4;tries++){
  if(forged.at>=forged.names.length){
   const query=new URLSearchParams({kind:'town',count:'12',batch:String(forged.batch++)});
   if(tongue)query.set('tongue',tongue);
   if(current)query.append('exclude',current);
   const response=await fetch(`/api/worlds/${encodeURIComponent(state.worldId)}/name-forge?${query}`,{cache:'no-store'});
   const body=await response.json().catch(()=>({}));
   if(!response.ok)throw Error(body.error||t('The server answered {status}.',{status:response.status}));
   forged.names=(body.names||[]).map(row=>String(row.name||'').trim()).filter(Boolean);forged.at=0;
   if(!forged.names.length)return '';
  }
  const name=forged.names[forged.at++];
  if(name.toLowerCase()!==current.toLowerCase())return name;
 }
 return '';
}
/* A blank city's name in its tongue: the open city's, else the one the form's style and
   climate fit (world/city_names.py default_tongue). */
async function blankTownName(current){
 const doc=editor.doc&&!isSketch(editor.doc)?editor.doc:null;
 const tongue=architecture(recipeFromForm())?.tongue_hint||doc?.names?.tongue||(doc?state.tongue?.id:null)||editor.doc?.names?.tongue||null;
 const seed=Math.max(0,Math.round(Number(node('city-seed').value))||0);
 for(let tries=0;tries<4;tries++){
  const id=`city-name:${++nameDraws}`;
  const answer=await requestNames([{id,kind:'town'}],{seed,tongue,...(tongue?{}:{fits:tongueFits(recipeFromForm())})});
  const name=String(answer.names[id]||'').trim();
  if(name&&name.toLowerCase()!==current.toLowerCase())return name;
 }
 return '';
}
/* New name: one click, a fresh name in the Name box; a name typed there is only ever
   replaced by this click. */
async function newCityName(){
 if(state.busy||editor.busy||state.nameBusy)return;
 const current=node('city-name').value.trim();
 state.nameBusy=true;controls();
 let name='';
 try{name=state.worldId?await forgeTownName(current):await blankTownName(current);}
 catch(error){if(state.worldId)status(t('A new name could not be made: {error}',{error:error.message||String(error)}));}
 // A blank city always gets one: a few syllables when its tongue could not be asked.
 if(!name&&!state.worldId)name=localName(++nameDraws);
 state.nameBusy=false;controls();
 node('city-name-new').focus();
 if(!name)return;
 node('city-name').value=name;
 node('city-name').dispatchEvent(new Event('input',{bubbles:true}));
 status(state.doc&&!isSketch(state.doc)?t('Named it {name}. Generate city plans it under this name.',{name}):t('Named it {name}.',{name}));
}
/* A fresh name for one of the open city's features (a district's New name), in the
   city's tongue, unlike any name the city already has. */
async function newFeatureName({id,kind,type=null}){
 const doc=editor.doc;
 if(!doc)return '';
 const taken=new Set(Object.values(doc.names?.names||{}).map(name=>String(name).toLowerCase()));
 const where=state.worldId&&state.placeId?{worldId:state.worldId,placeId:state.placeId,region:state.region}
  :{seed:doc.header.seed,tongue:doc.names?.tongue||state.tongue?.id||null};
 // One "Old" district a city (city-names.js oldTownCore).
 const asked=type==='old-town'&&id!==oldTownCore(doc.header)?'quarter':type;
 for(let tries=0;tries<6;tries++){
  const row={id:`${id}~new-${++nameDraws}`,kind,...(asked?{type:String(asked).replace(/[-_]/g,' ')}:{})};
  const answer=await requestNames([row],where);
  const name=String(answer.names[row.id]||'').trim();
  if(name&&!taken.has(name.toLowerCase()))return name;
 }
 return '';
}

/* Say `text` on the status line, or, while a great many names are on their way, once
   they are in: a change is not told done while its map still shows no names. */
function say(text){
 if(state.naming&&node('city-status').textContent===state.naming)state.afterNaming=text;
 else status(text);
}

function showTongue(){
 const select=node('city-tongue'),doc=editor.doc;
 node('city-tongue-label').textContent=state.tongue?t('Names in {tongue}',{tongue:state.tongue.label}):'';
 if(!state.families.length||state.worldId){controls();return;}
 const chosen=doc?.names?.tongue||state.tongue?.id||'';
 select.replaceChildren(...state.families.map(f=>new Option(f.label,f.id)));
 select.value=chosen;
 controls();
}

/* A blank city's names in another language family: every name but the author's own. */
async function changeTongue(){
 const doc=editor.doc;
 if(!doc||isSketch(doc))return;
 editor.doc={...doc,names:{...namesTable(doc.names),tongue:node('city-tongue').value}};
 state.doc=editor.doc;
 await refreshNames({everything:true});
 status(t('Names drawn again in {tongue}.',{tongue:state.tongue?.label||''}));
}

function cancel(message){
 engine.terminate();
 engine=newEngine();
 editor.runner=poolRunner(engine);
 status(message||t('Stopped.'));
}

async function refreshSaved(select=null){
 const list=node('city-saved');
 let cities=[];
 try{cities=await listCities({worldId:state.worldId});}
 catch(error){if(!state.busy&&!state.doc)status(t('Could not list saved cities: {error}',{error:error.message}));}
 list.replaceChildren();
 if(!cities.length){
  const empty=document.createElement('option');
  empty.value='';empty.textContent=t('No saved cities yet');empty.dataset.i18n='No saved cities yet';
  list.append(empty);
 }
 for(const city of cities){
  const option=document.createElement('option');
  option.value=city.id;
  option.textContent=t('{name} · {people} {people|one:person|other:people}',{name:city.name,people:number(city.population)});
  list.append(option);
 }
 if(select)list.value=select;
 controls();
}

async function open(id,{missingOk=false}={}){
 let absent=false;
 await work(async()=>{
  status(t('Opening the city…'));
  const loaded=await loadCity(id,{worldId:state.worldId,missingOk});
  if(!loaded){absent=true;return;}
  // A world's city is its place's: its names and its saves follow that place.
  if(state.worldId)state.placeId=id;
  state.timings=null;state.storedBytes=loaded.storedBytes;
  const chunks=new Map();
  for(const d of loaded.header.plan.districts){
   if(!d.counts.buildings||d.type==='castle')continue;
   const bytes=loaded.chunks.get(d.id);
   const n=new DataView(bytes.buffer,bytes.byteOffset).getUint32(4,true);
   if(!new TextDecoder().decode(bytes.subarray(8,8+n)).includes('"buildings.use"'))chunks.set(d.id,bytes);
  }
  const upgraded=chunks.size?await tiles.run('upgrade-uses',{header:loaded.header,chunks,
   names:loaded.names?.names||{},water:loaded.terrainFiles.water?.bodies||[]}):[];
  for(const {id,bytes,sha256} of upgraded){
   loaded.chunks.set(id,bytes);
   Object.assign(loaded.header.plan.districts.find(d=>d.id===id),{sha256,bytes:bytes.length});
  }
  await show(loaded);
  for(const d of upgraded)state.dirty.add(d.id);
  state.saved=true;
  status(t('Opened {name}.',{name:loaded.header.name}));
 });
 // A city saved before its names were drawn is named now.
 if(!absent&&state.doc)await refreshNames();
 return !absent;
}

async function save(){
 await work(async()=>{
  state.saveFailed=false;
  status(t('Saving the city…'));
  // Generated names belong in the same revision as the streets and their
  // directory. Finish all district batches before taking either snapshot.
  await Promise.all(pendingNames);
  const doc=editor.doc;
  let header;
  try{
   // A city of a world's place is kept in that world; any other is a blank city.
   const worldId=state.worldId&&state.placeId?state.worldId:null;
   // The street and address gazetteer goes with it, for the World Bible's Cities chapter.
   const listed=await gazetteer.forSave();
   header=doc.header.id==='unsaved'||!doc.header.revision
    ?await createCity(doc,{worldId,placeId:state.placeId,gazetteer:listed})
    :await saveCity(doc,{worldId,districts:state.wholeDirty?null:[...state.dirty],gazetteer:listed});
  }catch(error){
   state.saveFailed=true;
   if(error.status===409){status(t('This city was saved from another window. Open it again to see that version.'));return;}
   throw error;
  }
  editor.doc={...editor.doc,header};
  state.doc=editor.doc;
  state.saved=true;state.dirty.clear();state.wholeDirty=false;
  view.refresh(header);
  await refreshSaved(header.id);
  // The world's map, open behind this page, draws the saved city in place of its plan of the town.
  // Opened in a window of its own, the world's pages hear of it on the cities channel
  // (web/world-exploration.js passes it on as the same event).
  try{
   const detail={worldId:state.worldId,placeId:state.placeId};
   if(state.worldId&&state.placeId&&parent!==window)parent.document.dispatchEvent(new CustomEvent('cartovox:city-saved',{detail}));
   else if(state.worldId&&state.placeId&&typeof BroadcastChannel==='function'){const channel=new BroadcastChannel('cartovox-cities');channel.postMessage({type:'city-saved',...detail});channel.close();}
  }catch{}
  status(state.worldId&&state.placeId?t('Saved {name} in its world.',{name:header.name}):t('Saved {name}.',{name:header.name}));
 });
}

/* A place in a world: its saved city when the world keeps one, else its site, its
   recipe, then the plan, on its region map's finer ground when it came from one. */
async function openFromWorld(){
 // The document header is the authoritative existence check. A missing
 // save opens the world's site, while a damaged save reports its error.
 if(!await open(state.placeId,{missingOk:true})){await planFromWorld();return;}
 // A saved plan opens intact. Its next Generate uses the current dossier target,
 // including a target cleared since the city was saved.
 const header=state.doc?.header;
 if(!header)return;
 const query=new URLSearchParams({settlement:state.placeId});
 if(state.region)query.set('region',state.region);
 try{
  const response=await fetch(`/api/worlds/${encodeURIComponent(state.worldId)}/settlement-context?${query}`);
  if(!response.ok)return;
  const latest=(await response.json()).recipe?.settlement?.targetAreaKm2;
  if(state.doc?.header===header&&!areaEdited&&latest!==header.recipe.worldContext?.design?.target_area_km2)setArea(latest);
 }catch{/* The saved plan and its recorded target are still available. */}
}
/* `keepForm`: Generate city was pressed, so the name, people and seed the author set
   in the form are planned with, not the place's own (they used to be reset silently),
   on the ground the author drew on this place's city. */
async function planFromWorld({keepForm=false}={}){
 const asked={name:node('city-name').value.trim(),population:Math.round(Number(node('city-population').value)),
  seed:Math.round(Number(node('city-seed').value))};
 const from=keepForm&&editor.doc?.header.frame.site?.place_id===state.placeId?editor.doc:null;
 const area=formArea;
 const overrideArea=keepForm&&areaEdited;
 const customArea=from&&from.header.recipe.settlement.targetAreaKm2!==from.header.recipe.worldContext?.design?.target_area_km2;
 const extentM=(overrideArea||customArea)&&area>0?siteExtentFor(asked.population,null,area):null;
 await work(async()=>{
  status(t('Reading the ground at this place…'));
  state.site=null;
  state.site=await citySite(state.worldId,state.placeId,{region:state.region,extentM,
   cellM:extentM?Math.max(asked.population<50000?5:10,Math.ceil(extentM/2048)):null});
 });
 if(!state.site)return;
 const recipe=structuredClone(state.site.recipe);
 if(node('city-kind').value!=='castle')layoutForm.apply(recipe);
 const cityStyle=node('city-plan-style')?.value||'as-grown';
 if(node('city-kind').value==='castle'||cityStyle==='as-grown')delete recipe.cityStyle;
 else recipe.cityStyle=cityStyle;
 const services=recipe.worldContext?.town_roster?.services;
 if(services){
  recipe.settlement.temple=services.some(row=>row.kind==='temples'&&row.count>0);
  recipe.settlement.trade=services.some(row=>row.kind==='market'&&row.count>0);
 }
 // Temples and churches, when the author chose few or none, has the last word over the
 // town roster's temples.
 const faith=faithChoice();
 if(faith==='auto')delete recipe.settlement.faith;
 else{recipe.settlement.faith=faith;recipe.settlement.temple=faith!=='none';}
 if(overrideArea||(customArea&&recipe.settlement.targetAreaKm2===from.header.recipe.worldContext?.design?.target_area_km2)){
  if(area===null)delete recipe.settlement.targetAreaKm2;
  else recipe.settlement.targetAreaKm2=area;
 }
 if(keepForm){
  if(asked.name)recipe.settlement.name=asked.name;
  if(Number.isInteger(asked.population)&&asked.population>=1&&asked.population<=POPULATION_MAX)recipe.settlement.population=asked.population;
  if(Number.isInteger(asked.seed))recipe.seed=asked.seed;
 }
 restoreRecipe(recipe);
 const field=await fieldFromSite(state.site);
 const files=fieldToDocument(field);
 const terrain={meta:files.meta,height:files.height,water:files.water};
 if(node('city-kind').value==='castle'){await generateCastle(recipe,{site:state.site.site,terrain,from});return;}
 await generate(recipe,{site:state.site.site,terrain,from});
 // A fort opens as its walled garrison town; the castle alone is one choice away.
 if(state.site.settlement?.tier==='Fort'&&state.doc)status(t('A fort opens as its walled garrison town. For the castle alone, choose Plan › Fort or castle, then Generate castle.'));
}

/* A scene made with the earlier settlement maker (owner decision D1): its recipe is
   planned again here; what was edited by hand in it is not carried over. */
async function planOldScene(sceneId){
 let recipe=null;
 await work(async()=>{
  status(t('Reading the scene’s plan…'));
  const response=await fetch(`/api/scenes/${encodeURIComponent(sceneId)}/settlement-source`);
  const source=await response.json().catch(()=>({}));
  if(!response.ok)throw Error(source.error||t('This scene has no settlement plan.'));
  const saved=source.geojson?.metadata?.cartovox_generator?.recipe||source.source?.geojson?.metadata?.cartovox_generator?.recipe;
  if(!saved?.settlement)throw Error(t('This scene has no settlement plan.'));
  // Only what the city engine plans from: the town, its water, its seed and its world.
  recipe={version:1,engine:'auto',seed:Number.isInteger(saved.seed)?saved.seed:42,
   settlement:{...saved.settlement,population:Math.max(1,Math.min(POPULATION_MAX,Math.round(Number(saved.settlement.population)||800)))},
   ...(saved.waterSystem?{waterSystem:saved.waterSystem}:{}),...(saved.worldContext?{worldContext:saved.worldContext}:{})};
 });
 if(!recipe)return;
 layoutForm.restore(recipe);
 node('city-culture').value=architecture(recipe)?.id||'';
 node('city-plan-style').value=CITY_STYLE_IDS.includes(recipe.cityStyle)?recipe.cityStyle:'as-grown';
 syncCityStyle();
 node('city-name').value=recipe.settlement.name||'City';
 setPopulation(recipe.settlement.population);
 node('city-seed').value=String(recipe.seed);
 await generate(recipe,{notice:t('Made with the earlier settlement maker: planned again from its recipe. Its hand edits are not carried over; save to keep this city.')});
}

/* A world without a place (Make › Make a town opens the page on a world): its
   settlements to choose from, searched by name, and a line about the one chosen. */
let placeSearch=0;
async function listPlaces(){
 const ticket=++placeSearch,select=node('city-place');
 const query=new URLSearchParams({q:node('city-place-search').value.trim(),offset:'0',limit:'50'});
 let answer;
 try{
  const response=await fetch(`/api/worlds/${encodeURIComponent(state.worldId)}/settlement-catalog?${query}`);
  answer=await response.json();
  if(!response.ok)throw Error(answer.error||response.status);
 }catch(error){status(t('This world’s settlements could not be read: {error}',{error:error.message||String(error)}));return;}
 if(ticket!==placeSearch)return;
 select.replaceChildren(...answer.settlements.map(row=>new Option(`${row.name} · ${t(row.tier)}`,row.id)));
 if(answer.settlements.length)await describePlace();
 else node('city-place-about').textContent=t('No settlement of this world has that name.');
 offerWorld();
}
async function describePlace(){
 const id=node('city-place').value;
 if(!id)return;
 const about=node('city-place-about');
 try{
  const response=await fetch(`/api/worlds/${encodeURIComponent(state.worldId)}/settlement-context?${new URLSearchParams({settlement:id})}`);
  const answer=await response.json();
  if(!response.ok)throw Error(answer.error||response.status);
  if(node('city-place').value!==id)return;
  const place=answer.settlement||{},evidence=answer.context?.evidence||{};
  const people=Number(answer.recipe?.settlement?.population||place.population||0),world=Number(place.population||0);
  about.textContent=t('{name}: {people} {people|one:person|other:people}, {biome}, {height} m above the sea.',{name:place.name||id,
   people:number(world||people),biome:t(String(evidence.biome||'')),height:number(Math.round(Number(evidence.elevation)||0))});
  // A town where the world's highways meet is planned larger than the World map's figure.
  if(world&&people>world)about.textContent+=' '+t('Planned for {people} {people|one:person|other:people}: the world’s roads meet there.',{people:number(people)});
  placeForm={name:place.name||'',people,area:answer.recipe?.settlement?.targetAreaKm2};
  followPlace();
 }catch(error){about.textContent=t('This place could not be read: {error}',{error:error.message||String(error)});}
}
/* With "A settlement in a world" chosen, the form's name and population are
   the chosen settlement's, not Blank ground's own Westmarch (a market town), which
   sat beside "Kawakura: 91,000 people" as if both would be planned. */
let placeForm=null;
function followPlace(){
 if(!placeForm||!node('city-start-world').checked||node('city-start-world').disabled)return;
 if(placeForm.name)node('city-name').value=placeForm.name;
 if(placeForm.people>0)setPopulation(placeForm.people);
 setArea(placeForm.area);
}
/* Opened on a world without a place, the page keeps its settlement list
   once a town is planned, so another can be chosen: it used to read the
   town just planned as the page's own place and hide the list. */
const choosingPlaces=!!state.worldId&&!state.placeId;
function offerWorld(){
 const choosing=choosingPlaces,fromUrl=!choosing&&!!(state.worldId&&state.placeId);
 node('city-world-places').hidden=!choosing;
 const ok=fromUrl||(choosing&&!!node('city-place').value);
 node('city-start-world').disabled=!ok;
 node('city-start-hint').hidden=ok||choosing;
 if(fromUrl)node('city-start-world').checked=true;
 placeAboutShown();
}

/* ---- population --------------------------------------------------------- */

const units=globalThis.AtlasUnits;
let formArea=null,areaEdited=false;
const areaNumber=value=>value.toLocaleString(document.documentElement.lang||'en',{maximumSignificantDigits:4});
const areaText=km2=>areaNumber(units.convert('area-km2',km2))+' '+t(units.areaSymbol());
function densityText(people,km2){
 const count=areaNumber(people/units.convert('area-km2',km2));
 const density=t('{count} {count|one:person|other:people}/{unit}',{count,unit:t(units.areaSymbol())});
 return unusualDensity(people,km2)?density+' · '+t('Unusual population density.'):density;
}
function showAreaHint(){
 const hint=node('city-area-density');
 hint.hidden=!(formArea>0)||node('city-kind').value==='castle';
 hint.textContent=hint.hidden?'':densityText(Number(node('city-population').value),formArea);
}
function showAreaField(){
 node('city-area-label').textContent=t('Area ({unit})',{unit:t(units.areaSymbol())});
 node('city-area').value=formArea==null?'':Number(units.convert('area-km2',formArea).toPrecision(12));
 node('city-area').setCustomValidity(formArea===null||formArea>0?'':t('Enter an area greater than zero.'));
 showAreaHint();
}
function setArea(area){
 formArea=area??null;
 areaEdited=false;
 showAreaField();
}
node('city-area').addEventListener('input',()=>{
 formArea=units.areaKm2(node('city-area').value);
 areaEdited=true;
 node('city-area').setCustomValidity(formArea===null||formArea>0?'':t('Enter an area greater than zero.'));
 showAreaHint();
});
new MutationObserver(()=>{showAreaField();showStats();}).observe(document.documentElement,{
 attributes:true,attributeFilter:['data-unit-system'],
});
setArea(null);

function setPopulation(people){
 node('city-population').value=String(people);
 node('city-population-scale').value=String(sliderFromPopulation(people));
 markPreset();
}
/* The size the population is, marked among the presets: a fresh page read
   3000 beside seven alike buttons, none saying it was a Market town
   (fresh-eyes walk, Delta V16). */
function markPreset(){
 const people=Number(node('city-population').value);
 showAreaHint();
 for(const choice of node('city-welcome-sizes').children)choice.setAttribute('aria-pressed',String(Number(choice.dataset.people)===people));
 const buttons=node('city-population-presets').children;
 POPULATION_PRESETS.forEach((preset,index)=>buttons[index]?.setAttribute('aria-pressed',String(preset.people===people)));
}
for(const preset of POPULATION_PRESETS){
 const button=document.createElement('button');
 button.type='button';button.className='city-choice';
 button.textContent=t(preset.label);
 button.dataset.i18n=preset.label;
 button.title=t('{people} {people|one:person|other:people}',{people:number(preset.people)});
 button.addEventListener('click',()=>setPopulation(preset.people));
 node('city-population-presets').append(button);
}
// The quick route changes the same controls. Selecting a look submits the form.
for(const preset of POPULATION_PRESETS.filter(p=>p.people<=60000)){
 const button=document.createElement('button');
 button.type='button';button.className='city-choice';
 button.textContent=t(preset.label);
 button.dataset.i18n=preset.label;
 button.title=t('{people} {people|one:person|other:people}',{people:number(preset.people)});
 button.dataset.people=preset.people;
 button.addEventListener('click',()=>setPopulation(preset.people));
 node('city-welcome-sizes').append(button);
}
node('city-population-scale').addEventListener('input',()=>{node('city-population').value=String(populationFromSlider(node('city-population-scale').value));markPreset();});
node('city-population').addEventListener('input',()=>{node('city-population-scale').value=String(sliderFromPopulation(node('city-population').value));markPreset();});
setPopulation(Number(node('city-population').value));

/* ---- depth: Essentials hides the specialist tools, never the city ------- */

let moreShown=false;
/* This page has no settings host of its own: it reads the stored preferences, and
   follows them when the app changes them in another window. */
function surface(){
 try{return globalThis.atlasAppSettings?.get?.()?.workspace?.surface||globalThis.AtlasAppSettings?.read?.(localStorage)?.workspace?.surface||'everything';}
 catch{return 'everything';}
}
function depthCount(){
 const main=document.querySelector('[data-city-builder]');
 const essentials=surface()==='essentials';
 main.dataset.surface=essentials&&!moreShown?'essentials':'everything';
 const held=document.querySelectorAll('[data-depth="advanced"]').length;
 const more=node('city-more');
 more.hidden=!essentials;
 more.setAttribute('aria-pressed',String(moreShown));
 more.textContent=moreShown?t('Fewer tools'):t('{count} {count|one:more tool|other:more tools}',{count:held});
}
node('city-more').addEventListener('click',()=>{moreShown=!moreShown;depthCount();});
document.addEventListener('DOMContentLoaded',depthCount);
addEventListener('storage',depthCount);
addEventListener('atlas:preferences-changed',depthCount);
addEventListener('atlas:interface-language-changed',()=>{
 controls();
 syncCityStyle();
 if(editor.selection?.kind==='feature')inspector.render();
 showAreaField();showStats();
 depthCount();
 showScale();
 for(const id of ['city-population-presets','city-welcome-sizes']){
  [...node(id).children].forEach((button,index)=>{
   button.title=t('{people} {people|one:person|other:people}',{people:number(POPULATION_PRESETS[index].people)});
  });
 }
});

/* ---- keyboard ----------------------------------------------------------- */

const typing=target=>target instanceof Element&&!!target.closest('input,textarea,select,[contenteditable]:not([contenteditable="false"])');
document.addEventListener('keydown',event=>{
 if(typing(event.target)||document.querySelector('dialog:modal'))return;
 const shortcut=shortcutFor(event);
 if(!shortcut)return;
 const tool=tools[editor.tool];
 if(shortcut.kind==='help'){event.preventDefault();node('city-shortcuts').showModal();return;}
 if(shortcut.kind==='inspector'){event.preventDefault();toggleInspector();return;}
 if(!editor.doc)return;
 if(shortcut.kind==='undo'){event.preventDefault();undo();return;}
 if(shortcut.kind==='redo'){event.preventDefault();redo();return;}
 if(shortcut.kind==='tool'){
  event.preventDefault();
  if(shortcut.tool==='fill'){settings.districtMode='fill';setTool('district');renderOptions();}
  else setTool(shortcut.tool);
  return;
 }
 if(shortcut.kind==='finish'&&tool?.finish){event.preventDefault();tool.finish();overlay.drawDraft();return;}
 if(shortcut.kind==='back'&&tool?.back){event.preventDefault();tool.back();overlay.drawDraft();return;}
 // With nothing being drawn, Backspace deletes what is selected, as Delete does.
 if(shortcut.kind==='back'&&editor.tool==='select'){event.preventDefault();deleteSelection();return;}
 if(shortcut.kind==='cancel'){
  if(tool?.cancel?.()){overlay.drawDraft();return;}
  if(editor.tool!=='select'){setTool('select');return;}
  editor.select(null);
  return;
 }
 if(shortcut.kind==='delete'){event.preventDefault();deleteSelection();}
});

/* ---- wiring ------------------------------------------------------------- */

// Only changes on the open plan are at risk. Earlier snapshots remain in Undo.
function confirmReplan(){
 if(!state.doc||isSketch(state.doc))return true;
 const dialog=node('city-replan'),list=node('city-at-risk');
 const labels=[];
 for(const entry of [...history.done].reverse()){
  if(entry.snapshot)break;
  if(entry.label&&!labels.includes(entry.label))labels.push(entry.label);
 }
 list.replaceChildren();
 for(const label of labels){
  const item=document.createElement('li');item.textContent=label;list.append(item);
 }
 const note=node('city-replan-note');
 note.dataset.i18n=labels.length?'A new plan replaces the streets, districts and buildings. These changes may be lost.':'A new plan replaces the streets, districts and buildings.';
 note.textContent=t(note.dataset.i18n);
 dialog.returnValue='cancel';
 return new Promise(resolve=>{
  dialog.addEventListener('close',()=>resolve(dialog.returnValue==='replace'),{once:true});
  dialog.showModal();
 });
}

settingsPanel.addEventListener('invalid',()=>showSettings(true),true);
settingsPanel.addEventListener('submit',async event=>{
 event.preventDefault();
 await tools[editor.tool]?.finishShape?.();
 if(!await confirmReplan())return;
 let fromWorld=startsFromWorld();
 // Ground drawn on blank ground cannot be laid on a world place's own: rather than set
 // it aside unasked (the map seemed to go back to how it was), the author chooses.
 if(fromWorld&&drawnOnBlank(editor.doc)&&await ask(t('You drew ground on blank ground, but “A settlement in a world” is chosen, so Generate city would plan that place on its own ground and set your drawing aside. Plan the city on what you drew instead?'))){
  startBlank();controls();
  fromWorld=false;
 }
 // A blank sheet the author drew on is planned with what they drew, and so is a city
 // whose ground they redrew with the Terrain tool.
 if(!fromWorld){
  if(node('city-kind').value==='castle'){generateCastle(recipeFromForm(),{from:editor.doc});return;}
  const palette=event.submitter?.dataset.palette;
  generate(recipeFromForm(),{from:editor.doc,palette,townSite:palette?quick.site():null});
  return;
 }
 if(choosingPlaces&&node('city-place').value!==state.placeId){
  // The place chosen from the world's list: its saved city, or a plan at its site.
  state.placeId=node('city-place').value;
  offerWorld();
  if(areaEdited)planFromWorld({keepForm:true});
  else openFromWorld();
  return;
 }
 planFromWorld({keepForm:true});
});
let placeTimer=null;
node('city-place-search').addEventListener('input',()=>{clearTimeout(placeTimer);placeTimer=setTimeout(listPlaces,250);});
node('city-place').addEventListener('change',()=>{node('city-start-world').checked=true;describePlace();offerWorld();});
node('city-start-world').addEventListener('change',followPlace);
/* The chosen settlement's line ("Ankhanakhla: 248,400 people") is said only
   while that settlement is what will be planned; beside Blank ground's
   Westmarch of 3,000 it read as if both would be. */
/* Opened on no world (Scene Studio's "New settlement from a world", the
   Library's City builder), the saved worlds to plan a settlement in:
   choosing one reopens the page on that world, its settlements to choose
   from. With no saved world the hint says where settlements come from. */
async function listWorlds(){
 const select=node('city-world');
 let worlds=[];
 try{
  const response=await fetch('/api/scenes/targets');
  const answer=await response.json();
  if(!response.ok)throw Error(answer.error||response.status);
  worlds=answer.worlds||[];
 }catch(_error){return;}
 if(!worlds.length)return;
 const prompt=new Option(t('Choose a world'),'');
 prompt.dataset.i18n='Choose a world';
 prompt.disabled=true;prompt.selected=true;
 select.replaceChildren(prompt,...worlds.map(row=>new Option(row.name,row.id)));
 node('city-world-row').hidden=false;
 node('city-start-hint').hidden=true;
 if(params.get('start')==='world')select.focus();
}
node('city-world').addEventListener('change',()=>{
 const id=node('city-world').value;
 if(id)location.assign('/city-builder.html?'+new URLSearchParams({world_id:id,start:'world'}));
});
function placeAboutShown(){node('city-place-about').hidden=!node('city-start-world').checked;}
for(const radio of document.querySelectorAll('input[name="city-start"]'))radio.addEventListener('change',()=>{placeAboutShown();controls();});
node('city-place').addEventListener('change',placeAboutShown);
node('city-name-new').addEventListener('click',newCityName);
node('city-cancel').addEventListener('click',()=>cancel());
node('city-save').addEventListener('click',save);
node('city-retry').addEventListener('click',save);
node('city-discover-share').addEventListener('click',async event=>{
 const trigger=event.currentTarget;
 const {share}=await import('./discover-share.js');
 await share(async()=>{
  const {exportPng,exportArea}=await import('./city-export.js');
  const area=exportArea(view,'whole');
  const result=await exportPng(view,{area,mpp:Math.max(area[2]-area[0],area[3]-area[1])/700});
  const reader=new FileReader();
  const picture=await new Promise((resolve,reject)=>{
   reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(reader.error);
   reader.readAsDataURL(new Blob(result.parts));
  });
  const {packForSave}=await import('./cartovox-city-doc.js');
  const snapshot=await packForSave(editor.doc);
  snapshot.document=structuredClone(snapshot.document);
  snapshot.document.id='shared-city';
  snapshot.document.frame.site=null;
  delete snapshot.document.recipe.worldContext;
  return {kind:'city',title:editor.doc.header.name,picture,recipe:{snapshot}};
 },trigger);
});
node('city-open').addEventListener('click',()=>{if(node('city-saved').value)open(node('city-saved').value);});
/* The Showcase's finished cities: "Open a copy" saves the reader's own standalone copy
   and opens it (city-showcase.js). */
const showcase=createShowcase({node,t,number,openCopy:async entry=>{
 if(state.doc&&!state.saved&&!await ask(t('Your changes to {name} are not saved. Open the copy and leave them?',{name:state.doc.header.name})))return false;
 const response=await fetch('/'+entry.city);
 if(!response.ok)throw Error(t('The showcase could not be read.'));
 const saved=await fetch('/api/cities',{method:'POST',headers:{'Content-Type':'application/json',
  'X-Atlas-Session':document.querySelector('meta[name="atlas-session-token"]')?.content||''},
  body:JSON.stringify(await response.json())});
 const result=await saved.json().catch(()=>({}));
 if(!saved.ok)throw Error(result.error||t('The server answered {status}.',{status:saved.status}));
 const id=result.document.id;
 // The copy is a standalone city: a page opened for a world's place opens it on its own.
 if(state.worldId){location.assign('/city-builder.html?'+new URLSearchParams({city:id}));return true;}
 await refreshSaved(id);
 return open(id);
}});
node('city-showcase-open').addEventListener('click',()=>showcase.show());
node('city-saved').addEventListener('change',controls);
node('city-zoom-in').addEventListener('click',()=>view.zoomBy(1.5));
node('city-zoom-out').addEventListener('click',()=>view.zoomBy(1/1.5));
node('city-fit').addEventListener('click',()=>view.fit());
node('city-measure-toggle').addEventListener('click',()=>setTool(editor.tool==='measure'?'select':'measure'));
node('city-measure-close').addEventListener('click',()=>setTool('select'));
node('city-undo').addEventListener('click',undo);
node('city-redo').addEventListener('click',redo);
for(const button of document.querySelectorAll('[data-tool]'))button.addEventListener('click',()=>setTool(button.dataset.tool));
node('city-sketch').addEventListener('click',startSketch);
node('city-open-townsmith').addEventListener('click',()=>node('city-townsmith-file').click());
node('city-townsmith-file').addEventListener('change',async()=>{
 const file=node('city-townsmith-file').files?.[0];
 node('city-townsmith-file').value='';
 if(!file)return;
 await openTownsmithText(await file.text(),file.name);
});
// What the Places key lists: the town's sights, or only the author's landmarks.
node('city-key-places').addEventListener('change',event=>{
 if(!editor.doc)return;
 const saved=editor.doc.header.author?.keyPlaces||{};
 editor.run({type:'key.places',keyPlaces:{...saved,only:event.target.value}},t('Places in the key'));
});
function showKeyPlaces(){
 const select=node('city-key-places');
 select.value=editor.doc?.header?.author?.keyPlaces?.only==='mine'?'mine':'all';
 select.disabled=!editor.doc||isSketch(editor.doc)||!!state.busy;
}
editor.addEventListener('change',showKeyPlaces);
node('city-another').addEventListener('click',async()=>{
 if(!state.doc||state.busy||editor.busy||!await confirmReplan())return;
 const {recipe,style}=state.doc.header;
 // A new generated plan, with the previous one in the normal undo history.
 const roll=crypto.getRandomValues(new Uint32Array(1))[0]>>>1;
 const seed=roll===recipe.seed?(roll+1)&0x7fffffff:roll;
 // The same site laid again from the new seed, with the rest of the drawn ground.
 const townSite=siteOf(state.doc.header);
 generate({...recipe,seed},{palette:style.palette,...(townSite?{from:state.doc,townSite}:{})});
});
node('city-tongue').addEventListener('change',()=>work(changeTongue));
node('city-back').addEventListener('click',event=>{
 // Back to the world this city belongs to; inside the app, its window is still open behind.
 event.preventDefault();
 if(!state.worldId){CartoVoxPage.go('/');return;}
 const back=new URLSearchParams({scene_world:state.worldId});
 if(state.region)back.set('scene_region',state.region.split(':')[0]);
 else if(state.placeId)back.set('scene_feature',`cities:${state.placeId}`);
 const href=`/?${back}`;
 if(globalThis.CartoVoxPage)CartoVoxPage.go(href);else location.href=href;
});
node('city-regenerate-unlocked').addEventListener('click',()=>work(async()=>{
 status(t('Planning every unlocked district again…'));
 const seed=Math.floor(Math.random()*2147483647);
 const started=performance.now();
 const result=await editor.run({type:'city.regenerate_unlocked',seed},t('Regenerate everything unlocked'));
 if(!result)return;
 // Generated in: this plan's time, not the first one's.
 state.timings={total:performance.now()-started};
 showStats();
 say(t('Planned {count} {count|one:district|other:districts} again.',{count:result.patch.replaced?.length||0}));
}));
node('city-target-apply').addEventListener('click',()=>{
 const people=Math.round(Number(node('city-target').value));
 if(!Number.isInteger(people)||people<1||people>POPULATION_MAX){status(t('Choose a population from 1 to 2,000,000.'));return;}
 setPeople(people);
});

/* Plan the city for `people`: a world city whose ground is too small for them first
   has its site read wider. Says so when the land holds fewer than were asked for. */
async function setPeople(people){
 const doc=editor.doc;
 if(!doc||editor.busy||state.busy)return;
 const label=t('Plan for {people} {people|one:person|other:people}',{people:number(people)});
 const started=performance.now();
 let ground=null;
 if(state.worldId&&state.placeId&&doc.header.frame.site&&!isSketch(doc)&&!isCastleDoc(doc)&&people>doc.header.population.target){
  try{
   state.busy=true;controls();
   ground=await widerGround(doc,people,{runner:poolRunner(engine),
    readSite:async(extentM,cellM)=>{
     status(t('Reading wider ground at this place for {people} {people|one:person|other:people}…',{people:number(people)}));
     return citySite(state.worldId,state.placeId,{extentM,cellM,region:state.region});
    }});
  }catch(error){status(t('That change could not be made: {error}',{error:error.message||String(error)}));return;}
  finally{state.busy=false;controls();}
 }
 const result=await runCommand({type:'city.set',changes:{population:people,...(ground?{ground}:{})}},label);
 if(!result)return;
 // Generated in: this plan's time (wider ground read and planned on), not the first one's.
 state.timings={total:state.ranAt-started};
 showStats();
 if(ground)view.fit();
 // The plan says when the land within reach ran out before everyone had a place.
 const header=editor.doc.header,placed=header.population.placed;
 const short=(header.diagnostics||[]).some(note=>note.startsWith('The ground ran out'));
 if(short||placed<people*.97)say(t('The land here holds about {placed} of the {people} people asked for: the sea, lakes and steep ground leave no room to spread, so the city is built as densely as it can be.',{placed:number(placed),people:number(people)}));
}
node('city-kind').addEventListener('change',controls);
node('city-plan-style').addEventListener('change',syncCityStyle);
node('city-castle-replan').addEventListener('click',()=>runCommand({type:'castle.set',changes:{style:node('city-castle-plan-style').value,moat:node('city-castle-plan-moat').value}},t('Plan the castle again')));
node('city-rebalance-apply').addEventListener('click',()=>runCommand({type:'city.rebalance'},t('Rebalance the town')));
node('city-shortcuts-open').addEventListener('click',()=>node('city-shortcuts').showModal());
node('city-shortcuts').querySelector('[data-panel-close]').addEventListener('click',()=>node('city-shortcuts').close());
node('city-view').addEventListener('keydown',event=>{if(!typing(event.target)&&view.handleKey(event))event.preventDefault();});
addEventListener('beforeunload',event=>{if(state.doc&&!state.saved){event.preventDefault();event.returnValue='';}});
// Inside the app this page is a workspace: it may be unloaded only when nothing is unsaved.
// Building a new city is a preview until the author chooses to keep it.
globalThis.CartoVoxClose?.watch('city',()=>{
 if(state.doc&&(!state.saved||queued||editor.busy))return ['Edits to the city {name}',{name:state.doc.header.name}];
},async manual=>{
 await commands;
 if(!await globalThis.CartoVoxClose.idle(()=>editor.busy||state.busy||queued))return;
 if(manual&&state.doc&&!state.saved)await save();
});
globalThis.CartoVoxPage?.onFlush(()=>!state.busy&&!editor.busy&&(state.saved||!state.doc));

// For journeys and the frame-time probe: the view, the editor and the open document.
globalThis.CartoVoxCityBuilder={view,state,tiles,editor,overlay,history,refreshNames,panels,underground,gazetteer,lotAt,get engine(){return engine;}};

status(t('Ready.'));
fillCityStyles();
syncCityStyle();
node('city-tool-title').textContent=TOOL_NAMES[editor.tool]();
offerWorld();
renderHistory();
inspector.render();
depthCount();
controls();
// A town grown in the Empire Builder brings its name and its people.
if(params.get('name')&&!params.has('city')&&!state.placeId){
 node('city-name').value=params.get('name').slice(0,80);
 const people=Math.round(Number(params.get('population')));
 if(people>0)setPopulation(Math.min(people,POPULATION_MAX));
}
// Only fold a blank form. Linked places and incoming plans keep their setup.
const blankStart = [...params.keys()].every(key => key === 'start') && params.get('start') !== 'world';
if (blankStart && !node('city-quick').hidden) showSettings(false);
// A direct link can load its document or site while the list is reading.
const savedList=refreshSaved(params.get('city')||state.placeId);
// The Library's Studios menu opens the Showcase (?showcase, or ?showcase=<id> at one city).
if(params.has('showcase'))showcase.show(params.get('showcase')&&params.get('showcase')!=='1'?params.get('showcase'):null);
if(params.get('townsmith')==='1'&&!state.worldId)await openStoredTownsmith();
else if(params.get('discover')&&!state.worldId){
 const catalogue=await (await fetch('/api/discover')).json();
 const entry=catalogue.entries?.find(row=>row.kind==='city'&&row.id===params.get('discover'));
 if(entry?.recipe.city){
  const response=await fetch('/'+entry.recipe.city);
  if(!response.ok)throw Error(t('Discover could not be read.'));
  const saved=await fetch('/api/cities',{method:'POST',headers:{'Content-Type':'application/json',
   'X-Atlas-Session':document.querySelector('meta[name="atlas-session-token"]')?.content||''},
   body:JSON.stringify(await response.json())});
  const result=await saved.json();
  if(!saved.ok)throw Error(result.error||t('Discover could not be read.'));
  await open(result.document.id);
 }else if(entry){
  node('city-name').value=entry.name;
  for(const field of ['seed','population','water','farming'])node('city-'+field).value=String(entry.recipe[field]);
  await generate(recipeFromForm());
 }else status(t('Discover could not be read.'));
}else if(params.has('shared_city')&&!state.worldId){
 node('city-name').value=params.get('shared_city');
 for(const field of ['seed','population','water','farming'])node('city-'+field).value=params.get(field);
 await generate(recipeFromForm());
}else if(params.get('city'))await open(params.get('city'));
else if(state.worldId&&state.placeId)await openFromWorld();
// The command palette's world search opens a city at one of its streets, inns or shops.
if(params.get('find')&&state.doc)await gazetteer.show(params.get('find'),params.get('near')||'');
else if(params.get('scene'))await planOldScene(params.get('scene'));
else if(choosingPlaces){
 await listPlaces();
 // Scene Studio's "New settlement from <world>" asks for the world's own
 // settlement (start=world). Left on Blank ground, Generate planned a
 // Westmarch that had nothing to do with the world.
 if(params.get('start')==='world'&&!node('city-start-world').disabled){
  node('city-start-world').checked=true;
  followPlace();
 }
}
else if(!state.worldId)await listWorlds();

await savedList;

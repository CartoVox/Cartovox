/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the city in the earlier settlement maker's own terms (Delta V15).
 *
 * The city document keeps its fabric in columnar chunks (cartovox-city-doc.js). The
 * settlement maker's modules that still serve city builders read a settlement as
 * GeoJSON-like features in the town's metres, y south: its illustrated renderer
 * (renderScene, cartovox-settlement.js), its water network and food budget
 * (cartovox-settlement-conduits.js, -food.js, -land.js), its growth reading
 * (cartovox-settlement-growth.js), and Scene Studio's "Step inside a building"
 * (world/scene_interiors.py, which reads a scene's settlement-source.json). This module
 * turns the part of a city inside a box into those features, so every one of them works
 * on a city as it did on a settlement:
 *
 *  - cityFeatures(doc, box, options) → the features ({id, type, geometry, properties});
 *  - illustratedScene / illustratedSvg → the illustrated sheet of a box;
 *  - sheetStyle, sheetLegendKeys, sheetLabels, sheetOverlay → its title cartouche, key,
 *    scale, compass and names, laid out as the city's other exports lay theirs;
 *  - settlementSource → the {svg, geojson} a Scene Studio scene keeps of its city.
 *
 * Nothing here changes the city: the features are a reading of it, made again whenever
 * they are asked for.
 */
import {useColumns} from './cartovox-city-premises.js';
import {buildingPlace,decodeChunk} from './cartovox-city-doc.js';
import {pointInRing,distToSegment} from './cartovox-settlement-geom.js';
import {fieldFromDocument} from './cartovox-city-terrain.js';
import {countryside,fieldRoads,farmingFor,fieldsShortOf} from './cartovox-city-art-vegetation.js';
import {mineWorkings,worksFeatures} from './cartovox-city-upland.js';
import {renderScene,CATALOG,VERSION as SETTLEMENT_VERSION,PALETTES} from './cartovox-settlement.js';
import {villagePlan} from './cartovox-settlement-castle.js';
import {tradeBuildings} from './cartovox-city-gazetteer.js';
import {styleFor,mix,LAYERS} from './cartovox-city-art-styles.js';
import {opsToSvg} from './cartovox-city-art-svg.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

/** Features a sheet or a scene may hold (the settlement maker's own cap). */
export const SHEET_MAX_FEATURES=50000;
/** The most an illustrated PNG or SVG of the city holds: a whole city of about a million
    people. It is drawn once and written to a file, never kept as a scene. */
export const EXPORT_LIMITS={features:200000,bytes:192*1024*1024};
/** The settlement maker's population cap, which its recipe validator holds to. */
const RECIPE_POPULATION=200000;

/* Chunk building kinds in the settlement maker's words (world/scene_interiors.py
   BUILDINGS knows these). A kind it has no word for is a house. */
const BUILDING_KIND={house:'house',church:'temple',abbey:'temple',stall:'house',hall:'hall',works:'forge',warehouse:'granary',
 keep:'keep',tower:'tower',gatehouse:'gatehouse',chapel:'chapel',kitchen:'kitchen',stable:'stable',barracks:'barracks',
 granary:'granary',forge:'forge',smithy:'forge',temple:'temple',market:'market',mill:'mill',windmill:'windmill',watermill:'watermill',inn:'inn'};
/* Open blocks, as the settlement maker lays them: the market place, the green, gardens. */
const OPEN_WARD={market:{kind:'market',role:'market-place'},green:{kind:'meadow',role:'village-green'},garden:{kind:'field',asset:'orchard',role:'town-garden'},
 cemetery:{kind:'meadow',role:'churchyard'}};
const WATER_KIND={sea:'coast',lake:'lake',river:'river',canal:'canal',pond:'pond'};
/* A town's workings (cartovox-city-upland.js worksFeatures) as the settlement maker draws
   them: heaps as mounds, the works' buildings, the yard, the pans as white water, the
   tracks as cart roads. An adit's or a shaft's mouth is its heap and buildings. */
const WORKS_SCENE={spoil_heap:{kind:'motte',role:'spoil',colors:{land:'#a39684'}},slag_heap:{kind:'motte',role:'spoil',colors:{land:'#6b645a'}},
 mine_building:{kind:'house'},headframe:{kind:'tower'},ore_yard:{kind:'yard',role:'ore-yard'},smelter:{kind:'forge'},stamp_mill:{kind:'hall'},
 salt_pan:{kind:'water',water_kind:'salt-pan',role:'salt-pan',colors:{water:'#f1efe8'}},salt_house:{kind:'house'},track:{kind:'road',class:'cart',width:2.4,role:'track'}};
/* A salt flat's crust on the sheet: near-white ground with a grey-brown edge. */
const SALT_COLOURS={land:'#f5f2ea',road:'#ebe5d6',ink:'#9d9481'};

const meets=(b,box)=>b[0]<=box[2]&&b[2]>=box[0]&&b[1]<=box[3]&&b[3]>=box[1];
const round=v=>Math.round(v*100)/100;
function boxOf(points){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of points){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 return [x0,y0,x1,y1];
}
const closed=ring=>[...ring.map(p=>[round(p[0]),round(p[1])]),[round(ring[0][0]),round(ring[0][1])]];
const line=points=>points.map(p=>[round(p[0]),round(p[1])]);

/** The square about a box's middle that holds it: a sheet and a scene are square. */
export function squareBox(box){
 const cx=(box[0]+box[2])/2,cy=(box[1]+box[3])/2,half=Math.max(box[2]-box[0],box[3]-box[1])/2;
 return [cx-half,cy-half,cx+half,cy+half];
}

/** A water body's outline: its polygon, or its centreline widened into a ribbon. */
export function waterRing(body){
 if(Array.isArray(body.polygon)&&body.polygon.length>=3)return body.polygon;
 const c=body.centreline;
 if(!Array.isArray(c)||c.length<2)return null;
 const half=Math.max(1,(Number(body.width_m)||10)/2),left=[],right=[];
 for(let i=0;i<c.length;i++){
  const a=c[Math.max(0,i-1)],b=c[Math.min(c.length-1,i+1)],dx=b[0]-a[0],dy=b[1]-a[1],l=Math.hypot(dx,dy)||1;
  const nx=-dy/l*half,ny=dx/l*half;
  left.push([c[i][0]+nx,c[i][1]+ny]);right.push([c[i][0]-nx,c[i][1]-ny]);
 }
 return [...left,...right.reverse()];
}

/* A decoded chunk of the document, cached by its sha256 so a reading never decodes twice. */
function chunkReader(doc,cache){
 return d=>{
  const hit=cache.get(d.id);
  if(hit&&hit.sha===d.sha256)return hit.chunk;
  const bytes=doc.chunks.get(d.id);
  if(!bytes)return null;
  const chunk=decodeChunk(bytes);
  cache.set(d.id,{sha:d.sha256,chunk});
  return chunk;
 };
}

/* The ground each document's terrain files were read into, so a reading never reads them twice. */
const grounds=new WeakMap();
/**
 * A city's ground (cartovox-city-terrain.js TerrainField): the one an edited document
 * carries (`doc.terrain`), else its terrain files read, as the map's tiles read them. A
 * city opened from disk carries only its files: its sheet once read no water and no
 * fields from them, so a coast town's illustrated sheet had no sea, and its quay street
 * ran out into grass.
 */
export function docField(doc){
 if(doc?.terrain)return doc.terrain;
 const files=doc?.terrainFiles,meta=doc?.header?.terrain;
 if(!files?.height||!meta)return null;
 let field=grounds.get(files);
 if(!field){field=fieldFromDocument(meta,files.height,files.water);grounds.set(files,field);}
 return field;
}

/** The countryside's fields round the city: the parcels its map draws. */
export function cityFields(doc,field=docField(doc)){
 if(!field)return {parcels:[],plots:[],trees:[]};
 return countryside(field,doc.header.plan.footprint||[],doc.header.frame.extent,doc.header.seed||0,fieldRoads(doc.header,id=>{
  const bytes=doc.chunks?.get?.(id);
  return bytes?decodeChunk(bytes):null;
 }),farmingFor(doc.header),0,null,(doc.header.plan?.walls||[]).map(w=>w.glacis?.outer).filter(Array.isArray));
}

/* Wall circuits of the plan as lines: closed rings come back to their start. */
function wallLines(header){
 const out=[];
 (header.plan?.walls||[]).forEach((w,i)=>{
  const raw=w?.ring||w?.circuit||w?.points||w?.polygon||w?.line;
  if(!Array.isArray(raw)||raw.length<2)return;
  const isClosed=!w.line;
  out.push({id:String(w.id||`w${i+1}`),points:isClosed?[...raw,raw[0]]:raw,era:w.era||null,width:Number(w.width_m)||4,
   gates:(Array.isArray(w.gates)?w.gates:[]).map(g=>Array.isArray(g)?g:g?.point).filter(Array.isArray)});
 });
 return out;
}

/**
 * The city inside `box` ([x0, y0, x1, y1], frame metres) as the settlement maker's
 * features. options:
 *  - names: {featureId: name} (names.json), shown on what has one;
 *  - fields: true to add the countryside's fields and woods (cityFields);
 *  - extras: features of other modules to add (a water network);
 *  - castle: a castle's own parts (city-castle.js castleParts), drawn in place of its
 *    district, its walls and its moat, which are the tiles' reading of the same castle;
 *  - cache: a Map the decoded chunks are kept in between readings;
 *  - limit: the most features, past which it throws (SHEET_MAX_FEATURES).
 * Ids are the city's own feature ids, so a scene's building is the city's building.
 */
export function cityFeatures(doc,box,{names={},fields=false,trades=false,battle=false,extras=[],castle=null,cache=new Map(),limit=SHEET_MAX_FEATURES}={}){
 const header=doc.header,out=[],read=chunkReader(doc,cache);
 const add=(id,geometry,properties)=>{
  if(out.length>=limit)throw Object.assign(Error(t('Too much of the city for one sheet: zoom in, or choose a smaller area.')),{tooMuch:true});
  if(names[id]&&!properties.name)properties.name=names[id];
  out.push({type:'Feature',id,geometry,properties});
 };
 // Water first: rivers, lakes and the sea the city stands by.
 const field=docField(doc);
 for(const body of field?.water||[]){
  if(castle&&body.source==='castle')continue;
  let ring=waterRing(body);
  if(!ring||!meets(boxOf(ring),box))continue;
  // A sheet's polygon holds at most 10,000 points; the river through a city of a million
  // has more. Every k-th point of it is still a point every metre or two.
  if(ring.length>9000){const k=Math.ceil(ring.length/9000);ring=ring.filter((p,i)=>i%k===0);}
  add(`water:${body.id}`,{type:'Polygon',coordinates:[closed(ring)]},{kind:'water',water_kind:WATER_KIND[body.kind]||'pond',
   ...(body.name||names[body.id]?{name:body.name||names[body.id],showLabel:true}:{}),...(body.width_m?{width_m:body.width_m}:{})});
 }
 // Salt flats: white crust, a meadow's ground in the crust's own colours.
 for(const flat of field?.salt||[]){
  if(!meets(boxOf(flat.polygon),box))continue;
  add(`water:${flat.id}`,{type:'Polygon',coordinates:[closed(flat.polygon)]},{kind:'meadow',role:'salt-flat',colors:SALT_COLOURS,
   ...(flat.name||names[flat.id]?{name:flat.name||names[flat.id],showLabel:true}:{})});
 }
 if(fields&&field){
  // The workings round a mining town and a salt town's pans, as its map draws them.
  const roads=fieldRoads(header,id=>{const bytes=doc.chunks?.get?.(id);return bytes?decodeChunk(bytes):null;});
  for(const f of worksFeatures(mineWorkings(header,field,header.plan.footprint||[],roads),box)){
   const scene=WORKS_SCENE[f.properties.kind];
   if(scene)add(f.properties.id,f.geometry,{...scene,...(f.properties.name?{name:f.properties.name}:{})});
  }
 }
 if(fields){
  // The sheet has no washes to fade the last fields into the country: they end where the
  // map's are half faded, along the farmland's own edge.
  const land=cityFields(doc,field);
  fieldsShortOf(land).forEach((plot,i)=>{
   if(!meets(plot.box,box))return;
   const kind=plot.kind==='wood'?'woodland':plot.kind==='pasture'?'meadow':'field';
   add(`countryside:field:${i}`,{type:'Polygon',coordinates:[closed(plot.ring)]},{kind,role:plot.kind,...(kind==='field'?{asset:plot.kind==='orchard'||plot.kind==='olive'||plot.kind==='palm'?'orchard':plot.kind==='allotments'?'vegetables':plot.kind==='vineyard'?'vineyard':'grain'}:{})});
  });
 }
 for(const d of castle?[]:header.plan.districts){
  if(d.bbox&&!meets(d.bbox,box))continue;
  const chunk=read(d);
  if(!chunk)continue;
  const [ox,oy]=chunk.origin,e=chunk.enums;
  const ringAt=(t,i)=>{const r=[];for(let v=t.offsets[i];v<t.offsets[i+1];v++)r.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);return r;};
  // Blocks: the market squares and greens, and each block's ward for its houses.
  const b=chunk.blocks,wardOf=new Array(b.count);
  for(let i=0;i<b.count;i++){
   const ward=e['blocks.ward'][b.ward[i]];
   wardOf[i]=ward;
   if(!OPEN_WARD[ward])continue;
   const ring=ringAt(b,i);
   if(ring.length<3||!meets(boxOf(ring),box))continue;
   // A square, a green or a churchyard between the roads carries its own name.
   add(`${d.id}:block:${b.serial[i]}`,{type:'Polygon',coordinates:[closed(ring)]},{...OPEN_WARD[ward],...(d.place&&names[d.id]?{name:names[d.id]}:{})});
  }
  const s=chunk.streets;
  for(let i=0;i<s.count;i++){
   const pts=ringAt(s,i);
   if(pts.length<2||!meets(boxOf(pts),box))continue;
   const cls=e['streets.class'][s.class[i]],role=e['streets.role'][s.role[i]];
   const props={kind:role==='bridge'?'bridge':'road',class:cls==='trail'||cls==='alley'?'lane':cls,width:round(s.width[i]),
    ...(role&&role!=='street'?{role}:{}),...(s.flags[i]&1?{stepped:true}:{})};
   add(`${d.id}:street:${s.serial[i]}`,{type:'LineString',coordinates:line(pts)},props);
  }
  if(battle)for(let i=0;i<chunk.lots.count;i++){
   const lot=ringAt(chunk.lots,i);
   if(lot.length>=3&&meets(boxOf(lot),box))add(`${d.id}:lot:${chunk.lots.serial[i]}`,
    {type:'Polygon',coordinates:[closed(lot)]},{kind:'lot'});
  }
  const lotBlock=chunk.lots.block,u=chunk.buildings,cols=useColumns(chunk);
  // A house used as an inn in the gazetteer should open as that inn.
  const inns=trades?new Set(tradeBuildings(chunk).filter(t=>t.kind==='inn').map(t=>t.index)):null;
  for(let i=0;i<u.count;i++){
   const ring=ringAt(u,i);
   if(ring.length<3||!meets(boxOf(ring),box))continue;
   const raw=e['buildings.kind'][u.kind[i]],use=cols?.roles[cols.use[i]],trade=cols?.jobs?.[cols.trade?.[i]]||null;
   const kind=inns?.has(i)?'inn':trades&&trade==='smith'?'forge':BUILDING_KIND[raw]||'house';
   const lot=u.lot[i],block=lot<lotBlock.length?lotBlock[lot]:0xffffffff,ward=block<wardOf.length?wardOf[block]:null;
   const ranges=[];
   for(let r=u.range_offsets[i];r<u.range_offsets[i+1];r++)ranges.push({cx:round(u.ranges[4*r]+ox),cy:round(u.ranges[4*r+1]+oy),w:round(u.ranges[4*r+2]),d:round(u.ranges[4*r+3])});
   const id=`${d.id}:building:${u.serial[i]}`;
   add(id,{type:'Polygon',coordinates:[closed(ring)]},{kind:battle?'building':kind,ward:ward||'residential',storeys:u.storeys[i],
    ...(cols?{use,trade,people:cols.people?.[i]??null,cellar:!!(cols.flags?.[i]&2),
     anchor:buildingPlace(chunk,i).anchor}:{}),
    ...(kind==='inn'&&names[id+':sign']?{name:names[id+':sign']}:{}),
    angle:round(u.angle[i]),variant:u.serial[i]%6,...(ranges.length?{roof:{form:e['buildings.roof'][u.roof[i]]||'gable',ranges}}:{}),
    ...(raw==='church'||raw==='abbey'?{landmark:true}:{})});
  }
  const p=chunk.props;
  for(let i=0;i<p.count;i++){
   const x=p.coords[2*i]+ox,y=p.coords[2*i+1]+oy,size=Math.max(1,p.size[i]||4)/2,kind=e['props.kind'][p.kind[i]];
   if(x<box[0]||x>box[2]||y<box[1]||y>box[3])continue;
   if(kind!=='tree'&&kind!=='well')continue;
   add(`${d.id}:prop:${p.serial[i]}`,{type:'Polygon',coordinates:[closed([[x-size,y-size],[x+size,y-size],[x+size,y+size],[x-size,y+size]])]},
    kind==='well'?{kind:'well',asset:'well',water_source:'well'}:{kind:'tree'});
  }
 }
 // The plan's own works: wall circuits with their gates, and the bridges.
 for(const wall of castle?[]:wallLines(header)){
  if(!meets(boxOf(wall.points),box))continue;
  add(`wall:${wall.id}`,{type:'LineString',coordinates:line(wall.points)},{kind:'wall',width:wall.width,role:'curtain',...(wall.era?{era:wall.era}:{})});
  wall.gates.forEach((g,k)=>{
   if(g[0]<box[0]||g[0]>box[2]||g[1]<box[1]||g[1]>box[3])return;
   const h=wall.width*1.6;
   add(`wall:${wall.id}:gate:${k}`,{type:'Polygon',coordinates:[closed([[g[0]-h,g[1]-h],[g[0]+h,g[1]-h],[g[0]+h,g[1]+h],[g[0]-h,g[1]+h]])]},{kind:'gatehouse',asset:'gatehouse',...(wall.era?{era:wall.era}:{})});
  });
 }
 for(const bridge of header.plan?.bridges||[]){
  if(!Array.isArray(bridge.a)||!Array.isArray(bridge.b)||!meets(boxOf([bridge.a,bridge.b]),box))continue;
  add(`bridge:${bridge.id}`,{type:'LineString',coordinates:line([bridge.a,bridge.b])},{kind:'bridge',width:Number(bridge.width)||6});
 }
 for(const f of [...(castle||[]),...extras]){
  const pts=f.geometry.type==='Polygon'?f.geometry.coordinates[0]:f.geometry.coordinates;
  if(meets(boxOf(pts),box))add(f.id,f.geometry,{...f.properties});
 }
 return out;
}

/* The city's recipe as the settlement maker's validator takes it. */
function sheetRecipe(header,palette,perspective){
 const recipe=structuredClone(header.recipe);
 recipe.settlement={...recipe.settlement,population:Math.max(1,Math.min(RECIPE_POPULATION,Math.round(Number(recipe.settlement?.population)||1)))};
 // A named city style's world context carries design inputs, not the
 // settlement maker's version: give the sheet the version it validates.
 if(recipe.worldContext&&typeof recipe.worldContext==='object'&&!Array.isArray(recipe.worldContext))
  recipe.worldContext={...recipe.worldContext,version:1,
   design:{forest_fraction:.3,farm_fraction:.5,...(recipe.worldContext.design||{})}};
 // The settlement reader knows only thirteen names. Carry the actual
 // colours too, including the city's season, without changing its recipe.
 const style=styleFor(palette);
 const theme=Object.fromEntries(CATALOG.tokens.map(k=>[k,style[k]]));
 recipe.palette=Object.hasOwn(PALETTES,style.id)?style.id:'adventure';
 if(villagePlan(recipe))recipe.village={...recipe.village,theme};
 else recipe.svg={...recipe.svg,palette:Object.values(theme),theme};
 if(!perspective)recipe.assetSet='schematic';
 return recipe;
}

/** The illustrated sheet of `box` as a settlement scene renderScene draws. */
export function illustratedScene(doc,box,{palette=doc.header.style?.palette||'adventure',perspective=true,...options}={}){
 const square=squareBox(box);
 const features=cityFeatures(doc,square,{fields:true,...options});
 return {format:'cartovox-settlement-scene',version:1,name:doc.header.name,seed:doc.header.seed>>>0,
  recipe:sheetRecipe(doc.header,palette,perspective),features,
  bounds:{x:round(square[0]),y:round(square[1]),width:round(square[2]-square[0]),height:round(square[3]-square[1])}};
}

/** A scene as the illustrated sheet's SVG, `pxPerMetre` pixels a metre wide, with
    `overlay` (sheetOverlay's furniture and names, in the scene's metres) drawn on top. */
export function sceneSvg(scene,{palette,pxPerMetre=null,limits=null,overlay=''}={}){
 const draw=palette?{...scene,recipe:sheetRecipe(scene,palette,scene.recipe.assetSet!=='schematic')}:scene;
 let svg=renderScene(draw,limits?{limits}:{});
 if(pxPerMetre)svg=svg.replace(/^<svg([^>]*?) width="[^"]*" height="[^"]*"/,(m,head)=>`<svg${head} width="${Math.round(scene.bounds.width*pxPerMetre)}" height="${Math.round(scene.bounds.height*pxPerMetre)}"`);
 if(overlay)svg=svg.replace(/<\/svg>\s*$/,`${overlay}</svg>`);
 return svg;
}

/** The illustrated sheet of `box` as an SVG string, `pxPerMetre` pixels a metre wide. */
export function illustratedSvg(doc,box,{palette=doc.header.style?.palette||'adventure',pxPerMetre=null,limits=null,overlay='',...options}={}){
 const scene=illustratedScene(doc,box,{palette,...options,...(limits?{limit:limits.features}:{})});
 return {svg:sceneSvg(scene,{pxPerMetre,limits,overlay}),scene};
}

/* ---- the sheet's furniture and names ------------------------------------------ */

/** The pixels a side the illustrated sheet of a square `side` metres across is drawn at:
    two a metre, from 1,024 to 16,384. Its furniture is laid out on a page that size. */
export function sheetPixels(side){return Math.max(1024,Math.min(16384,Math.round(side*2)));}

// Lettering, key and cartouche use exactly the city's type and colours.
export function sheetStyle(palette){
 const style=styleFor(palette);
 return {...style,mass:style.roof};
}

const SHEET_KEY={inn:'buildings',house:'buildings',shanty:'buildings',hall:'buildings',temple:'buildings',road:'streets',wall:'walls',gatehouse:'gates',
 bridge:'bridges',quay:'quays',dock:'quays',jetty:'quays',water:'water',tree:'trees',woodland:'trees',field:'fields',market:'ward:market'};
const SHEET_ROLE_KEY={'village-green':'ward:green',churchyard:'ward:cemetery','town-garden':'ward:garden','salt-flat':'salt',spoil:'mines','ore-yard':'mines','salt-pan':'saltpans'};

/** The map key's entries a scene draws, in the key's order. */
export function sheetLegendKeys(scene){
 const used=new Set();
 for(const f of scene.features){
  const props=f.properties||{};
  if(props.hidden)continue;
  const key=SHEET_ROLE_KEY[props.role]||SHEET_KEY[props.kind];
  if(key)used.add(key);
 }
 // The key's own order, the city maps' (the trees before the fields, the grounds last).
 const order=['arterials','streets','buildings','walls','gates','bridges','quays','water','salt','trees','fields','mines','saltpans','ward:market','ward:green','ward:garden','ward:cemetery'];
 return order.filter(k=>used.has(k));
}

/** The city's names (placeLabels, frame metres) lettered as the illustrated sheet letters
    its own: its serif in its ink on a halo of its paper, water in its blue. */
export function sheetLabels(labels,palette){
 const p=styleFor(palette),halo=mix(p.paper,p.land,.3);
 return labels.map(l=>({...l,fill:l.kind==='water'?mix(p.water,p.ink,.72):l.kind==='district'?mix(p.ink,p.paper,.12):p.ink,halo}));
}

/**
 * The names and furniture over the illustrated sheet of `square` (frame metres), as an
 * SVG group in the scene's metres. `furniture` is laid out on a page `size` pixels a side
 * (furnitureOps with sheetStyle), `labels` are in frame metres.
 */
export async function sheetOverlay({square,size,labels=[],furniture=[]}){
 const side=square[2]-square[0];
 const ops=labels.length?[{layer:LAYERS.labels,kind:'text',items:labels,source:{rings:[]}}]:[];
 const body=await opsToSvg(ops,{box:square,width:size,height:size,pageOps:furniture,fragment:true});
 const k=Math.round(side/size*1e6)/1e6;
 return `<g data-sheet-furniture="true" transform="translate(${round(square[0])} ${round(square[1])}) scale(${k})">${body}</g>`;
}

/**
 * The {format, version, svg, geojson} a Scene Studio scene keeps of a city
 * (world/settlement_source.py): the sheet's SVG for its square, and its features in
 * the city's metres, from which "Step inside a building" finds each building and the
 * streets its door faces. `city` is the scene's reference to the city ({id, viewport}).
 */
export function settlementSource(doc,box,{palette=doc.header.style?.palette||'adventure',city=null,...options}={}){
 const {svg,scene}=illustratedSvg(doc,box,{palette,trades:true,...options});
 const metadata={schema_version:1,generator:{id:'cartovox-native',version:SETTLEMENT_VERSION},coordinate_system:'local_metres_y_down',
  coordinate_units:'metres',culture:doc.header.culture??null,look:styleFor(palette).id,cartovox_generator:{recipe:scene.recipe},bounds:scene.bounds,...(city?{city}:{})};
 return {format:'cartovox-settlement-source',version:1,svg,geojson:{type:'FeatureCollection',features:scene.features,metadata}};
}

/** Step inside sends a click, not a feature id. Test against the same
 * centimetre-rounded outline the scene receives. The middle of a bent
 * building's bounding box can be in the street or right on a wall. */
export function buildingScenePoint(ring,centre){
 const outline=line(ring);
 if(pointInRing(centre,outline)&&outline.every((p,i)=>distToSegment(centre,p,outline[(i+1)%outline.length])>.01))return centre;

 // Cross between vertex heights so no corner or horizontal edge lies on
 // the scan line. Each pair of crossings bounds an interior span.
 const ys=outline.map(p=>p[1]).sort((a,b)=>a-b);
 let gap=0,y;
 for(let i=1;i<ys.length;i++)if(ys[i]-ys[i-1]>gap){
  gap=ys[i]-ys[i-1];y=(ys[i]+ys[i-1])/2;
 }
 const xs=[];
 for(let i=0,j=outline.length-1;i<outline.length;j=i++){
  const [x0,y0]=outline[j],[x1,y1]=outline[i];
  if((y0>y)!==(y1>y))xs.push(x0+(x1-x0)*(y-y0)/(y1-y0));
 }
 xs.sort((a,b)=>a-b);
 let width=0,point=centre;
 for(let i=1;i<xs.length;i+=2)if(xs[i]-xs[i-1]>width){
  width=xs[i]-xs[i-1];point=[(xs[i]+xs[i-1])/2,y];
 }
 return point;
}

/**
 * Where a city point falls on a scene made from `box` by settlementSource, in per cent of
 * its canvas: the inverse of world/scene_interiors.py `_source_point`. The scene's
 * picture is a square of `sheetM` metres (world/map_scene.py fitted_scale) centred on
 * the canvas, drawn `side / sheetM` of its width.
 */
export function scenePercent(point,box,sheetM){
 const square=squareBox(box),side=square[2]-square[0],wide=1000*side/sheetM,left=500-wide/2;
 return [(left+(point[0]-square[0])/side*wide)/10,(left+(point[1]-square[1])/side*wide)/10];
}

/** The sheet a scene of `metres` across is drawn on (world/map_scene.py fitted_scale, in feet). */
export function sceneSheetMetres(metres){
 const FOOT=.3048,units=metres/FOOT,columns=Math.max(40,Math.ceil(units/1000)),cell=Math.max(1,Math.ceil(units/columns));
 return columns*cell*FOOT;
}

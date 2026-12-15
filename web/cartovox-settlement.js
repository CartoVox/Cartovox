/* SPDX-License-Identifier: MIT
 * CartoVox native settlement planner, written September 2026.
 * Strategy: connected street lattice, reserved civic sites, road-frontage parcels,
 * occupancy rejection, and procedural vector roofs. No external engine or assets.
 */
import {validLayout} from './cartovox-city-layout.js';
import {lockedStreetsFor,avoidsLockedStreets,verifyLockedConnections} from './cartovox-settlement-locked-streets.js';
import {ASSETS, ART_STYLES, CASTLE_ASSETS, artworkDefinitions, artworkUse, fieldArtwork, mix} from './cartovox-settlement-art.js';
import {landPlan, agricultureReport, polygonArea, woodlandDefinitions} from './cartovox-settlement-land.js';
import {validateWaterSystem,waterGeometry,waterReport,barProperties} from './cartovox-settlement-water.js';
import {chooseSettlementShape,settlementBoundary} from './cartovox-settlement-shape.js';
import {ARCHETYPES} from './cartovox-settlement-plan.js';
import {planTown,townReport} from './cartovox-settlement-town.js';
import {buildingArtwork} from './cartovox-settlement-roofs.js';
import {illustrationDefinitions,wallArtwork,precinctArtwork} from './cartovox-settlement-illustration.js';
import {WARDS} from './cartovox-settlement-blocks.js';
import {convexHull as hullOf,simplify as simplifyRing} from './cartovox-settlement-geom.js';
import {builtOutline,surveyedWall,townWallClearance,wallCircuit,floodplainRings} from './cartovox-settlement-outline.js';
import {bankAxis,riverTownLayout,planSite,firstRadius,harbourWorks} from './cartovox-settlement-site.js';
import {partitionPathByPolygons,pathLength,selectBridgeCrossings,trimLooseLane} from './cartovox-settlement-paths.js';
import {foodPlan,foodReport,GRANARY_T} from './cartovox-settlement-food.js';
import {layWaterNetwork,waterNetworkReport} from './cartovox-settlement-conduits.js';
import {layOverflow} from './cartovox-settlement-overflow.js';
import {coastShore} from './cartovox-settlement-banks.js';
import {siteTerrain,gradedWay,MAX_ROAD_GRADE,STEEP_GROUND} from './cartovox-settlement-terrain.js';
import {terracePlots,terraceReport} from './cartovox-settlement-terraces.js';
import {ROAD_KINDS,RAIL_KINDS,isRail,roadWidth,clippedLines,railSvg,blankRoadAngles} from './cartovox-settlement-transport.js';
import {CASTLE_STYLES,CASTLE_MOATS,plannerKind,villagePlan,castleRequest,resolveCastle,planCastle,offsetConvex,entersRing} from './cartovox-settlement-castle.js';
import {isCityStyle} from './cartovox-city-styles.js';
import * as Det from './cartovox-settlement-math.js';
import {note} from './cartovox-settlement-notes.js';
// A figure as the reader's language writes it (web/formatting.js): an
// English interface keeps the device's own, as toLocaleString() wrote it.
const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
  ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
/* A figure in the reader's groups and decimal mark (web/formatting.js); in English, and
   in a worker without the formatter, as toLocaleString('en') wrote it. */
const shownNumber=n=>globalThis.AtlasFormatting?.localeString?.(n,{},'en')??n.toLocaleString('en');
export {waterReport} from './cartovox-settlement-water.js';
export const VERSION='4.2.0';
export const PALETTES={
 // Aligned with the app's own art directions in world/cartography.py, so a settlement
 // drawn beside an Illustrated adventure world map belongs to the same atlas.
 // Order is paper, land, water, road, roof, ink.
 adventure:['#f2e8d0','#a9c084','#36bec5','#e0c68d','#b0603c','#49372b'],
 engraved:['#e8d9b6','#c3bf9c','#7e97a4','#d6c49b','#a2765a','#4b3927'],
 tabletop:['#f6f1e4','#bfd3ae','#8fbfd6','#e6dcc4','#c07a55','#3f3a33'],
 default:['#eee5ce','#c4cfab','#89b5bd','#d1b88c','#83654c','#544b3b'],
 classic:['#f2e6bd','#b6c28a','#83bbc7','#ead3a3','#a45138','#514539'],
 parchment:['#eee2bc','#c9c39c','#a2b5b0','#e0c995','#8f6d43','#63563f'],
 blueprint:['#142f54','#203f63','#31739a','#254f7e','#79bdd8','#c2e8ef'],
 bw:['#ffffff','#eeeeee','#dddddd','#ffffff','#aaaaaa','#222222'],
 ink:['#faf6e8','#e2e0cd','#c0d0ce','#eee7d8','#c9b99a','#282f31'],
 night:['#18202f','#293b40','#315968','#3b414a','#977c65','#c5bca3'],
 ancient:['#dfd1ad','#b4b392','#9daaa3','#c5b08b','#9e7259','#685442'],
 colour:['#f2e8d7','#b3cca3','#73b4ca','#e7c48d','#bc775d','#526157'],
 simple:['#f2f0e9','#d5dfc6','#99bfd1','#dfd8c3','#b9957b','#646454']
};
const BIOMES={temperate:['#baca9d','#866343'],desert:['#dbbf82','#be8254'],tundra:['#dbe4dc','#779092'],tropical:['#8dba88','#ad8053'],coastal:['#c5d7b5','#ad7659'],steppe:['#c4bf87','#936d4c'],industrial:['#abbab3','#536c76'],steampunk:['#b7b695','#9a6b36'],modern:['#b5c8b7','#758b9d']};
// Quarters an author may assign to a drawn district. Open ground is included so a
// square or a green can be carved out of built-up blocks.
export const QUARTERS=['market','green','craft','townhouse','gentry','manor','temple','docks','slum','toft','residential'];
export const CATALOG={version:1,format:'cartovox-settlement-skin',palettes:Object.keys(PALETTES),assets:ASSETS,slots:['railway','aquifer','woodland','meadow','road','water','spring','well','cistern','trough','fountain','cart','barrels','crates','bench','haystack','rock','garden','shrub','woodpile','fence','pen','beehives','midden','signpost','shrine','stocks','grindstone','boat','jetty','house','temple','citadel','hall','market','shanty','windmill','watermill','granary','forge','chapel','gatehouse','keep','barracks','stable','kitchen','motte','moat','tree','field','wall','tower','gate','bridge','dock','quay','plaza','yard','channel','conduit','terrace-wall','terrace','bar','breakwater'],tokens:['paper','land','water','road','roof','ink'],artwork:ART_STYLES};
const number=(value,min,max,label,axis='')=>{if(!Number.isFinite(value)||value<min||value>max)throw Error(t('{label} must be between {min} and {max}.',{label:t(label)+axis,min,max}));return value;};
const dict=(value,label)=>{if(!value||typeof value!=='object'||Array.isArray(value))throw Error(t('{label} must be an object.',{label:t(label)}));return value;};
const bounded=(value,limit,label)=>{if(new TextEncoder().encode(JSON.stringify(value)).length>limit)throw Error(t('{label} is too large.',{label:t(label)}));};
const copy=value=>structuredClone(value);
const round=n=>Math.round(n*1000)/1000;
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]));
const colour=value=>{if(typeof value!=='string'||!/^#[\da-f]{3}(?:[\da-f]{3})?$/i.test(value))throw Error(t('Use hex colours in artwork themes.'));return value;};
function random(seed){let a=(seed^0x6d2b79f5)>>>0;return()=>{a=(Math.imul(a,1664525)+1013904223)>>>0;return a/4294967296;};}
function ring(cx,cy,w,h,angle=0){const c=Det.cos(angle),s=Det.sin(angle);return [[-w/2,-h/2],[w/2,-h/2],[w/2,h/2],[-w/2,h/2]].map(([x,y])=>[round(cx+x*c-y*s),round(cy+x*s+y*c)]);}
function circle(cx,cy,r,count=32){return Array.from({length:count},(_,i)=>[round(cx+Det.cos(i/count*Math.PI*2)*r),round(cy+Det.sin(i/count*Math.PI*2)*r)]);}
function inside(p,polygon){let result=false;for(let i=0,j=polygon.length-1;i<polygon.length;j=i++){const a=polygon[i],b=polygon[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])result=!result;}return result;}
function distance(p,a,b){const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);}
function segmentsMeet(a,b,c,d){const cross=(p,q,r)=>(q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]);return cross(a,b,c)*cross(a,b,d)<=0&&cross(c,d,a)*cross(c,d,b)<=0&&Math.max(Math.min(a[0],b[0]),Math.min(c[0],d[0]))<=Math.min(Math.max(a[0],b[0]),Math.max(c[0],d[0]))&&Math.max(Math.min(a[1],b[1]),Math.min(c[1],d[1]))<=Math.min(Math.max(a[1],b[1]),Math.max(c[1],d[1]));}
function overlaps(a,b){if(a.some(p=>inside(p,b))||b.some(p=>inside(p,a)))return true;return a.some((p,i)=>b.some((q,j)=>segmentsMeet(p,a[(i+1)%a.length],q,b[(j+1)%b.length])));}
// Every tree, prop and farm building is tested against every street segment and the
// wall. A segment whose box, grown by the test's reach and a unit more, misses the
// shape's box can neither hold a vertex inside it, come within reach of one, nor cross
// one of its edges, so only the near segments are tested, and every answer is the one
// the full test gives. Slot i holds segment i (points i-1 to i, or i to i+1 round a
// ring); slot 0 the whole line, unbounded when a coordinate is not a number.
const SEGMENT_BOXES=new WeakMap();
function segmentBoxes(points,ring=false){
 const cached=SEGMENT_BOXES.get(points);
 if(cached&&cached.n===points.length&&cached.ring===ring)return cached.boxes;
 const n=points.length,boxes=new Float64Array(4*(n+1));
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity,finite=true;
 for(let i=ring?0:1;i<n;i++){const a=points[ring?i:i-1],b=points[ring?(i+1)%n:i],o=4*(ring?i+1:i);
  boxes[o]=Math.min(a[0],b[0]);boxes[o+1]=Math.min(a[1],b[1]);boxes[o+2]=Math.max(a[0],b[0]);boxes[o+3]=Math.max(a[1],b[1]);
  if(!(Number.isFinite(boxes[o])&&Number.isFinite(boxes[o+1])&&Number.isFinite(boxes[o+2])&&Number.isFinite(boxes[o+3])))finite=false;
  else{x0=Math.min(x0,boxes[o]);y0=Math.min(y0,boxes[o+1]);x1=Math.max(x1,boxes[o+2]);y1=Math.max(y1,boxes[o+3]);}}
 if(finite){boxes[0]=x0;boxes[1]=y0;boxes[2]=x1;boxes[3]=y1;}else{boxes[0]=boxes[1]=-Infinity;boxes[2]=boxes[3]=Infinity;}
 SEGMENT_BOXES.set(points,{n,ring,boxes});
 return boxes;
}
const boxNear=(boxes,i,box,pad)=>!(boxes[4*i]-pad>box[2]||boxes[4*i+2]+pad<box[0]||boxes[4*i+1]-pad>box[3]||boxes[4*i+3]+pad<box[1]);
function shapeBox(poly){let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;for(const p of poly){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}return [x0,y0,x1,y1];}
// Traced banks carry hundreds of points, and every plot, field, tree and prop asks
// whether it is dry. A coarse grid over each water body answers most of those exactly:
// a cell no bank edge touches is wholly water or wholly land, so a shape lying only in
// such cells needs no edge-by-edge test. Anything touching a bank cell is tested in
// full, so every answer is the one `overlaps` and `inside` would give.
// Each generation keeps its own grids (see `generate`), so nothing outlives the plan
// that made it.
const BANK=1,WET=2,DRY=3;
class WaterGrid{
 constructor(poly){
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(let i=0;i<poly.length;i++){const x=poly[i][0],y=poly[i][1];if(x<x0)x0=x;if(y<y0)y0=y;if(x>x1)x1=x;if(y>y1)y1=y;}
  const size=Math.max(8,Math.max(x1-x0,y1-y0)/256);
  this.x0=x0;this.y0=y0;this.x1=x1;this.y1=y1;this.size=size;this.pad=size*1e-6;
  this.W=Math.floor((x1-x0)/size)+1;this.H=Math.floor((y1-y0)/size)+1;this.cells=new Uint8Array(this.W*this.H);
  for(let i=0;i<poly.length;i++){const a=poly[i],b=poly[(i+1)%poly.length];
   for(let cx=this.col(Math.min(a[0],b[0])-this.pad);cx<=this.col(Math.max(a[0],b[0])+this.pad);cx++)for(let cy=this.row(Math.min(a[1],b[1])-this.pad);cy<=this.row(Math.max(a[1],b[1])+this.pad);cy++)this.cells[cy*this.W+cx]=BANK;}
  for(let cy=0;cy<this.H;cy++)for(let cx=0;cx<this.W;cx++){const k=cy*this.W+cx;if(!this.cells[k])this.cells[k]=inside([x0+(cx+.5)*size,y0+(cy+.5)*size],poly)?WET:DRY;}
 }
 col(x){return Math.max(0,Math.min(this.W-1,Math.floor((x-this.x0)/this.size)));}
 row(y){return Math.max(0,Math.min(this.H-1,Math.floor((y-this.y0)/this.size)));}
 /* WET or DRY when every cell under the box agrees and none is a bank cell, else null. */
 verdict(bx0,by0,bx1,by1){
  if(bx1<this.x0||by1<this.y0||bx0>this.x1||by0>this.y1)return DRY;
  // Part of the box beyond the grid is beyond the water's extent, so dry.
  let seen=bx0<this.x0||by0<this.y0||bx1>this.x1||by1>this.y1?DRY:0;
  for(let cx=this.col(bx0-this.pad);cx<=this.col(bx1+this.pad);cx++)for(let cy=this.row(by0-this.pad);cy<=this.row(by1+this.pad);cy++){const c=this.cells[cy*this.W+cx];if(c===BANK)return null;if(seen&&c!==seen)return null;seen=c;}
  return seen||null;
 }
}
function overlapsWater(a,w,grid){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(let i=0;i<a.length;i++){const x=a[i][0],y=a[i][1];if(x<x0)x0=x;if(y<y0)y0=y;if(x>x1)x1=x;if(y>y1)y1=y;}
 const verdict=grid.verdict(x0,y0,x1,y1);
 return verdict===DRY?false:verdict===WET?true:overlaps(a,w);
}
function inWater(p,w,grid){const verdict=grid.verdict(p[0],p[1],p[0],p[1]);return verdict===DRY?false:verdict===WET?true:inside(p,w);}
function pointInHull(p,hull){for(let i=0;i<hull.length;i++){const a=hull[i],b=hull[(i+1)%hull.length];if((b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])<0)return false;}return true;}
function coordinates(points,min,label){if(!Array.isArray(points)||points.length<min||points.length>10000)throw Error(t('{label} needs {min}–10,000 points.',{label:t(label),min}));return points.map(p=>{const x=Array.isArray(p)?p[0]:p.x,y=Array.isArray(p)?p[1]:p.y;return [number(x,-1e6,1e6,label,' x'),number(y,-1e6,1e6,label,' y')];});}
export function validateRecipe(input){
 const r=copy(dict(input,'Recipe'));bounded(r,8*1024*1024,'Recipe');if(r.version!==1)throw Error(t('Use recipe version 1.'));
 for(const key of Object.keys(r))if(!['version','engine','layout','shape','planner','townPlan','agriculture','waterSystem','worldContext','seed','settlement','skin','palette','villageTheme','assetSet','svg','geojson','village','castle','cityStyle'].includes(key))throw Error(t('Unknown recipe option: {key}',{key}));
 validateWaterSystem(r.waterSystem);
 if(r.worldContext){const context=dict(r.worldContext,'World context');bounded(context,256*1024,'World context');if(context.version!==1)throw Error(t('Use world context version 1.'));const design=dict(context.design,'World design inputs');for(const key of ['forest_fraction','farm_fraction'])number(design[key],0,1,key);number(design.orientation_rad??0,-100,100,'World orientation');if(design.season_temperature_c!==null&&design.season_temperature_c!==undefined)number(design.season_temperature_c,-200,200,'Season temperature');if(design.illustrate_river!==undefined&&typeof design.illustrate_river!=='boolean')throw Error(t('River illustration must be a checkbox.'));}
 if(r.agriculture){dict(r.agriculture,'Agriculture');for(const key of Object.keys(r.agriculture))if(!['hectaresPerPerson','localShare','countrysideDepth'].includes(key))throw Error(t('Unknown agriculture option: {key}',{key}));number(r.agriculture.hectaresPerPerson??.6,.1,5,'Hectares per person');number(r.agriculture.localShare??1,0,1,'Local food share');number(r.agriculture.countrysideDepth??1,0,4,'Countryside depth');}
 const b=dict(r.settlement,'Settlement');
 for(const key of Object.keys(b))if(!['name','population','targetAreaKm2','biome','port','citadel','castle','walls','plaza','temple','shanty','capital','trade','urbanDensity','coreCapacity','roadBearings','roadCount','wallMoat','wallTrace','citadelMoat','districtPattern','wealthField','shantyClusters','buildingForms','flatRoofs','faith','oceanBearing','harbourSize','coastlineGeometry','rivers','waterContext','layoutOptions','culture','elevation','temperature','goods'].includes(key))throw Error(t('Unknown settlement option: {key}',{key}));
 if(b.targetAreaKm2==null||b.targetAreaKm2==='')delete b.targetAreaKm2;
 else if(!Number.isFinite(b.targetAreaKm2)||b.targetAreaKm2<=0)throw Error(t('Enter an area greater than zero.'));
 if(b.goods!==undefined&&(!Array.isArray(b.goods)||b.goods.length>64||b.goods.some(g=>typeof g!=='string'||!/^[a-z0-9_]{1,40}$/.test(g))))throw Error(t('A settlement\'s goods are a list of good ids.'));if(typeof b.name!=='string'||!b.name.trim()||b.name.length>80)throw Error(t('Choose a settlement name of 1–80 characters.'));
 number(b.population,1,200000,'Population');if(!Number.isInteger(b.population))throw Error(t('Population must be a whole number.'));number(r.seed,0,2147483647,'Seed');if(!Number.isInteger(r.seed))throw Error(t('Seed must be a whole number.'));
 if(!['auto','village','city','castle'].includes(r.engine))throw Error(t('Choose an automatic, village, city or castle planner.'));
 if(r.cityStyle!==undefined&&!isCityStyle(r.cityStyle))throw Error(t('Choose a supported city style.'));
 if(b.wallMoat!==undefined&&!['none','dry','wet'].includes(b.wallMoat))throw Error(t('Choose no moat, a dry ditch or a wet moat.'));
 if(b.citadelMoat!==undefined&&!['auto','none','dry','wet'].includes(b.citadelMoat))throw Error(t('Choose no moat, a dry ditch or a wet moat.'));
 if(b.layoutOptions!==undefined&&!validLayout(b.layoutOptions))throw Error(t('Choose a supported city layout.'));
 if(b.roadCount!==undefined){number(b.roadCount,1,24,'Roads into the city');if(!Number.isInteger(b.roadCount))throw Error(t('Roads into the city must be a whole number.'));}
 if(b.districtPattern!==undefined&&!['auto','grid','organic'].includes(b.districtPattern))throw Error(t('Choose a supported district pattern.'));
 if(b.wallTrace!==undefined&&!['plain','bastioned'].includes(b.wallTrace))throw Error(t('Choose a plain or a bastioned wall.'));
 if(b.faith!==undefined&&!['auto','few','none'].includes(b.faith))throw Error(t('Choose temples and churches as the city would have them, few or none.'));
 if(r.castle!==undefined){
  dict(r.castle,'Castle');
  for(const key of Object.keys(r.castle))if(!['style','moat','town'].includes(key))throw Error(t('Unknown castle option: {key}',{key}));
  if(r.castle.style!==undefined&&!['auto',...CASTLE_STYLES].includes(r.castle.style))throw Error(t('Choose a motte and bailey, stone keep, concentric or hill castle.'));
  if(r.castle.moat!==undefined&&!['auto',...CASTLE_MOATS].includes(r.castle.moat))throw Error(t('Choose no moat, a dry ditch or a wet moat.'));
  if(r.castle.town!==undefined&&typeof r.castle.town!=='boolean')throw Error(t('town must be a checkbox value.'));
  if(r.engine!=='castle')throw Error(t('Castle options apply to the castle planner only.'));
 }
 if(r.engine==='village'&&b.population>1000)throw Error(t('Use a city planner above 1,000 people.'));
 if(r.planner&&!['blocks','classic'].includes(r.planner))throw Error(t('Choose the blocks or classic street planner.'));
 if(r.townPlan){
  dict(r.townPlan,'Town plan');
  const limits={blockScale:[.3,3,'Street density'],lotScale:[.25,4,'Plot size'],coverage:[.3,1.8,'Building coverage'],irregularity:[0,3,'Irregularity'],slumShare:[0,.5,'Poor-quarter share'],radius:[40,8000,'Pinned radius']};
  for(const key of Object.keys(r.townPlan)){
   if(key==='districts'){
    if(!Array.isArray(r.townPlan.districts))throw Error(t('Districts must be a list.'));
    if(r.townPlan.districts.length>40)throw Error(t('Use at most 40 drawn districts.'));
    for(const district of r.townPlan.districts){
     dict(district,'District');
     if(!QUARTERS.includes(district.ward))throw Error(t('Choose a supported quarter for a district.'));
     coordinates(district.ring,3,'District outline');
    }
    continue;
   }
   if(!limits[key])throw Error(t('Unknown town-plan option: {key}',{key}));
   const [lo,hi,label]=limits[key];number(r.townPlan[key],lo,hi,label);
  }
 }
 const blockPlanner=(r.planner??'blocks')==='blocks';
 const layouts=blockPlanner?['auto',...ARCHETYPES]:['auto','organic','grid','radial','roadside'];
 if(r.layout&&!layouts.includes(r.layout))throw Error(t('Choose a supported street pattern.'));
 if(r.shape&&!['auto','organic','clustered','rectangular','elongated','waterside','hillside','twin','round'].includes(r.shape))throw Error(t('Choose a supported settlement shape.'));
 const village=villagePlan(r);
 for(const key of ['port','walls','temple','citadel','castle','plaza','shanty','capital','trade'])if(b[key]!==undefined&&typeof b[key]!=='boolean')throw Error(t('{key} must be a checkbox value.',{key}));
 for(const key of ['urbanDensity','coreCapacity'])if(b[key]!==undefined)number(b[key],.01,1e7,key);
 for(const key of ['elevation','temperature'])if(b[key]!==undefined)number(b[key],-1e7,1e7,key);
 if(b.harbourSize&&!['small','large'].includes(b.harbourSize))throw Error(t('Choose small or large harbour size.'));
 if(b.oceanBearing!==undefined)number(b.oceanBearing,-36000,36000,'Ocean direction');
 if(!village&&(b.waterContext||b.rivers))throw Error(t('Measured water context and river inputs are village-only; use filled city water polygons.'));
 if(village&&Object.keys(r.svg||{}).length)throw Error(t('City SVG options do not apply to villages.'));
 if(village&&Object.keys(r.geojson||{}).length)throw Error(t('City GeoJSON options do not apply to villages.'));
 if(!village&&Object.keys(r.village||{}).length)throw Error(t('Village rendering options do not apply to cities.'));
 for(const group of ['svg','geojson','village'])if(r[group])dict(r[group],group);
 for(const g of ['svg','geojson'])if(r[g]?.padding!==undefined)number(r[g].padding,0,10000,'Padding');
 if(r.svg?.padding!==undefined&&r.geojson?.padding!==undefined&&r.svg.padding!==r.geojson.padding)throw Error(t('SVG and GeoJSON padding must match.'));
 if(r.village?.pxPerMetre!==undefined)number(r.village.pxPerMetre,.1,16,'Pixels per metre');
 if(r.palette&&!Object.hasOwn(PALETTES,r.palette))throw Error(t('Unknown city palette.'));
 if(r.villageTheme&&!['temperate','desert','tundra','tropical','coastal'].includes(r.villageTheme))throw Error(t('Unknown village theme.'));
 if(r.skin)validateSkin(r.skin);
 const allowed={svg:['palette','theme','symbols','padding','clipId','skinBiome'],geojson:['padding','generatedAt'],village:['theme','pxPerMetre']};
 for(const [group,keys] of Object.entries(allowed))for(const key of Object.keys(r[group]||{}))if(!keys.includes(key))throw Error(t('Unsupported {option}; the recipe guide lists native options.',{option:`${group}.${key}`}));
 if(r.svg?.clipId&&!/^[a-zA-Z_][\w-]{0,79}$/.test(r.svg.clipId))throw Error(t('Clip identity must be a short XML identifier.'));
 for(const theme of [r.svg?.theme,r.village?.theme])if(theme){dict(theme,'Theme');for(const [key,value] of Object.entries(theme)){if(![...CATALOG.tokens,'ground','background','waterColor','buildingFill','stroke'].includes(key))throw Error(t('Unsupported theme field {field}; use a native colour token.',{field:key}));colour(value);}}
 if(r.svg?.palette){if(Array.isArray(r.svg.palette)&&r.svg.palette.length===6)r.svg.palette.forEach(colour);else throw Error(t('Custom palettes use six hex colours: paper, land, water, road, roof, ink.'));}
 if(r.assetSet&&!['default','settlement','refined','schematic'].includes(r.assetSet))throw Error(t('Choose a native artwork rendering mode.'));
 return r;
}
export function validateSkin(input){
 const skin=dict(input,'Skin');bounded(skin,8*1024*1024,'Skin');
 if(skin.format!=='cartovox-settlement-skin'||skin.version!==1)throw Error(t('Use a CartoVox settlement skin v1 file.'));
 if(skin.style&&!ART_STYLES.includes(skin.style))throw Error(t('Choose a supported procedural artwork style.'));
 if(skin.art_direction&&!['adventure','engraved','tabletop'].includes(skin.art_direction))throw Error(t('Choose a supported map art direction.'));
 for(const [key,value] of Object.entries(skin.colors||{})){if(!CATALOG.tokens.includes(key))throw Error(t('Unknown colour token: {token}',{token:key}));colour(value);}
 for(const [name,glyph] of Object.entries(skin.glyphs||{})){
  if(!CATALOG.slots.includes(name))throw Error(t('Unknown artwork slot: {slot}',{slot:name}));
  if(!Array.isArray(glyph)||glyph.length>100)throw Error(t('Each glyph supports up to 100 polygon primitives.'));
  for(const shape of glyph){coordinates(shape.points,3,'Glyph polygon');colour(shape.fill);if(shape.stroke)colour(shape.stroke);}
 }
 for(const biome of Object.values(skin.biomes||{})){dict(biome,'Custom biome');if(biome.base&&!BIOMES[biome.base])throw Error(t('Unknown base biome.'));for(const value of Object.values(biome.colors||{}))colour(value);}
 return copy(skin);
}
export function paintFor(r){
 const values=r.svg?.palette||PALETTES[r.palette||'adventure'];if(!values)throw Error(t('Unknown palette.'));const colors=Object.fromEntries(CATALOG.tokens.map((key,i)=>[key,values[i]]));
 const custom=r.skin?.biomes?.[r.svg?.skinBiome||r.settlement.biome],biome=custom?.base||r.villageTheme||r.settlement.biome||'temperate';
 // Biome tints the ground, but the roof keeps the direction's colour: a settlement
 // should read as built from one material, not recoloured by the countryside.
 if(!r.palette&&BIOMES[biome])colors.land=BIOMES[biome][0];
 const seasonTemperature=r.worldContext?.design?.season_temperature_c;if(Number.isFinite(seasonTemperature)&&seasonTemperature<0){colors.land=mix(colors.land,colors.paper,.65);colors.roof=mix(colors.roof,colors.paper,.3);}else if(r.worldContext?.season==='autumn'){colors.land=mix(colors.land,colors.road,.3);}
 Object.assign(colors,r.skin?.colors||{},custom?.colors||{});
 const theme=r.village?.theme||r.svg?.theme||{};
 for(const key of CATALOG.tokens)if(theme[key])colors[key]=colour(theme[key]);
 const aliases={ground:'land',background:'paper',waterColor:'water',buildingFill:'roof',stroke:'ink'};
 for(const [key,dest] of Object.entries(aliases))if(theme[key])colors[dest]=colour(theme[key]);
 return colors;
}
/* Where a line running out from the town (a world road's `path`, in the town's metres)
   leaves the square sheet of half-side `h`. A line that starts beyond the sheet (a spur to a
   road passing nearby) leaves it on the way from the centre to its first point. Null when
   the line never leaves the sheet. */
export function pathExit(path,h){
 const pts=path.filter(p=>Array.isArray(p)&&p.length===2&&p.every(Number.isFinite));
 if(!pts.length)return null;
 const inside=p=>Math.abs(p[0])<=h&&Math.abs(p[1])<=h;
 const line=inside(pts[0])?pts:[[0,0],...pts];
 for(let i=1;i<line.length;i++){
  const a=line[i-1],b=line[i];if(!inside(a)||inside(b))continue;
  let t=1;for(const k of [0,1]){const d=b[k]-a[k];if(Math.abs(d)>1e-9)for(const edge of [h,-h]){const u=(edge-a[k])/d;if(u>=0&&u<t&&Math.abs(a[1-k]+(b[1-k]-a[1-k])*u)<=h+1e-9)t=u;}}
  return [a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];
 }
 return null;
}
export function generate(input,options={}){
 const recipe=validateRecipe(input),b=recipe.settlement,rng=random(recipe.seed),village=villagePlan(recipe);
 // A castle standing alone is planned from its own walls (cartovox-settlement-castle.js);
 // a castle above a village or town, or a lord's castle in one, is sited once the
 // town's streets are laid, and reserved before its houses, as civic sites are.
 const castleOnly=plannerKind(recipe)==='castle',request=castleRequest(recipe);
 const townWalls=!!b.walls&&!castleOnly;
 const lockedStreets=lockedStreetsFor(options.previousScene,recipe);
 const target=castleOnly?0:Math.max(1,Math.ceil(b.population/(b.urbanDensity|| (village?4:8))));
 if(target>30000)throw Error(t('This population/density combination exceeds 30,000 building lots. Increase occupancy or reduce population.'));
 // The sheet is sized from the settlement, never from the annual land budget.
 // Drawing every hectare a population eats left the town in 0.1% of the map. The
 // full catchment is still computed and reported; it is simply larger than a sheet.
 // Radius is left at the density the current placement sampler can actually fill.
 // Measured coverage is 13-22%; tightening it starves the sampler (24-57% shortfall)
 // until block-and-lot subdivision replaces rejection sampling.
 const land=landPlan(recipe);
 const angle=rng()*.65-.325+(recipe.worldContext?.design?.orientation_rad||0),c=Det.cos(angle),s=Det.sin(angle),rotate=(x,y)=>[round(x*c-y*s),round(x*s+y*c)];
 // The block planner builds the street graph first and lets the outline emerge from
 // the blocks. The classic planner picks a silhouette first and scatters buildings in
 // it; it is retained only so a recipe can ask for the old behaviour explicitly.
 const usesBlocks=(recipe.planner??'blocks')==='blocks';
 // The classic shape vocabulary describes a silhouette. Under the block planner there
 // is no silhouette to choose, so each name maps to the plan whose blocks produce that
 // character. Keeping the mapping means an existing recipe still means something
 // rather than validating and then being silently ignored.
 let SHAPE_ARCHETYPE={round:'radial',rectangular:'grid',elongated:'linear',twin:'twin',clustered:'organic',organic:'organic',waterside:'harbour',hillside:'hilltop'};
 const requestedShape=recipe.shape&&recipe.shape!=='auto'?recipe.shape:null;
 // Street pattern is the plan. Shape is only a bias, used when no plan was asked for;
 // otherwise two adjacent controls would silently contradict each other.
 const requestedPlan=recipe.layout&&recipe.layout!=='auto'?recipe.layout:null;
 const waterPlan=validateWaterSystem(recipe.waterSystem),survey=b.waterContext;
 // A coast asked for by bearing alone is the same coast a water system describes.
 const surfaceKind=waterPlan.surface!=='none'?waterPlan.surface:(b.oceanBearing!==undefined&&!b.coastlineGeometry?.length&&!survey?'coast':'none');
 if(requestedShape==='waterside'&&surfaceKind!=='coast'&&!b.port)SHAPE_ARCHETYPE.waterside='linear';
 const askedArchetype=requestedPlan||(requestedShape?SHAPE_ARCHETYPE[requestedShape]:null);
 // The site's water comes first (cartovox-settlement-site.js). The river, lake or sea is
 // placed beside the town, its banks become quays, and the plan is fitted to the dry
 // ground and crosses the water only at the bridges it builds.
 const relief=Number(recipe.worldContext?.evidence?.regional_relief_m);
 const r0=firstRadius(recipe),sheetGuess=r0*1.8*(1.25+Math.max(1,recipe.agriculture?.countrysideDepth??1))+80;
 const siteBearing=surfaceKind==='coast'&&waterPlan.surface!=='coast'?b.oceanBearing:waterPlan.bearingDeg;
 const site=usesBlocks&&surfaceKind!=='none'?planSite(recipe,{...waterPlan,surface:surfaceKind,bearingDeg:siteBearing},{seed:recipe.seed,relief,sheetHalf:sheetGuess}):null;
 const castleOpts=request?resolveCastle(request,{population:b.population,relief:Number.isFinite(relief)?relief:0,water:surfaceKind!=='none',seed:recipe.seed}):null;
 const castleName=/castle|fort|keep|citadel|tower|hold|burg/i.test(b.name)?b.name:`${b.name} Castle`;
 // A castle alone stands in the middle of its sheet, its gate toward the first road in
 // (down the slope, for a castle on a spur), clear of the river, lake or sea.
 let castleHere=null,castleWater=null;
 if(castleOnly){
  const first=(b.roadBearings||[]).map(r=>typeof r==='number'?{bearing_deg:r}:r).find(r=>r&&r.kind!=='sea'&&!isRail(r)&&Number.isFinite(r.bearing_deg));
  const uphill=Number(recipe.worldContext?.evidence?.uphill_angle_rad);
  const facing=castleOpts.style==='spur'&&Number.isFinite(uphill)&&relief>0?uphill+Math.PI:first?(first.bearing_deg-90)*Math.PI/180:angle;
  castleHere=planCastle({...castleOpts,seed:recipe.seed,at:[0,0],facing,name:castleName});
  if(site){
   const wetAt=(water,c)=>water.bodies.some(body=>overlaps(c.footprint,body.corridor||body.ring));
   for(const k of [2.2,2.8,3.6,4.6,6]){const water=site.at(castleHere.radius*k,'hilltop');if(!water)continue;castleWater=water;if(!wetAt(water,castleHere))break;}
   // Water the world fixes in place: the castle moves off it instead.
   for(let n=1;castleWater&&wetAt(castleWater,castleHere)&&n<160;n++){const a=n*2.39996,r=Math.sqrt(n)*12;castleHere=planCastle({...castleOpts,seed:recipe.seed,at:[Det.cos(a)*r,Det.sin(a)*r],facing,name:castleName});}
  }
 }
 // Water an author drew is an obstacle the plan keeps off, too.
 const authoredWater=[];
 for(const polygon of b.coastlineGeometry||[])authoredWater.push({points:coordinates(polygon,3,'Water polygon'),props:{water_kind:'authored',name:'Authored water body',source_basis:'authored'}});
 for(const river of b.rivers||[]){
  const line=coordinates(river.centreline,2,'River'),width=number(river.widthM,.1,10000,'River width');
  for(let i=1;i<line.length;i++){
   const a=line[i-1],z=line[i],steps=river.meander===false?1:8;let prior=a;
   for(let j=1;j<=steps;j++){const t=j/steps,dx=z[0]-a[0],dy=z[1]-a[1],d=Det.hypot(dx,dy)||1,offset=Det.sin(t*Math.PI*2)*width*.7,next=[a[0]+dx*t-dy/d*offset,a[1]+dy*t+dx/d*offset];const heading=Det.atan2(next[1]-prior[1],next[0]-prior[0]);authoredWater.push({points:ring((prior[0]+next[0])/2,(prior[1]+next[1])/2,Det.hypot(next[0]-prior[0],next[1]-prior[1])+width,width,heading),props:{water_kind:'river',name:river.name||'Authored river',source_basis:'authored',width_m:width}});prior=next;}
  }
 }
 // A town on a river lays its main street along the valley, as river towns are: the
 // street runs with the water, and the lanes down to the quays run across it.
 // A town on a shore faces its water: the plan's +y side (a harbour plan's quay row) turned
 // toward the lake or the sea.
 const planAxis=site?.kind==='river'?(waterPlan.bearingDeg*Math.PI/180-Math.PI/2)+(site.facing||0)+(random(recipe.seed^0x4a11)()-.5)*.3
  :site?(siteBearing*Math.PI/180+Math.PI)+(random(recipe.seed^0x4a11)()-.5)*.3:angle;
 // ...and grows along its waterfront rather than out into the fields: the plan is drawn out
 // along the bank and in across it. A street village, a harbour row and a hill town have
 // their own shapes.
 const stretch=site?archetype=>['linear','harbour','hilltop'].includes(archetype)?null:site.kind==='river'?(site.straddle?[1.15,.87]:[1.3,.78]):[1.25,.8]:null;
 const railRecords=(b.roadBearings||[]).filter(isRail);
 const railStrips=(records,size)=>records.flatMap(record=>clippedLines(coordinates(record.path,2,'Railway'),size).flatMap(line=>line.slice(1).map((z,i)=>{
  const a=line[i];return ring((a[0]+z[0])/2,(a[1]+z[1])/2,Det.hypot(z[0]-a[0],z[1]-a[1])+2,12,Det.atan2(z[1]-a[1],z[0]-a[0]));
 })));
 const bankPlan=riverTownLayout(site,askedArchetype);
 const town=usesBlocks&&!castleOnly?planTown(recipe,{lockedStreets,axis:bankAxis(planAxis,site,bankPlan),site:site?site.at:null,stretch,obstacles:authoredWater.map(w=>w.points),archetype:bankPlan}):null;
 const siteWater=town?.site||castleWater;
 // The town calibrates its own radius to carry its population, so that radius is the
 // authoritative one. Sizing water, fields and woodland off a separate formula put the
 // whole settlement inside a lake at some populations.
 const radius=town?Math.max(60,town.builtRadius):castleHere?Math.max(60,...castleHere.footprint.map(p=>Det.hypot(p[0],p[1]))):Math.max(95,Math.sqrt(target)*(village?14:16));
 const padding=recipe.svg?.padding??recipe.geojson?.padding??20;
 const countrysideDepth=recipe.agriculture?.countrysideDepth??1;
 const urbanHalf=radius*1.35+padding,half=Math.max(urbanHalf,radius*(1.25+Math.max(0,countrysideDepth))+padding);
 const objects=[],warnings=[],waters=[],riverWaters=[],roads=[],bridgeDecks=[];let serial=0;
 const usedIds=new Set(lockedStreets.map(f=>f.id));
 const add=(kind,geometry,props={})=>{
  const base=`cartovox:${recipe.seed}:${++serial}`;let id=base;
  // Authored IDs may also occupy our fallback names. Check each candidate against
  // both the reserved locks and every feature already emitted by this generation.
  for(let suffix=1;usedIds.has(id);suffix++)id=base+'~new'+(suffix===1?'':suffix);
  usedIds.add(id);const feature={type:'Feature',id,properties:{...props,kind},geometry};objects.push(feature);return feature;
 };
 const area=(kind,points,props={})=>add(kind,{type:'Polygon',coordinates:[[...points,points[0]]]},props);
 const path=(kind,points,props={})=>add(kind,{type:'LineString',coordinates:points},props);
 const waterArea=(points,props={})=>{waters.push(points);if(props.water_kind==='river')riverWaters.push(points);area('water',points,{water_kind:'water',...props});};
 for(const note of town?.notes||[])warnings.push(note);
 if(recipe.worldContext?.evidence?.land===false)warnings.push(note('The saved world cell is water. This local land plan is illustrative; check whether the settlement predates terrain changes.'));
 if(survey){
  if(survey.version!==1||!['measured','unknown-units'].includes(survey.status))throw Error(t('Use water-context version 1 with a measured or unknown-units status.'));
  if(survey.status==='measured'){
   if(survey.coordinateSpace!=='local-metres')throw Error(t('Village surveys must use local metres.'));
   number(survey.geometryErrorM,0,100,'Survey error');number(survey.surveyRadiusM,1,1e6,'Survey radius');
   if(survey.surveyRadiusM<half)throw Error(t('The water survey must cover at least {metres} metres.',{metres:Math.ceil(half)}));
   if(!Array.isArray(survey.bodies))throw Error(t('Measured water needs a bodies array.'));
   for(const body of survey.bodies){if(!['ocean','lake'].includes(body.kind))throw Error(t('Unknown surveyed water kind.'));number(body.distanceM,0,1e6,'Water distance');number(body.bearingDeg,-36000,36000,'Water bearing');if(body.polygonIndices?.some(i=>!Number.isInteger(i)||!b.coastlineGeometry?.[i]))throw Error(t('A water body references a missing polygon.'));}
  }else warnings.push(note('Water input has unknown units; it is not a measured survey.'));
 }
 if(site)for(const body of siteWater?.bodies||[])waterArea(body.ring,{water_kind:body.kind,name:body.name,source_basis:waterPlan.basis,...body.properties});
 for(const water of authoredWater)waterArea(water.points,water.props);
 if(survey?.status==='measured')for(const body of survey.bodies){
  if(body.distanceM>half||body.polygonIndices?.length)continue;
  if(body.kind==='ocean'&&body.coastApproximation==='simple-local-coast'){
   const angle=(body.bearingDeg-90)*Math.PI/180,co=Det.cos(angle),si=Det.sin(angle),f=(x,y)=>[x*co-y*si,x*si+y*co];waterArea([f(body.distanceM,-half*2),f(half*3,-half*2),f(half*3,half*2),f(body.distanceM,half*2)],{water_kind:body.kind==='ocean'?'coast':'lake',name:body.kind==='ocean'?'Surveyed coast':'Surveyed lake',source_basis:'survey'});warnings.push(note('This shore uses the explicitly requested local straight-coast approximation.'));
  }else throw Error(t('Nearby measured water needs polygon associations or an explicit ocean-coast approximation.'));
 }
 if(!site&&!waters.length&&!survey&&b.oceanBearing!==undefined){
  // A traced shoreline with bays and headlands, not a straight edge (cartovox-settlement-banks.js).
  waterArea(coastShore({half,radius,shore:radius*.6,bearingDeg:b.oceanBearing,relief,seed:recipe.seed}),{water_kind:'coast',name:'Coast',source_basis:'authored'});
 }
 if(!site&&recipe.worldContext?.design?.illustrate_river&&recipe.worldContext?.evidence?.is_river){const waterWidth=Number(recipe.worldContext.evidence.channel_width_m)||12;number(waterWidth,.1,10000,'River sketch width');const flow=Number(recipe.worldContext.evidence.flow_angle_rad)||Math.PI/2;waterArea(ring(0,radius*.25,half*3,waterWidth,flow),{water_kind:'river',name:'Regional river sketch',source_basis:'world-evidence'});warnings.push(note('River position is an illustrative sketch from regional cells, not surveyed local banks.'));}
 // Ponds and wells come after the plan: a pond lies out in the fields, clear of the
 // town, its river and its quays, and never where the plan has built.
 const siteRings=[...(siteWater?.bodies||[]).map(body=>body.corridor||body.ring),...waters];
 const townBoxes=town?town.blocks.map(x=>{const xs=x.ring.map(q=>q[0]),ys=x.ring.map(q=>q[1]);return {ring:x.ring,x0:Math.min(...xs)-25,y0:Math.min(...ys)-25,x1:Math.max(...xs)+25,y1:Math.max(...ys)+25};}):[];
 const pondFits=poly=>{
  const xs=poly.map(q=>q[0]),ys=poly.map(q=>q[1]),x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
  if(Math.max(Math.abs(x0),Math.abs(x1),Math.abs(y0),Math.abs(y1))>half*.92)return false;
  if(townBoxes.some(q=>q.x0<=x1&&q.x1>=x0&&q.y0<=y1&&q.y1>=y0))return false;
  if(castleHere&&overlaps(poly,offsetConvex(castleHere.footprint,30)))return false;
  // Thirty metres of dry ground between a pond and any river, lake, sea or other pond.
  const grown=poly.map(([x,y])=>{const cx=(x0+x1)/2,cy=(y0+y1)/2,d=Det.hypot(x-cx,y-cy)||1;return [x+(x-cx)/d*30,y+(y-cy)/d*30];});
  return !siteRings.some(w=>overlaps(grown,w));
 };
 const localWater=waterGeometry(recipe.waterSystem,{half,radius,seed:recipe.seed,relief,surface:!site,pondFits:town||castleHere?pondFits:null});
 for(const zone of localWater.zones)area('aquifer',zone.points,zone.properties);
 for(const body of localWater.waters)waterArea(body.points,body.properties);
 if(site&&siteWater){localWater.basin=siteWater.basin;for(const bar of siteWater.bars)localWater.bars.push({points:bar.points,properties:bar.lake?{bar_kind:'island',name:'Lake island',source_basis:waterPlan.basis,notes:'High ground in the lake basin standing out of the water.'}
   :barProperties(bar,waterPlan)});}
 // Bars and islands in a braided channel (cartovox-settlement-banks.js), over its water.
 for(const bar of localWater.bars)area('bar',bar.points,bar.properties);
 const grids=new Map(),gridOf=poly=>{let g=grids.get(poly);if(!g){g=new WaterGrid(poly);grids.set(poly,g);}return g;};
 const wet=p=>waters.some(poly=>inWater(p,poly,gridOf(poly)));
 for(const f of lockedStreets){objects.push(f);roads.push({points:f.geometry.coordinates,width:f.properties.width??6,class:f.properties.class||'main',id:f.id});}
 const street=(points,props={})=>{const feature=path('road',points,props),road={points,width:props.width||6,class:props.class||'road',id:feature.id,...(props.role==='approach'||props.approach_spur?{role:'approach'}:props.role==='bridge'||props.role==='quay'?{role:props.role}:{}),...(props.follows_contour&&props.role==='approach'?{ramped:true}:{})};roads.push(road);return feature;};
 for(const record of railRecords){
  if(!RAIL_KINDS.includes(record.kind))throw Error(t('Unknown railway kind.'));
  const {path:alignment,...props}=record;
  for(const line of clippedLines(coordinates(alignment,2,'Railway'),half*.99)){
   const sections=waters.length?partitionPathByPolygons(line,waters).sections:[{wet:false,points:line}];
   for(const section of sections){
    const middle=section.points[Math.floor((section.points.length-1)/2)],next=section.points[Math.floor((section.points.length-1)/2)+1]||middle;
    const river=section.wet&&riverWaters.some(w=>inWater([(middle[0]+next[0])/2,(middle[1]+next[1])/2],w,gridOf(w)));
    if(section.wet&&!river){warnings.push(note('{name} crosses sea or lake on the world alignment; no local crossing is inferred.',{name:record.name||'Railway'}));continue;}
    path('railway',section.points.map(p=>p.map(round)),{...props,class:record.kind,width:3,source_basis:'authored world alignment',street_crossings:'at grade; no station inferred',...(river?{crossing:'river'}:{})});
   }
  }
  if(townWalls&&clippedLines(coordinates(alignment,2,'Railway'),radius).length)warnings.push(note('{name} keeps its world alignment through the fortified town; review wall crossings. No rail gate or station is inferred.',{name:record.name||'Railway'}));
 }
 const layoutRng=random(recipe.seed^0x82b391),layout=castleOnly?'castle':recipe.layout&&recipe.layout!=='auto'?recipe.layout:(town?town.archetype:['organic','organic','organic','grid','radial','roadside'][Math.floor(layoutRng()*6)]);
 const shapeRng=random(recipe.seed^0x398a1),shape=castleOnly?'castle':town?(requestedShape||town.archetype):chooseSettlementShape(recipe,layout,shapeRng);
 // Emergent outline: the hull of the built blocks, eased outward. The old engine chose
 // this polygon up front, which is why every settlement had the same silhouette.
 // The outline is traced from the built blocks, not hulled around them: a convex hull
 // fills in every bay and inlet, so a harbour row and a hilltop ring come out as the
 // same convex lozenge, which is most of what made settlements look alike.
 let townOutlines=[];
 if(town&&town.blocks.length){
  townOutlines=builtOutline(town.blocks.map(x=>x.ring),{cell:Math.max(2,radius/120),close:Math.max(10,radius*.06),open:Math.max(6,radius*.04)});
  if(!townOutlines.length)townOutlines=[simplifyRing(hullOf(town.blocks.flatMap(x=>x.ring)),2.5)];
 }
 const borderLocal=townOutlines.length
  ?townOutlines[0]
  :castleHere?castleHere.footprint:settlementBoundary(radius,shape,shapeRng,{rotation:angle,worldContext:recipe.worldContext,waterSystem:recipe.waterSystem});
 const outline=town||castleHere?borderLocal.map(([x,y])=>[round(x),round(y)]):borderLocal.map(([x,y])=>rotate(x,y));
 // Grown about the outline's own middle, not the sheet's: a town on one bank of a river
 // stands off the centre, and scaling it about the origin slid it toward the water.
 const about=(ring,k)=>{const c=[ring.reduce((n,q)=>n+q[0],0)/ring.length,ring.reduce((n,q)=>n+q[1],0)/ring.length];return ring.map(([x,y])=>[c[0]+(x-c[0])*k,c[1]+(y-c[1])*k]);};
 const buildBoundary=town||castleHere?about(outline,1.055):outline.map(([x,y])=>[x*1.055,y*1.055]);
 // A wall is built to a plan: one closed circuit of straight runs standing off the built
 // edge (cartovox-settlement-outline.js). It encloses the blocks on the banks the town
 // holds; where it meets a river, lake or sea it stops at the water with a tower.
 let wallCircuitRing=null;
 if(town&&townOutlines.length&&townWalls){
  // The wall takes in both banks where the town is built on both (a quarter of its
  // blocks or more across the river); otherwise it encloses the town's own bank and the
  // river is its moat on that side.
  const across=siteWater?.bodies.some(body=>body.kind==='river')?town.blocks.filter(x=>siteWater.side(x.centroid)<0).length:0;
  const bothBanks=!!siteWater&&(siteWater.straddle||across>=town.blocks.length*.25);
  const walled=bothBanks||!siteWater?town.blocks:town.blocks.filter(x=>siteWater.side(x.centroid)>0);
  const hull=hullOf((walled.length?walled:town.blocks).flatMap(x=>x.ring));
  const fill=bothBanks?siteWater.bodies.filter(body=>body.kind==='river').map(body=>body.ring):[];
  const inHull=p=>pointInHull(p,hull);
  // The wall hugs the built-up area with a modest glacis: it closes over streets and
  // yards (a few tens of metres), not over whole fields. Closing over three tenths of the
  // radius (140 m in a capital) bridged the gap between two quarters, and the hull then
  // walled in empty ground half the size of the town.
  wallCircuitRing=wallCircuit((walled.length?walled:town.blocks).map(x=>x.ring),{cell:Math.max(2.5,radius/110),close:Math.max(22,Math.min(48,radius*.09)),standoff:townWallClearance(radius,fill.length>0),
   fill,fillWithin:inHull,clear:siteWater&&!bothBanks&&siteWater.side?p=>siteWater.side(p)<0:null});
 }
 const wallBoundary=wallCircuitRing
  ?wallCircuitRing.map(([x,y])=>[round(x),round(y)])
  :town&&townOutlines.length
   ?(surveyedWall(outline,{standoff:Math.max(18,radius*.09),maxRuns:24,minRuns:10})||about(outline,1.14)).map(([x,y])=>[round(x),round(y)])
   :castleHere?outline:outline.map(([x,y])=>[x*1.14,y*1.14]);
 const block=village?64:Math.max(45,Math.min(130,85*Math.sqrt((b.coreCapacity||10000)/10000))),grid=Math.ceil(radius*1.35/block);
 if(town){
  // Streets come straight from the planar graph. Each edge is already split at every
  // junction, so an approach road meets a lane at a real node rather than crossing it.
  const g=town.graph;
  for(let e=0;e<g.edgeCount;e++){
   const a=g.point(g.ea[e]),z=g.point(g.eb[e]);
   const meta=g.emeta[e]||{};
   if(meta.role==='bridge'||meta.locked_id)continue;
   const cls=meta.kind||(g.eclass[e]>=6?'royal':g.eclass[e]>=5?'main':g.eclass[e]>=4?'town':g.eclass[e]>=2?'local':'trail');
   // On steep ground a lane steeper than 1 in 6 is a flight of steps, and a street the
   // plan laid across the slope says so (cartovox-settlement-terrain.js).
   const identity=Object.fromEntries(['route_id','route_type','name','endpoints'].filter(key=>meta[key]!==undefined).map(key=>[key,meta[key]]));
   street([[round(a[0]),round(a[1])],[round(z[0]),round(z[1])]],{...identity,width:g.ewidth[e],class:cls,role:meta.role||'street',...(meta.follows_contour?{follows_contour:true}:{}),...(meta.stepped?{stepped:true}:{})});
  }
  // A spur is a street end the planner pruned before it cut the blocks, so the blocks'
  // plots and houses were laid over it: across a sweep of towns nearly a thousand lanes
  // ran through houses. The block owns its ground, so a spur is drawn only where it
  // runs outside every block and stops at the block's edge.
  // The few houses whose footprint reaches past their block's edge are ground the block
  // owns too.
  // How many streets end at each point, so a lane's end that meets nothing is known.
  const endKey=p=>`${Math.round(p[0]*1000)},${Math.round(p[1]*1000)}`,spurEnds=new Map();
  const countEnd=p=>spurEnds.set(endKey(p),(spurEnds.get(endKey(p))||0)+1);
  for(let e=0;e<g.edgeCount;e++){countEnd(g.point(g.ea[e]));countEnd(g.point(g.eb[e]));}
  for(const spur of town.spurs){countEnd(spur.a);countEnd(spur.b);}
  const looseEnd=p=>spurEnds.get(endKey(p))===1;
  const blockBoxes=[...town.blocks.map(x=>x.ring),...town.buildings.map(x=>x.ring)].map(ring=>{const xs=ring.map(q=>q[0]),ys=ring.map(q=>q[1]);return {ring,x0:Math.min(...xs),y0:Math.min(...ys),x1:Math.max(...xs),y1:Math.max(...ys)};});
  for(const spur of town.spurs){
   if(spur.props?.locked_id)continue;
   if(spur.props?.role==='bridge')continue;
   const lo=[Math.min(spur.a[0],spur.b[0]),Math.min(spur.a[1],spur.b[1])],hi=[Math.max(spur.a[0],spur.b[0]),Math.max(spur.a[1],spur.b[1])];
   const near=blockBoxes.filter(x=>x.x0<=hi[0]&&x.x1>=lo[0]&&x.y0<=hi[1]&&x.y1>=lo[1]).map(x=>x.ring);
   // A piece cut at a block's edge stops half a metre short of it, so rounding to the
   // millimetre cannot put its end back inside.
   const cutEnd=(piece,end,next)=>{if(Det.hypot(end[0]-spur.a[0],end[1]-spur.a[1])<1e-9||Det.hypot(end[0]-spur.b[0],end[1]-spur.b[1])<1e-9)return end;const d=Det.hypot(next[0]-end[0],next[1]-end[1])||1;return [end[0]+(next[0]-end[0])/d*.5,end[1]+(next[1]-end[1])/d*.5];};
   const parts=near.length?partitionPathByPolygons([spur.a,spur.b],near):null;
   const pieces=parts&&parts.wet.length?parts.dry.filter(piece=>pathLength(piece)>=3).map(piece=>[cutEnd(piece,piece[0],piece.at(-1)),...piece.slice(1,-1),cutEnd(piece,piece.at(-1),piece[0])]):[[spur.a,spur.b]];
   // An approach road's run out of the town is that road, not a back lane: it keeps its
   // width, so the road from the sheet's edge carries on from it without a second road
   // beside it.
   const role=spur.props?.role,approachSpur=role==='approach';
   // The quay runs along the town's own waterfront; past the last house it is not drawn
   // on as a lane into the fields.
   if(role==='quay'&&Det.hypot((spur.a[0]+spur.b[0])/2,(spur.a[1]+spur.b[1])/2)>radius*1.05&&Math.min(Det.hypot(...spur.a),Det.hypot(...spur.b))>radius)continue;
   if(!approachSpur&&role!=='quay'){
    // A back lane stops a few metres past the last house rather than running on into
    // the fields: an end that meets no other street is cut back to the built ground,
    // and a lane dropped whole leaves the lane it ran on from loose in turn.
    const reach=15,rings=blockBoxes.filter(x=>x.x0<=hi[0]+reach&&x.x1>=lo[0]-reach&&x.y0<=hi[1]+reach&&x.y1>=lo[1]-reach).map(x=>x.ring);
    const kept=pieces.map(piece=>trimLooseLane(piece,[looseEnd(piece[0]),looseEnd(piece.at(-1))],rings,reach)).filter(Boolean);
    pieces.splice(0,pieces.length,...kept);
    if(!kept.length)for(const p of [spur.a,spur.b])spurEnds.set(endKey(p),(spurEnds.get(endKey(p))||1)-1);
   }
   for(const piece of pieces)street(piece.map(q=>[round(q[0]),round(q[1])]),{width:approachSpur?Math.min(spur.props.width||6,village?4:5):3.5,class:role==='quay'?'town':approachSpur?'main':'local',role:role==='quay'?'quay':'lane',...(approachSpur?{approach_spur:true}:{})});
  }
  // Bridges the plan built (cartovox-settlement-site.js): square to the flow at a narrow
  // reach, from the quay on one bank to the quay on the other. Each is a street, drawn
  // under the water like every street, and a deck over it.
  for(const [index,bridge] of (town.bridges||[]).entries()){
   const cls=bridge.cls>=6?'royal':bridge.cls>=5?'main':'town';
   const deck=street([bridge.a.map(round),bridge.b.map(round)],{width:bridge.width,class:cls,role:'bridge'});
   bridgeDecks.push({points:[bridge.a,bridge.b],road:roads.at(-1),id:deck.id,index});
  }
 }else if(castleOnly){
  // A castle alone has no streets: its paths are laid with it, its roads below.
 }else if(layout==='radial'){
  for(const fraction of [.3,.6,.9]){const points=outline.map(([x,y])=>[x*fraction,y*fraction]);street([...points,points[0]],{width:6,class:'town'});}
  for(let i=0;i<8;i++){const point=outline[Math.floor(i*outline.length/8)];street([[0,0],point],{width:i%2===0?10:6,class:'main'});}
 }else if(layout==='organic'||layout==='roadside'){
  // A curving main lane grows side branches. Neighbouring branches join at
  // unequal depths, producing T-junctions and irregular blocks instead of a bent grid.
  const grow=random(recipe.seed^0x5c1921),xs=borderLocal.map(p=>p[0]),left=Math.min(...xs)+12,right=Math.max(...xs)-12;
  const limits=x=>{const hits=[];for(let k=0;k<borderLocal.length;k++){const a=borderLocal[k],b=borderLocal[(k+1)%borderLocal.length];if((a[0]>x)!==(b[0]>x))hits.push(a[1]+(x-a[0])*(b[1]-a[1])/(b[0]-a[0]));}hits.sort((a,b)=>a-b);return hits.length>=2?[hits[0]+8,hits.at(-1)-8]:[-4,4];};
  const phase=grow()*Math.PI*2,spineY=x=>{const [lo,hi]=limits(x);return (lo+hi)/2+Det.sin((x-left)/(right-left)*Math.PI*1.5+phase)*(hi-lo)*.13;};
  const columns=[];for(let x=left;x<right;x+=block*(.8+grow()*.45))columns.push(x);if(right-columns.at(-1)>block*.4)columns.push(right);
  const spine=columns.map(x=>[x,spineY(x)]),branches=[[],[]];
  const lane=(pts,width,role)=>street(pts.map(p=>rotate(...p)),{width,class:role});
  lane(spine,10,'main');
  for(let i=0;i<columns.length;i++)for(let side=0;side<2;side++){
   const x=columns[i],[lo,hi]=limits(x),start=spine[i],reach=(side?hi:lo)-start[1];
   if(Math.abs(reach)<22)continue;
   const count=Math.max(1,Math.ceil(Math.abs(reach)/(block*(.75+grow()*.5)))),nodes=[start];
   for(let j=1;j<=count;j++){const xx=Math.max(left,Math.min(right,x+(grow()-.5)*block*.45)),bounds=limits(xx),fraction=j/count*(layout==='roadside'?.55+grow()*.25:1);nodes.push([xx,spineY(xx)+(bounds[side]-spineY(xx))*fraction]);}
   lane(nodes,layout==='roadside'?4:6,'local');branches[side][i]=nodes;
   if(layout==='roadside'||!branches[side][i-1])continue;
   const prior=branches[side][i-1];
   for(let j=1;j<nodes.length;j++){if(grow()<.18&&j<nodes.length-1)continue;const fraction=j/(nodes.length-1),k=Math.max(1,Math.round(fraction*(prior.length-1))),a=prior[k],b=nodes[j],mid=[(a[0]+b[0])/2,(a[1]+b[1])/2+(grow()-.5)*block*.18];if(inside(mid,borderLocal))lane([a,mid,b],4.5,'town');}
  }
 }else for(let i=-grid;i<=grid;i++){
  const offset=i*block;
  for(const horizontal of [true,false]){
   if(layout==='roadside'&&(horizontal&&i!==0||!horizontal&&Math.abs(i)>1))continue;
   const crossings=[];
   for(let k=0;k<borderLocal.length;k++){const a=borderLocal[k],z=borderLocal[(k+1)%borderLocal.length],axis=horizontal?1:0,other=1-axis;if((a[axis]>offset)!==(z[axis]>offset))crossings.push(a[other]+(offset-a[axis])*(z[other]-a[other])/(z[axis]-a[axis]));}
   crossings.sort((a,b)=>a-b);
   for(let k=0;k+1<crossings.length;k+=2){const start=crossings[k]+8,end=crossings[k+1]-8;if(end-start<18)continue;const points=[];
    for(let j=0;j<=8;j++){const pos=start+(end-start)*j/8,bend=layout==='organic'?Det.sin(j/8*Math.PI*2+i)*Det.sin(j/8*Math.PI)*12:0;points.push(rotate(horizontal?pos:offset+bend,horizontal?offset+bend:pos));}
    street(points,{width:i===0?10:6,class:i===0?'main':'local'});
   }
  }
 }

 const internalRoads=roads.slice();
 // The ground under the sheet (cartovox-settlement-terrain.js). Beyond the built edge an
 // approach road that would climb its hill more steeply than a cart road goes across
 // the slope instead; on level ground or a gentle one every road runs as it always has.
 // A castle on a spur stands on its hill: the ground rises to it from every side.
 const castleHill=castleHere&&castleHere.style==='spur';
 const ground=siteTerrain(recipe,{radius,archetype:castleHill?'hilltop':town?.archetype||null,castle:castleHill,hillRadius:castleHill?Math.max(60,castleHere.radius*1.4):town?.hillRadius,basin:localWater.basin,waters:objects.filter(f=>f.properties.kind==='water').map(f=>({points:f.geometry.coordinates[0],water_kind:f.properties.water_kind}))});
 const steep=(a,z)=>{const n=Math.max(1,Math.ceil(Det.hypot(z[0]-a[0],z[1]-a[1])/5));for(let i=1;i<=n;i++){const u=[a[0]+(z[0]-a[0])*(i-1)/n,a[1]+(z[1]-a[1])*(i-1)/n],v=[a[0]+(z[0]-a[0])*i/n,a[1]+(z[1]-a[1])*i/n];if(Math.abs(ground.height(v)-ground.height(u))>MAX_ROAD_GRADE*1.05*Det.hypot(v[0]-u[0],v[1]-u[1]))return true;}return false;};
 const contoured=(mid,edge)=>{
  if(!ground.hill_m&&!ground.tilt)return null;
  // Where the road leaves the built edge; inside it the town's own streets climb.
  const length=Det.hypot(edge[0]-mid[0],edge[1]-mid[1]);let exit=null;
  // Past every built part of the town, not just its largest (water can split it).
  const zones=town?townOutlines:[buildBoundary];
  let last=-2;for(let d=0;d<=length;d+=2){const p=[mid[0]+(edge[0]-mid[0])*d/length,mid[1]+(edge[1]-mid[1])*d/length];if(zones.some(zone=>inside(p,zone)))last=d;}
  exit=last+2<=length?[mid[0]+(edge[0]-mid[0])*(last+2)/length,mid[1]+(edge[1]-mid[1])*(last+2)/length]:null;
  if(!exit||!steep(exit,edge))return null;
  const way=gradedWay(ground.height,exit,edge);
  // Switchbacks that would swing back into the plots are not a road the town has.
  return way&&!entersBlock([exit,...way.slice(1)])?[exit,...way.slice(1)]:null;
 };
 // Whether a route crosses into any block of the plan (its plots and houses).
 const planBlocks=town?town.blocks.map(x=>{const xs=x.ring.map(q=>q[0]),ys=x.ring.map(q=>q[1]);return {ring:x.ring,x0:Math.min(...xs),y0:Math.min(...ys),x1:Math.max(...xs),y1:Math.max(...ys)};}):[];
 const entersBlock=pts=>{const xs=pts.map(q=>q[0]),ys=pts.map(q=>q[1]),x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
  const near=planBlocks.filter(x=>x.x0<=x1&&x.x1>=x0&&x.y0<=y1&&x.y1>=y0).map(x=>x.ring);
  return near.length>0&&partitionPathByPolygons(pts,near).wet.some(piece=>pathLength(piece)>.5);};
 const rampedApproach=internalRoads.some(road=>road.ramped);
 let approaches=b.roadBearings;
 // On open ground no world says where the roads go. A village had none and a town two
 // at random; both now take the city builder's roads out (two, three or four by size,
 // blankRoadAngles), so the town Settlement Studio plans is the one the city builder does.
 // A town still takes the two draws its old roads took, so the rest of its sheet holds.
 if(approaches===undefined){
  if(!village&&!castleOnly){rng();rng();}
  approaches=castleOnly?[]:blankRoadAngles(recipe.seed,b.population).map(a=>a*180/Math.PI+90);
 }
 if(!Array.isArray(approaches)||approaches.length>64)throw Error(t('Use at most 64 approaches.'));
 // A castle alone: its road leaves the gate straight out, and each approach runs on from
 // there to the sheet's edge, round the castle where the edge it makes for lies behind
 // it, and in switchbacks up a steep spur.
 if(castleOnly){
  const c=castleHere,at=[c.footprint.reduce((n,q)=>n+q[0],0)/c.footprint.length,c.footprint.reduce((n,q)=>n+q[1],0)/c.footprint.length];
  const S=c.gate,S1=[S[0]+c.out[0]*14,S[1]+c.out[1]*14],guard=offsetConvex(c.footprint,4);
  street([S,S1].map(p=>p.map(round)),{class:'main',width:roadWidth('main')*.6,role:'approach',name:'Castle road'});
  const records=approaches.length?approaches:[{bearing_deg:(Det.atan2(c.out[1],c.out[0])*180/Math.PI+450)%360}];
  for(const input of records){
   const record=typeof input==='number'?{bearing_deg:input}:dict(input,'Road'),bearing=number(record.bearing_deg,-36000,36000,'Road bearing');
   if(record.kind==='sea'||isRail(record))continue;
   const kind=record.kind||'main';if(!ROAD_KINDS.includes(kind))throw Error(t('Unknown land road class.'));
   const {path:_path,...props}=record,arrival=Array.isArray(record.path)?pathExit(record.path,half*.99):null;
   for(const swing of [0,12,-12,24,-24,36,-36]){
    const a=(arrival&&!swing?Det.atan2(arrival[1],arrival[0]):(bearing-90)*Math.PI/180)+swing*Math.PI/180;
    const toEdge=half*.99/Math.max(Math.abs(Det.cos(a)),Math.abs(Det.sin(a))),edge=arrival&&!swing?arrival:[Det.cos(a)*toEdge,Det.sin(a)*toEdge];
    const way=[S1];
    if(entersRing(S1,edge,guard)){
     const rr=c.radius+16,t0=Det.atan2(S1[1]-at[1],S1[0]-at[0]);let d=Det.atan2(edge[1]-at[1],edge[0]-at[0])-t0;
     while(d>Math.PI)d-=2*Math.PI;while(d<-Math.PI)d+=2*Math.PI;
     const steps=Math.max(1,Math.ceil(Math.abs(d)/(Math.PI/10)));
     for(let k=1;k<=steps;k++){const t=t0+d*k/steps,q=[at[0]+Det.cos(t)*rr,at[1]+Det.sin(t)*rr];way.push(q);if(!entersRing(q,edge,guard))break;}
    }
    const last=way.at(-1),graded=ground.hill_m&&steep(last,edge)?gradedWay(ground.height,last,edge):null;
    const climb=graded&&!graded.slice(1).some(q=>inside(q,guard))?graded.slice(1):null;
    const pts=[...way,...(climb||[edge])].map(p=>p.map(round));
    if(waters.length&&partitionPathByPolygons(pts,waters).wet.length)continue;
    street(pts,{...props,class:kind,width:roadWidth(kind)*.75,role:'approach',...(climb?{follows_contour:true}:{})});
    break;
   }
  }
 }
 for(const input of castleOnly?[]:approaches){const record=typeof input==='number'?{bearing_deg:input}:dict(input,'Road');const bearing=number(record.bearing_deg,-36000,36000,'Road bearing');if(record.kind==='sea')continue;
  if(isRail(record))continue;
  const kind=record.kind||'main';if(!ROAD_KINDS.includes(kind))throw Error(t('Unknown land road class.'));
  if(record.relief&&!['flat','valley','descent','ascent','ridge'].includes(record.relief))throw Error(t('Unknown road relief hint.'));
  // A world road arrives along its own line (`path`, the town's metres, running out from
  // the town): the road leaves the sheet where that line does, so it meets the world's road.
  const arrival=Array.isArray(record.path)?pathExit(record.path,half*.99):null;
  const a=arrival?Det.atan2(arrival[1],arrival[0]):(bearing-90)*Math.PI/180,turn=arrival||record.through?0:({valley:-.12,descent:-.06,ascent:.06,ridge:.12}[record.relief]||.03),mid=[Det.cos(a+turn)*radius*.55,Det.sin(a+turn)*radius*.55];
  const {path:_path,...props}=record;
  if(record.followsRiver&&b.rivers?.length){const points=b.rivers.flatMap(r=>coordinates(r.centreline,2,'River'));const nearest=points.reduce((best,p)=>Det.hypot(p[0]-mid[0],p[1]-mid[1])<Det.hypot(best[0]-mid[0],best[1]-mid[1])?p:best);mid[0]=(mid[0]+nearest[0])*.5;mid[1]=(mid[1]+nearest[1])*.5;}
  for(const key of ['through','followsRiver'])if(record[key]!==undefined&&typeof record[key]!=='boolean')throw Error(t('{key} must be true or false.',{key}));
  let join=[0,0],best=Infinity;
  for(const road of internalRoads)for(let i=1;i<road.points.length;i++){const p=road.points[i-1],q=road.points[i],dx=q[0]-p[0],dy=q[1]-p[1],t=Math.max(0,Math.min(1,((mid[0]-p[0])*dx+(mid[1]-p[1])*dy)/(dx*dx+dy*dy||1))),point=[p[0]+t*dx,p[1]+t*dy],d=Det.hypot(point[0]-mid[0],point[1]-mid[1]);if(d<best){best=d;join=point;}}
  // Out to the sheet's own edge, not to a circle inside it: toward a corner the road used
  // to stop in the open a third of the way short.
  // A road the river would cut short swings a little along the bank instead, up to 36
  // degrees either way, rather than being left out: a walled town on one bank of a
  // winding river otherwise kept one road and one gate.
  route:for(const swing of [0,12,-12,24,-24,36,-36]){
  const aa=a+swing*Math.PI/180,toEdge=half*.99/Math.max(Math.abs(Det.cos(aa)),Math.abs(Det.sin(aa))),edge=arrival&&!swing?arrival:[Det.cos(aa)*toEdge,Det.sin(aa)*toEdge];
  let start=null;
  // The plan already brings each approach into the town along its own street. A road cut
  // straight from the sheet's edge to a point halfway in crossed the blocks the plan had
  // already divided into plots, through the houses on them. When it would enter a block,
  // the approach instead carries on from the plan's own approach street: from the point
  // of it nearest the sheet's edge that reaches the edge without crossing a block, so it
  // still passes the wall (and gets its gate). Failing that, any street inside the town.
  // So does it where the plan's approach climbs its hill in switchbacks: a road cut
  // straight up from the sheet's edge would climb the slope the ramps go round.
  if(town){
   const byDistance=list=>list.map(q=>({q,d:Det.hypot(q[0]-edge[0],q[1]-edge[1])})).sort((u,v)=>u.d-v.d||u.q[0]-v.q[0]||u.q[1]-v.q[1]);
   const own=byDistance(internalRoads.filter(road=>road.role==='approach').flatMap(road=>road.points));
   const inTown=byDistance(internalRoads.flatMap(road=>road.points).filter(q=>inside(q,buildBoundary)));
   // Inside the wall first, so the road leaves by a gate: a plan's approach street cut back
   // where blocks were laid over it could end short of the wall, and a walled capital's
   // roads then all started outside it and it had no gate at all.
   const walledIn=townWalls&&wallBoundary.length>=3?({q})=>inside(q,wallBoundary):()=>true;
   start=[...own,...inTown].filter(walledIn).find(({q})=>!entersBlock([q,edge]))?.q||[...own,...inTown].find(({q})=>!entersBlock([q,edge]))?.q||null;
   // Failing those, any street end outside the blocks; failing that, the plan's own
   // approach already leads out of the town, and no second road is cut through it.
   if(!start)start=byDistance(internalRoads.filter(road=>road.role!=='bridge').flatMap(road=>road.points)).find(({q})=>!entersBlock([q,edge]))?.q||null;
   if(!start)continue route;
  }
  // A hamlet's road is a cart track, a city's a highway.
  const width=roadWidth(kind)*(b.population<400?.6:village?.75:1);
  // A road that leaves across the river leaves by the bridge: it starts at the bridge's
  // far end and runs out from there, rather than from the town straight into the water.
  if(!swing&&siteWater?.bodies.some(body=>body.kind==='river')&&siteWater.side(edge)<0&&bridgeDecks.length){
   // From the far bank's own streets where the town has built across the river (the
   // point of them nearest the edge that reaches it clear of every plot), else from the
   // bridge's far end.
   const ends=bridgeDecks.flatMap(deck=>deck.points).filter(q=>siteWater.side(q)<0);
   const farStreets=internalRoads.filter(road=>road.role!=='bridge'&&road.role!=='quay').flatMap(road=>road.points).filter(q=>siteWater.side(q)<0);
   const byEdge=list=>list.slice().sort((p,q)=>Det.hypot(p[0]-edge[0],p[1]-edge[1])-Det.hypot(q[0]-edge[0],q[1]-edge[1]));
   const from=[...byEdge(farStreets),...byEdge(ends)].find(q=>!entersBlock([q,edge]));
   if(!from)continue route;
   if(from){const out=[from,[from[0]+(edge[0]-from[0])*.4+(edge[1]-from[1])*.04,from[1]+(edge[1]-from[1])*.4-(edge[0]-from[0])*.04],edge];
    const dry=waters.length?partitionPathByPolygons(out,waters).sections:[{wet:false,points:out}];
    const first=dry[0]&&!dry[0].wet?dry[0].points:null;
    // Only a road that gets somewhere: one the river turns back before the sheet's edge
    // would end on a bank in the open fields.
    const last=first?.at(-1);
    if(first&&pathLength(first)>20&&Det.hypot(last[0]-edge[0],last[1]-edge[1])<30){street(first.map(p=>p.map(round)),{...props,class:kind,width,role:'approach',beyond_bridge:true});break route;}
    // The river turns the far-bank road back: try the road along this bank instead.
    continue route;}
  }
  const across=start?contoured(start,edge):contoured(mid,edge);
  let points=(start?(across?[start,...across.slice(across[0][0]===start[0]&&across[0][1]===start[1]?1:0)]:[start,edge]):across?[join,mid,...across]:[join,mid,edge]).map(p=>p.map(round));
  // It stops where it would reach the water: no road runs on under a river or a lake.
  // A road the water would cut short of the sheet's edge is not drawn: it would end on a
  // bank in the open fields. The plan's own approach still leads out of the town.
  if(siteWater&&partitionPathByPolygons(points,siteWater.bodies.map(body=>body.ring)).sections.length>1)continue route;
  street(points,{...props,class:kind,width,...(across?{follows_contour:true}:{})});
  break route;
  }
 }
 // A piece of a plan's approach street left between blocks or out in the fields, that
 // the road out of town did not carry on from, leads nowhere: a stub of main road ending
 // in a yard or a field. It is not drawn (twice, as removing one can strand another).
 for(let pass=0;pass<2&&town;pass++){
  const meets=(road,p)=>roads.some(o=>o!==road&&o.points.some((q,j)=>Det.hypot(q[0]-p[0],q[1]-p[1])<.6||j>0&&distance(p,o.points[j-1],q)<.6));
  for(let i=roads.length-1;i>=0;i--){
   const road=roads[i];if(road.role!=='approach')continue;
   const index=objects.findIndex(f=>f.id===road.id);
   if(index<0||!objects[index].properties.approach_spur)continue;
   if(meets(road,road.points[0])&&meets(road,road.points.at(-1)))continue;
   objects.splice(index,1);roads.splice(i,1);
  }
 }
 // A bridge lands on a street at both ends. Where no street of the plan reached its far
 // end (a hamlet with nothing yet across the river), a road runs on from it, away from
 // the water, or failing that joins the nearest street on that bank.
 for(const deck of bridgeDecks)for(const [end,other] of [[deck.points[0],deck.points[1]],[deck.points[1],deck.points[0]]]){
  const met=roads.some(road=>road.role!=='bridge'&&road.points.some(q=>Det.hypot(q[0]-end[0],q[1]-end[1])<.6));
  if(met)continue;
  // Out to the sheet's edge, so it is a road that goes somewhere.
  const d=Det.hypot(end[0]-other[0],end[1]-other[1])||1,u=[(end[0]-other[0])/d,(end[1]-other[1])/d];
  const reach=Math.max(0,Math.min(...[0,1].map(k=>u[k]>1e-9?(half*.95-end[k])/u[k]:u[k]<-1e-9?(-half*.95-end[k])/u[k]:Infinity)));
  const out=[end,[end[0]+u[0]*reach,end[1]+u[1]*reach]].map(p=>p.map(round));
  const first=waters.length?partitionPathByPolygons(out,waters).sections[0]:null;
  const way=first&&!first.wet?first.points.map(p=>p.map(round)):null;
  if(way&&pathLength(way)>15&&!entersBlock(way)){street(way,{width:village?4:6,class:'town',role:'bridge-approach'});continue;}
  const nearest=roads.filter(road=>road.role!=='bridge').flatMap(road=>road.points).filter(q=>Det.hypot(q[0]-end[0],q[1]-end[1])<40&&!entersBlock([end,q])&&!(waters.length&&partitionPathByPolygons([end,q],waters).wet.length)).sort((p,q)=>Det.hypot(p[0]-end[0],p[1]-end[1])-Det.hypot(q[0]-end[0],q[1]-end[1]))[0];
  if(nearest)street([end.map(round),nearest.map(round)],{width:4,class:'local',role:'lane'});
 }
 // With no regional approach, connect a local farm track before reserving
 // housing. Its start is an existing street endpoint, so it cannot sever lots.
 if(land.requiredHa>0&&land.suitability>0&&!roads.some(r=>r.points.some(p=>!inside(p,wallBoundary)))){
  let join=null,edge=null,parent=null,best=Infinity;
  for(const road of roads)for(const p of [road.points[0],road.points.at(-1)])for(const q of outline){const d=Det.hypot(p[0]-q[0],p[1]-q[1]);if(d<best){best=d;join=p;edge=q;parent=road;}}
  if(join){const size=Math.max(Math.abs(edge[0]),Math.abs(edge[1]))||1;street([join,edge.map(v=>v*1.2),edge.map(v=>v/size*half*.9)],{width:4,class:'farm-spine',source_road:parent.id});}
 }
 // Civic reservations are made before ordinary frontage lots, so houses cannot
 // consume a landmark's site. Grid buckets keep collision checks local.
 const buckets=new Map(),largeReservations=[],cell=32;
 const keys=poly=>{const xs=poly.map(p=>p[0]),ys=poly.map(p=>p[1]),result=[];for(let x=Math.floor(Math.min(...xs)/cell);x<=Math.floor(Math.max(...xs)/cell);x++)for(let y=Math.floor(Math.min(...ys)/cell);y<=Math.floor(Math.max(...ys)/cell);y++)result.push(x+','+y);return result;};
 const claimed=poly=>{const nearby=new Set(keys(poly).flatMap(k=>buckets.get(k)||[]));return [...nearby,...largeReservations].some(other=>overlaps(poly,other));};
 const blocked=poly=>waters.some(w=>overlapsWater(poly,w,gridOf(w)))||claimed(poly);
 const reserve=(poly)=>{const xs=poly.map(p=>p[0]),ys=poly.map(p=>p[1]);if((Math.max(...xs)-Math.min(...xs))*(Math.max(...ys)-Math.min(...ys))>20000){largeReservations.push(poly);return;}for(const key of keys(poly)){if(!buckets.has(key))buckets.set(key,[]);buckets.get(key).push(poly);}};
 const railwayReservations=railStrips(railRecords,half);
 for(const poly of railwayReservations)reserve(poly);
 const dry=poly=>!waters.length||!waters.some(w=>overlapsWater(poly,w,gridOf(w)));
 // A ward decides what its buildings ARE, not just how they are shaped. This is how
 // the civic buildings get placed now: the street plan reserves a prominent block for
 // them, instead of a radial search hunting for a gap among the houses.
 const civicOf=ward=>{
  if(ward==='temple')return b.temple||village?'temple':'house';
  if(ward==='manor')return b.citadel?'citadel':b.capital?'hall':'house';
  return null;
 };
 // The plan's civic buildings are claimed first, so the landmark and water-source
 // searches below step around them rather than landing on top of them.
 const planned=town?town.buildings.map(built=>({built,poly:built.ring.map(([x,y])=>[round(x),round(y)])})).filter(({poly})=>poly.length>=3&&dry(poly)&&!railwayReservations.some(strip=>overlaps(poly,strip))):[];
 const civicSites=new Map();
 for(const plan of planned){
  // one civic building per reserved block; the rest of that block stays housing
  // Every church the plan raised is a church (a principal one and a large town's parish
  // churches); the manor's first building is its citadel or hall.
  if(plan.built.church){civicSites.set('temple:'+plan.built.lot,plan);reserve(plan.poly);continue;}
  const civic=civicOf(plan.built.ward);
  if(!civic||civic==='house'||civicSites.has(plan.built.ward))continue;
  civicSites.set(plan.built.ward,plan);reserve(plan.poly);
 }
 // The castle (cartovox-settlement-castle.js), reserved before the landmarks, the water
 // sources and the houses, as the civic sites are: a castle alone where it was planned;
 // a castle above a town, or a lord's castle in one, on the most defensible ground the
 // streets leave clear (high ground, a river's bend or the shore), its gate toward the
 // town and a road from it to the nearest street. Houses on its ground give way.
 let castleFoot=null,castleInfo=null;
 const raiseCastle=c=>{
  castleFoot=c.footprint;reserve(c.footprint);
  area('meadow',offsetConvex(c.footprint,10).map(p=>p.map(round)),{role:'castle-clearing',name:'Castle green',notes:'Open ground kept clear round the castle and its ditch.'});
  for(const part of c.parts){if(part.polygon)area(part.kind,part.polygon,part.props);else path(part.kind,part.line,part.props);}
  const circuits=[...new Set(c.parts.map(part=>part.props.circuit_m).filter(Number.isFinite))];
  castleInfo={name:castleName,style:c.style,moat:c.moat,lord:!!request.lord,alone:castleOnly,radius_m:Math.round(c.radius),gate:c.gate.map(round),circuits_m:circuits,
   buildings:c.parts.filter(part=>part.props.castle_ward).length,towers:c.parts.filter(part=>part.kind==='tower').length};
 };
 if(castleHere)raiseCastle(castleHere);
 else if(castleOpts){
  // A lord's castle over a small place is built smaller, as one was; a castle with its own
  // village below keeps its full size.
  const scale=request.lord?Math.max(.7,Math.min(1,radius/200)):1;
  const R=planCastle({...castleOpts,seed:recipe.seed,at:[0,0],facing:0,name:castleName,scale}).radius;
  const c0=town&&outline.length?[outline.reduce((n,q)=>n+q[0],0)/outline.length,outline.reduce((n,q)=>n+q[1],0)/outline.length]:[0,0];
  // Squares, greens, churchyards and the manor are the town's, never the castle's.
  const keepClear=town?town.blocks.filter(x=>WARDS[x.ward]?.open||x.ward==='temple'||x.ward==='manor').map(x=>x.ring):[];
  const crossesRoad=fp=>{const box=shapeBox(fp);return roads.some(road=>{const boxes=segmentBoxes(road.points),pad=road.width/2+1;if(!boxNear(boxes,0,box,pad))return false;
   for(let j=1;j<road.points.length;j++){if(!boxNear(boxes,j,box,pad))continue;const a=road.points[j-1],z=road.points[j];if(inside(a,fp)||inside(z,fp)||fp.some((q,k)=>segmentsMeet(a,z,q,fp[(k+1)%fp.length])||distance(q,a,z)<pad))return true;}return false;});};
  const along=(a,z,step,test)=>{const l=Det.hypot(z[0]-a[0],z[1]-a[1]),n=Math.max(1,Math.ceil(l/step));for(let i=0;i<=n;i++)if(test([a[0]+(z[0]-a[0])*i/n,a[1]+(z[1]-a[1])*i/n]))return true;return false;};
  // The road from the gate to the nearest street it reaches straight, leaving away from the walls.
  const gateRoad=c=>{
   const G=c.gate,reach=Math.max(300,R*3),found=[];
   for(const road of roads){if(road.role==='bridge')continue;for(let j=1;j<road.points.length;j++){const a=road.points[j-1],z=road.points[j],dx=z[0]-a[0],dy=z[1]-a[1],t=Math.max(0,Math.min(1,((G[0]-a[0])*dx+(G[1]-a[1])*dy)/(dx*dx+dy*dy||1))),J=[a[0]+dx*t,a[1]+dy*t],d=Det.hypot(J[0]-G[0],J[1]-G[1]);if(d<=reach)found.push({J,d});}}
   found.sort((u,v)=>u.d-v.d||u.J[0]-v.J[0]||u.J[1]-v.J[1]);
   for(const {J,d} of found.slice(0,12)){
    if(d>2&&(J[0]-G[0])*c.out[0]+(J[1]-G[1])*c.out[1]<d*.25)continue;
    if(d>4&&entersRing([G[0]+(J[0]-G[0])*4/d,G[1]+(J[1]-G[1])*4/d],J,c.footprint))continue;
    if(along(G,J,3,p=>wet(p)||keepClear.some(r=>inside(p,r))))continue;
    return {J,d};
   }
   return null;
  };
  const edgeFrom=p=>{if(!townOutlines.length)return Math.max(0,Det.hypot(p[0]-c0[0],p[1]-c0[1])-radius);if(townOutlines.some(line=>inside(p,line)))return 0;let best=Infinity;for(const line of townOutlines)for(let i=0;i<line.length;i++)best=Math.min(best,distance(p,line[i],line[(i+1)%line.length]));return best;};
  // A lord's castle at the town's edge; a castle with its town below stands just beyond it.
  const want=request.lord?R*.2:R*.75,options=[];
  for(const k of [.2,.45,.7,.95,1.2,1.45,1.75,2.1,2.5])for(let j=0;j<24;j++){
   const a=(j+k*.37)/24*Math.PI*2,d=radius*k+R*.4,P=[c0[0]+Det.cos(a)*d,c0[1]+Det.sin(a)*d];
   const c=planCastle({...castleOpts,seed:recipe.seed,at:P,facing:Det.atan2(c0[1]-P[1],c0[0]-P[0]),name:castleName,scale}),fp=c.footprint;
   if(fp.some(q=>Math.abs(q[0])>half*.94||Math.abs(q[1])>half*.94))continue;
   if(waters.some(w=>overlapsWater(fp,w,gridOf(w)))||claimed(fp)||keepClear.some(r=>overlaps(fp,r))||crossesRoad(fp))continue;
   const road=gateRoad(c);if(!road)continue;
   const wetSides=Array.from({length:12},(_,i)=>[P[0]+Det.cos(i*Math.PI/6)*(R+30),P[1]+Det.sin(i*Math.PI/6)*(R+30)]).filter(wet).length;
   const box=shapeBox(fp),houses=planned.filter(({poly})=>poly.some(q=>q[0]>=box[0]&&q[0]<=box[2]&&q[1]>=box[1]&&q[1]<=box[3])&&overlaps(poly,fp)).length;
   options.push({c,road,h:ground.height(P),wetSides,edge:edgeFrom(P),houses});
  }
  if(options.length){
   const heights=options.map(o=>o.h),low=Math.min(...heights),span=Math.max(...heights)-low;
   const score=o=>(span>.5?2.2*(o.h-low)/span:0)+1.4*Math.min(6,o.wetSides)/6-.6*Math.abs(o.edge-want)/R-.004*o.houses-.3*o.road.d/R;
   let best=options[0];for(const o of options)if(score(o)>score(best)+1e-9)best=o;
   raiseCastle(best.c);
   const G=best.c.gate,J=best.road.J,width=village?4:5;
   if(best.road.d>.5){
    street([G,J].map(p=>p.map(round)),{class:'town',width,role:'castle-road',name:'Castle road'});
    reserve(ring((G[0]+J[0])/2,(G[1]+J[1])/2,best.road.d,width+4,Det.atan2(J[1]-G[1],J[0]-G[0])));
   }
  }else warnings.push(note('No defensible site clear of the streets and the water could fit the castle.'));
 }
 const landmark=(kind,w,h,preferred)=>{
  for(let n=0;n<160;n++){const a=n*2.39996,r=preferred+Math.sqrt(n)*4,p=rotate(Det.cos(a)*r,Det.sin(a)*r),poly=ring(p[0],p[1],w,h,angle);if(!poly.every(p=>inside(p,buildBoundary))||blocked(poly)||roads.some(road=>road.points.some((q,j)=>j&&distance(p,road.points[j-1],q)<Det.hypot(w,h)/2+road.width/2)))continue;reserve(ring(p[0],p[1],w+8,h+8,angle));area(kind,poly,{angle,landmark:true});return true;}
  warnings.push(note('No dry site could fit the requested {kind}.',{kind}));return false;
 };
 // The plan's own square is the market place; a second one beside it only doubled it.
 const planSquare=!!town&&town.blocks.some(x=>WARDS[x.ward]?.open);
 if(!castleOnly&&!planSquare&&(village||b.plaza||b.trade))landmark('market',village?22:38,village?25:38,block*.38);
 // The plan's own civic blocks already hold the temple and the citadel or hall; only
 // what the plan did not reserve is looked for among the houses.
 const plannedCivic=new Set([...civicSites.keys()].map(ward=>civicOf(ward.split(':')[0])));
 if(!castleOnly&&b.temple&&!plannedCivic.has('temple'))landmark('temple',village?16:26,village?26:40,block*.5);
 if(!castleOnly&&!village&&b.citadel&&!plannedCivic.has('citadel'))landmark('citadel',55,48,radius*.55);
 if(!castleOnly&&!village&&b.capital&&!plannedCivic.has('hall'))landmark('hall',36,24,radius*.3);
 if(!castleOnly&&!village&&b.trade)landmark('market',32,26,radius*.5);
 for(const source of castleOnly?[]:localWater.utilities){
  let placedSource=false;
  for(let n=0;n<120&&!placedSource;n++){
   const a=n*2.39996,spread=radius*.92*Math.sqrt(n/120),x=n?Det.cos(a)*spread:source.point[0],y=n?Det.sin(a)*spread:source.point[1],poly=ring(x,y,source.size,source.size,0);
   if(!poly.every(p=>inside(p,buildBoundary))||blocked(poly)||roads.some(road=>road.points.some((q,j)=>j&&distance([x,y],road.points[j-1],q)<source.size/2+road.width/2+2)))continue;
   reserve(ring(x,y,source.size+4,source.size+4));area(source.kind,poly,{...source.properties,angle:0});placedSource=true;
  }
  if(!placedSource)warnings.push(note('No dry accessible site could fit {name}.',{name:source.properties.name.toLowerCase()}));
 }
 let placed=0;const onLot=new Map();
 if(town){
  const districtOf=new Map(town.blocks.filter(x=>x.district).map(x=>[x.id,x.district]));
  const lotOf=new Map(town.lots.map(x=>[x.id,x]));
  // Lots do not overlap by construction, so there is no rejection sampling here. The
  // old loop ran up to 240,000 candidates against an unindexed occupancy test.
  const wardAsset={craft:'workshop',townhouse:'townhouse',gentry:'courtyard',manor:'courtyard',temple:'temple',docks:'longhouse',slum:'cottage',toft:'longhouse',residential:'cottage',
   tannery:'longhouse',smithy:'workshop',shambles:'workshop',guild:'courtyard'};
  // The plan's houses were laid out without knowing where the landmarks and water
  // sources went, so they are what gives way. This runs before any house is reserved:
  // houses in a row can share a wall and would otherwise block their own neighbours.
  const civicPlans=new Set(civicSites.values()),displaced=new Set(planned.filter(plan=>!civicPlans.has(plan)&&claimed(plan.poly)));
  for(const plan of planned){
   const {built,poly}=plan;
   // Drawn before the building can yield, so a displaced house leaves its neighbours'
   // roofs as they were.
   const variant=Math.floor(rng()*6);
   if(displaced.has(plan))continue;
   const kind=built.church?'temple':civicPlans.has(plan)?civicOf(built.ward):built.ward==='slum'?'shanty':'house';
   if(!civicPlans.has(plan))reserve(poly);
   onLot.set(built.lot,poly);
   // Properties outweigh geometry in a big city's export, so defaults are omitted
   // rather than repeated on every one of twenty-five thousand buildings.
   const landmark=kind!=='house'&&kind!=='shanty';
   const feature=area(kind,poly,{
    angle:Math.round(built.angle*1e4)/1e4,variant,ward:built.ward,
    asset:kind==='house'||kind==='shanty'?(wardAsset[built.ward]||'cottage'):kind,
    roof:{form:built.roof,ranges:built.ranges.map(r=>({cx:round(r.cx),cy:round(r.cy),w:round(r.w),d:round(r.d)}))},
    ...(built.frontage?{}:{frontage:false}),
    ...(landmark?{landmark:true}:{}),
    ...(districtOf.has(lotOf.get(built.lot)?.block)?{district:districtOf.get(lotOf.get(built.lot).block)}:{}),
   });
   const lot=lotOf.get(built.lot);
   if(landmark&&lot&&['citadel','hall','temple'].includes(kind)&&dry(lot.ring)&&!(castleFoot&&overlaps(lot.ring,castleFoot))){
    area('yard',lot.ring.map(p=>p.map(round)),{role:'civic-precinct',name:kind==='citadel'?'Citadel gardens':kind==='hall'?'Civic court':'Temple gardens',precinct_for:feature.id});
   }
   placed++;
  }
  for(const block of town.blocks){
   // A churchyard round each church.
   if(block.ward==='temple'){const yard=block.ring.map(([x,y])=>[round(x),round(y)]);if(dry(yard)&&!(castleFoot&&overlaps(yard,castleFoot)))area('meadow',yard,{role:'churchyard',name:'Churchyard',notes:'The churchyard round the church.'});continue;}
   const ward=WARDS[block.ward];
   if(!ward||!ward.open)continue;
   // Open ground is inset off its streets, and never laid over water.
   const open=block.ring.map(([x,y])=>[round(x),round(y)]);
   if(!dry(open)||castleFoot&&overlaps(open,castleFoot))continue;
   reserve(open);
   // Gardens and orchards where the town's housing gave out (cartovox-settlement-town.js).
   if(block.ward==='garden'){area('field',open,{asset:(block.id>>>3)%3?'orchard':'vegetables',angle:block.box?.axis?Det.atan2(block.box.axis[1],block.box.axis[0]):0,detailSeed:block.id>>>0,role:'town-garden',name:'Gardens',notes:'Gardens and orchards on the edge of the town.'});continue;}
   const isMarket=block.ward==='market'||b.plaza||b.trade;
   area(isMarket?'market':'meadow',open,{
    role:isMarket?'market-place':'village-green',
    name:isMarket?'Market place':'Village green',
    notes:'Open ground reserved by the street plan. Reshape or delete it to build here.',
   });
  }
  if(b.temple&&![...civicSites.keys()].some(k=>k.startsWith('temple')))warnings.push(note('No block was prominent enough to reserve for a temple.'));
  if(b.citadel&&!civicSites.has('manor'))warnings.push(note('No block was prominent enough to reserve for a citadel.'));
 }
 const tries=town?0:Math.min(240000,target*24+300);
 for(let n=0;n<tries&&placed<target;n++){
  const road=roads[Math.floor(rng()*roads.length)],segment=Math.floor(rng()*(road.points.length-1)),a=road.points[segment],z=road.points[segment+1],t=rng(),heading=Det.atan2(z[1]-a[1],z[0]-a[0]),side=rng()<.5?-1:1;
  const w=village?8+rng()*7:9+rng()*10,h=village?10+rng()*8:11+rng()*13;
  const offset=side*(road.width/2+h/2+3+(village?rng()*8:rng()*2)),x=a[0]+(z[0]-a[0])*t-Det.sin(heading)*offset,y=a[1]+(z[1]-a[1])*t+Det.cos(heading)*offset;
  if(!inside([x,y],buildBoundary))continue;
  const clearance=ring(x,y,w+3,h+3,heading),poly=ring(x,y,w,h,heading);
  if(!clearance.every(p=>inside(p,buildBoundary))||blocked(clearance))continue;
  if(roads.some(r=>r.points.some((p,i)=>i&&distance([x,y],r.points[i-1],p)<Math.min(w,h)/2+r.width/2+1)))continue;
  reserve(clearance);area(b.shanty&&!village&&Det.hypot(x,y)>radius*.8?'shanty':'house',poly,{angle:heading,variant:Math.floor(rng()*6),district:Math.floor((Det.atan2(y,x)+Math.PI)/(Math.PI/3))});placed++;
 }
 // Decoration uses its own stream so artwork additions cannot change house lots.
 const decor=random(recipe.seed^0x71a75),choose=items=>items[Math.floor(decor()*items.length)];
 // The street segments in a grid of 64 m cells, each under the cells its box grown
 // by its reach covers, kept in step with `roads` as farm lanes are laid and taken
 // up again. A segment too long for the grid, or not a number, is looked at always.
 const segmentGrid={roads:[],cells:new Map(),always:[]};
 const nearSegments=box=>{
  const g=segmentGrid,n=g.roads.length;
  if(roads.length!==n||(n&&roads[n-1]!==g.roads[n-1])){
   const from=roads.length>n&&(!n||roads[n-1]===g.roads[n-1])?n:0;
   if(!from){g.cells=new Map();g.always=[];}
   g.roads=roads.slice();
   for(let r=from;r<roads.length;r++){
    const road=roads[r],reach=road.width/2+2,pad=(reach>0?reach:0)+1,boxes=segmentBoxes(road.points);
    for(let j=1;j<road.points.length;j++){
     const entry=[road,boxes,pad,j],x0=Math.floor((boxes[4*j]-pad)/64),x1=Math.floor((boxes[4*j+2]+pad)/64),y0=Math.floor((boxes[4*j+1]-pad)/64),y1=Math.floor((boxes[4*j+3]+pad)/64);
     if(!(x1-x0<=8&&y1-y0<=8)){g.always.push(entry);continue;}
     for(let x=x0;x<=x1;x++)for(let y=y0;y<=y1;y++){const key=(x+32768)*65536+y+32768;const list=g.cells.get(key);if(list)list.push(entry);else g.cells.set(key,[entry]);}
    }
   }
  }
  if(!(Number.isFinite(box[0])&&Number.isFinite(box[1])&&Number.isFinite(box[2])&&Number.isFinite(box[3])&&box[2]-box[0]<=512&&box[3]-box[1]<=512))
   return g.roads.flatMap(road=>{const reach=road.width/2+2,pad=(reach>0?reach:0)+1,boxes=segmentBoxes(road.points);return road.points.slice(1).map((_,i)=>[road,boxes,pad,i+1]);});
  const found=g.always.slice();
  for(let x=Math.floor(box[0]/64);x<=Math.floor(box[2]/64);x++)for(let y=Math.floor(box[1]/64);y<=Math.floor(box[3]/64);y++){const list=g.cells.get((x+32768)*65536+y+32768);if(list)for(const entry of list)found.push(entry);}
  return found;
 };
 const sceneryClear=poly=>{
  if(blocked(poly))return false;
  const box=shapeBox(poly);
  if(nearSegments(box).some(([road,boxes,pad,j])=>{if(!boxNear(boxes,j,box,pad))return false;const q=road.points[j];
   return inside(q,poly)||poly.some((p,k)=>distance(p,road.points[j-1],q)<road.width/2+2||segmentsMeet(p,poly[(k+1)%poly.length],road.points[j-1],q));}))return false;
  if(!townWalls)return true;
  const wallBoxes=segmentBoxes(wallBoundary,true);
  return !(boxNear(wallBoxes,0,box,10)&&wallBoundary.some((q,j)=>{if(!boxNear(wallBoxes,j+1,box,10))return false;const next=wallBoundary[(j+1)%wallBoundary.length];return inside(q,poly)||poly.some((p,k)=>distance(p,q,next)<9||segmentsMeet(p,poly[(k+1)%poly.length],q,next));}));
 };
 const decorate=(kind,poly,props)=>{if(!sceneryClear(poly))return false;reserve(poly);area(kind,poly,props);return true;};
 // Farm groups grow beside a connected access lane near the built edge.
 // Each candidate is checked against water, reserved lots, streets and walls.
 // Fields are drawn as a working fringe belt around the town, not as the whole
 // catchment. beltArea is the annulus between the built edge and the sheet edge;
 // fieldShare leaves room for woodland, lanes, water and gaps inside it.
 const beltInner=radius*1.25,beltArea=Math.max(0,Math.PI*(half*half-beltInner*beltInner)),fieldShare=.38;
 const drawnBudget=land.requiredHa>0&&land.suitability>0?Math.min(land.requiredHa*10000,beltArea*fieldShare):0;
 const farmTarget=drawnBudget>0?Math.min(800,Math.max(12,Math.ceil(Math.sqrt(b.population)*3))):0;
 const farmScale=Math.max(.7,Math.min(1.45,Math.sqrt(drawnBudget/Math.max(1,farmTarget)/1100))),farming={target:farmTarget,plots:0,groups:[],buildings:0,plot_scale:farmScale};let fields=0,farmedArea=0;
 // Farm lanes leave from the roads out of town (and from each other once), never from
 // a bridge deck or a quay; fields thin out with distance, so the farmland radiates
 // from the town along its roads instead of blanketing the sheet.
 // Every built part of the town is kept clear of farmland, not only the largest (a
 // village round a green, or a quarter across the river, is more than one part).
 const townZones=town?townOutlines.map(line=>about(line,1.08)):[];
 const roadNetwork=roads.filter(road=>road.role!=='bridge'&&road.role!=='quay'&&road.points.some(p=>!inside(p,wallBoundary)));

 const corridor=(a,b,width)=>ring((a[0]+b[0])/2,(a[1]+b[1])/2,Det.hypot(b[0]-a[0],b[1]-a[1])+2,width,Det.atan2(b[1]-a[1],b[0]-a[0]));
 const within=poly=>poly.every(([x,y])=>Math.abs(x)<half-6&&Math.abs(y)<half-6);
 // The river's floodplain is meadow and pasture, not plough: the land within a few
 // channel widths of its banks, outside the town, is drawn as water meadow and kept
 // clear of fields (cartovox-settlement-outline.js).
 const riverBody=siteWater?.bodies.find(body=>body.kind==='river');
 const floodWidth=riverBody?Math.min(90,Math.max(25,(riverBody.properties?.width_m||20)*1.5),waterPlan.floodplainWidthM?waterPlan.floodplainWidthM/2:Infinity):0;
 const flood=riverBody?floodplainRings(riverBody.ring,{grow:floodWidth,half,exclude:[...townZones.map(zone=>about(zone,1.05)),...(castleFoot?[offsetConvex(castleFoot,8)]:[])]}):[];
 for(const meadow of flood)area('meadow',meadow.map(p=>p.map(round)),{role:'water-meadow',name:'Water meadows',notes:'Meadow and pasture on the river’s floodplain, grazed and mown, not ploughed.'});
 // Distance to the nearest built edge of the town (0 inside it).
 const edgeDistance=p=>{if(!town||!townOutlines.length)return Math.max(0,Det.hypot(...p)-radius);if(townOutlines.some(line=>inside(p,line)))return 0;let best=Infinity;for(const line of townOutlines)for(let i=0;i<line.length;i++){const d=distance(p,line[i],line[(i+1)%line.length]);if(d<best)best=d;}return best;};
 const onFloodplain=poly=>flood.length>0&&poly.some(q=>flood.some(f=>inside(q,f)));
 // Fields keep off steep ground (a slope of more than 1 in 7 is left to wood and rough
 // pasture).
 const tooSteep=poly=>{const c=[poly.reduce((n,q)=>n+q[0],0)/poly.length,poly.reduce((n,q)=>n+q[1],0)/poly.length],e=6;return Det.hypot(ground.height([c[0]+e,c[1]])-ground.height([c[0]-e,c[1]]),ground.height([c[0],c[1]+e])-ground.height([c[0],c[1]-e]))/(2*e)>1/7;};
 // Grow connected farm lanes out of existing approaches. Near-town smallholdings
 // transition to larger rural strips; low suitability increases land demand.
 for(let trial=0;trial<14000&&farmTarget>0&&roadNetwork.length>0&&fields<1000&&farmedArea<drawnBudget;trial++){
  const parent=choose(roadNetwork),segment=Math.floor(decor()*(parent.points.length-1)),a=parent.points[segment],z=parent.points[segment+1],t=decor(),join=[a[0]+(z[0]-a[0])*t,a[1]+(z[1]-a[1])*t];
  if(inside(join,wallBoundary)||townZones.some(zone=>inside(join,zone)))continue;
  if((parent.gen||0)>=3)continue;
  const reachShare=(Det.hypot(...join)-radius)/Math.max(1,half-radius);
  if(decor()>1.25-reachShare*(parent.gen?.9:.7))continue;
  // Three belts of farmland out from the town: gardens and orchards at its edge, the
  // open field's long strips beyond, and further out enclosed fields of every shape, with
  // pasture among them. Before, one pattern of strips ran out in every direction.
  // Measured from the built edge, not the sheet's middle: round a town drawn out along a
  // shore, a belt at 1.4 radii from the middle was a sprawl of garden closes the size of
  // the town itself.
  const fromTown=edgeDistance(join),infield=fromTown<(village?50:Math.max(60,Math.min(110,radius*.18))),enclosed=fromTown>Math.max(220,radius*.9);
  const scale=Math.min(farmScale*1.5,Math.max(1,(Det.hypot(...join)-radius*.9)/80)),heading=Det.atan2(z[1]-a[1],z[0]-a[0])+(decor()<.5?-1:1)*(Math.PI/2+(decor()-.5)*.28),c=Det.cos(heading),sn=Det.sin(heading),origin=[join[0]+c*12,join[1]+sn*12],at=(x,y)=>[round(origin[0]+x*c-y*sn),round(origin[1]+x*sn+y*c)],length=(55+decor()*40)*scale,end=at(length,0),approach=corridor(join,origin,5),spine=corridor(origin,end,5);
  if(!within(spine)||!within(approach)||blocked(approach)||blocked(spine))continue;
  const access=street([join.map(round),origin.map(round),end],{width:3,class:'farm-access',source_road:parent.id}),group={id:'farm:'+trial,access:access.id,plots:[]};let accepted=0;
  for(const side of [-1,1])for(let along=10;along<length-12&&farmedArea<drawnBudget;){
   // Near the town, closes and gardens; further out, the long strips of an open field
   // laid side by side in furlongs off the lane.
   const w=infield?(13+decor()*10)*scale:enclosed?(30+decor()*34)*scale:(9+decor()*7)*scale,depth=infield?(19+decor()*17)*scale:enclosed?(34+decor()*40)*scale:(40+decor()*34)*scale,offset=7,skew=(decor()-.5)*(infield?5:enclosed?16:3)*scale;
   // An enclosure's hedges wander: its corners are pulled about by up to a fifth of its size.
   const jig=()=>enclosed?(decor()-.5)*.4:0,jw=jig()*w,jd=jig()*depth,jd2=jig()*depth;
   const local=enclosed
    ?[[along,side*offset],[along+w*.55+jw,side*(offset+jd*.3)],[along+w,side*(offset+2)],[along+w+jw*.5,side*(offset+depth*.6+jd)],[along+w*.7,side*(offset+depth+jd2)],[along+skew,side*(offset+depth*.9)],[along-3,side*(offset+depth*.45+jd*.5)]]
    :[[along,side*offset],[along+w-(infield?3:1),side*(offset+1)],[along+w,side*(offset+depth-(infield?5:2))],[along+w-(infield?5:1.5),side*(offset+depth)],[along+skew,side*(offset+depth-(infield?2:1))],[along-(infield?2:.5),side*(offset+(infield?8:4))]];
   const poly=local.map(([x,y])=>at(x,y));along+=w+(infield?4:enclosed?3:1.2);if(!within(poly)||poly.some(p=>inside(p,wallBoundary))||overlaps(poly,wallBoundary)||townZones.some(zone=>overlaps(poly,zone))||onFloodplain(poly)||tooSteep(poly)||!sceneryClear(poly))continue;
   const candidates=recipe.worldContext?.design?.crop_candidates||[],crop=candidates.length?candidates[fields%candidates.length]:null;
   // Gardens and orchards by the town, corn in the open field, and a mix of corn, pasture
   // and fallow in the closes beyond.
   const cropAsset=crop?(/fruit|tree|oil/i.test(crop)?'orchard':/pulse|vegetable|root/i.test(crop)?'vegetables':'grain'):'grain';
   const asset=infield?(fields%3===0?'orchard':fields%3===1?'vegetables':cropAsset):enclosed?['pasture',cropAsset,'pasture','fallow',cropAsset][fields%5]:(fields%7===3?'vegetables':cropAsset);
   reserve(poly);const field=area('field',poly,{angle:heading,asset,detailSeed:Math.floor(decor()*2147483647),farm_id:group.id,access_road:access.id,crop_candidate:crop,crop_candidates:candidates,fallow:Number.isFinite(recipe.worldContext?.design?.season_temperature_c)&&recipe.worldContext.design.season_temperature_c<0,notes:crop?'Design crop candidate from regional tradition: '+crop:'Illustrative agricultural land; adjust the land budget to suit your setting.'});
   // A hedge along the field's far end; strips of one furlong share their long sides.
   path('shrub',infield?poly.slice(1):enclosed?[...poly,poly[0]]:poly.slice(2,5),{width:infield||enclosed?1.2:.9,role:'field-boundary',near:field.id,farm_id:group.id});group.plots.push(field.id);fields++;accepted++;farmedArea+=polygonArea(poly);
  }
  if(!accepted){roads.pop();objects.splice(objects.indexOf(access),1);continue;}
  roads.at(-1).gen=(parent.gen||0)+1;roadNetwork.push(roads.at(-1));
  for(const [index,asset] of ['cottage','longhouse'].entries())for(const side of [-1,1]){
   const p=at(2+index*18,side*17),poly=ring(p[0],p[1],index?14:10,index?18:13,heading);
   if(!within(poly)||!sceneryClear(poly))continue;reserve(poly);area('house',poly,{angle:heading,asset,farm_id:group.id,role:index?'barn':'farmhouse',access_road:access.id});farming.buildings++;break;
  }
  farming.groups.push(group);
 }
 farming.plots=fields;
 const agriculture=agricultureReport(recipe,objects);
 // Not a failure: the sheet deliberately draws the near fields and reports the rest.
 if(!agriculture.target_met)warnings.push(note('This sheet draws {drawn} ha of the {needed} ha annual land budget. The remaining fields lie beyond the map edge. Raise countryside depth to draw more of them.',{drawn:deviceNumber(Math.round(agriculture.drawn_hectares)),needed:deviceNumber(Math.round(agriculture.required_hectares))}));

 const biome=land.biome;
 const species=({desert:['acacia','acacia','palm','deadtree'],tundra:['pine','pine','birch','cypress'],tropical:['palm','palm','oak','willow'],coastal:['pine','palm','oak','poplar'],steppe:['acacia','birch','poplar']})[biome]||['oak','oak','birch','pine','willow','poplar'];
 // Editable woodland parcels carry dense canopy texture at every map size.
 // Clearing follows farms, water and lanes; regional canopy is an influence,
 // not a claim to reproduce the exact local forest boundary.
 let woodlands=0;
 // Woodland is a land-cover layer. Clearings and cultivated parcels are drawn
 // over it, so connected forest can surround fields instead of isolated dots.
 // Woods stand beyond the fields: a wood whose middle falls in the town's clearing or
 // its infield is not planted, so the forest closes in only where the farmland gives out.
 for(let i=0;i<Math.ceil(land.forest*65);i++){
  const x=(decor()-.5)*half*2,y=(decor()-.5)*half*2,size=half*(.12+decor()*.22),phase=decor()*6;
  if(town&&Det.hypot(x,y)<radius*1.5+size*.5)continue;
  const poly=Array.from({length:48},(_,j)=>{const t=j*Math.PI/24,f=1+.13*Det.sin(t*3+phase)+.07*Det.cos(t*7-phase);return [round(Math.max(-half,Math.min(half,x+Det.cos(t)*size*f))),round(Math.max(-half,Math.min(half,y+Det.sin(t)*size*f*.8)))];});
  area('woodland',poly,{asset:choose(species),biome,name:biome+' woodland',role:'land-cover',notes:'Regional canopy-inspired extent. Town clearings, fields, water and roads take precedence over this underlying cover.'});woodlands++;
 }
 for(const [k,line] of (town?townOutlines:[outline]).entries())area('meadow',town?about(line,1.23).map(p=>p.map(round)):line.map(([x,y])=>[x*1.23,y*1.23]),{name:k?'Settlement clearing across the water':'Settlement clearing',role:'town-clearing',notes:'Cleared land around the settlement. Reshape this area to change the forest edge.'});
 // Trees in the gardens of the town, and outside it in copses and along the hedges
 // rather than sprinkled evenly over the fields like seed.
 // Copses: small woods in the ground the fields left, between the lanes.
 if(town){let copses=0;
  for(let i=0;i<60&&copses<Math.round(6+land.forest*10);i++){
   const a=decor()*Math.PI*2,r=radius*(1.2+decor()*.9),cx=Det.cos(a)*r,cy=Det.sin(a)*r,size=Math.max(14,radius*(.05+decor()*.07)),phase=decor()*6;
   const poly=Array.from({length:24},(_,j)=>{const t=j/24*Math.PI*2,f=1+.16*Det.sin(t*3+phase)+.08*Det.cos(t*5-phase);return [round(cx+Det.cos(t)*size*f),round(cy+Det.sin(t)*size*f*.75)];});
   if(!within(poly)||!sceneryClear(poly))continue;
   reserve(poly);area('woodland',poly,{asset:choose(species),biome,name:'Copse',role:'copse',notes:'A small wood in the open ground between the fields.'});woodlands++;copses++;
  }
 }
 // Trees in the gardens and greens of the town; the countryside has its copses.
 const treeTarget=Math.min(2000,Math.ceil(radius*(land.forest*(town?.8:2.5)+.1)));let trees=0;
 for(let i=0;i<Math.max(1800,treeTarget*12)&&trees<treeTarget;i++){
  const inner=!!town||i%3===0,a=decor()*Math.PI*2,r=radius*Math.sqrt(decor())*(inner?1:1.9),x=Det.cos(a)*r,y=Det.sin(a)*r,size=town?2.5+decor()*3:4+decor()*6;
  if(town&&(!inner||!townOutlines.some(line=>inside([x,y],line))))continue;
  if(!within(ring(x,y,size*2,size*2)))continue;
  if(decorate('tree',ring(x,y,size*2,size*2),{asset:choose(species),angle:decor()*Math.PI*2,variant:Math.floor(decor()*3),grove:inner?'village-green':'outskirts'}))trees++;
 }
 const props=['cart','barrels','crates','bench','haystack','rock','garden','shrub',
  'woodpile','fence','pen','beehives','signpost','shrine','grindstone','midden','stocks'];
 const homes=objects.filter(f=>['house','shanty'].includes(f.properties.kind)),farms=objects.filter(f=>f.properties.kind==='field'),civic=objects.filter(f=>['market','hall','temple'].includes(f.properties.kind));
 const propTarget=village?36:Math.min(360,60+Math.round(Math.sqrt(b.population)*.9));let scenery=0,misses=0;
 for(let i=0;i<propTarget*24&&scenery<propTarget;i++,misses++){
  const kind=props[scenery%props.length],pool=kind==='haystack'?farms:kind==='bench'?civic:homes;
  // A kind with no room anywhere near its hosts is passed over, so the rest are laid:
  // a street village squeezed by its shore had no room for a bench by its church, and
  // every later kind (hay, gardens, woodpiles) waited on it.
  if(!pool.length||misses>80){scenery++;misses=-1;continue;}
  const anchor=choose(pool),pts=anchor.geometry.coordinates[0].slice(0,-1),xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]),cx=(Math.min(...xs)+Math.max(...xs))/2,cy=(Math.min(...ys)+Math.max(...ys))/2;
  const size=kind==='garden'?8:kind==='shrub'||kind==='rock'?5:3;
  const a=Number.isFinite(anchor.properties.angle)?anchor.properties.angle:0,side=decor()<.5?-1:1;
  // Put useful objects beside their host: supplies by houses, seats by civic sites,
  // and hay beside fields. Ground and lane clearance still decide whether they fit.
  const local=pts.map(([x,y])=>[(x-cx)*Det.cos(a)+(y-cy)*Det.sin(a),-(x-cx)*Det.sin(a)+(y-cy)*Det.cos(a)]);
  const w=Math.max(...local.map(p=>p[0]))-Math.min(...local.map(p=>p[0])),h=Math.max(...local.map(p=>p[1]))-Math.min(...local.map(p=>p[1]));
  const u=side*(w/2+size/2+3+decor()*4),v=(decor()-.5)*h,x=cx+u*Det.cos(a)-v*Det.sin(a),y=cy+u*Det.sin(a)+v*Det.cos(a);
  if(decorate(kind,ring(x,y,size,size,a),{asset:kind,angle:a,near:anchor.id,variant:Math.floor(decor()*3)})){scenery++;misses=-1;}
 }

 if(townWalls){
  // A wall is a controlled perimeter, so only routes worth guarding get a gate; minor
  // lanes simply stop at it. Without this a long wall crossed by every back lane grew
  // dozens of gatehouses, which is neither defensible nor how a town was built. The wall
  // is broken only at its gates: it no longer stops short of every street that met it.
  const gateRank={royal:0,main:1,market:2,town:3};
  const gateBudget=Math.max(2,Math.min(10,Math.round(2+Det.log10(Math.max(10,b.population))*1.8)));
  const size=village?4:6,crossingsAt=[];
  for(let i=0;i<wallBoundary.length;i++){
   const a=wallBoundary[i],z=wallBoundary[(i+1)%wallBoundary.length],dx=z[0]-a[0],dy=z[1]-a[1],length=Det.hypot(dx,dy);if(length<1e-6)continue;
   for(const road of roads){
    if(!(road.class in gateRank))continue;
    for(let j=1;j<road.points.length;j++){
     const p=road.points[j-1],q=road.points[j],rx=q[0]-p[0],ry=q[1]-p[1],den=dx*ry-dy*rx;if(Math.abs(den)<1e-8)continue;
     const t=((p[0]-a[0])*ry-(p[1]-a[1])*rx)/den,u=((p[0]-a[0])*dy-(p[1]-a[1])*dx)/den;
     if(t<0||t>1||u<0||u>1)continue;
     const centre=[a[0]+t*dx,a[1]+t*dy];if(wet(centre)||castleFoot&&inside(centre,castleFoot))continue;
     // Approach roads first, then the main streets, then quays (a water gate).
     crossingsAt.push({i,t,centre,width:Math.max(12,road.width+4),heading:Det.atan2(dy,dx),length,rank:(road.role==='approach'||road.bearing_deg!==undefined?0:10)+gateRank[road.class]+(road.role==='quay'?5:0)});
    }
   }
  }
  crossingsAt.sort((p,q)=>p.rank-q.rank||p.i-q.i||p.t-q.t);
  const gates=[];
  for(const c of crossingsAt){
   if(gates.length>=gateBudget)break;
   if(gates.some(g=>Det.hypot(g.centre[0]-c.centre[0],g.centre[1]-c.centre[1])<Math.max(c.width*1.5,30)))continue;
   gates.push(c);area('gate',ring(c.centre[0],c.centre[1],c.width,7,c.heading));
  }
  // A bridge that carries a road over the river into the walls enters by a gate of its
  // own, a tower on the town end of the bridge, as at Monmouth or Prague. The wall stops
  // at the water there, so the road from the far bank never crossed it, and a town walled
  // on one bank with its roads arriving across the river had only one land gate.
  for(const deck of bridgeDecks){
   const [p,q]=deck.points,inP=inside(p,wallBoundary),inQ=inside(q,wallBoundary);
   if(inP===inQ)continue;
   const end=inP?p:q,other=inP?q:p,length=Det.hypot(other[0]-end[0],other[1]-end[1]);
   if(length<8)continue;
   const u=[(other[0]-end[0])/length,(other[1]-end[1])/length],width=Math.max(12,(deck.road?.width||6)+4);
   const centre=[end[0]+u[0]*3.5,end[1]+u[1]*3.5];
   if(gates.some(g=>Det.hypot(g.centre[0]-centre[0],g.centre[1]-centre[1])<Math.max(width*1.5,30)))continue;
   gates.push({i:-1,t:0,centre,width,heading:Det.atan2(u[1],u[0])+Math.PI/2});
   area('gate',ring(centre[0],centre[1],width,7,Det.atan2(u[1],u[0])+Math.PI/2),{role:'bridge-gate',name:'Bridge gate'});
  }
  const pieces=[];
  for(let i=0;i<wallBoundary.length;i++){
   const a=wallBoundary[i],z=wallBoundary[(i+1)%wallBoundary.length],dx=z[0]-a[0],dy=z[1]-a[1],length=Det.hypot(dx,dy);if(length<1e-6)continue;
   const cuts=gates.filter(g=>g.i===i).map(g=>[Math.max(0,g.t-g.width/2/length),Math.min(1,g.t+g.width/2/length)]).sort((p,q)=>p[0]-q[0]);
   let from=0;const at=t=>[round(a[0]+dx*t),round(a[1]+dy*t)];
   // A castle on the line of the town wall is that stretch of it: the wall stops at its ditch.
   const run=(t0,t1)=>{if(t1<=t0+.001)return;for(const points of partitionPathByPolygons([at(t0),at(t1)],castleFoot?[...waters,castleFoot]:waters).dry)if(pathLength(points)>.5)pieces.push(points.map(p=>p.map(round)));};
   for(const [c0,c1] of cuts){run(from,c0);from=Math.max(from,c1);}
   run(from,1);
  }
  // Consecutive runs that meet end to end are one stretch of wall.
  const stretches=[];
  for(const piece of pieces){const last=stretches.at(-1);if(last&&Det.hypot(last.at(-1)[0]-piece[0][0],last.at(-1)[1]-piece[0][1])<.01)last.push(...piece.slice(1));else stretches.push(piece.slice());}
  if(stretches.length>1){const first=stretches[0],last=stretches.at(-1);if(Det.hypot(last.at(-1)[0]-first[0][0],last.at(-1)[1]-first[0][1])<.01){stretches[0]=[...last,...first.slice(1)];stretches.pop();}}
  const onWater=q=>waters.some(w=>w.some((p,k)=>distance(q,p,w[(k+1)%w.length])<.6));
  const clear=q=>!roads.some(road=>road.points.some((r,j)=>j&&distance(q,road.points[j-1],r)<size+road.width/2+.5));
  for(const stretch of stretches){
   // A stub of wall left between two gates is not worth drawing; one that closes the gap
   // between a gate and the water is, however short.
   if(pathLength(stretch)<Math.max(10,size*2.5)&&!onWater(stretch[0])&&!onWater(stretch.at(-1)))continue;
   path('wall',stretch,{width:village?3:5});
   // Where the wall meets the water it ends in a tower standing in the shallows.
   for(const [end,next] of [[stretch[0],stretch[1]],[stretch.at(-1),stretch.at(-2)]]){
    if(!onWater(end))continue;
    // Out into the stream until it stands clear of the quay and the bridge.
    // A tower in the stream may stand beside the quay (it is the quay's own end of the
    // wall); only a bridge or a street keeps it off.
    const clearOfStreets=q=>!roads.some(road=>road.role!=='quay'&&road.points.some((r,j)=>j&&distance(q,road.points[j-1],r)<size+road.width/2+.5));
    const d=Det.hypot(end[0]-next[0],end[1]-next[1])||1,out=k=>[end[0]+(end[0]-next[0])/d*size*k,end[1]+(end[1]-next[1])/d*size*k],q=[.7,1.2,1.8,2.5].map(out).find(clear)||[.7,1.2,1.8,2.5,3.4].map(out).find(clearOfStreets);
    if(q)area('tower',circle(q[0],q[1],size,8),{role:'bank-tower',name:'Water tower'});
   }
  }
  const every=Math.max(1,Math.round(wallBoundary.length/14));
  for(let i=0;i<wallBoundary.length;i+=every){
   const a=wallBoundary[i],z=wallBoundary[(i+1)%wallBoundary.length],prior=wallBoundary[(i-1+wallBoundary.length)%wallBoundary.length];
   if(wet(a))continue;
   // A tower stands on the wall beside a road, never on it: where a lane, a farm track
   // or a street passes the corner, the tower moves along the wall until it is clear.
   let at=null;
   for(let d=0;d<=60;d+=4)for(const [from,to] of d?[[a,z],[a,prior]]:[[a,a]]){if(at)break;const len=Det.hypot(to[0]-from[0],to[1]-from[1]);if(d&&d>len/2)continue;const q=d?[from[0]+(to[0]-from[0])*d/len,from[1]+(to[1]-from[1])*d/len]:a;if(!wet(q)&&clear(q)&&!gates.some(g=>Det.hypot(g.centre[0]-q[0],g.centre[1]-q[1])<g.width/2+size+1))at=q;}
   if(at&&!(castleFoot&&inside(at,offsetConvex(castleFoot,size))))area('tower',circle(at[0],at[1],size,8));
  }
 }

 // A port's harbour works on its own waterfront (cartovox-settlement-site.js): piers
 // square to the quay nearest the market, boats alongside, and a breakwater across the
 // harbour mouth with a light at its head.
 // A village by a lake or the sea, port or not, has its landing: one stage and its boats.
 const harbourQuays=(b.port||village)&&town&&site&&site.kind!=='river'?town.shore||[]:[];
 const harbour=harbourQuays.length?harbourWorks(harbourQuays,{wet,size:village&&!b.port?'landing':b.harbourSize||'small',seed:recipe.seed,
  toward:(town.anchors.find(a=>a.kind==='market'||a.kind==='quay'||a.kind==='green')||{pt:[0,0]}).pt,
  clear:poly=>!claimed(poly)&&!roads.some(road=>road.role!=='quay'&&road.points.some((q,j)=>j&&(poly.some((p,k)=>segmentsMeet(p,poly[(k+1)%poly.length],road.points[j-1],q))||poly.some(p=>distance(p,road.points[j-1],q)<road.width/2+.5))))}):null;
 if(harbour&&harbour.piers.length){
  for(const [index,pier] of harbour.piers.entries()){reserve(pier);area('dock',pier,b.port?{asset:'jetty',role:'pier',name:`Pier ${index+1}`,notes:'A timber pier run out square to the quay, where boats load and unload.'}
   :{asset:'jetty',role:'landing',name:'Landing',notes:'The village landing: a short timber stage run out from the strand, where its boats tie up.'});}
  for(const boat of harbour.boats){reserve(boat.ring);area('boat',boat.ring,{asset:'boat',angle:boat.angle,role:'moored-boat'});}
  if(harbour.breakwater){path('breakwater',harbour.breakwater,{width:b.harbourSize==='large'?10:8,role:'breakwater',name:'Breakwater',notes:'A stone mole sheltering the harbour, with an entrance left at its end.'});
   area('tower',circle(harbour.head[0],harbour.head[1],b.harbourSize==='large'?5:4,10),{role:'harbour-light',name:'Harbour light'});}
 }else if(b.port&&!castleOnly){let built=0;for(const polygon of waters){for(let i=0;i<polygon.length&&built<(b.harbourSize==='large'?6:3);i++){const a=polygon[i],z=polygon[(i+1)%polygon.length],mid=[(a[0]+z[0])/2,(a[1]+z[1])/2];if(Det.hypot(...mid)>radius*1.3)continue;area('dock',ring(mid[0],mid[1],b.harbourSize==='large'?40:24,7,Det.atan2(z[1]-a[1],z[0]-a[0])+Math.PI/2));built++;}}if(!built)warnings.push(note('The requested port has no usable shoreline near the settlement.'));}
 // Ordinary streets render beneath water. Only a limited, spaced set of complete
 // bank-to-bank river crossings receive bridge decks above it.
 const bridgeLimit=village?1:b.population>=10000?4:b.population>=3000?3:2;
 const barRings=localWater.bars.map(bar=>bar.points);
 // A planned town's bridges are the ones its plan built; only a town without a site
 // plan (the classic planner, or water an author drew) picks crossings from its streets.
 const crossings=bridgeDecks.length?bridgeDecks:selectBridgeCrossings(roads.filter(road=>road.role!=='bridge'),riverWaters,{limit:bridgeLimit,minSeparation:Math.max(35,radius*.2),bars:barRings});
 for(const [index,crossing] of crossings.entries()){
  const span=Math.round(pathLength(crossing.points));
  const props={width:crossing.road.width+3,class:'river-crossing',role:'planned-river-crossing',source_road:crossing.road.id,name:crossings.length>1?`River bridge ${index+1}`:'River bridge',span_m:span,
   notes:bridgeDecks.length?'Set square to the flow at a narrow reach, from the quay on one bank to the quay on the other; its abutments stand on the quays.':'A street carried across the water.'};
  const onBars=barRings.length?partitionPathByPolygons(crossing.points,barRings):null;
  if(!onBars?.wet.length){path('bridge',crossing.points.map(p=>p.map(round)),props);continue;}
  // Over a braided river a bridge hops from bar to bar: a span over each thread of
  // water, a causeway across each bar between them.
  let piece=0;
  for(const section of onBars.sections){
   if(pathLength(section.points)<.5)continue;
   const pts=section.points.map(p=>p.map(round));
   if(section.wet)path('bridge',pts,{...props,width:crossing.road.width+1,role:'causeway'});
   else path('bridge',pts,{...props,span:++piece});
  }
 }
 // Bread and water (cartovox-settlement-food.js): granaries for the town's reserve,
 // mills to grind it, and in a dry land channels from its water to its farms. Last
 // and from their own stream, so every feature above keeps its place and identity.
 const food=foodPlan(recipe,{village}),foodRng=random(recipe.seed^0x2f00d5);
 const shuffled=list=>{const out=list.slice();for(let i=out.length-1;i>0;i--){const j=Math.floor(foodRng()*(i+1));[out[i],out[j]]=[out[j],out[i]];}return out;};
 const spaced=(candidates,count,gap,build)=>{const taken=[];for(const spot of candidates){if(taken.length>=count)break;if(taken.some(q=>Det.hypot(q[0]-spot.at[0],q[1]-spot.at[1])<gap))continue;if(build(spot))taken.push(spot.at);}return taken.length;};
 const fits=poly=>within(poly)&&!poly.some(q=>wet(q))&&sceneryClear(poly);
 let granaries=0,mills=0,channels=0;
 if(food.granaries){
  // Where the carts come in: beside a road at the town's edge, the main roads first.
  // Set back at most 11 m, so a granary with a yard in front still counts as reached
  // from its road (the navigability check allows 12 m, and 12 sat on that line).
  const [w,d]=food.granarySize==='great'?[30,14]:[14,10],main=[],other=[];
  for(const road of roads){
   if(road.class==='lane'||road.role==='quay'||road.role==='bridge')continue;
   for(let j=1;j<road.points.length;j++){const a=road.points[j-1],z=road.points[j],heading=Det.atan2(z[1]-a[1],z[0]-a[0]);
    for(const t of [.2,.4,.6,.8]){const x=a[0]+(z[0]-a[0])*t,y=a[1]+(z[1]-a[1])*t,r=Det.hypot(x,y);if(r<radius*.85||r>radius*1.5)continue;
     for(const side of [-1,1])for(const gap of [3,11]){const off=side*(road.width/2+d/2+gap);(['royal','main','town','market'].includes(road.class)?main:other).push({at:[x-Det.sin(heading)*off,y+Det.cos(heading)*off],heading});}}}
  }
  granaries=spaced([...shuffled(main),...shuffled(other)],food.granaries,Math.max(40,w*2),({at,heading})=>{
   const poly=ring(at[0],at[1],w,d,heading);if(!fits(poly))return false;
   reserve(poly);area('granary',poly,{asset:'granary',angle:heading,store_size:food.granarySize,capacity_t:GRANARY_T[food.granarySize],name:`Granary ${granaries+1}`,notes:'Holds part of the town’s grain reserve (an illustrative capacity).'});granaries++;return true;
  });
 }
 if(food.mills){
  if(riverWaters.length){
   // A watermill stands on the bank above or below the town, its wheel in the stream.
   const spots=[];
   for(const poly of riverWaters){const cx=poly.reduce((s,q)=>s+q[0],0)/poly.length,cy=poly.reduce((s,q)=>s+q[1],0)/poly.length;
    for(let i=0;i<poly.length;i++){const a=poly[i],z=poly[(i+1)%poly.length],mid=[(a[0]+z[0])/2,(a[1]+z[1])/2],r=Det.hypot(...mid);if(r<radius*1.05||r>half*.8)continue;
     const len=Det.hypot(z[0]-a[0],z[1]-a[1])||1;let nx=-(z[1]-a[1])/len,ny=(z[0]-a[0])/len;if((mid[0]-cx)*nx+(mid[1]-cy)*ny<0){nx=-nx;ny=-ny;}
     spots.push({at:[mid[0]+nx*7,mid[1]+ny*7],heading:Det.atan2(z[1]-a[1],z[0]-a[0])});}}
   mills=spaced(shuffled(spots),Math.min(food.mills,3),80,({at,heading})=>{const poly=ring(at[0],at[1],12,10,heading);if(!fits(poly))return false;reserve(poly);area('watermill',poly,{asset:'watermill',angle:heading,name:`Watermill ${mills+1}`});mills++;return true;});
  }
  if(!mills){
   // A windmill stands in the open between the town and its fields.
   const spots=[];
   for(let ringIndex=0;ringIndex<4;ringIndex++)for(let k=0;k<36;k++){const a=k/36*Math.PI*2+ringIndex*.09,r=radius*(1.08+ringIndex*.1);spots.push({at:[Det.cos(a)*r,Det.sin(a)*r],heading:0});}
   mills=spaced(shuffled(spots),food.mills,60,({at})=>{const poly=ring(at[0],at[1],11,11,0);if(!fits(poly))return false;reserve(poly);area('windmill',poly,{asset:'windmill',angle:0,name:`Windmill ${mills+1}`});mills++;return true;});
  }
 }
 if(food.dry&&farming.groups.length){
  // A farm near water is watered along its own lane: a channel from the nearest bank
  // runs beside the lane out to its fields. No bank gives more than four, so a pond
  // does not become the hub of a wheel; farms farther off are left to wells and rain.
  const sources=objects.filter(f=>f.properties.kind==='water'&&!['coast','authored'].includes(f.properties.water_kind)).map((f,index)=>({index,points:f.geometry.coordinates[0]}));
  const lanes=new Map(objects.filter(f=>f.properties.kind==='road'&&f.properties.class==='farm-access').map(f=>[f.id,f.geometry.coordinates]));
  // The leat from the bank to the lane is short and crosses no field: a channel is dug
  // where the lane comes down to the water. A reach of a hundred and twenty metres sent
  // straight cyan lines across the strips, three or four of them fanning from one point
  // of the bank.
  const reach=30,served=new Map(),heads=[];
  const fieldRings=objects.filter(f=>f.properties.kind==='field').map(f=>f.geometry.coordinates[0]);
  const crossesField=(a,z)=>fieldRings.some(poly=>inside(z,poly)||poly.slice(1).some((q,j)=>segmentsMeet(a,z,poly[j],q)));
  const through=(a,z)=>distance([0,0],a,z)<radius*1.02||wallBoundary.some((q,j)=>segmentsMeet(a,z,q,wallBoundary[(j+1)%wallBoundary.length]));
  const standing=objects.filter(f=>f.geometry.type==='Polygon'&&['house','shanty','temple','hall','citadel','market','granary','windmill','watermill','dock'].includes(f.properties.kind)).map(f=>f.geometry.coordinates[0]);
  const hitsBuilding=points=>points.slice(1).some((z,i)=>{const a=points[i];return standing.some(poly=>poly.slice(1).some((q,j)=>segmentsMeet(a,z,poly[j],q))||inside(z,poly));});
  for(const group of farming.groups){
   if(channels>=16||!sources.length)break;
   const lane=lanes.get(group.access);if(!lane||lane.length<2)continue;
   // The lane shifted to one side, so the channel runs beside it rather than on it.
   const beside=lane.map((q,i)=>{const a=lane[Math.max(0,i-1)],z=lane[Math.min(lane.length-1,i+1)],len=Det.hypot(z[0]-a[0],z[1]-a[1])||1;return [q[0]-(z[1]-a[1])/len*3.5,q[1]+(z[0]-a[0])/len*3.5];});
   let best=null;
   for(const source of sources){if((served.get(source.index)||0)>=4)continue;for(const q of source.points)beside.forEach((p,i)=>{const dd=Det.hypot(p[0]-q[0],p[1]-q[1]);if(dd<=reach&&(!best||dd<best.dd))best={dd,from:q,i,source};});}
   if(!best||through(best.from,beside[best.i])||crossesField(best.from,beside[best.i])||heads.some(h=>Det.hypot(h[0]-best.from[0],h[1]-best.from[1])<25))continue;
   const onward=best.i<beside.length/2?beside.slice(best.i):beside.slice(0,best.i+1).reverse();
   const points=[best.from,...onward].map(q=>q.map(round));
   if(pathLength(points)<12||hitsBuilding(points))continue;
   path('channel',points,{width:1.6,role:'irrigation',farm_id:group.id,name:'Irrigation channel',notes:'Water led from the nearest river, lake or pond beside this farm’s lane to its fields.'});
   served.set(best.source.index,(served.get(best.source.index)||0)+1);heads.push(best.from);channels++;
  }
 }
 if(food.granaries&&granaries<food.granaries)warnings.push(note('Granaries: {sited} of {wanted} could be sited beside the main roads.',{sited:granaries,wanted:food.granaries}));
 // Public water (cartovox-settlement-conduits.js): fountains in the squares and at
 // street corners, fed downhill by conduits from springs, cisterns, a reservoir or the
 // river, else public wells. Appended after everything else, so no earlier feature moves.
 const network=layWaterNetwork({recipe,village,objects,roads,radius,half,archetype:town?.archetype||null,terrain:ground,fits,inTown:p=>inside(p,buildBoundary),emit:{area,path,reserve,ring},centre:town?[outline.reduce((n,q)=>n+q[0],0)/outline.length,outline.reduce((n,q)=>n+q[1],0)/outline.length]:[0,0]});
 warnings.push(...network.warnings);
 // Terraces (cartovox-settlement-terraces.js): on steep ground a plot is levelled, its
 // house on a terrace of its own, with retaining walls along the contour where one plot
 // stands above the next. Last of all, so nothing above moves for them, and kept off
 // everything built or placed on the plots.
 if(town&&ground.maxSlope>=STEEP_GROUND){
  const terraces=terracePlots(town.lots,ground.height,{houses:onLot});
  if(terraces.walls.length){
   // Everything standing on the plots, grown by 0.3 m: a wall along a house's own side
   // (a party wall on the plot line) is that house's wall, not a terrace wall.
   const grown=ring=>{const pts=ring.slice(0,-1),n=pts.length,sign=Math.sign(pts.reduce((sum,p,i)=>{const q=pts[(i+1)%n];return sum+p[0]*q[1]-q[0]*p[1];},0))||1;
    return pts.map((p,i)=>{const a=pts[(i-1+n)%n],b=pts[(i+1)%n],l1=Det.hypot(p[0]-a[0],p[1]-a[1])||1,l2=Det.hypot(b[0]-p[0],b[1]-p[1])||1;
     const n1=[(p[1]-a[1])/l1*sign,-(p[0]-a[0])/l1*sign],n2=[(b[1]-p[1])/l2*sign,-(b[0]-p[0])/l2*sign],m=[n1[0]+n2[0],n1[1]+n2[1]],ml=Det.hypot(...m)||1,k=.3/Math.max(.5,(m[0]*n1[0]+m[1]*n1[1])/ml);
     return [p[0]+m[0]/ml*k,p[1]+m[1]/ml*k];});};
   const solid=objects.filter(f=>f.geometry.type==='Polygon'&&!['water','aquifer','woodland','meadow','field','plaza','yard','bar'].includes(f.properties.kind)).map(f=>{const r=grown(f.geometry.coordinates[0]),xs=r.map(q=>q[0]),ys=r.map(q=>q[1]);return {r,x0:Math.min(...xs)-1,x1:Math.max(...xs)+1,y0:Math.min(...ys)-1,y1:Math.max(...ys)+1};});
   for(const wall of terraces.walls){
    const xs=wall.points.map(q=>q[0]),ys=wall.points.map(q=>q[1]),x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
    const near=solid.filter(o=>o.x0<=x1&&o.x1>=x0&&o.y0<=y1&&o.y1>=y0).map(o=>o.r);
    for(const piece of near.length?partitionPathByPolygons(wall.points,near).dry:[wall.points]){
     if(pathLength(piece)<1.5)continue;
     path('terrace-wall',piece.map(q=>q.map(round)),{width:.8,role:'retaining-wall',drop_m:wall.drop_m});
    }
   }
  }
  // Each terrace's cut into the hill and the made ground below it, after the walls.
  for(const work of terraces.earthworks)area('terrace',work.ring,{role:work.role,level_m:work.level_m,depth_m:work.depth_m,volume_m3:work.volume_m3,
   name:work.role==='cut'?'Terrace cut':'Terrace fill',notes:work.role==='cut'?'Hillside dug away to the terrace’s level.':'Ground made up to the terrace’s level with the spoil from its cut.'});
 }
 // Storm water the drains cannot carry (cartovox-settlement-overflow.js), where the world
 // puts the town on built ground: along the streets to the river, the culvert or the
 // sheet's edge. Last of all, so nothing above moves for it.
 const overflow=layOverflow({recipe,objects,roads,terrain:ground,half,inTown:p=>inside(p,buildBoundary),
  townAreaM2:Math.abs(buildBoundary.reduce((s,p,i)=>{const q=buildBoundary[(i+1)%buildBoundary.length];return s+p[0]*q[1]-q[0]*p[1];},0))/2,
  centre:town?[outline.reduce((n,q)=>n+q[0],0)/outline.length,outline.reduce((n,q)=>n+q[1],0)/outline.length]:[0,0],emit:{path}});
 // The local water/props pass must also respect the fixed road corridor. Keep ground
 // cover semantics, but refuse water laid over a lock rather than moving the street.
 if(lockedStreets.length){
  const waterHits=objects.filter(f=>f.properties.kind==='water'&&f.geometry.type==='Polygon'&&!avoidsLockedStreets(f.geometry.coordinates[0],lockedStreets));
  if(waterHits.length)throw Error(t('Cannot re-plan with locked streets: a generated water body meets a locked street. Change the water inputs or unlock the street first.'));
  const cover=new Set(['aquifer','woodland','meadow','field','water','bar','plaza','yard','terrace']);
  for(let i=objects.length-1;i>=0;i--){const f=objects[i];if(f.geometry.type==='Polygon'&&!cover.has(f.properties.kind)&&!avoidsLockedStreets(f.geometry.coordinates[0],lockedStreets)){if(f.properties.roof)placed--;objects.splice(i,1);}}
 }
 verifyLockedConnections(objects,lockedStreets);
 if(placed<target)warnings.push(note('Building target: {placed} placed out of {target}; {missing} could not fit.',{placed,target,missing:target-placed}));
 const water=waterReport(recipe,objects);
 if(water.status==='no-visible-source')warnings.push(note('No visible water source supports this settlement. Add a river, lake, pond, spring, well or cistern.'));
 if(water.status==='groundwater-capacity-gap')warnings.push(note('Estimated groundwater capacity is below the settlement water-demand assumption.'));
 if(water.groundwater.renewable===false)warnings.push(note('The saved aquifer is fossil or weakly recharged; long-term extraction is at risk.'));
 const foodSupply=foodReport(recipe,objects);
 const metadata={schema_version:1,generator:{id:'cartovox-native',version:VERSION},coordinate_system:'local_metres_y_down',coordinate_units:'metres',generated_at:recipe.geojson?.generatedAt||new Date().toISOString(),layout_shape:shape,boundary_model:town?'emergent-block-hull':(shape==='rectangular'?'planned-perimeter':'district-growth-front'),street_pattern:layout,town:town?townReport(town):null,farming,agriculture,food:foodSupply,water,water_network:waterNetworkReport(recipe,objects,{village}),landscape:{biome,woodland_parcels:woodlands,individual_trees:trees,regional_canopy:land.forest},urban_bounds:town?{x:-town.builtRadius*1.12,y:-town.builtRadius*1.12,width:town.builtRadius*2.24,height:town.builtRadius*2.24}:{x:-radius*1.65,y:-radius*1.65,width:radius*3.3,height:radius*3.3},building_capacity:{target,placed,shortfall:Math.max(0,target-placed)},diagnostics:warnings,cartovox_generator:{version:1,engine_version:VERSION,engine_id:'cartovox-native',recipe}};
 // Steep ground in figures (cartovox-settlement-terraces.js); level ground says nothing.
 const steepGround=terraceReport(objects);if(steepGround)metadata.terraces=steepGround;
 // Built ground's drains in figures; a town elsewhere says nothing.
 if(overflow)metadata.overflow=overflow;
 if(castleInfo)metadata.castle=castleInfo;
 const scene={format:'cartovox-settlement-scene',version:1,name:b.name,seed:recipe.seed,population:b.population,bounds:{x:-half,y:-half,width:half*2,height:half*2},features:objects,recipe};
 const svg=renderScene(scene),geojson={type:'FeatureCollection',metadata,features:objects};
 return {source:{format:'cartovox-settlement-source',version:1,svg,geojson},semantic:scene,diagnostics:{kind:castleOnly?'castle':village?'village':'settlement',version:VERSION,degraded:[],water,metadata,warnings}};
}
/* Where to name a body of water: a point well inside it and away from the sheet's middle
   (where the town is), with the way the shore runs there so the name follows it. */
function waterLabelSpot(poly,bounds,fs){
 const cx=bounds.x+bounds.width/2,cy=bounds.y+bounds.height/2,R=Math.min(bounds.width,bounds.height)/2;
 let best=null;
 for(let i=0;i<poly.length;i+=Math.max(1,Math.floor(poly.length/160))){
  const v=poly[i],r=Det.hypot(v[0]-cx,v[1]-cy);if(r<R*.45||r>R*.85)continue;
  const nx=poly[(i+1)%poly.length],tx=nx[0]-v[0],ty=nx[1]-v[1],tl=Det.hypot(tx,ty)||1;
  // Across the water from this vertex: the nearest vertex of the other bank.
  let across=null,ad=Infinity;
  for(let j=0;j<poly.length;j++){const u=poly[j],d=Det.hypot(u[0]-v[0],u[1]-v[1]);const k=Math.min(Math.abs(i-j),poly.length-Math.abs(i-j));if(k<poly.length/6||d>=ad)continue;const dot=((u[0]-v[0])*tx+(u[1]-v[1])*ty)/(tl*(d||1));if(Math.abs(dot)>.6)continue;ad=d;across=u;}
  if(!across)continue;
  const m=[(v[0]+across[0])/2,(v[1]+across[1])/2];if(!inside(m,poly))continue;
  const score=Math.abs(r-R*.65)-Math.min(ad,fs*8);
  if(!best||score<best.score){let angle=Det.atan2(ty,tx)*180/Math.PI;if(angle>90)angle-=180;if(angle<-90)angle+=180;best={at:m,angle,score};}
 }
 if(best)return best;
 const mean=[poly.reduce((n,q)=>n+q[0],0)/poly.length,poly.reduce((n,q)=>n+q[1],0)/poly.length];
 return inside(mean,poly)?{at:mean,angle:0}:null;
}
/** A scene's limits: what Settlement Studio and Scene Studio hold. The city builder's
    illustrated export of a whole metropolis asks for more (city-sheet.js). */
export const SCENE_LIMITS={features:50000,bytes:48*1024*1024};
export function renderScene(scene,overrides={}){
 const limits={...SCENE_LIMITS,...overrides.limits};
 dict(scene,'Scene');bounded(scene,limits.bytes,'Scene');if(scene.format!=='cartovox-settlement-scene'||scene.version!==1)throw Error(t('Use CartoVox scene geometry v1.'));
 if(!Array.isArray(scene.features)||scene.features.length>limits.features)throw Error(t('A scene supports up to {count} features.',{count:shownNumber(limits.features)}));
 const r=validateRecipe(scene.recipe);if(overrides.palette)r.palette=overrides.palette;if(overrides.skin)r.skin=validateSkin(overrides.skin);
 let primitiveCost=0;for(const feature of scene.features){const glyph=r.skin?.glyphs?.[feature.properties?.kind];if(glyph)primitiveCost+=glyph.reduce((n,shape)=>n+shape.points.length,0);}
 if(primitiveCost>2000000)throw Error(t('Custom artwork is too detailed for this map size. Simplify its polygons or reduce population.'));
 const p=paintFor(r),bounds=dict(scene.bounds,'Bounds');for(const k of ['x','y','width','height'])number(bounds[k],k==='width'||k==='height'?.1:-1e7,1e7,k);
 const style=r.skin?.style||'medieval',symbols=r.svg?.symbols!==false&&r.assetSet!=='schematic',stroke=r.assetSet==='refined'?1.1:.7;
 const points=poly=>poly.map(pt=>pt.map(round).join(',')).join(' '),polygon=(poly,fill,line=p.ink,width=stroke)=>`<polygon points="${points(poly)}" fill="${fill}" stroke="${line}" stroke-width="${width}"/>`;
 const basePaint=p,customDefinitions=[],customPaints=new Map();
 // Roof detail is the largest per-building cost in the SVG, so it scales with how
 // many buildings there are. A 200,000-person city otherwise blows the 48 MiB
 // source cap on shingle courses nobody can see at that zoom.
 const roofCount=scene.features.filter(f=>f.properties&&f.properties.roof).length;
 const roofDetail=roofCount<=2500,roofChimneys=roofCount<=1200,roofSimple=roofCount>9000;
 const detailViewport=overrides.detailViewport;
 if(detailViewport&&(!Array.isArray(detailViewport)||detailViewport.length!==4||!detailViewport.every(Number.isFinite)||detailViewport[2]<=0||detailViewport[3]<=0))throw Error(t('Detail viewport must be a finite positive rectangle.'));
 const inDetail=g=>{
  if(!detailViewport)return false;
  const pts=g.type==='Polygon'?g.coordinates[0]:g.coordinates,xs=pts.map(q=>q[0]),ys=pts.map(q=>q[1]);
  const [x,y,w,h]=detailViewport;
  return Math.max(...xs)>=x-8&&Math.min(...xs)<=x+w+8&&Math.max(...ys)>=y-8&&Math.min(...ys)<=y+h+8;
 };
 const detailBudget=detailViewport?scene.features.filter(f=>f.properties.roof&&inDetail(f.geometry)).length<=2500:false;
 const fieldCount=scene.features.filter(f=>f.properties?.kind==='field').length;
 // A castle's baileys are drawn with its earthworks, under the roads, so its paths show.
 const drawnAs=f=>f.properties?.kind==='yard'&&/bailey$/.test(String(f.properties.role||''))?'motte':f.properties?.kind;
 const pieces=[];const assetIds=new Set(ASSETS.map(a=>a.id));const order=['woodland','meadow','motte','field','channel','aquifer','road','culvert','flood-route','water','moat','railway','bar','plaza','quay','yard','terrace','terrace-wall','market','garden','haystack','rock','shrub','midden','pen','fence','woodpile','beehives','tree','conduit','spring','well','cistern','trough','fountain','cart','barrels','crates','bench','grindstone','stocks','signpost','shrine','boat','jetty','house','shanty','temple','hall','citadel','keep','barracks','stable','kitchen','windmill','watermill','granary','forge','chapel','dock','breakwater','bridge','wall','tower','gatehouse','gate'];
 for(const kind of order){
 // Streets get a darker edge, all of them before any street's surface, so the network
 // reads as one connected thing on every palette (on a desert ground a pale road with
 // no edge vanished) and junctions stay open rather than crossed by their outlines.
 if(kind==='road'){const edge=mix(p.road,p.ink,.42),casing=[];for(const f of scene.features){const props=f.properties||{};if(props.kind!=='road'||props.hidden||f.geometry?.type!=='LineString'||props.class==='farm-access')continue;const w=Number(props.width);if(!Number.isFinite(w)||w<=0||w>100)continue;casing.push(`<polyline points="${points(coordinates(f.geometry.coordinates,2,'Line'))}" fill="none" stroke="${edge}" stroke-width="${round(w+Math.max(1,w*.28))}" stroke-linecap="round" stroke-linejoin="round"/>`);}if(casing.length)pieces.push(`<g data-road-casing="true" opacity=".75">${casing.join('')}</g>`);}
 for(const f of scene.features){if(drawnAs(f)!==kind||f.properties.hidden)continue;const g=f.geometry,props=f.properties,p={...basePaint};for(const [key,value] of Object.entries(props.colors||{})){if(!CATALOG.tokens.includes(key))throw Error(t('Unknown feature colour.'));p[key]=colour(value);}
  const start=pieces.length;try {
  if(g.type==='LineString'){const pts=coordinates(g.coordinates,2,'Line');
   if(kind==='railway'){pieces.push(railSvg(pts,props,p.ink,round));continue;}
   if(kind==='road'&&['royal','cart','pass','causeway','footpath','old'].includes(props.class)){
    const w=number(props.width||4,.1,100,'Line width'),dash={pass:'8 3 2 3',footpath:'1 4',old:'10 6'}[props.class],ink=props.class==='causeway'?mix(p.paper,p.ink,.5):p.road;
    pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${ink}" stroke-width="${w}"${dash?` stroke-dasharray="${dash}"`:''} stroke-linecap="${dash?'butt':'round'}"/>`);
    if(props.class==='royal'||props.class==='causeway')pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${mix(p.paper,p.road,.55)}" stroke-width="${round(w*.45)}"/>`);
    continue;
   }
   const glyph=r.skin?.glyphs?.[kind];
   // A conduit under the street is a broken line of water; an aqueduct over open
   // ground is a stone course carrying it.
   if(kind==='conduit'&&!(symbols&&glyph)){const w=number(props.width||1.6,.1,100,'Line width');
    if(props.role==='aqueduct')pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${mix(p.paper,p.ink,.45)}" stroke-width="${w}" stroke-linecap="butt" stroke-linejoin="round"/>`,`<polyline points="${points(pts)}" fill="none" stroke="${p.water}" stroke-width="${round(w*.4)}" stroke-linecap="butt" stroke-linejoin="round"/>`);
    else pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${p.water}" stroke-width="${w}" stroke-dasharray="${round(w*2.5)} ${round(w*1.5)}" stroke-linecap="butt" stroke-linejoin="round"/>`);
    continue;}
   // A river in its culvert under the streets: a broken line of water. Storm water its
   // drains cannot carry: water along the streets, over their paving.
   if(kind==='culvert'&&!(symbols&&glyph)){const w=number(props.width||3,.1,100,'Line width');pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${mix(p.water,p.ink,.25)}" stroke-width="${w}" stroke-dasharray="${round(w*3)} ${round(w*2)}" stroke-linecap="butt" stroke-linejoin="round"/>`);continue;}
   if(kind==='flood-route'&&!(symbols&&glyph)){const w=number(props.width||2,.1,100,'Line width');pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${p.water}" opacity=".7" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`);continue;}
   // A retaining wall: a stone line with short ticks on its lower side, the way a
   // survey draws a terrace edge.
   if(kind==='terrace-wall'&&!(symbols&&glyph)){const w=number(props.width||.8,.1,100,'Line width');let ticks='';
    for(let i=1;i<pts.length;i++){const a=pts[i-1],z=pts[i],l=Det.hypot(z[0]-a[0],z[1]-a[1]);if(!l)continue;const r=[(z[1]-a[1])/l,-(z[0]-a[0])/l];for(let d=1;d<l;d+=2.5){const q=[a[0]+(z[0]-a[0])*d/l,a[1]+(z[1]-a[1])*d/l];ticks+=`M${round(q[0])} ${round(q[1])}l${round(r[0]*1.3)} ${round(r[1]*1.3)}`;}}
    pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${mix(p.paper,p.ink,.62)}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`);
    if(ticks)pieces.push(`<path d="${ticks}" fill="none" stroke="${mix(p.paper,p.ink,.5)}" stroke-width="${round(w*.55)}"/>`);
    continue;}
   // A moat: water between its banks; a dry ditch: a hollow with its bank's edge ticked.
   if(kind==='moat'&&!(symbols&&glyph)){const w=number(props.width||8,.1,100,'Line width'),line=(ink,width,extra='',cap='round')=>`<polyline points="${points(pts)}" fill="none" stroke="${ink}" stroke-width="${round(width)}" stroke-linecap="${cap}" stroke-linejoin="round"${extra}/>`;
    if(props.wet)pieces.push(`<g data-water-kind="moat">`,line(mix(p.water,p.ink,.32),w+1.4),line(p.water,w),line(mix(p.water,p.paper,.4),Math.max(.3,w*.12),` stroke-dasharray="${round(w*.6)} ${round(w*.9)}" opacity=".7"`),'</g>');
    else pieces.push(line(mix(p.land,p.ink,.4),w+1),line(mix(p.land,p.road,.5),w),line(mix(p.land,p.ink,.3),Math.max(.3,w*.55),` stroke-dasharray=".5 2.2"`,'butt'));
    continue;}
   // A palisade: a line of timber stakes on its bank.
   if(kind==='wall'&&props.role==='palisade'&&!(symbols&&glyph)){const w=number(props.width||1.5,.1,100,'Line width'),wood=mix(p.roof,p.ink,.35);
    pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${p.ink}" stroke-width="${round(w+.8)}" stroke-linejoin="round"/>`,`<polyline points="${points(pts)}" fill="none" stroke="${wood}" stroke-width="${round(w)}" stroke-linejoin="round"/>`,`<polyline points="${points(pts)}" fill="none" stroke="${mix(wood,p.paper,.4)}" stroke-width="${round(w*.8)}" stroke-dasharray="${round(w*.5)} ${round(w*.5)}" stroke-linecap="butt"/>`);
    continue;}
   if(kind==='wall'&&symbols&&!(symbols&&glyph)){pieces.push(wallArtwork(pts,number(props.width||4,.1,100,'Line width'),p));continue;}
   // A drawbridge: a timber deck, its planks across it.
   if(kind==='bridge'&&props.role==='drawbridge'&&!(symbols&&glyph)){const w=number(props.width||4,.1,100,'Line width'),wood=mix(p.road,p.roof,.5);
    pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${p.ink}" stroke-width="${round(w+1.2)}" stroke-linecap="butt"/>`,`<polyline points="${points(pts)}" fill="none" stroke="${wood}" stroke-width="${w}" stroke-linecap="butt"/>`,`<polyline points="${points(pts)}" fill="none" stroke="${mix(wood,p.ink,.35)}" stroke-width="${round(w*.9)}" stroke-dasharray=".35 1.1" stroke-linecap="butt"/>`);
    continue;}
   // A bridge deck: stone parapets either side of a paved way, with the cutwaters of
   // its piers standing out into the stream, rather than one flat coloured line.
   if(kind==='bridge'&&props.role!=='causeway'&&!(symbols&&glyph)){
    const w=number(props.width||6,.1,100,'Line width'),stone=mix(p.paper,p.ink,.38);
    pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${p.ink}" stroke-width="${round(w+1.6)}" stroke-linecap="butt" stroke-linejoin="round"/>`);
    let piers='';
    for(let i=1;i<pts.length;i++){const a=pts[i-1],z=pts[i],l=Det.hypot(z[0]-a[0],z[1]-a[1]);if(l<1)continue;const u=[(z[0]-a[0])/l,(z[1]-a[1])/l],n=[-u[1],u[0]],gap=Math.max(9,Math.min(22,l/4));
     for(let d=gap;d<l-gap*.6;d+=gap){const q=[a[0]+u[0]*d,a[1]+u[1]*d],h=w/2+Math.max(1.2,w*.3);piers+=`M${round(q[0]+n[0]*h-u[0]*1.2)} ${round(q[1]+n[1]*h-u[1]*1.2)}L${round(q[0]+n[0]*(h+1.4))} ${round(q[1]+n[1]*(h+1.4))}L${round(q[0]+n[0]*h+u[0]*1.2)} ${round(q[1]+n[1]*h+u[1]*1.2)}ZM${round(q[0]-n[0]*h-u[0]*1.2)} ${round(q[1]-n[1]*h-u[1]*1.2)}L${round(q[0]-n[0]*(h+1.4))} ${round(q[1]-n[1]*(h+1.4))}L${round(q[0]-n[0]*h+u[0]*1.2)} ${round(q[1]-n[1]*h+u[1]*1.2)}Z`;}}
    if(piers)pieces.push(`<path d="${piers}" fill="${stone}" stroke="${p.ink}" stroke-width=".4"/>`);
    pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${stone}" stroke-width="${round(w+.6)}" stroke-linecap="butt" stroke-linejoin="round"/>`,`<polyline points="${points(pts)}" fill="none" stroke="${mix(p.road,p.paper,.25)}" stroke-width="${round(Math.max(1,w-1.6))}" stroke-linecap="butt" stroke-linejoin="round"/>`);
    continue;}
   // A breakwater: a band of dressed stone with an ink edge.
   if(kind==='breakwater'&&!(symbols&&glyph)){const w=number(props.width||8,.1,100,'Line width');
    pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${p.ink}" stroke-width="${round(w+1.4)}" stroke-linecap="round" stroke-linejoin="round"/>`,`<polyline points="${points(pts)}" fill="none" stroke="${mix(p.paper,p.ink,.3)}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`,`<polyline points="${points(pts)}" fill="none" stroke="${mix(p.paper,p.ink,.45)}" stroke-width="${round(w*.12)}" stroke-dasharray="${round(w*.5)} ${round(w*.35)}"/>`);
    continue;}
   if(symbols&&glyph){const start=pts[0],end=pts[pts.length-1],x=(start[0]+end[0])/2,y=(start[1]+end[1])/2,scale=Math.max(4,Det.hypot(end[0]-start[0],end[1]-start[1]))/64;pieces.push(`<g transform="translate(${round(x)} ${round(y)}) scale(${round(scale)})">`);for(const shape of glyph)pieces.push(polygon(coordinates(shape.points,3,'Glyph'),colour(shape.fill),shape.stroke?colour(shape.stroke):p.ink));pieces.push('</g>');continue;}
pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${kind==='road'||kind==='bridge'&&props.role==='causeway'?p.road:kind==='bridge'?p.roof:kind==='channel'?mix(p.water,p.land,.3):kind==='shrub'?mix(p.land,p.ink,.25):p.ink}" stroke-width="${number(props.width||4,.1,100,'Line width')}" stroke-linecap="round" stroke-linejoin="round"/>`);if(kind==='road')pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${p.ink}" opacity=".15" stroke-width=".5"/>`);
   // A stepped lane: its treads drawn across it, a stair every metre and a half.
   if(kind==='road'&&props.stepped){const w=number(props.width||4,.1,100,'Line width');pieces.push(`<polyline points="${points(pts)}" fill="none" stroke="${p.ink}" opacity=".4" stroke-width="${round(w*.8)}" stroke-dasharray=".3 1.2" stroke-linecap="butt"/>`);}
   continue;}
  if(g.type!=='Polygon')throw Error(t('Unsupported geometry in scene.'));const poly=coordinates(g.coordinates[0],3,'Polygon'),xs=poly.map(q=>q[0]),ys=poly.map(q=>q[1]),cx=(Math.min(...xs)+Math.max(...xs))/2,cy=(Math.min(...ys)+Math.max(...ys))/2;
  // A house glyph covers every dwelling unless the skin names shanty separately.
  // An author replacing the house artwork means dwellings, not one feature kind.
  const glyph=r.skin?.glyphs?.[kind]||(kind==='shanty'?r.skin?.glyphs?.house:undefined);
  if(symbols&&glyph){const scale=Math.max(Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys))/64;pieces.push(`<g transform="translate(${round(cx)} ${round(cy)}) scale(${round(scale)})">`);for(const shape of glyph)pieces.push(polygon(coordinates(shape.points,3,'Glyph'),colour(shape.fill),shape.stroke?colour(shape.stroke):p.ink));pieces.push('</g>');continue;}
  if(kind==='woodland'){
   const asset=['oak','pine','palm','acacia','birch'].includes(props.asset)?props.asset:'oak';
   // A colour override must reach the canopy, not just the backdrop. The previous key
   // ignored props.colors entirely, so a recoloured wood got an identically painted
   // pattern under a new id, and its trees kept the base palette regardless.
   const cover=Object.keys(props.colors||{}).length?{...p,...props.colors}:p;
   pieces.push(polygon(poly,mix(cover.land,cover.ink,.24),mix(cover.land,cover.ink,.32),1.5));
   if(symbols){
    let prefix='cartovox-wood-';
    if(cover!==p){
     const key=JSON.stringify(['woodland',cover]);
     if(!customPaints.has(key)){
      const id='cartovox-cover-'+customPaints.size+'-';
      customPaints.set(key,id);
      // artworkUse appends its own separator, so the prefix carries no trailing dash
      // while the symbol rename does. Getting that backwards yields a double dash.
      const artId=id+'art';
      customDefinitions.push(artworkDefinitions(cover,style,1,ASSETS.filter(a=>['oak','pine','palm','acacia','birch'].includes(a.id))).replaceAll('cartovox-art-',artId+'-'));
      customDefinitions.push(woodlandDefinitions(cover,true,artId).replaceAll('cartovox-wood-',id));
     }
     prefix=customPaints.get(key);
    }
    pieces.push(polygon(poly,'url(#'+prefix+asset+')','none',0));
   }
   continue;
  }
  // A castle's bailey: the trodden ground of its courtyard (an outer ward's half grass),
  // drawn with the castle's earthworks, under its paths.
  if(kind==='motte'&&props.kind==='yard'){pieces.push(polygon(poly,props.role==='inner-bailey'?mix(p.road,p.paper,.5):mix(p.land,p.road,.55),'none',0));continue;}
  // A motte or the rock under a castle: the mound's ground, its slopes hachured from the
  // summit down, drawn in every artwork set (it is how a plan marks an earthwork).
  if(kind==='motte'){
   const crag=props.role==='crag',ring=poly.slice(0,poly.length>3&&poly[0][0]===poly.at(-1)[0]&&poly[0][1]===poly.at(-1)[1]?-1:undefined);
   pieces.push(polygon(ring,crag?mix(p.land,p.road,.35):mix(p.land,p.road,.22),mix(p.land,p.ink,.4),.8));
   let ticks='';const c=[ring.reduce((n,q)=>n+q[0],0)/ring.length,ring.reduce((n,q)=>n+q[1],0)/ring.length];
   for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length],l=Det.hypot(b[0]-a[0],b[1]-a[1]);
    for(let d=0;d<l;d+=crag?3.5:2.6){const q=[a[0]+(b[0]-a[0])*d/l,a[1]+(b[1]-a[1])*d/l],r=Det.hypot(q[0]-c[0],q[1]-c[1])||1,k=crag?(5+((i*7+Math.round(d))%4)*1.5)/r:.5;ticks+=`M${round(q[0])} ${round(q[1])}L${round(q[0]+(c[0]-q[0])*k)} ${round(q[1]+(c[1]-q[1])*k)}`;}}
   pieces.push(`<path d="${ticks}" fill="none" stroke="${mix(p.land,p.ink,.45)}" stroke-width="${crag?.7:.5}" stroke-linecap="round"/>`);
   continue;
  }
  // A passage through a castle's gatehouse: its opening, in shadow.
  if(kind==='gate'&&props.role==='castle-gate'){pieces.push(polygon(poly,mix(p.road,p.ink,.45),'none',0).replace('fill="','opacity=".55" fill="'));continue;}
  if(kind==='aquifer'){pieces.push(`<g data-water-kind="aquifer">${polygon(poly,'url(#cartovox-aquifer-pattern)',mix(p.water,p.ink,.25),.7).replace('/>',' stroke-dasharray="5 4"/>')}</g>`);continue;}
  if(kind==='meadow'&&props.role==='water-meadow'){pieces.push(polygon(poly,mix(p.land,p.water,.13),'none',0));continue;}
  if(kind==='meadow'){pieces.push(polygon(poly,mix(p.land,p.road,.25),mix(p.land,p.ink,.12),.5));continue;}
  if(kind==='yard'&&props.role==='civic-precinct'){
   pieces.push(polygon(poly,mix(p.road,p.paper,.45),mix(p.paper,p.ink,.28),1));
   if(symbols){const id='cartovox-precinct-'+customDefinitions.length;customDefinitions.push(`<clipPath id="${id}">${polygon(poly,'white','none',0)}</clipPath>`);pieces.push(`<g clip-path="url(#${id})">${precinctArtwork(poly,p,r.worldContext?.design?.farm_fraction!==0)}</g>`);}
   continue;
  }
  // A terrace on steep ground: its cut into the hill in shadow, its made ground below
  // pale, each the deeper the more earth was moved.
  if(kind==='terrace'){const k=Math.min(1,Math.max(0,Number(props.depth_m)||0)/3);pieces.push(polygon(poly,props.role==='cut'?mix(p.land,p.ink,.07+.12*k):mix(p.land,p.paper,.2+.26*k),'none',0));continue;}
  // A bar in a braided river: bare gravel, or grown over as an island.
  if(kind==='bar'){pieces.push(polygon(poly,props.bar_kind==='island'?mix(p.land,p.ink,.1):mix(p.road,p.paper,.4),mix(p.water,p.ink,.35),.7));continue;}
  if(kind==='water'){
   const waterKind=String(props.water_kind||'water'),shore=mix(p.water,p.ink,.32),fill=waterKind==='reservoir'?mix(p.water,p.paper,.12):p.water;
   pieces.push(`<g data-water-kind="${escape(waterKind)}">`,polygon(poly,fill,shore,waterKind==='river'?1.1:1.5));
   if(symbols)pieces.push(polygon(poly,'url(#cartovox-water-tooth)','none',0));
   // Ripples on a pond or a lake the sheet shows whole; a lake shore running off the sheet
   // had them drawn about its far-off middle, as broad pale bands across the town.
   if(['lake','pond','reservoir'].includes(waterKind)&&Math.min(...xs)>=bounds.x&&Math.max(...xs)<=bounds.x+bounds.width&&Math.min(...ys)>=bounds.y&&Math.max(...ys)<=bounds.y+bounds.height){const span=Math.min(Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys));for(const offset of [-.18,.08,.32])pieces.push(`<path d="M${round(cx-span*.2)} ${round(cy+span*offset)} Q${round(cx)} ${round(cy+span*(offset-.08))} ${round(cx+span*.2)} ${round(cy+span*offset)}" fill="none" stroke="${mix(p.water,p.paper,.4)}" stroke-width="${round(Math.max(.5,span/70))}" opacity=".65"/>`);}
   if(waterKind==='reservoir')pieces.push(polygon(poly,'none',p.road,2).replace('/>',' stroke-dasharray="4 2"/>'));
   pieces.push('</g>');continue;
  }
  // A pier: a timber deck with its planks across it, drawn at its own size rather than a
  // jetty symbol squeezed into it.
  if(kind==='dock'&&props.role==='pier'&&poly.length>=4&&!(symbols&&glyph)){
   const wood=mix(p.road,p.roof,.45),[a,b,c,d]=poly,len=Det.hypot(b[0]-a[0],b[1]-a[1]);let planks='';
   for(let k=2;k<len-.5;k+=2.2){const t=k/len,q=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t],r2=[d[0]+(c[0]-d[0])*t,d[1]+(c[1]-d[1])*t];planks+=`M${round(q[0])} ${round(q[1])}L${round(r2[0])} ${round(r2[1])}`;}
   pieces.push(polygon(poly,wood,p.ink,.6),`<path d="${planks}" stroke="${mix(wood,p.ink,.35)}" stroke-width=".35" fill="none"/>`);continue;}
  if(kind==='field'&&symbols){pieces.push(polygon(poly,p.land,p.land,8));let prefix='cartovox-art';if(Object.keys(props.colors||{}).length||props.artworkStyle){const key=JSON.stringify(['field',p,props.artworkStyle||style]);if(!customPaints.has(key)){const id='cartovox-custom-'+customPaints.size;customPaints.set(key,id);customDefinitions.push(artworkDefinitions(p,props.artworkStyle||style,1,ASSETS.filter(a=>a.id==='oak')).replaceAll('cartovox-art-',id+'-'));}prefix=customPaints.get(key);}pieces.push(fieldArtwork(poly,props,p,Math.max(1,Math.min(180,30000/Math.max(1,fieldCount))),prefix));continue;}
  const fallback=kind==='house'||kind==='shanty'?['cottage','hipped','workshop','longhouse','courtyard','townhouse'][Math.abs(Math.trunc(props.variant||0))%6]:kind==='tree'?'oak':kind==='field'?'grain':kind;
  const asset=assetIds.has(props.asset)?props.asset:fallback;
  if(symbols&&assetIds.has(asset)){
   // Four-corner footprints preserve each parcel's rotation and aspect ratio.
   // Other imported polygons fit artwork to their bounding box.
   const rectangular=poly.length===5&&poly[0][0]===poly[4][0]&&poly[0][1]===poly[4][1];
   let matrix=rectangular?[(poly[1][0]-poly[0][0])/64,(poly[1][1]-poly[0][1])/64,(poly[3][0]-poly[0][0])/64,(poly[3][1]-poly[0][1])/64,cx,cy]:[(Math.max(...xs)-Math.min(...xs))/64,0,0,(Math.max(...ys)-Math.min(...ys))/64,cx,cy];
   if(kind==='tree'){const size=Math.min(Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys))/64,a=Number.isFinite(props.angle)?props.angle:0;matrix=[Det.cos(a)*size,Det.sin(a)*size,-Det.sin(a)*size,Det.cos(a)*size,cx,cy];}
   pieces.push(`<g data-feature-id="${escape(f.id)}" data-asset="${asset}"${['house','shanty','temple','hall','citadel','keep','barracks','stable','kitchen'].includes(kind)?' data-building-id="'+escape(f.id)+'"':''}>`);
   if(!roofSimple&&['house','shanty','temple','hall','citadel','keep','barracks','stable','kitchen'].includes(kind))pieces.push(polygon(poly.map(([x,y])=>[x+1.8,y+2.5]),p.ink,p.ink,0).replace('fill="','opacity=".16" fill="'));
   // A planned building carries the ranges it was composed from, so its roof is built
   // in the footprint's own frame rather than stamped from a stretched 64x64 drawing.
   if(props.roof&&!props.freeform&&['house','shanty','temple','hall','citadel'].includes(kind)){
    // A per-feature colour override recolours the roof directly; there is no symbol
    // to redefine, because the artwork is constructed rather than stamped.
    const roofPalette=Object.keys(props.colors||{}).length?{...p,...props.colors}:p;
    const close=detailBudget&&inDetail(g),lift=props.landmark?4:['townhouse','craft'].includes(props.ward)?3:1.8;
    const drawn=buildingArtwork(poly,props.roof,props.angle,roofPalette,{style:props.artworkStyle||style,landmark:props.landmark?kind:undefined,detail:roofDetail||close||props.landmark,simple:roofSimple&&!close&&!props.landmark,lift,chimney:(roofChimneys||close)&&(Math.trunc(props.variant||0)%3)===0});
    if(drawn){pieces.push(drawn,'</g>');continue;}
   }
   let prefix='cartovox-art';
   if(Object.keys(props.colors||{}).length||props.artworkStyle){
    const featureStyle=props.artworkStyle||style;if(!CATALOG.artwork.includes(featureStyle))throw Error(t('Unknown artwork style.'));
    const key=JSON.stringify([asset,p,featureStyle]);if(!customPaints.has(key)){const id='cartovox-custom-'+customPaints.size;customPaints.set(key,id);customDefinitions.push(artworkDefinitions(p,featureStyle,1,ASSETS.filter(a=>a.id===asset||asset==='orchard'&&a.id==='oak')).replaceAll('cartovox-art-',id+'-'));}prefix=customPaints.get(key);
   }
   if(props.freeform&&kind!=='tree'){const clip='cartovox-edit-clip-'+customDefinitions.length;customDefinitions.push(`<clipPath id="${clip}">${polygon(poly,'white','none',0)}</clipPath>`);pieces.push(polygon(poly,p.roof),`<g clip-path="url(#${clip})">`,artworkUse(asset,Number.isFinite(props.variant)?Math.trunc(props.variant):0,matrix,prefix),'</g>');}
   else pieces.push(artworkUse(asset,Number.isFinite(props.variant)?Math.trunc(props.variant):0,matrix,prefix));
   pieces.push('</g>');continue;
  }
  if(['well','cart','barrels','crates','bench','haystack','rock','garden','shrub'].includes(kind)){pieces.push(polygon(poly,kind==='garden'||kind==='shrub'?p.land:p.road));continue;}
  if(kind==='field'){pieces.push(polygon(poly,p.land,p.road));continue;}
  if(kind==='tree'){pieces.push(polygon(circle(cx,cy,Math.min(Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys))*.45,12),p.land,p.ink,.3));continue;}
  if(kind==='market'){pieces.push(polygon(poly,p.road));pieces.push(polygon(circle(cx,cy,3,12),p.water));continue;}
  pieces.push(`<g data-building-id="${escape(f.id)}">`);pieces.push(polygon(poly.map(([x,y])=>[x+1.8,y+2.5]),p.ink,p.ink,0).replace('fill="','opacity=".16" fill="'));
  pieces.push(polygon(poly,['tower','gate','citadel','keep','gatehouse'].includes(kind)?p.road:p.roof));
  // Schematic marks for a castle's parts: a keep's inner square and cross, a gatehouse's
  // passage, a barracks' or stable's ranges, the kitchens' hearth.
  if(!symbols&&(props.castle||['keep','barracks','stable','kitchen'].includes(kind))){
   const inset=k=>poly.map(([x,y])=>[cx+(x-cx)*k,cy+(y-cy)*k]),ink=`stroke="${p.ink}" fill="none" stroke-width="${round(stroke*.8)}"`;
   if(kind==='keep'&&poly.length>=4){const q=inset(.62);pieces.push(polygon(q,'none',p.ink,stroke*.8),`<path d="M${points([q[0],q[2]]).replace(' ',' L')} M${points([q[1],q[3]]).replace(' ',' L')}" ${ink}/>`);}
   else if(kind==='gatehouse'&&poly.length>=4){const m=[(poly[0][0]+poly[1][0])/2,(poly[0][1]+poly[1][1])/2],n=[(poly[2][0]+poly[3][0])/2,(poly[2][1]+poly[3][1])/2];pieces.push(`<path d="M${points([m,n]).replace(' ',' L')}" stroke="${p.paper}" stroke-width="${round(stroke*3)}"/>`);}
   else if((kind==='barracks'||kind==='stable')&&poly.length>=4){for(const t of kind==='barracks'?[.3,.5,.7]:[.25,.5,.75]){const a=[poly[0][0]+(poly[3][0]-poly[0][0])*t,poly[0][1]+(poly[3][1]-poly[0][1])*t],z=[poly[1][0]+(poly[2][0]-poly[1][0])*t,poly[1][1]+(poly[2][1]-poly[1][1])*t];pieces.push(`<path d="M${points([a,z]).replace(' ',' L')}" ${ink}${kind==='stable'?' stroke-dasharray="1.5 1"':''}/>`);}}
   else if(kind==='kitchen')pieces.push(`<circle cx="${round(cx)}" cy="${round(cy)}" r="${round(Math.min(Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys))*.22)}" ${ink}/>`);
   else if(kind==='tower')pieces.push(`<circle cx="${round(cx)}" cy="${round(cy)}" r="${round(Math.min(Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys))*.18)}" fill="${p.ink}"/>`);
  }
  if(symbols){
   if(style==='crystal'){pieces.push(polygon([poly[0],poly[1],[cx,cy-5]],p.paper));pieces.push(polygon([poly[1],poly[2],[cx,cy-5]],p.water));}
   else if(style==='technological'){pieces.push(polygon(poly.slice(0,4).map(([x,y])=>[cx+(x-cx)*.65,cy+(y-cy)*.65]),p.water));pieces.push(polygon(circle(cx+2,cy-2,2,8),p.road));}
   else{const a=poly[0],b=poly[1],c=poly[2],d=poly[3],m=[(a[0]+d[0])/2,(a[1]+d[1])/2],n=[(b[0]+c[0])/2,(b[1]+c[1])/2];pieces.push(polygon([a,b,n,m],p.paper,p.ink,.4).replace('fill="','opacity=".25" fill="'));pieces.push(`<path d="M${points([m,n]).replace(' ',' L')}" stroke="${p.ink}" stroke-width=".7"/>`);}
   if(kind==='house'&&style!=='crystal'){
    const variant=props.variant||0;
    if(variant%3===0)pieces.push(polygon(ring(cx+2,cy-2,2.3,3.5,props.angle||0),p.road,p.ink,.3));
    if(variant%3===1)pieces.push(`<circle cx="${round(cx)}" cy="${round(cy)}" r="${style==='technological'?3:1.8}" fill="${p.road}" stroke="${p.ink}" stroke-width=".5"/>`);
    if(variant%3===2)pieces.push(polygon(ring(cx,cy,3,3,props.angle||0),p.land,p.ink,.4));
   }
   if(props.landmark)pieces.push(`<circle cx="${round(cx)}" cy="${round(cy)}" r="2.5" fill="${p.paper}" stroke="${p.ink}"/>`);
  }pieces.push('</g>');
  }finally{
   const chunk=pieces.splice(start);pieces.push(`<g data-map-feature="${escape(f.id)}" opacity="${number(props.opacity??1,0,1,'Opacity')}">`,...chunk);
   if(props.showLabel&&props.name){
    // Labels are sized to the sheet, not fixed at 3.5 m: on a two-kilometre sheet that
    // was a sixth of a pixel per letter at full view. Water is named along its own
    // course, in italic, the way a map names it.
    const pts=g.type==='Polygon'?g.coordinates[0]:g.coordinates,xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);
    const water=kind==='water'&&['river','lake','coast'].includes(props.water_kind);
    const fs=round(Math.max(3.5,Math.min(90,bounds.width*(water?.018:.011))));
    const spot=water&&g.type==='Polygon'?waterLabelSpot(pts.slice(0,-1),bounds,fs):null;
    let x=spot?spot.at[0]:(Math.min(...xs)+Math.max(...xs))/2,y=spot?spot.at[1]:Math.max(...ys)+fs*1.1;
    x=Math.max(bounds.x+fs*3,Math.min(bounds.x+bounds.width-fs*3,x));y=Math.max(bounds.y+fs*1.5,Math.min(bounds.y+bounds.height-fs*.6,y));
    const turn=spot?` transform="rotate(${round(spot.angle)} ${round(x)} ${round(y)})"`:'';
    pieces.push(`<text x="${round(x)}" y="${round(y)}"${turn} text-anchor="middle" dominant-baseline="middle" font-family="Georgia, 'Times New Roman', serif"${water?' font-style="italic" letter-spacing="'+round(fs*.12)+'"':''} font-size="${fs}" fill="${water?mix(p.water,p.ink,.72):p.ink}" stroke="${mix(p.paper,p.land,.3)}" stroke-width="${round(fs*.22)}" stroke-linejoin="round" paint-order="stroke">${escape(String(props.name).slice(0,120))}</text>`);
   }
   pieces.push('</g>');
  }
 }
 }
 const scale=r.village?.pxPerMetre||4;
 const ground=mix(p.paper,p.land,.8),washRng=random(scene.seed^0xabc31),washes=[];
 for(let i=0;i<18;i++){
  const x=bounds.x+washRng()*bounds.width,y=bounds.y+washRng()*bounds.height,rx=bounds.width*(.07+washRng()*.12),ry=rx*(.5+washRng()*.6),phase=washRng()*6;
  const patch=Array.from({length:36},(_,j)=>{const a=j*Math.PI/18,f=1+.09*Det.sin(a*5+phase);return [x+Det.cos(a)*rx*f,y+Det.sin(a)*ry*f];});
  washes.push(polygon(patch,i%3?p.land:p.road,'none',0).replace('fill="','opacity=".08" fill="'));
 }
 // A castle's artwork is defined only when the scene draws one of its buildings.
 const castleArt=scene.features.some(f=>CASTLE_ASSETS.has(f.properties?.asset)||CASTLE_ASSETS.has(f.properties?.kind));
 const sceneAssets=castleArt?ASSETS:ASSETS.filter(a=>!CASTLE_ASSETS.has(a.id));

 return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${bounds.x} ${bounds.y} ${bounds.width} ${bounds.height}" width="${round(bounds.width*scale)}" height="${round(bounds.height*scale)}" data-px-per-metre="${scale}"><title>${escape(scene.name)}</title>${symbols?artworkDefinitions(p,style,r.assetSet==='refined'?1.5:1,sceneAssets):''}<defs><clipPath id="cartovox-ground-clip"><rect x="${bounds.x}" y="${bounds.y}" width="${bounds.width}" height="${bounds.height}"/></clipPath><pattern id="cartovox-aquifer-pattern" patternUnits="userSpaceOnUse" width="12" height="12"><rect width="12" height="12" fill="${mix(p.land,p.water,.18)}" fill-opacity=".28"/><path d="M-3 12 L12 -3 M3 15 L15 3" stroke="${p.water}" stroke-width="1" stroke-opacity=".48"/></pattern>${illustrationDefinitions(p)}${woodlandDefinitions(p,symbols)}${customDefinitions.join('')}</defs><rect data-bg="paper" x="${bounds.x}" y="${bounds.y}" width="${bounds.width}" height="${bounds.height}" fill="${ground}"/><g data-ground-washes="true" clip-path="url(#cartovox-ground-clip)">${washes.join('')}</g><g${r.svg?.clipId?' id="'+escape(r.svg.clipId)+'"':''}>${pieces.join('')}</g></svg>`;
}

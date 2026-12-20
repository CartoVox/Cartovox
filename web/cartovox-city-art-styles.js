/* SPDX-License-Identifier: MIT
 * CartoVox city styles (Delta V15): each style is a palette, a texture set and label
 * typography. Every sink (the canvas tiles, the SVG and PDF exports) reads the same
 * style, so a print matches the screen.
 *
 * City workers receive load as soon as they start. Register the generated
 * copy synchronously, before any imported module can ask for a style.
 */
import './cartovox-look.js';
import catalogue from './looks/catalogue.js';
const looks=globalThis.CartoVoxLook;
looks.register(catalogue);

// Explicit reverse links preserve the World map's town drawing choices even
// when several print looks share a colour ramp.
const townStyles=new Map(catalogue.looks.flatMap(r=>(r.world?.city_for||[]).map(id=>[id,r.id])));
export const cityForWorld=mapStyle=>townStyles.get(mapStyle)||'plan';

/* ---- colour arithmetic ---------------------------------------------------- */
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

export function parseColour(value){
 const text=String(value).trim();
 let m=/^#([\da-f]{3})$/i.exec(text);
 if(m)return [...m[1]].map(c=>parseInt(c+c,16)).concat(1);
 m=/^#([\da-f]{6})$/i.exec(text);
 if(m)return [0,2,4].map(i=>parseInt(m[1].slice(i,i+2),16)).concat(1);
 m=/^rgba?\(([^)]+)\)$/i.exec(text);
 if(m){const p=m[1].split(',').map(Number);return [p[0],p[1],p[2],p.length>3?p[3]:1];}
 throw Error(t('Not a colour: {colour}',{colour:text}));
}
const hex2=v=>Math.round(Math.max(0,Math.min(255,v))).toString(16).padStart(2,'0');
export function hex(rgb){return '#'+hex2(rgb[0])+hex2(rgb[1])+hex2(rgb[2]);}
/** a and b mixed: t = 0 is a, 1 is b. */
export function mix(a,b,t){const p=parseColour(a),q=parseColour(b);return hex([0,1,2].map(i=>p[i]+(q[i]-p[i])*t));}
export function rgba(colour,alpha){const p=parseColour(colour);return `rgba(${p[0]},${p[1]},${p[2]},${+alpha.toFixed(3)})`;}
export const darker=(c,t)=>mix(c,'#000000',t);
export const lighter=(c,t)=>mix(c,'#ffffff',t);

/* ---- roof materials ------------------------------------------------------- */

/** Every roof material the art knows, with the texture its courses are drawn in. A
    chunk's own `buildings.material` value wins when it names one of these. */
export const MATERIALS=['tile','slate','thatch','shingle','lead','copper','plaster','canvas','turf'];
const MATERIAL_TEXTURE={tile:'tile',slate:'slate',thatch:'thatch',shingle:'shingle',lead:'seams',copper:'seams',plaster:'plaster',canvas:'stripes'};

function materialSet(base){
 const out={};
 for(const [name,colour] of Object.entries(base))out[name]={base:colour,shade:darker(colour,.28),line:darker(colour,.55),texture:MATERIAL_TEXTURE[name]};
 return out;
}

/* ---- typography ----------------------------------------------------------- */

/* The faces the styles letter in are the app's own, bundled and loaded into whichever
   context letters the map (loadMapFaces), so one plan letters alike on every system.
   Each style had a system stack (Georgia, Palatino, Helvetica), and Linux has none of
   them: it lettered in whatever stood in. Each family below names its files; the
   stacks after it are only for the moment before the face is ready.
    - Serif, the painted styles' and the night's: Newsreader, a sturdy book face in
      Georgia's place, with its own italic for the water.
    - Capitals, the engraved styles' quarters and titles: Cinzel's inscribed capitals,
      over Newsreader for their streets, in Palatino's place.
    - Sans, the survey's: Archivo, a grotesque in Helvetica's place.
    - Legible, the tabletop's: Atkinson Hyperlegible, clear at a battle map's small sizes.
    - Script, the old map's: Newsreader's italic, a book italic with a pen's slope, as
      its upright (nothing of it is slanted again). It was the chancery hand each system
      carried (Apple Chancery, Lucida Calligraphy, Segoe Script, URW Chancery L). */
export const SCRIPT_FAMILY='CartoVox Script';
const MAP_FACES={
 'CartoVox Serif':[['Newsreader-Variable.woff2','normal','200 800'],['Newsreader-Italic-Variable.woff2','italic','200 800']],
 'CartoVox Capitals':[['Cinzel-Variable.woff2','normal','400 900']],
 'CartoVox Sans':[['Archivo-Variable.woff2','normal','100 900'],['Archivo-Italic-Variable.woff2','italic','100 900']],
 'CartoVox Legible':[['AtkinsonHyperlegible-Regular.woff2','normal','400'],['AtkinsonHyperlegible-Bold.woff2','normal','700'],
  ['AtkinsonHyperlegible-Italic.woff2','italic','400'],['AtkinsonHyperlegible-BoldItalic.woff2','italic','700']],
 [SCRIPT_FAMILY]:[['Newsreader-Italic-Variable.woff2','normal','200 800']],
 // A last face for letters the style faces do not carry: DejaVu subsets made
 // locally from Matplotlib's fonts (see the DejaVu licence beside them).
 'CartoVox Fallback Serif':[['CartoVoxFallbackSerif.woff2','normal','100 900']],
 'CartoVox Fallback Sans':[['CartoVoxFallbackSans.woff2','normal','100 900']],
};
export const FALLBACK_SERIF="'CartoVox Fallback Serif'";
export const FALLBACK_SANS="'CartoVox Fallback Sans'";
const SERIF=`'CartoVox Serif', ${FALLBACK_SERIF}, Georgia, serif`;
/* Faces the town lettering picker offers. Fallbacks stay a last resort, not a choice,
   and nothing is fetched that the app does not already ship. */
export const LABEL_FACES=[
 {id:'serif',name:'CartoVox Serif',family:'CartoVox Serif'},
 {id:'capitals',name:'CartoVox Capitals',family:'CartoVox Capitals'},
 {id:'sans',name:'CartoVox Sans',family:'CartoVox Sans'},
 {id:'legible',name:'CartoVox Legible',family:'CartoVox Legible'},
 {id:'script',name:'CartoVox Script',family:SCRIPT_FAMILY},
];
const LABEL_STACKS={
 'CartoVox Serif':SERIF,
 'CartoVox Capitals':`'CartoVox Capitals', ${SERIF}`,
 'CartoVox Sans':`'CartoVox Sans', ${FALLBACK_SANS}, Helvetica, sans-serif`,
 'CartoVox Legible':`'CartoVox Legible', ${FALLBACK_SANS}, Helvetica, sans-serif`,
 [SCRIPT_FAMILY]:`'${SCRIPT_FAMILY}', ${SERIF}`,
};
/** A bundled face's CSS stack, from its picker id or its family name. Empty when unknown. */
export function faceStack(id){
 const face=LABEL_FACES.find(row=>row.id===id||row.family===id||row.name===id);
 return face?LABEL_STACKS[face.family]:'';
}
/** The bundled families a style letters in, by name. */
export function mapFamilies(styleId){
 const type=styleFor(styleId).type,stacks=[type.family,...Object.values(type).map(role=>role?.family)].filter(Boolean);
 return Object.keys(MAP_FACES).filter(family=>stacks.some(stack=>stack.includes(`'${family}'`)));
}

const loading=new Map(),loaded=new Map();
/* One family's faces into `set`, once per context: true when they are ready. */
function loadFamily(set,family){
 if(loading.has(family))return loading.get(family);
 const job=(async()=>{
  try{
   const faces=[];
   for(const [file,style,weight] of MAP_FACES[family]){
    const response=await fetch(new URL('./vendor/fonts/'+file,import.meta.url));
    if(!response.ok)return false;
    const bytes=await response.arrayBuffer(),face=new FontFace(family,bytes,{style,weight});
    await face.load();
    faces.push({face,style,weight,bytes:new Uint8Array(bytes)});
   }
   for(const {face} of faces)set.add(face);
   loaded.set(family,faces.map(({style,weight,bytes})=>({style,weight,bytes})));
   return true;
  }catch{return false;}
 })();
 loading.set(family,job);
 return job;
}

/** Load the bundled faces a style letters in into this context's fonts (a page's
    document.fonts or a worker's own): a tile worker has no stylesheet to find them in.
    Only the style's own families are fetched, each once. Resolves true once they are
    ready; false where there is no FontFace (Node). */
export function loadMapFaces(styleId){
 const set=globalThis.document?.fonts||globalThis.fonts;
 if(!set||typeof FontFace!=='function'||typeof fetch!=='function')return Promise.resolve(false);
 return Promise.all(mapFamilies(styleId).map(family=>loadFamily(set,family))).then(ready=>ready.every(Boolean));
}
/** Load the bundled faces a town's lettering picker has chosen. Safe to call from a
    worker's message handler: each family is fetched once, and there is no top-level await. */
export function loadLabelFaces(header){
 const set=globalThis.document?.fonts||globalThis.fonts;
 if(!set||typeof FontFace!=='function'||typeof fetch!=='function')return Promise.resolve(false);
 const names=new Set();
 const add=id=>{const face=LABEL_FACES.find(row=>row.id===id||row.family===id);if(face)names.add(face.family);};
 add(header?.author?.lettering?.face);
 for(const edit of Object.values(header?.author?.labels||{}))add(edit?.face);
 if(!names.size)return Promise.resolve(false);
 return Promise.all([...names].map(family=>loadFamily(set,family))).then(ready=>ready.every(Boolean));
}
/** The loaded faces of the families named in `stacks` (font-family lists), as WOFF2
    bytes for an SVG to carry: [{family, style, weight, bytes}]. */
export function mapFaces(stacks){
 const out=[];
 for(const [family,faces] of loaded)if(stacks.some(stack=>String(stack).includes(`'${family}'`)))out.push(...faces.map(face=>({family,...face})));
 return out;
}

function typography(family,ink,halo,{caps=true,italicWater=true,sans=false,script=false,display=null,hue=c=>c}={}){
 // A script face is italic already: nothing of it is slanted again.
 const italic=value=>script?false:value;
 // A display face letters the quarters and the title only (`display`).
 const shown=display?{family:display}:{};
 return {
  family,pdf:sans?'sans':'serif',
  street:{size:11,weight:400,italic:false,fill:ink,halo,haloPx:2.6,tracking:0},
  arterial:{size:12.5,weight:600,italic:false,fill:ink,halo,haloPx:3,tracking:.02},
  district:{size:15,weight:600,italic:false,fill:mix(ink,halo,.15),halo,haloPx:3,tracking:caps?.22:.04,caps,...shown},
  water:{size:13,weight:400,italic:italic(italicWater),fill:mix(ink,hue('#1f5a78'),.55),halo,haloPx:2.4,tracking:.12},
  // A church's or a mill's name: once 10.5 px, as small as a street's lettering in italic.
  landmark:{size:12,weight:500,italic:italic(true),fill:ink,halo,haloPx:2.6,tracking:.01},
  title:{size:30,weight:700,italic:false,fill:ink,tracking:.14,caps,...shown},
  small:{size:11,weight:400,italic:false,fill:ink,tracking:.02},
 };
}

/* ---- the hand-drawn styles ------------------------------------------------ */

function base(id,label,c){
 // The colours every style has, derived where a style does not set them itself: the
 // greens, sands and browns below are the painted styles' own, and a palette that
 // gives its own hue (`c.hue`, derive's) takes them in its colours.
 const h=c.hue||(x=>x);
 const s={id,label,family:c.family||'painted',
  paper:c.paper,land:c.land,countryside:c.countryside||mix(c.land,c.paper,.25),water:c.water,
  waterDeep:c.waterDeep||darker(c.water,.18),waterLight:c.waterLight||lighter(c.water,.35),waterEdge:c.waterEdge||darker(c.water,.38),
  bank:c.bank||mix(c.land,h('#d9c48e'),.55),road:c.road,roof:c.roof,roadEdge:c.roadEdge||darker(c.road,.35),ink:c.ink,
  mass:c.mass||mix(c.roof,c.land,.42),lot:c.lot||mix(c.land,c.paper,.3),block:c.block||mix(c.land,c.road,.35),
  green:c.green||mix(c.land,h('#7f9e55'),.4),tree:c.tree||mix(c.land,h('#4f7a3a'),.62),treeDark:c.treeDark||mix(c.land,h('#2d4a26'),.7),
  shadow:c.shadow||rgba(darker(c.ink,.3),.28),hedge:c.hedge||mix(c.land,h('#47693a'),.55),
  fields:c.fields||[mix(c.land,h('#d8c37a'),.45),mix(c.land,h('#b9b46c'),.35),mix(c.land,h('#9db16a'),.4),mix(c.land,h('#c9b58c'),.4),mix(c.land,h('#8aa860'),.3)],
  wall:c.wall||mix(c.road,h('#b8ad96'),.5),wallInk:c.wallInk||c.ink,stone:c.stone||mix(c.road,h('#a89f8c'),.45),
  // Jetties and boats: brown timber in a painted style; in an outline style (survey,
  // black and white, blueprint) drawn as its buildings are, in its paper and ink, and in
  // a tinted atlas pale, as its roofs are.
  timber:c.timber||(c.buildings==='outline'?mix(c.paper,c.ink,.14):c.buildings==='tint'?mix(c.land,h('#8a6a48'),.4):h('#8a6a48')),
  boat:c.boat||(c.buildings==='outline'?mix(c.paper,c.ink,.26):c.buildings==='tint'?mix(c.land,h('#7b5a3c'),.5):h('#7b5a3c')),
  // Country roads: beaten earth on the land's own colour (ink on a flat style's).
  track:c.track||mix(c.land,c.family==='flat'?c.ink:h('#8c6c46'),.5),
  wards:c.wards,
  materials:materialSet(c.materials),
  relief:{shadow:c.reliefShadow||darker(c.ink,.2),light:c.reliefLight||h('#fffaf0'),strength:c.reliefStrength??1,contour:c.contour||mix(c.ink,h('#8a6a3a'),.4),contourAlpha:c.contourAlpha??.45,contours:c.contours||'detail'},
  textures:{ground:true,roofs:true,water:'ripples',paper:'grain',hatch:false,...c.textures},
  buildings:c.buildings||'roofs',
  // A frame drawn round the sheet with the furniture (cartovox-city-furniture.js mapBorder).
  border:c.border||null,
  // The night style's lit windows and lamps (cartovox-city-art-roofs.js, -paint.js).
  night:c.night?{window:c.night.window||'#ffd27a',glow:c.night.glow||'#ffb84d',lamp:c.night.lamp||'#ffe2a0'}:null,
  type:c.type||typography(SERIF,c.ink,c.paper),
 };
 return s;
}

const WARDS=(land,road,roof,paper,ink,water,h=c=>c)=>({
 residential:mix(land,roof,.1),market:mix(road,paper,.35),green:mix(land,h('#7f9e55'),.4),garden:mix(land,h('#93a45c'),.3),
 craft:mix(land,roof,.18),townhouse:mix(land,roof,.24),gentry:mix(land,paper,.22),manor:mix(land,paper,.3),
 temple:mix(paper,roof,.14),docks:mix(road,water,.22),slum:mix(land,ink,.12),toft:mix(land,h('#a7b07a'),.3),
 industry:mix(land,ink,.2),university:mix(paper,h('#8c7a5a'),.2),park:mix(land,h('#7f9e55'),.45),cemetery:mix(land,h('#6f8a5a'),.35),
 farm:mix(land,h('#b9b46c'),.3),suburb:mix(land,paper,.15),civic:mix(paper,roof,.2),barracks:mix(land,ink,.16),warehouse:mix(road,roof,.2),
 // The trades' quarters: tanyards brown, smithies sooty, the shambles a little red, the
 // guild halls a warm gilt among the market's paving.
 tannery:mix(land,h('#7a5434'),.24),smithy:mix(land,ink,.24),shambles:mix(land,h('#a3473a'),.2),guild:mix(paper,h('#b48a3c'),.24),
});

const luma=colour=>{const p=parseColour(colour);return .299*p[0]+.587*p[1]+.114*p[2];};

/**
 * The hue a palette draws the painted styles' own greens, sands and browns in (fields,
 * trees, hedges, gardens, banks, timber): each colour moved onto the palette's own ramp
 * from its ink to its paper, by its lightness, as far as the palette is grey. A palette
 * whose land is green keeps them as they are; black and white draws them in greys,
 * blueprint in its blues, parchment and ancient half-way to their sepia. Before, every
 * palette took them as they are: black and white and blueprint drew yellow and green
 * fields and trees.
 */
export function paletteHue(paper,land,ink){
 const green=paletteGreen(land);
 if(green>=1)return c=>c;
 const [dark,light]=luma(paper)<luma(ink)?[paper,ink]:[ink,paper],lo=luma(dark),hi=luma(light);
 return c=>mix(mix(dark,light,Math.min(1,Math.max(0,(luma(c)-lo)/(hi-lo||1)))),c,green);
}
/* How much greener than its red and blue a palette's land must be to keep the painted
   hues a little (GREEN_FROM), and wholly (GREEN_FROM + GREEN_SPAN), in 0-255 steps. */
const GREEN_FROM=8,GREEN_SPAN=20;

/** A whole style from a palette's six colours. Dark palettes (blueprint, night) keep
    their light ink and draw their relief light-on-dark. */
export function derive(id,label,[paper,land,water,road,roof,ink]){
 const dark=parseColour(paper).slice(0,3).reduce((a,b)=>a+b,0)<300;
 const flat=id==='bw'||id==='blueprint',hue=paletteHue(paper,land,ink);
 return base(id,label,{family:flat?'flat':'painted',paper,land,water,road,roof,ink,hue,
  wards:WARDS(land,road,roof,paper,ink,water,hue),
  materials:flat
   ?{tile:roof,slate:mix(roof,ink,.15),thatch:mix(roof,paper,.25),shingle:mix(roof,ink,.08),lead:mix(roof,ink,.2),copper:mix(roof,water,.3),plaster:mix(roof,paper,.4),canvas:mix(roof,road,.3)}
   :{tile:roof,slate:mix(roof,hue('#6d7480'),.6),thatch:mix(roof,hue('#c9a862'),.6),shingle:mix(roof,hue('#8a6a4a'),.5),lead:mix(roof,hue('#8a929a'),.75),copper:mix(roof,hue('#6fa596'),.75),plaster:mix(paper,hue('#d8c7a5'),.5),canvas:mix(roof,road,.4)},
  shadow:dark?'rgba(0,0,0,.35)':undefined,reliefLight:dark?lighter(land,.4):undefined,reliefShadow:dark?'#000000':undefined,
  textures:{paper:dark||flat?'none':'grain',roofs:!flat,ground:!flat,water:flat?'none':'ripples'},
  buildings:flat?'outline':'roofs',
  type:typography(SERIF,ink,paper,{hue})});
}

export const STYLE_IDS=looks.ids();
export const FEATURED_STYLES=looks.ids({featured:true});
export const STYLES=Object.fromEntries(STYLE_IDS.map(id=>[id,looks.resolve(id)]));

/* ---- the seasons ------------------------------------------------------------ */

/** The seasons a sheet can be drawn in. Summer is each style as it is; the others are
    the style's id with `@season` after it ('plan@winter'). */
export const SEASONS=['spring','summer','autumn','winter'];
/** A style id's own style and season: 'plan@winter' is ['plan', 'winter']. */
export function seasonOf(id){
 const [base,season]=String(id||'').split('~')[0].split('@');
 return [base,SEASONS.includes(season)?season:'summer'];
}
/** The style id of `base` in `season` (summer is the base itself). */
export function withSeason(id,season){
 const base=seasonOf(id)[0];
 const available=season&&Object.hasOwn(STYLES,base+'@'+season);
 if(id.includes('~'))return looks.key({...looks.parseKey(id),season:available?season:'summer'});
 return available?base+'@'+season:base;
}

function paletteGreen(land){const [r,g,b]=parseColour(land);return Math.min(1,Math.max(0,(g-(r+b)/2-GREEN_FROM)/GREEN_SPAN));}

for(const id of STYLE_IDS){
 for(const season of SEASONS){
  if(season==='summer')continue;
  const style=looks.resolve({look:id,season});
  if(style.season)STYLES[style.id]=style;
 }
}

// Composite styles are continuous. Keep only a small working set per worker.
const variants=new Map();
export function styleFor(id){
 if(Object.hasOwn(STYLES,id))return STYLES[id];
 if(typeof id!=='string'||!id.includes('~'))return STYLES.plan;
 if(variants.has(id))return variants.get(id);
 try{
  const value=looks.resolve(id);
  if(variants.size>=40)variants.delete(variants.keys().next().value);
  variants.set(id,value);
  return value;
 }catch{return STYLES.plan;}
}

/** A capital's share of an em in the map faces. The same figure city-export.js uses. */
const CAP_EM=.7;
/** How tall a role's capitals print, in millimetres, before an export's text scale. */
export function roleCapMm(styleId,role){
 const style=styleFor(styleId);
 const spec=style.type?.[role];
 if(!spec||!Number.isFinite(spec.size))return 0;
 let mm=0;
 try{mm=looks.groups(style.id).type.sizes_mm?.[role]||0;}catch{mm=0;}
 if(!(mm>0))mm=spec.size*25.4/96;
 return mm*CAP_EM;
}
/** How many times the screen's lettering an export needs so a street capital holds
    the street's millimetre size (type.sizes_mm.street) on the sheet. */
export function letterBoost(styleId='plan'){
 const style=styleFor(styleId);
 const px=style.type?.street?.size||11;
 let mm=0;
 try{mm=looks.groups(style.id).type.sizes_mm?.street||0;}catch{mm=0;}
 const screen=px*25.4/96;
 return mm>0&&screen>0?mm/screen:1;
}

/* ---- the light ---------------------------------------------------------------- */

/** The sun a city is drawn under by default: from the north-west, as maps are shaded. */
export const DEFAULT_LIGHT=Object.freeze({...catalogue.formulas.groups.light});
/** The compass bearings the city view offers for the sun, north first. */
export const SUN_BEARINGS=[0,45,90,135,180,225,270,315];

/**
 * The light a city is drawn in, from {sun, shadows} (sun: the compass bearing the light
 * comes from, 0 north, clockwise). Returns {sun, shadows, toward, cast, hill}: `toward`
 * the unit vector toward the sun in the frame (x east, y south); `cast` the way a shadow
 * falls, scaled so the north-west sun's is exactly [1, 1] (the art's offsets were set for
 * it); `hill` the hill shading's light across the ground. The default sun gives exactly
 * the numbers the art always drew with.
 */
export function lightOf(light){
 const sun=Number.isFinite(light?.sun)?((Math.round(light.sun)%360)+360)%360:DEFAULT_LIGHT.sun,shadows=light?.shadows!==false;
 if(sun===315)return {sun,shadows,toward:[-Math.SQRT1_2,-Math.SQRT1_2],cast:[1,1],hill:[-.5,-.5]};
 const a=sun*Math.PI/180,toward=[Math.sin(a),-Math.cos(a)];
 return {sun,shadows,toward,cast:[-toward[0]*Math.SQRT2,-toward[1]*Math.SQRT2],hill:[toward[0]*Math.SQRT1_2,toward[1]*Math.SQRT1_2]};
}

/* ---- deterministic hashing -------------------------------------------------- */

/** A 32-bit hash of integers: the same features draw the same way on every tile. */
export function hash32(...values){
 let h=0x811c9dc5;
 for(const v of values){
  h=Math.imul(h^(v>>>0),0x01000193);
  h^=h>>>15;h=Math.imul(h,0x2c1b3c6d);h^=h>>>12;
 }
 return h>>>0;
}
export function hashString(text){
 let h=0x811c9dc5;
 for(let i=0;i<text.length;i++)h=Math.imul(h^text.charCodeAt(i),0x01000193);
 return h>>>0;
}
/** A seeded draw in [0, 1). */
export function seeded(seed){let a=(seed^0x9e3779b9)>>>0;return()=>{a=(Math.imul(a,1664525)+1013904223)>>>0;return a/4294967296;};}

/* ---- draw order ------------------------------------------------------------- */

/** Layers, back to front. Relief sits over the town at a low alpha, so the ground's
    shape reads through the roofs; contours run in the streets and under the houses. */
export const LAYERS={
 ground:0,fields:1,banks:2,water:3,waterDetail:4,harbour:5,blocks:6,blockDetail:7,drawnBanks:7.2,drawnWater:7.4,drawnWaterDetail:7.6,drawnHarbour:7.8,bridges:8,lots:9,
 streetCasing:10,streets:11,streetDetail:12,contours:13,shadows:14,buildings:15,roofs:16,roofDetail:17,
 trees:18,walls:19,relief:20,symbols:21,grid:22,paper:23,labels:24,
};

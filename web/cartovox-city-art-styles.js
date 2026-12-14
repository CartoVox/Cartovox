/* SPDX-License-Identifier: MIT
 * CartoVox city styles (Delta V15): each style is a palette, a texture set and label
 * typography. Every sink (the canvas tiles, the SVG and PDF exports) reads the same
 * style, so a print matches the screen.
 *
 * Nine styles are drawn by hand: the Phase 0 plan, the three the app's world maps
 * share (adventure, engraved, tabletop), the three new ones of owner decision D5
 * (ink and wash, atlas colour, survey), and the city by night and the old map (Delta V16). The rest of Settlement Studio's thirteen
 * palettes come across through derive(), which builds a whole style from a palette's
 * six colours (paper, land, water, road, roof, ink).
 */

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
export const MATERIALS=['tile','slate','thatch','shingle','lead','copper','plaster','canvas'];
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
const BOOK=`'CartoVox Serif', ${FALLBACK_SERIF}, 'Palatino Linotype', Palatino, serif`;
const CAPITALS=`'CartoVox Capitals', ${FALLBACK_SERIF}, 'Palatino Linotype', Palatino, serif`;
const SANS=`'CartoVox Sans', ${FALLBACK_SANS}, 'Helvetica Neue', Arial, sans-serif`;
const LEGIBLE=`'CartoVox Legible', ${FALLBACK_SANS}, Verdana, sans-serif`;
const SCRIPT=`'${SCRIPT_FAMILY}', ${FALLBACK_SERIF}, 'Palatino Linotype', Palatino, serif`;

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

const HAND={
 plan:base('plan','Plan',{family:'plan',paper:'#ece2c8',land:'#d9d0ae',water:'#8fb2bd',waterEdge:'#5f8894',road:'#f3ead3',roof:'#b07a5a',ink:'#4b3927',
  mass:'#bd9a7a',lot:'#cbbf98',
  wards:{...WARDS('#d9d0ae','#f3ead3','#b07a5a','#ece2c8','#4b3927','#8fb2bd'),market:'#e8dcb9',green:'#bfc995',garden:'#b8c28d',temple:'#d6c8a4',manor:'#cfc39e'},
  materials:{tile:'#b07a5a',slate:'#7d7f86',thatch:'#c2a466',shingle:'#8c6c4d',lead:'#8a929a',copper:'#79a596',plaster:'#e2d4b4',canvas:'#c9b48a'}}),
 adventure:base('adventure','Adventure',{paper:'#f2e8d0',land:'#b9cb93',countryside:'#c3d29f',water:'#4fb8c4',waterDeep:'#2f9fb3',road:'#e8d6a4',roof:'#b0603c',ink:'#49372b',
  block:'#d8c99e',mass:'#c08a62',
  wards:WARDS('#c9d3a4','#e8d6a4','#b0603c','#f2e8d0','#49372b','#4fb8c4'),
  materials:{tile:'#b7643e',slate:'#6e7b8c',thatch:'#cfa95c',shingle:'#93633f',lead:'#8b97a4',copper:'#5fae98',plaster:'#ead8b4',canvas:'#d84f3c'},
  fields:['#d9c777','#c8c06a','#a9c46e','#d7b780','#93bb68']}),
 engraved:base('engraved','Engraved',{family:'engraved',paper:'#e8d9b6',land:'#d3c9a3',countryside:'#d9cfac',water:'#9fb2b6',waterDeep:'#8ea4aa',road:'#e4d6b2',roof:'#a2765a',ink:'#4b3927',
  block:'#cdbf98',mass:'#a98d70',shadow:'rgba(60,44,28,.3)',
  wards:WARDS('#cfc49d','#e4d6b2','#a2765a','#e8d9b6','#4b3927','#9fb2b6'),
  // Its slate, lead and copper in the engraving's sepia: a cool blue-grey stood out of it.
  materials:{tile:'#a87757',slate:'#83796b',thatch:'#bca274',shingle:'#8b7358',lead:'#8f8a80',copper:'#9a9f86',plaster:'#d9cba8',canvas:'#b89c74'},
  fields:['#d6c99a','#cdc08d','#c4c08f','#d9c8a2','#bdbf8c'],textures:{hatch:false,paper:'fibre'},
  type:typography(BOOK,'#3b2c1e','#ecdfc0',{display:CAPITALS})}),
 tabletop:base('tabletop','Tabletop',{paper:'#f6f1e4',land:'#c6d8b2',countryside:'#cfdfbc',water:'#8fc2da',waterDeep:'#74b0cf',road:'#ebe2cb',roof:'#c07a55',ink:'#3f3a33',
  block:'#e2d8bd',mass:'#c89a7c',shadow:'rgba(40,36,30,.32)',
  wards:WARDS('#d4e0c0','#ebe2cb','#c07a55','#f6f1e4','#3f3a33','#8fc2da'),
  materials:{tile:'#c47a52',slate:'#6f7c88',thatch:'#d3b36c',shingle:'#9b6e4b',lead:'#909aa3',copper:'#6cb39d',plaster:'#efe1c4',canvas:'#4f86c6'},
  fields:['#e0cf86','#cfd08a','#b4d08a','#e2c596','#a5cc86'],textures:{paper:'none'},
  type:typography(LEGIBLE,'#2f2b25','#f6f1e4',{sans:true})}),
 'ink-and-wash':base('ink-and-wash','Ink and wash',{family:'wash',paper:'#f1ead8',land:'#ebe3cf',countryside:'#ede6d3',water:'#c6d3d0',waterDeep:'#a9bdbb',waterLight:'#dfe6e1',waterEdge:'#3a3a36',
  road:'#f4eee0',roof:'#6a6258',ink:'#25231f',block:'#ddd3bd',mass:'#8f877a',lot:'#e4dcc8',shadow:'rgba(30,28,24,.22)',
  bank:'#e2d8c0',green:'#d7d6be',tree:'#b4b49a',treeDark:'#5c5c4c',hedge:'#77776a',
  wards:{...WARDS('#e6dec9','#f4eee0','#6a6258','#f1ead8','#25231f','#c6d3d0'),market:'#efe7d4',green:'#d9d8c1',garden:'#dcd9c2',temple:'#e4dac4'},
  materials:{tile:'#8d8376',slate:'#77736c',thatch:'#a59c87',shingle:'#857c70',lead:'#8a8a86',copper:'#8f9a92',plaster:'#bdb4a3',canvas:'#a29a8a'},
  fields:['#e7dfc9','#e2dbc3','#dcd8c1','#e6dcc6','#d9d6bf'],reliefShadow:'#3b3a35',reliefStrength:1.25,contour:'#6b665a',contourAlpha:.35,
  textures:{hatch:true,water:'lines',paper:'fibre'},buildings:'wash',
  type:typography(BOOK,'#25231f','#f1ead8',{display:CAPITALS})}),
 'atlas-colour':base('atlas-colour','Atlas colour',{family:'atlas',paper:'#f3eee2',land:'#e7e2d1',countryside:'#e3e4cf',water:'#a9c8d6',waterDeep:'#93b9cb',road:'#fbf8f0',roadEdge:'#b7ab93',roof:'#c99a83',ink:'#4a4038',
  block:'#e2d6c4',mass:'#cfa892',shadow:'rgba(70,55,45,.16)',
  wards:{residential:'#e9d3c3',market:'#efe2bf',green:'#cfdcb6',garden:'#d5ddb8',craft:'#e6cdbb',townhouse:'#e3c3b6',gentry:'#e2d1e0',manor:'#dacbe0',temple:'#e9dcc0',docks:'#c9d7dc',slum:'#dcc9ad',toft:'#dfe0c0',
   industry:'#d2c9c2',university:'#dad3e6',park:'#c9dbb2',cemetery:'#c7d3bb',farm:'#e1dfbd',suburb:'#ebdfcf',civic:'#ecd9bf',barracks:'#d8cfc4',warehouse:'#dcd2c0',
   tannery:'#d8c1a2',smithy:'#cbc3bf',shambles:'#e6bfb5',guild:'#efd9a6'},
  materials:{tile:'#c98f73',slate:'#9399a3',thatch:'#cfb784',shingle:'#a98e78',lead:'#9fa6ad',copper:'#8fb7aa',plaster:'#e6d7bd',canvas:'#d8a77f'},
  fields:['#e9e2bd','#e2e0b8','#d8e0b8','#e8dcc0','#d4dfb4'],reliefStrength:.75,contourAlpha:.25,textures:{paper:'none',roofs:false},buildings:'tint',
  type:typography(SERIF,'#3e352e','#f3eee2',{caps:true})}),
 // An old map: a city drawn in sepia ink and washes on aged paper, its water ruled in
 // lines, its hills hatched, its names lettered by hand and the sheet framed.
 'old-map':base('old-map','Old map',{family:'engraved',paper:'#e9d6a7',land:'#dcc692',countryside:'#e2cd9a',water:'#bcc4ab',waterDeep:'#aab49c',waterLight:'#cfd3bb',waterEdge:'#5a4630',
  road:'#ecdbb0',roadEdge:'#6a5437',roof:'#a77d55',ink:'#46311c',block:'#d4bd87',mass:'#b38c62',lot:'#dac38f',shadow:'rgba(70,49,28,.24)',
  bank:'#d8c38d',green:'#cbc38c',tree:'#9e9b63',treeDark:'#4d4728',hedge:'#7c7347',wall:'#a8936a',wallInk:'#3b2915',stone:'#c6ae80',track:'#b39668',boat:'#6e4f31',
  wards:{...WARDS('#d9c38c','#ecdbb0','#a77d55','#e9d6a7','#46311c','#bcc4ab'),market:'#e6d2a0',green:'#cdc58e',garden:'#cfc68f',temple:'#e2cf9e'},
  materials:{tile:'#a67a53',slate:'#85775e',thatch:'#bb9c62',shingle:'#8d6e4c',lead:'#918a76',copper:'#9a9c7a',plaster:'#d8c293',canvas:'#b79a6c'},
  fields:['#dccb8f','#d3c588','#c9c288','#dac69a','#c4c085'],reliefShadow:'#46311c',reliefLight:'#f6ead0',reliefStrength:1.1,contour:'#7a5934',contourAlpha:.32,
  textures:{hatch:true,water:'lines',paper:'fibre'},border:'corners',
  type:typography(SCRIPT,'#3d2914','#ecdcb2',{caps:false,script:true})}),
 // The city by night: dark slate roofs under a moonlit sky, the water black, and every
 // street lit by its lamps and its houses by their windows.
 night:base('night','Night',{family:'night',paper:'#121826',land:'#222a35',countryside:'#1c252c',water:'#0e2034',waterDeep:'#0a1828',waterLight:'#22405a',waterEdge:'#3b5c7a',
  road:'#3b3f46',roadEdge:'#101318',roof:'#47413f',ink:'#e8ddc2',block:'#29303a',mass:'#38343a',lot:'#252c35',shadow:'rgba(0,0,0,.5)',
  bank:'#27303a',green:'#1d2e25',tree:'#1c3125',treeDark:'#0d1a12',hedge:'#1a2a1f',wall:'#5a5b60',wallInk:'#0b0d12',stone:'#4d4f55',track:'#34362f',boat:'#3a2d22',timber:'#3e3024',
  wards:{...WARDS('#252d37','#3b3f46','#47413f','#121826','#e8ddc2','#0e2034'),slum:'#2a2c30',industry:'#2c2d31',barracks:'#2b2e33',smithy:'#2d2b2c'},
  materials:{tile:'#583f37',slate:'#3a3f49',thatch:'#574b33',shingle:'#48392d',lead:'#4c535c',copper:'#3d5852',plaster:'#655d54',canvas:'#5a4939'},
  fields:['#262f1f','#2a3221','#242e24','#2c3123','#222e22'],reliefShadow:'#000000',reliefLight:'#5d6a80',reliefStrength:.9,contour:'#7b88a0',contourAlpha:.28,
  textures:{paper:'none'},night:{},
  type:typography(SERIF,'#f0e4c6','#121826')}),
 survey:base('survey','Survey',{family:'survey',paper:'#fbfbf7',land:'#f4f4ee',countryside:'#f6f6f1',water:'#d7e8f0',waterDeep:'#c6dfeb',waterLight:'#e8f2f6',waterEdge:'#3b78a0',
  road:'#ffffff',roadEdge:'#8a8f94',roof:'#d9d9d3',ink:'#2b3036',block:'#ecece4',mass:'#c9cac4',lot:'#f0f0ea',shadow:'rgba(0,0,0,0)',
  green:'#e3eedb',tree:'#cfe1c2',treeDark:'#6f8f62',hedge:'#8fae82',bank:'#e9efe4',wall:'#bcbcb4',stone:'#d0d0c8',
  wards:{residential:'#eeeee7',market:'#f5f1e2',green:'#e3eedb',garden:'#e8f0dc',craft:'#eeeae1',townhouse:'#ecebe4',gentry:'#efecf2',manor:'#eeebf2',temple:'#f2eee2',docks:'#e6eef1',slum:'#ece8de',toft:'#eef0e2',
   industry:'#e7e5e1',university:'#ebe9f1',park:'#e1edd7',cemetery:'#e2ead9',farm:'#f0f0df',suburb:'#f1f0ea',civic:'#f3eee0',barracks:'#e9e7e2',warehouse:'#ebe8e1',
   tannery:'#ece5d9',smithy:'#e5e3e1',shambles:'#f1e4e0',guild:'#f5eed8'},
  materials:{tile:'#dcd6cf',slate:'#d3d5d8',thatch:'#e0dccd',shingle:'#d9d4cc',lead:'#d5d8db',copper:'#d3ddd8',plaster:'#e3e0d8',canvas:'#e0dbd0'},
  fields:['#f3f2e6','#eff1e3','#edf1e4','#f2efe4','#ebf0e1'],reliefShadow:'#5b6470',reliefStrength:.55,contour:'#b07a45',contourAlpha:.8,contours:'always',
  textures:{ground:false,roofs:false,water:'none',paper:'grid'},buildings:'outline',
  type:typography(SANS,'#2b3036','#fbfbf7',{caps:true,sans:true})}),
};

/* ---- Settlement Studio's palettes, brought to the paint layer ------------- */

const PALETTES={
 default:['#eee5ce','#c4cfab','#89b5bd','#d1b88c','#83654c','#544b3b'],
 classic:['#f2e6bd','#b6c28a','#83bbc7','#ead3a3','#a45138','#514539'],
 parchment:['#eee2bc','#c9c39c','#a2b5b0','#e0c995','#8f6d43','#63563f'],
 blueprint:['#142f54','#203f63','#31739a','#254f7e','#79bdd8','#c2e8ef'],
 bw:['#ffffff','#eeeeee','#dddddd','#ffffff','#aaaaaa','#222222'],
 ink:['#faf6e8','#e2e0cd','#c0d0ce','#eee7d8','#c9b99a','#282f31'],
 ancient:['#dfd1ad','#b4b392','#9daaa3','#c5b08b','#9e7259','#685442'],
 colour:['#f2e8d7','#b3cca3','#73b4ca','#e7c48d','#bc775d','#526157'],
 simple:['#f2f0e9','#d5dfc6','#99bfd1','#dfd8c3','#b9957b','#646454'],
};
const PALETTE_LABELS={default:'Default',classic:'Classic',parchment:'Parchment',blueprint:'Blueprint',bw:'Black and white',ink:'Ink',ancient:'Ancient',colour:'Colour',simple:'Simple'};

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

export const STYLES={...HAND};
for(const [id,colours] of Object.entries(PALETTES))STYLES[id]=derive(id,PALETTE_LABELS[id],colours);
/** Styles in the order a picker lists them: the hand-drawn seven first. */
export const STYLE_IDS=Object.keys(STYLES);
export const FEATURED_STYLES=['plan','adventure','engraved','tabletop','ink-and-wash','atlas-colour','survey','night','old-map'];

/* ---- the seasons ------------------------------------------------------------ */

/** The seasons a sheet can be drawn in. Summer is each style as it is; the others are
    the style's id with `@season` after it ('plan@winter'). */
export const SEASONS=['spring','summer','autumn','winter'];
/** A style id's own style and season: 'plan@winter' is ['plan', 'winter']. */
export function seasonOf(id){
 const [base,season]=String(id||'').split('@');
 return [base,SEASONS.includes(season)?season:'summer'];
}
/** The style id of `base` in `season` (summer is the base itself). */
export function withSeason(base,season){return season&&season!=='summer'&&STYLES[`${base}@${season}`]?`${base}@${season}`:base;}

/* A style in a season other than summer. Spring greens the fields and trees and brings
   blossom, to the orchards, to some of the trees in the yards and the woods and to the
   gardens; autumn turns the woods and the town's trees russet and gold and the fields to
   stubble; winter lays snow on the ground, the yards, the streets and the roofs, strips
   the trees bare and freezes the ponds and lakes (style.ice). A dark style's snow is
   moonlit; a style drawn in sepia (its land no green, its paper warm) has its snow in
   its own paper's white, so an old map in winter stays an old map. Before, winter left
   every street its summer sand, an old map's snow was a cold blue-white, and spring and
   autumn showed in the fields only. */
function seasonal(style,season){
 const dark=parseColour(style.paper).slice(0,3).reduce((a,b)=>a+b,0)<300;
 const out={...style,id:`${style.id}@${season}`,season};
 const wards=(colour,t,only=GREEN_WARDS)=>Object.fromEntries(Object.entries(style.wards).map(([ward,c])=>[ward,only.includes(ward)?mix(c,colour,t):c]));
 if(season==='spring'){
  const leaf='#9cc46a',blossom=dark?'#b49aa8':'#f3d6df';
  return {...out,countryside:mix(style.countryside,'#c9dca0',.18),fields:style.fields.map((f,i)=>mix(f,i%2?leaf:'#c7d98c',.3)),
   green:mix(style.green,leaf,.3),tree:mix(style.tree,'#8fc05e',.35),treeDark:mix(style.treeDark,'#4f7a32',.2),hedge:mix(style.hedge,leaf,.25),
   wards:{...wards(leaf,.22),garden:mix(mix(style.wards.garden,leaf,.22),blossom,.25)},lot:mix(style.lot,leaf,.1),blossom,
   // A share of every stand of trees in flower, the yards' fruit trees among them.
   treeTints:[[mix(blossom,style.tree,.15),.22]]};
 }
 if(season==='autumn'){
  const gold=mix(style.tree,'#d2a23c',.6),russet=mix(style.tree,'#a8502a',.6);
  return {...out,countryside:mix(style.countryside,'#d2b57c',.22),fields:style.fields.map((f,i)=>mix(f,i%2?'#c79a52':'#d8b36a',.4)),
   green:mix(style.green,'#b39a55',.35),tree:mix(style.tree,'#b8742e',.55),treeDark:mix(style.treeDark,'#6b3d1c',.45),hedge:mix(style.hedge,'#8a6a3a',.4),
   wards:wards('#c29a5c',.3),lot:mix(style.lot,'#c9a66a',.12),
   // The leaves turn at their own pace: some trees gold, some russet, the rest still turning.
   treeTints:[[gold,.32],[russet,.28]]};
 }
 const sepia=!dark&&paletteGreen(style.land)<.5&&warmth(style.paper)>=SEPIA_WARMTH;
 const snow=dark?'#8a96a8':sepia?mix(style.paper,'#ffffff',.45):'#f1f4f7',k=dark?.45:.72;
 const roofs=Object.fromEntries(Object.entries(style.materials).map(([name,m])=>{const base=mix(m.base,snow,.6);return [name,{...m,base,shade:mix(m.shade,snow,.35),line:mix(m.line,snow,.15)}];}));
 return {...out,land:mix(style.land,snow,k),countryside:mix(style.countryside,snow,k),lot:mix(style.lot,snow,k*.85),block:mix(style.block,snow,k*.7),
  // The streets are trodden snow, a little greyer than the yards; their kerbs still show.
  road:mix(style.road,snow,k*.8),track:mix(style.track,snow,k*.55),bank:mix(style.bank,snow,k*.7),
  fields:style.fields.map(f=>mix(f,snow,k*1.05>1?1:k*1.05)),green:mix(style.green,snow,k),
  tree:mix(style.tree,dark?'#3a3430':'#7a6b5c',.65),treeDark:mix(style.treeDark,dark?'#1c1815':'#4a3e33',.5),hedge:mix(style.hedge,'#7a6e64',.5),
  wards:Object.fromEntries(Object.entries(style.wards).map(([ward,c])=>[ward,mix(c,snow,k*.75)])),
  roof:mix(style.roof,snow,.6),mass:mix(style.mass,snow,.45),materials:roofs,
  ice:mix(style.water,snow,.55),iceEdge:mix(style.waterEdge,snow,.3)};
}
/* The wards whose ground is grown: the season shows in them. */
const GREEN_WARDS=['green','garden','park','cemetery','farm','toft'];
/* How green a land colour is, 0 to 1 (paletteHue's reading). */
function paletteGreen(land){const [r,g,b]=parseColour(land);return Math.min(1,Math.max(0,(g-(r+b)/2-GREEN_FROM)/GREEN_SPAN));}
/* How much redder than blue a colour is, in 0-255 steps: a paper this warm is sepia's. */
const warmth=colour=>{const [r,,b]=parseColour(colour);return r-b;};
const SEPIA_WARMTH=20;
// The hand-drawn and palette styles in spring, autumn and winter. A survey sheet and
// the flat palettes (black and white, blueprint) draw no season.
for(const id of STYLE_IDS){
 const style=STYLES[id];
 if(style.family==='survey'||style.family==='flat')continue;
 for(const season of ['spring','autumn','winter'])STYLES[`${id}@${season}`]=seasonal(style,season);
}

export function styleFor(id){return STYLES[id]||STYLES.plan;}

/* ---- the light ---------------------------------------------------------------- */

/** The sun a city is drawn under by default: from the north-west, as maps are shaded. */
export const DEFAULT_LIGHT=Object.freeze({sun:315,shadows:true});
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
 ground:0,fields:1,banks:2,water:3,waterDetail:4,harbour:5,blocks:6,blockDetail:7,bridges:8,lots:9,
 streetCasing:10,streets:11,streetDetail:12,contours:13,shadows:14,buildings:15,roofs:16,roofDetail:17,
 trees:18,walls:19,relief:20,symbols:21,grid:22,paper:23,labels:24,
};

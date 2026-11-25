/* SPDX-License-Identifier: MIT
 * CartoVox city view (Delta V15): a city document shown through tiles.
 *
 * The tiles are drawn in workers (city-tile-worker.js on a WorkerPool); this module only
 * composites them. During a gesture it moves and scales the tiles it already has, and
 * asks for tiles of the new zoom once the gesture ends; panning at a settled zoom asks
 * for the tiles it uncovers straight away. Tiles are cached by
 * (style, z/x/y, revision of every district they touch), so an edit to one district
 * redraws only that district's tiles.
 *
 * Over the tiles the view draws the city's names, and over them the map furniture (scale
 * bar and compass, and the map key and title when asked for) and a small strip of map
 * tools: the style, the key, the tilted view (city-oblique.js) and Export
 * (city-export.js), each opened on demand. The tiles carry no names: a tile is drawn once
 * for every pan, and the furniture stays put on screen, so a name drawn into a tile would
 * sit under the key wherever the key came to lie. The names are the tiles' own (placed
 * once for the whole city at the tiles' scale); after each move the workers hand back
 * those in view with the few the furniture covers placed again clear of it.
 *
 * Events (EventTarget): 'viewport' {centre, mpp, box, z, lod}; 'pick' {point, feature};
 * 'hover' {point}; 'tile' {key, ms}; 'style' {style}.
 */
import {tileSquare,maxZoom,tileBox,tileKey,TILE_PX} from './cartovox-city-tiles.js';
import {STYLES,lodFor,drawOps} from './cartovox-city-paint.js';
import {FEATURED_STYLES,SUN_BEARINGS,DEFAULT_LIGHT,SEASONS,seasonOf,withSeason,loadMapFaces} from './cartovox-city-art-styles.js';
import {furnitureOps,furnitureBoxes,MARKER_PX} from './cartovox-city-furniture.js';
import {labelCovered} from './cartovox-city-labels.js';

/* The sun the author chose to draw cities under, kept between sessions. */
const LIGHT_KEY='cartovox.cityLight.v1';
function savedLight(){
 try{
  const saved=JSON.parse(globalThis.localStorage?.getItem(LIGHT_KEY)||'null');
  return saved&&SUN_BEARINGS.includes(saved.sun)?{sun:saved.sun,shadows:saved.shadows!==false}:{...DEFAULT_LIGHT};
 }catch{return {...DEFAULT_LIGHT};}
}
const COMPASS={0:'North',45:'North-east',90:'East',135:'South-east',180:'South',225:'South-west',270:'West',315:'North-west'};

/* 256 tiles of 512 × 512 RGBA: the 256 MB the plan's tile cache allows. */
const MAX_TILES=256;
const GESTURE_IDLE_MS=160;
/* After a move, how long the view waits before asking for its names clear of the furniture. */
const LABELS_IDLE_MS=90;
const METRIC_KEEP=600;

const t=(key,values={})=>{
 const live=globalThis.__atlasInterfaceLanguage;
 return live?live.t(key,values):key.replace(/\{(\w+)\}/g,(whole,name)=>name in values?String(values[name]):whole);
};

/** The map key's words, translated on the page (workers have no interface language). */
export const LEGEND_LABELS={
 arterials:'High roads',streets:'Streets',roads:'Country roads',buildings:'Buildings',landmark:'Temples and landmarks',walls:'Town walls',gates:'Gates',watergates:'Water gates and chains',bridges:'Bridges',quays:'Quays and jetties',
 water:'Water',salt:'Salt flats',trees:'Trees',fields:'Fields',mines:'Mine workings',saltpans:'Salt pans',contours:'Contours',cliffs:'Cliffs',
 'roof:tile':'Clay tile roofs','roof:slate':'Slate roofs','roof:thatch':'Thatched roofs','roof:shingle':'Shingle roofs','roof:lead':'Lead roofs','roof:copper':'Copper roofs','roof:plaster':'Flat roofs','roof:canvas':'Market awnings',
 'ward:market':'Market','ward:temple':'Temple ground','ward:civic':'Civic quarter','ward:gentry':'Wealthy houses','ward:manor':'Manors','ward:townhouse':'Town houses','ward:craft':'Workshops','ward:guild':'Guild halls','ward:smithy':'Smiths and wheelwrights','ward:tannery':'Tanners and dyers','ward:shambles':'Butchers’ shambles','ward:docks':'Docks','ward:warehouse':'Warehouses','ward:industry':'Industry','ward:university':'University','ward:slum':'Poor quarter','ward:green':'Greens','ward:park':'Parks','ward:garden':'Gardens and orchards','ward:cemetery':'Cemeteries',
};
export function legendEntries(keys){return keys.filter(k=>LEGEND_LABELS[k]).map(key=>({key,label:t(LEGEND_LABELS[key])}));}

/** The cartouche's words for a header: the city's name and a line under it. */
export function titleFor(header){
 const era=header.intent?.eras?.at?.(-1)?.name;
 const people=Number(header.population?.placed||0).toLocaleString(globalThis.document?.documentElement?.lang||undefined);
 return {title:header.name||t('City'),subtitle:era?t('{era} · {people} people',{era,people}):t('{people} people',{people})};
}

function ensureStyles(){
 if(document.querySelector('link[data-city-view-css]'))return;
 const link=document.createElement('link');
 link.rel='stylesheet';link.href=new URL('./city-view.css',import.meta.url).href;link.dataset.cityViewCss='';
 document.head.append(link);
}

export class CityView extends EventTarget{
 constructor(host,{pool,style='plan',maxTiles=MAX_TILES,tools=true,toolsHost=null}={}){
  super();
  this.host=host;
  // Where the strip of map tools goes: over the map (its top right) unless a page gives
  // it a place of its own beside the map, where it covers none of the city.
  this.toolsHost=toolsHost;this.pool=pool;this.style=STYLES[style]?style:'plan';this.maxTiles=maxTiles;
  this.generation=0;
  this.canvas=document.createElement('canvas');
  this.canvas.className='city-view-canvas';
  host.appendChild(this.canvas);
  this.ctx=this.canvas.getContext('2d',{alpha:false});
  // The names and the furniture are lettered on the page in the style's bundled faces:
  // drawn again once they are ready (and for each style chosen later, _setStyle).
  this._loadFaces();
  this.overlay=document.createElement('canvas');
  this.overlay.className='city-view-overlay';
  this.overlay.setAttribute('aria-hidden','true');
  host.appendChild(this.overlay);
  this.octx=this.overlay.getContext('2d');
  this.header=null;this.centre=[0,0];this.mpp=1;this.settledZ=0;
  this.cache=new Map();this.pending=new Map();this.byPlace=new Map();
  this.dragging=null;this.pointers=new Map();this.gestureUntil=0;this.frameQueued=false;
  this.furniture={scale:true,compass:true,legend:false,title:false,places:false};
  // The sun's side and whether things cast shadows: every tile and export is drawn so.
  this.light=savedLight();
  this.legendKeys=[];
  // The names drawn over the tiles: {labels, z, style, generation}, in frame metres.
  this.names=null;this.namesAsked=0;
  // The ground the furniture covers on screen, in frame metres, as last drawn.
  this.furnitureAvoid=[];
  // Width reserved along the right edge by floating panels (e.g. City builder Inspector).
  this.rightClearance=0;
  // The numbered places on screen, in frame metres (cartovox-city-places.js).
  this.places=[];
  this.metrics={frameMs:[],tileMs:[],tilesDrawn:0,fallbackDraws:0};
  this._listen();
  this._resize=new ResizeObserver(()=>{
   if(this.fitted)this.fit();
   else this.requestFrame();
  });
  this._resize.observe(host);
  if(tools&&typeof document!=='undefined'){ensureStyles();this._tools();}
 }

 /** Start the tile workers only once there is a city for them to draw. */
 loadTiles(doc){
  return this.pool.broadcast('load',{header:doc.header,
   terrain:{height:doc.terrainFiles.height,water:doc.terrainFiles.water},
   chunks:Object.fromEntries(doc.chunks),names:doc.names,light:this._tileLight()});
 }

 /** Show a document whose tile workers are already loaded with it. */
 open(header){
  this.header=header;
  const palette=header?.style?.palette;
  if(palette&&STYLES[palette]&&palette!==this.style)this._setStyle(palette);
  this.clearCache();
  if(this.toolbar){this.toolbar.hidden=false;this.toolbar.classList.remove('is-waiting');this.toolbar.inert=false;}
  this.fit();
  this._legendSoon();
 }
 clearCache(){
  // A tile already being drawn cannot be called back: it is dropped when it lands.
  this.generation++;
  for(const {bitmap} of this.cache.values())bitmap.close?.();
  this.cache.clear();
  this.byPlace.clear();
  for(const request of this.pending.values())request.cancel();
  this.pending.clear();
  this.names=null;
 }
 setStyle(style){
  if(!STYLES[style])return;
  this._setStyle(style);
  this.requestFrame();
  this._legendSoon();
  this._namesSoon();
 }
 _loadFaces(){loadMapFaces(this.style).then(ok=>{if(ok&&this.canvas.isConnected)this.requestFrame();});}
 _setStyle(style){
  this.style=style;
  this._loadFaces();
  this._showStyle();
  this.dispatchEvent(new CustomEvent('style',{detail:{style}}));
 }
 /* The style and season choices show the style drawn; a style with no seasons (the
    survey, the flat palettes) has its season choice greyed. */
 _showStyle(){
  const [base,season]=seasonOf(this.style);
  if(this.styleSelect)this.styleSelect.value=base;
  if(this.seasonSelect){this.seasonSelect.value=season;this.seasonSelect.disabled=withSeason(base,'winter')===base;}
 }
 /** Light the city from the sun's compass bearing `sun`, casting shadows or not. */
 setLight({sun=this.light.sun,shadows=this.light.shadows}={}){
  if(!SUN_BEARINGS.includes(sun))return;
  this.light={sun,shadows:shadows!==false};
  try{globalThis.localStorage?.setItem(LIGHT_KEY,JSON.stringify(this.light));}catch{/* a full or blocked store just forgets */}
  if(this.sunSelect)this.sunSelect.value=this.light.shadows?String(sun):'none';
  if(this.header)this._sendLight().then(()=>{this.clearCache();this.requestFrame();});
 }
 _tileLight(){
  // The default sun is sent as none, so the tiles are drawn exactly as they always were.
  return this.light.sun===DEFAULT_LIGHT.sun&&this.light.shadows?null:this.light;
 }
 _sendLight(){
  return Promise.resolve(this.pool?.broadcast?.('light',{light:this._tileLight()})).catch(()=>{});
 }
 /** Names (names.json) for the open document: every tile worker places its labels again. */
 async setNames(names){
  if(!this.pool)return;
  await this.pool.broadcast('names',{names});
  this.clearCache();
  this.requestFrame();
  this._legendSoon();
  this._namesSoon();
 }
 /** Which furniture shows over the map: {scale, compass, legend, title}. */
 setFurniture(changes){
  Object.assign(this.furniture,changes);
  this._namesSoon();
  if(this.keyToggle)this.keyToggle.setAttribute('aria-pressed',String(!!(this.furniture.legend&&this.furniture.title)));
  if(this.placesToggle)this.placesToggle.setAttribute('aria-pressed',String(!!this.furniture.places));
  this._legendSoon();
  this.requestFrame();
 }
 /** After a header change (an edit bumps district revisions), redraw what changed. */
 refresh(header){this.header=header;this.requestFrame();this._legendSoon();this._namesSoon();}
 /**
  * One district's chunk changed (an edit, a regeneration or an undo): send it to every
  * tile worker, drop the cached tiles that touch it, and redraw. Tiles of other
  * districts stay cached; tile keys carry each chunk's sha256, so a restored chunk at
  * an old revision number is never mistaken for the one it replaced.
  */
 async updateDistrict({districtId,bytes,sha256=null,header=null}){
  if(!this.pool)return;
  await this.pool.broadcast('update',{districtId,bytes,sha256,header});
  if(header)this.header=header;
  else if(sha256){const d=this.header?.plan.districts.find(x=>x.id===districtId);if(d)d.sha256=sha256;}
  // Queued tiles of the old chunk are dropped; drawn ones stand in until their
  // replacements arrive, then age out of the cache.
  const mark=`|${districtId}@`,also=`,${districtId}@`;
  for(const [key,job] of this.pending)if(key.includes(mark)||key.includes(also)){job.cancel();this.pending.delete(key);}
  this.requestFrame();
  this._legendSoon();
  this._namesSoon();
 }

 get size(){return [Math.max(1,this.host.clientWidth),Math.max(1,this.host.clientHeight)];}
 get dpr(){return Math.max(1,Math.min(3,globalThis.devicePixelRatio||1));}

 fit(){
  if(!this.header)return;
  const [x,y,w,h]=this.header.frame.extent,[cw,ch]=this.size;
  this.fitted=true;
  this.centre=[x+w/2,y+h/2];
  this.mpp=Math.max(w/cw,h/ch)*1.04;
  this.settledZ=this.idealZoom();
  this._changed();
 }
 /** Frame metres of a point on the view, in CSS pixels from its top left. */
 toFrame(sx,sy){const [cw,ch]=this.size;return [this.centre[0]+(sx-cw/2)*this.mpp,this.centre[1]+(sy-ch/2)*this.mpp];}
 toScreen(p){const [cw,ch]=this.size;return [(p[0]-this.centre[0])/this.mpp+cw/2,(p[1]-this.centre[1])/this.mpp+ch/2];}
 get viewport(){
  const [cw,ch]=this.size,a=this.toFrame(0,0),b=this.toFrame(cw,ch);
  return {centre:[...this.centre],mpp:this.mpp,box:[a[0],a[1],b[0],b[1]],z:this.settledZ,lod:lodFor(this.mpp/this.dpr)};
 }
 /** The zoom whose tiles are at least as sharp as the screen (within a fifth). */
 idealZoom(){
  if(!this.header)return 0;
  const side=tileSquare(this.header)[2],devMpp=this.mpp/this.dpr;
  return Math.max(0,Math.min(maxZoom(this.header),Math.ceil(Math.log2(side/(TILE_PX*devMpp))-.25)));
 }
 _limits(){
  const [, , w,h]=this.header.frame.extent,[cw,ch]=this.size,side=Math.max(w,h);
  return {min:.02,max:side/Math.min(cw,ch)*4};
 }
 zoomAt(factor,sx,sy){
  if(!this.header)return;
  this.fitted=false;
  const before=this.toFrame(sx,sy),{min,max}=this._limits();
  this.mpp=Math.max(min,Math.min(max,this.mpp/factor));
  const after=this.toFrame(sx,sy);
  this.centre=[this.centre[0]+before[0]-after[0],this.centre[1]+before[1]-after[1]];
  this._gesture();
 }
 zoomBy(factor){const [cw,ch]=this.size;this.zoomAt(factor,cw/2,ch/2);this._settle();}
 panBy(dx,dy){
  if(!this.header)return;
  this.fitted=false;
  this.centre=[this.centre[0]-dx*this.mpp,this.centre[1]-dy*this.mpp];
  this._changed();
 }
 _gesture(){
  this.gestureUntil=performance.now()+GESTURE_IDLE_MS;
  clearTimeout(this._settleTimer);
  this._settleTimer=setTimeout(()=>this._settle(),GESTURE_IDLE_MS);
  this._changed();
 }
 _settle(){
  if(this.dragging||this.pointers.size>1)return;
  this.gestureUntil=0;
  this.settledZ=this.idealZoom();
  this._changed();
  this._legendSoon();
 }
 get gesturing(){return !!this.dragging||this.pointers.size>1||performance.now()<this.gestureUntil;}
 _changed(){
  this.requestFrame();
  this._namesSoon();
  this.dispatchEvent(new CustomEvent('viewport',{detail:this.viewport}));
 }
 requestFrame(){
  if(this.frameQueued)return;
  this.frameQueued=true;
  requestAnimationFrame(()=>{this.frameQueued=false;this.draw();});
 }

 /* ---- tiles ---- */
 _visible(z){
  const [sx,sy,side]=tileSquare(this.header),size=side/2**z,n=2**z,{box}=this.viewport;
  const clamp=v=>Math.max(0,Math.min(n-1,v));
  return {x0:clamp(Math.floor((box[0]-sx)/size)),x1:clamp(Math.floor((box[2]-sx)/size)),y0:clamp(Math.floor((box[1]-sy)/size)),y1:clamp(Math.floor((box[3]-sy)/size))};
 }
 _cached(key){
  const hit=this.cache.get(key);
  if(hit){this.cache.delete(key);this.cache.set(key,hit);}
  return hit;
 }
 _request(key,z,x,y,priority){
  if(this.pending.has(key)||!this.pool)return;
  const job=this.pool.submit('tile',{z,x,y,style:this.style,labels:false},{priority}),generation=this.generation;
  this.pending.set(key,job);
  job.promise.then(({bitmap,ms})=>{
   // Drawn before the cache was cleared (new names, a new city): its labels or ground
   // are out of date, and its key would keep it for good.
   if(generation!==this.generation){bitmap.close?.();return;}
   this.pending.delete(key);
   this.cache.set(key,{bitmap,z,x,y});
   this.byPlace.set(`${this.style}|${z}/${x}/${y}`,key);
   while(this.cache.size>this.maxTiles){
    const [oldest,entry]=this.cache.entries().next().value;
    entry.bitmap.close?.();this.cache.delete(oldest);
   }
   this.metrics.tileMs.push(ms);
   if(this.metrics.tileMs.length>METRIC_KEEP)this.metrics.tileMs.shift();
   this.dispatchEvent(new CustomEvent('tile',{detail:{key,ms}}));
   this.requestFrame();
  },error=>{if(generation===this.generation)this.pending.delete(key);if(!error.cancelled)this.dispatchEvent(new CustomEvent('error',{detail:error}));});
 }

 draw(){
  const started=performance.now();
  const [cw,ch]=this.size,dpr=this.dpr,ctx=this.ctx;
  const W=Math.round(cw*dpr),H=Math.round(ch*dpr);
  if(this.canvas.width!==W||this.canvas.height!==H){this.canvas.width=W;this.canvas.height=H;}
  ctx.setTransform(1,0,0,1,0,0);
  ctx.fillStyle=(STYLES[this.style]||STYLES.plan).paper;
  ctx.fillRect(0,0,W,H);
  // No city yet: the stage is the theme's own ground, not a sheet of paper
  // (a cream field under dark panels at night); the paper comes with the city.
  this.canvas.style.visibility=this.header?'':'hidden';
  if(!this.header){this._drawFurniture(W,H);return;}
  if(!this.gesturing)this.settledZ=this.idealZoom();
  const z=this.settledZ,[sx,sy,side]=tileSquare(this.header),size=side/2**z,range=this._visible(z);
  const wanted=new Set(),centreTile=[(this.centre[0]-sx)/size,(this.centre[1]-sy)/size];
  ctx.imageSmoothingEnabled=true;
  for(let y=range.y0;y<=range.y1;y++)for(let x=range.x0;x<=range.x1;x++){
   const key=tileKey(this.header,this.style,z,x,y);
   wanted.add(key);
   const hit=this._cached(key);
   if(hit){this._blit(hit.bitmap,tileBox(this.header,z,x,y).box,null);this.metrics.tilesDrawn++;continue;}
   // The same tile before an edit stands in for it while it is drawn again.
   const stale=this.cache.get(this.byPlace.get(`${this.style}|${z}/${x}/${y}`));
   if(stale){this._blit(stale.bitmap,tileBox(this.header,z,x,y).box,null);this._request(key,z,x,y,-Math.hypot(x+.5-centreTile[0],y+.5-centreTile[1]));continue;}
   // Not drawn yet: the nearest coarser tile, scaled, stands in for it.
   for(let k=1;k<=z;k++){
    const pz=z-k,px=x>>k,py=y>>k,parent=this._cached(tileKey(this.header,this.style,pz,px,py));
    if(!parent)continue;
    const share=TILE_PX/2**k;
    const crop=[(x-(px<<k))*share,(y-(py<<k))*share,share,share];
    this._blit(parent.bitmap,tileBox(this.header,z,x,y).box,crop);
    this.metrics.fallbackDraws++;
    break;
   }
   this._request(key,z,x,y,-Math.hypot(x+.5-centreTile[0],y+.5-centreTile[1]));
  }
  // Tiles no longer on screen that have not started are dropped from the queue.
  for(const [key,job] of this.pending)if(!wanted.has(key)){job.cancel();this.pending.delete(key);}
  this._drawFurniture(W,H);
  const ms=performance.now()-started;
  this.metrics.frameMs.push(ms);
  if(this.metrics.frameMs.length>METRIC_KEEP)this.metrics.frameMs.shift();
 }
 _blit(bitmap,box,crop){
  const dpr=this.dpr,a=this.toScreen([box[0],box[1]]),b=this.toScreen([box[2],box[3]]);
  // Whole device pixels, so neighbouring tiles meet without a hairline between them.
  const dx=Math.floor(a[0]*dpr),dy=Math.floor(a[1]*dpr),dw=Math.ceil(b[0]*dpr)-dx,dh=Math.ceil(b[1]*dpr)-dy;
  if(crop)this.ctx.drawImage(bitmap,crop[0],crop[1],crop[2],crop[3],dx,dy,dw,dh);
  else this.ctx.drawImage(bitmap,dx,dy,dw,dh);
 }

 /* ---- furniture ---- */
 /** The furniture specification for a page at `mpp`: what an export lays out too. */
 furnitureSpec({unit=1,show=this.furniture,places=this.places,inset=this.inset,project=p=>{const s=this.toScreen(p);return [s[0]*this.dpr,s[1]*this.dpr];}}={}){
  const header=this.header,words=header?titleFor(header):{title:'',subtitle:''};
  return {show,title:words.title,subtitle:words.subtitle,legend:legendEntries(this.legendKeys),legendHeading:t('Map key'),
   places:(places||[]).map(p=>{
    const [px,py]=project([p.x,p.y]),moved=Number.isFinite(p.mx)?project([p.mx,p.my]):null;
    return {n:p.n,name:p.name,px,py,...(moved?{mx:moved[0],my:moved[1],leader:!!p.leader}:{})};
   }),placesHeading:t('Places'),
   inset:inset?{...inset,heading:t('Plan of {name}',{name:inset.name})}:null,
   units:document.documentElement.dataset.unitSystem==='imperial'?'imperial':'metric',northRad:header?.frame?.site?.north_rad||0,north:t('N'),unit};
 }
 /** Reserve pixels along the right edge so the map key and compass stay clear of floating panels. */
 setRightClearance(px){
  const next=Math.max(0,Number(px)||0);
  if(Math.abs(next-this.rightClearance)<0.5)return;
  this.rightClearance=next;
  this.requestFrame();
 }
 _drawFurniture(W,H){
  const o=this.overlay;
  if(o.width!==W||o.height!==H){o.width=W;o.height=H;}
  const c=this.octx;
  c.setTransform(1,0,0,1,0,0);
  c.clearRect(0,0,W,H);
  if(!this.header)return;
  const dpr=this.dpr,f=this.furniture;
  // A strip of tools over the map sits in its top right; the compass stays clear of it.
  const bar=this.toolbar,over=bar&&bar.parentNode===this.host&&bar.offsetWidth;
  const clear=over?{x:bar.offsetLeft*dpr,bottom:(bar.offsetTop+bar.offsetHeight)*dpr}:null;
  const clearRight=Math.round((this.rightClearance||0)*dpr);
  const ops=furnitureOps({...this.furnitureSpec({unit:dpr,show:{...f,compass:false}}),clear,clearRight},this.style,W,H,this.mpp/dpr);
  if(f.compass)ops.push(...furnitureOps({...this.furnitureSpec({unit:dpr}),show:{compass:true,border:false},clearRight},this.style,W,H+0,this.mpp/dpr).map(op=>shiftOp(op,0,over?bar.offsetHeight*dpr:0)));
  // The tools strip is furniture too: no name runs under it.
  const boxes=furnitureBoxes(ops);
  if(clear)boxes.push([clear.x,0,W,clear.bottom]);
  const a=this.toFrame(0,0),k=this.mpp/dpr;
  this.furnitureAvoid=boxes.map(([x0,y0,x1,y1])=>[a[0]+x0*k,a[1]+y0*k,a[0]+x1*k,a[1]+y1*k]);
  // The furniture itself changed (the key's entries arrived, the places were numbered):
  // the names are placed round it again.
  const shape=boxes.map(b=>b.map(Math.round).join(',')).join(';');
  if(shape!==this._furnitureShape){this._furnitureShape=shape;this._namesSoon();}
  this._drawNames(c,a,dpr/this.mpp);
  drawOps(c,ops,{box:[0,0,W,H],scale:1,style:this.style});
 }
 /* The names over the tiles. A name the furniture covers now (the view moved since they
    were placed) is left out until the workers place it again. */
 _drawNames(c,origin,scale){
  const names=this.names;
  if(!names||names.style!==this.style||names.generation!==this.generation)return;
  const items=names.labels.filter(l=>!labelCovered(l,this.furnitureAvoid));
  if(items.length)drawOps(c,[{layer:0,kind:'text',items,source:{rings:[]}}],{box:[origin[0],origin[1],origin[0]+c.canvas.width/scale,origin[1]+c.canvas.height/scale],scale,style:this.style});
 }
 /* Ask the workers for the names in view (and a margin round it) once the view rests. */
 _namesSoon(){
  if(!this.header||!this.pool)return;
  clearTimeout(this._namesTimer);
  this._namesTimer=setTimeout(()=>{
   if(this.gesturing){this._namesSoon();return;}
   const {box}=this.viewport,mx=(box[2]-box[0])/4,my=(box[3]-box[1])/4;
   const asked=++this.namesAsked,generation=this.generation,style=this.style,z=this.settledZ;
   this.pool.run('labels',{z,style,box:[box[0]-mx,box[1]-my,box[2]+mx,box[3]+my],avoid:this.furnitureAvoid},{priority:1}).then(({labels})=>{
    // A later request, a new city or new names since: this answer is out of date.
    if(asked!==this.namesAsked||generation!==this.generation)return;
    this.names={labels,z,style,generation};
    this.requestFrame();
   },error=>{if(!error.cancelled)this.dispatchEvent(new CustomEvent('error',{detail:error}));});
  },LABELS_IDLE_MS);
 }
 _legendSoon(){
  if(!this.header||!this.pool||!(this.furniture.legend||this.furniture.places))return;
  clearTimeout(this._legendTimer);
  this._legendTimer=setTimeout(async()=>{
   try{
    const {box,mpp}=this.viewport;
    if(this.furniture.places)({places:this.places,inset:this.inset}=await this.pool.run('places',{area:box,marker:MARKER_PX*this.mpp},{priority:-100}));
    if(this.furniture.legend)this.legendKeys=await this.pool.run('legend',{area:box,mpp:mpp/this.dpr,style:this.style},{priority:-100});
    this.requestFrame();
   }catch(error){if(!error.cancelled)this.dispatchEvent(new CustomEvent('error',{detail:error}));}
  },250);
 }

 /* ---- map tools ---- */
 _tools(){
  const bar=document.createElement('div');
  bar.className='city-view-tools';bar.hidden=true;
  bar.setAttribute('role','group');bar.setAttribute('aria-label',t('Map style and export'));bar.dataset.i18nAttrs='aria-label';
  const label=document.createElement('label');
  label.className='city-view-style';
  const caption=document.createElement('span');
  caption.textContent=t('Style');caption.dataset.i18n='Style';
  const select=document.createElement('select');
  select.id='city-style';
  const add=(id,parent)=>{const o=document.createElement('option');o.value=id;o.textContent=t(STYLES[id].label);o.dataset.i18n=STYLES[id].label;parent.append(o);};
  for(const id of FEATURED_STYLES)add(id,select);
  const more=document.createElement('optgroup');
  more.label=t('Settlement palettes');more.dataset.i18nAttrs='label';
  // A style in another season is the same style ('plan@winter'): the season has its own choice.
  for(const id of Object.keys(STYLES))if(!FEATURED_STYLES.includes(id)&&!id.includes('@'))add(id,more);
  select.append(more);
  select.addEventListener('change',()=>this.setStyle(withSeason(select.value,this.seasonSelect?.value)));
  label.append(caption,select);
  // The season the sheet is drawn in; summer is each style as it is.
  const season=document.createElement('label');
  season.className='city-view-style city-view-season';
  const seasonCaption=document.createElement('span');
  seasonCaption.textContent=t('Season');seasonCaption.dataset.i18n='Season';
  const seasonSelect=document.createElement('select');
  seasonSelect.id='city-season';
  seasonSelect.title=t('The season the city is drawn in: snow and bare trees in winter, blossom in spring, russet woods in autumn');seasonSelect.dataset.i18nAttrs='title';
  const SEASON_NAMES={spring:'Spring',summer:'Summer',autumn:'Autumn',winter:'Winter'};
  for(const id of SEASONS){
   const o=document.createElement('option');
   o.value=id;o.textContent=t(SEASON_NAMES[id]);o.dataset.i18n=SEASON_NAMES[id];
   seasonSelect.append(o);
  }
  seasonSelect.addEventListener('change',()=>this.setStyle(withSeason(seasonOf(this.style)[0],seasonSelect.value)));
  this.seasonSelect=seasonSelect;
  season.append(seasonCaption,seasonSelect);
  // The sun: the side the light comes from, and the shadows it casts (or none).
  const sun=document.createElement('label');
  sun.className='city-view-style city-view-sun';
  const sunCaption=document.createElement('span');
  sunCaption.textContent=t('Sun');sunCaption.dataset.i18n='Sun';
  const sunSelect=document.createElement('select');
  sunSelect.id='city-sun';
  sunSelect.title=t('The side the sun lights the city from, and the shadows it casts');sunSelect.dataset.i18nAttrs='title';
  for(const bearing of SUN_BEARINGS){
   const o=document.createElement('option');
   o.value=String(bearing);o.textContent=t(COMPASS[bearing]);o.dataset.i18n=COMPASS[bearing];
   sunSelect.append(o);
  }
  const none=document.createElement('option');
  none.value='none';none.textContent=t('No shadows');none.dataset.i18n='No shadows';
  sunSelect.append(none);
  sunSelect.value=this.light.shadows?String(this.light.sun):'none';
  sunSelect.addEventListener('change',()=>this.setLight(sunSelect.value==='none'?{shadows:false}:{sun:Number(sunSelect.value),shadows:true}));
  this.sunSelect=sunSelect;
  sun.append(sunCaption,sunSelect);
  const key=document.createElement('button');
  key.type='button';key.id='city-key-toggle';key.className='btn btn-ghost';
  key.textContent=t('Map key');key.dataset.i18n='Map key';
  key.title=t('Show the title, the map key, the scale and the compass');key.dataset.i18nAttrs='title';
  key.setAttribute('aria-pressed','false');
  key.addEventListener('click',()=>{const on=!(this.furniture.legend&&this.furniture.title);this.setFurniture({legend:on,title:on});});
  const places=document.createElement('button');
  places.type='button';places.id='city-places-toggle';places.className='btn btn-ghost';
  places.textContent=t('Places');places.dataset.i18n='Places';
  places.title=t('Number the city’s sights on the map and list them in a key');places.dataset.i18nAttrs='title';
  places.setAttribute('aria-pressed','false');
  places.addEventListener('click',()=>this.setFurniture({places:!this.furniture.places}));
  this.placesToggle=places;
  const exp=document.createElement('button');
  exp.type='button';exp.id='city-export-open';exp.className='btn btn-secondary';
  exp.textContent=t('Export');exp.dataset.i18n='Export';
  exp.addEventListener('click',async()=>{
   const {openExportDialog}=await import('./city-export.js');
   openExportDialog(this,{opener:exp});
  });
  const tilt=document.createElement('button');
  tilt.type='button';tilt.id='city-oblique-open';tilt.className='btn btn-ghost';
  tilt.textContent=t('Tilted view');tilt.dataset.i18n='Tilted view';
  tilt.title=t('See the city tilted: its ground in relief, its buildings, walls and towers standing');tilt.dataset.i18nAttrs='title';
  tilt.setAttribute('aria-haspopup','dialog');
  tilt.addEventListener('click',async()=>{
   const {openObliqueDialog}=await import('./city-oblique.js');
   // Focus goes back to the More button: the menu the button sits in has closed.
   openObliqueDialog(this,{opener:this.moreMenu?.button||tilt});
  });
  // The less-used choices (the season, the sun, the tilted view) fold into a More menu,
  // so the strip is one row whatever the window: in two rows over the map it hid about
  // 110 px of the city's top.
  const menu=document.createElement('div');
  menu.className='city-view-more';
  const moreButton=document.createElement('button');
  moreButton.type='button';moreButton.id='city-view-more';moreButton.className='btn btn-ghost';
  moreButton.textContent=t('More');moreButton.dataset.i18n='More';
  moreButton.title=t('The season, the sun and the tilted view');moreButton.dataset.i18nAttrs='title';
  moreButton.setAttribute('aria-expanded','false');moreButton.setAttribute('aria-controls','city-view-more-items');
  const items=document.createElement('div');
  items.id='city-view-more-items';items.className='city-view-more-items';items.hidden=true;
  items.setAttribute('role','group');items.setAttribute('aria-label',t('More map choices'));items.dataset.i18nAttrs='aria-label';
  items.append(season,sun,tilt);
  const openMore=open=>{items.hidden=!open;moreButton.setAttribute('aria-expanded',String(open));};
  moreButton.addEventListener('click',()=>openMore(items.hidden));
  // Closed by a click anywhere else, by Escape, and once the tilted view opens.
  document.addEventListener('pointerdown',event=>{if(!items.hidden&&!menu.contains(event.target))openMore(false);});
  menu.addEventListener('keydown',event=>{if(event.key==='Escape'&&!items.hidden){openMore(false);moreButton.focus();}});
  tilt.addEventListener('click',()=>openMore(false));
  menu.append(moreButton,items);
  this.moreMenu={button:moreButton,items,open:openMore};
  bar.append(label,key,places,exp,menu);
  // The map's own pointer and key handling never sees clicks on its tools.
  for(const type of ['pointerdown','wheel','keydown'])bar.addEventListener(type,event=>event.stopPropagation());
  // Docked beside the map, it holds its place, greyed and out of reach, until the
  // first city: hidden, the toolbar grew a row and pushed the map down the moment
  // a city was drawn (the app's [hidden] rule outranks any keep-its-room rule).
  if(this.toolsHost){
   bar.classList.add('is-docked','is-waiting');bar.hidden=false;bar.inert=true;
   this.toolsHost.append(bar);
  }
  else this.host.append(bar);
  this.toolbar=bar;this.styleSelect=select;this.keyToggle=key;
  this._showStyle();
 }

 /* ---- input ---- */
 _listen(){
  const c=this.canvas;
  c.addEventListener('pointerdown',event=>{
   c.setPointerCapture(event.pointerId);
   this.pointers.set(event.pointerId,[event.offsetX,event.offsetY]);
   if(this.pointers.size===1)this.dragging={x:event.offsetX,y:event.offsetY,moved:0};
   else{this.dragging=null;this._pinch=this._spread();}
  });
  c.addEventListener('pointermove',event=>{
   if(this.pointers.has(event.pointerId))this.pointers.set(event.pointerId,[event.offsetX,event.offsetY]);
   if(this.pointers.size>1&&this._pinch){
    const now=this._spread();
    this.zoomAt(now.distance/this._pinch.distance,now.mid[0],now.mid[1]);
    this._pinch=now;
    return;
   }
   if(this.dragging){
    const dx=event.offsetX-this.dragging.x,dy=event.offsetY-this.dragging.y;
    this.dragging.moved+=Math.abs(dx)+Math.abs(dy);
    this.dragging.x=event.offsetX;this.dragging.y=event.offsetY;
    this.panBy(dx,dy);
    return;
   }
   this.dispatchEvent(new CustomEvent('hover',{detail:{point:this.toFrame(event.offsetX,event.offsetY)}}));
  });
  const end=event=>{
   const drag=this.dragging;
   this.pointers.delete(event.pointerId);
   if(this.pointers.size<2)this._pinch=null;
   if(this.pointers.size===0){
    this.dragging=null;
    if(drag&&drag.moved<4&&event.type==='pointerup')this._pick(event.offsetX,event.offsetY);
    this._settle();
   }
  };
  c.addEventListener('pointerup',end);
  c.addEventListener('pointercancel',end);
  c.addEventListener('wheel',event=>{
   event.preventDefault();
   // A trackpad pinch arrives as a wheel with ctrlKey and small deltas.
   const k=event.ctrlKey?.01:.0015,unit=event.deltaMode===1?16:1;
   this.zoomAt(Math.exp(-event.deltaY*unit*k),event.offsetX,event.offsetY);
  },{passive:false});
 }
 _spread(){
  const [a,b]=[...this.pointers.values()];
  return {distance:Math.max(1,Math.hypot(b[0]-a[0],b[1]-a[1])),mid:[(a[0]+b[0])/2,(a[1]+b[1])/2]};
 }
 async _pick(sx,sy){
  if(!this.header||!this.pool)return;
  const point=this.toFrame(sx,sy);
  try{
   const feature=await this.pool.run('pick',{point,reach:Math.max(1,3*this.mpp)},{priority:10});
   this.dispatchEvent(new CustomEvent('pick',{detail:{point,feature}}));
  }catch(error){if(!error.cancelled)this.dispatchEvent(new CustomEvent('error',{detail:error}));}
 }
 /** Arrow keys pan, + and − zoom, 0 fits. Returns true when the key was the view's. */
 handleKey(event){
  const step=80;
  const moves={ArrowLeft:[step,0],ArrowRight:[-step,0],ArrowUp:[0,step],ArrowDown:[0,-step]};
  if(moves[event.key]){this.panBy(...moves[event.key]);return true;}
  if(event.key==='+'||event.key==='='){this.zoomBy(1.5);return true;}
  if(event.key==='-'||event.key==='−'||event.key==='_'){this.zoomBy(1/1.5);return true;}
  if(event.key==='0'){this.fit();return true;}
  return false;
 }
 destroy(){
  clearTimeout(this._settleTimer);
  clearTimeout(this._legendTimer);
  clearTimeout(this._namesTimer);
  this._resize.disconnect();
  this.clearCache();
  this.canvas.remove();
  this.overlay.remove();
  this.toolbar?.remove();
 }
}

/* An operation moved down the page by dy pixels (furniture placed below the tools). */
function shiftOp(op,dx,dy){
 const s=op.source,move=([x,y])=>[x+dx,y+dy];
 if(op.kind==='text')return {...op,items:op.items.map(i=>({...i,x:i.x+dx,y:i.y+dy}))};
 if(s.points){const p=Float32Array.from(s.points);const step=op.kind==='symbols'?2:3;for(let k=0;k<p.length;k+=step){p[k]+=dx;p[k+1]+=dy;}return {...op,source:{...s,points:p}};}
 if(s.segments){const p=Float32Array.from(s.segments);for(let k=0;k<p.length;k+=2){p[k]+=dx;p[k+1]+=dy;}return {...op,source:{...s,segments:p}};}
 return {...op,source:{...s,rings:s.rings.map(r=>r.map(move))}};
}

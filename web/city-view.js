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
 * Events (EventTarget): 'viewport' {centre, mpp, box, z, lod}; 'pick' {point, feature};
 * 'hover' {point}; 'tile' {key, ms}.
 */
import {tileSquare,maxZoom,tileBox,tileKey,TILE_PX} from './cartovox-city-tiles.js';
import {STYLES,lodFor} from './cartovox-city-paint.js';

/* 256 tiles of 512 × 512 RGBA: the 256 MB the plan's tile cache allows. */
const MAX_TILES=256;
const GESTURE_IDLE_MS=160;
const METRIC_KEEP=600;

export class CityView extends EventTarget{
 constructor(host,{pool,style='plan',maxTiles=MAX_TILES}={}){
  super();
  this.host=host;this.pool=pool;this.style=style;this.maxTiles=maxTiles;
  this.canvas=document.createElement('canvas');
  this.canvas.className='city-view-canvas';
  host.appendChild(this.canvas);
  this.ctx=this.canvas.getContext('2d',{alpha:false});
  this.header=null;this.centre=[0,0];this.mpp=1;this.settledZ=0;
  this.cache=new Map();this.pending=new Map();
  this.dragging=null;this.pointers=new Map();this.gestureUntil=0;this.frameQueued=false;
  this.metrics={frameMs:[],tileMs:[],tilesDrawn:0,fallbackDraws:0};
  this._listen();
  this._resize=new ResizeObserver(()=>this.requestFrame());
  this._resize.observe(host);
 }

 /** Show a document whose tile workers are already loaded with it. */
 open(header){
  this.header=header;
  this.clearCache();
  this.fit();
 }
 clearCache(){
  for(const {bitmap} of this.cache.values())bitmap.close?.();
  this.cache.clear();
  for(const request of this.pending.values())request.cancel();
  this.pending.clear();
 }
 setStyle(style){this.style=style;this.requestFrame();}
 /** After a header change (an edit bumps district revisions), redraw what changed. */
 refresh(header){this.header=header;this.requestFrame();}

 get size(){return [Math.max(1,this.host.clientWidth),Math.max(1,this.host.clientHeight)];}
 get dpr(){return Math.max(1,Math.min(3,globalThis.devicePixelRatio||1));}

 fit(){
  if(!this.header)return;
  const [x,y,w,h]=this.header.frame.extent,[cw,ch]=this.size;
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
  const before=this.toFrame(sx,sy),{min,max}=this._limits();
  this.mpp=Math.max(min,Math.min(max,this.mpp/factor));
  const after=this.toFrame(sx,sy);
  this.centre=[this.centre[0]+before[0]-after[0],this.centre[1]+before[1]-after[1]];
  this._gesture();
 }
 zoomBy(factor){const [cw,ch]=this.size;this.zoomAt(factor,cw/2,ch/2);this._settle();}
 panBy(dx,dy){
  if(!this.header)return;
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
 }
 get gesturing(){return !!this.dragging||this.pointers.size>1||performance.now()<this.gestureUntil;}
 _changed(){
  this.requestFrame();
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
  const job=this.pool.submit('tile',{z,x,y,style:this.style},{priority});
  this.pending.set(key,job);
  job.promise.then(({bitmap,ms})=>{
   this.pending.delete(key);
   this.cache.set(key,{bitmap,z,x,y});
   while(this.cache.size>this.maxTiles){
    const [oldest,entry]=this.cache.entries().next().value;
    entry.bitmap.close?.();this.cache.delete(oldest);
   }
   this.metrics.tileMs.push(ms);
   if(this.metrics.tileMs.length>METRIC_KEEP)this.metrics.tileMs.shift();
   this.dispatchEvent(new CustomEvent('tile',{detail:{key,ms}}));
   this.requestFrame();
  },error=>{this.pending.delete(key);if(!error.cancelled)this.dispatchEvent(new CustomEvent('error',{detail:error}));});
 }

 draw(){
  const started=performance.now();
  const [cw,ch]=this.size,dpr=this.dpr,ctx=this.ctx;
  const W=Math.round(cw*dpr),H=Math.round(ch*dpr);
  if(this.canvas.width!==W||this.canvas.height!==H){this.canvas.width=W;this.canvas.height=H;}
  ctx.setTransform(1,0,0,1,0,0);
  ctx.fillStyle=(STYLES[this.style]||STYLES.plan).paper;
  ctx.fillRect(0,0,W,H);
  if(!this.header)return;
  if(!this.gesturing)this.settledZ=this.idealZoom();
  const z=this.settledZ,[sx,sy,side]=tileSquare(this.header),size=side/2**z,range=this._visible(z);
  const wanted=new Set(),centreTile=[(this.centre[0]-sx)/size,(this.centre[1]-sy)/size];
  ctx.imageSmoothingEnabled=true;
  for(let y=range.y0;y<=range.y1;y++)for(let x=range.x0;x<=range.x1;x++){
   const key=tileKey(this.header,this.style,z,x,y);
   wanted.add(key);
   const hit=this._cached(key);
   if(hit){this._blit(hit.bitmap,tileBox(this.header,z,x,y).box,null);this.metrics.tilesDrawn++;continue;}
   // Not drawn yet: the nearest coarser tile, scaled, stands in for it.
   for(let k=1;k<=z;k++){
    const pz=z-k,px=x>>k,py=y>>k,parent=this._cached(tileKey(this.header,this.style,pz,px,py));
    if(!parent)continue;
    const pBox=tileBox(this.header,pz,px,py).box,share=TILE_PX/2**k;
    const crop=[(x-(px<<k))*share,(y-(py<<k))*share,share,share];
    this._blit(parent.bitmap,tileBox(this.header,z,x,y).box,crop,pBox);
    this.metrics.fallbackDraws++;
    break;
   }
   this._request(key,z,x,y,-Math.hypot(x+.5-centreTile[0],y+.5-centreTile[1]));
  }
  // Tiles no longer on screen that have not started are dropped from the queue.
  for(const [key,job] of this.pending)if(!wanted.has(key)){job.cancel();this.pending.delete(key);}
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
  if(!this.pool)return;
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
  this._resize.disconnect();
  this.clearCache();
  this.canvas.remove();
 }
}

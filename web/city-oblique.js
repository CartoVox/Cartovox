/* SPDX-License-Identifier: MIT
 * CartoVox tilted city (Delta V15): the dialog that shows the city plan from an oblique
 * camera, its ground in relief and its buildings, walls and towers standing, and saves a
 * picture of it. Opened from the city view's "Tilted view" button (city-view.js); nothing
 * of it loads before.
 *
 * The plan and its heights are drawn once, in parts, by the tile workers (the 'oblique'
 * action, cartovox-city-oblique.js sheetPart) and handed to one camera worker
 * (city-oblique-worker.js). Tilting and turning only project that sheet again: while a
 * slider moves or the picture is dragged the camera paints without its supersample, and
 * once the hand rests it paints the finished picture.
 */
import {WorkerPool} from './cartovox-city-pool.js';
import {faceColours,DEFAULT_PITCH,MAX_PITCH,SUPERSAMPLE,SKIES,SKY_IDS} from './cartovox-city-oblique.js';
import {SEASONS,seasonOf,withSeason} from './cartovox-city-art-styles.js';
import {exportArea,saveBlob} from './city-export.js';

/* The area the tilted view draws, never past the city's ground: only the
   ground has heights to tilt, so the screen's margins beyond it stood flat
   and upright beside the tilted city. */
function tiltedArea(view,which){
 const box=exportArea(view,which),[x,y,w,h]=view.header.frame.extent;
 const clipped=[Math.max(box[0],x),Math.max(box[1],y),Math.min(box[2],x+w),Math.min(box[3],y+h)];
 return clipped[2]>clipped[0]&&clipped[3]>clipped[1]?clipped:[x,y,x+w,y+h];
}
// A figure from toFixed in the reader's decimal mark (web/formatting.js).
const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

const t=(key,values={})=>{
 const live=globalThis.__atlasInterfaceLanguage;
 return live?live.t(key,values):key.replace(/\{(\w+)\}/g,(whole,name)=>name in values?String(values[name]):whole);
};
const number=v=>Math.round(v).toLocaleString(document.documentElement.lang||undefined);

/** A sheet is drawn by the tile workers in squares of this many pixels. */
const PART=1024;
/** The preview's sheet, at most this many pixels across its diagonal. */
const PREVIEW_MAX=1600;
/** Picture sizes the dialog saves, pixels across the plan's diagonal. */
export const PICTURE_SIDES=[2048,4096];
const SETTLE_MS=150;
const SEASON_NAMES={spring:'Spring',summer:'Summer',autumn:'Autumn',winter:'Winter'};

let camera=null;
function cameraWorker(){
 camera=camera||new WorkerPool(new URL('./city-oblique-worker.js',import.meta.url),{size:1,name:'city-oblique'});
 return camera;
}

/**
 * The plan of `area` (frame metres) and its heights, `side` pixels across the area's
 * diagonal (so the plan fits the picture however it is turned), drawn by the view's tile
 * workers. Returns the sheet the camera worker holds.
 */
export async function drawSheet(view,{area,side,labels=false,signal=null,style=view.style}){
 const aw=area[2]-area[0],ah=area[3]-area[1],mpp=Math.hypot(aw,ah)/side;
 const width=Math.max(2,Math.round(aw/mpp)),height=Math.max(2,Math.round(ah/mpp));
 const pixels=new Uint8ClampedArray(width*height*4),ground=new Float32Array(width*height);
 const lift=new Uint8Array(width*height),kind=new Uint8Array(width*height);
 const job={area:[area[0],area[1],area[0]+width*mpp,area[1]+height*mpp],width,height,style,labels};
 const parts=[];
 for(let y=0;y<height;y+=PART)for(let x=0;x<width;x+=PART)parts.push([x,y,Math.min(PART,width-x),Math.min(PART,height-y)]);
 await Promise.all(parts.map(part=>{
  const request=view.pool.submit('oblique',{...job,part},{priority:-5});
  signal?.cancels.add(request.cancel);
  return request.promise.then(r=>{
   const [x,y,w,h]=part;
   for(let q=0;q<h;q++){
    const at=(y+q)*width+x;
    pixels.set(r.pixels.subarray(4*q*w,4*(q+1)*w),4*at);
    ground.set(r.ground.subarray(q*w,(q+1)*w),at);
    lift.set(r.lift.subarray(q*w,(q+1)*w),at);
    kind.set(r.kind.subarray(q*w,(q+1)*w),at);
   }
  }).finally(()=>signal?.cancels.delete(request.cancel));
 }));
 return {width,height,mpp,pixels,ground,lift,kind,faces:faceColours(style)};
}

/** Hand a sheet to the camera worker under `key`, in its 'preview' or 'save' slot. */
async function holdSheet(key,sheet,slot='preview'){
 await cameraWorker().run('sheet',{key,slot,...sheet},{transfer:[sheet.pixels.buffer,sheet.ground.buffer,sheet.lift.buffer,sheet.kind.buffer]});
}

function el(tag,attrs={},...children){
 const node=document.createElement(tag);
 for(const [k,v] of Object.entries(attrs)){
  if(k==='text'){node.textContent=t(v);node.dataset.i18n=v;}
  else if(k==='html')node.innerHTML=v;
  else if(v===true)node.setAttribute(k,'');
  else if(v!==false&&v!=null)node.setAttribute(k,v);
 }
 node.append(...children);
 return node;
}
function option(value,label,values){const o=el('option',{value});o.textContent=t(label,values);if(!values)o.dataset.i18n=label;return o;}
function slider(id,label,min,max,step,value){
 const input=el('input',{type:'range',id,min:String(min),max:String(max),step:String(step),value:String(value)});
 const shown=el('output',{for:id,class:'city-oblique-value'});
 return {input,shown,row:el('label',{class:'city-oblique-slider'},el('span',{text:label}),input,shown)};
}

let dialog=null;

/** Open the tilted view of a city view. */
export function openObliqueDialog(view,{opener=null}={}){
 if(!view.header)return null;
 dialog?.remove();
 const area=el('select',{id:'city-oblique-area'},option('view','What is on screen'),option('city','The whole city'));
 const pitch=slider('city-oblique-pitch','Camera tilt',0,MAX_PITCH,1,DEFAULT_PITCH);
 const turn=slider('city-oblique-turn','Camera turn',0,359,1,0);
 const relief=slider('city-oblique-relief','Ground relief',1,10,.5,2);
 const raise=slider('city-oblique-raise','Building height',1,3,.25,1);
 const names=el('input',{type:'checkbox',id:'city-oblique-names'});
 // The sky behind the city and the light on it; the season it is drawn in (the city
 // view's own to begin with). A style with no seasons keeps its one look.
 const sky=el('select',{id:'city-oblique-sky',title:t('The sky behind the city and the light on it: the fronts turned to a low sun are lit, those turned away shaded'),'data-i18n-attrs':'title'});
 for(const id of SKY_IDS)sky.append(option(id,SKIES[id].label));
 const [base,shownSeason]=seasonOf(view.style);
 const season=el('select',{id:'city-oblique-season'});
 for(const id of SEASONS)season.append(option(id,SEASON_NAMES[id]));
 season.value=shownSeason;
 season.disabled=withSeason(base,'winter')===base;
 const size=el('select',{id:'city-oblique-size'});
 for(const side of PICTURE_SIDES)size.append(option(String(side),'{pixels} pixels across',{pixels:number(side)}));
 const canvas=el('canvas',{id:'city-oblique-canvas',class:'city-oblique-canvas',tabindex:'0',role:'img',
  'aria-label':t('Tilted view of the city. Drag or use the arrow keys to turn and tilt it.'),'data-i18n-attrs':'aria-label'});
 const stage=el('div',{class:'city-oblique-stage','aria-busy':'true'},canvas);
 const note=el('p',{class:'city-export-note',id:'city-oblique-note',role:'status'});
 const statement=el('p',{class:'city-export-note',id:'city-oblique-statement'});
 const save=el('button',{type:'button',class:'btn btn-primary',id:'city-oblique-save',text:'Save picture'});
 const close=el('button',{type:'button',class:'btn btn-ghost','data-panel-close':true,'aria-label':t('Close tilted view'),'data-i18n-attrs':'aria-label',html:'&times;'});
 const body=el('div',{class:'city-oblique-body'},
  el('div',{class:'city-export-head'},el('h2',{id:'city-oblique-title',text:'Tilted view'}),close),
  stage,
  el('div',{class:'city-oblique-controls'},
   el('label',{},el('span',{text:'Area'}),area),
   el('label',{},el('span',{text:'Sky and light'}),sky),
   el('label',{},el('span',{text:'Season'}),season),
   pitch.row,turn.row,relief.row,raise.row,
   el('label',{class:'city-export-check'},names,el('span',{text:'Names on the ground'}))),
  statement,note,
  el('div',{class:'city-export-actions'},el('label',{class:'city-oblique-size'},el('span',{text:'Picture'}),size),save));
 dialog=el('dialog',{class:'city-export city-oblique','aria-labelledby':'city-oblique-title',id:'city-oblique'},body);
 document.body.append(dialog);

 const state={key:null,sheet:null,drawing:null,projecting:false,wanted:null,settle:null,bitmap:null,closed:false,signal:{cancels:new Set()}};
 view.lastOblique=null;
 // The sun the city view lights the city from (its Sun setting): its fronts are lit by it too.
 const sun=()=>view.light?.shadows===false?null:Number(view.light?.sun??315);
 const styleShown=()=>withSeason(base,season.value);
 const values=()=>({pitch:Number(pitch.input.value),turn:Number(turn.input.value),relief:Number(relief.input.value),raise:Number(raise.input.value),
  sky:sky.value,sun:sun()});
 const describe=()=>{
  const v=values();
  pitch.shown.textContent=`${v.pitch}°`;turn.shown.textContent=`${v.turn}°`;
  relief.shown.textContent=`${v.relief}×`;raise.shown.textContent=`${v.raise}×`;
  statement.textContent=t('Tilted {pitch}° and turned {turn}°. The ground is raised {relief}× life size and the buildings {raise}× their height. Distances across the picture are the plan’s; nothing in it can be measured.',
   {pitch:v.pitch,turn:v.turn,relief:v.relief,raise:v.raise});
 };

 function paint(){
  const bitmap=state.bitmap;
  const box=stage.getBoundingClientRect(),dpr=Math.max(1,Math.min(3,globalThis.devicePixelRatio||1));
  const cw=Math.max(1,Math.round(box.width*dpr)),ch=Math.max(1,Math.round(box.height*dpr));
  if(canvas.width!==cw||canvas.height!==ch){canvas.width=cw;canvas.height=ch;}
  const ctx=canvas.getContext('2d');
  ctx.clearRect(0,0,cw,ch);
  if(!bitmap)return;
  const k=Math.min(cw/bitmap.width,ch/bitmap.height);
  const w=bitmap.width*k,h=bitmap.height*k;
  ctx.imageSmoothingQuality='high';
  ctx.drawImage(bitmap,(cw-w)/2,(ch-h)/2,w,h);
 }

 /* Project the held sheet; while one projection runs, only the newest request waits. */
 async function project(over){
  if(!state.key)return;
  state.wanted={...values(),over};
  if(state.projecting)return;
  state.projecting=true;
  try{
   while(state.wanted&&!state.closed){
    const job=state.wanted,key=state.key;
    state.wanted=null;
    const result=await cameraWorker().run('project',{key,...job});
    if(state.closed||key!==state.key){result.bitmap.close?.();continue;}
    state.bitmap?.close?.();
    state.bitmap=result.bitmap;
    paint();
    view.lastOblique={...view.lastOblique,width:result.width,height:result.height,projectMs:Math.round(result.ms),over:job.over,...job};
    if(job.over===SUPERSAMPLE)stage.setAttribute('aria-busy','false');
   }
  }catch(error){
   if(!state.closed)note.textContent=t('The tilted view could not be drawn: {error}',{error:error.message||String(error)});
  }finally{state.projecting=false;}
 }
 /* A control moved: a quick picture now, the finished one once the hand rests. */
 function moved(){
  describe();
  stage.setAttribute('aria-busy','true');
  project(1);
  clearTimeout(state.settle);
  state.settle=setTimeout(()=>project(SUPERSAMPLE),SETTLE_MS);
 }

 /* Draw the sheet for the chosen area: the plan and its heights. */
 async function sheet(){
  const box=stage.getBoundingClientRect(),dpr=Math.max(1,Math.min(3,globalThis.devicePixelRatio||1));
  const side=Math.min(PREVIEW_MAX,Math.max(512,Math.round(Math.max(box.width,box.height)*dpr)));
  const target=tiltedArea(view,area.value),labels=names.checked;
  const style=styleShown();
  const key=JSON.stringify([target,side,style,labels,view.header.revision,(view.header.plan?.districts||[]).map(d=>`${d.id}@${d.revision}`)]);
  stage.setAttribute('aria-busy','true');
  note.textContent=t('Drawing the plan and its heights…');
  const drawing=state.drawing=key;
  const started=performance.now();
  try{
   const drawn=await drawSheet(view,{area:target,side,labels,signal:state.signal,style});
   if(state.closed||state.drawing!==drawing)return;
   const sheetMs=performance.now()-started;
   await holdSheet(key,drawn);
   state.key=key;
   view.lastOblique={sheetMs:Math.round(sheetMs),sheet:[drawn.width,drawn.height],mpp:drawn.mpp};
   note.textContent=t('Drag the picture, or use the arrow keys, to turn and tilt the city.');
   await project(SUPERSAMPLE);
  }catch(error){
   if(!state.closed&&!error.cancelled)note.textContent=t('The tilted view could not be drawn: {error}',{error:error.message||String(error)});
  }
 }

 for(const s of [pitch,turn,relief,raise])s.input.addEventListener('input',moved);
 area.addEventListener('change',sheet);
 names.addEventListener('change',sheet);
 season.addEventListener('change',sheet);
 sky.addEventListener('change',moved);

 // Drag across to turn, up and down to tilt.
 let drag=null;
 canvas.addEventListener('pointerdown',event=>{canvas.setPointerCapture(event.pointerId);drag={x:event.clientX,y:event.clientY,turn:Number(turn.input.value),pitch:Number(pitch.input.value)};});
 canvas.addEventListener('pointermove',event=>{
  if(!drag)return;
  const turned=Math.round(drag.turn-(event.clientX-drag.x)*.4),tilted=Math.round(drag.pitch+(event.clientY-drag.y)*.25);
  turn.input.value=String(((turned%360)+360)%360);
  pitch.input.value=String(Math.max(0,Math.min(MAX_PITCH,tilted)));
  moved();
 });
 const release=()=>{drag=null;};
 canvas.addEventListener('pointerup',release);
 canvas.addEventListener('pointercancel',release);
 canvas.addEventListener('keydown',event=>{
  const step={ArrowLeft:[15,0],ArrowRight:[-15,0],ArrowUp:[0,-5],ArrowDown:[0,5]}[event.key];
  if(!step)return;
  event.preventDefault();
  turn.input.value=String((((Number(turn.input.value)+step[0])%360)+360)%360);
  pitch.input.value=String(Math.max(0,Math.min(MAX_PITCH,Number(pitch.input.value)+step[1])));
  moved();
 });

 save.addEventListener('click',async()=>{
  if(!state.key)return;
  save.disabled=true;
  const started=performance.now(),side=Number(size.value);
  note.textContent=t('Drawing the picture…');
  try{
   const target=tiltedArea(view,area.value),key=`${state.key}|save|${side}`;
   const drawn=await drawSheet(view,{area:target,side,labels:names.checked,signal:state.signal,style:styleShown()});
   await holdSheet(key,drawn,'save');
   const {bytes,width,height}=await cameraWorker().run('png',{key,...values(),over:SUPERSAMPLE});
   if(state.closed)return;
   const blob=new Blob([bytes],{type:'image/png'});
   const name=(String(view.header.name||'City').replace(/[\\/:*?"<>|]+/g,' ').trim().slice(0,80))||'City';
   const filename=`${name} (${t('tilted view')}).png`;
   saveBlob(blob,filename);
   view.lastOblique={...view.lastOblique,saved:{width,height,bytes:blob.size,ms:Math.round(performance.now()-started)}};
   note.textContent=t('Saved {name} ({width} × {height} pixels) in {seconds} s.',{name:filename,width:number(width),height:number(height),seconds:decimalText(((performance.now()-started)/1000).toFixed(1))});
  }catch(error){
   if(!state.closed&&!error.cancelled)note.textContent=t('The picture could not be made: {error}',{error:error.message||String(error)});
  }finally{save.disabled=false;}
 });

 const resize=new ResizeObserver(()=>paint());
 resize.observe(stage);
 close.addEventListener('click',()=>dialog.close());
 dialog.addEventListener('close',()=>{
  state.closed=true;
  clearTimeout(state.settle);
  for(const cancel of state.signal.cancels)cancel();
  resize.disconnect();
  state.bitmap?.close?.();
  dialog.remove();dialog=null;
  opener?.focus();
 });
 describe();
 dialog.showModal();
 sheet();
 return dialog;
}

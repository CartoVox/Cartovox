/* SPDX-License-Identifier: MIT
 * CartoVox isometric & tilted city (TT-5 / Delta V15): the dialog that shows the city
 * from Scene Studio's 2:1 isometric camera or a free oblique camera, with ground relief,
 * purpose-driven building heights, roofs in the city's active look, walls, towers and
 * real 3D cast shadows, and exports up to 4K PNG. Opened from the city view's More menu
 * (city-view.js) or Export dialog (city-export.js); nothing of it loads before.
 */
import {WorkerPool} from './cartovox-city-pool.js';
import {
 faceColours,DEFAULT_PITCH,MAX_PITCH,SUPERSAMPLE,SKIES,SKY_IDS,
 ISO_CAMERA,LIFT_SCALE,isoBestCorner,isoCornerTurn,autoRelief,
} from './cartovox-city-oblique.js';
import {SEASONS,seasonOf,withSeason,styleFor} from './cartovox-city-art-styles.js';
import {exportArea,saveBlob} from './city-export.js';

/* The area the tilted/isometric view draws, never past the city's ground. */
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
const cornerWord=corner=>({'south-east':t('south-east'),'north-east':t('north-east'),
 'north-west':t('north-west'),'south-west':t('south-west')})[corner]||corner;

/** A sheet is drawn by the tile workers in parts of at most this many pixels a side, and
    split in two each way once it is twice MIN_PART across. */
const PART=1024,MIN_PART=256;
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
 * The plan of `area` (frame metres) and its decimetre 3D heights, `side` pixels across
 * the area's diagonal, drawn in `style` by the view's tile workers.
 */
export async function drawSheet(view,{area,side,labels=false,signal=null,style=view.style,planShadows=false}){
 const aw=area[2]-area[0],ah=area[3]-area[1],mpp=Math.hypot(aw,ah)/side;
 const width=Math.max(2,Math.round(aw/mpp)),height=Math.max(2,Math.round(ah/mpp));
 const pixels=new Uint8ClampedArray(width*height*4),ground=new Float32Array(width*height);
 const lift=new Uint16Array(width*height),eaves=new Uint16Array(width*height),kind=new Uint8Array(width*height),wet=new Uint16Array(width*height);
 const job={area:[area[0],area[1],area[0]+width*mpp,area[1]+height*mpp],width,height,style,labels,planShadows};
 // Parts of even size, at least two each way on a sheet of any size, so the tile workers
 // (up to four) share the work: one part of 1024 pixels and three slivers left one worker
 // drawing nearly the whole sheet.
 const across=Math.max(width>=2*MIN_PART?2:1,Math.ceil(width/PART)),down=Math.max(height>=2*MIN_PART?2:1,Math.ceil(height/PART));
 const partW=Math.ceil(width/across),partH=Math.ceil(height/down),parts=[];
 for(let y=0;y<height;y+=partH)for(let x=0;x<width;x+=partW)parts.push([x,y,Math.min(partW,width-x),Math.min(partH,height-y)]);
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
    eaves.set(r.eaves.subarray(q*w,(q+1)*w),at);
    kind.set(r.kind.subarray(q*w,(q+1)*w),at);
    wet.set(r.wet.subarray(q*w,(q+1)*w),at);
   }
  }).finally(()=>signal?.cancels.delete(request.cancel));
 }));
 return {width,height,mpp,pixels,ground,lift,eaves,kind,wet,liftScale:LIFT_SCALE,faces:faceColours(style)};
}

/** Hand a sheet to the camera worker under `key`, in its 'preview' or 'save' slot. */
async function holdSheet(key,sheet,slot='preview'){
 await cameraWorker().run('sheet',{key,slot,...sheet},
  {transfer:[sheet.pixels.buffer,sheet.ground.buffer,sheet.lift.buffer,sheet.eaves.buffer,sheet.kind.buffer,sheet.wet.buffer]});
}

/**
 * Export a 2:1 isometric PNG of `area` in the city's active look (default 4K = 4,096 px
 * across the plan's diagonal), using the shared isometric camera and 3D cast shadows.
 */
export async function exportIsometricPng(view,{
 area,side=4096,corner='auto',relief=null,raise=1,sky='none',labels=false,shadows=true,style=view.style,signal=null,
}={}){
 const started=performance.now();
 const [x,y,w,h]=view.header.frame.extent;
 const raw=area||[x,y,x+w,y+h];
 const clipped=[Math.max(raw[0],x),Math.max(raw[1],y),Math.min(raw[2],x+w),Math.min(raw[3],y+h)];
 const target=clipped[2]>clipped[0]&&clipped[3]>clipped[1]?clipped:[x,y,x+w,y+h];
 const sun=view.light?.shadows===false?null:Number(view.light?.sun??315);
 const cast3d=!!shadows&&sun!==null;
 const drawn=await drawSheet(view,{area:target,side,labels,signal,style});
 // The ground raised so its hills read on the block, unless the caller set it.
 if(!Number.isFinite(relief))relief=autoRelief(drawn);
 const key=`iso-export|${style}|${side}|${Date.now()}`;
 await holdSheet(key,drawn,'save');
 const res=await cameraWorker().run('png',{key,camera:'isometric',corner,relief,raise,sky,sun,shadows:cast3d,over:SUPERSAMPLE});
 return {
  parts:[res.bytes],type:'image/png',ext:'png',label:t('isometric view'),
  width:res.width,height:res.height,corner:res.corner,style,ms:Math.round(performance.now()-started),
 };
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
function slider(id,label,min,max,step,value,title){
 const input=el('input',{type:'range',id,min:String(min),max:String(max),step:String(step),value:String(value),
  ...(title?{title:t(title),'data-i18n-attrs':'title'}:{})});
 const shown=el('output',{for:id,class:'city-oblique-value'});
 return {input,shown,row:el('label',{class:'city-oblique-slider'},el('span',{text:label}),input,shown)};
}

let dialog=null;

/* Is the app in a light theme (its colour scheme, city-builder.html's head script)? */
const lightPage=()=>(document.documentElement.style.colorScheme||getComputedStyle(document.documentElement).colorScheme||'').includes('light');
/* A soft neutral backdrop behind the block, lighter at its middle, in the app's theme. */
function backdrop(ctx,cw,ch){
 const light=lightPage(),glow=ctx.createRadialGradient(cw/2,ch*.42,0,cw/2,ch*.42,Math.hypot(cw,ch)*.62);
 glow.addColorStop(0,light?'#f7f4ee':'#33353b');
 glow.addColorStop(1,light?'#ddd7cc':'#17181c');
 ctx.fillStyle=glow;
 ctx.fillRect(0,0,cw,ch);
}

/** Open the isometric or tilted view of a city view. */
export function openObliqueDialog(view,{opener=null,camera:initialCamera='oblique'}={}){
 if(!view.header)return null;
 dialog?.remove();
 const isIsoStart=initialCamera==='isometric';
 const sun=()=>view.light?.shadows===false?null:Number(view.light?.sun??315);
 let isoCorner=isoBestCorner(sun()??315);

 const cameraSelect=el('select',{id:'city-oblique-camera',
  title:t('Switch between the shared 2:1 isometric camera and a free tilted camera'),'data-i18n-attrs':'title'},
  option('isometric','Isometric (2:1)'),option('oblique','Tilted (free)'));
 cameraSelect.value=isIsoStart?'isometric':'oblique';

 const turnLeft=el('button',{type:'button',class:'btn btn-ghost',id:'city-oblique-turn-left',text:'Turn left',
  title:t('See the city from the next corner to the left'),'data-i18n-attrs':'title'});
 const turnRight=el('button',{type:'button',class:'btn btn-ghost',id:'city-oblique-turn-right',text:'Turn right',
  title:t('See the city from the next corner to the right'),'data-i18n-attrs':'title'});
 const cornerText=el('span',{id:'city-oblique-corner',class:'city-oblique-corner'});
 const isoBar=el('div',{class:'city-oblique-iso-bar',hidden:!isIsoStart},turnLeft,turnRight,cornerText);

 const area=el('select',{id:'city-oblique-area',
  title:t('Draw what is on screen or the whole city'),'data-i18n-attrs':'title'},
  option('view','What is on screen'),option('city','The whole city'));
 if(isIsoStart)area.value='city';
 const pitch=slider('city-oblique-pitch','Camera tilt',0,MAX_PITCH,1,DEFAULT_PITCH,'Tilt the camera from straight down to a low panorama');
 const turn=slider('city-oblique-turn','Camera turn',0,359,1,0,'Turn the city around its centre');
 const relief=slider('city-oblique-relief','Ground relief',1,10,.5,2,'Exaggerate terrain hills and valleys');
 // The relief follows the city's own ground (autoRelief) until the author moves it.
 let reliefSet=false;
 relief.input.addEventListener('input',()=>{reliefSet=true;});
 const raise=slider('city-oblique-raise','Building height',1,3,.25,1,'Scale building, wall and tower heights');
 const shadowsBox=el('input',{type:'checkbox',id:'city-oblique-shadows',
  title:t('Cast 3D shadows from buildings, roofs and walls under the city’s sun'),'data-i18n-attrs':'title'});
 shadowsBox.checked=true;
 const names=el('input',{type:'checkbox',id:'city-oblique-names',
  title:t('Draw place and street names on the ground'),'data-i18n-attrs':'title'});

 const sky=el('select',{id:'city-oblique-sky',title:t('The sky behind the city and the light on it: the fronts turned to a low sun are lit, those turned away shaded'),'data-i18n-attrs':'title'});
 for(const id of SKY_IDS)sky.append(option(id,SKIES[id].label));
 const [base,shownSeason]=seasonOf(view.style);
 const season=el('select',{id:'city-oblique-season',
  title:t('Draw the city in a different season while keeping its look'),'data-i18n-attrs':'title'});
 for(const id of SEASONS)season.append(option(id,SEASON_NAMES[id]));
 season.value=shownSeason;
 season.disabled=withSeason(base,'winter')===base;

 const size=el('select',{id:'city-oblique-size',
  title:t('Export width across the plan’s diagonal'),'data-i18n-attrs':'title'});
 for(const side of PICTURE_SIDES)size.append(option(String(side),'{pixels} pixels across',{pixels:number(side)}));
 size.value=String(isIsoStart?4096:PICTURE_SIDES[0]);

 const canvas=el('canvas',{id:'city-oblique-canvas',class:'city-oblique-canvas',tabindex:'0',role:'img',
  'aria-label':t('Tilted view of the city. Drag or use the arrow keys to turn and tilt it.'),'data-i18n-attrs':'aria-label'});
 const stage=el('div',{class:'city-oblique-stage','aria-busy':'true'},canvas);
 const note=el('p',{class:'city-export-note',id:'city-oblique-note',role:'status'});
 const statement=el('p',{class:'city-export-note',id:'city-oblique-statement'});
 const save=el('button',{type:'button',class:'btn btn-primary',id:'city-oblique-save',text:'Save picture',
  title:t('Export the current view as a high-resolution PNG'),'data-i18n-attrs':'title'});
 const close=el('button',{type:'button',class:'btn btn-ghost','data-panel-close':true,'aria-label':t('Close tilted view'),'data-i18n-attrs':'aria-label',html:'&times;'});
 const titleEl=el('h2',{id:'city-oblique-title',text:isIsoStart?'Isometric view':'Tilted view'});

 const body=el('div',{class:'city-oblique-body'},
  el('div',{class:'city-export-head'},titleEl,close),
  stage,
  el('div',{class:'city-oblique-controls'},
   el('label',{},el('span',{text:'Camera'}),cameraSelect),
   isoBar,
   el('label',{},el('span',{text:'Area'}),area),
   el('label',{},el('span',{text:'Sky and light'}),sky),
   el('label',{},el('span',{text:'Season'}),season),
   pitch.row,turn.row,relief.row,raise.row,
   el('label',{class:'city-export-check'},shadowsBox,el('span',{text:'Cast shadows'})),
   el('label',{class:'city-export-check'},names,el('span',{text:'Names on the ground'}))),
  statement,note,
  el('div',{class:'city-export-actions'},el('label',{class:'city-oblique-size'},el('span',{text:'Picture'}),size),save));
 dialog=el('dialog',{class:'city-export city-oblique','aria-labelledby':'city-oblique-title',id:'city-oblique'},body);
 document.body.append(dialog);

 const state={key:null,sheet:null,drawing:null,projecting:false,wanted:null,settle:null,bitmap:null,closed:false,signal:{cancels:new Set()}};
 view.lastOblique=null;
 // Preserve the city's full look key (look, culture and mood) when changing season.
 const styleShown=()=>withSeason(view.style,season.value);
 const isIso=()=>cameraSelect.value==='isometric';
 const values=()=>({
  camera:cameraSelect.value,
  corner:isoCorner,
  pitch:isIso()?ISO_CAMERA.pitch:Number(pitch.input.value),
  turn:isIso()?isoCornerTurn(isoCorner):Number(turn.input.value),
  relief:Number(relief.input.value),
  raise:Number(raise.input.value),
  sky:sky.value,
  sun:sun(),
  shadows:shadowsBox.checked,
 });
 const syncModeControls=()=>{
  const iso=isIso();
  isoBar.hidden=!iso;
  pitch.row.hidden=iso;
  turn.row.hidden=iso;
  const heading=iso?'Isometric view':'Tilted view';
  titleEl.textContent=t(heading);
  titleEl.dataset.i18n=heading;
 };
 const describe=()=>{
  syncModeControls();
  const v=values(),lookLabel=t(styleFor(styleShown()).label);
  pitch.shown.textContent=`${v.pitch}°`;turn.shown.textContent=`${v.turn}°`;
  relief.shown.textContent=`${v.relief}×`;raise.shown.textContent=`${v.raise}×`;
  cornerText.textContent=t('Seen from the {corner}',{corner:cornerWord(ISO_CAMERA.corners[isoCorner])});
  if(isIso()){
   statement.textContent=t('Isometric 2:1 view from the {corner} in the {style} look. Ground relief {relief}×, buildings {raise}×.',
    {corner:cornerWord(ISO_CAMERA.corners[isoCorner]),style:lookLabel,relief:v.relief,raise:v.raise});
  }else{
   statement.textContent=t('Tilted {pitch}° and turned {turn}°. The ground is raised {relief}× life size and the buildings {raise}× their height. Distances across the picture are the plan’s; nothing in it can be measured.',
    {pitch:v.pitch,turn:v.turn,relief:v.relief,raise:v.raise});
  }
 };

 function paint(){
  const bitmap=state.bitmap;
  const box=stage.getBoundingClientRect(),dpr=Math.max(1,Math.min(3,globalThis.devicePixelRatio||1));
  const cw=Math.max(1,Math.round(box.width*dpr)),ch=Math.max(1,Math.round(box.height*dpr));
  if(canvas.width!==cw||canvas.height!==ch){canvas.width=cw;canvas.height=ch;}
  const ctx=canvas.getContext('2d');
  ctx.clearRect(0,0,cw,ch);
  backdrop(ctx,cw,ch);
  if(!bitmap)return;
  const k=Math.min(cw/bitmap.width,ch/bitmap.height)*.96;
  const w=bitmap.width*k,h=bitmap.height*k;
  ctx.imageSmoothingQuality='high';
  // The block stands on the backdrop with a soft shadow under it (a picture under a sky
  // fills its frame and casts none).
  const open=sky.value==='none';
  ctx.save();
  if(open){ctx.shadowColor=lightPage()?'rgba(60,44,28,.3)':'rgba(0,0,0,.55)';ctx.shadowBlur=28*dpr;ctx.shadowOffsetY=14*dpr;}
  ctx.drawImage(bitmap,(cw-w)/2,(ch-h)/2,w,h);
  ctx.restore();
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
    view.lastOblique={...view.lastOblique,width:result.width,height:result.height,projectMs:Math.round(result.ms),
     over:job.over,style:styleShown(),...job,camera:result.camera,pitch:result.pitch,turn:result.turn,corner:result.corner};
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

 /* Draw the sheet for the chosen area: the plan in the city's look and its 3D heights. */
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
   if(!reliefSet)relief.input.value=String(autoRelief(drawn));
   describe();
   await holdSheet(key,drawn);
   state.key=key;
   view.lastOblique={sheetMs:Math.round(sheetMs),sheet:[drawn.width,drawn.height],mpp:drawn.mpp,style};
   note.textContent=isIso()
    ?t('Use Turn left, Turn right or the arrow keys to view the city from each corner.')
    :t('Drag the picture, or use the arrow keys, to turn and tilt the city.');
   await project(SUPERSAMPLE);
  }catch(error){
   if(!state.closed&&!error.cancelled)note.textContent=t('The tilted view could not be drawn: {error}',{error:error.message||String(error)});
  }
 }

 for(const s of [pitch,turn,relief,raise])s.input.addEventListener('input',moved);
 area.addEventListener('change',sheet);
 names.addEventListener('change',sheet);
 season.addEventListener('change',sheet);
 shadowsBox.addEventListener('change',moved);
 sky.addEventListener('change',moved);
 cameraSelect.addEventListener('change',()=>{
  if(isIso()){
   shadowsBox.checked=true;
   size.value='4096';
  }
  describe();
  sheet();
 });
 turnLeft.addEventListener('click',()=>{isoCorner=(isoCorner+1)%4;moved();});
 turnRight.addEventListener('click',()=>{isoCorner=(isoCorner+3)%4;moved();});

 // Drag across to turn, up and down to tilt (in isometric mode, drag steps corners).
 let drag=null;
 canvas.addEventListener('pointerdown',event=>{canvas.setPointerCapture(event.pointerId);drag={x:event.clientX,y:event.clientY,turn:Number(turn.input.value),pitch:Number(pitch.input.value),corner:isoCorner};});
 canvas.addEventListener('pointermove',event=>{
  if(!drag)return;
  if(isIso()){
   const steps=Math.round(-(event.clientX-drag.x)/90);
   const next=((drag.corner+steps)%4+4)%4;
   if(next!==isoCorner){isoCorner=next;moved();}
   return;
  }
  const turned=Math.round(drag.turn-(event.clientX-drag.x)*.4),tilted=Math.round(drag.pitch+(event.clientY-drag.y)*.25);
  turn.input.value=String(((turned%360)+360)%360);
  pitch.input.value=String(Math.max(0,Math.min(MAX_PITCH,tilted)));
  moved();
 });
 const release=()=>{drag=null;};
 canvas.addEventListener('pointerup',release);
 canvas.addEventListener('pointercancel',release);
 canvas.addEventListener('keydown',event=>{
  if(isIso()){
   if(event.key==='ArrowLeft'){event.preventDefault();isoCorner=(isoCorner+1)%4;moved();}
   else if(event.key==='ArrowRight'){event.preventDefault();isoCorner=(isoCorner+3)%4;moved();}
   return;
  }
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
   const suffix=isIso()?t('isometric view'):t('tilted view');
   const filename=`${name} (${suffix}).png`;
   saveBlob(blob,filename);
   view.lastOblique={...view.lastOblique,saved:{width,height,bytes:blob.size,ms:Math.round(performance.now()-started),
    camera:cameraSelect.value,style:styleShown(),filename}};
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

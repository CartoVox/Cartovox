/* SPDX-License-Identifier: MIT
 * Export › Animation (TT-7): the city as a short film or GIF with its weather, its water
 * moving, smoke from its chimneys and the day passing into night.
 *
 * The tile workers paint the frame's ground twice, in the city's style and in the night
 * style (for its lamps and lit windows); cartovox-city-animate.js draws each frame from
 * those two pictures; each frame goes as a JPEG to the export job (POST /api/animations
 * kind "town", world/animation_exports.py), which writes MP4, WebM or GIF as they come.
 * The page holds the two pictures and one frame, whatever the clip's length.
 *
 * city-export.js adds this format to its dialog; nothing here imports that module.
 */

const t=(key,values={})=>{
 const live=globalThis.__atlasInterfaceLanguage;
 // A key with a context ("Clear|weather") reads as its word alone.
 return live?live.t(key,values):key.replace(/\|[a-z][a-z0-9-]*$/,'').replace(/\{(\w+)\}/g,(whole,name)=>name in values?String(values[name]):whole);
};
const number=v=>Math.round(v).toLocaleString(document.documentElement.lang||undefined);

/* The same lists as cartovox-city-animate.js, which is loaded only when an export runs. */
const SIZES={'720p':[1280,720],'1080p':[1920,1080],'4k':[3840,2160]};
const FPS={mp4:[24,30],webm:[24,30],gif:[10,12,15]};
const GIF_SIZES=['720p','1080p'];
const SECONDS=[2,60];
const POLL_MS=500;
const URL_SHAPE=/^\/api\/animations\/download\?id=animation_[a-f0-9]{32}&file=animation\.(mp4|webm|gif)$/;

function token(){return document.querySelector('meta[name="atlas-session-token"]')?.content||'';}
async function json(url,init){
 const response=await fetch(url,init);
 let body={};
 try{body=await response.json();}catch{body={};}
 return {ok:response.ok,status:response.status,body};
}
const post=(url,body)=>json(url,{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},body:JSON.stringify(body)});
const said=body=>globalThis.AtlasInterfaceLanguage?.say?.(body?.i18n?.error,body?.error)??body?.error;
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function stopped(){return Object.assign(Error(t('Stopped.')),{cancelled:true});}
function blobBase64(blob){
 return new Promise((resolve,reject)=>{
  const reader=new FileReader();
  reader.onload=()=>resolve(String(reader.result).split(',',2)[1]||'');
  reader.onerror=()=>reject(reader.error);
  reader.readAsDataURL(blob);
 });
}

/* The controls, made for each dialog. `el(tag, attrs, ...children)` and
   `option(value, label, values)` are the dialog's own helpers. */
function controls({el,option}){
 const tip=(node,words)=>{node.setAttribute('title',words);node.setAttribute('data-i18n-attrs','title');node.title=t(words);return node;};
 const size=tip(el('select',{id:'city-animate-size'},option('720p','720p (1280 × 720)',{}),option('1080p','1080p (1920 × 1080)',{}),option('4k','4K (3840 × 2160)',{})),
  'How large each frame is, in pixels.');
 size.value='1080p';
 const file=tip(el('select',{id:'city-animate-format'},option('mp4','MP4 video'),option('webm','WebM video'),option('gif','GIF')),
  'The kind of file. MP4 plays almost anywhere; a GIF loops on any web page but is large.');
 const fps=tip(el('select',{id:'city-animate-fps'}),'How many frames play each second.');
 const seconds=tip(el('input',{id:'city-animate-seconds',type:'number',min:String(SECONDS[0]),max:String(SECONDS[1]),step:'1',value:'10',inputmode:'numeric'}),
  'How long the clip is, from 2 to 60 seconds.');
 const weather=tip(el('select',{id:'city-animate-weather'},option('clear','Clear|weather'),option('rain','Rain'),option('snow','Snow'),option('storm','Storm|weather')),
  'Rain, snow or a storm with lightning falling over the town.');
 const seed=tip(el('input',{id:'city-animate-seed',type:'number',min:'0',max:'999999',step:'1',value:'1',inputmode:'numeric'}),
  'The same number draws the same clouds, drops and smoke every time; another number, another day.');
 const boxes={};
 const check=(key,label,words,on=true)=>{
  const box=el('input',{type:'checkbox',id:`city-animate-${key}`});box.checked=on;boxes[key]=box;
  return tip(el('label',{class:'city-export-check'},box,el('span',{text:label})),words);
 };
 const effects=el('div',{class:'city-export-row'},
  check('clouds','Clouds','Clouds drifting over the town, their shadows passing over the ground.'),
  check('shimmer','Water shimmer','Light glinting on the sea, the lakes and the rivers.'),
  check('waves','Waves','Waves running in and breaking along the shore.'),
  check('smoke','Chimney smoke','Smoke rising from the houses’ chimneys and drifting with the wind.'),
  check('night','Day to night','The day passing into night as the lamps and windows light up.'),
  check('loop','Seamless loop','The last frame runs into the first, so the clip can play over and over. Day turns to night and back again.'));
 const syncRates=()=>{
  const rates=FPS[file.value],kept=Number(fps.value);
  fps.replaceChildren(...rates.map(rate=>option(String(rate),'{count} frames a second',{count:rate})));
  fps.value=String(rates.includes(kept)?kept:rates[file.value==='gif'?1:rates.length-1]);
  for(const o of size.options){const allowed=file.value!=='gif'||GIF_SIZES.includes(o.value);o.disabled=o.hidden=!allowed;}
  if(size.selectedOptions[0]?.disabled)size.value='1080p';
 };
 file.addEventListener('change',syncRates);
 syncRates();
 const root=el('fieldset',{id:'city-animate',class:'city-animate'},el('legend',{text:'Animation'}),
  el('div',{class:'city-export-row'},el('label',{},el('span',{text:'File'}),file),el('label',{},el('span',{text:'Size'}),size),
   el('label',{},el('span',{text:'Frame rate'}),fps),el('label',{},el('span',{text:'Seconds'}),seconds)),
  el('div',{class:'city-export-row'},el('label',{},el('span',{text:'Weather'}),weather),el('label',{},el('span',{text:'Seed'}),seed)),
  effects);
 const read=()=>{
  const secs=Math.round(Number(seconds.value));
  return {format:file.value,size:size.value,fps:Number(fps.value),
   seconds:Number.isFinite(secs)?Math.max(SECONDS[0],Math.min(SECONDS[1],secs)):10,
   weather:weather.value,seed:Math.max(0,Math.round(Number(seed.value))||0),
   ...Object.fromEntries(Object.entries(boxes).map(([k,b])=>[k,b.checked]))};
 };
 return {root,read};
}

/**
 * The export dialog's Animation format. `drawPicture(view, {area, width, height, style,
 * labels, signal, onProgress})` → RGBA bytes is the dialog's own tile-worker picture.
 */
export function animationFormat({drawPicture,safeName}){
 const made=new WeakMap();
 const of=view=>made.get(view);
 return {
  id:'animate',label:'Animation (MP4, WebM or GIF)',furniture:false,
  controls(view,helpers){const c=controls(helpers);made.set(view,c);return c.root;},
  note(view){
   const c=view&&of(view);
   if(!c)return t('A short film of the town: weather, moving water, smoke and the day passing into night.');
   const o=c.read(),[w,h]=SIZES[o.size],frames=Math.max(2,Math.round(o.seconds*o.fps));
   return t('{width} × {height} pixels, {frames} frames. Each frame is drawn here and sent to the file as it is made, so a long clip needs no more memory than a short one.',
    {width:number(w),height:number(h),frames:number(frames)});
  },
  async run(view,{area,signal,onProgress=()=>{},setNote=()=>{}}){
   const c=of(view),o=c.read();
   const [width,height]=SIZES[o.size];
   const A=await import('./cartovox-city-animate.js');
   const box=A.frameBox(area,width,height);
   const started=performance.now();
   const check=()=>{if(signal.cancelled)throw stopped();};
   // The two pictures first: the export job waits only so long for its first frame.
   setNote(t('Drawing the town…'));
   const day=await drawPicture(view,{area:box,width,height,style:view.style,labels:true,signal,
    onProgress:(d,n)=>onProgress(.12*d/n,1)});
   check();
   let night=null;
   if(o.night){
    setNote(t('Drawing the town by night…'));
    night=await drawPicture(view,{area:box,width,height,style:'night',labels:false,signal,
     onProgress:(d,n)=>onProgress(.12+.1*d/n,1)});
    check();
   }
   const features=await view.pool.run('features',{box,doors:false,classes:['buildings']},{priority:5});
   check();
   const scene=A.prepareScene({box,width,height,features,day,night,options:o});
   const drawnBy=performance.now();
   const launched=await post('/api/animations',{kind:'town',format:o.format,size:o.size,fps:o.fps,seconds:o.seconds,title:view.header.name||''});
   if(!launched.ok)throw Error(said(launched.body)||t('Animation export could not start.'));
   const job=launched.body.world_id;
   const cancel=()=>{post('/api/generate/cancel',{world_id:job}).catch(()=>{});};
   signal.cancels.add(cancel);
   try{
    for(;;){
     const body=(await json(`/api/generate/status?world_id=${encodeURIComponent(job)}`)).body;
     if(body.status==='running')break;
     if(['failed','cancelled','idle','completed'].includes(body.status))throw Error(said(body)||body.current_step||t('Animation export could not start.'));
     check();
     setNote(t('Queued; starts when other work finishes.'));
     await wait(POLL_MS);
    }
    const canvas=document.createElement('canvas');
    canvas.width=width;canvas.height=height;
    const ctx=canvas.getContext('2d');
    const frame=new Uint8ClampedArray(width*height*4),picture=new ImageData(frame,width,height);
    let drawMs=0,heap=0;
    for(let index=0;index<scene.frames;index++){
     check();
     const a=performance.now();
     A.drawFrame(scene,index,frame);
     drawMs+=performance.now()-a;
     ctx.putImageData(picture,0,0);
     const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.92));
     if(!blob)throw Error(t('The frame could not be drawn.'));
     const sent=await post('/api/animations/frame',{id:job,index,image:await blobBase64(blob)});
     if(!sent.ok)throw Error(said(sent.body)||t('The frame could not be sent.'));
     heap=Math.max(heap,performance.memory?.usedJSHeapSize||0);
     onProgress(.22+.73*(index+1)/scene.frames,1);
     setNote(t('Drawing frame {number} of {total}',{number:index+1,total:scene.frames}));
    }
    for(;;){
     const body=(await json(`/api/generate/status?world_id=${encodeURIComponent(job)}`)).body;
     if(body.status==='completed'){
      const url=body.outputs?.animation||'';
      if(!URL_SHAPE.test(url))throw Error(t('The export returned no verified animation download.'));
      const ext=url.split('.').pop(),filename=`${safeName(view.header.name)} (${t('Animation')}).${ext}`;
      onProgress(1,1);
      return {url:`${url}&name=${encodeURIComponent(filename)}`,filename,ext,type:`video/${ext}`,label:t('Animation'),
       bytes:body.outputs.bytes,frames:scene.frames,width,height,fps:o.fps,seconds:o.seconds,format:o.format,
       sceneBytes:A.sceneBytes(scene),frameMs:Math.round(drawMs/scene.frames),
       picturesMs:Math.round(drawnBy-started),totalMs:Math.round(performance.now()-started),peakHeap:heap};
     }
     if(['failed','cancelled','idle'].includes(body.status))throw Error(said(body)||body.current_step||t('Export stopped. Previous exports are kept.'));
     check();
     setNote(t('Checking the animation…'));
     await wait(POLL_MS);
    }
   }catch(error){
    if(!error.cancelled)cancel();
    throw error;
   }finally{
    signal.cancels.delete(cancel);
   }
  },
 };
}

/* SPDX-License-Identifier: MIT
 * CartoVox animated town export (TT-7): the frames of a moving picture of a city, drawn
 * from two still pictures the tile workers paint (the town in its own style, and the same
 * ground in the night style for its lamps and windows) and the city's own water and
 * houses.
 *
 * Effects: drifting clouds and their shadows, rain, snow or a storm with lightning, a
 * shimmer on the water, waves breaking along the shore, smoke from chimneys, and the
 * day passing into night as the lamps come on.
 *
 * Everything here is plain arithmetic on typed arrays: no canvas, no clock, no
 * Math.random. A frame is a function of the seed, its number and the two pictures, so
 * the same seed always draws the same frames, and Node can test it. Every movement
 * turns a whole number of times over the clip, so a loop's last frame runs into its
 * first. The buffers are made once for the frame size: memory does not grow with the
 * clip's length (the page sends each frame to the encoder as it is drawn).
 */

/** Frame sizes offered: [width, height] in pixels. */
export const SIZES=Object.freeze({'720p':[1280,720],'1080p':[1920,1080],'4k':[3840,2160]});
/** Frames per second offered for a video and for a GIF (every viewer decodes a GIF whole). */
export const VIDEO_FPS=Object.freeze([24,30]);
export const GIF_FPS=Object.freeze([10,12,15]);
/** The GIF's sizes: a GIF of a 4K town would be too large to open. */
export const GIF_SIZES=Object.freeze(['720p','1080p']);
export const FORMATS=Object.freeze(['mp4','webm','gif']);
export const WEATHER=Object.freeze(['clear','rain','snow','storm']);
/** Length of the clip, in seconds. */
export const SECONDS=Object.freeze([2,60]);
/** The effects an author can turn on and off, besides the weather. */
export const EFFECTS=Object.freeze(['clouds','shimmer','waves','smoke','night']);
export const DEFAULTS=Object.freeze({size:'1080p',fps:30,seconds:10,format:'mp4',weather:'clear',
 clouds:true,shimmer:true,waves:true,smoke:true,night:true,loop:true,seed:1});

/** How many frames a clip of `seconds` at `fps` has. */
export function frameCount(seconds,fps){return Math.max(2,Math.round(seconds*fps));}

/**
 * The ground a frame shows: `area` [x0, y0, x1, y1] (frame metres) grown on its shorter
 * side to the frame's shape, about the same middle, so the picture fills the frame with
 * no bars and nothing of the area is cut off.
 */
export function frameBox(area,width,height){
 const cx=(area[0]+area[2])/2,cy=(area[1]+area[3])/2;
 let w=Math.max(1e-6,area[2]-area[0]),h=Math.max(1e-6,area[3]-area[1]);
 const aspect=width/height;
 if(w/h<aspect)w=h*aspect;else h=w/aspect;
 return [cx-w/2,cy-h/2,cx+w/2,cy+h/2];
}

/* ---- numbers ------------------------------------------------------------------ */

/** A 32-bit hash of a seed (a number or a string). */
export function seedHash(seed){
 let h=2166136261>>>0;
 for(const ch of String(seed)){h^=ch.codePointAt(0);h=Math.imul(h,16777619)>>>0;}
 return h>>>0;
}
/** A seeded random stream (mulberry32): the same seed, the same numbers. */
export function random(seed){
 let a=seedHash(seed);
 return ()=>{
  a=(a+0x6D2B79F5)>>>0;
  let t=a;
  t=Math.imul(t^(t>>>15),t|1);
  t^=t+Math.imul(t^(t>>>7),t|61);
  return ((t^(t>>>14))>>>0)/4294967296;
 };
}
const hash2=(x,y,s)=>{
 let h=(Math.imul(x|0,374761393)+Math.imul(y|0,668265263)+Math.imul(s|0,2246822519))>>>0;
 h=Math.imul(h^(h>>>13),1274126177)>>>0;
 return ((h^(h>>>16))>>>0)/4294967296;
};

/* A sine looked up by turns (1 = once round), built once by the same steps everywhere. */
const LUT_BITS=12,LUT_SIZE=1<<LUT_BITS,LUT_MASK=LUT_SIZE-1;
const SINE=new Float32Array(LUT_SIZE);
for(let k=0;k<LUT_SIZE;k++)SINE[k]=Math.sin(2*Math.PI*k/LUT_SIZE);
/** sin(2π·turns), from the table: whole turns give the same value exactly. */
export function wave(turns){
 const v=turns*LUT_SIZE,k=Math.floor(v),f=v-k;
 const a=SINE[k&LUT_MASK],b=SINE[(k+1)&LUT_MASK];
 return a+(b-a)*f;
}
const frac=v=>v-Math.floor(v);
const clamp01=v=>v<0?0:v>1?1:v;
const smooth=(a,b,v)=>{const t=clamp01((v-a)/(b-a));return t*t*(3-2*t);};

/* ---- the scene: what does not change from frame to frame --------------------------- */

/* Fill a ring (pixel coordinates) into `mask` with `value`, by the pixel centres inside it
   (even-odd), a row at a time. */
function fillRing(mask,width,height,ring,value){
 let top=Infinity,bottom=-Infinity;
 for(const p of ring){top=Math.min(top,p[1]);bottom=Math.max(bottom,p[1]);}
 const y0=Math.max(0,Math.ceil(top-.5)),y1=Math.min(height-1,Math.floor(bottom-.5));
 const xs=[];
 for(let y=y0;y<=y1;y++){
  const cy=y+.5;
  xs.length=0;
  for(let k=0,n=ring.length;k<n;k++){
   const a=ring[k],b=ring[(k+1)%n];
   if((a[1]<=cy)!==(b[1]<=cy))xs.push(a[0]+(cy-a[1])/(b[1]-a[1])*(b[0]-a[0]));
  }
  xs.sort((p,q)=>p-q);
  for(let k=0;k+1<xs.length;k+=2){
   const x0=Math.max(0,Math.ceil(xs[k]-.5)),x1=Math.min(width-1,Math.floor(xs[k+1]-.5));
   if(x1>=x0)mask.fill(value,y*width+x0,y*width+x1+1);
  }
 }
}

/* Mark the pixels within `radius` of a polyline (pixel coordinates) with `value`. */
function strokeLine(mask,width,height,points,radius,value){
 const r2=radius*radius;
 for(let k=1;k<points.length;k++){
  const a=points[k-1],b=points[k],dx=b[0]-a[0],dy=b[1]-a[1],l2=dx*dx+dy*dy||1e-9;
  const x0=Math.max(0,Math.floor(Math.min(a[0],b[0])-radius)),x1=Math.min(width-1,Math.ceil(Math.max(a[0],b[0])+radius));
  const y0=Math.max(0,Math.floor(Math.min(a[1],b[1])-radius)),y1=Math.min(height-1,Math.ceil(Math.max(a[1],b[1])+radius));
  for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
   const px=x+.5-a[0],py=y+.5-a[1],t=clamp01((px*dx+py*dy)/l2),ex=px-t*dx,ey=py-t*dy;
   if(ex*ex+ey*ey<=r2&&!mask[y*width+x])mask[y*width+x]=value;
  }
 }
}

/* Each water pixel's distance to the nearest land pixel, in pixels (3-4 chamfer, so
   within about 8% of the true distance), capped at 65,535; 0 on land. */
function shoreDistance(mask,width,height){
 const far=65535,d=new Uint16Array(width*height);
 for(let i=0;i<d.length;i++)d[i]=mask[i]?far:0;
 const at=(i,v)=>{if(v<d[i])d[i]=v;};
 for(let y=0;y<height;y++)for(let x=0;x<width;x++){
  const i=y*width+x;
  if(!d[i])continue;
  let v=d[i];
  if(x>0)v=Math.min(v,d[i-1]+3);
  if(y>0){
   v=Math.min(v,d[i-width]+3);
   if(x>0)v=Math.min(v,d[i-width-1]+4);
   if(x<width-1)v=Math.min(v,d[i-width+1]+4);
  }
  at(i,v);
 }
 for(let y=height-1;y>=0;y--)for(let x=width-1;x>=0;x--){
  const i=y*width+x;
  if(!d[i])continue;
  let v=d[i];
  if(x<width-1)v=Math.min(v,d[i+1]+3);
  if(y<height-1){
   v=Math.min(v,d[i+width]+3);
   if(x<width-1)v=Math.min(v,d[i+width+1]+4);
   if(x>0)v=Math.min(v,d[i+width-1]+4);
  }
  at(i,v);
 }
 // Thirds of a pixel to pixels; water that sees no land in the frame stays far.
 for(let i=0;i<d.length;i++)if(d[i]&&d[i]<far)d[i]=Math.max(1,Math.round(d[i]/3));
 return d;
}

/* `values` (one byte a pixel) blurred by three box passes each way: about a Gaussian of
   the given radius, so a lamp's light spreads into a soft pool. */
function blurred(values,width,height,radius,target=0){
 const r=Math.max(1,Math.round(radius)),a=new Float32Array(values),b=new Float32Array(values.length);
 const pass=(src,dst,len,stride,lines,step)=>{
  for(let line=0;line<lines;line++){
   const base=line*step;
   let sum=0;
   for(let k=-r;k<=r;k++)sum+=src[base+Math.min(len-1,Math.max(0,k))*stride];
   for(let k=0;k<len;k++){
    dst[base+k*stride]=sum/(2*r+1);
    sum+=src[base+Math.min(len-1,k+r+1)*stride]-src[base+Math.max(0,k-r)*stride];
   }
  }
 };
 for(let n=0;n<3;n++){pass(a,b,width,1,height,width);pass(b,a,height,width,width,1);}
 const out=new Uint8Array(values.length);
 // Raised so its brightest hundredth reaches `target`, at any scale: a lamp a pixel
 // across in a whole town lights its street as one a dozen pixels across does.
 let gain=1;
 if(target){
  const seen=[];
  for(let i=0;i<a.length;i+=7)if(a[i]>.5)seen.push(a[i]);
  if(seen.length){seen.sort((p,q)=>p-q);gain=Math.max(1,Math.min(400,target/seen[Math.floor(seen.length*.99)]));}
 }
 for(let i=0;i<out.length;i++)out[i]=Math.min(255,Math.round(a[i]*gain));
 return out;
}

/* A grey that tiles: value noise on a lattice that wraps, three octaves, 0..1. */
function tileNoise(size,cells,seed){
 const out=new Float32Array(size*size);
 let weight=0;
 for(let o=0,amp=1,n=cells;o<3;o++,amp*=.5,n*=2){
  weight+=amp;
  const step=size/n;
  for(let y=0;y<size;y++){
   const gy=y/step,y0=Math.floor(gy),fy=smooth(0,1,gy-y0);
   for(let x=0;x<size;x++){
    const gx=x/step,x0=Math.floor(gx),fx=smooth(0,1,gx-x0);
    const a=hash2(x0%n,y0%n,seed+o),b=hash2((x0+1)%n,y0%n,seed+o),c=hash2(x0%n,(y0+1)%n,seed+o),d=hash2((x0+1)%n,(y0+1)%n,seed+o);
    out[y*size+x]+=amp*((a+(b-a)*fx)+((c+(d-c)*fx)-(a+(b-a)*fx))*fy);
   }
  }
 }
 for(let i=0;i<out.length;i++)out[i]/=weight;
 return out;
}

/** A centroid of a ring of [x, y]. */
function centroid(ring){
 let x=0,y=0;
 const n=ring.length>1&&ring[0][0]===ring.at(-1)[0]&&ring[0][1]===ring.at(-1)[1]?ring.length-1:ring.length;
 for(let k=0;k<n;k++){x+=ring[k][0];y+=ring[k][1];}
 return [x/n,y/n];
}

/** Houses that burn a fire: dwellings, inns, workshops and the like. */
const HEARTHS=new Set(['house','townhouse','inn','workshop','manor','tavern','bakery','smithy','farmhouse','cottage','hall']);
/** At most this many chimneys smoke in a frame. */
export const MAX_CHIMNEYS=900;

/**
 * Everything a clip's frames share, made once: the frame's ground `box` (frame metres)
 * at `width` × `height`, the city's `features` (GeoJSON from the tile workers: water
 * and buildings), the two pictures (`day`, and `night` or null; RGBA bytes of the frame's
 * size) and the clip's `options` (DEFAULTS' keys).
 */
export function prepareScene({box,width,height,features,day,night=null,options={}}){
 const o={...DEFAULTS,...options};
 const fps=Number(o.fps),frames=frameCount(Number(o.seconds),fps);
 const seed=seedHash(o.seed);
 const mpp=(box[2]-box[0])/width;
 const px=p=>[(p[0]-box[0])/mpp,(p[1]-box[1])/mpp];
 const pixels=width*height;
 if(day.length!==pixels*4)throw RangeError('The day picture is not the frame’s size.');
 if(night&&night.length!==pixels*4)throw RangeError('The night picture is not the frame’s size.');
 // Water: 1 the sea and lakes (they have shores and waves), 2 rivers and streams.
 const water=new Uint8Array(pixels);
 const chimneys=[];
 const pick=random(`${o.seed}:chimneys`);
 for(const f of features?.features||[]){
  const g=f.geometry,p=f.properties||{};
  if(p.kind==='water'){
   if(g.type==='Polygon')for(const ring of g.coordinates)fillRing(water,width,height,ring.map(px),p.water==='river'||p.water==='stream'?2:1);
   else if(g.type==='LineString')strokeLine(water,width,height,g.coordinates.map(px),Math.max(.75,(p.width_m||6)/2/mpp),2);
  }else if(g.type==='Polygon'&&(HEARTHS.has(p.use)||HEARTHS.has(p.kind))){
   // One house in three is lit, chosen by the seed, in the order the city lists them.
   if(pick()<.34){
    const [x,y]=px(centroid(g.coordinates[0]));
    if(x>=-40&&y>=-40&&x<width+40&&y<height+40)chimneys.push([x,y,pick()]);
   }
  }
 }
 // Too many plumes over a whole city read as fog: the first by the seed's order are kept.
 if(chimneys.length>MAX_CHIMNEYS)chimneys.length=MAX_CHIMNEYS;
 let count=0;
 for(let i=0;i<pixels;i++)if(water[i])count++;
 const wet=new Int32Array(count);
 for(let i=0,k=0;i<pixels;i++)if(water[i])wet[k++]=i;
 const shore=o.waves?shoreDistance(water,width,height):null;
 // The lights of the night picture: its lamps' pools and lit windows, warm and bright
 // over the night style's dark blue ground.
 let light=null;
 if(night&&o.night){
  light=new Uint8Array(pixels);
  for(let i=0,j=0;i<pixels;i++,j+=4){
   const r=night[j],b=night[j+2];
   light[i]=Math.round(255*clamp01((r-b-40)/90)*clamp01((r-120)/90));
  }
 }
 // Sizes on the ground, kept within what reads at the frame's size.
 const unit=Math.max(1,Math.min(width,height)/1080);
 const metres=(m,lo,hi)=>Math.max(lo*unit,Math.min(hi*unit,m/mpp));
 // Clouds: a tiling noise spanning about 1.3 frame widths, drifting once across it.
 const cloudSize=256;
 const clouds=o.clouds||o.weather!=='clear'?tileNoise(cloudSize,4,seed%100000):null;
 const rng=random(`${o.seed}:weather`);
 const seconds=Number(o.seconds);
 const turns=(per)=>Math.max(1,Math.round(seconds/per));
 const fall=o.weather==='snow'?turns(7):turns(.9);
 const drops=[];
 if(o.weather!=='clear'){
  const n=Math.round(pixels/(o.weather==='snow'?700:o.weather==='storm'?900:1400));
  for(let k=0;k<n;k++)drops.push([rng()*width,rng()*height,rng(),rng()]);
 }
 // A storm's lightning: a flash or two in every ten seconds, at frames the seed picks.
 const flashes=[];
 if(o.weather==='storm'){
  const n=Math.max(1,Math.round(seconds/5));
  for(let k=0;k<n;k++)flashes.push((k+.15+.7*rng())/n);
 }
 return {width,height,frames,fps,loop:!!o.loop,options:o,seed,mpp,unit,day,night,light,water,wet,shore,chimneys,
  clouds,cloudSize,drops,fall,flashes,
  wavelength:metres(18,6,40),surf:metres(70,14,140),
  puff:metres(5,2.2,12),rise:metres(40,16,160),
  turnsOf:{waves:turns(2.5),shimmer:turns(1.6),smoke:turns(3.5),flicker:turns(.8)},
  // Each light's pool, spread over about 9 m of ground, and four times wider again for
  // the haze a lit town casts on the night.
  glow:light?blurred(light,width,height,metres(9,2.5,16)/2,235):null,
  haze:light?blurred(light,width,height,metres(36,10,60)/2,190):null,
  cloudBuffers:null};
}

/** How far into the clip frame `index` is, 0..1: a loop's last frame is one step short of
    its first, so the clip runs on into itself; a clip that ends reaches 1. */
export function phaseOf(scene,index){
 return scene.loop?index/scene.frames:index/Math.max(1,scene.frames-1);
}

/** How dark it is at `phase`: day to night and back in a loop, day to night otherwise. */
export function nightAt(scene,phase){
 if(!scene.options.night)return 0;
 return scene.loop?.5-.5*wave(phase+.25):smooth(.08,.92,phase);
}

/** How bright a storm's lightning is at `phase`, 0..1. */
function flashAt(scene,phase){
 let v=0;
 for(const f of scene.flashes){
  let d=(phase-f)*scene.frames;
  if(scene.loop)d=((d%scene.frames)+scene.frames)%scene.frames;
  if(d>=0&&d<6)v=Math.max(v,Math.exp(-d/1.4)*(d<1?1:.7));
 }
 return v;
}

/* The clouds over the frame and their shadows on the ground, at a quarter of its size. */
function cloudLayer(scene,phase){
 const {width,height,clouds,cloudSize}=scene,o=scene.options;
 const cw=Math.ceil(width/4)+1,ch=Math.ceil(height/4)+1;
 if(!scene.cloudBuffers)scene.cloudBuffers={cw,ch,cover:new Float32Array(cw*ch),shade:new Float32Array(cw*ch)};
 const {cover,shade}=scene.cloudBuffers;
 // The noise spans 1.3 frame widths; it drifts one whole span over the clip.
 const span=width*1.3,scale=cloudSize/span*4;
 const drift=frac(phase)*cloudSize;
 const amount=o.weather==='storm'?.30:o.weather==='rain'?.40:o.weather==='snow'?.42:.56;
 const sample=(x,y)=>{
  const u=((x%cloudSize)+cloudSize)%cloudSize,v=((y%cloudSize)+cloudSize)%cloudSize;
  const x0=Math.floor(u),y0=Math.floor(v),fx=u-x0,fy=v-y0,x1=(x0+1)%cloudSize,y1=(y0+1)%cloudSize;
  const a=clouds[y0*cloudSize+x0],b=clouds[y0*cloudSize+x1],c=clouds[y1*cloudSize+x0],d=clouds[y1*cloudSize+x1];
  return a+(b-a)*fx+((c+(d-c)*fx)-(a+(b-a)*fx))*fy;
 };
 // The sun is low in the south-west: shadows fall a little north-east of their clouds.
 const off=70*scene.unit/4*scale;
 for(let y=0;y<ch;y++)for(let x=0;x<cw;x++){
  const u=x*scale+drift,v=y*scale;
  cover[y*cw+x]=smooth(amount,amount+.16,sample(u,v));
  shade[y*cw+x]=smooth(amount,amount+.16,sample(u-off,v+off));
 }
 return scene.cloudBuffers;
}

/**
 * Draw frame `index` of the clip into `out` (RGBA bytes of the frame's size) and return it.
 */
export function drawFrame(scene,index,out=new Uint8ClampedArray(scene.width*scene.height*4)){
 const {width,height,day,night,light,glow,haze,water,wet,shore,options:o}=scene;
 const phase=phaseOf(scene,index);
 out.set(day);
 const dark=nightAt(scene,phase);
 // ---- the water: a shimmer of light on it, waves running in to the shore ----
 if(o.shimmer||o.waves){
  const ts=frac(phase*scene.turnsOf.shimmer),tw=frac(phase*scene.turnsOf.waves);
  const lam=scene.wavelength,surf=scene.surf,glint=1-.75*dark;
  for(let k=0;k<wet.length;k++){
   const i=wet[k],x=i%width,y=(i-x)/width,j=i*4;
   let add=0;
   if(o.shimmer){
    // Two trains of ripples crossing; their brightest crossings glint.
    const s=wave(x*.031+y*.017+ts)*wave(x*.013-y*.029-ts+.37);
    const g=s>.45?(s-.45)/.55:0;
    add+=(water[i]===2?190:160)*g*g*glint;
   }
   if(o.waves&&water[i]===1&&shore){
    const d=shore[i];
    if(d<=surf){
     // Crests at whole wavelengths from the shore, running in: a foam line breaks on each.
     const crest=wave(d/lam+tw),near=1-d/surf;
     const broken=.55+.45*wave(x*.0113+y*.0171+tw);
     let foam=crest>.5?(crest-.5)/.5:0;
     foam*=near*near*broken;
     if(d<=1.5*scene.unit)foam=Math.max(foam,.45+.25*wave(tw));
     add+=230*foam;
    }
   }
   if(add>0){
    out[j]=out[j]+add;out[j+1]=out[j+1]+add;out[j+2]=out[j+2]+add;
   }
  }
 }
 // ---- smoke rising from chimneys and drifting with the wind ----
 if(o.smoke&&scene.chimneys.length){
  const ts=frac(phase*scene.turnsOf.smoke),puffs=5,shade=o.weather==='storm'?120:150;
  for(const [cx,cy,h] of scene.chimneys){
   for(let p=0;p<puffs;p++){
    const age=frac(ts+p/puffs+h);
    const rise=age*scene.rise;
    // The wind takes it east and a little north; it sways as it rises.
    const x=cx+rise*.75+wave(age*1.3+h)*scene.puff*1.2,y=cy-rise*.55;
    const r=scene.puff*(.6+1.8*age),a=.55*(1-age)*smooth(0,.12,age);
    blot(out,width,height,x,y,r,shade,shade+2,shade+14,a);
   }
  }
 }
 // ---- light: night falling, clouds and their shadows, a storm's dark and its lightning ----
 const cl=o.clouds||o.weather!=='clear'?cloudLayer(scene,phase):null;
 const flash=o.weather==='storm'?flashAt(scene,phase):0;
 const gloom=o.weather==='storm'?.62:o.weather==='rain'?.82:o.weather==='snow'?.92:1;
 const cloudInk=o.weather==='storm'?[96,100,112]:o.weather==='rain'?[176,182,192]:[246,247,250];
 const cloudAlpha=o.weather==='storm'?.62:o.weather==='clear'?.62:.58;
 const dusk=4*dark*(1-dark);
 // Night: the ground in deep blue moonlight, warm at dusk; lamps and windows come on.
 const mr=1+(.26-1)*dark+.10*dusk,mg=1+(.30-1)*dark+.02*dusk,mb=1+(.50-1)*dark-.06*dusk;
 const lit=smooth(.3,.75,dark)*(light?1:0);
 const deep=night?.45*smooth(.45,1,dark):0;
 const tf=frac(phase*scene.turnsOf.flicker);
 const cw=cl?.cw,cover=cl?.cover,shadeBuf=cl?.shade;
 for(let y=0;y<height;y++){
  const gy=y/4,y0=Math.floor(gy),fy=gy-y0;
  for(let x=0;x<width;x++){
   const i=y*width+x,j=i*4;
   let r=out[j]*mr*gloom,g=out[j+1]*mg*gloom,b=out[j+2]*mb*gloom;
   if(deep>0){
    // Deep in the night, the town as the night style draws it shows through.
    r+=(night[j]*gloom-r)*deep;g+=(night[j+1]*gloom-g)*deep;b+=(night[j+2]*gloom-b)*deep;
   }
   if(lit>0){
    const l=light[i],p=glow[i],q=haze[i];
    if(l||p||q){
     // A lamp's pool flickers a little, block by block.
     const f=.88+.12*wave(tf+hash2(x>>4,y>>4,7));
     const a=l/255*lit*f;
     r+=(night[j]-r)*a;g+=(night[j+1]-g)*a;b+=(night[j+2]-b)*a;
     // Its warm light on the ground around it, and the town's glow on the night.
     const w=(Math.min(1,p/255)*.55+Math.min(1,q/255)*.22)*lit*f;
     r+=255*w;g+=172*w;b+=84*w;
    }
   }
   if(cl){
    const gx=x/4,x0=Math.floor(gx),fx=gx-x0,k=y0*cw+x0;
    const c=(cover[k]*(1-fx)+cover[k+1]*fx)*(1-fy)+(cover[k+cw]*(1-fx)+cover[k+cw+1]*fx)*fy;
    const s=(shadeBuf[k]*(1-fx)+shadeBuf[k+1]*fx)*(1-fy)+(shadeBuf[k+cw]*(1-fx)+shadeBuf[k+cw+1]*fx)*fy;
    // A cloud's shadow by day; by night the clouds hide the stars, not the ground.
    const sh=1-.26*s*(1-dark);
    r*=sh;g*=sh;b*=sh;
    const a=c*cloudAlpha*(1-.55*dark);
    if(a>0){r+=(cloudInk[0]*mr-r)*a;g+=(cloudInk[1]*mg-g)*a;b+=(cloudInk[2]*mb-b)*a;}
   }
   if(flash>0){
    r+=(235-r)*.6*flash;g+=(240-g)*.6*flash;b+=(255-b)*.6*flash;
   }
   out[j]=r;out[j+1]=g;out[j+2]=b;out[j+3]=255;
  }
 }
 // ---- rain, snow or a storm's rain, over everything ----
 if(scene.drops.length){
  const t=frac(phase*scene.fall);
  if(o.weather==='snow'){
   for(const [x0,y0,a,b] of scene.drops){
    // Each flake falls the frame's height once or twice and sways a whole number of
    // times over the clip.
    const y=frac(y0/height+t*(1+(a*2|0)))*height;
    const x=x0+wave(frac(phase*Math.max(1,Math.round(scene.fall*2))*(1+(b*3|0)))+b)*6*scene.unit;
    const r=(.7+1.3*a)*scene.unit,v=235+20*b;
    blot(out,width,height,x,y,r+.6,v,v,255,.85);
   }
  }else{
   const storm=o.weather==='storm',len=(storm?34:24)*scene.unit,slant=storm?.32:.18;
   const ink=storm?[200,206,220]:[158,172,194],alpha=storm?.42:.42;
   for(const [x0,y0,a] of scene.drops){
    // Each drop falls the frame's height a whole number of times over the clip.
    const y=frac(y0/height+t*(1+(a*2|0)))*height;
    streak(out,width,height,x0,y,slant,len*(.7+.6*a),ink,alpha*(1-.35*dark));
   }
  }
 }
 return out;
}

/* A soft round blot of colour (r, g, b) at strength `alpha`, falling off to its edge. */
function blot(out,width,height,cx,cy,radius,r,g,b,alpha){
 if(alpha<=0)return;
 const x0=Math.max(0,Math.floor(cx-radius)),x1=Math.min(width-1,Math.ceil(cx+radius));
 const y0=Math.max(0,Math.floor(cy-radius)),y1=Math.min(height-1,Math.ceil(cy+radius));
 const r2=radius*radius;
 for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
  const dx=x+.5-cx,dy=y+.5-cy,d2=dx*dx+dy*dy;
  if(d2>=r2)continue;
  const a=alpha*(1-d2/r2),j=(y*width+x)*4;
  out[j]+=(r-out[j])*a;out[j+1]+=(g-out[j+1])*a;out[j+2]+=(b-out[j+2])*a;
 }
}

/* A falling streak of rain ending at (x, y), slanting with the wind, fading to its tail. */
function streak(out,width,height,x,y,slant,length,[r,g,b],alpha){
 const steps=Math.max(2,Math.ceil(length));
 for(let s=0;s<steps;s++){
  const t=s/steps,px=Math.floor(x-slant*length*t),py=Math.floor(y-length*t);
  const xx=((px%width)+width)%width;
  if(py<0||py>=height)continue;
  const a=alpha*(1-t),j=(py*width+xx)*4;
  out[j]+=(r-out[j])*a;out[j+1]+=(g-out[j+1])*a;out[j+2]+=(b-out[j+2])*a;
 }
}

/** The bytes a scene holds, to say what an export keeps in memory whatever its length. */
export function sceneBytes(scene){
 let n=0;
 for(const v of [scene.day,scene.night,scene.light,scene.glow,scene.haze,scene.water,scene.wet,scene.shore,scene.clouds,
  scene.cloudBuffers?.cover,scene.cloudBuffers?.shade])if(v)n+=v.byteLength;
 return n;
}

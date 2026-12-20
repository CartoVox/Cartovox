/* SPDX-License-Identifier: MIT
 * CartoVox city ground (Delta V15): the countryside and its fields, the town's ground,
 * water with banks, depth and ripples, and the shape of the land from the terrain
 * field: hill shading, contours and cliff hachures.
 *
 * Relief is sampled per tile on a lattice fixed in the frame for that scale, so shading
 * and contours meet across tile edges. A flat field (Phase 0's constant ground) draws no
 * relief at all.
 */
import './materials/register.js';
import {LAYERS,styleFor,rgba,mix,lightOf,hash32} from './cartovox-city-art-styles.js';
import {countryside,fieldRoads,farmingFor,forestFor,villageFor,FADED,fadeEase,washOps} from './cartovox-city-art-vegetation.js';
import {mineWorkings,mineOps,fairField,fairOps} from './cartovox-city-upland.js';
import {openKeyholes,strokeMask} from './cartovox-city-terrain-edit.js';

/* Styles, by family or id, that draw slopes with hachures as well as shading. */
const HACHURED=new Set(['engraved','wash','ink','bw','ancient','parchment','classic']);

const meets=(b,box)=>b[0]<=box[2]&&b[2]>=box[0]&&b[1]<=box[3]&&b[3]>=box[1];
function boxOf(points){
 let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
 for(const p of points){if(p[0]<a)a=p[0];if(p[1]<b)b=p[1];if(p[0]>c)c=p[0];if(p[1]>d)d=p[1];}
 return [a,b,c,d];
}

/* Least squares through points [u, v, z]: the spread (5th to 95th percentile) of what a
   smooth bowl or tilt z = a + bu + cv + du² + euv + fv² leaves unexplained. */
function unexplained(points){
 const n=6,A=Array.from({length:n},()=>new Float64Array(n+1));
 const terms=(u,v)=>[1,u,v,u*u,u*v,v*v];
 for(const [u,v,z] of points){
  const t=terms(u,v);
  for(let r=0;r<n;r++){for(let c=0;c<n;c++)A[r][c]+=t[r]*t[c];A[r][n]+=t[r]*z;}
 }
 // Gaussian elimination with partial pivoting; a singular system explains nothing.
 for(let k=0;k<n;k++){
  let p=k;for(let r=k+1;r<n;r++)if(Math.abs(A[r][k])>Math.abs(A[p][k]))p=r;
  if(Math.abs(A[p][k])<1e-9)return Infinity;
  [A[k],A[p]]=[A[p],A[k]];
  for(let r=k+1;r<n;r++){const f=A[r][k]/A[k][k];for(let c=k;c<=n;c++)A[r][c]-=f*A[k][c];}
 }
 const coef=new Float64Array(n);
 for(let k=n-1;k>=0;k--){let s=A[k][n];for(let c=k+1;c<n;c++)s-=A[k][c]*coef[c];coef[k]=s/A[k][k];}
 const rest=points.map(([u,v,z])=>z-terms(u,v).reduce((s,t,k)=>s+t*coef[k],0)).sort((p,q)=>p-q);
 return rest[Math.floor(rest.length*.95)]-rest[Math.floor(rest.length*.05)];
}

/**
 * The field's lowest and highest heights, a typical steep slope and its `shape`: the
 * metres of relief left once the sheet's overall tilt and bow are taken away, on dry
 * ground. A world site read from cells far wider than the sheet is mostly one long
 * slope, whose contours are straight lines saying only which way is down. Measured once.
 */
export function fieldRelief(field){
 if(field._relief)return field._relief;
 let lo=Infinity,hi=-Infinity;
 const h=field.height;
 for(let i=0;i<h.length;i++){const v=h[i];if(v<lo)lo=v;if(v>hi)hi=v;}
 const range=(hi-lo)/10;
 let steep=0,shape=range;
 if(range>=.5){
  // The 95th-percentile slope on a sparse sample sets how close contours may sit.
  const slopes=[],dry=[],[x,y,w,hh]=field.extent;
  for(let j=1;j<24;j++)for(let i=1;i<24;i++){
   const p=[x+w*i/24,y+hh*j/24];
   slopes.push(field.slopeAt(p));
   if(!field.isWet(p))dry.push([i/24-.5,j/24-.5,field.heightAt(p)]);
  }
  slopes.sort((p,q)=>p-q);
  steep=slopes[Math.floor(slopes.length*.95)]||0;
  if(dry.length>=48)shape=Math.min(range,unexplained(dry));
 }
 field._relief={min:lo/10,max:hi/10,range,flat:range<.5,steep,shape};
 return field._relief;
}

/** Whether contours `interval` metres apart say more than the shading does: the ground
    keeps at least one interval of relief beyond its overall tilt and bow, so they bend. */
export function contoursSay(relief,interval){return relief.shape>=interval;}

const NICE=[1,2,5,10,20,25,50,100,200,250,500,1000];
/** The contour interval at `mpp`: no closer than about five pixels on the steep ground. */
export function contourInterval(relief,mpp){
 const want=Math.max(relief.range/40,relief.steep*mpp*5,.5);
 return NICE.find(n=>n>=want)||1000;
}

/** Hill shading over `box`: a small RGBA raster, light from the sun's side
    (`lighting`, lightOf: the north-west by default). */
export function shadeRaster(field,box,mpp,style,lighting=null){
 const relief=fieldRelief(field);
 const w=box[2]-box[0],h=box[3]-box[1];
 // About two pixels a sample, so a slope's edge is not a blur when the tile is drawn.
 const step=Math.max(field.cellM*.5,mpp*2),n=Math.max(2,Math.min(192,Math.ceil(w/step))),m=Math.max(2,Math.min(192,Math.ceil(h/step)));
 const sx=w/n,sy=h/m,data=new Uint8ClampedArray(n*m*4);
 // Exaggerate the relief when zoomed out, so a city-wide view still reads its hills,
 // but never past a slope of about one in two on the ground's steep parts: a steep
 // valley side exaggerated further goes flat dark as a slab across the sheet.
 const zoomed=Math.min(4,1+mpp/4),zf=(relief.steep>0?Math.max(1,Math.min(zoomed,.5/relief.steep)):zoomed)*(style.relief.strength||1)*((style.render?.slope??.5)*2);
 const shadow=rgba(style.relief.shadow,1).match(/\d+/g).map(Number),light=rgba(style.relief.light,1).match(/\d+/g).map(Number);
 const sun=lightOf(lighting),L=[sun.hill[0],sun.hill[1],Math.SQRT1_2],flat=L[2];
 let any=false;
 for(let j=0;j<m;j++)for(let i=0;i<n;i++){
  const x=box[0]+(i+.5)*sx,y=box[1]+(j+.5)*sy,d=Math.max(sx,sy,field.cellM);
  const rx=(field.heightAt([x+d,y])-field.heightAt([x-d,y]))/(2*d),ry=(field.heightAt([x,y+d])-field.heightAt([x,y-d]))/(2*d);
  const gx=rx*zf,gy=ry*zf,len=Math.hypot(gx,gy,1);
  // The light on the slope's face, less a tone for its steepness, so a steep face is
  // darker than a gentle one facing the same way and the foot of a hill shades off
  // into the flat. The response is soft: a slope never saturates into one flat tone.
  const v=(-gx*L[0]-gy*L[1]+L[2])/len-flat-.16*Math.tanh(Math.hypot(rx,ry)/.6),o=4*(j*n+i);
  if(v<0){data[o]=shadow[0];data[o+1]=shadow[1];data[o+2]=shadow[2];data[o+3]=100*(1-Math.exp(v*4.5));}
  else{data[o]=light[0];data[o+1]=light[1];data[o+2]=light[2];data[o+3]=65*(1-Math.exp(-v*5));}
  if(data[o+3]>2)any=true;
 }
 if(!any)return null;
 return {width:n,height:m,data,box:[...box],key:`${box.join(',')}|${relief.min}|${sun.sun}`};
}

/* Marching squares over a lattice fixed in the frame: segments [x0, y0, x1, y1, ...]. */
export function contourSegments(field,box,mpp,interval,onSegment=null){
 const step=Math.max(field.cellM,mpp*6);
 const gx0=Math.floor(box[0]/step)*step,gy0=Math.floor(box[1]/step)*step;
 const n=Math.ceil((box[2]-gx0)/step)+1,m=Math.ceil((box[3]-gy0)/step)+1;
 if(n*m>90000)return {minor:new Float32Array(0),index:new Float32Array(0)};
 const H=new Float32Array(n*m);
 let lo=Infinity,hi=-Infinity;
 for(let j=0;j<m;j++)for(let i=0;i<n;i++){const v=field.heightAt([gx0+i*step,gy0+j*step]);H[j*n+i]=v;if(v<lo)lo=v;if(v>hi)hi=v;}
 const minor=[],index=[];
 for(let level=Math.ceil(lo/interval)*interval;level<=hi;level+=interval){
  const out=Math.round(level/interval)%5===0?index:minor;
  for(let j=0;j+1<m;j++)for(let i=0;i+1<n;i++){
   const a=H[j*n+i],b=H[j*n+i+1],c=H[(j+1)*n+i+1],d=H[(j+1)*n+i];
   const code=(a>level?1:0)|(b>level?2:0)|(c>level?4:0)|(d>level?8:0);
   if(code===0||code===15)continue;
   const x=gx0+i*step,y=gy0+j*step;
   const e=[
    ()=>[x+step*(level-a)/(b-a),y],()=>[x+step,y+step*(level-b)/(c-b)],
    ()=>[x+step*(level-d)/(c-d),y+step],()=>[x,y+step*(level-a)/(d-a)],
   ];
   const seg=(p,q)=>{const P=e[p](),Q=e[q]();out.push(P[0],P[1],Q[0],Q[1]);onSegment?.(level,P,Q);};
   switch(code){
    case 1:case 14:seg(3,0);break;case 2:case 13:seg(0,1);break;case 3:case 12:seg(3,1);break;
    case 4:case 11:seg(1,2);break;case 6:case 9:seg(0,2);break;case 7:case 8:seg(3,2);break;
    case 5:seg(3,0);seg(1,2);break;case 10:seg(0,1);seg(2,3);break;
   }
  }
 }
 return {minor:Float32Array.from(minor),index:Float32Array.from(index)};
}

// One height per world-aligned cell. Look beyond the tile for competitors
// so both halves of a number straddling a seam choose the same segment.
function contourLabels(field,box,mpp,interval,style,footprint){
 const pitch=mpp*(240-120*style.render.contours),size=mpp*11;
 const [l,t,r,b]=box.map((v,i)=>v+(i<2?-1:1)*pitch);
 const labels=new Map();
 contourSegments(field,[l,t,r,b],mpp,interval,(level,p,q)=>{
  const x=(p[0]+q[0])/2,y=(p[1]+q[1])/2,i=Math.floor(x/pitch),j=Math.floor(y/pitch);
  const d=Math.hypot(x/pitch-i-.5,y/pitch-j-.5);
  if(d>.25||field.isWet([x,y])||footprint.some(ring=>pointIn(x,y,ring)))return;
  const key=i+','+j,score=d+(level%(5*interval)?.3:0);
  if(labels.has(key)&&labels.get(key).score<=score)return;
  const text=String(level)+' m';
  labels.set(key,{x,y,score,text,angle:Math.atan((q[1]-p[1])/(q[0]-p[0]))||0,
   size,width:text.length*size*.62,family:style.type.family,weight:500,tracking:0,
   fill:style.ink,halo:style.paper,haloPx:1.6,kind:'contour'});
 });
 return [...labels.values()].filter(a=>a.x>=box[0]-a.width&&a.x<=box[2]+a.width&&a.y>=box[1]-a.width&&a.y<=box[3]+a.width);
}

/* Contours stop at the shore: segments whose middle is in water are dropped. */
function dryOnly(field,segs){
 if(!field.water.length)return segs;
 const keep=list=>{
  const out=[];
  for(let k=0;k+3<list.length;k+=4)if(!field.isWet([(list[k]+list[k+2])/2,(list[k+1]+list[k+3])/2]))out.push(list[k],list[k+1],list[k+2],list[k+3]);
  return Float32Array.from(out);
 };
 return {minor:keep(segs.minor),index:keep(segs.index)};
}

/**
 * Slope hachures: short strokes down the fall line on a lattice fixed in the frame for
 * this scale, longer and closer on steeper ground, none on the flat, in water or under
 * the town (`footprint`). Segments [x0, y0, x1, y1, ...] for steep and for gentle ground.
 */
export function slopeHachures(field,box,mpp,footprint=[]){
 const step=Math.max(field.cellM*2,mpp*10),steep=[],gentle=[];
 const gx0=Math.floor(box[0]/step),gy0=Math.floor(box[1]/step),gx1=Math.ceil(box[2]/step),gy1=Math.ceil(box[3]/step);
 if((gx1-gx0)*(gy1-gy0)>40000)return {steep:new Float32Array(0),gentle:new Float32Array(0)};
 const rings=footprint.filter(r=>r.length>=3).map(r=>({r,b:boxOf(r)}));
 const inTown=(x,y)=>rings.some(({r,b})=>x>=b[0]&&x<=b[2]&&y>=b[1]&&y<=b[3]&&pointIn(x,y,r));
 for(let j=gy0;j<=gy1;j++)for(let i=gx0;i<=gx1;i++){
  // A little jitter, the same at every tile: the strokes stand in loose engraved rows.
  const h=Math.imul(i*73856093^j*19349663,0x27d4eb2d)>>>0;
  const x=(i+.5+((h&255)/255-.5)*.2)*step,y=(j+.5+(((h>>8)&255)/255-.5)*.2)*step;
  if(x<box[0]||x>box[2]||y<box[1]||y>box[3])continue;
  const e=Math.max(field.cellM,step*.4);
  const dx=(field.heightAt([x+e,y])-field.heightAt([x-e,y]))/(2*e),dy=(field.heightAt([x,y+e])-field.heightAt([x,y-e]))/(2*e);
  const s=Math.hypot(dx,dy);
  if(s<.08||((h>>16)&255)/255>s*3)continue;
  if(field.isWet([x,y])||inTown(x,y))continue;
  const len=step*Math.min(.8,.35+s*.7),ux=-dx/s,uy=-dy/s;
  (s>.35?steep:gentle).push(x-ux*len*.5,y-uy*len*.5,x+ux*len*.5,y+uy*len*.5);
 }
 return {steep:Float32Array.from(steep),gentle:Float32Array.from(gentle)};
}
function pointIn(x,y,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}

/* Hachures along a cliff, on its downhill side. */
function cliffHachures(field,line,mpp){
 const segs=[],gap=Math.max(2,mpp*4),len=Math.max(3,mpp*7);
 for(let k=1;k<line.length;k++){
  const a=line[k-1],b=line[k],l=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if(!l)continue;
  const u=[(b[0]-a[0])/l,(b[1]-a[1])/l];
  let nx=-u[1],ny=u[0];
  const mid=[(a[0]+b[0])/2,(a[1]+b[1])/2];
  if(field.heightAt([mid[0]+nx*6,mid[1]+ny*6])>field.heightAt([mid[0]-nx*6,mid[1]-ny*6])){nx=-nx;ny=-ny;}
  for(let s=gap/2;s<l;s+=gap){
   const p=[a[0]+u[0]*s,a[1]+u[1]*s],r=len*(.6+.4*Math.abs(Math.sin(s*1.7+k)));
   segs.push(p[0],p[1],p[0]+nx*r,p[1]+ny*r);
  }
 }
 return segs;
}

/**
 * The ground under every district: countryside and fields, the built footprint, the
 * relief and the water. extra: {mpp, header, cache (per document), chunks (indexed, by id)}.
 */
/* The open country's colour under a climate: sand round a desert town, dry grass on the
   steppe, a summer-parched warm land, a lusher green in the tropics, the grey-green of the
   cold. Its fields take a little of it, its grazing as much. A survey sheet stays white. */
const CLIMATE_TINT={desert:['#dcc48e',.42,.25],steppe:['#cfc58c',.28,.15],mediterranean:['#d9c994',.18,.1],tropical:['#93b877',.16,.08],cold:['#d3d8cd',.3,.18],
 tundra:['#d8dccf',.45,.3]};
/* The town's own ground under a dry climate: its yards, courts and open ground packed
   earth and sand, not a temperate sheet's green; its watered gardens and parks keep a
   little of their green. A survey sheet, the night's dark and the flat palettes keep
   their own. */
const DRY_TOWN={desert:['#dcc28c',.8],steppe:['#d3c48f',.35]};
const WATERED={garden:.35,park:.5};
export function climateStyle(style,farming){
 const tint=CLIMATE_TINT[farming];
 if(!tint||style.family==='survey'||style.family==='flat')return style;
 const [colour,ground,fields]=tint;
 // The grazing (the fifth colour, pasture's) is the open country's, not a watered field's.
 const out={...style,countryside:mix(style.countryside,colour,ground),fields:style.fields.map((f,i)=>mix(f,colour,i===4?ground:fields))};
 const dry=DRY_TOWN[farming];
 if(!dry||style.family==='night'||style.family==='flat')return out;
 const [sand,k]=dry;
 out.land=mix(style.land,sand,k);
 out.lot=mix(style.lot,sand,k);
 out.block=mix(style.block,sand,k*.8);
 out.green=mix(style.green,sand,k*.5);
 out.wards=Object.fromEntries(Object.entries(style.wards).map(([ward,c])=>[ward,mix(c,sand,k*(WATERED[ward]??.8))]));
 return out;
}

/* A river's line with each end that lies in other water (its mouth, carried on under the
   sea or a lake) drawn back by one and a half times its width. */
function shortOfMouths(body,field){
 let line=body.centreline;
 const back=pts=>{
  const end=pts[pts.length-1],other=field.water.find(w=>w!==body&&w.polygon&&w.kind!=='river'&&field.waterAt(end)===w);
  if(!other)return pts;
  let left=body.width_m*1.5,out=[...pts];
  while(out.length>=2&&left>0){
   const a=out[out.length-2],b=out[out.length-1],L=Math.hypot(b[0]-a[0],b[1]-a[1]);
   if(L>left){out[out.length-1]=[b[0]+(a[0]-b[0])*left/L,b[1]+(a[1]-b[1])*left/L];left=0;}
   else{out.pop();left-=L;}
  }
  return out.length>=2?out:pts;
 };
 line=back(line);
 return back([...line].reverse()).reverse();
}

/* The largest lake winter freezes over on the sheet, in square metres. */
const FROZEN_MAX_M2=1.5e6;

/* The shallows: the water's light share at `d` metres from the shore, SHALLOW_LIGHT at
   the shore falling smoothly to none at SHALLOW_M, drawn as SHALLOW_BANDS strokes inside
   the water (half as wide as each reaches, closer together near the shore where the
   light changes fastest), each alpha chosen so the stack composes to that share. Four
   strokes (150/70/28/9 m) drew four hard steps. A foam line FOAM_M wide along the shore. */
const SHALLOW_M=90,SHALLOW_LIGHT=.9,SHALLOW_POWER=1.6,SHALLOW_BANDS=48,FOAM_M=1.6;
export const shallowLight=d=>d>=SHALLOW_M?0:SHALLOW_LIGHT*(1-Math.max(0,d)/SHALLOW_M)**SHALLOW_POWER;
export const SHALLOWS=(()=>{
 const reach=k=>SHALLOW_M*(k/SHALLOW_BANDS)**1.35,bands=[];
 let under=0;
 for(let k=SHALLOW_BANDS;k>=1;k--){
  // Band k reaches reach(k); between reach(k-1) and reach(k) it and the wider ones lie.
  const share=shallowLight((reach(k-1)+reach(k))/2);
  const alpha=1-(1-share)/(1-under);
  bands.push({width:2*reach(k),alpha:Math.max(0,Math.min(1,alpha))});
  under=share;
 }
 return bands;
})();
const ringArea=ring=>{let s=0;for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length];s+=a[0]*b[1]-b[0]*a[1];}return Math.abs(s)/2;};

// CS-5 / G: authored cover belongs under roads and buildings. Scatter on
// one frame lattice, clipped to this tile plus a crown at its edge, so
// neighbouring tiles and print sinks agree. Never allocate a world mask.
function groundMaterials(ops,field,style,box,lod,extra){
 for(const edit of extra.header?.intent?.terrainEdits||[]){
  if(edit.op!=='stroke'||!['forest','marsh','farm'].includes(edit.brush))continue;
  const forest=edit.brush==='forest',farm=edit.brush==='farm',cellM=forest?9:7;
  const wear=globalThis.CartoVoxMaterials.variation(forest?'ground.grass':'ground.mud',{seed:edit.seed});
  const origin=box.slice(0,2).map(x=>(Math.floor(x/cellM)-1)*cellM);
  const grid={origin,cellM,cols:Math.ceil((box[2]-origin[0])/cellM)+1,rows:Math.ceil((box[3]-origin[1])/cellM)+1};
  const mask=strokeMask(grid,edit);
  if(!mask)continue;
  const marks=[],furrows=[];
  for(let i=0;i<mask.weights.length;i++){
   const x=mask.origin[0]+i%mask.cols*cellM,y=mask.origin[1]+Math.floor(i/mask.cols)*cellM;
   const h=hash32(Math.imul(x,65537)^y^edit.seed);
   if((h>>>16)>=65536*edit.strength*mask.weights[i])continue;
   const a=x+cellM*(.17+.66*(h&255)/255),b=y+cellM*(.17+.66*((h>>>8)&255)/255);
   if(!field.cellOf([a,b])||field.isWet([a,b]))continue;
   if(farm){
    // Aligned strips across brush dabs and tile boundaries. Each terrace
    // stops at the water, which is drawn above the fields.
    marks.push([[x,y],[x+cellM,y],[x+cellM,y+cellM],[x,y+cellM]]);
    for(const d of [.25,.75])furrows.push(x+d*cellM,y,x+d*cellM,y+cellM);
    continue;
   }
   const size=.8+.4*wear.sample(a,b)[2];
   if(forest)marks.push(a,b,(3+(h%20)/10)*size);
   else marks.push(a-3,b,a+3,b,a,b,a-1,b-3*size,a,b,a+2,b-2*size);
  }
  if(!marks.length)continue;
  if(farm){
   ops.push({layer:LAYERS.fields,kind:'polygons',role:'farm-patch',fill:style.wards.farm||style.lot,source:{rings:marks}});
   ops.push({layer:LAYERS.fields,kind:'lines',role:'furrows',stroke:style.treeDark,width:1.8,alpha:.55,source:{segments:Float32Array.from(furrows)}});
  }else if(forest){
   for(const op of treeOps(style,Float32Array.from(marks),null,lod,extra.light,extra.mpp))ops.push({...op,layer:LAYERS.fields});
  }else ops.push({layer:LAYERS.fields,kind:'lines',stroke:mix(style.treeDark,style.waterDeep,.5),width:.9,minPx:.55,source:{segments:Float32Array.from(marks)}});
 }
 for(const sea of ['ice','lava']){
  const rings=field.water.filter(b=>b.sea===sea&&b.polygon&&meets(boxOf(b.polygon),box)).flatMap(b=>openKeyholes(b.polygon));
  if(!rings.length)continue;
  const ice=sea==='ice',source={rings};
  const material=globalThis.CartoVoxMaterials.colours('water.'+sea,style);
  ops.push({layer:LAYERS.water,kind:'polygons',fill:ice?style.ice||mix(style.paper,material.base,.35):mix(material.base,style.ink,.5),legend:'water',source});
  if(lod==='full'||lod==='buildings')ops.push({layer:LAYERS.waterDetail,kind:'polygons',texture:'water.'+sea,alpha:.85,source});
  ops.push({layer:LAYERS.waterDetail,kind:'polygons',stroke:ice?style.iceEdge||style.waterEdge:'#ffad37',width:ice?1:4,minPx:1,clip:true,source});
 }
}

export function paintGround(field,footprint,styleId,lod,box,extra={}){
 const farming=extra.header?farmingFor(extra.header):'temperate';
 const style=climateStyle(styleFor(styleId),farming),ops=[],mpp=extra.mpp??1,cache=extra.cache||{};
 const overview=lod==='overview',close=lod==='buildings'||lod==='full';
 // The country covers the ground and no more: past the field's edge (the square of tiles
 // over a sheet that is not square reaches past it) a plain band with no relief read as a seam.
 // The paper shows there, as it does past the tiles.
 const [fx,fy,fw,fh]=field.extent,ground=[Math.max(box[0],fx),Math.max(box[1],fy),Math.min(box[2],fx+fw),Math.min(box[3],fy+fh)];
 const onGround=ground[2]>ground[0]&&ground[3]>ground[1];
 if(onGround)ops.push({layer:LAYERS.ground,kind:'polygons',fill:style.countryside,source:{rings:[[[ground[0],ground[1]],[ground[2],ground[1]],[ground[2],ground[3]],[ground[0],ground[3]]]]}});

 // Fields, woods and hedgerows round the town.
 if(extra.header){
  if(!cache.fieldRoads)cache.fieldRoads=fieldRoads(extra.header,id=>extra.chunks?.get(id)?.chunk);
  if(!cache.countryside){
   const avoid=(extra.header.plan?.walls||[]).map(w=>w.glacis?.outer).filter(Array.isArray);
   cache.countryside=countryside(field,footprint,extra.header.frame.extent,extra.header.seed||0,cache.fieldRoads,farming,forestFor(extra.header),villageFor(extra.header),avoid);
  }
  const land=cache.countryside,byColour=new Map(),furrows=new Map(),vines=new Map(),gardens=[],pasture=[],terraces=[];
  for(const plot of land.plots){
   if(!meets(plot.box,box))continue;
   // Each field in its own colour: the last fields before open country fade into it under
   // the farmland's washes, laid over them all below (washOps).
   // Vines are a dark green in rows; paddies hold water under the young rice.
   const colour=plot.kind==='wood'?style.green:plot.kind==='vineyard'?mix(style.green,style.fields[plot.colour%style.fields.length],.45)
    :plot.kind==='paddy'?mix(style.fields[plot.colour%style.fields.length],style.waterDeep,.32):style.fields[plot.colour%style.fields.length];
   (byColour.get(colour)||byColour.set(colour,[]).get(colour)).push(plot.ring);
   if(plot.kind==='terrace'&&!overview&&!plot.frayed&&plot.fade<.2)terraces.push(plot.ring);
   // A field wholly under the washes shows none of its pattern.
   if(!close||!style.textures.ground||fadeEase(plot.fade)>=1||plot.frayed)continue;
   if(plot.kind==='allotments')gardens.push(plot.ring);
   else if(plot.kind==='pasture'||plot.kind==='orchard'||plot.kind==='olive'||plot.kind==='palm')pasture.push(plot.ring);
   else if(plot.kind!=='wood'&&plot.kind!=='paddy'){
    // A vineyard's rows run as a field's furrows do, along the hill.
    const bucket=((Math.round(plot.angle/(Math.PI/12))%12)+12)%12,rows=plot.kind==='vineyard'?vines:furrows;
    (rows.get(bucket)||rows.set(bucket,[]).get(bucket)).push(plot.ring);
   }
  }
  for(const [fill,rings] of byColour)ops.push({layer:LAYERS.fields,kind:'polygons',fill,legend:'fields',source:{rings}});
  for(const [bucket,rings] of furrows)ops.push({layer:LAYERS.fields,kind:'polygons',texture:'furrows',textureAngle:bucket*Math.PI/12,source:{rings}});
  for(const [bucket,rings] of vines)ops.push({layer:LAYERS.fields,kind:'polygons',texture:'vines',textureAngle:bucket*Math.PI/12,source:{rings}});
  if(gardens.length)ops.push({layer:LAYERS.fields,kind:'polygons',texture:'garden',source:{rings:gardens}});
  if(pasture.length)ops.push({layer:LAYERS.fields,kind:'polygons',texture:'grass',source:{rings:pasture}});
  if(!overview){
   // A faded field at the farmland's edge has no hedge drawn round it; the steppe's
   // open fields have none at all.
   const hedges=farming==='steppe'||farming==='tundra'?[]:land.parcels.filter(p=>meets(p.box,box)&&!(p.fade>=FADED)).map(p=>p.ring);
   if(hedges.length)ops.push({layer:LAYERS.fields,kind:'polygons',stroke:style.hedge,width:1.6,minPx:.5,alpha:.8,source:{rings:hedges}});
   // A terrace's dry-stone wall along its downhill side: each step drawn as its own field.
   if(terraces.length)ops.push({layer:LAYERS.fields,kind:'polygons',stroke:mix(style.hedge,style.ink,.35),width:1,minPx:.45,alpha:.7,source:{rings:terraces}});
   const trees=land.trees.filter(t=>meets(t.box,box));
   // Olives are a grey-green, date palms a dark crown; woods and orchards the style's own.
   // In spring the orchards are in blossom.
   const tints={olive:mix(style.tree,'#b4b49a',.35),palm:mix(style.tree,style.treeDark,.45),...(style.blossom?{orchard:style.blossom}:{})};
   for(const kind of style.blossom?[null,'olive','palm','orchard']:[null,'olive','palm']){
    const own=trees.filter(t=>(tints[t.kind]?t.kind:null)===kind);
    if(!own.length)continue;
    const points=Float32Array.from(own.flatMap(t=>Array.from(t.points)));
    ops.push(...treeOps(kind?{...style,tree:tints[kind],...(kind==='orchard'?{}:{treeTints:null})}:style,points,null,lod,extra.light,mpp));
   }
  }
  // The farmland fades into the open country under washes of the country's colour, over
  // its fields, their patterns and its hedges alike, along its own wandering edge.
  ops.push(...washOps(land.wash,ground,style.countryside,LAYERS.fields));
  // A mining town's workings on the slopes round it (cartovox-city-upland.js).
  if(cache.mines===undefined)cache.mines=mineWorkings(extra.header,field,footprint,cache.fieldRoads);
  if(cache.mines)ops.push(...mineOps(cache.mines,style,lod,box));
  // A crossroads market town's fair field beside a road out (cartovox-city-upland.js).
  const fair=fairOf(extra.header,field,footprint,cache,extra.chunks);
  if(fair)ops.push(...fairOps(fair,style,lod,box));
 }

 const land=footprint.filter(ring=>meets(boxOf(ring),box));
 if(land.length){
  ops.push({layer:LAYERS.ground,kind:'polygons',fill:mix(style.land,style.countryside,.45),source:{rings:land}});
  // A soft edge, not a cut line: the country's colour washed in over the outline, no
  // wider than the gap the fields leave, so no pale band rings the town.
  if(!close)for(const [width,alpha] of [[16,.3],[6,.35]])ops.push({layer:LAYERS.ground,kind:'polygons',stroke:style.countryside,width,alpha,source:{rings:land}});
 }
 if(land.length&&close&&style.textures.ground)ops.push({layer:LAYERS.ground,kind:'polygons',texture:'dirt',alpha:.6,source:{rings:land}});

 // The shape of the land, only where the field has heights: past its edge a sample
 // would repeat the edge's row and draw streaks.
 const relief=fieldRelief(field);
 if(!relief.flat&&onGround){
  if(extra.relief!==false&&style.render?.slope!==0){
   const raster=shadeRaster(field,ground,mpp,style,extra.light);
   if(raster)ops.push({layer:LAYERS.relief,kind:'image',alpha:overview?.9:.75,raster,source:{rings:[]}});
  }
  const contours=style.render?.contours?'always':style.relief.contours;
  // Real hills read at every scale: from afar a style that keeps contours for close up
  // still draws its index contours over ground with a few tens of metres of relief. A
  // long even slope is not a hill, and contours too far apart for the ground's own
  // shape would only rule straight lines along it: those are left to the shading.
  const hilly=relief.shape>=40;
  const interval=contourInterval(relief,mpp),indexOnly=overview&&contours!=='always';
  const minor=!indexOnly&&contoursSay(relief,interval),index=contoursSay(relief,5*interval);
  if((contours==='always'||!overview||hilly)&&(minor||index)){
   if(style.render?.contours){
    const items=contourLabels(field,ground,mpp,interval,style,footprint);
    if(items.length)ops.push({kind:'text',layer:LAYERS.contours,items,source:{rings:[]}});
   }
   const segs=dryOnly(field,contourSegments(field,ground,mpp,interval));
   // Without index lines of their own, the index levels are drawn as the rest.
   const fine=minor?(index?segs.minor:Float32Array.from([...segs.minor,...segs.index])):null;
   if(fine?.length)ops.push({layer:LAYERS.contours,kind:'lines',stroke:style.relief.contour,width:.5,minPx:.6,alpha:style.relief.contourAlpha*.7,...(index?{}:{legend:'contours'}),source:{segments:fine}});
   if(index&&segs.index.length)ops.push({layer:LAYERS.contours,kind:'lines',stroke:style.relief.contour,width:.9,minPx:1.1,alpha:style.relief.contourAlpha*(indexOnly?.8:1),legend:'contours',source:{segments:segs.index}});
  }
  // The pen-drawn styles hachure their slopes down the fall line, outside the town.
  const strength=(style.render?.slope??.5)*2;
  if(hilly&&strength&&(HACHURED.has(style.family)||HACHURED.has(style.id.split('~')[0]))){
   const marks=slopeHachures(field,ground,mpp,footprint);
   const hint=extra.ink?{pen:{hatch:{by:'slope'}}}:{};
   if(marks.gentle.length)ops.push({layer:LAYERS.fields,kind:'lines',stroke:style.ink,width:.5,minPx:.55,alpha:.28*strength,...hint,source:{segments:marks.gentle}});
   if(marks.steep.length)ops.push({layer:LAYERS.fields,kind:'lines',stroke:style.ink,width:.8,minPx:.8,alpha:.45*strength,...hint,source:{segments:marks.steep}});
  }
 }
 for(const line of field.cliffs){
  if(line.length<2||!meets(boxOf(line),box))continue;
  ops.push({layer:LAYERS.contours,kind:'lines',stroke:style.ink,width:.8,minPx:1,source:{rings:[line]},legend:'cliffs'});
  const strength=(style.render?.cliffs??.5)*2;
  if(strength)ops.push({layer:LAYERS.contours,kind:'lines',stroke:style.ink,width:.35*strength,minPx:.6*strength,alpha:Math.min(1,.8*strength),source:{segments:Float32Array.from(cliffHachures(field,line,mpp))}});
 }

 // Salt flats: white crust with a faint shoreline, a damp margin inside it and, close up,
 // the crust's cracked plates. Under any water drawn on them.
 const flats=(field.salt||[]).filter(body=>meets(boxOf(body.polygon),box)).map(body=>body.polygon);
 if(flats.length){
  const crust=mix(style.land,'#ffffff',.72),source={rings:flats},group='salt-flat';
  ops.push({layer:LAYERS.banks,kind:'polygons',fill:crust,legend:'salt',group,source});
  for(const [width,alpha] of [[40,.18],[12,.3]])ops.push({layer:LAYERS.banks,kind:'polygons',stroke:mix(crust,style.bank,.45),width,alpha,clip:true,group,source});
  ops.push({layer:LAYERS.banks,kind:'polygons',stroke:mix(crust,style.ink,.3),width:.8,minPx:.5,alpha:.55,group,source});
  if(close){
   const cracks=crustCracks(flats,box,extra.header?.seed>>>0||0);
   if(cracks.length)ops.push({layer:LAYERS.banks,kind:'lines',stroke:mix(crust,style.ink,.22),width:.35,minPx:.35,alpha:.7,group,source:{segments:Float32Array.from(cracks)}});
  }
 }

 // Water: banks, the body, its depth towards the middle, ripples and its edge.
 // An island is a keyhole in its water's one ring; drawn as rings of their own, its
 // slit gets no bank, light or edge, while the water fills the same.
 // In winter a pond or small lake is frozen over (style.ice): drawn as ice, not open
 // water. A great lake or a coast drawn as one stays open.
 const iced=body=>!!style.ice&&body.kind==='lake'&&ringArea(body.polygon)<=FROZEN_MAX_M2;
 const frozen=style.ice?field.water.filter(body=>body.polygon&&iced(body)&&meets(boxOf(body.polygon),box)).flatMap(body=>openKeyholes(body.polygon)):[];
 if(frozen.length){
  const source={rings:frozen};
  ops.push({layer:LAYERS.banks,kind:'polygons',stroke:style.bank,width:5,minPx:1,source});
  ops.push({layer:LAYERS.water,kind:'polygons',fill:style.ice,legend:'water',source});
  ops.push({layer:LAYERS.waterDetail,kind:'polygons',stroke:style.iceEdge,width:1,minPx:.75,source});
 }
 groundMaterials(ops,field,style,box,lod,extra);
 // The water the author drew in the city lies over the town's ground and blocks (a
 // river drawn through a planned town is not lost under its squares), under its streets
 // and bridges; the water the site gave the town lies under everything, as before.
 const drawn=body=>body.source==='authored'&&body.kind!=='sea';
 const waterOps=(ops,open,lines,deep=()=>true)=>{
  const polygons=open.flatMap(body=>openKeyholes(body.polygon));
  // Rivers drawn as lines go under the sea and the lakes, so a river's mouth closes on
  // the shore and the round end of its line is hidden under the open water. Before, a
  // river drawn past the shore was painted out over the sea to a rounded end.
  for(const body of lines){
   const source={rings:[body.centreline]};
   ops.push({layer:LAYERS.banks,kind:'lines',stroke:style.bank,width:body.width_m+8,minPx:2,cap:'round',source});
   ops.push({layer:LAYERS.water,kind:'lines',stroke:style.waterEdge,width:body.width_m+1.4,minPx:1.6,cap:'round',source});
   ops.push({layer:LAYERS.water,kind:'lines',stroke:style.water,width:body.width_m,minPx:1,cap:'round',legend:'water',source});
   // Its deep middle stops short of a mouth, which is drawn over the open water.
   if(deep(body)&&body.width_m>8)ops.push({layer:LAYERS.waterDetail,kind:'lines',stroke:style.waterDeep,width:body.width_m*.45,minPx:.5,cap:'round',alpha:.6,source:{rings:[shortOfMouths(body,field)]}});
  }
  if(polygons.length){
   const source={rings:polygons};
   ops.push({layer:LAYERS.banks,kind:'polygons',stroke:style.bank,width:7,minPx:1.2,source});
   // The water covers the inner half of the damp strand.
   if(close)ops.push({layer:LAYERS.banks,kind:'polygons',stroke:mix(style.bank,style.waterDeep,.38),width:3.6,alpha:.8,source});
   ops.push({layer:LAYERS.water,kind:'polygons',fill:style.waterDeep,legend:'water',source});
   // A round stroke clipped to the body is the sublevel set of the
   // distance to its shore. Sample those distances in vector space so
   // print, tile edges and islands get the same gradient without a bitmap.
   // A painted lake's shallows reach as far as its depth does not (its `spread`), and a
   // shallow one is light all over; the rest keep the sea's.
   for(const [scale,rings] of shallowGroups(open))for(const {width,alpha} of SHALLOWS)
    ops.push({layer:LAYERS.waterDetail,kind:'polygons',stroke:style.waterLight,width:width*scale,alpha,clip:true,source:{rings}});
   const shallow=open.filter(b=>Number.isFinite(b.depth_m)&&b.depth_m<3);
   if(shallow.length)ops.push({layer:LAYERS.waterDetail,kind:'polygons',fill:style.waterLight,alpha:.35,source:{rings:shallow.flatMap(b=>openKeyholes(b.polygon))}});
   if(!overview&&style.textures.water!=='none')ops.push({layer:LAYERS.waterDetail,kind:'polygons',texture:style.textures.water==='lines'?'waterlines':'ripples',alpha:close?1:.6,source});
   ops.push({layer:LAYERS.waterDetail,kind:'polygons',stroke:mix(style.waterLight,style.night?style.waterLight:'#ffffff',.55),width:FOAM_M*2,minPx:.75,alpha:.5,clip:true,source});
   ops.push({layer:LAYERS.waterDetail,kind:'polygons',stroke:style.waterEdge,width:1,minPx:.75,source});
   // A braided river's threads part round its bars, bare gravel, and its islands, grown over.
   const bars=open.flatMap(body=>body.polygon&&body.bars&&meets(boxOf(body.polygon),box)?body.bars:[]);
   const islands=open.flatMap(body=>body.polygon&&body.islands&&meets(boxOf(body.polygon),box)?body.islands:[]);
   if(bars.length){
    ops.push({layer:LAYERS.waterDetail,kind:'polygons',fill:mix(style.bank,style.land,.35),source:{rings:bars}});
    ops.push({layer:LAYERS.waterDetail,kind:'polygons',stroke:style.waterEdge,width:1,minPx:.6,alpha:.7,source:{rings:bars}});
   }
   if(islands.length){
    ops.push({layer:LAYERS.waterDetail,kind:'polygons',fill:mix(style.land,style.tree,.25),source:{rings:islands}});
    ops.push({layer:LAYERS.waterDetail,kind:'polygons',stroke:style.waterEdge,width:1,minPx:.75,source:{rings:islands}});
   }
  }
 };
 const open=field.water.filter(body=>body.polygon&&!body.sea&&!body.liquid&&!iced(body)&&meets(boxOf(body.polygon),box));
 const lines=field.water.filter(body=>body.centreline&&meets(boxOf(body.centreline),box));
 // A drawn river is drawn twice: under the sea as every river is, so its mouth closes
 // on the shore, and over the town's ground stopping at that shore.
 waterOps(ops,open.filter(b=>!drawn(b)),lines,b=>!drawn(b));
 const own=[];
 waterOps(own,open.filter(drawn),lines.filter(drawn).map(b=>({...b,centreline:shortOfMouths(b,field)})));
 lakeShores(own,field,style,box,lod,extra);
 const lifted={[LAYERS.banks]:LAYERS.drawnBanks,[LAYERS.water]:LAYERS.drawnWater,[LAYERS.waterDetail]:LAYERS.drawnWaterDetail};
 for(const op of own)ops.push({...op,layer:lifted[op.layer]??op.layer});
 // Fields are cut to the glacis's smooth outer edge, not the field lattice's stairs.
 const glacis=(extra.header?.plan?.walls||[]).map(w=>w.glacis?.outer).filter(Array.isArray);
 if(glacis.length){
  const [fx,fy,fw,fh]=field.extent;
  const mask={rings:[[[fx-10,fy-10],[fx+fw+10,fy-10],[fx+fw+10,fy+fh+10],[fx-10,fy+fh+10]],...glacis]};
  for(const op of ops)if(op.layer===LAYERS.fields)op.mask=mask;
 }
 return ops;
}

/* Painted lakes grouped by how far their shallows reach (1 is the sea's). */
function shallowGroups(bodies){
 const groups=new Map();
 for(const b of bodies){
  const scale=Number.isFinite(b.spread)?Math.round((1.5-b.spread)*20)/20:1;
  (groups.get(scale)||groups.set(scale,[]).get(scale)).push(...openKeyholes(b.polygon));
 }
 return groups;
}

/** What each liquid a painted lake may hold is drawn in: its deep body, the light it
    gives off at the shore, its edge and the glow it casts on the ground round it. Map
    content, not app chrome. */
export const LIQUID_INKS={
 lava:{deep:'#a3300a',light:'#ffb23f',edge:'#ffd27a',glow:'#ff6a1a',texture:'water.lava'},
 acid:{deep:'#3f8f1a',light:'#d6ff52',edge:'#f0ffb0',glow:'#9dff3a'},
 magic:{deep:'#4b2c9e',light:'#d3adff',edge:'#f4e8ff',glow:'#b36dff'},
};

/* A lake's sand banks, the glowing liquids, and the docks an author allowed on its
   shore: all from the water bodies themselves, so the plan, a print and the tilted view
   draw the same thing. */
function lakeShores(ops,field,style,box,lod,extra){
 const close=lod==='buildings'||lod==='full';
 const near=field.water.filter(b=>b.polygon&&meets(boxOf(b.polygon),[box[0]-40,box[1]-40,box[2]+40,box[3]+40]));
 const sand=near.filter(b=>b.sand).flatMap(b=>openKeyholes(b.polygon));
 if(sand.length){
  const beach=mix(style.bank,'#ecd9a0',.6);
  ops.push({layer:LAYERS.banks,kind:'polygons',stroke:beach,width:20,minPx:1.5,source:{rings:sand}});
  if(close)ops.push({layer:LAYERS.banks,kind:'polygons',stroke:mix(beach,'#ffffff',.35),width:9,minPx:.8,alpha:.7,source:{rings:sand}});
 }
 for(const [liquid,ink] of Object.entries(LIQUID_INKS)){
  const rings=near.filter(b=>b.liquid===liquid).flatMap(b=>openKeyholes(b.polygon));
  if(!rings.length)continue;
  const source={rings},glow=style.night?1.6:1;
  for(const [width,alpha] of [[48,.08],[30,.12],[16,.2]])ops.push({layer:LAYERS.banks,kind:'polygons',stroke:ink.glow,width,alpha:Math.min(1,alpha*glow),minPx:1,source});
  ops.push({layer:LAYERS.water,kind:'polygons',fill:ink.deep,legend:'water',source});
  for(const {width,alpha} of SHALLOWS)ops.push({layer:LAYERS.waterDetail,kind:'polygons',stroke:ink.light,width:width*.6,alpha,clip:true,source});
  if(ink.texture&&close)ops.push({layer:LAYERS.waterDetail,kind:'polygons',texture:ink.texture,alpha:.6,source});
  ops.push({layer:LAYERS.waterDetail,kind:'polygons',stroke:ink.edge,width:1.4,minPx:.8,source});
 }
 // A lake whose docks quarter the plan laid (cartovox-city-shore.js) has its quay, and
 // the quay its jetties; these drawn jetties are for one too far from the town for that.
 const laid=new Set((extra.header?.plan?.lakeDocks||[]).map(e=>e.id));
 const docks=near.filter(b=>b.docks&&!b.liquid&&!laid.has(b.id));
 if(docks.length){
  const centre=townCentre(extra.header,field),boards=[];
  for(const body of docks)boards.push(...lakeDocks(body.polygon,centre));
  if(boards.length){
   const wood=mix(style.bank,style.ink,.45);
   ops.push({layer:LAYERS.waterDetail,kind:'polygons',fill:wood,stroke:mix(wood,style.ink,.4),width:.6,minPx:.4,source:{rings:boards}});
  }
 }
}

/* The middle of the town: its planned districts' box, else the sheet's middle. */
function townCentre(header,field){
 const ds=(header?.plan?.districts||[]).filter(d=>Array.isArray(d.bbox)&&d.type!=='network');
 if(ds.length){
  let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
  for(const x of ds){a=Math.min(a,x.bbox[0]);b=Math.min(b,x.bbox[1]);c=Math.max(c,x.bbox[2]);d=Math.max(d,x.bbox[3]);}
  return [(a+c)/2,(b+d)/2];
 }
 const [x,y,w,h]=field.extent;
 return [x+w/2,y+h/2];
}

/**
 * Jetties on a lake's shore, frame metres: up to eight, every 45 m or so along the side
 * nearest the town, each 3 m wide and running 10-18 m out into the water with a head
 * across its end. A jetty whose end would come ashore again is left out.
 */
export function lakeDocks(ring,centre){
 if(!Array.isArray(ring)||ring.length<3)return [];
 let signed=0;
 for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length];signed+=a[0]*b[1]-b[0]*a[1];}
 const turn=signed>0?1:-1,spots=[];
 let walked=0,next=22;
 for(let i=0;i<ring.length&&spots.length<4000;i++){
  const a=ring[i],b=ring[(i+1)%ring.length],len=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if(len<1e-6)continue;
  const ux=(b[0]-a[0])/len,uy=(b[1]-a[1])/len;
  for(;next<=walked+len;next+=45){
   const s=next-walked,p=[a[0]+ux*s,a[1]+uy*s];
   // The inward side: to the left of travel round a ring of positive area (y down).
   spots.push({p,n:[-uy*turn,ux*turn],u:[ux,uy],d:Math.hypot(p[0]-centre[0],p[1]-centre[1])});
  }
  walked+=len;
 }
 spots.sort((p,q)=>p.d-q.d);
 const out=[];
 for(const spot of spots.slice(0,8)){
  const {p,u}=spot,n=pointIn(p[0]+spot.n[0]*2,p[1]+spot.n[1]*2,ring)?spot.n:[-spot.n[0],-spot.n[1]];
  const length=10+(Math.abs(Math.round(p[0]*7+p[1]*13))%9),half=1.5;
  const end=[p[0]+n[0]*length,p[1]+n[1]*length];
  if(!pointIn(end[0],end[1],ring)||!pointIn(p[0]+n[0]*2,p[1]+n[1]*2,ring))continue;
  const r=(along,out_,w)=>[p[0]+u[0]*w+n[0]*out_+u[0]*along,p[1]+u[1]*w+n[1]*out_+u[1]*along];
  out.push([r(0,-2,-half),r(0,-2,half),r(0,length,half),r(0,length,-half)]);
  out.push([r(0,length-2.5,-4),r(0,length-2.5,4),r(0,length,4),r(0,length,-4)]);
 }
 return out;
}

/** A town's fair field, as its ground draws it: the view's cache (`cache`) filled with its
    roads, its countryside and the field itself, so the names place it where it is drawn. */
export function fairOf(header,field,footprint,cache,chunks){
 if(cache.fair!==undefined)return cache.fair;
 if(!cache.fieldRoads)cache.fieldRoads=fieldRoads(header,id=>chunks?.get(id)?.chunk);
 if(!cache.countryside){
  const avoid=(header.plan?.walls||[]).map(w=>w.glacis?.outer).filter(Array.isArray);
  cache.countryside=countryside(field,footprint,header.frame.extent,header.seed||0,cache.fieldRoads,farmingFor(header),forestFor(header),villageFor(header),avoid);
 }
 return cache.fair=fairFieldOf(header,field,footprint,cache.fieldRoads,cache.countryside);
}

/* A town's fair field (cartovox-city-upland.js fairField), kept off the country's woods
   and orchards (`land`, its countryside). */
function fairFieldOf(header,field,footprint,roads,land){
 const cell=20,taken=new Set();
 for(const t of land?.trees||[])for(let i=0;i+1<t.points.length;i+=3)taken.add(`${Math.floor(t.points[i]/cell)},${Math.floor(t.points[i+1]/cell)}`);
 return fairField(header,field,footprint,roads,(x,y)=>taken.has(`${Math.floor(x/cell)},${Math.floor(y/cell)}`));
}

/* A salt crust's cracks inside `box`: the edges of a jittered hexagonal net of plates
   about 9 m across, kept where both ends are on a flat. At most CRACKS_MAX segments. */
const CRACKS_MAX=40000;
function crustCracks(flats,box,seed){
 const out=[],S=9,H=S*Math.sqrt(3)/2,inFlat=p=>flats.some(ring=>pointIn(p[0],p[1],ring));
 const jitter=(i,j,k)=>{const h=Math.imul((i*73856093)^(j*19349663)^(seed+k*83492791),0x5bd1e995)>>>0;return ((h&0xffff)/65536-.5)*S*.45;};
 const node=(i,j)=>[i*S+(j&1)*S/2+jitter(i,j,1),j*H+jitter(i,j,2)];
 const i0=Math.floor(box[0]/S)-1,i1=Math.ceil(box[2]/S)+1,j0=Math.floor(box[1]/H)-1,j1=Math.ceil(box[3]/H)+1;
 for(let j=j0;j<=j1&&out.length<CRACKS_MAX*4;j++)for(let i=i0;i<=i1;i++){
  const a=node(i,j);
  if(!inFlat(a))continue;
  // Each node's links east and to the two nodes below it: a triangle net, its edges
  // broken where a plate ends so the plates read as cells, not a grid.
  const below=j&1?[[i,j+1],[i+1,j+1]]:[[i-1,j+1],[i,j+1]];
  for(const [p,q] of [[i+1,j],...below]){
   if((Math.imul(p*31+q,0x9e3779b1)^seed)>>>0&1&&(p+q)%3===0)continue;
   const b=node(p,q);
   if(inFlat(b))out.push(a[0],a[1],b[0],b[1]);
  }
 }
 return out;
}
/** Tree canopies with shadows and, close up, a lit side. points: [x, y, r, ...]. `light`
    (lightOf) sets the side the shadow falls and the crown is lit from; `mpp`, the scale
    drawn at, keeps a shadow to a few pixels close up, as the houses' are. */
export function treeOps(style,points,origin,lod,light=null,mpp=null){
 if(!points.length)return [];
 const src=pts=>origin?{points:pts,origin}:{points:pts};
 const ops=[];
 // A season's own colours for a share of the trees (style.treeTints: [[colour, share]]),
 // spring's blossom and autumn's gold and russet, chosen tree by tree from where each
 // stands, so a tree keeps its colour from tile to tile and in an export.
 const groups=treeGroups(style,points,origin);
 if(lod==='blocks'){
  groups.forEach(([tree,pts],k)=>ops.push({layer:LAYERS.trees,kind:'circles',fill:tree,minPx:.8,...(k?{}:{legend:'trees'}),source:src(pts)}));
  return ops;
 }
 const sun=lightOf(light),[castX,castY]=sun.cast;
 const fall=Number.isFinite(mpp)?Math.min(1.2,3*mpp):1.2,fade=Number.isFinite(mpp)?Math.max(.55,Math.min(1,.55+.45*mpp)):1;
 if(sun.shadows)ops.push({layer:LAYERS.shadows,kind:'circles',fill:style.shadow,offset:[fall*castX,fall*castY],...(fade<1?{alpha:fade}:{}),source:src(points)});
 groups.forEach(([tree,pts],k)=>{
  ops.push({layer:LAYERS.trees,kind:'circles',fill:tree,stroke:style.family==='engraved'||style.family==='wash'||style.family==='survey'?style.treeDark:null,width:.25,minPx:.4,...(k?{}:{legend:'trees'}),source:src(pts)});
  if(lod==='full'&&style.family!=='survey'){
   // A shaded limb, a mid-tone crown and a lit tuft. Offset only
   // smaller circles so the crown never extends beyond the canopy.
   const lit=new Float32Array(pts.length),shade=new Float32Array(pts.length);
   for(let i=0;i<pts.length;i+=3){
    shade[i]=pts[i]+pts[i+2]*.16*castX;
    shade[i+1]=pts[i+1]+pts[i+2]*.16*castY;
    shade[i+2]=pts[i+2]*.73;
   }
   ops.push({layer:LAYERS.trees,kind:'circles',fill:mix(tree,style.treeDark,.55),alpha:.68,source:src(shade)});
   for(let i=0;i<pts.length;i+=3){lit[i]=pts[i]-pts[i+2]*.28*castX;lit[i+1]=pts[i+1]-pts[i+2]*.28*castY;lit[i+2]=pts[i+2]*.5;}
   ops.push({layer:LAYERS.trees,kind:'circles',fill:mix(tree,style.relief.light,.38),alpha:.7,source:src(lit)});
  }
 });
 return ops;
}

/* Trees [x, y, r, ...] by the colour each is drawn in: the style's own tree colour first,
   then each of its season's tints (style.treeTints) for its share of them. */
function treeGroups(style,points,origin){
 const tints=style.treeTints||[];
 if(!tints.length)return [[style.tree,points]];
 const [ox,oy]=origin||[0,0],lists=tints.map(()=>[]),own=[];
 for(let i=0;i+2<points.length;i+=3){
  let u=(hash32(Math.round((points[i]+ox)*2),Math.round((points[i+1]+oy)*2),0x5ea5)&0xffff)/65536,k=0;
  for(;k<tints.length;k++){if(u<tints[k][1])break;u-=tints[k][1];}
  (k<tints.length?lists[k]:own).push(points[i],points[i+1],points[i+2]);
 }
 return [[style.tree,Float32Array.from(own)],...tints.map(([colour],k)=>[colour,Float32Array.from(lists[k])])].filter(([,pts])=>pts.length);
}


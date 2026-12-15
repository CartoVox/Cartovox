/* SPDX-License-Identifier: MIT
 * Open a Town & Terrain map (townsmith .json) as a CartoVox city.
 *
 * Their heights, sea, rivers, outline, landmarks, walls, gates, district
 * dots and keep-clear circles become a city input: a real terrain field
 * (metres, x east, y south) and the intent our planner already edits.
 * Their colours, culture look and animation are reported and not copied.
 */
import {TerrainField, fieldToDocument} from './cartovox-city-terrain.js';

const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

/** A full uint16 rise, in metres. Their grid is 0–65535; 80 m keeps a town's
    hills editable, not a flat sheet and not a mountain range. */
const FULL_SCALE_M=80;
const MILE_M=1609.344;
const SIZE_PEOPLE={hamlet:150,village:600,town:3000,city:15000,metropolis:120000,capital:200000};

/** Townsmith street patterns, as our block-planner layouts. */
const LAYOUTS={
 radial:'radial',grid:'grid',organic:'organic',linear:'linear',
 avenues:'grid',patchwork:'organic',terraced:'linear',roadside:'linear',
};
/** District-dot types, as our painted districts. */
const DISTRICT_TYPES={market:'market',craft:'craft',docks:'docks',temple:'temple',rich:'wealthy',none:'residential'};
/** Their landmark names, as LANDMARK_KINDS. A plaza is a square, not a landmark. */
const LANDMARKS={
 castle:'castle',temple:'temple',church:'temple',chapel:'temple',cathedral:'cathedral',
 market:'market_hall',mansion:'palace',palace:'palace',arena:'arena',stadium:'arena',
 park:'park',graveyard:'cemetery',cemetery:'cemetery',university:'university',
 lighthouse:'lighthouse',monument:'monument',guildhall:'guildhall',fort:'harbour_fort',
 harbour:'harbour_fort',harbor:'harbour_fort',aqueduct:'aqueduct',
};
const PLAZAS=new Set(['plaza','square']);
const LOOK=/paint|colou?r|sky|light|season|filter|roof|tree|farm|shadow|tex|deco|frame|ruin|blend|style|rock|hill|terrace|forest|anim|look|contour|scree|ghost|lock/i;

/** True when `doc` is a Town & Terrain save (app townsmith, kind terrain). */
export function looksLikeTownsmith(doc){
 return !!doc&&doc.app==='townsmith'&&doc.kind==='terrain'&&doc.version===1&&typeof doc.heights==='string'&&Number.isInteger(doc.n)&&doc.n>=2;
}

/**
 * A city input version 1, plus a report that names every top-level field and
 * every layout field as kept or dropped.
 * `name` is the town's name when the file has none (the file's own name).
 */
export function importTownsmith(doc,{name}={}){
 if(!looksLikeTownsmith(doc))throw Error(t('That file is not a Town & Terrain map.'));
 const kept=[],dropped=[],used=new Set();
 const keep=(path,as)=>{used.add(path);kept.push({path,as});};
 const drop=(path,reason)=>{used.add(path);dropped.push({path,reason});};
 const n=doc.n;
 const bytes=bytesFromBase64(doc.heights);
 if(bytes.length!==n*n*2)throw Error(t('That file is not a Town & Terrain map.'));
 const samples=new Uint16Array(n*n);
 const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
 for(let i=0;i<samples.length;i++)samples[i]=view.getUint16(i*2,true);
 const layout=isObject(doc.layout)?doc.layout:{};
 const center=isObject(layout.center)&&Number.isFinite(layout.center.x)&&Number.isFinite(layout.center.y)
  ?layout.center:{x:n/2,y:n/2};
 const widthMiles=Number(doc.widthMiles)>0?Number(doc.widthMiles):1;
 const cellM=widthMiles*MILE_M/n;
 const toM=p=>[round2((p[0]-center.x)*cellM),round2((p[1]-center.y)*cellM)];
 const seaLevel=(Number(doc.sea)>0&&Number(doc.sea)<=1?Number(doc.sea):0)*65535;
 const height=new Int16Array(n*n);
 let wetCount=0;
 const wet=new Uint8Array(n*n);
 for(let i=0;i<samples.length;i++){
  const metres=(samples[i]-seaLevel)/65535*FULL_SCALE_M;
  height[i]=Math.max(-32768,Math.min(32767,Math.round(metres*10)));
  if(samples[i]<seaLevel){wet[i]=1;wetCount++;}
 }
 const water=seaBodies(wet,n,toM).concat(riverBodies(doc.rivers,toM));
 const townEdge=ringOf(layout.outline,toM);
 const keepClear=keepClearCircles(layout,cellM,toM);
 const field=new TerrainField({
  cellM,cols:n,rows:n,origin:toM([0,0]),height,water,keepClear,townEdge,
  provenance:[{layer:'height',source:'townsmith',width_miles:widthMiles,sea:Number(doc.sea)||0}],
 });
 const recipe=recipeOf(layout,name);
 const intent=intentOf(layout,toM);
 keep('app','townsmith');
 keep('kind','terrain');
 keep('version','1');
 keep('n',`${n}×${n} ground`);
 keep('sea',wetCount?`sea below ${round2(seaLevel)}`:'no sea');
 keep('widthMiles',`${round2(cellM)} m cells`);
 keep('heights','editable ground');
 if(Array.isArray(doc.rivers))keep('rivers',doc.rivers.length?`${doc.rivers.length} rivers`:'no rivers');
 else drop('rivers','Rivers were not a list, so none were copied.');
 keep('layout','town plan');
 keep('layout.center','the town stands on this point');
 keep('layout.outline',townEdge?'town edge':'no town edge');
 keep('layout.size',recipe.settlement.population+' people');
 keep('layout.type',recipe.layout||'auto');
 keep('layout.density',String(layout.density??1));
 keep('layout.seed',String(recipe.seed));
 keep('layout.landmarks',intent.landmarks.length+intent.plazas.length?'landmarks and squares':'no landmarks');
 keep('layout.wallsAdd',intent.walls.length?`${intent.walls.length} wall circuits`:'no walls');
 keep('layout.wallGates',countGates(intent.walls)?`${countGates(intent.walls)} gates`:'no gates');
 const unknownDistricts=[...new Set((Array.isArray(layout.districts)?layout.districts:[]).map(dot=>dot?.t).filter(type=>type&&!DISTRICT_TYPES[type]))];
 keep('layout.districts',intent.districts.length?`${intent.districts.length} painted districts${unknownDistricts.length?`; ${unknownDistricts.join(', ')} is not a district type`:''}`:'no districts');
 keep('layout.noRoad',`${(layout.noRoad||[]).length} keep-clear`);
 keep('layout.noPave',`${(layout.noPave||[]).length} keep-clear`);
 keep('layout.roadsAdd',intent.arterials.length?`${intent.arterials.length} streets`:'no added streets');
 keep('layout.roadEdits',roadEditNote(layout.roadEdits));
 keep('layout.roadErase',Array.isArray(layout.roadErase)&&layout.roadErase.length?'keep-clear along erased streets':'no erased streets');
 keep('layout.walls',layout.walls?'walls drawn':'walls not asked for');
 keep('layout.wallEdits',Array.isArray(layout.wallEdits)&&layout.wallEdits.length?'edited walls':'no edited walls');
 for(const key of Object.keys(doc))if(!used.has(key))drop(key,reasonFor(key));
 const lay=isObject(doc.layout)?doc.layout:{};
 for(const key of Object.keys(lay))if(!used.has('layout.'+key))drop('layout.'+key,reasonFor(key));
 const input={
  version:1,recipe,name:recipe.settlement.name,terrain:fieldToDocument(field),intent,
  style:{palette:'plan'},
  author:{townsmith:{source:'townsmith',report:{kept,dropped}}},
 };
 return {input,report:{kept,dropped}};
}

function recipeOf(layout,name){
 const size=typeof layout.size==='string'?layout.size:'village';
 const base=SIZE_PEOPLE[size]||SIZE_PEOPLE.village;
 const density=Number(layout.density);
 const population=Math.max(1,Math.min(2000000,Math.round(base*(Number.isFinite(density)&&density>0?density:1))));
 let seed=Number(layout.seed);
 if(!Number.isInteger(seed)||seed<0||seed>2147483647)seed=1;
 const layoutName=LAYOUTS[typeof layout.type==='string'?layout.type:'']||'auto';
 const town=typeof name==='string'&&name.trim()?name.trim().slice(0,80):'Imported town';
 return {version:1,engine:'auto',seed,layout:layoutName,settlement:{name:town,population,temple:true,plaza:true}};
}

function intentOf(layout,toM){
 const pattern=LAYOUTS[typeof layout.type==='string'?layout.type:'']||'radial';
 const districtPattern=['grid','organic','radial','linear'].includes(pattern)?pattern:'organic';
 const landmarks=[];
 const plazas=[];
 (Array.isArray(layout.landmarks)?layout.landmarks:[]).forEach(mark=>{
  const point=landmarkPoint(mark,toM);
  if(!point)return;
  const kind=String(mark?.type||'').toLowerCase();
  if(PLAZAS.has(kind))plazas.push({id:id('s',plazas.length+1),point,size:70});
  else if(LANDMARKS[kind])landmarks.push({id:id('k',landmarks.length+1),point,kind:LANDMARKS[kind]});
  else if(kind)landmarks.push({id:id('k',landmarks.length+1),point,kind:'monument'});
 });
 const erasers=strokes(layout.wallErase);
 const walls=[];
 (Array.isArray(layout.wallsAdd)?layout.wallsAdd:[]).forEach(wall=>{
  const pts=asPoints(wall?.pts||wall?.points);
  if(!pts)return;
  for(const run of clipRuns(pts,erasers)){
   if(run.length<3)continue;
   walls.push({id:id('w',walls.length+1),circuit:run.map(toM),open:wall?.closed!==true,gates:[]});
  }
 });
 (Array.isArray(layout.wallEdits)?layout.wallEdits:[]).forEach(wall=>{
  const pts=asPoints(wall?.pts||wall?.points);
  if(!pts||pts.length<3)return;
  walls.push({id:id('w',walls.length+1),circuit:pts.map(toM),open:true,gates:[]});
 });
 for(const gate of Array.isArray(layout.wallGates)?layout.wallGates:[]){
  if(!Number.isFinite(gate?.x)||!Number.isFinite(gate?.y))continue;
  const point=toM([gate.x,gate.y]);
  let best=null,bestD=Infinity;
  for(const wall of walls){
   const d=distToChain(point,wall.circuit);
   if(d<bestD){bestD=d;best=wall;}
  }
  if(best)best.gates.push(point);
 }
 for(const wall of walls)if(!wall.gates.length)delete wall.gates;
 const arterials=[];
 const addRoad=(pts,kind)=>{
  const line=asPoints(pts);
  if(!line||line.length<2)return;
  arterials.push({id:id('a',arterials.length+1),points:line.map(toM),class:kind==='lane'?'lane':'avenue'});
 };
 (Array.isArray(layout.roadsAdd)?layout.roadsAdd:[]).forEach(road=>addRoad(road?.pts||road?.points||road,road?.kind));
 (Array.isArray(layout.roadEdits)?layout.roadEdits:[]).forEach(road=>addRoad(road?.pts,road?.kind));
 const districts=paintDistricts(layout.districts,toM,districtPattern);
 return {eras:[],arterials,districts,walls,plazas,landmarks,terrainEdits:[]};
}

function paintDistricts(dots,toM,pattern){
 if(!Array.isArray(dots)||!dots.length)return [];
 const order=['market','craft','docks','temple','rich','none'];
 const present=order.filter(type=>dots.some(dot=>dot?.t===type));
 // Raster is built per type inside the tracer's own mask, at the dot's cell size.
 // Dots are in the same cell coordinates as the height grid. The mask is the
 // file's own n, recovered from the furthest dot rather than a closed-over n:
 // a dot past the grid is still painted, on a mask large enough to hold it.
 let reach=2;
 for(const dot of dots){
  if(!Number.isFinite(dot?.x)||!Number.isFinite(dot?.y))continue;
  reach=Math.max(reach,Math.ceil(dot.x+(dot.r||0))+2,Math.ceil(dot.y+(dot.r||0))+2);
 }
 const claimed=new Uint8Array(reach*reach);
 const out=[];
 const types=[...present.filter(type=>type!=='none'),...present.filter(type=>type==='none')];
 for(const type of types){
  const mask=new Uint8Array(reach*reach);
  for(const dot of dots){
   if(dot?.t!==type||!Number.isFinite(dot.x)||!Number.isFinite(dot.y))continue;
   stampCircle(mask,reach,dot.x,dot.y,Number(dot.r)>0?dot.r:8,type==='none'?claimed:null);
  }
  if(type!=='none')for(let i=0;i<mask.length;i++)if(mask[i])claimed[i]=1;
  for(const loop of loopsOf(mask,reach)){
   const ring=simplify(loop,1.4).map(p=>toM([(p[0]),(p[1])])).filter((p,i,list)=>!i||p[0]!==list[i-1][0]||p[1]!==list[i-1][1]);
   if(ring.length>=3)out.push({id:id(DISTRICT_TYPES[type].slice(0,2),out.length+1),polygon:ring,type:DISTRICT_TYPES[type],pattern});
  }
 }
 return out;
}

function keepClearCircles(layout,cellM,toM){
 const circles=[];
 const add=(list)=>{
  if(!Array.isArray(list))return;
  for(const dot of list){
   if(!Number.isFinite(dot?.x)||!Number.isFinite(dot?.y)||!(Number(dot.r)>0)||dot.v===0)continue;
   circles.push({point:toM([dot.x,dot.y]),radius_m:round2(dot.r*cellM)});
  }
 };
 add(layout.noRoad);
 add(layout.noPave);
 for(const stroke of strokes(layout.roadErase)){
  for(const p of stroke.pts)circles.push({point:toM(p),radius_m:round2(stroke.r*cellM)});
 }
 return circles;
}

function seaBodies(wet,n,toM){
 const loops=loopsOf(wet,n).map(loop=>({loop,border:loop.some(p=>p[0]<=0||p[1]<=0||p[0]>=n||p[1]>=n),inside:insideOf(loop)}));
 const holes=loops.filter(row=>!row.border&&!wetAt(wet,n,row.inside));
 const lakes=loops.filter(row=>!row.border&&wetAt(wet,n,row.inside));
 const outers=loops.filter(row=>row.border);
 const bodies=[];
 const usedHoles=new Set();
 outers.forEach((outer,index)=>{
  let ring=outer.loop;
  holes.forEach((hole,h)=>{
   if(usedHoles.has(h))return;
   const joined=stitch(ring,hole.loop,wet,n);
   if(joined){ring=joined;usedHoles.add(h);}
  });
  const polygon=simplify(ring,1.6).map(p=>toM(p));
  if(polygon.length>=3)bodies.push({id:outers.length>1?`sea-${index+1}`:'sea',kind:'sea',source:'townsmith',polygon});
 });
 lakes.forEach((lake,index)=>{
  const polygon=simplify(lake.loop,1.4).map(p=>toM(p));
  if(polygon.length>=3)bodies.push({id:`lake-${index+1}`,kind:'lake',source:'townsmith',polygon});
 });
 return bodies;
}

function riverBodies(rivers,toM){
 if(!Array.isArray(rivers))return [];
 const bodies=[];
 rivers.forEach((item,index)=>{
  const pts=Array.isArray(item)?item:(item?.pts||item?.points||item?.centreline);
  if(!Array.isArray(pts)||pts.length<2||!pts.every(p=>Array.isArray(p)&&p.length>=2&&Number.isFinite(p[0])&&Number.isFinite(p[1])))return;
  const width=Number(item?.width||item?.width_m||item?.w);
  bodies.push({id:`river-${index+1}`,kind:'river',source:'townsmith',centreline:pts.map(p=>toM(p)),width_m:Number.isFinite(width)&&width>0?width:12});
 });
 return bodies;
}

function loopsOf(mask,n){
 const next=new Map();
 const add=(ax,ay,bx,by)=>{
  const key=ax+','+ay;
  const list=next.get(key);
  if(list)list.push(bx,by);
  else next.set(key,[bx,by]);
 };
 const dry=(c,r)=>c<0||r<0||c>=n||r>=n||!mask[r*n+c];
 for(let r=0;r<n;r++)for(let c=0;c<n;c++){
  if(!mask[r*n+c])continue;
  if(dry(c,r-1))add(c,r,c+1,r);
  if(dry(c+1,r))add(c+1,r,c+1,r+1);
  if(dry(c,r+1))add(c+1,r+1,c,r+1);
  if(dry(c-1,r))add(c,r+1,c,r);
 }
 const used=new Set();
 const loops=[];
 for(const [key,list] of next){
  for(let e=0;e<list.length;e+=2){
   const start=key+'|'+list[e]+','+list[e+1];
   if(used.has(start))continue;
   const loop=[];
   let x=+key.slice(0,key.indexOf(',')),y=+key.slice(key.indexOf(',')+1);
   for(let guard=0;guard<mask.length*8;guard++){
    loop.push([x,y]);
    const outs=next.get(x+','+y);
    if(!outs)break;
    let step=null;
    for(let i=0;i<outs.length;i+=2){
     const id=x+','+y+'|'+outs[i]+','+outs[i+1];
     if(used.has(id))continue;
     used.add(id);step=[outs[i],outs[i+1]];break;
    }
    if(!step)break;
    x=step[0];y=step[1];
    if(x===loop[0][0]&&y===loop[0][1])break;
   }
   if(loop.length>=4)loops.push(loop);
  }
 }
 return loops;
}

/** Join a hole into an outer ring along a cut that stays in the water. */
function stitch(outer,hole,wet,n){
 let best=null,bestD=Infinity;
 const stepH=Math.max(1,Math.floor(hole.length/48));
 const stepO=Math.max(1,Math.floor(outer.length/48));
 for(let i=0;i<hole.length;i+=stepH)for(let j=0;j<outer.length;j+=stepO){
  const dx=hole[i][0]-outer[j][0],dy=hole[i][1]-outer[j][1],d=dx*dx+dy*dy;
  if(d>=bestD||!segmentWet(hole[i],outer[j],wet,n))continue;
  bestD=d;best=[i,j];
 }
 if(!best)return null;
 const [i,j]=best;
 const ring=[];
 for(let k=0;k<=outer.length;k++)ring.push(outer[(j+k)%outer.length]);
 for(let k=0;k<=hole.length;k++)ring.push(hole[(i+k)%hole.length]);
 ring.push(outer[j]);
 return ring;
}

function segmentWet(a,b,wet,n){
 const steps=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1]))*2);
 for(let s=1;s<steps;s++){
  const t=s/steps,x=a[0]+(b[0]-a[0])*t,y=a[1]+(b[1]-a[1])*t;
  const c=Math.floor(x),r=Math.floor(y);
  if(c<0||r<0||c>=n||r>=n)continue;
  if(!wet[r*n+c])return false;
 }
 return true;
}

function wetAt(wet,n,p){
 const c=Math.floor(p[0]),r=Math.floor(p[1]);
 return c>=0&&r>=0&&c<n&&r<n&&!!wet[r*n+c];
}
function insideOf(loop){
 let x=0,y=0;
 for(const p of loop){x+=p[0];y+=p[1];}
 return [x/loop.length,y/loop.length];
}

function stampCircle(mask,n,x,y,radius,block){
 const r2=radius*radius;
 const x0=Math.max(0,Math.floor(x-radius)),x1=Math.min(n-1,Math.ceil(x+radius));
 const y0=Math.max(0,Math.floor(y-radius)),y1=Math.min(n-1,Math.ceil(y+radius));
 for(let r=y0;r<=y1;r++)for(let c=x0;c<=x1;c++){
  const i=r*n+c;
  if(block&&block[i])continue;
  const dx=c+.5-x,dy=r+.5-y;
  if(dx*dx+dy*dy<=r2)mask[i]=1;
 }
}

function simplify(points,tol){
 if(points.length<5)return points;
 const keep=new Uint8Array(points.length);
 keep[0]=keep[points.length-1]=1;
 const stack=[[0,points.length-1]];
 while(stack.length){
  const [a,b]=stack.pop();
  let far=0,at=-1;
  for(let i=a+1;i<b;i++){
   const d=distToSeg(points[i],points[a],points[b]);
   if(d>far){far=d;at=i;}
  }
  if(at>=0&&far>tol){keep[at]=1;stack.push([a,at],[at,b]);}
 }
 const out=[];
 for(let i=0;i<points.length;i++)if(keep[i])out.push(points[i]);
 return out;
}

function ringOf(points,toM){
 const ring=asPoints(points);
 return ring&&ring.length>=3?ring.map(toM):null;
}
function asPoints(points){
 if(!Array.isArray(points)||points.length<2)return null;
 if(!points.every(p=>Array.isArray(p)&&p.length>=2&&Number.isFinite(p[0])&&Number.isFinite(p[1])))return null;
 return points.map(p=>[p[0],p[1]]);
}
function strokes(list){
 if(!Array.isArray(list))return [];
 return list.filter(row=>Array.isArray(row?.pts)&&row.pts.length&&Number(row.r)>0).map(row=>({pts:row.pts,r:Number(row.r)}));
}
function clipRuns(pts,erasers){
 if(!erasers.length)return [pts];
 const dead=p=>erasers.some(row=>distToChain(p,row.pts)<=row.r);
 const runs=[];
 let run=[];
 for(const p of pts){
  if(dead(p)){if(run.length>=3)runs.push(run);run=[];}
  else run.push(p);
 }
 if(run.length>=3)runs.push(run);
 return runs;
}
function distToChain(p,line){
 let best=Infinity;
 for(let i=1;i<line.length;i++)best=Math.min(best,distToSeg(p,line[i-1],line[i]));
 return best;
}
function distToSeg(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));
 return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}
function landmarkPoint(mark,toM){
 if(Array.isArray(mark?.poly)&&mark.poly.length>=1&&mark.poly.every(p=>Array.isArray(p)&&p.length>=2)){
  let x=0,y=0;
  for(const p of mark.poly){x+=p[0];y+=p[1];}
  return toM([x/mark.poly.length,y/mark.poly.length]);
 }
 if(Number.isFinite(mark?.x)&&Number.isFinite(mark?.y))return toM([mark.x,mark.y]);
 return null;
}
function roadEditNote(edits){
 if(!Array.isArray(edits)||!edits.length)return 'no edited streets';
 const drawn=edits.filter(row=>Array.isArray(row?.pts)&&row.pts.length>=2).length;
 return drawn?`${drawn} edited streets`:'cleared streets; the plan draws its own';
}
function countGates(walls){return walls.reduce((sum,wall)=>sum+(wall.gates?.length||0),0);}
function reasonFor(key){
 if(LOOK.test(key))return 'Their look is not copied; the town is drawn with CartoVox art.';
 return 'Their generator setting is not part of this town; it is planned with the CartoVox engine.';
}
function id(prefix,n){return `${prefix}${n}`;}
function bytesFromBase64(text){
 const bin=atob(text),out=new Uint8Array(bin.length);
 for(let i=0;i<bin.length;i++)out[i]=bin.charCodeAt(i);
 return out;
}
const round2=v=>Math.round(v*100)/100;
const isObject=v=>!!v&&typeof v==='object'&&!Array.isArray(v);

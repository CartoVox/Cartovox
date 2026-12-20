/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the Measure tool (1.3.1). Click from place to place to read the
 * distance in the city's units (metres and kilometres, or feet and miles, as the app's
 * units setting says: web/units.js). A point clicked near a street, a wall or a shore
 * holds to it, and two points held to the same line are measured along it: the way
 * round a wall or down a winding street, not the crow's flight. Escape clears the
 * line; × in the readout puts the tool away. Nothing is kept in the city.
 */
import {nearestOnLine} from './city-editor.js';
import {snapTargets,ui} from './city-tools-overlay.js';

/* A line's identity across redraws: chunk streets are new arrays at every read. */
const lineKey=(kind,points,closed)=>`${kind}|${closed?1:0}|${points.length}|${points[0]}|${points.at(-1)}`;

/** Cumulative lengths of a polyline (closed: back to its start too). */
export function lineStations(points,closed=false){
 const out=[0];
 const n=closed?points.length:points.length-1;
 for(let i=0;i<n;i++){const a=points[i],b=points[(i+1)%points.length];out.push(out[i]+Math.hypot(b[0]-a[0],b[1]-a[1]));}
 return out;
}

/** Where on a line a point lies, as the distance along it from its start. */
export function stationOf(points,closed,near){
 const stations=lineStations(points,closed),a=points[near.segment],b=points[(near.segment+1)%points.length];
 return stations[near.segment]+near.t*Math.hypot(b[0]-a[0],b[1]-a[1]);
}

/**
 * The path between two measured points and its length. Two points held to the same line
 * go along it (a closed line, a wall or a shore, the shorter way round); otherwise
 * straight. Each point: {point, line?: {key, points, closed, station}}.
 */
export function legBetween(a,b){
 const straight={path:[a.point,b.point],length:Math.hypot(b.point[0]-a.point[0],b.point[1]-a.point[1])};
 if(!a.line||!b.line||a.line.key!==b.line.key)return straight;
 const {points,closed}=b.line,stations=lineStations(points,closed),from=a.line.station,to=b.line.station;
 let visit,length;
 if(closed){
  const total=stations.at(-1),ahead=((to-from)%total+total)%total,behind=total-ahead,forward=ahead<=behind;
  length=forward?ahead:behind;
  visit=points.map((p,i)=>({p,o:forward?((stations[i]-from)%total+total)%total:((from-stations[i])%total+total)%total}))
   .filter(v=>v.o>0&&v.o<length).sort((p,q)=>p.o-q.o);
 }else{
  length=Math.abs(to-from);
  visit=points.map((p,i)=>({p,o:to>=from?stations[i]-from:from-stations[i]})).filter(v=>v.o>0&&v.o<length).sort((p,q)=>p.o-q.o);
 }
 if(!(length>=straight.length-1e-6))return straight;
 return {path:[a.point,...visit.map(v=>v.p),b.point],length};
}

/* A figure in the page's language, with at most `digits` decimals. */
function figure(value,digits){
 return Number(value).toLocaleString(globalThis.document?.documentElement?.lang||'en',{maximumFractionDigits:digits,minimumFractionDigits:digits});
}
/** A length as the city's units write it: metres, or feet (web/units.js). */
export function lengthText(metres,units=globalThis.AtlasUnits){
 if(!units)return `${figure(metres,0)} m`;
 return `${figure(units.convert('length-m',metres),0)} ${units.unit('length-m')}`;
}
/** A distance as the city's units write it: metres or feet nearby, km or miles further. */
export function distanceText(metres,units=globalThis.AtlasUnits){
 const imperial=units?.current?.()==='imperial';
 if(imperial?metres<402.336:metres<1000)return lengthText(metres,units);
 if(!units)return `${figure(metres/1000,2)} km`;
 return `${figure(units.convert('distance-km',metres/1000),2)} ${units.unit('distance-km')}`;
}

export function createMeasureTool(ctx){
 const {t}=ctx;
 let points=[],hover=null,done=false;
 const panel=document.getElementById('city-measure');
 const readout=document.getElementById('city-measure-total');
 const leg=document.getElementById('city-measure-leg');
 function hold(p){
  const reach=8*ctx.view.mpp;
  let best=null;
  if(ctx.editor.doc)for(const target of snapTargets(ctx.overlay,p,reach,null)){
   if(!target.points?.length||target.points.length<2)continue;
   const closed=!!target.closed,near=nearestOnLine(p,target.points,closed);
   if(near.distance>reach||best&&near.distance>=best.distance)continue;
   best={distance:near.distance,point:near.point,line:{key:lineKey(target.kind,target.points,closed),points:target.points,closed,station:stationOf(target.points,closed,near),kind:target.kind}};
  }
  return best?{point:best.point,line:best.line}:{point:p};
 }
 function legs(){
  const list=hover&&!done?[...points,hover]:points,out=[];
  for(let i=1;i<list.length;i++)out.push(legBetween(list[i-1],list[i]));
  return out;
 }
 function show(){
  const all=legs(),total=all.reduce((n,l)=>n+l.length,0);
  if(panel)panel.hidden=false;
  if(readout)readout.textContent=points.length?distanceText(total):t('Click a place to start');
  if(leg){
   const last=all.at(-1),held=(hover&&!done?hover:points.at(-1))?.line?.kind;
   leg.textContent=!last?'':held==='street'?t('Along the street: {distance}',{distance:distanceText(last.length)})
    :held==='wall'?t('Round the wall: {distance}',{distance:distanceText(last.length)})
    :held==='shore'?t('Along the shore: {distance}',{distance:distanceText(last.length)})
    :t('Last leg: {distance}',{distance:distanceText(last.length)});
  }
 }
 function clear(){points=[];hover=null;done=false;show();}
 return {
  id:'measure',
  measure:true,
  draft(){
   show();
   if(!points.length)return hover?{points:[],hover:null,mark:hover.point}:null;
   const path=legs().flatMap((l,i)=>i?l.path.slice(1):l.path);
   return {points:points.map(p=>p.point),line:path,hover:null,closed:false,mark:hover&&!done?hover.point:null,measure:true};
  },
  hover(p){if(!done)hover=hold(p);},
  tap(p){
   if(done){points=[];done=false;}
   points.push(hold(p));
  },
  finish(){if(points.length>1){done=true;hover=null;}},
  back(){points.pop();if(!points.length)done=false;},
  cancel(){const had=points.length>0;clear();return had;},
  activate(){clear();},
  deactivate(){points=[];hover=null;done=false;if(panel)panel.hidden=true;},
  options(){
   const box=document.createDocumentFragment();
   box.append(ui.note(t('Click from place to place to measure. Points near a street, a wall or a shore hold to it and measure along it. Enter ends the line; Escape clears it.')));
   return box;
  },
 };
}

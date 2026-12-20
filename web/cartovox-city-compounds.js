/* SPDX-License-Identifier: MIT
 * CartoVox city compounds (1.3.1): the layouts a great house or a temple an author
 * places can take. A mansion may be a hall and its wing, ranges round a courtyard, a
 * house with forecourt wings, a house over a terraced garden, a hall among pavilions,
 * or a long hall with its kitchen block; a temple a cross plan, a round temple with
 * its porch, a church with its cloister, a basilica with a bell tower, a cella in a
 * colonnaded court, or an octagonal shrine among four small ones.
 *
 * Every layout is CartoVox's own procedure: a few rectangles, rounds and polygons in
 * the place's own frame (u along its front, v back to front), turned by its angle and
 * set at its point. The parts never touch (a stamped part pulls down what it covers,
 * cartovox-city-plots.js), so each is one building of the city. A place with no
 * layout keeps the single footprint it always had (cartovox-city-commands.js).
 */
import {stampFootprint} from './cartovox-city-plots.js';
import * as Det from './cartovox-settlement-math.js';

/** The layouts offered, by landmark kind; the first is a place's own when it has none. */
export const COMPOUND_LAYOUTS={
 mansion:[
  {id:'ell',label:'Hall and wing'},
  {id:'courtyard',label:'Courtyard house'},
  {id:'forecourt',label:'Forecourt wings'},
  {id:'terraced',label:'Terraced garden'},
  {id:'pavilions',label:'Hall and pavilions'},
  {id:'longhall',label:'Long hall and kitchen'},
 ],
 temple:[
  {id:'cross',label:'Cross plan'},
  {id:'round',label:'Round temple'},
  {id:'cloister',label:'Church and cloister'},
  {id:'basilica',label:'Basilica and tower'},
  {id:'colonnade',label:'Colonnaded court'},
  {id:'shrines',label:'Shrine among shrines'},
 ],
};
/** Landmark kinds that take a layout, and the list each reads. */
export const LAYOUT_KIND={mansion:'mansion',temple:'temple',church:'temple',cathedral:'temple'};

/** The layouts a landmark of `kind` may take, or an empty list. */
export function layoutsFor(kind){return COMPOUND_LAYOUTS[LAYOUT_KIND[kind]]||[];}

/** Whether `layout` is one a landmark of `kind` may take. */
export function validLayout(kind,layout){return layoutsFor(kind).some(l=>l.id===layout);}

const GAP=.8;
const rect=(u0,v0,u1,v1)=>[[u0,v0],[u1,v0],[u1,v1],[u0,v1]];
const round=(cu,cv,r,n=20)=>Array.from({length:n},(_,i)=>[cu+r*Det.cos(i*2*Math.PI/n),cv+r*Det.sin(i*2*Math.PI/n)]);
const poly=(cu,cv,r,n,turn=.5)=>Array.from({length:n},(_,i)=>[cu+r*Det.cos((i+turn)*2*Math.PI/n),cv+r*Det.sin((i+turn)*2*Math.PI/n)]);

/* The parts of one layout in its own frame, s metres from its middle to its edge. */
function localParts(layout,s){
 const g=GAP,d=Math.max(5,s*.3);
 switch(layout){
  case 'courtyard':return [
   {ring:rect(-s,-s,s,-s+d),kind:'hall',storeys:3},
   {ring:rect(-s,s-d,s,s),kind:'house',storeys:2},
   {ring:rect(-s,-s+d+g,-s+d,s-d-g),kind:'house',storeys:2},
   {ring:rect(s-d,-s+d+g,s,s-d-g),kind:'house',storeys:2},
  ];
  case 'forecourt':return [
   {ring:rect(-s,-s,s,-s+d*1.2),kind:'hall',storeys:3},
   {ring:rect(-s,-s+d*1.2+g,-s+d*.8,s),kind:'house',storeys:2},
   {ring:rect(s-d*.8,-s+d*1.2+g,s,s),kind:'house',storeys:2},
  ];
  case 'terraced':{
   // The house at the head of its garden; two summer houses and a round temple of love
   // stand on the terraces below it, the garden itself left open.
   const p=s*.16;
   return [
    {ring:rect(-s*.7,-s,s*.7,-s*.45),kind:'hall',storeys:3},
    {ring:rect(-s,s*.05,-s+2*p,s*.05+2*p),kind:'house',storeys:1},
    {ring:rect(s-2*p,s*.05,s,s*.05+2*p),kind:'house',storeys:1},
    {ring:round(0,s*.7,p*1.2,12),kind:'house',storeys:1},
   ];
  }
  case 'pavilions':{
   const p=s*.28;
   return [
    {ring:rect(-s*.45,-s*.3,s*.45,s*.3),kind:'hall',storeys:3},
    {ring:rect(-s,-s,-s+p,-s+p),kind:'house',storeys:2},
    {ring:rect(s-p,-s,s,-s+p),kind:'house',storeys:2},
    {ring:rect(-s,s-p,-s+p,s),kind:'house',storeys:2},
    {ring:rect(s-p,s-p,s,s),kind:'house',storeys:2},
   ];
  }
  case 'longhall':return [
   {ring:rect(-s,-s*.5,s*.35,s*.05),kind:'hall',storeys:2},
   {ring:rect(s*.35+g*2,-s*.4,s,-s*.05),kind:'house',storeys:1},
   {ring:rect(-s,s*.4,s*.1,s*.75),kind:'warehouse',storeys:1},
  ];
  case 'round':return [
   {ring:round(0,-s*.1,s*.72,24),kind:'church',storeys:2},
   {ring:rect(-s*.3,s*.62+g,s*.3,s),kind:'hall',storeys:1},
  ];
  case 'cloister':return [
   {ring:rect(-s,-s,s,-s+d*1.1),kind:'church',storeys:2},
   {ring:rect(-s,-s+d*1.1+g,-s+d*.6,s),kind:'house',storeys:2},
   {ring:rect(s-d*.6,-s+d*1.1+g,s,s),kind:'house',storeys:2},
   {ring:rect(-s+d*.6+g,s-d*.6,s-d*.6-g,s),kind:'house',storeys:2},
  ];
  case 'basilica':{
   // A long nave with a round apse at its east end, its bell tower standing apart.
   const w=s*.42,apse=Array.from({length:9},(_,i)=>[s*.55+w*Det.sin(i*Math.PI/8),-w*Det.cos(i*Math.PI/8)]);
   return [
    {ring:[[-s,-w],...apse,[-s,w]],kind:'church',storeys:2},
    {ring:rect(-s*.75,w+g*3,-s*.75+s*.3,w+g*3+s*.3),kind:'hall',storeys:4},
   ];
  }
  case 'colonnade':{
   const c=s*.13;
   return [
    {ring:rect(-s*.35,-s*.5,s*.35,s*.5),kind:'church',storeys:2},
    {ring:rect(-s,-s,s,-s+c),kind:'hall',storeys:1},
    {ring:rect(-s,s-c,s,s),kind:'hall',storeys:1},
    {ring:rect(-s,-s+c+g,-s+c,s-c-g),kind:'hall',storeys:1},
    {ring:rect(s-c,-s+c+g,s,s-c-g),kind:'hall',storeys:1},
   ];
  }
  case 'shrines':{
   const p=s*.2;
   return [
    {ring:poly(0,0,s*.55,8),kind:'church',storeys:2},
    ...[[-1,-1],[1,-1],[1,1],[-1,1]].map(([a,b])=>({ring:poly(a*(s-p),b*(s-p),p,6),kind:'hall',storeys:1})),
   ];
  }
  default:return null;
 }
}

/**
 * The buildings a landmark stands as: [{ring, kind, storeys?}] in frame metres. A
 * landmark with no layout (or one its kind does not take) is its old single footprint.
 * size: metres across; angle: radians.
 */
export function compoundParts(mark,size){
 const kind=mark.kind,layout=validLayout(kind,mark.layout)?mark.layout:null;
 const church=['church','cathedral','temple','chapel','abbey','monastery','mosque','shrine'].includes(kind);
 const single=layout===null||layout==='ell'&&!church||layout==='cross'&&church;
 const angle=mark.angle||0;
 if(single){
  const shape=church?'cross':kind==='mansion'?'ell':'rectangle';
  return [{ring:stampFootprint(shape,mark.point,size,angle),kind:church?'church':kind==='market'?'inn':'hall',shape}];
 }
 // A compound is a little larger than the one building it replaces.
 const s=Math.max(8,Math.min(120,size*.7)),ca=Det.cos(angle),sa=Det.sin(angle),[x,y]=mark.point;
 const place=([u,v])=>[Math.round((x+u*ca-v*sa)*100)/100,Math.round((y+u*sa+v*ca)*100)/100];
 return localParts(layout,s).map(part=>({...part,ring:part.ring.map(place)}));
}

/**
 * A landmark's parts fitted to the ground it is placed on, so none stands on a street.
 * `clear(ring)` says whether a footprint (frame metres) keeps off every street round it;
 * `near`, when known, is the street nearest the place: {angle (radians, its line), away
 * (a unit vector from it to the place)}. Tried at the author's size, angle and point
 * first, then turned to the street's line and square to it, nudged a little off the
 * street, and smaller (down to 0.42 of the size); the first try whose every part keeps
 * clear is taken. When none does, the parts that keep clear at the author's size and
 * angle are kept; when no part does, the main one at the smallest size that keeps clear,
 * or, standing on the street whatever its size, the main one at its smallest.
 * Returns {parts, scale, angle, shift: [dx, dy], dropped (parts left out)}.
 */
export function fitCompound(mark,size,clear,near=null){
 const own=mark.angle||0,turns=[own];
 if(near&&Number.isFinite(near.angle))for(const a of [near.angle,near.angle+Math.PI/2]){
  const apart=(x,y)=>Math.abs(Det.atan2(Det.sin(x-y),Det.cos(x-y)));
  // A turn half round is the same footprint the other way about.
  if(turns.every(t=>apart(a,t)>Math.PI/180)&&apart(a,own)<Math.PI-1e-6)turns.push(a);
 }
 const shifts=[[0,0]];
 if(near?.away)for(const k of [.15,.3,.5])shifts.push([near.away[0]*size*k,near.away[1]*size*k]);
 const at=(scale,angle,[dx,dy])=>compoundParts({...mark,angle,point:[mark.point[0]+dx,mark.point[1]+dy]},size*scale);
 const SCALES=[1,.85,.7,.55,.42,.32];
 for(const scale of SCALES)for(const shift of shifts)for(const angle of turns){
  const parts=at(scale,angle,shift);
  if(parts.every(p=>clear(p.ring)))return {parts,scale,angle,shift,dropped:0};
 }
 const full=at(1,own,[0,0]),kept=full.filter(p=>clear(p.ring));
 if(kept.length&&clear(full[0].ring))return {parts:kept,scale:1,angle:own,shift:[0,0],dropped:full.length-kept.length};
 for(const scale of SCALES)for(const shift of shifts){
  const main=at(scale,own,shift)[0];
  if(clear(main.ring)){
   const rest=at(scale,own,shift).slice(1).filter(p=>clear(p.ring));
   return {parts:[main,...rest],scale,angle:own,shift,dropped:full.length-1-rest.length};
  }
 }
 return {parts:[at(SCALES.at(-1),own,[0,0])[0]],scale:SCALES.at(-1),angle:own,shift:[0,0],dropped:full.length-1};
}

/** A layout's parts as an icon draws them: rings in a 24-unit box, the front at the foot. */
export function layoutIcon(kind,layout){
 const parts=compoundParts({kind,layout,point:[0,0],angle:0},28);
 let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
 for(const {ring} of parts)for(const [u,v] of ring){a=Math.min(a,u);b=Math.min(b,v);c=Math.max(c,u);d=Math.max(d,v);}
 const k=18/Math.max(c-a,d-b,1),ou=12-(a+c)/2*k,ov=12-(b+d)/2*k;
 return parts.map(({ring})=>ring.map(([u,v])=>[Math.round((ou+u*k)*10)/10,Math.round((ov+v*k)*10)/10]));
}

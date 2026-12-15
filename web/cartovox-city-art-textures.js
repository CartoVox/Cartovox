/* SPDX-License-Identifier: MIT
 * CartoVox city textures (Delta V15): small repeating pattern tiles, drawn
 * procedurally from a seed, as web/terrain-materials.js draws the world's. No image is
 * downloaded or copied; every mark is made here.
 *
 * A texture is {key, size, screen?, marks}. `size` is one repeat in metres on the
 * ground (or in pixels when `screen` is set, for paper grain). Each mark is a little
 * paint operation in the tile's own space: {kind: 'lines'|'polygons'|'circles', fill?,
 * stroke?, width?, alpha?, rings?|points?}. Marks may cross the tile's edge; every sink
 * draws a texture's marks shifted by a whole tile in each direction, so it repeats
 * without a seam. A texture's x axis runs along a roof's ridge or a field's furrows,
 * and an operation turns it with `textureAngle`.
 */
import {styleFor,seeded,hashString,rgba,darker,lighter} from './cartovox-city-art-styles.js';

import './materials/register.js';

const materials=globalThis.CartoVoxMaterials;
materials.registerCityVectors(build);
const cache=new Map();

/** The texture `id` in style `styleId`, built once. */
export function texture(styleId,id){
 const key=`${styleId}/${id}`;
 let found=cache.get(key);
 if(!found){
  found=materials.vector(id,{look:styleFor(styleId),detail:'print',key});
  if(cache.size>=512)cache.delete(cache.keys().next().value);
  cache.set(key,found);
 }
 return found;
}
export function textureByKey(key){
 const cut=key.lastIndexOf('/');
 return texture(key.slice(0,cut),key.slice(cut+1));
}

const circle=(x,y,r)=>[x,y,r];

function build(style,id,key,seed){
 const rnd=seeded(hashString(key)^seed),ink=style.ink;
 const marks=[];
 const roofLine=()=>materials.colours('roof.'+id,style).line;
 const lines=(rings,stroke,width,alpha)=>marks.push({kind:'lines',stroke,width,alpha,rings});
 const dots=(points,fill,alpha)=>marks.push({kind:'circles',fill,alpha,points});
 let size=4,screen=false;
 switch(id){
  case 'cobbles':{
   size=4;const pts=[];
   for(let r=0;r<8;r++)for(let c=0;c<8;c++)pts.push(circle((c+(r%2)*.5+.5+(rnd()-.5)*.12)*.5,(r+.5)*.5,.17+rnd()*.05));
   marks.push({kind:'circles',stroke:darker(style.road,.45),width:.045,alpha:.42,points:pts});
   break;
  }
  case 'flags':{
   size=6;const rings=[];
   for(let r=0;r<6;r++){
    rings.push([[0,r],[size,r]]);
    let x=rnd()*1.2;
    while(x<size){rings.push([[x,r],[x,r+1]]);x+=.8+rnd()*.9;}
   }
   lines(rings,darker(style.road,.4),.045,.4);
   break;
  }
  case 'dirt':{
   size=8;const pts=[];
   for(let i=0;i<70;i++)pts.push(circle(rnd()*size,rnd()*size,.05+rnd()*.1));
   dots(pts,darker(style.road,.5),.22);
   break;
  }
  case 'turf':
  case 'grass':{
   size=8;const rings=[];
   for(let i=0;i<46;i++){
    const x=rnd()*size,y=rnd()*size,h=.25+rnd()*.2;
    rings.push([[x-.12,y-h],[x,y],[x+.13,y-h*.9]],[[x,y],[x+.02,y-h*1.15]]);
   }
   lines(rings,id==='turf'?roofLine():darker(style.green,.45),.05,.35);
   break;
  }
  case 'sand':{
   size=6;const pts=[];
   for(let i=0;i<130;i++)pts.push(circle(rnd()*size,rnd()*size,.03+rnd()*.03));
   dots(pts,darker(style.bank,.4),.3);
   break;
  }
  case 'garden':{
   size=6;const rings=[],pts=[];
   for(let r=0;r<6;r++){
    rings.push([[0,r+.5],[size,r+.5]]);
    for(let x=.3;x<size;x+=.6)pts.push(circle(x+(rnd()-.5)*.1,r+.5,.17+rnd()*.06));
   }
   lines(rings,darker(style.green,.35),.06,.35);
   dots(pts,darker(style.green,.3),.55);
   break;
  }
  case 'furrows':{
   size=8;const rings=[];
   for(let y=.4;y<size;y+=.8)rings.push([[0,y],[size,y]]);
   lines(rings,darker(style.land,.35),.12,.24);
   break;
  }
  case 'vines':{
   // Vine rows: the stocks a pace apart along rows two and a half metres apart.
   size=10;const rings=[],pts=[];
   for(let y=1.25;y<size;y+=2.5){
    rings.push([[0,y],[size,y]]);
    for(let x=.5;x<size;x+=1.25)pts.push(circle(x+(rnd()-.5)*.15,y,.42+rnd()*.12));
   }
   lines(rings,darker(style.green,.3),.1,.35);
   dots(pts,darker(style.green,.4),.75);
   break;
  }
  case 'ripples':{
   size=24;const rings=[];
   for(let i=0;i<16;i++){
    const x=rnd()*size,y=rnd()*size,l=1.6+rnd()*2.4,b=.25+rnd()*.2;
    rings.push([[x-l/2,y],[x-l/4,y-b],[x,y-b*1.2],[x+l/4,y-b],[x+l/2,y]]);
   }
   lines(rings,lighter(style.water,.55),.16,.7);
   break;
  }
  case 'waterlines':{
   size=12;const rings=[];
   for(let y=1;y<size;y+=2){
    let x=rnd()*3;
    while(x<size){const l=2+rnd()*5;rings.push([[x,y],[Math.min(x+l,size+2),y]]);x+=l+1+rnd()*2;}
   }
   lines(rings,style.ink,.1,.28);
   break;
  }
  case 'hatch':case 'hatch-coarse':{
   const step=id==='hatch'?.8:3;size=step*4;const rings=[];
   for(let k=-4;k<8;k++)rings.push([[k*step,0],[k*step+size,size]]);
   lines(rings,ink,id==='hatch'?.09:.32,.5);
   break;
  }
  case 'grain':{
   size=128;screen=true;const pts=[];
   for(let i=0;i<260;i++)pts.push(circle(rnd()*size,rnd()*size,.35+rnd()*.6));
   dots(pts,ink,.05);
   break;
  }
  case 'fibre':{
   size=160;screen=true;const rings=[],pts=[];
   for(let i=0;i<34;i++){
    const x=rnd()*size,y=rnd()*size,a=rnd()*Math.PI,l=6+rnd()*14;
    rings.push([[x,y],[x+Math.cos(a)*l*.5,y+Math.sin(a)*l*.5+rnd()*2],[x+Math.cos(a)*l,y+Math.sin(a)*l]]);
   }
   for(let i=0;i<120;i++)pts.push(circle(rnd()*size,rnd()*size,.3+rnd()*.5));
   lines(rings,ink,.6,.05);
   dots(pts,ink,.045);
   break;
  }
  /* Roof coverings. x runs along the ridge; courses are parallel to it. */
  case 'tile':{
   size=2.4;const rings=[];
   for(let y=0;y<size;y+=.3){
    rings.push([[0,y],[size,y]]);
    for(let x=(y/.3)%2*.12;x<size;x+=.24)rings.push([[x,y],[x,y+.3]]);
   }
   lines(rings,roofLine(),.035,.32);
   break;
  }
  case 'slate':{
   size=2.4;const rings=[];
   for(let y=0;y<size;y+=.24){
    rings.push([[0,y],[size,y]]);
    for(let x=(y/.24)%2*.15;x<size;x+=.3)rings.push([[x,y],[x,y+.24]]);
   }
   lines(rings,roofLine(),.03,.3);
   break;
  }
  case 'shingle':{
   size=2.4;const rings=[];
   for(let y=0;y<size;y+=.3){
    rings.push([[0,y],[size,y]]);
    let x=rnd()*.2;
    while(x<size){rings.push([[x,y],[x,y+.3]]);x+=.18+rnd()*.2;}
   }
   lines(rings,roofLine(),.035,.3);
   break;
  }
  case 'thatch':{
   size=3;const rings=[];
   for(let i=0;i<150;i++){
    const x=rnd()*size,y=rnd()*size,l=.25+rnd()*.35;
    rings.push([[x,y],[x+(rnd()-.5)*.06,y+l]]);
   }
   lines(rings,roofLine(),.04,.34);
   break;
  }
  case 'seams':{
   size=3;const rings=[];
   for(let x=.25;x<size;x+=.5)rings.push([[x,0],[x,size]]);
   lines(rings,darker(ink,.1),.04,.3);
   break;
  }
  case 'plaster':{
   size=4;const pts=[];
   for(let i=0;i<40;i++)pts.push(circle(rnd()*size,rnd()*size,.03+rnd()*.05));
   dots(pts,roofLine(),.12);
   break;
  }
  case 'stripes':{
   size=2;
   marks.push({kind:'polygons',fill:style.paper,alpha:.5,rings:[[[0,0],[.5,0],[.5,size],[0,size]],[[1,0],[1.5,0],[1.5,size],[1,size]]]});
   break;
  }
  default:throw Error('Unknown texture: '+id);
 }
 return {key,size,periodM:size,screen,marks};
}

/** A texture's marks with `rgba` colours resolved, for a sink that wants one string. */
export function markColour(mark,which){
 const colour=mark[which];
 return colour?rgba(colour,mark.alpha??1):null;
}

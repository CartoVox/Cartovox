/* SPDX-License-Identifier: MIT
 * Town sites are ordered, editable terrain instructions in the city's frame.
 * No grid allocation here. The same sheet and seed give the same ground
 * whether the author places a fishing village or a capital on it.
 */
import * as Det from './cartovox-settlement-math.js';
import {streams} from './cartovox-settlement-rng.js';
import {islandRing,peninsulaRing} from './cartovox-city-terrain-edit.js';

export const SITES=Object.freeze(['coast','bay','peninsula','island','archipelago','lake',
 'river-crossing','river-island','confluence','valley','hill','spur','pass','fjord',
 'delta','oasis','cliff-top','plains','highlands','mesas','volcano']);

const t=key=>globalThis.AtlasInterfaceLanguage?.t?.(key)??key;
const rotate={
 south:([x,y])=>[x,y],west:([x,y])=>[-y,x],north:([x,y])=>[-x,-y],east:([x,y])=>[y,-x],
};
const round=x=>Math.round(x*10)/10;

// Midpoint displacement with successively smaller coves at each scale.
function coastline(random,roughness){
 let profile=[0,0];
 for(let step=1;step<=128;step*=2){
  const next=[];
  for(let i=1;i<profile.length;i++)next.push(profile[i-1],
   (profile[i-1]+profile[i])/2+(2*random()-1)*roughness*.32/Det.pow(step,.7));
  profile=[...next,0];
 }
 return profile;
}

export function site(id,{seed=1,extentM=3000,cellM=5,seaSide='south',roughness=.45,river=false,sea='water'}={}){
 if(!Number.isFinite(seed)||!SITES.includes(id)||!Object.hasOwn(rotate,seaSide)||!['water','lava','ice'].includes(sea)
    ||!Number.isFinite(extentM)||extentM<=0||!Number.isFinite(cellM)||cellM<=0||!Number.isFinite(roughness))
  throw new RangeError(t('Check the town site and its settings.'));
 const radius=extentM/2,scale=Math.min(2,radius/1500),terrainEdits=[];
 const random=streams(seed>>>0).stream('site.'+id),amplitude=Math.min(1,Math.max(0,roughness));
 const point=p=>rotate[seaSide](p.map(round));
 const xy=(x,y)=>[x*radius,y*radius];
 const line=points=>points.map(([x,y])=>point(xy(x,y)));
 const add=edit=>terrainEdits.push({id:'site.'+id+'.'+terrainEdits.length,...edit});
 const seaRing=polygon=>add({op:'water',kind:'sea',polygon,...(sea==='water'?{}:{sea})});
 const hill=(x,y,r,h,op='raise',falloff='smooth')=>add({op,centre:point(xy(x,y)),radius:round(r*radius),amount_m:round(h*scale),falloff});
 const ridge=(points,r,h,op='ridge')=>add({op,line:line(points),radius:round(r*radius),amount_m:round(h*scale)});
 const channel=(points,w=32)=>add({op:'river',width_m:round(Math.max(cellM*3,w*scale)),line:line(points)});
 const rock=(x,y,r)=>islandRing({centre:xy(x,y),radius:r*radius,roughness:.32*amplitude,seed:Math.floor(random()*4294967296)});
 const waves=coastline(random,amplitude);
 const shore=level=>{
  const edge=waves.map((w,i)=>{
   const x=2.1*(i/(waves.length-1)-.5);
   return [x,level(x)+w-waves[(waves.length-1)/2]*(1-Math.abs(x))];
  });
  seaRing(line([...edge,[1.05,1.05],[-1.05,1.05]]));
 };
 switch(id){
  case 'coast':shore(x=>.062+.13*x+.06*Det.sin(10*x));break;
  case 'bay':shore(x=>.06+.43*Math.min(1,x*x*18));break;
  case 'peninsula':{
   shore(x=>-.28+.08*x);
   const spit=peninsulaRing({base:xy(0,-.5),tip:xy(.05,.36),width:.44*radius});
   add({op:'land',polygon:spit.map((p,i)=>point([p[0]+radius*waves[i*4]*.22,p[1]]))});
   break;
  }
  case 'island':case 'archipelago':{
   // Separate land edits let the author move an island without also
   // dragging the sea, or exposing a polygon slit through the town.
   seaRing(line([[-1.05,-1.05],[1.05,-1.05],[1.05,1.05],[-1.05,1.05]]));
   const islands=id==='island'?[[.035,-.33,.46]]:[[0,0,.147],[-.26,.13,.082],[.26,-.13,.09],[.06,.307,.097],[-.12,-.29,.08]];
   for(const [x,y,r] of islands){
    const [cx,cy]=xy(x,y);
    const polygon=rock(x,y,r).map(([a,b])=>{
     // Leave the founding point on land even at full roughness,
     // and a channel between neighbouring islands.
     const dx=a-cx,dy=b-cy,d=Det.hypot(dx,dy);
     const k=Math.max(.8,Math.min(1.16,d/(r*radius)))*r*radius/d;
     return point([cx+dx*k,cy+dy*k]);
    });
    add({op:'land',polygon});
   }
   break;
  }
  case 'lake':case 'oasis':{
   const r=id==='oasis'?.055:.235;
   const ring=rock(0,0,r),y0=Math.min(...ring.map(p=>p[1]));
   add({op:'water',kind:'lake',polygon:ring.map(([x,y])=>point([x,y-y0+.04*radius]))});
   break;
  }
  case 'river-crossing':channel([[-1.05,.22],[-.43,.013],[-.18,.104],[.15,.022],[.6,.23],[1.05,.12]]);break;
  case 'river-island':
   channel([[-1.05,.02],[-.38,0],[-.17,.18],[.16,.185],[.38,.01],[1.05,-.09]],44);
   channel([[-.38,0],[-.17,-.17],[.16,-.19],[.38,.01]],37);
   break;
  case 'confluence':
   channel([[-1.05,.19],[-.5,.02],[-.27,.15],[.105,.063],[.35,.23],[1.05,.08]],42);
   channel([[.29,-1.05],[.2,-.45],[.06,-.14],[.105,.063]],23);
   break;
  case 'valley':ridge([[-1.05,-.53],[1.05,.53]],.27,42,'valley');break;
  case 'hill':hill(.026,-.01,.27,40);break;
  case 'spur':ridge([[-.62,-1.05],[-.12,-.25],[.03,.03]],.21,48);break;
  case 'pass':
   for(const s of [-1,1])ridge([[s*1.05,-.08*s],[s*.26,.03*s]],.32,105);
   break;
  case 'fjord':{
   const left=[],right=[];
   for(let i=0;i<=128;i++){
    const y=.058+i/128,x=waves[i*2]+.09*Det.sin(11*y),w=.038+.15*y+.022*Det.sin(15*y);
    left.push([x-w,y]);right.push([x+w,y]);
   }
   seaRing(line([...right,...left.reverse()]));
   for(const s of [-1,1])ridge([[.34*s,-.14],[.48*s,.48],[.44*s,1.05]],.24,140);
   break;
  }
  case 'delta':
   shore(x=>.29-.18*x*x);
   channel([[-.16,-1.05],[-.04,-.47],[-.15,-.28],[-.09,-.12],[-.095,.08],[-.23,.34]],41);
   channel([[-.09,-.12],[.14,-.08],[.23,.15],[.48,.34]],24);
   channel([[-.095,.08],[.062,.19],[.04,.36]],17);
   break;
  case 'cliff-top':
   shore(x=>.14+.048*Det.sin(x*8));
   add({op:'cliff',line:line([[-1.05,.05],[-.24,.085],[.18,.051],[1.05,.11]]),side:'right',drop_m:round(38*scale)});
   break;
  case 'plains':add({op:'flatten',polygon:line([[-1,-1],[1,-1],[1,1],[-1,1]])});break;
  case 'highlands':
   for(let k=0;k<12;k++)hill(random()*1.4-.7,random()*1.4-.7,.18+.24*random(),28+random()*68);
   break;
  case 'mesas':
   for(const p of [[0,0,.22,41],[.64,.24,.17,84],[-.17,-.51,.15,60],[-.45,.38,.096,38]])hill(...p,'raise','flat');
   break;
  case 'volcano':hill(.08,-.23,.62,210);hill(.08,-.23,.12,78,'lower');break;
 }
 if(river&&!terrainEdits.some(e=>e.op==='river'))channel([[-.3,-1.06],[-.18,-.42],[-.07,-.18],[-.11,.01],[-.02,.14],[.08,.29],[.14,1.06]]);
 return {terrainEdits,water:{sea,seaSide,river:terrainEdits.some(e=>e.op==='river')},notes:[]};
}

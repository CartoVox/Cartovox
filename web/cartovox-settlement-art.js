/* SPDX-License-Identifier: MIT. Original Atlas vector artwork, September 2026.
 * Reusable local SVG symbols keep detailed maps compact. All geometry is code-native.
 */
import * as Det from './cartovox-settlement-math.js';
export const ART_VERSION='1.4.0';
export const ART_STYLES=['medieval','technological','crystal','adobe','pavilion'];
export const ASSETS=[
 ['oak','Broadleaf oak','Trees'],['birch','Light birch canopy','Trees'],['pine','Layered pine','Trees'],['palm','Fan palm','Trees'],['acacia','Dryland acacia','Trees'],['shrub','Flowering shrub','Trees'],['willow','Weeping willow','Trees'],['poplar','Slender poplar','Trees'],['cypress','Dark cypress','Trees'],['deadtree','Bare dead tree','Trees'],['stump','Cut stump','Trees'],
 ['cottage','Gabled cottage','Buildings'],['hipped','Hipped roof house','Buildings'],['workshop','Workshop and chimney','Buildings'],['longhouse','Timber longhouse','Buildings'],['courtyard','Courtyard house','Buildings'],['townhouse','Dormered townhouse','Buildings'],
 ['temple','Temple and bell tower','Landmarks'],['hall','Town hall','Landmarks'],['citadel','Four-tower keep','Landmarks'],['market','Market stalls and fountain','Landmarks'],['tower','Crenellated tower','Landmarks'],['windmill','Post windmill','Landmarks'],['watermill','Watermill and wheel','Landmarks'],['granary','Raised granary','Landmarks'],['forge','Smithy and forge','Landmarks'],['chapel','Wayside chapel','Landmarks'],['gatehouse','Gatehouse','Landmarks'],['keep','Stone keep','Landmarks'],['timberkeep','Timber keep on its motte','Landmarks'],['barracks','Garrison barracks','Landmarks'],['stable','Castle stables','Landmarks'],['kitchen','Castle kitchens','Landmarks'],
 ['spring','Natural spring','Water sources'],['well','Stone groundwater well','Water sources'],['cistern','Covered water cistern','Water sources'],['trough','Stone water trough','Water sources'],['fountain','Public fountain','Water sources'],
 ['cart','Two-wheel cart','Scenery'],['barrels','Barrel stack','Scenery'],['crates','Supply crates','Scenery'],['bench','Timber bench','Scenery'],['haystack','Haystack','Scenery'],['rock','Weathered boulders','Scenery'],['garden','Kitchen garden','Scenery'],
 ['woodpile','Stacked firewood','Scenery'],['fence','Post and rail fence','Scenery'],['pen','Livestock pen','Scenery'],['beehives','Row of beehives','Scenery'],['midden','Midden heap','Scenery'],['signpost','Crossroads signpost','Scenery'],['shrine','Wayside shrine','Scenery'],['stocks','Village stocks','Scenery'],['grindstone','Grindstone and anvil','Scenery'],['boat','Beached rowing boat','Scenery'],['jetty','Timber jetty','Scenery'],
 ['grain','Grain field','Fields'],['vegetables','Vegetable beds','Fields'],['orchard','Fruit orchard','Fields'],['vineyard','Vineyard rows','Fields'],['flax','Flax and hemp beds','Fields'],['fallow','Fallow ground','Fields'],['pasture','Grazing pasture','Fields']
].map(([id,name,category])=>({id,name,category}));
/** Artwork only a castle's buildings use. A scene without them leaves these symbols out,
 * so a plan with no castle draws exactly as it did before castles existed. */
export const CASTLE_ASSETS=new Set(['keep','timberkeep','barracks','stable','kitchen']);
/**
 * Which artwork a feature kind can actually use.
 *
 * The editor previously offered all 57 assets for every kind, so most choices were
 * silent no-ops: the renderer ignores an asset on a road, and woodland accepts only
 * five species. Offering a choice that does nothing is worse than offering none.
 */
const KIND_ASSETS={
 tree:['oak','birch','pine','palm','acacia','willow','poplar','cypress','deadtree','stump','shrub'],
 woodland:['oak','pine','palm','acacia','birch'],
 field:['grain','vegetables','orchard','vineyard','flax','fallow','pasture'],
 house:['cottage','hipped','workshop','longhouse','courtyard','townhouse'],
 shanty:['cottage','hipped','workshop','longhouse'],
 temple:['temple','chapel'],
 hall:['hall','granary'],
 citadel:['citadel','tower','gatehouse'],
 tower:['tower','citadel'],
 market:['market'],
 windmill:['windmill'],watermill:['watermill'],granary:['granary'],forge:['forge'],
 chapel:['chapel'],gatehouse:['gatehouse'],
 keep:['keep','timberkeep','citadel'],barracks:['barracks'],stable:['stable'],kitchen:['kitchen'],
 spring:['spring'],well:['well'],cistern:['cistern'],trough:['trough'],fountain:['fountain'],
};
for(const id of ['cart','barrels','crates','bench','haystack','rock','garden','shrub','woodpile','fence','pen','beehives','midden','signpost','shrine','stocks','grindstone','boat','jetty'])KIND_ASSETS[id]=[id];

/** Assets offered for a kind, or an empty list when artwork does not apply. */
export function assetsForKind(kind){
 const ids=KIND_ASSETS[kind];
 if(!ids)return [];
 return ids.map(id=>ASSETS.find(a=>a.id===id)).filter(Boolean);
}

const n=v=>Math.round(v*100)/100;
export function mix(a,b,t){const rgb=h=>{const value=h.slice(1);const full=value.length===3?[...value].map(x=>x+x).join(''):value;return [0,2,4].map(i=>parseInt(full.slice(i,i+2),16));};const x=rgb(a),y=rgb(b);return '#'+x.map((c,i)=>Math.round(c*(1-t)+y[i]*t).toString(16).padStart(2,'0')).join('');}
const polygon=(points,fill,stroke='none',width=.8)=>`<polygon points="${points.map(p=>p.map(n).join(',')).join(' ')}" fill="${fill}" stroke="${stroke}" stroke-width="${width}"/>`;
const line=(points,stroke,width=1)=>`<polyline points="${points.map(p=>p.map(n).join(',')).join(' ')}" fill="none" stroke="${stroke}" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round"/>`;
const circle=(x,y,r,fill,stroke='none',width=.8)=>`<circle cx="${n(x)}" cy="${n(y)}" r="${n(r)}" fill="${fill}" stroke="${stroke}" stroke-width="${width}"/>`;
const rect=(x,y,w,h,fill,stroke='none',width=.8)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${fill}" stroke="${stroke}" stroke-width="${width}"/>`;
function crown(x,y,r,phase=0,spiky=false){return Array.from({length:spiky?32:48},(_,i)=>{const a=i*Math.PI*2/(spiky?32:48),radius=r*(spiky?(i%2?.57+.09*Det.sin(a*5+phase):.85+.15*Det.cos(a*3+phase)):.91+.06*Det.sin(a*7+phase)+.03*Det.cos(a*11-phase));return [x+Det.cos(a)*radius,y+Det.sin(a)*radius];});}
function tree(id,p,variant){
 const dark=mix(p.land,p.ink,.42),leaf=mix(p.land,p.ink,.25+variant*.045),light=mix(p.land,p.paper,.13),wood=id==='birch'?mix(p.paper,p.ink,.15):mix(p.roof,p.ink,.4),shadow=mix(p.land,p.ink,.6);
 let art=`<g opacity=".2" transform="translate(3 4)">${polygon(crown(0,0,26,variant),shadow)}</g>`;
 if(id==='pine'){
  art+=line([[0,25],[0,-4]],wood,3);
  for(const [radius,y] of [[27,3],[21,-2],[13,-7]]){art+=polygon(crown(-1,y,radius,variant,true),leaf,dark,1);art+=polygon(crown(-4,y-3,radius*.58,variant,true),light);}
  return art+line([[-1,-16],[-1,10]],light,.8);
 }
 if(id==='palm'){
  art=line([[7,26],[3,7],[0,0]],wood,3);
  for(let i=0;i<9;i++){const a=i*Math.PI*2/9+variant*.25,tip=[Det.cos(a)*28,Det.sin(a)*28],side=[Det.cos(a+1.57)*6,Det.sin(a+1.57)*6];art+=`<path d="M0 0 Q${n(tip[0]*.6+side[0])} ${n(tip[1]*.6+side[1])} ${n(tip[0])} ${n(tip[1])} Q${n(tip[0]*.5-side[0])} ${n(tip[1]*.5-side[1])} 0 0" fill="${i%2?leaf:light}" stroke="${dark}" stroke-width=".8"/>`;art+=line([[0,0],tip],dark,.65);}
  return art+circle(0,0,3,wood);
 }
 if(id==='willow'){
  art+=line([[0,26],[-2,-2]],wood,3.4);
  for(let i=0;i<10;i++){
   const a=i/10*Math.PI*2+variant*.3,x=Det.cos(a)*17,y=Det.sin(a)*12-4;
   art+=`<path d="M-2 -4 Q${n(x*.7)} ${n(y-6)} ${n(x)} ${n(y+13)}" fill="none" stroke="${i%2?leaf:light}" stroke-width="3.2" stroke-linecap="round"/>`;
  }
  return art+polygon(crown(-2,-6,12,variant),leaf,dark,.6);
 }
 if(id==='poplar'){
  art=`<g opacity=".2" transform="translate(3 4)">${polygon(crown(0,0,13,variant),shadow)}</g>`;
  art+=line([[0,27],[0,-20]],wood,2.6);
  for(let i=0;i<5;i++){
   const y=-18+i*10;
   art+=polygon(crown(0,y,13-i*.6,i+variant),i%2?leaf:mix(leaf,light,.35),dark,.6);
  }
  return art;
 }
 if(id==='cypress'){
  art=`<g opacity=".2" transform="translate(3 4)">${polygon([[-9,28],[0,-30],[9,28]],shadow)}</g>`;
  return art+polygon([[-10,28],[-5,-6],[0,-30],[5,-6],[10,28]],mix(leaf,p.ink,.18),dark,.8)
   +polygon([[-4,26],[-2,-8],[0,-26],[1,-8],[3,26]],light,'none',0)
   +line([[0,28],[0,10]],wood,2);
 }
 if(id==='deadtree'){
  art=`<g opacity=".18" transform="translate(3 4)">${polygon([[-3,26],[-3,-8],[3,-8],[3,26]],shadow)}</g>`;
  art+=line([[0,27],[0,-14]],wood,3);
  for(const [a,l] of [[-.9,17],[-.4,22],[.5,20],[1.1,14],[-1.3,12]]){
   const ang=a+variant*.14;
   art+=line([[0,-2+ -a*4],[Det.cos(ang-Math.PI/2)*l,-6+Det.sin(ang-Math.PI/2)*l]],wood,1.8);
  }
  return art;
 }
 if(id==='stump'){
  return `<g opacity=".2" transform="translate(2 3)">${circle(0,0,13,shadow)}</g>`
   +circle(0,0,13,wood,p.ink,1.2)+circle(0,0,8,mix(wood,p.paper,.35),'none',0)
   +circle(0,0,4,wood,'none',0)+line([[-13,2],[13,-2]],mix(wood,p.ink,.4),1);
 }
 const count=id==='acacia'?4:id==='birch'?6:7;
 art+=line([[0,22],[0,-5]],wood,3);
 for(let i=0;i<count;i++){const a=i*Math.PI*2/count+variant*.4,x=Det.cos(a)*(id==='acacia'?13:10),y=Det.sin(a)*(id==='acacia'?6:11);art+=polygon(crown(x,y,id==='birch'?13:15,i*.7+variant),leaf,dark,.8);art+=polygon(crown(x-3,y-4,5.5+(i%3),i*.7),light);}
 art+=polygon(crown(-2,-3,13,variant),leaf,dark,.6)+polygon(crown(-5,-6,8,variant),light);
 return art+line([[0,17],[0,9],[7,4]],wood,.8);
}
function roof(id,p,style,variant){
 const timber=mix(p.roof,p.ink,.48),roof=mix(p.roof,variant%2?p.paper:p.ink,.05+variant*.035),sun=mix(roof,p.paper,.24),shade=mix(roof,p.ink,.2),stone=mix(p.road,p.paper,.35);
 let art=rect(-29,-28,58,56,stone,p.ink,1.1);
 if(style==='adobe')return art+rect(-26,-25,52,50,mix(p.road,p.roof,.25),p.ink)+rect(-21,-20,42,40,sun,p.ink,.6)+rect(-7,-6,14,12,p.land,p.ink,.8)+[-17,0,17].map(x=>line([[x,-27],[x,-21]],timber,2)).join('');
 if(style==='pavilion')return art+polygon([[-31,-28],[0,-22],[31,-28],[25,0],[31,28],[0,22],[-31,28],[-25,0]],roof,p.ink)+polygon([[-31,-28],[0,-22],[31,-28],[25,0],[-25,0]],sun)+line([[-31,-28],[0,-22],[31,-28]],timber,1.8)+line([[-31,28],[0,22],[31,28]],timber,1.8)+line([[-25,0],[25,0]],timber,2)+[-16,-8,8,16].map(x=>line([[x,-23],[x,23]],shade,.6)).join('');
 if(style==='crystal')return art+polygon([[-28,-26],[0,-31],[27,-25],[29,24],[0,30],[-28,24]],p.water,p.ink)+polygon([[-28,-26],[0,-31],[0,0],[-28,24]],sun)+polygon([[0,-31],[27,-25],[0,0],[0,30]],p.paper)+line([[0,-31],[0,30]],p.ink,.6);
 if(style==='technological'){
  art+=rect(-26,-25,52,50,shade,p.ink)+rect(-21,-20,42,40,roof,p.ink,.8);
  if(variant%2){for(let i=0;i<3;i++)art+=circle(-11+i*11,0,6,stone,p.ink)+circle(-11+i*11,-1,3,p.water,p.ink,.5);}
  else for(let i=0;i<3;i++)for(let j=0;j<2;j++)art+=rect(-18+i*12,-16+j*18,10,14,p.water,p.paper,.5);
  return art+rect(13,13,6,7,stone,p.ink)+line([[-21,23],[21,23]],p.paper,1.5);
 }
 if(id==='courtyard')return art+rect(-27,-26,54,52,roof,p.ink)+rect(-12,-12,24,24,p.land,p.ink)+rect(-6,-6,12,12,p.road)+circle(0,0,3,p.water,p.ink)+line([[-27,-26],[-12,-12],[12,-12],[27,-26]],p.ink);
 if(id==='hipped'){
  art+=polygon([[-29,-28],[29,-28],[17,0],[-17,0]],sun,p.ink)+polygon([[-29,28],[29,28],[17,0],[-17,0]],shade,p.ink)+polygon([[-29,-28],[-17,0],[-29,28]],roof,p.ink)+polygon([[29,-28],[17,0],[29,28]],roof,p.ink);
 }else art+=rect(-29,-28,58,28,sun,p.ink)+rect(-29,0,58,28,shade,p.ink);
 for(let y=-20;y<28;y+=8){const inset=id==='hipped'?Math.abs(y)*.45:0;art+=line([[-27+inset,y],[27-inset,y]],y<0?roof:timber,.55);}
 art+=line([[-29,0],[29,0]],timber,1.8)+line([[-29,-29],[29,-29]],p.paper,1.2);
 if(['workshop','townhouse','longhouse'].includes(id)){art+=rect(15,-23,7,10,timber,p.ink)+rect(14,-24,9,4,stone,p.ink,.6);}
 if(['townhouse','cottage'].includes(id)){for(const x of (id==='townhouse'?[-14,10]:[-3]))art+=polygon([[x-6,6],[x,1],[x+6,6],[x+6,15],[x-6,15]],roof,p.ink,.7)+rect(x-2,8,4,5,p.water,p.ink,.6);}
 if(id==='longhouse')art+=line([[-21,-26],[-21,26]],timber,1)+line([[21,-26],[21,26]],timber,1);
 return art;
}
function prop(id,p,variant=0){
 const art=propArt(id,p,variant);
 const tilt=(variant-1)*8;
 return art&&tilt?`<g transform="rotate(${tilt})">${art}</g>`:art;
}
function propArt(id,p,variant=0){
 const stone=mix(p.road,p.paper,.4-variant*.05),wood=mix(p.roof,p.ink,.22+variant*.05),light=mix(p.roof,p.paper,.25+variant*.04),leaf=mix(p.land,p.ink,.3+variant*.06);
 if(id==='spring')return circle(-7,-3,19,mix(p.water,p.paper,.18),p.ink,1.4)+circle(-7,-3,11,p.water,mix(p.water,p.ink,.25),1)+`<path d="M-1 7 C7 12 7 19 15 25 M5 4 C14 8 15 14 24 17" fill="none" stroke="${p.water}" stroke-width="5" stroke-linecap="round"/>`+line([[-18,-12],[-11,-18],[-4,-13],[3,-20]],stone,2);
 if(id==='well')return circle(0,2,24,stone,p.ink,2)+circle(0,2,16,p.water,p.ink,2)+rect(-26,-5,5,14,wood,p.ink)+rect(21,-5,5,14,wood,p.ink)+line([[-23,0],[23,0]],wood,4)+line([[0,0],[0,14]],p.ink,1.2)+rect(-4,10,8,8,wood,p.ink);
 if(id==='cistern')return rect(-27,-24,54,48,stone,p.ink,2)+rect(-20,-17,40,34,p.water,p.ink,1.5)+[[-14,-10],[0,-10],[14,-10],[-14,4],[0,4],[14,4]].map(([x,y])=>rect(x-5,y-4,10,8,mix(stone,p.paper,.1),p.ink,.5)).join('')+circle(21,19,5,wood,p.ink,1);
 if(id==='bench')return rect(-26,-17,52,9,wood,p.ink)+rect(-26,-2,52,16,light,p.ink)+rect(-21,14,5,8,wood)+rect(16,14,5,8,wood)+line([[-24,5],[24,5]],wood,1);
 if(id==='cart')return rect(-18,-19,36,38,wood,p.ink,1.5)+rect(-13,-14,26,28,light,p.ink)+rect(-25,-9,5,18,p.ink)+rect(20,-9,5,18,p.ink)+line([[-12,18],[-12,30]],wood,2)+line([[12,18],[12,30]],wood,2)+line([[-10,-14],[-10,14],[0,14],[0,-14],[10,-14],[10,14]],wood,1);
 if(id==='barrels'){let s='';for(const [x,y] of [[-13,-12],[13,-12],[0,13]])s+=circle(x,y,11,light,p.ink,1.5)+circle(x,y,7,wood,p.ink,.7)+line([[x-5,y-7],[x-5,y+7],[x+5,y+7],[x+5,y-7]],light,.6);return s;}
 if(id==='crates'){let s='';for(const [x,y] of [[-26,-25],[2,-14],[-17,3]])s+=rect(x,y,23,22,light,p.ink,1)+line([[x+2,y+2],[x+21,y+20]],wood,2)+line([[x+21,y+2],[x+2,y+20]],wood,2);return s;}
 if(id==='haystack')return `<ellipse cx="0" cy="3" rx="26" ry="22" fill="${stone}" stroke="${wood}"/>`+polygon([[-26,3],[0,-26],[26,3]],light,wood)+[-16,-8,0,8,16].map(x=>line([[0,-22],[x,17]],stone,1.5)).join('');
 if(id==='rock'){let s='';for(const [x,y,r] of [[-11,5,19],[13,-9,16],[16,18,9]])s+=polygon(crown(x,y,r,1,true).filter((_,i)=>i%4===0),stone,p.ink)+polygon([[x-r*.7,y],[x,y-r*.8],[x+r*.5,y-r*.4]],p.paper);return s;}
 if(id==='shrub')return tree('acacia',p,variant)+[[-12,-6],[4,-12],[11,3],[-4,7]].map(([x,y])=>circle(x,y,2.2,p.roof)).join('');
 if(id==='garden')return rect(-29,-27,58,54,wood,p.ink,.8)+[-18,0,18].map(y=>rect(-25,y-5,50,10,p.land)+[-18,-6,6,18].map(x=>circle(x,y,4,leaf)).join('')).join('');
 if(id==='trough')return rect(-28,-11,56,22,stone,p.ink,1.6)+rect(-23,-6,46,12,p.water,mix(p.water,p.ink,.3),1)+line([[-28,11],[28,11]],mix(stone,p.ink,.3),1.5);
 if(id==='fountain')return circle(0,0,27,stone,p.ink,1.8)+circle(0,0,20,p.water,mix(p.water,p.ink,.28),1.2)
  +circle(0,0,8,stone,p.ink,1.2)+circle(0,0,4,mix(p.water,p.paper,.3),p.ink,.6)
  +[0,1,2,3].map(i=>{const a=i*Math.PI/2+.4+variant*.3;return line([[Det.cos(a)*6,Det.sin(a)*6],[Det.cos(a)*17,Det.sin(a)*17]],mix(p.water,p.paper,.5),1.6);}).join('');
 if(id==='woodpile'){let out=rect(-27,-14,54,28,wood,p.ink,1.2);for(let r=0;r<3;r++)for(let c=0;c<7;c++)out+=circle(-22+c*7.4,-8+r*8,3.1,light,p.ink,.5);return out;}
 if(id==='fence'){let out='';for(let i=0;i<6;i++)out+=rect(-28+i*11,-14,3.4,28,wood,p.ink,.5);return out+line([[-28,-7],[28,-7]],wood,2)+line([[-28,6],[28,6]],wood,2);}
 if(id==='pen'){let out=rect(-28,-20,56,40,mix(p.land,p.road,.45),p.ink,1.4);
  for(let i=0;i<=5;i++)out+=line([[-28+i*11.2,-20],[-28+i*11.2,20]],wood,1.1);
  return out+[[-13,-6],[6,3],[-4,11]].map(([x,y])=>circle(x,y,4.2,mix(p.paper,p.road,.3),p.ink,.6)).join('');}
 if(id==='beehives'){let out='';for(const [x,y] of [[-17,-6],[1,-9],[17,-3],[-8,12]])out+=`<ellipse cx="${x}" cy="${y}" rx="8" ry="9" fill="${light}" stroke="${p.ink}" stroke-width=".9"/>`+line([[x-6,y-2],[x+6,y-2]],wood,.8)+line([[x-6,y+3],[x+6,y+3]],wood,.8);return out;}
 if(id==='midden')return `<ellipse cx="0" cy="4" rx="26" ry="18" fill="${mix(p.road,p.ink,.36)}" stroke="${p.ink}" stroke-width="1"/>`
  +`<ellipse cx="-6" cy="-2" rx="14" ry="10" fill="${mix(p.road,p.ink,.2)}"/>`
  +[[-14,8],[9,10],[2,-6],[16,1]].map(([x,y])=>circle(x,y,2.4,mix(p.roof,p.ink,.3))).join('');
 if(id==='signpost'){const a=variant*.35;return line([[0,26],[0,-16]],wood,3)
  +rect(2,-17,22,8,light,p.ink,.8)+rect(-24,-6,20,7,light,p.ink,.8)
  +`<g transform="rotate(${n(a*10)})">${rect(2,-17,0,0,light)}</g>`+circle(0,-18,2.6,wood,p.ink,.6);}
 if(id==='shrine')return rect(-13,-4,26,28,stone,p.ink,1.3)+polygon([[-16,-4],[0,-20],[16,-4]],p.roof,p.ink,1)
  +rect(-6,6,12,18,mix(stone,p.ink,.28),p.ink,.6)+line([[0,-20],[0,-29]],stone,2.4)+line([[-6,-26],[6,-26]],stone,2.4);
 if(id==='stocks')return rect(-22,-3,44,7,wood,p.ink,1)+rect(-22,5,44,6,light,p.ink,.8)
  +rect(-24,-12,5,26,wood,p.ink,.8)+rect(19,-12,5,26,wood,p.ink,.8)
  +[-11,0,11].map(x=>circle(x,0,3.4,p.paper,p.ink,.8)).join('');
 if(id==='grindstone')return circle(-10,0,15,stone,p.ink,1.5)+circle(-10,0,4,wood,p.ink,.8)
  +rect(6,-12,20,24,mix(p.road,p.ink,.3),p.ink,1.2)+rect(9,-8,14,7,mix(stone,p.paper,.2),p.ink,.6)
  +line([[-10,-15],[-10,15]],mix(stone,p.ink,.22),1);
 if(id==='boat'){const hull=mix(p.roof,p.ink,.3);
  return `<path d="M-28 0 Q-18 -13 0 -14 Q18 -13 28 0 Q18 12 0 13 Q-18 12 -28 0 Z" fill="${light}" stroke="${p.ink}" stroke-width="1.3"/>`
  +`<path d="M-21 0 Q-13 -8 0 -9 Q13 -8 21 0 Q13 7 0 8 Q-13 7 -21 0 Z" fill="${hull}" stroke="none"/>`
  +[-9,1,11].map(x=>line([[x,-7],[x,7]],light,1.6)).join('')+line([[-24,-6],[24,7]],wood,1.2);}
 if(id==='jetty'){let out=rect(-8,-30,16,60,wood,p.ink,1.1);
  for(let i=0;i<6;i++)out+=line([[-8,-27+i*11],[8,-27+i*11]],mix(wood,p.paper,.28),1.1);
  return out+[[-10,-24],[10,-24],[-10,4],[10,4],[-10,26],[10,26]].map(([x,y])=>circle(x,y,3,mix(wood,p.ink,.3),p.ink,.6)).join('');}
 return '';
}
function landmark(id,p,style,variant=0){
 const stone=mix(p.road,p.paper,.25+variant*.05),dark=mix(p.road,p.ink,.28+variant*.04);
 if(id==='market'){let s=rect(-31,-31,62,62,p.road);for(const [x,y] of [[-28,-26],[7,-26],[-28,13],[7,13]]){s+=rect(x,y,21,14,p.roof,p.ink);for(let i=0;i<3;i++)s+=rect(x+i*7,y,3,14,p.paper);s+=line([[x,y+15],[x+21,y+15]],p.ink,1);}return s+circle(0,0,10,stone,p.ink)+circle(0,0,6,p.water,p.ink)+circle(0,0,2,p.paper);}
 if(id==='tower'||id==='citadel'){
  let s=rect(-26,-26,52,52,dark,p.ink,1.4)+rect(-19,-19,38,38,stone,p.ink);
  for(const [x,y] of [[-25,-25],[17,-25],[-25,17],[17,17]])s+=rect(x,y,9,9,stone,p.ink,1);
  if(id==='citadel')s+=rect(-11,-14,22,28,p.roof,p.ink)+line([[-11,0],[11,0]],p.paper,1.2);
  else s+=circle(0,0,12,dark,p.ink)+line([[-11,0],[11,0]],stone,2);
  return s;
 }
 const wood=mix(p.roof,p.ink,.3),light=mix(p.roof,p.paper,.3);
 // A castle's buildings, seen from above as the rest are: the keep's parapet and corner
 // turrets round a low lead roof, a timber keep's shingled pyramid, the long roofs of the
 // barracks and stables, and the kitchens' louvred octagon.
 if(id==='keep'){
  let s=rect(-28,-28,56,56,dark,p.ink,1.6)+rect(-22,-22,44,44,stone,p.ink,1);
  for(let i=-20;i<=16;i+=9)s+=rect(i,-28,4.5,3.4,stone,p.ink,.4)+rect(i,24.6,4.5,3.4,stone,p.ink,.4)+rect(-28,i,3.4,4.5,stone,p.ink,.4)+rect(24.6,i,3.4,4.5,stone,p.ink,.4);
  for(const [x,y] of [[-31,-31],[20,-31],[-31,20],[20,20]])s+=rect(x,y,11,11,mix(stone,p.paper,.18),p.ink,1.1)+rect(x+3,y+3,5,5,dark,'none',0);
  s+=polygon([[-16,-16],[16,-16],[0,0]],mix(p.roof,p.ink,.12),p.ink,.6)+polygon([[16,-16],[16,16],[0,0]],p.roof,p.ink,.6)
   +polygon([[16,16],[-16,16],[0,0]],mix(p.roof,p.ink,.28),p.ink,.6)+polygon([[-16,16],[-16,-16],[0,0]],mix(p.roof,p.paper,.15),p.ink,.6);
  return s+circle(0,0,2.2,p.paper,p.ink,.6);
 }
 if(id==='timberkeep'){
  let s=rect(-28,-28,56,56,mix(wood,p.ink,.15),p.ink,1.5);
  for(let k=-24;k<=24;k+=8)s+=line([[k,-28],[k,-23]],light,.7)+line([[k,23],[k,28]],light,.7)+line([[-28,k],[-23,k]],light,.7)+line([[23,k],[28,k]],light,.7);
  s+=polygon([[-22,-22],[22,-22],[0,0]],mix(p.roof,p.ink,.1),p.ink,.7)+polygon([[22,-22],[22,22],[0,0]],light,p.ink,.7)
   +polygon([[22,22],[-22,22],[0,0]],mix(p.roof,p.ink,.3),p.ink,.7)+polygon([[-22,22],[-22,-22],[0,0]],p.roof,p.ink,.7);
  for(const r of [7,14])s+=polygon([[-r,-r],[r,-r],[r,r],[-r,r]],'none',mix(p.roof,p.ink,.45),.4);
  return s;
 }
 if(id==='barracks'){
  let s=rect(-30,-28,60,56,stone,p.ink,1.4)+polygon([[-30,-28],[30,-28],[26,0],[-26,0]],p.roof,p.ink,1)
   +polygon([[-30,28],[30,28],[26,0],[-26,0]],mix(p.roof,p.ink,.24),p.ink,1)+line([[-26,0],[26,0]],p.ink,1.1);
  for(const x of [-19,0,19])s+=rect(x-3,-4,6,8,mix(stone,p.ink,.25),p.ink,.6);
  for(let x=-24;x<=24;x+=8)s+=line([[x,-26],[x,-6]],mix(p.roof,p.ink,.35),.4);
  return s;
 }
 if(id==='stable'){
  let s=rect(-30,-28,60,56,mix(wood,p.paper,.1),p.ink,1.3)+polygon([[-30,-28],[30,-28],[30,0],[-30,0]],light,p.ink,.9)
   +polygon([[-30,28],[30,28],[30,0],[-30,0]],mix(light,p.ink,.22),p.ink,.9)+line([[-30,0],[30,0]],p.ink,1.1);
  for(let x=-20;x<=20;x+=10)s+=line([[x,2],[x,26]],wood,1);
  return s+rect(-6,-14,12,9,mix(p.land,p.road,.45),p.ink,.6)+line([[-6,-9.5],[6,-9.5]],wood,.6);
 }
 if(id==='kitchen'){
  const oct=Array.from({length:8},(_,i)=>{const a=Math.PI/8+i*Math.PI/4;return [Det.cos(a)*29,Det.sin(a)*29];});
  let s=polygon(oct,stone,p.ink,1.4);
  for(let i=0;i<8;i++){const a=oct[i],b=oct[(i+1)%8];s+=polygon([[a[0]*.84,a[1]*.84],[b[0]*.84,b[1]*.84],[0,0]],i%2?p.roof:mix(p.roof,p.ink,.2),p.ink,.5);}
  return s+circle(0,0,6.5,stone,p.ink,1)+circle(0,0,3.2,mix(p.ink,p.roof,.3),'none',0)+circle(7,-7,4.5,mix(p.paper,p.road,.35),'none',0)+circle(11,-12,3,mix(p.paper,p.road,.5),'none',0);
 }
 if(id==='windmill'){
  const a=variant*.4;
  let out=circle(0,4,15,stone,p.ink,1.6)+polygon([[-13,4],[0,-14],[13,4]],p.roof,p.ink,1.2);
  for(let i=0;i<4;i++){
   const ang=a+i*Math.PI/2;
   const tip=[Det.cos(ang)*29,Det.sin(ang)*29-2],side=[Det.cos(ang+1.57)*5,Det.sin(ang+1.57)*5];
   out+=polygon([[0,-2],[tip[0]+side[0],tip[1]+side[1]],[tip[0]-side[0],tip[1]-side[1]]],light,p.ink,.8);
  }
  return out+circle(0,-2,4,wood,p.ink,1);
 }
 if(id==='watermill'){
  let out=rect(-27,-22,40,44,stone,p.ink,1.4)+rect(-22,-17,30,34,light,p.ink,.8)
   +polygon([[-29,-22],[-7,-30],[15,-22]],p.roof,p.ink,1.1);
  out+=circle(19,6,14,'none',wood,2.4)+circle(19,6,4,wood,p.ink,1);
  for(let i=0;i<8;i++){const ang=i*Math.PI/4+variant*.2;out+=line([[19+Det.cos(ang)*4,6+Det.sin(ang)*4],[19+Det.cos(ang)*14,6+Det.sin(ang)*14]],wood,1.4);}
  return out+line([[-29,22],[29,22]],mix(p.water,p.ink,.15),3);
 }
 if(id==='granary'){
  let out='';
  for(const [x,y] of [[-19,14],[13,14],[-19,-12],[13,-12]])out+=rect(x,y,7,9,stone,p.ink,.8);
  out+=rect(-24,-16,48,30,light,p.ink,1.3)+polygon([[-28,-16],[0,-30],[28,-16]],p.roof,p.ink,1.2);
  return out+rect(-6,-8,12,14,wood,p.ink,.8)+line([[-24,-16],[24,-16]],wood,1.4);
 }
 if(id==='forge'){
  let out=rect(-26,-20,52,42,stone,p.ink,1.4)+rect(-21,-15,42,32,mix(stone,p.ink,.2),p.ink,.7)
   +polygon([[-28,-20],[0,-31],[28,-20]],dark,p.ink,1.2);
  out+=rect(11,-30,10,13,stone,p.ink,1)+circle(16,-32,4,mix(p.roof,p.paper,.45),'none',0);
  return out+circle(-7,2,9,mix(p.roof,p.paper,.5),p.ink,1)+circle(-7,2,4,p.paper,'none',0)+rect(6,0,12,6,wood,p.ink,.6);
 }
 if(id==='chapel'){
  let out=rect(-20,-10,40,30,stone,p.ink,1.4)+polygon([[-23,-10],[0,-26],[23,-10]],p.roof,p.ink,1.2)
   +rect(-8,-34,16,24,stone,p.ink,1.2)+polygon([[-10,-34],[0,-46],[10,-46]],p.roof,p.ink,1);
  return out+line([[0,-46],[0,-52]],stone,2.2)+line([[-4,-50],[4,-50]],stone,2.2)
   +`<path d="M-5 20 L-5 6 Q0 0 5 6 L5 20 Z" fill="${wood}" stroke="${p.ink}" stroke-width=".7"/>`;
 }
 if(id==='gatehouse'){
  let out=rect(-29,-16,58,32,stone,p.ink,1.5);
  for(const x of [-29,17])out+=rect(x,-24,12,48,mix(stone,p.ink,.14),p.ink,1.2)
   +[0,1,2].map(i=>rect(x+i*4.4,-27,3.2,4,stone,p.ink,.5)).join('');
  return out+`<path d="M-9 16 L-9 -2 Q0 -12 9 -2 L9 16 Z" fill="${dark}" stroke="${p.ink}" stroke-width="1"/>`
   +[0,1,2].map(i=>line([[-9+i*9,16],[-9+i*9,-6]],mix(dark,p.paper,.2),.7)).join('');
 }
 let s=roof('longhouse',p,style,variant);
 if(id==='temple')s+=rect(-10,-29,20,22,stone,p.ink,1.2)+rect(-6,-25,12,14,p.roof,p.ink)+circle(0,-18,3,p.paper,p.ink)+line([[0,17],[0,27]],p.ink,1.5);
 if(id==='hall')s+=rect(-12,17,24,12,stone,p.ink)+[-8,0,8].map(x=>circle(x,27,2,p.ink)).join('');
 return s;
}
export function artworkDefinitions(p,style='medieval',weight=1,assets=ASSETS){
 let body='';
 for(const asset of assets){for(let variant=0;variant<3;variant++){
  let art;
  if(['oak','birch','pine','palm','acacia','willow','poplar','cypress','deadtree','stump'].includes(asset.id))art=tree(asset.id,p,variant);
  else if(asset.category==='Buildings')art=roof(asset.id,p,style,variant);
  else if(asset.category==='Landmarks')art=landmark(asset.id,p,style,variant);
  else if(asset.category==='Fields'){
   art=fieldArtwork([[-31,-29],[25,-31],[31,-21],[29,28],[-24,31],[-31,19]],{asset:asset.id,angle:0,detailSeed:variant*7919+13},p);
  }else art=prop(asset.id,p,variant);
  body+=`<symbol id="cartovox-art-${asset.id}-${variant}" viewBox="-32 -32 64 64" overflow="visible">${art}</symbol>`;
 }}
 return `<defs>${body.replace(/stroke-width="([\d.]+)"/g,(_,value)=>`stroke-width="${n(Number(value)*weight)}"`)}</defs>`;
}
export function artworkUse(id,variant,matrix,prefix='cartovox-art'){return `<use href="#${prefix}-${id}-${((variant||0)%3+3)%3}" x="-32" y="-32" width="64" height="64" transform="matrix(${matrix.map(v=>Math.round(v*1e6)/1e6).join(' ')})"/>`;}

// Agricultural detail is placed in local metres, never stretched to a plot rectangle.
// A field can change outline/aspect ratio without changing its trees into ellipses.
export function fieldArtwork(points,props,p,detailLimit=180,prefix='cartovox-art'){
 const angle=Number.isFinite(props.angle)?props.angle:0,c=Det.cos(angle),s=Det.sin(angle);
 const origin=points[0],poly=points.map(([x,y])=>[(x-origin[0])*c+(y-origin[1])*s,-(x-origin[0])*s+(y-origin[1])*c]);
 const xs=poly.map(q=>q[0]),ys=poly.map(q=>q[1]),minX=Math.min(...xs),maxX=Math.max(...xs),minY=Math.min(...ys),maxY=Math.max(...ys),w=maxX-minX,h=maxY-minY;
 let seed=(props.detailSeed||1)>>>0;const rand=()=>{seed=(Math.imul(seed,1103515245)+12345)>>>0;return seed/4294967296;};
 const contains=([x,y])=>{let yes=false;for(let i=0,j=poly.length-1;i<poly.length;j=i++){const a=poly[i],b=poly[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])yes=!yes;}return yes;};
 const kind=props.asset||'grain';
 // Each crop gets its own soil tone; without this every plot reads as the same
 // pale rectangle and the countryside becomes wallpaper.
 const soil=props.fallow||kind==='fallow'?mix(p.road,p.paper,.34+rand()*.12)
  :kind==='orchard'?mix(p.land,p.ink,.08+rand()*.1)
  :kind==='vegetables'?mix(p.land,p.ink,.05+rand()*.2)
  :kind==='vineyard'?mix(p.land,p.roof,.18+rand()*.14)
  :kind==='flax'?mix(p.land,p.water,.2+rand()*.16)
  :mix(p.road,p.paper,.05+rand()*.35);
 let art=polygon(poly,soil,mix(p.land,p.ink,.18),.3);
 // Pasture: grass, with a scatter of tussocks rather than furrows.
 if(kind==='pasture'){let tufts='';const n=Math.min(90,Math.round(w*h/180));for(let i=0;i<n;i++){const x=minX+rand()*w,y=minY+rand()*h;if(contains([x,y]))tufts+=`M${(x-1.8).toFixed(1)} ${y.toFixed(1)}q.9 -2.2 1.8 0q.9 -2.2 1.8 0`;}
  return `<g data-field-style="pasture" transform="matrix(${[c,s,-s,c,origin[0],origin[1]].join(' ')})">${polygon(poly,mix(p.land,p.ink,.04+rand()*.05),mix(p.land,p.ink,.18),.3)}<path d="${tufts}" fill="none" stroke="${mix(p.land,p.ink,.34)}" stroke-width=".6"/></g>`;}
 if(kind==='orchard'&&w*h>40000){
  const id='cartovox-orchard-'+Math.abs(Math.trunc(origin[0]*137+origin[1]*71+(props.detailSeed||0))),trees=[];
  for(let row=0;row<2;row++)for(let col=0;col<2;col++){const angle=rand()*Math.PI*2,size=6+rand()*2,co=Det.cos(angle)*size/64,si=Det.sin(angle)*size/64;trees.push(`<g data-orchard-tree="true">${artworkUse('oak',(row+col)%3,[co,si,-si,co,5+col*12+rand()*2,5+row*12+rand()*2],prefix)}</g>`);}
  art+=`<defs><pattern id="${id}" patternUnits="userSpaceOnUse" width="24" height="24">${trees.join('')}</pattern></defs>`+polygon(poly,'url(#'+id+')','none',0);
  return `<g data-field-style="orchard" transform="matrix(${[c,s,-s,c,origin[0],origin[1]].join(' ')})">${art}</g>`;
 }

 const spacing=Math.max(kind==='orchard'?10:kind==='vineyard'?5:kind==='vegetables'?4:3,w/24,h/24,Math.sqrt(w*h/Math.max(1,detailLimit)));
 for(let y=minY+spacing*.65,row=0;y<maxY-spacing*.35;y+=spacing,row++){
  const crossings=[];for(let i=0;i<poly.length;i++){const a=poly[i],b=poly[(i+1)%poly.length];if((a[1]>y)!==(b[1]>y))crossings.push(a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]));}crossings.sort((a,b)=>a-b);
  for(let k=0;k+1<crossings.length;k+=2){const start=crossings[k]+1,end=crossings[k+1]-1;if(end<=start)continue;
   if(kind!=='orchard')art+=line([[start,y],[end,y]],mix(p.land,p.ink,kind==='grain'?.19:kind==='fallow'?.12:.3),Math.max(kind==='grain'?.4:.8,Math.min(4,w/180)));
   if(kind==='grain'||kind==='fallow'||props.fallow&&kind!=='orchard')continue;
   for(let x=minX+spacing*(row%2?.7:.5);x<end;x+=spacing){
    const px=x+(rand()-.5)*spacing*.2,py=y+(rand()-.5)*spacing*.17,radius=kind==='orchard'?2.6+rand()*1.2:1;
    if(px<start||![[px-radius-1,py-radius-1],[px+radius+1,py-radius-1],[px+radius+1,py+radius+1],[px-radius-1,py+radius+1]].every(contains))continue;
    if(kind==='orchard'){
     const rotation=rand()*Math.PI*2,scale=radius/28,co=Det.cos(rotation)*scale,si=Det.sin(rotation)*scale;
     art+=`<g data-orchard-tree="true">${artworkUse('oak',Math.floor(rand()*3),[co,si,-si,co,px,py],prefix)}</g>`;
    }else if(kind==='vineyard'){
     // Vines are trained on a row, so they read as short strokes rather than dots.
     art+=line([[px,py-1.4],[px,py+1.4]],mix(p.land,p.ink,.34+rand()*.12),.9);
    }else if(kind==='flax'){
     art+=circle(px,py,.5+rand()*.3,mix(p.water,p.land,.35+rand()*.2));
    }else art+=circle(px,py,.6+rand()*.4,mix(p.land,p.ink,.2+rand()*.15));
   }
  }
 }
 return `<g data-field-style="${['grain','vegetables','orchard','vineyard','flax','fallow'].includes(kind)?kind:'grain'}" transform="matrix(${[c,s,-s,c,origin[0],origin[1]].map(v=>Math.round(v*1e6)/1e6).join(' ')})">${art}</g>`;
}

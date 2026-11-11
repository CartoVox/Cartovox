/* SPDX-License-Identifier: MIT
 * Atlas settlement footprints grown from overlapping neighbourhood centres.
 * The perimeter emerges from the seeded growth front instead of a fixed oval.
 */
import * as Det from './cartovox-settlement-math.js';

const TAU=Math.PI*2;
const clamp=(value,min,max)=>Math.max(min,Math.min(max,value));
const angleDelta=(a,b)=>Det.atan2(Det.sin(a-b),Det.cos(a-b));

function plannedBoundary(radius,rng){
 const corners=[[-1.04,-.7],[-.9,-.86],[-.25,-.88],[.32,-.85],[.94,-.82],[1.08,-.62],[1.06,.08],[1.1,.65],[.91,.84],[.2,.87],[-.4,.84],[-.94,.8],[-1.08,.58],[-1.05,-.08]];
 return corners.map(([x,y],index)=>[(x+(rng()-.5)*(index%2?.035:.018))*radius,(y+(rng()-.5)*(index%2?.035:.018))*radius]);
}

function smoothNoise(rng,count,passes=2){
 let values=Array.from({length:count},()=>rng()*2-1);
 for(let pass=0;pass<passes;pass++)values=values.map((value,index)=>(values[(index-1+count)%count]+value*2+values[(index+1)%count])/4);
 const peak=Math.max(...values.map(Math.abs))||1;
 return values.map(value=>value/peak);
}

function rayCircleReach(angle,circle){
 const ux=Det.cos(angle),uy=Det.sin(angle),along=ux*circle.x+uy*circle.y;
 const discriminant=along*along-(circle.x*circle.x+circle.y*circle.y-circle.r*circle.r);
 if(discriminant<0)return 0;
 return Math.max(0,along+Math.sqrt(discriminant));
}

function addOrganicDistricts(clusters,radius,rng,count,spread=.58){
 const offset=rng()*TAU;
 for(let index=0;index<count;index++){
  const angle=offset+index/count*TAU+(rng()-.5)*TAU/count*.8,distance=radius*(.18+rng()*spread);
  clusters.push({x:Det.cos(angle)*distance,y:Det.sin(angle)*distance,r:radius*(.3+rng()*.28)});
 }
}

function districtGrowthFront(radius,shape,rng,{rotation=0,worldContext=null,waterSystem=null}={}){
 const clusters=[{x:0,y:0,r:radius*(shape==='round'?.94:shape==='twin'?.48:.6)}];
 if(shape==='round'){
  // A deliberately round enclosure still carries a slight built, polygonal edge.
 }else if(shape==='elongated'){
  const tilt=(rng()-.5)*.22;
  for(const [x,y,size] of [[-.68,-.04,.43],[-.32,.06,.48],[.12,-.05,.5],[.52,.08,.45],[.78,-.02,.34]])clusters.push({x:radius*x,y:radius*(y+tilt*x),r:radius*size});
 }else if(shape==='twin'){
  const axis=rng()*TAU,offset=radius*(.4+rng()*.12),skew=radius*(rng()-.5)*.18;
  for(const [side,size] of [[-1,.62+rng()*.1],[1,.57+rng()*.12]])clusters.push({x:Det.cos(axis)*offset*side-Det.sin(axis)*skew*side,y:Det.sin(axis)*offset*side+Det.cos(axis)*skew*side,r:radius*size});
  addOrganicDistricts(clusters,radius,rng,2,.25);
 }else if(shape==='waterside'){
  const bearing=Number(waterSystem?.bearingDeg),global=Number.isFinite(bearing)?(bearing-90)*Math.PI/180:rng()*TAU,water=global-rotation,dry=water+Math.PI,tangent=water+Math.PI/2;
  for(const [along,across,size] of [[-.52,.05,.43],[-.18,.12,.52],[.18,.2,.49],[.52,.08,.4]])clusters.push({x:Det.cos(tangent)*radius*along+Det.cos(dry)*radius*across,y:Det.sin(tangent)*radius*along+Det.sin(dry)*radius*across,r:radius*size});
  clusters.push({x:Det.cos(dry)*radius*.5,y:Det.sin(dry)*radius*.5,r:radius*.42});
 }else if(shape==='hillside'){
  const uphillGlobal=Number(worldContext?.evidence?.uphill_angle_rad),uphill=(Number.isFinite(uphillGlobal)?uphillGlobal:rng()*TAU)-rotation,contour=uphill+Math.PI/2,downhill=uphill+Math.PI;
  for(const [along,drop,size] of [[-.64,.03,.38],[-.3,.08,.47],[.08,.12,.5],[.44,.18,.42],[.7,.1,.31]])clusters.push({x:Det.cos(contour)*radius*along+Det.cos(downhill)*radius*drop,y:Det.sin(contour)*radius*along+Det.sin(downhill)*radius*drop,r:radius*size});
 }else addOrganicDistricts(clusters,radius,rng,shape==='clustered'?7:6,shape==='clustered'?.7:.52);

 const count=shape==='round'?36:48,noise=smoothNoise(rng,count,shape==='clustered'?1:2),strength=shape==='round'?.018:shape==='clustered'?.085:.055;
 let reaches=Array.from({length:count},(_,index)=>{
  const angle=index/count*TAU;
  return Math.max(...clusters.map(cluster=>rayCircleReach(angle,cluster)))*(1+noise[index]*strength);
 });
 const mean=reaches.reduce((sum,value)=>sum+value,0)/count,normalise=radius/(mean||radius);
 reaches=reaches.map(value=>clamp(value*normalise,radius*.5,radius*1.62));
 return reaches.map((reach,index)=>{const angle=index/count*TAU;return [Det.cos(angle)*reach,Det.sin(angle)*reach];});
}

export function chooseSettlementShape(recipe,layout,rng){
 if(recipe.shape&&recipe.shape!=='auto')return recipe.shape;
 const evidence=recipe.worldContext?.evidence||{},rough=Number(evidence.regional_relief_m)||0,water=recipe.waterSystem?.surface;
 const choices=['organic','organic','clustered','clustered','elongated','twin'];
 if(rough>220)choices.push('hillside','hillside','elongated');
 if(water&&water!=='none')choices.push('waterside','waterside','waterside');
 if(layout==='roadside')choices.push('elongated','hillside');
 if(layout==='radial')choices.push('clustered','organic');
 return choices[Math.floor(rng()*choices.length)];
}

export function settlementBoundary(radius,shape,rng,context={}){
 if(shape==='rectangular')return plannedBoundary(radius,rng);
 return districtGrowthFront(radius,shape,rng,context);
}

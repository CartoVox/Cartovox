/* SPDX-License-Identifier: MIT
 * CB1. Divide service counts once, before the workers diverge. Allocate the
 * actual premises only after the town's streets, castle and lots are final. */
import './cartovox-city-uses.js';
import {ensurePeople} from './cartovox-city-plots.js';
import {goodsTrades} from './cartovox-settlement-blocks.js';
import {hash32} from './cartovox-settlement-rng.js';
import {distToSegment} from './cartovox-settlement-geom.js';

const api=globalThis.CartoVoxCityUses;
// Synchronous worker vocabulary. test_city_purposes checks this projection of
// city-uses.json. The full catalogue, including translations, loads on demand.
export const purposes='house tenement cottage townhouse manor hovel workshop shop inn tavern bathhouse market_hall stall warehouse granary barn town_hall guildhall watch_house customs_house mint school hospital prison courthouse temple church chapel shrine abbey cathedral barracks keep tower gatehouse armoury stable mill works tannery dyeworks ropewalk shipyard farmhouse ruin empty landmark'.split(' ');
export const trades=['',...'smith farrier tanner dyer fuller weaver tailor cobbler cooper carpenter mason potter baker brewer butcher chandler apothecary jeweller glazier wheelwright ropemaker shipwright fishmonger grocer money_changer scribe bookbinder'.split(' ')];
// Primary forms for whole precincts. Ordinary homes keep the local
// street form. These families, like the enum order, mirror city-uses.json.
export const families={
 barracks:['U','hip'],school:['T','hip'],town_hall:['T','hip'],guildhall:['U','hip'],
 warehouse:['long','gable'],works:['long','gable'],tannery:['L','gable'],market_hall:['long','hip'],
};
const precincts={barracks:'barracks',university:'school',civic:'town_hall',guild:'guildhall',warehouse:'warehouse',
 industry:'works',tannery:'tannery',market:'market_hall'};
export function programWards(wards){
 for(const [ward,use] of Object.entries(precincts))wards[ward].family=families[use];
}

const codes=words=>Object.fromEntries(words.map((word,i)=>[word,i]));
const U=codes(purposes),T=codes(trades);
const metals=new Set(['iron','copper','tin','bronze','steel','lead','zinc']);
const services=['inns','smiths','temples','shrines','healers','guilds'];

// Match Python round(), including exact halves, in town_services._count.
function count(n,per,min){
 const q=Math.floor(n/per),r=n-q*per;
 return Math.max(min,q+Number(2*r>per||2*r===per&&q%2===1));
}
export function serviceCounts(recipe){
 const s=recipe.settlement||{},n=s.population||0,roster=recipe.worldContext?.town_roster;
 const totals={inns:count(n,api.PEOPLE_PER_INN,1)+Number(!!s.port)+Number(!!s.capital)+Number(!!s.trade),
  smiths:count(n,api.PEOPLE_PER_SMITH,Number(n>=100))+Number(!!s.goods?.some(g=>metals.has(g))),
  temples:count(n,api.PEOPLE_PER_TEMPLE,Number(n>=2000||!!s.capital)),shrines:count(n,api.PEOPLE_PER_SHRINE,1),
  healers:count(n,api.PEOPLE_PER_HEALER,Number(n>=300)),guilds:n>=3000?Math.min(8,new Set(s.goods||[]).size):0};
 if(Array.isArray(roster?.services)){
  for(const name of services)totals[name]=0;
  for(const r of roster.services)if(services.includes(r.kind))totals[r.kind]+=r.count;
 }
 if(s.faith==='none')totals.temples=totals.shrines=0;
 if(s.faith==='few')totals.temples=Math.min(totals.temples,1);
 return totals;
}

function distance2(p,q){return (p[0]-q[0])**2+(p[1]-q[1])**2;}
export function apportionServices(districts,{recipe,market,gates,flow}){
 const totals=serviceCounts(recipe);
 const inhabited=districts.filter(s=>!s.shanty&&s.people>0&&!['park','green','cemetery','farm','square'].includes(s.type));
 if(!inhabited.length)return;
 for(const d of inhabited){
  const nearby=gates.filter(p=>distance2(d.centre,p)<600**2).sort((a,b)=>distance2(d.centre,a)-distance2(d.centre,b)).slice(0,4);
  d.premises={market,gates:nearby,flow,counts:{}};
 }
 for(const key of services){
  // The planner already assigns the forge quarters to the streets
  // inside the gates. A change elsewhere must not move their smiths.
  const forges=key==='smiths'?inhabited.flatMap(d=>(d.trades||[]).filter(t=>t.trade==='smithy').map(()=>d)):[];
  const gateShare=forges.length?Math.min(totals[key],forges.length*5):0;
  const weight=inhabited.map(d=>{
   if(key==='guilds')return 1/(100+distance2(d.centre,market));
   const favoured=key==='temples'?d.type==='temple':key==='smiths'?d.type==='craft':
    key==='inns'?d.type==='market'||d.premises.gates.length:false;
   return (d.people-(d.people_extra||0))*(favoured?3:1);
  });
  const total=weight.reduce((a,b)=>a+b,0);
  if(!total)continue;
  let left=totals[key]-gateShare;
  const order=inhabited.map((d,i)=>{
   const exact=(totals[key]-gateShare)*weight[i]/total;
   const n=Math.floor(exact);
   d.premises.counts[key]=n;left-=n;
   return {d,rem:exact-n,i};
  }).sort((a,b)=>b.rem-a.rem||a.i-b.i);
  for(let i=0;i<gateShare;i++)forges[i%forges.length].premises.counts[key]++;
  for(let i=0;i<left;i++)order[i].d.premises.counts[key]++;
 }
}

// Prefix sums of edge cross-products in the same order as buildingPlace.
// Use frame metres before multiplication. Quantising chunk-local centres
// would change the hash when the town is cut into wards.
function centre(b,i,origin,p){
 let a=0,x=0,y=0;
 const c=b.coords,end=2*b.offsets[i+1];
 for(let k=b.offsets[i]*2,j=end-2;k<end;j=k,k+=2){
  const u=c[j]+origin[0],v=c[j+1]+origin[1],w=c[k]+origin[0],z=c[k+1]+origin[1],f=u*z-w*v;
  a+=f;x+=(u+w)*f;y+=(v+z)*f;
 }
 p[0]=x/(3*a);p[1]=y/(3*a);
 return Math.abs(a)/2;
}

const crafts={grain:'baker',wheat:'baker',barley:'brewer',beer:'brewer',wool:'weaver',linen:'weaver',
 cloth:'tailor',textiles:'tailor',flax:'weaver',cotton:'weaver',hemp_rope:'ropemaker',paper:'bookbinder',gold:'jeweller',silver:'jeweller',lumber:'carpenter',livestock:'butcher',hides:'cobbler',leather:'cobbler',wood:'carpenter',timber:'carpenter',
 stone:'mason',clay:'potter',wine:'cooper',meat:'butcher',cattle:'butcher',wax:'chandler'};
const common=['baker','butcher','carpenter','weaver','brewer','tailor','mason','cooper','cobbler','potter','chandler'];
const priority={inn:'inns',temple:'temples',shrine:'shrines',hospital:'healers',guildhall:'guilds'};
const fixed={barn:'barn',mill:'mill',stall:'stall',gatehouse:'gatehouse',keep:'keep',tower:'tower',
 abbey:'abbey',chapel:'chapel',barracks:'barracks',stable:'stable',granary:'granary',forge:'armoury',
 kitchen:'landmark',warehouse:'warehouse',wall:'landmark',gate:'gatehouse'};
function nearWater(at,rings){
 let best=Infinity;
 for(const r of rings)for(let i=0,j=r.length-1;i<r.length;j=i++)best=Math.min(best,distToSegment(at,r[j],r[i]));
 return best;
}

function context(spec,town,streets,water){
 if(spec.boundary)return spec.premises||{counts:{},gates:[],market:[0,0]};
 const gates=streets.filter(s=>s.role==='approach').map(s=>{
  const a=s.points[0],z=s.points.at(-1);
  return distance2(a,[0,0])<distance2(z,[0,0])?a:z;
 });
 const river=town.site?.bodies?.find(w=>w.kind==='river')?.centre?.map(q=>q.p)||
  water.find(w=>w.kind==='river')?.centreline;
 const flow=river?.length?[river.at(-1)[0]-river[0][0],river.at(-1)[1]-river[0][1]]:null;
 const market=town.blocks.find(b=>b.ward==='market')?.centroid||[0,0];
 return {counts:serviceCounts(spec.recipe),gates,market,flow};
}

// Each role has 256 suitability bins. No per-premises objects or whole-city
// sort, even for a metropolis. A better frontage wins, ties use plan order.
function reserve(n,want,scores,available,place){
 if(!want)return;
 const heads=new Int32Array(256),next=new Int32Array(n);
 for(let i=n-1;i>=0;i--)if(available[i]){
  const k=scores[i];
  next[i]=heads[k];heads[k]=i+1;
 }
 for(let k=255;k>=0&&want;k--)for(let j=heads[k];j&&want;j=next[j-1]){
  available[j-1]=0;place(j-1);want--;
 }
}

export function assignUses(c,{spec,town,streets,water=[],people}){
 const b=c.buildings,n=b.count;
 if(!n)return;
 const s=spec.recipe?.settlement||{},ctx=context(spec,town,streets,water);
 const {gates,market,flow}=ctx,counts={...ctx.counts},faith=s.faith||'auto';
 const wet=spec.water||water.map(w=>w.ring||w.polygon).filter(Array.isArray);
 const pool=common.slice(),wetTrades=goodsTrades(s.goods).tannery!==-Infinity;
 for(const good of s.goods||[])if(Object.hasOwn(crafts,good))pool.push(...Array(6).fill(crafts[good]));
 const use=new Uint8Array(n),trade=new Uint8Array(n),flags=new Uint8Array(n),anchors=new Uint32Array(n);
 const available=new Uint8Array(n),rank=services.map(()=>new Uint8Array(n));
 const kinds=c.enums['buildings.kind'],p=[0,0];
 const lots=town.lots,blocks=town.blocks;
 // A race or a narrow stream can turn a mill wheel. A quay on a
 // lake or at sea cannot. Test only blocks with a plausible bank.
 const races=spec.boundary?(spec.streams||[]).map(i=>wet[i]):
  water.filter(w=>w.kind==='river'||w.kind==='canal').map(w=>w.polygon||w.ring).filter(Boolean);
 let mill=-1,closest=38,hasMill=false,displaced=0;
 const shore=new Float64Array(blocks.length);shore.fill(-1);
 const riparian=new Float64Array(blocks.length);riparian.fill(-1);
 const locks=new Map((spec.locked?.buildings||[]).map(row=>[row.serial,row.extra]));
 ensurePeople(c,people);
 const inhabitants=c.extra.find(([name])=>name==='buildings.people')[2];
 for(let i=0;i<n;i++){
  const area=centre(b,i,c.origin,p);
  const anchor=anchors[i]=api.anchor(p),seed=hash32(anchor^spec.seed);
  const l=b.lot[i],lot=lots[l],j=c.lots.block[l],block=blocks[j],ward=block?.ward;
  const kind=kinds[b.kind[i]],front=lot?.frontage?.street,cls=front?.cls||0;
  const lock=locks.get(b.serial[i]);
  if(lock?.some(([name])=>name==='buildings.use')){
   for(const [name,,values,table] of lock){
    if(name==='buildings.use')use[i]=U[table[values[0]]];
    if(name==='buildings.trade')trade[i]=T[table[values[0]]];
    if(name==='buildings.use_flags')flags[i]=values[0];
   }
   const key=trade[i]===T.smith?'smiths':priority[purposes[use[i]]];
   if(key&&counts[key])counts[key]--;
   continue;
  }
  if(kind==='mill')hasMill=true;
  if(Object.hasOwn(fixed,kind)){use[i]=U[fixed[kind]];continue;}
  if(kind==='hall'&&!block){use[i]=U.market_hall;continue;}
  if(kind==='church'&&faith==='none'){use[i]=U.church;continue;} // explicit landmark
  const near=distance2(p,market)<10000;
  let gate=Infinity;
  for(let k=0;k<gates.length;k++)gate=Math.min(gate,distance2(p,gates[k]));
  const road=Math.min(6,cls)*9,byGate=gate<10000?80:gate<40000?45:0;
  const wealthy=block?.wealth??(ward==='estate'||ward==='gentry' ? .75 : ward==='slum' ? .22 : .5);
  const rich=wealthy>.57,poor=wealthy<.44,edge=block?.dCore>.8||spec.type==='farm';
  const draw=seed%100,bonus=(seed>>>12)%17;
  const frontage=!!front,quay=front?.role==='quay'||ward==='docks';
  const church=kind==='church',hall=kind==='hall';
  if(races.length&&block&&kind==='house'){
   if(riparian[j]<0)riparian[j]=nearWater(block.centroid,races);
   if(riparian[j]<75){
    const d=nearWater(p,races);
    if(d<closest){mill=i;closest=d;}
   }
  }
  available[i]=1;
  rank[0][i]=kind==='inn'?255:church?0:road+byGate+(near?62:0)+(area>85?24:0)+bonus;
  rank[1][i]=church?0:road+byGate+(ward==='smithy'?98:0)+bonus;
  rank[2][i]=church?255:(ward==='temple'?100:0)+(area>220?65:0)+(near?40:0)+bonus;
  rank[3][i]=road+(near?30:0)+bonus;
  rank[4][i]=road+(near?65:0)+(rich?25:0)+bonus;
  rank[5][i]=ward==='guild'?255:hall?220:road+(near?60:0)+(rich?30:0)+bonus;
  let role=U.house,job=0;
  if(church)role=U.church;
  else if(hall)role=ward==='university'?U.school:ward==='barracks'?U.barracks:near?U.town_hall:U.courthouse;
  else if(kind==='inn')role=U.tavern;
  else if(ward==='market')role=U.market_hall;
  else if(ward==='farm'||ward==='toft')role=U.farmhouse;
  else if(ward==='manor'||ward==='estate')role=U.manor;
  else if(ward==='shambles'){role=U.workshop;job=T.butcher;}
  else if(ward==='smithy'||byGate&&cls>=4&&draw<9){role=U.workshop;job=T.farrier;}
  else if(quay)role=draw<85?U.warehouse:U.customs_house;
  else if(ward==='tannery'||ward==='industry'||kind==='works'){
   if(block&&shore[j]<0)shore[j]=nearWater(block.centroid,wet);
   const down=!flow||(p[0]-market[0])*flow[0]+(p[1]-market[1])*flow[1]>=0;
   if(wetTrades&&down&&shore[j]<110){
    role=draw<65?U.tannery:U.dyeworks;job=role===U.tannery?T.tanner:T.dyer;
   }else role=U.works;
  }else if(ward==='craft'||frontage&&draw<(cls>=4||near?51:14)){
   role=ward==='craft'||draw%3===0?U.workshop:U.shop;
   job=T[pool[(seed>>>8)%pool.length]];
  }else if(!inhabitants[i]&&poor&&draw<30)role=spec.era>1?U.empty:U.ruin;
  else if(edge&&draw<36)role=area>140?U.farmhouse:!frontage?U.barn:U.cottage;
  else if(poor)role=draw<50?U.hovel:U.tenement;
  else if(rich||ward==='townhouse')role=U.townhouse;
  else if(b.storeys[i]>=3)role=U.tenement;
  use[i]=role;trade[i]=job;
  if(area>75&&(seed&256))flags[i]|=2;
 }
 if(!hasMill&&mill>=0){use[mill]=U.mill;trade[mill]=0;available[mill]=0;}
 const roles=[U.inn,U.workshop,U.temple,U.shrine,U.hospital,U.guildhall];
 for(const k of [2,0,1,5,4,3])reserve(n,counts[services[k]],rank[k],available,i=>{
  use[i]=roles[k];trade[i]=k===1?T.smith:k===4?T.apothecary:0;
 });
 for(let i=0;i<n;i++){
  if(use[i]===U.empty||use[i]===U.ruin)flags[i]|=8;
  if((flags[i]&8)||use[i]===U.barn){
   displaced+=inhabitants[i];inhabitants[i]=0;
  }
 }
 // Leave the quarter's population unchanged when a dwelling stands empty.
 for(let i=0;displaced&&i<n;i++)if(inhabitants[i]&&inhabitants[i]<65535){
  const add=Math.min(displaced,65535-inhabitants[i],Math.max(1,Math.ceil(displaced/(n-i))));
  inhabitants[i]+=add;displaced-=add;
 }
 if(displaced)for(let i=0;displaced&&i<n;i++)if(!(flags[i]&8)&&use[i]!==U.barn){
  const add=Math.min(displaced,65535-inhabitants[i]);
  inhabitants[i]+=add;displaced-=add;
 }
 c.enums['buildings.use']=purposes;
 c.enums['buildings.trade']=trades;
 c.extra.push(['buildings.use','u8',use],['buildings.trade','u8',trade],['buildings.anchor','u32',anchors],['buildings.use_flags','u8',flags]);
}

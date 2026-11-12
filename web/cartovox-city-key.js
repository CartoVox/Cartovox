/* SPDX-License-Identifier: MIT
 * CartoVox city key (Delta V16): what the printed city key and street directory list.
 *
 * A printed plan of a town is read with a key: the numbered places, the quarters and
 * what is made in them, and an index of its streets with a square on the plan for each
 * ("High Street ... C4, D4"). The squares are a lettered and numbered grid laid over the
 * printed area, columns A, B, C from the west and rows 1, 2, 3 from the north, of a
 * round number of metres.
 *
 * Runs wherever the tiles do: the tile workers answer 'key' with cityKey(view, area).
 * The page lays the lists out and translates their words (city-key-sheet.js).
 */
import {cityPlaces} from './cartovox-city-places.js';
import {streetChains,districtNames,placeholderName,streetPlaceholders} from './cartovox-city-labels.js';
import {TRADES} from './cartovox-settlement-blocks.js';

/* Wards a district's key names as what is made or done there, beside the trades' quarters. */
const KEY_WARDS=[...TRADES,'craft','docks','warehouse','industry','university','market','civic','temple'];
/* Street classes the directory lists by their map names even where no name was given. */
const LISTED_CLASSES=new Set(['royal','main','town']);
/* The shortest street the directory lists, metres. */
const SHORTEST_M=40;

/** A column's letters: A … Z, then AA, AB … */
export function columnLetters(k){
 let out='',n=k+1;
 while(n>0){const r=(n-1)%26;out=String.fromCharCode(65+r)+out;n=Math.floor((n-1)/26);}
 return out;
}

/**
 * The reference grid over `area` [x0, y0, x1, y1] (frame metres): square cells of a round
 * size, about ten across the longer side. Returns {area, cell, cols, rows}.
 */
export function referenceGrid(area,across=10){
 const side=Math.max(area[2]-area[0],area[3]-area[1],1);
 const target=side/across,p=10**Math.floor(Math.log10(target));
 let cell=p;
 for(const m of [1,2,2.5,5,10])if(m*p<=target*1.25)cell=m*p;
 return {area:[...area],cell,cols:Math.max(1,Math.ceil((area[2]-area[0])/cell-1e-9)),rows:Math.max(1,Math.ceil((area[3]-area[1])/cell-1e-9))};
}

/** The square a point stands in ('C4'), or null off the grid. */
export function gridRef(grid,p){
 const c=Math.floor((p[0]-grid.area[0])/grid.cell),r=Math.floor((p[1]-grid.area[1])/grid.cell);
 if(c<0||r<0||c>=grid.cols||r>=grid.rows)return null;
 return columnLetters(c)+(r+1);
}

/* Sort grid references in reading order: by column letters, then row number. */
function refOrder(a,b){
 const [,ca,ra]=a.match(/^([A-Z]+)(\d+)$/),[,cb,rb]=b.match(/^([A-Z]+)(\d+)$/);
 return ca.length-cb.length||(ca<cb?-1:ca>cb?1:0)||Number(ra)-Number(rb);
}

/* The squares a line passes through, sampled every quarter of a square. */
function lineRefs(grid,points,into){
 const step=grid.cell/4;
 for(let k=1;k<points.length;k++){
  const a=points[k-1],b=points[k],n=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/step));
  for(let j=0;j<=n;j++){const ref=gridRef(grid,[a[0]+(b[0]-a[0])*j/n,a[1]+(b[1]-a[1])*j/n]);if(ref)into.add(ref);}
 }
}

const lengthOf=points=>{let l=0;for(let k=1;k<points.length;k++)l+=Math.hypot(points[k][0]-points[k-1][0],points[k][1]-points[k-1][1]);return l;};

/**
 * The street directory: every named street in the area, by name, with the squares it
 * passes through. A street is named as the map's labels name it (names.json, else the
 * same placeholder); lanes are listed only where a name was given. Pieces of one name
 * are one entry. Returns [{name, refs: ['B3', …], length_m}], in alphabetical order.
 */
export function streetDirectory(view,grid){
 const names=view.names||{},byName=new Map();
 for(const v of view.chunks.values()){
  // The labels' own chains, from the labels' cache (cartovox-city-labels.js placeLabels).
  const art=view.labelCache||(view.labelCache={}),k='c:'+v.chunk.district;
  const chains=art[k]||(art[k]=streetChains(v));
  for(const c of chains){
   const given=c.ids.map(id=>names[id]).find(n=>typeof n==='string'&&n.trim());
   if(!given&&!LISTED_CLASSES.has(c.cls))continue;
   const length=lengthOf(c.points);
   if(length<SHORTEST_M)continue;
   const name=(given||streetPlaceholders(view)[c.ids[0]]||placeholderName('street',c.ids[0],c.cls)).trim().slice(0,80);
   const refs=new Set();
   lineRefs(grid,c.points,refs);
   if(!refs.size)continue;
   const key=name.toLowerCase();
   const entry=byName.get(key)||byName.set(key,{name,refs:new Set(),length_m:0}).get(key);
   for(const r of refs)entry.refs.add(r);
   entry.length_m+=length;
  }
 }
 return [...byName.values()].map(e=>({name:e.name,refs:[...e.refs].sort(refOrder),length_m:Math.round(e.length_m)}))
  .sort((a,b)=>a.name.localeCompare(b.name,'en',{sensitivity:'base'})||(a.name<b.name?-1:1));
}

/**
 * The districts, largest first: {id, name, type, era, people, ref, wards: {ward: blocks}},
 * where `wards` counts the blocks of each trade's and each working ward's ground.
 */
export function districtKey(view,grid){
 const header=view.header,names=districtNames(header,view.names||{},view.field),out=[];
 for(const d of header.plan.districts){
  if(!d.type||d.type==='network')continue;
  const v=view.chunks.get(d.id),wards={};
  if(v){
   const chunk=v.chunk,list=chunk.enums['blocks.ward']||[],bl=chunk.blocks;
   for(let i=0;i<bl.count;i++){const w=list[bl.ward[i]];if(KEY_WARDS.includes(w))wards[w]=(wards[w]||0)+1;}
  }
  const ring=Array.isArray(d.boundary)&&d.boundary.length>=3?d.boundary:null;
  const at=ring?[ring.reduce((s,p)=>s+p[0],0)/ring.length,ring.reduce((s,p)=>s+p[1],0)/ring.length]
   :Array.isArray(d.bbox)?[(d.bbox[0]+d.bbox[2])/2,(d.bbox[1]+d.bbox[3])/2]:null;
  out.push({id:d.id,name:names[d.id]||header.name,type:d.type,...(d.place?{place:d.place}:{}),era:d.era??null,people:Math.round(d.people||0),
   area_m2:Number.isFinite(d.area_m2)?Math.round(d.area_m2):null,ref:at?gridRef(grid,at):null,wards});
 }
 out.sort((a,b)=>(b.area_m2??0)-(a.area_m2??0)||b.people-a.people||(a.id<b.id?-1:1));
 return out;
}

/**
 * Everything the printed key lists for `area` (the whole sheet when null): {grid, places:
 * [{n, id, kind, name, ref}], districts, streets}.
 */
export function cityKey(view,area=null){
 const [ex,ey,ew,eh]=view.header.frame.extent,box=area||[ex,ey,ex+ew,ey+eh];
 const grid=referenceGrid(box);
 const places=cityPlaces(view,{area:box}).map(({ring,area:_a,...p})=>({...p,ref:gridRef(grid,[p.x,p.y])}));
 return {grid,places,districts:districtKey(view,grid),streets:streetDirectory(view,grid)};
}

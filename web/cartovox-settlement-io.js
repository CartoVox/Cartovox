/* SPDX-License-Identifier: MIT. Native CartoVox settlement file and URL codecs. */
import {VERSION,validateRecipe,renderScene} from './cartovox-settlement.js';
const uiText=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
const utf8=new TextEncoder();
async function readBounded(stream,limit){const reader=stream.getReader(),parts=[];let size=0;try{for(;;){const {value,done}=await reader.read();if(done)break;size+=value.length;if(size>limit)throw Error(uiText('Decoded input exceeds its size allowance.'));parts.push(value);}}finally{await reader.cancel();}const bytes=new Uint8Array(size);let at=0;for(const part of parts){bytes.set(part,at);at+=part.length;}return bytes;}
function to64(bytes){let text='';for(let i=0;i<bytes.length;i+=16384)text+=String.fromCharCode(...bytes.subarray(i,i+16384));return btoa(text).replaceAll('+','-').replaceAll('/','_').replace(/=+$/,'');}
function from64(text){if(!/^[\w-]+$/.test(text)||text.length>12*1024*1024)throw Error(uiText('Malformed or oversized encoded recipe.'));return Uint8Array.from(atob(text.replaceAll('-','+').replaceAll('_','/')),c=>c.charCodeAt(0));}
async function decode(text){const stream=new Blob([from64(text)]).stream().pipeThrough(new DecompressionStream('gzip'));return JSON.parse(new TextDecoder().decode(await readBounded(stream,8*1024*1024)));}
export async function recipeUrl(recipe,base){validateRecipe(recipe);const compressed=await new Response(new Blob([JSON.stringify({cartovox:1,recipe})]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();const url=new URL(base||'http://127.0.0.1/city-builder.html');url.search='';url.hash='cartovox='+to64(new Uint8Array(compressed));return url.href;}
export async function readRecipeUrl(value){
 if(typeof value!=='string'||!value.trim())throw Error(uiText('Paste a compatible settlement URL.'));
 const url=new URL(value),fragment=new URLSearchParams(url.hash.slice(1)),query=url.searchParams;
 if(fragment.has('cartovox')){const data=await decode(fragment.get('cartovox'));if(data.cartovox!==1)throw Error(uiText('Unsupported recipe-link version.'));return validateRecipe(data.recipe);}
 throw Error(uiText('Use a CartoVox recipe link containing a cartovox fragment.'));
}

export function tileInfo(source){const values=source.svg.match(/\bviewBox="([^"]+)"/)?.[1].trim().split(/\s+/).map(Number);if(!values||values.length!==4||!values.every(Number.isFinite)||values[2]<=0||values[3]<=0)throw Error(uiText('The drawing needs a valid viewBox.'));const [x,y,w,h]=values,size=Math.max(w,h);return {x:x-(size-w)/2,y:y-(size-h)/2,width:size,height:size,metersPerUnit:source.geojson.metadata.coordinate_units==='metres'?1:null};}
export function tile(source,z,x,y,scene){
 if(![z,x,y].every(Number.isInteger)||z<0||z>12||x<0||y<0||x>=2**z||y>=2**z)throw Error(uiText('Tile coordinates must fit the selected zoom, column and row.'));
 const info=tileInfo(source),edge=info.width/2**z,bounds=[info.x+x*edge,info.y+y*edge,edge,edge];
 let drawing=source.svg;
 if(scene&&z>0){
  const [left,top,w,h]=bounds;
  // A tile regenerates local artwork from the saved ground geometry. It no longer
  // merely magnifies the simplified roofs of the whole-city drawing.
  const features=scene.features.filter(f=>{
   const pts=f.geometry.type==='Polygon'?f.geometry.coordinates[0]:f.geometry.coordinates;
   let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
   for(const [x,y] of pts){x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);}
   return x1>=left-120&&x0<=left+w+120&&y1>=top-120&&y0<=top+h+120;
  });
  drawing=renderScene({...scene,features},{detailViewport:bounds});
 }
 let svg=drawing.replace(/\bviewBox="[^"]*"/,`viewBox="${bounds.join(' ')}"`);
 svg=svg.replace(/^<svg\b[^>]*>/,root=>root.replace(/\bwidth="[^"]*"/,'width="512"').replace(/\bheight="[^"]*"/,'height="512"'));
 return {svg,info};
}
function tarMember(name,body){const content=utf8.encode(body),header=new Uint8Array(512),write=(at,text)=>header.set(utf8.encode(text),at);write(0,name);write(100,'0000644');write(108,'0000000');write(116,'0000000');write(124,content.length.toString(8).padStart(11,'0'));write(136,'00000000000');write(148,'        ');write(156,'0');write(257,'ustar');write(263,'00');write(148,header.reduce((a,b)=>a+b,0).toString(8).padStart(6,'0')+'\0 ');return [header,content,new Uint8Array((512-content.length%512)%512)];}
export async function pyramid(source,zoom,scene){if(!Number.isInteger(zoom)||zoom<0||zoom>6)throw Error(uiText('Pyramid zoom must be 0–6.'));const count=(4**(zoom+1)-1)/3;if(!scene&&utf8.encode(source.svg).length*count>256*1024*1024)throw Error(uiText('This package exceeds 256 MiB before compression. Reduce zoom.'));const tiles=[];for(let z=0;z<=zoom;z++)for(let x=0;x<2**z;x++)for(let y=0;y<2**z;y++)tiles.push({z,x,y});
 async function* members(){let bytes=0;yield* tarMember('manifest.json',JSON.stringify({version:1,engineVersion:VERSION,info:tileInfo(source),count,tiles}));for(const t of tiles){const member=tarMember(`${t.z}/${t.x}/${t.y}.svg`,tile(source,t.z,t.x,t.y,scene).svg);bytes+=member.reduce((sum,part)=>sum+part.length,0);if(bytes>256*1024*1024-1024)throw Error(uiText('This package exceeds 256 MiB before compression. Reduce zoom.'));yield* member;}yield new Uint8Array(1024);}
 const items=members(),stream=new ReadableStream({async pull(controller){const next=await items.next();if(next.done)controller.close();else controller.enqueue(next.value);}});
 return {archive:await new Response(stream.pipeThrough(new CompressionStream('gzip'))).arrayBuffer(),count};
}

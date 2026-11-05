/* SPDX-License-Identifier: MIT
 * CartoVox city image files (Delta V15): a PNG written a band of rows at a time, so a
 * print far past the browser's canvas limit never has to sit in memory whole, and a
 * stored zip for a poster cut into tiles.
 *
 * Compression is the platform's own deflate (CompressionStream), which every engine the
 * app runs on and Node both have; nothing is vendored.
 */

const CRC=(()=>{const t=new Uint32Array(256);for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=c&1?0xedb88320^(c>>>1):c>>>1;t[n]=c>>>0;}return t;})();
export function crc32(bytes,crc=0){
 crc=~crc>>>0;
 for(let i=0;i<bytes.length;i++)crc=CRC[(crc^bytes[i])&255]^(crc>>>8);
 return ~crc>>>0;
}

function chunk(type,data){
 const out=new Uint8Array(12+data.length),view=new DataView(out.buffer);
 view.setUint32(0,data.length);
 for(let i=0;i<4;i++)out[4+i]=type.charCodeAt(i);
 out.set(data,8);
 view.setUint32(8+data.length,crc32(out.subarray(4,8+data.length)));
 return out;
}

const SIGNATURE=Uint8Array.of(137,80,78,71,13,10,26,10);

/**
 * A PNG writer: writeRows(rgba, rows) takes whole rows of RGBA bytes, top to bottom;
 * finish() resolves to the file as a list of byte arrays (for a Blob, or to join).
 * Options: {dpi} records the print resolution (pHYs) for a page-sized export.
 */
export function pngWriter(width,height,{dpi=null}={}){
 if(!(width>0&&height>0&&width<=2**31-1&&height<=2**31-1))throw Error('A PNG is 1 to 2,147,483,647 pixels a side.');
 const parts=[SIGNATURE];
 const ihdr=new Uint8Array(13),v=new DataView(ihdr.buffer);
 v.setUint32(0,width);v.setUint32(4,height);ihdr[8]=8;ihdr[9]=6;ihdr[10]=0;ihdr[11]=0;ihdr[12]=0;
 parts.push(chunk('IHDR',ihdr));
 if(dpi){
  const p=new Uint8Array(9),pv=new DataView(p.buffer),ppm=Math.round(dpi/.0254);
  pv.setUint32(0,ppm);pv.setUint32(4,ppm);p[8]=1;
  parts.push(chunk('pHYs',p));
 }
 const stream=new CompressionStream('deflate'),writer=stream.writable.getWriter();
 const reading=(async()=>{
  const reader=stream.readable.getReader();
  for(;;){const {value,done}=await reader.read();if(done)break;if(value.length)parts.push(chunk('IDAT',value));}
 })();
 let written=0;
 return {
  async writeRows(rgba,rows){
   const stride=width*4,band=new Uint8Array(rows*(stride+1));
   for(let r=0;r<rows;r++){band[r*(stride+1)]=0;band.set(rgba.subarray(r*stride,(r+1)*stride),r*(stride+1)+1);}
   written+=rows;
   await writer.write(band);
  },
  async finish(){
   if(written!==height)throw Error(`The image has ${written} of ${height} rows.`);
   await writer.close();
   await reading;
   parts.push(chunk('IEND',new Uint8Array(0)));
   return parts;
  },
 };
}

/** A whole small RGBA image as PNG bytes. */
export async function encodePng(width,height,rgba,options){
 const w=pngWriter(width,height,options);
 await w.writeRows(rgba instanceof Uint8Array?rgba:new Uint8Array(rgba.buffer,rgba.byteOffset,rgba.byteLength),height);
 return joinBytes(await w.finish());
}

export function joinBytes(parts){
 const total=parts.reduce((n,p)=>n+p.length,0),out=new Uint8Array(total);
 let at=0;for(const p of parts){out.set(p,at);at+=p.length;}
 return out;
}

/** Bytes as base64, in slices, so a large image does not overflow the call stack. */
export function base64(bytes){
 let text='';
 for(let i=0;i<bytes.length;i+=0x8000)text+=String.fromCharCode.apply(null,bytes.subarray(i,i+0x8000));
 return btoa(text);
}

/**
 * A zip of already-compressed files (PNG tiles), stored without recompression.
 * files: [{name, bytes}] → [Uint8Array] parts. Zip64 is not written: a poster past
 * 4 GB is cut into more than one zip by the caller.
 */
export function zipStored(files){
 const parts=[],central=[],enc=new TextEncoder();
 let offset=0;
 for(const file of files){
  const name=enc.encode(file.name),crc=crc32(file.bytes),size=file.bytes.length;
  const local=new Uint8Array(30+name.length),lv=new DataView(local.buffer);
  lv.setUint32(0,0x04034b50,true);lv.setUint16(4,20,true);lv.setUint16(6,0x0800,true);lv.setUint16(8,0,true);
  lv.setUint32(14,crc,true);lv.setUint32(18,size,true);lv.setUint32(22,size,true);lv.setUint16(26,name.length,true);
  local.set(name,30);
  const entry=new Uint8Array(46+name.length),cv=new DataView(entry.buffer);
  cv.setUint32(0,0x02014b50,true);cv.setUint16(4,20,true);cv.setUint16(6,20,true);cv.setUint16(8,0x0800,true);
  cv.setUint32(16,crc,true);cv.setUint32(20,size,true);cv.setUint32(24,size,true);cv.setUint16(28,name.length,true);cv.setUint32(42,offset,true);
  entry.set(name,46);
  parts.push(local,file.bytes);central.push(entry);
  offset+=local.length+size;
 }
 const size=central.reduce((n,e)=>n+e.length,0),end=new Uint8Array(22),ev=new DataView(end.buffer);
 ev.setUint32(0,0x06054b50,true);ev.setUint16(8,files.length,true);ev.setUint16(10,files.length,true);ev.setUint32(12,size,true);ev.setUint32(16,offset,true);
 return [...parts,...central,end];
}

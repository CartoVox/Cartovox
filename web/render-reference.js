/* Full-detail reference raster; never a stamp or simulated terrain. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderReference=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const PREFIX='data:image/png;base64,',MAX_BYTES=8*1048576,MAX_PIXELS=16000000,MAX_SIDE=8192;
  let lastData=null,lastSize=null;
  function inspect(data){
    if(data===lastData&&lastSize)return lastSize;
    if(typeof data!=='string'||!data.startsWith(PREFIX)||data.length>PREFIX.length+4*Math.ceil(MAX_BYTES/3))throw Error('Reference must be a PNG of at most 8 MiB.');
    const encoded=data.slice(PREFIX.length);if(encoded.length%4||!/^[A-Za-z0-9+/]*={0,2}$/.test(encoded))throw Error('Invalid reference encoding.');
    let bytes;try{bytes=atob(encoded);}catch(_){throw Error('Invalid reference encoding.');}
    const uint=at=>bytes.charCodeAt(at)*16777216+bytes.charCodeAt(at+1)*65536+bytes.charCodeAt(at+2)*256+bytes.charCodeAt(at+3);
    if(bytes.length>MAX_BYTES||bytes.slice(0,8)!=='\x89PNG\r\n\x1a\n'||bytes.slice(12,16)!=='IHDR')throw Error('Choose a PNG reference.');
    const width=uint(16),height=uint(20);
    if(!width||!height||width>MAX_SIDE||height>MAX_SIDE||width*height>MAX_PIXELS)throw Error('Reference supports up to 8192 pixels per side and 16 million pixels.');
    let at=8,ended=false;while(at+12<=bytes.length){const n=uint(at),type=bytes.slice(at+4,at+8);if(type==='acTL')throw Error('Animated reference images are not supported.');if(at+n+12>bytes.length)throw Error('Incomplete reference PNG.');at+=n+12;if(type==='IEND'){ended=n===0&&at===bytes.length;break;}}
    if(!ended)throw Error('Incomplete reference PNG.');lastData=data;lastSize={width,height};return lastSize;
  }
  function validate(raw){
    if(raw==null)return null;
    if(typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).sort().join(',')!=='data,export,height,name,opacity,source_format,visible,width,width_percent,x,y')throw Error('Invalid reference-map options.');
    if(typeof raw.name!=='string'||!raw.name.trim()||raw.name.length>120||/[\x00-\x1f]/.test(raw.name))throw Error('Use a printable reference name up to 120 characters.');
    if(!['png','jpeg'].includes(raw.source_format)||typeof raw.visible!=='boolean'||typeof raw.export!=='boolean')throw Error('Invalid reference format or flags.');
    for(const [key,lo,hi]of [['x',0,100],['y',0,100],['width_percent',.001,400],['opacity',0,1]])if(typeof raw[key]!=='number'||!Number.isFinite(raw[key])||raw[key]<lo||raw[key]>hi)throw Error('Invalid reference '+key+'.');
    const size=inspect(raw.data);if(size.width!==raw.width||size.height!==raw.height)throw Error('Reference dimensions do not match its image.');
    return {...raw,name:raw.name.trim()};
  }
  function fit(spec,height){return {...spec,x:50,y:50,width_percent:Math.min(100,height/10*spec.width/spec.height)};}
  function bounds(spec,height){const width=spec.width_percent*10,h=width*spec.height/spec.width;return {x:spec.x*10-width/2,y:spec.y*height/100-h/2,width,height:h};}
  async function verify(spec){if(!spec)return;let bitmap;try{bitmap=await createImageBitmap(new Blob([Uint8Array.from(atob(spec.data.slice(PREFIX.length)),c=>c.charCodeAt(0))],{type:'image/png'}));if(bitmap.width!==spec.width||bitmap.height!==spec.height)throw Error();}catch(_){throw Error('Reference image could not be decoded.');}finally{bitmap?.close();}}
  function jpegSize(bytes){
    if(bytes[0]!==255||bytes[1]!==216)throw Error('Choose a PNG or JPEG image.');
    let at=2;
    while(at+4<=bytes.length){
      if(bytes[at++]!==255)throw Error('Invalid JPEG header.');
      while(bytes[at]===255)at++;const marker=bytes[at++];
      if(marker===0xd9||marker===0xda)break;
      if(marker===0x01||(marker>=0xd0&&marker<=0xd7))continue;
      const n=bytes[at]*256+bytes[at+1];if(n<2||at+n>bytes.length)break;
      if([0xc0,0xc1,0xc2].includes(marker)&&n>=8){const height=bytes[at+3]*256+bytes[at+4],width=bytes[at+5]*256+bytes[at+6];if(!width||!height||width>MAX_SIDE||height>MAX_SIDE||width*height>MAX_PIXELS)throw Error('Reference supports up to 8192 pixels per side and 16 million pixels.');return {width,height};}
      at+=n;
    }
    throw Error('Unsupported or incomplete JPEG header.');
  }
  async function importImage(file,doc,height){
    if(file.size>MAX_BYTES||!['image/png','image/jpeg'].includes(file.type))throw Error('Choose a still PNG or JPEG up to 8 MiB.');
    if(file.type==='image/png'){const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error('Reference could not be read.'));reader.readAsDataURL(file);});inspect(data);}
    if(file.type==='image/jpeg')jpegSize(new Uint8Array(await file.arrayBuffer()));
    let bitmap;try{
      bitmap=await createImageBitmap(file);
      if(bitmap.width>MAX_SIDE||bitmap.height>MAX_SIDE||bitmap.width*bitmap.height>MAX_PIXELS)throw Error('Reference supports up to 8192 pixels per side and 16 million pixels.');
      const canvas=doc.createElement('canvas');canvas.width=bitmap.width;canvas.height=bitmap.height;canvas.getContext('2d').drawImage(bitmap,0,0);
      const spec=fit({name:file.name.slice(0,120)||'Reference map',data:canvas.toDataURL('image/png'),width:bitmap.width,height:bitmap.height,source_format:file.type==='image/jpeg'?'jpeg':'png',x:50,y:50,width_percent:100,opacity:.5,visible:true,export:false},height);
      return validate(spec);
    }finally{bitmap?.close();}
  }
  return {validate,inspect,jpegSize,fit,bounds,verify,importImage,PREFIX,MAX_BYTES,MAX_PIXELS,MAX_SIDE};
}));

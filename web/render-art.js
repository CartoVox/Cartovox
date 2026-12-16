/* Portable composition art: every asset carries a working PNG of at most 512 pixels a side;
   an image imported larger keeps its original on the server (world/map_art.py), named in `original`. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderArt=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const PREFIX='data:image/png;base64,';
  const LIMITS=Object.freeze({assets:1000,assetBytes:262144,totalBytes:8*1048576,side:512,fileBytes:16*1048576,originalSide:4096,originalFileBytes:24*1048576});
  // A portable file may carry this much in originals, sent one to a request under the server's limit.
  const PORTABLE=Object.freeze({originalsBytes:128*1048576,requestBytes:34*1048576});
  const fingerprints=new WeakMap(),imageKeys=new Map();let nextFingerprint=0;
  // PNG strings are immutable. Track replacements without serializing every
  // image again for each object edit; metadata stays part of the signature.
  // The same image text keeps its number when the asset is copied (an undo
  // copies every asset), so a copy reads as the same picture.
  function fingerprint(asset){
    let cached=fingerprints.get(asset);
    if(!cached||cached.data!==asset.data){
      let key=imageKeys.get(asset.data);
      if(key===undefined){if(imageKeys.size>=4096)imageKeys.clear();key=++nextFingerprint;imageKeys.set(asset.data,key);}
      cached={data:asset.data,key};fingerprints.set(asset,cached);
    }
    return [asset.id,asset.name,asset.pack,asset.tags,cached.key];
  }
  /* PNGs already read, by their text, with their size in bytes: an undo or a
     reopened map checks a thousand images again without decoding them. */
  const verified=new Map();
  function usedIds(objects){return new Set(objects.flatMap(item=>[item.asset,item.texture]).filter(Boolean));}
  /* A PNG asset's width and height, from its header. */
  const sizes=new Map();
  function dimensions(asset){
    let size=sizes.get(asset.data);
    if(!size){
      const head=atob(asset.data.slice(PREFIX.length,PREFIX.length+44));
      const uint=at=>((head.charCodeAt(at)*16777216)+(head.charCodeAt(at+1)<<16)+(head.charCodeAt(at+2)<<8)+head.charCodeAt(at+3));
      size=[uint(16)||1,uint(20)||1];
      if(sizes.size>=4096)sizes.clear();
      sizes.set(asset.data,size);
    }
    return size;
  }
  function bytes(assets){return assets.reduce((sum,asset)=>sum+(asset.data.length-PREFIX.length)*3/4-(asset.data.endsWith('==')?2:asset.data.endsWith('=')?1:0),0);}
  function validate(value){
    if(!Array.isArray(value)||value.length>LIMITS.assets)throw Error(t('Use at most {count} custom art assets.',{count:LIMITS.assets}));
    let total=0;const ids=new Set();
    return value.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).filter(key=>key!=='original').sort().join(',')!=='data,id,name,pack,tags')throw Error(t('Invalid custom art asset.'));
      const item={...raw};
      if('original' in item){
        const original=item.original;
        if(!original||typeof original!=='object'||Object.keys(original).sort().join(',')!=='file,side'||typeof original.file!=='string'||!/^original-[0-9a-f]{64}\.png$/.test(original.file)||!Number.isInteger(original.side)||original.side<=LIMITS.side||original.side>LIMITS.originalSide)throw Error(t('Invalid original artwork reference.'));
        item.original={file:original.file,side:original.side};
      }
      if(typeof item.id!=='string'||!/^[a-zA-Z0-9_-]{1,80}$/.test(item.id)||ids.has(item.id))throw Error(t('Invalid or duplicate art ID.'));ids.add(item.id);
      for(const [key,max] of [['name',80],['pack',40],['tags',160]]){
        if(typeof item[key]!=='string'||item[key].length>max||/[\x00-\x1f]/.test(item[key])||(key==='name'&&!item[key].trim()))throw Error({name:t('Invalid art name.'),pack:t('Invalid art pack.'),tags:t('Invalid art tags.')}[key]);
        item[key]=item[key].trim();
      }
      if(typeof item.data!=='string'||!item.data.startsWith(PREFIX)||item.data.length>349555)throw Error(t('Art must be an embedded PNG of at most 256 KiB.'));
      if(verified.has(item.data)){total+=verified.get(item.data);if(total>LIMITS.totalBytes)throw Error(t('Composition artwork must total at most 8 MiB; use smaller images.'));return item;}
      if(!/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(item.data.slice(PREFIX.length)))throw Error(t('Invalid PNG encoding.'));
      let bytes;try{bytes=atob(item.data.slice(PREFIX.length));}catch(_){throw Error(t('Invalid PNG encoding.'));}
      if(!bytes.endsWith('\x00\x00\x00\x00IEND\xaeB`\x82'))throw Error(t('PNG artwork is incomplete.'));
      const uint=at=>((bytes.charCodeAt(at)*16777216)+(bytes.charCodeAt(at+1)<<16)+(bytes.charCodeAt(at+2)<<8)+bytes.charCodeAt(at+3));
      if(bytes.length>262144||bytes.slice(0,8)!=='\x89PNG\r\n\x1a\n'||bytes.slice(12,16)!=='IHDR'||uint(16)<1||uint(16)>512||uint(20)<1||uint(20)>512)throw Error(t('Art must be a PNG of at most 512 pixels per side.'));
      // Reject animated PNG before it can render differently in the editor and export.
      let at=8;while(at+12<=bytes.length){const length=uint(at);if(bytes.slice(at+4,at+8)==='acTL')throw Error(t('Animated PNG is not supported.'));at+=length+12;}
      if(verified.size>=4096)verified.clear();verified.set(item.data,bytes.length);
      total+=bytes.length;if(total>LIMITS.totalBytes)throw Error(t('Composition artwork must total at most 8 MiB; use smaller images.'));
      return item;
    });
  }
  function readDataUrl(file){
    return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error(t('The image file could not be read.')));reader.readAsDataURL(file);});
  }
  // `upload(dataUrl)` keeps the original of an image larger than a working
  // copy and answers {data, original, note}; the server derives the working
  // copy from the same pixels, so the two always agree.
  async function importImage(file,doc,upload){
    if(!['image/png','image/jpeg','image/webp'].includes(file.type))throw Error(t('Choose a PNG, JPEG or WebP image.'));
    const limit=upload?LIMITS.originalFileBytes:8*1024*1024;
    if(file.size>limit)throw Error(t('Choose an image smaller than {size} MiB.',{size:limit/1048576}));
    const bitmap=await createImageBitmap(file);
    try{
      if(upload&&Math.max(bitmap.width,bitmap.height)>LIMITS.side){
        const kept=await upload(await readDataUrl(file));
        const asset={id:crypto.randomUUID(),name:file.name.replace(/\.[^.]+$/,'').slice(0,80)||'Custom artwork',pack:'',tags:'',data:kept.data};
        if(kept.original)asset.original=kept.original;
        validate([asset]);return asset;
      }
      const ratio=Math.min(1,512/Math.max(bitmap.width,bitmap.height));
      const canvas=doc.createElement('canvas');canvas.width=canvas.height=Math.max(1,Math.round(Math.max(bitmap.width,bitmap.height)*ratio));
      canvas.getContext('2d').drawImage(bitmap,(canvas.width-bitmap.width*ratio)/2,(canvas.height-bitmap.height*ratio)/2,bitmap.width*ratio,bitmap.height*ratio);
      const asset={id:crypto.randomUUID(),name:file.name.replace(/\.[^.]+$/,'').slice(0,80)||'Custom artwork',pack:'',tags:'',data:canvas.toDataURL('image/png')};
      validate([asset]);return asset;
    }finally{bitmap.close();}
  }
  // PNG CRC-32 over a byte range. A flipped chunk byte keeps a plausible
  // header; Chromium's decoder rejects it, and WebKit's createImageBitmap
  // can still resolve, so the checksum is checked before either decoder.
  function pngCrc(bytes,from,to){
    let crc=~0;
    for(let i=from;i<to;i++){crc^=bytes[i];for(let bit=0;bit<8;bit++)crc=(crc>>>1)^(0xedb88320&-(crc&1));}
    return ~crc>>>0;
  }
  function pngChunksIntact(bytes){
    const signature=[0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a];
    if(bytes.length<8||signature.some((byte,index)=>bytes[index]!==byte))return false;
    let at=8;
    while(at+12<=bytes.length){
      const length=((bytes[at]<<24)|(bytes[at+1]<<16)|(bytes[at+2]<<8)|bytes[at+3])>>>0;
      if(length>bytes.length-at-12)return false;
      const stored=((bytes[at+8+length]<<24)|(bytes[at+9+length]<<16)|(bytes[at+10+length]<<8)|bytes[at+11+length])>>>0;
      if(pngCrc(bytes,at+4,at+8+length)!==stored)return false;
      const type=String.fromCharCode(bytes[at+4],bytes[at+5],bytes[at+6],bytes[at+7]);
      at+=12+length;
      if(type==='IEND')return at===bytes.length;
    }
    return false;
  }
  async function verifyImages(assets){
    for(const asset of assets){
      let bitmap;
      try{
        const bytes=Uint8Array.from(atob(asset.data.slice(PREFIX.length)),c=>c.charCodeAt(0));
        if(!pngChunksIntact(bytes))throw Error('checksum');
        bitmap=await createImageBitmap(new Blob([bytes],{type:'image/png'}));
      }
      catch(_){throw Error(t('Artwork could not be decoded: {name}',{name:asset.name}));}
      finally{bitmap?.close();}
    }
  }
  /* Originals in portable files (art packs, recipes). An original lives on
     the server beside the project's saved maps; a file carries it as
     `originals` {name: data URL} next to the assets that name it. Reading asks
     the project for each one; keeping sends each one back, one per request
     so each stays under the request limit, and an asset whose original did
     not arrive keeps only its working copy. */
  const post=async(request,owner,body)=>{
    const response=await request(`/api/worlds/${encodeURIComponent(owner)}/map-documents`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const value=await response.json();if(!response.ok)throw Error(value.error||t('The artwork originals could not be reached.'));return value;
  };
  async function readOriginals(request,owner,assets){
    const names=[...new Set(assets.map(asset=>asset.original?.file).filter(Boolean))],out={};
    if(!request||!owner)return out;
    for(const name of names)Object.assign(out,(await post(request,owner,{action:'read-originals',files:[name]})).originals);
    return out;
  }
  async function keepOriginals(request,owner,assets,originals){
    const kept=new Set();
    if(request&&owner&&originals&&typeof originals==='object'){
      for(const name of new Set(assets.map(asset=>asset.original?.file).filter(name=>typeof originals[name]==='string'))){
        if(originals[name].length>PORTABLE.requestBytes)continue;
        try{if((await post(request,owner,{action:'keep-originals',originals:{[name]:originals[name]}})).kept.includes(name))kept.add(name);}catch(_){/* the working copy stands in */}
      }
    }
    let dropped=0;
    const out=assets.map(asset=>{if(!asset.original||kept.has(asset.original.file))return asset;dropped++;const {original,...rest}=asset;return rest;});
    return {assets:out,kept:kept.size,dropped};
  }
  return {validate,importImage,verifyImages,LIMITS,PORTABLE,fingerprint,usedIds,dimensions,bytes,readOriginals,keepOriginals};
}));

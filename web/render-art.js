/* Portable composition art: imported images are reduced to bounded PNG stamps. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderArt=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const PREFIX='data:image/png;base64,';
  const LIMITS=Object.freeze({assets:96,assetBytes:262144,totalBytes:8*1048576,side:512,fileBytes:16*1048576});
  const fingerprints=new WeakMap();let nextFingerprint=0;
  // PNG strings are immutable. Track replacements without serializing every
  // image again for each object edit; metadata stays part of the signature.
  function fingerprint(asset){
    let cached=fingerprints.get(asset);
    if(!cached||cached.data!==asset.data){cached={data:asset.data,key:++nextFingerprint};fingerprints.set(asset,cached);}
    return [asset.id,asset.name,asset.pack,asset.tags,cached.key];
  }
  function usedIds(objects){return new Set(objects.flatMap(item=>[item.asset,item.texture]).filter(Boolean));}
  function bytes(assets){return assets.reduce((sum,asset)=>sum+(asset.data.length-PREFIX.length)*3/4-(asset.data.endsWith('==')?2:asset.data.endsWith('=')?1:0),0);}
  function validate(value){
    if(!Array.isArray(value)||value.length>LIMITS.assets)throw Error(`Use at most ${LIMITS.assets} custom art assets.`);
    let total=0;const ids=new Set();
    return value.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).sort().join(',')!=='data,id,name,pack,tags')throw Error('Invalid custom art asset.');
      const item={...raw};
      if(typeof item.id!=='string'||!/^[a-zA-Z0-9_-]{1,80}$/.test(item.id)||ids.has(item.id))throw Error('Invalid or duplicate art ID.');ids.add(item.id);
      for(const [key,max] of [['name',80],['pack',40],['tags',160]]){
        if(typeof item[key]!=='string'||item[key].length>max||/[\x00-\x1f]/.test(item[key])||(key==='name'&&!item[key].trim()))throw Error(`Invalid art ${key}.`);
        item[key]=item[key].trim();
      }
      if(typeof item.data!=='string'||!item.data.startsWith(PREFIX)||item.data.length>349555)throw Error('Art must be an embedded PNG of at most 256 KiB.');
      if(!/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(item.data.slice(PREFIX.length)))throw Error('Invalid PNG encoding.');
      let bytes;try{bytes=atob(item.data.slice(PREFIX.length));}catch(_){throw Error('Invalid PNG encoding.');}
      if(!bytes.endsWith('\x00\x00\x00\x00IEND\xaeB`\x82'))throw Error('PNG artwork is incomplete.');
      const uint=at=>((bytes.charCodeAt(at)*16777216)+(bytes.charCodeAt(at+1)<<16)+(bytes.charCodeAt(at+2)<<8)+bytes.charCodeAt(at+3));
      if(bytes.length>262144||bytes.slice(0,8)!=='\x89PNG\r\n\x1a\n'||bytes.slice(12,16)!=='IHDR'||uint(16)<1||uint(16)>512||uint(20)<1||uint(20)>512)throw Error('Art must be a PNG of at most 512 pixels per side.');
      // Reject animated PNG before it can render differently in the editor and export.
      let at=8;while(at+12<=bytes.length){const length=uint(at);if(bytes.slice(at+4,at+8)==='acTL')throw Error('Animated PNG is not supported.');at+=length+12;}
      total+=bytes.length;if(total>LIMITS.totalBytes)throw Error('Composition artwork must total at most 8 MiB; use smaller images.');
      return item;
    });
  }
  async function importImage(file,doc){
    if(file.size>8*1024*1024||!['image/png','image/jpeg','image/webp'].includes(file.type))throw Error('Choose a PNG, JPEG or WebP smaller than 8 MiB.');
    const bitmap=await createImageBitmap(file);
    try{
      const ratio=Math.min(1,512/Math.max(bitmap.width,bitmap.height));
      const canvas=doc.createElement('canvas');canvas.width=canvas.height=Math.max(1,Math.round(Math.max(bitmap.width,bitmap.height)*ratio));
      canvas.getContext('2d').drawImage(bitmap,(canvas.width-bitmap.width*ratio)/2,(canvas.height-bitmap.height*ratio)/2,bitmap.width*ratio,bitmap.height*ratio);
      const asset={id:crypto.randomUUID(),name:file.name.replace(/\.[^.]+$/,'').slice(0,80)||'Custom artwork',pack:'',tags:'',data:canvas.toDataURL('image/png')};
      validate([asset]);return asset;
    }finally{bitmap.close();}
  }
  async function verifyImages(assets){
    for(const asset of assets){
      let bitmap;
      try{const bytes=Uint8Array.from(atob(asset.data.slice(PREFIX.length)),c=>c.charCodeAt(0));bitmap=await createImageBitmap(new Blob([bytes],{type:'image/png'}));}
      catch(_){throw Error(`Artwork could not be decoded: ${asset.name}`);}
      finally{bitmap?.close();}
    }
  }
  return {validate,importImage,verifyImages,LIMITS,fingerprint,usedIds,bytes};
}));

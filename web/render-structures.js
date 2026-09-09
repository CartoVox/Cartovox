/* Portable selections; placement becomes ordinary persistent map objects. */
(function(root,factory){const api=factory(typeof module!=='undefined'&&module.exports);
  if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderStructures=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(node){
  'use strict';
  const objects=node?require('./render-objects.js'):globalThis.AtlasRenderObjects;
  const art=node?require('./render-art.js'):globalThis.AtlasRenderArt;
  const clone=value=>JSON.parse(JSON.stringify(value));
  const FILE_BYTES=16*1048576;
  function validate(raw,catalog){
    if(!raw||typeof raw!=='object'||Array.isArray(raw)
      ||Object.keys(raw).sort().join(',')!=='assets,canvas_height,format,name,objects,version'
      ||raw.format!=='atlas-map-structure'||raw.version!==1)throw Error('Choose an Atlas structure file (version 1).');
    if(typeof raw.name!=='string'||!raw.name.trim()||raw.name.length>80||/[\x00-\x1f]/.test(raw.name))throw Error('Use a structure name of 1–80 printable characters.');
    if(typeof raw.canvas_height!=='number'||!Number.isFinite(raw.canvas_height)||raw.canvas_height<500||raw.canvas_height>2000)throw Error('Invalid source canvas proportions.');
    const assets=art.validate(raw.assets),items=objects.validate(raw.objects,catalog,assets);
    if(!items.length)throw Error('Select at least one object for a structure.');
    if(items.some(item=>item.blend==='erase'))throw Error('Structures cannot include Erase earlier artwork objects. Use object masks to keep cuts attached to their artwork.');
    items.forEach(item=>{item.layer='base';});
    const used=art.usedIds(items);
    if(assets.some(asset=>!used.has(asset.id)))throw Error('A structure may contain only artwork used by its objects.');
    return {format:raw.format,version:1,name:raw.name.trim(),canvas_height:raw.canvas_height,objects:items,assets};
  }
  function capture(name,items,assets,height,catalog){
    const used=art.usedIds(items);
    return validate({format:'atlas-map-structure',version:1,name,canvas_height:height,
      objects:items.map(item=>({...item,layer:'base'})),assets:assets.filter(asset=>used.has(asset.id))},catalog);
  }
  function encode(value){
    const text=JSON.stringify(value);
    if(new TextEncoder().encode(text).length>FILE_BYTES)throw Error('This structure exceeds 16 MiB. Select fewer objects or smaller artwork.');
    return text;
  }
  function place(raw,existing,currentAssets,{x,y,height,scale=1,group=true},catalog,uuid=()=>crypto.randomUUID()){
    const spec=validate(raw,catalog);
    if(existing.length+spec.objects.length>objects.MAX_OBJECTS)throw Error(`This structure would exceed ${objects.MAX_OBJECTS} objects. No objects were placed.`);
    if(![x,y,height,scale].every(v=>typeof v==='number'&&Number.isFinite(v))||x<0||x>100||y<0||y>100||height<500||height>2000||scale<.1||scale>4||typeof group!=='boolean')throw Error('Choose a placement scale from 10% to 400%.');
    const assets=[...currentAssets],assetIds=new Set(assets.map(a=>a.id)),objectIds=new Set(existing.map(o=>o.id));
    const groupIds=new Set(existing.map(o=>o.group).filter(Boolean));
    function fresh(ids){let id;do{id=uuid();}while(ids.has(id));ids.add(id);return id;}
    const mapped=new Map();
    for(const asset of spec.assets){
      let match=assets.find(a=>a.data===asset.data);
      if(!match){match={...asset,id:fresh(assetIds)};assets.push(match);}
      mapped.set(asset.id,match.id);
    }
    art.validate(assets);
    const xs=spec.objects.map(o=>o.x),ys=spec.objects.map(o=>o.y);
    const centerX=(Math.min(...xs)+Math.max(...xs))/2,centerY=(Math.min(...ys)+Math.max(...ys))/2;
    const dx=xs.map(v=>(v-centerX)*scale),dy=ys.map(v=>(v-centerY)*scale*spec.canvas_height/height);
    const left=Math.min(...dx),right=Math.max(...dx),top=Math.min(...dy),bottom=Math.max(...dy);
    if(right-left>100||bottom-top>100)throw Error('This structure is too large for this canvas. Reduce Placement scale.');
    const cx=Math.max(-left,Math.min(100-right,x)),cy=Math.max(-top,Math.min(100-bottom,y));
    const groups=new Map(),instance=group?fresh(groupIds):'';
    const placed=spec.objects.map((original,index)=>{
      if(original.group&&!groups.has(original.group))groups.set(original.group,fresh(groupIds));
      return {...clone(original),id:fresh(objectIds),group:group?instance:groups.get(original.group)||'',
        layer:'base',asset:mapped.get(original.asset)||'',texture:mapped.get(original.texture)||'',
        x:cx+dx[index],y:cy+dy[index],size:original.size*scale};
    });
    const clean=objects.validate([...existing,...placed],catalog,assets);
    return {objects:clean,assets,ids:placed.map(o=>o.id),adjusted:cx!==x||cy!==y};
  }
  return {validate,capture,encode,place,FILE_BYTES};
}));

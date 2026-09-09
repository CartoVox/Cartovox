/* Portable selections; placement becomes ordinary persistent map objects. */
(function(root,factory){const api=factory(typeof module!=='undefined'&&module.exports);
  if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderStructures=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(node){
  'use strict';
  const objects=node?require('./render-objects.js'):globalThis.AtlasRenderObjects;
  const groupTools=node?require('./render-groups.js'):globalThis.AtlasRenderGroups;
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
  function place(raw,existing,currentAssets,{x,y,height,scale=1,group=true,scope=[]},catalog,uuid=()=>crypto.randomUUID()){
    const spec=validate(raw,catalog);
    if(existing.length+spec.objects.length>objects.MAX_OBJECTS)throw Error(`This structure would exceed ${objects.MAX_OBJECTS} objects. No objects were placed.`);
    if(![x,y,height,scale].every(v=>typeof v==='number'&&Number.isFinite(v))||x<0||x>100||y<0||y>100||height<500||height>2000||scale<.1||scale>4||typeof group!=='boolean')throw Error('Choose a placement scale from 10% to 400%.');
    const assets=[...currentAssets],assetIds=new Set(assets.map(a=>a.id)),objectIds=new Set(existing.map(o=>o.id));
    const groupIds=new Set(existing.flatMap(groupTools.path));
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
    const instance=group?fresh(groupIds):'';
    const remapped=groupTools.remap(spec.objects,()=>fresh(groupIds));
    // A single existing root already groups the entire piece; preserve its depth.
    const singleRoot=remapped.every(o=>o.group&&o.group===remapped[0].group);
    const placed=remapped.map((original,index)=>{
      const chain=groupTools.path(original);
      const ancestry=[...scope,...(group&&!singleRoot?[instance]:[]),...chain];
      return {...groupTools.assign(clone(original),ancestry),id:fresh(objectIds),
        layer:'base',asset:mapped.get(original.asset)||'',texture:mapped.get(original.texture)||'',
        x:cx+dx[index],y:cy+dy[index],size:original.size*scale};
    });
    const clean=objects.validate([...existing,...placed],catalog,assets);
    return {objects:clean,assets,ids:placed.map(o=>o.id),adjusted:cx!==x||cy!==y};
  }
  // Original top-down vector assemblies. Every visible detail is an ordinary
  // editable object; no external images, catalog entries or runtime links.
  const kitPalettes = {
    clay: {name:'Clay and linen', roof:'#a35d43', light:'#c98660', dark:'#754b3a', cloth:'#ead9b5', leaves:'#829367'},
    slate: {name:'Slate and blue', roof:'#586e7b', light:'#8799a0', dark:'#3c505d', cloth:'#d3dfdf', leaves:'#75937e'},
    moss: {name:'Moss and cream', roof:'#647857', light:'#91a079', dark:'#465b41', cloth:'#e4dfbe', leaves:'#91a079'},
  };
  function starterKit(catalog, palette='clay') {
    if (!Object.hasOwn(kitPalettes,palette)) throw Error('Choose a village kit palette.');
    const p=kitPalettes[palette], ink='#493f35', stone='#b9b09c', wood='#ad8555';
    const entries=[];
    function piece(id,name,category,description,build) {
      const items=[];
      function add(kind,label,x,y,w,h,fill,extra={}) {
        items.push({...clone(catalog.object_defaults),id:`kit-${id}-${items.length+1}`,
          kind,name:label,x:50+x/10,y:50+y/10,size:h/10,aspect:w/h,
          fill,stroke:ink,width:2,group:'kit-'+id,layer:'base',...extra});
      }
      const rect=(label,x,y,w,h,fill,extra)=>add('rectangle',label,x,y,w,h,fill,extra);
      const oval=(label,x,y,w,h,fill,extra)=>add('ellipse',label,x,y,w,h,fill,extra);
      const line=(label,x,y,length,angle=0,color=ink,width=2)=>add('line',label,x,y,length,length,'none',{angle,stroke:color,width});
      function roof(label,x,y,w,h) {
        rect(label+' stone footing',x,y,w+20,h+20,stone);
        add('polygon',label+' sunlit roof',x,y,w,h,p.light,{points:[[-1,-1],[0,-1],[0,1],[-1,1]]});
        add('polygon',label+' shaded roof',x,y,w,h,p.roof,{points:[[0,-1],[1,-1],[1,1],[0,1]]});
        line(label+' ridge',x,y,h,90,p.dark,4);
        for(const offset of [-.28,0,.28]) line(label+' roof course',x,y+offset*h,w,0,p.dark,1);
        rect(label+' chimney',x+w*.25,y-h*.27,30,35,stone);
        rect(label+' chimney opening',x+w*.25,y-h*.27,25,25,p.dark);
      }
      build({rect,oval,line,roof,add});
      const structure=validate({format:'atlas-map-structure',version:1,
        name:`${name} — ${p.name}`,canvas_height:1000,assets:[],objects:items},catalog);
      entries.push({id,name,category,description,structure});
    }
    piece('cottage','Timber cottage','buildings','Pitched roof, chimney and a small front step.',({roof,rect})=>{
      rect('Cottage front step',0,88,70,30,stone); roof('Cottage',0,0,170,140);
    });
    piece('longhouse','Village longhouse','buildings','A long roof with an entrance porch.',({roof,rect,line})=>{
      rect('Longhouse porch',100,25,60,80,wood);line('Porch boards',100,25,60,0,p.dark,3);
      roof('Longhouse',0,0,160,220);
    });
    piece('workshop','Awning workshop','buildings','A compact workshop with a striped working canopy.',({roof,rect,line})=>{
      roof('Workshop',0,-25,180,160);rect('Workshop canopy',0,90,180,60,p.cloth);
      for(const x of [-60,0,60])rect('Canopy stripe',x,90,25,60,p.roof);
      line('Canopy front beam',0,120,190,0,wood,5);
    });
    piece('shrine','Wayside shrine','buildings','Stone steps, an apsidal roof and a ridge finial.',({roof,rect,oval,line})=>{
      rect('Shrine lower step',0,108,100,30,stone);rect('Shrine upper step',0,86,80,25,'#d5cbb5');
      oval('Shrine apse footing',0,-65,145,125,stone);oval('Shrine apse roof',0,-65,125,105,p.roof);
      roof('Shrine',0,0,125,150);line('Shrine finial crossbar',0,-20,45,0,p.cloth,4);
      line('Shrine finial upright',0,-20,65,90,p.cloth,4);
    });
    piece('market','Market stall','street','Striped canopy, produce baskets and a wooden counter.',({rect,oval,line})=>{
      rect('Market counter',0,55,150,40,wood);rect('Market canopy',0,-10,170,95,p.cloth);
      for(const x of [-60,0,60])rect('Market canopy stripe',x,-10,25,95,p.roof);
      line('Market canopy beam',0,37.5,180,0,p.dark,4);
      for(const [x,color]of [[-45,'#ad6650'],[0,'#829367'],[45,'#d8b55c']])oval('Produce basket',x,57,30,25,color);
    });
    piece('well','Stone well','street','A circular stone curb, water and a crossbeam.',({oval,line})=>{
      oval('Well paved apron',0,0,145,145,'#d5cbb5');oval('Well stone curb',0,0,110,110,stone);
      oval('Well water',0,0,70,70,'#638a95');
      for(const angle of [0,90,180,-90]) {const r=angle*Math.PI/180;line('Well stone joint',45*Math.cos(r),45*Math.sin(r),25,angle,ink,1);}
      line('Well crossbeam',0,0,130,0,wood,8);line('Well rope',0,17,35,90,p.cloth,2);
    });
    piece('garden','Kitchen garden','landscape','Four planted beds with a central path.',({rect,oval})=>{
      rect('Garden enclosure',0,0,190,160,wood);rect('Garden gravel path',0,0,175,145,'#d5cbb5');
      for(const x of [-47,47])for(const y of [-37,37]){
        rect('Garden soil bed',x,y,70,50,'#79624c');
        for(const dx of [-20,20])oval('Leafy crop',x+dx,y,25,30,p.leaves,{stroke:'#465b41'});
      }
    });
    piece('cart','Handcart','street','Wooden boards, two wheels and long handles.',({rect,oval,line})=>{
      line('Cart left handle',-28,60,80,90,wood,6);line('Cart right handle',28,60,80,90,wood,6);
      oval('Cart left wheel',-58,0,25,65,p.dark);oval('Cart right wheel',58,0,25,65,p.dark);
      rect('Cart bed',0,0,95,100,wood);
      for(const x of [-30,0,30])line('Cart board seam',x,0,90,90,p.dark,1);
      rect('Cart cargo',0,-10,50,45,p.cloth);
    });
    return entries;
  }
  return {validate,capture,encode,place,FILE_BYTES,starterKit,kitPalettes};
}));

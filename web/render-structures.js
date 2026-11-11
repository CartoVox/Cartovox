/* Portable selections; placement becomes ordinary persistent map objects. */
(function(root,factory){const api=factory(typeof module!=='undefined'&&module.exports);
  if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderStructures=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(node){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const Helpers=node?require('./shared-helpers.js'):globalThis.AtlasHelpers;
  const objects=node?require('./render-objects.js'):globalThis.AtlasRenderObjects;
  const groupTools=node?require('./render-groups.js'):globalThis.AtlasRenderGroups;
  const art=node?require('./render-art.js'):globalThis.AtlasRenderArt;
  const clone=Helpers.cloneJson;
  const FILE_BYTES=16*1048576;
  const ARCHIVE='cartovox-structure-library',PREFIX='data:image/png;base64,';
  const PORTABLE_FILE_BYTES=FILE_BYTES+Math.ceil(art.PORTABLE.originalsBytes*4/3)+1048576;
  function validate(raw,catalog){
    if(!raw||typeof raw!=='object'||Array.isArray(raw)
      ||Object.keys(raw).sort().join(',')!=='assets,canvas_height,format,name,objects,version'
      ||raw.format!=='atlas-map-structure'||raw.version!==1)throw Error(t('Choose an Atlas structure file (version 1).'));
    if(typeof raw.name!=='string'||!raw.name.trim()||raw.name.length>80||/[\x00-\x1f]/.test(raw.name))throw Error(t('Use a structure name of 1–80 printable characters.'));
    if(typeof raw.canvas_height!=='number'||!Number.isFinite(raw.canvas_height)||raw.canvas_height<500||raw.canvas_height>2000)throw Error(t('Invalid source canvas proportions.'));
    const assets=art.validate(raw.assets),items=objects.validate(raw.objects,catalog,assets);
    if(!items.length)throw Error(t('Select at least one object for a structure.'));
    if(items.some(item=>item.blend==='erase'))throw Error(t('Structures cannot include Erase earlier artwork objects. Use object masks to keep cuts attached to their artwork.'));
    items.forEach(item=>{item.layer='base';});
    const used=art.usedIds(items);
    if(assets.some(asset=>!used.has(asset.id)))throw Error(t('A structure may contain only artwork used by its objects.'));
    return {format:raw.format,version:1,name:raw.name.trim(),canvas_height:raw.canvas_height,objects:items,assets};
  }
  function capture(name,items,assets,height,catalog){
    const used=art.usedIds(items);
    return validate({format:'atlas-map-structure',version:1,name,canvas_height:height,
      // A structure carries its artwork, not this map's saved clipping masks.
      objects:items.map(item=>({...item,layer:'base',...(item.clip?{clip:''}:{})})),assets:assets.filter(asset=>used.has(asset.id))},catalog);
  }
  function encode(value){
    const text=JSON.stringify(value);
    if(new TextEncoder().encode(text).length>FILE_BYTES)throw Error(t('This structure exceeds 16 MiB. Select fewer objects or smaller artwork.'));
    return text;
  }
  function decodePortable(raw,catalog){
    let value=raw,originals={};
    if(raw?.format===ARCHIVE){
      if(raw.version!==1||!Array.isArray(raw.entries)||raw.entries.length!==1)throw Error(t('Load one exported structure here. Use Import library for a file with several structures.'));
      const entry=raw.entries[0];
      if(!entry||typeof entry!=='object'||Array.isArray(entry)||Object.keys(entry).some(key=>!['structure','tags','source','originals'].includes(key)))throw Error(t('Invalid portable structure entry.'));
      value=entry.structure;originals=entry.originals??{};
    }
    const structure=validate(value,catalog);encode(structure);
    if(!originals||typeof originals!=='object'||Array.isArray(originals))throw Error(t('Invalid artwork originals in the structure file.'));
    const references=new Map();
    for(const asset of structure.assets){
      if(!asset.original)continue;
      // A file that does not carry an original (an older export) brings that
      // artwork as its working copy alone.
      if(!Object.hasOwn(originals,asset.original.file)){delete asset.original;continue;}
      const old=references.get(asset.original.file);
      if(old&&old!==asset.original.side)throw Error(t('Artwork original resolution references disagree.'));
      references.set(asset.original.file,asset.original.side);
    }
    if(Object.keys(originals).some(name=>!references.has(name)))throw Error(t('Artwork original is unreferenced. This file must carry only the originals its artwork names.'));
    let bytes=0;
    for(const [name,side] of references){
      const text=originals[name];
      if(typeof text!=='string'||!text.startsWith(PREFIX))throw Error(t('Artwork original is missing or unreadable.'));
      if(text.length>art.PORTABLE.requestBytes)throw Error(t('Artwork original exceeds the portable artwork request limit. Use a smaller original.'));
      if(!/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(text.slice(PREFIX.length)))throw Error(t('Artwork original has invalid PNG encoding.'));
      let rawBytes;try{rawBytes=atob(text.slice(PREFIX.length));}catch(_){throw Error(t('Artwork original has invalid PNG encoding.'));}
      const uint=at=>((rawBytes.charCodeAt(at)*16777216)+(rawBytes.charCodeAt(at+1)<<16)+(rawBytes.charCodeAt(at+2)<<8)+rawBytes.charCodeAt(at+3));
      if(rawBytes.slice(0,8)!=='\x89PNG\r\n\x1a\n'||rawBytes.slice(12,16)!=='IHDR'||uint(16)!==side||uint(20)!==side||!rawBytes.endsWith('\x00\x00\x00\x00IEND\xaeB`\x82'))throw Error(t('Artwork original PNG is incomplete or its resolution does not match.'));
      let at=8;while(at+12<=rawBytes.length){const length=uint(at);if(rawBytes.slice(at+4,at+8)==='acTL')throw Error(t('Animated original artwork is not supported.'));at+=length+12;}
      bytes+=rawBytes.length;
      if(bytes>art.PORTABLE.originalsBytes)throw Error(t('Structure artwork originals exceed the portable artwork budget.'));
    }
    return {structure,originals};
  }
  /* One structure for a file. Artwork whose original travels with it makes a
     one-entry library archive, which loads into a map or imports into a
     library alike; without originals it stays the plain structure file. */
  function encodePortable(value,originals,catalog){
    const structure=clone(value),carried={};
    for(const asset of structure.assets){
      if(!asset.original)continue;
      if(typeof originals?.[asset.original.file]==='string')carried[asset.original.file]=originals[asset.original.file];
      else delete asset.original;
    }
    if(!Object.keys(carried).length)return {text:encode(structure),archive:false};
    const file={format:ARCHIVE,version:1,entries:[{structure,originals:carried}]};
    decodePortable(clone(file),catalog);
    return {text:JSON.stringify(file),archive:true};
  }
  async function verifyPortableOriginals(portable){
    const cryptoApi=node?require('node:crypto').webcrypto:globalThis.crypto;
    for(const [name,text] of Object.entries(portable.originals)){
      const bytes=Uint8Array.from(atob(text.slice(PREFIX.length)),c=>c.charCodeAt(0));
      const digest=await cryptoApi.subtle.digest('SHA-256',bytes);
      const hash=Array.from(new Uint8Array(digest),value=>value.toString(16).padStart(2,'0')).join('');
      if(name!==`original-${hash}.png`)throw Error(t('Artwork original checksum is corrupt.'));
      let bitmap;
      try{bitmap=await createImageBitmap(new Blob([bytes],{type:'image/png'}));}
      catch(_){throw Error(t('Artwork original PNG could not be decoded.'));}
      finally{bitmap?.close();}
    }
  }
  function place(raw,existing,currentAssets,{x,y,height,scale=1,group=true,scope=[]},catalog,uuid=()=>crypto.randomUUID()){
    const spec=validate(raw,catalog);
    if(existing.length+spec.objects.length>objects.MAX_OBJECTS)throw Error(t('This structure would exceed {count} objects. No objects were placed.',{count:objects.MAX_OBJECTS}));
    if(![x,y,height,scale].every(v=>typeof v==='number'&&Number.isFinite(v))||x<0||x>100||y<0||y>100||height<500||height>2000||scale<.1||scale>4||typeof group!=='boolean')throw Error(t('Choose a placement scale from 10% to 400%.'));
    const assets=[...currentAssets],assetIds=new Set(assets.map(a=>a.id)),objectIds=new Set(existing.map(o=>o.id));
    const groupIds=new Set(existing.flatMap(groupTools.path));
    function fresh(ids){let id;do{id=uuid();}while(ids.has(id));ids.add(id);return id;}
    const mapped=new Map();
    for(const asset of spec.assets){
      let match=assets.find(a=>a.data===asset.data&&(!asset.original||
        (a.original?.file===asset.original.file&&a.original?.side===asset.original.side)));
      if(!match){match={...asset,id:fresh(assetIds)};assets.push(match);}
      mapped.set(asset.id,match.id);
    }
    art.validate(assets);
    const xs=spec.objects.map(o=>o.x),ys=spec.objects.map(o=>o.y);
    const centerX=(Math.min(...xs)+Math.max(...xs))/2,centerY=(Math.min(...ys)+Math.max(...ys))/2;
    const dx=xs.map(v=>(v-centerX)*scale),dy=ys.map(v=>(v-centerY)*scale*spec.canvas_height/height);
    const left=Math.min(...dx),right=Math.max(...dx),top=Math.min(...dy),bottom=Math.max(...dy);
    if(right-left>100||bottom-top>100)throw Error(t('This structure is too large for this canvas. Reduce Placement scale.'));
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
  const kitCollections = {
    village: {name:'Village exteriors', categories:{buildings:'Buildings',street:'Street features',landscape:'Landscape'}},
    interiors: {name:'Rooms and furnishings', categories:{furniture:'Furniture',storage:'Storage',decor:'Hearth and textiles'}},
    terrain: {name:'Terrain and landscape', categories:{vegetation:'Trees and vegetation',rocks:'Rocks and outcrops',water:'Water features'}},
    fortifications: {name:'Stone fortifications', categories:{walls:'Walls and ruins',towers:'Towers',passages:'Gates and crossings'}},
  };
  function starterKit(catalog, palette='clay', collection='village') {
    if (!Object.hasOwn(kitCollections,collection)) throw Error(t('Choose an artwork kit.'));
    if (!Object.hasOwn(kitPalettes,palette)) throw Error(t('Choose an artwork kit palette.'));
    const p=kitPalettes[palette], ink='#493f35', stone='#b9b09c', wood='#ad8555';
    const entries=[];
    function piece(id,name,category,description,build) {
      const items=[];
      function add(kind,label,x,y,w,h,fill,extra={}) {
        // Thin boards use polygon geometry within the existing aspect limits.
        if(kind==='rectangle'&&(w/h>4||w/h<.25)){
          const extent=Math.max(w,h),dx=w/extent,dy=h/extent;
          kind='polygon';extra={...extra,points:[[-dx,-dy],[dx,-dy],[dx,dy],[-dx,dy]]};w=h=extent;
        }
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
    if(collection==='fortifications') {
      function squareTower({rect,line,add},label,x=0,y=0,size=140) {
        rect(label+' footing',x,y,size+20,size+20,p.dark);
        rect(label+' stone floor',x,y,size,size,stone);
        for(const dx of [-1,1])for(const dy of [-1,1])rect(label+' corner merlon',x+dx*size*.38,y+dy*size*.38,35,35,p.cloth);
        for(const offset of [-.2,.2]){
          line(label+' floor course',x,y+offset*size,size*.7,0,p.dark,1);
          line(label+' floor joint',x+offset*size,y,size*.7,90,p.dark,1);
        }
        add('polygon',label+' sunlit roof',x,y,size*.6,size*.6,p.light,{points:[[-1,-1],[1,-1],[0,0],[-1,1]]});
        add('polygon',label+' shaded roof',x,y,size*.6,size*.6,p.roof,{points:[[1,-1],[1,1],[-1,1],[0,0]]});
        line(label+' roof ridge',x,y,size*.6,45,p.dark,2);
      }
      piece('curtain-wall','Curtain wall','walls','A straight battlement with a broad stone walkway and paired merlons.',({rect,add,line})=>{
        rect('Curtain wall footing',0,0,230,90,p.dark);
        rect('Curtain wall walkway',0,0,220,65,stone);
        add('polygon','Wall sunlit edge',0,0,220,65,p.cloth,{points:[[-1,-1],[1,-1],[1,-.55],[-1,-.55]],stroke:stone,width:1});
        for(const x of [-90,-45,0,45,90])for(const y of [-33,33])rect('Wall merlon',x,y,25,25,p.cloth);
        for(const x of [-65,0,65])line('Wall paving joint',x,0,35,90,p.dark,1);
      });
      piece('corner-wall','Corner wall','walls','An L-shaped wall walk with an open inner corner.',({add,rect,line})=>{
        const corner=[[-1,-1],[1,-1],[1,-.35],[-.35,-.35],[-.35,1],[-1,1]];
        add('polygon','Corner wall footing',0,0,200,200,p.dark,{points:corner});
        add('polygon','Corner wall walk',-2,-2,180,180,stone,{points:corner});
        for(const [x,y]of [[-80,-80],[-30,-80],[25,-80],[80,-80],[-80,-25],[-80,30],[-80,80],[-35,75],[-35,25],[25,-35],[75,-35]])rect('Corner merlon',x,y,25,25,p.cloth);
        line('Corner walkway joint',-60,0,30,0,p.dark,1);
        line('Corner walkway joint',0,-60,30,90,p.dark,1);
      });
      piece('ruined-wall','Ruined wall','walls','Broken masonry faces and loose stones around a walkable breach.',({add,line})=>{
        add('polygon','Ruined western wall',-65,-5,95,80,stone,{points:[[-1,-1],[.6,-1],[1,-.5],[.35,0],[.7,.55],[-1,1]]});
        add('polygon','Ruined eastern wall',75,5,75,80,stone,{points:[[-.7,-1],[1,-1],[1,1],[-1,.7],[-.5,.15],[-1,-.35]]});
        add('polygon','Ruined wall lit face',-70,-22,85,35,p.cloth,{points:[[-1,-1],[.6,-1],[1,0],[.4,1],[-1,1]]});
        for(const [x,y,angle]of [[-20,30,20],[15,-28,-15],[20,32,35],[-30,-45,-30]])add('polygon','Loose masonry',x,y,30,25,p.light,{angle,points:[[-1,-.6],[.4,-1],[1,.5],[-.5,1]],stroke:p.dark});
        for(const [x,y,angle]of [[-80,5,60],[80,0,90],[-65,-20,0]])line('Broken masonry joint',x,y,30,angle,p.dark,2);
      });
      piece('square-tower','Square tower','towers','Corner battlements surround a small pitched lookout roof.',draw=>squareTower(draw,'Square tower'));
      piece('round-tower','Round tower','towers','A circular lookout with radial paving and eight battlements.',({oval,rect,line})=>{
        oval('Round tower footing',0,0,185,185,p.dark);
        oval('Round tower parapet',0,0,165,165,stone);
        oval('Round tower floor',0,0,110,110,p.light,{stroke:p.dark});
        for(const angle of [0,45,90,135])line('Tower radial paving',0,0,100,angle,p.dark,1);
        for(let i=0;i<8;i++){
          const angle=i*45-180,a=angle*Math.PI/180;
          rect('Round tower merlon',Math.cos(a)*75,Math.sin(a)*75,30,30,p.cloth,{angle});
        }
      });
      piece('gatehouse','Twin-tower gatehouse','passages','Two roofed towers flank a paved entry with a timber gate.',draw=>{
        const {rect,line}=draw;
        rect('Gatehouse entry paving',0,0,220,105,stone);
        for(const y of [-30,0,30])line('Entry paving joint',0,y,60,0,p.dark,1);
        rect('Timber gate',0,5,60,25,wood);
        line('Gate iron strap',0,5,50,0,p.dark,3);
        squareTower(draw,'West gate tower',-78,0,90);
        squareTower(draw,'East gate tower',78,0,90);
      });
      piece('stone-bridge','Stone bridge','passages','A paved crossing with raised parapets and four end piers.',({rect,line})=>{
        rect('Bridge deck',0,0,130,220,stone);
        for(const y of [-75,-38,0,38,75])line('Bridge paving joint',0,y,105,0,p.dark,1);
        for(const x of [-62,62])rect('Bridge parapet',x,0,25,220,p.light);
        for(const x of [-62,62])for(const y of [-100,100])rect('Bridge end pier',x,y,35,35,p.cloth);
      });
      piece('stone-stairs','Stone stairs','passages','Seven visible treads between stone sidewalls and two landings.',({rect,line})=>{
        rect('Stair flight',0,0,110,190,stone);
        for(const y of [-70,-47,-23,0,23,47,70])line('Stair tread',0,y,100,0,p.dark,2);
        for(const x of [-60,60])rect('Stair sidewall',x,0,25,205,p.light);
        for(const y of [-100,100])rect('Stair landing',0,y,145,30,p.cloth);
      });
      return entries;
    }
    if(collection==='terrain') {
      const water={clay:'#6c9c9e',slate:'#718eac',moss:'#6e9c8e'}[palette];
      const crown=[[-.9,-.35],[-.55,-.8],[-.05,-1],[.55,-.8],[.9,-.25],[1,.25],[.5,.85],[-.1,1],[-.65,.65],[-1,.2]];
      piece('broadleaf','Broadleaf grove','vegetation','Three leafy crowns with branches and sunlit canopy patches.',({oval,line,add})=>{
        for(const [x,y,size]of [[-48,28,105],[50,18,100],[0,-48,110]]){
          add('polygon','Broadleaf crown',x,y,size,size,p.leaves,{stroke:p.dark,points:crown});
          line('Broadleaf branch',x,y,45,45,wood,3);line('Broadleaf fork',x,y,40,-40,wood,3);
          for(const [dx,dy]of [[-20,-15],[12,-22],[20,12]])oval('Sunlit foliage',x+dx,y+dy,45,40,p.leaves,{stroke:p.cloth,width:1});
          oval('Canopy highlight',x-18,y-22,25,25,p.cloth,{stroke:p.leaves,width:1});
        }
      });
      piece('conifers','Conifer stand','vegetation','Three layered needle crowns seen from above.',({add,line})=>{
        const needles=Array.from({length:16},(_,i)=>{const a=i*Math.PI/8,r=i%2?.6:1;return [Math.cos(a)*r,Math.sin(a)*r];});
        for(const [x,y,size]of [[-48,25,110],[48,25,100],[0,-50,105]]){
          add('polygon','Conifer outer needles',x,y,size,size,p.dark,{points:needles,stroke:p.dark});
          add('polygon','Conifer middle needles',x-3,y-4,size*.76,size*.76,p.leaves,{points:needles,stroke:p.dark,width:1,angle:22.5});
          add('polygon','Conifer sunlit needles',x-7,y-8,size*.42,size*.42,p.cloth,{points:needles,stroke:p.leaves,width:1});
          line('Conifer center branch',x-5,y-5,25,90,wood,2);
        }
      });
      piece('fallen-log','Fallen log','vegetation','Bark seams, cut growth rings and a broken side branch.',({rect,oval,line})=>{
        line('Broken log branch',30,-32,70,-45,wood,12);
        rect('Fallen log bark',0,0,175,65,p.dark);rect('Fallen log light bark',0,-7,165,35,wood);
        for(const y of [-20,0,20])line('Log bark seam',0,y,155,0,p.dark,2);
        oval('Log cut end',-85,0,30,65,p.cloth);oval('Log growth ring',-85,0,25,45,wood,{stroke:p.dark,width:1});
        oval('Log moss patch',38,15,60,30,p.leaves,{stroke:p.dark,width:1});
      });
      piece('brush','Brush patch','vegetation','Low shrubs and grasses with scattered pale flowers.',({add,oval,line})=>{
        for(const [x,y,w,h]of [[-55,15,65,60],[5,-20,100,85],[60,25,65,60]]){
          add('polygon','Brush crown',x,y,w,h,p.leaves,{stroke:p.dark,points:crown});
          for(const dx of [-12,12])oval('Brush flower',x+dx,y-5,25,25,p.cloth,{stroke:p.leaves,width:1});
        }
        for(const [x,y]of [[-40,-45],[45,-45],[-15,55]])for(const angle of [55,90,125])line('Grass blade',x,y,30,angle,p.leaves,3);
      });
      piece('boulders','Boulder cluster','rocks','Three angular stones with light faces and fissures.',({add,line})=>{
        for(const [x,y,w,h]of [[-48,24,100,85],[50,25,90,75],[0,-48,110,90]]){
          add('polygon','Boulder silhouette',x,y,w,h,p.dark,{points:[[-1,-.2],[-.6,-1],[.5,-.8],[1,.3],[.35,1],[-.6,.8]]});
          add('polygon','Boulder lit face',x,y,w,h,stone,{points:[[-1,-.2],[-.6,-1],[.5,-.8],[.25,.2],[-.6,.8]],stroke:p.dark,width:1});
          line('Boulder fissure',x+8,y-3,35,55,p.dark,2);
          add('polygon','Boulder lichen',x-18,y-16,30,25,p.leaves,{points:[[-1,0],[0,-1],[1,0],[.5,1],[-.5,.6]],stroke:p.leaves,width:1});
        }
      });
      piece('outcrop','Rocky outcrop','rocks','A long exposed ledge with layered faces and cracks.',({add,line})=>{
        add('polygon','Outcrop lower face',0,0,210,140,p.dark,{points:[[-1,-.35],[-.55,-.8],[.1,-1],[.65,-.55],[1,.25],[.55,.8],[-.25,1],[-.85,.6]]});
        add('polygon','Outcrop upper ledge',-8,-15,190,95,stone,{points:[[-1,-.3],[-.5,-.8],[.2,-1],[.7,-.4],[1,.4],[.25,1],[-.65,.8]],stroke:p.dark});
        add('polygon','Outcrop sunlit plane',-25,-20,130,65,p.cloth,{points:[[-1,-.2],[-.4,-1],[.6,-.8],[1,.2],[.2,.7],[-.65,1]],stroke:stone,width:1});
        for(const [x,y,angle]of [[-50,38,60],[5,45,80],[57,28,50]])line('Outcrop face seam',x,y,35,angle,stone,2);
        line('Ledge crack',20,-15,65,25,p.dark,2);line('Ledge crack fork',0,-10,30,-55,p.dark,1);
      });
      piece('pond','Reed pond','water','An irregular pool with a shallow rim, ripples and bank reeds.',({add,oval,line})=>{
        const shore=[[-1,-.2],[-.8,-.7],[-.25,-1],[.35,-.8],[.6,-.35],[1,.1],[.7,.7],[.1,1],[-.55,.8]];
        add('polygon','Pond bank',0,0,205,165,p.leaves,{points:shore,stroke:p.dark});
        add('polygon','Pond shallows',0,0,180,145,p.cloth,{points:shore,stroke:p.leaves,width:1});
        add('polygon','Pond water',0,0,160,125,water,{points:shore,stroke:water,width:1});
        for(const [x,y,length]of [[-20,-20,55],[25,20,50],[-30,30,30]])line('Pond ripple',x,y,length,0,p.cloth,2);
        for(const [x,y]of [[-80,20],[50,-55],[50,58]])for(const angle of [60,90,120])line('Bank reed',x,y,35,angle,p.dark,2);
        oval('Pond lily pad',-35,-40,25,25,p.leaves,{stroke:p.dark,width:1});
      });
      piece('ford','Stepping-stone ford','water','A short stream section with banks, ripples and crossing stones.',({rect,add,line})=>{
        rect('Ford grassy banks',0,0,175,205,p.leaves);rect('Ford shallow water',0,0,145,205,p.cloth);
        rect('Ford flowing water',0,0,120,205,water,{stroke:water});
        for(const [x,y]of [[-28,-65],[24,60],[-30,50]])line('Ford current ripple',x,y,40,90,p.cloth,2);
        for(const [x,y]of [[-75,10],[-38,-5],[0,5],[38,-7],[75,8]]){
          add('polygon','Ford stepping stone',x,y,35,30,stone,{points:[[-1,-.4],[-.4,-1],[.8,-.6],[1,.5],[0,1],[-.8,.6]],stroke:p.dark});
        }
      });
      return entries;
    }
    if(collection==='interiors') {
      piece('bed','Linen bed','furniture','Timber frame, quilt folds and two linen pillows.',({rect,line})=>{
        rect('Bed frame',0,0,130,200,wood);rect('Bed headboard',0,-95,145,30,p.dark);
        rect('Bed linen',0,0,110,170,p.cloth);rect('Bed quilt',0,30,110,110,p.roof);
        rect('Quilt folded edge',0,-20,110,30,p.light);
        for(const x of [-28,28])rect('Linen pillow',x,-55,45,30,p.cloth);
        for(const x of [-35,0,35])line('Quilt stitching',x,35,80,90,p.light,1);
        rect('Bed footboard',0,95,145,25,wood);
      });
      piece('dining','Dining table and benches','furniture','Planked tabletop, two benches and a cloth runner.',({rect,oval,line})=>{
        for(const y of [-65,65]){rect('Dining bench',0,y,180,30,p.dark);line('Bench seat seam',0,y,165,0,wood,2);}
        rect('Dining tabletop',0,0,190,85,wood);
        for(const y of [-22,0,22])line('Table plank seam',0,y,180,0,p.dark,1);
        rect('Dining runner',0,0,45,95,p.cloth);
        for(const x of [-60,60]){oval('Dining plate',x,0,30,30,p.cloth);oval('Plate inset',x,0,25,25,p.light,{width:1});}
      });
      piece('round-table','Round table and stools','furniture','Four stools surround a round table and serving tray.',({oval,line})=>{
        for(const [x,y]of [[0,-80],[80,0],[0,80],[-80,0]]){oval('Round stool',x,y,40,40,p.dark);oval('Stool seat',x,y,30,30,wood);}
        oval('Round table rim',0,0,125,125,p.dark);oval('Round tabletop',0,0,110,110,wood);
        for(const y of [-25,0,25])line('Round table plank',0,y,y?90:105,0,p.dark,1);
        oval('Serving tray',0,0,40,40,p.roof);oval('Tray inset',0,0,25,25,p.cloth);
      });
      piece('hearth','Stone hearth','decor','Stone surround, ash bed and crossed burning logs.',({rect,line,add})=>{
        rect('Hearth stone apron',0,25,170,145,stone);rect('Hearth surround',0,-15,150,115,p.dark);
        rect('Hearth ash bed',0,0,110,85,'#5b5148');
        for(const x of [-62,62])rect('Hearth side stone',x,-5,25,115,'#d5cbb5');
        rect('Hearth back stone',0,-60,150,25,stone);
        line('Hearth log',0,10,85,25,wood,9);line('Hearth crossed log',0,10,85,-25,wood,9);
        add('polygon','Hearth flame',0,0,55,65,p.light,{stroke:p.roof,points:[[-1,1],[-.7,0],[-.2,.3],[0,-1],[.4,-.2],[.8,-.6],[1,1]]});
        add('polygon','Hearth ember',0,15,25,30,p.cloth,{stroke:p.light,points:[[-1,1],[0,-1],[1,1]]});
      });
      piece('bookcase','Filled bookcase','storage','A framed cabinet with two rows of individually editable books.',({rect})=>{
        rect('Bookcase frame',0,0,180,95,p.dark);rect('Bookcase inset',0,0,160,75,wood);
        for(const y of [-22,22])for(const [i,color]of [p.roof,p.cloth,p.leaves,p.light,p.roof].entries())rect('Book spine',-60+i*30,y,25,30,color,{width:1});
        rect('Bookcase shelf',0,0,165,25,p.dark);
      });
      piece('barrels','Barrel pair','storage','Two casks with timber lids, rims and iron bands.',({oval,line})=>{
        for(const [x,y]of [[-45,-20],[45,20]]){
          oval('Barrel rim',x,y,85,85,p.dark);oval('Barrel lid',x,y,70,70,wood);
          for(const dx of [-17,17])line('Barrel iron band',x+dx,y,60,90,p.dark,4);
          line('Barrel lid seam',x,y,65,90,p.light,1);oval('Barrel bung',x,y,25,25,p.roof,{width:1});
        }
      });
      piece('chest','Travel chest','storage','A timber chest with reinforced bands and a brass latch.',({rect,line})=>{
        rect('Chest frame',0,0,135,85,p.dark);rect('Chest lid',0,0,120,70,wood);
        for(const y of [-18,18])line('Chest plank seam',0,y,110,0,p.dark,1);
        for(const x of [-40,40])rect('Chest iron band',x,0,25,75,p.dark);
        rect('Chest latch',0,35,25,30,p.cloth);
      });
      piece('rug','Woven rug','decor','A bordered textile with diamond motifs and fringe.',({rect,line,add})=>{
        rect('Rug fringe backing',0,0,165,215,p.cloth);rect('Rug border',0,0,160,180,p.dark);
        rect('Rug woven field',0,0,140,160,p.roof);rect('Rug inset',0,0,110,130,p.light);
        for(const y of [-38,0,38])add('polygon','Rug diamond',0,y,55,35,p.cloth,{stroke:p.dark,width:1,points:[[0,-1],[1,0],[0,1],[-1,0]]});
        for(const x of [-60,-30,0,30,60])for(const y of [-97,97])line('Rug fringe',x,y,25,90,p.dark,1);
      });
      return entries;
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
  return {validate,capture,encode,encodePortable,decodePortable,verifyPortableOriginals,place,FILE_BYTES,PORTABLE_FILE_BYTES,starterKit,kitPalettes,kitCollections};
}));

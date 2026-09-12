/* SPDX-License-Identifier: GPL-3.0-only. Atlas settlement companion. */
import * as engine from './vendor/settlemaker/settlemaker.js';
let result, recipe, semantic;
function commit(nextResult,nextRecipe,nextSemantic){result=nextResult;recipe=nextRecipe;semantic=nextSemantic;}
const object=(v,label)=>{if(!v||typeof v!=='object'||Array.isArray(v))throw Error(label+' must be an object.');};
function validate(value){
  object(value,'Recipe');if(value.version!==1)throw Error('Use recipe version 1.');
  if(JSON.stringify(value).length>8*1024*1024)throw Error('Recipes support up to 8 MiB.');
  const keys=new Set(['version','engine','seed','burg','svg','geojson','village','palette','villageTheme','assetSet','skin']);
  for(const key of Object.keys(value))if(!keys.has(key))throw Error('Unknown recipe option: '+key);
  const burg=value.burg;object(burg,'Settlement inputs');
  if(typeof burg.name!=='string'||!burg.name.trim()||burg.name.length>80)throw Error('Choose a name of 1–80 characters.');
  if(!Number.isInteger(burg.population)||burg.population<1||burg.population>200000)throw Error('Population must be 1–200,000.');
  if(!Number.isInteger(value.seed)||value.seed<0||value.seed>2147483647)throw Error('Seed must be 0–2,147,483,647.');
  for(const key of ['port','citadel','walls','plaza','temple','shanty','capital'])if(typeof burg[key]!=='boolean')throw Error(key+' must be true or false.');
  const allowed=new Set(['name','population','port','citadel','walls','plaza','temple','shanty','capital','biome','roadBearings','oceanBearing','harbourSize','urbanDensity','coreCapacity','coastlineGeometry','rivers','waterContext','trade','culture','elevation','temperature']);
  for(const key of Object.keys(burg))if(!allowed.has(key))throw Error('Unknown settlement input: '+key);
  if(!['auto','city','village'].includes(value.engine))throw Error('Choose auto, city or village engine.');
  if(value.engine==='village'&&burg.population>1000)throw Error('The village engine supports up to 1,000 people; use automatic or city.');
  for(const key of ['urbanDensity','coreCapacity'])if(burg[key]!==undefined&&(!Number.isFinite(burg[key])||burg[key]<=0))throw Error(key+' must be positive.');
  if(burg.roadBearings!==undefined&&(!Array.isArray(burg.roadBearings)||burg.roadBearings.length>64))throw Error('Supply at most 64 road approaches.');
  for(const key of ['oceanBearing','elevation','temperature'])if(burg[key]!==undefined&&!Number.isFinite(burg[key]))throw Error(key+' must be a finite number.');
  if(burg.harbourSize!==undefined&&!['small','large'].includes(burg.harbourSize))throw Error('Harbour size must be small or large.');
  for(const road of burg.roadBearings||[]){
    const bearing=typeof road==='number'?road:road?.bearing_deg;if(!Number.isFinite(bearing))throw Error('Each road needs a finite bearing.');
    if(typeof road==='object'){
      for(const key of Object.keys(road))if(!['bearing_deg','kind','route_id','through','group','relief','followsRiver'].includes(key))throw Error('Unknown road option: '+key);
      if(road.kind!==undefined&&!['royal','main','market','town','local','trail','footpath','road','foot','sea','roads','trails'].includes(road.kind))throw Error('Unknown road class.');
      for(const key of ['through','followsRiver'])if(road[key]!==undefined&&typeof road[key]!=='boolean')throw Error(key+' must be true or false.');
    }
  }
  const points=(ring,min)=>{if(!Array.isArray(ring)||ring.length<min||ring.some(p=>!p||!Number.isFinite(p.x)||!Number.isFinite(p.y)))throw Error('Geometry needs at least '+min+' finite x/y points.');};
  if(burg.coastlineGeometry!==undefined){if(!Array.isArray(burg.coastlineGeometry))throw Error('Water polygons must be an array.');for(const ring of burg.coastlineGeometry)points(ring,3);}
  if(burg.rivers!==undefined){if(!Array.isArray(burg.rivers))throw Error('Rivers must be an array.');for(const river of burg.rivers){points(river?.centreline,2);if(!Number.isFinite(river.widthM)||river.widthM<=0)throw Error('River width must be positive.');}}
  const village=value.engine==='village'||value.engine==='auto'&&burg.population<=1000;
  if(!village&&(burg.rivers!==undefined||burg.waterContext!==undefined))throw Error('River centrelines and measured water context are village-only; use city water polygons.');
  if(village&&Object.keys(value.svg||{}).length)throw Error('City SVG options do not apply to villages; use village theme or skin options.');
  if(village&&Object.keys(value.geojson||{}).length)throw Error('City GeoJSON rendering options do not apply to villages.');
  if(!village&&Object.keys(value.village||{}).length)throw Error('Village rendering options do not apply to cities.');
  if(value.geojson?.padding!==undefined&&(!Number.isFinite(value.geojson.padding)||value.geojson.padding<0||value.geojson.padding>10000))throw Error('GeoJSON padding must be 0–10,000 local units.');
  if(value.svg?.padding!==undefined&&(!Number.isFinite(value.svg.padding)||value.svg.padding<0||value.svg.padding>10000))throw Error('City padding must be 0–10,000 local units.');
  if(value.village?.pxPerMetre!==undefined&&(!Number.isFinite(value.village.pxPerMetre)||value.village.pxPerMetre<=0||value.village.pxPerMetre>16))throw Error('Village display scale must be above 0 and at most 16 pixels/metre.');
  for(const [group,keys] of [['svg',['palette','theme','symbols','padding','clipId','skinBiome']],['geojson',['generatedAt','padding','settlemakerVersion']],['village',['pxPerMetre','theme']]]){if(value[group]){object(value[group],group);for(const key of Object.keys(value[group]))if(!keys.includes(key))throw Error('Unsupported '+group+' option: '+key+'; use top-level skin or assetSet selectors.');}}
  return village;
}
self.onmessage=async({data})=>{
  try {
    if(data.action==='url'){
      if(!data.url?.trim())throw Error('Paste a compatible settlement URL first.');
      const parsed=await engine.parseSettlementUrl(new URL(data.url,'https://settlemaker.com').searchParams);
      self.postMessage({id:data.id,action:'url',recipe:{version:1,engine:'auto',seed:parsed.seedOverride??42,burg:parsed.burg,...(parsed.paletteName?{palette:parsed.paletteName}:{}),...(parsed.themeOverrides?{svg:{theme:parsed.themeOverrides}}:{}),...(parsed.villageThemeName?{villageTheme:parsed.villageThemeName}:{})}});return;
    }
    if(data.action==='url-export'){
      const value=data.recipe;validate(value);
      if(value.skin||value.engine!=='auto'||value.assetSet&&value.assetSet!=='default'||Object.keys(value.village||{}).length||Object.keys(value.geojson||{}).length||Object.keys(value.svg||{}).some(k=>k!=='theme'&&(k!=='symbols'||value.svg.symbols!==true)))throw Error('This configuration needs a recipe file: the upstream URL format cannot retain all its options.');
      const query=new URLSearchParams({i:await engine.encodeBurgParam(value.burg,value.seed)});
      if(value.palette)query.set('theme',value.palette);
      if(value.svg?.theme)query.set('style',await engine.encodeJsonParam(value.svg.theme));
      if(value.villageTheme)query.set('villageTheme',value.villageTheme);
      self.postMessage({id:data.id,action:'url-export',url:'https://settlemaker.com/fmg?'+query});return;
    }
    if(data.action==='catalog') {self.postMessage({id:data.id,action:'catalog',catalog:{palettes:Object.keys(engine.PALETTES),slots:engine.SKIN_SLOTS,tokens:engine.SKIN_TOKENS}});return;}
    if(data.action==='render-scene'){
      const scene=data.scene;object(scene,'City scene');object(scene.layers,'City layers');object(scene.bounds,'City bounds');
      if(scene.version!==2||JSON.stringify(scene).length>48*1024*1024)throw Error('Use a city Scene v2 file within 48 MiB.');
      const palette=engine.PALETTES[data.palette||'default'];if(!palette)throw Error('Unknown palette.');
      const options={palette};if(data.skin)options.skin=engine.createSkin(data.skin);
      self.postMessage({id:data.id,action:'render-scene',svg:engine.assembleSvg(scene,options)});return;
    }
    if(data.action==='tile-pack'){
      if(!result)throw Error('Generate a settlement first.');
      const z=data.z;if(!Number.isInteger(z)||z<0||z>6)throw Error('Tile packages support zoom 0–6.');
      const count=engine.totalTileCount(z),size=new TextEncoder().encode(result.svg).length;
      if(count*size>256*1024*1024)throw Error('This tile package exceeds 256 MiB before compression. Choose a lower zoom or export individual tiles.');
      const info=engine.computeTileInfo(engine.parseSvgViewBox(result.svg),recipe.burg.population,engine.declaredMetersPerUnit(result.svg));
      const coords=engine.enumerateTiles(z);let index=-1,parts=[];
      const encoder=new TextEncoder();
      const header=(name,length)=>{const bytes=new Uint8Array(512);const put=(offset,value)=>bytes.set(encoder.encode(value),offset);put(0,name);put(100,'0000644\0');put(108,'0000000\0');put(116,'0000000\0');put(124,length.toString(8).padStart(11,'0')+'\0');put(136,'00000000000\0');put(148,'        ');put(156,'0');put(257,'ustar\0');put(263,'00');const sum=bytes.reduce((a,b)=>a+b,0);put(148,sum.toString(8).padStart(6,'0')+'\0 ');return bytes;};
      const stream=new ReadableStream({pull(controller){
        if(parts.length){controller.enqueue(parts.shift());return;}
        if(index>=coords.length){controller.enqueue(new Uint8Array(1024));controller.close();return;}
        const tile=coords[index];const name=index<0?'manifest.json':`${tile.z}/${tile.x}/${tile.y}.svg`;
        const content=encoder.encode(index<0?JSON.stringify({version:1,engineVersion:engine.SETTLEMAKER_VERSION,info,count,tiles:coords}):engine.cropSvgToTile(result.svg,info,tile.z,tile.x,tile.y,512));index++;
        parts=[content,new Uint8Array((512-content.length%512)%512)];controller.enqueue(header(name,content.length));
      }});
      const archive=await new Response(stream.pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
      self.postMessage({id:data.id,action:'tile-pack',archive,count},[archive]);return;
    }
    if(data.action==='tile'){
      if(!result)throw Error('Generate a settlement first.');
      const {z,x,y}=data;if(![z,x,y].every(Number.isInteger)||z<0||z>12||x<0||y<0||x>=2**z||y>=2**z)throw Error('Tile coordinates must fit the chosen zoom (0–12).');
      const info=engine.computeTileInfo(engine.parseSvgViewBox(result.svg),recipe.burg.population,engine.declaredMetersPerUnit(result.svg));
      self.postMessage({id:data.id,action:'tile',svg:engine.cropSvgToTile(result.svg,info,z,x,y,512),info});return;
    }
    if(data.action!=='generate')throw Error('Unknown generator action.');
    {
    const nextRecipe=data.recipe;const village=validate(nextRecipe);
    const recipe=nextRecipe;
    const options={seed:recipe.seed,svg:{...(recipe.svg||{})},geojson:{...(recipe.geojson||{})},village:{...(recipe.village||{})}};
    if(recipe.palette&&!village){if(!engine.PALETTES[recipe.palette])throw Error('Unknown city palette.');options.svg.palette=engine.PALETTES[recipe.palette];}
    if(recipe.villageTheme&&village)options.village.theme=engine.villageThemeFor(recipe.villageTheme);
    if(recipe.assetSet&&!village){const sets={default:undefined,schematic:engine.SCHEMATIC_SET,refined:engine.REFINED_SET,settlement:engine.SETTLEMENT_SET};if(!(recipe.assetSet in sets))throw Error('Unknown artwork set.');options.svg.assetSet=sets[recipe.assetSet];}
    if(recipe.skin)options.skin=engine.createSkin(recipe.skin);
    if(options.svg.padding!==undefined&&options.geojson.padding!==undefined&&options.svg.padding!==options.geojson.padding)throw Error('SVG and GeoJSON padding must match.');
    if(options.geojson.padding!==undefined)options.svg.padding=options.geojson.padding;
    if(options.svg.padding!==undefined)options.geojson.padding=options.svg.padding;
    let nextResult;
    if(recipe.engine==='city')nextResult={kind:'settlement',...engine.generateFromBurg(recipe.burg,options)};
    else nextResult=engine.generateSettlement(recipe.burg,options);
    const result=nextResult;
    const nextSemantic=result.kind==='settlement'?engine.buildScene(result.model,{shift:result.originShift,padding:options.svg.padding}):null;
    result.geojson.metadata.atlas_generator={version:1,engine_version:engine.SETTLEMAKER_VERSION,recipe};
    commit(result,recipe,nextSemantic);
    self.postMessage({id:data.id,action:'generate',source:{format:'atlas-settlement-source',version:1,svg:result.svg,geojson:result.geojson},semantic:nextSemantic,diagnostics:{kind:result.kind,degraded:result.degradedFlags,water:result.waterContextResult,originShift:result.originShift,metadata:result.geojson.metadata}});
    }
  }catch(error){self.postMessage({id:data.id,error:error.message,water:error.waterContextResult});}
};

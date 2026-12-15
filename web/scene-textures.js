/* Procedural battle-map textures, drawn here from nothing but a seed: cobbles,
   flagstones, planks, grass, sand and water. Each is one seamless square tile
   (whatever leaves one edge comes back in at the other), kept in a scene as an
   ordinary PNG artwork and repeated on the sheet's grid by a tiling texture
   (world/map_objects.py tiled_art), so the editor, the rendered picture and
   the SVG export all draw the same floor. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasSceneTextures=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const SIZE=512,SPAN=4;
  /* What each texture is and how many grid cells one course spans. */
  const KINDS={
    cobbles:{name:'Cobbles',cells:1.5},
    flagstones:{name:'Flagstones',cells:2},
    planks:{name:'Planks',cells:2},
    grass:{name:'Grass',cells:2},
    dirt:{name:'Dirt',cells:2},
    sand:{name:'Sand',cells:2},
    water:{name:'Water',cells:3},
    deep_water:{name:'Deep water',cells:3},
  };

  // The studio loads its scripts classically. Share the same registered
  // catalogue as city workers, without a JSON module or top-level await.
  let materials,styles;
  const node=typeof module!=='undefined'&&module.exports;
  const loaded=node?null:Promise.all([import('./materials/register.js'),import('./cartovox-city-art-styles.js'),import('./cartovox-walls.js')])
    .then(([,art])=>{materials=globalThis.CartoVoxMaterials;styles=art;});
  if(node)materials=require('./cartovox-materials.js');
  function lookFor(appearance){
    if(!styles)return node?require('./looks/plan.json'):null;
    const key=appearance?.art_direction;
    if(key&&Object.hasOwn(styles.STYLES,key))return styles.styleFor(key);
    // A printed city look such as Old map carries its paper and ink into
    // a custom scene, even when it has no named art direction.
    const spec=appearance?.scene;
    return Object.values(styles.STYLES).find(s=>s.paper===spec?.background&&s.ink===spec?.color)||styles.styleFor('adventure');
  }
  function identifier(kind){
    if(!Object.hasOwn(KINDS,kind))throw Error(t('Unknown scene texture.'));
    return materials.resolve(kind,'scene');
  }
  function shapes(kind,seed=1,look=lookFor()){
    const v=materials.vector(identifier(kind),{look,seed,span:SPAN});
    return Object.assign(v.marks,{size:v.size,base:materials.colours(identifier(kind),look).base});
  }
  function paint(context,marks){
    context.save();
    context.fillStyle=marks.base;
    context.fillRect(0,0,SIZE,SIZE);
    materials.paint(context,{marks,size:marks.size},SIZE);
    context.restore();
  }
  function png(kind,seed=1,look=lookFor()){
    return materials.bake(identifier(kind),{look,seed,cells:SPAN*KINDS[kind].cells,span:SPAN,pxPerSquare:SIZE/(SPAN*KINDS[kind].cells)}).png;
  }
  function asset(kind,name=KINDS[kind].name,appearance){
    const look=lookFor(appearance);
    return {id:`scene-texture-${kind.replace('_','-')}-${look.id}`,name,pack:'Scene textures',tags:'texture procedural floor',data:png(kind,1,look)};
  }
  // Bake four courses along each axis. Their physical size on the grid
  // stays the same. Old scenes still own their original PNG and repeat.
  function tile(kind,columns){return Math.round(Math.max(.5,Math.min(100,SPAN*KINDS[kind].cells*100/columns))*1e4)/1e4;}

  return {SIZE,KINDS,shapes,paint,png,asset,tile,lookFor,ready:()=>loaded};
}));

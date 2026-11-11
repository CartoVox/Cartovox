/* Object style snapshots contain only appearance values, never identity or geometry. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasObjectStyle=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const FIELDS={colors:['stroke','fill'],lines:['width','dash','cap','join'],opacity:['opacity'],effects:['blur','shadow','shadow_blur','shadow_x','shadow_y','shadow_color'],blend:['blend']};
  const LABELS={colors:'Colors',lines:'Line settings',opacity:'Opacity',effects:'Soft edges and shadow',blend:'Blend mode'};
  function capture(item){const values={};for(const keys of Object.values(FIELDS))for(const key of keys)values[key]=item[key]??({cap:'auto',join:'round'}[key]);return {name:item.name,values};}
  function transfer(snapshot,items,groups){
    if(!snapshot||!snapshot.values)throw Error(t('Copy an object style first.'));
    if(!Array.isArray(groups)||!groups.length||new Set(groups).size!==groups.length||groups.some(group=>!Object.hasOwn(FIELDS,group)))throw Error(t('Choose at least one style property group.'));
    const keys=groups.flatMap(group=>FIELDS[group]);
    if(keys.some(key=>!Object.hasOwn(snapshot.values,key)))throw Error(t('The copied style is incomplete. Copy it again.'));
    return items.map(item=>{const result={...item};for(const key of keys)result[key]=snapshot.values[key];return result;});
  }
  return {FIELDS,LABELS,capture,transfer};
}));

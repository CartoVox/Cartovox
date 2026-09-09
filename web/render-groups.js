/* Bounded group ancestry; geometry stays in absolute canvas coordinates. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderGroups=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const MAX_DEPTH=8;
  const path=item=>item.group_path?.length?[...item.group_path]:item.group?[item.group]:[];
  const inside=(item,scope=[])=>scope.every((id,i)=>path(item)[i]===id);
  const key=(item,depth=0)=>path(item)[depth]||'';
  function assign(item,value){item.group=value[0]||'';item.group_path=value.length>1?[...value]:[];return item;}
  function validate(items){
    const parents=new Map();
    for(const item of items){
      const raw=item.group_path===undefined?[]:item.group_path;
      if(!Array.isArray(raw)||raw.length>MAX_DEPTH||raw.some(id=>typeof id!=='string'||! /^[a-zA-Z0-9_-]{1,80}$/.test(id))
        ||new Set(raw).size!==raw.length||(raw.length&&raw[0]!==item.group))throw Error('Invalid group ancestry. Use at most eight levels with matching outer groups.');
      const chain=path(item);
      chain.forEach((id,i)=>{const parent=JSON.stringify(chain.slice(0,i));if(parents.has(id)&&parents.get(id)!==parent)throw Error('A group cannot have conflicting parents.');parents.set(id,parent);});
    }
    return items;
  }
  function members(items,item,scope=[]){const group=key(item,scope.length);return items.filter(o=>inside(o,scope)&&(group?key(o,scope.length)===group:o.id===item.id));}
  function complete(items,selected,scope=[]){
    if(!selected.length||selected.some(o=>!inside(o,scope)))return false;
    const ids=new Set(selected.map(o=>o.id)),groups=new Set(selected.map(o=>key(o,scope.length)).filter(Boolean));
    return items.every(o=>!inside(o,scope)||!groups.has(key(o,scope.length))||ids.has(o.id));
  }
  function group(items,selected,scope=[],id){
    if(!complete(items,selected,scope))throw Error('Select complete groups before grouping.');
    const units=new Set(selected.map(o=>key(o,scope.length)||'object:'+o.id));
    if(units.size<2)throw Error('Select at least two objects or groups to combine.');
    const ids=new Set(selected.map(o=>o.id));
    const result=items.map(o=>ids.has(o.id)?assign({...o},[...scope,id,...path(o).slice(scope.length)]):o);
    return validate(result);
  }
  function ungroup(items,selected,scope=[]){
    if(!complete(items,selected,scope))throw Error('Select complete groups before ungrouping.');
    const ids=new Set(selected.map(o=>o.id));
    return validate(items.map(o=>ids.has(o.id)?assign({...o},[...scope,...path(o).slice(scope.length+1)]):o));
  }
  function remap(items,uuid,depth=0){const ids=new Map();return items.map(o=>assign({...o},path(o).map((id,i)=>{if(i<depth)return id;if(!ids.has(id))ids.set(id,uuid());return ids.get(id);})));}
  return {MAX_DEPTH,path,inside,key,assign,validate,members,complete,group,ungroup,remap};
}));

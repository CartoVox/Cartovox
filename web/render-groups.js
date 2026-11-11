/* Bounded group ancestry; geometry stays in absolute canvas coordinates. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderGroups=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const MAX_DEPTH=8;
  const path=item=>item.group_path?.length?[...item.group_path]:item.group?[item.group]:[];
  const inside=(item,scope=[])=>scope.every((id,i)=>path(item)[i]===id);
  const key=(item,depth=0)=>path(item)[depth]||'';
  const names=item=>path(item).map((_,i)=>item.group_names?.[i]||'');
  function assign(item,value){const labels=new Map(path(item).map((id,i)=>[id,names(item)[i]]));item.group=value[0]||'';item.group_path=value.length>1?[...value]:[];const result=value.map(id=>labels.get(id)||'');item.group_names=result.some(Boolean)?result:[];return item;}
  function validate(items){
    const parents=new Map(),labels=new Map();
    for(const item of items){
      const raw=item.group_path===undefined?[]:item.group_path;
      if(!Array.isArray(raw)||raw.length>MAX_DEPTH||raw.some(id=>typeof id!=='string'||! /^[a-zA-Z0-9_-]{1,80}$/.test(id))
        ||new Set(raw).size!==raw.length||(raw.length&&raw[0]!==item.group))throw Error(t('Invalid group ancestry. Use at most eight levels with matching outer groups.'));
      const chain=path(item),titles=item.group_names===undefined?[]:item.group_names;
      if(!Array.isArray(titles)||(titles.length&&titles.length!==chain.length)||titles.some(v=>typeof v!=='string'||v.length>80||/[\x00-\x1f]/.test(v)))throw Error(t('Invalid group names. Use one printable name up to 80 characters per ancestor.'));
      chain.forEach((id,i)=>{const title=(titles[i]||'').trim();if(title){if(labels.has(id)&&labels.get(id)!==title)throw Error(t('A group cannot have conflicting names.'));labels.set(id,title);}});
      chain.forEach((id,i)=>{const parent=JSON.stringify(chain.slice(0,i));if(parents.has(id)&&parents.get(id)!==parent)throw Error(t('A group cannot have conflicting parents.'));parents.set(id,parent);});
    }
    for(const item of items){const titles=path(item).map(id=>labels.get(id)||'');item.group_names=titles.some(Boolean)?titles:[];}
    return items;
  }
  function members(items,item,scope=[]){const group=key(item,scope.length);return items.filter(o=>inside(o,scope)&&(group?key(o,scope.length)===group:o.id===item.id));}
  function complete(items,selected,scope=[]){
    if(!selected.length||selected.some(o=>!inside(o,scope)))return false;
    const ids=new Set(selected.map(o=>o.id)),groups=new Set(selected.map(o=>key(o,scope.length)).filter(Boolean));
    return items.every(o=>!inside(o,scope)||!groups.has(key(o,scope.length))||ids.has(o.id));
  }
  function group(items,selected,scope=[],id){
    if(!complete(items,selected,scope))throw Error(t('Select complete groups before grouping.'));
    const units=new Set(selected.map(o=>key(o,scope.length)||'object:'+o.id));
    if(units.size<2)throw Error(t('Select at least two objects or groups to combine.'));
    const ids=new Set(selected.map(o=>o.id));
    const result=items.map(o=>ids.has(o.id)?assign({...o},[...scope,id,...path(o).slice(scope.length)]):o);
    return validate(result);
  }
  function ungroup(items,selected,scope=[]){
    if(!complete(items,selected,scope))throw Error(t('Select complete groups before ungrouping.'));
    const ids=new Set(selected.map(o=>o.id));
    return validate(items.map(o=>ids.has(o.id)?assign({...o},[...scope,...path(o).slice(scope.length+1)]):o));
  }
  function remap(items,uuid,depth=0){const ids=new Map();return items.map(o=>{const labels=names(o),copy=assign({...o},path(o).map((id,i)=>{if(i<depth)return id;if(!ids.has(id))ids.set(id,uuid());return ids.get(id);}));copy.group_names=labels.some(Boolean)?labels:[];return copy;});}
  function rename(items,id,title){
    if(typeof title!=='string'||title.length>80||/[\x00-\x1f]/.test(title))throw Error(t('Use a printable group name up to 80 characters.'));
    if(!items.some(o=>path(o).includes(id)))throw Error(t('Choose an existing group.'));
    return validate(items.map(o=>{const chain=path(o),labels=names(o),index=chain.indexOf(id);if(index<0)return {...o};labels[index]=title.trim();return {...o,group_names:labels.some(Boolean)?labels:[]};}));
  }
  function reparent(items,id,parent=''){
    const rows=catalogue(items),source=rows.find(row=>row.id===id),target=rows.find(row=>row.id===parent);
    if(!source)throw Error(t('Choose an existing group to move.'));
    if(parent&&!target)throw Error(t('Choose an existing parent group.'));
    if(target?.path.includes(id))throw Error(t('A group cannot move into itself or its descendants.'));
    if((source.path.at(-2)||'')===parent)return items.map(o=>({...o}));
    if(source.items.some(o=>o.locked)||target?.items.some(o=>o.locked))throw Error(t('Unlock the source and destination artwork before moving groups.'));
    const prefix=target?.path||[],depth=source.path.length-1;
    if(source.items.some(o=>prefix.length+path(o).length-depth>MAX_DEPTH))throw Error(t('This move would exceed eight group levels.'));
    const prefixNames=prefix.map(id=>rows.find(row=>row.id===id).name||'');
    return validate(items.map(o=>{
      const chain=path(o);if(!chain.includes(id))return {...o};
      const copy=assign({...o},[...prefix,...chain.slice(depth)]),labels=[...prefixNames,...names(o).slice(depth)];
      copy.group_names=labels.some(Boolean)?labels:[];return copy;
    }));
  }
  function catalogue(items){
    const rows=new Map(),children=new Map();
    for(const item of items)path(item).forEach((id,i)=>{if(!rows.has(id)){const chain=path(item).slice(0,i+1),row={id,path:chain,name:names(item)[i],index:rows.size+1,items:[]};rows.set(id,row);const parent=chain.at(-2)||'';if(!children.has(parent))children.set(parent,[]);children.get(parent).push(row);}rows.get(id).items.push(item);});
    const result=[];function visit(parent){for(const row of children.get(parent)||[]){row.title=row.name||t('Group {number}',{number:row.index});row.breadcrumb=row.path.map(id=>rows.get(id).name||t('Group {number}',{number:rows.get(id).index})).join(' › ');result.push(row);visit(row.id);}}visit('');return result;
  }
  function navigation(items,collapsed=new Set(),query='') {
    const rows=catalogue(items),siblings=new Map();
    for(const row of rows){const parent=row.path.at(-2)||'';if(!siblings.has(parent))siblings.set(parent,[]);siblings.get(parent).push(row);}
    for(const children of siblings.values())children.forEach((row,index)=>{row.position=index+1;row.siblings=children.length;row.children=(siblings.get(row.id)||[]).length;});
    const search=query.trim().toLowerCase();
    return {rows,visible:rows.filter(row=>search?row.breadcrumb.toLowerCase().includes(search):!row.path.slice(0,-1).some(id=>collapsed.has(id)))};
  }
  return {reparent,navigation,MAX_DEPTH,path,names,inside,key,assign,validate,members,complete,group,ungroup,remap,rename,catalogue};
}));

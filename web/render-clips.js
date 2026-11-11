/* Saved clipping masks: a closed outline on the sheet that objects and groups
   are cut to, mirroring world/map_clips.py. A mask is kept in percent of the
   sheet, so it stays put while the artwork clipped to it moves beneath it. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderClips=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  // Interface text in the reader's language (web/interface-language.js).
  const uiText=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const MAX_MASKS=32,MAX_POINTS=256,MAX_RINGS=32,MAX_VERTICES=1024,MAX_COMPOUND_VERTICES=8192,LOW=-100,HIGH=200;
  const curves=typeof module!=='undefined'&&module.exports?require('./render-curves.js'):globalThis.AtlasRenderCurves;
  const IDENTIFIER=/^[a-zA-Z0-9_-]{1,80}$(?![\s\S])/;
  const compoundName=name=>name.replace(/^[\x09-\x0d\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\x09-\x0d\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/g,'');
  const isNumber=v=>['number','string'].includes(typeof v)&&String(v).trim()!==''&&Number.isFinite(Number(v));
  function validateRings(value){
    if(!Array.isArray(value)||value.length<1||value.length>MAX_RINGS)throw Error(t('Compound clipping masks need 1–32 rings.'));
    if(value.some(r=>!Array.isArray(r)||r.length<3||r.length>MAX_POINTS))throw Error(t('Compound clipping rings need 3–256 points each.'));
    if(value.reduce((n,r)=>n+r.length,0)>MAX_VERTICES)throw Error(t('Compound clipping masks are limited to 1024 points.'));
    const rings=value.map(r=>r.map(p=>{
      if(!Array.isArray(p)||p.length!==2||p.some(v=>!['number','string'].includes(typeof v)||typeof v==='string'&&!/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(v.replace(/^[ \t\n\r\f\v]+|[ \t\n\r\f\v]+$/g,''))||!Number.isFinite(Number(v))||Number(v)<LOW||Number(v)>HIGH))throw Error(t('Compound clipping points must be finite decimal numbers within one sheet of the canvas.'));
      return p.map(Number);
    }));
    curves.validateRings(rings.map(r=>r.map(p=>p.map(v=>(v-50)/150))),'polygon',[],[]);
    return rings;
  }
  function validate(value=[]){
    if(value===null)return [];
    if(!Array.isArray(value)||value.length>MAX_MASKS)throw Error(t('Use at most {count} clipping masks.',{count:MAX_MASKS}));
    if(value.reduce((n,m)=>n+(Array.isArray(m?.rings)?m.rings.reduce((n,r)=>n+(Array.isArray(r)?r.length:0),0):0),0)>MAX_COMPOUND_VERTICES)throw Error(t('Composition compound clipping masks are limited to 8192 points.'));
    const ids=new Set();
    return value.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||!['id,name,points','id,name,rings'].includes(Object.keys(raw).sort().join(',')))throw Error(t('Invalid clipping mask.'));
      if(typeof raw.id!=='string'||!IDENTIFIER.test(raw.id)||ids.has(raw.id))throw Error(t('Invalid or duplicate clipping mask ID.'));
      const compound='rings' in raw,name=typeof raw.name==='string'?(compound?compoundName(raw.name):raw.name.trim()):'';
      if(typeof raw.name!=='string'||!name||(compound?Array.from(raw.name).length:raw.name.length)>80||/[\x00-\x1f]/.test(raw.name))throw Error(t('Clipping masks need a printable name of 1–80 characters.'));
      if(compound){const rings=validateRings(raw.rings);ids.add(raw.id);return {id:raw.id,name,rings};}
      if(!Array.isArray(raw.points)||raw.points.length<3||raw.points.length>MAX_POINTS)throw Error(t('A clipping mask is an outline of 3–{count} points.',{count:MAX_POINTS}));
      const points=raw.points.map(p=>{
        if(!Array.isArray(p)||p.length!==2||p.some(v=>typeof v==='boolean'||!isNumber(v)||Number(v)<LOW||Number(v)>HIGH))throw Error(t('Clipping mask points must lie within one sheet of the canvas.'));
        return p.map(Number);
      });
      ids.add(raw.id);
      return {id:raw.id,name:raw.name.trim(),points};
    });
  }
  /* Every clip an object or a group names must be a saved mask. */
  function checkUses(items,groups,masks){
    const known=new Set(masks.map(mask=>mask.id));
    if(items.some(item=>item.clip&&!known.has(item.clip)))throw Error(t('An object is clipped to a missing clipping mask.'));
    if(Object.values(groups||{}).some(flags=>flags.clip&&!known.has(flags.clip)))throw Error(t('A group is clipped to a missing clipping mask.'));
  }
  /* The outline a shape would give a mask, in percent of the sheet: a
     drawing's own points (its curves sampled), else its symbol's first closed
     outline, else its first line closed up. `toSheet` is the object's own
     frame on the 1000-unit sheet (render-transforms.js). */
  function outlineOf(item,symbolPaths,toSheet,height,sample=null){
    if(item?.rings?.length)throw Error('Compound outlines need rings; use geometryOf to preserve their holes.');
    if(!item||item.kind==='art')throw Error(t('Choose a drawn shape, not an image, to make a clipping mask.'));
    let local;
    if(['path','polygon'].includes(item.kind)&&item.points?.length)local=item.handles?.length&&sample?sample(item):item.points;
    else{const paths=symbolPaths(item);local=(paths.find(p=>p.closed)||paths[0])?.points;}
    if(!local||local.length<3)throw Error(t('This shape has no outline to cut with. Choose a polygon, rectangle, ellipse or symbol.'));
    const points=local.slice(0,MAX_POINTS).map(p=>{const at=toSheet(item,p,height);return [at.x/10,at.y*100/height];});
    if(points.some(p=>p.some(v=>v<LOW||v>HIGH)))throw Error(t('This shape reaches more than one sheet beyond the canvas.'));
    return points;
  }
  function geometryOf(item,symbolPaths,toSheet,height,sample=null){
    if(!item?.rings?.length)return {points:outlineOf(item,symbolPaths,toSheet,height,sample)};
    // Validate the source before transforming; never truncate rings. Curved
    // rings are traced as straight edges within a quarter of a sheet unit.
    const local=curves.validateRings(item.rings,item.kind,item.points||[],item.handles||[]);
    const handles=curves.validateRingHandles(item.ring_handles||[],local);
    const rings=curves.flattenRings(local,handles,p=>{const at=toSheet(item,p,height);return [at.x,at.y];}).map(r=>r.map(([x,y])=>[x/10,y*100/height]));
    return {rings:validateRings(rings)};
  }
  const svgPoints=(mask,height)=>mask.points.map(([x,y])=>`${x*10},${y*height/100}`).join(' ');
  const svgPath=(mask,height)=>curves.ringsPath(mask.rings.map(r=>r.map(([x,y])=>[x*10,y*height/100])));
  function uses(items,groups){return new Set([...items.map(item=>item.clip),...Object.values(groups||{}).map(flags=>flags.clip)].filter(Boolean));}
  /* One clipPath per mask something uses, as the SVG export writes them. */
  function defs(svg,parent,masks,used,height,prefix='editor-clip-'){
    for(const mask of masks){
      if(!used.has(mask.id))continue;
      const clip=svg('clipPath',{id:prefix+mask.id,clipPathUnits:'userSpaceOnUse'},parent);
      if(mask.rings)svg('path',{d:svgPath(mask,height),'fill-rule':'evenodd','clip-rule':'evenodd'},clip);
      else svg('polygon',{points:svgPoints(mask,height)},clip);
    }
  }
  /* The Clipping masks panel. `ctx` is the object editor's own view of the
     composition: every change goes through its `change`, so it is one Undo
     step validated like any other edit. */
  function panel(ctx){
    const doc=ctx.document,node=id=>doc.getElementById(id),listeners=[];
    let chosen='';
    const masks=()=>ctx.appearance().clip_masks||[];
    const status=text=>{if(node('render-clip-status'))node('render-clip-status').textContent=text;};
    const mask=()=>masks().find(m=>m.id===chosen);
    const users=id=>ctx.objects().filter(o=>o.clip===id).length+Object.values(ctx.appearance().object_groups||{}).filter(f=>f.clip===id).length;
    function sync(){
      const list=node('render-clip-mask');if(!list)return;
      if(!masks().some(m=>m.id===chosen))chosen=masks().at(-1)?.id||'';
      list.replaceChildren(...masks().map(m=>{const o=doc.createElement('option');o.value=m.id;const n=users(m.id);o.textContent=`${m.name} · ${n?uiText('clips {count}',{count:n}):uiText('unused')}`;return o;}));
      list.value=chosen;list.disabled=!masks().length;
      const item=ctx.current(),selected=ctx.chosen(),group=ctx.selectedGroupId(),blocked=ctx.blocked();
      node('btn-clip-save').disabled=!item||item.kind==='art'||masks().length>=MAX_MASKS;
      node('btn-clip-objects').disabled=!chosen||!selected.length||blocked;
      node('btn-clip-group').disabled=!chosen||!group||blocked;
      node('btn-clip-release').disabled=blocked||!(selected.some(o=>o.clip)||(group&&ctx.appearance().object_groups?.[group]?.clip));
      node('btn-clip-rename').disabled=!chosen;node('btn-clip-delete').disabled=!chosen;
    }
    function save(){
      const item=ctx.current();if(!item)return;
      try{
        const geometry=ctx.geometry(item),id=ctx.uuid(),name=node('render-clip-name').value.trim()||`Mask ${masks().length+1}`;
        if(ctx.change(()=>{ctx.appearance().clip_masks=[...masks(),{id,name,...geometry}];},'save clipping mask')){
          chosen=id;node('render-clip-name').value='';sync();
          status(uiText('{name} saved from {source}.',{name,source:item.name})+(item.ring_handles?.some(h=>h.length)?' '+uiText('Its curves were traced as short straight edges, so the mask is straight-edged.'):'')+' '+uiText('Clip objects or a group to it; the shape itself is unchanged and can be deleted.'));
        }
      }catch(error){status(error.message);}
    }
    function clipObjects(){
      const target=mask(),selected=ctx.chosen();if(!target||!selected.length)return;
      const ids=new Set(selected.map(o=>o.id));
      if(ctx.change(()=>ctx.objects().forEach(o=>{if(ids.has(o.id))o.clip=target.id;}),'clip artwork to a mask'))
        status(selected.length===1?uiText('1 object cut to {mask}. Undo takes it back.',{mask:target.name}):uiText('{count} objects cut to {mask}. Undo takes it back.',{count:selected.length,mask:target.name}));
    }
    function clipGroup(){
      const target=mask(),group=ctx.selectedGroupId();if(!target||!group)return;
      if(ctx.change(()=>{const flags={...(ctx.appearance().object_groups||{})};flags[group]={visible:true,locked:false,...(flags[group]||{}),clip:target.id};ctx.appearance().object_groups=flags;},'clip artwork group to a mask'))
        status(uiText('The selected group is drawn as one picture and cut to {mask}. Undo takes it back.',{mask:target.name}));
    }
    function release(){
      const selected=new Set(ctx.chosen().map(o=>o.id)),group=ctx.selectedGroupId();
      if(ctx.change(()=>{
        ctx.objects().forEach(o=>{if(selected.has(o.id))o.clip='';});
        const flags={...(ctx.appearance().object_groups||{})};
        if(group&&flags[group]){const {clip,...rest}=flags[group];flags[group]=rest;}
        ctx.appearance().object_groups=flags;
      },'remove clipping'))status(uiText('Clipping removed from the selection. The saved mask is kept for other artwork.'));
    }
    function rename(){
      const target=mask(),name=node('render-clip-name').value.trim();if(!target)return;
      if(!name){status(uiText('Type the new name in Mask name first.'));return;}
      if(ctx.change(()=>{ctx.appearance().clip_masks=masks().map(m=>m.id===target.id?{...m,name}:m);},'rename clipping mask')){node('render-clip-name').value='';status(uiText('Mask renamed {name}.',{name}));}
    }
    function remove(){
      const target=mask();if(!target)return;const count=users(target.id);
      if(ctx.change(()=>{
        ctx.appearance().clip_masks=masks().filter(m=>m.id!==target.id);
        ctx.objects().forEach(o=>{if(o.clip===target.id)o.clip='';});
        const flags={};for(const [id,f] of Object.entries(ctx.appearance().object_groups||{})){if(f.clip===target.id){const {clip,...rest}=f;flags[id]=rest;}else flags[id]=f;}
        ctx.appearance().object_groups=flags;
      },'delete clipping mask'))status(!count?uiText('{mask} deleted. Undo brings it back.',{mask:target.name}):count===1?uiText('{mask} deleted; 1 clipped item is drawn whole again. Undo brings it back.',{mask:target.name}):uiText('{mask} deleted; {count} clipped items are drawn whole again. Undo brings it back.',{mask:target.name,count}));
    }
    /* An editor guide only: the chosen mask's outline, never saved or exported. */
    function overlay(svg,stage,height){
      const target=mask();if(!target||!node('render-clip-outline')?.checked)return;
      svg(target.rings?'path':'polygon',{'data-clip-outline':target.id,...(target.rings?{d:svgPath(target,height)}:{points:svgPoints(target,height)}),fill:'none',stroke:'#b33fa6','stroke-width':1.5,
        'stroke-dasharray':'6 4','vector-effect':'non-scaling-stroke','pointer-events':'none'},stage);
    }
    function listen(id,type,fn){const el=node(id);if(!el)return;el.addEventListener(type,fn);listeners.push([el,type,fn]);}
    function init(){
      listen('btn-clip-save','click',save);listen('btn-clip-objects','click',clipObjects);listen('btn-clip-group','click',clipGroup);
      listen('btn-clip-release','click',release);listen('btn-clip-rename','click',rename);listen('btn-clip-delete','click',remove);
      listen('render-clip-mask','change',event=>{chosen=event.target.value;sync();ctx.draw();});
      listen('render-clip-outline','change',()=>ctx.draw());
    }
    function dispose(){listeners.splice(0).forEach(([el,type,fn])=>el.removeEventListener(type,fn));}
    return {init,sync,overlay,dispose};
  }
  return {MAX_MASKS,MAX_POINTS,MAX_RINGS,MAX_VERTICES,MAX_COMPOUND_VERTICES,validate,validateRings,checkUses,outlineOf,geometryOf,uses,defs,svgPoints,svgPath,panel};
}));

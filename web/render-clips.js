/* Saved clipping masks: a closed outline on the sheet that objects and groups
   are cut to, mirroring world/map_clips.py. A mask is kept in percent of the
   sheet, so it stays put while the artwork clipped to it moves beneath it. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderClips=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const MAX_MASKS=32,MAX_POINTS=256,LOW=-100,HIGH=200;
  const IDENTIFIER=/^[a-zA-Z0-9_-]{1,80}$/;
  const isNumber=v=>['number','string'].includes(typeof v)&&String(v).trim()!==''&&Number.isFinite(Number(v));
  function validate(value=[]){
    if(value===null)return [];
    if(!Array.isArray(value)||value.length>MAX_MASKS)throw Error(`Use at most ${MAX_MASKS} clipping masks.`);
    const ids=new Set();
    return value.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).sort().join(',')!=='id,name,points')throw Error('Invalid clipping mask.');
      if(typeof raw.id!=='string'||!IDENTIFIER.test(raw.id)||ids.has(raw.id))throw Error('Invalid or duplicate clipping mask ID.');
      if(typeof raw.name!=='string'||!raw.name.trim()||raw.name.length>80||/[\x00-\x1f]/.test(raw.name))throw Error('Clipping masks need a printable name of 1–80 characters.');
      if(!Array.isArray(raw.points)||raw.points.length<3||raw.points.length>MAX_POINTS)throw Error(`A clipping mask is an outline of 3–${MAX_POINTS} points.`);
      const points=raw.points.map(p=>{
        if(!Array.isArray(p)||p.length!==2||p.some(v=>typeof v==='boolean'||!isNumber(v)||Number(v)<LOW||Number(v)>HIGH))throw Error('Clipping mask points must lie within one sheet of the canvas.');
        return p.map(Number);
      });
      ids.add(raw.id);
      return {id:raw.id,name:raw.name.trim(),points};
    });
  }
  /* Every clip an object or a group names must be a saved mask. */
  function checkUses(items,groups,masks){
    const known=new Set(masks.map(mask=>mask.id));
    if(items.some(item=>item.clip&&!known.has(item.clip)))throw Error('An object is clipped to a missing clipping mask.');
    if(Object.values(groups||{}).some(flags=>flags.clip&&!known.has(flags.clip)))throw Error('A group is clipped to a missing clipping mask.');
  }
  /* The outline a shape would give a mask, in percent of the sheet: a
     drawing's own points (its curves sampled), else its symbol's first closed
     outline, else its first line closed up. `toSheet` is the object's own
     frame on the 1000-unit sheet (render-transforms.js). */
  function outlineOf(item,symbolPaths,toSheet,height,sample=null){
    if(item?.rings?.length)throw Error('Compound clipping masks are unsupported; their rings and holes were kept unchanged.');
    if(!item||item.kind==='art')throw Error('Choose a drawn shape, not an image, to make a clipping mask.');
    let local;
    if(['path','polygon'].includes(item.kind)&&item.points?.length)local=item.handles?.length&&sample?sample(item):item.points;
    else{const paths=symbolPaths(item);local=(paths.find(p=>p.closed)||paths[0])?.points;}
    if(!local||local.length<3)throw Error('This shape has no outline to cut with. Choose a polygon, rectangle, ellipse or symbol.');
    const points=local.slice(0,MAX_POINTS).map(p=>{const at=toSheet(item,p,height);return [at.x/10,at.y*100/height];});
    if(points.some(p=>p.some(v=>v<LOW||v>HIGH)))throw Error('This shape reaches more than one sheet beyond the canvas.');
    return points;
  }
  const svgPoints=(mask,height)=>mask.points.map(([x,y])=>`${x*10},${y*height/100}`).join(' ');
  function uses(items,groups){return new Set([...items.map(item=>item.clip),...Object.values(groups||{}).map(flags=>flags.clip)].filter(Boolean));}
  /* One clipPath per mask something uses, as the SVG export writes them. */
  function defs(svg,parent,masks,used,height,prefix='editor-clip-'){
    for(const mask of masks){
      if(!used.has(mask.id))continue;
      const clip=svg('clipPath',{id:prefix+mask.id,clipPathUnits:'userSpaceOnUse'},parent);
      svg('polygon',{points:svgPoints(mask,height)},clip);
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
      list.replaceChildren(...masks().map(m=>{const o=doc.createElement('option');o.value=m.id;const n=users(m.id);o.textContent=`${m.name} · ${n?`clips ${n}`:'unused'}`;return o;}));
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
        const points=ctx.outline(item),id=ctx.uuid(),name=node('render-clip-name').value.trim()||`Mask ${masks().length+1}`;
        if(ctx.change(()=>{ctx.appearance().clip_masks=[...masks(),{id,name,points}];},'save clipping mask')){
          chosen=id;node('render-clip-name').value='';sync();
          status(`${name} saved from ${item.name}. Clip objects or a group to it; the shape itself is unchanged and can be deleted.`);
        }
      }catch(error){status(error.message);}
    }
    function clipObjects(){
      const target=mask(),selected=ctx.chosen();if(!target||!selected.length)return;
      const ids=new Set(selected.map(o=>o.id));
      if(ctx.change(()=>ctx.objects().forEach(o=>{if(ids.has(o.id))o.clip=target.id;}),'clip artwork to a mask'))
        status(`${selected.length} object${selected.length===1?'':'s'} cut to ${target.name}. Undo takes it back.`);
    }
    function clipGroup(){
      const target=mask(),group=ctx.selectedGroupId();if(!target||!group)return;
      if(ctx.change(()=>{const flags={...(ctx.appearance().object_groups||{})};flags[group]={visible:true,locked:false,...(flags[group]||{}),clip:target.id};ctx.appearance().object_groups=flags;},'clip artwork group to a mask'))
        status(`The selected group is drawn as one picture and cut to ${target.name}. Undo takes it back.`);
    }
    function release(){
      const selected=new Set(ctx.chosen().map(o=>o.id)),group=ctx.selectedGroupId();
      if(ctx.change(()=>{
        ctx.objects().forEach(o=>{if(selected.has(o.id))o.clip='';});
        const flags={...(ctx.appearance().object_groups||{})};
        if(group&&flags[group]){const {clip,...rest}=flags[group];flags[group]=rest;}
        ctx.appearance().object_groups=flags;
      },'remove clipping'))status('Clipping removed from the selection. The saved mask is kept for other artwork.');
    }
    function rename(){
      const target=mask(),name=node('render-clip-name').value.trim();if(!target)return;
      if(!name){status('Type the new name in Mask name first.');return;}
      if(ctx.change(()=>{ctx.appearance().clip_masks=masks().map(m=>m.id===target.id?{...m,name}:m);},'rename clipping mask')){node('render-clip-name').value='';status(`Mask renamed ${name}.`);}
    }
    function remove(){
      const target=mask();if(!target)return;const count=users(target.id);
      if(ctx.change(()=>{
        ctx.appearance().clip_masks=masks().filter(m=>m.id!==target.id);
        ctx.objects().forEach(o=>{if(o.clip===target.id)o.clip='';});
        const flags={};for(const [id,f] of Object.entries(ctx.appearance().object_groups||{})){if(f.clip===target.id){const {clip,...rest}=f;flags[id]=rest;}else flags[id]=f;}
        ctx.appearance().object_groups=flags;
      },'delete clipping mask'))status(`${target.name} deleted${count?`; ${count} clipped item${count===1?' is':'s are'} drawn whole again`:''}. Undo brings it back.`);
    }
    /* An editor guide only: the chosen mask's outline, never saved or exported. */
    function overlay(svg,stage,height){
      const target=mask();if(!target||!node('render-clip-outline')?.checked)return;
      svg('polygon',{'data-clip-outline':target.id,points:svgPoints(target,height),fill:'none',stroke:'#b33fa6','stroke-width':1.5,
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
  return {MAX_MASKS,MAX_POINTS,validate,checkUses,outlineOf,uses,defs,svgPoints,panel};
}));

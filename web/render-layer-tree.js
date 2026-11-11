/* The drawing-layer tree: every layer, the groups nested inside it and their
   objects, top of the stack first, and the moves a drag in it makes.

   Groups exist through their objects (render-groups.js), so a group appears
   in each layer that holds some of its members, at the place of its topmost
   one there. An empty group made on purpose keeps its own record in
   object_groups (name, parents, layer) and sits at the top of its parent
   until something is dropped into it. A move rewrites the moved objects'
   layer, group ancestry and place in the stack, and nothing else. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasLayerTree=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const MAX_DEPTH=8;
  const chainOf=item=>item.group_path?.length?[...item.group_path]:item.group?[item.group]:[];
  const layerOf=item=>item.layer??'base';
  const containers=groups=>Object.entries(groups||{}).filter(([,flags])=>'layer' in flags).map(([id,flags])=>({id,parents:[],name:'',...flags}));

  /* Group names, and the numbered names the group navigator gives unnamed
     groups (first seen in stacking order), so both panels agree. */
  function titles(items,groups){
    const named=new Map(),number=new Map();
    for(const item of items)chainOf(item).forEach((id,i)=>{if(!number.has(id))number.set(id,number.size+1);const name=item.group_names?.[i];if(name&&!named.has(id))named.set(id,name);});
    for(const box of containers(groups)){if(!number.has(box.id))number.set(box.id,number.size+1);if(box.name)named.set(box.id,box.name);}
    return {name:id=>named.get(id)||'',title:id=>named.get(id)||t('Group {number}',{number:number.get(id)})};
  }
  function tree(items,layers,groups={}){
    const {title}=titles(items,groups),result=[];
    for(const layer of [...layers].reverse()){
      const node={kind:'layer',id:layer.id,key:'layer:'+layer.id,layer:layer.id,title:layer.name,path:[],children:[]};
      const found=new Map();
      for(const item of items.filter(value=>layerOf(value)===layer.id).reverse()){
        let list=node.children;const path=[];
        for(const id of chainOf(item)){
          path.push(id);
          if(!found.has(id)){const group={kind:'group',id,key:`group:${layer.id}:${id}`,layer:layer.id,title:title(id),path:[...path],children:[],empty:false};found.set(id,group);list.push(group);}
          list=found.get(id).children;
        }
        list.push({kind:'object',id:item.id,key:'object:'+item.id,layer:layer.id,title:item.name,path:chainOf(item),item,children:[]});
      }
      // Empty groups sit at the top of the deepest parent shown in this layer.
      for(const box of containers(groups).filter(value=>value.layer===layer.id).sort((a,b)=>a.parents.length-b.parents.length)){
        const parent=[...box.parents].reverse().map(id=>found.get(id)).find(Boolean);
        const group={kind:'group',id:box.id,key:`group:${layer.id}:${box.id}`,layer:layer.id,title:title(box.id),path:[...box.parents,box.id],children:[],empty:true};
        found.set(box.id,group);(parent?parent.children:node.children).unshift(group);
      }
      result.push(node);
    }
    return result;
  }
  function leaves(node){return node.kind==='object'?[node.id]:node.children.flatMap(leaves);}
  function find(nodes,key,parent=null){for(const node of nodes){if(node.key===key)return {node,parent,siblings:nodes};const hit=find(node.children,key,node);if(hit)return hit;}return null;}
  function rows(nodes,collapsed=new Set(),depth=1,out=[]){
    for(const node of nodes){out.push({...node,depth,objects:leaves(node).length});if(node.children.length&&!collapsed.has(node.key))rows(node.children,collapsed,depth+1,out);}
    return out;
  }
  /* Where a row lands: `above` or `below` another row among its siblings, or
     `inside` a group or layer, on top of what is there. */
  function move({objects,groups={},layers},sourceKey,targetKey,where){
    if(!['above','below','inside'].includes(where))throw Error(t('Choose above, below or inside a row.'));
    const nodes=tree(objects,layers,groups),source=find(nodes,sourceKey)?.node,target=find(nodes,targetKey)?.node;
    if(!source||!target)throw Error(t('That row is no longer in the tree. Try the move again.'));
    if(source.key===target.key)return null;
    if(source.kind==='layer'){
      if(target.kind!=='layer'||where==='inside')throw Error(t('Drop a layer above or below another layer.'));
      const rest=layers.filter(layer=>layer.id!==source.id),at=rest.findIndex(layer=>layer.id===target.id);
      // The tree lists the top layer first, so above means later in the stack.
      rest.splice(where==='above'?at+1:at,0,layers.find(layer=>layer.id===source.id));
      return {objects,object_groups:groups,object_layers:rest};
    }
    if(where==='inside'&&target.kind==='object')throw Error(t('Drop onto a group or a layer, or above or below an object.'));
    const into=where==='inside'||target.kind==='layer';
    const parent=into?target.path:target.kind==='object'?target.path:target.path.slice(0,-1),layer=target.layer;
    if(source.kind==='group'&&parent.includes(source.id))throw Error(t('A group cannot move into itself or one of its own groups.'));
    const {name}=titles(objects,groups);
    if(source.kind==='group'&&source.empty){
      // An empty group moves as its own record, with the empty groups inside it.
      const flags={...groups},prefix=parent.length+1+[...containers(groups)].reduce((deepest,box)=>box.parents.includes(source.id)?Math.max(deepest,box.parents.length-box.parents.indexOf(source.id)):deepest,0);
      if(prefix>MAX_DEPTH)throw Error(t('This move would go deeper than eight group levels.'));
      flags[source.id]={...flags[source.id],parents:[...parent],layer};
      for(const box of containers(groups))if(box.parents.includes(source.id))flags[box.id]={...flags[box.id],parents:[...parent,...box.parents.slice(box.parents.indexOf(source.id))],layer};
      return {objects,object_groups:flags,object_layers:layers};
    }
    const moving=new Set(leaves(source)),cut=source.kind==='group'?source.path.length-1:null;
    const place=item=>{
      const chain=cut===null?[...parent]:[...parent,...chainOf(item).slice(cut)];
      if(chain.length>MAX_DEPTH)throw Error(t('This move would go deeper than eight group levels.'));
      const labels=chain.map(id=>name(id));
      return {...item,layer,group:chain[0]||'',group_path:chain.length>1?chain:[],group_names:labels.some(Boolean)?labels:[]};
    };
    const moved=objects.filter(item=>moving.has(item.id)).map(place),rest=objects.filter(item=>!moving.has(item.id));
    const beside=new Set(into?(target.kind==='layer'?[]:leaves(target)):leaves(target));
    const at=rest.map((item,i)=>beside.has(item.id)?i:-1).filter(i=>i>=0);
    // Inside means on top of what is already there; above sits just over the
    // row's topmost object, below just under its lowest.
    const index=!at.length?(into&&target.kind==='layer'?topOf(rest,layers,layer):rest.length):into||where==='above'?Math.max(...at)+1:Math.min(...at);
    return {objects:[...rest.slice(0,index),...moved,...rest.slice(index)],object_groups:groups,object_layers:layers};
  }
  /* Just after the last object of a layer (or at the end): the top of it. */
  function topOf(items,layers,layer){const last=items.map((item,i)=>layerOf(item)===layer?i:-1).filter(i=>i>=0);return last.length?Math.max(...last)+1:items.length;}
  /* The focused row one step up or down among its siblings. */
  function nudge(state,key,direction){
    const nodes=tree(state.objects,state.layers,state.groups||{}),hit=find(nodes,key);
    if(!hit)throw Error(t('That row is no longer in the tree.'));
    const index=hit.siblings.indexOf(hit.node),next=hit.siblings[index+(direction<0?-1:1)];
    if(!next)return null;
    return move(state,key,next.key,direction<0?'above':'below');
  }
  function addEmpty(groups,{id,name='',parents=[],layer}){return {...groups,[id]:{visible:true,locked:false,name,parents:[...parents],layer}};}

  /* The Layer tree panel. `ctx` is the object editor's view: every move goes
     through its `change`, so it is one Undo step validated like any edit. */
  /* A tree longer than this shows only the rows in and near its scrolled
     view, each one line tall, with the rest stood in for by two spacers. */
  const VIRTUAL_FROM=400,ROW_HEIGHT=28,OVERSCAN=24,VIEW_HEIGHT=480;
  function panel(ctx){
    const doc=ctx.document,node=id=>doc.getElementById(id),listeners=[],collapsed=new Set();
    // Where a long tree is scrolled, noted as it scrolls: reading it while
    // drawing would make the browser lay out the whole changed page first.
    let focus='',dragging=null,held=null,scrollFrame=0,scrolledTo=0;
    const state=()=>({objects:ctx.objects(),groups:ctx.appearance().object_groups||{},layers:ctx.layers()});
    const status=text=>{if(node('render-layer-tree-status'))node('render-layer-tree-status').textContent=text;};
    /* While a row is dragged the status line beneath the tree says where it
       will land, and its length changes as the pointer moves. In the scene
       inspector, which is sticky and so held against the foot of its column,
       a line lost or gained moved the whole tree under the pointer -- a drop
       aimed into a group landed above it. The line keeps the tallest height
       it has had until the drag ends. */
    const holdStatus=on=>{const el=node('render-layer-tree-status');if(!el)return;
      el.style.minHeight=on?`${Math.max(el.offsetHeight,parseFloat(el.style.minHeight)||0)}px`:'';};
    const open=()=>node('render-layer-tree-controls')?.open!==false;
    /* The rows, their members and the group titles, made once per sheet:
       an edit replaces the objects list, which is what makes them again. */
    function model(){
      const objects=ctx.objects(),layers=ctx.layers(),groups=ctx.appearance().object_groups||{},folded=[...collapsed].sort().join('\n');
      if(held&&held.objects===objects&&held.layers===layers&&held.groups===groups&&held.folded===folded)return held;
      const byId=new Map(objects.map(item=>[item.id,item])),all=rows(tree(objects,layers,groups),collapsed);
      held={objects,layers,groups,folded,all,byId,names:titles(objects,groups),members:new Map(),details:new Map()};
      return held;
    }
    function members(row){
      const sheet=model();
      if(!sheet.members.has(row.key))sheet.members.set(row.key,leaves(row).map(id=>sheet.byId.get(id)).filter(Boolean));
      return sheet.members.get(row.key);
    }
    function detail(row){
      const sheet=model();
      if(!sheet.details.has(row.key))sheet.details.set(row.key,describe(row));
      return sheet.details.get(row.key);
    }
    function describe(row){
      const inside=members(row),hidden=inside.filter(item=>!ctx.visible(item)).length,locks=inside.filter(ctx.locked).length;
      if(row.kind==='object')return `${ctx.symbol(row.item)}${hidden?' · '+t('hidden'):''}${locks?' · '+t('locked'):''}`;
      if(row.empty)return t('Empty group');
      return (inside.length===1?t('1 object'):t('{count} objects',{count:inside.length}))+(hidden?' · '+t('{count} hidden',{count:hidden}):'')+(locks?' · '+t('{count} locked',{count:locks}):'');
    }
    /* A row drawn as it was last time keeps its element: a long tree redraws
       its window on every selection, and new elements cost a restyle each. */
    const drawnRows=new Map();
    function element(row,selected){
      const chosen=row.kind==='layer'?row.id===ctx.activeLayer():row.objects>0&&members(row).every(item=>selected.has(item.id));
      const look=[row.kind,row.depth,row.key===focus,row.children.length?!collapsed.has(row.key):null,chosen,row.title,detail(row),row.path.join('/')].join('\n');
      const kept=drawnRows.get(row.key);
      if(kept?.look===look)return kept.el;
      const el=build(row,chosen);
      drawnRows.set(row.key,{look,el});
      if(drawnRows.size>4*VIRTUAL_FROM)drawnRows.clear();
      return el;
    }
    function build(row,chosen){
      const el=doc.createElement('div');el.dataset.treeKey=row.key;el.dataset.treeKind=row.kind;el.setAttribute('role','treeitem');
      el.setAttribute('aria-level',String(row.depth));el.tabIndex=row.key===focus?0:-1;el.draggable=true;
      if(row.children.length)el.setAttribute('aria-expanded',String(!collapsed.has(row.key)));
      el.setAttribute('aria-selected',String(chosen));
      el.style.paddingInlineStart=(6+(row.depth-1)*14)+'px';
      const toggle=doc.createElement('span');toggle.className='group-disclosure';toggle.setAttribute('aria-hidden','true');
      toggle.textContent=row.children.length?(collapsed.has(row.key)?'▸':'▾'):'·';if(row.children.length)toggle.dataset.treeToggle='';
      const label=doc.createElement('span'),title=doc.createElement('strong'),more=doc.createElement('span');
      title.textContent=row.kind==='layer'?t('{name} (layer)',{name:row.title}):row.title;more.className='group-row-detail';more.textContent=detail(row);
      label.append(title,more);el.append(toggle,label);el.title=row.kind==='layer'?t('Drawing layer'):row.path.map(id=>model().names.title(id)).join(' › ')||t('Top level');
      return el;
    }
    function spacer(rows){const el=doc.createElement('div');el.dataset.treeSpacer='';el.setAttribute('aria-hidden','true');el.style.height=rows*ROW_HEIGHT+'px';return el;}
    /* Draw the rows the list shows. A long tree draws its scrolled window
       and keeps the focused row drawn, so the keyboard never loses it. */
    function paint(){
      const list=node('render-layer-tree');if(!list)return;
      const {all}=model(),selected=new Set(ctx.selection()),hadFocus=list.contains(doc.activeElement);
      if(all.length<VIRTUAL_FROM){
        delete list.dataset.virtual;
        list.replaceChildren(...all.map(row=>element(row,selected)));
      }else{
        list.dataset.virtual='';
        const view=VIEW_HEIGHT,top=scrolledTo;
        const first=Math.max(0,Math.floor(top/ROW_HEIGHT)-OVERSCAN),last=Math.min(all.length,Math.ceil((top+view)/ROW_HEIGHT)+OVERSCAN);
        const rows=all.slice(first,last).map(row=>element(row,selected));
        // Kept rows stay where they are; only new or changed ones move in.
        const [head,...rest]=[...list.children];
        const tail=rest.at(-1);
        if(head?.dataset.treeSpacer!==undefined&&tail?.dataset.treeSpacer!==undefined&&rest.length>1){
          head.style.height=first*ROW_HEIGHT+'px';tail.style.height=(all.length-last)*ROW_HEIGHT+'px';
          const want=new Set(rows);
          for(const child of rest.slice(0,-1))if(!want.has(child))child.remove();
          let cursor=head.nextSibling;
          for(const el of rows){if(el===cursor){cursor=cursor.nextSibling;continue;}list.insertBefore(el,cursor);}
        }else list.replaceChildren(spacer(first),...rows,spacer(all.length-last));
      }
      if(hadFocus)list.querySelector(`[data-tree-key="${CSS.escape(focus)}"]`)?.focus({preventScroll:true});
    }
    /* Bring a row into a long tree's window before focusing it. */
    function reveal(key){
      const list=node('render-layer-tree'),index=model().all.findIndex(row=>row.key===key);
      if(!list||index<0||!('virtual' in list.dataset))return;
      const top=index*ROW_HEIGHT,view=list.clientHeight||VIEW_HEIGHT;
      if(top<list.scrollTop)list.scrollTop=top;else if(top+ROW_HEIGHT>list.scrollTop+view)list.scrollTop=top+ROW_HEIGHT-view;
      scrolledTo=list.scrollTop;
      paint();
    }
    function scrolled(){
      const list=node('render-layer-tree');if(!list||!('virtual' in list.dataset))return;
      scrolledTo=list.scrollTop;if(scrollFrame)return;
      scrollFrame=(doc.defaultView?.requestAnimationFrame||(fn=>setTimeout(fn,16)))(()=>{scrollFrame=0;paint();});
    }
    function sync(){
      const list=node('render-layer-tree');if(!list||!open())return;
      const {all}=model();
      if(!all.some(row=>row.key===focus))focus=all[0]?.key||'';
      paint();
      const row=all.find(value=>value.key===focus);
      if(node('btn-tree-group-remove'))node('btn-tree-group-remove').disabled=!(row?.kind==='group'&&row.empty);
      if(node('btn-tree-group-add'))node('btn-tree-group-add').disabled=Object.values(ctx.appearance().object_groups||{}).filter(f=>'layer' in f).length>=64;
    }
    function locate(key){return find(tree(ctx.objects(),ctx.layers(),ctx.appearance().object_groups||{}),key)?.node;}
    /* A move touches its source and destination; locks on either refuse it. */
    function refusal(source,target){
      const layer=id=>ctx.layers().find(value=>value.id===id);
      const items=node=>leaves(node).map(id=>ctx.objects().find(item=>item.id===id)).filter(Boolean);
      if(source.kind==='layer')return '';
      if(items(source).some(ctx.locked)||layer(source.layer)?.locked)return t('Unlock the artwork and its drawing layer before moving it.');
      if(layer(target.layer)?.locked||(target.kind!=='layer'&&items(target).some(ctx.locked)))return t('Unlock the destination group and its drawing layer first.');
      return '';
    }
    function apply(result,label,text){
      if(!result){status(t('Already there. Nothing moved.'));return;}
      if(ctx.change(()=>{const a=ctx.appearance();a.objects=result.objects;a.object_groups=result.object_groups;a.object_layers=result.object_layers;},label))status(text);
    }
    function moveRows(sourceKey,targetKey,where){
      const source=locate(sourceKey),target=locate(targetKey);if(!source||!target)return;
      const refused=refusal(source,target);if(refused){status(refused);return;}
      try{apply(move(state(),sourceKey,targetKey,where),source.kind==='layer'?'restack drawing layer':'move in layer tree',
        t({inside:'{name} moved into {target}. Undo puts it back.',above:'{name} moved above {target}. Undo puts it back.',below:'{name} moved below {target}. Undo puts it back.'}[where]||`${source.title} moved ${where} ${target.title}. Undo puts it back.`,{name:source.title,target:target.title}));}
      catch(error){status(error.message);}
    }
    function where(event,row){
      const box=row.getBoundingClientRect(),share=(event.clientY-box.top)/Math.max(1,box.height),kind=row.dataset.treeKind;
      if(dragging?.startsWith('layer:'))return share<.5?'above':'below';
      if(kind==='object')return share<.5?'above':'below';
      return share<.3?'above':share>.7&&kind!=='layer'?'below':'inside';
    }
    function clearDrop(){for(const el of node('render-layer-tree')?.querySelectorAll('[data-tree-drop]')||[])el.removeAttribute('data-tree-drop');}
    function over(event){
      const row=event.target.closest('[data-tree-key]');if(!dragging||!row)return;
      event.preventDefault();const place=where(event,row),source=locate(dragging),target=locate(row.dataset.treeKey);
      let error=!source||!target?t('That row is no longer in the tree.'):refusal(source,target);
      if(!error&&dragging!==row.dataset.treeKey){try{move(state(),dragging,row.dataset.treeKey,place);}catch(e){error=e.message;}}
      clearDrop();row.dataset.treeDrop=error?'invalid':place;event.dataTransfer.dropEffect=error?'none':'move';
      status(error||t({inside:'Release to move into {target}.',above:'Release to move above {target}.',below:'Release to move below {target}.'}[place]||`Release to move ${place} ${target.title}.`,{target:target.title}));holdStatus(true);
    }
    function drop(event){
      const row=event.target.closest('[data-tree-key]');if(!dragging||!row)return;
      event.preventDefault();const source=dragging,place=where(event,row);dragging=null;clearDrop();
      if(source!==row.dataset.treeKey)moveRows(source,row.dataset.treeKey,place);
      holdStatus(false);
    }
    function click(event){
      const el=event.target.closest('[data-tree-key]');if(!el)return;focus=el.dataset.treeKey;
      const row=locate(focus);if(!row)return;
      if(event.target.closest('[data-tree-toggle]')){if(collapsed.has(row.key))collapsed.delete(row.key);else collapsed.add(row.key);sync();return;}
      if(row.kind==='layer')ctx.setActiveLayer(row.id);
      else if(row.kind==='object')ctx.select(row.id);
      else if(!row.empty)ctx.selectGroup(row.id,leaves(row));
      else{ctx.setActiveLayer(row.layer);sync();}
    }
    function key(event){
      const el=event.target.closest('[data-tree-key]');if(!el)return;
      const all=[...node('render-layer-tree').querySelectorAll('[data-tree-key]')],index=all.indexOf(el);
      if(event.altKey&&['ArrowUp','ArrowDown'].includes(event.key)){
        event.preventDefault();event.stopPropagation();const source=locate(el.dataset.treeKey);
        try{
          const result=nudge(state(),el.dataset.treeKey,event.key==='ArrowUp'?-1:1);
          if(!result){status(event.key==='ArrowUp'?t('{name} is already at the top of its group.',{name:source.title}):t('{name} is already at the bottom of its group.',{name:source.title}));return;}
          const hit=find(tree(ctx.objects(),ctx.layers(),ctx.appearance().object_groups||{}),el.dataset.treeKey),next=hit.siblings[hit.siblings.indexOf(hit.node)+(event.key==='ArrowUp'?-1:1)];
          const refused=refusal(source,next);if(refused){status(refused);return;}
          focus=el.dataset.treeKey;apply(result,source.kind==='layer'?'restack drawing layer':'move in layer tree',event.key==='ArrowUp'?t('{name} moved up. Undo puts it back.',{name:source.title}):t('{name} moved down. Undo puts it back.',{name:source.title}));
          node('render-layer-tree').querySelector(`[data-tree-key="${CSS.escape(focus)}"]`)?.focus();
        }catch(error){status(error.message);}
        return;
      }
      const go=target=>{if(!target)return;focus=target.dataset.treeKey;all.forEach(row=>row.tabIndex=row===target?0:-1);target.focus();};
      // A long tree moves through all its rows, not only the drawn ones.
      if('virtual' in node('render-layer-tree').dataset&&['ArrowDown','ArrowUp','Home','End'].includes(event.key)){
        const every=model().all,at=every.findIndex(row=>row.key===el.dataset.treeKey);
        const next={ArrowDown:every[at+1],ArrowUp:every[at-1],Home:every[0],End:every.at(-1)}[event.key];
        if(next){focus=next.key;reveal(next.key);node('render-layer-tree').querySelector(`[data-tree-key="${CSS.escape(focus)}"]`)?.focus();}
      }
      else if(event.key==='ArrowDown')go(all[index+1]);else if(event.key==='ArrowUp')go(all[index-1]);
      else if(event.key==='Home')go(all[0]);else if(event.key==='End')go(all.at(-1));
      else if(event.key==='ArrowLeft'||event.key==='ArrowRight'){const row=locate(el.dataset.treeKey);if(row?.children.length){if(event.key==='ArrowLeft')collapsed.add(row.key);else collapsed.delete(row.key);sync();}}
      else if(event.key==='Enter'||event.key===' ')click({target:el});
      else return;
      event.preventDefault();event.stopPropagation();
    }
    function addGroup(){
      const row=locate(focus),inGroup=row&&row.kind==='group',layer=inGroup?row.layer:row?.layer||ctx.activeLayer();
      const target=ctx.layers().find(value=>value.id===layer);
      if(!target||target.locked||!target.visible){status(t('Choose a visible, unlocked drawing layer for the new group.'));return;}
      const name=node('render-tree-group-name').value.trim(),id=ctx.uuid();
      if(ctx.change(()=>{ctx.appearance().object_groups=addEmpty(ctx.appearance().object_groups||{},{id,name,parents:inGroup?row.path:[],layer});},'add empty group')){
        focus=`group:${layer}:${id}`;node('render-tree-group-name').value='';sync();
        status(inGroup?t('{name} added inside {target}. Drag objects or groups onto it to fill it.',{name:name||t('A new group'),target:row.title}):t('{name} added to {target}. Drag objects or groups onto it to fill it.',{name:name||t('A new group'),target:target.name}));
      }
    }
    function removeGroup(){
      const row=locate(focus);if(!(row?.kind==='group'&&row.empty))return;
      if(ctx.change(()=>{const flags={...(ctx.appearance().object_groups||{})};delete flags[row.id];
        for(const box of containers(flags))if(box.parents.includes(row.id))flags[box.id]={...flags[box.id],parents:box.parents.filter(id=>id!==row.id)};
        ctx.appearance().object_groups=flags;},'remove empty group'))status(t('{name} removed. Undo brings it back.',{name:row.title}));
    }
    function listen(id,type,fn){const el=node(id);if(!el)return;el.addEventListener(type,fn);listeners.push([el,type,fn]);}
    function init(){
      listen('render-layer-tree','click',click);listen('render-layer-tree','keydown',key);
      listen('render-layer-tree','dragstart',event=>{const row=event.target.closest('[data-tree-key]');if(!row)return;dragging=row.dataset.treeKey;event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('application/x-cartovox-tree-row',dragging);status(t('Drop above or below a row to restack, or onto a group or layer to put it inside. Escape cancels.'));holdStatus(true);});
      listen('render-layer-tree','dragover',over);listen('render-layer-tree','drop',drop);
      listen('render-layer-tree','dragend',()=>{if(dragging){dragging=null;clearDrop();status(t('Move cancelled. Nothing changed.'));}holdStatus(false);});
      listen('btn-tree-group-add','click',addGroup);listen('btn-tree-group-remove','click',removeGroup);
      listen('render-layer-tree-controls','toggle',sync);
      listen('render-layer-tree','scroll',scrolled);
    }
    function dispose(){listeners.splice(0).forEach(([el,type,fn])=>el.removeEventListener(type,fn));}
    return {init,sync,dispose};
  }
  return {tree,rows,leaves,move,nudge,addEmpty,panel,MAX_DEPTH};
}));

/* The decoration canvas kept between redraws. A redraw used to throw away
   every element and build the sheet again, which at a few thousand objects
   costs far more than any edit: now each object keeps the elements it was
   drawn with for as long as what it looks like has not changed, and a redraw
   only adds, removes, reorders and replaces what did. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderRetained=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const NS='http://www.w3.org/2000/svg';

  /* Make `parent`'s children exactly `nodes`, in order, touching only the
     children that are new, gone or out of place. Unwanted children go first,
     so one removal does not shift everything after it. */
  const placedLast=new WeakMap();
  function reconcile(parent,nodes){
    // The same children as last time, still in place: nothing to do.
    const last=placedLast.get(parent);
    if(last&&last.length===nodes.length&&parent.childNodes.length===nodes.length&&nodes.every((node,i)=>node===last[i]&&node.parentNode===parent)){
      let child=parent.firstChild,i=0;
      while(child&&child===nodes[i]){child=child.nextSibling;i+=1;}
      if(i===nodes.length)return;
    }
    placedLast.set(parent,nodes);
    const want=new Set(nodes);
    for(let child=parent.firstChild;child;){const next=child.nextSibling;if(!want.has(child))child.remove();child=next;}
    let cursor=parent.firstChild;
    for(const node of nodes){
      if(node===cursor){cursor=cursor.nextSibling;continue;}
      parent.insertBefore(node,cursor);
    }
  }
  function setAttributes(element,attrs){
    for(const [key,value] of Object.entries(attrs)){const text=String(value);if(element.getAttribute(key)!==text)element.setAttribute(key,text);}
  }

  /* The sheet's frame: [head] <defs> [mid] <g composition> [tail] <!--
     overlays --> [overlays]. Head, mid and tail are rebuilt when their key
     changes; overlays (handles, guides, drafts) on every redraw. */
  function create(doc){
    let stage=null,defs=null,composition=null,marker=null;
    let paper=null;
    const keys={head:null,mid:null,tail:null};
    const entries=new Map(),containers=new Map();
    let used=new Set(),placed=new Set();
    function element(tag,attrs={}){const node=doc.createElementNS(NS,tag);setAttributes(node,attrs);return node;}
    function reset(){
      containers.get('tiles')?.node?.remove();
      paper=null;
      keys.head=keys.mid=keys.tail=null;
      for(const entry of entries.values())entry.defs.forEach(node=>node.remove());
      entries.clear();containers.clear();
    }
    /* Start a redraw. The frame is rebuilt from nothing when the canvas is
       new or someone else emptied it. */
    function begin(el){
      if(el!==stage||defs?.parentNode!==el||composition?.parentNode!==el||marker?.parentNode!==el){
        el.replaceChildren();stage=el;reset();
        defs=element('defs');composition=element('g');marker=doc.createComment('overlays');
        el.append(defs,composition,marker);
      }
      used=new Set();placed=new Set();
      return {defs,composition};
    }
    function between(start,end){const nodes=[];for(let node=start?start.nextSibling:stage.firstChild;node&&node!==end;node=node.nextSibling)nodes.push(node);return nodes;}
    // Put paper, references and snap guides behind the raster plane. Keep
    // the original nodes and keys, including during an ordinary zoom.
    function backdrop(target){
      if(target===paper?.root||(!target&&!paper))return;
      const head=paper?[...paper.head.childNodes]:between(null,defs);
      const mid=paper?[...paper.mid.childNodes]:between(defs,composition);
      if(target){
        paper={root:target,head:element('g'),mid:element('g')};
        paper.head.append(...head);paper.mid.append(...mid);
        target.replaceChildren(paper.head,paper.mid);
      }else{
        paper=null;
        defs.before(...head);composition.before(...mid);
      }
    }
    /* Build a section into a fragment and swap it in when its key changed. */
    function section(name,key,build){
      if(keys[name]===key)return false;
      keys[name]=key;
      const [start,end]={head:[null,defs],mid:[defs,composition],tail:[composition,marker]}[name];
      if(!paper?.[name])between(start,end).forEach(node=>node.remove());
      const fragment=doc.createDocumentFragment(),holder=element('g');
      build(holder);
      fragment.append(...holder.childNodes);
      if(paper?.[name])paper[name].replaceChildren(fragment);
      else stage.insertBefore(fragment,end);
      return true;
    }
    /* Overlays (handles, guides, drafts) are drawn again every time into a
       spare holder. When they have the same elements as those on the sheet,
       only attributes and text are copied across: a browser repaints a
       changed attribute cheaply, but a changed element makes it sort every
       element of a crowded sheet into layers again. */
    function overlays(build){
      const holder=element('g');
      build(holder);
      const now=[],next=[...holder.childNodes];
      for(let node=marker.nextSibling;node;node=node.nextSibling)now.push(node);
      if(now.length===next.length&&now.every((node,i)=>alike(node,next[i]))){now.forEach((node,i)=>copy(node,next[i]));return;}
      now.forEach(node=>node.remove());
      stage.append(...next);
    }
    function alike(a,b){
      if(a.nodeType!==b.nodeType||a.nodeName!==b.nodeName||a.childNodes.length!==b.childNodes.length)return false;
      for(let i=0;i<a.childNodes.length;i++)if(!alike(a.childNodes[i],b.childNodes[i]))return false;
      return true;
    }
    function copy(a,b){
      if(a.nodeType!==1){if(a.nodeValue!==b.nodeValue)a.nodeValue=b.nodeValue;return;}
      for(const {name} of [...a.attributes])if(!b.hasAttribute(name))a.removeAttribute(name);
      for(const {name,value} of b.attributes)if(a.getAttribute(name)!==value)a.setAttribute(name,value);
      for(let i=0;i<a.childNodes.length;i++)copy(a.childNodes[i],b.childNodes[i]);
    }
    /* One drawn object. `build(parent, defs)` draws it into detached holders;
       its own definitions (patterns, masks, filters) join the sheet's defs and
       leave with it. The same key (a list of values, compared one by one, so
       long texts that are the same text cost nothing to compare) returns the
       elements drawn last time. */
    const sameKey=(a,b)=>a.length===b.length&&a.every((value,i)=>value===b[i]);
    function object(id,key,build){
      used.add(id);
      const old=entries.get(id);
      if(old&&sameKey(old.key,key))return old;
      const holder=element('g'),own=element('defs');
      build(holder,own);
      const outer=holder.firstChild,made=[...own.childNodes];
      // Drawn the same way with different numbers (moved, turned, recoloured):
      // the elements on the sheet take the new attributes and stay.
      if(old?.outer&&outer&&alike(old.outer,outer)&&old.defs.length===made.length&&old.defs.every((node,i)=>alike(node,made[i]))){
        copy(old.outer,outer);old.defs.forEach((node,i)=>copy(node,made[i]));
        old.key=key;return old;
      }
      if(old)old.defs.forEach(node=>node.remove());
      const entry={key,outer,defs:made};
      if(entry.defs.length)defs.append(...entry.defs);
      entries.set(id,entry);
      return entry;
    }
    /* Use `entry` again without comparing its key: the caller knows the
       object and everything it depends on are unchanged. False when the
       sheet no longer holds that entry. */
    function keep(id,entry){if(entries.get(id)!==entry)return false;used.add(id);return true;}
    /* Mark kept objects and groups used without looking at them again. */
    function touch(ids,names){for(const id of ids)used.add(id);for(const name of names)placed.add(name);}
    /* A group element that lasts between redraws under a stable name. It is
       made again (and its old definitions dropped) when its key changes. */
    function container(name,key,build){
      placed.add(name);
      const old=containers.get(name);
      if(old&&old.key===key)return old.node;
      if(old)old.defs.forEach(node=>node.remove());
      const own=element('defs'),node=build(own);
      containers.set(name,{key,node,defs:[...own.childNodes]});
      if(own.childNodes.length)defs.append(...own.childNodes);
      return node;
    }
    /* Forget objects and groups this redraw did not use: their elements
       were already taken off the sheet by `reconcile`, their definitions go now. */
    function end(){
      for(const [id,entry] of entries)if(!used.has(id)){entry.defs.forEach(node=>node.remove());entry.outer?.remove();entries.delete(id);}
      for(const [name,record] of containers)if(!placed.has(name)){record.defs.forEach(node=>node.remove());record.node?.remove();containers.delete(name);}
    }
    return {begin,section,backdrop,overlays,object,keep,touch,entry:id=>entries.get(id),container,end,reconcile,element,setAttributes,
      get stage(){return stage;},get defs(){return defs;},get composition(){return composition;},
      forget(){if(stage)stage.replaceChildren();stage=null;reset();},size:()=>entries.size};
  }
  return {create,reconcile,setAttributes};
}));

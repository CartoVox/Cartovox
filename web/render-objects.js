/* Original vector decorations, with bounded per-composition undo history. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderObjects = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const clone = value => JSON.parse(JSON.stringify(value));
  const NS = 'http://www.w3.org/2000/svg';
  function validate(value, catalog) {
    if (!Array.isArray(value) || value.length > 200) throw new Error('Use at most 200 map objects.');
    const ids = new Set();
    return value.map(raw => {
      if (!raw || typeof raw !== 'object' || Array.isArray(raw) || Object.keys(raw).some(k => k !== 'id' && !Object.hasOwn(catalog.object_defaults, k))) throw new Error('Unknown map object option.');
      const item = {...catalog.object_defaults, ...raw};
      if (typeof item.id !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(item.id) || ids.has(item.id)) throw new Error('Invalid or duplicate map object ID.');
      ids.add(item.id);
      if (!Object.hasOwn(catalog.object_symbols, item.kind)) throw new Error('Unknown map symbol.');
      if (typeof item.name !== 'string' || !item.name.trim() || item.name.length > 80 || /[\x00-\x1f]/.test(item.name)) throw new Error('Objects need a printable name of 1–80 characters.');
      item.name = item.name.trim();
      for (const key of ['visible', 'locked', 'flip']) if (typeof item[key] !== 'boolean') throw new Error('Object flags must be true or false.');
      for (const [key, lo, hi] of [['x',0,100],['y',0,100],['size',.25,10],['aspect',.25,4],['angle',-180,180],['opacity',0,1],['width',.25,8]]) {
        const value = item[key];
        if (!['number', 'string'].includes(typeof value) || String(value).trim() === '' || !Number.isFinite(Number(value)) || Number(value) < lo || Number(value) > hi) throw new Error(`Invalid object ${key}.`);
        item[key] = Number(value);
      }
      for (const key of ['stroke', 'fill']) {
        if (key === 'fill' && item[key] === 'none') continue;
        if (typeof item[key] !== 'string' || !/^#[a-f0-9]{6}$/i.test(item[key])) throw new Error('Object colors need six-digit hex values.');
        item[key] = item[key].toLowerCase();
      }
      return item;
    });
  }

  function create({document: doc, studio, state, changed, renderLayers, message, request, settings, URL: urls}) {
    const node = id => doc.getElementById(id);
    const listeners = [], undo = [], redo = [];
    let selected = '', world = null, signature = '', background = null, backgroundSettings = '', loading = 0, alive = true, drag = null;
    const objects = () => studio.appearance?.objects || [];
    const current = () => objects().find(item => item.id === selected);
    const snapshot = () => ({objects: clone(objects()), selected});
    function listen(id, type, fn) { const el = node(id); if (el) { el.addEventListener(type, fn); listeners.push([el,type,fn]); } }
    function mark() { undo.push(snapshot()); if (undo.length > 40) undo.shift(); redo.length = 0; }
    function commit() {
      if (!studio.layers.includes('objects')) studio.layers.push('objects');
      signature = JSON.stringify(objects()); render(); renderLayers(); changed();
    }
    function change(fn) { mark(); fn(); commit(); }
    function svg(tag, attrs, parent) {
      const element = doc.createElementNS(NS, tag);
      Object.entries(attrs).forEach(([key,value]) => element.setAttribute(key,String(value)));
      parent?.append(element); return element;
    }
    function backdropOptions() {
      const value = clone(settings());
      value.layers = (value.layers || []).filter(id => id !== 'objects');
      value.layer_order = (value.layer_order || []).filter(id => id !== 'objects');
      value.appearance.objects = [];
      return value;
    }
    function draw() {
      const stage = node('render-object-canvas'); if (!stage || !studio.catalog) return;
      stage.replaceChildren();
      svg('rect', {width:1000,height:500,fill:'#e8e3d6'},stage);
      if (background) svg('image',{href:background,width:1000,height:500,preserveAspectRatio:'none'},stage);
      const spec = studio.appearance.layer_styles.objects || {};
      const group = svg('g',{opacity:spec.opacity ?? 1},stage);
      for (const item of objects()) {
        if (!item.visible) continue;
        const scale = 5 * item.size;
        const g = svg('g', {'data-object-id':item.id, transform:`translate(${item.x*10} ${item.y*5}) rotate(${item.angle}) scale(${scale*item.aspect*(item.flip?-1:1)} ${scale})`,opacity:item.opacity},group);
        svg('title',{},g).textContent = item.name;
        for (const path of studio.catalog.object_symbols[item.kind].paths) {
          svg(path.closed?'polygon':'polyline',{points:path.points.map(p=>p.join(',')).join(' '),
            fill:path.fill && item.fill !== 'none' ? (spec.color || item.fill) : 'none',stroke:spec.color || item.stroke,
            'stroke-width':item.width,'vector-effect':'non-scaling-stroke','stroke-linejoin':'round'},g);
        }
        // An invisible hit target makes thin lines and small stamps selectable.
        svg('rect',{x:-1.1,y:-1.1,width:2.2,height:2.2,fill:'transparent',stroke:item.id===selected?'#2879cd':'none',
          'stroke-width':1.5,'stroke-dasharray':'4 3','vector-effect':'non-scaling-stroke'},g);
      }
      if (background && backgroundSettings !== JSON.stringify(backdropOptions())) node('render-object-bg-status').textContent = 'Map settings changed. Reload the background to update it.';
    }
    function fields() {
      const item = current();
      const host = node('render-object-fields'); if (!host) return;
      host.disabled = !item || item.locked;
      node('render-object-lock').disabled = !item;
      node('render-object-lock').checked = !!item?.locked;
      for (const id of ['btn-object-delete','btn-object-copy','btn-object-up','btn-object-down']) node(id).disabled = !item || item.locked;
      if (!item) return;
      for (const key of ['name','x','y','size','aspect','angle','opacity','width','stroke']) node(`render-object-${key}`).value = item[key];
      node('render-object-fill').value = item.fill === 'none' ? '#eee0bb' : item.fill;
      node('render-object-no-fill').checked = item.fill === 'none';
      for (const key of ['visible','flip']) node(`render-object-${key}`).checked = item[key];
    }
    function render() {
      if (!studio.catalog || !studio.appearance || !node('render-object-list')) return;
      const next = JSON.stringify(objects());
      if (world !== state.activeWorldId || signature !== next) {
        undo.length = redo.length = 0; selected = '';
        if (world !== state.activeWorldId) {
          if (background) urls.revokeObjectURL(background);
          background = null; backgroundSettings = ''; loading += 1;
          node('render-object-bg-status').textContent = '';
        }
        world = state.activeWorldId; signature = next;
      }
      const kind = node('render-object-kind'), previous = kind.value;
      kind.replaceChildren();
      for (const [id,definition] of Object.entries(studio.catalog.object_symbols)) {
        const option = doc.createElement('option'); option.value=id; option.textContent=definition.label; kind.append(option);
      }
      if (previous) kind.value=previous;
      const list = node('render-object-list'); list.replaceChildren();
      for (const item of [...objects()].reverse()) {
        const option = doc.createElement('option'); option.value=item.id;
        option.textContent=`${item.name}${item.locked?' (locked)':''}${item.visible?'':' (hidden)'}`; list.append(option);
      }
      if (!objects().some(item=>item.id===selected)) selected=objects().at(-1)?.id || '';
      list.value=selected;
      node('btn-object-undo').disabled=!undo.length;
      node('btn-object-redo').disabled=!redo.length;
      node('render-object-count').textContent=`${objects().length} / 200 objects · top object first`;
      fields(); draw();
    }
    function add(x=50,y=50) {
      if (objects().length >= 200) { message('A composition can contain up to 200 objects.'); return; }
      const kind=node('render-object-kind').value;
      const item={...clone(studio.catalog.object_defaults),id:crypto.randomUUID(),kind,name:studio.catalog.object_symbols[kind].label,x,y};
      change(()=>{objects().push(item); selected=item.id;});
    }
    async function loadBackground() {
      if (!state.activeWorldId || !studio.appearance) return;
      const id=++loading, worldId=state.activeWorldId, options=backdropOptions();
      const status=node('render-object-bg-status');
      if (!options.layers.length) {
        if (background) urls.revokeObjectURL(background);
        background=null; draw(); status.textContent='No underlying layers selected; the editing surface is blank.'; return;
      }
      status.textContent='Drawing map background…';
      try {
        const response=await request(`/api/worlds/${encodeURIComponent(worldId)}/render-studio/preview`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(options)});
        if (!response.ok) { const error=await response.json(); throw new Error(error.error || 'Background could not be drawn.'); }
        const blob=await response.blob();
        if (!alive || id!==loading || worldId!==state.activeWorldId) return;
        if (background) urls.revokeObjectURL(background);
        background=urls.createObjectURL(blob); backgroundSettings=JSON.stringify(options);
        status.textContent='Background loaded. Place or drag objects on the canvas.'; draw();
      } catch (error) { if (alive && id===loading && worldId===state.activeWorldId) status.textContent=error.message; }
    }
    function point(event) {
      const rect=node('render-object-canvas').getBoundingClientRect();
      return {x:Math.max(0,Math.min(100,(event.clientX-rect.left)/rect.width*100)),y:Math.max(0,Math.min(100,(event.clientY-rect.top)/rect.height*100))};
    }
    function init() {
      alive=true;
      listen('btn-object-background','click',loadBackground);
      listen('btn-object-add','click',()=>add());
      listen('render-object-list','change',e=>{selected=e.target.value; fields(); draw();});
      listen('render-object-lock','change',e=>{if(current()) change(()=>{current().locked=e.target.checked;});});
      listen('btn-object-apply','click',()=>{
        const item=current(); if (!item || item.locked) return;
        if (![...node('render-object-fields').querySelectorAll('input')].every(el=>el.reportValidity())) return;
        const value={...item};
        for (const key of ['name','x','y','size','aspect','angle','opacity','width','stroke']) value[key]=node(`render-object-${key}`).value;
        value.fill=node('render-object-no-fill').checked?'none':node('render-object-fill').value;
        for (const key of ['visible','flip']) value[key]=node(`render-object-${key}`).checked;
        try { const clean=validate([value],studio.catalog)[0]; change(()=>Object.assign(item,clean)); } catch(error) {message(error.message);}
      });
      listen('btn-object-delete','click',()=>{const item=current();if(item&&!item.locked)change(()=>{studio.appearance.objects=objects().filter(x=>x.id!==item.id);});});
      listen('btn-object-copy','click',()=>{
        const item=current(); if(!item || item.locked || objects().length>=200) return;
        change(()=>{const copy={...item,id:crypto.randomUUID(),name:`${item.name.slice(0,73)} copy`,x:Math.min(100,item.x+2),y:Math.min(100,item.y+2)}; objects().push(copy);selected=copy.id;});
      });
      for(const [id,delta] of [['btn-object-up',1],['btn-object-down',-1]]) listen(id,'click',()=>{
        const item=current();if(!item||item.locked)return;
        const from=objects().indexOf(item),to=from+delta;if(to<0||to>=objects().length)return;
        change(()=>{[objects()[from],objects()[to]]=[objects()[to],objects()[from]];});
      });
      for(const [id,from,to] of [['btn-object-undo',undo,redo],['btn-object-redo',redo,undo]]) listen(id,'click',()=>{
        if(!from.length)return;
        to.push(snapshot());const restored=from.pop();studio.appearance.objects=restored.objects;selected=restored.selected;commit();
      });
      for (const type of ['mousedown','click','dblclick']) listen('render-object-canvas',type,event=>event.stopPropagation());
      listen('render-object-canvas','pointerdown',event=>{
        event.preventDefault(); event.stopPropagation();
        if(event.button!==0 || !studio.appearance)return;
        const p=point(event);
        if(node('render-object-mode').value==='place'){add(Math.round(p.x*10)/10,Math.round(p.y*10)/10);return;}
        const id=event.target.closest('[data-object-id]')?.dataset.objectId;if(!id)return;
        selected=id;fields();draw();const item=current();if(item.locked)return;
        drag={before:snapshot(),start:p,x:item.x,y:item.y,id:event.pointerId};
        node('render-object-canvas').setPointerCapture(event.pointerId);
      });
      listen('render-object-canvas','pointermove',event=>{
        event.stopPropagation();
        if(!drag||drag.id!==event.pointerId)return;
        const p=point(event),item=current();
        item.x=Math.round(Math.max(0,Math.min(100,drag.x+p.x-drag.start.x))*10)/10;
        item.y=Math.round(Math.max(0,Math.min(100,drag.y+p.y-drag.start.y))*10)/10;draw();
      });
      function endDrag(event,cancel=false){
        event.stopPropagation();
        if(!drag||drag.id!==event.pointerId)return;
        const before=drag.before;drag=null;
        if(cancel){studio.appearance.objects=before.objects;signature=JSON.stringify(objects());render();return;}
        if(JSON.stringify(before.objects)!==JSON.stringify(objects())){undo.push(before);if(undo.length>40)undo.shift();redo.length=0;commit();}else fields();
      }
      listen('render-object-canvas','pointerup',event=>endDrag(event));
      listen('render-object-canvas','pointercancel',event=>endDrag(event,true));
    }
    return {init,render,refresh:draw,dispose(){alive=false;loading++;listeners.splice(0).forEach(([el,event,fn])=>el.removeEventListener(event,fn));if(background)urls.revokeObjectURL(background);background=null;}};
  }
  return {validate,create};
}));

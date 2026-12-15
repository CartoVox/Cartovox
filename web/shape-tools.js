/* A single map owns the pointer, keyboard and inspector. All of them
   dispatch the same integer geographic transactions. */
(function (root) {
  'use strict';
  const {wrap, clamp} = root.AtlasShapeMap;
  const {unit, compile} = root.AtlasCandidateTransforms;
  const rad = Math.PI / 180;
  const sphericalMicro = p => [Math.round(wrap(p[0]) * 1e6), Math.round(clamp(p[1]) * 1e6)]
    .map((n,i) => !i && n === 180000000 ? -n : n);
  const sphericalDegrees = p => p.map(n => n / 1e6);
  const arrows = {ArrowUp:0, ArrowRight:90, ArrowDown:180, ArrowLeft:270};

  function sphericalNudge([x,y], bearing, step) {
    const b = bearing*rad, d = step*rad, lat = y*rad;
    const h = Math.sin(lat)*Math.cos(d) + Math.cos(lat)*Math.sin(d)*Math.cos(b);
    return [wrap(x + Math.atan2(Math.sin(b)*Math.sin(d)*Math.cos(lat),
      Math.cos(d)-Math.sin(lat)*h)/rad), Math.asin(Math.min(1,Math.max(-1,h)))/rad];
  }

  function create(s, {el, t, edit}) {
    const canvas = el('map');
    el('join').checked = false;
    const list = el('list'), selected = new Map();
    const number = name => Number(el(name).value);
    const read = (a,b) => [number(a), number(b)];
    const write = (a,b,p) => { [el(a).value,el(b).value] = degrees(micro(p)); };
    const destination = () => read('lon','lat');
    const pivot = () => read('px','py');
    const snap = (n,i) => el('snap').checked && i > 0 ? Math.round(n/i)*i : n;
    const setDest = p => write('lon','lat',p.map(v => snap(v, number('grid'))));
    const available = () => s.view && !s.original && !s.busy;
    const status = text => { el('status').textContent = text; };
    const first = () => selected.values().next().value;
    const colour = name => getComputedStyle(canvas).getPropertyValue('--'+name);
    let page, labels, sample = [], pan = false, drag, raf, disposed = false, ticket = 0;
    let copying = false;
    function setCopy(active) {
      copying = active;
      el('copy').setAttribute('aria-pressed',String(active));
      if (s.view) status(active ? t('Drag the copy or move it with the arrows, then press Enter.')
        : t('Landmasses: {count}', {count:s.view.total}));
    }
    const events = new AbortController();
    const on = (target, type, callback) => target.addEventListener(type,callback,{signal: events.signal});
    const click = (name, fn) => on(el(name),'click',fn);
    const request = () => {
      if (!raf && !disposed) raf = requestAnimationFrame(() => { raf=0; draw(); });
    };
    on(root,'resize',request);
    click('inspect',request);
    const plane = s.workshop && root.AtlasWorkshopShape.create({s,el,t,on,request});
    const map = plane?.map || root.AtlasShapeMap.create(canvas), ctx = map.ctx;
    const micro = plane?.metres || sphericalMicro, degrees = plane?.km || sphericalDegrees;
    const nudge = plane?.nudge || sphericalNudge;
    const reading = plane?.reading || root.AtlasShapeReading.create({s,el,t,on,request,map});
    const key = () => root.crypto.randomUUID();
    const brush = root.AtlasShapeBrush.create({s, el, t, map, edit, on, click,
      micro, degrees, read, write, number, request, key, arrows, nudge});
    on(el('tool'),'change',() => {
      pan = false;
      cancel();
      brush.reset();
      sync();
      canvas.focus();
    });
    const transaction = (kind='move') => {
      const op = {id:key(),kind,targets:[...selected.keys()]};
      if (kind !== 'delete') Object.assign(op, {pivot:micro(pivot()),destination:micro(destination()),
        turn_udeg:Math.round(snap(number('turn'),number('angle'))*1e6),
        scale_ppm:Math.round(number('scale')*10000),join:el('join').checked});
      return op;
    };

    function cell([lon,lat]) {
      const f = s.view.frame;
      if (plane) return plane.cell(lon,lat,f.width,f.height);
      return [Math.floor((wrap(lon)+180)*f.width/360),Math.min(f.height-1,Math.floor((90-lat)*f.height/180))];
    }
    function anchor(part) {
      const [x,y] = part.anchor, f = s.view.frame;
      if (plane) return plane.anchor(x,y,f.width,f.height);
      return [(x+.5)*360/f.width-180,90-(y+.5)*180/f.height];
    }
    function reset() {
      if (!selected.size) return;
      const p = anchor(first());
      write('px','py',p);
      write('lon','lat',p);
      el('turn').value = 0;
      el('scale').value = 100;
    }
    function sync() {
      const off = !available();
      el('tool').disabled = off;
      el('whole').disabled = el('group').disabled = off;
      el('transform').hidden = brush.active;
      brush.sync(off);
      list.disabled = off;
      el('multi').disabled = off;
      el('prev').disabled = off || !page?.offset;
      el('next').disabled = off || !page || page.offset+page.parts.length >= page.total;
      el('fields').disabled = off || !selected.size;
      el('selection').hidden = off;
      el('centre').disabled = !selected.size || off || brush.active;
      el('globe').setAttribute('aria-pressed',String(map.globe));
      el('pan').setAttribute('aria-pressed',String(pan));
      request();
    }

    function highlight() {
      sample = [];
      const ids = new Set([...selected.values()].map(p => p.label));
      if (!labels || !ids.size) return;
      const {width:w,height:h,data} = labels;
      const cells = [];
      for (let i=0;i<w*h;i++) if (ids.has(data[i]&0xffffff)) cells.push(i);
      const stride = Math.max(1,Math.ceil(cells.length/7000));
      for (let j=0;j<cells.length;j+=stride) {
        const i = cells[j];
        if (plane) { sample.push(plane.anchor(i%w,Math.floor(i/w),w,h)); continue; }
        const lat=90-(Math.floor(i/w)+.5)*180/h;
        sample.push({v:unit([((i%w)+.5)*360/w-180,lat]),weight:Math.cos(lat*rad)*stride,index:i});
      }
      // Keep an anchor even for a piece lost by thumbnail sampling.
      for (const part of selected.values()) {
        const [x,y]=anchor(part);
        if (plane) { sample.push([x,y]); continue; }
        const index=Math.floor((90-y)*h/180)*w+Math.floor((x+180)*w/360);
        if ((data[index]&0xffffff)!==part.label || !sample.length) {
          sample.push({v:unit([x,y]),weight:Math.cos(y*rad),index});
        }
      }
    }

    // At deep zoom reveal native cell colours. Keep only tiles in view
    // and use the overview underneath while a request is in flight.
    const tiles = new Map();
    function detail() {
      const {width:w,height:h} = s.view.frame;
      if (s.busy || map.globe || w <= s.image.width || map.zoom < 2) return;
      const span = plane ? s.view.frame.span : [360,180];
      const dx = map.scale*span[0]/180/w, dy = map.scale*span[1]/180/h;
      const [lon,lat] = map.centre;
      const left = canvas.width/2 - (lon+span[0]/2)*map.scale/180;
      const top = canvas.height/2 - (span[1]/2-lat)*map.scale/180;
      const visible = new Set();
      if (canvas.width/dx > 600 || canvas.height/dy > 600) return;
      for (let y=0; y<h; y+=256) {
        const row=top+y*dy;
        if (row > canvas.height || row+256*dy < 0) continue;
        for (let x=0; x<w; x+=256) {
          const box=[x,y,Math.min(256,w-x),Math.min(256,h-y)];
          const id=x+y*w;
          for (const sheet of plane ? [0] : [-1,0,1]) {
            const col=left+(x+sheet*w)*dx;
            if (col > canvas.width || col+box[2]*dx < 0) continue;
            visible.add(id);
            const image=tiles.get(id);
            if (!image) {
              const tile = new Image();
              tiles.set(id,tile);
              s.client.read({tile:box,limit:1}).then(answer=>{
                if (answer && !disposed && tiles.get(id)===tile) {
                  tile.onload = request;
                  tile.src = answer.tile.picture;
                }
              }).catch(()=>tiles.delete(id));
            } else if (image.naturalWidth) {
              ctx.imageSmoothingEnabled = false;
              ctx.drawImage(image,Math.round(col),Math.round(row),
                Math.round(col+box[2]*dx)-Math.round(col),Math.round(row+box[3]*dy)-Math.round(row));
            }
          }
        }
      }
      for (const id of tiles.keys()) if (!visible.has(id)) tiles.delete(id);
    }

    function draw() {
      if (!s.image?.naturalWidth || disposed) return;
      const view = s.original ? s.base : s.view;
      const editing = !s.original && !brush.active && selected.size;
      const op = editing ? transaction() : null;
      if (!view) return;
      map.draw(reading.picture(s.image, view, view.labelPixels));
      if (!s.original && !el('tint').checked) detail();
      reading.report(view, editing ? selected.values() : [], op, op && !plane && compile(op),
        editing ? sample : [], copying);
      if (s.original) {
        el('selection').textContent = '';
        return;
      }
      if (brush.active) {
        brush.draw();
        return;
      }
      if (!selected.size) return;
      for (const p of [pivot(),destination()]) {
        const pos = map.project(p);
        if (!pos) continue;
        ctx.beginPath();
        ctx.arc(...pos,7,0,2*Math.PI);
        ctx.strokeStyle=colour('ink');
        ctx.lineWidth=2;
        ctx.stroke();
      }
      if (plane) {
        const [dx,dy]=plane.delta(destination(),pivot());
        const area=[...selected.values()].reduce((a,p)=>a+p.area_km2,0);
        el('selection').textContent=selected.size+' · '+Math.round(area)+' km² · '+Math.round(Math.hypot(dx*plane.stretch(pivot()[1],dy),dy))+' km';
        return;
      }
      const dot = unit(pivot()).reduce((a,n,i)=>a+n*unit(destination())[i],0);
      const km = Math.round(Math.acos(Math.max(-1,Math.min(1,dot)))*s.view.frame.radius_km);
      const a = pivot(), b = destination();
      const diff = (b[0]-a[0])*rad;
      const bearing = Math.atan2(Math.sin(diff)*Math.cos(b[1]*rad),
        Math.cos(a[1]*rad)*Math.sin(b[1]*rad)-Math.sin(a[1]*rad)*Math.cos(b[1]*rad)*Math.cos(diff));
      const area = Math.round([...selected.values()].reduce((a,p)=>a+p.area_km2,0));
      el('selection').textContent = selected.size+' · '+area.toLocaleString(document.documentElement.lang)+' km² · '+km+' km · '+(Math.round(bearing/rad)+360)%360+'°';
    }

    function showPage(answer) {
      page = answer;
      list.replaceChildren(...page.parts.map(p => new Option(
        '#'+p.label+' · '+p.cells+' · '+Math.round(p.area_km2).toLocaleString(document.documentElement.lang)+' km²', p.id)));
      list.value = first()?.id || '';
      sync();
    }
    function select(part, multiple=false) {
      if (copying) setCopy(false);
      if (!multiple) selected.clear();
      if (part) {
        if (multiple && selected.has(part.id)) selected.delete(part.id);
        else selected.set(part.id,part);
      }
      if (!selected.size) el('selection').textContent = '';
      reset();
      highlight();
      sync();
    }
    async function query(fields, then) {
      const id = ++ticket;
      try {
        const result = await s.client.read(fields);
        if (result && id===ticket && available() && !disposed) then(result);
      } catch {
        if (id===ticket && !disposed) status(t('Cannot apply this change. Check the map and try again.'));
      }
    }
    click('whole', () => {
      const group = s.view?.groups?.find(g => g.id === el('group').value);
      if (!group || !available()) return;
      if (group.joined) return status(t('This chain touches other land. Cut a channel first.'));
      if (!group.parts.length) return status(t('No separate islands remain here.'));
      el('tool').value = 'move';
      el('tool').dispatchEvent(new Event('change'));
      selected.clear();
      for (const part of group.parts) selected.set(part.id, part);
      reset();
      highlight();
      sync();
      canvas.focus();
    });
    function changed(view) {
      const groups = view.groups || [];
      el('chains').hidden = !groups.length;
      el('group').replaceChildren(...groups.map((group,i) => new Option(
        '#' + (i+1) + ' · ' + t('Islands') + ' ' + group.members.filter(m=>m.cells).length, group.id)));
      el('group').selectedIndex = groups.length - 1;
      reading.changed(view);
      ++ticket;
      copying = false;
      el('copy').setAttribute('aria-pressed','false');
      tiles.clear();
      drag = labels = null;
      const last = s.ops.at(-1);
      if (['archipelago','reroll'].includes(last?.kind)) el('chain-seed').value = last.seed;
      brush.reset();
      const ids = [...selected.keys()];
      selected.clear();
      const report = view.reports.at(-1);
      const copies = Object.entries(report?.parents || {}).filter(([,parents])=>parents.some(id=>ids.includes(id)));
      const next = copies.length ? copies.map(([id])=>id) : ids;
      for (const part of view.parts) if (next.includes(part.id)) selected.set(part.id,part);
      el('selection').textContent='';
      reset();
      showPage(view);
      loadLabels(view);
      if (s.base !== view && !s.base.labelPixels) loadLabels(s.base);
    }
    function loadLabels(view) {
      const img = new Image();
      img.onload = () => {
        if (disposed || (s.base !== view && s.view !== view)) return;
        const c = document.createElement('canvas');
        c.width=img.width; c.height=img.height;
        const g=c.getContext('2d');
        g.drawImage(img,0,0);
        view.labelPixels={width:c.width,height:c.height,data:new Uint32Array(g.getImageData(0,0,c.width,c.height).data.buffer)};
        if (s.view === view) { labels=view.labelPixels; highlight(); }
        request();
      };
      img.src = view.labels;
    }

    function apply(kind) {
      if (!available() || !selected.size) return;
      for (const input of el('fields').querySelectorAll('input[type=number]')) {
        if (!input.value || !input.reportValidity()) return;
      }
      // Duplicate at the original coordinates would overlap the entire
      // source. Let the next drag or keyboard move place it instead.
      if (kind === 'duplicate' && destination().every((n,i)=>n===pivot()[i])) {
        setCopy(!copying);
        canvas.focus();
        return;
      }
      setDest(destination());
      edit(transaction(copying && kind === 'move' ? 'duplicate' : kind));
    }
    on(list,'change',() => select(page.parts[list.selectedIndex], el('multi').checked));
    on(list,'keydown',e => {
      if (e.key==='Enter' || e.key===' ') {
        e.preventDefault();
        const part = page.parts[list.selectedIndex];
        if (e.key === ' ') select(part, true);
        else {
          if (part && !selected.has(part.id)) select(part, el('multi').checked);
          canvas.focus();
        }
      }
    });
    for (const name of ['prev','next']) click(name, () =>
      query({offset:name==='prev'?Math.max(0,page.offset-64):page.offset+page.parts.length},showPage));
    on(el('fields'),'input',request);
    click('apply',()=>apply('move'));
    click('copy',()=>apply('duplicate'));
    click('remove',()=>apply('delete'));
    click('pivot',()=>{reset();request();});
    click('pan',()=>{pan=!pan;sync();});
    click('globe',()=>{map.toggle();sync();});
    click('centre',()=>{map.centreOn(anchor(first()),Math.max(4,map.zoom));request();});
    click('home',()=>{map.reset();request();});
    for (const direction of ['in','out']) click('zoom-'+direction,()=>{
      if (!s.view) return;
      map.centreOn(map.centre,map.zoom*(direction==='in'?2:.5));request();
    });

    function pointer(e) {
      const b=canvas.getBoundingClientRect();
      return map.pick(e.clientX-b.left,e.clientY-b.top);
    }
    on(canvas,'pointerdown',e=>{
      if (!s.view || s.busy || e.button!==0 || drag) return;
      const p=pointer(e);
      if (!p) return;
      canvas.focus();
      canvas.setPointerCapture(e.pointerId);
      const stroke = drag = {id:e.pointerId,p,centre:map.centre,x:e.clientX,y:e.clientY,pan:pan||s.original};
      if (stroke.pan) return;
      if (copying && selected.size && !brush.active) {
        stroke.selected = true;
        return;
      }
      if (brush.active) {
        stroke.paint = true;
        brush.start(p);
        return;
      }
      query({hit:cell(p),limit:1},answer=>{
        if (stroke.cancelled) return;
        if (!selected.has(answer.hit?.id) || e.shiftKey) {
          select(answer.hit, e.shiftKey || el('multi').checked);
        }
        if (answer.hit && !stroke.end && !page.parts.some(part => part.id === answer.hit.id)) {
          query({offset:Math.floor((answer.hit.label-1)/64)*64},showPage);
        }
        list.value=answer.hit?.id || '';
        stroke.selected = Boolean(answer.hit);
        if (stroke.selected && stroke.end && selected.size) place(stroke);
      });
    });
    function place(stroke) {
      const a = anchor(first());
      if (plane) setDest(a.map((x,i)=>plane.near(x+plane.delta(stroke.end,stroke.p)[i],i)));
      else setDest([a[0]+wrap(stroke.end[0]-stroke.p[0]),a[1]+stroke.end[1]-stroke.p[1]]);
      request();
      if (stroke.done) apply('move');
    }
    function motion(e) {
      if (!drag || drag.id!==e.pointerId) return;
      const dx=e.clientX-drag.x, dy=e.clientY-drag.y;
      if (drag.paint) {
        const p = pointer(e);
        if (p) brush.point(p);
        if (drag.done) brush.finish();
      } else if (drag.pan) {
        map.centreOn([drag.centre[0]-dx*180/map.scale,drag.centre[1]+dy*180/map.scale]);
        request();
      } else if (Math.hypot(dx,dy)>3 && pointer(e)) {
        drag.end=pointer(e);
        if (drag.selected && selected.size) place(drag);
      }
    }
    on(canvas,'pointermove',motion);
    on(canvas,'pointerup',e=>{
      if (drag?.id===e.pointerId) {
        drag.done=true;
        motion(e);
        drag=null;
      }
    });
    function cancel() {
      if (brush.cancel()) {
        drag = null;
        return true;
      }
      if (!drag && copying) {
        setCopy(false);
        reset();
        request();
        return true;
      }
      if (!drag) return false;
      drag.cancelled=true;
      drag=null;
      reset();
      request();
      return true;
    }
    on(canvas,'pointercancel',cancel);
    on(canvas,'keydown',e=>{
      const k=e.key, mod=e.ctrlKey||e.metaKey;
      if (mod && k.toLowerCase()==='z') el(e.shiftKey?'redo':'undo').click();
      else if (s.view && k in arrows && pan) {
        map.centreOn(nudge(map.centre,arrows[k],10/map.zoom));
      } else if (available() && brush.active) {
        if (!brush.keyboard(e)) return;
      } else if (!available() || !selected.size) return;
      else if (mod && k.toLowerCase()==='d') apply('duplicate');
      else if (k==='Delete') apply('delete');
      else if (k==='Enter') apply('move');
      else if (k.toLowerCase()==='s') el('snap').checked=!el('snap').checked;
      else if (k in arrows) {
        const step=number(el('snap').checked?'grid':'step')*(e.shiftKey?10:e.altKey ? .1 : 1);
        setDest(nudge(destination(),arrows[k],step));
      } else if (k==='[' || k===']') {
        el('turn').value=(number('turn')+(k==='['?-1:1)*number('angle'))%360;
      } else if (['-','+','='].includes(k)) {
        el('scale').value=Math.max(1,number('scale')+(k==='-'?-5:5));
      } else return;
      e.preventDefault();
      e.stopPropagation();
      request();
    });
    return {sync, changed, draw:request, cancel, destroy(){
      reading.dispose();
      disposed=true;
      events.abort();
      cancelAnimationFrame(raf);
    }};
  }
  root.AtlasShapeTools={create};
}(globalThis));

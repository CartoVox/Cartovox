/* The two views share one world-to-icosahedron quaternion and hinge mask.
   Only Save commits either. The camera turn belongs to this dialog. */
(() => {
  'use strict';
  const el = name => document.getElementById('dymaxion-' + name);
  const t = (key, values = {}) => window.AtlasInterfaceLanguage.t(key, values);
  const unit = v => v.map(x => x / Math.hypot(...v));
  const dot = (a, b) => a.reduce((sum, x, i) => sum + x * b[i], 0);
  const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
  const conjugate = ([w, x, y, z]) => [w, -x, -y, -z];
  function multiply([w,x,y,z], [v,a,b,c]) {
    return unit([w*v-x*a-y*b-z*c, w*a+x*v+y*c-z*b, w*b-x*c+y*v+z*a, w*c+x*b-y*a+z*v]);
  }
  function axisTurn(axis, angle) {
    return [Math.cos(angle/2), ...axis.map(x => x * Math.sin(angle/2))];
  }
  function matrix([w,x,y,z]) {
    return [1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y),
      2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x),
      2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)];
  }
  const transform = (m,x,y,z) => [m[0]*x+m[1]*y+m[2]*z, m[3]*x+m[4]*y+m[5]*z, m[6]*x+m[7]*y+m[8]*z];
  const identity = [1,0,0,0];
  function encode(mask, q) {
    const parts = q.map(v => Math.round(v * (q[0] < 0 ? -1e6 : 1e6)))
      .map(v => (v < 0 ? 'm' : 'p') + String(Math.abs(v)).padStart(7, '0'));
    return ['dymaxion', mask.toString(16).padStart(8,'0'), ...parts].join('-');
  }
  const unpack = value => Uint8Array.from(atob(value), c => c.charCodeAt(0));
  function location(canvas, e) {
    const box = canvas.getBoundingClientRect();
    return [(e.clientX-box.left)*canvas.width/box.width, (e.clientY-box.top)*canvas.height/box.height];
  }
  function options(select, rows) {
    const before = select.value;
    select.replaceChildren(...rows.map(([value, label]) => new Option(label, value)));
    if (rows.some(([value]) => String(value) === before)) select.value = before;
    select.disabled = !rows.length;
  }

  async function open(world, save) {
    const dialog = el('editor');
    if (dialog.open) return;
    const api = '/api/worlds/' + encodeURIComponent(world) + '/dymaxion';
    const abort = new AbortController();
    const {signal} = abort;
    const on = (target, event, fn) => target.addEventListener(event, fn, {signal});
    const p = window.AtlasMapProjection;
    const globe = el('globe'), net = el('net');
    const g = globe.getContext('2d'), n = net.getContext('2d');
    const face = el('face'), target = el('target'), cut = el('cut');
    const status = el('status');
    let pose = identity, initialPose, camera = identity, mask, shape, contours, directions, arcPoints;
    let pointer, grabbed, hover, frame, busy = true;
    let data, land, rgb;
    const setBusy = value => {
      busy = value;
      el('tools').disabled = value;
      el('save').disabled = value;
      el('export').disabled = value;
    };
    setBusy(true);
    status.textContent = t('Loading…');
    el('readout').textContent = '';
    n.clearRect(0,0,net.width,net.height);
    g.clearRect(0,0,globe.width,globe.height);
    on(dialog, 'close', () => { abort.abort(); cancelAnimationFrame(frame); });
    on(el('close'), 'click', () => dialog.close());
    dialog.showModal();
    async function read(url) {
      const res = await fetch(url, {signal});
      if (!res.ok) throw new Error();
      return res.json();
    }
    function restore(id) {
      const [, bits, ...parts] = id.split('-');
      pose = unit(parts.map(v => Number(v.slice(1)) * (v.startsWith('m') ? -1 : 1)));
      changeLayout(parseInt(bits, 16));
    }
    function cell(x,y,z) {
      const col = Math.min(data.width-1, Math.floor((Math.atan2(y,x)/(2*Math.PI)+.5)*data.width));
      const row = Math.min(data.height-1, Math.floor((.5-Math.asin(Math.max(-1,Math.min(1,z)))/Math.PI)*data.height));
      return row*data.width+col;
    }
    const dry = i => (land[i >> 3] >> (7-(i & 7))) & 1;
    function paint(image, pixel, source, light) {
      for (let c=0; c<3; c++) image.data[4*pixel+c] = rgb[3*source+c]*light;
      image.data[4*pixel+3] = 255;
    }

    // For a new hinge, any edge on the unique old path may be cut. The
    // first edge detaches the dragged face's branch and swings it over.
    function oldPath(start, end) {
      const paths = new Map([[start, []]]);
      for (const [node, path] of paths) {
        if (node === end) return path;
        shape.edges.forEach(({a,b}, i) => {
          if (!(mask & (1<<i)) || (a !== node && b !== node)) return;
          const next = a === node ? b : a;
          if (!paths.has(next)) paths.set(next, [...path, i]);
        });
      }
      return [];
    }
    function updateCuts() {
      const path = target.value === '' ? [] : oldPath(Number(face.value), Number(target.value));
      options(cut, path.map(i => [i, shape.edges[i].a+1 + ' – ' + (shape.edges[i].b+1)]));
      el('hinge').disabled = !path.length;
    }
    function updateTargets() {
      const id = Number(face.value), rows = [];
      shape.edges.forEach(({a,b}, i) => {
        if (mask & (1<<i) || (id !== a && id !== b)) return;
        const dest = id === a ? b : a;
        rows.push([dest, dest+1]);
      });
      options(target, rows);
      updateCuts();
      redraw();
    }
    function moveTriangle() {
      if (cut.value === '' || target.value === '') return;
      const a = Number(face.value), b = Number(target.value);
      const bit = shape.edges.findIndex(e => e.a === Math.min(a,b) && e.b === Math.max(a,b));
      changeLayout((mask | (1<<bit)) & ~(1<<Number(cut.value)));
      status.textContent = '';
    }
    function changeLayout(value) {
      if (value !== mask) {
        mask = value;
        shape = p.unfolded(mask);
        const id = encode(mask, identity);
        const scale = Math.min((net.width-20)/shape.width, (net.height-20)/shape.height);
        const width = shape.width*scale, height = shape.height*scale;
        const left = (net.width-width)/2, top = (net.height-height)/2;
        contours = p.outlines(id).map(tri => tri.map(([x,y]) => [left+x*width, top+y*height]));
        // Cache the inverse projection at preview resolution. A drag then
        // rotates unit vectors and samples the texture, with no new inverse.
        directions = [];
        for (let y=Math.floor(top); y<top+height; y+=2) {
          for (let x=Math.floor(left); x<left+width; x+=2) {
            const ll = p.fromFraction(id, (x+1-left)/width, (y+1-top)/height);
            if (!ll) continue;
            const lon = ll.lon*Math.PI/180, lat = ll.lat*Math.PI/180;
            directions.push([x,y, Math.cos(lat)*Math.cos(lon),Math.cos(lat)*Math.sin(lon),Math.sin(lat)]);
          }
        }
        updateTargets();
      }
      redraw();
    }
    function edgeValues(q, stride = 1) {
      const m = matrix(conjugate(q));
      return arcPoints.map(points => {
        let hits = 0, count = 0;
        for (let i=0; i<points.length; i+=stride) {
          hits += dry(cell(...transform(m,...points[i])));
          count++;
        }
        return hits/count;
      });
    }
    function snap(q) {
      const score = candidate => edgeValues(candidate, 8).reduce((sum,v,i) => sum + ((mask & (1<<i)) ? 0 : v), 0);
      let best = q, cost = score(q);
      for (const axis of [[1,0,0],[0,1,0],[0,0,1]]) {
        for (const angle of [-.009,.009]) {
          const trial = multiply(q,axisTurn(axis,angle)), next = score(trial);
          if (next < cost) { cost = next; best = trial; }
        }
      }
      return best;
    }

    const radius = globe.width*.454, centre = globe.width/2;
    let globeSkin;
    function drawGlobeSkin() {
      const image = g.createImageData(globe.width, globe.height), m = matrix(conjugate(camera));
      for (let y=0; y<globe.height; y++) {
        for (let x=0; x<globe.width; x++) {
          const east = (x+.5-centre)/radius, north = (centre-y-.5)/radius;
          const sq = 1-east*east-north*north;
          if (sq < 0) continue;
          const depth = Math.sqrt(sq);
          paint(image,y*globe.width+x,cell(...transform(m,depth,east,north)),.68+.32*depth);
        }
      }
      globeSkin = image;
    }
    function draw() {
      if (!data || !shape) return;
      if (!globeSkin) drawGlobeSkin();
      g.putImageData(globeSkin,0,0);
      const view = matrix(multiply(camera,conjugate(pose)));
      const toWorld = matrix(conjugate(pose));
      const quality = edgeValues(pose);
      const tint = i => mask & (1<<i) ? '#c9eff4' : 'hsl(' + (54-52*quality[i]) + ',100%,57%)';
      // Draw a translucent, faceted shell, then trace the seams directly
      // over the corresponding great-circle arcs on the ground.
      g.setLineDash([]);
      for (const f of shape.faces) {
        const points = f.corners.map(v => transform(view,...v));
        if (points.some(v => v[0] < 0)) continue;
        g.beginPath();
        points.forEach((v,j) => g[j ? 'lineTo' : 'moveTo'](centre+radius*1.035*v[1],centre-radius*1.035*v[2]));
        g.closePath(); g.fillStyle='rgba(200,238,255,.10)'; g.fill();
        g.strokeStyle='rgba(216,248,255,.44)'; g.lineWidth=1; g.stroke();
      }
      const touched = new Set();
      let crossings = 0;
      shape.edges.forEach((edge, i) => {
        const joined = Boolean(mask & (1<<i));
        g.setLineDash(joined ? [4,3] : []);
        g.strokeStyle = tint(i); g.lineWidth = joined ? 1 : 2.8; g.beginPath();
        let pen = false, previous;
        for (const v of arcPoints[i]) {
          const [depth,east,north] = transform(view,...v);
          if (depth >= 0) g[pen ? 'lineTo' : 'moveTo'](centre+radius*east,centre-radius*north);
          pen = depth >= 0;
          if (!joined) {
            const at = cell(...transform(toWorld,...v));
            touched.add(at);
            const current = dry(at);
            if (previous !== undefined && previous !== current) crossings++;
            previous = current;
          }
        }
        g.stroke();
      });
      const image = n.createImageData(net.width,net.height);
      for (const [x,y,a,b,c] of directions) {
        const source = cell(...transform(toWorld,a,b,c)), pixel = y*net.width+x;
        for (const offset of [0,1,net.width,net.width+1]) paint(image,pixel+offset,source,1);
      }
      n.putImageData(image,0,0);
      shape.edges.forEach(({a,b,shared},i) => {
        n.strokeStyle = tint(i); n.lineWidth = mask & (1<<i) ? 1 : 2;
        n.setLineDash(mask & (1<<i) ? [4,3] : []);
        for (const f of mask & (1<<i) ? [a] : [a,b]) {
          const [u,v] = shared.map(name => contours[f][shape.faces[f].names.indexOf(name)]);
          n.beginPath(); n.moveTo(...u); n.lineTo(...v); n.stroke();
        }
      });
      if (grabbed != null && grabbed >= 0) {
        for (const option of target.options) {
          const id = Number(option.value);
          n.beginPath();
          contours[id].forEach(([x,y],j) => n[j ? 'lineTo' : 'moveTo'](x,y));
          n.closePath();
          n.setLineDash([4,2]); n.strokeStyle='#fff'; n.lineWidth=2; n.stroke();
          if (hover === id) { n.fillStyle='rgba(255,211,105,.45)'; n.fill(); }
        }
      }
      n.setLineDash([]); n.textAlign='center'; n.textBaseline='middle'; n.font='bold 13px sans-serif';
      contours.forEach((points,i) => {
        const x = points.reduce((s,v) => s+v[0]/3,0), y = points.reduce((s,v) => s+v[1]/3,0);
        n.fillStyle = Number(face.value) === i ? '#704211' : '#19343d';
        n.beginPath(); n.arc(x,y,10,0,2*Math.PI); n.fill();
        n.fillStyle='#fff'; n.fillText(String(i+1),x,y);
      });
      const edgeKm = data.radius*Math.acos(1/Math.sqrt(5));
      const overland = quality.reduce((sum,v,i) => sum+((mask & (1<<i)) ? 0 : v),0);
      let area = 0, coast = 0;
      for (const index of touched) {
        if (!dry(index)) continue;
        const row = Math.floor(index/data.width), col = index%data.width;
        area += rowArea[row];
        if (!dry(row*data.width+(col+1)%data.width)) coast += meridianKm;
        if (!dry(row*data.width+(col+data.width-1)%data.width)) coast += meridianKm;
        if (row && !dry(index-data.width)) coast += parallelKm[row];
        if (row+1 < data.height && !dry(index+data.width)) coast += parallelKm[row+1];
      }
      el('readout').textContent = t('Seams over land: {km} km · {crossings} coast crossings. Cells touched: {coast} km of coastline · {percent}% of land.', {
        km: Math.round(overland*edgeKm), crossings, coast: Math.round(coast),
        percent: (landArea ? 100*area/landArea : 0).toFixed(2)});
    }
    let rowArea, parallelKm, meridianKm, landArea;
    function redraw() { cancelAnimationFrame(frame); frame = requestAnimationFrame(draw); }
    function trackball(e) {
      const [x,y] = location(globe,e);
      const east = (x-centre)/radius, north = (centre-y)/radius;
      return unit([Math.sqrt(Math.max(0,1-east*east-north*north)),east,north]);
    }
    function turn(delta, orbit, initialPose, initialCamera) {
      if (orbit) {
        camera = multiply(delta,initialCamera);
        globeSkin = null;
      } else {
        const worldTurn = multiply(multiply(conjugate(camera),conjugate(delta)),camera);
        const q = multiply(initialPose,worldTurn);
        pose = el('snap').checked ? snap(q) : q;
      }
      redraw();
    }
    on(globe,'pointerdown', e => {
      if (busy) return;
      pointer = {id:e.pointerId, from:trackball(e), pose, camera, twist:e.shiftKey, orbit:e.altKey, x:e.clientX};
      globe.setPointerCapture(e.pointerId);
    });
    on(globe,'pointermove', e => {
      if (!pointer || pointer.id !== e.pointerId) return;
      const end = trackball(e), start = pointer.from;
      const axis = cross(start,end);
      const delta = pointer.twist ? axisTurn([1,0,0],(e.clientX-pointer.x)/radius)
        : Math.hypot(...axis)<1e-9 ? identity : axisTurn(unit(axis), Math.acos(Math.max(-1,Math.min(1,dot(start,end)))));
      turn(delta,pointer.orbit,pointer.pose,pointer.camera);
    });
    on(globe,'lostpointercapture', () => {pointer = null;});
    on(globe,'keydown', e => {
      if (busy || !['ArrowRight','ArrowLeft','ArrowUp','ArrowDown'].includes(e.key)) return;
      e.preventDefault();
      const horizontal = ['ArrowRight','ArrowLeft'].includes(e.key);
      const sign = ['ArrowRight','ArrowDown'].includes(e.key) ? 1 : -1;
      turn(axisTurn(e.shiftKey ? [1,0,0] : horizontal ? [0,0,1] : [0,1,0], sign*.08),e.altKey,pose,camera);
    });
    function pick(e) {
      const [x,y] = location(net,e);
      return contours.findIndex(tri => tri.every(([px,py],i) => {
        const [qx,qy] = tri[(i+1)%3];
        return (qx-px)*(y-py)-(qy-py)*(x-px) <= .00001;
      }));
    }
    on(net,'pointerdown', e => {
      if (busy) return;
      grabbed = pick(e);
      if (grabbed < 0) return;
      face.value=String(grabbed); updateTargets(); net.setPointerCapture(e.pointerId);
    });
    on(net,'pointermove', e => {
      if (grabbed != null && grabbed >= 0) { hover = pick(e); redraw(); }
    });
    on(net,'pointerup', e => {
      if (busy || grabbed == null || grabbed < 0) return;
      const end = pick(e);
      if ([...target.options].some(option => option.value === String(end))) {
        target.value=String(end); updateCuts(); cut.selectedIndex=0; moveTriangle();
      } else if (end !== grabbed) status.textContent = t('Choose a face across a cut edge.');
      grabbed=null; hover=null; redraw();
    });
    on(net,'pointercancel', () => {grabbed=null; hover=null; redraw();});
    on(window,'atlas:interface-language-changed',redraw);
    on(face,'change',updateTargets); on(target,'change',updateCuts);
    on(el('hinge'),'click',moveTriangle);
    on(el('reset'),'click', () => {
      camera = identity;
      pose = initialPose;
      redraw();
    });
    on(el('fuller'),'click', () => restore(p.fullerNet));
    on(el('strip'),'click', () => restore(encode(0x01fff754,identity)));
    for (const mode of ['auto','rotate']) on(el(mode),'click',async () => {
      setBusy(true); status.textContent=t('Finding seams over water…');
      try {
        const best = await read(api+'?mode='+mode+'&projection='+encode(mask,pose));
        if (!signal.aborted) { restore(best.projection); status.textContent=''; }
      } catch { if (!signal.aborted) status.textContent=t('Could not read the Dymaxion net or terrain.'); }
      finally { if (!signal.aborted) setBusy(false); }
    });
    async function commit(exportMap) {
      setBusy(true);
      const saved = await save(encode(mask,pose));
      if (signal.aborted) return;
      if (!saved) {
        status.textContent=t('Could not save the world map.');
        setBusy(false);
        return;
      }
      dialog.close();
      if (exportMap) document.getElementById('btn-dl-polyhedral-map').click();
    }
    on(el('save'),'click', () => commit(false));
    on(el('export'),'click', () => commit(true));
    try {
      data = await read(api);
      if (signal.aborted) return;
      land = unpack(data.land); rgb = unpack(data.rgb);
      const step = Math.PI/data.height;
      meridianKm = data.radius*step;
      parallelKm = Array.from({length:data.height+1},(_,r) => 2*Math.PI*data.radius*Math.sin(r*step)/data.width);
      rowArea = parallelKm.slice(0,-1).map((_,r) => 2*Math.PI*(Math.cos(r*step)-Math.cos((r+1)*step))/data.width);
      landArea = 0;
      for (let i=0; i<data.width*data.height; i++) if (dry(i)) landArea+=rowArea[Math.floor(i/data.width)];
      options(face, Array.from({length:20},(_,i) => [i,i+1]));
      const angle = Math.acos(1/Math.sqrt(5));
      arcPoints = p.unfolded(0x01fff754).edges.map(({arc:[a,b]}) => Array.from({length:256},(_,i) => {
        const f = (i+.5)/256;
        return a.map((v,j) => (v*Math.sin(angle*(1-f))+b[j]*Math.sin(angle*f))/Math.sin(angle));
      }));
      restore(data.projection); initialPose = pose; status.textContent=''; setBusy(false);
    } catch { if (!signal.aborted) status.textContent=t('Could not read the Dymaxion net or terrain.'); }
  }
  window.AtlasDymaxionEditor = {open};
})();

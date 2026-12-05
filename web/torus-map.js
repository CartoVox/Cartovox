/* A doughnut planet on the World map (docs/design/torus-worlds.md).

   * The strip: the World map itself, the doughnut unrolled. With Loop on
     (the ringworld's preference, appearance.ringworldLoop) it turns both
     ways under a drag or the arrow keys (map-interactions.js, map-wrap.js).
   * The key: lines across the strip naming the outer equator, the tube's
     two poles (a quarter of the way round the tube) and the inner equator,
     which on the unturned strip is its top and bottom edge.
   * The doughnut view: the world's own map painted on the doughnut, which
     turns forever under a drag either way: sideways round the hole, up
     and down tumbling the doughnut over.

   Loads with the World workspace. */
(function attachAtlasTorusMap(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTorusMap = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function torusMapModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const TAU = 2 * Math.PI;

  /* The key's lines, at frame latitudes: the strip's middle row is the outer
     equator (v = 0), its edges the inner equator (v = ±180°) and the
     tube's poles lie where its ground faces straight up (v = ±90° on a
     round tube; the card's tube.pole_deg, `poleLatitude`): frame latitude
     is v / 2. */
  const KEY_LINES = Object.freeze([
    { lat: 0, label: 'Outer equator', kind: 'equator' },
    { lat: 45, label: 'North pole of the tube', kind: 'pole' },
    { lat: -45, label: 'South pole of the tube', kind: 'pole' },
    { lat: 90, label: 'Inner equator', kind: 'inner' },
  ]);

  /* The saved maps the doughnut can wear (maps/<id>.png). */
  const VIEWS = Object.freeze([
    { value: 'relief', label: 'Relief' }, { value: 'biomes', label: 'Biomes' },
    { value: 'realms', label: 'Realms' }, { value: 'koppen', label: 'Köppen climate' },
    { value: 'temperature', label: 'Temperature' }, { value: 'sunlight', label: 'Sunlight' },
  ]);

  /* A strip's frame (sheet shares, 0 at the west and north edges) of a
     point on the doughnut: u round the hole (0 at the strip's middle
     column), v round the tube (0 on the outer equator, the strip's middle
     row; positive toward the strip's top). */
  function stripShare(u, v) {
    const fx = (((u / TAU + 0.5) % 1) + 1) % 1;
    const fy = (((0.5 - v / TAU) % 1) + 1) % 1;
    return { fx, fy };
  }

  /* The frame latitude of the tube's north pole on a doughnut's card. */
  function poleLatitude(torus) {
    const degrees = Number(torus?.tube?.pole_deg);
    return Number.isFinite(degrees) && degrees > 0 && degrees < 180 ? degrees / 2 : 45;
  }

  /* Each pixel of a `width` x `height` picture of the doughnut of aspect
     R / r = `aspect` and tube section `tube` (web/flythrough-torus.js
     tubeOf; round when null), seen orthographically from `tilt` radians
     above its equatorial plane: the u and v the pixel shows and its shade
     (0 where the ray misses). The torus is sphere traced in units of r. */
  function lookup(width, height, aspect, tilt, tube = null) {
    const count = width * height;
    const us = new Float32Array(count);
    const vs = new Float32Array(count);
    const shade = new Float32Array(count);
    const round = !tube || tube.round;
    const lip = round ? 1 : tube.lipschitz;
    const half = aspect + (round ? 1 : Math.max(tube.outer, tube.top));
    const cosT = Math.cos(tilt);
    const sinT = Math.sin(tilt);
    // Big enough for the doughnut seen from any tilt.
    const scale = Math.min(width, height) / (2 * half + 0.4);
    const dx = -cosT;
    const dz = -sinT;
    const ux = -sinT;
    const uz = cosT;
    const far = half + 2;
    // A light from the viewer's upper left.
    let lx = -0.45 * cosT - 0.6 * sinT;
    let ly = -0.5;
    let lz = -0.45 * sinT + 0.6 * cosT;
    const ln = Math.hypot(lx, ly, lz);
    lx /= ln; ly /= ln; lz /= ln;
    for (let py = 0; py < height; py += 1) {
      const sy = (height / 2 - py - 0.5) / scale;
      for (let px = 0; px < width; px += 1) {
        const sx = (px + 0.5 - width / 2) / scale;
        let x = -dx * far + ux * sy;
        let y = sx;
        let z = -dz * far + uz * sy;
        let travelled = 0;
        let hit = false;
        for (let step = 0; step < 64 / lip && travelled < 2 * far + 2; step += 1) {
          const ring = Math.hypot(x, y) - aspect;
          const distance = round ? Math.hypot(ring, z) - 1
            : (Math.hypot(ring, z) - tube.radius(Math.atan2(z, ring))[0]) * lip;
          if (distance < 1e-3) { hit = true; break; }
          x += dx * distance; z += dz * distance;
          travelled += distance;
        }
        const index = py * width + px;
        if (!hit) continue;
        const reach = Math.hypot(x, y);
        const ring = reach - aspect;
        let nx = ring * x / reach;
        let ny = ring * y / reach;
        let nz = z;
        let v = Math.atan2(z, ring);
        if (!round) {
          // The section's own normal, and v by arc length round the tube.
          v = tube.vOf(v);
          const ground = tube.at(v);
          nx = ground.nx * x / reach;
          ny = ground.nx * y / reach;
          nz = ground.nz;
        }
        const lit = Math.max(0, nx * lx + ny * ly + nz * lz);
        shade[index] = 0.32 + 0.68 * lit;
        us[index] = Math.atan2(y, x);
        vs[index] = v;
      }
    }
    return { width, height, us, vs, shade };
  }

  /* Paint the doughnut: each pixel the strip's colour at its (u + turn, v),
     shaded. `strip` is the map's ImageData. */
  function paint(target, view, strip, turn) {
    const out = target.data;
    const source = strip.data;
    const sw = strip.width;
    const sh = strip.height;
    for (let i = 0; i < view.shade.length; i += 1) {
      const o = i * 4;
      const shade = view.shade[i];
      if (!shade) { out[o + 3] = 0; continue; }
      const share = stripShare(view.us[i] + turn, view.vs[i]);
      const s = (Math.min(sh - 1, Math.floor(share.fy * sh)) * sw + Math.min(sw - 1, Math.floor(share.fx * sw))) * 4;
      out[o] = source[s] * shade;
      out[o + 1] = source[s + 1] * shade;
      out[o + 2] = source[s + 2] * shade;
      out[o + 3] = 255;
    }
    return target;
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    let world = null;
    let card = null;

    const torus = () => Boolean(card?.torus);
    let retry = 0;

    /* The key across the strip, laid on the map's plate. */
    function renderKey() {
      let layer = el('torus-key-overlay');
      const show = torus() && el('torus-key-toggle')?.checked !== false;
      const control = el('torus-key-control');
      if (control) control.hidden = !torus();
      if (!show) {
        if (layer) layer.hidden = true;
        return;
      }
      const image = el('active-map-img');
      const rect = image?.naturalWidth && win.AtlasMapGeometry?.geoRectInLayout?.(image, null);
      if (!rect || !(rect.width > 0)) {
        // The map is still opening (its workspace hidden or its picture on
        // the way): look again shortly rather than wait for a turn.
        if (!retry) retry = win.setTimeout(() => { retry = 0; renderKey(); }, 250);
        return;
      }
      if (!layer) {
        const parent = image.offsetParent || el('map-container');
        if (!parent) return;
        layer = doc.createElement('div');
        layer.id = 'torus-key-overlay';
        layer.className = 'torus-key-overlay';
        layer.setAttribute('aria-hidden', 'true');
        parent.appendChild(layer);
      }
      layer.hidden = false;
      Object.assign(layer.style, { left: `${rect.left}px`, top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px` });
      const projection = win.AtlasMapProjection;
      const rows = [];
      const pole = poleLatitude(card.torus);
      for (const base of KEY_LINES) {
        const line = base.kind === 'pole' ? { ...base, lat: Math.sign(base.lat) * pole } : base;
        // The inner equator is both edges of an unturned strip; turned, it
        // is wherever frame latitude 90 has come to.
        const where = projection?.activeToFraction ? projection.activeToFraction(projection.centreLongitude?.() || 0, line.lat)
          : { y: (90 - line.lat) / 180 };
        const edge = Math.abs(where.y) < 1e-6 || Math.abs(where.y - 1) < 1e-6;
        const shares = line.kind === 'inner' && edge ? [0, 1] : [where.y];
        for (const share of shares) rows.push({ ...line, share });
      }
      layer.replaceChildren(...rows.map(row => {
        const node = doc.createElement('div');
        node.className = `torus-key-line torus-key-${row.kind}`;
        node.style.top = `${row.share * 100}%`;
        node.dataset.edge = row.share <= 0.02 ? 'top' : row.share >= 0.98 ? 'bottom' : '';
        const label = doc.createElement('span');
        label.textContent = t(row.label);
        node.append(label);
        return node;
      }));
    }

    /* The doughnut view, a dialog over the map. */
    function openDoughnut() {
      if (!torus() || el('torus-doughnut')) return;
      const aspect = Number(card.torus.aspect) || 3;
      // Its tube's section (web/flythrough-torus.js loads with the World map).
      const tube = card.torus.tube?.series && win.AtlasFlythroughTorus?.tubeOf
        ? win.AtlasFlythroughTorus.tubeOf(card.torus.tube.series) : null;
      const dialog = doc.createElement('dialog');
      dialog.id = 'torus-doughnut';
      dialog.className = 'flat-world-dialog torus-doughnut';
      dialog.setAttribute('aria-labelledby', 'torus-doughnut-title');
      const header = doc.createElement('header');
      header.className = 'panel-title-row';
      const title = doc.createElement('h2');
      title.id = 'torus-doughnut-title';
      title.textContent = t('Doughnut view');
      const close = doc.createElement('button');
      close.type = 'button';
      close.className = 'icon-btn';
      close.setAttribute('data-panel-close', '');
      close.setAttribute('aria-label', t('Close Doughnut view'));
      close.title = t('Close Doughnut view');
      close.textContent = '×';
      close.addEventListener('click', () => dialog.close());
      header.append(title, close);
      const note = doc.createElement('p');
      note.className = 'side-note';
      note.textContent = t('Drag or use the arrow keys: sideways turns the doughnut round its hole, up and down tumbles it over. It turns forever either way.');
      const toolbar = doc.createElement('div');
      toolbar.className = 'ringworld-toolbar';
      const viewLabel = doc.createElement('label');
      const viewCaption = doc.createElement('span');
      viewCaption.textContent = t('Map');
      const select = doc.createElement('select');
      for (const row of VIEWS) select.add(new win.Option(t(row.label), row.value));
      viewLabel.append(viewCaption, select);
      const readout = doc.createElement('output');
      readout.setAttribute('aria-live', 'polite');
      toolbar.append(viewLabel, readout);
      const canvas = doc.createElement('canvas');
      canvas.className = 'torus-doughnut-canvas';
      canvas.tabIndex = 0;
      canvas.setAttribute('role', 'img');
      canvas.setAttribute('aria-label', t('The doughnut planet, painted with its map'));
      const width = 640;
      const height = 400;
      canvas.width = width;
      canvas.height = height;
      dialog.append(header, note, toolbar, canvas);
      doc.body.append(dialog);
      const context = canvas.getContext('2d');
      const picture = context?.createImageData(width, height);
      let turn = 0;
      let tilt = 0.55;
      let view = null;
      let coarse = null;
      let strip = null;
      let frame = 0;

      function draw() {
        frame = 0;
        if (!context || !strip) return;
        const shown = view || coarse;
        if (!shown) return;
        if (shown.width === width) {
          context.putImageData(paint(picture, shown, strip, turn), 0, 0);
        } else {
          const small = context.createImageData(shown.width, shown.height);
          paint(small, shown, strip, turn);
          const scratch = doc.createElement('canvas');
          scratch.width = shown.width;
          scratch.height = shown.height;
          scratch.getContext('2d').putImageData(small, 0, 0);
          context.clearRect(0, 0, width, height);
          context.imageSmoothingEnabled = true;
          context.drawImage(scratch, 0, 0, width, height);
        }
        const degrees = value => Math.round((((value * 180 / Math.PI) % 360) + 540) % 360 - 180);
        readout.textContent = t('Turned {turn}° round the hole · seen from {tilt}° above the ring', {
          turn: degrees(turn), tilt: degrees(tilt) });
      }
      function schedule() {
        if (!frame) frame = win.requestAnimationFrame(draw);
      }
      /* A tumble re-traces the doughnut: at a quarter of the size while the
         hand is down, whole when it lets go. */
      function retrace(settled) {
        if (settled) {
          view = lookup(width, height, aspect, tilt, tube);
          coarse = null;
        } else {
          view = null;
          coarse = lookup(width / 4, height / 4, aspect, tilt, tube);
        }
        schedule();
      }
      async function load(name) {
        const url = `/api/worlds/${encodeURIComponent(world.id)}/file/maps/${encodeURIComponent(name)}.png?rev=`
          + encodeURIComponent(world.active_revision || '');
        try {
          const response = await win.fetch(url);
          if (!response.ok) throw new Error();
          const bitmap = await win.createImageBitmap(await response.blob());
          const scratch = doc.createElement('canvas');
          const scale = Math.min(1, 2048 / bitmap.width);
          scratch.width = Math.max(1, Math.round(bitmap.width * scale));
          scratch.height = Math.max(1, Math.round(bitmap.height * scale));
          const pen = scratch.getContext('2d');
          pen.drawImage(bitmap, 0, 0, scratch.width, scratch.height);
          bitmap.close?.();
          strip = pen.getImageData(0, 0, scratch.width, scratch.height);
          schedule();
        } catch {
          readout.textContent = t('The map’s picture could not be read.');
        }
      }
      select.addEventListener('change', () => load(select.value));
      let pressed = null;
      canvas.addEventListener('pointerdown', event => {
        pressed = { x: event.clientX, y: event.clientY };
        canvas.setPointerCapture?.(event.pointerId);
      });
      canvas.addEventListener('pointermove', event => {
        if (!pressed) return;
        const movedX = event.clientX - pressed.x;
        const movedY = event.clientY - pressed.y;
        pressed = { x: event.clientX, y: event.clientY };
        turn -= movedX * Math.PI / width;
        if (movedY) {
          tilt += movedY * Math.PI / height;
          retrace(false);
        } else schedule();
      });
      const release = () => {
        if (!pressed) return;
        pressed = null;
        if (!view) retrace(true);
      };
      canvas.addEventListener('pointerup', release);
      canvas.addEventListener('pointercancel', release);
      canvas.addEventListener('keydown', event => {
        const step = event.shiftKey ? Math.PI / 4 : Math.PI / 36;
        if (event.key === 'ArrowLeft') turn += step;
        else if (event.key === 'ArrowRight') turn -= step;
        else if (event.key === 'ArrowUp') tilt -= step;
        else if (event.key === 'ArrowDown') tilt += step;
        else return;
        event.preventDefault();
        if (event.key === 'ArrowUp' || event.key === 'ArrowDown') retrace(true);
        else schedule();
      });
      dialog.addEventListener('close', () => {
        if (frame) win.cancelAnimationFrame(frame);
        dialog.remove();
        el('torus-doughnut-view')?.focus?.();
      }, { once: true });
      dialog.showModal();
      retrace(true);
      load(select.value);
      canvas.focus();
      dialog.dataset.ready = 'true';
      return {
        state: () => ({ turn, tilt }),
      };
    }

    /* Called as any world opens (web/flat-world-map.js worldOpened). */
    function worldOpened(record, flatCard) {
      world = record && flatCard ? record : null;
      card = world ? flatCard : null;
      const open = el('torus-doughnut');
      if (open?.open && !torus()) open.close();
      renderKey();
    }

    function init() {
      el('torus-doughnut-view')?.addEventListener('click', openDoughnut);
      el('torus-key-toggle')?.addEventListener('change', renderKey);
      doc.addEventListener('cartovox:map-turned', renderKey);
      doc.addEventListener('cartovox:projection-changed', renderKey);
      doc.addEventListener('cartovox:map-moved', renderKey);
      el('active-map-img')?.addEventListener('load', renderKey);
      win.addEventListener('resize', renderKey, { passive: true });
      const opened = win.AtlasFlatWorldMap?.instance?.opened?.();
      if (opened?.world) worldOpened(opened.world, opened.card);
    }

    return Object.freeze({ init, worldOpened, openDoughnut, renderKey });
  }

  const api = { create, lookup, paint, stripShare, KEY_LINES, VIEWS };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return api;
}));

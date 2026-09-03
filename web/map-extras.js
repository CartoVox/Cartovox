/* Atlas Studio map extras: minimap, split view, and the time strip.

   Three instruments that sit on the World map without changing how the map
   itself pans, zooms or loads:

     * the minimap: the whole world in a corner, the visible window drawn on
       it, click or drag to jump;
     * split view: a second generated map on the same stage, clipped at a
       divider you drag, so two readings of one world line up exactly;
     * the time strip: Chronicle eras (and a Deep Time history when one is
       saved) scrubbed over the map -- events of the era drawn in place, the
       geological frame of the era shown beneath.

   The stage (`#map-container`) carries the pan/zoom transform. Everything
   drawn here lives inside it, so it moves with the map for free; the
   minimap reads the transform back through the image's screen rectangle. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapExtras = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const PLAY_INTERVAL_MS = 1600;

  /* The world plate is equirectangular and drawn with object-fit: contain,
     so the plate's box inside the stage is the largest 2:1 (or the image's
     own ratio) rectangle centred in it. */
  function plateBox(stageWidth, stageHeight, naturalWidth, naturalHeight) {
    const ratio = naturalWidth > 0 && naturalHeight > 0 ? naturalWidth / naturalHeight : 2;
    let width = stageWidth;
    let height = width / ratio;
    if (height > stageHeight) { height = stageHeight; width = height * ratio; }
    return {
      left: (stageWidth - width) / 2, top: (stageHeight - height) / 2, width, height,
    };
  }

  function lonLatToPlate(lon, lat) {
    return { x: (Number(lon) + 180) / 360 * 1000, y: (90 - Number(lat)) / 180 * 500 };
  }

  function createApi(doc, win) {
    let active = false;
    let observer = null;
    let resizer = null;
    const nodes = {};
    const appState = () => {
      try { return (typeof state !== 'undefined' && state) ? state : {}; } catch (_error) { return {}; }
    };
    const g = name => (typeof win[name] === 'function' ? win[name] : null);
    const el = id => doc.getElementById(id);
    const viewport = () => el('map-viewport');
    const stage = () => el('map-container');
    const image = () => el('active-map-img');
    const worldId = () => appState().activeWorldId || null;

    function make(tag, className, attrs = {}) {
      const node = doc.createElement(tag);
      if (className) node.className = className;
      Object.entries(attrs).forEach(([key, value]) => {
        if (value == null) return;
        if (key === 'text') node.textContent = value;
        else node.setAttribute(key, value);
      });
      return node;
    }

    function currentPlate() {
      const host = stage();
      const img = image();
      if (!host || !img) return null;
      return plateBox(host.clientWidth, host.clientHeight, img.naturalWidth, img.naturalHeight);
    }

    function fitToPlate(node) {
      const plate = currentPlate();
      if (!plate || !node) return;
      node.style.left = `${plate.left}px`;
      node.style.top = `${plate.top}px`;
      node.style.width = `${plate.width}px`;
      node.style.height = `${plate.height}px`;
    }

    /* ------------------------------------------------------------ toolbar */
    function hudButton(id, label, tip) {
      const existing = el(id);
      if (existing) return existing;
      const tools = viewport()?.querySelector('.map-hud-tools');
      if (!tools) return null;
      const button = make('button', 'hud-action', {
        id, type: 'button', 'aria-pressed': 'false', 'data-tip': tip, 'aria-label': label,
      });
      button.textContent = label;
      const zoom = tools.querySelector('.zoom-controls');
      if (zoom) tools.insertBefore(button, zoom); else tools.appendChild(button);
      return button;
    }

    /* ============================================================ minimap */
    const mini = { on: false, card: null, img: null, frame: null, drag: false };

    function ensureMinimap() {
      if (mini.card) return mini.card;
      const host = viewport();
      if (!host) return null;
      mini.card = make('div', 'map-minimap', { hidden: '', 'aria-label': 'Minimap', role: 'group' });
      mini.img = make('img', 'map-minimap-img', { alt: '' });
      mini.frame = make('div', 'map-minimap-frame');
      const hint = make('span', 'map-minimap-hint', { text: 'Drag to move the view' });
      mini.card.append(mini.img, mini.frame, hint);
      host.appendChild(mini.card);
      const jump = event => {
        const box = mini.img.getBoundingClientRect();
        if (!box.width) return;
        const fx = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
        const fy = Math.min(1, Math.max(0, (event.clientY - box.top) / box.height));
        centreOn(fx, fy);
      };
      mini.card.addEventListener('pointerdown', event => {
        if (event.button !== 0) return;
        event.preventDefault();
        mini.drag = true;
        mini.card.setPointerCapture?.(event.pointerId);
        jump(event);
      });
      mini.card.addEventListener('pointermove', event => { if (mini.drag) jump(event); });
      const stop = () => { mini.drag = false; };
      mini.card.addEventListener('pointerup', stop);
      mini.card.addEventListener('pointercancel', stop);
      return mini.card;
    }

    /* Put the image point (fx, fy) at the viewport centre by moving the pan
       the map already owns, then let the map clamp and redraw itself. */
    function centreOn(fx, fy) {
      const img = image();
      const host = viewport();
      const st = appState();
      if (!img || !host || !st.mapPan) return;
      const plate = plateRectOnScreen();
      if (!plate) return;
      const box = host.getBoundingClientRect();
      const targetX = plate.left + fx * plate.width;
      const targetY = plate.top + fy * plate.height;
      st.mapPan = {
        x: st.mapPan.x + (box.left + box.width / 2 - targetX),
        y: st.mapPan.y + (box.top + box.height / 2 - targetY),
      };
      g('clampPan')?.();
      g('updateMapTransform')?.();
      syncMinimap();
    }

    /* The plate's rectangle on screen: the image's box shrunk to the plate
       it contains (object-fit: contain leaves letterbox around it). */
    function plateRectOnScreen() {
      const img = image();
      if (!img?.naturalWidth) return null;
      const box = img.getBoundingClientRect();
      if (!box.width) return null;
      const plate = plateBox(box.width, box.height, img.naturalWidth, img.naturalHeight);
      return { left: box.left + plate.left, top: box.top + plate.top, width: plate.width, height: plate.height };
    }

    function syncMinimap() {
      if (!mini.on || !mini.card) return;
      const img = image();
      const host = viewport();
      if (!img?.src || !host) return;
      if (mini.img.getAttribute('src') !== img.getAttribute('src')) mini.img.src = img.src;
      const plate = plateRectOnScreen();
      if (!plate) return;
      const box = host.getBoundingClientRect();
      const left = Math.max(0, (box.left - plate.left) / plate.width);
      const top = Math.max(0, (box.top - plate.top) / plate.height);
      const right = Math.min(1, (box.right - plate.left) / plate.width);
      const bottom = Math.min(1, (box.bottom - plate.top) / plate.height);
      mini.frame.style.left = `${(left * 100).toFixed(2)}%`;
      mini.frame.style.top = `${(top * 100).toFixed(2)}%`;
      mini.frame.style.width = `${(Math.max(0, right - left) * 100).toFixed(2)}%`;
      mini.frame.style.height = `${(Math.max(0, bottom - top) * 100).toFixed(2)}%`;
      mini.card.classList.toggle('is-whole', left <= 0.001 && top <= 0.001 && right >= 0.999 && bottom >= 0.999);
    }

    function setMinimap(on) {
      ensureMinimap();
      if (!mini.card) return;
      mini.on = on;
      mini.card.hidden = !on;
      el('btn-map-minimap')?.setAttribute('aria-pressed', String(on));
      try { win.localStorage.setItem('atlasStudio.mapMinimap', on ? 'on' : 'off'); } catch (_error) { /* private mode */ }
      if (on) syncMinimap();
    }

    /* ========================================================== split view */
    const split = { on: false, img: null, divider: null, pick: null, labels: null, fraction: 0.5, view: null, drag: false };

    function catalogViews() {
      const views = Array.isArray(appState().mapCatalog) ? appState().mapCatalog : [];
      return views.filter(view => view.available !== false && view.url);
    }

    function ensureSplit() {
      if (split.divider) return split.divider;
      const host = viewport();
      const st = stage();
      if (!host || !st) return null;
      split.img = make('img', 'map-split-img', { alt: 'Second map view for comparison', hidden: '' });
      st.appendChild(split.img);
      split.divider = make('div', 'map-split-divider', { hidden: '', role: 'separator', 'aria-orientation': 'vertical', 'aria-label': 'Split view divider' });
      const handle = make('div', 'map-split-handle');
      handle.setAttribute('data-tip', 'Drag to move the divider');
      split.divider.appendChild(handle);
      split.labels = make('div', 'map-split-labels', { hidden: '' });
      const left = make('span', 'map-split-label map-split-label-left');
      const rightWrap = make('label', 'map-split-label map-split-label-right');
      const rightCaption = make('span', null, { text: 'Compare with' });
      split.pick = make('select', 'map-split-pick', { 'aria-label': 'Second map view' });
      rightWrap.append(rightCaption, split.pick);
      split.labels.append(left, rightWrap);
      host.append(split.divider, split.labels);
      /* The map pans on pointerdown anywhere in the viewport and swallows
         the event; the picker must keep its own. */
      ['pointerdown', 'mousedown', 'click', 'wheel', 'dblclick'].forEach(type => {
        split.labels.addEventListener(type, event => event.stopPropagation());
      });
      split.pick.addEventListener('change', event => {
        event.stopPropagation();
        setSplitView(split.pick.value);
      });
      const drag = event => {
        const box = host.getBoundingClientRect();
        split.fraction = Math.min(0.96, Math.max(0.04, (event.clientX - box.left) / box.width));
        syncSplit();
      };
      split.divider.addEventListener('pointerdown', event => {
        if (event.button !== 0) return;
        event.preventDefault();
        event.stopPropagation();
        split.drag = true;
        split.divider.setPointerCapture?.(event.pointerId);
        split.divider.classList.add('is-dragging');
      });
      split.divider.addEventListener('pointermove', event => { if (split.drag) drag(event); });
      const stop = () => { split.drag = false; split.divider.classList.remove('is-dragging'); };
      split.divider.addEventListener('pointerup', stop);
      split.divider.addEventListener('pointercancel', stop);
      split.divider.addEventListener('keydown', event => {
        if (event.key === 'ArrowLeft') { split.fraction = Math.max(0.04, split.fraction - 0.02); syncSplit(); }
        if (event.key === 'ArrowRight') { split.fraction = Math.min(0.96, split.fraction + 0.02); syncSplit(); }
      });
      split.divider.tabIndex = 0;
      return split.divider;
    }

    function fillSplitPicker() {
      const views = catalogViews();
      const current = appState().activeLayer || null;
      split.pick.replaceChildren();
      views.forEach(view => {
        const option = make('option', null, { value: view.id, text: view.title || view.id });
        split.pick.appendChild(option);
      });
      if (!split.view || !views.some(view => view.id === split.view)) {
        const other = views.find(view => view.id !== current && /biome|realm|climate|koppen|drain/i.test(view.id))
          || views.find(view => view.id !== current) || views[0];
        split.view = other ? other.id : null;
      }
      if (split.view) split.pick.value = split.view;
    }

    function setSplitView(id) {
      const view = catalogViews().find(row => row.id === id);
      split.view = view ? view.id : null;
      if (view && split.img) split.img.src = view.url;
      syncSplit();
    }

    function syncSplit() {
      if (!split.on || !split.divider) return;
      const host = viewport();
      if (!host) return;
      const box = host.getBoundingClientRect();
      const x = box.width * split.fraction;
      split.divider.style.left = `${x}px`;
      split.labels.style.setProperty('--split-x', `${x}px`);
      /* The clip is in the image's own box; translate the divider's screen x
         into that box so the seam stays put while the map pans. */
      const plate = split.img.getBoundingClientRect();
      if (plate.width) {
        const local = Math.min(1, Math.max(0, (box.left + x - plate.left) / plate.width));
        split.img.style.clipPath = `inset(0 0 0 ${(local * 100).toFixed(3)}%)`;
      }
      const leftLabel = split.labels.querySelector('.map-split-label-left');
      const activeTitle = el('map-view-name')?.textContent?.trim() || el('active-map-view-title')?.textContent?.trim() || 'Current view';
      if (leftLabel) leftLabel.textContent = activeTitle;
      split.divider.setAttribute('aria-valuenow', String(Math.round(split.fraction * 100)));
    }

    function setSplit(on) {
      ensureSplit();
      if (!split.divider) return;
      split.on = on;
      split.divider.hidden = !on;
      split.labels.hidden = !on;
      split.img.hidden = !on;
      el('btn-map-split')?.setAttribute('aria-pressed', String(on));
      if (on) {
        fillSplitPicker();
        if (split.view) setSplitView(split.view);
        fitToPlate(split.img);
        syncSplit();
      }
    }

    /* ========================================================= time strip */
    const time = {
      on: false, strip: null, overlay: null, frame: null, lanes: [], lane: 0, index: -1,
      playing: false, timer: 0, loadedFor: null, nodes: {},
    };

    async function loadTimeline() {
      const id = worldId();
      if (!id || time.loadedFor === id) return;
      time.loadedFor = id;
      time.lanes = [];
      try {
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(id)}/historical-map`);
        const data = await response.json();
        const eras = Array.isArray(data.eras) ? data.eras : [];
        if (eras.length) {
          time.lanes.push({
            id: 'chronicle', label: 'Chronicle', kind: 'events',
            steps: eras.map(era => ({
              id: era.id, title: era.title || 'Era', caption: era.year_label || '',
              events: Array.isArray(era.events) ? era.events : [],
            })),
          });
        }
      } catch (_error) { /* no chronicle for this world */ }
      try {
        const listResponse = await win.fetch('/api/geologic-histories');
        const listData = await listResponse.json();
        const histories = Array.isArray(listData.histories) ? listData.histories : [];
        const latest = histories[0];
        if (latest?.id) {
          const response = await win.fetch(`/api/geologic-history/${encodeURIComponent(latest.id)}`);
          const history = await response.json();
          const snapshots = (history.snapshots || []).filter(row => row.frame_url);
          if (snapshots.length) {
            time.lanes.push({
              id: 'deep-time', label: `Deep Time · ${history.name || history.label || latest.id}`, kind: 'frames',
              steps: snapshots.map(row => ({
                id: String(row.age_myr ?? row.index ?? ''),
                title: row.label || row.title || `${Number(row.age_myr || 0).toFixed(0)} Myr ago`,
                caption: row.age_myr != null ? `${Number(row.age_myr).toFixed(0)} million years before present` : '',
                frameUrl: row.frame_url,
              })),
            });
          }
        }
      } catch (_error) { /* no saved deep-time history */ }
    }

    function ensureTimeline() {
      if (time.strip) return time.strip;
      const host = viewport();
      const st = stage();
      if (!host || !st) return null;
      time.overlay = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
      time.overlay.setAttribute('class', 'map-timeline-overlay');
      time.overlay.setAttribute('viewBox', '0 0 1000 500');
      time.overlay.setAttribute('preserveAspectRatio', 'none');
      time.overlay.setAttribute('aria-hidden', 'true');
      time.overlay.hidden = true;
      time.frame = make('img', 'map-timeline-frame', { alt: '', hidden: '' });
      st.append(time.frame, time.overlay);

      time.strip = make('div', 'map-timeline', { hidden: '', role: 'region', 'aria-label': 'Time strip' });
      const head = make('div', 'map-timeline-head');
      const play = make('button', 'map-timeline-play', { type: 'button', 'aria-label': 'Play', 'data-tip': 'Play through the eras' });
      const lanePick = make('select', 'map-timeline-lane', { 'aria-label': 'Timeline source' });
      const title = make('strong', 'map-timeline-title');
      const caption = make('span', 'map-timeline-caption');
      const close = make('button', 'map-timeline-close', { type: 'button', 'aria-label': 'Close the time strip', text: '×' });
      head.append(play, lanePick, title, caption, close);
      const rail = make('div', 'map-timeline-rail');
      const ticks = make('div', 'map-timeline-ticks');
      const range = make('input', 'map-timeline-range', { type: 'range', min: '0', max: '0', step: '1', value: '0', 'aria-label': 'Scrub through time' });
      rail.append(ticks, range);
      const legend = make('div', 'map-timeline-legend');
      time.strip.append(head, rail, legend);
      host.appendChild(time.strip);
      time.nodes = { play, lanePick, title, caption, close, ticks, range, legend };

      play.addEventListener('click', () => setPlaying(!time.playing));
      close.addEventListener('click', () => setTimeline(false));
      lanePick.addEventListener('change', () => { time.lane = Number(lanePick.value) || 0; time.index = 0; renderTimeline(); });
      range.addEventListener('input', () => { time.index = Number(range.value); renderStep(); });
      ticks.addEventListener('click', event => {
        const tick = event.target.closest('[data-step]');
        if (!tick) return;
        time.index = Number(tick.dataset.step);
        range.value = String(time.index);
        renderStep();
      });
      return time.strip;
    }

    function setPlaying(on) {
      time.playing = on;
      time.nodes.play.classList.toggle('is-playing', on);
      time.nodes.play.setAttribute('aria-label', on ? 'Pause' : 'Play');
      win.clearInterval(time.timer);
      if (on) {
        time.timer = win.setInterval(() => {
          const lane = time.lanes[time.lane];
          if (!lane) { setPlaying(false); return; }
          time.index = (time.index + 1) % lane.steps.length;
          time.nodes.range.value = String(time.index);
          renderStep();
        }, PLAY_INTERVAL_MS);
      }
    }

    function renderTimeline() {
      const lane = time.lanes[time.lane];
      const n = time.nodes;
      n.lanePick.replaceChildren();
      time.lanes.forEach((row, index) => {
        n.lanePick.appendChild(make('option', null, { value: String(index), text: row.label }));
      });
      n.lanePick.value = String(time.lane);
      n.lanePick.hidden = time.lanes.length < 2;
      n.ticks.replaceChildren();
      if (!lane) {
        n.title.textContent = 'Nothing to scrub yet';
        n.caption.textContent = 'Add eras in Write · Chronicle, or run a Deep Time history.';
        n.range.max = '0';
        n.range.disabled = true;
        n.legend.replaceChildren();
        time.overlay.hidden = true;
        time.frame.hidden = true;
        return;
      }
      n.range.disabled = false;
      n.range.max = String(Math.max(0, lane.steps.length - 1));
      if (time.index < 0 || time.index >= lane.steps.length) time.index = 0;
      n.range.value = String(time.index);
      lane.steps.forEach((step, index) => {
        const tick = make('button', 'map-timeline-tick', { type: 'button', 'data-step': String(index), 'data-tip': `${step.title}${step.caption ? ' · ' + step.caption : ''}` });
        tick.style.left = `${lane.steps.length > 1 ? (index / (lane.steps.length - 1)) * 100 : 50}%`;
        const dot = make('i');
        const label = make('span', null, { text: step.title });
        tick.append(dot, label);
        n.ticks.appendChild(tick);
      });
      renderStep();
    }

    function renderStep() {
      const lane = time.lanes[time.lane];
      const n = time.nodes;
      if (!lane) return;
      const step = lane.steps[time.index];
      if (!step) return;
      n.title.textContent = step.title;
      n.caption.textContent = step.caption || '';
      n.ticks.querySelectorAll('.map-timeline-tick').forEach(tick => {
        const index = Number(tick.dataset.step);
        tick.classList.toggle('is-current', index === time.index);
        tick.classList.toggle('is-past', index < time.index);
      });
      if (lane.kind === 'frames') {
        time.overlay.hidden = true;
        time.frame.hidden = false;
        fitToPlate(time.frame);
        if (time.frame.getAttribute('src') !== step.frameUrl) time.frame.src = step.frameUrl;
        n.legend.replaceChildren(make('span', 'map-timeline-note', { text: 'Geological frame drawn over the present-day map. Close the strip to return to the present.' }));
        return;
      }
      time.frame.hidden = true;
      time.overlay.hidden = false;
      fitToPlate(time.overlay);
      drawEvents(lane, time.index);
    }

    function drawEvents(lane, upto) {
      const svgNS = 'http://www.w3.org/2000/svg';
      time.overlay.replaceChildren();
      const shown = [];
      lane.steps.forEach((step, index) => {
        step.events.forEach(event => {
          const current = index === upto;
          const persists = event.persistent && index < upto;
          if (!current && !persists) return;
          const coords = event.geometry?.coordinates;
          if (!Array.isArray(coords) || !coords.length) return;
          const colour = event.colour || '#e4b85f';
          const type = event.geometry?.type || 'point';
          const opacity = current ? 1 : 0.45;
          if (type === 'point') {
            const pair = Array.isArray(coords[0]) ? coords[0] : coords;
            const point = lonLatToPlate(pair[0], pair[1]);
            const ring = doc.createElementNS(svgNS, 'circle');
            ring.setAttribute('cx', point.x.toFixed(2)); ring.setAttribute('cy', point.y.toFixed(2));
            ring.setAttribute('r', current ? '7' : '4');
            ring.setAttribute('class', `map-timeline-point${current ? ' is-current' : ''}`);
            ring.style.setProperty('--event-colour', colour);
            ring.style.opacity = String(opacity);
            time.overlay.appendChild(ring);
          } else {
            const points = coords.map(pair => lonLatToPlate(pair[0], pair[1]));
            const shape = doc.createElementNS(svgNS, type === 'area' ? 'polygon' : 'polyline');
            shape.setAttribute('points', points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' '));
            shape.setAttribute('class', `map-timeline-${type === 'area' ? 'area' : 'line'}${current ? ' is-current' : ''}`);
            shape.style.setProperty('--event-colour', colour);
            shape.style.opacity = String(opacity);
            time.overlay.appendChild(shape);
          }
          shown.push({ event, current });
        });
      });
      const legend = time.nodes.legend;
      legend.replaceChildren();
      if (!shown.length) {
        legend.appendChild(make('span', 'map-timeline-note', { text: 'No mapped events in this era. Draw one in Write · Chronicle.' }));
        return;
      }
      shown.filter(row => row.current).slice(0, 8).forEach(row => {
        const chip = make('span', 'map-timeline-event');
        const swatch = make('i');
        swatch.style.setProperty('--event-colour', row.event.colour || '#e4b85f');
        chip.append(swatch, make('span', null, { text: row.event.title || row.event.type || 'Event' }));
        legend.appendChild(chip);
      });
    }

    async function setTimeline(on) {
      ensureTimeline();
      if (!time.strip) return;
      time.on = on;
      el('btn-map-timeline')?.setAttribute('aria-pressed', String(on));
      if (!on) {
        setPlaying(false);
        time.strip.hidden = true;
        time.overlay.hidden = true;
        time.frame.hidden = true;
        viewport()?.classList.remove('has-timeline');
        return;
      }
      time.strip.hidden = false;
      viewport()?.classList.add('has-timeline');
      time.nodes.title.textContent = 'Reading the world’s history…';
      time.nodes.caption.textContent = '';
      await loadTimeline();
      time.lane = 0;
      renderTimeline();
    }

    /* ============================================================ wiring */
    function onStageChange() {
      syncMinimap();
      if (split.on) syncSplit();
      if (time.on) {
        const lane = time.lanes[time.lane];
        if (lane?.kind === 'frames') fitToPlate(time.frame); else fitToPlate(time.overlay);
      }
    }

    function onImageLoad() {
      if (split.on) fitToPlate(split.img);
      if (time.loadedFor && time.loadedFor !== worldId()) { time.loadedFor = null; if (time.on) setTimeline(true); }
      onStageChange();
    }

    function init() {
      if (active) return;
      const host = viewport();
      const st = stage();
      if (!host || !st) return;
      active = true;
      /* The resolution claim rides on top of the view group -- Planet,
         Export, Map detail -- as its own thin row, out of the map. */
      const badge = el('map-resolution-badge');
      const viewGroup = host.querySelector('.map-hud-view');
      if (badge && viewGroup && badge.parentElement !== viewGroup) {
        viewGroup.insertBefore(badge, viewGroup.firstChild);
      }
      hudButton('btn-map-minimap', 'Minimap', 'Minimap: the whole world with your view drawn on it. Drag to move.')
        ?.addEventListener('click', () => setMinimap(!mini.on));
      hudButton('btn-map-split', 'Split view', 'Split view: a second map view on the same stage, divided where you drag.')
        ?.addEventListener('click', () => setSplit(!split.on));
      hudButton('btn-map-timeline', 'Time strip', 'Time strip: scrub Chronicle eras and Deep Time frames over the map.')
        ?.addEventListener('click', () => setTimeline(!time.on));
      if (typeof win.MutationObserver === 'function') {
        observer = new win.MutationObserver(onStageChange);
        observer.observe(st, { attributes: true, attributeFilter: ['style'] });
      }
      if (typeof win.ResizeObserver === 'function') {
        resizer = new win.ResizeObserver(onStageChange);
        resizer.observe(host);
      }
      image()?.addEventListener('load', onImageLoad);
      let remembered = 'off';
      try { remembered = win.localStorage.getItem('atlasStudio.mapMinimap') || 'off'; } catch (_error) { remembered = 'off'; }
      if (remembered === 'on') setMinimap(true);
    }

    function dispose() {
      if (!active) return;
      active = false;
      observer?.disconnect();
      resizer?.disconnect();
      image()?.removeEventListener('load', onImageLoad);
      setPlaying(false);
    }

    return Object.freeze({
      init, dispose, setMinimap, setSplit, setTimeline, syncMinimap, plateBox, lonLatToPlate,
    });
  }

  const api = { create: createApi, plateBox, lonLatToPlate };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = createApi(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));

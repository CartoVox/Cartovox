/* One placement model for World workbenches, inspectors and detail cards.
   Keep panels in their original DOM: map and editor controllers still own their
   events, close buttons, pending work and focus. Only the map viewport resizes. */
(function attachMapPanelMove(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapPanelMove = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapPanelMoveModule() {
  'use strict';
  const STORE = 'cartovox.mapPanels';
  const ZONES = ['left', 'right', 'bottom', 'floating'];
  const HEIGHTS = ['peek', 'half', 'full'];
  const LABEL = {left: 'Left', right: 'Right', bottom: 'Bottom', floating: 'Floating panel',
    peek: 'Peek', half: 'Half height', full: 'Full height'};
  const HELP = 'Drag to dock or float. Click to cycle positions, use arrows to move, or press Home to reset.';
  const GAP = 8;
  const t = (key, args) => globalThis.AtlasInterfaceLanguage?.t(key, args) ?? key;
  const clamp = (n, lo, hi) => Math.max(lo, Math.min(n, hi));
  function clampAxis(value, low, high, min, max) {
    return clamp(value, min - low, max - high);
  }
  function clampOffset(offset, base, bounds) {
    return {
      x: Math.round(clampAxis(Number(offset?.x) || 0, base.left, base.right, bounds.left, bounds.right)),
      y: Math.round(clampAxis(Number(offset?.y) || 0, base.top, base.bottom, bounds.top, bounds.bottom)),
    };
  }

  function readPlaces(storage) {
    let saved;
    try { saved = JSON.parse(storage?.getItem(STORE)); } catch (_) { return {}; }
    const places = {};
    for (const [key, value] of Object.entries(saved || {})) {
      if (!value || typeof value !== 'object' || Array.isArray(value) || key === '__proto__') continue;
      const place = {};
      if (ZONES.includes(value.dock)) place.dock = value.dock;
      if (HEIGHTS.includes(value.sheet)) place.sheet = value.sheet;
      if (Number.isFinite(value.x) && Number.isFinite(value.y) && (value.x || value.y || place.dock === 'floating')) {
        place.x = Math.round(value.x); place.y = Math.round(value.y);
      }
      if (value.folded === true) place.folded = true;
      if (Object.keys(place).length) places[key] = place;
    }
    return places;
  }
  function writePlaces(storage, places) {
    try {
      const kept = Object.fromEntries(Object.entries(places).filter(([, p]) => p.dock || p.sheet || p.folded || p.x || p.y));
      if (Object.keys(kept).length) storage.setItem(STORE, JSON.stringify(kept));
      else storage.removeItem(STORE);
    } catch (_) { /* Placement remains available with storage disabled. */ }
  }
  function dropZone(x, y, box) {
    const edge = Math.min(64, box.width / 5, box.height / 4);
    const distances = [[y >= box.top ? box.bottom - y : Infinity, 'bottom'],
      [x - box.left, 'left'], [box.right - x, 'right']].sort((a, b) => a[0] - b[0]);
    return distances[0][0] <= edge ? distances[0][1] : 'floating';
  }
  function sheetHeights(height, header = 60) {
    const peek = Math.min(height, Math.max(52, header));
    return {peek, half: Math.max(peek, Math.round(height * .52)), full: height};
  }
  const rect = (left, top, width, height) => ({left, top, width, height, right: left + width, bottom: top + height});
  function pixels(node, name, value) {
    const css = Math.round(value) + 'px';
    if (node.style.getPropertyValue(name) !== css) node.style.setProperty(name, css);
  }
  function position(node, box) {
    pixels(node, '--panel-x', box.left); pixels(node, '--panel-y', box.top);
    pixels(node, '--panel-w', box.width); pixels(node, '--panel-h', box.height);
  }

  function create(doc = globalThis.document, win = globalThis.window) {
    const layout = doc.querySelector('#tab-studio .studio-layout');
    const studio = doc.getElementById('tab-studio');
    const panels = new Map(), tabs = new Map(), selected = new Map();
    let places = readPlaces(win.localStorage), frame = 0, drag = null, guides = null, area = null;
    const phone = () => win.matchMedia('(max-width: 620px)').matches;
    const visible = node => node && node.getClientRects().length && !node.hidden;
    const store = () => writePlaces(win.localStorage, places);
    const placeOf = e => places[e.key] || {};
    function zone(e) {
      const p = placeOf(e);
      if (phone() && (!e.ambient || p.dock || p.sheet)) return 'bottom';
      if (p.dock) return p.dock;
      if (p.x || p.y) return 'floating';
      if (e.ambient) return 'home';
      return win.innerHeight < 480 && win.innerWidth > win.innerHeight ? 'right' : e.home;
    }
    function queue() {
      if (!frame) frame = win.requestAnimationFrame(() => { frame = 0; sync(); });
    }
    function label(e) {
      const text = e.head.querySelector('h2,h3,strong,[data-i18n]')?.textContent.trim();
      return e.panel.getAttribute('aria-label') || text || e.head.getAttribute('aria-label') || t('Move this panel');
    }
    function tabRow(side, members, box) {
      let row = tabs.get(side);
      if (!row && members.length < 2) return;
      if (!row) {
        row = doc.createElement('div'); row.className = 'panel-dock-tabs';
        tabs.set(side, row); layout.append(row);
      }
      row.hidden = members.length < 2;
      if (row.hidden) return;
      position(row, box);
      for (const ch of [...row.children]) if (!members.some(e => e.key === ch.dataset.panel)) ch.remove();
      for (const e of members) {
        let b = [...row.children].find(el => el.dataset.panel === e.key);
        if (!b) {
          b = doc.createElement('button'); b.type = 'button'; b.dataset.panel = e.key;
          b.addEventListener('click', () => { selected.set(side, e.key); sync(); });
          row.append(b);
        }
        const name = label(e);
        if (b.textContent !== name) b.textContent = name;
        b.setAttribute('aria-pressed', String(e.key === selected.get(side)));
        b.dataset.tip = t('Show this docked panel.');
      }
    }
    function sync() {
      if (drag?.moving) return;
      if (!visible(layout)) {
        for (const e of panels.values()) if (e.external) {
          delete e.panel.dataset.panelDock;
          e.panel.classList.remove('panel-dock-inactive');
          e.shown = false;
        }
        return;
      }
      const desk = layout.getBoundingClientRect();
      const visual = win.visualViewport;
      const left = Math.max(desk.left, visual?.offsetLeft || 0);
      const right = Math.min(desk.right, visual ? visual.offsetLeft + visual.width : win.innerWidth);
      const top = Math.max(desk.top, visual?.offsetTop || 0);
      const bottom = Math.min(desk.bottom, visual ? visual.offsetTop + visual.height : win.innerHeight);
      if (right <= left || bottom <= top) return;
      const groups = {left: [], right: [], bottom: [], floating: []};
      for (const e of panels.values()) {
        const shown = visible(e.panel) && !e.panel.classList.contains('is-panel-collapsed')
          && (e.panel.tagName !== 'DETAILS' || e.panel.open);
        const side = zone(e);
        if (shown && side !== 'home') {
          groups[side].push(e);
          if (!e.shown || e.side !== side) selected.set(side, e.key);
        } else {
          delete e.panel.dataset.panelDock;
          e.panel.classList.remove('panel-dock-inactive');
        }
        e.shown = shown; e.side = side;
      }
      const active = Object.values(groups).some(items => items.length);
      layout.classList.toggle('has-panel-docks', active);
      // The command bar spans the original desk even when the camera narrows.
      pixels(layout, '--dock-desk-left', desk.left); pixels(layout, '--dock-desk-right', win.innerWidth - desk.right);
      pixels(layout, '--dock-desk-bottom', win.innerHeight - desk.bottom);
      const rail = doc.getElementById('world-task-rail');
      const hud = doc.querySelector('#map-viewport > .map-dock-layout');
      const y = Math.max(top + GAP, visible(rail) ? rail.getBoundingClientRect().bottom + GAP : top);
      const end = Math.min(bottom - GAP, visible(hud) ? hud.getBoundingClientRect().top - GAP : bottom);
      area = rect(left + GAP, y, Math.max(1, right - left - 2 * GAP), Math.max(1, end - y));
      const both = groups.left.length && groups.right.length;
      function sideWidth(items) {
        if (!items.length) return 0;
        const sculpt = items.some(e => e.key === 'editor-toolbar');
        if (items.length === 1 && sculpt && items[0].panel.classList.contains('is-minimized')) return 64;
        return Math.round(Math.min(sculpt ? 480 : 400, area.width * (both ? .34 : .49)));
      }
      const lw = sideWidth(groups.left), rw = sideWidth(groups.right);
      const bottomItems = groups.bottom;
      function current(side) {
        const members = groups[side];
        const e = members.find(i => i.key === selected.get(side)) || members.at(-1);
        if (e) selected.set(side, e.key);
        return e;
      }
      const sheet = current('bottom');
      const tabHeight = 32;
      const sizes = sheetHeights(area.height, sheet ? sheet.head.offsetHeight + (bottomItems.length > 1 ? tabHeight : 0) : 0);
      const bh = !sheet ? 0 : phone() ? sizes[placeOf(sheet).sheet || 'half'] : Math.round(area.height * .55);
      const sideHeight = Math.max(1, area.height - (bh ? bh + GAP : 0));
      const boxes = {left: rect(area.left, y, lw, sideHeight), right: rect(area.right - rw, y, rw, sideHeight),
        bottom: rect(area.left, area.bottom - bh, area.width, bh)};
      for (const side of ['left','right','bottom']) {
        const members = groups[side], box = boxes[side], chosen = current(side);
        const strip = members.length > 1 ? tabHeight : 0;
        tabRow(side, members, rect(box.left, box.top, box.width, strip));
        for (const e of members) {
          e.panel.classList.toggle('panel-dock-inactive', e !== chosen);
          e.panel.dataset.panelDock = side;
          position(e.panel, rect(box.left, box.top + strip, box.width, Math.max(1, box.height - strip)));
        }
      }
      // Shrink the actual viewport, so picking, zoom, canvas rendering and
      // the keyboard camera all receive the same dimensions as the author.
      pixels(layout, '--dock-left', lw ? boxes.left.right - desk.left + GAP : 0);
      pixels(layout, '--dock-right', rw ? desk.right - boxes.right.left + GAP : 0);
      pixels(layout, '--dock-bottom', bh ? desk.bottom - boxes.bottom.top : 0);
      for (const e of groups.floating) {
        const p = placeOf(e);
        let w = Math.min(area.width, e.key === 'editor-toolbar' ? 480 : 380);
        let h = Math.min(area.height, e.ambient ? 180 : 450);
        if (p.folded) h = Math.min(h, Math.max(44, e.head.offsetHeight));
        const x = clamp(p.x || 0, 0, area.width - w), dy = clamp(p.y || 0, 0, area.height - h);
        e.panel.dataset.panelDock = 'floating'; e.panel.classList.remove('panel-dock-inactive');
        position(e.panel, rect(area.left + x, y + dy, w, h));
      }
    }

    function save(e, change) {
      places[e.key] = {...placeOf(e), ...change}; store(); sync(); e.onChange?.();
    }
    function home(e) {
      if (!e) return;
      const p = placeOf(e);
      places[e.key] = p.folded ? {folded: true} : {};
      store(); sync(); e.onChange?.();
    }
    function cycle(e, direction = 1) {
      const options = phone() ? HEIGHTS : ZONES;
      const current = phone() ? placeOf(e).sheet || 'half' : zone(e);
      const next = options[(options.indexOf(current) + direction + options.length) % options.length];
      save(e, phone() ? {sheet: next} : {dock: next});
    }
    function showTargets() {
      guides = doc.createElement('div'); guides.className = 'panel-dock-guides'; guides.setAttribute('aria-hidden','true');
      position(guides, area);
      for (const id of phone() ? HEIGHTS : ZONES) {
        const tag = doc.createElement('span'); tag.dataset.zone = id; tag.textContent = t(LABEL[id]); guides.append(tag);
      }
      layout.append(guides);
    }
    function dragTarget(ev) {
      const marked = [...guides.children].find(node => {
        const r = node.getBoundingClientRect();
        return ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom;
      });
      if (marked) return marked.dataset.zone;
      if (!phone()) return dropZone(ev.clientX, ev.clientY, area);
      const h = area.bottom - (drag.box.top + ev.clientY - drag.y);
      const sizes = sheetHeights(area.height, drag.entry.head.offsetHeight);
      return HEIGHTS.reduce((a,b) => Math.abs(sizes[a]-h) < Math.abs(sizes[b]-h) ? a : b);
    }
    function move(ev) {
      if (!drag || ev.pointerId !== drag.id) return;
      const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
      if (!drag.moving && Math.hypot(dx, dy) < 4) return;
      if (!drag.moving) { drag.moving = true; showTargets(); drag.entry.panel.classList.add('is-panel-dragging'); }
      const delta = clampOffset({x: dx, y: dy}, drag.box, area);
      drag.entry.panel.style.translate = delta.x + 'px ' + delta.y + 'px';
      drag.target = dragTarget(ev);
      for (const node of guides.children) node.classList.toggle('active', node.dataset.zone === drag.target);
    }
    function finish(ev, cancel = false) {
      if (!drag || drag.id !== ev.pointerId) return;
      const d = drag; drag = null;
      if (d.capture.hasPointerCapture?.(d.id)) d.capture.releasePointerCapture(d.id);
      if (!d.moving) return;
      d.entry.panel.style.translate = ''; d.entry.panel.classList.remove('is-panel-dragging');
      guides.remove(); guides = null;
      if (cancel) { sync(); return; }
      const swallow = event => { event.preventDefault(); event.stopImmediatePropagation(); };
      d.head.addEventListener('click', swallow, {capture:true, once:true});
      win.setTimeout(() => d.head.removeEventListener('click', swallow, true), 0);
      const change = phone() ? {sheet: d.target} : {dock: d.target};
      if (d.target === 'floating') {
        change.x = Math.round(d.box.left - area.left + ev.clientX - d.x);
        change.y = Math.round(d.box.top - area.top + ev.clientY - d.y);
      }
      save(d.entry, change);
    }
    function button(cls, name, tip) {
      const b = doc.createElement('button'); b.type = 'button'; b.className = 'icon-btn map-panel-control ' + cls;
      b.setAttribute('aria-label', name); b.dataset.tip = tip; b.dataset.i18nAttrs = 'aria-label data-tip';
      return b;
    }
    function attach(panel, options = {}) {
      const key = options.key || panel?.id, head = options.head;
      if (!key || !head) return null;
      const old = panels.get(key);
      if (old?.head === head && old.grip.isConnected) return old;
      if (old && old.panel !== panel) observer.unobserve(old.panel);
      const grip = button('map-panel-grip', 'Move this panel', HELP);
      grip.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown Enter Space Home');
      const before = options.before || head.querySelector('[data-panel-close]');
      if (before) before.before(grip); else head.append(grip);
      head.classList.add('map-panel-handle');
      const e = {key, panel, head, grip, home: options.home || 'left', external: !studio.contains(panel), ambient: options.ambient, onChange: options.onChange};
      panels.set(key, e);
      if (!options.nativeFold) {
        e.fold = button('map-panel-fold', 'Fold this panel', 'Switch between the panel heading and the full panel.');
        e.fold.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg>';
        grip.before(e.fold);
        e.fold.addEventListener('click', ev => {
          ev.preventDefault(); ev.stopPropagation();
          const folded = !placeOf(e).folded; save(e, {folded}); foldState(e); queue();
        });
        foldState(e);
      }
      const handle = ev => ev.target.closest('.map-panel-grip') === grip ||
        !ev.target.closest('button,a,input,select,textarea,label,[contenteditable="true"],[role="tab"]');
      head.addEventListener('pointerdown', ev => {
        if (ev.button !== 0 || drag || !handle(ev)) return;
        sync(); if (!area) return;
        const capture = ev.target.closest('.map-panel-grip') || head;
        drag = {entry:e, head, capture, id:ev.pointerId, box:panel.getBoundingClientRect(), x:ev.clientX, y:ev.clientY};
        capture.setPointerCapture(ev.pointerId);
      });
      head.addEventListener('pointermove', move);
      head.addEventListener('pointerup', ev => finish(ev));
      head.addEventListener('pointercancel', ev => finish(ev, true));
      head.addEventListener('lostpointercapture', ev => finish(ev, true));
      head.addEventListener('dblclick', ev => { if (handle(ev)) {ev.preventDefault(); home(e);} });
      grip.addEventListener('click', ev => {ev.preventDefault(); ev.stopPropagation(); cycle(e);});
      grip.addEventListener('keydown', ev => {
        if (ev.key === 'Home') {ev.preventDefault(); ev.stopPropagation(); home(e); return;}
        if (!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(ev.key)) return;
        ev.preventDefault(); ev.stopPropagation();
        const sign = ['ArrowLeft','ArrowUp'].includes(ev.key) ? -1 : 1;
        if (phone()) { cycle(e, ev.key === 'ArrowUp' ? 1 : ev.key === 'ArrowDown' ? -1 : sign); return; }
        sync(); const box = panel.getBoundingClientRect(), step = ev.shiftKey ? 64 : 16;
        save(e, {dock:'floating', x: Math.round(box.left - area.left + (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight' ? sign * step : 0)),
          y: Math.round(box.top - area.top + (ev.key === 'ArrowUp' || ev.key === 'ArrowDown' ? sign * step : 0))});
      });
      observer?.observe(panel); watch?.observe(panel, {attributes:true, attributeFilter:['hidden','class','open']});
      queue(); return e;
    }
    function foldState(e) {
      if (!e.fold) return;
      const folded = Boolean(placeOf(e).folded);
      e.panel.classList.toggle('is-panel-folded', folded);
      e.fold.setAttribute('aria-label', t(folded ? 'Unfold this panel' : 'Fold this panel'));
      e.fold.setAttribute('aria-expanded', String(!folded));
    }
    const observer = new win.ResizeObserver(queue);
    const watch = new win.MutationObserver(queue);
    if (layout) observer.observe(layout);
    if (studio) watch.observe(studio, {attributes:true, attributeFilter:['class','hidden']});
    win.addEventListener('resize', queue);
    win.visualViewport?.addEventListener('resize', queue);
    win.visualViewport?.addEventListener('scroll', queue);
    win.addEventListener('atlas:preferences-changed', () => {
      places = readPlaces(win.localStorage);
      for (const e of panels.values()) foldState(e);
      queue();
    });
    function watchChrome() {
      for (const n of [doc.getElementById('world-task-rail'), doc.querySelector('#map-viewport > .map-dock-layout')]) if (n) observer.observe(n);
    }
    return {attach, sync, panels, watchChrome, goHome: key => home(panels.get(key))};
  }

  let shared;
  function install(doc = globalThis.document, win = globalThis.window) {
    if (shared) return shared;
    shared = create(doc, win);
    const host = doc.getElementById('map-viewport');
    for (const panel of host.querySelectorAll(':scope > .world-tool-drawer')) {
      const head = panel.querySelector(':scope > .cell-inspector-head, :scope > .explorer-panel-head');
      if (head) shared.attach(panel, {head});
    }
    const extra = [
      ['editor-toolbar','summary','left',true], ['render-studio','summary','left'],
      ['world-context-panel','.world-overview-head','left'], ['generated-map-library','.map-browser-summary','left'],
      ['render-preview-stage','.render-preview-stage-head','right'], ['map-measure-panel','.map-measure-copy','bottom'],
      ['flat-world-card','.panel-head','right'], ['world-planet','.panel-head','right',true,true],
    ];
    for (const [id, selector, home, nativeFold, ambient] of extra) {
      const panel = doc.getElementById(id), head = panel?.querySelector(selector);
      if (head) shared.attach(panel, {head, home, nativeFold, ambient});
    }
    const canon = doc.getElementById('place-canon-drawer');
    if (canon) new win.MutationObserver(() => {
      const head = canon.querySelector('.explorer-panel-head');
      if (head) shared.attach(canon, {head,home:'right'});
    }).observe(canon,{childList:true});
    // The map controller builds these instruments and the modeless society
    // sheets on first use. Observe their immediate hosts, never the map tiles.
    const instruments = [
      ['.map-split-labels', '.map-split-label-left', 'Split view'],
      ['.map-grid-card', ':scope > strong', 'Map grid'],
      ['.map-timeline', '.map-timeline-head', 'Time strip'],
      ['.map-real-detail', '.map-real-detail-text', 'Real detail'],
      ['.map-minimap', null, 'Minimap'],
    ];
    const wireInstrument = node => {
      for (const [selector, heading, name] of instruments) {
        if (!node.matches?.(selector)) continue;
        let head = heading && node.querySelector(heading);
        if (!head || !head.classList.contains('map-timeline-head')) {
          // Keep mutable captions intact: renderers update their textContent.
          const bar = doc.createElement('div'); bar.className = 'map-instrument-heading';
          if (head) { head.before(bar); bar.append(head); }
          else { bar.textContent = t(name); node.prepend(bar); }
          head = bar;
        }
        shared.attach(node, {head, key:selector.slice(1), nativeFold:true, ambient:true});
        if (node.matches('.map-minimap')) head.addEventListener('pointerdown', ev => ev.stopPropagation());
      }
    };
    for (const node of host.children) wireInstrument(node);
    new win.MutationObserver(rows => {
      for (const row of rows) for (const node of row.addedNodes) wireInstrument(node);
      shared.watchChrome();
    }).observe(host,{childList:true});
    const app = doc.getElementById('app');
    const wireSheet = node => {
      if (node.matches?.('dialog:is(#trade-flows,#travel-contagion,#travel-sheet)')) {
        shared.attach(node, {head:node.querySelector('.modal-head'), home:'right'});
      }
    };
    for (const node of app.children) wireSheet(node);
    new win.MutationObserver(rows => {
      for (const row of rows) for (const node of row.addedNodes) wireSheet(node);
    }).observe(app,{childList:true});
    shared.watchChrome();
    shared.sync(); return shared;
  }
  if (typeof document !== 'undefined' && typeof window !== 'undefined' && typeof module === 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => install(), {once:true});
    else install();
  }
  return {STORE, clampAxis, clampOffset, readPlaces, writePlaces, dropZone, sheetHeights, create, install, controller: () => shared};
}));

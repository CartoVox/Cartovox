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
  const HELP = 'Drag to dock or float. Click or press Enter to cycle positions, use arrows to move, or press Home to reset.';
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
    if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return {};
    const places = {};
    for (const [key, value] of Object.entries(saved)) {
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
    const across = x >= box.left - edge && x <= box.right + edge;
    const beside = y >= box.top - edge && y <= box.bottom + edge;
    const distances = [[across ? Math.abs(box.bottom - y) : Infinity, 'bottom'],
      [beside ? Math.abs(x - box.left) : Infinity, 'left'],
      [beside ? Math.abs(box.right - x) : Infinity, 'right']].sort((a, b) => a[0] - b[0]);
    return distances[0][0] <= edge ? distances[0][1] : 'floating';
  }
  function sheetHeights(height, header = 60, workspaceHeight = height) {
    // Even a full sheet leaves a strip of the drawing: a half sheet occupies
    // half the visible workspace, including its fixed navigation.
    const full = height - Math.min(40, Math.floor(height * .12), Math.max(0, height - header));
    const peek = Math.min(full, Math.max(52, header));
    return {peek, half: clamp(Math.round(workspaceHeight / 2), peek, full), full};
  }
  const rect = (left, top, width, height) => ({left, top, width, height, right: left + width, bottom: top + height});
  function pixels(node, name, value) {
    const css = Math.round(value) + 'px';
    if (node.style.getPropertyValue(name) !== css) node.style.setProperty(name, css);
  }
  function position(node, box) {
    if (node.id === 'editor-toolbar') node.classList.toggle('sculpt-short-sheet', box.height < 250);
    pixels(node, '--panel-x', box.left); pixels(node, '--panel-y', box.top);
    pixels(node, '--panel-w', box.width); pixels(node, '--panel-h', box.height);
  }

  function create(doc = globalThis.document, win = globalThis.window) {
    const layout = doc.querySelector('#tab-studio .studio-layout');
    const studio = doc.getElementById('tab-studio');
    const panels = new Map(), tabs = new Map(), selected = new Map();
    let storage;
    try { storage = win.localStorage; } catch (_) { /* Movement also works without persistence. */ }
    let places = readPlaces(storage), frame = 0, drag = null, guides = null, area = null;
    const status = doc.createElement('span');
    status.className = 'sr-only';
    status.setAttribute('role', 'status');
    layout.append(status);
    let lastLayout = '';
    const phone = () => win.matchMedia('(max-width: 620px)').matches;
    const visible = node => node && node.getClientRects().length && !node.hidden;
    const store = () => writePlaces(storage, places);
    const placeOf = e => places[e.key] || {};
    const floatWidth = e => e.key === 'editor-toolbar' ? 480 : e.instrument ? 320 : 380;
    function zone(e) {
      const p = placeOf(e);
      if (e.panel.classList.contains('is-enlarged')) return 'bottom';
      if (phone() && (e.sheetOnPhone || !e.ambient || p.sheet || p.dock)) return 'bottom';
      if (p.dock) return p.dock;
      if (p.x || p.y) return 'floating';
      if (e.panel.classList.contains('preview-needs-dock')) return 'right';
      if (e.key === 'world-planet' && !e.panel.classList.contains('is-folded')) return phone() ? 'bottom' : 'right';
      if (e.ambient) return 'home';
      return win.innerHeight < 480 && win.innerWidth > win.innerHeight ? 'right' : e.home;
    }
    function queue() {
      if (!frame) frame = win.requestAnimationFrame(() => { frame = 0; sync(); });
    }
    function label(e) {
      const title = e.head.querySelector('h2,h3,strong') || e.head.querySelector('[data-i18n]');
      const named = doc.getElementById(e.panel.getAttribute('aria-labelledby'));
      return e.panel.getAttribute('aria-label') || named?.textContent.trim() || title?.textContent.trim() || e.head.getAttribute('aria-label') || t('Move this panel');
    }
    function tabRow(side, members, box) {
      let row = tabs.get(side);
      if (!row && members.length < 2) return;
      if (!row) {
        row = doc.createElement('div'); row.className = 'panel-dock-tabs';
        row.setAttribute('role', 'group'); row.setAttribute('aria-label', t(LABEL[side]));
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
          if (e.panel.id) b.setAttribute('aria-controls', e.panel.id);
          b.addEventListener('click', event => {
            selected.set(side, e.key);
            sync();
            if (!event.detail) e.grip.focus({preventScroll:true});
          });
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
          e.panel.classList.toggle('panel-dock-inactive', false);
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
      // Keep a pinned tool in its dock. Give the comparison tool the
      // opposite edge for this pairing only, preserving saved positions.
      const pinned = panels.get(layout.dataset?.worldPinned);
      const pinnedSide = pinned && visible(pinned.panel) ? zone(pinned) : null;
      for (const e of panels.values()) {
        const shown = (!e.enabled || e.enabled()) && visible(e.panel) && !e.panel.classList.contains('is-panel-collapsed')
          && (e.panel.tagName !== 'DETAILS' || e.panel.open);
        let side = zone(e);
        if (shown && pinnedSide === side && e !== pinned && !e.instrument && !e.ambient) {
          if (side === 'left') side = 'right';
          else if (side === 'right') side = 'left';
        }
        if (shown && side !== 'home') {
          // Old versions stored displacement from the panel's original CSS
          // position. Capture that origin before applying the new fixed box.
          const p = placeOf(e);
          if (side === 'floating' && !p.dock && !e.legacyHome) e.legacyHome = e.panel.getBoundingClientRect();
          groups[side].push(e);
          if (!e.shown || e.side !== side) selected.set(side, e.key);
        } else {
          delete e.panel.dataset.panelDock;
          e.panel.classList.toggle('panel-dock-inactive', false);
        }
        e.panel.classList.toggle('is-panel-moved', shown && Boolean(placeOf(e).dock || placeOf(e).x || placeOf(e).y));
        e.shown = shown;
        e.side = side;
      }
      const active = Object.values(groups).some(items => items.length);
      layout.classList.toggle('has-panel-docks', active);
      // The command bar spans the original desk even when the camera narrows.
      pixels(layout, '--dock-desk-left', desk.left); pixels(layout, '--dock-desk-right', win.innerWidth - desk.right);
      pixels(layout, '--dock-desk-bottom', win.innerHeight - desk.bottom);
      const rail = doc.getElementById('world-task-rail');
      const hud = doc.querySelector('#map-viewport > .map-dock-layout');
      let y = Math.max(top + GAP, visible(rail) ? rail.getBoundingClientRect().bottom + GAP : top);
      let end = Math.min(bottom - GAP, visible(hud) ? hud.getBoundingClientRect().top - GAP : bottom);
      const bar = doc.getElementById('map-dock');
      if (active && visible(bar)) {
        const box = bar.getBoundingClientRect();
        const grip = bar.querySelector('.map-dock-grip')?.getBoundingClientRect();
        const barTop = grip?.height ? Math.min(box.top, grip.top) : box.top;
        if (barTop < end && box.bottom > y) {
          if (end - box.bottom > barTop - y) y = box.bottom + GAP;
          else end = barTop - GAP;
        }
      }
      area = rect(left + GAP, y, Math.max(1, right - left - 2 * GAP), Math.max(1, end - y));
      area.workspaceHeight = bottom - top;
      const both = groups.left.length && groups.right.length;
      function sideWidth(items) {
        if (!items.length) return 0;
        const sculpt = items.some(e => e.key === 'editor-toolbar');
        if (items.length === 1 && sculpt && items[0].panel.classList.contains('is-minimized')) return 64;
        const preferred = sculpt ? 480 : items.every(e => e.instrument) ? 300 : 400;
        return Math.round(Math.min(preferred, area.width * (both ? .34 : .49)));
      }
      const lw = sideWidth(groups.left), rw = sideWidth(groups.right);
      // A lone panel folded to a strip over the map (is-dock-overlay, as
      // the Cataclysm Lab's scrubber while it plays) keeps its place in
      // the dock but leaves the map its room.
      const overlay = side => groups[side].length === 1 && groups[side][0].panel.classList.contains('is-dock-overlay');
      const keepLeft = overlay('left') ? 0 : lw, keepRight = overlay('right') ? 0 : rw;
      const bottomItems = groups.bottom;
      function current(side) {
        const members = groups[side];
        const e = members.find(i => i.key === selected.get(side)) || members.at(-1);
        if (e) selected.set(side, e.key);
        return e;
      }
      const sheet = current('bottom');
      const tabHeight = 32;
      const sizes = sheetHeights(area.height, sheet ? sheet.head.offsetHeight + (bottomItems.length > 1 ? tabHeight : 0) : 0, area.workspaceHeight);
      let bh = sheet ? Math.round(area.height * .55) : 0;
      if (sheet?.panel.classList.contains('is-enlarged')) bh = sizes.full;
      else if (sheet && (phone() || placeOf(sheet).folded)) bh = sizes[placeOf(sheet).folded ? 'peek' : placeOf(sheet).sheet || 'half'];
      else if (sheet) {
        if (sheet.instrument) bh = Math.min(bh, 180);
        bh = Math.min(sizes.full, Math.max(bh, sizes.peek + 28));
      }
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
      pixels(layout, '--dock-left', keepLeft ? boxes.left.right - desk.left + GAP : 0);
      pixels(layout, '--dock-right', keepRight ? desk.right - boxes.right.left + GAP : 0);
      pixels(layout, '--dock-top', active ? y - desk.top : 0);
      pixels(layout, '--dock-bottom', active ? desk.bottom - (bh ? boxes.bottom.top : area.bottom) : 0);
      const freeLeft = keepLeft ? boxes.left.right + GAP : area.left;
      const freeRight = keepRight ? boxes.right.left - GAP : area.right;
      const free = rect(freeLeft, y, Math.max(1, freeRight - freeLeft), sideHeight);
      const floats = groups.floating;
      // Multiple floating panels share lanes along the longer axis so each
      // header and scroll area remains reachable beside the occupied docks.
      for (const [index, e] of floats.entries()) {
        const across = free.width >= free.height;
        const count = floats.length;
        const width = across ? Math.max(1, (free.width + GAP) / count - GAP) : free.width;
        const height = across ? free.height : Math.max(1, (free.height + GAP) / count - GAP);
        const lane = rect(free.left + (across ? index * (width + GAP) : 0),
          free.top + (across ? 0 : index * (height + GAP)), width, height);
        const p = placeOf(e);
        const w = Math.min(lane.width, floatWidth(e));
        let h = Math.min(lane.height, e.instrument || e.ambient ? 180 : 450);
        if (p.folded) h = Math.min(h, Math.max(44, e.head.offsetHeight));
        const legacy = !p.dock && e.legacyHome;
        const wantedX = Number.isFinite(p.x) ? p.x + (legacy ? legacy.left : area.left) : lane.left + (lane.width - w) / 2;
        const wantedY = Number.isFinite(p.y) ? p.y + (legacy ? legacy.top : area.top) : lane.top + (lane.height - h) / 2;
        const x = clamp(wantedX, lane.left, lane.right - w);
        const dy = clamp(wantedY, lane.top, lane.bottom - h);
        e.panel.dataset.panelDock = 'floating'; e.panel.classList.toggle('panel-dock-inactive', false);
        position(e.panel, rect(x, dy, w, h));
      }
      // A dock may switch edges without changing either element's width.
      // Composers positioning a sheet on the real stage also need that move.
      const signature = [keepLeft, keepRight, lw, rw, bh, area.top, area.bottom, area.width,
        ...[...panels.values()].filter(e => e.shown).map(e => e.key + ':' + e.side + ':' + (placeOf(e).x || 0) + ':' + (placeOf(e).y || 0))].join('|');
      if (signature !== lastLayout) {
        lastLayout = signature;
        layout.dispatchEvent(new win.CustomEvent('atlas:map-panels-placed', {bubbles:true}));
      }
    }

    function leaveEnlargedWeather(e) {
      if (e.key === 'weather-year-panel' && e.panel.classList.contains('is-enlarged')) {
        // Use the weather renderer's own switch to restore its canvas scale.
        e.panel.querySelector('#btn-weather-year-enlarge')?.click();
      }
    }
    function save(e, change) {
      if (change.dock || change.sheet) leaveEnlargedWeather(e);
      places[e.key] = {...placeOf(e), ...change};
      store();
      sync();
      e.onChange?.();
      announcePosition(e);
    }
    function announcePosition(e) {
      const position = phone() ? placeOf(e).sheet || 'half' : zone(e);
      status.textContent = label(e) + ' · ' + t(LABEL[position] || 'Default');
    }
    function home(e) {
      if (!e) return;
      leaveEnlargedWeather(e);
      const p = placeOf(e);
      places[e.key] = p.folded ? {folded: true} : {};
      store(); sync(); e.onChange?.(); announcePosition(e);
    }
    function cycle(e) {
      const options = phone() ? HEIGHTS : ZONES;
      const current = phone() ? placeOf(e).sheet || 'half' : zone(e);
      const next = options[(options.indexOf(current) + 1) % options.length];
      save(e, phone() ? {sheet: next} : {dock: next});
    }
    function showTargets() {
      guides = doc.createElement('div'); guides.className = 'panel-dock-guides'; guides.setAttribute('aria-hidden','true');
      position(guides, area);
      for (const id of phone() ? HEIGHTS : ZONES) {
        const tag = doc.createElement('span'); tag.dataset.zone = id; tag.textContent = t(LABEL[id]); guides.append(tag);
      }
      // Modal editors live in the browser's top layer. Their guides belong
      // inside the same dialog, while its normal focus trap remains active.
      (drag.entry.panel.closest('dialog:modal,[aria-modal="true"]') || layout).append(guides);
    }
    function dragTarget(ev) {
      const marked = [...guides.children].find(node => {
        const r = node.getBoundingClientRect();
        return ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom;
      });
      if (marked) return marked.dataset.zone;
      if (!phone()) return dropZone(ev.clientX, ev.clientY, area);
      const h = area.bottom - (drag.box.top + ev.clientY - drag.y);
      const sizes = sheetHeights(area.height, drag.entry.head.offsetHeight, area.workspaceHeight);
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
        const grab = clamp((d.x - d.box.left) / d.box.width, 0, 1);
        change.x = Math.round(ev.clientX - area.left - grab * Math.min(area.width, floatWidth(d.entry)));
        change.y = Math.round(ev.clientY - area.top - (d.y - d.box.top));
      }
      save(d.entry, change);
    }
    function button(cls, name, tip) {
      const b = doc.createElement('button'); b.type = 'button'; b.className = 'icon-btn map-panel-control ' + cls;
      b.setAttribute('aria-label', name);
      b.dataset.tip = tip;
      b.dataset.i18nAttrs = 'aria-label data-tip';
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
      if (before) before.before(grip);
      else head.append(grip);
      head.classList.add('map-panel-handle');
      const e = {key, panel, head, grip, home: options.home || 'left', external: !studio.contains(panel), ambient: options.ambient, instrument: options.instrument, sheetOnPhone: options.sheetOnPhone, onChange: options.onChange, enabled: options.enabled};
      if (e.external) panel.classList.add('world-panel-external');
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
      // A control in the heading keeps its own press. A menu's <summary>
      // there (Map layers' Download) is one; a heading that is itself a
      // summary (a workbench) is still the handle.
      const handle = ev => {
        if (e.enabled && !e.enabled()) return false;
        if (ev.target.closest('.map-panel-grip') === grip) return true;
        const control = ev.target.closest('button,a,input,select,textarea,label,summary,[contenteditable="true"],[role="tab"]');
        return !control || control === head;
      };
      // Render Studio's close, fold and move buttons are siblings of its
      // interactive summary. Its grip still owns a complete drag gesture.
      const handles = head.contains(grip) ? [head] : [head, grip];
      for (const target of handles) target.addEventListener('pointerdown', ev => {
        if (ev.button !== 0 || drag || !visible(layout) || !handle(ev)) return;
        sync(); if (!area) return;
        const capture = ev.target.closest('.map-panel-grip') || head;
        drag = {entry:e, head, capture, id:ev.pointerId, box:panel.getBoundingClientRect(), x:ev.clientX, y:ev.clientY};
        capture.setPointerCapture(ev.pointerId);
      });
      for (const target of handles) {
        target.addEventListener('pointermove', move);
        target.addEventListener('pointerup', ev => finish(ev));
        target.addEventListener('pointercancel', ev => finish(ev, true));
        target.addEventListener('lostpointercapture', ev => finish(ev, true));
      }
      // A pointer double-click needs its original heading under both clicks.
      // Keyboard activation is immediate. Let existing workbench summary
      // handlers keep their own close/minimise semantics.
      let clickTimer = 0;
      function onSingleClick(ev, action) {
        win.clearTimeout(clickTimer);
        if (!ev.detail) action();
        else if (ev.detail === 1) clickTimer = win.setTimeout(action, 320);
      }
      for (const target of handles) target.addEventListener('dblclick', ev => {
        if (!handle(ev)) return;
        ev.preventDefault();
        win.clearTimeout(clickTimer);
        home(e);
      });
      grip.addEventListener('click', ev => {
        ev.preventDefault(); ev.stopPropagation();
        onSingleClick(ev, () => cycle(e));
      });
      if (head.tagName === 'SUMMARY') head.addEventListener('click', ev => {
        if (!panel.open || !ev.detail || ev.defaultPrevented || !handle(ev)) return;
        ev.preventDefault();
        onSingleClick(ev, () => { panel.open = false; });
      });
      grip.addEventListener('keydown', ev => {
        if (ev.key === 'Home') {ev.preventDefault(); ev.stopPropagation(); home(e); return;}
        if (!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(ev.key)) return;
        ev.preventDefault(); ev.stopPropagation();
        const sign = ['ArrowLeft','ArrowUp'].includes(ev.key) ? -1 : 1;
        if (phone()) {
          const step = ev.key === 'ArrowUp' ? 1 : ev.key === 'ArrowDown' ? -1 : sign;
          const index = HEIGHTS.indexOf(placeOf(e).sheet || 'half');
          save(e, {sheet:HEIGHTS[clamp(index + step, 0, HEIGHTS.length - 1)]});
          return;
        }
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
    win.addEventListener('atlas:map-chrome-moved', queue);
    win.visualViewport?.addEventListener('resize', queue);
    win.visualViewport?.addEventListener('scroll', queue);
    win.addEventListener('atlas:preferences-changed', () => {
      places = readPlaces(storage);
      for (const e of panels.values()) foldState(e);
      queue();
    });
    function watchChrome() {
      const bar = doc.getElementById('map-dock');
      if (bar) watch.observe(bar, {attributes:true, attributeFilter:['style']});
      for (const n of [bar, doc.getElementById('world-task-rail'), doc.querySelector('#map-viewport > .map-dock-layout')]) {
        if (n) observer.observe(n);
      }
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
      ['render-preview-stage','.render-preview-stage-head','right',false,true], ['map-measure-panel','.map-measure-copy','bottom'],
      ['keyboard-map-control','summary','right',true], ['flat-world-card','.panel-head','right'], ['world-planet','.panel-head','right',true,true],
      ['map-build-preview','figcaption','right',true,true],
    ];
    for (const [id, selector, home, nativeFold, ambient] of extra) {
      const panel = doc.getElementById(id), head = panel?.querySelector(selector);
      if (head) shared.attach(panel, {head, home, nativeFold, ambient,
        before: id === 'render-studio' ? panel.querySelector('#btn-close-render-studio') : null,
        sheetOnPhone:id === 'render-preview-stage' || id === 'map-build-preview'});
    }
    function watchHeading(panel, selector, home) {
      if (!panel) return;
      const mount = () => {
        const head = panel.querySelector(selector);
        if (head) shared.attach(panel, {head, home});
      };
      mount();
      new win.MutationObserver(mount).observe(panel, {childList:true});
    }
    watchHeading(doc.getElementById('place-canon-drawer'), '.explorer-panel-head', 'right');
    // A local Sculpt rebuild shares its progress component with the global
    // build screen. Only its beside-map presentation is a map panel.
    const progress = doc.getElementById('generation-modal');
    if (progress) {
      const beside = () => progress.classList.contains('is-beside-map');
      const update = () => {
        const panel = progress.querySelector('.modal-content'), head = panel?.querySelector('.modal-head');
        if (head && beside()) shared.attach(panel, {head, key:'map-build-progress', home:'right', nativeFold:true, enabled:beside});
        if (head) head.classList.toggle('map-panel-handle', beside());
        shared.sync();
      };
      new win.MutationObserver(update).observe(progress, {attributes:true, attributeFilter:['class']});
      update();
    }
    // The map controller builds these instruments and the modeless society
    // sheets on first use. Observe their immediate hosts, never the map tiles.
    const instruments = [
      ['.map-split-labels', '.map-split-label-left', 'Split view'],
      ['.map-grid-card', ':scope > strong', 'Map grid'],
      ['.map-timeline', '.map-timeline-head', 'Time strip'],
      ['.map-real-detail', '.map-real-detail-text', 'Real detail'],
      ['.map-minimap', '.map-minimap-head', 'Minimap'],
      ['#sculpt-change-bar', '.sculpt-change-count', 'Pending edits on the map'],
    ];
    function wireChildMapPanel(node) {
      if (node.matches?.('.continent-panel')) watchHeading(node, '.continent-panel-head, .continent-sculpt-head', 'left');
      if (node.id === 'continent-find') watchHeading(node, '.continent-find-row', 'right');
      if (node.id === 'continent-swipe' || node.id === 'disc-faces') {
        const swipe = node.id === 'continent-swipe';
        const panel = swipe ? node.querySelector('.continent-swipe-chip') : node;
        const title = swipe ? node.querySelector('.continent-swipe-left') : null;
        const head = doc.createElement('div');
        head.className = 'map-instrument-heading';
        if (title) head.append(title);
        else {
          const name = doc.createElement('span');
          name.dataset.i18n = 'Faces of the disc'; name.textContent = t(name.dataset.i18n); head.append(name);
        }
        panel.prepend(head);
        shared.attach(panel, {key:node.id, head, home:'bottom', instrument:true, ambient:!swipe, nativeFold:true});
      }
    }
    const wireInstrument = node => {
      wireChildMapPanel(node);
      if (node.id === 'continent-stage') {
        for (const child of node.children) wireChildMapPanel(child);
        new win.MutationObserver(rows => {
          for (const row of rows) for (const child of row.addedNodes) wireChildMapPanel(child);
        }).observe(node, {childList:true});
      }
      for (const [selector, heading, name] of instruments) {
        if (!node.matches?.(selector)) continue;
        let head = heading && node.querySelector(heading);
        if (!head?.matches('.map-timeline-head,.map-minimap-head')) {
          // Keep mutable captions intact: renderers update their textContent.
          const bar = doc.createElement('div'); bar.className = 'map-instrument-heading';
          if (head) { head.before(bar); bar.append(head); }
          else { bar.textContent = t(name); node.prepend(bar); }
          head = bar;
        }
        const home = ['.map-timeline', '.map-split-labels'].includes(selector) ? 'bottom' : 'right';
        // A stroke posts its feedback automatically. Keep the author's tools
        // selected until they explicitly move that feedback to an edge.
        shared.attach(node, {head, key:selector.slice(1), nativeFold:true, instrument:true, home,
          ambient:selector === '#sculpt-change-bar'});
      }
    };
    for (const node of host.children) wireInstrument(node);
    new win.MutationObserver(rows => {
      for (const row of rows) for (const node of row.addedNodes) wireInstrument(node);
      shared.watchChrome();
    }).observe(host,{childList:true});
    const app = doc.getElementById('app');
    const modeless = ['trade-flows', 'travel-contagion', 'travel-sheet'];
    const editors = ['saved-map-views', 'vector-editor-dialog', 'name-forge', 'stamp-sketcher',
      'sky-observatory', 'sky-dates', 'terrain-foundation-dialog', 'seasonal-plates-dialog',
      'voxel-dialog', 'oblique-dialog', 'mountain-sketch-modal', 'place-finder',
      'world-bible-dialog', 'atlas-pdf-modal', 'vector-map-modal', 'polyhedral-map-modal',
      'schematic-map-modal', 'treasure-map-dialog', 'flat-world-edit-dialog', 'flat-world-variant-dialog',
      'ringworld-edit-dialog', 'ringworld-variant-dialog', 'folded-belt'];
    const watchedSheets = new WeakSet();
    function wireSheet(host) {
      const modal = editors.includes(host.id);
      if ((!modal && !modeless.includes(host.id)) || watchedSheets.has(host)) return;
      watchedSheets.add(host);
      const mount = () => {
        const panel = host.querySelector(':scope > .modal-content') || host;
        let head = panel.querySelector(':scope > :is(.modal-head,header,.terrain-foundation-head)');
        const title = panel.querySelector(':scope > h2');
        if (!head && title) {
          head = doc.createElement('header');
          head.className = 'map-instrument-heading';
          title.before(head);
          head.append(title);
        }
        if (head) shared.attach(panel, {key:host.id, head, home:'right', ambient:modal, sheetOnPhone:true, nativeFold:modal});
      };
      mount();
      // Some editors build their controls only when opened.
      new win.MutationObserver(mount).observe(host, {childList:true});
      if (host.tagName !== 'DIALOG') {
        new win.MutationObserver(shared.sync).observe(host, {attributes:true, attributeFilter:['class','hidden','aria-hidden']});
      }
    }
    for (const id of [...modeless, ...editors]) {
      const host = doc.getElementById(id);
      if (host) wireSheet(host);
    }
    for (const parent of [app, doc.body]) {
      new win.MutationObserver(rows => {
        for (const row of rows) for (const node of row.addedNodes) wireSheet(node);
      }).observe(parent, {childList:true});
    }
    shared.watchChrome();
    shared.sync(); return shared;
  }
  if (typeof document !== 'undefined' && typeof window !== 'undefined' && typeof module === 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => install(), {once:true});
    else install();
  }
  return {STORE, clampAxis, clampOffset, readPlaces, writePlaces, dropZone, sheetHeights, create, install, controller: () => shared};
}));

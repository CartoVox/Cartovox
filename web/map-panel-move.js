/* One placement model for World workbenches, inspectors and detail cards.
   Keep panels in their original DOM: map and editor controllers still own their
   events, close buttons, pending work and focus. Panels lie over the map: a
   docked one sits at its edge, a floating one wherever the author drags it, and
   the map itself never moves or resizes as they open, close or dock. Shrinking
   the map to make room re-fitted the view and re-drew every visible tile on
   each open and close (owner, 17 Dec). */
(function attachMapPanelMove(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapPanelMove = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapPanelMoveModule() {
  'use strict';
  const STORE = 'cartovox.mapPanels';
  const STORE_VERSION = 2;
  const ZONES = ['left', 'right', 'top', 'bottom', 'floating'];
  const SLOTS = ['left', 'center', 'right'];
  // Inline properties a placed panel's fixed box replaces (position()).
  const OWN_OFFSETS = ['top', 'right', 'bottom', 'left', 'inset', 'max-height'];
  const HEIGHTS = ['peek', 'half', 'full'];
  const PADDINGS = ['compact', 'comfortable'];
  const TEXT_MODES = ['wrap', 'scroll'];
  const SIZE_PRESETS = Object.freeze({
    small: {w: 320, h: 280},
    medium: {w: 420, h: 440},
    large: {w: 560, h: 640},
  });
  const LABEL = {left: 'Left', right: 'Right', top: 'Top', bottom: 'Bottom', floating: 'Floating panel',
    peek: 'Peek', half: 'Half height', full: 'Full height',
    'top-left': 'Top left', 'top-center': 'Top center', 'top-right': 'Top right',
    'bottom-left': 'Bottom left', 'bottom-center': 'Bottom center', 'bottom-right': 'Bottom right'};
  const HELP = 'Drag to dock or float. Click or press Enter to open panel options, use arrows to move, or press Home to reset.';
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

  function parsePlace(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
    const place = {};
    if (ZONES.includes(value.dock)) place.dock = value.dock;
    if (SLOTS.includes(value.slot) && ['top', 'bottom'].includes(place.dock)) place.slot = value.slot;
    if (HEIGHTS.includes(value.sheet)) place.sheet = value.sheet;
    if (Number.isFinite(value.x) && Number.isFinite(value.y)
        && (value.x || value.y || place.dock === 'floating' || value.dock === 'floating')) {
      place.x = Math.round(value.x); place.y = Math.round(value.y);
    }
    if (value.folded === true) place.folded = true;
    if (value.size && typeof value.size === 'object' && !Array.isArray(value.size)
        && Number.isFinite(value.size.w) && Number.isFinite(value.size.h)) {
      place.size = {
        w: Math.round(Math.max(180, Math.min(1600, value.size.w))),
        h: Math.round(Math.max(120, Math.min(1200, value.size.h))),
      };
    }
    if (PADDINGS.includes(value.padding)) place.padding = value.padding;
    if (TEXT_MODES.includes(value.text)) place.text = value.text;
    if (value.locked === true) place.locked = true;
    if (Number.isFinite(value.opacity)) {
      place.opacity = Math.round(Math.max(0.2, Math.min(1, value.opacity)) * 100) / 100;
    }
    if (value.keepOpen === true) place.keepOpen = true;
    return place;
  }
  function readPlaces(storage, workspace) {
    let saved;
    try { saved = JSON.parse(storage?.getItem(STORE)); } catch (_) { return {}; }
    if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return {};
    let source = saved;
    if (saved.version === STORE_VERSION && saved.workspaces && typeof saved.workspaces === 'object') {
      if (workspace === undefined) return {};
      source = saved.workspaces[workspace];
      if (!source || typeof source !== 'object' || Array.isArray(source)) return {};
    } else if (workspace !== undefined && workspace !== 'world') {
      return {};
    }
    const places = {};
    for (const [key, value] of Object.entries(source)) {
      if (key === '__proto__') continue;
      const place = parsePlace(value);
      if (place && Object.keys(place).length) places[key] = place;
    }
    return places;
  }
  function writePlaces(storage, places, workspace) {
    try {
      const kept = Object.fromEntries(Object.entries(places).filter(([, p]) => {
        if (!p) return false;
        return p.dock || p.sheet || p.folded || p.size || p.padding || p.text
          || p.locked || Number.isFinite(p.opacity) || p.keepOpen || p.x || p.y;
      }));
      if (workspace === undefined) {
        if (Object.keys(kept).length) storage.setItem(STORE, JSON.stringify(kept));
        else storage.removeItem(STORE);
        return;
      }
      let root = {version: STORE_VERSION, workspaces: {}};
      try {
        const old = JSON.parse(storage.getItem(STORE) || 'null');
        if (old && typeof old === 'object' && !Array.isArray(old)) {
          if (old.version === STORE_VERSION && old.workspaces && typeof old.workspaces === 'object') {
            root = {version: STORE_VERSION, workspaces: {...old.workspaces}};
          } else if (Object.keys(old).filter(key => key !== 'version' && key !== 'workspaces').length) {
            root.workspaces.world = old;
          }
        }
      } catch (_) { /* start clean */ }
      if (Object.keys(kept).length) root.workspaces[workspace] = kept;
      else delete root.workspaces[workspace];
      if (Object.keys(root.workspaces).length) storage.setItem(STORE, JSON.stringify(root));
      else storage.removeItem(STORE);
    } catch (_) { /* Placement remains available with storage disabled. */ }
  }
  function dropZone(x, y, box) {
    const edge = Math.min(64, box.width / 5, box.height / 4);
    const across = x >= box.left - edge && x <= box.right + edge;
    const beside = y >= box.top - edge && y <= box.bottom + edge;
    const distances = [[across ? Math.abs(box.bottom - y) : Infinity, 'bottom'],
      [across ? Math.abs(y - box.top) : Infinity, 'top'],
      [beside ? Math.abs(x - box.left) : Infinity, 'left'],
      [beside ? Math.abs(box.right - x) : Infinity, 'right']].sort((a, b) => a[0] - b[0]);
    return distances[0][0] <= edge ? distances[0][1] : 'floating';
  }
  function dropTarget(x, y, box, count = 3) {
    const dock = dropZone(x, y, box);
    if (!['top', 'bottom'].includes(dock)) return {dock, slot: null};
    const slots = Math.max(1, Math.min(3, Math.round(count)));
    const index = Math.max(0, Math.min(slots - 1, Math.floor((x - box.left) / Math.max(1, box.width) * slots)));
    const names = slots === 3 ? SLOTS : ['left', 'right'];
    return {dock, slot: names[index] || 'left'};
  }
  /* The least width a floating tool panel opens at. */
  const FLOAT_START_LEAST = 340;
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
    // Larger text makes the heading and footer taller, so the height below
    // which the whole sheet scrolls grows with it: at 125% in a 960 x 640
    // window the tools were squeezed to nothing between the two.
    if (node.id === 'editor-toolbar') {
      const scale = Number(node.ownerDocument?.documentElement?.dataset?.textScale) || 1;
      node.classList.toggle('sculpt-short-sheet', box.height < 250 * Math.max(1, scale));
    }
    // The fixed box is the whole placement. An offset a controller wrote
    // while the panel stood at home (the continent map's cards take a top
    // under the task rail) would beat the box's inset and lift a docked
    // panel's head, close button included, under the rail. Nothing re-ran
    // those controllers once the map stopped resizing (17 Dec).
    for (const name of OWN_OFFSETS) if (node.style?.getPropertyValue?.(name)) node.style.removeProperty(name);
    pixels(node, '--panel-x', box.left); pixels(node, '--panel-y', box.top);
    pixels(node, '--panel-x', box.left); pixels(node, '--panel-y', box.top);
    pixels(node, '--panel-w', box.width); pixels(node, '--panel-h', box.height);
  }

  function create(doc = globalThis.document, win = globalThis.window) {
    const layout = doc.querySelector('#tab-studio .studio-layout');
    const studio = doc.getElementById('tab-studio');
    const panels = new Map(), tabs = new Map(), selected = new Map();
    let storage;
    try { storage = win.localStorage; } catch (_) { /* Movement also works without persistence. */ }
    const currentWorkspace = () => doc.body?.dataset?.activeWorkspace || 'world';
    let workspaceId = currentWorkspace();
    let places = readPlaces(storage, workspaceId), frame = 0, drag = null, guides = null, area = null;
    let openMenu = null, openMenuEntry = null, resizeDrag = null;
    const status = doc.createElement('span');
    status.className = 'sr-only';
    status.setAttribute('role', 'status');
    layout.append(status);
    let lastLayout = '';
    const phone = () => win.matchMedia('(max-width: 620px)').matches;
    const visible = node => node && !node.hidden && node.getClientRects().length > 0;
    const store = () => writePlaces(storage, places, workspaceId);
    const placeOf = e => places[e.key] || {};
    const sculptRail = () => win.matchMedia('(min-width: 900px)').matches;
    const floatWidth = e => {
      // Hide controls folds Sculpt to its icon rail. The floating box
      // shrinks with it, or the folded sheet still covers the map.
      if (e.key === 'editor-toolbar' && e.panel.classList.contains('is-minimized') && sculptRail()) return 64;
      return Number.isFinite(placeOf(e).size?.w)
        ? placeOf(e).size.w : e.key === 'editor-toolbar' ? 480 : e.instrument ? 320 : 380;
    };
    const slotsCount = () => phone() ? 1 : (win.innerWidth >= 1100 ? 3 : 2);
    const normalizeSlot = slot => {
      const count = slotsCount();
      if (count === 1) return 'left';
      if (count === 2) return slot === 'right' ? 'right' : 'left';
      return SLOTS.includes(slot) ? slot : 'center';
    };
    const defaultSlot = () => slotsCount() >= 3 ? 'center' : 'left';
    const placementKey = (side, slot) => ['top', 'bottom'].includes(side) ? `${side}:${slot}` : side;
    const slotOf = e => ['top', 'bottom'].includes(zone(e))
      ? normalizeSlot(placeOf(e).slot || defaultSlot()) : null;
    const zoneLabel = (side, slot) => t(side + '-' + slot);
    function zone(e) {
      const p = placeOf(e);
      if (e.panel.classList.contains('is-enlarged')) return 'bottom';
      if (phone() && (e.sheetOnPhone || !e.ambient || p.sheet || p.dock)) return 'bottom';
      if (p.dock) return p.dock;
      if (p.dock === 'top' || p.dock === 'bottom') return p.dock;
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
    function tabRow(sideKey, members, box) {
      let row = tabs.get(sideKey);
      if (!row && members.length < 2) return;
      if (!row) {
        row = doc.createElement('div'); row.className = 'panel-dock-tabs';
        row.dataset.dockKey = sideKey;
        row.setAttribute('role', 'group');
        const [side, slot] = sideKey.split(':');
        row.setAttribute('aria-label', slot ? zoneLabel(side, slot) : t(LABEL[side]));
        tabs.set(sideKey, row); layout.append(row);
      }
      row.hidden = members.length < 2;
      if (row.hidden) return;
      position(row, box);
      for (const ch of [...row.children]) if (!members.some(e => e.key === ch.dataset.panel)) ch.remove();
      for (const e of members) {
        let b = [...row.children].find(el => el.dataset.panel === e.key);
        if (!b) {
          b = doc.createElement('button'); b.type = 'button'; b.dataset.panel = e.key;
          b.dataset.panelKey = e.key;
          if (e.panel.id) b.setAttribute('aria-controls', e.panel.id);
          b.addEventListener('click', event => {
            selected.set(sideKey, e.key);
            sync();
            if (!event.detail) e.grip.focus({preventScroll:true});
          });
          row.append(b);
        }
        const name = label(e);
        if (b.textContent !== name) b.textContent = name;
        b.setAttribute('aria-pressed', String(e.key === selected.get(sideKey)));
        b.dataset.tip = t('Show this docked panel.');
      }
    }
    function naturalHeight(e, width) {
      const p = placeOf(e);
      if (p.folded) return Math.max(44, e.head.offsetHeight + 2);
      if (p.size && Number.isFinite(p.size.h)) return Math.max(120, p.size.h);
      const panel = e.panel;
      let minTop = Infinity, maxBottom = -Infinity;
      for (const child of panel.children) {
        if (child.classList.contains('map-panel-resize') || child.classList.contains('map-panel-control')
            || child.classList.contains('panel-dock-tabs')) continue;
        if (!visible(child)) continue;
        const style = win.getComputedStyle(child);
        if (style.display === 'none' || style.position === 'fixed') continue;
        const r = child.getBoundingClientRect();
        if (!(r.width > 0 && r.height > 0)) continue;
        minTop = Math.min(minTop, r.top); maxBottom = Math.max(maxBottom, r.bottom);
      }
      if (!Number.isFinite(minTop)) return Math.max(44, e.head.offsetHeight + 2);
      const style = win.getComputedStyle(panel);
      const extra = (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0)
        + (parseFloat(style.borderTopWidth) || 0) + (parseFloat(style.borderBottomWidth) || 0);
      return Math.max(44, Math.ceil(maxBottom - minTop + extra));
    }
    function applyPanelAppearance(e) {
      const p = placeOf(e), panel = e.panel;
      panel.dataset.panelPadding = PADDINGS.includes(p.padding) ? p.padding : 'comfortable';
      panel.dataset.panelText = TEXT_MODES.includes(p.text) ? p.text : 'wrap';
      panel.classList.toggle('is-panel-locked', Boolean(p.locked));
      panel.dataset.panelLocked = p.locked ? 'true' : 'false';
      if (panel.dataset.panelDock === 'floating' && Number.isFinite(p.opacity)) panel.style.opacity = String(p.opacity);
      else panel.style.opacity = '';
      if (e.resize) {
        e.resize.tabIndex = p.locked || p.folded || phone() ? -1 : 0;
        e.resize.classList.toggle('is-disabled', Boolean(p.locked));
        e.resize.setAttribute('aria-disabled', String(Boolean(p.locked)));
        e.resize.dataset.tip = t(p.locked ? 'Unlock the panel to resize it'
          : "Drag to set this panel's width and height, or use the arrow keys");
        e.resize.setAttribute('aria-label', t('Resize this panel'));
      }
    }
    function sync() {
      if (drag?.moving) return;
      if ((studio && !studio.classList.contains('active')) || !visible(layout)) {
        for (const e of panels.values()) if (e.external) {
          delete e.panel.dataset.panelDock;
          delete e.panel.dataset.panelSlot;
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
      const groups = {left: [], right: [], top: [], bottom: [], floating: []};
      const byKey = new Map();
      const tabHeight = 32;
      const count = slotsCount();
      const slotNames = count === 3 ? SLOTS : count === 2 ? ['left', 'right'] : ['left'];
      // Keep a pinned tool in its dock. Give the comparison tool the
      // opposite edge for this pairing only, preserving saved positions.
      const pinned = panels.get(layout.dataset?.worldPinned);
      const pinnedSide = pinned && visible(pinned.panel) ? zone(pinned) : null;
      for (const e of panels.values()) {
        const shown = (!e.enabled || e.enabled()) && !e.panel.classList.contains('is-panel-collapsed')
          && (e.panel.tagName !== 'DETAILS' || e.panel.open) && visible(e.panel);
        let side = zone(e);
        if (shown && pinnedSide === side && e !== pinned && !e.instrument && !e.ambient) {
          if (side === 'left') side = 'right';
          else if (side === 'right') side = 'left';
        }
        const p = placeOf(e);
        let slot = null;
        if (shown && side !== 'home') {
          if (['top', 'bottom'].includes(side)) {
            slot = normalizeSlot(p.slot || defaultSlot());
            e.slot = slot;
          } else e.slot = null;
          // Old versions stored displacement from the panel's original CSS
          // position. Capture that origin before applying the new fixed box.
          if (side === 'floating' && !p.dock && !e.legacyHome) e.legacyHome = e.panel.getBoundingClientRect();
          groups[side].push(e);
          const key = placementKey(side, slot);
          if (!byKey.has(key)) byKey.set(key, []);
          byKey.get(key).push(e);
          if (!e.shown || e.side !== side || e.slotKey !== key) selected.set(key, e.key);
          e.slotKey = key;
        }
        e.shown = shown;
        e.side = side;
      }
      const active = Object.values(groups).some(items => items.length);
      const rail = doc.getElementById('world-task-rail');
      const hud = doc.querySelector('#map-viewport > .map-dock-layout');
      let y = Math.max(top + GAP, visible(rail) ? rail.getBoundingClientRect().bottom + GAP : top);
      let end = Math.min(bottom - GAP, visible(hud) ? hud.getBoundingClientRect().top - GAP : bottom);
      // On a continent or region map the resolution line ("13 km cells,
      // Finer detail here") stands over the map's stage, and so over every
      // card docked inside that stage. Where a narrow window puts it under
      // the rail, the panels start under it too, or it covers their heads.
      const line = doc.body?.classList.contains('continent-map-open')
        && doc.querySelector('#map-viewport > .map-dock-resolution');
      if (visible(line) && win.getComputedStyle(line).visibility !== 'hidden') {
        const box = line.getBoundingClientRect();
        if (box.width > 0 && box.bottom > y && box.top < (y + end) / 2) y = box.bottom + GAP;
      }
      // Pieces the author rearranged (ui-layout-editor.js) stand along the
      // top or bottom edge, moved by a translation the HUD's own box does not
      // follow: panels keep clear of where each one now stands.
      if (doc.body?.classList.contains('has-arranged-workspace')) {
        const middle = (top + bottom) / 2;
        end = bottom - GAP;
        for (const piece of [rail, doc.getElementById('map-dock-readout'),
          doc.querySelector('#map-viewport .map-dock-corner')]) {
          if (!visible(piece)) continue;
          const box = piece.getBoundingClientRect();
          if (box.top + box.height / 2 < middle) y = Math.max(y, box.bottom + GAP);
          else end = Math.min(end, box.top - GAP);
        }
      }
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
      // Finish all visibility and legacy position reads before changing
      // any panel attributes, including those of the hidden panels.
      for (const e of panels.values()) {
        const { shown, side } = e;
        if (!shown || side === 'home') {
          delete e.panel.dataset.panelDock;
          delete e.panel.dataset.panelSlot;
          e.panel.classList.toggle('panel-dock-inactive', false);
          e.slot = null; e.slotKey = null;
        }
        e.panel.classList.toggle('is-panel-moved', shown && Boolean(placeOf(e).dock || placeOf(e).x || placeOf(e).y));
        applyPanelAppearance(e);
        if (shown && placeOf(e).keepOpen && !e.keepTried && win.pinWorldPanel) {
          e.keepTried = true;
          if (win.pinnedWorldPanel?.() !== e.key) win.pinWorldPanel(e.key);
        }
      }
      function current(key) {
        const members = byKey.get(key) || [];
        const e = members.find(i => i.key === selected.get(key)) || members.at(-1);
        if (e) selected.set(key, e.key);
        return e;
      }
      const both = groups.left.length && groups.right.length;
      // A deliberate pin stays available for comparison even at minimum
      // size. Reduce it to a short overlay beside the one full drawer.
      // Its stored dimensions and dock are untouched on resize.
      const compactPin = both && win.innerWidth <= 1280 && pinnedSide && current(pinnedSide) === pinned
        ? pinnedSide : null;
      function edgeWidth(side, items) {
        if (!items.length) return 0;
        const sculpt = items.some(e => e.key === 'editor-toolbar');
        if (items.length === 1 && sculpt && items[0].panel.classList.contains('is-minimized')) return 64;
        const preferred = sculpt ? 480 : items.every(e => e.instrument) ? 300 : 400;
        const chosen = items.find(i => i.key === selected.get(side)) || items.at(-1) || items[0];
        const wanted = chosen && Number.isFinite(placeOf(chosen).size?.w) ? placeOf(chosen).size.w : preferred;
        if (side === compactPin) return Math.round(Math.min(wanted, 300, area.width * .32));
        return Math.round(Math.min(wanted, area.width * (both ? .34 : .49)));
      }
      const lw = edgeWidth('left', groups.left), rw = edgeWidth('right', groups.right);
      const slotWidth = Math.max(1, (area.width - GAP * (count - 1)) / count);
      const slotBox = (side, slot) => {
        const index = Math.max(0, slotNames.indexOf(slot));
        return rect(area.left + index * (slotWidth + GAP), side === 'top' ? area.top : area.bottom, slotWidth, 1);
      };
      function bandHeight(side) {
        const items = groups[side];
        if (!items.length) return 0;
        const sizes = sheetHeights(area.height, 44, area.workspaceHeight);
        if (phone()) {
          const sheet = current(placementKey('bottom', 'left'));
          let bh = sheet ? Math.round(area.height * .55) : 0;
          if (sheet?.panel.classList.contains('is-enlarged')) bh = sizes.full;
          else if (sheet) bh = sizes[placeOf(sheet).folded ? 'peek' : placeOf(sheet).sheet || 'half'];
          return Math.max(0, Math.min(sizes.full, bh));
        }
        if (side === 'bottom' && items.some(e => e.panel.classList.contains('is-enlarged'))) return sizes.full;
        let best = 0;
        for (const slot of slotNames) {
          const members = items.filter(e => e.slot === slot);
          if (!members.length) continue;
          const key = placementKey(side, slot);
          const chosen = current(key);
          const strip = members.length > 1 ? tabHeight : 0;
          best = Math.max(best, naturalHeight(chosen, slotWidth) + strip);
        }
        const cap = Math.round(area.height * (side === 'bottom' ? .55 : .45));
        return Math.max(44, Math.min(cap, Math.round(best || 44)));
      }
      const topH = phone() ? 0 : bandHeight('top');
      const bottomH = phone() ? bandHeight('bottom') : bandHeight('bottom');
      const topBand = topH ? rect(area.left, y, area.width, topH) : null;
      const bottomBand = bottomH ? rect(area.left, area.bottom - bottomH, area.width, bottomH) : null;
      const sideTop = area.top + (topH ? topH + GAP : 0);
      const sideHeight = Math.max(1, area.height - (topH ? topH + GAP : 0) - (bottomH ? bottomH + GAP : 0));
      const boxes = {left: rect(area.left, sideTop, lw, sideHeight),
        right: rect(area.right - rw, sideTop, rw, sideHeight)};
      // Side docks: one panel (or tab row) per edge.
      for (const side of ['left', 'right']) {
        const members = groups[side];
        if (!members.length) continue;
        const box = boxes[side], chosen = current(side);
        const strip = members.length > 1 ? tabHeight : 0;
        tabRow(side, members, rect(box.left, box.top, box.width, strip));
        for (const e of members) {
          e.panel.classList.toggle('panel-dock-inactive', e !== chosen);
          e.panel.dataset.panelDock = side;
          delete e.panel.dataset.panelSlot;
          const height = side === compactPin ? Math.min(320, Math.round(box.height * .65)) : box.height;
          // A few lines of help and one reading (Keyboard map) stand at their
          // own height in the lower corner, not as a tall empty drawer over
          // the map and the toolbars at its top.
          if (e.short && members.length === 1 && side !== compactPin) {
            const own = Math.min(box.height, naturalHeight(e, box.width));
            const bottomTop = box.top + box.height - own;
            const spots = [[box.left, bottomTop], [box.left, box.top]];
            if (!groups[side === 'right' ? 'left' : 'right'].length) {
              const far = side === 'right' ? area.left : area.right - box.width;
              spots.push([far, bottomTop], [far, box.top]);
            }
            // Not over the map cursor it speaks for.
            const cursor = doc.getElementById('keyboard-map-cursor');
            const at = visible(cursor) ? cursor.getBoundingClientRect() : null;
            const clear = at && spots.find(([x, top]) => at.right < x || at.left > x + box.width
              || at.bottom < top || at.top > top + own);
            const [x, top] = clear || spots[0];
            position(e.panel, rect(x, top, box.width, own));
          } else position(e.panel, rect(box.left, box.top + strip, box.width, Math.max(1, height - strip)));
        }
      }
      // Top and bottom bands: each slot is a column of the band; panels in
      // one slot share tabs, panels in neighbouring slots stand side by side.
      for (const side of ['top', 'bottom']) {
        const band = side === 'top' ? topBand : bottomBand;
        if (!band) continue;
        for (const slot of slotNames) {
          const key = placementKey(side, slot), members = byKey.get(key) || [];
          if (!members.length) continue;
          const raw = slotBox(side, slot);
          const box = rect(raw.left, band.top, raw.width, band.height);
          const chosen = current(key);
          const strip = members.length > 1 ? tabHeight : 0;
          tabRow(key, members, rect(box.left, box.top, box.width, strip));
          for (const e of members) {
            e.panel.classList.toggle('panel-dock-inactive', e !== chosen);
            e.panel.dataset.panelDock = side;
            e.panel.dataset.panelSlot = slot;
            position(e.panel, rect(box.left, box.top + strip, box.width, Math.max(1, box.height - strip)));
          }
        }
      }
      // Floating panels share the map between the side docks.
      const freeLeft = lw ? boxes.left.right + GAP : area.left;
      const freeRight = rw ? boxes.right.left - GAP : area.right;
      const free = rect(freeLeft, sideTop, Math.max(1, freeRight - freeLeft), sideHeight);
      const floats = groups.floating;
      // Multiple floating panels share lanes along the longer axis so each
      // header and scroll area remains reachable beside the occupied docks.
      for (const [index, e] of floats.entries()) {
        const across = free.width >= free.height;
        const laneCount = floats.length;
        const width = across ? Math.max(1, (free.width + GAP) / laneCount - GAP) : free.width;
        const height = across ? free.height : Math.max(1, (free.height + GAP) / laneCount - GAP);
        const lane = rect(free.left + (across ? index * (width + GAP) : 0),
          free.top + (across ? 0 : index * (height + GAP)), width, height);
        const p = placeOf(e);
        // A tool that opens floating (Sculpt terrain) starts in the map's
        // top-left corner, clear of what it edits, and stops short of the
        // middle of the map, which stays free to click until it is resized.
        // Never narrower than its tools can be used, though: beside World
        // overview in a 960 px window half of what was left was 206 px.
        const start = e.home === 'floating';
        const unsized = !Number.isFinite(p.size?.w);
        const w = Math.max(1, Math.min(lane.width, floatWidth(e), start && unsized
          ? Math.max(FLOAT_START_LEAST, Math.floor(free.width / 2 - 2 * GAP)) : Infinity));
        let h = Math.min(lane.height, p.size?.h || (e.instrument || e.ambient ? 180 : 450));
        if (p.folded) h = Math.min(h, Math.max(44, e.head.offsetHeight));
        const legacy = !p.dock && e.legacyHome;
        const wantedX = Number.isFinite(p.x) ? p.x + (legacy ? legacy.left : area.left)
          : start ? lane.left : lane.left + (lane.width - w) / 2;
        const wantedY = Number.isFinite(p.y) ? p.y + (legacy ? legacy.top : area.top)
          : start ? lane.top : lane.top + (lane.height - h) / 2;
        const x = clamp(wantedX, lane.left, lane.right - w);
        const dy = clamp(wantedY, lane.top, lane.bottom - h);
        e.panel.dataset.panelDock = 'floating'; delete e.panel.dataset.panelSlot;
        e.panel.classList.toggle('panel-dock-inactive', false);
        applyPanelAppearance(e);
        position(e.panel, rect(x, dy, w, h));
      }
      // A dock may switch edges without changing either element's width.
      // Composers positioning a sheet on the real stage also need that move.
      const signature = [lw, rw, topH, bottomH, area.top, area.bottom, area.width,
        ...[...panels.values()].filter(e => e.shown).map(e => e.key + ':' + e.side + ':' + (e.slot || '') + ':'
          + (placeOf(e).x || 0) + ':' + (placeOf(e).y || 0) + ':' + (placeOf(e).locked ? 1 : 0)
          + ':' + (placeOf(e).size ? `${placeOf(e).size.w}x${placeOf(e).size.h}` : '')
          + ':' + (placeOf(e).padding || '') + ':' + (placeOf(e).text || '')
          + ':' + (placeOf(e).opacity ?? '') + ':' + (placeOf(e).keepOpen ? 1 : 0))].join('|');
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
      const next = {...placeOf(e), ...change};
      if (next.dock && !['top', 'bottom'].includes(next.dock)) delete next.slot;
      if (['top', 'bottom'].includes(next.dock)) next.slot = normalizeSlot(next.slot || defaultSlot());
      places[e.key] = next;
      store();
      sync();
      e.onChange?.();
      announcePosition(e);
    }
    function announcePosition(e) {
      const side = phone() ? placeOf(e).sheet || 'half' : zone(e);
      const slot = ['top', 'bottom'].includes(side) ? (e.slot || slotOf(e)) : null;
      const name = slot ? t(LABEL[side + '-' + slot] || side) : t(LABEL[side] || 'Default');
      status.textContent = label(e) + ' · ' + name;
    }
    function home(e) {
      if (!e) return;
      leaveEnlargedWeather(e);
      const p = placeOf(e);
      const kept = {};
      for (const key of ['size', 'padding', 'text', 'locked', 'opacity', 'keepOpen', 'folded']) {
        if (p[key] !== undefined) kept[key] = p[key];
      }
      places[e.key] = kept;
      closePanelMenu();
      store(); sync(); e.onChange?.(); announcePosition(e);
    }
    function resetAll() {
      closePanelMenu();
      places = {};
      try { storage?.removeItem(STORE); } catch (_) { /* storage disabled */ }
      if (win.pinWorldPanel && win.pinnedWorldPanel?.()) win.pinWorldPanel(null);
      for (const e of panels.values()) { e.keepTried = false; }
      sync();
      for (const e of panels.values()) e.onChange?.();
      layout.dispatchEvent(new win.CustomEvent('atlas:map-panels-reset', {bubbles:true}));
      status.textContent = t('All panels reset');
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
      const list = phone() ? HEIGHTS
        : ['left', 'right',
          ...(slotsCount() === 3 ? SLOTS : ['left', 'right']).map(slot => `top-${slot}`),
          ...(slotsCount() === 3 ? SLOTS : ['left', 'right']).map(slot => `bottom-${slot}`),
          'floating'];
      for (const id of list) {
        const tag = doc.createElement('span'); tag.dataset.zone = id;
        tag.textContent = t(LABEL[id] || id);
        guides.append(tag);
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
      if (!phone()) {
        const t = dropTarget(ev.clientX, ev.clientY, area, slotsCount());
        return ['top', 'bottom'].includes(t.dock) ? `${t.dock}-${t.slot}` : t.dock;
      }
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
      let change;
      if (phone()) change = {sheet: d.target};
      else if (String(d.target).includes('-')) {
        const [dock, slot] = String(d.target).split('-');
        change = {dock, slot};
      } else change = {dock: d.target};
      if (d.target === 'floating') {
        const grab = clamp((d.x - d.box.left) / d.box.width, 0, 1);
        change.x = Math.round(ev.clientX - area.left - grab * Math.min(area.width, floatWidth(d.entry)));
        change.y = Math.round(ev.clientY - area.top - (d.y - d.box.top));
      }
      save(d.entry, change);
    }
    function resizeMove(ev) {
      if (!resizeDrag || ev.pointerId !== resizeDrag.id) return;
      const d = resizeDrag;
      const dx = ev.clientX - d.x, dy = ev.clientY - d.y;
      if (!d.moving && Math.hypot(dx, dy) < 3) return;
      d.moving = true;
      const side = zone(d.entry);
      const p = placeOf(d.entry);
      const minW = 220, minH = 120;
      let w = d.w, h = d.h;
      if (side === 'left' || side === 'right') w = clamp(d.w + (side === 'right' ? -dx : dx), minW, Math.max(minW, area.width - 16));
      else if (side === 'top' || side === 'bottom') h = clamp(d.h + dy, minH, Math.max(minH, area.height - 16));
      else { w = clamp(d.w + dx, minW, Math.max(minW, area.width - 16)); h = clamp(d.h + dy, minH, Math.max(minH, area.height - 16)); }
      places[d.entry.key] = {...p, size: {w: Math.round(w), h: Math.round(h)}};
      d.entry.panel.dataset.resizing = 'true';
      sync();
      if (openMenuEntry === d.entry) renderPanelMenu(d.entry);
    }
    function resizeFinish(ev, cancel = false) {
      if (!resizeDrag || (ev && ev.pointerId !== resizeDrag.id)) return;
      const d = resizeDrag; resizeDrag = null;
      if (d.capture.hasPointerCapture?.(d.id)) d.capture.releasePointerCapture(d.id);
      d.entry.panel.dataset.resizing = '';
      if (d.moving && !cancel) {
        store(); d.entry.onChange?.(); announcePosition(d.entry);
      }
    }
    function panelMenuItems(menu) {
      return [...menu.querySelectorAll('[role^="menuitem"]:not([disabled]), input:not([disabled])')];
    }
    function closePanelMenu(restoreFocus = false) {
      if (!openMenu) return;
      const entry = openMenuEntry;
      if (openMenu._outside) doc.removeEventListener('pointerdown', openMenu._outside, true);
      try { if (openMenu.matches(':popover-open')) openMenu.hidePopover?.(); } catch (_) { /* older engines */ }
      openMenu.hidden = true;
      if (entry) {
        entry.grip.setAttribute('aria-expanded', 'false');
        entry.more?.setAttribute('aria-expanded', 'false');
      }
      openMenu = null; openMenuEntry = null;
      if (restoreFocus && entry) (entry.anchor || entry.grip).focus({preventScroll:true});
    }
    function menuItem(labelText, action, options = {}) {
      const item = doc.createElement('button');
      item.type = 'button';
      item.className = 'map-panel-menu-item';
      item.setAttribute('role', options.radio ? 'menuitemradio'
        : options.check ? 'menuitemcheckbox' : 'menuitem');
      item.tabIndex = -1;
      const labelSpan = doc.createElement('span');
      labelSpan.className = 'map-panel-menu-label';
      labelSpan.textContent = labelText;
      item.append(labelSpan);
      if (options.checked) {
        const check = doc.createElement('span');
        check.className = 'map-panel-menu-check';
        check.setAttribute('aria-hidden', 'true');
        check.textContent = '✓';
        item.append(check);
      }
      item.dataset.panelMenuAction = action;
      if (options.radio || options.check) item.setAttribute('aria-checked', String(Boolean(options.checked)));
      return item;
    }
    function buildPanelMenu(e) {
      const menu = doc.createElement('div');
      menu.className = 'map-panel-menu';
      menu.id = 'map-panel-menu-' + e.key.replace(/[^a-z0-9_-]/gi, '-');
      menu.setAttribute('role', 'menu');
      menu.setAttribute('aria-label', t('Panel options'));
      menu.setAttribute('popover', 'manual');
      menu.hidden = true;
      menu.addEventListener('click', event => {
        const item = event.target.closest('[data-panel-menu-action]');
        if (!item) return;
        event.preventDefault();
        const action = item.dataset.panelMenuAction;
        runPanelMenuAction(e, action);
      });
      menu.addEventListener('keydown', event => {
        // The opacity slider owns its adjustment keys. Escape and Tab
        // still leave the menu, and Shift+Tab returns to the grip.
        if (event.target.matches?.('input') && !['Escape', 'Tab'].includes(event.key)) return;
        const items = panelMenuItems(menu);
        const at = items.indexOf(doc.activeElement);
        let next = null;
        if (event.key === 'ArrowDown') next = items[(at + 1 + items.length) % items.length];
        else if (event.key === 'ArrowUp') next = items[(at - 1 + items.length) % items.length];
        else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
          const current = items[at]?.getBoundingClientRect();
          if (!current) return;
          const direction = event.key === 'ArrowRight' ? 1 : -1;
          let closest = Infinity;
          for (const item of items) {
            const bounds = item.getBoundingClientRect();
            if ((bounds.left - current.left) * direction < current.width / 2) continue;
            const distance = Math.abs(bounds.top - current.top);
            if (distance < closest) { next = item; closest = distance; }
          }
        }
        else if (event.key === 'Home') next = items[0];
        else if (event.key === 'End') next = items[items.length - 1];
        else if (event.key === 'Escape') {
          event.preventDefault(); event.stopPropagation(); closePanelMenu(true); return;
        } else if (event.key === 'Tab') {
          closePanelMenu(true); return;
        }
        if (next) {
          event.preventDefault();
          next.focus({preventScroll:true});
          next.scrollIntoView({block: 'nearest', inline: 'nearest'});
        }
      });
      menu.addEventListener('input', event => {
        if (event.target.matches?.('input[data-panel-opacity]')) {
          const value = Math.max(0.2, Math.min(1, Number(event.target.value) / 100));
          const output = menu.querySelector('[data-panel-opacity-value]');
          if (output) output.textContent = `${Math.round(value * 100)}%`;
          const p = placeOf(e);
          places[e.key] = {...p, opacity: value};
          store();
          sync();
        }
      });
      const host = e.panel.closest('dialog:modal,[aria-modal="true"]') || doc.body;
      host.append(menu);
      return menu;
    }
    function renderPanelMenu(e) {
      if (!e.menu) return;
      const menu = e.menu, p = placeOf(e), side = zone(e), slot = e.slot || slotOf(e) || defaultSlot();
      const currentSize = Object.entries(SIZE_PRESETS).find(([, size]) =>
        p.size && p.size.w === size.w && p.size.h === size.h)?.[0] || null;
      menu.replaceChildren();
      const addSection = title => {
        const section = doc.createElement('div'); section.className = 'map-panel-menu-section';
        const heading = doc.createElement('div'); heading.className = 'map-panel-menu-heading';
        heading.textContent = t(title); heading.setAttribute('role', 'presentation');
        section.append(heading); menu.append(section); return section;
      };
      const dockSection = addSection('Dock to');
      const slotLabel = (band, slotName) => slotName === 'left' ? `${band} left`
        : slotName === 'center' ? `${band} center` : `${band} right`;
      const dockChoices = [
        ['Left', 'dock:left', side === 'left'],
        ['Right', 'dock:right', side === 'right'],
        ...(phone() ? [] : (slotsCount() === 3 ? SLOTS : ['left', 'right']).map(slotName =>
          [slotLabel('Top', slotName), `dock:top:${slotName}`, side === 'top' && slot === slotName])),
        ...(phone() ? [] : (slotsCount() === 3 ? SLOTS : ['left', 'right']).map(slotName =>
          [slotLabel('Bottom', slotName), `dock:bottom:${slotName}`, side === 'bottom' && slot === slotName])),
        ...(phone() ? [
          ['Peek', 'sheet:peek', (p.sheet || 'half') === 'peek'],
          ['Half height', 'sheet:half', (p.sheet || 'half') === 'half'],
          ['Full height', 'sheet:full', p.sheet === 'full'],
        ] : [
          ['Float', 'dock:floating', side === 'floating'],
        ]),
        ['Reset position', 'reset', false],
      ];
      for (const [labelText, action, active] of dockChoices) {
        dockSection.append(menuItem(t(labelText), action,
          {radio: !['reset'].includes(action), checked: active}));
      }
      const windowSection = addSection('Window');
      for (const [preset, labelText] of [['small', 'Small window'], ['medium', 'Medium window'], ['large', 'Large window']]) {
        windowSection.append(menuItem(t(labelText), `size:${preset}`, {radio:true, checked: currentSize === preset}));
      }
      windowSection.append(menuItem(t('Compact padding'), 'padding:compact',
        {radio:true, checked: p.padding === 'compact'}));
      windowSection.append(menuItem(t('Comfortable padding'), 'padding:comfortable',
        {radio:true, checked: (p.padding || 'comfortable') === 'comfortable'}));
      windowSection.append(menuItem(t('Wrap text'), 'text:wrap',
        {radio:true, checked: (p.text || 'wrap') === 'wrap'}));
      windowSection.append(menuItem(t('Scroll text'), 'text:scroll',
        {radio:true, checked: p.text === 'scroll'}));
      const panelSection = addSection('Panel');
      panelSection.append(menuItem(t(p.locked ? 'Unlock panel' : 'Lock panel'), 'toggle:locked',
        {check:true, checked: Boolean(p.locked)}));
      panelSection.append(menuItem(t('Keep open'), 'toggle:keepOpen',
        {check:true, checked: Boolean(p.keepOpen)}));
      panelSection.append(menuItem(t('Reset this panel'), 'reset-panel'));
      if (side === 'floating') {
        const row = doc.createElement('label'); row.className = 'map-panel-menu-range';
        const name = doc.createElement('span'); name.textContent = t('Opacity');
        const input = doc.createElement('input'); input.type = 'range'; input.min = '20'; input.max = '100'; input.step = '5';
        input.value = String(Math.round((Number.isFinite(p.opacity) ? p.opacity : 1) * 100));
        input.dataset.panelOpacity = 'true'; input.setAttribute('aria-label', t('Panel opacity'));
        const output = doc.createElement('output'); output.dataset.panelOpacityValue = 'true';
        output.textContent = `${input.value}%`;
        row.append(name, input, output); panelSection.append(row);
      }
    }
    function runPanelMenuAction(e, action) {
      if (action === 'reset') { closePanelMenu(true); home(e); return; }
      if (action === 'reset-panel') {
        closePanelMenu(true);
        leaveEnlargedWeather(e);
        if (win.pinnedWorldPanel?.() === e.key) win.pinWorldPanel?.(null);
        delete places[e.key];
        e.keepTried = false;
        foldState(e);
        store(); sync(); e.onChange?.(); announcePosition(e);
        return;
      }
      if (action.startsWith('dock:')) {
        const [, dock, slot] = action.split(':');
        closePanelMenu(true);
        save(e, {dock, ...(slot ? {slot} : {})});
        return;
      }
      if (action.startsWith('sheet:')) {
        closePanelMenu(true);
        save(e, {sheet: action.split(':')[1]});
        return;
      }
      if (action.startsWith('size:')) {
        const size = SIZE_PRESETS[action.slice(5)];
        closePanelMenu(true);
        if (size) save(e, {size: {...size}});
        return;
      }
      if (action.startsWith('padding:')) {
        closePanelMenu(true);
        save(e, {padding: action.split(':')[1]});
        return;
      }
      if (action.startsWith('text:')) {
        closePanelMenu(true);
        save(e, {text: action.split(':')[1]});
        return;
      }
      if (action === 'toggle:locked') {
        closePanelMenu(true);
        save(e, {locked: !placeOf(e).locked});
        return;
      }
      if (action === 'toggle:keepOpen') {
        const on = !placeOf(e).keepOpen;
        closePanelMenu(true);
        if (on) {
          for (const key of Object.keys(places)) if (key !== e.key) {
            const {keepOpen, ...rest} = places[key];
            places[key] = rest;
          }
        }
        save(e, {keepOpen: on});
        if (win.pinWorldPanel) win.pinWorldPanel(on ? e.key : null);
      }
    }
    function openPanelMenu(e, focusMenu = true) {
      if (!e.menu) e.menu = buildPanelMenu(e);
      if (openMenu && openMenuEntry !== e) closePanelMenu();
      const menu = e.menu;
      renderPanelMenu(e);
      openMenu = menu; openMenuEntry = e;
      e.anchor = e.more && doc.activeElement === e.more ? e.more : e.grip;
      e.anchor.setAttribute('aria-expanded', 'true');
      menu.hidden = false;
      try { if (menu.showPopover && !menu.matches(':popover-open')) menu.showPopover(); } catch (_) { /* older engines */ }
      menu.style.visibility = 'hidden';
      const grip = e.anchor.getBoundingClientRect();
      const width = menu.offsetWidth || 320, height = menu.offsetHeight || 320;
      const left = clamp(grip.left, 8, Math.max(8, win.innerWidth - width - 8));
      const top = grip.bottom + 6 + height <= win.innerHeight - 8
        ? grip.bottom + 6 : Math.max(8, grip.top - height - 6);
      menu.style.left = `${Math.round(left)}px`;
      menu.style.top = `${Math.round(top)}px`;
      menu.style.visibility = '';
      menu.scrollTop = 0;
      if (focusMenu) menu.querySelector('[role^="menuitem"]')?.focus({preventScroll:true});
      const outside = ev => {
        if (!menu.contains(ev.target) && !e.grip.contains(ev.target) && !e.more?.contains(ev.target)) {
          doc.removeEventListener('pointerdown', outside, true);
          if (openMenu === menu) closePanelMenu();
        }
      };
      doc.addEventListener('pointerdown', outside, true);
      menu._outside = outside;
    }
    function togglePanelMenu(e, focusMenu = true) {
      if (openMenu && openMenuEntry === e) closePanelMenu(true);
      else openPanelMenu(e, focusMenu);
    }
    function button(cls, name, tip) {
      const b = doc.createElement('button'); b.type = 'button'; b.className = 'icon-btn map-panel-control ' + cls;
      b.setAttribute('aria-label', name);
      b.dataset.tip = tip;
      b.dataset.i18nAttrs = 'aria-label data-tip';
      return b;
    }
    function capturePointer(target, id) {
      try { target.setPointerCapture(id); } catch (_) { /* synthetic pointer */ }
    }
    function attach(panel, options = {}) {
      const key = options.key || panel?.id, head = options.head;
      if (!key || !head) return null;
      const old = panels.get(key);
      // A detached panel (a sheet that removed itself as it closed) can
      // never show its grip again. Re-attaching it would add a resize handle
      // to the panel, a change its own sheet watcher answers by attaching
      // again: an endless chain of microtasks that freezes the page.
      if (!panel.isConnected) return old?.panel === panel ? old : null;
      if (old?.head === head && old.grip.isConnected) return old;
      if (old && old.panel !== panel) observer.unobserve(old.panel);
      // A panel attached again (its heading was rebuilt) keeps one handle.
      if (old?.panel === panel) old.resize?.remove();
      const grip = button('map-panel-grip', 'Move this panel', HELP);
      grip.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown Enter Space Shift+F10 Home');
      grip.setAttribute('aria-haspopup', 'menu');
      grip.setAttribute('aria-expanded', 'false');
      const before = options.before || head.querySelector('[data-panel-close]');
      if (before) before.before(grip);
      else head.append(grip);
      head.classList.add('map-panel-handle');
      const e = {key, panel, head, grip, home: options.home || 'left', external: !studio.contains(panel), ambient: options.ambient, short: options.short, instrument: options.instrument, sheetOnPhone: options.sheetOnPhone, onChange: options.onChange, enabled: options.enabled, menu: null};
      if (e.external) panel.classList.add('world-panel-external');
      panels.set(key, e);
      // Its height is that of its text, so a longer reading moves it.
      if (e.short) for (const child of panel.children) observer.observe(child);
      const resize = doc.createElement('button');
      resize.type = 'button';
      resize.className = 'icon-btn map-panel-resize';
      resize.tabIndex = 0;
      resize.setAttribute('aria-label', t('Resize this panel'));
      resize.dataset.tip = t("Drag to set this panel's width and height, or use the arrow keys");
      resize.dataset.i18nAttrs = 'aria-label data-tip';
      resize.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown');
      panel.append(resize);
      e.resize = resize;
      resize.addEventListener('pointerdown', ev => {
        if (ev.button !== 0 || placeOf(e).locked || !visible(layout) || phone()) return;
        ev.preventDefault(); ev.stopPropagation();
        closePanelMenu();
        sync(); if (!area) return;
        const box = panel.getBoundingClientRect();
        resizeDrag = {entry:e, capture:resize, id:ev.pointerId, x:ev.clientX, y:ev.clientY,
          w:box.width, h:box.height, moving:false};
        capturePointer(resize, ev.pointerId);
      });
      resize.addEventListener('pointermove', ev => resizeMove(ev));
      resize.addEventListener('pointerup', ev => resizeFinish(ev));
      resize.addEventListener('pointercancel', ev => resizeFinish(ev, true));
      resize.addEventListener('lostpointercapture', ev => resizeFinish(ev, true));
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
      // Placement and density are discoverable without guessing that the
      // drag handle doubles as a menu. Keep Enter on that handle working.
      if (!options.instrument && !options.nativeFold && head.contains(grip)) {
        const more = button('map-panel-more', 'More', 'Panel options');
        more.setAttribute('aria-haspopup', 'menu');
        more.setAttribute('aria-expanded','false');
        more.textContent = '•••';
        grip.after(more);
        e.more = more;
        grip.parentElement.prepend(grip);
        more.addEventListener('click', event => {
          event.preventDefault();
          event.stopPropagation();
          togglePanelMenu(e);
        });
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
      let lockedPress = null;
      for (const target of handles) target.addEventListener('pointerdown', ev => {
        if (ev.button !== 0 || drag || resizeDrag || !visible(layout) || !handle(ev)) return;
        if (placeOf(e).locked) {
          lockedPress = {x:ev.clientX, y:ev.clientY, target:ev.target};
          return;
        }
        closePanelMenu();
        sync(); if (!area) return;
        const capture = ev.target.closest('.map-panel-grip') || head;
        drag = {entry:e, head, capture, id:ev.pointerId, box:panel.getBoundingClientRect(), x:ev.clientX, y:ev.clientY};
        capturePointer(capture, ev.pointerId);
      });
      win.addEventListener('pointerup', ev => {
        if (!lockedPress) return;
        const press = lockedPress; lockedPress = null;
        if (Math.hypot(ev.clientX - press.x, ev.clientY - press.y) > 4) {
          const swallow = event => { event.preventDefault(); event.stopImmediatePropagation(); };
          head.addEventListener('click', swallow, {capture:true, once:true});
          win.setTimeout(() => head.removeEventListener('click', swallow, true), 0);
        }
      });
      for (const target of handles) {
        target.addEventListener('pointermove', move);
        target.addEventListener('pointerup', ev => finish(ev));
        target.addEventListener('pointercancel', ev => finish(ev, true));
        target.addEventListener('lostpointercapture', ev => finish(ev, true));
      }
      // A pointer double-click needs its original heading under both clicks.
      // Click, Enter and Space open the panel menu; double-click still sends
      // the panel home as before, and workbench summaries keep their toggle.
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
        if (ev.detail > 1) return;
        togglePanelMenu(e, true);
      });
      grip.addEventListener('contextmenu', ev => {
        ev.preventDefault(); ev.stopPropagation();
        openPanelMenu(e, true);
      });
      head.addEventListener('contextmenu', ev => {
        if (ev.defaultPrevented) return;
        const control = ev.target.closest('button,a,input,select,textarea,label,summary,[contenteditable="true"],[role="tab"]');
        if (control && !ev.target.closest('.map-panel-grip') && control !== head) return;
        if (e.enabled && !e.enabled()) return;
        ev.preventDefault(); ev.stopPropagation();
        openPanelMenu(e, true);
      });
      if (head.tagName === 'SUMMARY') head.addEventListener('click', ev => {
        if (!panel.open || !ev.detail || ev.defaultPrevented || !handle(ev)) return;
        if (ev.target.closest('.map-panel-grip')) return;
        ev.preventDefault();
        onSingleClick(ev, () => { panel.open = false; });
      });
      const moveWithArrows = ev => {
        if (ev.key === 'Home') {ev.preventDefault(); ev.stopPropagation(); home(e); return true;}
        if (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar'
            || (ev.key === 'F10' && ev.shiftKey) || ev.key === 'ContextMenu') {
          ev.preventDefault(); ev.stopPropagation();
          openPanelMenu(e, true);
          return true;
        }
        if (!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(ev.key)) return false;
        ev.preventDefault(); ev.stopPropagation();
        if (placeOf(e).locked) return true;
        const sign = ['ArrowLeft','ArrowUp'].includes(ev.key) ? -1 : 1;
        if (phone()) {
          const step = ev.key === 'ArrowUp' ? 1 : ev.key === 'ArrowDown' ? -1 : sign;
          const index = HEIGHTS.indexOf(placeOf(e).sheet || 'half');
          save(e, {sheet:HEIGHTS[clamp(index + step, 0, HEIGHTS.length - 1)]});
          return true;
        }
        sync(); const box = panel.getBoundingClientRect(), step = ev.shiftKey ? 64 : 16;
        save(e, {dock:'floating', x: Math.round(box.left - area.left + (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight' ? sign * step : 0)),
          y: Math.round(box.top - area.top + (ev.key === 'ArrowUp' || ev.key === 'ArrowDown' ? sign * step : 0))});
        return true;
      };
      grip.addEventListener('keydown', moveWithArrows);
      resize.addEventListener('keydown', ev => {
        if (placeOf(e).locked || !['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(ev.key)) return;
        ev.preventDefault(); ev.stopPropagation();
        const side = zone(e), box = panel.getBoundingClientRect(), step = ev.shiftKey ? 64 : 16;
        let w = box.width, h = box.height;
        if (side === 'left' || side === 'right') w = Math.max(220, box.width + (ev.key === 'ArrowRight' ? -step : ev.key === 'ArrowLeft' ? step : 0));
        else if (side === 'top' || side === 'bottom') h = Math.max(120, box.height + (ev.key === 'ArrowDown' ? step : ev.key === 'ArrowUp' ? -step : 0));
        else {
          w = Math.max(220, box.width + (ev.key === 'ArrowRight' ? step : ev.key === 'ArrowLeft' ? -step : 0));
          h = Math.max(120, box.height + (ev.key === 'ArrowDown' ? step : ev.key === 'ArrowUp' ? -step : 0));
        }
        if (!area) return;
        const width = clamp(w, 220, Math.max(220, area.width - 16));
        const height = clamp(h, 120, Math.max(120, area.height - 16));
        save(e, {size: {w: Math.round(width), h: Math.round(height)}});
        const resized = panel.getBoundingClientRect();
        status.textContent = label(e) + ' · ' + Math.round(resized.width) + ' × ' + Math.round(resized.height);
      });
      observer?.observe(panel); watch?.observe(panel, {attributes:true, attributeOldValue:true, attributeFilter:['hidden','class','open']});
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
    // A number of renderers assert the same class on every refresh.
    // Ignore no-op writes rather than measuring the whole dock again.
    const watch = new win.MutationObserver(records => {
      if (records.some(r => r.target.getAttribute(r.attributeName) !== r.oldValue)) queue();
    });
    if (layout) observer.observe(layout);
    if (studio) watch.observe(studio, {attributes:true, attributeOldValue:true, attributeFilter:['class','hidden']});
    win.addEventListener('resize', () => {
      if (openMenu) closePanelMenu(true);
      queue();
    });
    win.addEventListener('atlas:map-chrome-moved', queue);
    win.visualViewport?.addEventListener('resize', queue);
    win.visualViewport?.addEventListener('scroll', queue);
    win.addEventListener('atlas:preferences-changed', () => {
      places = readPlaces(storage, workspaceId);
      for (const e of panels.values()) foldState(e);
      queue();
    });
    if (doc.body) {
      const workspaceWatch = new win.MutationObserver(() => {
        const next = currentWorkspace();
        if (next === workspaceId) return;
        workspaceId = next;
        closePanelMenu();
        places = readPlaces(storage, workspaceId);
        for (const e of panels.values()) { e.keepTried = false; foldState(e); }
        queue();
      });
      workspaceWatch.observe(doc.body, {attributes:true, attributeFilter:['data-active-workspace']});
    }
    doc.addEventListener('atlas:world-panel-pinned', event => {
      const id = event.detail?.panelId || null;
      for (const e of panels.values()) {
        const p = placeOf(e);
        if (e.key === id) {
          if (!p.keepOpen) { places[e.key] = {...p, keepOpen: true}; store(); }
        } else if (p.keepOpen) {
          const {keepOpen, ...rest} = p;
          places[e.key] = rest; store();
        }
      }
      if (openMenuEntry) renderPanelMenu(openMenuEntry);
      queue();
    });
    function watchChrome() {
      const bar = doc.getElementById('map-dock');
      if (bar) watch.observe(bar, {attributes:true, attributeOldValue:true, attributeFilter:['style']});
      for (const n of [bar, doc.getElementById('world-task-rail'), doc.querySelector('#map-viewport > .map-dock-layout'),
        doc.querySelector('#map-viewport > .map-dock-resolution')]) {
        if (n) observer.observe(n);
      }
    }
    return {attach, sync, panels, watchChrome, goHome: key => home(panels.get(key)),
      resetAll, closePanelMenu, openPanelMenu: key => openPanelMenu(panels.get(key), true),
      resetPosition: key => home(panels.get(key)), places: () => places};
  }

  // These instruments belong to the World bundle. Keep the Library
  // independent of their markup until the map is actually mounted.
  function watchViewport(doc, win, viewport) {
    const node = id => doc.getElementById(id);
    const tab = node('tab-studio');
    const layout = viewport.closest('.studio-layout');
    const card = node('lore-feature-card');
    const flag = (name, on) => layout.classList.toggle(name, Boolean(on));
    const watch = (sources, sync, options = { attributes: true, attributeFilter: ['class'] }) => {
      const watcher = new win.MutationObserver(sync);
      for (const source of sources) if (source) watcher.observe(source, options);
      sync();
    };
    const labs = ['region-explorer', 'climate-lab-panel', 'weather-year-panel', 'erosion-lab-panel',
      'coast-lab-panel', 'director-audit-panel'];
    const showing = id => node(id) && !node(id).classList.contains('hidden');
    watch([...labs, 'cell-inspector', 'planet-advisor-panel', 'lore-feature-card', 'map-measure-panel'].map(node), () => {
      const lab = labs.some(showing);
      const inspection = showing('cell-inspector') || showing('director-audit-panel');
      flag('inspection-open', inspection);
      viewport.classList.toggle('inspection-open', inspection);
      viewport.classList.toggle('minimap-obscured', lab || showing('cell-inspector') || showing('lore-feature-card'));
      viewport.classList.toggle('advisor-open', showing('planet-advisor-panel'));
      viewport.classList.toggle('grid-obscured', lab || showing('planet-advisor-panel'));
      viewport.classList.toggle('measure-open', showing('map-measure-panel'));
      tab.classList.toggle('measure-open', showing('map-measure-panel'));
    });
    watch([card], () => {
      const drawing = Boolean(node('hotspot-editor')?.classList.contains('is-outlining'));
      card?.classList.toggle('hotspot-outlining', drawing);
      flag('hotspot-outlining', drawing);
    }, { childList: true, subtree: true });

    // The optional instruments mount directly in the viewport. Rebind
    // when one arrives or leaves, never when tiles change underneath.
    const instrument = '.map-split-labels, .map-hd-card, .map-real-detail, .map-grid-card, .map-town-era, .continent-stage';
    let instruments = [];
    const update = () => {
      const shown = cls => instruments.find(el => !el.hidden && el.classList.contains(cls));
      const split = shown('map-split-labels');
      const hd = shown('map-hd-card');
      const real = shown('map-real-detail');
      flag('split-active', split);
      // Docked at the bottom edge (their home), the comparison labels are
      // not above the planet, so they do not send it down the map.
      const splitAbove = split && !['bottom', 'left', 'floating'].includes(split.dataset.panelDock);
      flag('detail-at-home', splitAbove || real || (hd && !hd.classList.contains('is-panel-moved')));
      flag('detail-shown', split || hd || real);
      viewport.classList.toggle('world-grid-open', Boolean(shown('map-grid-card')));
      viewport.classList.toggle('town-era-open', instruments.some(el => el.classList.contains('map-town-era')));
      viewport.classList.toggle('continent-under', instruments.some(el => el.hasAttribute('data-handoff-under')));
      flag('continent-panel-open', instruments.some(el => el.classList.contains('continent-panel') && !el.hidden));
    };
    const state = new win.MutationObserver(update);

    watch([viewport], records => {
      if (records && !records.some(r => [...r.addedNodes, ...r.removedNodes].some(el => el.matches?.(instrument)))) return;
      state.disconnect();
      instruments = [...viewport.children].filter(el => el.matches(instrument));
      instruments.push(...viewport.querySelectorAll('.continent-panel'));
      for (const el of instruments) state.observe(el, {
        attributes: true, attributeFilter: ['class', 'hidden', 'data-handoff-under', 'data-panel-dock'],
      });
      update();
    }, { childList: true });
  }

  let shared;
  function install(doc = globalThis.document, win = globalThis.window) {
    if (shared) return shared;
    shared = create(doc, win);
    const host = doc.getElementById('map-viewport');
    watchViewport(doc, win, host);
    for (const panel of host.querySelectorAll(':scope > .world-tool-drawer')) {
      const head = panel.querySelector(':scope > .cell-inspector-head, :scope > .explorer-panel-head');
      if (head) shared.attach(panel, {head, home: panel.id === 'underworld-editor' ? 'right' : 'left'});
    }
    const extra = [
      ['editor-toolbar','summary','floating',true], ['render-studio','summary','left'],
      ['world-context-panel','.world-overview-head','left'], ['generated-map-library','.map-browser-summary','left'],
      ['render-preview-stage','.render-preview-stage-head','right',false,true], ['map-measure-panel','.map-measure-copy','bottom'],
      ['keyboard-map-control','summary','right',true], ['flat-world-card','.panel-head','right'], ['world-planet','.panel-head','right',true,true],
      ['map-build-preview','figcaption','right',true,true],
    ];
    for (const [id, selector, home, nativeFold, ambient] of extra) {
      const panel = doc.getElementById(id), head = panel?.querySelector(selector);
      if (head) shared.attach(panel, {head, home, nativeFold, ambient, short: id === 'keyboard-map-control',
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
        if (!host.isConnected) return;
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
  return {STORE, STORE_VERSION, SIZE_PRESETS, clampAxis, clampOffset, readPlaces, writePlaces, dropZone, dropTarget, sheetHeights, position, create, install, controller: () => shared};
}));

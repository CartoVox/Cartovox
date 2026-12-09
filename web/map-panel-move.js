/* Floating map panels the author can move and fold (Delta V11, a tester:
   "when you have an HD region up the ui element blocks the information
   box. the ability to resize and/or move either of these ui elements would
   resolve the issue").

   By default nothing needs moving: the HD region card docks at the top
   right and the inspectors and tool drawers open in the left column
   (world-workspace.css). When an author wants a panel somewhere else, its
   header is the handle: drag it with a mouse, pen or finger and the panel
   follows, kept inside the map. Two small buttons sit in the header before
   the close: a grip that does the same from the keyboard (arrow keys nudge,
   Shift for longer steps, Home or a double-click puts the panel back, like
   the toolbar's grip in map-dock.js) and a fold that shrinks the panel to
   its header. Neither takes Escape: that still belongs to the panel.

   A panel moves by the CSS `translate` property, so the stylesheets keep
   owning where its home is and how tall it is; a full-height drawer slides
   across, a folded one goes anywhere. Where each panel stands and whether
   it is folded are remembered (`cartovox.mapPanels`); a preference reset
   puts every panel back. Below 900px the drawers are bottom sheets and
   nothing moves, though the fold still works.

   The Sculpt column is not one of these panels: from 900px it is docked in
   the stage and the map starts at its edge (sculpt-workspace.css). While it
   is open, a panel whose home is not to its left stays clear of it, and goes
   back where the author left it when the column folds or closes. */
(function attachAtlasMapPanelMove(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapPanelMove = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapPanelMoveModule() {
  'use strict';

  const STORE = 'cartovox.mapPanels';
  const MOVE_QUERY = '(min-width: 900px)';
  const DOCKED_COLUMN = 'editor-toolbar';
  const EDGE = 8;
  const NUDGE = 16;
  // A press that travels less than this is a click on the header.
  const SLOP = 3;
  // What a press on the header leaves alone: its own controls.
  const CONTROLS = 'button, a, input, select, textarea, label, summary, [role="tab"], [contenteditable]';
  const t = key => globalThis.AtlasInterfaceLanguage?.t(key) ?? key;

  /* One axis: the offset that keeps [low, high] (the panel at home, moved
     by `value`) inside [min, max]. A panel longer than the room keeps its
     start edge in view. */
  function clampAxis(value, low, high, min, max) {
    const least = min - low;
    const most = max - high;
    if (most < least) return least;
    return Math.min(Math.max(value, least), most);
  }

  /* The offset {x, y} that keeps a panel whose home is `base` (a rect
     without the offset) inside `bounds`. */
  function clampOffset(offset, base, bounds) {
    const x = Number(offset?.x) || 0;
    const y = Number(offset?.y) || 0;
    return {
      x: Math.round(clampAxis(x, base.left, base.right, bounds.left, bounds.right)),
      y: Math.round(clampAxis(y, base.top, base.bottom, bounds.top, bounds.bottom)),
    };
  }

  /* The remembered places, keeping only well-formed entries. */
  function readPlaces(storage) {
    let saved = null;
    try { saved = JSON.parse(storage?.getItem(STORE) || 'null'); } catch (_error) { saved = null; }
    const places = {};
    if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return places;
    for (const [key, value] of Object.entries(saved)) {
      if (!value || typeof value !== 'object') continue;
      const place = {};
      if (Number.isFinite(value.x) && Number.isFinite(value.y) && (value.x || value.y)) {
        place.x = Math.round(value.x);
        place.y = Math.round(value.y);
      }
      if (value.folded === true) place.folded = true;
      if (Object.keys(place).length) places[key] = place;
    }
    return places;
  }

  function writePlaces(storage, places) {
    try {
      const kept = Object.fromEntries(Object.entries(places)
        .filter(([, place]) => place && (place.folded || place.x || place.y)));
      if (Object.keys(kept).length) storage?.setItem(STORE, JSON.stringify(kept));
      else storage?.removeItem(STORE);
    } catch (_error) { /* private mode: panels still move, just not remembered */ }
  }

  function create(doc = globalThis.document, win = globalThis.window) {
    const panels = new Map();
    let places = readPlaces(win?.localStorage);
    let observer = null;
    let drag = null;

    const movable = () => Boolean(win?.matchMedia?.(MOVE_QUERY)?.matches);

    function button(className, label, tip) {
      const node = doc.createElement('button');
      node.type = 'button';
      node.className = `icon-btn map-panel-control ${className}`;
      node.setAttribute('aria-label', t(label));
      if (tip) node.title = t(tip);
      node.setAttribute('data-i18n-attrs', tip ? 'aria-label title' : 'aria-label');
      return node;
    }

    function offsetOf(entry) {
      return entry.offset || { x: 0, y: 0 };
    }

    function frame(entry) {
      const host = entry.host();
      if (!host) return null;
      const box = host.getBoundingClientRect();
      const rect = entry.panel.getBoundingClientRect();
      const now = offsetOf(entry);
      const base = { left: rect.left - now.x, right: rect.right - now.x, top: rect.top - now.y, bottom: rect.bottom - now.y };
      const bounds = { left: box.left + EDGE, right: box.right - EDGE, top: box.top + EDGE, bottom: box.bottom - EDGE };
      // The docked column is part of the stage: a panel that does not stand
      // to its left (a pinned companion does) is kept beside it, if it fits.
      const column = doc.getElementById?.(DOCKED_COLUMN);
      const docked = column && column !== entry.panel && column.open && column.getClientRects?.().length
        ? column.getBoundingClientRect() : null;
      if (docked && docked.width && base.right > docked.left + 1
          && docked.right + EDGE + (base.right - base.left) <= bounds.right) {
        bounds.left = Math.max(bounds.left, docked.right + EDGE);
      }
      return { base, bounds };
    }

    function paint(entry) {
      const { x, y } = offsetOf(entry);
      const moved = Boolean(x || y);
      entry.panel.style.translate = moved ? `${x}px ${y}px` : '';
      entry.panel.classList.toggle('is-panel-moved', moved);
    }

    /* Put a panel at an offset, inside the map; hidden panels wait for
       their first showing (the observer calls back with a size). The offset
       asked for is kept apart from where the room allowed, so a panel the
       Sculpt column pushed aside returns when the column goes. */
    function place(entry, offset, save = false, reclamp = false) {
      if (!reclamp) entry.wanted = { x: Number(offset?.x) || 0, y: Number(offset?.y) || 0 };
      const visible = entry.panel.getClientRects().length > 0 && movable();
      if (visible) {
        const box = frame(entry);
        entry.offset = box ? clampOffset(offset, box.base, box.bounds) : { x: 0, y: 0 };
      } else {
        entry.offset = { x: Number(offset?.x) || 0, y: Number(offset?.y) || 0 };
      }
      if (!movable()) {
        entry.panel.style.translate = '';
        entry.panel.classList.remove('is-panel-moved');
      } else {
        paint(entry);
      }
      if (save) {
        entry.wanted = { ...entry.offset };
        const kept = places[entry.key] || {};
        if (entry.offset.x || entry.offset.y) { kept.x = entry.offset.x; kept.y = entry.offset.y; } else { delete kept.x; delete kept.y; }
        places[entry.key] = kept;
        writePlaces(win?.localStorage, places);
      }
      entry.onChange?.();
    }

    function raise(entry) {
      for (const other of panels.values()) other.panel.classList.toggle('is-panel-raised', other === entry);
    }

    function setFolded(entry, folded, save = true) {
      entry.panel.classList.toggle('is-panel-folded', folded);
      entry.fold.setAttribute('aria-label', t(folded ? 'Unfold this panel' : 'Fold this panel'));
      entry.fold.setAttribute('aria-expanded', String(!folded));
      if (folded) entry.panel.scrollTop = 0;
      if (save) {
        const kept = places[entry.key] || {};
        if (folded) kept.folded = true; else delete kept.folded;
        places[entry.key] = kept;
        writePlaces(win?.localStorage, places);
      }
      // A folded panel is shorter, so a drawer that only slid across may
      // now stand lower; the observer re-clamps on the new size.
      entry.onChange?.();
    }

    function goHome(entry) {
      place(entry, { x: 0, y: 0 }, true);
    }

    function onPointerDown(entry, event) {
      if (event.button !== 0 || !movable()) return;
      const onGrip = event.target === entry.grip;
      if (!onGrip && event.target.closest?.(CONTROLS)) return;
      event.preventDefault();
      event.stopPropagation();
      drag = { entry, x: event.clientX, y: event.clientY, start: { ...offsetOf(entry) }, moved: false, id: event.pointerId, node: event.currentTarget };
      event.currentTarget.setPointerCapture?.(event.pointerId);
      raise(entry);
    }

    function onPointerMove(event) {
      if (!drag) return;
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < SLOP) return;
      event.stopPropagation();
      if (!drag.moved) {
        drag.moved = true;
        drag.entry.panel.classList.add('is-panel-dragging');
      }
      place(drag.entry, { x: drag.start.x + dx, y: drag.start.y + dy });
    }

    function onPointerUp(event) {
      if (!drag) return;
      const { entry, moved, id, node } = drag;
      drag = null;
      node.releasePointerCapture?.(id);
      entry.panel.classList.remove('is-panel-dragging');
      if (!moved) return;
      event.stopPropagation?.();
      place(entry, offsetOf(entry), true);
      // The press ended on the header; it was a move, not a click on it.
      const swallow = click => { click.stopPropagation(); click.preventDefault(); };
      entry.head.addEventListener('click', swallow, { capture: true, once: true });
      win?.setTimeout?.(() => entry.head.removeEventListener('click', swallow, { capture: true }), 0);
    }

    function onGripKey(entry, event) {
      if (!movable()) return;
      if (event.key === 'Home') {
        event.preventDefault();
        goHome(entry);
        return;
      }
      const steps = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
      const step = steps[event.key];
      if (!step) return;
      event.preventDefault();
      event.stopPropagation();
      const size = event.shiftKey ? NUDGE * 4 : NUDGE;
      const now = offsetOf(entry);
      raise(entry);
      place(entry, { x: now.x + step[0] * size, y: now.y + step[1] * size }, true);
    }

    /* Make `panel` movable by `head`. The grip and fold go just before the
       close control (`before`), or at the end of the header. */
    function attach(panel, options = {}) {
      const key = options.key || panel?.id;
      const head = options.head || null;
      if (!panel || !head || !key || panels.has(key)) return panels.get(key) || null;
      const grip = button('map-panel-grip', 'Move this panel', 'Drag to move; double-click to put it back');
      grip.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown Home');
      const fold = button('map-panel-fold', 'Fold this panel', 'Switch between the panel heading and the full panel.');
      // The planet card's chevron (index.html's sprite): up to fold, down to open.
      const svg = 'http://www.w3.org/2000/svg';
      const icon = doc.createElementNS(svg, 'svg');
      icon.setAttribute('class', 'icon');
      icon.setAttribute('aria-hidden', 'true');
      const use = doc.createElementNS(svg, 'use');
      use.setAttribute('href', '#i-chevron');
      icon.appendChild(use);
      fold.appendChild(icon);
      const before = options.before || head.querySelector('[data-panel-close]');
      if (before?.parentElement) before.before(fold, grip); else head.append(fold, grip);
      head.classList.add('map-panel-handle');
      const entry = {
        key, panel, head, grip, fold, offset: { x: 0, y: 0 },
        host: options.host || (() => doc.getElementById('map-viewport')),
        onChange: options.onChange,
      };
      panels.set(key, entry);
      const saved = places[key] || {};
      setFolded(entry, Boolean(saved.folded), false);
      if (options.place === false) entry.wanted = { x: Number(saved.x) || 0, y: Number(saved.y) || 0 };
      else place(entry, { x: saved.x || 0, y: saved.y || 0 });
      head.addEventListener('pointerdown', event => onPointerDown(entry, event));
      head.addEventListener('pointermove', onPointerMove);
      head.addEventListener('pointerup', onPointerUp);
      head.addEventListener('pointercancel', onPointerUp);
      head.addEventListener('dblclick', event => {
        if (event.target !== grip && event.target.closest?.(CONTROLS)) return;
        event.preventDefault();
        goHome(entry);
      });
      grip.addEventListener('keydown', event => onGripKey(entry, event));
      // The grip is a handle, not a command: a click on it does nothing.
      grip.addEventListener('click', event => event.preventDefault());
      fold.addEventListener('click', event => {
        event.stopPropagation();
        setFolded(entry, !entry.panel.classList.contains('is-panel-folded'));
      });
      observer?.observe(panel);
      return entry;
    }

    /* Re-clamp every panel: the window, a panel or the Sculpt column
       changed size. */
    function sync() {
      for (const entry of panels.values()) place(entry, entry.wanted || offsetOf(entry), false, true);
    }

    function onPreferences() {
      const saved = readPlaces(win?.localStorage);
      if (JSON.stringify(saved) === JSON.stringify(places)) return;
      places = saved;
      for (const entry of panels.values()) {
        const kept = places[entry.key] || {};
        setFolded(entry, Boolean(kept.folded), false);
        place(entry, { x: kept.x || 0, y: kept.y || 0 });
      }
    }

    if (win?.ResizeObserver) {
      observer = new win.ResizeObserver(changes => {
        if (drag) return;
        for (const change of changes) {
          if (change.target.id === DOCKED_COLUMN) { sync(); continue; }
          const entry = [...panels.values()].find(item => item.panel === change.target);
          if (entry) place(entry, entry.wanted || offsetOf(entry), false, true);
        }
      });
      const column = doc.getElementById?.(DOCKED_COLUMN);
      if (column) observer.observe(column);
    }
    win?.addEventListener?.('resize', sync);
    win?.addEventListener?.('atlas:preferences-changed', onPreferences);

    return Object.freeze({ attach, sync, goHome: key => panels.has(key) && goHome(panels.get(key)), panels });
  }

  /* The World map's tool drawers, attached once the page is parsed. The HD
     region card is built later; map-extras.js attaches it itself. */
  let shared = null;
  function install(doc = globalThis.document, win = globalThis.window) {
    if (shared) return shared;
    shared = create(doc, win);
    const host = doc.getElementById('map-viewport');
    for (const panel of host?.querySelectorAll(':scope > .world-tool-drawer') || []) {
      const head = panel.querySelector(':scope > .cell-inspector-head, :scope > .explorer-panel-head');
      // Placed together once all are attached: placed as each was, every
      // panel's handle written in laid the page out again for the next
      // one's box (seventeen layouts as the World workspace loaded).
      if (head) shared.attach(panel, { head, place: false });
    }
    shared.sync();
    return shared;
  }

  function controller() {
    return shared;
  }

  if (typeof document !== 'undefined' && typeof window !== 'undefined' && !(typeof module !== 'undefined' && module.exports)) {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => install(document, window), { once: true });
    } else {
      install(document, window);
    }
  }

  return { STORE, MOVE_QUERY, clampAxis, clampOffset, readPlaces, writePlaces, create, install, controller };
}));

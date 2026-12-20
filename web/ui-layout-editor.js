/* Rearrange the workspace: the author moves the World map's own pieces.

   Started from the fork's F9 layout editor (gibbothicus, cfc64f884), which
   dragged any element anywhere and kept the moves for a developer. Made an
   author's feature here (owner, 19 Dec: "port for everyone"):

   - Only the map's own pieces move: the task strip, the key and readings,
     the view controls and the toolbar. Panels keep their own grips
     (map-panel-move.js) and the toolbar keeps its own rules (map-dock.js).
   - A piece rides along the top or the bottom edge of the map, anywhere
     across it. It is kept as a fraction of the room, so a smaller window
     keeps it on the same side, and it is pushed inward past anything in its
     way, or sent home when there is no room: never off the map, never under
     another piece.
   - The places are the author's, kept in the app preferences
     (`workspace.layout`), so every world opens with them and they outlive a
     restart. The toolbar's place stays in its own record.

   Ways in: F9 on the World map, Settings > Customise, the command palette.
   Done (or Escape, or F9 again) ends the mode; Reset to default layout
   sends every piece home. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorkspaceLayout = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function workspaceLayoutModule() {
  'use strict';

  const GAP = 8;
  const VERSION = 1;
  const PIECES = Object.freeze([
    Object.freeze({ id: 'rail', selector: '#world-task-rail', label: 'Map tasks', bands: Object.freeze(['top']) }),
    Object.freeze({ id: 'readout', selector: '#map-dock-readout', label: 'Map key and readings',
      bands: Object.freeze(['top', 'bottom']) }),
    Object.freeze({ id: 'corner', selector: '#map-viewport .map-dock-corner', label: 'View controls',
      bands: Object.freeze(['top', 'bottom']) }),
  ]);
  const TOOLBAR = Object.freeze({ id: 'toolbar', selector: '#map-dock', label: 'Map toolbar' });
  const STEP = 0.05;

  const clamp01 = value => Math.max(0, Math.min(1, Number(value) || 0));
  const box = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });
  const overlaps = (a, b, gap = 0) => a.left < b.right + gap && a.right + gap > b.left
    && a.top < b.bottom + gap && a.bottom + gap > b.top;

  /* What is kept: for each moved piece, its edge and how far across. A piece
     at home is simply absent. Anything else is dropped. */
  function normalise(value) {
    const source = value && typeof value === 'object' && !Array.isArray(value)
      && value.pieces && typeof value.pieces === 'object' && !Array.isArray(value.pieces) ? value.pieces : {};
    const pieces = {};
    for (const piece of PIECES) {
      const place = source[piece.id];
      if (!place || typeof place !== 'object' || Array.isArray(place)) continue;
      if (!piece.bands.includes(place.band) || !Number.isFinite(place.x)) continue;
      pieces[piece.id] = { band: place.band, x: Math.round(clamp01(place.x) * 10000) / 10000 };
    }
    return Object.keys(pieces).length ? { version: VERSION, pieces } : {};
  }

  /* Where each piece stands. `room` is the map less its margin; each piece
     brings the box the stylesheet gives it (`home`) and, if moved, its
     place; `fixed` are boxes no piece may cover (the toolbar, the folded
     planet card). Pieces at home stay; a moved piece starts on its edge and
     steps inward past whatever it meets. One that cannot fit goes home.
     Returns the offset from home for every piece. */
  function arrange({ room, pieces, fixed = [] }) {
    const taken = fixed.map(item => box(item.left, item.top, item.width, item.height));
    const result = {};
    for (const piece of pieces) {
      if (piece.place) continue;
      result[piece.id] = { dx: 0, dy: 0 };
      taken.push(piece.home);
    }
    for (const piece of pieces) {
      if (!piece.place) continue;
      const { width, height } = piece.home;
      const top = piece.place.band === 'top';
      const left = room.left + clamp01(piece.place.x) * Math.max(0, room.width - width);
      let spot = box(left, top ? room.top : room.bottom - height, width, height);
      for (let step = 0; step < 32; step += 1) {
        const hit = taken.find(item => overlaps(spot, item, GAP - 1));
        if (!hit) break;
        spot = box(left, top ? hit.bottom + GAP : hit.top - GAP - height, width, height);
      }
      const fits = spot.left >= room.left - 0.5 && spot.right <= room.right + 0.5
        && spot.top >= room.top - 0.5 && spot.bottom <= room.bottom + 0.5
        && !taken.some(item => overlaps(spot, item));
      const final = fits ? spot : piece.home;
      result[piece.id] = { dx: Math.round(final.left - piece.home.left), dy: Math.round(final.top - piece.home.top) };
      taken.push(final);
    }
    return result;
  }

  /* A piece's place from where it stands now: the edge it is nearer and how
     far across the room it is. */
  function placeOf(rect, room, bands) {
    const middle = rect.top + rect.height / 2;
    const band = bands.length === 1 ? bands[0] : (middle < room.top + room.height / 2 ? 'top' : 'bottom');
    const span = Math.max(1, room.width - rect.width);
    return { band, x: Math.round(clamp01((rect.left - room.left) / span) * 10000) / 10000 };
  }

  function create(doc = globalThis.document, win = globalThis.window) {
    const t = (key, values = {}) => win.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match);
    const applied = new Map();
    let editing = false;
    let overlay = null;
    let bar = null;
    let status = null;
    let drag = null;
    let frame = 0;
    let opener = null;
    let preview = null;

    const preferences = () => win.atlasAppSettings || null;
    const saved = () => normalise(preferences()?.get?.()?.workspace?.layout);
    function save(layout) {
      preferences()?.set?.({ workspace: { layout: normalise(layout) } });
    }
    const dockApi = () => win.AtlasMapDock?.instance || null;
    const node = piece => doc.querySelector(piece.selector);
    const shown = element => {
      if (!element || element.hidden) return null;
      const rect = element.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0 ? rect : null;
    };
    const studioOpen = () => Boolean(doc.getElementById('tab-studio')?.classList.contains('active'));

    function homeOf(element) {
      const rect = element.getBoundingClientRect();
      const offset = applied.get(element) || { dx: 0, dy: 0 };
      return box(rect.left - offset.dx, rect.top - offset.dy, rect.width, rect.height);
    }
    function offset(element, dx, dy) {
      const was = applied.get(element);
      if ((was?.dx || 0) === dx && (was?.dy || 0) === dy) return false;
      if (dx || dy) {
        element.style.translate = `${dx}px ${dy}px`;
        applied.set(element, { dx, dy });
      } else {
        element.style.removeProperty('translate');
        applied.delete(element);
      }
      return true;
    }
    function room() {
      const rect = shown(doc.getElementById('map-viewport'));
      if (!rect || win.innerWidth <= 620) return null;
      return box(rect.left + GAP, rect.top + GAP, rect.width - 2 * GAP, rect.height - 2 * GAP);
    }
    function toolbarBox() {
      const dock = doc.getElementById('map-dock');
      const rect = shown(dock);
      if (!rect) return null;
      const grip = shown(dock.querySelector('.map-dock-grip'));
      const top = grip ? Math.min(rect.top, grip.top) : rect.top;
      return box(rect.left, top, rect.width, rect.bottom - top);
    }
    function fixedBoxes() {
      const out = [];
      const toolbar = toolbarBox();
      if (toolbar) out.push(toolbar);
      const planet = doc.getElementById('world-planet');
      const pill = planet?.classList.contains('is-folded') ? shown(planet) : null;
      if (pill) out.push(pill);
      const resolution = shown(doc.getElementById('map-dock-resolution'));
      if (resolution) out.push(resolution);
      return out;
    }

    function layout() {
      frame = 0;
      const area = room();
      if (!area) {
        if (editing) placeHandles();
        return;
      }
      const places = { ...(saved().pieces || {}), ...(preview || {}) };
      const items = [];
      for (const piece of PIECES) {
        const element = node(piece);
        if (!element || !shown(element)) continue;
        items.push({ id: piece.id, element, home: homeOf(element), place: places[piece.id] || null });
      }
      const result = arrange({ room: area, pieces: items, fixed: fixedBoxes() });
      let changed = false;
      for (const item of items) {
        changed = offset(item.element, result[item.id].dx, result[item.id].dy) || changed;
      }
      doc.body?.classList.toggle('has-arranged-workspace', applied.size > 0);
      if (changed) win.AtlasMapPanelMove?.controller?.()?.sync?.();
      if (editing) placeHandles();
    }
    function queue() {
      if (frame) return;
      frame = (win.requestAnimationFrame || (fn => win.setTimeout(fn, 16)))(layout);
    }
    /* The toolbar keeps clear of the readout and the corner where they now
       stand; then the pieces settle around it once more. */
    function settle() {
      dockApi()?.resize?.();
      layout();
    }

    /* ------------------------------------------------------- the mode */
    function say(text) {
      if (status) status.textContent = text;
    }
    function pieceLabel(id) {
      const piece = id === TOOLBAR.id ? TOOLBAR : PIECES.find(item => item.id === id);
      return t(piece.label);
    }
    function build() {
      overlay = doc.createElement('div');
      overlay.id = 'workspace-arrange';
      overlay.className = 'workspace-arrange';
      overlay.setAttribute('role', 'dialog');
      overlay.setAttribute('aria-modal', 'true');
      overlay.setAttribute('aria-labelledby', 'workspace-arrange-title');
      overlay.setAttribute('aria-describedby', 'workspace-arrange-hint');
      bar = doc.createElement('div');
      bar.className = 'workspace-arrange-bar';
      const title = doc.createElement('strong');
      title.id = 'workspace-arrange-title';
      const hint = doc.createElement('p');
      hint.id = 'workspace-arrange-hint';
      const actions = doc.createElement('div');
      actions.className = 'workspace-arrange-actions';
      const reset = doc.createElement('button');
      reset.type = 'button';
      reset.className = 'btn btn-ghost btn-sm';
      reset.dataset.arrangeReset = '';
      const done = doc.createElement('button');
      done.type = 'button';
      done.className = 'btn btn-primary btn-sm';
      done.dataset.arrangeDone = '';
      done.setAttribute('aria-keyshortcuts', 'Escape F9');
      actions.append(reset, done);
      status = doc.createElement('span');
      status.className = 'sr-only';
      status.setAttribute('role', 'status');
      bar.append(title, hint, actions, status);
      overlay.append(bar);
      for (const piece of [...PIECES, TOOLBAR]) {
        const handle = doc.createElement('button');
        handle.type = 'button';
        handle.className = 'workspace-arrange-piece';
        handle.dataset.arrangePiece = piece.id;
        handle.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown Home');
        const name = doc.createElement('span');
        name.className = 'workspace-arrange-name';
        handle.append(name);
        overlay.append(handle);
      }
      words();
      reset.addEventListener('click', () => resetLayout());
      done.addEventListener('click', () => stop());
      overlay.addEventListener('pointerdown', onPointerDown);
      overlay.addEventListener('pointermove', onPointerMove);
      overlay.addEventListener('pointerup', onPointerUp);
      overlay.addEventListener('pointercancel', onPointerUp);
      overlay.addEventListener('keydown', onHandleKey);
      // Nothing under the mode answers while it is on: no pan, no wheel zoom,
      // no menu.
      overlay.addEventListener('wheel', event => event.preventDefault(), { passive: false });
      overlay.addEventListener('contextmenu', event => event.preventDefault());
      doc.body.append(overlay);
    }
    function words() {
      if (!overlay) return;
      overlay.querySelector('#workspace-arrange-title').textContent = t('Rearrange the workspace');
      overlay.querySelector('#workspace-arrange-hint').textContent = t(
        'Drag a piece along the top or bottom of the map. Panels move by their own grips.');
      overlay.querySelector('[data-arrange-reset]').textContent = t('Reset to default layout');
      overlay.querySelector('[data-arrange-done]').textContent = t('Done');
      for (const handle of overlay.querySelectorAll('[data-arrange-piece]')) {
        const name = pieceLabel(handle.dataset.arrangePiece);
        handle.querySelector('.workspace-arrange-name').textContent = name;
        handle.setAttribute('aria-label', t('Move {name}. Arrow keys move it, Home sends it home.', { name }));
      }
    }
    function targetOf(id) {
      if (id === TOOLBAR.id) {
        const dock = doc.getElementById('map-dock');
        return dock && !dock.hidden && win.AtlasMapDock?.instance?.arrange ? dock : null;
      }
      const piece = PIECES.find(item => item.id === id);
      return piece ? node(piece) : null;
    }
    /* The yellow name sits outside the piece so it never covers the
       piece's content. Prefer above; at the screen edge, flip to the map
       side and keep the tag on screen. */
    function placeNameTag(handle, rect, area) {
      const name = handle.querySelector('.workspace-arrange-name');
      if (!name) return;
      name.style.left = '0px';
      name.style.top = '0px';
      const tagWidth = name.offsetWidth;
      const tagHeight = name.offsetHeight;
      const gap = 4;
      const pad = 4;
      const viewRight = win.innerWidth - pad;
      const viewBottom = win.innerHeight - pad;
      const mapTop = area ? area.top : pad;
      const mapBottom = area ? area.bottom : viewBottom;
      const fits = box => box.left >= pad && box.top >= pad
        && box.right <= viewRight && box.bottom <= viewBottom
        && !overlaps(box, rect);
      const candidates = [
        box(rect.left, rect.top - tagHeight - gap, tagWidth, tagHeight),
        box(rect.left, rect.bottom + gap, tagWidth, tagHeight),
        box(rect.right + gap, rect.top, tagWidth, tagHeight),
        box(rect.left - tagWidth - gap, rect.top, tagWidth, tagHeight),
        box(rect.left, Math.max(mapTop, rect.bottom + gap), tagWidth, tagHeight),
        box(rect.left, Math.min(mapBottom, rect.top) - tagHeight - gap, tagWidth, tagHeight),
      ];
      let chosen = candidates.find(fits);
      if (!chosen) {
        const fallback = candidates[rect.top - tagHeight - gap < pad ? 1 : 0];
        const left = Math.max(pad, Math.min(viewRight - tagWidth, fallback.left));
        const top = Math.max(pad, Math.min(viewBottom - tagHeight, fallback.top));
        chosen = box(left, top, tagWidth, tagHeight);
        if (overlaps(chosen, rect)) {
          chosen = box(left, rect.bottom + gap, tagWidth, tagHeight);
          if (chosen.bottom > viewBottom) {
            chosen = box(left, Math.max(pad, rect.top - tagHeight - gap), tagWidth, tagHeight);
          }
        }
      } else {
        const left = Math.max(pad, Math.min(viewRight - tagWidth, chosen.left));
        chosen = box(left, chosen.top, tagWidth, tagHeight);
        if (!fits(chosen)) chosen = candidates.find(fits) || chosen;
      }
      name.style.left = `${Math.round(chosen.left - rect.left)}px`;
      name.style.top = `${Math.round(chosen.top - rect.top)}px`;
    }
    function placeHandles() {
      if (!overlay) return;
      const area = room();
      const lowest = { top: area ? area.top : 0, bottom: area ? area.bottom : win.innerHeight };
      for (const handle of overlay.querySelectorAll('[data-arrange-piece]')) {
        const id = handle.dataset.arrangePiece;
        const rect = id === TOOLBAR.id ? toolbarBox() : shown(targetOf(id));
        handle.hidden = !rect || !targetOf(id);
        if (handle.hidden) continue;
        handle.style.left = `${Math.round(rect.left)}px`;
        handle.style.top = `${Math.round(rect.top)}px`;
        handle.style.width = `${Math.round(rect.width)}px`;
        handle.style.height = `${Math.round(rect.height)}px`;
        placeNameTag(handle, rect, area);
        if (area) {
          if (rect.top + rect.height / 2 < area.top + area.height / 2) lowest.top = Math.max(lowest.top, rect.bottom);
          else lowest.bottom = Math.min(lowest.bottom, rect.top);
        }
      }
      // The bar stands in the open middle of the map, between the pieces
      // along the top and those along the bottom.
      const height = bar.offsetHeight;
      const width = bar.offsetWidth;
      const left = area ? area.left + area.width / 2 - width / 2 : win.innerWidth / 2 - width / 2;
      const top = (lowest.top + lowest.bottom) / 2 - height / 2;
      bar.style.left = `${Math.round(Math.max(GAP, left))}px`;
      bar.style.top = `${Math.round(Math.max(GAP, Math.min(win.innerHeight - height - GAP, top)))}px`;
    }

    function onPointerDown(event) {
      const handle = event.target.closest?.('[data-arrange-piece]');
      if (event.target.closest?.('.workspace-arrange-bar')) return;
      event.preventDefault();
      if (!handle || event.button !== 0) return;
      const id = handle.dataset.arrangePiece;
      const target = targetOf(id);
      const rect = id === TOOLBAR.id ? toolbarBox() : shown(target);
      if (!target || !rect) return;
      if (id === TOOLBAR.id && !dockApi()?.arrange?.begin(event.clientX, event.clientY)) return;
      handle.setPointerCapture?.(event.pointerId);
      handle.focus({ preventScroll: true });
      drag = { id, handle, x: event.clientX, y: event.clientY, rect, moved: false, pointer: event.pointerId };
      overlay.classList.add('is-dragging');
      handle.classList.add('is-dragging');
    }
    function onPointerMove(event) {
      if (!drag) return;
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 3) return;
      drag.moved = true;
      if (drag.id === TOOLBAR.id) {
        dockApi()?.arrange?.move(event.clientX, event.clientY);
        layout();
        return;
      }
      const area = room();
      if (!area) return;
      const piece = PIECES.find(item => item.id === drag.id);
      const rect = box(drag.rect.left + dx, drag.rect.top + dy, drag.rect.width, drag.rect.height);
      preview = { [piece.id]: placeOf(rect, area, piece.bands) };
      layout();
    }
    function onPointerUp() {
      if (!drag) return;
      const { id, handle, moved, pointer } = drag;
      drag = null;
      handle.releasePointerCapture?.(pointer);
      overlay.classList.remove('is-dragging');
      handle.classList.remove('is-dragging');
      if (id === TOOLBAR.id) {
        dockApi()?.arrange?.end();
      } else if (moved && preview) {
        const next = saved();
        save({ pieces: { ...(next.pieces || {}), ...preview } });
      }
      preview = null;
      settle();
      if (moved) say(t('{name} moved.', { name: pieceLabel(id) }));
    }
    function onHandleKey(event) {
      const handle = event.target.closest?.('[data-arrange-piece]');
      if (!handle || event.ctrlKey || event.metaKey || event.altKey) return;
      const id = handle.dataset.arrangePiece;
      if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home'].includes(event.key)) return;
      event.preventDefault();
      event.stopPropagation();
      if (id === TOOLBAR.id) {
        if (event.key === 'Home') dockApi()?.goHome?.();
        else dockApi()?.arrange?.nudge(event.key, event.shiftKey);
        settle();
        return;
      }
      const piece = PIECES.find(item => item.id === id);
      const area = room();
      const rect = shown(node(piece));
      if (!area || !rect) return;
      const next = saved();
      const pieces = { ...(next.pieces || {}) };
      if (event.key === 'Home') delete pieces[id];
      else {
        const place = pieces[id] || placeOf(rect, area, piece.bands);
        const step = event.shiftKey ? STEP * 5 : STEP;
        if (event.key === 'ArrowLeft') place.x = clamp01(place.x - step);
        if (event.key === 'ArrowRight') place.x = clamp01(place.x + step);
        if (event.key === 'ArrowUp' && piece.bands.includes('top')) place.band = 'top';
        if (event.key === 'ArrowDown' && piece.bands.includes('bottom')) place.band = 'bottom';
        pieces[id] = place;
      }
      save({ pieces });
      settle();
      say(event.key === 'Home' ? t('{name} is back in its default place.', { name: pieceLabel(id) })
        : t('{name} moved.', { name: pieceLabel(id) }));
    }

    function waitForMap() {
      return new Promise(resolve => {
        let tries = 0;
        const look = () => {
          if (room() && studioOpen()) { resolve(true); return; }
          tries += 1;
          if (tries > 90) { resolve(false); return; }
          (win.requestAnimationFrame || (fn => win.setTimeout(fn, 16)))(look);
        };
        look();
      });
    }
    function worldOpen() {
      try { return typeof state !== 'undefined' && Boolean(state.activeWorldId); } // eslint-disable-line no-undef
      catch (_error) { return false; }
    }

    /* Resolves true once the mode is on; false, with the reason said in
       `reason`, when there is no map to arrange. */
    async function start() {
      if (editing) return true;
      if (!studioOpen() || !room()) {
        if (!worldOpen() || typeof win.switchTab !== 'function') {
          api.reason = t('Open a world to rearrange its map workspace.');
          return false;
        }
        win.switchTab('studio');
        if (!await waitForMap()) {
          api.reason = t('Open a world to rearrange its map workspace.');
          return false;
        }
      }
      api.reason = '';
      opener = doc.activeElement;
      editing = true;
      if (!overlay) build();
      overlay.hidden = false;
      doc.body.classList.add('is-arranging-workspace');
      layout();
      placeHandles();
      overlay.querySelector('[data-arrange-piece]:not([hidden])')?.focus({ preventScroll: true });
      say(t('Rearranging the workspace. Drag a piece, then choose Done.'));
      return true;
    }
    function stop() {
      if (!editing) return;
      if (drag) onPointerUp();
      editing = false;
      overlay.hidden = true;
      doc.body.classList.remove('is-arranging-workspace');
      settle();
      if (opener?.isConnected && opener.focus) opener.focus({ preventScroll: true });
      opener = null;
    }
    function resetLayout() {
      save({});
      dockApi()?.goHome?.();
      settle();
      say(t('Default layout restored.'));
    }

    function onKey(event) {
      if (event.key === 'F9' && !event.ctrlKey && !event.altKey && !event.metaKey && !event.shiftKey) {
        const target = event.target;
        if (target?.closest?.('input, textarea, select, [contenteditable="true"]') || target?.isContentEditable) return;
        if (!editing && !studioOpen()) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        if (editing) stop();
        else start();
        return;
      }
      if (editing && event.key === 'Escape') {
        event.preventDefault();
        event.stopImmediatePropagation();
        stop();
      }
    }

    const api = {
      start, stop, reset: resetLayout, layout: queue, reason: '',
      ready: () => Boolean((studioOpen() && room()) || (worldOpen() && typeof win.switchTab === 'function')),
      editing: () => editing,
      init() {
        doc.addEventListener('keydown', onKey, true);
        win.addEventListener('resize', queue);
        win.addEventListener('atlas:preferences-changed', queue);
        win.addEventListener('atlas:interface-language-changed', () => { words(); queue(); });
        if (win.ResizeObserver) {
          const watch = new win.ResizeObserver(queue);
          for (const selector of ['#map-viewport', '#map-dock', ...PIECES.map(piece => piece.selector)]) {
            const element = doc.querySelector(selector);
            if (element) watch.observe(element);
          }
        }
        if (win.MutationObserver) {
          const watch = new win.MutationObserver(queue);
          const planet = doc.getElementById('world-planet');
          if (planet) watch.observe(planet, { attributes: true, attributeFilter: ['class', 'hidden'] });
          const dock = doc.getElementById('map-dock');
          if (dock) watch.observe(dock, { attributes: true, attributeFilter: ['style', 'hidden'] });
        }
        queue();
      },
    };
    return api;
  }

  let instance = null;
  function install(doc = globalThis.document, win = globalThis.window) {
    if (instance || !doc?.getElementById?.('map-viewport')) return instance;
    instance = create(doc, win);
    instance.init();
    return instance;
  }
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => install(), { once: true });
    else install();
  }

  return {
    PIECES, VERSION, normalise, arrange, placeOf, create, install,
    start: () => instance?.start() ?? Promise.resolve(false),
    stop: () => instance?.stop(),
    reset: () => instance?.reset(),
    reason: () => instance?.reason || '',
    ready: () => Boolean(instance?.ready()),
    editing: () => Boolean(instance?.editing()),
  };
}));

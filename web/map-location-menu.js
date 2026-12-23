/* One location menu for the World map and the closer map drawn over it. */
(function (root) {
  'use strict';
  const t = key => root.AtlasInterfaceLanguage?.t(key) ?? key;

  function mount({doc, win, state, viewport, listen, mapPoint, currentMapIsInspectable, openCity, switchTab}) {
    if (!viewport) return;
    let menu, opener, pendingPress;
    const local = () => win.AtlasContinentMaps?.instance;
    function close(restore = false) {
      menu?.remove();
      menu = null;
      pendingPress = null;
      if (restore) opener?.focus({preventScroll: true});
    }
    async function simulate(point, world = state.activeWorldId, current = local()?.current()) {
      if (!world || !Number.isFinite(point?.lat) || !Number.isFinite(point?.lon)) return;
      if (world !== state.activeWorldId) { close(); return; }
      // An open continent map lends its finer ground, by number.
      const regParam = Number.isInteger(current?.number) ? `&region=${current.number}` : '';
      const href = `/empire-sim.html?world=${encodeURIComponent(world)}&lat=${point.lat.toFixed(4)}&lon=${point.lon.toFixed(4)}&span_km=${current?.region ? 500 : 800}&offscreen=2${regParam}`;
      if (openCity && await openCity(href)) {
        close();
        return;
      }
      const opened = win.open(href, '_blank', 'noopener');
      if (!opened) win.location.assign(href);
      close();
    }
    function simulateHere() {
      const inspector = doc.getElementById('cell-inspector');
      if (state.reportPlace && inspector && !inspector.classList.contains('hidden')) {
        return simulate({ lat: state.reportPlace.latitude, lon: state.reportPlace.longitude });
      }
      const maps = local();
      const target = maps?.isOpen() ? doc.getElementById('continent-canvas') : viewport;
      const box = target.getBoundingClientRect();
      const clientX = box.left + box.width / 2, clientY = box.top + box.height / 2;
      return simulate(maps?.isOpen() ? maps.placeAt(clientX, clientY) : mapPoint({ clientX, clientY }));
    }
    function show(point, at, focus) {
      close();
      if (!state.activeWorldId || !point || !Number.isFinite(point.lat) || !Number.isFinite(point.lon)) return;
      const world = state.activeWorldId;
      const revision = state.activeWorldData?.active_revision || 'legacy';
      const current = local()?.current();
      const region = current?.region ? current.region + ':' + current.level : null;
      const pin = {id: 'edit_town_' + win.AtlasSculptPreview.newEditId().slice(5), name: t('Town'), kind: 'Town',
        town_site: true, lat: point.lat, lon: point.lon};
      let saved = false;
      opener = focus;
      const panel = doc.createElement('div');
      menu = panel;
      panel.className = 'map-location-menu';
      panel.setAttribute('role', 'menu');
      panel.addEventListener('keydown', event => {
        if (event.key === 'Escape') {
          event.preventDefault();
          event.stopPropagation();
          close(true);
          return;
        }
        const items = [...panel.children];
        const at = items.indexOf(event.target);
        const next = {ArrowUp: at - 1, ArrowDown: at + 1, Home: 0, End: items.length - 1}[event.key];
        if (next == null) return;
        event.preventDefault();
        event.stopPropagation();
        items[(next + items.length) % items.length].focus({preventScroll: true});
      });
      const action = doc.createElement('button');
      action.type = 'button';
      action.setAttribute('role', 'menuitem');
      action.dataset.i18n = 'New location here';
      action.dataset.tip = 'Create a place at this point and open its editor.';
      action.textContent = t(action.dataset.i18n);
      panel.append(action);
      const empireAction = doc.createElement('button');
      empireAction.type = 'button';
      empireAction.setAttribute('role', 'menuitem');
      empireAction.dataset.i18n = 'Grow empires here';
      empireAction.dataset.tip = 'Open the Empire Builder on the ground around this point.';
      empireAction.textContent = t(empireAction.dataset.i18n);
      empireAction.onclick = () => simulate(point, world, current);
      panel.append(empireAction);
      if (switchTab) {
        const trade = doc.createElement('button');
        trade.type = 'button';
        trade.setAttribute('role', 'menuitem');
        trade.dataset.i18n = 'Grow trade from here';
        trade.dataset.tip = 'Open the Chronicle to grow a trade network from this point.';
        trade.textContent = t(trade.dataset.i18n);
        trade.onclick = async () => {
          close();
          if (world !== state.activeWorldId) return;
          state.tradeFocus = {world, point: [point.lon, point.lat],
            region: region ? [current.region, current.level] : null,
            continent: current && !region ? current.number : null};
          await switchTab('chronicle');
          if (world === state.activeWorldId) doc.getElementById('chronicle-context-run')?.click();
        };
        panel.append(trade);
      }
      (doc.fullscreenElement || doc.body).append(panel);
      const bounds = panel.getBoundingClientRect();
      panel.style.left = Math.max(0, Math.min(at.x, win.innerWidth - bounds.width)) + 'px';
      panel.style.top = Math.max(0, Math.min(at.y, win.innerHeight - bounds.height)) + 'px';
      action.focus({preventScroll: true});
      action.onclick = async () => {
        if (world !== state.activeWorldId) { close(); return; }
        action.disabled = true;
        try {
          if (!saved) {
            const response = await win.fetch(`/api/worlds/${encodeURIComponent(world)}/story-pins`, {
              method: 'PATCH', headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({active_revision: revision, pin}),
            });
            const body = await response.json();
            if (!response.ok) throw new Error(win.AtlasInterfaceLanguage?.say?.(body.i18n?.error) || body.error);
            saved = true;
            if (world === win.mapEditor?.currentWorldId) win.mapEditor.acceptSavedPin(body);
            doc.dispatchEvent(new win.CustomEvent('cartovox:city-saved', {detail: {worldId: world, placeId: pin.id}}));
          }
          if (menu !== panel || world !== state.activeWorldId) return;
          if (await openCity(win.AtlasPlaceActions.cityHref(pin, world, region))) close();
        } catch (error) {
          win.AtlasInteractionState?.notify(doc, {kind: 'failed', title: t('New location here'), detail: error.message});
        } finally { action.disabled = false; }
      };
    }
    function pointer(event) {
      const maps = local();
      const point = maps?.isOpen() ? maps.placeAt(event.clientX, event.clientY)
        : currentMapIsInspectable() && mapPoint(event);
      if (!point) return;
      event.preventDefault();
      const args = [point, {x: event.clientX, y: event.clientY}, maps?.isOpen() ? doc.getElementById('continent-canvas') : viewport];
      // Chromium sends contextmenu on press, WebKit can send it on release.
      if (state.isPanning && state.panButton === 2) pendingPress = args;
      else show(...args);
    }
    function released(dragged) {
      const args = pendingPress;
      pendingPress = null;
      if (!dragged && args) show(...args);
    }
    listen(viewport, 'keydown', event => {
      if (event.target !== viewport && event.target.id !== 'continent-canvas') return;
      if (event.key !== 'ContextMenu' && !(event.key === 'F10' && event.shiftKey)) return;
      const box = event.target.getBoundingClientRect();
      event.preventDefault();
      pointer({clientX: box.left + box.width / 2, clientY: box.top + box.height / 2, preventDefault() {}});
    });
    listen(doc, 'pointerdown', event => { if (menu && !menu.contains(event.target)) close(); }, true);
    listen(doc, 'focusin', event => { if (menu && !menu.contains(event.target)) close(); });
    listen(win, 'resize', () => close());
    const action = doc.getElementById('btn-cell-simulate');
    if (action) listen(action, 'click', simulateHere);
    const controller = {show, pointer, released, close, simulateHere};
    root.AtlasMapLocationMenu.instance = controller;
    return controller;
  }
  root.AtlasMapLocationMenu = {mount};
})(globalThis);

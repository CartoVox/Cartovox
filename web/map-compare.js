/*
 * CartoVox map compare: two World map views either side of a divider.
 *
 * As the swipe of a GIS viewer, and as the continent viewer's Compare: the
 * map shown stays where it is, and a second view of the same world, drawn
 * in the same projection, is laid over it and cut at the divider. Moving the
 * divider (the slider on the map) shows more of one or the other, so a
 * reader can hold rainfall against biomes, or temperature against snow,
 * place by place. Only plain world-map drawings take part: a figure with
 * its own axes or an atlas sheet would not line up cell for cell.
 */
(function attachAtlasMapCompare(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapCompare = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapCompareModule() {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* The views that can be laid over one another: plain drawings of the
     world's grid in the shared projection. */
  function comparable(views, activeId) {
    return (views || []).filter(view => view?.available && view.url && view.id !== activeId
      && view.layout === 'world-map');
  }

  function create(context = {}) {
    const doc = context.document || globalThis.document;
    const appState = context.appState || (() => globalThis.AtlasHelpers?.appState?.() || {});
    const node = id => doc?.getElementById?.(id) || null;
    const listeners = [];
    let compared = '';

    function listen(target, type, handler) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler);
      listeners.push(() => target.removeEventListener(type, handler));
    }

    /* The overlay takes the shown picture's box in the map's stage, which
       the zoom scales, so it follows every zoom and pan with it. */
    function fit() {
      const overlay = node('map-compare-overlay');
      const image = node('active-map-img');
      if (!overlay || !image || overlay.hidden) return;
      // Letterboxed as the picture is, so the two drawings meet cell for cell.
      const style = globalThis.getComputedStyle?.(image);
      Object.assign(overlay.style, {
        left: `${image.offsetLeft}px`, top: `${image.offsetTop}px`,
        width: `${image.offsetWidth}px`, height: `${image.offsetHeight}px`,
        objectFit: style?.objectFit || 'contain', objectPosition: style?.objectPosition || '50% 50%',
      });
    }

    function split() {
      const overlay = node('map-compare-overlay');
      const value = Number(node('map-compare-split')?.value || 50);
      // The compared view fills the map left of the divider.
      if (overlay) overlay.style.clipPath = `inset(0 ${100 - value}% 0 0)`;
    }

    function close() {
      compared = '';
      const overlay = node('map-compare-overlay');
      if (overlay) { overlay.hidden = true; overlay.removeAttribute('src'); }
      const chip = node('map-compare-chip');
      if (chip) chip.hidden = true;
      const select = node('map-compare-select');
      if (select) select.value = '';
    }

    function show(viewId) {
      const state = appState();
      const view = comparable(state.mapCatalog, state.activeLayer).find(row => row.id === viewId);
      const active = (state.mapCatalog || []).find(row => row.id === state.activeLayer);
      if (!view || active?.layout !== 'world-map') {
        close();
        return;
      }
      compared = view.id;
      const overlay = node('map-compare-overlay');
      if (overlay) {
        overlay.alt = t('{map} compared with the map shown', { map: t(view.title) });
        overlay.src = view.url;
        overlay.hidden = false;
      }
      const label = node('map-compare-left');
      if (label) label.textContent = t(view.title);
      const right = node('map-compare-right');
      if (right) right.textContent = t(active.title);
      const chip = node('map-compare-chip');
      if (chip) chip.hidden = false;
      fit();
      split();
    }

    /* The picker lists what can be compared with the map now shown; a
       view that cannot is closed rather than left misaligned. */
    function sync() {
      const state = appState();
      const select = node('map-compare-select');
      const active = (state.mapCatalog || []).find(row => row.id === state.activeLayer);
      const choices = active?.layout === 'world-map' ? comparable(state.mapCatalog, state.activeLayer) : [];
      const row = node('map-compare-row');
      if (row) row.hidden = !choices.length;
      if (select) {
        const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]));
        select.innerHTML = `<option value="">${escape(t('Choose a map'))}</option>${choices.map(view => `
          <option value="${escape(view.id)}"${view.id === compared ? ' selected' : ''}>${escape(t(view.title))}</option>`).join('')}`;
      }
      if (compared && !choices.some(view => view.id === compared)) close();
      else if (compared) show(compared);
    }

    function init() {
      listen(node('map-compare-select'), 'change', event => {
        if (event.target.value) show(event.target.value);
        else close();
      });
      listen(node('map-compare-split'), 'input', split);
      listen(node('map-compare-close'), 'click', close);
      listen(node('active-map-img'), 'load', sync);
      listen(node('map-compare-overlay'), 'load', fit);
      listen(doc, 'cartovox:map-moved', fit);
      listen(globalThis, 'resize', fit);
      sync();
      return controller;
    }

    function dispose() {
      for (const remove of listeners.splice(0)) remove();
      close();
    }

    const controller = { init, dispose, sync, show, close, compared: () => compared };
    return controller;
  }

  // The World workspace loads this with its other tools; it wires itself to
  // the page it finds.
  if (typeof document !== 'undefined' && document.getElementById?.('map-compare-select')) {
    globalThis.AtlasMapCompareController = create().init();
  }

  return { create, comparable };
}));

/*
 * CartoVox map compare: the Maps list's "Compare with" picker.
 *
 * The World map compares two of its views in one place, Split view
 * (map-extras.js): the map shown on one side of a divider and a second view
 * of the same world on the other, or stacked over it. This picker is a way
 * into it from the Maps list: choosing a map opens Split view with that map
 * as the second view. Delta V16 briefly had a second divider of its own
 * here, laid over the map beside Split view's; one feature has one divider.
 * Only plain world-map drawings are offered: a figure with its own axes or
 * an atlas sheet would not line up cell for cell.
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

  /* The views that can be compared with the map shown: plain drawings of
     the world's grid in the shared projection. */
  function comparable(views, activeId) {
    return (views || []).filter(view => view?.available && view.url && view.id !== activeId
      && view.layout === 'world-map');
  }

  function create(context = {}) {
    const doc = context.document || globalThis.document;
    const appState = context.appState || (() => globalThis.AtlasHelpers?.appState?.() || {});
    // Split view's own door (map-extras.js), resolved on use: it loads
    // with the World workspace, as this does.
    const openSplit = context.openSplit
      || (viewId => globalThis.AtlasMapExtras?.instance?.showSplit?.(viewId));
    const node = id => doc?.getElementById?.(id) || null;
    const listeners = [];

    function listen(target, type, handler) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler);
      listeners.push(() => target.removeEventListener(type, handler));
    }

    /* Opens Split view on the chosen map; the picker goes back to its
       prompt, since Split view's own picker now holds the choice. */
    function show(viewId) {
      const state = appState();
      const active = (state.mapCatalog || []).find(row => row.id === state.activeLayer);
      const view = comparable(state.mapCatalog, state.activeLayer).find(row => row.id === viewId);
      const select = node('map-compare-select');
      if (select) select.value = '';
      if (!view || active?.layout !== 'world-map') return false;
      openSplit(view.id);
      return true;
    }

    /* The picker lists what can be compared with the map now shown. */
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
          <option value="${escape(view.id)}">${escape(t(view.title))}</option>`).join('')}`;
      }
    }

    function init() {
      listen(node('map-compare-select'), 'change', event => {
        if (event.target.value) show(event.target.value);
      });
      listen(node('active-map-img'), 'load', sync);
      sync();
      return controller;
    }

    function dispose() {
      for (const remove of listeners.splice(0)) remove();
    }

    const controller = { init, dispose, sync, show };
    return controller;
  }

  // The World workspace loads this with its other tools; it wires itself to
  // the page it finds.
  if (typeof document !== 'undefined' && document.getElementById?.('map-compare-select')) {
    globalThis.AtlasMapCompareController = create().init();
  }

  return { create, comparable };
}));

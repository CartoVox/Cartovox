/* A legend-bearing sheet has a different frame from its geographic source. */
(function attach(root, factory) {
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapKeyView = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function id(state, view) { return `${state.activeWorldId || 'preview'}:${view?.id || ''}`; }
  function enabled(state, view) { return Boolean(view && state.mapKeyViews?.[id(state, view)]); }
  function set(state, view, value) {
    if (!view) return;
    if (!state.mapKeyViews) state.mapKeyViews = {};
    if (value) state.mapKeyViews[id(state, view)] = true;
    else delete state.mapKeyViews[id(state, view)];
  }
  function display(state, view) {
    if (!view || !enabled(state, view)) return view;
    return { ...view, key_mode: true, source_view: view,
      // Drawn for this look only, never saved: said in the reader's language.
      title: t('{map} · Key', { map: t(view.title) }), layout: 'legend-sheet', framed: true,
      inspectable: false, turnable: false, geo_frame: null, interaction_points: [],
      resolution: { ...view.resolution, tiles: null },
    };
  }
  function url(value, origin, keyed) {
    if (!value || !keyed) return value;
    const result = new URL(value, origin);
    result.searchParams.set('key', '1');
    return `${result.pathname}${result.search}`;
  }
  return { enabled, set, display, url };
}));

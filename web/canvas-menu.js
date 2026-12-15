(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxCanvasMenu = api;
})(globalThis, function() {
  'use strict';
  function items(adapter, hit) {
    const rows = adapter.commands?.contextItems?.(hit) || [];
    const ids = new Set();
    for (const row of rows) {
      if (!row.id || ids.has(row.id) || !row.label || typeof row.run !== 'function' ||
          (row.disabled && !row.reason)) throw TypeError(row.id);
      ids.add(row.id);
    }
    return rows;
  }
  return {items};
});

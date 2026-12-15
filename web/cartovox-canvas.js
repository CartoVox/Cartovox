/* Shared canvas contract. Screen points are CSS pixels relative to the host. */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxCanvas = api;
})(globalThis, function() {
  'use strict';
  const defaults = Object.freeze({
    wheel: 'auto', spacePan: true, middlePan: true, contextMenu: true, hover: true,
    minimap: true, rulers: true, readout: true, altDisablesSnap: true,
    snap: Object.freeze({grid: false, angleDeg: 15, targets: true})
  });
  const required = ['view', 'toWorld', 'toScreen', 'panBy', 'zoomAt', 'fit', 'fitBox', 'units'];
  const optional = ['hit', 'selection', 'select', 'selectionBox', 'handles', 'moveHandle',
    'commitHandle', 'snapTargets', 'overview', 'layers'];
  const commands = ['copy', 'cut', 'paste', 'duplicate', 'remove', 'rotate', 'nudge',
    'undo', 'redo', 'zoomToSelection', 'contextItems', 'shortcuts'];

  function validate(adapter, options = {}) {
    for (const key of [...required, ...optional.filter(k => adapter?.[k] !== undefined)]) {
      if (typeof adapter?.[key] !== 'function') throw TypeError(key);
    }
    for (const [key, fn] of Object.entries(adapter.commands || {})) {
      if (!commands.includes(key) || typeof fn !== 'function') throw TypeError(key);
    }
    const config = {...defaults, ...options, snap: {...defaults.snap, ...options.snap}};
    if (!['auto', 'pan', 'zoom'].includes(config.wheel)) throw TypeError(config.wheel);
    if (!Number.isFinite(config.snap.angleDeg) || config.snap.angleDeg <= 0) throw TypeError('angleDeg');
    return config;
  }

  // Cadence is the interval in milliseconds since the preceding wheel event.
  function classifyWheel({deltaMode = 0, deltaX = 0, deltaY = 0, ctrlKey = false, cadence = Infinity}, mode = 'auto') {
    if (ctrlKey || mode === 'zoom') return 'zoom';
    if (mode === 'pan') return 'pan';
    if (deltaMode !== 0) return 'zoom';
    if (deltaX) return 'pan';
    const step = Math.abs(deltaY);
    if (step >= 100 && (step % 100 === 0 || step % 120 === 0)) return 'zoom';
    return step < 40 || cadence < 32 || !Number.isInteger(step) ? 'pan' : 'zoom';
  }

  function attach(host, adapter, options) {
    const config = validate(adapter, options);
    const shell = new EventTarget();
    const controller = new AbortController();
    return Object.assign(shell, {host, adapter, config, destroy: () => controller.abort()});
  }
  return {defaults, validate, classifyWheel, attach};
});

(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxSceneCanvas = api;
})(globalThis, function() {
  'use strict';
  function attach(host, adapter, options) {
    return globalThis.CartoVoxCanvas.attach(host, adapter, options);
  }
  return {attach};
});

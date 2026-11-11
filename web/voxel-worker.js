/* Holds the last sample it was given; superseded builds are terminated by the
   viewer. All payloads remain bounded by the server's sample cap. */
'use strict';
// Interface text in the reader's language (web/interface-language.js).
const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
  ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
importScripts('voxel-geometry.js','terrain-geometry.js');
let held = null;
self.onmessage = event => {
  try {
    const {data, options} = event.data;
    if (data) held = data;
    if (!held) throw new Error(t('No terrain sample to build.'));
    const result = options.surface === 'voxel'
      ? self.AtlasVoxelGeometry.build(held, options) : self.AtlasTerrainGeometry.build(held, options);
    const transfer = new Set();
    function collect(value) {
      if (ArrayBuffer.isView(value)) transfer.add(value.buffer);
      else if (value && typeof value === 'object') Object.values(value).forEach(collect);
    }
    collect(result);
    self.postMessage({result}, Array.from(transfer));
  } catch (error) {
    self.postMessage({error: error.message || 'Could not build terrain.'});
  }
};

/* Superseded work is terminated by the viewer; all payloads remain bounded. */
'use strict';
importScripts('voxel-geometry.js','terrain-geometry.js');
self.onmessage = event => {
  try {
    const {data,options}=event.data;
    const result = options.surface==='voxel'
      ? self.AtlasVoxelGeometry.build(data,options) : self.AtlasTerrainGeometry.build(data,options);
    const transfer = new Set();
    function collect(value) {
      if(ArrayBuffer.isView(value)) transfer.add(value.buffer);
      else if(value&&typeof value==='object') Object.values(value).forEach(collect);
    }
    collect(result);
    self.postMessage({result},Array.from(transfer));
  } catch (error) {
    self.postMessage({error:error.message||'Could not build terrain.'});
  }
};

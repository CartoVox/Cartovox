/* One bounded build per worker; superseded work is terminated by the viewer. */
'use strict';
importScripts('voxel-geometry.js');
self.onmessage = event => {
  try {
    const result = self.AtlasVoxelGeometry.build(event.data.data, event.data.options);
    const transfer = [result.levels.buffer];
    for (const mesh of [result.terrain, result.water]) {
      for (const value of Object.values(mesh)) transfer.push(value.buffer);
    }
    self.postMessage({result}, transfer);
  } catch (error) {
    self.postMessage({error: error.message || 'Could not build voxel terrain.'});
  }
};

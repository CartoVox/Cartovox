/* CartoVox — the fine Sculpt patch, off the page's thread.

   sculpt-changes.js sends the tiles an edit changed, each sliced with the
   ground around it (sculpt-fine-patch.js sliceTile); this refines and shades
   them and sends back their pictures, so painting never waits on them. */
'use strict';
importScripts('map-projection.js', 'sculpt-live.js', 'sculpt-fine-patch.js');

self.onmessage = event => {
  const { id, slices, s, options } = event.data || {};
  const tiles = [];
  const transfer = [];
  for (const slice of slices || []) {
    const picture = self.AtlasSculptFinePatch.renderTile(slice, s, options);
    tiles.push({ key: slice.key, signature: slice.signature, s, width: picture.width,
      height: picture.height, pixels: picture.pixels });
    transfer.push(picture.pixels.buffer);
  }
  self.postMessage({ id, tiles }, transfer);
};

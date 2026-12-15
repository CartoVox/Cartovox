/* Same indexed document and paint operations as the full map, before
 * compositing into an opaque bitmap. No decoding on the input thread. */
import {loadDocView, setLight, updateDistrict, tileOps, TILE_PX} from './cartovox-city-tiles.js';
import {styleFor} from './cartovox-city-art-styles.js';
import {drawOps, LAYERS} from './cartovox-city-paint.js';

let view;
self.onmessage = ({data: {id, action, payload}}) => {
  try {
    if (action === 'load') {
      view = loadDocView(payload.header, payload);
      setLight(view, payload.light);
    } else if (action === 'light') setLight(view, payload.light);
    else if (action === 'update') updateDistrict(view, payload);
    else if (action === 'tile') {
      const start = performance.now();
      const {z, x, y, style, omit} = payload;
      const skip = new Set(omit.map(key => LAYERS[key]));
      const {box, ops} = tileOps({...view, purpose: payload.purpose}, z, x, y, style, payload);
      const canvas = new OffscreenCanvas(TILE_PX, TILE_PX), ctx = canvas.getContext('2d');
      ctx.fillStyle = styleFor(style).paper;
      ctx.fillRect(0, 0, TILE_PX, TILE_PX);
      drawOps(ctx, ops.filter(op => !skip.has(op.layer)), {box, scale: TILE_PX / (box[2] - box[0]), style, tile: true});
      const bitmap = canvas.transferToImageBitmap();
      self.postMessage({id, result: {bitmap, ms: performance.now() - start}}, [bitmap]);
      return;
    }
    self.postMessage({id, result: {}});
  } catch (error) {
    self.postMessage({id, error: error.message});
  }
};

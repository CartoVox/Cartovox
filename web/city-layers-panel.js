/* View-only filters. The ordinary worker pool continues to own picking, names
 * and print/export. Only while isolating layers do we need a filtered raster. */
import {purposeLayer} from './city-purposes.js';
import {WorkerPool} from './cartovox-city-pool.js';

const groups = {
  Ground: ['ground', 'relief', 'paper'], Fields: ['fields'],
  Water: ['banks', 'water', 'waterDetail', 'harbour'], Blocks: ['blocks', 'blockDetail', 'lots'],
  Streets: ['bridges', 'streetCasing', 'streets', 'streetDetail'], Contours: ['contours'],
  Shadows: ['shadows'], Buildings: ['buildings', 'roofs', 'roofDetail'],
  Trees: ['trees'], Walls: ['walls'], Symbols: ['symbols'], Labels: ['labels']
};

export function cityLayers(pool, t) {
  const off = new Set(), purposes = purposeLayer(t);
  let filtered;
  function submit(action, payload, options) {
    if (['tile','render','svg','pdf'].includes(action) && purposes.style()) payload = {...payload, purpose: purposes.style()};
    if (action === 'labels' && off.has('Labels')) return {promise: Promise.resolve({labels: []}), cancel() {}};
    if (!off.size || (off.size === 1 && off.has('Labels')) || action !== 'tile') return pool.submit(action, payload, options);
    if (!filtered) {
      filtered = new WorkerPool(new URL('./city-layers-worker.js', import.meta.url), {size: 1, name: 'city-layers'});
      // Exactly the same snapshot as a replacement tile worker, including
      // district edits which arrived since the last complete load.
      filtered.replay = pool.replay.slice();
    }
    return filtered.submit(action, {...payload, omit: [...off].flatMap(key => groups[key])}, options);
  }
  return {
    submit, purposes,
    run: (...args) => submit(...args).promise,
    async broadcast(action, payload) {
      const results = await Promise.all([pool.broadcast(action, payload), filtered?.broadcast(action, payload)]);
      return results[0];
    },
    layers(view) {
      return purposes.layers(view).concat(Object.keys(groups).map(key => ({
        id: key, name: t(key), visible: !off.has(key),
        toggle(visible) {
          if (visible) off.delete(key);
          else off.add(key);
          view.clearCache();
          if (!off.size || (off.size === 1 && off.has('Labels'))) { filtered?.terminate(); filtered = null; }
          if (view.header) view.refresh(view.header);
          view.host.dispatchEvent(new Event('canvas-filter'));
        }
      })));
    }
  };
}

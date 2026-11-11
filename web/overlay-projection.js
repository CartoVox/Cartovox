/* Equirectangular overlay pictures, drawn on the map's own projection.

   Several editing overlays arrive from the server as plain latitude and
   longitude rasters: where settlements fit, and the preview of a staged
   feature edit. They were laid over the sheet as they came, which matched
   only the Stretched (equirectangular) view; on Robinson, Mollweide or a
   turned sheet the green "fits here" land sat hundreds of kilometres from
   the land it described, and placing a settlement by it went wrong.

   This warps such a picture the way `sculpt-live.js` warps its terrain:
   every output pixel asks the active projection where on the world it is
   (`AtlasMapProjection.activeFromFraction`, which knows the turn too) and
   takes the source pixel there. Nearest-neighbour on purpose: these are
   per-cell classes, and blending them would invent colours. A warped
   picture is cached per source, lens and size, so re-laying the overlay
   on every pan or zoom costs nothing. */
(function attachAtlasOverlayProjection(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasOverlayProjection = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function overlayProjection(root) {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const MAX_WIDTH = 2048;
  const CACHE_SIZE = 6;
  const cache = new Map();

  function projection() { return root?.AtlasMapProjection || null; }

  /** The active lens, or '' when the sheet is plain and unturned. */
  function lensKey() {
    const lens = projection();
    if (!lens?.isActive?.()) return '';
    return `${lens.activeId()}:${Number(lens.centreLongitude?.()) || 0}`;
  }

  /** Where an output pixel's world point falls in a W×H equirectangular
      source, or -1 off the world. Exposed for tests. */
  function sourceIndex(point, width, height) {
    if (!point) return -1;
    const lon = ((Number(point.lon) + 180) % 360 + 360) % 360;
    const column = Math.min(width - 1, Math.floor(lon / 360 * width));
    const row = Math.min(height - 1, Math.max(0, Math.floor((90 - Number(point.lat)) / 180 * height)));
    return row * width + column;
  }

  /** Warp RGBA pixels (an ImageData-like {data,width,height}) into a
      width×height sheet on the active projection. */
  function warpPixels(source, width, height) {
    const lens = projection();
    const out = new Uint8ClampedArray(width * height * 4);
    for (let y = 0; y < height; y += 1) {
      const fy = (y + 0.5) / height;
      for (let x = 0; x < width; x += 1) {
        const index = sourceIndex(lens.activeFromFraction((x + 0.5) / width, fy),
          source.width, source.height);
        if (index < 0) continue;
        const from = index * 4;
        const to = (y * width + x) * 4;
        out[to] = source.data[from];
        out[to + 1] = source.data[from + 1];
        out[to + 2] = source.data[from + 2];
        out[to + 3] = source.data[from + 3];
      }
    }
    return out;
  }

  function load(src) {
    return new Promise((resolve, reject) => {
      const image = new root.Image();
      image.onload = () => resolve(image);
      image.onerror = () => reject(new Error(t('The overlay picture could not be read.')));
      image.src = src;
    });
  }

  function remember(key, value) {
    cache.set(key, value);
    while (cache.size > CACHE_SIZE) {
      const [oldest, entry] = cache.entries().next().value;
      cache.delete(oldest);
      entry.then(url => { if (url.startsWith('blob:')) root.URL?.revokeObjectURL?.(url); }, () => {});
    }
    return value;
  }

  /** A URL for ``src`` drawn on the active projection, sized for a plate of
      the given aspect. Resolves to ``src`` itself on a plain sheet. */
  function projected(src, plate) {
    const lens = lensKey();
    if (!lens || !src) return Promise.resolve(src);
    const aspect = plate && plate.width > 0 && plate.height > 0 ? plate.height / plate.width : 0.5;
    const key = `${lens}|${aspect.toFixed(3)}|${src}`;
    if (cache.has(key)) {
      const hit = cache.get(key);
      cache.delete(key);
      cache.set(key, hit);
      return hit;
    }
    return remember(key, load(src).then(image => {
      const canvas = root.document.createElement('canvas');
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
      const context = canvas.getContext('2d');
      context.drawImage(image, 0, 0);
      const source = context.getImageData(0, 0, canvas.width, canvas.height);
      // Twice the source's own cells across keeps each one visible without
      // painting more pixels than any screen shows.
      const width = Math.max(64, Math.min(MAX_WIDTH, source.width * 2));
      const height = Math.max(32, Math.round(width * aspect));
      const sheet = root.document.createElement('canvas');
      sheet.width = width;
      sheet.height = height;
      const sheetContext = sheet.getContext('2d');
      const pixels = sheetContext.createImageData(width, height);
      pixels.data.set(warpPixels(source, width, height));
      sheetContext.putImageData(pixels, 0, 0);
      return new Promise(resolve => {
        if (!sheet.toBlob) { resolve(sheet.toDataURL('image/png')); return; }
        sheet.toBlob(blob => resolve(blob ? root.URL.createObjectURL(blob) : sheet.toDataURL('image/png')),
          'image/png');
      });
    }).catch(error => { cache.delete(key); throw error; }));
  }

  /** Show ``src`` in ``image`` on the active projection. The element stays
      hidden until its warped picture is ready, and a later call wins. */
  function show(image, src, plate) {
    if (!image) return;
    const key = `${lensKey()}|${src}`;
    if (image.dataset.overlayKey === key) {
      if (image.getAttribute('src')) image.classList.remove('hidden');
      return;
    }
    image.dataset.overlayKey = key;
    if (!lensKey()) {
      if (image.getAttribute('src') !== src) image.src = src;
      image.classList.remove('hidden');
      return;
    }
    image.classList.add('hidden');
    projected(src, plate).then(url => {
      if (image.dataset.overlayKey !== key) return;
      image.src = url;
      image.classList.remove('hidden');
    }, () => {
      if (image.dataset.overlayKey === key) image.classList.add('hidden');
    });
  }

  /** Hide an overlay and forget what it showed. */
  function clear(image) {
    if (!image) return;
    delete image.dataset.overlayKey;
    image.removeAttribute('src');
    image.classList.add('hidden');
  }

  return { lensKey, sourceIndex, warpPixels, projected, show, clear };
}));

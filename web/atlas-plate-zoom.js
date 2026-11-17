/* Closer looks at an atlas plate (world/plate_zoom.py, GET …/plate-zoom).

   A plate is a picture of a fixed size; zoomed past the point where its
   own pixels show, the Atlas viewer (atlas-browser.js) lays a closer look
   over the part on screen. Level k is the plate's map field drawn again at
   2^k times its scale, from the world's own data, with its stamps and
   names laid out afresh at that scale: they stay their size on screen,
   and the closer levels show what the plate had no room for. A level is
   asked for once the plate's pixels would be magnified past UPSCALE on the
   screen's own (device) pixels, so a Retina screen gets its closer looks
   as soon as the plate would go soft on it.

   A closer look is a block of its level about the size of the view and
   centred on it, its corner on the server's tile lattice so a pan back
   asks for a block the server (and the browser) still holds. The blocks
   lie over the plate, scaled with it as the zoom moves, and a new one is
   asked for only when the view rests and the blocks shown do not hold it.
   Until it comes the last blocks stay, so nothing pops back to the plate.
   At Fit the plate is shown as it was drawn: no block is laid over it.

   The label editor (atlas-label-editor.js) works on the closer look shown:
   each block shown is announced on the picture ('atlas-closer-look', with
   where to read the names it set), and an edit saved there
   ('atlas-lettering-saved') draws the blocks again with it. */
(function attachAtlasPlateZoom(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlateZoom = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function atlasPlateZoomModule() {
  'use strict';
  // How far a level's pixels are magnified on screen before the next level
  // is asked for: a quarter is not seen, and each level is four times the
  // work of the one before.
  const UPSCALE = 1.25;
  // Blocks kept on the page, newest on top.
  const KEPT = 4;
  // The view rests this long before a block is asked for.
  const SETTLE_MS = 240;

  /* ---- levels and blocks: world/plate_zoom.py, line for line ---- */

  function levelSize(info, level) {
    const scale = 2 ** level;
    return [Math.round(info.width * scale), Math.round(info.height * scale)];
  }

  function blockSize(info, level, wantW, wantH) {
    const [width, height] = levelSize(info, level);
    const side = (want, limit) => {
      const tiles = Math.ceil(Math.max(want, info.min_block) / info.tile - 1e-9);
      return Math.min(tiles * info.tile, info.max_block, limit);
    };
    return [side(wantW, width), side(wantH, height)];
  }

  function blockOrigin(info, level, size, centreX, centreY) {
    const [width, height] = levelSize(info, level);
    const axis = (centre, side, limit) => {
      const corner = Math.floor((centre - side / 2) / info.tile + 0.5) * info.tile;
      return Math.min(Math.max(corner, 0), Math.max(0, limit - side));
    };
    return [axis(centreX, size[0], width), axis(centreY, size[1], height)];
  }

  /* The level for a plate shown at `deviceScale` screen pixels per plate
     pixel: none while the plate's own pixels are enough. */
  function levelFor(info, deviceScale) {
    if (!info || !(info.levels > 0) || !(deviceScale > 1)) return 0;
    const wanted = Math.ceil(Math.log2(deviceScale / UPSCALE) - 1e-9);
    return Math.max(1, Math.min(info.levels, wanted));
  }

  /* The block for a view {left, top, right, bottom} in plate pixels: a
     tile wider and taller than the view, so the lattice's half-tile nudge
     still leaves the whole view on it. */
  function blockFor(info, deviceScale, view) {
    const level = levelFor(info, deviceScale);
    if (!level) return null;
    const left = Math.max(0, view.left), top = Math.max(0, view.top);
    const right = Math.min(info.width, view.right), bottom = Math.min(info.height, view.bottom);
    if (right <= left || bottom <= top) return null;
    const scale = 2 ** level;
    const size = blockSize(info, level, (right - left) * scale + info.tile,
      (bottom - top) * scale + info.tile);
    const [x, y] = blockOrigin(info, level, size,
      (left + right) / 2 * scale, (top + bottom) / 2 * scale);
    return { level, x, y, w: size[0], h: size[1] };
  }

  /* Whether a block holds the view (plate pixels), all of it that lies on
     the plate. */
  function holds(block, view, info) {
    const scale = 2 ** block.level;
    const left = Math.max(0, view.left), top = Math.max(0, view.top);
    const right = Math.min(info.width, view.right), bottom = Math.min(info.height, view.bottom);
    return block.x / scale <= left + 0.5 && block.y / scale <= top + 0.5
      && (block.x + block.w) / scale >= right - 0.5 && (block.y + block.h) / scale >= bottom - 0.5;
  }

  /* What a plate's address says it is drawn from, as the closer look's
     query; '' for a sheet with none (a city plan, a preview). */
  function sourceOf(url) {
    // The page's own origin is dropped: an image's src is absolute.
    const text = String(url || '').replace(/^[a-z]+:\/\/[^/]+/i, '');
    const sheet = /^\/api\/worlds\/([^/?#]+)\/file\/(plates\/[^?#]+)/.exec(text);
    if (sheet) {
      return { world: sheet[1], query: new URLSearchParams({ path: decodeURIComponent(sheet[2]) }).toString() };
    }
    const region = /^\/api\/worlds\/([^/?#]+)\/region-atlas\/plate\?([^#]*)$/.exec(text);
    if (region) {
      const asked = new URLSearchParams(region[2]);
      const query = new URLSearchParams();
      ['region', 'level', 'id', 'lang'].forEach(name => { if (asked.get(name)) query.set(name, asked.get(name)); });
      if (query.get('region') && query.get('id')) return { world: region[1], query: query.toString() };
    }
    return null;
  }

  function create(context = {}) {
    const doc = context.document || {};
    const win = context.window || {};
    const request = context.fetch || ((...args) => globalThis.fetch(...args));
    const t = context.t || (key => key);
    const image = () => doc.getElementById?.('atlas-plate-img');
    const scroller = () => doc.getElementById?.('atlas-plate-scroll');
    let plate = null;
    let blocks = [];
    let pending = null;
    let timer = null;
    let shown = { zoom: 0, fit: 0 };
    let generation = 0;
    let announced = false;
    let listening = null;
    const infos = new Map();

    /* The block now shown, for the label editor; null when none is. */
    function announce(block) {
      const picture = image();
      if (!picture?.dispatchEvent || typeof win.CustomEvent !== 'function') return;
      if (!block && !announced) return;
      announced = Boolean(block);
      const detail = block && plate?.source ? {
        labels: `/api/worlds/${plate.source.world}/plate-zoom/labels?${block.query}`,
        level: block.level, x: block.x, y: block.y, w: block.w, h: block.h,
      } : null;
      picture.dispatchEvent(new win.CustomEvent('atlas-closer-look', { detail }));
    }

    function listen() {
      const picture = image();
      if (!picture?.addEventListener || listening === picture) return;
      listening = picture;
      picture.addEventListener('atlas-lettering-saved', () => { refresh(); });
    }

    async function describe(source) {
      try {
        const response = await request(`/api/worlds/${source.world}/plate-zoom?${source.query}`);
        return response.ok ? await response.json() : { levels: 0 };
      } catch (_error) {
        return { levels: 0 };
      }
    }

    /* The plate's lettering or ground changed: its levels are read again
       and the blocks shown are drawn again, staying until the new ones
       come. */
    async function refresh() {
      if (!plate?.source) return;
      const mine = plate;
      const key = `${plate.source.world}?${plate.source.query}`;
      const info = await describe(plate.source);
      if (plate !== mine) return;
      infos.set(key, info);
      plate.info = info;
      blocks.forEach(block => { block.stale = true; });
      pending?.controller?.abort?.();
      pending = null;
      settle();
    }

    function layer() {
      let node = doc.getElementById?.('atlas-plate-detail');
      if (node || !doc.createElement) return node || null;
      const wrap = doc.getElementById?.('atlas-zoom-wrap');
      if (!wrap) return null;
      node = doc.createElement('div');
      node.id = 'atlas-plate-detail';
      node.className = 'atlas-plate-detail';
      node.setAttribute('aria-hidden', 'true');
      // Just over the picture: the key's outlines and the label editor
      // (atlas-label-editor.js) lie above it, in shares of the picture.
      const picture = image();
      wrap.insertBefore(node, picture?.parentElement === wrap ? picture.nextSibling : null);
      return node;
    }

    function status(message) {
      const node = doc.getElementById?.('atlas-zoom-status');
      if (!node) return;
      node.hidden = !message;
      node.textContent = message ? t(message) : '';
    }

    function forget(block) {
      block.node?.remove?.();
      if (block.url) win.URL?.revokeObjectURL?.(block.url);
    }

    function clear() {
      generation += 1;
      pending?.controller?.abort?.();
      pending = null;
      if (timer) win.clearTimeout?.(timer);
      timer = null;
      blocks.forEach(forget);
      blocks = [];
      status('');
      announce(null);
    }

    /* A new plate on the stage: its levels are read once, and nothing of
       the last plate's closer looks stays over it. */
    async function show(url, naturalW, naturalH) {
      clear();
      const source = sourceOf(url);
      plate = source ? { url, source, naturalW, naturalH, info: null } : null;
      if (!plate) return null;
      listen();
      const mine = plate;
      const key = `${source.world}?${source.query}`;
      let info = infos.get(key);
      if (!info) {
        info = await describe(source);
        infos.set(key, info);
      }
      if (plate !== mine) return null;
      plate.info = info;
      layout(shown.zoom, shown.fit);
      return info;
    }

    /* Plate pixels per field pixel: the field is the plate's map, from its
       top-left corner; a World sheet's key band lies below it. */
    function fieldScale() {
      return plate?.info?.width ? plate.naturalW / plate.info.width : 1;
    }

    function place(block, zoom) {
      const node = block.node;
      if (!node) return;
      const per = zoom * fieldScale() / 2 ** block.level;
      node.style.left = `${block.x * per}px`;
      node.style.top = `${block.y * per}px`;
      node.style.width = `${block.w * per}px`;
      node.style.height = `${block.h * per}px`;
    }

    /* The plate's frame is its own: the closer looks stop inside it. */
    function clip(zoom) {
      const node = layer();
      if (!node || !plate?.info) return;
      const inset = Math.max(2, Math.floor(Math.min(plate.naturalW, plate.naturalH) * 0.006)) * zoom;
      node.style.width = `${plate.info.width * fieldScale() * zoom}px`;
      node.style.height = `${plate.info.height * fieldScale() * zoom}px`;
      node.style.clipPath = `inset(${inset}px)`;
    }

    /* The zoom moved (css pixels per plate pixel; `fit` is Fit's): the
       blocks follow it now, and a block is asked for once it rests. */
    function layout(zoom, fit) {
      shown = { zoom, fit };
      if (!plate?.info?.levels) return;
      const node = layer();
      if (node) node.hidden = !(zoom > fit * 1.01);
      if (!(zoom > fit * 1.01)) announce(null);
      clip(zoom);
      blocks.forEach(block => place(block, zoom));
      if (timer) win.clearTimeout?.(timer);
      timer = win.setTimeout ? win.setTimeout(settle, SETTLE_MS) : null;
    }

    function view(zoom) {
      const img = image(), box = scroller();
      if (!img?.getBoundingClientRect || !box?.getBoundingClientRect) return null;
      const at = img.getBoundingClientRect(), frame = box.getBoundingClientRect();
      const per = zoom * fieldScale();
      return {
        left: (frame.left - at.left) / per, top: (frame.top - at.top) / per,
        right: (frame.right - at.left) / per, bottom: (frame.bottom - at.top) / per,
      };
    }

    function settle() {
      timer = null;
      const { zoom, fit } = shown;
      const info = plate?.info;
      if (!info?.levels || !(zoom > fit * 1.01)) {
        status('');
        return;
      }
      const seen = view(zoom);
      if (!seen) return;
      const ratio = win.devicePixelRatio || 1;
      const wanted = blockFor(info, zoom * fieldScale() * ratio, seen);
      if (!wanted) return;
      if (blocks.some(block => !block.stale && block.level === wanted.level
        && holds(block, seen, info))) {
        status('');
        return;
      }
      const key = [wanted.level, wanted.x, wanted.y, wanted.w, wanted.h].join(':');
      if (pending?.key === key) return;
      pending?.controller?.abort?.();
      fetchBlock(wanted, key, ratio);
    }

    async function fetchBlock(wanted, key, ratio) {
      const mine = generation;
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      pending = { key, controller };
      status('Drawing finer detail…');
      const { source } = plate;
      const query = new URLSearchParams(source.query);
      query.set('zoom', String(wanted.level));
      ['x', 'y', 'w', 'h'].forEach(name => query.set(name, String(wanted[name])));
      query.set('ratio', String(Math.round(ratio * 100) / 100));
      // What the block is drawn from, so a block drawn again is asked for
      // anew rather than read from the browser's cache.
      if (plate.info?.revision) query.set('rev', String(plate.info.revision));
      let url = '';
      try {
        const response = await request(`/api/worlds/${source.world}/plate-zoom/block?${query}`,
          controller ? { signal: controller.signal } : undefined);
        if (!response.ok) throw new Error(String(response.status));
        url = win.URL?.createObjectURL?.(await response.blob()) || '';
      } catch (error) {
        if (mine === generation && pending?.key === key) {
          pending = null;
          status(error?.name === 'AbortError' ? '' : 'Finer detail could not be drawn here.');
        }
        return;
      }
      if (mine !== generation || pending?.key !== key || !url) {
        if (url) win.URL?.revokeObjectURL?.(url);
        return;
      }
      pending = null;
      const node = doc.createElement('img');
      node.className = 'atlas-plate-block';
      node.alt = '';
      node.decoding = 'async';
      const block = { ...wanted, node, url, query: query.toString() };
      place(block, shown.zoom);
      // Blocks of the level now shown stay under the new one; the rest go
      // once it is on screen, so the view never falls back to the plate.
      node.addEventListener?.('load', () => {
        node.classList.add('is-shown');
        const gone = old => old !== block && (old.level !== block.level || old.stale);
        blocks.filter(gone).forEach(forget);
        blocks = blocks.filter(old => !gone(old));
        announce(block);
      }, { once: true });
      node.src = url;
      layer()?.appendChild(node);
      blocks.push(block);
      while (blocks.length > KEPT) forget(blocks.shift());
      status('');
      settle();
    }

    function dispose() {
      clear();
      plate = null;
      doc.getElementById?.('atlas-plate-detail')?.remove?.();
    }

    return Object.freeze({ show, layout, clear, dispose, settle, refresh,
      levels: () => plate?.info?.levels || 0 });
  }

  return { create, levelSize, blockSize, blockOrigin, levelFor, blockFor, holds, sourceOf, UPSCALE };
}));

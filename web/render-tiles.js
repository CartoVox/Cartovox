/* SPDX-License-Identifier: MIT
 * Retain the ink in a crowded drawing. Coordinates in the index and in
 * the SVG fragments are sheet units. Tiles and the gutter are device pixels.
 */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.AtlasRenderTiles = api;
})(globalThis, function() {
  'use strict';
  const SIZE = 512, GUTTER = 3, LIMIT = 128;
  const NS = 'http://www.w3.org/2000/svg';

  function cells(box, scale, height) {
    // When the sheet fits in the budget, fill the rest in distance
    // order too. Then a scroll needs no DOM changes at all.
    const nx = Math.ceil(1000*scale / SIZE), ny = Math.ceil(height*scale / SIZE);
    if (nx * ny <= LIMIT) return [0,0,nx-1,ny-1];
    const edge = n => Math.floor(n * scale / SIZE);
    return [Math.max(0, edge(box.left)-1), Math.max(0, edge(box.top)-1),
      Math.min(nx-1, edge(box.right)+1),
      Math.min(ny-1, edge(box.bottom)+1)];
  }

  function create(doc, fallback) {
    const win = doc.defaultView;
    const serializer = new win.XMLSerializer();
    const cache = new Map();
    let generation = 0, model, range, queue = [], scheduled = 0, failed = false;

    function drop(tile, keepCanvas = false) {
      tile.image?.removeAttribute('src');
      if (tile.url) win.URL.revokeObjectURL(tile.url);
      tile.image = tile.url = null;
      if (!keepCanvas && tile.canvas) {
        tile.canvas.remove();
        tile.canvas.width = tile.canvas.height = 0;
      }
      cache.delete(tile.key);
    }
    function clear() {
      if (scheduled) win.cancelAnimationFrame(scheduled);
      scheduled = 0;
      for (const tile of cache.values()) drop(tile);
      if (model) {
        delete model.stage.dataset.tileState;
        model.holder.parentNode?.remove();
      }
      model = range = null;
      queue = [];
    }

    function useVectors() {
      failed = true;
      clear();
      fallback();
    }
    // No text is rasterised: labels, the scale and handles remain live SVG.
    // Copy just the bitmap definitions referred to by this tile. They carry
    // data URLs, so the SVG image never fetches outside resources.
    function raster(tile) {
      const {scale, height, build, assets} = model;
      const {x, y, items} = tile;
      const left = x*SIZE, top = y*SIZE;
      const width = Math.min(SIZE, Math.ceil(1000*scale)-left);
      const rows = Math.min(SIZE, Math.ceil(height*scale)-top);
      const w = width + 2*GUTTER, h = rows + 2*GUTTER;
      const svg = doc.createElementNS(NS, 'svg'), defs = doc.createElementNS(NS, 'defs');
      svg.setAttribute('width', w);
      svg.setAttribute('height', h);
      svg.setAttribute('viewBox', [(left-GUTTER)/scale, (top-GUTTER)/scale, w/scale, h/scale].join(' '));
      svg.append(defs);
      const used = new Set();
      for (const item of items) {
        if (item.asset) used.add(item.asset);
        if (item.texture) used.add(item.texture);
      }
      for (const id of used) {
        const resource = assets.get(id);
        if (resource) defs.append(resource.cloneNode(true));
      }
      build(svg, defs, items, (group, paint) => {
        // Embed just the corresponding piece of the committed brush canvas.
        const crop = doc.createElement('canvas');
        const across = paint.width/(1000*scale), down = paint.height/(height*scale);
        const x0 = Math.floor((left-GUTTER)*across)-1, y0 = Math.floor((top-GUTTER)*down)-1;
        crop.width = Math.ceil(w*across)+4; crop.height = Math.ceil(h*down)+4;
        crop.getContext('2d').drawImage(paint, -x0, -y0);
        const bitmap = doc.createElementNS(NS, 'image');
        bitmap.setAttribute('x', x0/(scale*across));
        bitmap.setAttribute('y', y0/(scale*down));
        bitmap.setAttribute('width', crop.width/(scale*across));
        bitmap.setAttribute('height', crop.height/(scale*down));
        bitmap.setAttribute('href', crop.toDataURL());
        group.append(bitmap);
      });
      const source = serializer.serializeToString(svg);
      const url = win.URL.createObjectURL(new Blob([source], {type: 'image/svg+xml'}));
      const image = new win.Image();
      tile.image = image;
      tile.url = url;
      image.onload = image.onerror = event => {
        if (tile.image !== image) return; // An edit or eviction overtook this decode.
        win.URL.revokeObjectURL(url);
        tile.image = tile.url = null;
        if (event.type === 'error') return useVectors();
        const canvas = tile.canvas ||= doc.createElement('canvas');
        canvas.width = width;
        canvas.height = rows;
        canvas.style.cssText = 'position:absolute;left:' + left + 'px;top:' + top +
          'px;width:' + width + 'px;height:' + rows + 'px';
        const ctx = canvas.getContext('2d');
        if (!ctx) return useVectors();
        ctx.drawImage(image, -GUTTER, -GUTTER);
        tile.painted = true;
        if (tile.request === generation && tile.visible && canvas.parentNode !== model.holder) model.holder.append(canvas);
        ready();
      };
      image.src = url;
    }

    function ready() {
      if (!model) return;
      const pending = queue.length || [...cache.values()].some(tile => tile.visible && tile.image);
      const state = pending ? 'drawing' : 'ready';
      if (model.stage.dataset.tileState !== state) model.stage.dataset.tileState = state;
    }
    function pump() {
      scheduled = 0;
      const end = win.performance.now() + 8;
      while (queue.length) {
        try { raster(queue.shift()); }
        catch { return useVectors(); } // e.g. browser canvas allocation limits
        if (win.performance.now() >= end) break;
      }
      if (queue.length) scheduled = win.requestAnimationFrame(pump);
      ready();
    }

    function move(box) {
      if (!model || !box) return;
      const {scale, height, grid, rank, context} = model;
      const next = cells(box, scale, height);
      if (range && next.every((v,i) => v === range[i])) return;
      range = next;
      queue = [];
      for (const tile of cache.values()) tile.visible = false;
      const [x0,y0,x1,y1] = next;
      for (let y = y0; y <= y1; ++y) for (let x = x0; x <= x1; ++x) {
        const region = {left:(x*SIZE-GUTTER)/scale, top:(y*SIZE-GUTTER)/scale,
          right:((x+1)*SIZE+GUTTER)/scale, bottom:((y+1)*SIZE+GUTTER)/scale};
        const key = [scale, height, x, y].join('/');
        let tile = cache.get(key);
        if (tile?.request !== generation) {
          // Only a tile whose ordered contributors changed needs new pixels.
          // An object moving across a boundary changes both membership lists.
          const items = [...grid.search(region)].filter(id => rank.has(id))
            .sort((a,b) => rank.get(a)-rank.get(b)).map(id => model.fixed.get(id));
          if (!items.length && !model.paint.size) {
            if (tile) drop(tile);
            continue;
          }
          if (tile && (tile.context !== context || tile.items.length !== items.length ||
              items.some((item,i) => item !== tile.items[i]) ||
              tile.paint.some((revision,i) => model.brush[i] !== revision) ||
              tile.paint.length !== model.brush.length)) {
            // Leave the old bitmap in place until the replacement is
            // decoded. A one-stamp edit must not blink a whole tile blank.
            drop(tile, true);
            tile = {key, x, y, context, items, paint:model.brush, canvas:tile.canvas};
          }
          tile ||= {key, x, y, context, items, paint:model.brush};
          tile.request = generation;
        }
        cache.delete(key);
        cache.set(key,tile);
        tile.visible = true;
        if (tile.painted) {
          if (tile.canvas.parentNode !== model.holder) model.holder.append(tile.canvas);
        } else if (!tile.image) {
          tile.priority = Math.abs((x+.5)*SIZE - (box.left+box.right)*scale/2) +
            Math.abs((y+.5)*SIZE - (box.top+box.bottom)*scale/2);
          queue.push(tile);
        }
      }
      for (const tile of cache.values()) {
        if (tile.visible) continue;
        if (cache.size > LIMIT || !tile.painted) drop(tile);
        else tile.canvas.remove();
      }
      queue.sort((a,b) => a.priority-b.priority);
      if (!scheduled && queue.length) scheduled = win.requestAnimationFrame(pump);
      ready();
    }

    function start(input) {
      range = null;
      model = input;
      generation++;
      model.brush = [...model.paint.values()].map(canvas => canvas.paintRevision);
    }
    return {start, move, clear, get active() {return Boolean(model);}, get failed() {return failed;}};
  }
  return {create, cells};
});

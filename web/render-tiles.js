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
    let generation = 0, model, range, queue = [], scheduled = 0, settle = 0, failed = false;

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
    function pause() {
      if (scheduled) win.cancelAnimationFrame(scheduled);
      if (settle) win.clearTimeout(settle);
      settle = 0;
      scheduled = 0;
    }
    // A sparse floor uses vectors. Detach the previous floor without
    // throwing away its decoded bitmaps. All floors share the LRU limit.
    function park() {
      pause();
      for (const tile of cache.values()) {
        if (!tile.painted) drop(tile);
        else { tile.visible = false; tile.canvas.remove(); }
      }
      if (model) {
        delete model.stage.dataset.tileState;
        model.holder.parentNode?.remove();
      }
      model = range = null;
      queue = [];
    }

    function clear() {
      park();
      for (const tile of cache.values()) drop(tile);
    }

    function useVectors() {
      failed = true;
      clear();
      fallback();
    }
    // On a crowded sheet even one tile can hold thousands of marks.
    // Repaint only the union of the old and new footprints. Compare
    // against the pixels on screen, skipping any superseded requests.
    function dirty(tile) {
      const {scale, height, reach} = model, was = tile.was;
      if (!was || !reach || was.context !== tile.context || was.paint.length !== tile.paint.length ||
          was.paint.some((p,i) => p !== tile.paint[i])) return null;
      const before = new Set(was.items), after = new Set(tile.items);
      const changed = [...was.items.filter(o => !after.has(o)), ...tile.items.filter(o => !before.has(o))];
      if (!changed.length || changed.length > 32) return null;
      // A Z-order change among the survivors needs a full tile too.
      const kept = was.items.filter(o => after.has(o));
      let i = 0;
      for (const o of tile.items) if (before.has(o) && o !== kept[i++]) return null;
      const boxes = changed.map(o => reach(o,height));
      const left = Math.max(tile.x*SIZE, Math.floor(scale*Math.min(...boxes.map(b=>b.left)))-GUTTER);
      const top = Math.max(tile.y*SIZE, Math.floor(scale*Math.min(...boxes.map(b=>b.top)))-GUTTER);
      const right = Math.min(tile.x*SIZE+tile.canvas.width, Math.ceil(scale*Math.max(...boxes.map(b=>b.right)))+GUTTER);
      const bottom = Math.min(tile.y*SIZE+tile.canvas.height, Math.ceil(scale*Math.max(...boxes.map(b=>b.bottom)))+GUTTER);
      if (right<=left || bottom<=top) return null;
      return {left, top, width:right-left, rows:bottom-top};
    }

    // No text is rasterised: labels, the scale and handles remain live SVG.
    // Copy just the bitmap definitions referred to by this tile. They carry
    // data URLs, so the SVG image never fetches outside resources.
    function raster(tile) {
      const {scale, height, build, artImage} = model;
      const {x, y} = tile, patch = dirty(tile);
      const {left,top,width,rows} = patch || {left:x*SIZE,top:y*SIZE,
        width:Math.min(SIZE, Math.ceil(1000*scale)-x*SIZE),
        rows:Math.min(SIZE, Math.ceil(height*scale)-y*SIZE)};
      const near = patch && model.grid.search({left:(left-GUTTER)/scale,top:(top-GUTTER)/scale,
        right:(left+width+GUTTER)/scale,bottom:(top+rows+GUTTER)/scale});
      const items = near ? tile.items.filter(o => near.has(o.id)) : tile.items;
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
        const image = artImage(id);
        if (image) defs.append(image);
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
        if (!patch) {
          canvas.width = width;
          canvas.height = rows;
          canvas.style.cssText = 'position:absolute;left:' + left + 'px;top:' + top +
            'px;width:' + width + 'px;height:' + rows + 'px';
        }
        const ctx = canvas.getContext('2d');
        if (!ctx) return useVectors();
        const dx = left-x*SIZE, dy = top-y*SIZE;
        if (patch) ctx.clearRect(dx,dy,width,rows);
        ctx.drawImage(image, GUTTER, GUTTER, width, rows, dx, dy, width, rows);
        tile.was = null;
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

    function flush() {
      if (settle) win.clearTimeout(settle);
      settle = 0;
      if (!scheduled && queue.length) scheduled = win.requestAnimationFrame(pump);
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
        const key = [model.floor ?? 0, scale, height, x, y].join('/');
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
            const was = tile.painted ? {context:tile.context, items:tile.items, paint:tile.paint} : tile.was;
            // A cancelled edit or rapid re-selection can return exactly
            // to the pixels still on screen. Do not decode the whole tile.
            const painted = was && was.context === context && was.items.length === items.length
              && items.every((item,i) => item === was.items[i])
              && was.paint.length === model.brush.length && was.paint.every((v,i) => v === model.brush[i]);
            tile = {key, x, y, context, items, paint:model.brush, canvas:tile.canvas, painted, was:painted ? null : was};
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
      // Coalesce rapid selection changes (keyboard travel down the
      // list, clicks, undo). Handles are already live. Only delay tiles
      // with a complete previous picture, never new ink on a pan/zoom.
      if (queue.length && queue.every(tile => tile.canvas) && win.setTimeout && !model.moving) {
        pause();
        settle = win.setTimeout(flush, 100);
      } else flush();
      ready();
    }

    function start(input) {
      input.brush = [...input.paint.values()].map(canvas => canvas.paintRevision);
      // Moving the live SVG selection leaves the ordered static artwork
      // alone. Retain both the visible range and any pending decodes.
      const unchanged = model && model.holder === input.holder && model.scale === input.scale
        && model.floor === input.floor && model.height === input.height && model.context === input.context
        && model.paint.size === input.paint.size && model.brush.every((v,i) => v === input.brush[i])
        && model.fixed.size === input.fixed.size && sameInk(model, input);
      input.bounds = unchanged ? model.bounds : Array.from(input.fixed.keys(), id => input.grid.box(id));
      model = input;
      if (unchanged) {
        if (queue.length && !scheduled && !settle) flush(); // end of a selection box
        return;
      }
      range = null;
      generation++;
    }
    function sameInk(previous, next) {
      const ordered = previous.fixed.values();
      let i = 0;
      for (const item of next.fixed.values()) {
        if (item !== ordered.next().value || previous.bounds[i++] !== next.grid.box(item.id)) return false;
      }
      return true;
    }
    function drawnIds() {
      const ids = new Set();
      for (const tile of cache.values()) if (tile.visible && tile.painted) {
        for (const item of tile.items) ids.add(item.id);
      }
      return ids;
    }
    return {start, move, clear, park, pause, flush, drawnIds, get active() {return Boolean(model);}, get failed() {return failed;}};
  }
  return {create, cells};
});

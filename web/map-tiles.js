/* Visible saved terrain, with native SVG coast and river ink. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapTiles = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const SVG = 'http://www.w3.org/2000/svg';
  // Holds two Retina fit views, including their decoded pixels.
  const CACHE_BYTES = 96 * 1024 * 1024;
  // A batch that failed is asked for again after this long times the
  // failures in a row, on the next move; after TRIES in a row the view gives
  // up on this revision's tiles for the whole-map drawing.
  const RETRY_MS = 3000;
  // One tile request that failed is asked for again after this long.
  const TILE_RETRY_MS = 400;
  const TRIES = 3;
  // A fit view may keep one screen-sized composited raster. On larger
  // backings the usual map picture and visible tile batch still work.
  const MAX_FIT_PIXELS = 12 * 1024 * 1024;
  /* While the zoom moves, tiles are chosen for this many device pixels a
     CSS pixel, and for the screen's own once the map rests at a zoom
     (web/map-detail.js asks for that refinement). At a Retina screen's 2 a
     zoom step wanted four times the tiles: 32 to open and 54 to 70 a step,
     against 8 and 15 to 24 (perf review P5, Dec 2026). */
  const QUICK_DPR = 1;
  /* Tiles asked for at once on a computer of four cores or fewer. */
  const SMALL_COMPUTER_CORES = 4;
  const SMALL_COMPUTER_REQUESTS = 4;

  /* A browser keeps six connections to one server. On a small computer six
     tiles that each take seconds held all of them, and the world's own
     record, the settings and every click waited behind the map. Two are
     left for the rest there; the tiles are drawn two at a time anyway
     (world/map_tile_pool.py), so none of them waits any longer. */
  function limited(fetcher, slots) {
    if (!Number.isFinite(slots)) return fetcher;
    let asking = 0;
    const queued = [];
    return async (address, options) => {
      if (asking >= slots) await new Promise(resolve => queued.push(resolve));
      else asking += 1;
      try {
        return await fetcher(address, options);
      } finally {
        const next = queued.shift();
        if (next) next(); else asking -= 1;
      }
    };
  }
  let weatherClipId = 0;

  function fitRasterFrame(plate, viewport, dpr) {
    const x = Math.floor(plate.left * dpr), y = Math.floor(plate.top * dpr);
    const width = Math.ceil((plate.left + plate.width) * dpr) - x;
    const height = Math.ceil((plate.top + plate.height) * dpr) - y;
    return {width, height, left: x / dpr - viewport.left, top: y / dpr - viewport.top,
      offsetX: plate.left * dpr - x, offsetY: plate.top * dpr - y};
  }

  function visibleTiles({ plate, viewport, zoom = 1, dpr = 1, centre = 0, latitude = 0, maxLevel = 6,
    levelOffsets = [1, 0] }) {
    if (!plate || !viewport || !(plate.width > 0 && plate.height > 0)) return null;
    // The shorter axis of a belt holds one row until it needs a second.
    const levelFor = (span, shift) => {
      const pixels = span * Math.max(1, dpr);
      return pixels <= 512 ? 0 : Math.ceil(Math.log2(pixels / 512)) - shift;
    };
    const [across, down] = levelOffsets;
    const level = Math.min(maxLevel, Math.max(0, levelFor(plate.width, across), levelFor(plate.height, down)));
    const columns = 2 ** Math.max(0, level + across), rows = 2 ** Math.max(0, level + down);
    const offset = ((centre / 360) % 1 + 1) % 1;
    const offsetY = -latitude / 180;
    const left = Math.max(0, (viewport.left - plate.left) / plate.width);
    const right = Math.min(1, (viewport.left + viewport.width - plate.left) / plate.width);
    const top = Math.max(0, (viewport.top - plate.top) / plate.height);
    const bottom = Math.min(1, (viewport.top + viewport.height - plate.top) / plate.height);
    if (right <= left || bottom <= top) return null;
    const tiles = [];
    for (let y = Math.floor((top + offsetY) * rows); y < Math.ceil((bottom + offsetY) * rows); y++) {
      for (let slot = Math.floor((left + offset) * columns);
        slot < Math.ceil((right + offset) * columns); slot++) {
        tiles.push({ x: ((slot % columns) + columns) % columns, y: (y + rows) % rows,
          left: (slot / columns - offset), top: y / rows - offsetY,
          width: 1 / columns, height: 1 / rows });
      }
    }
    return { level, tiles, offset, offsetY, width: columns * 512, height: rows * 512, zoom };
  }

  const CURVED_LIMBS = new Set(['equal-earth', 'mollweide', 'robinson']);

  function fullFitCoverage(batch, plate, viewport, projectionId) {
    if (!CURVED_LIMBS.has(projectionId) || batch.zoom !== 1 || batch.offset
      || plate.width <= 2048 || batch.width < 4096) return false;
    const offers = batch.width / 512 * batch.height / 512;
    if (batch.tiles.length !== offers) return false;
    // All of the plate must be on screen, up to layout's subpixel rounding.
    return plate.left >= viewport.left - 1 && plate.top >= viewport.top - 1
      && plate.left + plate.width <= viewport.left + viewport.width + 1
      && plate.top + plate.height <= viewport.top + viewport.height + 1;
  }

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function create(context) {
    const { document: doc, state, elements, mapGeometry: geometry, projection } = context;
    /* A second pane (Split view's compared map, web/map-extras.js) draws
       its own view's tiles over its own picture: it says nothing on the
       map (no progress, no reports, no events the World map's drawing
       listens for), draws pictures rather than GPU fields, and lays its
       tiles in a layer of its own class. */
    const pane = Boolean(context.pane);
    const cache = new Map();
    let cacheBytes = 0, layer = null, group = null, token = 0, activeKey = '',
      groupOffset = 0, groupOffsetY = 0, disposed = false, failedRevision = '',
      failures = 0, retryAt = 0, failedKey = '', groupKey = '', groupView = '', movedCamera = 0,
      coveringFit = false, settledZoom = null, settledView = '', quickKey = '';
    const node = id => doc.getElementById(id);
    /* Tile requests on their way, by URL. A batch that replaces another (a
       pan or a zoom while the tiles come) takes over the requests it still
       wants: aborting the whole batch on every move threw its work away, and
       a map moved every second or so while it sharpened stayed blurry, its
       tiles asked for, dropped and asked for again (1.3 owner report). */
    const inflight = new Map();
    /* Each group of tiles on screen, by element: its level and the seam
       offsets its tiles were laid out at. */
    const groups = new WeakMap();
    let partial = null, interim = null, building = null, retryTimer = null;
    const nativeBacking = doc.defaultView?.CSS?.supports?.('font', '-apple-system-body');
    let backingCamera = -1;
    let fitRaster = null, fitRasterKey = '', fitPictures = null;
    /* A view's tiles that moved to a new revision since the catalogue was
       read (an edit here or in another window), by view: the server sends
       a tile asked for at the old one on to the new one, and the rest of
       the view is asked for there. A catalogue read afresh names the new
       revision itself. */
    const moved = new Map();

    function revisionOf(view) {
      const named = view.resolution.tiles.revision;
      const step = moved.get(view.id);
      return step && step.from === named ? step.to : named;
    }

    /* The revision a tile's answer was drawn at, read from where the
       request landed. */
    function landedRevision(response) {
      try {
        return new URL(response.url).searchParams.get('rev') || '';
      } catch (_error) {
        return '';
      }
    }

    function eligible(view) {
      return Boolean(view?.resolution?.tiles && context.selection(view) === 'auto'
        && failedRevision !== `${view.id}:${revisionOf(view)}`
        && view.layout === 'world-map');
    }

    function showOnlyTiles(show) {
      if (coveringFit === show) return;
      coveringFit = show;
      // The preview still provides layout and hit-test coordinates.
      elements.activeMapImg?.classList?.toggle?.('is-covered-fit-preview', show);
      layer?.classList?.toggle?.('is-fit-picture', show);
      if (fitRaster) fitRaster.hidden = !show;
    }

    /* A fractional CSS transform on an SVG raster snaps its painted
       origin in Chromium. Paint the decoded batch at its exact fractions
       on a layout-positioned physical pixel grid. The same geographic
       frame still serves the SVG ink, the map preview and inverse picking. */
    function prepareFitRaster(batch, fitted, viewport, viewportBox, stage, dpr) {
      if (!fitPictures) return false;
      const frame = fitRasterFrame(fitted, viewportBox, dpr);
      if (frame.width * frame.height > MAX_FIT_PIXELS) return false;
      const key = JSON.stringify([frame, fitted.width, fitted.height, dpr]);
      if (fitRaster && key === fitRasterKey) return true;
      try {
        const canvas = fitRaster || doc.createElement('canvas');
        canvas.className = 'map-fit-raster';
        canvas.setAttribute('aria-hidden', 'true');
        canvas.width = frame.width;
        canvas.height = frame.height;
        Object.assign(canvas.style, {left: `${frame.left}px`, top: `${frame.top}px`,
          width: `${frame.width / dpr}px`, height: `${frame.height / dpr}px`});
        const ctx = canvas.getContext('2d');
        if (!ctx) return false;
        for (const [index, tile] of batch.tiles.entries()) {
          const {decoded, bleed} = fitPictures[index];
          const width = tile.width * fitted.width * dpr, height = tile.height * fitted.height * dpr;
          const bx = bleed * width / 512, by = bleed * height / 512;
          ctx.drawImage(decoded, frame.offsetX + tile.left * fitted.width * dpr - bx,
            frame.offsetY + tile.top * fitted.height * dpr - by, width + 2 * bx, height + 2 * by);
        }
        if (!fitRaster) viewport.insertBefore(canvas, stage);
        canvas.hidden = !coveringFit;
        fitRaster = canvas;
        fitRasterKey = key;
        return true;
      } catch (_error) {
        fitRasterKey = '';
        return false;
      }
    }

    function announceNativeDrawing(view, zoom) {
      if (pane) return;
      const Event = doc.defaultView?.CustomEvent;
      if (Event) {
        doc.dispatchEvent(new Event('cartovox:map-native-tiles-drawn', { detail: { view, zoom } }));
      }
    }

    // A drop-shadow on the preview under the tiles rasterises the entire
    // growing plate on each zoom frame, even with the WebGL canvas on top.
    // Keep the preview itself for exposed edges. Restore the stylesheet
    // once movement stops, even if the next batch fails or never arrives.
    let shadowTimer = null;
    const unshadowed = [];
    function restoreShadow() {
      if (shadowTimer !== null) stopLater(shadowTimer);
      shadowTimer = null;
      for (const style of unshadowed) {
        if (style.filter === 'none') style.filter = '';
      }
      unshadowed.length = 0;
    }

    function restoreFitPreview() {
      movedCamera += 1;
      showOnlyTiles(false);
      if (!group) return;
      if (shadowTimer !== null) stopLater(shadowTimer);
      else {
        // A same-scale pan, a toolbar resize or the initial layout need
        // no change. Only a change of scale resamples the blurred image.
        if (state.mapViewportDrawing?.shownZoom === (state.mapZoom || 1)) return;
        const sheet = node('map-container')?.querySelector?.('.map-turned-sheet');
        for (const style of [elements.activeMapImg?.style, sheet?.style]) {
          if (!style || style.filter) continue;
          style.filter = 'none';
          unshadowed.push(style);
        }
      }
      shadowTimer = later(restoreShadow, 150);
    }

    function turnSheet(event) {
      if (!layer || groupView !== 'flat_relief') return;
      for (const target of layer.childNodes || []) {
        const meta = groups.get(target);
        if (!meta) continue;
        const x = (event.detail.centre || 0) / 360 - meta.offset;
        const y = -(projection?.centreLatitude?.() || 0) / 180 - meta.offsetY;
        position(target, Number(target.dataset.scale), x, y);
      }
    }

    doc.addEventListener?.('cartovox:map-turned', turnSheet);
    doc.addEventListener?.('cartovox:map-moved', restoreFitPreview);

    /* What the map is waiting for, said on the map itself (YT14). The status
       line sits in the folded map menu, so a newly chosen layer whose first
       tiles took a while (a cold server on a slow PC: 50 s for a tester's
       "Show on map") gave no sign at all, and a zoom that outran its sharper
       tiles looked stuck blurry. Shown only once a batch has taken a moment,
       so a quick one never flickers; gone the moment the batch is published,
       fails or is replaced. A new layer says "Drawing {name}…", and while its
       first tile has not come for a while that the first time can take a
       while; a zoom or pan over tiles already shown says "Sharpening…". */
    const PROGRESS_AFTER_MS = 400;
    const SLOW_FIRST_TILE_MS = 2500;
    const win = doc.defaultView;
    const later = (callback, ms) => (win?.setTimeout || setTimeout)(callback, ms);
    const stopLater = id => (win?.clearTimeout || clearTimeout)(id);
    let progress = null;
    const gpu = pane ? null : win?.AtlasMapGpu?.create(context, () => {
      if (!disposed && layer && context.currentMapView()) {
        activeKey = '';
        render();
      }
    });

    const report = why => { if (!pane) win?.AtlasMapGpu?.report('world', why); };
    const resident = () => Boolean(group?.querySelector?.('.map-gpu-ground'));
    function progressNode() {
      const existing = node('map-tile-progress');
      if (existing) return existing;
      const viewport = node('map-viewport');
      if (!viewport || !doc.createElement) return null;
      const box = doc.createElement('div');
      box.id = 'map-tile-progress';
      box.className = 'map-tile-progress';
      box.setAttribute('role', 'status');
      box.hidden = true;
      const label = doc.createElement('span'); label.className = 'map-tile-progress-label';
      // The count changes with every tile: shown, not read out each time.
      const count = doc.createElement('span'); count.className = 'map-tile-progress-count';
      count.setAttribute('aria-hidden', 'true');
      const bar = doc.createElement('span'); bar.className = 'map-tile-progress-bar';
      bar.setAttribute('aria-hidden', 'true');
      bar.appendChild(doc.createElement('span'));
      box.append(label, count, bar);
      viewport.appendChild(box);
      return box;
    }

    function paintProgress() {
      if (pane || !progress?.shown) return;
      const box = progressNode();
      if (!(box?.children?.length >= 3)) return;
      const [label, count, bar] = box.children;
      const waiting = !progress.loaded;
      const slow = waiting && progress.fresh && Date.now() - progress.started >= SLOW_FIRST_TILE_MS;
      const text = !progress.fresh ? t('Sharpening…')
        : slow ? t('Preparing the map; the first time can take a while…')
          : t('Drawing {name}…', { name: progress.title });
      if (label.textContent !== text) label.textContent = text;
      count.textContent = t('{done} of {total} tiles', { done: progress.loaded, total: progress.total });
      bar.firstChild.style.width = `${Math.round(100 * progress.loaded / Math.max(1, progress.total))}%`;
      box.classList.toggle('is-waiting', waiting);
      box.dataset.kind = progress.fresh ? 'drawing' : 'sharpening';
      box.hidden = false;
    }

    function startProgress(run, view, total, fresh) {
      const wasShown = Boolean(progress?.shown);
      endProgress();
      progress = { run, total, fresh, loaded: 0, started: Date.now(), shown: wasShown,
        title: t(view.title || view.id), timers: [] };
      const mine = progress;
      // A batch that replaces one on screen (a pan while it loads) keeps it shown.
      if (wasShown) paintProgress();
      else mine.timers.push(later(() => { if (progress === mine) { mine.shown = true; paintProgress(); } }, PROGRESS_AFTER_MS));
      if (fresh) mine.timers.push(later(() => { if (progress === mine) paintProgress(); }, SLOW_FIRST_TILE_MS));
    }

    function stepProgress(run) {
      if (progress?.run !== run) return;
      progress.loaded += 1;
      paintProgress();
    }

    /* The batch ``run`` is over (any batch, with no run). */
    function endProgress(run) {
      if (!progress || (run !== undefined && progress.run !== run)) return;
      progress.timers.forEach(stopLater);
      progress = null;
      const box = pane ? null : node('map-tile-progress');
      if (box) box.hidden = true;
    }

    function clear() {
      restoreShadow();
      gpu?.cancel();
      report(context.currentMapView() ? 'view' : null);
      endProgress();
      showOnlyTiles(false);
      token++;
      // A detail selection can retire a tile batch while its requests are
      // pending. Its old completion cannot clear the status after an abort.
      if (inflight.size && state.mapDetailPending && !state.mapDetailPendingUrl) {
        state.mapDetailPending = false;
        context.setStatus('');
      }
      release(new Set());
      if (retryTimer) { stopLater(retryTimer); retryTimer = null; }
      activeKey = ''; groupKey = ''; quickKey = '';
      layer?.remove(); layer = null; group = null; partial = null; interim = null; building = null;
      fitRaster?.remove(); fitRaster = null; fitRasterKey = ''; fitPictures = null;
      state.mapViewportDrawing = null;
      state.mapTilesLost = false;
    }

    function dispose() {
      disposed = true; clear(); gpu?.dispose();
      if (!pane) node('map-tile-progress')?.remove?.();
      doc.removeEventListener?.('cartovox:map-moved', restoreFitPreview);
      doc.removeEventListener?.('cartovox:map-turned', turnSheet);
      for (const entry of cache.values()) if (entry.url) context.URL.revokeObjectURL(entry.url);
      cache.clear(); cacheBytes = 0;
    }

    function trim(keep) {
      for (const [key, entry] of cache) {
        if (cacheBytes <= CACHE_BYTES) break;
        if (keep.has(key)) continue;
        if (entry.url) context.URL.revokeObjectURL(entry.url);
        cacheBytes -= entry.bytes; cache.delete(key);
      }
    }

    const slots = (globalThis.navigator?.hardwareConcurrency || 8) <= SMALL_COMPUTER_CORES
      ? SMALL_COMPUTER_REQUESTS : Infinity;
    const ask = limited((address, options) => context.fetch(address, options), slots);

    async function readTile(url, signal, revision, bundled) {
      const addresses = bundled || url.endsWith('&kind=ink') ? [url] : [url, `${url}&kind=geography`];
      const responses = await Promise.all(addresses.map(address => ask(address, { signal })));
      // Redirected to a newer revision: the entire batch must follow.
      const landed = responses.map(landedRevision).find(rev => rev && rev !== revision);
      if (landed) throw Object.assign(new Error(), { revision: landed });
      if (responses.some(response => !response.ok)) throw Error('Map detail unavailable');
      const [raster, vectors] = responses;
      if (url.endsWith('&kind=ink')) return [null, await raster.json()];
      if (url.endsWith('&kind=streams')) return [null, raster.status === 204 ? null : await raster.json()];
      if (!bundled) return Promise.all([raster.blob(), vectors.json()]);
      if (raster.status === 204) {
        return readTile(url.slice(0, -'&kind=bundle'.length), signal, revision, false);
      }
      const body = await raster.blob();
      if (body.size <= 4) throw Error('Map detail unavailable');
      const inkEnd = 4 + new DataView(await body.slice(0, 4).arrayBuffer()).getUint32(0);
      if (inkEnd >= body.size) throw Error('Map detail unavailable');
      const geography = JSON.parse(await body.slice(4, inkEnd).text());
      // Tiles are WebP (world/map_tiles.py TILE_SUFFIX); a PNG starts 0x89.
      const first = new Uint8Array(await body.slice(inkEnd, inkEnd + 1).arrayBuffer())[0];
      return [body.slice(inkEnd, body.size, first === 0x89 ? 'image/png' : 'image/webp'), geography];
    }

    /* A tile's drawing: held, on its way (asked for by this batch or one it
       replaced), or asked for now. */
    function drawing(url, revision, bundled) {
      if (cache.has(url)) {
        const entry = cache.get(url); cache.delete(url); cache.set(url, entry);
        return Promise.resolve(entry);
      }
      const running = inflight.get(url);
      if (running) return running.promise;
      const controller = new context.AbortController();
      const signal = controller.signal;
      const job = { controller, promise: null };
      job.promise = (async () => {
        const [blob, geography] = await readTile(url, signal, revision, bundled);
        if (signal.aborted) throw Error('Map request replaced');
        const entry = { url: blob ? context.URL.createObjectURL(blob) : null,
          // Budget decoded RGBA pixels as well as held compressed data.
          geography, bytes: (blob ? 516 * 516 * 4 + blob.size : 0) + JSON.stringify(geography).length * 2 };
        // A batch can contain the same wrapped tile twice. Keep one URL.
        if (cache.has(url)) {
          if (entry.url) context.URL.revokeObjectURL(entry.url);
          return cache.get(url);
        }
        cache.set(url, entry); cacheBytes += entry.bytes;
        return entry;
      })();
      const done = () => { if (inflight.get(url) === job) inflight.delete(url); };
      job.promise.then(done, done);
      inflight.set(url, job);
      return job.promise;
    }

    /* Requests no batch on screen wants any more are aborted; the rest run on. */
    function release(keep) {
      for (const [url, job] of [...inflight]) {
        if (keep.has(url)) continue;
        job.controller.abort();
        inflight.delete(url);
      }
    }

    function inkStroke(path, casing = false) {
      const element = doc.createElementNS(SVG, 'path');
      element.setAttribute('d', path.d);
      element.setAttribute('fill', 'none');
      element.setAttribute('stroke', casing ? '#244354' : path.colour);
      element.setAttribute('stroke-opacity', casing ? '0.65' : String(Number.isFinite(path.opacity) ? path.opacity : 1));
      const width = Math.min(4, Math.max(0.35, Number(path.width) || 0.7) + (casing ? 0.65 : 0));
      if (path.dash) element.setAttribute('stroke-dasharray', path.dash.join(' '));
      element.dataset.inkWidth = width;
      element.setAttribute('stroke-linecap', 'round');
      element.setAttribute('stroke-linejoin', 'round');
      element.setAttribute('vector-effect', 'non-scaling-stroke');
      element.dataset.geography = path.kind;
      return element;
    }

    async function tileNode(tile, entry) {
      const div = doc.createElement('div'); div.className = 'map-sharp-tile';
      Object.assign(div.style, { left: `${tile.left * 100}%`, top: `${tile.top * 100}%`,
        width: `${tile.width * 100}%`, height: `${tile.height * 100}%` });
      // Decoded before it is shown, so a tile never appears half drawn.
      const decoded = entry.url && doc.createElement('img');
      if (decoded) {
        decoded.src = entry.url;
        if (decoded.decode) await decoded.decode();
      }
      const svg = doc.createElementNS(SVG, 'svg');
      svg.setAttribute('viewBox', '0 0 512 512');
      svg.setAttribute('preserveAspectRatio', 'none');
      // The picture runs `bleed` pixels under its neighbours
      // (world/map_tiles.py BLEED): butted exactly, two tiles' soft edges
      // let the sea through between them, a hairline grid over the map.
      const bleed = Math.max(0, Number(entry.geography.bleed) || 0);
      // The picture is drawn in the ink's own SVG, not as an <img> beside
      // it. A tile is laid out inside the map's zoomed stage, at a sixteenth
      // of its size on screen at 16x, and the browser snapped the <img> to
      // whole pixels there while the SVG's paths kept their fractions: the
      // coast's ink sat up to six screen pixels off its land. In one SVG
      // they share one transform.
      if (entry.url) {
        const image = doc.createElementNS(SVG, 'image');
        image.setAttribute('href', entry.url);
        image.setAttribute('x', String(-bleed));
        image.setAttribute('y', String(-bleed));
        image.setAttribute('width', String(512 + 2 * bleed));
        image.setAttribute('height', String(512 + 2 * bleed));
        image.setAttribute('preserveAspectRatio', 'none');
        image.dataset.mapTilePicture = '';
        svg.appendChild(image);
      }
      // The ink stays inside its own tile, or a coast crossing the seam is
      // inked twice where the pictures overlap.
      const ink = doc.createElementNS(SVG, 'svg');
      for (const [name, value] of [['x', '0'], ['y', '0'], ['width', '512'], ['height', '512'],
        ['viewBox', '0 0 512 512'], ['overflow', 'hidden']]) ink.setAttribute(name, value);
      // The polygon is tile-local. The default SVG reference box follows
      // the paths, which can extend far past this tile or leave parts empty.
      if (entry.geography.limb_clip) ink.style.clipPath = `${entry.geography.limb_clip} view-box`;
      svg.appendChild(ink);
      const flow = [];
      const paths = (entry.geography.paths || []).filter(path => {
        if (!Number.isInteger(path.flow_id)) return true;
        flow.push(path);
        return false;
      });
      const rivers = paths.filter(path => path.kind === 'rivers');
      // Casing before every core keeps confluences from cutting one another.
      let drawn = 0;
      for (const path of [...paths.filter(path => path.kind !== 'rivers'), ...rivers, ...rivers]) {
        const casing = drawn >= paths.length - rivers.length && drawn < paths.length;
        drawn += 1;
        ink.appendChild(inkStroke(path, casing));
      }
      div.append(svg);
      return {node: div, decoded, bleed, flow, limb: entry.geography.limb_clip};
    }

    /* Projected streamlines are traced once and sent to every tile they
       touch. Stroke them once too: separately antialiased tile clips leave
       a pale join even where both halves describe the same stroke. */
    function weatherInk(batch, nodes) {
      const lines = new Map();
      const first = batch.tiles[0];
      const left = first.left, top = first.top;
      const right = Math.max(...batch.tiles.map(tile => tile.left + tile.width));
      const bottom = Math.max(...batch.tiles.map(tile => tile.top + tile.height));
      const coverage = [];
      for (const [index, tile] of batch.tiles.entries()) {
        const {flow, limb} = nodes[index];
        const x = (tile.left - left) * batch.width;
        const y = (tile.top - top) * batch.height;
        // The clip is one filled path, so shared edges have no coverage
        // gap. Its exterior follows the same tile-local projection limb.
        const outline = limb ? limb.slice(8, -1).split(',').map(pair => {
          const [px, py] = pair.trim().split(/\s+/).map(parseFloat);
          return [x + px * 5.12, y + py * 5.12];
        }) : [[x, y], [x, y + 512], [x + 512, y + 512], [x + 512, y]];
        coverage.push(`M${outline.join('L')}Z`);
        for (const path of flow) {
          if (!lines.has(path.flow_id)) lines.set(path.flow_id, {path, x, y});
        }
      }
      const div = doc.createElement('div');
      div.className = 'map-sharp-weather-ink';
      Object.assign(div.style, {left: `${left * 100}%`, top: `${top * 100}%`,
        width: `${(right - left) * 100}%`, height: `${(bottom - top) * 100}%`});
      const svg = doc.createElementNS(SVG, 'svg');
      svg.setAttribute('viewBox', `0 0 ${(right - left) * batch.width} ${(bottom - top) * batch.height}`);
      svg.setAttribute('preserveAspectRatio', 'none');
      const clip = doc.createElementNS(SVG, 'clipPath');
      clip.id = `map-weather-clip-${++weatherClipId}`;
      const outline = doc.createElementNS(SVG, 'path');
      outline.setAttribute('d', coverage.join(''));
      clip.appendChild(outline);
      svg.appendChild(clip);
      const ink = doc.createElementNS(SVG, 'g');
      ink.setAttribute('clip-path', `url(#${clip.id})`);
      for (const id of [...lines.keys()].sort((a, b) => a - b)) {
        const {path, x, y} = lines.get(id);
        const line = inkStroke(path);
        line.setAttribute('transform', `translate(${x} ${y})`);
        ink.appendChild(line);
      }
      svg.appendChild(ink);
      div.appendChild(svg);
      return div;
    }

    /* Ink keeps its width on screen whatever the map's CSS zoom. A group
       is laid out at its own scale (fit), so only the zoom since is undone. */
    function ink(root) {
      const zoom = Math.max(.1, state.mapZoom || 1);
      for (const path of root.querySelectorAll('[data-ink-width]')) {
        const scale = Number(path.closest('.map-sharp-group')?.dataset.scale) || 1;
        const width = String(Number(path.dataset.inkWidth) * scale / zoom);
        if (path.getAttribute('stroke-width') !== width) path.setAttribute('stroke-width', width);
      }
      if (root === layer) layer.dataset.inkZoom = String(state.mapZoom || 1);
    }

    /* The tiles are laid out at the size they are seen, not at the stage's.
       The stage is scaled by the zoom, so laid out in it a tile at 16x was a
       sixteenth of its size on screen and at 3,500x a 3,500th, and the
       browser rounds the box of each tile's SVG to its own pixels there: up
       to half a pixel, which the zoom made eight screen pixels at 16x and
       hundreds at street scale. A group as large as the plate is on screen,
       scaled back down by the zoom, rounds to screen pixels instead. Its
       size stops short of the browser's layout limit (33 million pixels). */
    const LAYOUT_LIMIT = 16e6;
    function position(target, scale, x, y) {
      const left = (Math.round(x) - x) * 100, top = (Math.round(y) - y) * 100;
      target.style.transform = `scale(${1 / scale}) translate(${left}%, ${top}%) var(--map-raster-depth, scale(1))`;
    }

    function fit(target, rect, shift = 0, shiftY = 0) {
      const scale = Math.max(1, Math.min(state.mapZoom || 1,
        LAYOUT_LIMIT / Math.max(rect.width, rect.height, 1)));
      Object.assign(target.style, { inset: 'auto', left: '0px', top: '0px',
        width: `${rect.width * scale}px`, height: `${rect.height * scale}px`,
        transformOrigin: '0 0' });
      position(target, scale, shift, shiftY);
      target.dataset.scale = String(scale);
    }

    function layout() {
      const image = elements.activeMapImg, view = context.currentMapView();
      const source = view?.resolution?.source_dimensions;
      if (!image || !source) return null;
      const frame = view.geo_frame;
      // The compared picture is fitted to the plate in fractions of a pixel
      // (map-extras.js fitToPlate), which the offsets round away: half a
      // pixel the zoom made three at 6x, beside the map's own tiles.
      const exact = side => (pane ? Number.parseFloat(image.style?.[side]) : NaN);
      const box = { left: exact('left'), top: exact('top'), width: exact('width'), height: exact('height') };
      if (!Object.values(box).every(Number.isFinite)) Object.assign(box, {
        left: image.offsetLeft, top: image.offsetTop, width: image.offsetWidth, height: image.offsetHeight });
      const dimensions = image.complete && image.naturalWidth
        ? { width: image.naturalWidth, height: image.naturalHeight }
        : view.flat ? source : { width: source.width, height: source.width / (projection?.describe?.(projection?.activeId?.()).aspect || 2) };
      return geometry.geoRect(box, dimensions.width, dimensions.height, frame);
    }

    async function render(view = context.currentMapView()) {
      if (disposed || !eligible(view)) { clear(); return false; }
      const image = elements.activeMapImg, viewport = node('map-viewport');
      let rect = layout();
      // An image the page has not laid out yet has no box to place the
      // plate in. That is a map still being placed, not one with nothing to
      // draw: answering false here let the first request of a busy page
      // fall back to the plain map for good, never sharpened.
      if (!rect || !viewport) return 'unplaced';
      const imageBox = image.getBoundingClientRect();
      const source = view.resolution.source_dimensions;
      const dimensions = image.complete && image.naturalWidth
        ? { width: image.naturalWidth, height: image.naturalHeight }
        : view.flat ? source : { width: source.width, height: source.width / (projection?.describe?.(projection?.activeId?.()).aspect || 2) };
      const fitted = geometry.geoRect(imageBox, dimensions.width, dimensions.height, view.geo_frame);
      const viewportBox = context.viewportBox?.() || viewport.getBoundingClientRect();
      const dpr = context.devicePixelRatio();
      const latitude = view.flat ? projection?.centreLatitude?.() || 0 : 0;
      const choosing = { plate: fitted, viewport: viewportBox, zoom: state.mapZoom,
        centre: projection?.centreLongitude?.() || 0, latitude, levelOffsets: view.resolution.tiles.level_offsets,
        maxLevel: view.resolution.tiles.max_level };
      let batch = visibleTiles({ ...choosing, dpr });
      // A zoom not yet rested at is drawn for QUICK_DPR first (a quarter of
      // the tiles at Retina), and web/map-detail.js asks for the screen's
      // own level once it rests (refineWanted). A view opened afresh, with
      // nothing of it on screen, is asked for at the screen's level at once:
      // with the tiles held on disk (the usual open), a QUICK_DPR pass first
      // made the opening sharp 0.4 s later.
      let levelDpr = dpr;
      // The field grid is already resident at every zoom. Go directly
      // to native DPR instead of a second ink pass after 250 ms.
      if (batch && !resident() && dpr > QUICK_DPR && group && groupView === view.id
        && !(settledView === view.id && settledZoom === (state.mapZoom || 1))) {
        const lighter = visibleTiles({ ...choosing, dpr: QUICK_DPR });
        if (lighter && lighter.level < batch.level) { batch = lighter; levelDpr = QUICK_DPR; }
      }
      // A map with no size on screen yet is still being laid out, which is
      // not the same as a map with no tiles to draw: say which.
      if (!batch) return fitted.width > 0 && fitted.height > 0 ? false : 'unplaced';
      const stage = node('map-container');
      const projectionId = view.flat ? 'equirectangular' : projection?.activeId?.() || 'equirectangular';
      const fullFit = !pane && fullFitCoverage(batch, fitted, viewportBox, projectionId);
      if (fullFit) {
        const stageBox = stage.getBoundingClientRect();
        rect = {left: fitted.left - stageBox.left, top: fitted.top - stageBox.top,
          width: fitted.width, height: fitted.height};
      }
      if (!layer) {
        layer = doc.createElement('div'); layer.className = context.layerClass || 'map-sharp-layer';
        layer.setAttribute('aria-hidden', 'true');
      }
      // A translation, not left and top: a layout offset is rounded, and past
      // the deep zoom (town plans) that fraction of a pixel is a street.
      Object.assign(layer.style, { left: '0px', top: '0px', translate: `${rect.left}px ${rect.top}px`,
        width: `${rect.width}px`, height: `${rect.height}px` });
      // Every group on screen follows the plate: the published one, the
      // coarser stand-in and the tiles of a batch still coming.
      for (const target of new Set([...(layer.childNodes || []), group, partial, interim].filter(Boolean))) {
        const meta = groups.get(target);
        if (meta) fit(target, rect, batch.offset - meta.offset, batch.offsetY - meta.offsetY);
      }
      // Thousands of paths: rewrite them only when the zoom has changed, not
      // on every request a pan settles into.
      if (layer.dataset.inkZoom !== String(state.mapZoom || 1)) ink(layer);
      const cap = view.resolution.tiles;
      const revision = revisionOf(view);
      const camera = movedCamera;
      const imageSource = image.currentSrc;
      const canCover = () => fullFit && camera === movedCamera && state.mapZoom === 1
        && image.currentSrc === imageSource
        && prepareFitRaster(batch, fitted, viewport, viewportBox, stage, dpr);
      const sourceUrl = new URL(context.mapViewUrl(view), 'http://atlas.local');
      const params = new URLSearchParams(sourceUrl.search);
      for (const key of Array.from(params.keys())) {
        // The map's classes and overlays, a painted measure's property and
        // gradient, and a seasonal view's season (world/map_tile_views.py).
        if (!['include', 'rivers', 'lakes', 'graticule', 'variant', 'palette', 'season', 'ring'].includes(key)) params.delete(key);
      }
      const choices = view.id === 'relief' ? '' : '&' + params.toString();
      const fieldKey = cap.endpoint + ':' + view.id + ':' + revision + choices;
      params.set('view', view.id); params.set('rev', revision);
      params.set('projection', projectionId);
      const useGpu = gpu?.enabled(view, projectionId, fieldKey);
      const addresses = within => within.tiles.map(tile => {
        const next = new URLSearchParams(params); next.set('level', within.level);
        next.set('x', tile.x); next.set('y', tile.y);
        if (cap.bundle || useGpu) next.set('kind', useGpu ? 'ink' : 'bundle');
        return `${cap.endpoint}?${next}`;
      });
      const urls = addresses(batch);
      const key = JSON.stringify([urls, batch.tiles[0].left, batch.tiles[0].top, rect.width, rect.height]);
      // The batch that just failed, still in its wait: the tiles on screen
      // stay, and it is asked for again once the wait is over.
      if (key === failedKey && Date.now() < retryAt) return true;
      if (activeKey === key) {
        if (groupKey === key) {
          if (nativeBacking && backingCamera !== camera && viewport.classList?.contains('is-close-zoom')
              && !state.isPanning && !state.zoomDrag) {
            // WebKit can retain the previous backing on a transformed
            // group even after a new camera comes to rest. Reparent its
            // decoded tiles into a fresh backing in one turn, without a
            // frame with the layer off or a second tile request.
            const fresh = group.cloneNode(false);
            fresh.append(...group.childNodes);
            group.replaceWith(fresh);
            if (groups.has(group)) groups.set(fresh, groups.get(group));
            group = fresh;
            backingCamera = camera;
          }
          showOnlyTiles(canCover());
          announceNativeDrawing(view.id, batch.zoom);
        }
        // Past the finest level a deeper zoom fetches nothing new, but the
        // cells are larger on screen and the honesty line says by how much.
        if (state.mapViewportDrawing && state.mapViewportDrawing.shownZoom !== state.mapZoom) {
          state.mapViewportDrawing.shownZoom = state.mapZoom;
          context.updateResolutionBadge(view);
        }
        return true;
      }
      showOnlyTiles(false);
      activeKey = key;
      const mine = ++token;
      if (retryTimer) { stopLater(retryTimer); retryTimer = null; }
      // A long zoom in (the whole world to a coast) wants some sixty tiles
      // at the new level, and nothing sharper showed until the last of them
      // came: seconds of the coarse ground magnified into blocks. The view
      // two levels coarser is a sixteenth of the tiles; it is asked for
      // first and shows within a moment, then the full level over it.
      const shownLevel = group && groupView === view.id ? groups.get(group)?.level ?? -1 : -1;
      let coarse = null;
      if (!useGpu && batch.level >= 4 && batch.level - 2 > shownLevel) {
        coarse = visibleTiles({ ...choosing, dpr: levelDpr / 4, maxLevel: batch.level - 2 });
        if (!coarse?.tiles.length || coarse.level >= batch.level) coarse = null;
      }
      const coarseUrls = coarse ? addresses(coarse) : [];
      // Requests this view still wants run on; the rest are let go.
      const streams = level => {
        if (!useGpu || projectionId !== 'equal-earth' || level > 4 || level > cap.max_level) return null;
        const query = new URLSearchParams(params);
        query.set('level', level);
        query.set('kind', 'streams');
        return `${cap.endpoint}?${query}`;
      };
      const streamUrl = streams(batch.level);
      release(new Set([...urls, ...coarseUrls, streamUrl]));
      // Tiles are shown as they come, over what is on screen, except for a
      // curved map's whole fit, which replaces the preview only complete
      // (two coverings of the limb's edge pixels draw a darker rim).
      const progressive = !fullFit && !useGpu;
      const layerUp = () => { if (layer.parentNode !== stage) stage.appendChild(layer); };
      const groupFor = (within, rank) => {
        const element = doc.createElement('div'); element.className = 'map-sharp-group';
        groups.set(element, { level: within.level, offset: within.offset, offsetY: within.offsetY });
        // Finer ground lies over coarser: a zoom out keeps the sharper
        // tiles it has over the coarser batch coming in under them.
        element.style.zIndex = String(2 * within.level + rank);
        return element;
      };
      // The previous batch, if it never finished, stays as ground under
      // this one with whatever tiles it drew; an older one goes.
      if (building && building !== group) {
        if (building.childNodes?.length) {
          if (partial && partial !== building) partial.remove?.();
          partial = building;
        } else {
          building.remove?.();
        }
      }
      const ready = groupFor(batch, 1);
      building = ready;
      let stand = null;
      if (coarse) {
        interim?.remove?.();
        stand = interim = groupFor(coarse, 0);
      }
      if (progressive) {
        for (const target of [stand, ready].filter(Boolean)) {
          fit(target, rect);
          layer.appendChild(target);
        }
        layerUp();
      }
      state.mapDetailPending = true;
      context.setStatus(t('Sharpening the visible map…'));
      // Tiles of this view already on screen: a zoom or pan sharpening them.
      startProgress(mine, view, urls.length, !(group && groupKey && groupView === view.id));
      // The middle of the view first: the eye is there, and a pan that
      // follows keeps most of it.
      const middleX = (viewportBox.left + viewportBox.width / 2 - fitted.left) / fitted.width;
      const middleY = (viewportBox.top + viewportBox.height / 2 - fitted.top) / fitted.height;
      const distance = tile => Math.hypot(tile.left + tile.width / 2 - middleX,
        (tile.top + tile.height / 2 - middleY) * 0.5);
      const jobs = [
        ...(coarse ? coarse.tiles.map((tile, index) => ({ tile, url: coarseUrls[index], target: stand, main: false })) : []),
        ...batch.tiles.map((tile, index) => ({ tile, url: urls[index], index, target: ready, main: true }))
          .sort((a, b) => distance(a.tile) - distance(b.tile)),
      ];
      let next = 0, stopped = false, ground, courses;
      const nodes = new Array(batch.tiles.length);
      const live = () => mine === token && !stopped;
      // One failed request is asked for again once before the batch fails.
      async function fetchTile(url) {
        try {
          return await drawing(url, revision, cap.bundle);
        } catch (error) {
          if (error?.revision || !live()) throw error;
          await new Promise(done => later(done, TILE_RETRY_MS));
          if (!live()) throw error;
          return drawing(url, revision, cap.bundle);
        }
      }
      async function worker() {
        while (next < jobs.length && live()) {
          const job = jobs[next++];
          let entry;
          try {
            if (courses || (ground && !ground.ink)) {
              entry = {url:null, geography:courses?.[`${job.tile.x},${job.tile.y}`] || {}};
            } else entry = await fetchTile(job.url);
          } catch (error) {
            // The coarser stand-in is a courtesy: the view goes without it.
            if (!job.main) continue;
            throw error;
          }
          if (!live()) return;
          const made = await tileNode(job.tile, entry);
          if (!live()) return;
          if (job.main) { nodes[job.index] = made; stepProgress(mine); }
          if (progressive && job.target) {
            job.target.appendChild(made.node);
            ink(made.node);
          }
        }
      }
      try {
        // Upload native fields once per revision. Never publish river
        // ink alone, or mix picture and field tiles across one batch.
        ground = useGpu && await gpu.prepare(cap.endpoint, revision, view.id, choices);
        if (!live()) return true;
        if (streamUrl && ground.ink === 'streams') {
          courses = (await drawing(streamUrl, revision, true)).geography;
          if (!live()) return true;
        }
        // Bundles use a single connection. Keep the browser's six HTTP/1
        // slots busy while the server bounds native drawing independently.
        const workers = Math.min(cap.bundle ? 6 : 4, jobs.length);
        await Promise.all(Array.from({ length: workers }, worker));
        if (mine !== token || !eligible(view)) {
          endProgress(mine);
          return true;
        }
        endProgress(mine);
        if (useGpu) ready.appendChild(gpu.draw(batch, projectionId, ground.width, fitted, dpr));
        ready.append(...nodes.map(tile => tile.node));
        if (nodes.some(tile => tile.flow.length)) ready.appendChild(weatherInk(batch, nodes));
        // Drawn while they loaded, perhaps at a zoom that has since moved on.
        fit(ready, rect);
        ink(ready);
        // The complete batch is the view: the ground it covered goes.
        layer.replaceChildren(ready);
        report(useGpu ? 'gpu' : gpu?.outcome(fieldKey) || 'view');
        layerUp();
        partial = null; interim = null; building = null;
        if (view.id === 'civilization' && !pane) {
          doc.defaultView?.AtlasMapSharpen?.settlementPlaces(doc, ready, batch.tiles,
            urls.map(url => cache.get(url)?.geography));
        }
        group = ready; groupOffset = batch.offset; groupOffsetY = batch.offsetY; groupKey = key; groupView = view.id;
        quickKey = levelDpr < dpr ? key : '';
        // Drawn at the screen's own pixels: pans at this zoom stay so.
        if (!quickKey) { settledZoom = batch.zoom || 1; settledView = view.id; }
        backingCamera = camera;
        fitPictures = fullFit && !useGpu ? nodes : null;
        fitRasterKey = '';
        // Two partially covered pixels at the same limb combine to more
        // coverage than the projected world has. Paint only the decoded
        // fit tiles where they can replace the complete underlying plate.
        showOnlyTiles(canCover());
        layer.dataset.inkZoom = String(state.mapZoom || 1);
        layer.dataset.level = batch.level;
        layer.dataset.cached = String(urls.length > 0 && urls.every(url => cache.has(url)));
        const columns = Number(view.resolution.simulation_dimensions?.width);
        state.mapViewportDrawing = { width: batch.width, height: batch.height,
          tileSize: 512, tiles: nodes.length, view: view.id, revision,
          // What the honesty line reports: how large a saved cell is on
          // screen, and whether class edges were drawn between cells.
          cellPixels: columns > 0 ? fitted.width / columns : null,
          zoom: state.mapZoom || 1, shownZoom: state.mapZoom || 1,
          classEdges: useGpu ? ground.classEdges :
            urls.map(url => cache.get(url)?.geography?.class_edges).find(Boolean) || null };
        state.mapDetailPending = false;
        if (camera === movedCamera) announceNativeDrawing(view.id, batch.zoom);
        if (view.id === 'civilization' && doc.defaultView?.CustomEvent) {
          doc.dispatchEvent(new doc.defaultView.CustomEvent('cartovox:map-sharpened'));
        }
        failures = 0; failedKey = ''; state.mapTilesLost = false;
        context.setStatus(t('Visible map sharp')); context.hideStatusSoon();
        context.updateResolutionBadge(view);
        context.updateDrawingActions(view, { url: context.mapViewUrl(view), original: true,
          scale: context.originalScale(view) });
        trim(new Set([...urls, streamUrl]));
        // The native grid is already resident. Only the courses can change
        // at 2×. Fetch that one bounded neighbouring level while idle.
        const ahead = courses && batch.zoom === 1 && streams(batch.level + 1);
        if (ahead && !cache.has(ahead) && !win.navigator?.connection?.saveData) {
          const prefetch = () => {
            if (live() && !doc.hidden) drawing(ahead, revision, true).catch(() => {});
          };
          if (win.requestIdleCallback) win.requestIdleCallback(prefetch, {timeout:150});
          else later(prefetch, 50);
        }
        // The camera can move while this group decodes. Replan against the
        // published group: the same key reuses its complete coverage and
        // announces the current camera, while new coverage is fetched.
        const movedWithoutScheduledView = camera !== movedCamera && !state.mapDetailDebounceTimer;
        if (movedWithoutScheduledView || (fullFit && image.currentSrc !== imageSource)) {
          return render(view);
        }
      } catch (error) {
        stopped = true;
        endProgress(mine);
        if (mine !== token) return true;
        showOnlyTiles(false);
        release(new Set()); activeKey = ''; state.mapDetailPending = false;
        if (error?.revision && error.revision !== revision) {
          // The tiles on screen stay until the new revision's are ready.
          moved.set(view.id, { from: cap.revision, to: error.revision });
          return render(view);
        }
        if (useGpu) {
          gpu.reject(fieldKey, error);
          return render(view);
        }
        // The tiles already on screen stay: they are whole, laid on the
        // plate, and sharper than the saved map under them. Clearing them
        // on one failed batch turned a sharp view blurry at rest, for good
        // (Delta V16 tester: "it almost puts the high res then defaults back
        // to blurry"). The batch is asked for again after a wait, on its own
        // (it waited for the next move, and a map left alone stayed blurry);
        // after TRIES in a row this revision is given up for the whole-map
        // drawing, and either way the resolution line says so.
        failures += 1;
        failedKey = key;
        retryAt = Date.now() + RETRY_MS * failures;
        if (failures >= TRIES) {
          clear();
          failedRevision = `${view.id}:${revision}`;
        } else {
          retryTimer = later(() => {
            retryTimer = null;
            const now = context.currentMapView?.();
            if (!disposed && now?.id === view.id && eligible(now)) render(now);
          }, retryAt - Date.now() + 20);
        }
        if (group) {
          context.setStatus('');
        } else {
          context.setStatus(t('Could not sharpen this region; showing the saved map'), 'error');
        }
        state.mapTilesLost = true;
        context.updateResolutionBadge(view);
      }
      return true;
    }

    /* Whether the view on screen was drawn for QUICK_DPR and wants the
       screen's own level once the map rests (web/map-detail.js). */
    function refineWanted() {
      return Boolean(quickKey) && quickKey === groupKey && activeKey === groupKey;
    }

    /* The map rests at its zoom: from now on it is drawn at the screen's
       own pixels, pans included, until the zoom changes. */
    function settle() {
      settledZoom = state.mapZoom || 1; settledView = groupView || '';
    }

    return Object.freeze({ eligible, render, clear, dispose, refineWanted, settle, resident,
      layer: () => layer });
  }
  return { create, visibleTiles, fullFitCoverage, limited, CACHE_BYTES, QUICK_DPR };
}));

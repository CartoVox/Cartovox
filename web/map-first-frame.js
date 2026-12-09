/* The World map's first frame, as one picture: the map a finished build
   lands on, for the build reveal's last picture (generation-runner.js).

   The reveal used to end on the Landmarks sheet, a pale atlas page in
   another projection with names too small to read, and then opened a
   different map. This draws the World map itself: the view it opens on,
   in its projection, turn, style and shallows, from the same tiles and the
   same coast and river ink the map lays (map-tiles.js), at the reveal's
   own device pixels. The names are left to the map, where they can be
   read. Nothing is saved: the picture is a blob for this page only. */
(function attachAtlasMapFirstFrame(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapFirstFrame = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapFirstFrameModule() {
  'use strict';

  const TILE = 512;
  /* The widest picture drawn, in device pixels: a 5K screen's reveal. */
  const MAX_WIDTH = 4096;
  /* The tile request's own keys the map keeps from the view's address
     (map-tiles.js render). */
  const KEPT = ['include', 'rivers', 'lakes', 'graticule', 'variant', 'palette', 'season', 'ring'];
  /* A river's casing, as the map draws it under every core. */
  const CASING = { colour: '#244354', opacity: 0.65, extra: 0.65 };

  /* The tile requests for a sheet `width` x `height` CSS pixels at `dpr`,
     or null when the view has no tiles to draw. */
  function plan({ view, address, projection = 'equirectangular', centre = 0,
    width, height, dpr = 1, visibleTiles }) {
    const cap = view?.resolution?.tiles;
    if (!cap?.endpoint || !(width > 0 && height > 0) || typeof visibleTiles !== 'function') return null;
    if (view.layout && view.layout !== 'world-map') return null;
    const sheet = { left: 0, top: 0, width, height };
    const batch = visibleTiles({ plate: sheet, viewport: sheet, zoom: 1, dpr, centre,
      levelOffsets: cap.level_offsets, maxLevel: cap.max_level });
    if (!batch) return null;
    const source = new URL(String(address || view.url || ''), 'http://atlas.local');
    const params = new URLSearchParams();
    for (const [key, value] of source.searchParams) if (KEPT.includes(key)) params.set(key, value);
    params.set('view', view.id); params.set('rev', cap.revision); params.set('level', batch.level);
    params.set('projection', view.flat ? 'equirectangular' : (projection || 'equirectangular'));
    return batch.tiles.map(tile => {
      const next = new URLSearchParams(params);
      next.set('x', tile.x); next.set('y', tile.y);
      return { ...tile, url: `${cap.endpoint}?${next}` };
    });
  }

  /* The map's ink in one tile, as map-tiles.js tileNode lays it: the
     coasts and lakes, then every river's casing, then their cores. Widths
     are screen pixels, as the map's non-scaling strokes are. */
  function paintInk(ctx, paths, scale, dpr, Path) {
    const rivers = paths.filter(path => path.kind === 'rivers');
    const rest = paths.filter(path => path.kind !== 'rivers');
    const stroke = (path, casing) => {
      const width = Math.min(4, Math.max(0.35, Number(path.width) || 0.7) + (casing ? CASING.extra : 0));
      ctx.strokeStyle = casing ? CASING.colour : path.colour;
      ctx.globalAlpha = casing ? CASING.opacity : (Number.isFinite(path.opacity) ? path.opacity : 1);
      ctx.lineWidth = (width * dpr) / scale;
      ctx.stroke(new Path(path.d));
    };
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    rest.forEach(path => stroke(path, false));
    rivers.forEach(path => stroke(path, true));
    rivers.forEach(path => stroke(path, false));
    ctx.globalAlpha = 1;
  }

  /* Draws the sheet; resolves to a canvas `width` x `height` CSS pixels
     at `dpr`, or null when the view has no tiles. Throws when a tile
     cannot be had: the caller keeps the picture it has. */
  async function draw(options) {
    const win = options.window || globalThis;
    const doc = options.document || win.document;
    const request = options.fetch || ((...args) => win.fetch(...args));
    const dpr = Math.max(1, Number(options.dpr) || 1);
    let { width, height } = options;
    if (width * dpr > MAX_WIDTH) {
      height = height * MAX_WIDTH / (width * dpr);
      width = MAX_WIDTH / dpr;
    }
    const tiles = plan({ ...options, width, height, dpr });
    if (!tiles?.length) return null;
    const canvas = doc.createElement('canvas');
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    const ctx = canvas.getContext('2d');
    const fetched = await Promise.all(tiles.map(async tile => {
      const [raster, vectors] = await Promise.all([
        request(tile.url, { credentials: 'same-origin' }),
        request(`${tile.url}&kind=geography`, { credentials: 'same-origin' }),
      ]);
      if (!raster.ok || !vectors.ok) throw new Error(String(raster.ok ? vectors.status : raster.status));
      const [picture, geography] = await Promise.all([
        win.createImageBitmap(await raster.blob()), vectors.json()]);
      return { tile, picture, geography };
    }));
    for (const { tile, picture, geography } of fetched) {
      const x = tile.left * canvas.width;
      const y = tile.top * canvas.height;
      const w = tile.width * canvas.width;
      const h = tile.height * canvas.height;
      const scale = w / TILE;
      const bleed = Math.max(0, Number(geography.bleed) || 0);
      ctx.save();
      ctx.beginPath();
      ctx.rect(x, y, w, h);
      ctx.clip();
      ctx.drawImage(picture, x - bleed * scale, y - bleed * (h / TILE),
        w + 2 * bleed * scale, h + 2 * bleed * (h / TILE));
      ctx.translate(x, y);
      ctx.scale(scale, h / TILE);
      paintInk(ctx, geography.paths || [], scale, dpr, win.Path2D);
      ctx.restore();
      picture.close?.();
    }
    return canvas;
  }

  return { plan, draw, paintInk, MAX_WIDTH };
}));

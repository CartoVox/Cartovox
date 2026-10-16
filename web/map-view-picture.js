/* The map as it is on screen, as one PNG: what the Export menu's chip for
   the projection on screen saves.

   A tester saved the biomes and got a grid they had not turned on, and in
   the Stretched projection the export offered every projection except the
   one on screen. The other chips draw a fresh sheet in their projection;
   this one saves the screen: the open map in its projection exactly as
   shown (the 3:2 Mercator cut at 76°, not the square web sheet) and its
   turn, its look (style, shallows, rivers) and the classes and overlays of
   a data map, all drawn by the server as the viewer asks for them; then,
   here, the Grid only while it is on.

   The picture is drawn at twice the simulation grid where the world can be
   drawn denser, so it is never coarser than the map on screen. Measuring
   lines and edits still in progress are not part of the map and are left
   out. The file is saved through a blob download, which is the one way a
   file leaves the desktop app's web view. */
(function attachAtlasMapViewPicture(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapViewPicture = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapViewPictureModule() {
  'use strict';

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  /* The grid's ink, as web/survey-sheet.css draws it on screen. */
  const GRID_INK = Object.freeze({ lines: 'rgba(244, 236, 216, 0.42)', major: 'rgba(244, 236, 216, 0.7)' });
  /* One grid line is a pixel wide on a sheet this many pixels across. */
  const GRID_REFERENCE_WIDTH = 1440;

  /* A file name an author can read: the world, the map, the projection,
     the turn. */
  function fileName(parts) {
    const clean = value => String(value || '').replace(/[\\/:*?"<>|\u0000-\u001f]+/g, ' ')
      .replace(/\s+/g, ' ').trim();
    const named = parts.map(clean).filter(Boolean);
    const stem = (named.length ? named.join(' - ') : 'Map view').slice(0, 160).trim();
    return `${stem}.png`;
  }

  /* 40.5 -> "40.5° E"; the turn as a reader says it. */
  function longitudeText(value) {
    const lon = Math.round(Number(value || 0) * 10) / 10;
    if (!lon) return '0°';
    return `${Math.abs(lon)}° ${lon > 0 ? 'E' : 'W'}`;
  }

  function polygonPath(Path2DType, points) {
    const numbers = String(points || '').trim().split(/[\s,]+/).map(Number).filter(Number.isFinite);
    const path = new Path2DType();
    for (let index = 0; index + 1 < numbers.length; index += 2) {
      if (index === 0) path.moveTo(numbers[0], numbers[1]);
      else path.lineTo(numbers[index], numbers[index + 1]);
    }
    return path;
  }

  /* Where the geographic plate sits in a picture `width` × `height`. */
  function plateIn(width, height, frame, geometry) {
    const box = { left: 0, top: 0, width, height };
    return geometry?.geoRect?.(box, width, height, frame) || box;
  }

  /* The grid, in plate units (1000 × 500), onto the picture's plate. Each
     path is moved into picture pixels before it is stroked, so a line keeps
     one width on a sheet that is not exactly 2:1. */
  function paintGrid(ctx, drawing, plate, win, ink = GRID_INK) {
    if (!drawing?.lines) return false;
    const Path = win.Path2D;
    const Matrix = win.DOMMatrix;
    const matrix = new Matrix([plate.width / 1000, 0, 0, plate.height / 500, plate.left, plate.top]);
    const placed = d => {
      const path = new Path();
      if (d) path.addPath(new Path(d), matrix);
      return path;
    };
    const weight = Math.max(1, plate.width / GRID_REFERENCE_WIDTH);
    ctx.save();
    const frame = new Path();
    frame.rect(plate.left, plate.top, plate.width, plate.height);
    ctx.clip(frame);
    if (drawing.clip?.length) {
      const outline = new Path();
      for (const points of drawing.clip) outline.addPath(polygonPath(Path, points), matrix);
      ctx.clip(outline);
    }
    ctx.lineCap = 'butt';
    ctx.lineJoin = 'round';
    ctx.strokeStyle = ink.lines;
    ctx.lineWidth = weight;
    ctx.stroke(placed(drawing.lines));
    if (drawing.major) {
      ctx.strokeStyle = ink.major;
      ctx.lineWidth = weight * 1.4;
      ctx.stroke(placed(drawing.major));
    }
    ctx.restore();
    return true;
  }

  /* The Export menu's Greyscale, as the server makes it for the other
     chips (world/heightmap.py greyscale_copy): ITU-R 601 luma in Pillow's
     fixed point, alpha kept. */
  function greyscale(ctx, width, height) {
    const image = ctx.getImageData(0, 0, width, height);
    const data = image.data;
    for (let index = 0; index < data.length; index += 4) {
      const luma = (data[index] * 19595 + data[index + 1] * 38470 + data[index + 2] * 7471 + 0x8000) >> 16;
      data[index] = luma; data[index + 1] = luma; data[index + 2] = luma;
    }
    ctx.putImageData(image, 0, 0);
  }

  function create(context = {}) {
    const doc = context.document || (typeof document !== 'undefined' ? document : null);
    const win = context.window || (typeof window !== 'undefined' ? window : globalThis);
    const state = context.state || {};
    const request = context.fetch || ((...args) => win.fetch(...args));
    const URLType = context.URL || win.URL;

    function node(id) {
      return doc?.getElementById?.(id) || null;
    }

    function extras() {
      return context.extras?.() || null;
    }

    function projection() {
      return context.projection || win.AtlasMapProjection || null;
    }

    function currentView() {
      const view = context.currentMapView?.();
      return view && view.available !== false && view.id === state.activeLayer ? view : null;
    }

    /* The turn on screen, as the viewer rounds it, or 0 when the sheet
       cannot turn. */
    function turn(view) {
      if (view?.turnable === false) return 0;
      return Math.round((Number(projection()?.centreLongitude?.()) || 0) * 100) / 100;
    }

    /* The projection's name as the View menu says it. Only a whole-world
       sheet is shown in the world's projection; a globe or a plate keeps its
       own and is not named after it. */
    function projectionName(view) {
      const id = view?.projection?.id;
      if (!id || (view.layout && view.layout !== 'world-map')) return '';
      const select = node('map-projection-select');
      const option = [...(select?.options || [])].find(row => row.value === id);
      return option?.textContent?.trim() || view.projection.label || '';
    }

    /* What the picture will hold, or null when the open map is not a
       whole-world sheet (the chip then saves as the other chips do). */
    function describe() {
      const view = currentView();
      const name = projectionName(view);
      if (!name) return null;
      const centre = turn(view);
      const turned = centre ? t('turned {longitude}', { longitude: longitudeText(centre) }) : '';
      const grid = extras()?.gridDrawing?.() || null;
      const parts = [name, turned, grid?.label || ''].filter(Boolean);
      return {
        view, projection: view.projection.id, name, turn: centre, turned, grid: Boolean(grid), parts,
        label: t('Current map as shown: {what}', { what: parts.join(', ') }),
      };
    }

    /* The address of the whole sheet as it is shown: the viewer's own
       address (projection, look, classes and overlays), at least twice the
       grid where the world can be drawn denser, turned as the screen is. */
    function pictureAddress(view) {
      const original = context.mapViewUrl?.(view) || view.url;
      let address = state.mapDetailActiveUrl || original;
      // A redrawn sheet says its density in its address; the plain address
      // of a map drawn from the saved fields is drawn at the grid (1x),
      // whatever size the file saved with the world happens to be.
      let scale = Number(new URLType(String(address), 'http://atlas.local').searchParams.get('scale')) || 1;
      const capability = view.resolution;
      const supported = (capability?.supported_scales || []).map(Number);
      if (capability?.mode === 'saved_field_rerender' && capability.selector && capability.endpoint
          && scale < 2 && supported.includes(2)) {
        const variant = context.dynamicMapFilter?.(view)?.variant || null;
        address = context.density?.scaledUrl?.(capability.endpoint, capability.view || view.id, 2, variant, original)
          || address;
        scale = 2;
      }
      const url = new URLType(String(address), 'http://atlas.local');
      url.searchParams.delete('centre_lon');
      url.searchParams.delete('key');
      const centre = turn(view);
      if (centre) url.searchParams.set('centre_lon', String(centre));
      return { url: `${url.pathname}${url.search}`, scale };
    }

    async function decode(blob) {
      if (typeof win.createImageBitmap === 'function') return win.createImageBitmap(blob);
      const href = URLType.createObjectURL(blob);
      try {
        const image = new win.Image();
        image.decoding = 'async';
        image.src = href;
        await image.decode();
        return image;
      } finally {
        URLType.revokeObjectURL(href);
      }
    }

    async function picture(url) {
      const response = await request(url, { credentials: 'same-origin' });
      if (!response.ok) {
        let reason = '';
        try { reason = (await response.json())?.error || ''; } catch (_error) { reason = ''; }
        throw new Error(reason || `The server answered ${response.status}.`);
      }
      return decode(await response.blob());
    }

    function canvasBlob(canvas) {
      return new Promise((resolve, reject) => {
        canvas.toBlob(blob => (blob ? resolve(blob) : reject(new Error('The picture could not be encoded.'))),
          'image/png');
      });
    }

    function download(blob, name) {
      const href = URLType.createObjectURL(blob);
      const link = doc.createElement('a');
      link.href = href;
      link.download = name;
      link.rel = 'noopener';
      link.hidden = true;
      doc.body.appendChild(link);
      link.click();
      link.remove();
      // Revoked later: the save may still be reading it after click returns.
      (context.setTimeout || win.setTimeout)(() => URLType.revokeObjectURL(href), 60000);
    }

    /* Draw the map as shown and save it; `grey` is the Export menu's
       Greyscale. Resolves to the file name, or throws with a reason an
       author can act on. */
    async function save({ grey = false } = {}) {
      const described = describe();
      if (!described) throw new Error('Open a whole-world map of a saved world first.');
      const { view } = described;
      const { url } = pictureAddress(view);
      const grid = extras()?.gridDrawing?.() || null;
      const base = await picture(url);
      const canvas = doc.createElement('canvas');
      canvas.width = base.width;
      canvas.height = base.height;
      const ctx = canvas.getContext('2d', grey ? { willReadFrequently: true } : undefined);
      ctx.drawImage(base, 0, 0);
      base.close?.();
      const plate = plateIn(canvas.width, canvas.height, view.geo_frame, context.geometry);
      if (grid) paintGrid(ctx, grid, plate, win, gridInk());
      if (grey) greyscale(ctx, canvas.width, canvas.height);
      const world = state.activeWorldData?.name
        || node('active-world-title')?.textContent?.trim() || state.activeWorldId;
      const name = fileName([world, view.title || view.id, described.name, described.turned,
        grey ? 'greyscale' : '']);
      download(await canvasBlob(canvas), name);
      return { name, width: canvas.width, height: canvas.height, url, grid: Boolean(grid) };
    }

    /* The grid's colours as the screen has them, when it shows them. */
    function gridInk() {
      const lines = doc.querySelector?.('.map-grid-overlay path:not(.map-grid-major)');
      const major = doc.querySelector?.('.map-grid-overlay .map-grid-major');
      const read = (element, fallback) => {
        const colour = element ? win.getComputedStyle(element).stroke : '';
        return colour && colour !== 'none' ? colour : fallback;
      };
      return { lines: read(lines, GRID_INK.lines), major: read(major, GRID_INK.major) };
    }

    return Object.freeze({ describe, pictureAddress, save });
  }

  return { create, fileName, longitudeText, plateIn, paintGrid, greyscale, GRID_INK };
}));

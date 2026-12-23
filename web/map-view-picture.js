/* The map as it is on screen, as one PNG: what the Export menu's chip for
   the projection on screen saves.

   A tester saved the biomes and got a grid they had not turned on, and in
   the Stretched projection the export offered every projection except the
   one on screen. The other chips draw a fresh sheet in their projection;
   this one saves the screen: the open map in its projection exactly as
   shown (the 3:2 Mercator cut at 76°, not the square web sheet) and its
   turn, its look (style, shallows, rivers) and the classes and overlays of
   a data map, all drawn by the server as the viewer asks for them; then,
   here, the Grid only while it is on and the borders, places and pins that
   are showing, laid over it the way the viewer lays them.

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
  /* The SVG overlays the map as shown keeps: borders, places, routes and
     labels (the landmarks overlay), deposit pins and numbered map pins. Each
     is laid on the plate with a viewBox in the plate's own pixels. */
  const OVERLAYS = Object.freeze(['lore-map-overlay', 'deposit-map-overlay', 'map-point-overlay']);
  const SKIPPED = new Set(['title', 'desc', 'defs', 'clippath', 'pattern', 'mask', 'symbol',
    'style', 'script', 'foreignobject', 'image', 'use', 'marker', 'lineargradient', 'radialgradient']);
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

  function parseNumber(value, fallback = 0) {
    const number = parseFloat(value);
    return Number.isFinite(number) ? number : fallback;
  }

  function parseDashes(value) {
    if (!value || value === 'none') return [];
    const parts = String(value).split(/[\s,]+/).map(part => parseFloat(part)).filter(Number.isFinite);
    return parts.some(part => part > 0) ? parts : [];
  }

  /* `0.35em` against the font size, or a plain length. */
  function parseLength(value, fontSize) {
    const text = String(value ?? '').trim();
    if (!text) return 0;
    if (text.endsWith('em')) return parseNumber(text) * fontSize;
    return parseNumber(text);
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
    // The lines the author marked (the tropics, the polar circles, their
    // own), each in its ink and over the whole sheet, not inside the hexes.
    if (drawing.marks?.length) {
      ctx.save();
      ctx.clip(frame);
      ctx.lineWidth = weight * 1.8;
      for (const mark of drawing.marks) {
        ctx.strokeStyle = mark.ink;
        ctx.stroke(placed(mark.d));
      }
      ctx.restore();
    }
    return true;
  }

  function shapePath(element, tag, style, Path) {
    if (tag === 'path') return new Path(element.getAttribute('d') || '');
    if (tag === 'polygon' || tag === 'polyline') {
      const path = polygonPath(Path, element.getAttribute('points'));
      if (tag === 'polygon') path.closePath();
      return path;
    }
    const attr = name => parseNumber(element.getAttribute(name));
    const path = new Path();
    if (tag === 'circle') {
      const r = parseNumber(style.r, attr('r'));
      if (r > 0) path.arc(parseNumber(style.cx, attr('cx')), parseNumber(style.cy, attr('cy')), r, 0, Math.PI * 2);
      return path;
    }
    if (tag === 'ellipse') {
      const rx = parseNumber(style.rx, attr('rx'));
      const ry = parseNumber(style.ry, attr('ry'));
      if (rx > 0 && ry > 0) path.ellipse(attr('cx'), attr('cy'), rx, ry, 0, 0, Math.PI * 2);
      return path;
    }
    if (tag === 'rect') {
      path.rect(attr('x'), attr('y'), attr('width'), attr('height'));
      return path;
    }
    if (tag === 'line') {
      path.moveTo(attr('x1'), attr('y1'));
      path.lineTo(attr('x2'), attr('y2'));
      return path;
    }
    return null;
  }

  /* One SVG overlay, painted as the browser paints it: every shape and
     label with its computed colours, widths, dashes and opacity, through its
     own transforms, onto the plate. Hidden marks (a crowded label, a class
     switched off) stay hidden. */
  function paintOverlay(ctx, svg, plate, win, doc) {
    const view = svg?.viewBox?.baseVal;
    if (!svg || svg.classList?.contains('hidden') || !view?.width) return false;
    const rootStyle = win.getComputedStyle(svg);
    if (rootStyle.display === 'none' || rootStyle.visibility === 'hidden') return false;
    const boxWidth = parseNumber(svg.style?.width, view.width) || view.width;
    const boxHeight = parseNumber(svg.style?.height, view.height) || view.height;
    const scale = plate.width / boxWidth;
    const toPlate = new win.DOMMatrix([scale, 0, 0, plate.height / boxHeight, plate.left, plate.top]);
    const layer = doc.createElement('canvas');
    layer.width = ctx.canvas.width;
    layer.height = ctx.canvas.height;
    const lctx = layer.getContext('2d');
    let painted = 0;
    const walk = (node, opacity) => {
      for (const element of node.children || []) {
        const tag = String(element.tagName || '').toLowerCase();
        if (SKIPPED.has(tag)) continue;
        const style = win.getComputedStyle(element);
        if (style.display === 'none') continue;
        const alpha = opacity * parseNumber(style.opacity, 1);
        if (alpha <= 0) continue;
        if (tag === 'g' || tag === 'a' || tag === 'svg') { walk(element, alpha); continue; }
        if (style.visibility === 'hidden') continue;
        const ctm = element.getCTM?.();
        if (!ctm) continue;
        const matrix = toPlate.multiply(new win.DOMMatrix([ctm.a, ctm.b, ctm.c, ctm.d, ctm.e, ctm.f]));
        const userScale = Math.sqrt(Math.abs(ctm.a * ctm.d - ctm.b * ctm.c)) || 1;
        const strokeScale = style.vectorEffect === 'non-scaling-stroke' ? scale : scale * userScale;
        if (tag === 'text') { painted += paintText(lctx, element, style, matrix, alpha, scale, strokeScale); continue; }
        const shape = shapePath(element, tag, style, win.Path2D);
        if (!shape) continue;
        const path = new win.Path2D();
        path.addPath(shape, matrix);
        painted += paintShape(lctx, path, style, alpha, strokeScale);
      }
    };
    walk(svg, 1);
    if (!painted) return false;
    // A drop shadow on the overlay as a whole, as its CSS filter draws it.
    const shadow = /drop-shadow\((rgba?\([^)]*\)|#[0-9a-f]{3,8}|[a-z]+)\s+(-?[\d.]+)px\s+(-?[\d.]+)px\s+([\d.]+)px\)/i
      .exec(rootStyle.filter || '');
    ctx.save();
    if (shadow) {
      ctx.shadowColor = shadow[1];
      ctx.shadowOffsetX = parseNumber(shadow[2]) * scale;
      ctx.shadowOffsetY = parseNumber(shadow[3]) * scale;
      ctx.shadowBlur = parseNumber(shadow[4]) * 2 * scale;
    }
    ctx.drawImage(layer, 0, 0);
    ctx.restore();
    return true;
  }

  function strokeOf(style, strokeScale) {
    const colour = style.stroke;
    const width = parseNumber(style.strokeWidth, 1) * strokeScale;
    if (!colour || colour === 'none' || colour.startsWith('url(') || !(width > 0)) return null;
    return { colour, width, dashes: parseDashes(style.strokeDasharray).map(value => value * strokeScale),
      opacity: parseNumber(style.strokeOpacity, 1) };
  }

  function fillOf(style) {
    const colour = style.fill;
    if (!colour || colour === 'none' || colour.startsWith('url(')) return null;
    return { colour, opacity: parseNumber(style.fillOpacity, 1), rule: style.fillRule === 'evenodd' ? 'evenodd' : 'nonzero' };
  }

  function strokeFirst(style) {
    return /^\s*stroke/.test(String(style.paintOrder || ''));
  }

  function paintShape(ctx, path, style, alpha, strokeScale) {
    const fill = fillOf(style);
    const stroke = strokeOf(style, strokeScale);
    if (!fill && !stroke) return 0;
    const doFill = () => {
      if (!fill) return;
      ctx.globalAlpha = alpha * fill.opacity;
      ctx.fillStyle = fill.colour;
      ctx.fill(path, fill.rule);
    };
    const doStroke = () => {
      if (!stroke) return;
      ctx.globalAlpha = alpha * stroke.opacity;
      ctx.strokeStyle = stroke.colour;
      ctx.lineWidth = stroke.width;
      ctx.lineCap = style.strokeLinecap || 'butt';
      ctx.lineJoin = style.strokeLinejoin || 'miter';
      ctx.setLineDash(stroke.dashes);
      ctx.stroke(path);
      ctx.setLineDash([]);
    };
    if (strokeFirst(style)) { doStroke(); doFill(); } else { doFill(); doStroke(); }
    ctx.globalAlpha = 1;
    return 1;
  }

  /* Use the SVG's own glyph positions and rotation for curved map names. */
  function paintAlongPath(ctx, element, style, matrix, alpha) {
    const text = element.textContent || '';
    const size = parseNumber(style.fontSize, 12);
    const fill = fillOf(style);
    const stroke = strokeOf(style, 1);
    ctx.save();
    ctx.transform(matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f);
    ctx.font = `${style.fontStyle || 'normal'} ${style.fontWeight || 400} ${size}px ${style.fontFamily || 'sans-serif'}`;
    ctx.textAlign = 'left';
    ctx.textBaseline = style.dominantBaseline === 'central' ? 'middle' : 'alphabetic';
    let index = 0;
    for (const glyph of text) {
      if (index >= element.getNumberOfChars()) break;
      const start = element.getStartPositionOfChar(index);
      const angle = element.getRotationOfChar(index);
      index += glyph.length;
      if (!glyph.trim()) continue;
      ctx.save();
      ctx.translate(start.x, start.y);
      ctx.rotate(angle * Math.PI / 180);
      if (stroke) {
        ctx.globalAlpha = alpha * stroke.opacity;
        ctx.strokeStyle = stroke.colour;
        ctx.lineWidth = stroke.width;
        ctx.lineJoin = 'round';
        ctx.strokeText(glyph, 0, 0);
      }
      if (fill) {
        ctx.globalAlpha = alpha * fill.opacity;
        ctx.fillStyle = fill.colour;
        ctx.fillText(glyph, 0, 0);
      }
      ctx.restore();
    }
    ctx.restore();
    return 1;
  }

  function paintText(ctx, element, style, matrix, alpha, scale, strokeScale) {
    if (element.querySelector?.('textPath')) return paintAlongPath(ctx, element, style, matrix, alpha);
    let text = String(element.textContent || '').replace(/\s+/g, ' ').trim();
    if (!text) return 0;
    if (style.textTransform === 'uppercase') text = text.toUpperCase();
    else if (style.textTransform === 'lowercase') text = text.toLowerCase();
    const size = parseNumber(style.fontSize, 12);
    const x = parseLength(element.getAttribute('x'), size) + parseLength(element.getAttribute('dx'), size);
    const y = parseLength(element.getAttribute('y'), size) + parseLength(element.getAttribute('dy'), size);
    const at = matrix.transformPoint({ x, y });
    ctx.font = `${style.fontStyle || 'normal'} ${style.fontWeight || 400} ${size * scale}px ${style.fontFamily || 'sans-serif'}`;
    if ('letterSpacing' in ctx) {
      const spacing = parseNumber(style.letterSpacing, 0);
      ctx.letterSpacing = `${spacing * scale}px`;
    }
    const anchor = style.textAnchor;
    ctx.textAlign = anchor === 'middle' ? 'center' : anchor === 'end' ? 'right' : 'left';
    ctx.textBaseline = 'alphabetic';
    const fill = fillOf(style);
    const stroke = strokeOf(style, strokeScale);
    const doFill = () => {
      if (!fill) return;
      ctx.globalAlpha = alpha * fill.opacity;
      ctx.fillStyle = fill.colour;
      ctx.fillText(text, at.x, at.y);
    };
    const doStroke = () => {
      if (!stroke) return;
      ctx.globalAlpha = alpha * stroke.opacity;
      ctx.strokeStyle = stroke.colour;
      ctx.lineWidth = stroke.width;
      ctx.lineJoin = style.strokeLinejoin || 'round';
      ctx.strokeText(text, at.x, at.y);
    };
    if (strokeFirst(style)) { doStroke(); doFill(); } else { doFill(); doStroke(); }
    ctx.globalAlpha = 1;
    if ('letterSpacing' in ctx) ctx.letterSpacing = '0px';
    return fill || stroke ? 1 : 0;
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
      // A turned icosahedron is the Polyhedral option, turned.
      const plain = projection()?.base?.(id) || id;
      const option = [...(select?.options || [])].find(row => row.value === plain);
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
      const shown = shownOverlays().map(svg => svg.id);
      const parts = [name, turned, grid?.label || '',
        shown.includes('lore-map-overlay') ? t('borders and places') : '',
        shown.some(id => id !== 'lore-map-overlay') ? t('pins') : ''].filter(Boolean);
      return {
        view, projection: view.projection.id, name, turn: centre, turned, grid: Boolean(grid),
        overlays: shown, parts, label: t('Current map as shown: {what}', { what: parts.join(', ') }),
      };
    }

    /* The overlays showing over the map now, in the order they are laid. */
    function shownOverlays() {
      return OVERLAYS.map(node).filter(svg => svg && !svg.classList?.contains('hidden')
        && svg.childElementCount);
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
        throw new Error(reason || t('The server answered {status}.', { status: response.status }));
      }
      return decode(await response.blob());
    }

    function canvasBlob(canvas) {
      return new Promise((resolve, reject) => {
        canvas.toBlob(blob => (blob ? resolve(blob) : reject(new Error(t('The picture could not be encoded.')))),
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
    function visibleLayers(described) {
      const grid = extras()?.gridDrawing?.() || null;
      const overlays = shownOverlays();
      const sketches = context.sketches?.();
      return {grid, overlays, sketches};
    }

    function finishPicture(canvas, ctx, view, {grid, overlays, sketches}, grey) {
      const plate = plateIn(canvas.width, canvas.height, view.geo_frame, context.geometry);
      if (grid) paintGrid(ctx, grid, plate, win, gridInk());
      for (const svg of overlays) paintOverlay(ctx, svg, plate, win, doc);
      if (sketches) sketches(ctx, plate);
      if (grey) greyscale(ctx, canvas.width, canvas.height);
    }

    // Preview the visible layers from the decoded map. The full-resolution
    // export still obtains its own picture at the export scale.
    function preview({grey = false} = {}) {
      const described = describe();
      const base = node('active-map-img');
      if (!described || !base?.naturalWidth) return '';
      const canvas = doc.createElement('canvas');
      canvas.width = 640;
      canvas.height = Math.max(1, Math.round(canvas.width * base.naturalHeight / base.naturalWidth));
      const ctx = canvas.getContext('2d');
      ctx.drawImage(base, 0, 0, canvas.width, canvas.height);
      const layers = visibleLayers(described);
      const names = node('map-name-layer');
      const lettering = names && !names.classList.contains('hidden') ? names.querySelector('svg') : null;
      if (lettering?.querySelector('.map-name')) layers.overlays.push(lettering);
      finishPicture(canvas, ctx, described.view, layers, grey);
      return canvas.toDataURL();
    }

    async function save({ grey = false } = {}) {
      const described = describe();
      if (!described) throw new Error(t('Open a whole-world map of a saved world first.'));
      const { view } = described;
      const { url } = pictureAddress(view);
      const layers = visibleLayers(described);
      const { grid, overlays } = layers;
      const named = overlays.map(svg => svg.id);
      const names = await context.names?.()?.letterSheet?.().catch(() => null) || null;
      if (names) { overlays.push(names.svg); named.push('map-name-layer'); }
      const canvas = doc.createElement('canvas');
      try {
        if (overlays.length) await doc.fonts?.ready;
        const base = await picture(url);
        canvas.width = base.width;
        canvas.height = base.height;
        const ctx = canvas.getContext('2d', grey ? { willReadFrequently: true } : undefined);
        ctx.drawImage(base, 0, 0);
        base.close?.();
        finishPicture(canvas, ctx, view, layers, grey);
      } finally { names?.remove(); }
      const world = state.activeWorldData?.name
        || node('active-world-title')?.textContent?.trim() || state.activeWorldId;
      const name = fileName([world, view.title || view.id, described.name, described.turned,
        grey ? 'greyscale' : '']);
      download(await canvasBlob(canvas), name);
      return { name, width: canvas.width, height: canvas.height, url, grid: Boolean(grid),
        overlays: named };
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

    return Object.freeze({ describe, pictureAddress, save, preview });
  }

  return {
    create, fileName, longitudeText, plateIn, paintGrid, paintOverlay, greyscale, OVERLAYS, GRID_INK,
  };
}));

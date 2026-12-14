/* Render Studio on a continent, region or disc map: the sheet's own art
   (world/closer_sheet.py).

   The closer map's Render Studio is its large map drawn as a sheet
   (large-map-export.js). This adds what a World map composition has and the
   closer sheet lacked: an art direction (the World directions' look and
   inks), painting with brushes, erasers and stamps, the author's own artwork
   scattered like a stamp, the tilted camera over a finished sheet, and View,
   which shows that finished sheet whole at its own pixels.

   Painting is the World map's own stroke record (render-painting.js), in
   percentages of this sheet, drawn here over the preview by the same
   functions the export draws it with, at the preview's own pixels: the
   preview and the export lay the same dabs and the same stamps. The sheet is
   kept with the world, one per map (POST …/large-map/sheet). */
(function attachCloserSheet(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCloserSheet = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function closerSheetModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (_match, name) => String(values[name] ?? ''));

  /* world/cartography.py ART_DIRECTIONS and the look each draws in. */
  const DIRECTIONS = Object.freeze([
    { value: '', label: 'None' },
    { value: 'adventure', label: 'Illustrated adventure atlas', look: 'illustrated' },
    { value: 'engraved', label: 'Engraved parchment chronicle', look: 'paper' },
    { value: 'tabletop', label: 'Clear tabletop plan', look: 'natural' },
    { value: 'woodcut', label: 'Woodcut print', look: 'woodcut' },
    { value: 'watercolour', label: 'Watercolour wash', look: 'watercolour' },
    { value: 'portolan', label: 'Medieval portolan', look: 'portolan' },
    { value: 'admiralty', label: 'Admiralty chart', look: 'admiralty' },
    { value: 'night', label: 'Night atlas', look: 'night' },
  ]);
  const TOOLS = Object.freeze([
    { value: 'brush', label: 'Brush' },
    { value: 'erase', label: 'Eraser' },
    { value: 'stamp', label: 'Scatter stamps' },
  ]);
  const STAMPS = Object.freeze([
    ['range', 'Mountain range'], ['forest', 'Forest'], ['mountain', 'Mountains'], ['hill', 'Hills'],
    ['volcano', 'Volcanoes'], ['pine', 'Pines'], ['broadleaf', 'Broadleaf trees'], ['reeds', 'Reeds'],
    ['swamp', 'Swamp trees (painted)'], ['grass', 'Grass tufts (painted)'], ['dune', 'Dunes (painted)'],
    ['town', 'Towns (painted)'], ['city', 'Cities (painted)'], ['castle', 'Castles (painted)'],
    ['ruins', 'Ruins (painted)'], ['village', 'Villages (painted)'], ['port', 'Ports (painted)'],
    ['capital', 'Capitals (painted)'], ['serpent', 'Sea serpent'], ['whale', 'Whale'], ['kraken', 'Kraken'],
    ['galleon', 'Galleon under sail'], ['wind_head', 'Wind head'], ['rose', 'Small compass rose'],
    ['art', 'Your artwork'],
  ].map(([value, label]) => ({ value, label })));
  const SKIES = Object.freeze([
    { value: 'clear', label: 'Clear (transparent)' }, { value: 'day', label: 'Daylight' },
    { value: 'dusk', label: 'Dusk' }, { value: 'paper', label: 'Parchment' },
  ]);
  /* A stroke is cut into another past this many points (world/map_painting.py
     MAX_STROKE_POINTS is 256), so a long drag is never refused. */
  const PIECE_POINTS = 200;
  /* View shows the sheet whole in the page; past this a picture is too
     large for the browser to hold and is offered as its download only. */
  const VIEW_PIXELS = 8192 * 8192;
  /* world/map_art.py: a working copy is at most 512 pixels a side and 256 KiB. */
  const ART_SIDE = 512;
  const ART_BYTES = 256 * 1024;

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function options(rows, chosen) {
    return rows.map(row => `<option value="${escapeHtml(row.value)}"${row.value === chosen ? ' selected' : ''}>${escapeHtml(t(row.label))}</option>`).join('');
  }

  /* The look an art direction draws the ground in, or ''. */
  function directionLook(id) {
    return DIRECTIONS.find(row => row.value === id)?.look || '';
  }

  /* The sheet's own fields, under the map look in Render Studio's panel. */
  function markup() {
    return `<label class="continent-export-field"><span>${escapeHtml(t('Art direction'))}</span>
        <select id="closer-sheet-direction">${options(DIRECTIONS, '')}</select></label>
      <fieldset class="closer-sheet-paint" id="closer-sheet-paint">
        <legend>${escapeHtml(t('Painting'))}</legend>
        <p class="closer-sheet-note">${escapeHtml(t('Paint on the preview above. The strokes are kept with this map and drawn at every size.'))}</p>
        <label class="continent-export-field"><span>${escapeHtml(t('Paint tool'))}</span>
          <select id="closer-sheet-tool">${options(TOOLS, 'brush')}</select></label>
        <label class="continent-export-field" id="closer-sheet-color-field"><span>${escapeHtml(t('Colour'))}</span>
          <input type="color" id="closer-sheet-color" value="#6b4f2a"></label>
        <label class="continent-export-field" id="closer-sheet-stamp-field" hidden><span>${escapeHtml(t('Stamp'))}</span>
          <select id="closer-sheet-stamp">${options(STAMPS, 'range')}</select></label>
        <label class="continent-export-field" id="closer-sheet-art-field" hidden><span>${escapeHtml(t('Artwork'))}</span>
          <select id="closer-sheet-art"></select></label>
        <label class="continent-export-field"><span>${escapeHtml(t('Size (% of sheet width)'))}</span>
          <input type="number" id="closer-sheet-size" min="0.05" max="25" step="0.001" value="1.2"></label>
        <label class="continent-export-field"><span>${escapeHtml(t('Opacity (%)'))}</span>
          <input type="number" id="closer-sheet-opacity" min="5" max="100" step="0.001" value="85"></label>
        <div class="closer-sheet-actions">
          <button type="button" class="btn btn-ghost btn-sm" id="closer-sheet-undo" disabled>${escapeHtml(t('Undo'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" id="closer-sheet-clear" disabled>${escapeHtml(t('Clear painting'))}</button>
          <label class="btn btn-ghost btn-sm closer-sheet-upload">${escapeHtml(t('Add artwork'))}
            <input type="file" id="closer-sheet-art-file" accept="image/png,image/jpeg,image/webp" hidden></label>
        </div>
        <p class="closer-sheet-note" id="closer-sheet-status" role="status" aria-live="polite"></p>
      </fieldset>`;
  }

  function createEditor({ doc, win, worldId, subject, getJson, ensurePainting, requestConfirmation, onChange }) {
    const view = win || doc.defaultView;
    let host = null;
    let sheet = { art_direction: '', painting: [], assets: [] };
    let ratio = 1;
    let look = 'natural';
    let canvas = null;
    let committed = null;
    let committedKeys = [];
    let live = null;
    let frame = null;
    let saveTimer = 0;
    let alive = true;
    let stamps = null;
    let stampsKey = '';
    let waiting = false;
    const sprites = new Map();
    const scaled = new Map();

    const el = selector => host?.querySelector(selector);
    const painting = () => globalThis.AtlasRenderPainting;
    const say = text => { const node = el('#closer-sheet-status'); if (node) node.textContent = text; };
    const base = () => `/api/worlds/${encodeURIComponent(worldId)}/large-map`;

    function subjectQuery() {
      const params = new URLSearchParams();
      if (subject.kind === 'region') params.set('region', subject.id);
      else params.set('number', String(subject.number));
      return params.toString();
    }

    async function load() {
      const { ok, body } = await getJson(`${base()}/sheet?${subjectQuery()}`);
      if (!alive || !ok || !body?.sheet) return;
      sheet = body.sheet;
      const direction = el('#closer-sheet-direction');
      if (direction) direction.value = sheet.art_direction || '';
      syncArt();
      syncButtons();
      redraw();
    }

    let changes = 0, stored = 0, saving = null;
    const stopWatching = view.CartoVoxClose?.watch('closer-sheet',
      () => changes !== stored && 'Painting on a closer map', flushPainting);

    function save() {
      changes++;
      view.clearTimeout(saveTimer);
      saveTimer = view.setTimeout(flushPainting, 400);
    }
    async function flushPainting() {
      view.clearTimeout(saveTimer);
      if (saving) await saving;
      if (!alive || stored === changes) return;
      const sent = changes;
      saving = getJson(`${base()}/sheet`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ subject, sheet }),
      }).then(({ ok, body }) => {
        if (!alive) return;
        if (ok) stored = sent;
        say(ok ? t('Kept with this map.') : (body?.error || t('The painting could not be kept.')));
      }).finally(() => { saving = null; });
      await saving;
    }

    /* ----- the overlay ------------------------------------------------ */

    /* The preview's picture and a canvas over it, the same size. */
    function attach(panelHost) {
      host = panelHost;
      const image = el('#large-map-preview-img');
      if (!image) return;
      let holder = image.parentElement;
      if (!holder.classList.contains('closer-sheet-stage')) {
        holder = doc.createElement('div');
        holder.className = 'closer-sheet-stage';
        image.replaceWith(holder);
        holder.append(image);
      }
      canvas = doc.createElement('canvas');
      canvas.className = 'closer-sheet-canvas';
      canvas.setAttribute('aria-label', t('Painting canvas over the preview'));
      canvas.setAttribute('role', 'img');
      canvas.tabIndex = 0;
      holder.append(canvas);
      canvas.addEventListener('pointerdown', pointerDown);
      canvas.addEventListener('pointermove', pointerMove);
      canvas.addEventListener('pointerup', event => pointerUp(event));
      canvas.addEventListener('pointercancel', event => pointerUp(event, true));
      image.addEventListener('load', () => { committed = null; redraw(); });
      host.addEventListener('change', onFieldChange);
      el('#closer-sheet-undo')?.addEventListener('click', undo);
      el('#closer-sheet-clear')?.addEventListener('click', clear);
      el('#closer-sheet-art-file')?.addEventListener('change', addArtwork);
      syncTool();
      Promise.resolve(ensurePainting?.()).then(() => { if (alive) load(); });
    }

    function size() {
      const image = el('#large-map-preview-img');
      return image?.naturalWidth ? { width: image.naturalWidth, height: image.naturalHeight } : null;
    }

    /* The stamp sheet drawn in the sheet's look, as the export paints them. */
    function stampSheet() {
      const key = look;
      if (key !== stampsKey) {
        stampsKey = key; stamps = null; sprites.clear(); scaled.clear();
        const query = new URLSearchParams({ painting_look: key, stamp_style: 'drawn' });
        getJson(`/api/render-studio?${query}`).then(({ ok, body }) => {
          if (!alive || key !== stampsKey || !ok) return;
          stamps = body.painting;
          committed = null;
          redraw();
        });
      }
      return stamps;
    }

    function decoded(id, src) {
      let image = sprites.get(id);
      if (!image) {
        image = new view.Image();
        image.onload = () => { if (waiting) { waiting = false; committed = null; redraw(); } };
        image.src = src;
        sprites.set(id, image);
      }
      return image.complete && image.naturalWidth ? image : null;
    }

    /* A stamp at `px`, from the look's stamp sheet or the author's artwork:
       render-painting.js's own sizing, so it lands where the export's does. */
    function sprite(instance, px) {
      const P = painting();
      const id = `${instance.kind === 'art' ? 'art:' + instance.asset : P.spriteKey(instance)}:${instance.variant}:${instance.mirror}:${px}`;
      if (scaled.has(id)) return scaled.get(id);
      let image = null;
      let entry = null;
      if (instance.kind === 'art') {
        const asset = sheet.assets.find(item => item.id === instance.asset);
        image = asset && decoded(`art:${asset.id}:${asset.data.length}`, asset.data);
        entry = image && { width: image.naturalWidth, height: image.naturalHeight, art: true };
      } else {
        entry = stampSheet()?.sprites?.[P.spriteKey(instance)]?.[instance.variant] || null;
        image = entry && decoded(`${P.spriteKey(instance)}:${instance.variant}`, entry.src);
      }
      if (!image) { waiting = true; return null; }
      const { w, h, ax, ay } = P.spriteFrame(entry, px, instance.mirror);
      const c = doc.createElement('canvas');
      c.width = w; c.height = h;
      const ctx = c.getContext('2d', { willReadFrequently: true });
      if (instance.mirror) { ctx.translate(w, 0); ctx.scale(-1, 1); }
      ctx.drawImage(image, 0, 0, w, h);
      const art = { data: ctx.getImageData(0, 0, w, h).data, width: w, height: h, ax, ay };
      if (scaled.size > 2000) scaled.clear();
      scaled.set(id, art);
      return art;
    }

    function rasterise(pixels, stroke, { width, height }) {
      const P = painting();
      if (stroke.tool === 'stamp') {
        return P.paintStamps(pixels, width, height, P.scatter(stroke, ratio), width, height, sprite);
      }
      P.paintStroke(pixels, width, height, stroke, width, height, ratio);
      return true;
    }

    /* The painting over the preview: kept strokes drawn once, the stroke
       under the pen laid over a copy of them. */
    function redraw() {
      const box = size();
      if (!canvas || !box || !painting()) return;
      if (canvas.width !== box.width || canvas.height !== box.height) {
        canvas.width = box.width; canvas.height = box.height; committed = null;
      }
      const keys = sheet.painting.map(stroke => stroke.id);
      const prefix = committed && committedKeys.length <= keys.length
        && committedKeys.every((key, index) => key === keys[index]);
      if (!prefix) {
        committed = new Uint8ClampedArray(box.width * box.height * 4);
        committedKeys = [];
      }
      let complete = true;
      for (const stroke of sheet.painting.slice(committedKeys.length)) complete = rasterise(committed, stroke, box) && complete;
      committedKeys = keys;
      let pixels = committed;
      if (!complete) {
        // Stamp art still on its way: shown as far as it goes, and painted
        // again from nothing once it arrives, never over itself.
        waiting = true;
        committed = null;
      }
      if (live) {
        pixels = pixels.slice();
        for (const stroke of [...live.pieces, live.stroke]) rasterise(pixels, stroke, box);
      }
      canvas.getContext('2d').putImageData(new view.ImageData(pixels, box.width, box.height), 0, 0);
      canvas.dataset.strokes = String(sheet.painting.length);
    }

    function schedule() {
      if (frame !== null) return;
      frame = view.requestAnimationFrame(() => { frame = null; if (alive) redraw(); });
    }

    /* ----- painting --------------------------------------------------- */

    const number = (id, low, high, fallback) => {
      const value = Number(el(id)?.value);
      return Number.isFinite(value) ? Math.min(high, Math.max(low, value)) : fallback;
    };

    function pointOf(event) {
      const rect = canvas.getBoundingClientRect();
      const x = Math.min(100, Math.max(0, (event.clientX - rect.left) / rect.width * 100));
      const y = Math.min(100, Math.max(0, (event.clientY - rect.top) / rect.height * 100));
      const pressure = event.pointerType === 'pen' ? Math.min(1, Math.max(0, event.pressure || .5)) : 1;
      return [Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000, Math.round(pressure * 1000) / 1000];
    }

    let counter = 0;
    function stroke(point, piece = 0) {
      const tool = el('#closer-sheet-tool')?.value || 'brush';
      const common = { id: `cs-${Date.now().toString(36)}-${(counter++).toString(36)}`, layer: 'base', tool,
        points: [point], size: number('#closer-sheet-size', .05, 25, 1.2),
        opacity: number('#closer-sheet-opacity', 5, 100, 85) / 100, pressure: 'both' };
      if (tool === 'stamp') {
        const kind = el('#closer-sheet-stamp')?.value || 'range';
        const defaults = stamps?.defaults?.[kind] || { spacing: .5, jitter: .5, scale_jitter: .25 };
        return { ...common, stamp: kind, ...(kind === 'art' ? { asset: el('#closer-sheet-art')?.value || '' } : {}),
          seed: (Math.floor(Math.random() * 2147483647) + piece) % 2147483648,
          spacing: defaults.spacing, jitter: defaults.jitter, scale_jitter: defaults.scale_jitter,
          snow: kind === 'range' || kind === 'mountain' ? 1 : 0 };
      }
      const brush = { ...common, hardness: .6, grain: 0 };
      if (tool === 'brush') brush.color = (el('#closer-sheet-color')?.value || '#6b4f2a').toLowerCase();
      return brush;
    }

    function pointerDown(event) {
      if (!painting() || !size()) return;
      if (event.button !== undefined && event.button !== 0) return;
      const tool = el('#closer-sheet-tool')?.value;
      if (tool === 'stamp' && el('#closer-sheet-stamp')?.value === 'art' && !el('#closer-sheet-art')?.value) {
        say(t('Add artwork first, then scatter it.'));
        return;
      }
      event.preventDefault();
      live = { id: event.pointerId, pieces: [], stroke: stroke(pointOf(event)) };
      try { canvas.setPointerCapture?.(event.pointerId); } catch (_error) { /* synthetic events */ }
      schedule();
    }

    function pointerMove(event) {
      if (!live || event.pointerId !== live.id) return;
      const point = pointOf(event);
      const last = live.stroke.points.at(-1);
      const dx = (point[0] - last[0]) / 100;
      const dy = (point[1] - last[1]) / 100 * ratio;
      if (Math.sqrt(dx * dx + dy * dy) < Math.max(live.stroke.size / 100 * .04, 2e-4)) return;
      if (live.stroke.points.length >= PIECE_POINTS) {
        live.pieces.push(live.stroke);
        live.stroke = { ...stroke(last, live.pieces.length), points: [last, point] };
      } else {
        live.stroke = { ...live.stroke, points: [...live.stroke.points, point] };
      }
      schedule();
    }

    function pointerUp(event, cancel = false) {
      if (!live || event.pointerId !== live.id) return;
      const done = live;
      live = null;
      if (cancel) { redraw(); return; }
      let next;
      try {
        next = painting().validate([...sheet.painting, ...done.pieces, done.stroke], ['base'],
          sheet.assets.map(asset => asset.id));
      } catch (error) {
        say(error.message);
        redraw();
        return;
      }
      sheet = { ...sheet, painting: next };
      redraw();
      syncButtons();
      save();
    }

    function undo() {
      if (!sheet.painting.length) return;
      sheet = { ...sheet, painting: sheet.painting.slice(0, -1) };
      redraw();
      syncButtons();
      save();
    }

    async function clear() {
      if (!sheet.painting.length) return;
      const sure = requestConfirmation ? await requestConfirmation({
        title: t('Clear painting'),
        description: t('Every stroke and stamp on this map\'s sheet is removed.'),
        confirmLabel: t('Clear painting'),
      }) : true;
      if (!sure || !alive) return;
      sheet = { ...sheet, painting: [] };
      redraw();
      syncButtons();
      save();
    }

    /* The author's picture as artwork: a PNG of at most 512 pixels a side
       and 256 KiB (world/map_art.py), made smaller until it fits. */
    async function addArtwork(event) {
      const file = event.target.files?.[0];
      event.target.value = '';
      if (!file) return;
      try {
        const url = await new Promise((resolve, reject) => {
          const reader = new view.FileReader();
          reader.onload = () => resolve(reader.result);
          reader.onerror = () => reject(reader.error);
          reader.readAsDataURL(file);
        });
        const image = await new Promise((resolve, reject) => {
          const picture = new view.Image();
          picture.onload = () => resolve(picture);
          picture.onerror = () => reject(Error(t('This picture could not be read.')));
          picture.src = url;
        });
        let side = Math.min(ART_SIDE, Math.max(image.naturalWidth, image.naturalHeight));
        let data = '';
        for (;;) {
          const k = side / Math.max(image.naturalWidth, image.naturalHeight);
          const c = doc.createElement('canvas');
          c.width = Math.max(1, Math.round(image.naturalWidth * k));
          c.height = Math.max(1, Math.round(image.naturalHeight * k));
          c.getContext('2d').drawImage(image, 0, 0, c.width, c.height);
          data = c.toDataURL('image/png');
          if ((data.length - 22) * 3 / 4 <= ART_BYTES || side <= 32) break;
          side = Math.floor(side * 15 / 16);
        }
        const name = (file.name || t('Artwork')).replace(/[\x00-\x1f]/g, '').slice(0, 80).trim() || t('Artwork');
        const asset = { id: `art-${Date.now().toString(36)}-${(counter++).toString(36)}`, name, tags: '', pack: '', data };
        sheet = { ...sheet, assets: [...sheet.assets, asset] };
        syncArt(asset.id);
        el('#closer-sheet-tool').value = 'stamp';
        el('#closer-sheet-stamp').value = 'art';
        syncTool();
        save();
      } catch (error) {
        say(error.message || t('This picture could not be read.'));
      }
    }

    function syncArt(chosen) {
      const select = el('#closer-sheet-art');
      if (!select) return;
      const keep = chosen || select.value;
      select.innerHTML = sheet.assets.map(asset => `<option value="${escapeHtml(asset.id)}">${escapeHtml(asset.name)}</option>`).join('');
      if (keep && sheet.assets.some(asset => asset.id === keep)) select.value = keep;
    }

    function syncTool() {
      const tool = el('#closer-sheet-tool')?.value;
      const stamp = el('#closer-sheet-stamp')?.value;
      el('#closer-sheet-color-field').hidden = tool !== 'brush';
      el('#closer-sheet-stamp-field').hidden = tool !== 'stamp';
      el('#closer-sheet-art-field').hidden = tool !== 'stamp' || stamp !== 'art';
      if (tool === 'stamp') stampSheet();
    }

    function syncButtons() {
      const some = sheet.painting.length > 0;
      if (el('#closer-sheet-undo')) el('#closer-sheet-undo').disabled = !some;
      if (el('#closer-sheet-clear')) el('#closer-sheet-clear').disabled = !some;
    }

    function onFieldChange(event) {
      const id = event.target?.id;
      if (id === 'closer-sheet-tool' || id === 'closer-sheet-stamp') syncTool();
      if (id === 'closer-sheet-direction') {
        sheet = { ...sheet, art_direction: event.target.value };
        // The direction's look is the sheet's, until another is chosen.
        const style = directionLook(event.target.value);
        const select = el('#large-map-style');
        if (style && select && [...select.options].some(option => option.value === style)) {
          select.value = style;
          setLook(style);
        }
        save();
        onChange?.();
      }
    }

    /* ----- what the panel asks of it ---------------------------------- */

    function setFrame(frameSize) {
      const next = Number(frameSize?.height) / Number(frameSize?.width);
      if (Number.isFinite(next) && next > 0 && next !== ratio) {
        ratio = next;
        committed = null;
        redraw();
      }
    }

    function setLook(style) {
      if (!style || style === look) return;
      look = style;
      if (sheet.painting.some(item => item.tool === 'stamp' && item.stamp !== 'art')) stampSheet();
    }

    function dispose() {
      stopWatching?.();
      alive = false;
      view.clearTimeout(saveTimer);
      if (frame !== null) view.cancelAnimationFrame(frame);
    }

    return {
      attach, setFrame, setLook, dispose, redraw,
      // The export draws all of it; the preview its art direction, the
      // painting being laid over it here.
      body: () => ({ art_direction: sheet.art_direction, painting: sheet.painting, assets: sheet.assets }),
      previewBody: () => (sheet.art_direction ? { art_direction: sheet.art_direction } : null),
      strokes: () => sheet.painting.length,
    };
  }

  /* ----- the finished sheet: View and the tilted camera ------------------ */

  /* The finished sheet's tools, under its download: View shows the picture
     whole at its own pixels; Tilt stands it up on the map's ground. */
  function finishedTools({ doc, win, worldId, file, getJson, title }) {
    const view = win || doc.defaultView;
    const box = doc.createElement('div');
    box.className = 'closer-sheet-finished';
    const viewable = file.format === 'png' && Number(file.width) * Number(file.height) <= VIEW_PIXELS;
    box.innerHTML = `${viewable ? `<button type="button" class="btn btn-ghost btn-sm" id="closer-sheet-view">${escapeHtml(t('View'))}</button>` : ''}
      <fieldset class="closer-sheet-tilt">
        <legend>${escapeHtml(t('Tilted view'))}</legend>
        <label class="continent-export-field"><span>${escapeHtml(t('Camera tilt'))}</span>
          <input type="range" id="closer-sheet-pitch" min="20" max="75" step="1" value="58"></label>
        <label class="continent-export-field"><span>${escapeHtml(t('Sky'))}</span>
          <select id="closer-sheet-sky">${options(SKIES, 'clear')}</select></label>
        <button type="button" class="btn btn-ghost btn-sm" id="closer-sheet-tilt">${escapeHtml(t('Tilt this sheet'))}</button>
        <p class="closer-sheet-note" id="closer-sheet-tilt-status" role="status" aria-live="polite"></p>
        <img id="closer-sheet-tilt-img" class="closer-sheet-tilted" alt="${escapeHtml(t('Tilted view of the sheet'))}" hidden>
        <a class="continent-export-download" id="closer-sheet-tilt-download" hidden>${escapeHtml(t('Download the tilted view'))}</a>
      </fieldset>`;
    const node = selector => box.querySelector(selector);
    node('#closer-sheet-view')?.addEventListener('click', () => openView(doc, file, title));
    node('#closer-sheet-tilt').addEventListener('click', async () => {
      const button = node('#closer-sheet-tilt');
      const status = node('#closer-sheet-tilt-status');
      button.disabled = true;
      status.textContent = t('Drawing the tilted terrain…');
      const { ok, body } = await getJson(`/api/worlds/${encodeURIComponent(worldId)}/large-map/oblique`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: file.id, pitch: Number(node('#closer-sheet-pitch').value),
          sky: node('#closer-sheet-sky').value }),
      });
      button.disabled = false;
      if (!ok) {
        status.textContent = body?.error || t('The tilted view could not be drawn.');
        return;
      }
      const url = `/api/worlds/${encodeURIComponent(worldId)}/large-map/oblique?id=${encodeURIComponent(file.id)}&t=${Date.now()}`;
      const image = node('#closer-sheet-tilt-img');
      image.src = url;
      image.hidden = false;
      const link = node('#closer-sheet-tilt-download');
      link.href = url;
      link.download = `${String(file.name || 'sheet').replace(/\.[a-z]+$/i, '')} tilted.png`;
      link.hidden = false;
      status.textContent = [body.statement, ...(body.notes || [])].filter(Boolean).join(' ');
      view.requestAnimationFrame?.(() => image.scrollIntoView?.({ block: 'nearest' }));
    });
    return box;
  }

  /* The finished sheet whole, at its own pixels: fitted to the window
     first, then at full size to scroll across. */
  function openView(doc, file, title) {
    let dialog = doc.getElementById('closer-sheet-view-dialog');
    if (!dialog) {
      dialog = doc.createElement('dialog');
      dialog.id = 'closer-sheet-view-dialog';
      dialog.className = 'closer-sheet-view';
      dialog.setAttribute('aria-labelledby', 'closer-sheet-view-title');
      (doc.getElementById('app') || doc.body).append(dialog);
      dialog.addEventListener('click', event => {
        if (event.target.closest?.('[data-closer-view-close]')) dialog.close();
        if (event.target.closest?.('[data-closer-view-size]') || event.target.matches?.('img')) {
          const full = dialog.dataset.size !== 'full';
          dialog.dataset.size = full ? 'full' : 'fit';
          const toggle = dialog.querySelector('[data-closer-view-size]');
          toggle.textContent = t(full ? 'Fit' : 'Actual size');
          toggle.setAttribute('aria-pressed', String(full));
        }
      });
    }
    dialog.dataset.size = 'fit';
    dialog.innerHTML = `<header class="closer-sheet-view-head">
        <h3 id="closer-sheet-view-title">${escapeHtml(title || file.name)}</h3>
        <span class="closer-sheet-view-size">${escapeHtml(`${file.width} × ${file.height}`)}</span>
        <button type="button" class="btn btn-ghost btn-sm" data-closer-view-size aria-pressed="false">${escapeHtml(t('Actual size'))}</button>
        <button type="button" class="continent-panel-close" data-panel-close data-closer-view-close aria-label="${escapeHtml(t('Close sheet view'))}">×</button>
      </header>
      <div class="closer-sheet-view-body"><img src="${escapeHtml(file.url)}" alt="${escapeHtml(title || file.name)}"></div>`;
    if (!dialog.open) dialog.showModal?.();
    return dialog;
  }

  return { markup, createEditor, finishedTools, openView, directionLook, DIRECTIONS, STAMPS };
}));

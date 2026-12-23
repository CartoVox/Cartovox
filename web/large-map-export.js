/* Export › Large map… (world/large_maps.py): a continent map, a region map
   or the whole world (in one of the World map's projections), exported
   whole at 4K, 8K, 16K or any long side up to 16,384 pixels, as a PNG, or
   as a PDF or SVG with vectors over raster tiles.

   The panel asks for the size, the view, the format, the lettering size and
   the layers; every change asks the server for the plan (the picture's size
   and the export's time, disk and memory on this machine), and a request
   that will not fit is refused before it starts. Export runs as a job in the
   build dock; when it finishes the panel and the dock offer the file to
   download, and the panel offers the map's last file whenever it opens.

   Render Studio on a continent, region or disc map opens the same panel as
   that map's sheet (`studio`): a live preview of the picture drawn small
   (POST …/large-map/preview), a map look for this picture alone, a title,
   and a disc's sheet cut round, over the same choices and the same export;
   its art direction, painting, artwork, View and tilted camera are
   closer-sheet.js's.

   Markup and requests only: the viewer (continent-maps.js) opens it and
   places it beside its other panels; the World map's Export menu
   (map-exports.js) opens it for the whole world. */
(function attachLargeMapExport(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLargeMapExport = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function largeMapExportModule() {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (_match, name) => String(values[name] ?? ''));
  const SIZES = Object.freeze([
    { value: '4k', label: '4K · 4,096 px' },
    { value: '8k', label: '8K · 8,192 px' },
    { value: '16k', label: '16K · 16,384 px' },
    { value: 'custom', label: 'Custom' },
  ]);
  const FORMATS = Object.freeze([
    { value: 'png', label: 'PNG picture' },
    { value: 'pdf', label: 'PDF, vectors over tiles' },
    { value: 'svg', label: 'SVG, vectors over tiles' },
  ]);
  const LETTERING = Object.freeze([
    { value: '', label: 'Automatic' },
    { value: '1', label: 'As on screen' },
    { value: '1.5', label: '1.5 times' },
    { value: '2', label: 'Twice' },
    { value: '3', label: 'Three times' },
  ]);
  /* world/large_maps.py LAYERS, and which are on unless unticked. */
  const LAYERS = Object.freeze([
    { value: 'coast', label: 'Coast', on: true },
    { value: 'rivers', label: 'Rivers', on: true },
    { value: 'borders', label: 'Borders', on: true },
    { value: 'symbols', label: 'Symbols', on: true },
    { value: 'labels', label: 'Names', on: true },
    { value: 'places', label: 'Places', on: true },
    { value: 'pins', label: 'Story pins', on: true },
    { value: 'graticule', label: 'Graticule', on: false },
    { value: 'furniture', label: 'Title, scale and north arrow', on: true },
  ]);
  const MIN_PX = 1024;
  const MAX_PX = 16384;
  const CHOICES_KEY = 'cartovox.largeMapChoices.v1';
  /* Each summit's height after its name, as the World map's Peak heights
     switch writes it (world/world_labels.py clean_heights). */
  const PEAK_HEIGHTS = Object.freeze([
    { value: '', label: 'Names only' },
    { value: 'metric', label: 'In metres' },
    { value: 'imperial', label: 'In feet' },
  ]);

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function bytesText(bytes) {
    const value = Number(bytes) || 0;
    if (value >= 1024 ** 3) return `${decimalText((value / 1024 ** 3).toFixed(1))} GB`;
    return `${Math.max(1, Math.round(value / 1024 ** 2))} MB`;
  }

  function timeText(seconds) {
    const value = Math.max(1, Math.round(Number(seconds) || 0));
    if (value < 90) return t('{count} s', { count: value });
    if (value < 5400) return t('{count} min', { count: Math.round(value / 60) });
    return t('{count} h', { count: decimalText((value / 3600).toFixed(1)) });
  }

  const LEVEL_NAMES = Object.freeze({ standard: 'Standard', high: 'High', ultra: 'Ultra' });

  function cellText(km) {
    const metres = (Number(km) || 0) * 1000;
    return metres >= 1000 ? t('{size} km', { size: decimalText((metres / 1000).toFixed(metres >= 10000 ? 0 : 1)) })
      : t('{size} m', { size: metres < 10 ? decimalText(metres.toFixed(1)) : Math.round(metres) });
  }

  function detailText(detail, pixelKm) {
    if (detail?.grid_km != null) {
      const scale = t('Image scale ≈ {pixel} per pixel. Saved world grid ≈ {cell} per cell.', {
        pixel: cellText(pixelKm), cell: cellText(detail.grid_km) });
      return detail.fine_relief
        ? `${scale} ${t('Land relief is drawn at the export size using the zoomed map’s terrain detail.')}`
        : scale;
    }
    if (!detail?.enlarged) return '';
    const said = t('Drawn from {cell} detail; sizes above {px} px are enlarged.', {
      cell: cellText(detail.cell_km), px: deviceNumber(Number(detail.native_px)) });
    // A continent's finer detail is drawn where it is built.
    if (detail.finer) {
      return `${said} ${t('Where finer detail is built it is drawn from {cell} cells, up to {px} px.', {
        cell: cellText(detail.finer.cell_km), px: deviceNumber(Number(detail.finer.native_px)) })}`;
    }
    return detail.fills
      ? `${said} ${t('{level} detail would fill it.', { level: t(LEVEL_NAMES[detail.fills.level] || detail.fills.level) })}`
      : said;
  }

  function options(rows, chosen) {
    return rows.map(row => `<option value="${escapeHtml(row.value)}"${row.value === chosen ? ' selected' : ''}>${escapeHtml(t(row.label))}</option>`).join('');
  }

  /* Peak heights is offered where the export names summits: the World map
     and continents do, a region's names are its realms and towns. */
  function offersPeakHeights(subject, layers) {
    return subject?.kind !== 'region' && layers.some(layer => layer.value === 'labels');
  }

  /* The subject as a query (studio_routes/large_maps.py request_from_query). */
  function subjectParams(subject, projection = '') {
    const params = new URLSearchParams();
    if (subject.kind === 'world') {
      params.set('scope', 'world');
      params.set('projection', projection || subject.projection || 'equirectangular');
    } else if (subject.kind === 'region') {
      params.set('region', subject.id);
      params.set('level', subject.level || 'standard');
    } else {
      params.set('number', String(subject.number));
    }
    return params;
  }

  /* One map's exports, whichever mode the panel was in (Export or Render
     Studio): the whole world's in any projection. */
  function subjectKey(subject) {
    if (subject?.kind === 'world') return 'world';
    if (subject?.kind === 'region') return `region:${subject.id}:${subject.level || 'standard'}`;
    return `continent:${subject?.number}`;
  }

  /* The choices as the plan's query string (studio_routes/large_maps.py). */
  function planQuery(subject, choice) {
    const params = subjectParams(subject, choice.projection);
    params.set('size', choice.size);
    params.set('view', choice.view);
    if (choice.season) params.set('season', choice.season);
    params.set('format', choice.format);
    if (choice.text_scale) params.set('text_scale', choice.text_scale);
    if (choice.peak_heights) params.set('peak_heights', choice.peak_heights);
    params.set('layers', choice.layers.length ? choice.layers.join(',') : 'none');
    return params.toString();
  }

  function createPanel({ doc, win, host, getJson, poll, onLayout, id = 'continent-export' }) {
    let panel = null;
    let current = null;
    let planRequest = 0;
    let planTimer = 0;
    let planKey = null;
    // Render Studio's live preview: the newest asked for wins.
    let previewRequest = 0;
    // Render Studio's art direction, painting and artwork (closer-sheet.js).
    let sheetEditor = null;
    let previewTimer = 0;
    let previewUrl = '';
    /* By map (subjectKey): the exports still running and the last file
       each finished with. A job outlives the panel: closed, reopened,
       switched to Render Studio or put away for the atlas plates while it
       ran, the panel still offers the file when it next shows that map. */
    const running = new Map();
    const files = new Map();
    let latestRequest = 0;

    function el(selector) { return panel?.querySelector(selector); }

    function showing(key) { return Boolean(current) && subjectKey(current.subject) === key; }

    function build() {
      if (panel) return panel;
      panel = doc.createElement('aside');
      panel.id = id;
      panel.className = 'continent-panel continent-export';
      panel.hidden = true;
      panel.setAttribute('aria-labelledby', 'continent-export-title');
      host.appendChild(panel);
      panel.addEventListener('change', onChange);
      panel.addEventListener('input', event => { if (event.target.id === 'large-map-custom') onChange(); });
      panel.addEventListener('click', onClick);
      return panel;
    }

    function choice() {
      const sizeChoice = el('#large-map-size')?.value || '4k';
      const custom = Math.round(Number(el('#large-map-custom')?.value) || 0);
      const view = el('#large-map-view')?.value || 'relief';
      // The view on screen exports with its key's choices (classes,
      // property, parameters, switches); another view with its defaults.
      const chosen = current?.choices && view === current.view ? current.choices : null;
      return {
        ...(chosen?.variant ? { variant: chosen.variant } : {}),
        ...(chosen ? { choices: { include: chosen.include, parameters: chosen.parameters, overlays: chosen.overlays } } : {}),
        size: sizeChoice === 'custom' ? String(Math.max(MIN_PX, Math.min(MAX_PX, custom || MIN_PX))) : sizeChoice,
        view: el('#large-map-view')?.value || 'relief',
        season: el('#large-map-season-field')?.hidden ? '' : (el('#large-map-season')?.value || ''),
        format: el('#large-map-format')?.value || 'png',
        text_scale: el('#large-map-lettering')?.value || '',
        peak_heights: el('#large-map-peak-heights')?.value || '',
        projection: el('#large-map-projection')?.value || current?.subject?.projection || '',
        layers: [...panel.querySelectorAll('[data-large-map-layer]')].filter(box => box.checked).map(box => box.value),
        // Render Studio's sheet: its look, title and a disc's round cut.
        style: el('#large-map-style')?.value || '',
        title: (el('#large-map-title')?.value || '').trim(),
        round: Boolean(el('#large-map-round')?.checked),
      };
    }

    /* The export's body for the choices: what Export and the preview send.
       The preview carries the art direction alone: the painting is laid
       over it in the browser (closer-sheet.js). */
    function exportBody(asked, picked, { preview = false } = {}) {
      const sheet = asked.studio && sheetEditor ? (preview ? sheetEditor.previewBody() : sheetEditor.body()) : null;
      const subject = asked.subject.kind === 'world'
        ? { kind: 'world', projection: picked.projection || asked.subject.projection } : asked.subject;
      return {
        subject, size: picked.size, view: picked.view, season: picked.season || null,
        format: picked.format, layers: picked.layers, text_scale: picked.text_scale || null,
        ...(picked.peak_heights ? { peak_heights: picked.peak_heights } : {}),
        ...(graticuleStep(picked) ? { graticule_step: graticuleStep(picked) } : {}),
        ...(asked.studio && picked.style ? { style: picked.style } : {}),
        ...(asked.studio && picked.title ? { title: picked.title } : {}),
        ...(asked.studio && asked.disc && picked.round ? { round: true } : {}),
        ...(sheet ? { sheet } : {}),
      };
    }

    /* The graticule at the viewer's grid spacing, while its grid is on
       and the Graticule layer is ticked (continent-grid.js). */
    function graticuleStep(picked) {
      return current?.grid?.step && picked.layers.includes('graticule') ? current.grid.step : null;
    }

    function render() {
      const { views, seasons } = current;
      const viewOptions = views.map(view => ({ value: view.id, label: view.title }));
      // The whole world: drawn in one of the World map's projections, with
      // the layers a whole world draws (no names, symbols or roads).
      const world = current.subject.kind === 'world';
      // The graticule starts ticked while the viewer's grid is on.
      const layers = LAYERS.filter(layer => !current.layers || current.layers.includes(layer.value))
        .map(layer => (world && layer.value === 'furniture' ? { ...layer, label: 'Title' } : layer))
        .map(layer => (layer.value === 'graticule' && current.grid ? { ...layer, on: true } : layer));
      const summits = offersPeakHeights(current.subject, layers);
      const projectionField = world ? `<label class="continent-export-field"><span>${escapeHtml(t('Projection'))}</span>
            <select id="large-map-projection">${options(current.projections || [], current.subject.projection)}</select></label>` : '';
      const studio = Boolean(current.studio);
      const intro = studio
        ? t('The sheet of {name}: its own ground at its own detail, with its names, places, borders and rivers, drawn at the size you choose, in its own art direction, painting and tilted view.', { name: current.name || '' })
        : world
          ? t('Drawn tile by tile at the size you choose, in the projection you choose. The whole world is exported.')
          : t('Drawn tile by tile at the size you choose, with its names and symbols set for that size. {name} is exported whole.', { name: current.name || '' });
      const studioFields = studio ? `<figure class="large-map-preview" id="large-map-preview" data-state="waiting">
            <img id="large-map-preview-img" alt="${escapeHtml(t('Preview of the sheet'))}" hidden>
            <figcaption id="large-map-preview-note" role="status" aria-live="polite">${escapeHtml(t('Drawing the preview…'))}</figcaption>
          </figure>
          <label class="continent-export-field"><span>${escapeHtml(t('Map look'))}</span>
            <select id="large-map-style">${options(current.styles || [], current.style || '')}</select></label>
          <label class="continent-export-field"><span>${escapeHtml(t('Title'))}</span>
            <input type="text" id="large-map-title" maxlength="80" placeholder="${escapeHtml(current.name || '')}"></label>
          ${current.disc ? `<label class="continent-export-check"><input type="checkbox" id="large-map-round" checked> ${escapeHtml(t('Round sheet: the disc on paper'))}</label>` : ''}
          ${win.AtlasCloserSheet?.markup() || ''}` : '';
      panel.innerHTML = `<header class="continent-panel-head">
          <div class="continent-panel-title">
            <span class="continent-panel-kind">${escapeHtml(t(studio ? 'Render Studio' : 'Export'))}</span>
            <h3 id="continent-export-title">${escapeHtml(studio ? t('Sheet of {name}', { name: current.name || '' }) : t('Large map'))}</h3>
          </div>
          <button type="button" class="continent-panel-close" data-panel-close data-large-map-close aria-label="${escapeHtml(t(studio ? 'Close Render Studio' : 'Close large map'))}">×</button>
        </header>
        <div class="continent-panel-body">
          <p class="continent-export-intro">${escapeHtml(intro)}</p>
          ${studioFields}
          ${projectionField}
          <label class="continent-export-field"><span>${escapeHtml(t('Size'))}</span>
            <select id="large-map-size">${options(SIZES, current.size || '4k')}</select></label>
          <label class="continent-export-field" id="large-map-custom-field" hidden><span>${escapeHtml(t('Pixels on the long side'))}</span>
            <input type="number" id="large-map-custom" min="${MIN_PX}" max="${MAX_PX}" step="1" value="12000"></label>
          <label class="continent-export-field"><span>${escapeHtml(t('View'))}</span>
            <select id="large-map-view">${options(viewOptions, current.view)}</select></label>
          <label class="continent-export-field" id="large-map-season-field" hidden><span>${escapeHtml(t('Season'))}</span>
            <select id="large-map-season">${options([{ value: '', label: 'The year' }, ...seasons.map(season => ({ value: season, label: current.seasonLabels?.[season] || season }))], current.season || '')}</select></label>
          <label class="continent-export-field"><span>${escapeHtml(t('Format'))}</span>
            <select id="large-map-format">${options(FORMATS, 'png')}</select></label>
          <label class="continent-export-field"><span>${escapeHtml(t('Lettering'))}</span>
            <select id="large-map-lettering">${options(LETTERING, '')}</select></label>
          ${summits ? `<label class="continent-export-field"><span>${escapeHtml(t('Peak heights'))}</span>
            <select id="large-map-peak-heights">${options(PEAK_HEIGHTS, '')}</select></label>` : ''}
          <fieldset class="continent-export-layers">
            <legend>${escapeHtml(t('Layers'))}</legend>
            ${layers.map(layer => `<label><input type="checkbox" data-large-map-layer value="${layer.value}"${layer.on ? ' checked' : ''}> ${escapeHtml(t(layer.label))}</label>`).join('')}
          </fieldset>
          <p class="continent-export-estimate" id="large-map-estimate" role="status" aria-live="polite"></p>
          <p class="continent-export-estimate" id="large-map-detail" hidden></p>
          <div class="continent-panel-actions">
            <button type="button" class="btn btn-primary btn-sm" id="large-map-start" data-large-map-start disabled>${escapeHtml(t(studio ? 'Render this sheet' : 'Export large map'))}</button>
          </div>
          <p class="continent-export-result" id="large-map-result" role="status" aria-live="polite"></p>
        </div>`;
      restore();
      syncFields();
      sheetEditor?.dispose();
      sheetEditor = null;
      if (studio && win.AtlasCloserSheet) {
        sheetEditor = win.AtlasCloserSheet.createEditor({
          doc, win, worldId: current.worldId, subject: current.subject, getJson,
          ensurePainting: current.ensurePainting, requestConfirmation: current.requestConfirmation,
        });
        sheetEditor.attach(panel);
        sheetEditor.setLook(choice().style || current.style);
      }
    }

    /* The last choices (size, format, lettering, peak heights and the
       layers ticked) come back the next time, as the vector map's do; the
       graticule keeps following the viewer's grid. */
    function storage() {
      try { return win?.localStorage || globalThis.localStorage || null; } catch (_error) { return null; }
    }
    function remember(picked) {
      try {
        const named = SIZES.some(row => row.value === picked.size);
        const layers = {};
        for (const box of panel.querySelectorAll?.('[data-large-map-layer]') || []) {
          if (box.value !== 'graticule') layers[box.value] = Boolean(box.checked);
        }
        const store = storage();
        store?.setItem(CHOICES_KEY, JSON.stringify({
          size: named ? picked.size : 'custom',
          custom: named ? null : Number(picked.size),
          format: picked.format, text_scale: picked.text_scale, peak_heights: picked.peak_heights, layers,
        }));
      } catch (_error) { /* a full or blocked store just forgets */ }
    }
    function restore() {
      let saved = null;
      const store = storage();
      try { saved = JSON.parse(store?.getItem(CHOICES_KEY) || 'null'); } catch (_error) { saved = null; }
      if (!saved || typeof saved !== 'object') return;
      for (const [id, value] of [['#large-map-size', saved.size], ['#large-map-format', saved.format],
        ['#large-map-lettering', saved.text_scale], ['#large-map-peak-heights', saved.peak_heights]]) {
        const select = el(id);
        // Only a value the select still offers.
        if (select && typeof value === 'string' && [...(select.options || [])].some(option => option.value === value)) {
          select.value = value;
        }
      }
      const custom = el('#large-map-custom');
      if (custom && Number.isFinite(saved.custom) && saved.custom >= MIN_PX && saved.custom <= MAX_PX) {
        custom.value = String(Math.round(saved.custom));
      }
      if (saved.layers && typeof saved.layers === 'object') {
        for (const box of panel.querySelectorAll?.('[data-large-map-layer]') || []) {
          if (typeof saved.layers[box.value] === 'boolean') box.checked = saved.layers[box.value];
        }
      }
    }

    function syncFields() {
      const sizeChoice = el('#large-map-size')?.value;
      el('#large-map-custom-field').hidden = sizeChoice !== 'custom';
      const view = current.views.find(row => row.id === el('#large-map-view')?.value);
      el('#large-map-season-field').hidden = !view?.seasonal;
    }

    function onChange(event) {
      if (!current) return;
      // The painting tools change the strokes, never the plan or the
      // preview under them; the art direction changes both.
      const id = event?.target?.id || '';
      if (id.startsWith('closer-sheet-') && id !== 'closer-sheet-direction') return;
      if (id === 'large-map-style') sheetEditor?.setLook(event.target.value);
      syncFields();
      schedulePlan();
      // The format changes the file, never the picture.
      if (current.studio && event?.target?.id !== 'large-map-format') {
        win.clearTimeout(previewTimer);
        previewTimer = win.setTimeout(refreshPreview, 450);
      }
    }

    /* Render Studio's live preview: the sheet drawn small by the server, as
       the render will draw it. A newer change replaces an answer still on
       its way. */
    async function refreshPreview() {
      if (!current?.studio) return;
      const asked = current;
      const ticket = ++previewRequest;
      const figure = el('#large-map-preview');
      const note = el('#large-map-preview-note');
      figure.dataset.state = 'drawing';
      figure.setAttribute('aria-busy', 'true');
      note.textContent = t('Drawing the preview…');
      let blob = null;
      let error = '';
      try {
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(asked.worldId)}/large-map/preview`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(exportBody(asked, choice(), { preview: true })),
        });
        if (response.ok) blob = await response.blob();
        else error = (await response.json().catch(() => ({}))).error || '';
      } catch (_error) {
        error = '';
      }
      if (ticket !== previewRequest || current !== asked) return;
      figure.removeAttribute('aria-busy');
      if (!blob) {
        figure.dataset.state = 'failed';
        note.textContent = error || t('The preview could not be drawn.');
        return;
      }
      if (previewUrl) win.URL?.revokeObjectURL?.(previewUrl);
      previewUrl = win.URL?.createObjectURL?.(blob) || '';
      const image = el('#large-map-preview-img');
      image.src = previewUrl;
      image.hidden = false;
      figure.dataset.state = 'ready';
      note.textContent = t('The render in small, its names and lines shrunk with it.');
    }

    function schedulePlan(immediate = false) {
      const query = planQuery(current.subject, choice());
      // A custom number emits input and then change when it loses focus.
      // The second event must not invalidate the plan for the same number.
      if (query === planKey && panel.dataset.plan !== 'error') return;
      planKey = query;
      const asked = ++planRequest;
      const worldId = current.worldId;
      win.clearTimeout(planTimer);
      panel.dataset.plan = 'pending';
      el('#large-map-estimate').textContent = t('Working out the size…');
      if (el('#large-map-detail')) el('#large-map-detail').hidden = true;
      el('#large-map-start').disabled = true;
      if (immediate) refreshPlan(worldId, query, asked);
      else planTimer = win.setTimeout(() => refreshPlan(worldId, query, asked), 220);
    }

    async function refreshPlan(worldId, query, asked) {
      if (asked !== planRequest || !current) return;
      const { ok, body } = await getJson(`/api/worlds/${encodeURIComponent(worldId)}/large-map/plan?${query}`);
      if (asked !== planRequest || !current) return;
      const estimate = el('#large-map-estimate');
      const start = el('#large-map-start');
      panel.dataset.plan = ok ? (body.estimate?.fits && body.cost?.fits !== false ? 'fits' : 'refused') : 'error';
      // Strokes are measured on the frame's own proportions.
      if (ok) sheetEditor?.setFrame(body.subject);
      if (!ok) {
        estimate.textContent = body.error || t('The large map could not be planned.');
        return;
      }
      const sum = body.estimate || {};
      const forecast = body.cost;
      const costText = win.AtlasJobCosts?.text(forecast, forecast?.fits === false ? 'error' : 'text');
      estimate.textContent = sum.refusal?.reason === 'disk' ? sum.refusal.message
        : forecast?.fits === false ? costText
        : t('{width} × {height} px · {size} on disk. {cost}', {
          width: deviceNumber(Number(body.width)), height: deviceNumber(Number(body.height)),
          size: bytesText(sum.disk_bytes),
          cost: costText || t('about {time}', { time: timeText(sum.seconds) }) });
      const detail = el('#large-map-detail');
      if (detail) {
        detail.textContent = detailText(body.detail, body.km_per_px);
        detail.hidden = !detail.textContent;
      }
      start.disabled = !sum.fits || forecast?.fits === false;
      win.AtlasHelpers?.tellUndrawableScripts?.(body, doc);
    }

    /* The finished file in the panel: its download and, for a PNG, the
       poster. `fresh` for an export just finished; otherwise the last one
       kept for this map (GET …/large-map/latest). */
    function showFile(file, fresh) {
      const result = el('#large-map-result');
      if (!result) return;
      panel.dataset.export = 'completed';
      const said = fresh ? t('The large map is ready.') : t('Your last large map is kept.');
      result.innerHTML = `${escapeHtml(said)} <a class="continent-export-download" id="large-map-download" href="${escapeHtml(file.url)}" download="${escapeHtml(file.name)}">${escapeHtml(t('Download {name}', { name: file.name }))}</a>`;
      if (file.format === 'png') result.append(posterForm(file));
      // Render Studio's finished sheet: View it whole, or tilt it.
      if (current.studio && win.AtlasCloserSheet) {
        result.append(win.AtlasCloserSheet.finishedTools({
          doc, win, worldId: current.worldId, file, getJson,
          title: current.name || file.name }));
      }
    }

    /* What the panel says when it opens on a map: its export still
       running, or the last file it made, from here or the server's
       export cache (kept after a reload, pruned to the newest few). */
    async function showLast() {
      const key = subjectKey(current.subject);
      if (running.has(key)) {
        panel.dataset.export = 'running';
        el('#large-map-result').textContent = t('Exporting the large map; follow it in the build dock.');
      } else if (files.has(key)) {
        showFile(files.get(key), false);
      }
      const ticket = ++latestRequest;
      const { ok, body } = await getJson(`/api/worlds/${encodeURIComponent(current.worldId)}/large-map/latest?${subjectParams(current.subject)}`);
      if (ticket !== latestRequest || !showing(key) || !ok) return;
      const latest = body?.latest?.url ? body.latest : null;
      if (running.has(key)) {
        // An export whose end this page never heard (another job's
        // progress took the dock) is over once a newer file is kept.
        if (!latest || Number(latest.finished_at) < running.get(key)) return;
        running.delete(key);
      }
      if (latest) {
        files.set(key, latest);
        showFile(latest, false);
      } else if (files.has(key)) {
        // Pruned since: the link would only say it is gone.
        files.delete(key);
        el('#large-map-result').textContent = '';
        delete panel.dataset.export;
      }
    }

    async function start() {
      if (!current) return;
      const asked = current;
      await win.AtlasHelpers?.warnUndrawableScripts?.(asked.worldId, {
        title: (el('#large-map-title')?.value || '').trim(),
      }, win.fetch?.bind(win), doc);
      const key = subjectKey(asked.subject);
      const picked = choice();
      remember(picked);
      el('#large-map-start').disabled = true;
      el('#large-map-result').textContent = t('Starting the large map…');
      const body = exportBody(asked, picked);
      const { ok, body: answer } = await getJson(`/api/worlds/${encodeURIComponent(asked.worldId)}/large-map/export`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      if (!ok) {
        if (showing(key)) {
          if (answer.cost?.fits === false) panel.dataset.plan = 'refused';
          el('#large-map-result').textContent = win.AtlasJobCosts?.text(answer.cost, 'error') || answer.error || t('The large map could not start.');
          el('#large-map-start').disabled = panel.dataset.plan !== 'fits';
        }
        return;
      }
      // When it began, in the server's seconds (latest's finished_at).
      running.set(key, Math.floor(Date.now() / 1000));
      latestRequest += 1;
      if (showing(key)) {
        panel.dataset.export = 'running';
        el('#large-map-result').textContent = t('Exporting the large map; follow it in the build dock.');
      }
      // Kept whether or not the panel still shows this map: the build dock
      // offers the file too (job-presentation.js).
      const finished = (state, data) => {
        running.delete(key);
        const file = state === 'completed' && data?.outputs?.large_map?.url ? data.outputs.large_map : null;
        if (file) files.set(key, file);
        if (!showing(key)) return;
        el('#large-map-start').disabled = panel.dataset.plan !== 'fits';
        if (file) {
          showFile(file, true);
          return;
        }
        panel.dataset.export = state === 'cancelled' ? 'cancelled' : 'failed';
        el('#large-map-result').textContent = state === 'cancelled'
          ? t('The large map was stopped.') : t('The large map failed.');
      };
      poll?.(asked.worldId, {
        kind: 'large_map_export',
        onComplete: data => finished('completed', data),
        onFailure: data => finished('failed', data),
        onCancel: data => finished('cancelled', data),
      });
    }

    /* A finished PNG printed across A4 or Letter pages
       (GET …/large-map/poster, world/poster_print.py). */
    function posterForm(file) {
      const form = document.createElement('div');
      form.className = 'continent-export-field large-map-poster';
      form.innerHTML = `<span>${escapeHtml(t('Print as a poster'))}</span>
        <select id="large-map-poster-paper" aria-label="${escapeHtml(t('Paper'))}"><option value="a4">A4</option><option value="letter">${escapeHtml(t('Letter'))}</option></select>
        <select id="large-map-poster-orientation" aria-label="${escapeHtml(t('Pages'))}"><option value="landscape">${escapeHtml(t('Landscape page'))}</option><option value="portrait">${escapeHtml(t('Portrait'))}</option></select>
        <input id="large-map-poster-across" type="number" min="1" max="20" value="3" aria-label="${escapeHtml(t('Pages across'))}">
        <span aria-hidden="true">×</span>
        <input id="large-map-poster-down" type="number" min="1" max="20" value="2" aria-label="${escapeHtml(t('Pages down'))}">
        <a class="btn btn-ghost btn-sm" id="large-map-poster" href="#">${escapeHtml(t('Poster PDF'))}</a>`;
      const link = form.querySelector('#large-map-poster');
      const update = () => {
        const query = new URLSearchParams({ paper: form.querySelector('#large-map-poster-paper').value,
          orientation: form.querySelector('#large-map-poster-orientation').value,
          across: form.querySelector('#large-map-poster-across').value, down: form.querySelector('#large-map-poster-down').value });
        link.href = file.url.replace('/large-map/download?', '/large-map/poster?') + '&' + query;
      };
      form.addEventListener('input', update); form.addEventListener('change', update);
      update();
      return form;
    }

    function onClick(event) {
      if (event.target.closest?.('[data-large-map-close]')) { close(); return; }
      if (event.target.closest?.('[data-large-map-start]')) start();
    }

    /* `options`: the world, the subject ({kind, number} or {kind, id,
       level}), its name, its views and seasons, and the view on screen. */
    function open(settings) {
      build();
      current = { ...settings };
      render();
      panel.hidden = false;
      onLayout?.();
      planKey = null;
      schedulePlan(true);
      showLast();
      if (current.studio) refreshPreview();
      el(current.studio ? '#large-map-style' : '#large-map-size')?.focus({ preventScroll: true });
    }

    function close() {
      current = null;
      sheetEditor?.dispose();
      sheetEditor = null;
      planRequest += 1;
      previewRequest += 1;
      latestRequest += 1;
      win.clearTimeout(planTimer);
      win.clearTimeout(previewTimer);
      if (previewUrl) win.URL?.revokeObjectURL?.(previewUrl);
      previewUrl = '';
      if (panel) {
        panel.hidden = true;
        panel.innerHTML = '';
        delete panel.dataset.plan;
        delete panel.dataset.export;
      }
    }

    return { open, close, isOpen: () => Boolean(current), studio: () => Boolean(current?.studio),
      element: () => panel };
  }

  return { createPanel, planQuery, subjectKey, offersPeakHeights, SIZES, FORMATS, LAYERS };
}));

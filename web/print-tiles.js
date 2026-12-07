/* Interlocking map tiles for a 3D printer (world/print_tiles.py): a dialog
   choosing the tiles' shape and size, the print's width, the relief, the
   joints and the printer's bed, with the plan read back from the server
   (tile count, the largest tile against the bed, triangles and download
   size) before anyone waits for the zip. The zip comes from the World map
   (…/export/print-tiles), a continent map (…/continent-print-tiles) or a
   region map (…/region-print-tiles). Opened from the World map's Export
   menu (#btn-dl-print-tiles) and from a continent's or region's Export
   menu (web/continent-maps.js). */
(function attach(root, factory) {
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPrintTiles = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* The settings the server takes (world/print_tiles.py DEFAULTS), with the
     values the dialog opens on. */
  const FIELDS = ['shape', 'tile_mm', 'width_mm', 'exaggeration', 'base_mm', 'sea', 'joint',
    'clearance_mm', 'magnet_d_mm', 'magnet_depth_mm', 'sample_mm', 'bed_x_mm', 'bed_y_mm', 'bed_z_mm'];
  const PLAN_DELAY_MS = 300;

  const t = (key, values) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (values && name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, ch => (
    {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
  const number = value => {
    const format = globalThis.AtlasFormatting?.localeString;
    const options = {maximumFractionDigits: 1};
    return typeof format === 'function' ? format(Number(value), options) : Number(value).toLocaleString('en-US', options);
  };
  const bytes = value => {
    const mb = value / 1048576;
    return mb >= 1 ? t('{size} MB', {size: number(Math.round(mb * 10) / 10)})
      : t('{size} KB', {size: number(Math.max(1, Math.round(value / 1024)))});
  };

  let host = null;
  let target = null;
  let timer = null;
  let request = null;
  let lastPlan = null;
  let cutting = null;
  /* The base the server raised for the magnets ({base, size}), told while
     the dialog still shows it. */
  let raised = null;

  /* The address of the open map's tiles, with ``query`` appended. */
  function tilesUrl(map, query) {
    const world = encodeURIComponent(map.worldId);
    if (map.scope === 'region') {
      return `/api/worlds/${world}/region-print-tiles?region=${encodeURIComponent(map.region)}`
        + `&level=${encodeURIComponent(map.level || 'standard')}&${query}`;
    }
    if (map.scope === 'continent') {
      return `/api/worlds/${world}/continent-print-tiles?number=${encodeURIComponent(map.number)}&${query}`;
    }
    return `/api/worlds/${world}/export/print-tiles?${query}`;
  }

  function node(id) { return host?.querySelector(`#print-tiles-${id}`); }

  function choices() {
    const out = {};
    for (const key of FIELDS) out[key] = node(key.replace(/_/g, '-'))?.value ?? '';
    out.threemf = node('threemf')?.checked ? '1' : '0';
    return out;
  }

  function query(values) {
    return Object.entries(values).map(([key, value]) => `${key}=${encodeURIComponent(value)}`).join('&');
  }

  function field(id, label, control) {
    return `<label id="print-tiles-${id}-field"><span>${escape(label)}</span>${control}</label>`;
  }

  function numberInput(id, min, max, step, value, extra = '') {
    return `<input id="print-tiles-${id}" type="number" min="${min}" max="${max}" step="${globalThis.AtlasFormatting?.decimalStep(value, min) ?? step}"`
      + ` value="${value}" inputmode="decimal" aria-describedby="print-tiles-plan"${extra}>`;
  }

  function select(id, options) {
    return `<select id="print-tiles-${id}">${options.map(([value, label]) =>
      `<option value="${value}">${escape(label)}</option>`).join('')}</select>`;
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'print-tiles';
    host.className = 'print-tiles';
    host.setAttribute('aria-labelledby', 'print-tiles-title');
    host.innerHTML = `<div class="modal-head"><div><span class="eyebrow">${escape(t('Export'))}</span>
        <h2 id="print-tiles-title">${escape(t('Interlocking map tiles'))}</h2></div>
        <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Interlocking map tiles'))}">&times;</button></div>
      <div class="modal-body print-tiles-body">
        <p class="side-note" id="print-tiles-what"></p>
        <fieldset class="print-tiles-group"><legend>${escape(t('Tiles'))}</legend>
          ${field('shape', t('Shape'), select('shape', [['square', t('Squares')], ['hex', t('Hexagons')]]))}
          ${field('tile-mm', t('Tile size, mm'), numberInput('tile-mm', 60, 250, 5, 150))}
          ${field('width-mm', t('Whole map width, mm'), numberInput('width-mm', 100, 5000, 10, 600))}
          ${field('sample-mm', t('Detail'), select('sample-mm', [['', t('Match the map')], ['0.5', t('Fine, every 0.5 mm')],
    ['1', t('Standard, every 1 mm')], ['2', t('Draft, every 2 mm')]]))}
        </fieldset>
        <fieldset class="print-tiles-group"><legend>${escape(t('Relief'))}</legend>
          ${field('exaggeration', t('Vertical exaggeration, times'), numberInput('exaggeration', 1, 1000, 1, '', ` placeholder="${escape(t('Automatic'))}"`))}
          ${field('base-mm', t('Base thickness, mm'), numberInput('base-mm', 2, 20, 0.5, 5))}
          ${field('sea', t('Sea'), select('sea', [['flat', t('Smooth sea')], ['shelf', t('Shelves only')], ['floor', t('Carved sea floor')]]))}
        </fieldset>
        <fieldset class="print-tiles-group"><legend>${escape(t('Joints'))}</legend>
          ${field('joint', t('Joint'), select('joint', [['dovetail', t('Dovetails')], ['magnet', t('Magnet sockets')], ['none', t('Plain edges')]]))}
          ${field('clearance-mm', t('Clearance, mm'), numberInput('clearance-mm', 0, 0.8, 0.05, 0.2))}
          ${field('magnet-d-mm', t('Magnet diameter, mm'), numberInput('magnet-d-mm', 2, 15, 0.5, 6))}
          ${field('magnet-depth-mm', t('Magnet depth, mm'), numberInput('magnet-depth-mm', 1, 10, 0.5, 3))}
        </fieldset>
        <fieldset class="print-tiles-group"><legend>${escape(t('Printer bed'))}</legend>
          ${field('bed-x-mm', t('Width, mm'), numberInput('bed-x-mm', 80, 1000, 1, 220))}
          ${field('bed-y-mm', t('Depth, mm'), numberInput('bed-y-mm', 80, 1000, 1, 220))}
          ${field('bed-z-mm', t('Height, mm'), numberInput('bed-z-mm', 40, 1000, 1, 250))}
        </fieldset>
        <label class="print-tiles-check"><input type="checkbox" id="print-tiles-threemf" checked>
          <span>${escape(t('Also one 3MF holding every tile'))}</span></label>
        <p class="side-note">${escape(t('A binary STL a tile, each closed and numbered underneath with a north arrow, an assembly sheet PDF with every tile’s number over the map, and a README with print settings.'))}</p>
      </div>
      <div class="modal-foot print-tiles-foot">
        <p id="print-tiles-plan" role="status" aria-live="polite"></p>
        <button type="button" class="btn btn-primary btn-sm" id="print-tiles-download" disabled>${escape(t('Download tiles'))}</button>
      </div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => close());
    host.addEventListener('cancel', event => { event.preventDefault(); close(); });
    host.addEventListener('input', () => schedule());
    host.addEventListener('change', () => schedule());
    node('download').addEventListener('click', () => download(doc));
    return host;
  }

  /* The joint's own fields: clearance for dovetails, the magnet's size for
     magnets, nothing for plain edges. */
  function syncFields() {
    const joint = node('joint').value;
    node('clearance-mm-field').hidden = joint === 'none';
    node('magnet-d-mm-field').hidden = joint !== 'magnet';
    node('magnet-depth-mm-field').hidden = joint !== 'magnet';
  }

  function schedule() {
    syncFields();
    clearTimeout(timer);
    cutting?.abort?.();
    cutting = null;
    node('download').disabled = true;
    timer = setTimeout(() => readPlan(), PLAN_DELAY_MS);
  }

  /* The plan in words a printer thinks in. */
  function describe(plan) {
    const parts = [t('{count} tiles ({columns} across, {rows} down), the largest {x} × {y} mm with its tabs; the whole map {width} × {depth} mm.', {
      count: number(plan.tiles), columns: number(plan.columns), rows: number(plan.rows),
      x: number(plan.largest_mm[0]), y: number(plan.largest_mm[1]),
      width: number(plan.map_mm[0]), depth: number(plan.map_mm[1])})];
    const relief = {times: number(plan.exaggeration), relief: number(plan.relief_mm), base: number(plan.base_mm),
      height: number(plan.height_mm)};
    parts.push(plan.exaggeration_auto
      ? t('Heights × {times}, chosen for you: {relief} mm of relief on a {base} mm base, {height} mm at the highest.', relief)
      : t('Heights × {times}: {relief} mm of relief on a {base} mm base, {height} mm at the highest.', relief));
    parts.push(t('About {triangles} triangles a tile; about {size} to download.', {
      triangles: number(Math.round(plan.tile_triangles / 1000) * 1000), size: bytes(plan.bytes)}));
    if (plan.oversize?.length) {
      parts.push(t('Tiles {tiles} are larger than the {x} × {y} mm bed.', {
        tiles: plan.oversize.slice(0, 8).join(', ') + (plan.oversize.length > 8 ? ' …' : ''),
        x: number(plan.bed_mm[0]), y: number(plan.bed_mm[1])}));
    }
    if (plan.too_tall) {
      parts.push(t('The highest ground is taller than the bed’s {z} mm.', {z: number(plan.bed_mm[2])}));
    }
    if (!plan.within_limit) parts.push(t('That is more triangles than a tile set may hold here. Choose a coarser detail.'));
    return parts.join(' ');
  }

  async function readPlan() {
    if (!target || !host?.open) return null;
    request?.abort?.();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    request = controller;
    const status = node('plan');
    status.textContent = t('Working out the tiles…');
    status.classList.remove('is-error');
    try {
      const response = await globalThis.fetch(tilesUrl(target, `plan=1&${query(choices())}`),
        controller ? {signal: controller.signal} : {});
      const body = await response.json().catch(() => ({}));
      if (request !== controller) return null;
      if (!response.ok) {
        lastPlan = null;
        status.textContent = globalThis.AtlasInterfaceLanguage?.say?.(body.i18n?.error, body.error)
          || body.error || t('The tiles could not be planned.');
        status.classList.add('is-error');
        return null;
      }
      lastPlan = body;
      const base = node('base-mm');
      if (body.base_raised_from != null) {
        base.value = String(body.base_mm);
        raised = {base: body.base_mm, size: body.magnet_d_mm};
      } else if (!(body.joint === 'magnet' && raised && Number(base.value) === raised.base
        && body.magnet_d_mm === raised.size)) {
        raised = null;
      }
      const note = raised ? t('The base is raised to {base} mm, the least that holds magnets {size} mm across.', {
        base: number(raised.base), size: number(raised.size)}) : '';
      status.textContent = [note, describe(body)].filter(Boolean).join(' ');
      const ready = body.fits_bed && body.within_limit;
      status.classList.toggle('is-error', !ready);
      node('download').disabled = !ready;
      return body;
    } catch (error) {
      if (error?.name === 'AbortError') return null;
      status.textContent = t('The tiles could not be planned.');
      status.classList.add('is-error');
      return null;
    }
  }

  function close() {
    clearTimeout(timer);
    request?.abort?.();
    cutting?.abort?.();
    cutting = null;
    if (host?.open) host.close();
    const opener = target?.opener;
    const shown = opener?.isConnected && opener.getClientRects?.().length;
    (shown ? opener : target?.menuButton)?.focus?.();
  }

  /* Cuts the tiles and saves the zip, saying so once it has saved. */
  async function download(doc) {
    if (!target || !lastPlan || cutting) return;
    const name = `${target.stem || 'map'}_map_tiles_${lastPlan.shape}_${lastPlan.tiles}.zip`;
    const status = node('plan');
    const button = node('download');
    const controller = typeof AbortController === 'function' ? new AbortController() : {};
    cutting = controller;
    button.disabled = true;
    status.classList.remove('is-error');
    status.textContent = t('Cutting the tiles: the zip saves as soon as it is ready.');
    try {
      const response = await globalThis.fetch(tilesUrl(target, query(choices())),
        controller.signal ? {signal: controller.signal} : {});
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(globalThis.AtlasInterfaceLanguage?.say?.(body.i18n?.error, body.error)
          || body.error || t('The tiles could not be cut.'));
      }
      const blob = await response.blob();
      if (cutting !== controller) return;
      globalThis.AtlasHelpers.saveBlob(blob, name, {document: doc});
      status.textContent = t('The zip has saved: {name}.', {name});
    } catch (error) {
      if (error?.name === 'AbortError' || cutting !== controller) return;
      status.textContent = error?.message || t('The tiles could not be cut.');
      status.classList.add('is-error');
    } finally {
      if (cutting === controller) {
        cutting = null;
        button.disabled = !(lastPlan?.fits_bed && lastPlan?.within_limit);
      }
    }
  }

  /* Opens the dialog for a map: {document, worldId, scope ('world',
     'continent' or 'region'), number, region, level, name, disc}. */
  function open(options = {}) {
    const doc = options.document || globalThis.document;
    if (!doc || !options.worldId) return null;
    build(doc);
    const name = String(options.name || '');
    target = {...options, scope: options.scope || 'world', opener: doc.activeElement,
      menuButton: options.menuButton || null,
      stem: name.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')};
    node('what').textContent = target.disc ? t('This disc’s ground, cut into numbered tiles that lock together.') : {
      world: t('The World map’s ground, cut into numbered tiles that lock together.'),
      continent: t('This continent’s ground, cut into numbered tiles that lock together.'),
      region: t('This region’s ground, cut into numbered tiles that lock together.'),
    }[target.scope] || '';
    lastPlan = null;
    raised = null;
    if (!host.open) host.showModal?.();
    node('shape')?.focus?.();
    schedule();
    return host;
  }

  /* The World map's Export menu item. */
  function onDocumentClick(event) {
    const item = event.target?.closest?.('#btn-dl-print-tiles');
    if (!item) return;
    event.preventDefault();
    const state = globalThis.AtlasHelpers?.appState?.() || {};
    if (!state.activeWorldId) return;
    open({document: item.ownerDocument, worldId: state.activeWorldId, scope: 'world',
      name: state.activeWorldData?.export_stem || state.activeWorldId,
      menuButton: item.ownerDocument.getElementById('btn-export-dropdown')});
  }
  if (typeof document !== 'undefined') document.addEventListener('click', onDocumentClick);

  return {open, close, tilesUrl, describe, FIELDS};
}));

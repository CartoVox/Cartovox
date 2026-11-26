/* Measure's Cutaway block: the ground under a finished measurement drawn as
   a textbook block diagram (world/cutaway.py, /cutaway-block). A line is the
   block's front edge; a closed shape is cut on its bounds. The dialog shows
   the drawing with what it crosses, an options popover for the depth shown,
   the vertical exaggeration and the layers, and downloads it as SVG, PNG or
   PDF. Opened by measure-tools.js; loads with the World workspace. */
(function attachAtlasCutawayBlock(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCutawayBlock = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function cutawayBlockModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const language = () => globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  // Each layer the drawing can leave out, with its name in the popover.
  const LAYERS = Object.freeze([
    ['geology', 'Rock and crust'], ['faults', 'Faults and plate motion'], ['magma', 'Magma and plumes'],
    ['groundwater', 'Groundwater'], ['ice', 'Ice'], ['ocean', 'Sea water'], ['soil', 'Soil'],
    ['wind', 'Wind and rain shadow'], ['labels', 'Names'],
  ]);

  /* The query a cutaway is read with. */
  function blockQuery(item, options = {}) {
    const path = (item.points || []).map(point =>
      `${Number(point.lat).toFixed(5)},${Number(point.lon).toFixed(5)}`).join(';');
    let query = `path=${encodeURIComponent(path)}${item.closed ? '&closed=1' : ''}`;
    if (options.format) {
      query += `&format=${options.format}&depth_km=${options.depth}&exaggeration=${options.exaggeration}`
        + `&layers=${encodeURIComponent(options.layers.length ? options.layers.join(',') : 'none')}`
        + `&lang=${encodeURIComponent(language())}&title=${encodeURIComponent(item.name || '')}`;
    }
    return query;
  }

  function create(context = {}) {
    const doc = context.document || globalThis.document;
    const request = context.fetch || globalThis.fetch?.bind(globalThis);
    const worldId = context.worldId || (() => null);
    const formatDistance = context.formatDistance || (km => `${Math.round(km)} km`);
    const formatHeight = context.formatHeight || (m => `${Math.round(m)} m`);
    let dialog = null;
    let block = null;   // {item, reading, depth, exaggeration, layers}
    let busy = 0;

    const url = query => `/api/worlds/${encodeURIComponent(worldId())}/cutaway-block?${query}`;
    const node = selector => dialog.querySelector(selector);

    function buildDialog() {
      if (dialog?.isConnected) return dialog;
      dialog = doc.createElement('dialog');
      dialog.id = 'cutaway-block';
      dialog.className = 'terrain-profile cutaway-block';
      dialog.setAttribute('aria-labelledby', 'cutaway-block-title');
      const layers = LAYERS.map(([key, label]) => `<label><input type="checkbox" data-cutaway-layer="${key}" checked>
          <span data-i18n="${escape(label)}">${escape(t(label))}</span></label>`).join('');
      dialog.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Measure">${escape(t('Measure'))}</span>
          <h2 id="cutaway-block-title"></h2></div>
          <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Cutaway block'))}" data-i18n-attrs="aria-label">&times;</button></div>
        <div class="terrain-profile-body">
          <dl id="cutaway-block-facts" class="terrain-profile-facts"></dl>
          <div class="terrain-profile-chart cutaway-block-chart"><img id="cutaway-block-image" alt=""></div>
          <p id="cutaway-block-crossed" class="terrain-profile-note"></p>
        </div>
        <div class="terrain-profile-foot cutaway-block-foot">
          <button type="button" id="cutaway-block-options-toggle" class="btn btn-ghost btn-sm" aria-expanded="false"
                  aria-controls="cutaway-block-options" data-i18n="Options">${escape(t('Options'))}</button>
          <div id="cutaway-block-options" class="cutaway-block-options" role="group"
               aria-label="${escape(t('Cutaway options'))}" data-i18n-attrs="aria-label" hidden>
            <label><span data-i18n="Depth shown">${escape(t('Depth shown'))}</span>
              <select id="cutaway-block-depth"></select></label>
            <label><span data-i18n="Vertical exaggeration">${escape(t('Vertical exaggeration'))}</span>
              <select id="cutaway-block-exaggeration"></select></label>
            <fieldset class="cutaway-block-layers"><legend data-i18n="Layers">${escape(t('Layers'))}</legend>${layers}</fieldset>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" data-cutaway-file="svg" data-i18n="Download SVG">${escape(t('Download SVG'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-cutaway-file="png" data-i18n="Download PNG">${escape(t('Download PNG'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-cutaway-file="pdf" data-i18n="Download PDF">${escape(t('Download PDF'))}</button>
          <span id="cutaway-block-status" class="terrain-profile-note" role="status"></span>
        </div>`;
      doc.body.appendChild(dialog);
      dialog.addEventListener('click', event => {
        if (event.target.closest?.('[data-panel-close]')) { dialog.close(); return; }
        if (event.target.closest?.('#cutaway-block-options-toggle')) { toggleOptions(); return; }
        const file = event.target.closest?.('[data-cutaway-file]');
        if (file) download(file.dataset.cutawayFile);
      });
      dialog.addEventListener('change', event => {
        if (!block?.reading) return;
        const target = event.target;
        if (target.id === 'cutaway-block-depth') block.depth = Number(target.value);
        else if (target.id === 'cutaway-block-exaggeration') block.exaggeration = Number(target.value);
        else if (target.dataset?.cutawayLayer) {
          block.layers = [...dialog.querySelectorAll('[data-cutaway-layer]')]
            .filter(box => box.checked).map(box => box.dataset.cutawayLayer);
        } else return;
        showImage();
      });
      return dialog;
    }

    function toggleOptions(open) {
      const toggle = node('#cutaway-block-options-toggle');
      const show = open ?? toggle.getAttribute('aria-expanded') !== 'true';
      toggle.setAttribute('aria-expanded', String(show));
      node('#cutaway-block-options').hidden = !show;
    }

    function options(format) {
      return { format, depth: block.depth, exaggeration: block.exaggeration, layers: block.layers };
    }

    function showImage() {
      const image = node('#cutaway-block-image');
      image.src = url(blockQuery(block.item, options('svg')));
      image.alt = t('Cutaway block of {name}', { name: block.item.name || '' });
    }

    function fact(label, value) {
      return `<div><dt>${escape(label)}</dt><dd>${escape(value)}</dd></div>`;
    }

    function choices(select, values, chosen, label) {
      select.innerHTML = values.map(value =>
        `<option value="${value}"${value === chosen ? ' selected' : ''}>${escape(label(value))}</option>`).join('');
    }

    async function open(item) {
      if (!item || !worldId()) return;
      buildDialog();
      const ticket = ++busy;
      block = { item, reading: null, depth: 20, exaggeration: 10, layers: LAYERS.map(([key]) => key) };
      dialog.querySelectorAll('[data-cutaway-layer]').forEach(box => { box.checked = true; });
      node('#cutaway-block-title').textContent = item.name || t('Cutaway block');
      node('#cutaway-block-facts').innerHTML = '';
      node('#cutaway-block-crossed').textContent = '';
      node('#cutaway-block-image').removeAttribute('src');
      toggleOptions(false);
      const line = node('#cutaway-block-status');
      line.textContent = t('Reading the ground…');
      if (!dialog.open) dialog.showModal?.();
      try {
        const response = await request(url(blockQuery(item)));
        const reading = await response.json().catch(() => ({}));
        if (!response.ok) {
          const said = reading.i18n?.error && globalThis.AtlasInterfaceLanguage?.say?.(reading.i18n.error, reading.error);
          throw new Error(said || reading.error || t('The ground could not be read'));
        }
        if (ticket !== busy) return;
        block.reading = reading;
        block.depth = reading.suggested_depth_km;
        block.exaggeration = reading.suggested_exaggeration;
        const facts = [
          fact(reading.shape === 'box' ? t('West to east') : t('Front edge'), formatDistance(reading.length_km)),
          fact(t('Depth into the map'), formatDistance(reading.width_km)),
          reading.highest_m != null ? fact(t('Highest ground'), formatHeight(reading.highest_m)) : '',
          reading.deepest_m != null ? fact(t('Deepest water'), formatHeight(reading.deepest_m)) : '',
          fact(t('Plate boundaries'), String(reading.boundaries.length)),
          fact(t('Volcanoes'), String(reading.volcanoes.length)),
        ];
        node('#cutaway-block-facts').innerHTML = facts.join('');
        const crossed = [
          reading.boundaries.length ? t('Plate boundaries: {names}', { names: reading.boundaries.map(name => t(name)).join(', ') }) : '',
          reading.volcanoes.length ? t('Volcanoes: {names}', { names: reading.volcanoes.join(', ') }) : '',
          reading.rivers.length ? t('Rivers: {names}', { names: reading.rivers.join(', ') }) : '',
          reading.ranges.length ? t('Ranges: {names}', { names: reading.ranges.join(', ') }) : '',
        ].filter(Boolean);
        node('#cutaway-block-crossed').textContent = crossed.join(' · ');
        choices(node('#cutaway-block-depth'), reading.depths_km, block.depth,
          value => t('{depth} km', { depth: value }));
        choices(node('#cutaway-block-exaggeration'), reading.exaggerations, block.exaggeration, value => `×${value}`);
        showImage();
        line.textContent = t('The surface is read from the saved world; the layers below {depth} km are drawn schematically.',
          { depth: reading.measured_km });
      } catch (error) {
        if (ticket === busy) line.textContent = error.message;
      }
    }

    async function download(format) {
      if (!block?.reading) return;
      const line = node('#cutaway-block-status');
      line.textContent = t('Preparing the download…');
      try {
        const response = await request(url(blockQuery(block.item, options(format))));
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.error || t('The download could not be made'));
        }
        const Helpers = globalThis.AtlasHelpers;
        const stem = Helpers.safeFilename(block.item.name || 'Cutaway');
        Helpers.saveBlob(await response.blob(), `${stem}-cutaway.${format}`, { document: doc });
        line.textContent = t('Downloaded.');
      } catch (error) { line.textContent = error.message; }
    }

    return Object.freeze({ open, close: () => { if (dialog?.open) dialog.close(); } });
  }

  return { create, blockQuery, LAYERS };
}));

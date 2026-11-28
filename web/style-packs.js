/* CartoVox Style packs: a world's whole cartographic style in one file
   (world/style_packs.py, GET/PATCH /api/worlds/<id>/style-pack).

   "Bundle all five into a single exportable/importable .cvxstyle archive
   (plus 4-6 built-in curated presets)" (UI-UX follow-up 5.1). A style is the
   map look and its shallows, the colour ramps, the compass and border
   designs, how the World map draws its symbols (with the symbol pack's
   pictures), and Render Studio's art direction, paper, stamps and faces.

   Choosing a built-in style or a file shows what it would change before
   anything is written; Apply writes it, and one Undo puts the world's own
   style back. Export writes this world's style as a .cvxstyle file.

   Opened by any [data-style-packs-open] control: Map appearance and the
   Export menu. Render Studio takes the world's style into a composition
   (render-recipes.js, compositionSettings below). Loads with the World
   workspace. */
(function attachAtlasStylePacks(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasStylePacks = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function stylePacksModule() {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]));
  const MAX_FILE_BYTES = 200 * 1024 * 1024;
  //: Each part of a style as the change list names it.
  const PARTS = Object.freeze({
    map_style: 'Map look', shallows: 'Shallows', colour_ramps: 'Colour ramps',
    furniture_designs: 'Compass and border designs', symbol_drawing: 'Symbol drawing',
    art_direction: 'Render Studio art direction', paper: 'Render Studio paper',
    stamp_style: 'Render Studio stamps', symbol_pack: 'Render Studio symbol pack',
    compass: 'Render Studio compass', border: 'Render Studio border', cartouche: 'Cartouche',
    font_labels: 'Label face', font_captions: 'Caption face',
  });
  const FACES = Object.freeze({ serif: 'Serif', italic: 'Italic', display: 'Display' });
  const STAMPS = Object.freeze({ drawn: 'Drawn', painted: 'Painted', line_art: 'Line art (pen and ink)' });

  /* A value of one part in words: a look by its label, a face by its name. */
  function wordsFor(part, value, catalog = {}) {
    if (value === '' || value == null) {
      return part === 'symbol_drawing' ? t("The look's own") : t('None');
    }
    if (part === 'map_style') return t(catalog.looks?.[value] || value);
    if (part === 'shallows') return t(catalog.shallows?.[value] || value);
    if (part === 'symbol_drawing') {
      if (value === 'line_art') return t('Line art (pen and ink)');
      if (String(value).startsWith('pack:')) return String(value).slice(5) || t('Symbol pack');
    }
    if (part === 'art_direction') return t(catalog.directions?.[value] || value);
    if (part === 'paper') return t(catalog.papers?.[value] || value);
    if (part === 'stamp_style') return t(STAMPS[value] || value);
    if (part.startsWith('font_')) return FACES[value] ? t(FACES[value]) : String(value);
    return String(value);
  }

  /* One change row as a sentence. */
  function describe(row, catalog) {
    const part = t(PARTS[row.part] || row.part);
    if (row.added || row.replaced) {
      const bits = [];
      if (row.added?.length) bits.push(t('adds {names}', { names: row.added.join(', ') }));
      if (row.replaced?.length) bits.push(t('replaces {names}', { names: row.replaced.join(', ') }));
      return `${part}: ${bits.join('; ')}`;
    }
    return t('{part}: {from} → {to}', { part, from: wordsFor(row.part, row.from, catalog), to: wordsFor(row.part, row.to, catalog) });
  }

  /* A composition with the world's Render Studio style laid over it: the
     art direction composed as Render Studio composes one, then the paper,
     stamps, symbol pack, faces, and the compass and border designs by name. */
  function compositionSettings(settings, style, catalog, designs = []) {
    const studio = style?.studio || {};
    const directions = globalThis.AtlasRenderArtDirections;
    let result = JSON.parse(JSON.stringify(settings));
    const direction = (catalog?.art_directions || []).find(row => row.id === studio.art_direction);
    if (direction && directions?.compose) result = directions.compose(result, direction, 'world', true, { catalog });
    const appearance = result.appearance ||= {};
    const layers = appearance.layer_styles ||= {};
    if (studio.paper) layers.paper = { ...(layers.paper || {}), ...studio.paper };
    if (studio.stamp_style) appearance.stamp_style = studio.stamp_style;
    if (studio.symbol_pack) appearance.symbol_pack = String(studio.symbol_pack).replace(/^pack:/, '');
    for (const [layer, face] of Object.entries(studio.fonts || {})) layers[layer] = { ...(layers[layer] || {}), font: face };
    for (const kind of ['compass', 'border', 'cartouche']) {
      const design = designs.find(row => row.kind === kind && row.name === studio[kind]);
      if (design) layers[kind] = { ...(layers[kind] || {}), design: 'custom', custom: { ...design.params } };
    }
    return result;
  }

  /* Render Studio's choices as a style keeps them. */
  function studioOf(appearance = {}) {
    const layers = appearance.layer_styles || {};
    const fonts = {};
    for (const layer of ['labels', 'captions']) if (layers[layer]?.font) fonts[layer] = layers[layer].font;
    const paper = layers.paper && layers.paper.design ? {
      design: layers.paper.design, opacity: Number(layers.paper.opacity ?? 0.4), color: layers.paper.color || '#7a5c38',
    } : null;
    return {
      art_direction: appearance.art_direction && appearance.art_direction !== 'custom' ? appearance.art_direction : null,
      paper, stamp_style: appearance.stamp_style || null,
      symbol_pack: appearance.symbol_pack ? `pack:${appearance.symbol_pack}` : null, fonts,
    };
  }

  function create({ doc, win }) {
    const state = () => win.AtlasEditorBridge?.state || globalThis.AtlasHelpers?.appState?.() || {};
    const fetcher = (...args) => (win.AtlasEditorBridge?.fetch || win.fetch.bind(win))(...args);
    const session = { worldId: null, data: null, pending: null, preview: null, status: '', busy: false };
    let host = null;
    let returnFocus = null;

    const route = (tail = '') => `/api/worlds/${encodeURIComponent(session.worldId)}/style-pack${tail}`;

    /* The World map's symbol drawing as the page holds it. */
    function currentDrawing() {
      return doc.getElementById('map-symbols-drawing')?.value || '';
    }

    function catalog() {
      const presentation = state().mapPresentation || {};
      const looks = Object.fromEntries((presentation.style_options || []).map(row => [row.id, row.label]));
      // world/map_appearance.py SHALLOWS.
      const shallows = { glow: 'Shelf glow', soft: 'Soft shallows', flat: 'Flat sea', ripples: 'Ripple lines' };
      return { looks, shallows, directions: {
        adventure: 'Illustrated adventure atlas', engraved: 'Engraved parchment chronicle',
        tabletop: 'Clear tabletop plan', woodcut: 'Woodcut print', watercolour: 'Watercolour wash',
        portolan: 'Medieval portolan', admiralty: 'Admiralty chart', night: 'Night atlas' }, papers: { parchment: 'Parchment', grain: 'Paper grain', grunge: 'Grunge',
        linen: 'Linen weave', cold_press: 'Watercolour paper', woodgrain: 'Woodblock grain' } };
    }

    async function load() {
      session.worldId = state().activeWorldId || null;
      if (!session.worldId) return null;
      const response = await fetcher(route());
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || t('The style could not be read.'));
      session.data = body;
      return body;
    }

    async function send(body) {
      const response = await fetcher(route(), { method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body) });
      const answer = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(answer.error || t('The style could not be applied.'));
      return answer;
    }

    /* The look and the symbol drawing the server wrote, shown on the map. */
    async function showOnMap(result) {
      const look = result.map_look;
      const presentation = state().mapPresentation;
      if (look && presentation && (look.map_style !== presentation.map_style || look.shallows !== presentation.shallows)) {
        await win.AtlasEditorBridge?.changeMapPresentation?.({ map_style: look.map_style, shallows: look.shallows });
      }
      const select = doc.getElementById('map-symbols-drawing');
      const drawing = result.symbol_drawing || '';
      if (select && select.value !== drawing) {
        if (drawing && ![...select.options].some(option => option.value === drawing)) {
          const option = doc.createElement('option');
          option.value = drawing;
          option.textContent = (result.packs || []).find(pack => `pack:${pack.id}` === drawing)?.name || t('Symbol pack');
          option.dataset.i18nIgnore = '';
          select.append(option);
        }
        select.value = drawing;
        select.dispatchEvent(new win.Event('change', { bubbles: true }));
      }
      for (const name of ['cartovox:colour-ramps-changed', 'cartovox:furniture-designs-changed', 'cartovox:style-pack-changed']) {
        doc.dispatchEvent(new win.CustomEvent(name, { detail: { worldId: session.worldId } }));
      }
    }

    function build() {
      if (host?.isConnected) return host;
      host = doc.createElement('dialog');
      host.id = 'style-packs';
      host.className = 'style-packs';
      host.setAttribute('aria-labelledby', 'style-packs-title');
      host.innerHTML = `<div class="modal-head"><div><span class="eyebrow">${escape(t('This world'))}</span>
          <h2 id="style-packs-title">${escape(t('Style packs'))}</h2></div>
          <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Style packs'))}">&times;</button></div>
        <div class="modal-body style-packs-body">
          <section class="style-packs-section" aria-labelledby="style-packs-presets-title">
            <h3 id="style-packs-presets-title">${escape(t('Built-in styles'))}</h3>
            <div class="style-packs-presets" id="style-packs-presets"></div>
            <label class="style-packs-file btn btn-ghost btn-sm">${escape(t('Open a style pack file…'))}
              <input type="file" id="style-packs-file" accept=".cvxstyle,application/zip" hidden></label>
          </section>
          <section class="style-packs-section style-packs-preview" id="style-packs-preview" aria-live="polite" hidden></section>
          <section class="style-packs-section" aria-labelledby="style-packs-share-title">
            <h3 id="style-packs-share-title">${escape(t('Share this world’s style'))}</h3>
            <p class="side-note">${escape(t('One file with the map look, colour ramps, compass and border designs, symbol drawing and Render Studio style. Your fonts travel only where their licence allows.'))}</p>
            <label class="style-packs-field"><span>${escape(t('Name'))}</span>
              <input type="text" maxlength="60" id="style-packs-name"></label>
            <div class="style-packs-actions">
              <button type="button" class="btn btn-ghost btn-sm" data-share-style>${escape(t('Share to Discover'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-style-action="export">${escape(t('Export style pack'))}</button>
            </div>
          </section>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn btn-ghost btn-sm" data-style-action="undo" id="style-packs-undo">${escape(t('Undo last style'))}</button>
          <p id="style-packs-status" role="status"></p>
        </div>`;
      (doc.getElementById('app') || doc.body).append(host);
      host.querySelector('[data-panel-close]').addEventListener('click', () => close());
      host.addEventListener('cancel', event => { event.preventDefault(); close(); });
      host.addEventListener('click', onClick);
      host.querySelector('#style-packs-file').addEventListener('change', event => {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (file) chooseFile(file);
      });
      return host;
    }

    function say(text) {
      session.status = text || '';
      const line = host?.querySelector('#style-packs-status');
      if (line) line.textContent = session.status;
    }

    function renderPresets() {
      const grid = host.querySelector('#style-packs-presets');
      grid.innerHTML = (session.data?.presets || []).map(row => `<button type="button" class="style-packs-preset"
          data-style-preset="${escape(row.id)}">
          <span class="map-look-swatch"><img src="assets/map-looks/${encodeURIComponent(row.map_style)}.webp" alt="" width="120" height="76" loading="lazy"></span>
          <strong>${escape(t(row.name))}</strong><small>${escape(t(row.note))}</small></button>`).join('');
    }

    function renderPreview() {
      const panel = host.querySelector('#style-packs-preview');
      const preview = session.preview;
      panel.hidden = !preview;
      if (!preview) { panel.innerHTML = ''; return; }
      const names = catalog();
      const rows = preview.changes.map(row => `<li>${escape(describe(row, names))}</li>`);
      for (const pack of preview.packs || []) {
        rows.push(`<li>${escape(pack.status === 'have'
          ? t('Uses your symbol pack {name}', { name: pack.name })
          : t('Adds the symbol pack {name} ({count} pictures) to your symbol packs', { name: pack.name, count: pack.count }))}</li>`);
      }
      for (const font of preview.fonts || []) {
        rows.push(`<li>${escape(font.status === 'have' ? t('Uses your font {name}', { name: font.name })
          : font.status === 'add' ? t('Adds the font {name} to your fonts', { name: font.name })
            : t('The font {name} is missing on this computer: the plain serif face stands in. Import it under App settings › Fonts to use it.', { name: font.name }))}</li>`);
      }
      panel.innerHTML = `<h3>${escape(t('Applying {name} would change', { name: t(preview.name) }))}</h3>
        ${preview.note ? `<p class="side-note">${escape(t(preview.note))}</p>` : ''}
        ${rows.length ? `<ul class="style-packs-changes">${rows.join('')}</ul>`
          : `<p class="side-note">${escape(t('This world already has this style.'))}</p>`}
        <p class="side-note">${escape(t('Undo puts this world’s own style back. Symbol packs and fonts added to your libraries stay there.'))}</p>
        <div class="style-packs-actions">
          <button type="button" class="btn btn-primary btn-sm" data-style-action="apply"${rows.length ? '' : ' disabled'}>${escape(t('Apply style'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-style-action="cancel">${escape(t('Cancel'))}</button>
        </div>`;
    }

    function render() {
      if (!host) return;
      renderPresets();
      renderPreview();
      const name = host.querySelector('#style-packs-name');
      if (name && !name.value) name.value = session.data?.style?.name || state().activeWorldData?.name || '';
      host.querySelector('#style-packs-undo').disabled = session.busy || !session.data?.undo;
      for (const button of host.querySelectorAll('[data-style-action="apply"], [data-style-action="export"], [data-style-preset]')) {
        if (session.busy) button.disabled = true;
      }
      say(session.status);
    }

    async function previewOf(pending) {
      session.pending = pending;
      session.busy = true;
      say(t('Reading the style…'));
      render();
      try {
        session.preview = await send({ action: 'preview', drawing: currentDrawing(), ...pending });
        session.status = '';
      } catch (error) {
        session.preview = null;
        session.pending = null;
        session.status = error.message;
      }
      session.busy = false;
      render();
      host.querySelector('[data-style-action="apply"]')?.focus();
    }

    async function chooseFile(file) {
      if (file.size > MAX_FILE_BYTES) { say(t('A style pack can be at most {size} MiB', { size: 200 })); return; }
      const data = await new Promise((resolve, reject) => {
        const reader = new win.FileReader();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(file);
      });
      await previewOf({ file: data });
    }

    async function applyPending() {
      if (!session.pending) return;
      session.busy = true;
      say(t('Applying the style…'));
      render();
      try {
        const result = await send({ action: 'apply', drawing: currentDrawing(), ...session.pending });
        session.data = result;
        session.preview = null;
        session.pending = null;
        await showOnMap(result);
        session.status = t('Applied {name}. Undo puts this world’s own style back.', { name: t(result.applied) });
      } catch (error) {
        session.status = error.message;
      }
      session.busy = false;
      render();
    }

    async function undo() {
      session.busy = true;
      render();
      try {
        const result = await send({ action: 'undo' });
        session.data = result;
        await showOnMap(result);
        session.status = t('This world’s own style is back.');
      } catch (error) {
        session.status = error.message;
      }
      session.busy = false;
      render();
    }

    async function exportFile() {
      const name = host.querySelector('#style-packs-name').value.trim() || state().activeWorldData?.name || 'Style';
      const query = new win.URLSearchParams({ name, drawing: currentDrawing() });
      session.busy = true;
      render();
      try {
        const response = await fetcher(route(`/file?${query}`));
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.error || t('The style pack could not be written.'));
        }
        const blob = await response.blob();
        const filename = `${name.replace(/[^\w.-]+/g, '-').replace(/^[-.]+|[-.]+$/g, '') || 'style'}.cvxstyle`;
        const helpers = globalThis.AtlasHelpers;
        if (helpers?.saveBlob) helpers.saveBlob(blob, filename, { document: doc });
        else {
          const link = doc.createElement('a');
          link.href = win.URL.createObjectURL(blob);
          link.download = filename;
          link.click();
          win.setTimeout(() => win.URL.revokeObjectURL(link.href), 1000);
        }
        session.status = t('Exported {name}.', { name: filename });
      } catch (error) {
        session.status = error.message;
      }
      session.busy = false;
      render();
    }

    function onClick(event) {
      const preset = event.target.closest?.('[data-style-preset]');
      if (preset && !session.busy) { previewOf({ preset: preset.dataset.stylePreset }); return; }
      const action = event.target.closest?.('[data-style-action]')?.dataset.styleAction;
      if (!action || session.busy) return;
      if (action === 'apply') applyPending();
      else if (action === 'cancel') { session.preview = null; session.pending = null; render(); }
      else if (action === 'undo') undo();
      else if (action === 'export') exportFile();
    }

    async function open({ trigger = null, focus = '', preset = '', discoverEntry = '', file = '' } = {}) {
      if (!state().activeWorldId) return;
      returnFocus = trigger || doc.activeElement;
      session.preview = null;
      session.pending = null;
      session.status = '';
      build();
      host.querySelector('#style-packs-name').value = '';
      try { await load(); } catch (error) { session.status = error.message; }
      render();
      if (!host.open) host.showModal?.();
      if (file) await previewOf({ file });
      else if (discoverEntry) await previewOf({ discover_entry: discoverEntry });
      else if (preset) await previewOf({ preset });
      if (focus === 'export') host.querySelector('#style-packs-name')?.focus();
    }

    function close() {
      host?.close?.();
      returnFocus?.focus?.();
    }

    /* The world's style, for Render Studio. */
    async function worldStyle() {
      if (session.worldId !== (state().activeWorldId || null) || !session.data) await load();
      return session.data?.style || null;
    }

    async function keepStudio(appearance) {
      session.worldId = state().activeWorldId || null;
      if (!session.worldId) throw new Error(t('Open a saved world first.'));
      session.data = await send({ action: 'studio', studio: studioOf(appearance) });
      return session.data.style;
    }

    function init() {
      doc.addEventListener('click', event => {
        const opener = event.target?.closest?.('[data-style-packs-open]');
        if (!opener) return;
        event.preventDefault();
        open({ trigger: opener, focus: opener.dataset.stylePacksOpen });
      });
    }

    return Object.freeze({ init, open, close, worldStyle, keepStudio, isOpen: () => Boolean(host?.open) });
  }

  const api = { create, describe, wordsFor, compositionSettings, studioOf, PARTS };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    api.instance = create({ doc: document, win: window });
    api.instance.init();
  }
  return Object.freeze(api);
}));

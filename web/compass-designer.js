/* CartoVox Compass and border designer: compass roses and borders made from
   a few choices, kept on the world's shelf (world/furniture_designs.py,
   GET/PATCH /api/worlds/<id>/furniture-designs).

   "a parametric Compass Rose & Cartouche/Border Builder for Render Studio
   and Atlas plates" (owner idea #12, 26 November 2026). A rose is its
   points (4, 8, 16 or 32), rings, ticks, a fleur-de-lis for north, its
   letters, three inks and a line weight; a border its pattern (plain,
   rope, Greek key, chequer, vine), one rule or two, inks, band and weight.
   The picture beside the choices is drawn by the server from the very
   shapes a sheet uses (furniture-designs/preview), so what is seen here is
   what a render or a plate prints.

   open({ kind, params, use }) opens it; `use(params)` is the caller's way
   to take the design: Render Studio puts it in the composition's compass or
   border, the atlas plate editor on the plate's compass. Opened bare (the
   command palette) it only edits the shelf. Loads with the World workspace. */
(function attachAtlasCompassDesigner(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCompassDesigner = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function compassDesignerModule() {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]));
  /* world/furniture_designs.py COMPASS_DEFAULT, BORDER_DEFAULT and CARTOUCHE_DEFAULT. */
  const DEFAULTS = Object.freeze({
    compass: Object.freeze({ points: 8, rings: 1, ticks: false, fleur: false, letters: 'N',
      ink: '#28261f', accent: '#8a3b2a', fill: '#f6f1e2', weight: 1 }),
    border: Object.freeze({ pattern: 'plain', rules: 2, ink: '#28261f', accent: '#8a3b2a', fill: '#f6f1e2',
      band: 1, weight: 1 }),
    cartouche: Object.freeze({ frame: 'scroll', font: 'display', arms: false,
      ink: '#28261f', accent: '#8a3b2a', fill: '#f6f1e2', weight: 1 }),
  });
  const PATTERNS = Object.freeze([['plain', 'Plain rules'], ['rope', 'Rope'], ['greek_key', 'Greek key'],
    ['chequer', 'Chequer'], ['vine', 'Vine']]);
  const FRAMES = Object.freeze([['scroll', 'Scroll'], ['shield', 'Shield'],
    ['banner', 'Banner'], ['strapwork', 'Strapwork']]);
  const FONTS = Object.freeze([['display', 'Display capitals'], ['serif', 'Serif'], ['italic', 'Italic serif']]);
  const LETTERS = Object.freeze([['none', 'No letters'], ['N', 'North only'], ['NESW', 'N, E, S and W']]);

  /* The controls each kind shows: [key, label, type, choices or range]. */
  const FIELDS = Object.freeze({
    compass: [
      ['points', 'Points', 'select', [[4, '4'], [8, '8'], [16, '16'], [32, '32']]],
      ['rings', 'Rings', 'range', [0, 3, 1]],
      ['ticks', 'Degree ticks', 'check'],
      ['fleur', 'Fleur-de-lis for north', 'check'],
      ['letters', 'Letters', 'select', LETTERS],
      ['ink', 'Ink', 'colour'], ['accent', 'Second ink', 'colour'], ['fill', 'Paper', 'colour'],
      ['weight', 'Line weight', 'range', [0.5, 3, 0.1]],
    ],
    border: [
      ['pattern', 'Pattern', 'select', PATTERNS],
      ['rules', 'Rules', 'select', [[1, 'One rule'], [2, 'Two rules']]],
      ['ink', 'Ink', 'colour'], ['accent', 'Second ink', 'colour'], ['fill', 'Paper', 'colour'],
      ['band', 'Band width', 'range', [0.5, 3, 0.1]],
      ['weight', 'Line weight', 'range', [0.5, 3, 0.1]],
    ],
    cartouche: [
      ['frame', 'Frame', 'select', FRAMES],
      ['font', 'Font', 'select', FONTS],
      ['arms', 'Show heraldic arms', 'check'],
      ['ink', 'Ink', 'colour'], ['accent', 'Second ink', 'colour'], ['fill', 'Paper', 'colour'],
      ['weight', 'Line weight', 'range', [0.5, 3, 0.1]],
    ],
  });

  /* A design's choices with every key, only those it may have. */
  function complete(kind, params) {
    const base = DEFAULTS[kind] || DEFAULTS.compass;
    const out = { ...base };
    for (const key of Object.keys(base)) if (params && key in params) out[key] = params[key];
    return out;
  }

  function create({ doc, win }) {
    const state = () => win.AtlasEditorBridge?.state || globalThis.AtlasHelpers?.appState?.() || {};
    const fetcher = (...args) => (win.AtlasEditorBridge?.fetch || win.fetch.bind(win))(...args);
    const session = { worldId: null, designs: [], kind: 'compass', params: complete('compass'), name: '', use: null, status: '' };
    let host = null;
    let returnFocus = null;
    let previewTimer = 0;
    let previewUrl = '';

    const route = (tail = '') => `/api/worlds/${encodeURIComponent(session.worldId)}/furniture-designs${tail}`;

    async function load() {
      session.worldId = state().activeWorldId || null;
      if (!session.worldId) return [];
      const response = await fetcher(route());
      const body = await response.json();
      session.designs = Array.isArray(body.designs) ? body.designs : [];
      return session.designs;
    }

    async function persist(designs) {
      const response = await fetcher(route(), { method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ designs }) });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || t('The designs could not be saved.'));
      session.designs = body.designs || [];
      doc.dispatchEvent(new win.CustomEvent('cartovox:furniture-designs-changed', { detail: { worldId: session.worldId } }));
      return session.designs;
    }

    function build() {
      if (host?.isConnected) return host;
      host = doc.createElement('dialog');
      host.id = 'compass-designer';
      host.className = 'compass-designer';
      host.setAttribute('aria-labelledby', 'compass-designer-title');
      host.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="This world">${escape(t('This world'))}</span>
          <h2 id="compass-designer-title" data-i18n="Compass and border designer">${escape(t('Compass and border designer'))}</h2></div>
          <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Compass and border designer'))}" data-i18n-attrs="aria-label">&times;</button></div>
        <div class="modal-body compass-designer-body">
          <div class="compass-designer-side">
            <label class="compass-designer-field"><span>${escape(t('Design a'))}</span>
              <select id="compass-designer-kind"><option value="compass">${escape(t('Compass rose'))}</option><option value="border">${escape(t('Border'))}</option><option value="cartouche">${escape(t('Cartouche'))}</option></select></label>
            <div class="compass-designer-grid" id="compass-designer-fields"></div>
            <label class="compass-designer-field"><span>${escape(t('Name'))}</span>
              <input type="text" maxlength="60" id="compass-designer-name"></label>
            <label class="compass-designer-field"><span>${escape(t('This world’s designs'))}</span>
              <select id="compass-designer-shelf"></select></label>
            <div class="colour-ramp-files">
              <button type="button" class="btn btn-ghost btn-sm" data-design-action="open">${escape(t('Open'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-design-action="delete">${escape(t('Delete'))}</button>
            </div>
          </div>
          <div class="compass-designer-preview" id="compass-designer-preview" aria-live="polite"><img alt="" id="compass-designer-picture"></div>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn btn-primary btn-sm" data-design-action="use" id="compass-designer-use">${escape(t('Use this design'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-design-action="keep">${escape(t('Keep on this world’s shelf'))}</button>
          <p id="compass-designer-status" role="status"></p>
        </div>`;
      (doc.getElementById('app') || doc.body).append(host);
      host.querySelector('[data-panel-close]').addEventListener('click', () => close());
      host.addEventListener('cancel', event => { event.preventDefault(); close(); });
      globalThis.CartoVoxClose?.guard(host, () => JSON.stringify(session.params) !== session.kept, { closers: '[data-panel-close]', close });
      host.addEventListener('click', onClick);
      host.addEventListener('input', onInput);
      host.addEventListener('change', onInput);
      return host;
    }

    function say(text) {
      session.status = text || '';
      const line = host?.querySelector('#compass-designer-status');
      if (line) line.textContent = session.status;
    }

    /* The design as opened or kept: closing asks once it differs. */
    const settled = () => { session.kept = JSON.stringify(session.params); };

    function renderFields() {
      const box = host.querySelector('#compass-designer-fields');
      box.innerHTML = FIELDS[session.kind].map(([key, label, type, extra]) => {
        const value = session.params[key];
        const name = escape(t(label));
        if (type === 'check') {
          return `<label class="is-check"><input type="checkbox" data-design-key="${key}" ${value ? 'checked' : ''}> ${name}</label>`;
        }
        if (type === 'select') {
          return `<label>${name}<select data-design-key="${key}">${extra.map(([choice, text]) => `<option value="${escape(choice)}" ${String(choice) === String(value) ? 'selected' : ''}>${escape(t(text))}</option>`).join('')}</select></label>`;
        }
        if (type === 'colour') return `<label>${name}<input type="color" data-design-key="${key}" value="${escape(value)}"></label>`;
        const [min, max, step] = extra;
        return `<label>${name}<input type="range" data-design-key="${key}" min="${min}" max="${max}" step="${step}" value="${escape(value)}"></label>`;
      }).join('');
      const fontSelect = box.querySelector('select[data-design-key="font"]');
      if (fontSelect) {
        globalThis.AtlasAuthorFonts?.populateSelect?.(fontSelect, { doc });
        fontSelect.value = session.params.font;
      }
    }

    function renderShelf() {
      const shelf = host.querySelector('#compass-designer-shelf');
      const mine = session.designs.filter(row => row.kind === session.kind);
      shelf.innerHTML = mine.length ? mine.map(row => `<option value="${escape(row.id)}">${escape(row.name)}</option>`).join('')
        : `<option value="">${escape(t('None kept yet'))}</option>`;
      shelf.disabled = !mine.length;
      // Nothing kept of this kind: nothing to open or delete.
      for (const action of ['open', 'delete']) {
        host.querySelector(`[data-design-action="${action}"]`).disabled = !mine.length;
      }
    }

    function refreshPreview() {
      win.clearTimeout(previewTimer);
      previewTimer = win.setTimeout(async () => {
        const picture = host?.querySelector('#compass-designer-picture');
        if (!picture || !session.worldId) return;
        const query = new win.URLSearchParams({ kind: session.kind, params: JSON.stringify(session.params) });
        try {
          const response = await fetcher(route(`/preview?${query}`));
          if (!response.ok) throw new Error(String(response.status));
          const blob = await response.blob();
          if (previewUrl) win.URL.revokeObjectURL(previewUrl);
          previewUrl = win.URL.createObjectURL(blob);
          picture.src = previewUrl;
          picture.alt = session.kind === 'compass' ? t('Your compass rose')
            : session.kind === 'cartouche' ? t('Your cartouche') : t('Your border');
        } catch (_error) {
          say(t('The preview could not be drawn.'));
        }
      }, 120);
    }

    function render() {
      if (!host) return;
      host.querySelector('#compass-designer-kind').value = session.kind;
      host.querySelector('#compass-designer-name').value = session.name;
      // A design asked for by Render Studio or a plate keeps to its kind.
      host.querySelector('#compass-designer-kind').disabled = Boolean(session.use && session.fixedKind);
      host.querySelector('#compass-designer-use').hidden = !session.use;
      renderFields();
      renderShelf();
      say(session.status);
      refreshPreview();
    }

    function onInput(event) {
      const target = event.target;
      if (target.id === 'compass-designer-kind') {
        session.kind = target.value;
        session.params = complete(session.kind);
        settled();
        render();
        return;
      }
      if (target.id === 'compass-designer-name') { session.name = target.value; return; }
      const key = target.dataset?.designKey;
      if (!key) return;
      const base = DEFAULTS[session.kind][key];
      session.params[key] = target.type === 'checkbox' ? target.checked
        : typeof base === 'number' ? Number(target.value) : target.value;
      if (event.type === 'change') renderFields();
      refreshPreview();
    }

    async function onClick(event) {
      const action = event.target.closest?.('[data-design-action]')?.dataset.designAction;
      if (!action) return;
      const chosen = session.designs.find(row => row.id === host.querySelector('#compass-designer-shelf').value);
      try {
        if (action === 'use' && session.use) {
          session.use({ ...session.params });
          close();
        } else if (action === 'keep') {
          const name = session.name.trim() || (session.kind === 'compass' ? t('My compass rose')
            : session.kind === 'cartouche' ? t('My cartouche') : t('My border'));
          const kept = session.designs.filter(row => !(row.name === name && row.kind === session.kind));
          await persist([...kept, { name, kind: session.kind, params: session.params }]);
          settled();
          session.status = t('Kept on this world’s shelf as {name}.', { name });
          render();
        } else if (action === 'open' && chosen) {
          session.params = complete(chosen.kind, chosen.params);
          settled();
          session.name = chosen.name;
          render();
        } else if (action === 'delete' && chosen) {
          if (globalThis.requestConfirmation && !await globalThis.requestConfirmation({
            title: t('Delete {name}? This cannot be undone.', { name: chosen.name }), confirmLabel: t('Delete') })) return;
          await persist(session.designs.filter(row => row.id !== chosen.id));
          session.status = t('Deleted {name}.', { name: chosen.name });
          render();
        }
      } catch (error) {
        say(error.message);
      }
    }

    async function open({ kind = 'compass', params = null, use = null, trigger = null } = {}) {
      if (!state().activeWorldId) return;
      returnFocus = trigger || doc.activeElement;
      session.kind = ['compass', 'border', 'cartouche'].includes(kind) ? kind : 'compass';
      session.fixedKind = Boolean(use);
      session.params = complete(session.kind, params);
      settled();
      session.use = typeof use === 'function' ? use : null;
      session.name = '';
      session.status = '';
      build();
      try { await load(); } catch (_error) { session.status = t('The designs could not be read.'); }
      render();
      if (!host.open) host.showModal?.();
    }

    function close() {
      host?.close?.();
      session.use = null;
      returnFocus?.focus?.();
    }

    /* The world's kept designs of a kind, for a picker (the atlas plate editor). */
    async function designs(kind) {
      if (session.worldId !== (state().activeWorldId || null) || !session.designs.length) {
        try { await load(); } catch (_error) { return []; }
      }
      return session.designs.filter(row => row.kind === kind);
    }

    function init() {
      doc.addEventListener('click', event => {
        const opener = event.target?.closest?.('[data-compass-designer-open]');
        if (!opener || opener.dataset.compassDesignerOpen === 'routed') return;
        event.preventDefault();
        open({ kind: opener.dataset.compassDesignerOpen || 'compass', trigger: opener });
      });
    }

    return Object.freeze({ init, open, close, designs, isOpen: () => Boolean(host?.open) });
  }

  const api = { create, complete, DEFAULTS, FIELDS, PATTERNS, FRAMES, FONTS };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    api.instance = create({ doc: document, win: window });
    api.instance.init();
  }
  return Object.freeze(api);
}));

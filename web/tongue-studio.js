/* A tongue's studio (world/tongue_studio.py, GET/PATCH tongues/studio): its
   script as a font to download or keep in Your fonts (GET tongues/font), a
   sign editor that redraws any sign of the script, a grammar of cases,
   conjugations and affixes declined live over the tongue's own roots, and
   a root traced down the family of tongues, real daughters and imagined
   ones. Opened from the script on a tongue's Compendium page
   (gazetteer.js, data-tongue-studio); loads with the World workspace. */
(function attachAtlasTongueStudio(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTongueStudio = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function tongueStudioModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const language = () => globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  const PREVIEW_DELAY_MS = 320;
  // Sound changes as an author writes them (world/sound_changes.py), shown
  // in empty rule fields.
  const SAMPLE_CHANGE = 'k > ch / _i';
  const SAMPLE_JOIN = 'a > e / _i';
  // The sign box (12 by 16, y down) and how far a point may stray from it.
  const BOX = Object.freeze({ width: 12, height: 16, reach: 2 });
  const GRID = Object.freeze([0, 6, 12].flatMap(x => [0, 8, 16].map(y => [x, y])));
  const LIMITS = Object.freeze({ strokes: 12, points: 16, cases: 8, numbers: 3, tenses: 5, persons: 4,
    classes: 4, affixes: 12, daughters: 4 });

  /* A free stroke as SVG path data: straight pieces, or a curve whose inner
     points pull it (every point of a closed curve does), as the server
     draws it (world/tongue_script.py stroke_segments). */
  function strokePath(stroke) {
    const points = stroke.points || [];
    if (!points.length) return '';
    const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    const at = point => `${+point[0].toFixed(2)} ${+point[1].toFixed(2)}`;
    if (points.length === 1) return `M${at(points[0])}L${at(points[0])}`;
    if (!stroke.curve) return `M${points.map(at).join('L')}${stroke.closed ? 'Z' : ''}`;
    if (stroke.closed) {
      const count = points.length;
      let d = `M${at(mid(points[count - 1], points[0]))}`;
      for (let i = 0; i < count; i += 1) d += `Q${at(points[i])} ${at(mid(points[i], points[(i + 1) % count]))}`;
      return d;
    }
    let d = `M${at(points[0])}`;
    const inner = points.slice(1, -1);
    inner.forEach((control, i) => {
      const end = i === inner.length - 1 ? points[points.length - 1] : mid(control, inner[i + 1]);
      d += `Q${at(control)} ${at(end)}`;
    });
    return d;
  }

  const snap = (value, fine) => Math.round(value * (fine ? 10 : 2)) / (fine ? 10 : 2);
  const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

  /* A point moved to (x, y) in the sign box, kept inside its reach. */
  function placePoint(x, y, fine = false) {
    return [clamp(snap(x, fine), -BOX.reach, BOX.width + BOX.reach),
      clamp(snap(y, fine), -BOX.reach, BOX.height + BOX.reach)];
  }

  /* The labels of a comma-separated field, as many as the table allows. */
  function labels(text, limit) {
    return String(text || '').split(',').map(part => part.trim().slice(0, 30)).filter(Boolean).slice(0, limit);
  }

  /* A table of rules resized to new label counts, keeping what fits. */
  function resize(cells, ...sizes) {
    const rows = Array.isArray(cells) ? cells : [];
    if (sizes.length === 1) return Array.from({ length: sizes[0] }, (_x, i) => String(rows[i] ?? ''));
    return Array.from({ length: sizes[0] }, (_x, i) => resize(rows[i], ...sizes.slice(1)));
  }

  function create(context = {}) {
    const doc = context.document || globalThis.document;
    const request = context.fetch || globalThis.fetch?.bind(globalThis);
    let dialog = null;
    let state = null;     // {worldId, tongue, view, sign, strokes, chosen, point, grammar, daughters, noun, verb, weight}
    let previewTimer = null;
    let previewTicket = 0;
    let fontTicket = 0;
    const node = selector => dialog.querySelector(selector);

    const base = () => `/api/worlds/${encodeURIComponent(state.worldId)}/tongues`;
    const fontUrl = () => `${base()}/font?tongue=${encodeURIComponent(state.view?.tongue || state.tongue)}&weight=${encodeURIComponent(state.weight)}`;

    async function answer(response) {
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        const said = data.i18n?.error && globalThis.AtlasInterfaceLanguage?.say?.(data.i18n.error, data.error);
        throw new Error(said || data.error || t('The studio could not be read.'));
      }
      return data;
    }

    async function read(noun = state.noun, verb = state.verb) {
      const query = new URLSearchParams({ tongue: state.tongue, lang: language(), noun: noun || '', verb: verb || '' });
      return answer(await request(`${base()}/studio?${query}`, { cache: 'no-store' }));
    }

    async function change(body) {
      const visit = state;
      const result = await answer(await request(`${base()}/studio`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tongue: state.tongue, lang: language(), noun: state.noun, verb: state.verb, ...body }),
      }));
      if (visit === state && ['glyph', 'grammar', 'daughters'].includes(body.action))
        globalThis.CartovoxRecords?.kept(dialog, visit.worldId);
      return result;
    }

    function say(text, where = '#tongue-studio-status') {
      const line = node(where);
      if (line) line.textContent = text || '';
    }

    function buildDialog() {
      if (dialog?.isConnected) return dialog;
      dialog = doc.createElement('dialog');
      dialog.id = 'tongue-studio';
      dialog.className = 'terrain-profile tongue-studio';
      dialog.setAttribute('aria-labelledby', 'tongue-studio-title');
      const tab = (id, label, selected) => `<button type="button" role="tab" id="tongue-studio-tab-${id}"
        aria-controls="tongue-studio-${id}" aria-selected="${selected}" data-tongue-studio-tab="${id}"
        data-i18n="${escape(label)}">${escape(t(label))}</button>`;
      dialog.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Tongue studio">${escape(t('Tongue studio'))}</span>
          <h2 id="tongue-studio-title"></h2></div>
          <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Tongue studio'))}" data-i18n-attrs="aria-label">&times;</button></div>
        <label class="tongue-studio-language" for="tongue-studio-language"><span data-i18n="Language">${escape(t('Language'))}</span>
          <select id="tongue-studio-language"></select></label>
        <p id="tongue-studio-script-note" class="tongue-studio-script-note" hidden></p>
        <div class="tongue-studio-tabs" role="tablist" aria-label="${escape(t('Tongue studio'))}" data-i18n-attrs="aria-label">
          ${tab('script', 'Script and font', true)}${tab('grammar', 'Grammar', false)}${tab('family', 'Family of words', false)}</div>
        <div class="terrain-profile-body tongue-studio-body">
          <section id="tongue-studio-script" role="tabpanel" aria-labelledby="tongue-studio-tab-script"></section>
          <section id="tongue-studio-grammar" role="tabpanel" aria-labelledby="tongue-studio-tab-grammar" hidden></section>
          <section id="tongue-studio-family" role="tabpanel" aria-labelledby="tongue-studio-tab-family" hidden></section>
        </div>
        <div class="terrain-profile-foot"><button type="button" class="btn btn-ghost btn-sm" data-dossier-edit>${escape(t('Edit all fields'))}</button><span id="tongue-studio-status" class="terrain-profile-note" role="status" aria-live="polite"></span></div>`;
      doc.body.appendChild(dialog);
      dialog.addEventListener('click', onClick);
      dialog.addEventListener('input', onInput);
      dialog.addEventListener('change', onChange);
      dialog.addEventListener('pointerdown', onPointerDown);
      dialog.addEventListener('close', () => { clearTimeout(previewTimer); });
      globalThis.CartoVoxClose?.guard(dialog, edited, { closers: '[data-panel-close]' });
      return dialog;
    }

    function showTab(id) {
      dialog.querySelectorAll('[data-tongue-studio-tab]').forEach(button => {
        button.setAttribute('aria-selected', String(button.dataset.tongueStudioTab === id));
      });
      for (const name of ['script', 'grammar', 'family']) node(`#tongue-studio-${name}`).hidden = name !== id;
    }

    async function open({ worldId, tongue, label = '' } = {}) {
      if (!worldId || !tongue || typeof request !== 'function') return;
      buildDialog();
      state = { worldId, tongue, view: null, sign: null, strokes: null, chosen: -1, point: -1,
        grammar: null, daughters: [], noun: '', verb: '', weight: 'regular', pen: 1.6 };
      node('[data-dossier-edit]').dataset.dossierEdit = 'tongues:' + tongue;
      node('#tongue-studio-title').textContent = t('{tongue}: script and grammar', { tongue: label || tongue });
      ['script', 'grammar', 'family'].forEach(name => { node(`#tongue-studio-${name}`).innerHTML = ''; });
      showTab('script');
      say(t('Reading the tongue…'));
      if (!dialog.open) dialog.showModal?.();
      try {
        adopt(await read());
        say('');
      } catch (error) {
        say(error.message);
      }
    }

    /* What is drawn or written here and not saved yet. */
    const differs = (mine, theirs) => JSON.stringify(mine ?? null) !== JSON.stringify(theirs ?? null);
    const signEdited = () => Boolean(state?.view && state.strokes)
      && differs(state.strokes, state.view.signs.find(row => row.unit === state.sign)?.strokes);
    const grammarEdited = () => Boolean(state?.view) && differs(state.grammar, state.view.grammar);
    const familyEdited = () => Boolean(state?.view) && differs(state.daughters, state.view.daughters || []);
    const edited = () => signEdited() || grammarEdited() || familyEdited();
    const mayLeave = async dirty => !globalThis.CartoVoxClose || globalThis.CartoVoxClose.discard(dirty);

    /* A fresh studio answer: keep what the author is in the middle of.
       `saved` names the part just saved; the other parts' edits stay. */
    function adopt(view, saved = '') {
      const grammar = saved && saved !== 'grammar' && grammarEdited() ? state.grammar : null;
      const daughters = saved && saved !== 'family' && familyEdited() ? state.daughters : null;
      state.view = view;
      state.tongue = view.language || view.tongue || state.tongue;
      state.previewTables = null;
      state.grammar = grammar || structuredClone(view.grammar);
      state.daughters = daughters || structuredClone(view.daughters || []);
      state.noun = view.tables.noun;
      state.verb = view.tables.verb;
      state.pen = view.pen?.[state.weight] || state.pen;
      node('#tongue-studio-title').textContent = t('{tongue}: script and grammar', { tongue: view.label });
      node('[data-dossier-edit]').dataset.dossierEdit = 'tongues:' + (view.tongue || state.tongue);
      renderLanguages();
      renderScript();
      renderGrammar();
      renderFamily();
      loadFontPreview();
      if (grammar) preview({ redraw: true });
    }

    /* The language, or a sub-language, this page is writing for. */
    function renderLanguages() {
      const view = state.view;
      const select = node('#tongue-studio-language');
      if (!select) return;
      const current = view.language || view.tongue;
      select.innerHTML = (view.languages || []).map(row => {
        const indent = row.depth ? `${'– '.repeat(row.depth)}` : '';
        return `<option value="${escape(row.id)}"${row.id === current ? ' selected' : ''}>${escape(indent + (row.label || row.id))}</option>`;
      }).join('');
      const note = node('#tongue-studio-script-note');
      if (!note) return;
      if (view.authored && view.script_label) {
        note.hidden = false;
        note.textContent = t('This sub-language writes in {tongue}’s script.', { tongue: view.script_label });
      } else {
        note.hidden = true;
        note.textContent = '';
      }
    }

    async function chooseLanguage(id) {
      if (!id || id === state.tongue) return;
      const tab = dialog.querySelector('[data-tongue-studio-tab][aria-selected="true"]')?.dataset.tongueStudioTab || 'script';
      state.tongue = id;
      state.sign = null;
      state.strokes = null;
      state.chosen = -1;
      say(t('Reading the tongue…'));
      try {
        adopt(await read());
        showTab(tab);
        say('');
      } catch (error) {
        say(error.message);
      }
    }

    // -----------------------------------------------------------------
    // Script and font
    // -----------------------------------------------------------------

    function signSvg(sign, size = 'small') {
      return `<svg class="tongue-sign tongue-sign-${size}" viewBox="-2 -2 16 20" aria-hidden="true"
        style="--tongue-lean: ${-(state.view.hand.slant || 0)}deg"><path d="${escape(sign.d)}"/></svg>`;
    }

    function renderScript() {
      const view = state.view;
      const weights = view.weights.map(row => `<option value="${escape(row.id)}"${row.id === state.weight ? ' selected' : ''}>${escape(t(row.label))}</option>`).join('');
      const group = (rows, heading) => rows.length ? `<h4>${escape(heading)}</h4><div class="tongue-studio-signs">${rows.map(sign => `
        <button type="button" class="tongue-studio-sign${sign.edited ? ' is-edited' : ''}${state.sign === sign.unit ? ' is-active' : ''}"
          data-tongue-sign="${escape(sign.unit)}" aria-pressed="${state.sign === sign.unit}"
          title="${escape(sign.edited ? t('{unit}, redrawn', { unit: sign.unit }) : sign.unit)}">${signSvg(sign)}<span data-i18n-ignore>${escape(sign.unit)}</span></button>`).join('')}</div>` : '';
      const shared = view.shared_with.length
        ? `<p class="terrain-profile-note">${escape(t('A redrawn sign is redrawn for every tongue written in this hand: {tongues}.', { tongues: view.shared_with.join(', ') }))}</p>` : '';
      node('#tongue-studio-script').innerHTML = `
        <div class="tongue-studio-font">
          <label><span data-i18n="Weight">${escape(t('Weight'))}</span><select data-tongue-weight>${weights}</select></label>
          <a class="btn btn-primary btn-sm" data-tongue-font-download href="${escape(fontUrl())}" download="${escape(fontFile())}" data-i18n="Download as font (.ttf)">${escape(t('Download as font (.ttf)'))}</a>
          <button type="button" class="btn btn-ghost btn-sm" data-tongue-font-add data-i18n="Add to Your fonts">${escape(t('Add to Your fonts'))}</button>
          <span class="terrain-profile-note" data-tongue-font-status role="status"></span>
        </div>
        <label class="tongue-studio-try"><span data-i18n="Type to try the font">${escape(t('Type to try the font'))}</span>
          <input type="text" maxlength="200" data-tongue-try value="${escape(view.label)}" spellcheck="false"></label>
        <p class="tongue-studio-sample" data-tongue-sample data-i18n-ignore>${escape(view.label)}</p>
        <p class="terrain-profile-note">${escape(t('Each sign answers the letters it is written with; a sound of two letters, such as th, is one sign when you type both.'))}</p>
        ${group(view.signs.filter(sign => sign.own), t('The tongue’s sounds'))}
        ${group(view.signs.filter(sign => !sign.own), t('Other letters'))}
        ${shared}
        <div class="tongue-studio-editor" data-tongue-editor ${state.sign ? '' : 'hidden'}></div>`;
      renderEditor();
    }

    function fontFile() {
      const stem = String(state.view?.label || 'tongue').normalize('NFKD').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'tongue';
      return `${stem}-script${state.weight === 'regular' ? '' : `-${state.weight}`}.ttf`;
    }

    /* The font as it stands, loaded into the page for the try-it line. */
    async function loadFontPreview() {
      const ticket = ++fontTicket;
      const sample = node('[data-tongue-sample]');
      if (!sample || typeof globalThis.FontFace !== 'function' || !doc.fonts) return;
      try {
        const response = await request(fontUrl(), { cache: 'no-store' });
        if (!response.ok) return;
        const face = new globalThis.FontFace(`cvx-tongue-${ticket}`, await response.arrayBuffer());
        await face.load();
        if (ticket !== fontTicket) return;
        doc.fonts.add(face);
        node('[data-tongue-sample]')?.style.setProperty('font-family', `"cvx-tongue-${ticket}", serif`);
      } catch (_error) {
        // The try-it line falls back to the page's own type.
      }
    }

    function renderEditor() {
      const host = node('[data-tongue-editor]');
      if (!host) return;
      if (!state.sign || !state.strokes) { host.hidden = true; host.innerHTML = ''; return; }
      host.hidden = false;
      const chosen = state.strokes[state.chosen];
      const grid = GRID.map(([x, y]) => `<circle class="tongue-editor-grid" cx="${x}" cy="${y}" r="0.35"/>`).join('');
      const strokes = state.strokes.map((stroke, index) => `<path class="tongue-editor-stroke${index === state.chosen ? ' is-chosen' : ''}"
        d="${strokePath(stroke)}" data-tongue-stroke="${index}" style="stroke-width: ${state.pen}"/>`).join('');
      const handles = chosen ? chosen.points.map((point, index) => `<circle class="tongue-editor-handle${index === state.point ? ' is-chosen' : ''}${chosen.curve && !chosen.closed && index > 0 && index < chosen.points.length - 1 || chosen.curve && chosen.closed ? ' is-pull' : ''}"
        cx="${point[0]}" cy="${point[1]}" r="0.7" data-tongue-point="${index}"/>`).join('') : '';
      const button = (action, label, disabled = false) => `<button type="button" class="btn btn-ghost btn-sm" data-tongue-edit="${action}"${disabled ? ' disabled' : ''} data-i18n="${escape(label)}">${escape(t(label))}</button>`;
      const full = state.strokes.length >= LIMITS.strokes;
      host.innerHTML = `<h4>${escape(t('Redraw the sign for {unit}', { unit: state.sign }))}</h4>
        <div class="tongue-editor-layout">
          <svg class="tongue-editor-canvas" viewBox="-2.5 -2.5 17 21" role="img" data-tongue-canvas
            aria-label="${escape(t('The sign for {unit}: drag a point to move it', { unit: state.sign }))}">
            <rect class="tongue-editor-box" x="0" y="0" width="12" height="16"/>${grid}<g>${strokes}</g><g>${handles}</g></svg>
          <div class="tongue-editor-tools">
            <div class="tongue-editor-row">${button('line', 'Add line', full)}${button('curve', 'Add curve', full)}${button('dot', 'Add dot', full)}</div>
            <div class="tongue-editor-row">${button('point', 'Add point', !chosen || chosen.points.length >= LIMITS.points)}${button('unpoint', 'Remove point', !chosen || state.point < 0 || chosen.points.length <= 1)}
              ${button('bend', chosen?.curve ? 'Straighten' : 'Bend', !chosen || chosen.points.length < 3)}${button('remove', 'Remove stroke', !chosen)}</div>
            <label class="tongue-editor-pen"><span data-i18n="Pen width (preview)">${escape(t('Pen width (preview)'))}</span>
              <input type="range" min="0.6" max="3" step="0.1" value="${state.pen}" data-tongue-pen></label>
            <p class="terrain-profile-note">${escape(t('Click a stroke to choose it, then drag its points; they snap to half a unit (hold Alt for tenths). The grid dots are where the script’s own strokes meet.'))}</p>
            <div class="tongue-editor-row">${button('save', 'Save sign')}${button('reset', 'Back to the generated sign', !state.view.signs.find(sign => sign.unit === state.sign)?.edited)}${button('cancel', 'Close editor')}</div>
          </div>
        </div>`;
    }

    function chooseSign(unit) {
      const sign = state.view.signs.find(row => row.unit === unit);
      if (!sign) return;
      state.sign = unit;
      state.strokes = structuredClone(sign.strokes);
      state.chosen = state.strokes.length ? 0 : -1;
      state.point = -1;
      dialog.querySelectorAll('[data-tongue-sign]').forEach(button => {
        const on = button.dataset.tongueSign === unit;
        button.classList.toggle('is-active', on);
        button.setAttribute('aria-pressed', String(on));
      });
      renderEditor();
      node('[data-tongue-editor]')?.scrollIntoView?.({ block: 'nearest' });
    }

    async function editSign(action) {
      const strokes = state.strokes;
      const chosen = strokes[state.chosen];
      if (action === 'line') strokes.push({ points: [[2, 4], [10, 12]], curve: false, closed: false });
      else if (action === 'curve') strokes.push({ points: [[2, 12], [6, 2], [10, 12]], curve: true, closed: false });
      else if (action === 'dot') strokes.push({ points: [[6, 8]], curve: false, closed: false });
      else if (action === 'point' && chosen) {
        const last = chosen.points[chosen.points.length - 1];
        const before = chosen.points[chosen.points.length - 2] || [last[0] - 2, last[1]];
        chosen.points.push(placePoint(last[0] + (last[0] - before[0]) / 2 || 2, last[1] + (last[1] - before[1]) / 2));
        state.point = chosen.points.length - 1;
      } else if (action === 'unpoint' && chosen && state.point >= 0) {
        chosen.points.splice(state.point, 1);
        if (chosen.points.length < 3) chosen.curve = chosen.closed = false;
        state.point = -1;
      } else if (action === 'bend' && chosen) chosen.curve = !chosen.curve;
      else if (action === 'remove' && chosen) {
        strokes.splice(state.chosen, 1);
        state.chosen = strokes.length ? Math.min(state.chosen, strokes.length - 1) : -1;
        state.point = -1;
      } else if (action === 'cancel') {
        state.sign = null;
        state.strokes = null;
      } else if (action === 'save' || action === 'reset') {
        await saveSign(action === 'reset' ? [] : strokes);
        return;
      }
      if (['line', 'curve', 'dot'].includes(action)) {
        state.chosen = strokes.length - 1;
        state.point = -1;
      }
      renderEditor();
    }

    async function saveSign(strokes) {
      const unit = state.sign;
      say(t('Saving the sign…'));
      try {
        const view = await change({ action: 'glyph', unit, strokes });
        state.sign = null;
        state.strokes = null;
        adopt(view, 'sign');
        chooseSign(unit);
        say(strokes.length ? t('The sign for {unit} is saved; the font, the map’s lettering and every page written in the script use it.', { unit })
          : t('The sign for {unit} is back to the generated one.', { unit }));
      } catch (error) {
        say(error.message);
      }
    }

    /* Drag a point of the chosen stroke; a click on a stroke chooses it. */
    function onPointerDown(event) {
      const stroke = event.target.closest?.('[data-tongue-stroke]');
      if (stroke) {
        state.chosen = Number(stroke.dataset.tongueStroke);
        state.point = -1;
        renderEditor();
        return;
      }
      const handle = event.target.closest?.('[data-tongue-point]');
      const canvas = node('[data-tongue-canvas]');
      if (!handle || !canvas) return;
      event.preventDefault();
      state.point = Number(handle.dataset.tonguePoint);
      // The editor draws the sign upright; the script's slant is in its previews.
      const matrix = canvas.getScreenCTM?.()?.inverse?.();
      const move = moveEvent => {
        if (!matrix) return;
        const point = canvas.createSVGPoint();
        point.x = moveEvent.clientX;
        point.y = moveEvent.clientY;
        const at = point.matrixTransform(matrix);
        state.strokes[state.chosen].points[state.point] = placePoint(at.x, at.y, moveEvent.altKey);
        const chosen = state.strokes[state.chosen];
        canvas.querySelector(`[data-tongue-stroke="${state.chosen}"]`)?.setAttribute('d', strokePath(chosen));
        const dot = canvas.querySelector(`[data-tongue-point="${state.point}"]`);
        dot?.setAttribute('cx', chosen.points[state.point][0]);
        dot?.setAttribute('cy', chosen.points[state.point][1]);
      };
      const up = () => {
        doc.removeEventListener('pointermove', move);
        doc.removeEventListener('pointerup', up);
        renderEditor();
      };
      doc.addEventListener('pointermove', move);
      doc.addEventListener('pointerup', up);
    }

    async function addFont(button) {
      const status = node('[data-tongue-font-status]');
      button.disabled = true;
      status.textContent = t('Making the font…');
      try {
        const result = await change({ action: 'font', weight: state.weight });
        status.textContent = t('Added to Your fonts as {name}. Choose it in the Manuscript or Render Studio.', { name: result.font?.name || '' });
        await globalThis.AtlasAuthorFonts?.refresh?.(request, doc);
      } catch (error) {
        status.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    }

    // -----------------------------------------------------------------
    // Grammar
    // -----------------------------------------------------------------

    function formOf(path) {
      const tables = state.previewTables || state.view.tables;
      const [kind, ...at] = path.split('.').map(part => (/^\d+$/.test(part) ? Number(part) : part));
      if (kind === 'declension') return tables.declension?.[at[0]]?.[at[1]];
      if (kind === 'conjugation') return tables.conjugation?.[at[0]]?.[at[1]]?.[at[2]];
      return tables.affixes?.[at[0]];
    }

    function cellHtml(path, rule, form, label) {
      return `<td><input type="text" maxlength="60" value="${escape(rule)}" data-grammar-cell="${escape(path)}"
          aria-label="${escape(label)}" spellcheck="false" data-i18n-ignore>
        <output data-grammar-form="${escape(form)}" title="${escape((formOf(form)?.steps || []).join('\n'))}" data-i18n-ignore>${escape(formOf(form)?.form || '')}</output></td>`;
    }

    function renderGrammar() {
      const g = state.grammar;
      const view = state.view;
      const tables = state.previewTables || view.tables;
      const option = (row, chosen) => `<option value="${escape(row.form)}"${row.form === chosen ? ' selected' : ''}>${escape(row.form)} · ${escape(row.meaning)}</option>`;
      const nouns = g.nouns;
      const nounClass = tables.noun_class;
      const nounTables = nouns.classes.map((group, k) => `
        <fieldset class="tongue-grammar-class${k === nounClass ? ' is-current' : ''}"><legend>${escape(t('Declension {number}', { number: k + 1 }))}</legend>
          <div class="tongue-grammar-fields">
            <label><span data-i18n="Name">${escape(t('Name'))}</span><input type="text" maxlength="30" value="${escape(group.name)}" data-grammar-path="nouns.classes.${k}.name"></label>
            <label><span data-i18n="For words that fit">${escape(t('For words that fit'))}</span><input type="text" maxlength="60" value="${escape(group.when)}" data-grammar-path="nouns.classes.${k}.when" spellcheck="false"></label>
            ${nouns.classes.length > 1 ? `<button type="button" class="btn btn-ghost btn-sm" data-grammar-remove="nouns.classes.${k}" data-i18n="Remove">${escape(t('Remove'))}</button>` : ''}
          </div>
          <p class="terrain-profile-note">${escape(group.when ? t('Roots in it: {roots}', { roots: (tables.class_members?.[k] || []).join(', ') || '—' }) : t('Every other word. Roots in it: {roots}', { roots: (tables.class_members?.[k] || []).join(', ') || '—' }))}</p>
          <div class="tongue-grammar-table"><table><thead><tr><th></th>${nouns.numbers.map(n => `<th>${escape(n)}</th>`).join('')}</tr></thead><tbody>
            ${nouns.cases.map((c, i) => `<tr><th>${escape(c)}</th>${nouns.numbers.map((n, j) => cellHtml(`nouns.classes.${k}.cells.${i}.${j}`, group.cells[i][j],
              k === nounClass ? `declension.${i}.${j}` : '', `${c} ${n}`)).join('')}</tr>`).join('')}</tbody></table></div>
        </fieldset>`).join('');
      const verbs = g.verbs;
      const verbClass = tables.verb_class;
      const verbTables = verbs.classes.map((group, k) => `
        <fieldset class="tongue-grammar-class${k === verbClass ? ' is-current' : ''}"><legend>${escape(t('Conjugation {number}', { number: k + 1 }))}</legend>
          <div class="tongue-grammar-fields">
            <label><span data-i18n="Name">${escape(t('Name'))}</span><input type="text" maxlength="30" value="${escape(group.name)}" data-grammar-path="verbs.classes.${k}.name"></label>
            <label><span data-i18n="For words that fit">${escape(t('For words that fit'))}</span><input type="text" maxlength="60" value="${escape(group.when)}" data-grammar-path="verbs.classes.${k}.when" spellcheck="false"></label>
            ${verbs.classes.length > 1 ? `<button type="button" class="btn btn-ghost btn-sm" data-grammar-remove="verbs.classes.${k}" data-i18n="Remove">${escape(t('Remove'))}</button>` : ''}
          </div>
          ${verbs.tenses.map((tense, i) => `<div class="tongue-grammar-table"><table><caption>${escape(tense)}</caption><thead><tr><th></th>${verbs.numbers.map(n => `<th>${escape(n)}</th>`).join('')}</tr></thead><tbody>
            ${verbs.persons.map((p, j) => `<tr><th>${escape(p)}</th>${verbs.numbers.map((n, m) => cellHtml(`verbs.classes.${k}.cells.${i}.${j}.${m}`, group.cells[i][j][m],
              k === verbClass ? `conjugation.${i}.${j}.${m}` : '', `${tense} ${p} ${n}`)).join('')}</tr>`).join('')}</tbody></table></div>`).join('')}
        </fieldset>`).join('');
      const affixes = g.affixes.map((row, i) => `<tr>
          <td><input type="text" maxlength="30" value="${escape(row.name)}" data-grammar-path="affixes.${i}.name" aria-label="${escape(t('Name'))}" data-i18n-attrs="aria-label"></td>
          ${cellHtml(`affixes.${i}.rule`, row.rule, `affixes.${i}`, row.name)}
          <td><button type="button" class="btn btn-ghost btn-sm" data-grammar-remove="affixes.${i}" data-i18n="Remove">${escape(t('Remove'))}</button></td></tr>`).join('');
      const add = (path, label, full) => `<div class="tongue-editor-row"><button type="button" class="btn btn-ghost btn-sm" data-grammar-add="${path}"${full ? ' disabled' : ''} data-i18n="${escape(label)}">${escape(t(label))}</button></div>`;
      const unread = (tables.unread || []).length
        ? `<p class="tongue-grammar-unread" role="note">${escape(t('Not read: {cells}', { cells: tables.unread.join('; ') }))}</p>` : '';
      node('#tongue-studio-grammar').innerHTML = `
        <p class="terrain-profile-note">${escape(view.grammar_saved ? t('Your grammar for this tongue, kept with the world.') : t('A grammar suggested from the tongue’s sounds. Change anything and save it to keep it.'))}</p>
        <details class="tongue-grammar-help"><summary data-i18n="How to write a rule">${escape(t('How to write a rule'))}</summary>
          <p>${escape(t('Write -en for a suffix, ka- for a prefix, {infix} for an infix before the first vowel, =word for a word that will not follow the rule, and 0 for nothing. Put several together for a circumfix: ka- -an. Add / V# to use a choice only when the word ends in a vowel (C# a consonant, #k starts with k), and separate choices with commas: -n / V#, -en.', { infix: '<um>' }))}</p></details>
        <div class="tongue-grammar-fields">
          <label><span data-i18n="Noun to decline">${escape(t('Noun to decline'))}</span><select data-grammar-word="noun">${view.roots.map(row => option(row, state.noun)).join('')}</select></label>
          <label><span data-i18n="Verb to conjugate">${escape(t('Verb to conjugate'))}</span><select data-grammar-word="verb">${[...view.verbs, ...view.roots].map(row => option(row, state.verb)).join('')}</select></label>
        </div>
        ${unread}
        <h4 data-i18n="Nouns">${escape(t('Nouns'))}</h4>
        <div class="tongue-grammar-fields">
          <label><span data-i18n="Cases">${escape(t('Cases'))}</span><input type="text" maxlength="250" value="${escape(nouns.cases.join(', '))}" data-grammar-labels="nouns.cases"></label>
          <label><span data-i18n="Numbers">${escape(t('Numbers'))}</span><input type="text" maxlength="100" value="${escape(nouns.numbers.join(', '))}" data-grammar-labels="nouns.numbers"></label>
        </div>
        ${nounTables}${add('nouns.classes', 'Add a declension', nouns.classes.length >= LIMITS.classes)}
        <h4 data-i18n="Verbs">${escape(t('Verbs'))}</h4>
        <div class="tongue-grammar-fields">
          <label><span data-i18n="Tenses">${escape(t('Tenses'))}</span><input type="text" maxlength="200" value="${escape(verbs.tenses.join(', '))}" data-grammar-labels="verbs.tenses"></label>
          <label><span data-i18n="Persons">${escape(t('Persons'))}</span><input type="text" maxlength="150" value="${escape(verbs.persons.join(', '))}" data-grammar-labels="verbs.persons"></label>
          <label><span data-i18n="Numbers">${escape(t('Numbers'))}</span><input type="text" maxlength="100" value="${escape(verbs.numbers.join(', '))}" data-grammar-labels="verbs.numbers"></label>
        </div>
        ${verbTables}${add('verbs.classes', 'Add a conjugation', verbs.classes.length >= LIMITS.classes)}
        <h4 data-i18n="Affixes">${escape(t('Affixes'))}</h4>
        <div class="tongue-grammar-table"><table class="tongue-grammar-affixes"><tbody>${affixes}</tbody></table></div>
        ${add('affixes', 'Add an affix', g.affixes.length >= LIMITS.affixes)}
        <label class="tongue-grammar-boundary"><span data-i18n="Sound changes at the joins">${escape(t('Sound changes at the joins'))}</span>
          <textarea rows="3" maxlength="600" data-grammar-path="boundary" placeholder="${escape(SAMPLE_JOIN)}" spellcheck="false">${escape(g.boundary)}</textarea></label>
        <div class="tongue-editor-row">
          <button type="button" class="btn btn-primary btn-sm" data-grammar-save data-i18n="Save grammar">${escape(t('Save grammar'))}</button>
          ${view.grammar_saved ? `<button type="button" class="btn btn-ghost btn-sm" data-grammar-forget data-i18n="Back to the suggestion">${escape(t('Back to the suggestion'))}</button>` : ''}
        </div>`;
    }

    function setPath(target, path, value) {
      const parts = path.split('.');
      let at = target;
      for (const part of parts.slice(0, -1)) at = at[/^\d+$/.test(part) ? Number(part) : part];
      at[parts[parts.length - 1]] = value;
    }

    function getPath(target, path) {
      return path.split('.').reduce((at, part) => at?.[/^\d+$/.test(part) ? Number(part) : part], target);
    }

    /* Tables keep their shape when a case, tense or number is renamed,
       added or taken away. */
    function reshape() {
      const g = state.grammar;
      g.nouns.classes.forEach(group => { group.cells = resize(group.cells, g.nouns.cases.length, g.nouns.numbers.length); });
      g.verbs.classes.forEach(group => {
        group.cells = resize(group.cells, g.verbs.tenses.length, g.verbs.persons.length, g.verbs.numbers.length);
      });
    }

    function schedulePreview() {
      clearTimeout(previewTimer);
      previewTimer = setTimeout(preview, PREVIEW_DELAY_MS);
    }

    async function preview({ redraw = false } = {}) {
      const ticket = ++previewTicket;
      try {
        const result = await change({ action: 'preview', grammar: state.grammar });
        if (ticket !== previewTicket) return;
        state.previewTables = result.tables;
        if (redraw) { renderGrammar(); return; }
        dialog.querySelectorAll('[data-grammar-form]').forEach(output => {
          const made = output.dataset.grammarForm ? formOf(output.dataset.grammarForm) : null;
          output.textContent = made?.form || '';
          output.title = (made?.steps || []).join('\n');
        });
      } catch (error) {
        say(error.message);
      }
    }

    async function saveGrammar(forget = false) {
      say(t('Saving the grammar…'));
      try {
        const view = await change({ action: 'grammar', grammar: forget ? null : state.grammar });
        state.previewTables = null;
        adopt(view, 'grammar');
        showTab('grammar');
        say(forget ? t('The suggested grammar is back.') : t('The grammar is saved with the world and goes into the World Bible.'));
      } catch (error) {
        say(error.message);
      }
    }

    // -----------------------------------------------------------------
    // Family of words
    // -----------------------------------------------------------------

    function renderFamily() {
      const view = state.view;
      const family = view.etymology;
      const steps = node => node.steps.length
        ? `<ol class="tongue-family-steps">${node.steps.map(step => `<li><span data-i18n-ignore>${escape(step.from)} → ${escape(step.to)}</span> <code>${escape(step.rule)}</code></li>`).join('')}</ol>` : '';
      const rows = (family.nodes || []).map(node => `<li class="tongue-family-node${node.focus ? ' is-focus' : ''}${node.imagined ? ' is-imagined' : ''}" style="--depth: ${node.depth}">
          <span class="tongue-family-name">${escape(node.label)}${node.imagined ? ` <small>${escape(t('imagined'))}</small>` : ''}</span>
          <strong data-i18n-ignore>${escape(node.form)}</strong>${steps(node)}</li>`).join('');
      const daughters = state.daughters.map((row, i) => `<fieldset class="tongue-family-daughter"><legend>${escape(t('Imagined daughter {number}', { number: i + 1 }))}</legend>
          <label><span data-i18n="Name">${escape(t('Name'))}</span><input type="text" maxlength="30" value="${escape(row.name)}" data-daughter="${i}.name"></label>
          <label><span data-i18n="Sound changes, in order">${escape(t('Sound changes, in order'))}</span>
            <textarea rows="3" maxlength="600" data-daughter="${i}.rules" placeholder="${escape(SAMPLE_CHANGE)}" spellcheck="false">${escape(row.rules)}</textarea></label>
          <button type="button" class="btn btn-ghost btn-sm" data-daughter-remove="${i}" data-i18n="Remove">${escape(t('Remove'))}</button></fieldset>`).join('');
      node('#tongue-studio-family').innerHTML = `
        <p class="terrain-profile-note">${escape(t('A root of this tongue traced back to the eldest tongue of its line and down every branch, each daughter’s form made by her own sound changes. Imagined daughters try sound changes without making a new tongue; they rename nothing.'))}</p>
        <label><span data-i18n="Root">${escape(t('Root'))}</span><select data-grammar-word="noun">${view.roots.map(row => `<option value="${escape(row.form)}"${row.form === family.root ? ' selected' : ''}>${escape(row.form)} · ${escape(row.meaning)}</option>`).join('')}</select></label>
        ${family.proto && family.proto !== family.root ? `<p class="terrain-profile-note">${escape(t('Its eldest form: {form}', { form: family.proto }))}</p>` : ''}
        <ul class="tongue-family-tree">${rows}</ul>
        <h4 data-i18n="Imagined daughters">${escape(t('Imagined daughters'))}</h4>
        ${daughters}
        <div class="tongue-editor-row">
          <button type="button" class="btn btn-ghost btn-sm" data-daughter-add${state.daughters.length >= LIMITS.daughters ? ' disabled' : ''} data-i18n="Add an imagined daughter">${escape(t('Add an imagined daughter'))}</button>
          <button type="button" class="btn btn-primary btn-sm" data-daughters-save data-i18n="Save and trace">${escape(t('Save and trace'))}</button>
        </div>`;
    }

    async function saveDaughters() {
      say(t('Tracing the root…'));
      try {
        adopt(await change({ action: 'daughters', daughters: state.daughters.filter(row => row.name.trim()) }), 'family');
        showTab('family');
        say('');
      } catch (error) {
        say(error.message);
      }
    }

    async function chooseWord(kind, value) {
      state[kind] = value;
      say(t('Reading the tongue…'));
      try {
        const keep = { grammar: state.grammar, daughters: state.daughters };
        const view = await read();
        const tab = [...dialog.querySelectorAll('[data-tongue-studio-tab]')].find(b => b.getAttribute('aria-selected') === 'true')?.dataset.tongueStudioTab;
        adopt(view);
        state.grammar = keep.grammar;
        state.daughters = keep.daughters;
        await preview({ redraw: true });
        renderFamily();
        showTab(tab || 'grammar');
        say('');
      } catch (error) {
        say(error.message);
      }
    }

    // -----------------------------------------------------------------
    // Events
    // -----------------------------------------------------------------

    function onClick(event) {
      const target = event.target;
      if (target.closest?.('[data-panel-close]')) { dialog.close(); return; }
      if (!state?.view) return;
      const tab = target.closest?.('[data-tongue-studio-tab]');
      if (tab) { showTab(tab.dataset.tongueStudioTab); return; }
      const sign = target.closest?.('[data-tongue-sign]');
      if (sign) { mayLeave(signEdited).then(leave => { if (leave) chooseSign(sign.dataset.tongueSign); }); return; }
      const edit = target.closest?.('[data-tongue-edit]');
      if (edit) { editSign(edit.dataset.tongueEdit); return; }
      const add = target.closest?.('[data-tongue-font-add]');
      if (add) { addFont(add); return; }
      const grammarAdd = target.closest?.('[data-grammar-add]');
      if (grammarAdd) {
        const path = grammarAdd.dataset.grammarAdd;
        const list = getPath(state.grammar, path);
        if (path === 'affixes') list.push({ name: t('Affix {number}', { number: list.length + 1 }), rule: '' });
        else list.push({ name: String(list.length + 1), when: '', cells: [] });
        reshape();
        preview({ redraw: true });
        return;
      }
      const remove = target.closest?.('[data-grammar-remove]');
      if (remove) {
        const parts = remove.dataset.grammarRemove.split('.');
        getPath(state.grammar, parts.slice(0, -1).join('.')).splice(Number(parts[parts.length - 1]), 1);
        preview({ redraw: true });
        return;
      }
      if (target.closest?.('[data-grammar-save]')) { saveGrammar(); return; }
      if (target.closest?.('[data-grammar-forget]')) { saveGrammar(true); return; }
      if (target.closest?.('[data-daughter-add]')) {
        state.daughters.push({ name: t('Later {tongue}', { tongue: state.view.label }), rules: '' });
        renderFamily();
        return;
      }
      const dropDaughter = target.closest?.('[data-daughter-remove]');
      if (dropDaughter) { state.daughters.splice(Number(dropDaughter.dataset.daughterRemove), 1); renderFamily(); return; }
      if (target.closest?.('[data-daughters-save]')) saveDaughters();
    }

    function onInput(event) {
      const target = event.target;
      if (!state?.view) return;
      if (target.matches?.('[data-tongue-try]')) {
        const sample = node('[data-tongue-sample]');
        if (sample) sample.textContent = target.value;
        return;
      }
      if (target.matches?.('[data-tongue-pen]')) {
        state.pen = Number(target.value);
        dialog.querySelectorAll('.tongue-editor-stroke').forEach(path => { path.style.strokeWidth = state.pen; });
        return;
      }
      if (target.dataset?.grammarCell || target.dataset?.grammarPath) {
        setPath(state.grammar, target.dataset.grammarCell || target.dataset.grammarPath, target.value);
        schedulePreview();
        return;
      }
      if (target.dataset?.daughter) setPath(state.daughters, target.dataset.daughter, target.value);
    }

    function onChange(event) {
      const target = event.target;
      if (!state?.view) return;
      if (target.matches?.('#tongue-studio-language')) {
        mayLeave(edited).then(leave => {
          if (leave) chooseLanguage(target.value);
          else target.value = state.view.language || state.view.tongue;
        });
        return;
      }
      if (target.matches?.('[data-tongue-weight]')) {
        state.weight = target.value;
        state.pen = state.view.pen?.[state.weight] || state.pen;
        const link = node('[data-tongue-font-download]');
        link.href = fontUrl();
        link.download = fontFile();
        loadFontPreview();
        renderEditor();
        return;
      }
      if (target.dataset?.grammarLabels) {
        const path = target.dataset.grammarLabels;
        const limit = { 'nouns.cases': LIMITS.cases, 'verbs.tenses': LIMITS.tenses, 'verbs.persons': LIMITS.persons }[path] || LIMITS.numbers;
        const next = labels(target.value, limit);
        if (next.length) setPath(state.grammar, path, next);
        reshape();
        preview({ redraw: true });
        return;
      }
      if (target.dataset?.grammarWord) chooseWord(target.dataset.grammarWord, target.value);
    }

    return { open, adopt: view => adopt(view), state: () => state };
  }

  let shared = null;
  /* The one studio of the page, opened on a tongue. */
  function open(options) {
    shared ||= create();
    return shared.open(options);
  }

  /* A tongue's script on any page (the Compendium, the Manuscript's side
     panel) opens the studio: the button names the tongue, the world and
     the tongue's name. */
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('click', async event => {
      const button = event.target?.closest?.('[data-tongue-studio]');
      if (!button) return;
      event.preventDefault();
      const { tongueStudioRing: ring, tongueStudioWorld: worldId } = button.dataset;
      if (ring && !await globalThis.AtlasFlatWorldMap?.instance?.switchRing(ring, { worldId, restoreTab: false })) return;
      open({ worldId, tongue: button.dataset.tongueStudio,
        label: button.dataset.tongueStudioLabel || '' });
    });
  }

  return { create, open, strokePath, placePoint, labels, resize };
}));

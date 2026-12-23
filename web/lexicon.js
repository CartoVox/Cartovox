/* The Lexicon: a world's tongues, root by root (world/lexicon.py).

   Each root with what it means, whether it begins or ends names, and every
   name in the world built on it (each one opens its gazetteer dossier).
   A meaning is changed in place; a respelling is previewed name by name and
   applied as locked name choices, the way Rename everything applies its
   sheet; a root can be added to a tongue or locked so every rebuild keeps
   it. The families the world may name in are chosen here too, for a saved
   world, and applied by rebuilding its names (POST naming-families).
   A built-in tongue's given-name endings, per form, can be written over
   the ones it derives, or the tongue told to make no distinction
   (world/given_forms.py, PATCH lexicon action forms).

   It renders itself, like Rename everything, because the Compendium's
   markdown pipeline sanitises inputs and buttons away. */
(function attachAtlasLexicon(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLexicon = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function lexiconModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const VISIBLE_LIMIT = 300;
  const IMPORT_PREVIEW_LIMIT = 200;
  const ROLE_SHORT = Object.freeze({ prefix: 'begins', stem: 'either', suffix: 'ends' });
  /* A root's part of speech (world/lexicon.py part_of_speech / PARTS) in the table. */
  const PARTS = Object.freeze({
    noun: 'noun', adjective: 'adjective', ending: 'ending',
    verb: 'verb', adverb: 'adverb', pronoun: 'pronoun',
    preposition: 'preposition', conjunction: 'conjunction',
    interjection: 'interjection', particle: 'particle',
    numeral: 'numeral', prefix: 'prefix', phrase: 'phrase',
  });
  /* A given name's forms (world/given_forms.py), with each endings field's label. */
  const GIVEN_FORMS = Object.freeze([['feminine', 'Feminine endings'], ['masculine', 'Masculine endings'],
    ['neutral', 'Neutral endings']]);
  const STATUS_WORDS = Object.freeze({
    ok: '', same: 'reads the same', yours: 'yours, left as it is', worn: 'root worn down, left',
    clash: 'would repeat a name, left', world: 'the world’s name, left',
  });
  const IMPORT_REASON_WORDS = Object.freeze({
    duplicate: 'already in this tongue',
    unchanged: 'already matches this tongue',
    locked: 'locked; unlock it first',
    duplicate_in_file: 'duplicate headword in this file (row {row})',
    superseded_in_file: 'replaced by a later row in this file (row {row})',
    merged_in_file: 'merged into a later row in this file (row {row})',
    invalid_headword: 'headword must be 1–48 letters',
    missing_meaning: 'missing meaning',
    limit_reached: 'tongue root limit reached',
  });
  const RENAME_PAGE = 500;
  const RENAME_KIND_LABELS = Object.freeze({
    city: 'City', realm: 'Realm', continent: 'Continent', world: 'World',
    ocean: 'Sea', sea: 'Sea', bay: 'Bay', gulf: 'Gulf', strait: 'Strait',
    sound: 'Sound', cove: 'Cove', river: 'River', lake: 'Lake', range: 'Range',
    peak: 'Peak', desert: 'Desert', forest: 'Forest', bog: 'Bog', marsh: 'Marsh',
    swamp: 'Swamp', power: 'Place of power', built: 'Built island',
  });
  const RENAME_STATUS_WORDS = Object.freeze({
    ok: 'will be renamed',
    unchanged: 'unchanged',
    'skipped:author-chosen': 'skipped because you chose the name',
    'skipped:locked': 'locked',
    collision: 'collision',
  });

  /* Pure helpers, testable without a page. */

  /** The roots a search and the in-use switch leave, in the order given. */
  function filterRoots(roots, { query = '', usedOnly = false } = {}) {
    const needle = String(query || '').trim().toLowerCase();
    return (roots || []).filter(row => {
      // An added word, or a word of a shipped tongue's dictionary (Enochian), is the author's
      // vocabulary whether or not a name uses it yet.
      if (usedOnly && !(row.uses || []).length && !row.added && !row.shipped) return false;
      if (!needle) return true;
      const names = (row.uses || []).map(use => use.name).join(' ');
      return `${row.form} ${row.meaning} ${row.notes || ''} ${names}`.toLowerCase().includes(needle);
    });
  }

  /** The small words beside a root that say what the author did to it. */
  function flags(row) {
    const out = [];
    if (row.added) out.push(['added', t('added')]);
    /* Lent by a lesser flavour and said the tongue's way (one voice). */
    if (row.borrowed?.form) {
      out.push(['borrowed', row.borrowed.from
        ? t('from {language} {form}', { language: row.borrowed.from, form: row.borrowed.form })
        : t('was {form}', { form: row.borrowed.form })]);
    }
    if (row.respelled) out.push(['respelled', t('was {form}', { form: row.generated_form })]);
    if (row.reglossed) out.push(['reglossed', t('meaning changed')]);
    if (row.locked) out.push(['locked', t('locked')]);
    return out;
  }

  function title(value) {
    const text = String(value || '');
    return text ? text[0].toUpperCase() + text.slice(1) : text;
  }

  /** "12 names: Manupara, Matamanu, … and 9 more". */
  function usesLine(uses, shown = 3) {
    const rows = uses || [];
    if (!rows.length) return t('not used yet');
    const names = rows.slice(0, shown).map(use => use.name).join(', ');
    const more = rows.length > shown ? ` ${t('and {count} more', { count: rows.length - shown })}` : '';
    return rows.length === 1 ? t('1 name: {list}', { list: names + more }) : t('{count} names: {list}', { count: rows.length, list: names + more });
  }

  /** The endings a form field shows: the author's, or none when the tongue
      gives its own (shown as the placeholder instead). */
  function endingsText(forms, form) {
    return forms?.marks === false ? '' : (forms?.[form] || []).join(' ');
  }

  /** What a form box's fields say, as the body PATCH lexicon action forms takes. */
  function formsBody(none, fields) {
    if (none) return { marks: false };
    const out = { marks: true };
    for (const [form] of GIVEN_FORMS) {
      const endings = String(fields[form] || '').split(/[\s,;/]+/).map(item => item.trim().replace(/^-+/, '')).filter(Boolean);
      if (endings.length) out[form] = endings;
    }
    return Object.keys(out).length > 1 ? out : null;
  }

  function partLabel(part) {
    const key = String(part || '').trim();
    return PARTS[key] ? t(PARTS[key]) : key;
  }

  function importActionLabel(action) {
    if (action === 'add') return t('Add');
    if (action === 'update') return t('Update');
    return t('Skip');
  }

  function importRowDetail(row) {
    if (!row) return '';
    if (row.action === 'add') {
      const bits = [row.meaning];
      if (row.part) bits.push(partLabel(row.part));
      if (row.notes) bits.push(row.notes);
      return bits.filter(Boolean).join(' · ');
    }
    if (row.action === 'update') {
      const changes = row.changes || {};
      const bits = [];
      if (changes.meaning) {
        bits.push(t('meaning: {from} → {to}', { from: changes.meaning.from, to: changes.meaning.to }));
      }
      if (changes.part) {
        bits.push(t('part: {from} → {to}', { from: partLabel(changes.part.from), to: partLabel(changes.part.to) }));
      }
      if (changes.notes) {
        bits.push(changes.notes.from
          ? t('notes: {from} → {to}', { from: changes.notes.from, to: changes.notes.to })
          : t('notes: {to}', { to: changes.notes.to }));
      }
      return bits.join(' · ');
    }
    const reasonKey = IMPORT_REASON_WORDS[row.reason];
    if (!reasonKey) return String(row.reason || '');
    return t(reasonKey, { row: row.duplicate_of || row.superseded_by || '' });
  }

  function importSummaryLine(plan) {
    const counts = plan?.counts || {};
    return t('{add} to add · {update} to update · {skip} skipped', {
      add: counts.add || 0,
      update: counts.update || 0,
      skip: counts.skip || 0,
    });
  }

  function renameKindLabel(kind) {
    const key = RENAME_KIND_LABELS[String(kind || '').toLowerCase()];
    return key ? t(key) : title(kind);
  }

  function renameStatusLabel(status) {
    const key = RENAME_STATUS_WORDS[String(status || '')];
    return key ? t(key) : String(status || '');
  }

  function renameGroups(rows) {
    const groups = [];
    const byKind = new Map();
    for (const row of rows || []) {
      const kind = String(row.kind || row.bucket || 'place');
      let group = byKind.get(kind);
      if (!group) {
        group = { kind, rows: [], counts: { ok: 0, unchanged: 0, 'skipped:author-chosen': 0,
          'skipped:locked': 0, collision: 0 } };
        byKind.set(kind, group);
        groups.push(group);
      }
      group.rows.push(row);
      if (Object.hasOwn(group.counts, row.status)) group.counts[row.status] += 1;
    }
    return groups;
  }

  function renameSummary(plan) {
    const rows = plan?.rows || plan?.renames || [];
    const counts = plan?.counts || {};
    return t('{total} names · {ok} to rename · {unchanged} unchanged · {chosen} chosen · {locked} locked · {collision} collisions', {
      total: rows.length,
      ok: counts.ok || 0,
      unchanged: counts.unchanged || 0,
      chosen: counts['skipped:author-chosen'] || 0,
      locked: counts['skipped:locked'] || 0,
      collision: counts.collision || 0,
    });
  }

  function priceText(price) {
    if (!price) return '';
    const time = price.seconds ? ` ${t('About {seconds} s.', { seconds: price.seconds })}` : '';
    return price.starts_at === 'names'
      ? `${t('The rebuild starts at the names; the terrain and peoples stay as they are.')}${time}`
      : `${t('This rebuild simulates the whole world ({reason}).', { reason: price.reason || t('no saved simulation') })}${time}`;
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    const request = context.fetch;
    const openExternal = context.openExternal;
    const announce = context.announceInteraction || (() => {});
    const FamilyRules = context.FamilyRules || globalThis.AtlasFamilyRules;
    async function askRemove(name) {
      const ask = context.requestConfirmation
        || globalThis.AtlasEditorBridge?.requestConfirmation
        || globalThis.requestConfirmation;
      if (typeof ask !== 'function') return true;
      return Boolean(await ask({
        title: t('Delete {name}? This cannot be undone.', { name }),
        confirmLabel: t('Delete'),
      }));
    }
    const listeners = [];
    const ui = {
      world: null, source: null, data: null, loading: false, error: '', failed: null,
      family: null, query: '', usedOnly: true, selected: null, adding: false, tongue: null,
      plan: null, status: '', statusError: false, busy: false,
      rules: null, rulesOpen: false, rulesPrice: null, formsOpen: false,
      importing: false, importText: '', importFilename: '',
      importFormat: 'auto', importDuplicates: 'update', importPlan: null,
      visibleLimit: VISIBLE_LIMIT, importPreviewLimit: IMPORT_PREVIEW_LIMIT,
      rename: null, renameLimit: RENAME_PAGE,
      // null until a build is heard of; then what its last poll said.
      building: null,
      // The Compendium's Studios › Tongue studio: open the studio once drawn.
      studioPending: false,
    };
    let initialized = false;
    let rulesControl = null;
    let barWatch = null;
    let painted = '';
    let work = 0;

    /* The detail pane pins below the search bar, whose height follows its
       wrapped rows; at 64px it slid under a two-row bar. */
    function watchBar() {
      barWatch?.disconnect?.();
      const lexicon = host()?.querySelector?.('[data-lexicon]');
      const bar = lexicon?.querySelector?.('.lexicon-bar');
      if (!bar || typeof ResizeObserver !== 'function') return;
      barWatch = new ResizeObserver(() => {
        lexicon.style.setProperty('--lexicon-bar-h', `${Math.ceil(bar.getBoundingClientRect().height)}px`);
      });
      barWatch.observe(bar);
    }

    function host() {
      return context.host?.() || doc.getElementById?.('dossier-content') || null;
    }

    function worldId() { return state.activeWorldId || null; }

    function family() {
      const rows = ui.data?.families || [];
      return rows.find(row => row.id === ui.family) || rows[0] || null;
    }

    function selectedRoot() {
      return (family()?.roots || []).find(row => row.key === ui.selected) || null;
    }

    function setStatus(text, error = false) {
      ui.status = text || '';
      ui.statusError = Boolean(error);
    }

    function buildRunning() {
      return Boolean(ui.building || state.isGenerating);
    }

    /* An answer belongs to the world that was asked: another one may be open
       by the time it comes. `finish` says whether it is still wanted. */
    function start() {
      const id = worldId();
      const mine = ++work;
      ui.busy = true;
      return { id, current: () => mine === work && worldId() === id };
    }

    function finish(task) {
      if (!task.current()) return false;
      ui.busy = false;
      return true;
    }

    /* What is typed and not yet saved outlives a repaint (a build starting,
       a refused save, a search). `sent` names the fields a save has taken. */
    const formOf = () => JSON.stringify([ui.world, ui.family, ui.adding, Boolean(ui.tongue), ui.selected]);
    const TYPED = ['data-lexicon-new', 'data-lexicon-tongue', 'data-lexicon-field', 'data-lexicon-forms-field'];

    function typedFields(sent) {
      const place = host();
      const from = JSON.parse(painted || '[]');
      const same = painted === formOf();
      const sameTongue = from[0] === ui.world && from[1] === ui.family;
      const kept = [];
      for (const attribute of TYPED) {
        if (!(attribute === 'data-lexicon-forms-field' ? sameTongue : same)) continue;
        for (const input of place?.querySelectorAll?.(`[${attribute}]`) || []) {
          const name = input.getAttribute(attribute);
          if (sent.includes(name) || sent.includes(attribute)) continue;
          const own = input.options ? [...input.options].find(option => option.defaultSelected)?.value ?? input.options[0]?.value
            : input.defaultValue;
          const focused = doc.activeElement === input;
          if (input.value === own && !focused) continue;
          kept.push({ at: `[${attribute}="${name}"]`, value: input.value, changed: input.value !== own, focused,
            start: focused ? input.selectionStart : null, end: focused ? input.selectionEnd : null });
        }
      }
      return kept;
    }

    function putBack(kept) {
      for (const row of kept) {
        const input = host()?.querySelector?.(row.at);
        if (!input) continue;
        if (row.changed) input.value = row.value;
        if (row.focused) {
          input.focus?.({ preventScroll: true });
          if (row.start !== null) input.setSelectionRange?.(row.start, row.end);
        }
      }
      if (kept.length) syncFormsFields();
    }

    function syncFormsFields() {
      const none = formsField('marks') === 'none';
      host()?.querySelectorAll?.('[data-lexicon-forms-field]:not([data-lexicon-forms-field="marks"])')
        .forEach(input => { input.disabled = none; });
    }

    function focusAction(action) {
      host()?.querySelector?.(`[data-lexicon-action="${action}"]`)?.focus?.();
    }

    function currentRename() {
      return ui.rename && ui.rename.family === family()?.id ? ui.rename : null;
    }

    function onBuildStatus(event) {
      const status = String(event?.detail?.status || '');
      if (!status) return;
      const running = status === 'running' || status === 'queued';
      if (ui.building === running) return;
      ui.building = running;
      if (host()?.querySelector?.('[data-lexicon]')) render();
    }

    async function load(force = false) {
      const id = worldId();
      if (!id) { ui.data = null; return null; }
      // A rebuild or a rename hands the app a new world record; read again.
      if (!force && ui.world === id && ui.source === state.activeWorldData && ui.data) return ui.data;
      ui.loading = true;
      ui.error = '';
      ui.failed = null;
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(id)}/lexicon`);
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('the lexicon could not be read'));
        if (worldId() !== id) return null;
        adopt(data, id);
      } catch (error) {
        if (worldId() === id) {
          ui.error = String(error?.message || error);
          ui.failed = { source: state.activeWorldData };
          // The words on the page stay; a line says they were not read again.
          if (ui.data && ui.world === id) setStatus(ui.error, true);
        }
      } finally {
        ui.loading = false;
      }
      return ui.data;
    }

    function adopt(data, id = worldId()) {
      if (ui.world !== id) {
        ui.family = null; ui.selected = null; ui.plan = null; ui.adding = false;
        ui.importing = false; ui.importText = ''; ui.importFilename = ''; ui.importPlan = null;
        ui.rename = null; ui.renameLimit = RENAME_PAGE; ui.building = null;
        ui.busy = false; ui.tongue = null; ui.failed = null; ui.rulesPrice = null;
        ui.rules = null; setStatus('');
      }
      ui.world = id;
      ui.source = state.activeWorldData;
      ui.data = data;
      if (!ui.family || !(data.families || []).some(row => row.id === ui.family)) {
        ui.family = data.families?.[0]?.id || null;
      }
      if (!ui.rules) {
        ui.rules = { allowed: [...(data.rules?.allowed || [])], forbidden: [...(data.rules?.forbidden || [])] };
      }
    }

    /* ---- markup ---- */

    /* A tongue CartoVox ships (world/shipped_tongues.py), such as Enochian:
       one button adds it, its whole dictionary and its own pronunciation. */
    function shippedButtons() {
      return (ui.data?.shipped || []).filter(row => !row.added).map(row =>
        `<button type="button" class="btn btn-ghost btn-sm" data-lexicon-shipped="${escapeHtml(row.id)}"${ui.busy ? ' disabled' : ''}
          title="${escapeHtml(t('Adds {tongue} to this world: {count} words with their meanings, sources and how to say them.', { tongue: row.name, count: row.roots }))}">${escapeHtml(t('Add {item}', { item: row.name }))}</button>`).join('');
    }

    async function addShipped(id) {
      const data = await change({ action: 'shipped', tongue: id }, (answer) => t(
        '{tongue} added: {count} words in the Lexicon. Give it to a realm to name places in it.',
        { tongue: answer.shipped?.label || id, count: answer.shipped?.roots ?? 0 }));
      // Its words name nothing yet, so show them all.
      if (data?.shipped?.family) { ui.family = data.shipped.family; ui.selected = null; ui.usedOnly = false; render(); }
    }

    /* A tongue of the author's own in the world that is open: the name, the
       languages it sounds like and a few words, as Create's tongue card asks
       for them, with names to look at before it is added. */
    function defineMarkup() {
      const tongue = ui.tongue;
      const text = (key, label, holder, max) => `<label><span data-i18n="${label}">${label}</span>
          <input type="text" data-lexicon-tongue="${key}" value="${escapeHtml(tongue[key])}" maxlength="${max}" spellcheck="false" autocomplete="off"
            placeholder="${holder}" data-i18n-attrs="placeholder"></label>`;
      return `<aside class="lexicon-detail" aria-label="${escapeHtml(t('Define a tongue'))}">
          <h3 data-i18n="Define a tongue">Define a tongue</h3>
          ${text('name', 'Tongue name', 'Name this tongue (Valoric, High Ashkani…)', 60)}
          ${text('notes', 'Sounds like', 'Describe it: French and Russian with a little Latin', 200)}
          ${text('samples', 'Sample words', 'Sample words you like (optional)', 240)}
          ${tongue.names.length ? `<p data-i18n-ignore>${tongue.names.map(row => `<span title="${escapeHtml(row.gloss || '')}">${escapeHtml(row.name)}</span>`).join(', ')}</p>` : ''}
          <div class="brief-actions">
            <button type="button" class="btn btn-primary btn-sm" data-lexicon-action="define-add"${ui.busy ? ' disabled' : ''} data-i18n="Add tongue">Add tongue</button>
            <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="define-preview"${ui.busy ? ' disabled' : ''} data-i18n="Show names">Show names</button>
            <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="cancel-add" data-i18n="Cancel">Cancel</button>
          </div>
          ${statusLine()}
        </aside>`;
    }

    function readTongue() {
      for (const key of ['name', 'notes', 'samples']) {
        ui.tongue[key] = host()?.querySelector?.(`[data-lexicon-tongue="${key}"]`)?.value ?? ui.tongue[key];
      }
      const { name, notes, samples } = ui.tongue;
      return { name: name.trim(), notes: notes.trim(), samples: samples.trim() };
    }

    async function previewTongue() {
      if (ui.busy) return;
      const tongue = readTongue();
      const draft = ui.tongue;
      try {
        const names = (await patch({ action: 'define', preview: true, tongue })).names || [];
        if (ui.tongue !== draft) return;
        draft.names = names;
        setStatus('');
      } catch (error) {
        if (ui.tongue !== draft) return;
        draft.names = [];
        setStatus(String(error?.message || error), true);
      }
      render();
      focusAction('define-preview');
    }

    async function defineTongue() {
      const tongue = readTongue();
      const data = await change({ action: 'define', tongue }, answer => t(
        '{tongue} added. Add words to it, allow it under Families this world names in, or give it to a realm or a place.',
        { tongue: answer.defined?.label || tongue.name }));
      if (data?.defined?.family) {
        ui.family = data.defined.family; ui.selected = null; ui.usedOnly = false; ui.adding = false; ui.tongue = null;
        ui.rules = { allowed: [...ui.data.rules.allowed], forbidden: [...ui.data.rules.forbidden] };
        render();
      }
    }

    function voiceButton(row, current = family()) {
      return globalThis.CartoVoxTongueVoice?.buttonHtml?.({
        text: row.form,
        tongue: current?.id || '',
        ipa: row.ipa || '',
        name: title(row.form),
      }) || '';
    }

    function rootRow(row) {
      const marks = flags(row).map(([kind, text]) =>
        `<span class="lexicon-flag is-${kind}">${escapeHtml(text)}</span>`).join('');
      const voice = voiceButton(row);
      return `<tr class="lexicon-row${row.key === ui.selected ? ' is-selected' : ''}" data-lexicon-row="${escapeHtml(row.key)}">
          <td class="lexicon-form"><button type="button" title="${escapeHtml(t('See which names use this root and edit its spelling.'))}" data-lexicon-select="${escapeHtml(row.key)}"
              aria-label="${escapeHtml(title(row.form))}, ${escapeHtml(row.meaning)}">${escapeHtml(title(row.form))}</button>${marks}</td>
          <td class="lexicon-said" data-i18n-ignore>${voice}${row.ipa ? `<span title="${escapeHtml(row.ipa)}">${escapeHtml(row.say || '')}</span>` : escapeHtml(row.say || '')}</td>
          <td class="lexicon-part">${PARTS[row.part] ? `<span data-i18n="${PARTS[row.part]}">${PARTS[row.part]}</span>` : escapeHtml(row.part || '')}</td>
          <td class="lexicon-meaning">${escapeHtml(row.meaning)}${row.notes ? `<span class="lexicon-row-note">${escapeHtml(row.notes)}</span>` : ''}${row.shipped?.cite ? `<span class="lexicon-row-note" data-i18n-ignore>${escapeHtml(row.shipped.cite)}</span>` : ''}</td>
          <td class="lexicon-role" data-label="${escapeHtml(t('Goes'))}">${escapeHtml(row.roles.map(role => (ROLE_SHORT[role] ? t(ROLE_SHORT[role]) : role)).join(' · '))}</td>
          <td class="lexicon-uses">${escapeHtml(usesLine(row.uses))}</td>
        </tr>`;
    }

    function detail() {
      const current = family();
      if (!current) return '';
      if (ui.adding && ui.tongue) return defineMarkup();
      if (ui.adding) {
        return `<aside class="lexicon-detail" aria-label="${escapeHtml(t('Add a root to {tongue}', { tongue: current.label }))}">
            <h3>${escapeHtml(t('A new root for {tongue}', { tongue: current.label }))}</h3>
            <p class="side-note">${escapeHtml(t('Every later name in {tongue} may use it; the names the world has keep theirs.', { tongue: current.label }))}</p>
            <label data-i18n="Root">Root <input type="text" data-lexicon-new="form" maxlength="${ui.data?.limits?.form || 48}" spellcheck="false" placeholder="e.g. vara" data-i18n-attrs="placeholder"></label>
            <label data-i18n="Meaning">Meaning <input type="text" data-lexicon-new="meaning" maxlength="${ui.data?.limits?.meaning || 240}" placeholder="e.g. river crossing" data-i18n-attrs="placeholder"></label>
            <label data-i18n="Where it goes">Where it goes <select data-lexicon-new="role">
              <option value="stem" data-i18n="Begins or ends a name">Begins or ends a name</option>
              <option value="prefix" data-i18n="Begins a name">Begins a name</option>
              <option value="suffix" data-i18n="Ends a name">Ends a name</option></select></label>
            <div class="brief-actions">
              <button type="button" class="btn btn-primary btn-sm" data-lexicon-action="add"${ui.busy ? ' disabled' : ''} data-i18n="Add root">Add root</button>
              <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="cancel-add" data-i18n="Cancel">Cancel</button>
            </div>
            ${statusLine()}
          </aside>`;
      }
      const row = selectedRoot();
      if (!row) {
        return `<aside class="lexicon-detail">
            <p class="side-note" data-keep-note data-i18n="Choose a root.">Choose a root.</p>
            ${statusLine()}
          </aside>`;
      }
      const locked = row.locked;
      const plan = ui.plan && ui.plan.root === row.key ? ui.plan : null;
      const applying = plan ? plan.renames.filter(item => item.status === 'ok').length : 0;
      const names = (row.uses || []).slice(0, 60).map(use =>
        `<li><button type="button" data-lexicon-open="${escapeHtml(use.id)}" title="${escapeHtml(t('Open {name}', { name: use.name }))}">${escapeHtml(use.name)}</button></li>`).join('');
      return `<aside class="lexicon-detail" aria-label="${escapeHtml(title(row.form))}">
          <h3>${escapeHtml(title(row.form))} ${voiceButton(row, current)}</h3>
          <p class="side-note">${escapeHtml(current.label)} · ${escapeHtml(row.roles.map(role => ui.data?.roles?.[role] || role).join('; '))}${row.tags?.length ? ` · ${escapeHtml(t('about {topics}', { topics: row.tags.join(', ') }))}` : ''}</p>
          ${row.notes ? `<p class="lexicon-notes"><strong>${escapeHtml(t('Notes'))}:</strong> ${escapeHtml(row.notes)}</p>` : ''}
          <div class="lexicon-inline">
            <label data-i18n="Meaning">Meaning <input type="text" data-lexicon-field="meaning" value="${escapeHtml(row.meaning)}"
              maxlength="${ui.data?.limits?.meaning || 240}"${locked ? ' disabled' : ''}></label>
            <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="meaning"${locked || ui.busy ? ' disabled' : ''} data-i18n="Save">Save</button>
          </div>
          ${row.reglossed && !row.added ? `<button type="button" class="text-btn" data-lexicon-action="restore"${locked ? ' disabled' : ''}>${escapeHtml(t('Restore “{meaning}”', { meaning: row.generated_meaning }))}</button>` : ''}
          <div class="lexicon-inline">
            <label data-i18n="Respell as">Respell as <input type="text" data-lexicon-field="form" value="${escapeHtml(plan ? plan.to : row.form)}"
              maxlength="${ui.data?.limits?.form || 48}" spellcheck="false"${locked ? ' disabled' : ''}></label>
            <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="preview"${locked || ui.busy ? ' disabled' : ''} data-i18n="Preview renames">Preview renames</button>
          </div>
          ${plan ? `<ul class="lexicon-preview" aria-label="Names that would change" data-i18n-attrs="aria-label">${plan.renames.map(item => item.status === 'ok'
            ? `<li><span>${escapeHtml(item.name)}</span><span aria-hidden="true">→</span><span class="lexicon-to">${escapeHtml(item.to)}</span></li>`
            : `<li class="is-held"><span>${escapeHtml(item.name)}</span><span>— ${escapeHtml(STATUS_WORDS[item.status] ? t(STATUS_WORDS[item.status]) : item.note)}</span></li>`).join('')
            || '<li class="is-held" data-i18n="No name uses it yet; only the dictionary changes.">No name uses it yet; only the dictionary changes.</li>'}</ul>
            <div class="brief-actions">
              <button type="button" class="btn btn-primary btn-sm" data-lexicon-action="respell"${ui.busy ? ' disabled' : ''}>${escapeHtml(!applying ? t('Respell the root')
                : applying === 1 ? t('Respell and rename 1 name') : t('Respell and rename {count} names', { count: applying }))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="cancel-preview" data-i18n="Cancel">Cancel</button>
            </div>` : ''}
          <div class="brief-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="${locked ? 'unlock' : 'lock'}"${ui.busy ? ' disabled' : ''}
              title="${escapeHtml(locked ? t('Let it be changed again') : t('Keep it in every dialect of the tongue on every rebuild, and stop it being changed here'))}">${escapeHtml(locked ? t('Unlock') : t('Lock'))}</button>
            ${row.added ? `<button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="remove"${locked || ui.busy ? ' disabled' : ''} data-i18n="Remove root">Remove root</button>` : ''}
          </div>
          <div><strong>${escapeHtml(!(row.uses || []).length ? t('not used yet') : row.uses.length === 1 ? t('1 name') : t('{count} names', { count: row.uses.length }))}</strong>
            ${names ? `<ul class="lexicon-names">${names}</ul>` : '<p class="side-note" data-i18n="No name in this world uses it yet.">No name in this world uses it yet.</p>'}
            ${(row.uses || []).length > 60 ? `<p class="side-note">${escapeHtml(t('and {count} more; search for them above.', { count: row.uses.length - 60 }))}</p>` : ''}
          </div>
          ${statusLine()}
        </aside>`;
    }

    function renameMarkup(current) {
      const pending = currentRename();
      // The last poll of a build comes before the app has put it away.
      const busy = ui.busy || (ui.building ?? state.isGenerating);
      const button = `<button type="button" class="btn btn-ghost btn-sm lexicon-rename-open" title="${escapeHtml(t('Preview new names based on the current roots. Names you chose or locked stay.'))}" data-lexicon-action="rename-preview"
          aria-expanded="${pending ? 'true' : 'false'}"${busy ? ' disabled' : ''} data-disabled-hint="${escapeHtml(t('Wait for the build to finish.'))}"
          data-i18n="Rename generated names with this tongue">Rename generated names with this tongue</button>`;
      if (!pending) {
        return `<section class="lexicon-rename" data-lexicon-rename>
            <div class="lexicon-rename-bar">
              <div><strong data-i18n="Rename generated names with this tongue">Rename generated names with this tongue</strong>
                <p class="side-note" data-i18n="Redraw every generated name in this tongue from its current roots. Names you chose or locked stay.">Redraw every generated name in this tongue from its current roots. Names you chose or locked stay.</p></div>
              ${button}
            </div>
          </section>`;
      }
      const plan = pending.plan || {};
      const rows = plan.rows || plan.renames || [];
      const groups = renameGroups(rows);
      const visible = rows.slice(0, ui.renameLimit);
      const visibleSet = new Set(visible);
      const visibleByKind = new Map();
      for (const group of groups) {
        const shown = group.rows.filter(row => visibleSet.has(row));
        if (shown.length) visibleByKind.set(group.kind, shown);
      }
      const okCount = (plan.counts || {}).ok || 0;
      const groupMarkup = groups.filter(group => visibleByKind.has(group.kind)).map(group => {
        const shown = visibleByKind.get(group.kind);
        const items = shown.map(row => {
          const oldName = String(row.old_name ?? row.name ?? '');
          const newName = row.new_name ?? row.to;
          const status = String(row.status || '');
          return `<li class="lexicon-rename-row is-${escapeHtml(status.replace(/[^a-z-]+/gi, '-'))}" data-lexicon-rename-row="${escapeHtml(row.id)}" data-lexicon-rename-status="${escapeHtml(status)}" data-lexicon-rename-kind="${escapeHtml(group.kind)}">
              <span class="lexicon-rename-old">${escapeHtml(oldName)}</span>
              <span class="lexicon-rename-arrow" aria-hidden="true">→</span>
              <span class="lexicon-rename-new">${escapeHtml(newName ?? '—')}</span>
              <span class="lexicon-rename-badge">${escapeHtml(renameStatusLabel(status))}</span>
            </li>`;
        }).join('');
        return `<section class="lexicon-rename-group" data-lexicon-rename-group="${escapeHtml(group.kind)}">
            <h4>${escapeHtml(renameKindLabel(group.kind))} <span class="lexicon-rename-count">(${group.rows.length})</span></h4>
            <ul class="lexicon-rename-list">${items}</ul>
          </section>`;
      }).join('');
      return `<section class="lexicon-rename" data-lexicon-rename>
          <div class="lexicon-rename-bar">
            <div><strong data-i18n="Rename generated names with this tongue">Rename generated names with this tongue</strong>
              <p class="side-note" data-i18n="Redraw every generated name in this tongue from its current roots. Names you chose or locked stay.">Redraw every generated name in this tongue from its current roots. Names you chose or locked stay.</p></div>
            ${button}
          </div>
          <section class="lexicon-rename-panel" data-lexicon-rename-panel aria-label="${escapeHtml(t('Rename generated names with this tongue'))}">
            <h3>${escapeHtml(current.label)}</h3>
            <p class="side-note lexicon-rename-summary" role="status" aria-live="polite">${escapeHtml(renameSummary(plan))}</p>
            <div class="lexicon-rename-groups">${groupMarkup || `<p class="side-note" data-i18n="No generated names use this tongue.">No generated names use this tongue.</p>`}</div>
            ${rows.length > ui.renameLimit ? `<p class="side-note" data-keep-note>${escapeHtml(t('Showing {shown} of {count}.', { shown: ui.renameLimit, count: rows.length }))} <button type="button" class="text-btn" data-lexicon-action="rename-show-more" data-i18n="Show more">Show more</button></p>` : ''}
            <div class="brief-actions lexicon-rename-actions">
              <button type="button" class="btn btn-primary btn-sm" title="${escapeHtml(t('Save the proposed changes to generated names.'))}" data-lexicon-action="rename-apply"${busy || !okCount ? ' disabled' : ''} data-i18n="Apply">Apply</button>
              <button type="button" class="btn btn-ghost btn-sm" title="${escapeHtml(t('Close the preview and keep all current names.'))}" data-lexicon-action="rename-cancel"${busy ? ' disabled' : ''} data-i18n="Cancel">Cancel</button>
            </div>
          </section>
        </section>`;
    }

    /* The tongue's given-name forms: what each form ends in, written over
       for a built-in tongue; a tongue the author made keeps its own on its
       World Brief card. */
    function importMarkup(current) {
      if (!ui.importing || !current) return '';
      const plan = ui.importPlan && ui.importPlan.family === current.id ? ui.importPlan : null;
      const counts = plan?.counts || {};
      const applying = (counts.add || 0) + (counts.update || 0);
      const previewRows = (plan?.rows || []).slice(0, ui.importPreviewLimit);
      return `<section class="lexicon-import" data-lexicon-import aria-label="${escapeHtml(t('Import dictionary into {tongue}', { tongue: current.label }))}">
          <h3>${escapeHtml(t('Import dictionary into {tongue}', { tongue: current.label }))}</h3>
          <p class="side-note" data-i18n="Import a CSV, TSV or JSON word list (headword, meaning, optional part of speech and notes), or a .txt file of word = meaning lines. Preview changes before applying.">Import a CSV, TSV or JSON word list (headword, meaning, optional part of speech and notes), or a .txt file of word = meaning lines. Preview changes before applying.</p>
          <div class="lexicon-import-controls">
            <label><span data-i18n="Word list file">Word list file</span>
              <input type="file" data-lexicon-import-file accept=".csv,.tsv,.tab,.json,.txt,text/csv,text/tab-separated-values,application/json">
              ${ui.importFilename ? `<span class="side-note lexicon-import-filename">${escapeHtml(ui.importFilename)}</span>` : ''}</label>
            <label><span data-i18n="Format">Format</span>
              <select data-lexicon-import-format aria-label="Word list format" data-i18n-attrs="aria-label">
                <option value="auto"${ui.importFormat === 'auto' ? ' selected' : ''} data-i18n="Auto-detect">Auto-detect</option>
                <option value="csv"${ui.importFormat === 'csv' ? ' selected' : ''}>CSV</option>
                <option value="tsv"${ui.importFormat === 'tsv' ? ' selected' : ''}>TSV</option>
                <option value="json"${ui.importFormat === 'json' ? ' selected' : ''}>JSON</option>
                <option value="kv"${ui.importFormat === 'kv' ? ' selected' : ''} data-i18n="Word = meaning (.txt)">Word = meaning (.txt)</option>
              </select></label>
            <label><span data-i18n="Duplicate headwords">Duplicate headwords</span>
              <select data-lexicon-import-duplicates aria-label="How to handle duplicate headwords" data-i18n-attrs="aria-label">
                <option value="update"${ui.importDuplicates === 'update' ? ' selected' : ''} data-i18n="Update existing">Update existing</option>
                <option value="merge"${ui.importDuplicates === 'merge' ? ' selected' : ''} data-i18n="Merge meanings">Merge meanings</option>
                <option value="skip"${ui.importDuplicates === 'skip' ? ' selected' : ''} data-i18n="Skip duplicates">Skip duplicates</option>
              </select></label>
          </div>
          <label class="lexicon-import-paste"><span data-i18n="Or paste word list">Or paste word list</span>
            <textarea class="lexicon-import-text" data-lexicon-import-text rows="5" spellcheck="false"
              placeholder="e.g. vara, river crossing, noun, river word" data-i18n-attrs="placeholder">${escapeHtml(ui.importText)}</textarea></label>
          <div class="brief-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="import-preview"${ui.busy ? ' disabled' : ''} data-i18n="Preview import">Preview import</button>
            <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="import-close" data-i18n="Close">Close</button>
          </div>
          ${plan ? `<div class="lexicon-import-preview" data-lexicon-import-preview>
              <div class="lexicon-import-summary">
                <strong>${escapeHtml(importSummaryLine(plan))}</strong>
                <span class="side-note">${escapeHtml(t('Format: {format}', { format: String(plan.format || '').toUpperCase() }))}</span>
                ${plan.ignored_other_tongues ? `<span class="side-note">${escapeHtml(t('{count} rows from other tongues ignored.', { count: plan.ignored_other_tongues }))}</span>` : ''}
              </div>
              <div class="lexicon-import-table-wrap">
                <table class="lexicon-import-table">
                  <thead><tr><th>#</th><th data-i18n="Headword">Headword</th><th data-i18n="Action">Action</th><th data-i18n="Details">Details</th></tr></thead>
                  <tbody>${previewRows.map(row => `<tr class="is-${escapeHtml(row.action)}" data-lexicon-import-row="${row.row_number}">
                      <td class="lexicon-import-num">${row.row_number}</td>
                      <td class="lexicon-import-headword">${escapeHtml(title(row.form || row.headword))}</td>
                      <td><span class="lexicon-import-badge is-${escapeHtml(row.action)}">${escapeHtml(importActionLabel(row.action))}</span></td>
                      <td class="lexicon-import-detail">${escapeHtml(importRowDetail(row))}</td>
                    </tr>`).join('')}</tbody>
                </table>
              </div>
              ${(plan.rows || []).length > ui.importPreviewLimit ? `<p class="side-note" data-keep-note>${escapeHtml(t('Showing {shown} of {count}.', { shown: ui.importPreviewLimit, count: plan.rows.length }))} <button type="button" class="text-btn" data-lexicon-action="import-show-more" data-i18n="Show more">Show more</button></p>` : ''}
              <div class="brief-actions">
                <button type="button" class="btn btn-primary btn-sm" data-lexicon-action="import-apply"${ui.busy || !applying ? ' disabled' : ''}>${escapeHtml(!applying
                  ? t('Nothing to apply')
                  : applying === 1 ? t('Apply 1 change') : t('Apply {count} changes', { count: applying }))}</button>
                <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="import-cancel" data-i18n="Cancel">Cancel</button>
              </div>
            </div>` : ''}
          ${statusLine()}
        </section>`;
    }

    function formsMarkup(current) {
      const given = current.given_forms;
      if (!given) return '';
      const forms = given.forms || {};
      const authored = Boolean(forms.authored);
      const none = forms.marks === false;
      if (!given.editable) {
        return `<details class="lexicon-forms" data-lexicon-forms${ui.formsOpen ? ' open' : ''}>
            <summary data-i18n="Given names by form">Given names by form</summary>
            <p class="side-note">${escapeHtml(none ? t('No distinction') : GIVEN_FORMS.map(([form, label]) =>
              `${t(label)}: ${endingsText(forms, form) || '—'}`).join(' · '))}</p>
            <p class="side-note" data-i18n="Write this tongue’s endings on its card in the World Brief.">Write this tongue’s endings on its card in the World Brief.</p>
          </details>`;
      }
      const shown = authored ? forms : {};
      return `<details class="lexicon-forms" data-lexicon-forms${ui.formsOpen || authored ? ' open' : ''}>
          <summary data-i18n="Given names by form">Given names by form</summary>
          <div class="lexicon-forms-grid">
            <label><span data-i18n="Forms">Forms</span>
              <select data-lexicon-forms-field="marks" aria-label="Given-name forms of this tongue" data-i18n-attrs="aria-label">
                <option value=""${none ? '' : ' selected'} data-i18n="Feminine, masculine and neutral">Feminine, masculine and neutral</option>
                <option value="none"${none ? ' selected' : ''} data-i18n="No distinction">No distinction</option>
              </select></label>
            ${GIVEN_FORMS.map(([form, label]) => `<label><span>${escapeHtml(t(label))}</span>
              <input type="text" data-lexicon-forms-field="${form}" value="${escapeHtml(endingsText(shown, form))}"
                placeholder="${escapeHtml(endingsText(given.own, form))}" maxlength="60" autocomplete="off" spellcheck="false"${none ? ' disabled' : ''}
                aria-label="${escapeHtml(t('{label} of this tongue', { label: t(label) }))}"></label>`).join('')}
          </div>
          <p class="side-note" data-keep-note data-i18n="Endings a given name takes in each form, from the tongue's own sounds; write your own to change them. Family and place names never take one.">Endings a given name takes in each form, from the tongue's own sounds; write your own to change them. Family and place names never take one.</p>
          <div class="brief-actions">
            <button type="button" class="btn btn-primary btn-sm" data-lexicon-action="forms-save"${ui.busy ? ' disabled' : ''} data-i18n="Save">Save</button>
            ${authored ? `<button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="forms-restore"${ui.busy ? ' disabled' : ''} data-i18n="Use the tongue’s own endings">Use the tongue’s own endings</button>` : ''}
          </div>
        </details>`;
    }

    function formsField(name) {
      return host()?.querySelector?.(`[data-lexicon-forms-field="${name}"]`)?.value ?? '';
    }

    function statusLine() {
      return `<p class="lexicon-status${ui.statusError ? ' is-error' : ''}" role="status" aria-live="polite">${escapeHtml(ui.status)}</p>`;
    }

    function rulesMarkup() {
      const rules = ui.data?.rules;
      if (!rules?.available) return '';
      const changed = JSON.stringify(ui.rules) !== JSON.stringify({ allowed: rules.allowed, forbidden: rules.forbidden });
      return `<details class="lexicon-rules" data-lexicon-rules${ui.rulesOpen ? ' open' : ''}>
          <summary data-i18n="Families this world names in">Families this world names in</summary>
          <p class="side-note" data-i18n="Generated names in a dropped family are renamed; names you chose stay.">Generated names in a dropped family are renamed; names you chose stay.</p>
          <div data-lexicon-family-rules></div>
          <div class="brief-actions">
            <button type="button" class="btn btn-primary btn-sm" data-lexicon-action="rules-apply"${changed && !ui.busy ? '' : ' disabled'} data-i18n="Rename the world">Rename the world</button>
            <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="rules-reset"${changed ? '' : ' disabled'} data-i18n="Undo">Undo</button>
          </div>
          <p class="side-note" data-lexicon-price>${escapeHtml(changed ? priceText(ui.rulesPrice) : '')}</p>
        </details>`;
    }

    function render(sent = []) {
      const target = host();
      if (!target) return;
      if (!worldId()) {
        target.innerHTML = '<div class="empty-state"><p data-i18n="Open a world to read its tongues.">Open a world to read its tongues.</p></div>';
        return;
      }
      if (!ui.data || ui.world !== worldId() || ui.source !== state.activeWorldData) {
        const readable = ui.data && ui.world === worldId();
        // A read that failed is said once; Try again asks for it.
        if (ui.failed && ui.failed.source === state.activeWorldData) {
          if (!readable) {
            target.innerHTML = `<div class="empty-state" data-lexicon><p>${escapeHtml(ui.error)}</p>
              <button type="button" class="btn btn-ghost btn-sm" data-lexicon-action="reload" data-i18n="Try again">Try again</button></div>`;
            return;
          }
        } else {
          if (!readable) {
            target.innerHTML = '<div class="lexicon"><h1 data-i18n="Lexicon">Lexicon</h1><p class="side-note" data-i18n="Reading the tongues…">Reading the tongues…</p></div>';
          }
          if (!ui.loading) load().then(() => { if (state.activeCodexView === 'lexicon') render(); });
          if (!readable) return;
        }
      }
      const families = ui.data.families || [];
      if (!families.length) {
        target.innerHTML = `<div class="lexicon" data-lexicon><h1 data-i18n="Lexicon">Lexicon</h1>${rulesMarkup()}
          <p class="side-note" data-i18n="This world has no named places yet, so no tongue to read.">This world has no named places yet, so no tongue to read.</p>
          <span class="lexicon-actions">${shippedButtons()}</span></div>`;
        ui.studioPending = false;
        mountRules();
        return;
      }
      if (ui.studioPending) {
        // Only a tongue the world speaks has a studio: the one shown, or the first.
        const spoken = families.find(row => row.id === ui.family && row.dossier) || families.find(row => row.dossier);
        if (spoken) ui.family = spoken.id;
      }
      const current = family();
      const rows = filterRoots(current.roots, { query: ui.query, usedOnly: ui.usedOnly });
      const kept = typedFields(sent);
      const exportHelp = escapeHtml(t('Download the roots of all tongues in this world.'));
      // A button held while a change saves said "Complete the required
      // information before saving." (fresh-eyes walk, Delta V16).
      target.innerHTML = `
        <div class="lexicon" data-lexicon data-disabled-hint="${escapeHtml(t('Wait for the current operation.'))}">
          <h1 data-i18n="Lexicon">Lexicon</h1>
          <p class="lexicon-intro" data-hint data-i18n="Every name is built from roots; respell a root and its names follow.">Every name is built from roots; respell a root and its names follow.</p>
          ${rulesMarkup()}
          <div class="lexicon-bar">
            <label><span data-i18n="Tongue">Tongue</span><select title="${escapeHtml(t('Choose the language whose roots you want to explore.'))}" data-lexicon-family aria-label="Tongue" data-i18n-attrs="aria-label">${families.map(row =>
              `<option value="${escapeHtml(row.id)}"${row.id === current.id ? ' selected' : ''}>${escapeHtml(row.label)} (${escapeHtml(t('{used} of {count} roots in use', { used: row.counts.used, count: row.counts.roots }))})</option>`).join('')}</select></label>
            <label><span data-i18n="Find">Find</span><input type="search" data-lexicon-search value="${escapeHtml(ui.query)}"
              placeholder="a root, a meaning or a name" spellcheck="false" aria-label="Find a root, meaning or name" data-i18n-attrs="placeholder aria-label"></label>
            <label><input type="checkbox" title="${escapeHtml(t('Hide roots that no name uses yet.'))}" data-lexicon-used${ui.usedOnly ? ' checked' : ''}> <span data-i18n="Only roots in use">Only roots in use</span></label>
            <span class="lexicon-actions">
              <button type="button" class="btn btn-ghost btn-sm" title="${escapeHtml(t('Enter a word and its meaning for this tongue.'))}" data-lexicon-action="new" data-i18n="Add a root">Add a root</button>
              <button type="button" class="btn btn-ghost btn-sm" title="${escapeHtml(t('Preview a word list before adding it to this tongue.'))}" data-lexicon-action="import-open" aria-expanded="${ui.importing ? 'true' : 'false'}" data-i18n="Import dictionary">Import dictionary</button>
              <button type="button" class="btn btn-ghost btn-sm" title="${escapeHtml(t('Add a language and define how its names should sound.'))}" data-lexicon-action="define" data-i18n="Define a tongue">Define a tongue</button>
              ${shippedButtons()}
              <button type="button" class="btn btn-ghost btn-sm" title="${exportHelp}" data-lexicon-export="csv" data-i18n="Export CSV">Export CSV</button>
              <button type="button" class="btn btn-ghost btn-sm" title="${exportHelp}" data-lexicon-export="tsv" data-i18n="Export TSV">Export TSV</button>
              <button type="button" class="btn btn-ghost btn-sm" title="${exportHelp}" data-lexicon-export="json" data-i18n="Export JSON">Export JSON</button>
              <button type="button" class="btn btn-ghost btn-sm" title="${exportHelp}" data-lexicon-export="md" data-i18n="Export Markdown">Export Markdown</button>
              <button type="button" class="btn btn-ghost btn-sm" data-lexicon-export="dictionary" title="Every root in alphabetical order with how it is said, its part of speech and its meaning, then an index by meaning and a phrasebook for the table" data-i18n-attrs="title" data-i18n="Export dictionary">Export dictionary</button>
            </span>
          </div>
          <div class="lexicon-tongue-head">
            <h2>${escapeHtml(current.label)}</h2>
            <span class="side-note">${escapeHtml(current.blurb)}</span>
            ${current.dossier ? `<button type="button" class="text-btn" data-lexicon-open="${escapeHtml(current.dossier)}" data-i18n="The tongue’s page">The tongue’s page</button>
            <button type="button" class="btn btn-ghost btn-sm" data-tongue-studio="${escapeHtml(current.id)}" data-tongue-studio-world="${escapeHtml(worldId())}" data-tongue-studio-label="${escapeHtml(current.label)}" data-i18n="Font, signs and grammar">Font, signs and grammar</button>` : ''}
            <span class="side-note">${escapeHtml(t('{names} names · {used} roots in use', { names: current.counts.names, used: current.counts.used }))}${current.counts.changed ? ` · ${escapeHtml(t('{count} changed by you', { count: current.counts.changed }))}` : ''}</span>
          </div>
          ${renameMarkup(current)}
          ${importMarkup(current)}
          ${formsMarkup(current)}
          <div class="lexicon-layout">
            <div>
              <table class="lexicon-table">
                <thead><tr><th data-i18n="Root">Root</th><th data-i18n="Said">Said</th><th data-i18n="Part">Part</th><th data-i18n="Meaning">Meaning</th><th data-i18n="Goes">Goes</th><th data-i18n="Names built on it">Names built on it</th></tr></thead>
                <tbody>${rows.slice(0, ui.visibleLimit).map(rootRow).join('')}</tbody>
              </table>
              ${rows.length ? '' : '<p class="side-note" data-keep-note data-i18n="Nothing matches that.">Nothing matches that.</p>'}
              ${rows.length > ui.visibleLimit ? `<p class="side-note" data-keep-note>${escapeHtml(t('Showing {shown} of {count}.', { shown: ui.visibleLimit, count: rows.length }))} <button type="button" class="text-btn" data-lexicon-action="show-more" data-i18n="Show more">Show more</button></p>` : ''}
            </div>
            ${detail()}
          </div>
        </div>`;
      painted = formOf();
      putBack(kept);
      mountRules();
      watchBar();
      if (ui.studioPending) {
        ui.studioPending = false;
        if (current.dossier) globalThis.AtlasTongueStudio?.open?.({ worldId: worldId(), tongue: current.id, label: current.label });
      }
    }

    function mountRules() {
      const slot = host()?.querySelector?.('[data-lexicon-family-rules]');
      if (!slot || !FamilyRules || !ui.data?.rules) return;
      rulesControl = FamilyRules.create({
        host: slot, name: 'lexicon',
        read: () => ({ families: ui.data.rules.catalog.map(row => ({ id: row.id, label: row.label, custom: row.custom,
                         ...(row.optional ? { optional: true } : {}) })),
                       allowed: ui.rules.allowed, forbidden: ui.rules.forbidden }),
        write: (next) => { ui.rules = next; ui.rulesOpen = true; refreshRulesPrice(); render(); },
      });
      rulesControl.init();
      rulesControl.render();
    }

    /* ---- requests ---- */

    async function patch(body, id = worldId()) {
      const response = await request(`/api/worlds/${encodeURIComponent(id)}/lexicon`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ family: family()?.id, ...body }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || t('the lexicon was not changed'));
      return data;
    }

    async function change(body, done, sent = []) {
      if (ui.busy) return null;
      const task = start();
      let saved = [];
      render();
      try {
        const data = await patch(body, task.id);
        if (!task.current()) return null;
        if (data.lexicon) { ui.data = data.lexicon; }
        setStatus(done(data));
        saved = sent;
        return data;
      } catch (error) {
        if (task.current()) setStatus(String(error?.message || error), true);
        return null;
      } finally {
        if (finish(task)) render(saved);
      }
    }

    function field(name) {
      return host()?.querySelector?.(`[data-lexicon-field="${name}"]`)?.value ?? '';
    }

    function newField(name) {
      return host()?.querySelector?.(`[data-lexicon-new="${name}"]`)?.value ?? '';
    }

    async function previewImport() {
      const current = family();
      if (!current || ui.busy) return;
      const box = host()?.querySelector?.('[data-lexicon-import-text]');
      if (box) ui.importText = String(box.value ?? '');
      const task = start();
      setStatus('');
      render();
      try {
        const data = await patch({
          action: 'import',
          preview: true,
          text: ui.importText,
          format: ui.importFormat,
          filename: ui.importFilename,
          on_duplicate: ui.importDuplicates,
        }, task.id);
        if (!task.current()) return;
        ui.importPlan = data.plan;
        ui.importPreviewLimit = IMPORT_PREVIEW_LIMIT;
        setStatus(importSummaryLine(data.plan));
      } catch (error) {
        if (!task.current()) return;
        ui.importPlan = null;
        setStatus(String(error?.message || error), true);
      } finally {
        if (finish(task)) render();
      }
    }

    async function applyImport() {
      const plan = ui.importPlan;
      const current = family();
      if (!plan || !current || ui.busy) return;
      const data = await change({
        action: 'import',
        text: ui.importText,
        format: ui.importFormat,
        filename: ui.importFilename,
        on_duplicate: ui.importDuplicates,
      }, result => {
        const applied = result.imported?.applied || {};
        ui.importing = false;
        ui.importPlan = null;
        ui.importText = '';
        ui.importFilename = '';
        if (applied.add) ui.usedOnly = false;
        return t('Imported into {tongue}: {add} added, {update} updated, {skip} skipped.', {
          tongue: current.label,
          add: applied.add || 0,
          update: applied.update || 0,
          skip: applied.skip || 0,
        });
      });
      if (!data) return;
      const applied = data.imported?.applied || {};
      announce('completed', t('Dictionary imported into {tongue}', { tongue: current.label }),
        t('{add} added, {update} updated, {skip} skipped.', {
          add: applied.add || 0,
          update: applied.update || 0,
          skip: applied.skip || 0,
        }));
    }

    function renameError(data, fallback) {
      return new Error(globalThis.AtlasInterfaceLanguage?.say?.(data?.i18n?.error, data?.error)
        || data?.error || t(fallback));
    }

    async function previewRename() {
      const current = family();
      const id = worldId();
      if (!id || !current || ui.busy) return;
      if (buildRunning()) { setStatus(t('Wait for the build to finish.'), true); render(); return; }
      const task = start();
      render();
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(id)}/lexicon/rename/preview`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ family: current.id }),
        });
        const data = await response.json();
        if (!task.current()) return;
        if (!response.ok) throw renameError(data, 'the lexicon was not changed');
        ui.rename = { family: current.id, plan: data.plan, token: data.plan_token || data.plan?.plan_token };
        ui.renameLimit = RENAME_PAGE;
        setStatus(renameSummary(data.plan));
      } catch (error) {
        if (!task.current()) return;
        ui.rename = null;
        setStatus(String(error?.message || error), true);
      } finally {
        if (finish(task)) {
          render();
          focusAction('rename-preview');
        }
      }
    }

    async function applyRename() {
      const current = family();
      const pending = currentRename();
      if (!current || !pending || ui.busy) return;
      if (buildRunning()) { setStatus(t('Wait for the build to finish.'), true); render(); return; }
      const applying = ((pending.plan?.rows || pending.plan?.renames || [])
        .filter(row => row.status === 'ok')).length;
      if (!applying) return;
      const task = start();
      render();
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(task.id)}/lexicon/rename/apply`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ family: current.id, plan_token: pending.token }),
        });
        const data = await response.json();
        if (!task.current()) return null;
        if (!response.ok) throw renameError(data, 'the lexicon was not changed');
        if (data.lexicon) { ui.data = data.lexicon; }
        const count = Number(data.renamed ?? applying);
        ui.rename = null;
        ui.renameLimit = RENAME_PAGE;
        ui.selected = null;
        const renamedLine = count === 1 ? t('Renamed 1 name') : t('Renamed {count} names', { count });
        setStatus(renamedLine);
        announce('completed', renamedLine,
          t('The names and their dossiers are updated; saved atlas labels refresh automatically.'));
        await context.refreshWorldData?.();
        return data;
      } catch (error) {
        if (task.current()) setStatus(String(error?.message || error), true);
        return null;
      } finally {
        if (finish(task)) {
          render();
          focusAction('rename-preview');
        }
      }
    }

    async function preview() {
      const row = selectedRoot();
      if (!row || ui.busy) return;
      // Read what was typed before the busy repaint replaces the box.
      const form = field('form');
      const task = start();
      let sent = [];
      render();
      try {
        const data = await patch({ action: 'respell', preview: true, root: row.key, form }, task.id);
        if (!task.current()) return;
        sent = ['form'];
        ui.plan = data.plan;
        const counts = data.plan.counts || {};
        const renamed = counts.ok || 0, left = data.plan.renames.length - renamed;
        setStatus(left > 0
          ? t(renamed === 1 ? '1 name would be renamed; {left} left as they are.' : '{count} names would be renamed; {left} left as they are.', { count: renamed, left })
          : t(renamed === 1 ? '1 name would be renamed.' : '{count} names would be renamed.', { count: renamed }));
      } catch (error) {
        if (!task.current()) return;
        ui.plan = null;
        setStatus(String(error?.message || error), true);
      } finally {
        if (finish(task)) render(sent);
      }
    }

    async function respell() {
      const plan = ui.plan;
      if (!plan) return;
      const data = await change({ action: 'respell', root: plan.root, form: plan.to }, result =>
        (result.renamed === 1 ? t('{from} is spelled {to} now; 1 name renamed.', { from: title(plan.from), to: title(plan.to) })
          : t('{from} is spelled {to} now; {count} names renamed.', { from: title(plan.from), to: title(plan.to), count: result.renamed })), ['form']);
      if (!data) return;
      ui.plan = null;
      ui.selected = plan.root;
      announce('completed', t('{from} respelled {to}', { from: title(plan.from), to: title(plan.to) }),
        data.renamed === 1 ? t('1 name renamed and locked; saved atlas labels refresh automatically.')
          : t('{count} names renamed and locked; saved atlas labels refresh automatically.', { count: data.renamed }));
      await context.refreshWorldData?.();
    }

    async function refreshRulesPrice() {
      const id = worldId();
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(id)}/naming-families`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ preview: true, ...ui.rules }),
        });
        const data = await response.json();
        if (worldId() !== id) return;
        ui.rulesPrice = response.ok ? data.price : null;
      } catch (_error) {
        if (worldId() !== id) return;
        ui.rulesPrice = null;
      }
      const note = host()?.querySelector?.('[data-lexicon-price]');
      if (note) note.textContent = priceText(ui.rulesPrice);
    }

    async function applyRules() {
      const id = worldId();
      if (!id || ui.busy) return;
      const task = start();
      setStatus(t('Starting the rebuild of the names…'));
      render();
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(id)}/naming-families`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(ui.rules),
        });
        const data = await response.json();
        if (!task.current()) return;
        if (!response.ok) throw new Error(data.error || t('the rebuild could not start'));
        ui.data.rules = { ...ui.data.rules, allowed: [...data.allowed], forbidden: [...data.forbidden] };
        setStatus(`${data.label}. ${priceText(data.price)}`);
        announce('loading', data.label, priceText(data.price));
        context.followJob?.();
      } catch (error) {
        if (task.current()) setStatus(String(error?.message || error), true);
      } finally {
        if (finish(task)) render();
      }
    }

    /* ---- events ---- */

    function onClick(event) {
      if (!event.target?.closest?.('[data-lexicon]') && !event.target?.closest?.('[data-lexicon-rules]')) return;
      const open = event.target.closest('[data-lexicon-open]');
      if (open) { context.openGazetteer?.(open.dataset.lexiconOpen); return; }
      const exported = event.target.closest('[data-lexicon-export]');
      if (exported) {
        const format = ['tsv', 'json', 'md', 'dictionary'].includes(exported.dataset.lexiconExport)
          ? exported.dataset.lexiconExport : 'csv';
        openExternal(`/api/worlds/${encodeURIComponent(worldId())}/export/lexicon?format=${format}`, '_blank');
        return;
      }
      const pick = event.target.closest('[data-lexicon-select]')
        || (event.target.closest('[data-lexicon-row]') && !event.target.closest('button, a, input'))
          && event.target.closest('[data-lexicon-row]');
      if (pick) {
        const key = pick.dataset.lexiconSelect || pick.dataset.lexiconRow;
        ui.selected = key; ui.adding = false; ui.plan = null; setStatus('');
        render();
        host()?.querySelector?.(`[data-lexicon-select="${key}"]`)?.focus?.();
        return;
      }
      const shipped = event.target.closest('[data-lexicon-shipped]');
      if (shipped) { addShipped(shipped.dataset.lexiconShipped); return; }
      const button = event.target.closest('[data-lexicon-action]');
      if (!button) return;
      const action = button.dataset.lexiconAction;
      const row = selectedRoot();
      if (action === 'reload') { ui.failed = null; render(); return; }
      if (action === 'define') {
        ui.adding = true; ui.tongue = { name: '', notes: '', samples: '', names: [] };
        ui.importing = false; ui.selected = null; ui.plan = null; setStatus(''); render();
        host()?.querySelector?.('[data-lexicon-tongue="name"]')?.focus?.();
        return;
      }
      if (action === 'define-preview') { previewTongue(); return; }
      if (action === 'define-add') { defineTongue(); return; }
      if (action === 'new') { ui.tongue = null; ui.adding = true; ui.importing = false; ui.selected = null; ui.plan = null; setStatus(''); render(); return; }
      if (action === 'import-open') { ui.importing = !ui.importing; if (ui.importing) { ui.adding = false; setStatus(''); } render(); return; }
      if (action === 'import-close') { ui.importing = false; ui.importPlan = null; setStatus(''); render(); return; }
      if (action === 'import-cancel') { ui.importPlan = null; setStatus(''); render(); return; }
      if (action === 'import-preview') { previewImport(); return; }
      if (action === 'import-apply') { applyImport(); return; }
      if (action === 'show-more') { ui.visibleLimit += 500; render(); return; }
      if (action === 'import-show-more') { ui.importPreviewLimit += 500; render(); return; }
      if (action === 'rename-preview') { previewRename(); return; }
      if (action === 'rename-apply') { applyRename(); return; }
      if (action === 'rename-cancel') {
        ui.rename = null; ui.renameLimit = RENAME_PAGE; setStatus(''); render(); focusAction('rename-preview'); return;
      }
      if (action === 'rename-show-more') {
        ui.renameLimit += RENAME_PAGE; render(); focusAction('rename-show-more'); return;
      }
      if (action === 'cancel-add') { ui.adding = false; render(); return; }
      if (action === 'cancel-preview') { ui.plan = null; setStatus(''); render(); return; }
      if (action === 'preview') { preview(); return; }
      if (action === 'respell') { respell(); return; }
      if (action === 'rules-apply') { applyRules(); return; }
      if (action === 'forms-save' || action === 'forms-restore') {
        const forms = action === 'forms-restore' ? null : formsBody(formsField('marks') === 'none', Object.fromEntries(
          GIVEN_FORMS.map(([form]) => [form, formsField(form)])));
        const tongue = family()?.label;
        ui.formsOpen = true;
        change({ action: 'forms', forms }, () => (forms
          ? t('{tongue} gives its given names these endings now.', { tongue })
          : t('{tongue} gives its own endings again.', { tongue })), ['data-lexicon-forms-field']);
        return;
      }
      if (action === 'rules-reset') {
        ui.rules = { allowed: [...ui.data.rules.allowed], forbidden: [...ui.data.rules.forbidden] };
        render();
        return;
      }
      if (action === 'add') {
        const form = newField('form');
        change({ action: 'add', form, meaning: newField('meaning'), role: newField('role') }, result => {
          ui.adding = false;
          ui.selected = result.change?.root || null;
          ui.usedOnly = false;
          return t('{root} added to {tongue}; later names may use it.', { root: title(result.change?.root), tongue: family()?.label });
        });
        return;
      }
      if (!row) return;
      if (action === 'meaning') {
        /* Read before the busy render redraws the field with the old meaning. */
        const meaning = field('meaning');
        change({ action: 'meaning', root: row.key, meaning },
          () => {
            const values = { root: title(row.form), meaning: meaning || row.meaning, count: (row.uses || []).length };
            /* The names built on it follow (naming.apply_name_meanings). */
            if (values.count === 1) return t('{root} means “{meaning}” now, and so does the name built on it.', values);
            return values.count
              ? t('{root} means “{meaning}” now, and so do the {count} names built on it.', values)
              : t('{root} means “{meaning}” now.', values);
          }, ['meaning']);
      } else if (action === 'restore') {
        change({ action: 'restore', root: row.key }, () => t('{root} means what the tongue first said again.', { root: title(row.form) }), ['meaning']);
      } else if (action === 'lock' || action === 'unlock') {
        change({ action, root: row.key }, () => (action === 'lock'
          ? t('{root} is locked: every rebuild keeps it in every dialect of the tongue.', { root: title(row.form) })
          : t('{root} can be changed again.', { root: title(row.form) })));
      } else if (action === 'remove') {
        const name = title(row.form);
        askRemove(name).then(ok => {
          if (!ok) return;
          change({ action: 'remove', root: row.key }, () => { ui.selected = null; return t('{root} removed from the tongue.', { root: name }); });
        });
      }
    }

    function onInput(event) {
      const importBox = event.target?.closest?.('[data-lexicon-import-text]');
      if (importBox) {
        ui.importText = String(importBox.value || '');
        if (ui.importPlan) {
          const start = importBox.selectionStart;
          const end = importBox.selectionEnd;
          ui.importPlan = null;
          render();
          const again = host()?.querySelector?.('[data-lexicon-import-text]');
          if (again) { again.focus(); again.setSelectionRange?.(start, end); }
        }
        return;
      }
      const search = event.target?.closest?.('[data-lexicon-search]');
      if (!search) return;
      ui.query = String(search.value || '');
      ui.visibleLimit = VISIBLE_LIMIT;
      render();
      const again = host()?.querySelector?.('[data-lexicon-search]');
      if (again) { again.focus(); again.setSelectionRange?.(again.value.length, again.value.length); }
    }

    function onChange(event) {
      const select = event.target?.closest?.('[data-lexicon-family]');
      if (select) { ui.family = select.value; ui.selected = null; ui.plan = null; ui.importPlan = null; ui.rename = null; ui.renameLimit = RENAME_PAGE; ui.adding = false; ui.visibleLimit = VISIBLE_LIMIT; setStatus(''); render(); return; }
      const fileInput = event.target?.closest?.('[data-lexicon-import-file]');
      if (fileInput) {
        const file = fileInput.files?.[0];
        if (!file) return;
        ui.importFilename = String(file.name || '');
        Promise.resolve(file.text()).then(text => {
          ui.importText = String(text || '');
          ui.importPlan = null;
          render();
          previewImport();
        }).catch(error => {
          setStatus(String(error?.message || error), true);
          render();
        });
        return;
      }
      const importFmt = event.target?.closest?.('[data-lexicon-import-format]');
      if (importFmt) {
        ui.importFormat = importFmt.value;
        if (ui.importPlan && ui.importText.trim()) { previewImport(); }
        else { ui.importPlan = null; render(); }
        return;
      }
      const importDup = event.target?.closest?.('[data-lexicon-import-duplicates]');
      if (importDup) {
        ui.importDuplicates = importDup.value;
        if (ui.importPlan && ui.importText.trim()) { previewImport(); }
        else { ui.importPlan = null; render(); }
        return;
      }
      const marks = event.target?.closest?.('[data-lexicon-forms-field="marks"]');
      if (marks) {
        // No distinction leaves the endings nothing to say.
        syncFormsFields();
        return;
      }
      const used = event.target?.closest?.('[data-lexicon-used]');
      if (used) { ui.usedOnly = Boolean(used.checked); ui.visibleLimit = VISIBLE_LIMIT; render(); }
    }

    function onToggle(event) {
      if (event.target?.matches?.('[data-lexicon-rules]')) ui.rulesOpen = event.target.open;
      if (event.target?.matches?.('[data-lexicon-forms]')) ui.formsOpen = event.target.open;
    }

    function listen(target, type, handler, options) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler, options);
      listeners.push({ target, type, handler, options });
    }

    function init() {
      if (initialized) return controller;
      const target = host();
      if (!target) return controller;
      initialized = true;
      listen(target, 'click', onClick);
      listen(target, 'input', onInput);
      listen(target, 'change', onChange);
      listen(target, 'toggle', onToggle, true);
      listen(doc, 'cartovox:build-status', onBuildStatus);
      return controller;
    }

    function dispose() {
      for (const entry of listeners.splice(0)) {
        entry.target.removeEventListener?.(entry.type, entry.handler, entry.options);
      }
      initialized = false;
    }

    const controller = Object.freeze({
      init, dispose, render, load, adopt,
      select: (key) => { ui.selected = key; render(); },
      openStudio: () => { ui.studioPending = true; },
      state: () => ({ ...ui }),
    });
    return controller;
  }

  return {
    create, filterRoots, flags, usesLine, priceText, title, endingsText, formsBody,
    partLabel, importActionLabel, importRowDetail, importSummaryLine,
    renameKindLabel, renameStatusLabel, renameGroups, renameSummary,
    VISIBLE_LIMIT, IMPORT_PREVIEW_LIMIT, RENAME_PAGE,
  };
}));

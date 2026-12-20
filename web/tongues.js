/* CartoVox tongues: the language families an author defines.

   A tongue lives in the World Brief (naming.tongues), so it is saved,
   exported and imported with the sheet and travels with the world. Each
   card blends real-language flavours by weight, takes a few words the
   author likes, and shows a live preview of names the engine would build.
   The realm roster lists every tongue beside the installed families, so a
   realm on it can speak one. */
(function attachAtlasTongues(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTongues = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function tonguesModule() {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const MAX_TONGUES = 8;
  const MAX_WEIGHT = 3;
  const PREVIEW_DELAY_MS = 420;
  const LEVELS = Object.freeze(['off', 'a little', 'some', 'mostly']);

  /* Weight cycles 0 → 1 → 2 → 3 → 0 with each press of a flavour chip. */
  function nextWeight(current) {
    const value = Number(current) || 0;
    return value >= MAX_WEIGHT ? 0 : Math.min(MAX_WEIGHT, Math.floor(value) + 1);
  }

  function slug(value) {
    return String(value || '').trim().toLowerCase()
      .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40);
  }

  /* Which flavours a sentence names, first named leading. */
  function flavoursFromText(text, aliases) {
    const lowered = ` ${String(text || '').toLowerCase().replace(/[^a-z\s-]+/g, ' ')} `;
    const positions = {};
    Object.keys(aliases || {}).forEach((alias) => {
      const flavour = aliases[alias];
      const pattern = new RegExp(`\\b${alias.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`);
      const match = pattern.exec(lowered);
      if (match && (!(flavour in positions) || match.index < positions[flavour])) positions[flavour] = match.index;
    });
    const found = {};
    Object.keys(positions).sort((a, b) => positions[a] - positions[b])
      .forEach((flavour, index) => { found[flavour] = index === 0 ? 2 : 1; });
    return found;
  }

  function samplesFromText(text) {
    return String(text || '').split(/[,\n;]+/)
      .map(item => item.replace(/[^A-Za-z'\-]+/g, '').replace(/^['-]+|['-]+$/g, ''))
      .filter(item => item.length >= 2 && item.length <= 16)
      .slice(0, 24);
  }

  /* A tongue's own sounds (world/tongue_sounds.py). The server stores
     letters as lists and extra groups as { N: [...] }; the card edits them
     as text, which is also what the server accepts. */
  const ROOT_CHOICES = Object.freeze([['1-1', '1'], ['1-2', '1 or 2'], ['2-2', '2'],
    ['1-3', '1 to 3'], ['2-3', '2 or 3']]);
  const STRESS_CHOICES = Object.freeze([['', 'As the flavours have it'],
    ['initial', 'First syllable'], ['second', 'Second syllable'], ['penultimate', 'Second to last'],
    ['antepenultimate', 'Third to last'], ['final', 'Last syllable'],
    ['weight', 'Weight-sensitive (Latin)'], ['free', 'Free (each word its own)']]);
  /* One plain line per stress rule (world/names.py stress_index), shown
     under the choice with a word from the tongue's own preview. */
  const STRESS_LINES = Object.freeze({
    initial: 'Stress falls on the first syllable.',
    second: 'Stress falls on the second syllable.',
    penultimate: 'Stress falls on the second-to-last syllable.',
    antepenultimate: 'Stress falls on the third-to-last syllable; a two-syllable word stresses its first.',
    final: 'Stress falls on the last syllable.',
    weight: 'The second-to-last syllable when it is heavy (a long vowel or a closing consonant), otherwise the third-to-last.',
    free: 'Each word has a stress of its own, the same wherever the word appears.',
  });
  /* The sound chart: common letters by how they are made, each a button
     that puts the letter in (or takes it out of) the consonants or vowels.
     Typing stays the way to add anything the chart does not hold. */
  const SOUND_CHART = Object.freeze([
    ['Stops', 'consonants', ['p', 'b', 't', 'd', 'k', 'g', 'q']],
    ['Hissing and rushing sounds', 'consonants', ['f', 'v', 's', 'z', 'sh', 'zh', 'th', 'dh', 'h', 'kh', 'gh']],
    ['Humming and flowing sounds', 'consonants', ['m', 'n', 'ng', 'l', 'r', 'w', 'y']],
    ['Paired sounds', 'consonants', ['ch', 'j', 'ts', 'tr', 'st', 'kr', 'pl']],
    ['Vowels', 'vowels', ['a', 'e', 'i', 'o', 'u', 'y', 'aa', 'ee', 'oo', 'ai', 'au', 'ei', 'oi']],
  ]);

  /* A sound field (as text) with a letter put in or taken out, the rest of
     what was typed kept in its order. */
  function toggleLetter(text, letter) {
    const units = String(text || '').split(/[\s,;/]+/).filter(Boolean);
    const at = units.indexOf(letter);
    if (at >= 0) units.splice(at, 1); else units.push(letter);
    return units.join(' ');
  }

  function hasLetter(text, letter) {
    return String(text || '').split(/[\s,;/]+/).includes(letter);
  }

  /* The tongue's sound rules (world/tongue_sounds.rules) and how each of its
     letters is said, from its last preview. */
  function soundNotes(family, escapeHtml = value => String(value)) {
    const rules = Array.isArray(family?.rules) ? family.rules : [];
    const guide = Array.isArray(family?.guide) ? family.guide : [];
    if (!rules.length && !guide.length) return '';
    const ruleList = rules.length ? `<ul class="tongue-rules">${rules.map(row =>
      `<li>${escapeHtml(t(row.text, row.values || {}))}</li>`).join('')}</ul>` : '';
    const letters = guide.length ? `<div class="tongue-guide" role="list" aria-label="${escapeHtml(t('How each letter is said'))}">${
      guide.map(row => `<span class="tongue-guide-letter${row.vowel ? ' is-vowel' : ''}" role="listitem"><b data-i18n-ignore>${escapeHtml(row.letter)}</b><span class="tongue-guide-ipa" data-i18n-ignore>/${escapeHtml(row.ipa)}/</span>${
        row.as_in ? `<small>${escapeHtml(t('as in {word}', { word: row.as_in }))}</small>` : ''}</span>`).join('')}</div>` : '';
    return ruleList + letters;
  }

  /* A given name's forms (world/given_forms.py), each with the label of its
     endings field and the heading its sample names sit under. */
  const GIVEN_FORMS = Object.freeze([['feminine', 'Feminine endings', 'Feminine'],
    ['masculine', 'Masculine endings', 'Masculine'], ['neutral', 'Neutral endings', 'Neutral']]);

  /* The endings the tongue derives for a form, shown where the author has
     written none of their own. */
  function givenPlaceholder(family, form) {
    const forms = family?.given?.forms || {};
    return forms.marks === false ? '' : (forms[form] || []).join(' ');
  }

  /* A few given names in each form from the last preview, or one line for
     a tongue that makes no distinction. */
  function givenNames(family, escapeHtml = value => String(value)) {
    const given = family?.given;
    if (!given) return '';
    if (given.forms?.marks === false) {
      const names = (given.names?.[''] || []).map(row => row.name).join(', ');
      return `<p class="side-note">${escapeHtml(t('One pool of given names for everyone: {names}', { names }))}</p>`;
    }
    return `<ul class="tongue-given-list">${GIVEN_FORMS.map(([form, , heading]) => `<li data-given-form="${form}"><b>${escapeHtml(t(heading))}</b> ${
      (given.names?.[form] || []).map(row => `<span title="${escapeHtml(row.meaning || '')}" data-i18n-ignore>${escapeHtml(row.name)}</span>`).join(', ')}</li>`).join('')}</ul>`;
  }

  const SIDE_WORDS = Object.freeze(['a vowel', 'a consonant']);
  const sideWord = piece => (SIDE_WORDS.includes(piece) ? t(piece) : piece);

  /* A daughter tongue's changes in plain sentences (world/sound_changes.py
     describe) and its words beside its parent's. */
  function lineNotes(family, escapeHtml = value => String(value)) {
    const changes = Array.isArray(family?.changes) ? family.changes : [];
    const cognates = Array.isArray(family?.cognates) ? family.cognates : [];
    if (!changes.length && !cognates.length) return '';
    const rules = changes.length ? `<ul class="tongue-rules">${changes.map((row) => {
      const values = { ...(row.values || {}) };
      // A side is said piece by piece: "a vowel" in the reader's language, letters as written.
      Object.entries(row.sides || {}).forEach(([key, pieces]) => {
        values[key] = pieces.map(sideWord).join(' + ');
      });
      return `<li>${escapeHtml(t(row.text, values))}</li>`;
    }).join('')}</ul>` : '';
    const pairs = cognates.length ? `<div class="tongue-cognates" role="list" aria-label="${escapeHtml(t('Words beside their parents'))}">${
      cognates.map(row => `<span role="listitem" title="${escapeHtml(row.meaning || '')}" data-i18n-ignore><s>${escapeHtml(row.from)}</s> → <b>${escapeHtml(row.to)}</b></span>`).join('')}</div>` : '';
    return rules + pairs;
  }

  /* Ways to write a tongue's sounds, as sound changes the author can read
     and edit: digraphs as single marked letters, long vowels with a bar. */
  const SPELLINGS = Object.freeze({
    marks: ['sh > š', 'zh > ž', 'ch > č', 'th > þ', 'dh > ð'],
    bars: ['aa > ā', 'ee > ē', 'ii > ī', 'oo > ō', 'uu > ū'],
  });

  /* The changes text with a spelling's lines added, once each, at the end:
     a spelling is the last thing that happens to a word. */
  function withSpelling(text, spelling) {
    const lines = String(text || '').split(/[\n;]+/).map(line => line.trim()).filter(Boolean);
    const said = new Set(lines.map(line => line.replace(/\s+/g, '')));
    (SPELLINGS[spelling] || []).forEach((line) => {
      if (!said.has(line.replace(/\s+/g, ''))) lines.push(line);
    });
    return lines.join('\n');
  }

  /* Ready-made syllable shapes, offered as the shape field is typed in. */
  const SHAPE_PRESETS = Object.freeze(['CV', 'CV CVC', '(C)V(C)', 'CV CCV CVC', '(C)(C)V(C)(C)']);

  function soundText(sounds, field) {
    const value = (sounds || {})[field];
    if (value == null) return '';
    if (typeof value === 'string') return value;
    if (Array.isArray(value)) return value.join(' ');
    if (field === 'groups' && typeof value === 'object') {
      return Object.entries(value)
        .map(([name, units]) => `${name} = ${Array.isArray(units) ? units.join(' ') : units}`).join('; ');
    }
    return '';
  }

  function rootsKey(sounds) {
    const roots = Array.isArray(sounds?.roots) ? sounds.roots : [1, 2];
    return `${roots[0] ?? 1}-${roots[1] ?? roots[0] ?? 2}`;
  }

  function hasSounds(tongue) {
    return ['consonants', 'vowels', 'syllables', 'groups']
      .some(field => soundText(tongue?.sounds, field).trim());
  }

  /* The stress line for a tongue: the rule it uses -- its own choice, or
     the flavours' when it has none -- and an example word, kept only while
     the last preview was built with that same rule. */
  function stressLine(tongue, family, escapeHtml = value => String(value)) {
    const rule = tongue?.sounds?.stress || family?.stress || 'penultimate';
    const sentence = STRESS_LINES[rule] || STRESS_LINES.penultimate;
    const example = family && family.stress === rule ? family.stress_example : null;
    const word = example?.word
      ? ` <span class="tongue-stress-example" data-i18n-ignore><strong>${escapeHtml(example.word)}</strong>${
        example.say ? ` ${escapeHtml(example.say)}` : ''}</span>` : '';
    return `<span data-i18n="${sentence}">${sentence}</span>${word}`;
  }

  function describeWeights(tongue, flavours, kin = []) {
    const parent = tongue.parent ? kin.find(row => row.id === tongue.parent) : null;
    if (parent) return t('Descends from {tongue}', { tongue: parent.name || parent.id });
    const rows = Object.entries(tongue.flavours || {})
      .filter(([, weight]) => Number(weight) > 0)
      .sort((a, b) => b[1] - a[1]);
    if (!rows.length) return 'No flavour yet';
    const label = id => (flavours.find(row => row.id === id) || { label: id }).label;
    return rows.map(([id, weight]) => `${label(id)} ${'●'.repeat(Number(weight))}`).join(' · ');
  }

  function create(context = {}) {
    const doc = context.document || {};
    const trackWork = (task, options) => Helpers.trackWork(task, options, doc);
    const previewList = id => {
      const escaped = typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(id) : id;
      return doc.querySelector?.(`.tongue-card[data-tongue-id="${escaped}"] .tongue-names`) || null;
    };
    const state = context.state || {};
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value));
    const onChange = typeof context.onChange === 'function' ? context.onChange : () => {};
    let flavours = [];
    let aliases = {};
    let shipped = [];
    let initialized = false;
    let loaded = false;
    const previews = new Map();   // tongue id → { seed, timer, version, names }
    const ownedListeners = [];

    function listen(target, type, handler) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler);
      ownedListeners.push({ target, type, handler });
    }

    function naming() {
      state.activeBrief = state.activeBrief || {};
      state.activeBrief.naming = state.activeBrief.naming || {};
      if (!Array.isArray(state.activeBrief.naming.tongues)) state.activeBrief.naming.tongues = [];
      return state.activeBrief.naming;
    }

    function tongues() { return naming().tongues; }

    function tongueById(id) { return tongues().find(row => row.id === id); }

    /* A tongue is keyed by its slug. Renaming keeps the id so a realm that
       chose it stays attached; ids only change when they were empty. */
    function uniqueId(tongue, base) {
      let candidate = base;
      let n = 2;
      while (tongues().some(row => row !== tongue && row.id === candidate)) candidate = `${base}-${n++}`;
      return candidate;
    }

    function ensureId(tongue) {
      if (!tongue.id) tongue.id = uniqueId(tongue, slug(tongue.name) || 'tongue');
      return tongue.id;
    }

    /* A tongue named after it was created takes its name as its id, so a
       realm can say "tongue:valoric" rather than "tongue:tongue-2". Once
       it has a real id it keeps it, whatever the name becomes. */
    function adoptNameAsId(tongue) {
      if (!/^tongue(-\d+)?$/.test(tongue.id || '') || !slug(tongue.name)) return false;
      const previous = tongue.id;
      tongue.id = uniqueId(tongue, slug(tongue.name));
      if (previews.has(previous)) { previews.set(tongue.id, previews.get(previous)); previews.delete(previous); }
      return true;
    }

    async function load() {
      if (loaded || !request) return;
      try {
        const response = await request('/api/tongues/flavours');
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('could not load flavours'));
        flavours = Array.isArray(data.flavours) ? data.flavours : [];
        aliases = data.aliases || {};
        shipped = Array.isArray(data.shipped) ? data.shipped : [];
        loaded = true;
        render();
      } catch (error) {
        context.logError?.('tongues', error);
      }
    }

    function card(tongue, index) {
      const weights = tongue.flavours || {};
      const chips = flavours.map((flavour) => {
        const weight = Number(weights[flavour.id]) || 0;
        return `<button type="button" class="tongue-chip level-${weight}" data-tongue-flavour="${escapeHtml(flavour.id)}"
                  title="${escapeHtml(flavour.blurb || '')} — ${escapeHtml(t(LEVELS[weight]))}" aria-pressed="${weight > 0}">
                  <span>${escapeHtml(flavour.label)}</span><i aria-hidden="true">${'●'.repeat(weight)}${'○'.repeat(MAX_WEIGHT - weight)}</i>
                </button>`;
      }).join('');
      const preview = previews.get(tongue.id) || {};
      const names = (preview.names || []).map(row => `
        <li title="${row.meaning_scope === 'invented' ? escapeHtml(t('Invented meaning: {meaning}', { meaning: row.gloss || '' })) : escapeHtml(row.gloss || '')}${row.say ? ` · ${escapeHtml(t('say {sound}', { sound: row.say }))}` : ''}">
          <strong>${escapeHtml(row.name || '')}</strong><small>${escapeHtml(row.kind || '')}</small></li>`).join('');
      const warnings = (preview.warnings || []).map(row => `<em>${escapeHtml(row)}</em>`).join('');
      const sounds = tongue.sounds || {};
      const soundField = (field, label, placeholder, hint, list = '') => `
            <label class="tongue-sound-field"><span title="${escapeHtml(t(hint))}">${escapeHtml(t(label))}</span>
              <input data-tongue-sound="${field}" value="${escapeHtml(soundText(sounds, field))}"${list ? ` list="${list}"` : ''}
                     placeholder="${escapeHtml(placeholder)}" maxlength="400" autocomplete="off" spellcheck="false"
                     aria-label="${escapeHtml(t('{label} of this tongue', { label: t(label) }))}"></label>`;
      const choice = (field, label, options, current) => `
            <label class="tongue-sound-field"><span data-i18n="${label}">${label}</span>
              <select data-tongue-sound="${field}" aria-label="${escapeHtml(t('{label} of this tongue', { label: t(label) }))}">${options.map(([value, text]) =>
                `<option value="${value}"${value === current ? ' selected' : ''} data-i18n="${text}">${text}</option>`).join('')}</select></label>`;
      return `
        <div class="tongue-card${tongue.parent ? ' has-parent' : ''}" data-tongue-index="${index}" data-tongue-id="${escapeHtml(tongue.id)}">
          <div class="tongue-row">
            <input data-tongue-field="name" placeholder="Name this tongue (Valoric, High Ashkani…)"
                   value="${escapeHtml(tongue.name || '')}" maxlength="60" aria-label="Tongue name" data-i18n-attrs="placeholder aria-label">
            <button type="button" class="icon-btn" data-tongue-remove aria-label="Remove this tongue" data-i18n-attrs="aria-label">×</button>
          </div>
          <div class="tongue-row">
            <input data-tongue-field="notes" placeholder="Describe it: French and Russian with a little Latin"
                   value="${escapeHtml(tongue.notes || '')}" maxlength="200" aria-label="Describe the tongue" data-i18n-attrs="placeholder aria-label">
          </div>
          <div class="tongue-chips" role="group" aria-label="Flavours" data-i18n-attrs="aria-label">${chips}</div>
          <label class="tongue-one-voice" title="${escapeHtml(t('A blend of flavours otherwise mixes a word from each. With one voice, the lesser flavours lend their roots and meanings, and the leading flavour says them its own way. Sounds, when set, decide instead.'))}">
            <input type="checkbox" data-tongue-field="one_voice"${tongue.one_voice ? ' checked' : ''}>
            <span data-i18n="One voice: the leading flavour says every word">One voice: the leading flavour says every word</span></label>
          <div class="tongue-row">
            <input data-tongue-field="samples" placeholder="Sample words you like (optional)"
                   value="${escapeHtml((tongue.samples || []).join(', '))}" aria-label="Sample words" data-i18n-attrs="placeholder aria-label">
          </div>
          <details class="tongue-line"${tongue.parent || tongue.changes ? ' open' : ''}>
            <summary data-i18n="Descends from another tongue">Descends from another tongue</summary>
            <div class="tongue-line-grid">
              <label class="tongue-sound-field"><span data-i18n="Parent tongue">Parent tongue</span>
                <select data-tongue-field="parent" aria-label="Parent tongue" data-i18n-attrs="aria-label">
                  <option value="" data-i18n="None: its own flavours">None: its own flavours</option>
                  ${tongues().filter(row => row !== tongue).map(row => `<option value="${escapeHtml(row.id)}"${row.id === tongue.parent ? ' selected' : ''} data-i18n-ignore>${escapeHtml(row.name || row.id)}</option>`).join('')}
                </select></label>
              <label class="tongue-sound-field"><span title="One change a line, written like the example. V is a vowel, C a consonant, # the edge of a root and _ the sound that changes; leave the new sound out to drop it." data-i18n-attrs="title" data-i18n="Sound changes">Sound changes</span>
                <textarea data-tongue-field="changes" rows="3" maxlength="900" spellcheck="false"
                          placeholder="p &gt; f&#10;a &gt; e / _#&#10;s &gt; z / V_V" aria-label="Sound changes" data-i18n-attrs="aria-label">${escapeHtml(tongue.changes || '')}</textarea></label>
            </div>
            <div class="tongue-spellings">
              <button type="button" class="text-btn" data-tongue-spelling="marks" data-i18n="Write sh, zh, ch, th and dh as š, ž, č, þ and ð">Write sh, zh, ch, th and dh as š, ž, č, þ and ð</button>
              <button type="button" class="text-btn" data-tongue-spelling="bars" data-i18n="Write long vowels with a bar: ā, ē, ī, ō, ū">Write long vowels with a bar: ā, ē, ī, ō, ū</button>
            </div>
            <div class="tongue-line-notes" data-tongue-line-notes>${lineNotes(preview.family, escapeHtml)}</div>
          </details>
          <details class="tongue-line tongue-grammar"${tongue.grammar || tongue.word_order ? ' open' : ''}>
            <summary data-i18n="Grammar notes">Grammar notes</summary>
            <textarea data-tongue-field="grammar" rows="3" maxlength="1200" aria-label="Grammar notes" data-i18n-attrs="aria-label placeholder"
                      placeholder="Word order, plurals, how a question is asked, how names are formed">${escapeHtml(tongue.grammar || '')}</textarea>
            <label class="tongue-sound-field"><span data-i18n="Word order">Word order</span>
              <select data-tongue-field="word_order" aria-label="Word order" data-i18n-attrs="aria-label">
                ${[['', 'Drawn from the tongue'], ['SVO', 'Subject, verb, object'], ['SOV', 'Subject, object, verb'], ['VSO', 'Verb, subject, object']].map(([value, text]) =>
                  `<option value="${value}"${value === (tongue.word_order || '') ? ' selected' : ''} data-i18n="${text}">${text}</option>`).join('')}
              </select></label>
            <p class="side-note" data-keep-note data-i18n="Read by people, not by the names: they go on the tongue's page and in its dictionary.">Read by people, not by the names: they go on the tongue's page and in its dictionary.</p>
          </details>
          <details class="tongue-sounds"${hasSounds(tongue) || sounds.stress || sounds.accent ? ' open' : ''}>
            <summary data-tip="Letters listed first are used most; flavours still decide what names mean." data-i18n="Sounds">Sounds <span class="side-note" data-i18n="optional">optional</span></summary>
            <div class="tongue-sounds-grid">
              ${soundField('consonants', 'Consonants', 'k t str sh r l n m', 'Separate letters with spaces; a letter may be several characters, like str')}
              ${soundField('vowels', 'Vowels', 'a e i o ei', 'Separate letters with spaces; ei can be one vowel')}
              ${soundField('syllables', 'Syllable shapes', 'CV CVC (C)V(N)', 'C is a consonant, V a vowel, any other capital a group below; brackets make a part optional; pick a ready-made set from the list', 'tongue-shape-presets')}
              ${soundField('groups', 'More groups', 'N = m n; L = l r', 'Name a group with one capital letter, then its letters; separate groups with ;')}
              ${choice('roots', 'Syllables per root', ROOT_CHOICES, rootsKey(sounds))}
              ${choice('stress', 'Stress', STRESS_CHOICES, sounds.stress || '')}
              <label class="tongue-sound-check" title="Every name this tongue gives, on the map and in the text, carries the mark" data-i18n-attrs="title"><input type="checkbox" data-tongue-sound="accent"${sounds.accent ? ' checked' : ''}>
                <span data-i18n="Show stress with an accent mark">Show stress with an accent mark</span></label>
              <label class="tongue-sound-check" title="Let consonants stand together in any order the shapes allow, as a harsh or alien tongue might" data-i18n-attrs="title"><input type="checkbox" data-tongue-sound="clusters"${sounds.clusters === 'any' ? ' checked' : ''}>
                <span data-i18n="Allow any consonant cluster">Allow any consonant cluster</span></label>
              <p class="tongue-stress-line side-note" data-keep-note data-tongue-stress-line>${stressLine(tongue, preview.family, escapeHtml)}</p>
            </div>
            <div class="tongue-chart">
              <button type="button" class="text-btn" data-tongue-chart-toggle aria-expanded="false" data-i18n="Pick sounds from a chart">Pick sounds from a chart</button>
              <div class="tongue-chart-rows" hidden>
              ${SOUND_CHART.map(([label, field, letters]) => `
              <div class="tongue-chart-row" role="group" aria-label="${label}" data-i18n-attrs="aria-label"><span data-i18n="${label}" aria-hidden="true">${label}</span><div class="tongue-chart-letters">${letters.map((letter) => {
                const on = hasLetter(soundText(sounds, field), letter);
                return `<button type="button" class="tongue-chart-letter${on ? ' is-on' : ''}" data-tongue-pick="${letter}" data-tongue-pick-field="${field}" aria-pressed="${on}" data-i18n-ignore>${letter}</button>`;
              }).join('')}</div></div>`).join('')}
              </div>
            </div>
            <div class="tongue-sound-notes" data-tongue-sound-notes>${soundNotes(preview.family, escapeHtml)}</div>
          </details>
          <details class="tongue-line tongue-given"${tongue.given_forms ? ' open' : ''}>
            <summary data-i18n="Given names by form">Given names by form</summary>
            <div class="tongue-sounds-grid">
              <label class="tongue-sound-field"><span data-i18n="Forms">Forms</span>
                <select data-tongue-given="marks" aria-label="Given-name forms of this tongue" data-i18n-attrs="aria-label">
                  <option value=""${tongue.given_forms?.marks === false ? '' : ' selected'} data-i18n="Feminine, masculine and neutral">Feminine, masculine and neutral</option>
                  <option value="none"${tongue.given_forms?.marks === false ? ' selected' : ''} data-i18n="No distinction">No distinction</option>
                </select></label>
              ${GIVEN_FORMS.map(([form, label]) => `
              <label class="tongue-sound-field"><span>${escapeHtml(t(label))}</span>
                <input data-tongue-given="${form}" value="${escapeHtml((tongue.given_forms?.[form] || []).join(' '))}"
                       placeholder="${escapeHtml(givenPlaceholder(preview.family, form))}" maxlength="60" autocomplete="off" spellcheck="false"
                       ${tongue.given_forms?.marks === false ? 'disabled ' : ''}aria-label="${escapeHtml(t('{label} of this tongue', { label: t(label) }))}"></label>`).join('')}
            </div>
            <p class="side-note" data-keep-note data-i18n="Endings a given name takes in each form, from the tongue's own sounds; write your own to change them. Family and place names never take one.">Endings a given name takes in each form, from the tongue's own sounds; write your own to change them. Family and place names never take one.</p>
            <div class="tongue-given-names" data-tongue-given-names>${givenNames(preview.family, escapeHtml)}</div>
          </details>
          <div class="tongue-preview">
            <div class="tongue-preview-head">
              <span class="side-note">${escapeHtml(describeWeights(tongue, flavours, tongues()))}</span>
              <button type="button" class="text-btn" data-tongue-reroll data-i18n="More names">More names</button>
            </div>
            <div class="tongue-warnings">${warnings}</div>
            <ul class="tongue-names">${names || '<li class="side-note" data-i18n="Names appear here as you choose flavours.">Names appear here as you choose flavours.</li>'}</ul>
          </div>
        </div>`;
    }

    function render() {
      const host = doc.getElementById?.('brief-tongues');
      if (!host) return;
      const rows = tongues();
      host.innerHTML = (rows.length
        ? rows.map(card).join('')
        : '<p class="side-note tongue-empty" data-keep-note data-i18n="No tongues yet.">No tongues yet.</p>')
        + `<datalist id="tongue-shape-presets">${SHAPE_PRESETS.map(shape => `<option value="${shape}"></option>`).join('')}</datalist>`;
      const add = doc.getElementById?.('btn-add-tongue');
      if (add) add.disabled = rows.length >= MAX_TONGUES;
      renderShipped(rows);
      syncFamilySelects();
      rows.forEach(row => schedulePreview(row, false));
    }

    /* Languages CartoVox ships whole (world/shipped_tongues.py), such as
       Enochian: one button each, gone once the brief has it. */
    function renderShipped(rows = tongues()) {
      const slot = doc.getElementById?.('brief-shipped-tongues');
      if (!slot) return;
      const have = new Set(rows.map(row => row.shipped).filter(Boolean));
      slot.innerHTML = shipped.filter(row => !have.has(row.id)).map(row =>
        `<button type="button" class="btn btn-ghost btn-sm" data-shipped-tongue="${escapeHtml(row.id)}"${rows.length >= MAX_TONGUES ? ' disabled' : ''}
          title="${escapeHtml(t('Adds {tongue} to this world: {count} words with their meanings, sources and how to say them.', { tongue: row.name, count: row.roots }))}">${escapeHtml(t('Add {item}', { item: row.name }))}</button>`).join('');
    }

    function addShipped(id) {
      const row = shipped.find(item => item.id === id);
      if (!row || tongues().some(item => item.shipped === id)) return null;
      return add({ id, name: row.name, flavours: { [id]: 3 }, shipped: id, one_voice: false });
    }

    /* The allowed / forbidden family lists offer the tongues too. */
    function syncFamilySelects() {
      ['brief-family-allowed', 'brief-family-forbidden'].forEach((id) => {
        const select = doc.getElementById?.(id);
        if (!select) return;
        // A tongue not named yet: its id ("tongue") read as a name.
        const wanted = tongues().map(row => ({ value: `tongue:${row.id}`,
          label: String(row.name || '').trim() || t('Unnamed tongue') }));
        Array.from(select.querySelectorAll('option[data-tongue]')).forEach((option) => {
          if (!wanted.some(row => row.value === option.value)) option.remove();
        });
        wanted.forEach((row) => {
          let option = Array.from(select.options).find(item => item.value === row.value);
          if (!option) {
            option = doc.createElement('option');
            option.value = row.value;
            option.dataset.tongue = '1';
            select.appendChild(option);
          }
          option.textContent = t('{tongue} (your tongue)', { tongue: row.label });
        });
      });
      // The rows that show these lists (web/family-rules.js) follow them.
      context.onFamilyOptions?.();
    }

    function schedulePreview(tongue, immediate) {
      if (!request || !tongue) return;
      const entry = previews.get(tongue.id) || { seed: 1, version: 0, names: [] };
      previews.set(tongue.id, entry);
      if (entry.timer) clearTimeout(entry.timer);
      const run = () => fetchPreview(tongue, entry);
      entry.timer = setTimeout(run, immediate ? 0 : PREVIEW_DELAY_MS);
    }

    async function fetchPreview(tongue, entry) {
      const version = ++entry.version;
      const hasFlavour = Object.values(tongue.flavours || {}).some(weight => Number(weight) > 0);
      if (!hasFlavour && !(tongue.notes || '').trim() && !hasSounds(tongue) && !tongue.parent) {
        entry.names = [];
        entry.warnings = [];
        paintPreview(tongue.id);
        return;
      }
      try {
        // The last names stay in view, dimmed, while the next are built.
        const { response, data } = await trackWork(async () => {
          const answer = await request('/api/tongues/preview', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ tongue, seed: entry.seed, count: 12, tongues: tongues(),
              max_syllables: naming().max_syllables ?? null }),
          });
          return { response: answer, data: await answer.json() };
        }, { region: previewList(tongue.id), notice: false });
        if (!response.ok) throw new Error(data.error || t('could not preview the tongue'));
        if (version !== entry.version) return;
        entry.names = data.names || [];
        entry.warnings = data.warnings || [];
        entry.family = data.family || null;
        paintPreview(tongue.id);
      } catch (error) {
        context.logError?.('tongue preview', error);
      }
    }

    function paintPreview(id) {
      const host = doc.querySelector?.(`.tongue-card[data-tongue-id="${CSS.escape ? CSS.escape(id) : id}"]`);
      if (!host) return;
      const entry = previews.get(id) || {};
      const list = host.querySelector('.tongue-names');
      if (list) {
        list.innerHTML = (entry.names || []).map(row => `
          <li title="${row.meaning_scope === 'invented' ? escapeHtml(t('Invented meaning: {meaning}', { meaning: row.gloss || '' })) : escapeHtml(row.gloss || '')}${row.say ? ` · ${escapeHtml(t('say {sound}', { sound: row.say }))}` : ''}">
            <strong>${escapeHtml(row.name || '')}</strong><small>${escapeHtml(row.kind || '')}</small></li>`).join('')
          || '<li class="side-note" data-i18n="Names appear here as you choose flavours.">Names appear here as you choose flavours.</li>';
      }
      const warnings = host.querySelector('.tongue-warnings');
      if (warnings) {
        warnings.innerHTML = (entry.warnings || []).map(row => `<em>${escapeHtml(row)}</em>`).join('');
      }
      const head = host.querySelector('.tongue-preview-head .side-note');
      const tongue = tongueById(id);
      if (head && tongue) head.textContent = describeWeights(tongue, flavours, tongues());
      paintStressLine(id);
      const notes = host.querySelector('[data-tongue-sound-notes]');
      if (notes) notes.innerHTML = soundNotes(entry.family, escapeHtml);
      const line = host.querySelector('[data-tongue-line-notes]');
      if (line) line.innerHTML = lineNotes(entry.family, escapeHtml);
      const given = host.querySelector('[data-tongue-given-names]');
      if (given) given.innerHTML = givenNames(entry.family, escapeHtml);
      GIVEN_FORMS.forEach(([form]) => {
        const input = host.querySelector(`[data-tongue-given="${form}"]`);
        if (input) input.placeholder = givenPlaceholder(entry.family, form);
      });
    }

    function paintStressLine(id) {
      const escaped = typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(id) : id;
      const line = doc.querySelector?.(`.tongue-card[data-tongue-id="${escaped}"] [data-tongue-stress-line]`);
      const tongue = tongueById(id);
      if (line && tongue) line.innerHTML = stressLine(tongue, (previews.get(id) || {}).family, escapeHtml);
    }

    function commit(tongue, { rerender = false } = {}) {
      ensureId(tongue);
      onChange();
      if (rerender) render(); else { syncFamilySelects(); schedulePreview(tongue, false); }
      tongues().filter(row => row.parent && row.parent === tongue.id && row !== tongue)
        .forEach(row => schedulePreview(row, false));
    }

    /* The letter chart is a grid to the keyboard: the arrow keys move
       between letters, along a row and from one row to the next, and Home
       and End go to a row's ends. */
    function onChartKey(event) {
      const letter = event.target?.closest?.('.tongue-chart-letter');
      const chart = letter?.closest?.('.tongue-chart-rows');
      if (!letter || !chart || event.altKey || event.ctrlKey || event.metaKey) return;
      const rows = [...chart.querySelectorAll('.tongue-chart-letters')];
      const row = rows.indexOf(letter.parentElement);
      const cells = [...rows[row].children];
      const at = cells.indexOf(letter);
      let next = null;
      if (event.key === 'ArrowRight') next = cells[at + 1];
      else if (event.key === 'ArrowLeft') next = cells[at - 1];
      else if (event.key === 'Home') next = cells[0];
      else if (event.key === 'End') next = cells[cells.length - 1];
      else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        const other = rows[row + (event.key === 'ArrowDown' ? 1 : -1)];
        if (other) next = other.children[Math.min(at, other.children.length - 1)];
      } else return;
      event.preventDefault();
      next?.focus();
    }

    function onClick(event) {
      const target = event.target;
      const cardNode = target?.closest?.('.tongue-card');
      if (!cardNode) return;
      const tongue = tongueById(cardNode.dataset.tongueId);
      if (!tongue) return;
      const chip = target.closest('[data-tongue-flavour]');
      if (chip) {
        tongue.flavours = tongue.flavours || {};
        const next = nextWeight(tongue.flavours[chip.dataset.tongueFlavour]);
        if (next) tongue.flavours[chip.dataset.tongueFlavour] = next;
        else delete tongue.flavours[chip.dataset.tongueFlavour];
        chip.className = `tongue-chip level-${next}`;
        chip.setAttribute('aria-pressed', String(next > 0));
        chip.querySelector('i').textContent = '●'.repeat(next) + '○'.repeat(MAX_WEIGHT - next);
        commit(tongue);
        return;
      }
      const spelling = target.closest('[data-tongue-spelling]');
      if (spelling) {
        const box = cardNode.querySelector('[data-tongue-field="changes"]');
        if (!box) return;
        box.value = withSpelling(box.value, spelling.dataset.tongueSpelling);
        tongue.changes = box.value;
        commit(tongue);
        return;
      }
      const toggle = target.closest('[data-tongue-chart-toggle]');
      if (toggle) {
        const rows = toggle.parentElement?.querySelector('.tongue-chart-rows');
        const open = toggle.getAttribute('aria-expanded') !== 'true';
        toggle.setAttribute('aria-expanded', String(open));
        if (rows) rows.hidden = !open;
        return;
      }
      const pick = target.closest('[data-tongue-pick]');
      if (pick) {
        const input = cardNode.querySelector(`[data-tongue-sound="${pick.dataset.tonguePickField}"]`);
        if (!input) return;
        input.value = toggleLetter(input.value, pick.dataset.tonguePick);
        const on = hasLetter(input.value, pick.dataset.tonguePick);
        pick.classList.toggle('is-on', on);
        pick.setAttribute('aria-pressed', String(on));
        onSoundInput(input);
        return;
      }
      if (target.closest('[data-tongue-reroll]')) {
        const entry = previews.get(tongue.id) || { seed: 1, version: 0 };
        entry.seed = (entry.seed || 1) + 1;
        previews.set(tongue.id, entry);
        schedulePreview(tongue, true);
        return;
      }
      if (target.closest('[data-tongue-remove]')) {
        confirmThen({
          eyebrow: 'Tongues',
          title: tongue.name ? t('Remove the tongue “{name}”?', { name: tongue.name }) : t('Remove the tongue?'),
          description: 'Realms that spoke it fall back to the default.',
          confirmLabel: 'Remove tongue',
        }, () => {
          const list = tongues();
          if (!list.includes(tongue)) return;
          list.splice(list.indexOf(tongue), 1);
          previews.delete(tongue.id);
          onChange();
          render();
        });
      }
    }

    /* Ask before throwing work away. Without a dialog to ask through (a
       headless test), the action simply runs. */
    function confirmThen(options, action) {
      Helpers.confirmThen(context.requestConfirmation, options, action);
    }

    function onSoundInput(target) {
      const tongue = tongueById(target.closest('.tongue-card')?.dataset.tongueId);
      if (!tongue) return;
      const field = target.dataset.tongueSound;
      const sounds = { ...(tongue.sounds || {}) };
      if (field === 'roots') {
        sounds.roots = String(target.value).split('-').map(Number);
      } else if (field === 'accent') {
        if (target.checked) sounds.accent = true; else delete sounds.accent;
      } else if (field === 'clusters') {
        if (target.checked) sounds.clusters = 'any'; else delete sounds.clusters;
      } else {
        sounds[field] = target.value;
      }
      tongue.sounds = sounds;
      // The chart shows what the field holds, typed or picked.
      target.closest('.tongue-card')?.querySelectorAll?.(`[data-tongue-pick-field="${field}"]`)
        .forEach((button) => {
          const on = hasLetter(target.value, button.dataset.tonguePick);
          button.classList.toggle('is-on', on);
          button.setAttribute('aria-pressed', String(on));
        });
      commit(tongue);
      if (field === 'stress') paintStressLine(tongue.id);
    }

    /* The tongue's given-name forms: no distinction, or each form's endings.
       Nothing written is nothing stored, and the tongue derives its own. */
    function onGivenInput(target) {
      const cardNode = target.closest('.tongue-card');
      const tongue = tongueById(cardNode?.dataset.tongueId);
      if (!tongue) return;
      const none = cardNode.querySelector('[data-tongue-given="marks"]')?.value === 'none';
      const forms = { marks: !none };
      GIVEN_FORMS.forEach(([form]) => {
        const input = cardNode.querySelector(`[data-tongue-given="${form}"]`);
        if (!input) return;
        input.disabled = none;
        const endings = input.value.split(/[\s,;/]+/).map(item => item.trim().replace(/^-+/, '')).filter(Boolean);
        if (!none && endings.length) forms[form] = endings;
      });
      if (none || Object.keys(forms).length > 1) tongue.given_forms = forms; else delete tongue.given_forms;
      commit(tongue);
    }

    function onInput(event) {
      const target = event.target;
      if (target?.dataset?.tongueSound) { onSoundInput(target); return; }
      if (target?.dataset?.tongueGiven) { onGivenInput(target); return; }
      const field = target?.dataset?.tongueField;
      if (!field) return;
      const tongue = tongueById(target.closest('.tongue-card')?.dataset.tongueId);
      if (!tongue) return;
      if (field === 'name') {
        tongue.name = target.value;
        if (adoptNameAsId(tongue)) {
          const cardNode = target.closest('.tongue-card');
          if (cardNode) cardNode.dataset.tongueId = tongue.id;
        }
      }
      if (field === 'samples') tongue.samples = samplesFromText(target.value);
      if (field === 'one_voice') {
        if (target.checked) tongue.one_voice = true; else delete tongue.one_voice;
      }
      if (field === 'changes') tongue.changes = target.value;
      if (field === 'grammar') tongue.grammar = target.value;
      if (field === 'word_order') {
        if (target.value) tongue.word_order = target.value; else delete tongue.word_order;
      }
      if (field === 'parent') {
        if (target.value) tongue.parent = target.value; else delete tongue.parent;
        // A daughter speaks its parent's words; its own flavours stand aside.
        target.closest('.tongue-card')?.classList.toggle('has-parent', Boolean(tongue.parent));
      }
      if (field === 'notes') {
        tongue.notes = target.value;
        /* A description names flavours; the chips follow it until the
           author touches a chip themselves. */
        const named = flavoursFromText(target.value, aliases);
        if (Object.keys(named).length && !tongue.chips_touched) {
          tongue.flavours = named;
          commit(tongue, { rerender: true });
          const again = doc.querySelector?.(`.tongue-card[data-tongue-id="${tongue.id}"] [data-tongue-field="notes"]`);
          if (again) { again.focus(); again.setSelectionRange(again.value.length, again.value.length); }
          return;
        }
      }
      commit(tongue);
    }

    function onChipTouch(event) {
      const chip = event.target?.closest?.('[data-tongue-flavour]');
      if (!chip) return;
      const tongue = tongueById(chip.closest('.tongue-card')?.dataset.tongueId);
      if (tongue) tongue.chips_touched = true;
    }

    /* The Tongues block is the brief's Tongues section; asking for a
       tongue -- from there or from a realm under Peoples -- opens that
       section and brings the new card into view. */
    function reveal() {
      globalThis.AtlasCreateWorkspaceController?.revealStageOf?.(
        doc.getElementById?.('brief-tongues'));
      let node = doc.getElementById?.('brief-tongues');
      while (node) {
        if (node.tagName === 'DETAILS') node.open = true;
        if (node.classList?.contains('is-panel-collapsed')) {
          node.querySelector('.panel-collapse-toggle, .panel-collapse-bar button')?.click();
        }
        node = node.parentElement;
      }
    }

    function add(seed = {}) {
      if (tongues().length >= MAX_TONGUES) return null;
      reveal();
      /* A new tongue speaks in one voice (world/tongues.py); a saved one keeps its words. */
      const tongue = { name: seed.name || '', flavours: seed.flavours || {}, samples: seed.samples || [], notes: seed.notes || '',
        one_voice: seed.one_voice ?? true };
      if (seed.shipped) {
        tongue.shipped = seed.shipped;
        if (seed.id && !tongues().some(row => row.id === seed.id)) tongue.id = seed.id;
      }
      if (tongue.notes && !Object.keys(tongue.flavours).length) tongue.flavours = flavoursFromText(tongue.notes, aliases);
      tongues().push(tongue);
      ensureId(tongue);
      onChange();
      render();
      const input = doc.querySelector?.(`.tongue-card[data-tongue-id="${tongue.id}"] [data-tongue-field="name"]`);
      if (input) { input.scrollIntoView?.({ block: 'center' }); input.focus(); }
      return tongue;
    }

    function init() {
      if (initialized) return controller;
      const host = doc.getElementById?.('brief-tongues');
      if (!host) return controller;
      initialized = true;
      listen(host, 'click', onClick);
      listen(host, 'mousedown', onChipTouch);
      listen(host, 'keydown', onChartKey);
      listen(host, 'input', onInput);
      listen(host, 'change', (event) => {
        if (event.target?.tagName === 'SELECT' && event.target.dataset.tongueSound) onSoundInput(event.target);
      });
      listen(doc.getElementById?.('btn-add-tongue'), 'click', () => add());
      listen(doc.getElementById?.('btn-define-tongue'), 'click', () => add());
      listen(doc.getElementById?.('brief-shipped-tongues'), 'click', (event) => {
        const button = event.target?.closest?.('[data-shipped-tongue]');
        if (button) addShipped(button.dataset.shippedTongue);
      });
      load();
      render();
      return controller;
    }

    function destroy() {
      ownedListeners.splice(0).forEach(({ target, type, handler }) => target.removeEventListener(type, handler));
      previews.forEach(entry => entry.timer && clearTimeout(entry.timer));
      previews.clear();
      initialized = false;
    }

    const controller = { init, render, add, addShipped, load, destroy, syncFamilySelects,
      tongues: () => tongues().map(row => ({ ...row })) };
    return controller;
  }

  return { create, nextWeight, slug, flavoursFromText, samplesFromText, describeWeights, soundText,
    hasSounds, stressLine, soundNotes, lineNotes, withSpelling, SPELLINGS, toggleLetter, hasLetter, SOUND_CHART, STRESS_CHOICES, STRESS_LINES, MAX_TONGUES, MAX_WEIGHT, LEVELS };
}));

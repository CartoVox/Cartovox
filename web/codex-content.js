/*
 * CartoVox Compendium content.
 *
 * This module turns saved Lore and provenance into authored Compendium pages, owns
 * measured author-question handoffs, and persists stable naming decisions.
 */
(function attachAtlasCodexContent(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCodexContent = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function codexContentModule() {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  const Formatting = typeof module !== 'undefined' && module.exports
    ? require('./formatting.js') : globalThis.AtlasFormatting;

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    // Interface text in the reader's language (web/interface-language.js).
    const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const displayUnit = context.displayUnit || (() => '—');
    const loadWorldExploration = context.loadWorldExploration || (() => {});
    const setLoreOverlayEnabled = context.setLoreOverlayEnabled || (() => {});
    const focusWorldMapCoordinate =
      context.focusWorldMapCoordinate || (() => {});
    const openLoreFeature = context.openLoreFeature || (() => {});
    const refreshWorldData = context.refreshWorldData || (() => {});
    const saveNote = context.saveNote;
    const renderActiveCodexView =
      context.renderActiveCodexView || (() => {});
    const renderWorldDashboard = context.renderWorldDashboard || (() => {});
    const announceInteraction = context.announceInteraction || (() => {});
    const requestTextInput = context.requestTextInput || (() => null);
    const requestConfirmation = context.requestConfirmation || (async () => true);
    // The author's own lore, filed by category and scope (web/lore-catalog.js):
    // null until it has been read, when the page is drawn again.
    const authoredLore = context.authoredLore || (() => null);
    const scheduleFrame = context.requestAnimationFrame
      || (callback => globalThis.requestAnimationFrame?.(callback));
    const trackWork = (task, options) => Helpers.trackWork(task, options, doc);
    // The naming studio is redrawn from the refreshed world, so it is what
    // dims while a name is saved. Its buttons are dispatched from app.js;
    // the batch button is the one control this module can find itself.
    const namingRegion = () => doc.getElementById?.('dossier-content') || null;
    let initialized = false;
    // Inline answer forms still open, by question id, so a redraw of the
    // page can put them back (syncAnswerActions).
    const openAnswerForms = new Map();

// Markdown Generator Helpers for Views
// --------------------------------------------------------------------------
// Compendium documents
//
// These emit markdown that `marked` renders. Two rules, both broken by the
// version this replaces: no emoji in headings -- a heading is ranked by its
// type, not by a picture glued to the front of it -- and no backtick code
// spans around prose. Monospace means "this is an identifier"; wrapping
// "Hydraulic Empire" in it just makes the sentence stutter.
//
// Structured facts go through kv(), which lays them out as a real definition
// grid instead of a run-on line separated by pipes.
// --------------------------------------------------------------------------

// A signpost to another section of the Compendium. These used to be [[wikilinks]]
// pointing at names no article had -- "Trade_and_Economy" -- so clicking one
// ran a search for a literal underscore string and blanked the page.
function viewLink(view, label) {
  return `<a href="#atlas-view-${encodeURIComponent(view)}" data-ui-action="open-codex-view" data-view="${escapeHtml(view)}">${escapeHtml(label)}</a>`;
}

function kv(pairs) {
  const rows = pairs
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `<div class="kv-key">${k}</div><div class="kv-val">${v}</div>`)
    .join('');
  return `<div class="kv">${rows}</div>`;
}

function isUnsetLoreValue(value) {
  if (value === null || value === undefined) return true;
  if (typeof value !== 'string') return false;
  const normalized = value.trim().toLowerCase().replace(/\s+/g, ' ');
  return ['', '—', '-', 'unspecified', 'unresolved', 'unresolved by author']
    .includes(normalized)
    || ['not generated —', 'not generated -', 'unspecified —',
      'unspecified -', 'unresolved —', 'unresolved -']
      .some(prefix => normalized.startsWith(prefix));
}

function loreFieldValue(record, field) {
  if (!record || typeof record !== 'object') return null;
  const status = record.field_status && record.field_status[field];
  const value = record[field];
  if (['unset', 'missing'].includes(status) || isUnsetLoreValue(value)) return null;
  return value;
}

/* A realm's government in the reader's language: the generator's names
   for it ("Confederacy") are catalogue messages, and an author's own word
   is said as written. The saved lore keeps the English. */
function governmentWord(realm) {
  const value = realm?.government_type;
  if (!value) return '';
  if (realm.field_status?.government_type === 'author') return designedGovernment(realm) || value;
  return uiText(value);
}

/* A government an authored design named ("Clan and Temple Council"),
   composed again from its parts in the reader's language as
   world/government.py design() composes it; '' when the author has since
   renamed it, so their own word is said as written. */
const GOVERNMENT_PARTS = {
  clan_houses: () => uiText('Clan|government-of'), clergy: () => uiText('Temple|government-of'),
  fishing_guilds: () => uiText('Fishing Guild|government-of'),
  merchant_guilds: () => uiText('Merchant Guild|government-of'),
  labor_councils: () => uiText("Workers'|government-of"),
  coercive_labor: () => uiText('Compulsory Service|government-of'),
  mage_orders: () => uiText('Mage Order|government-of'), monastic_orders: () => uiText('Monastic|government-of'),
};
const GOVERNMENT_FORMS = {hereditary: 'Crown', elected: 'Republic', council: 'Council',
  priesthood: 'Sacred Stewardship', collective: 'Collective', decentralized: 'Confederacy', autocrat: 'Directorate'};

function designedGovernment(realm) {
  const inputs = realm.government, made = realm.government_design;
  const authority = made?.effective_authority, form = GOVERNMENT_FORMS[authority];
  if (!inputs || !form || made.government_type !== realm.government_type) return '';
  const pillars = (inputs.pillars || []).filter(key => GOVERNMENT_PARTS[key]);
  const values = inputs.values || [];
  let prefix = pillars.map(key => GOVERNMENT_PARTS[key]())
    .reduce((first, second) => (first ? uiText('{first} and {second}|government', {first, second}) : second), '');
  if (!prefix) {
    prefix = values.includes('hive') ? uiText('Shared Mind|government-of')
      : values.includes('trade') ? uiText('Trading|government-of')
        : values.includes('faith') && authority !== 'priesthood' ? uiText('Sacred|government-of')
          : values.includes('collective') ? uiText('Common|government-of') : '';
  }
  return prefix ? uiText('{institutions} {form}|government', {institutions: prefix, form: uiText(form)}) : uiText(form);
}

/* A culture's environment or archetype in the reader's language: the
   generator's words are catalogue messages (world/lore.py culture_way), a
   rain-fed people's biome niche is said through its biome, and an author's
   own word is said as written. */
function cultureWord(culture, field) {
  const value = String(culture?.[field] || '');
  if (!value || culture.field_status?.[field] === 'author') return value;
  const niche = /^(.+) rain-fed farmers$/.exec(value);
  if (niche && !['coastal', 'upland', 'wet-country', 'dryland', 'cool-country', 'temperate'].includes(niche[1])) {
    return uiText('{biome} rain-fed farmers', {biome: uiText(niche[1])});
  }
  return uiText(value);
}

/* A market good by its name, not its id ("dyed_cloth"): a listed good's
   name in the reader's language (web/market-editor.js GOODS), the
   author's own good by the name they gave it. */
function goodWord(good, lore) {
  const listed = (globalThis.AtlasMarketEditor?.GOODS || []).find(row => row[0] === good);
  if (listed) return uiText(listed[1]);
  const own = (lore?.own_goods || []).find(row => row?.id === good);
  return own?.name || String(good).replace(/_/g, ' ');
}

function tradeSection(trade, field) {
  if (trade.field_status?.[field] === 'author') return [
    field === 'resources' ? uiText('Authored resources') : uiText('Authored trade routes'),
    uiText('Recorded by the author; these choices may extend beyond the mapped evidence.')];
  if (field === 'resources' && trade.resource_evidence_version === 1) return [uiText('Market goods potential'),
    uiText("Each row lists the goods a market collects: its seat's own, its towns' and the crafts made from them; the seat itself makes only those the row names as its own. Quantities, demand and actual shipments are not measured.")];
  if (field === 'resources') return [uiText('Suggested produce'),
    uiText('Settlement types suggest these goods; they are not measured production. Markets use a separate local production model.')];
  if (trade.transport_evidence_version === 1) return [uiText('Transport connections'),
    uiText('Mapped paths establish connections. Cargo, traffic and hazards need separate evidence or author decisions.')];
  return [uiText('Saved route descriptions'),
    uiText('Mapped connection evidence was not recorded with these descriptions; treat them as unverified until checked or authored.')];
}

function realmRelations(realm) {
  if (realm.relations?.length) {
    const grouped = new Map();
    for (const row of realm.relations) {
      if (row.stance === 'neutral' && !row.authored) continue;
      const label = row.authored ? uiText('{stance} · your canon', {stance: uiText(row.stance)})
        : uiText('{stance} · suggested', {stance: uiText(row.stance)});
      grouped.set(label, [...(grouped.get(label) || []), `[[${row.name}]]`]);
    }
    return [...grouped].map(([label, names]) => [label, names.join(', ')]);
  }
  return ['allies', 'rivals'].filter(field => realm[field]?.length).map(field => [
    `${field === 'allies' ? uiText('Allies') : uiText('Rivals')} · ${realm.field_status?.[field] === 'author' ? uiText('your canon') : uiText('suggested')}`,
    realm[field].map(name => `[[${name}]]`).join(', ')]);
}

function authorPrompt(question) {
  return `> **${uiText('Author prompt:')}** ${uiText(question)}`;
}

// The author's own words for an entry's history, when they have written one.
// The forge writes none, so a page without one reads as it always has.
function historyMarkdown(record) {
  const history = loreFieldValue(record, 'history');
  return history ? `**${uiText('History')}**\n\n${history}\n` : '';
}

// A link to one entry of the author's lore on the Your lore page.
function loreLink(row) {
  return `<a href="#atlas-lore-${encodeURIComponent(row.id)}">${escapeHtml(row.title)}</a>`;
}

/* The author's lore of the kinds a page is about, under the page's own
   entries: a faith imported as a faith belongs on the Faith page, an era on
   the History page. Empty until the catalog has been read. */
function authoredLoreMarkdown(categories, heading) {
  const catalog = authoredLore();
  const rows = (catalog?.entries || []).filter(row => categories.includes(row.category));
  if (!rows.length) return '';
  return `
## ${uiText(heading)}

${rows.map(row => `- ${loreLink(row)} — ${escapeHtml(uiText('{category}, applies to {where}', {
    category: row.category_label, where: loreWhere(row)}))}${row.excerpt ? `. ${escapeHtml(row.excerpt)}` : ''}`).join('\n')}
`;
}

// What an entry applies to, in a sentence.
function loreWhere(row) {
  const scope = row?.scope || {};
  if (scope.kind === 'world') return uiText('the whole world');
  if (scope.kind === 'entries' || scope.kind === 'map') return String(scope.label || '');
  return uiText('nothing yet');
}

/* The Overview's section for lore that applies to the whole world. */
function worldLoreMarkdown() {
  const catalog = authoredLore();
  if (!catalog) return '';
  const rows = (catalog.entries || []).filter(row => row.scope?.kind === 'world');
  const count = (catalog.entries || []).length;
  // The sanitizer keeps no data-i18n, so the page's words are said here.
  const write = `<a href="#atlas-lore-new-world">${escapeHtml(uiText('Write lore for the whole world'))}</a>`;
  return `
## ${uiText('Across the whole world')}

${rows.length
    ? rows.map(row => `- ${loreLink(row)} — ${escapeHtml(row.category_label.toLowerCase())}${row.excerpt ? `. ${escapeHtml(row.excerpt)}` : ''}`).join('\n')
    : `> ${uiText('Nothing of yours applies to the whole world yet.')}`}

${write}${count ? ` · ${viewLink('lore', count === 1 ? uiText('All 1 entry of your lore') : uiText('All {count} entries of your lore', {count}))}` : ''}
`;
}

function politicalPresentation(lore) {
  const realms = lore.realms || [];
  const explicitMode = lore.presentation?.political_detail;
  const savedMode = state.activeWorldData?.summary?.lore_presentation?.mode;
  const mode = explicitMode || savedMode
    || (realms.some(realm => realm.presentation_tier === undefined)
      ? 'all_realms' : 'promoted_only');
  if (mode === 'all_realms') {
    return { mode, detailed: realms, compact: [] };
  }
  return {
    mode,
    detailed: realms.filter(realm => realm.presentation_tier !== 'secondary'),
    compact: realms.filter(realm => realm.presentation_tier === 'secondary'),
  };
}

function governmentAlternativesMarkdown(realm) {
  const alternatives = (realm.government_alternatives || [])
    .filter(option => option && typeof option === 'object' && option.type);
  if (!alternatives.length) return '';
  return `**${uiText('Government alternatives · suggestions, not destiny')}**

${alternatives.map(option => {
    const evidence = (option.evidence || [])
      .filter(item => item && typeof item === 'object' && item.fact)
      .map(item => item.fact).join('; ');
    return `- **${uiText(option.type)}** — ${option.description || ''}${evidence ? `\n  - ${uiText('Evidence: {facts}', {facts: evidence})}` : ''}`;
  }).join('\n')}`;
}

function authorQuestionActionLink(action, questionId, label) {
  return `<a class="author-question-action" href="#atlas-question-${action}-${encodeURIComponent(questionId)}">${escapeHtml(label)}</a>`;
}

function authorQuestionRealm(question, lore) {
  if (question.realm_name) return question.realm_name;
  const related = new Set(question.related_entities || []);
  return (lore.realms || []).find(realm => related.has(realm.id))?.name
    || uiText('World-wide decisions');
}

/* Three questions that show the world's range: one realm each, and one
   kind each while kinds last. Every realm asks about its water, so taking
   the first three by realm read as the same question three times over. */
function previewQuestions(questions, lore, limit = 3) {
  const kindOf = question => String(question.id || '').split('_').pop() || 'decision';
  const seenRealms = new Set();
  const seenKinds = new Set();
  const chosen = [];
  const passes = [
    question => !seenKinds.has(kindOf(question)),
    () => true,
  ];
  for (const admit of passes) {
    for (const question of questions) {
      if (chosen.length >= limit) break;
      const realm = authorQuestionRealm(question, lore);
      if (seenRealms.has(realm) || !admit(question)) continue;
      seenRealms.add(realm);
      seenKinds.add(kindOf(question));
      chosen.push(question);
    }
  }
  return chosen;
}

/* The note a question's answer is saved under. */
function answerSlug(question) {
  return question.override_target?.note_slug || String(question.id || 'author-question');
}

/* The open world's saved answers, by note slug, or null while they are
   still being read: until then nobody can tell a new question from an
   answered one, and a form opened on the blank template could be saved
   over the answer that was about to arrive. */
function savedAnswers() {
  const saved = state.loreSaved;
  if (!state.activeWorldId || saved?.world !== state.activeWorldId) return null;
  return saved.overrides?.notes || {};
}

function savedAnswer(answers, question) {
  const text = answers?.[answerSlug(question)];
  return typeof text === 'string' ? text : '';
}

/* What the card's answer action says: wait, edit the saved answer, or
   write the first one. */
function answerState(question) {
  const answers = savedAnswers();
  if (!answers) return 'waiting';
  return savedAnswer(answers, question).trim() ? 'answered' : 'open';
}

function answerActionLabel(stateName) {
  if (stateName === 'waiting') return uiText('Reading saved answers…');
  return stateName === 'answered' ? uiText('Edit answer') : uiText('Write answer');
}

function authorQuestionCard(question, options = {}) {
  const evidence = (question.measured_evidence || []).filter(item =>
    item && typeof item === 'object' && item.value);
  const context = (question.modelled_context || []).filter(item => item && item.value);
  const canMap = Number.isFinite(Number(question.map_focus?.lat))
    && Number.isFinite(Number(question.map_focus?.lon));
  const answer = answerState(question);
  const actions = [
    canMap ? authorQuestionActionLink('map', question.id, uiText('Show on map')) : '',
    authorQuestionActionLink('edit', question.id, answerActionLabel(answer)),
  ].filter(Boolean).join('');
  return `<div class="author-question-card${options.compact ? ' is-compact' : ''}${answer === 'answered' ? ' is-answered' : ''}">
<h3>${escapeHtml(question.question || uiText('What remains undecided?'))}</h3>
${question.why_now ? `<p>${escapeHtml(question.why_now)}</p>` : ''}
${!options.compact && evidence.length ? `<div class="author-question-evidence">${evidence.map(item =>
    `<span><strong>${escapeHtml(item.label || uiText('Evidence'))}</strong>${escapeHtml(item.value)}</span>`).join('')}</div>` : ''}
${!options.compact && context.length ? `<p data-i18n="Modelled or authored context · not measured production">Modelled or authored context · not measured production</p><div class="author-question-evidence">${context.map(item =>
    `<span><strong>${escapeHtml(item.label || uiText('Context'))}</strong>${escapeHtml(item.value)}</span>`).join('')}</div>` : ''}
<div class="author-question-actions">${actions}</div>
</div>`;
}

function generateAuthorQuestionsMarkdown(lore) {
  const questions = lore.author_questions || [];
  if (!questions.length) return `
# ${uiText('Questions this world raises')}

> ${uiText('No questions for this world yet.')}
  `;
  const grouped = new Map();
  questions.forEach(question => {
    const realm = authorQuestionRealm(question, lore);
    if (!grouped.has(realm)) grouped.set(realm, []);
    grouped.get(realm).push(question);
  });
  return `
# ${uiText('Questions this world raises')}

> ${uiText('An answer becomes canon when you save it.')}

${[...grouped.entries()].map(([realm, rows]) => `## [[${realm}]]

${rows.map(row => authorQuestionCard(row)).join('\n\n')}`).join('\n\n')}
  `;
}

function authorQuestionById(questionId) {
  return (state.activeWorldData?.lore?.author_questions || [])
    .find(question => String(question.id) === String(questionId));
}

async function showAuthorQuestionOnMap(questionId) {
  const question = authorQuestionById(questionId);
  const focus = question?.map_focus || {};
  if (!question || !Number.isFinite(Number(focus.lat))
      || !Number.isFinite(Number(focus.lon))) return;
  await loadWorldExploration();
  setLoreOverlayEnabled(true);
  focusWorldMapCoordinate(Number(focus.lat), Number(focus.lon), 'relief', false);
  const feature = (state.loreMapData?.features || []).find(row =>
    (focus.feature_id && String(row.id) === String(focus.feature_id))
    || (focus.name && String(row.name).toLowerCase() === String(focus.name).toLowerCase()));
  if (feature) scheduleFrame(() => openLoreFeature(feature.id));
};

/* Write the answer where the question is. The card carries the evidence,
   the prompt, the answer and its saved state together; the full Lore
   editor stays one link away for everything else. Both await the same
   durable note operation before reporting a saved answer.
   The card's actions are links the Compendium browser delegates back here,
   so this module wires no listeners of its own. */
function inlineAnswerHost(question) {
  const link = doc.querySelector?.(
    `#dossier-content a[href="#atlas-question-edit-${encodeURIComponent(question.id)}"]`);
  const actions = link?.closest?.('.author-question-actions');
  return { actions, card: actions?.closest?.('.author-question-card') };
}

/* Bring every answer action on the page up to date with what is known of
   the saved answers, and put back any answer form a redraw of the page
   took away, draft and status as they were. The Compendium calls this
   after each page it draws, and the Lore editor once the answers are read. */
function syncAnswerActions(host = doc.getElementById?.('dossier-content')) {
  if (!host?.querySelectorAll) return;
  host.querySelectorAll('a[href^="#atlas-question-edit-"]').forEach(link => {
    const id = decodeURIComponent(link.getAttribute('href').slice('#atlas-question-edit-'.length));
    const question = authorQuestionById(id);
    if (!question) return;
    const answer = answerState(question);
    link.textContent = answerActionLabel(answer);
    if (answer === 'waiting') link.setAttribute('aria-disabled', 'true');
    else link.removeAttribute('aria-disabled');
    link.closest?.('.author-question-card')?.classList.toggle('is-answered', answer === 'answered');
  });
  for (const [id, form] of openAnswerForms) {
    if (form.dataset.worldId !== String(state.activeWorldId || '')) {
      openAnswerForms.delete(id);
      continue;
    }
    if (form.isConnected) continue;
    const question = authorQuestionById(id);
    const { actions, card } = question ? inlineAnswerHost(question) : {};
    if (!card || card.querySelector('.author-answer')) continue;
    actions.insertAdjacentElement('afterend', form);
  }
}

function openInlineAnswer(question, slug) {
  const { actions, card } = inlineAnswerHost(question);
  if (!card || !saveNote) return false;
  card.querySelector('.author-answer')?.remove();
  const existing = savedAnswer(savedAnswers(), question);
  const id = encodeURIComponent(question.id);
  const form = doc.createElement('div');
  form.className = 'author-answer';
  form.dataset.questionId = String(question.id);
  form.dataset.worldId = String(state.activeWorldId || '');
  // The saved answer this form was opened on: its save replaces that and
  // nothing else (web/lore-editor.js saveNote).
  form.dataset.answerBase = existing;
  form.innerHTML = `
    <label class="author-answer-field">
      <span data-i18n="Your answer">Your answer</span>
      <textarea rows="4" data-author-answer-text placeholder="Decide it here" data-i18n-attrs="placeholder"></textarea>
    </label>
    <div class="author-answer-actions">
      <a class="btn btn-primary btn-sm" href="#atlas-answer-save-${id}" data-i18n="Save answer">Save answer</a>
      <a class="btn btn-ghost btn-sm" href="#atlas-answer-cancel-${id}" data-i18n="Cancel">Cancel</a>
      <a class="author-question-action" href="#atlas-answer-full-${id}" data-i18n="Open the full editor">Open the full editor</a>
      <span class="side-note" role="status" aria-live="polite" data-author-answer-status>${existing ? escapeHtml(uiText('Answered before; editing that answer.')) : ''}</span>
    </div>`;
  const text = form.querySelector('[data-author-answer-text]');
  text.value = existing || `## ${question.question || uiText('Author decision')}\n\n`;
  actions.insertAdjacentElement('afterend', form);
  openAnswerForms.set(String(question.id), form);
  scheduleFrame(() => {
    form.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    text.focus();
    text.setSelectionRange(text.value.length, text.value.length);
  });
  return true;
}

/* One of the inline card's actions, by name: save, cancel or full. */
async function handleInlineAnswer(action, questionId) {
  const question = authorQuestionById(questionId);
  if (!question) return false;
  const slug = answerSlug(question);
  const { card } = inlineAnswerHost(question);
  const form = card?.querySelector?.('.author-answer');
  if (form?.dataset.saving === 'true') return true;
  if (action === 'cancel' || action === 'full') {
    form?.remove();
    openAnswerForms.delete(String(question.id));
    if (action === 'full') openLoreEditorForQuestion(question, slug);
    return true;
  }
  if (action !== 'save' || !form) return false;
  if (!saveNote) return false;
  const input = form.querySelector('[data-author-answer-text]');
  const status = form.querySelector('[data-author-answer-status]');
  form.dataset.saving = 'true';
  form.setAttribute('aria-busy', 'true');
  input.readOnly = true;
  form.querySelectorAll('a').forEach(link => link.setAttribute('aria-disabled', 'true'));
  if (status) status.textContent = uiText('Saving…');
  let result;
  try {
    // A form that does not know which saved answer it opened on (none
    // opened here does) replaces nothing.
    const base = form.dataset.answerBase;
    result = typeof base === 'string'
      ? await saveNote(slug, input.value, { replaces: base })
      : { ok: false, error: uiText('The saved answers are still being read. Try again in a moment.') };
  } catch (error) {
    result = { ok: false, error: error.message };
  } finally {
    delete form.dataset.saving;
    form.removeAttribute('aria-busy');
    input.readOnly = false;
    form.querySelectorAll('a').forEach(link => link.removeAttribute('aria-disabled'));
  }
  if (status) status.textContent = result.ok
    ? uiText('Saved with the world; it survives regeneration.')
    : uiText('Not saved. {reason} Your draft is still here.', {reason: result.error || uiText('Please try again.')});
  if (result.ok) {
    // The next save from this form replaces what this one saved.
    form.dataset.answerBase = input.value;
    card.classList.add('is-answered');
    syncAnswerActions();
  }
  return true;
}

function openAuthorQuestionEditor(questionId) {
  const question = authorQuestionById(questionId);
  if (!question) return;
  // Not before the saved answers are read: the action says so meanwhile.
  if (!savedAnswers()) return;
  const slug = answerSlug(question);
  if (openInlineAnswer(question, slug)) return;
  openLoreEditorForQuestion(question, slug);
}

function openLoreEditorForQuestion(question, slug) {
  const target = question.override_target || {};
  const realm = (state.activeWorldData?.lore?.realms || []).find(row =>
    String(row.id) === String(target.id || question.realm_id)
    || String(row.name) === String(target.name || question.realm_name));
  const editor = doc.getElementById('lore-editor');
  const realmSelect = doc.getElementById('le-realm-select');
  const slugInput = doc.getElementById('le-note-slug');
  const noteInput = doc.getElementById('le-note-text');
  if (!editor || !slugInput || !noteInput) return;
  editor.open = true;
  if (realm && realmSelect) realmSelect.value = realm.id || realm.name;
  slugInput.value = slug;
  noteInput.value = savedAnswer(savedAnswers(), question)
    || `## ${question.question || uiText('Author decision')}\n\n`;
  scheduleFrame(() => {
    editor.scrollIntoView({ behavior: 'smooth', block: 'start' });
    noteInput.focus();
    noteInput.setSelectionRange(noteInput.value.length, noteInput.value.length);
  });
};

function generateOverviewMarkdown(lore) {
  const questions = lore.author_questions || [];
  const presentation = politicalPresentation(lore);
  const detailedNames = new Set(presentation.detailed.map(realm => realm.name));
  const interpretations = (lore.interpretation_alternatives || [])
    .filter(item => detailedNames.has(item.subject));
  const questionPreview = previewQuestions(questions, lore);
  return `
# ${lore.world_name}

${questions.length ? `## ${uiText('Questions this world raises')}

${questionPreview.map(question => authorQuestionCard(question, { compact: true })).join('\n\n')}

${viewLink('questions', uiText('Open all {count} measured author questions', {count: questions.length}))}` : ''}
${worldLoreMarkdown()}
## ${presentation.compact.length ? uiText('Promoted realms') : uiText('Sovereign realms')}
${presentation.detailed.map(r => kv([
  [`[[${r.name}]]`, uiText('{government} · capital [[{capital}]] · [[{culture}]]', {government: governmentWord(r) || uiText('Realm'), capital: r.capital, culture: r.culture_name})],
])).join('')}

${presentation.compact.length ? `## ${uiText('Other polities')}

${presentation.compact.map(r => `- **${r.name}** — ${uiText('capital [[{capital}]] · {government}', {capital: r.capital, government: governmentWord(r) || uiText('Realm')})}`).join('\n')}` : ''}

## ${uiText('Cultures')}
${lore.cultures.map(c => kv([
  [`[[${c.name}]]`, `${cultureWord(c, 'archetype')} — ${cultureWord(c, 'environment')}`],
])).join('')}

${interpretations.length ? `## ${uiText('Interpretations, not destiny')}
${interpretations.map(item => `- **${item.subject}:** ${uiText('suggested {suggestion}; alternatives include {alternatives}.', {
    suggestion: uiText(item.current_suggestion),
    alternatives: (item.alternatives || []).map(option => uiText(option.type || option)).join(', ')})}`).join('\n')}` : ''}

## ${uiText('Elsewhere in the Compendium')}
${kv([
  [viewLink('timeline', uiText('History')), state.historicalMapData && state.historicalMapData.worldId === state.activeWorldId
    ? uiText('{count} eras', {count: state.historicalMapData.eras.length}) : uiText('Eras and events')],
  [viewLink('religions', uiText('Religions')), uiText('{count} faiths', {count: (lore.religions || []).length})],
  [viewLink('species', uiText('Species & creatures')), uiText('Creatures, and where species live')],
  [viewLink('trade', uiText('Trade')), uiText('Resources, roads and sea lanes')],
  [viewLink('places_of_power', uiText('Places of power')), uiText('{count} places', {count: lore.places_of_power ? lore.places_of_power.length : 0})],
  [viewLink('story_hooks', uiText('Story hooks')), uiText('{count} hooks', {count: (lore.story_hooks || []).length})],
  [viewLink('lore', uiText('Your lore')), uiText('Everything you imported or wrote')],
])}
  `;
}

function generateNotesMarkdown(lore) {
  const notes = Object.entries(lore.author_notes || {});
  const focus = state.canonPlace;
  const back = focus?.worldId === state.activeWorldId
    ? `<a href="#atlas-canon-place">${escapeHtml(uiText('Back to {place} on the map', {place: focus.subject || uiText('the selected place')}))}</a>\n\n` : '';
  if (!notes.length) return `# ${uiText('Your canon')}\n\n` + back
    + `${uiText('No decisions yet.')}\n\n` + viewLink('questions', uiText('Choose a question to answer'));
  const questions = new Map((lore.author_questions || []).map(question => [
    question.override_target?.note_slug, question,
  ]));
  const pages = notes.map(([slug, value]) => {
    const text = String(value || '').trim();
    const firstHeading = text.match(/^#{1,6}\s+([^\n]+)\n?/);
    const question = questions.get(slug);
    const title = question
      ? `${question.realm_name ? question.realm_name + ': ' : ''}${question.question}`
      : firstHeading?.[1] || slug.replace(/[_-]+/g, ' ');
    const body = firstHeading && (!question || firstHeading[1] === question.question)
      ? text.slice(firstHeading[0].length).trim() : text;
    // Keep fenced Markdown examples literal while nesting document headings.
    let fence = null;
    const nested = body.split('\n').map(line => {
      const marker = line.match(/^\s*(`{3,}|~{3,})/);
      if (marker) {
        if (!fence) fence = marker[1];
        else if (marker[1][0] === fence[0] && marker[1].length >= fence.length) fence = null;
      }
      return !fence && /^#{1,2}\s/.test(line) ? '### ' + line.replace(/^#+\s+/, '') : line;
    }).join('\n');
    return `## ${escapeHtml(title)}\n\n${nested}`;
  });
  return `# ${uiText('Your canon')}\n\n` + back
    + `> ${uiText('Your decisions, kept with the world and included in the illustrated vault.')}\n\n`
    + pages.join('\n\n---\n\n');
}

/* The drawn plan of a realm's capital, when the world has one. Images only
   ever point at this world's own files, which is what the Compendium allows. */
function cityPlanFigure(world, capital, figures) {
  const plans = world?.summary?.city_plans || world?.city_plans || [];
  const worldId = world?.id || world?.world_id;
  const wanted = String(capital || '').trim().toLowerCase();
  const plan = Array.isArray(plans) && worldId && wanted
    ? plans.find(row => String(row?.name || '').trim().toLowerCase() === wanted) : null;
  if (!plan || !plan.path || !Array.isArray(figures)) return '';
  // The inline figure is a 720-pixel preview; the full sheet lives in the
  // CartoVox. The image itself is restored by the browser from this record, so
  // no markdown -- imported or generated -- ever carries an image tag.
  const index = figures.push({
    src: `/api/worlds/${encodeURIComponent(worldId)}/plate-preview/${plan.path}?w=720`,
    alt: uiText('City plan of {name}', {name: plan.name}),
    caption: plan.why ? uiText('City plan of {name} — {why}. Open the Atlas tab for the full sheet.', {name: plan.name, why: plan.why})
      : uiText('City plan of {name}. Open the Atlas tab for the full sheet.', {name: plan.name}),
  }) - 1;
  return `\n[${uiText('City plan of {name}', {name: plan.name})}](#atlas-figure-${index})\n`;
}

/* A realm's coat of arms (world/heraldry.py), from the world's own files. */
function armsFigure(world, realm, figures) {
  const rows = world?.summary?.arms || [];
  const worldId = world?.id || world?.world_id;
  const arms = Array.isArray(rows) && worldId ? rows.find(row => row?.id === realm?.id) : null;
  if (!worldId || !Array.isArray(figures)) return '';
  let flagFigure = '';
  const flag = (world?.summary?.flags || []).find(row => row?.id === realm?.id);
  if (flag?.path) {
    const index = figures.push({src: `/api/worlds/${encodeURIComponent(worldId)}/file/${flag.path}`,
      alt: uiText('Flag of {name}', {name: realm.name}), caption: uiText('Flag of {name}', {name: realm.name})}) - 1;
    flagFigure = `\n[${uiText('Flag of {name}', {name: realm.name})}](#atlas-figure-${index})\n`;
  }
  if (!arms || !arms.path) return flagFigure;
  const index = figures.push({
    src: `/api/worlds/${encodeURIComponent(worldId)}/file/${arms.path}`,
    alt: uiText('Arms of {name}', {name: realm.name}),
    caption: arms.blazon
      ? uiText('Arms of {name}: {blazon}', {name: realm.name, blazon: globalThis.AtlasInterfaceLanguage?.blazon?.(arms) ?? arms.blazon})
      : uiText('Arms of {name}', {name: realm.name}),
  }) - 1;
  return flagFigure + `\n[${uiText('Arms of {name}', {name: realm.name})}](#atlas-figure-${index})\n`;
}

function generateRealmsMarkdown(lore, world) {
  const presentation = politicalPresentation(lore);
  const figures = [];
  const markdown = realmsMarkdownBody(lore, world, presentation, figures);
  return figures.length ? { markdown, actions: [], figures } : markdown;
}

function realmsMarkdownBody(lore, world, presentation, figures) {
  return `
# ${uiText('Realms and geopolitics')}

${presentation.detailed.map(r => {
    const motto = loreFieldValue(r, 'motto');
    const ruler = r.ruler || {};
    const rulerName = loreFieldValue(ruler, 'name');
    const personality = loreFieldValue(ruler, 'personality');
    const motive = loreFieldValue(ruler, 'secret_motive');
    const rulerSummary = [rulerName, personality].filter(Boolean).join(' — ');
    const rulerPrompt = personality === null && motive === null
      ? authorPrompt('What demeanor and private aim should this ruler carry?') : '';
    return `
## [[${r.name}]]
${armsFigure(world, r, figures)}
${motto ? `*${motto}*` : ''}

${historyMarkdown(r)}

${kv([
  [uiText('Government'), loreFieldValue(r, 'government_type') && governmentWord(r)],
  [uiText('Capital'), `[[${r.capital}]]`],
  [uiText('Culture'), `[[${r.culture_name}]]`],
  [uiText('Ruler'), rulerSummary],
  [uiText('Ambition'), motive ? `<em>${motive}</em>` : null],
  [uiText('Strength'), r.strategic_strength],
  [uiText('Weakness'), r.strategic_vulnerability],
  [uiText('Mapped neighbours'), (r.neighbours || []).map(a => `[[${a}]]`).join(', ') || null],
  ...realmRelations(r),
])}
${cityPlanFigure(world, r.capital, figures)}
${rulerPrompt}

${governmentDesignMarkdown(r)}

${governmentAlternativesMarkdown(r)}

${r.disputes && r.disputes.length ? `**${r.field_status?.disputes === 'author' ? uiText('Authored disputes') : uiText('Dispute suggestions · not established')}**\n` + r.disputes.map(d => `- ${d}`).join('\n') : ''}
`;
  }).join('\n')}

${presentation.compact.length ? `## ${uiText('Other polities')}

> ${uiText('Promote one in the Lore editor for a full section.')}

${presentation.compact.map(r => `- **${r.name}** — ${uiText('capital [[{capital}]] · {government} · {share}% of land outside lakes', {
    capital: r.capital, government: governmentWord(r) || uiText('Realm'), share: decimalText(Number(r.territory_share_pct || 0).toFixed(1))})}\n  - ${r.strategic_vulnerability || r.strategic_strength || uiText('Measured frontier')}`).join('\n')}` : ''}
${authoredLoreMarkdown(['faction'], 'Your factions')}
  `;
}

function governmentDesignMarkdown(realm) {
  if (!realm?.government) return '';
  const rows = (Array.isArray(realm.government_design?.display_rows)
    ? realm.government_design.display_rows : [])
    .filter(row => row && typeof row.label === 'string'
      && typeof row.value === 'string' && row.value.trim());
  if (!rows.length) return `> ${uiText('Government design: saved choices need review in the realm roster.')}`;
  return `### ${uiText('Government design')}\n\n> ${uiText('Your chosen origin, values and institutions.')}\n\n${kv(
    rows.map(row => [escapeHtml(row.label), escapeHtml(row.value)
      .replace(/\n/g, '<br>')]))}`;
}

// A culture's prompt asks about the life its own hearth gives it, so seven
// cultures do not all ask the same question (world/lore.py KIND_LABEL keys).
const CULTURE_PROMPTS = {
  'river-valley irrigation': 'Who opens the sluices when the flood comes, and how do these people bury their dead where every dry field is precious?',
  'rain-fed agrarian heartland': 'What does a bad harvest cost here, who goes hungry first, and what is sworn over the furrow at sowing?',
  'maritime / archipelagic': 'What do these people owe the sea, how do they mourn the drowned, and who may captain a ship?',
  'steppe margin / pastoral': 'How is a herd counted and inherited, where do the moving camps winter, and who settles quarrels over grazing?',
  'highland basin': 'What do the passes mean to these clans, how do they keep a feud, and what is built to last a mountain winter?',
  'monsoon delta': 'How do these people live with the river moving under their houses, and what is done when the floods come late?',
  'cold margin / hunting and herding': 'How do these people get through the dark months, what is shared and what is hoarded, and how is a hunter honoured?',
};

function culturePrompt(culture) {
  const kind = String(culture?.environment || '');
  return CULTURE_PROMPTS[kind]
    || "How do this culture's measured climate and terrain shape daily life, warfare, and burial?";
}

function generateCulturesMarkdown(lore) {
  return `
# ${uiText('Cultures')}

${(lore.cultures || []).map(c => {
    const societyFields = [
      ['Architecture', 'architecture'], ['Dress', 'attire'],
      ['Diet', 'diet'], ['Taboos', 'taboos'], ['War', 'military'],
      ['Burial', 'burial'],
    ];
    const society = societyFields.map(([label, field]) =>
      [uiText(label), loreFieldValue(c, field)]).filter(([, value]) => value !== null);
    const societyBlock = society.length
      ? kv(society)
      : authorPrompt(culturePrompt(c));
    return `
## [[${c.name}]]

> ${c.philosophy}

${kv([
  [uiText('Archetype'), cultureWord(c, 'archetype')],
  [uiText('Hearth'), `[[${c.primary_hearth}]]`],
  [uiText('Environment'), cultureWord(c, 'environment')],
])}

${historyMarkdown(c)}

${societyBlock}
`;
  }).join('\n')}
  `;
}

function generateTimelineMarkdown() {
  // The text export reads the same active line as the interactive History page.
  const history = state.historicalMapData;
  const eras = history?.worldId === state.activeWorldId ? history?.eras || [] : [];
  return [
    `# ${uiText('History')}`,
    ...eras.map(era => [
      `## ${escapeHtml(era.title || uiText('Untitled era'))}`,
      era.summary ? `*${escapeHtml(era.summary)}*` : '',
      ...(era.events || []).map(event => {
        const year = event.year == null ? '' : `**${event.year}** — `;
        return `- ${year}${escapeHtml(event.title)}${event.description ? ' — ' + escapeHtml(event.description) : ''}`;
      }),
    ].filter(Boolean).join('\n\n')),
    authoredLoreMarkdown(['era', 'event'], 'Your eras and events'),
  ].filter(Boolean).join('\n\n');
}

function generateReligionsMarkdown(lore) {
  return `
# ${uiText('Religions')}

${uiText('The faiths of this world, and the questions the world left for you to answer.')}

${(lore.religions || []).length ? '' : uiText('This world has no recorded faiths. Add a faith to begin.')}

${(lore.religions || []).map(r => {
    const commandment = loreFieldValue(r, 'commandment');
    const symbol = loreFieldValue(r, 'holy_symbol');
    const suggestions = (r.symbol_suggestions || [])
      .filter(row => row && typeof row === 'object' && row.suggestion);
    const evidence = (r.measured_basis || [])
      .filter(row => row && typeof row === 'object' && row.value);
    const hasDoctrine = Boolean(loreFieldValue(r, 'primary_doctrine'));
    const faithPrompt = r.author_question
      ? `> **${hasDoctrine ? uiText('Author question:') : uiText('Author decision · awaiting acceptance:')}** ${r.author_question}`
      : commandment === null && symbol === null
      ? authorPrompt('What symbol and binding practice make this faith recognisable?') : '';
    return `
## [[${r.name}]]

${r.description || ''}

${r.parent_ids?.length ? `**${uiText('Origins:')}** ${r.parent_ids.map(id=>(lore.religions||[]).find(parent=>parent.id===id)?.name||id).join(', ')}` : ''}

${commandment ? `> “${commandment}”` : ''}

${faithPrompt}

${r.focus_suggestion ? `**${uiText('Constrained focus suggestion · not canon')}**\n\n${r.focus_suggestion}` : ''}

${evidence.length ? `**${uiText('Brief and map evidence')}**\n${evidence.map(row => `- **${row.label || uiText('Evidence')}:** ${row.value}`).join('\n')}` : ''}

${kv([
  [uiText('Kind'), r.kind],
  [uiText('Domain'), loreFieldValue(r, 'domain')],
  [uiText('Symbol'), symbol],
  [uiText('Priesthood'), loreFieldValue(r, 'clergy_title')],
  [uiText('Creed'), loreFieldValue(r, 'primary_doctrine')],
])}

${symbol === null && suggestions.length ? `**${uiText('Symbol suggestions · not canon')}**\n${suggestions.map(row => `- ${row.suggestion} — ${row.basis || ''}`).join('\n')}` : ''}

${historyMarkdown(r)}
`;
  }).join('\n')}
${authoredLoreMarkdown(['faith'], 'Your faiths')}
  `;
}

/* The coins each realm strikes (world/coinage.py, GET coinage), read once
   for the world as it is saved and drawn when they arrive, as the vault's
   Trade page lists them (world/codex.py _write_trade). */
const CODEX_COIN_REALMS = 24;
const coinCache = { world: null, worldData: null, rows: null, pending: null };

function realmCoins() {
  const world = state.activeWorldId;
  if (!world || typeof request !== 'function') return null;
  if (coinCache.world === world && coinCache.worldData === state.activeWorldData) return coinCache.rows;
  if (coinCache.pending && coinCache.world === world) return coinCache.rows;
  Object.assign(coinCache, { world, worldData: state.activeWorldData, rows: coinCache.world === world ? coinCache.rows : null });
  const job = request(`/api/worlds/${encodeURIComponent(world)}/coinage?limit=${CODEX_COIN_REALMS}`)
    .then(response => (response.ok ? response.json() : null))
    .then(body => {
      if (coinCache.world !== world) return;
      coinCache.rows = Array.isArray(body?.realms) ? body.realms : [];
      if (state.activeWorldId === world && state.activeCodexView === 'trade') renderActiveCodexView();
    })
    .catch(() => { if (coinCache.world === world) coinCache.rows = []; })
    .finally(() => { if (coinCache.pending === job) coinCache.pending = null; });
  coinCache.pending = job;
  return coinCache.rows;
}

function coinsHtml(rows) {
  if (!rows?.length) return '';
  const items = rows.filter(row => (row.coins || []).length).map(row => {
    const coins = row.coins;
    const said = coins.map((coin, index) => {
      const next = coins[index + 1];
      const worth = coin.of_next && next ? `, ${coin.of_next} ${next.name}` : '';
      return `${escapeHtml(coin.name)} (${escapeHtml(uiText(coin.metal))}${escapeHtml(worth)})`;
    }).join(' · ');
    return `<li><strong>${escapeHtml(row.realm?.name || '')}</strong>: ${said}</li>`;
  });
  return items.length ? `<p><strong>${escapeHtml(uiText('Coins'))}</strong></p><ul class="codex-coins">${items.join('')}</ul>` : '';
}

function marketPricesMarkdown(lore, actionTargets) {
  const markets = lore.markets || [];
  if (!markets.length) return '';

  const lotGaps = new Set();
  let missingRoute = false;
  const currency = markets.find(market => market.currency?.name)?.currency;
  const rows = markets.map(market => {
    const prices = Object.entries(market.prices || {}).map(([good, price]) => {
      const quote = price.suggested_currency;
      const label = goodWord(good, lore);
      if (!currency?.bases?.[good] && !lore.own_goods?.some(row => row.id === good && row.unit)
          && quote?.amount == null) lotGaps.add(good);

      let text;
      if (quote?.amount != null) {
        text = uiText('{amount} per {basis}', {amount: `${quote.amount} ${quote.name}`, basis: quote.basis});
      } else if (price.price != null) {
        text = uiText('{price} relative index ({word})', {price: price.price, word: uiText(`${price.word}|price`)});
      } else {
        missingRoute = true;
        text = price.method === 'beyond_reach'
          ? uiText('Unpriced because the producer is beyond market reach.')
          : uiText('unpriced (no recorded route)');
      }
      return `<li>${escapeHtml(uiText('{good}: {price}', {good: label, price: text}))}</li>`;
    }).join('');
    return prices ? `<h3>${escapeHtml(market.name)}</h3><ul>${prices}</ul>` : '';
  }).join('');
  if (!rows) return '';

  const priceInput = (entityId, label) => trustedActionLink(actionTargets,
    {uiAction: 'open-market-price-input', entityId}, escapeHtml(label), 'btn btn-ghost btn-sm');
  const missing = [];
  if (!currency?.name) missing.push(priceInput('name', uiText('Currency unit name')));
  if (!(Number(currency?.per_index) > 0)) {
    missing.push(priceInput('scale', uiText('Currency units per relative index (defaults to 1)')));
  }
  for (const good of lotGaps) {
    missing.push(priceInput(`lot:${good}`, uiText('Price basis for {good}', {good: goodWord(good, lore)})));
  }
  if (missingRoute) {
    missing.push(`${escapeHtml(uiText('A recorded route from the market to a producer within reach.'))} ${trustedActionLink(actionTargets,
      {uiAction: 'open-market-route-editor'}, escapeHtml(uiText('Draw a road')), 'btn btn-ghost btn-sm')}`);
  }
  return `## ${uiText('Suggested market prices')}

${uiText('Currency amounts are estimates based on routes and your price settings.')}

${missing.length ? `<h3>${escapeHtml(uiText('Missing inputs for currency amounts'))}</h3><ul class="codex-price-inputs">${missing.map(item => `<li>${item}</li>`).join('')}</ul>` : ''}

${rows}`;
}

function generateTradeMarkdown(lore, actionTargets = []) {
  const t = lore.trade || {};
  const currency = loreFieldValue(t, 'currency_system');
  const resources = t.resources || [];
  const routes = t.routes || [];
  const drawn = t.drawn_routes || [];
  return `
# ${uiText('Trade and economy')}

${currency
    ? kv([[uiText('Currency'), currency]])
    : authorPrompt("What medium of exchange fits this world's connections and goods?")}

${coinsHtml(realmCoins())}

${marketPricesMarkdown(lore, actionTargets)}

${resources.length ? `## ${tradeSection(t, 'resources')[0]}

${tradeSection(t, 'resources')[1]}

| ${uiText('Resource')} | ${uiText('Category')} | ${uiText('Where')} | ${uiText('What it is for')} |
|---|---|---|---|
${resources.map(r => `| **${r.name}** | ${r.category} | ${r.location} | ${r.use} |`).join('\n')}` : ''}

${routes.length ? `## ${tradeSection(t, 'routes')[0]}

${tradeSection(t, 'routes')[1]}

| ${uiText('Route')} | ${uiText('From')} | ${uiText('To')} | ${uiText('Cargo')} | ${uiText('Hazard')} |
|---|---|---|---|---|
${routes.map(rt => `| **${rt.name}** | [[${rt.origin}]] | [[${rt.destination}]] | ${loreFieldValue(rt, 'goods_traded') || uiText('Not recorded')} | ${loreFieldValue(rt, 'major_hazard') || uiText('Not assessed')} |`).join('\n')}` : ''}

${drawn.length ? `## ${uiText('Drawn trade routes')}

<ul>${drawn.map(route => `<li><strong>${escapeHtml(route.title)}</strong>${route.notes ? `<p>${escapeHtml(route.notes)}</p>` : ''}</li>`).join('')}</ul>` : ''}
  `;
}

function generatePlacesMarkdown(lore) {
  return `
# ${uiText('Places of power')}

${(lore.places_of_power || []).map(p => {
    const relic = loreFieldValue(p, 'rumored_relic');
    return `
## [[${p.name}]]

> ${p.origin_legend}

${kv([
  [uiText('Phenomenon'), p.kind],
  [uiText('Position'), p.location],
  [uiText('Extent'), displayUnit('area-km2', p.extent_km2, 0)],
  [uiText('Manifestation'), p.supernatural_phenomenon],
  [uiText('Rumoured relic'), relic],
])}

${relic === null
    ? authorPrompt('What, if anything, can be recovered from this place?') : ''}
`;
  }).join('\n')}
${authoredLoreMarkdown(['phenomenon', 'magic'], 'Your phenomena, magic and laws')}
  `;
}

function generateHooksMarkdown(lore) {
  return `
# ${uiText('Story hooks')}

${(lore.story_hooks || []).length ? '' : uiText('No story hooks recorded yet.')}

${(lore.story_hooks || []).map((h, i) => `
## ${i + 1}. ${h.title}

> ${h.synopsis}

${Array.isArray(h.causal_chain) && h.causal_chain.length ? `**${uiText('Measured causal chain')}**

${h.causal_chain.map((step, index) =>
    `${index + 1}. **${step.label || uiText('Step {number}', {number: index + 1})}** — ${step.detail || ''}`
  ).join('\n')}
` : ''}
${h.author_question ? `**${uiText('Author question:')}** ${h.author_question}
` : ''}

${kv([
  [uiText('Category'), loreFieldValue(h, 'category')],
  [uiText('Factions'), loreFieldValue(h, 'factions_involved')],
  [uiText('Location'), loreFieldValue(h, 'key_location')
    ? `[[${loreFieldValue(h, 'key_location')}]]` : null],
])}
`).join('\n')}
  `;
}

function trustedActionLink(actionTargets, action, bodyHtml, className = '') {
  const index = actionTargets.push(action) - 1;
  const classAttribute = className
    ? ` class="${escapeHtml(className)}"` : '';
  return `<a href="#atlas-action-${index}"${classAttribute}>${bodyHtml}</a>`;
}

let reviewName = null;
function generateNamingStudio(world, actionTargets = []) {
  const registry = world?.summary?.name_registry || world?.name_registry || {};
  const records = registry.records || [];
  state.nameBatchSource = {world: state.activeWorldId, revision: world?.names_revision};
  if (!records.length) return `# ${uiText('Naming studio')}\n\n${uiText('Generate or re-simulate this world once to build its stable name registry.')}`;
  const audit = registry.audit || {};
  const important = records.filter(r => r.scope === 'major' ||
    ['continents', 'realms', 'oceans', 'powers'].includes(r.type));
  const hasSeverity = (record, severity) =>
    (record.conflicts || []).some(conflict => conflict.severity === severity);
  const groups = [
    { id: 'famous-review', title: uiText('Author review · famous-name matches'),
      records: records.filter(record => (record.review_warnings || []).length) },
    { id: 'major-high', title: uiText('High priority · major names'),
      records: records.filter(record => record.scope === 'major' && hasSeverity(record, 'high')) },
    { id: 'local-high', title: uiText('High priority · local names'),
      records: records.filter(record => record.scope === 'local' && hasSeverity(record, 'high')) },
    { id: 'major-medium', title: uiText('Review · major names'),
      records: records.filter(record => record.scope === 'major' && !hasSeverity(record, 'high') && hasSeverity(record, 'medium')) },
    { id: 'local-medium', title: uiText('Review · local names'),
      records: records.filter(record => record.scope === 'local' && !hasSeverity(record, 'high') && hasSeverity(record, 'medium')) },
  ];
  const usedNames = new Set(records.map(record => String(record.canonical || '').toLowerCase()));
  // Famous-name matches need an explicit keep/replace decision; they should
  // never be swept into the automatic reader-confusion batch.
  state.nameBatchSuggestions = groups.filter(group =>
    ['major-high', 'local-high'].includes(group.id)).flatMap(group => group.records)
    .filter(record => record.status !== 'locked')
    .map(record => {
      // A Deep Time history's supercontinent names are offered, never given.
      const alternative = (record.alternatives || []).find(item =>
        item.name && item.source !== 'deep_time' && !usedNames.has(String(item.name).toLowerCase()));
      if (!alternative) return null;
      usedNames.add(String(alternative.name).toLowerCase());
      return { entity_id: record.id, selected: alternative.name,
               current: record.canonical, scope: record.scope };
    }).filter(Boolean);
  const recordCard = record => `<article class="name-record ${(record.conflicts?.length || record.review_warnings?.length) ? 'has-conflict' : ''}">
<span class="eyebrow">${escapeHtml(record.type)} · ${escapeHtml(record.scope)} · ${escapeHtml(record.feature_id)}</span>
<h3>${escapeHtml(record.canonical)}</h3>
<p>${record.gloss ? escapeHtml(record.gloss) : escapeHtml(uiText('Meaning not yet recorded'))}${
  record.meaning_source === 'author' ? ` <em>${escapeHtml(uiText('(your meaning)'))}</em>` : ''} ${
  record.language ? `· ${escapeHtml(record.language)}` : ''} · ${trustedActionLink(actionTargets, {
    uiAction: 'name-meaning', entityId: record.id,
  }, escapeHtml(record.gloss ? uiText('Edit meaning') : uiText('Add meaning')), 'text-btn')}</p>
${record.replaced ? `<p>${Number.isInteger(record.since_year)
    ? escapeHtml(uiText('{name} took this name in year {year}', {name: record.replaced, year: record.since_year}))
    : escapeHtml(uiText('Replaced {name}', {name: record.replaced}))} · ${trustedActionLink(actionTargets, {
    uiAction: 'name-since', entityId: record.id,
  }, escapeHtml(Number.isInteger(record.since_year) ? uiText('Change year') : uiText('Date this name')), 'text-btn')}</p>` : ''}
${record.conflicts?.length ? `<div class="name-warning">${record.conflicts.map(c => `<span class="severity-${escapeHtml(c.severity)}">${escapeHtml(c.severity)} · ${escapeHtml(c.name)}</span>`).join('')}</div>` : ''}
${record.review_warnings?.length ? `<div class="name-warning">${record.review_warnings.map(w => `<span class="severity-medium">${escapeHtml(uiText('review · {message}', {message: w.message || uiText('Famous-name match requires author review.')}))}</span>`).join('')}</div>` : ''}
<div class="name-alternatives">${(record.alternatives || []).slice(0, 4).map(a =>
    trustedActionLink(actionTargets, {
      uiAction: 'preview-name', entityId: record.id, nameSuggestion: a.name,
    }, `<strong>${escapeHtml(a.name)}</strong><span>${escapeHtml(a.gloss || '')}${a.source === 'deep_time' ? ` · ${escapeHtml(uiText('from Deep Time'))}` : ''}</span>`)
  ).join('')}</div>
${record.review_warnings?.length ? trustedActionLink(actionTargets, {
    uiAction: 'lock-name', entityId: record.id,
    nameSuggestion: record.canonical,
  }, escapeHtml(uiText('Keep this name & mark reviewed')), 'btn btn-ghost btn-sm') : ''}
${trustedActionLink(actionTargets, {
    uiAction: 'lock-name', entityId: record.id,
  }, escapeHtml(uiText('Write my own & lock')), 'btn btn-ghost btn-sm')}
${trustedActionLink(actionTargets, {
    uiAction: 'name-by-meaning', entityId: record.id,
  }, escapeHtml(uiText('Name it by meaning')), 'btn btn-ghost btn-sm')}
</article>`;
  const groupedReview = groups.filter(group => group.records.length).map((group, index) => `<details class="name-review-group" ${index === 0 ? 'open' : ''}>
<summary><strong>${escapeHtml(group.title)}</strong><span>${group.records.length}</span></summary>
<div class="name-studio-grid">${group.records.slice(0, 40).map(recordCard).join('')}</div>
${group.records.length > 40 ? `<p class="name-review-overflow">${escapeHtml(uiText('Showing 40 of {count}.', {count: group.records.length}))}</p>` : ''}
</details>`).join('');
  const selected = reviewName && reviewName.worldId === state.activeWorldId
    ? records.find(record => record.id === reviewName.id) : null;
  const selection = selected ? `<section class="name-review-selection"><h2 data-i18n="From Project review">From Project review</h2>${recordCard(selected)}</section>` : '';
  const released = releasedNamesSection(world, actionTargets) + rebuildMentionsSection(world, actionTargets);
  return `# ${uiText('Naming studio')}

${selection}

${released}> ${uiText('Locked names survive regeneration.')}

${kv([
  [escapeHtml(uiText('Tracked names')), audit.total || records.length],
  [escapeHtml(uiText('Locked')), audit.locked || 0],
  [escapeHtml(uiText('Locked conflicts')), audit.locked_conflicts || 0],
  [escapeHtml(uiText('Exact collisions')), audit.exact_collisions || 0],
  [escapeHtml(uiText('Author review')), audit.review_required || 0],
  [escapeHtml(uiText('High · major')), audit.high_conflicts || 0],
  [escapeHtml(uiText('High · local')), audit.local_high_conflicts || 0],
])}

${groupedReview ? `<section class="name-review-dashboard">
  <div class="name-review-heading">
    <div><span class="eyebrow" data-i18n="Reader-confusion review">Reader-confusion review</span><h2 data-i18n="Resolve the important collisions first">Resolve the important collisions first</h2></div>
    ${state.nameBatchSuggestions.length ? trustedActionLink(actionTargets, {
      uiAction: 'apply-name-batch',
    }, escapeHtml(uiText('Apply {count} high-priority alternatives', {count: state.nameBatchSuggestions.length})), 'btn btn-primary btn-sm') : ''}
  </div>
  <p data-i18n="Batch suggestions never replace a locked name.">Batch suggestions never replace a locked name.</p>
  ${groupedReview}
</section>` : '<div class="world-health good"><span data-i18n="No reader-confusion groups need review.">No reader-confusion groups need review.</span></div>'}

## ${uiText('Major-name catalogue')}

<div class="name-studio-grid">
${important.slice(0, 60).map(recordCard).join('')}
</div>`;
}

// What each kind of named thing is called when a released name or note
// asks for another place of its kind.
const RELEASED_KINDS = {
  cities: 'settlement', realms: 'realm', cultures: 'culture', continents: 'continent',
  ranges: 'range', rivers: 'river', lakes: 'lake', waters: 'sea', oceans: 'ocean',
  deserts: 'desert', powers: 'place of power', peaks: 'summit', regions: 'natural region', lands: 'natural region',
};
const releasedKind = bucket => RELEASED_KINDS[bucket] || 'place';

// Names an author let go: when a rebuilt copy was adopted, or when a rebuild
// did not find the place a chosen name or rename was keyed to. The server
// lists them (world.released_names) with the place each came from, its kind
// and the nearest others of that kind; giving one back is an ordinary locked
// name choice.
function releasedNamesSection(world, actionTargets) {
  const rows = Array.isArray(world?.released_names) ? world.released_names : [];
  // Notes and links can be released without any name.
  if (!rows.length) return releasedEntriesSection(world, actionTargets);
  const target = (row, place, detail) => trustedActionLink(actionTargets, {
    uiAction: 'restore-name', entityId: `${row.bucket || 'cities'}:${place}`, nameSuggestion: row.name,
  }, `<strong>${escapeHtml(detail.label)}</strong><span>${escapeHtml(detail.note)}</span>`);
  const card = row => {
    const kind = uiText(releasedKind(row.bucket || 'cities'));
    const from = row.released_from_name
      ? `${row.released_from_name} · ${row.released_from}` : row.released_from;
    if (row.held_by) {
      return `<article class="name-record released-name">
<span class="eyebrow">${escapeHtml(uiText('released · from {place}', {place: from}))}</span>
<h3>${escapeHtml(row.name)}</h3>
<p>${escapeHtml(uiText('Given back: {name} carries this name now.', {name: row.held_by_name}))}</p>
</article>`;
    }
    if (row.bucket === 'regions') {
      // A natural region's name is a rename in its dossier, not a name choice.
      return `<article class="name-record released-name has-conflict">
<span class="eyebrow">${escapeHtml(uiText('released {kind} name · from {place}', {kind, place: from}))}</span>
<h3>${escapeHtml(row.name)}</h3>
<p>${escapeHtml(uiText('No {kind} carries this name. The {kind} it named was not found when this world was rebuilt; rename another {kind} in its dossier to use it again.', {kind}))}</p>
</article>`;
    }
    const options = [];
    if (row.released_from_name) {
      options.push(target(row, row.released_from, {
        label: uiText('Give back to {name}', {name: row.released_from_name}),
        note: row.released_from_authored ? uiText('replaces a name you chose') : uiText('where it was released from'),
      }));
    }
    (row.nearby || []).forEach(place => options.push(target(row, place.id, {
      label: uiText('Give to {name}', {name: place.name}),
      note: `${uiText('{distance} km away', {distance: Formatting.number(place.km)})}${place.authored ? ` · ${uiText('replaces a name you chose')}` : ''}`,
    })));
    const why = row.released_by === 'rebuild'
      ? uiText('No {kind} carries this name. The {kind} it named was not found when this world was rebuilt.', {kind})
      : uiText('No {kind} carries this name. It was let go when this world was adopted from a rebuilt copy.', {kind});
    return `<article class="name-record released-name has-conflict">
<span class="eyebrow">${escapeHtml(uiText('released {kind} name · from {place}', {kind, place: from}))}</span>
<h3>${escapeHtml(row.name)}</h3>
<p>${escapeHtml(why)}</p>
<div class="name-alternatives">${options.join('')}</div>
${trustedActionLink(actionTargets, {
    uiAction: 'restore-name', entityId: `${row.bucket || 'cities'}:`, nameSuggestion: row.name,
  }, escapeHtml(uiText('Give to another {kind}', {kind})), 'btn btn-ghost btn-sm')}
</article>`;
  };
  const waiting = rows.filter(row => !row.held_by).length;
  return `<section class="name-review-dashboard released-names">
  <div class="name-review-heading">
    <div><span class="eyebrow" data-i18n="Released in a rebuild">Released in a rebuild</span><h2>${escapeHtml(waiting
      ? (waiting === 1 ? uiText('1 of your names has no place') : uiText('{count} of your names have no place', {count: waiting}))
      : uiText('Every released name has been given back'))}</h2></div>
  </div>
  <p data-i18n="Giving a name back locks it on the place you pick, the same as writing it yourself; the place&#x27;s current name stays in saved history.">Giving a name back locks it on the place you pick, the same as writing it yourself; the place's current name stays in saved history.</p>
  <div class="name-studio-grid">${rows.map(card).join('')}</div>
</section>

${releasedEntriesSection(world, actionTargets)}`;
}

// Notes a rebuild took off a place it did not find (world.released_entries):
// written canon is offered to another place of its kind; a campaign reveal,
// a quest's place, a regional project's feature or a scene link that pointed
// at the vanished place is listed so the author knows it was removed, and a
// campaign board link that stayed on its card, marked, is listed too.
function releasedEntriesSection(world, actionTargets) {
  const rows = Array.isArray(world?.released_entries) ? world.released_entries : [];
  if (!rows.length) return '';
  const card = row => {
    const kind = uiText(releasedKind(row.bucket));
    const from = row.released_from_name
      ? `${row.released_from_name} · ${row.released_from}` : row.released_from;
    if (!row.entry) {
      const owner = row.owner || '';
      const what = row.section === 'campaign' ? uiText('The campaign {owner} had revealed it; the reveal was removed.', {owner})
        : row.section === 'region' ? uiText('The regional project {owner} listed it; the feature was removed from the project.', {owner})
        : row.section === 'board' ? uiText('The campaign board card {owner} links to it; the link stays on the card, marked as not found, and opens nothing.', {owner})
        : row.section === 'quest' ? uiText('The quest {owner} listed it; the place was removed from the quest.', {owner})
        : row.section === 'link' ? uiText('{owner} links to it; the link is left as you wrote it, with nothing to open.', {owner: row.owner || uiText('Your writing')})
        : row.section === 'atlas_labels' ? uiText('Its name had been moved or restyled on an atlas plate; that edit was removed.')
        : uiText('The scene {owner} was linked to it; the link now names the world only.', {owner});
      return `<article class="name-record released-name">
<span class="eyebrow">${escapeHtml(row.section === 'link' || row.section === 'board' ? uiText('link') : uiText('removed'))} · ${escapeHtml(kind)} ${escapeHtml(from)}</span>
<h3>${escapeHtml(row.released_from_name || row.released_from)}</h3>
<p>${escapeHtml(uiText('This {kind} was not found when the world was rebuilt.', {kind}))} ${escapeHtml(what)}</p>
</article>`;
    }
    // Arms are a design, not words: say what they are.
    const summary = row.section === 'arms.places' ? uiText('a coat of arms')
      : `${(row.fields || []).join(', ')}${row.words ? ` · ${uiText('{count} words', {count: Formatting.number(row.words)})}` : ''}`;
    if (row.held_by) {
      return `<article class="name-record released-name">
<span class="eyebrow">${escapeHtml(uiText('released notes · from {place}', {place: from}))}</span>
<h3>${escapeHtml(row.released_from_name || row.released_from)}</h3>
<p>${escapeHtml(uiText('Given to {name}: {summary}.', {name: row.held_by, summary}))}</p>
</article>`;
    }
    return `<article class="name-record released-name has-conflict">
<span class="eyebrow">${escapeHtml(uiText('released notes · from {place}', {place: from}))}</span>
<h3>${escapeHtml(row.released_from_name || row.released_from)}</h3>
<p>${escapeHtml(uiText('What you wrote for this {kind} ({summary}) is held here: the {kind} was not found when the world was rebuilt.', {kind, summary}))}</p>
${trustedActionLink(actionTargets, {
    uiAction: 'restore-entry', entityId: String(row.index),
  }, escapeHtml(uiText('Give to another {kind}', {kind})), 'btn btn-ghost btn-sm')}
</article>`;
  };
  const waiting = rows.filter(row => row.entry && !row.held_by).length;
  return `<section class="name-review-dashboard released-names released-entries">
  <div class="name-review-heading">
    <div><span class="eyebrow" data-i18n="Released in a rebuild">Released in a rebuild</span><h2>${escapeHtml(waiting
      ? (waiting === 1 ? uiText('1 of your notes has no place') : uiText('{count} of your notes have no place', {count: waiting}))
      : uiText('Notes removed with places the rebuild did not find'))}</h2></div>
  </div>
  <div class="name-studio-grid">${rows.map(card).join('')}</div>
</section>

`;
}

// Chapters that name, in plain words, a place the last rebuild moved a long
// way or did not find (world.rebuild_mentions). A link follows its place; a
// plain sentence cannot, and only the author can say whether it still holds,
// so each row quotes the sentence and opens its chapter.
function rebuildMentionsSection(world, actionTargets) {
  const rows = Array.isArray(world?.rebuild_mentions) ? world.rebuild_mentions : [];
  if (!rows.length) return '';
  const card = row => {
    const kind = uiText(releasedKind(row.bucket));
    const fate = row.fate === 'moved'
      ? uiText('The rebuild moved this {kind} {distance} km.', {kind, distance: Formatting.number(row.km)})
      : uiText('This {kind} was not found when the world was rebuilt.', {kind});
    const times = row.count > 1 ? ` ${uiText('The chapter names it {count} times.', {count: Formatting.number(row.count)})}` : '';
    return `<article class="name-record released-name">
<span class="eyebrow">${escapeHtml(uiText('mention · {chapter}', {chapter: row.owner || row.chapter}))}</span>
<h3>${escapeHtml(row.name)}</h3>
<p>${escapeHtml(fate + times)}</p>
<blockquote>${escapeHtml(row.excerpt || '')}</blockquote>
${trustedActionLink(actionTargets, {
    uiAction: 'open-book-chapter', entityId: `${row.book}/${row.chapter}`,
  }, escapeHtml(uiText('Open the chapter')), 'btn btn-ghost btn-sm')}
</article>`;
  };
  return `<section class="name-review-dashboard released-names rebuild-mentions">
  <div class="name-review-heading">
    <div><span class="eyebrow" data-i18n="Mentions to check">Mentions to check</span><h2>${escapeHtml(rows.length === 1
      ? uiText('One chapter names a place the rebuild changed')
      : uiText('{count} chapter mentions of places the rebuild changed', {count: rows.length}))}</h2></div>
  </div>
  <p data-i18n="These are plain words, not links, so the rebuild left them as you wrote them. Check that each still holds.">These are plain words, not links, so the rebuild left them as you wrote them. Check that each still holds.</p>
  <div class="name-studio-grid">${rows.map(card).join('')}</div>
</section>

`;
}

// The place a typed name means, among the places of one kind: exactly one,
// or a reason there is none. Shared by giving back a name and giving back a
// note.
async function findReleasedTarget(bucket, what, typedTitle) {
  const world = state.activeWorldData || {};
  const kind = releasedKind(bucket);
  const names = world?.summary?.names?.[bucket] || {};
  const fold = value => String(value || '').normalize('NFC').trim().replace(/\s+/g, ' ').toLocaleLowerCase();
  const typed = await requestTextInput({
    title: typedTitle,
    description: `Type the ${kind}’s current name, as the map shows it.`,
    confirmLabel: `Find ${kind}`,
  });
  if (!typed) return null;
  const matches = Object.keys(names).filter(id => fold(names[id]) === fold(typed));
  if (matches.length !== 1) {
    announceInteraction('failed', `${what} was not given back`,
      matches.length
        ? `${matches.length} ${kind}s are called ${typed}. Pick one of the nearby ${kind}s, or rename one of them first.`
        : `No ${kind} is called ${typed}.`,
      'Nothing changed.');
    return null;
  }
  return matches[0];
}

async function restoreReleasedName(name, entityId) {
  if (!state.activeWorldId || !name) return null;
  await Helpers.nameRegistry(state, { fetch: request });
  const world = state.activeWorldData || {};
  const [bucketPart, placePart] = String(entityId || '').includes(':')
    ? String(entityId).split(/:(.*)/s) : ['cities', String(entityId || '')];
  const bucket = bucketPart || 'cities';
  const cities = world?.summary?.names?.[bucket] || {};
  const fold = value => String(value || '').normalize('NFC').trim().replace(/\s+/g, ' ').toLocaleLowerCase();
  let place = placePart || '';
  if (!place) {
    place = await findReleasedTarget(bucket, name, uiText('Give {name} to a {kind}', {name, kind: uiText(releasedKind(bucket))}));
    if (!place) return null;
  }
  const current = cities[place] || place;
  const records = world?.summary?.name_registry?.records || [];
  const record = records.find(item => item.id === `${bucket}:${place}`);
  if (record?.status === 'locked' && fold(current) !== fold(name)) {
    const confirmed = await requestConfirmation({
      eyebrow: uiText('Give a name back'),
      title: uiText('Replace {name}?', {name: current}),
      description: uiText('{current} is a name you chose. Giving this settlement {name} replaces it; {current} stays in saved history.', {current, name}),
      confirmLabel: uiText('Give it {name}', {name}),
    });
    if (!confirmed) return null;
  }
  return lockName(`${bucket}:${place}`, name);
}

// A released note is written for the place the author picks, as an ordinary
// canon edit: read the overrides, add the entry under the new id, write them
// back. The review then shows it as given, since the same entry is filed.
async function restoreReleasedEntry(index) {
  if (!state.activeWorldId) return null;
  const world = state.activeWorldData || {};
  const rows = Array.isArray(world.released_entries) ? world.released_entries : [];
  const row = rows.find(item => String(item.index) === String(index));
  if (!row || !row.entry || row.held_by) return null;
  const kind = releasedKind(row.bucket);
  const place = await findReleasedTarget(row.bucket, `What you wrote for ${row.released_from_name || row.released_from}`,
    uiText('Give what you wrote for {name} to a {kind}', {name: row.released_from_name || row.released_from, kind: uiText(kind)}));
  if (!place) return null;
  const key = row.bucket === 'cities' ? `cities:${place}` : place;
  const worldId = state.activeWorldId;
  try {
    await trackWork(async () => {
      // The entry is filed on the overrides as saved now, and again on what
      // another window saved if it saved first; asked again only if that
      // town has since been given a different specialty.
      const accepted = new Set();
      const result = await Helpers.updateLoreOverrides({ fetch: request }, worldId, async overrides => {
        if (row.section === 'markets.town_specialties') {
          const markets = { ...(overrides.markets || {}) };
          const towns = { ...(markets.town_specialties || {}) };
          const existing = towns[place];
          const shown = JSON.stringify(existing);
          if (existing && shown !== JSON.stringify(row.entry) && !accepted.has(shown)) {
            const replace = await requestConfirmation({title: uiText('Replace this town specialty?'),
              description: uiText('{place} already has the authored specialty {name}.', {place: world.summary?.names?.cities?.[place] || place, name: existing.name || ''}),
              confirmLabel: uiText('Replace specialty')});
            if (!replace) return null;
            accepted.add(shown);
          }
          towns[place] = {...row.entry};
          return {...overrides, markets: {...markets, town_specialties: towns}};
        }
        if (row.section === 'arms.places') {
          // A town's arms are filed under its settlement id, whole.
          const arms = { ...(overrides.arms || {}) };
          return {...overrides, arms: {...arms, places: {...(arms.places || {}), [place]: {...row.entry}}}};
        }
        if (row.section === 'provinces.edits') {
          // A province's name and description go to the one seated at the
          // chosen town (province_t4), or the division at its level (d2_t4).
          const provinces = { ...(overrides.provinces || {}) };
          const edits = { ...(provinces.edits || {}), [`${row.prefix || 'province_'}${place}`]: {...row.entry} };
          return {...overrides, provinces: {...provinces, edits}};
        }
        const section = { ...(overrides[row.section] || {}) };
        section[key] = { ...(section[key] || {}), ...row.entry };
        return { ...overrides, [row.section]: section };
      });
      if (!result) return;
      Helpers.adoptLoreOverrides(state, worldId, result);
      await refreshWorldData();
    }, { region: namingRegion(),
         notice: { title: uiText('Still giving your notes to {place}', {place: world?.summary?.names?.[row.bucket]?.[place] || place}),
                   detail: uiText('The notes are recorded against the place and the Compendium is redrawn.') } });
    state.activeCodexView = 'names';
    return key;
  } catch (error) {
    announceInteraction('failed', 'The notes were not given back', String(error?.message || error), 'Nothing changed.');
    return null;
  }
}

function generateNamingDocument(world) {
  const actions = [];
  return { markdown: generateNamingStudio(world, actions), actions };
}

async function applySuggestedNameBatch() {
  if (!state.activeWorldId || !state.nameBatchSuggestions.length) return;
  const source = state.nameBatchSource || {};
  const worldId = state.activeWorldId;
  const selections = state.nameBatchSuggestions.map(({ entity_id, selected }) =>
    ({ entity_id, selected }));
  try {
    await trackWork(async () => {
      if (source.world !== worldId) throw new Error(uiText('Review the names in this world before applying them.'));
      await saveNames(worldId, source.revision, 'names/batch', { selections });
      if (state.activeWorldId !== worldId) return;
      await refreshWorldData();
    }, {
      control: doc.querySelector?.('[data-action="apply-name-batch"]'),
      working: uiText('Applying…'), region: namingRegion(),
      notice: { title: uiText('Still applying {count} names', {count: selections.length}),
                detail: uiText('Each name is recorded against its feature and the Compendium is redrawn.') },
    });
    if (state.activeWorldId !== worldId) return;
    state.activeCodexView = 'names';
    renderActiveCodexView();
    renderWorldDashboard(state.activeWorldData);
  } catch (error) {
    announceInteraction(
      'failed', uiText('Suggested names were not applied'), error.message,
      uiText('Existing names and your review decisions are unchanged.'));
  }
};

async function saveNames(worldId, revision, suffix, change, options) {
  if (state.activeWorldId !== worldId) throw new Error(uiText('The active world changed. Your draft is kept.'));
  const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/${suffix}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...change, revision }),
  });
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 409 && state.activeWorldId === worldId) {
      await refreshWorldData({ redrawLabels: false, reloadMapCatalog: options?.reloadMapCatalog });
    }
    throw new Error(result.error || uiText('Names were not saved'));
  }
  return result;
}

function previewName(entityId, name, options = {}) {
  const world = state.activeWorldData;
  const worldId = state.activeWorldId;
  const registry = world?.summary?.name_registry || world?.name_registry;
  const record = registry?.records?.find(row => row.id === entityId);
  const dialog = doc.getElementById('name-preview-dialog');
  if (!worldId || !record || !name || dialog.open) return null;
  const revision = world.names_revision;
  const proposal = record.alternatives?.find(row => row.name === name);
  const meaning = options.meaning ?? proposal?.gloss ?? '';
  const get = part => dialog.querySelector(`#name-preview-${part}`);
  const apply = get('apply'), cancel = get('cancel'), status = get('status');
  const map = get('map'), image = get('map-image'), mapStatus = get('map-status');
  const dossierHeading = get('heading');
  const gazetteer = globalThis.AtlasGazetteer;
  const noMap = () => uiText('This name has no location on the map.');
  get('current').textContent = uiText('Current name: {name}', {name: record.canonical});
  get('map-label').textContent = name;
  map.hidden = true;
  status.textContent = '';
  mapStatus.textContent = uiText('Loading map preview…');
  apply.disabled = false;
  cancel.disabled = false;
  const showHeading = (dossier = {}) => {
    const candidate = {...dossier, name, pronunciation: {
      say: options.pronunciation || proposal?.say || proposal?.pronunciation || '', gloss: meaning,
    }};
    dossierHeading.innerHTML = gazetteer.renderers({escapeHtml}).headerHtml(candidate, {arms: false, voice: false});
    if (meaning && !candidate.pronunciation.say) {
      const gloss = doc.createElement('p');
      gloss.textContent = uiText('Meaning: {meaning}', {meaning});
      dossierHeading.append(gloss);
    }
  };
  showHeading();
  dialog.showModal();
  const isCurrent = () => dialog.open && state.activeWorldId === worldId && dialog.onclose === close;
  let close;
  const decision = new Promise(resolve => {
    let saved = null;
    close = () => {
      dialog.onclose = null;
      apply.onclick = cancel.onclick = dialog.oncancel = image.onload = image.onerror = null;
      if (dialog.open) dialog.close();
      if (saved) doc.querySelector?.('[data-ui-action="lock-name"][data-entity-id="'
        + globalThis.CSS.escape(entityId) + '"]:not([data-name-suggestion])')?.focus();
      resolve(saved);
    };
    dialog.onclose = close;
    dialog.oncancel = event => {
      event.preventDefault();
      if (!cancel.disabled) close();
    };
    cancel.onclick = close;
    apply.onclick = async () => {
      if (!isCurrent()) { close(); return; }
      apply.disabled = cancel.disabled = true;
      status.textContent = uiText('Saving…');
      saved = await lockName(entityId, name, {meaning: options.meaning, revision, reloadMapCatalog: false});
      if (saved) { close(); return; }
      cancel.disabled = false;
      apply.disabled = state.activeWorldData?.names_revision !== revision;
      status.textContent = uiText('The name could not be saved. The world is unchanged.');
    };
  });
  const showLocation = location => {
    if (!isCurrent()) return;
    if (!Number.isFinite(location?.lon) || !Number.isFinite(location?.lat)) {
      mapStatus.textContent = noMap();
      return;
    }
    const point = globalThis.AtlasMapProjection.toFraction('equirectangular', location.lon, location.lat);
    map.style.setProperty('--x', `${point.x * 100}%`);
    map.style.setProperty('--y', `${point.y * 100}%`);
    map.classList.toggle('is-south', point.y > .5);
    image.onload = () => {
      if (!isCurrent()) return;
      map.hidden = false;
      mapStatus.textContent = '';
    };
    image.onerror = () => { if (isCurrent()) mapStatus.textContent = uiText('Map preview unavailable.'); };
    const src = gazetteer.worldMapUrl(worldId);
    if (image.getAttribute('src') !== src) image.src = src;
    else if (image.complete) {
      if (image.naturalWidth) image.onload();
      else image.onerror();
    }
  };
  if (record.type === 'peaks') {
    const site = world.summary?.names?.peak_sites?.find(row => row.id === record.feature_id);
    const grid = state.mapCatalog?.find(view => view.id === 'relief')?.resolution?.simulation_dimensions;
    showLocation(site && grid ? {
      lat: 90 - (site.row + .5) * 180 / grid.height,
      lon: (site.col + .5) * 360 / grid.width - 180,
    } : null);
  } else {
    const dossierId = entityId.replace(/^regions:/, 'lands:');
    request(`/api/worlds/${encodeURIComponent(worldId)}/gazetteer/entry?id=${encodeURIComponent(dossierId)}`)
      .then(response => response.ok ? response.json() : null)
      .then(dossier => {
        if (!isCurrent()) return;
        if (dossier) showHeading(dossier);
        showLocation(dossier?.location);
      })
      .catch(() => { if (isCurrent()) mapStatus.textContent = uiText('Map preview unavailable.'); });
  }
  return decision;
}

async function lockName(entityId, suggested, options = {}) {
  if (!state.activeWorldId) return;
  // Its Suggest names reads the registry, which the record leaves out.
  if (!suggested) await Helpers.nameRegistry(state, { fetch: request }).catch(() => null);
  const worldId = state.activeWorldId, revision = options.revision ?? state.activeWorldData?.names_revision;
  const drafts = state.nameEditDrafts ||= {};
  const draftKey = JSON.stringify([worldId, entityId]);
  const draft = drafts[draftKey];
  // A name of the author's own is asked for with what it means: a suggested
  // name brings its own meaning, and a typed one used to keep the replaced
  // name's (a tester: "how do you change the meaning of names?").
  const answer = suggested ? null : await requestTextInput({
    title: options.title || uiText('Lock a canonical name'),
    description: options.description
      || uiText('Choose the name that every lore and text export should use.'),
    initial: draft?.selected ?? options.initial ?? '',
    confirmLabel: options.confirmLabel || uiText('Lock name'),
    second: { label: uiText('What it means (optional)'), initial: draft?.meaning || '',
              placeholder: uiText('e.g. “the stone ford”, or leave it blank') },
    assist: context.suggestNames ? onSelect => context.suggestNames(entityId, onSelect) : null,
  });
  const selected = suggested || (typeof answer === 'string' ? answer : answer?.value);
  if (!selected) return null;
  // A name found by its meaning (web/name-by-meaning.js) brings that meaning.
  const meaning = String(answer?.second || options.meaning || '').trim();
  drafts[draftKey] = {selected, meaning};
  try {
    await trackWork(async () => {
      await saveNames(worldId, revision, 'names', { entity_id: entityId, selected, locked: true,
                               ...(meaning ? { meaning } : {}) }, options);
      delete drafts[draftKey];
      if (state.activeWorldId !== worldId) return;
      await refreshWorldData(options.reloadMapCatalog === false
        ? {reloadMapCatalog: false} : undefined);
    }, { region: namingRegion(),
         notice: { title: uiText('Still locking {name}', {name: selected}),
                   detail: uiText('The name is recorded against its feature and the Compendium is redrawn.') } });
    if (state.activeWorldId !== worldId) return selected;
    if (!options.keepView) state.activeCodexView = 'names';
    renderActiveCodexView();
    renderWorldDashboard(state.activeWorldData);
    return selected;
  } catch (error) {
    announceInteraction(
      'failed', 'Name was not locked', error.message,
      'Your draft is kept. Reopen the name editor to review and apply it.');
    return null;
  }
};

/* Say what a name means without renaming it. The name stays as it is (and
   stays unlocked if it was); only its meaning becomes the author's. */
async function editNameMeaning(entityId) {
  if (!state.activeWorldId) return null;
  await Helpers.nameRegistry(state, { fetch: request });
  const worldId = state.activeWorldId, revision = state.activeWorldData?.names_revision;
  const drafts = state.nameMeaningDrafts ||= {};
  const draftKey = JSON.stringify([worldId, entityId]);
  const registry = state.activeWorldData?.summary?.name_registry
    || state.activeWorldData?.name_registry || {};
  const record = (registry.records || []).find(row => row.id === entityId);
  if (!record) return null;
  const meaning = await requestTextInput({
    title: uiText('What does {name} mean?', {name: record.canonical}),
    description: uiText('Its meaning in Compendium pages, the gazetteer, handbooks and exports. Leave it empty to say it is not recorded.'),
    initial: drafts[draftKey] ?? record.gloss ?? '',
    confirmLabel: uiText('Save meaning'),
  });
  if (meaning === null || meaning === undefined) return null;
  drafts[draftKey] = String(meaning).trim();
  try {
    await trackWork(async () => {
      await saveNames(worldId, revision, 'names', { entity_id: entityId, selected: record.canonical,
                               locked: record.status === 'locked', meaning: String(meaning).trim() });
      delete drafts[draftKey];
      if (state.activeWorldId !== worldId) return;
      await refreshWorldData();
    }, { region: namingRegion(),
         notice: { title: uiText('Still saving what {name} means', {name: record.canonical}),
                   detail: uiText('The meaning is recorded with the name and the Compendium is redrawn.') } });
    if (state.activeWorldId !== worldId) return String(meaning).trim();
    state.activeCodexView = 'names';
    renderActiveCodexView();
    return String(meaning).trim();
  } catch (error) {
    announceInteraction('failed', 'Meaning was not saved', error.message,
      'Your draft is kept. Reopen the meaning editor to review and apply it.');
    return null;
  }
}

/* Say in which year a renamed place took its name. Dated, the name is
   checked in the books the way a Chronicle event's renames are: a scene set
   before that year that uses it is a name before its time. */
async function dateName(entityId) {
  if (!state.activeWorldId) return null;
  await Helpers.nameRegistry(state, { fetch: request });
  const worldId = state.activeWorldId, revision = state.activeWorldData?.names_revision;
  const registry = state.activeWorldData?.summary?.name_registry
    || state.activeWorldData?.name_registry || {};
  const record = (registry.records || []).find(row => row.id === entityId);
  if (!record) return null;
  const year = await requestTextInput({
    title: 'When did it take this name?',
    description: 'The year this place took its new name. Scenes set before then that use it are listed as a name before its time. Leave it empty to undate the name.',
    initial: Number.isInteger(record.since_year) ? String(record.since_year) : '',
    confirmLabel: 'Save year',
  });
  if (year === null || year === undefined) return null;
  try {
    await trackWork(async () => {
      await saveNames(worldId, revision, 'names', { entity_id: entityId, selected: record.canonical,
                               locked: record.status === 'locked', since_year: String(year).trim() });
      if (state.activeWorldId !== worldId) return;
      await refreshWorldData();
    }, { region: namingRegion(),
         notice: { title: uiText('Still dating {name}', {name: record.canonical}),
                   detail: uiText('The year is recorded with the name and the Compendium is redrawn.') } });
    if (state.activeWorldId !== worldId) return String(year).trim();
    state.activeCodexView = 'names';
    renderActiveCodexView();
    return String(year).trim();
  } catch (error) {
    announceInteraction('failed', 'Year was not saved', error.message,
      'Reopen the year to try again.');
    return null;
  }
}

// ==========================================================================

    function renderPage(view, lore, world = state.activeWorldData) {
      const renderers = {
        overview: generateOverviewMarkdown,
        questions: generateAuthorQuestionsMarkdown,
        notes: generateNotesMarkdown,
        realms: generateRealmsMarkdown,
        cultures: generateCulturesMarkdown,
        timeline: generateTimelineMarkdown,
        religions: generateReligionsMarkdown,
        trade: generateTradeMarkdown,
        places_of_power: generatePlacesMarkdown,
        story_hooks: generateHooksMarkdown,
      };
      if (view === 'names') return generateNamingDocument(world);
      const renderer = renderers[view];
      return typeof renderer === 'function' ? renderer(lore || {}) : '';
    }

    function init() {
      initialized = true;
      return controller;
    }

    function dispose() {
      initialized = false;
    }

    const controller = Object.freeze({
      init,
      render: renderPage,
      dispose,
      overview: generateOverviewMarkdown,
      previewQuestions,
      questions: generateAuthorQuestionsMarkdown,
      notes: generateNotesMarkdown,
      realms: generateRealmsMarkdown,
      cultures: generateCulturesMarkdown,
      timeline: generateTimelineMarkdown,
      relatedHistory: () => authoredLoreMarkdown(['era', 'event'], 'Your eras and events'),
      religions: generateReligionsMarkdown,
      trade: generateTradeMarkdown,
      tradeDocument: lore => {
        const actions = [];
        return {markdown: generateTradeMarkdown(lore, actions), actions};
      },
      places: generatePlacesMarkdown,
      hooks: generateHooksMarkdown,
      names: generateNamingStudio,
      namesDocument: generateNamingDocument,
      reviewName: (worldId, id) => { reviewName = {worldId, id}; },
      showQuestionOnMap: showAuthorQuestionOnMap,
      openQuestionEditor: openAuthorQuestionEditor,
      handleInlineAnswer,
      syncAnswerActions,
      applySuggestedNameBatch,
      lockName,
      previewName,
      editNameMeaning,
      dateName,
      restoreReleasedName,
      restoreReleasedEntry,
      loreFieldValue,
      politicalPresentation,
      isInitialized: () => initialized,
    });
    return controller;
  }

  return { create };
}));

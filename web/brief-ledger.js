/* The requirement ledger: what a description asked for, clause by clause.

   "4 ideas picked up" and "4 of 4 active checks passed" were both true of a
   147-word brief and neither covered it. The ledger lists every clause of
   the description with what became of it -- checked by the search, set on a
   control, only approximated, not applied yet, set by hand, in conflict,
   dismissed, not supported yet, or not understood -- built from the
   reading's own output (world/thesis_ledger.py). Create shows it beside
   "What the search checks"; a saved world shows it under its Design brief
   with what the build measured for each check. */
(function attachAtlasBriefLedger(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasBriefLedger = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function briefLedgerModule() {
    'use strict';

    const escape = value => String(value ?? '').replace(/[&<>"']/g, char =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (whole, name) => values[name] ?? whole);
    const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english)
      ?? String(english ?? '');

    /* Each state's name, in the order the summary counts them. A saved
       world adds what the build measured: held, missed, and the suggestions
       that were never applied, so were never built. */
    const STATES = Object.freeze([
      ['held', 'Held', '{count} held'], ['missed', 'Missed', '{count} missed'],
      ['checked', 'Checked', '{count} checked'], ['set', 'Set', '{count} set'],
      ['approximate', 'Approximate', '{count} approximate'],
      ['pending', 'Not applied yet', '{count} not applied yet'],
      ['not_built', 'Not built', '{count} not built'],
      ['manual', 'Set by hand', '{count} set by hand'],
      ['conflict', 'Conflicts', '{count} in conflict'],
      ['dismissed', 'Dismissed', '{count} dismissed'],
      ['unsupported', 'Not supported yet', '{count} not supported yet'],
      ['unread', 'Not understood', '{count} not understood'],
    ]);
    const LABELS = Object.freeze(Object.fromEntries(STATES.map(([key, label]) => [key, label])));

    /* The state an item shows: its measured outcome where the build has one. */
    function stateOf(item) {
      return item?.outcome || item?.state || 'unread';
    }

    function counts(ledger) {
      const result = {};
      for (const row of ledger?.rows || []) {
        for (const item of row.items || []) {
          const state = stateOf(item);
          result[state] = (result[state] || 0) + 1;
        }
      }
      return result;
    }

    function summary(ledger) {
      const tally = counts(ledger);
      return STATES.filter(([key]) => tally[key])
        .map(([key, _label, phrase]) => t(phrase, { count: tally[key] }))
        .join(' · ');
    }

    function itemMarkup(item) {
      const state = stateOf(item);
      const note = item.note ? say(item.note_i18n, item.note) : '';
      const label = String(item.label || '');
      const measured = item.outcome
        ? t('measured {measured}; wanted {target}', { measured: item.measured || '—', target: item.target || '—' })
        : '';
      const replaces = item.overrides?.current
        ? t('You set {current} by hand.', { current: item.overrides.current }) : '';
      const detail = [label, measured, replaces, note].filter(Boolean).map(escape).join(' · ');
      return `<li class="ledger-item is-${escape(state)}"><span class="ledger-state">${
        escape(t(LABELS[state] || 'Not understood'))}</span>${detail ? ` <span class="ledger-detail">${detail}</span>` : ''}</li>`;
    }

    /* ``options.title`` names the fold; ``options.open`` is its state, and
       ``options.fold`` is the key the caller keeps that state under. */
    function markup(ledger, options = {}) {
      const rows = ledger?.rows || [];
      if (!rows.length) return '';
      const title = options.title || 'What your description asked for';
      const fold = options.fold ? ` data-fold="${escape(options.fold)}" data-fold-open="${options.open ? '1' : '0'}"` : '';
      return `<details class="thesis-ledger"${fold}${options.open ? ' open' : ''}>
        <summary><span class="ledger-head"><strong>${escape(t(title))}</strong> · <span class="ledger-summary">${escape(summary(ledger))}</span></span></summary>
        <ol class="ledger-rows">${rows.map(row => `<li class="ledger-row">
          <q class="ledger-clause">${escape(row.text)}</q>
          <ul class="ledger-items">${(row.items || []).map(itemMarkup).join('')}</ul>
        </li>`).join('')}</ol>
        ${options.note ? `<p class="side-note">${escape(t(options.note))}</p>` : ''}
      </details>`;
    }

    return { STATES, LABELS, counts, summary, markup, stateOf };
  }));

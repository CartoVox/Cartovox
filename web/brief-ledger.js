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
    // The summary's phrases are a reader's, not the ledger's state names:
    // "1 held · 4 set · 1 approximate" read as an engine's tally.
    const STATES = Object.freeze([
      ['held', 'Held', '{count} came out as asked'], ['missed', 'Missed', '{count} came out differently'],
      ['checked', 'Checked', '{count} checked by the search'], ['set', 'Set', '{count} set from your words'],
      ['approximate', 'Approximate', '{count} only roughly'],
      ['pending', 'Not applied yet', '{count} not applied yet'],
      ['not_built', 'Not built', '{count} not built'],
      ['manual', 'Set by hand', '{count} set by hand'],
      ['conflict', 'Conflicts', '{count} in conflict'],
      ['dismissed', 'Dismissed', '{count} dismissed'],
      ['unsupported', 'Not supported yet', '{count} CartoVox does not make yet'],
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
      const label = say(item.i18n?.label, item.label || '');
      const measured = item.outcome
        ? t('measured {measured}; wanted {target}', { measured: item.measured || '—', target: item.target || '—' })
        : '';
      const replaces = item.overrides?.current
        ? t('You set {current} by hand.', { current: say(item.overrides.i18n?.current, item.overrides.current) }) : '';
      const detail = [label, measured, replaces, note].filter(Boolean).map(escape).join(' · ');
      return `<li class="ledger-item is-${escape(state)}"><span class="ledger-state">${
        escape(t(item.local_detail ? 'Not built — local detail' : LABELS[state] || 'Not understood'))}</span>${detail ? ` <span class="ledger-detail">${detail}</span>` : ''}</li>`;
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

    /* The Build step's one account of the brief, read before a world is
       made: what will be used, which of the author's earlier choices win,
       and what will not be applied, each with why and, where there is one,
       the fix. ``account`` is the reading's (world/thesis_ledger.py
       account); ``choices`` are the sheet's own values that beat the land
       shape's starting ones (world-brief.js keptChoices). A saved world's
       report says "Not built" of exactly the second part and of what the
       third part leaves "Not applied yet". */
    const ACCOUNT_SHOWN = 5;
    const ACCOUNT_USED = new Set(['set', 'checked', 'approximate']);
    const WHY = Object.freeze({
      pending: 'Not applied yet.',
      dismissed: 'You said this is not what you meant.',
      unsupported: 'CartoVox does not make this yet.',
      unread: 'Not understood, so nothing is set from it.',
    });

    function accountRow(item) {
      const fix = (label, attribute, value) =>
        ` <button type="button" class="text-btn" ${attribute}="${escape(value)}">${escape(t(label))}</button>`;
      // What CartoVox does not model has no reading of its own: its words.
      let head = item.label ? say(item.i18n?.label, item.label) : `“${item.clause}”`;
      let why = '';
      let action = '';
      if (item.local_detail) head = t('Not built — local detail: {detail}', { detail: item.clause });
      if (item.kind === 'brief' || item.kind === 'advanced') {
        // A value on the sheet that beats the land shape's own.
        head = `${item.label}: ${item.value}`;
        why = item.kind === 'brief'
          ? t('Your own choice, kept over {shape}.', { shape: item.shape })
          : t('Set in Advanced, in place of {preset}.', { preset: item.preset });
        action = fix('Drop the override', item.kind === 'brief' ? 'data-account-starter'
          : 'data-account-revert', item.control || item.name);
      } else if (item.state === 'manual') {
        why = t('“{clause}” asks for this, but your own {current} wins.',
          { clause: item.clause, current: say(item.overrides?.i18n?.current, item.overrides?.current || '') });
        action = item.field ? fix('Drop the override', 'data-account-apply', item.field) : '';
      } else if (item.state === 'unread') {
        head = `“${item.clause}”`;
        why = t(WHY.unread);
      } else if (ACCOUNT_USED.has(item.state)) {
        why = t(LABELS[item.state]);
      } else {
        why = item.note ? say(item.note_i18n, item.note) : t(WHY[item.state] || LABELS[item.state] || '');
        action = item.state === 'pending' && item.field && item.field !== 'region_briefs'
          ? fix('Apply', 'data-account-apply', item.field) : '';
      }
      const tip = item.clause && item.state !== 'unread' ? ` data-tip="${escape(item.clause)}"` : '';
      return `<li class="account-item ledger-item is-${escape(item.state || 'manual')}"><strong${tip}>${
        escape(head)}</strong> <span class="account-why">${escape(why)}</span>${action}</li>`;
    }
    function accountPart(key, title, rows) {
      if (!rows.length) return '';
      const rest = rows.slice(ACCOUNT_SHOWN);
      return `<section class="account-part" data-account-part="${key}"><h4>${escape(t(title))}</h4>
        <ul class="account-items">${rows.slice(0, ACCOUNT_SHOWN).map(accountRow).join('')}</ul>${
        rest.length ? `<details class="account-more"><summary>${escape(t('{count} more', { count: rest.length }))}</summary>
          <ul class="account-items">${rest.map(accountRow).join('')}</ul></details>` : ''}</section>`;
    }

    function accountMarkup(account, choices = [], options = {}) {
      const used = account?.used || [];
      const yours = [...(account?.yours || []), ...choices];
      const unresolved = account?.unresolved || [];
      if (!used.length && !yours.length && !unresolved.length) return '';
      const counts = [
        used.length ? t('{count} will be used', { count: used.length }) : '',
        yours.length === 1 ? t('1 of your choices wins')
          : yours.length ? t('{count} of your choices win', { count: yours.length }) : '',
        unresolved.length ? t('{count} will not be applied', { count: unresolved.length }) : '',
      ].filter(Boolean).join(' · ');
      const open = options.open ?? Boolean(yours.length || unresolved.length);
      return `<details class="create-build-account-fold" data-account-fold${open ? ' open' : ''}>
        <summary><span class="ledger-head"><strong data-i18n="How your brief resolves">${escape(t('How your brief resolves'))}</strong> · <span data-account-counts>${escape(counts)}</span></span></summary>
        ${accountPart('used', 'Will be used', used)}
        ${accountPart('yours', 'Your earlier choices that win', yours)}
        ${accountPart('unresolved', 'Will not be applied or unresolved', unresolved)}
      </details>`;
    }

    return { STATES, LABELS, counts, summary, markup, stateOf, accountMarkup };
  }));

/* Readable setup guidance and focused review of the brief's suggestions. */
(function attachAtlasBriefReviewTools(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasBriefReviewTools = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function briefReviewToolsModule() {
    'use strict';

    const escape = value => String(value).replace(/[&<>"']/g, char =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (whole, name) => values[name] ?? whole);
    // A server sentence in the reader's language, from the message it sent
    // beside its English (world/ui_text.py); otherwise the catalog words.
    const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english)
      ?? String(english ?? '');
    const STATUSES = ['all', 'pending', 'applied'];
    const KINDS = ['all', 'brief', 'planet', 'setting', 'output'];

    function filters(raw = {}) {
      return {
        query: typeof raw.query === 'string' ? raw.query.slice(0, 160) : '',
        status: STATUSES.includes(raw.status) ? raw.status : 'all',
        kind: KINDS.includes(raw.kind) ? raw.kind : 'all',
      };
    }

    function active(raw) {
      const value = filters(raw);
      return Boolean(value.query.trim() || value.status !== 'all' || value.kind !== 'all');
    }

    function matches(cue, raw) {
      const value = filters(raw);
      if ((value.status === 'pending' && cue.agrees) || (value.status === 'applied' && !cue.agrees)) return false;
      if (value.kind !== 'all' && (cue.kind || 'brief') !== value.kind) return false;
      const words = value.query.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
      const text = [cue.label, cue.evidence, cue.field, JSON.stringify(cue.value)].join(' ').toLocaleLowerCase();
      return words.every(word => text.includes(word));
    }

    function filterMarkup(raw, shown, total) {
      const value = filters(raw);
      const options = (rows, selected) => rows.map(([key, label]) =>
        `<option value="${key}" ${key === selected ? 'selected' : ''}>${escape(t(label))}</option>`).join('');
      return `<div class="thesis-review-filters">
      <label class="brief-field"><span>${escape(t('Search suggestions'))}</span><input type="search" id="brief-suggestion-search" data-review-filter="query" maxlength="160" value="${escape(value.query)}"></label>
      <label class="brief-field"><span>${escape(t('Suggestion status'))}</span><select id="brief-suggestion-status" data-review-filter="status">${
        options([['all', 'All suggestions'], ['pending', 'Not applied'], ['applied', 'Already set']], value.status)}</select></label>
      <label class="brief-field"><span>${escape(t('Suggestion group'))}</span><select id="brief-suggestion-kind" data-review-filter="kind">${
        options([['all', 'All groups'], ['brief', 'Your brief'], ['planet', 'Planet type'], ['setting', 'Advanced settings'],
          ['output', 'Build outputs']], value.kind)}</select></label>
      <button type="button" class="btn btn-ghost btn-sm" data-review-filter-reset>${escape(t('Clear suggestion filters'))}</button>
      <p role="status" data-review-match-count>${escape(t('{shown} of {total} suggestions match', { shown, total }))}</p>
    </div>`;
    }

    function setupMarkup(raw) {
      const rows = Array.isArray(raw) ? raw.slice(0, 32) : [];
      if (!rows.length) return '';
      return `<section class="thesis-setup-checks" aria-label="${escape(t('Setup checks'))}">
      <strong>${escape(t('Setup checks'))}</strong>
      <p>${escape(t('Pending checks include Advanced suggestions only. Planet and brief suggestions are checked after you apply them.'))}</p>
      <ul>${rows.map(row => {
        const field = Array.isArray(row.fields)
          ? row.fields.find(key => typeof key === 'string' && /^[a-z][a-z_0-9]{0,60}$/.test(key)) : null;
        return `<li data-setup-check="${escape(row.code)}" class="brief-message ${row.level === 'warning' ? 'warning' : 'info'}">
          <strong>${escape(t(row.scope === 'proposed' ? 'With pending Advanced suggestions' : 'Current setup'))}</strong>
          <p>${escape(say(row.i18n?.message, t(row.message || '')))}</p>
          ${row.resolved_by_suggestions ? `<p>${escape(t('Pending Advanced suggestions address this check.'))}</p>` : ''}
          ${field ? `<button type="button" class="text-btn" data-setup-review-setting="${escape(field)}">${
            escape(t('Review related controls'))}</button>` : ''}
        </li>`;
      }).join('')}</ul>
    </section>`;
    }

    // Built-in geography checks come from the land or planet preset. Other
    // checks may use the author's exact words, even if they match a preset.
    function checkWords(check) {
      if (check.kind !== 'topology') return check;
      const target = check.low != null && check.high != null
        ? t('{lower} and {upper}', {lower: '≥ ' + check.low + (check.unit || ''),
          upper: '≤ ' + check.high + (check.unit || '')}) : check.target;
      return {...check, label: t(check.label), target};
    }

    return { setupMarkup, filters, active, matches, filterMarkup, checkWords };
  }));

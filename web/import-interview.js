/* CartoVox import interview: the questions a map leaves open.

   The server decides which questions a map cannot answer for itself (see
   world/import_interview.py) and offers a few worded answers, each of which
   is nothing more than a set of ordinary generation settings. This module
   renders those questions inside the import workshop and turns a chosen
   answer into values for the Create sheet's settings. It reads no DOM of
   its own: the workshop hands it the interview, the answers so far and the
   settings tables, and gets markup and field updates back. */
(function attachAtlasImportInterview(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasImportInterview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function importInterviewModule() {
    'use strict';

    function escapeHtml(value) {
      return String(value ?? '')
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    function questions(interview) {
      return Array.isArray(interview?.questions) ? interview.questions : [];
    }

    function question(interview, questionId) {
      return questions(interview).find(row => row.id === questionId) || null;
    }

    function option(interview, questionId, optionId) {
      const row = question(interview, questionId);
      if (!row) return null;
      return (row.options || []).find(entry => entry.id === optionId) || null;
    }

    /** Which option is in force for a question: the answer, or its default. */
    function chosen(interview, answers, questionId) {
      const row = question(interview, questionId);
      if (!row) return null;
      const answer = answers?.[questionId];
      return option(interview, questionId, answer) ? answer : row.default || 'keep';
    }

    /** Only answers that pick a non-default option count as answered. */
    function answeredCount(interview, answers) {
      return questions(interview).filter(row => {
        const pick = chosen(interview, answers, row.id);
        return pick && pick !== (row.default || 'keep');
      }).length;
    }

    function summary(interview, answers) {
      const total = questions(interview).length;
      if (!total) return '';
      const answered = answeredCount(interview, answers);
      if (!answered) return `${total} question${total === 1 ? '' : 's'} · all left to CartoVox`;
      return `${answered} of ${total} answered · the rest left to CartoVox`;
    }

    /** Every settings field any option of this question can touch. */
    function fieldsFor(row) {
      const fields = new Set();
      (row?.options || []).forEach(entry => {
        Object.keys(entry.settings || {}).forEach(field => fields.add(field));
      });
      return Array.from(fields);
    }

    /* The field values a choice implies. The default option restores the
       baseline for every field the question can touch, so choosing it again
       after another answer undoes that answer rather than leaving a stray
       override behind. Fields with no baseline (schema not loaded) are
       skipped for the default and set directly for a real answer. */
    function updatesFor(interview, questionId, optionId, tables = {}) {
      const row = question(interview, questionId);
      const pick = option(interview, questionId, optionId);
      if (!row || !pick) return [];
      const baseline = tables.settingsBaseline || {};
      const settings = pick.settings || {};
      const updates = [];
      fieldsFor(row).forEach(field => {
        if (Object.prototype.hasOwnProperty.call(settings, field)) {
          updates.push([field, settings[field]]);
        } else if (baseline[field] !== undefined) {
          updates.push([field, baseline[field]]);
        }
      });
      return updates;
    }

    /** Apply a choice to the settings table; returns the fields written. */
    function apply(interview, questionId, optionId, tables = {}) {
      const values = tables.settingsValues;
      if (!values) return [];
      const updates = updatesFor(interview, questionId, optionId, tables);
      updates.forEach(([field, value]) => { values[field] = value; });
      return updates;
    }

    /** Re-apply every recorded answer, e.g. after a recipe restored them. */
    function applyAll(interview, answers, tables = {}) {
      const written = [];
      Object.entries(answers || {}).forEach(([questionId, optionId]) => {
        if (option(interview, questionId, optionId)) {
          written.push(...apply(interview, questionId, optionId, tables));
        }
      });
      return written;
    }

    function renderQuestion(row, pick) {
      const buttons = (row.options || []).map(entry => {
        const pressed = entry.id === pick;
        return `<button type="button" class="import-answer${pressed ? ' is-selected' : ''}"
                  data-import-answer="${escapeHtml(row.id)}" data-option="${escapeHtml(entry.id)}"
                  aria-pressed="${pressed ? 'true' : 'false'}"
                  title="${escapeHtml(entry.detail || '')}">
            <strong>${escapeHtml(entry.label)}</strong>
            <em>${escapeHtml(entry.detail || '')}</em></button>`;
      }).join('');
      return `<fieldset class="import-question" data-import-question="${escapeHtml(row.id)}">
          <legend>${escapeHtml(row.title)}</legend>
          <p class="import-question-why">${escapeHtml(row.why || '')}</p>
          <div class="import-answers" role="group" aria-label="${escapeHtml(row.title)}">${buttons}</div>
        </fieldset>`;
    }

    /** The whole section, or an empty string when the map left nothing open. */
    function render(interview, answers = {}, options = {}) {
      const rows = questions(interview);
      if (!rows.length) return '';
      const open = options.open !== false;
      return `<details class="import-interview" data-import-interview ${open ? 'open' : ''}>
          <summary><span>What your map doesn't say</span>
            <b data-import-interview-summary>${escapeHtml(summary(interview, answers))}</b></summary>
          <p class="side-note import-interview-note">${escapeHtml(interview.note
            || 'Every answer is an ordinary setting on this sheet; unanswered questions keep the preset.')}</p>
          ${rows.map(row => renderQuestion(row, chosen(interview, answers, row.id))).join('')}
        </details>`;
    }

    return {
      render, renderQuestion, summary, answeredCount, chosen, option, question,
      fieldsFor, updatesFor, apply, applyAll, escapeHtml,
    };
  }));

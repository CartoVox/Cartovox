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

    const Formatting = typeof module !== 'undefined' && module.exports
      ? require('./formatting.js') : globalThis.AtlasFormatting;

    function escapeHtml(value) {
      return Formatting.escapeHtml(value);
    }

    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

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

    function summary(interview, answers, measured) {
      const total = questions(interview).length;
      if (!total) return '';
      const answered = answeredCount(interview, answers);
      const given = measured ? measuredCount(interview, measured) : 0;
      const measures = given ? ` ${t('· {count} measured', { count: given })}` : '';
      if (!answered) {
        return `${total === 1 ? t('1 question · all left to CartoVox')
          : t('{count} questions · all left to CartoVox', { count: total })}${measures}`;
      }
      return `${t('{answered} of {total} answered · the rest left to CartoVox', { answered, total })}${measures}`;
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

    // ----------------------------------------------------------------
    // Measurements: the numbers the author already has
    // ----------------------------------------------------------------

    function measurements(interview) {
      return Array.isArray(interview?.measurements) ? interview.measurements : [];
    }

    function measurement(interview, measureId) {
      return measurements(interview).find(row => row.id === measureId) || null;
    }

    function unitFor(row, unitId) {
      const units = row?.units || [];
      return units.find(unit => unit.id === unitId) || units[0] || null;
    }

    /* The field value a typed number means, or null when it cannot be one.
       The same arithmetic and the same bounds as the server's resolver, so
       the sheet never shows a value the build would refuse. */
    function measuredValue(interview, measureId, raw, unitId) {
      const row = measurement(interview, measureId);
      if (!row) return null;
      const text = typeof raw === 'string' ? raw.trim() : raw;
      if (text === '' || text === null || text === undefined) return null;
      const number = Number(text);
      if (!Number.isFinite(number)) return null;
      if (number < row.min || number > row.max) return null;
      const unit = unitFor(row, unitId);
      if (!unit) return null;
      return Math.round((number * unit.factor + (row.offset || 0)) * 1e6) / 1e6;
    }

    /** How many measurements carry a usable number. */
    function measuredCount(interview, measured) {
      return measurements(interview).filter(row => {
        const entry = measured?.[row.id];
        return measuredValue(interview, row.id, entry?.value, entry?.unit) !== null;
      }).length;
    }

    /* Writing one measurement to the sheet. A cleared box restores the
       baseline, the same way choosing a question's default option does, so
       emptying the field undoes it rather than leaving the number behind. */
    function applyMeasurement(interview, measureId, raw, unitId, tables = {}) {
      const row = measurement(interview, measureId);
      const values = tables.settingsValues;
      if (!row || !values) return [];
      const value = measuredValue(interview, measureId, raw, unitId);
      if (value === null) {
        const baseline = (tables.settingsBaseline || {})[row.field];
        if (baseline === undefined) return [];
        values[row.field] = baseline;
        return [[row.field, baseline]];
      }
      values[row.field] = value;
      return [[row.field, value]];
    }

    function renderMeasurement(row, entry) {
      const unit = unitFor(row, entry?.unit);
      const value = entry?.value === undefined || entry?.value === null
        ? '' : String(entry.value);
      const units = (row.units || []).length > 1
        ? `<select data-tip="Choose the unit in which to enter this measurement." data-measure-unit="${escapeHtml(row.id)}"
             aria-label="${escapeHtml(t('Units for {name}', { name: row.title }))}">${
          (row.units || []).map(item => `<option value="${escapeHtml(item.id)}"${
            item.id === unit?.id ? ' selected' : ''}>${escapeHtml(item.label)}</option>`).join('')
        }</select>`
        : `<span class="import-measure-unit">${escapeHtml(unit?.label || '')}</span>`;
      return `<div class="import-measure" data-import-measure="${escapeHtml(row.id)}">
          <label for="import-measure-${escapeHtml(row.id)}">${escapeHtml(row.title)}</label>
          ${row.why ? `<p class="import-question-why" data-hint>${escapeHtml(row.why)}</p>` : ''}
          ${row.example ? `<p class="import-question-why"><em>${escapeHtml(row.example)}</em></p>` : ''}
          <div class="import-measure-input">
            <input type="number" id="import-measure-${escapeHtml(row.id)}"
                   data-measure-value="${escapeHtml(row.id)}"
                   value="${escapeHtml(value)}"
                   min="${escapeHtml(row.min)}" max="${escapeHtml(row.max)}"
                   step="${globalThis.AtlasFormatting?.decimalStep(value, row.min) ?? row.step}" placeholder="—"
                   inputmode="decimal">
            ${units}
          </div>
        </div>`;
    }

    function renderMeasurements(interview, measured = {}) {
      const rows = measurements(interview);
      if (!rows.length) return '';
      const count = measuredCount(interview, measured);
      return `<div class="import-measures" data-import-measures>
          <h4 data-i18n="Your map's own measurements">Your map's own measurements<span>${
            escapeHtml(count ? t('{count} given', { count }) : t('optional'))}</span></h4>
          <p class="side-note">${escapeHtml(interview.measurements_note
            || t('Leave one blank to let CartoVox decide.'))}</p>
          ${rows.map(row => renderMeasurement(row, measured[row.id])).join('')}
        </div>`;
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
            <strong>${escapeHtml(entry.label)}</strong></button>`;
      }).join('');
      return `<fieldset class="import-question" data-import-question="${escapeHtml(row.id)}">
          <legend>${escapeHtml(row.title)}</legend>
          ${row.why ? `<p class="import-question-why" data-hint>${escapeHtml(row.why)}</p>` : ''}
          <div class="import-answers" role="group" aria-label="${escapeHtml(row.title)}">${buttons}</div>
        </fieldset>`;
    }

    /** The whole section, or an empty string when the map left nothing open. */
    function render(interview, answers = {}, options = {}) {
      const rows = questions(interview);
      if (!rows.length && !measurements(interview).length) return '';
      const open = options.open !== false;
      return `<details class="import-interview" data-import-interview ${open ? 'open' : ''}>
          <summary><span data-i18n="What your map doesn&#x27;t say">What your map doesn't say</span>
            <b data-import-interview-summary>${escapeHtml(summary(interview, answers, options.measured))}</b></summary>
          <p class="side-note import-interview-note">${escapeHtml(interview.note
            || t('Each answer is an ordinary Advanced setting.'))}</p>
          ${rows.map(row => renderQuestion(row, chosen(interview, answers, row.id))).join('')}
          ${renderMeasurements(interview, options.measured || {})}
        </details>`;
    }

    return {
      render, renderQuestion, summary, answeredCount, chosen, option, question,
      fieldsFor, updatesFor, apply, applyAll, escapeHtml,
      measurements, measurement, measuredValue, measuredCount,
      applyMeasurement, renderMeasurements, unitFor,
    };
  }));

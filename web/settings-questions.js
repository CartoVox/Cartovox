/* The Advanced sheet by question: "How wet or dry is it?" shows the
   settings from every group that answer it (world/setting_help.py
   QUESTIONS, sent with the settings help).

   Choosing a question writes it into the settings search, so the sheet's
   one filter shows it, typing replaces it, and clearing the search puts it
   down; choosing it again clears it. advanced-settings.js asks fields()
   whether the search holds a question. This file loads with the Create
   workspace, not at Library start. */
(function attachAtlasSettingsQuestions(root, factory) {
  const api = factory(root);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.AtlasSettingsQuestions = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function settingsQuestionsModule(root) {
  'use strict';

  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t?.(key, values) ?? key;
  const escapeHtml = value => String(value).replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);
  const same = (left, right) => String(left || '').trim().toLowerCase()
    === String(right || '').trim().toLowerCase();

  function questions(state) {
    return state?.settingsHelpMeta?.questions || [];
  }

  /* The question a search holds, in English or in the reader's language. */
  function asked(state, text) {
    return questions(state).find(question => same(text, question.question)
      || same(text, t(question.question))) || null;
  }

  /* The settings the search's question shows, or null when it holds none. */
  function fields(state, text) {
    const question = asked(state, text);
    return question ? new Set(question.fields) : null;
  }

  function render(state, doc = root.document) {
    const holder = doc?.getElementById?.('settings-questions');
    if (!holder) return;
    const search = doc.getElementById?.('settings-search')?.value;
    const chosen = asked(state, search);
    holder.hidden = !questions(state).length;
    const toggle = doc.getElementById?.('btn-settings-questions');
    if (toggle) toggle.hidden = holder.hidden;
    holder.innerHTML = questions(state).map(question => `<button type="button"
      class="settings-question-chip" data-settings-question="${escapeHtml(question.id)}"
      data-i18n-attrs="data-tip" data-tip="${question === chosen ? 'Clear this question to see all settings again.'
        : 'Filter the settings to those that answer this question.'}"
      aria-pressed="${question === chosen ? 'true' : 'false'}">${
      escapeHtml(t(question.question))}</button>`).join('');
  }

  const pageState = () => root.AtlasEditorBridge?.state || null;

  /* On a short desk the chips fold behind the Questions button
     (create-advanced.css); open shows them over the sheet. */
  function fold(open, doc = root.document) {
    const toggle = doc?.getElementById?.('btn-settings-questions');
    const holder = doc?.getElementById?.('settings-questions');
    if (!toggle || !holder) return;
    toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    holder.dataset.open = open ? 'true' : 'false';
  }

  function onClick(event) {
    const doc = root.document;
    const toggle = doc?.getElementById?.('btn-settings-questions');
    if (toggle && event.target?.closest?.('#btn-settings-questions')) {
      fold(toggle.getAttribute('aria-expanded') !== 'true', doc);
      return;
    }
    const button = event.target?.closest?.('[data-settings-question]');
    const search = doc?.getElementById?.('settings-search');
    if (!button || !search) {
      // A click anywhere else puts the folded questions down.
      if (toggle?.getAttribute('aria-expanded') === 'true'
          && !event.target?.closest?.('#settings-questions')) fold(false, doc);
      return;
    }
    const question = questions(pageState()).find(row => row.id === button.dataset.settingsQuestion);
    if (!question) return;
    search.value = asked(pageState(), search.value) === question ? '' : t(question.question);
    search.dispatchEvent(new root.Event('input', { bubbles: true }));
    fold(false, doc);
  }

  if (root.document?.addEventListener) {
    root.document.addEventListener('click', onClick);
    // The pressed chip follows the search, whoever changed it.
    root.document.addEventListener('input', event => {
      if (event.target?.id === 'settings-search') render(pageState());
    });
    root.document.addEventListener('keydown', event => {
      const toggle = root.document.getElementById?.('btn-settings-questions');
      if (event.key !== 'Escape' || toggle?.getAttribute('aria-expanded') !== 'true') return;
      fold(false);
      toggle.focus?.();
    });
    root.addEventListener?.('atlas:interface-language-changed', () => render(pageState()));
    render(pageState());
  }

  return Object.freeze({ asked, fields, render, fold });
});

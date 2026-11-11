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
    holder.innerHTML = questions(state).map(question => `<button type="button"
      class="settings-question-chip" data-settings-question="${escapeHtml(question.id)}"
      aria-pressed="${question === chosen ? 'true' : 'false'}">${
      escapeHtml(t(question.question))}</button>`).join('');
  }

  const pageState = () => root.AtlasEditorBridge?.state || null;

  function onClick(event) {
    const button = event.target?.closest?.('[data-settings-question]');
    const doc = root.document;
    const search = doc?.getElementById?.('settings-search');
    if (!button || !search) return;
    const question = questions(pageState()).find(row => row.id === button.dataset.settingsQuestion);
    if (!question) return;
    search.value = asked(pageState(), search.value) === question ? '' : t(question.question);
    search.dispatchEvent(new root.Event('input', { bubbles: true }));
  }

  if (root.document?.addEventListener) {
    root.document.addEventListener('click', onClick);
    // The pressed chip follows the search, whoever changed it.
    root.document.addEventListener('input', event => {
      if (event.target?.id === 'settings-search') render(pageState());
    });
    root.addEventListener?.('atlas:interface-language-changed', () => render(pageState()));
    render(pageState());
  }

  return Object.freeze({ asked, fields, render });
});

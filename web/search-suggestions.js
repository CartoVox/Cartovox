/* The search gate: Search candidates always searches, with every word of
   the description applied.

   The description's words apply as they are typed (world-brief.js
   liveApply), so there is nothing left to ask about before a search. Two
   things could still go wrong, and both did: a search started inside the
   reading's short delay searched without the words just written, and
   Describe's "Search candidates" only opened the Candidates step, which
   then stood on an idle "Ready to search" grid until it was pressed a
   second time. So both buttons that start a search are held, in the
   capture phase, until the reading has caught up and its words are
   applied; Describe's button then starts the search on the step it opened,
   unless one is already running. */
(function attachSearchSuggestions(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSearchSuggestions = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* The two buttons that start a search: Describe's way on, and the
     Candidates step's own. */
  const TRIGGERS = '#btn-create-to-candidates, #btn-roll-batch';
  const DESCRIBE = 'btn-create-to-candidates';
  const SEARCH = 'btn-roll-batch';

  function create(context = {}) {
    const doc = context.document;
    const brief = () => context.brief?.() || null;
    // Whether a search is running now (state.isScanning).
    const scanning = context.scanning || (() => false);
    const listeners = [];
    let initialized = false;
    let bypass = false;
    let holding = false;

    const node = id => doc?.getElementById?.(id) || null;

    function listen(target, type, handler, options) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler, options);
      listeners.push({ target, type, handler, options });
    }

    /* The search the author asked for, on the Candidates step's own button. */
    function proceed(button) {
      if (!button || button.disabled) return false;
      bypass = true;
      try {
        button.click?.();
      } finally {
        bypass = false;
      }
      return true;
    }

    /* The reading caught up and its words applied. A gate that cannot
       settle (no brief on the page) lets the search go as it is. */
    async function settle() {
      const reading = brief();
      try {
        if (reading?.settled) await reading.settled();
        else if (reading?.pendingSuggestions) await reading.pendingSuggestions();
      } catch (_error) {
        // A reading that failed says so in its own panel; the search runs.
      }
    }

    function waiting() {
      const reading = brief();
      return Boolean(reading?.readingPending?.() || reading?.liveBusy?.());
    }

    async function search(button) {
      holding = true;
      try {
        await settle();
      } finally {
        holding = false;
      }
      if (!initialized) return false;
      // Describe's button opened the step; the search starts there.
      if (scanning()) return false;
      return proceed(button || node(SEARCH));
    }

    function onClick(event) {
      if (bypass) return;
      const button = event.target?.closest?.(TRIGGERS);
      if (!button || button.disabled || button.getAttribute?.('aria-disabled') === 'true') return;
      if (button.id === DESCRIBE) {
        // The step opens as it always did; the search follows at once.
        Promise.resolve().then(() => search(node(SEARCH)));
        return;
      }
      if (!holding && !waiting()) return;
      event.preventDefault?.();
      event.stopImmediatePropagation?.();
      if (!holding) search(button);
    }

    function init() {
      if (initialized || !doc) return controller;
      initialized = true;
      listen(doc, 'click', onClick, true);
      return controller;
    }

    function dispose() {
      while (listeners.length) {
        const row = listeners.pop();
        row.target.removeEventListener?.(row.type, row.handler, row.options);
      }
      initialized = false;
    }

    const controller = Object.freeze({
      init, dispose, search, settle,
      isHolding: () => holding,
    });
    return controller;
  }

  return { create, TRIGGERS };
}));

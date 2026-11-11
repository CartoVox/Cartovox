/* Suggestions not yet applied, asked about before a search.

   "No matter how I prompt it, I never get a desert." The description was
   read -- "a large desert in the center of the continent" was offered as a
   placed climate with an Apply -- but nothing changes until the author
   presses it, and a search started straight after typing searched without
   it. When the reading has suggestions that are not applied, Search
   candidates opens the Candidates step as it always did and then asks, and
   the step's own search button waits for the same answer: Apply them and
   search, or search without them, listing what they are. The dialog closes
   with nothing searched (its x, or Escape through modal-focus.js), and once
   the author has chosen to search without a set of suggestions the same set
   is not asked about again. */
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
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const DESCRIBE = 'btn-create-to-candidates';
  const SEARCH = 'btn-roll-batch';

  /* One suggestion as the dialog lists it: what was written and what it
     would set, in the words the reading uses. */
  function describe(cue) {
    const label = String(cue?.label || cue?.field || '');
    if (cue?.source === 'rules') {
      const rules = (cue.rules?.length ? cue.rules : [cue.evidence]).filter(Boolean);
      return rules.length
        ? `${label} (from ${rules.map(rule => `“${rule}”`).join(', ')})` : label;
    }
    return cue?.evidence ? `“${cue.evidence}” → ${label}` : label;
  }

  function signature(cues) {
    return JSON.stringify((cues || []).map(cue => [cue.field, cue.value]));
  }

  function applyLabel(count) {
    return count === 1 ? t('Apply 1 suggestion and search') : t('Apply {count} suggestions and search', { count });
  }

  function create(context = {}) {
    const doc = context.document;
    const brief = () => context.brief?.() || null;
    const listeners = [];
    let initialized = false;
    let bypass = false;
    let declined = null;
    let opener = null;
    let shown = [];

    const node = id => doc?.getElementById?.(id) || null;

    function listen(target, type, handler, options) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler, options);
      listeners.push({ target, type, handler, options });
    }

    /* The search the author chose, on the Candidates step's own button. */
    function proceed(button) {
      bypass = true;
      try {
        button?.click?.();
      } finally {
        bypass = false;
      }
    }

    function render(cues) {
      const list = node('search-suggestions-list');
      if (list) {
        list.textContent = '';
        cues.forEach(cue => {
          const item = doc.createElement('li');
          item.textContent = describe(cue);
          list.appendChild(item);
        });
      }
      const apply = node('btn-apply-suggestions-search');
      if (apply) apply.textContent = applyLabel(cues.length);
      const title = node('search-suggestions-title');
      if (title) {
        title.textContent = cues.length === 1
          ? t('Apply this suggestion first?') : t('Apply these suggestions first?');
      }
    }

    function show(cues, button) {
      const modal = node('search-suggestions-modal');
      if (!modal) return proceed(button);
      opener = button;
      shown = cues;
      render(cues);
      modal.classList.remove('hidden');
      modal.setAttribute('aria-hidden', 'false');
      node('btn-apply-suggestions-search')?.focus?.();
      return true;
    }

    function hide() {
      const modal = node('search-suggestions-modal');
      modal?.classList?.add('hidden');
      modal?.setAttribute?.('aria-hidden', 'true');
      const button = opener;
      opener = null;
      return button;
    }

    /* ``held`` is a search the author started and that waits for the
       answer; from Describe nothing is held -- the step opens as it always
       did, and the question is whether to search there now. */
    async function ask(button, held = true) {
      let cues = [];
      try {
        cues = await brief()?.pendingSuggestions?.() || [];
      } catch (_error) {
        cues = [];
      }
      if (!cues.length || signature(cues) === declined) {
        return held ? proceed(button) : false;
      }
      return show(cues, button);
    }

    /* Capture, so the search button's own handlers wait for the answer.
       Nothing is held back when there is nothing to ask: no suggestion left
       to apply and no reading still to come. */
    function onClick(event) {
      if (bypass) return;
      const button = event.target?.closest?.(TRIGGERS);
      if (!button || button.disabled || button.getAttribute?.('aria-disabled') === 'true') return;
      const reading = brief();
      if (!reading?.pendingSuggestions) return;
      const waiting = reading.readingPending?.();
      const cues = reading.unappliedCues?.() || [];
      if (!waiting && (!cues.length || signature(cues) === declined)) return;
      if (button.id === DESCRIBE) {
        // Search candidates opens the step; the search is then offered.
        Promise.resolve().then(() => ask(node(SEARCH), false));
        return;
      }
      event.preventDefault?.();
      event.stopImmediatePropagation?.();
      ask(button);
    }

    async function applyAndSearch() {
      const button = hide();
      declined = null;
      await brief()?.applyAllCues?.();
      proceed(button);
    }

    function searchWithout() {
      declined = signature(shown);
      proceed(hide());
    }

    function close() {
      hide();
    }

    function init() {
      if (initialized || !doc) return controller;
      initialized = true;
      listen(doc, 'click', onClick, true);
      listen(node('btn-apply-suggestions-search'), 'click', applyAndSearch);
      listen(node('btn-search-without-suggestions'), 'click', searchWithout);
      listen(node('btn-search-suggestions-close'), 'click', close);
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
      init, dispose, ask, applyAndSearch, searchWithout, close,
      isOpen: () => {
        const modal = node('search-suggestions-modal');
        return Boolean(modal) && !modal.classList.contains('hidden');
      },
    });
    return controller;
  }

  return { create, describe, signature, applyLabel, TRIGGERS };
}));

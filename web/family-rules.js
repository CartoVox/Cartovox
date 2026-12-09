/* Which language families a world may name in, as one row per family.

   The brief used to ask this with two multiple-selects three rows tall: a
   list clipped mid-word, a first row ("Any installed family") that stayed
   selected beside a real choice, a plain click that silently dropped every
   other choice, Cmd-click to keep them, and a selection that turned grey the
   moment the box lost focus. A tester reasonably concluded the boxes did not
   work. Here every family says its own state in words -- Allowed, Any,
   Never -- and the sentence underneath says what the world will do.

   The data shape is the brief's: ``allowed`` (empty means the automatic pool) and
   ``forbidden`` lists of family ids. Create keeps writing it through its two
   select elements (hidden now, still the brief's fields); a saved world's
   Lexicon sends it to POST naming-families. */
(function attachAtlasFamilyRules(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFamilyRules = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function familyRulesModule() {
  'use strict';

  const STATES = Object.freeze(['allowed', 'any', 'forbidden']);
  const STATE_LABELS = Object.freeze({ allowed: 'Allowed', any: 'Any', forbidden: 'Never' });
  const STATE_TIPS = {
    allowed: 'Add this family to the list used for generated names.',
    any: 'Let the world choose automatically unless you have marked any family Allowed.',
    forbidden: 'Exclude this family from generated names.',
  };
  // Interface words in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function escape(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[char]));
  }

  function stateOf(id, allowed, forbidden) {
    if ((forbidden || []).includes(id)) return 'forbidden';
    if ((allowed || []).includes(id)) return 'allowed';
    return 'any';
  }

  /** The two lists after one family is set to one state, in catalogue order. */
  function setState(families, allowed, forbidden, id, state) {
    const order = (families || []).map(row => row.id);
    const allow = new Set(allowed || []);
    const forbid = new Set(forbidden || []);
    allow.delete(id);
    forbid.delete(id);
    if (state === 'allowed') allow.add(id);
    if (state === 'forbidden') forbid.add(id);
    const sorted = set => order.filter(key => set.has(key));
    return { allowed: sorted(allow), forbidden: sorted(forbid) };
  }

  function list(labels) {
    if (labels.length <= 1) return labels.join('');
    return t('{list} and {last}', { list: labels.slice(0, -1).join(', '), last: labels[labels.length - 1] });
  }

  /** What the world will do, in one sentence, and whether it can. */
  function summary(families, allowed, forbidden) {
    const rows = families || [];
    const label = id => rows.find(row => row.id === id)?.label || id;
    const allow = (allowed || []).filter(id => !(forbidden || []).includes(id));
    const forbid = forbidden || [];
    const explicit = (allowed || []).length > 0;
    const hasOptional = rows.some(row => row.optional);
    const pool = rows.filter(row => (explicit ? (allowed || []).includes(row.id) : !row.optional)
      && !forbid.includes(row.id)).map(row => row.id);
    if (!pool.length) {
      return { text: t('Every family is ruled out: allow one, or take one off Never.'), ok: false, pool };
    }
    let text;
    if (explicit) {
      text = t('Names only in {families}.', { families: list(allow.map(label)) });
      const idle = rows.filter(row => stateOf(row.id, allow, forbid) === 'any').map(row => row.label);
      if (idle.length) text += ` ${t('While any family is Allowed, the ones left on Any are not used.')}`;
    } else if (hasOptional) {
      text = rows.some(row => row.custom)
        ? t('Classic families and your tongues (automatic).')
        : t('Classic families (automatic).');
      if (forbid.length) text += ` ${t('Never: {families}.', { families: list(forbid.map(label)) })}`;
      text += ` ${t('Optional styles need Allowed or a realm request.')}`;
    } else if (forbid.length) {
      text = t('Any family except {families}.', { families: list(forbid.map(label)) });
    } else {
      text = t('Any family.');
    }
    return { text, ok: true, pool };
  }

  function markup(families, allowed, forbidden, options = {}) {
    const name = options.name || 'family-rules';
    const said = summary(families, allowed, forbidden);
    const rows = (families || []).map(row => {
      const state = stateOf(row.id, allowed, forbidden);
      return `<div class="family-rule is-${state}" role="group"
                   aria-label="${escape(row.label)}" data-family-row="${escape(row.id)}">
          <span class="family-rule-name">${escape(row.label)}${row.custom
            ? '<span class="family-rule-note" data-i18n="your tongue">your tongue</span>' : row.optional
              ? '<span class="family-rule-note" data-i18n="choose Allowed to use">choose Allowed to use</span>' : ''}</span>
          <span class="family-rule-states">${STATES.map(each => `
            <button type="button" class="family-rule-state is-${each}"
                    data-tip="${escape(t(STATE_TIPS[each]))}" data-family-rule="${escape(row.id)}" data-rule="${each}"
                    aria-pressed="${each === state ? 'true' : 'false'}"
                    aria-label="${escape(row.label)}: ${escape(t(STATE_LABELS[each]))}" data-i18n="${STATE_LABELS[each]}">${escape(t(STATE_LABELS[each]))}</button>`).join('')}
          </span>
        </div>`;
    }).join('');
    return `<div class="family-rules" data-family-rules="${escape(name)}">
        <div class="family-rules-rows">${rows}</div>
        <p class="family-rules-summary${said.ok ? '' : ' is-error'}" role="status"
           aria-live="polite" data-i18n-live>${escape(said.text)}</p>
      </div>`;
  }

  /* A control bound to a host element. ``read()`` returns
     {families, allowed, forbidden}; ``write(next)`` is told the new lists. */
  function create(context = {}) {
    const host = () => (typeof context.host === 'function' ? context.host() : context.host);
    let bound = null;

    function render() {
      const target = host();
      if (!target) return;
      const { families, allowed, forbidden } = context.read();
      target.innerHTML = markup(families, allowed, forbidden, { name: context.name });
    }

    function onClick(event) {
      const button = event.target?.closest?.('[data-family-rule]');
      if (!button) return;
      event.preventDefault?.();
      const { families, allowed, forbidden } = context.read();
      const next = setState(families, allowed, forbidden,
        button.dataset.familyRule, button.dataset.rule);
      context.write(next);
      render();
      host()?.querySelector?.(
        `[data-family-rule="${button.dataset.familyRule}"][data-rule="${button.dataset.rule}"]`)?.focus?.();
    }

    function init() {
      const target = host();
      if (!target || bound === target) return controller;
      bound?.removeEventListener?.('click', onClick);
      target.addEventListener?.('click', onClick);
      bound = target;
      return controller;
    }

    const controller = Object.freeze({ init, render });
    return controller;
  }

  /* Read and write the brief's two select fields (Create). An empty list is
     the select's empty option, as World Brief's own fill() leaves it. */
  function selectFields(doc, allowedId, forbiddenId) {
    const node = id => doc.getElementById?.(id);
    const picked = select => Array.from(select?.selectedOptions || [], option => option.value)
      .filter(Boolean);
    return {
      read() {
        const families = Array.from(node(allowedId)?.options || [])
          .filter(option => option.value)
          .map(option => ({
            id: option.value,
            label: String(option.textContent || option.value).replace(/\s*\(your tongue\)$/, ''),
            custom: Boolean(option.dataset?.tongue),
            ...(option.dataset?.optional === 'true' ? { optional: true } : {}),
          }));
        return { families, allowed: picked(node(allowedId)), forbidden: picked(node(forbiddenId)) };
      },
      write({ allowed, forbidden }) {
        [[allowedId, allowed], [forbiddenId, forbidden]].forEach(([id, values]) => {
          const select = node(id);
          if (!select) return;
          Array.from(select.options || []).forEach(option => {
            option.selected = values.length ? values.includes(option.value) : option.value === '';
          });
          const Event_ = doc.defaultView?.Event || (typeof Event === 'function' ? Event : null);
          if (Event_) select.dispatchEvent?.(new Event_('change', { bubbles: true }));
        });
      },
    };
  }

  return { create, markup, summary, setState, stateOf, selectFields, STATES, STATE_LABELS };
}));

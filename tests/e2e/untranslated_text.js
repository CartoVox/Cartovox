async ({ root, language, suspects }) => {
  // English interface text left showing in a translated interface. A word on
  // screen (or in an aria-label, title, placeholder or alt) that is a
  // catalogue message, or fills one of its patterns, while the reader's
  // catalogue says it otherwise, was never handed to the catalogue: an
  // element without data-i18n, or a script string without t().
  const cache = window.__untranslatedCatalogs || (window.__untranslatedCatalogs = {});
  if (!cache[language]) {
    const read = async code => (await (await fetch(`/locales/${code}.json`)).json()).messages;
    const [english, said] = await Promise.all([read('en'), read(language)]);
    const exact = new Map();
    const patterns = [];
    const spaced = value => value.replace(/\s+/g, ' ').trim();
    for (const key of Object.keys(english)) {
      const ours = said[key];
      if (!ours || ours === key) continue;
      const text = spaced(key);
      // A message too short to be words (a unit, a letter) is no evidence.
      if (!/[A-Za-z]{3}/.test(text.replace(/\{[A-Za-z0-9_]+\}/g, ''))) continue;
      if (/\{[A-Za-z][A-Za-z0-9_]*\}/.test(text)) {
        const fixed = text.replace(/\{[A-Za-z0-9_]+\}/g, '');
        if (fixed.replace(/[^A-Za-z]/g, '').length < 6) continue;
        const source = text.split(/\{[A-Za-z][A-Za-z0-9_]*\}/)
          .map(part => part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('(.+?)');
        patterns.push([new RegExp(`^${source}$`), key]);
      } else {
        exact.set(text, key);
      }
    }
    // Words the reader's catalogue itself says: a translation that happens
    // to be another message's English is the reader's language, not English.
    const theirs = new Set(Object.values(said).map(spaced));
    cache[language] = { exact, patterns, theirs };
  }
  const { exact, patterns, theirs } = cache[language];
  const visible = el => el.checkVisibility
    ? el.checkVisibility({ opacityProperty: true, visibilityProperty: true })
    : !!(el.offsetWidth || el.offsetHeight);
  const path = el => {
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && parts.length < 4) {
      if (node.id) { parts.unshift('#' + node.id); break; }
      let part = node.tagName.toLowerCase();
      const cls = [...node.classList].filter(c => !/^(is-|has-|active$|hidden$)/.test(c)).slice(0, 2);
      if (cls.length) part += '.' + cls.join('.');
      parts.unshift(part);
      node = node.parentElement;
    }
    return parts.join(' > ');
  };
  const english = text => {
    const value = text.replace(/\s+/g, ' ').trim();
    if (!value || theirs.has(value)) return '';
    if (exact.has(value)) return exact.get(value);
    for (const [pattern, key] of patterns) if (pattern.test(value)) return key;
    return '';
  };
  const authored = el => el.closest('[data-i18n-ignore], [contenteditable]:not([contenteditable="false"]), '
    + '.ProseMirror, pre, code, script, style, svg, template, noscript');
  // Words no catalogue language but English uses: a sentence holding two
  // of them was probably never translated (it is not in the catalogue).
  const ENGLISH = new Set(('the and with from this that your its are was will been have has into than '
    + 'then when where which what each only more less shows click choose here there they their these '
    + 'those other every about after before would could should not can for of by or is it').split(' '));
  const looksEnglish = text => {
    const value = text.replace(/\s+/g, ' ').trim();
    if (theirs.has(value)) return false;
    const words = new Set(value.toLowerCase().match(/[a-z]+/g) || []);
    return [...words].filter(word => ENGLISH.has(word)).length >= 2;
  };
  const rows = [];
  const seen = new Set();
  const report = (el, where, text, key) => {
    const selector = path(el);
    const id = `${selector}|${where}|${text}`;
    if (seen.has(id)) return;
    seen.add(id);
    rows.push({ selector, where, text: text.replace(/\s+/g, ' ').trim().slice(0, 140), key });
  };
  const scope = document.querySelector(root) || document.body;
  const walker = document.createTreeWalker(scope, NodeFilter.SHOW_ELEMENT);
  for (let el = scope; el; el = walker.nextNode()) {
    if (authored(el) || !visible(el)) continue;
    // The element's own words: its text nodes together, as data-i18n reads
    // them, and its whole text when it holds only inline words.
    const own = [...el.childNodes].filter(node => node.nodeType === 3).map(node => node.nodeValue).join('');
    let key = own.trim() ? english(own) : '';
    if (key) report(el, 'text', own, key);
    else if (suspects && own.trim() && looksEnglish(own)) report(el, 'suspect', own, '');
    else if (el.childElementCount && el.childElementCount <= 4
             && [...el.children].every(child => ['B', 'STRONG', 'EM', 'I', 'SPAN', 'SMALL', 'BR', 'A', 'KBD', 'CODE'].includes(child.tagName))
             && !el.querySelector('[data-i18n-ignore]')) {
      key = english(el.textContent);
      if (key) report(el, 'text', el.textContent, key);
    }
    for (const name of ['aria-label', 'placeholder', 'alt']) {
      const value = el.getAttribute(name);
      if (!value) continue;
      key = english(value);
      if (key) report(el, name, value, key);
    }
    // A tooltip (a title ui-hints turned into data-tip) is said when it is
    // shown (ui-hints.js said()): a catalogue message reads in the reader's
    // language then, so only words the catalogue does not hold stay English.
    if (suspects) {
      for (const name of ['title', 'data-tip', 'aria-description']) {
        const value = el.getAttribute(name);
        if (value && !exact.has(value.replace(/\s+/g, ' ').trim()) && looksEnglish(value)) {
          report(el, `${name} suspect`, value, '');
        }
      }
    }
    if (el.tagName === 'SELECT') {
      for (const option of el.options) {
        key = english(option.textContent);
        if (key) report(el, 'option', option.textContent, key);
      }
    }
  }
  return rows;
}

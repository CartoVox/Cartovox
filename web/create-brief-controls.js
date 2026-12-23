/* Link story interpretations and candidate explanations to the controls they
   already use. Loaded with the brief, alongside its existing reading. */
(function attachCreateBriefControls(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateBriefControls = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function createBriefControls() {
  'use strict';

  const SOURCES = new WeakMap();
  const SECTION_LABELS = { story: 'Story', planet: 'Planet', land: 'Land', peoples: 'Peoples',
    tongues: 'Tongues', tectonics: 'Tectonics', limits: 'Limits', advanced: 'Advanced', build: 'Build' };
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (whole, name) => values[name] ?? whole);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[ch]);

  function setting(doc, name) {
    return doc.getElementById(`set-${String(name).toLowerCase().replace(/[^a-z0-9]+/g, '-')}`);
  }

  function formControl(doc, id) {
    return doc.getElementById(id === 'header-preset-select' ? 'preset-pills' : id);
  }

  /* A label's own words: ui-hints puts its "i" mark inside the label, and
     the link then read "Climatei". */
  function labelWords(node) {
    if (!node) return '';
    const words = [...(node.childNodes || [])]
      .filter(child => !child.classList?.contains('hint-mark'))
      .map(child => child.textContent).join('') || node.textContent || '';
    return words.replace(/\s+/g, ' ').trim();
  }

  function controlLabel(element, fallback) {
    const label = element.labels?.[0] || element.closest?.('.brief-field, .field, .setting-row');
    return element.getAttribute?.('aria-label') || labelWords(label?.querySelector?.(
      'span[data-i18n], .setting-name, .field-label, strong'))
      || element.previousElementSibling?.classList.contains('field-label')
        && labelWords(element.previousElementSibling) || fallback;
  }

  function destinations(cue, doc, state = {}) {
    if (!cue?.control) return [];
    if (cue.kind === 'setting') {
      return Object.keys(cue.value || {}).map(name => ({
        key: name, section: 'advanced',
        label: state.settingsHelp?.[name]?.label || t(name.replaceAll('_', ' ')),
      }));
    }
    const control = formControl(doc, cue.control);
    const section = control?.closest?.('.brief-section')?.dataset.briefSection
      || (cue.kind === 'output' && control ? 'build' : '');
    if (!(section in SECTION_LABELS)) return [];
    const fallback = globalThis.AtlasInterfaceLanguage?.say?.(cue.i18n?.label, cue.label) ?? cue.label;
    return [{ id: control.id, section, label: controlLabel(control, fallback) }];
  }

  function links(cues, doc, state = {}) {
    const distinct = new Map();
    for (const cue of cues) {
      for (const target of destinations(cue, doc, state)) distinct.set(target.key || target.id, target);
    }
    return [...distinct.values()].map(({ key, id, section, label }) => {
      const target = key ? `data-brief-setting="${esc(key)}"` : `data-brief-control="${esc(id)}"`;
      return `<button type="button" class="text-btn brief-control-link" ${target}>${
        esc(t('{section} › {setting}', { section: t(SECTION_LABELS[section]), setting: label }))}</button>`;
    }).join(' ');
  }

  function badgeHost(control) {
    return control?.closest?.('.setting-row, .brief-field, .field, label') || control;
  }

  function mark(doc, cues, state, owns) {
    const counts = new Map();
    const rows = new Map();
    for (const cue of cues) {
      if (cue.dismissed || cue.source === 'rules') continue;
      const status = cue.overrides ? 'yours' : cue.agrees && owns(cue) ? 'story' : '';
      if (!status) continue;
      for (const target of destinations(cue, doc, state)) {
        if (status === 'story') {
          const kept = counts.get(target.section) || new Set();
          kept.add(target.key || target.id);
          counts.set(target.section, kept);
        }
        const row = badgeHost(target.key ? setting(doc, target.key) : formControl(doc, target.id));
        if (row) rows.set(row, status);
      }
    }
    SOURCES.set(doc, counts);
    for (const present of doc.querySelectorAll?.('[data-brief-cue-source]') || []) {
      if (!rows.has(present.parentElement)) present.remove();
    }
    for (const [row, status] of rows) {
      let badge = row.querySelector(':scope > [data-brief-cue-source]');
      if (!badge) {
        badge = doc.createElement('small');
        badge.className = 'brief-cue-source';
        row.append(badge);
      }
      const text = t(status === 'story' ? 'From your story' : 'Your choice wins');
      if (badge.dataset.briefCueSource !== status) badge.dataset.briefCueSource = status;
      if (badge.textContent !== text) badge.textContent = text;
    }
  }

  function count(doc, section) {
    return SOURCES.get(doc)?.get(section)?.size || 0;
  }

  function landOn(doc, control) {
    const row = badgeHost(control);
    if (!row) return false;
    for (const previous of doc.querySelectorAll('[data-brief-target-active]')) {
      previous.removeAttribute('data-brief-target-active');
    }
    row.setAttribute('data-brief-target-active', '');
    const takeFocus = control.matches('input:not([type="hidden"]), select, textarea, button')
      ? control : control.querySelector('button[aria-pressed="true"], button, input:not([type="hidden"])') || row;
    if (takeFocus === row && !row.hasAttribute('tabindex')) row.tabIndex = -1;
    takeFocus.focus({ preventScroll: true });
    row.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    return true;
  }

  async function follow(doc, button, { workspace, reviewSetting }) {
    const { briefControl, briefSetting } = button.dataset;
    if (briefSetting) {
      await reviewSetting?.(briefSetting);
      return landOn(doc, setting(doc, briefSetting));
    }
    const control = formControl(doc, briefControl);
    const section = control?.closest?.('.brief-section')?.dataset.briefSection;
    if (section) {
      workspace?.go('describe');
      workspace?.showBriefSection(section, { reveal: true });
    } else if (control?.id === 'header-city-maps') {
      workspace?.go('build');
    }
    return landOn(doc, control);
  }

  return { destinations, links, mark, count, follow };
}));

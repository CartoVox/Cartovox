/* The same lettering choices on the World, continent and region maps. */
(function attachMapNameStyle(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapNameStyle = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapNameStyleModule() {
  'use strict';

  const DEFAULT = Object.freeze({ scale: 100, font: 'look', outline: 'normal', background: 'look', opacity: 35 });
  const FAMILIES = {
    serif: 'Newsreader, Georgia, serif', display: 'Cinzel, Georgia, serif',
    italic: 'Newsreader, Georgia, serif', sans: 'Archivo, sans-serif',
  };
  const OUTLINES = { none: 0, thin: 0.5, normal: 1 };
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (whole, name) => values[name] ?? whole);

  function style(saved) {
    return { ...DEFAULT, ...saved };
  }

  function lettering(face, choice) {
    if (choice.font === 'look') return face;
    return { ...face, family: FAMILIES[choice.font] || face.family, italic: choice.font === 'italic' };
  }

  function outline(choice) {
    return OUTLINES[choice.outline] ?? 1;
  }

  function background(choice) {
    return choice.background === 'on' ? choice.opacity / 100 : 0;
  }

  function controls(doc, value, disabled = false) {
    const names = style(value);
    for (const input of doc.querySelectorAll?.('[data-map-name-style]') || []) {
      const key = input.dataset.mapNameStyle;
      input.value = String(names[key]);
      input.disabled = disabled || (key === 'opacity' && names.background !== 'on');
      if (input.type === 'range') {
        input.setAttribute('aria-valuetext', t('{percent}%', { percent: input.value }));
        const output = doc.getElementById(`${input.id}-value`);
        if (output) output.textContent = t('{percent}%', { percent: input.value });
      }
    }
  }

  function inputStyle(doc, control, saved) {
    const key = control.dataset.mapNameStyle;
    if (!Object.hasOwn(DEFAULT, key)) return null;
    const result = style(saved);
    result[key] = control.type === 'range' ? Number(control.value) : control.value;
    controls(doc, result);
    return result;
  }

  return { DEFAULT, style, lettering, outline, background, controls, inputStyle };
}));

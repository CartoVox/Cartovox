/* The pin icons an author may choose for a story pin or a regional pin:
   CartoVox's own line drawings, white on the pin's coloured disc, as the
   World map's landmark symbols are. A copy of world/pin_icons.py ICONS
   (tests/test_pin_icons.py checks they agree); the vector exports draw the
   same paths. */
(function attachAtlasPinIcons(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPinIcons = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function pinIconsModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values) ?? key.replace(/\|[a-z][a-z0-9-]*$/, '');
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  // id, label, path
  const ICONS = Object.freeze([
    ["castle", "Castle", "M-4 4V-1.5h1.5V-3h1.2v1.5h2.6V-3h1.2v1.5H4V4ZM-1 4V1.5h2V4"],
    ["tower", "Tower", "M-2 4.5V-2.5h4v7ZM-2.6-2.5v-2h1.1v1h1v-1h1v1h1v-1h1.1v2ZM-.6 4.5v-2h1.2v2"],
    ["skull", "Skull", "M-3.5-.5a3.5 3.5 0 1 1 7 0c0 1.4-.8 2-1.5 2.4V4h-4V1.9C-2.7 1.5-3.5.9-3.5-.5ZM-1.6-.8h.1M1.5-.8h.1M-1 4V2.8M1 4V2.8"],
    ["swords", "Crossed swords", "M-4-4 3.8 3.8M4-4-3.8 3.8M.8 3.2l2.4-2.4M-.8 3.2-3.2.8"],
    ["tavern", "Tavern", "M-3.5-3h5v7.5h-5ZM1.5-1.5H3a1 1 0 0 1 1 1v2a1 1 0 0 1-1 1H1.5M-3.5-3c0-1.2 1-1.6 2.5-1.6S1.5-4.2 1.5-3"],
    ["temple", "Temple", "M-4.5 4.5h9M-4-2.5h8L0-5ZM-3-2.5v6M-1-2.5v6M1-2.5v6M3-2.5v6"],
    ["shrine", "Shrine", "M-3 4h6M-2 4V0h4v4M-3.2 0h6.4L0-3.5ZM0 4V2"],
    ["ship", "Ship", "M-4.5 1.5h9L3 4.2H-3ZM0 1.5V-5M0-5l3.5 5H0M0-4-3-.5h3"],
    ["cave", "Cave", "M-4.5 4V1a4.5 4.5 0 0 1 9 0v3ZM-1.5 4V1.8a1.5 1.5 0 0 1 3 0V4"],
    ["star", "Star", "M0-4.8 1.4-1.6 4.7-1.3 2.2.9 3 4.2 0 2.5-3 4.2-2.2.9-4.7-1.3-1.4-1.6Z"],
    ["question", "Question", "M-2-2a2 2 0 1 1 3 1.7C.4.1 0 .5 0 1.4M0 3.4v.1"],
    ["exclamation", "Warning", "M0-4.5V1M0 3.4v.1"],
    ["crown", "Crown", "M-4 3h8M-4 3-4.5-3l2.5 2L0-4l2 3 2.5-2L4 3"],
    ["anchor", "Anchor", "M0-3.5v8M-2-1.8h4M-4 1.5c.5 2 2 3 4 3s3.5-1 4-3M0-3.5a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"],
    ["tree", "Tree", "M0 4.5v-3M-3.5 1.5h7L0-4.8Z"],
    ["mountain", "Mountain", "M-4.8 4-1.5-2.5.4.8l1.4-2L4.8 4ZM-2.7-.2l1.2.9.9-.8"],
    ["house", "House", "M-3.8 3.5V-1L0-4l3.8 3v4.5ZM-1 3.5V.8h2v2.7"],
    ["ruins", "Ruins", "M-4 4h8M-3 2.7V-3M0 2.7V-1.2M3 2.7V-3M-4-3h2M2-3h2"],
    ["flag", "Flag", "M-3 4.5v-9M-3-4.5h6l-1.6 2 1.6 2h-6"],
    ["gem", "Gem", "M-3.5-1.5 0 4.5l3.5-6L2-4h-4ZM-3.5-1.5h7M-1-4l-.2 2.5L0 4.5l1.2-6L1-4"],
    ["chest", "Treasure", "M-4-1h8v5h-8ZM-4-1c0-2 1.5-3.2 4-3.2S4-3 4-1M-.7.6h1.4v1.5h-1.4Z"],
    ["book", "Book", "M0-3v7.5M0-3c-1.2-.9-2.6-1.2-4.2-1v7.4c1.6-.2 3 .1 4.2 1M0-3c1.2-.9 2.6-1.2 4.2-1v7.4c-1.6-.2-3 .1-4.2 1"],
    ["scroll", "Scroll", "M-3-3.5h6v7h-6ZM-4-3.5h1M3 3.5h1M-1.5-1.5h3M-1.5.5h3"],
    ["eye", "Eye", "M-4.6 0C-3-2.8 3-2.8 4.6 0 3 2.8-3 2.8-4.6 0ZM0-1.4a1.4 1.4 0 1 0 0 2.8 1.4 1.4 0 0 0 0-2.8Z"],
    ["moon", "Moon", "M1.8-4.2A4.5 4.5 0 1 0 4.2 2 3.6 3.6 0 0 1 1.8-4.2Z"],
    ["sun", "Sun", "M0-1.8a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6ZM0-4.8v1.4M0 3.4v1.4M-4.8 0h1.4M3.4 0h1.4M-3.4-3.4l1 1M2.4 2.4l1 1M3.4-3.4l-1 1M-2.4 2.4l-1 1"],
    ["campfire", "Campfire", "M0 3c-1.7 0-2.6-1-2.6-2.4 0-1.7 1.7-2.4 1.4-4.3 1.4.7 2 1.9 1.7 3.1.7-.3 1-.9 1-1.5.8.8 1.1 1.6 1.1 2.7C2.6 2 1.7 3 0 3ZM-3.5 4.6l7-1.4M3.5 4.6l-7-1.4"],
    ["drop", "Spring", "M0-4.6C-1.8-1.6-3 .1-3 1.6a3 3 0 0 0 6 0C3 .1 1.8-1.6 0-4.6Z"],
    ["well", "Well", "M-3.5 0h7v4.2h-7ZM-3.5-3.8h7M-2.8-3.8V0M2.8-3.8V0M0-3.8v2.2"],
    ["bridge", "Bridge", "M-4.8-1.2h9.6M-4.2-1.2v5M4.2-1.2v5M-4.2 3.8C-4.2.4 4.2.4 4.2 3.8M-2-1.2V-3M2-1.2V-3"],
    ["ford", "Ford", "M-4.8 2c1.2-1 2.4-1 3.6 0s2.4 1 3.6 0 1.6-.8 1.6-.8M-3.5-1.5h.1M-1.2-2.2h.1M1.2-1.5h.1M3.5-2.2h.1"],
    ["lighthouse", "Lighthouse", "M-1.5 4.5-1-2.5h2l.5 7ZM-2.5 4.5h5M-1.6-2.5V-4h3.2v1.5M0-4v-.8M-4.5-3.8l2.4.6M4.5-3.8l-2.4.6"],
    ["signpost", "Waystation", "M0 4.5v-9M0-3.8h3.6l1 1-1 1H0M0-.4h-3.6l-1 1 1 1H0"],
    ["pickaxe", "Mine", "M-3.8-1.6C-1.6-3.9 1.6-3.9 3.8-1.6M0-3.3v7.8"],
    ["paw", "Beast", "M0 4.2c-2 0-3-1.2-2.4-2.4C-1.8.4-1 0 0 0s1.8.4 2.4 1.8C3 3 2 4.2 0 4.2ZM-3.6-2.1a.9.9 0 1 0 0 1.8.9.9 0 0 0 0-1.8ZM3.6-2.1a.9.9 0 1 0 0 1.8.9.9 0 0 0 0-1.8ZM-1.4-4.6a.9.9 0 1 0 0 1.8.9.9 0 0 0 0-1.8ZM1.4-4.6a.9.9 0 1 0 0 1.8.9.9 0 0 0 0-1.8Z"],
    ["key", "Key", "M-2-4a2 2 0 1 0 0 4 2 2 0 0 0 0-4ZM-.6-.6l5 5M2.4 2.4l1.4-1.4M3.6 3.6l1-1"],
    ["heart", "Heart", "M0 4.2C-2.6 2.4-4.4.8-4.4-1.2A2.2 2.2 0 0 1 0-2a2.2 2.2 0 0 1 4.4.8C4.4.8 2.6 2.4 0 4.2Z"],
    ["portal", "Portal", "M-3.5 4.5v-5a3.5 3.5 0 0 1 7 0v5M-1.6 1.5A1.6 1.6 0 1 1 0 3.1"],
    ["tent", "Camp", "M-4.5 4 0-4.5 4.5 4ZM0-4.5V4M-1.5 4 0 1.2 1.5 4"],
    ["wheat", "Farm", "M0 4.5V-2M0-2c-1.4-.6-1.8-1.8-1.6-2.8 1.2.2 1.8 1.4 1.6 2.8ZM0-2c1.4-.6 1.8-1.8 1.6-2.8-1.2.2-1.8 1.4-1.6 2.8ZM0 .5C-1.4-.1-1.8-1.3-1.6-2.3M0 .5C1.4-.1 1.8-1.3 1.6-2.3"],
    ["grave", "Grave", "M-2.5 4v-5.5a2.5 2.5 0 0 1 5 0V4ZM-4 4h8M0-2v3M-1.2-.8h2.4"],
    ["anvil", "Forge", "M-4.4-2.4h8.4c0 1.4-1.2 2.4-2.6 2.4H-2.2C-3.6 0-4.4-1-4.4-2.4ZM-1 0v2M1.4 0v2M-2.6 4h5.2l-.8-2H-1.8Z"],
  ].map(row => Object.freeze(row)));
  const BY_ID = new Map(ICONS.map(row => [row[0], row]));
  /* The pin colours offered beside the icons; any #rrggbb is kept. */
  const COLOURS = Object.freeze(['#e57b6f', '#e4b85f', '#74c69d', '#6cc4ff', '#c9a7ff', '#ff8a96', '#d8d1bf', '#8c7a6b']);

  function glyph(id) {
    const row = BY_ID.get(id);
    return row ? `<path d="${row[2]}"/>` : '';
  }

  function clean(id) {
    return BY_ID.has(id) ? id : '';
  }

  function cleanColour(value) {
    return /^#[0-9a-fA-F]{6}$/.test(String(value || '')) ? String(value).toLowerCase() : '';
  }

  // An icon's label as its message: "Key" alone is a map's key.
  const MESSAGES = Object.freeze({ Key: 'Key|object' });

  /* A row of icon choices as radio buttons named ``name``, the first one
     "no icon" (the category's own symbol), with a colour picker after it. */
  function pickerMarkup(name, chosen = '', colour = '') {
    const option = (id, label, inner) => `<label class="pin-icon-choice" title="${escape(t(MESSAGES[label] || label))}">`
      + `<input type="radio" name="${escape(name)}" value="${escape(id)}"${id === (chosen || '') ? ' checked' : ''}`
      + ` aria-label="${escape(t(MESSAGES[label] || label))}"><svg viewBox="-6 -6 12 12" aria-hidden="true">${inner}</svg></label>`;
    return `<div class="pin-icon-picker" role="radiogroup" aria-label="${escape(t('Pin icon'))}">`
      + option('', 'Category symbol', '<circle r="2"/>')
      + ICONS.map(([id, label]) => option(id, label, glyph(id))).join('')
      + '</div>'
      + `<label class="pin-colour-choice"><span>${escape(t('Pin colour'))}</span>`
      + `<input type="color" name="${escape(name)}-colour" value="${escape(cleanColour(colour) || COLOURS[0])}"></label>`;
  }

  /* What a picker made with ``pickerMarkup`` holds: {icon, colour}. */
  function readPicker(container, name) {
    const icon = container?.querySelector?.(`input[name="${name}"]:checked`)?.value || '';
    const colour = container?.querySelector?.(`input[name="${name}-colour"]`)?.value || '';
    return { icon: clean(icon), colour: cleanColour(colour) };
  }

  return { ICONS, COLOURS, glyph, clean, cleanColour, pickerMarkup, readPicker };
}));

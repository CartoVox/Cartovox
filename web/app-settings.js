/*
 * CartoVox app preferences.
 *
 * How the installation looks and behaves — not what a world is. Nothing in
 * here may reach a saved world's geography, configuration, canon, or exported
 * map content; the record below is display state and only display state.
 *
 * The core is deliberately free of DOM access so the normalisation rules can
 * run under Node as well as in the browser, in the same shape as
 * `map-density.js`. `install()` is the only part that touches a document, and
 * the browser is the only caller.
 *
 * Three rules earn their keep here, because each one is a way a preferences
 * layer usually breaks:
 *
 *   1. Fall back per field, never by discarding the record. One bad value
 *      should cost the author that value, not every choice they ever made.
 *   2. Keep unknown keys. A record written by a newer CartoVox must survive a
 *      round trip through an older one rather than being quietly truncated.
 *   3. Never let storage stop the app. Private browsing, a full quota, and a
 *      fallback origin all present as a throwing localStorage, and none of
 *      them is a reason CartoVox cannot open.
 */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppSettings = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

  const customiseModel = globalThis.AtlasSurfaceCustomise
    || (typeof require === 'function' ? require('./surface-customise.js') : null);
  const STORAGE_KEY = 'cartovox.appPreferences.v1';
  const SCHEMA_VERSION = 1;
  const CHANGE_EVENT = 'atlas:preferences-changed';

  /* The allowed values, in one place. The inline first-paint bootstrap in
     index.html necessarily restates these — it runs before this file loads —
     so a test compares the two and fails if they drift apart. */
  /* Atlas (1.0) is the default pair; Delta's look stays as Delta Dark
     and Delta Light under its old ids, so a saved choice still opens it. */
  const THEMES = Object.freeze(['atlas-dark', 'atlas-light', 'system',
    'cartovox-dark', 'parchment-light',
    'abyssal-cartographer', 'ember-forge', 'sage-observatory']);
  const LIGHT_THEMES = Object.freeze(['atlas-light', 'parchment-light', 'sage-observatory']);
  const LANGUAGES = Object.freeze(['en', 'de', 'fr', 'es', 'pt', 'pl']);
  const DENSITIES = Object.freeze(['comfortable', 'compact']);
  const TEXT_SCALES = Object.freeze([1, 1.1, 1.25]);
  const MOTIONS = Object.freeze(['system', 'reduced']);
  const UNIT_SYSTEMS = Object.freeze(['metric', 'imperial']);
  const STARTUPS = Object.freeze(['library', 'create', 'resume']);
  /* Whether the explanation under a control folds behind the small "i"
     beside its label (the default: on hover) or stands where it was written. */
  const EXPLANATIONS = Object.freeze(['folded', 'always']);
  /* How much of the app to show at once. CartoVox offers forty-five maps,
     nineteen instruments and sixteen Compendium sections, which is the right
     answer for someone studying a planet and the wrong one for someone whose
     world, as a tester put it, "is not actually a planet and so I don't need
     all the bells and whistles". `essentials` hides the specialist surfaces;
     it changes nothing about how a world is simulated or saved, and every
     hidden thing is one click from being back. */
  const SURFACES = Object.freeze(['everything', 'essentials']);
  // What to put first (workspace-focus.js): orders, never hides.
  const FOCI = Object.freeze(['everything', 'novelist', 'gm', 'cartographer', 'worldbuilder']);
  const WORKSPACE_FOCUS_PAIRS = Object.freeze({
    'novelist+gm': 'Novelist + Game master',
    'novelist+cartographer': 'Novelist + Cartographer',
    'novelist+worldbuilder': 'Novelist + Worldbuilder',
    'gm+cartographer': 'Game master + Cartographer',
    'gm+worldbuilder': 'Game master + Worldbuilder',
    'cartographer+worldbuilder': 'Cartographer + Worldbuilder',
  });

  /* Your defaults (M3): where a new vector map setup and a new world's map
     start. Every value is one the dialog that uses it offers (the vector
     map setup in index.html, world/map_appearance.py's looks and shallows),
     and a test compares the lists. Unlike the rest of the record, an
     unknown key here is dropped, not carried: a default is fed straight
     into a dialog, so only a published value may ride. Nothing in world/ or
     studio_routes reads these; a world's own presentation.json stays its own. */
  const VECTOR_SIZES = Object.freeze(['a4', 'a3', 'a2', 'a1', 'a0', 'letter', 'tabloid',
    'poster-24', 'poster-36', 'poster-18x24', 'poster-24x36', 'poster-27x40', 'custom']);
  const MAP_LOOKS = Object.freeze(['natural', 'verdant', 'graphical', 'parchment', 'dusk',
    'tropical', 'ember', 'aurora', 'classic', 'tints', 'tints_fine', 'fantasy', 'paper',
    'illustrated', 'satellite', 'vintage', 'ink_wash', 'minimal', 'night', 'blueprint',
    'woodcut', 'watercolour', 'portolan', 'admiralty']);
  const DEFAULT_GROUPS = Object.freeze({
    vectorMap: Object.freeze({
      style: Object.freeze(['standard', 'wall', 'sea-chart']),
      format: Object.freeze(['svg', 'pdf']),
      land: Object.freeze(['bands', 'biomes', 'flat']),
      size: VECTOR_SIZES,
      colour: Object.freeze(['srgb', 'cmyk']),
      edges: Object.freeze(['margins', 'bleed']),
      pageUnit: Object.freeze(['in', 'mm']),
      seaChartProjection: Object.freeze(['cahill', 'waterman']),
    }),
    mapLook: Object.freeze({
      map_style: MAP_LOOKS,
      shallows: Object.freeze(['glow', 'soft', 'flat', 'ripples']),
    }),
  });
  // A custom sheet's sides, as the setup's own number fields hold them.
  const PAGE_SIDES = Object.freeze(['pageWidth', 'pageHeight']);
  const MAX_PAGE_SIDE = 2000;

  function pageSide(value) {
    if (typeof value !== 'string' && typeof value !== 'number') return '';
    const text = String(value).trim();
    const number = Number(text);
    return text && text.length <= 12 && Number.isFinite(number)
      && number > 0 && number <= MAX_PAGE_SIDE ? text : '';
  }

  function normalizeDefaults(raw) {
    const source = isPlainObject(raw) ? raw : {};
    const result = {};
    Object.entries(DEFAULT_GROUPS).forEach(([group, fields]) => {
      const given = isPlainObject(source[group]) ? source[group] : {};
      const kept = {};
      Object.keys(fields).forEach(key => {
        const value = pick(fields[key], given[key], undefined);
        if (value !== undefined) kept[key] = value;
      });
      // A custom sheet's sides and unit ride only with a custom sheet.
      if (group === 'vectorMap') {
        if (kept.size === 'custom') {
          PAGE_SIDES.forEach(key => {
            const side = pageSide(given[key]);
            if (side) kept[key] = side;
          });
        } else {
          delete kept.pageUnit;
        }
      }
      if (Object.keys(kept).length) result[group] = kept;
    });
    return result;
  }

  /* What is saved, in plain words, for the Your defaults list: one row per
     choice, naming the keys its Forget removes. English here; the surface
     translates each part. */
  const DEFAULT_LABELS = Object.freeze({
    'vectorMap.style': ['Vector map sheet look', {
      standard: 'Standard sheet', wall: 'Wall map for print', 'sea-chart': 'Sea chart for print' }],
    'vectorMap.format': ['Vector map format', { svg: 'SVG, named layers', pdf: 'PDF, one page' }],
    'vectorMap.land': ['Vector map land', {
      bands: 'Elevation bands', biomes: 'Biomes', flat: 'One flat colour' }],
    'vectorMap.size': ['Vector map sheet size', {
      a4: 'A4, 297 mm', a3: 'A3, 420 mm', a2: 'A2, 594 mm', a1: 'A1, 841 mm', a0: 'A0, 1,189 mm',
      letter: 'US Letter, 11 in', tabloid: 'US Tabloid, 17 in', 'poster-24': 'Poster, 24 in',
      'poster-36': 'Poster, 36 in', 'poster-18x24': 'Poster, exactly 18 x 24 in',
      'poster-24x36': 'Poster, exactly 24 x 36 in', 'poster-27x40': 'Poster, exactly 27 x 40 in',
      custom: 'Custom poster size' }],
    'vectorMap.colour': ['Vector map colour', { srgb: 'Screen (sRGB)', cmyk: 'Print (CMYK)' }],
    'vectorMap.edges': ['Vector map page edges', {
      margins: 'White margins', bleed: 'Bleed and crop marks' }],
    'vectorMap.seaChartProjection': ['Sea chart projection', {
      cahill: 'Cahill butterfly', waterman: 'Waterman butterfly' }],
    'mapLook.map_style': ['Map look for new worlds', {
      natural: 'Natural', verdant: 'Verdant', graphical: 'Graphical relief', parchment: 'Parchment',
      dusk: 'Dusk', tropical: 'Tropical', ember: 'Ember', aurora: 'Aurora', classic: 'Classic',
      tints: 'Layer tints', tints_fine: 'Layer tints, fine', fantasy: 'Pastel fantasy',
      paper: 'Old paper', illustrated: 'Illustrated', satellite: 'Satellite',
      vintage: 'Vintage atlas', ink_wash: 'Ink and wash', minimal: 'Modern minimal',
      night: 'Night atlas', blueprint: 'Blueprint', woodcut: 'Woodcut',
      watercolour: 'Watercolour', portolan: 'Portolan vellum', admiralty: 'Admiralty chart' }],
    'mapLook.shallows': ['Shallows for new worlds', {
      glow: 'Shelf glow', soft: 'Soft shallows', flat: 'Flat sea', ripples: 'Ripple lines' }],
  });

  function defaultRows(raw) {
    const saved = normalizeDefaults(raw);
    const rows = [];
    Object.keys(DEFAULT_LABELS).forEach(path => {
      const [group, key] = path.split('.');
      const value = saved[group]?.[key];
      if (value === undefined) return;
      const [label, values] = DEFAULT_LABELS[path];
      const row = { group, keys: [key], label, value: values[value] || String(value) };
      if (path === 'vectorMap.size' && value === 'custom') {
        row.keys = ['size', 'pageUnit', ...PAGE_SIDES];
        const sides = PAGE_SIDES.map(side => saved.vectorMap[side]);
        if (sides.every(Boolean)) {
          row.sheet = { width: sides[0], height: sides[1], unit: saved.vectorMap.pageUnit || 'in' };
        }
      }
      rows.push(row);
    });
    return rows;
  }

  /* Browser chrome follows the selected built-in palette. */
  const THEME_COLORS = Object.freeze({
    'atlas-dark': '#0d0f15',
    'atlas-light': '#f6efdf',
    'cartovox-dark': '#131417',
    'parchment-light': '#f4ece0',
    'abyssal-cartographer': '#061820',
    'ember-forge': '#191511',
    'sage-observatory': '#f0ead8',
  });

  const DEFAULTS = Object.freeze({
    version: SCHEMA_VERSION,
    appearance: Object.freeze({
      // Follows the system's light or dark setting (1.0): a Mac in light
      // mode opens on Atlas Day. With no preference known it resolves
      // to Atlas Dark (resolveTheme).
      theme: 'system',
      language: 'en',
      density: 'comfortable',
      textScale: 1,
      motion: 'system',
      units: 'metric',
      explanations: 'folded',
      ringworldLoop: true,
    }),
    workspace: Object.freeze({
      startup: 'library',
      rememberWorkspaceTabs: true,
      surface: 'everything',
      candidateResultsFolded: false,
      focus: 'everything',
      // The title screen at launch, and its menu's sounds (off until asked for).
      titleScreen: true,
      titleSounds: false,
      // Every sound CartoVox makes: the title screen's and the tabletop's
      // ambience. Off silences them all, whatever each one is set to.
      sounds: true,
      // Settings › Performance (M2b): what editors and the map ask of this
      // computer. None of them changes a world.
      undoDepth: 'standard',
      writingSave: 'typing',
      mapDetail: 'auto',
    }),
    // Your defaults (M3): empty until the author saves one.
    defaults: Object.freeze({}),
  });

  const FIELDS = Object.freeze({
    'appearance.theme': THEMES,
    'appearance.language': LANGUAGES,
    'appearance.density': DENSITIES,
    'appearance.textScale': TEXT_SCALES,
    'appearance.motion': MOTIONS,
    'appearance.units': UNIT_SYSTEMS,
    'appearance.ringworldLoop': [true, false],
    'appearance.explanations': EXPLANATIONS,
    'workspace.startup': STARTUPS,
    'workspace.rememberWorkspaceTabs': Object.freeze([true, false]),
    'workspace.surface': SURFACES,
    'workspace.candidateResultsFolded': Object.freeze([true, false]),
    'workspace.focus': [...FOCI, ...Object.keys(WORKSPACE_FOCUS_PAIRS)],
    'workspace.titleScreen': Object.freeze([true, false]),
    'workspace.titleSounds': Object.freeze([false, true]),
    'workspace.sounds': Object.freeze([true, false]),
    'workspace.undoDepth': Object.freeze(['standard', 'light', 'deep']),
    'workspace.writingSave': Object.freeze(['typing', 'pause', 'minute']),
    'workspace.mapDetail': Object.freeze(['auto', 'original', 'sharpest']),
  });

  function defaults() {
    return {
      version: SCHEMA_VERSION,
      appearance: Object.assign({}, DEFAULTS.appearance),
      workspace: { ...DEFAULTS.workspace, customise: customiseModel?.normalise() || {} },
      defaults: {},
    };
  }

  function isPlainObject(value) {
    return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
  }

  /* A value is taken only if it is one of the values we published. Numbers get
     a tolerance because JSON round-trips 1.1 exactly but an author-edited file
     may carry 1.10000001, and rejecting that would be pedantry rather than
     safety. */
  function pick(allowed, value, fallback) {
    for (let index = 0; index < allowed.length; index += 1) {
      const candidate = allowed[index];
      if (candidate === value) return candidate;
      if (typeof candidate === 'number' && typeof value === 'number'
          && Number.isFinite(value) && Math.abs(candidate - value) < 1e-6) {
        return candidate;
      }
    }
    return fallback;
  }

  /* Unknown keys are carried through rather than dropped: a record written by
     a newer CartoVox must survive being opened by an older one. Known keys are
     replaced by their normalised value; the section objects themselves are
     rebuilt so a caller cannot hold a reference into our state. */
  function normalizeSection(name, raw, fallback) {
    const source = isPlainObject(raw) ? raw : {};
    const result = Object.assign({}, source);
    Object.keys(fallback).forEach(key => {
      const allowed = FIELDS[`${name}.${key}`];
      result[key] = allowed
        ? pick(allowed, source[key], fallback[key])
        : (Object.prototype.hasOwnProperty.call(source, key)
          ? source[key] : fallback[key]);
    });
    return result;
  }

  function normalize(raw) {
    const source = isPlainObject(raw) ? raw : {};
    const result = Object.assign({}, source);
    result.version = SCHEMA_VERSION;
    result.appearance = normalizeSection(
      'appearance', source.appearance, DEFAULTS.appearance);
    result.workspace = normalizeSection(
      'workspace', source.workspace, DEFAULTS.workspace);
    result.workspace.customise = customiseModel?.normalise(result.workspace.customise) || {};
    result.defaults = normalizeDefaults(source.defaults);
    // The desktop updater owns this preference. Drop the previous browser key.
    delete result.updates;
    return result;
  }

  /* `storage` is injected rather than reached for, so the failure modes are
     testable and a missing store is the same code path as a throwing one. */
  function read(storage) {
    try {
      const raw = storage && storage.getItem(STORAGE_KEY);
      if (!raw) return defaults();
      return normalize(JSON.parse(raw));
    } catch (_error) {
      return defaults();
    }
  }

  function write(storage, preferences) {
    const normalized = normalize(preferences);
    try {
      if (storage) storage.setItem(STORAGE_KEY, JSON.stringify(normalized));
    } catch (_error) {
      /* Private browsing or a full quota. The choice still applies to this
         session; it simply will not outlive it. */
    }
    return normalized;
  }

  function clear(storage) {
    try {
      if (storage) storage.removeItem(STORAGE_KEY);
    } catch (_error) { /* as above */ }
    return defaults();
  }

  /* `system` is stored, never the value it currently resolves to — otherwise
     following the system would silently become a fixed choice the first time
     it was read. */
  function resolveTheme(theme, prefersDark) {
    if (theme === 'system') {
      return prefersDark === false ? 'atlas-light' : 'atlas-dark';
    }
    return pick(THEMES, theme, 'atlas-dark');
  }

  function resolveMotion(motion, prefersReducedMotion) {
    // A saved "reduced" always wins. Following the system can only ever add a
    // reduction, never override one the operating system asked for.
    return motion === 'reduced' || prefersReducedMotion === true
      ? 'reduced' : 'full';
  }

  function colorScheme(resolvedTheme) {
    return LIGHT_THEMES.includes(resolvedTheme) ? 'light' : 'dark';
  }

  function themeColor(resolvedTheme) {
    return THEME_COLORS[resolvedTheme] || THEME_COLORS['atlas-dark'];
  }

  /* --- custom themes -----------------------------------------------------
     A custom theme is data, never a stylesheet. Nothing an author imports may
     become a CSS declaration, a selector, a URL, a font, or a string the
     browser will execute: every value is parsed as a colour and applied with
     `setProperty` on the root element, so the worst a hostile file can do is
     fail validation.

     The whitelist below is deliberately shorter than the built-in token set.
     Map scrims are absent because section 7.3 keeps them fixed in every theme,
     and geometry, type and elevation are absent because a theme that could
     move them could hide a control rather than recolour it. */
  const CUSTOM_THEME_KEY = 'cartovox.customThemes.v1';
  const CUSTOM_THEME_SCHEMA = 1;
  const MAX_CUSTOM_THEMES = 12;
  const MAX_THEME_BYTES = 64 * 1024;
  const MAX_NAME_LENGTH = 48;

  /* Colour maths for the in-app picker: hex <-> HSL, so a slider can
     turn without the native colour dialog, which the desktop shell does
     not always open. */
  function hexToHsl(hex) {
    const match = /^#([0-9a-f]{6})$/i.exec(String(hex || '').trim());
    if (!match) return null;
    const value = parseInt(match[1], 16);
    const r = ((value >> 16) & 255) / 255;
    const g = ((value >> 8) & 255) / 255;
    const b = (value & 255) / 255;
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    const l = (max + min) / 2;
    if (max === min) return { h: 0, s: 0, l: Math.round(l * 100) };
    const d = max - min;
    const sat = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    let h;
    if (max === r) h = (g - b) / d + (g < b ? 6 : 0);
    else if (max === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    return { h: Math.round(h * 60) % 360, s: Math.round(sat * 100), l: Math.round(l * 100) };
  }

  function hslToHex(h, s, l) {
    const hue = ((Number(h) % 360) + 360) % 360;
    const sat = Math.max(0, Math.min(100, Number(s))) / 100;
    const light = Math.max(0, Math.min(100, Number(l))) / 100;
    const c = (1 - Math.abs(2 * light - 1)) * sat;
    const x = c * (1 - Math.abs(((hue / 60) % 2) - 1));
    const m = light - c / 2;
    const sector = Math.floor(hue / 60);
    const [r, g, b] = [[c, x, 0], [x, c, 0], [0, c, x], [0, x, c], [x, 0, c], [c, 0, x]][sector] || [0, 0, 0];
    const channel = v => Math.round((v + m) * 255).toString(16).padStart(2, '0');
    return `#${channel(r)}${channel(g)}${channel(b)}`;
  }

  //: The picker's preset chips: a neutral ramp and a hue wheel, enough to
  //: start from before the sliders refine one.
  const PICKER_PRESETS = Object.freeze([
    '#0b0d10', '#16181c', '#24272d', '#3a3f48', '#6b7280', '#9299a6', '#c4c9d2', '#eceef2', '#ffffff',
    ...Array.from({ length: 12 }, (_, i) => hslToHex(i * 30, 62, 58)),
  ]);

  const CUSTOM_THEME_TOKENS = Object.freeze([
    '--bg', '--bg-sunken', '--bg-raised', '--bg-panel', '--bg-hover',
    '--bg-active', '--ink', '--ink-2', '--ink-3', '--ink-inverse',
    '--accent', '--accent-hi', '--danger', '--warning', '--info', '--ok',
    '--focus-ring',
  ]);

  //: Pairs that must clear AA, and the plain sentence to show when they do not.
  const CRITICAL_PAIRS = Object.freeze([
    ['--ink', '--bg', 'Body text on the app background'],
    ['--ink', '--bg-panel', 'Body text on panels'],
    ['--ink-2', '--bg-panel', 'Secondary text on panels'],
    ['--ink-3', '--bg-active', 'Muted text on the lightest surface'],
    ['--accent', '--bg', 'Accent text on the app background'],
    ['--ink-inverse', '--accent', 'Text on a primary button'],
    ['--danger', '--bg-panel', 'Error text on panels'],
    ['--ok', '--bg-panel', 'Success text on panels'],
  ]);
  const FOCUS_PAIRS = Object.freeze([
    ['--focus-ring', '--bg', 'Focus ring on the app background'],
    ['--focus-ring', '--bg-panel', 'Focus ring on panels'],
  ]);

  /* Six- or eight-digit hex, and nothing else. `url(`, `var(`, `expression(`,
     a gradient, a selector, a property name and a script string are all simply
     not this shape, so they are rejected by the same rule rather than by a
     blocklist that has to anticipate them. */
  const HEX_COLOUR = /^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/;

  function parseHex(value) {
    if (typeof value !== 'string' || !HEX_COLOUR.test(value.trim())) return null;
    const hex = value.trim().slice(1);
    return {
      value: `#${hex.toLowerCase()}`,
      rgb: [0, 2, 4].map(index => parseInt(hex.slice(index, index + 2), 16)),
      alpha: hex.length === 8 ? parseInt(hex.slice(6, 8), 16) / 255 : 1,
    };
  }

  function relativeLuminance(rgb) {
    const channel = component => {
      const scaled = component / 255;
      return scaled <= 0.04045
        ? scaled / 12.92 : ((scaled + 0.055) / 1.055) ** 2.4;
    };
    const [red, green, blue] = rgb.map(channel);
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
  }

  function contrastRatio(first, second) {
    const a = relativeLuminance(first);
    const b = relativeLuminance(second);
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  }

  function cleanThemeName(value) {
    // Plain text, bounded, and never inserted as markup anywhere.
    return String(value == null ? '' : value)
      .replace(/[\x00-\x1f\x7f]/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, MAX_NAME_LENGTH);
  }

  function newThemeId(existing) {
    const taken = new Set((existing || []).map(theme => theme.id));
    let index = 1;
    while (taken.has(`custom-${index}`)) index += 1;
    return `custom-${index}`;
  }

  // A theme check's lines in the reader's language (web/interface-language.js);
  // English, with its values filled, under Node and before a catalogue loads.
  const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* Validate an incoming theme. Returns the theme it is safe to keep, the
     problems that block saving, and the notes worth showing anyway. Never
     throws: a hostile file is an input, not an exception. */
  function validateTheme(raw, options) {
    const settings = options || {};
    const existing = settings.existing || [];
    const problems = [];
    const notes = [];

    if (typeof raw === 'string' && raw.length > MAX_THEME_BYTES) {
      return { theme: null, problems: [uiText('That file is larger than the {size} KB a theme may be.',
        { size: Math.round(MAX_THEME_BYTES / 1024) })], notes };
    }
    let source = raw;
    if (typeof raw === 'string') {
      try { source = JSON.parse(raw); }
      catch (_error) {
        return { theme: null, problems: [uiText('That file is not valid JSON.')], notes };
      }
    }
    if (!isPlainObject(source)) {
      return { theme: null, problems: [uiText('A theme must be a JSON object.')], notes };
    }
    if (existing.length >= MAX_CUSTOM_THEMES && !settings.replacing) {
      problems.push(uiText('You already have {count} custom themes. Delete one before adding another.',
        { count: MAX_CUSTOM_THEMES }));
    }

    const base = source.base === 'light' ? 'light' : 'dark';
    const name = cleanThemeName(source.name) || 'Untitled theme';
    const tokens = {};
    const rawTokens = isPlainObject(source.tokens) ? source.tokens : {};

    Object.keys(rawTokens).forEach(key => {
      if (!CUSTOM_THEME_TOKENS.includes(key)) {
        // Ignored rather than rejected, and said out loud rather than silently.
        notes.push(uiText('{name} is not a theme colour CartoVox knows, so it was ignored.',
          { name: cleanThemeName(key) || uiText('An unnamed entry') }));
        return;
      }
      const parsed = parseHex(rawTokens[key]);
      if (!parsed) {
        problems.push(uiText('{key} is not a six- or eight-digit hex colour.', { key }));
        return;
      }
      tokens[key] = parsed.value;
    });

    const inherited = settings.baseTokens || {};
    const resolved = {};
    CUSTOM_THEME_TOKENS.forEach(key => {
      const value = tokens[key] || inherited[key];
      if (value) resolved[key] = value;
      else if (!tokens[key]) {
        notes.push(uiText('{key} was not given, so the {theme} value is used.',
          { key, theme: uiText(base === 'light' ? 'Delta Light' : 'Delta Dark') }));
      }
    });

    // Contrast is computed, not trusted. A theme that cannot be read is not a
    // theme, so critical pairs block saving; focus is a warning.
    const failures = [];
    CRITICAL_PAIRS.forEach(([ink, paper, description]) => {
      const a = parseHex(resolved[ink]);
      const b = parseHex(resolved[paper]);
      if (!a || !b) return;
      const ratio = contrastRatio(a.rgb, b.rgb);
      if (ratio < 4.5) {
        failures.push(uiText('{pair} is {ratio}:1. It needs 4.5:1.', { pair: uiText(description), ratio: decimalText(ratio.toFixed(2)) }));
      }
    });
    FOCUS_PAIRS.forEach(([ring, paper, description]) => {
      const a = parseHex(resolved[ring]);
      const b = parseHex(resolved[paper]);
      if (!a || !b) return;
      const ratio = contrastRatio(a.rgb, b.rgb);
      if (ratio < 3) {
        notes.push(uiText('{pair} is {ratio}:1, below the 3:1 a focus indicator needs to be visible.',
          { pair: uiText(description), ratio: decimalText(ratio.toFixed(2)) }));
      }
    });
    problems.push(...failures);

    // An imported id is never trusted: it is normalised, and replaced outright
    // if it would collide with a theme already saved.
    const wanted = typeof source.id === 'string'
      ? source.id.replace(/[^a-z0-9-]/gi, '').slice(0, 40) : '';
    const collides = existing.some(theme => theme.id === wanted);
    const id = (!wanted || collides) && !settings.replacing
      ? newThemeId(existing) : (wanted || newThemeId(existing));
    // Say this only when the id was actually changed. Re-opening your own
    // saved theme collides with itself, and reporting that as an overwrite
    // averted would be a warning about nothing.
    if (wanted && id !== wanted) {
      notes.push(uiText('A theme with that id already existed, so this one was given a new id. Nothing was overwritten.'));
    }

    return {
      theme: problems.length ? null : {
        schemaVersion: CUSTOM_THEME_SCHEMA,
        id,
        name,
        base,
        tokens: resolved,
      },
      problems,
      notes,
    };
  }

  /* What to hand to `setProperty`. Returns pairs, never a CSS string, so there
     is no point at which a value could become a declaration. */
  function themeProperties(theme) {
    if (!theme || !isPlainObject(theme.tokens)) return [];
    return CUSTOM_THEME_TOKENS
      .filter(key => parseHex(theme.tokens[key]))
      .map(key => [key, parseHex(theme.tokens[key]).value]);
  }

  function readCustomThemes(storage) {
    try {
      const saved = JSON.parse(storage && storage.getItem(CUSTOM_THEME_KEY) || '[]');
      if (!Array.isArray(saved)) return [];
      return saved
        .map(entry => validateTheme(entry, { replacing: true }).theme)
        .filter(Boolean)
        .slice(0, MAX_CUSTOM_THEMES);
    } catch (_error) { return []; }
  }

  function writeCustomThemes(storage, themes) {
    const safe = (themes || []).slice(0, MAX_CUSTOM_THEMES);
    try {
      if (storage) storage.setItem(CUSTOM_THEME_KEY, JSON.stringify(safe));
    } catch (_error) { /* as with every other preference */ }
    return safe;
  }

  /* The single description of what the document root should say, shared by the
     first-paint bootstrap and the full controller so they cannot disagree. */
  function rootAttributes(preferences, system) {
    const prefs = normalize(preferences);
    const hints = system || {};
    const resolved = resolveTheme(prefs.appearance.theme, hints.prefersDark);
    return {
      'data-app-theme': resolved,
      'data-theme-choice': prefs.appearance.theme,
      'data-ui-density': prefs.appearance.density,
      'data-text-scale': String(prefs.appearance.textScale),
      'data-motion': resolveMotion(
        prefs.appearance.motion, hints.prefersReducedMotion),
      'data-unit-system': prefs.appearance.units,
      'data-explanations': prefs.appearance.explanations,
    };
  }

  // --- browser wiring -----------------------------------------------------
  // Everything above runs under Node. Everything below needs a document.

  const GENERATION_BINDINGS = {
    /* A `name:` spec addresses a radio group rather than one element, so a
       three-way choice can be mirrored by a single select here. */
    'gen-tier': 'name:header-tier',
    'gen-atlas': 'header-atlas',
    'gen-atlas-world': 'header-atlas-world',
    'gen-atlas-world-format': 'header-atlas-world-format',
    'gen-atlas-continents': 'header-atlas-continents',
    'gen-atlas-regions': 'header-atlas-regions',
    'gen-atlas-label-output': 'header-atlas-label-output',
    'gen-map-projection': 'header-map-projection',
  };

  /* A binding target is either one element by id, or a radio group named
     after `name:`. Both answer the same three questions, so the rest of the
     settings code never has to know which kind it is looking at. */
  function boundSource(doc, spec) {
    if (!spec.startsWith('name:')) return doc.getElementById(spec) || null;
    const group = spec.slice(5);
    const radios = Array.from(
      doc.querySelectorAll?.(`input[name="${group}"]`) || []);
    if (!radios.length) return null;
    return {
      radios,
      get value() {
        return radios.find(radio => radio.checked)?.value || '';
      },
      set value(next) {
        radios.forEach(radio => { radio.checked = radio.value === next; });
      },
      dispatchEvent(event) {
        const chosen = radios.find(radio => radio.checked) || radios[0];
        chosen.dispatchEvent(event);
      },
    };
  }

  const GENERATION_DEFAULTS = {
    'gen-tier': ['full', 'Simulation detail'],
    'gen-atlas': [true, 'Illustrated atlas'],
    'gen-atlas-world': [true, 'World plate'],
    'gen-atlas-continents': [true, 'Continent plates'],
    'gen-atlas-regions': [true, 'Region plates'],
    'gen-atlas-label-output': ['both', 'Atlas lettering'],
    'gen-atlas-world-format': ['projected', 'World atlas formats'],
    'gen-map-projection': ['equal-earth', 'Map projection'],
  };

  function profileCreation(doc, raw, defaults = false) {
    const result = {};
    for (const [key, spec] of Object.entries(GENERATION_BINDINGS)) {
      const control = boundSource(doc, spec);
      if (!control) continue;
      const boolean = control.type === 'checkbox';
      let value;
      if (raw) value = Object.prototype.hasOwnProperty.call(raw, key) ? raw[key] : undefined;
      else if (defaults) value = GENERATION_DEFAULTS[key][0];
      else if (boolean) value = control.checked;
      else value = control.value;
      const valid = boolean ? typeof value === 'boolean'
        : [...(control.radios || control.options || [])].some(option => option.value === value);
      if (valid) result[key] = value;
    }
    return result;
  }

  function install(context) {
    const doc = context && context.document;
    const win = context;
    if (!doc || !win) return null;
    const storage = (() => {
      try { return win.localStorage; } catch (_error) { return null; }
    })();

    let current = read(storage);
    const queries = {};
    const query = name => {
      if (!(name in queries)) {
        queries[name] = typeof win.matchMedia === 'function'
          ? win.matchMedia(name) : null;
      }
      return queries[name];
    };
    const systemHints = () => ({
      prefersDark: query('(prefers-color-scheme: light)')
        ? !query('(prefers-color-scheme: light)').matches : undefined,
      prefersReducedMotion: query('(prefers-reduced-motion: reduce)')
        ? query('(prefers-reduced-motion: reduce)').matches : undefined,
    });

    function apply() {
      const attributes = rootAttributes(current, systemHints());
      Object.keys(attributes).forEach(name => {
        doc.documentElement.setAttribute(name, attributes[name]);
      });
      const resolved = attributes['data-app-theme'];
      doc.documentElement.style.colorScheme = colorScheme(resolved);
      const meta = doc.querySelector('meta[name="theme-color"]');
      if (meta) meta.setAttribute('content', themeColor(resolved));
      return attributes;
    }

    function announce(attributes, resetAll = false) {
      try {
        win.dispatchEvent(new win.CustomEvent(CHANGE_EVENT, {
          detail: { preferences: normalize(current), root: attributes, resetAll },
        }));
      } catch (_error) { /* CustomEvent is unavailable in no browser we ship */ }
    }

    // Only listen while the saved preference actually follows the system.
    // A fixed choice must not be re-resolved when the operating system flips.
    const watch = (name, follows) => {
      const media = query(name);
      if (!media || typeof media.addEventListener !== 'function') return;
      media.addEventListener('change', () => {
        if (!follows()) return;
        announce(apply());
      });
    };
    watch('(prefers-color-scheme: light)',
      () => current.appearance.theme === 'system');
    watch('(prefers-reduced-motion: reduce)',
      () => current.appearance.motion === 'system');

    /* A smooth scroll asked for in script is motion the stylesheet's
       reduced-motion rule cannot reach: with motion reduced it jumps to
       where it was going instead of gliding there. */
    const calm = options => (options && typeof options === 'object' && options.behavior === 'smooth'
      && doc.documentElement.getAttribute('data-motion') === 'reduced'
      ? { ...options, behavior: 'auto' } : options);
    const elementProto = win.Element && win.Element.prototype;
    [[elementProto, 'scrollIntoView'], [elementProto, 'scrollBy'], [elementProto, 'scrollTo'],
      [win, 'scrollBy'], [win, 'scrollTo']].forEach(([owner, name]) => {
      const original = owner && owner[name];
      if (typeof original !== 'function' || original.cartovoxCalm) return;
      const calmed = function calmedScroll(...args) {
        if (args.length === 1) args[0] = calm(args[0]);
        return original.apply(this, args);
      };
      calmed.cartovoxCalm = true;
      owner[name] = calmed;
    });

    /* Keys the "reset all app settings" action clears. This is the first table
       in section 4.4 of the plan, and `tests/test_app_settings.py` asserts it
       against the set of keys the client actually persists — a key added later
       and left unclassified fails that test rather than quietly surviving a
       reset the author was told would restore defaults.

       What is absent matters more: pending sculpt edits, named recipes,
       the open world and player-safe presentation state are authored work
       or live state, and a preference reset must not touch them.

       Create's remembered inputs go too, by the owner's choice: the list
       Start a new brief clears (app-create-settings.js CREATE_STORAGE_KEYS). */
    const RESET_KEYS = [
      STORAGE_KEY,
      CUSTOM_THEME_KEY,
      'cartovox.layoutPreferences.v1',
      'cartovox.collapsedPanels.v1',
      'cartovox.campaignDesk.v1',
      'cartovox.workspaceTabs.v1',
      'cartovox.worldPanelCollapsed',
      'cartovox.mapClassesCollapsed',
      'cartovox.mapDiscovery.v1',
      'cartovox.mapTaskChoice.v1',
      'cartovox.vectorMapChoices.v1',
      'cartovox.largeMapChoices.v1',
      'cartovox.cityExportChoices.v1',
      'cartovox.cityLight.v1',
      'cartovox.polyhedralMapChoices.v1',
      'cartovox.hexcrawlChoices.v1',
      'cartovox.worldPlanetVisible',
      'cartovox.worldPlanetFolded',
      'cartovox.sculptFolded',
      'cartovox.advancedGroup.v1',
      'cartovox.generationOptions',
      'cartovox.creationChecklist',
      'cartovox.createRoute',
      'cartovox.capabilityTourDismissed.v1',
      'cartovox.untriedTools.v1',
      'cartovox.tourSeenVersion.v1',
      'cartovox.toolsShownOffered.v1',
      'cartovox.focusTourOffered.v1',
      'cartovox.whatsNewSeen.v1',
      'cartovox.titleTipsOpen.v1',
      'cartovox.tutorialProgress.v1',
      'cartovox.commandRecent.v1',
      'cartovox.libraryView.v1',
      'cartovox.mapKeys.v1',
      'cartovox.manuscriptSide.v1',
      'cartovox.manuscriptZoom.v1',
      'cartovox.manuscriptScreenFont.v1',
      'cartovox.manuscriptLenses.v1',
      'cartovox.manuscriptDim.v1',
      'cartovox.manuscriptReadAloud.v1',
      'cartovox.manuscriptSuggestName.v1',
      'cartovox.mapMinimap',
      'cartovox.mapNames',
      'cartovox.mapNames.heights',
      'cartovox.mapNames.regions',
      'cartovox.mapSharpen',
      'cartovox.mapGrid',
      'cartovox.sceneEditor.v1',
      'cartovox.continentGrid',
      'cartovox.satellite.clouds',
      'cartovox.sculptChangeHeat',
      'cartovox.mapToolbar',
      'cartovox.mapPanels',
      'cartovox.cityInspectorOpen',
      'cartovox.desktopWelcomeVersion',
      'cartovox.localDiagnosticsEnabled.v1',
      'cartovox.localDiagnostics.v1',
      'fantasymap.worldBrief',
      'fantasymap.worldBriefTouched',
      'cartovox.nationBrief',
      'fantasymap.planetProfile',
      'cartovox.settingsDraft.v1',
      'cartovox.tectonicIntent',
      'cartovox.tectonicIntentDraft',
      'fantasymap.candidateWorkspace',
      'cartovox.worldCanvasDraft',
      'cartovox.regionChoices.v1',
      'cartovox.customBiomes.v1',
    ];

    const controller = {
      get() { return normalize(current); },
      readProfileCreation: () => profileCreation(doc),
      defaultProfileCreation: () => profileCreation(doc, null, true),
      normaliseProfileCreation: raw => profileCreation(doc, isPlainObject(raw) ? raw : {}),
      applyProfileCreation(raw) {
        for (const [key, value] of Object.entries(profileCreation(doc, raw))) {
          const control = boundSource(doc, GENERATION_BINDINGS[key]);
          if (control.type === 'checkbox') control.checked = value;
          else control.value = value;
          control.dispatchEvent(new win.Event('change', { bubbles: true }));
        }
      },
      RESET_KEYS,
      set(changes) {
        const next = normalize(current);
        // An explicit built-in choice replaces the colour editor's preview.
        if (isPlainObject(changes?.appearance) && 'theme' in changes.appearance) {
          CUSTOM_THEME_TOKENS.forEach(key => doc.documentElement.style.removeProperty(key));
        }
        if (isPlainObject(changes)) {
          Object.keys(changes).forEach(section => {
            if (!isPlainObject(changes[section])) return;
            next[section] = Object.assign({}, next[section], changes[section]);
          });
        }
        current = write(storage, next);
        announce(apply());
        return controller.get();
      },
      reset() {
        current = clear(storage);
        announce(apply());
        return controller.get();
      },
      /* A settings section is not a record section: Accessibility shows text
         size and motion, which live under `appearance` beside theme and
         density. Reset therefore names the fields it owns rather than assuming
         the two shapes line up — an assumption that would have made "Restore
         accessibility defaults" a button that did nothing. */
      resetSection(name) {
        const OWNS = {
          appearance: { appearance: ['theme', 'density', 'units', 'language', 'ringworldLoop'] },
          accessibility: { appearance: ['textScale', 'motion'] },
          workspace: { workspace: ['startup', 'rememberWorkspaceTabs',
                                   'surface', 'candidateResultsFolded', 'focus', 'titleScreen', 'titleSounds', 'sounds'] },
          performance: { workspace: ['undoDepth', 'writingSave', 'mapDetail'] },
          // Your defaults (M3). Create's own record is reset by the surface,
          // through the controls Create owns.
          defaults: { defaults: Object.keys(DEFAULT_GROUPS) },
        };
        const owned = OWNS[name];
        if (!owned) return controller.get();
        const next = normalize(current);
        Object.entries(owned).forEach(([section, fields]) => {
          fields.forEach(field => {
            if (DEFAULTS[section][field] === undefined) delete next[section][field];
            else next[section][field] = DEFAULTS[section][field];
          });
        });
        current = write(storage, next);
        announce(apply());
        return controller.get();
      },
      resetAll() {
        RESET_KEYS.forEach(key => {
          try { if (storage) storage.removeItem(key); }
          catch (_error) { /* a reset that cannot persist still applies now */ }
        });
        current = defaults();
        announce(apply(), true);
        return controller.get();
      },
      resolvedTheme() {
        return resolveTheme(current.appearance.theme, systemHints().prefersDark);
      },
      apply,
    };
    apply();
    return controller;
  }

  /* --- the settings surface ----------------------------------------------
     Kept here rather than in dashboard-shell.js: this dialog is the only
     consumer of the preference controller, and the shell already carries the
     layout drawer. */
  // Preferences are installed during startup; only the sizeable dialog waits.
  // The host owns one request and one surface, including after a failed fetch.
  function mountLazySurface(context, controller) {
    const doc = context.document;
    const host = doc.getElementById('app-settings-host');
    if (!host) return null;
    if (host.settingsSurface) return host.settingsSurface;
    let surface = null, pending = null, intent = 0;
    const launchers = () => Array.from(doc.querySelectorAll('[data-app-settings-launcher]'));
    const t = (key, values = {}) => context.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const report = message => {
      host.setAttribute('role', 'status');
      host.setAttribute('aria-live', 'polite');
      host.textContent = message;
    };
    function ensure() {
      if (surface) return Promise.resolve(surface);
      if (pending) return pending;
      host.setAttribute('aria-busy', 'true');
      pending = Promise.resolve().then(() => context.fetch(host.dataset.settingsFragment,
        { credentials: 'same-origin' })).then(response => {
        if (!response.ok) throw new Error('Settings fragment unavailable');
        return response.text();
      }).then(markup => {
        const template = doc.createElement('template');
        template.innerHTML = markup;
        if (!template.content.querySelector('#app-settings') ||
            !template.content.querySelector('#app-settings-backdrop')) {
          throw new Error('Settings fragment incomplete');
        }
        host.replaceChildren(template.content);
        // Native support owns these buttons and may already have bridge details.
        if (context.CustomEvent) context.dispatchEvent?.(new context.CustomEvent('atlas:settings-mounted'));
        host.removeAttribute('role');
        host.removeAttribute('aria-live');
        surface = mountSurface(context, controller, true);
        if (!surface) throw new Error('Settings could not initialize');
        return surface;
      }).catch(error => {
        if (!surface) report(t('App settings could not load. Open settings again to retry.'));
        return null;
      }).finally(() => {
        pending = null;
        host.removeAttribute('aria-busy');
      });
      return pending;
    }
    const proxy = {
      open(section, source) {
        if (doc.body.classList.contains('campaign-player-presenting')) return Promise.resolve(null);
        const request = ++intent;
        const launcher = source || doc.activeElement;
        return ensure().then(ready => {
          if (ready && request === intent && !doc.body.classList.contains('campaign-player-presenting')) {
            ready.open(section, launcher);
          }
          return ready;
        });
      },
      close() { ++intent; surface?.close(); },
      isOpen() { return surface?.isOpen() || false; },
      showSection(section) { return surface ? surface.showSection(section) : proxy.open(section); },
      refreshAppInfo() { return surface?.refreshAppInfo(); },
    };
    host.settingsSurface = proxy;
    launchers().forEach(launcher => launcher.addEventListener('click', () => {
      if (proxy.isOpen()) proxy.close(); else proxy.open(null, launcher);
    }));
    doc.addEventListener('keydown', event => {
      if ((event.metaKey || event.ctrlKey) && event.key === ',') {
        event.preventDefault();
        if (proxy.isOpen() || pending) proxy.close(); else proxy.open();
      } else if (event.key === 'Escape' && pending) {
        event.preventDefault(); proxy.close();
      }
    });
    doc.addEventListener('click', event => {
      const jump = event.target.closest('[data-open-app-settings-section]');
      if (!jump) return;
      event.preventDefault(); proxy.open(jump.dataset.openAppSettingsSection, jump);
    });
    return proxy;
  }

  function mountSurface(context, controller, lazyManaged = false) {
    const doc = context && context.document;
    const dialog = doc && doc.getElementById('app-settings');
    if (!doc || !controller) return null;
    if (!lazyManaged && doc.getElementById('app-settings-host')?.settingsSurface) {
      return doc.getElementById('app-settings-host').settingsSurface;
    }
    if (dialog?.settingsSurface) return dialog.settingsSurface;
    if (!dialog) return mountLazySurface(context, controller);
    const backdrop = doc.getElementById('app-settings-backdrop');
    const status = doc.getElementById('app-settings-status');
    // `install()` has its own handle; this one is the surface's, resolved the
    // same guarded way so a blocked store is a missing store, not a throw.
    const storage = (() => {
      try { return context.localStorage; } catch (_error) { return null; }
    })();
    let lastLauncher = null;
    const releaseNotes = context.AtlasReleaseNotes?.mount(context);

    const launchers = () =>
      Array.from(doc.querySelectorAll('[data-app-settings-launcher]'));
    const focusable = () => Array.from(dialog.querySelectorAll(
      'button, input, select, textarea, a[href], [tabindex]:not([tabindex="-1"])'
    )).filter(node => !node.disabled && node.getClientRects().length);

    function say(message) {
      if (status) status.textContent = message;
    }
    // A message in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => context.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* Generation defaults are not copied here. They live in the Create header
       controls, with `cartovox.generationOptions` as their mirror, and this
       section drives those same elements — so there is exactly one owner and
       the Create popover updates as a consequence rather than as a second
       write. `GENERATION_BINDINGS` maps a settings input to the control it
       stands in for. */
    function syncGenerationControls() {
      Object.entries(GENERATION_BINDINGS).forEach(([name, spec]) => {
        const here = dialog.querySelector(`[name="${name}"]`);
        const source = boundSource(doc, spec);
        if (!here) return;
        if (!source) { here.disabled = true; return; }
        if (source.type === 'checkbox') here.checked = source.checked;
        else here.value = source.value;
      });
      const cost = doc.getElementById('settings-generation-cost');
      const atlas = doc.getElementById('header-atlas');
      if (cost) {
        cost.textContent = atlas && atlas.checked
          ? t('The atlas is the slowest stage: often 20+ minutes.')
          : t('Plates can be added later without re-simulating.');
      }
    }

    /* Move one of Create's controls the way the author would, so Create's
       own change handler saves its record (cartovox.generationOptions). */
    function setGenerationControl(name, value) {
      const source = boundSource(doc, GENERATION_BINDINGS[name] || '');
      if (!source) return;
      const changed = source.type === 'checkbox'
        ? source.checked !== value : source.value !== value;
      if (!changed) return;
      if (source.type === 'checkbox') source.checked = value;
      else source.value = value;
      source.dispatchEvent(new context.Event('change', { bubbles: true }));
    }

    /* Your defaults (M3): Create's choices that differ from its own, then
       the saved vector map and map look defaults, each with a Forget. */
    function yourDefaultRows() {
      const rows = [];
      Object.entries(GENERATION_DEFAULTS).forEach(([name, [builtIn, label]]) => {
        const here = dialog.querySelector(`[name="${name}"]`);
        const source = boundSource(doc, GENERATION_BINDINGS[name]);
        if (!here || !source) return;
        const value = source.type === 'checkbox' ? source.checked : source.value;
        if (value === builtIn || value === '') return;
        const shown = typeof value === 'boolean' ? t(value ? 'On' : 'Off')
          : here.selectedOptions?.[0]?.textContent?.trim() || value;
        rows.push({ forget: `create:${name}`, label: t(label), value: shown });
      });
      defaultRows(controller.get().defaults).forEach(row => {
        const sheet = row.sheet ? t('{width} x {height} {unit}', { width: row.sheet.width,
          height: row.sheet.height, unit: row.sheet.unit === 'mm' ? t('mm') : t('in|length') }) : '';
        rows.push({ forget: `${row.group}:${row.keys.join(',')}`, label: t(row.label),
          value: sheet ? `${t(row.value)}, ${sheet}` : t(row.value) });
      });
      return rows;
    }

    function renderYourDefaults() {
      const list = doc.getElementById('settings-your-defaults-list');
      if (!list) return;
      const rows = yourDefaultRows();
      list.replaceChildren(...rows.map(row => {
        const item = doc.createElement('li');
        const text = doc.createElement('span');
        text.textContent = t('{label}: {value}', { label: row.label, value: row.value });
        const forget = doc.createElement('button');
        forget.type = 'button';
        forget.className = 'text-btn';
        forget.dataset.forgetDefault = row.forget;
        forget.textContent = t('Forget');
        forget.setAttribute('aria-label', t('Forget {choice}', { choice: row.label }));
        item.append(text, forget);
        return item;
      }));
      const empty = doc.getElementById('settings-your-defaults-empty');
      if (empty) empty.hidden = rows.length > 0;
    }

    function forgetDefault(spec) {
      const [group, keys] = String(spec || '').split(':');
      if (group === 'create') {
        const builtIn = GENERATION_DEFAULTS[keys]?.[0];
        if (builtIn !== undefined) setGenerationControl(keys, builtIn);
        syncGenerationControls();
      } else if (DEFAULT_GROUPS[group]) {
        const saved = Object.assign({}, controller.get().defaults[group]);
        keys.split(',').forEach(key => { delete saved[key]; });
        controller.set({ defaults: { [group]: saved } });
      }
      renderYourDefaults();
    }

    // Restore defaults on the block: the saved defaults, and Create's
    // listed choices back to Create's own.
    function restoreYourDefaults() {
      controller.resetSection('defaults');
      Object.entries(GENERATION_DEFAULTS).forEach(([name, [builtIn]]) => {
        setGenerationControl(name, builtIn);
      });
      syncGenerationControls();
      renderYourDefaults();
    }

    /* About: what is running, and where it came from.
       `get_app_info()` is a native bridge method, so in an ordinary browser it
       does not exist. Version is not a native capability though — it is just a
       constant — so `/api/app-info` supplies it and only the genuinely native
       facts degrade. */
    let appInfo = null;

    /* The installed shell announces its own details once the native bridge has
       answered; until then, and always in a browser, the version comes from
       the server route. */
    let nativeInfo = doc.getElementById('app-settings-host')?.settingsDesktopInfo || null;
    context.addEventListener?.('atlas:desktop-info', event => {
      nativeInfo = event.detail || null;
      loadAppInfo();
    });

    async function loadAppInfo() {
      const native = nativeInfo;
      if (native && native.version) {
        appInfo = Object.assign({ mode: native.packaged
          ? 'Installed app' : 'Running from source' }, native);
      } else {
        try {
          const response = await context.fetch('/api/app-info');
          const data = await response.json();
          if (nativeInfo?.version) return loadAppInfo();
          appInfo = { name: data.name, version: data.version, release: data.release,
            mode: 'Browser' };
        } catch (_error) {
          if (nativeInfo?.version) return loadAppInfo();
          appInfo = { name: 'CartoVox', version: 'unknown', mode: 'Browser' };
        }
      }
      renderAbout();
    }

    function aboutRows() {
      if (!appInfo) return [];
      // The release name ("CartoVox 1.0") is the version people see; the
      // number stays inside the installers, where operating systems need it.
      const rows = [['Version', appInfo.release || appInfo.version], ['Build', appInfo.mode]];
      if (appInfo.platform) {
        rows.push(['Platform',
          [appInfo.platform, appInfo.architecture].filter(Boolean).join(' · ')]);
      }
      return rows;
    }

    /* The licence the app is used under. It stays
       readable for as long as the build is installed, from the build's own
       files, so the agreement is not a screen someone saw once. Both documents
       render as plain text: the text is the contract, and nothing here should
       be able to reinterpret it. */
    const legal = (() => {
      const body = doc.getElementById('legal-document-text');
      const meta = doc.getElementById('legal-document-meta');
      const summary = doc.getElementById('legal-summary');
      let current = 'eula';

      function setMeta(data) {
        if (!meta) return;
        const parts = [data.title];
        if (data.version) parts.push(t('version {version}', { version: data.version }));
        if (data.effective_date) parts.push(t('effective {date}', { date: data.effective_date }));
        meta.textContent = parts.join(' · ');
      }

      async function show(name) {
        if (!body) return;
        current = name || 'eula';
        body.textContent = t('Loading…');
        if (meta) meta.textContent = '';
        try {
          const response = await context.fetch(
            `/api/legal?document=${encodeURIComponent(current)}`);
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('Unavailable'));
          body.textContent = data.text;
          setMeta(data);
        } catch (error) {
          body.textContent = t('The licence terms could not be read from this build.')
            + (error && error.message ? ` (${error.message})` : '');
          if (meta) meta.textContent = '';
        }
      }

      async function summarise() {
        if (!summary) return;
        try {
          const response = await context.fetch('/api/legal');
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('Unavailable'));
          summary.textContent = t('{title}, version {version}, effective {date}.', {
            title: data.title, version: data.version, date: data.effective_date });
        } catch (_error) {
          summary.textContent = t('The licence terms could not be read from this build. Reinstall the application if this persists.');
        }
      }

      const bind = (id, handler) => {
        const button = doc.getElementById(id);
        if (button) button.addEventListener('click', handler);
      };
      // `showSection` is this surface's own panel switch, hoisted above; the
      // `controller` passed to mountSurface is the preferences API and does
      // not carry it.
      bind('btn-view-eula', () => { show('eula'); showSection('legal'); });
      bind('btn-view-third-party',
        () => { show('third-party-notices'); showSection('legal'); });
      bind('legal-switch-eula', () => show('eula'));
      bind('legal-switch-third-party', () => show('third-party-notices'));
      bind('legal-close', () => showSection('updates'));

      return { show, summarise, current: () => current };
    })();

    function renderAbout() {
      const host = doc.getElementById('settings-about');
      if (!host) return;
      host.replaceChildren();
      aboutRows().forEach(([label, value]) => {
        const term = doc.createElement('dt');
        term.textContent = label;
        const detail = doc.createElement('dd');
        // Text nodes, never innerHTML: this renders values that came from the
        // native bridge.
        detail.textContent = String(value);
        host.append(term, detail);
      });
      // Native-only actions explain themselves rather than sitting disabled.
      const browser = !appInfo || appInfo.mode === 'Browser';
      const support = doc.getElementById('desktop-support');
      if (support) support.classList.toggle('hidden', browser);
      ['settings-updates-browser-note', 'settings-data-browser-note', 'settings-downloads-browser-note']
        .forEach(id => { const note = doc.getElementById(id);
          if (note) note.hidden = !browser; });
      const paths = doc.getElementById('settings-data-paths');
      if (paths) {
        paths.replaceChildren();
        [['Worlds', appInfo?.worlds_path], ['App data', appInfo?.data_path],
         ['Logs', appInfo?.logs_path]].forEach(([label, value]) => {
          if (!value) return;
          const row = doc.createElement('div');
          row.className = 'settings-path-row';
          const name = doc.createElement('span');
          name.textContent = label;
          const code = doc.createElement('code');
          code.textContent = String(value);
          row.append(name, code);
          paths.appendChild(row);
        });
      }
    }

    function copyAppInfo() {
      // Copy the public release label and allowlisted build details.
      const name = appInfo?.name || 'CartoVox';
      const release = String(appInfo?.release || appInfo?.version || '');
      const lines = [(release.startsWith(name) ? release : `${name} ${release}`).trim()];
      aboutRows().forEach(([label, value]) => {
        if (label === 'Version') return;
        lines.push(`${label}: ${value}`);
      });
      const text = lines.join('\n');
      // `writeText` rejects rather than throws — an unfocused window and a
      // denied clipboard permission both arrive that way — so a bare
      // try/catch would report success and leak an unhandled rejection.
      const failed = () => say(t('Could not copy — select the values above instead'));
      try {
        const wrote = context.navigator?.clipboard?.writeText(text);
        if (wrote && typeof wrote.then === 'function') {
          wrote.then(() => say(t('App info copied')), failed);
        } else {
          failed();
        }
      } catch (_error) {
        failed();
      }
      return text;
    }

    /* --- custom theme editor ---------------------------------------------
       The draft is isolated. The dashboard keeps whatever theme it had until
       **Apply theme**, because a half-edited palette applied one colour at a
       time is a way to make the interface unreadable while you are still in
       the middle of choosing. */
    let customThemes = readCustomThemes(storage);
    let draft = null;
    let appliedCustomId = null;

    const themeReport = () => doc.getElementById('custom-theme-report');

    // Read the actual palette declarations without saving or announcing a
    // theme choice. Restore every touched property before the browser paints.
    function paletteTokens(theme, keys) {
      if (typeof context.getComputedStyle !== 'function') return {};
      const root = doc.documentElement;
      const previous = root.getAttribute('data-app-theme');
      const inline = CUSTOM_THEME_TOKENS.map(key => [key,
        root.style.getPropertyValue?.(key) || '', root.style.getPropertyPriority?.(key) || '']);
      try {
        CUSTOM_THEME_TOKENS.forEach(key => root.style.removeProperty(key));
        root.setAttribute('data-app-theme', theme);
        const computed = context.getComputedStyle(root);
        return Object.fromEntries(keys.map(key => [key, computed.getPropertyValue(key).trim()]));
      } finally {
        if (previous === null) root.removeAttribute('data-app-theme');
        else root.setAttribute('data-app-theme', previous);
        inline.forEach(([key, value, priority]) => {
          if (value) root.style.setProperty(key, value, priority);
          else root.style.removeProperty(key);
        });
      }
    }

    const MINI_KEYS = ['--bg-sunken', '--bg', '--bg-panel', '--ink', '--ink-2',
      '--rule-2', '--accent', '--ink-inverse'];
    const miniaturePalettes = new Map();
    function miniatureTheme(theme) {
      const light = context.matchMedia?.('(prefers-color-scheme: light)')?.matches;
      return resolveTheme(theme, light === undefined ? undefined : !light);
    }

    function paintMiniature(host, theme, custom) {
      if (!host || typeof context.getComputedStyle !== 'function') return;
      const resolved = miniatureTheme(theme);
      if (!miniaturePalettes.has(resolved)) {
        miniaturePalettes.set(resolved, paletteTokens(resolved, MINI_KEYS));
      }
      const palette = { ...miniaturePalettes.get(resolved) };
      if (custom) themeProperties(custom).forEach(([key, value]) => { palette[key] = value; });
      if (!host.dataset.themeMiniature) {
        // Decorative chrome and fixed map colours; no authored world content.
        host.innerHTML = '<span class="theme-mini-sheet"><span class="theme-mini-head"><span>Aa</span><i></i></span><span class="theme-mini-body"><span class="theme-mini-sidebar"><i></i><i></i><i></i></span><span class="theme-mini-map"><i></i><b></b></span></span><span class="theme-mini-foot"><i></i><b></b></span></span>';
        host.dataset.themeMiniature = 'true';
        host.setAttribute('aria-hidden', 'true');
      }
      host.dataset.resolvedTheme = resolved;
      MINI_KEYS.forEach(key => {
        if (palette[key]) host.style.setProperty('--mini-' + key.slice(2), palette[key]);
      });
    }

    function renderMiniatures() {
      dialog.querySelectorAll('[data-theme-preview] .theme-swatch').forEach(host => {
        paintMiniature(host, host.closest('[data-theme-preview]').dataset.themePreview);
      });
    }

    function report(lines) {
      const host = themeReport();
      if (!host) return;
      // Text nodes only. Some of these strings came out of an imported file.
      host.replaceChildren();
      (Array.isArray(lines) ? lines : [lines]).filter(Boolean)
        .forEach((line, index) => {
          if (index) host.appendChild(doc.createElement('br'));
          host.appendChild(doc.createTextNode(String(line)));
        });
    }

    function baseTokensFor(base) {
      const tokens = {};
      const palette = paletteTokens(base === 'light' ? 'parchment-light' : 'cartovox-dark', CUSTOM_THEME_TOKENS);
      CUSTOM_THEME_TOKENS.forEach(key => {
        const value = palette[key];
        if (parseHex(value)) tokens[key] = parseHex(value).value;
      });
      return tokens;
    }

    function previewDraft() {
      const root = doc.documentElement;
      CUSTOM_THEME_TOKENS.forEach(key => root.style.removeProperty(key));
      if (!draft) return;
      // Applied as properties, one validated colour at a time — never as a
      // stylesheet, so there is no point at which this could become a rule.
      themeProperties(draft).forEach(([key, value]) =>
        root.style.setProperty(key, value));
    }

    function renderThemeList() {
      const host = doc.getElementById('custom-theme-list');
      if (!host) return;
      host.replaceChildren();
      if (!customThemes.length) {
        const empty = doc.createElement('p');
        empty.className = 'settings-hint';
        empty.textContent = t('No custom themes yet.');
        host.appendChild(empty);
        return;
      }
      customThemes.forEach(theme => {
        const row = doc.createElement('div');
        row.className = 'custom-theme-row';
        const miniature = doc.createElement('span');
        miniature.className = 'theme-swatch';
        paintMiniature(miniature, theme.base === 'light' ? 'parchment-light' : 'cartovox-dark', theme);
        row.appendChild(miniature);
        const name = doc.createElement('strong');
        name.textContent = theme.name;          // never innerHTML
        row.appendChild(name);
        [['edit', 'Edit'], ['duplicate', 'Duplicate'], ['delete', 'Delete']]
          .forEach(([action, label]) => {
            const button = doc.createElement('button');
            button.type = 'button';
            button.className = 'btn btn-ghost btn-sm';
            button.dataset.themeAction = action;
            button.dataset.themeId = theme.id;
            button.textContent = label;
            row.appendChild(button);
          });
        host.appendChild(row);
      });
    }

    function renderDraftFields() {
      const editor = doc.getElementById('custom-theme-editor');
      const fields = doc.getElementById('custom-theme-fields');
      const nameInput = doc.getElementById('custom-theme-name');
      if (!editor || !fields) return;
      editor.hidden = !draft;
      if (!draft) return;
      if (nameInput && nameInput.value !== draft.name) nameInput.value = draft.name;
      paintMiniature(doc.getElementById('custom-theme-draft-preview'),
        draft.base === 'light' ? 'parchment-light' : 'cartovox-dark', draft);
      fields.replaceChildren();
      CUSTOM_THEME_TOKENS.forEach(key => {
        /* A swatch that opens the native picker, and a hex field beside it
           for people whose picker never closes or who paste values in. Both
           write the same token; the swatch shows the draft's colour. */
        const label = doc.createElement('label');
        label.className = 'custom-theme-field';
        const colour = (draft.tokens[key] || '#000000').slice(0, 7);
        /* The swatch is a button: it opens the in-app picker, which works
           in every shell. The native colour input stays behind it as the
           "System picker" option for people who prefer theirs. */
        const swatch = doc.createElement('button');
        swatch.type = 'button';
        swatch.className = 'custom-theme-swatch';
        swatch.dataset.themePick = key;
        swatch.style.background = colour;
        swatch.setAttribute('aria-label', t('Choose the {token} colour', { token: key.replace(/^--/, '') }));
        swatch.setAttribute('data-tip', t('Click to choose the {token} colour', { token: key.replace(/^--/, '') }));
        const input = doc.createElement('input');
        input.type = 'color';
        input.dataset.themeToken = key;
        input.value = colour;
        input.tabIndex = -1;
        input.setAttribute('aria-hidden', 'true');
        input.className = 'custom-theme-native';
        const caption = doc.createElement('span');
        caption.className = 'custom-theme-token';
        caption.textContent = key.replace(/^--/, '');
        const hex = doc.createElement('input');
        hex.type = 'text';
        hex.className = 'custom-theme-hex';
        hex.dataset.themeHex = key;
        hex.value = colour;
        hex.maxLength = 7;
        hex.spellcheck = false;
        hex.placeholder = '#rrggbb';
        hex.setAttribute('aria-label', t('{token} hex value', { token: key.replace(/^--/, '') }));
        label.append(swatch, input, caption, hex);
        fields.appendChild(label);
      });
      closePicker();
    }

    /* The in-app picker: one popover for whichever token's swatch was
       pressed. Sliders, presets and its hex field all write through
       applyDraftColour, so the preview and the row stay in step. */
    let pickerKey = null;
    function pickerNode() { return doc.getElementById('custom-theme-picker'); }

    function openPicker(key, anchor) {
      const picker = pickerNode();
      const editor = doc.getElementById('custom-theme-editor');
      if (!picker || !editor || !draft || !CUSTOM_THEME_TOKENS.includes(key)) return false;
      pickerKey = key;
      const title = doc.getElementById('custom-theme-picker-token');
      if (title) title.textContent = key.replace(/^--/, '');
      const presets = doc.getElementById('custom-theme-picker-presets');
      if (presets && !presets.childElementCount) {
        PICKER_PRESETS.forEach(colour => {
          const chip = doc.createElement('button');
          chip.type = 'button';
          chip.className = 'custom-theme-picker-chip';
          chip.dataset.themePreset = colour;
          chip.style.background = colour;
          chip.setAttribute('aria-label', t('Use {colour}', { colour }));
          presets.appendChild(chip);
        });
      }
      picker.hidden = false;
      if (anchor && typeof anchor.getBoundingClientRect === 'function'
          && typeof editor.getBoundingClientRect === 'function' && picker.style) {
        const box = anchor.getBoundingClientRect();
        const host = editor.getBoundingClientRect();
        const width = picker.offsetWidth || 260;
        const left = Math.max(8, Math.min(box.left - host.left, host.width - width - 8));
        picker.style.left = `${Math.round(left)}px`;
        picker.style.top = `${Math.round(box.bottom - host.top + 6)}px`;
      }
      syncPicker(draft.tokens[key]);
      // The settings body scrolls; a picker opened near its foot is brought into view.
      picker.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
      doc.getElementById('custom-theme-picker-hue')?.focus?.();
      return true;
    }

    function closePicker() {
      const picker = pickerNode();
      if (picker) picker.hidden = true;
      pickerKey = null;
    }

    function syncPicker(colour) {
      const picker = pickerNode();
      if (!picker || picker.hidden) return;
      const hsl = hexToHsl(colour) || { h: 0, s: 0, l: 0 };
      const set = (id, value) => {
        const input = doc.getElementById(id);
        if (input && doc.activeElement !== input && String(input.value) !== String(value)) input.value = String(value);
      };
      set('custom-theme-picker-hue', hsl.h);
      set('custom-theme-picker-saturation', hsl.s);
      set('custom-theme-picker-lightness', hsl.l);
      const hex = doc.getElementById('custom-theme-picker-hex');
      if (hex && doc.activeElement !== hex && hex.value.toLowerCase() !== String(colour).toLowerCase()) hex.value = colour;
      const preview = doc.getElementById('custom-theme-picker-preview');
      if (preview?.style) preview.style.background = colour;
      const hue = doc.getElementById('custom-theme-picker-hue');
      if (hue?.style) hue.style.setProperty('--picker-hue', String(hsl.h));
      picker.querySelectorAll?.('[data-theme-preset]').forEach(chip => {
        chip.classList?.toggle('is-current', chip.dataset.themePreset === String(colour).toLowerCase());
      });
    }

    function pickerSliderColour() {
      const read = id => Number(doc.getElementById(id)?.value);
      return hslToHex(read('custom-theme-picker-hue'), read('custom-theme-picker-saturation'),
        read('custom-theme-picker-lightness'));
    }

    function syncDraftField(key, colour) {
      const fields = doc.getElementById('custom-theme-fields');
      if (!fields) return;
      const swatch = fields.querySelector(`[data-theme-token="${key}"]`);
      const hex = fields.querySelector(`[data-theme-hex="${key}"]`);
      if (swatch && swatch.value !== colour) swatch.value = colour;
      const pick = fields.querySelector(`[data-theme-pick="${key}"]`);
      if (pick?.style) pick.style.background = colour;
      if (hex && hex.value.toLowerCase() !== colour.toLowerCase()
          && doc.activeElement !== hex) hex.value = colour;
      if (pickerKey === key) syncPicker(colour);
    }

    function openDraft(theme) {
      draft = theme;
      renderDraftFields();
      previewDraft();
      doc.getElementById('custom-theme-editor')
        ?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
      const check = validateTheme(draft, {
        existing: customThemes, replacing: true,
        baseTokens: baseTokensFor(draft.base),
      });
      report(check.problems.length
        ? [t('This theme cannot be applied yet:'), ...check.problems]
        : [t('Previewing a draft. Nothing is saved until you apply it.'),
          ...check.notes]);
    }

    function closeDraft(message) {
      draft = null;
      previewDraft();
      renderDraftFields();
      report(message || '');
    }

    function persistThemes() {
      customThemes = writeCustomThemes(storage, customThemes);
      renderThemeList();
    }

    function syncControls() {
      renderMiniatures();
      const prefs = controller.get();
      const set = (name, value) => {
        const input = dialog.querySelector(
          `input[name="${name}"][value="${value}"]`);
        if (input) input.checked = true;
      };
      set('app-theme', prefs.appearance.theme);
      const language=doc.getElementById('interface-language');
      if(language) language.value=prefs.appearance.language;
      set('ui-density', prefs.appearance.density);
      set('text-scale', String(prefs.appearance.textScale));
      set('ui-motion', prefs.appearance.motion);
      set('unit-system', prefs.appearance.units);
      set('ringworld-loop', prefs.appearance.ringworldLoop ? 'on' : 'off');
      set('explanations', prefs.appearance.explanations);
      set('startup', prefs.workspace.startup);
      set('remember-tabs', prefs.workspace.rememberWorkspaceTabs ? 'on' : 'off');
      set('surface', prefs.workspace.surface);
      set('workspace-focus', prefs.workspace.focus);
      set('title-screen', prefs.workspace.titleScreen ? 'on' : 'off');
      set('title-sounds', prefs.workspace.titleSounds ? 'on' : 'off');
      set('sounds', prefs.workspace.sounds ? 'on' : 'off');
      set('undo-depth', prefs.workspace.undoDepth);
      set('writing-save', prefs.workspace.writingSave);
      set('map-detail-default', prefs.workspace.mapDetail);
      syncGenerationControls();
      renderYourDefaults();
      // Following the system is only honest if it says what it resolved to.
      const note = doc.getElementById('app-theme-system-note');
      if (note) {
        note.textContent = prefs.appearance.theme === 'system'
          ? t('Currently {theme}', { theme: t(controller.resolvedTheme() === 'atlas-light'
            ? 'Atlas Day' : 'Atlas Dark') })
          // Unchosen, it still says what it is, as every other theme does.
          : t('Light or dark, as your computer is set');
      }
    }

    /* Find a setting in every section at once, as a code editor's settings
       search does: the sections stay where they are, the fields that do not
       match step aside, and the rail marks the sections that hold a match.
       The licence and the release notes are documents, not settings, so a
       search never lists them. */
    const find = doc.getElementById('app-settings-find');
    const findCount = doc.getElementById('app-settings-find-count');
    const SEARCHED = ['appearance', 'accessibility', 'workspace', 'customise', 'creation', 'performance', 'data', 'updates'];
    const folded = value => String(value || '').normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
    let shownSection = 'appearance';

    function clearFind() {
      dialog.classList.remove('is-finding');
      dialog.querySelectorAll('.is-find-miss').forEach(node => node.classList.remove('is-find-miss'));
      dialog.querySelectorAll('.has-find-match').forEach(node => node.classList.remove('has-find-match'));
      if (findCount) findCount.textContent = '';
    }

    function runFind() {
      const terms = folded(find?.value).trim().split(/\s+/).filter(Boolean);
      clearFind();
      if (!terms.length) { showSection(shownSection); return; }
      dialog.classList.add('is-finding');
      let count = 0;
      dialog.querySelectorAll('[data-settings-panel]').forEach(panel => {
        const name = panel.dataset.settingsPanel;
        const searched = SEARCHED.includes(name);
        const heading = folded(panel.querySelector('h3')?.textContent);
        let matches = 0;
        // Shown first, so a field is judged by what hides it inside its
        // section and not by the section being the one off screen.
        panel.hidden = !searched;
        if (searched) {
          panel.querySelectorAll('.settings-field').forEach(field => {
            // A section's own name finds all of it ("accessibility").
            const words = `${heading} ${folded(field.textContent)}`;
            const hit = terms.every(term => words.includes(term));
            field.classList.toggle('is-find-miss', !hit);
            if (hit && !field.closest('[hidden], .hidden')) matches += 1;
          });
        }
        panel.hidden = !matches;
        count += matches;
        dialog.querySelector(`[data-settings-section="${name}"]`)
          ?.classList.toggle('has-find-match', matches > 0);
      });
      dialog.querySelectorAll('[data-settings-section]').forEach(tab => {
        tab.classList.remove('is-current');
        tab.removeAttribute('aria-current');
      });
      if (findCount) {
        findCount.textContent = !count ? t('No setting matches.')
          : count === 1 ? t('1 setting found') : t('{count} settings found', { count });
      }
    }

    find?.addEventListener('input', runFind);
    find?.addEventListener('keydown', event => {
      // The first Escape empties the search; the next one closes the dialog.
      if (event.key !== 'Escape' || !find.value) return;
      event.preventDefault();
      event.stopPropagation();
      find.value = '';
      runFind();
    });

    const customise = customiseModel?.mount({ doc, controller, maps: () =>
      typeof state !== 'undefined' ? state.mapCatalog : [] });

    function showSection(name) {
      if (find?.value) { find.value = ''; clearFind(); }
      shownSection = name;
      if (name === 'releases') releaseNotes?.load();
      if (name === 'customise') customise?.render();
      context.AtlasSurfaceDepth?.instance?.paintProfile();
      dialog.querySelectorAll('[data-settings-section]').forEach(tab => {
        const current = tab.dataset.settingsSection === name;
        tab.classList.toggle('is-current', current);
        if (current) {
          tab.setAttribute('aria-current', 'page');
          tab.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
        }
        else tab.removeAttribute('aria-current');
      });
      dialog.querySelectorAll('[data-settings-panel]').forEach(panel => {
        panel.hidden = panel.dataset.settingsPanel !== name;
      });
      if (context.CustomEvent) {
        context.dispatchEvent?.(new context.CustomEvent('atlas:settings-section-shown', { detail: name }));
      }
    }

    function isOpen() { return !dialog.hidden; }

    function open(section, source) {
      // Player-safe presentation is showing a map to people who are not the
      // author. Support paths and author-only controls stay out of it, and the
      // keyboard shortcut must not be a way around that.
      if (doc.body.classList.contains('campaign-player-presenting')) return;
      // The launcher is passed in rather than read from `activeElement`: a
      // click does not always move focus, so the element to give focus back to
      // has to be the one that actually opened this. Opening by shortcut falls
      // back to whatever was focused, which is the right answer there.
      lastLauncher = source || doc.activeElement;
      dialog.hidden = false;
      if (backdrop) backdrop.hidden = false;
      doc.body.classList.add('app-settings-open');
      launchers().forEach(l => l.setAttribute('aria-expanded', 'true'));
      if (section) showSection(section);
      else if (shownSection === 'customise') customise?.render();
      syncControls();
      say(t('Saved automatically'));
      // Focus waits in the search field, ready for a word; on a touch
      // screen that would raise the keyboard over the dialog, so there it
      // goes to the first control instead.
      const touch = context.matchMedia?.('(pointer: coarse)')?.matches;
      const first = find && !touch && find.getClientRects().length ? find : focusable()[0];
      if (first) first.focus();
    }

    function close() {
      if (!isOpen()) return;
      // The dialog opens again on its sections, not on a search left behind.
      if (find?.value) showSection(shownSection);
      dialog.hidden = true;
      if (backdrop) backdrop.hidden = true;
      doc.body.classList.remove('app-settings-open');
      launchers().forEach(l => l.setAttribute('aria-expanded', 'false'));
      const usable = lastLauncher && lastLauncher !== doc.body
        && typeof lastLauncher.focus === 'function'
        && lastLauncher.getClientRects().length;
      const target = usable ? lastLauncher
        : launchers().find(l => l.getClientRects().length);
      if (target && typeof target.focus === 'function') target.focus();
    }

    if (!lazyManaged) launchers().forEach(launcher => launcher.addEventListener('click', () => {
      if (isOpen()) close(); else open(null, launcher);
    }));
    backdrop?.addEventListener('click', close);
    dialog.addEventListener('click', async event => {
      // A checked radio does not fire change. Clicking it must still restore
      // its built-in palette when the colour editor is previewing a draft.
      if (event.target.closest('input[name="app-theme"]')) {
        appliedCustomId = null;
        closeDraft();
      }
      const section = event.target.closest('[data-settings-section]');
      if (section) { showSection(section.dataset.settingsSection); return; }
      if (event.target.closest('[data-app-settings-close]')) { close(); return; }
      // The shortcut sheet is the palette's (atlas-command.js); it opens over
      // the desk once this dialog has given focus back.
      if (event.target.closest('[data-open-shortcuts]')) {
        close();
        context.AtlasCommand?.instance?.showCheat?.(true);
        return;
      }
      const forget = event.target.closest('[data-forget-default]');
      if (forget) {
        forgetDefault(forget.dataset.forgetDefault);
        say(t('Default forgotten'));
        return;
      }
      const sectionReset = event.target.closest('[data-settings-reset-section]');
      if (sectionReset) {
        if (sectionReset.dataset.settingsResetSection === 'defaults') restoreYourDefaults();
        else controller.resetSection(sectionReset.dataset.settingsResetSection);
        syncControls();
        // Not confirmed: it resets the few choices on this page, and says which.
        const RESTORED = {
          appearance: t('Appearance defaults restored: theme, density and units.'),
          accessibility: t('Accessibility defaults restored: text size and motion.'),
          workspace: t('Workspace defaults restored: startup destination, title screen, how much to show and remembered sections.'),
          performance: t('Performance defaults restored: memory, cores, priority, undo steps, saving and map detail. GPU acceleration is unchanged.'),
          defaults: t('Your defaults restored: vector maps, map look and new world choices.'),
        };
        // The machine's own settings live with the local server
        // (world/performance.py); the pages that show them follow the event.
        if (sectionReset.dataset.settingsResetSection === 'performance') {
          fetch('/api/performance', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({memory_allowance_gb: null, build_cores: null, build_priority: 'normal'})})
            .then(response => response.ok ? response.json() : null)
            .then(value => { if (value) window.dispatchEvent(new CustomEvent('cartovox:performance-changed', {detail: value})); })
            .catch(() => {});
        }
        say(RESTORED[sectionReset.dataset.settingsResetSection]
          || t('{section} defaults restored', { section: sectionReset.dataset.settingsResetSection }));
        return;
      }
      const layoutAction = event.target.closest('[data-settings-layout]');
      if (layoutAction) {
        const layout = context.atlasLayout;
        const action = layoutAction.dataset.settingsLayout;
        if (action === 'show-everything') { layout?.showEverything?.(); }
        if (action === 'expand-panels') { layout?.resetCollapsedPanels?.(); }
        syncControls();
        say(action === 'show-everything'
          ? t('Every panel is visible again')
          : t('Default panels expanded'));
        return;
      }
      const themeAction = event.target.closest('[data-theme-action]');
      if (themeAction) {
        handleThemeAction(themeAction.dataset.themeAction,
          themeAction.dataset.themeId);
        return;
      }
      const pick = event.target.closest('[data-theme-pick]');
      if (pick) {
        if (pickerKey === pick.dataset.themePick) closePicker();
        else openPicker(pick.dataset.themePick, pick);
        return;
      }
      const preset = event.target.closest('[data-theme-preset]');
      if (preset && draft && pickerKey) {
        applyDraftColour(pickerKey, preset.dataset.themePreset);
        return;
      }
      if (event.target.closest('[data-theme-picker-system]') && pickerKey) {
        doc.querySelector(`[data-theme-token="${pickerKey}"]`)?.click?.();
        return;
      }
      if (event.target.closest('[data-theme-picker-close]')) {
        closePicker();
        return;
      }
      if (pickerKey && !event.target.closest('#custom-theme-picker')) closePicker();
      if (event.target.closest('[data-settings-copy-app-info]')) {
        copyAppInfo();
        return;
      }
      if (event.target.closest('[data-settings-reset-all]')) {
        const atlasConfirm = context.AtlasEditorBridge?.requestConfirmation;
        const ok = typeof atlasConfirm === 'function'
          ? await atlasConfirm({
              eyebrow: 'Reset app preferences',
              title: 'Reset every app setting on this computer?',
              description: t('This restores the theme, display units, text size, density, motion, layout, collapsed panels, remembered tabs, generation defaults, and the optional diagnostics choice. What Create remembers for the next world is cleared. Any recorded local diagnostics are deleted. Your worlds, maps, lore, saved history, named recipes and project backups will not be deleted.'),
              confirmLabel: 'Reset app settings',
            })
          : typeof context.confirm !== 'function' || context.confirm(
              `${t('Reset every app setting on this computer?')}\n\n`
              + t('Any recorded local diagnostics are deleted. Your worlds, maps, lore, saved history and project backups will not be deleted.'));
        if (!ok) return;
        controller.resetAll();
        syncControls();
        say(t('All app settings reset. No world was changed.'));
      }
    });

    function handleThemeAction(action, id) {
      const found = customThemes.find(theme => theme.id === id);
      if (action === 'create') {
        const base = colorScheme(controller.resolvedTheme());
        openDraft({ schemaVersion: CUSTOM_THEME_SCHEMA,
          id: `custom-${Date.now().toString(36)}`, name: 'My theme', base,
          tokens: baseTokensFor(base) });
        return;
      }
      if (action === 'edit' && found) {
        openDraft(JSON.parse(JSON.stringify(found)));
        return;
      }
      if (action === 'duplicate' && found) {
        const copy = JSON.parse(JSON.stringify(found));
        copy.id = `custom-${Date.now().toString(36)}`;
        copy.name = cleanThemeName(`${found.name} copy`);
        openDraft(copy);
        return;
      }
      if (action === 'delete' && found) {
        customThemes = customThemes.filter(theme => theme.id !== id);
        persistThemes();
        // Deleting the theme in use cannot leave the interface wearing it.
        if (appliedCustomId === id) {
          appliedCustomId = null;
          // The draft has to go too, or `previewDraft` immediately paints the
          // theme back on and the message becomes untrue.
          closeDraft();
          controller.set({ appearance: { theme: 'system' } });
          report(t('That theme was in use, so the default theme is back.'));
        } else {
          if (draft && draft.id === id) closeDraft();
          report(t('Theme deleted.'));
        }
        return;
      }
      if (action === 'reset-draft' && draft) {
        openDraft({ ...draft, tokens: baseTokensFor(draft.base) });
        return;
      }
      if (action === 'cancel') { closeDraft(t('Preview cancelled.')); return; }
      if (action === 'export' && draft) { exportDraft(); return; }
      if (action === 'import') {
        doc.getElementById('custom-theme-file')?.click();
        return;
      }
      if (action === 'apply' && draft) { applyDraft(); }
    }

    function applyDraft() {
      const replacing = customThemes.some(theme => theme.id === draft.id);
      const check = validateTheme(draft, {
        existing: customThemes, replacing,
        baseTokens: baseTokensFor(draft.base),
      });
      if (!check.theme) {
        // Blocked, and told exactly which pairs to correct.
        report([t('This theme cannot be applied yet:'), ...check.problems]);
        return;
      }
      customThemes = replacing
        ? customThemes.map(theme => theme.id === check.theme.id ? check.theme : theme)
        : customThemes.concat([check.theme]);
      persistThemes();
      appliedCustomId = check.theme.id;
      draft = check.theme;
      previewDraft();
      report([t('Theme applied and saved.'), ...check.notes]);
    }

    function exportDraft() {
      const payload = JSON.stringify({
        schemaVersion: CUSTOM_THEME_SCHEMA,
        app: 'CartoVox',
        id: draft.id, name: draft.name, base: draft.base, tokens: draft.tokens,
      }, null, 2);
      try {
        const blob = new context.Blob([payload], { type: 'application/json' });
        const url = context.URL.createObjectURL(blob);
        const link = doc.createElement('a');
        link.href = url;
        link.download = `${draft.name.replace(/[^a-z0-9]+/gi, '-')
          .toLowerCase() || 'atlas-theme'}.json`;
        link.click();
        context.URL.revokeObjectURL(url);
        report(t('Theme exported. It contains colours and a name — no paths, no worlds, no other preferences.'));
      } catch (_error) {
        report(t('Could not start the download.'));
      }
    }

    doc.getElementById('custom-theme-file')?.addEventListener('change', event => {
      const file = event.target.files && event.target.files[0];
      event.target.value = '';
      if (!file) return;
      if (file.size > MAX_THEME_BYTES) {
        report(t('That file is larger than the {size} KB a theme may be.', {
          size: Math.round(MAX_THEME_BYTES / 1024) }));
        return;
      }
      const reader = new context.FileReader();
      reader.onerror = () => report(t('That file could not be read.'));
      reader.onload = () => {
        // Parsed as data and previewed. Selecting a file never applies a theme.
        const check = validateTheme(String(reader.result), {
          existing: customThemes,
          baseTokens: baseTokensFor('dark'),
        });
        if (!check.theme) {
          report([t('That theme was not imported:'), ...check.problems]);
          return;
        }
        openDraft(check.theme);
        report([t('Imported as a draft. Review it, then apply it.'),
          ...check.notes]);
      };
      reader.readAsText(file);
    });

    const applyDraftColour = (key, value) => {
      if (!draft || !/^#[0-9a-f]{6}$/i.test(value || '')) return false;
      draft.tokens[key] = value.toLowerCase();
      syncDraftField(key, draft.tokens[key]);
      previewDraft();
      paintMiniature(doc.getElementById('custom-theme-draft-preview'),
        draft.base === 'light' ? 'parchment-light' : 'cartovox-dark', draft);
      return true;
    };
    dialog.addEventListener('keydown', event => {
      if (event.key === 'Escape' && pickerKey) { closePicker(); event.stopPropagation?.(); }
    });

    dialog.addEventListener('input', event => {
      const swatch = event.target.closest('[data-theme-token]');
      if (swatch && draft) {
        applyDraftColour(swatch.dataset.themeToken, swatch.value);
        return;
      }
      if (event.target.closest?.('[data-theme-picker-slider]') && draft && pickerKey) {
        applyDraftColour(pickerKey, pickerSliderColour());
        return;
      }
      if (event.target.id === 'custom-theme-picker-hex' && draft && pickerKey) {
        applyDraftColour(pickerKey, event.target.value.trim());
        return;
      }
      const hex = event.target.closest('[data-theme-hex]');
      if (hex && draft) {
        applyDraftColour(hex.dataset.themeHex, hex.value.trim());
        return;
      }
      if (event.target.id === 'custom-theme-name' && draft) {
        draft.name = cleanThemeName(event.target.value);
      }
    });

    dialog.addEventListener('change', event => {
      const input = event.target;
      const swatch = input.closest?.('[data-theme-token]');
      if (swatch && draft) { applyDraftColour(swatch.dataset.themeToken, swatch.value); return; }
      const hex = input.closest?.('[data-theme-hex]');
      if (hex && draft) {
        if (!applyDraftColour(hex.dataset.themeHex, hex.value.trim())) {
          hex.value = draft.tokens[hex.dataset.themeHex] || '';
        }
        return;
      }
      if (!input.name) return;

      // A generation default is not ours to store. Move the control Create
      // already owns and let its own change handler persist and re-label.
      const boundTo = GENERATION_BINDINGS[input.name];
      if (boundTo) {
        const source = boundSource(doc, boundTo);
        const valueChanged = source && (source.type === 'checkbox'
          ? source.checked !== input.checked : source.value !== input.value);
        if (valueChanged) {
          if (source.type === 'checkbox') source.checked = input.checked;
          else source.value = input.value;
          source.dispatchEvent(new context.Event('change', { bubbles: true }));
        }
        syncGenerationControls();
        renderYourDefaults();
        say(t('Saved for new generation runs'));
        return;
      }

      const changes = {
        'app-theme': () => ({ appearance: { theme: input.value } }),
        'interface-language': () => ({ appearance: { language: input.value } }),
        'ui-density': () => ({ appearance: { density: input.value } }),
        'text-scale': () => ({ appearance: { textScale: Number(input.value) } }),
        'ui-motion': () => ({ appearance: { motion: input.value } }),
        'ringworld-loop': () => ({ appearance: { ringworldLoop: input.value === 'on' } }),
        'unit-system': () => ({ appearance: { units: input.value } }),
        explanations: () => ({ appearance: { explanations: input.value } }),
        'startup': () => ({ workspace: { startup: input.value } }),
        'surface': () => ({ workspace: { surface: input.value } }),
        'workspace-focus': () => ({ workspace: { focus: input.value } }),
        'remember-tabs': () => ({
          workspace: { rememberWorkspaceTabs: input.value === 'on' } }),
        'title-screen': () => ({ workspace: { titleScreen: input.value === 'on' } }),
        'title-sounds': () => ({ workspace: { titleSounds: input.value === 'on' } }),
        'sounds': () => ({ workspace: { sounds: input.value === 'on' } }),
        'undo-depth': () => ({ workspace: { undoDepth: input.value } }),
        'writing-save': () => ({ workspace: { writingSave: input.value } }),
        'map-detail-default': () => ({ workspace: { mapDetail: input.value } }),
      }[input.name];
      if (!changes) return;
      const applied = controller.set(changes());
      // Turning remembering off ignores the saved sections rather than
      // destroying them, so turning it back on restores what was there.
      if (input.name === 'remember-tabs' && input.value === 'off') {
        context.atlasLayout?.forgetRememberedTabs?.();
      }
      syncControls();
      say(input.name === 'startup'
        ? t('CartoVox will open on {destination}', { destination: applied.workspace.startup === 'resume'
          ? t('the destination you were last using') : input.value })
        : t('Saved automatically'));
    });

    // Changing a generation control in Create must move this view too, so the
    // two can never show different answers.
    Object.values(GENERATION_BINDINGS).forEach(spec => {
      const source = boundSource(doc, spec);
      const targets = source?.radios || (source ? [source] : []);
      targets.forEach(target => target.addEventListener?.('change', () => {
        if (isOpen()) { syncGenerationControls(); renderYourDefaults(); }
      }));
    });

    doc.addEventListener('keydown', event => {
      if (!lazyManaged && (event.metaKey || event.ctrlKey) && event.key === ',') {
        event.preventDefault();
        if (isOpen()) close(); else open();
        return;
      }
      if (!isOpen()) return;
      if (event.key === 'Escape') { event.preventDefault(); close(); return; }
      if ((event.metaKey || event.ctrlKey) && (event.key === 'f' || event.key === 'F') && find) {
        event.preventDefault();
        find.focus();
        find.select();
        return;
      }
      if (event.key !== 'Tab') return;
      // A modal dialog keeps focus inside itself.
      const nodes = focusable();
      if (!nodes.length) return;
      const first = nodes[0], last = nodes[nodes.length - 1];
      if (event.shiftKey && doc.activeElement === first) {
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && doc.activeElement === last) {
        event.preventDefault(); first.focus();
      }
    });

    // The system may resolve differently while the dialog is open.
    context.addEventListener?.(CHANGE_EVENT, () => { if (isOpen()) syncControls(); });
    context.matchMedia?.('(prefers-color-scheme: light)')?.addEventListener?.('change', () => {
      if (isOpen()) renderMiniatures();
    });

    syncControls();
    renderThemeList();
    loadAppInfo();
    legal.summarise();

    // Anything in the page may ask for a specific section — the Manual's
    // support cross-link is the first caller.
    doc.addEventListener('click', event => {
      if (lazyManaged) return;
      const jump = event.target.closest('[data-open-app-settings-section]');
      if (!jump) return;
      event.preventDefault();
      open(jump.dataset.openAppSettingsSection, jump);
    });

    dialog.settingsSurface = { open, close, isOpen, showSection, refreshAppInfo: loadAppInfo };
    return dialog.settingsSurface;
  }

  return {
    STORAGE_KEY,
    SCHEMA_VERSION,
    CHANGE_EVENT,
    EXPLANATIONS,
    THEMES,
    LANGUAGES,
    DENSITIES,
    TEXT_SCALES,
    MOTIONS,
    UNIT_SYSTEMS,
    STARTUPS,
    SURFACES,
    FOCI, WORKSPACE_FOCUS_PAIRS,
    THEME_COLORS,
    DEFAULTS,
    FIELDS,
    DEFAULT_GROUPS,
    DEFAULT_LABELS,
    defaults,
    normalize,
    normalizeDefaults,
    defaultRows,
    read,
    write,
    clear,
    resolveTheme,
    resolveMotion,
    colorScheme,
    themeColor,
    rootAttributes,
    install,
    mountSurface,
    CUSTOM_THEME_KEY,
    CUSTOM_THEME_SCHEMA,
    CUSTOM_THEME_TOKENS,
    MAX_CUSTOM_THEMES,
    MAX_THEME_BYTES,
    MAX_NAME_LENGTH,
    CRITICAL_PAIRS,
    parseHex,
    contrastRatio,
    cleanThemeName,
    validateTheme,
    themeProperties,
    hexToHsl,
    hslToHex,
    PICKER_PRESETS,
    readCustomThemes,
    writeCustomThemes,
  };
}));

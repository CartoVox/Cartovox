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
  const MAP_LOOKS = Object.freeze(['natural', 'verdant', 'graphical', 'shaded_atlas', 'parchment',
    'dusk', 'tropical', 'ember', 'aurora', 'classic', 'tints', 'tints_fine', 'fantasy', 'paper',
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
      natural: 'Natural', verdant: 'Verdant', graphical: 'Graphical relief',
      shaded_atlas: 'Shaded atlas', parchment: 'Parchment',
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
      // The frame-rate meter (F8), off until asked for (web/frame-rate.js).
      frameRate: false,
      gpuMap: 'auto',
      // Smoothing while a continent or region map moves (web/pan-smoothing.js).
      panSmoothing: 'auto',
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
    'workspace.gpuMap': Object.freeze(['auto', 'on', 'off']),
    'workspace.frameRate': Object.freeze([false, true]),
    'workspace.panSmoothing': Object.freeze(['auto', 'smooth', 'fast']),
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

  function write(storage, preferences, failed) {
    const normalized = normalize(preferences);
    try {
      if (storage) storage.setItem(STORAGE_KEY, JSON.stringify(normalized));
      else failed?.();
    } catch (_error) {
      failed?.();
      /* Private browsing or a full quota. The choice still applies to this
         session; it simply will not outlive it. */
    }
    return normalized;
  }

  function clear(storage, failed) {
    try {
      if (storage) storage.removeItem(STORAGE_KEY);
    } catch (_error) { failed?.(); }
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
    let retry = null;
    function store(next) {
      retry = null;
      const failed = () => { retry = () => store(next); };
      return next ? write(storage, next, failed) : clear(storage, failed);
    }
    win.CartoVoxClose?.watch('settings', () => retry && 'Changes in Settings', () => retry?.());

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
      'cartovox.exportChoices.v1',
      'cartovox.canvasWheel.v1',
      'cartovox.cityLight.v1',
      'cartovox.empire_sim.prefs.v1',
      'cartovox.polyhedralMapChoices.v1',
      'cartovox.exportChoices.v1',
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
      'cartovox.compendiumMapsEra',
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
      'cartovox.submapLook',
      'cartovox.mapGrid',
      'cartovox.panSmoothing',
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
      'cartovox.ringSystemDefaultView.v1',
    ];

    const OWNS = {
      appearance: { appearance: ['theme', 'density', 'language'] },
      accessibility: { appearance: ['textScale', 'motion', 'explanations'], workspace: ['sounds'] },
      workspace: { workspace: ['startup', 'rememberWorkspaceTabs',
                               'surface', 'candidateResultsFolded', 'focus', 'titleScreen', 'titleSounds'] },
      editing: { workspace: ['undoDepth', 'writingSave'] },
      performance: { appearance: ['units', 'ringworldLoop'], workspace: ['mapDetail', 'gpuMap', 'frameRate', 'panSmoothing'] },
      // Your defaults (M3). Create's own record is reset by the surface,
      // through the controls Create owns.
      defaults: { defaults: Object.keys(DEFAULT_GROUPS) },
    };

    // Preview only groups touched by this reset. Inspect the very same keys
    // resetAll removes, never the contents of a draft or a diagnostic log.
    function resetGroups() {
      const groups = new Set();
      const baseline = defaults();
      const labels = { appearance: 'Appearance', accessibility: 'Accessibility',
        workspace: 'Workspace & layout', performance: 'Performance', editing: 'Editing & recovery', defaults: 'Your defaults' };
      for (const [name, sections] of Object.entries(OWNS)) {
        for (const [section, fields] of Object.entries(sections)) {
          if (fields.some(field => current[section][field] !== baseline[section][field])) {
            groups.add(labels[name]);
          }
        }
      }
      if (current.appearance.explanations !== baseline.appearance.explanations) groups.add('Explanations');
      if (JSON.stringify(current.workspace.customise) !== JSON.stringify(baseline.workspace.customise)) {
        groups.add('Customise');
      }
      if (current.workspace.recentProfiles?.length) groups.add('Workspace & layout');
      const categories = [
        [/^customThemes/, 'Custom themes'],
        [/^localDiagnostics/, 'Optional local diagnostics'],
        [/^(generation|creation|create|worldBrief|nationBrief|planetProfile|settingsDraft|tectonicIntent|candidateWorkspace|worldCanvas|customBiomes)/, 'Create'],
        [/^(capabilityTour|untriedTools|tourSeen|toolsShown|focusTour|whatsNew|titleTips|tutorial|desktopWelcome)/, 'Help'],
        [/^libraryView/, 'Library'],
        [/^manuscript/, 'Write'],
        [/^(map|continent|satellite|city|vectorMap|largeMap|polyhedral|hex|worldPlanet|sculpt|submap|region|ringSystem|panSmoothing)/, 'Map'],
      ];
      try {
        for (const key of RESET_KEYS) {
          if (key === STORAGE_KEY || storage?.getItem(key) == null) continue;
          const local = key.slice(key.indexOf('.') + 1);
          groups.add(categories.find(([pattern]) => pattern.test(local))?.[1] || 'Workspace & layout');
        }
      } catch (_error) {
        // Storage can be disabled. Do not present a partial list as complete.
        return null;
      }
      return [...groups];
    }

    const controller = {
      resetGroups,
      hasUnsavedChanges: () => Boolean(retry),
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
        current = store(next);
        announce(apply());
        return controller.get();
      },
      reset() {
        current = store(null);
        announce(apply());
        return controller.get();
      },
      /* A settings section is not a record section: Accessibility shows text
         size and motion, which live under `appearance` beside theme and
         density. Reset therefore names the fields it owns rather than assuming
         the two shapes line up — an assumption that would have made "Restore
         accessibility defaults" a button that did nothing. */
      resetSection(name) {
        const owned = OWNS[name];
        if (!owned) return controller.get();
        const next = normalize(current);
        Object.entries(owned).forEach(([section, fields]) => {
          fields.forEach(field => {
            if (DEFAULTS[section][field] === undefined) delete next[section][field];
            else next[section][field] = DEFAULTS[section][field];
          });
        });
        current = store(next);
        announce(apply());
        return controller.get();
      },
      resetAll(onFailure) {
        // Report a partial reset. A deferred removal might erase a new
        // draft created after this confirmation.
        let failed = !storage;
        RESET_KEYS.forEach(key => {
          try { storage?.removeItem(key); }
          catch (_error) { failed = true; }
        });
        retry = null;
        if (failed && typeof onFailure === 'function') onFailure();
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
  // The dialog's scripts -- its behaviour (app-settings-surface.js), the
  // release notes and the Performance blocks -- are index.html's `settings`
  // workspace group, asked for alongside the markup through app.js's loader,
  // so the Library paints without them.
  let ownAssets = null;
  function loadSurfaceScripts(context) {
    if (context.AtlasAppSettingsSurface) return Promise.resolve();
    // app.js's loader is a top-level const of a classic script, not a window property.
    const assets = typeof workspaceAssets === 'object' && workspaceAssets
      || (ownAssets ||= context.AtlasWorkspaceAssets?.create({document: context.document,
        dependencies: {settings: ['release-notes']}}));
    // Without a loader the mount below reports that Settings could not load.
    return assets ? assets.ensure('settings') : Promise.resolve();
  }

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
      pending = Promise.all([Promise.resolve().then(() => context.fetch(host.dataset.settingsFragment,
        { credentials: 'same-origin' })).then(response => {
        if (!response.ok) throw new Error('Settings fragment unavailable');
        return response.text();
      }), loadSurfaceScripts(context)]).then(([markup]) => {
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
        if (doc.getElementById('app-settings')?.inert || doc.querySelector('dialog:modal')) return;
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
    // The dialog's behaviour arrives with its markup (app-settings-surface.js).
    return context.AtlasAppSettingsSurface?.mount(context, controller, lazyManaged, dialog) || null;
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
    // What the dialog (app-settings-surface.js) shares with `install()`.
    surfaceParts: Object.freeze({GENERATION_BINDINGS, GENERATION_DEFAULTS, boundSource, customiseModel}),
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

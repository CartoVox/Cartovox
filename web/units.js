/*
 * CartoVox display-unit conversions.
 *
 * Simulation values, saved worlds, API payloads, scientific diagnostics and
 * exports remain in their canonical metric units.  This module is the single
 * presentation boundary that turns those values into the installation's
 * chosen display units.
 */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasUnits = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const SYSTEMS = Object.freeze(['metric', 'imperial']);
  const METRIC = 'metric';
  const IMPERIAL = 'imperial';
  const Formatting = typeof module !== 'undefined' && module.exports
    ? require('./formatting.js') : null;

  const DEFINITIONS = Object.freeze({
    'distance-km': Object.freeze({ metric: [1, 'km'], imperial: [0.621371192237334, 'mi'], digits: 0 }),
    'area-km2': Object.freeze({ metric: [1, 'km²'], imperial: [0.386102158542446, 'sq mi'], digits: 0 }),
    'million-area-km2': Object.freeze({ metric: [1, 'M km²'], imperial: [0.386102158542446, 'M sq mi'], digits: 2 }),
    'length-m': Object.freeze({ metric: [1, 'm'], imperial: [3.28083989501312, 'ft'], digits: 0 }),
    'temperature-c': Object.freeze({ metric: [1, '°C'], imperial: [1.8, '°F'], digits: 1, offset: 32 }),
    'temperature-delta-c': Object.freeze({ metric: [1, '°C'], imperial: [1.8, '°F'], digits: 1 }),
    'precipitation-mm': Object.freeze({ metric: [1, 'mm'], imperial: [0.0393700787401575, 'in'], digits: 1 }),
    'precipitation-mm-year': Object.freeze({ metric: [1, 'mm/year'], imperial: [0.0393700787401575, 'in/year'], digits: 1 }),
    'volume-km3': Object.freeze({ metric: [1, 'km³'], imperial: [0.239912758578927, 'mi³'], digits: 2 }),
    'flow-m3s': Object.freeze({ metric: [1, 'm³/s'], imperial: [35.3146667214886, 'ft³/s'], digits: 2 }),
    'volume-m3-day': Object.freeze({ metric: [1, 'm³/day'], imperial: [35.3146667214886, 'ft³/day'], digits: 1 }),
    'speed-kmh': Object.freeze({ metric: [1, 'km/h'], imperial: [0.621371192237334, 'mph'], digits: 0 }),
    'speed-kms': Object.freeze({ metric: [1, 'km/s'], imperial: [0.621371192237334, 'mi/s'], digits: 1 }),
    'wind-ms': Object.freeze({ metric: [1, 'm/s'], imperial: [2.2369362920544, 'mph'], digits: 1 }),
    'density-per-10000-km2': Object.freeze({ metric: [1, '/ 10,000 km²'], imperial: [2.589988110336, '/ 10,000 sq mi'], digits: 1 }),
    'lapse-c-km': Object.freeze({ metric: [1, '°C/km'], imperial: [0.54864, '°F/1,000 ft'], digits: 2 }),
    'mass-kg': Object.freeze({ metric: [1, 'kg'], imperial: [2.20462262184878, 'lb'], digits: 0 }),
    'volume-l': Object.freeze({ metric: [1, 'L'], imperial: [0.264172052358148, 'gal'], digits: 0 }),
    'mass-tonnes': Object.freeze({ metric: [1, 'tonnes'], imperial: [1.10231131092439, 'short tons'], digits: 1 }),
  });

  const METRIC_UNIT_KINDS = Object.freeze({
    km: 'distance-km',
    'km²': 'area-km2',
    m: 'length-m',
    '°C': 'temperature-c',
    C: 'temperature-c',
    mm: 'precipitation-mm',
    'mm/year': 'precipitation-mm-year',
    'km³': 'volume-km3',
    'm³/s': 'flow-m3s',
    'm³/day': 'volume-m3-day',
    'm/s': 'wind-ms',
    'C/km': 'lapse-c-km',
    '°C/km': 'lapse-c-km',
    kg: 'mass-kg',
    L: 'volume-l',
    tonnes: 'mass-tonnes',
  });

  function normalizeSystem(value) {
    return SYSTEMS.includes(value) ? value : METRIC;
  }

  function current() {
    try {
      return normalizeSystem(globalThis.document?.documentElement
        ?.getAttribute('data-unit-system'));
    } catch (_error) {
      return METRIC;
    }
  }

  function definition(kind) {
    return DEFINITIONS[kind] || null;
  }

  function convert(kind, value, system = current()) {
    if (value === null || value === undefined || value === '') return null;
    const amount = Number(value);
    const item = definition(kind);
    if (!item || !Number.isFinite(amount)) return null;
    const chosen = normalizeSystem(system);
    const converted = amount * item[chosen][0];
    return chosen === IMPERIAL && Number.isFinite(item.offset)
      ? converted + item.offset : converted;
  }

  function areaKm2(value, system = current()) {
    if (value === '' || value == null) return null;
    return Number(value) / convert('area-km2', 1, system);
  }

  function areaSymbol(system = current()) {
    return system === IMPERIAL ? 'mi²' : 'km²';
  }

  function unit(kind, system = current()) {
    const item = definition(kind);
    return item ? item[normalizeSystem(system)][1] : '';
  }

  /* A unit as a reader of the interface language writes it beside a
     figure: "Mio. km²", "m³/Tag". Symbols the catalogue does not hold (km,
     °C) are the same in every language. unit() stays the bare symbol. */
  function shownUnit(kind, system) {
    const symbol = unit(kind, system);
    return globalThis.AtlasInterfaceLanguage?.t?.(symbol) ?? symbol;
  }

  function number(kind, value, options = {}) {
    if (!['number', 'string'].includes(typeof value)
        || (typeof value === 'string' && !value.trim())) return '—';
    let amount = convert(kind, value, options.system);
    if (!Number.isFinite(amount)) return '—';
    const item = definition(kind);
    const digits = Number.isInteger(options.digits)
      ? Math.max(0, options.digits) : item.digits;
    // A value that rounds to zero is zero: -0.3 °C at whole degrees reads
    // "0", never "-0".
    if (Math.abs(amount) * 10 ** digits < 0.5) amount = 0;
    return (Formatting || globalThis.AtlasFormatting).number(amount, {
      minimumFractionDigits: options.fixed ? digits : 0,
      maximumFractionDigits: digits,
      useGrouping: options.grouping !== false,
    }, options.locale || (Formatting || globalThis.AtlasFormatting).numberLocale?.('en-US') || 'en-US');
  }

  function format(kind, value, options = {}) {
    const shown = number(kind, value, options);
    if (shown === '—') return shown;
    // A change that rounds to nothing is written 0, with no sign.
    return `${options.sign && Number(value) > 0 && /[1-9]/.test(shown) ? '+' : ''}${shown} ${
      shownUnit(kind, options.system)}`;
  }

  function range(kind, values, options = {}) {
    const list = Array.isArray(values) ? values : [];
    const shown = list.map(value => number(kind, value, options));
    if (!shown.length || shown.some(value => value === '—')) return '—';
    return `${shown.join(options.separator || '–')} ${shownUnit(kind, options.system)}`;
  }

  function kindForMetricUnit(value) {
    return METRIC_UNIT_KINDS[String(value || '').trim()] || null;
  }

  return {
    SYSTEMS,
    METRIC,
    IMPERIAL,
    DEFINITIONS,
    normalizeSystem,
    current,
    convert,
    areaKm2,
    areaSymbol,
    unit,
    number,
    format,
    range,
    kindForMetricUnit,
  };
}));

/*
 * CartoVox shared presentation formatting.
 *
 * This module is deliberately DOM-free. It uses the repository's supported
 * dual-loading contract: a classic browser script publishes one frozen
 * CartoVox* global, while CommonJS receives the same object for focused tests.
 * Existing controller-level helper names remain compatibility shims while
 * app.js is decomposed by domain.
 */
(function (root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFormatting = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;').replaceAll("'", '&#039;');
  }

  // Missing measurements are unknown, not zero. Keep that distinction at the
  // shared boundary so every domain renders archived/partial worlds honestly.
  function value(measurement, suffix = '') {
    return (measurement === null || measurement === undefined || measurement === '')
      ? '—' : `${measurement}${suffix}`;
  }

  // A no-break space, not U+202F: none of the bundled interface faces draw
  // U+202F, so it came from a fallback font and DM Mono columns lost their
  // fixed width. Every bundled face has U+00A0; DM Mono draws it a digit wide.
  const GROUP_SEPARATOR = '\u00a0';

  /* The locale a figure is written in. An interface in another language
     writes it the way its readers do (dateLocale: "13,3 km" in German);
     an English interface keeps `english`, the locale each caller already
     wrote in, so English figures stay exactly as they were. */
  function numberLocale(english) {
    const language = String(globalThis.__atlasInterfaceLanguage?.language?.() || 'en').toLowerCase();
    return language === 'en' ? english : dateLocale();
  }

  const DECIMAL_MARKS = new Map();
  function decimalMark(locale) {
    const key = String(locale || '');
    if (!DECIMAL_MARKS.has(key)) {
      let mark = '.';
      try {
        mark = new Intl.NumberFormat(locale || undefined).formatToParts(1.5)
          .find(part => part.type === 'decimal')?.value || '.';
      } catch (_error) { /* an unknown locale keeps the point */ }
      DECIMAL_MARKS.set(key, mark);
    }
    return DECIMAL_MARKS.get(key);
  }

  /* A figure written with toFixed ("-12 345.5") in the interface
     language's decimal mark. It runs after unsignedZero, which reads the
     point, so a rounded zero has already lost its sign. */
  function localDecimal(text) {
    const locale = numberLocale(null);
    if (locale === null) return text;
    const mark = decimalMark(locale);
    return mark === '.' ? text
      : String(text).replace(/^([+-]?[\d\u00a0]+)\.(\d+)$/, (_match, whole, fraction) => whole + mark + fraction);
  }

  // Presentation only: replace Intl's grouping parts, never decimal marks,
  // signs, unit text or scientific exponents. Raw value() stays suitable for
  // seeds, identifiers and authored strings. Without a locale, the
  // interface language's (numberLocale).
  function number(measurement, options = {}, locale = numberLocale(undefined)) {
    if (!['number', 'string'].includes(typeof measurement)
        || (typeof measurement === 'string' && !measurement.trim())
        || !Number.isFinite(Number(measurement))) return '—';
    const parts = new Intl.NumberFormat(locale, { useGrouping: true, ...options })
      .formatToParts(Number(measurement));
    // A figure that rounds to nothing has no sign.
    const nothing = !parts.some(part => ['integer', 'fraction'].includes(part.type)
      && /[1-9]/.test(part.value));
    return parts.filter(part => !(nothing && part.type === 'minusSign'))
      .map(part => part.type === 'group' ? GROUP_SEPARATOR : part.value).join('');
  }

  /* What a module wrote as value.toLocaleString('en-US', options): exactly
     that in an English interface ("2,000"), and in another language the
     house figure in its locale ("2 000", "13,3"). `english` is the locale
     the module wrote in; null for the device's own, toLocaleString(). */
  function localeString(measurement, options = {}, english = 'en-US') {
    const locale = numberLocale(null);
    const asWritten = () => measurement.toLocaleString(english ?? undefined, options);
    if (locale === null) return asWritten();
    const shown = number(measurement, options, locale);
    return shown === '—' ? asWritten() : shown;
  }

  /* "-0.00" says a reading is below zero when it rounds to nothing at all:
     a sea level, a temperature change or a drift shown as "-0" read as a
     small loss. A rounded zero is written without its sign. */
  function unsignedZero(text) {
    return /^-[0.]+$/.test(text) ? text.slice(1) : text;
  }

  function groupDecimal(text) {
    return String(text).replace(/^([+-]?)(\d+)(\.\d+)?$/, (_match, sign, integer, fraction) =>
      `${sign}${integer.replace(/\B(?=(\d{3})+(?!\d))/g, GROUP_SEPARATOR)}${fraction || ''}`);
  }

  function rounded(measurement, digits = 1, suffix = '') {
    if (measurement === null || measurement === undefined || measurement === ''
        || !['number', 'string'].includes(typeof measurement)
        || (typeof measurement === 'string' && !measurement.trim())
        || !Number.isFinite(Number(measurement))) {
      return '—';
    }
    return `${localDecimal(groupDecimal(unsignedZero(Number(measurement).toFixed(digits).replace(/\.0+$/, ''))))}${suffix}`;
  }

  // Interface words in the reader's language (web/interface-language.js),
  // English when no catalogue has loaded.
  const say = (key, values) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function duration(seconds) {
    const total = Math.max(0, Math.round(seconds));
    if (total < 60) return say('{seconds}s', { seconds: total });
    const minutes = Math.floor(total / 60);
    if (minutes < 60) {
      return say('{minutes}m {seconds}s', { minutes, seconds: String(total % 60).padStart(2, '0') });
    }
    return say('{hours}h {minutes}m', { hours: Math.floor(minutes / 60), minutes: String(minutes % 60).padStart(2, '0') });
  }

  function bytes(amount) {
    const value = Number(amount) || 0;
    if (value >= 1e9) return `${localDecimal((value / 1e9).toFixed(1))} GB`;
    if (value >= 1e6) return `${Math.round(value / 1e6)} MB`;
    if (value >= 1e3) return `${Math.round(value / 1e3)} KB`;
    return `${value} B`;
  }

  /* A fit-to-my-memory build's chosen grid and estimated peak, as the
     preflight line and the world's Build history say them. Unknown or
     unavailable fit data says nothing rather than inventing a grid. */
  function fitMemoryText(fit, t) {
    if (!fit || !fit.width || !fit.height) return '';
    const grid = `${fit.width} × ${fit.height}`;
    const peak = bytes(fit.estimate_bytes);
    if (fit.too_small) {
      return t('Fit to my memory: even the coarsest {grid} needs about {peak}; your {budget} budget is too small, so the coarsest grid stays.',
        { grid, peak, budget: bytes(fit.budget_bytes) });
    }
    return t('Fit to my memory: {grid} — {cells} cells, {kilometres} at the equator; about {peak} at peak.', {
      grid,
      cells: number(fit.cells),
      kilometres: `${number(fit.cell_km, { maximumFractionDigits: 1 })} km`,
      peak,
    });
  }

  function expiry(entry, locale) {
    const days = Number(entry?.expires_in_days);
    if (!Number.isFinite(days)) return say('expiry unknown', {});
    if (days <= 0) return say('expires today', {});
    if (days === 1) return say('expires tomorrow', {});
    const on = new Date(Number(entry.expires_at) * 1000);
    return say('expires in {days} days · {date}', { days, date: on.toLocaleDateString(locale ?? dateLocale()) });
  }

  /* The locale a date is written in: the interface language
     (web/interface-language.js), in the device's own regional form when the
     device speaks that language (de-AT for German), so "30 Oct 2026" reads
     "30. Okt. 2026" in a German interface on an English Mac. */
  function dateLocale() {
    const language = String(globalThis.__atlasInterfaceLanguage?.language?.() || '').toLowerCase();
    const device = String(globalThis.navigator?.language || '');
    if (!language || device.toLowerCase().split('-')[0] === language) return device || undefined;
    return language;
  }

  /* The paper a reader prints on: Letter where the interface's regional
     form is the United States, A4 everywhere else. The atlas and a new
     book both start from it, so they never disagree. */
  function paperSize(locale = dateLocale()) {
    let region = '';
    try {
      region = new Intl.Locale(String(locale || '')).region || '';
    } catch (_error) {
      region = String(locale || '').split('-')[1] || '';
    }
    return region.toUpperCase() === 'US' ? 'letter' : 'a4';
  }

  /* A saved moment as a reader of the interface language writes it. */
  function dateText(seconds, options = { dateStyle: 'medium' }, locale = dateLocale()) {
    const value = Number(seconds || 0);
    // A saved moment before 1973 is a missing one (an unset field read as a
    // few seconds after 1970 showed "31 Dec 1969"), not a date to print.
    if (!(value >= 1e8)) return '';
    const date = new Date(value * 1000);
    try {
      return new Intl.DateTimeFormat(locale, options).format(date);
    } catch (_error) {
      return date.toLocaleString();
    }
  }

  function dateStamp(seconds, locale, options) {
    const value = Number(seconds || 0);
    if (!value) return 'Unknown date';
    return dateText(value, options || { year: 'numeric', month: 'short', day: 'numeric' },
      locale || dateLocale());
  }

  function fixed(value, digits, suffix = '') {
    if (value === undefined || value === null || value === ''
        || !['number', 'string'].includes(typeof value)
        || (typeof value === 'string' && !value.trim()) || !Number.isFinite(Number(value))) {
      return '—';
    }
    return `${localDecimal(groupDecimal(unsignedZero(Number(value).toFixed(digits))))}${suffix}`;
  }

  function decimalStep(value, min) {
    return [value, min].some(n => (Number(n) && Math.abs(n) < .001)
      || Math.abs(n * 1000 - Math.round(n * 1000)) > 1e-6)
      ? 'any' : '0.001';
  }

  return {
    decimalStep,
    escapeHtml,
    value,
    number,
    numberLocale,
    decimalMark,
    localDecimal,
    localeString,
    rounded,
    duration,
    bytes,
    fitMemoryText,
    expiry,
    dateLocale,
    paperSize,
    dateText,
    dateStamp,
    fixed,
  };
}));

/*
 * Atlas Studio shared presentation formatting.
 *
 * This module is deliberately DOM-free. It uses the repository's supported
 * dual-loading contract: a classic browser script publishes one frozen
 * Atlas* global, while CommonJS receives the same object for focused tests.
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

  function rounded(measurement, digits = 1, suffix = '') {
    if (measurement === null || measurement === undefined || measurement === '') {
      return '—';
    }
    return `${Number(measurement).toFixed(digits).replace(/\.0+$/, '')}${suffix}`;
  }

  function duration(seconds) {
    const total = Math.max(0, Math.round(seconds));
    if (total < 60) return `${total}s`;
    const minutes = Math.floor(total / 60);
    if (minutes < 60) {
      return `${minutes}m ${String(total % 60).padStart(2, '0')}s`;
    }
    return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, '0')}m`;
  }

  function bytes(amount) {
    const value = Number(amount) || 0;
    if (value >= 1e9) return `${(value / 1e9).toFixed(1)} GB`;
    if (value >= 1e6) return `${Math.round(value / 1e6)} MB`;
    if (value >= 1e3) return `${Math.round(value / 1e3)} KB`;
    return `${value} B`;
  }

  function expiry(entry, locale) {
    const days = Number(entry?.expires_in_days);
    if (!Number.isFinite(days)) return 'expiry unknown';
    if (days <= 0) return 'expires today';
    if (days === 1) return 'expires tomorrow';
    const on = new Date(Number(entry.expires_at) * 1000);
    return `expires in ${days} days · ${on.toLocaleDateString(locale)}`;
  }

  function dateStamp(seconds, locale, options) {
    const value = Number(seconds || 0);
    if (!value) return 'Unknown date';
    return new Date(value * 1000).toLocaleDateString(locale, options || {
      year: 'numeric', month: 'short', day: 'numeric',
    });
  }

  function fixed(value, digits, suffix = '') {
    if (value === undefined || value === null || !Number.isFinite(Number(value))) {
      return '—';
    }
    return `${Number(value).toFixed(digits)}${suffix}`;
  }

  return {
    escapeHtml,
    value,
    rounded,
    duration,
    bytes,
    expiry,
    dateStamp,
    fixed,
  };
}));

/*
 * CartoVox dashboard map-density policy.
 *
 * Kept free of DOM access so the Auto/DPR and filter-compatibility rules can
 * run under Node as well as in the browser. The renderer still owns what a
 * scale means; this module only chooses one of the scales advertised by the
 * map catalogue.
 */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapDensity = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const AUTO_DOWNSHIFT_RATIO = 0.9;

  function normaliseScales(values) {
    return Array.from(new Set((Array.isArray(values) ? values : [])
      .map(Number)
      .filter(value => Number.isInteger(value) && value > 0)))
      .sort((left, right) => left - right);
  }

  function requiredScaleRatio(options = {}) {
    const viewportWidth = Math.max(0, Number(options.viewportWidth) || 0);
    const mapZoom = Math.max(0, Number(options.mapZoom) || 0);
    const devicePixelRatio = Math.max(
      1, Number(options.devicePixelRatio) || 1);
    const simulationWidth = Math.max(
      1, Number(options.simulationWidth) || 1);
    return viewportWidth * mapZoom * devicePixelRatio / simulationWidth;
  }

  /**
   * Smallest advertised scale that covers the display demand. Upshifts happen
   * at the exact boundary; downshifts wait until demand is ten percent below
   * the previous boundary so trackpads cannot alternate requests at one zoom.
   */
  function autoScale(options = {}) {
    const scales = normaliseScales(options.supportedScales);
    if (!scales.length) return null;
    const demand = requiredScaleRatio(options);
    let candidate = scales.find(scale => scale >= demand);
    if (candidate == null) candidate = scales[scales.length - 1];

    const current = Number(options.currentScale);
    const currentIndex = scales.indexOf(current);
    if (currentIndex > 0 && candidate < current) {
      const lowerBoundary = scales[currentIndex - 1];
      const downshiftRatio = Number.isFinite(Number(options.downshiftRatio))
        ? Number(options.downshiftRatio) : AUTO_DOWNSHIFT_RATIO;
      if (demand > lowerBoundary * downshiftRatio) return current;
    }
    return candidate;
  }

  function scaledUrl(endpoint, view, scale, variant = null, sourceUrl = null) {
    if (!endpoint || !view || !Number.isInteger(Number(scale))) return null;
    const isAbsolute = /^[a-z][a-z0-9+.-]*:/i.test(String(endpoint));
    const url = new URL(String(endpoint), 'http://atlas.local');
    if (sourceUrl) {
      const source = new URL(String(sourceUrl), 'http://atlas.local');
      source.searchParams.forEach((value, key) => {
        url.searchParams.set(key, value);
      });
    }
    url.searchParams.set('view', String(view));
    url.searchParams.set('scale', String(Number(scale)));
    if (variant) url.searchParams.set('variant', String(variant));
    return isAbsolute ? url.href : `${url.pathname}${url.search}`;
  }

  function honestySummary(options = {}) {
    const drawingWidth = Math.round(Number(options.drawingWidth));
    const drawingHeight = Math.round(Number(options.drawingHeight));
    const simulationWidth = Math.round(Number(options.simulationWidth));
    const simulationHeight = Math.round(Number(options.simulationHeight));
    const kmPerCell = Number(options.kmPerCell);
    const distancePerCell = options.distancePerCell != null
      && options.distancePerCell !== ''
      && Number.isFinite(Number(options.distancePerCell))
      ? Number(options.distancePerCell) : kmPerCell;
    const distanceUnit = String(options.distanceUnit || 'km');
    const parts = [];
    if (options.vector) {
      parts.push(t('Vector drawing'));
    } else if (drawingWidth > 0 && drawingHeight > 0) {
      parts.push(t('{width} × {height} drawing', { width: drawingWidth, height: drawingHeight }));
    } else {
      parts.push(t('Drawing dimensions unavailable'));
    }
    if (simulationWidth > 0 && simulationHeight > 0) {
      parts.push(t('{width} × {height} simulation', { width: simulationWidth, height: simulationHeight }));
    } else {
      parts.push(t('simulation grid unavailable'));
    }
    if (Number.isFinite(distancePerCell) && distancePerCell > 0) {
      parts.push(t('~{distance} {unit}/cell', { distance: localeNumber(distancePerCell, {
        maximumFractionDigits: 1,
      }), unit: distanceUnit }));
    }
    return parts.join(' · ');
  }

  return {
    AUTO_DOWNSHIFT_RATIO,
    normaliseScales,
    requiredScaleRatio,
    autoScale,
    scaledUrl,
    honestySummary,
  };
}));

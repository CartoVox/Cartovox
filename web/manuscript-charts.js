/* Manuscript charts: small SVG figures for the Insights panel.

   Pure string builders, no DOM. Every chart is a single series in the
   accent hue (magnitude, not identity), so no legend is needed: the title
   names the series. Marks are thin, data-ends rounded 4px, grid and axes
   recessive; every bar carries a <title> for hover and the table beside
   the chart is the accessible view. Colours come from theme tokens through
   the .ms-chart classes in manuscript-insights.css, never inline. */
(function attachAtlasManuscriptCharts(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptCharts = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptChartsModule() {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function nice(max) {
    if (max <= 0) return 1;
    const power = 10 ** Math.floor(Math.log10(max));
    const unit = max / power;
    const step = unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 5 ? 5 : 10;
    return step * power;
  }

  /* Gridlines from 0 to a round top. Counts of whole things (sentences,
     scenes) step in whole numbers: a top of 5 read 1.25, 2.5, 3.75. */
  function ticks(max, count = 4, whole = false) {
    const top = nice(max);
    let step = top / count;
    if (whole && !Number.isInteger(step)) {
      step = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].find(size => top % size === 0 && top / size <= count + 1) || 1;
    }
    const rows = [];
    for (let value = 0; value <= top + 1e-9; value += step) rows.push(value);
    return { top, rows };
  }

  /* A vertical bar with a 4px rounded top, anchored to the baseline. */
  function barPath(x, y, width, height) {
    const r = Math.min(4, width / 2, height);
    if (height <= 0) return '';
    return `M${x},${y + height} V${y + r} Q${x},${y} ${x + r},${y} H${x + width - r} Q${x + width},${y} ${x + width},${y + r} V${y + height} Z`;
  }

  function fmt(value, format) {
    if (format === 'percent') return `${deviceNumber(Number(value), { maximumFractionDigits: 1 })}%`;
    return deviceNumber(Number(value));
  }

  /* Column chart: one bar per row, e.g. the sentence-length tiers. */
  function columns({ rows = [], width = 520, height = 220, title = '', format = 'number', valueKey = 'value', labelKey = 'label', id = '' } = {}) {
    const pad = { top: title ? 30 : 12, right: 12, bottom: 30, left: 44 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;
    const max = Math.max(0, ...rows.map(row => Number(row[valueKey]) || 0));
    const whole = format === 'number' && rows.every(row => Number.isInteger(Number(row[valueKey]) || 0));
    const { top, rows: gridRows } = ticks(max, 4, whole);
    const slot = rows.length ? plotW / rows.length : plotW;
    const barW = Math.max(6, Math.min(48, slot * 0.6));
    const parts = [];
    parts.push(`<svg class="ms-chart" viewBox="0 0 ${width} ${height}" role="img" aria-labelledby="${esc(id)}-title" preserveAspectRatio="xMidYMid meet">`);
    parts.push(`<title id="${esc(id)}-title">${esc(title || t('Chart'))}</title>`);
    if (title) parts.push(`<text class="ms-chart-title" x="${pad.left}" y="18">${esc(title)}</text>`);
    for (const tick of gridRows) {
      const y = pad.top + plotH - (top ? tick / top * plotH : 0);
      parts.push(`<line class="ms-chart-grid" x1="${pad.left}" x2="${width - pad.right}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}"></line>`);
      parts.push(`<text class="ms-chart-tick" x="${pad.left - 6}" y="${(y + 3).toFixed(1)}" text-anchor="end">${esc(fmt(tick, format))}</text>`);
    }
    rows.forEach((row, index) => {
      const value = Number(row[valueKey]) || 0;
      const h = top ? value / top * plotH : 0;
      const x = pad.left + slot * index + (slot - barW) / 2;
      const y = pad.top + plotH - h;
      parts.push(`<g class="ms-chart-mark"><path class="ms-chart-bar" d="${barPath(x, y, barW, h)}"></path>`
        + `<rect class="ms-chart-hit" x="${(pad.left + slot * index).toFixed(1)}" y="${pad.top}" width="${slot.toFixed(1)}" height="${plotH}"></rect>`
        + `<title>${esc(row[labelKey])}: ${esc(fmt(value, format))}${row.share !== undefined && format !== 'percent' ? ` (${esc(fmt(row.share, 'percent'))})` : ''}</title>`
        + (value && rows.length <= 8 ? `<text class="ms-chart-value" x="${(x + barW / 2).toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle">${esc(fmt(value, format))}</text>` : '')
        + '</g>');
      parts.push(`<text class="ms-chart-label" x="${(pad.left + slot * index + slot / 2).toFixed(1)}" y="${height - 10}" text-anchor="middle">${esc(row[labelKey])}</text>`);
    });
    parts.push(`<line class="ms-chart-axis" x1="${pad.left}" x2="${width - pad.right}" y1="${pad.top + plotH}" y2="${pad.top + plotH}"></line>`);
    parts.push('</svg>');
    return parts.join('');
  }

  /* Ranked horizontal bars: dialogue tags, reused words. */
  function ranked({ rows = [], width = 520, rowHeight = 22, title = '', format = 'number', valueKey = 'value', labelKey = 'label', id = '', labelWidth = 120 } = {}) {
    const pad = { top: title ? 30 : 8, right: 56, bottom: 8, left: labelWidth };
    const height = pad.top + pad.bottom + rows.length * rowHeight;
    const plotW = width - pad.left - pad.right;
    const max = Math.max(0, ...rows.map(row => Number(row[valueKey]) || 0));
    const parts = [];
    parts.push(`<svg class="ms-chart ms-chart-ranked" viewBox="0 0 ${width} ${height}" role="img" aria-labelledby="${esc(id)}-title" preserveAspectRatio="xMidYMin meet">`);
    parts.push(`<title id="${esc(id)}-title">${esc(title || t('Ranked chart'))}</title>`);
    if (title) parts.push(`<text class="ms-chart-title" x="0" y="18">${esc(title)}</text>`);
    rows.forEach((row, index) => {
      const value = Number(row[valueKey]) || 0;
      const w = max ? value / max * plotW : 0;
      const y = pad.top + index * rowHeight;
      const barH = Math.max(4, rowHeight - 8);
      const r = Math.min(4, barH / 2, w);
      const path = w > 0 ? `M${pad.left},${y + 4} H${pad.left + w - r} Q${pad.left + w},${y + 4} ${pad.left + w},${y + 4 + r} V${y + 4 + barH - r} Q${pad.left + w},${y + 4 + barH} ${pad.left + w - r},${y + 4 + barH} H${pad.left} Z` : '';
      parts.push(`<g class="ms-chart-mark">`
        + `<text class="ms-chart-label" x="${pad.left - 8}" y="${(y + rowHeight / 2 + 4).toFixed(1)}" text-anchor="end">${esc(row[labelKey])}</text>`
        + `<path class="ms-chart-bar" d="${path}"></path>`
        + `<text class="ms-chart-value" x="${(pad.left + w + 6).toFixed(1)}" y="${(y + rowHeight / 2 + 4).toFixed(1)}">${esc(fmt(value, format))}${row.share !== undefined ? ` · ${esc(fmt(row.share, 'percent'))}` : ''}</text>`
        + `<rect class="ms-chart-hit" x="0" y="${y}" width="${width}" height="${rowHeight}"></rect>`
        + `<title>${esc(row[labelKey])}: ${esc(fmt(value, format))}</title></g>`);
    });
    parts.push('</svg>');
    return parts.join('');
  }

  /* A strip of tiny tier histograms, one per chapter, so a monotonous
     chapter stands out beside its neighbours. */
  function smallMultiples({ items = [], width = 84, height = 40, tiers = [] } = {}) {
    return items.map(item => {
      const max = Math.max(1, ...item.values);
      const slot = width / item.values.length;
      const bars = item.values.map((value, index) => {
        const h = value / max * (height - 4);
        const x = slot * index + slot * 0.2;
        return `<path class="ms-chart-bar" d="${barPath(x, height - h, slot * 0.6, h)}"><title>${esc(tiers[index] || index)}: ${esc(fmt(value))}</title></path>`;
      }).join('');
      return `<figure class="ms-chart-small"><svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(item.label)}">${bars}</svg><figcaption>${esc(item.label)}</figcaption></figure>`;
    }).join('');
  }

  return Object.freeze({ columns, ranked, smallMultiples, barPath, nice });
}));

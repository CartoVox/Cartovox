/* Multi-track horizontal timeline: zoomable from millennia down to days,
 * unifying Chronicle lifelines and Manuscript chapters across 6 swimlanes (the author's cities among them)
 * (realms, wars, characters, faiths, book chapters), with character ages,
 * causal link arrows, and impossibility checks.
 * Loaded with the world workspace (zero Library startup bytes).
 */
(function attachAtlasMultitrackTimeline(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMultitrackTimeline = api;
  if (root?.document && typeof module === 'undefined') {
    const start = () => api.init(root.document);
    if (root.document.readyState === 'loading') root.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function multitrackTimelineModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;',
    }[ch]));
  }

  function activeWorldId() {
    const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
    return held?.activeWorldId || '';
  }

  /* A history year as the world's calendar writes it (web/world-calendar.js,
     FK-12): "1204 TA"; with no eras set, the year as it is. */
  const calendar = () => globalThis.AtlasWorldCalendar;
  const calendarYear = year => calendar()?.year?.(year) ?? year;

  function inCalendar(body) {
    const told = calendar()?.told;
    if (!told) return body;
    const row = (item, field) => (item.dated?.[field] ? { ...item, [field]: told(item, field) } : item);
    return {
      ...body,
      items: (body.items || []).map(item => {
        const said = row(item, 'title');
        return said.kind === 'event' && said.subtitle
          ? { ...said, subtitle: calendar().eraTitle?.(said.subtitle) ?? said.subtitle } : said;
      }),
      impossibilities: (body.impossibilities || []).map(issue => row(issue, 'message')),
    };
  }

  /* An axis tick: "Y200" (or "1204 TA" in the world's calendar), with its
     month or day when zoomed close. */
  function formatAxisTick(year, spanYears, yearDays, written = calendarYear) {
    const mark = whole => {
      const shown = written(whole);
      return shown === whole || shown === String(whole) ? `Y${whole}` : String(shown);
    };
    if (spanYears <= 0.2) {
      const whole = Math.floor(year);
      const day = Math.max(1, Math.round((year - whole) * yearDays) + 1);
      return `${mark(whole)} d${day}`;
    }
    if (spanYears <= 10) {
      const whole = Math.floor(year);
      const month = Math.min(12, Math.max(1, Math.floor((year - whole) * 12) + 1));
      return `${mark(whole)} m${month}`;
    }
    return mark(Math.round(year));
  }


  /* ---- Layout: what a track can show at this zoom, readably. ----
     A run of Living History files hundreds of events and a hundred realms.
     Drawn one box per item they were slivers cut mid-word. Now a span wide
     enough to see is a bar in a packed row (realms first), the rest are dots
     gathered into a counted cluster where they crowd, and a name is drawn
     whole or not at all. Pure, so tests can lay out a run without a page. */
  const LAYOUT = Object.freeze({
    pad: 8, barH: 14, rowGap: 4, dotRow: 16, labelRow: 14,
    clusterPx: 28, pill: 22, spanMinPx: 6, maxSpanRows: 10, maxLabelRows: 2, labelGap: 8,
  });

  function approxWidth(text) { return String(text).length * 6; }

  /* An era's name in its strip, whole: its title, or the name after the
     title's years ("Years 200–299: The Red Cough of Seladolen" reads "The Red
     Cough of Seladolen"), or its years; '' when not even those fit. A run's
     later eras, named after their plagues, were left as blank boxes. */
  function eraLabel(title, years, room, measure = approxWidth) {
    const text = String(title || '');
    const named = text.includes(': ') ? text.slice(text.indexOf(': ') + 2) : '';
    return [text, named, String(years || '')].find(label => label && measure(label) <= room) || '';
  }

  function layoutLane(items, {xOf, plotLeft, plotRight, measure = approxWidth, expanded = false} = {}) {
    const L = LAYOUT;
    const visible = items.filter(item => xOf(item.end_year) >= plotLeft - 2 && xOf(item.start_year) <= plotRight + 2);
    const spans = [], points = [];
    for (const item of visible) {
      const x1 = xOf(item.start_year), x2 = xOf(item.end_year);
      const isSpan = item.kind === 'realm' || item.kind === 'era' ? x2 - x1 >= 2 : x2 - x1 >= L.spanMinPx;
      (isSpan ? spans : points).push({item, x1: Math.max(plotLeft, x1), x2: Math.min(plotRight, x2)});
    }
    // Realms (and eras) claim rows before an event long enough to be a bar;
    // the ones that rose or fell in view before those that stood throughout.
    const rank = row => (row.item.kind === 'era' ? 0 : row.item.kind === 'realm' ? 1 : 2);
    const changes = row => (row.item.founded_year != null || row.item.ended_year != null ? 0 : 1);
    spans.sort((a, b) => rank(a) - rank(b) || changes(a) - changes(b) || a.x1 - b.x1
      || String(a.item.title).localeCompare(String(b.item.title)));
    const rows = [];
    const bars = [];
    let hiddenSpans = 0;
    const rowCap = expanded ? Infinity : L.maxSpanRows;
    for (const span of spans) {
      const width = measure(span.item.title);
      const inside = span.x2 - span.x1 >= width + 12;
      const outsideEnd = span.x2 + 4 + width;
      const showLabel = inside || outsideEnd <= plotRight;
      const reserve = Math.max(span.x2, showLabel && !inside ? outsideEnd : span.x2) + L.labelGap;
      let row = rows.findIndex(end => end <= span.x1);
      if (row < 0) {
        if (rows.length >= rowCap) { hiddenSpans += 1; continue; }
        row = rows.length; rows.push(0);
      }
      rows[row] = reserve;
      bars.push({...span, row, label: showLabel ? (inside ? 'inside' : 'after') : null, width});
    }
    // Dots: neighbours closer than a dot's reach gather into one counted
    // cluster, which zooms in when chosen.
    points.sort((a, b) => a.x1 - b.x1);
    const marks = [];
    for (const point of points) {
      const x = point.x1;
      const last = marks[marks.length - 1];
      if (last && x - last.x0 <= L.clusterPx) {
        last.items.push(point.item); last.x1 = x;
      } else marks.push({x0: x, x1: x, items: [point.item]});
    }
    const labelRows = [];
    for (const mark of marks) {
      mark.cluster = mark.items.length > 1;
      // A cluster's pill sits in its own slot, so neighbours never touch.
      mark.x = mark.cluster ? Math.min(plotRight - L.pill / 2, mark.x0 + L.pill / 2) : mark.x0;
      mark.label = null;
      if (mark.cluster) continue;
      const width = measure(mark.items[0].title);
      const left = mark.x - 4;
      if (left + width > plotRight) continue;
      let row = labelRows.findIndex(end => end <= left);
      if (row < 0) {
        if (labelRows.length >= L.maxLabelRows) continue;
        row = labelRows.length; labelRows.push(0);
      }
      labelRows[row] = left + width + L.labelGap;
      mark.label = {row, x: left, width};
    }
    const spanH = rows.length ? rows.length * (L.barH + L.rowGap) : 0;
    const pointH = marks.length ? L.dotRow + labelRows.length * L.labelRow : 0;
    const height = Math.max(44, L.pad * 2 + spanH + (spanH && pointH ? L.rowGap : 0) + pointH + (hiddenSpans ? L.labelRow : 0));
    return {bars, marks, spanRows: rows.length, labelRows: labelRows.length, hiddenSpans, spanH, height};
  }

  function init(doc) {
    if (!doc || doc.__atlasMultitrackTimeline) return;
    const trigger = doc.getElementById('btn-open-multitrack-timeline');
    const dialog = doc.getElementById('multitrack-timeline-dialog');
    if (!trigger || !dialog) return;
    doc.__atlasMultitrackTimeline = true;

    const closeBtn = doc.getElementById('mt-close');
    const scaleSel = doc.getElementById('mt-scale');
    const zoomInBtn = doc.getElementById('mt-zoom-in');
    const zoomOutBtn = doc.getElementById('mt-zoom-out');
    const fitBtn = doc.getElementById('mt-zoom-fit');
    const lanesBar = doc.getElementById('mt-lane-toggles');
    const canvas = doc.getElementById('mt-canvas');
    const svg = doc.getElementById('mt-svg');
    const linkSource = doc.getElementById('mt-link-source');
    const linkTarget = doc.getElementById('mt-link-target');
    const linkLabel = doc.getElementById('mt-link-label');
    const addLinkBtn = doc.getElementById('mt-add-link');
    const issuesList = doc.getElementById('mt-impossibilities');
    const statusEl = doc.getElementById('mt-status');

    // What the server answered, and the same with every year its sentences
    // name in the world's calendar, made again when that changes.
    let answer = null;
    let data = { swimlanes: [], scales: [], year_days: 365, span: { min_year: 0, max_year: 100 }, items: [], links: [], impossibilities: [] };
    let enabledLanes = new Set(['realms', 'wars', 'characters', 'faiths', 'chapters', 'cities']);
    let viewStart = 0;
    let viewSpan = 100;
    let highlightIds = new Set();
    let selectedId = '', selectionWorld = '';
    let loadVersion = 0;
    const expandedLanes = new Set();
    const selectionEl = doc.getElementById('mt-selection');

    function fitAll() {
      const minY = Number(data.span?.min_year ?? 0);
      const maxY = Number(data.span?.max_year ?? 100);
      const span = Math.max(0.05, maxY - minY);
      viewStart = minY - span * 0.05;
      viewSpan = span * 1.1;
      render();
    }

    function applyScale(scaleId) {
      const found = (data.scales || []).find(s => s.id === scaleId);
      if (!found) return;
      const center = viewStart + viewSpan / 2;
      viewSpan = Math.max(0.02, Number(found.span_years) || 10);
      viewStart = center - viewSpan / 2;
      render();
    }

    function renderLaneToggles() {
      if (!lanesBar) return;
      lanesBar.replaceChildren();
      for (const lane of data.swimlanes || []) {
        const label = doc.createElement('label');
        label.className = 'mt-lane-toggle';
        const cb = doc.createElement('input');
        cb.type = 'checkbox';
        cb.checked = enabledLanes.has(lane.id);
        cb.setAttribute('data-mt-lane-toggle', lane.id);
        cb.addEventListener('change', () => {
          if (cb.checked) enabledLanes.add(lane.id);
          else enabledLanes.delete(lane.id);
          render();
        });
        label.append(cb, doc.createTextNode(' ' + t(lane.label)));
        lanesBar.append(label);
      }
    }

    function syncLinkSelectors() {
      // Each entry is prefixed with its track's name, not the track's id.
      const laneNames = new Map((data.swimlanes || []).map(lane => [lane.id, t(lane.label)]));
      const none = !(data.items || []).length;
      for (const sel of [linkSource, linkTarget]) {
        if (!sel) continue;
        const prev = sel.value;
        const options = doc.createDocumentFragment();
        for (const item of data.items || []) {
          const opt = doc.createElement('option');
          opt.value = item.id;
          opt.textContent = `${laneNames.get(item.lane) || item.lane} · ${item.title}`;
          options.append(opt);
        }
        sel.replaceChildren(options);
        if ([...sel.options].some(o => o.value === prev)) sel.value = prev;
        sel.disabled = none;
      }
      // Two empty lists cannot be linked; say why instead of offering it.
      if (addLinkBtn) {
        addLinkBtn.disabled = none;
        if (none) addLinkBtn.dataset.disabledReason = t('Nothing on the tracks has a year yet.');
        else delete addLinkBtn.dataset.disabledReason;
      }
    }

    function renderIssues() {
      if (!issuesList) return;
      issuesList.replaceChildren();
      const rows = data.impossibilities || [];
      if (!rows.length) {
        const li = doc.createElement('li');
        li.className = 'side-note';
        li.textContent = t('No timeline impossibilities detected.');
        issuesList.append(li);
        return;
      }
      for (const issue of rows) {
        const li = doc.createElement('li');
        li.className = 'mt-issue-row';
        const btn = doc.createElement('button');
        btn.type = 'button';
        btn.className = 'btn btn-ghost btn-sm mt-issue-btn';
        btn.textContent = issue.message;
        btn.addEventListener('click', () => {
          highlightIds = new Set(issue.item_ids || []);
          const matched = (data.items || []).filter(it => highlightIds.has(it.id));
          if (matched.length) {
            const lo = Math.min(...matched.map(m => m.start_year));
            const hi = Math.max(...matched.map(m => m.end_year));
            const span = Math.max(0.1, hi - lo);
            viewStart = lo - span * 0.4;
            viewSpan = span * 1.8;
          }
          render();
        });
        li.append(btn);
        issuesList.append(li);
      }
    }

    /* Text widths in the board's own units: the SVG's viewBox is its
       rendered width, so a measured name is the width it is drawn at. */
    let measureCtx = null, measureFont = '';
    const widths = new Map();
    function resetWidths() { measureFont = ''; widths.clear(); }
    doc.fonts?.addEventListener?.('loadingdone', resetWidths);
    doc.defaultView?.addEventListener?.('atlas:preferences-changed', resetWidths);
    function measurer() {
      if (!measureFont && svg) {
        const probe = doc.createElementNS?.('http://www.w3.org/2000/svg', 'text');
        if (probe) {
          probe.setAttribute('class', 'mt-label');
          svg.append(probe);
          const style = doc.defaultView?.getComputedStyle?.(probe);
          measureFont = style ? `${style.fontWeight} ${style.fontSize} ${style.fontFamily}` : '';
          probe.remove();
        }
      }
      if (!measureCtx) measureCtx = doc.createElement('canvas')?.getContext?.('2d') || null;
      if (!measureCtx || !measureFont) return approxWidth;
      measureCtx.font = measureFont;
      return text => {
        const key = String(text);
        if (!widths.has(key)) widths.set(key, Math.ceil(measureCtx.measureText(key).width));
        return widths.get(key);
      };
    }

    function yearsText(item) {
      const from = Math.round(item.start_year);
      const to = Math.round(item.end_year) - (item.kind === 'realm' ? 1 : 0);
      if (to - from <= (item.kind === 'realm' ? 0 : 1)) return t('Year {year}', {year: calendarYear(from)});
      // In the world's calendar one era's mark is written once: "1204–1300 TA".
      if (calendar()?.eras?.().length) return t('Years {span}', {span: calendar().span(from, to)});
      return t('Years {from}–{to}', {from, to});
    }

    function zoomTo(lo, hi) {
      const span = Math.max(0.05, hi - lo);
      viewStart = lo - span * 0.25;
      viewSpan = span * 1.5;
      render();
    }

    function render(updateSelection = true) {
      if (!svg) return;
      const lanes = (data.swimlanes || []).filter(l => enabledLanes.has(l.id));
      const labelW = 136;
      const totalW = Math.max(720, Math.round(canvas?.clientWidth || 0) || 940);
      const plotW = totalW - labelW - 24;
      const plotLeft = labelW + 2, plotRight = labelW + plotW;
      const headerH = 38;
      const xOf = yr => labelW + ((yr - viewStart) / Math.max(0.001, viewSpan)) * plotW;
      const measure = measurer();
      const L = LAYOUT;

      const parts = [
        '<defs><marker id="mt-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        + '<path d="M0,1 L9,5 L0,9 z" class="mt-arrow-head"/></marker></defs>',
      ];
      const laneIndex = new Map(lanes.map((l, idx) => [l.id, idx]));
      const byLane = new Map(lanes.map(l => [l.id, []]));
      // Eras run across every track: a strip under the years, not rows of
      // the Realms track (they were in it, and pushed its realms down).
      const eras = [];
      for (const item of data.items || []) {
        if (item.kind === 'era') { if (laneIndex.has(item.lane)) eras.push(item); }
        else byLane.get(item.lane)?.push(item);
      }
      const eraH = eras.length ? 24 : 0;
      const laid = lanes.map(lane => layoutLane(byLane.get(lane.id), {
        xOf, plotLeft, plotRight, measure, expanded: expandedLanes.has(lane.id)}));
      const tops = [];
      let y = headerH + eraH;
      laid.forEach(box => { tops.push(y); y += box.height; });
      const totalH = y + 18;
      svg.setAttribute('viewBox', `0 0 ${totalW} ${totalH}`);

      // Axis ticks
      const tickCount = Math.max(4, Math.min(10, Math.floor(plotW / 110)));
      for (let i = 0; i <= tickCount; i += 1) {
        const yr = viewStart + (viewSpan * i) / tickCount;
        const x = Math.round(xOf(yr));
        parts.push(`<line class="mt-grid-line" x1="${x}" y1="${headerH - 8}" x2="${x}" y2="${totalH - 10}"/>`);
        parts.push(`<text class="mt-axis-label" x="${x}" y="20" text-anchor="middle">${esc(formatAxisTick(yr, viewSpan, data.year_days || 365))}</text>`);
      }

      const flaggedIds = new Set((data.impossibilities || []).flatMap(im => im.item_ids || []));
      const itemPos = new Map();
      const selectable = (item, cls, inner, extra = '') => `<g class="mt-item ${cls} is-${esc(item.lane)}${item.kind ? ` is-kind-${esc(item.kind)}` : ''}`
        + `${highlightIds.has(item.id) || flaggedIds.has(item.id) ? ' is-flagged' : ''}${item.id === selectedId ? ' is-selected' : ''}"`
        + ` data-mt-item="${esc(item.id)}" tabindex="0" role="button" aria-pressed="${item.id === selectedId}"${extra}>`
        + `<title>${esc(`${item.title} · ${yearsText(item)}${item.subtitle ? ' · ' + (item.lane === 'cities' ? item.subtitle : t(item.subtitle)) : ''}`)}</title>${inner}</g>`;

      for (const held of eras) {
        // Living History's "Years 0–99: …" titles in the world's calendar.
        const era = {...held, title: calendar()?.eraTitle?.(held.title) ?? held.title};
        const x1 = Math.max(plotLeft, xOf(era.start_year)), x2 = Math.min(plotRight, xOf(era.end_year));
        if (x2 - x1 < 2) continue;
        const label = eraLabel(era.title, yearsText(era), x2 - x1 - 12, measure);
        itemPos.set(era.id, {cx: x1 + 8, cy: headerH + 10});
        parts.push(selectable(era, 'mt-bar mt-era',
          `<rect x="${x1}" y="${headerH}" width="${x2 - x1 - 1}" height="20" rx="2"/>`
          + (label ? `<text class="mt-label is-inside" x="${x1 + 6}" y="${headerH + 14}">${esc(label)}</text>` : '')));
      }

      lanes.forEach((lane, idx) => {
        const top = tops[idx], box = laid[idx];
        parts.push(`<rect class="mt-lane-bg${idx % 2 ? ' is-alt' : ''}" x="0" y="${top}" width="${totalW}" height="${box.height}"/>`);
        parts.push(`<line class="mt-lane-sep" x1="0" y1="${top}" x2="${totalW}" y2="${top}"/>`);
        parts.push(`<text class="mt-lane-label" x="12" y="${top + 20}">${esc(t(lane.label))}</text>`);
        // Bars, a row each where they would overlap.
        for (const bar of box.bars) {
          const by = top + L.pad + bar.row * (L.barH + L.rowGap);
          const width = Math.max(2, bar.x2 - bar.x1);
          const label = bar.label === 'inside'
            ? `<text class="mt-label is-inside" x="${bar.x1 + 6}" y="${by + L.barH - 3}">${esc(bar.item.title)}</text>`
            : bar.label === 'after' ? `<text class="mt-label" x="${bar.x2 + 4}" y="${by + L.barH - 3}">${esc(bar.item.title)}</text>` : '';
          itemPos.set(bar.item.id, {cx: bar.x1 + Math.min(width, 24) / 2, cy: by + L.barH / 2});
          parts.push(selectable(bar.item, 'mt-bar',
            `<rect x="${bar.x1}" y="${by}" width="${width}" height="${L.barH}" rx="3"/>${label}`));
        }
        if (box.hiddenSpans) {
          parts.push(`<g class="mt-more" data-mt-expand="${esc(lane.id)}" tabindex="0" role="button">`
            + `<text x="${plotLeft + 4}" y="${top + L.pad + box.spanH + L.labelRow - 3}">${esc(t('{count} more · show all', {count: box.hiddenSpans}))}</text></g>`);
        } else if (expandedLanes.has(lane.id) && box.spanRows > L.maxSpanRows) {
          parts.push(`<g class="mt-more" data-mt-collapse="${esc(lane.id)}" tabindex="0" role="button">`
            + `<text x="12" y="${top + 38}">${esc(t('Show fewer'))}</text></g>`);
        }
        // Dots and counted clusters, then the names that fit whole.
        const dotY = top + L.pad + box.spanH + (box.spanH ? L.rowGap : 0) + (box.hiddenSpans ? L.labelRow : 0) + L.dotRow / 2;
        for (const mark of box.marks) {
          if (mark.cluster) {
            const count = String(mark.items.length);
            const w = Math.max(18, Math.min(L.pill, measure(count) + 8));
            const lo = Math.min(...mark.items.map(row => row.start_year));
            const hi = Math.max(...mark.items.map(row => row.end_year));
            for (const row of mark.items) itemPos.set(row.id, {cx: mark.x, cy: dotY});
            const hasSelected = mark.items.some(row => row.id === selectedId);
            parts.push(`<g class="mt-cluster is-${esc(lane.id)}${hasSelected ? ' is-selected' : ''}" data-mt-zoom="${lo},${hi}" tabindex="0" role="button">`
              + `<title>${esc(t('{count} events, {years}. Choose to zoom in.', {count: mark.items.length, years: yearsText({start_year: lo, end_year: hi})}))}</title>`
              + `<rect x="${mark.x - w / 2}" y="${dotY - 8}" width="${w}" height="16" rx="8"/>`
              + `<text x="${mark.x}" y="${dotY + 4}" text-anchor="middle">${esc(count)}</text></g>`);
            continue;
          }
          const item = mark.items[0];
          itemPos.set(item.id, {cx: mark.x, cy: dotY});
          const label = mark.label
            ? `<text class="mt-label" x="${mark.label.x}" y="${dotY + L.dotRow / 2 + (mark.label.row + 1) * L.labelRow - 3}">${esc(item.title)}</text>` : '';
          parts.push(selectable(item, 'mt-dot', `<circle cx="${mark.x}" cy="${dotY}" r="5"/>${label}`));
        }
      });

      // Causal arrows: what the author drew, always; what the Chronicle
      // records (a run files hundreds), for the item being read.
      for (const link of data.links || []) {
        if (link.origin !== 'author' && link.source !== selectedId && link.target !== selectedId) continue;
        const a = itemPos.get(link.source);
        const b = itemPos.get(link.target);
        if (!a || !b || (a.cx === b.cx && a.cy === b.cy)) continue;
        // Close neighbours (two bars that start together) bow out to the
        // left, so the arrow is seen rather than a stub.
        const near = Math.abs(a.cx - b.cx) < 40;
        const mx = near ? Math.min(a.cx, b.cx) - 36 : (a.cx + b.cx) / 2;
        const my = near ? (a.cy + b.cy) / 2 : Math.min(a.cy, b.cy) - 18;
        parts.push(
          `<path class="mt-causal-arrow${link.origin === 'author' ? '' : ' is-recorded'}" data-mt-link="${esc(link.id)}" d="M${a.cx},${a.cy} Q${mx},${my} ${b.cx},${b.cy}" marker-end="url(#mt-arrow)">`
          + `<title>${esc(t(link.label || 'caused'))}</title></path>`
        );
      }

      // Undated eras and events (a lore draft's "Early settlement") have no
      // place on a year axis; an empty board says how to fill it.
      if (!(data.items || []).some(item => laneIndex.has(item.lane))) {
        const cy = headerH + Math.min(totalH - headerH - 18, 4 * 74) / 2;
        parts.push(`<rect class="mt-empty-plate" x="${labelW + 40}" y="${cy - 34}" width="${plotW - 80}" height="62" rx="4"/>`);
        parts.push(`<text class="mt-empty" x="${labelW + plotW / 2}" y="${cy - 8}" text-anchor="middle">${esc(t('Nothing on these tracks has a year yet.'))}</text>`);
        parts.push(`<text class="mt-empty-hint" x="${labelW + plotW / 2}" y="${cy + 14}" text-anchor="middle">${esc(t('Give an era or event a year in Chronicle › Edit, or a character a birth year, and it appears here.'))}</text>`);
      }
      // Insert the finished drawing as a unit. Live document observers would
      // otherwise inspect each new tick, lane and event separately on every zoom.
      const drawing = doc.createElementNS('http://www.w3.org/2000/svg', 'g');
      drawing.innerHTML = parts.join('');
      svg.replaceChildren(drawing);
      if (updateSelection) renderSelection();
    }

    /* The item being read, with what led to it and what it led to: the
       arrows on the board, named here too. */
    function renderSelection() {
      if (!selectionEl) return;
      const item = (data.items || []).find(row => row.id === selectedId);
      if (!item || !enabledLanes.has(item.lane)) { selectionEl.hidden = true; selectionEl.replaceChildren(); return; }
      const named = id => (data.items || []).find(row => row.id === id)?.title;
      const before = (data.links || []).filter(link => link.target === item.id).map(link => named(link.source)).filter(Boolean);
      const after = (data.links || []).filter(link => link.source === item.id).map(link => named(link.target)).filter(Boolean);
      const parts = [`<strong>${esc(item.title)}</strong> · ${esc(yearsText(item))}`];
      if (before.length) parts.push(`<span>${esc(t('Because of'))}: ${esc(before.join(' · '))}</span>`);
      if (after.length) parts.push(`<span>${esc(t('What it led to'))}: ${esc(after.join(' · '))}</span>`);
      // Chronicle reads whole years. Keep its current branch and leave the
      // written date alone when a chapter starts part-way through a year.
      if (Number.isFinite(item.start_year)) {
        parts.push(`<button type="button" class="btn btn-ghost btn-sm" data-mt-year="${Math.floor(item.start_year)}">${esc(t('Open in Chronicle'))}</button>`);
      }
      selectionEl.innerHTML = parts.join(' ');
      selectionEl.hidden = false;
    }

    function choose(target) {
      const zoom = target.closest?.('[data-mt-zoom]');
      if (zoom) {
        const [lo, hi] = zoom.dataset.mtZoom.split(',').map(Number);
        zoomTo(lo, hi);
        return true;
      }
      const expand = target.closest?.('[data-mt-expand]');
      if (expand) { expandedLanes.add(expand.dataset.mtExpand); render(); return true; }
      const collapse = target.closest?.('[data-mt-collapse]');
      if (collapse) { expandedLanes.delete(collapse.dataset.mtCollapse); render(); return true; }
      const item = target.closest?.('[data-mt-item]');
      if (item) {
        const id = item.dataset.mtItem;
        selectedId = selectedId === id ? '' : id;
        render();
        svg.querySelector(`[data-mt-item="${globalThis.CSS?.escape ? CSS.escape(id) : id}"]`)?.focus?.();
        return true;
      }
      return false;
    }

    async function load() {
      const worldId = activeWorldId();
      if (!worldId) return;
      const version = ++loadVersion;
      if (selectionWorld !== worldId) {
        selectedId = '';
        selectionWorld = worldId;
        // Nor does the last world's timeline stay when this one's cannot be read.
        data = { swimlanes: [], scales: [], year_days: 365, span: { min_year: 0, max_year: 100 }, items: [], links: [], impossibilities: [] };
        syncLinkSelectors();
        issuesList?.replaceChildren();
        renderSelection();
        svg?.replaceChildren();
      }
      if (statusEl) statusEl.textContent = t('Loading multi-track timeline…');
      try {
        // The axis and the spans write their years in the world's calendar.
        const calendarRead = Promise.resolve(calendar()?.load?.(worldId)).catch(() => null);
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/multitrack-timeline`);
        const body = await res.json();
        await calendarRead;
        if (version !== loadVersion || activeWorldId() !== worldId) return;
        if (!res.ok) throw new Error(body.error || t('Could not load timeline.'));
        answer = globalThis.AtlasInterfaceLanguage?.sayAll?.(body) ?? body;
        data = inCalendar(answer);
        if (!(data.items || []).some(row => row.id === selectedId)) selectedId = '';
        renderLaneToggles();
        syncLinkSelectors();
        renderIssues();
        fitAll();
        if (statusEl) {
          statusEl.textContent = t('{items} timeline entries, {links} causal links, {issues} impossibility alerts.', {
            items: (data.items || []).length,
            links: (data.links || []).length,
            issues: (data.impossibilities || []).length,
          });
        }
      } catch (err) {
        if (statusEl) statusEl.textContent = err.message || t('Could not load timeline.');
      }
    }

    async function addCausalLink() {
      const worldId = activeWorldId();
      const source = linkSource?.value || '';
      const target = linkTarget?.value || '';
      if (!worldId || !source || !target || source === target) return;
      try {
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/multitrack-timeline`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'add', source, target, label: (linkLabel?.value || '').trim() || 'caused' }),
        });
        const body = await res.json();
        if (activeWorldId() !== worldId) return;
        if (!res.ok) throw new Error(body.error || t('Could not save causal link.'));
        answer = globalThis.AtlasInterfaceLanguage?.sayAll?.(body) ?? body;
        data = inCalendar(answer);
        renderIssues();
        render();
        if (statusEl) statusEl.textContent = t('Causal link added.');
      } catch (err) {
        if (statusEl) statusEl.textContent = err.message || t('Could not save causal link.');
      }
    }

    trigger.addEventListener('click', () => {
      if (!activeWorldId()) return;
      resetWidths();
      if (!dialog.open) dialog.showModal();
      load();
    });
    closeBtn?.addEventListener('click', () => dialog.close());
    scaleSel?.addEventListener('change', () => applyScale(scaleSel.value));
    zoomInBtn?.addEventListener('click', () => {
      const c = viewStart + viewSpan / 2;
      viewSpan = Math.max(0.01, viewSpan * 0.5);
      viewStart = c - viewSpan / 2;
      render();
    });
    zoomOutBtn?.addEventListener('click', () => {
      const c = viewStart + viewSpan / 2;
      viewSpan = Math.min(200000, viewSpan * 2.0);
      viewStart = c - viewSpan / 2;
      render();
    });
    fitBtn?.addEventListener('click', fitAll);
    svg?.addEventListener('click', event => { choose(event.target); });
    doc.defaultView?.addEventListener?.('resize', () => { resetWidths(); if (dialog.open) render(); });
    // An era renamed in the Chronicle redraws the open timeline's years.
    doc.defaultView?.addEventListener?.('cartovox:world-calendar-changed', () => {
      resetWidths();
      if (answer) data = inCalendar(answer);
      if (!dialog.open) return;
      if (answer) { syncLinkSelectors(); renderIssues(); }
      render();
    });
    svg?.addEventListener('keydown', event => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      if (choose(event.target)) event.preventDefault();
    });
    addLinkBtn?.addEventListener('click', addCausalLink);
    let wheelFrame = 0;
    canvas?.addEventListener('wheel', e => {
      e.preventDefault();
      const c = viewStart + viewSpan / 2;
      viewSpan = Math.max(0.01, Math.min(200000, viewSpan * (e.deltaY < 0 ? 0.8 : 1.25)));
      viewStart = c - viewSpan / 2;
      if (!wheelFrame) wheelFrame = doc.defaultView.requestAnimationFrame(() => {
        wheelFrame = 0;
        if (dialog.open) render(false);
      });
    }, { passive: false });
  }

  return { init, formatAxisTick, layoutLane, eraLabel, LAYOUT };
}));

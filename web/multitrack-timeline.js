/* Multi-track horizontal timeline: zoomable from millennia down to days,
 * unifying Chronicle lifelines and Manuscript chapters across 5 swimlanes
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

  function formatAxisTick(year, spanYears, yearDays) {
    if (spanYears <= 0.2) {
      const whole = Math.floor(year);
      const day = Math.max(1, Math.round((year - whole) * yearDays) + 1);
      return `Y${whole} d${day}`;
    }
    if (spanYears <= 2.5) {
      const whole = Math.floor(year);
      const month = Math.min(12, Math.max(1, Math.floor((year - whole) * 12) + 1));
      return `Y${whole} m${month}`;
    }
    return `Y${Math.round(year)}`;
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

    let data = { swimlanes: [], scales: [], year_days: 365, span: { min_year: 0, max_year: 100 }, items: [], links: [], impossibilities: [] };
    let enabledLanes = new Set(['realms', 'wars', 'characters', 'faiths', 'chapters']);
    let viewStart = 0;
    let viewSpan = 100;
    let highlightIds = new Set();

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
        sel.replaceChildren();
        for (const item of data.items || []) {
          const opt = doc.createElement('option');
          opt.value = item.id;
          opt.textContent = `${laneNames.get(item.lane) || item.lane} · ${item.title}`;
          sel.append(opt);
        }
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

    function render() {
      if (!svg) return;
      const lanes = (data.swimlanes || []).filter(l => enabledLanes.has(l.id));
      const labelW = 136;
      const plotW = 780;
      const totalW = labelW + plotW + 24;
      const headerH = 38;
      const laneH = 74;
      const totalH = headerH + Math.max(1, lanes.length) * laneH + 18;
      svg.setAttribute('viewBox', `0 0 ${totalW} ${totalH}`);

      const xOf = yr => labelW + ((yr - viewStart) / Math.max(0.001, viewSpan)) * plotW;

      const parts = [
        '<defs><marker id="mt-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        + '<path d="M0,1 L9,5 L0,9 z" class="mt-arrow-head"/></marker></defs>',
      ];

      // Axis ticks
      const tickCount = 6;
      for (let i = 0; i <= tickCount; i += 1) {
        const yr = viewStart + (viewSpan * i) / tickCount;
        const x = Math.round(xOf(yr));
        parts.push(`<line class="mt-grid-line" x1="${x}" y1="${headerH - 8}" x2="${x}" y2="${totalH - 10}"/>`);
        parts.push(`<text class="mt-axis-label" x="${x}" y="20" text-anchor="middle">${esc(formatAxisTick(yr, viewSpan, data.year_days || 365))}</text>`);
      }

      const itemPos = new Map();
      const laneIndex = new Map(lanes.map((l, idx) => [l.id, idx]));

      // Swimlane bands
      lanes.forEach((lane, idx) => {
        const y = headerH + idx * laneH;
        parts.push(`<rect class="mt-lane-bg${idx % 2 ? ' is-alt' : ''}" x="0" y="${y}" width="${totalW}" height="${laneH}"/>`);
        parts.push(`<line class="mt-lane-sep" x1="0" y1="${y}" x2="${totalW}" y2="${y}"/>`);
        parts.push(`<text class="mt-lane-label" x="12" y="${y + laneH / 2 + 4}">${esc(t(lane.label))}</text>`);
      });

      // Items inside swimlanes
      const laneStack = new Map();
      for (const item of data.items || []) {
        if (!laneIndex.has(item.lane)) continue;
        const x1 = xOf(item.start_year);
        const x2 = xOf(item.end_year);
        if (x2 < labelW - 60 || x1 > totalW + 60) continue;
        const idx = laneIndex.get(item.lane);
        const slot = (laneStack.get(item.lane) || 0) % 2;
        laneStack.set(item.lane, (laneStack.get(item.lane) || 0) + 1);
        const y = headerH + idx * laneH + 10 + slot * 28;
        const drawX = Math.max(labelW + 2, x1);
        const drawW = Math.max(76, Math.min(plotW - (drawX - labelW), Math.max(12, x2 - drawX)));
        const flagged = highlightIds.has(item.id)
          || (data.impossibilities || []).some(im => (im.item_ids || []).includes(item.id));
        const ageChip = item.character_age != null ? ` (${t('age {age}', { age: item.character_age })})` : '';
        const text = `${item.title}${ageChip}`;
        itemPos.set(item.id, { cx: drawX + drawW / 2, cy: y + 11, x: drawX, y });
        parts.push(
          `<g class="mt-item is-${esc(item.lane)}${flagged ? ' is-flagged' : ''}" data-mt-item="${esc(item.id)}">`
          + `<title>${esc(`${item.title}${item.subtitle ? ' · ' + item.subtitle : ''}`)}</title>`
          + `<rect x="${drawX}" y="${y}" width="${drawW}" height="22" rx="4"/>`
          + `<text x="${drawX + 6}" y="${y + 15}">${esc(text.slice(0, 26))}</text></g>`
        );
      }

      // Causal link arrows
      for (const link of data.links || []) {
        const a = itemPos.get(link.source);
        const b = itemPos.get(link.target);
        if (!a || !b) continue;
        const mx = (a.cx + b.cx) / 2;
        const my = Math.min(a.cy, b.cy) - 18;
        parts.push(
          `<path class="mt-causal-arrow" data-mt-link="${esc(link.id)}" d="M${a.cx},${a.cy} Q${mx},${my} ${b.cx},${b.cy}" marker-end="url(#mt-arrow)">`
          + `<title>${esc(link.label || t('caused'))}</title></path>`
        );
      }

      // Undated eras and events (a lore draft's "Early settlement") have no
      // place on a year axis; an empty board says how to fill it.
      if (!(data.items || []).some(item => laneIndex.has(item.lane))) {
        // Centred on the first four tracks: the board scrolls below them.
        const cy = headerH + (Math.min(Math.max(1, lanes.length), 4) * laneH) / 2;
        parts.push(`<rect class="mt-empty-plate" x="${labelW + 40}" y="${cy - 34}" width="${plotW - 80}" height="62" rx="4"/>`);
        parts.push(`<text class="mt-empty" x="${labelW + plotW / 2}" y="${cy - 8}" text-anchor="middle">${esc(t('Nothing on these tracks has a year yet.'))}</text>`);
        parts.push(`<text class="mt-empty-hint" x="${labelW + plotW / 2}" y="${cy + 14}" text-anchor="middle">${esc(t('Give an era or event a year in Chronicle › Edit, or a character a birth year, and it appears here.'))}</text>`);
      }
      svg.innerHTML = parts.join('');
    }

    async function load() {
      const worldId = activeWorldId();
      if (!worldId) return;
      if (statusEl) statusEl.textContent = t('Loading multi-track timeline…');
      try {
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/multitrack-timeline`);
        const body = await res.json();
        if (!res.ok) throw new Error(body.error || t('Could not load timeline.'));
        data = body;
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
        if (!res.ok) throw new Error(body.error || t('Could not save causal link.'));
        data = body;
        renderIssues();
        render();
        if (statusEl) statusEl.textContent = t('Causal link added.');
      } catch (err) {
        if (statusEl) statusEl.textContent = err.message || t('Could not save causal link.');
      }
    }

    trigger.addEventListener('click', () => {
      if (!activeWorldId()) return;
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
    addLinkBtn?.addEventListener('click', addCausalLink);
    canvas?.addEventListener('wheel', e => {
      e.preventDefault();
      const c = viewStart + viewSpan / 2;
      viewSpan = Math.max(0.01, Math.min(200000, viewSpan * (e.deltaY < 0 ? 0.8 : 1.25)));
      viewStart = c - viewSpan / 2;
      render();
    }, { passive: false });
  }

  return { init, formatAxisTick };
}));

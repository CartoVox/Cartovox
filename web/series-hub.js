/* Series hub: manage collections of worlds sharing a setting, interactive
 * Star sector / Planar transit / Sea routes diagram with SVG/PDF export,
 * and shared calendar anchors.
 * Loaded lazily on demand (data-workspace-asset="series", zero Library eager bytes).
 */
(function attachAtlasSeriesHub(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSeriesHub = api;
  if (root?.document && typeof module === 'undefined') {
    const start = () => api.init(root.document);
    if (root.document.readyState === 'loading') root.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function seriesHubModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;',
    }[ch]));
  }

  let controller = null;

  function init(doc) {
    if (!doc || doc.__atlasSeriesHub) return controller;
    const dialog = doc.getElementById('series-hub-dialog');
    if (!dialog) return null;
    doc.__atlasSeriesHub = true;

    const closeBtn = doc.getElementById('series-hub-close');
    const selectEl = doc.getElementById('series-select');
    const newNameEl = doc.getElementById('series-new-name');
    const createBtn = doc.getElementById('series-create-btn');
    const renameEl = doc.getElementById('series-rename-input');
    const renameBtn = doc.getElementById('series-rename-btn');
    const deleteBtn = doc.getElementById('series-delete-btn');
    const addWorldSel = doc.getElementById('series-add-world-select');
    const addWorldBtn = doc.getElementById('series-add-world-btn');
    const cardsHost = doc.getElementById('series-world-cards');
    const styleSel = doc.getElementById('series-diagram-style');
    const svgEl = doc.getElementById('series-diagram-svg');
    const routeFromSel = doc.getElementById('series-route-from');
    const routeToSel = doc.getElementById('series-route-to');
    const routeNameEl = doc.getElementById('series-route-name');
    const routeTimeEl = doc.getElementById('series-route-time');
    const addRouteBtn = doc.getElementById('series-route-add');
    const exportSvgBtn = doc.getElementById('series-export-svg');
    const exportPdfBtn = doc.getElementById('series-export-pdf');
    const ancWorldA = doc.getElementById('series-anchor-wa');
    const ancYearA = doc.getElementById('series-anchor-ya');
    const ancDayA = doc.getElementById('series-anchor-da');
    const ancWorldB = doc.getElementById('series-anchor-wb');
    const ancYearB = doc.getElementById('series-anchor-yb');
    const ancDayB = doc.getElementById('series-anchor-db');
    const ancLabel = doc.getElementById('series-anchor-label');
    const ancSaveBtn = doc.getElementById('series-anchor-save');
    const ancList = doc.getElementById('series-anchor-list');
    const statusEl = doc.getElementById('series-hub-status');
    // The chart's short stand-in while a series has fewer than two worlds.
    const waitingEl = doc.getElementById('series-diagram-waiting');

    let data = { series: [], available_worlds: [], styles: [] };
    let activeId = '';

    function activeSeries() {
      return (data.series || []).find(s => s.id === activeId) || (data.series || [])[0] || null;
    }

    async function apiPost(payload) {
      const res = await globalThis.fetch('/api/series', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.error || t('Could not update series.'));
      data = body;
      if (body.active_id) activeId = body.active_id;
      render();
      return body;
    }

    async function load() {
      if (statusEl) statusEl.textContent = t('Loading series…');
      try {
        const res = await globalThis.fetch('/api/series');
        const body = await res.json();
        if (!res.ok) throw new Error(body.error || t('Could not load series.'));
        data = body;
        if (!activeId && (data.series || []).length) activeId = data.series[0].id;
        render();
        if (statusEl) statusEl.textContent = '';
      } catch (err) {
        if (statusEl) statusEl.textContent = err.message || t('Could not load series.');
      }
    }

    function fillWorldSelect(sel, worlds) {
      if (!sel) return;
      const prev = sel.value;
      sel.replaceChildren();
      for (const w of worlds) {
        const opt = doc.createElement('option');
        opt.value = w.id;
        opt.textContent = w.name || w.id;
        sel.append(opt);
      }
      if ([...sel.options].some(o => o.value === prev)) sel.value = prev;
    }

    function renderDiagram(ser) {
      if (!svgEl) return;
      svgEl.setAttribute('viewBox', '0 0 1000 600');
      if (!ser) {
        svgEl.removeAttribute('hidden');
        if (waitingEl) waitingEl.hidden = true;
        svgEl.innerHTML = `<text x="500" y="300" text-anchor="middle" class="series-svg-empty">${esc(t('Create a series to chart routes between worlds.'))}</text>`;
        return;
      }
      // A route needs two worlds. Until then the chart is a short line
      // saying so, not 600 units of empty grid that pushed the route and
      // calendar-anchor controls below a laptop's fold (owner, 27 Nov).
      const waiting = (ser.worlds || []).length < 2;
      // An <svg> has no hidden property; the attribute is what hides it.
      svgEl.toggleAttribute('hidden', waiting);
      if (waitingEl) waitingEl.hidden = !waiting;
      if (waiting) return;
      const pos = ser.positions || {};
      const byId = new Map((ser.world_cards || []).map(w => [w.id, w]));
      const parts = [`<rect class="series-svg-bg is-${esc(ser.style)}" x="0" y="0" width="1000" height="600"/>`];
      if (ser.style === 'planar_transit') {
        for (const r of [120, 220, 320]) {
          parts.push(`<circle class="series-svg-ring" cx="500" cy="300" r="${r}"/>`);
        }
      } else {
        for (let gx = 100; gx < 1000; gx += 100) parts.push(`<line class="series-svg-grid" x1="${gx}" y1="0" x2="${gx}" y2="600"/>`);
        for (let gy = 100; gy < 600; gy += 100) parts.push(`<line class="series-svg-grid" x1="0" y1="${gy}" x2="1000" y2="${gy}"/>`);
      }
      for (const rt of ser.routes || []) {
        const pa = pos[rt.from_world];
        const pb = pos[rt.to_world];
        if (!pa || !pb) continue;
        const mx = (pa[0] + pb[0]) / 2;
        const my = (pa[1] + pb[1]) / 2;
        const dx = pb[0] - pa[0];
        const dy = pb[1] - pa[1];
        const dist = Math.max(1, Math.hypot(dx, dy));
        const cx = mx - (dy / dist) * 24;
        const cy = my + (dx / dist) * 24;
        const lbl = rt.name + (rt.travel_time ? ` (${rt.travel_time})` : '');
        parts.push(`<path class="series-svg-route" d="M${pa[0]},${pa[1]} Q${cx.toFixed(1)},${cy.toFixed(1)} ${pb[0]},${pb[1]}"/>`);
        parts.push(`<text class="series-svg-route-label" x="${cx.toFixed(1)}" y="${(cy - 6).toFixed(1)}" text-anchor="middle">${esc(lbl)}</text>`);
      }
      for (const wid of ser.worlds || []) {
        const p = pos[wid] || [500, 300];
        const w = byId.get(wid);
        const label = w?.name || wid;
        parts.push(
          `<g class="series-svg-node" data-series-node="${esc(wid)}">`
          + `<circle cx="${p[0]}" cy="${p[1]}" r="34"/>`
          + `<text x="${p[0]}" y="${p[1] + 54}" text-anchor="middle">${esc(label)}</text></g>`
        );
      }
      svgEl.innerHTML = parts.join('');
    }

    function render() {
      const list = data.series || [];
      if (selectEl) {
        selectEl.replaceChildren();
        for (const s of list) {
          const opt = doc.createElement('option');
          opt.value = s.id;
          opt.textContent = `${s.name} (${(s.worlds || []).length})`;
          selectEl.append(opt);
        }
        if (list.some(s => s.id === activeId)) selectEl.value = activeId;
        else if (list.length) { activeId = list[0].id; selectEl.value = activeId; }
        else activeId = '';
      }
      const ser = activeSeries();
      // With no series yet there is one thing to do, name the first: the
      // series picker, rename, delete, add world, the diagram and its
      // exports and the calendar anchors all wait for one, and on show they
      // read as working controls over an empty diagram the dialog's height.
      for (const control of [selectEl, renameEl].map(element => element?.closest?.('label'))
        .concat([renameBtn, deleteBtn, addWorldSel?.closest?.('.series-row-inline')])) {
        if (control) control.hidden = !ser;
      }
      const sections = Array.from(dialog?.querySelectorAll?.('.series-section') || []);
      sections.slice(1).forEach(section => { section.hidden = !ser; });
      if (renameEl) renameEl.value = ser ? ser.name : '';
      if (styleSel && ser) styleSel.value = ser.style || 'star_sector';

      fillWorldSelect(addWorldSel, data.available_worlds || []);
      const members = ser ? (ser.world_cards || []) : [];
      fillWorldSelect(routeFromSel, members);
      fillWorldSelect(routeToSel, members);
      if (routeToSel && members.length > 1) routeToSel.value = members[1].id;
      fillWorldSelect(ancWorldA, members);
      fillWorldSelect(ancWorldB, members);
      if (ancWorldB && members.length > 1) ancWorldB.value = members[1].id;

      if (cardsHost) {
        cardsHost.replaceChildren();
        if (!ser) {
          const p = doc.createElement('p');
          p.className = 'side-note';
          p.textContent = t('No series yet. Create one above to link worlds that share a setting.')
            + ' ' + t('A series connects worlds with routes. The collection keeps world cards and backups.');
          cardsHost.append(p);
        } else if (!members.length) {
          const p = doc.createElement('p');
          p.className = 'side-note';
          p.textContent = t('Add two or more worlds to this series.');
          cardsHost.append(p);
        } else {
          for (const w of members) {
            const card = doc.createElement('article');
            card.className = 'series-world-card';
            const title = doc.createElement('strong');
            title.textContent = w.name;
            const rm = doc.createElement('button');
            rm.type = 'button';
            rm.className = 'btn btn-ghost btn-sm';
            rm.textContent = t('Remove');
            rm.addEventListener('click', () => {
              apiPost({ action: 'remove_world', id: ser.id, world_id: w.id })
                .catch(e => { if (statusEl) statusEl.textContent = e.message; });
            });
            card.append(title, rm);
            cardsHost.append(card);
          }
        }
      }

      if (ancList) {
        ancList.replaceChildren();
        const anchors = ser?.anchors || [];
        if (!anchors.length) {
          const li = doc.createElement('li');
          li.className = 'side-note';
          li.textContent = t('No calendar anchors yet.');
          ancList.append(li);
        } else {
          const names = new Map(members.map(w => [w.id, w.name]));
          for (const anc of anchors) {
            const li = doc.createElement('li');
            li.className = 'series-anchor-row';
            const span = doc.createElement('span');
            span.textContent = `${anc.label}: ${names.get(anc.world_a) || anc.world_a} Y${anc.year_a} d${anc.day_a} = ${names.get(anc.world_b) || anc.world_b} Y${anc.year_b} d${anc.day_b}`;
            const del = doc.createElement('button');
            del.type = 'button';
            del.className = 'btn btn-ghost btn-sm';
            del.textContent = t('Remove');
            del.addEventListener('click', () => {
              apiPost({ action: 'remove_anchor', id: ser.id, anchor_id: anc.id })
                .catch(e => { if (statusEl) statusEl.textContent = e.message; });
            });
            li.append(span, del);
            ancList.append(li);
          }
        }
      }

      renderDiagram(ser);
    }

    async function exportDiagram(isPdf) {
      const ser = activeSeries();
      if (!ser) return;
      const fmt = isPdf ? 'pdf' : 'svg';
      const res = await globalThis.fetch(`/api/series/diagram?id=${encodeURIComponent(ser.id)}&format=${fmt}`);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        if (statusEl) statusEl.textContent = err.error || t('Could not export series diagram.');
        return;
      }
      const blob = await res.blob();
      const url = globalThis.URL.createObjectURL(blob);
      const a = doc.createElement('a');
      a.href = url;
      if (isPdf) a.download = 'series-diagram.pdf';
      else a.download = 'series-diagram.svg';
      doc.body.append(a);
      a.click();
      a.remove();
      globalThis.setTimeout(() => globalThis.URL.revokeObjectURL(url), 1000);
      if (statusEl) statusEl.textContent = t('Exported series diagram.');
    }

    closeBtn?.addEventListener('click', () => dialog.close());
    selectEl?.addEventListener('change', () => { activeId = selectEl.value; render(); });
    createBtn?.addEventListener('click', async () => {
      const name = (newNameEl?.value || '').trim();
      if (!name) return;
      try {
        await apiPost({ action: 'create', name, style: styleSel?.value || 'star_sector' });
        if (newNameEl) newNameEl.value = '';
        if (statusEl) statusEl.textContent = t('Series created.');
      } catch (e) { if (statusEl) statusEl.textContent = e.message; }
    });
    renameBtn?.addEventListener('click', async () => {
      const ser = activeSeries();
      const name = (renameEl?.value || '').trim();
      if (!ser || !name) return;
      try {
        await apiPost({ action: 'rename', id: ser.id, name, style: styleSel?.value || ser.style });
        if (statusEl) statusEl.textContent = t('Series saved.');
      } catch (e) { if (statusEl) statusEl.textContent = e.message; }
    });
    deleteBtn?.addEventListener('click', async () => {
      const ser = activeSeries();
      if (!ser) return;
      if (globalThis.requestConfirmation && !await globalThis.requestConfirmation({
        title: t('Delete {name}? This cannot be undone.', { name: ser.name }), confirmLabel: t('Delete') })) return;
      try {
        await apiPost({ action: 'delete', id: ser.id });
        activeId = '';
        if (statusEl) statusEl.textContent = t('Series deleted.');
      } catch (e) { if (statusEl) statusEl.textContent = e.message; }
    });
    addWorldBtn?.addEventListener('click', async () => {
      const ser = activeSeries();
      const wid = addWorldSel?.value || '';
      if (!ser || !wid) return;
      try {
        await apiPost({ action: 'add_world', id: ser.id, world_id: wid });
        if (statusEl) statusEl.textContent = t('World added to series.');
      } catch (e) { if (statusEl) statusEl.textContent = e.message; }
    });
    styleSel?.addEventListener('change', async () => {
      const ser = activeSeries();
      if (!ser) return;
      try {
        await apiPost({ action: 'save_diagram', id: ser.id, style: styleSel.value });
      } catch (e) { if (statusEl) statusEl.textContent = e.message; }
    });
    addRouteBtn?.addEventListener('click', async () => {
      const ser = activeSeries();
      const from_world = routeFromSel?.value || '';
      const to_world = routeToSel?.value || '';
      if (!ser || !from_world || !to_world || from_world === to_world) return;
      const routes = [...(ser.routes || []), {
        from_world,
        to_world,
        name: (routeNameEl?.value || '').trim() || t('Transit route'),
        travel_time: (routeTimeEl?.value || '').trim(),
      }];
      try {
        await apiPost({ action: 'save_diagram', id: ser.id, routes });
        if (routeNameEl) routeNameEl.value = '';
        if (routeTimeEl) routeTimeEl.value = '';
        if (statusEl) statusEl.textContent = t('Route added.');
      } catch (e) { if (statusEl) statusEl.textContent = e.message; }
    });
    ancSaveBtn?.addEventListener('click', async () => {
      const ser = activeSeries();
      if (!ser) return;
      try {
        await apiPost({
          action: 'save_anchor',
          id: ser.id,
          world_a: ancWorldA?.value || '',
          year_a: Number(ancYearA?.value || 1),
          day_a: Number(ancDayA?.value || 1),
          world_b: ancWorldB?.value || '',
          year_b: Number(ancYearB?.value || 1),
          day_b: Number(ancDayB?.value || 1),
          label: (ancLabel?.value || '').trim() || t('Shared epoch'),
        });
        if (statusEl) statusEl.textContent = t('Calendar anchor saved.');
      } catch (e) { if (statusEl) statusEl.textContent = e.message; }
    });
    exportSvgBtn?.addEventListener('click', () => exportDiagram(false));
    exportPdfBtn?.addEventListener('click', () => exportDiagram(true));

    controller = {
      open() {
        if (!dialog.open) dialog.showModal();
        load();
      },
    };
    return controller;
  }

  return {
    init,
    open() {
      const apiObj = init(globalThis.document);
      apiObj?.open();
    },
  };
}));

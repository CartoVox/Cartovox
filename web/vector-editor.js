/* Direct vector editor for realm/province borders, coasts, rivers, roads and sea lanes.
 * Supports smooth Bezier-style node dragging, snapping borders to rivers and mountain
 * crests, live undo/redo, live geodesic area & population recalculation, and explicit
 * rebuild guidance (instant for borders/roads/sea lanes; rebuild needed for coasts/rivers).
 * Loaded with the world workspace (zero Library startup bytes).
 */
(function attachAtlasVectorEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasVectorEditor = api;
  if (root?.document && typeof module === 'undefined') {
    const start = () => api.init(root.document);
    if (root.document.readyState === 'loading') root.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function vectorEditorModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* A feature's layer, said in the reader's language: "[realm border]"
     stayed English in German (20 Dec). */
  const KIND_LABELS = Object.freeze({
    realm_border: 'Realm border', province_border: 'Province border', coast: 'Coast',
    river: 'River', road: 'Road', sea_lane: 'Sea lane', mountain_crest: 'Mountain crest',
  });

  /* A name the world gave (an author's, a realm's) is shown as it is; one
     the editor made up ("Coastline 2") arrives as a message to say. */
  function featureName(feature) {
    const auto = feature?.name_i18n;
    if (auto?.key) return t(auto.key, auto.values || {});
    const name = String(feature?.name ?? '');
    return feature?.kind === 'mountain_crest' ? t(name) : name;
  }

  function kindLabel(kind) {
    return KIND_LABELS[kind] ? t(KIND_LABELS[kind]) : String(kind || '').replace(/_/g, ' ');
  }

  function featureOptionLabel(feature) {
    return t('{kind} · {name}', { kind: kindLabel(feature?.kind), name: featureName(feature) })
      + (feature?.edited ? ' *' : '');
  }

  const W = 900;
  const H = 450;

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;',
    }[ch]));
  }

  function activeWorldId() {
    const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
    return held?.activeWorldId || '';
  }

  function toSvg(lon, lat) {
    return [((lon + 180) / 360) * W, ((90 - lat) / 180) * H];
  }

  function toLonLat(x, y) {
    const lon = Math.max(-180, Math.min(180, (x / W) * 360 - 180));
    const lat = Math.max(-90, Math.min(90, 90 - (y / H) * 180));
    return [Number(lon.toFixed(4)), Number(lat.toFixed(4))];
  }

  // A neighbour on the far side of the date line is measured the short way
  // round, so a handle beside the map edge stays beside its node.
  function nearLon(lon, ref) {
    if (lon - ref > 180) return lon - 360;
    if (ref - lon > 180) return lon + 360;
    return lon;
  }

  function computeHandles(nodes, closed) {
    const n = nodes.length;
    const handles = [];
    for (let i = 0; i < n; i += 1) {
      const prev = closed ? nodes[(i - 1 + n) % n] : nodes[Math.max(0, i - 1)];
      const curr = nodes[i];
      const next = closed ? nodes[(i + 1) % n] : nodes[Math.min(n - 1, i + 1)];
      const dx = (nearLon(next[0], curr[0]) - nearLon(prev[0], curr[0])) * 0.2;
      const dy = (next[1] - prev[1]) * 0.2;
      handles.push({
        in: [curr[0] - dx, curr[1] - dy],
        out: [curr[0] + dx, curr[1] + dy],
      });
    }
    return handles;
  }

  // A line that leaves one side of the map comes back on the other. Cut it
  // at the edge (latitude interpolated the short way round) so no segment is
  // drawn straight across the whole map.
  function splitAtEdge(nodes, closed) {
    const n = nodes.length;
    const jumps = [];
    const count = closed ? n : n - 1;
    for (let i = 0; i < count; i += 1) {
      if (Math.abs(nodes[(i + 1) % n][0] - nodes[i][0]) > 180) jumps.push(i);
    }
    if (!jumps.length) return [{ nodes, closed }];
    const start = closed ? (jumps[0] + 1) % n : 0;
    const runs = [];
    let run = [nodes[start]];
    for (let k = 0; k < count; k += 1) {
      const i = (start + k) % n;
      const a = nodes[i];
      const b = nodes[(i + 1) % n];
      if (Math.abs(b[0] - a[0]) > 180) {
        const edge = a[0] > b[0] ? 180 : -180;
        const far = nearLon(b[0], a[0]);
        const share = far === a[0] ? 0 : (edge - a[0]) / (far - a[0]);
        const lat = a[1] + share * (b[1] - a[1]);
        run.push([edge, lat]);
        runs.push({ nodes: run, closed: false });
        run = [[-edge, lat]];
      }
      run.push(b);
    }
    // A ring's last piece runs from the edge back to where the first began.
    if (closed) runs[0].nodes = run.slice(0, -1).concat(runs[0].nodes);
    else runs.push({ nodes: run, closed: false });
    return runs.filter(piece => piece.nodes.length >= 2);
  }

  function bezierPathD(nodes, closed) {
    if (!nodes || nodes.length < 2) return '';
    const pieces = splitAtEdge(nodes, closed);
    if (pieces.length > 1 || pieces[0].nodes !== nodes) {
      return pieces.map(piece => bezierPathD(piece.nodes, piece.closed)).filter(Boolean).join(' ');
    }
    const handles = computeHandles(nodes, closed);
    const pts = nodes.map(p => toSvg(p[0], p[1]));
    const hSvg = handles.map(h => ({ in: toSvg(h.in[0], h.in[1]), out: toSvg(h.out[0], h.out[1]) }));
    const segs = [`M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`];
    const count = closed ? pts.length : pts.length - 1;
    for (let i = 0; i < count; i += 1) {
      const j = (i + 1) % pts.length;
      const c1 = hSvg[i].out;
      const c2 = hSvg[j].in;
      const p2 = pts[j];
      segs.push(`C${c1[0].toFixed(1)},${c1[1].toFixed(1)} ${c2[0].toFixed(1)},${c2[1].toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`);
    }
    if (closed) segs.push('Z');
    return segs.join(' ');
  }

  function snapToGuides(lon, lat, guides, thresholdDeg) {
    let bestDist = thresholdDeg;
    let best = null;
    for (const g of guides || []) {
      const pts = g.points || [];
      for (let i = 0; i < pts.length - 1; i += 1) {
        const [ax, ay] = pts[i];
        const [bx, by] = pts[i + 1];
        const dx = bx - ax;
        const dy = by - ay;
        const denom = dx * dx + dy * dy;
        let tParam = 0;
        if (denom > 1e-12) tParam = Math.max(0, Math.min(1, ((lon - ax) * dx + (lat - ay) * dy) / denom));
        const cx = ax + tParam * dx;
        const cy = ay + tParam * dy;
        const d = Math.hypot(lon - cx, lat - cy);
        if (d <= bestDist) {
          bestDist = d;
          best = { lon: Number(cx.toFixed(4)), lat: Number(cy.toFixed(4)), kind: g.kind, name: g.name, name_i18n: g.name_i18n };
        }
      }
    }
    return best;
  }

  function init(doc) {
    if (!doc || doc.__atlasVectorEditor) return;
    const trigger = doc.getElementById('btn-vector-editor');
    const dialog = doc.getElementById('vector-editor-dialog');
    if (!trigger || !dialog) return;
    doc.__atlasVectorEditor = true;

    const closeBtn = doc.getElementById('vec-close');
    const kindFilter = doc.getElementById('vec-kind-filter');
    const featureSel = doc.getElementById('vec-feature-select');
    const snapCb = doc.getElementById('vec-snap');
    const undoBtn = doc.getElementById('vec-undo');
    const redoBtn = doc.getElementById('vec-redo');
    const addNodeBtn = doc.getElementById('vec-add-node');
    const delNodeBtn = doc.getElementById('vec-del-node');
    const resetBtn = doc.getElementById('vec-reset');
    const saveBtn = doc.getElementById('vec-save');
    const svg = doc.getElementById('vec-svg');
    const metricsEl = doc.getElementById('vec-metrics');
    const rebuildEl = doc.getElementById('vec-rebuild-notice');
    const snapStatusEl = doc.getElementById('vec-snap-status');
    const statusEl = doc.getElementById('vec-status');

    let data = { features: [], snap_guides: [], needs_rebuild: false, rebuild_notice: '', can_undo: false, can_redo: false };
    let selectedId = '';
    let selectedNodeIdx = 0;
    let draftNodes = null;
    let localUndo = [];
    let localRedo = [];
    let dragging = null;
    let saves = 0;

    function activeFeature() {
      return (data.features || []).find(f => f.id === selectedId) || null;
    }

    function currentNodes() {
      const feat = activeFeature();
      if (!feat) return [];
      return draftNodes || feat.nodes || [];
    }

    function syncFeatureSelect() {
      if (!featureSel) return;
      const filter = kindFilter?.value || 'all';
      const list = (data.features || []).filter(f => filter === 'all' || f.kind === filter);
      featureSel.replaceChildren();
      for (const f of list) {
        const opt = doc.createElement('option');
        opt.value = f.id;
        opt.textContent = featureOptionLabel(f);
        featureSel.append(opt);
      }
      if (list.some(f => f.id === selectedId)) {
        featureSel.value = selectedId;
      } else if (list.length) {
        selectedId = list[0].id;
        featureSel.value = selectedId;
        draftNodes = null;
        selectedNodeIdx = 0;
      } else {
        selectedId = null;
        draftNodes = null;
      }
    }

    function updateReadouts() {
      const revision = doc.getElementById('vec-revision');
      if (revision && data.revision != null) {
        revision.textContent = t('Saved · revision {revision}', { revision: data.revision });
      }
      const feat = activeFeature();
      if (undoBtn) undoBtn.disabled = !(localUndo.length || data.can_undo);
      if (redoBtn) redoBtn.disabled = !(localRedo.length || data.can_redo);
      if (rebuildEl) {
        // The server's notice is English (world/vector_edits.py): each of
        // its fixed sentences is said from the catalogue.
        const reasons = Array.isArray(data.rebuild_reasons) && data.rebuild_reasons.length
          ? data.rebuild_reasons : [data.rebuild_notice].filter(Boolean);
        rebuildEl.textContent = reasons.map(reason => t(reason)).join(' ');
        rebuildEl.classList.toggle('is-rebuild-needed', Boolean(data.needs_rebuild));
      }
      if (!metricsEl) return;
      if (!feat) {
        metricsEl.textContent = kindFilter?.value === 'choose'
          ? t('Choose a layer') : t('No editable vectors found in this world.');
        return;
      }
      if (feat.closed) {
        const areaStr = Math.round(feat.area_km2 || 0).toLocaleString();
        const delta = Math.round(feat.area_delta_km2 || 0);
        const popStr = Math.round(feat.population || 0).toLocaleString();
        const popDelta = Math.round(feat.population_delta || 0);
        metricsEl.textContent = feat.kind === 'coast'
          ? t('{name} · Land area: {area} km² ({delta} km²) · Coastline edits require a rebuild to bake relief tiles.', {
            name: featureName(feat), area: areaStr, delta: (delta >= 0 ? '+' : '') + delta,
          })
          : t('{name} · Area: {area} km² ({delta} km²) · Est. population: {pop} ({popDelta})', {
            name: featureName(feat),
            area: areaStr,
            delta: (delta >= 0 ? '+' : '') + delta,
            pop: popStr,
            popDelta: (popDelta >= 0 ? '+' : '') + popDelta,
          });
      } else {
        metricsEl.textContent = t('{name} · Length: {km} km · {nodes} control nodes', {
          name: featureName(feat),
          km: Math.round(feat.length_km || 0).toLocaleString(),
          nodes: currentNodes().length,
        });
      }
    }

    function render() {
      if (!svg) return;
      svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
      const filter = kindFilter?.value || 'all';
      const parts = [
        `<rect class="vec-ocean-bg" x="0" y="0" width="${W}" height="${H}"/>`,
      ];

      // Snap guides (rivers & mountain crests) only help while a border is
      // being edited with snapping on; before a layer is chosen nothing draws.
      if (snapCb?.checked && ['all', 'realm_border', 'province_border'].includes(filter)) {
        for (const g of data.snap_guides || []) {
          const d = bezierPathD(g.points, false);
          if (d) parts.push(`<path class="vec-guide is-${esc(g.kind)}" d="${d}"><title>${esc(featureName(g))}</title></path>`);
        }
      }

      // Draw all editable features
      for (const feat of data.features || []) {
        if (filter !== 'all' && feat.kind !== filter) continue;
        const isSel = feat.id === selectedId;
        const nodes = isSel ? currentNodes() : feat.nodes;
        const d = bezierPathD(nodes, feat.closed);
        if (!d) continue;
        parts.push(
          `<path class="vec-feature is-${esc(feat.kind)}${isSel ? ' is-selected' : ''}${feat.edited ? ' is-edited' : ''}" `
          + `data-vec-feature="${esc(feat.id)}" d="${d}"><title>${esc(featureName(feat))}</title></path>`
        );
      }

      // Draw Bezier tangent handles & draggable control nodes for the selected feature
      const feat = activeFeature();
      if (feat) {
        const nodes = currentNodes();
        const handles = computeHandles(nodes, feat.closed);
        nodes.forEach((pt, idx) => {
          const [x, y] = toSvg(pt[0], pt[1]);
          if (idx === selectedNodeIdx && handles[idx]) {
            const [ix, iy] = toSvg(handles[idx].in[0], handles[idx].in[1]);
            const [ox, oy] = toSvg(handles[idx].out[0], handles[idx].out[1]);
            parts.push(`<line class="vec-handle-arm" x1="${ix.toFixed(1)}" y1="${iy.toFixed(1)}" x2="${ox.toFixed(1)}" y2="${oy.toFixed(1)}"/>`);
            parts.push(`<circle class="vec-handle-dot" cx="${ix.toFixed(1)}" cy="${iy.toFixed(1)}" r="3"/>`);
            parts.push(`<circle class="vec-handle-dot" cx="${ox.toFixed(1)}" cy="${oy.toFixed(1)}" r="3"/>`);
          }
          parts.push(
            `<circle class="vec-node${idx === selectedNodeIdx ? ' is-active' : ''}" data-vec-node="${idx}" `
            + `cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${idx === selectedNodeIdx ? 6 : 4.5}"/>`
          );
        });
      }

      svg.innerHTML = parts.join('');
      updateReadouts();
    }

    async function load() {
      const worldId = activeWorldId();
      if (!worldId) return;
      // The lines of a world read before are not this one's to show or save.
      data = { ...data, features: [], snap_guides: [], can_undo: false, can_redo: false, needs_rebuild: false };
      draftNodes = null;
      syncFeatureSelect();
      render();
      if (statusEl) statusEl.textContent = t('Loading vector layers…');
      try {
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/vector-edits`);
        const body = await res.json();
        if (!res.ok) throw new Error(body.error || t('Could not load vector layers.'));
        data = body;
        draftNodes = null;
        localUndo = [];
        localRedo = [];
        syncFeatureSelect();
        render();
        if (statusEl) {
          statusEl.textContent = t('Drawn lines change here. Terrain changes only after a rebuild.');
        }
      } catch (err) {
        if (statusEl) statusEl.textContent = err.message || t('Could not load vector layers.');
      }
    }

    async function persistCurrent(extraAction = 'save') {
      const worldId = activeWorldId();
      const feat = activeFeature();
      if (!worldId) return;
      let payload;
      if (extraAction === 'save') {
        if (!feat) return;
        payload = {
          action: 'save',
          id: feat.id,
          kind: feat.kind,
          name: feat.name,
          nodes: currentNodes(),
          snap: Boolean(snapCb?.checked),
        };
      } else {
        payload = { action: extraAction, id: feat?.id || '' };
      }
      const ask = ++saves;
      try {
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/vector-edits`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const body = await res.json();
        if (!res.ok) throw new Error(body.error || t('Could not save vector edit.'));
        data = body;
        // A node moved since this was sent has its own save to come: its line
        // stays as drawn, and under the hand that holds it.
        if (ask !== saves || dragging) { render(); return; }
        draftNodes = null;
        localUndo = [];
        localRedo = [];
        syncFeatureSelect();
        render();
        if (statusEl) {
          statusEl.textContent = extraAction === 'undo'
            ? t('Undid last saved vector edit.')
            : extraAction === 'redo'
              ? t('Redid vector edit.')
              : extraAction === 'reset'
                ? t('Restored original vector shape.')
                : t('Saved vector edit.');
        }
      } catch (err) {
        if (statusEl) statusEl.textContent = err.message || t('Could not save vector edit.');
      }
    }

    function pushLocalUndo() {
      const nodes = currentNodes();
      localUndo.push(nodes.map(p => [...p]));
      if (localUndo.length > 30) localUndo.shift();
      localRedo = [];
    }

    svg?.addEventListener('pointerdown', e => {
      const nodeEl = e.target.closest?.('[data-vec-node]');
      if (nodeEl) {
        const idx = Number(nodeEl.getAttribute('data-vec-node'));
        const feat = activeFeature();
        if (!feat) return;
        selectedNodeIdx = idx;
        if (!draftNodes) draftNodes = feat.nodes.map(p => [...p]);
        pushLocalUndo();
        dragging = { idx };
        svg.setPointerCapture?.(e.pointerId);
        render();
        return;
      }
      const featEl = e.target.closest?.('[data-vec-feature]');
      if (featEl) {
        selectedId = featEl.getAttribute('data-vec-feature') || '';
        draftNodes = null;
        selectedNodeIdx = 0;
        if (featureSel) featureSel.value = selectedId;
        render();
      }
    });

    svg?.addEventListener('pointermove', e => {
      if (!dragging || !draftNodes) return;
      const rect = svg.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const sx = ((e.clientX - rect.left) / rect.width) * W;
      const sy = ((e.clientY - rect.top) / rect.height) * H;
      let [lon, lat] = toLonLat(sx, sy);
      const feat = activeFeature();
      if (snapCb?.checked && feat && (feat.kind === 'realm_border' || feat.kind === 'province_border')) {
        const hit = snapToGuides(lon, lat, data.snap_guides, 2.0);
        if (hit) {
          lon = hit.lon;
          lat = hit.lat;
          if (snapStatusEl) {
            snapStatusEl.textContent = t('Snapped to {name}', { name: hit.name ? featureName(hit) : kindLabel(hit.kind) });
          }
        } else if (snapStatusEl) {
          snapStatusEl.textContent = '';
        }
      }
      draftNodes[dragging.idx] = [lon, lat];
      render();
    });

    svg?.addEventListener('pointerup', () => {
      if (!dragging) return;
      dragging = null;
      persistCurrent('save');
    });

    trigger.addEventListener('click', () => {
      if (!activeWorldId()) return;
      if (!dialog.open) dialog.showModal();
      if (kindFilter) {
        kindFilter.value = 'choose';
        kindFilter.focus();
      }
      load();
    });
    closeBtn?.addEventListener('click', () => dialog.close());
    kindFilter?.addEventListener('change', () => { syncFeatureSelect(); render(); });
    snapCb?.addEventListener('change', render);
    featureSel?.addEventListener('change', () => {
      selectedId = featureSel.value;
      draftNodes = null;
      selectedNodeIdx = 0;
      render();
    });
    addNodeBtn?.addEventListener('click', () => {
      const feat = activeFeature();
      if (!feat) return;
      if (!draftNodes) draftNodes = feat.nodes.map(p => [...p]);
      pushLocalUndo();
      const i = Math.min(selectedNodeIdx, draftNodes.length - 1);
      const j = feat.closed ? (i + 1) % draftNodes.length : Math.min(draftNodes.length - 1, i + 1);
      const mid = [
        Number(((draftNodes[i][0] + draftNodes[j][0]) / 2 + 0.35).toFixed(4)),
        Number(((draftNodes[i][1] + draftNodes[j][1]) / 2 + 0.25).toFixed(4)),
      ];
      draftNodes.splice(i + 1, 0, mid);
      selectedNodeIdx = i + 1;
      render();
      persistCurrent('save');
    });
    delNodeBtn?.addEventListener('click', () => {
      const feat = activeFeature();
      if (!feat) return;
      if (!draftNodes) draftNodes = feat.nodes.map(p => [...p]);
      const minPts = feat.closed ? 3 : 2;
      if (draftNodes.length <= minPts) return;
      pushLocalUndo();
      draftNodes.splice(selectedNodeIdx, 1);
      selectedNodeIdx = Math.max(0, selectedNodeIdx - 1);
      render();
      persistCurrent('save');
    });
    undoBtn?.addEventListener('click', () => {
      if (localUndo.length) {
        localRedo.push(currentNodes().map(p => [...p]));
        draftNodes = localUndo.pop();
        render();
      } else {
        persistCurrent('undo');
      }
    });
    redoBtn?.addEventListener('click', () => {
      if (localRedo.length) {
        localUndo.push(currentNodes().map(p => [...p]));
        draftNodes = localRedo.pop();
        render();
      } else {
        persistCurrent('redo');
      }
    });
    resetBtn?.addEventListener('click', () => persistCurrent('reset'));
    saveBtn?.addEventListener('click', () => persistCurrent('save'));
  }

  return { init, bezierPathD, splitAtEdge, snapToGuides, featureName, featureOptionLabel };
}));

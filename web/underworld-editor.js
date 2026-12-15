(() => {
  'use strict';

  const doc = document;
  const win = window;
  const root = typeof globalThis !== 'undefined' ? globalThis : win;
  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{([A-Za-z][A-Za-z0-9_]*)\}/g, (_, name) => String(values[name] ?? ''));
  const say = (record, field = 'error') => root.AtlasInterfaceLanguage?.say?.(
    record?.i18n?.[field], record?.[field]) ?? record?.[field] ?? '';
  const fetchFn = (...args) => (root.AtlasEditorBridge?.fetch || win.fetch)(...args);
  const node = id => doc.getElementById(id);
  const state = () => root.AtlasEditorBridge?.state || {};
  const clone = value => JSON.parse(JSON.stringify(value));
  const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  const round4 = value => Number(Number(value).toFixed(4));
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  const wrapLon = lon => ((Number(lon) + 180) % 360 + 360) % 360 - 180;

  const TOOL_LABELS = Object.freeze({
    cavern: 'Draw a cavern', sea: 'Draw a sea', tunnel: 'Draw a tunnel',
    river: 'Draw an underground river', 'erase-area': 'Erase an area',
    'erase-line': 'Erase a line', 'portal-place': 'Place a portal',
    'portal-move': 'Move a portal', 'portal-remove': 'Remove a portal',
    rename: 'Rename a place',
  });
  const GROUP_LABELS = Object.freeze({
    caverns: 'Cavern', seas: 'Underground sea', rivers: 'Underground river',
    tunnels: 'Tunnel', portals: 'Portal',
  });
  const EDIT_LABELS = Object.freeze({
    add_cavern: 'Cavern', erase_cavern: 'Cavern',
    add_sea: 'Underground sea', erase_sea: 'Underground sea',
    add_tunnel: 'Tunnel', erase_tunnel: 'Tunnel',
    add_river: 'Underground river', erase_river: 'Underground river',
    place_portal: 'Portal', move_portal: 'Portal', remove_portal: 'Portal',
    rename: 'Rename',
  });
  const PLACE_CLASS = Object.freeze({
    caverns: 'cavern', seas: 'sea', rivers: 'river', tunnels: 'tunnel', portals: 'portal',
  });
  const TIER_NUMBER = Object.freeze({ 'Upper realm': 1, 'Middle realm': 2, 'Deep realm': 3, upper: 1, middle: 2, deep: 3 });

  const ui = {
    open: false, dismissed: false, loaded: false, loading: false, busy: false,
    worldId: '', lastView: '',
    document: { schema_version: 1, revision: 0, edits: [] },
    places: [], unplaced: [], tiers: [],
    depth: 1, tool: 'cavern', cavernKind: 'mega_cavern', portalKind: 'cenote',
    eraseTarget: 'auto', name: '',
    selectedId: null, drawing: null, brush: null, drag: null, reposition: null,
    undo: [], redo: [], sculptTool: 'view',
    status: '', statusKind: '',
  };
  let editSequence = 0;
  let loadSequence = 0;
  let overlayFrame = 0;
  let queue = Promise.resolve();

  function newEditId() {
    editSequence += 1;
    return `edit_uw_ui_${Date.now().toString(36)}_${editSequence}`;
  }

  function enqueue(task) {
    const next = queue.then(task, task);
    queue = next.catch(() => {});
    return next;
  }

  function tool() { return ui.tool; }
  function isDrawingTool() {
    return ['cavern', 'sea', 'tunnel', 'river', 'erase-area', 'erase-line'].includes(ui.tool);
  }
  function isPolygonTool() { return ['cavern', 'sea', 'erase-area'].includes(ui.tool); }
  function isLineTool() { return ['tunnel', 'river', 'erase-line'].includes(ui.tool); }
  function isEraseTool() { return ['erase-area', 'erase-line'].includes(ui.tool); }

  function tierNumber(value) {
    if (typeof value === 'number' && value >= 1 && value <= 3) return value;
    if (value in TIER_NUMBER) return TIER_NUMBER[value];
    const row = ui.tiers.find(entry => entry.label === value || entry.key === value);
    if (row && Number.isInteger(Number(row.tier))) return Number(row.tier);
    return 1;
  }

  function kindLabel(key) { return t(EDIT_LABELS[key] || GROUP_LABELS[key] || 'Underworld'); }

  function setStatus(message, kind = '') {
    ui.status = message || '';
    ui.statusKind = kind;
    const line = node('underworld-status');
    if (line) {
      line.textContent = ui.status;
      line.classList.toggle('is-error', kind === 'error');
      line.classList.toggle('is-saved', kind === 'saved');
    }
  }

  function activeMap() {
    return state().activeLayer === 'underworld';
  }

  function currentWorld() {
    return state().activeWorldId || ui.worldId || '';
  }

  function geometry() { return win.AtlasMapGeometry || null; }
  function frame() { return root.AtlasEditorBridge?.currentGeoFrame?.() || null; }
  function mapImage() { return node('active-map-img'); }
  function plate() {
    const img = mapImage();
    const geo = geometry();
    return img && geo ? geo.geoRectInLayout?.(img, frame()) || null : null;
  }

  function mapPointAt(clientX, clientY) {
    const img = mapImage();
    const geo = geometry();
    if (!img || !geo) return null;
    const rect = geo.geoRectForImage?.(img, frame());
    const point = geo.pointToLatLon?.(rect, clientX, clientY, { slack: 1 });
    if (!point) return null;
    return { lat: round4(clamp(point.lat, -89.9999, 89.9999)), lon: round4(wrapLon(point.lon)) };
  }

  function screenOf(place, rect) {
    const geo = geometry();
    const fraction = geo?.latLonToFraction?.(place.lat, place.lon);
    if (!rect || !fraction) return null;
    return { x: rect.left + fraction.x * rect.width, y: rect.top + fraction.y * rect.height };
  }

  function hitPlace(event, groups) {
    const img = mapImage();
    const geo = geometry();
    if (!img || !geo) return null;
    const rect = geo.geoRectForImage?.(img, frame());
    if (!rect) return null;
    let best = null;
    let bestDistance = 17;
    for (const place of ui.places) {
      if (groups && !groups.includes(place.group)) continue;
      if (!Number.isFinite(Number(place.lat)) || !Number.isFinite(Number(place.lon))) continue;
      const at = screenOf(place, rect);
      if (!at) continue;
      const distance = Math.hypot(at.x - event.clientX, at.y - event.clientY);
      if (distance <= bestDistance) {
        best = place;
        bestDistance = distance;
      }
    }
    return best;
  }

  function radiusFor(place) {
    const zoom = Math.max(0.25, Number(state().mapZoom) || 1);
    if (place.group === 'portals') return 6.5 / zoom;
    return (place.source === 'author' ? 4.8 : 2.8) / zoom;
  }

  function overlayPoint(place, plateRect) {
    const fraction = geometry()?.latLonToFraction?.(place.lat, place.lon);
    if (!plateRect || !fraction) return null;
    return { x: fraction.x * plateRect.width, y: fraction.y * plateRect.height };
  }

  function scheduleOverlay() {
    if (overlayFrame) return;
    const raf = win.requestAnimationFrame || (fn => win.setTimeout(fn, 16));
    overlayFrame = raf(() => {
      overlayFrame = 0;
      drawOverlay();
    });
  }

  function drawOverlay() {
    const svg = node('underworld-draw-overlay');
    if (!svg) return;
    const visible = ui.open && activeMap() && ui.loaded;
    if (!visible) {
      svg.classList.add('hidden');
      svg.innerHTML = '';
      return;
    }
    const img = mapImage();
    const geo = geometry();
    const plateRect = plate();
    if (!img || !geo || !plateRect) {
      svg.classList.add('hidden');
      svg.innerHTML = '';
      return;
    }
    const zoom = Math.max(0.25, Number(state().mapZoom) || 1);
    geo.fitPlateOverlay?.(svg, plateRect, zoom);
    svg.setAttribute('viewBox', `0 0 ${plateRect.width.toFixed(2)} ${plateRect.height.toFixed(2)}`);
    const parts = [];
    for (const place of ui.places) {
      const point = overlayPoint(place, plateRect);
      if (!point) continue;
      const selected = place.id && place.id === ui.selectedId;
      const classes = ['underworld-place', PLACE_CLASS[place.group] || 'cavern', selected ? 'selected' : '']
        .filter(Boolean).join(' ');
      parts.push(`<circle class="${classes}" cx="${point.x.toFixed(2)}" cy="${point.y.toFixed(2)}" r="${radiusFor(place).toFixed(2)}"><title>${escapeHtml(place.name || GROUP_LABELS[place.group] || '')}</title></circle>`);
    }
    if (ui.drag) {
      const from = overlayPoint(ui.drag.place, plateRect);
      const to = overlayPoint({ lat: ui.drag.current.lat, lon: ui.drag.current.lon }, plateRect);
      if (from && to) {
        parts.push(`<line class="underworld-drag-line" x1="${from.x.toFixed(2)}" y1="${from.y.toFixed(2)}" x2="${to.x.toFixed(2)}" y2="${to.y.toFixed(2)}"></line>`);
        parts.push(`<circle class="underworld-place portal selected" cx="${to.x.toFixed(2)}" cy="${to.y.toFixed(2)}" r="${(6.5 / zoom).toFixed(2)}"></circle>`);
      }
    }
    const drawing = ui.drawing;
    if (drawing) {
      const points = drawing.points.map(point => overlayPoint(point, plateRect)).filter(Boolean);
      const erasing = ['erase-area', 'erase-line'].includes(drawing.tool);
      if (points.length) {
        if (drawing.type === 'polygon') {
          if (points.length >= 3) {
            parts.push(`<polygon class="underworld-draw-shape${erasing ? ' erasing' : ''}" points="${points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ')}"></polygon>`);
          } else {
            parts.push(`<polyline class="underworld-draw-line${erasing ? ' erasing' : ''}" points="${points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ')}"></polyline>`);
          }
        } else {
          parts.push(`<polyline class="underworld-draw-line${erasing ? ' erasing' : ''}" points="${points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ')}"></polyline>`);
        }
        for (const point of points) {
          parts.push(`<circle class="underworld-draw-vertex" cx="${point.x.toFixed(2)}" cy="${point.y.toFixed(2)}" r="${(3.2 / zoom).toFixed(2)}"></circle>`);
        }
      }
    }
    svg.innerHTML = parts.join('');
    svg.classList.remove('hidden');
  }

  function eraseTargets() {
    const select = node('underworld-erase-target');
    if (!select) return;
    const area = ui.tool === 'erase-area';
    const choices = area
      ? [['auto', 'Automatic'], ['cavern', 'Cavern'], ['sea', 'Underground sea']]
      : [['auto', 'Automatic'], ['tunnel', 'Tunnel'], ['river', 'Underground river']];
    const previous = ui.eraseTarget;
    select.innerHTML = choices.map(([value, label]) =>
      `<option value="${value}" data-i18n="${escapeHtml(label)}">${escapeHtml(t(label))}</option>`).join('');
    select.dataset.eraseTool = ui.tool;
    ui.eraseTarget = choices.some(([value]) => value === previous) ? previous : 'auto';
    select.value = ui.eraseTarget;
  }

  function renderControls() {
    const depth = node('underworld-depth');
    const toolSelect = node('underworld-tool');
    const cavernSelect = node('underworld-cavern-kind');
    const portalSelect = node('underworld-portal-kind');
    const nameInput = node('underworld-name');
    if (depth) depth.value = String(ui.depth);
    if (toolSelect) toolSelect.value = ui.tool;
    if (cavernSelect) cavernSelect.value = ui.cavernKind;
    if (portalSelect) portalSelect.value = ui.portalKind;
    if (nameInput && doc.activeElement !== nameInput) nameInput.value = ui.name;
    const cavernRow = node('underworld-cavern-row');
    const portalRow = node('underworld-portal-row');
    const eraseRow = node('underworld-erase-row');
    if (cavernRow) cavernRow.hidden = false;
    if (portalRow) portalRow.hidden = false;
    if (eraseRow) eraseRow.hidden = !isEraseTool();
    if (isEraseTool()) {
      const select = node('underworld-erase-target');
      if (!select || select.dataset.eraseTool !== ui.tool) eraseTargets();
      else select.value = ui.eraseTarget;
    }
    const cancel = node('underworld-cancel');
    if (cancel) cancel.hidden = !(ui.drawing || ui.reposition);
    const undo = node('underworld-undo');
    if (undo) undo.disabled = ui.busy || !ui.undo.length;
    const redo = node('underworld-redo');
    if (redo) redo.disabled = ui.busy || !ui.redo.length;
    const selectedLine = node('underworld-selected');
    if (selectedLine) {
      const place = ui.selectedId ? ui.places.find(row => row.id === ui.selectedId) : null;
      if (place && ui.tool === 'rename') {
        selectedLine.hidden = false;
        selectedLine.textContent = t('Rename “{name}”: type the new name and press Enter.', {
          name: place.name || kindLabel(place.kind),
        });
      } else {
        selectedLine.hidden = true;
        selectedLine.textContent = '';
      }
    }
    const statusLine = node('underworld-status');
    if (statusLine) {
      statusLine.textContent = ui.status;
      statusLine.classList.toggle('is-error', ui.statusKind === 'error');
      statusLine.classList.toggle('is-saved', ui.statusKind === 'saved');
    }
    renderUnplaced();
  }

  function renderUnplaced() {
    const section = node('underworld-unplaced');
    const summary = node('underworld-unplaced-summary');
    const list = node('underworld-unplaced-list');
    if (!section || !summary || !list) return;
    const rows = Array.isArray(ui.unplaced) ? ui.unplaced : [];
    if (!rows.length) {
      section.hidden = true;
      summary.textContent = '';
      list.innerHTML = '';
      return;
    }
    section.hidden = false;
    const kinds = rows.map(item => {
      const edit = ui.document.edits.find(entry => entry.id === item.id);
      return kindLabel(edit?.kind || item.kind || '');
    }).join(', ');
    summary.textContent = t('{count} edits have no ground: {kinds}', { count: rows.length, kinds });
    list.innerHTML = rows.map(item => {
      const edit = ui.document.edits.find(entry => entry.id === item.id);
      const canMove = Boolean(edit && (Array.isArray(edit.polygon) && edit.polygon.length
        || Array.isArray(edit.points) && edit.points.length
        || Number.isFinite(Number(edit.lat)) && Number.isFinite(Number(edit.lon))));
      const move = canMove
        ? `<button type="button" class="btn btn-ghost btn-sm" data-underworld-move="${escapeHtml(item.id)}">${escapeHtml(t('Move'))}</button>`
        : '';
      return `<li data-unplaced-id="${escapeHtml(item.id)}"><span class="underworld-unplaced-text">${escapeHtml(kindLabel(edit?.kind || item.kind || ''))}: ${escapeHtml(t(item.reason || ''))}</span><span class="underworld-unplaced-actions">${move}<button type="button" class="btn btn-ghost btn-sm" data-underworld-delete="${escapeHtml(item.id)}">${escapeHtml(t('Delete'))}</button></span></li>`;
    }).join('');
  }

  function renderAll() {
    renderControls();
    updateSculptHint();
    scheduleOverlay();
  }

  function adopt(data) {
    ui.document = {
      schema_version: Number.isInteger(data?.schema_version) ? data.schema_version : 1,
      revision: Number.isInteger(data?.revision) ? data.revision : 0,
      edits: Array.isArray(data?.edits) ? clone(data.edits) : [],
    };
    ui.places = Array.isArray(data?.places) ? clone(data.places) : [];
    ui.unplaced = Array.isArray(data?.unplaced) ? clone(data.unplaced) : [];
    ui.tiers = Array.isArray(data?.tiers) ? clone(data.tiers) : [];
  }

  function resetData(worldId) {
    loadSequence += 1;
    ui.worldId = worldId;
    ui.loaded = false;
    ui.loading = false;
    ui.document = { schema_version: 1, revision: 0, edits: [] };
    ui.places = [];
    ui.unplaced = [];
    ui.tiers = [];
    ui.undo = [];
    ui.redo = [];
    ui.selectedId = null;
    ui.name = '';
    ui.drawing = null;
    ui.brush = null;
    ui.drag = null;
    ui.reposition = null;
    const nameInput = node('underworld-name');
    if (nameInput) nameInput.value = '';
  }

  async function load({ quiet = false, resetHistory = false } = {}) {
    const world = currentWorld();
    if (!world) return false;
    const sequence = ++loadSequence;
    ui.loading = true;
    if (resetHistory) { ui.undo = []; ui.redo = []; }
    if (!quiet) setStatus(t('Reading Underworld edits…'));
    try {
      const response = await fetchFn(
        `/api/worlds/${encodeURIComponent(world)}/underworld-edits?places=1`);
      const data = await response.json().catch(() => ({}));
      if (sequence !== loadSequence || currentWorld() !== world) return false;
      if (!response.ok) {
        ui.loading = false;
        setStatus(say(data, 'error') || t('The Underworld edits could not be read.'), 'error');
        renderAll();
        return false;
      }
      ui.worldId = world;
      adopt(data);
      ui.loaded = true;
      ui.loading = false;
      if (resetHistory) { ui.undo = []; ui.redo = []; }
      if (!quiet) setStatus('');
      renderAll();
      return true;
    } catch (error) {
      if (sequence !== loadSequence) return false;
      ui.loading = false;
      setStatus(t('The Underworld edits could not be read.'), 'error');
      renderAll();
      return false;
    }
  }

  async function refreshPlaces(world) {
    try {
      const response = await fetchFn(
        `/api/worlds/${encodeURIComponent(world)}/underworld-edits?places=1`);
      if (!response.ok) return false;
      const data = await response.json().catch(() => ({}));
      if (currentWorld() !== world) return false;
      if (data.revision === ui.document.revision) {
        ui.places = Array.isArray(data.places) ? clone(data.places) : [];
        ui.unplaced = Array.isArray(data.unplaced) ? clone(data.unplaced) : [];
        ui.tiers = Array.isArray(data.tiers) ? clone(data.tiers) : [];
        return true;
      }
      adopt(data);
      ui.loaded = true;
      return true;
    } catch (error) {
      return false;
    }
  }

  function refreshMap() {
    if (doc.dispatchEvent && win.CustomEvent) {
      doc.dispatchEvent(new win.CustomEvent('atlas:refresh-active-map', { detail: { refresh: true } }));
    }
  }

  async function reloadAfterConflict(data) {
    const message = t('The Underworld edits changed in another window. The latest edits were reloaded.');
    await load({ quiet: true, resetHistory: true });
    setStatus(message, 'error');
    renderAll();
  }

  async function performSave(producer, mode = 'edit') {
      const world = currentWorld();
      if (!world) return false;
      const before = clone(ui.document.edits);
      let next;
      try {
        next = producer(before);
      } catch (error) {
        setStatus(error?.message || t('The Underworld edits could not be saved.'), 'error');
        renderControls();
        return false;
      }
      if (!Array.isArray(next)) return false;
      ui.busy = true;
      setStatus(t('Saving…'));
      renderControls();
      try {
        const response = await fetchFn(
          `/api/worlds/${encodeURIComponent(world)}/underworld-edits`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ revision: ui.document.revision, edits: next }),
          });
        const data = await response.json().catch(() => ({}));
        if (response.status === 409) {
          ui.busy = false;
          await reloadAfterConflict(data);
          return false;
        }
        if (!response.ok) {
          ui.busy = false;
          setStatus(say(data, 'error') || t('The Underworld edits could not be saved.'), 'error');
          renderControls();
          return false;
        }
        if (currentWorld() !== world) { ui.busy = false; return false; }
        ui.document = {
          schema_version: Number.isInteger(data.schema_version) ? data.schema_version : 1,
          revision: Number.isInteger(data.revision) ? data.revision : ui.document.revision + 1,
          edits: Array.isArray(data.edits) ? clone(data.edits) : clone(next),
        };
        if (mode === 'edit') {
          ui.undo.push(before);
          if (ui.undo.length > 60) ui.undo.shift();
          ui.redo = [];
        } else if (mode === 'undo') {
          ui.redo.push(before);
        } else if (mode === 'redo') {
          ui.undo.push(before);
        }
        await refreshPlaces(world);
        refreshMap();
        ui.busy = false;
        setStatus(t('Saved.'), 'saved');
        renderAll();
        return true;
      } catch (error) {
        ui.busy = false;
        setStatus(t('The Underworld edits could not be saved.'), 'error');
        renderControls();
        return false;
      }
  }

  function saveEdits(producer, mode = 'edit') {
    return enqueue(() => performSave(producer, mode));
  }

  function commitEdit(edit, mode = 'edit') {
    return saveEdits(current => [...clone(current), edit], mode);
  }

  function commitEdits(edits, mode = 'edit') {
    return saveEdits(current => [...clone(current), ...clone(edits)], mode);
  }

  function undo() {
    if (ui.busy || !ui.undo.length) return;
    enqueue(async () => {
      if (!ui.undo.length || ui.busy) return;
      const target = clone(ui.undo[ui.undo.length - 1]);
      const ok = await performSave(() => target, 'undo');
      if (ok) ui.undo.pop();
    });
  }

  function redo() {
    if (ui.busy || !ui.redo.length) return;
    enqueue(async () => {
      if (!ui.redo.length || ui.busy) return;
      const target = clone(ui.redo[ui.redo.length - 1]);
      const ok = await performSave(() => target, 'redo');
      if (ok) ui.redo.pop();
    });
  }

  function polygonContains(polygon, lat, lon) {
    let inside = false;
    for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
      const yi = Number(polygon[i].lat), xi = Number(polygon[i].lon);
      const yj = Number(polygon[j].lat), xj = Number(polygon[j].lon);
      if ((yi > lat) !== (yj > lat) && lon < (xj - xi) * (lat - yi) / (yj - yi) + xi) {
        inside = !inside;
      }
    }
    return inside;
  }

  function featureHitsPolygon(place, polygon) {
    if (polygonContains(polygon, Number(place.lat), Number(place.lon))) return true;
    if (Array.isArray(place.polygon) && place.polygon.length) {
      if (place.polygon.some(point => polygonContains(polygon, Number(point.lat), Number(point.lon)))) return true;
      if (polygon.some(point => polygonContains(place.polygon, Number(point.lat), Number(point.lon)))) return true;
    }
    if (Array.isArray(place.points) && place.points.length) {
      if (place.points.some(point => polygonContains(polygon, Number(point[1]), Number(point[0])))) return true;
    }
    return false;
  }

  function segmentsCross(a, b, c, d) {
    const cross = (p, q, r) => (q.lon - p.lon) * (r.lat - p.lat) - (q.lat - p.lat) * (r.lon - p.lon);
    const d1 = cross(a, b, c), d2 = cross(a, b, d), d3 = cross(c, d, a), d4 = cross(c, d, b);
    return ((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0))
      && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0));
  }

  function pointSegmentDistance(point, a, b) {
    const dx = b.lon - a.lon, dy = b.lat - a.lat;
    if (dx === 0 && dy === 0) return Math.hypot(point.lon - a.lon, point.lat - a.lat);
    const t = clamp(((point.lon - a.lon) * dx + (point.lat - a.lat) * dy) / (dx * dx + dy * dy), 0, 1);
    return Math.hypot(point.lon - (a.lon + t * dx), point.lat - (a.lat + t * dy));
  }

  function featureHitsLine(place, line) {
    const points = Array.isArray(place.points)
      ? place.points.map(pair => ({ lat: Number(pair[1]), lon: Number(pair[0]) }))
      : (Number.isFinite(Number(place.lat)) && Number.isFinite(Number(place.lon))
        ? [{ lat: Number(place.lat), lon: Number(place.lon) }] : []);
    if (!points.length || line.length < 2) return false;
    if (place.group !== 'tunnels' && place.group !== 'rivers') {
      if (points.some(point => line.some((a, index) => index < line.length - 1
        && pointSegmentDistance(point, a, line[index + 1]) < 0.35))) return true;
    }
    const tolerance = 0.35;
    for (let i = 0; i < line.length - 1; i += 1) {
      const a = line[i], b = line[i + 1];
      for (const point of points) {
        if (pointSegmentDistance(point, a, b) < tolerance) return true;
      }
    }
    for (let i = 0; i < line.length - 1; i += 1) {
      for (let j = 0; j < points.length - 1; j += 1) {
        if (segmentsCross(line[i], line[i + 1], points[j], points[j + 1])) return true;
      }
    }
    return false;
  }

  function eraseEditsForPolygon(polygon) {
    const group = ui.eraseTarget === 'cavern' ? 'caverns' : ui.eraseTarget === 'sea' ? 'seas' : 'auto';
    let groups;
    if (group === 'auto') {
      groups = [];
      if (ui.places.some(place => place.group === 'caverns' && featureHitsPolygon(place, polygon))) groups.push('cavern');
      if (ui.places.some(place => place.group === 'seas' && featureHitsPolygon(place, polygon))) groups.push('sea');
    } else {
      groups = [group];
    }
    if (!groups.length) return null;
    return groups.map(name => ({
      id: newEditId(), kind: name === 'cavern' ? 'erase_cavern' : 'erase_sea',
      tier: ui.depth, polygon: clone(polygon),
    }));
  }

  function eraseEditsForLine(points) {
    const group = ui.eraseTarget === 'tunnel' ? 'tunnel' : ui.eraseTarget === 'river' ? 'river' : 'auto';
    let groups;
    if (group === 'auto') {
      groups = [];
      if (ui.places.some(place => place.group === 'tunnels' && featureHitsLine(place, points))) groups.push('tunnel');
      if (ui.places.some(place => place.group === 'rivers' && featureHitsLine(place, points))) groups.push('river');
    } else {
      groups = [group];
    }
    if (!groups.length) return null;
    return groups.map(name => ({
      id: newEditId(), kind: name === 'tunnel' ? 'erase_tunnel' : 'erase_river',
      tier: ui.depth, points: clone(points),
    }));
  }

  function finishDrawing() {
    const drawing = ui.drawing;
    if (!drawing) return;
    const points = drawing.points.map(point => ({ lat: point.lat, lon: point.lon }));
    if (drawing.type === 'polygon') {
      if (points.length >= 2) {
        const first = points[0], last = points[points.length - 1];
        if (points.length >= 3 && Math.hypot(first.lat - last.lat, first.lon - last.lon) < 0.02) points.pop();
      }
      if (points.length < 3) {
        setStatus(t('A cavern or sea needs at least three corners.'), 'error');
        return;
      }
      const name = ui.name.trim();
      if (drawing.tool === 'erase-area') {
        ui.drawing = null;
        ui.brush = null;
        saveEdits(current => {
          const edits = eraseEditsForPolygon(points);
          if (!edits) throw new Error(t('Nothing to erase there.'));
          return [...clone(current), ...clone(edits)];
        });
        renderControls();
        scheduleOverlay();
        return;
      }
      const kind = drawing.tool === 'cavern' ? 'add_cavern' : 'add_sea';
      const edit = { id: newEditId(), kind, tier: ui.depth, polygon: points };
      if (drawing.tool === 'cavern') edit.cavern_kind = ui.cavernKind;
      if (name) edit.name = name;
      ui.drawing = null;
      ui.name = '';
      const input = node('underworld-name');
      if (input) input.value = '';
      commitEdit(edit);
      renderControls();
      scheduleOverlay();
      return;
    }
    if (points.length >= 2) {
      const first = points[0], last = points[points.length - 1];
      if (Math.hypot(first.lat - last.lat, first.lon - last.lon) < 0.01) points.pop();
    }
    if (points.length < 2) {
      setStatus(t('A tunnel or river needs at least two points.'), 'error');
      return;
    }
    const name = ui.name.trim();
    if (drawing.tool === 'erase-line') {
      ui.drawing = null;
      ui.brush = null;
      saveEdits(current => {
        const edits = eraseEditsForLine(points);
        if (!edits) throw new Error(t('Nothing to erase there.'));
        return [...clone(current), ...clone(edits)];
      });
      renderControls();
      scheduleOverlay();
      return;
    }
    const edit = {
      id: newEditId(), kind: drawing.tool === 'river' ? 'add_river' : 'add_tunnel',
      tier: ui.depth, points,
    };
    if (name) edit.name = name;
    ui.drawing = null;
    ui.name = '';
    const input = node('underworld-name');
    if (input) input.value = '';
    commitEdit(edit);
    renderControls();
    scheduleOverlay();
  }

  function cancelInteraction() {
    ui.drawing = null;
    ui.brush = null;
    ui.drag = null;
    ui.reposition = null;
    renderControls();
    scheduleOverlay();
  }

  function addDrawingPoint(point) {
    if (!ui.drawing) {
      ui.drawing = {
        tool: ui.tool,
        type: isPolygonTool() ? 'polygon' : 'line',
        points: [],
      };
    }
    const points = ui.drawing.points;
    if (points.length && Math.hypot(points[points.length - 1].lat - point.lat,
      points[points.length - 1].lon - point.lon) < 0.01) return;
    points.push(point);
    if (ui.drawing.type === 'polygon') {
      setStatus(ui.drawing.points.length === 1
        ? t('Click to add the next corner; double-click or Enter closes the shape; Escape cancels.')
        : t('Click to add corners; double-click or Enter closes the shape; Backspace removes the last point; Escape cancels.'));
    } else {
      setStatus(ui.drawing.points.length === 1
        ? t('Click to add the next point; double-click or Enter finishes the line; Escape cancels.')
        : t('Click points; double-click or Enter finishes the line; Backspace removes the last point; Escape cancels.'));
    }
    renderControls();
    scheduleOverlay();
  }

  function centroidOf(points) {
    const total = points.reduce((sum, point) => ({
      lat: sum.lat + Number(point.lat), lon: sum.lon + Number(point.lon),
    }), { lat: 0, lon: 0 });
    return { lat: total.lat / points.length, lon: total.lon / points.length };
  }

  function shiftPoint(point, delta) {
    return {
      lat: round4(clamp(Number(point.lat) + delta.lat, -89.9999, 89.9999)),
      lon: round4(wrapLon(Number(point.lon) + delta.lon)),
    };
  }

  function moveEditTo(edit, point) {
    const next = clone(edit);
    if (Array.isArray(next.polygon) && next.polygon.length) {
      const centre = centroidOf(next.polygon);
      const delta = { lat: point.lat - centre.lat, lon: point.lon - centre.lon };
      next.polygon = next.polygon.map(corner => shiftPoint(corner, delta));
    } else if (Array.isArray(next.points) && next.points.length) {
      const centre = centroidOf(next.points);
      const delta = { lat: point.lat - centre.lat, lon: point.lon - centre.lon };
      next.points = next.points.map(corner => shiftPoint(corner, delta));
    } else {
      next.lat = point.lat;
      next.lon = point.lon;
    }
    return next;
  }

  function commitReposition(point) {
    const target = ui.reposition;
    if (!target) return;
    const index = ui.document.edits.findIndex(edit => edit.id === target.editId);
    if (index < 0) {
      ui.reposition = null;
      renderControls();
      return;
    }
    const nextEdit = moveEditTo(ui.document.edits[index], point);
    ui.reposition = null;
    saveEdits(current => current.map((edit, position) => position === index ? nextEdit : edit));
    renderControls();
    scheduleOverlay();
  }

  function commitRename() {
    if (ui.tool !== 'rename' || !ui.selectedId) return;
    const place = ui.places.find(row => row.id === ui.selectedId);
    if (!place) return;
    const value = (node('underworld-name')?.value ?? ui.name).trim();
    if (!value) {
      setStatus(t('Choose a name for the place.'), 'error');
      return;
    }
    if (value === (place.name || '')) return;
    const edit = {
      id: newEditId(), kind: 'rename', tier: tierNumber(place.tier),
      target_id: place.id, name: value,
    };
    ui.name = '';
    const input = node('underworld-name');
    if (input) input.value = '';
    ui.selectedId = null;
    commitEdit(edit);
    renderControls();
  }

  function onPointerDown(event) {
    if (!ui.open || !activeMap() || ui.loading || event.button !== 0) return;
    if (!event.target?.closest?.('#map-container')) return;
    if (event.target?.closest?.('input, textarea, select, button, a')) return;
    if (doc.activeElement?.matches?.('input, textarea, select')) doc.activeElement.blur?.();
    const point = mapPointAt(event.clientX, event.clientY);
    if (!point) return;
    if (ui.reposition) {
      event.preventDefault();
      event.stopPropagation();
      commitReposition(point);
      return;
    }
    if (ui.tool === 'portal-place') {
      event.preventDefault();
      event.stopPropagation();
      const name = ui.name.trim();
      const edit = {
        id: newEditId(), kind: 'place_portal', tier: ui.depth,
        lat: point.lat, lon: point.lon, portal_kind: ui.portalKind,
      };
      if (name) edit.name = name;
      ui.name = '';
      const input = node('underworld-name');
      if (input) input.value = '';
      commitEdit(edit);
      renderControls();
      return;
    }
    if (ui.tool === 'portal-remove') {
      const place = hitPlace(event, ['portals']);
      event.preventDefault();
      event.stopPropagation();
      if (!place) {
        setStatus(t('Click a portal to remove it.'), 'error');
        return;
      }
      ui.selectedId = place.id;
      commitEdit({
        id: newEditId(), kind: 'remove_portal', tier: tierNumber(place.tier),
        target_id: place.id,
      });
      renderControls();
      return;
    }
    if (ui.tool === 'portal-move') {
      const place = hitPlace(event, ['portals']);
      event.preventDefault();
      event.stopPropagation();
      if (!place) {
        setStatus(t('Click a portal to move it.'), 'error');
        return;
      }
      ui.selectedId = place.id;
      ui.drag = {
        place: clone(place),
        current: { lat: Number(place.lat), lon: Number(place.lon) },
        startX: event.clientX, startY: event.clientY, moved: false,
      };
      setStatus(t('Drag the portal to its new site and release.'));
      renderControls();
      scheduleOverlay();
      return;
    }
    if (ui.tool === 'rename') {
      const place = hitPlace(event);
      event.preventDefault();
      event.stopPropagation();
      if (!place) {
        setStatus(t('Click a place to rename it.'), 'error');
        return;
      }
      ui.selectedId = place.id;
      ui.name = place.name || '';
      const input = node('underworld-name');
      if (input) {
        input.value = ui.name;
        input.focus();
        input.select?.();
      }
      setStatus(t('Choose the new name, then press Enter.'));
      renderControls();
      scheduleOverlay();
      return;
    }
    if (!isDrawingTool()) return;
    event.preventDefault();
    event.stopPropagation();
    if (isPolygonTool() && ui.drawing && ui.drawing.type === 'polygon'
      && ui.drawing.points.length >= 3) {
      const first = ui.drawing.points[0];
      const rect = geometry()?.geoRectForImage?.(mapImage(), frame());
      const at = screenOf(first, rect);
      if (at && Math.hypot(at.x - event.clientX, at.y - event.clientY) <= 13) {
        finishDrawing();
        return;
      }
    }
    addDrawingPoint(point);
    if (ui.drawing?.type === 'line') {
      ui.brush = {
        tool: ui.tool, startX: event.clientX, startY: event.clientY,
        lastX: event.clientX, lastY: event.clientY, moved: false,
      };
    }
  }

  function onPointerMove(event) {
    if (ui.brush) {
      const brush = ui.brush;
      if (!ui.drawing || ui.drawing.type !== 'line' || ui.drawing.tool !== brush.tool) {
        ui.brush = null;
      } else {
        if (Math.hypot(event.clientX - brush.startX, event.clientY - brush.startY) > 3) {
          brush.moved = true;
        }
        if (Math.hypot(event.clientX - brush.lastX, event.clientY - brush.lastY) >= 5) {
          const next = mapPointAt(event.clientX, event.clientY);
          if (next) {
            brush.lastX = event.clientX;
            brush.lastY = event.clientY;
            addDrawingPoint(next);
          }
        }
        event.preventDefault?.();
        return;
      }
    }
    if (!ui.drag) return;
    const point = mapPointAt(event.clientX, event.clientY);
    if (!point) return;
    const moved = Math.hypot(event.clientX - ui.drag.startX, event.clientY - ui.drag.startY) > 2
      || Math.hypot(point.lat - Number(ui.drag.place.lat), point.lon - Number(ui.drag.place.lon)) > 0.0001;
    ui.drag.current = point;
    ui.drag.moved = ui.drag.moved || moved;
    event.preventDefault?.();
    scheduleOverlay();
  }

  function onPointerUp(event) {
    if (ui.brush) {
      const brush = ui.brush;
      ui.brush = null;
      if (brush.moved && ui.drawing && ui.drawing.type === 'line'
        && ui.drawing.points.length >= 2) {
        finishDrawing();
        return;
      }
      renderControls();
      scheduleOverlay();
    }
    if (!ui.drag) return;
    const drag = ui.drag;
    ui.drag = null;
    const point = drag.moved ? drag.current : null;
    scheduleOverlay();
    if (!point || Math.hypot(point.lat - Number(drag.place.lat), point.lon - Number(drag.place.lon)) < 0.005) {
      renderControls();
      return;
    }
    commitEdit({
      id: newEditId(), kind: 'move_portal', tier: tierNumber(drag.place.tier),
      target_id: drag.place.id, lat: point.lat, lon: point.lon,
    });
    renderControls();
  }

  function onKeyDown(event) {
    if (!ui.open || !activeMap()) return;
    const typing = event.target?.closest?.('input, textarea, select, [contenteditable="true"]');
    if (event.key === 'Escape') {
      if (ui.drawing || ui.drag || ui.reposition) {
        event.preventDefault();
        cancelInteraction();
        setStatus('');
        return;
      }
      if (ui.selectedId) {
        event.preventDefault();
        ui.selectedId = null;
        if (typing) event.target.blur?.();
        renderControls();
        scheduleOverlay();
        return;
      }
    }
    if (ui.drawing && event.key === 'Enter') {
      event.preventDefault();
      finishDrawing();
      return;
    }
    if (typing) {
      if (event.target?.id === 'underworld-name' && event.key === 'Enter' && ui.tool === 'rename') {
        event.preventDefault();
        commitRename();
      }
      return;
    }
    const mod = event.ctrlKey || event.metaKey;
    if (mod && (event.key === 'z' || event.key === 'Z')) {
      event.preventDefault();
      if (event.shiftKey) redo(); else undo();
      return;
    }
    if (mod && (event.key === 'y' || event.key === 'Y')) {
      event.preventDefault();
      redo();
      return;
    }
    if (ui.drawing) {
      if (event.key === 'Enter') {
        event.preventDefault();
        finishDrawing();
        return;
      }
      if (event.key === 'Backspace' || event.key === 'Delete') {
        event.preventDefault();
        ui.drawing.points.pop();
        if (!ui.drawing.points.length) ui.drawing = null;
        renderControls();
        scheduleOverlay();
        return;
      }
    }
  }

  function onDoubleClick(event) {
    if (!ui.open || !activeMap() || !ui.drawing) return;
    if (!event.target?.closest?.('#map-container')) return;
    event.preventDefault();
    event.stopPropagation();
    const drawing = ui.drawing;
    if (!drawing) return;
    const points = drawing.points;
    if (points.length >= 2) {
      const last = points[points.length - 1], before = points[points.length - 2];
      if (Math.hypot(last.lat - before.lat, last.lon - before.lon) < 0.01) points.pop();
    }
    finishDrawing();
  }

  function onUnplacedClick(event) {
    const move = event.target?.closest?.('[data-underworld-move]');
    if (move) {
      event.preventDefault();
      const id = move.getAttribute('data-underworld-move');
      if (!id) return;
      const edit = ui.document.edits.find(entry => entry.id === id);
      if (!edit) return;
      ui.drawing = null;
      ui.reposition = { editId: id };
      setStatus(t('Click the map to move this edit there; Escape cancels.'));
      renderControls();
      scheduleOverlay();
      return;
    }
    const remove = event.target?.closest?.('[data-underworld-delete]');
    if (remove) {
      event.preventDefault();
      const id = remove.getAttribute('data-underworld-delete');
      if (!id) return;
      saveEdits(current => current.filter(edit => edit.id !== id));
    }
  }

  function closePanel() {
    ui.dismissed = true;
    ui.open = false;
    const panel = node('underworld-editor');
    if (panel) panel.classList.add('hidden');
    cancelInteraction();
    setStatus('');
    updateSculptHint();
  }

  function showPanel() {
    ui.open = true;
    const panel = node('underworld-editor');
    if (!panel) return;
    panel.classList.remove('hidden');
    const activate = () => {
      const tab = doc.querySelector('.panel-dock-tabs button[data-panel="underworld-editor"]');
      if (!tab || tab.getAttribute('aria-pressed') === 'true') return;
      tab.dispatchEvent(new win.MouseEvent('click', { bubbles: true, detail: 1 }));
    };
    activate();
    if (typeof win.requestAnimationFrame === 'function') win.requestAnimationFrame(activate);
    win.setTimeout(activate, 30);
  }

  async function ensureLoaded() {
    const world = currentWorld();
    if (!world) return;
    if (ui.worldId !== world) resetData(world);
    if (ui.loaded || ui.loading) { renderControls(); scheduleOverlay(); return; }
    await load();
  }

  function syncLayer({ force = false } = {}) {
    const view = state().activeLayer || ui.lastView;
    const world = currentWorld();
    if (view === 'underworld' && world) {
      if (ui.worldId !== world || force) {
        resetData(world);
        ui.dismissed = false;
      }
      if (!ui.dismissed) {
        showPanel();
        ensureLoaded();
      } else if (!ui.open) {
        drawOverlay();
      }
    } else if (view) {
      ui.open = false;
      const panel = node('underworld-editor');
      if (panel) panel.classList.add('hidden');
      cancelInteraction();
      drawOverlay();
    }
    updateSculptHint();
  }

  function updateSculptHint() {
    const hint = node('underworld-sculpt-hint');
    if (!hint) return;
    const toolbar = node('editor-toolbar');
    const sculptOpen = Boolean(toolbar?.open);
    const sculpting = sculptOpen && Boolean(ui.sculptTool) && !['view', 'select'].includes(ui.sculptTool);
    const show = activeMap() && Boolean(currentWorld()) && sculpting;
    hint.hidden = !show;
  }

  function onMapViewChanged(event) {
    const view = event?.detail?.view || state().activeLayer || '';
    if (view !== ui.lastView) {
      if (view === 'underworld') ui.dismissed = false;
      ui.lastView = view;
    }
    syncLayer();
    scheduleOverlay();
  }

  function onWorldOpened(event) {
    const world = event?.detail?.id || state().activeWorldId || currentWorld();
    if (!world) return;
    if (world !== ui.worldId) {
      resetData(world);
      ui.dismissed = false;
    }
    syncLayer({ force: true });
    scheduleOverlay();
  }

  function onSculptTool(event) {
    ui.sculptTool = event?.detail?.tool || 'view';
    updateSculptHint();
  }

  function init() {
    const depth = node('underworld-depth');
    const toolSelect = node('underworld-tool');
    const cavernSelect = node('underworld-cavern-kind');
    const portalSelect = node('underworld-portal-kind');
    const eraseSelect = node('underworld-erase-target');
    const nameInput = node('underworld-name');
    depth?.addEventListener('change', () => {
      ui.depth = Number(depth.value) || 1;
      renderControls();
    });
    toolSelect?.addEventListener('change', () => {
      ui.tool = toolSelect.value || 'cavern';
      ui.drawing = null;
      ui.brush = null;
      ui.drag = null;
      ui.reposition = null;
      if (ui.tool !== 'rename') ui.selectedId = null;
      ui.eraseTarget = 'auto';
      if (isEraseTool()) eraseTargets();
      setStatus('');
      renderControls();
      scheduleOverlay();
    });
    cavernSelect?.addEventListener('change', () => { ui.cavernKind = cavernSelect.value; });
    portalSelect?.addEventListener('change', () => { ui.portalKind = portalSelect.value; });
    eraseSelect?.addEventListener('change', () => {
      ui.eraseTarget = eraseSelect.value || 'auto';
    });
    nameInput?.addEventListener('input', () => { ui.name = nameInput.value; });
    nameInput?.addEventListener('keydown', event => {
      if (event.key === 'Enter' && ui.tool === 'rename' && ui.selectedId) {
        event.preventDefault();
        event.stopPropagation();
        commitRename();
      }
    });
    nameInput?.addEventListener('change', () => {
      if (ui.tool === 'rename' && ui.selectedId) commitRename();
    });
    node('underworld-undo')?.addEventListener('click', undo);
    node('underworld-redo')?.addEventListener('click', redo);
    node('underworld-cancel')?.addEventListener('click', () => {
      cancelInteraction();
      setStatus('');
    });
    node('underworld-editor-close')?.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      closePanel();
    });
    node('underworld-hint-open')?.addEventListener('click', event => {
      event.preventDefault();
      ui.dismissed = false;
      if (activeMap()) {
        showPanel();
        ensureLoaded();
      }
      updateSculptHint();
    });
    node('underworld-unplaced-list')?.addEventListener('click', onUnplacedClick);
    const container = node('map-container');
    container?.addEventListener('pointerdown', onPointerDown, true);
    container?.addEventListener('click', event => {
      if (!ui.open || !activeMap() || !event.target?.closest?.('#map-container')) return;
      if (event.target?.closest?.('input, textarea, select, button, a')) return;
      event.preventDefault();
      event.stopPropagation();
    }, true);
    container?.addEventListener('dblclick', onDoubleClick, true);
    win.addEventListener('pointermove', onPointerMove);
    win.addEventListener('pointerup', onPointerUp);
    win.addEventListener('pointercancel', onPointerUp);
    doc.addEventListener('keydown', onKeyDown, true);
    doc.addEventListener('atlas:map-view-changed', onMapViewChanged);
    doc.addEventListener('cartovox:map-moved', scheduleOverlay);
    doc.addEventListener('cartovox:map-turned', scheduleOverlay);
    doc.addEventListener('cartovox:own-map', scheduleOverlay);
    doc.addEventListener('cartovox:sculpt-tool', onSculptTool);
    doc.addEventListener('cartovox:world-opened', onWorldOpened);
    node('editor-toolbar')?.addEventListener('toggle', updateSculptHint);
    win.addEventListener('resize', scheduleOverlay);
    mapImage()?.addEventListener('load', scheduleOverlay);
    mapImage()?.addEventListener('load', () => {
      if (ui.open && activeMap() && !ui.loaded && !ui.loading) ensureLoaded();
    });
    doc.addEventListener('atlas:interface-language-changed', renderControls);
    const initialView = state().activeLayer || '';
    ui.lastView = initialView;
    if (initialView === 'underworld') syncLayer();
    else updateSculptHint();
    win.setTimeout(() => syncLayer(), 0);
  }

  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();

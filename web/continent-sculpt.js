/* CartoVox: sculpting on a continent map (docs/continent-maps.md, C9).

   Sculpt in the continent viewer's bar opens this panel. Its edits go to
   the world's own edit list, so the world and the continent share one list
   whichever map an edit is made on:

   * Paint the ground (raise, lower, smooth, flatten, mountains): a stroke
     is painted on the continent's fine cells. POST …/continent-sculpt
     (world/continent_sculpt.py) measures it on the continent's own ground
     and answers the world's edit, a "fold": the stroke's mean over every
     world cell, with the stroke itself kept in latitude and longitude and
     the detail it was made at. The pending change is drawn at the
     continent's own resolution, outlined by the rule the World map's
     Sculptor outlines with (sculpt-changes.js changeContours).
   * Draw at the world's detail (range, island, built island, wall, river,
     story pin): the world's own records, placed in latitude and longitude
     from the continent. They reach the continent as the world's change.

   Apply reviews the batch as the World map's Sculptor does
   (POST …/sculpt-review: the review says which maps it updates), rebuilds
   the world (locally where it can), then brings the continent's tiles up
   to date: only the tiles an edit reaches are built again, with each fold's
   fine shape laid on before the erosion. Undo takes the last edit made on
   this continent out of the list and rebuilds both maps the same way.

   Loads with the World workspace, after continent-maps.js. */
(function attachAtlasContinentSculpt(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasContinentSculpt = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function continentSculptModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* The painted tools that move the ground, and what each asks for. */
  const PAINT_TOOLS = Object.freeze([
    { id: 'raise', label: 'Raise', height: true },
    { id: 'lower', label: 'Lower', height: true },
    { id: 'smooth', label: 'Smooth' },
    { id: 'flatten', label: 'Flatten', target: true },
    { id: 'mountains', label: 'Mountains', height: true },
  ]);
  /* The world's own records, placed from the continent: points to click
     (`min` of them, finished with Finish or Enter) or one click. */
  const DRAW_TOOLS = Object.freeze([
    { id: 'range', label: 'Range', min: 2, max: 24, height: true },
    { id: 'island', label: 'Island', min: 1, max: 1, height: true },
    { id: 'built_island', label: 'Built island', min: 3, max: 200, height: true },
    { id: 'wall', label: 'Wall', min: 2, max: 400 },
    { id: 'river', label: 'River', min: 2, max: 400 },
    { id: 'pin', label: 'Story pin', min: 1, max: 1 },
  ]);
  const MAX_NODES = 1500;
  const MIN_RADIUS_KM = 5;
  const MAX_RADIUS_KM = 1500;

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function grouped(value, digits = 0) {
    return Number(value).toLocaleString('en-US', {
      minimumFractionDigits: digits, maximumFractionDigits: digits,
    });
  }

  function clamp(value, low, high) {
    return Math.min(high, Math.max(low, value));
  }

  function hexRgb(hex) {
    const value = String(hex).replace('#', '');
    return [0, 2, 4].map(at => parseInt(value.slice(at, at + 2), 16));
  }

  /* A pending fold's change as a picture, one pixel a fine cell: warm where
     the ground rises, cool where it sinks, as the World map's heat draws. */
  function changePicture(doc, preview, inks) {
    const canvas = doc.createElement('canvas');
    canvas.width = preview.cols;
    canvas.height = preview.rows;
    const context = canvas.getContext('2d');
    if (!context) return canvas;
    const pixels = context.createImageData(preview.cols, preview.rows);
    const rise = hexRgb(inks.raised);
    const sink = hexRgb(inks.lowered);
    let largest = 1;
    for (const value of preview.delta) largest = Math.max(largest, Math.abs(value));
    preview.delta.forEach((value, i) => {
      if (Math.abs(value) < 0.5) return;
      const ink = value > 0 ? rise : sink;
      pixels.data.set([ink[0], ink[1], ink[2], Math.round(60 + 150 * Math.min(1, Math.abs(value) / largest))], i * 4);
    });
    context.putImageData(pixels, 0, 0);
    return canvas;
  }

  function decodeDelta(text, count) {
    const binary = globalThis.atob(String(text || ''));
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    const values = new Float32Array(bytes.buffer);
    return values.length === count ? values : new Float32Array(count);
  }

  /* The record a drawn tool's points make, in the world's own shape. */
  function drawnRecord(tool, points, settings) {
    const middle = points[Math.floor((points.length - 1) / 2)];
    const size = clamp(settings.size, MIN_RADIUS_KM, MAX_RADIUS_KM);
    if (tool === 'range') {
      return { bucket: 'elevation_nudges', record: {
        mode: 'range', path: points.map(p => ({ lat: p.lat, lon: p.lon })),
        radius_km: clamp(size, 10, 800), delta_m: settings.height,
        lat: middle.lat, lon: middle.lon,
      } };
    }
    if (tool === 'island') {
      return { bucket: 'elevation_nudges', record: {
        mode: 'island', lat: points[0].lat, lon: points[0].lon,
        radius_km: Math.max(10, size), delta_m: Math.max(50, Math.abs(settings.height)), strength: 1,
      } };
    }
    if (tool === 'built_island') {
      return { bucket: 'elevation_nudges', record: {
        mode: 'built_island', polygon: points.map(p => ({ lat: p.lat, lon: p.lon })),
        height_m: clamp(Math.round(Math.abs(settings.height) * 10) / 10, 1, 120),
        lat: middle.lat, lon: middle.lon,
      } };
    }
    const line = points.map(p => [p.lon, p.lat]);
    if (tool === 'wall') {
      const label = t('Great wall');
      return { bucket: 'feature_removals', record: {
        domain: 'settlement', action: 'draw', feature_type: 'wall',
        feature_name: label, feature_action_label: `Draw ${label}`, road_class: 'great_wall',
        points: line, lat: middle.lat, lon: middle.lon,
      } };
    }
    const label = t('River line');
    return { bucket: 'feature_removals', record: {
      domain: 'hydrology', action: 'draw', feature_type: 'river',
      feature_name: label, feature_action_label: `Draw ${label}`,
      points: line, lat: middle.lat, lon: middle.lon,
      geometry: { type: 'Point', coordinates: [middle.lon, middle.lat] },
    } };
  }

  function create({ doc, win, viewer }) {
    const el = id => doc.getElementById(id);
    const appState = () => globalThis.AtlasHelpers?.appState?.() || win.state || {};
    const bridge = () => win.AtlasEditorBridge || {};
    const changes = () => win.AtlasSculptChanges;
    const prepare = (bucket, value) => win.AtlasSculptPreview?.prepareOperation?.(bucket, value)
      || { ...value, id: `edit_continent_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}` };
    let panel = null;
    let tool = 'raise';
    const settings = { size: 50, height: 300, target: 200, strength: 0.8 };
    // Pending edits, in the order made: { bucket, record, preview?, picture?, contours?, summary? }.
    let pending = [];
    let gesture = null;
    let busy = false;
    let opened = null;
    // How many times the continent was brought up to date (a journey waits on it).
    let updates = 0;

    function current() {
      const open = viewer.current();
      return open && !open.region ? open : null;
    }

    function say(text) {
      const line = el('continent-sculpt-status');
      if (line) line.textContent = text || '';
    }

    function route(open, name) {
      return `/api/worlds/${encodeURIComponent(open.worldId)}/${name}`;
    }

    async function json(url, options) {
      const response = await win.fetch(url, options);
      let body = {};
      try { body = await response.json(); } catch (_) { body = {}; }
      return { ok: response.ok, status: response.status, body };
    }

    function post(url, body) {
      return json(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body) });
    }

    // -- the panel ---------------------------------------------------------

    function toolButtons(list, group) {
      return list.map(row => `<button type="button" class="btn btn-ghost btn-sm continent-sculpt-tool"
          data-sculpt-tool="${row.id}" data-sculpt-group="${group}" aria-pressed="false">${escapeHtml(t(row.label))}</button>`).join('');
    }

    function build(stage) {
      if (panel) return panel;
      panel = doc.createElement('aside');
      panel.className = 'continent-panel continent-sculpt';
      panel.id = 'continent-sculpt';
      panel.hidden = true;
      panel.setAttribute('aria-labelledby', 'continent-sculpt-title');
      panel.innerHTML = `
        <div class="continent-sculpt-head">
          <h3 id="continent-sculpt-title">${escapeHtml(t('Sculpt the continent'))}</h3>
          <button type="button" class="btn btn-ghost btn-sm continent-sculpt-close" data-panel-close
                  aria-label="${escapeHtml(t('Close Sculpt the continent'))}">×</button>
        </div>
        <p class="continent-sculpt-note" id="continent-sculpt-note"></p>
        <fieldset class="continent-sculpt-group">
          <legend>${escapeHtml(t('Paint the ground'))}</legend>
          <div class="continent-sculpt-tools">${toolButtons(PAINT_TOOLS, 'paint')}</div>
        </fieldset>
        <fieldset class="continent-sculpt-group">
          <legend>${escapeHtml(t('Draw at the world’s detail'))}</legend>
          <div class="continent-sculpt-tools">${toolButtons(DRAW_TOOLS, 'draw')}</div>
        </fieldset>
        <div class="continent-sculpt-settings">
          <label class="continent-field" id="continent-sculpt-size-field"><span>${escapeHtml(t('Size (km)'))}</span>
            <input type="number" id="continent-sculpt-size" min="${MIN_RADIUS_KM}" max="${MAX_RADIUS_KM}" step="1"></label>
          <label class="continent-field" id="continent-sculpt-height-field"><span>${escapeHtml(t('Height (m)'))}</span>
            <input type="number" id="continent-sculpt-height" min="1" max="6000" step="10"></label>
          <label class="continent-field" id="continent-sculpt-target-field" hidden><span>${escapeHtml(t('Level (m)'))}</span>
            <input type="number" id="continent-sculpt-target" min="-6000" max="6000" step="10"></label>
          <label class="continent-field" id="continent-sculpt-strength-field"><span>${escapeHtml(t('Strength'))}</span>
            <input type="range" id="continent-sculpt-strength" min="0.05" max="1" step="0.05"></label>
        </div>
        <p class="continent-sculpt-hint" id="continent-sculpt-hint"></p>
        <div class="continent-sculpt-shape" id="continent-sculpt-shape" hidden>
          <button type="button" class="btn btn-primary btn-sm" data-sculpt-action="finish">${escapeHtml(t('Finish'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-sculpt-action="cancel">${escapeHtml(t('Cancel'))}</button>
        </div>
        <ol class="continent-sculpt-pending" id="continent-sculpt-pending" aria-label="${escapeHtml(t('Pending continent edits'))}"></ol>
        <p class="continent-sculpt-status" id="continent-sculpt-status" role="status" aria-live="polite"></p>
        <div class="continent-sculpt-actions">
          <button type="button" class="btn btn-primary btn-sm" data-sculpt-action="apply" id="continent-sculpt-apply">${escapeHtml(t('Apply'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-sculpt-action="undo" id="continent-sculpt-undo">${escapeHtml(t('Undo'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-sculpt-action="discard" id="continent-sculpt-discard">${escapeHtml(t('Discard'))}</button>
        </div>`;
      stage.appendChild(panel);
      panel.addEventListener('click', onClick);
      panel.addEventListener('input', onInput);
      panel.addEventListener('keydown', event => {
        if (event.key === 'Enter' && gesture?.draw) { event.preventDefault(); finishDrawing(); }
      });
      return panel;
    }

    function toolSpec(id = tool) {
      return PAINT_TOOLS.find(row => row.id === id) || DRAW_TOOLS.find(row => row.id === id) || null;
    }

    function isDraw(id = tool) {
      return DRAW_TOOLS.some(row => row.id === id);
    }

    function sync() {
      if (!panel) return;
      const open = current();
      const spec = toolSpec();
      for (const control of panel.querySelectorAll('[data-sculpt-tool]')) {
        control.setAttribute('aria-pressed', String(control.dataset.sculptTool === tool));
      }
      el('continent-sculpt-size').value = String(settings.size);
      el('continent-sculpt-height').value = String(settings.height);
      el('continent-sculpt-target').value = String(settings.target);
      el('continent-sculpt-strength').value = String(settings.strength);
      el('continent-sculpt-height-field').hidden = !spec?.height;
      el('continent-sculpt-target-field').hidden = !spec?.target;
      el('continent-sculpt-strength-field').hidden = isDraw();
      el('continent-sculpt-size-field').hidden = ['wall', 'river', 'pin', 'built_island'].includes(tool);
      if (open) {
        el('continent-sculpt-note').textContent = isDraw()
          ? t('Drawn here and applied at the world’s detail; the continent follows the world.')
          : t('Painted on the continent’s {cell} km cells. Its average over each world cell becomes the world’s edit; its full shape stays on the continent.', {
            cell: grouped(open.info.frame.cell_km, 1) });
      }
      el('continent-sculpt-hint').textContent = isDraw()
        ? (toolSpec().max === 1 ? t('Click the map to place it.') : t('Click the points, then Finish (or press Enter).'))
        : t('Drag to paint; a click is one dab. Shift-drag moves the map.');
      el('continent-sculpt-shape').hidden = !gesture?.draw;
      const list = el('continent-sculpt-pending');
      list.innerHTML = pending.map((row, index) => `<li data-pending="${index}">${escapeHtml(describe(row))}</li>`).join('');
      el('continent-sculpt-apply').disabled = busy || !pending.length;
      el('continent-sculpt-discard').disabled = busy || !pending.length;
      el('continent-sculpt-undo').disabled = busy;
      panel.dataset.pending = String(pending.length);
      panel.setAttribute('aria-busy', busy ? 'true' : 'false');
    }

    function describe(row) {
      const record = row.record;
      if (record.mode === 'fold') {
        const summary = row.summary || {};
        return t('{tool}: {fine} m on the continent, {world} m on {cells} world cells', {
          tool: t(toolSpec(record.tool)?.label || record.tool),
          fine: grouped(Math.max(summary.fine_raised_m || 0, summary.fine_lowered_m || 0)),
          world: grouped(Math.max(summary.world_raised_m || 0, summary.world_lowered_m || 0), 1),
          cells: grouped(summary.world_cells || 0) });
      }
      const spec = DRAW_TOOLS.find(item => item.id === (record.mode || record.feature_type));
      return t('{tool}, at the world’s detail', { tool: t(spec?.label || 'Edit') });
    }

    function onInput(event) {
      const id = event.target?.id;
      const value = Number(event.target?.value);
      if (!Number.isFinite(value)) return;
      if (id === 'continent-sculpt-size') settings.size = clamp(value, MIN_RADIUS_KM, MAX_RADIUS_KM);
      else if (id === 'continent-sculpt-height') settings.height = clamp(value, 1, 6000);
      else if (id === 'continent-sculpt-target') settings.target = clamp(value, -6000, 6000);
      else if (id === 'continent-sculpt-strength') settings.strength = clamp(value, 0.05, 1);
      viewer.draw();
    }

    function onClick(event) {
      const choice = event.target.closest?.('[data-sculpt-tool]');
      if (choice) {
        tool = choice.dataset.sculptTool;
        gesture = null;
        sync();
        viewer.draw();
        return;
      }
      if (event.target.closest?.('[data-panel-close]')) { hide(); return; }
      const action = event.target.closest?.('[data-sculpt-action]')?.dataset.sculptAction;
      if (action === 'apply') apply();
      else if (action === 'undo') undo();
      else if (action === 'discard') discard();
      else if (action === 'finish') finishDrawing();
      else if (action === 'cancel') { gesture = null; sync(); viewer.draw(); }
    }

    function show() {
      const open = current();
      if (!open) return;
      build(viewer.stage());
      if (opened !== open) {
        opened = open;
        // A brush about four of the continent's cells across to start with.
        settings.size = clamp(Math.round(open.info.frame.cell_km * 4), MIN_RADIUS_KM, MAX_RADIUS_KM);
      }
      panel.hidden = false;
      el('continent-sculpt-toggle')?.setAttribute('aria-pressed', 'true');
      viewer.stage()?.setAttribute('data-sculpt', 'on');
      sync();
      viewer.draw();
    }

    function hide() {
      if (panel) panel.hidden = true;
      gesture = null;
      el('continent-sculpt-toggle')?.setAttribute('aria-pressed', 'false');
      viewer.stage()?.removeAttribute('data-sculpt');
      viewer.draw();
    }

    function toggle() {
      if (panel && !panel.hidden) hide(); else show();
    }

    function active() {
      return Boolean(panel && !panel.hidden && current());
    }

    /* Closed with the continent: what is pending goes with it. */
    function reset() {
      pending = [];
      gesture = null;
      busy = false;
      opened = null;
      hide();
    }

    // -- painting and drawing ---------------------------------------------

    function point(event) {
      const rect = viewer.canvas().getBoundingClientRect();
      const px = event.clientX - rect.left;
      const py = event.clientY - rect.top;
      const place = viewer.screenToPlace(px, py);
      return place ? { ...place, px, py } : null;
    }

    function pointerDown(event) {
      if (!active() || busy || event.button !== 0 || event.shiftKey) return false;
      const at = point(event);
      if (!at) return true;
      if (isDraw()) {
        if (!gesture?.draw) gesture = { draw: true, tool, points: [] };
        gesture.points.push(at);
        if (gesture.points.length >= toolSpec().max) finishDrawing();
        else { sync(); viewer.draw(); }
        return true;
      }
      gesture = { paint: true, tool, points: [at] };
      viewer.draw();
      return true;
    }

    function pointerMove(event) {
      if (!gesture?.paint) return false;
      const at = point(event);
      if (!at) return true;
      const last = gesture.points[gesture.points.length - 1];
      const radiusPx = viewer.kmToScreen(settings.size);
      if (Math.hypot(at.px - last.px, at.py - last.py) >= Math.max(3, radiusPx * 0.25)
          && gesture.points.length < MAX_NODES) {
        gesture.points.push(at);
        viewer.draw();
      }
      return true;
    }

    function pointerUp() {
      if (!gesture?.paint) return Boolean(gesture?.draw && active());
      const stroke = gesture;
      gesture = null;
      paintStroke(stroke.tool, stroke.points);
      return true;
    }

    async function paintStroke(strokeTool, points) {
      const open = current();
      if (!open) return;
      const edit = {
        tool: strokeTool, path: points.map(p => ({ lat: p.lat, lon: p.lon })),
        radius_km: settings.size, hardness: 0.35, strength: settings.strength,
        delta_m: settings.height, target_m: settings.target,
      };
      busy = true;
      sync();
      say(t('Measuring the stroke on the continent…'));
      try {
        const { ok, body } = await post(route(open, 'continent-sculpt'), {
          number: open.number, edit,
          pending: pending.filter(row => row.record.mode === 'fold').map(row => row.record),
        });
        if (current() !== open) return;
        if (!ok) { say(body.error || t('The stroke could not be measured.')); return; }
        const record = prepare('elevation_nudges', body.record);
        const preview = { ...body.preview, delta: decodeDelta(body.preview.delta_f32, body.preview.rows * body.preview.cols) };
        const inks = changes()?.INKS || { raised: '#f3a24f', lowered: '#54b7df', casing: 'rgba(10,12,16,0.78)' };
        const contours = changes()?.changeContours && win.AtlasSculptFinePatch
          ? changes().changeContours(win.AtlasSculptFinePatch, preview.cols, preview.rows,
            new Float32Array(preview.delta.length), preview.delta)
          : [];
        pending.push({ bucket: 'elevation_nudges', record, preview, contours, summary: body.summary,
          picture: changePicture(doc, preview, inks) });
        say(t('{fine} m on the continent; {world} m on {cells} world cells when applied', {
          fine: grouped(Math.max(body.summary.fine_raised_m, body.summary.fine_lowered_m)),
          world: grouped(Math.max(body.summary.world_raised_m, body.summary.world_lowered_m), 1),
          cells: grouped(body.summary.world_cells) }));
      } catch (error) {
        say(String(error?.message || error));
      } finally {
        busy = false;
        sync();
        viewer.draw();
      }
    }

    async function finishDrawing() {
      if (!gesture?.draw) return;
      const spec = toolSpec(gesture.tool);
      const points = gesture.points;
      if (points.length < spec.min) {
        say(t('Click at least {count} points first.', { count: spec.min }));
        return;
      }
      const drawn = gesture.tool;
      gesture = null;
      if (drawn === 'pin') {
        await savePin(points[0]);
      } else {
        const { bucket, record } = drawnRecord(drawn, points, settings);
        pending.push({ bucket, record: prepare(bucket, record), points });
        say(t('Staged; Apply rebuilds the world and this continent.'));
      }
      sync();
      viewer.draw();
    }

    /* A story pin is saved at once, as on the World map; it joins the maps
       at the next rebuild. */
    async function savePin(at) {
      const open = current();
      if (!open) return;
      const name = await bridge().requestTextInput?.({
        title: t('Name the story pin'), description: t('It is saved now and joins the maps at the next rebuild.'),
        initial: t('Story pin'), confirmLabel: t('Save'),
      });
      if (name === null || name === undefined) return;
      const pin = prepare('custom_pois', { name: String(name).trim().slice(0, 120) || t('Story pin'),
        lat: at.lat, lon: at.lon, kind: 'Landmark', magical: false, description: '' });
      const revision = await activeRevision(open);
      const { ok, body } = await json(route(open, 'story-pins'), {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ active_revision: revision, pin: { id: pin.id, name: pin.name, lat: pin.lat,
          lon: pin.lon, kind: pin.kind, magical: pin.magical, description: pin.description } }),
      });
      say(ok ? t('Saved {name}; it joins the maps at the next rebuild', { name: pin.name })
        : (body.error || t('The story pin was not saved')));
    }

    // -- applying and undoing ----------------------------------------------

    async function activeRevision(open) {
      const { ok, body } = await json(route(open, 'edits'));
      return ok ? String(body.active_revision || 'legacy') : String(appState().activeWorldData?.active_revision || 'legacy');
    }

    function overridesOf(rows) {
      const out = { elevation_nudges: [], feature_removals: [], custom_pois: [], region_briefs: [] };
      for (const row of rows) out[row.bucket].push(row.record);
      return out;
    }

    function reviewContent(review) {
      const list = doc.createElement('dl');
      list.className = 'rebuild-review-facts';
      const rows = [];
      const counts = review.changes || {};
      rows.push([t('Edits'), ['added', 'changed', 'removed'].filter(kind => counts[kind])
        .map(kind => t(`{count} ${kind}`, { count: counts[kind] })).join(' · ') || '—']);
      const made = (review.made_on || []).filter(row => row.map === 'continent');
      if (made.length) {
        rows.push([t('Made on'), [...new Set(made.map(row => row.name || t('Continent {number}', { number: row.number })))]
          .map(name => t('the {name} map', { name })).join(' · ')]);
      }
      rows.push([t('Maps updated'), (review.maps || [{ map: 'world' }]).map(row => (row.map === 'world'
        ? t('The world') : t('the {name} map', { name: row.name }))).join(' · ')]);
      for (const [label, value] of rows) {
        const line = doc.createElement('div');
        const term = doc.createElement('dt'); term.textContent = label;
        const detail = doc.createElement('dd'); detail.textContent = value;
        line.append(term, detail); list.appendChild(line);
      }
      return list;
    }

    /* Review a batch, rebuild the world with it and bring the continent up
       to date. `strategy` "append" adds `overrides`; "replace" makes them
       the world's whole list (an undo). */
    async function rebuild(open, overrides, strategy, title) {
      const revision = await activeRevision(open);
      const review = await post(route(open, 'sculpt-review'), {
        overrides, override_strategy: strategy, active_revision: revision });
      if (current() !== open) return false;
      if (!review.ok) { say(review.body.error || t('Rebuild review failed')); return false; }
      const local = review.body.local_rebuild?.decision === 'local';
      const answer = await bridge().requestConfirmation?.({
        eyebrow: t('Rebuild review'), title, description: review.body.scope || '',
        content: reviewContent(review.body), confirmLabel: t('Apply and re-simulate'),
        alternativeLabel: local ? t('Rebuild the whole world instead') : '',
      });
      if (!answer || current() !== open) return false;
      const started = await post(route(open, 'resimulate'), {
        preset: appState().activePreset, active_revision: revision, override_strategy: strategy,
        overrides, rebuild_scope: local && answer !== 'alternative' ? 'local' : 'whole' });
      if (!started.ok) { say(started.body.error || t('The rebuild could not start.')); return false; }
      say(t('Rebuilding the world with the edit…'));
      const finished = await new Promise(resolve => {
        if (!bridge().pollGenerationLogs) { resolve(false); return; }
        bridge().pollGenerationLogs(open.worldId, {
          onComplete: () => resolve(true), onFailure: () => resolve(false), onCancel: () => resolve(false),
        });
      });
      if (!finished) { say(t('The world was not rebuilt; nothing changed.')); return false; }
      await worldSettled();
      if (current() !== open) return true;
      await bringUpToDate(open);
      return true;
    }

    /* The rebuilt world is opened again by the job's own follow-up; the
       continent is updated once that is done. */
    function worldSettled() {
      return new Promise(resolve => {
        let waited = 0;
        const check = () => {
          waited += 1;
          if (!appState().isGenerating || waited > 600) resolve();
          else win.setTimeout(check, 100);
        };
        win.setTimeout(check, 0);
      });
    }

    /* The continent's tiles the world's change reaches, built again: on
       open when it is out of date, and at once after an edit applied here. */
    async function bringUpToDate(open) {
      say(t('Updating the continent’s tiles the edit reaches…'));
      const { ok, body } = await post(
        `/api/worlds/${encodeURIComponent(open.worldId)}/continents/${open.number}/generate`, {});
      if (!ok) { say(body.error || t('The continent map could not be updated.')); return; }
      if (body.status !== 'ready') {
        await new Promise(resolve => {
          bridge().pollGenerationLogs?.(open.worldId, {
            kind: 'continent_map', onComplete: resolve, onFailure: resolve, onCancel: resolve,
          });
        });
      }
      if (viewer.current() === open) await viewer.reload();
      updates += 1;
      if (panel) panel.dataset.updated = String(updates);
      viewer.stage()?.setAttribute('data-updated', String(updates));
      say(t('Both maps are up to date.'));
    }

    async function apply() {
      const open = current();
      if (!open || busy || !pending.length) return;
      busy = true;
      sync();
      try {
        const done = await rebuild(open, overridesOf(pending), 'append',
          t('Apply {count} continent edit(s)?', { count: pending.length }));
        if (done) pending = [];
      } finally {
        busy = false;
        sync();
        viewer.draw();
      }
    }

    function discard() {
      pending = [];
      gesture = null;
      say(t('The pending edits were discarded.'));
      sync();
      viewer.draw();
    }

    async function undo() {
      if (gesture) { gesture = null; sync(); viewer.draw(); return; }
      if (pending.length) {
        pending.pop();
        say(t('The last pending edit was taken back.'));
        sync();
        viewer.draw();
        return;
      }
      const open = current();
      if (!open || busy) return;
      busy = true;
      sync();
      try {
        const { ok, body } = await json(route(open, 'edits'));
        if (!ok) { say(body.error || t('The world’s edits could not be read.')); return; }
        const overrides = body.overrides || {};
        const nudges = overrides.elevation_nudges || [];
        let last = -1;
        nudges.forEach((row, index) => {
          if (row?.mode === 'fold' && Number(row.made_on?.number) === Number(open.number)) last = index;
        });
        if (last < 0) { say(t('No edit made on this continent is left to undo.')); return; }
        const kept = { ...overrides, elevation_nudges: nudges.filter((_row, index) => index !== last) };
        await rebuild(open, kept, 'replace', t('Undo the last edit made on this continent?'));
      } finally {
        busy = false;
        sync();
        viewer.draw();
      }
    }

    // -- drawing on the continent -------------------------------------------

    function paint(ctx, toScreen) {
      const open = current();
      if (!open || !panel || panel.hidden) return;
      const inks = changes()?.INKS || { raised: '#f3a24f', lowered: '#54b7df', casing: 'rgba(10,12,16,0.78)', path: '#fff4dc' };
      const scale = open.camera.scale;
      ctx.save();
      ctx.imageSmoothingEnabled = true;
      for (const row of pending) {
        if (row.picture) {
          const [x, y] = toScreen(row.preview.col0, row.preview.row0);
          ctx.globalAlpha = 0.85;
          ctx.drawImage(row.picture, x, y, row.preview.cols * scale, row.preview.rows * scale);
          ctx.globalAlpha = 1;
          for (const contour of row.contours || []) {
            const path = new win.Path2D();
            const segments = contour.segments;
            for (let k = 0; k < segments.length; k += 4) {
              const [ax, ay] = toScreen(row.preview.col0 + segments[k] + 0.5, row.preview.row0 + segments[k + 1] + 0.5);
              const [bx, by] = toScreen(row.preview.col0 + segments[k + 2] + 0.5, row.preview.row0 + segments[k + 3] + 0.5);
              path.moveTo(ax, ay);
              path.lineTo(bx, by);
            }
            ctx.strokeStyle = inks.casing;
            ctx.lineWidth = 3.2;
            ctx.stroke(path);
            ctx.strokeStyle = contour.ink;
            ctx.lineWidth = 1.6;
            ctx.stroke(path);
          }
        } else if (row.points) {
          line(ctx, row.points, toScreen, inks.path, row.record.mode === 'built_island');
        }
      }
      if (gesture?.points?.length) {
        line(ctx, gesture.points, toScreen, inks.path, false);
        if (gesture.paint) {
          const last = gesture.points[gesture.points.length - 1];
          const [x, y] = toScreen(last.x, last.y);
          ctx.beginPath();
          ctx.arc(x, y, viewer.kmToScreen(settings.size), 0, Math.PI * 2);
          ctx.strokeStyle = inks.path;
          ctx.setLineDash([5, 4]);
          ctx.lineWidth = 1.2;
          ctx.stroke();
          ctx.setLineDash([]);
        }
      }
      ctx.restore();
    }

    function line(ctx, points, toScreen, ink, closed) {
      ctx.beginPath();
      points.forEach((p, index) => {
        const [x, y] = toScreen(p.x, p.y);
        if (index) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      });
      if (closed) ctx.closePath();
      ctx.strokeStyle = ink;
      ctx.lineWidth = 1.6;
      ctx.setLineDash([6, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
      for (const p of points) {
        const [x, y] = toScreen(p.x, p.y);
        ctx.beginPath();
        ctx.arc(x, y, 3.5, 0, Math.PI * 2);
        ctx.fillStyle = ink;
        ctx.fill();
      }
    }

    function key(event) {
      if (!active() || event.key !== 'Escape') return false;
      if (gesture) { gesture = null; sync(); viewer.draw(); return true; }
      return false;
    }

    return Object.freeze({
      show, hide, toggle, active, reset, sync, paint, key, bringUpToDate,
      pointerDown, pointerMove, pointerUp,
      pending: () => pending.map(row => row.record),
      busy: () => busy,
      updates: () => updates,
      setTool: id => { if (toolSpec(id)) { tool = id; gesture = null; sync(); } },
      settings: () => ({ ...settings }),
      configure: values => { Object.assign(settings, values || {}); sync(); },
    });
  }

  return Object.freeze({ create, PAINT_TOOLS, DRAW_TOOLS, drawnRecord });
}));

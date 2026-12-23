/* CartoVox Create › Import or Draw › a region at its true size
   (world/region_drawing.py).

   When the author says their map shows a region N × M miles (or km) across
   (import-workshop.js, "This map shows"), the Candidates step offers
   versions of that region instead of whole planets:

   1. Find versions. POST /api/region-world/host builds the region's planet
      quietly (a Sketch world, Quick for a large region) from the brief,
      followed here and in the build dock; then POST
      …/region-world/candidates with the confirmed map reads it as the
      region's own and returns 6 or 9 versions: places on that planet whose
      latitude and surroundings fit, each with its own ground and rivers,
      every one keeping the map's coastline, towns and rivers. A biome guide
      the place's climate would not grow is said plainly on the card.
   2. Build. POST …/region-world builds the chosen version at the chosen
      detail through the region map job; the world then opens on its
      region, as Create's own region worlds do.

   Loads with the Create workspace, not at Library start. */
(function attachAtlasRegionImport(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRegionImport = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function regionImportModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const POLL_MS = 1000;
  const CHARACTER_WORDS = Object.freeze({
    rolling: 'Rolling ground', hilly: 'Hills', rugged: 'Rugged heights', yours: 'Your heights',
  });

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function grouped(value, digits = 0) {
    return localeNumber(Number(value || 0), {
      minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: 'negative',
    });
  }

  function latLonText(lat, lon) {
    return `${grouped(Math.abs(lat), 1)}° ${lat >= 0 ? 'N' : 'S'}, ${grouped(Math.abs(lon), 1)}° ${lon >= 0 ? 'E' : 'W'}`;
  }

  /* The size a region map asks for, as Create's region routes read it: the
     map's own width and height (import-workshop.js "This map shows"). */
  function sizeBody(region) {
    if (!(Number(region?.width) > 0 && Number(region?.height) > 0)) {
      return { size: region?.size && region.size !== 'custom' ? region.size : '50mi' };
    }
    return { width: Number(region.width), height: Number(region.height),
      unit: region.unit === 'km' ? 'km' : 'mi' };
  }

  /* What a version's card says. */
  function versionModel(row) {
    const ground = t(CHARACTER_WORDS[row.character] || 'Hills');
    return {
      title: t('Version {number}', { number: row.version }),
      ground: t('{ground} up to {height} m', { ground, height: grouped(row.peak_m) }),
      facts: [
        latLonText(row.lat, row.lon),
        t('{temperature} a year', { temperature: Units.format('temperature-c', row.temperature_c) }),
        t('{rain} of rain', { rain: Units.format('precipitation-mm', row.precipitation_mm) }),
      ].join(' · '),
      conflicts: Array.isArray(row.conflicts) ? row.conflicts : [],
    };
  }

  /* What the versions were read from: the map, how its coastline was
     confirmed, and the region's size and latitude. Versions of an earlier
     reading are never built. */
  function versionsKey(terrain, values) {
    const map = terrain || {};
    const guides = Object.values(map.guides || {}).map(guide => [guide?.name, guide?.upload_id,
      String(guide?.data_url || '').length]);
    const file = String(map.data_url || '');
    return JSON.stringify([map.name || '', map.upload_id || '', file.length, file.slice(-64),
      map.interpretation || null, guides, map.drawn ? JSON.stringify(map.drawn).length : 0,
      values?.size || [values?.width, values?.height, values?.unit], values?.latitude_band || 'auto']);
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    const bridge = () => win.AtlasEditorBridge || {};
    const section = () => el('import-region-choices');
    const stage = () => el('create-stage-choices');
    const tab = () => el('tab-explorer');
    let initialized = false;
    let plan = null;
    let host = null;
    let found = null;
    let foundKey = '';
    let chosen = null;
    let busy = false;
    let pollTimer = 0;

    /* The app's state (app.js), read when it is needed. */
    function appState() {
      try {
        // eslint-disable-next-line no-undef
        return typeof state !== 'undefined' ? state : (win.state || null);
      } catch (_error) {
        return null;
      }
    }

    function upload() {
      return appState()?.terrainImportUpload || null;
    }

    function region() {
      return upload()?.interpretation?.region_world || null;
    }

    function level() {
      return section()?.querySelector('input[name="import-region-level"]:checked')?.value || 'standard';
    }

    /* The region's description: its own box, which starts from Create's
       brief when the author wrote one. */
    function brief() {
      return String(el('import-region-brief')?.value || '').trim();
    }

    function inputs() {
      const asked = region();
      return { ...sizeBody(asked), level: level(), brief: brief(),
        latitude_band: asked?.latitude_band || 'auto' };
    }

    function postCosted(url, body, costId) {
      const costs = win.AtlasJobCosts;
      return costs ? costs.start(asked => postJson(asked.estimate_only ? `${url}?estimate=1` : url, asked), body,
        said => costs.display(el(costId), said)) : postJson(url, body);
    }

    async function postJson(url, body) {
      const response = await win.fetch(url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
      });
      let data = {};
      try { data = await response.json(); } catch (_error) { data = {}; }
      return { ok: response.ok, status: response.status, body: data };
    }

    function status(text, tone = '') {
      const line = el('import-region-status');
      if (!line) return;
      line.textContent = text || '';
      if (tone) line.dataset.tone = tone; else delete line.dataset.tone;
    }

    function progress(data) {
      const bar = el('import-region-bar');
      if (bar) bar.style.width = `${Math.max(0, Math.min(100, Number(data?.progress) || 0))}%`;
      if (data?.current_step) {
        const line = el('import-region-step');
        if (line) line.textContent = (globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.current_step, data.current_step) ?? data.current_step);
      }
    }

    // -- the step on screen ------------------------------------------------

    /* The region's versions take the Candidates step while the confirmed
       map is a region at its true size. */
    function sync() {
      const view = tab();
      const box = section();
      const host_ = stage();
      if (!view || !box || !host_) return;
      const on = view.dataset.createView === 'choices' && Boolean(region());
      if (on) host_.dataset.regionImport = 'true';
      else delete host_.dataset.regionImport;
      const was = !box.hidden;
      box.hidden = !on;
      if (on && found && !busy && foundKey !== versionsKey(upload(), inputs())) forget();
      if (on && !was) {
        const own = el('import-region-brief');
        const thesis = String(el('brief-thesis')?.value || '').trim();
        if (own && !own.value && thesis) own.value = thesis;
        readPlan();
      }
    }

    /* The map or its size changed since the versions were found. */
    function forget() {
      found = null;
      chosen = null;
      el('import-region-cards').innerHTML = '';
      el('import-region-build').hidden = true;
      el('import-region-note').textContent = t('Your map or its size changed. Find versions again.');
    }

    async function readPlan() {
      const values = inputs();
      const { ok, body } = await postJson('/api/region-world/plan', values)
        .catch(() => ({ ok: false, body: {} }));
      if (!ok) {
        plan = null;
        status(body.error || t('That size cannot be planned.'), 'error');
        return;
      }
      plan = body;
      if (el('import-region-status')?.dataset.tone === 'error') status('');
      for (const card of section()?.querySelectorAll('[data-level]') || []) {
        const level_ = body.levels?.[card.dataset.level];
        const model = globalThis.AtlasRegionCreate?.levelModel?.(level_);
        card.querySelector('.region-level-cell').textContent = model?.cell || '';
        card.querySelector('.region-level-estimate').textContent = model?.estimate || '';
        card.dataset.refused = String(Boolean(model?.refused));
      }
      const summary = el('import-region-summary');
      if (summary) {
        summary.textContent = t('Your map is a region of {size}. Its planet is built first, quietly, from your description; each version is a place on it with its own ground and rivers, and every one keeps your coastline, towns and rivers.', {
          size: body.label });
      }
    }

    /* Follow a job here until it ends, and in the build dock too when
       `dock`: the region's own build is, its planet is not (it is part of
       the region world, never a world of its own). The region's own build
       is the full-screen reveal too (generation-runner.js). */
    function follow(worldId, kind, { dock = true } = {}) {
      return new Promise(resolve => {
        let id = worldId;
        let done = false;
        const finish = data => {
          if (done) return;
          done = true;
          if (pollTimer) win.clearTimeout(pollTimer);
          pollTimer = 0;
          resolve({ ...data, world_id: data?.world_id || id });
        };
        if (dock) {
          bridge().pollGenerationLogs?.(worldId, {
            kind, reveal: true, onComplete: finish, onFailure: finish, onCancel: finish,
          });
        }
        const tick = async () => {
          pollTimer = 0;
          if (done) return;
          try {
            const response = await win.fetch(`/api/generate/status?world_id=${encodeURIComponent(id)}&since=999999`);
            const data = await response.json();
            if (data.moved_from === id && data.world_id) id = data.world_id;
            progress(data);
            if (['completed', 'failed', 'cancelled'].includes(data.status)) { finish(data); return; }
          } catch (_error) { /* the next tick retries */ }
          if (!done) pollTimer = win.setTimeout(tick, POLL_MS);
        };
        pollTimer = win.setTimeout(tick, POLL_MS);
      });
    }

    function hostKey(values) {
      return JSON.stringify([values.brief, values.size || [values.width, values.height, values.unit],
        values.latitude_band]);
    }

    function terrainPayload() {
      const current = upload();
      if (!current) return null;
      const { confirmed_inputs: _confirmed, ...terrain } = current;
      return terrain;
    }

    // -- Find versions -------------------------------------------------------

    async function find() {
      if (busy) return;
      const values = inputs();
      const chosenLevel = plan?.levels?.[values.level];
      if (chosenLevel?.estimate?.fits === false) {
        status(chosenLevel.estimate.refusal?.message || t('Too large for this machine'), 'error');
        return;
      }
      const terrain = terrainPayload();
      if (!terrain?.interpretation?.confirmed) {
        status(t('Confirm the coastline first.'), 'error');
        return;
      }
      busy = true;
      const key = versionsKey(terrain, values);
      el('btn-import-region-find')?.setAttribute('aria-busy', 'true');
      found = null;
      chosen = null;
      el('import-region-cards').innerHTML = '';
      el('import-region-build').hidden = true;
      try {
        if (!host || host.key !== hostKey(values)) {
          // The planet built for the last description goes with it.
          const replaces = host?.worldId;
          host = null;
          status(t('Building its planet…'));
          const { ok, body } = await postCosted('/api/region-world/host',
            { ...values, ...(replaces ? { replaces } : {}) }, 'import-region-cost');
          if (!ok) {
            status(win.AtlasJobCosts?.text(body.cost, 'error') || body.error || t('The planet could not be started.'), 'error');
            return;
          }
          el('import-region-progress').hidden = false;
          el('import-region-note').textContent = t('Building a planet for your region from your description. Its versions appear here when it is ready.');
          const ended = await follow(body.world_id, 'generation', { dock: false });
          el('import-region-progress').hidden = true;
          if (ended.status !== 'completed') {
            el('import-region-note').textContent = ended.status === 'cancelled'
              ? t('The planet was cancelled.') : (ended.error || t('The planet could not be built.'));
            return;
          }
          host = { worldId: ended.world_id, key: hostKey(values) };
        }
        status(t('Reading your map as the region…'));
        el('import-region-note').textContent = '';
        const count = Number(el('import-region-count')?.value) === 6 ? 6 : 9;
        const { ok, body } = await postJson(
          `/api/worlds/${encodeURIComponent(host.worldId)}/region-world/candidates`,
          { ...values, count, terrain_import: terrain });
        if (!ok) {
          status(body.error || t('The versions could not be drawn.'), 'error');
          return;
        }
        found = body;
        foundKey = key;
        render();
        status('');
      } finally {
        busy = false;
        el('btn-import-region-find')?.removeAttribute('aria-busy');
      }
    }

    function render() {
      const list = el('import-region-cards');
      if (!list || !found) return;
      const rows = found.candidates || [];
      const parts = [];
      parts.push(rows.length
        ? t('{count} versions of {size}, best place first. Each keeps your map; the ground, the rivers it gathers and the climate round it are the version’s own.', {
          count: rows.length, size: found.label })
        : t('No place on this planet fits a region of this size. Try another latitude or description.'));
      if (found.aspect_note) parts.push(t(found.aspect_note));
      if (Object.keys(found.not_carried || {}).length) {
        parts.push(t('Your map’s towns and rivers come with it. Its borders, roads and other names do not: a region makes its own. Import the map as a world to keep them.'));
      }
      el('import-region-note').textContent = parts.join(' ');
      list.innerHTML = rows.map((row, index) => {
        const model = versionModel(row);
        return `<li><button type="button" class="region-candidate" data-import-region-version="${index}" aria-pressed="false">
          <img src="${escapeHtml(row.preview)}" alt="${escapeHtml(t('Version {number} of your region', { number: row.version }))}">
          <span class="region-candidate-head"><strong>${escapeHtml(model.title)}</strong><span class="region-candidate-score">${escapeHtml(model.ground)}</span></span>
          <span class="region-candidate-facts">${escapeHtml(model.facts)}</span>
          ${model.conflicts.length ? `<ul class="region-candidate-meets import-region-fights">${model.conflicts.map(text => `<li data-met="false">${escapeHtml(t(text))}</li>`).join('')}</ul>` : ''}
        </button></li>`;
      }).join('');
    }

    function choose(index) {
      const row = found?.candidates?.[index];
      if (!row) return;
      chosen = row;
      for (const button of el('import-region-cards').querySelectorAll('[data-import-region-version]')) {
        button.setAttribute('aria-pressed', String(Number(button.dataset.importRegionVersion) === index));
      }
      const model = versionModel(row);
      const levelPlan = plan?.levels?.[level()];
      const level_ = globalThis.AtlasRegionCreate?.levelModel?.(levelPlan);
      const facts = [
        [t('Version'), model.title],
        [t('Size'), found.label],
        [t('Where'), latLonText(row.lat, row.lon)],
        [t('Ground'), model.ground],
        [t('Your map'), found.lakes
          ? t('{towns} towns · {rivers} rivers · {lakes} lakes', { towns: found.towns, rivers: found.rivers, lakes: found.lakes })
          : t('{towns} towns · {rivers} rivers', { towns: found.towns, rivers: found.rivers })],
        [t('Estimate'), level_?.estimate || ''],
      ];
      el('import-region-facts').innerHTML = facts.map(([label, value]) =>
        `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join('');
      el('import-region-conflicts').innerHTML = model.conflicts
        .map(text => `<li>${escapeHtml(t(text))}</li>`).join('');
      el('import-region-build').hidden = false;
      el('import-region-build').scrollIntoView?.({ block: 'nearest' });
    }

    // -- Build -------------------------------------------------------------

    async function build() {
      if (busy || !chosen || !host || !found) return;
      if (foundKey !== versionsKey(upload(), inputs())) { forget(); return; }
      busy = true;
      const button = el('btn-import-region-build');
      button?.setAttribute('aria-busy', 'true');
      try {
        const values = inputs();
        const { ok, body } = await postCosted(`/api/worlds/${encodeURIComponent(host.worldId)}/region-world`, {
          ...values, lat: chosen.lat, lon: chosen.lon, variant: chosen.variant, drawing: found.drawing,
        }, 'import-region-cost');
        if (!ok) {
          status(win.AtlasJobCosts?.text(body.cost, 'error') || body.error || t('The region could not be started.'), 'error');
          return;
        }
        if (body.status !== 'ready') {
          el('import-region-progress').hidden = false;
          status(t('Building the region…'));
          const ended = await follow(host.worldId, 'region_map');
          el('import-region-progress').hidden = true;
          if (ended.status !== 'completed') {
            status(ended.status === 'cancelled' ? t('The region was stopped; its finished tiles are kept.')
              : (ended.error || t('The region could not be built.')), 'error');
            return;
          }
        }
        status(t('The region is ready. Opening it…'));
        const worldId = host.worldId;
        host = null;
        found = null;
        chosen = null;
        await bridge().reloadWorld?.(worldId);
      } finally {
        busy = false;
        button?.removeAttribute('aria-busy');
      }
    }

    // -- wiring --------------------------------------------------------------

    function onClick(event) {
      const card = event.target.closest?.('[data-import-region-version]');
      if (card) { choose(Number(card.dataset.importRegionVersion)); return; }
      if (event.target.closest?.('#btn-import-region-find')) { find(); return; }
      if (event.target.closest?.('#btn-import-region-build')) build();
    }

    function init() {
      if (initialized) return;
      const box = section();
      const view = tab();
      if (!box || !view) return;
      initialized = true;
      box.addEventListener('click', onClick);
      box.addEventListener('change', event => {
        if (event.target.name === 'import-region-level' && chosen) choose(found.candidates.indexOf(chosen));
      });
      if (win.MutationObserver) {
        new win.MutationObserver(sync).observe(view, {
          attributes: true, attributeFilter: ['data-create-view'] });
      }
      sync();
    }

    return Object.freeze({
      init, sync, find, choose, build, readPlan,
      state: () => ({ plan, host, found, chosen, busy }),
    });
  }

  const api = { create, versionModel, sizeBody, versionsKey };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));

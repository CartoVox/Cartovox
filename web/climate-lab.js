/* CartoVox seasonal climate inspection and comparison controller. */
(function attachAtlasClimateLab(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasClimateLab = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function climateLabModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    const PARAMETERS = Object.freeze([
      Object.freeze(['axial_tilt_deg', 'Axial tilt']),
      Object.freeze(['day_length_hours', 'Day length']),
      Object.freeze(['surface_pressure_bar', 'Surface pressure']),
      Object.freeze(['solar_constant', 'Stellar flux']),
      Object.freeze(['orbital_eccentricity', 'Orbital eccentricity']),
      Object.freeze(['atmospheric_greenhouse_c', 'Greenhouse warming']),
    ]);

    const trackWork = (task, options) => Helpers.trackWork(task, options);

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const displayMetricUnit = context.displayMetricUnit
        || ((_value, _unit) => String(_value ?? ''));
      const climate = { frames: null };
      const ownedListeners = [];
      let initialized = false;
      let seasonsVersion = 0;
      let comparisonVersion = 0;
      let reviewVersion = 0;

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function currentWorld(version, expectedVersion, worldId) {
        return initialized && version === expectedVersion
          && state.activeWorldId === worldId;
      }

      async function loadSeasons() {
        const readout = doc.getElementById?.('climate-lab-season-readout');
        const layerSelect = doc.getElementById?.('climate-lab-layer');
        const slider = doc.getElementById?.('climate-lab-season');
        const worldId = state.activeWorldId;
        if (!worldId || !readout) return;
        const version = ++seasonsVersion;
        const layer = layerSelect?.value || 'temperature';
        if (!readout.textContent) readout.textContent = 'Reading the year…';
        try {
          // The readout keeps the previous layer's words while the next one
          // is read, so it dims rather than going blank.
          const { response, data } = await trackWork(async () => {
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/climate-seasons`
              + `?layer=${encodeURIComponent(layer)}`);
            return { response: answer, data: await answer.json() };
          }, { region: readout, notice: { title: 'Still reading the year',
            detail: 'The seasonal frames are being sampled from this world.' } });
          if (!response.ok) throw new Error(data.error || 'could not read the year');
          if (!currentWorld(version, seasonsVersion, worldId)) return;
          climate.frames = data;
          if (!data.available) {
            readout.textContent = data.note;
            if (slider) slider.disabled = true;
            return;
          }
          if (slider) {
            slider.disabled = false;
            slider.max = String(Math.max(0, (data.frames || []).length - 1));
          }
          if (layerSelect && !layerSelect.options.length) {
            layerSelect.innerHTML = (data.layers || []).map(row =>
              `<option value="${escapeHtml(row.id)}">${escapeHtml(row.label)}</option>`
            ).join('');
            layerSelect.value = layer;
          }
          renderSeason();
        } catch (error) {
          if (currentWorld(version, seasonsVersion, worldId)) {
            climate.frames = null;
            const slider = doc.getElementById?.('climate-lab-season');
            if (slider) slider.disabled = true;
            readout.textContent = error.message;
          }
        }
      }

      function renderSeason() {
        const readout = doc.getElementById?.('climate-lab-season-readout');
        const slider = doc.getElementById?.('climate-lab-season');
        const data = climate.frames;
        if (!readout || !data?.available) return;
        const frame = (data.frames || [])[Number(slider?.value || 0)];
        if (!frame) return;
        readout.innerHTML = `<strong>${escapeHtml(frame.season)}</strong> — `
          + `${escapeHtml(displayMetricUnit(frame.min, data.unit, 2))} to `
          + `${escapeHtml(displayMetricUnit(frame.max, data.unit, 2))}, `
          + `global mean ${escapeHtml(displayMetricUnit(frame.mean, data.unit, 2))}. `
          + `<em>${escapeHtml(data.resolution_note || '')}</em>`;
      }

      async function runComparison() {
        const host = doc.getElementById?.('climate-lab-compare');
        const parameter = doc.getElementById?.('climate-lab-parameter')?.value;
        const raw = doc.getElementById?.('climate-lab-value')?.value;
        const worldId = state.activeWorldId;
        if (!host || !worldId) return;
        if (!parameter || raw === '') {
          host.innerHTML = '<p class="side-note">Pick a parameter and a value.</p>';
          return;
        }
        const version = ++comparisonVersion;
        host.innerHTML = '<p class="side-note">Solving the climate twice…</p>';
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/climate-compare`,
              { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ changes: { [parameter]: Number(raw) } }) });
            return { response: answer, data: await answer.json() };
          }, { control: doc.getElementById?.('btn-climate-compare'), working: 'Comparing…',
            notice: { title: 'Still comparing climates',
              detail: 'Both climates are solved over the whole world before the difference shows.' } });
          if (!response.ok) throw new Error(data.error || 'could not compare');
          if (!currentWorld(version, comparisonVersion, worldId)) return;
          const changed = Object.values(data.changed || {})[0];
          host.innerHTML = `<p class="side-note">${escapeHtml(changed?.label || parameter)} `
            + `${escapeHtml(changed?.from)} → ${escapeHtml(changed?.to)}</p>`
            + (data.comparisons || []).map(row => `
              <div class="cell-reading"><span>${escapeHtml(row.label)}</span>
                <strong>${escapeHtml(displayMetricUnit(row.before_mean, row.unit, 2))} → ${escapeHtml(displayMetricUnit(row.after_mean, row.unit, 2))}</strong>
              </div>`).join('')
            + `<p class="side-note">${escapeHtml(data.note || '')}</p>`;
        } catch (error) {
          if (currentWorld(version, comparisonVersion, worldId)) {
            host.innerHTML = `<p class="cell-error">${escapeHtml(error.message)}</p>`;
          }
        }
      }

      async function writeReview() {
        const host = doc.getElementById?.('climate-lab-review');
        const worldId = state.activeWorldId;
        if (!host || !worldId) return;
        const version = ++reviewVersion;
        host.textContent = 'Gathering the evidence…';
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/climate-review`,
              { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ locations: [], note: '' }) });
            return { response: answer, data: await answer.json() };
          }, { control: doc.getElementById?.('btn-climate-review'), working: 'Writing…',
            notice: { title: 'Still writing the climate review',
              detail: 'The checks and the fitted response are being gathered beside this world.' } });
          if (!response.ok) throw new Error(data.error || 'could not write the bundle');
          if (!currentWorld(version, reviewVersion, worldId)) return;
          const checks = data.review?.plausibility?.checks?.length || 0;
          host.textContent = `Written as ${data.written} beside this world — `
            + `${checks} checks and the fitted response. It stays on this machine.`;
        } catch (error) {
          if (currentWorld(version, reviewVersion, worldId)) {
            host.textContent = error.message;
          }
        }
      }

      function close() {
        const panel = doc.getElementById?.('climate-lab-panel');
        const toggle = doc.getElementById?.('btn-climate-lab');
        panel?.classList.add('hidden');
        toggle?.setAttribute('aria-pressed', 'false');
      }

      function init() {
        if (initialized) return controller;
        const panel = doc.getElementById?.('climate-lab-panel');
        const toggle = doc.getElementById?.('btn-climate-lab');
        if (!panel || !toggle) return controller;
        initialized = true;

        const parameterSelect = doc.getElementById?.('climate-lab-parameter');
        if (parameterSelect) {
          parameterSelect.innerHTML = PARAMETERS.map(([id, label]) =>
            `<option value="${id}">${escapeHtml(label)}</option>`).join('');
        }

        listen(toggle, 'click', () => {
          const opening = panel.classList.contains('hidden');
          panel.classList.toggle('hidden', !opening);
          toggle.setAttribute('aria-pressed', String(opening));
          if (opening) loadSeasons();
        });
        listen(doc.getElementById?.('btn-close-climate-lab'), 'click', close);
        listen(doc.getElementById?.('climate-lab-layer'), 'change', loadSeasons);
        listen(doc.getElementById?.('climate-lab-season'), 'input', renderSeason);
        listen(doc.getElementById?.('btn-climate-compare'), 'click', runComparison);
        listen(doc.getElementById?.('btn-climate-review'), 'click', writeReview);
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        seasonsVersion += 1;
        comparisonVersion += 1;
        reviewVersion += 1;
        climate.frames = null;
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        render: renderSeason,
        dispose,
        load: loadSeasons,
        compare: runComparison,
        writeReview,
        close,
        parameters: () => PARAMETERS.map(row => [...row]),
        hasFrames: () => Boolean(climate.frames),
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));

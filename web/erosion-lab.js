/* CartoVox non-destructive erosion preview and re-simulation controller. */
(function attachAtlasErosionLab(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasErosionLab = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function erosionLabModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    const trackWork = (task, options) => Helpers.trackWork(task, options);

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const displayUnit = context.displayUnit
        || ((_kind, value) => String(value ?? ''));
      const makeParameters = context.URLSearchParams
        || (typeof URLSearchParams !== 'undefined' ? URLSearchParams : null);
      const startInterval = context.setInterval || setInterval;
      const stopInterval = context.clearInterval || clearInterval;
      const erosion = {
        catalog: null,
        settings: null,
        divisor: 4,
        overlay: null,
        polling: null,
        preview: null,
      };
      const ownedListeners = [];
      let initialized = false;
      let loadPromise = null;
      let previewVersion = 0;
      let acceptVersion = 0;
      let pollVersion = 0;
      let overlayWorld = null;
      let panelObserver = null;
      let resizeObserver = null;

      // A map of its own open over the World map (a disc, a continent, a
      // region: continent-maps.js): the overlay is laid on it.
      const ownMap = () => {
        const maps = win.AtlasContinentMaps?.instance || globalThis.AtlasContinentMaps?.instance;
        return maps?.isOpen?.() ? maps : null;
      };

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function currentWorld(version, expectedVersion, worldId) {
        return initialized && version === expectedVersion
          && state.activeWorldId === worldId;
      }

      async function loadCatalog() {
        if (erosion.catalog) return erosion.catalog;
        if (loadPromise) return loadPromise;
        loadPromise = (async () => {
          const response = await request('/api/erosion-lab');
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || 'the Erosion Lab could not load');
          erosion.catalog = data;
          erosion.divisor = data.default_divisor;
          if (!erosion.settings) {
            erosion.settings = {};
            data.controls.forEach((control) => {
              erosion.settings[control.id] = control.default;
            });
          }
          return data;
        })();
        try {
          return await loadPromise;
        } finally {
          loadPromise = null;
        }
      }

      function renderControls() {
        const host = doc.getElementById?.('erosion-controls');
        const catalog = erosion.catalog;
        if (!host || !catalog) return;
        host.innerHTML = '';
        catalog.controls.forEach((control) => {
          const block = doc.createElement('div');
          block.className = 'erosion-control'
            + (control.preview === false ? ' erosion-control-deferred' : '');

          const head = doc.createElement('label');
          head.className = 'erosion-control-head';
          head.textContent = control.label;
          const value = doc.createElement('output');
          value.className = 'erosion-value';
          value.dataset.erosionValue = control.id;
          head.appendChild(value);

          const slider = doc.createElement('input');
          slider.type = 'range';
          slider.id = `erosion-control-${control.id}`;
          head.htmlFor = slider.id;
          slider.min = String(control.min);
          slider.max = String(control.max);
          slider.step = String(control.step);
          slider.value = String(erosion.settings[control.id]);
          slider.dataset.erosionControl = control.id;
          slider.dataset.erosionStep = String(control.step);
          showControlValue(slider, value);

          // What the control means folds behind its mark; the model's limit
          // stands only where it changes what the preview shows, as the
          // badge's tip (cut pass, 2026-10-02).
          const plain = doc.createElement('p');
          plain.className = 'side-note';
          plain.textContent = control.plain;

          block.append(head, slider, plain);
          if (control.preview === false) {
            const badge = doc.createElement('span');
            badge.className = 'erosion-badge';
            badge.textContent = 'not in this preview';
            badge.dataset.tip = control.honest_limit || '';
            block.appendChild(badge);
          }
          host.appendChild(block);
        });

        const divisor = doc.getElementById?.('erosion-divisor');
        if (divisor && !divisor.options.length) {
          catalog.divisors.forEach((number) => {
            const option = doc.createElement('option');
            option.value = String(number);
            option.textContent = number === 2 ? 'Finer (slower)'
              : number === 4 ? 'Balanced' : 'Coarser (fastest)';
            divisor.appendChild(option);
          });
          divisor.value = String(erosion.divisor);
        }
        const note = doc.getElementById?.('erosion-note');
        if (note) note.textContent = catalog.note;
      }

      function showControlValue(slider, output = null) {
        const id = slider?.dataset?.erosionControl;
        const value = output || doc.querySelector?.(
          `[data-erosion-value="${id}"]`);
        if (!id || !value) return;
        const step = Number(slider.dataset.erosionStep);
        value.textContent = step === 1
          ? String(Math.round(Number(slider.value)))
          : `×${Number(slider.value).toFixed(2)}`;
        if (id === 'age') {
          value.textContent = `${Math.round(Number(slider.value))} Myr`;
        }
      }

      function handleControlInput(event) {
        const slider = event.target.closest?.('[data-erosion-control]');
        if (!slider || !erosion.settings) return;
        const id = slider.dataset.erosionControl;
        erosion.settings[id] = Number(slider.value);
        showControlValue(slider);
      }

      function figure(label, before, after, unit, invert, displayKind = null) {
        const delta = after - before;
        const row = doc.createElement('div');
        row.className = 'erosion-figure';
        const arrow = delta === 0 ? '—' : (delta > 0 ? '↑' : '↓');
        const sense = delta === 0 ? ''
          : ((delta < 0) === !invert ? ' erosion-down' : ' erosion-up');
        const digits = Math.abs(delta) < 1 ? 3 : 1;
        const shown = value => displayKind
          ? displayUnit(displayKind, value, digits)
          : `${value}${unit}`;
        const shownDelta = displayKind
          ? displayUnit(displayKind, Math.abs(delta), digits)
          : `${Math.abs(delta).toFixed(digits)}${unit}`;
        row.innerHTML = `<span>${escapeHtml(label)}</span>`
          + `<span>${escapeHtml(shown(before))} <em>${arrow}</em> ${escapeHtml(shown(after))}`
          + `<b class="${sense.trim()}">${delta > 0 ? '+' : delta < 0 ? '−' : ''}${escapeHtml(shownDelta)}</b></span>`;
        return row;
      }

      async function runBench() {
        const button = doc.getElementById?.('btn-erosion-run');
        const status = doc.getElementById?.('erosion-status');
        const worldId = state.activeWorldId;
        if (!worldId || !button || !status) return;
        const version = ++previewVersion;
        button.disabled = true;
        const previous = button.textContent;
        button.textContent = 'Running…';
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/erosion-lab/preview`,
            { method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ settings: erosion.settings,
                                     divisor: erosion.divisor }) });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || 'the bench could not run');
          if (!currentWorld(version, previewVersion, worldId)) return;
          renderPreview(data);
          status.textContent = 'Nothing has been changed. This is a preview.';
        } catch (error) {
          if (currentWorld(version, previewVersion, worldId)) {
            status.textContent = error.message;
          }
        } finally {
          if (currentWorld(version, previewVersion, worldId)) {
            button.disabled = false;
            button.textContent = previous;
          }
        }
      }

      function renderPreview(data) {
        if (!data) return;
        erosion.preview = data;
        const resolution = doc.getElementById?.('erosion-resolution');
        if (resolution) resolution.textContent = data.resolution.note;

        const compare = doc.getElementById?.('erosion-compare');
        if (compare) {
          compare.innerHTML = '';
          compare.append(
            figure('Mean land height', data.before.mean_elevation_m,
              data.after.mean_elevation_m, '', false, 'length-m'),
            figure('Local relief', data.before.local_relief_m,
              data.after.local_relief_m, '', false, 'length-m'),
            figure('Land carrying a channel',
              +(data.before.channel_share * 100).toFixed(2),
              +(data.after.channel_share * 100).toFixed(2), '%', true));
        }

        const moved = doc.getElementById?.('erosion-moved');
        if (moved) {
          moved.innerHTML = '';
          const labels = { incision: 'River incision', hillslope: 'Slope creep',
                           deposition: 'Floodplain build-up' };
          Object.entries(data.moved).forEach(([key, term]) => {
            const row = doc.createElement('div');
            row.className = 'erosion-figure';
            row.innerHTML = `<span>${escapeHtml(labels[key] || key)}</span>`
              + `<span>${escapeHtml(displayUnit('length-m', term.mean_m, 2))} average · ${escapeHtml(displayUnit('length-m', term.max_m, 2))} at most</span>`;
            moved.appendChild(row);
          });
        }

        const balance = doc.getElementById?.('erosion-balance');
        if (balance) {
          balance.textContent =
            `${data.mass_balance.statement} ${data.mass_balance.caveat}`;
        }

        const approximation = doc.getElementById?.('erosion-approximation');
        if (!approximation) return;
        approximation.innerHTML = '';
        const headline = doc.createElement('strong');
        headline.textContent = data.approximation.headline;
        approximation.appendChild(headline);
        const reasons = doc.createElement('ul');
        data.approximation.reasons.forEach((reason) => {
          const item = doc.createElement('li');
          item.textContent = reason;
          reasons.appendChild(item);
        });
        approximation.appendChild(reasons);
        const fair = doc.createElement('p');
        fair.className = 'side-note';
        fair.textContent = data.approximation.fair_use;
        approximation.appendChild(fair);
      }

      function renderOverlayButtons() {
        const host = doc.getElementById?.('erosion-overlays');
        const catalog = erosion.catalog;
        if (!host || !catalog) return;
        host.innerHTML = '';
        catalog.overlays.forEach((overlay) => {
          const button = doc.createElement('button');
          button.type = 'button';
          button.className = 'erosion-overlay-btn';
          button.textContent = overlay.label;
          button.title = overlay.note;
          button.dataset.erosionOverlay = overlay.id;
          host.appendChild(button);
        });
        const off = doc.createElement('button');
        off.type = 'button';
        off.className = 'erosion-overlay-btn';
        off.textContent = 'None';
        off.dataset.erosionOverlay = '';
        host.appendChild(off);
      }

      function handleOverlayClick(event) {
        const button = event.target.closest?.('[data-erosion-overlay]');
        if (!button) return;
        const overlay = erosion.catalog?.overlays.find(
          row => row.id === button.dataset.erosionOverlay);
        if (overlay) showOverlay(overlay);
        else clearOverlay();
      }

      function overlayLayer() {
        let layer = doc.getElementById?.('erosion-overlay-img');
        if (!layer) {
          layer = doc.createElement('img');
          layer.id = 'erosion-overlay-img';
          layer.className = 'erosion-overlay-img';
          layer.alt = '';
          doc.getElementById?.('map-container')?.appendChild(layer);
          listen(layer, 'load', () => {
            if (!erosion.overlay || overlayWorld !== state.activeWorldId) return;
            fitOverlay();
            layer.classList.remove('hidden');
          });
          listen(layer, 'error', () => {
            if (!erosion.overlay || overlayWorld !== state.activeWorldId) return;
            layer.classList.add('hidden');
            const status = doc.getElementById?.('erosion-status');
            if (status) status.textContent = 'This overlay could not load. Choose it again to retry.';
          });
        }
        return layer;
      }

      function clearOverlay() {
        erosion.overlay = null;
        overlayWorld = null;
        const layer = doc.getElementById?.('erosion-overlay-img');
        if (layer) layer.classList.add('hidden');
        ownMap()?.setToolLayer?.('erosion', null);
        const scale = doc.getElementById?.('erosion-overlay-scale');
        if (scale) scale.textContent = '';
        doc.querySelectorAll?.('.erosion-overlay-btn').forEach(
          button => button.classList.remove('active'));
      }

      function showOverlay(overlay) {
        if (!state.activeWorldId || !makeParameters) return;
        erosion.overlay = overlay.id;
        overlayWorld = state.activeWorldId;
        const parameters = new makeParameters({
          key: overlay.id,
          divisor: String(erosion.divisor),
        });
        Object.entries(erosion.settings || {}).forEach(([key, value]) => {
          parameters.set(key, String(value));
        });
        const maps = ownMap();
        // On a map of its own the whole globe's sheet is laid on its plane
        // (continent-maps.js setToolLayer); on the World map it is drawn in
        // the map's projection.
        parameters.set('projection', maps ? 'equirectangular' : context.projection?.activeId?.() || 'equirectangular');
        parameters.set('centre', String(maps ? 0 : context.projection?.centreLongitude?.() || 0));
        const url = `/api/worlds/${encodeURIComponent(state.activeWorldId)}`
          + `/erosion-lab/overlay?${parameters.toString()}`;
        const layer = overlayLayer();
        layer.classList.add('hidden');
        if (maps) maps.setToolLayer?.('erosion', { picture: { url, opacity: 1 } });
        else layer.src = url;
        doc.querySelectorAll?.('.erosion-overlay-btn').forEach((button) => {
          button.classList.toggle('active', button.textContent === overlay.label);
        });
        const scale = doc.getElementById?.('erosion-overlay-scale');
        if (scale) scale.textContent = overlay.note;
      }

      function fitOverlay() {
        const layer = doc.getElementById?.('erosion-overlay-img');
        const image = doc.getElementById?.('active-map-img');
        const rect = context.geometry?.geoRectInLayout(image, context.currentGeoFrame?.());
        if (!layer || !rect) return;
        Object.assign(layer.style, { inset: 'auto', left: `${rect.left}px`,
          top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px` });
      }

      function refreshOverlay() {
        if (!erosion.overlay) return;
        if (overlayWorld !== state.activeWorldId) { clearOverlay(); return; }
        const overlay = erosion.catalog?.overlays.find(row => row.id === erosion.overlay);
        if (overlay) showOverlay(overlay);
      }

      function hideOverlayWhileMapChanges() {
        doc.getElementById?.('erosion-overlay-img')?.classList.add('hidden');
      }

      async function accept() {
        const status = doc.getElementById?.('erosion-status');
        const worldId = state.activeWorldId;
        if (!worldId || !status) return;
        const version = ++acceptVersion;
        status.textContent = 'Starting the re-simulation…';
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/erosion-lab/accept`,
              { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ settings: erosion.settings }) });
            return { response: answer, data: await answer.json() };
          }, { control: doc.getElementById?.('btn-erosion-accept'), working: 'Starting…',
            notice: { title: 'Still starting the re-simulation',
              detail: 'The erosion settings are being handed to the world. Progress shows below once it runs.' } });
          if (!response.ok) {
            throw new Error(data.error || 'the re-simulation could not start');
          }
          if (!currentWorld(version, acceptVersion, worldId)) return;
          status.textContent = `Re-simulating: ${data.label}. `
            + 'Everything downstream — climate, rivers, biomes, settlements, names — '
            + 'is rebuilt from the new terrain.';
          pollJob(worldId);
        } catch (error) {
          if (currentWorld(version, acceptVersion, worldId)) {
            status.textContent = error.message;
          }
        }
      }

      function stopPolling() {
        pollVersion += 1;
        if (erosion.polling) stopInterval(erosion.polling);
        erosion.polling = null;
      }

      function pollJob(worldId = state.activeWorldId) {
        const status = doc.getElementById?.('erosion-status');
        if (!status || !worldId) return;
        stopPolling();
        const version = pollVersion;
        erosion.polling = startInterval(async () => {
          if (!currentWorld(version, pollVersion, worldId)) {
            stopPolling();
            return;
          }
          try {
            // Re-simulation shares the generation job registry. There is no
            // per-world status route to invent here.
            const response = await request(
              '/api/generate/status?world_id='
              + encodeURIComponent(worldId) + '&since=0');
            const job = await response.json();
            if (!currentWorld(version, pollVersion, worldId)) return;
            if (job.status === 'running') {
              status.textContent = `${job.progress ?? 0}% — ${job.current_step || ''}`;
              return;
            }
            stopPolling();
            status.textContent = job.status === 'completed'
              ? `${job.current_step}. A restore point is in this world's history.`
              : (job.error || 'The re-simulation did not finish.');
          } catch (error) {
            if (!currentWorld(version, pollVersion, worldId)) return;
            stopPolling();
            status.textContent = error.message;
          }
        }, 1200);
      }

      function close() {
        doc.getElementById?.('erosion-lab-panel')?.classList.add('hidden');
        doc.getElementById?.('btn-erosion-lab')
          ?.setAttribute('aria-pressed', 'false');
        clearOverlay();
      }

      function render() {
        if (erosion.preview) renderPreview(erosion.preview);
        else {
          renderControls();
          renderOverlayButtons();
        }
      }

      function init() {
        if (initialized) return controller;
        const toggle = doc.getElementById?.('btn-erosion-lab');
        const panel = doc.getElementById?.('erosion-lab-panel');
        if (!toggle || !panel) return controller;
        initialized = true;
        listen(toggle, 'click', async () => {
          const opening = panel.classList.contains('hidden');
          panel.classList.toggle('hidden', !opening);
          toggle.setAttribute('aria-pressed', String(opening));
          if (!opening) {
            clearOverlay();
            return;
          }
          const note = doc.getElementById?.('erosion-note');
          // The panel opens empty on its first visit; say so until the
          // controls arrive, and leave the note blank afterwards as before.
          const firstOpen = !erosion.catalog && note && !note.textContent;
          if (firstOpen) note.textContent = 'Loading the Erosion Lab…';
          try {
            await trackWork(() => loadCatalog(), { region: note, notice: false });
            if (!initialized) return;
            if (firstOpen) note.textContent = '';
            renderControls();
            renderOverlayButtons();
          } catch (error) {
            if (note && initialized) note.textContent = error.message;
          }
        });
        listen(doc.getElementById?.('btn-close-erosion-lab'), 'click', close);
        listen(doc.getElementById?.('erosion-divisor'), 'change', event => {
          erosion.divisor = Number(event.target.value);
        });
        listen(doc.getElementById?.('btn-erosion-run'), 'click', runBench);
        listen(doc.getElementById?.('btn-erosion-accept'), 'click', accept);
        listen(doc.getElementById?.('erosion-controls'), 'input', handleControlInput);
        listen(doc.getElementById?.('erosion-overlays'), 'click', handleOverlayClick);
        listen(doc.getElementById?.('active-map-img'), 'load', refreshOverlay);
        listen(doc, 'cartovox:projection-changed', hideOverlayWhileMapChanges);
        listen(doc, 'cartovox:map-turned', hideOverlayWhileMapChanges);
        // A map of its own opened or closed: the overlay moves to it or back.
        listen(doc, 'cartovox:own-map', () => {
          doc.getElementById?.('erosion-overlay-img')?.classList.add('hidden');
          refreshOverlay();
        });
        listen(win, 'resize', fitOverlay);
        if (win.ResizeObserver) {
          resizeObserver = new win.ResizeObserver(fitOverlay);
          const image = doc.getElementById?.('active-map-img');
          if (image) resizeObserver.observe(image);
        }
        if (win.MutationObserver) {
          panelObserver = new win.MutationObserver(() => {
            if (panel.classList.contains('hidden')) clearOverlay();
          });
          panelObserver.observe(panel, { attributes: true, attributeFilter: ['class'] });
        }
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        previewVersion += 1;
        acceptVersion += 1;
        stopPolling();
        clearOverlay();
        panelObserver?.disconnect();
        resizeObserver?.disconnect();
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        render,
        dispose,
        load: loadCatalog,
        renderControls,
        figure,
        run: runBench,
        renderPreview,
        renderOverlayButtons,
        overlayLayer,
        clearOverlay,
        showOverlay,
        accept,
        poll: pollJob,
        close,
        hasPreview: () => Boolean(erosion.preview),
        settings: () => erosion.settings ? { ...erosion.settings } : null,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));

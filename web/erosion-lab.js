/* CartoVox non-destructive erosion preview and re-simulation controller. */
(function attachAtlasErosionLab(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasErosionLab = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function erosionLabModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    const trackWork = (task, options) => Helpers.trackWork(task, options);
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    // A rebuild-across-generators notice (world/build_stamp.py), said from
    // the messages saved beside its English.
    // The change's name ("Erosion: river incision x1 → x1.5"), said from
    // the message the server sent beside it.
    const changeName = data => globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.label, data.label) ?? data.label;
    const generatorLine = notice => {
      const said = globalThis.AtlasInterfaceLanguage?.sayAll?.(notice) ?? notice;
      return `${said.title}. ${said.detail || ''}`;
    };
    const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;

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
      const requestConfirmation = context.requestConfirmation || null;
      // Adopts the started rebuild into the build window and the dock
      // (generation-runner.js attach), as the Climate and Coast Labs do.
      const startJob = context.startJob || null;
      // ``current`` is the world's own value of every control
      // (world/erosion_lab.world_settings), for ``currentWorld``; the
      // sliders start from it, so an untouched Apply changes nothing.
      const erosion = {
        catalog: null,
        settings: null,
        current: null,
        currentWorld: null,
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
      // The round-by-round pictures' player.
      let playing = null;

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
          if (!response.ok) throw new Error(data.error || t('the Erosion Lab could not load'));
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

      /* The world's own settings, read once per world: the sliders start
         there and a value beside each says when a slider has moved away. */
      async function loadWorldSettings(worldId = state.activeWorldId) {
        if (!worldId || erosion.currentWorld === worldId) return erosion.current;
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/erosion-lab/settings`);
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('this world’s erosion settings could not be read'));
        if (worldId !== state.activeWorldId) return null;
        erosion.current = data.settings || null;
        erosion.currentWorld = worldId;
        if (erosion.current) erosion.settings = { ...erosion.current };
        erosion.preview = null;
        return erosion.current;
      }

      /* True when every slider sits at the world's own value. */
      function atWorldSettings() {
        const current = erosion.current;
        if (!current || !erosion.settings) return false;
        return Object.keys(current).every(id => Number(erosion.settings[id]) === Number(current[id]));
      }

      function syncAccept() {
        const button = doc.getElementById?.('btn-erosion-accept');
        if (!button) return;
        const same = atWorldSettings();
        button.disabled = same;
        if (button.dataset) {
          button.dataset.tip = same
            ? t('Move a slider first: these are this world’s own erosion settings.')
            : t('Rebuild this world with these erosion settings; the world as it is now stays as a restore point');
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
          head.textContent = t(control.label);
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
          plain.textContent = t(control.plain);

          block.append(head, slider, plain);
          if (control.preview === false) {
            const badge = doc.createElement('span');
            badge.className = 'erosion-badge';
            badge.textContent = t('not in this preview');
            badge.dataset.tip = t(control.honest_limit || '');
            block.appendChild(badge);
          }
          host.appendChild(block);
        });

        const divisor = doc.getElementById?.('erosion-divisor');
        if (divisor && !divisor.options.length) {
          catalog.divisors.forEach((number) => {
            const option = doc.createElement('option');
            option.value = String(number);
            option.textContent = t(number === 2 ? 'Finer (slower)'
              : number === 4 ? 'Balanced' : 'Coarser (fastest)');
            divisor.appendChild(option);
          });
          divisor.value = String(erosion.divisor);
        }
        const note = doc.getElementById?.('erosion-note');
        if (note) note.textContent = t(catalog.note);
        syncAccept();
      }

      function showControlValue(slider, output = null) {
        const id = slider?.dataset?.erosionControl;
        const value = output || doc.querySelector?.(
          `[data-erosion-value="${id}"]`);
        if (!id || !value) return;
        const step = Number(slider.dataset.erosionStep);
        const shown = number => (id === 'age' ? `${Math.round(number)} Myr`
          : step === 1 ? String(Math.round(number)) : `×${decimalText(number.toFixed(2))}`);
        const own = erosion.current?.[id];
        // A slider moved off the world's own value says what it was.
        value.textContent = typeof own === 'number' && own !== Number(slider.value)
          ? t('{value} (world: {own})', { value: shown(Number(slider.value)), own: shown(own) })
          : shown(Number(slider.value));
      }

      function handleControlInput(event) {
        const slider = event.target.closest?.('[data-erosion-control]');
        if (!slider || !erosion.settings) return;
        const id = slider.dataset.erosionControl;
        erosion.settings[id] = Number(slider.value);
        showControlValue(slider);
        syncAccept();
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
          : `${decimalText(Math.abs(delta).toFixed(digits))}${unit}`;
        row.innerHTML = `<span>${escapeHtml(label)}</span>`
          + `<span>${escapeHtml(shown(before))} <em>${arrow}</em> ${escapeHtml(shown(after))}`
          + `<b class="${sense.trim()}">${!/[1-9]/.test(shownDelta) ? '' : delta > 0 ? '+' : delta < 0 ? '−' : ''}${escapeHtml(shownDelta)}</b></span>`;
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
        button.textContent = t('Eroding…');
        status.textContent = t('Running the rounds on a coarser copy of this world…');
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/erosion-lab/preview`,
            { method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ settings: erosion.settings,
                                     divisor: erosion.divisor }) });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('the preview could not run'));
          if (!currentWorld(version, previewVersion, worldId)) return;
          renderPreview(data);
          status.textContent = t('Nothing has been changed. This is a preview.');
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

      /* The world's disc, when it is a built disc world. */
      function worldDisc() {
        const record = state.activeWorldData?.region_world;
        return record?.built && record.disc?.globe_radius_km
          && state.activeWorldData?.id === state.activeWorldId ? record.disc : null;
      }

      function stopPlaying() {
        if (playing) stopInterval(playing);
        playing = null;
        const play = doc.getElementById?.('btn-erosion-play');
        if (play) play.textContent = t('Play the rounds');
      }

      function roundCaption(round, rounds) {
        return round === 0 ? t('Before the first round')
          : t('After round {round} of {rounds}', { round, rounds });
      }

      function showRound(round) {
        const frames = erosion.preview?.pictures?.frames || [];
        const image = doc.getElementById?.('erosion-round-img');
        const caption = doc.getElementById?.('erosion-round-caption');
        const slider = doc.getElementById?.('erosion-round');
        if (!frames[round]) return;
        if (image) image.src = erosion.frames?.[round] || frames[round];
        if (caption) caption.textContent = roundCaption(round, frames.length - 1);
        if (slider) slider.value = String(round);
      }

      /* Play the rounds in turn from the first, as a short time-lapse. */
      function togglePlay() {
        const frames = erosion.preview?.pictures?.frames || [];
        if (playing) { stopPlaying(); return; }
        if (frames.length < 2) return;
        let round = 0;
        showRound(round);
        const play = doc.getElementById?.('btn-erosion-play');
        if (play) play.textContent = t('Stop');
        playing = startInterval(() => {
          round += 1;
          if (round >= frames.length) { stopPlaying(); return; }
          showRound(round);
        }, 600);
      }

      /* Before beside the chosen round (the last, to begin with), a slider
         and a player through the rounds, and where they cut and built. */
      function renderPictures(pictures) {
        const host = doc.getElementById?.('erosion-pictures');
        if (!host) return;
        stopPlaying();
        erosion.frames = null;
        const frames = pictures?.frames || [];
        if (!frames.length) { host.innerHTML = ''; return; }
        const rounds = frames.length - 1;
        const size = `width="${Number(pictures.width) || 0}" height="${Number(pictures.height) || 0}"`;
        host.innerHTML = `<div class="erosion-pair">
            <figure><figcaption>${escapeHtml(t('Before'))}</figcaption>
              <img src="${escapeHtml(frames[0])}" ${size} alt="${escapeHtml(t('The ground before erosion, at preview detail'))}"></figure>
            <figure><figcaption id="erosion-round-caption">${escapeHtml(roundCaption(rounds, rounds))}</figcaption>
              <img id="erosion-round-img" src="${escapeHtml(frames[rounds])}" ${size} alt="${escapeHtml(t('The ground after the chosen round of erosion'))}"></figure>
          </div>
          ${rounds > 0 ? `<div class="erosion-rounds">
            <button type="button" id="btn-erosion-play" class="btn btn-ghost btn-sm">${escapeHtml(t('Play the rounds'))}</button>
            <input id="erosion-round" type="range" min="0" max="${rounds}" step="1" value="${rounds}" aria-label="${escapeHtml(t('Round of erosion shown'))}">
          </div>` : ''}
          ${pictures.change ? `<figure><figcaption>${escapeHtml(t('What changed: warm where the rounds cut, cool where they built up; full colour is {metres}', {
            metres: displayUnit('length-m', pictures.change_ceiling_m, 0) }))}</figcaption>
            <img src="${escapeHtml(pictures.change)}" ${size} alt="${escapeHtml(t('Where erosion cut and built, at preview detail'))}"></figure>` : ''}`;
        // On a disc the pictures of its globe are laid flat as the disc
        // (web/continent-maps.js discPicture), the Climate Lab's way.
        const disc = pictures.disc ? worldDisc() : null;
        const lay = globalThis.AtlasContinentMaps?.discPicture;
        if (disc && lay) {
          const shown = frames.slice();
          erosion.frames = shown;
          host.querySelectorAll?.('img').forEach((image) => {
            const source = image.getAttribute('src');
            lay(source, disc, 240).then((url) => {
              const index = frames.indexOf(source);
              if (index >= 0) shown[index] = url;
              image.setAttribute('width', '240');
              image.setAttribute('height', '240');
              image.src = url;
            }).catch(() => {});
          });
        }
      }

      function renderPreview(data) {
        if (!data) return;
        erosion.preview = data;
        // The sentences the server wrote, in the reader's language; the
        // kept answer holds their messages, so a change of language redraws.
        data = sayAll(data);
        const resolution = doc.getElementById?.('erosion-resolution');
        if (resolution) resolution.textContent = data.resolution.note;
        renderPictures(data.pictures);

        const compare = doc.getElementById?.('erosion-compare');
        if (compare) {
          compare.innerHTML = '';
          compare.append(
            figure(t('Mean land height'), data.before.mean_elevation_m,
              data.after.mean_elevation_m, '', false, 'length-m'),
            figure(t('Local relief'), data.before.local_relief_m,
              data.after.local_relief_m, '', false, 'length-m'),
            figure(t('Land carrying a channel'),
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
            row.innerHTML = `<span>${escapeHtml(t(labels[key] || key))}</span>`
              + `<span>${escapeHtml(t('{mean} average · {most} at most', {
                mean: displayUnit('length-m', term.mean_m, 2), most: displayUnit('length-m', term.max_m, 2) }))}</span>`;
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
          button.textContent = t(overlay.label);
          button.title = t(overlay.note);
          button.dataset.erosionOverlay = overlay.id;
          host.appendChild(button);
        });
        const off = doc.createElement('button');
        off.type = 'button';
        off.className = 'erosion-overlay-btn';
        off.textContent = t('None');
        off.dataset.tip = 'Remove the erosion overlay to see the underlying map.';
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
            if (status) status.textContent = t('This overlay could not load. Choose it again to retry.');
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
          button.classList.toggle('active', button.dataset?.erosionOverlay === overlay.id);
        });
        const scale = doc.getElementById?.('erosion-overlay-scale');
        if (scale) scale.textContent = t(overlay.note);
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

      /* Rebuild the world with these settings, as the Climate and Coast
         Labs' apply does: name the change and say how long it takes, ask,
         then hand the job to the build window. */
      async function accept() {
        const status = doc.getElementById?.('erosion-status');
        const button = doc.getElementById?.('btn-erosion-accept');
        const worldId = state.activeWorldId;
        if (!worldId || !status) return;
        const version = ++acceptVersion;
        const settings = { ...(erosion.settings || {}) };
        const post = body => request(
          `/api/worlds/${encodeURIComponent(worldId)}/erosion-lab/accept`,
          { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body) });
        status.textContent = '';
        try {
          if (requestConfirmation) {
            const { response, data } = await trackWork(async () => {
              const answer = await post({ settings, preview: true });
              return { response: answer, data: await answer.json() };
            }, { control: button, working: t('Checking…'), notice: false });
            if (!response.ok) throw new Error(data.error || t('the rebuild could not be planned'));
            if (!currentWorld(version, acceptVersion, worldId)) return;
            const description = [
              `${changeName(data)}.`,
              t('The whole world is simulated again with these erosion settings: its terrain, then its climate, rivers, biomes, settlements and names. Places keep their names where they are still there, your edits are kept, and the world as it is now stays in its history as a restore point.'),
              globalThis.AtlasInterfaceLanguage?.say?.(data.estimate?.i18n?.text, data.estimate?.text || '')
                ?? (data.estimate?.text || ''),
              data.generator?.title ? generatorLine(data.generator) : '',
            ].filter(Boolean).join(' ');
            if (!await requestConfirmation({
              eyebrow: t('Erosion Lab'),
              title: t('Apply these erosion settings and rebuild the world?'),
              description,
              confirmLabel: t('Apply and rebuild'),
            })) return;
            if (!currentWorld(version, acceptVersion, worldId)) return;
          }
          status.textContent = t('Starting the rebuild…');
          const { response, data } = await trackWork(async () => {
            const answer = await post({ settings });
            return { response: answer, data: await answer.json() };
          }, { control: button, working: t('Starting…'),
            notice: { title: t('Still starting the rebuild'),
              detail: t('The erosion settings are being handed to the world. Progress shows in the build window once it runs.') } });
          if (!response.ok) {
            throw new Error(data.error || t('the rebuild could not start'));
          }
          if (!currentWorld(version, acceptVersion, worldId)) return;
          // The rebuilt world's own settings are these: the next open reads
          // them afresh.
          erosion.currentWorld = null;
          status.textContent = t('Rebuilding: {label}. Everything downstream — climate, rivers, biomes, settlements, names — is rebuilt from the new terrain.', { label: changeName(data) });
          if (startJob) {
            startJob(worldId, { kind: 'erosion', startText: changeName(data),
              subtitle: t('Erosion Lab · whole rebuild'),
              doneText: t('{label}. A restore point is in this world’s history.', { label: changeName(data) }),
              onFailure: failed => {
                if (currentWorld(version, acceptVersion, worldId)) {
                  status.textContent = failed?.error || t('The rebuild failed. Check the build window for details.');
                }
              } });
          } else {
            pollJob(worldId);
          }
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
            const step = (globalThis.AtlasInterfaceLanguage?.say?.(job.i18n?.current_step, job.current_step) ?? job.current_step) || '';
            if (job.status === 'running') {
              status.textContent = `${job.progress ?? 0}% — ${step}`;
              return;
            }
            stopPolling();
            status.textContent = job.status === 'completed'
              ? t('{label}. A restore point is in this world’s history.', { label: step })
              : (job.error || t('The rebuild did not finish.'));
          } catch (error) {
            if (!currentWorld(version, pollVersion, worldId)) return;
            stopPolling();
            status.textContent = error.message;
          }
        }, 1200);
      }

      function close() {
        stopPlaying();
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
          if (firstOpen) note.textContent = t('Loading the Erosion Lab…');
          try {
            await trackWork(() => Promise.all([loadCatalog(), loadWorldSettings()]),
              { region: note, notice: false });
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
        // The pictures are redrawn with each preview: listen on their host.
        listen(doc.getElementById?.('erosion-pictures'), 'click', (event) => {
          if (event.target?.closest?.('#btn-erosion-play')) togglePlay();
        });
        listen(doc.getElementById?.('erosion-pictures'), 'input', (event) => {
          if (event.target?.id !== 'erosion-round') return;
          stopPlaying();
          showRound(Number(event.target.value));
        });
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
        stopPlaying();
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

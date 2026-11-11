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
    // The Climate panel (whole-planet rain and warmth) shares this
    // controller's requests, confirmation and build window.
    const Adjust = typeof module !== 'undefined' && module.exports
      ? require('./climate-adjust.js') : globalThis.AtlasClimateAdjust;

    // Global temperature leads: it is what an author looking to make the
    // planet warmer or colder asks for. It is a change in degrees from the
    // world as built (world/climate_lab.TEMPERATURE_CHANGE), so it replaces
    // the greenhouse warming it is applied through. Every other parameter
    // takes a new value, and its field starts from the world's own.
    const TEMPERATURE = 'global_temperature_change_c';
    const PARAMETERS = Object.freeze([
      Object.freeze([TEMPERATURE, 'Global temperature change (± °C)']),
      Object.freeze(['axial_tilt_deg', 'Axial tilt']),
      Object.freeze(['day_length_hours', 'Day length']),
      Object.freeze(['surface_pressure_bar', 'Surface pressure']),
      Object.freeze(['solar_constant', 'Stellar flux']),
      Object.freeze(['orbital_eccentricity', 'Orbital eccentricity']),
    ]);

    // How a world's value is written beside its field (world/climate_lab.UNITS).
    const UNITS = Object.freeze({
      axial_tilt_deg: '°', day_length_hours: ' h', surface_pressure_bar: ' bar',
      solar_constant: ' W/m²', orbital_eccentricity: '',
    });

    const trackWork = (task, options) => Helpers.trackWork(task, options);
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const displayMetricUnit = context.displayMetricUnit
        || ((_value, _unit) => String(_value ?? ''));
      const requestConfirmation = context.requestConfirmation || (async () => false);
      // Adopts the started rebuild into the build window and the dock, which
      // reopen the world when it finishes (generation-runner.js attach).
      const startJob = context.startJob || (() => false);
      // ``compared`` is the change the last comparison showed, for the world
      // it was shown on: only that is offered to apply.
      // ``settings`` is the world's own value of each parameter, from the
      // seasons read (world/climate_lab.current_settings).
      const climate = { frames: null, compared: null, settings: null };
      const ownedListeners = [];
      let initialized = false;
      let seasonsVersion = 0;
      let comparisonVersion = 0;
      let reviewVersion = 0;
      let applyVersion = 0;
      const adjust = Adjust?.create?.(context) || null;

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
          const known = Boolean(climate.settings);
          climate.settings = data.settings && typeof data.settings === 'object' ? data.settings : null;
          // The field starts from the world's value once it is known; a value
          // the author has already typed stays theirs.
          syncValueHint({ prefill: !known });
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
          + `${escapeHtml(data.disc ? t('mean over the disc') : 'global mean')} ${escapeHtml(displayMetricUnit(frame.mean, data.unit, 2))}. `
          + `<em>${escapeHtml(data.resolution_note || '')}</em>`;
      }

      function comparisonMaps(row) {
        const maps = row.maps;
        const unavailable = note => `<p class="side-note climate-comparison-unavailable">${escapeHtml(note)}</p>`;
        if (!maps) return '';
        if (!maps.available) return unavailable(maps.note || 'Map previews are unavailable for this comparison.');
        const validScale = scale => scale && Number.isFinite(scale.min)
          && Number.isFinite(scale.max) && scale.max >= scale.min
          && Array.isArray(scale.colours) && scale.colours.length === 3
          && scale.colours.every(colour => /^#[a-f0-9]{6}$/i.test(colour));
        if (![maps.before_png, maps.after_png, maps.difference_png].every(
          url => typeof url === 'string' && /^data:image\/png;base64,[a-z0-9+/]+=*$/i.test(url))
          || !validScale(maps.scale) || !validScale(maps.difference_scale)
          || !Number.isInteger(maps.width) || maps.width < 1
          || !Number.isInteger(maps.height) || maps.height < 1) {
          return unavailable('Map previews could not be read. Compare again; the summary remains available.');
        }
        const label = row.label || 'Climate';
        const unit = maps.unit || row.unit || '';
        const value = number => `${Number(number).toLocaleString(undefined, {maximumFractionDigits: 2})} ${unit}`;
        const legend = (scale, difference = false) => `<div class="climate-comparison-legend">
          <span class="climate-comparison-ramp" aria-hidden="true" style="background:linear-gradient(to right,${scale.colours.join(',')})"></span>
          <div><span>${escapeHtml(value(scale.min))}</span>${difference ? `<span>${escapeHtml(value(0))}</span>` : ''}<span>${escapeHtml(value(scale.max))}</span></div>
        </div>`;
        return `<details class="climate-comparison-maps"${row.field === 'temp_annual' ? ' open' : ''}>
          <summary>${escapeHtml(label)} maps</summary>
          <p class="side-note">Current and scenario share this scale (${escapeHtml(unit)}):</p>
          ${legend(maps.scale)}
          <div class="climate-comparison-pair">${[
            ['Current', maps.before_png], ['Scenario', maps.after_png],
          ].map(([name, url]) => `<figure><figcaption>${name}</figcaption><img src="${escapeHtml(url)}" width="${maps.width}" height="${maps.height}" alt="${escapeHtml(`${label}: ${name.toLowerCase()}, full globe`)}"></figure>`).join('')}</div>
          <figure class="climate-comparison-difference"><figcaption>Difference · scenario − current</figcaption>
            <img src="${escapeHtml(maps.difference_png)}" width="${maps.width}" height="${maps.height}" alt="${escapeHtml(`${label}: scenario minus current, full globe`)}">
            ${legend(maps.difference_scale, true)}</figure>
          <p class="side-note">${escapeHtml(maps.note || '')}${worldDisc() ? '' : ` Comparison grid: ${maps.width} × ${maps.height}; current is recalculated at this resolution.`}</p>
        </details>`;
      }

      /* The world's disc, when it is a built disc world. */
      function worldDisc() {
        const record = state.activeWorldData?.region_world;
        return record?.built && record.disc?.globe_radius_km
          && state.activeWorldData?.id === state.activeWorldId ? record.disc : null;
      }

      /* On a disc the comparison's pictures of the whole hidden globe are
         laid flat as the disc (web/continent-maps.js discPicture). */
      function layDiscPictures(host) {
        const disc = worldDisc();
        const lay = globalThis.AtlasContinentMaps?.discPicture;
        if (!disc || !lay) return;
        host.querySelectorAll?.('.climate-comparison-maps img').forEach((image) => {
          const source = image.getAttribute('src');
          image.setAttribute('alt', String(image.getAttribute('alt') || '').replace('full globe', 'the whole disc'));
          lay(source, disc, 240).then((url) => {
            image.setAttribute('width', '240');
            image.setAttribute('height', '240');
            image.src = url;
          }).catch(() => {});
        });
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
        if (parameter !== TEMPERATURE && worldValue(parameter) === Number(raw)) {
          host.innerHTML = `<p class="side-note">${escapeHtml(t('That is this world’s value now. Type a new value to compare.'))}</p>`;
          return;
        }
        const version = ++comparisonVersion;
        forgetComparison();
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
          host.innerHTML = `<p class="side-note">${escapeHtml(changeText(parameter, changed))}</p>`
            + (data.comparisons || []).map(row => `
              <div class="cell-reading"><span>${escapeHtml(row.label)}</span>
                <strong>${escapeHtml(displayMetricUnit(row.before_mean, row.unit, 2))} → ${escapeHtml(displayMetricUnit(row.after_mean, row.unit, 2))}</strong>
              </div>${comparisonMaps(row)}`).join('')
            + (!(data.comparisons || []).some(row => row.maps)
              ? '<p class="side-note climate-comparison-unavailable">This comparison has summary values only. Compare again with a version that provides map previews.</p>' : '')
            + `<p class="side-note">${escapeHtml(data.note || '')}</p>`;
          climate.compared = { worldId, changes: { [parameter]: Number(raw) } };
          layDiscPictures(host);
          showApply(true);
        } catch (error) {
          if (currentWorld(version, comparisonVersion, worldId)) {
            host.innerHTML = `<p class="cell-error">${escapeHtml(error.message)}</p>`;
          }
        }
      }

      /* "Global temperature +5 °C (greenhouse warming 0 → 5)", or
         "Axial tilt 24.5 → 30". */
      function changeText(parameter, changed) {
        if (parameter === 'global_temperature_change_c' && changed) {
          const step = Number(changed.change) || 0;
          return t('Global temperature {change} °C (greenhouse warming {from} → {to})', {
            change: `${step < 0 ? '−' : '+'}${Math.abs(step)}`, from: changed.from, to: changed.to });
        }
        return `${changed?.label || parameter} ${changed?.from} → ${changed?.to}`;
      }

      /* A parameter's value as this world has it, short enough for a field. */
      function worldValue(parameter) {
        const value = climate.settings?.[parameter];
        return typeof value === 'number' && Number.isFinite(value)
          ? Number(value.toPrecision(6)) : null;
      }

      /* The global temperature is a change, not a new value; every other
         parameter shows the world's value beside its field and, with
         ``prefill``, starts the field from it. */
      function syncValueHint({ prefill = false } = {}) {
        const input = doc.getElementById?.('climate-lab-value');
        const note = doc.getElementById?.('climate-lab-current');
        const parameter = doc.getElementById?.('climate-lab-parameter')?.value;
        const change = parameter === TEMPERATURE;
        const value = change ? null : worldValue(parameter);
        if (input && 'placeholder' in input) {
          input.placeholder = change ? t('e.g. +5 or −5') : t('new value');
          input.setAttribute?.('aria-label', change
            ? t('Change in global temperature, °C') : t('New climate value'));
          if (prefill) input.value = value === null ? '' : String(value);
        }
        if (note) {
          note.textContent = change
            ? t('A change from this world as built: +5 is warmer, −5 colder.')
            : value === null ? ''
              : t('This world now: {value}. Type the new value.', {
                value: `${value.toLocaleString(undefined, { maximumFractionDigits: 6 })}${UNITS[parameter] ?? ''}` });
        }
      }

      function showApply(visible) {
        doc.getElementById?.('btn-climate-apply')?.classList.toggle('hidden', !visible);
      }

      /* A different parameter or value is not what was compared. */
      function forgetComparison() {
        climate.compared = null;
        showApply(false);
      }

      // A reload can replace this world's saved climate without changing its
      // id. Invalidate in-flight readings as well as the visible old baseline.
      async function worldChanged(worldId) {
        await adjust?.worldChanged(worldId);
        if (!initialized || worldId !== state.activeWorldId) return;
        seasonsVersion += 1;
        comparisonVersion += 1;
        reviewVersion += 1;
        applyVersion += 1;
        climate.frames = null;
        climate.settings = null;
        forgetComparison();
        for (const id of ['climate-lab-compare', 'climate-lab-review',
          'climate-lab-apply-status', 'climate-lab-season-readout']) {
          const node = doc.getElementById?.(id);
          if (node) node.textContent = '';
        }
        // The old world's value is not this one's.
        syncValueHint({ prefill: true });
        const slider = doc.getElementById?.('climate-lab-season');
        if (slider) slider.disabled = true;
        if (!doc.getElementById?.('climate-lab-panel')?.classList.contains('hidden')) {
          await loadSeasons();
        }
      }

      /* Rebuild the world with the compared change, as the Erosion Lab's
         accept does: say what it does and how long it takes, ask, then hand
         the job to the build window. */
      async function applyComparison() {
        const status = doc.getElementById?.('climate-lab-apply-status');
        const button = doc.getElementById?.('btn-climate-apply');
        const worldId = state.activeWorldId;
        const compared = climate.compared;
        if (!worldId || !compared || compared.worldId !== worldId) {
          forgetComparison();
          return;
        }
        const version = ++applyVersion;
        const url = `/api/worlds/${encodeURIComponent(worldId)}/climate-apply`;
        const post = body => request(url, { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        if (status) status.textContent = '';
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await post({ changes: compared.changes, preview: true });
            return { response: answer, data: await answer.json() };
          }, { control: button, working: t('Checking…'), notice: false });
          if (!response.ok) throw new Error(data.error || t('the rebuild could not be planned'));
          if (!currentWorld(version, applyVersion, worldId)) return;
          const description = [
            `${data.label}.`,
            t('The whole world is simulated again with this setting. Places keep their names where they are still there, your edits are kept, and the world as it is now stays in its history as a restore point.'),
            // The rebuild's estimate, in the reader's language (its i18n sidecar).
            globalThis.AtlasInterfaceLanguage?.say?.(data.estimate?.i18n?.text, data.estimate?.text || '')
              ?? (data.estimate?.text || ''),
            data.generator?.title ? `${data.generator.title}. ${data.generator.detail || ''}` : '',
          ].filter(Boolean).join(' ');
          if (!await requestConfirmation({
            eyebrow: t('Climate Lab'),
            title: t('Apply this change and rebuild the world?'),
            description,
            confirmLabel: t('Apply and rebuild'),
          })) return;
          if (!currentWorld(version, applyVersion, worldId) || climate.compared !== compared) return;
          const started = await post({ changes: compared.changes });
          const result = await started.json();
          if (!started.ok) throw new Error(result.error || t('the rebuild could not start'));
          if (!currentWorld(version, applyVersion, worldId)) return;
          forgetComparison();
          if (status) status.textContent = t('Rebuilding: {label}.', { label: result.label });
          startJob(worldId, { kind: 'climate', startText: result.label,
            subtitle: t('Climate Lab · whole rebuild'),
            doneText: t('{label}. A restore point is in this world’s history.', { label: result.label }),
            onFailure: data => {
              if (currentWorld(version, applyVersion, worldId) && status) {
                status.textContent = data?.error || t('The rebuild failed. Check the build window for details.');
              }
            },
            onCancel: () => {
              if (currentWorld(version, applyVersion, worldId) && status) {
                status.textContent = t('The rebuild was cancelled.');
              }
            } });
        } catch (error) {
          if (currentWorld(version, applyVersion, worldId) && status) {
            status.textContent = error.message;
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
        adjust?.init();
        if (initialized) return controller;
        const panel = doc.getElementById?.('climate-lab-panel');
        const toggle = doc.getElementById?.('btn-climate-lab');
        if (!panel || !toggle) return controller;
        initialized = true;

        const parameterSelect = doc.getElementById?.('climate-lab-parameter');
        if (parameterSelect) {
          parameterSelect.innerHTML = PARAMETERS.map(([id, label]) =>
            `<option value="${id}">${escapeHtml(t(label))}</option>`).join('');
        }
        syncValueHint();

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
        listen(doc.getElementById?.('btn-climate-apply'), 'click', applyComparison);
        listen(parameterSelect, 'change', () => { forgetComparison(); syncValueHint({ prefill: true }); });
        listen(doc.getElementById?.('climate-lab-value'), 'input', forgetComparison);
        listen(doc.getElementById?.('btn-climate-review'), 'click', writeReview);
        return controller;
      }

      function dispose() {
        adjust?.dispose();
        if (!initialized) return;
        initialized = false;
        seasonsVersion += 1;
        comparisonVersion += 1;
        reviewVersion += 1;
        applyVersion += 1;
        climate.frames = null;
        climate.compared = null;
        climate.settings = null;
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
        worldChanged,
        compare: runComparison,
        apply: applyComparison,
        writeReview,
        close,
        parameters: () => PARAMETERS.map(row => [...row]),
        hasFrames: () => Boolean(climate.frames),
        compared: () => (climate.compared ? { ...climate.compared.changes } : null),
        isInitialized: () => initialized,
        adjust: () => adjust,
      });
      return controller;
    }

    return { create };
  }));

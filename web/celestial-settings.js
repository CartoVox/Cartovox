/* CartoVox author-facing star, orbit, rotation and moon controls. */
(function attachAtlasCelestialSettings(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCelestialSettings = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function celestialSettingsModule() {
    'use strict';

    const GROUPS = Object.freeze([
      Object.freeze({
        id: 'rotation',
        title: 'Rotation & year',
        fields: Object.freeze([
          Object.freeze({name: 'day_length_hours', label: 'Day length', unit: 'hours'}),
          Object.freeze({name: 'rotation_direction', label: 'Spin direction', unit: ''}),
          Object.freeze({name: 'year_length_days', label: 'Year length', unit: 'local days'}),
          Object.freeze({name: 'axial_tilt_deg', label: 'Axial tilt', unit: '°'}),
        ]),
      }),
      Object.freeze({
        id: 'star',
        title: 'Star & orbit',
        fields: Object.freeze([
          Object.freeze({name: 'star_luminosity_solar', label: 'Luminosity', unit: 'Suns'}),
          Object.freeze({name: 'star_mass_solar', label: 'Star mass', unit: 'Suns'}),
          Object.freeze({name: 'orbital_distance_au', label: 'Orbital distance', unit: 'AU'}),
          Object.freeze({name: 'orbital_eccentricity', label: 'Eccentricity', unit: ''}),
        ]),
      }),
      Object.freeze({
        id: 'satellite',
        title: 'Dominant moon',
        fields: Object.freeze([
          Object.freeze({name: 'tides_enabled', label: 'Model tides', unit: ''}),
          Object.freeze({name: 'moon_mass_lunar', label: 'Moon mass', unit: 'Moons'}),
          Object.freeze({name: 'moon_distance_km', label: 'Moon distance', unit: 'km'}),
          Object.freeze({name: 'moon_orbital_period_days', label: 'Moon orbit', unit: 'local days'}),
          Object.freeze({name: 'moon_inclination_deg', label: 'Moon inclination', unit: '°'}),
        ]),
      }),
    ]);

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const fetchApi = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value));
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const host = doc.getElementById?.('celestial-controls');
      const consequences = doc.getElementById?.('celestial-consequences');
      const chip = doc.getElementById?.('celestial-summary-chip');
      const lighting = doc.getElementById?.('permanent-light');
      const listeners = [];
      let initialized = false;
      let timer = null;
      let requestVersion = 0;
      let lastSummary = null;

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push([target, type, handler]);
      }

      function schemaFields() {
        const fields = new Map();
        (state.settingsSchema || []).forEach(group =>
          (group.fields || []).forEach(field => fields.set(field.name, field)));
        return fields;
      }

      function numberText(value) {
        const number = Number(value);
        if (!Number.isFinite(number)) return '';
        if (Math.abs(number) >= 10000) return number.toFixed(0);
        if (Math.abs(number) >= 100) return number.toFixed(1).replace(/\.0$/, '');
        return number.toFixed(4).replace(/0+$/, '').replace(/\.$/, '');
      }

      function controlMarkup(spec, schema) {
        const value = state.settingsValues?.[spec.name] ?? schema?.value ?? '';
        const type = schema?.type || (typeof value === 'boolean' ? 'bool' : 'float');
        if (type === 'bool') {
          return `<label class="celestial-switch">
            <input type="checkbox" data-celestial-setting="${spec.name}"
                   data-type="bool" ${value ? 'checked' : ''}>
            <span><strong>${escapeHtml(spec.label)}</strong></span>
          </label>`;
        }
        if (type === 'str' && schema?.choices?.length) {
          return `<label class="celestial-field">
            <span>${escapeHtml(spec.label)}</span>
            <span class="celestial-input-wrap">
              <select data-celestial-setting="${spec.name}" data-type="str">${
                schema.choices.map(choice => {
                  const choiceValue = typeof choice === 'string' ? choice : choice.value;
                  const label = typeof choice === 'string'
                    ? choice : (choice.label || choice.value);
                  const selected = String(choiceValue) === String(value) ? ' selected' : '';
                  return `<option value="${escapeHtml(String(choiceValue))}"${selected}>${
                    escapeHtml(String(label))}</option>`;
                }).join('')}</select>
            </span>
          </label>`;
        }
        const min = schema?.min === null || schema?.min === undefined
          ? '' : ` min="${schema.min}"`;
        const max = schema?.max === null || schema?.max === undefined
          ? '' : ` max="${schema.max}"`;
        const step = type === 'int' ? '1' : 'any';
        return `<label class="celestial-field">
          <span>${escapeHtml(spec.label)}</span>
          <span class="celestial-input-wrap">
            <input type="number" data-celestial-setting="${spec.name}"
                   data-type="${type}" value="${escapeHtml(numberText(value))}"
                   step="${step}"${min}${max}>
            ${spec.unit ? `<em>${escapeHtml(spec.unit)}</em>` : ''}
          </span>
        </label>`;
      }

      function renderControls() {
        if (!host) return false;
        const fields = schemaFields();
        if (!fields.size) {
          host.innerHTML = '<p class="side-note" data-i18n="Loading celestial settings…">Loading celestial settings…</p>';
          return false;
        }
        host.innerHTML = GROUPS.map(group => `
          <fieldset class="celestial-group" data-celestial-group="${group.id}">
            <legend>${escapeHtml(group.title)}</legend>
            <div class="celestial-field-grid">${group.fields.map(spec =>
              controlMarkup(spec, fields.get(spec.name))).join('')}</div>
          </fieldset>`).join('');
        return true;
      }

      function syncControls() {
        if (!host) return;
        host.querySelectorAll?.('[data-celestial-setting]').forEach(control => {
          const value = state.settingsValues?.[control.dataset.celestialSetting];
          if (value === undefined) return;
          if (control.dataset.type === 'bool') control.checked = !!value;
          else if (control.dataset.type === 'str') control.value = String(value);
          else if (doc.activeElement !== control) control.value = numberText(value);
        });
        renderLighting();
      }

      function renderLighting() {
        if (!lighting) return;
        const values = state.settingsValues || {};
        const toggle = doc.getElementById('permanent-light-toggle');
        const fixed = values.illumination_mode === 'fixed';
        toggle.checked = fixed;
        toggle.disabled = state.settingsBaseline?.illumination_mode === undefined;
        doc.getElementById('permanent-light-placement').hidden = !fixed;
        const latitude = Number(values.substellar_lat_deg) || 0;
        const longitude = Number(values.substellar_lon_deg) || 0;
        [['lat', latitude], ['lon', longitude]].forEach(([key, value]) => {
          const control = doc.getElementById(`permanent-light-${key}`);
          if (doc.activeElement !== control) control.value = numberText(value);
        });
        const status = doc.getElementById('permanent-light-status');
        status.textContent = `Star-facing point: ${numberText(latitude)}° latitude, ${numberText(longitude)}° longitude. Opposite hemisphere stays dark.`;
        const canvas = doc.getElementById('permanent-light-map');
        const ctx = canvas?.getContext?.('2d');
        if (!ctx || !fixed) return;
        const rad = Math.PI / 180;
        const slat = latitude * rad, slon = longitude * rad;
        for (let y = 0; y < canvas.height; y += 4) {
          const lat = (90 - (y + 2) / canvas.height * 180) * rad;
          for (let x = 0; x < canvas.width; x += 4) {
            const lon = ((x + 2) / canvas.width * 360 - 180) * rad;
            const dot = Math.sin(lat) * Math.sin(slat)
              + Math.cos(lat) * Math.cos(slat) * Math.cos(lon - slon);
            ctx.fillStyle = Math.abs(dot) < 0.025 ? '#d2d5c5' : dot > 0
              ? `rgb(${Math.round(190 + dot * 50)},${Math.round(153 + dot * 40)},94)`
              : `rgb(31,${Math.round(57 + (dot + 1) * 22)},${Math.round(86 + (dot + 1) * 20)})`;
            ctx.fillRect(x, y, 4, 4);
          }
        }
        ctx.strokeStyle = '#ffffff50';ctx.lineWidth = 1;
        for (let x = 0; x <= canvas.width; x += canvas.width / 6) {
          ctx.beginPath();ctx.moveTo(x, 0);ctx.lineTo(x, canvas.height);ctx.stroke();
        }
        for (let y = 0; y <= canvas.height; y += canvas.height / 4) {
          ctx.beginPath();ctx.moveTo(0, y);ctx.lineTo(canvas.width, y);ctx.stroke();
        }
        const x = (longitude + 180) / 360 * canvas.width;
        const y = (90 - latitude) / 180 * canvas.height;
        ctx.fillStyle = '#fff';ctx.strokeStyle = '#3d3328';ctx.lineWidth = 3;
        ctx.beginPath();ctx.arc(x, y, 9, 0, Math.PI * 2);ctx.fill();ctx.stroke();
        canvas.setAttribute('aria-label', `Day and night map; ${status.textContent}`);
      }

      function applyLighting(values) {
        if (state.settingsBaseline?.illumination_mode === undefined) return false;
        if (context.applySettings) context.applySettings(values);
        else {
          Object.assign(state.settingsValues, values);
          Object.keys(values).forEach(name => context.noteSettingChange?.(name));
          context.renderAdvanced?.();context.updateOverrideCount?.();
        }
        syncControls();scheduleRefresh();
        return true;
      }

      function onLightingChange(event) {
        const id = event.target?.id;
        if (id === 'permanent-light-toggle') {
          applyLighting({illumination_mode: event.target.checked ? 'fixed' : 'rotating'});
        } else if (id === 'permanent-light-lat' || id === 'permanent-light-lon') {
          if (event.target.value.trim() === '') { renderLighting();return; }
          const value = Number(event.target.value);
          if (!Number.isFinite(value)) { renderLighting();return; }
          const bound = id.endsWith('lat') ? 90 : 180;
          applyLighting({[id.endsWith('lat') ? 'substellar_lat_deg' : 'substellar_lon_deg']:
            Math.max(-bound, Math.min(bound, value))});
        }
      }

      function onLightingMap(event) {
        if (state.settingsValues?.illumination_mode !== 'fixed') return;
        const canvas = event.currentTarget;
        const rect = canvas.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        applyLighting({
          substellar_lat_deg: Math.round(Math.max(-90, Math.min(90,
            90 - (event.clientY - rect.top) / rect.height * 180))),
          substellar_lon_deg: Math.round(Math.max(-180, Math.min(180,
            (event.clientX - rect.left) / rect.width * 360 - 180))),
        });
      }

      function summaryChip(summary) {
        const tide = summary.satellite.enabled
          ? `${numberText(summary.satellite.lunar_tide_ratio_to_earth)}× lunar tide`
          : 'tides off';
        const spin = summary.rotation.direction === 'retrograde' ? ' retrograde' : '';
        return `${state.settingsValues?.illumination_mode === 'fixed' ? 'Permanent day/night' : `${numberText(summary.rotation.day_length_hours)} h${spin} day`} · ${
          numberText(summary.orbit.authored_year_local_days)} d year · ${
          numberText(summary.star.flux_ratio_to_atlas_reference)}× flux · ${tide}`;
      }

      function renderConsequences(summary) {
        lastSummary = summary;
        if (chip) chip.textContent = summaryChip(summary);
        if (!consequences) return;
        const orbitClass = summary.orbit.consistency === 'review'
          ? ' celestial-consequence-warn' : '';
        consequences.innerHTML = `
          <article class="celestial-consequence">
            <span data-i18n="Rotation">Rotation</span>
            <strong>${numberText(summary.rotation.equatorial_speed_m_s)} m/s at the equator</strong>
            <p class="side-note">${escapeHtml(summary.rotation.effect)}</p>
          </article>
          <article class="celestial-consequence${orbitClass}">
            <span data-i18n="Revolution">Revolution</span>
            <strong>${numberText(summary.orbit.mean_orbital_speed_km_s)} km/s · ${
              numberText(summary.orbit.kepler_year_earth_days)} Earth days physically</strong>
            <p${orbitClass ? '' : ' class="side-note"'}>${escapeHtml(summary.orbit.consistency_note)}</p>
            ${summary.orbit.consistency === 'review' ? `
              <button type="button" class="text-btn" data-use-physical-year>
                Use ${numberText(summary.orbit.physical_year_local_days)} local days
              </button>` : ''}
          </article>
          <article class="celestial-consequence">
            <span data-i18n="Stellar heating">Stellar heating</span>
            <strong>${numberText(summary.star.annual_mean_flux_w_m2)} W/m² · ${
              numberText(summary.star.flux_ratio_to_atlas_reference)}× CartoVox reference</strong>
            <p class="side-note">${escapeHtml(summary.star.effect)}</p>
          </article>
          <article class="celestial-consequence">
            <span data-i18n="Dominant moon">Dominant moon</span>
            <strong>${summary.satellite.enabled
              ? `${numberText(summary.satellite.combined_equilibrium_range_m)} m equilibrium range`
              : 'Tidal model disabled'}</strong>
            <p class="side-note">${escapeHtml(summary.satellite.effect)}</p>
          </article>
          <details class="celestial-limits">
            <summary data-i18n="What CartoVox does not simulate">What CartoVox does not simulate</summary>
            <ul>${(summary.model_limits || []).map(limit =>
              `<li>${escapeHtml(limit)}</li>`).join('')}</ul>
          </details>`;
      }

      async function refresh() {
        if (!fetchApi || !state.settingsValues) return null;
        const version = ++requestVersion;
        if (chip) chip.textContent = 'Calculating consequences…';
        try {
          const response = await fetchApi('/api/celestial-summary', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({values: state.settingsValues}),
          });
          const data = await response.json();
          if (!initialized || version !== requestVersion) return null;
          if (!response.ok) throw new Error(data.error || 'celestial summary failed');
          renderConsequences(data);
          return data;
        } catch (error) {
          if (initialized && version === requestVersion) {
            if (chip) chip.textContent = 'Consequences unavailable';
            if (consequences) consequences.innerHTML = `
              <p class="interaction-inline-error">Could not calculate consequences: ${
                escapeHtml(String(error))}</p>`;
          }
          return null;
        }
      }

      function scheduleRefresh() {
        if (timer) cancel(timer);
        timer = schedule(() => {
          timer = null;
          refresh();
        }, 120);
      }

      function applyControl(control) {
        const name = control.dataset.celestialSetting;
        if (!name || state.settingsBaseline?.[name] === undefined) return false;
        let value;
        if (control.dataset.type === 'bool') {
          value = !!control.checked;
        } else if (control.dataset.type === 'str') {
          value = String(control.value);
        } else {
          value = Number(control.value);
          if (!Number.isFinite(value)) {
            syncControls();
            return false;
          }
          if (control.min !== '') value = Math.max(value, Number(control.min));
          if (control.max !== '') value = Math.min(value, Number(control.max));
          if (control.dataset.type === 'int') value = Math.round(value);
          control.value = numberText(value);
        }
        state.settingsValues[name] = value;
        context.noteSettingChange?.(name);
        context.renderAdvanced?.();
        context.updateOverrideCount?.();
        scheduleRefresh();
        return true;
      }

      function onChange(event) {
        const control = event.target?.closest?.('[data-celestial-setting]');
        if (control && host?.contains?.(control)) applyControl(control);
      }

      function onClick(event) {
        const physical = event.target?.closest?.('[data-use-physical-year]');
        if (physical && consequences?.contains?.(physical) && lastSummary) {
          state.settingsValues.year_length_days =
            lastSummary.orbit.physical_year_local_days;
          syncControls();
          context.noteSettingChange?.('year_length_days');
          context.renderAdvanced?.();
          context.updateOverrideCount?.();
          scheduleRefresh();
          return;
        }
        if (event.target?.closest?.('[data-open-celestial-advanced]')) {
          context.openAdvanced?.();
        }
      }

      function render() {
        renderControls();
        syncControls();
        scheduleRefresh();
        return true;
      }

      function syncFromState() {
        if (!host?.querySelector?.('[data-celestial-setting]')) renderControls();
        syncControls();
        scheduleRefresh();
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        listen(host, 'change', onChange);
        listen(consequences, 'click', onClick);
        listen(doc.getElementById?.('celestial-actions'), 'click', onClick);
        listen(lighting, 'change', onLightingChange);
        listen(doc.getElementById?.('permanent-light-map'), 'click', onLightingMap);
        render();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        requestVersion += 1;
        if (timer) cancel(timer);
        timer = null;
        listeners.splice(0).forEach(([target, type, handler]) =>
          target.removeEventListener?.(type, handler));
      }

      const controller = Object.freeze({
        init,
        dispose,
        render,
        refresh,
        syncFromState,
        applyControl,
        groups: GROUPS,
        isInitialized: () => initialized,
        listenerCount: () => listeners.length,
      });
      return controller;
    }

    return {create, GROUPS};
  }));

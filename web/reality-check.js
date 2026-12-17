/* The reality check: a saved world's seasons beside Earth's, by latitude
   and by the ground under the air (world/earth_seasons.py, TP-6). It sits
   in the health report beside "Compared with Earth", read when its fold is
   opened and kept per world revision. Every figure is a bias, never a
   grade: a fantasy world is free to differ from Earth. */
(function attachAtlasRealityCheck(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRealityCheck = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function realityCheckModule() {
    'use strict';
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]));
    const Units = () => (typeof module !== 'undefined' && module.exports
      ? require('./units.js') : globalThis.AtlasUnits);
    const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);

    const PERIODS = ['midwinter', 'spring', 'midsummer', 'autumn', 'year'];
    /* Each label is a literal message, so the catalogue sees it. */
    const periodLabel = id => ({midwinter: t('Midwinter'), spring: t('Spring'),
      midsummer: t('Midsummer'), autumn: t('Autumn'), year: t('Year')})[id] || id;
    /* A season as the hemisphere it is in lives it. */
    const localSeason = id => ({midwinter: t('winter'), spring: t('spring'), midsummer: t('summer'),
      autumn: t('autumn'), year: t('over the year')})[id] || id;
    const variableLabel = id => ({temperature: t('Air temperature'), sst: t('Sea surface temperature'),
      pressure: t('Sea-level pressure'), wind_speed: t('Wind speed'), zonal_wind: t('West–east wind'),
      cloud: t('Cloud cover'), precip: t('Rainfall')})[id] || id;
    const surfaceLabel = id => ({sea: t('At sea'), coast: t('On the coast'), inland: t('Inland')})[id] || id;
    const zoneLabel = id => ({
      north_tropics: t('northern tropics'), north_subtropics: t('northern subtropics'),
      north_midlatitudes: t('northern mid-latitudes'), north_high: t('northern high latitudes'),
      south_tropics: t('southern tropics'), south_subtropics: t('southern subtropics'),
      south_midlatitudes: t('southern mid-latitudes'), south_high: t('southern high latitudes')})[id] || id;
    const ZONE_ROW = {
      north_high: '60–90° N', north_midlatitudes: '35–60° N', north_subtropics: '25–35° N',
      north_tropics: '0–25° N', south_tropics: '0–25° S', south_subtropics: '25–35° S',
      south_midlatitudes: '35–60° S', south_high: '60–90° S'};
    const ZONE_ORDER = ['north_high', 'north_midlatitudes', 'north_subtropics', 'north_tropics',
      'south_tropics', 'south_subtropics', 'south_midlatitudes', 'south_high'];

    /* A difference or a value in the reader's units. */
    function amount(variable, value, {signed = false, absolute = false} = {}) {
      if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
      const number = Number(absolute ? Math.abs(value) : value);
      const sign = signed && number > 0 ? '+' : '';
      // Temperatures and winds in the author's units (units.js).
      if (variable === 'temperature' || variable === 'sst') {
        const kind = signed || absolute ? 'temperature-delta-c' : 'temperature-c';
        return sign + Units().format(kind, number, {digits: 1});
      }
      if (variable === 'wind_speed' || variable === 'zonal_wind') {
        return sign + Units().format('wind-ms', number, {digits: 1});
      }
      const digits = variable === 'precip' ? 2 : variable === 'cloud' ? 0 : 1;
      const unit = {pressure: 'hPa', cloud: '%', precip: t('mm/day')}[variable] || '';
      return `${sign}${localeNumber(number, {maximumFractionDigits: digits, minimumFractionDigits: digits})}${unit === '%' ? '' : ' '}${unit}`;
    }

    /* "2.1 degrees warmer than Earth", and its kind for every variable. */
    function change(row) {
      const value = amount(row.variable, row.bias, {absolute: true});
      const more = Number(row.bias) > 0;
      switch (row.variable) {
        case 'temperature':
        case 'sst':
          return more ? t('{amount} warmer than Earth', {amount: value}) : t('{amount} colder than Earth', {amount: value});
        case 'pressure':
          return more ? t('{amount} higher than Earth', {amount: value}) : t('{amount} lower than Earth', {amount: value});
        case 'wind_speed':
          return more ? t('{amount} stronger than Earth', {amount: value}) : t('{amount} weaker than Earth', {amount: value});
        case 'zonal_wind':
          return more ? t('{amount} more westerly than Earth', {amount: value}) : t('{amount} more easterly than Earth', {amount: value});
        case 'cloud':
          return more ? t('{amount} points cloudier than Earth', {amount: localeNumber(Math.abs(row.bias), {maximumFractionDigits: 0})})
            : t('{amount} points clearer than Earth', {amount: localeNumber(Math.abs(row.bias), {maximumFractionDigits: 0})});
        case 'precip': {
          const share = `${localeNumber(Math.abs(Number(row.relative || 0)) * 100, {maximumFractionDigits: 0})}%`;
          return more ? t('{amount} wetter than Earth ({share})', {amount: value, share})
            : t('{amount} drier than Earth ({share})', {amount: value, share});
        }
        default:
          return value;
      }
    }

    function reason(row) {
      const figure = (value, digits = 1) => localeNumber(Number(value), {maximumFractionDigits: digits});
      const values = {world: figure(row.world), low: figure(row.low), high: figure(row.high)};
      switch (row.code) {
        case 'shape': return t('Only a globe can be set beside Earth.');
        case 'region': return t('A region world covers only part of its planet.');
        case 'spin_lock': return t('Its spin is locked to its orbit, so its days are not Earth’s kind.');
        case 'no_seasons': return t('This world has no saved seasons to compare. Simulate it again to read them.');
        case 'radius_km': return t('Radius {world} km; comparable worlds lie between {low} and {high} km.', {...values, world: figure(row.world, 0), low: figure(row.low, 0), high: figure(row.high, 0)});
        case 'gravity': return t('Gravity {world} m/s²; comparable worlds lie between {low} and {high} m/s².', values);
        case 'day_length_hours': return t('Day {world} hours; comparable worlds lie between {low} and {high} hours.', values);
        case 'axial_tilt_deg': return t('Tilt {world}°; comparable worlds lie between {low}° and {high}°.', values);
        case 'year_earth_days': return t('Year {world} Earth days; comparable worlds lie between {low} and {high}.', {...values, world: figure(row.world, 0), low: figure(row.low, 0), high: figure(row.high, 0)});
        case 'stellar_flux_wm2': return t('Sunlight {world} W/m²; comparable worlds lie between {low} and {high} W/m².', {...values, world: figure(row.world, 0), low: figure(row.low, 0), high: figure(row.high, 0)});
        case 'orbital_eccentricity': return t('Orbit eccentricity {world}; comparable worlds have at most {high}.', {world: figure(row.world, 3), high: figure(row.high, 2)});
        case 'surface_pressure_bar': return t('Surface pressure {world} bar; comparable worlds lie between {low} and {high} bar.', {...values, world: figure(row.world, 2)});
        default: return String(row.code || '');
      }
    }

    function headline(row) {
      const season = localSeason(row.local_season);
      return `<li class="reality-headline"><strong>${escapeHtml(variableLabel(row.variable))}</strong>
        <span>${escapeHtml(`${surfaceLabel(row.surface)} · ${zoneLabel(row.zone)} · ${season}: ${change(row)}`)}</span></li>`;
    }

    /* The selected variable's biases: zones down, grounds across. */
    function table(data, view) {
      const variable = data.variables.find(item => item.id === view.variable);
      const surfaces = variable?.surfaces || [];
      const rows = data.results?.[view.period]?.[view.variable] || {};
      const cell = (surface, zone) => {
        const found = (rows[surface] || []).find(item => item.zone === zone);
        if (!found || found.bias === null || found.bias === undefined) {
          return `<td class="is-empty" title="${escapeHtml(found?.share ? t('Earth has none of this ground at these latitudes.') : t('This world has none of this ground here.'))}">—</td>`;
        }
        const title = t('This world {world}; Earth {earth} at the same latitudes', {
          world: amount(view.variable, found.world), earth: amount(view.variable, found.earth)});
        return `<td title="${escapeHtml(title)}">${escapeHtml(amount(view.variable, found.bias, {signed: true}))}</td>`;
      };
      return `<table class="reality-table">
          <caption>${escapeHtml(t('This world less Earth: {variable}', {variable: variableLabel(view.variable)}))}</caption>
          <thead><tr><th scope="col">${escapeHtml(t('Latitudes'))}</th>${surfaces.map(surface =>
            `<th scope="col">${escapeHtml(surfaceLabel(surface))}</th>`).join('')}</tr></thead>
          <tbody>${ZONE_ORDER.map(zone => `<tr><th scope="row">${escapeHtml(ZONE_ROW[zone])}</th>${surfaces.map(surface => cell(surface, zone)).join('')}</tr>`).join('')}</tbody>
        </table>`;
    }

    /* The world's and Earth's band means across the latitudes, one ground. */
    function chart(data, view) {
      const profile = data.profiles?.[view.period]?.[view.variable]?.[view.surface];
      if (!profile) return '';
      const bands = data.bands || [];
      const values = [...profile.world, ...profile.earth].filter(value => value !== null && Number.isFinite(value));
      if (!values.length) return '';
      let low = Math.min(...values);
      let high = Math.max(...values);
      if (high - low < 1e-6) { low -= 1; high += 1; }
      const width = 300; const height = 120; const pad = 6;
      const x = lat => pad + (Number(lat) + 90) / 180 * (width - 2 * pad);
      const y = value => height - pad - (value - low) / (high - low) * (height - 2 * pad);
      const line = series => {
        let path = '';
        let open = false;
        series.forEach((value, index) => {
          if (value === null || !Number.isFinite(value)) { open = false; return; }
          path += `${open ? 'L' : 'M'}${x(bands[index]).toFixed(1)} ${y(value).toFixed(1)}`;
          open = true;
        });
        return path;
      };
      const ticks = [-60, -30, 0, 30, 60].map(lat =>
        `<line class="reality-chart-grid" x1="${x(lat).toFixed(1)}" x2="${x(lat).toFixed(1)}" y1="${pad}" y2="${height - pad}"></line>`).join('');
      const label = t('{variable} by latitude, {ground}: this world and Earth', {
        variable: variableLabel(view.variable), ground: surfaceLabel(view.surface)});
      return `<figure class="reality-chart">
          <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHtml(label)}" preserveAspectRatio="none">
            ${ticks}
            <path class="reality-chart-earth" d="${line(profile.earth)}"></path>
            <path class="reality-chart-world" d="${line(profile.world)}"></path>
          </svg>
          <figcaption>
            <span class="reality-chart-axis">${escapeHtml(t('South'))}</span>
            <span class="reality-key"><i class="is-world"></i>${escapeHtml(t('This world'))}</span>
            <span class="reality-key"><i class="is-earth"></i>${escapeHtml(t('Earth'))}</span>
            <span class="reality-chart-axis">${escapeHtml(t('North'))}</span>
          </figcaption>
          <p class="reality-range">${escapeHtml(t('From {low} to {high}', {low: amount(view.variable, low), high: amount(view.variable, high)}))}</p>
        </figure>`;
    }

    function controls(data, view) {
      const variable = data.variables.find(item => item.id === view.variable);
      const available = new Set(data.available || []);
      return `<div class="reality-controls">
          <div class="reality-switch" role="group" aria-label="${escapeHtml(t('Season'))}">
            ${PERIODS.map(period => `<button type="button" data-reality-period="${period}" aria-pressed="${period === view.period}">${escapeHtml(periodLabel(period))}</button>`).join('')}
          </div>
          <label class="reality-field"><span>${escapeHtml(t('Compare'))}</span>
            <select data-reality-variable>
              ${data.variables.map(item => `<option value="${item.id}" ${item.id === view.variable ? 'selected' : ''} ${available.has(item.id) ? '' : 'disabled'}>${escapeHtml(variableLabel(item.id))}</option>`).join('')}
            </select>
          </label>
          <div class="reality-switch" role="group" aria-label="${escapeHtml(t('Ground'))}">
            ${(variable?.surfaces || []).map(surface => `<button type="button" data-reality-surface="${surface}" aria-pressed="${surface === view.surface}">${escapeHtml(surfaceLabel(surface))}</button>`).join('')}
          </div>
        </div>`;
    }

    function credit(data) {
      return `<p class="reality-note">${escapeHtml(t('Bands of {band}°; the coast is land within {coast} km of the sea. Seasons are northern; each hemisphere’s own season is named in the findings.', {
        band: localeNumber(Number(data.band_deg || 2.5), {maximumFractionDigits: 1}),
        coast: localeNumber(Number(data.coast_km || 250), {maximumFractionDigits: 0})}))}</p>
        <p class="reality-credit">${escapeHtml(t('Earth: {credit}', {credit: data.credit || ''}))}</p>`;
    }

    /* The whole fold body for one answer and one view. */
    function markup(data, view) {
      if (!data) return `<p class="reality-loading">${escapeHtml(t('Reading the seasons beside Earth…'))}</p>`;
      if (data.error) return `<p class="reality-loading">${escapeHtml(t('The reality check could not be read: {reason}', {reason: data.error}))}</p>`;
      const intro = `<p class="reality-intro">${escapeHtml(t('Each figure is this world less Earth at the same latitudes and over the same ground. A fantasy world is free to differ; nothing here counts against it.'))}</p>`;
      if (!data.comparable) {
        return `<div class="reality-not-comparable" role="note">
            <strong>${escapeHtml(t('Not comparable with Earth'))}</strong>
            <ul>${(data.reasons || []).map(row => `<li>${escapeHtml(reason(row))}</li>`).join('')}</ul>
          </div>`;
      }
      const found = data.headlines?.[view.period] || [];
      const headlines = found.length
        ? `<ul class="reality-headlines">${found.map(headline).join('')}</ul>`
        : `<p class="reality-quiet">${escapeHtml(t('No difference from Earth in this season reaches the size worth a note.'))}</p>`;
      return `${intro}${controls(data, view)}
        <h4 class="reality-heading">${escapeHtml(t('Largest differences'))}</h4>
        ${headlines}
        ${table(data, view)}
        ${chart(data, view)}
        ${credit(data)}`;
    }

    function defaultView(data) {
      const variable = (data?.available || []).includes('temperature') ? 'temperature'
        : (data?.available || [])[0] || 'temperature';
      return {period: 'midsummer', variable, surface: 'inland'};
    }

    function settle(data, view) {
      const variable = data?.variables?.find(item => item.id === view.variable);
      if (variable && !variable.surfaces.includes(view.surface)) view.surface = variable.surfaces[0];
      return view;
    }

    /* The answers already read, by world and revision, and each one's view. */
    const kept = new Map();

    /* Wire the fold the dashboard just drew: read when it opens, redraw on
       its own controls, and fill it from what is kept when it is redrawn. */
    function attach(panel, {worldId, revision = '', request} = {}) {
      const fold = panel?.querySelector?.('[data-reality-check]');
      if (!fold || !worldId) return;
      const body = fold.querySelector('[data-reality-body]');
      const key = `${worldId}:${revision || ''}`;
      const draw = () => {
        const entry = kept.get(key);
        body.innerHTML = markup(entry?.data || null, entry?.view || {});
      };
      const load = async () => {
        if (kept.has(key) || !request) { draw(); return; }
        kept.set(key, {data: null, view: {}});
        draw();
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/reality-check`);
          const data = await response.json();
          kept.set(key, response.ok ? {data, view: settle(data, defaultView(data))}
            : {data: {error: data?.error || String(response.status)}, view: {}});
        } catch (error) {
          kept.delete(key);
          body.innerHTML = markup({error: error.message}, {});
          return;
        }
        if (fold.isConnected) draw();
      };
      fold.addEventListener('toggle', () => { if (fold.open) load(); });
      body.addEventListener('click', event => {
        const entry = kept.get(key);
        const button = event.target.closest?.('button[data-reality-period], button[data-reality-surface]');
        if (!entry?.data || !button) return;
        if (button.dataset.realityPeriod) entry.view.period = button.dataset.realityPeriod;
        if (button.dataset.realitySurface) entry.view.surface = button.dataset.realitySurface;
        draw();
        // The redraw replaced the button; keep the keyboard where it was.
        body.querySelector(button.dataset.realityPeriod
          ? `button[data-reality-period="${entry.view.period}"]`
          : `button[data-reality-surface="${entry.view.surface}"]`)?.focus();
      });
      body.addEventListener('change', event => {
        const entry = kept.get(key);
        if (!entry?.data || !event.target.matches?.('select[data-reality-variable]')) return;
        entry.view.variable = event.target.value;
        settle(entry.data, entry.view);
        draw();
        body.querySelector('select[data-reality-variable]')?.focus();
      });
      if (fold.open) load();
      else if (kept.get(key)?.data) draw();
    }

    function fold(open = false) {
      return `<details class="health-more reality-check-fold" data-health-section="reality" data-reality-check ${open ? 'open' : ''}>
          <summary>${escapeHtml(t('Reality check by season'))}</summary>
          <div class="reality-check" data-reality-body></div>
        </details>`;
    }

    return {fold, attach, markup, change, reason, amount, defaultView};
  }));

/* A place's climate chart and almanac (world/climograph.py,
   world/place_almanac.py), opened from the cell inspector's Climate group and
   a settlement's dossier. The dialog is built here on first use; nothing it
   shows is saved. */
(function attachAtlasPlaceClimate(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlaceClimate = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function placeClimateModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  const language = () => globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  const VIEWS = Object.freeze({ chart: 'Climate chart', almanac: 'Almanac' });
  const FILES = Object.freeze({
    chart: [['svg', 'SVG'], ['png', 'PNG'], ['pdf', 'PDF'], ['csv', 'CSV table']],
    almanac: [['csv', 'CSV table'], ['png', 'PNG'], ['svg', 'SVG'], ['pdf', 'PDF']],
  });

  let host = null;
  let current = null;
  let version = 0;

  function query(place, extra = {}) {
    const values = {
      lat: place.lat, lon: place.lon,
      ...(place.name ? { name: place.name } : {}),
      ...(place.ringId ? { ring: place.ringId } : {}),
      ...extra,
    };
    return Object.entries(values).map(([key, value]) => `${key}=${encodeURIComponent(value)}`).join('&');
  }

  function climographUrl(place, extra) {
    return `/api/worlds/${encodeURIComponent(place.worldId)}/climograph?${query(place, extra)}`;
  }

  function almanacUrl(place, extra) {
    return `/api/worlds/${encodeURIComponent(place.worldId)}/almanac?${query(place, extra)}`;
  }

  function fileUrl(place, view, format) {
    const units = place.units === 'imperial' ? 'imperial' : 'metric';
    const extra = { format, lang: language(), ...(view === 'chart' ? { units } : {}) };
    const base = `/api/worlds/${encodeURIComponent(place.worldId)}/${view === 'chart' ? 'climograph' : 'almanac'}/file`;
    return `${base}?${query(place, extra)}`;
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'place-climate';
    host.className = 'place-climate';
    host.setAttribute('aria-labelledby', 'place-climate-title');
    host.innerHTML = `<div class="modal-head place-climate-head"><div><span class="eyebrow" data-i18n="Climate">${escape(t('Climate'))}</span>
      <h2 id="place-climate-title"></h2></div>
      <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close climate and almanac'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <div class="place-climate-tabs" role="tablist">${Object.entries(VIEWS).map(([key, label]) =>
        `<button type="button" role="tab" class="btn btn-ghost btn-sm" data-place-climate-view="${key}" data-i18n="${escape(label)}">${escape(t(label))}</button>`).join('')}</div>
      <div class="modal-body place-climate-body" id="place-climate-body" tabindex="-1"></div>
      <div class="modal-foot place-climate-foot"><span data-i18n="Download">${escape(t('Download'))}</span><span id="place-climate-files"></span>
      <p id="place-climate-status" role="status" aria-live="polite"></p></div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => host.close());
    host.addEventListener('click', event => {
      const tab = event.target.closest?.('[data-place-climate-view]');
      if (tab && current) { show(tab.dataset.placeClimateView); return; }
      const file = event.target.closest?.('[data-place-climate-file]');
      if (file && current) download(file.dataset.placeClimateFile);
    });
    return host;
  }

  function status(text) {
    const el = host?.querySelector('#place-climate-status');
    if (el) el.textContent = text;
  }

  function number(value, digits = 1) {
    return value == null ? '—' : decimalText(unsignedZero(Number(value).toFixed(digits)));
  }

  function temperature(value) {
    return Units.format('temperature-c', value, { system: current.units, fixed: true });
  }

  function rain(value) {
    const digits = current.units === 'imperial' ? 2 : 0;
    return Units.format('precipitation-mm', value, { system: current.units, digits, fixed: true });
  }

  /* The climate box: a row per measure, a column per month and the year. */
  function climateBox(chart) {
    const months = chart.months;
    const head = months.map(m => `<th scope="col">${escape(m.label)}</th>`).join('');
    const row = (label, values, yearValue) => `<tr><th scope="row">${escape(t(label))}</th>${values.map(v => `<td>${escape(v)}</td>`).join('')}<td>${escape(yearValue)}</td></tr>`;
    const year = chart.year;
    return `<div class="place-climate-box" tabindex="0" role="region" aria-label="${escape(t('Climate box'))}"><table>
      <thead><tr><th scope="col">${escape(t('Month'))}</th>${head}<th scope="col">${escape(t('Year'))}</th></tr></thead><tbody>
      ${row('Warmest day', months.map(m => temperature(m.warmest_day_c)), temperature(year.hottest_day_c))}
      ${row('Mean daily high', months.map(m => temperature(m.high_c)), '')}
      ${row('Mean', months.map(m => temperature(m.temperature_c)), temperature(year.temperature_c))}
      ${row('Mean daily low', months.map(m => temperature(m.low_c)), '')}
      ${row('Coldest night', months.map(m => temperature(m.coldest_night_c)), temperature(year.coldest_night_c))}
      ${row('Rain and snow', months.map(m => rain(m.rain_mm)), rain(year.rain_mm))}
      ${row('Falls as snow', months.map(m => `${Math.round(m.snow_share * 100)}%`), '')}
      ${row('Dry month', months.map(m => (m.dry ? t('dry') : '')), String(year.dry_months))}
      </tbody></table></div>`;
  }

  function renderChart(chart) {
    if (!chart.available) {
      return `<p class="cell-grid-note">${escape(sayAll(chart).note || t('No climate chart for this place.'))}</p>`;
    }
    const said = sayAll(chart);
    const koppen = chart.koppen;
    return `<figure class="place-climate-figure"><img alt="${escape(t('Climate chart of {place}', { place: chart.place.name }))}" src="${escape(fileUrl(current, 'chart', 'svg'))}"></figure>
      ${koppen ? `<p><strong>${escape(koppen.code)} · ${escape(koppen.name)}</strong> ${escape(koppen.why || '')}</p>` : ''}
      ${climateBox(chart)}
      <p class="cell-grid-note">${escape(said.note)}</p>`;
  }

  function renderAlmanac(book) {
    const said = sayAll(book);
    /* Under a flat world's twin suns the second rises and sets about
       local midnight (world/flat_almanac.py). */
    const twin = book.rows.some(r => r.second_sun);
    const second = r => {
      const sun = r.second_sun;
      if (!sun) return '—';
      if (sun.always_up) return t('Sun never sets');
      return sun.sunrise ? `${sun.sunrise}–${sun.sunset}` : t('Sun never rises');
    };
    /* Under rings, the hours the sun is behind them here
       (world/planetary_system.py shadow_hours). */
    const ringed = book.rows.some(r => r.ring_shadow);
    const shadow = r => (r.ring_shadow ? r.ring_shadow.spans.map(([a, b]) => `${a}–${b}`).join(', ') : '—');
    /* On a doughnut planet, the hours the sun is up but hidden behind the
       far side of the ring (world/torus_world.py day_at). */
    const doughnut = !ringed && book.rows.some(r => r.shadow_hours != null);
    const hidden = r => (r.shadow_hours != null ? t('{hours} h', { hours: number(r.shadow_hours) }) : '—');
    const rows = book.rows.map(r => `<tr><th scope="row">${escape(r.label)}</th><td>${escape(number(r.first_day, 0))}</td>
      <td>${escape(r.sunrise || (r.polar === 'day' ? t('Sun never sets') : r.polar === 'night' ? t('Sun never rises') : '—'))}</td>
      <td>${escape(r.sunset || '—')}</td><td>${escape(number(r.daylight_hours))}</td><td>${escape(number(r.noon_altitude_deg))}°</td>${twin ? `<td>${escape(second(r))}</td>` : ''}${ringed ? `<td>${escape(shadow(r))}</td>` : ''}${doughnut ? `<td>${escape(hidden(r))}</td>` : ''}</tr>`).join('');
    const events = [
      ...said.seasons.map(e => ({ day: e.day, label: e.label, when: '' })),
      ...said.moon.filter(e => e.phase === 'new' || e.phase === 'full').map(e => ({ day: e.day, label: e.label, when: '' })),
      ...(said.eclipses?.events || []).map(e => ({ day: e.day, label: e.label, when: e.local_time || '' })),
      // The sibling planets' conjunctions, oppositions and loops (world/planetary_system.py).
      ...(said.sky_events || []).map(e => ({ day: e.day, label: e.label, when: '' })),
    ].sort((a, b) => a.day - b.day);
    const tides = said.tides;
    const ringSys = book.ring_system || null;
    const paired = book.planet_ring || null;
    const modeLabels = {
      orbit: t('Orbiting habitat'),
      inside: t('Inner surface · spin gravity'),
      outside: t('Outer highway · planet gravity'),
    };
    const pairedHtml = paired ? `<div class="place-climate-system">
      <h3>${escape(t('Planet + ring sky'))}</h3>
      <p>${escape(paired.body === 'planet'
        ? t('{ring} ({mode}) · peak shadow {hours} h/day · ringshine {shine} W/m²', {
          ring: paired.ring_name || '',
          mode: modeLabels[paired.habitat_mode] || paired.habitat_mode || '',
          hours: number(paired.peak_shadow_hours || 0),
          shine: number(paired.local_ringshine_wm2 || 0),
        })
        : paired.habitat_mode === 'outside'
          ? t('{planet} below ({altitude} km altitude · {gravity} m/s² planet gravity · {day} h day)', {
            planet: paired.planet_name || '',
            altitude: number(paired.altitude_km || 0, 0),
            gravity: number(paired.floor_gravity_ms2 || 0),
            day: number(paired.ring_day_hours || 0),
          })
          : t('{planet} overhead ({angle}° across) · eclipse {low}–{high} h/cycle · planetshine {shine} W/m²', {
            planet: paired.planet_name || '',
            angle: number(paired.planet_angular_diameter_deg || 0),
            low: number(paired.eclipse_min_hours || 0),
            high: number(paired.eclipse_max_hours || 0),
            shine: number(paired.planetshine_wm2 || 0),
          }))}</p>
    </div>` : '';
    const ringSysHtml = ringSys ? `<div class="place-climate-system">
      <h3>${escape(t('Ring system cycle'))}</h3>
      <p>${escape(t('Syzygy every {days} days ({system} · {ring}).', {
        days: number(ringSys.syzygy_days, 0),
        system: ringSys.name || '',
        ring: ringSys.ring_name || '',
      }))}${ringSys.eclipse_casters?.length
        ? ` ${escape(t('Eclipse bands from {rings}.', { rings: ringSys.eclipse_casters.join(', ') }))}`
        : ''}</p>
    </div>` : '';
    return `<figure class="place-climate-figure"><img alt="${escape(t('Daylight through the year at {place}', { place: book.place.name }))}" src="${escape(fileUrl(current, 'almanac', 'svg'))}"></figure>
      ${pairedHtml}${ringSysHtml}
      <div class="place-climate-box" tabindex="0" role="region" aria-label="${escape(t('The sun through the year'))}"><table>
      <thead><tr><th scope="col">${escape(t('Month'))}</th><th scope="col">${escape(t('From day'))}</th><th scope="col">${escape(t('Sunrise'))}</th><th scope="col">${escape(t('Sunset'))}</th><th scope="col">${escape(t('Daylight hours'))}</th><th scope="col">${escape(t('Noon sun'))}</th>${twin ? `<th scope="col">${escape(t('Second sun'))}</th>` : ''}${ringed ? `<th scope="col">${escape(t('Behind the rings'))}</th>` : ''}${doughnut ? `<th scope="col">${escape(t('Behind the ring'))}</th>` : ''}</tr></thead>
      <tbody>${rows}</tbody></table></div>
      <h3>${escape(t('The year’s days'))}</h3>
      <ul class="place-climate-events">${events.map(e => `<li><span>${escape(t('Day {day}', { day: Math.floor(e.day) }))}</span> ${escape(e.label)}${e.when ? ` · ${escape(e.when)}` : ''}</li>`).join('')}</ul>
      ${said.eclipses?.note ? `<p class="cell-grid-note">${escape(said.eclipses.note)}</p>` : ''}
      ${tides ? `<h3>${escape(t('Tides'))}</h3><p>${escape(tides.spring_range_m != null
        ? t('Spring tides about {spring} m, neaps about {neap} m; high water every {hours} hours, {minutes} minutes later each day.',
          { spring: tides.spring_range_m, neap: tides.neap_range_m ?? '—', hours: tides.high_water_every_hours, minutes: tides.later_each_day_minutes })
        : t('High water every {hours} hours, {minutes} minutes later each day.',
          { hours: tides.high_water_every_hours, minutes: tides.later_each_day_minutes }))}</p>
        <p class="cell-grid-note">${escape(tides.note)}</p>` : ''}
      ${skyHtml(said.sky)}
      <p class="cell-grid-note">${escape(said.note)}</p>`;
  }

  /* The constellations up at midnight here in each season (world/sky_lore.py
     tonight); the ones riding highest that season are marked. */
  function skyHtml(seasons) {
    if (!(seasons || []).some(row => row.constellations?.length)) return '';
    const rows = seasons.map(row => `<li><span>${escape(t('{season}, around day {day}', { season: String(row.label || '').replace(/^./, c => c.toLocaleUpperCase()), day: Math.floor(row.day) }))}</span>
      ${row.constellations.length ? escape(row.constellations.map(item => (item.high ? t('{name} (high)', { name: item.name }) : item.name)).join(', '))
        : escape(t('No constellation is up at midnight.'))}</li>`).join('');
    return `<h3>${escape(t('Constellations up at midnight'))}</h3><ul class="place-climate-events">${rows}</ul>`;
  }

  async function show(view) {
    if (!current) return;
    current.view = view in VIEWS ? view : 'chart';
    for (const tab of host.querySelectorAll('[data-place-climate-view]')) {
      tab.setAttribute('aria-selected', String(tab.dataset.placeClimateView === current.view));
    }
    host.querySelector('#place-climate-files').innerHTML = FILES[current.view].map(([format, label]) =>
      `<button type="button" class="btn btn-ghost btn-sm" data-place-climate-file="${format}" data-i18n="${escape(label)}">${escape(t(label))}</button>`).join('');
    const body = host.querySelector('#place-climate-body');
    body.innerHTML = `<p class="cell-loading">${escape(t('Reading this place’s year…'))}</p>`;
    const mine = ++version;
    const place = current;
    try {
      const response = await place.fetch(place.view === 'chart' ? climographUrl(place) : almanacUrl(place));
      const data = await response.json();
      if (mine !== version) return;
      if (!response.ok) throw new Error(globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.error, data.error) || data.error || t('Could not read this place’s year'));
      body.innerHTML = place.view === 'chart' ? renderChart(data) : renderAlmanac(data);
      // A chart the world cannot draw has no file to download either.
      host.classList.toggle('is-unavailable', data.available === false);
      // A place on a disc is where it lies from the hub, not its hidden
      // globe's degrees.
      const hub = data.place?.disc;
      if (hub && !place.name) {
        const where = t('{distance} from the hub, bearing {bearing}°', {
          distance: Units.format('distance-km', hub.distance_km, { system: place.units }), bearing: decimalText(Math.round(Number(hub.bearing_deg) || 0)) });
        // A two-sided disc says which face the place is on.
        const face = hub.face === 'back' ? t('The back') : hub.face === 'front' ? t('The front') : '';
        host.querySelector('#place-climate-title').textContent = face ? `${where} · ${face}` : where;
      }
      status('');
    } catch (error) {
      if (mine !== version) return;
      host.classList.add('is-unavailable');
      body.innerHTML = `<p class="cell-error">${escape(error.message)}</p>`;
    }
  }

  async function download(format) {
    const place = current;
    await globalThis.AtlasHelpers?.warnUndrawableScripts?.(place.worldId, { name: place.name || '' }, place.fetch, host?.ownerDocument);
    status(t('Preparing the download…'));
    try {
      const response = await place.fetch(fileUrl(place, place.view, format));
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(globalThis.AtlasInterfaceLanguage?.say?.(body.i18n?.error, body.error) || body.error || t('The download could not be made'));
      }
      const Helpers = globalThis.AtlasHelpers;
      const stem = `${place.name || `${decimalText(unsignedZero(place.lat.toFixed(2)))} ${decimalText(unsignedZero(place.lon.toFixed(2)))}`} — ${t(VIEWS[place.view])}`;
      Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(stem)}.${format}`, { document: host.ownerDocument });
      status(t('Downloaded.'));
    } catch (error) {
      status(error.message);
    }
  }

  /* Opens the dialog on a place: { document, fetch, worldId, lat, lon,
     name?, units?, view? }. */
  function open(options = {}) {
    const doc = options.document || globalThis.document;
    if (!doc || !options.worldId) return null;
    build(doc);
    current = {
      worldId: options.worldId, lat: Number(options.lat), lon: Number(options.lon),
      name: options.name || '', ringId: options.ringId || '', units: options.units || Units.current(),
      fetch: options.fetch || ((...args) => globalThis.fetch(...args)), view: 'chart',
    };
    const title = current.name || `${decimalText(Math.abs(current.lat).toFixed(2))}°${current.lat >= 0 ? 'N' : 'S'} · ${decimalText(Math.abs(current.lon).toFixed(2))}°${current.lon >= 0 ? 'E' : 'W'}`;
    host.querySelector('#place-climate-title').textContent = title;
    if (!host.open) host.showModal?.();
    show(options.view || 'chart');
    return host;
  }

  function close() {
    version++;
    if (host?.open) host.close();
  }

  return { open, close, fileUrl, climographUrl, almanacUrl };
}));

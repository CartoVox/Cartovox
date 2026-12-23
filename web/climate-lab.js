/* CartoVox seasonal climate inspection and comparison controller. */
(function attachAtlasClimateLab(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasClimateLab = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function climateLabModule() {
    'use strict';
    const Units = typeof module !== 'undefined' && module.exports
      ? require('./units.js') : globalThis.AtlasUnits;
    // A figure as the reader's language writes it (web/formatting.js): an
    // English interface keeps the device's own, as toLocaleString() wrote it.
    const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    // The Climate panel (whole-planet rain and warmth) shares this
    // controller's requests, confirmation and build window.
    const Adjust = typeof module !== 'undefined' && module.exports
      ? require('./climate-adjust.js') : globalThis.AtlasClimateAdjust;
    // This world's rules and its own biomes (web/custom-biomes.js), in the
    // Lab's drawer with its requests, confirmation and build window.
    const Biomes = typeof module !== 'undefined' && module.exports
      ? require('./custom-biomes.js') : globalThis.AtlasCustomBiomes;
    // Another tilt, day, star or orbit previewed on this world's ground
    // (web/planet-whatif.js), rebuilt through this controller's apply.
    const Whatif = typeof module !== 'undefined' && module.exports
      ? require('./planet-whatif.js') : globalThis.AtlasPlanetWhatif;

    // Global temperature leads: it is what an author looking to make the
    // planet warmer or colder asks for. It is a change in degrees from the
    // world as built (world/climate_lab.TEMPERATURE_CHANGE), so it replaces
    // the greenhouse warming it is applied through. Every other parameter
    // takes a new value, and its field starts from the world's own.
    const TEMPERATURE = 'global_temperature_change_c';
    const PARAMETERS = Object.freeze([
      Object.freeze([TEMPERATURE, 'Global temperature change']),
      Object.freeze(['axial_tilt_deg', 'Axial tilt']),
      Object.freeze(['day_length_hours', 'Day length']),
      Object.freeze(['year_length_days', 'Year length']),
      Object.freeze(['surface_pressure_bar', 'Surface pressure']),
      Object.freeze(['stellar_irradiance_wm2', 'Stellar flux']),
      Object.freeze(['orbital_eccentricity', 'Orbital eccentricity']),
    ]);

    // A flat world's climate reads its own sun and spin, not a globe's tilt,
    // day or orbit (world/flat_lab.py): its comparison offers these.
    const FLAT_PARAMETERS = Object.freeze([
      Object.freeze([TEMPERATURE, 'Global temperature change']),
      Object.freeze(['stellar_irradiance_wm2', 'Stellar flux']),
      Object.freeze(['year_length_days', 'Year length']),
      Object.freeze(['flat_sun_height_km', 'Sun height']),
      Object.freeze(['flat_sun_reach', 'Sunlight reach']),
      Object.freeze(['flat_season_swing', 'Season swing']),
      Object.freeze(['flat_wind_turn_deg', 'Wind turn']),
      Object.freeze(['flat_spin_gradient', 'Spin gradient']),
    ]);

    // How a world's value is written beside its field (world/climate_lab.UNITS).
    const UNITS = Object.freeze({
      axial_tilt_deg: '°', day_length_hours: ' h', year_length_days: ' days', surface_pressure_bar: ' bar',
      stellar_irradiance_wm2: ' W/m²', orbital_eccentricity: '',
      flat_sun_height_km: ' km', flat_sun_reach: '', flat_season_swing: '', flat_wind_turn_deg: '°',
      flat_spin_gradient: '',
    });

    // Earth's own value of each parameter, the yardstick every worldbuilding
    // guide teaches with, and one plain sentence of what the parameter does
    // to a climate. Round reference figures: Earth's obliquity, sidereal-ish
    // day, sea-level pressure, total solar irradiance (about 1361 W/m²) and
    // orbital eccentricity.
    const EARTH = Object.freeze({
      axial_tilt_deg: 23.4, day_length_hours: 24, year_length_days: 365.25, surface_pressure_bar: 1,
      stellar_irradiance_wm2: 1361, orbital_eccentricity: 0.017,
    });
    const MEANING = Object.freeze({
      [TEMPERATURE]: 'Warms or cools every place by about this much before the winds, rain and ice settle again.',
      axial_tilt_deg: 'How strong the seasons are: more tilt gives hotter summers and colder winters; past about 54° the poles take more sun in a year than the equator.',
      day_length_hours: 'How fast the planet spins: a shorter day narrows the wind belts and storm tracks, a longer one widens them.',
      year_length_days: 'How long the year is: a longer year gives each season longer to bite, so summers run hotter and winters colder, most of all far from the sea.',
      surface_pressure_bar: 'How thick the air is: thicker air carries more heat, so poles and equator, summer and winter grow more alike.',
      stellar_irradiance_wm2: 'How much sunlight reaches the planet: more is warmer everywhere, less is colder.',
      orbital_eccentricity: 'How oval the orbit is: a more oval orbit makes the half of the year near the star warmer than the other.',
      flat_sun_height_km: 'How high the sun rides over the sheet: lower makes the ground beneath its path much warmer than the rest.',
      flat_sun_reach: 'How far its light falls, as a share of half the sheet’s diagonal: shorter brings longer nights and colder edges.',
      flat_season_swing: 'How far the sun’s path moves in and out over the year: higher makes stronger seasons.',
      flat_wind_turn_deg: 'How far the winds are turned from the pressure gradient: the world’s spin, which also turns its currents and storms.',
      flat_spin_gradient: 'How much the spin strengthens toward the top of the sheet: higher crowds the strongest currents against the western shores.',
    });
    //: Earth's mean surface temperature, the yardstick for the result.
    const EARTH_MEAN_C = 15;

    const trackWork = (task, options) => Helpers.trackWork(task, options);
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    // A rebuild-across-generators notice (world/build_stamp.py), said from
    // the messages saved beside its English.
    // The change's name ("Climate: global rainfall +10%"), said from the
    // message the server sent beside it.
    const changeName = data => globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.label, data.label) ?? data.label;
    const generatorLine = notice => {
      const said = globalThis.AtlasInterfaceLanguage?.sayAll?.(notice) ?? notice;
      return `${said.title}. ${said.detail || ''}`;
    };
    // The notes the server wrote, in the reader's language.
    const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;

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
      const climate = { raw: null, frames: null, compared: null, settings: null };
      const ownedListeners = [];
      let initialized = false;
      let seasonsVersion = 0;
      let comparisonVersion = 0;
      let reviewVersion = 0;
      let applyVersion = 0;
      const adjust = Adjust?.create?.({ ...context, onPending: () => syncPending() }) || null;
      const rules = Biomes?.createWorldRules?.({ ...context, onPending: () => syncPending() }) || null;
      const whatif = Whatif?.create?.(context) || null;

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
        if (!readout.textContent) readout.textContent = t('Reading the year…');
        try {
          // The readout keeps the previous layer's words while the next one
          // is read, so it dims rather than going blank.
          const { response, raw, data } = await trackWork(async () => {
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/climate-seasons`
              + `?layer=${encodeURIComponent(layer)}`);
            const raw = await answer.json();
            return { response: answer, raw, data: sayAll(raw) };
          }, { region: readout, notice: { title: t('Still reading the year'),
            detail: t('The seasonal frames are being sampled from this world.') } });
          if (!response.ok) throw new Error(data.error || t('could not read the year'));
          if (!currentWorld(version, seasonsVersion, worldId)) return;
          climate.raw = raw;
          climate.frames = data;
          const known = Boolean(climate.settings);
          climate.settings = data.settings && typeof data.settings === 'object' ? data.settings : null;
          // The field starts from the world's value once it is known; a value
          // the author has already typed stays theirs.
          syncValueHint({ prefill: !known });
          fillLayerOptions(layer);
          if (!data.available) {
            readout.textContent = data.note;
            renderResolution(data);
            if (slider) slider.disabled = true;
            return;
          }
          if (slider) {
            slider.max = String(Math.max(0, (data.frames || []).length - 1));
            if (data.seasonless) slider.value = '0';
            slider.disabled = Boolean(data.seasonless);
          }
          renderSeason();
        } catch (error) {
          if (currentWorld(version, seasonsVersion, worldId)) {
            climate.raw = null;
            climate.frames = null;
            renderResolution(null);
            const slider = doc.getElementById?.('climate-lab-season');
            if (slider) slider.disabled = true;
            readout.textContent = error.message;
          }
        }
      }

      /* The layer menu is built from the answer, so it is rebuilt when the
         answer is read again or the language changes: its options never
         keep the words they were opened in. */
      function fillLayerOptions(layer = '') {
        const select = doc.getElementById?.('climate-lab-layer');
        const data = climate.frames;
        if (!select || !Array.isArray(data?.layers) || !data.layers.length) return;
        const kept = layer || select.value || data.layer || 'temperature';
        select.innerHTML = data.layers.map(row =>
          `<option value="${escapeHtml(row.id)}">${escapeHtml(t(row.label))}</option>`
        ).join('');
        select.value = data.layers.some(row => row.id === kept) ? kept : (data.layer || 'temperature');
      }

      /* The reading's one plain line, and the technical note behind the (i):
         the long grid and sampling detail is for the curious, not the line. */
      function renderResolution(data = climate.frames) {
        const summary = doc.getElementById?.('climate-season-summary');
        const help = doc.getElementById?.('climate-lab-resolution-help');
        const frame = data?.evidence?.frame_grid_shape;
        const native = data?.evidence?.simulation_grid_shape;
        if (summary) {
          const height = Array.isArray(frame) ? Number(frame[0]) : 0;
          const width = Array.isArray(frame) ? Number(frame[1]) : 0;
          if (!data?.available || !width || !height) summary.textContent = '';
          else {
            const nativeH = Array.isArray(native) ? Number(native[0]) : 0;
            const nativeW = Array.isArray(native) ? Number(native[1]) : 0;
            const key = data.seasonless ? 'The sun keeps the same path all year, so there are no seasons.'
              : data.region ? 'Four seasons across the region.'
              : data.disc ? 'Four seasons across the disc.'
              : nativeW === width * 2 && nativeH === height * 2
                ? 'Four seasons at half the map’s detail ({width} × {height} cells).'
                : nativeW === width && nativeH === height
                  ? 'Four seasons at the map’s detail ({width} × {height} cells).'
                  : 'Four seasons at a separate saved detail ({width} × {height} cells).';
            summary.textContent = t(key, { width, height });
          }
        }
        if (help) help.textContent = data?.resolution_note || '';
      }

      function renderSeason() {
        const readout = doc.getElementById?.('climate-lab-season-readout');
        const slider = doc.getElementById?.('climate-lab-season');
        const data = climate.frames;
        if (!readout || !data?.available) return;
        const frame = (data.frames || [])[Number(slider?.value || 0)];
        if (!frame) return;
        // A season's name leads its line, so it starts with a capital.
        const season = data.seasonless ? t('All year') : t(String(frame.season || ''));
        readout.innerHTML = `<strong>${escapeHtml(season.charAt(0).toUpperCase() + season.slice(1))}</strong> — `
          + escapeHtml(t('{low} to {high}, {where} {mean}.', {
            low: displayMetricUnit(frame.min, data.unit, 1),
            high: displayMetricUnit(frame.max, data.unit, 1),
            where: data.region ? t('mean over the region') : data.disc ? t('mean over the disc') : data.flat ? t('mean over this world') : t('global mean'),
            mean: displayMetricUnit(frame.mean, data.unit, 1) }));
        renderResolution(data);
      }

      function comparisonMaps(row) {
        const maps = row.maps;
        const unavailable = note => `<p class="side-note climate-comparison-unavailable">${escapeHtml(note)}</p>`;
        if (!maps) return '';
        if (!maps.available) return unavailable(maps.note || t('Map previews are unavailable for this comparison.'));
        const validScale = scale => scale && Number.isFinite(scale.min)
          && Number.isFinite(scale.max) && scale.max >= scale.min
          && Array.isArray(scale.colours) && scale.colours.length === 3
          && scale.colours.every(colour => /^#[a-f0-9]{6}$/i.test(colour));
        if (![maps.before_png, maps.after_png, maps.difference_png].every(
          url => typeof url === 'string' && /^data:image\/png;base64,[a-z0-9+/]+=*$/i.test(url))
          || !validScale(maps.scale) || !validScale(maps.difference_scale)
          || !Number.isInteger(maps.width) || maps.width < 1
          || !Number.isInteger(maps.height) || maps.height < 1) {
          return unavailable(t('Map previews could not be read. Compare again; the summary remains available.'));
        }
        const label = t(row.label || 'Climate');
        const unit = maps.unit || row.unit || '';
        const value = number => `${deviceNumber(Number(number), {maximumFractionDigits: 1, signDisplay: 'negative'})} ${unit}`;
        const legend = (scale, difference = false) => `<div class="climate-comparison-legend">
          <span class="climate-comparison-ramp" aria-hidden="true" style="background:linear-gradient(to right,${scale.colours.join(',')})"></span>
          <div><span>${escapeHtml(value(scale.min))}</span>${difference ? `<span>${escapeHtml(value(0))}</span>` : ''}<span>${escapeHtml(value(scale.max))}</span></div>
        </div>`;
        return `<details class="climate-comparison-maps"${row.field === 'temp_annual' ? ' open' : ''}>
          <summary>${escapeHtml(t('{label} maps', { label }))}</summary>
          <p class="side-note">${escapeHtml(t('Current and scenario share this scale ({unit}):', { unit }))}</p>
          ${legend(maps.scale)}
          <div class="climate-comparison-pair">${[
            [t('Current'), maps.before_png, 'current'], [t('Scenario'), maps.after_png, 'scenario'],
          ].map(([name, url, which]) => `<figure><figcaption>${escapeHtml(name)}</figcaption><img src="${escapeHtml(url)}" width="${maps.width}" height="${maps.height}" alt="${escapeHtml(which === 'current' ? t('{label}: current, full globe', { label }) : t('{label}: scenario, full globe', { label }))}"></figure>`).join('')}</div>
          <figure class="climate-comparison-difference"><figcaption>${escapeHtml(t('Difference · scenario − current'))}</figcaption>
            <img src="${escapeHtml(maps.difference_png)}" width="${maps.width}" height="${maps.height}" alt="${escapeHtml(t('{label}: scenario minus current, full globe', { label }))}">
            ${legend(maps.difference_scale, true)}</figure>
          <p class="side-note">${escapeHtml(maps.note || '')}${worldDisc() ? '' : ` ${escapeHtml(t('Comparison grid: {width} × {height}; current is recalculated at this resolution.', { width: maps.width, height: maps.height }))}`}</p>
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
          host.innerHTML = `<p class="side-note">${escapeHtml(t('Pick a parameter and a value.'))}</p>`;
          return;
        }
        if (parameter !== TEMPERATURE && worldValue(parameter) === Number(raw)) {
          host.innerHTML = `<p class="side-note">${escapeHtml(t('That is this world’s value now.'))}</p>`;
          return;
        }
        const version = ++comparisonVersion;
        forgetComparison();
        host.innerHTML = `<p class="side-note">${escapeHtml(t('Solving the climate twice, as it is and with your change, on a coarser grid. This takes a few seconds…'))}</p>`;
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/climate-compare`,
              { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ changes: { [parameter]: Number(raw) } }) });
            return { response: answer, data: sayAll(await answer.json()) };
          }, { control: doc.getElementById?.('btn-climate-compare'), working: t('Comparing…'),
            notice: { title: t('Still comparing climates'),
              detail: t('Both climates are solved over the whole world before the difference shows.') } });
          if (!response.ok) throw new Error(data.error || t('could not compare'));
          if (!currentWorld(version, comparisonVersion, worldId)) return;
          const changed = Object.values(data.changed || {})[0];
          host.innerHTML = `<p class="side-note">${escapeHtml(changeText(parameter, changed))}</p>`
            + (data.comparisons || []).map(row => `
              <div class="cell-reading"><span>${escapeHtml(t(row.label))}</span>
                <strong>${escapeHtml(comparedValue(row.before_mean, row.unit))} → ${escapeHtml(comparedValue(row.after_mean, row.unit))}</strong>
              </div>${comparisonMaps(row)}`).join('')
            + comparisonReading(data.comparisons || [], parameter)
            + (!(data.comparisons || []).some(row => row.maps)
              ? `<p class="side-note climate-comparison-unavailable">${escapeHtml(t('This comparison has summary values only. Compare again with a version that provides map previews.'))}</p>` : '')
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

      /* A compared mean as an author reads it: an ice cover as a share of
         the globe, a temperature and a rainfall to one decimal. */
      function comparedValue(value, unit) {
        if (unit === 'share') {
          return t('{percent}% of the globe', {
            percent: deviceNumber((Number(value) * 100), { maximumFractionDigits: 1, signDisplay: 'negative' }) });
        }
        return displayMetricUnit(value, unit, 1);
      }

      /* What the comparison means, in a sentence or two: the result set
         beside Earth's mean, and why the rain's total does not move. */
      function comparisonReading(rows, parameter = '') {
        const lines = [];
        const seasonal = ['axial_tilt_deg', 'year_length_days', 'orbital_eccentricity'].includes(parameter);
        const temperature = rows.find(row => row.field === 'temp_annual');
        if (temperature && Number.isFinite(temperature.after_mean)) {
          const gap = Number(temperature.after_mean) - EARTH_MEAN_C;
          lines.push(Math.abs(gap) < 1
            ? t('With this change the planet’s mean is close to Earth’s, about {earth}.', {
              earth: displayMetricUnit(EARTH_MEAN_C, 'C', 0) })
            : t(gap > 0 ? 'With this change the planet’s mean is {gap} warmer than Earth’s, about {earth}.'
              : 'With this change the planet’s mean is {gap} colder than Earth’s, about {earth}.', {
              gap: displayMetricUnit(Math.abs(gap), 'C', 1), earth: displayMetricUnit(EARTH_MEAN_C, 'C', 0) }));
        }
        if (seasonal && temperature && Math.abs(Number(temperature.mean_change) || 0) < 0.5) {
          lines.push(t('This setting mostly moves the seasons rather than the year’s average, so these yearly figures change little: its summers and winters are where the difference lies.'));
        }
        const rain = rows.find(row => row.field === 'precip_annual');
        if (rain && Math.abs(Number(rain.mean_change) || 0) < 0.5) {
          lines.push(t('The planet’s total rain is a setting of its own (the Climate panel’s rainfall): a change here moves the rain about without changing its total, so open the rainfall maps to see where it went.'));
        }
        return lines.length ? `<p class="side-note climate-comparison-reading" data-keep-note>${escapeHtml(lines.join(' '))}</p>` : '';
      }

      /* "Global temperature change with greenhouse warming", or
         "Axial tilt 24.5 → 30". */
      function changeText(parameter, changed) {
        if (parameter === 'global_temperature_change_c' && changed) {
          const step = Number(changed.change) || 0;
          return t('Global temperature {change} (greenhouse warming {from} → {to})', {
            change: Units.format('temperature-delta-c', step, { sign: true }),
            from: Units.number('temperature-delta-c', changed.from), to: Units.number('temperature-delta-c', changed.to) });
        }
        return `${t(changed?.label || parameter)} ${changed?.from} → ${changed?.to}`;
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
            ? t('Change in global temperature, {unit}', { unit: Units.unit('temperature-delta-c', 'metric') }) : t('New climate value'));
          if (prefill) input.value = value === null ? '' : String(value);
        }
        if (note) {
          const earth = EARTH[parameter];
          const written = number => `${deviceNumber(number, {
            maximumFractionDigits: 6, signDisplay: 'negative' })}${UNITS[parameter] ?? ''}`;
          const now = change
            ? t('A change from this world as built: +5 is warmer, −5 colder.')
            : value === null ? ''
              : earth === undefined ? t('Now {value}', { value: written(value) })
                : t('Now {value} · Earth {earth}', {
                  value: written(value),
                  earth: `${deviceNumber(earth, { maximumFractionDigits: 3 })}${UNITS[parameter] ?? ''}` });
          // One compact line for the world's value (and Earth's), then one
          // sentence on what the setting does.
          note.textContent = [
            now && !now.endsWith('.') ? `${now}.` : now,
            MEANING[parameter] ? t(MEANING[parameter]) : '',
          ].filter(Boolean).join(' ');
        }
      }

      function showApply(visible) {
        doc.getElementById?.('btn-climate-apply')?.classList.toggle('hidden', !visible);
      }

      /* What the place has waiting to be applied: the rain and warmth
         changes, and this world's rules when its fields are open. A
         compared setting is a preview with its own apply, not a change. */
      function climatePending() {
        // One choice of seasons is a strength and what it is held at.
        return Object.keys(adjust?.changes?.() || {})
          .filter((name, _at, names) => !name.endsWith('_km')
            && !(name === 'season_hold' && names.includes('season_strength'))).length;
      }
      function rulesPending() {
        return rules?.pending?.() || 0;
      }

      function syncPending() {
        const line = doc.getElementById?.('climate-pending-count');
        const apply = doc.getElementById?.('btn-climate-adjust-apply');
        const rulesApply = doc.getElementById?.('btn-world-rules-apply');
        const climate = climatePending();
        const ruleCount = rulesPending();
        const count = climate + ruleCount;
        if (line) {
          line.textContent = count === 0 ? t('Nothing to apply')
            : count === 1 ? t('1 change pending')
              : t('{count} changes pending', { count });
          if (line.dataset) line.dataset.count = String(count);
        }
        if (apply) apply.disabled = count === 0 || !state.activeWorldId;
        // Rules have their own rebuild. Offer it beside the primary only
        // when climate changes are waiting too; otherwise the primary
        // applies whichever kind is pending.
        if (rulesApply) rulesApply.hidden = !(climate && ruleCount);
      }

      /* The footer's one primary action: the pending climate changes (the
         rain and warmth sliders) or, when only those are waiting, the
         world's rules. */
      async function applyPending() {
        if (!state.activeWorldId) return;
        if (climatePending()) return adjust?.apply();
        if (rulesPending()) return rules?.apply();
      }

      /* A language switch says the reading, the two menus and the setting
         line again. The raw answer keeps the message sidecars, so the
         server's note and the layer names are said in the new language
         without asking the world again. */
      function onLanguage() {
        syncPending();
        if (!climate.raw) return;
        climate.frames = sayAll(climate.raw);
        fillLayerOptions();
        fillParameters(true);
        syncValueHint();
        renderSeason();
        renderResolution();
      }

      /* A different parameter or value is not what was compared. */
      function forgetComparison() {
        climate.compared = null;
        showApply(false);
      }

      function comparisonInputChanged() {
        // An outstanding solve belongs to the inputs that started it.
        comparisonVersion += 1;
        forgetComparison();
        const reading = doc.getElementById?.('climate-lab-compare');
        if (reading) reading.innerHTML = '';
        const status = doc.getElementById?.('climate-lab-apply-status');
        if (status) status.textContent = '';
      }

      // A reload can replace this world's saved climate without changing its
      // id. Invalidate in-flight readings as well as the visible old baseline.
      async function worldChanged(worldId) {
        await adjust?.worldChanged(worldId);
        rules?.worldChanged(worldId);
        whatif?.worldChanged(worldId);
        if (!initialized || worldId !== state.activeWorldId) return;
        seasonsVersion += 1;
        comparisonVersion += 1;
        reviewVersion += 1;
        applyVersion += 1;
        climate.raw = null;
        climate.frames = null;
        climate.settings = null;
        renderResolution(null);
        forgetComparison();
        fillParameters();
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
        syncPending();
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
          if (!currentWorld(version, applyVersion, worldId) || climate.compared !== compared) return;
          const description = [
            `${changeName(data)}.`,
            t('The whole world is simulated again with this setting. Places keep their names where they are still there, your edits are kept, and the world as it is now stays in its history as a restore point.'),
            // The rebuild's estimate, in the reader's language (its i18n sidecar).
            globalThis.AtlasInterfaceLanguage?.say?.(data.estimate?.i18n?.text, data.estimate?.text || '')
              ?? (data.estimate?.text || ''),
            data.generator?.title ? generatorLine(data.generator) : '',
          ].filter(Boolean).join(' ');
          if (!await requestConfirmation({
            eyebrow: t('Climate'),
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
          if (status) status.textContent = t('Rebuilding: {label}.', { label: changeName(result) });
          startJob(worldId, { kind: 'climate', startText: changeName(result),
            subtitle: t('Climate · whole rebuild'),
            doneText: t('{label}. A restore point is in this world’s history.', { label: changeName(result) }),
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
        host.textContent = t('Gathering the evidence…');
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/climate-review`,
              { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ locations: [], note: '' }) });
            return { response: answer, data: await answer.json() };
          }, { control: doc.getElementById?.('btn-climate-review'), working: t('Writing…'),
            notice: { title: t('Still writing the climate review'),
              detail: t('The checks and the fitted response are being gathered beside this world.') } });
          if (!response.ok) throw new Error(data.error || t('could not write the bundle'));
          if (!currentWorld(version, reviewVersion, worldId)) return;
          const checks = data.review?.plausibility?.checks?.length || 0;
          host.textContent = t('Written as {file} beside this world — {checks} checks and the fitted response. It stays on this machine.', {
            file: data.written, checks });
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

      /* The parameters this world's climate reads: a flat world's own sun
         and spin, else the globe's (the select keeps a choice both share). */
      function parameterRows() {
        return state.activeWorldData?.flat_world ? FLAT_PARAMETERS : PARAMETERS;
      }

      let filledWith = null;
      function fillParameters(force = false) {
        const select = doc.getElementById?.('climate-lab-parameter');
        if (!select) return;
        const rows = parameterRows();
        const kept = select.value;
        if (!force && filledWith === rows) return;
        filledWith = rows;
        select.innerHTML = rows.map(([id, label]) =>
          `<option value="${id}">${escapeHtml(t(label))}</option>`).join('');
        if (rows.some(([id]) => id === kept)) select.value = kept;
      }

      function init() {
        adjust?.init();
        rules?.init();
        whatif?.init();
        if (initialized) return controller;
        const panel = doc.getElementById?.('climate-lab-panel');
        const toggle = doc.getElementById?.('btn-climate-lab');
        if (!panel || !toggle) return controller;
        initialized = true;

        const parameterSelect = doc.getElementById?.('climate-lab-parameter');
        fillParameters();
        syncValueHint();
        syncPending();

        listen(toggle, 'click', () => {
          const opening = panel.classList.contains('hidden');
          panel.classList.toggle('hidden', !opening);
          toggle.setAttribute('aria-pressed', String(opening));
          if (opening) {
            fillParameters(true);
            syncValueHint();
            adjust?.open();
            whatif?.open();
            loadSeasons();
            syncPending();
          }
        });
        listen(doc.getElementById?.('btn-close-climate-lab'), 'click', close);
        listen(doc.getElementById?.('climate-lab-layer'), 'change', loadSeasons);
        listen(doc.getElementById?.('climate-lab-season'), 'input', renderSeason);
        listen(doc.getElementById?.('btn-climate-compare'), 'click', runComparison);
        listen(doc.getElementById?.('btn-climate-apply'), 'click', applyComparison);
        listen(parameterSelect, 'change', () => { comparisonInputChanged(); syncValueHint({ prefill: true }); });
        listen(doc.getElementById?.('climate-lab-value'), 'input', comparisonInputChanged);
        listen(doc.getElementById?.('btn-climate-review'), 'click', writeReview);
        // Every control in the place updates the footer's count: the two
        // sliders, a disc's rings, and the rules' fields and biome editor.
        listen(panel, 'input', syncPending);
        listen(panel, 'change', syncPending);
        listen(doc.getElementById?.('btn-climate-adjust-apply'), 'click', applyPending);
        // The reading, the menus and the pending line follow the reader's
        // language while the place is open.
        listen(doc.defaultView, 'atlas:interface-language-changed', onLanguage);
        return controller;
      }

      function dispose() {
        adjust?.dispose();
        rules?.dispose();
        whatif?.dispose();
        if (!initialized) return;
        initialized = false;
        seasonsVersion += 1;
        comparisonVersion += 1;
        reviewVersion += 1;
        applyVersion += 1;
        climate.raw = null;
        climate.frames = null;
        climate.compared = null;
        climate.settings = null;
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      function openBiomeEditor(signature) {
        init();
        doc.getElementById?.('climate-lab-panel')?.classList.remove('hidden');
        doc.getElementById?.('btn-climate-lab')?.setAttribute('aria-pressed', 'true');
        return rules?.newBiome(signature);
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
        openBiomeEditor,
        rebuildForSignatureEdit: (worldId, wildlife, onComplete) => rules?.rebuild(worldId, { wildlife }, onComplete),
        parameters: () => parameterRows().map(row => [...row]),
        hasFrames: () => Boolean(climate.frames),
        compared: () => (climate.compared ? { ...climate.compared.changes } : null),
        pending: () => climatePending() + rulesPending(),
        syncPending,
        isInitialized: () => initialized,
        adjust: () => adjust,
        whatif: () => whatif,
      });
      return controller;
    }

    return { create };
  }));

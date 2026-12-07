/* CartoVox author-facing star, orbit, rotation and moon controls. */
(function attachAtlasCelestialSettings(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCelestialSettings = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function celestialSettingsModule() {
    'use strict';
    const Units = typeof module !== 'undefined' && module.exports
      ? require('./units.js') : globalThis.AtlasUnits;
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

    /* One place for a system's actual numbers ("the simulation wouldn't
       really take actual numbers for my solar system"): the star, the
       orbit, the year and day, the tilt, where in the year the closest
       approach falls, and the axis's wobble (precession). The closest
       approach and the orbit's own turn are specialist: Essentials keeps
       them back. */
    const GROUPS = Object.freeze([
      Object.freeze({
        id: 'star',
        title: 'Star & orbit',
        fields: Object.freeze([
          Object.freeze({name: 'star_mass_solar', label: 'Star mass', unit: 'Suns', hint: '1.0 = the Sun’s mass.'}),
          Object.freeze({name: 'star_luminosity_solar', label: 'Luminosity', unit: 'Suns', hint: '1.0 = the Sun’s brightness.'}),
          Object.freeze({name: 'orbital_distance_au', label: 'Orbital distance', unit: 'AU', hint: '1 AU = Earth’s distance from the Sun.'}),
          Object.freeze({name: 'orbital_eccentricity', label: 'Eccentricity', unit: ''}),
          Object.freeze({name: 'year_length_days', label: 'Year length', unit: 'local days'}),
          Object.freeze({name: 'day_length_hours', label: 'Day length', unit: 'hours'}),
          Object.freeze({name: 'axial_tilt_deg', label: 'Axial tilt', unit: '°'}),
          Object.freeze({name: 'rotation_direction', label: 'Spin direction', unit: ''}),
          Object.freeze({name: 'spin_orbit_resonance', label: 'Spin–orbit lock', unit: '',
            depth: 'advanced'}),
          Object.freeze({name: 'longitude_of_periapsis_deg', label: 'Longitude of perihelion',
            unit: '°', depth: 'advanced'}),
        ]),
      }),
      /* The spin axis as a gyroscope: how long it takes to wobble once
         round its cone, which year of the wobble the build simulates, and
         the orbit's own slow turn (world/orbit.py). */
      Object.freeze({
        id: 'axis',
        title: 'Axis wobble',
        fields: Object.freeze([
          Object.freeze({name: 'precession_period_years', label: 'Wobble period', unit: 'local years'}),
          Object.freeze({name: 'precession_year', label: 'Year of the wobble', unit: 'local years'}),
          Object.freeze({name: 'apsidal_precession_period_years', label: 'Orbit turn period',
            unit: 'local years', depth: 'advanced'}),
          Object.freeze({name: 'obliquity_cycle_amplitude_deg', label: 'Tilt swing',
            unit: '°', depth: 'advanced'}),
          Object.freeze({name: 'obliquity_cycle_period_years', label: 'Tilt swing period',
            unit: 'local years', depth: 'advanced'}),
          Object.freeze({name: 'chaotic_obliquity', label: 'Chaotic tilt in Deep Time, as Mars',
            unit: '', depth: 'advanced'}),
        ]),
      }),
      /* The world as the moon of a giant planet (world/exomoon.py). The
         switch comes first; the host's own settings show once it is on. */
      Object.freeze({
        id: 'host',
        title: 'Giant host',
        fields: Object.freeze([
          Object.freeze({name: 'exomoon_enabled', label: 'This world orbits a giant planet', unit: ''}),
          Object.freeze({name: 'host_mass_jupiter', label: 'Host mass', unit: 'Jupiters'}),
          Object.freeze({name: 'host_radius_jupiter', label: 'Host radius', unit: 'Jupiters'}),
          Object.freeze({name: 'host_internal_temperature_k', label: 'Host glow', unit: 'K'}),
          Object.freeze({name: 'host_obliquity_deg', label: 'Host tilt', unit: '°'}),
          Object.freeze({name: 'exomoon_distance_km', label: 'Orbit around the host', unit: 'km'}),
          Object.freeze({name: 'exomoon_inclination_deg', label: 'Tilt to the host equator', unit: '°'}),
          Object.freeze({name: 'exomoon_eccentricity', label: 'Orbit eccentricity', unit: ''}),
          Object.freeze({name: 'exomoon_sub_host_lon_deg', label: 'Longitude under the host', unit: '°'}),
        ]),
      }),
      /* Past the runaway-greenhouse edge a real world's seas boil away
         (world/runaway_greenhouse.py): off keeps them, on builds the world
         the runaway leaves, at the stage chosen. The switch comes first;
         the stage shows once it is on. */
      Object.freeze({
        id: 'runaway',
        title: 'Runaway greenhouse',
        fields: Object.freeze([
          Object.freeze({name: 'runaway_greenhouse', label: 'Let the seas boil away (runaway greenhouse)', unit: ''}),
          Object.freeze({name: 'runaway_greenhouse_stage', label: 'How far it has gone', unit: ''}),
        ]),
      }),
      /* Rings over the equator, whose shadow cools the winter hemisphere,
         and a second star (world/planetary_system.py). Each switch comes
         first; its own settings show once it is on. */
      Object.freeze({
        id: 'rings',
        title: 'Rings',
        fields: Object.freeze([
          Object.freeze({name: 'rings_enabled', label: 'The planet has rings', unit: ''}),
          Object.freeze({name: 'ring_inner_radii', label: 'Inner edge', unit: 'planet radii'}),
          Object.freeze({name: 'ring_outer_radii', label: 'Outer edge', unit: 'planet radii'}),
          Object.freeze({name: 'ring_optical_depth', label: 'Ring thickness to light', unit: ''}),
          Object.freeze({name: 'ring_tilt_deg', label: 'Tilt from the equator', unit: '°', depth: 'advanced'}),
          Object.freeze({name: 'ring_colour', label: 'Ring colour', unit: '', kind: 'colour'}),
        ]),
      }),
      Object.freeze({
        id: 'binary',
        title: 'Second star',
        fields: Object.freeze([
          Object.freeze({name: 'star_system', label: 'Stars', unit: ''}),
          Object.freeze({name: 'companion_mass_solar', label: 'Second star mass', unit: 'Suns'}),
          Object.freeze({name: 'companion_luminosity_solar', label: 'Second star luminosity', unit: 'Suns'}),
          Object.freeze({name: 'binary_separation_au', label: 'Distance between the two stars', unit: 'AU'}),
          Object.freeze({name: 'companion_distance_au', label: 'Companion distance', unit: 'AU'}),
          Object.freeze({name: 'companion_longitude_deg', label: 'Companion position along the ecliptic', unit: '°'}),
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

    /* One-click orbits (Create › Planet): each fills the same orbit
       settings with a known world's values and nothing else, so the star
       and the moon stay the author's, and the distance too unless the
       preset keeps the year's sunlight (``keepYearlySunlight``). A preset
       is an edit like any other: one step of Undo, and its values show as
       changed on the Advanced sheet. The closest approach is the longitude
       of perihelion, from the northern spring equinox (Earth 102.9, Mars
       71; 90 is northern midwinter). */
    const ORBIT_PRESETS = Object.freeze([
      Object.freeze({
        id: 'earth', title: 'Earth-like',
        note: "Earth's tilt, its slightly oval orbit, its 25,772-year wobble and its gentle tilt swing.",
        values: Object.freeze({
          axial_tilt_deg: 23.44, orbital_eccentricity: 0.0167, longitude_of_periapsis_deg: 103,
          precession_period_years: 25772, precession_year: 0, apsidal_precession_period_years: 112000,
          obliquity_cycle_amplitude_deg: 1.2, obliquity_cycle_period_years: 41000,
          chaotic_obliquity: false, spin_orbit_resonance: 'none'}),
      }),
      Object.freeze({
        id: 'mars', title: 'Mars-like',
        note: 'A more oval orbit, a slow wobble, a tilt swinging 10° either way, and in Deep Time a tilt that wanders chaotically.',
        values: Object.freeze({
          axial_tilt_deg: 25.19, orbital_eccentricity: 0.0934, longitude_of_periapsis_deg: 71,
          precession_period_years: 170000, precession_year: 0, apsidal_precession_period_years: 72800,
          obliquity_cycle_amplitude_deg: 10, obliquity_cycle_period_years: 124000,
          chaotic_obliquity: true, spin_orbit_resonance: 'none'}),
      }),
      Object.freeze({
        id: 'mercury', title: 'Mercury-like 3:2 lock',
        note: 'Three spins every two orbits on an oval orbit with almost no tilt: a sun that takes two years to cross the sky.',
        values: Object.freeze({
          axial_tilt_deg: 0.03, orbital_eccentricity: 0.2056, longitude_of_periapsis_deg: 90,
          precession_period_years: 0, precession_year: 0, apsidal_precession_period_years: 0,
          obliquity_cycle_amplitude_deg: 0, obliquity_cycle_period_years: 0,
          chaotic_obliquity: false, spin_orbit_resonance: '3:2'}),
      }),
      Object.freeze({
        id: 'locked', title: 'Tidally locked',
        note: 'One face always to the star on a round orbit: an eyeball world with a lit side, a dark side and a ring of twilight.',
        values: Object.freeze({
          axial_tilt_deg: 0, orbital_eccentricity: 0, longitude_of_periapsis_deg: 90,
          precession_period_years: 0, precession_year: 0, apsidal_precession_period_years: 0,
          obliquity_cycle_amplitude_deg: 0, obliquity_cycle_period_years: 0,
          chaotic_obliquity: false, spin_orbit_resonance: '1:1'}),
      }),
      Object.freeze({
        id: 'uranus', title: 'Uranus-like',
        note: 'Tilted 98°, the planet lies on its side: each pole has half a year of day, then half a year of night.',
        values: Object.freeze({
          axial_tilt_deg: 97.77, orbital_eccentricity: 0.046, longitude_of_periapsis_deg: 90,
          precession_period_years: 0, precession_year: 0, apsidal_precession_period_years: 0,
          obliquity_cycle_amplitude_deg: 0, obliquity_cycle_period_years: 0,
          chaotic_obliquity: false, spin_orbit_resonance: 'none'}),
      }),
      Object.freeze({
        id: 'eccentric', title: 'Highly eccentric',
        note: "A long oval orbit: a short, fierce summer at the closest approach and a long, cold winter far out, as a comet's. The orbit widens to keep the year's sunlight.",
        // An orbit this oval gets 1.25 times a round one's year of sunlight
        // at the same distance (world/orbit.py annual_mean_stellar_flux), and
        // built at the author's distance it ran at 36 Celsius with no cold season.
        keepYearlySunlight: true,
        values: Object.freeze({
          axial_tilt_deg: 10, orbital_eccentricity: 0.6, longitude_of_periapsis_deg: 90,
          precession_period_years: 0, precession_year: 0, apsidal_precession_period_years: 0,
          obliquity_cycle_amplitude_deg: 0, obliquity_cycle_period_years: 0,
          chaotic_obliquity: false, spin_orbit_resonance: 'none'}),
      }),
      Object.freeze({
        id: 'fast-wobble', title: 'Fast wobble',
        note: 'The axis wobbles once every 1,200 years on a slightly oval orbit, so the seasons drift within recorded history.',
        values: Object.freeze({
          axial_tilt_deg: 23.44, orbital_eccentricity: 0.05, longitude_of_periapsis_deg: 90,
          precession_period_years: 1200, precession_year: 0, apsidal_precession_period_years: 0,
          obliquity_cycle_amplitude_deg: 0, obliquity_cycle_period_years: 0,
          chaotic_obliquity: false, spin_orbit_resonance: 'none'}),
      }),
    ]);

    /* What the host decides for a moon, so the panel shows them as set by
       it rather than as something to type (world/exomoon.py derived). */
    const HOST_SET = Object.freeze([
      'day_length_hours', 'rotation_direction', 'year_length_days', 'axial_tilt_deg',
      'moon_mass_lunar', 'moon_distance_km', 'moon_orbital_period_days', 'moon_inclination_deg',
    ]);
    const HOST_FIELDS = Object.freeze(GROUPS.find(group => group.id === 'host').fields
      .map(field => field.name).filter(name => name !== 'exomoon_enabled'));
    /* Which rings and second-star settings apply: the ring's own once the
       planet has rings, the pair's or the companion's once there is a
       second star. Exported for tests. */
    const RING_FIELDS = Object.freeze(GROUPS.find(group => group.id === 'rings').fields
      .map(field => field.name).filter(name => name !== 'rings_enabled'));
    const SECOND_STAR_FIELDS = Object.freeze({
      companion_mass_solar: Object.freeze(['circumbinary', 'companion']),
      companion_luminosity_solar: Object.freeze(['circumbinary', 'companion']),
      binary_separation_au: Object.freeze(['circumbinary']),
      companion_distance_au: Object.freeze(['companion']),
      companion_longitude_deg: Object.freeze(['companion']),
    });
    function fieldApplies(name, values) {
      if (RING_FIELDS.includes(name)) return values?.rings_enabled === true;
      if (name === 'runaway_greenhouse_stage') return values?.runaway_greenhouse === true;
      const modes = SECOND_STAR_FIELDS[name];
      if (modes) return modes.includes(String(values?.star_system || 'single'));
      return true;
    }

    /* The year Kepler's law gives the orbit, in local days: the year
       "Keep the year in step" follows (advanced-settings.js, and Create ›
       A region's own Star and orbit, region-create.js). */
    const EARTH_ORBIT_DAYS = 365.2568983;
    function keplerLocalDays(values) {
      const distance = Number(values?.orbital_distance_au);
      // A planet round a close pair circles both stars' mass.
      const pair = values?.star_system === 'circumbinary' ? Number(values?.companion_mass_solar) || 0 : 0;
      const mass = Number(values?.star_mass_solar) + pair;
      const day = Number(values?.day_length_hours);
      if (!(distance > 0 && mass > 0 && day > 0)) return null;
      return EARTH_ORBIT_DAYS * Math.sqrt(distance ** 3 / mass) * 24 / day;
    }

    /* The elements the panel draws in. Create's planet settings use these;
       another sheet (Create › A region) names its own with `context.ids`
       and shows only some groups with `context.groups`. */
    const ELEMENT_IDS = Object.freeze({
      controls: 'celestial-controls',
      consequences: 'celestial-consequences',
      chip: 'celestial-summary-chip',
      lighting: 'permanent-light',
      actions: 'celestial-actions',
    });

    function seasonalPerihelionLongitude(node, argument, planetLongitude) {
      // The planet-to-star direction at spring equinox is opposite its
      // position around the star, in the same scene reference frame.
      const relative = (node % 360 + argument % 360 - planetLongitude % 360 - 180) % 360;
      return Number((relative < 0 ? relative + 360 : relative).toFixed(10)) % 360;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const fetchApi = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value));
      // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
      const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
      // Interface text in the reader's language (web/interface-language.js).
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const ids = {...ELEMENT_IDS, ...(context.ids || {})};
      const groups = context.groups
        ? GROUPS.filter(group => context.groups.includes(group.id)) : GROUPS;
      const host = doc.getElementById?.(ids.controls);
      const consequences = doc.getElementById?.(ids.consequences);
      const chip = doc.getElementById?.(ids.chip);
      const lighting = ids.lighting ? doc.getElementById?.(ids.lighting) : null;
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

      function numericValue(value) {
        return value === '' || value == null || !Number.isFinite(Number(value)) ? '' : String(Number(value));
      }

      /* A number as the panel says it: a wobble of "170 000 years" was
         "170000 years" beside a preset note's "25,772-year" (fresh-eyes
         walk, Delta V16). Grouped the way the rest of the app groups. */
      function numberText(value) {
        const number = Number(value);
        const digits = Math.abs(number) > 0 && Math.abs(number) < .001 ? 6 : 3;
        const text = unsignedZero(number.toFixed(digits).replace(/\.?0+$/, ''));
        return decimalText(text.replace(/^([+-]?)(\d+)(\.\d+)?$/, (_match, sign, integer, fraction) =>
          `${sign}${integer.replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0')}${fraction || ''}`));
      }

      function controlMarkup(spec, schema) {
        const value = state.settingsValues?.[spec.name] ?? schema?.value ?? '';
        const type = schema?.type || (typeof value === 'boolean' ? 'bool' : 'float');
        if (type === 'bool') {
          return `<label class="celestial-switch"${spec.depth ? ` data-depth="${spec.depth}"` : ''}>
            <input type="checkbox" data-celestial-setting="${spec.name}"
                   data-type="bool" ${value ? 'checked' : ''}>
            <span><strong data-i18n="${escapeHtml(spec.label)}">${escapeHtml(spec.label)}</strong></span>
          </label>`;
        }
        if (spec.kind === 'colour') {
          const colour = /^#[0-9a-f]{6}$/i.test(String(value)) ? String(value) : '#d9c9a3';
          return `<label class="celestial-field"${spec.depth ? ` data-depth="${spec.depth}"` : ''}>
            <span data-i18n="${escapeHtml(spec.label)}">${escapeHtml(spec.label)}</span>
            <span class="celestial-input-wrap">
              <input type="color" data-celestial-setting="${spec.name}" data-type="colour"
                     value="${escapeHtml(colour)}">
            </span>
          </label>`;
        }
        if (type === 'str' && schema?.choices?.length) {
          return `<label class="celestial-field"${spec.depth ? ` data-depth="${spec.depth}"` : ''}>
            <span data-i18n="${escapeHtml(spec.label)}">${escapeHtml(spec.label)}</span>
            <span class="celestial-input-wrap">
              <select data-celestial-setting="${spec.name}" data-type="str">${
                schema.choices.map(choice => {
                  const choiceValue = typeof choice === 'string' ? choice : choice.value;
                  const label = typeof choice === 'string'
                    ? choice : (choice.label || choice.value);
                  const selected = String(choiceValue) === String(value) ? ' selected' : '';
                  return `<option value="${escapeHtml(String(choiceValue))}"${selected} data-i18n="${
                    escapeHtml(String(label))}">${escapeHtml(t(String(label)))}</option>`;
                }).join('')}</select>
            </span>
          </label>`;
        }
        const min = schema?.min === null || schema?.min === undefined
          ? '' : ` min="${schema.min}"`;
        const max = schema?.max === null || schema?.max === undefined
          ? '' : ` max="${schema.max}"`;
        const step = type === 'int' ? '1'
          : globalThis.AtlasFormatting?.decimalStep(value, schema?.min) ?? 'any';
        const depth = spec.depth ? ` data-depth="${spec.depth}"` : '';
        return `<label class="celestial-field"${depth}>
          <span data-i18n="${escapeHtml(spec.label)}">${escapeHtml(spec.label)}</span>
          <span class="celestial-input-wrap">
            <input type="number" data-celestial-setting="${spec.name}"
                   data-type="${type}" value="${escapeHtml(numericValue(value))}"
                   step="${step}"${min}${max}>
            ${spec.unit ? `<em data-i18n="${escapeHtml(spec.unit)}">${escapeHtml(t(spec.unit))}</em>` : ''}
          </span>
          ${spec.hint ? `<small class="orbit-field-hint" data-keep-note data-i18n="${escapeHtml(spec.hint)}">${escapeHtml(t(spec.hint))}</small>` : ''}
        </label>`;
      }

      function orbitalElementsMarkup() {
        const field = (name, label) => `
          <label class="celestial-field">
            <span>${escapeHtml(label)}</span>
            <input type="number" data-perihelion-angle="${name}" step="0.001" required>
          </label>`;
        return `<details class="celestial-orbital-elements" data-depth="advanced">
          <summary>${escapeHtml(t('Enter orbital elements'))}</summary>
          <p class="side-note">${escapeHtml(t('In the scene, ϖ = (Ω + ω) mod 360°. Pause at northern spring equinox and enter the planet’s longitude around its star. CartoVox uses (Ω + ω − that longitude − 180°) mod 360°.'))}</p>
          <div class="celestial-field-grid">
            ${field('node', t('Longitude of ascending node Ω (°)'))}
            ${field('argument', t('Argument of perihelion ω (°)'))}
            ${field('equinox', t('Planet’s longitude at its northern spring equinox (°)'))}
          </div>
          <button type="button" class="btn btn-ghost btn-sm" data-use-perihelion-elements>${escapeHtml(t('Use calculated longitude'))}</button>
        </details>`;
      }

      function renderControls() {
        if (!host) return false;
        const fields = schemaFields();
        if (!fields.size) {
          host.innerHTML = '<p class="side-note" data-i18n="Loading celestial settings…">Loading celestial settings…</p>';
          return false;
        }
        /* The host's settings are specialist: Essentials keeps them back
           (web/surface-depth.js). */
        host.innerHTML = presetsMarkup() + groups.map(group => `
          <fieldset class="celestial-group" data-celestial-group="${group.id}"${
            group.id === 'host' ? ' data-depth="advanced"' : ''}>
            <legend data-i18n="${escapeHtml(group.title)}">${escapeHtml(group.title)}</legend>
            <div class="celestial-field-grid">${group.fields.map(spec =>
              controlMarkup(spec, fields.get(spec.name))).join('')}</div>${
            group.id === 'star' ? `
            <p class="side-note orbit-climate-hint" data-keep-note data-i18n="A dimmer star or a wider orbit generally makes the world colder.">${escapeHtml(t('A dimmer star or a wider orbit generally makes the world colder.'))}</p>` : ''}${
            group.id === 'star' && fields.has('longitude_of_periapsis_deg') ? orbitalElementsMarkup() : ''}${
            group.id === 'satellite' ? moreMoonsMarkup() : ''}${
            group.id === 'host' ? `
            <p class="side-note" data-celestial-host-note hidden data-i18n="One face always toward the host: it sets the day, year and tilt, eclipses the near side's noon and takes the place of the world's own moon.">One face always toward the host: it sets the day, year and tilt, eclipses the near side's noon and takes the place of the world's own moon.</p>` : ''}
          </fieldset>`).join('');
        return true;
      }

      /* These settings shape one dominant moon; more live in the world's
         Sky setup (web/sky-observatory.js), where their tides add to this
         one's and a check says whether the set keeps its orbits. The button
         opens the open world's Sky setup at its moons. */
      function moreMoonsMarkup() {
        const line = 'More moons: after the build, Sky & planet › Sky setup holds up to eight more. Their tides add to this moon’s, they help steady the tilt, and a check says whether the set keeps its orbits.';
        return `
            <p class="side-note celestial-more-moons" data-keep-note data-i18n="${escapeHtml(line)}">${escapeHtml(t(line))}</p>${
            context.openSkyMoons ? `
            <button type="button" class="text-btn" data-open-sky-moons hidden data-i18n="Open Sky setup at its moons">${escapeHtml(t('Open Sky setup at its moons'))}</button>` : ''}`;
      }

      /* The presets come first where the panel can apply them as one edit
         (context.applyPreset); a region's own orbit sheet has none. */
      function presetsMarkup() {
        if (!context.applyPreset) return '';
        return `
          <fieldset class="celestial-group celestial-presets" data-celestial-presets>
            <legend data-i18n="Orbit presets">Orbit presets</legend>
            <p class="side-note" data-i18n="Each fills only the orbit settings below; your star, distance and moon stay as they are.">Each fills only the orbit settings below; your star, distance and moon stay as they are.</p>
            <div class="celestial-preset-grid">${ORBIT_PRESETS.map(preset => `
              <button type="button" class="celestial-preset" data-orbit-preset="${preset.id}">
                <strong data-i18n="${escapeHtml(preset.title)}">${escapeHtml(t(preset.title))}</strong>
                <span data-i18n="${escapeHtml(preset.note)}">${escapeHtml(t(preset.note))}</span>
              </button>`).join('')}</div>
            <p class="side-note" data-orbit-preset-status role="status" aria-live="polite" hidden></p>
          </fieldset>`;
      }

      function fieldSpec(name) {
        for (const group of GROUPS) {
          const spec = group.fields.find(field => field.name === name);
          if (spec) return spec;
        }
        return {label: name, unit: ''};
      }

      /* A choice as its menu names it ("Spins freely"), not its stored
         value ("none"). */
      function choiceLabel(schema, value) {
        const choice = (schema?.choices || []).find(row =>
          String(typeof row === 'string' ? row : row.value) === String(value));
        const label = choice && typeof choice === 'object' ? choice.label : '';
        return label ? t(label) : (value === 'none' ? t('none') : value);
      }

      /* What a preset set, in the panel's own words. */
      function presetSummary(values) {
        const schema = schemaFields();
        return Object.entries(values).map(([name, value]) => {
          const spec = fieldSpec(name);
          let shown;
          if (typeof value === 'boolean') shown = value ? t('on') : t('off');
          else if (typeof value === 'string') shown = choiceLabel(schema.get(name), value);
          else if (spec.unit === '°') shown = `${numberText(value)}°`;
          else shown = spec.unit ? `${numberText(value)} ${t(spec.unit)}` : numberText(value);
          return `${t(spec.label)}: ${shown}`;
        }).join(' · ');
      }

      /* The distance at which an orbit of eccentricity ``next`` gets the
         year's sunlight the author's orbit gets now: the year's mean goes
         as 1 / (a² √(1 − e²)) (world/orbit.py annual_mean_stellar_flux). */
      function sunlightKeepingDistance(values, next) {
        const distance = Number(values?.orbital_distance_au);
        if (!Number.isFinite(distance) || distance <= 0) return null;
        const clamp = e => Math.min(Math.max(Number(e) || 0, 0), 0.92);
        const now = clamp(values?.orbital_eccentricity);
        const scale = ((1 - now * now) / (1 - clamp(next) ** 2)) ** 0.25;
        return Math.round(distance * scale * 10000) / 10000;
      }

      function applyPreset(id) {
        const preset = ORBIT_PRESETS.find(row => row.id === id);
        if (!preset || !context.applyPreset) return false;
        const values = {...preset.values};
        if (preset.keepYearlySunlight) {
          const distance = sunlightKeepingDistance(state.settingsValues, values.orbital_eccentricity);
          if (distance !== null) values.orbital_distance_au = distance;
        }
        const label = t('choosing the {preset} orbit', { preset: t(preset.title) });
        const applied = context.applyPreset(values, label) || [];
        if (!applied.length) return false;
        if (applied.includes('orbital_distance_au')) context.keepYearInStep?.('orbital_distance_au');
        syncControls();
        scheduleRefresh();
        const status = host?.querySelector?.('[data-orbit-preset-status]');
        if (status) {
          status.textContent = t('{preset} set {settings}.', {
            preset: t(preset.title),
            settings: presetSummary(Object.fromEntries(applied.map(name => [name, values[name]]))) });
          status.hidden = false;
        }
        return true;
      }

      function isMoon() {
        return state.settingsValues?.exomoon_enabled === true;
      }

      function syncControls() {
        if (!host) return;
        const moon = isMoon();
        // A spin locked to its orbit sets its own day and year (and, locked
        // face-on, the light): they show its numbers, locked.
        const locked = moon ? {} : lastSummary?.resonance?.derived || {};
        const derived = moon ? lastSummary?.exomoon?.derived || {} : locked;
        host.querySelectorAll?.('[data-celestial-setting]').forEach(control => {
          const name = control.dataset.celestialSetting;
          // A moon's host sets these; they show its numbers, locked.
          if (HOST_SET.includes(name)) control.disabled = moon || name in locked;
          if (HOST_FIELDS.includes(name)) {
            const field = control.closest?.('.celestial-field');
            if (field) field.hidden = !moon;
          }
          if (RING_FIELDS.includes(name) || name in SECOND_STAR_FIELDS || name === 'runaway_greenhouse_stage') {
            const field = control.closest?.('.celestial-field');
            if (field) field.hidden = !fieldApplies(name, state.settingsValues);
          }
          const value = name in derived ? derived[name] : state.settingsValues?.[name];
          if (value === undefined) return;
          if (control.dataset.type === 'bool') control.checked = !!value;
          else if (control.dataset.type === 'str' || control.dataset.type === 'colour') control.value = String(value);
          else if (doc.activeElement !== control) {
            control.value = numericValue(value);
            if (control.dataset.type !== 'int') {
              control.step = globalThis.AtlasFormatting?.decimalStep(value, control.min) ?? 'any';
            }
          }
        });
        const note = host.querySelector?.('[data-celestial-host-note]');
        if (note) note.hidden = !moon;
        // Only an open world has a Sky setup to open.
        const skyMoons = host.querySelector?.('[data-open-sky-moons]');
        if (skyMoons) skyMoons.hidden = !state.activeWorldId;
        renderLighting();
      }

      function renderLighting() {
        if (!lighting) return;
        const values = state.settingsValues || {};
        const toggle = doc.getElementById('permanent-light-toggle');
        // A moon turns under its star once a synodic day: no fixed light;
        // a tidally locked world always has it.
        const locked = !isMoon() && lastSummary?.resonance?.derived?.illumination_mode === 'fixed';
        const fixed = (values.illumination_mode === 'fixed' || locked) && !isMoon();
        toggle.checked = fixed;
        toggle.disabled = state.settingsBaseline?.illumination_mode === undefined || isMoon() || locked;
        doc.getElementById('permanent-light-placement').hidden = !fixed;
        const latitude = Number(values.substellar_lat_deg) || 0;
        const longitude = Number(values.substellar_lon_deg) || 0;
        [['lat', latitude], ['lon', longitude]].forEach(([key, value]) => {
          const control = doc.getElementById(`permanent-light-${key}`);
          if (doc.activeElement !== control) control.value = numericValue(value);
        });
        const status = doc.getElementById('permanent-light-status');
        status.textContent = t('Star-facing point: {latitude}° latitude, {longitude}° longitude. Opposite hemisphere stays dark.', {
          latitude: numberText(latitude), longitude: numberText(longitude) });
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
        canvas.setAttribute('aria-label', t('Day and night map; {status}', { status: status.textContent }));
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
          ? t('{ratio}× lunar tide', { ratio: numberText(summary.satellite.lunar_tide_ratio_to_earth) })
          : t('tides off');
        const hours = numberText(summary.rotation.day_length_hours);
        const day = summary.rotation.direction === 'retrograde'
          ? t('{hours} h retrograde day', { hours }) : t('{hours} h day', { hours });
        const moon = summary.exomoon ? `${t('Moon of a {host}', { host: summary.exomoon.host.kind })} · ` : '';
        return `${moon}${state.settingsValues?.illumination_mode === 'fixed' && !summary.exomoon ? t('Permanent day/night') : day} · ${
          t('{days} d year', { days: numberText(summary.orbit.authored_year_local_days) })} · ${
          t('{ratio}× flux', { ratio: numberText(summary.star.flux_ratio_to_atlas_reference) })} · ${tide}`;
      }

      /* The giant host's own reading: the day it makes, its eclipses, the
         near side's sunlight against the far side's, and whether the orbit
         can exist at all. */
      function hostConsequence(moon) {
        if (!moon) return '';
        const warn = moon.plausibility.plausible ? '' : ' celestial-consequence-warn';
        const node = moon.orbit.node_precession;
        const change = Math.round(moon.insolation.near_side_change * 1000) / 10;
        const eclipses = moon.eclipses.every_orbit
          ? t('every orbit')
          : t('{days}-day seasons at the equinoxes', { days: numberText(moon.eclipses.season_length_local_days) });
        return `
          <article class="celestial-consequence${warn}" data-celestial-host>
            <span data-i18n="Giant host">Giant host</span>
            <strong>${escapeHtml(t('{hours} h day · eclipses {eclipses}, up to {longest} h · near side {change}% sunlight', {
              hours: numberText(moon.derived.day_length_hours), eclipses,
              longest: numberText(moon.eclipses.longest_hours),
              change: `${change > 0 ? '+' : ''}${numberText(change)}` }))}</strong>
            <p${warn ? '' : ' class="side-note"'}>${escapeHtml(moon.plausibility.note)}</p>
            <p class="side-note">${escapeHtml(moon.tidal_heating.note)} ${
              escapeHtml(moon.volcanism?.note || '')}</p>
            ${node ? `<p class="side-note" data-celestial-host-node>${escapeHtml(t(
              "The orbit's node turns once every {years} years, so the tilt wobbles between {low}° and {high}°: {now}° in the year of the precession cycle built.", {
                years: numberText(node.period_earth_years), low: numberText(node.tilt_range_deg[0]),
                high: numberText(node.tilt_range_deg[1]), now: numberText(node.tilt_now_deg) }))} ${
              escapeHtml(node.note)}</p>` : ''}
          </article>`;
      }

      const NORTHERN_SEASON = Object.freeze({
        spring: 'northern spring', summer: 'northern summer',
        autumn: 'northern autumn', winter: 'northern winter',
      });

      function signed(value) {
        const number = Math.round(Number(value) * 10) / 10;
        return `${number > 0 ? '+' : ''}${numberText(number)}`;
      }

      /* The star as a reader would name it, and its luminosity against the
         main-sequence value for its mass, with one click to use that. */
      function starConsequence(star) {
        const mainSequence = Number(star.main_sequence_luminosity_solar);
        const ratio = Number(star.luminosity_solar) / Math.max(mainSequence, 1e-12);
        const off = ratio > 1.5 || ratio < 1 / 1.5;
        return `
          <article class="celestial-consequence" data-celestial-star>
            <span data-i18n="Star">Star</span>
            <strong>${escapeHtml(t('{class}-type {kind} · {temperature} K', {
              class: star.spectral_class, kind: star.kind, temperature: numberText(star.temperature_k) }))}</strong>
            <p class="side-note">${escapeHtml(star.luminosity_note)}</p>
            ${off ? `<button type="button" class="text-btn" data-use-main-sequence>
                ${escapeHtml(t('Use {count} Suns', { count: numberText(mainSequence) }))}</button>` : ''}
          </article>`;
      }

      /* Where the closest approach falls this year and, with precession,
         when it reaches each turning point of the year. */
      function closestApproachConsequence(orbit, star) {
        const approach = orbit.periapsis || {};
        const cycle = orbit.precession;
        const next = cycle?.turning_points?.find(row => row.years_from_simulated_year > 0)
          || cycle?.turning_points?.[0];
        return `
          <article class="celestial-consequence" data-celestial-periapsis>
            <span data-i18n="Closest approach">Closest approach</span>
            <strong>${escapeHtml(NORTHERN_SEASON[approach.northern_season]
              ? t(NORTHERN_SEASON[approach.northern_season]) : '')} · ${
              escapeHtml(t('{near} W/m² near, {far} W/m² far', {
                near: numberText(star.periapsis_flux_w_m2), far: numberText(star.apoapsis_flux_w_m2) }))}</strong>
            <p class="side-note">${escapeHtml(t('{near} AU to {far} AU; longitude of perihelion {longitude}° in the year built.', {
              near: numberText(orbit.periapsis_distance_au), far: numberText(orbit.apoapsis_distance_au),
              longitude: numberText(approach.longitude_of_periapsis_deg) }))}</p>
            ${cycle ? `<p class="side-note" data-celestial-precession>${escapeHtml(t(
              'Precession turns the seasons once every {period} years: in {years} years the closest approach falls at {when}.', {
                period: numberText(cycle.period_years), years: numberText(next.years_from_simulated_year),
                when: next.label }))}</p>` : ''}
          </article>`;
      }

      /* The spin axis as a gyroscope beside the orbit (world/celestial.py
         _axis_reading): the axis tracing its cone round the orbit's normal,
         and the orbit seen from above with the closest approach and the
         year's four turning points where this year's wobble puts them. The
         axis holds still under prefers-reduced-motion. */
      const ORBIT_MARKS = Object.freeze([
        Object.freeze({longitude: 270, key: 'winter', label: 'Northern midwinter'}),
        Object.freeze({longitude: 0, key: 'spring', label: 'Spring equinox'}),
        Object.freeze({longitude: 90, key: 'summer', label: 'Northern midsummer'}),
        Object.freeze({longitude: 180, key: 'autumn', label: 'Autumn equinox'}),
      ]);
      const ORBIT_VIEW = Object.freeze({x: 84, y: 74, radius: 58});
      const GYRO_VIEW = Object.freeze({x: 246, y: 80, length: 50, depth: 0.3});
      // One turn of the drawn wobble, however long the real one is.
      const WOBBLE_MS = 9000;
      let wobbleFrame = null;

      function orbitPoint(axis, anomalyDeg) {
        const e = Math.min(Math.max(Number(axis.eccentricity) || 0, 0), 0.92);
        const nu = anomalyDeg * Math.PI / 180;
        const r = ORBIT_VIEW.radius * (1 - e * e) / (1 + e * Math.cos(nu));
        return [ORBIT_VIEW.x + ORBIT_VIEW.radius * e + r * Math.cos(nu), ORBIT_VIEW.y - r * Math.sin(nu)];
      }

      function axisEnds(axis, turnDeg) {
        const tilt = Number(axis.cone_half_angle_deg) * Math.PI / 180;
        const turn = turnDeg * Math.PI / 180;
        const {x, y, length, depth} = GYRO_VIEW;
        const dx = length * Math.sin(tilt) * Math.cos(turn);
        const dy = -length * Math.cos(tilt) + depth * length * Math.sin(tilt) * Math.sin(turn);
        return [x + dx, y + dy, x - dx, y - dy];
      }

      function round1(value) {
        return Math.round(value * 10) / 10;
      }

      function orbitDiagram(axis) {
        const e = Math.min(Math.max(Number(axis.eccentricity) || 0, 0), 0.92);
        const closest = (270 + Number(axis.periapsis_phase_deg || 0)) % 360;
        const [px, py] = orbitPoint(axis, 0);
        const marks = ORBIT_MARKS.map(mark => {
          const [mx, my] = orbitPoint(axis, mark.longitude - closest);
          return `<circle class="axis-diagram-mark axis-diagram-${mark.key}" cx="${round1(mx)}" cy="${round1(my)}" r="4"></circle>`;
        }).join('');
        const tilt = Number(axis.cone_half_angle_deg) * Math.PI / 180;
        const {x, y, length, depth} = GYRO_VIEW;
        const rim = length * Math.sin(tilt);
        const now = axisEnds(axis, 90 - Number(axis.phase_deg || 0));
        const label = t('The spin axis wobbling round the orbit, and the orbit with its closest approach and seasons');
        return `<svg class="axis-diagram" data-axis-diagram viewBox="0 0 320 150" role="img" aria-label="${escapeHtml(label)}">
            <ellipse class="axis-diagram-orbit" cx="${ORBIT_VIEW.x}" cy="${ORBIT_VIEW.y}" rx="${ORBIT_VIEW.radius}"
              ry="${round1(ORBIT_VIEW.radius * Math.sqrt(1 - e * e))}"></ellipse>
            <circle class="axis-diagram-star" cx="${round1(ORBIT_VIEW.x + ORBIT_VIEW.radius * e)}" cy="${ORBIT_VIEW.y}" r="6"></circle>
            ${marks}
            <rect class="axis-diagram-closest" x="${round1(px - 4)}" y="${round1(py - 4)}" width="8" height="8"
              transform="rotate(45 ${round1(px)} ${round1(py)})"></rect>
            <line class="axis-diagram-normal" x1="${x}" y1="${y - length - 14}" x2="${x}" y2="${y + length + 14}"></line>
            <ellipse class="axis-diagram-cone" cx="${x}" cy="${round1(y - length * Math.cos(tilt))}" rx="${round1(rim)}"
              ry="${round1(depth * rim)}"></ellipse>
            <circle class="axis-diagram-planet" cx="${x}" cy="${y}" r="20"></circle>
            <line class="axis-diagram-axis" data-axis-line x1="${round1(now[2])}" y1="${round1(now[3])}"
              x2="${round1(now[0])}" y2="${round1(now[1])}"></line>
            <circle class="axis-diagram-now" data-axis-now cx="${round1(now[0])}" cy="${round1(now[1])}" r="3.5"></circle>
          </svg>`;
      }

      function axisConsequence(axis) {
        if (!axis) return '';
        const period = Number(axis.precession_period_years) || 0;
        const climatic = Number(axis.climatic_period_years) || 0;
        const estimate = axis.physical_period_years;
        // How far round its cone the axis has gone its own way: a planet
        // turned over goes the other way round (axis.sense).
        const phase = Number(axis.phase_deg) || 0;
        const travelled = Number(axis.sense) < 0 ? (360 - phase) % 360 : phase;
        const legend = [...ORBIT_MARKS.map(mark =>
          `<li><span class="axis-diagram-key axis-diagram-${mark.key}"></span>${escapeHtml(t(mark.label))}</li>`),
        `<li><span class="axis-diagram-key axis-diagram-closest"></span>${escapeHtml(t('Closest approach'))}</li>`,
        `<li><span class="axis-diagram-key axis-diagram-now"></span>${escapeHtml(t('The axis in the year built'))}</li>`].join('');
        return `
          <article class="celestial-consequence" data-celestial-axis>
            <span data-i18n="Axis and orbit">Axis and orbit</span>
            <strong>${escapeHtml(period > 0
              ? t('Wobbles once every {years} years · {degrees}° round its cone in the year built', {
                years: numberText(period), degrees: numberText(Math.round(travelled)) })
              : t('No wobble set: the axis holds still against the stars.'))}</strong>
            ${orbitDiagram(axis)}
            <ul class="axis-diagram-legend">${legend}</ul>
            ${climatic > 0 ? `<p class="side-note">${escapeHtml(t(
              'The closest approach comes round the seasons once every {years} years.', {
                years: numberText(Math.round(climatic)) }))}</p>` : ''}
            ${cycleNotes(axis)}
            ${seasonsChart(axis.seasons_cycle)}
            ${estimate ? `<p class="side-note">${escapeHtml(t(
              'A planet like this would wobble about once every {years} of its own years.', {
                years: numberText(estimate) }))}</p>
              <button type="button" class="text-btn" data-use-physical-wobble>
                ${escapeHtml(t('Use {years} local years', { years: numberText(estimate) }))}</button>` : ''}
          </article>`;
      }

      /* Each hemisphere's midsummer sunlight over one cycle of the seasons,
         against a round orbit's (world/celestial.py _seasons_cycle): the
         cycle centred on the year built, which the upright line marks. Each
         column says its numbers on hover. */
      const SEASONS_VIEW = Object.freeze({width: 320, height: 128, left: 38, right: 10, top: 10, bottom: 24});

      function seasonsChart(cycle) {
        const samples = cycle?.samples || [];
        if (samples.length < 2) return '';
        const {width, height, left, right, top, bottom} = SEASONS_VIEW;
        const half = Number(cycle.period_years) / 2;
        const reach = Math.max(1, ...samples.flatMap(row =>
          [Math.abs(Number(row.north_pct)), Math.abs(Number(row.south_pct))]));
        const x = years => left + (Number(years) + half) / (2 * half) * (width - left - right);
        const y = pct => top + (1 - (Number(pct) + reach) / (2 * reach)) * (height - top - bottom);
        const line = key => samples.map((row, index) =>
          `${index ? 'L' : 'M'}${round1(x(row.years_from_built))} ${round1(y(row[key]))}`).join(' ');
        const years = value => numberText(Math.round(Number(value)));
        const step = (width - left - right) / (samples.length - 1);
        const columns = samples.map(row => `<rect class="seasons-chart-hit" x="${round1(x(row.years_from_built) - step / 2)}"
            y="${top}" width="${round1(step)}" height="${height - top - bottom}"><title>${escapeHtml(t(
          '{years} years from the year built: northern midsummer sunlight {north}%, southern {south}%', {
            years: signed(Math.round(Number(row.years_from_built))), north: signed(row.north_pct), south: signed(row.south_pct) }))}</title></rect>`).join('');
        const label = t("Each hemisphere's midsummer sunlight against a round orbit's over the {years}-year cycle of the seasons", {
          years: years(cycle.period_years) });
        const peak = `${signed(reach)}%`;
        const low = `${signed(-reach)}%`;
        return `
          <figure class="seasons-chart-figure" data-seasons-cycle>
            <figcaption data-i18n="Seasons over the cycle">${escapeHtml(t('Seasons over the cycle'))}</figcaption>
            <svg class="seasons-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHtml(label)}">
              <line class="seasons-chart-zero" x1="${left}" x2="${width - right}" y1="${round1(y(0))}" y2="${round1(y(0))}"></line>
              <text class="seasons-chart-tick" x="${left - 4}" y="${round1(y(reach)) + 3}" text-anchor="end">${escapeHtml(peak)}</text>
              <text class="seasons-chart-tick" x="${left - 4}" y="${round1(y(0)) + 3}" text-anchor="end">0%</text>
              <text class="seasons-chart-tick" x="${left - 4}" y="${round1(y(-reach)) + 3}" text-anchor="end">${escapeHtml(low)}</text>
              <path class="seasons-chart-north" d="${line('north_pct')}"></path>
              <path class="seasons-chart-south" d="${line('south_pct')}"></path>
              <line class="seasons-chart-built" data-seasons-built x1="${round1(x(0))}" x2="${round1(x(0))}" y1="${top}" y2="${height - bottom}"></line>
              <text class="seasons-chart-tick" x="${left}" y="${height - 8}">${escapeHtml(t('{years} years', { years: signed(-Math.round(half)) }))}</text>
              <text class="seasons-chart-tick" x="${round1(x(0))}" y="${height - 8}" text-anchor="middle">${escapeHtml(t('Year built'))}</text>
              <text class="seasons-chart-tick" x="${width - right}" y="${height - 8}" text-anchor="end">${escapeHtml(t('{years} years', { years: signed(Math.round(half)) }))}</text>
              ${columns}
            </svg>
            <ul class="axis-diagram-legend">
              <li><span class="seasons-chart-key seasons-chart-key-north"></span>${escapeHtml(t('Northern summers'))}</li>
              <li><span class="seasons-chart-key seasons-chart-key-south"></span>${escapeHtml(t('Southern summers'))}</li>
              <li><span class="seasons-chart-key seasons-chart-key-built"></span>${escapeHtml(t('The year built'))}</li>
            </ul>
            <p class="side-note" data-seasons-cycle-note>${escapeHtml(t(
              'In the year built northern summers get {north}% and southern {south}% sunlight against a round orbit. Northern summers are strongest in {northYears} years, southern in {southYears}.', {
                north: signed(cycle.now.north_pct), south: signed(cycle.now.south_pct),
                northYears: years(cycle.north_strongest_in_years), southYears: years(cycle.south_strongest_in_years) }))}</p>
          </figure>`;
      }

      /* The tilt's own swing, the moon's nod of the axis and the turn of
         its orbit's nodes, which moves the eclipse seasons. */
      function cycleNotes(axis) {
        const notes = [];
        const tilt = axis.obliquity;
        if (tilt && tilt.amplitude_deg > 0 && tilt.period_years > 0) {
          notes.push(t('The tilt swings between {low}° and {high}° once every {years} years: {now}° in the year built.', {
            low: numberText(tilt.low_deg), high: numberText(tilt.high_deg),
            years: numberText(tilt.period_years), now: numberText(tilt.now_deg) }));
        }
        if (tilt?.chaotic_range_deg) {
          notes.push(t("In Deep Time the tilt wanders chaotically between {low}° and {high}°, as Mars's does.", {
            low: numberText(tilt.chaotic_range_deg[0]), high: numberText(tilt.chaotic_range_deg[1]) }));
        }
        const node = axis.moon_node;
        if (node) {
          notes.push(t("The moon's orbit turns once every {years} years, so its eclipse seasons come every {days} days, {earlier} days earlier each year.", {
            years: numberText(node.period_years), days: numberText(Math.round(node.eclipse_year_local_days * 10) / 10),
            earlier: numberText(Math.round(node.earlier_each_year_local_days * 10) / 10) }));
        }
        const nod = axis.nutation;
        if (nod && nod.amplitude_arcsec > 0) {
          notes.push(nod.matters
            ? t('The moon makes the axis nod by {degrees}° every {years} years; the build holds the tilt at its mean.', {
              degrees: numberText(Math.round(nod.amplitude_arcsec / 360) / 10), years: numberText(nod.period_years) })
            : t('The moon makes the axis nod by {arcsec}″ every {years} years, far too little to change the seasons.', {
              arcsec: numberText(Math.round(nod.amplitude_arcsec * 10) / 10), years: numberText(nod.period_years) }));
        }
        return notes.map(note => `<p class="side-note" data-celestial-cycle>${escapeHtml(note)}</p>`).join('');
      }

      /* A spin locked to its orbit: the solar day it makes and what the
         build sets for it (world/orbit.py spin_orbit_fields). */
      function resonanceConsequence(lock) {
        if (!lock) return '';
        const hours = numberText(lock.spin_hours);
        return `
          <article class="celestial-consequence" data-celestial-resonance>
            <span data-i18n="Spin–orbit lock">Spin–orbit lock</span>
            <strong>${escapeHtml(lock.mode === '3:2'
              ? t('Three spins every two orbits: the sun crosses the sky once every {days} Earth days', {
                days: numberText(lock.solar_day_earth_days) })
              : t('Tidally locked: one face always toward the star'))}</strong>
            <p class="side-note">${escapeHtml(lock.mode === '3:2'
              ? t("The build spins the planet once every {hours} hours for the winds and averages each spin's sunlight, so its year-long afternoons are approximate.", { hours })
              : t('The build holds the star still over one face (Permanent day/night) and spins the planet once an orbit, every {hours} hours, for the winds.', { hours }))}</p>
          </article>`;
      }

      /* The rings and the second star in numbers (world/planetary_system.py
         ring_reading, binary_reading), and their warnings said plainly. */
      const SYSTEM_WARNINGS = Object.freeze({
        rings_inside_roche: () => t('Rings this close straddle the Roche limit: inside it they stay rings, outside they would gather into moons.'),
        rings_very_wide: () => t('Rings this wide are a debris disc more than rings; the shadow model still treats them as one thin sheet.'),
        circumbinary_unstable: row => t('Unstable: a planet must orbit beyond about {critical} AU, here {times}× the two stars’ distance apart, or the pair throws it out. Move it outward or bring the stars closer.', {
          critical: numberText(row.critical_au), times: numberText(row.separations) }),
        circumbinary_edge: row => t('On the edge: the orbit is only {times}× the two stars’ distance apart. Real circumbinary planets sit three to four times out or more.', {
          times: numberText(row.separations) }),
        binary_touching: () => t('The two stars are so close they touch: a contact pair, not two suns.'),
        companion_unstable: row => t('Unstable: with a companion this close, the planet must orbit inside about {critical} AU of its star.', {
          critical: numberText(row.critical_au) }),
        companion_warms: row => t('The companion is close enough to warm the world: it adds {share}% to the sunlight.', {
          share: numberText(row.share_pct) }),
      });

      function systemWarnings(rows) {
        return (rows || []).map(row => SYSTEM_WARNINGS[row.code]?.(row)).filter(Boolean)
          .map(text => `<p data-celestial-system-warning>${escapeHtml(text)}</p>`).join('');
      }

      function ringConsequence(ring) {
        if (!ring) return '';
        const band = ring.winter_shadow_band_deg;
        const warn = ring.warnings?.length ? ' celestial-consequence-warn' : '';
        return `
          <article class="celestial-consequence${warn}" data-celestial-rings>
            <span data-i18n="Rings">Rings</span>
            <strong>${escapeHtml(t('{inner} km to {outer} km from the centre · {opacity}% of light stopped straight on', {
              inner: numberText(ring.inner_km), outer: numberText(ring.outer_km),
              opacity: numberText(Math.round(ring.opacity * 100)) }))}</strong>
            <p class="side-note">${escapeHtml(band
              ? t('At midwinter the shadow falls from {low}° to {high}° in the winter hemisphere and takes up to {loss}% of a day’s sunlight there: those winters run colder.', {
                low: numberText(band[0]), high: numberText(band[1]), loss: numberText(Math.round(ring.deepest_winter_loss * 100)) })
              : t('Under this tilt the shadow stays off the ground: the rings light the sky but do not cool the winters.'))}</p>
            ${systemWarnings(ring.warnings)}
          </article>`;
      }

      function binaryConsequence(pair) {
        if (!pair) return '';
        const warn = pair.warnings?.some(row => row.code.endsWith('unstable')) ? ' celestial-consequence-warn' : '';
        const share = numberText(Math.round(pair.companion_share * 1000) / 10);
        if (pair.mode === 'circumbinary') {
          const eclipses = pair.eclipses || {};
          return `
            <article class="celestial-consequence${warn}" data-celestial-binary>
              <span data-i18n="Two suns">Two suns</span>
              <strong>${escapeHtml(t('They circle each other every {days} local days · the second adds {share}% of the light', {
                days: numberText(pair.period_local_days), share }))}</strong>
              <p class="side-note">${escapeHtml(t('The light rises and falls between {low}% and +{high}% every {synodic} days; the climate takes the year’s mean. Seen together they stand up to {angle}° apart.', {
                low: numberText(pair.light_range_pct[0]), high: numberText(pair.light_range_pct[1]),
                synodic: numberText(pair.synodic_local_days ?? 0), angle: numberText(pair.angular_separation_deg) }))}</p>
              ${eclipses.every_local_days ? `<p class="side-note">${escapeHtml(t('If the planet orbits in their plane, one passes before the other every {days} days for about {hours} hours, dimming the day by up to {dims}%.', {
                days: numberText(eclipses.every_local_days), hours: numberText(eclipses.hours ?? 0),
                dims: numberText(Math.max(eclipses.first_dims_pct, eclipses.second_dims_pct)) }))}</p>` : ''}
              ${systemWarnings(pair.warnings)}
            </article>`;
        }
        return `
          <article class="celestial-consequence${warn}" data-celestial-binary>
            <span data-i18n="Companion star">Companion star</span>
            <strong>${escapeHtml(t('Magnitude {magnitude} · circles the first star every {years} years', {
              magnitude: numberText(pair.apparent_magnitude), years: numberText(pair.period_earth_years) }))}</strong>
            <p class="side-note">${escapeHtml(pair.brighter_than_full_moon
              ? t('A second sun: a point brighter than the full moon, casting shadows, up by day half the year and all night the other half.')
              : pair.brighter_than_venus
                ? t('A brilliant star, brighter than any planet, up by night when the sun is on the far side of the year.')
                : t('A bright star among the others, seen by night in the season opposite the sun.'))}</p>
            <p class="side-note">${escapeHtml(t('It adds {share}% to the sunlight.', { share }))}</p>
            ${systemWarnings(pair.warnings)}
          </article>`;
      }

      function stopWobble() {
        if (wobbleFrame !== null) globalThis.cancelAnimationFrame?.(wobbleFrame);
        wobbleFrame = null;
      }

      /* The axis goes round its cone, one turn every WOBBLE_MS, starting
         from where the year built has it; the dot stays at that year. */
      function startWobble(axis) {
        stopWobble();
        const svg = consequences?.querySelector?.('[data-axis-diagram]');
        const line = svg?.querySelector?.('[data-axis-line]');
        if (!line || !(Number(axis?.precession_period_years) > 0)) return;
        if (globalThis.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) return;
        if (typeof globalThis.requestAnimationFrame !== 'function') return;
        let start = null;
        const step = time => {
          if (!svg.isConnected) {
            wobbleFrame = null;
            return;
          }
          if (start === null) start = time;
          // A planet turned over wobbles the other way round (axis.sense).
          const sense = Number(axis.sense) < 0 ? -1 : 1;
          const turn = 90 - Number(axis.phase_deg || 0) - sense * (time - start) / WOBBLE_MS * 360;
          const [x2, y2, x1, y1] = axisEnds(axis, turn);
          line.setAttribute('x1', round1(x1));
          line.setAttribute('y1', round1(y1));
          line.setAttribute('x2', round1(x2));
          line.setAttribute('y2', round1(y2));
          wobbleFrame = globalThis.requestAnimationFrame(step);
        };
        wobbleFrame = globalThis.requestAnimationFrame(step);
      }

      function warningsConsequence(warnings) {
        if (!warnings?.length) return '';
        return `
          <article class="celestial-consequence celestial-consequence-warn" data-celestial-warnings>
            <span data-i18n="Worth knowing">Worth knowing</span>
            <ul>${warnings.map(text => `<li>${escapeHtml(text)}</li>`).join('')}</ul>
          </article>`;
      }

      function renderConsequences(summary) {
        lastSummary = summary;
        if (chip) chip.textContent = summaryChip(summary);
        syncControls();
        if (!consequences) return;
        const orbitClass = summary.orbit.consistency === 'review'
          ? ' celestial-consequence-warn' : '';
        consequences.innerHTML = `${hostConsequence(summary.exomoon)}${
          warningsConsequence(summary.warnings)}
          <article class="celestial-consequence">
            <span data-i18n="Rotation">Rotation</span>
            <strong>${escapeHtml(t('{speed} m/s at the equator', { speed: numberText(summary.rotation.equatorial_speed_m_s) }))}</strong>
            <p class="side-note">${escapeHtml(summary.rotation.effect)}</p>
          </article>
          <article class="celestial-consequence${orbitClass}">
            <span data-i18n="Revolution">Revolution</span>
            <strong>${escapeHtml(t('{speed} km/s · {days} Earth days physically', {
              speed: numberText(summary.orbit.mean_orbital_speed_km_s),
              days: numberText(summary.orbit.kepler_year_earth_days) }))}</strong>
            <p${orbitClass ? '' : ' class="side-note"'}>${escapeHtml(summary.orbit.consistency_note)}</p>
            ${summary.orbit.consistency !== 'aligned' ? `
              <button type="button" class="text-btn" data-use-physical-year>
                ${escapeHtml(t('Use {days} local days', { days: numberText(summary.orbit.physical_year_local_days) }))}
              </button>` : ''}
          </article>
          <article class="celestial-consequence" data-celestial-heating>
            <span data-i18n="Stellar heating">Stellar heating</span>
            <strong>${escapeHtml(t("{flux} W/m² · {ratio}× Earth's · {offset}", {
              flux: numberText(summary.star.annual_mean_flux_w_m2),
              ratio: decimalText(Number(summary.star.flux_ratio_to_earth).toFixed(2)),
              offset: Units.format('temperature-delta-c', summary.star.temperature_offset_c, { sign: true }) }))}</strong>
            <p class="side-note">${escapeHtml(summary.star.effect)}</p>
          </article>
          ${starConsequence(summary.star)}
          ${closestApproachConsequence(summary.orbit, summary.star)}
          ${axisConsequence(summary.axis)}
          ${resonanceConsequence(summary.resonance)}
          ${ringConsequence(summary.rings)}
          ${binaryConsequence(summary.star_system)}
          <article class="celestial-consequence">
            <span data-i18n="Dominant moon">Dominant moon</span>
            <strong>${summary.satellite.enabled
              ? escapeHtml(t('{range} m equilibrium range', { range: numberText(summary.satellite.combined_equilibrium_range_m) }))
              : escapeHtml(t('Tidal model disabled'))}</strong>
            <p class="side-note">${escapeHtml(summary.satellite.effect)}</p>
          </article>
          <details class="celestial-limits">
            <summary data-i18n="What CartoVox does not simulate">What CartoVox does not simulate</summary>
            <ul>${(summary.model_limits || []).map(limit =>
              `<li>${escapeHtml(limit)}</li>`).join('')}</ul>
          </details>`;
        startWobble(summary.axis);
      }

      async function refresh() {
        if (!fetchApi || !state.settingsValues) return null;
        const version = ++requestVersion;
        if (chip) chip.textContent = t('Calculating consequences…');
        try {
          const response = await fetchApi('/api/celestial-summary', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({values: state.settingsValues}),
          });
          const data = await response.json();
          if (!initialized || version !== requestVersion) return null;
          if (!response.ok) throw new Error(data.error || t('celestial summary failed'));
          renderConsequences(data);
          return data;
        } catch (error) {
          if (initialized && version === requestVersion) {
            if (chip) chip.textContent = t('Consequences unavailable');
            if (consequences) consequences.innerHTML = `
              <p class="interaction-inline-error">${
                escapeHtml(t('Could not calculate consequences: {error}', { error: String(error) }))}</p>`;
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
        } else if (control.dataset.type === 'str' || control.dataset.type === 'colour') {
          value = String(control.value);
        } else {
          value = Number(control.value);
          if (!control.value || !Number.isFinite(value)) return false;
          if (control.min !== '') value = Math.max(value, Number(control.min));
          if (control.max !== '') value = Math.min(value, Number(control.max));
          if (control.dataset.type === 'int') value = Math.round(value);
          control.value = numericValue(value);
        }
        state.settingsValues[name] = value;
        context.noteSettingChange?.(name);
        /* The same "Keep the year in step" link the Advanced list keeps: a
           new orbit or star mass moves the year by Kepler's law, and typing
           a year turns the link off. */
        context.keepYearInStep?.(name);
        context.renderAdvanced?.();
        context.updateOverrideCount?.();
        // The host's settings show, and what it sets locks, at once; the
        // year shows where the orbit put it.
        syncControls();
        scheduleRefresh();
        return true;
      }

      function onChange(event) {
        const control = event.target?.closest?.('[data-celestial-setting]');
        if (control && host?.contains?.(control)) applyControl(control);
      }

      function applyOrbitalElements(button) {
        const control = host.querySelector('[data-celestial-setting="longitude_of_periapsis_deg"]');
        if (!control || control.disabled) return;
        const fields = button.closest('details').querySelectorAll('[data-perihelion-angle]');
        for (const field of fields) {
          if (!field.reportValidity()) return;
        }
        const [node, argument, planetLongitude] = Array.from(fields, field => field.valueAsNumber);
        control.value = String(seasonalPerihelionLongitude(node, argument, planetLongitude));
        applyControl(control);
      }

      function onControlClick(event) {
        const preset = event.target?.closest?.('[data-orbit-preset]');
        if (preset && host?.contains?.(preset)) applyPreset(preset.dataset.orbitPreset);
        const elements = event.target?.closest?.('[data-use-perihelion-elements]');
        if (elements && host?.contains?.(elements)) applyOrbitalElements(elements);
        const moons = event.target?.closest?.('[data-open-sky-moons]');
        if (moons && host?.contains?.(moons) && state.activeWorldId) context.openSkyMoons?.();
      }

      function onClick(event) {
        const mainSequence = event.target?.closest?.('[data-use-main-sequence]');
        if (mainSequence && consequences?.contains?.(mainSequence) && lastSummary) {
          state.settingsValues.star_luminosity_solar =
            lastSummary.star.main_sequence_luminosity_solar;
          syncControls();
          context.noteSettingChange?.('star_luminosity_solar');
          context.renderAdvanced?.();
          context.updateOverrideCount?.();
          scheduleRefresh();
          return;
        }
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
        const wobble = event.target?.closest?.('[data-use-physical-wobble]');
        if (wobble && consequences?.contains?.(wobble) && lastSummary?.axis?.physical_period_years) {
          state.settingsValues.precession_period_years = lastSummary.axis.physical_period_years;
          syncControls();
          context.noteSettingChange?.('precession_period_years');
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
        listen(host, 'click', onControlClick);
        listen(consequences, 'click', onClick);
        if (ids.actions) listen(doc.getElementById?.(ids.actions), 'click', onClick);
        listen(lighting, 'change', onLightingChange);
        if (lighting) listen(doc.getElementById?.('permanent-light-map'), 'click', onLightingMap);
        // The chip and the readings are written in the reader's language,
        // the server's sentences too, so a language change asks again.
        listen(doc.defaultView, 'atlas:interface-language-changed', () => {
          if (state.settingsValues) scheduleRefresh();
        });
        render();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        stopWobble();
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
        applyPreset,
        groups,
        isInitialized: () => initialized,
        listenerCount: () => listeners.length,
      });
      return controller;
    }

    return {create, GROUPS, ORBIT_PRESETS, keplerLocalDays, fieldApplies, seasonalPerihelionLongitude};
  }));

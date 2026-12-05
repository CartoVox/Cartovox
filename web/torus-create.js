/* The doughnut planet's workshop (docs/design/torus-worlds.md): a torus-shaped
   world, its map the strip unrolled from the doughnut, wrapping east to west
   round the hole and north to south round the tube. The server reckons its
   gravity, spin and sunlight (world/torus_world.py); this sheet reads out
   what follows from the shape alone, and the candidates carry the rest. */
(() => {
  'use strict';
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = t(text);
    return node;
  };
  /* world/torus_world.py PRESETS: Sandberg's Earth-mass doughnut, a thin
     ring, a fat torus and a ring round an inner sea. */
  const PRESETS = {
    earthlike: {torus_major_km: 5969, torus_aspect: 1.97, torus_density_gcc: 5.51,
      torus_landform: 'continental', target_land_fraction: 0.3, axial_tilt_deg: 23.44},
    thin: {torus_major_km: 6366, torus_aspect: 8, torus_density_gcc: 5.5,
      torus_landform: 'continental', target_land_fraction: 0.35, axial_tilt_deg: 23.44},
    fat: {torus_major_km: 5000, torus_aspect: 1.5, torus_density_gcc: 5.5,
      torus_landform: 'continental', target_land_fraction: 0.3, axial_tilt_deg: 23.44},
    inner_sea: {torus_major_km: 6000, torus_aspect: 2.5, torus_density_gcc: 5.5,
      torus_landform: 'inner_sea', target_land_fraction: 0.45, axial_tilt_deg: 23.44},
  };
  /* The spin that holds a 5.5 g/cm³ doughnut together, hours, by R / r
     (world/torus_world.py equilibrium_hours; it does not depend on the
     size, and scales as one over the square root of the density). Above
     an aspect of 3 a real ring beads into moons (Dyson 1893). */
  const SPIN_ASPECTS = [1.1, 1.2, 1.35, 1.5, 1.75, 2, 2.5, 3, 4, 5, 6, 8, 10, 12];
  const SPIN_HOURS = [1.7436, 1.8033, 1.9031, 2.0107, 2.1998, 2.3954, 2.7943, 3.1954, 3.9918, 4.7763,
    5.5488, 7.0631, 8.5442, 9.9993];
  const BEAD_ASPECT = 3;
  const EARTH_MASS_KG = 5.972e24;
  const EARTH_AREA_KM2 = 5.1007e8;

  function equilibriumHours(aspect, density) {
    const a = Math.min(Math.max(Number(aspect) || 3, SPIN_ASPECTS[0]), SPIN_ASPECTS[SPIN_ASPECTS.length - 1]);
    let i = 1;
    while (i < SPIN_ASPECTS.length - 1 && SPIN_ASPECTS[i] < a) i += 1;
    const [x0, x1] = [Math.log(SPIN_ASPECTS[i - 1]), Math.log(SPIN_ASPECTS[i])];
    const share = (Math.log(a) - x0) / (x1 - x0);
    const hours = SPIN_HOURS[i - 1] + (SPIN_HOURS[i] - SPIN_HOURS[i - 1]) * share;
    return hours * Math.sqrt(5.5 / (Number(density) || 5.5));
  }

  /* What the shape alone gives: its tube's radius, the two circumferences,
     the ground's area, its mass and the spin that holds it. */
  function shape({major_km, aspect, density_gcc}) {
    const minor = major_km / aspect;
    const tau = 2 * Math.PI;
    const volume = 2 * Math.PI ** 2 * major_km * 1e3 * (minor * 1e3) ** 2;
    return {
      minor_km: minor, outer_km: tau * (major_km + minor), inner_km: tau * (major_km - minor),
      tube_km: tau * minor, area_km2: 4 * Math.PI ** 2 * major_km * minor,
      mass_earths: density_gcc * 1000 * volume / EARTH_MASS_KG, spin_hours: equilibriumHours(aspect, density_gcc),
      beads: aspect > BEAD_ASPECT,
    };
  }

  function open(source = null) {
    const dialogId = source ? 'torus-variant-dialog' : 'torus-dialog';
    const existing = document.getElementById(dialogId);
    if (existing) {
      if (!existing.open) existing.showModal();
      return;
    }
    const dialog = element('dialog');
    dialog.id = dialogId;
    dialog.className = 'flat-world-dialog ringworld-workshop torus-workshop';
    dialog.setAttribute('aria-labelledby', dialogId + '-title');
    const heading = element('h2', 'Doughnut planet workshop');
    heading.id = dialogId + '-title';
    const description = element('p', 'A torus-shaped planet. Its map is the doughnut unrolled: it wraps east to west round the hole and north to south round the tube.');
    const form = element('form');
    form.className = 'ringworld-layout';
    const brief = element('div');
    brief.className = 'ringworld-brief';
    const results = element('section');
    results.className = 'ringworld-results';
    let group;
    function section(title) {
      group = element('fieldset');
      group.append(element('legend', title));
      brief.append(group);
    }
    function field(name, title, input) {
      const label = element('label');
      input.name = name;
      const caption = element('span', title);
      caption.id = dialogId + '-' + name + '-label';
      input.setAttribute('aria-labelledby', caption.id);
      label.append(caption, input);
      group.append(label);
      return input;
    }
    function number(name, title, value, min, max, step) {
      const input = element('input');
      Object.assign(input, {type: 'number', value, min, max, step, required: value !== ''});
      return field(name, title, input);
    }
    function choice(name, title, rows) {
      const select = element('select');
      for (const [value, label] of rows) select.add(new Option(t(label), value));
      return field(name, title, select);
    }

    section('Workshop settings');
    const depth = choice('controls', 'Settings', [['simple', 'Simple'], ['advanced', 'Advanced']]);
    section('Doughnut');
    const preset = choice('torus_preset', 'Doughnut preset', [['earthlike', 'Earthlike torus'],
      ['thin', 'Thin ring'], ['fat', 'Fat torus'], ['inner_sea', 'Inner sea'], ['custom', 'Custom']]);
    const major = number('torus_major_km', 'Major radius R (km)', 5969, 500, 6366, 'any');
    const aspect = number('torus_aspect', 'Aspect R / r', 1.97, 1.1, 12, 'any');
    const density = number('torus_density_gcc', 'Density (g/cm³)', 5.51, 1, 12, 'any');
    const spin = choice('torus_spin', 'Spin', [['linked', 'The spin that holds its shape'], ['override', 'Author override']]);
    const hours = number('torus_spin_hours', 'Day length (hours)', '', 1, 2000, 'any');
    const note = field('torus_physics_note', 'Lore explanation (optional)', element('input'));
    note.maxLength = 500;
    section('Sun and seasons');
    const star = choice('torus_star', 'Starlight', [['earth', 'Earthlike sunlight'], ['custom', 'Custom']]);
    const flux = number('stellar_irradiance_wm2', 'Incident light (W/m²)', 1361, 50, 6000, 'any');
    number('axial_tilt_deg', 'Axial tilt (°)', 23.44, 0, 90, 'any');
    const year = number('torus_year_earth_days', 'Year (Earth days)', 365.25, 10, 5000, 'any');
    section('Terrain');
    const landform = choice('torus_landform', 'Terrain pattern', [['continental', 'Continents anywhere'],
      ['inner_sea', 'A sea round the inner equator'], ['outer_band', 'A band round the outer equator'],
      ['archipelago', 'Island chains']]);
    const strength = number('torus_pattern_strength', 'Pattern strength (0–1)', .75, 0, 1, 'any');
    number('craton_warp', 'Coastline distortion (0–0.5)', .115, 0, .5, 'any');
    number('max_orogeny_m', 'Mountain uplift (m)', 6100, 500, 12000, 'any');
    number('target_land_fraction', 'Land share', 0.3, 0.05, 0.9, 'any');
    section('Peoples');
    choice('civilisation', 'Settlements', [['full', 'Generated towns'], ['authored', 'Only the places I place'],
      ['none', 'No peoples — a physical world']]);
    choice('realm_source', 'Realms', [['generated', 'Generated realms'], ['authored', 'Only the realms I draw']]);
    choice('generated_languages', 'Languages', [['yes', 'Generate languages'], ['no', 'None']]);
    choice('generated_lore', 'Suggested lore', [['suggestions', 'Suggest lore for me'], ['none', 'None: I bring my own lore']]);
    section('Generation');
    choice('detail', 'Detail', [['sketch', 'Sketch'], ['quick', 'Quick'], ['full', 'Full']]);
    number('seed', 'Seed', '', 0, 2147483647, 1);
    const batch = choice('count', 'Search depth', [['3', '3'], ['6', '6'], ['9', '9']]);
    const name = field('name', 'Name', element('input'));
    name.maxLength = 120;

    const reading = element('output');
    reading.className = 'torus-reading';
    reading.setAttribute('aria-live', 'polite');
    const warning = element('output');
    warning.className = 'ringworld-engineering';
    warning.setAttribute('aria-live', 'polite');
    const control = key => form.elements[key] || brief.querySelector('[name=' + key + ']');
    const advancedFields = () => [density, spin, year, ...['craton_warp', 'max_orogeny_m'].map(control)];
    const format = value => value.toLocaleString(undefined, {maximumSignificantDigits: 4});

    function refresh() {
      const advanced = depth.value === 'advanced';
      for (const input of advancedFields()) input.parentElement.hidden = !advanced;
      const overridden = advanced && spin.value === 'override';
      hours.disabled = !overridden;
      hours.required = overridden;
      hours.parentElement.hidden = !overridden;
      note.parentElement.hidden = !overridden;
      flux.disabled = star.value !== 'custom';
      flux.parentElement.hidden = flux.disabled;
      strength.disabled = landform.value === 'continental';
      strength.parentElement.hidden = strength.disabled;
      const facts = shape({major_km: major.valueAsNumber, aspect: aspect.valueAsNumber,
        density_gcc: density.valueAsNumber});
      if (!overridden) hours.value = Number.isFinite(facts.spin_hours) ? String(Number(facts.spin_hours.toPrecision(4))) : '';
      reading.textContent = Number.isFinite(facts.minor_km) ? t('Tube radius {minor} km · outer equator {outer} km · inner equator {inner} km · round the tube {tube} km · {area}× Earth’s area · {mass} Earth masses · day {hours} h', {
        minor: format(facts.minor_km), outer: format(facts.outer_km), inner: format(facts.inner_km),
        tube: format(facts.tube_km), area: format(facts.area_km2 / EARTH_AREA_KM2), mass: format(facts.mass_earths),
        hours: format(overridden && hours.valueAsNumber > 0 ? hours.valueAsNumber : facts.spin_hours),
      }) : '';
      const lines = [];
      if (facts.beads) lines.push(t('Thinner than R / r = 3, a real ring would bead into moons (Dyson 1893). The map holds it together.'));
      if (overridden && hours.valueAsNumber > 0 && hours.valueAsNumber < facts.spin_hours) {
        lines.push(t('Faster than its own spin the outer equator grows lighter, and too fast flings it off.'));
      }
      warning.textContent = lines.join(' · ');
    }
    const header = element('header');
    header.className = 'panel-title-row';
    const close = element('button');
    close.type = 'button';
    close.className = 'icon-btn';
    close.setAttribute('data-panel-close', '');
    close.setAttribute('aria-label', t('Close Doughnut planet workshop'));
    close.title = t('Close Doughnut planet workshop');
    close.textContent = '×';
    close.addEventListener('click', () => dialog.close());
    header.append(heading, close);
    const submit = element('button', 'Build doughnut planet');
    submit.type = 'submit';
    submit.className = 'btn btn-primary';
    const footer = element('div');
    footer.className = 'ringworld-footer';
    footer.append(submit);
    form.append(brief, results, footer);
    dialog.append(header, description, reading, warning, form);
    document.body.append(dialog);

    function payload() {
      const {name, seed, detail, torus_preset: _preset, count, controls: _controls, torus_spin, ...settings} = Object.fromEntries(new FormData(form));
      if (torus_spin !== 'override' || depth.value !== 'advanced') {
        settings.torus_spin_hours = 0;
        settings.torus_physics_note = '';
      }
      for (const key of Object.keys(settings)) {
        if (key === 'generated_languages') settings[key] = settings[key] === 'yes';
        else if (!['generated_lore', 'civilisation', 'realm_source', 'torus_landform', 'torus_physics_note', 'torus_star'].includes(key)) {
          settings[key] = Number(settings[key]);
        }
      }
      return {kind: 'torus', name, detail, settings, ...(seed === '' ? {} : {seed: Number(seed)})};
    }

    const status = element('p');
    const workshop = window.AtlasPlanarWorkshop.attach({torus: true, dialog, form, results, brief, footer,
      close, submit, batch, status, payload});
    function apply(values) {
      for (const [key, value] of Object.entries(values)) {
        if (control(key) && value != null) control(key).value = value;
      }
    }
    brief.addEventListener('input', event => {
      if (event.target === preset && PRESETS[preset.value]) apply(PRESETS[preset.value]);
      else if (event.target.name in PRESETS.earthlike) preset.value = 'custom';
      refresh();
      if (['controls', 'name', 'count', 'civilisation', 'realm_source', 'generated_languages', 'generated_lore',
        'torus_physics_note'].includes(event.target.name)) return;
      workshop.reset();
    });
    if (source) {
      dialog.addEventListener('close', () => dialog.remove(), {once: true});
      const saved = source.settings || {};
      const values = {...saved, seed: source.seed, detail: source.detail, torus_preset: 'custom', controls: 'advanced'};
      if (saved.torus_major_km && saved.torus_minor_km) values.torus_aspect = Number((saved.torus_major_km / saved.torus_minor_km).toPrecision(6));
      if (saved.year_length_days && saved.day_length_hours) {
        values.torus_year_earth_days = Number((saved.year_length_days * saved.day_length_hours / 24).toPrecision(6));
      }
      values.torus_spin = saved.torus_spin_hours ? 'override' : 'linked';
      if (!saved.torus_spin_hours) delete values.torus_spin_hours;
      // The star the world was built under, whichever way it was chosen.
      values.torus_star = 'custom';
      values.generated_languages = saved.generated_languages === false ? 'no' : 'yes';
      apply(values);
    }
    refresh();
    dialog.showModal();
  }
  window.AtlasTorusCreate = Object.freeze({open, shape, equilibriumHours, PRESETS});
})();
